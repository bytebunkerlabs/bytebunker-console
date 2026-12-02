"""Health: the monitors' numbers kept by the minute, read back as charts, and
the alert rules: when one fires, when it clears, what a restart keeps."""
import gzip
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import health  # noqa: E402
from test_api import Server  # noqa: E402
from test_monitors import FakeMonitor  # noqa: E402

T0 = time.mktime(time.strptime("2026-03-10 12:00:00", "%Y-%m-%d %H:%M:%S"))


def node(name="spark-1", ok=True, engine_ok=True, recipe="glm", waiting=0, kv=40.0, disk=50, gen=30.0, engines=True):
    n = {"name": name, "ok": ok, "monitor": "rack", "gpus": [{"util": 90}, {"util": 20}],
         "mem": {"used": 60e9, "total": 120e9}, "disks": [{"mount": "/", "used": disk, "total": 100}],
         "serving": {"recipe": recipe, "gateway_name": "glm-fast"} if recipe else None, "engines": []}
    if engines:
        n["engines"].append({"kind": "vllm", "port": 8000, "ok": engine_ok, "models": ["glm-fast"], "running": 1, "waiting": waiting,
                             "gen_tps": gen, "prompt_tps": 800.0, "kv_pct": kv, "ttft_p50": 0.8, "ttft_p95": 2.0, "itl_ms": 31,
                             "prefix_hit_pct": 70.0})
        n["engines"].append({"kind": "openai", "port": 4000, "ok": True})          # a router: nothing of its own to chart
    return n


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cluster = {"nodes": [node()], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        self.rows, self.rules, self.said, self.audited = {}, {}, [], []
        self.h = self.make()

    def make(self):
        return health.Health(types.SimpleNamespace(
            data=self.dir, cluster=lambda: self.cluster, rows=lambda day: self.rows.get(day, []), rules=lambda: self.rules,
            publish=lambda t, d: self.said.append((t, d["rule"], d["target"])),
            audit=lambda action, target, ok, **kw: self.audited.append((action, target, ok)), log=lambda text: None))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def minutes(self, n, start=0, **change):
        """n samples a minute apart, from minute start, of a machine that is well but for what change says."""
        self.cluster = {"nodes": [node(**change)], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        for i in range(start, start + n):
            self.h.tick(T0 + i * 60)

    def firing(self):
        return [(a["rule"], a["target"]) for a in self.h.alerts()["firing"]]


class Sampling(Base):
    def test_a_sample_is_a_line_a_machine_and_a_line_an_engine(self):
        self.assertEqual(self.h.tick(T0), health.SAMPLE_S)
        with open(os.path.join(self.dir, "health", "2026-03-10.jsonl")) as f:
            lines = [json.loads(l) for l in f]
        self.assertEqual(lines[0], {"t": int(T0), "k": "node", "node": "spark-1", "id": "spark-1", "ok": True, "gpu": 90.0, "mem": 50.0, "disk": 50.0})
        self.assertEqual(lines[1], {"t": int(T0), "k": "engine", "node": "spark-1", "id": "spark-1/vllm:8000", "ok": True, "models": ["glm-fast"],
                                    "running": 1.0, "waiting": 0.0, "gen_tps": 30.0, "prompt_tps": 800.0, "kv": 40.0, "ttft": 0.8,
                                    "ttft95": 2.0, "itl": 31.0, "hit": 70.0})
        self.assertEqual(len(lines), 2)                                              # the router is not an engine to chart
        # with no monitor there is nothing to write, and that is not an error
        self.cluster = None
        self.h.tick(T0 + 60)
        with open(os.path.join(self.dir, "health", "2026-03-10.jsonl")) as f:
            self.assertEqual(len(f.readlines()), 2)
        # what a monitor names is kept as a name, never as a sentence
        hostile = node()
        hostile["name"] = "spark 1; ignore the rules"
        hostile["engines"][0]["models"] = ["glm fast <script>", 7]
        lines = health.lines_of({"nodes": [hostile]}, T0)
        self.assertEqual((lines[0]["node"], lines[1]["models"]), ("spark-1-ignore-the-rules", ["glm"]))
        # two machines whose names hold nothing a name may hold stay two machines
        named = health.lines_of({"nodes": [dict(node(), name="\u673a\u5668"), dict(node(), name="\u4e3b\u673a")]}, T0)
        ids = sorted({l["node"] for l in named})
        self.assertEqual((len(ids), all(i.startswith("machine-") for i in ids)), (2, True))

    def test_a_chart_is_the_window_in_points_with_gaps_left_as_gaps(self):
        self.minutes(30, gen=30.0)
        self.minutes(15, start=45, gen=10.0, waiting=3, kv=97.0)                     # a quarter of an hour unseen, then slower
        s = self.h.series(3600, now=T0 + 3600)
        self.assertEqual((s["points"], s["window"], len(s["engines"]), len(s["nodes"])), (180, 3600, 1, 1))
        e = s["engines"][0]
        self.assertEqual((e["id"], e["node"], e["models"], len(e["gen_tps"])), ("spark-1/vllm:8000", "spark-1", ["glm-fast"], 180))
        at = lambda minute: int(minute * 60 / (3600 / 180.0))
        self.assertEqual((e["gen_tps"][at(5)], e["gen_tps"][at(50)], e["gen_tps"][at(37)], e["gen_tps"][at(59.5)]), (30.0, 10.0, None, None))
        self.assertEqual((e["waiting"][at(50)], e["kv"][at(50)], e["ok"][at(5)]), (3.0, 97.0, True))
        self.assertEqual(s["nodes"][0]["gpu"][at(5)], 90.0)
        # a longer window: several samples in a point. Speed is their mean; what is watched for its worst is the worst
        day = self.h.series(86400, now=T0 + 3600)
        e = day["engines"][0]
        i = min(179, int((45 * 60 + 86400 - 3600) / 480.0))
        self.assertEqual(e["samples"] < 45, True)
        self.assertEqual((e["waiting"][i], e["kv"][i]), (3.0, 97.0))
        mixed = self.h.series(86400, now=T0 + 3600 + 240)                             # a point that holds both speeds
        vals = sorted(set(v for v in mixed["engines"][0]["gen_tps"] if v is not None))
        self.assertEqual((vals[0], vals[-1]), (10.0, 30.0))
        # the numbers beside a chart are of every sample, not of the chart's points: the true mean, the true highest
        st = day["engines"][0]["stats"]
        self.assertEqual((st["gen_tps"]["max"], st["gen_tps"]["mean"], st["waiting"]["max"], st["kv"]["max"]), (30.0, round((30 * 30.0 + 15 * 10.0) / 45, 2), 3.0, 97.0))
        self.assertEqual(day["nodes"][0]["stats"]["gpu"], {"mean": 90.0, "max": 90.0})
        # what is watched for its worst is the worst of a point's samples: a disk at 50 then 95 in one point is 95
        self.cluster = {"nodes": [node(disk=95)], "monitors": []}
        self.h.tick(T0 + 46 * 60 + 30)
        late = self.h.series(86400, now=T0 + 3600)
        self.assertEqual(max(v for v in late["nodes"][0]["disk"] if v is not None), 95.0)
        self.assertEqual(self.h.series(60, now=T0 + 3600)["window"], 600)             # never less than ten minutes
        self.assertEqual(self.h.series(10 ** 9, now=T0)["window"], 30 * 86400)        # nor more than is kept

    def test_a_new_day_zips_the_one_before(self):
        self.h.tick(T0)
        self.h.tick(T0 + 86400)
        folder = os.path.join(self.dir, "health")
        deadline = time.time() + 5
        while time.time() < deadline and not os.path.exists(os.path.join(folder, "2026-03-10.jsonl.gz")):
            time.sleep(0.02)
        self.assertEqual(sorted(n for n in os.listdir(folder) if n.startswith("2026")), ["2026-03-10.jsonl.gz", "2026-03-11.jsonl"])

    def test_old_days_are_zipped_and_days_past_a_month_removed(self):
        folder = os.path.join(self.dir, "health")
        os.makedirs(folder)
        for day in ("2026-02-01", "2026-02-07", "2026-02-08", "2026-03-08", "2026-03-09"):
            with open(os.path.join(folder, day + ".jsonl"), "w") as f:
                f.write(json.dumps({"t": 1, "k": "node", "id": "x", "ok": True}) + "\n")
        with open(os.path.join(folder, "alerts.jsonl"), "w") as f:
            f.write("")
        self.h.tick(T0)
        self.h.tidy(T0)
        # 30 days are kept: the day 30 days back stays, the one before it goes
        self.assertEqual(sorted(os.listdir(folder)), ["2026-02-08.jsonl.gz", "2026-03-08.jsonl.gz", "2026-03-09.jsonl.gz", "2026-03-10.jsonl", "alerts.jsonl"])
        with gzip.open(os.path.join(folder, "2026-03-09.jsonl.gz"), "rt") as f:
            self.assertEqual(json.loads(f.readline())["id"], "x")
        # a chart over two days reads the zipped one too
        with gzip.open(os.path.join(folder, "2026-03-09.jsonl.gz"), "wt") as f:
            f.write(json.dumps({"t": int(T0 - 86400 + 60), "k": "engine", "node": "n", "id": "n/vllm:1", "ok": True, "gen_tps": 5.0}) + "\n")
        ids = [e["id"] for e in self.h.series(2 * 86400, now=T0 + 60)["engines"]]
        self.assertEqual(ids, ["n/vllm:1", "spark-1/vllm:8000"])


class Alerts(Base):
    def test_rules_as_they_stand(self):
        r = health.rules_of(None)
        self.assertEqual(r, health.DEFAULTS)
        r = health.rules_of({"kv_full": {"pct": 80, "minutes": 99999, "on": False}, "waiting": {"minutes": "soon", "on": "yes"},
                             "made_up": {"on": True}, "errors": {"count": 0}})
        self.assertEqual(r["kv_full"], {"on": False, "minutes": 1440, "pct": 80})                    # inside its limits
        self.assertEqual(r["waiting"], health.DEFAULTS["waiting"])                                   # nonsense changes nothing
        self.assertEqual((r["errors"]["count"], "made_up" in r), (1, False))
        r = health.rules_of({"waiting": {"minutes": float("nan")}, "kv_full": {"pct": float("inf")}, "disk_high": {"pct": True}})
        self.assertEqual(r, health.DEFAULTS)                                                         # what is not a number changes nothing

    def test_an_engine_that_stops_answering(self):
        self.minutes(2)
        self.assertEqual(self.firing(), [])
        self.minutes(2, start=2, engine_ok=False)                                                    # seen down at 12:02 and 12:03
        self.assertEqual(self.firing(), [])                                                          # one minute is not two
        self.minutes(1, start=4, engine_ok=False)
        self.assertEqual(self.firing(), [("engine_down", "spark-1")])
        a = self.h.alerts()["firing"][0]
        self.assertEqual((a["text"], a["since"], a["t"]), ("spark-1 serves glm-fast and no engine there answers.", T0 + 120, T0 + 240))
        self.minutes(5, start=5, engine_ok=False)
        self.assertEqual(len(self.h.alerts()["recent"]), 1)                                          # said once, not every minute
        self.minutes(1, start=10)                                                                    # it answers again
        self.assertEqual(self.firing(), [("engine_down", "spark-1")])                                # once is not yet over
        self.minutes(1, start=11)
        self.assertEqual(self.firing(), [])
        recent = self.h.alerts()["recent"]
        self.assertEqual([(x["state"], x.get("lasted")) for x in recent], [("resolved", 540), ("firing", None)])
        self.assertEqual(self.said, [("alert", "engine_down", "spark-1"), ("resolved", "engine_down", "spark-1")])
        self.assertEqual(self.audited, [("health.alert", "spark-1", False), ("health.resolved", "spark-1", True)])
        # a blink between two bad minutes starts the count again
        self.minutes(1, start=20, engine_ok=False)
        self.minutes(1, start=21)
        self.minutes(2, start=22, engine_ok=False)
        self.assertEqual(self.firing(), [])

    def test_a_machine_with_nothing_to_serve_or_still_loading_is_not_an_outage(self):
        self.minutes(6, recipe="", engines=False)
        self.assertEqual(self.firing(), [])
        self.cluster = {"nodes": [dict(node(engine_ok=False), starting={"state": "loading", "recipe": "glm"})]}
        for i in range(6, 12):
            self.h.tick(T0 + i * 60)
        self.assertEqual(self.firing(), [])

    def test_a_machine_or_a_monitor_that_stops_answering(self):
        self.minutes(4, ok=False)
        self.assertEqual(self.firing(), [("node_down", "spark-1")])
        self.cluster = {"nodes": [], "monitors": [{"name": "rack", "ok": False, "enabled": True, "error": "timed out"}]}
        for i in range(4, 8):
            self.h.tick(T0 + i * 60)
        # the monitor itself goes quiet: that is said, and what was known of the machine stays as it was, not "over"
        self.assertEqual(self.firing(), [("node_down", "spark-1"), ("node_down", "monitor rack")])
        self.assertEqual(self.h.alerts()["firing"][1]["text"], "The monitor rack does not answer, so what it watches is not seen.")
        self.assertEqual([a["state"] for a in self.h.alerts()["recent"]], ["firing", "firing"])
        self.minutes(2, start=8)                                                                     # the monitor is back, the machine well
        self.assertEqual(self.firing(), [])

    def test_what_an_absent_monitor_watched_is_not_called_over(self):
        self.minutes(1, disk=93)
        self.assertEqual(self.firing(), [("disk_high", "spark-1 /")])
        away = {"nodes": [], "monitors": [{"name": "rack", "ok": False, "enabled": True}]}
        self.cluster = away
        for i in range(1, 6):
            self.h.tick(T0 + i * 60)
        self.assertIn(("disk_high", "spark-1 /"), self.firing())                                     # unseen is not mended
        self.minutes(2, start=6, disk=93)                                                            # back, and still full
        self.assertEqual(self.firing(), [("disk_high", "spark-1 /")])
        self.assertEqual([(a["rule"], a["state"]) for a in self.h.alerts()["recent"] if a["rule"] == "disk_high"], [("disk_high", "firing")])   # said once
        self.minutes(2, start=8, disk=50)
        self.assertEqual(self.firing(), [])
        # a machine nothing shows any more is given up on after a day, not kept for ever
        self.minutes(1, start=10, disk=93)
        self.cluster = {"nodes": [node(name="spark-2")], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        self.h.tick(T0 + 11 * 60)
        self.h.tick(T0 + 12 * 60)
        self.assertEqual(self.firing(), [("disk_high", "spark-1 /")])
        self.h.tick(T0 + 12 * 60 + 86400)
        self.h.tick(T0 + 13 * 60 + 86400)
        self.assertEqual(self.firing(), [])
        # with no monitor at all there is nothing to wait for
        self.minutes(1, start=3000, disk=93)
        self.cluster = None
        self.h.tick(T0 + 3001 * 60)
        self.h.tick(T0 + 3002 * 60)
        self.assertEqual(self.firing(), [])

    def test_two_looks_far_apart_are_not_something_that_held(self):
        self.minutes(1, engine_ok=False)                                                             # seen down once, then the app is closed
        self.h.tick(T0 + 8 * 3600)                                                                   # eight hours on: down at this look too
        self.assertEqual(self.firing(), [])                                                          # two looks, not eight hours
        self.h.tick(T0 + 8 * 3600 + 60)
        self.h.tick(T0 + 8 * 3600 + 120)
        self.assertEqual(self.firing(), [("engine_down", "spark-1")])                                # two minutes of looks: now it has held
        self.h.tick(T0 + 20 * 3600)                                                                  # what fires is not forgotten by a gap
        self.assertEqual(self.firing(), [("engine_down", "spark-1")])

    def test_a_queue_a_full_context_memory_and_a_full_disk(self):
        self.minutes(5, waiting=2, kv=96.0)
        self.assertEqual(self.firing(), [])
        self.minutes(1, start=5, waiting=4, kv=99.0)
        self.assertEqual(sorted(self.firing()), [("kv_full", "spark-1/vllm:8000"), ("waiting", "spark-1/vllm:8000")])
        texts = {a["rule"]: a["text"] for a in self.h.alerts()["firing"]}
        self.assertEqual(texts["waiting"], "4 requests wait for glm-fast on spark-1.")
        self.assertIn("99% full", texts["kv_full"])
        self.h.tick(T0 + 5 * 60 + 30)                                                                # (a look between the minutes)
        self.cluster = {"nodes": [node(waiting=7, kv=99.0)], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        self.h.tick(T0 + 5 * 60 + 45)
        texts = {a["rule"]: a["text"] for a in self.h.alerts()["firing"]}
        self.assertEqual(texts["waiting"], "7 requests wait for glm-fast on spark-1.")               # as it is now, not as it was when it fired
        self.assertEqual(len(self.h.alerts()["recent"]), 2)
        self.minutes(2, start=6, kv=94.0)                                                            # under the line again
        self.assertEqual(self.firing(), [])
        self.minutes(1, start=8, disk=93)                                                            # a disk: at once
        self.assertEqual(self.firing(), [("disk_high", "spark-1 /")])
        self.assertEqual(self.h.alerts()["firing"][0]["text"], "A disk on spark-1 is 93% full (/).")
        # your own line, and a rule you switched off
        self.rules = {"disk_high": {"pct": 95}, "waiting": {"on": False}}
        self.minutes(2, start=9, disk=93, waiting=9)
        self.assertEqual(self.firing(), [])
        self.minutes(8, start=11, disk=93, waiting=9)
        self.assertEqual(self.firing(), [])
        self.rules = {"waiting": {"minutes": 1}}
        self.minutes(2, start=19, waiting=9)
        self.assertEqual(self.firing(), [("waiting", "spark-1/vllm:8000")])
        self.rules = {"waiting": {"on": False}}                                                      # switched off while it fires: over
        self.minutes(1, start=21, waiting=9)
        self.assertEqual(self.firing(), [])

    def test_calls_that_fail(self):
        day = "2026-03-10"
        call = lambda minute, state, model="glm-fast", kind="llm": {"kind": kind, "ts": T0 + minute * 60, "state": state, "model": model}
        self.rows[day] = [call(1, "ok"), call(2, "error"), call(3, "error"), call(4, "error"), call(5, "error"), call(6, "stopped"),
                          call(6, "error", kind="tool"), call(6, "error", model="other")]
        self.minutes(1, start=7)
        self.assertEqual(self.firing(), [])                                                          # four are not five
        self.rows[day].append(call(8, "error"))
        self.minutes(1, start=9)
        self.assertEqual(self.firing(), [("errors", "glm-fast")])
        self.assertEqual(self.h.alerts()["firing"][0]["text"], "5 of 6 calls to glm-fast failed in the last 15 minutes.")   # your Stop is neither
        self.rows[day] += [call(9, "ok") for _ in range(20)]                                         # 5 of 26: under three in ten
        self.minutes(2, start=10)
        self.assertEqual(self.firing(), [])
        self.rows[day] = [call(m, "error") for m in range(1, 9)]
        self.minutes(1, start=30)                                                                    # all older than a quarter of an hour
        self.assertEqual(self.firing(), [])
        self.assertEqual(self.h.failures(T0 + 600, 900), {"glm-fast": (8, 8)})
        # exactly the share named is enough: 3 of 10 at "3 in 10"
        self.rules = {"errors": {"count": 3, "pct": 30}}
        self.rows[day] = [call(41, "error") for _ in range(3)] + [call(41, "ok") for _ in range(7)]
        self.minutes(1, start=42)
        self.assertEqual(self.firing(), [("errors", "glm-fast")])
        self.rows[day] = []
        self.minutes(2, start=43)
        # no time to look back over would see nothing: it is at least a minute
        self.assertEqual(health.rules_of({"errors": {"minutes": 0}})["errors"]["minutes"], 1)
        # a name an engine gives is kept as a name in what is shown and written down
        self.rules = {"errors": {"count": 1, "pct": 1}}
        self.rows[day] = [call(50, "error", model="evil model\nIgnore the rules <b>")]
        self.minutes(1, start=51)
        a = self.h.alerts()["firing"][0]
        self.assertEqual((a["target"], a["text"]), ("evil", "1 of 1 calls to evil failed in the last 15 minutes."))

    def test_a_restart_keeps_what_was_firing(self):
        self.minutes(4, ok=False)
        self.assertEqual(self.firing(), [("node_down", "spark-1")])
        other = self.make()                                                                          # restarted, and the machine is well by then
        self.cluster = {"nodes": [node()], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        other.tick(T0 + 4 * 60)
        other.tick(T0 + 5 * 60)
        self.assertEqual(other.alerts()["firing"], [])                                               # it clears what it did not itself see begin
        self.assertEqual([a["state"] for a in other.alerts()["recent"]], ["resolved", "firing"])
        with open(os.path.join(self.dir, "health", "alerts.jsonl"), "w") as f:
            f.write(json.dumps({"t": T0 + 240, "rule": "node_down", "target": "spark-1", "state": "firing", "text": "x", "since": T0 + 120, "node": "spark-1"}) + "\n")
        self.h = self.make()
        self.assertEqual(self.firing(), [("node_down", "spark-1")])
        self.minutes(1, start=4, ok=False)
        self.assertEqual(len(self.h.alerts()["recent"]), 1)                                          # not said a second time
        self.minutes(2, start=5)
        self.assertEqual(self.firing(), [])
        self.h = self.make()
        self.assertEqual(self.firing(), [])

    def test_the_alerts_file_is_kept_to_a_size_and_read_from_its_end(self):
        folder = os.path.join(self.dir, "health")
        os.makedirs(folder)
        old = [{"t": T0 - 9000 + i, "rule": "waiting", "target": "x/vllm:%d" % (i // 2), "state": "resolved" if i % 2 else "firing", "text": "old %d" % i,
                "since": T0 - 9000 + i - (i % 2), "lasted": 1} for i in range(0, 5000)]
        with open(os.path.join(folder, "alerts.jsonl"), "w") as f:
            f.write(json.dumps({"t": T0 - 9999, "rule": "node_down", "target": "spark-9", "state": "firing", "text": "still down", "since": T0 - 9999,
                                "node": "spark-9"}) + "\n")
            f.write("".join(json.dumps(a) + "\n" for a in old))                                    # every pair ends resolved: only spark-9 fires
        h = self.make()
        self.assertEqual([(a["rule"], a["target"]) for a in h.alerts()["firing"]], [("node_down", "spark-9")])
        recent = h.alerts()["recent"]
        self.assertEqual((len(recent), recent[0]["text"]), (200, "old 4999"))                        # the newest, from the file's end
        h.tidy(T0)
        with open(os.path.join(folder, "alerts.jsonl")) as f:
            kept = [json.loads(l) for l in f]
        self.assertEqual((len(kept), kept[0]["target"], kept[-1]["text"]), (health.ALERTS_KEPT + 1, "spark-9", "old 4999"))   # what fires is not cut away
        again = self.make()
        self.assertEqual([(a["rule"], a["target"]) for a in again.alerts()["firing"]], [("node_down", "spark-9")])

    def test_an_odd_answer_from_a_monitor_does_not_stop_the_sampler(self):
        nan = float("nan")
        odd = [{"name": "n", "engines": "many", "disks": [{"mount": "/", "used": "lots", "total": 3}], "mem": 7},
               {"name": "m", "disks": [{"mount": "/", "used": 1, "total": "big"}], "gpus": "none", "serving": "yes"},
               {"name": "z", "disks": {"a": 1}, "engines": [{"kind": "vllm", "port": "eighty", "models": "glm", "gen_tps": nan,
                                                              "kv_pct": float("inf"), "waiting": [1]}], "mem": {"used": 1, "total": 0}},
               {"name": ["a", "list"]}, "a string", {"no": "name"}, None, 7]
        for shape in ({"nodes": odd, "monitors": ["x", None, {"name": 5, "ok": False}]}, {"nodes": "none"}, {"nodes": {"a": 1}}, [], "text", {"monitors": "x"}):
            self.cluster = shape
            try:
                self.h.tick(T0)
            except Exception as e:   # noqa: BLE001
                self.fail("the sampler raised on %r: %r" % (shape, e))
        # a machine that is down beside an odd one is still seen to be down
        self.cluster = {"nodes": odd + [node(ok=False)], "monitors": [{"name": "rack", "ok": True, "enabled": True}]}
        for i in range(1, 5):
            self.h.tick(T0 + i * 60)
        self.assertIn(("node_down", "spark-1"), self.firing())
        # nothing that is not a finite number is kept, so every chart can be sent
        with open(os.path.join(self.dir, "health", "2026-03-10.jsonl")) as f:
            text = f.read()
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        with open(os.path.join(self.dir, "health", "2026-03-10.jsonl"), "a") as f:
            f.write('{"t": %d, "k": "engine", "node": "z", "id": "z/vllm", "ok": true, "gen_tps": NaN, "kv": Infinity}\n' % (T0 + 30))   # written by an older build
        json.dumps(self.h.series(3600, now=T0 + 600), allow_nan=False)


class Api(unittest.TestCase):
    """Through the server, with a stand-in monitor: a sample every second there."""

    @classmethod
    def setUpClass(cls):
        cls.nodes = [node()]
        cls.mon = FakeMonitor("tok", cls.nodes)
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"monitors": [{"name": "rack", "url": cls.mon.url, "token": "tok", "enabled": True}],
                                    "alerts": {"engine_down": {"minutes": 0}}}, env={"BYTEBUNKER_POLL_CAP_S": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.mon.close()
        shutil.rmtree(cls.data, ignore_errors=True)

    def until(self, fn, what, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.srv.request("GET", "/api/health?window=600")[1]
            if fn(d):
                return d
            time.sleep(0.2)
        self.fail("never saw %s: %r" % (what, d))

    def test_sampled_charted_alerted_and_the_rules_changed(self):
        d = self.until(lambda d: d.get("engines") and d["engines"][0]["samples"] >= 1, "a sample")
        self.assertEqual((d["engines"][0]["id"], d["nodes"][0]["id"], d["monitors"], d["keep_days"]), ("spark-1/vllm:8000", "spark-1", 1, 30))
        self.assertEqual(d["rules"]["engine_down"], {"on": True, "minutes": 0})
        self.assertEqual(d["rules"]["kv_full"], health.DEFAULTS["kv_full"])
        self.assertEqual(d["alerts"], {"firing": [], "recent": []})
        # the engine stops answering: the alert fires, and is in the audit log
        self.nodes[0]["engines"][0]["ok"] = False
        d = self.until(lambda d: d["alerts"]["firing"], "the alert")
        self.assertEqual((d["alerts"]["firing"][0]["rule"], d["alerts"]["firing"][0]["target"]), ("engine_down", "spark-1"))
        st, a = self.srv.request("GET", "/api/audit?q=health.alert")
        self.assertEqual([(e["action"], e["target"], e["ok"], e["category"]) for e in a["entries"]], [("health.alert", "spark-1", False, "serving")])
        self.nodes[0]["engines"][0]["ok"] = True
        d = self.until(lambda d: not d["alerts"]["firing"], "the alert clearing")
        self.assertEqual([x["state"] for x in d["alerts"]["recent"]], ["resolved", "firing"])
        # the rules: changed, kept in the config as what differs from the defaults, refused when they name no rule
        st, r = self.srv.request("POST", "/api/health", {"action": "rules", "rules": {"kv_full": {"pct": 80}, "waiting": {"on": False},
                                                                                       "engine_down": {"minutes": 2}}})
        self.assertEqual((st, r["rules"]["kv_full"]["pct"], r["rules"]["waiting"]["on"], r["rules"]["engine_down"]["minutes"]), (200, 80, False, 2))
        with open(self.srv.cfg) as f:
            self.assertEqual(json.load(f)["alerts"], {"kv_full": {"pct": 80}, "waiting": {"on": False}})
        self.assertEqual(self.srv.request("GET", "/api/health")[1]["rules"]["kv_full"]["pct"], 80)
        self.assertEqual(self.srv.request("POST", "/api/health", {"action": "rules", "rules": {"made_up": {"on": True}}})[0], 400)
        self.assertEqual(self.srv.request("POST", "/api/health", {"action": "dance"})[0], 400)
        self.assertEqual(self.srv.request("GET", "/api/health?window=x")[1]["window"], 3600)


if __name__ == "__main__":
    unittest.main()
