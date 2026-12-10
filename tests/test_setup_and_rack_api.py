"""The first-run setup and the rack routes beside it, through the server: what this computer serves is
stopped only when the request names it, a recipe that is not listed or does not fit is refused, a reset
waits for a run to end, the test after a deploy asks the model that was deployed, and rack fit or rack
new that takes too long says so. The rack is a stand-in script; the real one is never run."""
import http.client
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
sys.path.insert(0, os.path.join(HERE, ".."))
from fake_engine import FakeEngine  # noqa: E402
from test_api import Server  # noqa: E402

# What the routes ask of rack, answered from files in the test's folder. `up` refuses to start on top of
# another recipe without --replace, as rack does.
RACK = r'''#!/bin/sh
F=__F__
echo "$*" >> "$F/rack.log"
serving=""
[ -s "$F/serving" ] && serving=$(cat "$F/serving")
case "$1" in
  version) echo "rack 1.0.0-test" ;;
  platform) echo '{"schema":1,"platform":"mac","description":"Mac (test)","supported":true,"model_budget_mb":8192}' ;;
  recipes) cat "$F/recipes.json" ;;
  status)
    if [ -n "$serving" ]; then echo "serving"; echo "  $serving (org/$serving) with llamacpp under launchd on here, since now"
    else echo "containers"; echo "  nothing serving"; fi ;;
  monitor) echo "running" ;;
  up)
    [ -f "$F/up-sleep" ] && sleep "$(cat "$F/up-sleep")"
    if [ -n "$serving" ] && [ "$serving" != "$2" ] && [ "${3:-}" != "--replace" ]; then
      echo "$serving is already serving: rack down first, or rack up --replace" >&2; exit 1
    fi
    echo "$2" > "$F/serving"; echo "serving $2 here: healthy" ;;
  pair) printf '{"schema":1,"rack_version":"1.0.0-test","name":"here","platform":"mac","head":true,"hostname":"here","addresses":[],"engine":{"port":__EPORT__,"key":"ek","answering":true},"monitor":{"port":1,"token":"mt","running":false},"apps":[]}\n' ;;
  fit) [ -f "$F/slow" ] && exec sleep 60; echo '{"schema":1,"fits":true}' ;;
  new) [ -f "$F/slow" ] && exec sleep 60; echo "wrote $2" ;;
  *) echo "unknown command: $1" >&2; exit 1 ;;
esac
'''

RECIPES = {"schema": 1, "here": "mac", "budget_mb": 8192, "recipes": [
    {"name": "small", "layout": "v2", "location": "/r/small", "model": "org/small", "platforms": ["mac"],
     "variants": {"mac": {"file": "/r/small/mac.env", "engine": "llamacpp", "weights_gb": 0.001, "fits": True}}},
    {"name": "huge", "layout": "v2", "location": "/r/huge", "model": "org/huge", "platforms": ["mac"],
     "variants": {"mac": {"file": "/r/huge/mac.env", "engine": "llamacpp", "weights_gb": 400.0, "fits": False}}}]}


