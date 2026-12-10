"""What the engines have told us about their models, kept across restarts.

The capability table says what a model can do; the engine may serve less
(measured: DeepSeek-V4 vision at 262k under a 1M manifest). Its overflow
error names the window it really serves, and that figure is believed from
then on, for every client, after a reload too (the Playground used to keep
it in the tab and forget it).

    facts = ModelFacts("data/model_facts.json")
    facts.learn_ctx("deepseek-v4", 262144)
    facts.ctx("deepseek-v4")            # 262144, or None when never learned

It also keeps each model's capability card for the router (router.py): the
speed measured on real turns, how often its requests fail, when it was last
live, and whatever a person set by hand (tier, tools, vision, thinking).
"""
import json
import math
import os
import threading
import time


class ModelFacts:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._served = {}       # model -> the window its engine said it serves, at the last look that named one
        self.facts = {}
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.facts = {k: v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def ctx(self, model, served_ctx=None):
        with self._lock:
            if not isinstance(served_ctx, bool) and isinstance(served_ctx, int) and served_ctx > 0:
                self._served[model] = served_ctx
            else:
                served_ctx = self._served.get(model)        # (a look that names no window goes by the last that did)
            rec = self.facts.get(model)
            if not isinstance(rec, dict):
                return None
            v = rec.get("ctx")
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                return None
            if served_ctx is not None:
                at_learn = rec.get("served_ctx")
                # learned under another window (the engine was restarted with one), or larger than the one served
                # now: not this window's figure. It is kept, not thrown away: one look that was told another
                # window (a gateway that missed a refresh) must not cost what the engine said, and the engine
                # may serve that window again
                if (isinstance(at_learn, int) and not isinstance(at_learn, bool) and at_learn != served_ctx) or v > served_ctx:
                    return None
            return v

    def learn_ctx(self, model, window, served_ctx=None):
        if not model or isinstance(window, bool) or not isinstance(window, int) or window <= 0:
            return
        sc = served_ctx if (not isinstance(served_ctx, bool) and isinstance(served_ctx, int) and served_ctx > 0) else None
        with self._lock:
            rec = self.facts.setdefault(model, {})
            if rec.get("ctx") == window and rec.get("served_ctx") == sc:
                return
            rec.update(ctx=window, learned=round(time.time(), 3))
            if sc is not None:
                rec["served_ctx"] = sc
            else:
                rec.pop("served_ctx", None)
            self._save()

    def caps(self, model, caps):
        """caps with what the engine said it serves laid over the table's."""
        learned = self.ctx(model)
        return dict(caps, ctx=learned) if learned else caps

    # ---- capability cards (router.py): what was measured, and what a person set ----
    CARD_KEYS = ("tier", "tools", "vision", "thinking", "speed", "uncensored")

    def card(self, model):
        """What is known about this model beyond the capability table: measured
        speed and failures, when it was last live, and anything set by hand."""
        base = (model or "").rsplit("@", 1)[0]
        with self._lock:
            bc = (self.facts.get(base) or {}).get("card")
            mc = (self.facts.get(model) or {}).get("card") if model != base else None
            out = dict(bc) if isinstance(bc, dict) else {}
            if isinstance(mc, dict):
                out.update(mc)
            return out

    def set_card(self, model, fields):
        """A person's word on a model (the Agents screen): it wins over every guess. A
        field set to None goes back to being guessed."""
        if not model or not isinstance(fields, dict):
            return {}
        with self._lock:
            c = self.facts.setdefault(model, {}).setdefault("card", {})
            for k in self.CARD_KEYS:
                if k not in fields:
                    continue
                v = fields[k]
                if v in (None, ""):
                    c.pop(k, None)
                elif k in ("tier", "speed"):
                    c[k] = str(v)
                else:
                    c[k] = bool(v)
            self._save()
            return dict(c)

    def learn_speed(self, model, tok_s):
        """A measured decode speed, folded into a running average."""
        if not model or isinstance(tok_s, bool) or not isinstance(tok_s, (int, float)) or not math.isfinite(tok_s) or tok_s <= 0 or tok_s > 5000:
            return
        with self._lock:
            c = self.facts.setdefault(model, {}).setdefault("card", {})
            old = c.get("tok_s")
            has_old = not isinstance(old, bool) and isinstance(old, (int, float)) and math.isfinite(old)
            c["tok_s"] = round(float(tok_s) if not has_old else old * 0.8 + float(tok_s) * 0.2, 2)
            c["samples"] = int(c.get("samples") or 0) + 1
            if c["samples"] <= 5 or c["samples"] % 10 == 0:       # the first few at once, then now and then
                self._save()

    def learn_outcome(self, model, ok):
        """Whether a request to this model worked: a failure rate over its recent requests."""
        if not model:
            return
        with self._lock:
            c = (self.facts.get(model) or {}).get("card")
            if not c:
                return          # a name nothing here ever served (a typo, another gateway's model): no card is made of it
            old = c.get("fail_rate")
            has_old = not isinstance(old, bool) and isinstance(old, (int, float)) and math.isfinite(old)
            x = 0.0 if ok else 1.0
            new = round(x if not has_old else old * 0.9 + x * 0.1, 4)
            old_v = old if has_old else 0.0
            changed = (new >= 0.01) != (old_v >= 0.01) or abs(new - old_v) >= 0.05
            c["fail_rate"] = new
            if changed:
                self._save()

    def seen_live(self, models, now=None):
        """These models are live now. Kept so that, when one is gone, the router can say which was down."""
        now = now if now is not None else time.time()
        with self._lock:
            dirty = False
            for m in models or []:
                if not m:
                    continue
                c = self.facts.setdefault(m, {}).setdefault("card", {})
                if now - float(c.get("last_live") or 0) >= 600:
                    c["last_live"] = round(now, 1)
                    dirty = True
            if dirty:
                self._save()

    def note_serving(self, recipe, names, rack=None, now=None):
        """What a rack serves now: remembered, so that when it stops the router knows which recipe brings it back."""
        if not recipe:
            return
        now = now if now is not None else time.time()
        rec = {"recipe": str(recipe), "names": sorted(set(n for n in names or [] if n)), "rack": rack}
        rkey = "@serving:" + str(rack) if rack else None
        with self._lock:
            cur = self.facts.get(rkey or "@serving") or {}
            gcur = self.facts.get("@serving") or {}
            same_rack = {k: cur.get(k) for k in rec} == rec and now - float(cur.get("at") or 0) < 600
            same_glob = {k: gcur.get(k) for k in rec} == rec and now - float(gcur.get("at") or 0) < 600
            if same_rack and same_glob:
                return
            stamped = dict(rec, at=round(now, 1))
            self.facts["@serving"] = stamped
            if rkey:
                self.facts[rkey] = dict(stamped)
            self._save()

    def last_serving(self, rack=None):
        with self._lock:
            if rack:
                d = self.facts.get("@serving:" + str(rack))
                if isinstance(d, dict) and d.get("recipe"):
                    return dict(d)
                g = self.facts.get("@serving")
                if isinstance(g, dict) and g.get("recipe") and g.get("rack") == rack:
                    return dict(g)
                return {}
            d = self.facts.get("@serving")
            return dict(d) if isinstance(d, dict) and d.get("recipe") else {}

    def all_last_serving(self):
        with self._lock:
            out = {}
            for k, v in self.facts.items():
                if k.startswith("@serving:") and isinstance(v, dict) and v.get("recipe"):
                    out[k.split(":", 1)[1]] = dict(v)
            g = self.facts.get("@serving")
            if isinstance(g, dict) and g.get("recipe") and g.get("rack") and g["rack"] not in out:
                out[str(g["rack"])] = dict(g)
            return out

    def _save(self):
        tmp = "%s.tmp.%d.%d" % (self.path, os.getpid(), threading.get_ident())
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.facts, f, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
