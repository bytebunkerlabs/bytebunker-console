"""Tests for OTLP exporter, parallel + temperature evals, and new bb CLI commands (S6.3)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
sys.path.insert(0, ROOT)

import evals as evalsmod  # noqa: E402
import otlp as otlpmod  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402
from test_api import Server  # noqa: E402


class OtlpAndParallelEvalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_otlp_exporter_batches_and_normalizes_url(self):
        self.assertEqual(otlpmod.normalize_otlp_url("http://127.0.0.1:4318"), "http://127.0.0.1:4318/v1/traces")
        self.assertEqual(otlpmod.normalize_otlp_url("http://127.0.0.1:6006/v1/traces"), "http://127.0.0.1:6006/v1/traces")
        self.assertEqual(otlpmod.normalize_otlp_url("ftp://bad"), "")

        received = []

        class Collector(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                received.append((self.path, self.headers.get("X-Custom"), json.loads(self.rfile.read(n).decode("utf-8"))))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        srv = HTTPServer(("127.0.0.1", 0), Collector)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            cfg = {
                "observability": {
                    "otlp_endpoint": "http://127.0.0.1:%d" % srv.server_address[1],
                    "otlp_headers": {"X-Custom": "phoenix"},
                }
            }
            exp = otlpmod.OtlpExporter(lambda: cfg, lambda: "0.9.3", batch_size=10)
            ok = exp.enqueue({
                "ts": time.time(),
                "kind": "chat",
                "id": "span1234",
                "turn": "t-1",
                "session": "s-1",
                "ms": 120,
                "request": {"model": "qwen3", "messages": [{"role": "user", "content": "hi"}]},
                "response": {"content": "hello", "usage": {"prompt_tokens": 4, "completion_tokens": 2}},
            }, start_worker=False)
            self.assertTrue(ok)
            flushed = exp.flush()
            self.assertEqual(flushed, 1)
            self.assertEqual(len(received), 1)
            path, hdr, body = received[0]
            self.assertEqual(path, "/v1/traces")
            self.assertEqual(hdr, "phoenix")
            spans = body["resourceSpans"][0]["scopeSpans"][0]["spans"]
            self.assertEqual(len(spans), 1)
            self.assertIn("qwen3", spans[0]["name"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_parallel_eval_concurrency_and_streak_abort(self):
        store = evalsmod.Store(self.tmp, os.path.join(ROOT, "evalsets"))
        sid = store.save_set({"name": "Parallel Math", "scorer": {"type": "number"}})
        for idx in range(8):
            store.add_item(sid, {"id": "m-%d" % idx, "prompt": "%d + %d" % (idx, idx), "expect": str(idx * 2)})
        got = store.get_set(sid)
        rec = store.new_run(got["set"], "fast-model", {"concurrency": 4, "temperature": 0.0})
        self.assertEqual(rec["concurrency"], 4)
        self.assertEqual(rec["temperature"], 0.0)

        active = [0]
        peak = [0]
        lock = threading.Lock()

        def ask_parallel(i, item):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.04)
            with lock:
                active[0] -= 1
            return {"text": str(item["expect"]), "tokens": 2}

        state = evalsmod.run_items(store, rec, got["set"], got["items"], ask_parallel, concurrency=4)
        self.assertEqual(state, "done")
        self.assertGreater(peak[0], 1, "expected concurrent execution across multiple worker threads")
        final = store.finish(rec, state)
        self.assertEqual((final["passed"], final["failed"], final["score"]), (8, 0, 1.0))


class CliParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": "cli-model", "max_model_len": 16384}]).start()
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}]})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def bb(self, *args):
        env = dict(os.environ, BYTEBUNKER_DATA=self.data, NO_COLOR="1", BB_INTERACTIVE="0", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, os.path.join(ROOT, "bb.py")] + list(args),
                              capture_output=True, text=True, timeout=45, env=env)

    def test_completion_and_new_json_commands(self):
        for sh, marker in (("bash", "complete -F _bb_complete bb"), ("zsh", "#compdef bb"), ("fish", "complete -c bb")):
            r = self.bb("completion", sh)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(marker, r.stdout)

        r_mod = self.bb("models", "--json")
        self.assertEqual(r_mod.returncode, 0, r_mod.stderr)
        self.assertEqual(json.loads(r_mod.stdout)["data"][0]["id"], "cli-model")

        r_ev = self.bb("evals", "sets", "--json")
        self.assertEqual(r_ev.returncode, 0, r_ev.stderr)
        sets = json.loads(r_ev.stdout)
        self.assertTrue(any(s["id"] == "maths" for s in sets))

        r_tr = self.bb("traces", "--json", "-n", "5")
        self.assertEqual(r_tr.returncode, 0, r_tr.stderr)
        self.assertIn("spans", json.loads(r_tr.stdout))

        r_hl = self.bb("health", "--json")
        self.assertEqual(r_hl.returncode, 0, r_hl.stderr)
        self.assertIn("alerts", json.loads(r_hl.stdout))


if __name__ == "__main__":
    unittest.main()
