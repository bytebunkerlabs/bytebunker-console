"""Target-scope guardrails for Lab Projects.

When a Project defines `allowed_targets` (e.g. `10.10.0.0/16`, `127.0.0.1`,
`*.lab.local`), ByteBunker reads the hosts a tool call names before it runs
and blocks the call when one of them is outside the project's allowlist.

Where a host is read:

  - A field that names a host: `targetHostname`, `host`, `url`, `target`,
    `endpoint`, `domain`, `ip`, `address` and the like. Its whole value is the
    host (a URL, `host:port`, an address, a range, a name), or a list of them.
  - A command line (`command`, `cmd`, `args`, `argv`, `script`): every URL of
    a network scheme and every IPv4 or IPv6 address or range in it,
    `host:port`, the value of a `--target` / `--host` / `--url` style flag,
    and the hosts given to a network program (curl, nmap, ssh, ...) or to a
    wrapped CLI tool, `user@host` and scp's `host:path` among them.
  - Any other field whose whole value is a URL or an address.

What is NOT read, on purpose: the payload of a request (`content`, `body`,
`headers`, `text`, ...). A test request has to carry other hosts in its Host
header, its Referer or an SSRF parameter, and a User-Agent like
`Chrome/131.0.0.0` is not an address.

This is a guard against a mistake, not a wall. It reads what a call says; it
does not follow a shell variable, a script the command runs, an encoded
address or DNS. What it cannot tell from other words it leaves alone rather
than guess: a one-word host in a command (`ping dc01`), a host whose name
ends like a file's (`curl get.example.sh`, with no scheme, port or path), a
two-part name right after a flag unless its ending is one of a few sure ones
(`-u wei.li` is a user, `-s example.com` a host), and whatever lies past the
first few thousand lines or words of one command.
"""
from __future__ import annotations

import ipaddress
import re
import shlex
import urllib.parse

_HOST_LABEL = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
_ONE_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
# a name with dots whose last label is a word (a TLD, or a lab's own: .local, .lan, .internal) or punycode
_FQDN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,24}|xn--[a-z0-9-]{1,59})$")
_URL_RE = re.compile(r"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]{1,15})://([^\s\"'<>`|;,\\)\]}]+)")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://")
_NO_HOST_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:(?!\d{1,5}(?:[/?#]|$))")       # mailto:x, urn:x, C:\x; not host:8080
_IPV4_RE = re.compile(r"(?<![A-Za-z0-9_.])((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})"
                      r"(/\d{1,2})?(?![A-Za-z0-9_]|\.[A-Za-z0-9])")
_IPV6_BRACKET = re.compile(r"(?<![A-Za-z0-9_)\]])\[([0-9A-Fa-f:.]{2,45})(?:%[A-Za-z0-9._-]+)?\]")
_IPV6_BARE = re.compile(r"(?<![A-Za-z0-9_:.\[\-])((?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f.]{0,15})(/\d{1,3})?(?![A-Za-z0-9_:.\]])")
_HOSTPORT_RE = re.compile(r"(?<![A-Za-z0-9._/@\-])((?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}|localhost):(\d{1,5})(?![\d.A-Za-z_])")
_USERHOST = re.compile(r"[A-Za-z0-9._%+\-]+@(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9][A-Za-z0-9.\-]*)(:\S*)?")
_HOSTPATH = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9][A-Za-z0-9.\-]+):(?!\d+$)\S*")             # scp's host:path
_CIDR = re.compile(r"^([0-9A-Fa-f:.]+)/(\d{1,3})$")
_NUMERIC_V4 = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}$")
_KEY_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Za-z][a-z0-9]*|\d+")
_EMAIL = re.compile(r"^[^@\s/:]+@[^@\s/:]+$")
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_MAX_SCAN = 200000          # characters of one value that are read
_MAX_LINES = 4000           # lines of one command that are read word by word
_MAX_WORDS = 400            # words of one simple command
_MAX_DEPTH = 40             # how deep a call's arguments are followed

