#!/usr/bin/env python3
"""Wrap any local CLI binary or Docker command as a structured stdio MCP server.

Lets users plug local tools (e.g. `artex`, `docker run --rm artex`, `trivy`,
`semgrep`, `kubectl`, custom scripts) into ByteBunker in one click without
hand-writing an MCP server or exposing an unrestricted shell:

    python3 mcp_cli_wrap.py --cmd "artex" --desc "Run Artex lab security checks"
    python3 mcp_cli_wrap.py --cmd "docker run --rm mylab/artex" --cwd ~/lab

Arguments passed by the model are tokenized with `shlex.split` and executed
with `shell=False`, so shell metacharacters (`;`, `&&`, `|`, backticks) never
spawn extra commands.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

import paths

DEFAULT_TIMEOUT = 100       # under the 120 s the app waits for any tool: the app must still be listening when a
                            # run is stopped at its limit, or what the run printed is lost with the reply
MAX_TIMEOUT = 600
OUTPUT_CAP = 30000


def parse_cli(argv: list[str]) -> dict:
    cfg = {"cmd": "", "desc": "", "cwd": "", "readonly": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--cmd" and i + 1 < len(argv):
            cfg["cmd"] = argv[i + 1]
            i += 2
        elif a == "--desc" and i + 1 < len(argv):
            cfg["desc"] = argv[i + 1]
            i += 2
        elif a == "--cwd" and i + 1 < len(argv):
            cfg["cwd"] = argv[i + 1]
            i += 2
        elif a == "--readonly":
            cfg["readonly"] = True
            i += 1
        else:
            i += 1
    return cfg


def build_tools(base_argv: list[str], desc: str, readonly: bool) -> list[dict]:
    prog = os.path.basename(base_argv[0]) if base_argv else "cli"
    shown = " ".join(base_argv)
    summary = (desc or ("Run `%s` with arguments and return its stdout/stderr." % shown)).strip()
    ann = {"readOnlyHint": True} if readonly else {"destructiveHint": True, "openWorldHint": True}
    return [
        {
            "name": "run",
            "description": "%s (executes `%s <args>` directly without a shell)." % (summary, shown),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "args": {
                        "oneOf": [
                            {"type": "string", "description": "Flags and arguments, e.g. '--check --target 10.10.0.5'."},
                            {"type": "array", "items": {"type": "string"}, "description": "List of argument tokens."},
                        ],
                        "description": "Arguments appended to `%s`." % prog,
                    },
                    "timeout_s": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_TIMEOUT,
                        "description": "Timeout in seconds (default %d)." % DEFAULT_TIMEOUT,
                    },
                },
            },
            "annotations": ann,
        },
        {
            "name": "help",
            "description": "Show `--help` usage output for `%s` so you can check supported flags." % shown,
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        },
    ]


def _extra_path() -> str:
    home = os.path.expanduser("~")
    extras = ["/opt/homebrew/bin", "/usr/local/bin", os.path.join(home, ".local", "bin"), os.path.join(home, "go", "bin")]
    cur = os.environ.get("PATH") or ""
    return cur + os.pathsep + os.pathsep.join(extras)


def split_windows(text: str) -> list[str]:
    """A command line as its words, the way Windows programs take one: spaces part the words, double quotes
    keep a word together and are taken off (--out="C:\\runs\\a b.json" is one word), \\" is a quote, any other
    backslash is itself (it is in every path). Single quotes keep a word together too: models write them."""
    words, cur, quote, started, i = [], [], "", False, 0
    while i < len(text):
        c = text[i]
        if c == "\\" and text[i + 1:i + 2] == '"' and quote != "'":
            cur.append('"')
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
            else:
                cur.append(c)
        elif c in "\"'":
            quote, started = c, True
        elif c in " \t\r\n":
            if cur or started:
                words.append("".join(cur))
            cur, started = [], False
        else:
            cur.append(c)
        i += 1
    if quote:
        raise ValueError("No closing quotation")
    if cur or started:
        words.append("".join(cur))
    return words


def split_words(text: str) -> list[str]:
    """A command line as its words, with no shell."""
    return split_windows(text) if os.name == "nt" else shlex.split(text)


def seconds(value) -> int:
    """The time limit a call asked for, as a whole number of seconds within bounds. Whatever is not a
    number (a model writes "30s", or leaves it out) is the default, never an error."""
    try:
        n = int(float(str(value).strip()))
    except (TypeError, ValueError, OverflowError):
        n = DEFAULT_TIMEOUT
    return max(1, min(MAX_TIMEOUT, n if n > 0 else DEFAULT_TIMEOUT))


def said(raw) -> str:
    """What a command wrote, as text."""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw or ""


def workspace() -> str:
    return os.path.join(paths.home_dir(), "workspace")


def work_folder(cwd: str) -> tuple[str, str]:
    """(folder, error). The folder set for the command, made if it is not there yet; one written without a
    root (runs/today) is inside the app's workspace. With none set, the workspace itself, then the home
    folder. Never the folder this server was started in: that is the app's own program folder, and inside a
    packaged app a file written there breaks the app's signature."""
    if cwd:
        folder = os.path.expanduser(cwd)
        if not os.path.isabs(folder):
            folder = os.path.join(workspace(), folder)
        folder = os.path.abspath(folder)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            return "", "the working folder %s is not there and could not be made: %s" % (folder, e.strerror or e)
        if not os.path.isdir(folder):
            return "", "the working folder %s is not a folder" % folder
        return folder, ""
    for folder in (workspace(), os.path.expanduser("~")):
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            continue
        if os.path.isdir(folder):
            return folder, ""
    return "", "no folder to run the command in: set a working folder for this tool"