@unittest.skipIf(sys.platform == "win32", "the stand-in rack is POSIX shell")
class SetupAndRack(unittest.TestCase):
    def setUp(self):
        self.f = tempfile.mkdtemp()
        self.home, self.data = os.path.join(self.f, "home"), os.path.join(self.f, "data")
        os.makedirs(self.home)
        os.makedirs(self.data)
        self.eng = FakeEngine(models=[{"id": "served-model"}], api_key="ek").start()
        self.other = FakeEngine(models=[{"id": "other-model"}]).start()
        rack = os.path.join(self.f, "rack")
        with open(rack, "w") as f:
            f.write(RACK.replace("__F__", self.f).replace("__EPORT__", str(self.eng.port)))
        os.chmod(rack, os.stat(rack).st_mode | stat.S_IEXEC)
        with open(os.path.join(self.f, "recipes.json"), "w") as f:
            json.dump(RECIPES, f)
        # another gateway's model was the last one used: the usage ledger says so
        with open(os.path.join(self.data, "usage.jsonl"), "w") as f:
            f.write(json.dumps({"ts": int(time.time()), "model": "other-model", "gateway": "other"}) + "\n")
        self.srv = Server(self.data, {"gateways": [{"name": "other", "url": self.other.url, "key": "", "enabled": True}]},
                          env={"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "BYTEBUNKER_LOCAL_RACK": rack})

    def tearDown(self):
        self.srv.stop()
        self.eng.stop()
        self.other.stop()
        shutil.rmtree(self.f, ignore_errors=True)

    def serves(self, name):
        with open(os.path.join(self.f, "serving"), "w") as f:
            f.write(name)

    def asked(self):
        """What rack was asked to do that changes anything (not what it was asked to say)."""
        try:
            with open(os.path.join(self.f, "rack.log")) as f:
                return [l.strip() for l in f if l.split()[0] not in ("recipes", "status", "pair", "monitor", "version", "platform")]
        except OSError:
            return []

    def frames(self, path, body, timeout=60):
        fr = self.srv.sse(path, method="POST", body=body, timeout=timeout,
                          until=lambda fr: json.loads(fr[-1]["data"]).get("phase") == "done")
        return [json.loads(x["data"]) for x in fr]

    def setup(self, **body):
        fr = self.frames("/api/setup", dict({"action": "auto", "approved": True, "skip_eval": True}, **body))
        return fr[-1].get("exit"), " ".join(str(x.get("error") or "") for x in fr)

    def test_what_serves_here_is_stopped_only_when_the_request_names_it(self):
        self.serves("other-recipe")
        st, d = self.srv.request("GET", "/api/setup?wizard=1")
        w = d["wizard"]
        self.assertEqual((st, w["serving"]), (200, "other-recipe"))
        self.assertIn("disk_free_gb", w["here"])
        self.assertTrue(all("disk_ok" in r for r in w["recipes"]), w["recipes"])
        for replace in (None, "small", "something-else"):
            code, said = self.setup(recipe="small", **({} if replace is None else {"replace": replace}))
            self.assertEqual(code, 1)
            self.assertIn("other-recipe is serving on this computer now", said)
        self.assertEqual(self.asked(), [])
        code, said = self.setup(recipe="small", replace="other-recipe")
        self.assertEqual((code, self.asked()), (0, ["up small --replace"]), said)
        # it serves the chosen recipe now: asked for again, rack up is not run again
        self.srv.request("POST", "/api/setup", {"action": "reset"})
        code, said = self.setup(recipe="small")
        self.assertEqual((code, self.asked()), (0, ["up small --replace"]), said)

    def test_nothing_serving_is_served_without_replace_and_a_recipe_that_does_not_fit_is_refused(self):
        for name, why in (("huge", "does not fit this computer's memory"), ("not-listed", "is not one of the recipes")):
            code, said = self.setup(recipe=name)
            self.assertEqual(code, 1, name)
            self.assertIn(why, said)
        self.assertEqual(self.asked(), [])
        code, said = self.setup(recipe="small")
        self.assertEqual((code, self.asked()), (0, ["up small"]), said)

    def test_a_reset_waits_for_the_run_to_end(self):
        with open(os.path.join(self.f, "up-sleep"), "w") as f:
            f.write("3")
        done = []
        t = threading.Thread(target=lambda: done.append(self.setup(recipe="small")), daemon=True)
        t.start()
        deadline = time.time() + 20
        while time.time() < deadline and not self.asked():
            time.sleep(0.05)
        st, r = self.srv.request("POST", "/api/setup", {"action": "reset"})
        self.assertEqual(st, 409, r)
        self.assertTrue(r["run"].startswith("setup-"), r)
        self.assertEqual(self.srv.request("GET", "/api/setup")[1]["wizard"]["state"], "running")
        t.join(30)
        self.assertEqual(done[0][0], 0, done)
        st, r = self.srv.request("POST", "/api/setup", {"action": "reset"})
        self.assertEqual((st, r["wizard"]["state"]), (200, "idle"))

    def test_the_test_after_a_deploy_asks_the_model_that_was_deployed(self):
        self.assertEqual(self.srv.request("GET", "/api/models")[1]["last_used"], "other-model")
        fr = self.frames("/api/rack", {"action": "up", "recipe": "small", "rack": "local", "smoke_eval": True})
        self.assertEqual(fr[-1]["exit"], 0, fr)
        smoke = next(x["smoke_eval"] for x in fr if x.get("smoke_eval"))
        self.assertEqual(smoke["model"], "served-model")
        deadline = time.time() + 60
        while time.time() < deadline:
            rec = self.srv.request("GET", "/api/evals/run?id=" + smoke["id"])[1]["run"]
            if rec.get("state") not in ("running", "queued"):
                break
            time.sleep(0.2)
        chats = lambda eng: sum(1 for q in eng.requests if q["path"].endswith("/chat/completions"))
        self.assertEqual((rec["model"], rec["source"], chats(self.eng), chats(self.other)), ("served-model", "deploy-smoke", 10, 0))

    def test_rack_fit_and_rack_new_that_take_too_long_say_so(self):
        """Half a minute: the two limits (35 s and 25 s) are waited out, side by side."""
        open(os.path.join(self.f, "slow"), "w").close()
        got = {}

        def ask(name, body):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=90)
            c.request("POST", "/api/rack", body=json.dumps(dict(body, rack="local")),
                      headers={"Host": "127.0.0.1:%d" % self.srv.port, "X-BB-Token": self.srv.token, "Content-Type": "application/json"})
            r = c.getresponse()
            got[name] = (r.status, json.loads(r.read() or b"null"))
            c.close()
        threads = [threading.Thread(target=ask, args=(name, body), daemon=True) for name, body in (
            ("fit", {"action": "fit", "ref": "org/slow"}), ("new", {"action": "new", "recipe": "mine", "hf": "org/slow"}))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(80)
        self.assertEqual((got["fit"][0], got["new"][0]), (504, 504), got)
        self.assertIn("rack fit org/slow did not answer in 35 s", got["fit"][1]["error"])
        self.assertIn("rack new mine did not answer in 25 s", got["new"][1]["error"])
        for name in ("fit", "new"):
            self.assertNotIn("please report", got[name][1]["error"])


if __name__ == "__main__":
    unittest.main()
