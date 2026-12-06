"""The app's own copy of dgx-serve (vendor/dgx-serve): what a machine needs to
serve models, at the commit this version of the app was tested with. Deploy
installs from it, so a machine gets the same dgx-serve whatever GitHub holds
that day, and with no internet at all.

    root()        where the copy is, or None (a checkout without one)
    manifest()    VENDOR.json: the commit, the version and each file's hash
    verify()      what is wrong with the copy ([] when it is whole)
    state()       ("none" | "whole" | "damaged", what is wrong): a damaged copy
                  is said to be damaged, never taken for no copy at all
    info()        {"version", "commit", "short", "commit_time", "files", "bytes"} of a whole copy
    pack()        (tar.gz bytes, their sha256): the copy as one file to send

The copy is written by scripts/vendor_dgx_serve.py from a commit of
dgx-serve and never edited here: verify() names any file that differs from
what VENDOR.json says, and a copy that is not whole is not installed.
BYTEBUNKER_DGX_SERVE_COPY points at another copy, or "off". Stdlib only.
"""
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile

NAME = "VENDOR.json"
SOURCE = "https://github.com/bytebunkerlabs/dgx-spark-serve"
# what a rack needs to run; its tests, benches and docs stay behind
KEEP = ("rack", "lib/", "py/", "monitor/", "gate/", "recipes/", "scripts/",
        "Dockerfile", ".env.example", ".env.cloud.example")
PATH = re.compile(r"^(?!/)(?!.*(^|/)\.\.?(/|$))[A-Za-z0-9._/+@=-]+$")       # relative, no . or .. parts


def wanted(path):
    """Whether a file of dgx-serve belongs in the copy."""
    if not PATH.match(path) or os.path.basename(path).startswith("test_"):
        return False
    return any(path == k or (k.endswith("/") and path.startswith(k)) for k in KEEP)


def folder():
    """Where a copy would be, whether or not it is whole: None when this app has no such folder."""
    env = os.environ.get("BYTEBUNKER_DGX_SERVE_COPY")
    if env:
        return None if env == "off" else env
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, "vendor", "dgx-serve")
    return path if os.path.isdir(path) else None


def root():
    path = folder()
    return path if path and os.path.isfile(os.path.join(path, NAME)) else None


def state():
    """("none", []): this app carries no copy (a source checkout without one, or switched off);
    ("whole", []); ("damaged", [what is wrong]): a copy is here and is not what VENDOR.json says."""
    path = folder()
    if not path:
        return "none", []
    bad = verify(path)                      # looked at now, not remembered: this is asked before sending
    return ("damaged", bad) if bad else ("whole", [])


def manifest(path=None):
    path = path or root()
    if not path:
        return None
    try:
        with open(os.path.join(path, NAME), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) and isinstance(m.get("files"), dict) else None


def tree_hash(files):
    """One hash for the whole copy: every path, its mode and its own hash."""
    lines = ["%s %s %s" % (p, files[p]["mode"], files[p]["sha256"]) for p in sorted(files)]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(path=None):
    """What is wrong with the copy, as lines for a person; [] when it is whole."""
    path = path or root()
    if not path:
        return ["there is no copy of dgx-serve here"]
    m = manifest(path)
    if not m:
        return ["%s is missing or cannot be read" % NAME]
    files, bad = m["files"], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(m.get("commit") or "")):
        bad.append("%s names no commit" % NAME)
    for p, f in sorted(files.items()):
        if not PATH.match(p) or not isinstance(f, dict) or f.get("mode") not in ("644", "755"):
            bad.append("%s: not a file this copy may hold" % p)
            continue
        full = os.path.join(path, *p.split("/"))
        if os.path.islink(full) or not os.path.isfile(full):
            bad.append("%s is missing" % p)
        elif _sha(full) != f.get("sha256"):
            bad.append("%s was changed" % p)
    if not bad and m.get("tree") != tree_hash(files):
        bad.append("%s does not match its own list of files" % NAME)
    have = set()
    for base, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            rel = os.path.relpath(os.path.join(base, n), path).replace(os.sep, "/")
            if rel != NAME and not n.endswith(".pyc") and n != ".DS_Store":
                have.add(rel)
    bad += ["%s is not in %s" % (p, NAME) for p in sorted(have - set(files))]
    return bad


_info = {}


def info(path=None):
    """What the copy is, when it is whole; None otherwise. Checked once for each VENDOR.json."""
    path = path or root()
    if not path:
        return None
    try:
        st = os.stat(os.path.join(path, NAME))
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _info:
        _info.clear()
        m = manifest(path)
        _info[key] = None if (not m or verify(path)) else {
            "version": str(m.get("version") or ""), "commit": m["commit"], "short": m["commit"][:7],
            "commit_time": m["commit_time"] if isinstance(m.get("commit_time"), int) else None,
            "files": len(m["files"]),
            "bytes": sum(f["size"] for f in m["files"].values() if isinstance(f.get("size"), int) and not isinstance(f["size"], bool))}
    return _info[key]


def pack(path=None):
    """The copy as one tar.gz, the same bytes every time: (data, sha256). VENDOR.json goes with
    it, so the machine that unpacks it knows what it holds. Modes come from VENDOR.json, not from
    this disk (an app bundle need not keep them)."""
    path = path or root()
    m = manifest(path)
    if not m or verify(path):
        raise ValueError("the copy of dgx-serve is not whole: %s" % "; ".join(verify(path)[:3]))
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for p in sorted(m["files"]) + [NAME]:
                with open(os.path.join(path, *p.split("/")), "rb") as f:
                    data = f.read()
                ti = tarfile.TarInfo(p)
                ti.size, ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = len(data), 0, 0, 0, "", ""
                ti.mode = int(m["files"][p]["mode"], 8) if p != NAME else 0o644
                tar.addfile(ti, io.BytesIO(data))
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest()
