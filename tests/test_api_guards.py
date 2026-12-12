"""The API's guards, end to end on a real server: a tool call and its policy, request bodies,
files put in Downloads, the retention setting, what is shown of an MCP server's secrets, the
token check while the app shuts down, and the URL a git host is connected with."""
import base64
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

from test_api import Server  # noqa: E402

JOBS = {"command": sys.executable, "args": [os.path.join(ROOT, "mcp_jobs.py")], "enabled": True}


def headers(srv, extra=""):
    return "Host: 127.0.0.1:%d\r\nX-BB-Token: %s\r\n%s" % (srv.port, srv.token, extra)


def pending(srv):
    return srv.request("GET", "/api/approvals")[1]["pending"]


def wait_for(what, seconds=10):
    deadline = time.time() + seconds
    while time.time() < deadline:
        got = what()
        if got:
            return got
        time.sleep(0.05)
    return what()


class ToolCallTest(unittest.TestCase):
    """POST /api/tool-call with the app's own jobs server: what runs, what asks, what is refused."""

    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"mcp_servers": {"jobs": JOBS},
                                    "tool_policy": {"jobs__job_delete": "deny"},
                                    "profiles": {"Locked": {"tool_policy": {"jobs__*": "deny"}}}})
        ready = lambda: ((cls.srv.request("GET", "/api/tools")[1].get("servers") or {}).get("jobs") or {}).get("state") == "ready"
        assert wait_for(ready, 30), "the jobs server did not start"

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def call(self, body, timeout=8):
        """The call as a client makes it. A call that waits on a question nobody answers times out here."""
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=timeout)
        try:
            c.request("POST", "/api/tool-call", body=json.dumps(body),
                      headers={"Host": "127.0.0.1:%d" % self.srv.port, "X-BB-Token": self.srv.token,
                               "Content-Type": "application/json"})
            return json.loads(c.getresponse().read())
        finally:
            c.close()

    def test_the_job_tools_that_only_read_answer_at_once(self):
        out = self.call({"name": "jobs__job_list", "arguments": {}})        # what the desktop build's smoke check sends
        self.assertEqual(out, {"content": "no jobs scheduled", "isError": False})
        out = self.call({"name": "jobs__job_runs", "arguments": {"id": "nope"}})
        self.assertNotIn("did not allow", str(out["content"]))
        self.assertEqual(pending(self.srv), [])
        # a job tool that changes something still asks first
        got = {}
        t = threading.Thread(target=lambda: got.update(out=self.call({"name": "jobs__job_toggle", "arguments": {"id": "nope"}}, 20)))
        t.start()
        asked = wait_for(lambda: pending(self.srv))
        self.assertEqual([a["tool"] for a in asked], ["jobs__job_toggle"])
        self.srv.request("POST", "/api/approvals", {"id": asked[0]["id"], "decision": "deny"})
        t.join(20)
        self.assertEqual(got["out"], {"content": "the user did not allow this call", "isError": True})

    def test_a_tool_the_host_does_not_know_fails_at_once(self):
        self.assertEqual(self.call({"name": "nope__missing", "arguments": {}}),
                         {"content": "no such MCP server: nope", "isError": True})
        self.assertEqual(self.call({"name": "nosuchtool"}), {"content": "unknown tool: nosuchtool", "isError": True})
        self.assertEqual(pending(self.srv), [])                            # and no question was put to anyone

    def test_a_deny_from_the_config_or_the_profile_is_final(self):
        denied = {"content": "this tool is turned off here (its policy is deny)", "isError": True}
        lift = {"jobs__job_delete": "allow", "jobs__job_list": "allow", "*": "allow"}
        # the config's deny, and a request that brings its own allow
        self.assertEqual(self.call({"name": "jobs__job_delete", "arguments": {"id": "nope"}}), denied)
        self.assertEqual(self.call({"name": "jobs__job_delete", "arguments": {"id": "nope"}, "tool_policy": lift}), denied)
        # the profile's deny, the same
        self.assertEqual(self.call({"name": "jobs__job_list", "arguments": {}, "profile": "Locked"}), denied)
        self.assertEqual(self.call({"name": "jobs__job_list", "arguments": {}, "profile": "Locked", "tool_policy": lift}), denied)
        # a request can still be stricter than the app ...
        self.assertEqual(self.call({"name": "jobs__job_list", "arguments": {}, "tool_policy": {"jobs__job_list": "deny"}}), denied)
        # ... and can still answer an ask itself
        out = self.call({"name": "jobs__job_toggle", "arguments": {"id": "nope"}, "tool_policy": {"jobs__job_toggle": "allow"}})
        self.assertNotIn("did not allow", str(out["content"]))
        self.assertNotIn("policy is deny", str(out["content"]))
        self.assertEqual(pending(self.srv), [])

    def test_a_caller_who_leaves_takes_its_question_with_it(self):
        body = json.dumps({"name": "jobs__job_toggle", "arguments": {"id": "nope"}}).encode()
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=10)
        s.sendall(("POST /api/tool-call HTTP/1.1\r\n" + headers(self.srv, "Content-Type: application/json\r\n"
                                                                 "Content-Length: %d\r\n" % len(body)) + "\r\n").encode() + body)
        asked = wait_for(lambda: pending(self.srv))
        self.assertEqual(len(asked), 1, asked)
        s.close()                                                           # the caller gives up
        self.assertTrue(wait_for(lambda: not pending(self.srv), 5), "the question stayed up after its caller left")
        # the card is gone for good: an answer now is an answer to nothing, and nothing runs
        st, out = self.srv.request("POST", "/api/approvals", {"id": asked[0]["id"], "decision": "allow"})
        self.assertEqual(st, 409, out)
        # a caller who left just before the yes: its call (one that would file a job) does not run either
        body = json.dumps({"name": "jobs__job_create", "arguments": {"name": "ghost", "prompt": "p", "every_min": 60}}).encode()
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=10)
        s.sendall(("POST /api/tool-call HTTP/1.1\r\n" + headers(self.srv, "Content-Type: application/json\r\n"
                                                                 "Content-Length: %d\r\n" % len(body)) + "\r\n").encode() + body)
        asked = wait_for(lambda: pending(self.srv))
        s.close()
        self.srv.request("POST", "/api/approvals", {"id": asked[0]["id"], "decision": "allow"})
        self.assertTrue(wait_for(lambda: not pending(self.srv), 5))
        time.sleep(0.5)
        self.assertEqual(self.srv.request("GET", "/api/jobs")[1].get("jobs"), [])

    def test_a_question_answered_yes_runs_the_call_for_a_caller_who_waits(self):
        got = {}
        t = threading.Thread(target=lambda: got.update(out=self.call({"name": "jobs__job_toggle", "arguments": {"id": "nope"}}, 20)))
        t.start()
        asked = wait_for(lambda: pending(self.srv))
        self.assertEqual(len(asked), 1, asked)
        time.sleep(0.6)                                                     # (longer than one look at the caller's socket)
        self.srv.request("POST", "/api/approvals", {"id": asked[0]["id"], "decision": "allow"})
        t.join(20)
        self.assertNotIn("did not allow", str(got["out"]["content"]))
        self.assertNotIn("the caller left", str(got["out"]["content"]))


