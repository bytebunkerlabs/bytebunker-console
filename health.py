"""Health: what the Cluster screen shows, kept for a month, and alerts.

Once a minute the sampler writes what each machine and each engine behind
the rack monitors is doing to <data>/health/<day>.jsonl: one line a
machine, one line an engine. A day's file is zipped when the day ends and
removed after KEEP_DAYS.

    {"t": 1796200000, "k": "engine", "node": "spark-1", "id": "spark-1/vllm:8000", "models": ["glm"], "ok": true,
     "running": 1, "waiting": 0, "gen_tps": 31.2, "prompt_tps": 812.0, "kv": 41.5, "ttft": 0.8, "ttft95": 2.1,
     "itl": 31, "hit": 72.0}
    {"t": 1796200000, "k": "node", "node": "spark-1", "id": "spark-1", "ok": true, "gpu": 96, "mem": 81.2, "disk": 73.0}

Alerts are a short fixed list of rules, looked at with every sample. A rule
fires when what it watches has held for its time, and clears when it has
not held for two samples in a row. Each change is one line in
<data>/health/alerts.jsonl, goes in the audit log, and is announced on the
event bus so the app can show it.

    engine_down   a machine that serves a model has no engine that answers
    node_down     a machine stopped answering its monitor, or its monitor stopped answering
    waiting       requests wait in an engine's queue
    kv_full       an engine's context memory is nearly full
    disk_high     a disk is nearly full
    errors        model calls from this app are failing

The times and thresholds are DEFAULTS, changed in config "alerts". To be
told away from the app, give an agent a rack wake: the same monitors, and
it writes to you where it is connected.
"""
import contextlib
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
import zlib

from channels import rack as rackmod
from traces import day_lines

KEEP_DAYS = 30
SAMPLE_S = 60
POINTS = 180                 # points a chart is given, whatever the window
CLEAR_AFTER = 2              # samples in a row a rule must not hold before its alert clears
STALE_S = 2.5 * SAMPLE_S     # a look this long after the last one starts every count again: the app was closed or asleep
UNSEEN_KEEP = 86400          # how long an alert about a machine no monitor shows any more is kept before it is closed
RECENT = 200                 # alert lines the screen is given
ALERTS_KEPT = 2000           # alert lines the file is cut back to once it holds twice as many
WINDOWS = (3600, 86400, 7 * 86400, 30 * 86400)
DEFAULTS = {
    "engine_down": {"on": True, "minutes": 2},
    "node_down": {"on": True, "minutes": 2},
    "waiting": {"on": True, "minutes": 5},
    "kv_full": {"on": True, "minutes": 5, "pct": 95},
    "disk_high": {"on": True, "minutes": 0, "pct": 90},
    "errors": {"on": True, "minutes": 15, "count": 5, "pct": 30},
}
LIMITS = {"minutes": (0, 1440), "pct": (1, 100), "count": (1, 10000)}
ENGINE_FIELDS = (("running", "running"), ("waiting", "waiting"), ("gen_tps", "gen_tps"), ("prompt_tps", "prompt_tps"),
                 ("kv", "kv_pct"), ("ttft", "ttft_p50"), ("ttft95", "ttft_p95"), ("itl", "itl_ms"), ("hit", "prefix_hit_pct"))
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def rules_of(cfg):
    """The rules as they stand: DEFAULTS with what config "alerts" changes, every number kept inside its limits."""
    out = {}
    mine = cfg if isinstance(cfg, dict) else {}
    for name, d in DEFAULTS.items():
        r = dict(d)
        over = mine.get(name) if isinstance(mine.get(name), dict) else {}
        if isinstance(over.get("on"), bool):
            r["on"] = over["on"]
        for k in d:
            if k != "on" and isinstance(over.get(k), (int, float)) and not isinstance(over.get(k), bool) and math.isfinite(over[k]):
                lo, hi = LIMITS[k]
                r[k] = max(lo, min(hi, int(over[k])))
        if name == "errors":
            r["minutes"] = max(1, r["minutes"])        # how far back it looks: no time at all would see no call
        out[name] = r
    return out


def _num(v):
    """A number a monitor sent, or None: what is not a number, or is not finite, is not kept (it could not
    be sent on as JSON, and one such value would spoil every chart it is in)."""
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def node_name(raw):
    """A machine's name as a name. One that has no letter or digit a name may hold (one in another script, say)
    gets a label of its own, so two such machines stay two."""
    return rackmod.name_of(raw, "node") or "machine-" + hashlib.sha1(str(raw).encode("utf-8", "replace")).hexdigest()[:6]


