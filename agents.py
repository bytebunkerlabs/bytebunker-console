"""Launch and observe the agent harness from the console — safely.

The console is the CONTROL plane. It never runs agent code itself. When you
launch a goal, the harness (bytebunker-agents) runs on a separate AGENT host,
and the models it calls run on the Sparks (the MODEL plane). Three planes,
which is what NVIDIA's agentic-safety guidance means by separating how agents
execute from how they reach data and tools, and by keeping monitoring
independent of the host that runs the agents.

This module only builds the launch command and streams the process output. It
refuses to run unless `agents.enabled` is true AND a harness directory is set,
so the feature is inert until you deliberately point it at a worker host.

Config (config.json):

    "agents": {
      "enabled": false,               // master switch; false = inert
      "ssh": "worker",         // agent host over SSH; "" = run locally (NOT isolated)
      "dir": "~/bytebunker-harness",  // the harness checkout on that host
      "python": "uv run",             // launcher; "uv run" or e.g. "python3"
      "script": "scripts/run_master.py"
    }
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
import time


class AgentConfigError(Exception):
    pass


def agent_cfg(CFG):
    return CFG.get("agents") or {}


def agent_timeout(CFG):
    """Wall-clock cap on one goal, 5 min to 24 h (run_timeout_s, 1 h by default; the master wraps up at 70%)."""
    try:
        return max(300, min(86400, int(agent_cfg(CFG).get("run_timeout_s") or 3600)))
    except (TypeError, ValueError):
        return 3600


def status(CFG):
    a = agent_cfg(CFG)
    ssh = (a.get("ssh") or "").strip()
    return {
        "enabled": bool(a.get("enabled")),
        "mode": "ssh" if ssh else "local",
        "host": ssh or "this machine",
        "dir": a.get("dir") or "",
        "isolated": bool(ssh),           # local == same host as the console: not isolated
        "configured": bool(a.get("dir")),
    }


EXTRA_SSH = []      # set by the server: host keys this app pinned, beside yours (racks.Keys)


def ssh_base():
    return ["ssh", "-o", "BatchMode=yes"] + EXTRA_SSH


def ssh_available():
    """The OpenSSH client: built into macOS and Linux; an optional feature
    on Windows 10/11 (Settings > Apps > Optional features > OpenSSH Client)."""
    import shutil
    import sys as _sys
    if shutil.which("ssh"):
        return True
    return _sys.platform == "win32" and os.path.exists(r"C:\Windows\System32\OpenSSH\ssh.exe")


def test_worker(ssh, directory, python="uv run", script="scripts/run_master.py"):
    """Can this console start the harness on that host? One ssh round trip
    that reports what is there; nothing is installed or changed."""
    if not ssh_available():
        return {"ok": False, "error": "no ssh client on this machine" + (
            ": install it from Settings > Apps > Optional features > OpenSSH Client" if os.name == "nt" else "")}
    d = directory or "~/bytebunker-harness"
    try:
        lwords = shlex.split(python or "uv run")
    except ValueError:
        lwords = (python or "uv run").split()
    lbin = (lwords or ["uv"])[0]
    probe = ("cd %s 2>/dev/null || { echo NO_DIR; exit 0; }; "
             "test -f %s && echo HARNESS_OK || echo NO_HARNESS; "
             "(command -v podman || command -v docker) >/dev/null 2>&1 && echo RUNTIME_OK || echo NO_RUNTIME; "
             "%s --version >/dev/null 2>&1 && echo LAUNCHER_OK || echo NO_LAUNCHER; "
             "echo FLAGS: $(grep -o -E -- '--(goal-id|proto|spec|timeout-s|court)' %s 2>/dev/null | sort -u | tr '\\n' ' ')"
             "$([ -f src/bytebunker_agents/harness/tool_broker.py ] && echo ' --access')"
             "$([ -f src/bytebunker_agents/harness/engine_pool.py ] && echo ' --pool')"
             "$(grep -q plan_effort src/bytebunker_agents/runspec.py 2>/dev/null && echo ' --plan')"
             "$(grep -q agent_context src/bytebunker_agents/runspec.py 2>/dev/null && "
             "grep -q proto_key src/bytebunker_agents/runspec.py 2>/dev/null && echo ' --agentctx'); "
             "uname -sm") % (_rq(d), shlex.quote(script), _lq(lbin), shlex.quote(script))
    try:
        r = subprocess.run(ssh_base() + ["-o", "ConnectTimeout=8", ssh, probe],
                           capture_output=True, text=True, timeout=30)
    except Exception as e:   # noqa: BLE001
        return {"ok": False, "error": "ssh failed: %s" % str(e)[:160]}
    out = (r.stdout or "").strip()
    if r.returncode != 0 and not out:
        err = (r.stderr or "no answer").strip()[-200:]
        if "Host key verification failed" in err:
            err += (" This machine has not verified %s's host key yet. Connect once from a terminal "
                    "(ssh %s), check the fingerprint and accept it, then test again." % (ssh, ssh))
        elif "Permission denied" in err:
            err += " Add this machine's public key to the worker's ~/.ssh/authorized_keys (ssh-copy-id %s)." % ssh
        return {"ok": False, "error": "ssh %s: %s" % (ssh, err)}
    checks = {"reachable": True, "harness": "HARNESS_OK" in out, "container runtime": "RUNTIME_OK" in out,
              "launcher (%s)" % lbin: "LAUNCHER_OK" in out}
    if "NO_DIR" in out:
        checks["harness"] = False
    system = out.splitlines()[-1] if out and "_OK" not in out.splitlines()[-1] and "NO_" not in out.splitlines()[-1] else ""
    flags = next((l[6:] for l in out.splitlines() if l.startswith("FLAGS:")), "")
    return {"ok": all(checks.values()), "checks": checks, "system": system, "harness": _caps_from(flags)}


def _caps_from(text):
    """What a harness's run_master.py understands, from its own text."""
    return {"goal_id": "--goal-id" in text, "proto2": "--proto" in text, "spec": "--spec" in text,
            "timeout": "--timeout-s" in text, "court": "--court" in text, "access": "--access" in text,
            "pool": "--pool" in text, "plan": "--plan" in text, "agent": "--agentctx" in text,
            "checked": round(time.time())}


# The Sultan's court as the harness defines it (slaves/archetypes.py): what
# Agents > Settings > Court shows and starts from. The court a person sets
# (config agents.court) travels with each run in the spec; a harness that
# knows --court applies it. "suggest" is a name in the court's own idiom.
COURT_DEFAULTS = [
    {"id": "minion", "suggest": "", "tier": "doer", "thinking": False, "network": True, "max_tokens": 2000,
     "timeout_s": 600, "what": "Fast worker for one well-defined task; many run in parallel."},
    {"id": "wazir", "suggest": "", "tier": "thinking", "thinking": True, "network": True, "max_tokens": 8000,
     "timeout_s": 1800, "what": "The Sultan's advisor: deep thinking for hard or ambiguous questions; plans and judges. One at a time."},
    {"id": "malikah", "suggest": "", "tier": "thinking", "thinking": True, "network": True, "max_tokens": 6000,
     "timeout_s": 1500, "what": "The queen: final judgment on the report before you see it; approves or sends it back."},
    {"id": "researcher", "suggest": "alim", "tier": "doer", "thinking": False, "network": True, "max_tokens": None,
     "timeout_s": None, "what": "Research on the web; every finding cites its source."},
    {"id": "verifier", "suggest": "qazi", "tier": "doer", "thinking": False, "network": False, "max_tokens": None,
     "timeout_s": None, "what": "Skeptic: audits another worker's answer against its evidence."},
    {"id": "internet_agent", "suggest": "qasid", "tier": "doer", "thinking": False, "network": True, "max_tokens": None,
     "timeout_s": None, "what": "Fetches and distills online content."},
    {"id": "coder", "suggest": "mimar", "tier": "doer", "thinking": False, "network": False, "max_tokens": None,
     "timeout_s": None, "what": "Writes and changes code in the workspace; runs it to check."},
    {"id": "analyst", "suggest": "daftardar", "tier": "doer", "thinking": False, "network": False, "max_tokens": None,
     "timeout_s": None, "what": "Read-only analysis of the workspace; changes nothing."},
    {"id": "general", "suggest": "khadim", "tier": "doer", "thinking": False, "network": False, "max_tokens": None,
     "timeout_s": None, "what": "General work: read, write, run commands in its workspace."},
    {"id": "khazin", "suggest": "", "tier": "doer", "thinking": False, "network": False, "max_tokens": None,
     "timeout_s": 2700, "needs_access": True,
     "what": "Keeper of the treasury: reads the data you give it (folders, MCP tools) and answers from it; "
             "never has network. Works in chunks, in parallel; results land as files for the others."},
]
COURT_ROLE_KEYS = ("display", "description", "enabled", "base", "network", "thinking", "max_tokens", "timeout_s",
                   "max_attempts", "default_depth", "brief_suffix", "data", "mcp", "write_tools")
