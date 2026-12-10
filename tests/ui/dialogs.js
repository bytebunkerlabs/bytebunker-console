// Browser journeys for the app's own confirm and notice dialogs (window.__bbForceModal: under a driven
// browser the page would otherwise ask through the native ones), and for screens that ask through
// them or sit beside them: Sessions, the client keys card, the Court tab, Deploy.
const { chromium } = require("playwright-core");
const { execFileSync } = require("child_process");
const path = require("path");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797";
const post = (p, body) => fetch(BASE + p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const get = (p) => fetch(BASE + p).then((r) => r.json());
const del = (p) => fetch(BASE + p, { method: "DELETE" }).then((r) => r.json()).catch(() => ({}));
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } };

// What `rack fit --json` prints, from dgx-serve's own verdicts (py/fit.py assess): one that fits, one
// that does not, and a repo of GGUF files. No network: the sizes are given, not looked up.
const FITS = JSON.parse(execFileSync(process.env.PYTHON || "python3", ["-c", `
import sys, json
sys.path.insert(0, "vendor/dgx-serve/py")
import fit, rackfit
def verdicts(gb, engine="vllm"):
    return fit.assess(gb * 1e9, 73728, None, 40960, "mac", 48000, 1, engine)[1]
quants = []
for name, gb in (("model.Q4_K_M.gguf", 5.0), ("model.Q8_0.gguf", 60.0)):
    q = verdicts(gb, "llamacpp")[0]
    quants.append({"file": name, "bytes": int(gb * 1e9), "needs_gb": q["needs_gb"], "fits": q["fits"], "max_context": q["max_context"]})
print(json.dumps({"org/small": {"schema": 1, "repo": "org/small", "verdicts": verdicts(16.4)},
                  "org/big": {"schema": 1, "repo": "org/big", "verdicts": verdicts(90.0)},
                  "org/model-GGUF": {"schema": 1, "repo": "org/model-GGUF", "quants": quants,
                                     "usable_gb": round(rackfit.usable_gb("mac", 48000, 1), 1)}}))
`], { cwd: path.join(__dirname, "..", ".."), env: Object.assign({}, process.env, { PYTHONDONTWRITEBYTECODE: "1" }) }).toString());

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  // (one journey makes the key list fail on purpose, and reloads cut requests in flight)
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_FAILED|ERR_ABORTED|ERR_NETWORK_IO_SUSPENDED|Failed to load resource/.test(m.text())) errors.push("console: " + m.text()); });
  await page.addInitScript(() => {
    window.__bbForceModal = true;
    // a dialog as a reader of the page meets it: its role, its name, what it says, where focus is
    window.__look = (id) => {
      const w = document.getElementById(id);
      if (!w) return null;
      const named = (attr) => { const e = document.getElementById(w.getAttribute(attr) || ""); return e ? e.textContent : null; };
      return { role: w.getAttribute("role"), modal: w.getAttribute("aria-modal"), name: named("aria-labelledby"), says: named("aria-describedby"),
               focus: document.activeElement ? document.activeElement.textContent : "", inside: w.contains(document.activeElement), count: document.querySelectorAll("#" + id).length };
    };
  });
  await page.goto(BASE + "/");
  await sleep(1500);
  const nav = (s) => page.evaluate((n) => document.querySelector('[data-nav="' + n + '"]').click(), s);
  const journey = async (name, fn) => { try { await fn(); } catch (e) { check(name + ": the journey ran through", false, String(e.message).split("\n")[0]); } };
  const shut = () => page.evaluate(() => { for (const id of ["bb-notice-dialog", "bb-confirm-dialog"]) { const w = document.getElementById(id); if (w) (w.querySelector("button") || w).click(); } });

  // ---- the dialogs themselves: the page's own, and the module's copy of them (public/js/dialogs.js)
  await page.evaluate(async () => {
    const m = await import("/js/dialogs.js");
    // the module hands over to the page's functions when they are there: without them, its own
    const alone = (fn) => (...a) => {
      const kept = [window.__bbAskConfirm, window.__bbShowNotice];
      delete window.__bbAskConfirm; delete window.__bbShowNotice;
      try { return fn(...a); } finally { window.__bbAskConfirm = kept[0]; window.__bbShowNotice = kept[1]; }
    };
    window.__dlg = { page: { ask: window.__bbAskConfirm, say: window.__bbShowNotice }, module: { ask: alone(m.askConfirm), say: alone(m.showNotice) } };
    window.__ans = {};
  });
  for (const who of ["page", "module"]) {
    const of = who === "page" ? "the page's dialogs" : "the module's dialogs";
    await journey(of, async () => {
      await shut();
      await nav("playground");
      await page.focus("#input");
      // a question about removing something
      await page.evaluate((w) => { window.__ans = {}; window.__dlg[w].ask("Remove it?", { danger: true, okLabel: "Remove" }).then((v) => { window.__ans.a = v; }); }, who);
      const a = await page.evaluate(() => window.__look("bb-confirm-dialog"));
      check(of + ": a danger confirm opens with focus on Cancel", !!a && a.focus === "Cancel", JSON.stringify(a));
      check(of + ": a confirm is a dialog with a name and its question", !!a && a.role === "dialog" && a.modal === "true" && a.name === "Confirm" && a.says === "Remove it?", JSON.stringify(a));
      const tabs = [];
      for (let i = 0; i < 3; i++) { await page.keyboard.press("Tab"); tabs.push(await page.evaluate(() => { const l = window.__look("bb-confirm-dialog"); return l ? (l.inside ? l.focus : "outside") : "gone"; })); }
      check(of + ": Tab stays inside the dialog", tabs.join(",") === "Remove,Cancel,Remove", tabs.join(","));
      await page.keyboard.press("Escape");
      await sleep(100);
      check(of + ": Escape answers no, and focus goes back to where it was", (await page.evaluate(() => window.__ans.a)) === false &&
            (await page.evaluate(() => document.activeElement.id)) === "input", JSON.stringify(await page.evaluate(() => [window.__ans.a, document.activeElement.id || document.activeElement.tagName])));
      // any other question opens on its action
      await page.evaluate((w) => { window.__dlg[w].ask("Go on?", { okLabel: "Go" }).then((v) => { window.__ans.b = v; }); }, who);
      const b = await page.evaluate(() => window.__look("bb-confirm-dialog"));
      await page.keyboard.press("Enter");
      await sleep(100);
      check(of + ": another confirm opens on its action, and Enter takes it", !!b && b.focus === "Go" && (await page.evaluate(() => window.__ans.b)) === true, JSON.stringify(b));
      // a second question while one is up
      await page.evaluate((w) => { window.__dlg[w].ask("one").then((v) => { window.__ans.c = v; }); window.__dlg[w].ask("two").then((v) => { window.__ans.d = v; }); }, who);
      await sleep(100);
      const c = await page.evaluate(() => [window.__ans.c, window.__look("bb-confirm-dialog")]);
      check(of + ": a confirm that is replaced answers no at once, and one dialog is left", c[0] === false && !!c[1] && c[1].count === 1 && c[1].says === "two", JSON.stringify(c));
      await page.keyboard.press("Escape");
      // two notices
      await page.evaluate((w) => { window.__dlg[w].say("first notice"); window.__dlg[w].say("second notice"); }, who);
      const n = await page.evaluate(() => window.__look("bb-notice-dialog"));
      check(of + ": a second notice does not lose the first", !!n && n.count === 1 && /first notice/.test(n.says || "") && /second notice/.test(n.says || ""), JSON.stringify(n));
      check(of + ": a notice is an alert dialog with a name", !!n && n.role === "alertdialog" && n.name === "Notice" && n.focus === "OK", JSON.stringify(n));
      await page.keyboard.press("Tab");
      const stay = await page.evaluate(() => window.__look("bb-notice-dialog"));
      await page.click("#bb-notice-dialog button");
      check(of + ": Tab stays on the notice, and closing it puts focus back", !!stay && stay.inside && (await page.evaluate(() => document.activeElement.id)) === "input",
            JSON.stringify([stay, await page.evaluate(() => document.activeElement.id || document.activeElement.tagName)]));
      // no key listener is left behind: the next Enter typed is a new line in the box it is typed in
      await page.evaluate(() => { let e = document.querySelector("#sys"); while (e) { if (e.tagName === "DETAILS") e.open = true; e = e.parentElement; } document.querySelector("#sys").value = ""; });
      await page.focus("#sys");
      await page.keyboard.type("one"); await page.keyboard.press("Enter"); await page.keyboard.type("two");
      check(of + ": no key listener stays behind (Enter typed afterwards is a new line)", (await page.inputValue("#sys")) === "one\ntwo", JSON.stringify(await page.inputValue("#sys")));
      await page.evaluate(() => { const s = document.querySelector("#sys"); s.value = ""; s.dispatchEvent(new Event("input")); });
    });
  }

  // ---- Sessions: delete through the app's dialog, with Cancel and with Delete
  await journey("delete a session", async () => {
    await shut();
    await post("/api/sessions", { id: "s-uidlg-x", title: "a chat to delete", model: "fake-model", turns: 2, chars: 10, updated: Date.now(),
                                  messages: [{ role: "user", content: "a chat to delete" }, { role: "bot", content: "yes" }] });
    await nav("sessions");
    const row = page.locator("#sessions-box .trow", { hasText: "a chat to delete" });
    await row.locator(".del").click();
    const q = await until(() => page.evaluate(() => window.__look("bb-confirm-dialog")), 4000);
    check("sessions: Delete asks in the app's dialog, on Cancel", !!q && q.says === "Delete this session?" && q.focus === "Cancel", JSON.stringify(q));
    await page.click("#bb-confirm-dialog button:has-text('Cancel')");
    await sleep(500);
    check("sessions: Cancel keeps the session", (await get("/api/sessions")).some((s) => s.id === "s-uidlg-x") && (await row.count()) === 1);
    await row.locator(".del").click();
    await page.click("#bb-confirm-dialog button:has-text('Delete')");
    const gone = await until(async () => !(await get("/api/sessions")).some((s) => s.id === "s-uidlg-x"), 5000);
    check("sessions: Delete removes it, from the server and from the list", gone && (await until(async () => (await row.count()) === 0, 4000)));
  });
  await del("/api/sessions?id=s-uidlg-x");

  // ---- Gateways: the client keys card
  const KEYS = /\/api\/client-keys$/;
  await journey("the client keys card", async () => {
    await shut();
    await nav("gateways");
    await page.waitForSelector("#client-keys-card .card");
    const card = page.locator("#client-keys-card");
    await card.locator("input.text-input").fill("ui-journey");
    await card.locator("button", { hasText: "Create client key" }).click();
    await page.waitForFunction(() => /shown once/.test(document.querySelector("#client-keys-card").innerText));
    const made = (await get("/api/client-keys")).keys.find((k) => k.name === "ui-journey");
    const shown = await card.innerText();
    check("client keys: Create shows the new key once, and the server has it", !!made && /sk-bb-[A-Za-z0-9_-]{20,}/.test(shown) && shown.includes(made.prefix), shown.replace(/\n+/g, " | ").slice(0, 200));
    const look = await page.evaluate(() => {
      const c = document.querySelector("#client-keys-card .card"), pt = c.querySelector(".pill .pt");
      return { pill: pt.textContent, pillHeight: Math.round(pt.getBoundingClientRect().height),
               cut: [...c.querySelectorAll("code")].slice(0, 2).map((x) => x.scrollWidth > x.clientWidth + 1),
               tokens: ["--panel-2", "--line-2"].map((t) => getComputedStyle(document.documentElement).getPropertyValue(t).trim() !== "") };
    });
    check("client keys: the count pill is on one line", look.pillHeight < 22 && /client key/.test(look.pill), JSON.stringify(look));
    check("client keys: the two snippet boxes show all of their text", look.cut.length === 2 && !look.cut[0] && !look.cut[1], JSON.stringify(look));
    check("client keys: the colours the card uses are defined", look.tokens.every(Boolean), JSON.stringify(look));
    const mine = card.locator("div", { has: page.locator("b", { hasText: /^ui-journey$/ }) }).last();
    await mine.locator("button", { hasText: "Revoke" }).click();
    const q = await until(() => page.evaluate(() => window.__look("bb-confirm-dialog")), 4000);
    check("client keys: Revoke asks in the app's dialog, on Cancel", !!q && /Revoke client key "ui-journey"/.test(q.says || "") && q.focus === "Cancel", JSON.stringify(q));
    await page.click("#bb-confirm-dialog button:has-text('Cancel')");
    await sleep(400);
    check("client keys: Cancel keeps the key", (await get("/api/client-keys")).keys.some((k) => k.name === "ui-journey"));
    await card.locator("div", { has: page.locator("b", { hasText: /^ui-journey$/ }) }).last().locator("button", { hasText: "Revoke" }).click();
    await page.click("#bb-confirm-dialog button:has-text('Revoke')");
    const gone = await until(async () => !(await get("/api/client-keys")).keys.some((k) => k.name === "ui-journey"), 5000);
    check("client keys: Revoke removes it, from the server and from the card", gone && (await until(async () => !(await card.innerText()).includes("ui-journey"), 4000)));
    // the list cannot be read: the card says so
    const broken = (route) => (route.request().method() === "GET" ? route.fulfill({ status: 500, json: { error: "the settings could not be read" } }) : route.continue());
    await page.route(KEYS, broken);
    try {
      await nav("playground"); await nav("gateways");
      await page.waitForSelector("#client-keys-card .card");
      const text = (await card.innerText()).replace(/\n+/g, " | ");
      check("client keys: a list that cannot be read is an error, not \"0 client keys\"", /could not be read/i.test(text) && /settings could not be read/.test(text) && !/0 client keys/i.test(text), text.slice(0, 260));
    } finally { await page.unroute(KEYS, broken); }
  });
  for (const k of ((await get("/api/client-keys")).keys || []).filter((x) => x.name === "ui-journey")) await post("/api/client-keys", { action: "revoke", id: k.id });

  // ---- Agents: the Court tab keeps "What the court is doing" when the workers are drawn again
  await journey("the Court tab", async () => {
    await shut();
    await nav("agents");
    await page.click('#agents-tabs [data-atab="court"]');
    await sleep(400);
    await page.goto(BASE + "/"); await sleep(1200);                 // (the tab is remembered: the screen opens on it and draws the workers)
    await nav("agents");
    await page.waitForSelector("#court-overview-box", { state: "visible" });
    await sleep(1500);
    const live = await page.evaluate(() => ({ tab: (document.querySelector("#agents-tabs button.on") || {}).textContent, live: !!document.querySelector("#agents-live").offsetParent, off: document.querySelector("#agents-live").dataset.off }));
    check("agents: the Court tab shows what the court is doing, also after the workers are drawn again", live.tab === "Court" && live.live, JSON.stringify(live));
    await page.click('#agents-tabs [data-atab="agents"]');
  });

  // ---- Deploy: Check fit, and re-attaching to a run
  const local = { ok: true, name: "local", local: true, installed: true, enabled: true, racks: [{ name: "local", local: true, ssh: "" }], here: "mac",
                  recipes: [{ name: "small-model", here: true, fits: true, weights_gb: 5.2, model: "org/small", mode: "solo", engine: "llamacpp" }],
                  platform: { description: "this computer" }, serving: "", rack_version: "1.0.0" };
  const sse = (frames) => ({ status: 200, contentType: "text/event-stream", body: frames.map((f) => "data: " + JSON.stringify(f) + "\n\n").join("") });
  let runs = [];              // what the server would list, newest first
  const RACK = /\/api\/rack(\?.*)?$/, RUNS = /\/api\/runs\?/, ATTACH = /\/api\/runs\/[^/]+\/events\?format=data$/;
  const rackRoute = async (route) => {
    const req = route.request();
    if (req.method() === "GET") return route.fulfill({ json: local });
    const b = JSON.parse(req.postData() || "{}");
    if (b.action === "fit") return route.fulfill({ json: { ok: true, ref: b.ref, rack: "local", fit: FITS[b.ref] || null, text: JSON.stringify(FITS[b.ref] || {}), error: null } });
    if (b.action === "status") return route.fulfill(sse([{ run: "rack-status1", kind: "rack" }, { phase: "start", host: "", rack: "local", cmd: "rack status" }, { line: "nothing is serving" }, { phase: "done", exit: 0, killed: false }]));
    return route.continue();
  };
  const runsRoute = async (route) => {       // as the server answers: one kind if asked for, the newest `limit`
    const q = new URL(route.request().url()).searchParams;
    return route.fulfill({ json: { runs: runs.filter((r) => !q.get("kind") || r.kind === q.get("kind")).slice(0, Number(q.get("limit") || 100)), seq: 0 } });
  };
  const attachRoute = async (route) => {
    const id = route.request().url().split("/api/runs/")[1].split("/")[0];
    return route.fulfill(sse([{ run: id, kind: (runs.find((r) => r.id === id) || {}).kind }, { line: "its output so far" }]));
  };
  const pane = () => page.evaluate(() => { const p = document.querySelector("#recipes-detail"); return { title: (p.querySelector(".skill-id b") || {}).textContent || "", text: p.innerText.replace(/\n+/g, " | ").slice(0, 160) }; });
  // (attached: wait for the pane to be taken; else give the page time to have taken it)
  const openDeploy = async (list, attached) => {
    runs = list;
    await page.goto(BASE + "/"); await sleep(1000);
    await nav("recipes");
    await page.waitForSelector("#hf-pull-box");
    if (attached) await until(async () => /its output so far/.test((await pane()).text), 6000); else await sleep(1500);
  };
  const live = (id, kind, title, action) => ({ id, kind, state: "running", title, started: 50, meta: action ? { action } : {} });
  const turns = Array.from({ length: 20 }, (_, i) => ({ id: "chat-t" + i, kind: "chat", state: "done", title: "turn", started: 100 - i, meta: {} }));
  await page.route(RACK, rackRoute);
  await page.route(RUNS, runsRoute);
  await page.route(ATTACH, attachRoute);
  try {
    await journey("Check fit", async () => {
      await shut();
      await openDeploy([]);
      const says = async (ref) => {
        await page.fill("#hf-model-input", ref);
        await page.click("#hf-fit-btn");
        await page.waitForFunction(() => !document.querySelector("#hf-fit-btn").disabled);
        return page.evaluate(() => { const v = document.querySelector("#hf-pull-box .hint.mono"); return { text: v.textContent, colour: v.style.color }; });
      };
      const v = FITS["org/small"].verdicts[0];
      const yes = await says("org/small");
      check("deploy: Check fit says a model fits, with what it needs and what there is", /^✓ fits/.test(yes.text) && yes.text.includes("needs ~" + v.needs_gb + " GB of " + v.usable_gb + " usable") &&
            /tokens of context/.test(yes.text) && yes.colour === "var(--ok)" && !yes.text.includes("{"), JSON.stringify(yes));
      const no = await says("org/big");
      check("deploy: Check fit says a model is too large", /^✗ too large/.test(no.text) && /does not fit/.test(no.text) && no.colour === "var(--err)" && !no.text.includes("{"), JSON.stringify(no));
      const gguf = await says("org/model-GGUF");
      check("deploy: Check fit names each GGUF file and whether it fits", /^✓ fits/.test(gguf.text) && /model\.Q4_K_M\.gguf: .*, fits/.test(gguf.text) && /model\.Q8_0\.gguf: .*does not fit/.test(gguf.text), JSON.stringify(gguf));
    });
    await journey("re-attach on Deploy", async () => {
      await shut();
      await openDeploy([live("update-1", "update", "update to 9.9.9")]);
      const own = await pane();
      check("deploy: the app's own update is never re-attached to", own.title === "" && !/re-attached/.test(own.text), JSON.stringify(own));
      await openDeploy([live("update-rack-1", "update-rack", "update dgx-serve on box")], true);
      const upd = await pane();
      check("deploy: a dgx-serve update that is running is re-attached to", upd.title === "update dgx-serve on box" && /re-attached/.test(upd.text) && /its output so far/.test(upd.text), JSON.stringify(upd));
      await openDeploy(turns.concat([live("rack-up1", "rack", "rack up small-model on local", "up")]), true);
      const far = await pane();
      check("deploy: a serve with 20 newer runs after it is found", far.title === "rack up small-model on local" && /its output so far/.test(far.text), JSON.stringify(far));
      // a serve is running, and the user asks for Status: the status stays
      await openDeploy([live("rack-up2", "rack", "rack up small-model on local", "up")], true);
      await page.click("#deploy-card button:has-text('Status')");
      await page.waitForFunction(() => /nothing is serving/.test(document.querySelector("#recipes-detail").innerText));
      await sleep(2600);
      const st = await pane();
      check("deploy: a Status the user asked for is not replaced by a re-attached run", /^rack status/.test(st.title) && /nothing is serving/.test(st.text) && !/re-attached/.test(st.text), JSON.stringify(st));
    });
  } finally {
    await page.unroute(RACK, rackRoute);
    await page.unroute(RUNS, runsRoute);
    await page.unroute(ATTACH, attachRoute);
  }

  // ---- a narrow window: the update chip stays in the sidebar
  await journey("the update chip in a narrow window", async () => {
    await shut();
    await page.setViewportSize({ width: 800, height: 700 });
    await page.goto(BASE + "/"); await sleep(1000);
    const chip = await page.evaluate(() => {
      const c = document.querySelector("#update-chip"), side = document.querySelector(".side");
      c.hidden = false; document.querySelector("#update-chip-text").textContent = "Update to 9.9.9";      // (as the desktop app shows it)
      return { shown: getComputedStyle(c).display !== "none" && c.getBoundingClientRect().width > 0, inSide: side.scrollWidth <= side.clientWidth + 1 };
    });
    check("narrow window: the update chip is still shown, inside the sidebar", chip.shown && chip.inSide, JSON.stringify(chip));
    await page.setViewportSize({ width: 1400, height: 900 });
  });

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
