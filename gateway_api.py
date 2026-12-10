"""Local OpenAI (/v1/*) and Anthropic (/v1/messages) API gateway.

Lets external coding tools and SDKs (Claude Code, Cursor, Continue, Aider,
openai-python, anthropic-sdk) talk to ByteBunker's live local models through a
single endpoint on 127.0.0.1:<port>, authenticated with scoped client keys
(`sk-bb-...`) that grant inference on `/v1/*` only and never expose `/api/*`
admin, terminal, or configuration routes.

Supports:
  - Scoped client keys stored as SHA-256 digests (`CFG["client_keys"]`),
    verified in constant time with `hmac.compare_digest`
  - Concrete model IDs, `id@gateway` pins, `"auto"`, virtual roles
    (`role:big`, `role:fast`, `role:thinking`, `role:vision`), and Claude model
    aliases (`claude-*haiku*` -> `role:fast`, `claude-*` -> `role:big`) with
    automatic live-gateway failover
  - OpenAI `/v1/models`, `/v1/chat/completions`, `/v1/completions`,
    `/v1/embeddings` (streaming SSE and non-streaming JSON)
  - Anthropic `/v1/messages` and `/v1/messages/count_tokens` (system, text,
    images, documents, `tool_use` / `tool_result`, `thinking` blocks,
    streaming Anthropic SSE events, and context-window `max_tokens` fitting)
  - FullByteBunker observability (`TRACE.log("chat", ...)` and `usage.jsonl`)
"""
import fnmatch
import hashlib
import hmac
import io
import json
import re
import secrets
import time
import urllib.error
import urllib.request
import uuid

import router as routermod
import runner as runnermod
import traces as tracemod
import upstream as upstreammod

MAX_V1_BODY = 64 * 1024 * 1024
UPSTREAM_TIMEOUT = 600
VIRTUAL_MODELS = ("auto", "role:big", "role:fast", "role:thinking", "role:vision")

ANTHROPIC_ERRORS = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    415: "invalid_request_error",
    422: "invalid_request_error",
    429: "rate_limit_error",
    500: "api_error",
    502: "api_error",
    503: "overloaded_error",
    504: "api_error",
}


def sha256_hex(value):
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


# ------------------------------------------------------- scoped client keys --

def list_keys(cfg):
    """Public metadata for configured client keys (never digests or raw secrets)."""
    out = []
    for rec in (cfg.get("client_keys") or []):
        if not isinstance(rec, dict) or not rec.get("id") or not rec.get("sha256"):
            continue
        out.append({
            "id": str(rec["id"]),
            "name": str(rec.get("name") or "client"),
            "prefix": str(rec.get("prefix") or "sk-bb-"),
            "models": list(rec.get("models") or ["*"]),
            "created": rec.get("created"),
            "last_used": rec.get("last_used"),
        })
    return out


def create_key(cfg, name, models=None):
    """Mint a new `sk-bb-...` key, store only its SHA-256 digest in `cfg`, and
    return `{id, name, prefix, token, models, created}` (raw token shown once)."""
    clean_name = re.sub(r"[\r\n\t]+", " ", str(name or "").strip())[:60] or "local-tool"
    allowed_models = [str(m).strip() for m in (models or ["*"]) if str(m).strip()][:32] or ["*"]
    raw = "sk-bb-" + secrets.token_urlsafe(24)
    now = int(time.time())
    stored = {
        "id": "ck-" + uuid.uuid4().hex[:10],
        "name": clean_name,
        "prefix": raw[:12],
        "sha256": sha256_hex(raw),
        "models": allowed_models,
        "created": now,
        "last_used": None,
    }
    keys = cfg.setdefault("client_keys", [])
    if not isinstance(keys, list):
        keys = []
        cfg["client_keys"] = keys
    keys.append(stored)
    revealed = {
        "id": stored["id"],
        "name": stored["name"],
        "prefix": stored["prefix"],
        "token": raw,
        "models": list(allowed_models),
        "created": now,
    }
    return revealed


def revoke_key(cfg, key_id):
    """Remove a client key by ID. Returns True if removed."""
    kid = str(key_id or "").strip()
    if not kid:
        return False
    keys = cfg.get("client_keys")
    if not isinstance(keys, list):
        return False
    kept = [k for k in keys if not (isinstance(k, dict) and k.get("id") == kid)]
    if len(kept) == len(keys):
        return False
    cfg["client_keys"] = kept
    return True


def verify_key(cfg, raw_key, touch=True):
    """Constant-time verification of a raw `sk-bb-...` key against stored digests."""
    if not raw_key or not isinstance(raw_key, str):
        return None
    digest = sha256_hex(raw_key)
    matched = None
    for rec in (cfg.get("client_keys") or []):
        if not isinstance(rec, dict):
            continue
        expected = str(rec.get("sha256") or "")
        if len(expected) == 64 and hmac.compare_digest(digest, expected):
            matched = rec
    if matched is not None and touch:
        matched["last_used"] = int(time.time())
    if matched is None:
        return None
    return {
        "id": matched.get("id"),
        "name": matched.get("name") or "client",
        "models": list(matched.get("models") or ["*"]),
        "kind": "client_key",
    }


