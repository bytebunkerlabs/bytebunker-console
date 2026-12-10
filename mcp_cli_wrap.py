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
import shlex
import shutil
import subprocess
import sys

DEFAULT_TIMEOUT = 120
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


def execute(base_argv: list[str], extra: list[str], cwd: str, timeout_s: int) -> tuple[str, bool]:
    if not base_argv:
        return "CLI wrapper has no base command configured.", True
    env = dict(os.environ)
    env["PATH"] = _extra_path()
    exe = shutil.which(base_argv[0], path=env["PATH"]) or base_argv[0]
    argv = [exe] + base_argv[1:] + extra
    workdir = os.path.expanduser(cwd) if cwd else os.getcwd()
    if not os.path.isdir(workdir):
        try:
            os.makedirs(workdir, exist_ok=True)
        except OSError:
            workdir = os.getcwd()
    try:
        proc = subprocess.run(
            argv,
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=max(1, min(MAX_TIMEOUT, int(timeout_s or DEFAULT_TIMEOUT))),
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return "command not found on host: %s" % base_argv[0], True
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") + ("\n" + e.stderr if e.stderr else "")
        return ("timed out after %ds\n%s" % (timeout_s, out[:OUTPUT_CAP])).strip(), True
    except OSError as e:
        return "failed to execute %s: %s" % (base_argv[0], e), True

    combined = (proc.stdout or "")
    if proc.stderr:
        combined = (combined + ("\n" if combined else "") + proc.stderr)
    if len(combined) > OUTPUT_CAP:
        half = OUTPUT_CAP // 2
        combined = combined[:half] + ("\n\n…[%d chars elided]…\n\n" % (len(combined) - OUTPUT_CAP)) + combined[-half:]
    header = "[exit %d]" % proc.returncode
    body = combined.strip() or "(no output)"
    return "%s\n%s" % (header, body), proc.returncode != 0


def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result if result is not None else {}
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None):
    cfg = parse_cli(list(sys.argv[1:] if argv is None else argv))
    try:
        base_argv = shlex.split(cfg["cmd"], posix=(os.name != "nt")) if cfg["cmd"] else []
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
        method = msg.get("method")
        rid = msg.get("id")
        params = msg.get("params") or {}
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
            targs = params.get("arguments") or {}
            if tname == "help":
                text, is_err = execute(base_argv, ["--help"], cfg["cwd"], 30)
                reply(rid, {"content": [{"type": "text", "text": text}], "isError": is_err})
            elif tname == "run":
                raw = targs.get("args")
                if isinstance(raw, list):
                    extra = [str(x) for x in raw]
                elif isinstance(raw, str) and raw.strip():
                    try:
                        extra = shlex.split(raw, posix=(os.name != "nt"))
                    except ValueError as e:
                        reply(rid, {"content": [{"type": "text", "text": "invalid argument quoting: %s" % e}], "isError": True})
                        continue
                else:
                    extra = []
                text, is_err = execute(base_argv, extra, cfg["cwd"], targs.get("timeout_s") or DEFAULT_TIMEOUT)
                reply(rid, {"content": [{"type": "text", "text": text}], "isError": is_err})
            else:
                reply(rid, {"content": [{"type": "text", "text": "unknown tool: %s" % tname}], "isError": True})
        elif method == "ping":
            reply(rid, {})
        else:
            reply(rid, error={"code": -32601, "message": "method not found: %s" % method})


if __name__ == "__main__":
    main()
