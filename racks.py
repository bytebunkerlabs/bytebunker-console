"""Racks: machines that serve models with dgx-serve, driven over ssh.

config.json keeps a list:

    "racks": [{"name": "spark-1", "ssh": "you@spark-1", "paired": true,
               "app": "laptop-3fa2", "gateway": "spark-1", "monitor": "spark-1"}]

Pairing (Add a rack, bb pair) asks the machine once, with your own ssh, to
run `rack pair --json --key <this app's key>`: dgx-serve puts the key in its
authorized_keys restricted to `rack remote --app <name>` (rack's own commands
and nothing else) and answers with what the app needs: the engine's port and
key, the monitor's port and token, the machine's addresses. The app then
finds which address answers from here and adds the engine as a gateway and
the monitor, if you want them. From then on it reaches the rack with its own
key only. A rack from before pairing (`dir` set, `paired` not) is reached as
before: your own ssh, ./rack in its checkout.
"""
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import rackcopy

# user@host or a host / ssh alias: never a leading dash (ssh would read an option)
TARGET = re.compile(r"^(?!-)[A-Za-z0-9._%+-]{1,64}(@(?!-)[A-Za-z0-9._:%\[\]-]{1,253})?$")
# what `rack remote` accepts in a command, word by word
WORD = re.compile(r"^[A-Za-z0-9._:/=@+,-]+$")
NAME = re.compile(r"[^A-Za-z0-9._-]+")


class PairError(Exception):
    """Pairing failed; the message says why and what to do."""


LOCAL = "local"                 # this computer, as a rack: rack runs here, no ssh
DGX_SERVE_GIT = "https://github.com/bytebunkerlabs/dgx-spark-serve.git"
DGX_SERVE_TARBALL = "https://codeload.github.com/bytebunkerlabs/dgx-spark-serve/tar.gz/refs/heads/main"


def local_rack():
    """The rack command on this computer: a path (on Windows, "wsl" when
    WSL2 has one), or None. BYTEBUNKER_LOCAL_RACK points at another, or "off"."""
    import shutil
    env = os.environ.get("BYTEBUNKER_LOCAL_RACK")
    if env:
        return None if env == "off" else env
    if sys.platform == "win32":
        return "wsl" if _wsl_has_rack() else None
    home = os.path.expanduser("~")
    path = os.pathsep.join([os.path.join(home, ".local", "bin"), "/usr/local/bin", os.environ.get("PATH", "")])
    found = shutil.which("rack", path=path)
    if found:
        return found
    own = os.path.join(home, "dgx-serve", "rack")
    return own if os.access(own, os.X_OK) else None


_wsl_seen = [0.0, False]


