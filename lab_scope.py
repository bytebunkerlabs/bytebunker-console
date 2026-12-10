"""Target-scope guardrails for Lab Projects.

When a Project defines `allowed_targets` (e.g. `10.10.0.0/16`, `127.0.0.1`,
`*.lab.local`), ByteBunker inspects tool call arguments (Burp Suite's
`targetHostname` / `url`, CLI wrapper `args`, terminal `command`, fetch URLs)
before execution and blocks any network target outside the project's allowlist.
"""
from __future__ import annotations

import ipaddress
import re
import urllib.parse

_HOST_LABEL = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
_URL_RE = re.compile(r"\b(?:https?|wss?|ssh|ftp)://[^\s\"'<>)\]]+", re.I)
_IPV4_RE = re.compile(r"(?<![0-9.])((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})(?![0-9.])")
_HOSTPORT_RE = re.compile(r"(?<![A-Za-z0-9._/-])([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+):(\d{2,5})\b")
_TARGET_KEY_SUFFIXES = ("host", "hostname", "url", "uri", "target", "endpoint", "domain", "ip", "address")
_FILE_EXTS = {
    "py", "js", "ts", "jsx", "tsx", "json", "jsonl", "yaml", "yml", "toml", "md", "txt",
    "html", "css", "sh", "zsh", "bash", "env", "log", "sql", "csv", "xml", "lock", "cfg",
    "ini", "conf", "pem", "crt", "key", "tar", "gz", "zip", "png", "jpg", "jpeg", "svg",
}


def clean_targets(raw) -> list[str]:
    """Validate and normalize a project's `allowed_targets` list (IPs, CIDRs,
    `localhost`, exact hostnames, or `*.domain` wildcards). Raises ValueError on invalid entries."""
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        items = [x.strip() for x in re.split(r"[\s,]+", raw) if x.strip()]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        raise ValueError("allowed_targets must be a list or comma-separated string")
    out = []
    for item in items:
        low = item.lower().rstrip(".")
        if low == "*":
            out.append("*")
            continue
        # Strip scheme/port if someone pasted http://10.0.0.5:8080
        if "://" in low:
            parsed = urllib.parse.urlparse(low)
            if parsed.hostname:
                low = parsed.hostname.lower()
        try:
            if "/" in low:
                net = ipaddress.ip_network(low, strict=False)
                norm = str(net)
            else:
                addr = ipaddress.ip_address(low)
                norm = str(addr)
        except ValueError:
            if low == "localhost" or _HOST_LABEL.match(low):
                norm = low
            else:
                raise ValueError("invalid allowed target %r (use IP, CIDR like 10.0.0.0/8, hostname, or *.lab.local)" % item)
        if norm not in out:
            out.append(norm)
    return out[:64]


def _looks_like_hostname(s: str) -> bool:
    s = s.strip().lower().rstrip(".")
    if not s or "/" in s or " " in s:
        return False
    if s == "localhost":
        return True
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        pass
    if "." not in s or not _HOST_LABEL.match(s) or s.startswith("*."):
        return False
    tld = s.rsplit(".", 1)[-1]
    if tld in _FILE_EXTS or tld.isdigit():
        return False
    return True


def extract_targets(args) -> list[str]:
    """Extract candidate network hostnames/IPs from a tool's argument payload."""
    found: list[str] = []

    def add(h: str | None):
        if not h:
            return
        h = h.strip().lower().strip("[]").rstrip(".")
        if not h:
            return
        try:
            ipaddress.ip_address(h)
            if h not in found:
                found.append(h)
            return
        except ValueError:
            pass
        if _looks_like_hostname(h) and h not in found:
            found.append(h)

    def walk(val, key_hint: str = ""):
        if isinstance(val, dict):
            for k, v in val.items():
                walk(v, str(k).lower())
            return
        if isinstance(val, (list, tuple)):
            for idx, item in enumerate(val):
                # Support CLI flags like ["--target", "10.0.0.5"]
                prev = str(val[idx - 1]).lower().lstrip("-") if idx > 0 and isinstance(val[idx - 1], str) else ""
                walk(item, prev if prev in _TARGET_KEY_SUFFIXES else key_hint)
            return
        if not isinstance(val, str) or not val.strip():
            return
        text = val.strip()
        for m in _URL_RE.finditer(text):
            try:
                u = urllib.parse.urlparse(m.group(0))
                add(u.hostname)
            except ValueError:
                pass
        for m in _IPV4_RE.finditer(text):
            # Ignore strings immediately preceded by 'v' like v1.2.3.4
            start = m.start(1)
            if start > 0 and text[start - 1] in "vV":
                continue
            add(m.group(1))
        for m in _HOSTPORT_RE.finditer(text):
            add(m.group(1))
        if any(key_hint == s or key_hint.endswith(s) for s in _TARGET_KEY_SUFFIXES):
            # Direct host/target field (e.g. Burp's targetHostname="app.lab.local")
            token = text.split("/")[0].split(":")[0] if "://" not in text else (urllib.parse.urlparse(text).hostname or "")
            add(token)
        # CLI flags inside command strings: --target foo.lab.local / -H 10.0.0.2
        for m in re.finditer(r"(?:--(?:target|host|hostname|domain|endpoint)\s+|=)([a-zA-Z0-9.-]+\.[a-zA-Z]{2,24})\b", text):
            add(m.group(1))

    walk(args)
    return found


def target_allowed(target: str, allowlist: list[str]) -> bool:
    """True when `target` matches at least one entry in `allowlist`."""
    if not allowlist or "*" in allowlist:
        return True
    t = (target or "").strip().lower().strip("[]").rstrip(".")
    if not t:
        return True
    t_ip = None
    if t == "localhost":
        t_ip = ipaddress.ip_address("127.0.0.1")
    else:
        try:
            t_ip = ipaddress.ip_address(t)
        except ValueError:
            t_ip = None

    for rule in allowlist:
        r = rule.strip().lower().rstrip(".")
        if r == "*":
            return True
        if r == "localhost" and (t == "localhost" or (t_ip is not None and t_ip.is_loopback)):
            return True
        try:
            if "/" in r:
                net = ipaddress.ip_network(r, strict=False)
                if t_ip is not None and t_ip in net:
                    return True
                continue
            r_ip = ipaddress.ip_address(r)
            if t_ip is not None and (t_ip == r_ip or (r_ip.is_loopback and t_ip.is_loopback)):
                return True
            continue
        except ValueError:
            pass
        if r.startswith("*."):
            suffix = r[1:]          # ".lab.local"
            root = r[2:]            # "lab.local"
            if t == root or t.endswith(suffix):
                return True
        elif t == r:
            return True
    return False


def check_call_scope(allowlist: list[str] | None, args) -> tuple[bool, list[str]]:
    """Return `(ok, blocked_targets)` for a tool call against `allowlist`."""
    if not allowlist:
        return True, []
    targets = extract_targets(args)
    blocked = [t for t in targets if not target_allowed(t, allowlist)]
    return len(blocked) == 0, blocked