_SERVER_ID = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,31}$")
_COURT_ID = __import__("re").compile(r"^[a-z][a-z0-9_-]{0,31}$")


def clean_court(raw):
    """A court from the Agents screen, kept to what the harness accepts;
    ValueError names the first problem."""
    if not isinstance(raw, dict):
        raise ValueError("expected an object")
    ids = {r["id"] for r in COURT_DEFAULTS}
    roles = {}
    for rid, r in (raw.get("roles") or {}).items():
        if not _COURT_ID.match(str(rid)):
            raise ValueError("a role id is lower-case letters, digits, - or _: %r" % rid)
        if not isinstance(r, dict):
            raise ValueError("role %s: expected an object" % rid)
        out = {}
        for k in COURT_ROLE_KEYS:
            if k not in r or r[k] in (None, ""):
                continue
            v = r[k]
            if k in ("data", "mcp", "write_tools"):
                if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                    raise ValueError("role %s: %s is a list of names" % (rid, k))
                if v:
                    out[k] = sorted(set(x.strip() for x in v))
            elif k in ("enabled", "network", "thinking"):
                out[k] = bool(v)
            elif k in ("max_tokens", "timeout_s", "max_attempts"):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ValueError("role %s: %s must be a whole number" % (rid, k))
                if v <= 0:
                    raise ValueError("role %s: %s must be positive" % (rid, k))
                out[k] = v
            elif k == "default_depth":
                if v not in ("quick", "standard", "deep"):
                    raise ValueError("role %s: depth is quick, standard or deep" % rid)
                out[k] = v
            else:
                out[k] = str(v)[:2000 if k == "brief_suffix" else 300]
        if rid not in ids and out.get("base") not in ids:
            raise ValueError("new role %s needs a base: one of %s" % (rid, ", ".join(sorted(ids))))
        if rid in ids:
            out.pop("base", None)
        if out:
            roles[rid] = out
    con = {}
    for k in ("max_concurrent_slaves", "max_slaves_per_goal"):
        v = (raw.get("concurrency") or {}).get(k)
        if v not in (None, ""):
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError("%s must be a whole number" % k)
            if v <= 0:
                raise ValueError("%s must be positive" % k)
            con[k] = v
    court = {"roles": roles}
    if con:
        court["concurrency"] = con
    access = _clean_access(raw.get("access") or {})
    if access["folders"] or access["mcp_servers"]:
        court["access"] = access
    defaults = {r["id"]: r for r in COURT_DEFAULTS}
    for rid, r in roles.items():
        if not (r.get("data") or r.get("mcp") or r.get("write_tools")):
            continue
        for f in r.get("data") or []:
            if f not in access["folders"]:
                raise ValueError("role %s reads folder %r, which is not under Access" % (rid, f))
        for g in (r.get("mcp") or []) + (r.get("write_tools") or []):
            if "__" not in g or g.split("__", 1)[0] not in access["mcp_servers"]:
                raise ValueError("role %s: %r is not a tool of a server shared with agents" % (rid, g))
        base = defaults.get(rid) or defaults.get(r.get("base")) or {}
        if r.get("network") or (base.get("network") and r.get("network") is not False):
            raise ValueError("%s uses the network, so it cannot also hold data (the data could leave): "
                             "give the data to khazin, analyst or a role of your own without network" % rid)
    return court


def role_uses_network(rid, r=None):
    """Whether a court role has network access (default table + override): such a role never holds data."""
    r = r if isinstance(r, dict) else {}
    defaults = {d["id"]: d for d in COURT_DEFAULTS}
    base = defaults.get(rid) or defaults.get(r.get("base")) or {}
    return bool(r.get("network") or (base.get("network") and r.get("network") is not False))


def server_names(v):
    """The names in the court's shared MCP servers: a list of names is what the app writes. A file from
    before could hold an object of server settings (its keys are the names; the settings themselves come
    from the app's own MCP servers by name), and a hand could write one name as a string."""
    if isinstance(v, dict):
        v = list(v)
    elif isinstance(v, str):
        v = [v]
    elif not isinstance(v, (list, tuple)):
        return []
    return [str(x).strip() for x in v if isinstance(x, str) and str(x).strip()]


def _clean_access(a):
    """Access: folders on the worker by name, and the names of this app's MCP servers shared with agents."""
    if not isinstance(a, dict):
        raise ValueError("access: expected an object")
    folders = {}
    for n, p in (a.get("folders") or {}).items():
        n, p = str(n).strip(), str(p or "").strip()
        if not _COURT_ID.match(n):
            raise ValueError("folder name %r: lower-case letters, digits, - or _" % n)
        if not (p.startswith("/") or p.startswith("~")):
            raise ValueError("folder %s: a full path on the worker (/... or ~/...)" % n)
        folders[n] = p
    servers = sorted(set(server_names(a.get("mcp_servers"))))
    for n in servers:
        if not _SERVER_ID.match(n):
            raise ValueError("MCP server %r cannot be shared with agents: its name must be letters, digits or -" % n)
    return {"folders": folders, "mcp_servers": servers}


def court_for_run(court, caps, mcp_servers):
    """The court as this worker's harness takes it: access expanded with the shared MCP servers'
    definitions (their settings travel in the run's spec, never on a command line); an older
    harness gets it without data, tools or the khazin."""
    import copy
    c = copy.deepcopy(court or {})
    if not caps.get("access"):
        c.pop("access", None)
        for rid in list((c.get("roles") or {})):
            for k in ("data", "mcp", "write_tools"):
                c["roles"][rid].pop(k, None)
            if rid == "khazin" or not c["roles"][rid]:
                c["roles"].pop(rid, None)
        return c
    acc = c.get("access") or {}
    defs = {}
    for n in server_names(acc.get("mcp_servers")):
        sv = (mcp_servers or {}).get(n)
        if not sv or not sv.get("command"):
            continue
        env = sv.get("env") if isinstance(sv.get("env"), dict) else {}
        defs[n] = {"command": sv["command"], "args": list(sv.get("args") or []), "env": dict(env)}
    if acc:
        c["access"] = {"folders": dict(acc.get("folders") or {}), "mcp_servers": defs}
    return c


def shareable_mcp(mcp_servers):
    """This app's MCP servers agents could use: the app's own built-ins (terminal, jobs) stay here."""
    from mcp import BUILTIN_SCRIPTS
    out = []
    for n, sv in sorted((mcp_servers or {}).items()):
        words = [sv.get("command") or ""] + [a for a in (sv.get("args") or []) if isinstance(a, str)]
        if any(os.path.basename(w) in BUILTIN_SCRIPTS for w in words):
            continue
        out.append({"name": n, "command": sv.get("command") or "", "ok_name": bool(_SERVER_ID.match(n)),
                    "enabled": sv.get("enabled", True)})
    return out


CAPS_TTL_S = 3600      # a worker over ssh is asked again after this long: a harness updated there by hand is seen within the hour
CAPS_RETRY_S = 600     # ... and one that did not answer is not asked again at every goal
_caps_failed = {}      # ssh -> when asking last failed


def caps_asked(ssh):
    """Whether this worker was asked before and did not answer."""
    return ssh in _caps_failed


def caps_due(CFG):
    """Whether a worker over ssh is to be asked what its harness can do: nothing is known or it
    is over an hour old, and it was not asked in vain in the last ten minutes (also when
    nothing is known at all: a worker that is away is not asked at every look)."""
    a = agent_cfg(CFG)
    ssh = (a.get("ssh") or "").strip()
    if not ssh:
        return True
    cached, now = a.get("harness") or {}, time.time()
    if now - _caps_failed.get(ssh, 0) < CAPS_RETRY_S:
        return False
    return not cached or now - (cached.get("checked") or 0) >= CAPS_TTL_S


