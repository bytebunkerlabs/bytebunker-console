#!/usr/bin/env python3
"""bb: ByteBunker in a terminal.

bb is a client of the same local server the app uses. It never calls a
model or writes a log itself: every chat, tool call, agent goal and job it
starts runs on the server, lands in the same sessions, trace log and usage
ledger, and shows up in the app as it happens.

    bb                          chat here (slash commands: /help)
    bb ask "question"           one answer; piped input is attached
    bb ask -p Fast -e off "…"   with a profile, or an effort level
    bb sessions ls              recent sessions, the app's and bb's
    bb agents "goal"            give the agents a goal and follow it
    bb doctor                   what is reachable, and what to do if not
    bb help                     every command

Exit codes: 0 ok, 1 the model or a run failed, 2 usage, 3 cancelled,
4 approval needed but nobody to ask, 5 no server.
"""
import argparse
import base64
import http.client
import json
import mimetypes
import os
import signal
import stat
import subprocess
import sys
import time
import urllib.parse
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))     # the code, from a checkout or inside the app
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import approvals as approvalsmod  # noqa: E402
import commands as cmdtable  # noqa: E402
import instance as instancemod  # noqa: E402
import paths  # noqa: E402
from version import VERSION  # noqa: E402

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_CANCELLED, EXIT_APPROVAL, EXIT_NO_SERVER = 0, 1, 2, 3, 4, 5
EFFORTS = ("off", "low", "medium", "high", "max")


class BBError(Exception):
    def __init__(self, message, code=EXIT_FAILED):
        super().__init__(message)
        self.code = code


def max_tokens_arg(v):
    """--max-tokens: a positive number, or auto."""
    if v.strip().lower() == "auto":
        return "auto"
    try:
        n = int(v)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError("a number of tokens, or auto")
    return str(n)


def temp_arg(v):
    """--temp: a number. nan is not one: the server would take it for the hottest setting it allows."""
    try:
        t = float(v)
    except ValueError:
        t = float("nan")
    if t != t:
        raise argparse.ArgumentTypeError("a number, such as 0 or 0.7")
    return t


# ------------------------------------------------------------------ terminal --
def _enable_windows_vt():
    if os.name != "nt":
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        ok = True
        for handle in (-11, -12):            # stdout, stderr
            h = k.GetStdHandle(handle)
            mode = ctypes.c_uint32()
            if not k.GetConsoleMode(h, ctypes.byref(mode)):
                ok = False
                continue
            k.SetConsoleMode(h, mode.value | 0x0004)    # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return ok
    except Exception:   # noqa: BLE001
        return False


class Out:
    """Answers on stdout; everything about the answer (thinking, tools,
    notes, the meta line) on stderr, so a pipe gets only the answer."""

    def __init__(self, color=None):
        tty = sys.stderr.isatty()
        self.color = (tty and not os.environ.get("NO_COLOR") and _enable_windows_vt()) if color is None else color
        self.tty = tty
        self.status_on = False

    def _c(self, code, text):
        return "\033[%sm%s\033[0m" % (code, text) if self.color else text

    def dim(self, t):
        return self._c("2", t)

    def warn(self, t):
        return self._c("33", t)

    def bad(self, t):
        return self._c("31", t)

    def good(self, t):
        return self._c("32", t)

    def bold(self, t):
        return self._c("1", t)

    def status(self, text):
        if not self.tty:
            return
        sys.stderr.write("\r\033[2K" + (self.dim(text[:max(10, _cols() - 1)]) if text else ""))
        sys.stderr.flush()
        self.status_on = bool(text)

    def clear_status(self):
        if self.status_on:
            self.status(None)

    def err(self, text=""):
        self.clear_status()
        sys.stderr.write(text + "\n")
        sys.stderr.flush()

    def say(self, text=""):
        self.clear_status()
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def _cols():
    try:
        return os.get_terminal_size(sys.stderr.fileno()).columns
    except OSError:
        return 100


def can_prompt():
    """Is there a person to ask? A terminal on stdin, or a controlling
    terminal behind a pipe. BB_INTERACTIVE=0 says no (scripts, CI)."""
    if os.environ.get("BB_INTERACTIVE") == "0":
        return False
    if sys.stdin.isatty():
        return True
    if os.name != "nt":
        try:
            with open("/dev/tty"):
                return True
        except OSError:
            return False
    return False


def ask_user(out, question):
    """A line from the person at the terminal, or None. Prompts go to stderr or
    /dev/tty so redirecting stdout to a file never captures prompt text."""
    out.clear_status()
    try:
        if sys.stdin.isatty():
            if sys.stderr.isatty():
                sys.stderr.write(question)
                sys.stderr.flush()
                line = sys.stdin.readline()
                return None if line == "" else line.rstrip("\r\n")
            if os.name == "nt":
                return input(question)
        if os.name != "nt":
            # opened twice, once to write and once to read: a terminal cannot be sought in, so "r+" is refused
            with open("/dev/tty", "w") as tty_out, open("/dev/tty") as tty_in:
                tty_out.write(question)
                tty_out.flush()
                line = tty_in.readline()
                return None if line == "" else line.strip()
    except (OSError, EOFError):
        return None
    return None


def table(rows, headers):
    """Plain columns; the last one takes what is left."""
    rows = [[("" if v is None else " ".join(str(v).split())) for v in r] for r in rows]   # one line per cell
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip()]
    for r in rows:
        lines.append("  ".join(v.ljust(widths[i]) for i, v in enumerate(r)).rstrip())
    return "\n".join(lines)


