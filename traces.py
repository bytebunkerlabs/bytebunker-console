"""Everything the console did, written down — and turned into training data.

The trace log is append-only JSONL under data/traces/, one file per day,
yesterday's gzipped. Every model request goes in with the exact payload the
engine saw (system prompt, tools, sampling) and the response assembled from
the stream (text, reasoning, tool calls, finish reason, usage, timings, or
the error). Every tool run goes in with its arguments and result. Ratings,
archives, and sessions that were deleted or aged out of the sessions file go
in too, so nothing the console ever saw is lost by pruning the UI.

Nothing here is ever deleted by the console. It is your data, on your host.

The Traces screen reads the same log as spans, in the shape OpenInference
gives them (the OpenTelemetry conventions for model calls, tools and
agents): a turn is a trace, each model call in it an LLM span, each tool run
a TOOL span. See "spans" below.

The export walks the log and the older sessions/archives and writes one
example per turn in the chat format most fine-tuning stacks accept —
{"messages": [...], "tools": [...]} with reasoning_content on assistant
turns and OpenAI-shape tool_calls — with a heuristic pass that redacts
things that look like keys or passwords, because terminal output ends up in
here.
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
import zlib
from collections import OrderedDict


def day_lines(path, errors=None, raw=False):
    """The lines of one day's file. The day's zipped file may stand beside the plain one: a zip
    that was not followed by the removal (the same lines twice), or lines written for the day
    after it was zipped. The day is then read whole, the zipped part first, and a line both
    hold is given once. raw: each line's bytes as they are, for the tidy that zips the day
    anew; a part that cannot be read is then an error, so that the day is left as it is."""
    both = not path.endswith(".gz") and os.path.exists(path + ".gz")
    seen = set()
    for p in ([path + ".gz", path] if both else [path]):
        try:
            opener = gzip.open if p.endswith(".gz") else open
            with (opener(p, "rb") if raw else opener(p, "rt", encoding="utf-8", errors=errors)) as f:
                for line in f:
                    if both:
                        key = hashlib.sha256(line if raw else line.encode("utf-8", "replace")).digest()
                        if key in seen:
                            continue
                        seen.add(key)
                    yield line
        except (OSError, EOFError, zlib.error):
            if raw or not both:
                raise                           # (of two, the one that can be read is still read)


class TraceLog:
    def __init__(self, root):
        self.dir = os.path.join(root, "traces")
        os.makedirs(self.dir, exist_ok=True)
        self._lock = threading.Lock()
        self._clock = threading.Lock()
        self._day = None
        self._fh = None
        self.on_log = None          # called with each event after it is written (the audit log listens)
        self._idx = OrderedDict()   # day -> {"stamp", "size", "rows"}: the spans of a day, read once; last used last
        self._ilock = threading.Lock()
        threading.Thread(target=self.compress_old, daemon=True).start()

    # ---- writing ----
    @staticmethod
    def new_id():
        return uuid.uuid4().hex[:16]

    def log(self, kind, **fields):
        evt = {"ts": round(time.time(), 3), "kind": kind}
        evt.update(fields)
        if kind == "tool" and not evt.get("id"):
            evt["id"] = self.new_id()       # a span's id, as a chat line has always carried one
        line = json.dumps(evt, ensure_ascii=False) + "\n"
        rolled = False
        with self._lock:
            day = time.strftime("%Y-%m-%d")
            if day != self._day and (self._day is None or day > self._day):
                if self._fh:
                    self._fh.close()
                self._fh = open(os.path.join(self.dir, day + ".jsonl"), "a", encoding="utf-8")
                rolled, self._day = self._day is not None, day
            elif self._fh is None:
                self._fh = open(os.path.join(self.dir, day + ".jsonl"), "a", encoding="utf-8")
                self._day = day
            self._fh.write(line)
            self._fh.flush()
        if rolled:
            threading.Thread(target=self.compress_old, daemon=True).start()
        if self.on_log:
            try:
                self.on_log(evt)
            except Exception:   # noqa: BLE001 - a listener never breaks the trace log
                pass
        return evt

    def close(self):
        """Let go of today's file (the next line written opens it again)."""
        with self._lock:
            if self._fh:
                self._fh.close()
            self._fh, self._day = None, None

    def compress_old(self):
        """gzip every day but today. Roughly 10x smaller: each tool hop resends
        the whole conversation, and that repeats beautifully."""
        with self._clock:
            today = time.strftime("%Y-%m-%d")
            try:
                names = sorted(os.listdir(self.dir))
            except OSError:
                return
            for name in names:
                if not name.endswith(".jsonl") or name[:-6] >= today:
                    continue
                src = os.path.join(self.dir, name)
                tmp = src + ".gz.tmp"
                try:
                    if os.path.exists(src + ".gz"):
                        # the day has a zipped file already: the new one holds the whole day, a line both
                        # hold once, so that nothing only the old one held is lost
                        with gzip.open(tmp, "wb") as g:
                            for line in day_lines(src, raw=True):
                                g.write(line if line.endswith(b"\n") else line + b"\n")
                    else:
                        with open(src, "rb") as f, gzip.open(tmp, "wb") as g:
                            shutil.copyfileobj(f, g)
                    os.replace(tmp, src + ".gz")
                    os.remove(src)
                except (OSError, EOFError, zlib.error):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass

    # ---- reading ----
    def files(self, day_from=None, day_to=None):
        by_day = OrderedDict()
        for name in sorted(os.listdir(self.dir)):
            day = name[:10]
            if not (name.endswith(".jsonl") or name.endswith(".jsonl.gz")):
                continue
            if day_from and day < day_from:
                continue
            if day_to and day > day_to:
                continue
            # a day is named once, by its plain file when it has both (day_lines reads the zipped one with it)
            if day not in by_day or name.endswith(".jsonl"):
                by_day[day] = os.path.join(self.dir, name)
        return list(by_day.values())

    def events(self, day_from=None, day_to=None):
        for path in self.files(day_from, day_to):
            try:
                for line in day_lines(path, "replace"):
                    try:
                        yield json.loads(line)
                    except ValueError:
                        continue
            except OSError:
                continue

    def stats(self):
        files = self.files()
        days = sorted(set(os.path.basename(p)[:10] for p in files))
        size = sum(os.path.getsize(p) for p in files)
        today = time.strftime("%Y-%m-%d")
        today_events = 0
        p = os.path.join(self.dir, today + ".jsonl")
        if os.path.exists(p):
            with open(p, "rb") as f:
                today_events = sum(1 for _ in f)
        return {"days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
                "bytes": size, "today_events": today_events, "dir": self.dir}

    # ---- spans: the log as the Traces screen lists it ----
    def days(self):
        """Every day the log holds, newest first."""
        return sorted(set(os.path.basename(p)[:10] for p in self.files()), reverse=True)

    def _day_file(self, day):
        for ext in (".jsonl", ".jsonl.gz"):
            path = os.path.join(self.dir, day + ext)
            if os.path.exists(path):
                return path
        return None

    def rows(self, day):
        """One day's spans, oldest first. A day is read once: a past day's
        rows are kept beside the log (index/<day>.json), today's in memory,
        with only what was written since the last look read again. A day that
        could not be read to its end is not kept: the next look reads it again."""
        if not _DAY.match(day or ""):
            return []
        with self._ilock:
            path = self._day_file(day)
            if not path:
                return []
            try:
                st = os.stat(path)             # under the lock: a look that waited here must not act on an older size
            except OSError:
                return []
            gz = path.endswith(".gz")
            stamp = [INDEX_V, os.path.basename(path), st.st_size if gz else 0, int(st.st_mtime) if gz else 0]
            beside = None
            if not gz:
                # the day's zipped file may stand beside the plain one (see day_lines): the day is then read
                # whole, as events() reads it, and what is kept is good for that zipped file only
                try:
                    zst = os.stat(path + ".gz")
                    beside, stamp = path + ".gz", stamp[:2] + [zst.st_size, int(zst.st_mtime)]
                except OSError:
                    pass
            c = self._idx.get(day)
            if c and c["stamp"] == stamp and (gz or c["size"] == st.st_size):
                self._idx.move_to_end(day)
                return c["rows"]
            rows, start = [], 0
            if c and not gz and c["stamp"] == stamp and c["size"] < st.st_size:
                rows, start = list(c["rows"]), c["size"]      # the file grew: read what was added
            elif gz:
                saved = self._load_index(day, stamp)
                if saved is not None:
                    self._keep(day, {"stamp": stamp, "size": 0, "rows": saved})
                    return saved
            if beside and not rows:
                # the zipped lines first, then the plain file's without the ones the zipped file has too
                known = set()
                rows, _, zipped = _scan_spans(beside, 0, rows, known, True)
                rows, size, whole = _scan_spans(path, start, rows, known)
                keep = whole and zipped
            else:
                rows, size, whole = _scan_spans(path, start, rows)
                keep = whole or not gz
            if keep:
                # (a plain file read part of the way is kept up to the byte it reached: the next look goes on from there)
                self._keep(day, {"stamp": stamp, "size": size, "rows": rows})
            if whole and gz:
                self._save_index(day, stamp, rows)
            return rows

    def _keep(self, day, entry):
        """Remember a day's rows. The days looked at longest ago go first once there are too many rows in memory."""
        self._idx[day] = entry
        self._idx.move_to_end(day)
        total = sum(len(e["rows"]) for e in self._idx.values())
        while total > ROWS_KEPT and len(self._idx) > 2:
            _, gone = self._idx.popitem(last=False)
            total -= len(gone["rows"])

    def _index_path(self, day):
        return os.path.join(self.dir, "index", day + ".json")

    def _load_index(self, day, stamp):
        try:
            with open(self._index_path(day), encoding="utf-8") as f:
                d = json.load(f)
            return d["rows"] if d.get("stamp") == stamp and isinstance(d.get("rows"), list) else None
        except (OSError, ValueError, KeyError):
            return None

    def _save_index(self, day, stamp, rows):
        path = self._index_path(day)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = "%s.%d.tmp" % (path, threading.get_ident())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"stamp": stamp, "rows": rows}, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)
        except OSError:
            pass                                # the index is a convenience: the next look reads the day again

    def spans(self, day=None, before=None, limit=200, kind=None, state=None, slow_ms=0,
              model=None, session=None, turn=None, q=None):
        """Spans newest first, from every day unless one is named. A shorter
        answer than there is to give carries next: pass it back as before.
        A look that finds little stops after WALK_SECONDS of reading days and
        says where it stopped the same way, so no look takes long."""
        limit = max(1, min(1000, int(limit)))
        slow_ms = max(0, int(slow_ms or 0))
        if day and not _DAY.match(day):
            raise ValueError("bad day")
        days = [day] if day else self.days()
        bday, upto = None, None
        if before:
            bday, _, n = str(before).partition(":")
            if not _DAY.match(bday):
                raise ValueError("bad cursor")
            upto = int(n) if n else None           # "day:" is the whole of that day
            days = [d for d in days if d <= bday]
        deadline = time.monotonic() + WALK_SECONDS
        want = {"kind": kind or "", "state": state or "", "slow_ms": slow_ms, "model": (model or "").strip().lower(),
                "session": session or "", "turn": turn or "", "q": (q or "").strip().lower()}
        out, nxt = [], None
        for n, d in enumerate(days):
            if n and time.monotonic() > deadline:
                nxt = "%s:" % d                    # far enough for one look: the answer says where to go on
                break
            rows = self.rows(d)
            i = min(upto, len(rows)) if d == bday and upto is not None else len(rows)
            while i > 0:
                i -= 1
                if not _row_matches(rows[i], want):
                    continue
                if len(out) >= limit:
                    nxt = "%s:%d" % (d, i + 1)
                    break
                out.append(dict(rows[i], day=d))
            if nxt:
                break
        return {"spans": out, "next": nxt}

    def span(self, day, span_id):
        """One span in full: its row, the line of the log it stands for, and
        every row of its turn, oldest first. None when there is no such span."""
        row = next((r for r in self.rows(day) if r["id"] == span_id), None)
        if row is None:
            return None
        evt = self.read_at(day, row["off"])
        if evt is None:
            return None
        turn = self.turn_rows(day, row["turn"]) or [dict(row, day=day)]
        return {"span": dict(row, day=day), "record": evt, "turn": turn}

    def turn_rows(self, day, turn):
        """Every row of a turn, oldest first: from the day named and the days beside it, since a turn can cross midnight."""
        if not turn or not _DAY.match(day or ""):
            return []
        out = []
        for d in _beside(day):
            out += [dict(r, day=d) for r in self.rows(d) if r["turn"] == turn]
        out.sort(key=lambda r: r["ts"] - r["ms"] / 1000.0)
        return out

    def quality(self, days=14, now=None):
        """How the calls of the last days went, by model and by tool. A model's line: its calls, how many
        failed, how many you stopped, how many took SLOW_MS or more, and the usual wait for the first token
        and the usual speed of the ones that worked (medians). A tool's: its runs and how many failed."""
        now = now if now is not None else time.time()
        days = max(1, min(90, int(days)))
        models, tools = {}, {}
        for k in range(days):
            for r in self.rows(time.strftime("%Y-%m-%d", time.localtime(now - k * 86400))):
                if r["kind"] == "llm":
                    m = models.setdefault(r.get("model") or "?", {"calls": 0, "failed": 0, "stopped": 0, "slow": 0, "ttft": [], "tps": []})
                    m["calls"] += 1
                    m["failed"] += r["state"] == "error"
                    m["stopped"] += r["state"] == "stopped"
                    m["slow"] += r["ms"] >= SLOW_MS
                    if r["state"] == "ok" and isinstance(r.get("ttft"), int):
                        m["ttft"].append(r["ttft"])
                    if r["state"] == "ok" and r.get("tps"):
                        m["tps"].append(r["tps"])
                else:
                    t = tools.setdefault(r.get("name") or "?", {"runs": 0, "failed": 0})
                    t["runs"] += 1
                    t["failed"] += r["state"] == "error"

        def mid(v):
            v = sorted(v)
            return None if not v else v[len(v) // 2] if len(v) % 2 else round((v[len(v) // 2 - 1] + v[len(v) // 2]) / 2.0, 1)
        return {"days": days,
                "models": sorted(({"model": name, "calls": m["calls"], "failed": m["failed"], "stopped": m["stopped"], "slow": m["slow"],
                                   "ttft_ms": mid(m["ttft"]), "tps": mid(m["tps"])} for name, m in models.items()),
                                 key=lambda x: (-x["calls"], x["model"])),
                "tools": sorted(({"name": name, "runs": t["runs"], "failed": t["failed"]} for name, t in tools.items()),
                                key=lambda x: (-x["failed"], -x["runs"], x["name"]))}

    def read_at(self, day, off):
        """The line of a day's log that starts at this byte (of the log as written, zipped or not)."""
        got = self.read_many(day, [off])
        return got[0] if got else None

    def read_many(self, day, offs):
        """Lines of one day's log by the bytes they start at, in the order asked. The file is opened once and
        read forwards: a zipped day is unzipped from its start only the one time."""
        path = self._day_file(day) if _DAY.match(day or "") else None
        if not path:
            return []
        got = {}
        # (a row of the zipped file that stands beside a day's plain one says so: its place is below zero)
        for p, mine in ((path, [o for o in set(offs) if o >= 0]), (path + ".gz", [-1 - o for o in set(offs) if o < 0])):
            if not mine:
                continue
            try:
                with (gzip.open if p.endswith(".gz") else open)(p, "rb") as f:
                    for off in sorted(mine):
                        f.seek(off)
                        try:
                            got[off if p == path else -1 - off] = json.loads(f.readline())
                        except ValueError:
                            continue
            except (OSError, EOFError, zlib.error):
                pass
        return [got[o] for o in offs if o in got]

    def turn_events(self, day, turn):
        """Every chat and tool line of one turn, oldest first."""
        by_day = {}
        for r in self.turn_rows(day, turn):
            by_day.setdefault(r["day"], []).append(r["off"])
        out = [e for d, offs in by_day.items() for e in self.read_many(d, offs)]
        return sorted(out, key=lambda e: (e.get("ts") or 0) - (e.get("ms") or 0) / 1000.0)


# ------------------------------------------------------------------- spans --
# A row is the summary of one line of the log and where that line starts, so
# the line itself (a whole prompt, a tool's whole output) is read again only
# when someone opens it. Nothing in the log is rewritten for this.
INDEX_V = 1                # raise it when a row's shape changes: kept indexes are then read again
ROWS_KEPT = 60000          # rows that stay in memory, over all days (about 80 MB); the days used last are kept
WALK_SECONDS = 0.6         # how long one look reads days before it says where to go on
STREAM_FLOOR_MS = 250      # a reply that arrived in less has no speed worth naming
SLOW_MS = 30000            # a call that took this long is counted as slow
ROW_ERROR = 300            # characters of an error a row keeps
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SPAN_KINDS = {"chat": "LLM", "tool": "TOOL"}


def _hex(text, n):
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:n]