def harness_caps(CFG, refresh=False):
    """The worker's harness abilities, remembered in config (agents.harness). A worker over ssh
    is asked when nothing is known, when what is known is over an hour old, and by Test and Work
    here; one that cannot be reached keeps what was known. An older harness gets the old flags."""
    a = agent_cfg(CFG)
    script = (a.get("script") or "scripts/run_master.py").strip()
    directory = (a.get("dir") or "").strip()
    ssh = (a.get("ssh") or "").strip()
    # a harness on this computer is read every time, a few file reads, so updating it is seen at once
    cached = a.get("harness") or {}
    # (with nothing known the worker is asked: this is a goal about to start there, or Test. What must not
    # wait on a worker at every look, the dispatcher, asks through the server's agents_caps_known)
    if ssh and cached and not refresh and not caps_due(CFG):
        return cached
    text = ""
    try:
        if ssh:
            # a harness with the tool broker takes access (data and MCP tools for a role)
            probe = ("cd %s && { grep -o -E -- '--(goal-id|proto|spec|timeout-s|court)' %s 2>/dev/null; "
                     "[ -f src/bytebunker_agents/harness/tool_broker.py ] && echo --access; "
                     "[ -f src/bytebunker_agents/harness/engine_pool.py ] && echo --pool; "
                     "grep -q plan_effort src/bytebunker_agents/runspec.py 2>/dev/null && echo --plan; "
                     "grep -q agent_context src/bytebunker_agents/runspec.py 2>/dev/null && "
                     "grep -q proto_key src/bytebunker_agents/runspec.py 2>/dev/null && echo --agentctx; } | sort -u") % (
                _rq(directory or "~/bytebunker-harness"), shlex.quote(script))
            r = subprocess.run(ssh_base() + ["-o", "ConnectTimeout=8", ssh, probe],
                               capture_output=True, text=True, timeout=20)
            if r.returncode != 0 and not (r.stdout or "").strip():
                # it could not be asked just now (ssh, or its folder): what was known stands
                _caps_failed[ssh] = time.time()
                return cached
            _caps_failed.pop(ssh, None)
            text = r.stdout
        else:
            with open(os.path.join(os.path.expanduser(directory), script), encoding="utf-8", errors="replace") as f:
                text = f.read()
            for name, flag in (("tool_broker.py", "--access"), ("engine_pool.py", "--pool")):
                if os.path.isfile(os.path.join(os.path.expanduser(directory), "src", "bytebunker_agents", "harness",
                                               name)):
                    text += "\n" + flag
            try:
                with open(os.path.join(os.path.expanduser(directory), "src", "bytebunker_agents", "runspec.py"),
                          encoding="utf-8", errors="replace") as f:
                    spec_src = f.read()
                if "plan_effort" in spec_src:
                    text += "\n--plan"
                # (a harness knows agents when it takes their context and signs its protocol lines with
                # the run's key: one with the first and not the second is treated as one from before agents)
                if "agent_context" in spec_src and "proto_key" in spec_src:
                    text += "\n--agentctx"
            except OSError:
                pass
    except Exception:   # noqa: BLE001 - unknown means the old flags
        if ssh:
            _caps_failed[ssh] = time.time()
        return cached if ssh else {}
    a["harness"] = _caps_from(text)
    return a["harness"]


def build_command(CFG, goal, run_id=None, spec_len=0, spec_path=None, caps=None, wrap_file=None,
                  instructions=None, master_name=None, timeout_s=None, models=None):
    """Return an argv list to spawn. Raises AgentConfigError when the feature
    is off or unconfigured. The goal is never interpolated into a shell
    unquoted: locally it is its own argv element; over SSH it is shlex-quoted
    inside the single remote command string. instructions, master_name,
    timeout_s and models ({master, thinking, fast}) are this one run's own (a
    persistent agent's goal)."""
    a = agent_cfg(CFG)
    if not a.get("enabled"):
        raise AgentConfigError(
            "agents are disabled. Set agents.enabled and agents.dir in config.json, "
            "pointing at a dedicated worker host — not a Spark and not this console.")
    goal = (goal or "").strip()
    if not goal:
        raise AgentConfigError("a goal is required")
    if len(goal) > 8000:
        raise AgentConfigError("goal too long")
    directory = (a.get("dir") or "").strip()
    if not directory:
        raise AgentConfigError("agents.dir is not set")
    launcher = (a.get("python") or "uv run").strip()
    script = (a.get("script") or "scripts/run_master.py").strip()
    ssh = (a.get("ssh") or "").strip()
    # what this harness understands (an older one gets only --goal): the
    # goal named by the console's run id, a deadline of its own, structured
    # events, and this run's models in a spec that never sits on a command line
    caps = caps if caps is not None else (a.get("harness") or {})
    extra = []
    if caps.get("goal_id") and run_id and re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", run_id):
        extra += ["--goal-id", run_id]
    if caps.get("timeout"):
        extra += ["--timeout-s", str(max(60, int(timeout_s or agent_timeout(CFG)) - 30))]
    if caps.get("proto2"):
        extra += ["--proto", "2"]
    if caps.get("spec") and spec_path and not ssh:
        extra += ["--spec", spec_path]

    # The master's persona travels as env so the harness picks it up without
    # editing the worker's yaml. Only set when non-empty.
    # Python block-buffers stdout when it is a pipe, so the master's narration
    # arrived in one lump at exit (or never, if the run was stopped). Unbuffered
    # makes it stream line by line, which is the point of watching a run.
    envs = {"PYTHONUNBUFFERED": "1"}
    if wrap_file:
        envs["BYTEBUNKER_WRAP_FILE"] = wrap_file      # local: the app writes it when you press Wrap up
    name = (master_name if master_name is not None else a.get("master_name") or "").strip()
    if name:
        envs["BYTEBUNKER_MASTER_NAME"] = name
    said = (instructions if instructions is not None else a.get("master_instructions") or "").strip()
    if said:
        envs["BYTEBUNKER_MASTER_INSTRUCTIONS"] = said[:60000]
    # which engine each role uses, for a harness that takes no run spec (one that does reads them in the
    # spec and is handed none here): this run's own choice, which a persistent agent's router made. It
    # overrides the worker's config.yaml for this run only; the router's id@gateway goes by its id. The
    # app's roles never travel this way: a harness that old keeps its own config
    for env, role in (("BYTEBUNKER_MASTER_MODEL", "master"), ("BYTEBUNKER_THINKING_MODEL", "thinking"),
                      ("BYTEBUNKER_SLAVE_MODEL", "fast")):
        chosen = str((models or {}).get(role) or "").strip()
        if chosen:
            envs[env] = chosen.rsplit("@", 1)[0] if "@" in chosen else chosen

    if ssh:
        # one remote command string; every interpolated value is quoted. A
        # leading ~/ is kept outside the quotes so the remote shell still
        # expands it to the worker's home — shlex.quote would otherwise quote
        # the ~ and cd would look for a literal "~" directory.
        if directory == "~":
            qdir = "~"
        elif directory.startswith("~/"):
            qdir = "~/" + shlex.quote(directory[2:])
        else:
            qdir = shlex.quote(directory)
        # setsid execs a COMMAND, so env assignments must go through `env`
        # rather than as a shell prefix (setsid would try to run "VAR=x").
        env_prefix = ("env " + "".join("%s=%s " % (k, shlex.quote(v)) for k, v in envs.items())) if envs else ""
        # Wrap up, over ssh: the app writes "wrapup" on the run's stdin; the sidecar puts it in a
        # file the master checks each round (a harness that predates it never looks)
        env_prefix = (env_prefix or "env ") + 'BYTEBUNKER_WRAP_FILE="$WRAPF" '
        try:
            lwords = shlex.split(launcher) or ["uv", "run"]
        except ValueError:
            lwords = launcher.split() or ["uv", "run"]
        qlauncher = " ".join(_lq(w) for w in lwords)
        launch = "%s%s %s --goal %s%s%s" % (env_prefix, qlauncher, shlex.quote(script), shlex.quote(goal),
                                          "".join(" " + shlex.quote(x) for x in extra),
                                          ' --spec "$SPEC"' if caps.get("spec") and spec_len else "")
        # Killing the local ssh does NOT stop the remote harness — without a
        # tty the remote command just keeps running, and its slaves with it
        # (measured: two masters and their researchers still alive an hour
        # after their streams were closed). So the harness runs in its own
        # process group under setsid, and a sidecar watches our stdin: when
        # the console closes it (Stop, or a client that went away) the whole
        # group gets TERM, then KILL. podman forwards TERM into the container.
        # bash (the worker's login shell) gives a backgrounded command stdin
        # from /dev/null when job control is off, so a backgrounded `cat`
        # would see EOF at once and kill the run a second in (measured). The
        # real stdin is saved on fd 3 first and handed to the sidecar
        # explicitly; the harness itself correctly gets /dev/null.
        # a spec (it holds keys) comes first on stdin, exactly spec_len bytes,
        # into a 0600 file the run reads and the wrapper deletes; the rest of
        # stdin is the stop channel, as before
        spec_in = ('SPEC=$(mktemp) && chmod 600 "$SPEC" && head -c %d <&3 > "$SPEC"; ' % int(spec_len)
                   if caps.get("spec") and spec_len else "")
        trap = 'trap \'rm -f "$SPEC" "$WRAPF"\' EXIT HUP INT TERM; ' if spec_in else 'trap \'rm -f "$WRAPF"\' EXIT HUP INT TERM; '
        remote = ("cd %s || exit 1; exec 3<&0; " + spec_in + "WRAPF=$(mktemp); " + trap +
                  "if command -v setsid >/dev/null 2>&1; then setsid %s & "
                  "else %s & fi; CPID=$!; "
                  "( while IFS= read -r l <&3; do [ \"$l\" = wrapup ] && echo 1 > \"$WRAPF\"; done; "
                  "kill -TERM -- -$CPID 2>/dev/null; kill -TERM $CPID 2>/dev/null; "
                  "sleep 8; kill -KILL -- -$CPID 2>/dev/null; kill -KILL $CPID 2>/dev/null; "
                  # belt and braces: any slave container the dead harness left behind
                  "for rt in podman docker; do command -v $rt >/dev/null 2>&1 && "
                  "$rt ps -q --filter label=bytebunker.pgid=$CPID 2>/dev/null | xargs -r $rt kill >/dev/null 2>&1; done"
                  " ) >/dev/null 2>&1 & "
                  # the run is over: quiet the shell before the sidecar goes, or
                  # its "Terminated" notice lands in the transcript
                  "SIDE=$!; wait $CPID; RC=$?; exec 2>/dev/null; pkill -P $SIDE; kill $SIDE; "
                  + ('rm -f "$SPEC"; ' if spec_in else "") + 'rm -f "$WRAPF"; exit $RC'
                  ) % (qdir, launch, launch)
        return ssh_base() + ["-o", "ConnectTimeout=15", ssh, remote]

    # local: the app holds the run's stdin open; when the app quits the pipe
    # closes and the goal stops cleanly (a harness that predates this ignores it)
    envs["BYTEBUNKER_STOP_ON_EOF"] = "1"
    # local: no shell, goal is a discrete argv element; env via a leading `env`.
    # The app's own BYTEBUNKER_CONFIG names its config.json; the harness reads the
    # same variable first, so a run on this computer would load the app's file
    # (no llm.base_url, exit 2). Unset, the harness finds its config/config.yaml.
    env_argv = ["env", "-u", "BYTEBUNKER_CONFIG"] + ["%s=%s" % (k, v) for k, v in envs.items()]
    return env_argv + shlex.split(launcher) + [script, "--goal", goal] + extra


