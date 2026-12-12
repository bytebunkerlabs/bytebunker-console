// Browser journeys for phase 2's app side: workflows, approvals, profiles, bb sessions.
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797", ENG = process.env.BB_UI_ENGINE || "http://127.0.0.1:18998";
const post = (url, body, headers) => fetch(url, { method: "POST", headers: Object.assign({ "Content-Type": "application/json" }, headers || {}), body: JSON.stringify(body) }).then((r) => r.json());
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  // a reload cuts requests in flight: that is the test's doing, not the app's
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_NETWORK_IO_SUSPENDED|ERR_ABORTED/.test(m.text())) errors.push("console: " + m.text()); });
  await page.goto(BASE + "/");
  await sleep(1500);

  // ---- Cmd/Ctrl-K jumps anywhere; a grouped screen shows its group's tabs
  check("playground: sampling folded under Advanced", await page.locator("#temp").isVisible() === false && await page.locator("#maxtok").isVisible());
  check("playground: Max tokens starts on Auto", (await page.locator("#max-val").innerText()) === "Auto");
  await page.locator("#maxtok").fill("17");
  check("playground: Max tokens goes to 1M", (await page.locator("#max-val").innerText()) === "1M",
        await page.locator("#max-val").innerText());
  await page.locator("#maxtok").fill("18");
  await page.click("#panel-btn");
  await page.reload(); await sleep(1200);
  check("playground: a closed panel stays closed after a reload", await page.locator("#panel.on").count() === 0);
  await page.click("#panel-btn");
  check("playground: and opens again", await page.locator("#panel.on").count() === 1);
  await page.keyboard.press("Control+K");
  await sleep(200);
  await page.locator("#palette input").fill("gatew");
  await page.keyboard.press("Enter");
  await sleep(400);
  check("palette: jumps to Gateways and highlights Models hub + Gateways button", await page.locator("#screen-gateways.on").count() === 1
        && await page.locator('.side [data-hub="models"].on').isVisible() && await page.locator('#hub-strip [data-nav="gateways"].on').isVisible());
  check("palette: closes after the jump", await page.locator("#palette").count() === 0);
  // ---- Gateways: the add and find forms open from the two buttons at the top right
  check("gateways: forms folded behind buttons", await page.locator("#gw-add").isVisible() === false
        && await page.locator("#gw-find").isVisible() === false && await page.locator("#gw-header-add").isVisible());
  await page.click("#gw-header-add"); await sleep(150);
  check("gateways: Add a gateway opens its form", await page.locator("#gw-add").isVisible());
  await page.click("#gw-header-find"); await sleep(150);
  check("gateways: Find engines opens its form", await page.locator("#gw-find").isVisible());
  // ---- Settings: four tabs; the one picked comes back after a reload
  await page.click('[data-hub="settings"]'); await page.click('[data-nav="settings"]'); await sleep(600);
  check("settings: tabs, General first", await page.locator("#settings-tabs button").count() === 4
        && await page.locator("#settings-box .card:visible", { hasText: "Your data" }).count() === 1
        && await page.locator("#settings-box .card:visible", { hasText: "Roles" }).count() === 0);
  await page.click('#settings-tabs [data-stab="models"]'); await sleep(150);
  check("settings: Models & chats shows roles, profiles and chats", await page.locator("#settings-box .card:visible").count() === 3
        && await page.locator("#server-runner").isChecked());
  await page.reload(); await sleep(1200);
  check("settings: the tab stays after a reload", await page.locator('#settings-tabs [data-stab="models"].on').count() === 1);
  await page.click('#settings-tabs [data-stab="general"]');
  await page.goto(BASE + "/"); await sleep(1000);

  // ---- Workflows: create one in the app, run it, watch the answer come in
  await page.click('[data-hub="automations"]'); await page.click('[data-nav="workflows"]');
  await sleep(500);
  await page.click("#wf-header-new");                                 // + New template, at the top right
  const form = page.locator("#workflows-left .wf-new");
  await form.locator("input").nth(0).fill("greet");
  await form.locator("textarea").fill("Say hello to {{who}}");
  await form.locator("button.solid-btn", { hasText: "Create workflow" }).click();
  await sleep(1000);
  check("workflows: created and listed", await page.locator("#workflows-left .wf-item", { hasText: "greet" }).count() === 1);
  await page.locator("#workflows-left .wf-item", { hasText: "greet" }).click();
  await sleep(400);
  check("workflows: run form asks for the blank", await page.locator("#workflows-detail label", { hasText: "who" }).count() === 1);
  await page.locator("#workflows-detail label", { hasText: "who" }).locator("input").fill("Ada");
  await page.locator("#workflows-detail button", { hasText: "Run" }).click();
  await sleep(2500);
  const out = await page.locator("#workflows-detail pre").innerText();
  check("workflows: the answer streams in", out.includes("echo: Say hello to Ada"), out.slice(0, 120));
  check("workflows: offers the session", await page.locator("#workflows-detail button", { hasText: "open the session" }).count() === 1);

  // ---- Approvals: a terminal's turn asks; the app answers
  await post(ENG + "/_fake/script", [{ tool_calls: [{ name: "fake__ping_client", arguments: {} }] }, { content: "the tool ran" }]);
  const t = await post(BASE + "/api/sessions/new/turns", { text: "use the tool", interactive: true }, { "X-BB-Client": "cli" });
  await sleep(2000);
  const card = page.locator("#approvals .approval");
  check("approvals: the app shows the question", await card.count() === 1 && (await card.innerText()).includes("fake__ping_client"));
  await card.locator("button", { hasText: /^Allow$/ }).click();
  await sleep(2500);
  check("approvals: answered, the card goes", await page.locator("#approvals .approval").count() === 0);
  const runs = await (await fetch(BASE + "/api/runs?kind=chat&limit=5")).json();
  const r0 = runs.runs.find((r) => r.id === t.run) || {};
  check("approvals: the turn finished after the answer", r0.state === "done", r0.state);

  // ---- Sessions: bb's session has a terminal badge
  await page.click('[data-hub="workspaces"]'); await page.click('[data-nav="sessions"]');
  await sleep(800);
  check("sessions: bb's session marked terminal", await page.locator("#sessions-box .src-chip", { hasText: "terminal" }).count() >= 1);

  // ---- Settings: profiles listed, a new one saved
  await page.click('[data-hub="settings"]'); await page.click('[data-nav="settings"]');
  await sleep(800);
  await page.click('#settings-tabs [data-stab="models"]');
  check("settings: built-in profiles listed", (await page.locator("#settings-box").innerText()).includes("Deep"));
  await page.locator("#settings-box button", { hasText: "New profile" }).click();
  const pf = page.locator('#settings-box input[placeholder="Careful"]').locator("xpath=ancestor::div[1]");
  await pf.locator("input").nth(0).fill("Careful");
  await pf.locator("select").nth(0).selectOption("low");
  await pf.locator("textarea").nth(1).fill("fake__* = ask");
  await pf.locator("button", { hasText: "Save profile" }).click();
  await sleep(1000);
  const profs = await (await fetch(BASE + "/api/profiles")).json();
  check("settings: profile saved", profs.profiles.Careful && profs.profiles.Careful.effort === "low" && profs.profiles.Careful.tool_policy["fake__*"] === "ask", JSON.stringify(profs.profiles.Careful));

  // ---- a terminal's turn in the session open here streams into the Playground
  await post(BASE + "/api/settings", { features: { server_runner: true } });
  await page.goto(BASE + "/");
  await sleep(1200);
  await post(ENG + "/_fake/script", [{ content: "first answer" }]);
  await page.fill("#input", "hello from the app");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#send-btn").classList.contains("stop"), null, { timeout: 20000 });
  await sleep(500);
  const sid = (await (await fetch(BASE + "/api/sessions")).json()).sort((a, b) => b.updated - a.updated)[0].id;
  await post(ENG + "/_fake/script", [{ content: "streaming from the terminal ".repeat(12), chunk: 6, pace: 0.05 }]);
  await post(BASE + "/api/sessions/" + sid + "/turns", { text: "and this is bb", interactive: false }, { "X-BB-Client": "cli" });
  await sleep(1500);
  const mid = await page.locator("#msgs").innerText();
  check("live: bb's turn appears while it streams", mid.includes("and this is bb") && mid.includes("streaming from the terminal"), mid.slice(-160));
  await page.waitForFunction(() => !document.querySelector("#send-btn").classList.contains("stop"), null, { timeout: 30000 });
  await sleep(600);
  const end = await page.locator("#msgs").innerText();
  check("live: the finished turn stays, as saved", (end.match(/streaming from the terminal/g) || []).length >= 10 && end.includes("first answer"), end.slice(-120));
  await post(BASE + "/api/settings", { features: { server_runner: false } });

  // ---- Help: the checklist, search, a guide, links between guides, a screen's "?"
  await page.goto(BASE + "/");
  await sleep(1200);
  await page.click("#nav-help");
  await sleep(1200);
  const home = await page.locator("#help-body").innerText();
  check("help: the checklist measures the setup", home.includes("A model server answers") && home.includes("A model to talk to"), home.slice(0, 200));
  const labs = await page.locator("#help-labs").innerText().catch(() => "");
  check("help: ByteBunker Labs, its site, docs and support", labs.includes("bytebunkerlabs.ai") && labs.includes("Docs for ByteBunker") &&
        labs.includes("support@bytebunkerlabs.ai"), labs.slice(0, 200));
  await page.fill("#help-search", "workflow");
  await sleep(1500);
  check("help: search finds by content", (await page.locator("#help-body .help-list button").count()) >= 1 &&
        (await page.locator("#help-body").innerText()).includes("Workflows"));
  await page.locator("#help-body .help-list button", { hasText: "bb, the command line" }).first().click().catch(() => {});
  await page.fill("#help-search", "");
  await page.click("#help-home");
  await sleep(800);
  await page.locator("#help-body .help-list button", { hasText: "bb, the command line" }).first().click();
  await sleep(800);
  const cli = await page.locator("#help-body").innerText();
  check("help: a guide renders with code to copy", cli.includes("Install it") && await page.locator("#help-body .code .copy-btn").count() >= 2, cli.slice(0, 120));
  await page.click("#help-home");
  await sleep(800);
  await page.locator("#help-body .help-list button", { hasText: /^Workflows/ }).first().click();   // the title, not a summary that mentions it
  await sleep(800);
  await page.locator("#help-body a", { hasText: "Profiles" }).first().click();
  await sleep(800);
  check("help: help: links open the guide", (await page.locator("#help-body h1").innerText()) === "Profiles");
  await page.click("#help-close");
  await page.click('[data-hub="automations"]'); await page.click('[data-nav="jobs"]');
  await sleep(600);
  await page.locator("#screen-jobs .help-q").click();
  await sleep(800);
  check("help: a screen's ? opens its guide", (await page.locator("#help-body h1").innerText()) === "Jobs");
  await page.screenshot({ path: process.env.BB_UI_SHOTS ? process.env.BB_UI_SHOTS + "/help.png" : "/dev/null" }).catch(() => {});
  await page.click("#help-close");

  // ---- a screen that waits for the server more than once shows one of everything, however often it is asked for
  //      while it waits: its place in the sidebar and then its card (both lead to the same screen), with the server
  //      slow to answer. Settings and Deploy each showed two of some cards then
  const settled = async (sel) => {                          // how many there are, once the number has stopped changing
    let n = await page.locator(sel).count(), same = 0;
    for (let i = 0; i < 60 && same < 6; i++) { await sleep(200); const m = await page.locator(sel).count(); same = m === n ? same + 1 : 0; n = m; }
    return n;
  };
  const lag = async (route) => { if (route.request().method() === "GET") await sleep(150); route.continue().catch(() => {}); };
  // (the last thing a look puts on the page is waited for first: until then the number is rightly smaller)
  for (const [hub, nav, sel, last, what] of [["settings", "settings", "#settings-box .card", "#settings-tabs", "Settings"],
                                             ["models", "recipes", "#recipes-left > *", "#deploy-card", "Deploy"]]) {
    const there = () => page.waitForSelector(last, { state: "attached", timeout: 30000 }).catch(() => {});
    await page.click(`[data-hub="${hub}"]`); await there(); await settled(sel);
    await page.click(`[data-nav="${nav}"]`); await there();
    const once = await settled(sel);
    await page.click('[data-hub="automations"]'); await sleep(400);
    await page.route("**/api/**", lag);
    await page.click(`[data-hub="${hub}"]`); await page.click(`[data-nav="${nav}"]`); await there();
    const twice = await settled(sel);
    await page.unroute("**/api/**", lag);
    check(what + ": asked for twice in a row while the server is slow, it shows one of everything", once > 0 && twice === once,
          once + " asked once, " + twice + " asked twice");
  }

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
    await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
