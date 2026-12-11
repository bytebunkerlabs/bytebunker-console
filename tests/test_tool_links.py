"""What the validation of 0.9.2a found in the new tool plumbing. Each test failed before its fix:

  - a tool server reached over HTTP+SSE: stopping it (Restart, Disable, Remove) never returned on a quiet
    stream and froze every later change of tool servers; a stream that ends by closing was dropped after
    25 quiet seconds; a dropped link stayed dead until restarted by hand; an address that never names its
    endpoint spoiled the address tried after it;
  - a wrapped command: one that wrote something and then outlived its time limit killed the wrapper for
    good, as did a time limit that is not a number; with no working folder it ran in the app's own
    program folder; it shared the wrapper's input, which is the app's requests;
  - smart routing: with many tools the app's own scheduling tools were left out of a "remind me" turn, and
    a decision model was asked twice for one turn;
  - a job that runs a workflow with a blank was saved with no value for it, and failed on every run;
  - the lab scope, end to end, for a wrapped CLI tool and for a request that carries a browser's name.
"""
import json
import os
import queue
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
for p in (ROOT, HERE, os.path.join(HERE, "fakes")):
    if p not in sys.path:
        sys.path.insert(0, p)

import mcp  # noqa: E402
import mcp_cli_wrap  # noqa: E402
import tool_router  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402
from test_api import Server  # noqa: E402
from test_smart_tools_and_lab import _FakeMcpHttpServer  # noqa: E402


class SseFake:
    """An MCP server over HTTP+SSE. chunked: the stream is an HTTP/1.1 chunked response, as most servers send
    it; not chunked: HTTP/1.0, the stream ends when the server closes. A GET whose path does not end in /sse
    opens a stream that never names its endpoint. Nothing is sent while idle: a quiet stream."""

    def __init__(self, chunked=True, port=0):
        outer = self
        self.queues = []
        self.calls = 0

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if chunked else "HTTP/1.0"

            def log_message(self, *a):
                return

            def _send(self, data):
                self.wfile.write((b"%x\r\n" % len(data) + data + b"\r\n") if chunked else data)
                self.wfile.flush()

            def do_GET(self):
                q = queue.Queue()
                outer.queues.append(q)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                if chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    if self.path.split("?")[0].endswith("/sse"):
                        self._send(b"event: endpoint\ndata: /message?sessionId=s1\n\n")
                    else:
                        self._send(b": a stream of something else\n\n")
                    while True:
                        item = q.get(timeout=60)
                        if item is None:
                            break
                        self._send(("event: message\ndata: %s\n\n" % json.dumps(item)).encode())
                    if chunked:
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                except Exception:   # noqa: BLE001 - the client went away
                    pass
                self.close_connection = True

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                msg = json.loads(self.rfile.read(n) or b"{}")
                rid, method = msg.get("id"), msg.get("method")
                rep = None
                if rid is not None:
                    if method == "initialize":
                        rep = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}
                    elif method == "tools/list":
                        rep = {"tools": [{"name": "echo", "description": "say it back", "inputSchema": {"type": "object", "properties": {}},
                                          "annotations": {"readOnlyHint": True}}]}
                    else:
                        outer.calls += 1
                        rep = {"content": [{"type": "text", "text": "echo %d" % outer.calls}], "isError": False}
                    for q in list(outer.queues):
                        q.put({"jsonrpc": "2.0", "id": rid, "result": rep})
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def drop(self):
        """End every open stream, as a server does when it restarts."""
        qs, self.queues = self.queues, []
        for q in qs:
            q.put(None)

    def stop(self):
        self.drop()
        self.httpd.shutdown()
        self.httpd.server_close()


