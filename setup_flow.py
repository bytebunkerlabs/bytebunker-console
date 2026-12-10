"""First-run local setup flow ("Set it all up", docs/PLAN-SETUP.md Step 2).

Drives local installation of bundled dgx-serve, asks once before downloading
model weights, launches the selected recipe via `rack up`, connects the local
gateway, and runs a 10-question maths smoke evaluation so the served model gets
an immediate baseline score. Progress is persisted to `setup_state.json` so an
interrupted or cancelled setup resumes cleanly from the step it was on.
"""
import json
import os
import re
import subprocess
import threading
import time

STEPS = (
    ("install", "Put dgx-serve on this computer, from the app itself"),
    ("approve", "Confirm the model and its download size"),
    ("serve", "Serve the model and connect it to the Playground"),
    ("eval", "Run the first 10 maths tests for a baseline score"),
)
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_RECIPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


def _default_state():
    return {
        "state": "idle",          # idle | running | stopped | error | done
        "recipe": "",
        "approved_recipe": "",
        "model": "",
        "error": "",
        "updated": 0,
        "steps": {k: {"status": "pending", "detail": ""} for k, _ in STEPS},
        "eval": None,
    }


def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _with_disk(recs, free_gb):
    """Each recipe with disk_ok: whether its weights fit the free disk. None when either is not known."""
    return [dict(r, disk_ok=(r["weights_gb"] <= free_gb) if _real(r.get("weights_gb")) and _real(free_gb) else None)
            for r in recs]


def _smallest_fit(recs):
    """The recipe to suggest: the smallest that fits this computer's memory and its disk, or None.
    The first one listed is never taken in its place: a list starts with whatever sorts first."""
    ok = [r for r in recs if r.get("fits") is True and r.get("disk_ok") is not False]
    ok.sort(key=lambda r: (not _real(r.get("weights_gb")), r["weights_gb"] if _real(r.get("weights_gb")) else 0))
    return ok[0] if ok else None


