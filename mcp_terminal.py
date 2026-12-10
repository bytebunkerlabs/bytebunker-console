#!/usr/bin/env python3
"""Terminal access as an MCP server: one tool, `run`, that executes a shell
command on the console host and returns what it printed.

Stdlib only, stdio JSON-RPC 2.0, the same dialect mcp.py speaks — so it is
added like any other server (panel → Tools · MCP → "terminal" preset), or in
config.json:

  "mcp_servers": {
    "terminal": {"command": "python3", "args": ["mcp_terminal.py", "~/projects"]}
  }

The optional argument is the starting directory. The working directory then
follows the model's own `cd`s from call to call, like a real terminal. The
shell is zsh or bash on macOS and Linux, PowerShell on Windows.

Trust model: each command runs in the chat's mode (cmdbox.py). "local", the
default, is a sandbox: the starting folder writable, your tools readable, the
rest of your home folder and your keys invisible, no network. "web" adds the
network. "full" is your user with everything, chosen per chat. A command the
model asks to run outside the sandbox (outside_sandbox) runs only after you
said yes in the app or in bb. The app passes the mode with each call
(__bb_mode, __bb_outside_ok); a call without one is "local".
"""
import base64
import json
import os
import platform
import shutil
import signal
import subprocess
import sys

import cmdbox
import paths

DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600
OUTPUT_CAP = 30000          # chars handed back per call; the middle is elided
CWD_MARK = "\n<<__BB_CWD__>>"   # trailer the wrapper prints so `cd` persists

def _default_workspace():
    return os.path.join(paths.home_dir(), "workspace")


# Where commands run, and the folder a sandboxed one may write. A program that imports this module (bb
# does, for its own folder) sets both itself; the server sets them from its first argument when it starts
STATE = {"cwd": _default_workspace()}
STATE["root"] = os.path.realpath(STATE["cwd"])


def start_in(folder=None):
    """The folder this server works in. One that is not there yet is made, not refused. Only the server
    does this, when it starts: importing the module makes nothing (it once made a folder named after the
    importing program's first argument, so `bb ask ...` left a folder called ask where it was run)."""
    cwd = os.path.expanduser(folder or _default_workspace())
    try:
        os.makedirs(cwd, exist_ok=True)
    except OSError:
        pass
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    STATE["cwd"] = cwd
    STATE["root"] = os.path.realpath(cwd)

WINDOWS = os.name == "nt"
if WINDOWS:
    SHELL = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
else:
    SHELL = shutil.which("zsh") or shutil.which("bash") or "/bin/sh"
OS_NAME = {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}.get(platform.system(), platform.system())
SHELL_NAME = "PowerShell" if WINDOWS else os.path.basename(SHELL)

TOOLS = [{
    "name": "run",
    "description": (
        "Run a %s command on the console host (%s) and return its exit code, stdout "
        "and stderr. The working directory persists between calls, so `cd` works. "
        "Non-interactive: nothing can answer a prompt, so pass -y / --no-input style "
        "flags. Default timeout 60 s (timeout_s up to 600). Output beyond %d characters "
        "is elided in the middle. Commands run in a sandbox unless the user chose full access: "
        "the working folder is writable, installed tools work, the rest of the home folder and "
        "any keys are not there, and the network is off unless the user turned it on. If a "
        "command truly needs more (your ssh keys for a git push, a system-wide install), call "
        "again with outside_sandbox=true and the user is asked." % (SHELL_NAME, OS_NAME, OUTPUT_CAP)
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The command line, as you would type it."},
            "timeout_s": {"type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT,
                          "description": "Seconds to wait before the command is killed."},
            "outside_sandbox": {"type": "boolean",
                                "description": "Ask the user to run this one command outside the sandbox."},
        },
        "required": ["command"],
    },
}]


def elide(s, cap=OUTPUT_CAP):
    if len(s) <= cap:
        return s
    half = cap // 2
    return s[:half] + "\n\n[... %d characters elided ...]\n\n" % (len(s) - cap) + s[-half:]


def _from_wsl(p):
    m = __import__("re").match(r"^/mnt/([a-z])/(.*)$", p)
    return "%s:\\%s" % (m.group(1).upper(), m.group(2).replace("/", "\\")) if m else p


def _within(path, folder):
    try:
        return os.path.commonpath([os.path.realpath(path), folder]) == folder
    except ValueError:
        return False


def _said(raw):
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else (raw or "")


_TMP_LEFT = []      # (process group, temp folder) of commands that left something running


def _tidy_tmp(tmp, proc):
    """A command's temp folder is removed when no process of the command's group is left: a job it
    started and left behind still has TMPDIR there. One that stays is looked at again after each
    later command."""
    if tmp:
        if proc is not None:
            proc.poll()                         # (the shell itself, once ended, is no longer in its group)
        _TMP_LEFT.append((proc.pid if proc is not None else None, tmp))
    for item in list(_TMP_LEFT):
        group, folder = item
        if group is not None and hasattr(os, "killpg"):
            try:
                os.killpg(group, 0)
                continue                        # something of it still runs
            except ProcessLookupError:
                pass
            except OSError:
                continue
        shutil.rmtree(folder, ignore_errors=True)
        _TMP_LEFT.remove(item)


