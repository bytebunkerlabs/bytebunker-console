// Browser journeys for the Playground's Edit, Retry, Fork and Compare, with the app's own dialogs
// (window.__bbForceModal: under a driven browser the page would otherwise ask through the native ones).
const { chromium } = require("playwright-core");
const BASE = process.env.BB_UI_BASE || "http://127.0.0.1:18797", ENG = process.env.BB_UI_ENGINE || "http://127.0.0.1:18998";
const post = (path, body) => fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const get = (path) => fetch(BASE + path).then((r) => r.json());
const del = (path) => fetch(BASE + path, { method: "DELETE" }).then((r) => r.json()).catch(() => ({}));
const script = (replies) => fetch(ENG + "/_fake/script", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(replies) });
const asked = async () => (await (await fetch(ENG + "/_fake/requests")).json()).length;
const results = [];
const check = (name, ok, detail) => results.push([name, !!ok, detail || ""]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } };
// a scripted reply no turn took (a run stopped before it asked the engine) would answer the next journey's turn
const drain = async () => {
  for (let i = 0; i < 8; i++) {
    const r = await (await fetch(ENG + "/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: "fake-model", messages: [{ role: "user", content: "drain" }] }) })).json();
    if (((r.choices || [{}])[0].message || {}).content === "echo: drain") return;
  }
};

const said = (n) => ({ role: "bot", content: n + " answer", model: "fake-model", turn: "t-uichat-" + n, meta: "fake-model" });
const chat = (id, title, messages) => ({ id, title, model: "fake-model", turns: messages.length, chars: 40, updated: Date.now(), messages });
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
const TWO = ["user:first question", "bot:first answer", "user:second question", "bot:second answer"].join("|");

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  // (these journeys cut streams and make the engine fail: a request that failed is their doing)
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_FAILED|ERR_ABORTED|Failed to load resource/.test(m.text())) errors.push("console: " + m.text()); });
  const saves = [];             // what the page itself saves, whole sessions
  page.on("request", (r) => { if (r.method() === "POST" && /\/api\/sessions$/.test(r.url())) saves.push(r.postData() || ""); });
  await page.addInitScript(() => { window.__bbForceModal = true; });
  // a second model for Compare: the one engine answers for any name, and the server sends a name no
  // gateway lists to its first gateway
  await page.route(/\/api\/models(\?|$)/, async (route) => {
    const res = await route.fetch();
    const d = await res.json();
    if (d.data && d.data.length) d.data.push(Object.assign({}, d.data[0], { id: "fake-model-b" }));
    await route.fulfill({ response: res, json: d });
  });
  const LIST = /\/api\/runs\?kind=chat&limit=20$/, EVENTS = /\/api\/runs\/[^/]+\/events$/;
  await page.goto(BASE + "/");
  await sleep(1500);

  const stored = async (id) => ((await get("/api/sessions?id=" + id)).messages || []).map((m) => m.role + ":" + (m.content || "") + (m.error ? " [error]" : ""));
  const streaming = () => page.evaluate(() => document.querySelector("#send-btn").classList.contains("stop"));
  const bubbles = () => page.evaluate(() => [...document.querySelectorAll("#msgs > .msg")].map((m) => {
    const e = m.querySelector(".msg-err"), u = m.querySelector(".msg-user > div:not(.msg-attach):not(.user-acts)"), b = m.querySelector(".bot-parts");
    return e ? "[error] " + e.textContent : u ? u.textContent : b ? b.textContent.trim() : m.textContent.trim().slice(0, 40);
  }));
  const dialog = () => page.evaluate(() => {
    const w = document.querySelector("#bb-confirm-dialog");
    if (!w) return null;
    return { text: (w.querySelector("#bb-confirm-text") || w).textContent, focus: document.activeElement ? document.activeElement.textContent : "",
             buttons: [...w.querySelectorAll("button")].map((b) => b.textContent) };
  });
  const notice = () => page.evaluate(() => { const w = document.querySelector("#bb-notice-dialog"); return w ? (w.querySelector("#bb-notice-text") || w).textContent : null; });
  // every journey starts from the same place: nothing being written, no dialog up, the engine's script empty
  const fresh = async () => {
    if (await streaming()) { await page.click("#send-btn").catch(() => {}); await until(async () => !(await streaming()), 8000); }
    await page.evaluate(() => { for (const id of ["bb-notice-dialog", "bb-confirm-dialog", "regen-dialog"]) { const w = document.getElementById(id); if (w) (w.querySelector("button") || w).click(); } });
    await page.evaluate(() => { if (document.querySelector("#compare-btn").classList.contains("on")) document.querySelector("#compare-btn").click(); });
    await drain();
  };
  const open = async (title, n) => {
    await page.click('[data-hub="workspaces"]');
    await page.click('[data-nav="sessions"]');
    await page.locator("#sessions-box .trow .tname", { hasText: title }).first().click();
    await page.waitForFunction((k) => document.querySelectorAll("#msgs > .msg").length === k && document.querySelector("#screen-playground.on"), n, { timeout: 8000 }).catch(() => {});
  };
  const two = async () => {
    await fresh();
    await post("/api/sessions", chat("s-uichat-a", "first question", [{ role: "user", content: "first question" }, said("first"), { role: "user", content: "second question" }, said("second")]));
    await open("first question", 4);
  };
  const retry = async (nth) => {
    await page.click("#msgs > .msg:nth-child(" + nth + ") .msg-meta button:has-text('retry')");
    await page.click("#regen-dialog button:has-text('Regenerate')");
  };
  const journey = async (name, fn) => { try { await fn(); } catch (e) { check(name + ": the journey ran through", false, String(e.message).split("\n")[0]); } };
  const made = ["s-uichat-a", "s-uichat-b", "s-uichat-c"];
  const mine = async (title) => { const s = (await get("/api/sessions")).find((x) => x.title === title); if (s && !made.includes(s.id)) made.push(s.id); return s; };

  await journey("retry while the engine fails", async () => {
    await two();
    await script([{ status: 500, error: "boom" }]);
    await retry(4);
    const told = await until(notice, 10000);
    check("retry: the engine fails, and a notice says the chat is back as it was", /did not come/.test(told || "") && /boom/.test(told || "") && /back as it was/.test(told || ""), String(told));
    await until(async () => !(await streaming()), 8000);
    await sleep(500);
    check("retry: the engine fails, and the old answer is still on screen", (await bubbles()).join("|") === "first question|first answer|second question|second answer", (await bubbles()).join("|"));
    check("retry: the engine fails, and the server still has the old answer", (await stored("s-uichat-a")).join("|") === TWO, (await stored("s-uichat-a")).join("|"));
  });

  await journey("retry of an earlier answer", async () => {
    await two();
    const before = await asked();
    await retry(2);
    const q = await until(dialog, 4000);
    check("retry of an earlier answer: asks first, names the 2 later messages and Fork", !!q && /2 messages/.test(q.text) && /Fork/.test(q.text), JSON.stringify(q));
    check("retry of an earlier answer: the question opens on Cancel", !!q && q.focus === "Cancel", JSON.stringify(q));
    if (q) await page.click("#bb-confirm-dialog button:has-text('Cancel')");
    await sleep(900);
    check("retry of an earlier answer: Cancel sends nothing and removes nothing", (await asked()) === before && (await stored("s-uichat-a")).join("|") === TWO && (await bubbles()).length === 4,
          ((await asked()) - before) + " asked, " + (await stored("s-uichat-a")).join("|"));
  });

  await journey("retry, then Stop", async () => {
    await two();
    await script([{ content: "a new answer that takes a long while to come, a few letters at a time", pace: 0.4 }]);
    await retry(4);
    await until(async () => (await streaming()) && (await bubbles()).some((b) => b.startsWith("a new")), 8000);
    await page.click("#send-btn");
    const stopped = await until(notice, 10000);
    check("retry, then Stop: a notice says it was stopped and the chat is back", /stopped/.test(stopped || "") && /back as it was/.test(stopped || ""), String(stopped));
    await until(async () => !(await streaming()), 8000);
    await sleep(500);
    check("retry, then Stop: the old answer is on screen and on the server", (await bubbles()).join("|") === "first question|first answer|second question|second answer" &&
          (await stored("s-uichat-a")).join("|") === TWO, (await bubbles()).join("|") + " / " + (await stored("s-uichat-a")).join("|"));
  });

  await journey("retry, then New chat", async () => {
    await two();
    await script([{ content: "a new answer that takes a long while to come, a few letters at a time", pace: 0.4 }]);
    await retry(4);
    await until(async () => (await streaming()) && (await bubbles()).some((b) => b.startsWith("a new")), 8000);
    await page.click("#new-chat");
    const back = await until(async () => (await stored("s-uichat-a")).join("|") === TWO, 12000);
    check("retry, then New chat: the chat that was left has its old answer again on the server", back, (await stored("s-uichat-a")).join("|"));
    check("retry, then New chat: the new chat stays empty", (await bubbles()).length === 0, (await bubbles()).join("|"));
  });

  const editSecond = async () => {
    await two();
    await page.hover("#msgs > .msg:nth-child(3) .msg-user");
    await page.click("#msgs > .msg:nth-child(3) .user-acts button:has-text('edit')");
    await page.fill("#msgs > .msg:nth-child(3) textarea", "second question, put another way");
  };

  await journey("edit, and the cut cannot be saved", async () => {
    await editSecond();
    const n0 = await asked();
    const SAVE = /\/api\/sessions$/;
    const full = async (route) => (route.request().method() === "POST" ? route.fulfill({ status: 500, json: { error: "the disk is full" } }) : route.continue());
    await page.route(SAVE, full);
    try {
      await page.click("#msgs > .msg:nth-child(3) button:has-text('Save & send')");
      const told = await until(notice, 6000);
      await sleep(600);
      check("edit: a cut that cannot be saved sends nothing, and says so", /could not be saved/.test(told || "") && (await asked()) === n0, String(told) + " / " + ((await asked()) - n0) + " asked");
    } finally { await page.unroute(SAVE, full); }
    check("edit: a cut that cannot be saved removes nothing, and keeps what was typed", (await stored("s-uichat-a")).join("|") === TWO &&
          (await page.locator("#msgs > .msg:nth-child(3) textarea").inputValue().catch(() => "")) === "second question, put another way", (await stored("s-uichat-a")).join("|"));
  });

  await journey("edit, and the server refuses the turn", async () => {
    await editSecond();
    const TURNS = /\/api\/sessions\/[^/]+\/turns$/;
    const busy = async (route) => route.fulfill({ status: 409, json: { error: "a turn is already running in this session" } });
    await page.route(TURNS, busy);
    try {
      await page.click("#msgs > .msg:nth-child(3) button:has-text('Save & send')");
      const told = await until(notice, 8000);
      check("edit: a turn the server refuses puts the chat back, and says why", /already running/.test(told || "") && /back as it was/.test(told || ""), String(told));
    } finally { await page.unroute(TURNS, busy); }
    await sleep(500);
    check("edit: a turn the server refuses leaves the old turn on screen and on the server", (await bubbles()).join("|") === "first question|first answer|second question|second answer" &&
          (await stored("s-uichat-a")).join("|") === TWO, (await bubbles()).join("|") + " / " + (await stored("s-uichat-a")).join("|"));
  });

  await journey("retry that works, and fork", async () => {
    await two();
    await script([{ content: "a better second answer" }]);
    await retry(4);
    await until(async () => (await bubbles())[3] === "a better second answer" && !(await streaming()), 10000);
    await sleep(600);
    check("retry: a whole new answer replaces the old one, with no notice", (await stored("s-uichat-a")).join("|") === "user:first question|bot:first answer|user:second question|bot:a better second answer" &&
          (await notice()) === null, (await stored("s-uichat-a")).join("|") + " / notice: " + (await notice()));
    // Fork: the copy is named, so Sessions tells it from the chat it came from
    await page.click("#msgs > .msg:nth-child(2) .msg-meta button:has-text('fork')");
    const fork = await until(async () => (await get("/api/sessions")).find((s) => /-fork$/.test(s.id)), 6000);
    if (fork) made.push(fork.id);
    const orig = (await get("/api/sessions")).find((s) => s.id === "s-uichat-a") || {};
    check("fork: the new session's name tells it from the original", !!fork && fork.title === "Fork of first question" && orig.title === "first question" && fork.turns === 2,
          JSON.stringify(fork && { title: fork.title, turns: fork.turns }) + " / original: " + orig.title);
  });

  await journey("edit with a picture", async () => {
    await fresh();
    await post("/api/sessions", chat("s-uichat-b", "what is in this picture", [
      { role: "user", content: "what is in this picture", attachments: [{ kind: "image", name: "dot.png", size: 68, mime: "image/png", dataURL: PNG }] }, said("picture")]));
    await open("what is in this picture", 2);
    await page.hover("#msgs > .msg:nth-child(1) .msg-user");
    await page.click("#msgs > .msg:nth-child(1) .user-acts button:has-text('edit')");
    await page.fill("#msgs > .msg:nth-child(1) textarea", "and what colour is it");
    const n0 = await asked();
    await page.click("#msgs > .msg:nth-child(1) button:has-text('Save & send')");
    const pq = await until(dialog, 4000);
    check("edit with a picture: the question about pictures comes before anything is cut", !!pq && /not marked as accepting images/.test(pq.text) &&
          (await stored("s-uichat-b")).length === 2, JSON.stringify(pq) + " / " + (await stored("s-uichat-b")).join("|"));
    if (pq) await page.click("#bb-confirm-dialog button:has-text('Cancel')");
    await sleep(900);
    check("edit with a picture: Cancel sends nothing, removes nothing and keeps what was typed", (await asked()) === n0 &&
          (await stored("s-uichat-b")).join("|") === "user:what is in this picture|bot:picture answer" &&
          (await page.locator("#msgs > .msg:nth-child(1) textarea").inputValue().catch(() => "")) === "and what colour is it",
          ((await asked()) - n0) + " asked, " + (await stored("s-uichat-b")).join("|"));
  });

  await journey("numbered lists, and a turn being written", async () => {
    await fresh();
    await page.click("#new-chat");
    await script([{ content: "1. Install it\n```sh\nmake install\n```\n2. Run it\n```sh\nmake run\n```\n3. Check it\n\nLater steps:\n\n5. five\n6. six", pace: 0.25, chunk: 6 }]);
    await page.fill("#input", "give me the steps"); await page.press("#input", "Enter");
    await until(async () => (await streaming()) && (await page.locator("#msgs > .msg:last-child .bot-parts").innerText().catch(() => "")).length > 8, 8000);
    const buttons = () => page.evaluate(() => ({ bot: [...document.querySelectorAll("#msgs > .msg:last-child .msg-meta button")].map((b) => b.textContent),
                                                 user: [...document.querySelectorAll("#msgs > .msg:nth-last-child(2) .user-acts button")].map((b) => b.textContent) }));
    const mid = await buttons();
    check("while an answer is written: no rating, test, retry, fork or edit on its turn", (await streaming()) && !mid.bot.some((b) => /good|bad|test|retry|fork/.test(b)) &&
          !mid.user.some((b) => /edit|fork/.test(b)), JSON.stringify(mid));
    await until(async () => !(await streaming()), 15000);
    await sleep(500);
    const end = await buttons();
    check("when it has ended: they are all there", ["good", "bad", "retry", "fork"].every((b) => end.bot.includes(b)) && ["edit", "fork"].every((b) => end.user.includes(b)), JSON.stringify(end));
    // the number a browser shows for an item: its value, else its place in its list
    const nums = await page.evaluate(() => [...document.querySelectorAll("#msgs > .msg:last-child ol")].map((ol) => [...ol.children].map((li, i) => (li.hasAttribute("value") ? li.value : i + 1))));
    check("numbered lists: steps split by code blocks are 1, 2, 3, and a list that starts at 5 says 5, 6", JSON.stringify(nums) === "[[1],[2],[3],[5,6]]", JSON.stringify(nums));
    await mine("give me the steps");
  });

  await journey("a stream error with the run outside the newest 20", async () => {
    await fresh();
    await page.click("#new-chat");
    let cut = 0;
    const twenty = async (route) => route.fulfill({ json: { runs: Array.from({ length: 20 }, (_, i) => ({ id: "chat-other" + i, kind: "chat", state: "done", started: 1 })), seq: 0 } });
    const breakOnce = async (route) => (cut++ ? route.continue() : route.abort());
    await page.route(LIST, twenty);
    await page.route(EVENTS, breakOnce);
    try {
      await script([{ content: "the answer, after a first connection that broke", delay: 2.5 }]);
      await page.fill("#input", "does a blip end my turn"); await page.press("#input", "Enter");
      await until(async () => cut > 0, 5000);
      await sleep(1200);
      check("a stream error with the run outside the newest 20: the turn is still being followed", await streaming(), "the send button is no longer Stop");
      const came = await until(async () => (await bubbles()).some((b) => b.startsWith("the answer, after")) && !(await streaming()), 20000);
      check("a stream error with the run outside the newest 20: the answer comes when the stream is back", came, (await bubbles()).join("|"));
    } finally {
      await page.unroute(LIST, twenty);
      await page.unroute(EVENTS, breakOnce);
    }
    await sleep(1500);            // (where the turn was taken for finished, it still ends on the server)
    await mine("does a blip end my turn");
  });

  const cmpRuns = async () => ((await get("/api/runs?kind=chat&limit=12")).runs || []).filter((r) => /^cmp-/.test((r.meta || {}).session || ""));
  const startCompare = async (text) => {
    await page.click("#new-chat");
    await page.click("#compare-btn");
    await page.selectOption("#compare-model-select", "fake-model-b");
    await page.fill("#input", text); await page.press("#input", "Enter");
  };

  await journey("compare, then an ordinary turn", async () => {
    await fresh();
    await script([{ content: "ANSWER-ONE of the two" }, { content: "ANSWER-TWO of the two" }]);
    await startCompare("which of you is right");
    await until(async () => (await page.locator(".msg-compare .compare-head button:not([disabled])").count()) === 2, 12000);
    const cmpChat = await until(() => mine("which of you is right"), 6000);
    const sides = async () => (((await get("/api/sessions?id=" + (cmpChat || {}).id)).messages || []).find((m) => m.kind === "compare") || {}).sides || [];
    check("compare: both answers are saved", (await sides()).map((s) => s.content).sort().join("|") === "ANSWER-ONE of the two|ANSWER-TWO of the two", JSON.stringify((await sides()).map((s) => s.content)));
    await page.click("#compare-btn");                               // an ordinary turn next, with no Keep
    await script([{ content: "an ordinary answer" }]);
    await page.fill("#input", "and now one of you"); await page.press("#input", "Enter");
    await until(async () => (await bubbles()).includes("an ordinary answer") && !(await streaming()), 12000);
    await sleep(500);
    check("compare: after an ordinary turn the server still has both answers", (await sides()).map((s) => s.content).sort().join("|") === "ANSWER-ONE of the two|ANSWER-TWO of the two",
          JSON.stringify((await sides()).map((s) => s.content)) + " / " + (await stored((cmpChat || {}).id)).join("|"));
    const cols = await page.locator(".msg-compare .compare-col .bot-parts").allInnerTexts();
    check("compare: and the page still shows both, side by side", cols.map((t) => t.trim()).sort().join("|") === "ANSWER-ONE of the two|ANSWER-TWO of the two", JSON.stringify(cols));
  });

  await journey("compare, then another chat is opened", async () => {
    await fresh();
    await post("/api/sessions", chat("s-uichat-c", "an older chat", [{ role: "user", content: "an older question" }, said("older")]));
    const seen = new Set((await cmpRuns()).map((r) => r.id));
    const these = async () => (await cmpRuns()).filter((r) => !seen.has(r.id));
    await script([{ content: "a slow side that writes on and on for quite a while, word by word", pace: 0.5 }, { content: "another slow side that writes on and on for quite a while too", pace: 0.5 }]);
    await startCompare("compare, then I leave");
    await until(async () => (await page.locator(".msg-compare .compare-col .bot-parts").allInnerTexts()).filter((t) => t.trim().length > 3).length === 2, 10000);
    saves.length = 0;
    await open("an older chat", 2);
    const ended = await until(async () => { const r = await these(); return r.length === 2 && r.every((x) => x.state === "cancelled"); }, 4000);
    check("compare: opening another chat stops both of its runs", ended, JSON.stringify((await these()).map((r) => r.state)));
    await page.click("#compare-btn");                               // off: an ordinary turn in the chat now open
    await script([{ content: "the older chat answers slowly, bit by bit, for longer than the compare would have run, and on, and on", pace: 0.4 }]);
    await page.fill("#input", "a question for the older chat"); await page.press("#input", "Enter");
    await until(streaming, 5000);
    await until(async () => (await these()).every((x) => ["done", "error", "cancelled"].includes(x.state)), 15000);
    await sleep(900);
    check("compare: when its runs have ended, the turn in the other chat is still the one being written", await streaming(), "the send button is no longer Stop");
    const turn = ((await get("/api/runs?kind=chat&limit=6")).runs || []).find((r) => (r.meta || {}).session === "s-uichat-c") || {};
    if (!(await streaming())) await post("/api/runs/" + turn.id + "/cancel", {}); else await page.click("#send-btn");      // Stop still stops that turn
    await until(async () => (((await get("/api/runs?kind=chat&limit=6")).runs || []).find((r) => r.id === turn.id) || {}).state === "cancelled", 8000);
    await sleep(600);
    const after = await get("/api/sessions?id=s-uichat-c");
    check("compare: nothing of it is saved into the other chat", !saves.some((b) => b.includes('"s-uichat-c"')) && !(after.messages || []).some((m) => m.kind === "compare"),
          saves.length + " saves by the page: " + saves.map((b) => b.slice(0, 70)).join(" || "));
    await mine("compare, then I leave");
  });

  await journey("compare, and one side's stream breaks", async () => {
    await fresh();
    const known = new Set((await cmpRuns()).map((r) => r.id));
    const these = async () => (await cmpRuns()).filter((r) => !known.has(r.id));
    let victim = "";
    const breakOne = async (route) => { const id = route.request().url().split("/api/runs/")[1].split("/")[0]; if (!victim) victim = id; return id === victim ? route.abort() : route.continue(); };
    await page.route(EVENTS, breakOne);
    try {
      await script([{ content: "this side keeps writing for some time, a little at a time, on and on", pace: 0.5 }, { content: "this side keeps writing for some time, a little at a time, on and on", pace: 0.5 }]);
      await startCompare("one of you will be cut off");
      const errShown = await until(async () => (await page.locator(".msg-compare .compare-col .msg-err").allInnerTexts()).some((t) => /lost the connection/.test(t)), 6000);
      check("compare: a side whose stream breaks ends as an error that is shown", errShown, JSON.stringify(await page.locator(".msg-compare .compare-col").allInnerTexts()));
      const other = await until(async () => (await page.locator(".msg-compare .compare-col .bot-parts").allInnerTexts()).some((t) => t.trim().startsWith("this side keeps")), 6000);
      check("compare: the other side goes on", other && (await streaming()), JSON.stringify(await page.locator(".msg-compare .compare-col .bot-parts").allInnerTexts()));
      const lost = await until(async () => ((await these()).find((r) => r.id === victim) || {}).state === "cancelled", 4000);
      check("compare: the run of the side that broke is stopped", lost, JSON.stringify((await these()).map((r) => r.state)));
      if (await streaming()) await page.click("#send-btn");
      const allOver = await until(async () => { const r = await these(); return r.length === 2 && r.every((x) => x.state === "cancelled") && !(await streaming()); }, 6000);
      check("compare: and Stop still stops the side that was going", allOver, JSON.stringify((await these()).map((r) => r.state)));
    } finally {
      await page.unroute(EVENTS, breakOne);
      for (const r of await these()) if (!["done", "error", "cancelled"].includes(r.state)) await post("/api/runs/" + r.id + "/cancel", {});
    }
    await until(async () => (await these()).every((x) => ["done", "error", "cancelled"].includes(x.state)), 15000);
    await mine("one of you will be cut off");
  });

  await fresh();
  for (const s of await get("/api/sessions")) if (/-fork$/.test(s.id) && !made.includes(s.id)) made.push(s.id);
  for (const id of made) await del("/api/sessions?id=" + id);
  check("no page or console errors", errors.length === 0, errors.join(" || ").slice(0, 400));
  await browser.close();
  for (const [n, ok, d] of results) console.log((ok ? "ok    " : "FAIL  ") + n + (ok ? "" : "   -> " + d));
  process.exit(results.every((r) => r[1]) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
