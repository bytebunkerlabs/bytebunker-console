"""Add a rack: pairing over ssh, then every rack action with the app's own
key. A stand-in ssh plays sshd: the app's key reaches only its forced
command (`rack remote --app <name>`), your own ssh can be made to want a
password or to time out, and `ssh -G` resolves to this machine, where a fake
engine (with a key) and a fake monitor (with a token) answer."""
import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
from test_api import Server  # noqa: E402
from test_monitors import FakeMonitor  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402

SSH = r'''#!/bin/sh
F=__F__
printf '%s\n' "$*" >> "$F/ssh.log"
key=""
while [ $# -gt 0 ]; do
  case "$1" in
    -G) echo "hostname 127.0.0.1"; exit 0 ;;
    -i) key=$2; shift 2 ;;
    -o|-p|-l|-F|-J) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
target=$1; shift
[ -f "$F/down" ] && { echo "ssh: connect to host ${target#*@} port 22: Operation timed out" >&2; exit 255; }
if [ -n "$key" ]; then
  body=$(cut -d' ' -f2 "$key.pub")
  grep -q "$body" "$F/authorized_keys" 2>/dev/null || { echo "$target: Permission denied (publickey)." >&2; exit 255; }
  app=$(grep "$body" "$F/authorized_keys" | sed -n 's/.* bytebunker:\(.*\)$/\1/p')
  R="$F/bin/rack"; [ -x "$R" ] || R="$F/home/.local/bin/rack"
  SSH_ORIGINAL_COMMAND="$*" exec "$R" remote --app "$app"
fi
[ -f "$F/password-only" ] && { echo "$target: Permission denied (publickey,password)." >&2; exit 255; }
# a line that damages what is sent: stdin passes through the program a test puts at $F/garble
[ -x "$F/garble" ] && { "$F/garble" 2>/dev/null | HOME="$F/home" /bin/sh -c "$*"; exit $?; }
HOME="$F/home" exec /bin/sh -c "$*"
'''

RACK = r'''#!/bin/sh
F=__F__
case "$1" in
  install) mkdir -p "$HOME/.local/bin"; ln -sf "$(cd "$(dirname "$0")" && pwd)/rack" "$HOME/.local/bin/rack"; echo "installed: $HOME/.local/bin/rack" ;;
  init) echo "box: a DGX Spark, ready to serve" ;;
  version)
    # as dgx-serve does: a copy (a VENDOR.json and no .git beside the real file) says which commit it is.
    # A test makes it fail ($F/version-fails), or answer as a git checkout would ($F/checkout-says).
    [ -f "$F/version-fails" ] && { echo "rack: cannot read its own files" >&2; exit 1; }
    D=$(python3 -c 'import os, sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "$0")
    if [ "$2" = --json ] && [ -e "$D/.git" ] && [ -f "$F/checkout-says" ]; then
      cat "$F/checkout-says"
    elif [ "$2" = --json ] && [ -f "$D/VENDOR.json" ] && [ ! -e "$D/.git" ]; then
      c=$(sed -n 's/^ *"commit": *"\([0-9a-f]\{7\}\)[0-9a-f]*".*/\1/p' "$D/VENDOR.json" | head -1)
      t=$(sed -n 's/^ *"commit_time": *\([0-9][0-9]*\).*/\1/p' "$D/VENDOR.json" | head -1)
      echo "{\"schema\":1,\"version\":\"1.0.0-test\",\"commit\":\"$c\",\"commit_time\":${t:-null},\"copy\":true,\"json_schema\":1}"
    else
      echo "rack 1.0.0-test"
    fi ;;
  up) echo "serving $2 here: healthy" ;;
  platform) echo '{"schema":1,"platform":"mac","description":"Mac (test)","supported":true,"model_budget_mb":8192}' ;;
  recipes) echo '{"schema":1,"here":"mac","budget_mb":8192,"recipes":[{"name":"qwen3-8b","layout":"v2","location":"/r/qwen3-8b","model":"Qwen/Qwen3-8B","platforms":["mac","dgx"],"variants":{"mac":{"file":"/r/qwen3-8b/mac.env","engine":"llamacpp","weights_gb":5.0,"fits":true}}},{"name":"big","layout":"v2","model":"org/Big","platforms":["dgx"],"variants":{"dgx":{"file":"/r/big/dgx.env"}}}]}' ;;
  status) echo "serving"; echo "  nothing" ;;
  pair)
    shift; key=""; name=app
    while [ $# -gt 0 ]; do case "$1" in --key) key=$2; shift 2;; --name) name=$2; shift 2;; *) shift;; esac; done
    if [ -n "$key" ]; then
      set -- $key
      touch "$F/authorized_keys"; grep -v "$2" "$F/authorized_keys" > "$F/ak.tmp"; mv "$F/ak.tmp" "$F/authorized_keys"
      echo "command=\"rack remote --app $name\",restrict $1 $2 bytebunker:$name" >> "$F/authorized_keys"
    fi
    printf '{"schema":1,"rack_version":"1.0.0-test","name":"box","platform":"dgx","head":true,"hostname":"box",'
    printf '"addresses":[{"ip":"127.0.0.1","kind":"lan"}],'
    printf '"engine":{"port":__EPORT__,"key":"ek","answering":true,"serving":{"recipe":"qwen3-8b","model":"Qwen/Qwen3-8B","served_name":"fake-model"}},'
    printf '"monitor":{"port":__MPORT__,"token":"mt","running":true},"apps":[]}\n' ;;
  remote)
    app=$3
    printf '%s\n' "$app $SSH_ORIGINAL_COMMAND" >> "$F/remote.log"
    set -- $SSH_ORIGINAL_COMMAND
    [ "$1" = rack ] && shift
    case "$*" in
      "pair --json") exec "$0" pair --json ;;
      "version --json") exec "$0" version --json ;;
      "nodes --json") echo '{"schema":1,"nodes":[{"name":"box","role":"head"},{"name":"w1","ssh":"w1","role":"worker"}]}' ;;
      "recipes --json") echo '{"schema":1,"here":"dgx","recipes":[{"name":"qwen3-8b","layout":"v2","model":"Qwen/Qwen3-8B","platforms":["dgx"],"variants":{"dgx":{"file":"/r/qwen3-8b/dgx.env"}}}]}' ;;
      status) echo "serving"; echo "  qwen3-8b (Qwen/Qwen3-8B) with vllm under docker on box, since now" ;;
      "recipes show "*) echo "# /home/you/.config/dgx-serve/recipes/$3/model.env"; echo "MODEL=Qwen/Qwen3-8B" ;;
      "up "*) echo "serving $2: healthy" ;;
      "switch "*) echo "stopping what serves"; echo "switching to $2: loading" ;;
      unpair) grep -v "bytebunker:$app\$" "$F/authorized_keys" > "$F/ak.tmp"; mv "$F/ak.tmp" "$F/authorized_keys"; echo "removed 1 app key ($app)" ;;
      *) echo "rack remote: not one of the commands an app may run here: $*" >&2; exit 1 ;;
    esac ;;
  *) echo "unknown command: $1" >&2; exit 1 ;;
esac
'''


BASE64_LINE = re.compile(r"^[A-Za-z0-9+/=]{40,}$")       # a line of the packed copy (they are 76 long), should one ever be shown


def clean_path():
    """The test host's PATH without a real rack on it (dgx-serve may be installed here)."""
    return os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep)
                           if d and not os.path.exists(os.path.join(d, "rack")))


def text(path):
    with open(path) as f:
        return f.read()


def script(path, body):
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def make_copy(dest, files, commit="1" * 40, version="1.0.0-test", commit_time=1000):
    """A stand-in for the app's copy of dgx-serve: files {path: (text, "755" or "644")} and their VENDOR.json."""
    import rackcopy
    listed = {}
    for rel, (body, mode) in files.items():
        path = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, int(mode, 8))
        listed[rel] = {"mode": mode, "sha256": hashlib.sha256(body.encode()).hexdigest(), "size": len(body.encode())}
    with open(os.path.join(dest, rackcopy.NAME), "w") as f:                 # laid out as scripts/vendor_dgx_serve.py writes it
        json.dump({"source": rackcopy.SOURCE, "commit": commit, "version": version, "files": listed,
                   "tree": rackcopy.tree_hash(listed), "commit_time": commit_time}, f, indent=1, sort_keys=True)
    assert rackcopy.verify(dest) == [], rackcopy.verify(dest)
    return dest


def no_downloads(bindir, log):
    """git and curl that only write down that they were called: an install from the copy asks for neither."""
    for name in ("git", "curl"):
        script(os.path.join(bindir, name), '#!/bin/sh\necho "%s $*" >> %s\nexit 1\n' % (name, shlex.quote(log)))