def span_id_of(evt):
    """A chat line has carried an id from the start, a tool line since 0.9.2:
    an older one gets the same id every time, from what it holds."""
    return evt.get("id") or _hex("%s|%s|%s|%s" % (evt.get("ts"), evt.get("session"), evt.get("turn"), evt.get("name")), 16)


def span_row(evt, off, length):
    """One line of the log as the Traces list shows it, or None for a line
    that is not a span. state is ok, error or stopped (you pressed Stop)."""
    kind = evt.get("kind")
    if kind not in SPAN_KINDS or not isinstance(evt.get("ts"), (int, float)):
        return None
    try:
        ms = max(0, int(evt.get("ms") or 0))
    except (TypeError, ValueError):
        ms = 0
    row = {"id": span_id_of(evt), "kind": "llm" if kind == "chat" else "tool", "ts": evt["ts"], "ms": ms,
           "session": str(evt.get("session") or ""), "turn": str(evt.get("turn") or ""), "off": off, "len": length}
    if kind == "chat":
        req = evt.get("request") if isinstance(evt.get("request"), dict) else {}
        resp = evt.get("response") if isinstance(evt.get("response"), dict) else {}
        usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
        err = str(evt.get("error") or resp.get("error") or "")
        stopped = err == "client disconnected"
        pt, ct, ttft = usage.get("prompt_tokens"), usage.get("completion_tokens"), resp.get("ttft_ms")
        tps = None
        if isinstance(ct, int) and ct > 1 and isinstance(ttft, int) and ms - ttft >= STREAM_FLOOR_MS:
            tps = round((ct - 1) / ((ms - ttft) / 1000.0), 1)      # the first token is the wait, not the pace
        row.update(model=str(req.get("model") or ""), purpose=str(evt.get("purpose") or "chat"),
                   gateway=str(evt.get("gateway") or ""), status=evt.get("status"),
                   state="stopped" if stopped else "error" if err or evt.get("status") != 200 else "ok",
                   error="" if stopped else err[:ROW_ERROR], pt=pt, ct=ct, ttft=ttft, tps=tps,
                   finish=str(resp.get("finish_reason") or ""), calls=len(resp.get("tool_calls") or []),
                   msgs=len(req.get("messages") or []), tools=len(req.get("tools") or []))
    else:
        bad = bool(evt.get("is_error"))
        text = str(evt.get("result") if evt.get("result") is not None else "")
        row.update(name=str(evt.get("name") or ""), where=str(evt.get("where") or ""),
                   state="error" if bad else "ok", error=text[:ROW_ERROR] if bad else "", chars=len(text))
    return row


