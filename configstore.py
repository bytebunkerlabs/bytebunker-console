"""Thread-safe configuration transactions and optional rolling log retention.

Wraps the server's in-memory CFG dictionary with a re-entrant lock so
read-modify-write handlers pick up hand-edited changes (`config_fresh`) and
persist `0600` atomic updates (`save_config`) as one serialized transaction,
while keeping `server.CFG` identity intact for every existing caller.
"""
import contextlib
import copy
import os
import re
import threading
import time


class ConfigStore:
    def __init__(self, cfg, lock=None, refresh=None, save=None):
        self.cfg = cfg
        self.lock = lock or threading.RLock()
        self._refresh = refresh
        self._save = save

    def read(self, fresh=False):
        with self.lock:
            if fresh and self._refresh is not None:
                self._refresh()
            return self.cfg

    @contextlib.contextmanager
    def transaction(self, save=True):
        """Acquire the config lock, reload external disk edits first, yield
        the live CFG dict for mutation, and save atomically on clean exit.
        A block that raises changes nothing and saves nothing."""
        with self.lock:
            if self._refresh is not None:
                self._refresh()
            before = copy.deepcopy(self.cfg)
            try:
                yield self.cfg
            except BaseException:
                # the block failed half way: the live config goes back to what it was, in
                # the same dict, so a later save by anyone does not write the half-made change
                for k in [k for k in self.cfg if k not in before]:
                    self.cfg.pop(k, None)
                self.cfg.update(before)
                raise
            if save and self._save is not None:
                self._save()


# a day of traces, as written (.jsonl) and as the app keeps it once the day is over (.jsonl.gz)
_TRACE_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl(\.gz)?$")


def retention_days(value):
    """The retention setting as a whole number of days. Anything else (true, a string, a
    negative number, NaN) is 0, which is off: a bad value never deletes anything."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def prune_old_records(data_dir, cfg=None, now=None):
    """Prune expired run event logs and daily trace files when `retention_days`
    is configured (> 0). Off (0 / unset) by default so nothing is ever removed
    unless explicitly requested. Never touches audit.jsonl, sessions, or agents."""
    cfg = cfg if isinstance(cfg, dict) else {}
    days = retention_days(cfg.get("retention_days"))
    if days <= 0 or not data_dir or not os.path.isdir(data_dir):
        return {"pruned_runs": 0, "pruned_traces": 0, "retention_days": 0}
    now = float(time.time() if now is None else now)
    cutoff = now - days * 86400.0
    cutoff_day = time.strftime("%Y-%m-%d", time.localtime(cutoff))
    pruned_runs = 0
    pruned_traces = 0

    runs_dir = os.path.join(data_dir, "runs")
    if os.path.isdir(runs_dir):
        try:
            names = os.listdir(runs_dir)
        except OSError:
            names = []
        for name in names:
            if not name.endswith(".jsonl") or name == "index.jsonl":      # (the list of runs is not a run)
                continue
            path = os.path.join(runs_dir, name)
            try:
                if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                    os.remove(path)
                    pruned_runs += 1
            except OSError:
                pass

    traces_dir = os.path.join(data_dir, "traces")
    if os.path.isdir(traces_dir):
        try:
            names = os.listdir(traces_dir)
        except OSError:
            names = []
        for name in names:
            m = _TRACE_DAY.match(name)
            if not m or m.group(1) >= cutoff_day:
                continue
            path = os.path.join(traces_dir, name)
            try:
                if os.path.isfile(path):
                    os.remove(path)
                    pruned_traces += 1
            except OSError:
                pass

    return {"pruned_runs": pruned_runs, "pruned_traces": pruned_traces, "retention_days": days}