# the last word of a field's name
_HOST_KEYS = {"host", "hosts", "hostname", "hostnames", "url", "urls", "uri", "uris", "target", "targets", "endpoint",
              "endpoints", "domain", "domains", "ip", "ips", "address", "addresses", "addr", "server", "servers",
              "origin", "site", "rhost", "rhosts", "fqdn", "sni", "peer", "remote"}
_NAME_KEYS = {"host", "hosts", "hostname", "hostnames", "rhost", "rhosts", "fqdn", "sni"}     # a bare word here is a host
_URL_KEYS = {"url", "urls", "uri", "uris"}                                                    # a file name here is a file
_MAIL_KEYS = {"address", "addresses", "addr"}                                                 # may hold an e-mail address
_COMMAND_KEYS = {"command", "commands", "cmd", "args", "argv", "arguments", "script", "shell", "bash", "sh", "exec",
                 "cmdline", "commandline", "code"}
_PAYLOAD_KEYS = {"content", "contents", "body", "text", "data", "payload", "message", "messages", "note", "notes",
                 "description", "prompt", "comment", "comments", "title", "summary", "markdown", "html", "raw", "header",
                 "headers", "cookie", "cookies", "value", "values", "query", "q", "search", "pattern", "regex",
                 "template", "instructions", "reason", "label", "input", "stdin", "string", "strings", "replacement",
                 "snippet", "diff", "patch", "line", "lines", "expected", "example", "examples", "output", "result",
                 "response", "reply", "answer", "log", "logs", "error", "trace", "stack"}
# schemes that name a machine to reach (notes://x, vscode://x, file:///x and the like name none)
_NET_SCHEMES = frozenset("""
http https ws wss ftp ftps sftp scp ssh telnet rdp vnc smb cifs nfs ldap ldaps tcp udp tls ssl redis rediss mysql
mariadb postgres postgresql mongodb mongodb+srv amqp amqps mqtt mqtts kafka nats git git+ssh git+https git+http svn
svn+ssh rsync imap imaps pop3 pop3s smtp smtps dns snmp socks socks4 socks4a socks5 socks5h grpc grpcs docker oci sip
sips rtsp rtmp irc ircs xmpp memcached clickhouse mssql sqlserver oracle cassandra neo4j bolt elasticsearch couchdb
influxdb consul vault etcd zookeeper gopher gophers tftp dict finger nntp ipp ipps afp coap coaps stun turn dav davs
""".split())
# flags whose value is a host, whatever the program
_HOST_FLAGS = {"target", "targets", "host", "hosts", "hostname", "url", "uri", "domain", "endpoint", "server", "rhost",
               "rhosts", "ip", "address", "connect", "proxy", "remote-host", "target-host", "target-url"}
_WORD_FLAGS = {"target", "targets", "host", "hosts", "hostname", "rhost", "rhosts", "remote-host", "target-host"}  # one word is a host
_NOT_A_HOST = {"all", "any", "none", "auto", "default", "true", "false", "yes", "no", "on", "off", "null"}
# programs for which --target or --hostname names a build or a container, not a machine to reach
_BUILD_COMMANDS = frozenset("""
docker podman buildah nerdctl kubectl oc cargo rustc rustup cmake make ninja tsc pip pip3 npm npx yarn pnpm bazel gcc
g++ clang clang++ go zig swift swiftc xcodebuild msbuild dotnet gradle mvn nx turbo esbuild vite webpack rollup
""".split())
# programs whose plain arguments are hosts
_NET_COMMANDS = frozenset("""
curl wget http https xh aria2c axel lynx w3m links nc ncat netcat socat telnet ftp lftp tftp ssh scp sftp rsync mosh
ssh-copy-id ssh-keyscan sshpass autossh ping ping6 fping hping3 traceroute traceroute6 tracepath tracert mtr dig
nslookup host whois drill kdig nmap masscan rustscan zmap naabu unicornscan nikto sqlmap gobuster ffuf wfuzz dirb
dirsearch feroxbuster hydra medusa ncrack patator nuclei httpx httprobe whatweb wpscan wafw00f sslscan sslyze testssl
testssl.sh amass subfinder assetfinder findomain dnsrecon dnsenum dnsx fierce theharvester enum4linux enum4linux-ng
smbclient smbmap rpcclient crackmapexec cme nxc netexec evil-winrm xfreerdp rdesktop snmpwalk snmpget
onesixtyone showmount nbtscan arp-scan arping gnutls-cli
test-netconnection tnc test-connection invoke-webrequest iwr invoke-restmethod irm resolve-dnsname
""".split())
# programs whose plain arguments are a database, a filter or a file, and whose host follows -h
_DASH_H_COMMANDS = {"mysql", "mariadb", "mysqldump", "mysqladmin", "psql", "pg_dump", "pg_restore", "pg_isready",
                    "redis-cli", "mongosh", "mongo", "nikto", "ldapsearch"}
_SUBSHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
# programs whose user@host argument is a machine to reach (an e-mail address given to any other program is not)
_SSH_COMMANDS = {"ssh", "scp", "sftp", "rsync", "mosh", "ssh-copy-id", "ssh-keyscan", "sshpass", "autossh"}
_COPY_COMMANDS = {"scp", "rsync"}                            # host:path names a host; their other words are files
_ONE_HOST_COMMANDS = {"ssh", "mosh", "autossh", "telnet"}    # what follows the host is a command for that host
# what may stand before the program on a command line
_SHELL_WORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time"}
_PREFIX_COMMANDS = {"sudo", "doas", "env", "nohup", "nice", "ionice", "timeout", "stdbuf", "proxychains", "proxychains4",
                    "torsocks", "torify", "exec", "command", "builtin", "xargs", "watch", "strace", "ltrace", "time",
                    "caffeinate", "busybox", "setsid", "flock", "taskset", "unshare", "firejail", "chronic", "nsenter", "chroot"}
# programs that run another program given among their own words: docker exec web curl …, find … -exec curl …
_RUNNERS = {"docker", "podman", "nerdctl", "kubectl", "oc", "lxc", "vagrant", "find", "su", "runuser", "parallel"}
# a dotted word ending in one of these is a file, not a host (some are country codes too: a file is the likelier)
_FILE_EXTS = frozenset("""
py pyc pyi js mjs cjs ts jsx tsx json jsonl yaml yml toml ini cfg conf config env md rst txt text log out err csv tsv
xml html htm xhtml css scss less sh bash zsh fish ps bat cmd sql db sqlite bak tmp temp lock pid pem crt cer key pub
csr der pfx jks tar gz tgz zip bz xz zst rar iso img dmg pkg deb rpm apk exe dll so dylib bin dat class jar war cc cpp
hpp cs go rs rb php pl pm lua java kt swift jl ex exs erl hs scala clj dart vue svelte png jpg jpeg gif svg ico bmp
webp tiff pdf doc docx xls xlsx ppt pptx odt rtf wav flac ogg avi mov mkv webm pcap pcapng cap har nmap gnmap nessus
burp list lst dic wordlist patch diff orig rej sum sig asc gpg map proto tf tfvars hcl ipynb tex bib plist service
socket timer desktop sample dist
""".split())
# endings sure enough to make a two-part word right after a flag a host (-s example.com), where most such
# words are a flag's value: a user (-u wei.li), an output name (-oN scan.live), a bundle (--cacert ca.bundle)
_SURE_ENDS = frozenset("""
com net org edu gov mil int io ai dev app cloud tech local lan internal corp home lab test example invalid localdomain
intranet htb thm onion
""".split())
_PROGRAMS = _NET_COMMANDS | _DASH_H_COMMANDS | _SUBSHELLS | {"eval", "git"}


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


# ---------------------------------------------------------------- one host, as written

def _numeric_v4(h: str) -> str:
    """An IPv4 address written the other ways a URL may write one (134744072, 0x8080808, 0177.0.0.1, 127.1),
    as a dotted quad; "" when it is not one. Only for the host of a URL: anywhere else a number is a number."""
    if not _NUMERIC_V4.match(h):
        return ""
    vals = []
    for part in h.split("."):
        try:
            vals.append(int(part, 16) if part.startswith("0x") else int(part, 8) if len(part) > 1 and part.startswith("0") else int(part))
        except ValueError:
            return ""
    head, last = vals[:-1], vals[-1]
    if any(v > 255 for v in head) or last >= 256 ** (4 - len(head)):
        return ""
    n = last
    for i, v in enumerate(head):
        n += v << (8 * (3 - i))
    return str(ipaddress.IPv4Address(n))