def _scan_spans(path, start, rows, known=None, beside=False):
    """Read a day's log from a byte on, adding its spans to rows. Returns the
    rows, the byte reached (the end of the last whole line), and whether the
    file was read to its end: a file that could not be opened, or broke off, was not.
    known, for a day whose zipped file stands beside the plain one: the lines of the
    zipped file. Reading that one (beside) fills it, and its rows say where they are
    (off is below zero: -1 less the byte the line starts at); reading the plain one
    passes over the lines in it."""
    off, whole = start, False
    try:
        with (gzip.open if path.endswith(".gz") else open)(path, "rb") as f:
            if start:
                f.seek(start)
            for line in f:
                if not line.endswith(b"\n"):
                    break                           # a line still being written: next time
                if known is not None:
                    key = hashlib.sha256(line).digest()
                    if beside:
                        known.add(key)
                    elif key in known:
                        off += len(line)
                        continue
                head = line[:160]
                # most lines are not spans: tell from the start of the line, which log() writes first
                if b'"kind": "chat"' in head or b'"kind": "tool"' in head or b'"kind"' not in head:
                    try:
                        row = span_row(json.loads(line), -1 - off if beside else off, len(line))
                    except (ValueError, AttributeError, TypeError):
                        row = None
                    if row:
                        rows.append(row)
                off += len(line)
            whole = True
    except (OSError, EOFError, zlib.error):
        pass
    return rows, off, whole


