"""Tests for zero-bloat tool routing, `role:decision`, native HTTP/SSE MCP,
`mcp_cli_wrap` CLI/Docker tool wrapping, and Project lab-scope guardrails."""
from __future__ import annotations

import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
for p in (ROOT, HERE, os.path.join(HERE, "fakes")):
    if p not in sys.path:
        sys.path.insert(0, p)

import lab_scope  # noqa: E402
import mcp  # noqa: E402
import tool_router  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402
from test_api import Server  # noqa: E402


class _FakeMcpHttpServer:
    """Speaks both MCP Streamable HTTP (`POST /mcp`) and Burp-style HTTP+SSE
    (`GET /sse` -> `event: endpoint` + `POST /message`)."""

    def __init__(self, tools_list, prefix="item"):
        self.tools_list = tools_list
        self.calls = []
        self.sse_queues: list[queue.Queue] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _rpc_reply(self, msg):
                method = msg.get("method")
                rid = msg.get("id")
                params = msg.get("params") or {}
                if rid is None:
                    return None
                if method == "initialize":
                    return {"jsonrpc": "2.0", "id": rid, "result": {
                        "protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake-" + prefix, "version": "1"},
                    }}
                if method == "tools/list":
                    return {"jsonrpc": "2.0", "id": rid, "result": {"tools": outer.tools_list}}
                if method == "tools/call":
                    outer.calls.append((params.get("name"), params.get("arguments")))
                    return {"jsonrpc": "2.0", "id": rid, "result": {
                        "content": [{"type": "text", "text": "%s:%s:%s" % (
                            prefix, params.get("name"), json.dumps(params.get("arguments") or {}, sort_keys=True))}],
                        "isError": False,
                    }}
                if method == "ping":
                    return {"jsonrpc": "2.0", "id": rid, "result": {}}
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "unknown"}}

            def do_GET(self):
                if self.path.startswith("/sse"):
                    q = queue.Queue()
                    outer.sse_queues.append(q)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(b"event: endpoint\ndata: /message?sessionId=burp1\n\n")
                    self.wfile.flush()
                    try:
                        while True:
                            item = q.get(timeout=30)
                            if item is None:
                                break
                            payload = ("event: message\ndata: %s\n\n" % json.dumps(item)).encode("utf-8")
                            self.wfile.write(payload)
                            self.wfile.flush()
                    except Exception:
                        pass
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or "0")
                msg = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                rep = self._rpc_reply(msg)
                if self.path.startswith("/message"):
                    for q in list(outer.sse_queues):
                        if rep is not None:
                            q.put(rep)
                    self.send_response(202)
                    self.end_headers()
                    return
                if self.path.startswith("/mcp"):
                    if rep is None:
                        self.send_response(202)
                        self.end_headers()
                        return
                    raw = json.dumps(rep).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Mcp-Session-Id", "sess-123")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(404)
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        for q in list(self.sse_queues):
            q.put(None)
        self.httpd.shutdown()
        self.httpd.server_close()


