"""mcp.py: concurrent calls, dead servers, selective restarts, pings, cancels."""
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mcp  # noqa: E402

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakes", "fake_mcp.py")


def spec(extra_env=None, tag="a"):
    return {"command": sys.executable, "args": [FAKE, "--tag", tag], "env": dict(extra_env or {}), "enabled": True}


class Concurrency(unittest.TestCase):
    def setUp(self):
        self.host = mcp.MCPHost({"f": spec()})
        self.assertEqual(self.host.status["f"]["state"], "ready", self.host.status)

    def tearDown(self):
        self.host.stop_all()

    def test_hundred_overlapping_calls_each_get_their_own_reply(self):
        results, errors = {}, []

        def worker(k):
            for j in range(5):
                text, err = self.host.call("f__echo", {"text": "%d-%d" % (k, j)})
                if err:
                    errors.append(text)
                results["%d-%d" % (k, j)] = text
        threads = [threading.Thread(target=worker, args=(k,)) for k in range(20)]
        t0 = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 100)
        for key, text in results.items():
            self.assertEqual(text, "echo:" + key)
        self.assertLess(time.time() - t0, 20)

    def test_a_dead_server_fails_pending_calls_at_once(self):
        out = {}
        t = threading.Thread(target=lambda: out.update(slow=self.host.call("f__slow", {"seconds": 30})))
        t.start()
        time.sleep(0.3)
        t0 = time.time()
        text, err = self.host.call("f__crash", {})
        t.join(10)
        self.assertFalse(t.is_alive(), "the pending slow call should fail as soon as the server dies")
        self.assertTrue(out["slow"][1])
        self.assertLess(time.time() - t0, 5)
        text, err = self.host.call("f__echo", {"text": "x"})
        self.assertTrue(err)
        self.assertIn("not running", text)

    def test_server_ping_is_answered(self):
        text, err = self.host.call("f__ping_client", {})
        self.assertEqual((text, err), ("pong-ok", False))

    def test_annotations(self):
        self.assertEqual(self.host.tool_annotations("f__echo"), {"readOnlyHint": True})
        self.assertEqual(self.host.tool_annotations("f__nope"), {})


class TheAppsToken(unittest.TestCase):
    """BB_CONSOLE_TOKEN goes to the app's own jobs server and to nothing else. Nothing is started here:
    what would be is looked at."""

    def launched(self, spec, frozen=None):
        seen = {}

        def popen(cmd, **kw):
            seen.update(cmd=cmd, token=(kw.get("env") or {}).get("BB_CONSOLE_TOKEN"))
            raise OSError("not started in a test")
        old = (mcp.APP_TOKEN, mcp.subprocess.Popen, getattr(sys, "frozen", None), sys.executable)
        mcp.APP_TOKEN, mcp.subprocess.Popen = "the-app-token", popen
        if frozen:
            sys.frozen, sys.executable = True, frozen
        try:
            mcp.MCPServer("x", dict(spec)).start()
        except OSError:
            pass
        finally:
            mcp.APP_TOKEN, mcp.subprocess.Popen, sys.executable = old[0], old[1], old[3]
            if frozen and old[2] is None:
                del sys.frozen
        return seen["token"]

    def test_the_jobs_server_gets_it_however_its_command_was_written(self):
        app = os.path.join(tempfile.gettempdir(), "ByteBunker")
        for command, args, frozen in (("python3", ["mcp_jobs.py"], None),                 # as the app writes it
                                      ("python3", ["mcp_jobs.py"], app),                  # ... in the packaged app
                                      ("py", ["mcp_jobs.py"], None), ("py", ["-3", "mcp_jobs.py"], None),
                                      ("python3", ["-u", "mcp_jobs.py"], None), ("python3", ["-u", "./mcp_jobs.py"], None),
                                      (app, ["--mcp", "mcp_jobs.py"], app)):               # the app's own binary
            self.assertEqual(self.launched({"command": command, "args": args}, frozen), "the-app-token", (command, args))

    def test_nothing_else_gets_it(self):
        app = os.path.join(tempfile.gettempdir(), "ByteBunker")
        elsewhere = os.path.join(tempfile.gettempdir(), "mcp_jobs.py")
        for spec, frozen in (({"command": "python3", "args": ["mcp_jobs.py"], "_plugin": "p"}, None),      # a plugin's
                             ({"command": "py", "args": ["mcp_jobs.py"], "_plugin": "p"}, None),
                             ({"command": app, "args": ["--mcp", "mcp_jobs.py"], "_plugin": "p"}, app),
                             ({"command": "node", "args": ["x.js", "mcp_jobs.py"]}, None),                   # it only names it
                             ({"command": "uv", "args": ["run", "mcp_jobs.py"]}, None),
                             ({"command": "python3", "args": ["other.py", "mcp_jobs.py"]}, None),
                             ({"command": "python3", "args": ["-c", "import os", "mcp_jobs.py"]}, None),
                             ({"command": "python3", "args": ["-u", elsewhere]}, None),                      # a copy elsewhere
                             ({"command": app + "-other", "args": ["--mcp", "mcp_jobs.py"]}, app),           # another binary
                             ({"command": app, "args": ["--mcp", "mcp_jobs.py"]}, None),                     # not this app (run from source)
                             ({"command": "python3", "args": ["mcp_terminal.py"]}, None),
                             ({"command": "python3", "args": ["mcp_jobs.py"], "env": {"BB_CONSOLE_TOKEN": "mine"}, "_plugin": "p"}, None)):
            self.assertNotEqual(self.launched(spec, frozen), "the-app-token", spec)