def _beside(day):
    """A day with the day before and the day after it."""
    try:
        t = time.mktime(time.strptime(day + " 12", "%Y-%m-%d %H"))
    except (ValueError, OverflowError):
        return [day]
    return [time.strftime("%Y-%m-%d", time.localtime(t + k * 86400)) for k in (-1, 0, 1)]


def _row_matches(r, want):
    if want["kind"] and r["kind"] != want["kind"]:
        return False
    if want["state"] and r["state"] != want["state"]:
        return False
    if want["slow_ms"] and r["ms"] < want["slow_ms"]:
        return False
    if want["model"] and want["model"] not in (r.get("model") or "").lower():
        return False
    if want["session"] and r["session"] != want["session"]:
        return False
    if want["turn"] and r["turn"] != want["turn"]:
        return False
    if want["q"]:
        hay = " ".join(str(r.get(k) or "") for k in ("model", "name", "error", "session", "purpose", "gateway",
                                                      "finish", "where")).lower()
        if want["q"] not in hay:
            return False
    return True


# ---- OpenInference: the same lines with the standard's names ----
def trace_id_of(evt):
    """A turn is a trace. A line that belongs to no turn is a trace of its own."""
    return _hex("turn:%s" % evt["turn"], 32) if evt.get("turn") else _hex("span:%s" % span_id_of(evt), 32)


