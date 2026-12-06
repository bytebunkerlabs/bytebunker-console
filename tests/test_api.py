"""The HTTP API end to end: a real server process on a temporary data folder,
found the way bb finds it (instance.json, then /api/hello)."""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


class HttpError(Exception):
    def __init__(self, status, raw):
        super().__init__("HTTP %d: %s" % (status, raw[:300]))
        self.status = status
        try:
            self.body = json.loads(raw or b"null")
        except ValueError:
            self.body = raw


class Server:
    """python -c 'import server; server.serve(port=0).serve_forever()' on a temp folder."""

    def __init__(self, data, config=None, keep_config=False, env=None):
        self.data = data
        self.cfg = (env or {}).get("BYTEBUNKER_CONFIG") or os.path.join(data, "config.json")
        if not keep_config:
            with open(self.cfg, "w") as f:
                json.dump(dict({"gateways": [], "monitors": []}, **(config or {})), f)
        # BYTEBUNKER_DGX_SERVE_COPY=off: an install in a test downloads from its own stand-in, unless the
        # test names a copy; the app's real copy of dgx-serve is never unpacked by a test that did not ask
        env = dict(dict(os.environ, BYTEBUNKER_DATA=data, BYTEBUNKER_CONFIG=self.cfg, PYTHONDONTWRITEBYTECODE="1",
                        BYTEBUNKER_DGX_SERVE_COPY="off"), **(env or {}))
        code = ("import sys; sys.path.insert(0, %r); import server; "
                "srv = server.serve('127.0.0.1', 0); srv.serve_forever()" % ROOT)
        self.proc = subprocess.Popen([sys.executable, "-c", code], env=env, cwd=data,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        self.port = None
        while time.time() < deadline:
            try:
                with open(os.path.join(data, "instance.json")) as f:
                    info = json.load(f)
                if info.get("pid") == self.proc.pid:      # ours, not a server already there
                    self.port = info["port"]
                    self.token = info.get("token") or ""  # every request sends it, as bb does
                    break
            except (OSError, ValueError, KeyError):
                pass
            if self.proc.poll() is not None:
                out = self.proc.stdout.read().decode(errors="replace")
                self.proc.stdout.close()
                raise RuntimeError("server exited: " + out)
            time.sleep(0.05)
        if not self.port:
            raise RuntimeError("server did not publish instance.json")

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-BB-Token": self.token}
        if body is not None:
            h["Content-Type"] = "application/json"
            body = json.dumps(body)
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw or b"null")
        except ValueError:
            return r.status, raw

    def sse(self, path, headers=None, until=None, timeout=10, method="GET", body=None):
        """Read SSE frames until until(frames) is true or timeout. Returns frames."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-BB-Token": self.token}
        if body is not None:
            h["Content-Type"] = "application/json"
            body = json.dumps(body)
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        if r.status != 200:
            raw = r.read()
            c.close()
            raise HttpError(r.status, raw)
        frames, cur = [], {}
        deadline = time.time() + timeout
        try:
            while time.time() < deadline:
                line = r.fp.readline()
                if not line:
                    break
                line = line.decode().rstrip("\n")
                if not line:
                    if "data" in cur:          # skip the retry: preamble
                        frames.append(cur)
                        if until and until(frames):
                            break
                    cur = {}
                    continue
                if line.startswith(":"):
                    continue
                k, _, v = line.partition(": ")
                cur[k] = v
        except socket.timeout:
            pass                               # a quiet stream: return what came
        finally:
            c.close()
        return frames

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)
        self.proc.stdout.close()


def session(sid, n=2, updated=None):
    msgs = []
    for i in range(n):
        msgs += [{"role": "user", "content": "question %d" % i},
                 {"role": "assistant", "content": "answer %d" % i}]
    return {"id": sid, "title": "about " + sid, "model": "m1", "turns": len(msgs), "chars": 40,
            "updated": updated or int(time.time() * 1000), "messages": msgs}


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp()
        with open(os.path.join(cls.data, "sessions.json"), "w") as f:
            json.dump([session("s-legacy", 3, 1000)], f)
        cls.srv = Server(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def test_hello(self):
        st, hello = self.srv.request("GET", "/api/hello")
        self.assertEqual(st, 200)
        self.assertEqual(hello["service"], "bytebunker")
        self.assertEqual(hello["pid"], self.srv.proc.pid)

    def test_legacy_sessions_migrated_on_start(self):
        st, lst = self.srv.request("GET", "/api/sessions")
        self.assertIn("s-legacy", [s["id"] for s in lst])
        st, full = self.srv.request("GET", "/api/sessions?id=s-legacy")
        self.assertEqual(len(full["messages"]), 6)
        self.assertFalse(os.path.exists(os.path.join(self.data, "sessions.json")))

    def test_sessions_list_is_summaries_and_id_returns_one(self):
        st, _ = self.srv.request("POST", "/api/sessions", session("s-one", 2))
        self.assertEqual(st, 200)
        st, lst = self.srv.request("GET", "/api/sessions")
        row = [s for s in lst if s["id"] == "s-one"][0]
        self.assertNotIn("messages", row)
        self.assertEqual(row["title"], "about s-one")
        st, full = self.srv.request("GET", "/api/sessions?id=s-one")
        self.assertEqual([m["content"] for m in full["messages"]][-1], "answer 1")
        st, _ = self.srv.request("GET", "/api/sessions?id=nope")
        self.assertEqual(st, 404)
        st, _ = self.srv.request("GET", "/api/sessions?id=../config")
        self.assertEqual(st, 404)

    def test_bad_ids_refused(self):
        st, _ = self.srv.request("POST", "/api/sessions", dict(session("x"), id="../../etc"))
        self.assertEqual(st, 400)
        st, _ = self.srv.request("DELETE", "/api/sessions?id=../x", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)

    def test_delete_session_publishes(self):
        self.srv.request("POST", "/api/sessions", session("s-del"))
        st, runs = self.srv.request("GET", "/api/runs")
        after = runs["seq"]
        st, _ = self.srv.request("DELETE", "/api/sessions?id=s-del", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 200)
        frames = self.srv.sse("/api/events?topics=sessions&after=%d" % after,
                              until=lambda fr: any('"deleted"' in f.get("data", "") for f in fr))
        evts = [json.loads(f["data"]) for f in frames]
        self.assertIn(("deleted", "s-del"), [(e["type"], e["data"].get("id")) for e in evts])
        st, _ = self.srv.request("GET", "/api/sessions?id=s-del")
        self.assertEqual(st, 404)

    def test_event_stream_resumes_with_last_event_id(self):
        st, runs = self.srv.request("GET", "/api/runs")
        start = runs["seq"]
        for i in range(3):
            self.srv.request("POST", "/api/sessions", session("s-ev%d" % i))
        first = self.srv.sse("/api/events?topics=sessions&after=%d" % start, until=lambda fr: len(fr) >= 1)
        self.assertEqual(json.loads(first[0]["data"])["data"]["id"], "s-ev0")
        # a browser reconnecting sends the last id it saw; the URL's after= is stale
        rest = self.srv.sse("/api/events?topics=sessions&after=%d" % start,
                            headers={"Last-Event-ID": first[0]["id"]}, until=lambda fr: len(fr) >= 2)
        self.assertEqual([json.loads(f["data"])["data"]["id"] for f in rest], ["s-ev1", "s-ev2"])
        self.assertTrue(all(int(f["id"]) > int(first[0]["id"]) for f in rest))

    def test_unknown_run(self):
        st, _ = self.srv.request("GET", "/api/runs/run-nope/events")
        self.assertEqual(st, 404)
        st, _ = self.srv.request("GET", "/api/runs/..%2f..%2fx/events")
        self.assertIn(st, (400, 404))
        st, body = self.srv.request("POST", "/api/runs/run-nope/cancel", {})
        self.assertEqual(st, 409)
        self.assertFalse(body["ok"])

    def test_the_engine_busy_hint_without_a_monitor(self):
        st, d = self.srv.request("GET", "/api/engine")
        self.assertEqual((st, d), (200, {"ok": False}))

    def test_the_old_recipes_are_gone(self):
        # 0.9.1 removed the script recipes and their Register in litellm: both routes say so at once
        st, _ = self.srv.request("GET", "/api/recipes")
        self.assertEqual(st, 404)
        st, _ = self.srv.request("POST", "/api/recipes", {"action": "render", "id": "vllm-cuda"})
        self.assertEqual(st, 404)

    def test_bad_numbers_do_not_break_requests(self):
        st, body = self.srv.request("GET", "/api/runs?limit=lots")
        self.assertEqual(st, 200)
        self.assertIn("runs", body)
        st, _ = self.srv.request("GET", "/api/runs/run-nope/events?after=x")
        self.assertEqual(st, 404)
        # a bad after= starts at now: no error, and none of the sessions other tests made is replayed. One topic is
        # asked for, since an audit line of the request before this one may still be on its way to every topic
        frames = self.srv.sse("/api/events?topics=sessions&after=soon", timeout=2)
        self.assertEqual(frames, [])

    def test_the_page_loads_nothing_from_the_internet(self):
        st, html = self.srv.request("GET", "/")
        self.assertEqual(st, 200)
        st, css = self.srv.request("GET", "/console.css")
        for text in (html, css):
            text = text.decode() if isinstance(text, bytes) else str(text)
            self.assertNotRegex(text, r"(src|href)=[\"']https?://|url\(['\"]?https?://|@import")
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        c.request("GET", "/fonts/Geist-Variable.woff2", headers={"Host": "127.0.0.1:%d" % self.srv.port})
        r = c.getresponse()
        body = r.read()
        c.close()
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "font/woff2"))
        self.assertEqual(body[:4], b"wOF2")
        # class display rules once overrode the hidden attribute: Video studio, the
        # first-run card and Stop all showed when the code had hidden them
        css = css.decode() if isinstance(css, bytes) else str(css)
        self.assertIn("[hidden]{display:none!important}", css.replace(" ", ""))

    def test_static_files_stay_inside_public(self):
        for path in ("/../server.py", "/%2e%2e/server.py", "/fonts/../../config.json"):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
            c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.srv.port})
            r = c.getresponse()
            r.read()
            c.close()
            self.assertEqual(r.status, 404, path)

    def test_post_needs_json(self):
        st, _ = self.srv.request("POST", "/api/sessions", None, headers={"Content-Type": "text/plain"})
        self.assertEqual(st, 415)

    def test_foreign_host_refused(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        c.request("GET", "/api/sessions", headers={"Host": "evil.example:80"})
        self.assertEqual(c.getresponse().status, 403)
        c.close()

    def test_uploads_stay_inside_root_and_serve_non_images_as_attachments(self):
        import base64
        html_b64 = base64.b64encode(b"<script>alert(1)</script>").decode()
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
        st, up_html = self.srv.request("POST", "/api/upload", {"session": "..", "name": "../evil.html", "data": html_b64})
        self.assertEqual(st, 200, up_html)
        self.assertTrue(up_html["url"].startswith("/api/uploads/nosession/evil.html"), up_html)
        st, up_png = self.srv.request("POST", "/api/upload", {"session": "s-up", "name": "pic.png", "data": png_b64})
        self.assertEqual(st, 200, up_png)

        for bad in ("/api/uploads/../config.json", "/api/uploads/%2e%2e/config.json", "/api/uploads/s-up/%2e%2e"):
            st, _ = self.srv.request("GET", bad)
            self.assertIn(st, (400, 404), bad)

        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        c.request("GET", up_html["url"], headers={"Host": "127.0.0.1:%d" % self.srv.port, "X-BB-Token": self.srv.token})
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 200)
        self.assertIn("attachment", r.getheader("Content-Disposition") or "")
        self.assertEqual(r.getheader("Content-Type"), "application/octet-stream")
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIn("sandbox", r.getheader("Content-Security-Policy") or "")

        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        c.request("GET", up_png["url"], headers={"Host": "127.0.0.1:%d" % self.srv.port, "X-BB-Token": self.srv.token})
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 200)
        self.assertIn("inline", r.getheader("Content-Disposition") or "")
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")

    def test_body_size_caps_and_drain_eof(self):
        # OPEN_API route caps body at 64 KB before reading
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=5)
        c.putrequest("POST", "/api/usage-event")
        c.putheader("Host", "127.0.0.1:%d" % self.srv.port)
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", "100000")
        c.endheaders(b"{}")
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 413)

        # Negative Content-Length is rejected with 400
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=5)
        c.putrequest("POST", "/api/usage-event")
        c.putheader("Host", "127.0.0.1:%d" % self.srv.port)
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", "-5")
        c.endheaders()
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 400)

        # Unknown POST route with truncated body + EOF returns 404 promptly without spinning
        t0 = time.time()
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=5)
        req = ("POST /api/no-such-route HTTP/1.1\r\n"
               "Host: 127.0.0.1:%d\r\n"
               "X-BB-Token: %s\r\n"
               "Content-Type: application/json\r\n"
               "Content-Length: 500000\r\n\r\n{}" % (self.srv.port, self.srv.token)).encode()
        s.sendall(req)
        s.shutdown(socket.SHUT_WR)
        resp = s.recv(4096).decode(errors="replace")
        s.close()
        self.assertIn("404", resp.splitlines()[0])
        self.assertLess(time.time() - t0, 3.0)

    def test_mcp_secrets_masked_and_preserved_on_blank_set_env(self):
        st, add = self.srv.request("POST", "/api/mcp", {
            "action": "add", "name": "sec-test", "command": "python3",
            "args": ["-c", "pass", "postgresql://dbu:dbpass99@127.0.0.1:5432/app"],
            "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_verysecret", "PLAIN_VAR": "hello"},
        })
        self.assertEqual(st, 200, add)
        self.srv.request("POST", "/api/mcp", {"action": "toggle", "name": "sec-test"})
        for route in ("/api/mcp/catalog", "/api/tools"):
            st, d = self.srv.request("GET", route)
            self.assertEqual(st, 200)
            dump = json.dumps(d)
            self.assertNotIn("ghp_verysecret", dump)
            self.assertNotIn("dbpass99", dump)
            cfg = d["config"]["sec-test"]
            self.assertEqual(cfg["env"]["GITHUB_PERSONAL_ACCESS_TOKEN"], "")
            self.assertEqual(cfg["env"]["PLAIN_VAR"], "hello")
            self.assertIn("GITHUB_PERSONAL_ACCESS_TOKEN", cfg.get("has_env") or [])

        # Blank secret on set_env preserves stored secret while updating plain var
        st, _ = self.srv.request("POST", "/api/mcp", {
            "action": "set_env", "name": "sec-test",
            "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "", "PLAIN_VAR": "world"},
        })
        self.assertEqual(st, 200)
        with open(self.srv.cfg, encoding="utf-8") as f:
            disk = json.load(f)["mcp_servers"]["sec-test"]["env"]
        self.assertEqual(disk["GITHUB_PERSONAL_ACCESS_TOKEN"], "ghp_verysecret")
        self.assertEqual(disk["PLAIN_VAR"], "world")

        # Explicit clear removes stored secret
        st, _ = self.srv.request("POST", "/api/mcp", {
            "action": "set_env", "name": "sec-test",
            "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "", "PLAIN_VAR": "world"},
            "clear": ["GITHUB_PERSONAL_ACCESS_TOKEN"],
        })
        self.assertEqual(st, 200)
        with open(self.srv.cfg, encoding="utf-8") as f:
            disk = json.load(f)["mcp_servers"]["sec-test"]["env"]
        self.assertNotIn("GITHUB_PERSONAL_ACCESS_TOKEN", disk)
        self.srv.request("POST", "/api/mcp", {"action": "remove", "name": "sec-test"})

    def test_tool_call_enforces_tool_policy(self):
        st, out = self.srv.request("POST", "/api/tool-call", {
            "name": "blocked__write", "arguments": {}, "tool_policy": {"blocked__*": "deny"},
        })
        self.assertEqual(st, 200)
        self.assertTrue(out["isError"])
        self.assertIn("policy is deny", out["content"])


class LocalTokenTest(unittest.TestCase):
    """Other accounts on this computer reach 127.0.0.1 too: the API answers its token only."""

    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def raw(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        h = dict({"Host": "127.0.0.1:%d" % self.srv.port}, **(headers or {}))
        if body is not None:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out

    def test_no_token_no_api(self):
        self.assertEqual(len(self.srv.token), 32)
        for method, path, body in (("GET", "/api/config", None), ("POST", "/api/settings", {}),
                                   ("GET", "/api/events", None), ("DELETE", "/api/sessions?id=x", None)):
            st, _, raw = self.raw(method, path, body=body)
            self.assertEqual(st, 401, path)
            self.assertTrue(json.loads(raw)["locked"])
        self.assertEqual(self.raw("GET", "/api/config", {"X-BB-Token": "wrong" * 6})[0], 401)
        self.assertEqual(self.raw("GET", "/api/config", {"X-BB-Token": self.srv.token})[0], 200)
        # what finds the server, and the page itself, need none
        self.assertEqual(self.raw("GET", "/api/hello")[0], 200)
        self.assertEqual(self.raw("GET", "/")[0], 200)

    def test_a_one_time_link_becomes_the_browsers_cookie(self):
        st, _, raw = self.raw("POST", "/api/handoff", {"X-BB-Token": self.srv.token}, body={})
        url = json.loads(raw)["url"]
        path = url.split("127.0.0.1:%d" % self.srv.port, 1)[1]
        st, h, _ = self.raw("GET", path)
        self.assertEqual((st, h.get("Location")), (302, "/"))
        cookie = h["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.raw("GET", "/api/config", {"Cookie": cookie.split(";")[0]})[0], 200)
        self.assertEqual(self.raw("GET", path)[0], 403)                 # used once
        self.assertEqual(self.raw("GET", "/handoff?code=made-up")[0], 403)
        self.assertEqual(self.raw("POST", "/api/handoff", body={})[0], 401)   # only a client with the token asks

    def test_whoever_starts_it_can_switch_it_off(self):
        data = tempfile.mkdtemp()
        srv = Server(data, env={"BYTEBUNKER_LOCAL_TOKEN": "off"})
        try:
            srv.token = ""
            self.assertEqual(srv.request("GET", "/api/config")[0], 200)
        finally:
            srv.stop()
            shutil.rmtree(data, ignore_errors=True)


class SecondServerTest(unittest.TestCase):
    def test_second_server_on_same_folder_refuses(self):
        data = tempfile.mkdtemp()
        a = Server(data)
        try:
            with self.assertRaises(RuntimeError) as cm:
                Server(data)
            self.assertIn("already using", str(cm.exception))
        finally:
            a.stop()
            shutil.rmtree(data, ignore_errors=True)

    def test_desktop_export_and_upload_download_save_to_downloads(self):
        import base64
        data, fake_home = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(fake_home, "Downloads"), exist_ok=True)
        srv = Server(data, env={"HOME": fake_home, "USERPROFILE": fake_home})
        try:
            srv.request("POST", "/api/sessions", {"id": "s-exp", "title": "t", "model": "m1", "updated": 1000,
                                                  "messages": [{"role": "user", "content": "hi"},
                                                               {"role": "bot", "content": "hello"}]})
            st, exp = srv.request("POST", "/api/export", {"source": "sessions"})
            self.assertEqual(st, 200, exp)
            self.assertTrue(exp["ok"] and os.path.isfile(exp["path"]), exp)
            self.assertGreaterEqual(exp["examples"], 1)

            raw_b64 = base64.b64encode(b"attachment bytes").decode()
            st, up = srv.request("POST", "/api/upload", {"session": "s-exp", "name": "report.txt", "data": raw_b64})
            self.assertEqual(st, 200, up)
            st, dl = srv.request("POST", "/api/upload", {"action": "download", "url": up["url"]})
            self.assertEqual(st, 200, dl)
            with open(dl["path"], "rb") as f:
                self.assertEqual(f.read(), b"attachment bytes")
            st, bad = srv.request("POST", "/api/upload", {"action": "download", "url": "/api/uploads/../config.json"})
            self.assertEqual(st, 400, bad)
        finally:
            srv.stop()
            shutil.rmtree(data, ignore_errors=True)
            shutil.rmtree(fake_home, ignore_errors=True)


@unittest.skipIf(sys.platform == "win32", "SIGTERM is a POSIX service manager's stop")
class HeadlessStopTest(unittest.TestCase):
    def test_sigterm_with_an_open_event_stream_stops_promptly(self):
        """launchd and systemd stop the headless app with SIGTERM; an open
        browser tab's event stream must not hold the process up."""
        import signal
        home = tempfile.mkdtemp()
        env = dict(os.environ, BYTEBUNKER_HOME=home, PYTHONDONTWRITEBYTECODE="1")
        with open(os.path.join(home, "config.json"), "w") as f:
            json.dump({"gateways": [], "port": 0}, f)
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "desktop", "app.py"), "--headless"],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            port, deadline = None, time.time() + 30
            while time.time() < deadline and port is None:
                try:
                    with open(os.path.join(home, "data", "instance.json")) as f:
                        info = json.load(f)
                    port = info["port"] if info.get("pid") == proc.pid else None
                except (OSError, ValueError, KeyError):
                    pass
                if proc.poll() is not None:
                    self.fail("app exited: " + proc.stdout.read().decode(errors="replace"))
                time.sleep(0.05)
            self.assertTrue(port, "the headless app never published instance.json")
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", "/api/events", headers={"Host": "127.0.0.1:%d" % port, "X-BB-Token": info["token"]})
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            r.fp.readline()                          # the stream is open
            t0 = time.time()
            proc.send_signal(signal.SIGTERM)
            proc.wait(10)
            self.assertLess(time.time() - t0, 5)
            self.assertFalse(os.path.exists(os.path.join(home, "data", "instance.json")))
            c.close()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)
            proc.stdout.close()
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
