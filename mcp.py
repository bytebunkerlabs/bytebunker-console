"""Minimal MCP host: stdio JSON-RPC clients, tool discovery, tool calls.

Stdlib only, deliberately small — MCP over stdio is newline-delimited JSON-RPC
2.0, so a full SDK is not needed to list and call tools. What this supports:
initialize -> tools/list -> tools/call, per server, with a per-call timeout.

Servers are declared in config.json:

  "mcp_servers": {
    "fs": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Users/you/rack"],
      "env": {},
      "enabled": true
    }
  }

Tools are exposed to the model as "<server>__<tool>" so two servers can both
have a "read_file" without colliding.

Trust model: an MCP server is a local process with whatever access its args
grant it — the filesystem server can write anywhere under the roots you pass.
Scope those roots deliberately; this host does not sandbox them.
"""
import collections
import json
import subprocess
import threading
import time

SEP = "__"          # server/tool name separator in the flattened tool name
BUILTIN_SCRIPTS = ("mcp_terminal.py", "mcp_jobs.py")
LAUNCHABLE_BUILTINS = BUILTIN_SCRIPTS + ("mcp_cli_wrap.py",)
APP_TOKEN = None    # the app's local token, set by the server once it is published


def extra_path():
    """Install roots a GUI-launched process does not see on its PATH."""
    import os
    import sys
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("APPDATA", ""), "npm"), os.path.join(home, ".local", "bin"),
                r"C:\Program Files\nodejs"]
    return ["/opt/homebrew/bin", "/usr/local/bin", os.path.join(home, ".local", "bin")]
START_TIMEOUT = 25  # server boot + initialize
CALL_TIMEOUT = 120  # one tools/call
RECONNECT_EVERY = 20    # seconds after a failed try to reach a network server again before the next one
RECONNECT_TIMEOUT = 5   # each step of such a try: it runs inside somebody's tool call, so it gives up soon


def jobs_by_hand(command, args, here, path):
    """Whether a command written by hand runs the app's own jobs server, which alone is given the
    app's token: a Python (python3 -u, the py launcher) whose script, the first word after its own
    flags, is the app's mcp_jobs.py; or this app's own binary with --mcp. A command that merely
    names the script (node x.js mcp_jobs.py, uv run mcp_jobs.py, a copy of it elsewhere) does not."""
    import os
    import shutil
    import sys
    name = os.path.basename(str(command or "")).lower()
    name = name[:-4] if name.endswith(".exe") else name
    args = [str(a) for a in args]
    if name.startswith("python") or name == "py":
        rest = args
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        # servers start in the app's folder, so the bare name is the app's copy; a path must lead to it
        return bool(rest) and os.path.realpath(os.path.join(here, rest[0])) == os.path.realpath(os.path.join(here, "mcp_jobs.py"))
    if getattr(sys, "frozen", False) and args[:1] == ["--mcp"] and os.path.basename("".join(args[1:2])) == "mcp_jobs.py":
        def real(p):
            return os.path.normcase(os.path.realpath(p))
        own = (sys.executable, os.path.join(os.path.dirname(sys.executable), "ByteBunker-cli.exe"))
        return real(shutil.which(str(command), path=path) or str(command)) in [real(p) for p in own]
    return False


class _Waiter:
    __slots__ = ("event", "msg")

    def __init__(self):
        self.event = threading.Event()
        self.msg = None