class Plain(unittest.TestCase):
    """A server with nothing configured: each class below that needs no more gets its own."""

    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)


class BodyTest(Plain):
    def test_a_body_over_the_cap_is_answered_413_and_the_caller_reads_it(self):
        big = b'{"id": "s-big", "pad": "' + b"A" * (36 * 1024 * 1024) + b'"}'
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        c.request("POST", "/api/sessions", body=big, headers={"Host": "127.0.0.1:%d" % self.srv.port,
                                                              "X-BB-Token": self.srv.token, "Content-Type": "application/json"})
        r = c.getresponse()                     # (a connection reset here is the answer lost on the way)
        out = json.loads(r.read())
        c.close()
        self.assertEqual(r.status, 413, out)
        self.assertIn("too large", out["error"])

    def test_a_body_no_route_reads_is_dropped_and_the_connection_goes_on(self):
        body = b'{"a": "' + b"x" * (1536 * 1024) + b'"}'
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=10)
        s.sendall(("POST /api/nope HTTP/1.1\r\n" + headers(self.srv, "Content-Type: application/json\r\n"
                                                           "Content-Length: %d\r\n" % len(body)) + "\r\n").encode() + body
                  + ("GET /api/hello HTTP/1.1\r\n" + headers(self.srv) + "\r\n").encode())
        got = b""
        try:
            while got.count(b"HTTP/1.1 ") < 2 or not got.endswith(b"}"):       # two answers, the second one whole
                chunk = s.recv(65536)
                if not chunk:
                    break
                got += chunk
        except OSError:
            pass
        s.close()
        self.assertIn(b"HTTP/1.1 404", got)
        self.assertIn(b"HTTP/1.1 200", got)      # the next request on the same connection is answered
        self.assertIn(b'"service": "bytebunker"', got)

    def test_a_body_that_never_comes_does_not_hold_its_answer_long(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=12)
        t0 = time.time()
        s.sendall(("POST /api/nope HTTP/1.1\r\n" + headers(self.srv, "Content-Type: application/json\r\n"
                                                           "Content-Length: 500000\r\n") + "\r\n{\"a\": 1").encode())
        got = s.recv(4096)                       # (nothing in 12 s is a failure: socket.timeout)
        s.close()
        self.assertIn(b"404", got.split(b"\r\n")[0])
        self.assertLess(time.time() - t0, 10)