def run(args):
    cmd = str(args.get("command") or "").strip()
    if not cmd:
        return "run: command is required", True
    mode = args.get("__bb_mode") or STATE.get("mode") or "local"
    if mode not in cmdbox.MODES:
        mode = "local"
    if args.get("__bb_outside_ok"):
        mode = "full"                       # you said yes to this one command, outside the sandbox
    root = os.path.realpath(args.get("__bb_root") or STATE["root"])
    box = None if mode == "full" else cmdbox.kind()
    if mode != "full" and box is None:
        return ("this computer has no sandbox for commands%s. Run it outside the sandbox (outside_sandbox=true: "
                "the user is asked), or the user turns on full access for this chat." % (
                    " (enable WSL2 in the app's Settings to get one)" if WINDOWS else "")), True
    # The home folder is never a sandbox's writable folder (your keys are in it), nor is a folder that holds
    # it. A sandboxed command whose folder is one runs in the app's workspace instead, and its reply says
    # so first. It keeps a place of its own there: what runs outside the sandbox stays where it was.
    moved, here = "", "cwd"
    if box and cmdbox.is_home_root(root):
        root, here = _default_workspace(), "cwd_moved"
        try:
            os.makedirs(root, exist_ok=True)
        except OSError as e:
            return "run: the folder sandboxed commands run in could not be made (%s): %s" % (root, e), True
        root = os.path.realpath(root)
        if not (os.path.isdir(STATE.get(here) or "") and _within(STATE[here], root)):
            STATE[here] = root
        moved = "the home folder is not opened to sandboxed commands: this one ran in %s\n" % STATE[here]
    try:
        timeout = int(args.get("timeout_s") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(1, min(MAX_TIMEOUT, timeout))
    # The wrapper runs the command, then prints the shell's final directory
    # after a marker, so a `cd` in this call is where the next one starts.
    if WINDOWS and box != "wsl":
        # -EncodedCommand: no quoting rules to get wrong on the way in
        script = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n%s\n$__ok = $?\n"
                  "$__rc = if ($__ok) { 0 } elseif ($LASTEXITCODE -is [int] -and $LASTEXITCODE -ne 0) { $LASTEXITCODE } else { 1 }\n"
                  "[Console]::Out.Write(\"`n<<__BB_CWD__>>\" + (Get-Location).ProviderPath)\nexit $__rc" % cmd)
        argv = [SHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
        extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "encoding": "utf-8"}
    else:
        script = "%s\n__rc=$?\nprintf '\\n<<__BB_CWD__>>%%s' \"$PWD\"\nexit $__rc" % cmd
        argv = [SHELL, "-c", script]
        extra = {"start_new_session": True}
    env = None
    cwd = STATE[here]
    tmp = None
    if box:
        if box == "wsl":
            script = "cd %s 2>/dev/null; %s" % (cmdbox._q(cmdbox.wsl_path(cwd)), script)
            argv, extra = ["bash", "-c", script], {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        elif box == "bwrap":
            argv = [argv[0], "-c", "cd %s 2>/dev/null; %s" % (cmdbox._q(cwd), script)]
        wrapped = cmdbox.wrap(argv, root, mode, with_tmp=True)
        if wrapped is None:
            return "no sandbox here for this command", True
        argv, env, tmp = wrapped
        if box == "wsl":
            cwd = None
    extra.pop("encoding", None)
    proc = None
    try:
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=env, **extra
            )
        except OSError as e:
            return "run: could not start the shell: %s" % e, True
        try:
            out_raw, err_raw = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if WINDOWS:
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=5,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except Exception:   # noqa: BLE001
                    pass
                proc.kill()
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except OSError:
                    proc.kill()
            try:
                out_raw, err_raw = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired as e:
                # a process that left the group still holds the pipe: what the command said before the
                # kill was read all the same (the library hands it over as bytes, where it kept any)
                out_raw, err_raw = _said(e.stdout), _said(e.stderr)
                if not WINDOWS:                 # (there a thread of the library's is still reading them)
                    proc.stdout.close()
                    proc.stderr.close()
                    proc.poll()
            except Exception:   # noqa: BLE001
                out_raw, err_raw = "", ""
            text = moved + "killed after %ds (timeout_s)\n" % timeout
            if (out_raw or "").strip():
                text += "--- stdout ---\n" + elide(out_raw)
            if (err_raw or "").strip():
                text += "\n--- stderr ---\n" + elide(err_raw)
            return text, True
    finally:
        _tidy_tmp(tmp, proc)
    stdout = out_raw or ""
    i = stdout.rfind(CWD_MARK)
    if i >= 0:
        new_cwd = stdout[i + len(CWD_MARK):].strip()
        stdout = stdout[:i]
        if box == "wsl":
            new_cwd = _from_wsl(new_cwd)
        if new_cwd and os.path.isdir(new_cwd):
            STATE[here] = new_cwd
    text = moved + "exit %d  (cwd: %s%s)\n" % (proc.returncode, STATE[here], "" if mode == "full" else
                                                 ", sandboxed%s" % (", web" if mode == "web" else ", no network"))
    if stdout.strip():
        text += "--- stdout ---\n" + elide(stdout)
    if (err_raw or "").strip():
        text += ("\n" if stdout.strip() else "") + "--- stderr ---\n" + elide(err_raw)
    return text, proc.returncode != 0


def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result if result is not None else {}
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    start_in(sys.argv[1] if len(sys.argv) > 1 else None)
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
            continue   # notifications need no answer
        if method == "initialize":
            reply(rid, {
                "protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bytebunker-terminal", "version": "1"},
            })
        elif method == "tools/list":
            reply(rid, {"tools": TOOLS})
        elif method == "tools/call":
            if params.get("name") != "run":
                reply(rid, {"content": [{"type": "text", "text": "unknown tool: %s" % params.get("name")}],
                            "isError": True})
                continue
            text, is_err = run(params.get("arguments") or {})
            reply(rid, {"content": [{"type": "text", "text": text}], "isError": is_err})
        elif method == "ping":
            reply(rid, {})
        else:
            reply(rid, error={"code": -32601, "message": "method not found: %s" % method})


if __name__ == "__main__":
    main()