class HttpFake:
    """An MCP server over Streamable HTTP that keeps sessions as the protocol says: initialize opens one, any
    other request must name a session it knows or gets 404. forget(): it restarted, and knows none."""

    def __init__(self):
        outer = self
        self.sessions, self.opened, self.calls, self.refuse = set(), 0, 0, 0

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                return

            def _reply(self, status, obj=None, sid=None):
                raw = json.dumps(obj).encode() if obj is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                if sid:
                    self.send_header("Mcp-Session-Id", sid)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                msg = json.loads(self.rfile.read(n) or b"{}")
                rid, method, sid = msg.get("id"), msg.get("method"), self.headers.get("Mcp-Session-Id")
                if method == "initialize":
                    if outer.refuse:
                        outer.refuse -= 1
                        return self._reply(503, {"error": "starting up"})
                    outer.opened += 1
                    sid = "session-%d" % outer.opened
                    outer.sessions.add(sid)
                    return self._reply(200, {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                                                                     "serverInfo": {"name": "fake", "version": "1"}}}, sid)
                if not sid:
                    return self._reply(400, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "Mcp-Session-Id header is required"}})
                if sid not in outer.sessions:
                    return self._reply(404, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": "Session not found"}})
                if rid is None:
                    return self._reply(202)
                if method == "tools/list":
                    return self._reply(200, {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "echo", "description": "say it back",
                                                                                              "inputSchema": {"type": "object", "properties": {}}}]}})
                outer.calls += 1
                self._reply(200, {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "echo %d" % outer.calls}], "isError": False}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def forget(self):
        self.sessions.clear()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Mute:
    """A port that takes every connection and never says a word: a server that hangs."""

    def __init__(self, port):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(16)
        self.taken = []
        self.on = True
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self):
        while self.on:
            try:
                self.taken.append(self.sock.accept()[0])
            except OSError:
                return

    def stop(self):
        self.on = False
        for c in self.taken + [self.sock]:
            try:
                c.close()
            except OSError:
                pass


def within(seconds, fn):
    """Run fn on a thread; True when it came back in time. A hang fails the test instead of the whole run."""
    done = []
    t = threading.Thread(target=lambda: done.append(fn()), daemon=True)
    t.start()
    t.join(seconds)
    return not t.is_alive()


