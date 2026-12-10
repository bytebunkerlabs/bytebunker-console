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

    def test_calls_in_a_row_are_neighbours_in_the_sets_order_whatever_the_concurrency(self):
        store = evalsmod.Store(self.tmp, os.path.join(ROOT, "evalsets"))
        sid = store.save_set({"name": "In a row", "scorer": {"type": "number"}})
        for idx in range(12):
            store.add_item(sid, {"id": "m-%02d" % idx, "prompt": "%d + 1" % idx, "expect": str(idx + 1)})
        got = store.get_set(sid)

        def run(failing, concurrency):
            rec = store.new_run(got["set"], "some-model", {"concurrency": concurrency})

            def ask(i, item):
                if i in failing:
                    return {"error": "this prompt is longer than the model's window"}       # at once: its own trouble
                time.sleep(0.1)
                return {"text": "Final answer: %s" % item["expect"]}
            state = evalsmod.run_items(store, rec, got["set"], got["items"], ask, concurrency=concurrency)
            return state, len(store.results(rec["id"])), rec.get("problem") or ""
        for concurrency in (1, 4, 16):
            # three tests that fail, with tests that answer between them: every test still gets its turn
            self.assertEqual(run((1, 2, 4), concurrency)[:2], ("done", 12), concurrency)
            self.assertEqual(run((0, 6, 11), concurrency)[:2], ("done", 12), concurrency)
            # three neighbours fail: the engine is taken to be down, as it is one at a time
            state, scored, problem = run((3, 4, 5), concurrency)
            self.assertEqual(state, "error", concurrency)
            self.assertIn("calls in a row failed", problem)

    def collector(self, status=200, delay=0.0):
        """A stand-in collector on this computer: (server, what it was sent). The caller shuts it down."""
        received = []

        class Collector(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                received.append(json.loads(self.rfile.read(n).decode("utf-8")))
                time.sleep(delay)
                self.send_response(status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        srv = HTTPServer(("127.0.0.1", 0), Collector)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, received

    @staticmethod
    def line(i, kind="chat", turn="t-1"):
        """A line of the trace log, as the app writes one."""
        return {"ts": time.time(), "kind": kind, "id": "%016x" % i, "turn": turn, "session": "s-1", "ms": 20, "name": "fs__read",
                "request": {"model": "some-model", "messages": [{"role": "user", "content": "hi"}]},
                "response": {"content": "hello"}, "arguments": {"path": "a"}, "result": "x"}

    def test_a_span_sent_on_its_own_names_no_parent_the_collector_never_gets(self):
        srv, received = self.collector()
        cfg = {"observability": {"otlp_endpoint": "http://127.0.0.1:%d" % srv.server_address[1]}}
        exp = otlpmod.OtlpExporter(lambda: cfg, lambda: "0.9.3")
        for i, kind in enumerate(("chat", "tool", "chat")):
            self.assertTrue(exp.enqueue(self.line(i, kind), start_worker=False))
        self.assertEqual(exp.flush(), 3)
        spans = [s for body in received for s in body["resourceSpans"][0]["scopeSpans"][0]["spans"]]
        sent = {s["spanId"] for s in spans}
        self.assertEqual([s["parentSpanId"] for s in spans if s.get("parentSpanId") and s["parentSpanId"] not in sent], [])
        self.assertEqual(len({s["traceId"] for s in spans}), 1)             # one turn is still one trace

    def test_spans_a_failing_collector_loses_are_counted_as_dropped(self):
        srv, received = self.collector(status=500)
        cfg = {"observability": {"otlp_endpoint": "http://127.0.0.1:%d" % srv.server_address[1]}}
        exp = otlpmod.OtlpExporter(lambda: cfg, lambda: "0.9.3")
        for i in range(3):
            exp.enqueue(self.line(i), start_worker=False)
        self.assertEqual(exp.flush(), 0)
        st = exp.status()
        self.assertEqual((st["sent"], st["dropped"], st["queued"]), (0, 3, 0), st)
        self.assertIn("500", st["last_error"])

    def test_flush_keeps_to_the_time_it_is_given_and_waits_for_a_batch_on_its_way(self):
        srv, received = self.collector(delay=0.4)
        cfg = {"observability": {"otlp_endpoint": "http://127.0.0.1:%d" % srv.server_address[1]}}
        exp = otlpmod.OtlpExporter(lambda: cfg, lambda: "0.9.3", batch_size=1)
        for i in range(6):
            exp.enqueue(self.line(i), start_worker=False)
        t0 = time.time()
        sent = exp.flush(1.0)                               # six batches of 0.4 s each do not fit in a second
        took = time.time() - t0
        self.assertLess(took, 1.9)
        self.assertGreaterEqual(sent, 1)
        self.assertEqual((sent + exp.status()["dropped"], exp.status()["queued"]), (6, 0))
        # a batch the worker is sending is waited for: when flush comes back, it has gone
        exp2 = otlpmod.OtlpExporter(lambda: cfg, lambda: "0.9.3", batch_size=1, flush_interval_s=0.05)
        exp2.enqueue(self.line(9))
        deadline = time.time() + 5
        while exp2.status()["queued"] and time.time() < deadline:
            time.sleep(0.01)                                # the worker has taken it
        time.sleep(0.05)
        exp2.flush(5.0)
        self.assertEqual(exp2.status()["sent"], 1)
        exp2.stop()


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

    def test_a_temperature_that_is_not_a_number_is_refused(self):
        before = len(self.srv.request("GET", "/api/evals")[1]["runs"])
        for bad in ("nan", "NaN", "hot"):
            r = self.bb("evals", "run", "maths", "-m", "cli-model", "-n", "1", "--temp", bad, "--detach")
            self.assertEqual(r.returncode, 2, (bad, r.stdout, r.stderr))
            self.assertIn("a number", r.stderr)
        self.assertEqual(len(self.srv.request("GET", "/api/evals")[1]["runs"]), before)        # nothing was started


if __name__ == "__main__":
    unittest.main()