def _as_ip(h: str) -> str:
    """The address `h` is, normalized; "" when it is a name. An IPv4 address carried inside an IPv6 one counts as itself."""
    try:
        ip = ipaddress.ip_address(h.split("%", 1)[0])
    except ValueError:
        return ""
    mapped = getattr(ip, "ipv4_mapped", None)
    return str(mapped or ip)


def _as_net(text: str) -> str:
    """`text` as a range of addresses (10.0.0.0/8), or as its one address when the range holds one; "" otherwise."""
    m = _CIDR.match(text)
    if not m:
        return ""
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        return ""
    return str(net) if net.num_addresses > 1 else str(net.network_address)


def _norm_host(h, numeric=False) -> str:
    h = str(h or "").strip().strip("[]").rstrip(".").lower()
    if not h or any(c in h for c in "$`{}*?\\ \t"):       # a shell variable or a pattern is not followed
        return ""
    return _as_ip(h) or (_numeric_v4(h) if numeric else "") or h


def _quiet_address(ip: str) -> bool:
    """Addresses that name no machine to reach: the "every interface" address a server binds, a netmask.
    (A range is never quiet: 0.0.0.0/0 is everything.)"""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.is_unspecified:
        return True
    return a.version == 4 and str(a).startswith("255.")


def _host_of_value(value: str, bare_word: bool = False, urlish: bool = False) -> str:
    """The host a field names with its whole value: a URL of a network scheme, //host/path, user@host,
    host:port, [v6]:port, an address, a range, a dotted name; a bare word too when the field can only hold a
    host. `urlish`: the field may hold a relative URL, so README.md there is a file."""
    v = value.strip().strip("\"'")[:2048]                     # (the host is at the front of however long a URL)
    if not v:
        return ""
    ip = _as_ip(v.strip("[]"))
    if ip:
        return ip
    net = _as_net(v)
    if net:
        return net
    m = _SCHEME.match(v)
    if m:
        if m.group(1).lower() not in _NET_SCHEMES:
            return ""
        try:
            return _norm_host(urllib.parse.urlsplit(v).hostname, numeric=True)
        except ValueError:
            return ""
    numeric = False
    if v.startswith("//"):
        v, numeric = v[2:], True
    elif _NO_HOST_SCHEME.match(v) and "@" not in v.split(":", 1)[0]:
        return ""                                           # mailto:bob@example.com, urn:x, C:\path
    core = v.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    bare = core == v                                        # nothing but a name: no path, no query
    if "@" in core:
        core = core.rsplit("@", 1)[1]
    if core.startswith("["):
        core = core[1:].split("]", 1)[0]
    elif core.count(":") == 1:
        core, _, port = core.partition(":")
        bare = bare and not port
    h = _norm_host(core, numeric=numeric)
    if not h:
        return ""
    if _as_ip(h) or h == "localhost":
        return h
    if _FQDN.match(h):
        if urlish and bare and h.rsplit(".", 1)[-1] in _FILE_EXTS:
            return ""
        return h
    if bare_word and _ONE_LABEL.match(h) and re.search("[a-z]", h) and h not in _NOT_A_HOST:
        return h
    return ""


# ---------------------------------------------------------------- a command line