class McpSecretsTest(Plain):
    SECRETS = ("ghp_verysecret", "dbpass99", "ghp_tokenonly", "dbsecret", "abc123key", "sk-arg-secret",
               "tok-arg-secret", "pw-arg-secret", "hdr-secret")

    def test_credentials_are_hidden_in_what_the_api_shows_and_survive_a_save(self):
        env = {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_verysecret", "PLAIN_VAR": "hello",
               "DATABASE_URL": "postgres://u:dbsecret@db.example/app", "SENTRY_DSN": "https://abc123key@sentry.example/1"}
        args = ["-c", "pass", "postgresql://dbu:dbpass99@127.0.0.1:5432/app", "https://ghp_tokenonly@github.com/o/r.git",
                "--api-key=sk-arg-secret", "--token=tok-arg-secret", "--password=pw-arg-secret",
                "--header", "Authorization: Bearer hdr-secret",
                "docker://nginx:1.25@sha256:0123abcd", "git+https://host.example:8443/o/r@main"]
        st, add = self.srv.request("POST", "/api/mcp", {"action": "add", "name": "sec", "command": sys.executable,
                                                        "args": args, "env": env})
        self.assertEqual(st, 200, add)
        shown = [add["config"], self.srv.request("GET", "/api/tools")[1]["config"],
                 self.srv.request("GET", "/api/mcp/catalog")[1]["config"]]
        for cfg in shown:
            blob = json.dumps(cfg)
            for secret in self.SECRETS:
                self.assertNotIn(secret, blob)
            # what only looks like a credential stays whole
            self.assertIn("docker://nginx:1.25@sha256:0123abcd", blob)
            self.assertIn("git+https://host.example:8443/o/r@main", blob)
            self.assertEqual(cfg["sec"]["has_env"], ["DATABASE_URL", "GITHUB_PERSONAL_ACCESS_TOKEN", "SENTRY_DSN"])
            self.assertEqual(cfg["sec"]["env"], {"GITHUB_PERSONAL_ACCESS_TOKEN": "", "PLAIN_VAR": "hello",
                                                 "DATABASE_URL": "", "SENTRY_DSN": ""})
        # the Env form saved as it was shown (a stored secret goes back blank): nothing stored is lost
        st, _ = self.srv.request("POST", "/api/mcp", {"action": "set_env", "name": "sec", "env": shown[0]["sec"]["env"], "clear": []})
        self.assertEqual(st, 200)
        with open(self.srv.cfg, encoding="utf-8") as f:
            disk = json.load(f)["mcp_servers"]["sec"]
        self.assertEqual((disk["env"], disk["args"]), (env, args))
        # and the audit log has none of them either
        seen = lambda: {"mcp.add", "mcp.set_env"} <= {e["action"] for e in self.srv.request("GET", "/api/audit")[1]["entries"]}
        self.assertTrue(wait_for(seen))
        with open(os.path.join(self.data, "audit", "audit.jsonl"), encoding="utf-8") as f:
            log = f.read()
        for secret in self.SECRETS:
            self.assertNotIn(secret, log)
        self.srv.request("POST", "/api/mcp", {"action": "remove", "name": "sec"})


