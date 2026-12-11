// Browser journeys for the phase-1 UI changes, against setup.sh's console.
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797";
const post = (path, body) => fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const results = [];
const check = (name, ok, detail) => { results.push([name, !!ok, detail || ""]); };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text()); });
  await page.goto(BASE + "/#jobs");
  await page.waitForTimeout(1500);

  // ---- Jobs: an event refreshes the list but keeps a half-typed form
  await page.click("#jobs-header-new");                      // + New schedule, at the top right
  const nameBox = page.locator("#jobs-left .job-new input").first();
  await nameBox.fill("half-typed name");
  const saved = await post("/api/jobs", { action: "save", job: { name: "from elsewhere", kind: "chat", prompt: "hello", schedule: { kind: "cron", cron: "0 9 * * *" }, model: "fake-model", tools: false } });
  await page.waitForTimeout(1200);
  check("jobs: new job appears live", await page.locator("#jobs-left .job-item", { hasText: "from elsewhere" }).count() === 1);
  check("jobs: typed form survives the refresh", (await nameBox.inputValue()) === "half-typed name", await nameBox.inputValue());
  check("jobs: a new job is one prompt, and a goal on a schedule is the Court's", await page.locator("#jobs-left .job-new #job-court-hint").isVisible().catch(() => false) &&
        !(await page.locator("#jobs-left .job-new select option[value=agent]").count()), await page.locator("#jobs-left .job-new").innerText().catch(() => ""));
  // run it; the card shows the run's result after the job's events
  await post("/api/jobs", { action: "run_now", id: saved.job.id });
  await page.waitForTimeout(1500);
  const cardText = await page.locator("#jobs-left .job-item", { hasText: "from elsewhere" }).innerText();
  check("jobs: card shows the finished run", /last .* ok/.test(cardText), cardText.replace(/\n/g, " | "));

  // ---- Agents: a goal started elsewhere is followed; Stop cancels it on the server
  await page.click('[data-nav="agents"]');
  await page.waitForTimeout(1200);
  const oneMachine = await page.locator("#agents-one-machine").innerText().catch(() => "");
  check("agents: with one machine, says to use the Playground, a Project or bb", oneMachine.includes("One machine?") && oneMachine.includes("Playground") && oneMachine.includes("bb"),
        oneMachine.slice(0, 120));
  await page.click('#agents-tabs [data-atab="settings"]');
  await page.waitForSelector('#agents-court [data-role="researcher"]', { timeout: 8000 }).catch(() => {});
  const courtText = await page.locator("#agents-court").innerText().catch(() => "");
  check("agents: Settings has the court, every role, yours to name", courtText.includes("court") && courtText.includes("researcher") &&
        courtText.includes("malikah") && await page.locator('#agents-court [data-role="researcher"] input.text-input').first().isVisible().catch(() => false),
        courtText.slice(0, 120) + " " + errors.slice(-3).join(" | "));
  // a config from before held the court's shared MCP servers as an object of settings: the card still draws in full
  // (it stopped after the roles, with no Access and no Save, before 0.9.1)
  await page.route("**/api/agents/court", async (route) => {
    const r = await route.fetch();
    const j = await r.json();
    j.court = Object.assign({}, j.court, { access: { mcp_servers: { fake: { command: "x" } } },
                                           roles: Object.assign({}, (j.court || {}).roles, { khazin: { mcp: ["fake__*"] } }) });
    await route.fulfill({ response: r, json: j });
  });
  const beforeObj = errors.length;
  await page.click('[data-nav="playground"]');
  await page.click('[data-nav="agents"]');
  await page.click('#agents-tabs [data-atab="settings"]');
  // (the card of the step before is still on the page with its Save: wait for the row this court adds, not for the button)
  await page.waitForFunction(() => { const r = document.querySelector('#agents-court [data-role="khazin"]'); return !!r && r.innerText.includes("fake tools") && !!document.querySelector("#court-save"); },
                             null, { timeout: 8000 }).catch(() => {});
  const khazinRow = await page.locator('#agents-court [data-role="khazin"]').innerText().catch(() => "");
  check("agents: a court whose servers a file holds as an object draws in full, Save included", await page.locator("#court-save").count() === 1 &&
        khazinRow.includes("fake tools") && errors.length === beforeObj, khazinRow.slice(0, 120) + " " + errors.slice(beforeObj).join(" | "));
  await page.unroute("**/api/agents/court");
  // an answer of another shape altogether (a court written as text, no defaults): the card still draws, Save included
  await page.route("**/api/agents/court", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ court: "x" }) }));
  const beforeOdd = errors.length;
  await page.click('[data-nav="playground"]');
  await page.click('[data-nav="agents"]');
  await page.click('#agents-tabs [data-atab="settings"]');
  await page.waitForSelector("#court-save", { timeout: 8000 }).catch(() => {});
  check("agents: a court of another shape still draws its card", await page.locator("#court-save").count() === 1 && errors.length === beforeOdd,
        errors.slice(beforeOdd).join(" | "));
  await page.unroute("**/api/agents/court");
  // the court's models are the app's roles: shown on this tab, changed in Settings. What the server says is
  // stubbed here (its own tests cover that); this is the page's part, whatever harness this run has
  let courtSays = { harness_state: "spec", roles_unused: [], court_models: { master: "", thinking: "", fast: "fake-model" }, unserved: {},
                    pool_engines: [{ name: "fake", model: "fake-model", slots: 4 }] };
  await page.route("**/api/agents", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const r = await route.fetch();
    await route.fulfill({ response: r, json: Object.assign(await r.json(), courtSays) });
  });
  const courtAgain = async (ready) => {
    await page.click('[data-nav="playground"]');             // the screen asks the server again when it is opened
    await page.click('[data-nav="agents"]');
    await page.click('#agents-tabs [data-atab="settings"]');
    await page.waitForFunction(ready, null, { timeout: 15000 }).catch(() => {});
    return await page.locator("#court-models").innerText().catch(() => "");
  };
  let courtModels = await courtAgain(() => ((document.querySelector('#court-models [data-role="fast"]') || {}).textContent || "").startsWith("minions: fake-model"));
  check("agents: Settings shows the court's models, taken from the roles",
        courtModels.includes("minions: fake-model") && courtModels.includes("master: the worker's default") &&
        await page.locator("#model-master, #model-slave, #model-thinking").count() === 0 && await page.locator("#court-models-old").count() === 0, courtModels);
  const poolNow = await page.locator("#minion-pool-now").innerText().catch(() => "");
  check("agents: the minion pool starts from the fast role's model", poolNow.includes("fake-model"), poolNow);
  // Save on the master's card still saves (it once read the pickers that are gone)
  await page.fill("#minion-slots", "6");
  await page.click("#master-save");
  await page.waitForFunction(() => (document.querySelector("#master-note") || {}).textContent.includes("Saved"), null, { timeout: 8000 }).catch(() => {});
  const savedSlots = (await (await fetch(BASE + "/api/agents")).json()).minion_slots;
  check("agents: Save on the master's card saves", (await page.locator("#master-note").innerText().catch(() => "")).includes("Saved") && savedSlots === 6,
        (await page.locator("#master-note").innerText().catch(() => "")) + " slots " + savedSlots + " " + errors.slice(-2).join(" | "));
  await post("/api/agents", { action: "config", master_name: "", master_instructions: "", minion_slots: 4 });
  // 0.9.1: the Master tab is gone; a goal through the court is an ask of the built-in Court
  await page.click('[data-nav="playground"]');
  await page.click('[data-nav="agents"]');
  await page.click('#agents-tabs [data-atab="agents"]');
  await page.waitForSelector('#pa-list .pa-row[data-agent="court"]', { timeout: 8000 }).catch(() => {});
  const courtRow = await page.locator('#pa-list .pa-row[data-agent="court"]').innerText().catch(() => "");
  check("agents: no Master tab, and the Court is in the list, built in", await page.locator('#agents-tabs [data-atab="master"]').count() === 0 &&
        courtRow.includes("Court") && courtRow.includes("built in") && courtRow.includes("goals today"), courtRow.replace(/\n/g, " | "));
  // a role whose model nobody serves is marked where the court's models are shown
  courtSays = Object.assign({}, courtSays, { court_models: { master: "", thinking: "gone-model", fast: "fake-model" }, unserved: { thinking: "gone-model" } });
  await courtAgain(() => !!document.querySelector('#court-models [data-role="thinking"] .not-served'));
  const mark = await page.locator('#court-models [data-role="thinking"]').innerText().catch(() => "");
  check("agents: a role's model nobody serves is marked", mark.includes("gone-model") && mark.includes("not served anywhere") &&
        await page.locator('#court-models [data-role="fast"] .not-served').count() === 0, mark);
  // a worker whose harness is too old to be handed the roles keeps its own models, and the page says so
  courtSays = { harness_state: "old", roles_unused: ["fast"], court_models: { master: "", thinking: "", fast: "" }, unserved: {}, pool_engines: [] };
  courtModels = await courtAgain(() => (document.querySelector("#court-models-old") || { dataset: {} }).dataset.state === "old");
  const hover = (role) => page.locator('#court-models [data-role="' + role + '"]').getAttribute("title").catch(() => "");
  check("agents: a worker too old for the roles is said to keep its own models", courtModels.includes("too old to take your roles") &&
        courtModels.includes("minions: the worker's default") && (await hover("fast")).includes("names a model, and this worker is not handed it") &&
        (await hover("master")).includes("names no model"), courtModels + " | " + await hover("fast") + " | " + await hover("master"));
  // a harness on this computer that cannot be read is taken as old by a goal, and the page says which it is
  courtSays = Object.assign({}, courtSays, { harness_state: "unread" });
  courtModels = await courtAgain(() => (document.querySelector("#court-models-old") || { dataset: {} }).dataset.state === "unread");
  check("agents: a harness that cannot be read is said to keep its own models", courtModels.includes("could not be read, so it keeps its own models") &&
        !courtModels.includes("too old"), courtModels);
  // a worker over ssh nobody has asked yet: the roles are shown, with the word that it has not said
  courtSays = { harness_state: "unasked", roles_unused: [], court_models: { master: "", thinking: "", fast: "fake-model" }, unserved: {}, pool_engines: [] };
  courtModels = await courtAgain(() => (document.querySelector("#court-models-old") || { dataset: {} }).dataset.state === "unasked");
  check("agents: a worker nobody has asked yet is shown with the roles, and the page says so", courtModels.includes("minions: fake-model") &&
        courtModels.includes("has not said yet whether it takes your roles") && !courtModels.includes("too old"), courtModels);
  // with no role naming a model there is nothing to say of any of them
  courtSays = { harness_state: "unasked", roles_unused: [], court_models: { master: "", thinking: "", fast: "" }, unserved: {}, pool_engines: [] };
  courtModels = await courtAgain(() => !document.querySelector("#court-models-old"));
  const quietOld = Object.assign({}, courtSays, { harness_state: "old" });
  const quietUnasked = await page.locator("#court-models-old").count();
  courtSays = quietOld;
  courtModels = await courtAgain(() => !document.querySelector("#court-models-old"));
  await page.waitForTimeout(400);
  check("agents: with no role naming a model, nothing is said of the worker's harness", quietUnasked === 0 &&
        await page.locator("#court-models-old").count() === 0 && courtModels.includes("minions: the worker's default"), courtModels);
  // a server from before 0.9.1 says nothing of the court's models: the line is drawn and nothing breaks
  const before = errors.length;
  courtSays = { harness_state: undefined, roles_unused: undefined, court_models: undefined, unserved: undefined, pool_engines: undefined };
  courtModels = await courtAgain(() => !document.querySelector("#court-models-old"));
  check("agents: an answer without the court's models draws the line and breaks nothing", courtModels.includes("master: the worker's default") &&
        errors.length === before, courtModels + " " + errors.slice(before).join(" | "));
  await page.unroute("**/api/agents");
  await page.click("#court-models-roles");
  await page.waitForTimeout(600);
  check("agents: its link opens Settings on Roles", await page.locator("#settings-box .card", { hasText: "Roles" }).first().isVisible().catch(() => false),
        await page.evaluate(() => location.hash));
  await page.click('[data-nav="agents"]');
  await page.waitForTimeout(600);
  await page.click('#agents-tabs [data-atab="settings"]');
  await page.waitForSelector('#agents-court [data-role="researcher"]', { timeout: 8000 }).catch(() => {});
  // Access: a folder for the khazin, read-only; a network role is offered none
  check("agents: the khazin waits for access", (await page.locator('#agents-court [data-role="khazin"]').innerText().catch(() => "")).includes("nothing yet"));
  await page.locator("#agents-court .court-access-box summary").click();
  await page.fill("#court-folder-name", "sales");
  await page.fill("#court-folder-path", "~/data/sales");
  await page.click("#court-folder-add");
  await page.waitForTimeout(800);
  await page.locator('#agents-court [data-role="khazin"] .court-access input').first().check();
  await page.click("#court-save");
  await page.waitForTimeout(600);
  const savedCourt = await (await fetch(BASE + "/api/agents/court")).json();
  check("agents: a folder given to the khazin, saved", JSON.stringify((savedCourt.court.roles.khazin || {}).data) === '["sales"]' &&
        savedCourt.court.access.folders.sales === "~/data/sales", JSON.stringify(savedCourt.court).slice(0, 200));
  check("agents: a network role is offered no data", await page.locator('#agents-court [data-role="researcher"] .court-access').count() === 0);
  await fetch(BASE + "/api/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "court", court: { roles: {} } }) });
  // ---- The Court: a goal asked of it streams in its panel; Wrap up and Stop show while it works
  await page.click('#agents-tabs [data-atab="agents"]');
  await page.waitForTimeout(400);
  check("agents: the Agents tab hides the settings and shows what the court is doing", !(await page.locator("#agents-master").isVisible().catch(() => true)) &&
        !(await page.locator("#agents-court").isVisible().catch(() => true)) && await page.locator("#agents-live").isVisible().catch(() => false));
  await page.click('#pa-list .pa-row[data-agent="court"]');
  await page.waitForSelector("#pa-ask-text", { timeout: 8000 }).catch(() => {});
  const courtTabs = await page.locator(".pa-tabs [data-patab]").evaluateAll((els) => els.map((e) => e.dataset.patab)).catch(() => []);
  check("agents: the Court's panel asks for a goal, with no memory, rules or shape to pick",
        ((await page.locator("#pa-ask-text").getAttribute("placeholder").catch(() => "")) || "").includes("goal for the court") &&
        JSON.stringify(courtTabs) === '["ask","inbox","setup"]' && await page.locator("#pa-body select").count() === 0, JSON.stringify(courtTabs));
  // its Setup: where a scheduled goal's answer goes (the app or Telegram) and its schedules, nothing of an agent's
  await page.click('.pa-tabs [data-patab="setup"]');
  await page.waitForSelector("#court-wakes", { timeout: 5000 }).catch(() => {});
  check("agents: the Court's Setup has its channels and schedules only", await page.locator("#court-wakes").count() === 1 &&
        await page.locator("#pa-body .pa-grid").count() === 0 && !((await page.locator("#court-channels").getAttribute("placeholder").catch(() => "")) || "mail").includes("mail"));
  await page.click('.pa-tabs [data-patab="ask"]');
  await page.waitForSelector("#pa-ask-text", { timeout: 5000 }).catch(() => {});
  // a goal asked from another client (bb, Telegram) is followed in the panel that is open, without a click
  const asked = await post("/api/agents/agent", { action: "ask", id: "court", text: "slow" });
  await page.waitForFunction(() => /line 3/.test((document.querySelector("#pa-stream") || {}).textContent || ""), null, { timeout: 15000 }).catch(() => {});
  const out = await page.locator("#pa-stream").innerText().catch(() => "");
  check("agents: the Court's open panel follows a goal asked elsewhere", !!asked.run && out.includes("line 3"), out.slice(0, 160).replace(/\n/g, " | ") + " " + JSON.stringify(asked).slice(0, 160));
  check("agents: Wrap up and Stop show while it works, for that goal", await page.locator("#pa-run-ctl [data-wrap]").isVisible().catch(() => false) &&
        await page.locator("#pa-run-stop").isVisible().catch(() => false) &&
        (await page.locator("#pa-run-ctl [data-wrap]").getAttribute("data-wrap").catch(() => "")) === asked.run);
  await page.waitForFunction(() => ((document.querySelector("#agents-live") || {}).textContent || "").includes("A goal is running"), null, { timeout: 8000 }).catch(() => {});
  check("agents: what the court is doing says a goal is running", (await page.locator("#agents-live").innerText().catch(() => "")).includes("A goal is running"),
        (await page.locator("#agents-live").innerText().catch(() => "")).slice(0, 160));
  if (await page.locator("#pa-run-stop").isVisible().catch(() => false)) await page.click("#pa-run-stop");
  let stopped = {};
  for (let i = 0; i < 40 && stopped.state !== "cancelled"; i++) {
    await page.waitForTimeout(250);
    stopped = ((await (await fetch(BASE + "/api/runs?kind=agent")).json()).runs || []).find((r) => r.id === asked.run) || {};
  }
  check("agents: Stop ends the Court's goal on the server", stopped.state === "cancelled", stopped.state);
  await page.waitForFunction(() => !document.querySelector("#pa-run-ctl"), null, { timeout: 8000 }).catch(() => {});
  check("agents: Wrap up and Stop go when the goal ends", await page.locator("#pa-run-ctl").count() === 0);
  // a goal asked here, a reload mid-run (with a Master tab remembered from before), and the panel follows it again
  await page.waitForTimeout(1000);
  await page.fill("#pa-ask-text", "slow");
  await page.click("#pa-ask-go");
  await page.waitForTimeout(1500);
  await page.evaluate(() => { try { localStorage.setItem("bb.agentsTab", "master"); } catch (e) {} });
  await page.reload();
  await page.waitForTimeout(1500);
  await page.click('[data-nav="agents"]').catch(() => {});
  await page.click('#pa-list .pa-row[data-agent="court"]');
  await page.waitForFunction(() => /line \d+/.test((document.querySelector("#pa-stream") || {}).textContent || ""), null, { timeout: 15000 }).catch(() => {});
  const out3 = await page.locator("#pa-stream").innerText().catch(() => "");
  check("agents: after a reload the Court's panel follows its goal again, on the Agents tab", /line \d+/.test(out3) &&
        await page.locator('#agents-tabs [data-atab="agents"].on').count() === 1, out3.slice(0, 120).replace(/\n/g, " | "));
  if (await page.locator("#pa-run-stop").isVisible().catch(() => false)) await page.click("#pa-run-stop");
  await page.waitForTimeout(3000);
  // every goal of the last two weeks, whoever asked it, with its log a click away
  await page.click('[data-nav="playground"]');
  await page.click('[data-nav="agents"]');
  await page.waitForSelector("#agents-runs .run-card", { timeout: 8000 }).catch(() => {});
  const recentGoal = await page.locator("#agents-runs .run-card").first().innerText().catch(() => "");
  check("agents: recent goals list the Court's, by who asked", recentGoal.includes("slow") && recentGoal.includes("court"), recentGoal.replace(/\n/g, " | "));
  await page.locator("#agents-runs .run-card").first().click().catch(() => {});
  await page.waitForSelector("#run-log", { timeout: 8000 }).catch(() => {});
  check("agents: a click opens a recent goal's whole log", /line \d+/.test(await page.locator("#run-log").innerText().catch(() => "")),
        (await page.locator("#agents-detail").innerText().catch(() => "")).slice(0, 160));

  // ---- A chat's command mode: local by default; full access asks, and shows a red bar
  await page.click('[data-nav="playground"]');
  await page.waitForTimeout(400);
  check("access: a chat starts local", await page.locator("#access-select").inputValue() === "local" &&
        !(await page.locator("#full-access-bar").isVisible()));
  page.once("dialog", (d) => d.accept());
  await page.selectOption("#access-select", "full");
  await page.waitForTimeout(300);
  check("access: full access shows the red bar", await page.locator("#full-access-bar").isVisible());
  page.once("dialog", (d) => d.dismiss());
  await page.selectOption("#access-select", "web");
  await page.waitForTimeout(200);
  check("access: back to web, the bar goes", await page.locator("#access-select").inputValue() === "web" &&
        !(await page.locator("#full-access-bar").isVisible()));
  await page.selectOption("#access-select", "local");

  // ---- Sessions: a session saved elsewhere appears live; opening it loads its messages
  await page.click('[data-hub="workspaces"]');
  await page.click('[data-nav="sessions"]');
  await page.waitForTimeout(1000);
  await post("/api/sessions", { id: "s-ui-check", title: "saved by another client", model: "fake-model", turns: 2, chars: 20, updated: Date.now(),
    messages: [{ role: "user", content: "what is 2+2" }, { role: "assistant", content: "four" }] });
  await page.waitForTimeout(1200);
  const row = page.locator("#sessions-box .trow", { hasText: "saved by another client" });
  check("sessions: appears live", await row.count() === 1);
  // rename it in place; a later save from a client keeps the name
  await row.hover(); await row.locator(".ren").click();
  await page.locator("#sessions-box .ren-input").fill("Arithmetic with the fake");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(600);
  await post("/api/sessions", { id: "s-ui-check", title: "saved by another client", model: "fake-model", turns: 2, chars: 20, updated: Date.now(),
    messages: [{ role: "user", content: "what is 2+2" }, { role: "assistant", content: "four" }] });
  await page.waitForTimeout(1200);
  const renamed = page.locator("#sessions-box .trow", { hasText: "Arithmetic with the fake" });
  check("sessions: each row has its access dot", await page.locator("#sessions-box .trow .access-dot.local").count() >= 1);
  check("sessions: renamed in place, and the name outlives a later save", await renamed.count() === 1 &&
        await page.locator("#sessions-box .trow", { hasText: "saved by another client" }).count() === 0);
  await renamed.locator(".tname").click();
  await page.waitForTimeout(1000);
  const msgs = await page.locator("#msgs").innerText().catch(() => "");
  check("sessions: opening loads the messages", msgs.includes("what is 2+2") && msgs.includes("four"), msgs.slice(0, 100).replace(/\n/g, " | "));

  // ---- Playground: a chat turn through the proxy, streamed into the page
  await page.click('[data-nav="playground"]');
  await page.waitForTimeout(500);
  await page.click("#new-chat");
  await page.fill("#input", "ping from the browser");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  const chat = await page.locator("#msgs").innerText().catch(() => "");
  check("playground: streamed reply shown", chat.includes("echo: ping from the browser"), chat.slice(0, 160).replace(/\n/g, " | "));

  // ---- Playground: a turn bb adds to the chat open here shows up in it, no reload
  let open = null;
  for (let i = 0; i < 30 && !open; i++) {
    open = (await (await fetch(BASE + "/api/sessions")).json()).find((x) => x.title === "ping from the browser");
    if (!open) await page.waitForTimeout(200);
  }
  if (open) {
    await post("/api/sessions/" + open.id + "/turns", { text: "ping from the terminal", model: "fake-model", cwd: "/" });
    await page.waitForTimeout(3000);
  }
  const chat2 = await page.locator("#msgs").innerText().catch(() => "");
  check("playground: a turn from a terminal shows in the open chat", !!open && chat2.includes("echo: ping from the terminal") && chat2.includes("echo: ping from the browser"),
        chat2.slice(-200).replace(/\n/g, " | "));

  // ---- Projects: made in the form, its folder made, then picked in the Playground
  const projDir = require("path").join(require("os").tmpdir(), "bb-ui-project-" + Date.now(), "billing");
  await page.click('[data-hub="workspaces"]');
  await page.click('[data-nav="projects"]');
  await page.waitForTimeout(800);
  await page.click("#new-project");
  const form = page.locator("#projects-box .card").first();
  await form.locator("input").nth(0).fill("Billing");
  await form.locator("input").nth(1).fill(projDir);
  await form.locator("textarea").fill("Money is integer cents.");
  await form.locator("button", { hasText: "Create project" }).click();
  await page.waitForTimeout(1200);
  const cards = await page.locator("#projects-box").innerText();
  check("projects: made from the form", cards.includes("Billing") && cards.includes(projDir), cards.slice(0, 200).replace(/\n/g, " | "));
  check("projects: its folder is made", require("fs").existsSync(projDir), projDir);
  await page.click('[data-nav="playground"]');
  await page.waitForTimeout(500);
  const pick = page.locator("#project-select");
  check("projects: the Playground's picker has it, chosen", await pick.isVisible() && (await pick.locator("option:checked").innerText()) === "Billing",
        await pick.isVisible() ? await pick.locator("option:checked").innerText() : "hidden");
  // ---- Open in terminal: a server with no window of its own gives the command
  await page.click("#new-chat");
  await page.click("#terminal-btn");
  await page.waitForTimeout(800);
  const helpText = await page.locator("#help-body").innerText().catch(() => "");
  check("terminal: the command to continue in a terminal", helpText.includes("Continue in a terminal") && /bb chat -P p-[0-9a-f]+/.test(helpText),
        helpText.slice(0, 200).replace(/\n/g, " | "));
  try { require("fs").rmSync(require("path").dirname(projDir), { recursive: true, force: true }); } catch (e) {}

  // ---- Add a rack: pair over ssh, see what was found, keep it; the card then drives it
  // Models & Cluster hubs consolidate Deploy, Models, Gateways, Cluster and Evals cleanly in the sidebar
  check("sidebar: Models & Cluster consolidate Deploy, Models, Gateways, Cluster and Evals cleanly",
        await page.locator('.side [data-hub="models"]').isVisible() && await page.locator('.side [data-hub="cluster"]').isVisible());
  await page.click('[data-hub="models"]');
  await page.click('[data-nav="recipes"]');
  await page.waitForTimeout(1200);
  // with no machine added, Deploy opens on this computer, and offers to install dgx-serve here
  const here = await page.locator("#deploy-card").innerText().catch(() => "");
  check("deploy: this computer first, with the install", here.startsWith("This computer") && await page.locator("#install-here-btn").isVisible().catch(() => false),
        here.slice(0, 160).replace(/\n/g, " | "));
  check("deploy: ask for a recipe", await page.locator("#ask-recipe").isVisible().catch(() => false));
  check("deploy: machines, found on a button press", await page.locator("#machines-find").isVisible().catch(() => false));
  await page.click("#add-rack");
  await page.fill("#rack-target", "you@box");
  await page.click("#rack-pair");
  await page.waitForSelector("#rack-found", { timeout: 20000 }).catch(() => {});
  const found = await page.locator("#rack-found").innerText().catch(() => "");
  check("racks: pairing shows what it found", found.startsWith("box \u00b7 dgx") && found.includes("engine: not reachable from here"),
        found.replace(/\n/g, " | "));
  check("racks: what did not answer cannot be ticked", await page.locator("#rack-add-gateway").isDisabled().catch(() => false));
  await page.click("#rack-save").catch(() => {});
  await page.waitForTimeout(2000);
  const rackHead = await page.locator("#deploy-card").innerText().catch(() => "");
  check("racks: saved, the card drives it", rackHead.startsWith("box") && rackHead.includes("Recipes for box") && rackHead.includes("qwen3-8b"),
        rackHead.slice(0, 200).replace(/\n/g, " | "));

  // dgx-serve on that machine is older than the copy this app carries: the card says so, and Update brings it level
  const behind = await page.locator("#dgx-serve-state").innerText().catch(() => "");
  check("deploy: a machine behind this app's copy of dgx-serve says so, with Update",
        behind.includes("dgx-serve on box: older than the copy this app carries (1.0.0-test 2222222).") &&
        await page.locator("#dgx-serve-update").isVisible().catch(() => false), behind);
  let updAsked = "";
  page.removeAllListeners("dialog");      // an earlier step left one waiting for a question that was never asked
  page.once("dialog", (d) => { updAsked = d.message(); d.accept(); });
  await page.click("#dgx-serve-update").catch(() => {});
  await page.waitForFunction(() => document.body.innerText.includes("what is serving keeps serving"), null, { timeout: 20000 }).catch(() => {});
  const updLog = await page.locator("body").innerText().catch(() => "");
  check("deploy: Update asks first, and says what it will do", updAsked.startsWith("Update dgx-serve on box to 1.0.0-test 2222222?") && updAsked.includes("your own ssh"), updAsked);
  check("deploy: Update puts this app's copy there", updLog.includes("updating it to dgx-serve 1.0.0-test 2222222, from the copy this app carries") &&
        updLog.includes("what is serving keeps serving") && !updLog.includes("BB_"), updLog.slice(-400).replace(/\n/g, " | "));
  await page.waitForFunction(() => !document.querySelector("#dgx-serve-state"), null, { timeout: 20000 }).catch(() => {});
  const level = await page.locator("#deploy-facts").innerText().catch(() => "");
  check("deploy: afterwards the card no longer says it is behind",
        (await page.locator("#dgx-serve-state").count()) === 0 && level.includes("dgx-serve 1.0.0-test 2222222"), level);

  // ---- Auth boundary: a tab without the one-time /handoff cookie shows #locked, and this tab has none
  check("auth: handoff cookie let the app run unlocked", (await page.locator("#locked").count()) === 0);
  if (process.env.BB_UI_TOKEN && page._rawGoto) {
    const unauthedCtx = await browser.newContext();
    const unauthedPage = await unauthedCtx.newPage();
    await unauthedPage._rawGoto(BASE + "/");
    await unauthedPage.waitForSelector("#locked", { timeout: 8000 }).catch(() => {});
    const lockText = await unauthedPage.locator("#locked").innerText().catch(() => "");
    check("auth: unauthenticated tab shows #locked instructions", lockText.includes("access link") && lockText.includes("bb open"), lockText.slice(0, 120));
    await unauthedCtx.close();
  }

  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