def _root_id(turn):
    return _hex("root:%s" % turn, 16)


def _text_of(content):
    """A message's text: the string, or the text parts of a list of parts."""
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return "" if content is None else str(content)


def _flat_messages(prefix, msgs, attrs):
    """OpenInference flattens lists into numbered keys: llm.input_messages.0.message.role, ..."""
    for i, m in enumerate(msgs):
        if not isinstance(m, dict):
            continue
        p = "%s.%d.message." % (prefix, i)
        attrs[p + "role"] = str(m.get("role") or "")
        c, thinking = m.get("content"), m.get("reasoning_content") or m.get("reasoning")
        if isinstance(c, list) or thinking:
            # several parts, or thinking before the answer: the ordered form
            parts = [{"type": "reasoning", "text": str(thinking)}] if thinking else []
            for part in (c if isinstance(c, list) else [{"type": "text", "text": c}] if c else []):
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image_url":
                    img = part.get("image_url")            # {"url": ...} by the book; some clients send the address alone
                    parts.append({"type": "image", "url": str((img.get("url") if isinstance(img, dict) else img) or "")})
                elif part.get("type") == "text":
                    parts.append({"type": "text", "text": str(part.get("text") or "")})
            for j, part in enumerate(parts):
                pp = "%scontents.%d.message_content." % (p, j)
                attrs[pp + "type"] = part["type"]
                if part["type"] == "image":
                    attrs[pp + "image.image.url"] = part["url"]
                else:
                    attrs[pp + "text"] = part["text"]
        elif c is not None:
            attrs[p + "content"] = str(c)
        if m.get("name"):
            attrs[p + "name"] = str(m["name"])
        if m.get("tool_call_id"):
            attrs[p + "tool_call_id"] = str(m["tool_call_id"])
        for j, tc in enumerate(m.get("tool_calls") or []):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            tp = "%stool_calls.%d.tool_call." % (p, j)
            if tc.get("id"):
                attrs[tp + "id"] = str(tc["id"])
            attrs[tp + "function.name"] = str(fn.get("name") or "")
            args = fn.get("arguments")
            attrs[tp + "function.arguments"] = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)


