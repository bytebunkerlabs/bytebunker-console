"""The chat engine, on the server: one turn of a conversation, from the
user's message to the last token, with tools, for any client (the app, bb,
a job, a workflow), recorded once in the same session file, trace log and
usage ledger whoever started it.

A port of the Playground's loop (console.js send, streamTurn, buildMsgs,
compress), kept in step with it until the Playground moves onto this:
the same context fitting and overflow retries, the same message rebuild,
the same tool hops, the same records. Where the two must differ the
comment says why.

    r = Runner(deps)
    run = runs.start("chat", source, lambda run: r.turn(run, emit, sid, request))

The turn reports what happens through emit(type, data) as it happens:
  status {text, slow}       connecting, prefilling, a quiet wire, a tool call being written
  delta {content|reasoning} tokens as they arrive
  tool_args {name, chars}   a tool call's arguments streaming in
  tool_call {id, name, args}
  tool_result {id, name, content, chars, is_error}
  notice {text}             clamped max tokens, a dropped truncated call, a pause
  done {message, meta}      the finished assistant message, as saved
"""
import base64
import json
import math
import mimetypes
import os
import re
import socket
import threading
import time
import uuid

import approvals
import lab_scope
import rules as rulesmod
import tool_router
import upstream
from traces import StreamCapture

# the browser's effort scale; "high" was its default and was never sent
EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")
ABSTRACT_EFFORT = ("off", "low", "medium", "high", "max")
STALL_PREFILL = 45
STALL_STREAM = 10
KEEP_RECENT = 2              # user turns compression keeps verbatim
SUMMARY_TOKENS = 8192        # output budget for a summary
TOOL_TEXT_TO_MODEL = 20000   # characters of a tool result the model sees
TOOL_TEXT_STORED = 65536     # characters of it the session keeps
CALIB_KEEP = 256             # sessions whose last prompt count is remembered: an agent's wake has a session of its own
LOOP_LOOK = 1500             # characters of new reply between two looks for a reply going round in circles
LOOP_KEEP = 60000            # characters of a reply's end that are looked at: a round of up to 20,000 can be seen
LOOP_SPAN = 1500             # the least stretch of exact repeats that counts, past the block's first writing
CAPS_FALLBACK = {"tools": True, "effort": [], "ctk": {}, "strip_reasoning": True, "ctx": 131072}

COMPRESS_SYS = (
    "You are compressing a conversation so that it can continue in a smaller context window. "
    "Write a dense, factual summary a colleague could continue from without the original. "
    "Keep: the user's goals and constraints; decisions made and why; facts, numbers, file paths, "
    "commands, identifiers, URLs and error messages, quoted exactly when they will be needed again; "
    "results of tool calls that still matter; what was tried and failed; open questions and next "
    "steps; standing instructions about tone or format. Drop pleasantries and superseded drafts. "
    "Plain text with short headed sections. No preamble, no commentary, no offer to help.")
COMPRESS_ASK = ("Compress everything above into that summary now. Detail over brevity — "
                "up to about 3,000 words.")


class Cancelled(Exception):
    """The client stopped the turn (Stop, Ctrl-C): not an error."""


class TurnError(Exception):
    pass


class ApprovalNeeded(Exception):
    """A tool asks before it runs, and this turn's client cannot answer."""


class ClientResults:
    """Tool calls handed to the client that runs them (bb's workspace
    tools), and their results coming back: POST /api/runs/<id>/tool-results."""

    def __init__(self):
        self.slots = {}
        self.lock = threading.Lock()

    def expect(self, run_id, call_id):
        slot = {"event": threading.Event(), "result": None}
        with self.lock:
            self.slots[(run_id, call_id)] = slot
        return slot

    def deliver(self, run_id, call_id, content, is_error):
        with self.lock:
            slot = self.slots.pop((run_id, call_id), None)
        if slot is None:
            return False
        slot["result"] = (str(content), bool(is_error))
        slot["event"].set()
        return True

    def drop(self, run_id, call_id):
        with self.lock:
            self.slots.pop((run_id, call_id), None)


# ------------------------------------------------------------------ helpers --
def _js_len(s):
    """String length as JavaScript counts it (UTF-16 code units)."""
    return len(s.encode("utf-16-le")) // 2


def _js_round(x):
    """Math.round: halves go up (Python's round goes to even)."""
    return int(math.floor(x + 0.5))


def _js_json(obj):
    """JSON.stringify's shape: no spaces, unicode as is."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _parses(s):
    """JSON.parse would accept it (no NaN or Infinity, unlike Python's default)."""
    def refuse(c):
        raise ValueError(c)
    try:
        json.loads(s, parse_constant=refuse)
        return True
    except ValueError:
        return False


def strip_think(s):
    """History resent to the model carries no think blocks."""
    return re.sub(r"<think>[\s\S]*?(</think>|\Z)", "", s or "").strip()


def parse_ctx_error(text):
    """An engine's refusal of a prompt that does not fit its window: {win, prompt, bound}.
    vLLM refuses prompt + max_tokens > window; bound: its newer phrasing's "at least N" is a
    floor, not the prompt. llama.cpp refuses the prompt alone and names both numbers."""
    m = re.match(r"\s*request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)", text or "")
    if m and int(m.group(1)) > int(m.group(2)) >= 1024:      # (not a line some text quoted, and not a window of nine)
        return {"win": int(m.group(2)), "prompt": int(m.group(1)), "bound": False}
    win = re.search(r"maximum context length is (\d+)", text or "")
    if not win:
        return None
    m = re.search(r"prompt contains (at least )?(\d+) input tokens", text)
    if m:
        return {"win": int(win.group(1)), "prompt": int(m.group(2)), "bound": bool(m.group(1))}
    m = re.search(r"\((\d+) in the messages", text)
    return {"win": int(win.group(1)), "prompt": int(m.group(1)), "bound": False} if m else None


def _prompt_shape(msgs):
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, list):
            m = dict(m, content=[{"type": "image", "placeholder": "x" * 4000}
                                 if isinstance(p, dict) and p.get("type") == "image_url" else p for p in c])
        out.append(m)
    return out


def estimate_prompt(msgs, tools, calib, model):
    """Tokens in a prompt: characters / 3.2, or calibrated against the
    engine's own count of the last prompt it saw for this model. margin is
    what to leave unspent."""
    chars = _js_len(_js_json({"m": _prompt_shape(msgs), "t": tools or None}))
    k = calib or {}
    cal = bool(k and k.get("model") == model and k.get("tokens", 0) > 1000 and k.get("chars", 0) > 4000)
    ratio = min(6, max(2, k["chars"] / k["tokens"])) if cal else 3.2
    tokens = math.ceil(chars / ratio)
    fresh = max(0, chars - k["chars"]) if cal else 0
    margin = 256 + math.ceil(tokens * (0.01 if cal else 0.02)) + math.ceil(fresh / ratio * 0.25)
    return {"tokens": tokens, "margin": margin, "calibrated": cal}


def max_tokens_of(v):
    """Max tokens from params: a number, or None for Auto (nothing sent: the engine may use what the
    window has left). Missing, 0 and "auto" are Auto."""
    if v in (None, "", 0) or str(v).strip().lower() == "auto":
        return None
    return max(1, int(v))


