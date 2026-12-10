"""The audit log: changes, who made them, whether they worked; a hash chain that
shows a line was edited, removed or moved; no secrets in it."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import audit  # noqa: E402
from test_api import Server  # noqa: E402


class Chain(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = audit.AuditLog(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def lines(self):
        with open(self.log.path) as f:
            return f.readlines()

    def test_entries_chain_and_survive_a_restart(self):
        self.log.record("settings", "settings", ok=True, user="me")
        again = audit.AuditLog(self.dir)                      # a restart picks the chain up where it was
        e = again.record("tools", "mcp.add", "pg", True)
        self.assertEqual(e["seq"], 2)
        self.assertEqual(again.verify(), {"ok": True, "entries": 2, "broken_at": None})
        self.assertEqual([x["action"] for x in again.entries()], ["mcp.add", "settings"])   # newest first

    def test_an_edited_removed_or_moved_line_is_found(self):
        for i in range(4):
            self.log.record("data", "session.delete", "s%d" % i, True)
        lines = self.lines()
        edited = lines[:]
        edited[1] = edited[1].replace('"s1"', '"s9"')
        for bad, at in ((edited, 2), (lines[:1] + lines[2:], 3), ([lines[0], lines[2], lines[1], lines[3]], 3)):
            with open(self.log.path, "w") as f:
                f.writelines(bad)
            v = self.log.verify()
            self.assertFalse(v["ok"])
            self.assertEqual(v["broken_at"], at)

    def test_secrets_are_never_written(self):
        self.log.record("tools", "mcp.add", "pg", True, api_key="sk-live-1", env={"PGURL": "postgres://u:pw@h/db"},
                        token="t", needs_key=True, name="pg")
        raw = "".join(self.lines())
        for secret in ("sk-live-1", "pw@h", '"t"'):
            self.assertNotIn(secret, raw)
        d = self.log.entries()[0]["detail"]
        self.assertEqual((d["api_key"], d["env"], d["needs_key"], d["name"]), ("***", {"PGURL": "***"}, True, "pg"))
        self.log.record("tools", "git.clone", "repo", True, apiKey="sk-camel", Authorization="Bearer tok123",
                        source="https://user:ghp_urlsecret@github.com/o/r.git",
                        mirror="https://ghp_solo@github.com/o/r.git")
        raw2 = "".join(self.lines())
        for leaked in ("sk-camel", "tok123", "ghp_urlsecret", "ghp_solo"):
            self.assertNotIn(leaked, raw2)

    def test_a_word_that_ends_in_key_is_not_a_secret(self):
        plain = {"monkey": "see", "hotkey": "ctrl+k", "turnkey": "yes", "MONKEY": "do"}
        self.assertEqual(audit.redact(dict(plain)), plain)
        named = {"apiKey": "s1", "clientSecret": "s2", "x-api-key": "s3", "X-Api-Key": "s4", "API_KEYS": "s5",
                 "authToken": "s6", "apikey": "s7", "Authorization": "s8", "db_password": "s9"}
        self.assertEqual(audit.redact(named), {k: "***" for k in named})

    def test_credentials_inside_a_string_are_hidden(self):
        hidden = {
            "--api-key=sk-arg-1": "--api-key=***",
            "--token=tok-arg-2": "--token=***",
            "--db-password=pw-arg-3": "--db-password=***",
            "npx srv --client-secret='s 4' --port 80": "npx srv --client-secret=*** --port 80",
            "Authorization: Bearer hdr-5": "Authorization: Bearer ***",
            "curl -H 'authorization: bearer hdr-6' https://example.com": "curl -H 'authorization: bearer ***' https://example.com",
            "https://ghp_solo7@github.com/o/r.git": "https://***@github.com/o/r.git",
            "postgres://u:pw8@db.example/app": "postgres://u:***@db.example/app",
        }
        for text, want in hidden.items():
            self.assertEqual(audit.scrub(text), want)
        # what only looks like one stays whole
        for text in ("docker://nginx:1.25@sha256:0123abcd", "git+https://host.example:8443/o/r@main", "--max-tokens=4096",
                     "--token-file=/run/t", "--port=8080", "ssh://git@github.com/o/r", "the bearer of this letter"):
            self.assertEqual(audit.scrub(text), text)
        self.log.record("tools", "mcp.add", "srv", True, args=["--api-key=sk-arg-1", "--header", "Authorization: Bearer hdr-5",
                                                               "docker://nginx:1.25@sha256:0123abcd"])
        raw = "".join(self.lines())
        self.assertNotIn("sk-arg-1", raw)
        self.assertNotIn("hdr-5", raw)
        self.assertIn("docker://nginx:1.25@sha256:0123abcd", raw)

    def test_filters(self):
        self.log.record("access", "command.outside_sandbox", "s1", True, who="cli", command="brew install jq")
        self.log.record("settings", "settings", ok=True)
        self.assertEqual(len(self.log.entries(category="access")), 1)
        self.assertEqual(len(self.log.entries(q="BREW")), 1)
        self.assertEqual(len(self.log.entries(who="cli")), 1)
        self.assertEqual(len(self.log.entries(before=2)), 1)


class FromTheApi(unittest.TestCase):
    """Requests become audit lines with who made them; chat traffic does not."""

    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def entries(self, want=(), **q):
        """Newest first. A request's line is written just after its reply goes out, and a slow
        machine can answer the next request first, so this waits for the actions in want."""
        qs = "&".join("%s=%s" % kv for kv in q.items())
        deadline = time.time() + 10
        while True:
            code, d = self.srv.request("GET", "/api/audit" + ("?" + qs if qs else ""))
            self.assertEqual(code, 200)
            if set(want) <= {e["action"] for e in d["entries"]} or time.time() > deadline:
                return d["entries"]
            time.sleep(0.05)

    def test_changes_are_recorded_with_who_and_outcome(self):
        self.srv.request("POST", "/api/usage-event", {"model": "m", "prompt_tokens": 1})          # not a change
        self.srv.request("POST", "/api/settings", {"user": "ops"}, headers={"X-BB-Client": "cli"})
        self.srv.request("POST", "/api/gateways", {"name": "lab", "url": "http://127.0.0.1:9/v1", "key": "sk-secret"})
        self.srv.request("POST", "/api/sessions", {"id": "s-nope", "action": "access", "access": "nonsense"})
        es = {e["action"]: e for e in self.entries(want=("settings", "gateways.add", "sessions.access"))}
        self.assertEqual((es["settings"]["actor"], es["settings"]["ok"], es["settings"]["detail"]), ("cli", True, {"user": "ops"}))
        self.assertEqual(es["gateways.add"]["detail"]["key"], "***")
        self.assertEqual(es["sessions.access"]["category"], "access")
        self.assertNotIn("usage_event", json.dumps(list(es)))
        with open(os.path.join(self.data, "audit", "audit.jsonl")) as f:
            self.assertNotIn("sk-secret", f.read())
        code, v = self.srv.request("GET", "/api/audit/verify")
        self.assertTrue(v["ok"], v)


class WhatCounts(unittest.TestCase):
    def test_reads_and_chat_are_not_changes(self):
        home = tempfile.mkdtemp()
        os.environ.setdefault("BYTEBUNKER_DATA", os.path.join(home, "data"))
        os.environ.setdefault("BYTEBUNKER_CONFIG", os.path.join(home, "config.json"))
        import server
        a = server.audit_action
        self.assertIsNone(a("POST", "/api/rack", {"action": "status", "rack": "spark-1"}, {}))
        self.assertIsNone(a("POST", "/api/sessions", {"id": "s", "messages": []}, {}))
        self.assertIsNone(a("POST", "/api/sessions/s-1/turns", {"content": "hi"}, {}))
        self.assertEqual(a("POST", "/api/rack", {"action": "down", "recipe": "", "rack": "local"}, {})[:3],
                         ("serving", "rack.down", "local"))
        self.assertEqual(a("DELETE", "/api/sessions", None, {"id": ["s-9"]}), ("data", "session.delete", "s-9", {}))
        self.assertEqual(a("POST", "/api/runs/r-1/cancel", {}, {})[:3], ("runs", "run.cancel", "r-1"))

    def test_an_agent_or_a_chat_is_named(self):
        """A line about an agent or a Telegram chat says which one, also when the request carries it inside."""
        home = tempfile.mkdtemp()
        os.environ.setdefault("BYTEBUNKER_DATA", os.path.join(home, "data"))
        os.environ.setdefault("BYTEBUNKER_CONFIG", os.path.join(home, "config.json"))
        import server
        a = server.audit_action
        self.assertEqual(a("POST", "/api/agents/agent", {"action": "create", "agent": {"id": "ops", "purpose": "x"}}, {})[:3],
                         ("agents", "agents.agent.create", "ops"))
        self.assertEqual(a("POST", "/api/agents/agent", {"action": "save", "agent": {"id": "ops", "rules": {}}}, {})[:3],
                         ("agents", "agents.agent.save", "ops"))
        self.assertEqual(a("POST", "/api/agents/agent", {"action": "remember", "id": "ops", "fact": "f"}, {})[2], "ops")
        self.assertIsNone(a("POST", "/api/agents/agent", {"action": "create", "agent": "ops"}, {})[2])
        self.assertIsNone(a("POST", "/api/agents/agent", {"action": "ask", "id": "ops", "text": "hi"}, {}))
        bind = a("POST", "/api/channels", {"action": "telegram_bind", "chat": 4242, "agent": "ops"}, {})
        self.assertEqual(bind[1:3], ("channels.telegram_bind", "4242"))
        self.assertEqual(bind[3].get("agent"), "ops")
        self.assertEqual(a("POST", "/api/channels", {"action": "mail_remove", "name": "default"}, {})[2], "default")
        self.assertIsNone(a("POST", "/api/channels", {"action": "telegram_connect", "token": "t"}, {})[2])


class Commands(unittest.TestCase):
    """Every terminal command outside the sandbox, run or refused, is a line."""

    def test_outside_the_sandbox(self):
        home = tempfile.mkdtemp()
        os.environ.setdefault("BYTEBUNKER_DATA", os.path.join(home, "data"))
        os.environ.setdefault("BYTEBUNKER_CONFIG", os.path.join(home, "config.json"))
        import server
        import sessions
        saved = server.SESSIONS, server.AUDIT, server.BUS.publish
        server.SESSIONS = sessions.SessionStore(os.path.join(home, "sessions"))
        server.AUDIT = audit.AuditLog(home)
        server.BUS.publish = lambda *a, **k: None
        try:
            server.SESSIONS.put({"id": "s-a", "title": "t", "messages": []})
            server.terminal_call({"command": "rm -rf build"}, "s-a", "full", lambda *a: "deny")
            server.terminal_call({"command": "git push", "outside_sandbox": True}, "s-a", "local", lambda *a: "deny")
            server.terminal_call({"command": "ls"}, "s-a", "local", lambda *a: "deny")       # sandboxed: no line
            got = [(e["detail"]["command"], e["ok"], e["detail"]["how"]) for e in server.AUDIT.entries()]
        finally:
            server.SESSIONS, server.AUDIT, server.BUS.publish = saved
        expect = [("git push", False, "not allowed"), ("rm -rf build", True, "full access")]
        import cmdbox
        if cmdbox.kind() is None:      # no sandbox here: even ls asks, and was refused
            expect.insert(0, ("ls", False, "not allowed"))
        self.assertEqual(got, expect)


if __name__ == "__main__":
    unittest.main()