def openinference(evt):
    """One chat or tool line as an OpenTelemetry span that carries
    OpenInference's attributes, or None. Times are seconds, as the log keeps them."""
    kind = SPAN_KINDS.get(evt.get("kind"))
    if not kind:
        return None
    end = float(evt.get("ts") or 0)
    ms = max(0, int(evt.get("ms") or 0))
    a = {"openinference.span.kind": kind}
    if evt.get("session"):
        a["session.id"] = str(evt["session"])
    meta = {k: evt[k] for k in ("turn", "purpose", "gateway", "status", "where") if evt.get(k) not in (None, "")}
    if kind == "LLM":
        req = evt.get("request") if isinstance(evt.get("request"), dict) else {}
        resp = evt.get("response") if isinstance(evt.get("response"), dict) else {}
        msgs = [m for m in (req.get("messages") or []) if isinstance(m, dict)]
        model = str(req.get("model") or "")
        a["llm.model_name"] = model
        a["llm.invocation_parameters"] = json.dumps(
            {k: v for k, v in req.items() if k not in ("messages", "tools", "model", "stream", "stream_options")},
            ensure_ascii=False, sort_keys=True)
        _flat_messages("llm.input_messages", msgs, a)
        for i, t in enumerate(req.get("tools") or []):
            a["llm.tools.%d.tool.json_schema" % i] = json.dumps(t, ensure_ascii=False)
        asked = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
        if asked is not None:
            a["input.value"], a["input.mime_type"] = _text_of(asked.get("content")), "text/plain"
        if resp:
            _flat_messages("llm.output_messages", [{"role": "assistant", "content": resp.get("content") or "",
                                                    "reasoning_content": resp.get("reasoning") or "",
                                                    "tool_calls": resp.get("tool_calls") or []}], a)
            a["output.value"], a["output.mime_type"] = str(resp.get("content") or ""), "text/plain"
            if resp.get("finish_reason"):
                a["llm.finish_reason"] = str(resp["finish_reason"])
            usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
            pt, ct = usage.get("prompt_tokens"), usage.get("completion_tokens")
            if isinstance(pt, int):
                a["llm.token_count.prompt"] = pt
            if isinstance(ct, int):
                a["llm.token_count.completion"] = ct
            if isinstance(pt, int) and isinstance(ct, int):
                a["llm.token_count.total"] = pt + ct
            details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
            if isinstance(details.get("reasoning_tokens"), int):
                a["llm.token_count.completion_details.reasoning"] = details["reasoning_tokens"]
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") \
                if isinstance(usage.get("prompt_tokens_details"), dict) else None
            if isinstance(cached, int):
                a["llm.token_count.prompt_details.cache_read"] = cached
            if resp.get("ttft_ms") is not None:
                meta["ttft_ms"] = resp["ttft_ms"]
        err = str(evt.get("error") or resp.get("error") or "")
        name = "%s %s" % (evt.get("purpose") or "chat", model) if model else str(evt.get("purpose") or "chat")
    else:
        a["tool.name"] = name = str(evt.get("name") or "tool")
        args = evt.get("arguments")
        a["input.value"] = args if isinstance(args, str) else json.dumps(args if args is not None else {}, ensure_ascii=False)
        a["input.mime_type"] = "application/json"
        a["output.value"], a["output.mime_type"] = str(evt.get("result") if evt.get("result") is not None else ""), "text/plain"
        err = a["output.value"][:1000] if evt.get("is_error") else ""
    if meta:
        a["metadata"] = json.dumps(meta, ensure_ascii=False, sort_keys=True)
    return {"trace_id": trace_id_of(evt), "span_id": span_id_of(evt),
            "parent_span_id": _root_id(evt["turn"]) if evt.get("turn") else "",
            "name": name, "kind": kind, "start": end - ms / 1000.0, "end": end,
            "error": err[:1000], "attributes": a}


def turn_spans(events):
    """The lines of one turn as a trace: a CHAIN span for the turn, and under
    it each model call and tool run in the order they began."""
    spans = [s for s in (openinference(e) for e in events) if s]
    if not spans:
        return []
    spans.sort(key=lambda s: s["start"])
    turn = next((e.get("turn") for e in events if e.get("turn")), None)
    if not turn:
        return spans
    a = {"openinference.span.kind": "CHAIN"}
    llm = [s for s in spans if s["kind"] == "LLM"]
    if llm and "input.value" in llm[0]["attributes"]:
        a["input.value"], a["input.mime_type"] = llm[0]["attributes"]["input.value"], "text/plain"
    if llm and "output.value" in llm[-1]["attributes"]:
        a["output.value"], a["output.mime_type"] = llm[-1]["attributes"]["output.value"], "text/plain"
    sid = next((s["attributes"]["session.id"] for s in spans if "session.id" in s["attributes"]), None)
    if sid:
        a["session.id"] = sid
    a["metadata"] = json.dumps({"turn": turn}, sort_keys=True)
    root = {"trace_id": spans[0]["trace_id"], "span_id": _root_id(turn), "parent_span_id": "", "name": "turn",
            "kind": "CHAIN", "start": spans[0]["start"], "end": max(s["end"] for s in spans),
            "error": spans[-1]["error"], "attributes": a}
    return [root] + spans


def otlp(spans, version=""):
    """Spans as an OTLP/HTTP JSON body (what an OpenTelemetry collector takes at /v1/traces)."""
    def value(v):
        if isinstance(v, bool):
            return {"boolValue": v}
        if isinstance(v, int):
            return {"intValue": str(v)}
        if isinstance(v, float):
            return {"doubleValue": v}
        return {"stringValue": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}

    def nanos(t):
        return str(int(round(t * 1000)) * 1000000)

    out = []
    for s in spans:
        o = {"traceId": s["trace_id"], "spanId": s["span_id"], "name": s["name"],
             "kind": 3 if s["kind"] == "LLM" else 1,                 # a model call leaves the app: CLIENT
             "startTimeUnixNano": nanos(s["start"]), "endTimeUnixNano": nanos(s["end"]),
             "attributes": [{"key": k, "value": value(v)} for k, v in s["attributes"].items()],
             "status": {"code": 2, "message": s["error"]} if s["error"] else {"code": 1}}
        if s["parent_span_id"]:
            o["parentSpanId"] = s["parent_span_id"]
        if s["error"]:
            o["events"] = [{"timeUnixNano": nanos(s["end"]), "name": "exception",
                            "attributes": [{"key": "exception.message", "value": {"stringValue": s["error"]}}]}]
        out.append(o)
    return {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "bytebunker"}}]},
                               "scopeSpans": [{"scope": {"name": "bytebunker", "version": version}, "spans": out}]}]}