def recent_slaves(CFG, limit=40, goal_id=None):
    """Read the harness's per-spawn trajectory log so the console can show what
    each agent (slave) actually did. Returns {ok, slaves:[...]} or {ok:False}.
    Read-only tail; never blocks a launch."""
    import json as _json
    a = agent_cfg(CFG)
    directory = (a.get("dir") or "").strip()
    if not directory:
        return {"ok": False, "error": "agents.dir not set"}
    ssh = (a.get("ssh") or "").strip()
    rel = "trajectories/spawns.jsonl"
    # Running slaves stream events to their host-mounted task dir
    # (/tmp/bb-<role>-<id>-*/events.jsonl); files touched in the last 30 min
    # are read too, so a slave shows up WHILE it works, not only after.
    # The goal on screen: the one the console's run named (BB_RUN), else the
    # newest goal directory (a harness too old to name its goal). A task dir
    # is bb-<slave id>-<random>, and a slave id (<role>-<hex>) can hold
    # dashes ("deep-researcher-1a2b3c4d"): strip the prefix and the random
    # suffix, never cut by field. podman or docker: whichever is there.
    if goal_id and re.match(r"^[A-Za-z0-9._-]{1,80}$", goal_id):
        pick_goal = "G={dir}/trajectories/%s/; " % goal_id
    else:
        pick_goal = ("G=$(ls -td {dir}/trajectories/agents-*/ {dir}/trajectories/goal-*/ "
                     "{dir}/trajectories/g-*/ 2>/dev/null | head -1); ")
    live_cmd = ("echo ===MASTER===; " + pick_goal +
                "[ -n \"$G\" ] && tail -n 14 \"$G/master.jsonl\" 2>/dev/null; "
                # the goal's answer: what was asked, the master's final answer, how it ended
                "echo ===ANSWER===; [ -n \"$G\" ] && grep -h -E '\"type\": \"(goal_accepted|final_answer|run_end)\"' "
                "\"$G/events.jsonl\" 2>/dev/null | tail -n 4; "
                "echo ===LIVE===; RUNNING=\" $( (podman ps --format '{{.Names}}'; docker ps --format '{{.Names}}') 2>/dev/null | tr '\\n' ' ') \"; "
                "for f in $(find /tmp/ -maxdepth 2 -name events.jsonl -mmin -60 -path '*/bb-*' 2>/dev/null | head -12); do "
                "n=$(basename $(dirname $f)); n=${n#bb-}; n=${n%-*}; case \"$RUNNING\" in *\" $n \"*) echo \"### $f\"; tail -n 10 \"$f\";; esac; done")
    if ssh:
        d = directory
        if d == "~":
            qd = "~"
        elif d.startswith("~/"):
            qd = "~/" + shlex.quote(d[2:])
        else:
            qd = shlex.quote(d)
        remote = "tail -n %d %s/%s 2>/dev/null; %s" % (int(limit), qd, rel, live_cmd.replace("{dir}", qd))
        cmd = ssh_base() + ["-o", "ConnectTimeout=12", ssh, remote]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
        except (subprocess.TimeoutExpired, OSError) as e:
            return {"ok": False, "error": str(e)[:150]}
    else:
        import os
        path = os.path.join(os.path.expanduser(directory), rel)
        try:
            with open(path, encoding="utf-8") as f:
                out = "".join(f.readlines()[-limit:])
        except OSError as e:
            return {"ok": False, "error": str(e)[:150]}
        try:
            out += subprocess.run(["sh", "-c", live_cmd.replace("{dir}", shlex.quote(os.path.expanduser(directory)))],
                                  capture_output=True, text=True, timeout=10).stdout
        except (subprocess.TimeoutExpired, OSError):
            pass
    spawn_part, _, rest = out.partition("===MASTER===")
    master_part, _, rest = rest.partition("===ANSWER===")
    answer_part, _, live_part = rest.partition("===LIVE===")
    answer = {}
    for line in answer_part.splitlines():
        try:
            e = _json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        answer.setdefault("goal_id", e.get("goal_id"))
        if e.get("type") == "goal_accepted":
            answer.update(goal=(e.get("text") or "")[:2000], started=e.get("ts"))
        elif e.get("type") == "final_answer":
            answer.update(text=(e.get("text") or "")[:20000], ts=e.get("ts"), draft=bool(e.get("draft")))
        elif e.get("type") == "run_end":
            answer.update(outcome=e.get("outcome"), reason=e.get("reason"), ended=e.get("ts"),
                          elapsed_s=e.get("elapsed_s"))
            if e.get("answer") and not answer.get("text"):
                answer["text"] = e["answer"][:20000]
    master = []
    for line in master_part.splitlines():
        try:
            e = _json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            master.append({k: (v[:200] if isinstance(v, str) else v) for k, v in e.items() if k != "brief"})
    live = []
    cur = None
    for line in live_part.splitlines():
        if line.startswith("### "):
            path = line[4:].strip()
            base = path.split("/")[-2] if "/" in path else path      # bb-<slave id>-<random>
            name = base[3:].rsplit("-", 1)[0] if base.startswith("bb-") and base.count("-") >= 2 else base
            cur = {"name": name, "path": path, "events": []}
            live.append(cur)
            continue
        if cur is None:
            continue
        try:
            e = _json.loads(line)
        except ValueError:
            continue
        cur["events"].append({k: (v if not isinstance(v, str) else v[:160]) for k, v in e.items()})
    slaves = []
    for line in spawn_part.splitlines():
        try:
            r = _json.loads(line)
        except ValueError:
            continue
        fr = r.get("final_result") or {}
        ans = fr.get("answer") if isinstance(fr, dict) else ""
        slaves.append({
            "id": r.get("slave_id"), "goal": r.get("goal_id"),
            "role": r.get("role"), "depth": r.get("depth"),
            "brief": (r.get("brief") or "")[:200], "success": r.get("success"),
            "tokens": r.get("tokens"), "network": r.get("network_granted"),
            "answer": (ans or "")[:400], "error": (r.get("error") or "")[:200],
            "ts": r.get("timestamp"), "engine": r.get("engine"), "model": r.get("model"),
        })
    return {"ok": True, "slaves": slaves[::-1], "live": live, "master": master, "answer": answer or None}


