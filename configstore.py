"""Thread-safe configuration transactions and optional rolling log retention.

Wraps the server's in-memory CFG dictionary with a re-entrant lock so
read-modify-write handlers pick up hand-edited changes (`config_fresh`) and
persist `0600` atomic updates (`save_config`) as one serialized transaction,
while keeping `server.CFG` identity intact for every existing caller.
"""
import contextlib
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
        the live CFG dict for mutation, and save atomically on clean exit."""
        with self.lock:
            if self._refresh is not None:
                self._refresh()
            yield self.cfg
            if save and self._save is not None:
                self._save()


_TRACE_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")


def prune_old_records(data_dir, cfg=None, now=None):
    """Prune expired run event logs and daily trace files when `retention_days`
    is configured (> 0). Off (0 / unset) by default so nothing is ever removed
    unless explicitly requested. Never touches audit.jsonl, sessions, or agents."""
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        days = int(cfg.get("retention_days") or 0)
    except (TypeError, ValueError):
        days = 0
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
            if not name.endswith(".jsonl"):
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
