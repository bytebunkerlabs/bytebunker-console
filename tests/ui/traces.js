// Browser journey for Traces: model calls and tool runs listed as they land, found by
// kind, error and search, opened to their prompt, reply and turn, and copied out as a trace.
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797", ENG = process.env.BB_UI_ENGINE || "http://127.0.0.1:18998";
const post = (url, body, headers) => fetch(url, { method: "POST", headers: Object.assign({ "Content-Type": "application/json" }, headers || {}), body: JSON.stringify(body) }).then((r) => r.json());
const get = (path) => fetch(BASE + path).then((r) => r.json());
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// a turn's last line is written as the turn ends: wait for the spans, not for a guess
async function spansOf(sid, n, state) {
  let d = { spans: [] };
  for (let i = 0; i < 100; i++) {
    d = await get("/api/traces/spans?session=" + sid + (state ? "&state=" + state : ""));
    if (d.spans.length >= n) break;
    await sleep(100);
  }
  return d.spans;
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, permissions: ["clipboard-read", "clipboard-write"] });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_NETWORK_IO_SUSPENDED|ERR_ABORTED|status of 500/.test(m.text())) errors.push("console: " + m.text()); });

  // a turn with thinking, a tool call and an answer; then one the engine refuses
  await post(ENG + "/_fake/script", [{ reasoning: "I will look.", tool_calls: [{ name: "fake__echo", arguments: { text: "pong" } }] },
                                     { content: "It said pong." }]);
  const a = await post(BASE + "/api/sessions/new/turns", { text: "say pong for the traces journey", model: "fake-model" }, { "X-BB-Client": "cli" });
  const three = await spansOf(a.session, 3);
  check("traces: a turn with a tool call is three spans", three.map((s) => s.kind).join(",") === "llm,tool,llm", JSON.stringify(three.map((s) => s.kind)));
  await post(ENG + "/_fake/script", [{ status: 500, error: "engine fell over" }]);
  const b = await post(BASE + "/api/sessions/new/turns", { text: "this one breaks", model: "fake-model" }, { "X-BB-Client": "cli" });
  const failed = await spansOf(b.session, 1, "error");
  check("traces: a refused request is a failed span", failed.length === 1 && /engine fell over/.test(failed[0].error), JSON.stringify(failed));

  // a turn stopped while the engine was still silent
  await post(ENG + "/_fake/script", [{ content: "too late", delay: 60 }]);
  const s0 = await post(BASE + "/api/sessions/new/turns", { text: "this one is stopped", model: "fake-model" }, { "X-BB-Client": "cli" });
  for (let i = 0; i < 50; i++) { if ((await (await fetch(ENG + "/_fake/requests")).json()).some((q) => JSON.stringify(q.messages).includes("this one is stopped"))) break; await sleep(100); }
  await post(BASE + "/api/runs/" + s0.run + "/cancel", {});
  const stopped = await spansOf(s0.session, 1, "stopped");
  check("traces: a turn you stop is a stopped span, not a failed one", stopped.length === 1 && stopped[0].error === "", JSON.stringify(stopped));
  await post(ENG + "/_fake/script", []);

  // ---- the screen: consolidated under Traces & Usage with tactile hub buttons
  await page.goto(BASE + "/");
  await sleep(1000);
  check("sidebar: Traces & Usage, Cluster and Settings consolidate observability cleanly",
        await page.locator('.side [data-hub="activity"]').isVisible() && await page.locator('.side [data-hub="cluster"]').isVisible()
        && await page.locator('.side [data-hub="settings"]').isVisible());
  await page.click('[data-hub="activity"]');
  await sleep(800);
  check("traces: opens directly from Traces & Usage in the sidebar with tactile hub buttons",
        await page.locator("#screen-traces.on").count() === 1 && await page.locator('.side [data-hub="activity"].on').count() === 1
        && await page.locator('#hub-strip [data-nav="traces"].on').isVisible() && await page.locator('#hub-strip [data-nav="usage"]').isVisible());
  const rows = page.locator("#traces-list .trace-row");
  const texts = async () => (await rows.allInnerTexts()).map((t) => t.replace(/\s+/g, " "));
  let all = await texts();
  check("traces: lists model calls and tool runs", all.some((t) => t.includes("fake-model")) && all.some((t) => t.includes("fake__echo")), all.slice(0, 4).join(" | "));
  check("traces: a failed call carries its reason on the line", all.some((t) => t.includes("engine fell over")), all.slice(0, 4).join(" | "));
  check("traces: a column header", (await page.locator("#traces-list .trace-head").innerText()).replace(/\s+/g, " ").toLowerCase().includes("first token"));
  // one line's numbers, against what the log holds: tokens in then out, and the time in its unit
  const fmtK = (n) => n == null ? "?" : n < 1000 ? String(n) : n < 100000 ? (n / 1000).toFixed(1) + "k" : Math.round(n / 1000) + "k";
  const fmtTook = (ms) => ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(1) + " s";
  const one = three[0];
  const cells = await page.locator('#traces-list .trace-row[data-id="' + one.id + '"] .r').allInnerTexts();
  check("traces: tokens in and out, and how long it took, as the log has them", one.pt !== one.ct && cells[0] === fmtK(one.pt) + " / " + fmtK(one.ct) && cells[3] === fmtTook(one.ms),
        JSON.stringify(cells) + " for " + JSON.stringify([one.pt, one.ct, one.ms]));
  check("traces: Stop is drawn as stopped", await page.locator('#traces-list .trace-row[data-id="' + stopped[0].id + '"] .st.stopped').count() === 1);
  const dayOptions = await page.locator("#traces-day option").allInnerTexts();
  check("traces: the day list has every day kept", dayOptions.length >= 2 && dayOptions[0] === "Every day" && /^\d{4}-\d{2}-\d{2}$/.test(dayOptions[1]), dayOptions.join(","));

  // ---- finding: kind, errors, search
  await page.click('#traces-kinds [data-kind="tool"]'); await sleep(500);
  all = await texts();
  const kinds = (await page.locator("#traces-list .trace-row .k").allInnerTexts()).map((t) => t.toLowerCase());
  check("traces: Tool runs keeps only tools", kinds.length > 0 && kinds.every((k) => k === "tool") && all.every((t) => !t.includes("fake-model")), kinds.slice(0, 5).join(","));
  await page.click('#traces-kinds [data-kind=""]'); await sleep(400);
  await page.check("#traces-errors"); await sleep(500);
  all = await texts();
  check("traces: Errors keeps only what failed", all.length > 0 && all.some((t) => t.includes("engine fell over"))
        && await page.locator("#traces-list .trace-row .st:not(.error)").count() === 0, all.slice(0, 3).join(" | "));
  await page.uncheck("#traces-errors"); await sleep(400);
  await page.check("#traces-slow"); await sleep(500);
  check("traces: Slow keeps only calls of 30 seconds and more: none here", await rows.count() === 0 && (await page.locator("#traces-list").innerText()).includes("Nothing matches."));
  await page.uncheck("#traces-slow"); await sleep(400);
  const everyDay = await rows.count();
  await page.selectOption("#traces-day", { index: 1 }); await sleep(500);
  const thatDay = await rows.count();
  const asked = await get("/api/traces/spans?limit=1000&day=" + dayOptions[1]);
  check("traces: one day's calls", thatDay > 0 && thatDay === asked.spans.length && thatDay === everyDay, thatDay + " on the day, " + everyDay + " in all");
  await page.selectOption("#traces-day", ""); await sleep(400);
  await page.fill("#traces-q", "fake__ec"); await sleep(700);
  all = await texts();
  check("traces: search finds a tool by name", all.length > 0 && all.every((t) => t.includes("fake__echo")), all.slice(0, 3).join(" | "));
  await page.fill("#traces-q", "no such thing anywhere"); await sleep(700);
  check("traces: nothing matches says so", (await page.locator("#traces-list").innerText()).includes("Nothing matches."));
  await page.fill("#traces-q", ""); await sleep(700);

  // ---- opening one: the reply, the prompt, the turn's steps
  await page.locator('#traces-list .trace-row[data-id="' + three[0].id + '"]').click();    // the turn's last model call
  await sleep(700);
  const detail = page.locator("#traces-detail");
  let dt = (await detail.innerText()).replace(/\s+/g, " ");
  check("traces: a model call opens on its reply", dt.includes("It said pong.") && dt.includes("worked") && dt.includes("fake-model"), dt.slice(0, 300));
  check("traces: the turn's three steps on a time line", /This turn: 3 steps/i.test(dt) && await detail.locator(".fall-row").count() === 3, dt.slice(0, 300));
  // each step's bar starts where the step began and is as wide as it took: in order, the first at the start, none past the end
  const bars = await detail.locator(".fall-row .bar").evaluateAll((els) => els.map((e) => [parseFloat(e.style.left), parseFloat(e.style.width), e.className]));
  const t0 = Math.min(...three.map((s) => s.ts * 1000 - s.ms)), whole = Math.max(1, Math.max(...three.map((s) => s.ts * 1000)) - t0);
  const wantBars = three.slice().reverse().map((s) => [(s.ts * 1000 - s.ms - t0) / whole * 100, Math.max(0.5, s.ms / whole * 100)]);
  check("traces: the bars sit where each step began and are as wide as it took", bars.length === 3 && bars[0][0] === 0 && bars[1][2].includes("tool")
        && bars.every((b, i) => Math.abs(b[0] - Math.min(99, wantBars[i][0])) < 0.01 && Math.abs(b[1] - wantBars[i][1]) < 0.01), JSON.stringify([bars, wantBars]));
  // a double-click on a row draws its pane once
  await page.locator('#traces-list .trace-row[data-id="' + three[0].id + '"]').dblclick(); await sleep(800);
  check("traces: a double-click draws the pane once", await detail.locator(".trace-chips").count() === 1 && await detail.locator(".trace-fall").count() === 1);
  check("traces: the list makes room for the detail", await page.locator("#traces-list .trace-head .x").first().isVisible() === false);
  await detail.locator('[data-tab="prompt"]').click(); await sleep(300);
  dt = (await detail.innerText()).replace(/\s+/g, " ");
  check("traces: the prompt as the engine got it, with the tool's result in it", (await detail.locator(".trace-msg .b").allInnerTexts()).some((t) => t.includes("pong")) && /tools? offered/i.test(dt)
        && (await detail.locator(".trace-msg .peek").allInnerTexts()).some((t) => t.includes("say pong for the traces journey")), dt.slice(0, 400));
  await detail.locator('[data-tab="raw"]').click(); await sleep(300);
  check("traces: the line as logged", (await detail.locator(".trace-raw").innerText()).includes('"kind": "chat"'));
  await detail.locator(".fall-row").nth(1).click(); await sleep(700);                       // the tool run, from the time line
  dt = (await detail.innerText()).replace(/\s+/g, " ");
  check("traces: a step of the time line opens that step", (await detail.locator("h2").innerText()) === "fake__echo" && dt.includes('"text": "pong"'), dt.slice(0, 300));
  check("traces: and the list follows", await page.locator('#traces-list .trace-row.on[data-id="' + three[1].id + '"]').count() === 1);
  await detail.locator("button", { hasText: "Copy as OpenTelemetry" }).click(); await sleep(800);
  let copied = null;
  try { copied = JSON.parse(await page.evaluate(() => navigator.clipboard.readText())); } catch (e) {}
  const names = copied ? copied.resourceSpans[0].scopeSpans[0].spans.map((s) => s.name) : [];
  check("traces: Copy as OpenTelemetry gives the turn as a trace", names.join(",") === "turn,chat fake-model,fake__echo,chat fake-model", JSON.stringify(names));
  await page.click("#trace-close"); await sleep(200);
  check("traces: Close gives the list its columns back", await detail.isVisible() === false && await page.locator("#traces-list .trace-head .x").first().isVisible());

  // ---- a call made while the screen is open lands in the list by itself
  const before = await rows.count();
  await post(ENG + "/_fake/script", [{ content: "a late answer" }]);
  const c = await post(BASE + "/api/sessions/new/turns", { text: "one more", model: "fake-model" }, { "X-BB-Client": "cli" });
  const late = await spansOf(c.session, 1);
  let landed = false;
  for (let i = 0; i < 40 && !landed; i++) { await sleep(150); landed = late.length === 1 && await page.locator('#traces-list .trace-row[data-id="' + late[0].id + '"]').count() === 1; }
  check("traces: a new call shows up without a reload", landed && await rows.count() === before + 1, "rows " + before + " then " + await rows.count());

  // ---- Usage says how the calls went: the one that failed is counted against its model, and leads to Traces
  await page.click('[data-nav="usage"]'); await sleep(1200);
  const qual = (await page.locator("#usage-quality").innerText().catch(() => "")).replace(/\s+/g, " ");
  const q14 = await get("/api/traces/quality?days=14");
  const fm = q14.models.find((m) => m.model === "fake-model");
  check("usage: how the calls went, by model", /How the calls went/.test(qual) && qual.includes("fake-model") && fm.failed >= 1 && fm.stopped >= 1
        && qual.includes(fm.failed + " ("), qual.slice(0, 300));
  await page.locator("#usage-quality button", { hasText: "See the failed ones" }).click(); await sleep(800);
  check("usage: the failed ones open in Traces", await page.locator("#screen-traces.on").count() === 1 && await page.locator("#traces-errors").isChecked()
        && await page.locator("#traces-list .trace-row .st:not(.error)").count() === 0 && await rows.count() >= 1);
  await page.uncheck("#traces-errors"); await sleep(500);

  // ---- more calls than one page holds: Older reads on from where the page ended
  const many = 165;
  for (let i = 0; i < many; i += 15) {
    await Promise.all(Array.from({ length: Math.min(15, many - i) }, (_, k) => post(BASE + "/api/sessions/new/turns", { text: "filler " + (i + k), model: "fake-model" }, { "X-BB-Client": "cli" })));
    await sleep(250);
  }
  let total = 0;
  for (let i = 0; i < 100; i++) { total = (await get("/api/traces/spans?limit=1000&q=fake-model")).spans.length; if (total >= many + 4) break; await sleep(150); }
  await page.fill("#traces-q", "fake-model"); await sleep(900);
  const firstPage = await rows.count();
  check("traces: a page holds 150 calls and offers the older ones", firstPage === 150 && await page.locator("#traces-list .audit-more").innerText() === "Older", "rows " + firstPage + " of " + total);
  await page.click("#traces-list .audit-more"); await sleep(900);
  const ids = await rows.evaluateAll((els) => els.map((e) => e.dataset.id));
  check("traces: Older adds the rest, each call once", ids.length === total && new Set(ids).size === total && await page.locator("#traces-list .audit-more").count() === 0, ids.length + " rows, " + new Set(ids).size + " different, of " + total);
  await page.fill("#traces-q", ""); await sleep(700);

  // ---- its guide, the palette, the Sessions line
  await page.locator("#screen-traces header .help-q").click(); await sleep(700);
  check("traces: the ? opens its guide", (await page.locator("#help-body").innerText().catch(() => "")).includes("Copy as OpenTelemetry"));
  await page.click("#help-close");
  await page.click('[data-hub="workspaces"]'); await page.click('[data-nav="sessions"]'); await sleep(700);
  await page.click("#traces-sub"); await sleep(500);
  check("sessions: the trace log line opens Traces", await page.locator("#screen-traces.on").count() === 1);
  await page.click('[data-nav="playground"]'); await sleep(200);
  await page.keyboard.press("Control+K"); await sleep(200);
  await page.locator("#palette input").fill("trac");
  await page.keyboard.press("Enter"); await sleep(500);
  check("palette: jumps to Traces", await page.locator("#screen-traces.on").count() === 1);
  await page.reload(); await sleep(1200);
  check("traces: a reload stays on Traces", await page.locator("#screen-traces.on").count() === 1 && await rows.count() > 0);

  // ---- a narrow window: the detail takes the screen, Close brings the list back
  await page.setViewportSize({ width: 900, height: 800 }); await sleep(300);
  await rows.first().click(); await sleep(600);
  const box = await detail.boundingBox(), list = await page.locator("#traces-list").boundingBox();
  check("traces: narrow, the detail covers the list", box && list && box.width >= list.width - 2, JSON.stringify([box && box.width, list && list.width]));
  await page.click("#trace-close"); await sleep(200);
  check("traces: narrow, no sideways scroll", await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