def _node_lines(n, now):
    node = node_name(n["name"])
    mem = n.get("mem") if isinstance(n.get("mem"), dict) else {}
    utils = [g["util"] for g in _dicts(n.get("gpus")) if _real(g.get("util"))]
    disks = [100.0 * d["used"] / d["total"] for d in _dicts(n.get("disks")) if _real(d.get("total")) and d["total"] > 0 and _real(d.get("used"))]
    line = {"t": int(now), "k": "node", "node": node, "id": node, "ok": n.get("ok") is not False,
            "gpu": _num(max(utils)) if utils else None,
            "mem": _num(100.0 * mem["used"] / mem["total"]) if _real(mem.get("total")) and mem["total"] > 0 and _real(mem.get("used")) else None,
            "disk": _num(max(disks)) if disks else None}
    out = [{k: v for k, v in line.items() if v is not None}]
    for e in _dicts(n.get("engines")):
        if e.get("kind") == "openai":
            continue
        kind = re.sub(r"[^A-Za-z0-9._-]+", "", str(e.get("kind") or "engine"))[:24]
        eid = "%s/%s%s" % (node, kind, ":%d" % e["port"] if isinstance(e.get("port"), int) and not isinstance(e.get("port"), bool) else "")
        models = e.get("models") if isinstance(e.get("models"), list) else []
        line = {"t": int(now), "k": "engine", "node": node, "id": eid, "ok": e.get("ok", True) is not False,
                "models": [rackmod.name_of(m, "model") for m in models[:4] if isinstance(m, str)]}
        for mine, theirs in ENGINE_FIELDS:
            v = _num(e.get(theirs))
            if v is not None:
                line[mine] = v
        out.append(line)
    return out


def lines_of(cluster, now):
    """One sample: a line for every machine and every engine in the monitors' answer. A machine whose part
    of the answer makes no sense is left out; the others are still sampled."""
    out = []
    nodes = (cluster or {}).get("nodes") if isinstance(cluster, dict) else None
    for n in _dicts(nodes):
        if not n.get("name"):
            continue
        try:
            out.extend(_node_lines(n, now))
        except Exception:   # noqa: BLE001 - one machine's odd answer is its own
            continue
    return out