@unittest.skipIf(sys.platform == "win32", "the stand-in ssh and rack are POSIX shell")
@unittest.skipIf(not shutil.which("ssh-keygen"), "pairing makes a key with ssh-keygen")
class AddARack(unittest.TestCase):
    def setUp(self):
        self.f = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.f, "bin"))
        os.makedirs(os.path.join(self.f, "home"))
        self.eng = FakeEngine(models=[{"id": "fake-model"}], api_key="ek").start()
        self.mon = FakeMonitor("mt", [{"name": "box"}])
        sub = lambda t: t.replace("__F__", self.f).replace("__EPORT__", str(self.eng.port)) \
            .replace("__MPORT__", self.mon.url.rsplit(":", 1)[1])
        script(os.path.join(self.f, "bin", "ssh"), sub(SSH))
        script(os.path.join(self.f, "bin", "rack"), sub(RACK))
        data = os.path.join(self.f, "data")
        os.makedirs(data)
        self.srv = Server(data, {}, env={"PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path()})

    def tearDown(self):
        self.srv.stop()
        self.eng.stop()
        self.mon.close()
        shutil.rmtree(self.f, ignore_errors=True)

    def pair(self, target="you@box"):
        import time
        from test_api import HttpError
        deadline = time.time() + 5
        while True:
            try:
                frames = self.srv.sse("/api/racks", method="POST", body={"action": "pair", "target": target},
                                      timeout=60, until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
                return [json.loads(x["data"]) for x in frames]
            except HttpError as e:
                # the last pairing's run lets go of its key just after its done frame: a moment later it is free
                if e.status != 409 or time.time() > deadline:
                    raise
                time.sleep(0.1)

    def found(self, frames):
        return next((x["found"] for x in frames if x.get("found")), None)

    def keys(self):
        p = os.path.join(self.f, "authorized_keys")
        return text(p).splitlines() if os.path.exists(p) else []

    def test_pairing_finds_the_engine_and_monitor_and_then_uses_only_the_apps_key(self):
        got = self.found(self.pair())
        self.assertEqual((got["name"], got["platform"]), ("box", "dgx"))
        self.assertEqual(got["engine"]["url"], "http://127.0.0.1:%d" % self.eng.port)
        self.assertEqual(got["monitor"]["url"], self.mon.url)
        self.assertEqual(got["engine"]["serving"]["recipe"], "qwen3-8b")
        self.assertNotIn("ek", json.dumps(got))                         # the secrets stay on the server
        (line,) = self.keys()
        self.assertTrue(line.startswith('command="rack remote --app ') and "bytebunker:" in line, line)
        st, r = self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        self.assertEqual(st, 200, r)
        self.assertEqual((r["rack"]["name"], r["rack"]["gateway"], r["rack"]["monitor"]), ("box", "box", "box"))
        cfg = json.loads(text(self.srv.cfg))
        self.assertEqual([(g["name"], g["url"], g["key"]) for g in cfg["gateways"]],
                         [("box", "http://127.0.0.1:%d/v1" % self.eng.port, "ek")])
        self.assertEqual([(m["name"], m["token"]) for m in cfg["monitors"]], [("box", "mt")])
        self.assertIn("fake-model", [m["id"] for m in self.srv.request("GET", "/api/models")[1]["data"]])
        # the rack card, the recipe and a deploy, all through the forced command
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["ok"], d["name"], d["serving"], d["paired"]), (True, "box", "qwen3-8b", True), d)
        st, d = self.srv.request("POST", "/api/rack", {"action": "show", "recipe": "qwen3-8b"})
        self.assertIn("MODEL=Qwen/Qwen3-8B", d["text"])
        self.assertTrue(d["file"].endswith("/qwen3-8b/model.env"), d["file"])
        out = self.srv.sse("/api/rack", method="POST", body={"action": "up", "recipe": "qwen3-8b"}, timeout=30,
                           until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        self.assertIn("serving qwen3-8b: healthy", [json.loads(x["data"]).get("line") for x in out])
        app = r["rack"]["app"]
        got_log = text(os.path.join(self.f, "remote.log")).splitlines()
        self.assertEqual([got_log[0]] + sorted(got_log[1:4]) + got_log[4:],
                         ["%s rack recipes --json" % app]
                         + sorted("%s rack %s" % (app, c) for c in ("status", "platform --json", "version --json"))
                         + ["%s rack %s" % (app, c) for c in ("recipes show qwen3-8b", "up qwen3-8b",
                                                              # after serving, its monitor (for Cluster), started when it is not running
                                                              "monitor status", "monitor up",
                                                              # and what it says now, so that monitor joins Cluster
                                                              "pair --json")])
        # after pairing, ssh only ever went as the app, with nothing else offered
        calls = [l for l in text(os.path.join(self.f, "ssh.log")).splitlines() if not l.startswith("-G")]
        self.assertTrue(all("IdentitiesOnly=yes" in c and "IdentityAgent=none" in c and "ControlPath=none" in c
                            for c in calls[1:]), calls)
        self.assertIn("StrictHostKeyChecking=accept-new", calls[0])
        self.assertIn("StrictHostKeyChecking=yes", calls[-1])

    def test_password_only_ssh_gets_the_one_command_to_run_there(self):
        open(os.path.join(self.f, "password-only"), "w").close()
        frames = self.pair()
        need = next(x["needs_key"] for x in frames if x.get("needs_key"))
        self.assertTrue(need["command"].startswith("rack pair --key 'ssh-ed25519 "), need)
        self.assertEqual(self.keys(), [])
        # what a person types on the machine, then Pair again: the app gets in with its own key
        argv = shlex.split(need["command"])
        subprocess.run([os.path.join(self.f, "bin", "rack")] + argv[1:], check=True, capture_output=True)
        got = self.found(self.pair())
        self.assertEqual(got["engine"]["url"], "http://127.0.0.1:%d" % self.eng.port)

    def test_what_cannot_work_says_why(self):
        os.rename(os.path.join(self.f, "bin", "rack"), os.path.join(self.f, "rack.off"))
        errs = [x["error"] for x in self.pair() if x.get("error")]
        self.assertTrue(errs and "dgx-serve is not on you@box" in errs[0], errs)
        os.rename(os.path.join(self.f, "rack.off"), os.path.join(self.f, "bin", "rack"))
        open(os.path.join(self.f, "down"), "w").close()
        errs = [x["error"] for x in self.pair() if x.get("error")]
        self.assertTrue(errs and errs[0].startswith("could not reach you@box: ssh: connect to host box"), errs)
        for bad in ("-oProxyCommand=touch /tmp/x", "you@-oProxyCommand=x", "a b", ""):
            st, r = self.srv.request("POST", "/api/racks", {"action": "pair", "target": bad})
            self.assertEqual(st, 400, bad)
        st, r = self.srv.request("POST", "/api/racks", {"action": "save", "pairing": "pair-nope"})
        self.assertEqual(st, 410)

    def test_a_streamed_run_closes_when_it_finishes(self):
        # the run's finished event is the stream's last; a stream that waited
        # for done_event between the two used to hold the connection 15 s more
        import http.client
        import time
        got = self.found(self.pair())
        self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        t = time.time()
        c.request("POST", "/api/rack", body=json.dumps({"action": "status"}),
                  headers={"Host": "127.0.0.1:%d" % self.srv.port, "Content-Type": "application/json",
                           "X-BB-Token": self.srv.token})
        body = c.getresponse().read().decode()                             # to the end: the server closes it
        c.close()
        self.assertIn('"phase": "done"', body)
        self.assertLess(time.time() - t, 5)

    def bb(self, *args):
        from test_bb import bb_env
        env = dict(bb_env(self.srv.data), PATH=os.path.join(self.f, "bin") + os.pathsep + clean_path())
        return subprocess.run([sys.executable, os.path.join(HERE, "..", "bb.py")] + list(args), input="",
                              capture_output=True, text=True, timeout=90, env=env, cwd=self.f)

    def test_bb_pairs_and_deploys(self):
        r = self.bb("pair", "you@box")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "paired box: gateway box, monitor box")
        self.assertIn("serving qwen3-8b", r.stderr)
        r = self.bb("racks")
        self.assertIn("this app's key", r.stdout)
        r = self.bb("deploy", "ls")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("* qwen3-8b", r.stdout)
        r = self.bb("deploy", "up", "qwen3-8b")                         # nobody to ask: it does not go ahead
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("Rerun with --yes", r.stderr)
        r = self.bb("deploy", "up", "qwen3-8b", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("serving qwen3-8b: healthy", r.stdout)

    def git_repo(self):
        """dgx-serve as the install clones it: a repo with the stand-in rack."""
        repo = os.path.join(self.f, "dgx-serve.git")
        os.makedirs(repo)
        shutil.copy(os.path.join(self.f, "bin", "rack"), os.path.join(repo, "rack"))
        git = lambda *a: subprocess.run(["git", "-C", repo] + list(a), check=True, capture_output=True)
        git("init", "-q")
        git("add", "rack")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "rack")
        return repo

    def install(self, target):
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "install", "target": target}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        return [json.loads(x["data"]) for x in frames]

    def test_install_over_ssh_then_pair(self):
        repo = self.git_repo()
        os.remove(os.path.join(self.f, "bin", "rack"))
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, env={
            "PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(),
            "BYTEBUNKER_DGX_SERVE_GIT": repo})
        errs = [x["error"] for x in self.pair() if x.get("error")]
        self.assertTrue(errs and "dgx-serve is not on you@box" in errs[0], errs)
        frames = self.install("you@box")
        lines = [x.get("line") for x in frames if x.get("line")]
        self.assertIn("downloading dgx-serve into %s/home/dgx-serve (git clone)" % self.f, lines)
        self.assertIn("box: a DGX Spark, ready to serve", lines)
        self.assertEqual([x["error"] for x in frames if x.get("error")], [])
        got = self.found(frames)
        self.assertEqual(got["engine"]["url"], "http://127.0.0.1:%d" % self.eng.port)
        self.assertEqual(len(self.keys()), 1)
        again = [x.get("line") for x in self.install("you@box")]     # a second time: it is there already
        self.assertIn("dgx-serve is here already: rack 1.0.0-test", again)

    def the_rack(self):
        sub = lambda t: t.replace("__F__", self.f).replace("__EPORT__", str(self.eng.port)) \
            .replace("__MPORT__", self.mon.url.rsplit(":", 1)[1])
        return sub(RACK)

    def carrying(self, copy):
        """The app again, carrying this copy of dgx-serve ("off": none)."""
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, keep_config=True, env={
            "PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(), "BYTEBUNKER_DGX_SERVE_COPY": copy})

    def copy_server(self):
        """The machine has no rack; the app carries a copy (the stand-in rack and one more file)."""
        copy = make_copy(os.path.join(self.f, "copy"), {"rack": (self.the_rack(), "755"), "lib/common.sh": ("RACK_VERSION=1.0.0-test\n", "644"),
                                                        "lib/old.sh": ("gone in the next\n", "644")})
        os.remove(os.path.join(self.f, "bin", "rack"))
        no_downloads(os.path.join(self.f, "bin"), os.path.join(self.f, "downloads.log"))
        self.carrying(copy)
        return copy

    def update(self, name="box"):
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "update", "name": name}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        return [json.loads(x["data"]) for x in frames]

    def stands(self):
        st, d = self.srv.request("GET", "/api/rack?rack=box")
        self.assertEqual(st, 200, d)
        return d["dgx_serve"]

    def test_a_machine_behind_the_apps_copy_is_marked_and_update_brings_it_level(self):
        import rackcopy
        self.copy_server()
        got = self.found(self.install("you@box"))
        self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        there = os.path.join(self.f, "home", "dgx-serve")
        s = self.stands()
        self.assertEqual((s["state"], s["can_update"], s["there"], s["here"]), ("same", False, "1.0.0-test 1111111", "1.0.0-test 1111111"), s)
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
        self.assertEqual(st, 409, r)
        self.assertTrue(r["error"].startswith("dgx-serve on box is already the one this app carries (1.0.0-test 1111111)"), r)
        self.assertIn("bb deploy update --again", r["error"])
        with open(os.path.join(there, ".env"), "w") as f:                                   # the machine's own settings
            f.write("HF_CACHE=/data\n")

        # the app is updated and carries a newer dgx-serve: the machine is behind, and says so
        newer = make_copy(os.path.join(self.f, "copy2"), {"rack": (self.the_rack() + "# two\n", "755"),
                                                          "lib/common.sh": ("RACK_VERSION=1.0.0-test\n", "644"),
                                                          "py/new.py": ("x = 1\n", "644")}, commit="2" * 40, commit_time=2000)
        self.carrying(newer)
        s = self.stands()
        self.assertEqual((s["state"], s["can_update"]), ("older", True), s)
        self.assertEqual(s["note"], "older than the copy this app carries (1.0.0-test 2222222)")
        frames = self.update()
        lines = [x.get("line") for x in frames if x.get("line")]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        self.assertEqual([x["error"] for x in frames if x.get("error")], [])
        self.assertEqual(next(x["updated"] for x in frames if x.get("updated")), {"rack": "box", "to": "1.0.0-test 2222222"})
        self.assertIn("updating it to dgx-serve 1.0.0-test 2222222, from the copy this app carries", lines)
        self.assertIn("there now: rack 1.0.0-test, in %s" % os.path.realpath(there), lines)
        self.assertEqual([l for l in lines if "BB_" in l or BASE64_LINE.match(l)], [])
        # git was asked one thing only, whether it keeps that folder; nothing was fetched
        asked = text(os.path.join(self.f, "downloads.log")).splitlines()
        self.assertEqual(asked, ["git -C %s ls-files --error-unmatch rack" % os.path.realpath(there)])
        self.assertEqual(rackcopy.manifest(there)["commit"], "2" * 40)
        self.assertEqual(rackcopy.verify(there), [".env is not in VENDOR.json"])            # the copy, and what was theirs
        self.assertEqual(text(os.path.join(there, ".env")), "HF_CACHE=/data\n")
        self.assertFalse(os.path.exists(os.path.join(there, "lib", "old.sh")))
        s = self.stands()                                                                   # asked again, not remembered
        self.assertEqual((s["state"], s["can_update"]), ("same", False), s)
        self.assertEqual(len(self.keys()), 1)                                               # still paired, with the same key

        # an app that is itself behind does not take the machine back
        self.carrying(os.path.join(self.f, "copy"))
        s = self.stands()
        self.assertEqual((s["state"], s["can_update"]), ("newer", False), s)
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
        self.assertEqual(st, 409, r)
        self.assertIn("newer than the copy this app carries (1.0.0-test 1111111): update this app", r["error"])
        self.assertEqual(rackcopy.manifest(there)["commit"], "2" * 40)

    def paired_copy(self):
        """box, installed from the app's copy (commit 1111111, time 1000) and paired; the folder it is in."""
        self.copy_server()
        got = self.found(self.install("you@box"))
        self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        return os.path.join(self.f, "home", "dgx-serve")

    def newer_copy(self, name="copy2"):
        return make_copy(os.path.join(self.f, name), {"rack": (self.the_rack() + "# two\n", "755")}, commit="2" * 40, commit_time=2000)

    def test_update_leaves_a_git_checkout_alone(self):
        import rackcopy
        there = self.paired_copy()
        self.carrying(self.newer_copy())
        os.makedirs(os.path.join(there, ".git"))                                           # somebody's working folder
        # the machine says nothing about itself ("rack 1.0.0-test"): this app does not know, and the machine refuses
        s = self.stands()
        self.assertEqual((s["state"], s["can_update"]), ("unknown", True), s)
        frames = self.update()
        self.assertEqual([x["error"] for x in frames if x.get("error")],
                         ["dgx-serve in %s is a git checkout: update it there with git pull" % os.path.realpath(there)])
        self.assertNotEqual(frames[-1]["exit"], 0)
        self.assertEqual(rackcopy.manifest(there)["commit"], "1" * 40)                      # untouched
        self.assertTrue(os.path.exists(os.path.join(there, "lib", "old.sh")))
        # the machine says it is a checkout: this app does not even try
        with open(os.path.join(self.f, "checkout-says"), "w") as f:
            f.write('{"schema":1,"version":"1.0.0-test","commit":"c0ffee1","commit_time":500,"copy":false,"json_schema":1}\n')
        self.carrying(os.path.join(self.f, "copy2"))                                        # (a fresh look, not a remembered one)
        s = self.stands()
        self.assertEqual((s["state"], s["can_update"]), ("checkout", False), s)
        self.assertEqual(s["note"], "a git checkout, older than the copy this app carries: it is updated there, with git pull")
        open(os.path.join(self.f, "ssh.log"), "w").close()
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
        self.assertEqual(st, 409, r)
        self.assertEqual(r["error"], "dgx-serve on box is a git checkout, older than the copy this app carries: it is updated there, with git pull")
        self.assertNotIn("BB_UNPACK", text(os.path.join(self.f, "ssh.log")))                # nothing was even sent
        # no .git in the folder itself, but git keeps its files (the folder sits inside a larger repository)
        shutil.rmtree(os.path.join(there, ".git"))
        os.remove(os.path.join(self.f, "checkout-says"))
        script(os.path.join(self.f, "bin", "git"), '#!/bin/sh\ncase "$*" in *"ls-files --error-unmatch rack") exit 0;; esac\nexit 1\n')
        self.carrying(os.path.join(self.f, "copy2"))
        self.assertEqual(self.stands()["state"], "older")
        frames = self.update()
        self.assertEqual([x["error"] for x in frames if x.get("error")],
                         ["dgx-serve in %s is a git checkout: update it there with git pull" % os.path.realpath(there)])
        self.assertEqual(rackcopy.manifest(there)["commit"], "1" * 40)

    def test_update_of_a_name_this_app_does_not_know_and_with_no_copy(self):
        self.paired_copy()
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "nope"})
        self.assertEqual((st, r["error"]), (404, "no machine named 'nope'"))
        self.carrying("off")
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
        self.assertEqual(st, 409, r)
        self.assertIn("carries no copy of dgx-serve", r["error"])
        st, d = self.srv.request("GET", "/api/rack?rack=box")
        self.assertEqual(d["dgx_serve"]["state"], "none")

    def test_a_machine_that_cannot_be_asked_is_not_updated(self):
        # not knowing is not a go: the app is the one behind here, and every way of not hearing so must stop it
        import rackcopy
        there = self.paired_copy()
        self.carrying(self.newer_copy())
        self.assertEqual(self.update()[-1]["exit"], 0)                                     # the machine: 2222222, time 2000
        self.carrying(os.path.join(self.f, "copy"))                                         # this app: 1111111, time 1000
        self.assertEqual(self.stands()["state"], "newer")

        def refused(why):
            open(os.path.join(self.f, "ssh.log"), "w").close()
            st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
            self.assertNotIn("BB_UNPACK", text(os.path.join(self.f, "ssh.log")), why)       # nothing was sent
            self.assertEqual(rackcopy.manifest(there)["commit"], "2" * 40, why)
            return st, r

        st, r = refused("it answers")
        self.assertEqual(st, 409, r)
        open(os.path.join(self.f, "version-fails"), "w").close()                            # rack fails with nothing on stdout
        st, r = refused("rack version fails")
        self.assertEqual(st, 502, r)
        self.assertIn("box did not say what its dgx-serve is, so nothing was sent: rack: cannot read its own files", r["error"])
        os.remove(os.path.join(self.f, "version-fails"))
        kept = text(os.path.join(self.f, "authorized_keys"))
        open(os.path.join(self.f, "authorized_keys"), "w").close()                          # the machine no longer takes this app's key
        st, r = refused("the key is not accepted")
        self.assertEqual(st, 502, r)
        self.assertIn("Permission denied", r["error"])
        with open(os.path.join(self.f, "authorized_keys"), "w") as f:
            f.write(kept)
        open(os.path.join(self.f, "down"), "w").close()                                     # the machine is off
        st, r = refused("the machine is off")
        self.assertEqual(st, 502, r)
        os.remove(os.path.join(self.f, "down"))
        # the same machine as a rack from before pairing (reached with your own ssh, in its folder): asked all the same
        self.srv.stop()
        cfg = json.loads(text(self.srv.cfg))
        cfg["racks"] = [{"name": "old", "ssh": "you@box", "dir": there, "paired": False}]
        with open(self.srv.cfg, "w") as f:
            json.dump(cfg, f)
        self.srv = Server(os.path.join(self.f, "data"), {}, keep_config=True, env={
            "PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(), "BYTEBUNKER_DGX_SERVE_COPY": os.path.join(self.f, "copy")})
        open(os.path.join(self.f, "ssh.log"), "w").close()
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "old"})
        self.assertEqual(st, 409, r)
        self.assertIn("newer than the copy this app carries (1.0.0-test 1111111): update this app", r["error"])
        self.assertNotIn("BB_UNPACK", text(os.path.join(self.f, "ssh.log")))
        self.assertEqual(rackcopy.manifest(there)["commit"], "2" * 40)

    def test_the_machine_itself_refuses_an_older_copy(self):
        # should this app be told the wrong thing, the machine still holds the line: it reads its own VENDOR.json
        import rackcopy
        there = self.paired_copy()
        self.carrying(self.newer_copy())
        self.assertEqual(self.update()[-1]["exit"], 0)
        self.carrying(os.path.join(self.f, "copy"))
        m = rackcopy.manifest(there)
        # to this app's key the machine "says" it is older than it is
        script(os.path.join(self.f, "bin", "rack"), "#!/bin/sh\n[ \"$1\" = remote ] && { echo '{\"version\":\"1.0.0-test\",\"commit\":\"0000000\","
               "\"commit_time\":1,\"copy\":true}'; exit 0; }\nexec %s \"$@\"\n" % shlex.quote(os.path.join(there, "rack")))
        self.assertEqual(self.stands()["state"], "older")
        frames = self.update()
        self.assertEqual([x["error"] for x in frames if x.get("error")],
                         ["dgx-serve here is newer than the copy this app carries: nothing was changed (update the app)"])
        self.assertNotEqual(frames[-1]["exit"], 0)
        self.assertEqual(rackcopy.manifest(there), m)
        self.assertEqual(rackcopy.verify(there), [])

    def test_the_same_copy_again_mends_a_damaged_machine(self):
        import rackcopy
        there = self.paired_copy()
        os.remove(os.path.join(there, "lib", "common.sh"))                                  # lost, and VENDOR.json still names the commit
        self.assertEqual(self.stands()["state"], "same")
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "box"})
        self.assertEqual(st, 409, r)
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "update", "name": "box", "again": True}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        self.assertEqual(json.loads(frames[-1]["data"])["exit"], 0, frames)
        self.assertEqual(rackcopy.verify(there), [])
        self.assertTrue(os.path.exists(os.path.join(there, "lib", "common.sh")))

    def test_a_damaged_copy_in_the_app_is_said_and_nothing_is_downloaded(self):
        copy = self.copy_server()
        with open(os.path.join(copy, "lib", "common.sh"), "a") as f:
            f.write("# changed after it was made\n")
        self.carrying(copy)
        frames = self.install("you@box")
        errs = [x["error"] for x in frames if x.get("error")]
        self.assertEqual(errs, ["this ByteBunker's own copy of dgx-serve is damaged (lib/common.sh was changed): install ByteBunker again"], frames)
        self.assertNotEqual(frames[-1]["exit"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.f, "downloads.log")))            # not quietly fetched from somewhere else
        self.assertFalse(os.path.exists(os.path.join(self.f, "home", "dgx-serve")))
        st, d = self.srv.request("GET", "/api/racks")
        self.assertIsNone(d["dgx_serve"])
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "local"})
        self.assertEqual(st, 409, r)
        self.assertIn("own copy of dgx-serve is damaged (lib/common.sh was changed)", r["error"])
        os.remove(os.path.join(copy, "VENDOR.json"))                                        # a folder with no list at all: damaged too
        self.carrying(copy)
        errs = [x["error"] for x in self.install("you@box") if x.get("error")]
        self.assertEqual(errs, ["this ByteBunker's own copy of dgx-serve is damaged (VENDOR.json is missing or cannot be read): install ByteBunker again"])
        self.assertFalse(os.path.exists(os.path.join(self.f, "downloads.log")))

    def test_bb_updates_a_machine(self):
        self.paired_copy()
        self.carrying(self.newer_copy())
        r = self.bb("deploy", "update", "--rack", "box")                                    # nobody to ask: it does not go ahead
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("dgx-serve on box (1.0.0-test 1111111) becomes 1.0.0-test 2222222; what it serves keeps running. Rerun with --yes", r.stderr)
        r = self.bb("deploy", "update", "--yes")                                            # no --rack: the first machine, as every bb deploy
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "dgx-serve on box is now 1.0.0-test 2222222")
        r = self.bb("deploy", "update", "--rack", "box", "--yes")                           # again: nothing to do, and it says how
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already the one this app carries", r.stderr)
        self.assertIn("bb deploy update --again", r.stderr)
        r = self.bb("deploy", "update", "--rack", "box", "--yes", "--again")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "dgx-serve on box is now 1.0.0-test 2222222")

    def test_install_over_ssh_from_the_apps_own_copy(self):
        import rackcopy
        copy = self.copy_server()
        frames = self.install("you@box")
        lines = [x.get("line") for x in frames if x.get("line")]
        there = os.path.join(self.f, "home", "dgx-serve")
        self.assertIn("putting dgx-serve 1.0.0-test 1111111 into %s, from the copy this app carries" % there, lines)
        self.assertIn("box: a DGX Spark, ready to serve", lines)
        self.assertEqual([x["error"] for x in frames if x.get("error")], [])
        self.assertEqual(frames[-1]["exit"], 0, frames)
        self.assertFalse(os.path.exists(os.path.join(self.f, "downloads.log")))            # nothing was downloaded
        self.assertEqual([l for l in lines if "BB_" in l or BASE64_LINE.match(l)], [])       # the hand-over is not shown
        # what is there is the copy, file for file, and it says which commit it is
        self.assertEqual(rackcopy.verify(there), [])
        self.assertEqual(rackcopy.manifest(there)["commit"], rackcopy.manifest(copy)["commit"])
        self.assertTrue(os.access(os.path.join(there, "rack"), os.X_OK))
        self.assertFalse(os.access(os.path.join(there, "lib", "common.sh"), os.X_OK))
        self.assertEqual(os.path.realpath(os.path.join(self.f, "home", ".local", "bin", "rack")),
                         os.path.realpath(os.path.join(there, "rack")))
        got = self.found(self.pair())                                                       # and it pairs
        self.assertEqual(got["engine"]["url"], "http://127.0.0.1:%d" % self.eng.port)
        again = [x.get("line") for x in self.install("you@box")]                            # a second time: it is there already
        self.assertIn("dgx-serve is here already: rack 1.0.0-test", again)

    def test_a_copy_damaged_on_the_way_installs_nothing(self):
        self.copy_server()
        # every A becomes B on the way, line by line, up to the end of what was sent
        script(os.path.join(self.f, "garble"), "#!%s\nimport sys\nfor line in sys.stdin:\n    sys.stdout.write(line.replace('A', 'B'))\n"
               "    sys.stdout.flush()\n    if line.strip() == 'BB_COPY_END':\n        break\n" % sys.executable)
        frames = self.install("you@box")
        errs = [x["error"] for x in frames if x.get("error")]
        self.assertEqual(errs, ["the copy is not the one this app sent: nothing was changed"], frames)
        self.assertNotEqual(frames[-1]["exit"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.f, "home", "dgx-serve")))
        self.assertFalse(os.path.exists(os.path.join(self.f, "home", ".local", "bin", "rack")))
        os.remove(os.path.join(self.f, "garble"))                                           # a good line: it goes in
        self.assertEqual(self.install("you@box")[-1]["exit"], 0)

    def test_a_source_named_by_hand_is_downloaded_not_copied(self):
        import racks
        old = dict(os.environ)
        try:
            os.environ["BYTEBUNKER_DGX_SERVE_COPY"] = make_copy(os.path.join(self.f, "c2"), {"rack": ("#!/bin/sh\n", "755")})
            os.environ.pop("BYTEBUNKER_DGX_SERVE_GIT", None)
            os.environ.pop("BYTEBUNKER_DGX_SERVE_TARBALL", None)
            plan = racks.install_plan(None, racks.LOCAL)
            self.assertEqual((plan["copy"]["version"], plan["copy"]["short"]), ("1.0.0-test", "1111111"))
            self.assertEqual(list(plan["answers"]), ["BB_WANT_COPY"])
            self.assertTrue(plan["answers"]["BB_WANT_COPY"].endswith("\nBB_COPY_END\n"))
            self.assertIn("BB_COPY=", plan["argv"][-1])
            for name in ("BYTEBUNKER_DGX_SERVE_GIT", "BYTEBUNKER_DGX_SERVE_TARBALL"):
                os.environ[name] = "https://example.invalid/x"
                plan = racks.install_plan(None, racks.LOCAL)
                self.assertEqual((plan["copy"], plan["answers"]), (None, None), name)
                self.assertNotIn("BB_COPY=", plan["argv"][-1])
                self.assertIn("https://example.invalid/x", plan["argv"][-1])
                del os.environ[name]
            os.environ["BYTEBUNKER_DGX_SERVE_COPY"] = "off"                                 # no copy: GitHub, as before
            plan = racks.install_plan(None, racks.LOCAL)
            self.assertEqual((plan["copy"], plan["answers"]), (None, None))
            self.assertIn(racks.DGX_SERVE_GIT, plan["argv"][-1])
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_install_says_what_is_missing(self):
        os.remove(os.path.join(self.f, "bin", "rack"))
        os.makedirs(os.path.join(self.f, "home", "dgx-serve"))       # a folder in the way
        frames = self.install("you@box")
        self.assertIn("is there and is not dgx-serve", " ".join(x.get("error") or "" for x in frames))
        self.assertNotEqual(frames[-1]["exit"], 0)

    def test_machines_find_then_one_click_deploy(self):
        cfgfile = os.path.join(self.f, "ssh_config")
        with open(cfgfile, "w") as f:
            f.write("Host box spark-x\n  HostName 127.0.0.1\nHost github.com\nHost w1\n  HostName 127.0.0.3\n")
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, env={
            "PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(),
            "BYTEBUNKER_SSH_CONFIG": cfgfile, "BYTEBUNKER_TAILNET": "off", "BYTEBUNKER_LOCAL_RACK": "off"})
        st, d = self.srv.request("POST", "/api/machines", {"action": "find"})
        self.assertEqual(st, 200, d)
        m, w1 = d["machines"]                                          # github.com is not a computer
        self.assertEqual((m["target"], m["aliases"], m["ok"]), ("box", ["box", "spark-x"], True), m)
        self.assertTrue(m["rack"], m)                                  # the stand-in rack is on its PATH
        self.assertTrue(d["here"]["ok"], d["here"])
        st, again = self.srv.request("GET", "/api/machines")
        self.assertEqual(again["at"], d["at"])
        frames = self.srv.sse("/api/machines", method="POST", body={"action": "deploy", "target": "box", "recipe": "qwen3-8b"},
                              timeout=60, until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        frames = [json.loads(x["data"]) for x in frames]
        lines = [x.get("line") for x in frames if x.get("line")]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        self.assertIn("serving qwen3-8b: healthy", lines)
        self.assertIn("this app talks to it now: gateway box, monitor box", lines)
        self.assertEqual(next(x["deployed"] for x in frames if x.get("deployed"))["rack"], "box")
        cfg = json.loads(text(self.srv.cfg))
        self.assertEqual([r["name"] for r in cfg["racks"]], ["box"])
        self.assertEqual([g["name"] for g in cfg["gateways"]], ["box"])
        st, d = self.srv.request("POST", "/api/machines", {"action": "find"})
        self.assertEqual([(x["target"], x["paired_as"], x["worker_of"]) for x in d["machines"]],
                         [("box", "box", ""), ("w1", "", "box")])
        st, r = self.srv.request("POST", "/api/machines", {"action": "deploy", "target": "w1", "recipe": "qwen3-8b"})
        self.assertEqual(st, 409, r)
        self.assertIn("a worker in box's rack", r["error"])
        for bad in ({"action": "deploy", "target": "-oProxyCommand=x", "recipe": "a"},
                    {"action": "deploy", "target": "box", "recipe": "a b"}):
            st, r = self.srv.request("POST", "/api/machines", bad)
            self.assertEqual(st, 400, bad)

    def test_agent_plane_found_machines_then_work_here(self):
        cfgfile = os.path.join(self.f, "ssh_config")
        with open(cfgfile, "w") as f:
            f.write("Host box\n  HostName 127.0.0.1\nHost worker1\n  HostName 127.0.0.7\n")
        for name, body in (("podman", 'case "$1" in --version) echo "podman version 5.0.0";; build) echo "built";; *) exit 0;; esac'),
                           ("uv", 'echo "uv 0.11.0"')):
            script(os.path.join(self.f, "bin", name), "#!/bin/sh\n" + body + "\n")
        src = os.path.join(self.f, "harness")
        os.makedirs(os.path.join(src, "scripts"))
        os.makedirs(os.path.join(src, "config"))
        with open(os.path.join(src, "scripts", "run_master.py"), "w") as f:
            f.write("# --goal-id --proto --spec\n")
        with open(os.path.join(src, "config", "config.example.yaml"), "w") as f:
            f.write("sandbox:\n  runner: docker\n")
        git = lambda *a: subprocess.run(["git", "-C", src] + list(a), check=True, capture_output=True)
        git("init", "-q"); git("add", "."); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "h")
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, env={
            "PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(), "BYTEBUNKER_HARNESS_SRC": src,
            "BYTEBUNKER_SSH_CONFIG": cfgfile, "BYTEBUNKER_TAILNET": "off", "BYTEBUNKER_LOCAL_RACK": "off"})
        got = self.found(self.pair())                                  # box serves models once it is paired
        self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        self.srv.request("POST", "/api/machines", {"action": "find"})
        st, d = self.srv.request("GET", "/api/agents/planes")
        kinds = {p["target"]: (p["kind"], p["selectable"]) for p in d["planes"]}
        self.assertEqual(kinds["local"], ("this computer", True))
        self.assertEqual(kinds["box"], ("model plane", False))
        self.assertEqual(kinds["worker1"], ("machine", True))
        st, r = self.srv.request("POST", "/api/agents", {"action": "plane", "target": "box"})
        self.assertEqual(st, 409, r)
        frames = self.srv.sse("/api/agents", method="POST", body={"action": "plane", "target": "worker1"}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        frames = [json.loads(x["data"]) for x in frames]
        lines = [x.get("line") for x in frames if x.get("line")]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        # the stand-in ssh runs here: a Mac picks Seatbelt (nothing to install, no image); elsewhere,
        # without bubblewrap, the stand-in podman
        # (a Linux CI runner may have, or install, bubblewrap: then it is that, with no image either)
        mac = sys.platform == "darwin"
        light = mac or any(l.startswith("sandbox: bubblewrap") for l in lines)
        self.assertIn("sandbox: Seatbelt, macOS's own: nothing to install" if mac else
                      next((l for l in lines if l.startswith("sandbox: bubblewrap")), "sandbox: podman version 5.0.0"), lines)
        runner = "auto" if light else "podman"
        self.assertIn("config/config.yaml made from the example (runner: %s)" % runner, lines)
        self.assertIn("agents work on worker1 now", lines)
        with open(os.path.join(self.f, "home", "bytebunker-harness", "config", "config.yaml")) as f:
            self.assertIn("runner: " + runner, f.read())
        cfg = json.loads(text(self.srv.cfg))
        self.assertEqual((cfg["agents"]["enabled"], cfg["agents"]["ssh"]), (True, "worker1"))
        st, d = self.srv.request("GET", "/api/agents/planes")
        self.assertTrue(next(p for p in d["planes"] if p["target"] == "worker1")["current"])

    def test_removing_a_rack_takes_its_key_back(self):
        got = self.found(self.pair())
        self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        self.assertEqual(len(self.keys()), 1)
        st, r = self.srv.request("POST", "/api/racks", {"action": "remove", "name": "box", "gateway": True, "monitor": True})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "its key is off you@box")
        self.assertEqual(self.keys(), [])
        cfg = json.loads(text(self.srv.cfg))
        self.assertEqual((cfg["racks"], cfg["gateways"], cfg["monitors"]), ([], [], []))