class GitConnectTest(Plain):
    def test_a_scheme_in_capitals_is_the_same_address(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]               # a port nothing listens on: git is refused at once
        s.close()
        st, out = self.srv.request("POST", "/api/git", {"action": "connect", "token": "tok", "host": "git.example",
                                                        "url": "HTTPS://127.0.0.1:%d/o/r.git" % port})
        self.assertEqual(st, 400, out)
        self.assertIn("could not reach that repository", out["error"])     # the address was taken, and tried
        # what is no repository address is still refused before git sees it
        for bad in ("-oProxyCommand=x", "ext::sh -c id", "FILE:///etc", "ftp://127.0.0.1/x"):
            st, out = self.srv.request("POST", "/api/git", {"action": "connect", "token": "tok", "host": "git.example", "url": bad})
            self.assertEqual((st, out["error"]), (400, "url must be an http(s) or ssh repository URL"), bad)


class DownloadsTest(unittest.TestCase):
    """What the app saves for the user goes into ~/Downloads and nowhere else. HOME is a folder of the test's."""

    @classmethod
    def setUpClass(cls):
        cls.data, cls.home = tempfile.mkdtemp(), tempfile.mkdtemp()
        cls.srv = Server(cls.data, env={"HOME": cls.home, "USERPROFILE": cls.home})
        cls.downloads = os.path.join(cls.home, "Downloads")

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self):
        shutil.rmtree(self.downloads, ignore_errors=True)      # every test starts with no Downloads folder

    def download(self, name, data=b"new bytes"):
        st, up = self.srv.request("POST", "/api/upload", {"session": "s-dl", "name": name,
                                                          "data": base64.b64encode(data).decode()})
        self.assertEqual(st, 200, up)
        st, dl = self.srv.request("POST", "/api/upload", {"action": "download", "url": up["url"]})
        self.assertEqual(st, 200, dl)
        return dl["path"]

    def test_with_no_downloads_folder_one_is_made_and_a_dot_name_loses_its_dots(self):
        path = self.download(".zshenv", b"echo hi")
        self.assertEqual(path, os.path.join(self.downloads, "zshenv"))
        self.assertNotIn(".zshenv", os.listdir(self.home))                  # never a hidden file in the home folder
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"echo hi")
        # a name of nothing but dots is no name (and on Windows no file that can be made): the upload is kept as
        # "file", and that is what lands in Downloads
        self.assertEqual(self.download("..."), os.path.join(self.downloads, "file"))
        if os.name != "nt":
            # a file of that name kept by an earlier version still comes out under a name of its own
            with open(os.path.join(self.data, "uploads", "s-dl", "..."), "wb") as f:
                f.write(b"old bytes")
            st, dl = self.srv.request("POST", "/api/upload", {"action": "download", "url": "/api/uploads/s-dl/..."})
            self.assertEqual((st, dl.get("path")), (200, os.path.join(self.downloads, "download")), dl)
        st, exp = self.srv.request("POST", "/api/export", {})
        self.assertEqual(st, 200, exp)
        self.assertEqual(os.path.dirname(exp["path"]), self.downloads)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_nothing_is_written_through_a_link_or_over_a_file(self):
        os.makedirs(self.downloads)
        outside, kept = os.path.join(self.home, "outside.txt"), os.path.join(self.home, "kept.txt")
        with open(kept, "w") as f:
            f.write("keep")
        os.symlink(outside, os.path.join(self.downloads, "report.txt"))      # a link to a file that is not there yet
        os.symlink(kept, os.path.join(self.downloads, "notes.txt"))          # and one to a file that is
        with open(os.path.join(self.downloads, "plain.txt"), "w") as f:
            f.write("mine")
        for name in ("report.txt", "notes.txt", "plain.txt"):
            path = self.download(name)
            self.assertEqual(os.path.basename(path), name.replace(".txt", "-2.txt"))
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"new bytes")
        self.assertFalse(os.path.exists(outside))
        with open(kept) as f:
            self.assertEqual(f.read(), "keep")
        with open(os.path.join(self.downloads, "plain.txt")) as f:
            self.assertEqual(f.read(), "mine")
        # the export: links wait under the names the next seconds would give it
        now = time.time()
        for i in range(-1, 15):
            os.symlink(outside, os.path.join(self.downloads, "bytebunker-train-%s.jsonl"
                                             % time.strftime("%Y%m%d-%H%M%S", time.localtime(now + i))))
        st, exp = self.srv.request("POST", "/api/export", {})
        self.assertEqual(st, 200, exp)
        self.assertTrue(exp["path"].endswith("-2.jsonl"), exp)
        self.assertTrue(os.path.isfile(exp["path"]) and not os.path.islink(exp["path"]))
        self.assertFalse(os.path.exists(outside))


