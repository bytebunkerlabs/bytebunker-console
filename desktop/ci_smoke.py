#!/usr/bin/env python3
"""Smoke-test a running ByteBunker (packaged or not) over HTTP.

    python desktop/ci_smoke.py http://127.0.0.1:18765

Checks the things a broken bundle gets wrong: static files present, the
desktop first-run config, bundled skills, the built-in jobs MCP server
started through the app itself (--mcp) and calling back to it, the
Cluster screen's path: a (fake) rack monitor added with its token, read
back through the server, feeding the engine-busy hint, and the agents that
persist: an agent, its memory, the router, the channels and their guides."""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18765").rstrip("/")
TOKEN = {"value": ""}


class QuickHTTPServer(ThreadingHTTPServer):
    """Without the DNS question http.server asks when it binds (socket.getfqdn): half a minute where the resolver is slow."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def instance_token():
    """The server's token, from instance.json in the app's data folder (BYTEBUNKER_HOME)."""
    home = os.environ.get("BYTEBUNKER_HOME") or ""
    try:
        with open(os.path.join(os.environ.get("BYTEBUNKER_DATA") or os.path.join(home, "data"), "instance.json")) as f:
            return json.load(f).get("token") or ""
    except (OSError, ValueError):
        return ""


def get(path, timeout=10, token=True):
    req = urllib.request.Request(BASE + path, headers={"X-BB-Token": TOKEN["value"]} if token else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-BB-Token": TOKEN["value"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


deadline = time.time() + 90
while True:
    try:
        TOKEN["value"] = instance_token()
        get("/api/config", 3)
        break
    except Exception as e:   # noqa: BLE001
        if time.time() > deadline:
            sys.exit("server never answered: %s" % e)
        time.sleep(1)

checks = []
try:
    get("/api/config", 5, token=False)
    checks.append(("the API refuses a request without the token", False))
except urllib.error.HTTPError as e:
    checks.append(("the API refuses a request without the token", e.code == 401))
cfg = json.loads(get("/api/config")[1])
checks.append(("desktop config", cfg.get("desktop") is True and cfg.get("gateways") == [] and cfg.get("monitors") == 0))
checks.append(("index.html", get("/")[0] == 200))
checks.append(("console.js", get("/console.js")[0] == 200 and len(get("/console.js")[1]) > 50000))
skills = json.loads(get("/api/skills")[1]).get("skills", [])
checks.append(("bundled skills", any(s.get("source") == "built-in" for s in skills)))
servers = json.loads(get("/api/tools")[1]).get("servers", {})
checks.append(("jobs MCP server via --mcp", (servers.get("jobs") or {}).get("state") == "ready"))
call = post("/api/tool-call", {"name": "jobs__job_list", "arguments": {}})
checks.append(("jobs tool calls back", call.get("isError") is False))
hello = json.loads(get("/api/hello")[1])
checks.append(("hello", hello.get("service") == "bytebunker" and bool(hello.get("pid"))))
post("/api/sessions", {"id": "s-smoke", "title": "smoke", "updated": int(time.time() * 1000),
                       "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]})
rows = json.loads(get("/api/sessions")[1])
one = json.loads(get("/api/sessions?id=s-smoke")[1])
checks.append(("sessions: list + one", any(r.get("id") == "s-smoke" and "messages" not in r for r in rows)
               and len(one.get("messages") or []) == 2))
with urllib.request.urlopen(urllib.request.Request(BASE + "/api/events?topics=sessions&after=0",
                                                   headers={"X-BB-Token": TOKEN["value"]}), timeout=10) as r:
    frame = b""
    while not frame.endswith(b"\n\n") or b"data:" not in frame:
        frame += r.readline()
checks.append(("event stream", b'"s-smoke"' in frame))
gws = post("/api/gateways", {"action": "add", "url": "127.0.0.1:9", "name": "unreachable"})
checks.append(("gateway add + probe", gws.get("ok") is True))
post("/api/gateways", {"action": "remove", "name": "unreachable"})


class FakeMonitor(BaseHTTPRequestHandler):
    """Answers like rackmon.py: /v1/hello open, /v1/cluster behind a token."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/v1/hello":
            body = {"service": "rack-monitor", "version": "1.0.0", "schema": 1, "name": "ci-node",
                    "role": "head", "cluster": "ci", "peers": 0, "auth": "bearer"}
        elif self.path.startswith("/v1/cluster") and self.headers.get("Authorization") == "Bearer ci-token":
            body = {"service": "rack-monitor", "version": "1.0.0", "schema": 1, "cluster": "ci", "head": "ci-node",
                    "nodes": [{"schema": 1, "name": "ci-node", "role": "head", "ok": True, "gpus": [],
                               "engines": [{"kind": "vllm", "port": 8888, "ok": True, "gen_tps": 12.5,
                                            "prompt_tps": 0, "running": 1}]}]}
        else:
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# HTTPS: the packaged OpenSSL must use the system's certificates, not the build machine's Python's
# (this machine has that Python, so an HTTPS call here would pass either way: check where they come from)
tls = json.loads(get("/api/settings")[1]).get("tls") or {}
caf = str(tls.get("cafile") or "")
checks.append(("tls: system certificates", (tls.get("ca_certs") or 0) > 0 and "Python.framework" not in caf
               and "hostedtoolcache" not in caf.lower()))
