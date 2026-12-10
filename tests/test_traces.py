"""The Traces screen's reading of the trace log: a day's model calls and tool
runs as rows, read once and then kept; one line read back when it is opened;
the same lines as OpenTelemetry spans with OpenInference's attribute names."""
import gzip
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "fakes"))
import traces  # noqa: E402
from test_runner import _Base, MODEL  # noqa: E402


def chat(ts, turn="t-1", sid="s-1", model="m1", ms=2000, status=200, error=None, **resp):
    r = None if status != 200 else dict({"content": "hello", "reasoning": "", "tool_calls": [], "finish_reason": "stop",
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 21}, "chunks": 5,
                                         "ttft_ms": 1000, "error": None}, **resp)
    e = {"ts": ts, "kind": "chat", "status": status,
         "request": {"model": model, "temperature": 0.7, "stream": True,
                     "messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi there"}],
                     "tools": [{"type": "function", "function": {"name": "fs__read", "parameters": {"type": "object"}}}]},
         "response": r, "ms": ms, "id": "%016x" % int(ts * 1000), "session": sid, "turn": turn, "purpose": "chat",
         "gateway": "rack"}
    if error:
        e["error"] = error
    return e


def tool(ts, turn="t-1", sid="s-1", name="fs__read", ms=300, is_error=False, result="file text", **kw):
    return dict({"ts": ts, "kind": "tool", "session": sid, "turn": turn, "name": name, "arguments": {"path": "a.txt"},
                 "where": "server", "result": result, "is_error": is_error, "ms": ms}, **kw)