def _wsl_has_rack():
    if time.time() - _wsl_seen[0] < 60:
        return _wsl_seen[1]
    try:
        r = subprocess.run(["wsl.exe", "-e", "bash", "-lc", 'export PATH="$HOME/.local/bin:$PATH"; command -v rack'],
                           capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        ok = r.returncode == 0 and bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        ok = False
    _wsl_seen[:] = [time.time(), ok]
    return ok


def local_entry():
    return {"name": LOCAL, "ssh": LOCAL, "dir": "", "paired": False, "app": "", "platform": "", "gateway": "",
            "monitor": "", "paired_at": 0, "local": True, "installed": bool(local_rack())}


def entries(cfg):
    """The configured racks, then this computer."""
    return configured(cfg) + [local_entry()]


def configured(cfg):
    out = []
    for r in cfg.get("racks") or []:
        if not isinstance(r, dict) or not TARGET.match(str(r.get("ssh") or "")):
            continue
        out.append({"name": str(r.get("name") or r["ssh"])[:60], "ssh": r["ssh"], "dir": str(r.get("dir") or ""),
                    "paired": bool(r.get("paired")), "app": str(r.get("app") or ""),
                    "platform": str(r.get("platform") or ""), "gateway": str(r.get("gateway") or ""),
                    "monitor": str(r.get("monitor") or ""), "paired_at": r.get("paired_at") or 0,
                    "local": False})
    return out


def migrate(cfg):
    """0.4.2: the one `rack` {ssh, dir} becomes the first of `racks`."""
    old = cfg.pop("rack", None)
    racks = [r for r in (cfg.get("racks") or []) if isinstance(r, dict)]
    if isinstance(old, dict) and str(old.get("ssh") or "").strip() and not any(r.get("ssh") == old["ssh"] for r in racks):
        ssh = str(old["ssh"]).strip()
        racks.insert(0, {"name": ssh.split("@")[-1], "ssh": ssh, "dir": old.get("dir") or "~/dgx/dgx-spark-serve"})
    cfg["racks"] = racks


def host_of(target):
    return target.split("@", 1)[-1]


def _fwd(p):
    # OpenSSH on Windows takes forward slashes, and a backslash in an -o value can read as an escape
    return p.replace("\\", "/") if sys.platform == "win32" else p


def _q(p):
    return '"%s"' % _fwd(p) if (" " in p or "\\" in p) else p


class Keys:
    """This app's own ssh identity and the host keys it has pinned, in its data folder."""

    def __init__(self, home):
        self.dir = os.path.join(home, "ssh")
        self.key = os.path.join(self.dir, "bytebunker_ed25519")
        self.known_hosts = os.path.join(self.dir, "known_hosts")
        self._lock = threading.Lock()

    def public(self, comment="bytebunker"):
        """The public key, made the first time it is asked for."""
        with self._lock:
            if not os.path.exists(self.key):
                os.makedirs(self.dir, exist_ok=True)
                try:
                    os.chmod(self.dir, 0o700)
                except OSError:
                    pass
                try:
                    r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", self.key],
                                       capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
                except FileNotFoundError:
                    raise PairError("ssh-keygen is not installed on this computer: it comes with OpenSSH, "
                                    "which pairing needs (ssh and ssh-keygen)")
                if r.returncode != 0:
                    raise PairError("ssh-keygen could not make this app's key: " + (r.stderr or r.stdout).strip()[:200])
            with open(self.key + ".pub", encoding="utf-8") as f:
                return f.read().strip()

    def app_name(self):
        """How the rack's authorized_keys names this app: the computer, and
        a few characters of the key, so two apps on one computer differ."""
        body = (self.public().split() + ["", ""])[1]
        host = NAME.sub("-", socket.gethostname().split(".")[0]).strip("-.")[:30] or "app"
        return "%s-%s" % (host, hashlib.sha256(body.encode()).hexdigest()[:4])

    def fingerprint(self):
        r = subprocess.run(["ssh-keygen", "-l", "-f", self.key + ".pub"], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
        return (r.stdout.split() + ["", ""])[1] if r.returncode == 0 else ""

    def _known(self):
        user = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts")
        return "UserKnownHostsFile=%s %s" % (_q(self.known_hosts), _q(user))

    def argv(self, target, own_key=True, first=False, extra=()):
        """ssh to target. own_key: as this app, with nothing else offered
        (no agent, no other keys); first: a host never seen is pinned now."""
        a = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
             "-o", "ServerAliveCountMax=4", "-o", self._known(),
             "-o", "StrictHostKeyChecking=" + ("accept-new" if first else "yes")]
        if own_key:
            # never a shared connection (ControlMaster in ~/.ssh/config): one opened with your own key would
            # carry this app's commands past the restriction its own key has on the rack
            a += ["-i", _fwd(self.key), "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
                  "-o", "ControlMaster=no", "-o", "ControlPath=none"]
        return a + list(extra) + [target]


def rack_argv(keys, rack, args):
    """The command line that runs `rack <args>` on a rack."""
    import shlex
    for w in args:
        if not WORD.match(str(w)):
            raise ValueError("not something rack takes: %r" % w)
    if rack.get("local"):
        path = local_rack()
        if not path:
            raise PairError("dgx-serve is not on this computer yet: Install dgx-serve, on the Deploy screen")
        if path == "wsl":
            return ["wsl.exe", "-e", "bash", "-lc", 'export PATH="$HOME/.local/bin:$PATH"; rack ' + " ".join(args)]
        return [path] + [str(a) for a in args]
    if rack.get("paired"):
        return keys.argv(rack["ssh"]) + ["rack " + " ".join(args)]
    inner = "export PATH=$HOME/.local/bin:$PATH; cd %s && ./rack %s" % (
        _rq(rack.get("dir") or "~/dgx/dgx-spark-serve"), " ".join(shlex.quote(a) for a in args))
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", rack["ssh"], inner]


def _rq(path):
    """A remote path quoted for sh, a leading ~ still expanded (as agents.py does)."""
    import shlex
    p = str(path)
    if p == "~":
        return '"$HOME"'
    if p.startswith("~/"):
        return '"$HOME"/' + shlex.quote(p[2:])
    return shlex.quote(p)


PAIR_CMD = ("export PATH=\"$HOME/.local/bin:$PATH:/opt/homebrew/bin:/usr/local/bin\"; "
            "command -v rack >/dev/null 2>&1 || { echo BB_NO_RACK; exit 3; }; "
            "rack pair --json --key '%s' --name %s")


# The app's copy of dgx-serve, sent to a machine: the install script prints COPY_WANT, the app answers on
# its stdin with the copy as base64 lines and then COPY_END, and UNPACK_PY (run there) checks the hash the
# script was given before it writes anything. Files of an older copy that the new one no longer has are
# removed; nothing else in the folder is touched (a site's .env, recipes of its own).
COPY_WANT, COPY_END = "BB_WANT_COPY", "BB_COPY_END"
UNPACK_PY = r"""
import base64, hashlib, io, json, os, select, sys, tarfile

dest, want, keep = sys.argv[1], sys.argv[2], sys.argv[3].split(",")


def fail(why):
    print("BB_ERR " + why)
    sys.stdout.flush()
    sys.exit(5)


def ours(name):                       # a file a copy may hold: nothing else is ever written or removed
    parts = name.split("/")
    if not name or name.startswith("/") or not all(p and p not in (".", "..") for p in parts):
        return False
    return name == "VENDOR.json" or any(name == k or (k.endswith("/") and name.startswith(k)) for k in keep)


def linked(name):                     # a folder on the way to it that is a link to somewhere else
    path = dest
    for part in name.split("/")[:-1]:
        path = os.path.join(path, part)
        if os.path.islink(path):
            return path
    return None


def seconds(doc):
    t = doc.get("commit_time") if isinstance(doc, dict) else None
    return t if isinstance(t, int) and not isinstance(t, bool) else None


def main():
    if not select.select([sys.stdin], [], [], 120)[0]:
        fail("the copy was not sent: nothing was changed")
    lines = []
    for line in sys.stdin:
        line = line.strip()
        if line == "BB_COPY_END":
            break
        lines.append(line)
    else:
        fail("the copy stopped before its end: nothing was changed")
    try:
        data = base64.b64decode("".join(lines))
    except ValueError:
        data = b""
    if hashlib.sha256(data).hexdigest() != want:
        fail("the copy is not the one this app sent: nothing was changed")
    tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    members = tar.getmembers()
    for m in members:
        if not m.isfile() or not ours(m.name):
            fail("the copy holds something it may not: %s: nothing was changed" % m.name)
    new = set(m.name for m in members)
    try:
        arriving = json.loads(tar.extractfile("VENDOR.json").read().decode("utf-8"))
    except (KeyError, ValueError, AttributeError):
        fail("the copy does not say what it is: nothing was changed")
    old, was = set(), None
    try:
        with open(os.path.join(dest, "VENDOR.json")) as f:
            was = json.load(f)
    except (OSError, ValueError):
        pass
    if isinstance(was, dict) and isinstance(was.get("files"), dict):
        old = set(k for k in was["files"] if isinstance(k, str))
    # this machine decides too: an app that is itself behind never takes it back
    if seconds(was) is not None and seconds(arriving) is not None and seconds(was) > seconds(arriving):
        fail("dgx-serve here is newer than the copy this app carries: nothing was changed (update the app)")
    for m in members:                 # looked at before anything is written
        path = os.path.join(dest, *m.name.split("/"))
        if linked(m.name):
            fail("%s is a link to another place, and this app does not write through one: nothing was changed" % linked(m.name))
        if os.path.isdir(path) and not os.path.islink(path):
            fail("%s is a folder where dgx-serve has a file: nothing was changed" % path)

    made = not os.path.lexists(dest)
    written, folders = [], []
    try:                              # every file beside its place first: a full disk changes nothing
        for m in members:
            path = os.path.join(dest, *m.name.split("/"))
            parent, missing = os.path.dirname(path), []
            while not os.path.isdir(parent):
                missing.append(parent)
                parent = os.path.dirname(parent)
            for d in reversed(missing):
                os.mkdir(d)
                folders.append(d)
            if os.path.lexists(path + ".bbnew"):          # left by a run that was stopped, or put there: never written through
                os.remove(path + ".bbnew")
            written.append(path)
            fd = os.open(path + ".bbnew", os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(tar.extractfile(m).read())
            os.chmod(path + ".bbnew", 0o755 if m.mode & 0o100 else 0o644)
    except OSError as e:
        tidy(written, folders, made)
        fail("could not write the copy (%s): nothing was changed" % e)

    moved = []                        # then each into place, the one before it kept until all are in
    try:
        for path in written:
            had = os.path.lexists(path)
            if had:
                os.replace(path, path + ".bbold")         # a script that is running keeps the file it opened
            moved.append((path, had))
            os.replace(path + ".bbnew", path)
    except OSError as e:
        try:
            for path, had in reversed(moved):
                if had:
                    os.replace(path + ".bbold", path)
                elif os.path.lexists(path):
                    os.remove(path)
        except OSError as e2:
            fail("could not put the copy in place (%s), and could not put back what was there (%s): "
                 "dgx-serve in %s is part old and part new; Update again once that is mended" % (e, e2, dest))
        tidy(written, folders, made)
        fail("could not put the copy in place (%s): what was there was put back" % e)
    for path, had in moved:
        if had:
            try:
                os.remove(path + ".bbold")
            except OSError:
                pass

    lower = set(n.lower() for n in new)
    for name in sorted(old - new):    # what the copy before had and this one has not; never anything else
        if not ours(name) or name.lower() in lower or linked(name):
            continue
        parts = name.split("/")
        path = os.path.join(dest, *parts)
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                continue
            os.remove(path)
        except OSError:
            continue
        for depth in range(len(parts) - 1, 0, -1):        # and the folders it leaves empty, never dest itself
            try:
                os.rmdir(os.path.join(dest, *parts[:depth]))
            except OSError:
                break


def tidy(written, folders, made):
    for path in written:
        try:
            os.remove(path + ".bbnew")
        except OSError:
            pass
    for d in reversed(folders):
        try:
            os.rmdir(d)
        except OSError:
            pass
    if made:
        try:
            os.rmdir(dest)
        except OSError:
            pass


try:
    main()
except SystemExit:
    raise
except Exception as e:                # never a bare traceback in someone's log
    fail("unpacking stopped: %s: %s; look at %s before trying again" % (type(e).__name__, e, dest))
"""

INSTALL_SH = r"""
export PATH="$HOME/.local/bin:$PATH:/opt/homebrew/bin:/usr/local/bin"
D="$HOME/dgx-serve"
if command -v rack >/dev/null 2>&1; then
  echo "dgx-serve is here already: $(rack version 2>/dev/null </dev/null | head -1)"
else
  if ! python3 -c 1 >/dev/null 2>&1 </dev/null; then
    case "$(uname -s)" in
      Darwin) echo "BB_ERR python3 is missing: on this Mac, run xcode-select --install (Apple's command line tools), then try again" ;;
      *) echo "BB_ERR python3 is missing: sudo apt install -y python3 git, then try again" ;;
    esac
    exit 4
  fi
  if [ -e "$D" ] && [ ! -x "$D/rack" ]; then echo "BB_ERR $D is there and is not dgx-serve: move it away, then try again"; exit 4; fi
  if [ ! -x "$D/rack" ]; then
    if [ -n "$BB_COPY" ]; then
      echo "putting dgx-serve $BB_COPY_IS into $D, from the copy this app carries"
      echo "BB_WANT_COPY"
      python3 -c "$BB_UNPACK" "$D" "$BB_COPY" "$BB_KEEP" || exit 5        # it says why itself (BB_ERR)
    elif git --version >/dev/null 2>&1; then
      echo "downloading dgx-serve into $D (git clone)"
      git clone -q --depth 1 "$BB_GIT" "$D" || exit 5
    elif command -v curl >/dev/null 2>&1; then
      echo "downloading dgx-serve into $D"
      mkdir -p "$D" && curl -fsSL "$BB_TARBALL" | tar -xz --strip-components 1 -C "$D" || exit 5
    else
      echo "BB_ERR neither git nor curl is here to download dgx-serve: sudo apt install -y git, then try again"; exit 4
    fi
  fi
  "$D/rack" install || exit 5
fi
echo "rack init: what this machine is and what serving here needs"
rack init || exit 6
echo "BB_INSTALLED"
"""


# Update: the copy over the dgx-serve a machine has. Only over a copy: a folder git keeps is somebody's
# working folder and is left to git pull. What serves keeps serving; rack is not restarted by this.
UPDATE_SH = r"""
export PATH="$HOME/.local/bin:$PATH:/opt/homebrew/bin:/usr/local/bin"
RK=$(command -v rack 2>/dev/null || true)
[ -n "$RK" ] || [ ! -x "$HOME/dgx-serve/rack" ] || RK="$HOME/dgx-serve/rack"
[ -n "$RK" ] || { echo "BB_ERR dgx-serve is not on this machine yet: Install puts it there"; exit 4; }
python3 -c 1 >/dev/null 2>&1 </dev/null || { echo "BB_ERR python3 is missing on this machine: the update needs it"; exit 4; }
R=$(python3 -c 'import os, sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "$RK" </dev/null)
[ -n "$R" ] && [ -x "$R/rack" ] || { echo "BB_ERR could not tell where dgx-serve is on this machine"; exit 4; }
if [ -e "$R/.git" ] || git -C "$R" ls-files --error-unmatch rack >/dev/null 2>&1 </dev/null; then
  echo "BB_ERR dgx-serve in $R is a git checkout: update it there with git pull"; exit 4
fi
echo "there now: $("$R/rack" version 2>/dev/null </dev/null | head -1), in $R"
echo "updating it to dgx-serve $BB_COPY_IS, from the copy this app carries"
echo "BB_WANT_COPY"
python3 -c "$BB_UNPACK" "$R" "$BB_COPY" "$BB_KEEP" || exit 5              # it says why itself (BB_ERR)
echo "there now: $("$R/rack" version 2>/dev/null </dev/null | head -1)"
echo "what is serving keeps serving; the monitor and the gate take the new files when they next start"
echo "BB_UPDATED"
"""


def compare(there, here):
    """How a machine's dgx-serve stands against the copy this app carries. there: what its
    `rack version --json` said; here: rackcopy.info(). Returns {"state", "there", "here", "can_update",
    "note"}: same; older (Update brings it level); newer (this app is the one behind); checkout (a git
    checkout: git pull, never this app); unknown (it does not say what it is); none (this app carries no copy)."""
    there = there if isinstance(there, dict) else {}
    commit = str(there.get("commit") or "")
    said = ("%s %s" % (there.get("version") or "", commit)).strip()
    if not here:
        return {"state": "none", "there": said, "here": "", "can_update": False, "note": ""}
    mine = ("%s %s" % (here["version"], here["short"])).strip()
    out = {"there": said, "here": mine, "can_update": False, "note": ""}
    t1, t2 = there.get("commit_time"), here.get("commit_time")
    timed = isinstance(t1, int) and isinstance(t2, int) and not isinstance(t1, bool)
    if len(commit) >= 7 and here["commit"].startswith(commit):
        return dict(out, state="same")
    if commit and not there.get("copy"):
        age = "" if not timed else (", older than the copy this app carries" if t1 < t2 else ", newer than the copy this app carries")
        return dict(out, state="checkout", note="a git checkout%s: it is updated there, with git pull" % age)
    if commit and timed and t1 > t2:
        return dict(out, state="newer", note="newer than the copy this app carries (%s): update this app" % mine)
    if commit and timed:
        return dict(out, state="older", can_update=True, note="older than the copy this app carries (%s)" % mine)
    return dict(out, state="unknown", can_update=True,
                note="it does not say which commit it is; this app carries %s" % mine)


def the_copy():
    """The app's own copy, ready to send: (info, tar.gz bytes, sha256), or (None, b"", "") when this
    app carries none. A copy that is there and not whole is never passed over in silence: PairError."""
    kind, bad = rackcopy.state()
    if kind == "none":
        return None, b"", ""
    try:
        if kind != "whole":
            raise ValueError(bad[0] if bad else "it does not verify")
        data, sha = rackcopy.pack()
        info = rackcopy.info()
        if not info:
            raise ValueError("it does not verify")
    except ValueError as e:
        raise PairError("this ByteBunker's own copy of dgx-serve is damaged (%s): install ByteBunker again" % e)
    return info, data, sha


def _copy_head(copy, sha):
    import shlex
    return "BB_COPY=%s; BB_COPY_IS=%s; BB_KEEP=%s; BB_UNPACK=%s; " % (
        shlex.quote(sha), shlex.quote(("%s %s" % (copy["version"], copy["short"])).strip()),
        shlex.quote(",".join(rackcopy.KEEP)), shlex.quote(UNPACK_PY))


def _on(keys, target, script):
    """The command that runs script on target (LOCAL: here; else over your own ssh, with no terminal:
    a config that forces one would echo what is sent)."""
    import shlex
    if target == LOCAL:
        return ["wsl.exe", "-e", "bash", "-lc", script] if sys.platform == "win32" else ["/bin/bash", "-c", script]
    return keys.argv(target, own_key=False, first=True, extra=("-T",)) + ["bash -c " + shlex.quote(script)]


def _answers(data):
    import base64
    return {COPY_WANT: base64.encodebytes(data).decode("ascii") + COPY_END + "\n"}


def update_plan(keys, target):
    """How to bring target's dgx-serve to this app's copy (LOCAL: here; else over your own ssh):
    {"argv", "answers", "copy"}, or None when this app carries no copy. PairError: a damaged copy."""
    copy, data, sha = the_copy()
    if not copy:
        return None
    return {"argv": _on(keys, target, _copy_head(copy, sha) + UPDATE_SH), "answers": _answers(data), "copy": copy}


def install_script(copy=None, sha=""):
    """The script that installs dgx-serve. copy (rackcopy.info()) and sha (of the packed copy): the
    script asks for the copy on its stdin instead of downloading."""
    import shlex
    head = "BB_GIT=%s; BB_TARBALL=%s; " % (shlex.quote(os.environ.get("BYTEBUNKER_DGX_SERVE_GIT") or DGX_SERVE_GIT),
                                          shlex.quote(os.environ.get("BYTEBUNKER_DGX_SERVE_TARBALL") or DGX_SERVE_TARBALL))
    return head + (_copy_head(copy, sha) if copy else "") + INSTALL_SH


def install_plan(keys, target):
    """How to install dgx-serve on target (LOCAL: here; else over your own ssh):
    {"argv", "answers", "copy"}. answers goes to agents.run_streaming: what the script may ask for.
    The app's own copy when it carries one; GitHub when it carries none (a source checkout without
    one), or when BYTEBUNKER_DGX_SERVE_GIT or _TARBALL names a place to download from. PairError: the
    app's copy is there and damaged (nothing is downloaded in its place)."""
    copy, data, sha = None, b"", ""
    if not (os.environ.get("BYTEBUNKER_DGX_SERVE_GIT") or os.environ.get("BYTEBUNKER_DGX_SERVE_TARBALL")):
        copy, data, sha = the_copy()
    return {"argv": _on(keys, target, install_script(copy, sha)), "answers": _answers(data) if copy else None, "copy": copy}


def _last(text, n=3):
    lines = [l for l in (text or "").strip().splitlines() if l.strip()]
    return " | ".join(lines[-n:])[:400]


def ssh_hostname(target):
    """The address ssh would connect to for target (an alias resolves through ~/.ssh/config)."""
    try:
        r = subprocess.run(["ssh", "-G", target], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        for line in r.stdout.splitlines():
            if line.startswith("hostname "):
                return line.split(None, 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return host_of(target)


def ask(keys, target, emit, timeout=90):
    """Run rack pair on target. ("paired", info with secrets) or
    ("needs_key", the command to run there). PairError says why not."""
    if not TARGET.match(target or ""):
        raise PairError("that is not an ssh destination: user@host, or a host from ~/.ssh/config")
    pub = keys.public("bytebunker@" + socket.gethostname().split(".")[0])
    name = keys.app_name()
    emit("this app's key: %s (%s)" % (keys.fingerprint() or "ed25519", name))
    emit("asking %s with your own ssh: rack pair" % target)
    try:
        r = subprocess.run(keys.argv(target, own_key=False, first=True) + [PAIR_CMD % (pub, name)],
                           capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise PairError("ssh is not installed on this computer (OpenSSH's client)")
    except subprocess.TimeoutExpired:
        raise PairError("%s did not answer in %d s" % (target, timeout))
    out, err = r.stdout or "", r.stderr or ""
    if r.returncode == 0:
        return "paired", parse(out)
    if "BB_NO_RACK" in out:
        raise PairError("dgx-serve is not on %s: there is no rack command there. Install it on that machine, "
                        "then pair again." % target)
    if "Host key verification failed" in err or "IDENTIFICATION HAS CHANGED" in err:
        raise PairError("%s's host key is not the one recorded before: the machine was reinstalled, or something is "
                        "in between. If you know which, remove its line from ~/.ssh/known_hosts (and %s), then pair "
                        "again." % (target, keys.known_hosts))
    if r.returncode == 255 and ("Permission denied" in err or "Too many authentication failures" in err):
        emit("your ssh to %s wants a password or a key this app cannot use; trying this app's own key" % target)
        try:
            r2 = subprocess.run(keys.argv(target, first=True) + ["rack pair --json"], capture_output=True, text=True,
                                timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            r2 = None
        if r2 is not None and r2.returncode == 0:
            return "paired", parse(r2.stdout)
        return "needs_key", {"command": "rack pair --key '%s' --name %s" % (pub, name), "target": target}
    if r.returncode == 255:
        raise PairError("could not reach %s: %s" % (target, _last(err)))
    said = _last(err) or _last(out)
    if "unknown command: pair" in said:
        raise PairError("the dgx-serve on %s is older than this app (it has no rack pair): update it there "
                        "(git pull in its checkout), then pair again" % target)
    raise PairError("rack pair on %s failed: %s" % (target, said or "exit %d" % r.returncode))


def parse(text):
    try:
        d = json.loads((text or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise PairError("rack pair did not answer with JSON: " + _last(text))
    if not isinstance(d, dict) or not isinstance(d.get("engine"), dict) or not isinstance(d.get("monitor"), dict):
        raise PairError("rack pair answered in a shape this app does not know (schema %r)" % (d.get("schema") if isinstance(d, dict) else None))
    return d


def _urlhost(h):
    return "[%s]" % h if ":" in h and not h.startswith("[") else h


def _get(url, token=None, timeout=3.0):
    req = urllib.request.Request(url, headers=dict({"Accept": "application/json", "User-Agent": "bytebunker"},
                                                   **({"Authorization": "Bearer " + token} if token else {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(4 << 20).decode("utf-8", "replace"))


def find(target, info, timeout=3.0):
    """The engine's and the monitor's URLs as this computer reaches them:
    the first address, in order, that answers (the one ssh used, the
    tailnet's, the LAN's). (engine_url or None, monitor_url or None, tried)."""
    hosts = []
    for h in [ssh_hostname(target)] + [a.get("ip") for a in info.get("addresses") or []] \
            + [a.get("name") for a in info.get("addresses") or []] + [info.get("hostname")]:
        if h and isinstance(h, str) and h not in hosts:     # loopback too: the app may run on the rack itself
            hosts.append(h)
    eng, mon = info["engine"], info["monitor"]

    def engine(h):
        url = "http://%s:%d" % (_urlhost(h), int(eng.get("port") or 8888))
        try:
            d = _get(url + "/v1/models", eng.get("key") or None, timeout)
            return url if isinstance(d.get("data"), list) else None
        except Exception:   # noqa: BLE001  (refused, timed out, not an engine)
            return None

    def monitor(h):
        url = "http://%s:%d" % (_urlhost(h), int(mon.get("port") or 9177))
        try:
            hello = _get(url + "/v1/hello", None, timeout)
            if not isinstance(hello, dict):
                return None
            _get(url + "/v1/cluster", mon.get("token") or None, timeout)      # the token works too
            return url
        except Exception:   # noqa: BLE001
            return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        engines = list(ex.map(engine, hosts))
        monitors = list(ex.map(monitor, hosts)) if mon.get("token") else [None] * len(hosts)
    return next((u for u in engines if u), None), next((u for u in monitors if u), None), hosts


def summary(target, info, engine_url, monitor_url):
    """What pairing found, without the secrets: for the screen and bb."""
    s = (info["engine"].get("serving") or {})
    return {"target": target, "name": info.get("name") or host_of(target), "platform": info.get("platform") or "",
            "rack_version": info.get("rack_version") or "", "hostname": info.get("hostname") or "",
            "addresses": info.get("addresses") or [], "apps": info.get("apps") or [],
            "engine": {"url": engine_url, "port": info["engine"].get("port"), "has_key": bool(info["engine"].get("key")),
                       "answering": bool(info["engine"].get("answering")),
                       "serving": {k: s.get(k) for k in ("recipe", "model", "served_name", "engine") if s.get(k)} or None},
            "monitor": {"url": monitor_url, "port": info["monitor"].get("port"), "running": bool(info["monitor"].get("running")),
                        "has_token": bool(info["monitor"].get("token"))}}


class Pending:
    """Pairings found and not yet saved, kept here (they hold the engine key
    and the monitor token) and gone after 15 minutes."""
    TTL = 900

    def __init__(self):
        self._d, self._lock = {}, threading.Lock()

    def put(self, item):
        pid = "pair-" + uuid.uuid4().hex[:12]
        with self._lock:
            now = time.time()
            for k in [k for k, v in self._d.items() if now - v["at"] > self.TTL]:
                self._d.pop(k, None)
            self._d[pid] = dict(item, at=now)
        return pid

    def take(self, pid):
        with self._lock:
            item = self._d.pop(pid, None)
        if not item or time.time() - item["at"] > self.TTL:
            return None
        return item


def unique(name, taken):
    base, n = name or "rack", 2
    while name in taken:
        name = "%s-%d" % (base, n)
        n += 1
    return name


def apply(cfg, item, gateway=True, monitor=True, gw_normalize=None, now_ms=None):
    """Save a pairing into cfg: the rack, and the engine as a gateway and the
    monitor when found and wanted. Pairing a rack again updates what it
    added before. Returns the rack entry."""
    info, target = item["info"], item["target"]
    racks = [r for r in (cfg.get("racks") or []) if isinstance(r, dict)]
    old = next((r for r in racks if r.get("ssh") == target), None)
    name = (old or {}).get("name") or unique(NAME.sub("-", info.get("name") or host_of(target))[:60],
                                              {r.get("name") for r in racks})
    rack = {"name": name, "ssh": target, "paired": True, "app": item.get("app") or "",
            "platform": info.get("platform") or "", "paired_at": now_ms or int(time.time() * 1000)}
    if item.get("engine_url") and gateway:
        gws = [g for g in (cfg.get("gateways") or []) if isinstance(g, dict)]
        url = item["engine_url"] + "/v1"
        g = next((g for g in gws if g.get("name") == (old or {}).get("gateway")), None) \
            or next((g for g in gws if g.get("url") == url), None)
        if g is None:
            g = {"name": unique(name, {x.get("name") for x in gws}), "enabled": True}
            gws.append(g)
        g.update(url=url, key=info["engine"].get("key") or "", kind="dgx-serve")
        cfg["gateways"] = gws
        rack["gateway"] = g["name"]
        if gw_normalize:
            gw_normalize(cfg)
    elif old and old.get("gateway"):
        rack["gateway"] = old["gateway"]
    if item.get("monitor_url") and monitor:
        mons = [m for m in (cfg.get("monitors") or []) if isinstance(m, dict)]
        m = next((m for m in mons if m.get("name") == (old or {}).get("monitor")), None) \
            or next((m for m in mons if m.get("url") == item["monitor_url"]), None)
        if m is None:
            m = {"name": unique(name, {x.get("name") for x in mons}), "enabled": True}
            mons.append(m)
        m.update(url=item["monitor_url"], token=info["monitor"].get("token") or "")
        cfg["monitors"] = mons
        rack["monitor"] = m["name"]
    elif old and old.get("monitor"):
        rack["monitor"] = old["monitor"]
    if old:
        racks[racks.index(old)] = rack
    else:
        racks.append(rack)
    cfg["racks"] = racks
    return rack


def apply_local(cfg, info, gw_normalize=None):
    """After serving on this computer: its engine as the gateway "this computer"
    (and its monitor, when one runs), from `rack pair --json` read here."""
    eng, mon = info.get("engine") or {}, info.get("monitor") or {}
    added = {}
    if eng.get("port"):
        gws = [g for g in (cfg.get("gateways") or []) if isinstance(g, dict)]
        url = "http://127.0.0.1:%d/v1" % int(eng["port"])
        g = next((g for g in gws if g.get("url") == url), None) or next((g for g in gws if g.get("name") == "this computer"), None)
        if g is None:
            g = {"name": unique("this computer", {x.get("name") for x in gws}), "enabled": True}
            gws.append(g)
        g.update(url=url, key=eng.get("key") or "", kind="dgx-serve")
        cfg["gateways"] = gws
        added["gateway"] = g["name"]
        if gw_normalize:
            gw_normalize(cfg)
    if mon.get("running") and mon.get("port") and mon.get("token"):
        mons = [m for m in (cfg.get("monitors") or []) if isinstance(m, dict)]
        url = "http://127.0.0.1:%d" % int(mon["port"])
        m = next((m for m in mons if m.get("url") == url), None)
        if m is None:
            m = {"name": unique("this computer", {x.get("name") for x in mons}), "enabled": True}
            mons.append(m)
        m.update(url=url, token=mon["token"])
        cfg["monitors"] = mons
        added["monitor"] = m["name"]
    return added