print("tls:", json.dumps(tls))

mon = QuickHTTPServer(("127.0.0.1", 0), FakeMonitor)
threading.Thread(target=mon.serve_forever, daemon=True).start()
mport = mon.server_address[1]
try:
    post("/api/monitors", {"action": "add", "url": "127.0.0.1:%d" % mport, "token": "wrong"})
    refused = False
except urllib.error.HTTPError as e:
    refused = e.code == 422
checks.append(("monitor: wrong token refused", refused))
added = post("/api/monitors", {"action": "add", "url": "http://rack:ci-token@127.0.0.1:%d" % mport})
cluster = json.loads(get("/api/cluster?history=10")[1])
checks.append(("monitor: add + cluster", added.get("ok") is True and [n.get("name") for n in cluster.get("nodes", [])] == ["ci-node"]))
engine = json.loads(get("/api/engine")[1])
checks.append(("monitor: engine stats", engine.get("ok") is True and engine.get("rate") == 12.5))
post("/api/monitors", {"action": "remove", "name": added.get("name", "")})
mon.shutdown()

# Agents that persist: the store, the rules, the router, the dispatcher and the channels are
# modules a bundle can leave out, and their guides are files it can
info = json.loads(get("/api/agents/list")[1])
checks.append(("agents: rules and defaults", (info.get("defaults") or {}).get("outward") == "ask" and "spend" in (info.get("classes") or {})))
made = post("/api/agents/agent", {"action": "create", "agent": {"id": "smoke", "purpose": "Checks the bundle.", "rules": {"egress": ["example.com"]}}})
post("/api/agents/agent", {"action": "remember", "id": "smoke", "fact": "the bundle has its agents", "type": "project", "source": "ci"})
one = json.loads(get("/api/agents/agent?id=smoke")[1])
checks.append(("agents: an agent and its memory", (made.get("agent") or {}).get("id") == "smoke" and len(one.get("memory") or []) == 1
               and one["agent"]["rules"].get("egress") == ["example.com"]))
plan = json.loads(get("/api/agents/router")[1])
checks.append(("agents: the router answers", isinstance(plan.get("cards"), list) and "chat" in (plan.get("plans") or {})))
ch = json.loads(get("/api/channels")[1])
checks.append(("agents: channels, none connected", ch.get("telegram", {}).get("connected") is False and ch.get("mail", {}).get("accounts") == []))
asked = post("/api/agents/agent", {"action": "ask", "id": "smoke", "text": "are you there?"})
wake = {}
for _ in range(60):                       # no model in a fresh install: the wake is kept, with the reason
    wake = json.loads(get("/api/agents/wake?id=smoke&wake=%s" % asked.get("wake"))[1]).get("wake") or {}
    if wake.get("state") in ("parked", "error", "done"):
        break
    time.sleep(0.25)
checks.append(("agents: an ask with no model waits", wake.get("state") == "parked" and bool(wake.get("why"))))
post("/api/agents/agent", {"action": "delete", "id": "smoke"})
guides = [g.get("id") for g in json.loads(get("/api/help")[1]).get("guides", [])]
checks.append(("agents: their guides", all(g in guides for g in ("agents", "agent-rules", "agent-channels"))))

# Observe and Evals: the test sets are data a bundle can leave out, a pattern is tried by the app starting
# itself (--eval-match), and the three screens have their guides
ev = json.loads(get("/api/evals")[1])
sizes = {s.get("id"): s.get("n") for s in ev.get("sets", []) if s.get("builtin")}
checks.append(("evals: the two sets that ship", sizes == {"maths": 200, "python": 50}))
checks.append(("evals: a pattern is tried by the app", (ev.get("sandbox") or {}).get("patterns") is True))
one = json.loads(get("/api/evals/set?id=python")[1])
checks.append(("evals: a set's tests are read", len(one.get("items") or []) == 50 and bool(one["items"][0].get("test_chars"))))
hl = json.loads(get("/api/health")[1])
checks.append(("health: the rules and the sampler", sorted(hl.get("rules") or {}) == ["disk_high", "engine_down", "errors", "kv_full", "node_down", "waiting"]
               and hl.get("alerts", {}).get("firing") == []))
tr = json.loads(get("/api/traces/spans?limit=5")[1])
checks.append(("traces: the log is read as spans", isinstance(tr.get("spans"), list) and isinstance(tr.get("days"), list)))
checks.append(("observe and evals: their guides", all(g in guides for g in ("traces", "evals", "health"))))

# the app carries its own copy of dgx-serve, whole (rackcopy.info() is None for a copy with a file missing or changed)
ds = json.loads(get("/api/racks")[1]).get("dgx_serve") or {}
checks.append(("deploy: the app's own copy of dgx-serve is whole", bool(ds.get("version")) and len(ds.get("short") or "") == 7
               and (ds.get("files") or 0) > 50))

for name, ok in checks:
    print("%-36s %s" % (name, "ok" if ok else "FAIL"))
if not all(ok for _, ok in checks):
    print("servers:", json.dumps(servers))
    sys.exit(1)
print("all checks passed")