_SLAVE_ID = __import__("re").compile(r"^[A-Za-z0-9_-]{1,64}$")


def slave_detail(CFG, slave_id):
    """Everything the harness has about one slave: its spawn record (brief,
    answer, evidence, unknowns, confidence, tokens, error) and its full
    event timeline — the tracer file for a finished slave, the live
    events.jsonl in its task dir for a running one. The console shows this
    when you click an agent."""
    import json as _json, os
    if not _SLAVE_ID.match(slave_id or ""):
        return {"ok": False, "error": "bad slave id"}
    a = agent_cfg(CFG)
    directory = (a.get("dir") or "").strip()
    if not directory:
        return {"ok": False, "error": "agents.dir not set"}
    sid = slave_id
    script = (
        "cd %s 2>/dev/null; grep -F '\"slave_id\": \"%s\"' trajectories/spawns.jsonl 2>/dev/null | tail -n 1; "
        "echo ===TRACE===; cat trajectories/*/%s.jsonl 2>/dev/null | tail -n 300; "
        "echo ===LIVE===; tail -n 300 /tmp/bb-%s-*/events.jsonl 2>/dev/null; "
        "echo ===INPUT===; head -c 30000 /tmp/bb-%s-*/input.json 2>/dev/null"
    )
    ssh = (a.get("ssh") or "").strip()
    if ssh:
        d = directory
        qd = "~" if d == "~" else ("~/" + shlex.quote(d[2:]) if d.startswith("~/") else shlex.quote(d))
        remote = script % (qd, sid, sid, sid, sid)
        cmd = ssh_base() + ["-o", "ConnectTimeout=12", ssh, remote]
    else:
        cmd = ["sh", "-c", script % (shlex.quote(os.path.expanduser(directory)), sid, sid, sid, sid)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=25).stdout
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": str(e)[:150]}
    rec_part, _, rest = out.partition("===TRACE===")
    trace_part, _, rest = rest.partition("===LIVE===")
    live_part, _, input_part = rest.partition("===INPUT===")
    record = None
    for line in rec_part.strip().splitlines():
        try:
            record = _json.loads(line)
        except ValueError:
            pass
    events = []
    for part in (trace_part, live_part):
        for line in part.splitlines():
            try:
                e = _json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                events.append(e)
    events.sort(key=lambda e: e.get("ts") or 0)
    brief = None
    try:
        inp = _json.loads(input_part.strip()) if input_part.strip() else None
        if inp:
            brief = (inp.get("spec") or {}).get("brief")
    except ValueError:
        pass
    fr = (record or {}).get("final_result") or {}
    return {
        "ok": True, "id": sid, "found": bool(record) or bool(events) or bool(brief),
        "record": record and {
            "role": record.get("role"), "depth": record.get("depth"), "goal": record.get("goal_id"),
            "skills": record.get("skills"), "network": record.get("network_granted"),
            "success": record.get("success"), "tokens": record.get("tokens"),
            "error": record.get("error"), "ts": record.get("timestamp"),
            "brief": record.get("brief"),
            "answer": fr.get("answer") if isinstance(fr, dict) else None,
            "evidence": fr.get("evidence") if isinstance(fr, dict) else None,
            "unknowns": fr.get("unknowns") if isinstance(fr, dict) else None,
            "confidence": fr.get("confidence") if isinstance(fr, dict) else None,
        },
        "brief": (record or {}).get("brief") or brief,
        "events": events[-400:],
        "running": bool(live_part.strip()) and not record,
    }