class RetentionSettingTest(unittest.TestCase):
    def test_a_bad_stored_value_reads_as_off_and_a_bad_new_one_is_refused(self):
        data = tempfile.mkdtemp()
        srv = Server(data, {"retention_days": "soon"})                     # as a hand might leave it in config.json
        try:
            st, s = srv.request("GET", "/api/settings")
            self.assertEqual((st, s.get("retention_days")), (200, 0), s)
            for bad in (True, "7", -3, 1.5):
                st, out = srv.request("POST", "/api/settings", {"retention_days": bad})
                self.assertEqual(st, 400, (bad, out))
            st, out = srv.request("POST", "/api/settings", {"retention_days": 14})
            self.assertEqual((st, out["retention_days"]), (200, 14), out)
            self.assertEqual(srv.request("GET", "/api/settings")[1]["retention_days"], 14)
            st, out = srv.request("POST", "/api/settings", {"retention_days": None})    # null turns it off
            self.assertEqual((st, out["retention_days"]), (200, 0), out)
        finally:
            srv.stop()
            shutil.rmtree(data, ignore_errors=True)


class ShutdownTest(unittest.TestCase):
    def test_nothing_passes_the_token_check_once_the_app_is_leaving(self):
        data = tempfile.mkdtemp()
        cfg = os.path.join(data, "config.json")
        with open(cfg, "w") as f:
            json.dump({"gateways": [], "monitors": []}, f)
        # a server that begins to shut down when told to on stdin, and goes on answering until stdin closes
        code = ("import sys, threading; sys.path.insert(0, %r); import server; "
                "srv = server.serve('127.0.0.1', 0); threading.Thread(target=srv.serve_forever, daemon=True).start(); "
                "sys.stdin.readline(); server.release_instance(); sys.stdin.readline()" % ROOT)
        env = dict(os.environ, BYTEBUNKER_DATA=data, BYTEBUNKER_CONFIG=cfg, PYTHONDONTWRITEBYTECODE="1",
                   BYTEBUNKER_DGX_SERVE_COPY="off")
        proc = subprocess.Popen([sys.executable, "-c", code], env=env, cwd=data, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            def instance():
                try:
                    with open(os.path.join(data, "instance.json")) as f:
                        return json.load(f)
                except (OSError, ValueError):
                    return None
            info = wait_for(instance, 30)
            self.assertTrue(info, "the server did not start")

            def get(path, token=None):
                c = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=10)
                h = {"Host": "127.0.0.1:%d" % info["port"]}
                if token:
                    h["X-BB-Token"] = token
                c.request("GET", path, headers=h)
                st = c.getresponse().status
                c.close()
                return st
            self.assertEqual((get("/api/config"), get("/api/config", info["token"])), (401, 200))
            self.assertEqual((get("/v1/models"), get("/v1/models", info["token"])), (401, 200))
            proc.stdin.write(b"\n")
            proc.stdin.flush()
            self.assertTrue(wait_for(lambda: instance() is None), "the server did not begin to shut down")
            time.sleep(0.3)                        # (the token is cleared a moment after its file is removed)
            self.assertEqual(get("/api/config"), 401)                       # not open for want of a token
            self.assertEqual(get("/api/config", info["token"]), 401)        # and the old token opens nothing now
            self.assertEqual(get("/v1/models"), 401)                        # the model routes answer no one either
            self.assertEqual(get("/v1/models", info["token"]), 401)
            self.assertEqual(get("/api/hello"), 200)                        # what was always open still answers
        finally:
            proc.stdin.close()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
            proc.stdout.close()
            shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
