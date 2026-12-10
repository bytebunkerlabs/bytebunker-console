"""configstore.py: a config transaction that fails changes nothing, and what retention removes."""
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import configstore  # noqa: E402
import traces as tracemod  # noqa: E402


class TransactionTest(unittest.TestCase):
    def test_a_block_that_raises_leaves_the_live_config_as_it_was(self):
        cfg = {"a": 1, "keys": [{"id": "k1"}]}
        calls = []
        store = configstore.ConfigStore(cfg, refresh=lambda: calls.append("refresh"), save=lambda: calls.append("save"))
        with self.assertRaises(RuntimeError):
            with store.transaction() as c:
                c["half"] = "written"
                c["keys"].append({"id": "k2"})
                del c["a"]
                raise RuntimeError("boom")
        self.assertIs(store.cfg, cfg)                      # the same dict: everything that holds it sees it restored
        self.assertEqual(cfg, {"a": 1, "keys": [{"id": "k1"}]})
        self.assertEqual(calls, ["refresh"])               # and nothing was saved
        self.assertTrue(store.lock.acquire(blocking=False))
        store.lock.release()
        # a block that ends well is kept and saved, as before
        with store.transaction() as c:
            c["b"] = 2
        self.assertEqual(cfg, {"a": 1, "keys": [{"id": "k1"}], "b": 2})
        self.assertEqual(calls, ["refresh", "refresh", "save"])


class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = time.time() - 400 * 86400

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, old=True):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"kind": "x"}\n')
        if old:
            os.utime(path, (self.old, self.old))
        return path

    def names(self, sub):
        return sorted(os.listdir(os.path.join(self.tmp, sub)))

    def test_zipped_days_are_pruned_and_the_run_index_is_kept(self):
        today = time.strftime("%Y-%m-%d") + ".jsonl"
        for rel in ("runs/r-old.jsonl", "runs/index.jsonl", "traces/2020-01-02.jsonl", "traces/2020-01-03.jsonl"):
            self.put(rel)
        self.put("runs/r-new.jsonl", old=False)
        self.put("traces/" + today, old=False)
        self.put("traces/notes.txt")
        # what the app does to a day of traces once it is over: it zips it
        tracemod.TraceLog(self.tmp).compress_old()
        self.assertEqual(self.names("traces"), ["2020-01-02.jsonl.gz", "2020-01-03.jsonl.gz", today, "notes.txt"])
        self.put("traces/2020-01-04.jsonl")                # and one day it has not zipped yet
        got = configstore.prune_old_records(self.tmp, {"retention_days": 14})
        self.assertEqual(self.names("traces"), [today, "notes.txt"])
        self.assertEqual(self.names("runs"), ["index.jsonl", "r-new.jsonl"])
        self.assertEqual(got, {"pruned_runs": 1, "pruned_traces": 3, "retention_days": 14})

    def test_only_a_whole_number_of_days_counts(self):
        for bad in (True, False, "7", "soon", -3, 1.5, float("nan"), float("inf"), None, [7], {"days": 7}):
            self.assertEqual(configstore.retention_days(bad), 0, repr(bad))
        for good, days in ((0, 0), (14, 14), (14.0, 14)):
            self.assertEqual(configstore.retention_days(good), days)
        # a bad stored value is off: nothing is removed
        self.put("runs/r-old.jsonl")
        self.put("traces/2020-01-02.jsonl")
        for bad in (True, "7", -3, float("nan")):
            got = configstore.prune_old_records(self.tmp, {"retention_days": bad})
            self.assertEqual(got, {"pruned_runs": 0, "pruned_traces": 0, "retention_days": 0}, repr(bad))
        self.assertEqual((self.names("runs"), self.names("traces")), (["r-old.jsonl"], ["2020-01-02.jsonl"]))


if __name__ == "__main__":
    unittest.main()
