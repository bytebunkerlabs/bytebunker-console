// Browser journey for Health: a stand-in rack monitor is added, its engine is sampled and charted, it stops
// answering and an alert fires (a dot on Observe, a line in the Audit log), it comes back and the alert clears,
// and a rule is changed from the screen.
const { chromium } = require("playwright-core");
const http = require("http");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797";
const post = (path, body) => fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const get = (path) => fetch(BASE + path).then((r) => r.json());
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const end = Date.now() + (ms || 30000); for (;;) { const v = await fn().catch(() => null); if (v || Date.now() > end) return v; await sleep(250); } };

// a rack monitor, as dgx-serve runs one: /v1/hello open, /v1/cluster behind its token
const engine = { kind: "vllm", port: 8000, ok: true, models: ["journey-model"], running: 2, waiting: 0, gen_tps: 42.5, prompt_tps: 900,
                 kv_pct: 37, ttft_p50: 0.6, ttft_p95: 1.9, itl_ms: 24, prefix_hit_pct: 81 };
const node = { schema: 1, name: "journey-box", role: "node", ok: true, system: { hostname: "journey-box" }, gpus: [{ name: "GPU", util: 77 }],
               mem: { used: 30e9, total: 120e9 }, disks: [{ mount: "/", used: 40, total: 100 }],
               serving: { recipe: "journey-recipe", gateway_name: "journey-model" }, engines: [engine] };
const monitor = http.createServer((req, res) => {
  const send = (code, obj) => { const b = JSON.stringify(obj); res.writeHead(code, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(b) }); res.end(b); };
  if (req.url === "/v1/hello") return send(200, { service: "rack-monitor", version: "1.0.0", schema: 1, name: "journey-box", role: "head", cluster: "journey", peers: 0 });
  if (req.url.startsWith("/v1/cluster")) {
    if (req.headers.authorization !== "Bearer journey-token") return send(401, { error: "token required" });
    return send(200, { service: "rack-monitor", schema: 1, cluster: "journey", head: "journey-box", version: "1.0.0", nodes: [node] });
  }
  send(404, { error: "not found" });
});