class Health:
    """deps: data (the app's data folder), cluster() -> the monitors' merged answer or None when there is no
    monitor, rows(day) -> the trace log's rows of a day, rules() -> config "alerts", publish(type, data),
    audit(action, target, ok, **detail), log(text)."""

    def __init__(self, deps):
        self.d = deps
        self.dir = os.path.join(deps.data, "health")
        self.alerts_path = os.path.join(self.dir, "alerts.jsonl")
        self.lock = threading.RLock()
        self.held = {}              # (rule, target) -> when what it watches was first seen holding
        self.absent = {}            # (rule, target) -> samples in a row it did not hold, while its alert fires
        self.unseen = {}            # (rule, target) -> since when the machine it is about has not been seen
        self.prev = None            # when the rules were last looked at
        self._tidying = threading.Lock()
        self.firing = {}            # (rule, target) -> the alert as it was written
        self.misses = {}            # node -> looks in a row with a recipe and no engine (the rack watcher's own count)
        self.down_monitors = {}
        self.day = None
        self.last = None            # when the last sample was taken
        self._load_firing()

    # ---- the sampler ----
    def tick(self, now=None):
        """Take one sample and look at the rules. Returns the seconds until the next (the ticker's contract)."""
        now = now if now is not None else time.time()
        cluster = self.d.cluster()
        cluster = cluster if isinstance(cluster, dict) else None
        lines = lines_of(cluster, now) if cluster else []
        if lines:
            self._append(lines, now)
        with self.lock:
            self.last = now
        self._look(cluster, lines, now)
        return SAMPLE_S

    def _append(self, lines, now):
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        os.makedirs(self.dir, exist_ok=True)
        with self.lock:
            with open(os.path.join(self.dir, day + ".jsonl"), "a", encoding="utf-8") as f:
                for line in lines:
                    f.write(json.dumps(line, separators=(",", ":")) + "\n")
            rolled, self.day = self.day != day, day
        if rolled:
            threading.Thread(target=self.tidy, args=(now,), daemon=True).start()

    def tidy(self, now=None):
        """Zip every day but today, and remove days older than KEEP_DAYS. One tidy at a time: two that
        zipped the same day at once would each find the other's file in the way (and on Windows could not
        remove the day they had both opened)."""
        with self._tidying:
            self._tidy(now if now is not None else time.time())

    def _tidy(self, now):
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        oldest = time.strftime("%Y-%m-%d", time.localtime(now - KEEP_DAYS * 86400))
        try:
            names = sorted(os.listdir(self.dir))
        except OSError:
            return
        self._trim_alerts()
        for name in names:
            day = name[:10]
            path = os.path.join(self.dir, name)
            if not _DAY.match(day) or not (name.endswith(".jsonl") or name.endswith(".jsonl.gz")):
                continue
            try:
                if day < oldest:
                    os.remove(path)
                elif name.endswith(".jsonl") and day < today:
                    tmp = path + ".gz.tmp"
                    if os.path.exists(path + ".gz"):
                        # the day has a zipped file already: the new one holds the whole day, a sample both
                        # hold once, so that nothing only the old one held is lost
                        with gzip.open(tmp, "wb") as g:
                            for line in day_lines(path, raw=True):
                                g.write(line if line.endswith(b"\n") else line + b"\n")
                    else:
                        with open(path, "rb") as f, gzip.open(tmp, "wb") as g:
                            shutil.copyfileobj(f, g)
                    os.replace(tmp, path + ".gz")           # whole, or not there: a reader never meets half a day
                    os.remove(path)
            except (OSError, EOFError, zlib.error):
                pass

    def _trim_alerts(self):
        """Keep the alerts file to ALERTS_KEPT lines: the newest, and the line of anything that still fires."""
        with self.lock:
            lines = self._history()
            if len(lines) <= ALERTS_KEPT * 2:
                return
            keep = lines[-ALERTS_KEPT:]
            have = {(a["rule"], a["target"], a.get("since")) for a in keep}
            first = [a for a in self.firing.values() if (a["rule"], a["target"], a.get("since")) not in have]
            tmp = self.alerts_path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    for a in first + keep:
                        f.write(json.dumps(a, ensure_ascii=False) + "\n")
                os.replace(tmp, self.alerts_path)
            except OSError:
                pass

    # ---- the rules ----
    def conditions(self, cluster, lines, now, rules):
        """What holds right now: ({(rule, target): {"text", "node"}}, the machines that are seen and answering).
        node is the machine an alert is about, when it is about one."""
        out, pic = {}, {}
        for n in _dicts((cluster or {}).get("nodes")):
            try:
                pic.update(rackmod.picture({"nodes": [n]}))       # one machine at a time: an odd one is only itself unseen
            except Exception:   # noqa: BLE001
                continue
        for m in _dicts((cluster or {}).get("monitors")):
            if m.get("ok") is False and m.get("enabled", True):
                name = rackmod.name_of(m.get("name") or "monitor", "rack")
                out[("node_down", "monitor " + name)] = {
                    "text": "The monitor %s does not answer, so what it watches is not seen." % name, "node": None}
        seen = set()
        for name, n in pic.items():
            node = node_name(name)
            if not n["ok"]:
                out[("node_down", node)] = {"text": "%s does not answer its monitor." % node, "node": node}
                continue
            seen.add(node)
            if n["recipe"] and not n["loading"] and not n["engine"]:
                model = rackmod.name_of(n["model"], "model") if n["model"] else ""
                out[("engine_down", node)] = {"text": "%s serves %s and no engine there answers." % (node, model or "a model"), "node": node}
            for mount, pct in n["disks"].items():
                if _real(pct) and pct >= rules["disk_high"]["pct"]:
                    where = rackmod.name_of(mount, "mount")
                    out[("disk_high", "%s %s" % (node, where))] = {"text": "A disk on %s is %d%% full (%s)." % (node, round(pct), where), "node": node}
        for line in lines:
            if line["k"] != "engine" or not line["ok"]:
                continue
            what = ", ".join(line.get("models") or []) or line["id"]
            if (line.get("waiting") or 0) > 0:
                out[("waiting", line["id"])] = {"text": "%d request%s wait for %s on %s." % (
                    line["waiting"], "" if line["waiting"] == 1 else "s", what, line["node"]), "node": line["node"]}
            if (line.get("kv") or 0) >= rules["kv_full"]["pct"]:
                out[("kv_full", line["id"])] = {"text": "The context memory of %s on %s is %d%% full: new requests wait, or push others out." % (
                    what, line["node"], round(line["kv"])), "node": line["node"]}
        r = rules["errors"]
        for model, (calls, failed) in self.failures(now, r["minutes"] * 60).items():
            if failed >= r["count"] and failed * 100 >= r["pct"] * calls:
                name = rackmod.name_of(model, "model")         # a name an engine gave: kept as a name
                out[("errors", name)] = {"text": "%d of %d calls to %s failed in the last %d minutes." % (failed, calls, name, r["minutes"]),
                                         "node": None}
        return out, seen

    def failures(self, now, window):
        """{model: (calls, failed)} over the last window seconds, from the trace log: a call you stopped is neither."""
        out = {}
        days = {time.strftime("%Y-%m-%d", time.localtime(t)) for t in (now, now - window)}
        for day in sorted(days):
            try:
                rows = self.d.rows(day)
            except Exception:   # noqa: BLE001 - the trace log's trouble is not the sampler's
                continue
            for r in rows:
                if r.get("kind") != "llm" or r.get("state") == "stopped" or not r.get("model") or not (now - window <= r["ts"] <= now):
                    continue
                calls, failed = out.get(r["model"], (0, 0))
                out[r["model"]] = (calls + 1, failed + (r.get("state") == "error"))
        return out

    def _look(self, cluster, lines, now):
        try:
            rules = rules_of(self.d.rules())
            holds, seen = self.conditions(cluster, lines, now, rules)
        except Exception as e:   # noqa: BLE001 - a monitor's odd answer must not stop the sampler
            self.d.log("health: the rules could not be looked at: %s" % e)
            return
        changes = []
        with self.lock:
            if self.prev is not None and now - self.prev > STALE_S:
                # the last look was long ago (the app was closed, the computer slept): what was seen then and now
                # is two looks, not something that held all the while. Counts start again; what fires stays.
                for key in [k for k in self.held if k not in self.firing]:
                    del self.held[key]
            self.prev = now
            for key, what in holds.items():
                rule = key[0]
                if not rules[rule]["on"]:
                    continue
                since = self.held.setdefault(key, now)
                self.absent.pop(key, None)
                self.unseen.pop(key, None)
                if key in self.firing:
                    self.firing[key]["text"] = what["text"]
                elif now - since >= (0 if rule == "errors" else rules[rule]["minutes"] * 60):
                    alert = {"t": round(now, 3), "rule": rule, "target": key[1], "state": "firing", "text": what["text"],
                             "since": round(since, 3), "node": what["node"]}
                    self.firing[key] = alert
                    changes.append(alert)
            for key in [k for k in self.held if k not in holds or not rules[k[0]]["on"]]:
                if key not in self.firing:
                    del self.held[key]
                    continue
                node, off = self.firing[key].get("node"), not rules[key[0]]["on"]
                if node and node not in seen and cluster is not None and not off:
                    # its machine is not seen just now (its monitor is away, or it stopped answering): what was
                    # true of it is not known to have ended. It stays, unless nothing has shown the machine for a day.
                    if now - self.unseen.setdefault(key, now) < UNSEEN_KEEP:
                        continue
                else:
                    self.unseen.pop(key, None)
                self.absent[key] = self.absent.get(key, 0) + 1
                if self.absent[key] >= CLEAR_AFTER or off:
                    was = self.firing.pop(key)
                    del self.held[key]
                    self.absent.pop(key, None)
                    self.unseen.pop(key, None)
                    changes.append({"t": round(now, 3), "rule": key[0], "target": key[1], "state": "resolved",
                                    "text": was["text"], "since": was["since"], "lasted": int(now - was["since"]), "node": was.get("node")})
        for a in changes:
            self._write(a)

    def _write(self, alert):
        os.makedirs(self.dir, exist_ok=True)
        with self.lock:
            with open(self.alerts_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(alert, ensure_ascii=False) + "\n")
        firing = alert["state"] == "firing"
        try:
            self.d.audit("health.alert" if firing else "health.resolved", alert["target"], not firing, rule=alert["rule"],
                         text=alert["text"], lasted=alert.get("lasted"))
            self.d.publish("alert" if firing else "resolved", {"rule": alert["rule"], "target": alert["target"], "text": alert["text"]})
        except Exception as e:   # noqa: BLE001 - the alert is written; telling of it is second
            self.d.log("health: an alert could not be announced: %s" % e)

    def _history(self, tail=None):
        """The alert lines, oldest first; with tail, only what the last tail bytes of the file hold."""
        out = []
        try:
            with open(self.alerts_path, "rb") as f:
                if tail:
                    f.seek(0, os.SEEK_END)
                    if f.tell() > tail:
                        f.seek(-tail, os.SEEK_END)
                        f.readline()                          # the rest of a line it landed in
                    else:
                        f.seek(0)
                for line in f:
                    try:
                        a = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(a, dict) and a.get("rule") in DEFAULTS and a.get("target"):
                        out.append(a)
        except OSError:
            pass
        return out

    def _load_firing(self):
        """After a restart, what was firing still is, until two samples say otherwise."""
        last = {}
        for a in self._history():
            last[(a["rule"], a["target"])] = a
        for key, a in last.items():
            if a.get("state") == "firing":
                self.firing[key] = a
                self.held[key] = a.get("since") or a["t"]

    def alerts(self):
        with self.lock:
            firing = sorted(self.firing.values(), key=lambda a: a["since"])
        return {"firing": firing, "recent": list(reversed(self._history(tail=RECENT * 600)[-RECENT:]))}

    # ---- reading ----
    def _files(self, t0, t1):
        days = []
        t = t0
        while True:
            days.append(time.strftime("%Y-%m-%d", time.localtime(t)))
            if t >= t1:
                break
            t = min(t + 86400, t1)
        out = []
        for day in dict.fromkeys(days + [time.strftime("%Y-%m-%d", time.localtime(t1))]):
            for ext in (".jsonl", ".jsonl.gz"):
                p = os.path.join(self.dir, day + ext)
                if os.path.exists(p):
                    out.append(p)
                    break
        return out

    def series(self, window=3600, now=None):
        """Every machine and engine over the last window seconds, as POINTS points each: a point is the mean of
        its samples, except what is watched for its worst (waiting, the context memory, the disk: the highest;
        ok: whether it answered every time). A point with no sample is None, so a gap shows as a gap."""
        now = now if now is not None else time.time()
        window = max(600, min(KEEP_DAYS * 86400, int(window)))
        t0 = now - window
        step = window / float(POINTS)
        peak = ("waiting", "kv", "disk", "ttft95")
        acc = {}
        for path in self._files(t0, now):
            try:
                # (a day that has its zipped file beside the plain one is read whole, a sample both hold once)
                with contextlib.closing(day_lines(path)) as f:
                    for raw in f:
                        try:
                            s = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(s, dict) or not _real(s.get("t")) or not (t0 <= s["t"] <= now) or s.get("k") not in ("node", "engine"):
                            continue
                        i = min(POINTS - 1, int((s["t"] - t0) / step))
                        a = acc.setdefault((s["k"], s.get("id")), {"node": s.get("node"), "models": s.get("models") or [], "b": {}, "all": {}})
                        if s.get("models"):
                            a["models"] = s["models"]
                        b = a["b"].setdefault(i, {})
                        for k, v in s.items():
                            if k == "ok":
                                b["ok"] = b.get("ok", True) and bool(v)
                            elif _real(v) and k != "t":
                                if k in peak:
                                    b[k] = max(b.get(k, v), v)
                                else:
                                    tot, n = b.get(k, (0.0, 0))
                                    b[k] = (tot + v, n + 1)
                                tot, n, top = a["all"].get(k, (0.0, 0, v))
                                a["all"][k] = (tot + v, n + 1, max(top, v))
            except (OSError, EOFError):
                continue
        out = {"engines": [], "nodes": [], "window": window, "from": round(t0, 1), "to": round(now, 1), "points": POINTS}
        for (kind, sid), a in sorted(acc.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
            keys = sorted({k for b in a["b"].values() for k in b})
            # a chart's point is many samples: the numbers beside it are of every sample, not of the points
            item = {"id": sid, "node": a["node"], "samples": len(a["b"]),
                    "stats": {k: {"mean": round(tot / n, 2), "max": top} for k, (tot, n, top) in a["all"].items()}}
            if kind == "engine":
                item["models"] = a["models"]
            for k in keys:
                col = []
                for i in range(POINTS):
                    v = a["b"].get(i, {}).get(k)
                    col.append(None if v is None else v if k == "ok" else round(v[0] / v[1], 2) if isinstance(v, tuple) else v)
                item[k] = col
            out["engines" if kind == "engine" else "nodes"].append(item)
        return out
