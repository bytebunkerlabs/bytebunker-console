"""End-to-end tests for the local OpenAI (/v1/*) + Anthropic (/v1/messages) API gateway (S6.2)."""
import http.client
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
sys.path.insert(0, ROOT)

from fake_engine import FakeEngine  # noqa: E402
from test_api import HttpError, Server  # noqa: E402


def raw_http(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    hdrs = {"Host": "127.0.0.1:%d" % port}
    payload = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        payload = json.dumps(body).encode("utf-8")
    if headers:
        hdrs.update(headers)
    conn.request(method, path, body=payload, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read()
    status = resp.status
    conn.close()
    return status, raw


def parse_anthropic_sse(raw_bytes):
    events = []
    cur_ev = None
    for line in raw_bytes.decode("utf-8").splitlines():
        if line.startswith("event:"):
            cur_ev = line[6:].strip()
        elif line.startswith("data:"):
            events.append((cur_ev, json.loads(line[5:].strip())))
            cur_ev = None
    return events


class GatewayApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[
            {"id": "qwen3-32b", "max_model_len": 16384},
            {"id": "glm-flash", "max_model_len": 8192},
        ]).start()
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {
            "gateways": [{"name": "local", "url": cls.eng.url, "key": "", "enabled": True}],
            "roles": {"big": "qwen3-32b", "fast": "glm-flash"},
        })

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def test_1_client_key_lifecycle_and_strict_admin_isolation(self):
        # Unauthenticated /v1/models is rejected with 401
        code, raw = raw_http(self.srv.port, "GET", "/v1/models")
        self.assertEqual(code, 401, raw)

        # Create a scoped client key via admin API
        code, created = self.srv.request("POST", "/api/client-keys", {"action": "create", "name": "claude-code"})
        self.assertEqual(code, 200)
        key_obj = created["key"]
        raw_token = key_obj["token"]
        self.assertTrue(raw_token.startswith("sk-bb-"))

        # Verify config.json stores ONLY sha256 digest, NEVER the raw token!
        with open(self.srv.cfg, encoding="utf-8") as f:
            disk_cfg = f.read()
        self.assertNotIn(raw_token, disk_cfg)
        self.assertIn(key_obj["id"], disk_cfg)

        # Scoped key CANNOT access /api/* admin endpoints!
        for admin_path in ("/api/config", "/api/client-keys", "/api/settings"):
            c_adm, _ = raw_http(self.srv.port, "GET", admin_path, headers={"Authorization": "Bearer " + raw_token})
            self.assertEqual(c_adm, 401, admin_path)
            c_adm2, _ = raw_http(self.srv.port, "GET", admin_path, headers={"X-BB-Token": raw_token})
            self.assertEqual(c_adm2, 401, admin_path)

        # Scoped key CAN access /v1/models in both OpenAI and Anthropic shapes!
        c_oai, b_oai = raw_http(self.srv.port, "GET", "/v1/models", headers={"Authorization": "Bearer " + raw_token})
        self.assertEqual(c_oai, 200)
        oai_models = [m["id"] for m in json.loads(b_oai)["data"]]
        self.assertIn("qwen3-32b", oai_models)
        self.assertIn("role:big", oai_models)
        self.assertIn("role:fast", oai_models)

        c_ant, b_ant = raw_http(self.srv.port, "GET", "/v1/models",
                                headers={"x-api-key": raw_token, "anthropic-version": "2023-06-01"})
        self.assertEqual(c_ant, 200)
        ant_body = json.loads(b_ant)
        self.assertEqual(ant_body["data"][0]["type"], "model")

        # Revoke key and confirm immediate 401 on /v1/models
        c_rev, _ = self.srv.request("POST", "/api/client-keys", {"action": "revoke", "id": key_obj["id"]})
        self.assertEqual(c_rev, 200)
        c_after, _ = raw_http(self.srv.port, "GET", "/v1/models", headers={"Authorization": "Bearer " + raw_token})
        self.assertEqual(c_after, 401)

    def test_2_openai_chat_completions_virtual_roles_and_streaming(self):
        _, created = self.srv.request("POST", "/api/client-keys", {"action": "create", "name": "cursor"})
        tok = created["key"]["token"]
        hdr = {"Authorization": "Bearer " + tok}

        # Non-streaming with virtual role:fast -> glm-flash
        self.eng.script([{"content": "fast answer", "prompt_tokens": 12, "completion_tokens": 5}])
        code, raw = raw_http(self.srv.port, "POST", "/v1/chat/completions", {
            "model": "role:fast",
            "messages": [{"role": "user", "content": "ping"}],
        }, headers=hdr)
        self.assertEqual(code, 200, raw)
        resp = json.loads(raw)
        self.assertEqual(resp["choices"][0]["message"]["content"], "fast answer")
        self.assertEqual(self.eng.requests[-1]["body"]["model"], "glm-flash")

        # Streaming SSE
        self.eng.script([{"content": "streamed reply", "prompt_tokens": 10, "completion_tokens": 4}])
        code, raw = raw_http(self.srv.port, "POST", "/v1/chat/completions", {
            "model": "auto",
            "stream": True,
            "messages": [{"role": "user", "content": "stream please"}],
        }, headers=hdr)
        self.assertEqual(code, 200)
        self.assertIn(b"data: [DONE]", raw)
        chunks = [
            json.loads(ln[5:].strip())
            for ln in raw.decode("utf-8").splitlines()
            if ln.startswith("data:") and ln[5:].strip() != "[DONE]"
        ]
        joined = "".join((c["choices"][0]["delta"].get("content") or "") for c in chunks if c.get("choices"))
        self.assertEqual(joined, "streamed reply")

    def test_3_anthropic_messages_tools_thinking_stream_and_observability(self):
        _, created = self.srv.request("POST", "/api/client-keys", {"action": "create", "name": "claude-cli"})
        tok = created["key"]["token"]
        hdr = {"x-api-key": tok, "anthropic-version": "2023-06-01"}

        # 1) Non-streaming tool_use + thinking response via claude-3-5-haiku alias -> role:fast (glm-flash)
        self.eng.script([{
            "reasoning": "check file first",
            "content": "Let me read that.",
            "tool_calls": [{"id": "toolu_abc123", "name": "read_file", "arguments": {"path": "README.md"}}],
            "prompt_tokens": 25,
            "completion_tokens": 14,
        }])
        code, raw = raw_http(self.srv.port, "POST", "/v1/messages", {
            "model": "claude-3-5-haiku-20241022",
            "max_tokens": 1024,
            "system": "You are a coding assistant.",
            "tools": [{
                "name": "read_file",
                "description": "Read a file",
                "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
            }],
            "messages": [{"role": "user", "content": "Read README.md"}],
        }, headers=hdr)
        self.assertEqual(code, 200, raw)
        msg = json.loads(raw)
        self.assertEqual(msg["role"], "assistant")
        self.assertEqual(msg["stop_reason"], "tool_use")
        self.assertEqual(self.eng.requests[-1]["body"]["model"], "glm-flash")
        types_seen = [b["type"] for b in msg["content"]]
        self.assertEqual(types_seen, ["thinking", "text", "tool_use"])
        self.assertEqual(msg["content"][2]["input"], {"path": "README.md"})

        # 2) Streaming Anthropic SSE with tool_result roundtrip + thinking + text + tool_use
        self.eng.script([{
            "reasoning": "readme looks good",
            "content": "Done!",
            "prompt_tokens": 40,
            "completion_tokens": 8,
        }])
        code, raw = raw_http(self.srv.port, "POST", "/v1/messages", {
            "model": "role:big",
            "max_tokens": 2048,
            "stream": True,
            "messages": [
                {"role": "user", "content": "Read README.md"},
                {"role": "assistant", "content": msg["content"]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_abc123", "content": "# Hello World"},
                ]},
            ],
        }, headers=hdr)
        self.assertEqual(code, 200, raw)
        events = parse_anthropic_sse(raw)
        ev_names = [e[0] for e in events]
        self.assertEqual(ev_names[0], "message_start")
        self.assertIn("content_block_start", ev_names)
        self.assertIn("content_block_delta", ev_names)
        self.assertIn("message_delta", ev_names)
        self.assertEqual(ev_names[-1], "message_stop")
        thinking_deltas = "".join(
            d["delta"]["thinking"] for ev, d in events
            if ev == "content_block_delta" and d.get("delta", {}).get("type") == "thinking_delta"
        )
        text_deltas = "".join(
            d["delta"]["text"] for ev, d in events
            if ev == "content_block_delta" and d.get("delta", {}).get("type") == "text_delta"
        )
        self.assertEqual(thinking_deltas, "readme looks good")
        self.assertEqual(text_deltas, "Done!")

        # 3) count_tokens endpoint works
        c_tok, b_tok = raw_http(self.srv.port, "POST", "/v1/messages/count_tokens", {
            "model": "role:big",
            "messages": [{"role": "user", "content": "Count these tokens please."}],
        }, headers=hdr)
        self.assertEqual(c_tok, 200)
        self.assertGreaterEqual(json.loads(b_tok)["input_tokens"], 1)

        # 4) Verify every /v1/* call landed in ByteBunker's Traces and Usage ledger!
        _, spans_resp = self.srv.request("GET", "/api/traces/spans?limit=10")
        purposes = [s.get("purpose") for s in spans_resp.get("spans") or []]
        # Also check usage.jsonl directly
        with open(os.path.join(self.data, "usage.jsonl"), encoding="utf-8") as f:
            usage_rows = [json.loads(ln) for ln in f if ln.strip()]
        self.assertTrue(any(str(r.get("source") or "").startswith("v1:") for r in usage_rows), usage_rows)
        self.assertGreaterEqual(len(spans_resp.get("spans") or []), 3)


if __name__ == "__main__":
    unittest.main()
