#!/usr/bin/env python3
"""Write the app's copy of dgx-serve (vendor/dgx-serve) from a commit of it.

    python3 scripts/vendor_dgx_serve.py <dgx-serve checkout> [--ref HEAD] [--out vendor/dgx-serve]
                                        [--unpublished] [--reviewed]

The files come from the commit itself, never from the working folder, so
nothing uncommitted can ride along. What a rack needs is kept (rackcopy.KEEP)
and its tests, benches and docs are not. VENDOR.json says which commit, which
version and each file's hash; tests/test_rackcopy.py fails when the copy and
VENDOR.json disagree.

Two guards, since the copy is published with the app:
  - the commit must be on a branch of the checkout's remote (--unpublished to pass)
  - the kept files are searched for private addresses and, when tests/private-words.txt
    is here, for the names in it; matches are listed by file and line, never quoted, and
    stop the script until they have been looked at (--reviewed)
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rackcopy  # noqa: E402

ADDRESSES = [r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b", r"\.ts\.net\b"]


def git(checkout, *args, text=True):
    r = subprocess.run(["git", "-C", checkout] + list(args), capture_output=True, text=text)
    if r.returncode != 0:
        err = r.stderr if text else r.stderr.decode("utf-8", "replace")
        raise SystemExit("git %s: %s" % (" ".join(args[:2]), err.strip()[:300]))
    return r.stdout


def kept_files(checkout, commit):
    """[(path, mode, blob)] of the commit's files that belong in the copy."""
    out = []
    for line in git(checkout, "ls-tree", "-r", "-z", "--full-tree", commit).split("\0"):      # -z: names as they are
        if not line:
            continue
        meta, path = line.split("\t", 1)
        mode, kind, blob = meta.split()
        if not rackcopy.wanted(path):
            under = any(path == k or (k.endswith("/") and path.startswith(k)) for k in rackcopy.KEEP)
            if under and not os.path.basename(path).startswith("test_"):
                # a file a rack needs, with a name the copy cannot hold: said, never left out in silence
                raise SystemExit("%r is part of what a rack needs, and its name is not one the copy can hold "
                                 "(letters, digits and . _ / + @ = - only)" % path)
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            raise SystemExit("%s is a link or a submodule: the copy holds plain files only" % path)
        out.append((path, "755" if mode == "100755" else "644", blob))
    return out


def constants(text):
    get = lambda name: (re.search(r"^%s=(\S+)" % name, text, re.M) or [None, ""])[1]
    return {"version": get("RACK_VERSION"), "recipe_schema": get("RACK_RECIPE_SCHEMA"), "json_schema": get("RACK_JSON_SCHEMA")}


def private_matches(contents):
    """["path:line"] where a kept file holds a private address or a name from tests/private-words.txt."""
    pats = list(ADDRESSES)
    words = os.path.join(ROOT, "tests", "private-words.txt")
    if os.path.exists(words):
        with open(words, encoding="utf-8") as f:
            pats += [re.escape(w.strip()) for w in f if w.strip()]
    rx = re.compile("|".join(pats), re.I)
    hits = []
    for path, data in sorted(contents.items()):
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if rx.search(line):
                hits.append("%s:%d" % (path, n))
    return hits


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("checkout")
    ap.add_argument("--ref", default="HEAD")
    ap.add_argument("--out", default=os.path.join(ROOT, "vendor", "dgx-serve"))
    ap.add_argument("--unpublished", action="store_true", help="take a commit that is on no remote branch")
    ap.add_argument("--reviewed", action="store_true", help="the listed matches have been looked at")
    a = ap.parse_args()

    commit = git(a.checkout, "rev-parse", "--verify", a.ref + "^{commit}").strip()
    if not a.unpublished and not git(a.checkout, "branch", "-r", "--contains", commit).strip():
        raise SystemExit("%s is on no branch of the remote: push it first, or pass --unpublished" % commit[:7])
    files = kept_files(a.checkout, commit)
    if not any(p == "rack" for p, _, _ in files):
        raise SystemExit("that commit has no rack command: is %s dgx-serve?" % a.checkout)
    contents = {p: git(a.checkout, "cat-file", "blob", blob, text=False) for p, _, blob in files}

    hits = private_matches(contents)
    if hits:
        print("%d line%s to look at (a private address or name):" % (len(hits), "" if len(hits) == 1 else "s"))
        for h in hits:
            print("  " + h)
        if not a.reviewed:
            raise SystemExit("nothing was written: look at them in the checkout, then pass --reviewed")

    out = os.path.abspath(a.out)
    if os.path.isdir(out):
        if os.listdir(out) and not os.path.isfile(os.path.join(out, rackcopy.NAME)):
            raise SystemExit("%s is there and is not a copy made by this script" % out)
        shutil.rmtree(out)
    listed = {}
    for path, mode, _ in files:
        full = os.path.join(out, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(contents[path])
        os.chmod(full, int(mode, 8))
        listed[path] = {"mode": mode, "sha256": hashlib.sha256(contents[path]).hexdigest(), "size": len(contents[path])}
    m = {"source": rackcopy.SOURCE, "commit": commit, "files": listed, "tree": rackcopy.tree_hash(listed),
         # when the commit was made: how an older copy is told from a newer one (two hashes have no order)
         "commit_time": int(git(a.checkout, "show", "-s", "--format=%ct", commit).strip())}
    m.update(constants(contents.get("lib/common.sh", b"").decode("utf-8", "replace")))
    with open(os.path.join(out, rackcopy.NAME), "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1, sort_keys=True)
        f.write("\n")
    bad = rackcopy.verify(out)
    if bad:
        raise SystemExit("the copy does not verify: %s" % "; ".join(bad[:5]))
    print("dgx-serve %s %s: %d files, %d bytes, in %s" % (m["version"], commit[:7], len(listed),
                                                      sum(f["size"] for f in listed.values()), out))
    if out == os.path.abspath(os.path.join(ROOT, "vendor", "dgx-serve")) and sys.platform != "win32":
        import recipes_catalog
        recipes_catalog.main(out, commit=commit[:7])
        bad = rackcopy.verify(out)
        if bad:
            raise SystemExit("the copy changed while reading its recipes: %s" % "; ".join(bad[:5]))


if __name__ == "__main__":
    main()