def ago(ts_ms):
    if not ts_ms:
        return ""
    d = time.time() - (ts_ms / 1000.0 if ts_ms > 1e11 else ts_ms)
    if d < 60:
        return "just now"
    if d < 3600:
        return "%d min ago" % (d // 60)
    if d < 86400:
        return "%d h ago" % (d // 3600)
    return "%d d ago" % (d // 86400)


# ------------------------------------------------------------------- server --
class Server:
    def __init__(self, info):
        self.info = info
        self.port = int(info["port"])
        self.headers = {"Host": "127.0.0.1:%d" % self.port, "X-BB-Client": "cli"}
        if info.get("token"):
            self.headers["X-BB-Token"] = info["token"]

    def _conn(self, timeout=60):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)

    def request(self, method, path, body=None, timeout=60):
        c = self._conn(timeout)
        h = dict(self.headers)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        try:
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            raw = r.read()
        except OSError as e:
            raise BBError("the server stopped answering: %s" % e, EXIT_NO_SERVER)
        finally:
            c.close()
        try:
            out = json.loads(raw or b"null")
        except ValueError:
            out = {"error": raw.decode("utf-8", "replace")[:300]}
        if r.status >= 400:
            msg = out.get("error") if isinstance(out, dict) else None
            e = BBError(msg or "HTTP %d" % r.status, EXIT_USAGE if r.status in (400, 404, 409) else EXIT_FAILED)
            e.status, e.body = r.status, out
            raise e
        return out

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None):
        return self.request("POST", path, body if body is not None else {})

    def stream(self, method, path, body=None):
        """Yield SSE frames ({"id", "event", "data"}) as they come."""
        c = self._conn(timeout=None)
        h = dict(self.headers)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        if r.status >= 400:
            raw = r.read()
            c.close()
            try:
                out = json.loads(raw)
            except ValueError:
                out = {"error": raw.decode("utf-8", "replace")[:300]}
            e = BBError(out.get("error") or "HTTP %d" % r.status, EXIT_USAGE if r.status in (400, 404) else EXIT_FAILED)
            e.status, e.body = r.status, out
            raise e
        try:
            cur = {}
            while True:
                line = r.fp.readline()
                if not line:
                    return
                line = line.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    if "data" in cur:
                        yield cur
                    cur = {}
                    continue
                if line.startswith(":"):
                    continue
                k, _, v = line.partition(":")
                cur[k] = v[1:] if v.startswith(" ") else v
        finally:
            c.close()


def server_command():
    """How to start a headless server, from wherever bb runs."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--headless"]          # the app's own binary (bb runs as it, --cli)
    return [sys.executable, os.path.join(ROOT, "desktop", "app.py"), "--headless"]


IDLE_EXIT = "1800"      # a server bb starts leaves after 30 idle minutes (Settings can keep it)


def connect(start=True, out=None):
    """The running server for this user's data folder, started if needed."""
    data = paths.data_dir()
    info = instancemod.find(data)
    if info:
        return Server(info)
    if not start:
        raise BBError("no ByteBunker server is running for %s. Start the app, or run: bb serve" % data, EXIT_NO_SERVER)
    if not getattr(sys, "frozen", False) and os.environ.get("BYTEBUNKER_DATA") and not os.environ.get("BYTEBUNKER_HOME"):
        cmd = [sys.executable, os.path.join(ROOT, "server.py"), "--port", "0", "--idle-exit", IDLE_EXIT]
    else:
        cmd = server_command() + ["--idle-exit", IDLE_EXIT]
    os.makedirs(data, exist_ok=True)
    log = open(os.path.join(data, "server.log"), "ab")
    kw = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": subprocess.STDOUT}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000   # detached, own group, no window
    else:
        kw["start_new_session"] = True
    if out:
        out.status("starting the ByteBunker server…")
    try:
        subprocess.Popen(cmd, **kw)
    finally:
        log.close()
    began = time.time()
    deadline = began + 30
    while time.time() < deadline:
        # whichever server answers for this folder: the one started here, or another's. A second bb, or the
        # app, started at the same moment starts one too, and the one started here then leaves at once (the
        # other has the folder, or is about to). So a server that has left is no reason to stop waiting.
        info = instancemod.find(data)
        if info:
            if out:
                out.clear_status()
            return Server(info)
        time.sleep(0.2)
    raise BBError("started a server but none answered in %d s; see %s"
                  % (round(time.time() - began), os.path.join(data, "server.log")), EXIT_NO_SERVER)


# -------------------------------------------------------------------- turns --
def new_session_id():
    n, digits, s = int(time.time() * 1000), "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while n:
        n, r = divmod(n, 36)
        s = digits[r] + s
    return "s-" + s + uuid.uuid4().hex[:2]


def attachment_for(srv, sid, path, name=None, data=None):
    """Upload a file to the server's uploads and describe it the way the app does."""
    if data is None:
        with open(path, "rb") as f:
            data = f.read()
    name = name or os.path.basename(path)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    info = srv.post("/api/upload", {"session": sid, "name": name, "data": base64.b64encode(data).decode("ascii")})
    att = {"name": name, "size": len(data), "mime": mime, "url": info.get("url"), "path": info.get("path")}
    if mime.startswith("image/"):
        att["kind"] = "image"
    else:
        try:
            text = data.decode("utf-8")
            if len(text) <= 200000 and "\x00" not in text:
                att.update(kind="text", text=text)
            else:
                att["kind"] = "file"
        except UnicodeDecodeError:
            att["kind"] = "file"
    return att


class TurnView:
    """Draws one run's events: the answer to stdout, the rest to stderr.
    With a workspace it also runs the calls the model makes to bb's own
    tools, and answers approvals at the terminal."""

    def __init__(self, out, show_thinking=True, quiet=False, srv=None, rid=None, ws=None, yes=False):
        self.out, self.show_thinking, self.quiet = out, show_thinking, quiet
        self.srv, self.rid, self.ws, self.yes = srv, rid, ws, yes
        self.allowed = set()          # "always" for bb's own tools, for this bb
        self.approval_needed = False
        self.wrote = ""
        self.thinking = False
        self.message = None
        self.final = None
        self.run = None
        self.seq = 0             # the last event drawn: a re-attach resumes after it

    def _end_thinking(self):
        if self.thinking:
            sys.stderr.write("\n")
            self.thinking = False

    def event(self, e):
        t, d = e.get("type"), e.get("data") or {}
        o = self.out
        if t == "status":
            if not self.quiet and not self.thinking:
                o.status(d.get("text") if d else None)
        elif t == "delta":
            o.clear_status()
            if d.get("reasoning") and self.show_thinking and not self.quiet and o.tty:
                if not self.thinking:
                    sys.stderr.write(o.dim("thinking: "))
                    self.thinking = True
                sys.stderr.write(o.dim(d["reasoning"]))
                sys.stderr.flush()
            if d.get("content"):
                self._end_thinking()
                sys.stdout.write(d["content"])
                sys.stdout.flush()
                self.wrote += d["content"]
        elif t == "tool_args":
            if not self.quiet:
                o.status("writing a tool call · %s · %s chars" % (d.get("name") or "", format(d.get("chars") or 0, ",")))
        elif t == "tool_call":
            self._end_thinking()
            self._newline()
            if not self.quiet:
                args = (d.get("args") or "")
                o.err(o.dim("⚙ %s %s" % (d.get("name"), args if len(args) < 120 else args[:117] + "…")))
        elif t == "tool_result":
            if not self.quiet:
                o.err(o.bad("  ↳ error: %s" % (d.get("content") or "")[:200]) if d.get("is_error")
                      else o.dim("  ↳ %s chars" % format(d.get("chars") or 0, ",")))
        elif t == "notice":
            self._end_thinking()
            self._newline()
            o.err(o.warn("note: " + (d.get("text") or "")))
        elif t in ("compress", "compressed"):
            if not self.quiet:
                o.err(o.dim(d.get("text") or "compressed %d messages%s" % (
                    d.get("count") or 0, " into " + d["archive"] if d.get("archive") else "")))
        elif t == "done":
            self._end_thinking()
            self.message = d.get("message") or {}
            self._newline()
            if self.message.get("error"):
                o.err(o.bad(self.message["error"]))
            if not self.quiet and d.get("meta"):
                o.err(o.dim(d["meta"]))
        elif t == "client_call":
            self._client_call(d)
        elif t == "approval":
            self._approval(d)
        elif t in ("approved", "denied"):
            if not self.quiet and d.get("by") not in ("cli",):
                o.err(o.dim("  %s %s (%s)" % (d.get("tool"), "allowed" if t == "approved" else "not allowed",
                                              d.get("by") or "")))
        elif t == "finished":
            self.final = d
            if (d.get("result") or {}).get("approval_needed"):
                self.approval_needed = True
        elif t == "started":
            self.run = d.get("id")

    def _client_call(self, d):
        """The model called one of bb's tools: run it here, send the result back."""
        name, args, cid = d.get("name"), d.get("args") or {}, d.get("call_id")
        o = self.out
        if self.ws is None or self.srv is None:
            return                     # another client's call: not ours to run
        pol = approvalsmod.policy_for(name, self.ws.annotations(name))
        if pol == "ask" and (self.yes or name in self.allowed):
            pol = "allow"
        if pol == "ask":
            if not can_prompt():
                self.approval_needed = True
                o.err(o.bad("%s asks before it runs, and there is nobody to ask: rerun with --yes to allow it" % name))
                self.srv.post("/api/runs/%s/tool-results" % self.rid,
                              {"call_id": cid, "content": "not allowed: nobody could approve it", "is_error": True})
                try:
                    self.srv.post("/api/runs/%s/cancel" % self.rid)
                except BBError:
                    pass                              # the run ended by itself before the cancel arrived
                return
            ans = (ask_user(o, o.warn("allow %s %s? [y]es, [n]o, [a]lways: " % (name, _brief(args)))) or "").lower()
            if ans.startswith("a"):
                self.allowed.add(name)
            pol = "allow" if ans[:1] in ("y", "a") else "deny"
        if pol == "allow" and name.endswith("__run"):
            pol = self._outside(name, args)
        if pol == "allow":
            text, is_err = self.ws.call(name, args)
        else:
            text, is_err = "the user did not allow this call", True
        self.srv.post("/api/runs/%s/tool-results" % self.rid, {"call_id": cid, "content": text, "is_error": is_err})

    def _outside(self, name, args):
        """A command that asks to run outside the sandbox (or there is none here): you decide, here."""
        import cmdbox
        import mcp_terminal
        for k in [k for k in args if str(k).startswith("__bb_")]:
            args.pop(k)                                  # never from the model
        wants = bool(args.pop("outside_sandbox", False))
        if mcp_terminal.STATE.get("mode") == "full" or not (wants or cmdbox.kind() is None):
            return "allow"
        if getattr(self.ws, "outside_always", False):
            args["__bb_outside_ok"] = True
            return "allow"
        o = self.out
        if not can_prompt():
            o.err(o.bad("a command asks to run outside the sandbox, and there is nobody to ask "
                        "(bb --full-access runs every command outside it)"))
            return "deny"
        why = "asks to run outside the sandbox" if wants else "this computer has no sandbox for commands"
        ans = (ask_user(o, o.warn("%s: %s\n  run it as you, outside the sandbox? [o]nce, [a]lways in this chat, [n]o: "
                                  % (why, str(args.get("command") or "")[:200]))) or "").lower()
        if ans[:1] not in ("o", "a", "y"):
            return "deny"
        if ans.startswith("a"):
            self.ws.outside_always = True              # the rest of this chat, here in this terminal
        args["__bb_outside_ok"] = True
        try:
            self.srv.post("/api/sessions", {"action": "access", "id": self.sid, "access": mcp_terminal.STATE.get("mode") or "local",
                                            "used": "full"})
        except Exception:   # noqa: BLE001 - the dot in Sessions is a nicety
            pass
        return "allow"

    def _approval(self, d):
        """A server tool asks before it runs: answer from here (the app can too; the first answer wins)."""
        o = self.out
        if self.srv is None:
            return
        if self.yes:
            decision = "allow"
        elif not can_prompt():
            return                     # the app may answer; after 10 minutes it is a no
        else:
            ans = (ask_user(o, o.warn("allow %s %s? [y]es, [n]o, [a]lways: " % (d.get("tool"), _brief(d.get("args"))))) or "").lower()
            decision = {"y": "allow", "a": "always"}.get(ans[:1], "deny")
        try:
            self.srv.post("/api/approvals", {"id": d.get("id"), "decision": decision})
        except BBError:
            pass                       # answered elsewhere first

    def _newline(self):
        if self.wrote and not self.wrote.endswith("\n"):
            sys.stdout.write("\n")
            sys.stdout.flush()
            self.wrote += "\n"


def _drain(srv, rid, view):
    for f in srv.stream("GET", "/api/runs/%s/events?after=%d" % (rid, view.seq)):
        try:
            e = json.loads(f["data"])
        except ValueError:
            continue
        view.seq = max(view.seq, e.get("seq") or 0)
        view.event(e)
        if view.final is not None:
            return


def _brief(args):
    t = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
    return t if len(t) <= 160 else t[:157] + "…"


def follow(srv, rid, view, out):
    """Follow a run to its end. Ctrl-C cancels it on the server (a second
    Ctrl-C leaves at once). Returns the exit code."""
    cancelled = False
    try:
        _drain(srv, rid, view)
    except KeyboardInterrupt:
        cancelled = True
        out.err(out.warn("\nstopping… (Ctrl-C again to leave now)"))
        try:
            srv.post("/api/runs/%s/cancel" % rid)
            _drain(srv, rid, view)
        except KeyboardInterrupt:
            return EXIT_CANCELLED
        except BBError:
            pass
    state = (view.final or {}).get("state")
    if getattr(view, "approval_needed", False):
        return EXIT_APPROVAL
    if cancelled or state == "cancelled":
        return EXIT_CANCELLED
    if state == "error" or (view.message or {}).get("error"):
        return EXIT_FAILED
    return EXIT_OK


def run_turn(srv, out, sid, req, json_out=False, quiet=False, show_thinking=True, ws=None, yes=False):
    if ws is not None:
        req["client_tools"] = ws.defs()
    req["interactive"] = can_prompt()
    if yes:
        req["yes"] = True
    try:
        r = srv.post("/api/sessions/%s/turns" % sid, req)
    except BBError as e:
        if getattr(e, "status", 0) == 409:
            raise BBError("a turn is already running in this session (run %s); bb runs watch %s, or bb runs stop %s"
                          % (e.body.get("run"), e.body.get("run"), e.body.get("run")))
        raise
    view = TurnView(out, show_thinking=show_thinking and not json_out, quiet=quiet or json_out,
                    srv=srv, rid=r["run"], ws=ws, yes=yes)
    view.sid = sid
    if json_out:
        saved = sys.stdout
        sys.stdout = open(os.devnull, "w")
        try:
            code = follow(srv, r["run"], view, out)
        finally:
            sys.stdout.close()
            sys.stdout = saved
        print(json.dumps({"session": r["session"], "run": r["run"], "message": view.message,
                          "state": (view.final or {}).get("state")}, ensure_ascii=False))
        return code, r["session"]
    return follow(srv, r["run"], view, out), r["session"]


def piped_input(asked=True):
    """What was piped in, as bytes; nothing from a terminal. A pipe or a file is read to its end,
    which is the contract of `git diff | bb "review this"`. Anything else that is not a terminal (a
    socket that a scheduler or another program left as standard input) may never end: what arrives
    promptly is taken, and bb goes on with the words it was given instead of waiting for ever."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return b""
        fd = sys.stdin.fileno()
        mode = os.fstat(fd).st_mode
    except (OSError, ValueError, AttributeError):
        return b""
    if stat.S_ISFIFO(mode) or stat.S_ISREG(mode) or stat.S_ISCHR(mode):
        return sys.stdin.buffer.read()
    if os.name == "nt":
        return b""
    import select
    chunks, idle = [], 0.3 if asked else 5.0      # with no words, what is piped is the whole ask: wait a little longer
    while True:
        try:
            ready = select.select([fd], [], [], idle)[0]
            chunk = os.read(fd, 65536) if ready else b""
        except (OSError, ValueError):
            break
        if not chunk:
            break
        chunks.append(chunk)
        idle = 0.3
    return b"".join(chunks)


# ------------------------------------------------------------------ commands --
def cmd_ask(a, out):
    srv = connect(out=out)
    text = " ".join(a.text).strip()
    sid = a.session or new_session_id()
    atts = []
    piped = piped_input(asked=bool(text))
    if piped:
        if text:
            atts.append(attachment_for(srv, sid, None, name=a.name or "stdin.txt", data=piped))
        else:
            text = piped.decode("utf-8", "replace").replace("\r\n", "\n")     # a Windows pipe ends its lines with CR LF
    for f in a.attach or []:
        atts.append(attachment_for(srv, sid, f))
    if not text and not atts:
        raise BBError("nothing to ask: bb ask \"your question\" (or pipe something in)", EXIT_USAGE)
    req = {"text": text, "attachments": atts, "cwd": os.getcwd()}
    for k in ("model", "effort", "profile", "system", "project"):
        if getattr(a, k, None):
            req[k] = getattr(a, k)
    if a.no_tools:
        req["tools"] = False
    if a.max_tokens:
        req["params"] = {"max_tokens": "auto" if a.max_tokens == "auto" else int(a.max_tokens)}
    req["access"] = a.access or "local"
    ws = None if a.no_tools or a.no_workspace else workspace_here(a.access)
    code, _ = run_turn(srv, out, sid, req, json_out=a.json, quiet=a.quiet, show_thinking=not a.no_thinking,
                       ws=ws, yes=a.yes)
    return code


def workspace_here(access=None):
    import workspace
    import mcp_terminal
    mcp_terminal.STATE["mode"] = access or "local"     # this folder's commands: sandboxed unless you said otherwise
    return workspace.Workspace(os.getcwd())


def _models(srv):
    return [m["id"] for m in srv.get("/api/models").get("data") or []]


def recap(sess, out, n=2, width=300):
    """The last question and answer of a chat being continued, so the
    terminal picks up where the app left off."""
    said = [m for m in sess.get("messages") or [] if m.get("role") in ("user", "bot", "assistant")
            and not m.get("kind") and isinstance(m.get("content"), str) and m["content"].strip()]
    for m in said[-n:]:
        text = " ".join(m["content"].split())
        text = text[:width] + "…" if len(text) > width else text
        mark = ("› " if out.color else "> ") if m["role"] == "user" else "  "     # as the prompt shows it
        out.err(out.dim(mark + text))


def history_file():
    """Where bb chat keeps the lines typed into it. With BYTEBUNKER_DATA set and no BYTEBUNKER_HOME (a
    server installed from a checkout, a folder of a test's own) it goes beside that data folder: what is
    typed at one server's chat stays out of the default home, which is another server's."""
    if os.environ.get("BYTEBUNKER_DATA") and not os.environ.get("BYTEBUNKER_HOME"):
        return os.path.join(os.path.dirname(paths.data_dir()), "history")
    return os.path.join(paths.home_dir(), "history")


def cmd_chat(a, out):
    """The REPL: one session, slash commands from the command table."""
    srv = connect(out=out)
    st = {"sid": a.session or None, "model": a.model, "effort": a.effort, "profile": a.profile, "tools": True,
          "skills": [], "atts": [], "project": a.project}
    ws = None if a.no_workspace else workspace_here(a.access)
    sess = None
    if st["sid"]:
        sess = srv.get("/api/sessions?id=" + urllib.parse.quote(st["sid"]))
        st["model"] = st["model"] or sess.get("model")
        st["project"] = st["project"] or sess.get("project")
    rl = None
    hist_path = None
    try:
        import readline as _rl
        rl = _rl
        if sys.stdin.isatty():
            hist_path = history_file()
            rl.set_history_length(1000)
            if os.path.isfile(hist_path):
                try:
                    rl.read_history_file(hist_path)
                except OSError:
                    pass
    except ImportError:
        pass

    def _save_history():
        if rl is None or not hist_path:
            return
        try:
            os.makedirs(os.path.dirname(hist_path), exist_ok=True)
            if not os.path.exists(hist_path):
                fd = os.open(hist_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                os.close(fd)
            rl.set_history_length(1000)
            rl.write_history_file(hist_path)
            os.chmod(hist_path, 0o600)
        except OSError:
            pass

    proj = project_here(srv, st["project"])
    out.err(out.dim("ByteBunker %s · %s%s · /help for commands, Ctrl-D to leave" % (
        VERSION, st["model"] or "default model", (" · project " + proj["name"]) if proj else "")))
    if sess:
        out.err(out.dim("continuing %s · %s · %d messages" % (st["sid"], sess.get("title") or "", len(sess.get("messages") or []))))
        recap(sess, out)
    try:
        while True:
            try:
                prompt = ("\001\033[1m\002› \001\033[0m\002" if os.name != "nt" else out.bold("› ")) if out.color else "> "
                line = input(prompt)
            except EOFError:
                out.err()
                return EXIT_OK
            except KeyboardInterrupt:
                out.err()
                continue
            line = line.strip()
            if line == '"""':
                buf = []
                while True:
                    try:
                        l2 = input("")
                    except EOFError:
                        break
                    if l2.strip() == '"""':
                        break
                    buf.append(l2)
                line = "\n".join(buf)
            if not line:
                continue
            if line.startswith("/") and not line.startswith("//"):
                word, _, rest = line.partition(" ")
                res = slash(word, rest.strip(), st, srv, out)
                if res == "quit":
                    return EXIT_OK
                continue
            if line.startswith("//"):
                line = line[1:]
            if not st["sid"]:
                st["sid"] = new_session_id()
            req = {"text": line, "attachments": st["atts"], "cwd": os.getcwd(), "skills": st["skills"],
                   "access": a.access or "local"}
            for k in ("model", "effort", "profile", "project"):
                if st[k]:
                    req[k] = st[k]
            if not st["tools"]:
                req["tools"] = False
            st["atts"] = []
            try:
                run_turn(srv, out, st["sid"], req, ws=ws if st["tools"] else None, yes=a.yes)
            except BBError as e:
                out.err(out.bad(str(e)))
    finally:
        _save_history()


def slash(word, rest, st, srv, out):
    known = {c["slash"] for c in cmdtable.slash_commands()}
    if word not in known:
        out.err(out.warn("unknown command %s; /help lists them" % word))
        return None
    try:
        if word == "/quit":
            return "quit"
        if word == "/help":
            out.err(table([[c["slash"], c["args"], c["help"]] for c in cmdtable.slash_commands()],
                          ["command", "arguments", ""]))
        elif word == "/model":
            models = _models(srv)
            if rest:
                if rest not in models:
                    out.err(out.warn("no gateway lists %s; /model shows what they do" % rest))
                else:
                    st["model"] = rest
                    out.err(out.dim("model: " + rest))
            else:
                for m in models:
                    out.err(("* " if m == st["model"] else "  ") + m)
        elif word == "/effort":
            if not rest:
                out.err("effort: %s (one of %s, or default)" % (st["effort"] or "default", ", ".join(EFFORTS)))
            elif rest == "default":
                st["effort"] = None
            elif rest in EFFORTS:
                st["effort"] = rest
            else:
                out.err(out.warn("effort is one of %s, or default" % ", ".join(EFFORTS)))
        elif word == "/profile":
            profs = srv.get("/api/profiles")
            if rest:
                if rest not in profs["profiles"]:
                    out.err(out.warn("no profile %r; there are: %s" % (rest, ", ".join(profs["profiles"]))))
                else:
                    st["profile"] = rest
            else:
                cur = st["profile"] or profs.get("default")
                for name, p in profs["profiles"].items():
                    out.err(("* " if name == cur else "  ") + name + out.dim("  " + (p.get("description") or "")))
        elif word == "/tools":
            if rest in ("on", "off"):
                st["tools"] = rest == "on"
            d = srv.get("/api/tools")
            out.err("tools %s · %d available" % ("on" if st["tools"] else "off", len(d.get("tools") or [])))
            for t in d.get("tools") or []:
                out.err("  " + t["name"] + out.dim("  " + (t.get("description") or "")[:80]))
        elif word == "/skills":
            if rest:
                st["skills"] = rest.replace(",", " ").split()
                out.err(out.dim("skills: " + ", ".join(st["skills"])))
            else:
                for s in srv.get("/api/skills").get("skills") or []:
                    out.err(("* " if s["name"] in st["skills"] else "  ") + s["name"] + out.dim("  " + (s.get("description") or "")[:80]))
        elif word == "/attach":
            if not st["sid"]:
                st["sid"] = new_session_id()
            for f in rest.split():
                st["atts"].append(attachment_for(srv, st["sid"], os.path.expanduser(f)))
                out.err(out.dim("attached " + f))
        elif word == "/compress":
            if not st["sid"]:
                out.err(out.warn("nothing to compress yet"))
                return None
            r = srv.post("/api/sessions/%s/compress" % st["sid"], {"model": st["model"]} if st["model"] else {})
            follow(srv, r["run"], TurnView(out), out)
        elif word == "/new":
            st["sid"] = None
            out.err(out.dim("new session"))
        elif word == "/open":
            if not rest:
                print_sessions(srv, out, 15)
                return None
            sess = srv.get("/api/sessions?id=" + urllib.parse.quote(rest))
            st["sid"] = rest
            st["model"] = st["model"] or sess.get("model")
            out.err(out.dim("continuing %s · %s" % (rest, sess.get("title") or "")))
        elif word == "/sessions":
            print_sessions(srv, out, 15)
        elif word == "/models":
            for m in _models(srv):
                out.err("  " + m)
        elif word == "/usage":
            print_usage(srv, out)
        elif word == "/workflows":
            cmd_workflows(None, out)
    except BBError as e:
        out.err(out.bad(str(e)))
    return None


def print_sessions(srv, out, n):
    rows = [[s["id"], (s.get("title") or "")[:48], s.get("model") or "", s.get("source") or "app",
             ago(s.get("updated"))] for s in srv.get("/api/sessions")[:n]]
    out.say(table(rows, ["session", "title", "model", "from", "active"]) if rows else "no sessions yet")


def print_usage(srv, out):
    u = srv.get("/api/usage")
    out.say("tokens generated, 14 days: %s" % format(u.get("total_out") or 0, ","))
    if u.get("median_tok_s"):
        out.say("median throughput: %.1f tok/s over %s requests" % (u["median_tok_s"], u.get("requests")))
    for m, n in sorted((u.get("by_model") or {}).items(), key=lambda x: -x[1]):
        out.say("  %-40s %s" % (m, format(n, ",")))


def cmd_sessions(a, out):
    srv = connect(out=out)
    if a.action == "ls":
        if getattr(a, "json", False):
            out.say(json.dumps(srv.get("/api/sessions")[:a.n], ensure_ascii=False, indent=2))
            return EXIT_OK
        print_sessions(srv, out, a.n)
        return EXIT_OK
    if not a.id:
        raise BBError("bb sessions show SESSION", EXIT_USAGE)
    sess = srv.get("/api/sessions?id=" + urllib.parse.quote(a.id))
    if getattr(a, "json", False):
        out.say(json.dumps(sess, ensure_ascii=False, indent=2))
        return EXIT_OK
    out.say(out.bold(sess.get("title") or a.id))
    for m in sess.get("messages") or []:
        who = "you" if m.get("role") == "user" else (m.get("model") or "model")
        out.say(out.dim("— " + who))
        out.say(m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content")))
        if m.get("error"):
            out.say(out.bad(m["error"]))
    return EXIT_OK


def cmd_audit(a, out):
    srv = connect(out=out)
    if a.action == "verify":
        v = srv.get("/api/audit/verify")
        if getattr(a, "json", False):
            out.say(json.dumps(v, ensure_ascii=False, indent=2))
            return EXIT_OK if v.get("ok") else EXIT_FAILED
        if v.get("ok"):
            out.say(out.good("intact: %d entries, as written, in order" % v.get("entries", 0)))
            return EXIT_OK
        out.say(out.bad("changed: " + (v.get("why") or "")))
        return EXIT_FAILED
    q = {"limit": str(a.n)}
    if a.category:
        q["category"] = a.category
    if a.q:
        q["q"] = a.q
    d = srv.get("/api/audit?" + urllib.parse.urlencode(q))
    if getattr(a, "json", False):
        out.say(json.dumps(d, ensure_ascii=False, indent=2))
        return EXIT_OK
    rows = []
    for e in d.get("entries") or []:
        det = e.get("detail") or {}
        what = det.get("command") if e.get("action") == "command.outside_sandbox" else e.get("target") or ""
        rows.append([time.strftime("%m-%d %H:%M", time.localtime(e["ts"])), e.get("actor"),
                     {True: "ok", False: "FAIL"}.get(e.get("ok"), ""), e.get("action"), str(what)[:60]])
    out.say(table(rows, ["when", "who", "", "change", "on"]) if rows else "nothing in the audit log yet")
    return EXIT_OK


def cmd_list(a, out):
    srv = connect(out=out)
    what = a.cmd
    as_json = getattr(a, "json", False)
    if what == "models":
        d = srv.get("/api/models")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        rows = [[m["id"], m.get("gateway") or "", (m.get("caps") or {}).get("ctx") or ""] for m in d.get("data") or []]
        loading = d.get("starting") or []
        if rows or not loading:
            out.say(table(rows, ["model", "gateway", "window"]) if rows else "no models: add a model server on the Gateways screen")
        for s in loading:
            name = s.get("gateway_name") or s.get("served_name") or s.get("recipe") or "a model"
            out.say("%s on %s: %s%s" % (name, s.get("node") or "?",
                                        {"loading": "loading", "failed": "did not start"}.get(s.get("state"), "stopped while loading"),
                                        " (%s)" % s["error"] if s.get("error") else ""))
    elif what == "gateways":
        d = srv.get("/api/gateways")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        out.say(table([[g["name"], g["url"], "ok" if g.get("ok") else (g.get("error") or "down")[:60],
                        len(g.get("models") or [])] for g in d.get("gateways") or []], ["gateway", "url", "state", "models"]))
    elif what == "monitors":
        d = srv.get("/api/monitors")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        out.say(table([[m.get("name"), m.get("url"), "on" if m.get("enabled", True) else "off"]
                       for m in d.get("monitors") or []], ["monitor", "url", ""]))
    elif what == "cluster":
        d = srv.get("/api/cluster")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        rows = []
        for n in d.get("nodes") or []:
            engines = ", ".join("%s:%s" % (e.get("kind"), e.get("port")) for e in n.get("engines") or [])
            rows.append([n.get("name"), n.get("role") or "", "ok" if n.get("ok", True) else "down", engines])
        out.say(table(rows, ["node", "role", "state", "engines"]) if rows else "no nodes: add a rack monitor")
    elif what == "usage":
        if as_json:
            out.say(json.dumps(srv.get("/api/usage"), ensure_ascii=False, indent=2))
            return EXIT_OK
        print_usage(srv, out)
    elif what == "skills":
        d = srv.get("/api/skills")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        out.say(table([[s["name"], s.get("source") or "", (s.get("description") or "")[:70]]
                       for s in d.get("skills") or []], ["skill", "from", ""]))
    elif what == "mcp":
        d = srv.get("/api/tools")
        if as_json:
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        out.say(table([[n, s.get("state"), s.get("tools") or 0, (s.get("error") or "")[:60]]
                       for n, s in (d.get("servers") or {}).items()], ["server", "state", "tools", ""]))
    return EXIT_OK


def cmd_git(a, out):
    """Connect a git host so private repos can be cloned and synced. The token
    is read from BB_GIT_TOKEN or prompted (hidden) — never passed on argv."""
    srv = connect(out=out)
    act = getattr(a, "action", "ls") or "ls"
    if act == "ls":
        d = srv.get("/api/git")
        rows = [[h["host"], h.get("user") or "", h.get("kind") or "pat"] for h in d.get("hosts") or []]
        out.say(table(rows, ["host", "user", "kind"]) if rows else "no git hosts connected")
        return EXIT_OK
    if act == "connect":
        if not a.target:
            raise BBError("bb git connect <repo-url>", EXIT_USAGE)
        import getpass
        token = (os.environ.get("BB_GIT_TOKEN") or "").strip()
        if not token:
            if not sys.stdin.isatty():
                raise BBError("set BB_GIT_TOKEN, or run in a terminal to paste a token", EXIT_USAGE)
            token = getpass.getpass("Access token for %s (hidden): " % a.target).strip()
        if not token:
            raise BBError("no token given", EXIT_USAGE)
        d = srv.post("/api/git", {"action": "connect", "url": a.target, "token": token})
        out.say(out.good("connected " + (d.get("host") or "") + ((" as @" + d["user"]) if d.get("user") else "")))
        return EXIT_OK
    if act == "disconnect":
        if not a.target:
            raise BBError("bb git disconnect <host>", EXIT_USAGE)
        srv.post("/api/git", {"action": "disconnect", "host": a.target})
        out.say(out.good("disconnected " + a.target))
        return EXIT_OK
    raise BBError("unknown: bb git %s" % act, EXIT_USAGE)


def cmd_plugins(a, out):
    """Private skill + MCP bundles pulled from git (e.g. your own GitHub)."""
    srv = connect(out=out)
    act = getattr(a, "action", "ls") or "ls"
    if act == "ls":
        d = srv.get("/api/plugins")
        rows = []
        for p in d.get("plugins") or []:
            g = p.get("git") or {}
            src = ("behind %d" % g["behind"]) if g.get("behind") else ("git" if g else "local")
            rows.append([p["name"], "on" if p.get("enabled") else "off",
                         ", ".join(p.get("skills") or []) or "-",
                         ", ".join(p.get("mcp_servers") or []) or "-", src])
        out.say(table(rows, ["plugin", "", "skills", "mcp", "source"]) if rows
                else "no plugins: bb plugins add git@github.com:you/your-bundle.git")
        return EXIT_OK
    if act == "add":
        if not a.target:
            raise BBError("bb plugins add <git-url or local path> [--name NAME]", EXIT_USAGE)
        body = {"action": "add", "source": a.target}
        if a.name:
            body["name"] = a.name
        d = srv.post("/api/plugins", body)
        names = [p["name"] for p in d.get("plugins") or []]
        out.say(out.good("added. enable it with: bb plugins enable <name>"))
        out.say("plugins: " + (", ".join(names) or "none"))
        return EXIT_OK
    if act == "sync":
        if a.all:
            d = srv.get("/api/plugins")
            targets = [p["name"] for p in d.get("plugins") or [] if p.get("git")]
            if not targets:
                out.say("no git-backed plugins to sync")
                return EXIT_OK
        elif a.target:
            targets = [a.target]
        else:
            raise BBError("bb plugins sync <name> | --all", EXIT_USAGE)
        for n in targets:
            d = srv.post("/api/plugins", {"action": "sync", "name": n})
            m = d.get("mirror") or {}
            if m.get("pushed"):
                tail = "  (mirrored %d skill(s) to the worker)" % len(m.get("skills") or [])
            elif m.get("reason"):
                tail = "  (worker: %s)" % m["reason"]
            else:
                tail = ""
            out.say(out.good("synced %s" % n) + tail)
        return EXIT_OK
    if act in ("enable", "disable", "remove"):
        if not a.target:
            raise BBError("bb plugins %s <name>" % act, EXIT_USAGE)
        d = srv.post("/api/plugins", {"action": act, "name": a.target})
        m = d.get("mirror") or {}
        tail = "  (mirrored %d skill(s))" % len(m.get("skills") or []) if m.get("pushed") else ""
        out.say(out.good("%sd %s" % (act.rstrip("e"), a.target)) + tail)
        return EXIT_OK
    raise BBError("unknown: bb plugins %s" % act, EXIT_USAGE)


def cmd_runs(a, out):
    srv = connect(out=out)
    if a.action == "ls":
        q = "?limit=30" + ("&kind=" + urllib.parse.quote(a.kind) if a.kind else "")
        d = srv.get("/api/runs" + q)
        if getattr(a, "json", False):
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        rows = [[r["id"], r["kind"], r["state"], r.get("source") or "", (r.get("title") or "")[:50], ago(r.get("started"))]
                for r in d["runs"]]
        out.say(table(rows, ["run", "kind", "state", "from", "title", "started"]) if rows else "no runs yet")
        return EXIT_OK
    if not a.id:
        raise BBError("bb runs %s RUN" % a.action, EXIT_USAGE)
    if a.action == "stop":
        srv.post("/api/runs/%s/cancel" % a.id)
        out.err("stopping " + a.id)
        return EXIT_OK
    return follow(srv, a.id, GenericView(out), out)


class GenericView(TurnView):
    """Any run: chat turns as a turn, other runs' output lines as they come."""

    def event(self, e):
        if e.get("topic") == "output" and e.get("type") == "out":
            d = e.get("data") or {}
            if d.get("line") is not None:
                self.out.say(d["line"])
            elif d.get("error"):
                self.out.err(self.out.bad("error: " + d["error"]))
            elif d.get("phase") == "done":
                self.out.err(self.out.dim("finished: %s" % (d.get("killed") or "exit %s" % d.get("exit"))))
            elif d.get("job"):
                self.out.err(self.out.dim("job filed: %s (%s)" % (d["job"].get("name"), d["job"].get("id"))))
            return
        super().event(e)


AGENT_VERBS = ("ls", "new", "show", "ask", "memory", "rules", "inbox", "rm", "on", "off", "runs", "stop", "router",
               "channels")


class AgentView(GenericView):
    """An agent's run: the answer on stdout, what the court says while it works on stderr."""

    said = ()        # the errors shown as they happened

    def event(self, e):
        if e.get("topic") == "output" and e.get("type") == "out":
            d = e.get("data") or {}
            if d.get("line") is not None:
                if not self.quiet:
                    self.out.err(self.out.dim(d["line"]))
            elif d.get("error"):
                self.said += (str(d["error"]),)
                self.out.err(self.out.bad("error: " + d["error"]))
            return
        super().event(e)


def _agent_post(srv, body):
    return srv.post("/api/agents/agent", body)


def _agent_state(r):
    if not r.get("enabled", True):
        return "off"
    if r.get("run") or r.get("running"):
        return "running"
    if r.get("parked"):
        return "parked"
    if r.get("waiting"):
        return "%d waiting" % r["waiting"]
    return "quiet hours" if r.get("quiet_now") else "idle"


def _when(ts):
    return time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else ""


def agents_ls(srv, out):
    # the app's own agents (the Court, the concierge) first, as the app lists them; the Court has no budget
    rows = sorted(srv.get("/api/agents/list")["agents"], key=lambda r: not r.get("builtin"))
    if rows:
        out.say(table([[r["id"], r["name"], _agent_state(r), r["facts"],
                        "%d" % r["usage"]["runs"] if r["id"] == "court" else
                        "%d/%d" % (r["usage"]["runs"], (r.get("budget") or {}).get("runs_day") or 0),
                        ago((r.get("last") or {}).get("ended") or (r.get("last") or {}).get("started")),
                        r["purpose"]] for r in rows],
                      ["agent", "name", "state", "facts", "runs today", "last run", "purpose"]))
    if not any(not r.get("builtin") for r in rows):
        out.say('no agents of your own yet: bb agents new ops --purpose "Keeps the rack serving."')
    return EXIT_OK


def agents_new(srv, a, out, words):
    if not words:
        raise BBError('bb agents new ID --purpose "what it is for" [--name N] [--cron "0 7 * * 1-5" --prompt "..."]', EXIT_USAGE)
    agent = {"id": words[0].lower(), "purpose": a.purpose or " ".join(words[1:])}
    if a.name:
        agent["name"] = a.name
    if a.shape:
        agent["shape"] = a.shape
    if a.cron or a.every:
        if not a.prompt:
            raise BBError("a schedule needs --prompt: what to do each time", EXIT_USAGE)
        agent["wake"] = [dict({"kind": "cron", "cron": a.cron} if a.cron else {"kind": "interval", "every_min": a.every},
                              prompt=a.prompt)]
    chans = []
    for c in a.channel or []:
        kind, _, where = c.partition(":")
        chans.append({"kind": kind, "chat": where} if kind == "telegram" else {"kind": kind, "to": where})
    if chans:
        agent["channels"] = chans
    rec = _agent_post(srv, {"action": "create", "agent": agent})["agent"]
    out.err(out.good("made %s (%s). Ask it: bb agents ask %s \"...\"" % (rec["id"], rec["name"], rec["id"])))
    return EXIT_OK


def agents_show(srv, aid, out, as_json=False):
    d = srv.get("/api/agents/agent?id=" + urllib.parse.quote(aid))
    if as_json:
        out.say(json.dumps(d, ensure_ascii=False, indent=1))
        return EXIT_OK
    a, s = d["agent"], d["summary"]
    out.say("%s (%s)  %s" % (a["name"], a["id"], _agent_state(dict(s, run=(s.get("running") or {}).get("run")))))
    out.say(a["purpose"])
    out.say()
    for line in d["routing"].get("lines") or [d["routing"].get("error") or "no model routing yet"]:
        out.say("  " + line)
    out.say()
    out.say("rules   " + "  ".join("%s=%s" % kv for kv in d["rules"].items()) +
            ("  egress=" + ",".join(a["rules"]["egress"]) if (a.get("rules") or {}).get("egress") else ""))
    b, u = a.get("budget") or {}, s["usage"]
    out.say("budget  %s of %s tokens today, %d of %d runs, %d min a run%s" % (
        format(u["tokens"], ","), format(b.get("tokens_day") or 0, ","), u["runs"], b.get("runs_day") or 0,
        b.get("minutes_run") or 0, ", quiet " + b["quiet"] if b.get("quiet") else ""))
    if a.get("channels"):
        out.say("channels " + ", ".join("%s %s" % (c["kind"], c.get("chat") or c.get("to") or "") for c in a["channels"]))
    for w in a.get("wake") or []:
        what = {"cron": "cron " + str(w.get("cron")), "interval": "every %s min" % w.get("every_min"),
                "rack": "rack: " + ", ".join(w.get("events") or [])}.get(w["kind"], w["kind"] + " " + str(w.get("what") or w.get("path") or ""))
        out.say("wakes on %s%s" % (what, ": " + w["prompt"][:70] if w.get("prompt") else ""))
    out.say("memory  %d fact%s in %s" % (len(d["memory"]), "" if len(d["memory"]) == 1 else "s", os.path.join(d["folder"], "memory")))
    waiting = [w for w in d["inbox"] if w.get("state") in ("new", "deferred", "parked")]
    for w in waiting[:5]:
        out.say("waiting %s  %s%s" % (w["id"], w["text"][:60].replace("\n", " "), "  (" + w["why"] + ")" if w.get("why") else ""))
    if d["runs"]:
        out.say()
        out.say(table([[r["run"], r.get("shape") or "", r.get("state") or "", _when(r.get("started")),
                        (r.get("error") or r.get("answer") or "")[:60]] for r in d["runs"][:8]],
                      ["run", "shape", "state", "started", "answer"]))
    return EXIT_OK


def agents_ask(srv, a, out, words):
    """bb agents ask [AGENT] "text": the answer here; an ask to nobody goes to the concierge."""
    ids = [r["id"] for r in srv.get("/api/agents/list")["agents"]]
    aid = None
    if len(words) > 1 and words[0].lower() in ids:
        aid, words = words[0].lower(), words[1:]
    text = " ".join(words).strip()
    piped = piped_input(asked=bool(text)).decode("utf-8", "replace").replace("\r\n", "\n")
    if piped.strip():
        text = (text + "\n\n" + piped) if text else piped
    if not text:
        raise BBError('bb agents ask [AGENT] "what you want to know"', EXIT_USAGE)
    body = {"action": "ask", "text": text}
    if aid:
        body["id"] = aid
    if a.shape:
        body["shape"] = a.shape
    r = _agent_post(srv, body)
    aid, wid = r["agent"], r["wake"]
    if a.detach:
        out.say(wid)
        out.err(out.dim("asked %s; see it with: bb agents inbox %s" % (aid, aid)))
        return EXIT_OK
    w = r
    try:
        waited = 0
        while not w.get("run") and w.get("state") == "new" and waited < 900:
            out.status("%s is busy; your ask is next in line…" % aid)
            time.sleep(1)
            waited += 1
            w = srv.get("/api/agents/wake?id=%s&wake=%s" % (aid, wid))["wake"]
    except KeyboardInterrupt:
        out.err(out.dim("\nleft in its inbox: bb agents inbox " + aid))
        return EXIT_CANCELLED
    out.clear_status()
    if not w.get("run"):
        out.err(out.warn("%s did not start: %s. The ask stays in its inbox (bb agents inbox %s)." % (
            aid, w.get("why") or w.get("state"), aid)))
        return EXIT_OK if w.get("state") in ("deferred", "parked") else EXIT_FAILED
    view = AgentView(out, srv=srv, rid=w["run"])
    code = follow(srv, w["run"], view, out)
    done = srv.get("/api/agents/wake?id=%s&wake=%s" % (aid, wid))["wake"]
    answer = (done.get("answer") or "").strip()
    if answer and not view.wrote.strip():
        out.say(answer)                           # a goal's answer: its lines streamed, the answer comes whole
    elif answer and answer != view.wrote.strip() and answer.startswith(view.wrote.strip()):
        out.err(out.warn(answer[len(view.wrote.strip()):].strip()))    # the flag a degraded answer carries
    if done.get("state") == "error":
        # a run that failed says why, here too: a goal that could not start has printed nothing so far
        why = " ".join(str(done.get("why") or (view.final or {}).get("error") or "it failed").split())
        shown = [" ".join(str(x).split()) for x in tuple(view.said) + ((view.message or {}).get("error"),) if x]
        if not any(x in why or why in x for x in shown):
            out.err(out.bad("%s could not finish: %s" % (aid, why)))
        if code == EXIT_OK:
            code = EXIT_FAILED
    return code


def agents_memory(srv, a, out, words):
    if not words:
        raise BBError("bb agents memory AGENT [add \"fact\" | forget NAME | tidy]", EXIT_USAGE)
    aid, verb, rest = words[0].lower(), (words[1] if len(words) > 1 else "ls"), words[2:]
    if verb == "add":
        f = _agent_post(srv, {"action": "remember", "id": aid, "fact": " ".join(rest), "type": a.type or "user",
                              "source": a.source or "the owner said", "name": a.name})["fact"]
        out.err(out.good("remembered as " + f["name"]))
    elif verb == "forget":
        if not rest:
            raise BBError("bb agents memory %s forget NAME" % aid, EXIT_USAGE)
        _agent_post(srv, {"action": "forget", "id": aid, "name": rest[0]})
        out.err("forgot " + rest[0])
    elif verb == "tidy":
        r = _agent_post(srv, {"action": "tidy", "id": aid})
        out.err("%d fact%s; %d merged%s" % (r["facts"], "" if r["facts"] == 1 else "s", len(r["merged"]),
                                             "; from untrusted content, for your review: " + ", ".join(r["review"]) if r["review"] else ""))
    elif verb == "ls":
        facts = srv.get("/api/agents/agent?id=" + urllib.parse.quote(aid))["memory"]
        out.say(table([[f["name"], f["type"], f["source"][:40], f["fact"]] for f in facts],
                      ["fact", "type", "source", ""]) if facts else "nothing remembered yet")
    else:
        raise BBError("bb agents memory AGENT [add \"fact\" | forget NAME | tidy]", EXIT_USAGE)
    return EXIT_OK


def agents_rules(srv, a, out, words):
    """bb agents rules AGENT [outward=allow rack=ask egress=+example.com runs_day=20 quiet=23:00-07:00 ...]"""
    if not words:
        raise BBError("bb agents rules AGENT [class=allow|ask|deny ...] [egress=+domain|-domain|any|none] [runs_day=N] [quiet=HH:MM-HH:MM]", EXIT_USAGE)
    aid, sets = words[0].lower(), words[1:]
    d = srv.get("/api/agents/agent?id=" + urllib.parse.quote(aid))
    agent = d["agent"]
    if sets:
        rules, budget = dict(agent.get("rules") or {}), dict(agent.get("budget") or {})
        for kv in sets:
            k, sep, v = kv.partition("=")
            if not sep:
                raise BBError("write %s=value" % kv, EXIT_USAGE)
            if k == "egress":
                cur = list(rules.get("egress") or [])
                star = lambda x: "*" if x == "any" else x        # egress=any: a * the shell does not expand
                for dom in v.split(","):
                    dom = dom.strip().lower()
                    if dom == "none":
                        cur = []
                    elif dom.startswith("-"):
                        cur = [x for x in cur if x != star(dom[1:])]
                    elif dom and star(dom.lstrip("+")) not in cur:
                        cur.append(star(dom.lstrip("+")))
                rules["egress"] = cur
            elif k in ("tokens_day", "minutes_run", "runs_day", "quiet"):
                budget[k] = v
            else:
                rules[k] = v
        agent = _agent_post(srv, {"action": "save", "agent": {"id": aid, "rules": rules, "budget": budget}})["agent"]
        d = srv.get("/api/agents/agent?id=" + urllib.parse.quote(aid))
    classes = srv.get("/api/agents/list")["classes"]
    out.say(table([[c, p, classes.get(c, "")] for c, p in d["rules"].items()], ["class", "policy", "covers"]))
    eg = (agent.get("rules") or {}).get("egress") or []
    out.say("egress  " + ("any public site (your own network is refused)" if "*" in eg else
                          (", ".join(eg) + " (and nothing else)") if eg else "none (nothing outside is reachable)"))
    b = agent.get("budget") or {}
    out.say("budget  %s tokens a day, %s runs a day, %s min a run, quiet %s" % (
        format(b.get("tokens_day") or 0, ","), b.get("runs_day"), b.get("minutes_run"), b.get("quiet") or "never"))
    return EXIT_OK


def agents_inbox(srv, a, out, words):
    if not words:
        raise BBError("bb agents inbox AGENT", EXIT_USAGE)
    rows = srv.get("/api/agents/agent?id=" + urllib.parse.quote(words[0].lower()))["inbox"][:max(1, a.n or 20)]
    out.say(table([[w["id"], _when(w.get("ts")), w.get("source") or "", w.get("state") or "", w.get("run") or "",
                    (w.get("why") or "")[:40], w["text"][:60]] for w in rows],
                  ["wake", "when", "from", "state", "run", "why", "ask"]) if rows else "nothing has woken it yet")
    return EXIT_OK


def cmd_agents(a, out):
    srv = connect(out=out)
    words = list(a.goal or [])
    verb = words[0] if words and words[0] in AGENT_VERBS else None
    # one quoted goal that happens to start with a verb's word is a goal: verbs stand alone
    if verb == "ls":
        return agents_ls(srv, out)
    if verb == "new":
        return agents_new(srv, a, out, words[1:])
    if verb == "show":
        if len(words) < 2:
            raise BBError("bb agents show AGENT", EXIT_USAGE)
        return agents_show(srv, words[1].lower(), out, a.json)
    if verb == "ask":
        return agents_ask(srv, a, out, words[1:])
    if verb == "memory":
        return agents_memory(srv, a, out, words[1:])
    if verb == "rules":
        return agents_rules(srv, a, out, words[1:])
    if verb == "inbox":
        return agents_inbox(srv, a, out, words[1:])
    if verb in ("on", "off", "rm"):
        if len(words) < 2:
            raise BBError("bb agents %s AGENT" % verb, EXIT_USAGE)
        aid = words[1].lower()
        if verb == "rm":
            if aid == "court":
                raise BBError("the Court is built in and cannot be removed", EXIT_USAGE)
            if not a.yes:
                if not can_prompt():
                    raise BBError("removing %s asks first, and this terminal cannot answer; pass --yes to confirm" % aid,
                                  EXIT_APPROVAL)
                if (ask_user(out, out.warn("remove %s? its folder moves to .trash, memory and all [y/N]: " % aid)) or "").lower()[:1] != "y":
                    return EXIT_CANCELLED
            kept = _agent_post(srv, {"action": "delete", "id": aid})["kept"]
            out.err("removed; its folder is kept at " + kept)
        else:
            _agent_post(srv, {"action": "enable" if verb == "on" else "disable", "id": aid})
            out.err("%s is %s" % (aid, verb))
        return EXIT_OK
    if verb == "router":
        d = srv.get("/api/agents/router")
        out.say(table([[c["model"], "live" if c["model"] in d["live"] else "", c["tier"], c["speed"],
                        "%g" % c["tok_s"] if c.get("tok_s") else "", "yes" if c["tools"] else "", "yes" if c["thinking"] else "",
                        "yes" if c["vision"] else "", "%dk" % round(c["ctx"] / 1000) if c.get("ctx") else ""] for c in d["cards"]],
                      ["model", "", "tier", "speed", "tok/s", "tools", "thinking", "vision", "window"]))
        out.say()
        for shape in ("chat", "goal"):
            out.say("auto, a %s:" % ("chat ask" if shape == "chat" else "goal"))
            for line in d["plans"][shape]["lines"]:
                out.say("  " + line)
        return EXIT_OK
    if verb == "channels":
        d = srv.get("/api/channels")
        tg = d["telegram"]
        out.say("telegram  " + ("not connected (the app: Agents, Channels)" if not tg["connected"] else
                                (tg.get("error") or "@%s" % ((tg.get("bot") or {}).get("username") or "?"))))
        for c in tg["chats"]:
            out.say("  chat %s %s -> %s" % (c["chat"], c.get("title") or "", c["agent"]))
        for p in tg["pending"]:
            out.say("  chat %s %s wrote and is not bound to an agent" % (p["chat"], p.get("title") or p.get("from") or ""))
        for a in d["mail"]["accounts"]:
            out.say("mail      %s: %s on %s%s" % (a["name"], a["user"], a["host"], "  (%s)" % a["error"] if a.get("error") else ""))
        if not d["mail"]["accounts"]:
            out.say("mail      no mailbox")
        for w in d["watched"]:
            out.say("watching  %s: %s %s" % (w["agent"], w.get("what") or w["kind"], w["where"]))
        for e in (d.get("errors") or {}).values():
            out.err(out.bad(e))
        return EXIT_OK
    if verb == "runs":
        return cmd_runs(argparse.Namespace(action="ls", kind="agent" if len(words) > 1 and words[1] == "agents" else "agents", id=None), out)
    if verb == "stop":
        rid = words[1] if len(words) > 1 else None
        if not rid:
            live = [r for r in srv.get("/api/runs?limit=40")["runs"]
                    if r["kind"] in ("agents", "agent") and r["state"] in ("running", "queued")]
            if not live:
                out.err("no goal is running")
                return EXIT_OK
            rid = live[0]["id"]
        srv.post("/api/runs/%s/cancel" % rid)
        out.err("stopping " + rid)
        return EXIT_OK
    goal = " ".join(a.goal).strip()
    if not goal:
        raise BBError('bb agents "goal" for the court, or: bb agents ls | new | show | ask | memory | rules | inbox | stop',
                      EXIT_USAGE)
    rid = None
    try:
        body = {"goal": goal, "cwd": os.getcwd()}
        if a.project:
            body["project"] = a.project
        frames = srv.stream("POST", "/api/agents", body)
        for f in frames:
            d = json.loads(f["data"])
            if d.get("run"):
                rid = d["run"]
                if a.detach:
                    out.say(rid)
                    out.err(out.dim("running on the server; follow it with: bb runs watch " + rid))
                    return EXIT_OK
                break
    except BBError as e:
        if getattr(e, "status", 0) == 409 and (e.body or {}).get("run"):
            raise BBError("a goal is already running (%s): bb runs watch %s, or bb agents stop" % (e.body["run"], e.body["run"]))
        raise
    if not rid:
        raise BBError("the server did not start the goal")
    return follow(srv, rid, GenericView(out), out)


def cmd_jobs(a, out):
    srv = connect(out=out)
    if a.action == "ls":
        d = srv.get("/api/jobs")
        if getattr(a, "json", False):
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        running = d.get("running") or {}
        rows = [[j["id"], j["name"][:36], j["kind"], j.get("schedule_text") or "",
                 "running" if j["id"] in running else ("on" if j.get("enabled", True) else "paused"),
                 ("ok" if (j.get("last") or {}).get("ok") else "failed") if j.get("last") else "never"]
                for j in d.get("jobs") or []]
        out.say(table(rows, ["job", "name", "kind", "schedule", "state", "last"]) if rows else "no jobs yet")
        return EXIT_OK
    if not a.id:
        raise BBError("bb jobs run JOB", EXIT_USAGE)
    r = srv.post("/api/jobs", {"action": "run_now", "id": a.id})
    return follow(srv, r["run"], GenericView(out), out)


def cmd_run(a, out):
    """bb run WORKFLOW -p key=value: a chat workflow runs as a turn with bb's
    tools in the workflow's folder (or here); an agents workflow as a goal."""
    srv = connect(out=out)
    params = {}
    for kv in a.param or []:
        k, sep, v = kv.partition("=")
        if not sep:
            raise BBError("-p takes KEY=VALUE, not %r" % kv, EXIT_USAGE)
        params[k.strip()] = v
    wfs = srv.get("/api/workflows").get("workflows") or {}
    wf = wfs.get(a.workflow)
    if wf is None:
        raise BBError("no workflow named %r%s" % (a.workflow, " (there are: %s)" % ", ".join(sorted(wfs)) if wfs else
                                                   "; make one in the app (Workflows)"), EXIT_USAGE)
    body = {"params": params}
    if a.project:
        body["project"] = a.project
    view = GenericView(out)
    if wf.get("kind") != "agents":
        folder = os.path.expanduser(wf.get("folder") or "") or os.getcwd()
        if not os.path.isdir(folder):
            raise BBError("the workflow's folder %s does not exist here" % folder, EXIT_USAGE)
        import workspace
        ws = workspace.Workspace(folder)
        body.update(client_tools=ws.defs(), interactive=can_prompt(), cwd=folder)
        if a.yes:
            body["yes"] = True
        if a.session:
            body["session"] = a.session
        view = GenericView(out, srv=srv, ws=ws, yes=a.yes)
    try:
        r = srv.post("/api/workflows/%s/run" % urllib.parse.quote(a.workflow), body)
    except BBError as e:
        if getattr(e, "status", 0) == 409 and (e.body or {}).get("run"):
            raise BBError("%s: bb runs watch %s" % (e, e.body["run"]))
        raise
    view.rid = r["run"]
    if a.detach:
        out.say(r["run"])
        return EXIT_OK
    return follow(srv, r["run"], view, out)


def cmd_workflows(a, out):
    srv = connect(out=out)
    wfs = srv.get("/api/workflows").get("workflows") or {}
    if not wfs:
        out.say("no workflows yet: make one in the app (Workflows), then: bb run NAME -p key=value")
        return EXIT_OK
    rows = [[n, w.get("kind"), w.get("profile") or "", " ".join("%s=" % p["name"] for p in w.get("params") or []),
             (w.get("description") or "")[:50]] for n, w in sorted(wfs.items())]
    out.say(table(rows, ["workflow", "kind", "profile", "takes", ""]))
    return EXIT_OK


def project_here(srv, named=None):
    """The project bb works in: the one named, else the one this folder is in."""
    try:
        ps = srv.get("/api/projects").get("projects") or []
    except BBError:
        return None
    if named:
        hit = [p for p in ps if p["id"] == named or (p.get("name") or "").lower() == str(named).lower()]
        if not hit:
            raise BBError("no project named %r (bb projects lists them)" % named, EXIT_USAGE)
        return hit[0]
    here, best = os.path.realpath(os.getcwd()), None
    for p in ps:
        root = os.path.realpath(os.path.expanduser(p["folder"])) if p.get("folder") else None
        if root and (here == root or here.startswith(root.rstrip(os.sep) + os.sep)):
            if best is None or len(root) > len(best[1]):
                best = (p, root)
    return best[0] if best else None


def cmd_projects(a, out):
    srv = connect(out=out)
    ps = srv.get("/api/projects").get("projects") or []
    if not ps:
        out.say("no projects yet: make one in the app (Projects); bb then joins it in its folder")
        return EXIT_OK
    here = project_here(srv)
    rows = [[("* " if here and p["id"] == here["id"] else "  ") + p["name"], p.get("folder") or "", p.get("profile") or "",
             p.get("chats") or 0, ", ".join(p.get("workflows") or [])[:40]] for p in ps]
    out.say(table(rows, ["project", "folder", "profile", "chats", "workflows"]))
    if here:
        out.err(out.dim("* the project this folder is in: bb works in it here"))
    return EXIT_OK


def rack_frames(srv, path, body, out, progress=False):
    """A rack run streamed in this request, its lines as they come (on
    stderr when they are progress, not output). Returns (exit code, every
    object seen)."""
    code, seen, rid = EXIT_FAILED, [], None
    try:
        for f in srv.stream("POST", path, body):
            try:
                o = json.loads(f["data"])
            except ValueError:
                continue
            seen.append(o)
            if o.get("run"):
                rid = o["run"]
            elif o.get("line") is not None:
                out.err(out.dim(o["line"])) if progress else out.say(o["line"])
            elif o.get("error"):
                out.err(out.bad("error: " + o["error"]))
            elif o.get("phase") == "start":
                out.err(out.dim("%s on %s" % (o.get("cmd"), o.get("rack") or o.get("host"))))
            elif o.get("phase") == "done":
                code = EXIT_OK if o.get("exit") == 0 else EXIT_FAILED
                break
    except KeyboardInterrupt:
        if rid and body.get("action") in ("up", "down", "install", "update"):
            out.err(out.warn("\nit goes on on the server: bb runs watch %s (bb runs stop %s to stop it)" % (rid, rid)))
        return EXIT_CANCELLED, seen
    return code, seen


def cmd_racks(a, out):
    srv = connect(out=out)
    rs = srv.get("/api/racks").get("racks") or []
    if not rs:
        out.say("no rack yet: bb pair you@host (or Add a rack, in the app's Recipes)")
        return EXIT_OK
    rows = [[r["name"], r["ssh"], "this app's key" if r["paired"] else "your ssh, " + (r.get("dir") or "~/dgx/dgx-spark-serve"),
             r.get("platform") or "", r.get("gateway") or "", r.get("monitor") or ""] for r in rs]
    out.say(table(rows, ["rack", "ssh", "reached with", "platform", "gateway", "monitor"]))
    return EXIT_OK


def cmd_open(a, out):
    """The app in a browser: the server's one-time link (two minutes, once) sets
    its token as the tab's cookie; the API answers nothing without it."""
    srv = connect(out=out)
    url = srv.post("/api/handoff", {}).get("url") or ""
    if not url:
        raise BBError("this server gives no link (an older version: open the app's window)", EXIT_FAILED)
    if a.print:
        out.say(url)
        return EXIT_OK
    import webbrowser
    if not webbrowser.open(url):
        out.say(url)
    else:
        out.say("opened ByteBunker in your browser")
    return EXIT_OK


def cmd_pair(a, out):
    """bb pair user@host: Add a rack, from here. The machine is asked once
    with your ssh; dgx-serve there adds this app's key (rack only), and the
    engine and the monitor it reports are added when they answer from here."""
    srv = connect(out=out)
    code, seen = rack_frames(srv, "/api/racks", {"action": "pair", "target": a.target}, out, progress=True)
    if any("dgx-serve is not on " in (o.get("error") or "") for o in seen):
        out.err(out.dim("bb deploy install --rack %s installs it there with your ssh, then pairs" % a.target))
    return save_found(srv, a, out, code, seen, a.target)


def save_found(srv, a, out, code, seen, target):
    """After a pairing run: keep what it found (or say the one thing to do)."""
    need = next((o["needs_key"] for o in seen if o.get("needs_key")), None)
    if need:
        out.err(out.warn("your ssh to %s wants a password, so ByteBunker cannot sign in by itself. On %s, run this "
                         "once (it adds this app's key, allowed to run rack and nothing else), then bb pair %s again:"
                         % (target, target, target)))
        out.say(need["command"])
        return EXIT_FAILED
    found = next((o["found"] for o in seen if o.get("found")), None)
    if not found:
        return code if code != EXIT_OK else EXIT_FAILED
    e, m, s = found["engine"], found["monitor"], found["engine"].get("serving") or {}
    out.err("%s · %s · dgx-serve %s" % (found["name"], found["platform"], found["rack_version"]))
    out.err("  engine   " + (e["url"] + ("  serving " + (s.get("recipe") or s.get("model") or "") if s else "  nothing serving yet")
                             if e["url"] else "not reachable from here (tried %s)" % ", ".join(found.get("tried") or [])))
    out.err("  monitor  " + (m["url"] or ("running, but not reachable from here" if m["running"]
                                          else "not running (on the rack: rack monitor up)")))
    r = srv.post("/api/racks", {"action": "save", "pairing": found["pairing"],
                                "gateway": not getattr(a, "no_gateway", False),
                                "monitor": not getattr(a, "no_monitor", False)})["rack"]
    added = [x for x in ("gateway " + r["gateway"] if r.get("gateway") else "",
                         "monitor " + r["monitor"] if r.get("monitor") else "") if x]
    out.say("paired %s%s" % (r["name"], (": " + ", ".join(added)) if added else ""))
    return EXIT_OK


def cmd_deploy(a, out):
    """bb deploy ls|status|up|down|logs|install|update: what a machine serves,
    from here (this computer when no rack is added, or with --rack local).
    update: the dgx-serve this app carries, over the one the machine has."""
    srv = connect(out=out)
    if a.action == "update":
        name = a.rack or ""
        if not a.yes:
            d = srv.get("/api/rack" + ("?rack=" + urllib.parse.quote(a.rack) if a.rack else ""))
            if d.get("local") and d.get("installed") is False:
                raise BBError("dgx-serve is not on this computer yet: bb deploy install")
            if not d.get("ok"):
                raise BBError(d.get("error") or "could not ask %s" % (a.rack or "this computer"))
            name, ds = d.get("name") or (a.rack or "local"), d.get("dgx_serve") or {}
            where = "this computer" if d.get("local") else name
            if ds.get("state") == "none":
                raise BBError("this ByteBunker carries no copy of dgx-serve")
            if ds.get("state") in ("newer", "checkout"):
                raise BBError("dgx-serve on %s is %s" % (where, ds.get("note") or ds["state"]))
            if ds.get("state") == "same" and not a.again:
                raise BBError("dgx-serve on %s is already the one this app carries (%s); "
                              "to put it there again, say so: bb deploy update --again" % (where, ds.get("here") or "current"))
            what = "dgx-serve on %s%s becomes %s; what it serves keeps running" % (
                where, " (%s)" % ds["there"] if ds.get("there") else "", ds.get("here") or "the copy this app carries")
            if ds.get("state") == "unknown":
                what += ". It does not say which commit it is, so this app cannot tell whether it is older or newer"
            if not can_prompt():
                out.err(out.warn(what + ". Rerun with --yes to go ahead."))
                return EXIT_APPROVAL
            if not (ask_user(out, out.warn(what + ". Go ahead? [y/N] ")) or "").lower().startswith("y"):
                return EXIT_CANCELLED
        code, seen = rack_frames(srv, "/api/racks", {"action": "update", "name": name, "again": bool(a.again)}, out, progress=True)
        done = next((o["updated"] for o in seen if o.get("updated")), None)
        if done:
            out.say("dgx-serve on %s is now %s" % ("this computer" if done["rack"] == "local" else done["rack"], done["to"]))
        return code
    if a.action == "install":
        target = a.rack or "local"
        code, seen = rack_frames(srv, "/api/racks", {"action": "install", "target": target}, out, progress=True)
        if target == "local":
            if code == EXIT_OK:
                out.say("dgx-serve is on this computer: bb deploy ls, then bb deploy up <recipe>")
            return code
        return save_found(srv, a, out, code, seen, target)
    if a.action == "ls":
        d = srv.get("/api/rack" + ("?rack=" + urllib.parse.quote(a.rack) if a.rack else ""))
        if d.get("local") and d.get("installed") is False:
            raise BBError("dgx-serve is not on this computer yet: bb deploy install (or bb pair you@host for another machine)")
        if not d.get("ok"):
            raise BBError(d.get("error") or "the rack did not answer")
        rows = [[("* " if r["name"] == d.get("serving") else "  ") + r["name"], r.get("mode") or "", r.get("model") or "",
                 ", ".join(r.get("platforms") or [])] for r in d.get("recipes") or []]
        out.say(table(rows, ["recipe", "mode", "model", "platforms"]) if rows else "no recipes on " + d["name"])
        out.err(out.dim("%s (%s): %s" % ("this computer" if d.get("local") else d["name"], d["host"],
                                          "* serving now" if d.get("serving") else "nothing serving")))
        return EXIT_OK
    if a.action == "up" and not a.recipe:
        raise BBError("bb deploy up RECIPE (bb deploy ls lists them)", EXIT_USAGE)
    if a.action in ("up", "down") and not a.yes:
        name = a.rack or ((srv.get("/api/racks").get("racks") or [{}])[0].get("name") or "this computer")
        name = "this computer" if name == "local" else name
        what = ("rack up %s on %s: whatever it serves now stops" % (a.recipe, name) if a.action == "up"
                else "rack down on %s: serving stops on every node" % name)
        if not can_prompt():
            out.err(out.warn(what + ". Rerun with --yes to go ahead."))
            return EXIT_APPROVAL
        if not (ask_user(out, out.warn(what + ". Go ahead? [y/N] ")) or "").lower().startswith("y"):
            return EXIT_CANCELLED
    code, _ = rack_frames(srv, "/api/rack", {"action": a.action, "recipe": a.recipe or "", "rack": a.rack or None}, out)
    return code


def cmd_profiles(a, out):
    srv = connect(out=out)
    d = srv.get("/api/profiles")
    if getattr(a, "json", False):
        out.say(json.dumps(d, ensure_ascii=False, indent=2))
        return EXIT_OK
    rows = [[("* " if n == d.get("default") else "  ") + n, p.get("effort") or "", (p.get("params") or {}).get("max_tokens") or "",
             p.get("description") or ""] for n, p in d["profiles"].items()]
    out.say(table(rows, ["profile", "effort", "max tokens", ""]))
    return EXIT_OK


class EvalView(GenericView):
    def event(self, e):
        if e.get("topic") == "output":
            t, d = e.get("type"), e.get("data") or {}
            if t == "asking":
                self.out.status("asking %d/%d (%s)…" % ((d.get("index") or 0) + 1, d.get("total") or 0, d.get("id") or ""))
                return
            if t == "scored":
                mark = "✓" if d.get("ok") else ("✗" if d.get("ok") is False else "!")
                self.out.err("%s %s (%s)  score: %s" % (
                    mark, d.get("id") or "", d.get("why") or "",
                    ("%.1f%%" % (d["score"] * 100)) if isinstance(d.get("score"), (int, float)) else "—"))
                return
        super().event(e)


def cmd_evals(a, out):
    srv = connect(out=out)
    act = a.action or "ls"
    if act in ("ls", "sets"):
        d = srv.get("/api/evals")
        if getattr(a, "json", False):
            out.say(json.dumps(d.get("sets") if act == "sets" else d, ensure_ascii=False, indent=2))
            return EXIT_OK
        set_rows = [[s["id"], s.get("name") or s["id"], s.get("n") or 0, ", ".join(s.get("scorers") or []),
                     "built-in" if s.get("builtin") else "yours"] for s in d.get("sets") or []]
        if set_rows:
            out.say(table(set_rows, ["set", "name", "tests", "scorers", "source"]))
        if act == "sets":
            return EXIT_OK
        runs = d.get("runs") or []
        if runs:
            out.say()
            rrows = [[r["id"], r.get("set") or "", r.get("model") or "", r.get("state") or "",
                      ("%.1f%%" % (r["score"] * 100)) if isinstance(r.get("score"), (int, float)) else "—",
                      "%s/%s" % ((r.get("passed") or 0) + (r.get("failed") or 0), r.get("total") or 0)]
                     for r in runs[:max(1, a.n or 20)]]
            out.say(table(rrows, ["run", "set", "model", "state", "score", "scored"]))
        elif not set_rows:
            out.say("no eval sets or runs yet")
        return EXIT_OK
    if act == "show":
        if not a.target:
            raise BBError("bb evals show RUN_ID", EXIT_USAGE)
        d = srv.get("/api/evals/run?id=" + urllib.parse.quote(a.target))
        if getattr(a, "json", False):
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        run = d.get("run") or {}
        score_str = ("%.1f%%" % (run["score"] * 100)) if isinstance(run.get("score"), (int, float)) else "—"
        out.say("%s · %s on %s · %s · score %s (%d passed, %d failed, %d errors)" % (
            run.get("id"), run.get("set_name") or run.get("set"), run.get("model"), run.get("state"),
            score_str, run.get("passed") or 0, run.get("failed") or 0, run.get("errors") or 0))
        bad = [r for r in (d.get("results") or []) if not r.get("ok")]
        if bad:
            out.say()
            out.say(table([[r["id"], r.get("why") or "", (r.get("note") or r.get("answer") or "")[:70]] for r in bad[:25]],
                          ["test", "verdict", "detail"]))
        return EXIT_OK
    if act == "compare":
        if not a.target or not a.other:
            raise BBError("bb evals compare RUN_A RUN_B", EXIT_USAGE)
        d = srv.get("/api/evals/compare?a=%s&b=%s" % (urllib.parse.quote(a.target), urllib.parse.quote(a.other)))
        if getattr(a, "json", False):
            out.say(json.dumps(d, ensure_ascii=False, indent=2))
            return EXIT_OK
        ra, rb = d.get("a") or {}, d.get("b") or {}
        out.say("A: %s (%s)  score %s" % (ra.get("id"), ra.get("model"),
                                           "%.1f%%" % (ra["score"] * 100) if isinstance(ra.get("score"), (int, float)) else "—"))
        out.say("B: %s (%s)  score %s" % (rb.get("id"), rb.get("model"),
                                           "%.1f%%" % (rb["score"] * 100) if isinstance(rb.get("score"), (int, float)) else "—"))
        out.say("both passed: %d · only A: %d · only B: %d · both failed: %d" % (
            d.get("both_pass") or 0, d.get("only_a") or 0, d.get("only_b") or 0, d.get("both_fail") or 0))
        return EXIT_OK
    if act == "run":
        if not a.target:
            raise BBError("bb evals run SET [-m MODEL] [-n LIMIT] [-c CONCURRENCY] [--temp T]", EXIT_USAGE)
        model = a.model
        if not model:
            ms = srv.get("/api/models")
            model = ms.get("last_used") or ((ms.get("data") or [{}])[0].get("id") or "")
        if not model:
            raise BBError("choose a model with -m MODEL (no live model found)", EXIT_USAGE)
        body = {"action": "run", "set": a.target, "models": [model], "concurrency": max(1, a.concurrency or 1)}
        if a.n:
            body["limit"] = a.n
        if a.temp is not None:
            body["temperature"] = a.temp
        if a.profile:
            body["profile"] = a.profile
        if a.judge:
            body["judge"] = a.judge
        started = srv.post("/api/evals", body)
        first = (started.get("runs") or [{}])[0]
        eval_id, run_id = first.get("id"), first.get("run")
        if a.detach:
            if getattr(a, "json", False):
                out.say(json.dumps(first, ensure_ascii=False))
            else:
                out.say(eval_id or run_id or "")
            return EXIT_OK
        code = follow(srv, run_id, EvalView(out), out)
        final = srv.get("/api/evals/run?id=" + urllib.parse.quote(eval_id))
        if getattr(a, "json", False):
            out.say(json.dumps(final.get("run") or final, ensure_ascii=False, indent=2))
        else:
            run_rec = final.get("run") or {}
            sc = ("%.1f%%" % (run_rec["score"] * 100)) if isinstance(run_rec.get("score"), (int, float)) else "—"
            out.say("%s: %s (%d passed, %d failed, %d errors)" % (
                eval_id, sc, run_rec.get("passed") or 0, run_rec.get("failed") or 0, run_rec.get("errors") or 0))
        return code
    raise BBError("bb evals [ls|sets|run|show|compare]", EXIT_USAGE)


def cmd_traces(a, out):
    srv = connect(out=out)
    q = {"limit": str(max(1, a.n or 30))}
    if a.kind:
        q["kind"] = a.kind
    if a.errors:
        q["state"] = "error"
    if a.slow:
        q["slow_ms"] = "30000"
    if a.model:
        q["model"] = a.model
    if a.session:
        q["session"] = a.session
    if a.q:
        q["q"] = a.q
    if a.day:
        q["day"] = a.day
    d = srv.get("/api/traces/spans?" + urllib.parse.urlencode(q))
    if getattr(a, "json", False):
        out.say(json.dumps(d, ensure_ascii=False, indent=2))
        return EXIT_OK
    spans = d.get("spans") or []
    rows = [[_when(s.get("ts")), s.get("kind") or "", s.get("state") or "",
             (s.get("model") or s.get("name") or "")[:34],
             "%d ms" % (s.get("ms") or 0),
             (s.get("error") or s.get("preview") or "")[:52].replace("\n", " ")] for s in spans]
    out.say(table(rows, ["when", "kind", "state", "model / tool", "time", "summary"]) if rows else "no matching trace spans")
    return EXIT_OK


def cmd_health(a, out):
    srv = connect(out=out)
    d = srv.get("/api/health?window=%d" % max(60, a.window or 3600))
    if getattr(a, "json", False):
        out.say(json.dumps(d, ensure_ascii=False, indent=2))
        return EXIT_OK
    firing = (d.get("alerts") or {}).get("firing") or []
    if firing:
        out.say(out.bad("firing alerts (%d):" % len(firing)))
        for al in firing:
            out.say("  ! %s on %s: %s" % (al.get("rule"), al.get("target") or "rack", al.get("text") or ""))
    else:
        out.say(out.good("✓ no alerts firing"))
    if a.alerts:
        return EXIT_FAILED if firing else EXIT_OK
    # the API sends each machine's readings as a chart's points ("last" is when the last sample was
    # taken, not the sample): the newest point that holds a value is how the machine is now
    newest = lambda col: next((v for v in reversed(col or []) if v is not None), None)
    nodes = d.get("nodes") or []
    if nodes:
        out.say()
        rows = []
        for n in nodes:
            name = n.get("node") or n.get("id") or ""
            gpu = newest(n.get("gpu"))
            serving = sorted({m for e in d.get("engines") or [] if e.get("node") == name for m in e.get("models") or []})
            rows.append([name, "down" if newest(n.get("ok")) is False else "ok",
                         "%s%%" % gpu if gpu is not None else "—", ", ".join(serving)])
        out.say(table(rows, ["node", "state", "gpu", "serving"]))
    return EXIT_FAILED if firing else EXIT_OK


def cmd_update(a, out):
    srv = connect(out=out)
    info = srv.get("/api/update/check")
    as_json = getattr(a, "json", False)
    if as_json and not a.apply:
        out.say(json.dumps(info, ensure_ascii=False, indent=2))
        return EXIT_OK
    if not info.get("newer"):
        if as_json:
            out.say(json.dumps({"ok": True, "updated": False, "current": info.get("current"), "latest": info.get("latest")},
                               ensure_ascii=False))
        else:
            out.say("ByteBunker %s is up to date." % (info.get("current") or VERSION))
        return EXIT_OK
    # with --json stdout is the one answer at the end: what a person reads on the way goes to stderr
    (out.err if as_json else out.say)("New version available: %s -> %s" % (info.get("current"), info.get("latest")))
    if not a.apply:
        if info.get("can_update"):
            out.err(out.dim("run `bb update --apply` to download, verify, and install it"))
        elif info.get("page"):
            out.say("release page: " + info["page"])
        return EXIT_OK
    if not info.get("can_update"):
        raise BBError(info.get("why_not") or "self-update is only supported for packaged installs; git pull for a checkout")
    if not a.yes:
        what = "ByteBunker %s becomes %s: the app closes and opens again, and what is running in it stops" % (
            info.get("current"), info.get("latest"))
        if not can_prompt():
            out.err(out.warn(what + ". Rerun with --yes to go ahead."))
            return EXIT_APPROVAL
        if not (ask_user(out, out.warn(what + ". Go ahead? [y/N] ")) or "").lower().startswith("y"):
            return EXIT_CANCELLED
    # the update's own frames: its phases, then "ready" when the new version is in place to be swapped in.
    # (It ends with no exit code, so it is not read as a rack run is.)
    rid, ready, error, shown = None, None, None, set()
    words = {"download": "downloading %s" % (info.get("latest") or "it"),
             "verify": "checking it against the checksum its release publishes",
             "unpack": "unpacking it, and checking what it says it is"}
    try:
        for f in srv.stream("POST", "/api/update/apply", {}):
            try:
                o = json.loads(f["data"])
            except ValueError:
                continue
            phase = o.get("phase")
            if o.get("run"):
                rid = o["run"]
            elif o.get("error"):
                if o["error"] != error:               # the run's end repeats what the work already said
                    out.err(out.bad("error: " + o["error"]))
                error = o["error"]
            elif phase == "done":
                break
            elif phase == "ready":
                ready = o.get("version") or info.get("latest")
                out.err(out.dim("ready: ByteBunker closes now, and opens again as %s" % ready))
            elif phase in words:
                if phase not in shown:
                    shown.add(phase)
                    out.err(out.dim(words[phase]))
                if phase == "download" and o.get("total"):
                    out.status("downloaded %.0f of %.0f MB" % ((o.get("got") or 0) / 1e6, o["total"] / 1e6))
    except KeyboardInterrupt:
        out.err(out.warn("\nthe update goes on in the app%s" % (
            ": bb runs watch %s (bb runs stop %s stops it while it downloads)" % (rid, rid) if rid else "")))
        return EXIT_CANCELLED
    ok = bool(ready) and not error
    if as_json:
        out.say(json.dumps({"ok": ok, "updated": ok, "current": info.get("current"), "latest": info.get("latest"),
                            "error": error}, ensure_ascii=False))
    elif ok:
        out.say("updated: ByteBunker opens again as %s" % ready)
    return EXIT_OK if ok else EXIT_FAILED


def cmd_completion(a, out):
    shell = (a.shell or "bash").lower()
    top = sorted({c["cli"].split()[0] for c in cmdtable.cli_commands()} | {"help"})
    words = " ".join(top)
    if shell == "bash":
        out.say(
            "_bb_complete() {\n"
            "  local cur prev\n"
            "  cur=\"${COMP_WORDS[COMP_CWORD]}\"\n"
            "  prev=\"${COMP_WORDS[COMP_CWORD-1]}\"\n"
            "  if [[ ${COMP_CWORD} -eq 1 ]]; then\n"
            "    COMPREPLY=( $(compgen -W \"%s\" -- \"${cur}\") )\n"
            "    return 0\n"
            "  fi\n"
            "  case \"${prev}\" in\n"
            "    evals) COMPREPLY=( $(compgen -W \"ls sets run show compare\" -- \"${cur}\") ) ;;\n"
            "    sessions) COMPREPLY=( $(compgen -W \"ls show\" -- \"${cur}\") ) ;;\n"
            "    runs) COMPREPLY=( $(compgen -W \"ls watch stop\" -- \"${cur}\") ) ;;\n"
            "    deploy) COMPREPLY=( $(compgen -W \"ls status up down logs install update\" -- \"${cur}\") ) ;;\n"
            "    agents) COMPREPLY=( $(compgen -W \"ls new show ask memory rules inbox rm on off runs stop router channels\" -- \"${cur}\") ) ;;\n"
            "    completion) COMPREPLY=( $(compgen -W \"bash zsh fish\" -- \"${cur}\") ) ;;\n"
            "  esac\n"
            "}\n"
            "complete -F _bb_complete bb" % words
        )
        return EXIT_OK
    if shell == "zsh":
        out.say(
            "#compdef bb\n"
            "_bb() {\n"
            "  local -a subcmds\n"
            "  subcmds=(%s)\n"
            "  if (( CURRENT == 2 )); then\n"
            "    _describe 'bb command' subcmds\n"
            "    return\n"
            "  fi\n"
            "  case \"${words[2]}\" in\n"
            "    evals) _values 'action' ls sets run show compare ;;\n"
            "    sessions) _values 'action' ls show ;;\n"
            "    runs) _values 'action' ls watch stop ;;\n"
            "    deploy) _values 'action' ls status up down logs install update ;;\n"
            "    agents) _values 'action' ls new show ask memory rules inbox rm on off runs stop router channels ;;\n"
            "    completion) _values 'shell' bash zsh fish ;;\n"
            "  esac\n"
            "}\n"
            "compdef _bb bb" % words
        )
        return EXIT_OK
    if shell == "fish":
        lines = ["complete -c bb -f"]
        for c in cmdtable.cli_commands():
            head = c["cli"].split()[0]
            if " " not in c["cli"]:
                lines.append("complete -c bb -n '__fish_use_subcommand' -a '%s' -d %r" % (head, c["help"]))
        for head in sorted(set(top) - {c["cli"] for c in cmdtable.cli_commands() if " " not in c["cli"]}):
            lines.append("complete -c bb -n '__fish_use_subcommand' -a '%s'" % head)
        out.say("\n".join(lines))
        return EXIT_OK
    raise BBError("supported shells: bash, zsh, fish", EXIT_USAGE)


def cmd_doctor(a, out):
    """What is reachable, and the one thing to do when something is not."""
    data = paths.data_dir()
    info = instancemod.find(data)
    ok = True

    def line(good, what, fix=""):
        out.say(("%s %s" % (out.good("✓") if good else out.bad("✗"), what)) + (out.dim("  → " + fix) if fix and not good else ""))

    line(bool(info), "server for %s%s" % (data, " (pid %s, port %s)" % (info["pid"], info["port"]) if info else ""),
         "start the app, or: bb serve")
    if not info:
        return EXIT_NO_SERVER
    srv = Server(info)
    hello = srv.get("/api/hello")
    line(True, "ByteBunker %s" % hello.get("version"))
    gws = srv.get("/api/gateways").get("gateways") or []
    up = [g for g in gws if g.get("ok")]
    line(bool(up), "gateways: %d of %d answer" % (len(up), len(gws)),
         "add a model server on the Gateways screen" if not gws else "check the ones that do not: bb gateways")
    ok = ok and bool(up)
    models = srv.get("/api/models").get("data") or []
    line(bool(models), "models: %d" % len(models), "a gateway that answers but lists nothing serves no model yet")
    mons = srv.get("/api/monitors").get("monitors") or []
    line(True, "rack monitors: %d" % len(mons))
    cfg = srv.get("/api/config")
    for w in cfg.get("warnings") or []:
        line(False, w)
    return EXIT_OK if ok else EXIT_FAILED


def cmd_serve(a, out):
    cmd = server_command()
    if os.name == "nt":
        return subprocess.call(cmd)
    os.execv(cmd[0], cmd)


def cmd_help(a, out):
    out.say(__doc__.split("\n\n")[0])
    out.say()
    out.say(table([["bb " + c["cli"], c["args"], c["help"]] for c in cmdtable.cli_commands()], ["command", "arguments", ""]))
    out.say()
    out.say("In a chat: " + " ".join(c["slash"] for c in cmdtable.slash_commands()))
    return EXIT_OK


# ---------------------------------------------------------------------- main --
def parser():
    p = argparse.ArgumentParser(prog="bb", description="ByteBunker in a terminal.", add_help=True)
    p.add_argument("--version", action="version", version="bb (ByteBunker) " + VERSION)
    sub = p.add_subparsers(dest="cmd")
    p.commands = sub.choices

    def turn_opts(sp):
        sp.add_argument("-m", "--model")
        sp.add_argument("-e", "--effort", choices=EFFORTS)
        sp.add_argument("-p", "--profile")
        sp.add_argument("-s", "--session", help="continue this session")
        sp.add_argument("--system", help="system prompt for this turn")
        sp.add_argument("-P", "--project", help="a project by name (default: the one this folder is in)")
        acc = sp.add_mutually_exclusive_group()
        acc.add_argument("--web", dest="access", action="store_const", const="web",
                         help="this folder's commands may use the network (still sandboxed)")
        acc.add_argument("--full-access", dest="access", action="store_const", const="full",
                         help="no sandbox for this chat's commands: they run as you, with everything")
    a = sub.add_parser("ask", help="one question")
    a.add_argument("text", nargs="*")
    turn_opts(a)
    a.add_argument("-a", "--attach", action="append", metavar="FILE")
    a.add_argument("--name", help="a name for piped input when it is attached")
    a.add_argument("--json", action="store_true", help="print the answer as JSON")
    a.add_argument("-q", "--quiet", action="store_true", help="only the answer")
    a.add_argument("--no-thinking", action="store_true")
    a.add_argument("--no-tools", action="store_true")
    a.add_argument("--max-tokens", type=max_tokens_arg, metavar="N|auto",
                   help="longest answer in tokens; auto (the default) lets the model use what its window has left")
    a.add_argument("--yes", action="store_true", help="allow tool calls that would ask")
    a.add_argument("--no-workspace", action="store_true", help="no tools in this folder (server tools only)")
    c = sub.add_parser("chat", help="chat in this terminal")
    c.add_argument("session", nargs="?")
    turn_opts(c)
    c.add_argument("--yes", action="store_true", help="allow tool calls that would ask")
    c.add_argument("--no-workspace", action="store_true", help="no tools in this folder (server tools only)")
    s = sub.add_parser("sessions")
    s.add_argument("action", choices=("ls", "show"), nargs="?", default="ls")
    s.add_argument("id", nargs="?")
    s.add_argument("-n", type=int, default=20)
    s.add_argument("--json", action="store_true")
    for name in ("models", "gateways", "monitors", "cluster", "usage", "skills", "mcp"):
        lp = sub.add_parser(name)
        lp.add_argument("--json", action="store_true")
    ev = sub.add_parser("evals", help="test sets and benchmark runs")
    ev.add_argument("action", choices=("ls", "sets", "run", "show", "compare"), nargs="?", default="ls")
    ev.add_argument("target", nargs="?")
    ev.add_argument("other", nargs="?")
    ev.add_argument("-m", "--model")
    ev.add_argument("-n", type=int, default=0, help="limit number of tests or runs")
    ev.add_argument("-c", "--concurrency", type=int, default=1, help="parallel test workers (1..16)")
    ev.add_argument("--temp", type=temp_arg, default=None, help="override sampling temperature (e.g. 0)")
    ev.add_argument("-p", "--profile")
    ev.add_argument("--judge", help="judge model for rubric sets")
    ev.add_argument("--detach", action="store_true")
    ev.add_argument("--json", action="store_true")
    tr = sub.add_parser("traces", help="recent LLM and tool spans")
    tr.add_argument("-n", type=int, default=30)
    tr.add_argument("-k", "--kind", choices=("llm", "tool"))
    tr.add_argument("--errors", action="store_true")
    tr.add_argument("--slow", action="store_true")
    tr.add_argument("-m", "--model")
    tr.add_argument("-s", "--session")
    tr.add_argument("-q", help="text search")
    tr.add_argument("--day", help="YYYY-MM-DD")
    tr.add_argument("--json", action="store_true")
    hl = sub.add_parser("health", help="engine and machine health and alerts")
    hl.add_argument("-w", "--window", type=int, default=3600)
    hl.add_argument("--alerts", action="store_true", help="only check firing alerts (exits 1 if any fire)")
    hl.add_argument("--json", action="store_true")
    au = sub.add_parser("audit", help="who changed what, and when")
    au.add_argument("action", choices=("ls", "verify"), nargs="?", default="ls")
    au.add_argument("-c", "--category", choices=("access", "settings", "tools", "serving", "agents", "runs", "data"))
    au.add_argument("-q", help="only entries containing this text")
    au.add_argument("-n", type=int, default=40)
    au.add_argument("--json", action="store_true")
    r = sub.add_parser("runs")
    r.add_argument("action", choices=("ls", "watch", "stop"), nargs="?", default="ls")
    r.add_argument("id", nargs="?")
    r.add_argument("-k", "--kind")
    r.add_argument("--json", action="store_true")
    ag = sub.add_parser("agents", help="your agents (ls, new, show, ask, memory, rules, inbox), or a goal for the court")
    ag.add_argument("goal", nargs="*", help='a verb and its words, or "a goal" for the court')
    ag.add_argument("--detach", action="store_true", help="start it and return; it runs on the server")
    ag.add_argument("-P", "--project", help="a project by name (default: the one this folder is in)")
    ag.add_argument("--purpose", help="new: what the agent is for")
    ag.add_argument("--name", help="new: its display name; memory add: the fact's name")
    ag.add_argument("--cron", help='new: wake on a schedule, e.g. "0 7 * * 1-5"')
    ag.add_argument("--every", type=int, metavar="MIN", help="new: wake every N minutes")
    ag.add_argument("--prompt", help="new: what to do on each scheduled wake")
    ag.add_argument("--channel", action="append", metavar="KIND:WHERE", help="new: telegram:CHAT_ID or mail:you@example.com")
    shp = ag.add_mutually_exclusive_group()
    shp.add_argument("--goal", dest="shape", action="store_const", const="goal", help="ask: hand it to the court")
    shp.add_argument("--chat", dest="shape", action="store_const", const="chat", help="ask: answer it in one turn")
    ag.add_argument("--type", choices=("user", "project", "feedback", "reference"), help="memory add: the fact's type")
    ag.add_argument("--source", help="memory add: where the fact came from")
    ag.add_argument("--json", action="store_true", help="show: the whole record as JSON")
    ag.add_argument("--yes", action="store_true", help="rm: without asking")
    ag.add_argument("-n", type=int, help="inbox: how many")
    j = sub.add_parser("jobs")
    j.add_argument("action", choices=("ls", "run"), nargs="?", default="ls")
    j.add_argument("id", nargs="?")
    j.add_argument("--json", action="store_true")
    w = sub.add_parser("run", help="run a workflow")
    w.add_argument("workflow")
    w.add_argument("-p", "--param", action="append", metavar="KEY=VALUE")
    w.add_argument("-s", "--session", help="run it in this session")
    w.add_argument("--yes", action="store_true", help="allow tool calls that would ask")
    w.add_argument("--detach", action="store_true", help="start it and return its run id")
    w.add_argument("-P", "--project", help="a project by name")
    sub.add_parser("workflows")
    sub.add_parser("projects")
    gi = sub.add_parser("git", help="connect a git host for private repos: ls, connect <url>, disconnect <host>")
    gi.add_argument("action", nargs="?", default="ls", choices=["ls", "connect", "disconnect"])
    gi.add_argument("target", nargs="?", help="a repo URL (connect) or a host (disconnect)")
    pl = sub.add_parser("plugins", help="private skill+MCP bundles from git: ls, add, sync, enable, disable, remove")
    pl.add_argument("action", nargs="?", default="ls",
                    choices=["ls", "add", "sync", "enable", "disable", "remove"])
    pl.add_argument("target", nargs="?", help="a git URL/path (add) or a plugin name")
    pl.add_argument("--name", help="name for an added plugin")
    pl.add_argument("--all", action="store_true", help="sync every git-backed plugin")
    sub.add_parser("racks", help="the racks this app drives")
    pr = sub.add_parser("pair", help="add a rack: pair with it over ssh")
    pr.add_argument("target", help="user@host, or a host from ~/.ssh/config")
    pr.add_argument("--no-gateway", action="store_true", help="do not add its engine as a gateway")
    pr.add_argument("--no-monitor", action="store_true", help="do not add its monitor")
    dp = sub.add_parser("deploy", help="what a machine serves: ls, status, up, down, logs; install or update dgx-serve")
    dp.add_argument("action", choices=("ls", "status", "up", "down", "logs", "install", "update"), nargs="?", default="ls")
    dp.add_argument("recipe", nargs="?")
    dp.add_argument("-r", "--rack", help="which machine: a rack's name, local for this computer (default: the first "
                                         "rack, else this computer); for install, user@host")
    dp.add_argument("--yes", action="store_true", help="up, down and update without asking")
    dp.add_argument("--again", action="store_true", help="update: put this app's copy there even when it is the same one (a repair)")
    prf = sub.add_parser("profiles")
    prf.add_argument("--json", action="store_true")
    sub.add_parser("doctor")
    sub.add_parser("serve")
    op = sub.add_parser("open", help="open the app in your browser with a one-time link")
    op.add_argument("--print", action="store_true", help="print the link instead of opening it")
    up = sub.add_parser("update", help="check for a newer ByteBunker release, or apply an update")
    up.add_argument("--check", action="store_true", help="check only (default)")
    up.add_argument("--apply", action="store_true", help="download, verify, and apply the update")
    up.add_argument("--yes", action="store_true", help="apply without asking")
    up.add_argument("--json", action="store_true")
    cp = sub.add_parser("completion", help="shell tab-completion script")
    cp.add_argument("shell", choices=("bash", "zsh", "fish"), nargs="?", default="bash")
    sub.add_parser("help")
    return p


HANDLERS = {"ask": cmd_ask, "chat": cmd_chat, "sessions": cmd_sessions, "runs": cmd_runs, "agents": cmd_agents,
            "jobs": cmd_jobs, "doctor": cmd_doctor, "serve": cmd_serve, "help": cmd_help, "run": cmd_run,
            "workflows": cmd_workflows, "profiles": cmd_profiles, "projects": cmd_projects, "plugins": cmd_plugins, "git": cmd_git,
            "racks": cmd_racks, "pair": cmd_pair, "deploy": cmd_deploy, "audit": cmd_audit, "open": cmd_open,
            "evals": cmd_evals, "traces": cmd_traces, "health": cmd_health, "update": cmd_update, "completion": cmd_completion,
            "models": cmd_list, "gateways": cmd_list, "monitors": cmd_list, "cluster": cmd_list,
            "usage": cmd_list, "skills": cmd_list, "mcp": cmd_list}


def bare_command(p, argv):
    """Options with no command in front: ask when a question comes with them, else chat."""
    ask = p.commands["ask"]
    takes = {o for act in ask._actions for o in act.option_strings if act.nargs != 0}
    i = 0
    while i < len(argv):
        t = argv[i]
        if t == "--":
            return "ask" if i + 1 < len(argv) else "chat"
        if t.startswith("-") and len(t) > 1:
            i += 2 if t in takes else 1     # -P Billing, --json
            continue
        return "ask"
    return "chat"


def options_first(p, argv):
    """bb agents ask ops --chat "…": a command whose words are free text takes its options anywhere
    among them. argparse wants them before or after, never between, so they are moved to the front.
    What counts as an option is what argparse would count: a token with a space in it is a word."""
    sp = p.commands.get(argv[0])
    if sp is None:
        return argv
    known = {o: act for act in sp._actions for o in act.option_strings}

    def option(t):
        if not t.startswith("-") or len(t) < 2 or " " in t:
            return None, False
        name, eq, _ = t.partition("=")
        if name in known:
            return known[name], bool(eq)
        if t.startswith("--"):
            hits = sorted({id(known[o]) for o in known if o.startswith(name)})      # --pur is --purpose
            return (next(known[o] for o in known if o.startswith(name)), bool(eq)) if len(hits) == 1 else (None, False)
        return (known[t[:2]], True) if t[:2] in known else (None, False)            # -n5

    opts, words, i = [], [], 1
    while i < len(argv):
        t = argv[i]
        if t == "--":
            words += argv[i:]               # everything after it is words, as argparse has it
            break
        act, attached = option(t)
        if act is None:
            words.append(t)
            i += 1
            continue
        n = 1 if attached or act.nargs == 0 else 2
        opts += argv[i:i + n]
        i += n
    return argv[:1] + opts + words


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    out = Out()
    p = parser()
    if not argv:
        argv = ["chat"]
    elif argv[0] not in HANDLERS and not argv[0].startswith("-"):
        argv = ["ask"] + argv               # bb "question" is bb ask "question"
    elif argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version"):
        argv = [bare_command(p, argv)] + argv   # bb -P Billing chats in a project; bb -p Fast "…" asks
    if argv[0] == "agents":
        argv = options_first(p, argv)
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_OK
    if os.name != "nt":
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # bb ask … | head stays quiet
    for stream in (sys.stdout, sys.stderr):
        # a pipe on Windows is cp1252, and a C locale is ASCII: write UTF-8,
        # and never crash on a character the other side cannot show
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    try:
        return HANDLERS[a.cmd](a, out) or EXIT_OK
    except BBError as e:
        out.err(out.bad("bb: " + str(e)))
        return e.code
    except KeyboardInterrupt:
        out.err()
        return EXIT_CANCELLED


if __name__ == "__main__":
    sys.exit(main())
