// Browser checks for the layout: what the list on the left shows at each window size, the strip of cards and the
// top row of each screen in a small window, the one button that makes a new thing on each screen, the jump list,
// the picker in the composer, a job that runs a template with a blank, the tabs of an agent's pane, and the
// buttons of a tool server's row.
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797", ENG = process.env.BB_UI_ENGINE || "http://127.0.0.1:18998";
const post = (path, body) => fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const get = (path) => fetch(BASE + path).then((r) => r.json());
const script = (replies) => fetch(ENG + "/_fake/script", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(replies) });
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SCREENS = ["sessions", "projects", "recipes", "models", "gateways", "cluster", "evals", "agents", "workflows", "jobs", "mcp", "skills", "plugins", "usage", "traces", "health", "audit", "settings"];
const DEFAULT = [1380, 872], SMALLEST = [960, 612];      // the desktop window as it first opens, and as small as it goes

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: DEFAULT[0], height: DEFAULT[1] } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_NETWORK_IO_SUSPENDED|ERR_ABORTED|Failed to load resource/.test(m.text())) errors.push("console: " + m.text()); });
  await page.addInitScript(() => { window.__bbForceModal = true; });
  const size = async ([w, h]) => { await page.setViewportSize({ width: w, height: h }); await sleep(350); };
  // a screen opened by its address: the app reads the address once, when the page loads
  const open = async (screen) => { await page.goto(BASE + "/#" + screen); await page.reload(); await sleep(1100); };

  // something to list: a chat, and a template with a blank
  await page.goto(BASE + "/");
  await sleep(1200);
  await script([{ content: "A reply for the layout checks." }]);
  await page.click("#new-chat"); await sleep(300);
  await page.fill("#input", "A chat for the layout checks"); await page.click("#send-btn");
  await page.waitForFunction(() => !document.getElementById("send-btn").classList.contains("stop"), null, { timeout: 30000 }).catch(() => {});
  await sleep(900);
  await post("/api/workflows", { action: "save", name: "layout-triage", workflow: { description: "log triage", kind: "chat", prompt: "Triage the log at {{path}}.", params: [{ name: "path", help: "the log" }] } });

  // ---- the list on the left: every entry in view at the sizes the app is used at
  const side = () => page.evaluate(() => {
    const vis = (e) => e.getBoundingClientRect().width > 0 && !e.closest("[hidden]") && getComputedStyle(e).display !== "none";
    const all = [...document.querySelectorAll(".side [data-nav], .side [data-hub], #nav-help")].filter(vis);
    const sc = document.querySelector(".side-scroll"), box = sc.getBoundingClientRect();
    const seen = all.filter((b) => { const r = b.getBoundingClientRect(); return r.height > 2 && r.top >= box.top - 1 && r.bottom <= Math.min(box.bottom, innerHeight) + 1; });
    return { all: all.length, seen: seen.length, cut: all.filter((b) => !seen.includes(b)).map((b) => b.innerText.trim()),
             recent: [...document.querySelectorAll("#side-recent .side-recent-item")].filter(vis).length,
             below: sc.scrollTop + sc.clientHeight < sc.scrollHeight - 6, marked: sc.classList.contains("more") };
  });
  for (const [dims, name] of [[DEFAULT, "as the window first opens"], [SMALLEST, "in the smallest window"], [[820, 700], "in a narrow window"]]) {
    await size(dims);
    const s = await side();
    check("sidebar: every entry is in view " + name, s.all >= 10 && s.seen === s.all, JSON.stringify(s));
    check("sidebar: nothing more below, and no mark that says so, " + name, !s.below && !s.marked, JSON.stringify(s));
  }
  await size(DEFAULT);
  let s = await side();
  check("sidebar: the latest chats are listed as the window first opens", s.recent >= 1 && s.recent <= 4, JSON.stringify(s));
  await size(SMALLEST);
  s = await side();
  check("sidebar: in the smallest window the latest chats give their room to the screens", s.recent === 0, JSON.stringify(s));
  await size([960, 400]);                                   // a browser window shorter than the app's own smallest
  s = await side();
  check("sidebar: in a window too short for the list, a mark says there is more below", s.seen < s.all && s.below && s.marked, JSON.stringify(s));
  await page.evaluate(() => { const sc = document.querySelector(".side-scroll"); sc.scrollTop = sc.scrollHeight; }); await sleep(300);
  s = await side();
  check("sidebar: at the end of the list the mark is gone", !s.below && !s.marked, JSON.stringify(s));

  // ---- the strip of cards and the top row of every screen, in the smallest window
  const chrome = () => page.evaluate(() => {
    const vis = (e) => e.getBoundingClientRect().width > 0 && !e.closest("[hidden]") && getComputedStyle(e).display !== "none";
    const rows = (els) => { const ys = []; for (const e of els.filter(vis)) { const r = e.getBoundingClientRect(), m = Math.round((r.top + r.bottom) / 2); if (!ys.some((y) => Math.abs(y - m) < 12)) ys.push(m); } return ys.length; };
    const scr = document.querySelector(".screen.on"), hd = scr.querySelector(":scope > header"), strip = document.getElementById("hub-strip");
    const ctl = [...hd.querySelectorAll("h1, button, select, .seg-bar, input")];
    return { header: rows(ctl), past: ctl.filter(vis).filter((e) => e.getBoundingClientRect().right > innerWidth + 1).length,
             strip: vis(strip) ? rows([...strip.querySelectorAll("button")]) : 0, small: [...strip.querySelectorAll(".hub-txt small")].filter(vis).length,
             sideways: document.documentElement.scrollWidth > innerWidth + 1 };
  });
  await size(SMALLEST);
  const wide = [], tall = [];
  for (const scr of SCREENS) {
    await open(scr);
    const c = await chrome();
    if (c.header !== 1 || c.past || c.sideways) wide.push(scr + " " + JSON.stringify(c));
    if (c.strip > 1) tall.push(scr + " " + c.strip);
  }
  check("smallest window: the top row of every screen is one row, with nothing off the edge", wide.length === 0, wide.join(" | "));
  check("smallest window: the strip of cards over a screen is one row", tall.length === 0, tall.join(" | "));
  await open("gateways");
  check("smallest window: the cards keep their names and drop their second line", (await chrome()).small === 0
        && (await page.locator('#hub-strip [data-nav="gateways"] b').innerText()).trim() === "Gateways & Keys");
  await size(DEFAULT);
  check("default window: the cards carry their second line", (await chrome()).small === 4);

  // ---- the top row of the Playground: one row as the window first opens; a group of controls never breaks in two
  await page.click('.side [data-nav="playground"]'); await sleep(500);
  const top = () => page.evaluate(() => {
    const hd = document.querySelector("#screen-playground > header");
    const mid = (e) => { const r = e.getBoundingClientRect(); return Math.round((r.top + r.bottom) / 2); };
    const shown = (e) => e.getBoundingClientRect().width > 0 && !e.closest("[hidden]");
    const kids = [...hd.querySelectorAll("button, select")].filter(shown);
    const rows = [];
    for (const m of kids.map(mid).sort((a, b) => a - b)) if (!rows.length || m - rows[rows.length - 1] > 14) rows.push(m);
    const split = [...hd.querySelectorAll(".hdr-group")].some((g) => { const ys = [...g.children].filter(shown).map(mid); return ys.length > 1 && Math.max(...ys) - Math.min(...ys) > 14; });
    return { rows: rows.length, split, past: kids.filter((e) => e.getBoundingClientRect().right > hd.getBoundingClientRect().right + 1).length,
             line: getComputedStyle(hd.querySelector(".hdr-sep")).visibility !== "hidden" && getComputedStyle(hd.querySelector(".hdr-sep")).display !== "none" };
  });
  check("playground: the side panel is open in a window this wide", await page.locator("#panel.on").count() === 1);
  // the project picker and the second model's picker come and go: with neither, as in a first chat, it is one row
  const pickers = await page.evaluate(() => ["project-select", "compare-model-select"].filter((id) => !document.getElementById(id).hidden));
  await page.evaluate((ids) => { for (const id of ids) document.getElementById(id).hidden = true; }, pickers); await sleep(250);
  let t = await top();
  check("playground: the top row is one row as the window first opens, panel open", t.rows === 1 && !t.split && !t.past && t.line, JSON.stringify(t));
  await page.evaluate((ids) => { for (const id of ids) document.getElementById(id).hidden = false; }, pickers); await sleep(250);
  for (const [w, h] of [[1380, 872], [1180, 760], [960, 612]]) {
    await size([w, h]);
    t = await top();
    check("playground: at " + w + " wide no group of controls breaks in two and none runs off the edge", !t.split && !t.past && t.rows <= 2, JSON.stringify(t));
    check("playground: at " + w + " wide the line between the groups shows only while they share a row", t.line === (t.rows === 1), JSON.stringify(t));
  }
  await size(DEFAULT);

  // ---- one button makes a new thing, at the top right of its screen
  const named = (re) => page.evaluate((src) => { const re = new RegExp(src);
    return [...document.querySelectorAll(".screen.on button")].filter((b) => b.getBoundingClientRect().width > 0 && !b.closest("[hidden]") && re.test(b.innerText.replace(/\s+/g, " ").trim())).length; }, re.source);
  for (const [scr, btn, card, re] of [["jobs", "#jobs-header-new", "#jobs-left .job-new", /New (job|schedule)$/], ["workflows", "#wf-header-new", "#workflows-left .wf-new", /New (workflow|template)$/],
                                      ["skills", "#skills-header-new", "#skill-new-card", /New skill$/],
                                      ["gateways", "#gw-header-add", "#gw-add", /Add (a )?gateway$/], ["gateways", "#gw-header-find", "#gw-find", /^Find engines$/]]) {
    await open(scr);
    const what = scr + " (" + btn + ")";
    check(what + ": one button with that name, and the form is put away", await named(re) === 1 && await page.locator(card).isVisible() === false, String(await named(re)));
    await page.click(btn); await sleep(400);
    const inForm = await page.evaluate((card) => { const a = document.activeElement, c = document.querySelector(card); return !!a && !!c && c.contains(a) && /INPUT|TEXTAREA/.test(a.tagName); }, card);
    check(what + ": it opens the form with the cursor in its first box", await page.locator(card).isVisible() && inForm);
    await page.keyboard.type("typed by hand");
    await page.click(btn); await sleep(400);
    const kept = await page.evaluate((card) => [...document.querySelectorAll(card + " input, " + card + " textarea")].some((i) => i.value === "typed by hand"), card);
    check(what + ": pressed again, the form stays open with what was typed", await page.locator(card).isVisible() && kept);
    await page.locator(card + " .skill-head button", { hasText: "Close" }).click(); await sleep(300);
    check(what + ": Close puts the form away", await page.locator(card).isVisible() === false);
  }
  await open("evals");
  await page.click("#evals-header-new-set"); await sleep(900);
  check("evals: New test set opens the form on Test sets, with the cursor in its name", await page.locator('#evals-tabs [data-etab="sets"].on').count() === 1
        && await page.evaluate(() => !!document.activeElement && document.activeElement.id === "eval-set-name"));
  await page.fill("#eval-set-name", "half typed");
  await page.click("#evals-header-new-set"); await sleep(900);
  check("evals: pressed again, what was typed is still there", (await page.inputValue("#eval-set-name").catch(() => "")) === "half typed");
  check("evals: one button says New test set", await named(/New test set$/) === 1, String(await named(/New test set$/)));

  // ---- a template with a blank, on a schedule: the job's form asks for the blank, and says so when it is left empty
  await open("workflows");
  await page.locator("#workflows-left .wf-item", { hasText: "layout-triage" }).locator("button", { hasText: "Schedule" }).click(); await sleep(1300);
  const blank = page.locator('#jobs-left .job-new [data-blank="path"]');
  check("schedule a template: the job's form opens on Schedules with the template picked and its blank to fill",
        await page.locator("#screen-jobs.on").count() === 1 && await blank.isVisible()
        && await page.evaluate(() => document.activeElement && document.activeElement.dataset.blank === "path"));
  const create = page.locator("#jobs-left .job-new button", { hasText: "Create job" });
  await create.click(); await sleep(700);
  const refused = await page.locator("#jobs-left .job-new .hint").last().innerText();
  check("schedule a template: left empty, the blank is named and nothing is saved", /path/.test(refused) && /no value/.test(refused)
        && !(await get("/api/jobs")).jobs.some((j) => j.workflow === "layout-triage"), refused);
  await blank.fill("/var/log/app.log");
  await create.click(); await sleep(900);
  const made = (await get("/api/jobs")).jobs.find((j) => j.workflow === "layout-triage");
  check("schedule a template: filled in, the job is saved with the value", !!made && (made.params || {}).path === "/var/log/app.log", JSON.stringify(made || {}).slice(0, 200));
  if (made) {
    await page.locator('#jobs-left .job-item', { hasText: "layout-triage" }).first().click().catch(() => {}); await sleep(500);
    await post("/api/jobs", { action: "delete", id: made.id });
  }

  // ---- the jump list knows the screens by the names they carry now, and by the names they had
  await page.click('.side [data-nav="playground"]'); await sleep(400);
  const lost = [];
  // (the name on each card of the strip, the name in each screen's top row, and the names from before 0.9.2a)
  for (const [typed, screen] of [["Projects", "projects"], ["Chat History", "sessions"], ["Deploy", "recipes"], ["Loaded Models", "models"], ["Gateways & Keys", "gateways"],
                                 ["Evals", "evals"], ["Live Rack", "cluster"], ["Health & Alerts", "health"], ["Agents & Court", "agents"], ["Templates", "workflows"],
                                 ["Schedules", "jobs"], ["MCP & CLI Tools", "mcp"], ["Skills", "skills"], ["Plugins", "plugins"], ["Call & Tool Traces", "traces"],
                                 ["14-Day Usage", "usage"], ["App Settings", "settings"], ["Audit Log", "audit"], ["Settings", "settings"], ["Gateways", "gateways"],
                                 ["Jobs", "jobs"], ["Workflows", "workflows"], ["Sessions", "sessions"], ["Cluster", "cluster"], ["MCP servers", "mcp"],
                                 ["Models", "models"], ["Agents", "agents"], ["Usage", "usage"], ["Traces", "traces"], ["Health", "health"], ["Audit log", "audit"]]) {
    await page.keyboard.press("Control+K"); await sleep(250);
    await page.locator("#palette input").fill(typed); await page.keyboard.press("Enter"); await sleep(450);
    if (await page.locator("#screen-" + screen + ".on").count() !== 1) lost.push(typed);
    if (await page.locator("#palette").count()) await page.keyboard.press("Escape");
  }
  check("jump list: every screen is found by the name on it and by the name it had", lost.length === 0, lost.join(", "));

  // ---- the picker in the composer: a template joins what is typed, it does not replace it
  await page.click('.side [data-nav="playground"]'); await sleep(400);
  await page.fill("#input", "a half written question");
  await page.click("#composer-tools-btn"); await sleep(900);
  await page.locator("#composer-picker .picker-pill", { hasText: "/layout-triage" }).click(); await sleep(300);
  const typed = await page.inputValue("#input");
  check("picker: a template is added under what was typed", typed.startsWith("a half written question") && typed.includes("Triage the log at {{path}}."), typed);
  await page.fill("#input", "");

  // ---- an agent's pane: its tabs are words with a line under the one picked, no box round the others
  await open("agents");
  await page.click('#agents-tabs [data-atab="agents"]'); await sleep(400);
  await page.locator("#pa-list .pa-row").first().click(); await sleep(900);
  const sides = await page.$$eval(".pa-tabs button", (els) => els.map((b) => { const c = getComputedStyle(b); return parseFloat(c.borderTopWidth) + parseFloat(c.borderLeftWidth) + parseFloat(c.borderRightWidth); }));
  check("agents: the pane's tabs carry no box", sides.length >= 2 && sides.every((v) => v === 0), JSON.stringify(sides));

  // ---- MCP & CLI Tools: the buttons of a server's row are inside the row at every size, and one line as the window first opens
  await post("/api/mcp", { action: "set_env", name: "fake", env: { BB_LAYOUT_A: "1", BB_LAYOUT_B: "2" } });     // the widest row: six buttons, one of them "Env (2)"
  const serverRows = () => page.evaluate(() => {
    const card = document.querySelector("#mcp-left > .card");
    if (!card) return [];
    const box = card.getBoundingClientRect();
    return [...card.querySelectorAll(".acts")].map((acts) => {
      const row = acts.parentElement.getBoundingClientRect(), btns = [...acts.querySelectorAll("button")], tops = [];
      for (const b of btns) { const t = Math.round(b.getBoundingClientRect().top); if (!tops.some((y) => Math.abs(y - t) < 6)) tops.push(t); }
      const out = btns.filter((b) => { const r = b.getBoundingClientRect(); return r.left < row.left || r.right > row.right || r.bottom > row.bottom || r.right > box.right; });
      return { name: acts.parentElement.querySelector("b").textContent, buttons: btns.map((b) => b.textContent), lines: tops.length, out: out.map((b) => b.textContent) };
    });
  });
  for (const [dims, name] of [[DEFAULT, "as the window first opens"], [[1240, 800], "in a window 1240 wide"], [[1101, 760], "in the narrowest window with two columns"], [SMALLEST, "in the smallest window"]]) {
    await size(dims);
    await open("mcp");
    await page.waitForSelector("#mcp-left > .card .acts button").catch(() => {});
    const rows = await serverRows(), six = rows.find((r) => r.name === "fake") || { buttons: [], lines: 0 };
    check("mcp: a server's row carries six buttons, one of them Env (2), " + name, six.buttons.length === 6 && six.buttons.includes("Env (2)"), JSON.stringify(rows));
    check("mcp: every button is inside its server's row " + name, rows.length >= 1 && rows.every((r) => r.out.length === 0), JSON.stringify(rows));
    if (dims === DEFAULT) check("mcp: the six buttons are one line as the window first opens", six.lines === 1, JSON.stringify(rows));
  }
  await size(DEFAULT);
  await post("/api/mcp", { action: "set_env", name: "fake", env: {}, clear: ["BB_LAYOUT_A", "BB_LAYOUT_B"] });

  await post("/api/workflows", { action: "delete", name: "layout-triage" });
  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
