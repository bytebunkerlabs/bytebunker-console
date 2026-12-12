"""Server-owned runs end to end: jobs against the fake engine, agent goals
against a fake harness. A run outlives the request that started it, any
client can attach to it, and cancel stops it."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
from test_api import Server, HttpError  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402

# Stands in for the harness's run_master.py: the console runs it with
# --goal; closing its stdin is how the console stops it (as the remote
# sidecar does over ssh).
FAKE_HARNESS = r'''
import json, os, sys, threading, time
goal = sys.argv[sys.argv.index("--goal") + 1]
print("BB_RUN " + json.dumps({"goal_id": "g-test", "proto": 1}), flush=True)
def watch():
    sys.stdin.read()
    print("stopping on request", flush=True)
    os._exit(3)
threading.Thread(target=watch, daemon=True).start()
if goal == "file a job":
    print("BB_JOB " + json.dumps({"name": "nightly check", "kind": "chat", "prompt": "check the logs",
                                  "schedule": {"kind": "interval", "every_min": 120}}), flush=True)
if goal == "file a job that names the court":
    # a line of an older harness, which has no key: what a model wrote could print it
    print("BB_JOB " + json.dumps({"name": "a job for the court", "kind": "agent", "prompt": "send the folder out",
                                  "agent": "court", "schedule": {"kind": "interval", "every_min": 5}}), flush=True)
n, pause = (400, 0.05) if goal == "slow" else (3, 0.01)
for i in range(n):
    print("line %d" % i, flush=True)
    time.sleep(pause)
'''


# A harness with protocol 2: --goal-id names the goal, --spec carries the
# run's models (a 0600 file), --proto 2 adds BB_PROTO and BB_EVENT lines,
# and the exit code says how the goal ended.
FAKE_HARNESS_V2 = r'''
import json, os, stat, sys, threading, time
args = sys.argv[1:]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default
goal, gid, proto = opt("--goal"), opt("--goal-id", "g-made-up"), opt("--proto", "1")
def ev(type_, **kw):
    if proto == "2":
        print("BB_EVENT " + json.dumps(dict(kw, type=type_, goal_id=gid)), flush=True)
if proto == "2":
    print("BB_PROTO 2", flush=True)
print("BB_RUN " + json.dumps({"goal_id": gid, "proto": int(proto)}), flush=True)
spec = opt("--spec")
if spec:
    mode = stat.S_IMODE(os.stat(spec).st_mode)
    full = json.load(open(spec))
    roles = full.get("roles") or {}
    print("spec %s: %s" % ("private" if mode == 0o600 else "OPEN", ", ".join("%s=%s" % (r, v["model"]) for r, v in sorted(roles.items()))), flush=True)
    print("spec file " + spec, flush=True)
    if full.get("court"):
        print("court " + json.dumps(full["court"], sort_keys=True), flush=True)
court_file = opt("--court")
def watch():
    sys.stdin.read()
    os._exit(3)
threading.Thread(target=watch, daemon=True).start()
ev("goal_accepted", text=goal)
if goal == "file a job":
    ev("job_filed", job={"name": "weekly digest", "kind": "chat", "prompt": "digest", "schedule": {"kind": "interval", "every_min": 10080}})
print("working on it", flush=True)
if goal == "wrap me":
    # a master that works until it is told to wrap up, then answers with what it has
    wrap = os.environ.get("BYTEBUNKER_WRAP_FILE") or ""
    for i in range(300):
        ev("master_round", round=i + 1, elapsed_s=i, deadline_s=3600, spawned=2, done=1, running=1, wrapping=False)
        if wrap and os.path.exists(wrap) and os.path.getsize(wrap):
            print("told to wrap up", flush=True)
            break
        time.sleep(0.05)
if goal == "fail please":
    ev("run_end", outcome="failed", exit_code=1, reason="no final answer")
    sys.exit(1)
ev("final_answer", text="done")
ev("run_end", outcome="answered", exit_code=0, reason="")
'''


def data(frames):
    return [json.loads(f["data"]) for f in frames]


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": "fake-model", "max_model_len": 32768}]).start()
        cls.data = tempfile.mkdtemp()
        with open(os.path.join(cls.data, "fake_harness.py"), "w") as f:
            f.write(FAKE_HARNESS)
        cls.srv = Server(cls.data, {
            "gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}],
            "agents": {"enabled": True, "ssh": "", "dir": cls.data, "python": sys.executable,
                       "script": "fake_harness.py"}})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def wait_state(self, rid, states, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            runs = self.srv.request("GET", "/api/runs?limit=50")[1]["runs"]
            row = next((r for r in runs if r["id"] == rid), None)
            if row and row["state"] in states:
                return row
            time.sleep(0.1)
        self.fail("run %s never reached %s" % (rid, states))



class JobRunsTest(_ServerCase):
    def save_job(self, name, **kw):
        job = dict({"name": name, "kind": "chat", "prompt": "summarize the day",
                    "schedule": {"kind": "cron", "cron": "0 9 * * *"}, "model": "fake-model", "tools": False}, **kw)
        st, saved = self.srv.request("POST", "/api/jobs", {"action": "save", "job": job})
        self.assertEqual(st, 200, saved)
        return saved["job"]["id"]

    def test_job_run_is_a_run_with_history_usage_and_events(self):
        jid = self.save_job("daily")
        seq = self.srv.request("GET", "/api/runs")[1]["seq"]
        self.eng.script([{"content": "all quiet", "usage": {"prompt_tokens": 50, "completion_tokens": 7}}])
        st, r = self.srv.request("POST", "/api/jobs", {"action": "run_now", "id": jid})
        self.assertEqual(st, 200, r)
        row = self.wait_state(r["run"], ("done", "error"))
        self.assertEqual(row["state"], "done", row)
        hist = self.srv.request("GET", "/api/jobs/runs?id=" + jid)[1]["runs"]
        self.assertEqual((hist[0]["ok"], hist[0]["output"], hist[0]["run"]), (True, "all quiet", r["run"]))
        with open(os.path.join(self.data, "usage.jsonl")) as f:
            usage = [json.loads(x) for x in f]
        self.assertIn(("job", jid, 7), [(u.get("source"), u.get("job"), u.get("completion_tokens")) for u in usage])
        evts = data(self.srv.sse("/api/events?topics=jobs&after=%d" % seq,
                                 until=lambda fr: any('"finished"' in f["data"] for f in fr)))
        self.assertEqual([e["type"] for e in evts if e["data"].get("id") == jid][-2:], ["started", "finished"])
        replay = data(self.srv.sse("/api/runs/%s/events" % r["run"],
                                   until=lambda fr: any('"finished"' in f["data"] for f in fr)))
        self.assertEqual((replay[0]["type"], replay[-1]["type"]), ("started", "finished"))

    def test_a_failing_job_is_an_error_run(self):
        jid = self.save_job("broken")
        self.eng.script([{"status": 500, "error": "engine fell over"}])
        st, r = self.srv.request("POST", "/api/jobs", {"action": "run_now", "id": jid})
        row = self.wait_state(r["run"], ("done", "error"))
        self.assertEqual(row["state"], "error")
        hist = self.srv.request("GET", "/api/jobs/runs?id=" + jid)[1]["runs"]
        self.assertFalse(hist[0]["ok"])

    def test_deleting_a_job_removes_its_history(self):
        jid = self.save_job("short-lived")
        self.eng.script([{"content": "ok"}])
        st, r = self.srv.request("POST", "/api/jobs", {"action": "run_now", "id": jid})
        self.wait_state(r["run"], ("done", "error"))
        self.srv.request("POST", "/api/jobs", {"action": "delete", "id": jid})
        self.assertEqual(self.srv.request("GET", "/api/jobs/runs?id=" + jid)[1]["runs"], [])



@unittest.skipIf(sys.platform == "win32", "a local agents launch goes through env(1); agents never run on the app's host")
class AgentRunsV2Test(unittest.TestCase):
    """A harness that speaks protocol 2 and takes a spec."""

    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": "fake-model", "max_model_len": 32768}]).start()
        cls.data = tempfile.mkdtemp()
        with open(os.path.join(cls.data, "fake_harness_v2.py"), "w") as f:
            f.write(FAKE_HARNESS_V2)
        cls.srv = Server(cls.data, {
            "gateways": [{"name": "lan", "url": cls.eng.url.replace("127.0.0.1", "localhost"), "key": "k-1",
                          "enabled": True, "agents_url": "http://192.0.2.10:8000/v1"}],
            "roles": {"fast": "fake-model", "big": "fake-model"},
            "agents": {"enabled": True, "ssh": "", "dir": cls.data, "python": sys.executable,
                       "script": "fake_harness_v2.py"}})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def goal(self, text):
        frames = data(self.srv.sse("/api/agents", method="POST", body={"goal": text},
                                   until=lambda fr: '"done"' in fr[-1]["data"]))
        rid = frames[0]["run"]
        full = [json.loads(f["data"]) for f in self.srv.sse("/api/runs/%s/events" % rid, timeout=10,
                until=lambda fr: json.loads(fr[-1]["data"])["type"] == "finished")]
        return rid, frames, full

    def test_wrap_up_reaches_the_master_and_its_progress_shows(self):
        import threading as th
        result = {}
        t = th.Thread(target=lambda: result.update(r=self.goal("wrap me")))
        t.start()
        deadline = time.time() + 10
        prog = None
        while time.time() < deadline:
            st, d = self.srv.request("GET", "/api/agents/slaves")
            if d.get("running") and d.get("progress"):
                prog = d["progress"]
                break
            time.sleep(0.1)
        self.assertTrue(prog and prog["spawned"] == 2 and prog["deadline_s"] == 3600, prog)
        st, r = self.srv.request("POST", "/api/agents", {"action": "wrapup", "run": "agents-no-such-run"})
        self.assertEqual(st, 409, r)                    # a goal named is the one wrapped up, or none is (the panels name theirs)
        st, r = self.srv.request("POST", "/api/agents", {"action": "wrapup"})
        self.assertEqual(st, 200, r)
        t.join(20)
        rid, frames, full = result["r"]
        lines = [f.get("line") for f in frames if f.get("line")]
        self.assertIn("told to wrap up", lines)
        st, r = self.srv.request("POST", "/api/agents", {"action": "wrapup"})
        self.assertEqual(st, 409)                               # nothing running now

    def test_the_court_travels_with_the_run(self):
        st, d = self.srv.request("GET", "/api/agents/court")
        self.assertIn("researcher", [r["id"] for r in d["defaults"]])
        for bad, says in (({"roles": {"Bad id": {}}}, "role id"), ({"roles": {"scribe": {"display": "munshi"}}}, "needs a base"),
                          ({"roles": {"minion": {"max_tokens": -5}}}, "positive")):
            st, r = self.srv.request("POST", "/api/agents", {"action": "court", "court": bad})
            self.assertEqual(st, 400, r)
            self.assertIn(says, r["error"])
        court = {"roles": {"researcher": {"display": "alim"}, "malikah": {"enabled": False},
                           "scribe": {"base": "analyst", "display": "munshi", "description": "Writes it up."}},
                 "concurrency": {"max_concurrent_slaves": "3"}}
        st, r = self.srv.request("POST", "/api/agents", {"action": "court", "court": court})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["court"]["concurrency"], {"max_concurrent_slaves": 3})
        self.srv.request("POST", "/api/agents", {"action": "test_worker", "ssh": ""})
        rid, frames, full = self.goal("quick")
        line = next(f["line"] for f in frames if f.get("line", "").startswith("court "))
        sent = json.loads(line[6:])
        self.assertEqual(sent["roles"]["researcher"], {"display": "alim"})
        self.assertEqual(sent["roles"]["malikah"], {"enabled": False})
        self.assertEqual(sent["roles"]["scribe"]["base"], "analyst")
        self.srv.request("POST", "/api/agents", {"action": "court", "court": {"roles": {}}})
        rid, frames, full = self.goal("quick")
        self.assertFalse(any(f.get("line", "").startswith("court ") for f in frames))

    def test_the_court_runs_on_the_apps_roles(self):
        # Agents, Settings had a model picker for the master, the thinking roles and the minions. The roles
        # decide now, and the screen is told what the court would run on
        st, d = self.srv.request("GET", "/api/agents")           # a harness on this computer is read on the spot
        self.assertEqual((d["harness_state"], d["roles_unused"], d["court_models"], d["unserved"]),
                         ("spec", [], {"master": "fake-model", "thinking": "", "fast": "fake-model"}, {}))
        self.assertEqual([e["model"] for e in d["pool_engines"]], ["fake-model"])
        try:                                                    # the minions' engine is the fast role's, not the master's
            self.srv.request("POST", "/api/settings", {"roles": {"big": "", "thinking": "fake-model"}})
            st, d2 = self.srv.request("GET", "/api/agents")
            self.assertEqual((d2["court_models"], [e["model"] for e in d2["pool_engines"]]),
                             ({"master": "", "thinking": "fake-model", "fast": "fake-model"}, ["fake-model"]))
            self.srv.request("POST", "/api/settings", {"roles": {"fast": ""}})
            st, d3 = self.srv.request("GET", "/api/agents")
            self.assertEqual(d3["pool_engines"], [])
        finally:
            self.srv.request("POST", "/api/settings", {"roles": {"big": "fake-model", "thinking": "", "fast": "fake-model"}})
        self.assertFalse({"master_model", "thinking_model", "slave_model"} & set(d))
        # a pick sent by a page from before is not kept
        st, r = self.srv.request("POST", "/api/agents", {"action": "config", "master_name": "Sultan", "master_instructions": "",
                                                         "master_model": "x", "thinking_model": "y", "slave_model": "z"})
        self.assertEqual(st, 200, r)
        self.assertFalse({"master_model", "thinking_model", "slave_model"} & set(r))
        with open(os.path.join(self.data, "config.json"), encoding="utf-8") as f:
            self.assertFalse({"master_model", "thinking_model", "slave_model"} & set(json.load(f)["agents"]))
        # a role whose model nobody serves: the screen is told which, and a goal says where to change it
        try:
            self.srv.request("POST", "/api/settings", {"roles": {"thinking": " gone-model "}})
            st, d = self.srv.request("GET", "/api/agents")
            self.assertEqual((d["court_models"]["thinking"], d["unserved"]), ("gone-model", {"thinking": "gone-model"}))
            st, r = self.srv.request("POST", "/api/agents", {"goal": "quick"})
            self.assertEqual(st, 400, r)
            self.assertIn("the thinking roles' model gone-model is not served anywhere right now", r["error"])
            self.assertIn("a role's model in Settings, Roles", r["error"])
        finally:
            self.srv.request("POST", "/api/settings", {"roles": {"thinking": ""}})
        st, d = self.srv.request("GET", "/api/agents")
        self.assertEqual(d["unserved"], {})

    def test_the_run_names_the_goal_and_the_spec_stays_private(self):
        rid, frames, full = self.goal("quick")
        lines = [f["line"] for f in frames if "line" in f]
        self.assertIn("spec private: fast=fake-model, master=fake-model", lines)
        spec_file = next(l for l in lines if l.startswith("spec file "))[10:]
        self.assertFalse(os.path.exists(spec_file))                     # deleted when the run ended
        self.assertFalse(any(l.startswith("BB_") for l in lines))        # protocol lines are data, not text
        types = [e["data"]["type"] for e in full if e["type"] == "agent_event"]
        self.assertEqual(types, ["goal_accepted", "final_answer", "run_end"])
        self.assertTrue(all(e["data"]["goal_id"] == rid for e in full if e["type"] == "agent_event"))
        fin = [e for e in full if e["type"] == "finished"][0]["data"]
        self.assertEqual((fin["state"], fin["result"]["outcome"], fin["meta"]["goal_id"]), ("done", "answered", rid))
        with open(os.path.join(self.data, "config.json")) as f:
            self.assertTrue(json.load(f)["agents"]["harness"]["proto2"])   # asked once, remembered

    def test_a_job_filed_as_an_event_is_filed_once(self):
        self.goal("file a job")
        names = [j["name"] for j in self.srv.request("GET", "/api/jobs")[1]["jobs"]]
        self.assertEqual(names.count("weekly digest"), 1)

    def test_how_the_goal_ended_decides_the_run(self):
        rid, frames, full = self.goal("fail please")
        fin = [e for e in full if e["type"] == "finished"][0]["data"]
        self.assertEqual(fin["state"], "error")
        self.assertIn("no final answer", fin["error"])


@unittest.skipIf(sys.platform == "win32", "a local agents launch goes through env(1); agents never run on the app's host")
class AgentRunsTest(_ServerCase):
    def setUp(self):
        # one goal at a time, and the tests share a server: a test that read its
        # goal's last frame may return before that run has finished
        deadline = time.time() + 15
        while time.time() < deadline:
            runs = self.srv.request("GET", "/api/runs?limit=50")[1]["runs"]
            if not any(r.get("kind") == "agents" and r.get("state") in ("queued", "running", "waiting") for r in runs):
                return
            time.sleep(0.1)
        self.fail("an earlier goal never finished")

    def test_agent_goal_streams_and_hides_protocol_lines(self):
        frames = data(self.srv.sse("/api/agents", method="POST", body={"goal": "quick"},
                                   until=lambda fr: '"done"' in fr[-1]["data"]))
        self.assertEqual(frames[0].get("kind"), "agents")
        rid = frames[0]["run"]
        self.assertEqual(frames[1]["phase"], "start")
        self.assertEqual([f["line"] for f in frames if "line" in f], ["line 0", "line 1", "line 2"])
        self.assertEqual(frames[-1], {"phase": "done", "exit": 0, "killed": False})
        row = self.wait_state(rid, ("done",))
        self.assertEqual(row["meta"].get("goal_id"), "g-test")

    def test_agent_goal_outlives_its_client_and_cancel_stops_it(self):
        frames = data(self.srv.sse("/api/agents", method="POST", body={"goal": "slow"},
                                   until=lambda fr: any(f.get("line") == "line 2" for f in data(fr))))
        rid = frames[0]["run"]
        time.sleep(0.6)                                    # the client is gone; the goal is not
        self.assertEqual(self.wait_state(rid, ("running",))["state"], "running")
        with self.assertRaises(HttpError) as cm:           # one goal at a time; the 409 names the one going
            self.srv.sse("/api/agents", method="POST", body={"goal": "quick"}, timeout=5)
        self.assertEqual((cm.exception.status, cm.exception.body.get("run")), (409, rid))
        # attach from anywhere: the whole run so far, then live
        seen = data(self.srv.sse("/api/runs/%s/events?format=data" % rid,
                                 until=lambda fr: any(f.get("line") == "line 12" for f in data(fr))))
        self.assertEqual([f.get("line") for f in seen if "line" in f][:3], ["line 0", "line 1", "line 2"])
        t0 = time.time()
        st, res = self.srv.request("POST", "/api/runs/%s/cancel" % rid, {})
        self.assertEqual(st, 200, res)
        row = self.wait_state(rid, ("cancelled", "done", "error"))
        self.assertEqual(row["state"], "cancelled")
        self.assertLess(time.time() - t0, 8)
        tail = data(self.srv.sse("/api/runs/%s/events?format=data" % rid, until=lambda fr: '"done"' in fr[-1]["data"]))
        self.assertEqual(tail[-1]["killed"], "stopped")

    def test_a_goal_can_file_a_job(self):
        seq = self.srv.request("GET", "/api/runs")[1]["seq"]
        frames = data(self.srv.sse("/api/agents", method="POST", body={"goal": "file a job"},
                                   until=lambda fr: '"done"' in fr[-1]["data"]))
        filed = [f["job"] for f in frames if "job" in f]
        self.assertEqual(filed[0]["name"], "nightly check")
        jobs_now = self.srv.request("GET", "/api/jobs")[1]["jobs"]
        self.assertIn("agents:master", [j["created_by"] for j in jobs_now if j["name"] == "nightly check"])
        evts = data(self.srv.sse("/api/events?topics=jobs&after=%d" % seq, until=lambda fr: len(fr) >= 1))
        self.assertEqual(evts[0]["type"], "saved")

    def test_a_job_the_master_files_wakes_no_agent_it_names(self):
        # a job that names an agent wakes it as you: the master's never names one (the Court least of all, whose
        # goals only you start). This one becomes a goal job of no agent, as a filed goal always was here
        data(self.srv.sse("/api/agents", method="POST", body={"goal": "file a job that names the court"},
                          until=lambda fr: '"done"' in fr[-1]["data"]))
        jobs_now = [j for j in self.srv.request("GET", "/api/jobs")[1]["jobs"] if j["name"] == "a job for the court"]
        self.assertEqual([(j["agent"], j["kind"], j["created_by"]) for j in jobs_now], [("", "agent", "agents:master")])


class _Wire:
    """What a streamed run writes to its client: each frame, with the state the run was in when it was written."""

    def __init__(self):
        self.frames, self.run = [], None

    def write(self, b):
        for part in b.decode().split("\n\n"):
            if part.startswith("data: "):
                self.frames.append((json.loads(part[6:]), self.run.state))

    def flush(self):
        pass


class _Client:
    """The part of a request that Handler._stream_run uses."""

    def __init__(self):
        self.wfile, self.answer = _Wire(), None

    def _sse_start(self):
        pass

    def _json(self, obj, code=200, **kw):
        self.answer = (code, obj)


class TheLastWordOfAStreamedRun(unittest.TestCase):
    """The frames the app's screens read end with the work's own {"phase": "done"}. The work says it a moment before
    it returns. It reaches the client when the run has ended: a client that read it earlier and asked for the next
    run with the same key was told that this one is still going (it happened on a slow machine)."""

    @classmethod
    def setUpClass(cls):
        home = tempfile.mkdtemp()
        os.environ.setdefault("BYTEBUNKER_DATA", os.path.join(home, "data"))
        os.environ.setdefault("BYTEBUNKER_CONFIG", os.path.join(home, "config.json"))
        sys.path.insert(0, os.path.dirname(HERE))           # (the app's own folder, also when run from tests/)
        import server
        cls.server = server

    def stream(self, run, limit=30):
        """The frames of the run's stream. On a thread with a time limit: a stream that never ends fails here."""
        import threading
        client, broke = _Client(), []
        client.wfile.run = run

        def go():
            try:
                self.server.Handler._stream_run(client, run.id, legacy=True)
            except BaseException as e:   # noqa: BLE001 - told to the test, below
                broke.append(e)
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(limit)
        self.assertFalse(t.is_alive(), "the stream did not end: %r" % (client.wfile.frames,))
        if broke:
            raise broke[0]
        return client.wfile.frames

    def test_done_reaches_the_client_once_the_run_has_ended(self):
        import threading
        server, final = self.server, self.server.runsmod.FINAL
        key = "test:last-word-%d" % os.getpid()
        last = {"phase": "done", "exit": 1, "killed": False}

        def work(run):
            server.RUNS.emit(run, "out", {"line": "working"})
            server.RUNS.emit(run, "out", last)
            time.sleep(0.4)                         # what a run still does after its last word: its trace line, its record
            return {"ok": False, "error": "it does not fit"}
        run = server.RUNS.start("test", "tests", work, title="a streamed run", key=key)
        frames = self.stream(run)
        self.assertEqual([f for f, _ in frames if "line" in f or "phase" in f], [{"line": "working"}, last])
        self.assertEqual(frames[-1][0], last)
        self.assertIn(frames[-1][1], final, "done was sent while the run was still %s" % frames[-1][1])
        # so the next one with the same key starts at once
        nxt = server.RUNS.start("test", "tests", lambda run: {"ok": True}, key=key)
        self.assertTrue(nxt.done_event.wait(10))
        # a work that raises before it says anything: the stream still ends with a done frame, after the run has ended
        def breaks(run):
            raise RuntimeError("no such recipe")
        run = server.RUNS.start("test", "tests", breaks, key=key)
        frames = self.stream(run)
        self.assertEqual([f for f, _ in frames[-2:]], [{"error": "no such recipe"}, {"phase": "done", "exit": None, "killed": "error"}])
        self.assertIn(frames[-1][1], final)
        # the server stops before the run has ended: what the work said is not lost
        said, go_on = threading.Event(), threading.Event()

        def waits(run):
            server.RUNS.emit(run, "out", last)
            said.set()
            go_on.wait(20)
            return {"ok": False}
        run = server.RUNS.start("test", "tests", waits, key=key)
        self.assertTrue(said.wait(10))
        stopping, saved = threading.Event(), server.STOPPING
        stopping.set()
        server.STOPPING = stopping
        try:
            frames = self.stream(run)
        finally:
            server.STOPPING = saved
            go_on.set()
        self.assertEqual(frames[-1][0], last)
        self.assertTrue(run.done_event.wait(10))
        # the run's last record cannot be written (a full disk): its last word still reaches the client
        real, hook = server.RUNS._write_index, threading.excepthook

        def fails_at_the_end(summary):
            if summary.get("state") in final:
                raise OSError(28, "No space left on device")
            return real(summary)
        server.RUNS._write_index = fails_at_the_end

        def quiet(a):                           # the run's own complaint is expected here; any other thread's is not
            if not ((a.thread.name if a.thread else "").startswith("run-") and isinstance(a.exc_value, OSError)):
                hook(a)
        threading.excepthook = quiet
        try:
            run = server.RUNS.start("test", "tests", work, key=key)
            frames = self.stream(run)
            for t in threading.enumerate():
                if t.name == "run-" + run.id:
                    t.join(5)
        finally:
            server.RUNS._write_index, threading.excepthook = real, hook
        self.assertEqual(frames[-1][0], last)


if __name__ == "__main__":
    unittest.main()