class Timeouts(unittest.TestCase):
    def test_timeout_cancels_on_the_server(self):
        log = tempfile.NamedTemporaryFile(delete=False)
        log.close()
        host = mcp.MCPHost({"f": spec({"FAKE_MCP_LOG": log.name})})
        try:
            s = host.servers["f"]
            with self.assertRaises(TimeoutError):
                s.call("slow", {"seconds": 3}, timeout=0.5)
            # the cancel reaches the server soon, not at once: a slow runner (Windows CI) needs more than 0.3 s
            seen = ""
            for _ in range(50):
                with open(log.name) as f:
                    seen = f.read()
                if '"reason": "timeout"' in seen:
                    break
                time.sleep(0.1)
            self.assertIn('"reason": "timeout"', seen)
            text, err = host.call("f__echo", {"text": "still alive"})
            self.assertEqual(text, "echo:still alive")
        finally:
            host.stop_all()
            os.unlink(log.name)


class Sync(unittest.TestCase):
    def test_only_what_changed_restarts(self):
        cfg = {"a": spec(tag="a"), "b": spec(tag="b"), "c": spec(tag="c")}
        host = mcp.MCPHost(cfg)
        try:
            pids = {n: s.proc.pid for n, s in host.servers.items()}
            cfg2 = {"a": spec(tag="a"),                       # unchanged: keeps running
                    "b": spec({"X": "1"}, tag="b"),           # edited: restarts
                    "c": dict(spec(tag="c"), enabled=False),  # disabled: stops
                    "d": spec(tag="d")}                       # added: starts
            st = host.sync(cfg2)
            self.assertEqual(host.servers["a"].proc.pid, pids["a"])
            self.assertNotEqual(host.servers["b"].proc.pid, pids["b"])
            self.assertNotIn("c", host.servers)
            self.assertEqual(st["c"]["state"], "disabled")
            self.assertEqual(st["d"]["state"], "ready")
            host.restart("a", cfg2)
            self.assertNotEqual(host.servers["a"].proc.pid, pids["a"])
            st = host.sync({"a": cfg2["a"]})                  # removed ones disappear
            self.assertEqual(sorted(st), ["a"])
            self.assertEqual(sorted(host.servers), ["a"])
        finally:
            host.stop_all()

    def test_a_server_that_fails_to_start_reports_why(self):
        host = mcp.MCPHost({"bad": {"command": sys.executable, "args": ["-c", "import sys; sys.exit(2)"], "env": {}}})
        try:
            self.assertEqual(host.status["bad"]["state"], "error")
            self.assertTrue(host.status["bad"]["error"])
        finally:
            host.stop_all()


class WhatItSaid(unittest.TestCase):
    """A server that cannot start says why, in its own words; one that writes
    a lot to stderr is not stalled by it; the folder it needs is made."""

    def test_a_server_that_fails_says_what_it_said(self):
        code = ("import sys; sys.stderr.write('Warning: Cannot access directory /nowhere, skipping\\n"
                "Error: None of the specified directories are accessible\\n'); sys.exit(1)")
        host = mcp.MCPHost({"fs": {"command": sys.executable, "args": ["-c", code], "env": {}}})
        try:
            st = host.status["fs"]
            self.assertEqual(st["state"], "error")
            self.assertIn("exited (1): Warning: Cannot access directory /nowhere, skipping", st["error"])
            self.assertIn("None of the specified directories are accessible", st["error"])
        finally:
            host.stop_all()

    def test_a_noisy_server_is_not_stalled_by_its_stderr(self):
        code = ("import runpy, sys; sys.stderr.write('x' * 300000 + '\\n'); sys.stderr.flush(); "
                "sys.argv = [%r, '--tag', 'n']; runpy.run_path(%r, run_name='__main__')" % (FAKE, FAKE))
        host = mcp.MCPHost({"n": {"command": sys.executable, "args": ["-c", code], "env": {}}})
        try:
            self.assertEqual(host.status["n"]["state"], "ready", host.status)
        finally:
            host.stop_all()

    def test_the_folder_a_catalog_server_needs_is_made(self):
        tmp = tempfile.mkdtemp()
        folder = os.path.join(tmp, "projects", "deep")
        # laid out like the catalog's filesystem entry: the root is the third argument
        host = mcp.MCPHost({"fs": {"command": sys.executable, "args": [FAKE, "--tag", folder], "env": {},
                                   "catalog": "filesystem"}})
        try:
            self.assertEqual(host.status["fs"]["state"], "ready", host.status)
            self.assertTrue(os.path.isdir(folder))
            self.assertEqual(host.status["fs"]["created"], [folder])
        finally:
            host.stop_all()
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
