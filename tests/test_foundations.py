"""events.py, runs.py, sessions.py: the phase-1 foundations."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import events  # noqa: E402
import runs  # noqa: E402
import sessions  # noqa: E402


class Bus(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.bus = events.EventBus(runs_dir=os.path.join(self.dir, "runs"), ring=5)

    def test_order_filter_gap_and_run_replay(self):
        for i in range(3):
            self.bus.publish("sessions", "updated", {"i": i})
        self.bus.publish("runs", "line", {"text": "a"}, run="r1")
        out, gap = self.bus.since(0)
        self.assertEqual([e["seq"] for e in out], [1, 2, 3, 4])
        self.assertFalse(gap)
        out, _ = self.bus.since(0, topics={"runs"})
        self.assertEqual([e["data"] for e in out], [{"text": "a"}])
        for i in range(5):
            self.bus.publish("runs", "line", {"text": str(i)}, run="r1")
        out, gap = self.bus.since(1)
        self.assertTrue(gap, "events 2..4 left the ring: the client must reload")
        # the run's own file keeps everything, beyond the ring
        self.assertEqual(len(self.bus.run_events("r1")), 6)
        self.assertEqual(len(self.bus.run_events("r1", after=4)), 5)   # seqs 5..9
        frame = events.sse_frame(out[-1]).decode()
        self.assertTrue(frame.startswith("id: %d\nevent: runs\n" % out[-1]["seq"]))
        # a browser reconnecting after a server restart sends a Last-Event-ID ahead of self.seq
        _, restart_gap, head = self.bus.scan(9999)
        self.assertTrue(restart_gap)
        self.assertEqual(head, self.bus.seq)

    def test_wait_wakes_on_publish(self):
        seq = self.bus.seq
        threading.Timer(0.2, lambda: self.bus.publish("system", "tick")).start()
        t0 = time.time()
        self.assertTrue(self.bus.wait(seq, 5))
        self.assertLess(time.time() - t0, 3)
        self.assertFalse(self.bus.wait(self.bus.seq, 0.1))


class Runs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.bus = events.EventBus(runs_dir=os.path.join(self.dir, "runs"))
        self.reg = runs.RunRegistry(self.bus, os.path.join(self.dir, "runs", "index.jsonl"))

    def test_done_error_cancel(self):
        def ok(run):
            self.reg.emit(run, "line", {"text": "working"})
            return {"answer": 42}
        r = self.reg.start("agents", "cli", ok, title="t")
        self.assertTrue(r.done_event.wait(5))
        self.assertEqual((r.state, r.result), ("done", {"answer": 42}))
        types = [e["type"] for e in self.bus.run_events(r.id)]
        self.assertEqual(types, ["started", "line", "finished"])

        def boom(run):
            raise RuntimeError("engine down")
        r2 = self.reg.start("job", "job", boom)
        r2.done_event.wait(5)
        self.assertEqual((r2.state, r2.error), ("error", "engine down"))

        def slow(run):
            while not run.cancel_event.wait(0.05):
                pass
            return None
        r3 = self.reg.start("deploy", "app", slow)
        time.sleep(0.1)
        self.assertEqual(self.reg.active(), [r3])
        self.assertTrue(self.reg.cancel(r3.id))
        r3.done_event.wait(5)
        self.assertEqual(r3.state, "cancelled")
        self.assertFalse(self.reg.cancel(r3.id))
        hist = self.reg.history()
        self.assertEqual({h["id"]: h["state"] for h in hist},
                         {r.id: "done", r2.id: "error", r3.id: "cancelled"})

    def test_a_run_whose_record_cannot_be_written_has_still_ended(self):
        """A full disk, a locked file: the run's last record is not written. Those who wait for its end are told
        all the same (a stream that held the run's last word for that moment would never send it), the next run
        with its key starts, and the failure is not hidden."""
        real, seen, saved = self.reg._write_index, [], threading.excepthook

        def fails_at_the_end(summary):
            if summary.get("state") in runs.FINAL:
                raise OSError(28, "No space left on device")
            return real(summary)
        self.reg._write_index = fails_at_the_end

        def hook(a):                            # the run's own complaint is expected here; any other thread's is not
            if (a.thread.name if a.thread else "").startswith("run-") and isinstance(a.exc_value, OSError):
                seen.append(a.exc_value)
            else:
                saved(a)
        threading.excepthook = hook
        try:
            r = self.reg.start("deploy", "app", lambda run: {"ok": True}, key="one-at-a-time")
            self.assertTrue(r.done_event.wait(5), "nobody was told that the run had ended")
            for t in threading.enumerate():
                if t.name == "run-" + r.id:
                    t.join(5)
        finally:
            threading.excepthook = saved
            self.reg._write_index = real
        self.assertEqual(r.state, "done")
        self.assertEqual([e["type"] for e in self.bus.run_events(r.id)][-1], "finished")
        self.assertEqual([type(e) for e in seen], [OSError])
        r2 = self.reg.start("deploy", "app", lambda run: {"ok": True}, key="one-at-a-time")
        self.assertTrue(r2.done_event.wait(5))

    def test_a_restart_marks_unfinished_runs_interrupted(self):
        gate = threading.Event()
        r = self.reg.start("agents", "app", lambda run: gate.wait(5))
        time.sleep(0.1)
        # a new registry on the same files = the server restarted mid-run
        bus2 = events.EventBus(runs_dir=os.path.join(self.dir, "runs"))
        reg2 = runs.RunRegistry(bus2, os.path.join(self.dir, "runs", "index.jsonl"))
        self.assertEqual({h["id"]: h["state"] for h in reg2.history()}[r.id], "interrupted")
        gate.set()


class Sessions(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def store(self, legacy=None):
        return sessions.SessionStore(os.path.join(self.dir, "sessions"), legacy)

    def test_put_get_list_append_patch_delete(self):
        st = self.store()
        st.put({"id": "s1", "title": "first", "model": "m", "messages": [{"role": "user", "content": "hi"}],
                "updated": 100})
        st.put({"id": "s2", "title": "second", "messages": [], "updated": 200})
        self.assertEqual([r["id"] for r in st.list()], ["s2", "s1"])
        self.assertEqual(st.list()[1]["turns"], 1)
        st.append("s1", "msg", message={"role": "assistant", "content": "hello"})
        st.append("s1", "patch", index=0, message={"role": "user", "content": "hi!"})
        st.append("s1", "meta", title="renamed", source="cli", cwd="/tmp/x")
        s1 = st.get("s1")
        self.assertEqual([m["content"] for m in s1["messages"]], ["hi!", "hello"])
        self.assertEqual((s1["title"], s1["source"], s1["cwd"]), ("renamed", "cli", "/tmp/x"))
        self.assertEqual(st.list()[0]["id"], "s1")           # most recently updated first
        gone = st.delete("s1")
        self.assertEqual(gone["title"], "renamed")
        self.assertIsNone(st.get("s1"))
        self.assertEqual([r["id"] for r in st.list()], ["s2"])
        with self.assertRaises(ValueError):
            st.put({"id": "../escape"})

    def test_a_name_given_outlives_later_saves(self):
        st = self.store()
        st.put({"id": "s1", "title": "what is 2+2", "messages": [], "updated": 100})
        st.append("s1", "meta", name="Arithmetic")
        self.assertEqual((st.list()[0]["title"], st.list()[0]["named"]), ("Arithmetic", True))
        st.put({"id": "s1", "title": "what is 2+2", "messages": [{"role": "user", "content": "what is 2+2"}]})
        self.assertEqual(st.list()[0]["title"], "Arithmetic")         # a client's save keeps the name
        st.append("s1", "meta", name=None)
        self.assertEqual((st.list()[0]["title"], st.list()[0]["named"]), ("what is 2+2", False))

    def test_a_snapshot_supersedes_and_a_torn_line_is_ignored(self):
        st = self.store()
        st.append("s", "msg", message={"role": "user", "content": "a"})
        st.put({"id": "s", "messages": [{"role": "user", "content": "b"}]})
        with open(os.path.join(self.dir, "sessions", "s.jsonl")) as f:
            self.assertEqual(len(f.readlines()), 1)           # the file was rewritten
        with open(os.path.join(self.dir, "sessions", "s.jsonl"), "a") as f:
            f.write('{"type": "msg", "message": {"role": "assi')  # a crash mid-write
        self.assertEqual([m["content"] for m in st.get("s")["messages"]], ["b"])

    def test_index_rebuilds_when_lost(self):
        st = self.store()
        st.put({"id": "a", "messages": []})
        os.remove(os.path.join(self.dir, "sessions", "index.json"))
        self.assertEqual([r["id"] for r in self.store().list()], ["a"])

    def test_migration_from_the_single_file(self):
        legacy = os.path.join(self.dir, "sessions.json")
        old = [{"id": "new", "title": "n", "updated": 300, "messages": [{"role": "user", "content": "x"}]},
               {"id": "old", "title": "o", "updated": 100, "messages": []}]
        with open(legacy, "w") as f:
            json.dump(old, f)
        st = self.store(legacy)
        self.assertEqual(st.migrated, 2)
        self.assertEqual([r["id"] for r in st.list()], ["new", "old"])
        self.assertEqual(st.get("new")["messages"], old[0]["messages"])
        self.assertFalse(os.path.exists(legacy))
        self.assertTrue(any(n.startswith("sessions.json.migrated-") for n in os.listdir(self.dir)))
        self.assertEqual(self.store(legacy).migrated, 0)        # once only

    def test_huge_tool_output_is_capped_in_storage(self):
        st = self.store()
        big = "x" * 1000000
        st.put({"id": "t", "messages": [{"role": "bot", "toolUse": [{"name": "fs__read", "args": "{}", "result": big}]}]})
        r = st.get("t")["messages"][0]["toolUse"][0]["result"]
        self.assertLess(len(r), 70000)
        self.assertIn("1000000 characters in total", r)
        self.assertLess(os.path.getsize(os.path.join(self.dir, "sessions", "t.jsonl")), 80000)

    def test_parallel_writes_to_different_sessions(self):
        st = self.store()

        def writer(k):
            for j in range(20):
                st.append("s%d" % k, "msg", message={"role": "user", "content": "%d" % j})
        ts = [threading.Thread(target=writer, args=(k,)) for k in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(st.list()), 8)
        for k in range(8):
            self.assertEqual(len(st.get("s%d" % k)["messages"]), 20)

    def test_delete_holds_session_lock_across_index_update(self):
        st = self.store()
        for k in range(30):
            sid = "race-%d" % k
            st.append(sid, "msg", message={"role": "user", "content": "hi"})
            t1 = threading.Thread(target=lambda s=sid: st.append(s, "msg", message={"role": "bot", "content": "yo"}))
            t2 = threading.Thread(target=lambda s=sid: st.delete(s))
            t1.start()
            t2.start()
            t1.join()
            t2.join()
            # if the file was removed by delete, the session must never linger in index.json
            exists = os.path.exists(os.path.join(self.dir, "sessions", sid + ".jsonl"))
            in_idx = any(r["id"] == sid for r in st.list())
            self.assertEqual(exists, in_idx)


class ConcurrencyAndRolloverTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_approvals_first_writer_wins_against_timeout(self):
        import approvals
        ap = approvals.Approvals()
        run = type("R", (), {"id": "run-1", "cancelled": False})()
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("d", ap.ask(run, "fs__write", {}, wait_s=0.35)))
        t.start()
        deadline = time.time() + 2
        while not ap.list() and time.time() < deadline:
            time.sleep(0.01)
        aid = ap.list()[0]["id"]
        view = ap.answer(aid, "allow")
        t.join(2)
        self.assertEqual(view["decision"], "allow")
        self.assertEqual(out["d"], "allow")

    def test_run_registry_recovers_past_torn_index_line(self):
        import events
        import runs
        idx = os.path.join(self.dir, "runs", "index.jsonl")
        os.makedirs(os.path.dirname(idx), exist_ok=True)
        with open(idx, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "chat-1", "kind": "chat", "state": "running", "started": 1.0}) + "\n")
            f.write('{"id": "torn-line", "state": ')     # simulated crash mid-line
            f.write("\n")
            f.write(json.dumps({"id": "chat-2", "kind": "chat", "state": "done", "started": 2.0, "ended": 3.0}) + "\n")
        reg = runs.RunRegistry(events.EventBus(), index_path=idx)
        hist = {r["id"]: r["state"] for r in reg.history()}
        self.assertEqual(hist.get("chat-1"), "interrupted")
        self.assertEqual(hist.get("chat-2"), "done")

    def test_a_record_appended_after_a_torn_last_line_survives(self):
        import events
        import runs
        idx = os.path.join(self.dir, "runs", "index.jsonl")
        os.makedirs(os.path.dirname(idx), exist_ok=True)
        with open(idx, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "chat-1", "kind": "chat", "state": "running", "started": 1.0}) + "\n")
            f.write('{"id": "chat-2", "state": ')        # a crash mid-line: nothing ends it
        reg = runs.RunRegistry(events.EventBus(), index_path=idx)
        # the first line written after it (chat-1, interrupted) starts on a line of its own and is read back
        self.assertEqual({r["id"]: r["state"] for r in reg.history()}, {"chat-1": "interrupted"})
        with open(idx, encoding="utf-8") as f:
            self.assertEqual(json.loads(f.read().splitlines()[-1])["state"], "interrupted")

    def test_a_day_with_a_plain_and_a_zipped_file_is_read_whole_and_each_line_once(self):
        import gzip
        import health
        import traces
        tl = traces.TraceLog(self.dir)
        tl.close()
        day = "2025-01-03"

        def line(n):
            return json.dumps({"ts": 1735862400.0 + n, "kind": "tool", "id": "t%d" % n, "name": "x"}) + "\n"
        # zipped: the day as it was when it was zipped. Plain: one of those lines again, and one written later
        with gzip.open(os.path.join(tl.dir, day + ".jsonl.gz"), "wt", encoding="utf-8") as g:
            g.write(line(1) + line(2))
        with open(os.path.join(tl.dir, day + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(line(2) + line(3))
        self.assertEqual([e["id"] for e in tl.events(day, day)], ["t1", "t2", "t3"])

        hdir = os.path.join(self.dir, "health_whole")
        os.makedirs(os.path.join(hdir, "health"), exist_ok=True)
        ts = time.mktime(time.strptime(day + " 12:00:00", "%Y-%m-%d %H:%M:%S"))

        def sample(n, running):
            return json.dumps({"t": ts + n, "k": "engine", "id": "vllm@n1", "node": "n1", "ok": True, "running": running}) + "\n"
        with gzip.open(os.path.join(hdir, "health", day + ".jsonl.gz"), "wt", encoding="utf-8") as g:
            g.write(sample(1, 2) + sample(2, 6))
        with open(os.path.join(hdir, "health", day + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(sample(2, 6) + sample(3, 4))
        deps = type("D", (), {"data": hdir, "cluster": staticmethod(lambda: None), "rules": staticmethod(lambda: {}),
                              "rows": staticmethod(lambda d: []), "audit": staticmethod(lambda *a, **k: None),
                              "publish": staticmethod(lambda *a, **k: None), "log": staticmethod(lambda *a: None)})()
        got = health.Health(deps).series(window=600, now=ts + 60)["engines"][0]["stats"]["running"]
        self.assertEqual(got, {"mean": 4.0, "max": 6})       # 2, 6 and 4: all three samples, the shared one once

    def test_the_tidy_zips_a_day_that_has_both_files_whole(self):
        import gzip
        import health
        import traces
        day = "2025-01-04"
        ts = time.mktime(time.strptime(day + " 12:00:00", "%Y-%m-%d %H:%M:%S"))

        def both(folder, line):
            # zipped: the day as it was when it was zipped. Plain: one of its lines again, and one written later
            with gzip.open(os.path.join(folder, day + ".jsonl.gz"), "wt", encoding="utf-8") as g:
                g.write(line(1) + line(2))
            with open(os.path.join(folder, day + ".jsonl"), "w", encoding="utf-8") as f:
                f.write(line(2) + line(3))

        def zipped(folder):
            self.assertFalse(os.path.exists(os.path.join(folder, day + ".jsonl")))
            with gzip.open(os.path.join(folder, day + ".jsonl.gz"), "rt", encoding="utf-8") as g:
                return [json.loads(x) for x in g]
        # the trace log: the new zip holds what only the old one held too, and the shared line once
        tl = traces.TraceLog(self.dir)
        tl.close()
        both(tl.dir, lambda n: json.dumps({"ts": ts + n, "kind": "tool", "id": "t%d" % n, "name": "x"}) + "\n")
        tl.compress_old()
        self.assertEqual([e["id"] for e in zipped(tl.dir)], ["t1", "t2", "t3"])
        self.assertEqual([e["id"] for e in tl.events(day, day)], ["t1", "t2", "t3"])
        # health's samples: the same
        hdir = os.path.join(self.dir, "health_tidy")
        os.makedirs(os.path.join(hdir, "health"), exist_ok=True)
        both(os.path.join(hdir, "health"), lambda n: json.dumps(
            {"t": ts + n, "k": "engine", "id": "vllm@n1", "node": "n1", "ok": True, "running": {1: 2, 2: 6, 3: 4}[n]}) + "\n")
        deps = type("D", (), {"data": hdir, "cluster": staticmethod(lambda: None), "rules": staticmethod(lambda: {}),
                              "rows": staticmethod(lambda d: []), "audit": staticmethod(lambda *a, **k: None),
                              "publish": staticmethod(lambda *a, **k: None), "log": staticmethod(lambda *a: None)})()
        hl = health.Health(deps)
        hl.tidy(now=ts + 2 * 86400)
        self.assertEqual([s["running"] for s in zipped(os.path.join(hdir, "health"))], [2, 6, 4])
        self.assertEqual(hl.series(window=3 * 86400, now=ts + 2 * 86400)["engines"][0]["stats"]["running"], {"mean": 4.0, "max": 6})

    def test_tracelog_and_health_deduplicate_coexisting_day_files(self):
        import gzip
        import health
        import traces
        tl = traces.TraceLog(self.dir)
        tl.close()
        day = "2025-01-02"
        raw_p = os.path.join(tl.dir, day + ".jsonl")
        gz_p = raw_p + ".gz"
        line = json.dumps({"ts": 1735776000.0, "kind": "tool", "id": "t1", "name": "x"}) + "\n"
        with open(raw_p, "w", encoding="utf-8") as f:
            f.write(line)
        with gzip.open(gz_p, "wt", encoding="utf-8") as g:
            g.write(line)
        self.assertEqual(tl.files(day, day), [raw_p])
        self.assertEqual(len(list(tl.events(day, day))), 1)

        hdir = os.path.join(self.dir, "health_root")
        os.makedirs(os.path.join(hdir, "health"), exist_ok=True)
        ts = time.mktime(time.strptime(day + " 12:00:00", "%Y-%m-%d %H:%M:%S"))
        sample = json.dumps({"t": ts, "k": "engine", "id": "vllm@n1", "node": "n1", "ok": True, "running": 2}) + "\n"
        with open(os.path.join(hdir, "health", day + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(sample)
        with gzip.open(os.path.join(hdir, "health", day + ".jsonl.gz"), "wt", encoding="utf-8") as g:
            g.write(sample)
        deps = type("D", (), {"data": hdir, "cluster": staticmethod(lambda: None), "rules": staticmethod(lambda: {}),
                              "rows": staticmethod(lambda d: []), "audit": staticmethod(lambda *a, **k: None),
                              "publish": staticmethod(lambda *a, **k: None), "log": staticmethod(lambda *a: None)})()
        hl = health.Health(deps)
        self.assertEqual(len(hl._files(ts - 60, ts + 60)), 1)


if __name__ == "__main__":
    unittest.main()
