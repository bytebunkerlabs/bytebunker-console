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


class GatewayTranslationTest(unittest.TestCase):
    """The translation and its helpers on their own: no server, no engine."""

    def test_a_picture_counts_as_a_picture_not_as_its_base64(self):
        import gateway_api as gw
        body = {"max_tokens": 4000, "messages": [{"role": "user", "content": [
            {"type": "text", "text": "what is this"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 400000}}]}]}
        gw.fit_max_tokens(body, 16384)
        self.assertEqual(body["max_tokens"], 4000)
        # the same picture in a Messages request, through the translation
        oai = gw.to_openai({"max_tokens": 4000, "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "A" * 400000}}]}]}, "m")
        gw.fit_max_tokens(oai, 16384)
        self.assertEqual(oai["max_tokens"], 4000)
        # words still count: a prompt that nearly fills the window leaves little room
        wordy = {"max_tokens": 4000, "messages": [{"role": "user", "content": "word " * 9000}]}
        gw.fit_max_tokens(wordy, 16384)
        self.assertLess(wordy["max_tokens"], 4000)

    def test_a_tool_results_picture_follows_the_tool_messages_in_one_user_message(self):
        import gateway_api as gw
        pic = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}
        oai = gw.to_openai({"max_tokens": 10, "messages": [
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "shot", "input": {}},
                                              {"type": "tool_use", "id": "t2", "name": "shot", "input": {}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "the login page"}, pic]},
                {"type": "tool_result", "tool_use_id": "t2", "content": [pic]},
                {"type": "text", "text": "which one is broken?"}]}]}, "m")
        msgs = oai["messages"]
        self.assertEqual([m["role"] for m in msgs], ["assistant", "tool", "tool", "user"])
        self.assertEqual(msgs[1]["content"], "the login page")
        self.assertIn("picture that follows", msgs[2]["content"])          # never an empty tool message
        self.assertEqual([p["type"] for p in msgs[3]["content"]], ["image_url", "image_url", "text"])
        self.assertTrue(msgs[3]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,"))
        # a tool result of words alone is as it was
        plain = gw.to_openai({"max_tokens": 10, "messages": [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "done"}]}]}, "m")
        self.assertEqual(plain["messages"], [{"role": "tool", "tool_call_id": "t1", "content": "done"}])

    def test_a_pdf_document_is_refused_and_a_text_document_is_not(self):
        import gateway_api as gw
        ask = lambda src: {"max_tokens": 10, "messages": [{"role": "user", "content": [{"type": "document", "source": src}]}]}
        for src in ({"type": "base64", "media_type": "application/pdf", "data": "JVBERi0="},
                    {"type": "url", "url": "https://example.com/a.pdf"}):
            self.assertIn("PDF", gw.refused_content(ask(src)))
        # a document by file id is one the engine cannot fetch: refused the same way
        self.assertIn("file id", gw.refused_content(ask({"type": "file", "file_id": "file_0123"})))
        self.assertIsNone(gw.refused_content(ask({"type": "text", "media_type": "text/plain", "data": "plain words"})))
        # (a document given as content blocks is not refused: the translation drops it)
        self.assertIsNone(gw.refused_content(ask({"type": "content", "content": [{"type": "text", "text": "words"}]})))
        inside = {"messages": [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0="}}]}]}]}
        self.assertIn("PDF", gw.refused_content(inside))
        self.assertIsNone(gw.refused_content({"messages": "hello"}))

    def test_the_overflow_retry_knows_every_phrasing_the_runner_knows(self):
        import gateway_api as gw
        older = ("This model's maximum context length is 16384 tokens. However, you requested 20000 tokens "
                 "(14000 in the messages, 6000 in the completion). Please reduce the length of the messages or completion.")
        exact = "This model's maximum context length is 16384 tokens. However, your prompt contains 14000 input tokens."
        floor = ("This model's maximum context length is 16384 tokens. However, you requested 6000 output tokens and "
                 "your prompt contains at least 14000 input tokens, for a total of at least 20000 tokens.")
        for text in (older, exact, floor, json.dumps({"error": {"message": older}})):
            body = {"max_tokens": 6000}
            self.assertTrue(gw.refit_after(text, body), text)
            self.assertEqual(body["max_tokens"], 16384 - 14000 - 16)
        # a prompt that is over the window by itself: no smaller reply makes it fit
        body = {"max_tokens": 6000}
        self.assertFalse(gw.refit_after("request (20000 tokens) exceeds the available context size (16384 tokens)", body))
        self.assertFalse(gw.refit_after("some other refusal", body))
        self.assertEqual(body["max_tokens"], 6000)

    def test_a_streamed_call_with_no_index_stays_one_block(self):
        import gateway_api as gw
        frag = lambda **tc: {"choices": [{"index": 0, "delta": {"tool_calls": [tc]}, "finish_reason": None}]}

        def run(chunks):
            t, events = gw.StreamTranslator("m"), []
            for c in chunks:
                events += t.feed(c)
            events += t.end()
            blocks = [d["content_block"] for e, d in events if e == "content_block_start"]
            args = {}
            for e, d in events:
                if e == "content_block_delta" and d["delta"]["type"] == "input_json_delta":
                    args[d["index"]] = args.get(d["index"], "") + d["delta"]["partial_json"]
            return [(b["id"], b["name"]) for b in blocks], args

        # the id and the name once, then the arguments with neither an id nor an index
        self.assertEqual(run([frag(id="call_9", type="function", function={"name": "read", "arguments": ""}),
                              frag(function={"arguments": '{"path":'}), frag(function={"arguments": '"a.txt"}'})]),
                         ([("call_9", "read")], {0: '{"path":"a.txt"}'}))
        # the open call said again (its name, before any arguments came) is not a second call,
        # with no id on either fragment or with an id on one of them only
        for second_id in ({}, {"id": "c1"}):
            blocks, args = run([frag(function={"name": "read", "arguments": ""}),
                                frag(function={"name": "read", "arguments": '{"a":1}'}, **second_id)])
            self.assertEqual(([n for _, n in blocks], args), (["read"], {0: '{"a":1}'}))
        # two different ids are two calls, even under one name and before any arguments
        self.assertEqual(run([frag(id="c1", function={"name": "read", "arguments": ""}),
                              frag(id="c2", function={"name": "read", "arguments": ""}),
                              frag(function={"arguments": '{"a":2}'})]),
                         ([("c1", "read"), ("c2", "read")], {1: '{"a":2}'}))
        # with no index, a second call starts at a new name, or at the same name once arguments have come
        blocks, args = run([frag(id="c1", function={"name": "read", "arguments": '{"a":1}'}),
                            frag(id="c2", function={"name": "read", "arguments": '{"a":2}'}),
                            frag(function={"name": "write", "arguments": "{}"})])
        self.assertEqual(([n for _, n in blocks], args), (["read", "read", "write"], {0: '{"a":1}', 1: '{"a":2}', 2: "{}"}))
        # an engine that sends an index: as before
        self.assertEqual(run([frag(index=0, id="c1", function={"name": "read", "arguments": ""}),
                              frag(index=0, function={"arguments": '{"a":1}'}),
                              frag(index=1, id="c2", function={"name": "read", "arguments": ""}),
                              frag(index=1, function={"arguments": '{"a":2}'})]),
                         ([("c1", "read"), ("c2", "read")], {0: '{"a":1}', 1: '{"a":2}'}))

    def test_the_vision_role_takes_a_model_that_sees_or_none(self):
        import types
        import gateway_api as gw
        live = [{"id": "plain-big", "served": True}, {"id": "seer-vl", "served": True}]
        env = types.SimpleNamespace(router_cards=lambda: {}, router_live=lambda: {}, default_model=lambda: "plain-big",
                                    live_models=lambda: live, caps_for=lambda m: {"vision": m == "seer-vl"})
        self.assertEqual(gw._pick_via_router(env, "vision"), "seer-vl")
        env.caps_for = lambda m: {}
        self.assertIsNone(gw._pick_via_router(env, "vision"))
        self.assertEqual(gw._pick_via_router(env, "thinking"), "plain-big")      # the other roles fall back as before

    def test_a_keys_last_use_is_saved_at_most_once_a_minute(self):
        import types
        import gateway_api as gw
        saves = []
        env = types.SimpleNamespace(save_config=lambda: saves.append(1))
        key = {"id": "ck-minute-1", "kind": "client_key"}
        self.assertTrue(gw.save_last_used(key, env, now=1000.0))
        self.assertFalse(gw.save_last_used(key, env, now=1030.0))             # the same minute: no second write
        self.assertTrue(gw.save_last_used({"id": "ck-minute-2", "kind": "client_key"}, env, now=1030.0))
        self.assertTrue(gw.save_last_used(key, env, now=1061.0))
        self.assertEqual(len(saves), 3)
        # the app's own token is no client key; a server that gives no way to save is left alone
        self.assertFalse(gw.save_last_used({"id": "admin", "kind": "admin"}, env, now=5000.0))
        self.assertFalse(gw.save_last_used(key, types.SimpleNamespace(), now=5000.0))
        self.assertEqual(len(saves), 3)


def broken_engine(mode):
    """A stand-in engine whose answer to a chat completion is mode[0]: "error" (an error object
    under a 200) or "short" (a body that stops before its Content-Length)."""
    import threading
    from http.server import BaseHTTPRequestHandler
    from fake_engine import QuickHTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"object": "list", "data": [{"id": "broken-m", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.dumps({"error": {"message": "CUDA out of memory", "type": "InternalServerError"}}).encode()
            short = mode[0] == "short"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body) + (400 if short else 0)))
            self.end_headers()
            self.wfile.write(b'{"choices": [{"mess' if short else body)

    srv = QuickHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class GatewayFailureTest(unittest.TestCase):
    """What a client is told when the engine fails, or when the request cannot be served."""

    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": "plain-big", "max_model_len": 16384}]).start()
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"gateways": [{"name": "local", "url": cls.eng.url, "key": "", "enabled": True}],
                                    "roles": {"big": "plain-big"}})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def post(self, path, body):
        return self.srv.request("POST", path, body)        # the app's own token is a credential on /v1 too

    def chats(self):
        return [r["body"] for r in self.eng.requests if r["path"].rstrip("/").endswith("/chat/completions")]

    def test_an_anthropic_stream_that_fails_ends_in_an_error_event(self):
        ask = {"model": "plain-big", "max_tokens": 500, "stream": True, "messages": [{"role": "user", "content": "why"}]}
        # the engine closes the stream mid-reply: no finish_reason, no [DONE]
        self.eng.script([{"content": "The answer is forty-two because of the following long reasoning", "cut": 4}])
        st, raw = self.post("/v1/messages", ask)
        events = parse_anthropic_sse(raw)
        names = [e for e, _ in events]
        self.assertEqual(names[-1], "error", names)
        self.assertNotIn("message_delta", names)
        self.assertNotIn("message_stop", names)
        self.assertEqual(events[-1][1]["type"], "error")
        self.assertIn("closed the stream", events[-1][1]["error"]["message"])
        # the engine says what went wrong in a frame of its own
        self.eng.script([{"raw_sse": [
            'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"Partial "},"finish_reason":null}]}\n\n',
            'data: {"error":{"message":"CUDA out of memory","type":"InternalServerError","code":500}}\n\n']}])
        st, raw = self.post("/v1/messages", ask)
        events = parse_anthropic_sse(raw)
        self.assertEqual(events[-1][0], "error", events)
        self.assertEqual(events[-1][1]["error"]["message"], "CUDA out of memory")
        self.assertNotIn(b"end_turn", raw)
        # both are failed turns in the trace
        _, spans = self.srv.request("GET", "/api/traces/spans?limit=20")
        errors = [s.get("error") or "" for s in spans.get("spans") or []]
        self.assertTrue(any("closed the stream" in e for e in errors), errors)
        self.assertTrue(any("CUDA out of memory" in e for e in errors), errors)
        # a reply that ends well still ends well
        self.eng.script([{"content": "fine"}])
        st, raw = self.post("/v1/messages", ask)
        self.assertEqual([e for e, _ in parse_anthropic_sse(raw)][-2:], ["message_delta", "message_stop"])

    def test_an_anthropic_reply_that_fails_is_an_error_status(self):
        mode = ["error"]
        eng = broken_engine(mode)
        data = tempfile.mkdtemp()
        srv = Server(data, {"gateways": [{"name": "broken", "url": "http://127.0.0.1:%d/v1" % eng.server_address[1],
                                          "key": "", "enabled": True}]})
        try:
            ask = {"model": "broken-m", "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
            st, out = srv.request("POST", "/v1/messages", ask)
            self.assertEqual(st, 502, out)
            self.assertEqual((out["type"], out["error"]["message"]), ("error", "CUDA out of memory"))
            mode[0] = "short"                               # the reply stops half way
            st, out = srv.request("POST", "/v1/messages", ask)
            self.assertEqual(st, 502, out)
            self.assertEqual((out["type"], out["error"]["type"]), ("error", "api_error"))
            _, spans = srv.request("GET", "/api/traces/spans?limit=10")
            self.assertTrue(any("CUDA out of memory" in (s.get("error") or "") for s in spans.get("spans") or []), spans)
        finally:
            srv.stop()
            eng.shutdown()
            eng.server_close()
            shutil.rmtree(data, ignore_errors=True)

    def test_a_pdf_is_refused_in_the_anthropic_shape_and_never_reaches_the_engine(self):
        sent = len(self.eng.requests)
        pdf = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0xLjQK"}}
        for path in ("/v1/messages", "/v1/messages/count_tokens"):
            st, out = self.post(path, {"model": "plain-big", "max_tokens": 100, "messages": [
                {"role": "user", "content": [pdf, {"type": "text", "text": "summarise it"}]}]})
            self.assertEqual(st, 400, out)
            self.assertEqual((out["type"], out["error"]["type"]), ("error", "invalid_request_error"))
            self.assertIn("PDF", out["error"]["message"])
        st, out = self.post("/v1/messages", {"model": "plain-big", "max_tokens": 100, "messages": [
            {"role": "user", "content": [{"type": "document", "source": {"type": "file", "file_id": "file_0123"}}]}]})
        self.assertEqual((st, out["error"]["type"]), (400, "invalid_request_error"), out)
        self.assertIn("file id", out["error"]["message"])
        self.assertEqual(len(self.eng.requests), sent)
        # a document of plain text goes through as text
        self.eng.script([{"content": "read it"}])
        st, out = self.post("/v1/messages", {"model": "plain-big", "max_tokens": 100, "messages": [{"role": "user", "content": [
            {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "PLAIN DOC"}}]}]})
        self.assertEqual(st, 200, out)
        self.assertIn("PLAIN DOC", json.dumps(self.chats()[-1]["messages"]))

    def test_an_overflow_in_the_engines_older_words_is_retried_with_a_smaller_reply(self):
        sent = len(self.chats())
        self.eng.script([{"overflow": {"ctx": 16384, "requested": 20000, "prompt": 14000}}, {"content": "fits now"}])
        st, out = self.post("/v1/messages", {"model": "plain-big", "max_tokens": 6000,
                                             "messages": [{"role": "user", "content": "x"}]})
        self.assertEqual(st, 200, out)
        self.assertEqual(len(self.chats()) - sent, 2)
        self.assertEqual(self.chats()[-1]["max_tokens"], 16384 - 14000 - 16)

    def test_a_max_tokens_that_is_no_number_is_a_400_in_each_apis_own_shape(self):
        msgs = [{"role": "user", "content": "x"}]
        st, out = self.post("/v1/messages", {"model": "plain-big", "max_tokens": "abc", "messages": msgs})
        self.assertEqual(st, 400, out)
        self.assertEqual((out["type"], out["error"]["type"]), ("error", "invalid_request_error"))
        st, out = self.post("/v1/chat/completions", {"model": "plain-big", "max_tokens": [1], "messages": msgs})
        self.assertEqual(st, 400, out)
        self.assertEqual((out["error"]["code"], out["error"]["type"]), (400, "invalid_request_error"))
        self.assertIn("max_tokens", out["error"]["message"])

    def test_the_vision_role_with_no_vision_model_is_not_found(self):
        msgs = [{"role": "user", "content": "x"}]
        st, out = self.post("/v1/messages", {"model": "role:vision", "max_tokens": 10, "messages": msgs})
        self.assertEqual(st, 404, out)
        self.assertEqual(out["error"]["type"], "not_found_error")
        st, out = self.post("/v1/chat/completions", {"model": "role:vision", "messages": msgs})
        self.assertEqual(st, 404, out)
        # the other roles are answered as before
        self.eng.script([{"content": "thought"}])
        st, out = self.post("/v1/messages", {"model": "role:thinking", "max_tokens": 10, "messages": msgs})
        self.assertEqual(st, 200, out)

    def test_a_request_with_a_picture_keeps_its_max_tokens_on_both_routes(self):
        self.eng.script([{"content": "a cat"}, {"content": "a cat"}])
        st, out = self.post("/v1/chat/completions", {"model": "plain-big", "max_tokens": 4000, "messages": [
            {"role": "user", "content": [{"type": "text", "text": "what is this"},
                                         {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 400000}}]}]})
        self.assertEqual(st, 200, out)
        self.assertEqual(self.chats()[-1]["max_tokens"], 4000)
        st, out = self.post("/v1/messages", {"model": "plain-big", "max_tokens": 4000, "messages": [
            {"role": "user", "content": [{"type": "text", "text": "what is this"},
                                         {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "A" * 400000}}]}]})
        self.assertEqual(st, 200, out)
        self.assertEqual(self.chats()[-1]["max_tokens"], 4000)


if __name__ == "__main__":
    unittest.main()
