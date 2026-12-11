// Browser journey for Evals: a run started from the screen, its score and its tests, a failed test opened in
// Traces, two runs compared, a run stopped and gone on with, a set of your own, and a test saved from a chat.
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797", ENG = process.env.BB_UI_ENGINE || "http://127.0.0.1:18998";
const post = (url, body, headers) => fetch(url, { method: "POST", headers: Object.assign({ "Content-Type": "application/json" }, headers || {}), body: JSON.stringify(body) }).then((r) => r.json());
const get = (path) => fetch(BASE + path).then((r) => r.json());
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const end = Date.now() + (ms || 15000); for (;;) { const v = await fn().catch(() => null); if (v || Date.now() > end) return v; await sleep(120); } };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_NETWORK_IO_SUSPENDED|ERR_ABORTED/.test(m.text())) errors.push("console: " + m.text()); });
  page.on("dialog", (d) => d.accept());

  const maths = await get("/api/evals/set?id=maths");
  const want = maths.items.slice(0, 10).map((i) => i.expect);
  const replies = (wrong) => want.map((w, i) => ({ content: "Step by step.\nFinal answer: " + (i === wrong ? "123456789" : w) }));

  // ---- the screen: under Models hub with tactile hub card-buttons
  await page.goto(BASE + "/");
  await sleep(1000);
  await page.click('[data-hub="models"]'); await page.click('[data-nav="evals"]'); await sleep(900);
  check("evals: opens from Models hub", await page.locator("#screen-evals.on").count() === 1 && await page.locator('.side [data-hub="models"].on').count() === 1 && await page.locator('#hub-strip [data-nav="evals"].on').count() === 1);
  const setOptions = await page.locator("#eval-set option").allInnerTexts();
  check("evals: the two sets that come with the app", setOptions.some((t) => t.startsWith("Maths word problems · 200 tests")) && setOptions.some((t) => t.startsWith("Python functions · 50 tests")), setOptions.join(" | "));
  check("evals: nothing run yet says so", (await page.locator("#evals-box").innerText()).includes("No runs yet"));

  // ---- a run from the screen: ten maths tests, nine right
  await post(ENG + "/_fake/script", replies(3));
  await page.selectOption("#eval-set", "maths"); await sleep(300);
  const chip = page.locator("#eval-models button", { hasText: "fake-model" }).first();
  if (!(await chip.getAttribute("class") || "").includes("on")) await chip.click();
  await page.selectOption("#eval-limit", "10");
  await page.click("#eval-start");
  const row = page.locator(".eval-run").first();
  const done = await until(async () => (await row.innerText()).includes("9 passed · 1 failed"));
  let text = (await row.locator(".h").innerText()).replace(/\s+/g, " ");
  check("evals: the run ends with its score and the range it is in", done && text.includes("90%") && /\d+ to \d+/.test(text) && text.includes("fake-model") && text.includes("first 10"), text);
  check("evals: the new run opens on its tests", await until(async () => await row.locator(".eval-item").count() === 10), "rows " + await row.locator(".eval-item").count());
  await row.locator('[data-only="failed"]').click(); await sleep(500);
  const failed = row.locator(".eval-item");
  text = (await failed.first().innerText().catch(() => "")).replace(/\s+/g, " ");
  check("evals: Failed keeps the one that was wrong, with why", await failed.count() === 1 && /wrong: answered 123456789, expected/.test(text), text);
  await failed.first().click(); await sleep(300);
  text = (await failed.first().locator(".eval-open").innerText().catch(() => "")).replace(/\s+/g, " ");
  check("evals: a test opens to its question, the expected number and the answer", /question/i.test(text) && /expected/i.test(text) && text.includes("Final answer: 123456789"), text.slice(0, 300));
  await failed.first().locator("button", { hasText: "Open in Traces" }).click(); await sleep(900);
  check("evals: Open in Traces shows that test's call and nothing else", await page.locator("#screen-traces.on").count() === 1
        && await page.locator("#traces-list .trace-row").count() === 1 && (await page.locator("#traces-only").innerText()).includes("one test of an eval"));
  await page.click("#traces-only"); await sleep(600);
  check("traces: the chip gives every call back", await page.locator("#traces-list .trace-row").count() > 1 && await page.locator("#traces-only").isVisible() === false);

  // ---- a second run of the same set, and the two side by side
  await post(ENG + "/_fake/script", replies(6));
  const second = (await post(BASE + "/api/evals", { action: "run", set: "maths", model: "fake-model", limit: 10 })).runs[0].id;
  await until(async () => (await get("/api/evals/run?id=" + second)).run.state === "done");
  await page.click('[data-hub="models"]'); await page.click('[data-nav="evals"]'); await sleep(600);
  check("hub: Evals opens cleanly under Models", await page.locator("#screen-evals.on").count() === 1 && await page.locator('.side [data-hub="models"].on').count() === 1);
  const newest = page.locator('.eval-run[data-id="' + second + '"]');
  await newest.locator(".h").click(); await sleep(700);
  await newest.locator("#eval-against").selectOption({ index: 1 }); await sleep(900);
  text = (await newest.locator(".eval-detail").innerText()).replace(/\s+/g, " ");
  check("evals: two runs side by side, and what changed between them", text.includes("Of 10 tests both answered: 8 both passed, 1 only this run passed, 1 only the other passed, 0 both failed.")
        && await newest.locator(".eval-item").count() === 2, text.slice(0, 400));

  // ---- stopped, then gone on with
  await post(ENG + "/_fake/script", [{ content: "Final answer: " + want[0] }, { content: "never", delay: 60 }]);
  await page.click("#eval-start");
  const third = page.locator(".eval-run").first();
  check("evals: a run in hand shows how far it is", await until(async () => (await third.innerText()).includes("1 of 10 scored")), (await third.innerText()).replace(/\s+/g, " "));
  // an answer opened while the run goes on stays open: the screen brings newer numbers every two seconds, and only those
  await until(async () => await third.locator(".eval-item").count() === 1);
  await third.locator(".eval-item").first().click(); await sleep(300);
  const wasOpen = await third.locator(".eval-open").count();
  await sleep(4500);
  check("evals: an opened answer stays open while a run goes on", wasOpen === 1 && await third.locator(".eval-open").count() === 1
        && (await third.locator(".eval-open").innerText()).includes("Final answer: " + want[0]));
  await third.locator(".eval-item").first().click(); await sleep(200);
  await third.locator("button", { hasText: "Stop" }).click();
  check("evals: Stop ends it", await until(async () => /1 of 10 scored · stopped/.test(await third.innerText())), (await third.innerText()).replace(/\s+/g, " "));
  await fetch(ENG + "/_fake/script", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(replies(-1).slice(1)) });
  const asked = (await get("/api/usage")) && (await (await fetch(ENG + "/_fake/requests")).json()).length;
  await third.locator("button", { hasText: "Go on" }).click();
  check("evals: Go on finishes it", await until(async () => (await third.innerText()).includes("10 passed · 0 failed")), (await third.innerText()).replace(/\s+/g, " "));
  const after = (await (await fetch(ENG + "/_fake/requests")).json()).length;
  check("evals: and asks only what was not scored", after - asked === 9, "asked " + (after - asked) + " more");

  // ---- an engine that fails: the run ends as failed, says why, and can be asked again
  const down = { status: 503, error: "the engine is restarting" };
  await post(ENG + "/_fake/script", [{ content: "Final answer: " + want[0] }, down, down, down]);
  await page.click("#eval-start");
  const failedRun = page.locator(".eval-run").first();
  check("evals: an engine that keeps failing ends the run as failed, with its reason", await until(async () => /1 of 10 scored · the engine failed/.test(await failedRun.innerText()))
        && (await failedRun.innerText()).includes("3 not scored") && (await failedRun.locator(".eval-detail").innerText()).includes("3 calls in a row failed"),
        (await failedRun.innerText()).replace(/\s+/g, " ").slice(0, 300));
  // (the six never asked come first, then the three the engine failed on)
  const all = replies(-1);
  await fetch(ENG + "/_fake/script", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(all.slice(4).concat(all.slice(1, 4))) });
  await failedRun.locator("button", { hasText: "Go on" }).click();
  check("evals: and Go on asks what has no verdict", await until(async () => (await failedRun.innerText()).includes("10 passed · 0 failed")) && !(await failedRun.innerText()).includes("not scored"),
        (await failedRun.innerText()).replace(/\s+/g, " ").slice(0, 200));

  // ---- a set of your own, made by hand
  await page.click('#evals-tabs [data-etab="sets"]'); await sleep(600);
  const cards = await page.locator(".eval-set").allInnerTexts();
  check("evals: the sets, each with where it comes from", cards.length === 2 && cards.some((t) => t.includes("GSM8K") && t.includes("MIT")) && cards.some((t) => t.includes("HumanEval+") && t.includes("Apache-2.0")), cards.join(" | ").slice(0, 300));
  await page.locator('.eval-set[data-id="python"] button', { hasText: "Open" }).click(); await sleep(900);
  check("evals: a shipped set opens on its tests, and cannot be changed", await page.locator('.eval-set[data-id="python"] .eval-item').count() === 50
        && await page.locator('.eval-set[data-id="python"] #eval-item-form').count() === 0 && await page.locator('.eval-set[data-id="python"] button', { hasText: "Delete" }).count() === 0);
  await page.click("#evals-header-new-set"); await sleep(700);
  await page.fill("#eval-set-name", "Journey answers");
  await page.selectOption("#eval-set-how", "contains");
  await page.locator("#eval-set-form button", { hasText: "Save" }).click(); await sleep(900);
  const mine = page.locator('.eval-set[data-id="journey-answers"]');
  check("evals: a new set of yours, first in the list and open", await mine.count() === 1 && await mine.locator("#eval-item-form").count() === 1
        && (await page.locator(".eval-set").first().getAttribute("data-id")) === "journey-answers");
  await page.fill("#eval-item-prompt", "Say hello to the journey.");
  await page.fill("#eval-item-expect", "hello\njourney");
  await mine.locator("button", { hasText: "Add the test" }).click(); await sleep(900);
  text = (await mine.locator(".eval-item").first().innerText().catch(() => "")).replace(/\s+/g, " ");
  check("evals: a test added by hand", await mine.locator(".eval-item").count() === 1 && text.includes("Say hello to the journey.") && text.includes('["hello","journey"]'), text);

  // ---- a test saved from a chat: the question, the messages before it, and that answer as the good one
  await post(ENG + "/_fake/script", [{ content: "The form is on the Billing page." }, { content: "Invoices are under Billing, then Invoices." }]);
  const t1 = await post(BASE + "/api/sessions/new/turns", { text: "Where is the refund form?", model: "fake-model" }, { "X-BB-Client": "cli" });
  await until(async () => ((await get("/api/sessions?id=" + t1.session)).messages || []).length === 2);
  await post(BASE + "/api/sessions/" + t1.session + "/turns", { text: "And the invoices?", model: "fake-model" }, { "X-BB-Client": "cli" });
  await until(async () => ((await get("/api/sessions?id=" + t1.session)).messages || []).length === 4);
  await page.click('[data-hub="workspaces"]'); await page.click('[data-nav="sessions"]'); await sleep(900);
  await page.locator("#sessions-box", { hasText: "Where is the refund form?" }).getByText("Where is the refund form?").first().click(); await sleep(1200);
  check("playground: an answer has a test button beside good and bad", await page.locator("#msgs .save-test").count() === 2);
  await page.locator("#msgs .save-test").last().click(); await sleep(600);
  const dlg = page.locator("#eval-dialog");
  text = (await dlg.innerText().catch(() => "")).replace(/\s+/g, " ");
  check("playground: Save as a test names the messages that come before", text.includes("Save as a test") && text.includes("asked after the 2 messages that came before it")
        && (await page.locator("#eval-save-expect").inputValue()) === "Invoices are under Billing, then Invoices.", text.slice(0, 300));
  await page.selectOption("#eval-save-set", "journey-answers");
  await page.selectOption("#eval-save-how", "contains"); await sleep(200);
  await page.fill("#eval-save-expect", "Billing");
  await dlg.locator("button", { hasText: "Save the test" }).click(); await sleep(900);
  check("playground: saved, with a way to the set", (await dlg.innerText()).includes("Saved"));
  await dlg.locator("button", { hasText: "Open Evals" }).click(); await sleep(1200);
  const saved = (await get("/api/evals/set?id=journey-answers")).items;
  check("evals: the saved test is in the set, with its two earlier messages", await page.locator("#screen-evals.on").count() === 1 && saved.length === 2
        && saved[1].prompt === "And the invoices?" && saved[1].history === 2 && saved[1].expect[0] === "Billing" && saved[1].from.session === t1.session, JSON.stringify(saved[1]));

  // ---- the set of yours, run: the earlier messages go with the test
  await post(ENG + "/_fake/script", [{ content: "Hello, journey!" }, { content: "Look under Billing." }]);
  await page.click('#evals-tabs [data-etab="runs"]'); await sleep(500);
  await page.selectOption("#eval-set", "journey-answers"); await sleep(400);
  await page.selectOption("#eval-limit", "");
  await page.click("#eval-start");
  const own = page.locator(".eval-run").first();
  check("evals: your set runs and scores", await until(async () => (await own.innerText()).includes("2 passed · 0 failed")), (await own.innerText()).replace(/\s+/g, " "));
  const sent = await (await fetch(ENG + "/_fake/requests")).json();
  const last = sent[sent.length - 1].messages.filter((m) => m.role !== "system").map((m) => m.role + ":" + String(m.content).split("\n").pop());
  check("evals: a test from a chat is asked after the messages before it", last.join(" | ") === "user:Where is the refund form? | assistant:The form is on the Billing page. | user:And the invoices?", last.join(" | "));
  await own.locator("button", { hasText: "Delete" }).click(); await sleep(900);
  check("evals: a run can be deleted", !(await page.locator("#eval-runs").innerText()).includes("Journey answers"));

  // ---- the Models screen carries each model's newest score, and a click opens the run
  await page.click('[data-nav="models"]'); await sleep(900);
  const pills = page.locator('#loaded-models .row-card', { hasText: "fake-model" }).first().locator(".model-scores .pill");
  const pillTexts = await pills.allInnerTexts();
  check("models: a model's newest score on each set it ran", pillTexts.includes("Maths word problems 100%"), pillTexts.join(" | "));
  await pills.filter({ hasText: "Maths word problems" }).click(); await sleep(900);
  check("models: the score opens its run on Evals", await page.locator("#screen-evals.on").count() === 1
        && await page.locator(".eval-run .eval-detail").count() === 1 && (await page.locator(".eval-run:has(.eval-detail) .h").innerText()).includes("10 passed"));

  // ---- its guide, the palette, a narrow window
  await page.locator("#screen-evals header .help-q").click(); await sleep(700);
  check("evals: the ? opens its guide", (await page.locator("#help-body").innerText().catch(() => "")).includes("Reading a score"));
  await page.click("#help-close");
  await page.click('[data-nav="playground"]'); await sleep(200);
  await page.keyboard.press("Control+K"); await sleep(200);
  await page.locator("#palette input").fill("evals");
  await page.keyboard.press("Enter"); await sleep(500);
  check("palette: jumps to Evals", await page.locator("#screen-evals.on").count() === 1);
  await page.setViewportSize({ width: 900, height: 800 }); await sleep(400);
  check("evals: narrow, no sideways scroll", await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