class MCPServer:
    """One stdio MCP server subprocess, spoken to over JSON-RPC 2.0.

    One reader thread owns the server's stdout and hands each reply to the
    request that is waiting for its id, so any number of calls can be in
    flight at once (the console, a job and the CLI share a server). When the
    server exits, every pending call fails at once instead of timing out."""

    def __init__(self, name, spec):
        self.name = name
        self.spec = spec
        self.proc = None
        self.tools = []
        self.error = None
        self._id = 0
        self._wlock = threading.Lock()       # writes to stdin, id allocation
        self._plock = threading.Lock()       # the pending table
        self._pending = {}
        self._reader = None
        self._dead = None                    # why the server stopped answering
        self._stderr = collections.deque(maxlen=20)   # its last words, for the reason it stopped
        self._err_reader = None
        self.created = []                    # folders made for it before it started

    # ---- transport ----
    def _write(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _send(self, method, params=None, want_reply=True):
        """Write one message. Returns (id, waiter) for requests; the waiter is
        registered before the write so even an instant reply finds it."""
        with self._wlock:
            msg = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                msg["params"] = params
            rid, w = None, None
            if want_reply:
                self._id += 1
                rid = self._id
                msg["id"] = rid
                w = _Waiter()
                with self._plock:
                    if self._dead:
                        raise RuntimeError(self._dead)
                    self._pending[rid] = w
            try:
                self._write(msg)
            except (OSError, ValueError) as e:
                if rid is not None:
                    with self._plock:
                        self._pending.pop(rid, None)
                raise RuntimeError("server is not accepting input: %s" % e)
            return rid, w

    def _read_loop(self):
        """The only reader of stdout: route replies, answer pings, skip noise."""
        reason = "server closed its stdout"
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue      # some servers log to stdout; ignore non-JSON
                if not isinstance(msg, dict):
                    continue
                if "method" in msg:
                    if "id" in msg:   # a request from the server: we implement ping only
                        reply = {"jsonrpc": "2.0", "id": msg["id"]}
                        if msg["method"] == "ping":
                            reply["result"] = {}
                        else:
                            reply["error"] = {"code": -32601, "message": "not supported by this client"}
                        try:
                            with self._wlock:
                                self._write(reply)
                        except (OSError, ValueError):
                            pass
                    continue      # notifications: nothing to do
                with self._plock:
                    w = self._pending.pop(msg.get("id"), None)
                if w is not None:
                    w.msg = msg
                    w.event.set()
        except (OSError, ValueError) as e:
            reason = "server stdout failed: %s" % e
        reason = self._why(reason)
        with self._plock:
            self._dead = reason
            waiting = list(self._pending.values())
            self._pending.clear()
        for w in waiting:
            w.msg = {"error": reason}
            w.event.set()

    def _err_loop(self):
        """Drain stderr (a full pipe would stall the server) and keep its tail."""
        try:
            for line in self.proc.stderr:
                line = line.rstrip()
                if line.strip():
                    self._stderr.append(line)
        except (OSError, ValueError):
            pass

    def _why(self, reason):
        """What the server said before it went away, when it said anything."""
        try:
            self.proc.wait(timeout=1)
        except Exception:        # still running: its stdout broke on its own
            pass
        if self._err_reader is not None:
            self._err_reader.join(timeout=1)
        said = [l.strip() for l in list(self._stderr)[-2:]]
        if not said:
            return reason
        code = self.proc.poll() if self.proc else None
        return ("exited%s: " % ("" if code is None else " (%d)" % code)) + " · ".join(said)

    def _rpc(self, method, params=None, timeout=CALL_TIMEOUT):
        rid, w = self._send(method, params)
        if not w.event.wait(timeout):
            with self._plock:
                self._pending.pop(rid, None)
            try:                          # tell the server to stop working on it
                self._send("notifications/cancelled", {"requestId": rid, "reason": "timeout"}, want_reply=False)
            except RuntimeError:
                pass
            raise TimeoutError("no reply to request %s in %ss" % (rid, timeout))
        msg = w.msg or {}
        if "error" in msg:
            raise RuntimeError(str(msg["error"])[:400])
        return msg.get("result", {})

    @property
    def alive(self):
        return bool(self.proc) and self.proc.poll() is None and not self._dead

    # ---- lifecycle ----
    def start(self):
        import os
        import shutil
        import sys
        env = dict(os.environ)
        # launchd and Finder hand us a minimal PATH, so `npx`/`uvx` are
        # invisible even when installed. Search the usual install roots.
        env["PATH"] = env.get("PATH", "") + os.pathsep + os.pathsep.join(extra_path())
        env.update(self.spec.get("env") or {})
        # a folder it is pointed at that is not there yet is made, not refused
        import mcp_catalog
        for folder in mcp_catalog.folders_for(self.spec):
            if not os.path.isdir(folder):
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError as e:
                    raise RuntimeError("cannot create %s: %s" % (folder, e.strerror or e))
                self.created.append(folder)
        # `~` in an argument means the user's home, as it would in a shell —
        # Popen passes it literally, and the filesystem server then roots
        # itself at a directory called "~" that does not exist.
        args = [os.path.expanduser(a) if a.startswith("~") else a
                for a in self.spec.get("args", [])]
        here = os.path.dirname(os.path.abspath(__file__))
        is_builtin = bool(args and os.path.basename(str(args[0])) in LAUNCHABLE_BUILTINS and
                          os.path.basename(str(self.spec.get("command") or "")).lower().startswith("python") and
                          not self.spec.get("_plugin"))
        # the built-in jobs server calls the app back: it alone gets the app's token, also when its
        # command was written by hand (never a plugin server, and never a command that merely names mcp_jobs.py)
        if APP_TOKEN and not self.spec.get("_plugin") and (
                (is_builtin and os.path.basename(str(args[0])) == "mcp_jobs.py")
                or jobs_by_hand(self.spec.get("command"), args, here, env["PATH"])):
            env["BB_CONSOLE_TOKEN"] = APP_TOKEN
        if is_builtin:
            # Servers shipped with the console run on the console's own
            # interpreter: no reliance on a `python3` being on the PATH (on
            # Windows that name can be a Store stub). In a packaged app the
            # interpreter is the app itself, entered through --mcp.
            script = os.path.basename(args[0])
            if getattr(sys, "frozen", False):
                exe = sys.executable
                if sys.platform == "win32":
                    # the windowed exe may have no usable stdio; its console twin does
                    cli = os.path.join(os.path.dirname(sys.executable), "ByteBunker-cli.exe")
                    if os.path.exists(cli):
                        exe = cli
                cmd = [exe, "--mcp", script] + args[1:]
            else:
                cmd = [sys.executable, os.path.join(here, script)] + args[1:]
        else:
            exe = shutil.which(self.spec["command"], path=env["PATH"]) or self.spec["command"]
            cmd = [exe] + args
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1, env=env, cwd=here,
            encoding="utf-8", errors="replace",
        )
        self._err_reader = threading.Thread(target=self._err_loop, name="mcp-err-" + self.name, daemon=True)
        self._err_reader.start()
        self._reader = threading.Thread(target=self._read_loop, name="mcp-" + self.name, daemon=True)
        self._reader.start()
        self._rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "bytebunker-console", "version": "1"},
        }, timeout=START_TIMEOUT)
        self._send("notifications/initialized", {}, want_reply=False)
        self.tools = (self._rpc("tools/list", {}, timeout=START_TIMEOUT) or {}).get("tools", [])

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        except Exception:
            pass
        for stream in ("stdin", "stdout", "stderr"):
            try:
                getattr(self.proc, stream).close()
            except Exception:
                pass

    def call(self, tool, args, timeout=CALL_TIMEOUT):
        return self._rpc("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)


class HttpMCPServer:
    """Native stdlib MCP client over Streamable HTTP or legacy HTTP+SSE.

    Connects directly to local or lab MCP endpoints (such as Burp Suite's MCP
    Server extension on http://127.0.0.1:9876/ or containerized HTTP MCP tools)
    without requiring Node, npm, or external bridge packages.
    """

    def __init__(self, name, spec, start_timeout=None):
        self.name = name
        self.spec = spec
        self.url = str(spec.get("url") or "").strip()
        self.transport = str(spec.get("transport") or "auto").strip().lower()
        self._start_timeout = start_timeout     # None: START_TIMEOUT, read when it is used
        self._sse_url = None                    # the address the stream was found at
        self._slock = threading.Lock()          # one renewal of the HTTP session at a time
        self.headers = {str(k): str(v) for k, v in (spec.get("headers") or {}).items() if str(v).strip()}
        env = spec.get("env") or {}
        if "AUTHORIZATION" in env and "Authorization" not in self.headers:
            self.headers["Authorization"] = str(env["AUTHORIZATION"])
        elif "BEARER_TOKEN" in env and "Authorization" not in self.headers:
            self.headers["Authorization"] = "Bearer " + str(env["BEARER_TOKEN"])
        self.tools = []
        self.created = []
        self._id = 0
        self._lock = threading.Lock()
        self._plock = threading.Lock()
        self._pending = {}
        self._dead = None
        self._mode = None          # "http" | "sse"
        self._session_id = None
        self._post_url = self.url
        self._sse_sock = None      # the stream's socket: shut down to wake the reader, which then closes the rest
        self._reader = None

    @property
    def alive(self):
        return not self._dead

    def _st(self):
        return self._start_timeout or START_TIMEOUT

    def _next_id(self):
        with self._lock:
            self._id += 1
            return self._id

    def _open_conn(self, url, timeout):
        import http.client
        import urllib.parse
        u = urllib.parse.urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise RuntimeError("invalid MCP URL: %s" % url)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        port = u.port or (443 if u.scheme == "https" else 80)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        return cls(u.hostname, port, timeout=timeout), path

    def _http_post(self, url, payload, timeout=CALL_TIMEOUT, want_reply=True, session=True):
        conn, path = self._open_conn(url, timeout)
        try:
            hdrs = dict(self.headers)
            hdrs["Content-Type"] = "application/json"
            hdrs["Accept"] = "application/json, text/event-stream"
            if self._session_id and session:
                hdrs["Mcp-Session-Id"] = self._session_id
            conn.request("POST", path, body=json.dumps(payload).encode("utf-8"), headers=hdrs)
            resp = conn.getresponse()
            sid = resp.getheader("Mcp-Session-Id") or resp.getheader("mcp-session-id")
            if sid:
                self._session_id = sid.strip()
            ctype = (resp.getheader("Content-Type") or "").lower()
            status = resp.status
            if status in (202, 204) or not want_reply:
                resp.read()
                return status, None
            if status >= 400:
                body = resp.read(2048).decode("utf-8", "replace")
                return status, {"__http_error__": "HTTP %d: %s" % (status, body[:240])}
            if "text/event-stream" in ctype:
                target_id = payload.get("id")
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    try:
                        obj = json.loads(data)
                    except ValueError:
                        continue
                    if isinstance(obj, dict) and (target_id is None or obj.get("id") == target_id):
                        return status, obj
                return status, None
            raw_body = resp.read().decode("utf-8", "replace").strip()
            return status, (json.loads(raw_body) if raw_body else {})
        finally:
            try:
                conn.close()
            except Exception:
                pass

    @staticmethod
    def _keepalive(sock):
        """Ask the system to notice a peer that is gone (a laptop that slept, a pulled cable): without it a
        quiet stream looks healthy forever. Best effort; the names differ by system."""
        import socket
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except (OSError, ValueError):
            return
        for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPALIVE", 60), ("TCP_KEEPINTVL", 15), ("TCP_KEEPCNT", 4)):
            opt = getattr(socket, name, None)
            if opt is not None:
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, opt, value)
                except (OSError, ValueError):
                    pass

    def _fail(self, reason):
        """The link is gone: say why, and fail every call that waits on it now instead of at its timeout."""
        with self._plock:
            self._dead = self._dead or reason
            waiting = list(self._pending.values())
            self._pending.clear()
        for w in waiting:
            w.msg = {"error": self._dead}
            w.event.set()

    def _start_sse(self, sse_url):
        import socket
        import urllib.parse
        conn, path = self._open_conn(sse_url, self._st())
        hdrs = dict(self.headers)
        hdrs["Accept"] = "text/event-stream"
        hdrs["Cache-Control"] = "no-cache"
        try:
            conn.request("GET", path, headers=hdrs)
            # kept from here: when a server ends its stream by closing (no chunks), getresponse() lets go of
            # the connection's socket, and the stream's timeout could then never be lifted nor its read woken
            sock = conn.sock
            resp = conn.getresponse()
        except Exception:
            conn.close()
            raise
        if resp.status != 200 or "text/event-stream" not in (resp.getheader("Content-Type") or "").lower():
            body = resp.read(512).decode("utf-8", "replace")
            conn.close()
            raise RuntimeError("SSE handshake failed at %s (HTTP %d %s)" % (sse_url, resp.status, body[:120]))
        if sock is not None:
            try:
                sock.settimeout(None)       # a quiet stream is a healthy one: no timeout on its reads
            except OSError:
                pass
            self._keepalive(sock)
        ready = threading.Event()
        box = {"adopted": False, "why": None, "over": False}

        def wake():
            """End the stream from outside its reader: the read returns, and the reader closes what it owns."""
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        def loop():
            event_type = "message"
            data_lines = []
            reason = "SSE stream closed"
            try:
                while not self._dead:
                    raw = resp.readline()
                    if not raw or box["over"]:          # (given up on: whatever it says now is not ours)
                        break
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line:
                        if data_lines:
                            data = "\n".join(data_lines)
                            data_lines.clear()
                            if event_type == "endpoint":
                                self._post_url = urllib.parse.urljoin(sse_url, data.strip())
                                ready.set()
                            else:
                                try:
                                    msg = json.loads(data)
                                except ValueError:
                                    msg = None
                                if isinstance(msg, dict) and "id" in msg and "method" not in msg:
                                    with self._plock:
                                        w = self._pending.pop(msg.get("id"), None)
                                    if w is not None:
                                        w.msg = msg
                                        w.event.set()
                        event_type = "message"
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event_type = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip(" "))
            except Exception as e:
                reason = "SSE read error: %s" % e
            # the reader alone closes the response it reads: a close from another thread waits on the read
            for obj in (resp, conn):
                try:
                    obj.close()
                except Exception:
                    pass
            box["why"] = reason
            ready.set()                     # whoever waits for the endpoint learns the stream is over
            if box["adopted"]:
                self._fail(reason)

        reader = threading.Thread(target=loop, name="mcp-sse-" + self.name, daemon=True)
        reader.start()
        if not ready.wait(self._st()):
            box["over"] = True
            wake()                          # this attempt only: the next address may still answer
            raise TimeoutError("SSE server at %s did not send an endpoint event" % sse_url)
        box["adopted"] = True
        if box["why"] is not None:
            raise RuntimeError("%s (%s)" % (box["why"], sse_url))
        self._sse_sock, self._reader, self._mode, self._sse_url = sock, reader, "sse", sse_url

    def _rpc(self, method, params=None, timeout=CALL_TIMEOUT):
        if self._dead:
            raise RuntimeError(self._dead)
        rid = self._next_id()
        req = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            req["params"] = params
        if self._mode == "http":
            sid = self._session_id
            status, msg = self._http_post(self._post_url, req, timeout=timeout, want_reply=True)
            if status == 404 and sid and method != "initialize":
                # the server no longer knows our session (it was restarted): a new one, and the question again
                self._new_http_session(sid)
                req["id"] = self._next_id()
                status, msg = self._http_post(self._post_url, req, timeout=timeout, want_reply=True)
            if not isinstance(msg, dict):
                raise RuntimeError("empty HTTP MCP response for %s" % method)
            if "__http_error__" in msg:
                raise RuntimeError(msg["__http_error__"])
            if "error" in msg:
                raise RuntimeError(str(msg["error"])[:400])
            return msg.get("result", {})
        # SSE mode: register waiter before POSTing
        w = _Waiter()
        with self._plock:
            if self._dead:
                raise RuntimeError(self._dead)
            self._pending[rid] = w
        status, direct = self._http_post(self._post_url, req, timeout=timeout, want_reply=False)
        if status >= 400:
            with self._plock:
                self._pending.pop(rid, None)
            raise RuntimeError("SSE POST failed (HTTP %d)" % status)
        if isinstance(direct, dict) and direct.get("id") == rid:
            with self._plock:
                self._pending.pop(rid, None)
            if "error" in direct:
                raise RuntimeError(str(direct["error"])[:400])
            return direct.get("result", {})
        if not w.event.wait(timeout):
            with self._plock:
                self._pending.pop(rid, None)
            raise TimeoutError("no reply to %s in %ss" % (method, timeout))
        msg = w.msg or {}
        if "error" in msg:
            raise RuntimeError(str(msg["error"])[:400])
        return msg.get("result", {})

    INIT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "bytebunker-console", "version": "1"}}

    def _new_http_session(self, stale):
        """Open a new session with a server that answered 404 to the old one. One call does it; the others
        that met the same 404 find it done. Until it is done the old session stays in hand: a call sent
        meanwhile meets the 404 too and waits here, and a renewal that fails is tried again by the next call."""
        with self._slock:
            if self._session_id != stale:
                return
            status, msg = self._http_post(self.url, {"jsonrpc": "2.0", "id": self._next_id(), "method": "initialize",
                                                     "params": self.INIT}, timeout=self._st(), want_reply=True, session=False)
            if status >= 400 or not isinstance(msg, dict) or "result" not in msg:
                raise RuntimeError("the server dropped the session and would not open a new one (HTTP %d)" % status)
            if self._session_id == stale:
                self._session_id = None                 # it opened none this time: it keeps no sessions now
            self._notify("notifications/initialized", {})
        try:
            self.tools = (self._rpc("tools/list", {}, timeout=self._st()) or {}).get("tools", []) or self.tools
        except Exception:   # noqa: BLE001 - the tools it had are still the best guess
            pass

    def _notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        try:
            self._http_post(self._post_url, msg, timeout=self._st(), want_reply=False)
        except Exception:
            pass

    def start(self):
        import urllib.parse
        init_params = self.INIT
        want_sse = self.transport == "sse" or self.url.rstrip("/").endswith("/sse")
        init_res = None
        if not want_sse:
            try:
                status, msg = self._http_post(self.url, {"jsonrpc": "2.0", "id": self._next_id(),
                                                         "method": "initialize", "params": init_params},
                                              timeout=self._st(), want_reply=True)
                if status < 400 and isinstance(msg, dict) and "result" in msg:
                    self._mode = "http"
                    self._post_url = self.url
                    init_res = msg["result"]
                elif self.transport == "http":
                    err = (msg or {}).get("__http_error__") or ("HTTP %d" % status)
                    raise RuntimeError("HTTP MCP initialize failed: %s" % err)
            except Exception:
                if self.transport == "http":
                    raise
        if self._mode != "http":
            candidates = [self.url]
            if not self.url.rstrip("/").endswith("/sse") and not self.spec.get("_exact"):
                candidates.append(urllib.parse.urljoin(self.url.rstrip("/") + "/", "sse"))
            last_err = None
            for cand in candidates:
                try:
                    self._start_sse(cand)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
            if last_err is not None:
                raise RuntimeError(str(last_err))
            init_res = self._rpc("initialize", init_params, timeout=self._st())
        _ = init_res
        self._notify("notifications/initialized", {})
        self.tools = (self._rpc("tools/list", {}, timeout=self._st()) or {}).get("tools", [])

    def stop(self):
        """Never waits on the stream: its socket is shut down, which ends the reader's read, and the reader
        closes the response itself. (Closing the response from here would wait for that read, forever on a
        quiet stream, with the host's lock held.)"""
        import os
        import socket
        self._fail("stopped")
        sock, self._sse_sock = self._sse_sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(2)
            if reader.is_alive() and sock is not None and os.name == "nt":
                try:        # on Windows a shutdown does not always end a read that is under way: closing does
                    socket.close(sock.detach())
                except (OSError, ValueError):
                    pass

    def call(self, tool, args, timeout=CALL_TIMEOUT):
        return self._rpc("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)


class MCPHost:
    """Owns every configured server; flattens their tools into one namespace.

    Servers start in parallel. sync() applies a new configuration by touching
    only what changed: an edited, added or re-enabled server (re)starts, a
    removed or disabled one stops, and every other server keeps running with
    its calls in flight."""

    def __init__(self, servers_cfg=None):
        self.servers = {}
        self.status = {}
        self.specs = {}
        self._lock = threading.Lock()
        self._relock = threading.Lock()      # guards the table of locks below
        self._relocks = {}                   # server name -> its lock: one reconnect of a server at a time
        self._retried = {}                   # server name -> (the server that could not be reached again, when)
        if servers_cfg is not None:
            self.sync(servers_cfg)

    def sync_in_background(self, servers_cfg, restart=()):
        """Start or update servers without holding up the caller; status
        shows "starting" until each one is ready."""
        for name, spec in (servers_cfg or {}).items():
            if spec.get("enabled") is not False and name not in self.servers:
                self.status.setdefault(name, {"state": "starting", "tools": 0})
        t = threading.Thread(target=self.sync, args=(servers_cfg, restart), name="mcp-sync", daemon=True)
        t.start()
        return t

    @staticmethod
    def _key(spec):
        return json.dumps({k: spec.get(k) for k in ("command", "args", "env", "url", "transport", "headers", "on_demand", "description")}, sort_keys=True)

    @staticmethod
    def _native_http_spec(spec):
        """Use HttpMCPServer when `url` is configured directly, or when an
        `mcp-remote` SSE bridge was configured on a host without `npx`."""
        if spec.get("url"):
            return spec
        args = [str(a) for a in (spec.get("args") or [])]
        if any("mcp-remote" in a for a in args):
            import os
            import shutil
            path = (os.environ.get("PATH") or "") + os.pathsep + os.pathsep.join(extra_path())
            if not shutil.which(str(spec.get("command") or "npx"), path=path):
                url = next((a for a in args if a.startswith(("http://", "https://"))), "")
                if url:
                    return dict(spec, url=url, transport="sse" if "sse-only" in args else "auto")
        return None

    def _start_one(self, name, spec):
        http_spec = self._native_http_spec(spec)
        s = HttpMCPServer(name, http_spec) if http_spec else MCPServer(name, spec)
        try:
            s.start()
            st = {"state": "ready", "tools": len(s.tools)}
            if s.created:
                st["created"] = s.created
            return name, s, st
        except Exception as e:
            s.stop()
            return name, None, {"state": "error", "tools": 0, "error": str(e)[:300]}

    def sync(self, servers_cfg, restart=()):
        """Make the running servers match servers_cfg. Names in `restart` are
        restarted even when their configuration did not change."""
        servers_cfg = servers_cfg or {}
        with self._lock:
            to_start = []
            for name in list(self.servers):
                spec = servers_cfg.get(name)
                if spec is None or spec.get("enabled") is False or name in restart or \
                        self._key(spec) != self._key(self.specs.get(name) or {}):
                    self.servers.pop(name).stop()
                    self.specs.pop(name, None)
            for name in list(self.status):
                if name not in servers_cfg:
                    self.status.pop(name, None)
            for name, spec in servers_cfg.items():
                if spec.get("enabled") is False:
                    self.status[name] = {"state": "disabled", "tools": 0}
                    continue
                if name not in self.servers:
                    to_start.append((name, spec))
                    self.status[name] = {"state": "starting", "tools": 0}
            threads, results = [], []
            for name, spec in to_start:
                t = threading.Thread(target=lambda n=name, sp=spec: results.append(self._start_one(n, sp)), daemon=True)
                t.start()
                threads.append(t)
            for t in threads:
                t.join()
            for name, server, st in results:
                if server is not None:
                    self.servers[name] = server
                    self.specs[name] = dict(servers_cfg[name])
                self.status[name] = st
        return self.status

    def restart(self, name, servers_cfg):
        return self.sync(servers_cfg, restart=(name,))

    def _reconnect(self, srv, dead):
        """A server reached over the network whose link dropped (it was restarted, this computer slept) is
        connected again by the next call to it, not by hand. A local process that exited is left as it is:
        its last words are worth a look first. Returns the server to use now, or None.

        The try runs inside a tool call, so it is short: the address and the way that worked before, a few
        seconds per step, one server's try never waiting on another's. After a try that failed, calls say so
        at once for RECONNECT_EVERY seconds."""
        spec = self.specs.get(srv)
        http_spec = self._native_http_spec(spec) if spec else None
        if not http_spec:
            return None
        with self._relock:
            lock = self._relocks.setdefault(srv, threading.Lock())
        with lock:
            cur = self.servers.get(srv)
            if cur is not dead:                         # another call got here first, or the server was changed
                return cur if (cur is not None and cur.alive) else None
            tried = self._retried.get(srv)
            if tried and tried[0] is dead and time.time() - tried[1] < RECONNECT_EVERY:
                return None
            again = dict(http_spec)
            if getattr(dead, "_mode", None) == "sse" and getattr(dead, "_sse_url", None):
                again.update(url=dead._sse_url, transport="sse", _exact=True)
            elif getattr(dead, "_mode", None) == "http":
                again.update(transport="http")
            fresh = HttpMCPServer(srv, again, start_timeout=RECONNECT_TIMEOUT)
            try:
                fresh.start()
            except Exception:   # noqa: BLE001 - still gone: the call says so
                fresh.stop()
                self._retried[srv] = (dead, time.time())    # from the end of the try: the next is not at once
                return None
            if not self._lock.acquire(timeout=5):       # a change to the servers is under way: it decides
                fresh.stop()
                return None
            try:
                cur = self.servers.get(srv)
                if cur is not dead:                     # Restart was pressed meanwhile: that one stands
                    fresh.stop()
                    return cur if (cur is not None and cur.alive) else None
                self.servers[srv] = fresh
                self.status[srv] = {"state": "ready", "tools": len(fresh.tools)}
            finally:
                self._lock.release()
            dead.stop()
            self._retried.pop(srv, None)
            return fresh

    def tool_annotations(self, flat_name):
        """MCP tool annotations (readOnlyHint, destructiveHint, …) for approvals."""
        if SEP not in flat_name:
            return {}
        srv, tool = flat_name.split(SEP, 1)
        s = self.servers.get(srv)
        for t in (s.tools if s else []):
            if t.get("name") == tool:
                return t.get("annotations") or {}
        return {}

    def openai_tools(self, allow=None):
        """Tool definitions in OpenAI function-calling shape."""
        out = []
        for name, s in list(self.servers.items()):   # a sync may be adding servers right now
            for t in s.tools:
                flat = name + SEP + t["name"]
                if allow and flat not in allow:
                    continue
                out.append({
                    "type": "function",
                    "function": {
                        "name": flat,
                        "description": (t.get("description") or "")[:1024],
                        "parameters": t.get("inputSchema")
                        or {"type": "object", "properties": {}},
                    },
                })
        return out

    def call(self, flat_name, args):
        """Run one tool. Returns (text, is_error) — never raises, because the
        model needs a result string either way to continue the loop."""
        if SEP not in flat_name:
            return "unknown tool: %s" % flat_name, True
        srv, tool = flat_name.split(SEP, 1)
        s = self.servers.get(srv)
        if not s:
            return "no such MCP server: %s" % srv, True
        if not s.alive:
            again = self._reconnect(srv, s) if isinstance(s, HttpMCPServer) else None
            if again is None:
                cur = self.servers.get(srv)
                if cur is not None and cur is not s and cur.alive:
                    again = cur                         # Restart was pressed meanwhile: that one answers
                else:
                    if cur is s:                        # (one put in its place meanwhile has a state of its own)
                        self.status[srv] = {"state": "error", "tools": 0, "error": s._dead or "server exited"}
                    return "MCP server %s is not running (%s); restart it on the MCP screen" % (srv, s._dead or "exited"), True
            s = again
        try:
            call_timeout = CALL_TIMEOUT
            if isinstance(args, dict) and args.get("timeout_s"):
                try:
                    call_timeout = max(CALL_TIMEOUT, min(615, int(args["timeout_s"]) + 15))
                except (TypeError, ValueError):
                    pass
            res = s.call(tool, args, timeout=call_timeout)
        except Exception as e:
            return "tool error: %s" % str(e)[:400], True
        # MCP content blocks -> plain text for the model
        parts = []
        for c in (res.get("content") or []):
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif c.get("type") == "resource":
                r = c.get("resource") or {}
                parts.append(r.get("text") or ("[resource %s]" % r.get("uri", "")))
            else:
                parts.append("[%s content]" % c.get("type"))
        text = "\n".join(p for p in parts if p) or json.dumps(res)[:2000]
        return text, bool(res.get("isError"))

    def stop_all(self):
        with self._lock:
            for s in self.servers.values():
                s.stop()
            self.servers.clear()
            self.specs.clear()