_USE_SAVED = {}      # key id -> when its last_used was last written to config.json


def save_last_used(client, env, now=None):
    """A client key's last use, kept across a restart. config.json is written at most
    once a minute per key, never once a request. True when it was written now."""
    save = getattr(env, "save_config", None)
    if (client or {}).get("kind") != "client_key" or save is None:
        return False
    now = time.time() if now is None else now
    if now - _USE_SAVED.get(client.get("id"), 0) < 60:
        return False
    _USE_SAVED[client.get("id")] = now
    try:
        save()
    except OSError:      # a folder that cannot be written does not fail the request
        return False
    return True


def extract_api_key(headers):
    auth = (headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    xkey = (headers.get("x-api-key") or "").strip()
    if xkey:
        return xkey
    return ""


def authenticate_request(headers, cfg, admin_token=None, cookie_token=""):
    """Authenticate a `/v1/*` request.

    Accepts:
      1. A valid scoped client key (`Authorization: Bearer sk-bb-...` or `x-api-key`)
      2. The server's own local admin token (via Bearer, x-api-key, X-BB-Token, or cookie)
      3. Bare local test mode (`admin_token is None`) ONLY when no explicit key was
         sent and no `client_keys` are configured.
    """
    explicit = extract_api_key(headers)
    if explicit:
        hit = verify_key(cfg, explicit, touch=True)
        if hit is not None:
            return hit
        if admin_token and hmac.compare_digest(explicit.encode("utf-8"), admin_token.encode("utf-8")):
            return {"id": "admin", "name": "local", "models": ["*"], "kind": "admin"}
        return None

    bb_tok = (headers.get("X-BB-Token") or cookie_token or "").strip()
    if admin_token:
        if bb_tok and hmac.compare_digest(bb_tok.encode("utf-8"), admin_token.encode("utf-8")):
            return {"id": "admin", "name": "app", "models": ["*"], "kind": "admin"}
        return None

    # admin_token is None (bare test server or BYTEBUNKER_LOCAL_TOKEN=off)
    if cfg.get("client_keys"):
        return None
    return {"id": "local", "name": "local", "models": ["*"], "kind": "local"}


def key_allows(client, model_name):
    patterns = (client or {}).get("models") or ["*"]
    return any(fnmatch.fnmatchcase(model_name, pat) for pat in patterns)


def error_envelope(code, message, anthropic=False):
    if anthropic:
        return code, {
            "type": "error",
            "error": {
                "type": ANTHROPIC_ERRORS.get(code, "api_error"),
                "message": str(message),
            },
        }
    return code, {
        "error": {
            "message": str(message),
            "type": "invalid_request_error" if code < 500 else "server_error",
            "code": code,
        }
    }


# ----------------------------------------- virtual roles & live failover --

_ROLE_NEEDS = {
    "big": {"tier": "big"},
    "fast": {"speed": "fast"},
    "thinking": {"reasoning": True},
    "vision": {"vision": True},
}


def _pick_via_router(env, role_name=None):
    try:
        cards = env.router_cards()
        live = env.router_live()
        needs = {"master": dict(_ROLE_NEEDS.get(role_name) or {})} if role_name else {}
        plan = routermod.route(("master",), needs, cards, live, shape="chat")
        picked = ((plan.get("roles") or {}).get("master") or {}).get("model")
        if picked:
            return picked
    except Exception:   # noqa: BLE001
        pass
    if role_name == "vision":
        # a model that cannot see never answers for the vision role: one that can, or none
        for m in env.live_models():
            if m.get("served", True) and (env.caps_for(m["id"]) or {}).get("vision"):
                return m["id"]
        return None
    return env.default_model()


def resolve_v1_model(asked, client, env):
    """Resolve `asked` (concrete ID, `id@gw`, `auto`, `role:*`, or `claude-*`)
    to `(public_model, upstream_model, gateway_dict, caps_dict)`.
    Raises `UpstreamError` (404 / 403 / 503) when nothing can serve it."""
    reg = env.registry
    reg.refresh()
    raw = str(asked or "").strip()
    target = raw

    # Map Claude model names when no gateway serves a literal claude-* model
    if raw and raw.lower().startswith("claude-") and not any(m["id"] == raw for m in reg.models):
        low = raw.lower()
        target = "role:fast" if "haiku" in low else "role:big"

    if not target or target in ("auto", "default"):
        chosen = _pick_via_router(env, None)
        if not chosen:
            raise upstreammod.UpstreamError(503, "no live model is currently served by any gateway")
        target = chosen
    elif target.startswith("role:"):
        role = target[5:]
        if role not in ("big", "fast", "thinking", "vision"):
            raise upstreammod.UpstreamError(404, "unknown virtual role %r (use role:big, role:fast, role:thinking, or role:vision)" % target)
        configured = str((env.cfg.get("roles") or {}).get(role) or "").strip()
        live_ids = {m["id"] for m in env.live_models() if m.get("served", True)}
        if configured and (configured in live_ids or any(m["id"] == configured for m in reg.models)):
            target = configured
        else:
            chosen = _pick_via_router(env, role)
            if not chosen and role == "vision":
                raise upstreammod.UpstreamError(404, "no vision model is served here: GET /v1/models lists what is served")
            if not chosen:
                raise upstreammod.UpstreamError(503, "no live model available for %s" % raw)
            target = chosen

    if not (key_allows(client, raw or target) or key_allows(client, target)):
        raise upstreammod.UpstreamError(403, "this client key is not permitted to use model %r" % (raw or target))

    # Resolve gateway, failing over to a live gateway if the primary is down and unpinned
    explicit_pin = "@" in target and reg.gateway(target.rsplit("@", 1)[1]) is not None
    try:
        upstream_id, gw = reg.resolve(target)
    except Exception as e:   # noqa: BLE001
        raise upstreammod.UpstreamError(503, str(e))

    if gw is None:
        raise upstreammod.UpstreamError(503, "no gateway configured")

    if not explicit_pin:
        gw_ok = (reg.status.get(gw["name"]) or {}).get("ok")
        if gw_ok is False:
            # Look for another live gateway serving the same base model
            for lm in env.live_models():
                if not lm.get("served", True):
                    continue
                base = lm["id"].rsplit("@", 1)[0]
                if lm["id"] == target or base == upstream_id:
                    alt_gw = reg.gateway(lm["gateway"])
                    if alt_gw and (reg.status.get(alt_gw["name"]) or {}).get("ok") is not False:
                        gw = alt_gw
                        upstream_id = base
                        break

    # Verify the model exists when the gateway has reported its model list
    if reg.models and not any(m["id"] == target or (m.get("base_id") or m["id"]) == upstream_id for m in reg.models):
        raise upstreammod.UpstreamError(404, "no model %r here: GET /v1/models lists what is served" % (raw or target), gw)

    caps = env.caps_for(target)
    return (raw or target), upstream_id, gw, caps


# --------------------------------------------- Anthropic Messages <-> OpenAI --

def _blocks_of(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in (content or []) if isinstance(b, dict)]


def _text_of(content):
    return "\n\n".join(b.get("text") or "" for b in _blocks_of(content) if b.get("type") == "text")


def _image_part(block):
    src = block.get("source") or {}
    if src.get("type") == "base64":
        url = "data:%s;base64,%s" % (src.get("media_type") or "image/png", src.get("data") or "")
    else:
        url = src.get("url") or ""
    return {"type": "image_url", "image_url": {"url": url}}


def _tool_result_text(block):
    c = block.get("content")
    if isinstance(c, str):
        t = c
    else:
        parts = []
        for x in _blocks_of(c):
            if x.get("type") == "text":
                parts.append(x.get("text") or "")
            elif x.get("type") == "json":
                parts.append(json.dumps(x.get("json")))
        t = "\n".join(parts)
    if not t.strip() and _tool_result_pictures(block):
        t = "(the result is the picture that follows)"     # never an empty tool message
    return ("[error] " + t) if block.get("is_error") else t


def _tool_result_pictures(block):
    """The pictures inside a tool result, as image parts for a user message."""
    c = block.get("content")
    return [] if isinstance(c, str) else [_image_part(x) for x in _blocks_of(c) if x.get("type") == "image"]


def refused_content(req):
    """Why a Messages request cannot go to the engine, or None. A PDF (a document by base64
    or by URL) has no place in a chat completion, and a document by file id is one the engine
    cannot fetch: both are refused, never dropped unsaid."""
    for m in (req.get("messages") or []):
        for b in _blocks_of(m.get("content") if isinstance(m, dict) else None):
            inner = b.get("content") if b.get("type") == "tool_result" else None
            for d in [b] + ([] if isinstance(inner, str) else _blocks_of(inner)):
                src = d.get("source")
                if d.get("type") == "document" and isinstance(src, dict) and src.get("type") in ("base64", "url", "file"):
                    what = "documents by file id" if src.get("type") == "file" else "PDF documents"
                    return "this gateway cannot pass %s to the model: send the document's text instead" % what
    return None


def _set_dotted(body, dotted, value):
    keys = [k for k in str(dotted or "").split(".") if k]
    if not keys:
        return
    node = body
    for k in keys[:-1]:
        if not isinstance(node.get(k), dict):
            node[k] = {}
        node = node[k]
    node[keys[-1]] = value


def to_openai(req, upstream_model, caps=None):
    """Translate an Anthropic `/v1/messages` request dict into an OpenAI
    `/v1/chat/completions` payload for `upstream_model`."""
    caps = caps or {}
    msgs = []
    system = req.get("system")
    if system:
        sys_text = system if isinstance(system, str) else _text_of(system)
        if sys_text:
            msgs.append({"role": "system", "content": sys_text})

    strip_reasoning = caps.get("strip_reasoning", True)
    for m in (req.get("messages") or []):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        blocks = _blocks_of(m.get("content"))
        if role == "assistant":
            text = "".join(b.get("text") or "" for b in blocks if b.get("type") == "text")
            thinking = "".join(b.get("thinking") or "" for b in blocks if b.get("type") == "thinking")
            calls = []
            for b in blocks:
                if b.get("type") == "tool_use":
                    calls.append({
                        "id": b.get("id") or ("toolu_" + uuid.uuid4().hex[:20]),
                        "type": "function",
                        "function": {
                            "name": b.get("name") or "",
                            "arguments": json.dumps(b.get("input") if b.get("input") is not None else {}),
                        },
                    })
            out = {"role": "assistant", "content": text if (text or not calls) else None}
            if calls:
                out["tool_calls"] = calls
            if thinking and not strip_reasoning:
                out["reasoning_content"] = thinking
            msgs.append(out)
            continue

        # user turn: emit tool_result messages first, then user content parts
        parts = []
        for b in blocks:
            if b.get("type") == "tool_result":
                msgs.append({
                    "role": "tool",
                    "tool_call_id": b.get("tool_use_id") or "",
                    "content": _tool_result_text(b),
                })
                # a tool message carries no picture: the turn's pictures go in the user message after them
                parts += _tool_result_pictures(b)
        for b in blocks:
            btype = b.get("type")
            if btype == "text":
                parts.append({"type": "text", "text": b.get("text") or ""})
            elif btype == "image":
                parts.append(_image_part(b))
            elif btype == "document":
                src = b.get("source") or {}
                if src.get("type") == "text":
                    parts.append({"type": "text", "text": src.get("data") or ""})
                # (a document given as content blocks is dropped here; a PDF or a file id was refused before this)
        if parts:
            only_text = all(p["type"] == "text" for p in parts)
            msgs.append({
                "role": "user",
                "content": "\n\n".join(p["text"] for p in parts) if only_text else parts,
            })

    body = {
        "model": upstream_model,
        "messages": msgs,
        "max_tokens": int(req.get("max_tokens") or 4096),
    }
    for anth_k, oai_k in (("temperature", "temperature"), ("top_p", "top_p"), ("top_k", "top_k"), ("stop_sequences", "stop")):
        if req.get(anth_k) is not None:
            body[oai_k] = req[anth_k]

    tools = [
        {
            "type": "function",
            "function": {
                "name": t.get("name") or "",
                "description": t.get("description") or "",
                "parameters": t.get("input_schema") or {"type": "object"},
            },
        }
        for t in (req.get("tools") or [])
        if isinstance(t, dict) and t.get("name") and t.get("input_schema") is not None
    ]
    if tools and caps.get("tools", True):
        body["tools"] = tools
        tc = req.get("tool_choice") or {}
        if isinstance(tc, dict):
            kind = tc.get("type")
            if kind == "any":
                body["tool_choice"] = "required"
            elif kind == "tool" and tc.get("name"):
                body["tool_choice"] = {"type": "function", "function": {"name": tc["name"]}}
            elif kind == "none":
                body["tool_choice"] = "none"
            if tc.get("disable_parallel_tool_use"):
                body["parallel_tool_calls"] = False

    thinking_cfg = req.get("thinking") if isinstance(req.get("thinking"), dict) else {}
    t_type = thinking_cfg.get("type")
    if t_type in ("enabled", "disabled", "adaptive"):
        enabled = t_type != "disabled"
        if caps.get("thinking_switch"):
            _set_dotted(body, caps["thinking_switch"], enabled)
        elif caps.get("ctk"):
            ctk = dict(caps["ctk"])
            ctk["thinking"] = enabled
            body["chat_template_kwargs"] = ctk
        if enabled and caps.get("effort"):
            budget = int(thinking_cfg.get("budget_tokens") or 0)
            want = "max" if budget >= 24000 else "high" if budget >= 10000 else "medium" if budget >= 3000 else "low"
            efforts = caps.get("effort") or []
            if want in efforts:
                body["reasoning_effort"] = want
            elif efforts:
                body["reasoning_effort"] = efforts[-1]
            # OpenAI / vLLM reject temperature != 1 with thinking on some models unless omitted; keep user's if set

    if req.get("stream"):
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    return body


def _stop_reason(finish, matched, stops):
    if finish == "length":
        return "max_tokens", None
    if finish == "tool_calls":
        return "tool_use", None
    if isinstance(matched, str) and matched in (stops or []):
        return "stop_sequence", matched
    return "end_turn", None


def _reasoning_of(obj):
    return obj.get("reasoning_content") or obj.get("reasoning") or ""


def from_openai(resp, asked_model, stops=None):
    """Translate an OpenAI chat completion JSON dict into an Anthropic message."""
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    r_text = _reasoning_of(msg)
    if r_text:
        content.append({"type": "thinking", "thinking": r_text, "signature": ""})
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for c in (msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        raw_args = fn.get("arguments")
        if isinstance(raw_args, dict):
            args = raw_args
        else:
            try:
                args = json.loads(raw_args or "{}")
            except ValueError:
                args = {"_raw": str(raw_args or "")}
        content.append({
            "type": "tool_use",
            "id": c.get("id") or ("toolu_" + uuid.uuid4().hex[:20]),
            "name": fn.get("name") or "",
            "input": args,
        })
    reason, seq = _stop_reason(choice.get("finish_reason"), choice.get("stop_reason"), stops)
    if reason == "end_turn" and any(b["type"] == "tool_use" for b in content):
        reason = "tool_use"
    u = resp.get("usage") or {}
    return {
        "id": "msg_" + uuid.uuid4().hex[:24],
        "type": "message",
        "role": "assistant",
        "model": asked_model,
        "content": content,
        "stop_reason": reason,
        "stop_sequence": seq,
        "usage": {
            "input_tokens": int(u.get("prompt_tokens") or 0),
            "output_tokens": int(u.get("completion_tokens") or 0),
        },
    }


class StreamTranslator:
    """Translate OpenAI chat completion SSE chunks into Anthropic Messages SSE `(event, dict)` pairs."""

    def __init__(self, model, stops=None):
        self.model = model
        self.stops = stops or []
        self.index = -1
        self.kind = None
        self.tools = {}             # an engine's index -> the call open under it
        self.last_tool = None       # the most recent call: where a fragment with no index belongs
        self.finish = None
        self.matched = None
        self.usage = {}
        self.started = False
        self.used_tools = False
        self.text_parts = []
        self.reasoning_parts = []
        self.first_token_at = None

    def _start(self):
        self.started = True
        return [("message_start", {
            "type": "message_start",
            "message": {
                "id": "msg_" + uuid.uuid4().hex[:24],
                "type": "message",
                "role": "assistant",
                "model": self.model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        })]

    def _close(self):
        if self.kind is None:
            return []
        out = []
        if self.kind == "thinking":
            out.append(("content_block_delta", {
                "type": "content_block_delta",
                "index": self.index,
                "delta": {"type": "signature_delta", "signature": ""},
            }))
        out.append(("content_block_stop", {"type": "content_block_stop", "index": self.index}))
        self.kind = None
        return out

    def _open(self, kind, block):
        out = self._close()
        self.index += 1
        self.kind = kind
        out.append(("content_block_start", {
            "type": "content_block_start",
            "index": self.index,
            "content_block": block,
        }))
        return out

    def feed(self, chunk):
        out = [] if self.started else self._start()
        if chunk.get("usage"):
            self.usage = chunk["usage"]
        for ch in (chunk.get("choices") or []):
            d = ch.get("delta") or {}
            r = _reasoning_of(d)
            if r:
                if self.first_token_at is None:
                    self.first_token_at = time.time()
                self.reasoning_parts.append(r)
                if self.kind != "thinking":
                    out += self._open("thinking", {"type": "thinking", "thinking": "", "signature": ""})
                out.append(("content_block_delta", {
                    "type": "content_block_delta",
                    "index": self.index,
                    "delta": {"type": "thinking_delta", "thinking": r},
                }))
            if d.get("content"):
                if self.first_token_at is None:
                    self.first_token_at = time.time()
                self.text_parts.append(d["content"])
                if self.kind != "text":
                    out += self._open("text", {"type": "text", "text": ""})
                out.append(("content_block_delta", {
                    "type": "content_block_delta",
                    "index": self.index,
                    "delta": {"type": "text_delta", "text": d["content"]},
                }))
            for tc in (d.get("tool_calls") or []):
                slot = tc.get("index")
                fn = tc.get("function") or {}
                call = self.tools.get(slot) if slot is not None else self.last_tool
                # a fragment that names a function starts a new call, unless it is the open call
                # said again: the same id, or, when either has no id, the same name before any
                # arguments came. Two different ids are always two calls. Every other fragment
                # belongs to the open call: an engine may send no index at all
                again = call is not None and (
                    (tc.get("id") and tc.get("id") == call["id"])
                    or (not (tc.get("id") and call["id"]) and fn.get("name") == call["name"] and not call["args"]))
                if call is None or (fn.get("name") and not again):
                    if self.first_token_at is None:
                        self.first_token_at = time.time()
                    self.used_tools = True
                    out += self._open("tool_use", {
                        "type": "tool_use",
                        "id": tc.get("id") or ("toolu_" + uuid.uuid4().hex[:20]),
                        "name": fn.get("name") or "",
                        "input": {},
                    })
                    call = {"block": self.index, "id": tc.get("id") or "", "name": fn.get("name") or "", "args": False}
                    self.last_tool = call
                    if slot is not None:
                        self.tools[slot] = call
                if fn.get("arguments"):
                    call["args"] = True
                    out.append(("content_block_delta", {
                        "type": "content_block_delta",
                        "index": call["block"],
                        "delta": {"type": "input_json_delta", "partial_json": fn["arguments"]},
                    }))
            if ch.get("finish_reason"):
                self.finish = ch["finish_reason"]
                self.matched = ch.get("stop_reason")
        return out

    def end(self):
        out = [] if self.started else self._start()
        out += self._close()
        reason, seq = _stop_reason(self.finish, self.matched, self.stops)
        if reason == "end_turn" and self.used_tools:
            reason = "tool_use"
        out.append(("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": reason, "stop_sequence": seq},
            "usage": {
                "input_tokens": int(self.usage.get("prompt_tokens") or 0),
                "output_tokens": int(self.usage.get("completion_tokens") or 0),
            },
        }))
        out.append(("message_stop", {"type": "message_stop"}))
        return out


def fit_max_tokens(body, ctx_len):
    if not ctx_len or int(ctx_len) <= 0:
        return
    msgs = body.get("messages") or []
    if isinstance(msgs, list):
        # a picture counts as a picture (the runner's estimate for one), never as its base64
        msgs = [runnermod._prompt_shape([m])[0] if isinstance(m, dict) else m for m in msgs]
    prompt = len(json.dumps(msgs)) // 3 + len(json.dumps(body.get("tools") or [])) // 3
    room = max(256, int(ctx_len) - prompt - 256)
    if int(body.get("max_tokens") or 0) > room:
        body["max_tokens"] = room


def refit_after(err_text, body):
    # the engine's own words for a prompt that does not fit, in every phrasing the runner knows
    got = runnermod.parse_ctx_error(str(upstreammod.message(err_text or "")))
    if not got:
        return False
    room = got["win"] - got["prompt"] - 16
    if room < 1 or room >= int(body.get("max_tokens") or 0):
        return False
    body["max_tokens"] = room
    return True


def estimate_tokens(req):
    n = len(json.dumps(req.get("system") or "")) + len(json.dumps(req.get("messages") or []))
    if req.get("tools"):
        n += len(json.dumps(req.get("tools")))
    return max(1, n // 4)


def _open_upstream(gw, sub_path, payload, timeout=UPSTREAM_TIMEOUT):
    """Send a POST to `gw` with selective retry on unsupported sampling/stream extras
    and automatic `max_tokens` refit on context-window 400s."""
    headers = {"Content-Type": "application/json"}
    if gw.get("key"):
        headers["Authorization"] = "Bearer " + gw["key"]
    url = gw["url"].rstrip("/") + sub_path

    def call(p):
        req = urllib.request.Request(url, data=json.dumps(p).encode("utf-8"), headers=headers, method="POST")
        return urllib.request.urlopen(req, timeout=timeout)

    try:
        return call(payload)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        e.close()
        if e.code == 400 and refit_after(detail, payload):
            try:
                return call(payload)
            except urllib.error.HTTPError as e_fit:
                detail = e_fit.read().decode("utf-8", "replace")
                e_fit.close()
                e = e_fit
        if e.code in (400, 422) and any(k in detail for k in upstreammod.RETRY_STRIP):
            only_sampling = (
                any(k in detail for k in upstreammod.SAMPLING_EXTRAS)
                and not any(k in detail for k in ("reasoning_effort", "stream_options"))
            )
            for k in (upstreammod.SAMPLING_EXTRAS if only_sampling else upstreammod.RETRY_STRIP):
                payload.pop(k, None)
            try:
                return call(payload)
            except urllib.error.HTTPError as e2:
                detail2 = e2.read().decode("utf-8", "replace")
                e2.close()
                if only_sampling and e2.code in (400, 422) and any(k in detail2 for k in upstreammod.RETRY_STRIP):
                    for k in upstreammod.RETRY_STRIP:
                        payload.pop(k, None)
                    try:
                        return call(payload)
                    except urllib.error.HTTPError as e3:
                        d3 = e3.read().decode("utf-8", "replace")
                        e3.close()
                        raise upstreammod.UpstreamError(e3.code, upstreammod.message(d3)[:1000], gw)
                raise upstreammod.UpstreamError(e2.code, upstreammod.message(detail2)[:1000], gw)
        raise upstreammod.UpstreamError(e.code, upstreammod.message(detail)[:1000], gw)
    except upstreammod.UpstreamError:
        raise
    except Exception as e:   # noqa: BLE001
        raise upstreammod.UpstreamError(502, str(e), gw)


def _sse_json_chunks(resp, seen):
    """The engine's stream, one JSON chunk at a time. seen["done"] is set when the engine
    said [DONE]: a stream that just stops has not finished."""
    while True:
        line = resp.readline()
        if not line:
            return
        s = line.strip()
        if not s.startswith(b"data:"):
            continue
        raw = s[5:].strip()
        if raw == b"[DONE]":
            seen["done"] = True
            return
        try:
            yield json.loads(raw.decode("utf-8"))
        except ValueError:
            continue


def _record_turn(env, started, tid, gw_name, model_id, purpose, payload, response_summary, status=200, error=None):
    ms = int((time.time() - started) * 1000)
    env.trace.log(
        "chat",
        id=tid,
        gateway=gw_name,
        purpose=purpose,
        status=status,
        request=upstreammod.trace_safe(payload),
        response=response_summary,
        error=error[:1000] if error else None,
        ms=ms,
    )
    if response_summary and isinstance(response_summary.get("usage"), dict):
        u = response_summary["usage"]
        in_tok = int(u.get("prompt_tokens") or 0)
        out_tok = int(u.get("completion_tokens") or 0)
        if out_tok > 0:
            evt = {
                "model": model_id,
                "gateway": gw_name,
                "prompt_tokens": in_tok,
                "completion_tokens": out_tok,
                "ttft_s": response_summary.get("ttft_s"),
                "decode_tok_s": response_summary.get("decode_tok_s"),
                "estimated": False,
                "source": purpose,
            }
            env.append_usage(evt)


# --------------------------------------------------------- HTTP entrypoints --

def handle_models(handler, client, env):
    anth = bool(handler.headers.get("anthropic-version") or handler.headers.get("x-api-key"))
    save_last_used(client, env)
    env.registry.refresh()
    ids = []
    seen = set()
    for v in VIRTUAL_MODELS:
        if key_allows(client, v):
            ids.append((v, "bytebunker"))
            seen.add(v)
    for m in env.live_models():
        if not m.get("served", True):
            continue
        mid = m["id"]
        if mid not in seen and key_allows(client, mid):
            ids.append((mid, m.get("gateway") or "bytebunker"))
            seen.add(mid)
    if anth:
        data = [
            {"type": "model", "id": mid, "display_name": mid, "created_at": "1970-01-01T00:00:00Z"}
            for mid, _ in ids
        ]
        handler._json({
            "data": data,
            "has_more": False,
            "first_id": data[0]["id"] if data else None,
            "last_id": data[-1]["id"] if data else None,
        })
    else:
        handler._json({
            "object": "list",
            "data": [{"id": mid, "object": "model", "created": 0, "owned_by": owner} for mid, owner in ids],
        })


def handle_post(handler, path, body, client, env):
    anth = path.startswith("/v1/messages")
    if not isinstance(body, dict):
        code, obj = error_envelope(400, "request body must be a JSON object", anthropic=anth)
        handler._json(obj, code, close=True)
        return
    save_last_used(client, env)

    # what no engine can be sent is the caller's mistake: a 400 in the API's own shape
    why = None
    if body.get("max_tokens") is not None:
        try:
            int(body["max_tokens"])
        except (TypeError, ValueError, OverflowError):
            why = "max_tokens must be a number"
    if why is None and anth:
        why = refused_content(body)
    if why:
        code, obj = error_envelope(400, why, anthropic=anth)
        handler._json(obj, code)
        return

    asked = str(body.get("model") or "").strip()
    try:
        public_model, upstream_model, gw, caps = resolve_v1_model(asked, client, env)
    except upstreammod.UpstreamError as e:
        code, obj = error_envelope(e.status, e.message, anthropic=anth)
        handler._json(obj, code)
        return

    purpose = "v1:" + str(client.get("name") or "client")[:32]
    tid = env.trace.new_id()
    started = time.time()

    if path == "/v1/messages/count_tokens":
        oai = to_openai(dict(body, stream=False), upstream_model, caps)
        root_url = re.sub(r"/v1$", "", gw["url"].rstrip("/"))
        headers = {"Content-Type": "application/json"}
        if gw.get("key"):
            headers["Authorization"] = "Bearer " + gw["key"]
        try:
            req = urllib.request.Request(
                root_url + "/tokenize",
                data=json.dumps({"model": upstream_model, "messages": oai["messages"]}).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                count = json.loads(resp.read().decode("utf-8")).get("count")
            if isinstance(count, int):
                handler._json({"input_tokens": count})
                return
        except Exception:   # noqa: BLE001
            pass
        handler._json({"input_tokens": estimate_tokens(body), "estimated": True})
        return

    if path == "/v1/messages":
        _handle_anthropic_messages(handler, body, public_model, upstream_model, gw, caps, tid, purpose, started, env)
        return

    # OpenAI /v1/chat/completions, /v1/completions, /v1/embeddings
    sub_path = path[3:]  # strip "/v1"
    payload = dict(body, model=upstream_model)
    if path == "/v1/chat/completions":
        fit_max_tokens(payload, caps.get("ctx"))
        if payload.get("stream"):
            payload.setdefault("stream_options", {"include_usage": True})

    try:
        resp = _open_upstream(gw, sub_path, payload)
    except upstreammod.UpstreamError as e:
        if path == "/v1/chat/completions":
            _record_turn(env, started, tid, gw["name"], public_model, purpose, payload, None, status=e.status, error=e.message)
        code, obj = error_envelope(e.status, e.message, anthropic=False)
        handler._json(obj, code)
        return

    with resp:
        if payload.get("stream") and path == "/v1/chat/completions":
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Cache-Control", "no-cache")
            handler.send_header("Connection", "close")
            handler.send_header("X-BB-Trace", tid)
            handler.close_connection = True
            handler.end_headers()
            cap = tracemod.StreamCapture()

            def write(chunk):
                handler.wfile.write(chunk)
                handler.wfile.flush()

            try:
                upstreammod.relay(resp, write, cap)
            finally:
                summary = cap.result(started)
                _record_turn(env, started, tid, gw["name"], public_model, purpose, payload, summary, status=200)
            return

        raw_bytes = resp.read()
        parsed = None
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except ValueError:
            parsed = None
        if path == "/v1/chat/completions" and isinstance(parsed, dict):
            ch = (parsed.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            summary = {
                "model": parsed.get("model") or upstream_model,
                "content": msg.get("content") or "",
                "reasoning": _reasoning_of(msg),
                "tool_calls": msg.get("tool_calls") or [],
                "finish_reason": ch.get("finish_reason"),
                "usage": parsed.get("usage"),
            }
            _record_turn(env, started, tid, gw["name"], public_model, purpose, payload, summary, status=200)
        handler.send_response(200)
        handler.send_header("Content-Type", resp.headers.get("Content-Type") or "application/json")
        handler.send_header("Content-Length", str(len(raw_bytes)))
        handler.send_header("X-BB-Trace", tid)
        handler.end_headers()
        handler.wfile.write(raw_bytes)


def _handle_anthropic_messages(handler, req, public_model, upstream_model, gw, caps, tid, purpose, started, env):
    oai = to_openai(req, upstream_model, caps)
    fit_max_tokens(oai, caps.get("ctx"))
    stops = req.get("stop_sequences") or []
    try:
        resp = _open_upstream(gw, "/chat/completions", oai)
    except upstreammod.UpstreamError as e:
        _record_turn(env, started, tid, gw["name"], public_model, purpose, oai, None, status=e.status, error=e.message)
        code, obj = error_envelope(e.status, e.message, anthropic=True)
        handler._json(obj, code)
        return

    with resp:
        if not req.get("stream"):
            failed, oai_resp = None, None
            try:
                oai_resp = json.loads(resp.read().decode("utf-8", "replace"))
            except ValueError:
                failed = "upstream returned invalid JSON"
            except Exception as e:   # noqa: BLE001 - the engine's reply ended before it was whole
                failed = "upstream reply failed: " + str(e)[:200]
            if failed is None and not isinstance(oai_resp, dict):
                failed = "upstream returned invalid JSON"
            elif failed is None and oai_resp.get("error"):
                failed = str(upstreammod.message(oai_resp))[:1000]      # an error under a 200: the engine's own words
            if failed:
                # a reply that failed is an error status, never an empty message that ended well
                _record_turn(env, started, tid, gw["name"], public_model, purpose, oai, None, status=502, error=failed)
                code, obj = error_envelope(502, failed, anthropic=True)
                handler._json(obj, code)
                return
            anth_msg = from_openai(oai_resp, public_model, stops)
            ch = (oai_resp.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            summary = {
                "model": oai_resp.get("model") or upstream_model,
                "content": msg.get("content") or "",
                "reasoning": _reasoning_of(msg),
                "tool_calls": msg.get("tool_calls") or [],
                "finish_reason": ch.get("finish_reason"),
                "usage": oai_resp.get("usage"),
            }
            _record_turn(env, started, tid, gw["name"], public_model, purpose, oai, summary, status=200)
            handler._json(anth_msg, 200)
            return

        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-BB-Trace", tid)
        handler.close_connection = True
        handler.end_headers()

        translator = StreamTranslator(public_model, stops)
        seen, failed = {}, None

        def write_events(events):
            if not events:
                return
            buf = b"".join(
                b"event: %s\ndata: %s\n\n" % (ev.encode("utf-8"), json.dumps(d).encode("utf-8"))
                for ev, d in events
            )
            handler.wfile.write(buf)
            handler.wfile.flush()

        try:
            chunks = _sse_json_chunks(resp, seen)
            while failed is None:
                try:
                    chunk = next(chunks)
                except StopIteration:
                    break
                except Exception as e:   # noqa: BLE001 - the engine's side of the stream broke
                    failed = "upstream stream failed: " + str(e)[:200]
                    break
                if isinstance(chunk, dict) and chunk.get("error"):
                    failed = str(upstreammod.message(chunk))[:1000]     # the engine's error frame, in its own words
                    break
                write_events(translator.feed(chunk))
            if failed is None and translator.finish is None and not seen.get("done"):
                failed = "the model server closed the stream before the reply finished"
            if failed:
                # an Anthropic client reads this as a failed message: never as a turn that ended well
                write_events([("error", {"type": "error", "error": {"type": "api_error", "message": failed}})])
            else:
                write_events(translator.end())
        finally:
            ended = time.time()
            ttft = round(translator.first_token_at - started, 3) if translator.first_token_at else None
            out_tok = int((translator.usage or {}).get("completion_tokens") or 0)
            dec_dur = (ended - translator.first_token_at) if translator.first_token_at else 0.0
            tps = round(out_tok / dec_dur, 2) if (out_tok > 0 and dec_dur > 0.05) else None
            summary = {
                "model": upstream_model,
                "content": "".join(translator.text_parts),
                "reasoning": "".join(translator.reasoning_parts),
                "finish_reason": translator.finish,
                "usage": translator.usage or None,
                "ttft_s": ttft,
                "decode_tok_s": tps,
            }
            _record_turn(env, started, tid, gw["name"], public_model, purpose, oai, summary, status=200, error=failed)
