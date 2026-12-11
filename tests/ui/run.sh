#!/usr/bin/env bash
# Browser tests: a real server on a temporary home, with the fake engine, a
# fake MCP server, a fake agents harness and a stand-in for Telegram, driven by Playwright.
#
#   npm install --no-save playwright-core && npx playwright install chromium
#   bash tests/ui/run.sh
set -u
cd "$(dirname "$0")/../.."
R="$(pwd)"
PY="${PYTHON:-python3}"
H="$(mktemp -d)"
ENGINE_PORT="${BB_UI_ENGINE_PORT:-18998}"
SERVER_PORT="${BB_UI_SERVER_PORT:-18797}"
TELEGRAM_PORT="${BB_UI_TELEGRAM_PORT:-18996}"
export BB_UI_BASE="http://127.0.0.1:$SERVER_PORT" BB_UI_ENGINE="http://127.0.0.1:$ENGINE_PORT"
export BB_UI_TELEGRAM="http://127.0.0.1:$TELEGRAM_PORT" BB_UI_HOMES="$H/homes"

cleanup() { kill $EPID $SPID $TPID 2>/dev/null; wait 2>/dev/null; rm -rf "$H"; }
trap cleanup EXIT

"$PY" tests/fakes/fake_engine.py --port "$ENGINE_PORT" > "$H/engine.log" 2>&1 &
EPID=$!
"$PY" tests/fakes/fake_telegram.py --port "$TELEGRAM_PORT" > "$H/telegram.log" 2>&1 &
TPID=$!
mkdir -p "$H/data"
"$PY" - "$H" "$R" "$ENGINE_PORT" "$SERVER_PORT" <<'PYEOF'
import json, os, sys
h, r, eport, sport = sys.argv[1:5]
src = open(os.path.join(r, "tests", "test_runs_api.py")).read()
harness = src.split("FAKE_HARNESS = r'''", 1)[1].split("'''", 1)[0]
open(os.path.join(h, "fake_harness.py"), "w").write(harness)
# Add a rack: test_racks.py's stand-in ssh and rack; its engine and monitor on dead ports,
# so pairing finds neither and this suite's own gateway is left as it is
src = open(os.path.join(r, "tests", "test_racks.py")).read()
fake = os.path.join(h, "rackfake")
os.makedirs(os.path.join(fake, "bin"))
os.makedirs(os.path.join(fake, "home"))
for name, var in (("ssh", "SSH"), ("rack", "RACK")):
    body = src.split(var + " = r'''", 1)[1].split("'''", 1)[0]
    path = os.path.join(fake, "bin", name)
    open(path, "w").write(body.replace("__F__", fake).replace("__EPORT__", "9").replace("__MPORT__", "9"))
    os.chmod(path, 0o755)
# dgx-serve on that machine is a copy, older than the copy this app carries (the Update button's journey)
sys.path.insert(0, r)
import hashlib, rackcopy
rack = open(os.path.join(fake, "bin", "rack")).read()
os.makedirs(os.path.join(h, "copy"))
open(os.path.join(h, "copy", "rack"), "w").write(rack)
listed = {"rack": {"mode": "755", "sha256": hashlib.sha256(rack.encode()).hexdigest(), "size": len(rack.encode())}}
for where, commit, when in ((os.path.join(fake, "bin"), "1" * 40, 1000), (os.path.join(h, "copy"), "2" * 40, 2000)):
    json.dump({"source": rackcopy.SOURCE, "commit": commit, "version": "1.0.0-test", "files": listed,
               "tree": rackcopy.tree_hash(listed), "commit_time": when},
              open(os.path.join(where, rackcopy.NAME), "w"), indent=1, sort_keys=True)
json.dump({"gateways": [{"name": "fake", "url": "http://127.0.0.1:%s/v1" % eport, "key": "", "enabled": True}],
           "monitors": [], "port": int(sport),
           "agents": {"enabled": True, "ssh": "", "dir": h, "python": sys.executable, "script": "fake_harness.py"},
           "mcp_servers": {"fake": {"command": sys.executable, "args": [os.path.join(r, "tests", "fakes", "fake_mcp.py")]}},
           "model_capabilities": {"fake-model": {"effort": ["low", "medium", "high"]}}},
          open(os.path.join(h, "config.json"), "w"))
PYEOF
BYTEBUNKER_LOCAL_RACK=off BYTEBUNKER_DGX_SERVE_COPY="$H/copy" PATH="$H/rackfake/bin:$PATH" BYTEBUNKER_DATA="$H/data" BYTEBUNKER_CONFIG="$H/config.json" \
  BYTEBUNKER_TELEGRAM_API="$BB_UI_TELEGRAM" BYTEBUNKER_POLL_CAP_S=1 BYTEBUNKER_HOMES="$BB_UI_HOMES" "$PY" -c "import sys; sys.path.insert(0, '$R'); import server; srv = server.serve('127.0.0.1', $SERVER_PORT); srv.serve_forever()" > "$H/server.log" 2>&1 &
SPID=$!
for i in $(seq 1 100); do [ -f "$H/data/instance.json" ] && curl -s -o /dev/null "$BB_UI_BASE/api/hello" && break; sleep 0.1; done
BB_UI_TOKEN="$("$PY" -c "import json, sys; print(json.load(open(sys.argv[1])).get('token') or '')" "$H/data/instance.json")"
export BB_UI_TOKEN
for i in $(seq 1 100); do curl -s -H "X-BB-Token: $BB_UI_TOKEN" "$BB_UI_BASE/api/tools" | grep -q fake__echo && break; sleep 0.1; done

rc=0
for t in journeys app agents parity traces evals health hidden fonts chat dialogs layout; do
  echo "== $t"
  NODE_OPTIONS="${NODE_OPTIONS:-} --require $R/tests/ui/_auth.js" node "tests/ui/$t.js" || { rc=1; echo "   (server log: $H/server.log)"; tail -20 "$H/server.log"; }
done
exit $rc
