"""The app's own copy of dgx-serve (vendor/dgx-serve): it is whole, it is what
VENDOR.json says, it packs the same way every time, and the script that
writes it takes only what a commit holds."""
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import rackcopy  # noqa: E402

SCRIPT = os.path.join(ROOT, "scripts", "vendor_dgx_serve.py")
HAS_GIT = shutil.which("git") is not None


class TheCopy(unittest.TestCase):
    """The copy this version of the app ships."""

    def setUp(self):
        self.root = os.path.join(os.path.abspath(ROOT), "vendor", "dgx-serve")
        self.m = rackcopy.manifest(self.root)

    def test_it_is_whole(self):
        self.assertEqual(rackcopy.verify(self.root), [])
        info = rackcopy.info(self.root)
        self.assertRegex(info["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(info["short"], info["commit"][:7])
        self.assertTrue(info["version"])
        self.assertEqual(info["files"], len(self.m["files"]))
        self.assertEqual(self.m["source"], rackcopy.SOURCE)

    def test_it_holds_what_a_rack_needs_and_no_more(self):
        files = self.m["files"]
        for need in ("rack", "lib/common.sh", "py/recipes.py", "monitor/rackmon.py", "gate/rackgate.py"):
            self.assertIn(need, files)
        self.assertEqual(files["rack"]["mode"], "755")
        self.assertTrue(any(p.startswith("recipes/") for p in files))
        for p in files:
            self.assertTrue(rackcopy.wanted(p), p)
            self.assertFalse(os.path.basename(p).startswith("test_"), p)
            self.assertNotRegex(p, r"^(tests|docs|bench|contrib|sequences)/", p)
        self.assertLess(sum(f["size"] for f in files.values()), 2 << 20)          # it rides in every download

    def test_the_recipes_catalog_and_the_desktop_spec_match_it(self):
        with open(os.path.join(ROOT, "recipes_catalog.json"), encoding="utf-8") as f:
            cat = json.load(f)
        self.assertEqual(cat.get("dgx_serve"), self.m["commit"][:7])
        self.assertIn("tensorfold", (cat.get("fit") or {}).get("overhead_gb") or {})
        with open(os.path.join(ROOT, "desktop", "bytebunker.spec"), encoding="utf-8") as f:
            spec = f.read()
        self.assertIn('"dgx-serve"', spec)
        self.assertIn('"rackcopy"', spec)

    def test_it_names_no_tailnet_address(self):
        rx = re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b|\.ts\.net\b")
        private = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private-words.txt")
        allowed = {"recipes/qwen3-8b/dgx.env", "recipes/qwen3-8b/linux.env"}     # a tool-call parser shares a private name
        words = None
        if os.path.exists(private):
            with open(private, encoding="utf-8") as f:
                words = re.compile("|".join(re.escape(w.strip()) for w in f if w.strip()), re.I)
        for p in self.m["files"]:
            with open(os.path.join(self.root, *p.split("/")), encoding="utf-8", errors="replace") as f:
                text = f.read()
            self.assertIsNone(rx.search(text), p)
            if words is not None and p not in allowed:
                self.assertIsNone(words.search(text), p)

    @unittest.skipIf(sys.platform == "win32", "rack is bash")
    def test_its_rack_says_which_commit_it_is(self):
        # What Deploy relies on to tell a machine that is level from one that is behind: unpacked with no .git,
        # the copy's own `rack version --json` names the copy's commit. A copy made from a dgx-serve that
        # cannot do this must not ship: every machine would read "it does not say which commit it is" for good.
        tmp = tempfile.mkdtemp()
        try:
            home = os.path.join(tmp, "home")
            there = os.path.join(home, "dgx-serve")
            os.makedirs(there)
            data, _ = rackcopy.pack(self.root)
            with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data))) as tar:
                for t in tar.getmembers():
                    path = os.path.join(there, *t.name.split("/"))
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as f:
                        f.write(tar.extractfile(t).read())
                    os.chmod(path, t.mode)
            env = {"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C"}

            def says():
                r = subprocess.run(["/bin/bash", os.path.join(there, "rack"), "version", "--json"], capture_output=True, text=True,
                                   env=env, cwd=home, timeout=60, stdin=subprocess.DEVNULL)
                self.assertEqual(r.returncode, 0, r.stderr)
                return json.loads(r.stdout)
            d = says()
            self.assertEqual((d.get("commit"), d.get("copy"), d.get("commit_time")),
                             (self.m["commit"][:7], True, self.m["commit_time"]), d)
            # and it is not misled by a folder above that someone keeps in git
            if HAS_GIT:
                for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                                             "commit", "-q", "--allow-empty", "-m", "theirs"]):
                    subprocess.run(["git", "-C", home] + cmd, check=True, capture_output=True)
                d = says()
                self.assertEqual((d.get("commit"), d.get("copy")), (self.m["commit"][:7], True), d)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_it_packs_the_same_way_every_time(self):
        data, sha = rackcopy.pack(self.root)
        again, sha2 = rackcopy.pack(self.root)
        self.assertEqual((data, sha), (again, sha2))
        self.assertEqual(sha, hashlib.sha256(data).hexdigest())
        with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data))) as tar:
            members = {t.name: t for t in tar.getmembers()}
            self.assertEqual(set(members), set(self.m["files"]) | {rackcopy.NAME})
            for p, f in self.m["files"].items():
                t = members[p]
                self.assertTrue(t.isfile(), p)
                self.assertEqual((oct(t.mode)[2:], t.mtime, t.uid, t.gid), (f["mode"], 0, 0, 0), p)
                self.assertEqual(hashlib.sha256(tar.extractfile(t).read()).hexdigest(), f["sha256"], p)
            self.assertEqual(json.load(tar.extractfile(members[rackcopy.NAME]))["commit"], self.m["commit"])