def compress_limit(win, max_tokens):
    """Where the prompt has to stay: room for the answer (at most half the window, so a dial bigger
    than the model does not compress every turn; none for Auto), and never past 80%."""
    reserve = 0 if max_tokens is None else min(max_tokens, win // 2)
    return max(math.floor(win * 0.3), min(math.floor(win * 0.8), win - reserve - 4096))


def effort_for(effort, caps):
    """The model's own effort level for an abstract one (off, low, medium,
    high, max), or a level the model names itself; None sends nothing.
    Only levels the model accepts are sent: DeepSeek's encoder asserts on
    the value, so a wrong one is a 500, not a no-op."""
    levels = caps.get("effort") or []
    if not effort or not levels:
        return None
    if effort in levels:
        return effort
    nearest = {"off": ("none", "minimal"), "low": ("minimal",), "medium": ("low", "high"),
               "high": ("xhigh", "medium"), "max": ("xhigh", "max", "high")}.get(effort, ())
    return next((lv for lv in nearest if lv in levels), None)


def circling(text):
    """How many characters at the end of some thinking are one block said again and again; 0
    when it is not going round in circles. It is when some stretch at its END is the same block
    three times or more in a row, to the letter, and LOOP_SPAN characters or more of it are
    repeats: a small model can think like this for an hour and never answer. A line that comes
    back among other text (a verdict per ticket, a function drafted five times) is not that.
    Every block length is seen, a short one inside a long one too: the prefix function of the
    reversed end names, for each stretch that ends the text, the shortest block it is made of.
    The count leaves the block's first writing out."""
    r = text[-LOOP_KEEP:][::-1]
    n = len(r)
    if n < LOOP_SPAN:
        return 0
    fail = [0] * n                    # fail[i]: how much of the start of r[:i + 1] is also its end
    k = best = 0
    for i in range(1, n):
        c = r[i]
        while k and c != r[k]:
            k = fail[k - 1]
        if c == r[k]:
            k += 1
        fail[i] = k
        p = i + 1 - k                 # the shortest block the last i + 1 characters are made of
        if 3 * p <= i + 1 and i + 1 - p >= LOOP_SPAN:
            best = i + 1 - p
    return best


EFFORT_RANK = {"off": 0, "none": 0, "minimal": 1, "low": 2, "medium": 3, "on": 4, "high": 4, "xhigh": 5, "max": 6}


def think_less(body, caps):
    """Change a request so the model thinks less than it was asked to: to its "low" when it has
    one below what was asked, else to the least it has below that; or its thinking switch off.
    False when there is nothing to turn down. A request that names no level leaves it to the
    model: then only a level up to medium is taken, since the model's own may be no higher."""
    now = body.get("reasoning_effort")
    under = EFFORT_RANK[now] if now in EFFORT_RANK else EFFORT_RANK["medium"] + 1
    lower = [lv for lv in (caps.get("effort") or []) if lv in EFFORT_RANK and EFFORT_RANK[lv] < under]
    if lower:
        body["reasoning_effort"] = "low" if "low" in lower else min(lower, key=EFFORT_RANK.get)
        return True
    if caps.get("thinking_switch"):
        before = json.dumps(body, sort_keys=True)
        apply_thinking_switch(body, caps, "off")
        return json.dumps(body, sort_keys=True) != before
    return False


def said(text):
    """What a reply says beyond its thinking: whole <think> blocks go, one that never closes,
    and (when the chat template opened the block itself) what comes before a bare closing tag.
    The tags in any case. A reply that has words in it and says nothing was all thinking."""
    t = re.sub(r"(?i)<think>[\s\S]*?</think>", "", text or "")
    closes = list(re.finditer(r"(?i)</think>", t))
    if closes:
        t = t[closes[-1].end():]
    return re.sub(r"(?i)<think>[\s\S]*\Z", "", t).strip()


def in_think(text):
    """Is this reply still inside the thinking it began with? An engine with no reasoning
    parser sends the model's thinking in the answer: the reply begins with <think>. A reply
    that mentions the tag further on is an answer about it."""
    t = text.lstrip()
    return t[:7].lower() == "<think>" and "</think>" not in t.lower()


def apply_thinking_switch(body, caps, effort):
    """A model with a thinking switch (dgx-serve's DIALECT_THINKING, a
    request path such as chat_template_kwargs.enable_thinking): effort off
    turns it off, any level turns it on, Default leaves it alone."""
    path = caps.get("thinking_switch")
    if not path or not effort:
        return
    keys = [k for k in str(path).split(".") if k]
    if not keys:
        return
    node = body
    for k in keys[:-1]:
        nxt = node.get(k)
        node[k] = dict(nxt) if isinstance(nxt, dict) else {}
        node = node[k]
    node[keys[-1]] = effort != "off"


def _fmt_bytes(n):
    if n >= 1048576:
        return "%.1f MB" % (n / 1048576)
    if n >= 1024:
        return "%d KB" % round(n / 1024)
    return "%d B" % n


def user_content(m):
    """Attachments go to the model three ways: images as image parts, text
    files inline, everything else as the path it was saved under."""
    atts = m.get("attachments") or []
    if not atts:
        return m.get("content")
    parts = []
    text = m.get("content") or ""
    for a in atts:
        if a.get("kind") == "image":
            if a.get("dataURL"):
                parts.append({"type": "image_url", "image_url": {"url": a["dataURL"]}})
            else:
                text += ("\n\n[image attached: %s — not available in this session; re-attach to show it "
                         "to the model]" % a.get("name"))
        elif a.get("kind") == "text" and a.get("text") is not None:
            text += "\n\n--- attached file: %s%s ---\n%s\n--- end of %s ---" % (
                a.get("name"), " (saved at %s)" % a["path"] if a.get("path") else "", a["text"], a.get("name"))
        else:
            text += "\n\n[attached file: %s%s%s]" % (
                a.get("name"), ", " + _fmt_bytes(a["size"]) if a.get("size") else "",
                ", saved at %s — read it with the filesystem or terminal tools" % a["path"] if a.get("path") else "")
    parts.insert(0, {"type": "text", "text": text.strip() or "(see attachments)"})
    return parts


def build_msgs(messages, caps, system):
    """The transcript the way the model wants it: system first, prior
    thinking stripped or carried per the capability table, every tool hop
    replayed (a model shown only its last hop redoes the others), broken
    tool calls scrubbed on every rebuild."""
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    for m in messages:
        if m.get("role") == "bot":
            if m.get("kind") == "compress":
                continue                      # a summary in flight, or one that failed
            hops = m.get("hops") or ([{"content": "", "reasoning": m.get("reasoning") or "",
                                       "tool_calls": m["tool_calls"], "results": m.get("toolResults") or []}]
                                     if m.get("tool_calls") else [])
            for h in hops:
                ok_calls = [tc for tc in (h.get("tool_calls") or [])
                            if _parses((tc.get("function") or {}).get("arguments") or "{}")]
                text = strip_think(h.get("content") or "") if caps.get("strip_reasoning") else (h.get("content") or "")
                if not ok_calls:
                    if text:
                        msgs.append({"role": "assistant", "content": text})
                    continue
                e = {"role": "assistant", "content": text, "tool_calls": ok_calls}
                # DeepSeek 400s when a tool exchange arrives without the
                # thinking that produced it; most models must never see it
                if not caps.get("strip_reasoning") and h.get("reasoning"):
                    e["reasoning_content"] = h["reasoning"]
                msgs.append(e)
                ok_ids = set(tc.get("id") for tc in ok_calls)
                for t in h.get("results") or []:
                    if t.get("id") in ok_ids:
                        msgs.append({"role": "tool", "tool_call_id": t["id"], "content": t.get("content")})
            answer = strip_think(m.get("content")) if caps.get("strip_reasoning") else m.get("content")
            if answer:
                msgs.append({"role": "assistant", "content": answer})
        else:
            content = user_content(m)
            if m.get("stamp"):
                # when it was said rides on the message itself, never in the system prompt: what the
                # engine has read of a conversation stays the same text, so it is not read again
                head = "[%s]\n" % m["stamp"]
                if isinstance(content, list):
                    content = [dict(p, text=head + p["text"]) if i == 0 and p.get("type") == "text" else p
                               for i, p in enumerate(content)]
                else:
                    content = head + (content or "")
            msgs.append({"role": "user", "content": content})
    return msgs


def serialize_msg(m):
    """A message as a session stores it (the Playground's serializeMsg)."""
    o = {"role": m.get("role"), "content": m.get("content"), "reasoning": m.get("reasoning") or "",
         "meta": m.get("meta") or "", "model": m.get("model") or "", "effort": m.get("effort"),
         "error": m.get("error") or "", "toolUse": m.get("toolUse") or [],
         "tool_calls": m.get("tool_calls") or None, "toolResults": m.get("toolResults") or [],
         "hops": m.get("hops") or None}
    if m.get("kind"):
        o.update(kind=m["kind"], archive=m.get("archive") or "", count=m.get("count") or 0)
        if m["kind"] == "compare" and isinstance(m.get("sides"), list):
            # two models' answers to one question, side by side: both are kept when a later turn saves
            # the session again (the Playground's serializeMsg keeps them too)
            o["sides"] = [serialize_msg(s) for s in m["sides"] if isinstance(s, dict)]
    for k in ("turn", "traces", "rating", "notice", "stamp"):
        if m.get(k):
            o[k] = m[k]
    if m.get("skills"):
        o["skills"] = m["skills"]
    if m.get("attachments"):
        o["attachments"] = [{"kind": a.get("kind"), "name": a.get("name"), "size": a.get("size"),
                             "mime": a.get("mime"), "url": a.get("url"), "path": a.get("path"),
                             "text": (a.get("text") or "")[:120000] if a.get("kind") == "text" else None}
                            for a in m["attachments"]]
        for a in o["attachments"]:
            for k in [k for k, v in a.items() if v is None]:
                del a[k]
    return o


def new_turn_id():
    return "t-%s%s" % (format(int(time.time() * 1000), "x"), uuid.uuid4().hex[:4])


# ------------------------------------------------------------------- runner --
class _OnceRouter:
    """A router that answers a question it was already asked from memory. A decision model is a model call
    each time, and one turn asks the same question for its size estimate, its request and any pack loaded later."""

    def __init__(self, inner, memo):
        self.inner, self.memo = inner, memo

    def decide(self, query, packs, **kw):
        key = (query, tuple(sorted(packs or ())))
        if key not in self.memo:
            self.memo[key] = self.inner.decide(query, packs, **kw)
        return self.memo[key]


class Runner:
    """deps: registry (gateways), caps_for, facts (ModelFacts), mcp (a
    function returning the MCP host), trace, record_usage(evt, **extra),
    sessions, on_session(summary), skill_bodies(names) -> {name: body},
    write_archive, uploads_root(), engine_stats(), default_model(),
    approvals (approvals.Approvals), client_results (ClientResults),
    tool_policy() -> {pattern: policy}, always_allow(name, agent=None);
    optional: guard(action) -> (allow | block | flag, why), asked for an
    agent's tool calls (req["agent"])."""

    def __init__(self, deps):
        self.d = deps
        self.calib = {}              # session id -> {model, tokens, chars}: the engine's count of its last prompt
        self._calib_lock = threading.Lock()

    def _calibrate(self, sid, rec):
        """The newest counts stay; the oldest go, so a session that is never seen again is not kept for ever."""
        with self._calib_lock:
            self.calib.pop(sid, None)
            self.calib[sid] = rec
            while len(self.calib) > CALIB_KEEP:
                self.calib.pop(next(iter(self.calib)))

    def _calib_for(self, sid):
        with self._calib_lock:
            c = self.calib.get(sid)
            return dict(c) if isinstance(c, dict) else None

    def _drop_calib(self, sid):
        with self._calib_lock:
            self.calib.pop(sid, None)

    # ------------------------------------------------------------ pieces
    def caps(self, model):
        c = dict(CAPS_FALLBACK)
        c.update(self.d.caps_for(model) or {})
        return self.d.facts.caps(model, c)

    def system_prompt(self, req):
        parts = []
        bodies = self.d.skill_bodies(req.get("skills") or [])
        for name in req.get("skills") or []:
            if bodies.get(name):
                parts.append("# Skill: " + name + "\n\n" + bodies[name])
        if (req.get("system") or "").strip():
            parts.append(req["system"].strip())
        return "\n\n---\n\n".join(parts)

    def _raw_mcp_defs(self):
        try:
            return self.d.mcp().openai_tools()
        except Exception:   # noqa: BLE001 - no tools is better than no chat
            return []

    @staticmethod
    def _prior_used_tools(sess):
        used = set()
        for m in ((sess or {}).get("messages") or []):
            for tu in (m.get("toolUse") or []):
                if isinstance(tu, dict) and tu.get("name"):
                    used.add(str(tu["name"]))
        return used

    def tool_defs(self, caps, req, sess=None, activated_servers=None, memo=None):
        """The tools one request carries. memo: a dict kept for the turn, so the question "which packs does
        this message need" is asked once, not again for the size estimate and for each pack loaded later."""
        if not caps.get("tools") or req.get("tools") is False:
            return None
        defs = self._raw_mcp_defs()
        allow = req.get("tools")
        if isinstance(allow, list):
            defs = [t for t in defs if t["function"]["name"] in allow]
        else:
            mode_fn = getattr(self.d, "tool_routing", None)
            mode = req.get("tool_routing") or (mode_fn() if callable(mode_fn) else "smart")
            term_fn = getattr(self.d, "terminal_tools", None)
            sk_fn = getattr(self.d, "skill_tools", None)
            rtr_fn = getattr(self.d, "decision_router", None)
            core_fn = getattr(self.d, "core_servers", None)
            cat_fn = getattr(self.d, "catalog_lookup", None)
            router = rtr_fn() if callable(rtr_fn) else None
            if router is not None and memo is not None:
                router = _OnceRouter(router, memo)
            specs = getattr(self.d.mcp(), "specs", None) if hasattr(self.d, "mcp") else None
            pinned = set(req.get("mcp_servers") or ())
            defs, _ = tool_router.select_turn_tools(
                defs,
                mode=mode,
                query=str(req.get("text") or ""),
                terminal_names=(term_fn() if callable(term_fn) else set()),
                core_servers=(core_fn() if callable(core_fn) else set()),
                pinned_servers=pinned,
                activated_servers=set(activated_servers or ()),
                skill_tool_patterns=(sk_fn(req.get("skills") or []) if callable(sk_fn) else []),
                prior_used_tools=self._prior_used_tools(sess),
                specs=specs,
                catalog_lookup=cat_fn,
                router=router,
            )
        defs = defs + list(req.get("client_tools") or [])
        return defs or None

    def hydrate_images(self, messages):
        """Saved images are files; a request carries them as data URLs."""
        root = os.path.realpath(self.d.uploads_root())
        for m in messages:
            for a in m.get("attachments") or []:
                if a.get("kind") != "image" or a.get("dataURL") or not a.get("path"):
                    continue
                p = os.path.realpath(os.path.expanduser(a["path"]))
                if os.path.commonpath([p, root]) != root or not os.path.isfile(p):
                    continue
                mime = mimetypes.guess_type(p)[0] or a.get("mime") or "application/octet-stream"
                with open(p, "rb") as f:
                    a["dataURL"] = "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode("ascii"))

    # ------------------------------------------------------------ one request
    def stream_turn(self, run, emit, sid, msgs, bot, body0, purpose="chat", reply_cap=None, watch=False):
        """One model request, streamed into bot. Returns what the hop needs:
        calls, broken_calls, usage, finish_reason, chunks, ttft, span; and
        circled when the reply was stopped here because its thinking was
        going round in circles, with cut_chars (what it had written) and
        est_prompt (the prompt's tokens as the app counts them: the engine
        gives no count for a reply that was cut). watch: look at the reply's
        thinking for circles as it comes (its reasoning, or a reply that
        began with <think> and is still in it). An answer is never looked
        at: it may be a thousand equal lines that were asked for.
        reply_cap is the caller's own bound on the reply's tokens, not the
        person's Max tokens: it is fitted to the room without a word, and
        left out for an engine that refuses the request."""
        t0 = time.time()
        st = {"phase": "connect", "first": None, "last": None, "kind": "text", "tool_chars": 0,
              "tool_name": "", "shown": ""}
        calls = {}
        where = {}                   # StreamCapture.fold's own, between fragments
        usage, finish, chunks = None, None, 0
        done = threading.Event()

        def heartbeat():
            # which phase the turn is in and for how long: "the model is
            # thinking" and "the connection died" must not look the same
            eng, tick = None, 0
            while not done.wait(0.5):
                el = time.time() - t0
                slow = False
                if st["phase"] == "connect":
                    text = "connecting to %s…" % (bot.get("model") or "model")
                    slow = el > 15
                elif st["first"] is None:
                    text = "prefilling · %.1fs" % el
                    if el > 20 and tick % 4 == 0:
                        eng = self._engine()
                    tick += 1
                    if eng and (eng.get("prompt_rate") or 0) > 50:
                        text += " · engine chewing %s tok/s of prompt" % format(round(eng["prompt_rate"]), ",")
                    elif el > STALL_PREFILL:
                        slow = True
                        text += " — no first token yet; Stop to cancel"
                else:
                    gap = time.time() - st["last"]
                    if gap >= STALL_STREAM:
                        if tick % 4 == 0:
                            eng = self._engine()
                        tick += 1
                        if eng and (eng.get("rate") or 0) > 0.5:
                            text = ("wire quiet %ds · engine generating %d tok/s — output is buffered "
                                    "upstream (usually a tool call being assembled)" % (gap, eng["rate"]))
                            slow = gap > 180
                        elif eng and (eng.get("rate") or 0) <= 0.5 and eng.get("running") == 0:
                            slow = True
                            text = "no tokens for %ds — nothing running on the engine. Stop and retry." % gap
                        else:
                            slow = True
                            text = "no tokens for %ds — stream may have stalled" % gap
                    else:
                        eng, tick = None, 0
                        text = ("writing a tool call%s · %s chars of arguments" % (
                            " · " + st["tool_name"] if st["tool_name"] else "", format(st["tool_chars"], ","))
                                if st["kind"] == "tool" else "")
                if text != st["shown"]:
                    st["shown"] = text
                    emit("status", {"text": text, "slow": slow} if text else None)

        threading.Thread(target=heartbeat, name="hb-" + run.id, daemon=True).start()
        resp = None
        try:
            mid = bot.get("model")
            caps = self.caps(mid)
            ctx_win = caps.get("ctx") or 131072
            est = estimate_prompt(msgs, body0.get("tools"), self._calib_for(sid), mid)
            room = ctx_win - est["tokens"] - est["margin"]
            if room < 256:
                raise TurnError("context is full: the prompt is ~%s tokens of a %s-token window. Type /compress "
                                "to fold older turns into a summary, or start a New chat." % (
                                    format(est["tokens"], ","), format(ctx_win, ",")))
            body1 = dict(body0, messages=msgs)
            if body1.get("max_tokens") and body1["max_tokens"] > room:
                body1["max_tokens"] = room
                self._notice(emit, bot, "Max tokens clamped to %s for this hop — the prompt already uses ~%s "
                             "of %s context tokens." % (format(room, ","), format(est["tokens"], ","),
                                                        format(ctx_win, ",")))
            capped = False
            if reply_cap:
                bound = max(int(reply_cap), int(caps.get("min_max_tokens") or 0))    # a model that thinks first keeps its room
                if not body1.get("max_tokens") or body1["max_tokens"] > bound:
                    body1["max_tokens"], capped = min(bound, room), True
            trace_id = self.d.trace.new_id()
            who = {"id": trace_id, "session": sid, "turn": bot.get("turn"), "purpose": purpose}
            attempt = 0
            while True:
                if run.cancelled:
                    raise Cancelled()
                started = time.time()            # each request's own start: a refused one is not part of the next one's time
                try:
                    payload = json.loads(json.dumps(body1))      # the proxy's view: its own copy, changed in place
                    resp, gw = self._open(run, payload)
                    who["gateway"] = gw["name"] if gw else None
                    break
                except Cancelled:
                    # stopped while the engine was still silent (reading a long prompt, or busy): the wait is
                    # worth a line, since it is the call someone gave up on
                    self.d.trace.log("chat", status=None, request=upstream.trace_safe(payload), response=None,
                                     error="client disconnected", ms=int((time.time() - started) * 1000), **who)
                    raise
                except upstream.UpstreamError as e:
                    who["gateway"] = e.gateway["name"] if e.gateway else None
                    self.d.trace.log("chat", status=e.status, request=upstream.trace_safe(payload), response=None,
                                     error=e.message[:1000], ms=int((time.time() - started) * 1000), **who)
                    err, refused = e.message[:800], e.status in (400, 422)
                over = parse_ctx_error(err)
                if over:
                    # the engine names the window it really serves: believe it
                    if over["win"] != ctx_win:
                        served_map = getattr(self.d.registry, "served", None) or {}
                        base_mid = (mid or "").rsplit("@", 1)[0]
                        served_now = served_map.get(mid) or served_map.get(base_mid)
                        self.d.facts.learn_ctx(mid, over["win"], served_ctx=served_now)
                        ctx_win = over["win"]
                    if attempt >= 4:
                        raise TurnError("still over the context window after 4 retries — type /compress to "
                                        "fold older turns into a summary. Engine said: " + err[:300])
                    # "at least N" is a floor: back off below it geometrically
                    left = over["win"] - over["prompt"]
                    margin = (min(math.ceil(over["win"] * 0.005 * (4 ** attempt)), left // 2)
                              if over["bound"] else 64)
                    fit = left - margin
                    if fit < 128:
                        raise TurnError("context is full: the prompt is %s%s tokens of a %s-token window. Type "
                                        "/compress, or start a New chat." % (
                                            "over " if over["bound"] else "", format(over["prompt"], ","),
                                            format(over["win"], ",")))
                    body1["max_tokens"] = min(body1.get("max_tokens") or fit, fit)
                    if not capped:
                        self._notice(emit, bot, "Max tokens clamped to %s — the prompt is %s%s of %s context "
                                     "tokens." % (format(fit, ","), "over " if over["bound"] else "",
                                                  format(over["prompt"], ","), format(over["win"], ",")))
                    attempt += 1
                    who["id"] = trace_id = self.d.trace.new_id()
                    continue
                # served without --enable-auto-tool-choice: answer without tools, and say why
                if body1.get("tools") and re.search(r"enable-auto-tool-choice|tool-call-parser|tool choice", err, re.I):
                    body1.pop("tools", None)
                    body1.pop("tool_choice", None)
                    self._notice(emit, bot, "This model is not served with tool support (needs "
                                 "--enable-auto-tool-choice and --tool-call-parser). Answered without tools.")
                    attempt += 1               # every retry counts, as the Playground's loop counts them
                    who["id"] = trace_id = self.d.trace.new_id()
                    continue
                # an engine that refuses a request carrying the caller's bound (its models write less, it calls
                # the field something else, it adds it to the prompt and finds the sum too large) is asked once
                # more without it: the bound is the app's own caution, and an answer matters more
                if capped and refused and "max_tokens" in body1:
                    body1.pop("max_tokens", None)
                    capped = False
                    attempt += 1
                    who["id"] = trace_id = self.d.trace.new_id()
                    continue
                raise TurnError(err[:400])
            st["phase"] = "stream"
            bot["traces"] = (bot.get("traces") or []) + [trace_id]
            cap = StreamCapture()
            buf = b""
            # the end of this reply's own words, looked at as they come: a reply that goes round in circles is
            # stopped here instead of running to the end of the window (an hour of the engine, and no answer)
            tail, wrote, looked, circled = {"thinking": "", "answer": ""}, {"thinking": 0, "answer": 0}, {}, False
            cancel_watch = threading.Thread(target=self._close_on_cancel, args=(run, resp, done), daemon=True)
            cancel_watch.start()
            try:
                while not circled:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    cap.feed(chunk)
                    buf += chunk
                    lines = buf.split(b"\n")
                    buf = lines.pop()
                    for raw in lines:
                        line = raw.decode("utf-8", "replace")
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            continue
                        try:
                            obj = json.loads(data)
                        except ValueError:
                            continue
                        if obj.get("error"):
                            raise TurnError(obj["error"] if isinstance(obj["error"], str) else json.dumps(obj["error"]))
                        if obj.get("usage"):
                            usage = obj["usage"]
                        c0 = (obj.get("choices") or [None])[0]
                        if c0 and c0.get("finish_reason"):
                            finish = c0["finish_reason"]
                        delta = (c0 or {}).get("delta")
                        if not delta:
                            continue
                        # One rule, the trace's too (StreamCapture.fold): a fragment that carries a function name starts
                        # a new call, unless it says the open call again (its id, or, where one of the two has no id, its
                        # name before any arguments came). Two different ids are always two calls. Every other fragment
                        # appends to the open call of its index, or to the newest call when it has no index.
                        for tc in delta.get("tool_calls") or []:
                            StreamCapture.fold(calls, where, tc, "args")
                        if delta.get("tool_calls"):
                            # argument fragments ARE tokens: a model writing a
                            # file into a call streams for minutes with no text
                            now = time.time()
                            if st["first"] is None:
                                st["first"] = now
                            st["last"] = now
                            st["kind"] = "tool"
                            st["tool_chars"] = sum(len(c["args"]) for c in calls.values())
                            last = calls[max(calls)] if calls else {}
                            st["tool_name"] = last.get("name") or st["tool_name"]
                            emit("tool_args", {"name": st["tool_name"], "chars": st["tool_chars"]})
                        got = (delta.get("content") or "") + (delta.get("reasoning_content") or "") + (delta.get("reasoning") or "")
                        if got:
                            now = time.time()
                            if st["first"] is None:
                                st["first"] = now
                            st["last"] = now
                            chunks += 1
                            st["kind"] = "text"
                            out = {}
                            r = (delta.get("reasoning_content") or "") + (delta.get("reasoning") or "")
                            if r:
                                bot["reasoning"] = (bot.get("reasoning") or "") + r
                                out["reasoning"] = r
                            if delta.get("content"):
                                bot["content"] = (bot.get("content") or "") + delta["content"]
                                out["content"] = delta["content"]
                            emit("delta", out)
                            for part, new, key in (("thinking", r, "reasoning"), ("answer", delta.get("content") or "", "content")):
                                if not new:
                                    continue
                                wrote[part] += len(new)
                                if not watch:
                                    continue
                                tail[part] = (tail[part] + new)[-LOOP_KEEP:]
                                if wrote[part] - looked.get(part, 0) >= LOOP_LOOK:
                                    looked[part] = wrote[part]
                                    if (part == "thinking" or in_think(bot[key])) and circling(tail[part]):
                                        circled = True
                                        break
                        if circled:
                            break
                if run.cancelled:
                    raise Cancelled()
                if circled:                     # (the turn puts this reply aside whole and asks again: nothing of it is used)
                    cap.error = "stopped by the app: the reply's thinking was going round in circles"
                elif not cap.error and cap.finish is None and not cap.done:
                    cap.error = ("the model server closed the stream before the reply finished (%d chunks "
                                 "received)" % cap.chunks)
                    raise TurnError(cap.error)
            except (TurnError, Cancelled):
                raise
            except Exception as e:   # noqa: BLE001 - the wire failed, or Stop shut it
                if run.cancelled:
                    raise Cancelled()
                cap.error = cap.error or "upstream stream failed: " + str(e)[:200]
                raise TurnError(cap.error)
            finally:
                if run.cancelled:
                    cap.error = cap.error or "client disconnected"
                self.d.trace.log("chat", status=200, request=upstream.trace_safe(payload),
                                 response=cap.result(started), ms=int((time.time() - started) * 1000), **who)
            ok_calls, broken = [], []
            for i in sorted(calls):
                c = calls[i]
                if not c["id"]:
                    c["id"] = "call_%s_%d" % (uuid.uuid4().hex[:8], i)
                (ok_calls if _parses(c["args"] or "{}") else broken).append(c)
            # the engine counted this prompt: that count calibrates the next estimate
            if usage and (usage.get("prompt_tokens") or 0) > 0:
                self._calibrate(sid, {"model": mid, "tokens": usage["prompt_tokens"],
                                      "chars": _js_len(_js_json({"m": _prompt_shape(msgs), "t": body0.get("tools") or None}))})
            return {"calls": ok_calls, "broken_calls": broken, "usage": usage, "finish_reason": finish,
                    "circled": circled, "cut_chars": wrote["thinking"] + wrote["answer"], "est_prompt": est["tokens"],
                    "chunks": chunks, "ttft": (st["first"] - t0) if st["first"] else None,
                    "span": (st["last"] - st["first"]) if st["first"] and st["last"] and st["last"] > st["first"] else None}
        finally:
            done.set()
            emit("status", None)
            if resp is not None:
                try:
                    resp.close()
                except Exception:   # noqa: BLE001
                    pass

    def _open(self, run, payload):
        """upstream.open_chat, but Stop does not wait for the engine's first
        byte: a model reading a long prompt can sit on the request for a
        minute before it answers at all. The request is made on a helper
        thread; a cancelled turn leaves it there (it closes what comes back)."""
        box, done, left = {}, threading.Event(), threading.Event()

        def work():
            try:
                box["ok"] = upstream.open_chat(self.d.registry, payload)
            except BaseException as e:   # noqa: BLE001 - handed to the turn's own thread
                box["err"] = e
            done.set()
            if left.is_set() and box.get("ok"):
                try:
                    box["ok"][0].close()
                except Exception:   # noqa: BLE001
                    pass
        threading.Thread(target=work, name="open-" + run.id, daemon=True).start()
        while not done.wait(0.2):
            if run.cancelled:
                left.set()
                raise Cancelled()
        if "err" in box:
            raise box["err"]
        return box["ok"]

    @staticmethod
    def _close_on_cancel(run, resp, done):
        """Stop means stop now. Closing a response from another thread does
        not wake a read blocked on its socket (Linux); shutting the socket
        down does."""
        while not done.is_set():
            if run.cancel_event.wait(0.2):
                try:
                    sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
                    if sock is not None:
                        sock.shutdown(socket.SHUT_RDWR)
                except Exception:   # noqa: BLE001
                    pass
                try:
                    resp.close()
                except Exception:   # noqa: BLE001
                    pass
                return

    def _engine(self):
        try:
            return self.d.engine_stats() or {}
        except Exception:   # noqa: BLE001
            return {}

    @staticmethod
    def _notice(emit, bot, text):
        bot["notice"] = text
        emit("notice", {"text": text})

    # ------------------------------------------------------------ a turn
    def turn(self, run, emit, sid, req, out=None):
        """One user turn on session sid. req: text, attachments, model,
        params {temperature, top_p, top_k, repetition_penalty, max_tokens,
        seed, json, stop}, effort, system, skills, tools, client_tools,
        tool_policy, yes, interactive, max_hops, auto_compress, source;
        unattended (a job: a tool that would ask is refused, with the
        reason); ephemeral (not saved as a session; with history, the
        turns that came before it). Returns the run's
        result; out["message"] gets the finished message."""
        sess = self.d.sessions.get(sid)
        if sess is None:
            sess = {"id": sid, "messages": [], "created": int(time.time() * 1000)}
            if req.get("ephemeral") and req.get("history"):
                # a turn that is not saved may bring the turns before it (an eval's test made from a chat)
                sess["messages"] = [{"role": "user" if m.get("role") == "user" else "bot", "content": str(m.get("content") or "")}
                                    for m in req["history"] if isinstance(m, dict)]
        messages = sess.setdefault("messages", [])
        text = (req.get("text") or "").strip()
        atts = list(req.get("attachments") or [])
        model = req.get("model") or sess.get("model") or self.d.default_model()
        if not model:
            raise TurnError("no model: no gateway lists one. Add a model server on the Gateways screen")
        if not text and not atts:
            raise TurnError("nothing to send")
        params = dict(req.get("params") or {})
        max_tok = max_tokens_of(params.get("max_tokens"))
        self.hydrate_images(messages + [{"attachments": atts}])
        if re.match(r"^/compress\b", text, re.I):
            return self.compress(run, emit, sid, sess, req, "manual")
        activated_servers = set()
        route_memo = {}                 # which tool packs this message needs: decided once for the turn
        if req.get("auto_compress", True):
            # fold older turns away BEFORE this one joins, so it fits with room to answer
            for _ in range(3):
                c0 = self.caps(model)
                probe = build_msgs(messages + [{"role": "user", "content": text, "attachments": atts}], c0,
                                   self.system_prompt(req))
                est = estimate_prompt(probe, self.tool_defs(c0, req, sess=sess, activated_servers=activated_servers, memo=route_memo),
                                      self._calib_for(sid), model)
                if est["tokens"] <= compress_limit(c0.get("ctx") or 131072, max_tok):
                    break
                did = self.compress(run, emit, sid, sess, req, "auto", est["tokens"])
                if did.get("aborted"):
                    raise Cancelled()
                if not did.get("ok"):
                    break
                messages = sess["messages"]
        user = {"role": "user", "content": text, "attachments": atts}
        if req.get("stamp"):
            user["stamp"] = str(req["stamp"])[:120]
        bot = {"role": "bot", "content": "", "reasoning": "", "meta": "", "model": model,
               "effort": req.get("effort"), "turn": new_turn_id(), "skills": list(req.get("skills") or [])}
        messages.extend([user, bot])
        emit("turn", {"turn": bot["turn"], "model": model, "user": serialize_msg(user)})

        caps = self.caps(model)
        msgs = build_msgs(messages[:-1], caps, self.system_prompt(req))
        _, gw0 = self.d.registry.resolve(model)
        pure_openai = bool(gw0 and (gw0.get("kind") == "openai" or "api.openai.com" in (gw0.get("url") or "")))
        body = {"model": model, "temperature": params.get("temperature", 0.7), "top_p": params.get("top_p", 0.95)}
        if not pure_openai or "top_k" in params:
            body["top_k"] = params.get("top_k", 40)
        if not pure_openai or "repetition_penalty" in params:
            body["repetition_penalty"] = params.get("repetition_penalty", 1.05)
        if max_tok is not None:
            body["max_tokens"] = max_tok
        if params.get("seed"):
            body["seed"] = params["seed"]
        if params.get("json"):
            body["response_format"] = {"type": "json_object"}
        if params.get("stop"):
            body["stop"] = [s for s in params["stop"] if s]
        eff = effort_for(req.get("effort"), caps)
        if eff:
            body["reasoning_effort"] = eff
        if caps.get("ctk"):
            body["chat_template_kwargs"] = caps["ctk"]
        apply_thinking_switch(body, caps, req.get("effort"))
        if caps.get("min_max_tokens") and body.get("max_tokens") and body["max_tokens"] < caps["min_max_tokens"]:
            body["max_tokens"] = caps["min_max_tokens"]     # it thinks first: less room cuts the answer off
        tools = self.tool_defs(caps, req, sess=sess, activated_servers=activated_servers, memo=route_memo)
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        usage, finish, ttft, span, chunks = None, None, None, None, 0
        tot_toks = tot_rtoks = tot_prompt = 0
        cut_toks = 0                     # what replies stopped here had written: the engine gives no count for those
        approval_needed = False
        max_hops = max(1, int(req.get("max_hops") or 40))
        reply_cap = max_tokens_of(req.get("reply_cap"))     # the caller's bound on one reply, for a turn nobody watches
        last_sig, repeats = "", 0
        rethought = False                # a second ask was made in this turn (one a turn)
        asked_twice = False              # and the turn ended in that reply: nothing came after it

        alone = bool(req.get("agent") or req.get("unattended"))      # nobody is watching this turn
        bound = bool(reply_cap) and max_tok is None                  # the limit on a reply is the caller's, not a person's

        def count(r):
            nonlocal usage, finish, ttft, span, chunks, tot_toks, tot_rtoks, tot_prompt, cut_toks
            if r["circled"]:                                     # stopped here: the engine gives no count for it
                cut_toks += r["cut_chars"] // 4 + 1              # about four characters a token
                tot_prompt += r["est_prompt"]
            else:
                usage = r["usage"] or usage
                if r["usage"]:
                    tot_prompt += r["usage"].get("prompt_tokens") or 0     # every hop reads the prompt again
                    tot_toks += r["usage"].get("completion_tokens") or 0
                    tot_rtoks += (r["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
                chunks += r["chunks"]
                finish = r["finish_reason"]
            ttft = r["ttft"] if ttft is None else ttft
            if r["span"]:
                span = (span or 0) + r["span"]

        try:
            for hop in range(max_hops):
                r_len = len(bot["reasoning"])
                # Nobody is watching: a reply that is all thinking can be asked for once more with less of it,
                # the one thing that can be changed, here and now (it is no tool hop). Its thinking is watched
                # for circles only then: a stop always leads to that second ask, never to a failure of its own.
                # (A person in the Playground sees what happens and decides.)
                less = dict(body)                # the same request, thinking turned down, if that can be done
                again = alone and not rethought and think_less(less, self.caps(model))
                twice = False
                r = self.stream_turn(run, emit, sid, msgs, bot, body, reply_cap=reply_cap, watch=again)
                count(r)
                # All thinking: it was stopped for going round in circles (such a reply is put aside whole), or
                # it ran to its limit and left no answer and no whole tool call.
                thought = len(bot["reasoning"]) > r_len or bool(bot["content"].strip())
                if again and (r["circled"] or (r["finish_reason"] == "length" and thought and not r["calls"]
                                               and not said(bot["content"]))):
                    rethought = twice = True
                    body = less                  # and it stays turned down for the rest of the turn
                    bot["reasoning"], bot["content"] = bot["reasoning"][:r_len], ""    # what led nowhere is not kept
                    self._notice(emit, bot, ("The model was going round in circles while thinking and was stopped. "
                                             if r["circled"] else "The model used the whole of one reply thinking. ")
                                 + "Asked again with less thinking.")
                    finish = None                # the turn ends as the second reply ends, also when that is cut short
                    r = self.stream_turn(run, emit, sid, msgs, bot, body, reply_cap=reply_cap)
                    count(r)
                asked_twice = twice and not r["calls"]       # (a tool it then called is work done, whatever follows)
                if r["broken_calls"]:
                    b = r["broken_calls"][0]
                    self._notice(emit, bot, "Dropped a truncated tool call — %s arrived with %s chars of "
                                 "arguments and no closing brace. %s" % (
                                     b["name"] or "unnamed", format(len(b["args"] or ""), ","),
                                     ("It reached the limit of one reply." if bound else
                                      "It hit the Max tokens ceiling: raise Max tokens and ask again.")
                                     if r["finish_reason"] == "length" else "The stream was cut mid-call: just ask again."))
                if not r["calls"]:
                    break
                sig = "\n".join(c["name"] + ":" + (c["args"] or "") for c in r["calls"])
                repeats = repeats + 1 if sig == last_sig else 0
                last_sig = sig
                hop_rec = {"content": bot["content"] or "",
                           "tool_calls": [{"id": c["id"], "type": "function",
                                           "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                                          for c in r["calls"]],
                           "results": []}
                if not self.caps(model).get("strip_reasoning") and len(bot["reasoning"]) > r_len:
                    hop_rec["reasoning"] = bot["reasoning"][r_len:]
                bot["hops"] = (bot.get("hops") or []) + [hop_rec]
                hop_msg = {"role": "assistant", "content": hop_rec["content"], "tool_calls": hop_rec["tool_calls"]}
                if hop_rec.get("reasoning"):
                    hop_msg["reasoning_content"] = hop_rec["reasoning"]
                msgs.append(hop_msg)
                for c in r["calls"]:
                    if run.cancelled:
                        raise Cancelled()
                    try:
                        args = json.loads(c["args"] or "{}")
                    except ValueError:
                        args = {}
                    bot["toolUse"] = (bot.get("toolUse") or []) + [
                        {"name": c["name"], "args": c["args"] or "{}", "result": "running…", "error": False}]
                    emit("tool_call", {"id": c["id"], "name": c["name"], "args": c["args"] or "{}"})
                    if c["name"] == tool_router.META_TOOL_NAME:
                        t_meta = time.time()
                        specs = getattr(self.d.mcp(), "specs", None) if hasattr(self.d, "mcp") else None
                        packs = tool_router.summarize_packs(
                            self._raw_mcp_defs(), specs=specs,
                            catalog_lookup=getattr(self.d, "catalog_lookup", None))
                        cur_tool_names = {t["function"]["name"] for t in (body.get("tools") or [])}
                        unloaded = {s: p for s, p in packs.items()
                                    if not any((s + "__" + sn) in cur_tool_names for sn in p["short_names"])}
                        added, content = tool_router.resolve_meta_call(args, unloaded or packs)
                        is_err = not bool(added)
                        if added:
                            activated_servers.update(added)
                            refreshed = self.tool_defs(caps, req, sess=sess, activated_servers=activated_servers, memo=route_memo)
                            if refreshed:
                                body["tools"] = refreshed
                                body["tool_choice"] = "auto"
                        self.d.trace.log("tool", session=sid, turn=bot.get("turn"), name=c["name"], arguments=args,
                                         where="server", result=content, is_error=is_err,
                                         ms=int((time.time() - t_meta) * 1000))
                    else:
                        content, is_err = self.call_tool(run, emit, sid, bot, c, args, req)
                    full = str(content)
                    bot["toolUse"][-1]["result"] = (full[:TOOL_TEXT_STORED] + "\n…[stored copy truncated: %d "
                                                    "characters in total]" % len(full)
                                                    if len(full) > TOOL_TEXT_STORED else full)
                    bot["toolUse"][-1]["error"] = bool(is_err)
                    shown = full[:TOOL_TEXT_TO_MODEL]
                    hop_rec["results"].append({"id": c["id"], "content": shown})
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": shown})
                    emit("tool_result", {"id": c["id"], "name": c["name"], "content": full[:2000],
                                         "chars": len(full), "is_error": bool(is_err)})
                bot["content"] = ""          # the next hop writes the real answer
                emit("hop", {"n": hop + 1})
                if repeats >= 2:
                    self._notice(emit, bot, "Stopped: the model made the identical tool call three times in a row "
                                 "(%s). Tell it what to do differently, or send \"continue\"." % r["calls"][0]["name"])
                    break
                if hop == max_hops - 1:
                    self._notice(emit, bot, "Paused after %d tool hops. Send \"continue\" to keep going, or raise "
                                 "Tool hops." % max_hops)
        except Cancelled:
            pass
        except ApprovalNeeded as e:
            bot["error"] = ("approval needed: %s asks before it runs, and this client cannot answer. Allow it "
                            "for this turn (bb --yes), allow it in the profile's tool_policy, or run where you "
                            "can answer" % e)
            approval_needed = True
        except TurnError as e:
            bot["error"] = "upstream error: " + str(e)
        except Exception as e:   # noqa: BLE001 - a turn's failure is part of its record
            bot["error"] = "upstream error: " + str(e)[:400]

        exact = tot_toks > 0 and not cut_toks
        toks = (tot_toks if tot_toks > 0 else chunks) + cut_toks
        approx = "" if exact else "~"
        decode = (toks - 1) / span if span and toks > 1 else None
        rtok = tot_rtoks or ((usage or {}).get("completion_tokens_details") or {}).get("reasoning_tokens")
        bits = [model, "%s%d tok%s" % (approx, toks, " (%d thinking)" % rtok if rtok else ""),
                "%s%.1f tok/s" % (approx, decode) if decode else None,
                "ttft %d ms" % _js_round(ttft * 1000) if ttft is not None else None]
        n_tools = len(bot.get("toolUse") or [])
        if n_tools:
            bits.append("%d tool call%s" % (n_tools, "s" if n_tools > 1 else ""))
        if bot.get("skills"):
            bits.append("%d skill%s: %s" % (len(bot["skills"]), "s" if len(bot["skills"]) > 1 else "",
                                             ", ".join(bot["skills"])))
        if finish == "length":
            bits.append("⚠ stopped at the limit of one reply" if bound else
                        "⚠ stopped at Max tokens — thinking shares the budget; raise it in the panel")
        bot["meta"] = "  ·  ".join(b for b in bits if b)
        if out is not None:
            out["message"] = bot
        if not req.get("ephemeral"):
            self.save(sid, sess, model, req)
        self.d.record_usage({"model": model, "prompt_tokens": tot_prompt if tot_prompt > 0 else (usage or {}).get("prompt_tokens"),
                             "completion_tokens": toks, "ttft_s": ttft, "decode_tok_s": decode,
                             "estimated": not exact}, source=req.get("source") or "app", session=sid,
                            job=req.get("job"), workflow=req.get("workflow"), agent=req.get("agent"))
        learn = getattr(self.d, "learn_outcome", None)
        if learn and not run.cancelled:
            # the router ranks a model by how often its requests fail: a gateway or engine error counts, a
            # refused approval or a stopped turn does not
            learn(model, not str(bot.get("error") or "").startswith("upstream error"))
        stored = serialize_msg(bot)
        emit("done", {"message": stored, "meta": bot["meta"], "usage": usage})
        return {"ok": not bot.get("error"), "error": bot.get("error") or None, "session": sid,
                "turn": bot["turn"], "cancelled": run.cancelled, "tokens": toks, "prompt_tokens": tot_prompt,
                "decode_tok_s": decode if exact else None, "model": model,
                "approval_needed": approval_needed, "finish": finish, "asked_twice": asked_twice}

    def call_tool(self, run, emit, sid, bot, call, args, req):
        """Run one tool call where it lives: the client's own tools (bb's
        workspace) on the client, the rest here after its policy says so.
        Returns (content, is_error); raises ApprovalNeeded."""
        t0 = time.time()
        name = call["name"]
        client = set(t["function"]["name"] for t in req.get("client_tools") or [])
        where = "client" if name in client else "server"
        offered = req.get("tools")
        if where == "server" and (offered is False or isinstance(offered, list) and name not in offered):
            # a model can name a tool it was never shown (text it read can supply the name): a turn that
            # was given a list of tools runs those and no other, whatever the app's own policy for it is
            text = "there is no tool named %s in this turn" % name
            self.d.trace.log("tool", session=sid, turn=bot.get("turn"), name=name, arguments=args, where=where,
                             result=text, is_error=True, ms=0)
            return text, True
        ok_scope, blocked_targets = True, []
        if req.get("allowed_targets"):
            try:        # a wrapped CLI tool: its plain arguments may be hosts
                wrapped = bool(((getattr(self.d.mcp(), "specs", None) or {}).get(name.split("__", 1)[0]) or {}).get("cli_wrap"))
            except Exception:   # noqa: BLE001
                wrapped = False
            ok_scope, blocked_targets = lab_scope.check_call_scope(req.get("allowed_targets"), args, cli=wrapped)
        if not ok_scope:
            on_blk = getattr(self.d, "on_scope_blocked", None)
            if callable(on_blk):
                on_blk(sid, req.get("project"), name, blocked_targets)
            text = lab_scope.blocked_text(blocked_targets, req.get("allowed_targets"))
            self.d.trace.log("tool", session=sid, turn=bot.get("turn"), name=name, arguments=args, where=where,
                             result=text, is_error=True, ms=int((time.time() - t0) * 1000))
            return text, True
        if where == "client":
            text, is_err = self.client_call(run, emit, call, args)
        else:
            terminal = getattr(self.d, "terminal_tools", None)
            is_term = bool(terminal and name in terminal())
            # (an agent's turn hands these over as functions: its rules as they are at this call)
            own = req.get("tool_policy")
            pol = approvals.policy_for(name, self._annotations(name),
                                       [self.d.tool_policy(), (own() if callable(own) else own) or {}])
            reach = req.get("reach") if req.get("agent") else None
            reach, off = (reach() if callable(reach) else reach), []
            if reach is not None and (self._annotations(name) or {}).get("openWorldHint") is not False and not is_term:
                # an agent's call to a tool that may reach outside this computer (one that does not say is
                # taken to, as MCP reads a missing hint): an address that is not on its egress list makes
                # the call an outward action, whatever the tool says of itself. (The built-in terminal is
                # not read this way: a command line is no list of addresses, and its sandbox has no network.)
                pol, off = rulesmod.reach_policy(pol, args, reach.get("egress"), reach.get("outward") or "ask")
            why = None
            guard = getattr(self.d, "guard", None)
            if guard and req.get("agent"):
                # an agent's tool call passes the guard before anything else, judged on the call itself
                verdict, why = guard({"kind": "tool", "agent": req["agent"], "name": name, "args": args, "run": run.id})
                if verdict == "block":
                    pol = "guard"
            if is_term and pol not in ("deny", "guard"):
                # the chat's sandbox mode; running outside it asks (a script or a job cannot be asked)
                def ask(shown, kind):
                    if req.get("unattended"):
                        return "deny"
                    if not req.get("interactive", True):
                        raise ApprovalNeeded(name)
                    tmeta = dict(req.get("approval_meta") or {})
                    if tmeta:
                        tmeta.setdefault("title", "%s wants to run %s outside the sandbox" % (
                            tmeta.get("agent") or "an agent", name))
                        return self.d.approvals.ask(run, name, shown, session=sid, kind=kind, meta=tmeta)
                    return self.d.approvals.ask(run, name, shown, session=sid, kind=kind)
                denied, args = self.d.terminal_call(args, sid, req.get("access"), ask)
                if denied:
                    self.d.trace.log("tool", session=sid, turn=bot.get("turn"), name=name, arguments=args,
                                     where=where, result=denied[0], is_error=True, ms=int((time.time() - t0) * 1000))
                    return denied
            if pol == "ask" and req.get("yes"):
                pol = "allow"
            if pol == "ask" and req.get("unattended"):
                pol = "unattended"
            if pol == "ask":
                if not req.get("interactive", True):
                    raise ApprovalNeeded(name)
                meta = dict(req.get("approval_meta") or {})
                if meta:
                    # an agent asks: the request names it and shows in the channel the ask came from
                    meta.setdefault("title", ("%s wants to reach %s%s with %s (%s)" % (
                        meta.get("agent") or "an agent", ", ".join(off[:3]),
                        " and %d more" % (len(off) - 3) if len(off) > 3 else "", name,
                        "not on its egress list" if any(rulesmod.listable(h) for h in off) else
                        "an address its egress list cannot hold: it asks each time")) if off else
                        "%s wants to use %s" % (meta.get("agent") or "an agent", name))
                    decision = self.d.approvals.ask(run, name, args, session=sid, meta=meta)
                else:
                    decision = self.d.approvals.ask(run, name, args, session=sid)
                if decision == "always":
                    if req.get("agent"):
                        # for this agent only; the addresses the request named (the first three, as its
                        # title showed them) go on its egress list
                        lists = bool(off) and (reach or {}).get("always_lists", True)
                        self.d.always_allow(name, agent=req["agent"], hosts=off[:3] if lists else ())
                    else:
                        self.d.always_allow(name)
                pol = "allow" if decision in ("allow", "always") else "denied"
            if pol == "guard":
                text, is_err = "blocked by the guard: %s" % (why or "not allowed"), True
            elif pol == "allow":
                try:
                    text, is_err = self.d.mcp().call(name, args)
                except Exception as e:   # noqa: BLE001
                    text, is_err = "console could not reach the tool: %s" % e, True
            elif pol == "deny" and off:
                text, is_err = ("not allowed: %s is not on this agent's egress list, and its rules deny outward "
                                "actions. Say so; do not try another way around." % ", ".join(off[:3])), True
            elif pol == "deny":
                text, is_err = "this tool is turned off here (its policy is deny)", True
            elif pol == "unattended":
                text, is_err = ("not allowed: %s asks before it runs, and a scheduled job never asks. Allow it in "
                                "the job's profile (tool_policy) to use it here" % name), True
            else:
                text, is_err = "the user did not allow this call", True
        self.d.trace.log("tool", session=sid, turn=bot.get("turn"), name=name, arguments=args, where=where,
                         result=str(text)[:200000], is_error=bool(is_err), ms=int((time.time() - t0) * 1000))
        return text, is_err

    def _annotations(self, name):
        try:
            return self.d.mcp().tool_annotations(name)
        except Exception:   # noqa: BLE001
            return {}

    def client_call(self, run, emit, call, args):
        """Hand a call to the client and wait for its answer, as long as a
        person may take to approve it plus the tool's own time."""
        cid = call.get("id") or "call_" + uuid.uuid4().hex[:12]
        slot = self.d.client_results.expect(run.id, cid)
        emit("client_call", {"call_id": cid, "name": call["name"], "args": args})
        try:
            limit = approvals.WAIT_S + min(600, int(args.get("timeout_s") or 60) if isinstance(args, dict) else 60) + 30
        except (TypeError, ValueError):
            limit = approvals.WAIT_S + 90
        deadline = time.time() + limit
        while not slot["event"].wait(0.25):
            if run.cancelled:
                self.d.client_results.drop(run.id, cid)
                raise Cancelled()
            if time.time() >= deadline:
                self.d.client_results.drop(run.id, cid)
                return "the client did not answer (it may have gone away)", True
        return slot["result"]

    def save(self, sid, sess, model, req):
        msgs = sess["messages"]
        first = next((m for m in msgs if m.get("role") == "user" and ((m.get("content") or "").strip()
                                                                       or m.get("attachments"))), None)
        if first:
            title = ((first.get("content") or "").strip()
                     or "\U0001f4c4 " + ", ".join(a.get("name") or "" for a in first.get("attachments") or []))[:80]
        else:
            title = "untitled"
        rec = {"id": sid, "title": title, "model": model, "turns": len(msgs),
               "chars": sum(_js_len(m.get("content") or "") if isinstance(m.get("content"), str) else 0 for m in msgs),
               "activeSkills": list(req.get("skills") or []), "updated": int(time.time() * 1000),
               "source": req.get("source") or sess.get("source") or "app",
               "messages": [serialize_msg(m) for m in msgs]}
        if sess.get("cwd") or req.get("cwd"):
            rec["cwd"] = req.get("cwd") or sess.get("cwd")
        if sess.get("project") or req.get("project"):
            rec["project"] = req.get("project") or sess.get("project")
        summary = self.d.sessions.put(rec)
        self.d.on_session(summary)

    # ------------------------------------------------------------ compression
    def compress(self, run, emit, sid, sess, req, why, est_tokens=None):
        """The model writes a dense summary of the older part of the
        conversation; the originals go to the archive; the summary takes
        their place. The newest KEEP_RECENT user turns stay verbatim."""
        model = req.get("model") or sess.get("model") or self.d.default_model()
        caps = self.caps(model)
        win = caps.get("ctx") or 131072
        lst = [m for m in sess["messages"] if m.get("kind") != "compress"]
        cut, seen = len(lst), 0
        for i in range(len(lst) - 1, -1, -1):
            if lst[i].get("role") == "user":
                seen += 1
                if seen == KEEP_RECENT:
                    cut = i
                    break
        old = lst[:cut]
        if not old:
            emit("notice", {"text": "Nothing older than the last %d turns to compress." % KEEP_RECENT})
            return {"ok": False}
        while True:
            convo = build_msgs(old, caps, COMPRESS_SYS)
            e = estimate_prompt(convo, None, self._calib_for(sid), model)
            if e["tokens"] + e["margin"] + SUMMARY_TOKENS <= win:
                break
            if len(old) <= 1:
                emit("notice", {"text": "cannot compress: even one message is too big for the summarizer's window"})
                return {"ok": False}
            old = lst[:self._cut_at_user(lst, math.ceil(len(old) / 2))]
        last = convo[-1] if convo else None
        if last and last.get("role") == "user":
            last_c = last.get("content")
            if isinstance(last_c, list):
                convo[-1] = {"role": "user", "content": list(last_c) + [{"type": "text", "text": "\n\n" + COMPRESS_ASK}]}
            else:
                convo[-1] = {"role": "user", "content": str(last_c or "") + "\n\n" + COMPRESS_ASK}
        else:
            convo.append({"role": "user", "content": COMPRESS_ASK})
        note = ("Context is at ~%s of %s tokens: " % (format(est_tokens, ","), format(win, ","))
                if why == "auto" and est_tokens else "") + "compressing %d older messages into a summary…" % len(old)
        tmp = {"role": "bot", "kind": "compress", "content": "", "reasoning": "", "meta": "", "model": model,
               "effort": req.get("effort"), "turn": new_turn_id()}
        emit("compress", {"text": note, "count": len(old)})
        body = {"model": model, "temperature": 0.2, "top_p": 0.9, "max_tokens": SUMMARY_TOKENS}
        if caps.get("ctk"):
            body["chat_template_kwargs"] = caps["ctk"]
        for lv in ("low", "minimal", "none"):       # transcription, not reasoning
            if lv in (caps.get("effort") or []):
                body["reasoning_effort"] = lv
                break
        try:
            self.stream_turn(run, emit, sid, convo, tmp, body, purpose="compress")
            summary = strip_think(tmp["content"]).strip()
            if not summary:
                raise TurnError("the model returned an empty summary")
            filed = ""
            if not req.get("ephemeral"):
                try:
                    filed = self.d.write_archive({"session": sid, "model": model, "summary": summary,
                                                  "messages": [serialize_msg(m) for m in old]})
                except OSError:
                    filed = ""
            marker = {"role": "user", "kind": "summary", "count": len(old), "archive": filed or "",
                      "content": "[Earlier conversation compressed. What follows is a summary of %d messages%s.]"
                                 "\n\n%s" % (len(old), ", archived as " + filed if filed else "", summary)}
            ack = {"role": "bot", "kind": "summary-ack", "model": model,
                   "content": "Understood. I have the summary of the earlier conversation and will continue from it."}
            sess["messages"] = [marker, ack] + lst[len(old):]
            self._drop_calib(sid)
            if not req.get("ephemeral"):
                self.save(sid, sess, model, req)
            emit("compressed", {"count": len(old), "archive": filed or ""})
            return {"ok": True, "count": len(old), "archive": filed or ""}
        except Cancelled:
            return {"ok": False, "aborted": True}
        except Exception as e:   # noqa: BLE001
            # a failed compression stays in the transcript, as the Playground keeps it
            tmp["error"] = "compression failed: " + str(e)[:300]
            sess["messages"].append(tmp)
            if not req.get("ephemeral"):
                self.save(sid, sess, model, req)
            emit("notice", {"text": tmp["error"]})
            return {"ok": False, "error": tmp["error"]}

    def compress_session(self, run, emit, sid, req):
        """POST /api/sessions/<id>/compress."""
        sess = self.d.sessions.get(sid)
        if sess is None:
            raise TurnError("no such session")
        res = self.compress(run, emit, sid, sess, req, "manual")
        return dict(res, ok=bool(res.get("ok")) or not res.get("error"))

    @staticmethod
    def _cut_at_user(lst, j):
        for i in range(min(j, len(lst) - 1), 0, -1):
            if lst[i].get("role") == "user":
                return i
        return j