class Index(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = traces.TraceLog(self.dir)
        self.tdir = os.path.join(self.dir, "traces")

    def tearDown(self):
        self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, day, events, gz=False):
        path = os.path.join(self.tdir, day + ".jsonl" + (".gz" if gz else ""))
        with (gzip.open if gz else open)(path, "at", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return path

    def test_a_days_rows_and_what_each_says(self):
        self.write("2026-01-05", [
            {"ts": 10.0, "kind": "config", "action": "reloaded"},                       # not a span
            chat(100.0), tool(101.0), chat(105.0, finish_reason="length"),
            chat(110.0, status=400, error="maximum context length is 32768"),
            chat(120.0, error="client disconnected"),
            tool(121.0, is_error=True, result="no such file"),
        ])
        rows = self.log.rows("2026-01-05")
        self.assertEqual([(r["kind"], r["state"]) for r in rows],
                         [("llm", "ok"), ("tool", "ok"), ("llm", "ok"), ("llm", "error"), ("llm", "stopped"), ("tool", "error")])
        a = rows[0]
        self.assertEqual((a["model"], a["gateway"], a["pt"], a["ct"], a["ttft"], a["tps"], a["msgs"], a["tools"], a["session"], a["turn"]),
                         ("m1", "rack", 100, 21, 1000, 20.0, 2, 1, "s-1", "t-1"))      # 20 more tokens in the second after the first
        self.assertEqual((rows[1]["name"], rows[1]["where"], rows[1]["chars"]), ("fs__read", "server", 9))
        self.assertEqual(rows[2]["finish"], "length")
        self.assertEqual(rows[3]["error"], "maximum context length is 32768")
        self.assertEqual(rows[4]["error"], "")                                            # Stop is not an error
        self.assertEqual(rows[5]["error"], "no such file")
        self.assertEqual(len({r["id"] for r in rows}), 6)                                # an old tool line gets an id of its own
        self.assertEqual(self.log.rows("2026-01-05")[1]["id"], rows[1]["id"])            # and the same one every time

    def test_what_counts_as_failed_and_when_a_speed_is_named(self):
        self.write("2026-01-05", [
            chat(100.0, status=500),                                                    # refused, with no words: still failed
            chat(110.0, ms=1100, ttft_ms=1000),                                         # the whole reply in a tenth of a second
            chat(120.0, ms=3000, ttft_ms=1000, usage={"prompt_tokens": 5, "completion_tokens": 1}),
        ])
        rows = self.log.rows("2026-01-05")
        self.assertEqual([r["state"] for r in rows], ["error", "ok", "ok"])
        self.assertEqual([r["tps"] for r in rows], [None, None, None])                 # no speed from a burst, or from one token

    def test_how_the_calls_went_by_model_and_by_tool(self):
        now = time.mktime(time.strptime("2026-01-05 18:00:00", "%Y-%m-%d %H:%M:%S"))
        self.write("2026-01-05", [chat(now - 500, ms=3000, ttft_ms=1000), chat(now - 400, ms=40000, ttft_ms=3000), chat(now - 300, status=500, error="boom"),
                                  chat(now - 200, error="client disconnected"), chat(now - 100, model="other"),
                                  tool(now - 90), tool(now - 80, is_error=True), tool(now - 70, name="web__get")])
        self.write("2026-01-04", [chat(now - 86400, ms=2000, ttft_ms=2000 - 250)], gz=True)
        self.write("2025-12-01", [chat(now - 35 * 86400, status=500, error="old")], gz=True)                  # before the days asked for
        q = self.log.quality(days=14, now=now)
        m = q["models"][0]
        self.assertEqual((q["days"], [x["model"] for x in q["models"]]), (14, ["m1", "other"]))
        self.assertEqual((m["calls"], m["failed"], m["stopped"], m["slow"]), (5, 1, 1, 1))
        self.assertEqual((m["ttft_ms"], m["tps"]), (1750, 10.0))                                              # the middle of the three that worked
        self.assertEqual(q["tools"], [{"name": "fs__read", "runs": 2, "failed": 1}, {"name": "web__get", "runs": 1, "failed": 0}])
        self.assertEqual(self.log.quality(days=1, now=now)["models"][0]["calls"], 4)
        self.assertEqual(self.log.quality(days=10 ** 6, now=now)["days"], 90)

    def test_a_tool_line_is_written_with_an_id(self):
        e = self.log.log("tool", session="s", turn="t", name="x", arguments={}, result="", is_error=False, ms=1)
        self.assertRegex(e["id"], r"^[0-9a-f]{16}$")
        self.assertNotIn("id", self.log.log("config", action="x"))

    def test_todays_file_is_read_on_from_where_it_stopped(self):
        day = time.strftime("%Y-%m-%d")
        self.log.log("chat", **{k: v for k, v in chat(1.0).items() if k not in ("ts", "kind")})
        first = self.log.rows(day)
        self.assertEqual(len(first), 1)
        seen = self.log._idx[day]["size"]
        self.log.log("tool", **{k: v for k, v in tool(2.0).items() if k not in ("ts", "kind")})
        both = self.log.rows(day)
        self.assertEqual([r["kind"] for r in both], ["llm", "tool"])
        self.assertEqual(both[1]["off"], seen)                                           # the new line starts where the last look ended
        # and only what was added is read: the look after that starts at the byte the last one reached
        starts, scan = [], traces._scan_spans
        traces._scan_spans = lambda path, start, rows: starts.append(start) or scan(path, start, rows)
        try:
            self.log.rows(day)                                                           # nothing new: no read at all
            self.log.log("tool", **{k: v for k, v in tool(3.0, name="third").items() if k not in ("ts", "kind")})
            self.assertEqual(self.log.rows(day)[2]["name"], "third")
        finally:
            traces._scan_spans = scan
        self.assertEqual(starts, [self.log.rows(day)[2]["off"]])
        self.assertEqual((len(first), len(both)), (1, 2))                                # a list handed out earlier is not changed under its reader
        # a line still being written is left for the next look
        with open(os.path.join(self.tdir, day + ".jsonl"), "a") as f:
            f.write('{"ts": 3.0, "kind": "tool", "name": "half')
        self.assertEqual(len(self.log.rows(day)), 3)
        with open(os.path.join(self.tdir, day + ".jsonl"), "a") as f:
            f.write('", "ms": 1}\n')
        self.assertEqual(self.log.rows(day)[3]["name"], "half")

    def test_a_past_day_is_read_once_and_kept_beside_the_log(self):
        path = self.write("2026-01-04", [chat(50.0), tool(51.0)], gz=True)
        self.assertEqual(len(self.log.rows("2026-01-04")), 2)
        kept = os.path.join(self.tdir, "index", "2026-01-04.json")
        self.assertTrue(os.path.exists(kept))
        again = traces.TraceLog(self.dir)                                                # after a restart
        self.addCleanup(again.close)
        scan = traces._scan_spans
        traces._scan_spans = lambda *a: self.fail("the day's log was read again")
        try:
            self.assertEqual([r["kind"] for r in again.rows("2026-01-04")], ["llm", "tool"])
        finally:
            traces._scan_spans = scan
        # a log that changed (another size) is read again, not trusted
        self.write("2026-01-04", [tool(52.0)], gz=True)
        self.assertEqual(len(again.rows("2026-01-04")), 3)
        # the same size at another time is another file too, and so is an index from another version of the rows
        third = traces.TraceLog(self.dir)
        self.addCleanup(third.close)
        os.utime(path, (1, 1))
        with open(kept) as f:
            before = json.load(f)["stamp"]
        self.assertEqual(len(third.rows("2026-01-04")), 3)
        with open(kept) as f:
            self.assertNotEqual(json.load(f)["stamp"], before)
        v = traces.INDEX_V
        traces.INDEX_V = v + 1
        try:
            fourth = traces.TraceLog(self.dir)
            self.addCleanup(fourth.close)
            reads = []
            scan = traces._scan_spans
            traces._scan_spans = lambda *a: reads.append(1) or scan(*a)
            try:
                self.assertEqual(len(fourth.rows("2026-01-04")), 3)
            finally:
                traces._scan_spans = scan
            self.assertEqual(reads, [1])
        finally:
            traces.INDEX_V = v
        # days are listed newest first, and the index folder is not a day
        self.write("2026-01-05", [chat(60.0)])
        self.assertEqual(self.log.days(), ["2026-01-05", "2026-01-04"])
        self.assertEqual(self.log.stats()["days"], 2)

    def test_a_day_with_a_plain_and_a_zipped_file_lists_what_both_hold(self):
        # the zipped file stands beside the plain one: a zip that was not followed by the removal, or lines
        # written for the day after it was zipped. The list shows the whole day, as events() reads it
        day = "2026-01-03"
        first, shared, late = chat(50.0, turn="t-a"), tool(51.0, turn="t-a", id="shared-tool"), chat(60.0, turn="t-b")
        self.write(day, [first, shared], gz=True)
        self.write(day, [shared, late])
        rows = self.log.rows(day)
        self.assertEqual([(r["kind"], r["turn"]) for r in rows], [("llm", "t-a"), ("tool", "t-a"), ("llm", "t-b")])
        self.assertEqual(len(list(self.log.events(day, day))), 3)
        # each line is read back from the file that holds it
        for r, e in zip(rows, (first, shared, late)):
            self.assertEqual(self.log.span(day, r["id"])["record"], e)
        self.assertEqual([e["ts"] for e in self.log.turn_events(day, "t-a")], [50.0, 51.0])
        # a line added to the plain file afterwards joins the list, and nothing is listed twice
        more = tool(61.0, turn="t-b")
        self.write(day, [more])
        self.assertEqual([r["turn"] for r in self.log.rows(day)], ["t-a", "t-a", "t-b", "t-b"])
        # after the tidy the day is one zipped file, and reads the same
        self.log.compress_old()
        self.assertFalse(os.path.exists(os.path.join(self.tdir, day + ".jsonl")))
        rows = self.log.rows(day)
        self.assertEqual([r["turn"] for r in rows], ["t-a", "t-a", "t-b", "t-b"])
        self.assertEqual(self.log.span(day, rows[-1]["id"])["record"]["ts"], 61.0)

    def test_a_day_that_could_not_be_read_is_not_kept_as_empty(self):
        path = self.write("2026-01-04", [chat(50.0), tool(51.0)], gz=True)
        real_open = traces.gzip.open

        def refuse(*a, **kw):
            raise OSError(24, "Too many open files")
        traces.gzip.open = refuse
        try:
            self.assertEqual(self.log.rows("2026-01-04"), [])
        finally:
            traces.gzip.open = real_open
        self.assertFalse(os.path.exists(os.path.join(self.tdir, "index", "2026-01-04.json")))
        self.assertEqual(len(self.log.rows("2026-01-04")), 2)                            # the next look reads it
        # a zipped day that breaks off part of the way gives what it could, and is asked again next time
        with open(path, "rb") as f:
            whole = f.read()
        bad = self.write("2026-01-03", [chat(40.0 + i) for i in range(40)], gz=True)
        with open(bad, "rb") as f:
            cut = f.read()
        with open(bad, "wb") as f:
            f.write(cut[:len(cut) // 2])
        other = traces.TraceLog(self.dir)
        self.addCleanup(other.close)
        some = other.rows("2026-01-03")
        self.assertLess(len(some), 40)
        self.assertFalse(os.path.exists(os.path.join(self.tdir, "index", "2026-01-03.json")))
        other.spans()                                                                    # and a listing does not raise on it
        self.assertEqual(len(whole) > 0, True)

    def test_days_looked_at_longest_ago_leave_memory_first(self):
        for d in range(1, 7):
            self.write("2026-02-0%d" % d, [chat(float(d * 100 + i)) for i in range(10)], gz=True)
        cap = traces.ROWS_KEPT
        traces.ROWS_KEPT = 35
        try:
            for d in (1, 2, 3):
                self.log.rows("2026-02-0%d" % d)
            self.log.rows("2026-02-01")                                                  # used again: now the newest
            self.log.rows("2026-02-04")
            self.assertEqual(list(self.log._idx), ["2026-02-03", "2026-02-01", "2026-02-04"])
            self.log.rows("2026-02-05")
            self.assertEqual(list(self.log._idx), ["2026-02-01", "2026-02-04", "2026-02-05"])
        finally:
            traces.ROWS_KEPT = cap

    def test_a_look_that_finds_little_stops_and_says_where_to_go_on(self):
        for d in range(1, 6):
            self.write("2026-03-0%d" % d, [chat(float(d * 100))], gz=True)
        self.write("2026-03-01", [tool(150.0, name="the_rare_one")], gz=True)
        walk = traces.WALK_SECONDS
        traces.WALK_SECONDS = -1                                                         # every look reads one day and no more
        try:
            got, looks = self.log.spans(q="rare"), 1
            self.assertEqual((got["spans"], got["next"]), ([], "2026-03-04:"))
            while got["next"] and not got["spans"]:
                got, looks = self.log.spans(q="rare", before=got["next"]), looks + 1
            self.assertEqual(([r["name"] for r in got["spans"]], got["next"], looks), (["the_rare_one"], None, 5))
        finally:
            traces.WALK_SECONDS = walk
        self.assertEqual(len(self.log.spans(q="rare")["spans"]), 1)                      # with time to read them all: one look

    def test_listing_newest_first_across_days_with_filters_and_a_cursor(self):
        self.write("2026-01-04", [chat(10.0 + i, model="old") for i in range(5)], gz=True)
        self.write("2026-01-05", [chat(100.0, model="glm"), tool(101.0, name="web__get", ms=40000),
                                  chat(102.0, model="qwen", status=500, error="engine went away"),
                                  tool(103.0, is_error=True, result="boom", sid="s-2")])
        got = self.log.spans(limit=3)
        self.assertEqual([(r["day"], r["ts"]) for r in got["spans"]],
                         [("2026-01-05", 103.0), ("2026-01-05", 102.0), ("2026-01-05", 101.0)])
        self.assertEqual(got["next"], "2026-01-05:1")
        rest = self.log.spans(limit=3, before=got["next"])
        self.assertEqual([r["ts"] for r in rest["spans"]], [100.0, 14.0, 13.0])
        self.assertEqual(rest["next"], "2026-01-04:3")
        last = self.log.spans(limit=10, before=rest["next"])
        self.assertEqual(([r["ts"] for r in last["spans"]], last["next"]), ([12.0, 11.0, 10.0], None))
        ts = lambda **kw: [r["ts"] for r in self.log.spans(**kw)["spans"]]
        self.assertEqual(ts(kind="tool"), [103.0, 101.0])
        self.assertEqual(ts(state="error"), [103.0, 102.0])
        self.assertEqual(ts(slow_ms=30000), [101.0])
        self.assertEqual(ts(model="QWE"), [102.0])
        self.assertEqual(ts(session="s-2"), [103.0])
        self.assertEqual(ts(turn="t-1", day="2026-01-05"), [103.0, 102.0, 101.0, 100.0])
        self.assertEqual(ts(turn="t-other"), [])
        self.assertEqual(ts(q="went away"), [102.0])
        self.assertEqual(ts(q="web__"), [101.0])
        self.assertEqual(len(ts(day="2026-01-04")), 5)
        self.assertEqual(ts(day="2026-01-03"), [])
        for bad in ({"day": "../etc"}, {"before": "nonsense"}, {"before": "2026-01-05:x"}, {"limit": "many"}):
            with self.assertRaises(ValueError):
                self.log.spans(**bad)

    def test_one_span_is_read_back_whole_with_its_turn(self):
        for gz in (False, True):
            day = "2026-01-0%d" % (6 if gz else 7)
            ta = "t-a%d" % gz                                                            # (a turn's id is its own: never on two days)
            self.write(day, [chat(100.0, turn=ta, content="first, with a snowman ☃"), tool(100.5, turn=ta),
                             chat(103.0, turn=ta, ms=1000), chat(200.0, turn="t-b%d" % gz)], gz=gz)
            rows = self.log.rows(day)
            d = self.log.span(day, rows[1]["id"])
            self.assertEqual((d["record"]["kind"], d["record"]["result"]), ("tool", "file text"))
            self.assertEqual([r["kind"] for r in d["turn"]], ["llm", "tool", "llm"])   # in the order they began
            self.assertEqual(d["span"]["day"], day)
            self.assertEqual(self.log.span(day, rows[0]["id"])["record"]["response"]["content"], "first, with a snowman ☃")
            self.assertEqual(len(self.log.span(day, rows[3]["id"])["turn"]), 1)
            self.assertIsNone(self.log.span(day, "nope"))
            self.assertEqual([e["kind"] for e in self.log.turn_events(day, ta)], ["chat", "tool", "chat"])
        self.assertIsNone(self.log.span("2026-01-01", "x"))
        self.assertIsNone(self.log.read_at("../../etc/passwd", 0))

    def test_a_turns_steps_are_in_the_order_they_began_even_across_midnight(self):
        # a model call that began first ends last: the log has the tool run before it
        late = time.mktime(time.strptime("2026-01-08 23:59:50", "%Y-%m-%d %H:%M:%S"))
        self.write("2026-01-08", [tool(late + 2, turn="t-n", ms=1000, name="quick_tool", id="b" * 16), chat(late + 5, turn="t-n", ms=5000)], gz=True)
        self.write("2026-01-09", [chat(late + 20, turn="t-n", ms=3000, content="after midnight")])
        rows = self.log.rows("2026-01-08")
        d = self.log.span("2026-01-08", rows[0]["id"])
        self.assertEqual([(r["day"], r["kind"]) for r in d["turn"]], [("2026-01-08", "llm"), ("2026-01-08", "tool"), ("2026-01-09", "llm")])
        events = self.log.turn_events("2026-01-09", "t-n")                              # asked from either day
        self.assertEqual([e["kind"] for e in events], ["chat", "tool", "chat"])
        self.assertEqual(events[2]["response"]["content"], "after midnight")
        spans = traces.turn_spans(list(reversed(events)))
        self.assertEqual([s["kind"] for s in spans], ["CHAIN", "LLM", "TOOL", "LLM"])
        self.assertEqual((spans[0]["start"], spans[0]["end"]), (late, late + 20))

    def test_a_turns_lines_are_read_with_one_opening_of_a_zipped_day(self):
        self.write("2026-01-06", [chat(100.0 + i, turn="t-big") for i in range(12)], gz=True)
        self.log.rows("2026-01-06")
        opened, real_open = [], traces.gzip.open
        traces.gzip.open = lambda *a, **kw: opened.append(a[0]) or real_open(*a, **kw)
        try:
            self.assertEqual(len(self.log.turn_events("2026-01-06", "t-big")), 12)
        finally:
            traces.gzip.open = real_open
        self.assertEqual(len(opened), 1)


class ToolCalls(unittest.TestCase):
    """StreamCapture.fold: one streamed call, however an engine numbers and names its fragments."""

    def merged(self, *chunks):
        cap = traces.StreamCapture()
        for tool_calls in chunks:
            cap.feed(("data: " + json.dumps({"choices": [{"delta": {"tool_calls": tool_calls}}]}) + "\n\n").encode())
        return [(c["function"]["name"], c["function"]["arguments"]) for c in cap.result(0)["tool_calls"]]

    def test_a_fragment_starts_a_call_only_when_it_names_a_function_that_is_not_the_open_one(self):
        def f(name=None, args=None, **kw):
            fn = dict(({"name": name} if name is not None else {}), **({"arguments": args} if args is not None else {}))
            return dict(kw, function=fn)
        read, ls = ("read", '{"path": "a.txt"}'), ("list", '{"p": "."}')
        # as OpenAI sends it: an index, the id on the first fragment only; and two calls side by side
        self.assertEqual(self.merged([f("read", "", index=0, id="a")], [f(args='{"path": ', index=0)], [f(args='"a.txt"}', index=0)]), [read])
        self.assertEqual(self.merged([f("read", "", index=0, id="a"), f("list", "", index=1, id="b")],
                                     [f(args='{"path": ', index=0), f(args='{"p": ', index=1)],
                                     [f(args='"."}', index=1), f(args='"a.txt"}', index=0)]), [read, ls])
        # a new id on every fragment, and the id and the name said again on every fragment: one call
        self.assertEqual(self.merged([f("read", "", index=0, id="x1")], [f(args='{"path": ', index=0, id="x2")],
                                     [f(args='"a.txt"}', index=0, id="x3")]), [read])
        self.assertEqual(self.merged([f("read", "", index=0, id="a")], [f("read", '{"path": ', index=0, id="a")],
                                     [f("read", '"a.txt"}', index=0, id="a")]), [read])
        # index 0 for every call, whole or in fragments; no index and no id at all
        self.assertEqual(self.merged([f("read", read[1], index=0, id="a")], [f("list", ls[1], index=0, id="b")]), [read, ls])
        self.assertEqual(self.merged([f("read", read[1], index=0, id="a")], [f("list", "", index=0, id="b")],
                                     [f(args='{"p": ', index=0)], [f(args='"."}', index=0)]), [read, ls])
        self.assertEqual(self.merged([f("read", read[1]), f("list", ls[1])]), [read, ls])
        self.assertEqual(self.merged([f("read", "", id="a")], [f(args=read[1])], [f("list", "", id="b")], [f(args=ls[1])]), [read, ls])
        self.assertEqual(self.merged([f("status", "")], [f("uptime", "")]), [("status", ""), ("uptime", "")])
        # two different ids are always two calls, also of one function before any arguments came
        self.assertEqual(self.merged([f("status", "", id="a")], [f("status", "", id="b")]), [("status", ""), ("status", "")])
        self.assertEqual(self.merged([f("read", "", index=0, id="a")], [f("read", "", index=0, id="b")], [f(args=read[1], index=0)]),
                         [("read", ""), read])
        self.assertEqual(self.merged([f("read", "", index=0, id="a"), f("read", "", index=1, id="b")],
                                     [f(args='{"path": "b.txt"}', index=1), f(args=read[1], index=0)]), [read, ("read", '{"path": "b.txt"}')])
        # the name said again where one of the two has no id, before any arguments came: the same call
        self.assertEqual(self.merged([f("read", "", index=0, id="a")], [f("read", read[1], index=0)]), [read])
        self.assertEqual(self.merged([f("read", "", index=0)], [f("read", read[1], index=0, id="a")]), [read])
        # the same function twice in a row is two calls once the first has its arguments
        self.assertEqual(self.merged([f("read", read[1])], [f("read", '{"path": "b.txt"}')]), [read, ("read", '{"path": "b.txt"}')])


class Standard(unittest.TestCase):
    """OpenInference's names, on OpenTelemetry's span: what another tool reads."""

    def test_a_model_call(self):
        e = chat(100.0, reasoning="let me think", tool_calls=[{"id": "c1", "type": "function",
                                                               "function": {"name": "fs__read", "arguments": '{"path": "a"}'}}],
                 usage={"prompt_tokens": 100, "completion_tokens": 21, "completion_tokens_details": {"reasoning_tokens": 7},
                        "prompt_tokens_details": {"cached_tokens": 64}})
        e["request"]["messages"].append({"role": "user", "content": [{"type": "text", "text": "what is this"},
                                                                     {"type": "image_url", "image_url": {"url": "data:image/png;base64,<9 bytes>"}}]})
        s = traces.openinference(e)
        a = s["attributes"]
        self.assertEqual((s["kind"], s["name"], s["end"], s["start"], s["error"]), ("LLM", "chat m1", 100.0, 98.0, ""))
        self.assertRegex(s["trace_id"], r"^[0-9a-f]{32}$")
        self.assertRegex(s["span_id"], r"^[0-9a-f]{16}$")
        self.assertRegex(s["parent_span_id"], r"^[0-9a-f]{16}$")
        want = {
            "openinference.span.kind": "LLM", "session.id": "s-1", "llm.model_name": "m1",
            "llm.invocation_parameters": '{"temperature": 0.7}',
            "llm.input_messages.0.message.role": "system", "llm.input_messages.0.message.content": "be brief",
            "llm.input_messages.1.message.content": "hi there",
            "llm.input_messages.2.message.contents.0.message_content.type": "text",
            "llm.input_messages.2.message.contents.0.message_content.text": "what is this",
            "llm.input_messages.2.message.contents.1.message_content.type": "image",
            "llm.input_messages.2.message.contents.1.message_content.image.image.url": "data:image/png;base64,<9 bytes>",
            "llm.output_messages.0.message.role": "assistant",
            "llm.output_messages.0.message.contents.0.message_content.type": "reasoning",
            "llm.output_messages.0.message.contents.0.message_content.text": "let me think",
            "llm.output_messages.0.message.contents.1.message_content.text": "hello",
            "llm.output_messages.0.message.tool_calls.0.tool_call.id": "c1",
            "llm.output_messages.0.message.tool_calls.0.tool_call.function.name": "fs__read",
            "llm.output_messages.0.message.tool_calls.0.tool_call.function.arguments": '{"path": "a"}',
            "llm.token_count.prompt": 100, "llm.token_count.completion": 21, "llm.token_count.total": 121,
            "llm.token_count.completion_details.reasoning": 7, "llm.token_count.prompt_details.cache_read": 64,
            "llm.finish_reason": "stop", "input.value": "what is this", "input.mime_type": "text/plain",
            "output.value": "hello", "output.mime_type": "text/plain",
        }
        for k, v in want.items():
            self.assertEqual(a.get(k), v, k)
        self.assertEqual(json.loads(a["llm.tools.0.tool.json_schema"])["function"]["name"], "fs__read")
        self.assertEqual(json.loads(a["metadata"]), {"gateway": "rack", "purpose": "chat", "status": 200, "ttft_ms": 1000, "turn": "t-1"})
        self.assertNotIn("llm.input_messages.2.message.content", a)                      # parts, not both

    def test_a_refused_call_and_a_tool_run(self):
        s = traces.openinference(chat(100.0, status=400, error="maximum context length is 32768"))
        self.assertEqual(s["error"], "maximum context length is 32768")
        self.assertNotIn("output.value", s["attributes"])
        t = traces.openinference(tool(101.0, is_error=True, result="no such file", id="aaaaaaaaaaaaaaaa"))
        self.assertEqual((t["kind"], t["name"], t["span_id"], t["error"]), ("TOOL", "fs__read", "aaaaaaaaaaaaaaaa", "no such file"))
        self.assertEqual(t["attributes"]["tool.name"], "fs__read")
        self.assertEqual((t["attributes"]["input.value"], t["attributes"]["input.mime_type"]), ('{"path": "a.txt"}', "application/json"))
        self.assertEqual(t["attributes"]["output.value"], "no such file")
        self.assertIsNone(traces.openinference({"ts": 1.0, "kind": "config"}))
        lone = traces.openinference(tool(5.0, turn=None))
        self.assertEqual(lone["parent_span_id"], "")
        # an image given as its address alone, as some clients send it
        odd = chat(100.0)
        odd["request"]["messages"] = [{"role": "user", "content": [{"type": "image_url", "image_url": "http://192.0.2.1/a.png"}, "stray", None]}]
        self.assertEqual(traces.openinference(odd)["attributes"]["llm.input_messages.0.message.contents.0.message_content.image.image.url"],
                         "http://192.0.2.1/a.png")

    def test_a_turn_is_one_trace_under_a_chain_span(self):
        events = [chat(100.0), tool(100.4), chat(103.0, ms=1000, content="done")]
        spans = traces.turn_spans(events)
        self.assertEqual([s["kind"] for s in spans], ["CHAIN", "LLM", "TOOL", "LLM"])
        root = spans[0]
        self.assertEqual(len({s["trace_id"] for s in spans}), 1)
        self.assertEqual({s["parent_span_id"] for s in spans[1:]}, {root["span_id"]})
        self.assertEqual((root["parent_span_id"], root["start"], root["end"]), ("", 98.0, 103.0))
        self.assertEqual((root["attributes"]["input.value"], root["attributes"]["output.value"]), ("hi there", "done"))
        self.assertEqual(traces.turn_spans([]), [])

    def test_otlp_json(self):
        body = traces.otlp(traces.turn_spans([chat(100.0), tool(100.4, is_error=True, result="boom")]), "9.9.9")
        rs = body["resourceSpans"][0]
        self.assertEqual(rs["resource"]["attributes"], [{"key": "service.name", "value": {"stringValue": "bytebunker"}}])
        self.assertEqual(rs["scopeSpans"][0]["scope"], {"name": "bytebunker", "version": "9.9.9"})
        root, llm, t = rs["scopeSpans"][0]["spans"]
        self.assertNotIn("parentSpanId", root)
        self.assertEqual((llm["parentSpanId"], llm["kind"], llm["status"]), (root["spanId"], 3, {"code": 1}))
        self.assertEqual((llm["startTimeUnixNano"], llm["endTimeUnixNano"]), ("98000000000", "100000000000"))
        attrs = {a["key"]: a["value"] for a in llm["attributes"]}
        self.assertEqual(attrs["llm.token_count.prompt"], {"intValue": "100"})
        self.assertEqual(attrs["llm.model_name"], {"stringValue": "m1"})
        self.assertEqual(t["status"], {"code": 2, "message": "boom"})
        self.assertEqual(t["events"][0]["name"], "exception")
        json.dumps(body)


class Api(_Base):
    """The same through the server: a turn with a tool call, listed and opened."""

    def test_a_turn_shows_up_as_spans(self):
        self.eng.script([{"reasoning": "I will look.", "tool_calls": [{"name": "fake__echo", "arguments": {"text": "pong"}}]},
                         {"content": "It said pong."}])
        r, evts = self.turn("say pong")
        sid = r["session"]
        deadline = time.time() + 10
        while True:                                     # the last line is written as the turn ends
            st, d = self.srv.request("GET", "/api/traces/spans?session=" + sid)
            self.assertEqual(st, 200)
            if len(d["spans"]) >= 3 or time.time() > deadline:
                break
            time.sleep(0.05)
        self.assertEqual([(s["kind"], s["state"]) for s in d["spans"]], [("llm", "ok"), ("tool", "ok"), ("llm", "ok")])
        self.assertEqual(d["spans"][1]["name"], "fake__echo")
        self.assertEqual(d["chats"][sid]["saved"], True)
        self.assertEqual(d["days"], [time.strftime("%Y-%m-%d")])
        self.assertIsNone(d["next"])
        first = d["spans"][2]
        st, one = self.srv.request("GET", "/api/traces/span?day=%s&id=%s&otel=1" % (first["day"], first["id"]))
        self.assertEqual(st, 200)
        self.assertEqual(one["record"]["request"]["messages"][-1]["content"].split("\n")[-1], "say pong")
        self.assertEqual(one["record"]["response"]["tool_calls"][0]["function"]["name"], "fake__echo")
        self.assertEqual([s["kind"] for s in one["turn"]], ["llm", "tool", "llm"])
        spans = one["otel"]["resourceSpans"][0]["scopeSpans"][0]["spans"]
        self.assertEqual([s["name"] for s in spans], ["turn", "chat " + MODEL, "fake__echo", "chat " + MODEL])
        kinds = [next(a["value"]["stringValue"] for a in s["attributes"] if a["key"] == "openinference.span.kind") for s in spans]
        self.assertEqual(kinds, ["CHAIN", "LLM", "TOOL", "LLM"])
        # filters and what is refused
        self.assertEqual(len(self.srv.request("GET", "/api/traces/spans?kind=tool&session=" + sid)[1]["spans"]), 1)
        self.assertEqual(self.srv.request("GET", "/api/traces/spans?state=error&session=" + sid)[1]["spans"], [])
        self.assertEqual(self.srv.request("GET", "/api/traces/spans?limit=x")[0], 400)
        self.assertEqual(self.srv.request("GET", "/api/traces/spans?day=..%2F..")[0], 400)
        self.assertEqual(self.srv.request("GET", "/api/traces/span?day=%s&id=nope" % first["day"])[0], 404)
        self.assertEqual(self.srv.request("GET", "/api/traces/span?day=..%2Fx&id=" + first["id"])[0], 404)

    def test_a_call_stopped_before_the_engine_answers_is_listed_as_stopped(self):
        self.eng.script([{"content": "too late", "delay": 60}])
        r, _ = self.turn("give up on this", wait=False)
        deadline = time.time() + 10
        while len(self.eng.requests) == self.n0 and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
        self.assertEqual(self.srv.request("POST", "/api/runs/%s/cancel" % r["run"], {})[0], 200)
        deadline = time.time() + 10
        while True:
            d = self.srv.request("GET", "/api/traces/spans?session=" + r["session"])[1]
            if d["spans"] or time.time() > deadline:
                break
            time.sleep(0.05)
        self.assertEqual([(s["state"], s["error"], s["status"]) for s in d["spans"]], [("stopped", "", None)])
        self.assertGreaterEqual(d["spans"][0]["ms"], 300)                               # how long it was waited for
        self.assertEqual(self.srv.request("GET", "/api/traces/spans?state=error&session=" + r["session"])[1]["spans"], [])
        one = self.srv.request("GET", "/api/traces/span?day=%s&id=%s&otel=1" % (d["spans"][0]["day"], d["spans"][0]["id"]))[1]
        self.assertEqual(one["record"]["request"]["messages"][-1]["content"].split("\n")[-1], "give up on this")
        self.assertEqual(one["otel"]["resourceSpans"][0]["scopeSpans"][0]["spans"][-1]["status"]["code"], 2)

    def test_a_refused_request_is_listed_as_failed(self):
        self.eng.script([{"status": 500, "error": "engine fell over"}])
        r, evts = self.turn("break")
        deadline = time.time() + 10
        while True:
            d = self.srv.request("GET", "/api/traces/spans?state=error&session=" + r["session"])[1]
            if d["spans"] or time.time() > deadline:
                break
            time.sleep(0.05)
        self.assertEqual(len(d["spans"]), 1)
        self.assertIn("engine fell over", d["spans"][0]["error"])
        self.assertEqual(d["spans"][0]["status"], 500)


if __name__ == "__main__":
    unittest.main()