_STATS_PY = r"""
import json, os, glob, time, subprocess
out = {"ts": time.time()}
names = None
for _rt in ("podman", "docker"):
    try:
        _r = subprocess.run([_rt, "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=8)
        if _r.returncode == 0:
            names = _r.stdout.split()
            break
    except Exception:
        continue
out["containers"] = names or []
try:
    ps = subprocess.run(["pgrep", "-fc", r"python[0-9.]* .*run_maste[r]\.py"], capture_output=True, text=True, timeout=5).stdout.strip()
    out["masters"] = int(ps or 0)
except Exception:
    out["masters"] = None
# a slave is live iff its container is running (containers are named after
# the slave); a recently touched events file is NOT enough — a killed run
# leaves fresh files behind
now = time.time()
out["live"] = sorted(set(names or []))
agg = {"n": 0, "ok": 0, "unverified": 0, "failed": 0, "tokens": 0, "roles": {}, "last_ts": 0}
try:
    since = now - 86400
    with open(os.path.join(os.path.expanduser(__HARNESS_DIR__), "trajectories", "spawns.jsonl")) as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if (r.get("timestamp") or 0) < since:
                continue
            agg["n"] += 1
            fr = r.get("final_result")
            answered = isinstance(fr, dict) and bool(fr.get("answer"))
            agg["ok" if r.get("success") else ("unverified" if answered else "failed")] += 1
            agg["tokens"] += int(r.get("tokens") or 0)
            role = r.get("role") or "?"
            agg["roles"][role] = agg["roles"].get(role, 0) + 1
            agg["last_ts"] = max(agg["last_ts"], r.get("timestamp") or 0)
except OSError:
    pass
out["day"] = agg
# A second engine on this worker — a small model on the local GPU — shown
# live on the Cluster screen: vLLM's own /metrics plus nvidia-smi.
fm = {"metrics_url": __FAST_METRICS__}
try:
    import urllib.request, re as _re
    txt = urllib.request.urlopen(fm["metrics_url"], timeout=4).read().decode("utf-8", "replace")
    vals = {}
    for ln in txt.splitlines():
        if not ln.startswith("vllm:") or " " not in ln:
            continue
        name, v = ln.rsplit(" ", 1)
        base = name.split("{", 1)[0]
        try:
            vals[base] = vals.get(base, 0.0) + float(v)
        except ValueError:
            continue
        if "model" not in fm:
            m = _re.search(r'model_name="([^"]+)"', name)
            if m:
                fm["model"] = m.group(1)
    kv = vals.get("vllm:kv_cache_usage_perc", vals.get("vllm:gpu_cache_usage_perc", 0.0))
    fm.update(up=True,
              running=int(vals.get("vllm:num_requests_running", 0)),
              waiting=int(vals.get("vllm:num_requests_waiting", 0)),
              kv_pct=round(100.0 * kv, 1),
              gen_total=vals.get("vllm:generation_tokens_total", 0.0),
              prompt_total=vals.get("vllm:prompt_tokens_total", 0.0),
              requests_total=int(vals.get("vllm:request_success_total", 0)),
              prefix_hits=vals.get("vllm:prefix_cache_hits_total", 0.0),
              prefix_queries=vals.get("vllm:prefix_cache_queries_total", 0.0))
except Exception as e:
    fm.update(up=False, error=str(e)[:80])
for smi in ("/usr/lib/wsl/lib/nvidia-smi", "nvidia-smi"):
    try:
        q = subprocess.run([smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=6).stdout.strip().splitlines()
        if q:
            name, util, mu, mt, temp = [x.strip() for x in q[0].split(",")]
            fm["gpu"] = {"name": name, "util": int(float(util)), "mem_used_mb": int(float(mu)),
                         "mem_total_mb": int(float(mt)), "temp": int(float(temp))}
            break
    except Exception:
        continue
out["fast_model"] = fm
try:
    la = os.getloadavg(); out["load1"] = round(la[0], 2)
    mem = {}
    for ln in open("/proc/meminfo"):
        k, v = ln.split(":", 1); mem[k] = int(v.split()[0])
    out["mem_used_gb"] = round((mem["MemTotal"] - mem["MemAvailable"]) / 2**20, 1)
    out["mem_total_gb"] = round(mem["MemTotal"] / 2**20, 1)
except Exception:
    pass
print(json.dumps(out))
"""
_USAGE_PY = r"""
import json, os, glob, time, re
now = time.time(); horizon = now - 14 * 86400
root = os.path.expanduser(__HARNESS_DIR__)
out = {"days": {}, "by_role": {}, "by_model": {}, "slaves": 0, "goals": set(), "slave_tokens": 0,
       "slave_prompt": 0, "slave_completion": 0, "master_prompt": 0, "master_completion": 0,
       "master_rounds": 0, "panel_tokens": 0, "panels": 0}
# role -> model, for records written before the ledger carried a model
models = {"default": "", "thinking": "", "master": ""}
try:
    cfg = open(os.path.join(root, "config", "config.yaml")).read()
    m = re.search(r'(?m)^\s*default_slave_model:\s*"?([^"\n]+)"?', cfg); models["default"] = (m.group(1).strip() if m else "")
    m = re.search(r'(?m)^\s*thinking_model:\s*"?([^"\n]+)"?', cfg); models["thinking"] = (m.group(1).strip() if m else "")
    m = re.search(r'(?m)^\s*master_model:\s*"?([^"\n]+)"?', cfg); models["master"] = (m.group(1).strip() if m else "")
except OSError:
    pass
THINKING_ROLES = ("wazir", "malikah")
def day(ts): return time.strftime("%d", time.localtime(ts))
def bump(d, k, n): d[k] = d.get(k, 0) + n
try:
    with open(os.path.join(root, "trajectories", "spawns.jsonl")) as fh:
        for line in fh:
            try: r = json.loads(line)
            except ValueError: continue
            ts = r.get("timestamp") or 0
            if ts < horizon: continue
            tok = int(r.get("tokens") or 0); pt = int(r.get("prompt_tokens") or 0); ct = int(r.get("completion_tokens") or 0)
            role = r.get("role") or "?"
            model = r.get("model") or (models["thinking"] or models["master"] if role in THINKING_ROLES else models["default"]) or "?"
            out["slaves"] += 1; out["goals"].add(r.get("goal_id"))
            out["slave_tokens"] += tok; out["slave_prompt"] += pt; out["slave_completion"] += ct
            bump(out["by_role"], role, tok); bump(out["by_model"], model, tok)
            d = out["days"].setdefault(day(ts), {"slaves": 0, "master": 0, "panels": 0})
            d["slaves"] += tok
except OSError:
    pass
_traj_paths = []
for _pat in ("goal-*", "agents-*", "agent-*", "job-*", "g-*"):
    _traj_paths.extend(glob.glob(os.path.join(root, "trajectories", _pat, "master.jsonl")))
for path in sorted(set(_traj_paths)):
    try:
        if os.path.getmtime(path) < horizon: continue
        with open(path) as fh:
            for line in fh:
                try: e = json.loads(line)
                except ValueError: continue
                ts = e.get("ts") or 0
                if ts < horizon: continue
                k = e.get("kind")
                if k == "llm":
                    pt = int(e.get("prompt_tokens") or 0); ct = int(e.get("completion_tokens") or 0)
                    out["master_prompt"] += pt; out["master_completion"] += ct; out["master_rounds"] += 1
                    out["days"].setdefault(day(ts), {"slaves": 0, "master": 0, "panels": 0})["master"] += pt + ct
                    bump(out["by_model"], models["master"] or "master", pt + ct)
                elif k == "panel":
                    t = int(e.get("tokens") or 0); out["panel_tokens"] += t; out["panels"] += 1
                    out["days"].setdefault(day(ts), {"slaves": 0, "master": 0, "panels": 0})["panels"] += t
                    bump(out["by_model"], models["thinking"] or models["master"] or "?", t)
    except OSError:
        continue
out["goals"] = len([g for g in out["goals"] if g])
out["models"] = models
print(json.dumps(out))
"""

_usage_cache = {"at": 0, "val": None, "busy": False}
_usage_lock = threading.Lock()


def agent_usage(CFG, max_age=60, on_update=None):
    """Agent-plane token usage for the Usage screen: the worker's spawn
    ledger (per slave) plus every goal's master trace (master rounds and
    skeptic panels), last 14 days, keyed by day like the console's own
    ledger.

    Never waits for the worker (an offline one held the Usage screen for
    8 s): returns what is known now, with "as_of" and "stale" when it is old,
    or {"pending": True} before the first answer, and asks the worker in the
    background, one ssh at a time. on_update() runs when its answer lands."""
    a = agent_cfg(CFG)
    if not a.get("enabled"):
        return None
    now = time.time()
    with _usage_lock:
        val, at = _usage_cache["val"], _usage_cache["at"]
        stale = val is None or now - at >= max_age
        if stale and not _usage_cache["busy"]:
            _usage_cache["busy"] = True
            threading.Thread(target=_refresh_usage, args=(dict(a), on_update), name="agent-usage",
                             daemon=True).start()
    if val is None:
        return {"pending": True}
    out = dict(val)
    out["as_of"] = round(at, 3)
    if stale:
        out["stale"] = True
    return out


def _refresh_usage(a, on_update):
    import json as _json
    ssh = (a.get("ssh") or "").strip()
    py = _USAGE_PY.replace("__HARNESS_DIR__", _json.dumps(a.get("dir") or "~/bytebunker-harness"))
    cmd = (ssh_base() + ["-o", "ConnectTimeout=8", ssh, "python3 -c " + shlex.quote(py)]
           if ssh else ["python3", "-c", py])
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip().splitlines()
        val = _json.loads(out[-1]) if out else {"error": "the worker returned nothing"}
    except Exception as e:   # noqa: BLE001
        val = {"error": str(e)[:120]}
    with _usage_lock:
        _usage_cache.update(at=time.time(), val=val, busy=False)
    if on_update:
        try:
            on_update()
        except Exception:   # noqa: BLE001
            pass


_stats_cache = {"at": 0, "val": None}
_fm_last = {}          # previous token counters of the worker's own model, for tok/s


def stats(CFG, max_age=8):
    """Live view of the agent plane for the Cluster screen: containers,
    masters, live slaves, last-24h spawn outcomes, worker load. One ssh per
    call, cached briefly so several browsers do not multiply it."""
    import json as _json, time as _time
    now = _time.time()
    st = status(CFG)
    if not st["enabled"]:                      # cheap, and never served from cache
        return {"ok": False, "enabled": False, "host": st["host"]}
    if _stats_cache["val"] is not None and now - _stats_cache["at"] < max_age:
        return _stats_cache["val"]
    a = agent_cfg(CFG)
    ssh = (a.get("ssh") or "").strip()
    py = _STATS_PY.replace("__HARNESS_DIR__", _json.dumps(a.get("dir") or "~/bytebunker-harness"))
    py = py.replace("__FAST_METRICS__", _json.dumps(a.get("worker_model_metrics") or "http://127.0.0.1:8001/metrics"))
    if ssh:
        cmd = ssh_base() + ["-o", "ConnectTimeout=8", ssh, "python3 -c " + shlex.quote(py)]
    else:
        cmd = ["python3", "-c", py]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        out = p.stdout.strip().splitlines()
        if not out:
            # nothing came back: an unreachable worker, not an idle one
            err = (p.stderr or "").strip().splitlines()
            raise RuntimeError(err[-1] if err else "no answer (exit %d)" % p.returncode)
        val = _json.loads(out[-1])
        val.update(ok=True, enabled=True, host=st["host"], isolated=st["isolated"])
        fm = val.get("fast_model") or {}
        fm["label"] = a.get("worker_model_label") or "worker model"
        if fm.get("up"):
            # tokens/s from the counter delta between two polls
            last = _fm_last
            dt = now - last.get("ts", 0)
            if last and 0 < dt < 600 and fm.get("gen_total", 0) >= last.get("gen", 0):
                fm["gen_tps"] = round((fm["gen_total"] - last["gen"]) / dt, 1)
                fm["prompt_tps"] = round((fm["prompt_total"] - last["prompt"]) / dt, 1)
            _fm_last.update(ts=now, gen=fm.get("gen_total", 0), prompt=fm.get("prompt_total", 0))
        val["fast_model"] = fm
    except Exception as e:   # noqa: BLE001
        val = {"ok": False, "enabled": True, "host": st["host"], "error": str(e)[:120]}
    _stats_cache.update(at=now, val=val)
    return val