class SetupWizard:
    def __init__(self, data_dir, deps):
        self.path = os.path.join(data_dir, "setup_state.json")
        self.deps = deps
        self._lock = threading.RLock()
        self._here_cache = [0.0, None]
        self._data = self._load()

    def _load(self):
        base = _default_state()
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for k in ("state", "recipe", "approved_recipe", "model", "error", "updated", "eval"):
                    if k in raw:
                        base[k] = raw[k]
                if isinstance(raw.get("steps"), dict):
                    for sk, _ in STEPS:
                        sv = raw["steps"].get(sk)
                        if isinstance(sv, dict):
                            base["steps"][sk] = {
                                "status": str(sv.get("status") or "pending"),
                                "detail": str(sv.get("detail") or ""),
                            }
        except (OSError, ValueError):
            pass
        if base["state"] == "running":
            base["state"] = "stopped"
        return base

    def _save(self):
        with self._lock:
            self._data["updated"] = int(time.time())
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = "%s.%d.tmp" % (self.path, threading.get_ident())
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp, self.path)

    def reset(self):
        with self._lock:
            self._data = _default_state()
            self._save()
            return self.status()

    def _here_info(self, max_age=30.0):
        now = time.time()
        if self._here_cache[1] is not None and now - self._here_cache[0] < max_age:
            return self._here_cache[1]
        cat = self.deps["load_catalog"]()
        info = self.deps["here"](cat)
        self._here_cache[:] = [now, info]
        return info

    def _step_list(self):
        with self._lock:
            steps = self._data.get("steps") or {}
            return [
                {
                    "id": k,
                    "title": title,
                    "status": (steps.get(k) or {}).get("status") or "pending",
                    "detail": (steps.get(k) or {}).get("detail") or "",
                }
                for k, title in STEPS
            ]

    def _set_step(self, step_id, status, detail="", emit=None):
        with self._lock:
            self._data.setdefault("steps", {})[step_id] = {"status": status, "detail": str(detail or "")[:300]}
            self._save()
        if emit:
            emit({"step": step_id, "status": status, "detail": str(detail or "")[:300]})
        bus = self.deps.get("bus")
        if bus:
            bus.publish("config", "setup", {"step": step_id, "status": status})

    def active_run_id(self):
        runs = self.deps.get("runs")
        if not runs:
            return None
        for r in runs.history(limit=20, kind="setup"):
            if r.get("state") in ("running", "queued"):
                return r.get("id")
        return None

    def status(self, probe=True):
        here = self._here_info() if probe else (self._here_cache[1] or {})
        free = self._disk_free(here)
        recs = _with_disk(list(here.get("recipes") or []) if isinstance(here, dict) else [], free)
        suggested = _smallest_fit(recs)
        shown = recs[:20]
        if suggested and suggested not in shown:
            shown = [suggested] + shown[:19]        # the page offers what is suggested, however long the list
        local_ent = self.deps["local_entry"]()
        with self._lock:
            snap = json.loads(json.dumps(self._data))
        return {
            "state": snap["state"],
            "recipe": snap["recipe"] or (suggested["name"] if suggested else ""),
            "approved_recipe": snap["approved_recipe"],
            "model": snap["model"],
            "error": snap["error"],
            "eval": snap["eval"],
            "steps": self._step_list(),
            "installed": bool(local_ent.get("installed")),
            # what rack serves here now: the page names it before anything is asked to take its place
            "serving": self._local_serving() if probe else "",
            "here": {
                "platform": here.get("platform") or "unsupported",
                "description": here.get("description") or "",
                "why_not": here.get("why_not") or "",
                "budget_mb": here.get("budget_mb") or 0,
                "needs": here.get("needs") or [],
                "disk_free_gb": free,
            } if isinstance(here, dict) else {},
            "suggested": suggested,
            "recipes": shown,
            "run": self.active_run_id(),
        }

    @staticmethod
    def _disk_free(here):
        """Free disk on this computer in GB, as the probe measured it, or None when it could not."""
        v = here.get("disk_gb") if isinstance(here, dict) else None
        return v if _real(v) else None

    def _local_recipes(self):
        """Prefer live `rack recipes --json` once installed; fall back to catalog."""
        ent = self.deps["local_entry"]()
        if ent.get("installed"):
            try:
                out = subprocess.run(self.deps["rack_cmd"](["recipes", "--json"], ent),
                                     capture_output=True, text=True, timeout=20)
                if out.returncode == 0:
                    parsed = self.deps["rack_recipes"](out.stdout)
                    here_plat = ""
                    try:
                        here_plat = json.loads(out.stdout).get("here") or ""
                    except ValueError:
                        pass
                    if parsed:
                        return [r for r in parsed if not here_plat or r.get("here", True)]
            except (OSError, subprocess.SubprocessError):
                pass
        info = self._here_info(max_age=5.0)
        return list((info or {}).get("recipes") or [])

    def _local_serving(self):
        ent = self.deps["local_entry"]()
        if not ent.get("installed"):
            return ""
        try:
            out = subprocess.run(self.deps["rack_cmd"](["status"], ent), capture_output=True, text=True, timeout=25)
            raw = _ANSI.sub("", (out.stdout or "") + (out.stderr or ""))
            return self.deps["rack_serving"](raw) or ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def run_auto(self, run, emit, recipe="", approved=False, skip_eval=False, replace=""):
        """replace: the recipe the request says may be stopped. It counts only when it is the one rack
        serves here at the serve step."""
        say = lambda t: emit({"line": str(t)})
        recipe = str(recipe or "").strip()
        replace = str(replace or "").strip()
        if recipe and not _RECIPE_RE.match(recipe):
            emit({"error": "invalid recipe name"})
            emit({"phase": "done", "exit": 1, "killed": False})
            return {"ok": False, "error": "invalid recipe name"}

        with self._lock:
            if recipe and recipe != self._data.get("recipe"):
                # Switching target recipe resets serve + eval so the new recipe runs cleanly
                self._data["recipe"] = recipe
                self._data["steps"]["serve"] = {"status": "pending", "detail": ""}
                self._data["steps"]["eval"] = {"status": "pending", "detail": ""}
            if approved and recipe:
                self._data["approved_recipe"] = recipe
            self._data["state"] = "running"
            self._data["error"] = ""
            self._save()

        def fail(step_id, msg, stopped=False):
            self._set_step(step_id, "stopped" if stopped else "failed", msg, emit=emit)
            with self._lock:
                self._data["state"] = "stopped" if stopped else "error"
                self._data["error"] = "" if stopped else str(msg)[:300]
                self._save()
            if not stopped and msg:
                emit({"error": str(msg)})
            emit({"phase": "done", "exit": 130 if stopped else 1, "killed": "cancelled" if stopped else False})
            return {"ok": False, "error": "stopped" if stopped else str(msg)}

        # ---- Step 1: Install dgx-serve locally from bundled rackcopy ----
        ent = self.deps["local_entry"]()
        with self._lock:
            # an install that failed or was cut short may have put rack on the PATH before it stopped
            # (rack init is its last step): it is run again, and says itself what is already there
            unfinished = (self._data["steps"].get("install") or {}).get("status") in ("failed", "stopped", "running")
        if ent.get("installed") and not unfinished:
            self._set_step("install", "done", "dgx-serve is installed on this computer", emit=emit)
            say("✓ dgx-serve is already on this computer")
        else:
            self._set_step("install", "running", "installing dgx-serve from this app's bundle…", emit=emit)
            say("== Step 1/4: Installing dgx-serve on this computer")
            errors, said = [], []

            def on_install_line(text):
                clean = _ANSI.sub("", text)
                if clean.startswith("BB_ERR "):
                    errors.append(clean[7:])
                elif clean != "BB_INSTALLED":
                    if clean.strip():
                        said[:] = [clean.strip()]       # the last thing it said: its reason, when it stops there
                    say(clean)

            try:
                plan = self.deps["install_plan"](self.deps["keys"], "local")
                code, killed = self.deps["run_streaming"](
                    plan["argv"], self.deps["root"], on_install_line, run.cancel_event,
                    timeout_s=1800, answers=plan["answers"],
                )
            except Exception as e:   # noqa: BLE001
                return fail("install", str(e))
            if killed == "cancelled" or run.cancelled:
                return fail("install", "stopped", stopped=True)
            if code != 0 or not self.deps["local_entry"]().get("installed"):
                return fail("install", errors[0] if errors else
                            ("%s (install exited %s)" % (said[0], code) if said else "install exited %s" % code))
            self._set_step("install", "done", "installed in ~/dgx-serve", emit=emit)

        if run.cancelled:
            return fail("approve", "stopped", stopped=True)

        # ---- Step 2: Pick best fitting recipe & ask once for download approval ----
        free = self._disk_free(self._here_info())
        recs = _with_disk(self._local_recipes(), free)
        chosen = None
        want = recipe or self._data.get("recipe") or ""
        if want:
            # a name from the request and one kept in setup_state.json are held to the same: a recipe's
            # name, one of those this computer lists, and one that fits it
            if not isinstance(want, str) or not _RECIPE_RE.match(want):
                return fail("approve", "the recipe kept from before is not a recipe's name: choose one again")
            chosen = next((r for r in recs if r.get("name") == want), None)
            if chosen is None:
                return fail("approve", "%s is not one of the recipes this computer lists: choose another" % want)
            if chosen.get("fits") is False:
                return fail("approve", "%s does not fit this computer's memory: choose a smaller one" % want)
            if chosen.get("disk_ok") is False:
                return fail("approve", "%s needs %.1f GB of disk and %s GB is free: free some, or choose a smaller one"
                            % (want, chosen["weights_gb"], free))
        else:
            chosen = _smallest_fit(recs)
        if not chosen or not chosen.get("name"):
            return fail("approve", "no recipe fits this computer's memory and disk: Deploy lists them all, "
                                   "and serves on other machines")

        rname = chosen["name"]
        w_gb = chosen.get("weights_gb")
        size_txt = ("%.1f GB" % w_gb) if isinstance(w_gb, (int, float)) and w_gb else "model weights"
        with self._lock:
            self._data["recipe"] = rname
            if approved:
                self._data["approved_recipe"] = rname
            already_ok = self._data.get("approved_recipe") == rname
            self._save()

        if not already_ok:
            self._set_step("approve", "running", "waiting to confirm %s (%s)…" % (rname, size_txt), emit=emit)
            prompt = "Download %s and serve %s on this computer?" % (size_txt, rname)
            emit({"approval_needed": {"recipe": rname, "weights_gb": w_gb, "prompt": prompt}})
            approvals = self.deps.get("approvals")
            if approvals is not None:
                decision = approvals.ask(
                    run,
                    "setup_download",
                    {"recipe": rname, "size": size_txt, "weights_gb": w_gb, "model": chosen.get("model") or ""},
                    session="setup",
                    meta={"title": prompt},
                )
                if decision not in ("once", "always", "allow", True):
                    return fail("approve", "download cancelled", stopped=True)
            with self._lock:
                self._data["approved_recipe"] = rname
                self._save()
        self._set_step("approve", "done", "%s (%s)" % (rname, size_txt), emit=emit)

        if run.cancelled:
            return fail("serve", "stopped", stopped=True)

        # ---- Step 3: Serve the model (`rack up`) & connect local gateway ----
        gw = self.deps["gw"]
        serving_now = self._local_serving()
        with self._lock:
            serve_done = (self._data["steps"].get("serve") or {}).get("status") == "done"
        if serve_done and serving_now == rname and gw.models:
            say("✓ %s is already serving and connected" % rname)
        else:
            if serving_now and serving_now != rname and replace != serving_now:
                # what serves here now stops only when the request names it: never on the wizard's own say
                return fail("serve", "%s is serving on this computer now, and serving %s would stop it: "
                                     "say that it may stop, or stop it first on Deploy" % (serving_now, rname))
            self._set_step("serve", "running", "starting %s…" % rname, emit=emit)
            say("== Step 3/4: Serving %s on this computer" % rname)
            if serving_now == rname:
                say("%s is serving here already" % rname)
            else:
                ent = self.deps["local_entry"]()
                try:
                    argv = self.deps["rack_cmd"](["up", rname] + (["--replace"] if serving_now else []), ent)
                    code, killed = self.deps["run_streaming"](
                        argv, self.deps["root"], lambda ln: say(_ANSI.sub("", ln)),
                        run.cancel_event, timeout_s=3600,
                    )
                except Exception as e:   # noqa: BLE001
                    return fail("serve", str(e))
                if killed == "cancelled" or run.cancelled:
                    return fail("serve", "stopped", stopped=True)
                if code != 0:
                    return fail("serve", "rack up %s exited %s" % (rname, code))
            added = self.deps["connect_local"](emit)
            gw.refresh(force=True)
            if added:
                say("connected local gateway: " + ", ".join("%s=%s" % kv for kv in sorted(added.items())))

        gw.refresh(force=True)
        model_id = ""
        if gw.models:
            # Prefer a model whose id matches the recipe/model, else first live model
            hint = (chosen.get("model") or rname).lower().split("/")[-1]
            ids = [m["id"] if isinstance(m, dict) else str(m) for m in gw.models if (m.get("id") if isinstance(m, dict) else m)]
            model_id = next((mid for mid in ids if hint in mid.lower() or rname.lower() in mid.lower()), ids[0] if ids else "")
        if not model_id:
            return fail("serve", "the engine started, but no model answered on /v1/models yet")
        with self._lock:
            self._data["model"] = model_id
            self._save()
        self._set_step("serve", "done", "serving %s" % model_id, emit=emit)

        # ---- Step 4: Run 10 maths smoke tests for baseline score ----
        if skip_eval:
            self._set_step("eval", "done", "skipped", emit=emit)
        else:
            with self._lock:
                eval_done = (self._data["steps"].get("eval") or {}).get("status") == "done" and self._data.get("eval")
            if eval_done:
                say("✓ Baseline maths score already recorded")
            else:
                self._set_step("eval", "running", "asking 10 maths questions on %s…" % model_id, emit=emit)
                say("== Step 4/4: Running 10 maths smoke tests on %s" % model_id)
                try:
                    erun, erec = self.deps["eval_start"]("maths", model_id, opts={"limit": 10}, source="setup")
                    while not erun.done_event.wait(0.5):
                        if run.cancelled:
                            self.deps["runs"].cancel(erun.id)
                            return fail("eval", "stopped", stopped=True)
                    final = self.deps["evals_store"].run(erec["id"]) or {}
                    passed = final.get("passed") or 0
                    total = final.get("total") or 10
                    score = final.get("score")
                    summary = "%d/%d correct%s" % (
                        passed, total,
                        (" (%d%%)" % round(score * 100)) if isinstance(score, (int, float)) else "",
                    )
                    with self._lock:
                        self._data["eval"] = {"id": erec["id"], "passed": passed, "total": total, "score": score}
                        self._save()
                    self._set_step("eval", "done", summary, emit=emit)
                    say("✓ Baseline score for %s: %s" % (model_id, summary))
                except Exception as e:   # noqa: BLE001
                    # Do not fail the whole setup if smoke eval could not run; model is already serving!
                    note = "model is ready (smoke test skipped: %s)" % str(e)[:140]
                    self._set_step("eval", "done", note, emit=emit)
                    say(note)

        with self._lock:
            self._data["state"] = "done"
            self._data["error"] = ""
            self._save()
        emit({"setup_done": {"recipe": rname, "model": model_id, "eval": self._data.get("eval")}})
        emit({"phase": "done", "exit": 0, "killed": False})
        trace = self.deps.get("trace")
        if trace:
            trace.log("setup", action="auto", recipe=rname, model=model_id, ok=True, run=run.id)
        return {"ok": True, "recipe": rname, "model": model_id}