def unsafe_for_batch(exe: str, extra: list[str]) -> list[str]:
    """The arguments that cannot be handed to a .cmd or .bat file: Windows runs those through its command
    interpreter, which reads & | < > ^ % ! and quotes as its own, so an argument could become a command."""
    if not exe.lower().endswith((".cmd", ".bat")):
        return []
    return [a for a in extra if re.search(r'[&|<>^%!"\r\n]', a)]


def stop_tree(proc):
    """End a command that outlived its limit, with whatever it started."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)             # (it runs in a session of its own)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _drain(pipe, into):
    """Read a pipe to its end, each piece as it comes (so what was written before a limit is there to return)."""
    try:
        fd = pipe.fileno()
        while True:
            piece = os.read(fd, 65536)
            if not piece:
                break
            into.append(piece)
    except (OSError, ValueError):
        pass


def execute(base_argv: list[str], extra: list[str], cwd: str, timeout_s) -> tuple[str, bool]:
    if not base_argv:
        return "CLI wrapper has no base command configured.", True
    env = dict(os.environ)
    env["PATH"] = _extra_path()
    exe = shutil.which(base_argv[0], path=env["PATH"]) or base_argv[0]
    extra = [str(x) for x in extra]
    if os.name == "nt":
        bad = unsafe_for_batch(exe, extra)
        if bad:
            return ("%s is a batch file, which Windows runs through its command interpreter: an argument with one of "
                    "& | < > ^ %% ! \" in it cannot be given to it safely (%s)" % (os.path.basename(exe), bad[0][:80])), True
    argv = [exe] + base_argv[1:] + extra
    workdir, problem = work_folder(cwd)
    if problem:
        return problem, True
    limit = seconds(timeout_s)
    # its own session, so a limit ends its children too; no input: this server's own input is the app's
    # requests, and a command that reads would swallow them
    own = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {"start_new_session": True}
    try:
        proc = subprocess.Popen(argv, cwd=workdir, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **own)
    except FileNotFoundError:
        return "command not found on host: %s" % base_argv[0], True
    except (OSError, ValueError) as e:
        return "failed to execute %s: %s" % (base_argv[0], e), True
    out, err = [], []
    readers = [threading.Thread(target=_drain, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)]
    for t in readers:
        t.start()
    timed_out = False
    try:
        proc.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        timed_out = True
        stop_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    # what it wrote is read to its end. A command that has ended but left something running (a server it
    # started) may never close its output: that is not waited for, and what it left is left alone
    until = time.time() + (2.0 if timed_out else 1.0)
    for t in readers:
        t.join(max(0.05, until - time.time()))
    combined = said(b"".join(out))
    if err:
        combined = combined + ("\n" if combined else "") + said(b"".join(err))
    if len(combined) > OUTPUT_CAP:
        half = OUTPUT_CAP // 2
        combined = combined[:half] + ("\n\n…[%d chars elided]…\n\n" % (len(combined) - OUTPUT_CAP)) + combined[-half:]
    body = combined.strip()
    if timed_out:
        return ("timed out after %ds and was stopped\n%s" % (limit, body)).strip(), True
    return "[exit %d]\n%s" % (proc.returncode, body or "(no output)"), proc.returncode != 0


def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result if result is not None else {}
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def call_tool(tname, targs: dict, base_argv: list[str], cwd: str) -> tuple[str, bool]:
    if tname == "help":
        return execute(base_argv, ["--help"], cwd, 30)
    if tname != "run":
        return "unknown tool: %s" % tname, True
    raw = targs.get("args")
    if isinstance(raw, list):
        extra = [str(x) for x in raw]
    elif isinstance(raw, str) and raw.strip():
        try:
            extra = split_words(raw)
        except ValueError as e:
            return "invalid argument quoting: %s" % e, True
    else:
        extra = []
    return execute(base_argv, extra, cwd, targs.get("timeout_s"))


def main(argv: list[str] | None = None):
    cfg = parse_cli(list(sys.argv[1:] if argv is None else argv))
    try:
        base_argv = split_words(cfg["cmd"]) if cfg["cmd"] else []
    except ValueError:
        base_argv = cfg["cmd"].split() if cfg["cmd"] else []
    tools = build_tools(base_argv, cfg["desc"], cfg["readonly"])

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue                                        # a line that is not a request is not answered
        method = msg.get("method")
        rid = msg.get("id")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if rid is None:
            continue
        if method == "initialize":
            reply(rid, {
                "protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bytebunker-cli-wrap", "version": "1"},
            })
        elif method == "tools/list":
            reply(rid, {"tools": tools})
        elif method == "tools/call":
            tname = params.get("name")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                text, is_err = call_tool(tname, targs, base_argv, cfg["cwd"])
            except Exception as e:   # noqa: BLE001 - one odd call is one error, and the next call still works
                text, is_err = "the call failed inside the wrapper: %s: %s" % (type(e).__name__, e), True
            reply(rid, {"content": [{"type": "text", "text": text}], "isError": is_err})
        elif method == "ping":
            reply(rid, {})
        else:
            reply(rid, error={"code": -32601, "message": "method not found: %s" % method})


if __name__ == "__main__":
    main()