@unittest.skipIf(sys.platform == "win32", "the unpacking runs on the machine that serves: Linux, a Mac, or WSL")
class Unpack(unittest.TestCase):
    """racks.UNPACK_PY, the few lines that run on the machine: what was sent is checked before anything is written."""

    def setUp(self):
        self.f = tempfile.mkdtemp()                      # the machine: everything the unpacking could reach
        self.src = tempfile.mkdtemp()                    # the app's side: the copies it packs
        self.dest = os.path.join(self.f, "home", "dgx-serve")

    def tearDown(self):
        shutil.rmtree(self.f, ignore_errors=True)
        shutil.rmtree(self.src, ignore_errors=True)

    def packed(self, files, **kw):
        import rackcopy
        return rackcopy.pack(make_copy(tempfile.mkdtemp(dir=self.src), files, **kw))

    def unpack(self, data, sha, end=True, feed=None, keep=None):
        import racks
        import rackcopy
        feed = base64.encodebytes(data).decode() if feed is None else feed
        return subprocess.run([sys.executable, "-c", racks.UNPACK_PY, self.dest, sha, ",".join(keep or rackcopy.KEEP)],
                              input=feed + (racks.COPY_END + "\n" if end else ""), capture_output=True, text=True, timeout=60)

    def tree(self):
        """Everything under the test's folder: what is there, and what each file or link holds."""
        out = {}
        for base, dirs, names in os.walk(self.f):
            for n in dirs + names:
                path = os.path.join(base, n)
                rel = os.path.relpath(path, self.f)
                if os.path.islink(path):
                    out[rel] = "link to " + os.readlink(path)
                elif os.path.isfile(path):
                    out[rel] = text(path)
                else:
                    out[rel] = "folder"
        return out

    def refused(self, r, why):
        self.assertEqual((r.returncode, r.stderr), (5, ""), r.stdout)
        self.assertEqual(r.stdout.strip().splitlines(), ["BB_ERR " + why])

    V1 = {"rack": ("#!/bin/sh\necho one\n", "755"), "lib/old.sh": ("gone in the next\n", "644"), "lib/common.sh": ("V=1\n", "644"),
          "recipes/a/dgx.env": ("A=1\n", "644")}
    V2 = {"rack": ("#!/bin/sh\necho two\n", "755"), "lib/common.sh": ("V=2\n", "644"), "py/new.py": ("x = 1\n", "644"),
          "recipes/a/dgx.env": ("A=2\n", "644")}

    def first(self):
        data, sha = self.packed(self.V1)
        r = self.unpack(data, sha)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def second(self, **kw):
        data, sha = self.packed(self.V2, commit="2" * 40, commit_time=2000)
        return self.unpack(data, sha, **kw)

    def test_a_newer_copy_over_an_older_one(self):
        import rackcopy
        self.first()
        self.assertEqual(rackcopy.verify(self.dest), [])
        with open(os.path.join(self.dest, ".env"), "w") as f:                               # what the machine's owner keeps there
            f.write("HF_CACHE=/data\n")
        os.makedirs(os.path.join(self.dest, "recipes", "mine"))
        with open(os.path.join(self.dest, "recipes", "mine", "model.env"), "w") as f:
            f.write("MODEL=x\n")
        r = self.second()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(rackcopy.manifest(self.dest)["commit"], "2" * 40)
        self.assertFalse(os.path.exists(os.path.join(self.dest, "lib", "old.sh")))          # the older copy's, and not the newer's
        self.assertTrue(os.path.isdir(os.path.join(self.dest, "lib")))                       # a folder that still holds something stays
        self.assertEqual(text(os.path.join(self.dest, "rack")), "#!/bin/sh\necho two\n")
        self.assertEqual(text(os.path.join(self.dest, ".env")), "HF_CACHE=/data\n")          # theirs: left alone
        self.assertEqual(text(os.path.join(self.dest, "recipes", "mine", "model.env")), "MODEL=x\n")
        self.assertEqual(rackcopy.verify(self.dest), [".env is not in VENDOR.json", "recipes/mine/model.env is not in VENDOR.json"])
        self.assertEqual([n for n in self.tree() if n.endswith((".bbnew", ".bbold"))], [])

    def test_what_is_not_the_copy_that_was_sent_writes_nothing(self):
        data, sha = self.packed({"rack": ("#!/bin/sh\n", "755")})
        before = self.tree()
        for r, why in ((self.unpack(data, "0" * 64), "the copy is not the one this app sent: nothing was changed"),
                       (self.unpack(data[:-20], sha), "the copy is not the one this app sent: nothing was changed"),
                       (self.unpack(data, sha, end=False), "the copy stopped before its end: nothing was changed"),
                       (self.unpack(data, sha, feed="not base64 at all !!\n"), "the copy is not the one this app sent: nothing was changed"),
                       (self.unpack(data, sha, feed=""), "the copy is not the one this app sent: nothing was changed")):
            self.refused(r, why)
            self.assertEqual(self.tree(), before, why)

    def test_a_file_that_would_leave_the_folder_is_refused(self):
        import gzip
        import io
        import tarfile
        before = self.tree()
        for name, kind in (("../outside", tarfile.REGTYPE), ("/tmp/bb-outside", tarfile.REGTYPE), ("lib/../../x", tarfile.REGTYPE),
                           ("lib/link", tarfile.SYMTYPE), ("lib/dir/", tarfile.DIRTYPE), (".env", tarfile.REGTYPE),
                           ("elsewhere/x.sh", tarfile.REGTYPE)):
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
                ok = tarfile.TarInfo("rack")
                ok.size = 3
                tar.addfile(ok, io.BytesIO(b"ok\n"))
                ti = tarfile.TarInfo(name)
                ti.type = kind
                ti.linkname = "/etc/passwd" if kind == tarfile.SYMTYPE else ""
                ti.size = 2 if kind == tarfile.REGTYPE else 0
                tar.addfile(ti, io.BytesIO(b"x\n") if kind == tarfile.REGTYPE else None)
            data = buf.getvalue()
            r = self.unpack(data, hashlib.sha256(data).hexdigest())
            self.assertEqual(r.returncode, 5, name)
            self.assertIn("BB_ERR the copy holds something it may not: ", r.stdout, name)
            self.assertEqual(self.tree(), before, name)                                     # nothing anywhere, not even the good file before it
            self.assertFalse(os.path.exists("/tmp/bb-outside"))

    def test_the_machine_refuses_a_copy_older_than_the_one_it_has(self):
        import rackcopy
        data, sha = self.packed(self.V2, commit="2" * 40, commit_time=2000)
        self.assertEqual(self.unpack(data, sha).returncode, 0)
        before = self.tree()
        data, sha = self.packed(self.V1)                                                    # commit_time 1000
        self.refused(self.unpack(data, sha), "dgx-serve here is newer than the copy this app carries: nothing was changed (update the app)")
        self.assertEqual(self.tree(), before)
        data, sha = self.packed(self.V1, commit="3" * 40, commit_time=2000)                 # as old as it: taken (the same one again mends)
        self.assertEqual(self.unpack(data, sha).returncode, 0)
        self.assertEqual(rackcopy.manifest(self.dest)["commit"], "3" * 40)

    def test_a_link_is_never_written_through_or_removed_through(self):
        self.first()
        # the recipes folder is a link to a folder that others share
        shared = os.path.join(self.f, "shared-recipes")
        shutil.move(os.path.join(self.dest, "recipes"), shared)
        os.symlink(shared, os.path.join(self.dest, "recipes"))
        before = self.tree()
        self.refused(self.second(), "%s is a link to another place, and this app does not write through one: nothing was changed"
                     % os.path.join(self.dest, "recipes"))
        self.assertEqual(self.tree(), before)
        os.remove(os.path.join(self.dest, "recipes"))
        shutil.move(shared, os.path.join(self.dest, "recipes"))
        # a link waits where a file is written beside its place, and where the one before is kept
        outside = os.path.join(self.f, "outside.txt")
        with open(outside, "w") as f:
            f.write("not theirs to change\n")
        os.symlink(outside, os.path.join(self.dest, "rack.bbnew"))
        os.symlink(outside, os.path.join(self.dest, "lib", "common.sh.bbold"))
        os.remove(os.path.join(self.dest, "recipes", "a", "dgx.env"))                       # and a file of the copy is itself a link
        os.symlink(outside, os.path.join(self.dest, "recipes", "a", "dgx.env"))
        r = self.second()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(text(outside), "not theirs to change\n")
        for rel in ("rack", "lib/common.sh", "recipes/a/dgx.env"):
            self.assertFalse(os.path.islink(os.path.join(self.dest, rel)), rel)
        self.assertEqual(text(os.path.join(self.dest, "recipes", "a", "dgx.env")), "A=2\n")
        self.assertEqual([n for n in self.tree() if n.endswith((".bbnew", ".bbold"))], [])

    def test_a_list_on_the_machine_cannot_name_what_is_not_the_copys(self):
        import rackcopy
        self.first()
        with open(os.path.join(self.dest, ".env"), "w") as f:
            f.write("HF_CACHE=/data\n")
        with open(os.path.join(self.f, "home", "theirs.txt"), "w") as f:
            f.write("keep\n")
        m = rackcopy.manifest(self.dest)
        for extra in (".env", "../theirs.txt", "/etc/hosts", "notes/mine.txt"):
            m["files"][extra] = {"mode": "644", "sha256": "0" * 64, "size": 0}
        os.makedirs(os.path.join(self.dest, "notes"))
        with open(os.path.join(self.dest, "notes", "mine.txt"), "w") as f:
            f.write("mine\n")
        with open(os.path.join(self.dest, "VENDOR.json"), "w") as f:
            json.dump(m, f)
        r = self.second()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(text(os.path.join(self.dest, ".env")), "HF_CACHE=/data\n")
        self.assertEqual(text(os.path.join(self.f, "home", "theirs.txt")), "keep\n")
        self.assertEqual(text(os.path.join(self.dest, "notes", "mine.txt")), "mine\n")
        self.assertFalse(os.path.exists(os.path.join(self.dest, "lib", "old.sh")))          # the copy's own old file still goes

    def test_a_list_on_the_machine_that_is_not_a_list_of_files(self):
        import rackcopy
        for files in (["rack", 3], 7, None, {"rack": 1, "lib/old.sh": None}, "x"):
            shutil.rmtree(os.path.join(self.f, "home"), ignore_errors=True)
            self.first()
            with open(os.path.join(self.dest, "VENDOR.json"), "w") as f:
                json.dump({"files": files, "commit_time": "yesterday"}, f)
            r = self.second()
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), files)
            self.assertEqual(rackcopy.manifest(self.dest)["commit"], "2" * 40, files)
        for whole in ("[1, 2]", "not json", ""):
            with open(os.path.join(self.dest, "VENDOR.json"), "w") as f:
                f.write(whole)
            self.assertEqual(self.second().returncode, 0, whole)

    def test_a_folder_in_a_files_place_changes_nothing(self):
        self.first()
        os.remove(os.path.join(self.dest, "lib", "common.sh"))
        os.makedirs(os.path.join(self.dest, "lib", "common.sh", "inside"))
        before = self.tree()
        self.refused(self.second(), "%s is a folder where dgx-serve has a file: nothing was changed" % os.path.join(self.dest, "lib", "common.sh"))
        self.assertEqual(self.tree(), before)

    def test_a_move_that_fails_part_way_puts_back_what_was_there(self):
        import rackcopy
        self.first()
        # the place where the file before is kept cannot be used for one of them: rack is moved in, then this fails
        os.makedirs(os.path.join(self.dest, "recipes", "a", "dgx.env.bbold", "full"))
        before = self.tree()
        r = self.second()
        self.assertEqual((r.returncode, r.stderr), (5, ""), r.stdout)
        self.assertTrue(r.stdout.startswith("BB_ERR could not put the copy in place ("), r.stdout)
        self.assertTrue(r.stdout.strip().endswith("): what was there was put back"), r.stdout)
        self.assertEqual(self.tree(), before)                                               # every file, as it was; nothing beside them
        self.assertEqual(rackcopy.manifest(self.dest)["commit"], "1" * 40)
        self.assertEqual(text(os.path.join(self.dest, "rack")), "#!/bin/sh\necho one\n")
        shutil.rmtree(os.path.join(self.dest, "recipes", "a", "dgx.env.bbold"))             # mended: the same update goes in
        self.assertEqual(self.second().returncode, 0)
        self.assertEqual(rackcopy.verify(self.dest), [])

    def test_a_name_that_differs_only_in_its_case(self):
        data, sha = self.packed({"rack": ("#!/bin/sh\n", "755"), "lib/Common.sh": ("V=1\n", "644")})
        self.assertEqual(self.unpack(data, sha).returncode, 0)
        data, sha = self.packed({"rack": ("#!/bin/sh\n", "755"), "lib/common.sh": ("V=2\n", "644")}, commit="2" * 40, commit_time=2000)
        self.assertEqual(self.unpack(data, sha).returncode, 0)
        self.assertEqual(text(os.path.join(self.dest, "lib", "common.sh")), "V=2\n")         # there, on a disk that tells the two apart or not

    def test_a_disk_that_cannot_be_written_changes_nothing(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root writes anywhere")
        self.first()
        before = self.tree()
        os.chmod(os.path.join(self.dest, "lib"), 0o555)
        try:
            r = self.second()
        finally:
            os.chmod(os.path.join(self.dest, "lib"), 0o755)
        self.assertEqual(r.returncode, 5, r.stdout)
        self.assertTrue(r.stdout.startswith("BB_ERR could not write the copy ("), r.stdout)
        self.assertTrue(r.stdout.strip().endswith("): nothing was changed"), r.stdout)
        self.assertEqual(self.tree(), before)


class Stands(unittest.TestCase):
    """racks.compare: a machine's dgx-serve against the copy this app carries."""

    def test_every_way_it_can_stand(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        import racks
        here = {"version": "1.2.0", "commit": "ab12cd3" + "0" * 33, "short": "ab12cd3", "commit_time": 2000}
        c = lambda **there: (lambda r: (r["state"], r["can_update"]))(racks.compare(there, here))
        self.assertEqual(c(version="1.2.0", commit="ab12cd3", commit_time=2000, copy=True), ("same", False))
        self.assertEqual(c(version="1.2.0", commit="ab12cd30", copy=False), ("same", False))          # git may print more than 7
        self.assertEqual(c(version="1.1.0", commit="1111111", commit_time=1000, copy=True), ("older", True))
        self.assertEqual(c(version="1.3.0", commit="3333333", commit_time=3000, copy=True), ("newer", False))
        self.assertEqual(c(version="1.3.0", commit="3333333", commit_time=3000, copy=False), ("checkout", False))
        self.assertEqual(c(version="1.1.0", commit="1111111", commit_time=1000, copy=False), ("checkout", False))
        self.assertEqual(c(version="1.1.0", commit="1111111"), ("checkout", False))                   # a rack from before copies
        self.assertEqual(c(version="1.1.0", commit="1111111", copy=True), ("unknown", True))          # a copy with no time
        self.assertEqual(c(version="1.1.0", commit="1111111", commit_time=True, copy=True), ("unknown", True))
        self.assertEqual(c(version="1.1.0", commit=""), ("unknown", True))                            # unpacked by hand, or an old download
        self.assertEqual(c(), ("unknown", True))
        self.assertEqual(c(commit="ab1"), ("checkout", False))                                        # too short to be sure it is the same
        r = racks.compare({"version": "1.1.0", "commit": "1111111", "commit_time": 1000, "copy": True}, here)
        self.assertEqual((r["there"], r["here"], r["note"]), ("1.1.0 1111111", "1.2.0 ab12cd3", "older than the copy this app carries (1.2.0 ab12cd3)"))
        self.assertEqual(racks.compare({"commit": "1111111"}, None), {"state": "none", "there": "1111111", "here": "", "can_update": False, "note": ""})
        for odd in (None, "rack 1.0.0", [], 7):
            self.assertEqual(racks.compare(odd, here)["state"], "unknown")


class Asking(unittest.TestCase):
    """agents.run_streaming answers a line the command prints: how the install script asks for the copy."""

    @unittest.skipIf(sys.platform == "win32", "a POSIX shell plays the command")
    def test_a_line_is_answered_once_and_not_passed_on(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        lines = []
        cmd = ["/bin/sh", "-c", 'echo before; echo ASK; read a; read b; echo "got $a $b"; echo ASK; echo OTHER; echo after']
        code, killed = agents.run_streaming(cmd, None, lines.append, threading.Event(), timeout_s=30,
                                            answers={"ASK": "one\ntwo\n", "NEVER": "x\n"})
        self.assertEqual((code, killed), (0, False))
        self.assertEqual(lines, ["before", "got one two", "ASK", "OTHER", "after"])           # the second ASK is only a line

    @unittest.skipIf(sys.platform == "win32", "a POSIX shell plays the command")
    def test_a_large_answer_while_the_command_talks(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        lines = []
        big = "".join("%07d\n" % i for i in range(60000))                                    # 480 kB: far past a pipe's buffer
        # stdin stays open for the life of a run, so the command reads the lines it asked for and no further
        cmd = ["/bin/sh", "-c", "echo ASK; i=0; while [ $i -lt 3000 ]; do echo line-$i; i=$((i+1)); done; head -n 60000 | wc -l | tr -d ' '"]
        code, killed = agents.run_streaming(cmd, None, lines.append, threading.Event(), timeout_s=60,
                                            answers={"ASK": big})
        self.assertEqual((code, killed, len(lines), lines[-1]), (0, False, 3001, "60000"))

    @unittest.skipIf(sys.platform == "win32", "a POSIX shell plays the command")
    def test_stop_and_the_timeout_work_while_an_answer_is_not_being_read(self):
        # the command asks and then does not read: the answer fills the pipe and waits. Stop must still stop.
        import time
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        big = "x" * 99 + "\n"
        big = big * 8000                                                                     # 800 kB
        for how in ("stop", "timeout"):
            stop, lines = threading.Event(), []
            if how == "stop":
                threading.Timer(1.0, stop.set).start()
            t = time.time()
            # (exec: the command is one process, so ending it ends the run; any longer wait is the watchdog's)
            code, killed = agents.run_streaming(["/bin/sh", "-c", "echo ASK; exec sleep 60"], None, lines.append, stop,
                                                timeout_s=2 if how == "timeout" else 300, answers={"ASK": big})
            took = time.time() - t
            self.assertEqual((killed, lines), ("stopped" if how == "stop" else "timeout", []), how)
            self.assertLess(took, 20, how)                                                   # not the minute the command would take

    @unittest.skipIf(sys.platform == "win32", "a POSIX shell plays the command")
    def test_a_command_that_leaves_without_reading_its_answer(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        lines = []
        code, killed = agents.run_streaming(["/bin/sh", "-c", "echo ASK; echo bye; exit 3"], None, lines.append,
                                            threading.Event(), timeout_s=30, answers={"ASK": "x" * 500000 + "\n"})
        self.assertEqual((code, killed, lines), (3, False, ["bye"]))


@unittest.skipIf(sys.platform == "win32", "a POSIX shell plays the command")
class Stopping(unittest.TestCase):
    """agents.run_streaming, stopped: a command on this computer takes what it started with it."""

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def test_stop_ends_what_the_command_started_too(self):
        import signal
        import time
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        # a shell starts a long child (rack starts a download) and goes when its stdin closes: the child must not stay
        d = tempfile.mkdtemp()
        pidfile, child = os.path.join(d, "child.pid"), None
        cmd = ["/bin/sh", "-c", "sleep 120 >/dev/null 2>&1 & echo $! > %s; echo started; cat >/dev/null" % shlex.quote(pidfile)]
        stop, lines = threading.Event(), []
        threading.Timer(1.0, stop.set).start()
        try:
            t = time.time()
            code, killed = agents.run_streaming(cmd, None, lines.append, stop, timeout_s=300)
            with open(pidfile) as f:
                child = int(f.read())
            self.assertEqual((killed, lines), ("stopped", ["started"]))
            self.assertLess(time.time() - t, 15)
            deadline = time.time() + 8
            while self.alive(child) and time.time() < deadline:
                time.sleep(0.1)
            self.assertFalse(self.alive(child), "the command's child went on after Stop")
        finally:
            if child and self.alive(child):
                os.kill(child, signal.SIGKILL)
            shutil.rmtree(d, ignore_errors=True)

    def test_a_command_that_ends_by_itself_leaves_what_it_started(self):
        import signal
        import time
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        d = tempfile.mkdtemp()
        pidfile, child = os.path.join(d, "child.pid"), None
        cmd = ["/bin/sh", "-c", "sleep 20 >/dev/null 2>&1 & echo $! > %s; echo done" % shlex.quote(pidfile)]
        try:
            lines = []
            code, killed = agents.run_streaming(cmd, None, lines.append, threading.Event(), timeout_s=60)
            with open(pidfile) as f:
                child = int(f.read())
            self.assertEqual((code, killed, lines), (0, False, ["done"]))
            time.sleep(0.5)
            self.assertTrue(self.alive(child))
        finally:
            if child and self.alive(child):
                os.kill(child, signal.SIGKILL)
            shutil.rmtree(d, ignore_errors=True)

    def test_wrap_up_while_a_write_is_stuck_does_not_keep_stop_from_working(self):
        import time
        sys.path.insert(0, os.path.join(HERE, ".."))
        import agents
        # the command never reads: the first payload fills the pipe and waits there. Wrap up is asked, then Stop
        stop, wrap, lines = threading.Event(), threading.Event(), []
        threading.Timer(0.3, wrap.set).start()
        threading.Timer(2.5, stop.set).start()
        t = time.time()
        code, killed = agents.run_streaming(["/bin/sh", "-c", "echo up; exec sleep 45"], None, lines.append, stop, timeout_s=300,
                                            stdin_first=("x" * 99 + "\n") * 20000, wrap_event=wrap)
        self.assertEqual((killed, lines), ("stopped", ["up"]))
        self.assertLess(time.time() - t, 25)                  # not the 45 s the command would take


@unittest.skipIf(sys.platform == "win32", "the stand-in rack is POSIX shell")
class ThisComputer(unittest.TestCase):
    """Deploy with no rack: this computer, before and after dgx-serve is here."""

    def setUp(self):
        self.f = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.f, "bin"))
        self.home = os.path.join(self.f, "home")
        os.makedirs(self.home)
        self.eng = FakeEngine(models=[{"id": "local-model"}], api_key="ek").start()
        script(os.path.join(self.f, "rack"), RACK.replace("__F__", self.f).replace("__EPORT__", str(self.eng.port))
               .replace("__MPORT__", "1").replace('"running":true', '"running":false'))
        self.repo = os.path.join(self.f, "dgx-serve.git")
        os.makedirs(self.repo)
        shutil.move(os.path.join(self.f, "rack"), os.path.join(self.repo, "rack"))
        for a in (["init", "-q"], ["add", "rack"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "r"]):
            subprocess.run(["git", "-C", self.repo] + a, check=True, capture_output=True)
        data = os.path.join(self.f, "data")
        os.makedirs(data)
        self.srv = Server(data, {}, env={"HOME": self.home, "BYTEBUNKER_LOCAL_RACK": "",
                                         "BYTEBUNKER_DGX_SERVE_GIT": self.repo,
                                         "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})

    def tearDown(self):
        self.srv.stop()
        self.eng.stop()
        shutil.rmtree(self.f, ignore_errors=True)

    def test_install_here_from_the_apps_own_copy(self):
        import rackcopy
        copy = make_copy(os.path.join(self.f, "copy"), {"rack": (text(os.path.join(self.repo, "rack")), "755"),
                                                        "lib/common.sh": ("RACK_VERSION=1.0.0-test\n", "644")})
        bindir = os.path.join(self.f, "nodl")
        os.makedirs(bindir)
        no_downloads(bindir, os.path.join(self.f, "downloads.log"))
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, env={
            "HOME": self.home, "BYTEBUNKER_LOCAL_RACK": "", "BYTEBUNKER_DGX_SERVE_COPY": copy,
            "PATH": bindir + ":/usr/bin:/bin:/usr/sbin:/sbin"})
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "install"}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        frames = [json.loads(x["data"]) for x in frames]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        lines = [x.get("line") for x in frames if x.get("line")]
        there = os.path.join(self.home, "dgx-serve")
        self.assertIn("putting dgx-serve 1.0.0-test 1111111 into %s, from the copy this app carries" % there, lines)
        self.assertFalse(os.path.exists(os.path.join(self.f, "downloads.log")))
        self.assertEqual(rackcopy.verify(there), [])
        self.assertEqual(os.path.realpath(os.path.join(self.home, ".local", "bin", "rack")), os.path.realpath(os.path.join(there, "rack")))
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["ok"], d["local"], d["rack_version"]), (True, True, "1.0.0-test 1111111"), d)
        self.assertEqual((d["dgx_serve"]["state"], d["dgx_serve"]["can_update"]), ("same", False), d["dgx_serve"])
        # the app is updated and carries a newer one: this computer is behind, and Update brings it level
        newer = make_copy(os.path.join(self.f, "copy2"), {"rack": (text(os.path.join(self.repo, "rack")) + "# two\n", "755")},
                          commit="2" * 40, commit_time=2000)
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, keep_config=True, env={
            "HOME": self.home, "BYTEBUNKER_LOCAL_RACK": "", "BYTEBUNKER_DGX_SERVE_COPY": newer,
            "PATH": bindir + ":/usr/bin:/bin:/usr/sbin:/sbin"})
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["dgx_serve"]["state"], d["dgx_serve"]["can_update"]), ("older", True), d["dgx_serve"])
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "update", "name": "local"}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        frames = [json.loads(x["data"]) for x in frames]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        self.assertIn("updating dgx-serve on this computer", [x.get("line") for x in frames])
        self.assertEqual(next(x["updated"] for x in frames if x.get("updated")), {"rack": "local", "to": "1.0.0-test 2222222"})
        self.assertEqual(rackcopy.verify(there), [])
        self.assertEqual(rackcopy.manifest(there)["commit"], "2" * 40)
        self.assertFalse(os.path.exists(os.path.join(there, "lib")))                        # the older copy's file, gone with it
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["dgx_serve"]["state"], d["rack_version"]), ("same", "1.0.0-test 2222222"), d["dgx_serve"])

    def test_update_before_dgx_serve_is_here(self):
        copy = make_copy(os.path.join(self.f, "copy"), {"rack": (text(os.path.join(self.repo, "rack")), "755")})
        self.srv.stop()
        self.srv = Server(os.path.join(self.f, "data"), {}, env={"HOME": self.home, "BYTEBUNKER_LOCAL_RACK": "",
                                                               "BYTEBUNKER_DGX_SERVE_COPY": copy,
                                                               "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
        st, r = self.srv.request("POST", "/api/racks", {"action": "update", "name": "local"})
        self.assertEqual((st, r["error"]), (409, "dgx-serve is not on this computer yet: Install puts it there"))

    def test_install_here_then_serve_adds_the_gateway(self):
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["ok"], d["name"], d["local"], d["installed"]), (False, "local", True, False), d)
        self.assertTrue(d["platform"]["description"], d)
        self.assertEqual(d["racks"][-1]["name"], "local")
        st, r = self.srv.request("POST", "/api/rack", {"action": "up", "recipe": "qwen3-8b"})
        self.assertEqual(st, 400)
        self.assertIn("not on this computer yet", r["error"])
        frames = self.srv.sse("/api/racks", method="POST", body={"action": "install"}, timeout=60,
                              until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        frames = [json.loads(x["data"]) for x in frames]
        self.assertEqual(frames[-1]["exit"], 0, frames)
        self.assertTrue(any(x.get("installed") for x in frames))
        self.assertTrue(os.path.islink(os.path.join(self.home, ".local", "bin", "rack")))
        st, d = self.srv.request("GET", "/api/rack")
        self.assertEqual((d["ok"], d["local"], d["here"], d["rack_version"]), (True, True, "mac", "1.0.0-test"), d)
        self.assertEqual(d["platform"]["description"], "Mac (test)")
        q = d["recipes"][0]
        self.assertEqual((q["name"], q["here"], q["fits"], q["weights_gb"]), ("qwen3-8b", True, True, 5.0))
        self.assertFalse(d["recipes"][1]["here"])
        out = self.srv.sse("/api/rack", method="POST", body={"action": "up", "recipe": "qwen3-8b", "rack": "local"},
                           timeout=30, until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        lines = [json.loads(x["data"]).get("line") for x in out]
        self.assertIn("serving qwen3-8b here: healthy", lines)
        self.assertIn("this app talks to it now: gateway this computer", lines)
        cfg = json.loads(text(self.srv.cfg))
        self.assertEqual([(g["name"], g["url"], g["key"]) for g in cfg["gateways"]],
                         [("this computer", "http://127.0.0.1:%d/v1" % self.eng.port, "ek")])
        self.assertEqual(cfg.get("racks") or [], [])                   # this computer is never a configured rack
        self.assertIn("local-model", [m["id"] for m in self.srv.request("GET", "/api/models")[1]["data"]])


@unittest.skipIf(sys.platform == "win32", "the stand-in ssh and rack are POSIX shell")
@unittest.skipIf(not shutil.which("ssh-keygen"), "pairing makes a key with ssh-keygen")
class RackReflex(unittest.TestCase):
    """An agent that watches the rack, with rack: allow. The monitor loses the engine twice in a row;
    the rack is switched back to the recipe by rule, with the app's own key and no model's help,
    and the agent's memory says what happened."""
    pair = AddARack.pair
    found = AddARack.found

    def setUp(self):
        self.f = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.f, "bin"))
        os.makedirs(os.path.join(self.f, "home"))
        self.eng = FakeEngine(models=[{"id": "fake-model"}], api_key="ek").start()
        self.nodes = [{"schema": 1, "name": "box", "ok": True, "gpus": [], "disks": [],
                       "engines": [{"kind": "vllm", "ok": True, "models": ["fake-model"], "running": 0}],
                       "serving": {"schema": 1, "recipe": "qwen3-8b", "served_name": "fake-model", "gateway_name": "fake-model"}}]
        self.mon = FakeMonitor("mt", self.nodes)
        sub = lambda t: t.replace("__F__", self.f).replace("__EPORT__", str(self.eng.port)) \
            .replace("__MPORT__", self.mon.url.rsplit(":", 1)[1])
        script(os.path.join(self.f, "bin", "ssh"), sub(SSH))
        script(os.path.join(self.f, "bin", "rack"), sub(RACK))
        self.data = os.path.join(self.f, "data")
        os.makedirs(self.data)
        self.srv = Server(self.data, {}, env={"PATH": os.path.join(self.f, "bin") + os.pathsep + clean_path(),
                                              "BYTEBUNKER_POLL_CAP_S": "1"})

    def tearDown(self):
        self.srv.stop()
        self.eng.stop()
        self.mon.close()
        shutil.rmtree(self.f, ignore_errors=True)

    def until(self, fn, what, timeout=30):
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            got = fn()
            if got:
                return got
            time.sleep(0.1)
        self.fail("%s never happened" % what)

    def remote_log(self):
        p = os.path.join(self.f, "remote.log")
        return text(p).splitlines() if os.path.exists(p) else []

    def test_the_rack_is_switched_back_by_rule_and_the_agent_remembers(self):
        got = self.found(self.pair())
        st, r = self.srv.request("POST", "/api/racks", {"action": "save", "pairing": got["pairing"]})
        self.assertEqual(st, 200, r)
        st, r = self.srv.request("POST", "/api/agents/agent", {"action": "create", "agent": {
            "id": "ops", "name": "Ops", "purpose": "Keeps the rack serving.", "budget": {"quiet": ""}, "rules": {"rack": "allow"},
            "wake": [{"kind": "rack", "events": ["engine_down", "engine_up"], "recipe": "qwen3-8b"}]}})
        self.assertEqual(st, 200, r)
        picture = os.path.join(self.data, "channels", "rack.json")
        self.until(lambda: os.path.exists(picture) and "box" in (json.loads(text(picture)).get("picture") or {}), "the first look")
        self.assertFalse([l for l in self.remote_log() if "switch" in l])
        self.nodes[0]["engines"] = []                                # the engine dies
        try:
            line = self.until(lambda: next((l for l in self.remote_log() if "switch" in l), None), "the switch")
        except AssertionError:
            d = self.srv.request("GET", "/api/agents/agent?id=ops")[1]
            ch = self.srv.request("GET", "/api/channels")[1]
            self.fail("the switch never happened. wakes: %s; approvals: %s; runs: %s; picture: %s; looks: %s; rack: %s; monitor hits: %s" % (
                [{k: w.get(k) for k in ("source", "state", "reflex", "why")} for w in d.get("inbox") or []],
                self.srv.request("GET", "/api/approvals")[1],
                [(r["kind"], r["state"], r.get("title")) for r in self.srv.request("GET", "/api/runs?limit=20")[1].get("runs") or []],
                text(picture) if os.path.exists(picture) else None, ch.get("pollers"),
                ch.get("rack"), self.mon.hits))
        self.assertTrue(line.endswith("rack switch qwen3-8b"), line)   # with the app's key: rack remote saw it
        entry = self.until(lambda: next((e for e in self.srv.request("GET", "/api/audit?q=agent.rack.switch")[1]["entries"]
                                         if e["action"] == "agent.rack.switch"), None), "the audit line")
        self.assertEqual((entry["ok"], entry["actor"], entry["detail"]["recipe"], entry["detail"]["by_rule"]),
                         (True, "agent:ops", "qwen3-8b", True))
        d = self.srv.request("GET", "/api/agents/agent?id=ops")[1]
        wake = next(w for w in d["inbox"] if w["source"] == "rack")
        self.assertEqual((wake["reflex"], wake["event"]["kind"], wake["event"]["recipe"]), ("allow", "engine_down", "qwen3-8b"))
        facts = [f for f in d["memory"] if f["name"].startswith("rack-engine-down-")]
        self.assertEqual(len(facts), 1)
        self.assertIn("The engine on box is down", facts[0]["fact"])
        self.assertEqual(len([l for l in self.remote_log() if "switch" in l]), 1)          # once, not at every look


if __name__ == "__main__":
    unittest.main()