def _remote_dir(CFG):
    a = agent_cfg(CFG)
    ssh = (a.get("ssh") or "").strip()
    return ssh, (a.get("dir") or "~/bytebunker-harness")


def _rq(path):
    """Quote a remote path for sh, keeping a leading ~ expandable: a quoted
    tilde is a literal directory named '~' (measured)."""
    if path == "~":
        return '"$HOME"'
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def _lq(word):
    """One word of the launcher, quoted for the worker's shell with a leading ~/ or $HOME/ left for
    that shell to expand: uv is installed in ~/.local/bin, which a shell reached over ssh may not
    have on its PATH, so a launcher is written with its folder."""
    return _rq("~/" + word[6:] if word.startswith("$HOME/") else word)


WORKER_DEFAULTS = (("master", "master_model"), ("thinking", "thinking_model"), ("fast", "default_slave_model"))


def parse_worker_models(text):
    """{master, thinking, fast}: the models the harness's config.yaml names under
    llm: (thinking unset = the master's), read line by line, no YAML library."""
    found, inside = {}, False
    for ln in (text or "").splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if not ln[:1].isspace():
            inside = ln.split("#")[0].strip() == "llm:"
            continue
        if inside:
            k, sep, v = ln.split("#")[0].strip().partition(":")
            v = v.strip().strip("'\"")
            if sep and v:
                found[k.strip()] = v
    out = {role: found[key] for role, key in WORKER_DEFAULTS if found.get(key)}
    if out.get("master") and not out.get("thinking"):
        out["thinking"] = out["master"]
    return out


def worker_models(CFG):
    """The models the worker falls back to when a run does not name one: its
    config.yaml's, over ssh or from this computer; {} when it cannot be read."""
    ssh, d = _remote_dir(CFG)
    try:
        if ssh:
            text = subprocess.run(ssh_base() + ["-o", "ConnectTimeout=8", ssh, "cat %s/config/config.yaml" % _rq(d)],
                                  capture_output=True, text=True, timeout=20).stdout
        else:
            with open(os.path.join(os.path.expanduser(d), "config", "config.yaml"), encoding="utf-8",
                      errors="replace") as f:
                text = f.read()
    except Exception:   # noqa: BLE001  (unreachable now: the run's own error says so)
        return {}
    return parse_worker_models(text)


def push_skill(CFG, name, text):
    """Mirror a skill written in the console to the agent worker's harness
    skills/ so the Sultan's roster and the console's Skills screen agree.
    Local mode: the harness dir is on this host, write it directly."""
    ssh, d = _remote_dir(CFG)
    if not agent_cfg(CFG).get("enabled"):
        return {"pushed": False, "reason": "agents disabled"}
    rel = "skills/%s/SKILL.md" % name
    try:
        if ssh:
            cmd = ssh_base() + ["-o", "ConnectTimeout=8", ssh,
                   "mkdir -p %s && cat > %s" % (_rq(d + "/skills/" + name), _rq(d + "/" + rel))]
            r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=25)
            if r.returncode != 0:
                return {"pushed": False, "reason": (r.stderr or "ssh failed")[:160]}
            return {"pushed": True, "where": ssh + ":" + d + "/" + rel}
        path = os.path.join(os.path.expanduser(d), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return {"pushed": True, "where": path}
    except Exception as e:   # noqa: BLE001
        return {"pushed": False, "reason": str(e)[:160]}


def remove_skill_remote(CFG, name):
    ssh, d = _remote_dir(CFG)
    if not agent_cfg(CFG).get("enabled") or not _SLAVE_ID.match(name):
        return {"removed": False}
    try:
        target = d + "/skills/" + name
        if ssh:
            r = subprocess.run(ssh_base() + ["-o", "ConnectTimeout=8", ssh,
                                "rm -rf %s %s" % (_rq(target), _rq(target + ".md"))],
                               capture_output=True, text=True, timeout=20)
            return {"removed": r.returncode == 0}
        import shutil
        shutil.rmtree(os.path.expanduser(target), ignore_errors=True)
        return {"removed": True}
    except Exception as e:   # noqa: BLE001
        return {"removed": False, "reason": str(e)[:120]}


def mirror_skills_dir(CFG, skills_dir):
    """Copy every skill under skills_dir into the agent worker's harness
    skills/, so a plugin bundle's private skills reach the Sultan. Local mode
    copies on disk; an ssh worker gets the tree as a tar over the wire. Unlike
    push_skill (one SKILL.md) this carries a skill's whole folder, assets and
    all. Returns a summary."""
    import io, shutil, tarfile
    if not agent_cfg(CFG).get("enabled"):
        return {"pushed": False, "reason": "agents disabled"}
    if not skills_dir or not os.path.isdir(skills_dir):
        return {"pushed": False, "reason": "no skills in the bundle"}
    names = sorted(e for e in os.listdir(skills_dir)
                   if os.path.isdir(os.path.join(skills_dir, e)) or e.endswith(".md"))
    if not names:
        return {"pushed": False, "reason": "no skills in the bundle"}
    ssh, d = _remote_dir(CFG)
    try:
        if ssh:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                for e in names:
                    tar.add(os.path.join(skills_dir, e), arcname=e)
            cmd = ssh_base() + ["-o", "ConnectTimeout=8", ssh,
                                "mkdir -p %s && tar xzf - -C %s" % (_rq(d + "/skills"), _rq(d + "/skills"))]
            r = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, timeout=60)
            if r.returncode != 0:
                return {"pushed": False, "reason": (r.stderr.decode("utf-8", "replace") or "ssh failed")[:160]}
            return {"pushed": True, "where": ssh + ":" + d + "/skills", "skills": names}
        dest = os.path.join(os.path.expanduser(d), "skills")
        os.makedirs(dest, exist_ok=True)
        for e in names:
            src = os.path.join(skills_dir, e)
            tgt = os.path.join(dest, e)
            if os.path.isdir(src):
                shutil.copytree(src, tgt, dirs_exist_ok=True)
            else:
                shutil.copy2(src, tgt)
        return {"pushed": True, "where": dest, "skills": names}
    except Exception as e:   # noqa: BLE001
        return {"pushed": False, "reason": str(e)[:160]}


_HOME_NAME = re.compile(r"^bb-agent-[a-z][a-z0-9-]{0,31}$")
_HOME_DIR = 'D="${BYTEBUNKER_HOMES:-${XDG_DATA_HOME:-$HOME/.local/share}/bytebunker/homes}/%s"; '


def _worker_sh(CFG, script, timeout=30):
    ssh = (agent_cfg(CFG).get("ssh") or "").strip()
    cmd = ssh_base() + ["-o", "ConnectTimeout=8", ssh, script] if ssh else ["sh", "-c", script]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def home_info(CFG, name):
    """An agent's persistent home on the worker: how much it holds. {ok, exists, bytes, files, path}."""
    if not _HOME_NAME.match(name or ""):
        return {"ok": False, "error": "bad home name"}
    if not agent_cfg(CFG).get("enabled"):
        return {"ok": False, "error": "no agents worker is set up"}
    # its browser's profile is a folder beside the home ($D.browser): part of what it keeps
    script = (_HOME_DIR % name) + ('if [ -d "$D" ] || [ -d "$D.browser" ]; then du -sk "$D" "$D.browser" 2>/dev/null | '
                                   'awk \'{s+=$1} END {print s+0}\'; find "$D" "$D.browser" -type f 2>/dev/null | wc -l; '
                                   'echo "$D"; else echo NONE; fi')
    try:
        out = _worker_sh(CFG, script).stdout.split("\n")
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": str(e)[:150]}
    out = [x.strip() for x in out if x.strip()]
    if not out:
        return {"ok": False, "error": "the worker did not answer"}
    if out[0] == "NONE":
        return {"ok": True, "exists": False, "bytes": 0, "files": 0}
    try:
        return {"ok": True, "exists": True, "bytes": int(out[0]) * 1024, "files": int(out[1]), "path": out[2] if len(out) > 2 else ""}
    except (ValueError, IndexError):
        return {"ok": False, "error": "could not read the home's size"}