def _text_targets(text: str, add):
    """What any command text can name, whatever the program: URLs, addresses and ranges, host:port."""
    for m in _URL_RE.finditer(text):
        if m.group(1).lower() not in _NET_SCHEMES:
            continue
        try:
            add(_norm_host(urllib.parse.urlsplit(m.group(1) + "://" + m.group(2)).hostname, numeric=True))
        except ValueError:
            pass
    for m in _IPV4_RE.finditer(text):
        start = m.start(1)
        before = text[max(0, start - 9):start]
        in_path = before.endswith("/")
        if in_path:
            # Chrome/131.0.0.0 is a version; //10.0.0.5/share and /dev/tcp/10.0.0.5/80 are addresses
            if not (before.endswith("//") or before.endswith(("/dev/tcp/", "/dev/udp/"))):
                continue
        elif before.endswith("-"):
            if not before[-2:-1].isdigit():
                continue                                    # lib-1.2.3.4 is a version; 10.0.0.1-10.0.0.9 ends a range
        elif before.endswith("="):
            if before[-2:-1] in ("=", "<", ">", "~", "!"):
                continue                                    # a version pin: pkg==1.2.3.4
            name = re.search(r"([A-Za-z0-9_.+\-]+)=$", text[max(0, start - 60):start])
            name = name.group(1) if name else ""
            # --exclude=10.0.0.9, RHOST=10.0.0.9 and ip=10.0.0.9 name an address; curl=8.5.0.1 pins a package
            if name and not (name.startswith("-") or name.isupper() or _key_kind(name)[0] == "host"):
                continue
        ip = m.group(1)
        # 10.10.0.0/16 is a range to reach; after a host in a URL or a share, /24 is a path
        if m.group(2) and not in_path and not text[m.end():m.end() + 1].strip("\"' \t\r\n,;)|>&<"):
            net = _as_net(ip + m.group(2))
            if net:
                add(net)
                continue
        add(ip)
    for m in _IPV6_BRACKET.finditer(text):
        ip = _as_ip(m.group(1))
        if ip and m.group(1).count(":") >= 2:
            add(ip)
    for m in _IPV6_BARE.finditer(text):
        raw = m.group(1)
        if raw.count(":") < 2:
            continue
        net = _as_net(raw + m.group(2)) if m.group(2) else ""
        if net and "/" in net:
            add(net)                                        # ::/0 is every address there is
            continue
        if not re.search(r"\d", raw):                       # db::add is a path in code, not an address
            continue
        add(net or _as_ip(raw))
    for m in _HOSTPORT_RE.finditer(text):
        host = m.group(1).lower()
        if 0 < int(m.group(2)) < 65536 and host.rsplit(".", 1)[-1] not in _FILE_EXTS:
            add(host)


def _base(word: str) -> str:
    """A program as its name: /usr/bin/nmap, C:\\Tools\\nmap.exe and `nmap are nmap."""
    b = re.split(r"[\\/]", word.strip("`\"'"))[-1].lower()
    return b[:-4] if b.endswith(".exe") else b


def _word_host(word: str, after_flag: bool, prog: str, cli: bool) -> str:
    """The host a plain argument of a network program names: example.com, example.com/path, //host/share,
    host:port, user@host for ssh and its kin, host:path for scp. A file name (report.pdf, ./x, dir/y), a flag,
    a number and a name in code (com.acme.Main) are not hosts. `after_flag`: the word may be a flag's value (a
    user, an output name), so it is a host only when its shape says so beyond doubt."""
    w = word.strip().strip("\"'").rstrip(",;")
    if not w or (w[0] in "-./~$%" and not w.startswith("//")):
        return ""
    if _SCHEME.match(w):
        return ""                                           # read already, as a URL
    if w.startswith("//"):
        return _host_of_value(w)
    if "@" in w:
        m = _USERHOST.fullmatch(w)
        if not m:
            return ""
        if prog in _SSH_COMMANDS:                           # also after a flag: ssh -v user@host, -J user@jump
            return _norm_host(m.group(1))
        if cli and not after_flag:                          # (--email a@b.c is a flag's value)
            return _norm_host(m.group(1))
        return ""                                           # curl -u user@realm:pw, an e-mail address
    if prog in _COPY_COMMANDS:
        m = _HOSTPATH.fullmatch(w)                          # backup:/srv/, files.example.com:out.txt, after a flag too
        return _norm_host(m.group(1)) if m and len(m.group(1)) > 1 and "/" not in m.group(1) else ""
    cand, slash, _rest = w.partition("/")
    port = False
    if cand.count(":") == 1 and cand.rsplit(":", 1)[1].isdigit():
        cand, port = cand.rsplit(":", 1)[0], True
    cand = cand.rstrip(".")
    if cand.lower() == "localhost":
        return "localhost"
    if cand != cand.lower() and cand != cand.upper():
        return ""                                           # com.acme.Main, Foo.Bar: a name in code
    cand = cand.lower()
    if not _FQDN.match(cand):
        return ""
    labels = cand.split(".")
    if labels[-1] in _FILE_EXTS and not (slash or port):
        return ""                                           # notes.md is a file; get.example.sh/install is a host
    if after_flag and not (len(labels) >= 3 or labels[-1] in _SURE_ENDS or slash or port):
        return ""                                           # -u wei.li, -oN scan.live: a flag's value
    return cand