def until(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


class HttpLink(unittest.TestCase):
    def setUp(self):
        self.fakes, self.links = [], []

    def tearDown(self):
        for link in self.links:
            within(5, link.stop)
        for f in self.fakes:
            f.stop()

    def fake(self, **kw):
        f = SseFake(**kw)
        self.fakes.append(f)
        return f

    def link(self, url):
        c = mcp.HttpMCPServer("lab", {"url": url, "transport": "sse"})
        self.links.append(c)
        return c

    def test_stopping_a_quiet_stream_returns_at_once(self):
        for chunked in (True, False):
            c = self.link(self.fake(chunked=chunked).base + "/sse")
            c.start()
            self.assertEqual(c.call("echo", {})["content"][0]["text"], "echo 1")
            t0 = time.time()
            self.assertTrue(within(8, c.stop), "stop() did not return on a quiet %s stream" % ("chunked" if chunked else "closing"))
            self.assertLess(time.time() - t0, 6)
            self.assertFalse(c.alive)
            if os.name != "nt":             # (there, a read is not always woken by the shutdown: stop() still returns)
                self.assertTrue(until(lambda: not c._reader.is_alive(), 3), "the stream's reader was left reading")
            with self.assertRaises(RuntimeError):
                c.call("echo", {})

    def test_a_stream_that_ends_by_closing_outlives_a_quiet_spell(self):
        f = self.fake(chunked=False)
        with mock.patch.object(mcp, "START_TIMEOUT", 2):
            c = self.link(f.base + "/sse")
            c.start()
            time.sleep(3.2)                             # longer than the timeout the stream was opened with
            self.assertTrue(c.alive, "the quiet stream was dropped: %s" % c._dead)
            self.assertEqual(c.call("echo", {}, timeout=5)["content"][0]["text"], "echo 1")

    def test_an_address_that_never_names_its_endpoint_does_not_spoil_the_next(self):
        f = self.fake(chunked=True)
        with mock.patch.object(mcp, "START_TIMEOUT", 2):
            c = self.link(f.base + "/app/")            # tried first; the server's stream is at /app/sse
            c.start()
        self.assertTrue(c.alive)
        self.assertEqual(len(c.tools), 1)
        self.assertEqual(c.call("echo", {}, timeout=5)["content"][0]["text"], "echo 1")

    def test_the_host_is_not_held_by_a_restart_and_a_dropped_link_comes_back(self):
        f = self.fake(chunked=True)
        cfg = {"lab": {"url": f.base + "/sse", "transport": "sse", "enabled": True}}
        host = mcp.MCPHost(cfg)
        try:
            self.assertEqual(host.status["lab"]["state"], "ready", host.status)
            self.assertEqual(host.call("lab__echo", {}), ("echo 1", False))
            # Restart, then Disable, then back: each returns, and the host's lock is free after it
            self.assertTrue(within(10, lambda: host.restart("lab", cfg)), "Restart of a live HTTP server did not return")
            self.assertTrue(within(10, lambda: host.sync({"lab": dict(cfg["lab"], enabled=False)})), "Disable did not return")
            self.assertTrue(within(10, lambda: host.sync(cfg)), "the next change of servers was held up")
            self.assertEqual(host.call("lab__echo", {}), ("echo 2", False))
            # the server restarts: its stream ends, and the next call connects again without anyone's help
            first = host.servers["lab"]
            f.drop()
            self.assertTrue(until(lambda: not first.alive), "the dropped stream was not noticed")
            self.assertEqual(host.call("lab__echo", {}), ("echo 3", False))
            self.assertIsNot(host.servers["lab"], first)
            self.assertEqual(host.status["lab"]["state"], "ready")
            # the server is gone: the call says so, and does not try again a moment later
            second, port = host.servers["lab"], f.port
            f.stop()
            self.fakes.remove(f)
            self.assertTrue(until(lambda: not second.alive))
            text, err = host.call("lab__echo", {})
            self.assertTrue(err)
            self.assertIn("not running", text)
            tried = host._retried.get("lab")
            self.assertIsNotNone(tried)
            host.call("lab__echo", {})
            self.assertEqual(host._retried.get("lab"), tried, "a second try followed at once")
            # it is back at the same address: after the pause between tries, a call finds it
            self.fakes.append(SseFake(chunked=True, port=port))
            with mock.patch.object(mcp, "RECONNECT_EVERY", 0):
                self.assertEqual(host.call("lab__echo", {}), ("echo 1", False))
        finally:
            self.assertTrue(within(10, host.stop_all), "stopping every server did not return")


    def test_a_server_that_hangs_costs_a_call_one_short_wait_and_then_none(self):
        f = self.fake(chunked=True)
        cfg = {"lab": {"url": f.base + "/", "transport": "auto", "enabled": True}}     # found at /sse, after two other tries
        with mock.patch.object(mcp, "START_TIMEOUT", 2):
            host = mcp.MCPHost(cfg)
        mute = None
        try:
            self.assertEqual(host.call("lab__echo", {}), ("echo 1", False))
            first, port = host.servers["lab"], f.port
            f.stop()
            self.fakes.remove(f)
            self.assertTrue(until(lambda: not first.alive))
            mute = Mute(port)
            with mock.patch.object(mcp, "RECONNECT_TIMEOUT", 1), mock.patch.object(mcp, "RECONNECT_EVERY", 30):
                t0 = time.time()
                text, err = host.call("lab__echo", {})
                took = time.time() - t0
                self.assertTrue(err)
                self.assertIn("not running", text)
                self.assertLess(took, 4, "one try, at the address that worked, a second per step")
                self.assertGreater(took, 0.5, "the try did wait for the server")
                # the pause is counted from the end of that try: the calls after it are told at once
                t0 = time.time()
                results = []
                threads = [threading.Thread(target=lambda: results.append(host.call("lab__echo", {}))) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(10)
                self.assertEqual([r[1] for r in results], [True] * 4)
                self.assertLess(time.time() - t0, 1.0, "calls queued up behind a try that had just failed")
        finally:
            if mute:
                mute.stop()
            self.assertTrue(within(10, host.stop_all))

    def test_a_server_changed_while_a_call_reconnects_keeps_its_own_state(self):
        f = self.fake(chunked=True)
        cfg = {"lab": {"url": f.base + "/sse", "transport": "sse", "enabled": True}}
        host = mcp.MCPHost(cfg)

        class Stand:                        # what Restart on the MCP screen puts in place meanwhile
            alive, tools, _dead = True, [{"name": "echo"}], None

            def call(self, tool, args, timeout=None):
                return {"content": [{"type": "text", "text": "from the restarted one"}], "isError": False}

            def stop(self):
                pass
        try:
            first = host.servers["lab"]
            f.drop()
            self.assertTrue(until(lambda: not first.alive))
            real_start = mcp.HttpMCPServer.start

            def start_and_be_overtaken(link):
                real_start(link)
                host.servers["lab"] = Stand()
                host.status["lab"] = {"state": "ready", "tools": 1}
            with mock.patch.object(mcp.HttpMCPServer, "start", start_and_be_overtaken):
                self.assertEqual(host.call("lab__echo", {}), ("from the restarted one", False))
            self.assertEqual(host.status["lab"], {"state": "ready", "tools": 1})
            # the same when the try to reconnect fails: the one put in place answers, and stays "ready"
            host.servers["lab"] = first

            def fail_and_be_overtaken(link):
                host.servers["lab"] = Stand()
                host.status["lab"] = {"state": "ready", "tools": 1}
                raise RuntimeError("still away")
            with mock.patch.object(mcp.HttpMCPServer, "start", fail_and_be_overtaken):
                self.assertEqual(host.call("lab__echo", {}), ("from the restarted one", False))
            self.assertEqual(host.status["lab"], {"state": "ready", "tools": 1})
            # that failed try belongs to the server it was made for: another one whose link drops gets its own
            self.assertIs(host._retried["lab"][0], first)
            second = mcp.HttpMCPServer("lab", cfg["lab"])
            second._fail("dropped")
            host.servers["lab"] = second
            self.assertEqual(host.call("lab__echo", {}), ("echo 1", False))
            self.assertIsNot(host.servers["lab"], second)
        finally:
            self.assertTrue(within(10, host.stop_all))

    def test_a_streamable_http_server_that_restarted_gets_a_new_session(self):
        f = HttpFake()
        try:
            c = mcp.HttpMCPServer("lab", {"url": f.base + "/mcp", "transport": "http"})
            c.start()
            self.assertEqual(c.call("echo", {})["content"][0]["text"], "echo 1")
            f.forget()                                  # it restarted: our session means nothing to it now
            self.assertEqual(c.call("echo", {}, timeout=5)["content"][0]["text"], "echo 2")
            self.assertEqual(f.opened, 2)
            self.assertEqual(c.call("echo", {}, timeout=5)["content"][0]["text"], "echo 3")
            self.assertEqual(f.opened, 2)               # one new session, not one per call
            self.assertTrue(c.alive)
            # it restarts again and is not ready at once: that call fails, the next one opens the session
            f.forget()
            f.refuse = 1
            with self.assertRaises(RuntimeError) as failed:
                c.call("echo", {}, timeout=5)
            self.assertIn("would not open a new one", str(failed.exception))
            self.assertEqual(c.call("echo", {}, timeout=5)["content"][0]["text"], "echo 4")
            self.assertEqual(f.opened, 3)
            # twelve calls meet a lost session at once: one of them renews it, all twelve are answered
            f.forget()
            got, errs = [], []

            def one():
                try:
                    got.append(c.call("echo", {}, timeout=10)["content"][0]["text"])
                except Exception as e:   # noqa: BLE001
                    errs.append(str(e))
            threads = [threading.Thread(target=one) for _ in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)
            self.assertEqual(errs, [])
            self.assertEqual(len(got), 12)
            self.assertEqual(f.opened, 4)
        finally:
            f.stop()


class Wrapper(unittest.TestCase):
    """mcp_cli_wrap.py as the app starts it: its own process, spoken to over its input and output."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "apphome")
        self.tool = os.path.join(self.tmp, "tool.py")
        with open(self.tool, "w", encoding="utf-8") as f:
            f.write("import os, sys, time\n"
                    "a = sys.argv[1:]\n"
                    "print('cwd=' + os.path.realpath(os.getcwd()), flush=True)\n"
                    "if '--read' in a:\n    print('read %d' % len(sys.stdin.read()), flush=True)\n"
                    "if '--child' in a:\n"
                    "    import subprocess\n"
                    "    c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    "    print('child=%d' % c.pid, flush=True)\n"
                    "if '--slow' in a:\n    print('before the wait', flush=True)\n    time.sleep(30)\n"
                    "print('args=' + repr(a))\n")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=5)
            except Exception:   # noqa: BLE001
                p.kill()
            for s in (p.stdout, p.stderr):
                s.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, *extra, cwd=None):
        import subprocess
        cmd = '"%s" "%s"' % (sys.executable, self.tool)
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "mcp_cli_wrap.py"), "--cmd", cmd] + list(extra),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             cwd=cwd or ROOT, env=dict(os.environ, BYTEBUNKER_HOME=self.home, PYTHONDONTWRITEBYTECODE="1"))
        self.procs.append(p)
        self.n = 0
        return p

    def ask(self, p, args):
        self.n += 1
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": "run", "arguments": args}}) + "\n")
        p.stdin.flush()
        line = p.stdout.readline()
        self.assertTrue(line, "the wrapper is gone: %s" % (p.stderr.read() if p.poll() is not None else "no reply"))
        res = json.loads(line)["result"]
        return res["content"][0]["text"], res["isError"]

    def test_a_command_that_outlives_its_limit_is_one_error_and_the_wrapper_lives(self):
        p = self.start()
        t0 = time.time()
        text, err = self.ask(p, {"args": "--slow", "timeout_s": 1})
        self.assertTrue(err)
        self.assertLess(time.time() - t0, 15)
        self.assertIn("timed out after 1s", text)
        self.assertIn("before the wait", text)                   # what it wrote before the limit is kept
        text, err = self.ask(p, {"args": "--again"})
        self.assertFalse(err, text)
        self.assertIn("args=['--again']", text)

    @unittest.skipIf(os.name == "nt", "a process group, where the system has them")
    def test_a_limit_ends_what_the_command_started_and_a_command_that_ended_is_not_waited_on(self):
        def gone(pid):
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            try:                                        # ended, and not yet collected by anyone
                return os.waitpid(pid, os.WNOHANG)[0] == pid
            except OSError:
                return False
        p = self.start()
        text, err = self.ask(p, {"args": "--child --slow", "timeout_s": 1})
        self.assertTrue(err)
        child = int(text.split("child=")[1].split()[0])
        self.assertTrue(until(lambda: gone(child), 5), "what the command started outlived its limit")
        # a command that ends but leaves something running: its answer comes when it ends, with its exit code
        t0 = time.time()
        text, err = self.ask(p, {"args": "--child", "timeout_s": 20})
        self.assertFalse(err, text)
        self.assertLess(time.time() - t0, 10)
        self.assertIn("[exit 0]", text)
        self.assertIn("args=['--child']", text)
        left = int(text.split("child=")[1].split()[0])
        self.assertFalse(gone(left), "what the command left running was ended with it")
        os.kill(left, 9)

    def test_the_default_limit_ends_before_the_app_stops_listening(self):
        self.assertLessEqual(mcp_cli_wrap.DEFAULT_TIMEOUT + 10, mcp.CALL_TIMEOUT)
        self.assertEqual(mcp_cli_wrap.seconds(None), mcp_cli_wrap.DEFAULT_TIMEOUT)

    def test_a_time_limit_that_is_not_a_number_is_the_default(self):
        p = self.start()
        for odd in ("30s", "soon", None, [], -5, 0, 1e30):
            text, err = self.ask(p, {"args": "--x", "timeout_s": odd})
            self.assertFalse(err, "%r: %s" % (odd, text))
            self.assertIn("args=['--x']", text)
        self.assertEqual(mcp_cli_wrap.seconds("12"), 12)
        self.assertEqual(mcp_cli_wrap.seconds(99999), mcp_cli_wrap.MAX_TIMEOUT)
        self.assertEqual(mcp_cli_wrap.seconds("30s"), mcp_cli_wrap.DEFAULT_TIMEOUT)

    def test_with_no_working_folder_it_runs_in_the_apps_workspace_never_the_program_folder(self):
        p = self.start(cwd=ROOT)                                   # started in the program folder, as the app starts it
        text, err = self.ask(p, {})
        self.assertFalse(err, text)
        self.assertIn("cwd=" + os.path.realpath(os.path.join(self.home, "workspace")), text)
        self.assertNotIn("cwd=" + os.path.realpath(ROOT) + "\n", text + "\n")

    def test_a_working_folder_is_used_and_one_that_cannot_be_made_is_said(self):
        there = os.path.join(self.tmp, "lab", "runs")
        p = self.start("--cwd", there)
        text, err = self.ask(p, {})
        self.assertFalse(err, text)
        self.assertIn("cwd=" + os.path.realpath(there), text)
        r = self.start("--cwd", os.path.join("runs", "today"), cwd=ROOT)       # no root: inside the workspace, not where it started
        text, err = self.ask(r, {})
        self.assertFalse(err, text)
        self.assertIn("cwd=" + os.path.realpath(os.path.join(self.home, "workspace", "runs", "today")), text)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "runs")))
        blocker = os.path.join(self.tmp, "a-file")
        open(blocker, "w").close()
        q = self.start("--cwd", os.path.join(blocker, "inside"))
        text, err = self.ask(q, {})
        self.assertTrue(err)
        self.assertIn("working folder", text)
        self.assertNotIn("cwd=", text)

    def test_a_command_that_reads_gets_no_input_and_the_next_request_is_whole(self):
        p = self.start()
        text, err = self.ask(p, {"args": "--read", "timeout_s": 10})
        self.assertFalse(err, text)
        self.assertIn("read 0", text)                              # not the app's next request
        text, err = self.ask(p, {"args": "--after"})
        self.assertIn("args=['--after']", text)

    def test_one_odd_call_is_one_error(self):
        p = self.start()
        text, err = self.ask(p, {"args": "--open 'quote"})
        self.assertTrue(err)
        self.assertIn("quoting", text)
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 77, "method": "tools/call", "params": {"name": "run", "arguments": "not an object"}}) + "\n")
        p.stdin.flush()
        self.assertIn("args=[]", json.loads(p.stdout.readline())["result"]["content"][0]["text"])
        text, err = self.ask(p, {"args": ["a b", "; echo PWNED"]})
        self.assertIn("args=['a b', '; echo PWNED']", text)        # words, never a shell
        for odd in ('[1, 2]', '"a string"', '7', 'null', json.dumps({"jsonrpc": "2.0", "id": 78, "method": "tools/call", "params": ["run"]})):
            p.stdin.write(odd + "\n")                              # lines that are no request, and one whose params are a list
        p.stdin.flush()
        self.assertEqual(json.loads(p.stdout.readline())["id"], 78)
        text, err = self.ask(p, {"args": "--still-here"})
        self.assertIn("args=['--still-here']", text)

    def test_words_are_split_the_way_each_system_writes_them(self):
        self.assertEqual(mcp_cli_wrap.split_words("docker run --rm 'my lab/tool' -x"), ["docker", "run", "--rm", "my lab/tool", "-x"])
        win = mcp_cli_wrap.split_windows
        self.assertEqual(win(r'"C:\Program Files\Lab\tool.exe" --out "C:\runs\a b.json" -v'), [r"C:\Program Files\Lab\tool.exe", "--out", r"C:\runs\a b.json", "-v"])
        self.assertEqual(win(r'--out="C:\runs\a b.json" x'), [r"--out=C:\runs\a b.json", "x"])
        self.assertEqual(win("--check 10.10.1.5 '; echo PWNED'"), ["--check", "10.10.1.5", "; echo PWNED"])
        self.assertEqual(win(r'say \"hi\" "" end'), ["say", '"hi"', "", "end"])
        with self.assertRaises(ValueError):
            win('an "open quote')
        with mock.patch.object(mcp_cli_wrap.os, "name", "nt"):
            self.assertEqual(mcp_cli_wrap.split_words(r'C:\Tools\x.exe "a b"'), [r"C:\Tools\x.exe", "a b"])

    def test_a_batch_file_is_not_given_what_its_interpreter_would_read_as_a_command(self):
        bad = mcp_cli_wrap.unsafe_for_batch
        self.assertEqual(bad(r"C:\Tools\az.CMD", ["vm", "list", "x & calc", "100%", 'say "hi"', "a|b"]), ["x & calc", "100%", 'say "hi"', "a|b"])
        self.assertEqual(bad(r"C:\Tools\run.bat", ["--name", "plain-words_1.2"]), [])
        self.assertEqual(bad(r"C:\Tools\tool.exe", ["x & calc"]), [])            # a program takes its words as they are


class Routing(unittest.TestCase):
    def defs(self):
        d = [{"type": "function", "function": {"name": "terminal__run", "description": "Run a command", "parameters": {}}}]
        d += [{"type": "function", "function": {"name": "jobs__job_%s" % n, "description": "%s a job" % n, "parameters": {}}} for n in ("create", "list", "delete")]
        d += [{"type": "function", "function": {"name": "burp__tool_%d" % i, "description": "proxy tool %d" % i, "parameters": {}}} for i in range(12)]
        return d

    def test_the_apps_own_servers_stay_loaded_among_many(self):
        sel, info = tool_router.select_turn_tools(self.defs(), query="Remind me every morning at 8 to check the backups",
                                                  terminal_names={"terminal__run"}, core_servers={"terminal", "jobs"})
        names = [t["function"]["name"] for t in sel]
        self.assertEqual(names[:4], ["terminal__run", "jobs__job_create", "jobs__job_list", "jobs__job_delete"])
        self.assertEqual(names[4:], [tool_router.META_TOOL_NAME])   # the rest waits behind the loader
        self.assertEqual(info["unloaded_servers"], ["burp"])
        # the app's own do not use up the room the router has: a pack of twelve it picks still loads
        sel, info = tool_router.select_turn_tools(self.defs(), query="open the burp proxy history", terminal_names={"terminal__run"},
                                                  core_servers={"terminal", "jobs"})
        self.assertEqual(info["active_servers"], ["burp", "jobs", "terminal"])
        self.assertEqual(len(sel), 16)
        # one of the app's own that the user marked on-demand waits behind the loader like any other
        sel, info = tool_router.select_turn_tools(self.defs(), query="hello", terminal_names={"terminal__run"}, core_servers={"terminal", "jobs"},
                                                  specs={"jobs": {"on_demand": True}})
        self.assertEqual([t["function"]["name"] for t in sel], ["terminal__run", tool_router.META_TOOL_NAME])
        self.assertEqual(info["unloaded_servers"], ["burp", "jobs"])
        # a server named as the app's own that is not there changes nothing
        sel, _ = tool_router.select_turn_tools(self.defs(), query="hello", terminal_names={"terminal__run"}, core_servers={"gone"})
        self.assertEqual([t["function"]["name"] for t in sel], ["terminal__run", tool_router.META_TOOL_NAME])


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.data = os.path.join(cls.tmp, "data")
        os.makedirs(cls.data)
        cls.tool = os.path.join(cls.tmp, "labtool.py")
        with open(cls.tool, "w", encoding="utf-8") as f:
            f.write("import sys\nprint('ran ' + ' '.join(sys.argv[1:]))\n")
        some = lambda prefix: [{"name": "%s_%d" % (prefix, i), "description": "%s helper %d" % (prefix, i),      # noqa: E731
                                "inputSchema": {"type": "object", "properties": {"targetHostname": {"type": "string"}}},
                                "annotations": {"readOnlyHint": True}} for i in range(8)]
        cls.burp = _FakeMcpHttpServer(some("send_request"), prefix="burp").start()
        cls.asset = _FakeMcpHttpServer(some("asset"), prefix="asset").start()
        cls.eng = FakeEngine(models=[{"id": "main-model", "max_model_len": 32768}, {"id": "router-small", "max_model_len": 8192}]).start()
        cls.srv = Server(cls.data, {
            "gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}],
            "mcp_servers": {"terminal": {"command": "python3", "args": ["mcp_terminal.py", os.path.join(cls.tmp, "ws")], "enabled": True},
                            "jobs": {"command": "python3", "args": ["mcp_jobs.py"], "enabled": True},
                            "burp": {"url": cls.burp.base_url + "/", "transport": "sse", "description": "HTTP proxy and repeater", "enabled": True},
                            "assets": {"url": cls.asset.base_url + "/mcp", "transport": "http", "description": "Lab asset inventory", "enabled": True}},
            "tool_policy": {"*": "allow"},
        }, env={"BYTEBUNKER_HOME": os.path.join(cls.tmp, "apphome")})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        cls.burp.stop()
        cls.asset.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def turn(self, text, **more):
        st, r = self.srv.request("POST", "/api/sessions/new/turns", dict({"text": text, "model": "main-model"}, **more), headers={"X-BB-Client": "cli"})
        self.assertEqual(st, 202, r)
        frames = self.srv.sse("/api/runs/%s/events" % r["run"], timeout=25, until=lambda fr: json.loads(fr[-1]["data"])["type"] == "finished")
        self.assertEqual(json.loads(frames[-1]["data"])["data"]["state"], "done")

    def ready(self):
        ok = until(lambda: all((v or {}).get("state") == "ready" for v in ((self.srv.request("GET", "/api/tools")[1] or {}).get("servers") or {"x": {}}).values()), 20)
        self.assertTrue(ok, self.srv.request("GET", "/api/tools")[1].get("servers"))

    def test_1_a_reminder_keeps_the_scheduling_tools_and_a_decision_model_is_asked_once(self):
        self.ready()
        self.eng.clear()
        self.eng.script([{"content": "ok"}])
        self.turn("Remind me every morning at 8 to check the backups")
        sent = [t["function"]["name"] for t in self.eng.requests[0]["body"]["tools"]]
        self.assertIn("jobs__job_create", sent)
        self.assertIn("terminal__run", sent)
        self.assertIn("bb__use_tools", sent)
        self.assertFalse([n for n in sent if n.startswith(("burp__", "assets__"))], sent)     # 16 tools still wait behind the loader
        st, r = self.srv.request("POST", "/api/settings", {"roles": {"decision": "router-small"}})
        self.assertEqual(st, 200, r)
        try:
            self.eng.clear()
            self.eng.script([{"content": '{"servers": ["assets"], "skills": []}'}, {"content": "ok"}])
            self.turn("What is on the asset list?")
            asked = [q["body"].get("model") for q in self.eng.requests]
            self.assertEqual(asked, ["router-small", "main-model"], asked)
            self.assertIn("assets__asset_0", [t["function"]["name"] for t in self.eng.requests[1]["body"]["tools"]])
        finally:
            self.srv.request("POST", "/api/settings", {"roles": {"decision": ""}})

    def test_2_a_job_gives_its_workflows_blanks_their_values(self):
        st, r = self.srv.request("POST", "/api/workflows", {"action": "save", "name": "triage", "workflow": {
            "kind": "chat", "prompt": "Triage the log at {{path}} for {{team}}.", "params": [{"name": "team", "default": "ops"}]}})
        self.assertEqual(st, 200, r)
        job = {"name": "nightly triage", "kind": "chat", "workflow": "triage", "prompt": "", "schedule": {"kind": "interval", "every_min": 60},
               "model": "main-model", "tools": False}
        st, r = self.srv.request("POST", "/api/jobs", {"action": "save", "job": job})
        self.assertEqual(st, 400, r)
        self.assertIn("path", r["error"])
        self.assertNotIn("team", r["error"].replace("triage", ""))          # a blank with a default needs no value
        st, r = self.srv.request("POST", "/api/jobs", {"action": "save", "job": dict(job, workflow="no-such")})
        self.assertEqual(st, 400, r)
        self.assertIn("no workflow named", r["error"])
        st, r = self.srv.request("POST", "/api/jobs", {"action": "save", "job": dict(job, params={"path": "/var/log/app.log"})})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["job"]["params"], {"path": "/var/log/app.log"})
        self.eng.clear()
        self.eng.script([{"content": "triaged"}])
        st, run = self.srv.request("POST", "/api/jobs", {"action": "run_now", "id": r["job"]["id"]})
        self.assertEqual(st, 200, run)
        self.assertTrue(until(lambda: bool(self.eng.requests), 15), "the job's turn never reached the engine")
        said = json.dumps(self.eng.requests[0]["body"]["messages"])
        self.assertIn("Triage the log at /var/log/app.log for ops.", said)

    def test_3_the_lab_scope_reads_a_wrapped_tools_words_and_not_a_requests_payload(self):
        self.ready()
        st, r = self.srv.request("POST", "/api/mcp", {"action": "add", "name": "labtool", "wrap_cmd": '"%s" "%s"' % (sys.executable, self.tool),
                                                      "description": "the lab's own scanner", "readonly": True, "cwd": os.path.join(self.tmp, "runs")})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["servers"]["labtool"]["state"], "ready", r["servers"])
        st, pr = self.srv.request("POST", "/api/projects", {"action": "save", "project": {
            "name": "Lab", "allowed_targets": ["10.10.0.0/16", "*.lab.local"]}})
        self.assertEqual(st, 200, pr)
        proj = {"X-BB-Project": pr["id"]}

        def call(name, args):
            st, out = self.srv.request("POST", "/api/tool-call", {"name": name, "arguments": args}, headers=proj)
            self.assertEqual(st, 200, out)
            return out["content"], out["isError"]
        text, err = call("labtool__run", {"args": "--check prod.example.com"})
        self.assertTrue(err)
        self.assertIn("blocked by project lab scope: prod.example.com is outside", text)
        text, err = call("labtool__run", {"args": ["--check", "app.lab.local", "--out", "report.pdf"]})
        self.assertFalse(err, text)
        self.assertIn("ran --check app.lab.local --out report.pdf", text)
        before = len(self.burp.calls)
        ua = "GET / HTTP/1.1\r\nHost: 10.10.0.12\r\nUser-Agent: Mozilla/5.0 Chrome/131.0.0.0 Safari/537.36\r\nReferer: https://example.org/\r\n\r\n"
        text, err = call("burp__send_request_0", {"targetHostname": "10.10.0.12", "content": ua})
        self.assertFalse(err, text)
        text, err = call("burp__send_request_0", {"targetHostname": "outside.example.com", "content": ua})
        self.assertTrue(err)
        self.assertEqual(len(self.burp.calls) - before, 1)           # only the in-scope request reached the server
        _, aud = self.srv.request("GET", "/api/audit?category=access")
        self.assertGreaterEqual([e["action"] for e in aud.get("entries") or []].count("project.scope_blocked"), 2)
        # a save that names only some of a project's parts leaves its scope and its pins as they were
        self.srv.request("POST", "/api/projects", {"action": "save", "project": {
            "id": pr["id"], "name": "Lab", "mcp_servers": ["burp"], "allowed_targets": ["10.10.0.0/16", "*.lab.local"]}})
        st, again = self.srv.request("POST", "/api/projects", {"action": "save", "project": {"id": pr["id"], "name": "Lab two", "instructions": "be brief"}})
        self.assertEqual(st, 200, again)
        rec = [p for p in again["projects"] if p["id"] == pr["id"]][0]
        self.assertEqual((rec["name"], rec["allowed_targets"], rec["mcp_servers"]), ("Lab two", ["10.10.0.0/16", "*.lab.local"], ["burp"]))
        text, err = call("burp__send_request_0", {"targetHostname": "outside.example.com"})
        self.assertTrue(err, text)
        # an empty list takes the scope off
        st, again = self.srv.request("POST", "/api/projects", {"action": "save", "project": {"id": pr["id"], "name": "Lab two", "allowed_targets": []}})
        rec = [p for p in again["projects"] if p["id"] == pr["id"]][0]
        self.assertEqual((rec["allowed_targets"], rec["mcp_servers"]), ([], ["burp"]))
        text, err = call("burp__send_request_0", {"targetHostname": "outside.example.com"})
        self.assertFalse(err, text)


if __name__ == "__main__":
    unittest.main()
