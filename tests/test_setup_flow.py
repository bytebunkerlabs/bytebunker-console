"""Tests for SetupWizard (S5.2), ConfigStore + rolling retention (S6.1), and /api/setup + /api/rack fit/new."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
sys.path.insert(0, ROOT)

import approvals as approvalsmod  # noqa: E402
import configstore as cfgstoremod  # noqa: E402
import events as eventsmod  # noqa: E402
import setup_flow as setupmod  # noqa: E402


class _FakeRun:
    def __init__(self, rid="r-setup-1"):
        self.id = rid
        self.cancel_event = threading.Event()

    @property
    def cancelled(self):
        return self.cancel_event.is_set()


class SetupWizardUnitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.installed = False
        self.serving = ""
        self.gw_models = []
        self.bus = eventsmod.EventBus(self.tmp)
        self.approvals = approvalsmod.Approvals(self.bus)
        self.eval_runs = {}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_wizard(self, on_streaming=None):
        gw = types.SimpleNamespace(
            models=self.gw_models,
            refresh=lambda force=False: None,
        )
        evals_store = types.SimpleNamespace(
            run=lambda eid: self.eval_runs.get(eid),
        )

        def eval_start(set_id, model_id, opts=None, source="setup"):
            eid = "e-smoke123"
            self.eval_runs[eid] = {"id": eid, "passed": 9, "total": 10, "score": 0.9}
            done_ev = threading.Event()
            done_ev.set()
            return types.SimpleNamespace(id="r-eval-1", done_event=done_ev), {"id": eid}

        def default_streaming(argv, cwd, on_line, cancel_ev, timeout_s=60, answers=None):
            if on_streaming:
                return on_streaming(argv, on_line, cancel_ev)
            if "up" in argv:
                on_line("serving qwen3-8b")
                self.serving = "qwen3-8b"
                self.gw_models[:] = [{"id": "Qwen/Qwen3-8B", "gateway": "local"}]
                return 0, False
            on_line("installed ok")
            self.installed = True
            return 0, False

        deps = {
            "local_entry": lambda: {"name": "local", "local": True, "installed": self.installed, "ssh": "local"},
            "install_plan": lambda keys, target: {"argv": ["install-dgx"], "answers": ""},
            "keys": None,
            "rack_cmd": lambda args, r: ["rack"] + list(args),
            "rack_recipes": lambda text: [
                {"name": "qwen3-8b", "model": "Qwen/Qwen3-8B", "fits": True, "weights_gb": 5.2, "engine": "vllm"},
            ],
            "rack_serving": lambda raw: self.serving,
            "run_streaming": default_streaming,
            "connect_local": lambda emit=None: {"gateway": "local"},
            "here": lambda cat=None: {
                "platform": "linux-nvidia",
                "description": "Linux · NVIDIA RTX 4090",
                "budget_mb": 22000,
                "recipes": [{"name": "qwen3-8b", "model": "Qwen/Qwen3-8B", "fits": True, "weights_gb": 5.2, "engine": "vllm"}],
            },
            "load_catalog": lambda: {},
            "approvals": self.approvals,
            "eval_start": eval_start,
            "evals_store": evals_store,
            "gw": gw,
            "runs": types.SimpleNamespace(history=lambda limit=20, kind=None: [], cancel=lambda rid: None),
            "bus": self.bus,
            "trace": None,
            "root": ROOT,
        }
        return setupmod.SetupWizard(self.tmp, deps)

    def test_full_4_step_flow_with_approval_and_smoke_eval(self):
        wiz = self._make_wizard()
        st0 = wiz.status(probe=True)
        self.assertEqual(st0["state"], "idle")
        self.assertEqual(st0["suggested"]["name"], "qwen3-8b")

        emitted = []
        run = _FakeRun()

        # Answer the download approval on a helper thread as soon as it is asked
        def approve_soon():
            deadline = time.time() + 5
            while time.time() < deadline:
                pending = self.approvals.list()
                if pending:
                    self.approvals.answer(pending[0]["id"], "allow", by="test")
                    return
                time.sleep(0.02)

        t = threading.Thread(target=approve_soon, daemon=True)
        t.start()
        res = wiz.run_auto(run, emitted.append)
        t.join(2)

        self.assertTrue(res["ok"], res)
        self.assertEqual(res["recipe"], "qwen3-8b")
        self.assertEqual(res["model"], "Qwen/Qwen3-8B")
        final = wiz.status()
        self.assertEqual(final["state"], "done")
        self.assertEqual({s["id"]: s["status"] for s in final["steps"]},
                         {"install": "done", "approve": "done", "serve": "done", "eval": "done"})
        self.assertEqual(final["eval"]["passed"], 9)
        # setup_state.json is persisted with 0600 mode
        mode = os.stat(wiz.path).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_cancel_mid_serve_persists_state_and_resumes_cleanly(self):
        attempts = [0]

        def flaky_serve(argv, on_line, cancel_ev):
            if "up" not in argv:
                self.installed = True
                return 0, False
            attempts[0] += 1
            if attempts[0] == 1:
                cancel_ev.set()
                return 130, "cancelled"
            self.serving = "qwen3-8b"
            self.gw_models[:] = [{"id": "Qwen/Qwen3-8B", "gateway": "local"}]
            return 0, False

        wiz = self._make_wizard(on_streaming=flaky_serve)
        run1 = _FakeRun("r-1")
        res1 = wiz.run_auto(run1, lambda _: None, approved=True)
        self.assertFalse(res1["ok"])
        self.assertEqual(wiz.status()["state"], "stopped")
        steps1 = {s["id"]: s["status"] for s in wiz.status()["steps"]}
        self.assertEqual(steps1["install"], "done")
        self.assertEqual(steps1["approve"], "done")
        self.assertEqual(steps1["serve"], "stopped")

        # Reload from disk and resume — install & approve stay done without re-asking
        wiz2 = self._make_wizard(on_streaming=flaky_serve)
        run2 = _FakeRun("r-2")
        res2 = wiz2.run_auto(run2, lambda _: None, approved=False)
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(wiz2.status()["state"], "done")


class ConfigStoreAndRetentionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_transaction_reloads_and_saves_atomically(self):
        cfg = {"a": 1}
        calls = []
        store = cfgstoremod.ConfigStore(
            cfg,
            refresh=lambda: calls.append("refresh"),
            save=lambda: calls.append("save"),
        )
        with store.transaction() as d:
            d["b"] = 2
        self.assertEqual(cfg, {"a": 1, "b": 2})
        self.assertEqual(calls, ["refresh", "save"])

    def test_prune_old_records_respects_opt_in_and_preserves_audit_and_sessions(self):
        runs_dir = os.path.join(self.tmp, "runs")
        traces_dir = os.path.join(self.tmp, "traces")
        sessions_dir = os.path.join(self.tmp, "sessions")
        os.makedirs(runs_dir)
        os.makedirs(traces_dir)
        os.makedirs(sessions_dir)
        audit_file = os.path.join(self.tmp, "audit.jsonl")
        sess_file = os.path.join(sessions_dir, "s-keep.json")
        old_run = os.path.join(runs_dir, "r-old.jsonl")
        new_run = os.path.join(runs_dir, "r-new.jsonl")
        old_trace = os.path.join(traces_dir, "2020-01-02.jsonl")
        for p in (audit_file, sess_file, old_run, new_run, old_trace):
            with open(p, "w", encoding="utf-8") as f:
                f.write("{}\n")
        now = time.time()
        os.utime(old_run, (now - 40 * 86400, now - 40 * 86400))

        # Default (retention_days unset / 0): nothing is deleted!
        res0 = cfgstoremod.prune_old_records(self.tmp, {}, now=now)
        self.assertEqual(res0["pruned_runs"], 0)
        self.assertTrue(os.path.exists(old_run))
        self.assertTrue(os.path.exists(old_trace))

        # Explicit retention_days=14: prunes expired run & trace, keeps audit & sessions!
        res1 = cfgstoremod.prune_old_records(self.tmp, {"retention_days": 14}, now=now)
        self.assertEqual(res1["pruned_runs"], 1)
        self.assertEqual(res1["pruned_traces"], 1)
        self.assertFalse(os.path.exists(old_run))
        self.assertTrue(os.path.exists(new_run))
        self.assertFalse(os.path.exists(old_trace))
        self.assertTrue(os.path.exists(audit_file))
        self.assertTrue(os.path.exists(sess_file))


if __name__ == "__main__":
    unittest.main()