class StreamCapture:
    """Assemble one chat completion from the SSE bytes as they pass through
    the proxy, without slowing the pass-through: partial lines are buffered,
    complete `data:` lines are parsed, deltas are folded together."""

    def __init__(self):
        self.buf = b""
        self.content = []
        self.reasoning = []
        self.calls = {}
        self.finish = None
        self.usage = None
        self.chunks = 0
        self.first_at = None
        self.error = None
        self.done = False        # saw [DONE]
        self._open = {}          # fold's own: the call each engine index has open, and the newest

    @staticmethod
    def fold(calls, where, tc, key="arguments"):
        """One streamed tool-call fragment into calls ({slot: {"id", "name", key}}); where is
        kept between fragments. Engines differ: some send no index, some no id, some index 0
        for every call, some a new id with every fragment. One rule serves them all, here and
        in the runner, so a trace shows what ran: a fragment that carries a function name
        starts a new call, unless it says the open call again: it has the open call's id, or
        (one of the two has no id) the open call's name before any arguments came. So two
        different ids are always two calls. Every other fragment appends to the open call of
        its index, or to the newest call when it has no index."""
        fn = tc.get("function") or {}
        name, cid, idx = fn.get("name") or "", tc.get("id") or "", tc.get("index")
        opened = where.setdefault("open", {})
        slot = opened.get(idx) if idx is not None else where.get("last")
        if slot is None and not name:
            slot = where.get("last")            # (an index not seen before, naming nothing: the newest call's)
        c = calls.get(slot) if slot is not None else None
        again = c is not None and (cid == c["id"] if cid and c["id"] else name == c["name"] and not c[key])
        if c is None or (name and not again):
            # the engine's own index where it is free, so calls keep the order the engine gave them
            slot = idx if type(idx) is int and idx not in calls else (max(calls) + 1 if calls else 0)
            c = calls[slot] = {"id": "", "name": "", key: ""}
            where["last"] = slot
        if idx is not None:
            opened[idx] = slot
        if cid:
            c["id"] = cid
        if name and name != c["name"]:
            c["name"] += name
        if fn.get("arguments"):
            c[key] += fn["arguments"]
        return c

    def feed(self, chunk):
        self.buf += chunk
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                self.done = True
                continue
            try:
                obj = json.loads(payload)
            except ValueError:
                continue
            if obj.get("error"):
                self.error = obj["error"] if isinstance(obj["error"], str) else json.dumps(obj["error"])[:500]
            if obj.get("usage"):
                self.usage = obj["usage"]
            c0 = (obj.get("choices") or [None])[0]
            if not c0:
                continue
            if c0.get("finish_reason"):
                self.finish = c0["finish_reason"]
            d = c0.get("delta") or {}
            got = False
            if d.get("content"):
                self.content.append(d["content"]); got = True
            r = d.get("reasoning_content") or d.get("reasoning")
            if r:
                self.reasoning.append(r); got = True
            for tc in d.get("tool_calls") or []:
                got = True
                self.fold(self.calls, self._open, tc)
            if got:
                self.chunks += 1
                if self.first_at is None:
                    self.first_at = time.time()

    def result(self, started):
        calls = [{"id": c["id"], "type": "function",
                  "function": {"name": c["name"], "arguments": c["arguments"]}}
                 for _, c in sorted(self.calls.items())]
        return {
            "content": "".join(self.content),
            "reasoning": "".join(self.reasoning),
            "tool_calls": calls,
            "finish_reason": self.finish,
            "usage": self.usage,
            "chunks": self.chunks,
            "ttft_ms": int((self.first_at - started) * 1000) if self.first_at else None,
            "error": self.error,
        }


# ------------------------------------------------------------------ export --
_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(r"(?i)((?:api[_-]?key|secret|token|passwd|password|pwd)(?:\\\")?\s*[:=]\s*(?:\\\")?)([^\s\\\"',;]{6,})"),
]


def redact(text):
    """Heuristic. Catches the common shapes of keys and passwords in prose and
    terminal output; it will miss some and may blank an odd hash. Applied to
    the serialized line so it covers every field at once."""
    for pat in _SECRETS:
        if pat.groups >= 1:
            text = pat.sub(lambda m: m.group(1) + "[REDACTED]", text)
        else:
            text = pat.sub("[REDACTED]", text)
    return text


def _ok_call(tc):
    try:
        json.loads(((tc.get("function") or {}).get("arguments")) or "{}")
        return True
    except (ValueError, AttributeError):
        return False


def session_turn_messages(m):
    """One saved bot message -> the assistant/tool messages it stands for, in
    order: each recorded hop (text + calls, then results), then the answer.
    Mirrors buildMsgs in console.js, minus the per-model thinking rules: the
    export keeps reasoning wherever it exists."""
    out = []
    hops = m.get("hops") or ([{"content": "", "reasoning": m.get("reasoning") or "",
                                "tool_calls": m["tool_calls"], "results": m.get("toolResults") or []}]
                              if m.get("tool_calls") else [])
    for h in hops:
        calls = [tc for tc in (h.get("tool_calls") or []) if _ok_call(tc)]
        text = h.get("content") or ""
        if not calls:
            if text:
                out.append({"role": "assistant", "content": text})
            continue
        e = {"role": "assistant", "content": text or None, "tool_calls": calls}
        if h.get("reasoning"):
            e["reasoning_content"] = h["reasoning"]
        out.append(e)
        ids = set(tc.get("id") for tc in calls)
        for t in (h.get("results") or []):
            if t.get("id") in ids:
                out.append({"role": "tool", "tool_call_id": t["id"], "content": t.get("content") or ""})
    content = m.get("content") or ""
    if content or not hops:
        final = {"role": "assistant", "content": content}
        if m.get("reasoning") and not m.get("hops"):
            final["reasoning_content"] = m["reasoning"]
        out.append(final)
    return out