class Damage(unittest.TestCase):
    """A copy that is not what VENDOR.json says is named, and is not packed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.copy = os.path.join(self.tmp, "dgx-serve")
        shutil.copytree(os.path.join(os.path.abspath(ROOT), "vendor", "dgx-serve"), self.copy)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_changed_a_missing_and_an_added_file(self):
        self.assertEqual(rackcopy.verify(self.copy), [])
        with open(os.path.join(self.copy, "rack"), "a") as f:
            f.write("\n# changed\n")
        os.remove(os.path.join(self.copy, "lib", "common.sh"))
        with open(os.path.join(self.copy, "py", "extra.py"), "w") as f:
            f.write("x = 1\n")
        self.assertEqual(rackcopy.verify(self.copy),
                         ["lib/common.sh is missing", "rack was changed", "py/extra.py is not in VENDOR.json"])
        self.assertIsNone(rackcopy.info(self.copy))
        with self.assertRaises(ValueError):
            rackcopy.pack(self.copy)

    def test_a_list_edited_by_hand_no_longer_adds_up(self):
        # VENDOR.json guards against a copy that was damaged or half-written, not against someone who rewrites
        # the copy and all of the list with it: a packaged app's own signature is what covers that
        path = os.path.join(self.copy, "rack")
        with open(path, "a") as f:
            f.write("\n# changed\n")
        m = rackcopy.manifest(self.copy)
        with open(path, "rb") as f:
            m["files"]["rack"]["sha256"] = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(self.copy, rackcopy.NAME), "w") as f:
            json.dump(m, f)
        self.assertEqual(rackcopy.verify(self.copy), ["VENDOR.json does not match its own list of files"])

    def test_a_path_that_would_leave_the_folder(self):
        m = rackcopy.manifest(self.copy)
        m["files"]["../outside"] = {"mode": "644", "sha256": "0" * 64, "size": 0}
        m["files"]["lib/link"] = {"mode": "777", "sha256": "0" * 64, "size": 0}
        with open(os.path.join(self.copy, rackcopy.NAME), "w") as f:
            json.dump(m, f)
        bad = rackcopy.verify(self.copy)
        self.assertIn("../outside: not a file this copy may hold", bad)
        self.assertIn("lib/link: not a file this copy may hold", bad)

    def test_a_list_with_odd_values_does_not_break_the_reading(self):
        m = rackcopy.manifest(self.copy)
        m["files"]["rack"]["size"] = "big"
        m["files"]["lib/common.sh"]["size"] = True
        m["commit_time"] = "yesterday"
        with open(os.path.join(self.copy, rackcopy.NAME), "w") as f:
            json.dump(m, f)
        self.assertEqual(rackcopy.verify(self.copy), [])                # sizes are for people; the hashes are what is checked
        info = rackcopy.info(self.copy)
        self.assertIsNone(info["commit_time"])
        self.assertGreater(info["bytes"], 0)

    def test_no_copy_a_copy_switched_off_and_a_damaged_one(self):
        self.assertEqual(rackcopy.verify(os.path.join(self.tmp, "none")), ["VENDOR.json is missing or cannot be read"])
        self.assertIsNone(rackcopy.info(os.path.join(self.tmp, "none")))
        old = os.environ.get("BYTEBUNKER_DGX_SERVE_COPY")
        try:
            os.environ["BYTEBUNKER_DGX_SERVE_COPY"] = "off"
            self.assertIsNone(rackcopy.root())
            self.assertIsNone(rackcopy.info())
            self.assertEqual(rackcopy.state(), ("none", []))
            os.environ["BYTEBUNKER_DGX_SERVE_COPY"] = self.copy
            self.assertEqual(rackcopy.root(), self.copy)
            self.assertEqual(rackcopy.info()["commit"], rackcopy.manifest(self.copy)["commit"])
            self.assertEqual(rackcopy.state(), ("whole", []))
            # damaged is never taken for none: a file changed after the first look, then no list at all
            with open(os.path.join(self.copy, "rack"), "a") as f:
                f.write("\n# changed\n")
            self.assertEqual(rackcopy.state(), ("damaged", ["rack was changed"]))
            with self.assertRaises(ValueError):
                rackcopy.pack()
            os.remove(os.path.join(self.copy, rackcopy.NAME))
            self.assertIsNone(rackcopy.root())
            self.assertEqual(rackcopy.state()[0], "damaged")
        finally:
            if old is None:
                os.environ.pop("BYTEBUNKER_DGX_SERVE_COPY", None)
            else:
                os.environ["BYTEBUNKER_DGX_SERVE_COPY"] = old


class Wanted(unittest.TestCase):
    def test_what_belongs_in_a_copy(self):
        for p in ("rack", "lib/common.sh", "py/serve.py", "recipes/a/dgx.env", "scripts/build.sh", "Dockerfile", ".env.example"):
            self.assertTrue(rackcopy.wanted(p), p)
        for p in ("tests/test_plan.py", "monitor/test_rackmon.py", "gate/test_rackgate.py", "docs/01.md", "bench/results.jsonl",
                  "README.md", "sequences/a.json", "racks", "lib", "../rack", "lib/../../x", "/rack", "lib/./x", "py/a b.py"):
            self.assertFalse(rackcopy.wanted(p), p)


@unittest.skipUnless(HAS_GIT, "git is not here")
class TheScript(unittest.TestCase):
    """scripts/vendor_dgx_serve.py on a small stand-in for dgx-serve."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "src")
        self.out = os.path.join(self.tmp, "out", "dgx-serve")
        os.makedirs(os.path.join(self.src, "lib"))
        os.makedirs(os.path.join(self.src, "tests"))
        os.makedirs(os.path.join(self.src, "monitor"))
        self.write("rack", "#!/bin/bash\necho rack\n", 0o755)
        self.write("lib/common.sh", "RACK_VERSION=7.8.9\nRACK_RECIPE_SCHEMA=2\nRACK_JSON_SCHEMA=1\n")
        self.write("monitor/rackmon.py", "VERSION = \"1.0.0\"\n")
        self.write("monitor/test_rackmon.py", "import unittest\n")
        self.write("tests/test_x.py", "import unittest\n")
        self.write("README.md", "# read me\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("update-index", "--chmod=+x", "rack")      # (Windows keeps no executable bit for git to see)
        self.commit("first")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text, mode=0o644):
        path = os.path.join(self.src, *rel.split("/"))
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.src] + list(args), capture_output=True, text=True, check=True).stdout

    def commit(self, msg):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD").strip()

    def run_script(self, *args):
        return subprocess.run([sys.executable, SCRIPT, self.src, "--out", self.out] + list(args),
                              capture_output=True, text=True, encoding="utf-8")

    def test_it_takes_the_commit_and_leaves_the_tests(self):
        head = self.git("rev-parse", "HEAD").strip()
        self.write("lib/common.sh", "RACK_VERSION=0.0.0-not-committed\n")          # the working folder is not the source
        self.write("lib/new.sh", "echo not committed\n")
        r = self.run_script("--unpublished")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rackcopy.verify(self.out), [])
        m = rackcopy.manifest(self.out)
        self.assertEqual(sorted(m["files"]), ["lib/common.sh", "monitor/rackmon.py", "rack"])
        self.assertEqual((m["commit"], m["version"], m["recipe_schema"], m["json_schema"]), (head, "7.8.9", "2", "1"))
        self.assertEqual(m["files"]["rack"]["mode"], "755")
        self.assertTrue(os.access(os.path.join(self.out, "rack"), os.X_OK))
        self.assertIn("7.8.9 %s: 3 files" % head[:7], r.stdout)
        # a second run replaces the first, and what left the commit leaves the copy
        self.git("rm", "-q", "monitor/rackmon.py")
        self.git("checkout", "-q", "--", "lib/common.sh")
        second = self.commit("no monitor")
        r = self.run_script("--unpublished")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(rackcopy.manifest(self.out)["files"]), ["lib/common.sh", "rack"])
        self.assertEqual(rackcopy.manifest(self.out)["commit"], second)
        self.assertFalse(os.path.exists(os.path.join(self.out, "monitor")))

    def test_a_commit_nobody_can_fetch_is_refused(self):
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is on no branch of the remote", r.stderr)
        self.assertFalse(os.path.exists(self.out))
        # with a remote that has it, the same commit is taken
        bare = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True, capture_output=True)
        self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "origin", "main")
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rackcopy.verify(self.out), [])

    def test_a_private_address_stops_it_until_looked_at(self):
        self.write("lib/site.sh", "HEAD=100.101.102.103\n")
        self.git("add", "-A")
        self.commit("an address")
        r = self.run_script("--unpublished")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("lib/site.sh:1", r.stdout)
        self.assertNotIn("100.101.102.103", r.stdout + r.stderr)                   # listed, never quoted
        self.assertFalse(os.path.exists(self.out))
        r = self.run_script("--unpublished", "--reviewed")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_name_the_copy_cannot_hold_is_said_not_dropped(self):
        self.write("lib/my file.sh", "echo spaced\n")
        self.git("add", "-A")
        self.commit("a name with a space")
        r = self.run_script("--unpublished")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'lib/my file.sh' is part of what a rack needs, and its name is not one the copy can hold", r.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_it_will_not_write_over_a_folder_that_is_not_a_copy(self):
        os.makedirs(self.out)
        with open(os.path.join(self.out, "mine.txt"), "w") as f:
            f.write("keep me\n")
        r = self.run_script("--unpublished")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not a copy made by this script", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.out, "mine.txt")))

    @unittest.skipIf(os.name == "nt", "links need rights on Windows")
    def test_a_link_in_the_commit_is_refused(self):
        os.symlink("/etc/passwd", os.path.join(self.src, "lib", "link.sh"))
        self.git("add", "-A")
        self.commit("a link")
        r = self.run_script("--unpublished")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("lib/link.sh is a link", r.stderr)


if __name__ == "__main__":
    unittest.main()