class ToolRouterAndLabScopeUnitTest(unittest.TestCase):
    def test_lab_scope_parsing_extraction_and_enforcement(self):
        allow = lab_scope.clean_targets("127.0.0.1, 10.10.0.0/16, *.lab.local")
        self.assertEqual(allow, ["127.0.0.1", "10.10.0.0/16", "*.lab.local"])
        with self.assertRaises(ValueError):
            lab_scope.clean_targets(["not a valid host!!"])

        # Allowed targets pass (including Burp's targetHostname & local filenames)
        ok, bad = lab_scope.check_call_scope(allow, {"targetHostname": "api.lab.local", "port": 443})
        self.assertTrue(ok, bad)
        ok, bad = lab_scope.check_call_scope(allow, {"command": "artex scan --target 10.10.4.25 --out report.json"})
        self.assertTrue(ok, bad)

        # Out-of-scope public host or IP is caught
        ok, bad = lab_scope.check_call_scope(allow, {"targetHostname": "prod.example.com"})
        self.assertFalse(ok)
        self.assertIn("prod.example.com", bad)

        ok, bad = lab_scope.check_call_scope(allow, {"command": "curl -i https://8.8.8.8/test"})
        self.assertFalse(ok)
        self.assertIn("8.8.8.8", bad)

    def test_zero_bloat_selection_meta_tool_and_decision_model_fallback(self):
        defs = [
            {"type": "function", "function": {"name": "terminal__run", "description": "Run sandboxed bash command", "parameters": {}}},
        ]
        for i in range(10):
            defs.append({"type": "function", "function": {
                "name": "burp__tool_%d" % i, "description": "Burp proxy HTTP repeater tool %d" % i, "parameters": {}}})
        for i in range(10):
            defs.append({"type": "function", "function": {
                "name": "playwright__act_%d" % i, "description": "Browser DOM click %d" % i, "parameters": {}}})

        # Generic prompt: only Bash + bb__use_tools (2 tools instead of 21!)
        sel, info = tool_router.select_turn_tools(
            defs, query="Explain how TCP window scaling works", terminal_names={"terminal__run"})
        names = [t["function"]["name"] for t in sel]
        self.assertEqual(names, ["terminal__run", tool_router.META_TOOL_NAME])
        self.assertTrue(info["meta_added"])

        # Mentioning Burp auto-loads burp__* alongside Bash
        sel2, _ = tool_router.select_turn_tools(
            defs, query="Check the HTTP proxy history in burp", terminal_names={"terminal__run"})
        names2 = {t["function"]["name"] for t in sel2}
        self.assertIn("terminal__run", names2)
        self.assertIn("burp__tool_0", names2)
        self.assertNotIn("playwright__act_0", names2)

        # Decision model drop-in router picks playwright cleanly, and falls back if broken
        mr = tool_router.ModelDecisionRouter(lambda _p: '{"servers": ["playwright"], "skills": []}')
        sel3, info3 = tool_router.select_turn_tools(
            defs, query="Take a screenshot of the login page", terminal_names={"terminal__run"}, router=mr)
        self.assertEqual(info3["router"], "decision_model")
        self.assertIn("playwright__act_0", {t["function"]["name"] for t in sel3})

        broken_mr = tool_router.ModelDecisionRouter(lambda _p: "not valid json")
        sel4, info4 = tool_router.select_turn_tools(
            defs, query="Open burp repeater", terminal_names={"terminal__run"}, router=broken_mr)
        self.assertEqual(info4["router"], "heuristic")
        self.assertIn("burp__tool_0", {t["function"]["name"] for t in sel4})


class EndToEndSmartToolsAndLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.data = os.path.join(cls.tmp, "data")
        os.makedirs(cls.data, exist_ok=True)

        # Stand-in CLI binary for `artex`
        cls.artex_bin = os.path.join(cls.tmp, "fake_artex.py")
        with open(cls.artex_bin, "w", encoding="utf-8") as f:
            f.write(
                "import sys\n"
                "if '--help' in sys.argv:\n"
                "    print('artex usage: --check --target HOST')\n"
                "else:\n"
                "    print('ARTEX_ARGS=' + json.dumps(sys.argv[1:]))\n"
                if False else
                "import json, sys\n"
                "if '--help' in sys.argv:\n"
                "    print('artex usage: --check --target HOST')\n"
                "else:\n"
                "    print('ARTEX_ARGS=' + json.dumps(sys.argv[1:]))\n"
            )

        # Stand-in Burp Suite SSE MCP server (8 tools) + Streamable HTTP server (8 tools)
        burp_tools = [
            {"name": "send_http1_request", "description": "Send HTTP/1.1 request via Burp",
             "inputSchema": {"type": "object", "properties": {"targetHostname": {"type": "string"}}},
             "annotations": {"readOnlyHint": True}},
        ] + [{"name": "burp_extra_%d" % i, "description": "Burp helper %d" % i,
              "inputSchema": {"type": "object", "properties": {}},
              "annotations": {"readOnlyHint": True}} for i in range(7)]

        http_tools = [
            {"name": "scan_asset", "description": "Check lab asset status",
             "inputSchema": {"type": "object", "properties": {"host": {"type": "string"}}},
             "annotations": {"readOnlyHint": True}},
        ] + [{"name": "asset_extra_%d" % i, "description": "Asset helper %d" % i,
              "inputSchema": {"type": "object", "properties": {}},
              "annotations": {"readOnlyHint": True}} for i in range(7)]

        cls.burp_mcp = _FakeMcpHttpServer(burp_tools, prefix="burp").start()
        cls.asset_mcp = _FakeMcpHttpServer(http_tools, prefix="asset").start()
        cls.eng = FakeEngine(models=[{"id": "main-model", "max_model_len": 32768},
                                     {"id": "router-small", "max_model_len": 8192}]).start()

        ws = os.path.join(cls.tmp, "ws")
        cls.srv = Server(cls.data, {
            "gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}],
            "mcp_servers": {
                "terminal": {"command": "python3", "args": ["mcp_terminal.py", ws], "enabled": True},
            },
            "tool_policy": {"*": "allow"},
        }, env={"BYTEBUNKER_HOME": os.path.join(cls.tmp, "apphome")})      # a wrapped tool's default folder is in here

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        cls.burp_mcp.stop()
        cls.asset_mcp.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_1_native_sse_http_and_cli_wrap_servers_work_without_node(self):
        # 1. Add Burp Suite via native SSE URL (root URL auto-discovers /sse!)
        st, r = self.srv.request("POST", "/api/mcp", {
            "action": "add", "name": "burp", "url": self.burp_mcp.base_url + "/",
            "transport": "sse", "description": "Burp Suite HTTP proxy and repeater",
        })
        self.assertEqual(st, 200, r)
        self.assertEqual(r["servers"]["burp"]["state"], "ready", r["servers"])
        self.assertEqual(r["servers"]["burp"]["tools"], 8)

        # 2. Add Streamable HTTP MCP server
        st, r = self.srv.request("POST", "/api/mcp", {
            "action": "add", "name": "assets", "url": self.asset_mcp.base_url + "/mcp",
            "transport": "http", "description": "Lab asset inventory",
        })
        self.assertEqual(st, 200, r)
        self.assertEqual(r["servers"]["assets"]["state"], "ready", r["servers"])

        # 3. Wrap `artex` CLI command via built-in mcp_cli_wrap (shell=False safety!)
        wrap_cmd = '"%s" "%s"' % (sys.executable, self.artex_bin)
        st, r = self.srv.request("POST", "/api/mcp", {
            "action": "add", "name": "artex", "wrap_cmd": wrap_cmd,
            "description": "Artex lab infrastructure security verification", "readonly": True,
        })
        self.assertEqual(st, 200, r)
        self.assertEqual(r["servers"]["artex"]["state"], "ready", r["servers"])
        self.assertEqual(r["servers"]["artex"]["tools"], 2)

        # Shell metacharacters in args are passed literally as argv tokens, NEVER executed by a shell
        st, out = self.srv.request("POST", "/api/tool-call", {
            "name": "artex__run", "arguments": {"args": "--check 10.10.1.5 '; echo PWNED'"},
        })
        self.assertEqual(st, 200, out)
        self.assertFalse(out["isError"], out)
        self.assertIn('ARTEX_ARGS=["--check", "10.10.1.5", "; echo PWNED"]', out["content"])

    def test_2_zero_bloat_progressive_hot_load_and_lab_project_guardrail(self):
        self.eng.clear()
        # Turn 1: Generic prompt -> sends only `terminal__run` + `bb__use_tools` (2 tools out of 19!)
        # Model calls `bb__use_tools({"packs": ["burp"]})` on hop 0, unlocking `burp__*` on hop 1!
        self.eng.script([
            {"tool_calls": [{"id": "c1", "name": "bb__use_tools", "arguments": '{"packs":["burp"]}'}]},
            {"tool_calls": [{"id": "c2", "name": "burp__send_http1_request", "arguments": '{"targetHostname":"10.10.0.12"}'}]},
            {"content": "Checked 10.10.0.12 via Burp."},
        ])
        st, r = self.srv.request("POST", "/api/sessions/new/turns", {
            "text": "Inspect the login endpoint response headers", "model": "main-model",
        }, headers={"X-BB-Client": "cli"})
        self.assertEqual(st, 202, r)
        frames = self.srv.sse("/api/runs/%s/events" % r["run"], timeout=25,
                              until=lambda fr: json.loads(fr[-1]["data"])["type"] == "finished")
        self.assertEqual(json.loads(frames[-1]["data"])["data"]["state"], "done")

        hop0_tools = [t["function"]["name"] for t in self.eng.requests[0]["body"]["tools"]]
        self.assertEqual(hop0_tools, ["terminal__run", "bb__use_tools"])
        hop1_tools = [t["function"]["name"] for t in self.eng.requests[1]["body"]["tools"]]
        self.assertIn("burp__send_http1_request", hop1_tools)

        # Turn 2: Scoped Lab Project pins `burp` + `artex` and enforces `allowed_targets`
        st, pr = self.srv.request("POST", "/api/projects", {
            "action": "save",
            "project": {
                "name": "Home Lab Audit",
                "mcp_servers": ["burp", "artex"],
                "allowed_targets": ["127.0.0.1", "10.10.0.0/16", "*.lab.local"],
            },
        })
        self.assertEqual(st, 200, pr)
        pid = pr["id"]

        calls_before = len(self.burp_mcp.calls)
        self.eng.clear()
        self.eng.script([
            # First tries out-of-scope public domain -> blocked by lab_scope before hitting Burp!
            {"tool_calls": [{"id": "b1", "name": "burp__send_http1_request", "arguments": '{"targetHostname":"outside.example.com"}'}]},
            # Then calls in-scope lab host -> allowed!
            {"tool_calls": [{"id": "b2", "name": "burp__send_http1_request", "arguments": '{"targetHostname":"portal.lab.local"}'}]},
            {"content": "Completed in-scope lab check."},
        ])
        st, r2 = self.srv.request("POST", "/api/sessions/new/turns", {
            "text": "Verify TLS headers on the portal", "model": "main-model", "project": pid,
        }, headers={"X-BB-Client": "cli"})
        self.assertEqual(st, 202, r2)
        frames2 = self.srv.sse("/api/runs/%s/events" % r2["run"], timeout=25,
                               until=lambda fr: json.loads(fr[-1]["data"])["type"] == "finished")
        tool_results = [json.loads(f["data"])["data"] for f in frames2 if json.loads(f["data"])["type"] == "tool_result"]
        self.assertTrue(tool_results[0]["is_error"])
        self.assertIn("blocked by project lab scope", tool_results[0]["content"])
        self.assertFalse(tool_results[1]["is_error"])
        # Only the 1 in-scope call actually reached the Burp MCP server
        self.assertEqual(len(self.burp_mcp.calls) - calls_before, 1)
        self.assertEqual(self.burp_mcp.calls[-1][1]["targetHostname"], "portal.lab.local")

        # Audit log recorded the blocked out-of-scope attempt
        _, aud = self.srv.request("GET", "/api/audit?category=access")
        actions = [e["action"] for e in aud.get("entries") or []]
        self.assertIn("project.scope_blocked", actions)

    def test_3_role_decision_can_be_configured_in_settings(self):
        st, r = self.srv.request("POST", "/api/settings", {"roles": {"decision": "router-small"}})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["roles"]["decision"], "router-small")


if __name__ == "__main__":
    unittest.main()