(async () => {
  await new Promise((r) => monitor.listen(0, "127.0.0.1", r));
  const url = "http://127.0.0.1:" + monitor.address().port;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_NETWORK_IO_SUSPENDED|ERR_ABORTED/.test(m.text())) errors.push("console: " + m.text()); });

  // ---- with no monitor: the screen says what Health reads, and the rules are there
  await page.goto(BASE + "/");
  await sleep(1000);
  check("sidebar: Cluster, Traces & Usage and Settings consolidate health & observability cleanly",
        await page.locator('.side [data-hub="cluster"]').isVisible() && await page.locator('.side [data-hub="activity"]').isVisible()
        && await page.locator('.side [data-hub="settings"]').isVisible());
  await page.click('[data-hub="cluster"]'); await page.click('[data-nav="health"]'); await sleep(900);
  let text = (await page.locator("#health-box").innerText()).replace(/\s+/g, " ");
  check("health: with no monitor it says what it reads", await page.locator("#screen-health.on").count() === 1 && text.includes("No rack monitor to read") && text.includes("All clear"), text.slice(0, 200));
  check("health: the six rules, all on", text.includes("Alert rules") && text.includes("6 of 6 on"));

  // ---- a monitor is added: its engine and its machine are sampled and charted
  const added = await post("/api/monitors", { action: "add", name: "journey", url, token: "journey-token" });
  await post("/api/health", { action: "rules", rules: { engine_down: { minutes: 0 } } });
  const sampled = await until(async () => { const d = await get("/api/health?window=3600"); return d.engines.length && d.engines[0].samples >= 2 ? d : null; });
  check("health: the engine behind the monitor is sampled", sampled && sampled.engines[0].id === "journey-box/vllm:8000", JSON.stringify(added).slice(0, 200));
  await page.click('[data-hub="activity"]'); await page.click('[data-hub="cluster"]'); await page.click('[data-nav="health"]'); await sleep(900);
  const card = page.locator('.health-card[data-id="journey-box/vllm:8000"]');
  text = (await card.innerText().catch(() => "")).replace(/\s+/g, " ");
  check("health: an engine's card, with what it did", text.includes("journey-model") && /42\.5 tok\/s/.test(text) && /2 at once/.test(text) && /answered every time/i.test(text)
        && /0\.60 s/.test(text) && /37% at most/.test(text) && /81% hits/.test(text), text.slice(0, 400));
  check("health: each number has its chart", await card.locator("svg.rk-spark:not(.empty)").count() === 5, "charts " + await card.locator("svg.rk-spark:not(.empty)").count());
  // the highest is the highest of every sample: one fast minute is not averaged away
  engine.gen_tps = 400;
  await until(async () => { const d = await get("/api/health?window=3600"); return (d.engines[0].stats.gen_tps || {}).max === 400 ? d : null; });
  engine.gen_tps = 42.5;
  await page.click('[data-hub="activity"]'); await page.click('[data-hub="cluster"]'); await page.click('[data-nav="health"]'); await sleep(900);
  check("health: the highest speed is the true highest", /highest 400\.0/.test((await card.innerText()).replace(/\s+/g, " ")), (await card.innerText()).replace(/\s+/g, " ").slice(0, 200));
  text = (await page.locator('.health-card[data-id="journey-box"]').innerText().catch(() => "")).replace(/\s+/g, " ");
  check("health: the machine's card", /machine/i.test(text) && text.includes("77%") && text.includes("25%") && text.includes("40%"), text.slice(0, 300));
  await page.click('#health-windows [data-window="604800"]'); await sleep(800);
  check("health: a week's window keeps the engine", await page.locator('#health-windows [data-window="604800"].on').count() === 1 && await card.count() === 1);
  await page.click('#health-windows [data-window="3600"]'); await sleep(500);

  // ---- the engine stops answering: an alert, seen from anywhere, and written down
  engine.ok = false;
  const fired = await until(async () => { const d = await get("/api/health/alerts"); return d.firing.length ? d : null; });
  check("health: an engine that stops answering fires an alert", fired && fired.firing[0].rule === "engine_down" && fired.firing[0].target === "journey-box", JSON.stringify(fired));
  await page.click('[data-nav="playground"]'); await sleep(1200);
  check("sidebar: a badge on Cluster while an alert fires", await until(async () => await page.locator('.side [data-hub="cluster"].alerting').count() === 1, 8000) && (await page.locator("#health-hub-n").innerText()) === "1");
  await page.click('[data-hub="cluster"]'); await page.click('[data-nav="health"]'); await sleep(900);
  text = (await page.locator("#health-alerts").innerText()).replace(/\s+/g, " ");
  check("health: the alert at the top, in words", text.includes("1 alert now") && text.includes("journey-box serves journey-model and no engine there answers."), text.slice(0, 300));
  check("health: the tab counts it", (await page.locator("#health-n").innerText()) === "1");
  await page.click('[data-hub="settings"]'); await page.click('[data-nav="audit"]'); await sleep(800);
  check("audit: the alert is in the log", (await page.locator("#audit-list").innerText()).includes("An alert fired"));

  // ---- it answers again: the alert clears, and stays in the list of what happened lately
  engine.ok = true;
  const cleared = await until(async () => { const d = await get("/api/health/alerts"); return d.firing.length ? null : d; });
  check("health: the alert clears when the engine answers again", !!cleared);
  await page.click('[data-hub="cluster"]'); await page.click('[data-nav="health"]'); await sleep(900);
  text = (await page.locator("#health-alerts").innerText()).replace(/\s+/g, " ");
  check("health: all clear, with what happened lately", text.includes("All clear") && /cleared .*lasted/i.test(text) && /fired/i.test(text), text.slice(0, 300));
  check("sidebar: the alert badge clears", await until(async () => await page.locator('.side [data-hub="cluster"].alerting').count() === 0, 8000) && (await page.locator("#health-n").innerText()) === "" && (await page.locator("#health-hub-n").innerText()) === "");

  // ---- the rules: one switched off and one number changed, from the screen
  await page.click("#health-rules-toggle"); await sleep(300);
  await page.locator('.health-rule[data-rule="waiting"] input[type=checkbox]').uncheck();
  await page.locator('.health-rule[data-rule="kv_full"] input[type=number]').fill("80");
  await page.locator("#health-rules button", { hasText: "Save" }).click(); await sleep(900);
  const rules = (await get("/api/health")).rules;
  await page.click("#health-rules-toggle"); await sleep(300);
  await page.locator('.health-rule[data-rule="disk_high"] input[type=number]').fill("");
  await page.locator("#health-rules button", { hasText: "Save" }).click(); await sleep(500);
  check("health: an emptied box is refused, not saved as 1", (await page.locator("#health-rules").innerText()).includes("Give every rule a whole number.")
        && (await get("/api/health")).rules.disk_high.pct === 90);
  await page.click("#health-rules-toggle"); await sleep(300);
  check("health: rules changed from the screen", rules.waiting.on === false && rules.kv_full.pct === 80 && rules.engine_down.minutes === 0
        && (await page.locator("#health-rules").innerText()).includes("5 of 6 on"), JSON.stringify(rules));
  engine.kv_pct = 85;
  await post("/api/health", { action: "rules", rules: { kv_full: { minutes: 0 } } });
  const kv = await until(async () => { const d = await get("/api/health/alerts"); return d.firing.some((a) => a.rule === "kv_full") ? d : null; });
  check("health: the changed number is the one that fires", !!kv, JSON.stringify(kv));
  engine.kv_pct = 37;

  // ---- its guide, the palette, a narrow window; then the monitor goes, so the journeys after this see none
  await page.locator("#screen-health header .help-q").click(); await sleep(700);
  check("health: the ? opens its guide", (await page.locator("#help-body").innerText().catch(() => "")).includes("Being told away from the app"));
  await page.click("#help-close");
  await page.click('[data-nav="playground"]'); await sleep(200);
  await page.keyboard.press("Control+K"); await sleep(200);
  await page.locator("#palette input").fill("health");
  await page.keyboard.press("Enter"); await sleep(600);
  check("palette: jumps to Health", await page.locator("#screen-health.on").count() === 1);
  await page.setViewportSize({ width: 900, height: 800 }); await sleep(400);
  check("health: narrow, no sideways scroll", await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await post("/api/monitors", { action: "remove", name: "journey" });
  await post("/api/health", { action: "rules", rules: { engine_down: { minutes: 2 }, kv_full: { minutes: 5, pct: 95 }, waiting: { on: true } } });
  await until(async () => { const d = await get("/api/health/alerts"); return d.firing.length ? null : d; });

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  monitor.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