def home_reset(CFG, name):
    """Empty an agent's home on the worker: its files and its browser's profile go. Its memory, which
    lives in the app, is not touched."""
    if not _HOME_NAME.match(name or ""):
        return {"ok": False, "error": "bad home name"}
    if not agent_cfg(CFG).get("enabled"):
        return {"ok": False, "error": "no agents worker is set up"}
    script = (_HOME_DIR % name) + ('case "$D" in */bytebunker/homes/bb-agent-*|*/bb-agent-*) '
                                   'rm -rf -- "$D" "$D.browser" && echo GONE;; *) echo REFUSED;; esac')
    try:
        out = _worker_sh(CFG, script).stdout.strip()
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": str(e)[:150]}
    return {"ok": out.endswith("GONE"), "error": None if out.endswith("GONE") else "the worker did not remove it"}


def kill_slave(CFG, slave_id):
    """Stop one running slave: its container is named after it. The master
    sees the slave end with an error and decides what to do next."""
    if not _SLAVE_ID.match(slave_id or ""):
        return {"ok": False, "error": "bad slave id"}
    a = agent_cfg(CFG)
    ssh = (a.get("ssh") or "").strip()
    q = shlex.quote(slave_id)
    inner = ("{ podman kill %s || docker kill %s; } >/dev/null 2>&1 && echo killed || echo not-running" % (q, q))
    cmd = ssh_base() + ["-o", "ConnectTimeout=10", ssh, inner] if ssh else ["sh", "-c", inner]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": str(e)[:120]}
    return {"ok": out == "killed", "id": slave_id, "result": out}


def run_streaming(cmd, cwd, on_line, stop_event, timeout_s=3600, stdin_first="", wrap_event=None, wrap_file=None,
                  answers=None):
    """Run cmd, calling on_line(text) for each stdout line. Returns
    (exit_code, killed). Merges stderr into stdout so a crash is visible.
    A watchdog thread enforces the timeout and honours stop_event, which is
    only read: a run's cancel event can be passed as it is. answers: {line:
    text}; when the command prints that line the text is written to its stdin
    (once), and the line is not passed on: how a script asks for a file."""
    import signal
    # A command on this computer runs in a process group of its own, so that Stop and the time limit can
    # end what it started too (a shell that is ended leaves its child going for the rest of its life).
    # Over ssh the remote sidecar does that, and ssh itself is started as before.
    over_ssh = bool(cmd) and os.path.basename(str(cmd[0])).lower().startswith("ssh")
    own_group = {"start_new_session": True} if os.name != "nt" and not over_ssh else {}
    # stdin stays open for the life of the run: over ssh the remote sidecar
    # reads it, and closing it is how a stop reaches the remote process group
    proc = subprocess.Popen(
        cmd, cwd=cwd or None, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        bufsize=1, stdin=subprocess.PIPE, **own_group
    )
    try:
        proc.stdin.reconfigure(newline="\n")        # Windows: keep \n as \n over ssh to a Linux or Mac worker
    except Exception:
        pass
    killed = {"v": False}
    ended = threading.Event()
    answer_stop, answering, ans_lock, stdin_lock = threading.Event(), [], threading.Lock(), threading.Lock()
    first_ready = threading.Event()

    def answers_done(wait):
        """Tell a thread that is answering to stop, and say whether all of them have."""
        answer_stop.set()
        with ans_lock:
            threads = list(answering)
        for t in threads:
            t.join(wait)
        return not any(t.is_alive() for t in threads)

    def send_initial():
        with stdin_lock:
            first_ready.set()
            try:
                proc.stdin.write(stdin_first)
                proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def left():
        """Whether anything of a local command's process group still runs."""
        proc.poll()                         # (the command itself, once it has ended, is not counted)
        try:
            os.killpg(proc.pid, 0)
            return True
        except OSError:
            return False

    def end_local():
        """Stop or the limit, on this computer: what is left of the command is ended, what it started
        included. Its process group gets TERM, then KILL; on Windows its process tree is ended."""
        if os.name == "nt":
            if proc.poll() is None:
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=10,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except Exception:   # noqa: BLE001
                    pass
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            return
        for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 0)):
            if not left():
                return
            try:
                os.killpg(proc.pid, sig)
            except OSError:
                return
            until = time.time() + wait
            while time.time() < until and left():
                time.sleep(0.1)

    def watchdog():
        deadline = time.time() + timeout_s
        wrapped = False
        while True:
            if ended.is_set():
                return
            if wrap_event is not None and wrap_event.is_set() and not wrapped:
                # Wrap up: the master answers with what it has (a local run reads the file; over ssh the
                # sidecar turns the line into it)
                wrapped = True
                try:
                    if wrap_file:
                        with open(wrap_file, "w", encoding="utf-8") as f:
                            f.write("1")
                    elif stdin_lock.acquire(False):
                        try:
                            proc.stdin.write("wrapup\n")
                            proc.stdin.flush()
                        finally:
                            stdin_lock.release()
                    else:
                        # a write that is still going, or stuck, holds stdin: said at the next look instead,
                        # so that this thread is never held and Stop and the limit still work
                        wrapped = False
                except (OSError, ValueError):
                    pass
            if stop_event.wait(max(0.0, min(1.0, deadline - time.time()))):
                killed["v"] = "stopped"
                break
            if time.time() >= deadline:
                killed["v"] = "timeout"
                break
        try:
            try:
                if answers_done(2):         # (a write still held by the system is left to the kill below)
                    with stdin_lock:
                        proc.stdin.close()  # remote: sidecar kills the group
            except Exception:
                pass
            grace = 9 if over_ssh else 6
            try:
                proc.wait(grace)            # over ssh: lets the remote sidecar's 8 s grace + container sweep finish
            except subprocess.TimeoutExpired:
                if over_ssh:
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            if not over_ssh:
                end_local()                 # also when the command itself went in time: its children may not have
        except Exception:
            pass

    wd = threading.Thread(target=watchdog, daemon=True)
    wd.start()
    if stdin_first:
        # first bytes on stdin (a run spec, read by the remote wrapper), after the watchdog starts
        # so a stalled ssh connection can still be stopped or time out
        t0 = threading.Thread(target=send_initial, daemon=True)
        with ans_lock:
            answering.append(t0)
        t0.start()
        first_ready.wait(1.0)
    asked = set()

    def answer(text):
        # Straight to the pipe, a little at a time, and never through proc.stdin's own buffer: a
        # command that has stopped reading would hold that buffer's lock for good, and the watchdog
        # closes proc.stdin to stop a run. poll() has no 1024-fd ceiling on macOS or Linux.
        import select
        with stdin_lock:
            try:
                proc.stdin.flush()
                fd = proc.stdin.fileno()
            except (OSError, ValueError):
                return                      # the command left, or the run was stopped: nothing to answer
            view, sent = memoryview(text.encode("utf-8")), 0
            room = getattr(select, "PIPE_BUF", 512) if os.name != "nt" else 0
            poller = select.poll() if (room and hasattr(select, "poll")) else None
            if poller is not None:
                poller.register(fd, select.POLLOUT)
            while sent < len(view) and not answer_stop.is_set():
                try:
                    if poller is not None:
                        ev = poller.poll(200)
                        if not ev:
                            continue
                        if ev[0][1] & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                            return
                    elif room and not select.select([], [fd], [], 0.2)[1]:
                        continue
                    sent += os.write(fd, view[sent:sent + (room or 4096)])
                except (OSError, ValueError):
                    return

    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            key = line.rstrip("\r")
            if answers and key in answers and key not in asked and not answer_stop.is_set():
                asked.add(key)
                # on its own thread: the command may print while it reads
                t = threading.Thread(target=answer, args=(answers[key],), daemon=True)
                with ans_lock:
                    answering.append(t)
                t.start()
                continue
            on_line(line)
    finally:
        # Output has ended: close stdin FIRST so a remote sidecar still
        # reading it gets EOF and cannot hold the ssh session open, then wait.
        try:
            if answers_done(2):
                with stdin_lock:
                    proc.stdin.close()
        except Exception:
            pass
        code = proc.wait()
        ended.set()           # release the watchdog if the process ended on its own
        wd.join(2)
        try:
            proc.stdout.close()
        except Exception:
            pass
    return code, killed["v"]