def _split_line(line: str, posix: bool = True) -> list[list[str]]:
    """One line of shell as its simple commands, each a list of words. Not posix: a backslash is a character
    (C:\\Tools\\nmap.exe), and the quotes round a word are taken off by hand."""
    try:
        lex = shlex.shlex(line, posix=posix, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""                                 # issue#12 is a word, and a comment names no program
        words = list(lex)
    except ValueError:                                      # an open quote: the words as they stand
        words = re.split(r"\s+|(?=[;&|()])|(?<=[;&|()])", line)
    if not posix:
        words = [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w for w in words]
    out, cur = [], []
    for w in words:
        if w and set(w) <= set(";&|()<>"):
            if cur:
                out.append(cur)
            cur = []
        elif w:
            cur.append(w)
    if cur:
        out.append(cur)
    return out


def _program_at(words: list[str]) -> int:
    """Where the program stands among the words of a simple command: past FOO=bar, a shell word, and what
    runs another program (sudo -u www-data …, env A=1 …, xargs -n1 …, busybox …)."""
    n, i = len(words), 0
    while i < n and (_ASSIGN.match(words[i]) or words[i] in _SHELL_WORDS):
        i += 1
    for _hop in range(6):
        if not (i < n and _base(words[i]) in _PREFIX_COMMANDS):
            break
        nxt, flag = n, False
        for j in range(i + 1, min(n, i + 40)):
            w = words[j]
            if w == "--":
                nxt = j + 1
                break
            b = _base(w)
            if not w.startswith("-") and (b in _PROGRAMS or b in _PREFIX_COMMANDS or b in _RUNNERS):
                nxt = j                                     # sudo -E nmap, env A=1 curl, timeout 5 /usr/bin/curl
                break
            if w.startswith("-") and len(w) > 1:
                flag = "=" not in w                         # its value may follow: -u www-data
                continue
            was_value, flag = flag, False
            if was_value or _ASSIGN.match(w) or re.fullmatch(r"(?:0x)?[0-9a-fA-F.,]+[smhd]?", w) or "/" in w or w.startswith("~"):
                continue                                    # a flag's value, FOO=bar, a count, a lock file or a folder
            nxt = j                                         # any other word is the program: sudo cp /usr/bin/curl x
            break
        i = nxt
    return i


def _words_targets(words: list[str], add, cli: bool, depth: int, budget: list):
    """Hosts in the words of one simple command: host flags, a network program's arguments, a nested command."""
    words = words[:_MAX_WORDS]
    prog, args = "", words
    if not cli:
        i = _program_at(words)
        if i < len(words):
            prog, args = _base(words[i]), words[i + 1:]
        else:
            args = []
    if depth < 3 and budget[0] > 0:
        # bash -c "…", sh -l -c '…', eval "…": the string is a command of its own
        inner = None
        if prog in _SUBSHELLS or prog in ("su", "runuser"):  # su - www-data -c '…'
            for k, w in enumerate(args[:6]):
                if re.fullmatch(r"-[A-Za-z]*c", w) and k + 1 < len(args):
                    inner = args[k + 1]
                    break
        elif prog == "eval" and args:
            inner = " ".join(args)
        if inner:
            budget[0] -= 1
            _command_targets(inner, add, False, depth + 1, budget)
        # docker exec web curl …, kubectl exec pod -- curl …, find . -exec curl … : the program inside
        if prog in _RUNNERS:
            start = None
            for k, w in enumerate(args):
                if w in ("--", "-exec", "-execdir", "-ok"):
                    start = k + 1
                    break
                if not w.startswith("-") and _base(w) in _PROGRAMS:     # (an image named for its program too: curlimages/curl)
                    start = k
                    break
            if start is not None and start < len(args):
                budget[0] -= 1
                _words_targets(args[start:], add, False, depth + 1, budget)
                args = args[:start]
    if prog == "git":
        for w in args:                                      # git@host:org/repo, never the e-mail in a message
            m = _USERHOST.fullmatch(w.strip("\"'"))
            if m and m.group(2) and len(m.group(2)) > 1:
                add(_norm_host(m.group(1)))
    net = cli or prog in _NET_COMMANDS
    one_host, got_host = prog in _ONE_HOST_COMMANDS, False
    after_flag, prev = False, ""
    for k, w in enumerate(args):
        if w.startswith("--") and len(w) > 2:
            name, eq, val = w[2:].partition("=")
            name = name.lower()
            if name in _HOST_FLAGS:
                if not eq and k + 1 < len(args):
                    val = args[k + 1]
                word_ok = name in _WORD_FLAGS and prog not in _BUILD_COMMANDS      # docker run --hostname web1
                for piece in re.split(r"[,\s]+", val or ""):
                    add(_host_of_value(piece, bare_word=word_ok))
            elif eq and net:
                add(_word_host(val, True, prog, cli))
            after_flag = not eq
        elif w.startswith("-") and len(w) > 1 and not w[1:2].isdigit():
            after_flag = True
        else:
            if prog in _DASH_H_COMMANDS and prev == "-h":
                add(_host_of_value(w, bare_word=True))      # mysql -h db
            elif net and not (one_host and got_host):
                for piece in w.split(","):                  # nmap a.example.com,b.example.com
                    h = _word_host(piece, after_flag, prog, cli)
                    if h:
                        add(h)
                        got_host = got_host or not after_flag
            after_flag = False
        prev = w


def _command_targets(text, add, cli=False, depth=0, budget=None):
    budget = budget if budget is not None else [24]         # nested command strings read for one call
    text = re.sub(r"\\\r?\n", " ", str(text)[:_MAX_SCAN])   # a line carried on with a backslash is one line
    text = text.replace("`", " ; ")                         # X=`curl …`: what backticks hold is a command
    _text_targets(text, add)
    for line in text.splitlines()[:_MAX_LINES]:
        for words in _split_line(line):
            _words_targets(words, add, cli, depth, budget)
        if "\\" in line:                                    # a Windows path: read once more with its backslashes kept
            for words in _split_line(line, posix=False):
                _words_targets(words, add, cli, depth, budget)


# ---------------------------------------------------------------- a tool call

def _key_kind(key) -> tuple[str, str]:
    """(what a field holds, the last word of its name): "host", "command", "payload" or ""."""
    words = [w.lower() for w in _KEY_WORDS.findall(str(key or ""))]
    if not words:
        return "", ""
    last, flat = words[-1], "".join(words)
    if flat.endswith(("hostname", "hostnames", "servername", "domainname")):
        last = "hostname"                                   # hostName, server_name
    elif flat.endswith(("commandline", "cmdline")):
        last = "commandline"                                # command_line, commandLine
    kind = "payload" if last in _PAYLOAD_KEYS else "host" if last in _HOST_KEYS else "command" if last in _COMMAND_KEYS else ""
    return kind, last


def extract_targets(args, cli: bool = False) -> list[str]:
    """The hosts a tool call names, in the order met. `cli`: the call's arguments are the command line of a
    wrapped CLI tool, whose plain words may be hosts."""
    found: list[str] = []
    seen: set[str] = set()
    budget = [24]

    def add(h):
        if h and h not in seen and not _quiet_address(h):
            seen.add(h)
            found.append(h)

    def host_field(val: str, key: str):
        v = val.strip()
        if not v:
            return
        if key in _MAIL_KEYS and _EMAIL.match(v):
            return                                          # an e-mail address is not a host to reach
        whole = _host_of_value(v, bare_word=key in _NAME_KEYS, urlish=key in _URL_KEYS)
        if whole:
            add(whole)                                      # one host, however it is written
        elif not _SCHEME.match(v) and re.search(r"[,\s]", v):
            for piece in re.split(r"[,\s]+", v):            # several in one value: each that has a host's shape
                add(_host_of_value(piece, urlish=key in _URL_KEYS))
        _text_targets(v[:_MAX_SCAN], add)                   # and what any text names: 10.0.0.1-254, a URL in a sentence

    def walk(val, key: str = "", kind: str = "", depth: int = 0):
        if depth > _MAX_DEPTH:
            return
        if isinstance(val, dict):
            for k, v in val.items():
                if str(k).startswith("__bb_"):
                    continue                                # the app's own marks on a call
                sub, word = _key_kind(k)
                if not sub and kind == "command":
                    sub = "command"
                if sub != "payload":
                    walk(v, word, sub, depth + 1)
            return
        if isinstance(val, (list, tuple)):
            flat = all(isinstance(x, (str, int, float)) for x in val)
            if kind == "command" and flat:
                words = [str(x) for x in val]
                if key in ("commands", "script", "code", "shell", "bash", "sh"):
                    for w in words:                         # each a command line of its own
                        _command_targets(w, add, cli, 0, budget)
                else:                                       # one command, already in words
                    for w in words[:_MAX_WORDS]:
                        _text_targets(w[:_MAX_SCAN], add)
                    _words_targets(words, add, cli, 0, budget)
                return
            for item in val:
                walk(item, key, kind, depth + 1)
            return
        if not isinstance(val, str) or not val.strip():
            return
        if kind == "host":
            host_field(val, key)
        elif kind == "command":
            _command_targets(val, add, cli, 0, budget)
        else:
            v = val.strip()
            # any other field: only a value that is, whole, a URL of a network scheme or an address
            if not re.search(r"\s", v) and (_SCHEME.match(v) or _as_ip(v.strip("[]")) or _as_net(v)):
                add(_host_of_value(v))

    walk(args)
    return found


def target_allowed(target: str, allowlist: list[str]) -> bool:
    """True when `target` (an address, a network like 10.0.0.0/24, or a host name) matches an entry in `allowlist`."""
    if not allowlist or "*" in allowlist:
        return True
    t = (target or "").strip().lower().strip("[]").rstrip(".")
    if not t:
        return True
    t_ip, t_net = None, None
    if t == "localhost":
        t_ip = ipaddress.ip_address("127.0.0.1")
    elif "/" in t:
        try:
            t_net = ipaddress.ip_network(t, strict=False)
        except ValueError:
            return False
        if t_net.num_addresses == 1:                        # a range of one is that address
            t_ip, t_net = t_net.network_address, None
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
                if t_ip is not None and t_ip.version == net.version and t_ip in net:
                    return True
                if t_net is not None and t_net.version == net.version and t_net.subnet_of(net):
                    return True                             # a whole range is in scope only when all of it is
                continue
            r_ip = ipaddress.ip_address(r)
            if t_ip is not None and (t_ip == r_ip or (r_ip.is_loopback and t_ip.is_loopback)):
                return True
            continue
        except ValueError:
            pass
        if t_ip is not None or t_net is not None:
            continue                                        # an address never matches a name
        if r.startswith("*."):
            suffix = r[1:]          # ".lab.local"
            root = r[2:]            # "lab.local"
            if t == root or t.endswith(suffix):
                return True
        elif t == r:
            return True
    return False


def blocked_text(blocked: list[str], allowlist: list[str] | None) -> str:
    """What the model is told when a call is stopped: which host, what the scope is, and what to do next."""
    return ("blocked by project lab scope: %s %s outside this project's allowed targets (%s). If that is not a "
            "host this call reaches, make the call without it; if it is, only the user can add it to the project's scope."
            % (", ".join(blocked[:5]), "is" if len(blocked) == 1 else "are", ", ".join((allowlist or [])[:8])))


def check_call_scope(allowlist: list[str] | None, args, cli: bool = False) -> tuple[bool, list[str]]:
    """Return `(ok, blocked_targets)` for a tool call against `allowlist`."""
    if not allowlist:
        return True, []
    try:
        targets = extract_targets(args, cli=cli)
        blocked = [t for t in targets if not target_allowed(t, allowlist)]
    except Exception as e:   # noqa: BLE001 - a call the check cannot read is not waved through
        return False, ["a call the scope check could not read (%s)" % type(e).__name__]
    return len(blocked) == 0, blocked