def examples_from_session(sess, source, skip_turns=(), include_errors=False):
    """Walk a saved session (or an archive slice) and emit one example per
    bot turn: the history before it, then the turn itself."""
    history = []
    for m in sess.get("messages") or []:
        role = m.get("role")
        if role == "user":
            history.append({"role": "user", "content": m.get("content") or ""})
            continue
        if role != "bot" or m.get("kind") == "compress":
            continue
        turn = session_turn_messages(m)
        if not turn:
            continue
        failed = bool(m.get("error")) and not (m.get("content") or "").strip()
        skip = m.get("turn") in skip_turns or (failed and not include_errors) \
            or m.get("kind") == "summary-ack"
        if not skip and history:
            yield {
                "messages": history + turn,
                "model": m.get("model") or sess.get("model") or "",
                "meta": {"source": source, "session": sess.get("id") or sess.get("session"),
                         "turn": m.get("turn"), "rating": m.get("rating") or 0,
                         "error": m.get("error") or None},
            }
        history = history + turn


def examples_from_traces(events, include_errors=False):
    """Group chat events by turn; the last successful hop holds the whole
    trajectory, and earlier hops lend their reasoning to the assistant
    messages the final request replays without it."""
    groups = {}
    order = []
    ratings = {}
    for e in events:
        k = e.get("kind")
        if k == "rating":
            for tid in e.get("traces") or []:
                ratings[("trace", tid)] = e.get("rating") or 0
            if e.get("turn"):
                ratings[("turn", e["turn"])] = e.get("rating") or 0
            continue
        if k != "chat":
            continue
        key = ("turn", e.get("turn")) if e.get("turn") else ("trace", e.get("id"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(e)
    for key in order:
        hops = sorted(groups[key], key=lambda e: e.get("ts") or 0)
        good = [e for e in hops if e.get("status") == 200 and e.get("response")
                and not (e["response"].get("error"))]
        pick = good[-1] if good else (hops[-1] if include_errors else None)
        if not pick or not pick.get("request"):
            continue
        req = pick["request"]
        msgs = json.loads(json.dumps(req.get("messages") or []))
        base = len((hops[0].get("request") or {}).get("messages") or msgs)
        earlier = [i for i, m in enumerate(msgs) if i >= base and m.get("role") == "assistant"]
        for k, i in enumerate(earlier):
            if k < len(good) - 1:
                r = (good[k].get("response") or {}).get("reasoning")
                if r and "reasoning_content" not in msgs[i]:
                    msgs[i]["reasoning_content"] = r
        resp = pick.get("response") or {}
        final = {"role": "assistant", "content": resp.get("content") or None}
        if resp.get("reasoning"):
            final["reasoning_content"] = resp["reasoning"]
        if resp.get("tool_calls"):
            final["tool_calls"] = resp["tool_calls"]
        msgs.append(final)
        rating = ratings.get(key, 0)
        if not rating:
            for e in hops:
                rating = ratings.get(("trace", e.get("id")), 0) or rating
        yield {
            "messages": msgs,
            "tools": req.get("tools") or [],
            "model": req.get("model") or "",
            "meta": {"source": "trace", "session": pick.get("session"), "turn": pick.get("turn"),
                     "purpose": pick.get("purpose") or "chat", "ts": pick.get("ts"),
                     "finish_reason": resp.get("finish_reason"), "usage": resp.get("usage"),
                     "hops": len(hops), "rating": rating, "error": resp.get("error") or pick.get("error")},
        }


def export_lines(trace, sessions, archives, day_from=None, day_to=None, model=None,
                 rated=None, include_errors=False, do_redact=True, source="all", purpose=None):
    """Yield JSONL lines. `sessions` and `archives` are lists of records in
    the sessions-file shape; turns that the trace log already covers are
    skipped there so nothing is emitted twice."""
    seen_turns = set()
    exs = []
    if source in ("all", "traces"):
        for ex in examples_from_traces(trace.events(day_from, day_to), include_errors):
            if ex["meta"].get("turn"):
                seen_turns.add(ex["meta"]["turn"])
            exs.append(ex)
    if source in ("all", "sessions"):
        for s in sessions or []:
            exs.extend(examples_from_session(s, "session", seen_turns, include_errors))
        for a in archives or []:
            exs.extend(examples_from_session(a, "archive", seen_turns, include_errors))
    for ex in exs:
        if model and model.lower() not in (ex.get("model") or "").lower():
            continue
        if rated == "up" and (ex["meta"].get("rating") or 0) <= 0:
            continue
        if rated == "any" and not ex["meta"].get("rating"):
            continue
        if purpose and (ex["meta"].get("purpose") or "chat") != purpose:
            continue
        line = json.dumps(ex, ensure_ascii=False)
        if do_redact:
            line = redact(line)
        yield line + "\n"
