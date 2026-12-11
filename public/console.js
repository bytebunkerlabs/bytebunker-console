/* ByteBunker Console — vanilla JS, no build, no dependencies.
   Everything on screen is real: streamed from the upstream, measured on the
   wire, or read from this server's own log. Nothing is simulated. */
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  // The API answers this app's own window and bb only (the server's token, set
  // as a cookie by a one-time link). A tab without it, or one left open across a
  // restart, says how to get back in instead of failing everywhere at once.
  const plainFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const r = await plainFetch(input, init);
    if (r.status === 401 && String(typeof input === "string" ? input : input.url || "").includes("/api/")) showLocked();
    return r;
  };
  function showLocked() {
    if (document.getElementById("locked")) return;
    const box = document.createElement("div"); box.id = "locked"; box.className = "locked";
    const card = document.createElement("div"); card.className = "locked-card";
    const h = document.createElement("h2"); h.textContent = "This page needs ByteBunker's access link";
    const p = document.createElement("p");
    p.textContent = "ByteBunker only answers its own window and the bb command on this computer. Open it from the ByteBunker app, or run bb open in a terminal on this computer for a new link (it works once, for two minutes). If the app restarted, this tab's old link no longer works.";
    const cmd = document.createElement("code"); cmd.textContent = "bb open";
    card.append(h, p, cmd); box.appendChild(card); document.body.appendChild(box);
  }
  function askConfirm(message, opts) {
    opts = opts || {};
    if (typeof navigator !== "undefined" && navigator.webdriver && !window.__bbForceModal) {
      return Promise.resolve(window.confirm(message));
    }
    return new Promise((resolve) => {
      // one question at a time: a new one answers the one it replaces with no
      const prev = document.getElementById("bb-confirm-dialog");
      if (prev && prev._finish) prev._finish(false); else if (prev) prev.remove();
      const back = document.activeElement;        // where focus was: it goes back there
      const wrap = document.createElement("div");
      wrap.id = "bb-confirm-dialog";
      wrap.className = "palette-wrap";
      wrap.setAttribute("role", "dialog");
      wrap.setAttribute("aria-modal", "true");
      wrap.setAttribute("aria-labelledby", "bb-confirm-title");
      wrap.setAttribute("aria-describedby", "bb-confirm-text");
      const box = document.createElement("div");
      box.className = "palette update-box";
      box.style.maxWidth = "460px";
      const h = document.createElement("h2");
      h.id = "bb-confirm-title";
      h.textContent = opts.title || "Confirm";
      const body = document.createElement("div");
      body.id = "bb-confirm-text";
      body.className = "hint";
      body.style.cssText = "white-space:pre-wrap;line-height:1.55;color:var(--fg);margin-top:4px";
      body.textContent = String(message || "");
      const row = document.createElement("div");
      row.className = "update-actions";
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "ghost-btn";
      cancel.textContent = opts.cancelLabel || "Cancel";
      const ok = document.createElement("button");
      ok.type = "button";
      ok.className = opts.danger ? "ghost-btn danger" : "solid-btn";
      ok.textContent = opts.okLabel || "Continue";
      let done = false;
      const finish = (ans) => {
        if (done) return;
        done = true;
        document.removeEventListener("keydown", onKey);
        wrap.remove();
        if (back && back.focus && document.contains(back)) back.focus();
        resolve(!!ans);
      };
      wrap._finish = finish;
      const onKey = (ev) => {
        if (ev.key === "Escape") { ev.preventDefault(); finish(false); }
        // Tab stays in the dialog: it goes from one of its two buttons to the other
        else if (ev.key === "Tab") { ev.preventDefault(); (document.activeElement === cancel ? ok : cancel).focus(); }
      };
      document.addEventListener("keydown", onKey);
      wrap.onclick = (ev) => { if (ev.target === wrap) finish(false); };
      cancel.onclick = () => finish(false);
      ok.onclick = () => finish(true);
      row.append(cancel, ok);
      box.append(h, body, row);
      wrap.appendChild(box);
      document.body.appendChild(wrap);
      // a question about removing something opens on Cancel: Enter alone removes nothing
      (opts.danger ? cancel : ok).focus();
    });
  }
  function showNotice(message, opts) {
    opts = opts || {};
    // a notice while one is up joins it: what the first said is not lost
    const prev = document.getElementById("bb-notice-dialog");
    if (prev && prev._say) { prev._say(message); return; }
    if (prev) prev.remove();
    const back = document.activeElement;          // where focus was: it goes back there
    const wrap = document.createElement("div");
    wrap.id = "bb-notice-dialog";
    wrap.className = "palette-wrap";
    wrap.setAttribute("role", "alertdialog");
    wrap.setAttribute("aria-modal", "true");
    wrap.setAttribute("aria-labelledby", "bb-notice-title");
    wrap.setAttribute("aria-describedby", "bb-notice-text");
    const box = document.createElement("div");
    box.className = "palette update-box";
    box.style.maxWidth = "460px";
    const h = document.createElement("h2");
    h.id = "bb-notice-title";
    h.textContent = opts.title || "Notice";
    const body = document.createElement("div");
    body.id = "bb-notice-text";
    body.className = "hint";
    body.style.cssText = "white-space:pre-wrap;line-height:1.55;color:var(--fg);margin-top:4px";
    body.textContent = String(message || "");
    const row = document.createElement("div");
    row.className = "update-actions";
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "solid-btn";
    ok.textContent = opts.okLabel || "OK";
    const close = () => {
      document.removeEventListener("keydown", onKey); wrap.remove();
      if (back && back.focus && document.contains(back)) back.focus();
    };
    const onKey = (ev) => {
      if (ev.key === "Escape" || ev.key === "Enter") { ev.preventDefault(); close(); }
      else if (ev.key === "Tab") { ev.preventDefault(); ok.focus(); }      // Tab stays in the dialog, on its one button
    };
    wrap._say = (more) => { body.textContent += "\n\n" + String(more || ""); };
    document.addEventListener("keydown", onKey);
    wrap.onclick = (ev) => { if (ev.target === wrap) close(); };
    ok.onclick = close;
    row.appendChild(ok);
    box.append(h, body, row);
    wrap.appendChild(box);
    document.body.appendChild(wrap);
    ok.focus();
  }
  window.__bbAskConfirm = askConfirm;
  window.__bbShowNotice = showNotice;
  // Effort as a person thinks of it; each model gets its own nearest level
  // (effortFor). Default sends nothing. Messages saved before 0.3 carry an
  // index into the old scale instead (OLD_EFFORT_LABEL).
  const ABSTRACT_EFFORT = [null, "off", "low", "medium", "high", "max"];
  const EFFORT_LABEL = ["Default", "Off", "Low", "Medium", "High", "Max"];
  const OLD_EFFORT_LABEL = ["None", "Min", "Low", "Medium", "High", "XHigh"];
  function effortFor(effort, caps) {        // runner.py effort_for, the same rules
    const levels = (caps && caps.effort) || [];
    if (!effort || !levels.length) return null;
    if (levels.includes(effort)) return effort;
    const near = { off: ["none", "minimal"], low: ["minimal"], medium: ["low", "high"], high: ["xhigh", "medium"], max: ["xhigh", "max", "high"] }[effort] || [];
    return near.find((l) => levels.includes(l)) || null;
  }
  // runner.py apply_thinking_switch: a model with a thinking switch
  // (dgx-serve's DIALECT_THINKING) is told off or on by the effort setting
  function applyThinkingSwitch(body, caps, effort) {
    const keys = String((caps && caps.thinking_switch) || "").split(".").filter(Boolean);
    if (!keys.length || !effort) return;
    let node = body;
    for (const k of keys.slice(0, -1)) { node[k] = Object.assign({}, node[k] || {}); node = node[k]; }
    node[keys[keys.length - 1]] = effort !== "off";
  }
  function effortLabel(e) {
    if (typeof e === "number") return OLD_EFFORT_LABEL[e] || String(e);
    return e ? e.charAt(0).toUpperCase() + e.slice(1) : "Default";
  }
  // Seconds before the heartbeat stops saying "working" and starts saying
  // "this is longer than normal". Prefill is generous: a 100k-token prompt on
  // a two-node rack legitimately takes tens of seconds before the first token.
  const STALL_PREFILL = 45;
  const STALL_STREAM = 10;   // mid-stream gaps this long are not normal decode

  const state = {
    screen: "playground",
    cfg: { identity: {}, upstream: "", monitors: 0 },
    models: [],
    model: null,
    params: { temp: 0.7, topP: 0.95, topK: 40, rep: 1.05, maxTok: 0,   // 0 = Auto
              seed: 0, effort: 0, json: false, stops: "", sys: "",
              autoCompress: true, maxHops: 40 },
    messages: [],           // {role:'user'|'bot', content, reasoning, meta, error}
    streaming: false,
    abort: null,
    session: null,          // current session id
    ctxUsed: null,          // prompt+completion tokens of the last turn
    ctxLearned: {},         // model id -> window the engine really serves, per its own 400
    calib: null,            // {model, chars, tokens}: the last prompt the engine counted for us
    tools: [],              // MCP tools discovered via /api/tools
    toolsOn: true,          // send them to the model?
    skills: [],             // skill catalog summaries from /api/skills
    activeSkills: [],       // skills attached to the current chat (names)
    activeMcpPacks: [],     // MCP / CLI tool packs explicitly pinned to the current chat
    mcpStatus: {},          // server name -> {state, tools, error}
    mcpConfig: {},          // server name -> masked config
    pendingScheduleWorkflow: null,
    skillBodies: {},        // name -> body, fetched lazily and cached
    plugins: [],            // plugin list from /api/plugins
    agentDetail: null,      // {kind:"run"|"slave", id} shown in the right-hand pane
    hist: {},               // the agents worker's GPU and output traces (monitor nodes bring their own)
  };

  /* ---------------- theme ---------------- */
  function applyTheme(dark) {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    try { localStorage.setItem("bb.theme", dark ? "dark" : "light"); } catch (e) {}
  }
  applyTheme((() => {
    try { return localStorage.getItem("bb.theme") === "dark"; } catch (e) { return false; }
  })());
  $("theme-btn").onclick = () =>
    applyTheme(document.documentElement.getAttribute("data-theme") !== "dark");

  /* ---------------- nav ---------------- */
  const screens = ["playground", "sessions", "projects", "video", "skills", "plugins", "mcp", "agents", "workflows", "jobs", "gateways", "models", "recipes", "evals", "cluster", "settings", "usage", "traces", "health", "audit"];
  const HUBS = {
    workspaces: ["projects", "sessions"],
    models: ["recipes", "models", "gateways", "evals"],
    cluster: ["cluster", "health"],
    automations: ["workflows", "jobs"],
    extensions: ["mcp", "skills", "plugins"],
    activity: ["traces", "usage"],
    settings: ["settings", "audit"],
  };
  const HUB_OF = {};
  for (const [h, list] of Object.entries(HUBS)) for (const s of list) HUB_OF[s] = h;
  const hubLast = {};
  // A screen is drawn by one drawing at a time. Asked for twice in a row (a place in the sidebar, then its card:
  // both lead to the same screen) while the first drawing still waits for the server, two drawings ran at once
  // and each put its own copy of everything on the screen. Now the second asking waits for the first to end and
  // draws once more after it, with what is true by then: leaving a screen and coming back still asks the server again.
  const drawing = {};
  function draw(key, fn) {
    const cur = drawing[key];
    if (cur && Date.now() - cur.at < 15000) { cur.again = true; return; }    // (one that never ended does not block for good)
    const mine = (drawing[key] = { at: Date.now(), again: false });
    const done = () => {
      if (drawing[key] !== mine) return;
      delete drawing[key];
      if (mine.again && state.screen === key) draw(key, fn);
    };
    let p;
    try { p = fn(); } catch (e) { done(); throw e; }                          // it starts at once, as it always did
    Promise.resolve(p).then(done, done);
  }
  function go(s) {
    // a screen whose nav entry is hidden (not set up here) is not reachable by link
    const nav = document.querySelector(`[data-nav="${s}"]`);
    if (!screens.includes(s) || (nav && nav.hidden)) s = "playground";
    state.screen = s;
    const hub = HUB_OF[s] || "";
    if (hub) hubLast[hub] = s;
    // the screen lives in the URL hash: a reload stays put, a link can open one
    try { if (location.hash.slice(1) !== s) history.replaceState(null, "", s === "playground" ? location.pathname + location.search : "#" + s); } catch (e) {}
    screens.forEach((id) => {
      $("screen-" + id).classList.toggle("on", id === s);
      const nb = document.querySelector(`[data-nav="${id}"]`);
      if (nb) nb.classList.toggle("on", id === s);
    });
    document.querySelectorAll("[data-hub]").forEach((b) => b.classList.toggle("on", b.dataset.hub === hub));
    const strip = $("hub-strip");
    if (strip) {
      strip.hidden = !hub;
      strip.querySelectorAll("[data-hub-bar]").forEach((bar) => { bar.hidden = bar.dataset.hubBar !== hub; });
    }
    $("panel").classList.toggle("on", s === "playground" && panelWanted);
    if (s === "sessions") draw(s, renderSessions);
    if (s === "projects") draw(s, renderProjects);
    if (s === "skills") draw(s, renderSkills);
    if (s === "plugins") draw(s, renderPlugins);
    if (s === "mcp") draw(s, renderMcp);
    if (s === "jobs") draw(s, renderJobs);
    if (s === "workflows") draw(s, renderWorkflows);
    if (s === "gateways") draw(s, renderGateways);
    if (s === "settings") draw(s, renderSettings);
    if (s === "agents") draw(s, renderAgents);
    if (s === "recipes") draw(s, renderRecipes);
    if (s === "cluster") pollCluster(true);
    if (s === "usage") draw(s, renderUsage);
    if (s === "audit") draw(s, renderAudit);
    if (s === "traces") draw(s, renderTraces);
    if (s === "evals") draw(s, renderEvals);
    else evalsWatch(false);
    if (s === "models") modelScores($("loaded-models"));
    if (s === "health") draw(s, renderHealth);
    if (s === "video") vidRefresh();
  }
  document.querySelectorAll("[data-nav]").forEach((b) => (b.onclick = () => go(b.dataset.nav)));
  document.querySelectorAll("[data-hub]").forEach((b) => (b.onclick = () => {
    const h = b.dataset.hub, list = HUBS[h] || [];
    go(hubLast[h] || list[0] || "playground");
  }));
  document.querySelectorAll("[data-goto]").forEach((b) => (b.onclick = () => go(b.dataset.goto)));
  // the Playground's top row: the thin line between its two groups of controls is not drawn while they sit on
  // two rows (it would hang at the end of the first). Hidden, not removed: taking it out would change the row
  const pgHead = document.querySelector("#screen-playground > header");
  if (pgHead && window.ResizeObserver) {
    const groups = pgHead.querySelectorAll(".hdr-group");
    const fold = () => { if (groups.length > 1) pgHead.classList.toggle("two-rows", groups[1].offsetTop > groups[0].offsetTop + 8); };
    new ResizeObserver(fold).observe(pgHead);
    groups.forEach((g) => new ResizeObserver(fold).observe(g));
  }
  // the list of screens in a window too short for it: a mark at its lower edge says there is more below
  const sideList = document.querySelector(".side-scroll");
  const sideMore = () => { if (sideList) sideList.classList.toggle("more", sideList.scrollTop + sideList.clientHeight < sideList.scrollHeight - 6); };
  if (sideList) {
    sideList.addEventListener("scroll", sideMore, { passive: true });
    window.addEventListener("resize", sideMore);
    if (window.ResizeObserver) new ResizeObserver(sideMore).observe(sideList);
    setTimeout(sideMore, 0);
  }
  setTimeout(() => healthBadge(), 1500);              // an alert that fired while the app was closed shows at once

  // the side panel: open in any window the app can be (960 px and up) unless you closed it; remembered
  let panelWanted = window.innerWidth >= 960;
  try { const v = localStorage.getItem("bb.panel"); if (v) panelWanted = v === "1"; } catch (e) {}
  const setPanel = (on) => { panelWanted = on; try { localStorage.setItem("bb.panel", on ? "1" : "0"); } catch (e) {} };
  $("panel").classList.toggle("on", panelWanted);   // the page opens on the Playground
  $("panel-btn").onclick = () => { setPanel(!panelWanted); go(state.screen); };
  $("code-btn").onclick = () => { setPanel(true); showCode(true); go("playground"); };
  $("code-close").onclick = () => showCode(false);
  function showCode(on) {
    $("panel-params").style.display = on ? "none" : "flex";
    $("panel-code").style.display = on ? "flex" : "none";
    if (on) $("code-snippet").textContent = snippet();
  }

  /* ---------------- params ---------------- */
  const P = state.params;
  const plural = (n, word) => n + " " + word + (n === 1 ? "" : "s");
  // token counts the way windows are named: 8192 is 8k, 262144 is 256k, 1048576 is 1M
  const fmtTok = (v) => (v >= 1048576 && v % 1048576 === 0 ? v / 1048576 + "M"
    : v >= 1024 && v % 1024 === 0 ? v / 1024 + "k"
    : v >= 1000 ? (v / 1000).toFixed(1).replace(".0", "") + "k" : String(v));
  function bindRange(id, valId, key, fmt) {
    $(id).oninput = (e) => { P[key] = +e.target.value; $(valId).textContent = fmt(P[key]); };
  }
  bindRange("temp", "temp-val", "temp", (v) => v.toFixed(2));
  bindRange("topp", "topp-val", "topP", (v) => v.toFixed(2));
  bindRange("topk", "topk-val", "topK", (v) => String(v));
  bindRange("rep", "rep-val", "rep", (v) => v.toFixed(2));
  // Max tokens: a number up to 1M, or Auto (the slider's last stop): nothing is sent, and the model may
  // use what its window has left. A number bigger than the room left is cut down per request.
  const MAX_STOPS = [256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 49152, 65536, 98304, 131072,
                     196608, 262144, 393216, 524288, 786432, 1048576];
  function maxLabel() {
    const win = state.model ? capsFor(state.model).ctx : 0;
    $("max-val").textContent = P.maxTok ? fmtTok(P.maxTok) : "Auto";
    $("max-hint").textContent = P.maxTok
      ? (win && P.maxTok > win ? "More than this model's " + fmtTok(win) + " window: each request gets what fits." : "")
      : (win ? "Up to " + fmtTok(win) + " for this model: whatever its window has left." : "Whatever the model's window has left.");
  }
  $("maxtok").max = String(MAX_STOPS.length);
  $("maxtok").value = String(MAX_STOPS.length);
  $("maxtok").oninput = (e) => { P.maxTok = MAX_STOPS[+e.target.value] || 0; maxLabel(); };
  bindRange("effort", "effort-val", "effort", (v) => EFFORT_LABEL[v]);
  bindRange("maxhops", "maxhops-val", "maxHops", String);
  $("seed").oninput = (e) => { P.seed = parseInt(e.target.value || "0", 10) || 0; };
  $("stops").oninput = (e) => { P.stops = e.target.value; };
  $("sys").oninput = (e) => { P.sys = e.target.value; $("sys-len").textContent = P.sys.length + " chars"; };
  $("json-switch").onclick = () => { P.json = !P.json; $("json-switch").classList.toggle("on", P.json); };
  $("compress-switch").onclick = () => {
    P.autoCompress = !P.autoCompress;
    $("compress-switch").classList.toggle("on", P.autoCompress);
  };
  $("tools-switch").onclick = () => { state.toolsOn = !state.toolsOn; $("tools-switch").classList.toggle("on", state.toolsOn); };
  function resetParamsInPlace() {
    Object.assign(P, {
      temp: 0.7, topP: 0.95, topK: 40, rep: 1.05, maxTok: 0,
      seed: 0, effort: 0, json: false, stops: "", sys: "",
      autoCompress: true, maxHops: 40,
    });
    state.toolsOn = true;
    $("temp").value = "0.7"; $("temp-val").textContent = "0.70";
    $("topp").value = "0.95"; $("topp-val").textContent = "0.95";
    $("topk").value = "40"; $("topk-val").textContent = "40";
    $("rep").value = "1.05"; $("rep-val").textContent = "1.05";
    $("maxtok").value = String(MAX_STOPS.length); maxLabel();
    $("effort").value = "0"; $("effort-val").textContent = EFFORT_LABEL[0];
    $("maxhops").value = "40"; $("maxhops-val").textContent = "40";
    $("seed").value = "";
    $("stops").value = "";
    $("sys").value = ""; $("sys-len").textContent = "0 chars";
    $("json-switch").classList.remove("on");
    $("compress-switch").classList.add("on");
    $("tools-switch").classList.add("on");
    const sum = $("adv-params") && $("adv-params").querySelector("summary");
    if (sum) sum.textContent = "Advanced: sampling and output";
    if ($("panel-code").style.display === "flex") $("code-snippet").textContent = snippet();
  }
  $("reset-params").onclick = resetParamsInPlace;
  // Advanced stays folded unless opened; its title says when something in it differs from the defaults
  (() => {
    const adv = $("adv-params"), sum = adv.querySelector("summary");
    try { adv.open = localStorage.getItem("bb.adv") === "1"; } catch (e) {}
    adv.addEventListener("toggle", () => { try { localStorage.setItem("bb.adv", adv.open ? "1" : "0"); } catch (e) {} });
    const mark = () => {
      const changed = P.temp !== 0.7 || P.topP !== 0.95 || P.topK !== 40 || P.rep !== 1.05 || P.seed || P.json || P.stops.trim();
      sum.textContent = "Advanced: sampling and output" + (changed ? " \u00b7 changed" : "");
    };
    adv.addEventListener("input", mark); adv.addEventListener("click", () => setTimeout(mark));
  })();
  $("model-select").onchange = (e) => { state.model = e.target.value; servingLine(); };

  function snippet() {
    const lines = [
      "from openai import OpenAI", "",
      "client = OpenAI(",
      `    base_url="${gatewayUrl(state.model) || "http://HOST:PORT/v1"}",`,
      '    api_key="YOUR_GATEWAY_KEY",', ")", "",
      "stream = client.chat.completions.create(",
      `    model="${baseId(state.model) || "MODEL"}",`,
      "    messages=[",
      '        {"role": "system", "content": SYSTEM},',
      '        {"role": "user", "content": prompt},',
      "    ],",
      `    temperature=${P.temp},`,
      `    top_p=${P.topP},`,
      P.maxTok ? `    max_tokens=${P.maxTok},` : null,
      P.seed ? `    seed=${P.seed},` : null,
      P.json ? '    response_format={"type": "json_object"},' : null,
      "    stream=True,",
      "    extra_body={",
      `        "top_k": ${P.topK},`,
      `        "repetition_penalty": ${P.rep},`,
      effortFor(ABSTRACT_EFFORT[P.effort], capsFor(state.model)) ? `        "reasoning_effort": "${effortFor(ABSTRACT_EFFORT[P.effort], capsFor(state.model))}",` : null,
      "    },", ")", "",
      "for chunk in stream:",
      '    print(chunk.choices[0].delta.content or "", end="")',
    ];
    return lines.filter(Boolean).join("\n");
  }

  /* ---------------- transcript rendering ---------------- */
  // One left-to-right pass so parts keep document order and a literal <think>
  // inside a code fence stays inside the code. An unterminated fence or think
  // block (mid-stream) runs to end of text.
  function parseParts(m) {
    const parts = [];
    if (m.reasoning) parts.push({ kind: "think", text: m.reasoning });
    const text = m.content || "";
    const re = /```([\w+-]*)\n?([\s\S]*?)(```|$)|<think>([\s\S]*?)(<\/think>|$)/g;
    let last = 0, mt;
    while ((mt = re.exec(text))) {
      const before = text.slice(last, mt.index).trim();
      if (before) parts.push({ kind: "text", text: before });
      if (mt[4] !== undefined) {
        if (mt[4].trim()) parts.push({ kind: "think", text: mt[4].trim() });
      } else {
        parts.push({ kind: "code", lang: mt[1] || "text", text: mt[2].replace(/\n$/, "") });
      }
      last = re.lastIndex;
      if (mt.index === re.lastIndex) re.lastIndex++; // safety on empty match
    }
    const tail = text.slice(last).trim();
    if (tail) parts.push({ kind: "text", text: tail });
    return parts;
  }

  // History resent to the model must not include think blocks: reasoning
  // models expect prior thinking stripped, and it balloons context otherwise.
  function stripThink(s) {
    return (s || "").replace(/<think>[\s\S]*?(<\/think>|$)/g, "").trim();
  }

  // Capabilities published by the server for the selected model. The fallback
  // is deliberately conservative-but-working: assume tools are fine, assume no
  // effort dial, assume prior thinking should be stripped.
  const CAPS_FALLBACK = { tools: true, effort: [], ctk: {}, strip_reasoning: true,
                          ctx: 131072 };
  function capsFor(id) {
    const c = (state.caps && state.caps[id]) || CAPS_FALLBACK;
    // The manifest says what the model can do; the engine may be serving
    // less (measured: DeepSeek-V4 vision at 262k under a 1M manifest). Its
    // overflow error names the real window, and that figure wins.
    const learned = state.ctxLearned[id];
    return learned ? Object.assign({}, c, { ctx: learned }) : c;
  }

  // The server forwards upstream errors as {"error": text}. Dig the sentence
  // out of that (and out of any envelope the proxy chain left inside it);
  // hand back what we were given if it is not JSON at all.
  function upstreamText(raw) {
    let s = String(raw || "");
    for (let i = 0; i < 3; i++) {
      let o;
      try { o = JSON.parse(s); } catch (e) { break; }
      if (!o || typeof o !== "object") break;
      let e = "error" in o ? o.error : ("message" in o ? o.message : o.detail);
      if (e && typeof e === "object") e = e.message;
      if (typeof e !== "string") break;
      s = e;
    }
    return s;
  }

  // vLLM's refusal of prompt + max_tokens > window names the window and a
  // prompt size, in one of two phrasings. The newer one says "at least N"
  // because its tokenizer stops at N = window - max_tokens + 1: a floor, not
  // the prompt's length. `bound` says which kind of number `prompt` is.
  // llama.cpp refuses the prompt alone and names both numbers.
  function parseCtxError(text) {
    let m = /^\s*request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)/.exec(text);
    if (m && +m[1] > +m[2] && +m[2] >= 1024) return { win: +m[2], prompt: +m[1], bound: false };
    const win = /maximum context length is (\d+)/.exec(text);
    if (!win) return null;
    m = /prompt contains (at least )?(\d+) input tokens/.exec(text);
    if (m) return { win: +win[1], prompt: +m[2], bound: !!m[1] };
    m = /\((\d+) in the messages/.exec(text);
    return m ? { win: +win[1], prompt: +m[1], bound: false } : null;
  }

  // How many tokens is this prompt? Chars ÷ 3.2 is a guess good to a few
  // percent, and at 200k tokens a few percent is thousands of tokens — more
  // than the output budget can absorb near the edge of the window. So the
  // engine's own count of the last prompt it saw (usage.prompt_tokens, kept
  // in state.calib with the chars that produced it) calibrates the ratio for
  // this model and conversation. `margin` is what to leave unspent: 1% when
  // calibrated plus a quarter of whatever is new since the measured prompt
  // (a fresh paste of code tokenizes unlike the prose before it), 2% when
  // guessing. Tool definitions ride along on every request, so they count.
  // Image parts are base64 blobs; the engine bills them as a few hundred to a
  // couple of thousand tokens, not one per three characters.
  function promptShape(msgs) {
    return msgs.map((m) => {
      if (!Array.isArray(m.content)) return m;
      return Object.assign({}, m, { content: m.content.map((p) =>
        p && p.type === "image_url" ? { type: "image", placeholder: "x".repeat(4000) } : p) });
    });
  }
  function estimatePrompt(msgs, tools, model) {
    const chars = JSON.stringify({ m: promptShape(msgs), t: tools || null }).length;
    const k = state.calib;
    const cal = !!(k && k.model === model && k.tokens > 1000 && k.chars > 4000);
    const ratio = cal ? Math.min(6, Math.max(2, k.chars / k.tokens)) : 3.2;
    const tokens = Math.ceil(chars / ratio);
    const fresh = cal ? Math.max(0, chars - k.chars) : 0;
    const margin = 256 + Math.ceil(tokens * (cal ? 0.01 : 0.02)) +
                   Math.ceil(fresh / ratio * 0.25);
    return { tokens, margin, calibrated: cal };
  }

  function copyBtn(getText) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "copy-btn";
    b.textContent = "copy";
    b.setAttribute("aria-label", "Copy to clipboard");
    b.onclick = (ev) => {
      // lives inside a <summary>: a plain click must copy, not toggle
      ev.preventDefault(); ev.stopPropagation();
      const done = () => {
        b.textContent = "copied"; b.classList.add("did");
        setTimeout(() => { b.textContent = "copy"; b.classList.remove("did"); }, 1200);
      };
      const txt = getText();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done, done);
      } else {
        const t = document.createElement("textarea");
        t.value = txt; document.body.appendChild(t); t.select();
        try { document.execCommand("copy"); } catch (e) {}
        t.remove(); done();
      }
    };
    return b;
  }

  function thinkLabel(m, text) {
    return (m.effort != null ? "Reasoning · " + effortLabel(m.effort) : "Reasoning") +
      " · " + (text.length > 1000 ? (text.length / 1000).toFixed(1) + "k" : text.length) + " chars";
  }

  function buildThink(m, text) {
    // A <details>, because thinking is context, not content: open while the
    // turn streams (watching the model work is the point), auto-collapsed on
    // completion, and the reader's own toggle is remembered on the message so
    // streaming rebuilds don't fight them.
    const d = document.createElement("details");
    d.className = "part-think";
    d.dataset.partKind = "think";
    d.open = !!m.thinkOpen;
    d._copyText = text;
    const sum = document.createElement("summary");
    const lab = document.createElement("span");
    lab.className = "label";
    // provenance is stamped on the message at send time — the label must
    // not follow the slider after the fact
    lab.textContent = thinkLabel(m, text);
    sum.appendChild(lab);
    sum.appendChild(copyBtn(() => d._copyText));
    const body = document.createElement("div");
    body.className = "body";
    body.textContent = text;
    d.appendChild(sum); d.appendChild(body);
    d.addEventListener("toggle", () => { d._userToggled = true; m.thinkOpen = d.open; });
    return d;
  }

  function buildCodePart(m, p) {
    const d = document.createElement("div");
    d.className = "part-code";
    d.dataset.partKind = "code";
    d.dataset.codeLang = p.lang;
    d._rawText = p.text;
    const h = document.createElement("div");
    h.className = "head";
    const lang = document.createElement("span");
    lang.textContent = p.lang;
    const right = document.createElement("span");
    right.className = "head-right";
    const model = document.createElement("span");
    model.className = "code-model";
    model.textContent = m.model || "";
    right.appendChild(model);
    right.appendChild(copyBtn(() => d._rawText));
    h.appendChild(lang); h.appendChild(right);
    const pre = document.createElement("pre");
    pre.textContent = p.text;
    d.appendChild(h); d.appendChild(pre);
    return d;
  }

  function buildTextPart(text) {
    const d = document.createElement("div");
    d.className = "part-text";
    d.dataset.partKind = "text";
    d._rawText = text;
    d.appendChild(chatMarkdownDom(text));
    return d;
  }

  // The turn being written now, its question and its answer: until it has
  // ended they take no rating, test, retry, fork or edit (a click then would
  // save half an answer over the chat the server is still writing).
  function inFlight(m) {
    return state.streaming && state.messages.indexOf(m) >= Math.max(0, state.messages.length - 2);
  }

  function syncBotMessage(bot, m) {
    const toolsBox = bot._toolsBox, partsBox = bot._partsBox, tailBox = bot._tailBox;
    // 1. Tool activity drawer — preserve user toggle and expanded <pre> rows
    const toolsSig = (m.toolUse && m.toolUse.length)
      ? JSON.stringify(m.toolUse.map((t) => [t.name, t.args, t.result, !!t.error]))
      : "";
    if (bot._toolsSig !== toolsSig) {
      bot._toolsSig = toolsSig;
      const prevDet = toolsBox.querySelector("details.msg-activity");
      const prevOpen = prevDet ? prevDet.open : null;
      const prevToggled = !!(prevDet && prevDet._userToggled);
      const openRows = new Set();
      toolsBox.querySelectorAll("pre[data-row-idx]").forEach((p) => {
        if (!p.hidden) openRows.add(+p.dataset.rowIdx);
      });
      toolsBox.textContent = "";
      if (m.toolUse && m.toolUse.length) {
        const d = document.createElement("details"); d.className = "msg-activity";
        const running = m.toolUse.some((t) => t.result === "running\u2026");
        const errs = m.toolUse.filter((t) => t.error).length;
        d.open = prevToggled ? !!prevOpen : (running || !!prevOpen);
        d._userToggled = prevToggled;
        d.addEventListener("toggle", () => { d._userToggled = true; });
        const sum = document.createElement("summary");
        const sn = document.createElement("span"); sn.className = "n";
        sn.textContent = m.toolUse.length + (m.toolUse.length === 1 ? " tool call" : " tool calls");
        const sw = document.createElement("span"); sw.className = "what";
        const names = [...new Set(m.toolUse.map((t) => t.name.replace(/^[^_]+__/, "")))];
        sw.textContent = (running ? "running \u00b7 " : "") + names.slice(0, 4).join(", ") + (names.length > 4 ? " +" + (names.length - 4) : "") + (errs ? " \u00b7 " + errs + " failed" : "");
        sum.append(sn, sw);
        d.appendChild(sum);
        m.toolUse.forEach((t, idx) => {
          const r = document.createElement("div"); r.className = "row";
          const tn = document.createElement("span"); tn.className = "tn mono"; tn.textContent = t.name;
          const ta = document.createElement("span"); ta.className = "ta mono"; ta.textContent = oneLine(t.args, 140);
          const ts = document.createElement("span"); ts.className = "ts" + (t.error ? " err" : "");
          ts.textContent = t.result === "running\u2026" ? "running\u2026" : (t.error ? "error" : "ok");
          const btn = document.createElement("button"); btn.className = "more"; btn.type = "button"; btn.textContent = "details";
          r.append(tn, ta, ts, btn);
          const pre = document.createElement("pre");
          pre.dataset.rowIdx = String(idx);
          pre.hidden = !openRows.has(idx);
          pre.textContent = "arguments\n" + prettyJson(t.args) + "\n\nresult\n" + String(t.result).slice(0, 6000);
          btn.onclick = () => { pre.hidden = !pre.hidden; };
          d.appendChild(r); d.appendChild(pre);
        });
        toolsBox.appendChild(d);
      }
    }
    // 2. Streaming content parts — patch in place so completed blocks & selection survive
    const parts = parseParts(m);
    while (partsBox.children.length > parts.length) partsBox.lastElementChild.remove();
    for (let i = 0; i < parts.length; i++) {
      const p = parts[i];
      const cur = partsBox.children[i] || null;
      if (p.kind === "think") {
        if (cur && cur.dataset.partKind === "think") {
          if (cur._copyText !== p.text) {
            cur._copyText = p.text;
            cur.querySelector(".label").textContent = thinkLabel(m, p.text);
            cur.querySelector(".body").textContent = p.text;
          }
          if (!cur._userToggled && cur.open !== !!m.thinkOpen) cur.open = !!m.thinkOpen;
        } else {
          const next = buildThink(m, p.text);
          if (cur) partsBox.replaceChild(next, cur); else partsBox.appendChild(next);
        }
      } else if (p.kind === "code") {
        if (cur && cur.dataset.partKind === "code" && cur.dataset.codeLang === p.lang) {
          if (cur._rawText !== p.text) {
            cur._rawText = p.text;
            cur.querySelector("pre").textContent = p.text;
          }
          const cm = cur.querySelector(".code-model");
          if (cm && cm.textContent !== (m.model || "")) cm.textContent = m.model || "";
        } else {
          const next = buildCodePart(m, p);
          if (cur) partsBox.replaceChild(next, cur); else partsBox.appendChild(next);
        }
      } else {
        if (cur && cur.dataset.partKind === "text") {
          if (cur._rawText !== p.text) {
            cur._rawText = p.text;
            cur.textContent = "";
            cur.appendChild(chatMarkdownDom(p.text));
          }
        } else {
          const next = buildTextPart(p.text);
          if (cur) partsBox.replaceChild(next, cur); else partsBox.appendChild(next);
        }
      }
    }
    // 3. Notice, error, live status, and provenance/rating meta
    const writing = inFlight(m);
    const tailSig = JSON.stringify([m.notice || "", m.error || "", m.status || null, m.meta || "", m.rating || 0, m.turn || "", !!(m.content || "").trim(), writing]);
    if (bot._tailSig !== tailSig) {
      bot._tailSig = tailSig;
      tailBox.textContent = "";
      if (m.notice) {
        const n = document.createElement("div");
        n.className = "msg-note";
        n.textContent = m.notice;
        tailBox.appendChild(n);
      }
      if (m.error) {
        const e = document.createElement("div");
        e.className = "msg-err";
        e.textContent = m.error;
        const fix = helpFor(m.error);
        if (fix) {
          const a = document.createElement("button"); a.type = "button"; a.className = "linky"; a.textContent = " How to fix \u2192";
          a.onclick = () => openHelp(fix);
          e.appendChild(a);
        }
        tailBox.appendChild(e);
      }
      if (m.status) {
        const s = document.createElement("div");
        s.className = "msg-status" + (m.status.slow ? " slow" : "");
        const dot = document.createElement("span"); dot.className = "dot";
        const stx = document.createElement("span"); stx.className = "txt"; stx.textContent = m.status.text;
        s.append(dot, stx);
        tailBox.appendChild(s);
      }
      if (m.meta || m.turn) {
        const mt = document.createElement("div");
        mt.className = "msg-meta mono";
        if (m.meta) {
          const txt = document.createElement("span");
          txt.textContent = m.meta;
          mt.appendChild(txt);
        }
        if ((m.content || "").trim()) {
          mt.appendChild(copyBtn(() => m.content || ""));
        }
        if (m.turn && !m._compareChild && !writing) {
          for (const [val, label] of [[1, "good"], [-1, "bad"]]) {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "rate-btn" + (val < 0 ? " bad" : "") + (m.rating === val ? " did" : "");
            b.textContent = label;
            b.title = val > 0 ? "Mark this answer as good" : "Mark this answer as bad";
            b.onclick = () => rate(m, m.rating === val ? 0 : val);
            mt.appendChild(b);
          }
          if ((m.content || "").trim()) {
            const t = document.createElement("button");
            t.type = "button"; t.className = "rate-btn save-test"; t.textContent = "test";
            t.title = "Save this question and answer as a test, to measure other models with";
            t.onclick = () => saveAsTest(m);
            mt.appendChild(t);
          }
          const rg = document.createElement("button");
          rg.type = "button"; rg.className = "rate-btn"; rg.textContent = "retry";
          rg.title = "Regenerate this answer (pick model or reasoning effort)";
          rg.onclick = () => regenerateTurnDialog(m);
          mt.appendChild(rg);
          const fk = document.createElement("button");
          fk.type = "button"; fk.className = "rate-btn"; fk.textContent = "fork";
          fk.title = "Fork a new chat starting from this point";
          fk.onclick = () => forkFromMessage(m);
          mt.appendChild(fk);
        }
        tailBox.appendChild(mt);
      }
    }
  }

  function buildMessageNode(m) {
    const wrap = document.createElement("div");
    wrap.className = "msg";
    wrap._msgRef = m;
    if (m.kind === "summary-ack") {
      // the model sees this turn; the reader has the card above it
      wrap.hidden = true;
      return wrap;
    }
    if (m.kind === "summary") {
      const d = document.createElement("details");
      d.className = "msg-summary";
      const sum = document.createElement("summary");
      const lab = document.createElement("span");
      lab.className = "label";
      lab.textContent = "Compressed " + (m.count || 0) + " earlier messages into a summary";
      sum.appendChild(lab);
      if (m.archive) {
        const a = document.createElement("a");
        a.href = "#";
        a.textContent = "originals · " + m.archive + ".md";
        a.onclick = (ev) => { ev.preventDefault(); ev.stopPropagation(); previewArchive(m.archive); };
        sum.appendChild(a);
      }
      sum.appendChild(copyBtn(() => m.content));
      const body = document.createElement("div");
      body.className = "body";
      body.textContent = m.content;
      d.appendChild(sum); d.appendChild(body);
      wrap.appendChild(d);
      return wrap;
    }
    if (m.role === "user") {
      const u = document.createElement("div");
      u.className = "msg-user";
      u.style.flexDirection = "column"; u.style.alignItems = "flex-end";
      if (m.attachments && m.attachments.length) {
        const row = document.createElement("div"); row.className = "msg-attach";
        for (const a of m.attachments) {
          if (a.kind === "image" && (a.url || a.dataURL)) {
            const img = document.createElement("img"); img.src = a.url || a.dataURL; img.alt = a.name; img.title = a.name;
            img.onclick = () => previewImage(a.url || a.dataURL, a.name); img.style.cursor = "zoom-in";
            row.appendChild(img);
          } else {
            const f = document.createElement(a.url ? "a" : "span"); f.className = "f";
            if (a.url) { f.href = "#"; f.onclick = (ev) => { ev.preventDefault(); downloadApi(a.url, a.name); }; }
            f.textContent = "\ud83d\udcc4 " + a.name + (a.size ? " \u00b7 " + fmtBytes(a.size) : "");
            row.appendChild(f);
          }
        }
        u.appendChild(row);
      }
      if ((m.content || "").trim()) {
        const b = document.createElement("div");
        b.textContent = m.content;
        u.appendChild(b);
      }
      const uacts = document.createElement("div");
      uacts.className = "user-acts mono";
      if ((m.content || "").trim()) uacts.appendChild(copyBtn(() => m.content || ""));
      const ed = document.createElement("button");
      ed.type = "button"; ed.className = "rate-btn"; ed.textContent = "edit";
      ed.title = "Edit this message and resend from here";
      ed.onclick = () => editUserMessage(u, m);
      const fk = document.createElement("button");
      fk.type = "button"; fk.className = "rate-btn"; fk.textContent = "fork";
      fk.title = "Fork chat up to here";
      fk.onclick = () => forkFromMessage(m);
      if (!inFlight(m)) uacts.append(ed, fk);
      u.appendChild(uacts);
      wrap.appendChild(u);
      return wrap;
    }
    if (m.kind === "compare" && Array.isArray(m.sides)) {
      wrap.classList.add("msg-compare-wrap");
      const grid = document.createElement("div");
      grid.className = "msg-compare";
      m.sides.forEach((side, sidx) => {
        side._compareChild = true;
        const col = document.createElement("div");
        col.className = "compare-col";
        const head = document.createElement("div");
        head.className = "compare-head mono";
        const mb = document.createElement("b");
        mb.textContent = side.model || ("Model " + (sidx + 1));
        const keep = document.createElement("button");
        keep.type = "button"; keep.className = "ghost-btn"; keep.style.padding = "2px 8px"; keep.style.fontSize = "11px";
        keep.textContent = "Keep this answer";
        keep.disabled = !!state.streaming;
        keep.onclick = () => keepCompareSide(m, sidx);
        head.append(mb, keep);
        const bot = document.createElement("div");
        bot.className = "msg-bot";
        bot._toolsBox = document.createElement("div"); bot._toolsBox.className = "bot-tools";
        bot._partsBox = document.createElement("div"); bot._partsBox.className = "bot-parts";
        bot._tailBox = document.createElement("div"); bot._tailBox.className = "bot-tail";
        bot.append(bot._toolsBox, bot._partsBox, bot._tailBox);
        syncBotMessage(bot, side);
        col.append(head, bot);
        grid.appendChild(col);
      });
      wrap.appendChild(grid);
      return wrap;
    }
    const bot = document.createElement("div");
    bot.className = "msg-bot";
    bot._toolsBox = document.createElement("div"); bot._toolsBox.className = "bot-tools";
    bot._partsBox = document.createElement("div"); bot._partsBox.className = "bot-parts";
    bot._tailBox = document.createElement("div"); bot._tailBox.className = "bot-tail";
    bot.append(bot._toolsBox, bot._partsBox, bot._tailBox);
    syncBotMessage(bot, m);
    wrap.appendChild(bot);
    return wrap;
  }

  function rate(m, val) {
    m.rating = val;
    fetch("/api/rate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session: state.session, turn: m.turn, traces: m.traces || [],
                             model: m.model, rating: val }),
    }).catch(() => {});
    renderMessages();
    saveSession();
  }

  function atBottom(el) {
    return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  // lastOnly: during streaming, rebuild just the in-flight message — a full
  // transcript rebuild per frame is O(n²) in stream length and janks long
  // replies. Scroll pins only if the user is already at the bottom.
  function renderMessages(lastOnly) {
    const box = $("msgs");
    const tr = $("transcript");
    const pin = atBottom(tr);
    const empty = state.messages.length === 0;
    $("empty-state").style.display = empty ? "flex" : "none";
    box.hidden = empty || state.chatView !== "chat";
    $("chat-tabs").hidden = empty;
    updateChatTabs();
    if (state.chatView === "activity") renderActivityView();
    if (state.chatView === "files") renderFilesView();
    if (lastOnly && box.lastElementChild && state.messages.length &&
        box.childElementCount === state.messages.length) {
      const lastMsg = state.messages[state.messages.length - 1];
      if (lastMsg.kind === "compare" && box.lastElementChild._msgRef === lastMsg) {
        const bots = box.lastElementChild.querySelectorAll(".compare-col > .msg-bot");
        if (bots.length === (lastMsg.sides || []).length) {
          lastMsg.sides.forEach((s, idx) => syncBotMessage(bots[idx], s));
          box.lastElementChild.querySelectorAll(".compare-head button").forEach((b) => { b.disabled = !!state.streaming; });
        } else {
          box.replaceChild(buildMessageNode(lastMsg), box.lastElementChild);
        }
      } else {
        const botNode = box.lastElementChild.querySelector(":scope > .msg-bot");
        if (botNode && botNode._partsBox && box.lastElementChild._msgRef === lastMsg) {
          syncBotMessage(botNode, lastMsg);
        } else {
          box.replaceChild(buildMessageNode(lastMsg), box.lastElementChild);
        }
      }
    } else {
      box.textContent = "";
      for (const m of state.messages) box.appendChild(buildMessageNode(m));
    }
    if (pin) tr.scrollTop = tr.scrollHeight;
  }

  /* ---------------- chat ---------------- */
  // A model id may carry a pin ("id@gateway") when two gateways serve it.
  function modelInfo(id) { return (state.modelInfo || {})[id] || {}; }
  function baseId(id) { return modelInfo(id).base_id || id; }
  function gatewayOf(id) { return modelInfo(id).gateway || ""; }
  function gatewayUrl(id) { return ((state.cfg && state.cfg.gateway_urls) || {})[gatewayOf(id)] || ""; }
  function servingLine(txt) {
    maxLabel();   // the Auto hint names the selected model's window
    const haveGw = !!((state.cfg && state.cfg.gateways) || []).length;
    let base = state.model ? `${baseId(state.model)} · ${gatewayOf(state.model) || "?"}`
      : (haveGw ? "no models reachable — see Gateways" : "no engine connected — Find engines on the Gateways screen");
    if ($("code-endpoint")) $("code-endpoint").textContent = gatewayUrl(state.model) || "";
    if (!txt && state.ctxUsed) {
      // denominator from the manifest — a hardcoded window is wrong the
      // moment the served model changes (262k Inkling vs 1M DeepSeek)
      const win = capsFor(state.model).ctx || 131072;
      const fmt = (v) => v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : Math.round(v / 1000) + "k";
      const pct = Math.round(state.ctxUsed / win * 100);
      base += ` · ctx ${fmt(state.ctxUsed)} / ${fmt(win)} (${pct}%)`;
    }
    const st = !txt && startingLine();
    if (st) base = state.model ? base + " · " + st : st;
    $("serving-line").textContent = txt || base;
  }
  // What a rack is loading, or could not: a big model takes minutes, and an empty list says nothing.
  function startingName(s) { return s.gateway_name || s.served_name || s.recipe || "a model"; }
  function startingNote(s) {
    if (s.state === "loading") {
      const min = Math.max(0, Math.round((Date.now() / 1000 - (s.started_at || Date.now() / 1000)) / 60));
      return "loading, " + (min ? min + " min so far" : "just started");
    }
    return s.state === "failed" ? "did not start" : "stopped while loading";
  }
  function startingLine() {
    const list = state.starting || [];
    if (!list.length) return "";
    return list.map((s) => startingName(s) + " on " + (s.node || "?") + ": " + startingNote(s) +
                           (s.error ? " (" + s.error + ")" : "")).join(" · ");
  }
  function refreshStarting() {
    for (const o of $("model-select").options) {
      const s = (state.starting || [])[o.dataset.starting];
      if (s) o.textContent = startingName(s) + "  \u00b7  " + (s.node || "?") + "  (" + startingNote(s) + ")";
    }
    servingLine();
  }
  setInterval(() => { if ((state.starting || []).some((s) => s.state === "loading")) refreshStarting(); }, 30000);

  // One upstream turn. Returns {toolCalls, usage, finishReason} so the caller
  // can decide whether to run tools and go around again.
  async function streamTurn(msgs, bot, body0) {
    const t0 = performance.now();
    let tFirst = null, tLast = null, usage = null, chunks = 0, finishReason = null;
    const calls = [];      // accumulated by index: {id, name, args}
    const ctl = new AbortController();
    state.abort = ctl;
    let raf = 0;
    const queue = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderMessages(true); }); };

    // A heartbeat, not a spinner. It reports which phase the turn is actually
    // in and how long it has been there, so "the model is thinking" and "the
    // connection died" stop looking the same. Driven by a timer because the
    // interesting case is precisely when no data is arriving.
    let phase = "connect", shown = "", lastKind = "text", toolChars = 0, toolName = "";
    // When the wire goes quiet, ask the engine itself. Some tool parsers
    // (measured: deepseek_v4 — 64s of silence, then a whole file in 15
    // bursts) buffer the call server-side while the GPU streams into a
    // buffer. A dead stream and a busy-but-buffered one look identical from
    // here; the engine's own tok/s, read by the rack monitors, is what tells them apart.
    let eng = null, engTick = 0;
    const pollEngine = () => {
      fetch("/api/engine").then((r) => r.json()).then((d) => {
        if (d && d.ok) eng = d;
      }).catch(() => {});
    };
    const beat = setInterval(() => {
      const el = (performance.now() - t0) / 1000;
      let text, slow = false;
      if (phase === "connect") {
        text = "connecting to " + (bot.model || "model") + "…";
        slow = el > 15;
      } else if (tFirst === null) {
        // prefill: no deltas by definition. Long prompts legitimately sit
        // here — at a 1M window, for minutes — so past 20s ask the engine
        // for its prompt-processing rate instead of assuming the worst.
        text = "prefilling · " + el.toFixed(1) + "s";
        if (el > 20 && engTick++ % 4 === 0) pollEngine();
        if (eng && eng.prompt_rate > 50) {
          text += " · engine chewing " + Math.round(eng.prompt_rate).toLocaleString() + " tok/s of prompt";
        } else if (el > STALL_PREFILL) {
          slow = true; text += " — no first token yet; Stop to cancel";
        }
      } else {
        const gap = (performance.now() - tLast) / 1000;
        if (gap >= STALL_STREAM) {
          if (engTick++ % 4 === 0) pollEngine();   // every ~2s while quiet
          if (eng && eng.rate > 0.5) {
            text = "wire quiet " + gap.toFixed(0) + "s · engine generating " +
                   eng.rate.toFixed(0) + " tok/s — output is buffered upstream" +
                   " (usually a tool call being assembled)";
            slow = gap > 180;
          } else if (eng && eng.rate <= 0.5 && eng.running === 0) {
            slow = true;
            text = "no tokens for " + gap.toFixed(0) +
                   "s — nothing running on the engine. Stop and retry.";
          } else {
            slow = true;
            text = "no tokens for " + gap.toFixed(0) + "s — stream may have stalled";
          }
        } else {
          eng = null; engTick = 0;   // wire is live again; stale samples lie
          if (lastKind === "tool") {
            // args stream invisibly — narrate the work or it looks like a hang
            text = "writing a tool call" + (toolName ? " · " + toolName : "") +
                   " · " + toolChars.toLocaleString() + " chars of arguments";
          } else {
            text = "";   // visible tokens are their own feedback
          }
        }
      }
      if (text === shown) return;          // don't fight the rAF renderer
      shown = text;
      bot.status = text ? { text, slow } : null;
      renderMessages(true);
    }, 500);

    try {
    // Never request more output than the window has room for: vLLM rejects
    // prompt + max_tokens > ctx outright instead of trimming, so a big Max
    // tokens dial turns a long conversation into a 400. The window is the
    // manifest's figure until the engine corrects it (see capsFor); the
    // prompt is estimated — calibrated against the engine's own count of the
    // last prompt when there is one — and clamped per hop, since the prompt
    // grows every time a tool result lands.
    const mid = bot.model || state.model;
    let ctxWin = capsFor(mid).ctx || 131072;
    const est = estimatePrompt(msgs, body0.tools, mid);
    const room = ctxWin - est.tokens - est.margin;
    if (room < 256) {
      throw new Error("context is full: the prompt is ~" + est.tokens.toLocaleString() +
        " tokens of a " + ctxWin.toLocaleString() + "-token window. Type /compress to fold" +
        " older turns into a summary, or start a New chat.");
    }
    const body1 = Object.assign({}, body0, { messages: msgs });
    if (body1.max_tokens && body1.max_tokens > room) {
      body1.max_tokens = room;
      bot.notice = "Max tokens clamped to " + room.toLocaleString() + " for this hop — " +
        "the prompt already uses ~" + est.tokens.toLocaleString() + " of " +
        ctxWin.toLocaleString() + " context tokens.";
    }
    // Session, turn and purpose ride as headers so the server's trace log
    // can file this request without anything extra travelling upstream.
    const post = (b) => fetch("/api/chat", {
      method: "POST", headers: traceHeaders(bot), body: JSON.stringify(b), signal: ctl.signal,
    });
    let r = await post(body1);
    for (let attempt = 0; !r.ok; attempt++) {
      const err = upstreamText(await r.text()).slice(0, 800);
      const over = parseCtxError(err);
      if (over) {
        // Context overflow: the estimate lost to the real tokenizer, or the
        // manifest's window was wrong. The error names the engine's real
        // window — believe it, for the meter and every clamp from now on.
        if (over.win !== ctxWin) {
          state.ctxLearned[mid] = over.win;
          ctxWin = over.win;
          servingLine();
        }
        if (attempt >= 4) {
          throw new Error("still over the context window after 4 retries — type /compress" +
            " to fold older turns into a summary. Engine said: " + err.slice(0, 300));
        }
        // "at least N input tokens" is not the prompt's size. vLLM stops
        // tokenizing at window - max_tokens + 1 and reports THAT (renderers/
        // params.py, _token_len_check), so N is a floor and the real prompt
        // is N plus an unknown amount. Retrying at N + 64 is how this used to
        // fail by exactly one token, twice. Back off below the floor
        // geometrically instead: 0.5%, 2%, 8%, 32% of the window — each
        // refusal is cheap, the engine checks before it schedules. The older
        // phrasing gives an exact count and fits on the first go.
        // Capped at half of what the floor leaves, so a late retry cannot
        // talk itself into "full" while room remains.
        const left = over.win - over.prompt;
        const margin = over.bound
          ? Math.min(Math.ceil(over.win * 0.005 * Math.pow(4, attempt)), Math.floor(left / 2))
          : 64;
        const fit = left - margin;
        if (fit < 128) {
          throw new Error("context is full: the prompt is " + (over.bound ? "over " : "") +
            over.prompt.toLocaleString() + " tokens of a " + over.win.toLocaleString() +
            "-token window. Type /compress, or start a New chat.");
        }
        body1.max_tokens = Math.min(body1.max_tokens || fit, fit);
        bot.notice = "Max tokens clamped to " + fit.toLocaleString() + " — the prompt is " +
          (over.bound ? "over " : "") + over.prompt.toLocaleString() + " of " +
          over.win.toLocaleString() + " context tokens.";
        r = await post(body1);
        continue;
      }
      // A server started without --enable-auto-tool-choice rejects the whole
      // request. That is a served-with-the-wrong-flags problem, not a crash, so
      // say it in a sentence and answer without tools rather than dumping JSON.
      const noTools = body1.tools &&
        /enable-auto-tool-choice|tool-call-parser|tool choice/i.test(err);
      if (!noTools) throw new Error(err.slice(0, 400));
      delete body1.tools; delete body1.tool_choice;
      bot.notice = "This model is not served with tool support " +
        "(needs --enable-auto-tool-choice and --tool-call-parser). Answered without tools.";
      r = await post(body1);
    }
    phase = "stream";
    const tid = r.headers.get("X-BB-Trace");
    if (tid) bot.traces = (bot.traces || []).concat([tid]);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") continue;
        let obj;
        try { obj = JSON.parse(payload); } catch (e) { continue; }
        if (obj.error) throw new Error(obj.error);
        if (obj.usage) usage = obj.usage;
        const c0 = obj.choices && obj.choices[0];
        if (c0 && c0.finish_reason) finishReason = c0.finish_reason;
        const delta = c0 && c0.delta;
        if (!delta) continue;
        // tool calls stream in fragments keyed by index
        for (const tc of (delta.tool_calls || [])) {
          const i = tc.index || 0;
          calls[i] = calls[i] || { id: "", name: "", args: "" };
          if (tc.id) calls[i].id = tc.id;
          if (tc.function && tc.function.name) calls[i].name += tc.function.name;
          if (tc.function && tc.function.arguments) calls[i].args += tc.function.arguments;
        }
        if (delta.tool_calls && delta.tool_calls.length) {
          // Argument fragments ARE tokens — a model writing a whole file into
          // a tool call streams here for minutes with zero visible content.
          // Without this the heartbeat reads that as a stall and says so.
          const now = performance.now();
          if (tFirst === null) tFirst = now;
          tLast = now;
          lastKind = "tool";
          toolChars = calls.reduce((n, c) => n + (c ? c.args.length : 0), 0);
          toolName = (calls[calls.length - 1] || {}).name || toolName;
        }
        const got = (delta.content || "") + (delta.reasoning_content || "") + (delta.reasoning || "");
        if (got) {
          const now = performance.now();
          if (tFirst === null) tFirst = now;
          tLast = now; chunks++; lastKind = "text";
          if (delta.reasoning_content) bot.reasoning += delta.reasoning_content;
          if (delta.reasoning) bot.reasoning += delta.reasoning;
          if (delta.content) bot.content += delta.content;
          queue();
        }
      }
    }
    // A call whose arguments don't parse is a stream that died mid-call (or a
    // model that hit the token ceiling mid-JSON). Executing it is wrong and
    // recording it poisons the session — the server json-parses arguments
    // while rendering the prompt, so one unterminated string 400s every
    // subsequent request. Quarantine instead of trusting.
    const okCalls = [], brokenCalls = [];
    for (const c of calls.filter(Boolean)) {
      try { JSON.parse(c.args || "{}"); okCalls.push(c); }
      catch (err) { brokenCalls.push(c); }
    }
    // The engine counted this prompt; that count calibrates the next
    // estimate (see estimatePrompt).
    if (usage && usage.prompt_tokens > 0) {
      state.calib = { model: bot.model || state.model, tokens: usage.prompt_tokens,
                      chars: JSON.stringify({ m: msgs, t: body0.tools || null }).length };
    }
    return { calls: okCalls, brokenCalls, usage, finishReason, chunks,
             ttft: tFirst ? (tFirst - t0) / 1000 : null,
             span: (tFirst && tLast && tLast > tFirst) ? (tLast - tFirst) / 1000 : null };
    } finally {
      // must clear on every exit — success, upstream error, or user Stop —
      // or a dead heartbeat keeps repainting a finished message
      clearInterval(beat);
      bot.status = null;
    }
  }

  // The transcript, rendered the way the upstream wants it: system prompt
  // first, prior thinking stripped or carried per the manifest, broken tool
  // calls scrubbed. One builder, because compression sends history too.
  // Attached skills become part of the system prompt, ahead of the user's own
  // system text. The trace log captures the whole prompt, so a skilled turn is
  // recorded exactly as the model saw it.
  function effectiveSystem() {
    // the server's order (runner.system_prompt): skills, then the project's
    // instructions, then this chat's own system prompt
    const parts = [];
    for (const name of state.activeSkills) {
      const body = state.skillBodies[name];
      if (body) parts.push("# Skill: " + name + "\n\n" + body);
    }
    const ps = projectSystem();
    if (ps) parts.push(ps);
    if (P.sys.trim()) parts.push(P.sys.trim());
    return parts.join("\n\n---\n\n");
  }

  function buildMsgs(list, caps, sys) {
    const msgs = [];
    const system = sys !== undefined ? sys : effectiveSystem();
    if (system) msgs.push({ role: "system", content: system });
    for (const m of list) {
      if (m.role === "bot") {
        if (m.kind === "compress") continue;   // a summary in flight, or one that failed
        // A tool turn is several hops: text + calls, results, text + calls,
        // results ... answer. Every hop is replayed, because a model that is
        // shown only its last hop re-does the other seven. Sessions saved
        // before hops were recorded carry one flattened hop instead.
        const hops = m.hops || (m.tool_calls
          ? [{ content: "", reasoning: m.reasoning || "", tool_calls: m.tool_calls, results: m.toolResults || [] }]
          : []);
        for (const h of hops) {
          // Scrub broken tool calls on EVERY rebuild, not just at record time:
          // a truncated call that slipped into a saved session would otherwise
          // 400 every request forever — the server json-parses arguments while
          // rendering the prompt, and history is resent whole each turn.
          const okCalls = (h.tool_calls || []).filter((tc) => {
            try { JSON.parse((tc.function && tc.function.arguments) || "{}"); return true; }
            catch (err) { return false; }
          });
          const text = caps.strip_reasoning ? stripThink(h.content || "") : (h.content || "");
          if (!okCalls.length) {
            if (text) msgs.push({ role: "assistant", content: text });
            continue;
          }
          const e = { role: "assistant", content: text, tool_calls: okCalls };
          // Most reasoning models want prior thinking dropped. DeepSeek-V4 is
          // the exception once tools are in play: it 400s when
          // reasoning_content is missing from a tool exchange — so the thinking
          // that produced each call rides with it, and only there.
          if (!caps.strip_reasoning && h.reasoning) e.reasoning_content = h.reasoning;
          msgs.push(e);
          const okIds = new Set(okCalls.map((tc) => tc.id));
          for (const t of (h.results || [])) {
            if (okIds.has(t.id))
              msgs.push({ role: "tool", tool_call_id: t.id, content: t.content });
          }
        }
        const answer = caps.strip_reasoning ? stripThink(m.content) : m.content;
        if (answer) msgs.push({ role: "assistant", content: answer });
      } else {
        msgs.push({ role: "user", content: userContent(m) });
      }
    }
    return msgs;
  }

  // Attachments go to the model three ways: images as image parts (the
  // vision engine reads them), text-like files inline, everything else as
  // the path it was saved under — the filesystem and terminal tools can
  // open it from there.
  function userContent(m) {
    const atts = m.attachments || [];
    if (!atts.length) return m.content;
    const parts = [];
    let text = m.content || "";
    for (const a of atts) {
      if (a.kind === "image") {
        if (a.dataURL) parts.push({ type: "image_url", image_url: { url: a.dataURL } });
        else text += "\n\n[image attached: " + a.name + " — not available in this session; re-attach to show it to the model]";
      } else if (a.kind === "text" && a.text != null) {
        text += "\n\n--- attached file: " + a.name + (a.path ? " (saved at " + a.path + ")" : "") + " ---\n" + a.text + "\n--- end of " + a.name + " ---";
      } else {
        text += "\n\n[attached file: " + a.name + (a.size ? ", " + fmtBytes(a.size) : "") + (a.path ? ", saved at " + a.path + " — read it with the filesystem or terminal tools" : "") + "]";
      }
    }
    parts.unshift({ type: "text", text: text.trim() || "(see attachments)" });
    return parts;
  }
  function fmtBytes(n) { return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : n >= 1024 ? Math.round(n / 1024) + " KB" : n + " B"; }
  function oneLine(sv, n) { const t = String(sv || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n - 1) + "\u2026" : t; }
  function prettyJson(sv) { try { return JSON.stringify(JSON.parse(sv), null, 2); } catch (e) { return String(sv || ""); } }

  // Images are kept in sessions only as their saved URL; before a send they
  // are read back into base64 for the request.
  async function hydrateImages(list) {
    for (const m of list) {
      for (const a of (m.attachments || [])) {
        if (a.kind === "image" && !a.dataURL && a.url) {
          try {
            const blob = await (await fetch(a.url)).blob();
            a.dataURL = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(blob); });
          } catch (e) {}
        }
      }
    }
  }

  function traceHeaders(bot) {
    const h = { "Content-Type": "application/json" };
    if (state.session) h["X-BB-Session"] = state.session;
    if (state.project) h["X-BB-Project"] = state.project;
    h["X-BB-Access"] = state.access || "local";
    if (bot && bot.turn) h["X-BB-Turn"] = bot.turn;
    if (bot && bot.kind === "compress") h["X-BB-Purpose"] = "compress";
    return h;
  }

  function toolDefs(caps) {
    if (!caps.tools || !state.toolsOn || !state.tools.length) return null;
    if (!state.activeMcpPacks.length) return state.tools.map((t) => t.def);
    const keep = new Set(state.activeMcpPacks);
    return state.tools.filter((t) => {
      const srv = (t.name || "").split("__")[0];
      const isTerm = /(^|[\\/])mcp_terminal\.py$/.test(((state.mcpConfig[srv] || {}).args || [])[0] || "");
      return keep.has(srv) || isTerm;
    }).map((t) => t.def);
  }

  // Where the prompt has to stay for the chat to keep going: room under the
  // window for the Max tokens dial, and never past 80% of it regardless.
  // The answer's room is at most half the window, so a dial bigger than the model does not compress
  // every turn; Auto reserves none.
  function compressLimit(win) {
    const reserve = P.maxTok ? Math.min(P.maxTok, Math.floor(win / 2)) : 0;
    return Math.max(Math.floor(win * 0.3),
                    Math.min(Math.floor(win * 0.8), win - reserve - 4096));
  }

  // What send() refuses on: no model chosen and served, or pictures for a model
  // not marked as seeing them, which it asks about. Edit and Retry ask this
  // before they cut anything from the chat (resendFrom).
  async function canSend(atts, model) {
    if (!model) {
      servingLine("no model selected \u2014 pick or serve a model first");
      const ms = $("model-select");
      if (ms && !ms.disabled) ms.focus();
      return false;
    }
    if (atts.some((a) => a.kind === "image") && !capsFor(model).vision) {
      if (!(await askConfirm("The selected model is not marked as accepting images. Send anyway?", { okLabel: "Send anyway" }))) return false;
    }
    return true;
  }
  // resend: Edit or Retry is sending (resendFrom). It has asked what canSend
  // asks, and resend.run gets the id of the run the server starts for the turn.
  async function send(text, fromComposer, resend) {
    const atts = (state.attachments || []).slice();
    if ((!text || !text.trim()) && !atts.length) return;
    if (state.streaming) return;
    if (!resend && !(await canSend(atts, state.model))) return;
    text = (text || "").trim();
    if (fromComposer) { $("input").value = ""; autosizeInput(); }
    const at = /^@([a-z][a-z0-9-]{0,31})\s+([\s\S]+)$/.exec(text);
    if (at && (state.pa.list || []).some((x) => x.id === at[1])) {
      // an agent by name: it answers here, with its own memory, rules and models
      if (!state.session) state.session = "s-" + Date.now().toString(36);
      $("input").value = ""; autosizeInput();
      await askAgentInChat(at[1], at[2], text);
      return;
    }
    if (serverRunner() && state.compareOn && state.compareModel && state.compareModel !== state.model && !/^\/compress\b/i.test(text)) {
      await sendCompareViaServer(text, atts);
      return;
    }
    if (serverRunner()) { await sendViaServer(text, atts, resend); return; }
    await hydrateImages(state.messages);
    if (/^\/compress\b/i.test(text)) { await compress("manual"); return; }
    if (P.autoCompress) {
      // Fold older turns away BEFORE this one joins the transcript, so what
      // goes out fits with room to answer. A loop, because one round only
      // summarizes as much as fits in the summarizer's own window.
      for (let round = 0; round < 3; round++) {
        const c0 = capsFor(state.model);
        const probe = buildMsgs(state.messages.concat([{ role: "user", content: text, attachments: atts }]), c0);
        const est = estimatePrompt(probe, toolDefs(c0), state.model);
        if (est.tokens <= compressLimit(c0.ctx || 131072)) break;
        const did = await compress("auto", est.tokens);
        if (did === "aborted") { $("input").value = text; return; }
        if (!did) break;
      }
    }
    if (!state.session) state.session = "s-" + Date.now().toString(36);
    const user = { role: "user", content: text, attachments: atts };
    state.attachments = []; renderAttachChips();
    autosizeInput();
    // model + effort stamped now: the transcript renders provenance, not
    // whatever the controls happen to say later
    const bot = { role: "bot", content: "", reasoning: "", meta: "",
                  model: state.model, effort: ABSTRACT_EFFORT[P.effort], turn: newTurnId(),
                  skills: state.activeSkills.slice(),
                  thinkOpen: true };   // watch it stream; collapsed on completion
    state.messages.push(user, bot);
    state.streaming = true;
    $("send-btn").classList.add("stop");
    renderMessages();

    const caps = capsFor(state.model);
    const msgs = buildMsgs(state.messages.slice(0, -1), caps);

    const body = {
      model: state.model,
      temperature: P.temp, top_p: P.topP,
      top_k: P.topK, repetition_penalty: P.rep,
    };
    if (P.maxTok) body.max_tokens = P.maxTok;
    if (P.seed) body.seed = P.seed;
    if (P.json) body.response_format = { type: "json_object" };
    if (P.stops.trim()) body.stop = P.stops.split(",").map((s) => s.trim()).filter(Boolean);
    // Only send an effort the model actually accepts. DeepSeek's encoder
    // asserts on the value, so "low" is a 500, not a no-op.
    const eff = effortFor(ABSTRACT_EFFORT[P.effort], caps);
    if (eff) body.reasoning_effort = eff;
    // Thinking is off by default on vLLM's DeepSeek-V4 path and must be asked
    // for; other models ignore an empty object.
    if (caps.ctk && Object.keys(caps.ctk).length) body.chat_template_kwargs = caps.ctk;
    applyThinkingSwitch(body, caps, ABSTRACT_EFFORT[P.effort]);
    if (caps.min_max_tokens && body.max_tokens && body.max_tokens < caps.min_max_tokens) body.max_tokens = caps.min_max_tokens;
    const tools = toolDefs(caps);
    if (tools) { body.tools = tools; body.tool_choice = "auto"; }

    let usage = null, finishReason = null, ttft = null, span = null, chunks = 0;
    let totToks = 0, totRToks = 0;   // summed across hops — last-hop usage alone lies
    // The Stop button is the real brake. The hop ceiling (panel: Tool hops)
    // is for a runaway model nobody is watching — and a model that repeats
    // the identical call is stopped well before it.
    const maxHops = Math.max(1, P.maxHops | 0);
    let lastSig = "", repeats = 0;
    try {
      for (let hop = 0; hop < maxHops; hop++) {
        const rLen = bot.reasoning.length;
        const r = await streamTurn(msgs, bot, body);
        usage = r.usage || usage;
        if (r.usage) {
          totToks += r.usage.completion_tokens || 0;
          totRToks += (r.usage.completion_tokens_details || {}).reasoning_tokens || 0;
        }
        finishReason = r.finishReason;
        chunks += r.chunks;
        if (ttft === null) ttft = r.ttft;
        if (r.span) span = (span || 0) + r.span;
        if (r.brokenCalls && r.brokenCalls.length) {
          const b = r.brokenCalls[0];
          bot.notice = "Dropped a truncated tool call — " + (b.name || "unnamed") + " arrived with " +
            (b.args || "").length.toLocaleString() + " chars of arguments and no closing brace. " +
            (r.finishReason === "length"
              ? "It hit the Max tokens ceiling: raise Max tokens and ask again."
              : "The stream was cut mid-call: just ask again.");
        }
        if (!r.calls.length) break;

        const sig = r.calls.map((c) => c.name + ":" + (c.args || "")).join("\n");
        repeats = sig === lastSig ? repeats + 1 : 0;
        lastSig = sig;

        // Record the hop on the message — text, calls, then results as they
        // land. Later turns and the archive rebuild the exchange from here.
        const hopRec = {
          content: bot.content || "",
          tool_calls: r.calls.map((c) => ({
            id: c.id, type: "function",
            function: { name: c.name, arguments: c.args || "{}" },
          })),
          results: [],
        };
        // DeepSeek's rule: the thinking that produced a tool call must ride
        // along on the next hop of THIS exchange. Most models must never see
        // prior thinking again — the manifest decides.
        if (!capsFor(state.model).strip_reasoning && bot.reasoning.length > rLen)
          hopRec.reasoning = bot.reasoning.slice(rLen);
        bot.hops = (bot.hops || []).concat([hopRec]);
        const hopMsg = { role: "assistant", content: hopRec.content, tool_calls: hopRec.tool_calls };
        if (hopRec.reasoning) hopMsg.reasoning_content = hopRec.reasoning;
        msgs.push(hopMsg);
        for (const c of r.calls) {
          let args = {};
          try { args = JSON.parse(c.args || "{}"); } catch (e) {}
          bot.toolUse = (bot.toolUse || []).concat([{ name: c.name, args: c.args || "{}", result: "running…", error: false }]);
          renderMessages(true);
          let out = { content: "tool call failed", isError: true };
          try {
            out = await (await fetch("/api/tool-call", {
              method: "POST", headers: traceHeaders(bot),
              body: JSON.stringify({ name: c.name, arguments: args }),
            })).json();
          } catch (e) { out = { content: "the app could not reach the tool: " + e.message, isError: true }; }
          // the model gets 20k of it and the screen shows 20k: storing all of it
          // made one session 45 MB, re-sent and rewritten after every turn
          const full = String(out.content);
          bot.toolUse[bot.toolUse.length - 1].result = full.length > 65536
            ? full.slice(0, 65536) + "\n\u2026[stored copy truncated: " + full.length + " characters in total]" : full;
          bot.toolUse[bot.toolUse.length - 1].error = !!out.isError;
          const text = String(out.content).slice(0, 20000);
          hopRec.results.push({ id: c.id, content: text });
          msgs.push({ role: "tool", tool_call_id: c.id, content: text });
          renderMessages(true);
        }
        bot.content = "";   // the next hop writes the real answer
        if (repeats >= 2) {
          bot.notice = "Stopped: the model made the identical tool call three times in a row (" +
            r.calls[0].name + "). Tell it what to do differently, or send \"continue\".";
          break;
        }
        if (hop === maxHops - 1) {
          bot.notice = "Paused after " + maxHops + " tool hops. Send \"continue\" to keep going," +
            " or raise Tool hops in the panel.";
        }
      }
    } catch (e) {
      if (e.name !== "AbortError") bot.error = "upstream error: " + e.message;
    }

    const exact = totToks > 0;
    const toks = exact ? totToks : chunks;
    const approx = exact ? "" : "~";
    const decode = (span && toks > 1) ? (toks - 1) / span : null;
    const rtok = totRToks || (usage && usage.completion_tokens_details &&
                 usage.completion_tokens_details.reasoning_tokens);
    bot.meta = [
      bot.model,
      approx + toks + " tok" + (rtok ? " (" + rtok + " thinking)" : ""),
      decode ? approx + decode.toFixed(1) + " tok/s" : null,
      ttft !== null ? "ttft " + Math.round(ttft * 1000) + " ms" : null,
      (bot.toolUse || []).length ? bot.toolUse.length + " tool call" + (bot.toolUse.length > 1 ? "s" : "") : null,
      (bot.skills || []).length ? bot.skills.length + " skill" + (bot.skills.length > 1 ? "s" : "") + ": " + bot.skills.join(", ") : null,
      finishReason === "length"
        ? "\u26a0 stopped at Max tokens \u2014 thinking shares the budget; raise it in the panel"
        : null,
    ].filter(Boolean).join("  \u00b7  ");
    state.streaming = false;
    state.abort = null;
    // thinking is scaffolding: fold it away once the answer exists, and give
    // the reader back the toggle from here on
    if (bot.reasoning) bot.thinkOpen = false;
    if (usage && usage.prompt_tokens) {
      state.ctxUsed = (usage.prompt_tokens || 0) + (usage.completion_tokens || 0);
    }
    $("send-btn").classList.remove("stop");
    servingLine();
    renderMessages();
    saveSession();
    fetch("/api/usage-event", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: bot.model,
        prompt_tokens: usage && usage.prompt_tokens,
        completion_tokens: toks,
        ttft_s: ttft, decode_tok_s: decode,
        estimated: !exact,
      }),
    }).catch(() => {});
  }

  /* ---------------- the Playground on the server (features.server_runner) ---------------- */
  // The turn runs on the server (runner.py): this tab sends it, draws its
  // events, and reloads the session the server saved. Closing the tab does
  // not stop it; Stop does. A terminal's turn in the open session is drawn
  // the same way.
  // on unless turned off in Settings → Chats (0.8: the default; before, the browser ran turns)
  function serverRunner() { return ((state.cfg && state.cfg.features) || {}).server_runner !== false; }
  function stopTurn() {
    state.turnStopped = true;       // (Edit and Retry put the chat back when their turn is stopped)
    if (state.turnRun) {
      fetch("/api/runs/" + encodeURIComponent(state.turnRun) + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
    }
    if (state.compareRun) {
      fetch("/api/runs/" + encodeURIComponent(state.compareRun) + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
    }
    if (!state.turnRun && !state.compareRun && state.abort) state.abort.abort();
  }
  async function editUserMessage(uNode, m) {
    if (state.streaming) return;
    const idx = state.messages.indexOf(m);
    if (idx < 0 || uNode.querySelector("textarea")) return;
    const prevText = m.content || "";
    const ta = document.createElement("textarea");
    ta.className = "text-input";
    ta.rows = Math.min(8, Math.max(2, prevText.split("\n").length));
    ta.style.cssText = "width:min(560px,80vw);white-space:pre-wrap;line-height:1.5";
    ta.value = prevText;
    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:8px;justify-content:flex-end;margin-top:6px";
    const cancel = document.createElement("button");
    cancel.type = "button"; cancel.className = "ghost-btn"; cancel.textContent = "Cancel";
    const goBtn = document.createElement("button");
    goBtn.type = "button"; goBtn.className = "solid-btn"; goBtn.textContent = "Save & send";
    row.append(cancel, goBtn);
    uNode.textContent = "";
    uNode.append(ta, row);
    ta.focus();
    cancel.onclick = () => renderMessages();
    goBtn.onclick = async () => {
      const nextText = ta.value.trim();
      if (!nextText && !(m.attachments || []).length) return;
      await resendFrom(m, nextText);
    };
  }
  // How a run ended ("done", "error", "cancelled"), whenever that is and
  // wherever this page has gone by then; null when the server cannot be asked.
  function runEnded(rid) {
    return new Promise((resolve) => {
      const es = followRun(rid, (e) => { if (e.topic === "runs" && e.type === "finished") resolve((e.data || {}).state || "done"); }, async (why) => {
        if (why === "locked") { resolve(null); return; }
        // its stream broke. A run the server lists as ended has ended: one that was cut off by a restart
        // ("interrupted") has no last event to wait for.
        try {
          const me = ((await (await fetch("/api/runs?kind=chat&limit=50")).json()).runs || []).find((x) => x.id === rid);
          if (me && ["done", "error", "cancelled", "interrupted"].includes(me.state)) { es.close(); resolve(me.state); }
        } catch (e) {}
      });
    });
  }
  // Edit and Retry send a turn again from an earlier point. The chat must never
  // end up with less than it had unless a whole new answer took the place of
  // what was cut. So nothing is cut before send() would take the turn, a cut
  // that loses later messages is asked about, and the chat is kept aside: it
  // comes back when the cut cannot be saved, or when the new turn does not end
  // in an answer (the server refused it, the engine failed, it was stopped).
  async function resendFrom(m, text, model, apply) {
    if (state.streaming || state.messages.indexOf(m) < 0) return;
    const atts = (m.attachments || []).slice();
    if (!(await canSend(atts, model || state.model))) return;
    let end = state.messages.indexOf(m) + 1;
    while (end > 0 && end < state.messages.length && state.messages[end].role !== "user") end++;
    const later = end > 0 ? state.messages.length - end : 0;
    if (later && !(await askConfirm("Sending this again removes the " + plural(later, "message") + " that came after it in this chat.\n\n" +
                                    "Fork keeps them: cancel, fork the chat, and do this in the copy.",
                                    { danger: true, title: "Remove the later messages?", okLabel: "Remove and send" }))) return;
    const idx = state.messages.indexOf(m);
    if (idx < 0 || state.streaming) return;           // the chat changed while the questions were up
    const sid = state.session, before = state.messages;
    // the chat as the server has it, to put back whole (as this page has it, when the server's cannot be read)
    let whole = null;
    try { const res = await fetch("/api/sessions?id=" + encodeURIComponent(sid)); if (res.ok) whole = await res.json(); } catch (e) {}
    if (state.session !== sid || state.messages !== before || state.streaming) return;
    if (!whole) whole = saveSessionPayload();
    const putBack = async () => {
      let ok = false;
      try { ok = (await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(whole) })).ok; } catch (e) {}
      if (state.session === sid && !state.streaming) { state.messages = before; renderMessages(); }
      return ok;
    };
    state.messages = before.slice(0, idx);
    if (!(await saveSessionNow({ allowEmpty: true }))) {
      // the server still has the whole chat: a turn sent now would be answered on top of all of it
      state.messages = before;
      if ($("msgs").childElementCount !== before.length) renderMessages();     // (an open edit box keeps what was typed)
      try { await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(whole) }); } catch (e) {}
      showNotice("This chat could not be saved, so nothing was sent and nothing was removed.");
      return;
    }
    if (apply) apply();
    state.attachments = atts;
    renderMessages();
    const sent = { run: null };
    state.turnStopped = false;
    await send(text, false, sent);
    let why;
    if (sent.run) {
      // a turn the server ran: how its run ended and what it saved, wherever this page is by now. This is
      // after the run's own last save, so what is put back here stays.
      const how = await runEnded(sent.run);
      if (!how) return;
      let last = null;
      try {
        const res = await fetch("/api/sessions?id=" + encodeURIComponent(sid));
        if (res.ok) { const all = (await res.json()).messages || []; last = all[all.length - 1] || null; }
      } catch (e) {}
      if (how === "done" && last && last.role !== "user" && !last.error && (last.content || "").trim()) return;
      why = how === "cancelled" ? "it was stopped" : (last && last.role !== "user" && last.error) || "it gave no answer";
    } else {
      // (an agent's answer, @name, comes after send() has returned)
      while (state.streaming && state.session === sid) await new Promise((r) => setTimeout(r, 250));
      const last = state.session === sid ? state.messages[state.messages.length - 1] : null;
      const fresh = !!last && last.role !== "user" && !before.includes(last);
      if (fresh && !last.error && (last.content || "").trim() && !state.turnStopped) return;
      why = state.turnStopped ? "it was stopped" : (fresh && last.error) || "it gave no answer";
    }
    const saved = await putBack();
    showNotice("The new answer did not come (" + why + "), so " + (state.session === sid ? "this" : "that") + " chat is back as it was." +
               (saved ? "" : " Saving it back failed, though: the server did not take it."));
  }
  function regenerateTurnDialog(botMsg) {
    if (state.streaming) return;
    const bIdx = state.messages.indexOf(botMsg);
    if (bIdx < 0) return;
    let uIdx = bIdx - 1;
    while (uIdx >= 0 && state.messages[uIdx].role !== "user") uIdx--;
    if (uIdx < 0) return;
    const uMsg = state.messages[uIdx];
    const prev = document.getElementById("regen-dialog");
    if (prev) prev.remove();
    const wrap = document.createElement("div"); wrap.id = "regen-dialog"; wrap.className = "palette-wrap";
    const box = document.createElement("div"); box.className = "palette update-box"; box.style.maxWidth = "420px";
    const h = document.createElement("h2"); h.textContent = "Regenerate turn";
    const msel = document.createElement("select"); msel.className = "text-input";
    for (const id of state.models) {
      const o = document.createElement("option"); o.value = id; o.textContent = id; msel.appendChild(o);
    }
    msel.value = (botMsg.model && state.models.includes(botMsg.model)) ? botMsg.model : (state.model || "");
    const esel = document.createElement("select"); esel.className = "text-input";
    EFFORT_LABEL.forEach((lbl, idx) => {
      const o = document.createElement("option"); o.value = String(idx); o.textContent = lbl; esel.appendChild(o);
    });
    esel.value = String(P.effort || 0);
    const acts = document.createElement("div"); acts.className = "update-actions";
    const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "ghost-btn"; cancel.textContent = "Cancel";
    const ok = document.createElement("button"); ok.type = "button"; ok.className = "solid-btn"; ok.textContent = "Regenerate";
    const close = () => wrap.remove();
    cancel.onclick = close;
    wrap.onclick = (e) => { if (e.target === wrap) close(); };
    ok.onclick = async () => {
      close();
      await resendFrom(uMsg, uMsg.content || "", msel.value, () => {
        if (msel.value) { state.model = msel.value; $("model-select").value = msel.value; servingLine(); }
        P.effort = +esel.value;
        $("effort").value = String(P.effort);
        $("effort-val").textContent = EFFORT_LABEL[P.effort];
      });
    };
    acts.append(cancel, ok);
    box.append(h, formRow("model", msel), formRow("reasoning effort", esel), acts);
    wrap.appendChild(box); document.body.appendChild(wrap);
    ok.focus();
  }
  async function forkFromMessage(msg) {
    if (state.streaming) return;
    const idx = state.messages.indexOf(msg);
    if (idx < 0) return;
    state.messages = state.messages.slice(0, idx + 1).map((x) => JSON.parse(JSON.stringify(x)));
    state.session = "s-" + Date.now().toString(36) + "-fork";
    // named: both chats start with the same message, and Sessions lists a chat by its first one
    await saveSessionNow({ allowEmpty: false, name: "Fork of " + saveSessionPayload().title });
    renderMessages();
    appBanner((t) => { t.textContent = "Forked into a new chat session from that turn."; }, null);
  }
  function historyForCompare(list) {
    const out = [];
    for (const m of list) {
      if (m.kind === "summary-ack") out.push({ role: "assistant", content: m.content || "" });
      else if (m.role === "user") out.push({ role: "user", content: m.content || "" });
      else if (m.kind === "compare" && Array.isArray(m.sides) && m.sides[0]) out.push({ role: "assistant", content: m.sides[0].content || "" });
      else if (m.role === "bot" || m.role === "assistant") out.push({ role: "assistant", content: m.content || "" });
    }
    return out;
  }
  async function sendCompareViaServer(text, atts) {
    if (!state.session) state.session = "s-" + Date.now().toString(36);
    state.attachments = []; renderAttachChips(); autosizeInput();
    const prior = historyForCompare(state.messages);
    const modelA = state.model, modelB = state.compareModel;
    const userMsg = { role: "user", content: text, attachments: atts };
    const sideA = { role: "bot", content: "", reasoning: "", meta: "", model: modelA, effort: ABSTRACT_EFFORT[P.effort], thinkOpen: true, _compareChild: true };
    const sideB = { role: "bot", content: "", reasoning: "", meta: "", model: modelB, effort: ABSTRACT_EFFORT[P.effort], thinkOpen: true, _compareChild: true };
    const cmpMsg = { role: "bot", kind: "compare", content: "", model: modelA + " vs " + modelB, sides: [sideA, sideB] };
    state.messages.push(userMsg, cmpMsg);
    state.streaming = true;
    $("send-btn").classList.add("stop");
    renderMessages();
    // this compare, for leaveCompare: how to end each side that is running
    const cmp = { left: false, ends: [] };
    state.comparing = cmp;

    const startSide = async (modelId, slotKey, botObj) => {
      const req = Object.assign(turnRequest(text, atts), { model: modelId, ephemeral: true, history: prior });
      const sid = "cmp-" + Date.now().toString(36) + "-" + slotKey;
      const res = await fetch("/api/sessions/" + encodeURIComponent(sid) + "/turns", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(req),
      });
      const r = await res.json();
      if (!res.ok || r.error) throw new Error(r.error || ("HTTP " + res.status));
      const cancel = () => fetch("/api/runs/" + encodeURIComponent(r.run) + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
      if (cmp.left) { cancel(); return; }       // the chat was left while this side was being started
      if (slotKey === "a") state.turnRun = r.run; else state.compareRun = r.run;
      return new Promise((resolve) => {
        let settled = false;
        let raf = 0;
        const queue = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderMessages(true); }); };
        // this side is over before its run is: nobody will read the rest, so the run is stopped
        const drop = () => {
          if (settled) return;
          settled = true;
          try { es.close(); } catch (x) {}
          cancel();
          botObj.status = null;
          resolve();
        };
        cmp.ends.push(drop);
        const es = followRun(r.run, (e) => {
          if (settled) return;
          const d = e.data || {};
          if (e.type === "turn") botObj.turn = d.turn;
          else if (e.type === "status") botObj.status = d && d.text ? { text: d.text, slow: d.slow } : null;
          else if (e.type === "delta") { if (d.reasoning) botObj.reasoning = (botObj.reasoning || "") + d.reasoning; if (d.content) botObj.content = (botObj.content || "") + d.content; }
          else if (e.type === "notice" || e.type === "compress") botObj.notice = d.text;
          else if (e.type === "tool_call") botObj.toolUse = (botObj.toolUse || []).concat([{ name: d.name, args: d.args || "{}", result: "running\u2026", error: false }]);
          else if (e.type === "tool_result") {
            const t = (botObj.toolUse || []).slice().reverse().find((x) => x.result === "running\u2026" && x.name === d.name);
            if (t) { t.result = d.content || ""; t.error = !!d.is_error; }
          }
          else if (e.type === "hop") botObj.content = "";
          else if (e.type === "done") { Object.assign(botObj, d.message || {}); botObj.status = null; botObj.thinkOpen = false; }
          else if (e.type === "finished") {
            settled = true;
            try { es.close(); } catch (x) {}
            botObj.status = null;
            if (d.state === "error" && !botObj.error && d.error) botObj.error = d.error;
            resolve();
            return;
          } else return;
          queue();
        }, () => {
          // its stream broke: the side ends here, and says so. The other side goes on.
          if (settled) return;
          botObj.error = "lost the connection to this answer, so it was stopped";
          drop();
          queue();
        });
      });
    };

    await Promise.all([
      startSide(modelA, "a", sideA).catch((e) => { sideA.error = e.message; }),
      startSide(modelB, "b", sideB).catch((e) => { sideB.error = e.message; }),
    ]);
    if (cmp.left) return;           // its chat was left: what is on the page now is not this compare's to touch
    state.comparing = null;
    state.streaming = false;
    state.turnRun = null;
    state.compareRun = null;
    $("send-btn").classList.remove("stop");
    cmpMsg.content = sideA.content || sideB.content || "";
    renderMessages();
    await saveSessionNow({ allowEmpty: false });
  }
  // A compare belongs to the chat it was asked in. When that chat is left
  // (another session opened, New chat) both its runs are stopped, and nothing
  // of it is drawn or saved into the chat that is open then.
  function leaveCompare() {
    const cmp = state.comparing;
    if (!cmp) return;
    state.comparing = null;
    state.compareRun = null;
    cmp.left = true;
    for (const end of cmp.ends) end();
  }
  async function keepCompareSide(cmpMsg, sidx) {
    const idx = state.messages.indexOf(cmpMsg);
    if (idx < 0 || !cmpMsg.sides || !cmpMsg.sides[sidx]) return;
    const chosen = Object.assign({}, cmpMsg.sides[sidx]);
    delete chosen._compareChild;
    state.messages[idx] = chosen;
    await saveSessionNow({ allowEmpty: false });
    renderMessages();
  }
  function turnRequest(text, atts) {
    const params = { temperature: P.temp, top_p: P.topP, top_k: P.topK, repetition_penalty: P.rep, max_tokens: P.maxTok || "auto" };
    if (P.seed) params.seed = P.seed;
    if (P.json) params.json = true;
    if (P.stops.trim()) params.stop = P.stops.split(",").map((x) => x.trim()).filter(Boolean);
    return {
      text, model: state.model, effort: ABSTRACT_EFFORT[P.effort], params,
      attachments: atts.map((a) => { const o = Object.assign({}, a); delete o.dataURL; delete o.status; return o; }),
      system: P.sys, skills: state.activeSkills.slice(),
      mcp_servers: state.activeMcpPacks.length ? state.activeMcpPacks.slice() : undefined,
      tools: state.toolsOn, max_hops: Math.max(1, P.maxHops | 0),
      auto_compress: P.autoCompress, interactive: true, project: state.project || undefined,
      access: state.access || "local",
    };
  }
  async function sendViaServer(text, atts, resend) {
    if (!state.session) state.session = "s-" + Date.now().toString(36);
    state.attachments = []; renderAttachChips(); autosizeInput();
    const compressing = /^\/compress\b/i.test(text);
    const url = "/api/sessions/" + encodeURIComponent(state.session) + (compressing ? "/compress" : "/turns");
    let r;
    try {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(compressing ? { model: state.model } : turnRequest(text, atts)) });
      r = await res.json();
      if (!res.ok || r.error) throw new Error(r.error || ("HTTP " + res.status));
      if (resend) resend.run = r.run;
    } catch (e) {
      state.messages.push({ role: "user", content: text, attachments: atts }, { role: "bot", content: "", model: state.model, error: "could not start the turn: " + e.message });
      renderMessages();
      return;
    }
    if (compressing) state.messages.push({ role: "bot", kind: "compress", content: "", model: state.model, notice: "compressing older messages into a summary…" });
    else state.messages.push({ role: "user", content: text, attachments: atts },
                             { role: "bot", content: "", reasoning: "", meta: "", model: state.model, effort: ABSTRACT_EFFORT[P.effort], skills: state.activeSkills.slice(), thinkOpen: true });
    await followTurn(r.run, state.messages[state.messages.length - 1]);
  }
  // Draw one server-side turn into bot (or, attaching to a turn already
  // going, into a bot made when its "turn" event arrives), then reload the
  // session as the server saved it.
  function closeTurnStream() {
    if (state.turnStream) {
      try { state.turnStream.close(); } catch (e) {}
      // whoever waits for that turn here goes on: this page no longer follows it
      if (state.turnStream.onleft) state.turnStream.onleft();
      state.turnStream = null;
    }
  }
  function followTurn(rid, bot) {
    return new Promise((resolve) => {
      closeTurnStream();
      let settled = false;
      state.streaming = true; state.turnRun = rid;
      $("send-btn").classList.add("stop");
      renderMessages();
      let raf = 0;
      const queue = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderMessages(true); }); };
      const es = followRun(rid, (e) => {
        if (settled) return;
        const d = e.data || {};
        if (e.type === "turn" && !bot) {
          state.messages.push(Object.assign({}, d.user || { role: "user", content: "" }),
                              bot = { role: "bot", content: "", reasoning: "", meta: "", model: d.model, thinkOpen: true });
          renderMessages();
          return;
        }
        if (!bot) return;
        if (e.type === "turn") bot.turn = d.turn;
        else if (e.type === "status") bot.status = d && d.text ? { text: d.text, slow: d.slow } : null;
        else if (e.type === "delta") { if (d.reasoning) bot.reasoning = (bot.reasoning || "") + d.reasoning; if (d.content) bot.content = (bot.content || "") + d.content; }
        else if (e.type === "notice") bot.notice = d.text;
        else if (e.type === "compress") bot.notice = d.text;
        else if (e.type === "tool_call") bot.toolUse = (bot.toolUse || []).concat([{ name: d.name, args: d.args || "{}", result: "running…", error: false }]);
        else if (e.type === "tool_result") {
          const t = (bot.toolUse || []).slice().reverse().find((x) => x.result === "running…" && x.name === d.name);
          if (t) { t.result = d.content + (d.chars > (d.content || "").length ? "\n…" : ""); t.error = !!d.is_error; }
        }
        else if (e.type === "hop") bot.content = "";
        else if (e.type === "approval") bot.status = { text: "waiting: " + d.tool + " asks before it runs", slow: false };
        else if (e.type === "done") {
          Object.assign(bot, d.message || {});
          bot.status = null;
          if (d.usage && d.usage.prompt_tokens) {
            state.ctxUsed = (d.usage.prompt_tokens || 0) + (d.usage.completion_tokens || 0);
          }
        }
        else if (e.type === "finished") {
          settled = true;
          closeTurnStream();
          bot.status = null;
          if (d.state === "error" && !bot.error && d.error) bot.error = d.error;
          state.streaming = false; state.turnRun = null;
          $("send-btn").classList.remove("stop");
          reloadSession().then(() => { servingLine(); resolve(); });
          return;
        }
        else return;
        queue();
      }, async (why) => {
        if (settled) return;
        if (why === "locked") {
          settled = true; closeTurnStream();
          if (bot) bot.status = null;
          state.streaming = false; state.turnRun = null;
          $("send-btn").classList.remove("stop");
          renderMessages(); resolve();
          return;
        }
        try {
          const rr = await fetch("/api/runs?kind=chat&limit=20");
          if (rr.ok) {
            const rd = await rr.json();
            // only a run the list shows as ended is over. One the list does not have (20 newer runs
            // since) may well be running still, and so is one that waits for an approval.
            const me = (rd.runs || []).find((x) => x.id === rid);
            if (me && ["done", "error", "cancelled", "interrupted"].includes(me.state) && !settled) {
              settled = true; closeTurnStream();
              if (bot) bot.status = null;
              state.streaming = false; state.turnRun = null;
              $("send-btn").classList.remove("stop");
              await reloadSession(); servingLine(); resolve();
            }
          }
        } catch (err) {}
      });
      es.onleft = () => { if (!settled) { settled = true; resolve(); } };
      state.turnStream = es;
    });
  }
  async function reloadSession() {
    if (!state.session) return renderMessages();
    try {
      const res = await fetch("/api/sessions?id=" + encodeURIComponent(state.session));
      if (res.ok) {
        const full = await res.json();
        state.messages = (full.messages || []).map((m) => ({ ...m }));
      }
    } catch (e) {}
    renderMessages();
  }
  // a turn already running in this session (a terminal's, another tab's): draw it
  async function attachRunningTurn() {
    if (!serverRunner() || state.streaming || !state.session) return;
    let d = { runs: [] };
    try { d = await (await fetch("/api/runs?kind=chat&limit=20")).json(); } catch (e) { return; }
    const live = (d.runs || []).find((r) => (r.state === "running" || r.state === "queued") && (r.meta || {}).session === state.session);
    if (live && !state.streaming) followTurn(live.id, null);
  }

  /* ---------------- compression ---------------- */
  // The model writes a dense summary of the older part of the conversation,
  // the originals go to a file on the server (data/archive/), and the
  // summary takes their place in the window. The newest exchanges stay
  // verbatim. Typed as /compress, or run by send() when the prompt nears
  // the limit — which is what lets a chat go on for as long as you want.
  const KEEP_RECENT = 2;        // user turns kept verbatim
  const SUMMARY_TOKENS = 8192;  // output budget for the summary itself
  const COMPRESS_SYS =
    "You are compressing a conversation so that it can continue in a smaller context window. " +
    "Write a dense, factual summary a colleague could continue from without the original. " +
    "Keep: the user's goals and constraints; decisions made and why; facts, numbers, file paths, " +
    "commands, identifiers, URLs and error messages, quoted exactly when they will be needed again; " +
    "results of tool calls that still matter; what was tried and failed; open questions and next " +
    "steps; standing instructions about tone or format. Drop pleasantries and superseded drafts. " +
    "Plain text with short headed sections. No preamble, no commentary, no offer to help.";
  const COMPRESS_ASK =
    "Compress everything above into that summary now. Detail over brevity — up to about 3,000 words.";

  // the message boundary at or before `j` that starts a user turn, so the
  // kept tail begins with the user speaking
  function cutAtUser(list, j) {
    for (let i = Math.min(j, list.length - 1); i > 0; i--) if (list[i].role === "user") return i;
    return j;
  }

  async function compress(why, estTokens) {
    if (state.streaming || !state.model) return false;
    const caps = capsFor(state.model);
    const win = caps.ctx || 131072;
    const list = state.messages.filter((m) => m.kind !== "compress");
    // keep the last KEEP_RECENT user turns; everything before them is "old"
    let cut = list.length, seen = 0;
    for (let i = list.length - 1; i >= 0; i--) {
      if (list[i].role === "user" && ++seen === KEEP_RECENT) { cut = i; break; }
    }
    let old = list.slice(0, cut);
    if (!old.length) {
      const last = state.messages[state.messages.length - 1];
      if (last) { last.notice = "Nothing older than the last " + KEEP_RECENT + " turns to compress."; renderMessages(); }
      return false;
    }
    // the summarizer's own request must fit: shrink the slice until it does
    let convo;
    for (;;) {
      convo = buildMsgs(old, caps, COMPRESS_SYS);
      const e = estimatePrompt(convo, null, state.model);
      if (e.tokens + e.margin + SUMMARY_TOKENS <= win) break;
      if (old.length <= 1) {
        const last = state.messages[state.messages.length - 1];
        if (last) { last.error = "cannot compress: even one message is too big for the summarizer's window"; renderMessages(); }
        return false;
      }
      old = list.slice(0, cutAtUser(list, Math.ceil(old.length / 2)));
    }
    // the instruction is a user turn; merge if the slice already ends on one
    const lastC = convo[convo.length - 1];
    if (lastC && lastC.role === "user") convo[convo.length - 1] = { role: "user", content: lastC.content + "\n\n" + COMPRESS_ASK };
    else convo.push({ role: "user", content: COMPRESS_ASK });

    if (!state.session) state.session = "s-" + Date.now().toString(36);
    const tmp = { role: "bot", kind: "compress", content: "", reasoning: "", meta: "",
                  model: state.model, effort: ABSTRACT_EFFORT[P.effort], thinkOpen: false, turn: newTurnId(),
                  notice: (why === "auto" && estTokens
                            ? "Context is at ~" + estTokens.toLocaleString() + " of " + win.toLocaleString() + " tokens: "
                            : "") + "compressing " + old.length + " older messages into a summary…" };
    state.messages.push(tmp);
    state.streaming = true;
    $("send-btn").classList.add("stop");
    renderMessages();

    const body = { model: state.model, temperature: 0.2, top_p: 0.9, max_tokens: SUMMARY_TOKENS };
    if (caps.ctk && Object.keys(caps.ctk).length) body.chat_template_kwargs = caps.ctk;
    // transcription, not reasoning: the lowest effort the model offers
    for (const e of ["low", "minimal", "none"]) {
      if ((caps.effort || []).includes(e)) { body.reasoning_effort = e; break; }
    }
    let result = false;
    try {
      await streamTurn(convo, tmp, body);
      const summary = stripThink(tmp.content).trim();
      if (!summary) throw new Error("the model returned an empty summary");
      // file the originals away first, then swap the summary in
      if (!state.session) state.session = "s-" + Date.now().toString(36);
      let filed = {};
      try {
        filed = await (await fetch("/api/archive", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session: state.session, model: state.model, summary,
                                 messages: old.map(serializeMsg) }),
        })).json();
      } catch (e) { filed = {}; }
      const marker = {
        role: "user", kind: "summary", count: old.length, archive: filed.file || "",
        content: "[Earlier conversation compressed. What follows is a summary of " + old.length +
                 " messages" + (filed.file ? ", archived as " + filed.file : "") + ".]\n\n" + summary,
      };
      const ack = { role: "bot", kind: "summary-ack", model: state.model,
                    content: "Understood. I have the summary of the earlier conversation and will continue from it." };
      state.messages = [marker, ack].concat(list.slice(old.length));
      state.ctxUsed = null;   // the meter's last reading described the old prompt
      result = true;
    } catch (e) {
      if (e.name === "AbortError") {
        state.messages = state.messages.filter((m) => m !== tmp);
        result = "aborted";
      } else {
        tmp.notice = null;
        tmp.error = "compression failed: " + e.message;
      }
    } finally {
      tmp.status = null;
      state.streaming = false;
      state.abort = null;
      $("send-btn").classList.remove("stop");
    }
    servingLine();
    renderMessages();
    saveSession();
    return result;
  }

  $("send-btn").onclick = () => {
    if (state.streaming) { stopTurn(); return; }
    send($("input").value, true);
  };
  $("input").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!state.streaming) send(e.target.value, true);
    }
  };
  // the box grows with what you type, up to the CSS max-height, then scrolls
  function autosizeInput() {
    const el = $("input"); el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 260) + "px";
  }
  $("input").addEventListener("input", autosizeInput);
  autosizeInput();

  /* ---------------- attachments ---------------- */
  state.attachments = [];
  const TEXT_EXT = /\.(txt|md|markdown|json|jsonl|csv|tsv|yaml|yml|toml|ini|cfg|conf|log|py|js|ts|tsx|jsx|html|css|sh|bash|zsh|sql|xml|env|rs|go|java|c|h|cpp|hpp|rb|php|swift|kt|m|r|tex|diff|patch)$/i;
  function kindOf(file) {
    if ((file.type || "").startsWith("image/")) return "image";
    if ((file.type || "").startsWith("text/") || TEXT_EXT.test(file.name) || file.type === "application/json") return "text";
    return "file";
  }
  // images are resized before upload: a phone photo is 12 MB of pixels the
  // model does not need, and every later turn resends it
  function shrinkImage(file) {
    return new Promise((resolve) => {
      const img = new Image(); const url = URL.createObjectURL(file);
      img.onload = () => {
        const max = 1568; let w = img.width, h = img.height;
        if (Math.max(w, h) > max) { const k = max / Math.max(w, h); w = Math.round(w * k); h = Math.round(h * k); }
        const c = document.createElement("canvas"); c.width = w; c.height = h;
        c.getContext("2d").drawImage(img, 0, 0, w, h);
        URL.revokeObjectURL(url);
        const keepPng = file.type === "image/png" && file.size < 600000;
        resolve(c.toDataURL(keepPng ? "image/png" : "image/jpeg", 0.85));
      };
      img.onerror = () => { URL.revokeObjectURL(url); const r = new FileReader(); r.onload = () => resolve(r.result); r.readAsDataURL(file); };
      img.src = url;
    });
  }
  async function uploadToConsole(name, dataURLorText, isText) {
    const data = isText ? btoa(unescape(encodeURIComponent(dataURLorText))) : dataURLorText.split(",", 2)[1];
    const r = await fetch("/api/upload", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session: state.session || (state.session = "s-" + Date.now().toString(36)), name, data }) });
    const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
    return d;
  }
  async function addFiles(files) {
    for (const file of files) {
      if (file.size > 25 * 1024 * 1024) { showNotice(file.name + " is larger than 25 MB"); continue; }
      const a = { kind: kindOf(file), name: file.name || ("pasted-" + Date.now() + ".png"), size: file.size, mime: file.type, status: "reading" };
      state.attachments.push(a); renderAttachChips();
      try {
        if (a.kind === "image") {
          a.dataURL = await shrinkImage(file);
          const up = await uploadToConsole(a.name, a.dataURL, false);
          a.url = up.url; a.path = up.path; a.size = up.size;
        } else if (a.kind === "text") {
          a.text = await file.text();
          if (a.text.length > 200000) { a.text = a.text.slice(0, 200000) + "\n\u2026[truncated at 200k chars]"; }
          const up = await uploadToConsole(a.name, await file.text(), true);
          a.url = up.url; a.path = up.path;
        } else {
          const dataURL = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
          const up = await uploadToConsole(a.name, dataURL, false);
          a.url = up.url; a.path = up.path;
        }
        a.status = "ready";
      } catch (e) { a.status = "failed: " + e.message; }
      renderAttachChips();
    }
  }
  function renderAttachChips() {
    const box = $("attach-chips"); box.textContent = "";
    box.hidden = !state.attachments.length;
    state.attachments.forEach((a, i) => {
      const c = document.createElement("div"); c.className = "attach-chip";
      if (a.kind === "image" && a.dataURL) { const img = document.createElement("img"); img.src = a.dataURL; c.appendChild(img); }
      else { const k = document.createElement("span"); k.className = "k"; k.textContent = a.kind === "text" ? "text" : "file"; c.appendChild(k); }
      const nm = document.createElement("span"); nm.className = "nm"; nm.textContent = a.name; nm.title = a.name; c.appendChild(nm);
      const sz = document.createElement("span"); sz.className = "sz"; sz.textContent = a.status === "ready" ? fmtBytes(a.size || 0) : a.status; c.appendChild(sz);
      const x = document.createElement("button"); x.type = "button"; x.textContent = "\u2715"; x.title = "remove"; x.onclick = () => { state.attachments.splice(i, 1); renderAttachChips(); }; c.appendChild(x);
      box.appendChild(c);
    });
  }
  $("attach-btn").onclick = () => $("attach-input").click();
  $("attach-input").onchange = (e) => { addFiles([...e.target.files]); e.target.value = ""; };
  $("input").addEventListener("paste", (e) => {
    const files = [...(e.clipboardData && e.clipboardData.files ? e.clipboardData.files : [])];
    if (files.length) { e.preventDefault(); addFiles(files); }
  });
  (function () {
    const box = $("composer-box"), tr = $("transcript");
    for (const el of [box, tr]) {
      el.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("drop"); });
      el.addEventListener("dragleave", () => box.classList.remove("drop"));
      el.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("drop"); if (e.dataTransfer && e.dataTransfer.files.length) addFiles([...e.dataTransfer.files]); });
    }
  })();

  /* ---------------- chat tabs: Activity and Files ---------------- */
  state.chatView = "chat";
  function chatActivity() {
    const rows = [];
    state.messages.forEach((m, i) => { if (m.role === "bot") for (const t of (m.toolUse || [])) rows.push({ turn: i, model: m.model, t }); });
    return rows;
  }
  function chatFiles() {
    const out = [];
    state.messages.forEach((m) => {
      for (const a of (m.attachments || [])) out.push({ kind: a.kind, name: a.name, path: a.path, url: a.url, size: a.size, from: "attached", img: a.kind === "image" ? (a.url || a.dataURL) : null });
      for (const t of (m.toolUse || [])) {
        let args = {}; try { args = JSON.parse(t.args || "{}"); } catch (e) {}
        const p = args.path || args.file_path || args.filename || args.destination || args.target;
        if (p && /write|edit|create|save|move|copy|mkdir|append/i.test(t.name) && !t.error) out.push({ kind: "written", name: String(p).split("/").pop(), path: String(p), from: t.name.replace(/^[^_]+__/, "") });
      }
    });
    return out;
  }
  function updateChatTabs() {
    const a = chatActivity().length, f = chatFiles().length;
    $("tab-activity-n").textContent = a ? String(a) : ""; $("tab-files-n").textContent = f ? String(f) : "";
    document.querySelectorAll("#chat-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === state.chatView));
    $("activity-view").hidden = state.chatView !== "activity";
    $("files-view").hidden = state.chatView !== "files";
  }
  function renderActivityView() {
    const box = $("activity-view"); box.textContent = "";
    const rows = chatActivity();
    if (!rows.length) { box.innerHTML = '<div class="hint">No tool calls in this chat yet. Every call the model makes — arguments and results — lands here.</div>'; return; }
    rows.forEach((r, k) => {
      const d = document.createElement("div"); d.className = "act-row";
      d.innerHTML = '<div class="h"><span class="t"></span><b></b><span class="st"></span><span class="mono" style="color:var(--muted);font-size:11.5px;flex:1;min-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"></span></div>';
      d.querySelector(".t").textContent = "#" + (k + 1) + " \u00b7 turn " + Math.floor(r.turn / 2 + 1);
      d.querySelector("b").textContent = r.t.name;
      const st = d.querySelector(".st"); st.textContent = r.t.error ? "error" : (r.t.result === "running\u2026" ? "running" : "ok"); if (r.t.error) st.classList.add("err");
      d.querySelector(".mono").textContent = oneLine(r.t.args, 160);
      const det = document.createElement("details"); const sum = document.createElement("summary"); sum.textContent = "arguments and result"; det.appendChild(sum);
      const pre = document.createElement("pre"); pre.textContent = "arguments\n" + prettyJson(r.t.args) + "\n\nresult\n" + String(r.t.result).slice(0, 20000); det.appendChild(pre);
      d.appendChild(det); box.appendChild(d);
    });
  }
  function renderFilesView() {
    const box = $("files-view"); box.textContent = "";
    const files = chatFiles();
    if (!files.length) { box.innerHTML = '<div class="hint">Nothing yet. Files you attach and files the tools write show up here.</div>'; return; }
    for (const f of files) {
      const d = document.createElement("div"); d.className = "file-row";
      if (f.img) { const img = document.createElement("img"); img.src = f.img; d.appendChild(img); }
      else { const k = document.createElement("span"); k.className = "k"; k.textContent = f.kind === "written" ? "written" : f.kind; d.appendChild(k); }
      const nm = document.createElement("span"); nm.className = "nm"; nm.textContent = f.name; d.appendChild(nm);
      const pth = document.createElement("span"); pth.className = "pth"; pth.textContent = (f.path || "") + (f.size ? "  \u00b7  " + fmtBytes(f.size) : "") + (f.from && f.from !== "attached" ? "  \u00b7  by " + f.from : ""); pth.title = f.path || ""; d.appendChild(pth);
      if (f.url) {
        const a = document.createElement("a"); a.href = "#"; a.textContent = "open";
        a.onclick = (ev) => { ev.preventDefault(); if (f.img) previewImage(f.url, f.name); else downloadApi(f.url, f.name); };
        d.appendChild(a);
      }
      box.appendChild(d);
    }
  }
  document.querySelectorAll("#chat-tabs button").forEach((b) => (b.onclick = () => { state.chatView = b.dataset.view; renderMessages(); }));
  document.querySelectorAll("[data-chip]").forEach((b) => (b.onclick = () => send(b.dataset.chip)));
  // a starter that needs your text fills the box instead of sending
  document.querySelectorAll("[data-fill]").forEach((b) => (b.onclick = () => {
    const el = $("input"); el.value = b.dataset.fill + "\n\n"; autosizeInput(); el.focus();
    el.selectionStart = el.selectionEnd = el.value.length;
  }));

  /* ---------------- sessions ---------------- */
  // Without this, state.session is set once and never cleared, so every later
  // conversation appends to the first one forever. A "new chat" is simply:
  // drop the transcript and forget the id, so the next save mints a fresh one.
  function newChat() {
    leaveCompare();
    if (state.streaming) stopTurn();
    closeTurnStream();
    state.streaming = false; state.turnRun = null;
    $("send-btn").classList.remove("stop");
    state.messages = [];
    state.session = null;
    setAccess("local");                       // a new chat starts sandboxed, always
    state.ctxUsed = null;
    state.calib = null;
    state.attachments = []; renderAttachChips();
    state.chatView = "chat";
    drawSideRecent();
    go("playground");
    // a new chat keeps whatever skills are attached — they are a working set,
    // not a per-conversation choice, and clearing them surprises people
    servingLine();
    renderMessages();
    const el = $("input");
    if (el) el.focus();
  }

  function saveSessionPayload() {
    if (!state.session) state.session = "s-" + Date.now().toString(36);
    const first = state.messages.find((m) => m.role === "user" && ((m.content || "").trim() || (m.attachments || []).length));
    const toks = state.messages.reduce((a, m) => a + (m.content || "").length, 0);
    return {
      id: state.session,
      title: first ? ((first.content || "").trim() || ("\ud83d\udcc4 " + (first.attachments || []).map((a) => a.name).join(", "))).slice(0, 80) : "untitled",
      model: state.model,
      turns: state.messages.length,
      chars: toks,
      activeSkills: state.activeSkills,
      project: state.project || null,
      access: state.access || "local",
      updated: Date.now(),
      messages: state.messages.map(serializeMsg),
    };
  }
  async function saveSessionNow(opts) {
    opts = opts || {};
    if (!state.messages.length && !opts.allowEmpty) return true;
    if (!state.session) return true;
    try {
      const res = await fetch("/api/sessions", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign(saveSessionPayload(), opts.name ? { name: opts.name } : {})),
      });
      return res.ok;
    } catch (e) { return false; }
  }
  function saveSession() {
    if (!state.messages.length) return;
    fetch("/api/sessions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(saveSessionPayload()),
    }).catch(() => {});
  }

  function newTurnId() {
    return "t-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  }

  function serializeMsg(m) {
    const o = { role: m.role, content: m.content, reasoning: m.reasoning || "",
                meta: m.meta || "", model: m.model || "", effort: m.effort,
                error: m.error || "", toolUse: m.toolUse || [],
                tool_calls: m.tool_calls || null, toolResults: m.toolResults || [],
                hops: m.hops || null };
    if (m.kind) {
      o.kind = m.kind; o.archive = m.archive || ""; o.count = m.count || 0;
      if (m.kind === "compare" && Array.isArray(m.sides)) o.sides = m.sides.map(serializeMsg);
    }
    if (m.turn) o.turn = m.turn;
    if (m.stamp) o.stamp = m.stamp;       // when an agent's ask was made: the model reads it with the ask
    if (m.traces) o.traces = m.traces;
    if (m.rating) o.rating = m.rating;
    if (m.skills && m.skills.length) o.skills = m.skills;
    if (m.attachments && m.attachments.length) {
      o.attachments = m.attachments.map((a) => ({ kind: a.kind, name: a.name, size: a.size, mime: a.mime, url: a.url, path: a.path,
                                                 text: a.kind === "text" ? (a.text || "").slice(0, 120000) : undefined }));
    }
    return o;
  }

  function relTime(ms) {
    if (!ms) return "";
    const d = (Date.now() - ms) / 1000;
    if (d < 60) return "just now";
    if (d < 3600) return Math.floor(d / 60) + " min ago";
    if (d < 86400) return Math.floor(d / 3600) + " h ago";
    if (d < 604800) return Math.floor(d / 86400) + " d ago";
    return new Date(ms).toLocaleDateString();
  }

  let sideRecentCache = [];
  function drawSideRecent(list) {
    if (Array.isArray(list)) sideRecentCache = list;
    const box = $("side-recent");
    if (!box) return;
    const items = (sideRecentCache || []).slice(0, 4);
    if (!items.length) { box.hidden = true; box.textContent = ""; sideMore(); return; }
    box.hidden = false;
    box.textContent = "";
    for (const s of items) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "side-recent-item" + (s.id === state.session ? " on" : "");
      b.dataset.sid = s.id;
      b.title = (s.title || "untitled") + (s.model ? " · " + s.model : "");
      const dot = document.createElement("span");
      dot.className = "access-dot " + (s.max_access || s.access || "local");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = s.title || "untitled";
      b.append(dot, t);
      b.onclick = () => openSession(s.id);
      box.appendChild(b);
    }
    if ((sideRecentCache || []).length > 4) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "side-recent-more";
      more.textContent = "All " + sideRecentCache.length + " chats \u2192";
      more.onclick = () => go("sessions");
      box.appendChild(more);
    }
    sideMore();
  }
  async function refreshSideRecent() {
    try {
      const res = await fetch("/api/sessions");
      if (res.ok) drawSideRecent(await res.json());
    } catch (e) {}
  }

  async function renderSessions() {
    const box = $("sessions-box");
    let list = [];
    try { list = await (await fetch("/api/sessions")).json(); } catch (e) {}
    drawSideRecent(list);
    fetch("/api/traces").then((r) => r.json()).then((t) => {
      const mb = (t.bytes || 0) / 1e6;
      $("traces-sub").textContent = t.days
        ? "trace log: " + t.days + " day" + (t.days > 1 ? "s" : "") + " · " +
          (mb >= 1 ? mb.toFixed(1) + " MB" : Math.round(mb * 1000) + " kB") +
          " · " + (t.today_events || 0) + " events today"
        : "trace log: empty";
    }).catch(() => {});
    $("traces-sub").onclick = () => go("traces");
    if (!list.length) {
      box.innerHTML = '<div class="empty-state"><b>No sessions yet</b><span>Conversations save here automatically, on this host only. Start one from the Playground.</span></div>';
      return;
    }
    box.textContent = "";
    if ((state.projects || []).length) {
      const frow = document.createElement("div"); frow.style.cssText = "display:flex;gap:8px;align-items:center;margin:0 0 10px";
      const fsel = document.createElement("select"); fsel.className = "text-input"; fsel.style.maxWidth = "240px";
      for (const [v, l] of [["", "Every project"], ["none", "No project"]].concat(state.projects.map((p) => [p.id, p.name]))) {
        const o = document.createElement("option"); o.value = v; o.textContent = l; fsel.appendChild(o);
      }
      fsel.value = state.sessionsFilter || "";
      fsel.onchange = () => { state.sessionsFilter = fsel.value; renderSessions(); };
      frow.appendChild(fsel); box.appendChild(frow);
      if (state.sessionsFilter === "none") list = list.filter((s) => !s.project || !projectById(s.project));
      else if (state.sessionsFilter) list = list.filter((s) => s.project === state.sessionsFilter);
    }
    const t = document.createElement("div");
    t.className = "table";
    t.innerHTML = '<div class="trow head"><span>Session</span><span>Model</span><span>Turns</span><span>Chars</span><span>Last active</span></div>';
    for (const s of list) {
      const r = document.createElement("div");
      r.className = "trow" + (s.id === state.session ? " active" : "");
      r.innerHTML = '<span class="t"></span><span class="m mono"></span><span class="m mono"></span><span class="m mono"></span>' +
                    '<span class="w"><span class="when"></span><button class="ren" title="Rename"><svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M10.8 2.6l2.6 2.6L5.6 13H3v-2.6z"/><path d="M9.4 4l2.6 2.6"/></svg></button><button class="del" title="Delete">\u2715</button></span>';
      const top = s.max_access || "local";
      const dot = document.createElement("span"); dot.className = "access-dot " + top;
      dot.title = { local: "local: its commands ran sandboxed, with no network",
                    web: "web: its commands reached the network (still sandboxed)",
                    full: "full access: commands ran outside the sandbox, as you" }[top] || "";
      r.children[0].appendChild(dot);
      const tname = document.createElement("span"); tname.className = "tname"; tname.textContent = s.title || "untitled";
      r.children[0].appendChild(tname);
      if (s.project && projectById(s.project)) {
        const pc = document.createElement("span"); pc.className = "src-chip"; pc.textContent = projectById(s.project).name;
        r.children[0].appendChild(pc);
      }
      if (s.source && s.source !== "app") {
        const chip = document.createElement("span"); chip.className = "src-chip";
        chip.textContent = s.source === "cli" ? "terminal" : s.source;
        if (s.cwd) chip.title = "bb, in " + s.cwd;
        r.children[0].appendChild(chip);
      }
      r.children[1].textContent = s.model || "";
      r.children[2].textContent = s.turns || 0;
      r.children[3].textContent = (s.chars || 0).toLocaleString();
      r.querySelector(".when").textContent = relTime(s.updated || 0);
      // rename in place: Enter or leaving the box saves, Esc cancels, an empty name goes back to the first message
      const rename = (ev) => {
        if (ev) ev.stopPropagation();
        if (r.querySelector(".ren-input")) return;
        const inp = document.createElement("input"); inp.className = "text-input ren-input"; inp.value = s.named ? s.title : "";
        inp.placeholder = s.title || "a name for this chat"; inp.maxLength = 120;
        tname.replaceWith(inp); inp.focus(); inp.select();
        let done = false;
        const finish = async (save) => {
          if (done) return; done = true;
          const v = inp.value.trim();
          if (save && v !== (s.named ? s.title : "")) {
            try {
              const res = await (await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action: "rename", id: s.id, name: v }) })).json();
              if (res.session) { s.title = res.session.title; s.named = res.session.named; }
            } catch (e) {}
          }
          tname.textContent = s.title || "untitled"; inp.replaceWith(tname);
        };
        inp.onclick = (e) => e.stopPropagation();
        inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); finish(true); } else if (e.key === "Escape") { e.preventDefault(); finish(false); } };
        inp.onblur = () => finish(true);
      };
      r.querySelector(".ren").onclick = rename;
      tname.ondblclick = rename;
      r.querySelector(".del").onclick = async (ev) => {
        ev.stopPropagation();
        if (!(await askConfirm("Delete this session?", { danger: true, okLabel: "Delete" }))) return;
        await fetch("/api/sessions?id=" + encodeURIComponent(s.id), { method: "DELETE" })
          .catch(() => {});
        if (s.id === state.session) newChat();
        renderSessions();
      };
      r.onclick = async () => { if (!(await openSession(s.id))) renderSessions(); };
      t.appendChild(r);
    }
    box.appendChild(t);
  }

  /* ---------------- live events ---------------- */
  // One stream per tab. The server says what changed (jobs, sessions, runs)
  // and each screen refreshes only its own list. EventSource reconnects by
  // itself and resumes after the last event it saw (Last-Event-ID); "reset"
  // means it fell too far behind and everything should reload.
  const live = { handlers: {}, es: null };
  function onLive(topic, fn) { (live.handlers[topic] = live.handlers[topic] || []).push(fn); }
  function startLive() {
    if (live.es || typeof EventSource === "undefined") return;
    const topics = ["jobs", "sessions", "runs", "usage", "config", "models", "approvals", "audit", "agents", "inbox", "channels", "traces", "evals", "health"];
    const es = new EventSource("/api/events?topics=" + topics.join(","));
    live.es = es;
    const fire = (topic, evt) => { for (const fn of live.handlers[topic] || []) { try { fn(evt); } catch (e) { console.error(e); } } };
    for (const t of topics) {
      es.addEventListener(t, (e) => { let evt; try { evt = JSON.parse(e.data); } catch (x) { return; } fire(t, evt); });
    }
    es.addEventListener("reset", () => { for (const t of topics) fire(t, { type: "reset" }); });
    es.onerror = async () => {
      try {
        const r = await fetch("/api/config");
        if (r.status === 401 || document.getElementById("locked")) { es.close(); live.es = null; }
      } catch (e) {}
    };
  }
  onLive("jobs", () => { if (state.screen === "jobs") renderJobs(true); });
  onLive("sessions", (e) => {
    refreshSideRecent();
    if (state.screen === "sessions") renderSessions();
    // the chat open here grew somewhere else (bb in a terminal, another tab):
    // show it now, before a turn from here saves over what was added there
    const d = e.data || {};
    if (e.type === "updated" && d.id && d.id === state.session && !state.streaming && d.turns !== state.messages.length) reloadOpenChat();
  });
  async function reloadOpenChat() {
    const sid = state.session;
    let full = null;
    try { const res = await fetch("/api/sessions?id=" + encodeURIComponent(sid)); if (res.ok) full = await res.json(); } catch (e) {}
    if (!full || sid !== state.session || state.streaming) return;
    state.messages = (full.messages || []).map((m) => ({ ...m }));
    state.ctxUsed = null;
    state.calib = null;
    renderMessages();
  }
  onLive("usage", () => { if (state.screen === "usage") renderUsage(); });
  onLive("audit", () => { if (state.screen === "audit") renderAudit(true); });
  onLive("traces", () => { if (state.screen === "traces") tracesSoon(); });
  onLive("evals", () => { if (state.screen === "evals") renderEvals(true); });
  onLive("health", () => { healthBadge(); if (state.screen === "health") renderHealth(true); });
  onLive("models", () => loadModels());          // an engine started or stopped somewhere
  onLive("approvals", () => renderApprovals());
  onLive("config", (e) => {
    if (state.screen === "workflows") renderWorkflows(true);
    // a rack paired or removed elsewhere (bb pair, another tab); not while a form here is open
    if (e.type === "racks" && state.screen === "recipes" && !$("add-rack-form")) renderRecipes();
  });
  onLive("runs", (e) => {
    // a goal started elsewhere (another tab, a job, bb, an agent) shows up here; one that ends joins the recent goals
    const goalRun = (e.data || {}).kind === "agents" || ((e.data || {}).kind === "agent" && ((e.data || {}).meta || {}).shape === "goal");
    if (state.screen === "agents" && goalRun && (e.type === "started" || e.type === "finished")) {
      renderAgentSlaves();
      if (e.type === "finished") fetch("/api/agents").then((r) => r.json()).then((d) => renderRecentGoals(d.recent || [])).catch(() => {});
    }
    // a turn started elsewhere (bb, another tab) in the session open here
    const d = e.data || {};
    if (e.type === "started" && d.kind === "chat" && (d.meta || {}).session === state.session && !state.streaming) attachRunningTurn();
  });

  /* ---------------- models ---------------- */
  async function loadModels() {
    let data = { data: [] };
    try { data = await (await fetch("/api/models")).json(); } catch (e) {}
    state.models = (data.data || []).map((m) => m.id);
    state.modelGateway = {}; for (const m of (data.data || [])) state.modelGateway[m.id] = m.gateway || "";
    state.modelInfo = {}; for (const m of (data.data || [])) state.modelInfo[m.id] = m;
    state.gatewayStatus = data.gateways || {};
    state.starting = data.starting || [];
    // The server publishes what each model actually supports; without this the
    // client guesses, and a wrong guess is a 400 that reads like a crash.
    state.caps = {};
    for (const m of (data.data || [])) if (m.caps) state.caps[m.id] = m.caps;
    const sel = $("model-select");
    sel.textContent = "";
    const gwNames = [...new Set((data.data || []).map((m) => m.gateway || ""))];
    // a monitor knows what is really served: those first, a router's other routes after, marked
    const notServed = (id) => modelInfo(id).served === false;
    state.models.sort((a, b) => notServed(a) - notServed(b));
    for (const id of state.models) {
      const o = document.createElement("option");
      o.value = id;
      o.textContent = (gwNames.length > 1 ? baseId(id) + "  \u00b7  " + gatewayOf(id) + (modelInfo(id).pinned ? " (direct)" : "") : id) +
                      (notServed(id) ? "  (configured, not serving)" : "");
      sel.appendChild(o);
    }
    state.starting.forEach((s, i) => {
      const o = document.createElement("option");
      o.disabled = true; o.value = ""; o.dataset.starting = i; o.title = s.error || "";
      sel.appendChild(o);
    });
    // a gateway's list is what it is configured for, not what is up: start
    // on the model that last worked, then the first one listed
    if (state.model && !state.models.includes(state.model)) state.model = "";
    if (!state.model && data.last_used && state.models.includes(data.last_used)) state.model = data.last_used;
    if (!state.model) {
      // a router lists every route it is configured for, live or not; an engine
      // (vLLM, Ollama, LM Studio, llama.cpp) lists only what it has loaded
      const direct = state.models.find((id) => { const k = ((state.gatewayStatus || {})[gatewayOf(id)] || {}).kind; return k && k !== "litellm" && !modelInfo(id).pinned; });
      if (direct) state.model = direct;
    }
    if (!state.model && state.models.length) state.model = state.models[0];
    if (state.model) sel.value = state.model;
    else if (state.starting.length) sel.selectedIndex = 0;
    syncComparePicker();
    refreshStarting();
    const gwCount = Object.keys(state.gatewayStatus || {}).length;
    const startingNow = startingLine();
    $("models-sub").textContent = (state.models.length
      ? `${plural(state.models.length, "model")} across ${plural(gwCount, "gateway")}` + (startingNow ? " · " + startingNow : "")
      : startingNow || (gwCount ? "no models reachable — see the Gateways screen" : "no gateway configured — add one on the Gateways screen"));
    const facts = $("model-facts");
    facts.innerHTML = "";
    const add = (k, v) => {
      const d = document.createElement("div");
      d.innerHTML = '<span class="k"></span><span class="mono"></span>';
      d.children[0].textContent = k;
      d.children[1].textContent = v;
      facts.appendChild(d);
    };
    add("Gateways", String(Object.keys(state.gatewayStatus || {}).length || "—"));
    add("Models", String(state.models.length || "—"));
    const lm = $("loaded-models");
    lm.textContent = "";
    for (const id of state.models) {
      const c = document.createElement("div");
      c.className = "row-card";
      c.innerHTML = '<div class="name-col"><b></b><small class="mono"></small></div>';
      c.querySelector("b").textContent = id;
      const gw = state.modelGateway[id]; const st = (state.gatewayStatus || {})[gw] || {};
      c.querySelector("small").textContent = "via " + (gw || "?") + (st.kind ? " \u00b7 " + st.kind : "") + ((state.caps[id] || {}).vision ? " \u00b7 vision" : "");
      c.dataset.gateway = gw || "";
      lm.appendChild(c);
    }
    if (!state.models.length) {
      lm.innerHTML = '<div class="empty-state"><b>No model server answers</b><span>Deploy a model, or add a gateway, then reload.</span></div>';
    }
    stopButtons(lm);
    modelScores(lm);
  }

  function syncComparePicker() {
    const csel = $("compare-model-select"), cbtn = $("compare-btn");
    if (!csel || !cbtn) return;
    csel.textContent = "";
    for (const id of state.models) {
      const o = document.createElement("option");
      o.value = id; o.textContent = "vs " + id;
      csel.appendChild(o);
    }
    if (!state.compareModel || !state.models.includes(state.compareModel)) {
      state.compareModel = state.models.find((id) => id !== state.model) || state.models[0] || "";
    }
    if (state.compareModel) csel.value = state.compareModel;
    csel.hidden = !state.compareOn || !state.models.length;
    cbtn.classList.toggle("on", !!state.compareOn);
  }
  if ($("compare-btn")) {
    $("compare-btn").onclick = () => {
      state.compareOn = !state.compareOn;
      syncComparePicker();
    };
  }
  if ($("compare-model-select")) {
    $("compare-model-select").onchange = (e) => { state.compareModel = e.target.value; };
  }

  // beside each model, its newest score on each test set it was run on: a click opens that run
  async function modelScores(lm) {
    let d = null;
    try { d = await (await fetch("/api/evals/scores")).json(); } catch (e) { return; }
    for (const c of lm.querySelectorAll(".row-card")) {
      const by = ((d && d.scores) || {})[c.querySelector("b").textContent];
      c.querySelectorAll(".model-scores").forEach((x) => x.remove());      // drawn again each time the screen opens: a run may have ended since
      if (!by) continue;
      const box = document.createElement("div"); box.className = "model-scores";
      for (const sid of Object.keys(by)) {
        const s = by[sid];
        const b = document.createElement("button"); b.type = "button"; b.className = "pill";
        b.textContent = s.set_name + " " + evalPct(s.score);
        b.title = s.passed + " of " + (s.passed + s.failed) + " passed, " + relTime(s.finished * 1000) + ". Open the run.";
        b.onclick = () => { evals.tab = "runs"; evals.open = s.id; evals.only = ""; evals.against = ""; go("evals"); };
        box.appendChild(b);
      }
      c.appendChild(box);
    }
  }

  // Stop serving, beside each model a machine of yours serves (dgx-serve's rack down there)
  async function stopButtons(lm) {
    let racks = [], local = null, gws = [];
    try {
      const [r, g] = await Promise.all([fetch("/api/racks").then((x) => x.json()), fetch("/api/gateways").then((x) => x.json())]);
      racks = r.racks || []; local = r.local; gws = g.gateways || [];
    } catch (e) { return; }
    const loopback = (u) => { try { return ["127.0.0.1", "localhost", "[::1]"].includes(new URL(u).hostname); } catch (e) { return false; } };
    const rackOf = (gwName) => {
      const r = racks.find((x) => x.gateway && x.gateway === gwName);
      if (r) return r;
      const g = gws.find((x) => x.name === gwName);
      return g && loopback(g.url) && local && local.installed ? local : null;
    };
    for (const c of lm.querySelectorAll(".row-card")) {
      if (c.querySelector(".stop-serving")) continue;
      const r = rackOf(c.dataset.gateway);
      if (!r) continue;
      const id = c.querySelector("b").textContent;
      const where = r.local ? "this computer" : r.name;
      const b = document.createElement("button"); b.type = "button"; b.className = "ghost-btn danger stop-serving"; b.textContent = "Stop serving";
      b.title = "Stop the model dgx-serve runs on " + where;
      const out = document.createElement("small"); out.className = "mono stop-note"; out.style.cssText = "flex-basis:100%;color:var(--faint)"; out.hidden = true;
      b.onclick = async () => {
        if (!(await askConfirm("Stop serving " + id + " on " + where + "?" + (r.local ? "" : " On a cluster this stops it on every node.") + " Chats using it stop answering until you serve a model again from Deploy.", { danger: true, okLabel: "Stop serving" }))) return;
        b.disabled = true; b.textContent = "Stopping\u2026"; out.hidden = false; out.textContent = "";
        let exit = null;
        try {
          await postFrames("/api/rack", { action: "down", recipe: "", rack: r.name }, (o) => {
            if (o.phase === "done") exit = o.exit;
            else if (o.error) out.textContent = "error: " + o.error;
            else if (o.line != null && o.line.trim()) out.textContent = o.line;
          });
        } catch (e) { out.textContent = "error: " + e.message; }
        if (exit === 0) { out.textContent = "stopped on " + where; setTimeout(loadModels, 1500); }
        else { b.disabled = false; b.textContent = "Stop serving"; if (exit != null) out.textContent = "did not stop (exit " + exit + "): " + out.textContent; }
      };
      c.appendChild(b); c.appendChild(out);
    }
  }

  /* ---------------- tools (MCP) ---------------- */
  async function loadTools() {
    let d = { servers: {}, tools: [] };
    try { d = await (await fetch("/api/tools")).json(); } catch (e) {}
    // pair each flat tool name with its OpenAI definition for the request body
    state.tools = (d.tools || []).map((t) => ({
      name: t.name, description: t.description,
      def: { type: "function", function: { name: t.name, description: t.description,
             parameters: { type: "object", properties: {}, additionalProperties: true } } },
    }));
    // the server knows the real schemas; fetch them in full
    try {
      const full = await (await fetch("/api/tools?full=1")).json();
      if (full.defs) state.tools = full.defs.map((def) => ({ name: def.function.name, description: def.function.description, def: def }));
    } catch (e) {}
    renderServers(d.servers || {}, d.config || {});
    state.mcpStatus = d.servers || {};
    state.mcpConfig = d.config || {};
    state.activeMcpPacks = state.activeMcpPacks.filter((n) => state.mcpConfig[n] && state.mcpConfig[n].enabled !== false);
    renderActiveSkills();
    if ($("composer-picker") && !$("composer-picker").hidden) renderComposerPicker();
    $("tools-count").textContent = state.tools.length
      ? plural(state.tools.length, "tool") + " available" : "no tools";
    $("tools-switch").classList.toggle("on", state.toolsOn);
  }

  /* ---------------- skills ---------------- */
  async function loadSkills() {
    let d = { skills: [], warnings: [] };
    try { d = await (await fetch("/api/skills")).json(); } catch (e) {}
    state.skills = d.skills || [];
    // drop any attached skill that no longer exists (a plugin was disabled)
    const names = new Set(state.skills.map((s) => s.name));
    state.activeSkills = state.activeSkills.filter((n) => names.has(n));
    renderActiveSkills();
  }

  async function skillBody(name) {
    if (state.skillBodies[name] != null) return state.skillBodies[name];
    try {
      const d = await (await fetch("/api/skills/" + encodeURIComponent(name))).json();
      state.skillBodies[name] = d.body || "";
    } catch (e) { state.skillBodies[name] = ""; }
    return state.skillBodies[name];
  }

  async function toggleSkill(name, on) {
    const set = new Set(state.activeSkills);
    if (on) { set.add(name); await skillBody(name); } else { set.delete(name); }
    state.activeSkills = state.skills.map((s) => s.name).filter((n) => set.has(n));
    renderActiveSkills();
    if (state.screen === "skills") renderSkills();
    saveSession();
  }

  async function setActiveSkills(names) {
    const have = new Set((state.skills || []).map((s) => s.name));
    state.activeSkills = (names || []).filter((n) => have.has(n));
    await Promise.all(state.activeSkills.map(skillBody));
    renderActiveSkills();
  }

  function toggleMcpPack(name, on) {
    const set = new Set(state.activeMcpPacks);
    if (on) set.add(name); else set.delete(name);
    state.activeMcpPacks = [...set];
    renderActiveSkills();
    if ($("composer-picker") && !$("composer-picker").hidden) renderComposerPicker();
  }

  function renderActiveSkills() {
    const box = $("active-skills");
    if (!box) return;
    box.textContent = "";
    const btn = $("composer-tools-btn");
    if (btn) btn.classList.toggle("has-active", !!(state.activeSkills.length || state.activeMcpPacks.length));
    if (!state.activeSkills.length && !state.activeMcpPacks.length) { box.hidden = true; return; }
    box.hidden = false;
    if (state.activeMcpPacks.length) {
      const tlab = document.createElement("span");
      tlab.className = "as-label";
      tlab.textContent = "pinned tools";
      box.appendChild(tlab);
      for (const srv of state.activeMcpPacks) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "as-chip tool-pack";
        chip.innerHTML = '<span></span><span class="x">\u2715</span>';
        chip.querySelector("span").textContent = srv;
        chip.title = "Unpin tool pack " + srv + " (smart router still loads it on demand)";
        chip.onclick = () => toggleMcpPack(srv, false);
        box.appendChild(chip);
      }
    }
    if (state.activeSkills.length) {
      const lab = document.createElement("span");
      lab.className = "as-label";
      lab.textContent = "skills";
      box.appendChild(lab);
      for (const name of state.activeSkills) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "as-chip";
        chip.innerHTML = '<span></span><span class="x">\u2715</span>';
        chip.querySelector("span").textContent = name;
        chip.title = "Detach " + name;
        chip.onclick = () => toggleSkill(name, false);
        box.appendChild(chip);
      }
    }
    if ($("composer-picker") && !$("composer-picker").hidden) renderComposerPicker();
  }

  async function renderComposerPicker() {
    const box = $("composer-picker");
    if (!box) return;
    let wfs = {};
    try { wfs = ((await (await fetch("/api/workflows")).json()).workflows) || {}; } catch (e) {}
    box.textContent = "";

    // 1. Tool packs & Default Sandboxed Bash
    const tSec = document.createElement("div"); tSec.className = "picker-sec";
    const tHead = document.createElement("div"); tHead.className = "picker-head";
    const routingMode = (state.cfg && state.cfg.tool_routing) || "smart";
    tHead.innerHTML = '<span>Tool packs · ' + (routingMode === "smart" ? "smart zero-bloat routing" : "all tools sent") + '</span>';
    const manageTools = document.createElement("button"); manageTools.type = "button"; manageTools.className = "linky"; manageTools.textContent = "Add CLI / Burp / MCP →";
    manageTools.onclick = () => { box.hidden = true; go("mcp"); };
    tHead.appendChild(manageTools); tSec.appendChild(tHead);

    const tPills = document.createElement("div"); tPills.className = "picker-pills";
    const srvNames = Object.keys(Object.assign({}, state.mcpConfig, state.mcpStatus)).filter((n) => !n.startsWith("_"));
    const termSrv = srvNames.find((n) => /(^|[\\/])mcp_terminal\.py$/.test(((state.mcpConfig[n] || {}).args || [])[0] || ""));
    const termEnabled = termSrv && (state.mcpConfig[termSrv] || {}).enabled !== false;
    if (!termEnabled) {
      const enBash = document.createElement("button"); enBash.type = "button"; enBash.className = "picker-pill";
      enBash.textContent = "＋ Enable default Bash (sandboxed)";
      enBash.onclick = async () => {
        enBash.disabled = true; enBash.textContent = "Enabling…";
        try { await mcpPost({ action: "catalog_add", id: "terminal", name: "terminal", params: {} }); await loadTools(); }
        catch (e) { showNotice(e.message); }
        renderComposerPicker();
      };
      tPills.appendChild(enBash);
    } else {
      const bBadge = document.createElement("span"); bBadge.className = "picker-pill on"; bBadge.style.cursor = "default";
      bBadge.innerHTML = '<span class="st-dot ok"></span><span>Bash (sandboxed · default)</span>';
      tPills.appendChild(bBadge);
    }
    for (const srv of srvNames) {
      if (srv === termSrv) continue;
      const cfg = state.mcpConfig[srv] || {};
      if (cfg.enabled === false) continue;
      const st = state.mcpStatus[srv] || {};
      const pinned = state.activeMcpPacks.includes(srv);
      const p = document.createElement("button"); p.type = "button"; p.className = "picker-pill" + (pinned ? " on" : "");
      const dot = document.createElement("span"); dot.className = "st-dot" + (st.state === "ready" ? " ok" : st.state === "error" ? " err" : "");
      const lbl = document.createElement("span"); lbl.textContent = srv + (st.tools ? " (" + st.tools + ")" : "");
      p.title = pinned ? "Pinned to this chat — click to unpin" : "Pin " + srv + " tools to every hop of this chat";
      p.append(dot, lbl);
      p.onclick = () => toggleMcpPack(srv, !pinned);
      tPills.appendChild(p);
    }
    tSec.appendChild(tPills);
    box.appendChild(tSec);

    // 2. Skills
    const sSec = document.createElement("div"); sSec.className = "picker-sec";
    const sHead = document.createElement("div"); sHead.className = "picker-head";
    sHead.innerHTML = "<span>Skills</span>";
    const manageSkills = document.createElement("button"); manageSkills.type = "button"; manageSkills.className = "linky"; manageSkills.textContent = "Manage skills →";
    manageSkills.onclick = () => { box.hidden = true; go("skills"); };
    sHead.appendChild(manageSkills); sSec.appendChild(sHead);
    const sPills = document.createElement("div"); sPills.className = "picker-pills";
    if (!state.skills.length) {
      const h = document.createElement("span"); h.className = "hint"; h.textContent = "No skills installed yet.";
      sPills.appendChild(h);
    } else {
      for (const sk of state.skills) {
        const on = state.activeSkills.includes(sk.name);
        const p = document.createElement("button"); p.type = "button"; p.className = "picker-pill" + (on ? " on" : "");
        p.textContent = sk.name;
        p.title = sk.description || "";
        p.onclick = () => toggleSkill(sk.name, !on);
        sPills.appendChild(p);
      }
    }
    sSec.appendChild(sPills);
    box.appendChild(sSec);

    // 3. Workflow templates
    const wfNames = Object.keys(wfs).sort();
    if (wfNames.length) {
      const wSec = document.createElement("div"); wSec.className = "picker-sec";
      const wHead = document.createElement("div"); wHead.className = "picker-head";
      wHead.innerHTML = "<span>Insert template</span>";
      const manageWf = document.createElement("button"); manageWf.type = "button"; manageWf.className = "linky"; manageWf.textContent = "All templates →";
      manageWf.onclick = () => { box.hidden = true; go("workflows"); };
      wHead.appendChild(manageWf); wSec.appendChild(wHead);
      const wPills = document.createElement("div"); wPills.className = "picker-pills";
      for (const n of wfNames) {
        const p = document.createElement("button"); p.type = "button"; p.className = "picker-pill mono";
        p.textContent = "/" + n;
        p.title = wfs[n].description || (wfs[n].prompt || "").slice(0, 140);
        p.onclick = () => {
          const typed = $("input").value.replace(/\s+$/, "");
          $("input").value = (typed ? typed + "\n\n" : "") + (wfs[n].prompt || "");
          autosizeInput();
          box.hidden = true;
          $("input").focus();
        };
        wPills.appendChild(p);
      }
      wSec.appendChild(wPills);
      box.appendChild(wSec);
    }
  }
  if ($("composer-tools-btn")) {
    $("composer-tools-btn").onclick = async (e) => {
      e.stopPropagation();
      const box = $("composer-picker");
      if (!box) return;
      box.hidden = !box.hidden;
      $("composer-tools-btn").classList.toggle("on", !box.hidden);
      if (!box.hidden) {
        if (!state.tools.length) await loadTools();
        renderComposerPicker();
      }
    };
    document.addEventListener("click", (e) => {
      const box = $("composer-picker");
      if (box && !box.hidden && !box.contains(e.target) && e.target !== $("composer-tools-btn") && !$("composer-tools-btn").contains(e.target)) {
        box.hidden = true;
        $("composer-tools-btn").classList.remove("on");
      }
    });
  }

  function formRow(label, el) {
    const w = document.createElement("label");
    w.style.cssText = "display:flex;flex-direction:column;gap:4px;font-size:11.5px;color:var(--muted)";
    w.appendChild(document.createTextNode(label)); w.appendChild(el);
    return w;
  }
  function inputEl(ph, cls) { const i = document.createElement("input"); i.className = cls || "text-input"; i.placeholder = ph || ""; return i; }
  function textareaEl(ph, rows) { const t = document.createElement("textarea"); t.className = "sys-input"; t.rows = rows || 6; t.placeholder = ph || ""; return t; }

  // One button makes a new thing: the one at the top right of its screen. The form's card stays out of the way
  // until that button is pressed (a second press changes nothing: what was typed stays), and the card's own
  // button puts it away again.
  function newFormCard(card, form, tgl, first) {
    const set = (open) => {
      form.hidden = !open; card.hidden = !open;
      if (open) { card.scrollIntoView({ block: "nearest" }); if (first) first.focus(); }
    };
    tgl.className = "ghost-btn"; tgl.textContent = "Close";
    tgl.onclick = () => set(false);
    card.hidden = form.hidden;
    return { open: () => set(true), close: () => set(false) };
  }

  function skillForm() {
    const card = document.createElement("div");
    card.className = "card"; card.id = "skill-new-card"; card.style.gap = "10px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b>New skill</b><span class="src mono">written as &lt;name&gt;/SKILL.md and mirrored to the agent worker</span></div>';
    const tgl = document.createElement("button"); tgl.type = "button"; tgl.className = "ghost-btn"; tgl.id = "skill-new-toggle"; tgl.textContent = "\uff0b New skill";
    head.appendChild(tgl); card.appendChild(head);
    const form = document.createElement("div"); form.hidden = true;
    form.style.cssText = "display:flex;flex-direction:column;gap:10px";
    const name = inputEl("kebab-case name, e.g. netscaler-triage");
    const desc = inputEl("one line: what it does (the agents see this in the catalog)");
    const when = inputEl("when to use (optional routing hint)");
    const tools = inputEl("tools allowlist, comma-separated (optional): fetch_url, cve_record, run_shell");
    const model = inputEl("model hint (optional)");
    const net = document.createElement("input"); net.type = "checkbox";
    const netRow = document.createElement("label"); netRow.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)";
    netRow.appendChild(net); netRow.appendChild(document.createTextNode("needs network"));
    const over = document.createElement("input"); over.type = "checkbox";
    const overRow = document.createElement("label"); overRow.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)";
    overRow.appendChild(over); overRow.appendChild(document.createTextNode("overwrite if it exists"));
    const body = textareaEl("The instructions (markdown). Numbered discipline works best: what to do first, what counts as evidence, what to report.", 10);
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = "Save skill";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(save); row.appendChild(netRow); row.appendChild(overRow); row.appendChild(note);
    [formRow("name", name), formRow("description", desc), formRow("when to use", when), formRow("tools", tools), formRow("model", model), formRow("instructions", body), row].forEach((e) => form.appendChild(e));
    card.appendChild(form);
    card.newForm = newFormCard(card, form, tgl, name);
    save.onclick = async () => {
      save.disabled = true; note.textContent = "saving\u2026";
      try {
        const r = await fetch("/api/skills", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "create", name: name.value.trim(), description: desc.value.trim(), whenToUse: when.value.trim(),
            tools: tools.value.trim(), network: net.checked, model: model.value.trim(), body: body.value, overwrite: over.checked }) });
        const d = await r.json();
        if (!r.ok || d.error) { note.textContent = d.error || ("HTTP " + r.status); save.disabled = false; return; }
        const w = d.worker || {};
        note.textContent = "saved \u00b7 " + (w.pushed ? "mirrored to the agent worker" : "not on the worker: " + (w.reason || "agents off"));
        setTimeout(renderSkills, 900);
      } catch (e) { note.textContent = "failed: " + e.message; save.disabled = false; }
    };
    return card;
  }

  async function deleteSkill(name) {
    if (!(await askConfirm("Delete skill \"" + name + "\" from this app and the agent worker?", { danger: true, okLabel: "Delete" }))) return;
    try {
      const r = await fetch("/api/skills", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "delete", name }) });
      const d = await r.json();
      if (d.error) showNotice(d.error);
    } catch (e) { showNotice("delete failed: " + e.message); }
    renderSkills();
  }

  async function renderSkills() {
    await loadSkills();
    const box = $("skills-box");
    $("skills-sub").textContent = state.skills.length
      ? state.skills.length + " available · " + state.activeSkills.length + " attached"
      : "none installed";
    box.textContent = "";
    const sf = skillForm();
    box.appendChild(sf);
    if ($("skills-header-new")) $("skills-header-new").onclick = () => sf.newForm.open();
    if (!state.skills.length) {
      const e = document.createElement("div");
      e.innerHTML = '<div class="empty-state"><b>No skills installed</b><span>' +
        'Create one with <b>\uff0b New skill</b>, drop a <span class="mono">&lt;name&gt;/SKILL.md</span> into the skills folder, point ' +
        '<span class="mono">skills_dirs</span> at the agent harness to share its packs, or enable a plugin that ships skills.</span></div>';
      box.appendChild(e);
      return;
    }
    for (const sk of state.skills) {
      const on = state.activeSkills.includes(sk.name);
      const card = document.createElement("div");
      card.className = "card skill-card" + (on ? " on" : "");
      const head = document.createElement("div");
      head.className = "skill-head";
      head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>' +
        '<button class="switch' + (on ? " on" : "") + '"><span></span></button>';
      head.querySelector("b").textContent = sk.name;
      head.querySelector(".src").textContent = sk.source || "";
      head.querySelector(".switch").onclick = () => toggleSkill(sk.name, !state.activeSkills.includes(sk.name));
      const desc = document.createElement("div");
      desc.className = "skill-desc";
      desc.textContent = sk.description;
      card.appendChild(head); card.appendChild(desc);
      if (sk.whenToUse) {
        const w = document.createElement("div");
        w.className = "skill-when";
        w.textContent = "When to use: " + sk.whenToUse;
        card.appendChild(w);
      }
      const tags = [];
      if (sk.network) tags.push("needs network");
      if ((sk.tools || []).length) tags.push("tools: " + sk.tools.join(", "));
      if (sk.model) tags.push("model: " + sk.model);
      if (tags.length) {
        const t = document.createElement("div");
        t.className = "skill-tags mono";
        t.textContent = tags.join("  ·  ");
        card.appendChild(t);
      }
      const view = document.createElement("button");
      view.type = "button"; view.className = "linky"; view.textContent = "view instructions";
      const pre = document.createElement("pre");
      pre.className = "skill-body"; pre.hidden = true;
      view.onclick = async () => {
        if (pre.hidden) { pre.textContent = await skillBody(sk.name); pre.hidden = false; view.textContent = "hide instructions"; }
        else { pre.hidden = true; view.textContent = "view instructions"; }
      };
      card.appendChild(view);
      if (sk.source && !sk.source.startsWith("plugin:")) {
        const del = document.createElement("button");
        del.type = "button"; del.className = "linky"; del.textContent = "delete"; del.style.marginLeft = "12px";
        del.onclick = () => deleteSkill(sk.name);
        card.appendChild(del);
      }
      card.appendChild(pre);
      box.appendChild(card);
    }
  }

  /* ---------------- plugins ---------------- */
  function pluginForm() {
    const card = document.createElement("div");
    card.className = "card"; card.style.gap = "10px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b>Add a plugin</b><span class="src mono">a git URL or a local folder with plugin.json, or start an empty one</span></div>';
    const tgl = document.createElement("button"); tgl.type = "button"; tgl.className = "solid-btn"; tgl.textContent = "\uff0b Add plugin";
    head.appendChild(tgl); card.appendChild(head);
    const form = document.createElement("div"); form.hidden = true;
    form.style.cssText = "display:flex;flex-direction:column;gap:10px";
    const src = inputEl("https://github.com/org/plugin.git  \u00b7  or  ~/path/to/plugin");
    const nm = inputEl("name (optional; derived from the source)");
    const addRow = document.createElement("div"); addRow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const addBtn = document.createElement("button"); addBtn.type = "button"; addBtn.className = "solid-btn"; addBtn.textContent = "Install";
    const note = document.createElement("span"); note.className = "hint";
    addRow.appendChild(addBtn); addRow.appendChild(note);
    const sep = document.createElement("div"); sep.className = "hint"; sep.textContent = "\u2014 or create an empty plugin \u2014";
    const cname = inputEl("kebab-case name");
    const cdesc = inputEl("description");
    const cmcp = textareaEl('MCP servers as JSON (optional), e.g. {"fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/data"]}}', 4);
    const cRow = document.createElement("div"); cRow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const cBtn = document.createElement("button"); cBtn.type = "button"; cBtn.className = "solid-btn"; cBtn.textContent = "Create";
    const cnote = document.createElement("span"); cnote.className = "hint";
    cRow.appendChild(cBtn); cRow.appendChild(cnote);
    // a private repo reveals this panel: paste a token (works for any host), with a
    // slot for a one-click "Connect with GitHub" sign-in coming next
    const conn = document.createElement("div");
    conn.hidden = true; conn.className = "git-connect";
    const connMsg = document.createElement("div"); connMsg.className = "hint";
    const tok = inputEl("paste an access token (fine-grained, read-only is enough)"); tok.type = "password";
    const tokHelp = document.createElement("div"); tokHelp.className = "hint";
    tokHelp.innerHTML = 'On GitHub: <b>Settings \u2192 Developer settings \u2192 Fine-grained tokens</b>, give it <b>Contents: Read-only</b> on this repo. ' +
      '<a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener">Create a token \u2197</a>';
    const connRow = document.createElement("div"); connRow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const connBtn = document.createElement("button"); connBtn.type = "button"; connBtn.className = "solid-btn"; connBtn.textContent = "Connect & install";
    const ghBtn = document.createElement("button"); ghBtn.type = "button"; ghBtn.className = "ghost-btn"; ghBtn.textContent = "Connect with GitHub (coming soon)"; ghBtn.disabled = true;
    ghBtn.title = "One-click GitHub sign-in is on the way; paste a token for now.";
    const connNote = document.createElement("span"); connNote.className = "hint";
    connRow.append(connBtn, ghBtn, connNote);
    conn.append(connMsg, formRow("token", tok), tokHelp, connRow);

    [formRow("source", src), formRow("name", nm), addRow, conn, sep, formRow("name", cname), formRow("description", cdesc), formRow("MCP servers", cmcp), cRow].forEach((e) => form.appendChild(e));
    card.appendChild(form);
    tgl.onclick = () => { form.hidden = !form.hidden; };

    const installPlugin = async (n, btn) => {
      btn.disabled = true; n.textContent = "installing\u2026";
      try {
        const r = await fetch("/api/plugins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "add", source: src.value.trim(), name: nm.value.trim() }) });
        const d = await r.json();
        if (d.error) { n.textContent = d.error; btn.disabled = false; return false; }
        n.textContent = "installed \u00b7 enable it below"; setTimeout(renderPlugins, 700); return true;
      } catch (e) { n.textContent = "failed: " + e.message; btn.disabled = false; return false; }
    };
    // Install: local path or public repo installs straight away; a private repo
    // opens the connect panel instead of failing with a wall of git text.
    addBtn.onclick = async () => {
      const url = src.value.trim();
      if (!url) { note.textContent = "paste a repo URL or a local path"; return; }
      conn.hidden = true;
      if (/^(https?:|git@|ssh:|file:)/.test(url)) {
        addBtn.disabled = true; note.textContent = "checking\u2026";
        let probe = {};
        try { probe = await (await fetch("/api/git", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "probe", url }) })).json(); } catch (e) {}
        addBtn.disabled = false; note.textContent = "";
        if (probe.needs_auth) {
          connMsg.textContent = "";
          const hostB = document.createElement("b");
          hostB.textContent = probe.host || "This host";
          connMsg.append(hostB, " needs sign-in to read this repository.");
          conn.hidden = false; tok.focus(); return;
        }
      }
      installPlugin(note, addBtn);
    };
    connBtn.onclick = async () => {
      const url = src.value.trim(), token = tok.value.trim();
      if (!token) { connNote.textContent = "paste a token"; return; }
      connBtn.disabled = true; connNote.textContent = "connecting\u2026";
      try {
        const r = await fetch("/api/git", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "connect", url, token }) });
        const d = await r.json();
        if (d.error) { connNote.textContent = d.error; connBtn.disabled = false; return; }
        connNote.textContent = "connected" + (d.user ? " as @" + d.user : ""); tok.value = "";
        if (await installPlugin(note, addBtn)) { conn.hidden = true; }
      } catch (e) { connNote.textContent = "failed: " + e.message; }
      connBtn.disabled = false;
    };
    cBtn.onclick = async () => {
      cBtn.disabled = true; cnote.textContent = "working\u2026";
      try {
        const r = await fetch("/api/plugins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "create", name: cname.value.trim(), description: cdesc.value.trim(), mcp_servers: cmcp.value.trim() }) });
        const d = await r.json();
        if (d.error) { cnote.textContent = d.error; cBtn.disabled = false; return; }
        cnote.textContent = "created \u00b7 enable it below"; setTimeout(renderPlugins, 700);
      } catch (e) { cnote.textContent = "failed: " + e.message; cBtn.disabled = false; }
    };
    return card;
  }

  async function removePlugin(name) {
    if (!(await askConfirm("Remove plugin \"" + name + "\" (deletes its folder in the app's plugins folder)?", { danger: true, okLabel: "Remove" }))) return;
    try {
      const r = await fetch("/api/plugins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "remove", name }) });
      const d = await r.json(); if (d.error) showNotice(d.error);
    } catch (e) { showNotice("remove failed: " + e.message); }
    await renderPlugins(); await loadSkills();
  }

  async function disconnectHost(host) {
    if (!(await askConfirm("Disconnect " + host + "? Private repos from it will stop syncing until you reconnect.", { danger: true, okLabel: "Disconnect" }))) return;
    try {
      const r = await fetch("/api/git", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "disconnect", host }) });
      const d = await r.json(); if (d.error) showNotice(d.error);
    } catch (e) { showNotice("disconnect failed: " + e.message); }
    await renderPlugins();
  }

  async function renderPlugins() {
    let d = { plugins: [], warnings: [] };
    try { d = await (await fetch("/api/plugins")).json(); } catch (e) {}
    state.plugins = d.plugins || [];
    const box = $("plugins-box");
    const on = state.plugins.filter((p) => p.enabled).length;
    $("plugins-sub").textContent = state.plugins.length
      ? state.plugins.length + " found · " + on + " enabled" : "none found";
    box.textContent = "";
    box.appendChild(pluginForm());
    const hosts = d.git_hosts || [];
    if (hosts.length) {
      const h = document.createElement("div"); h.className = "git-hosts hint";
      h.appendChild(document.createTextNode("Connected: "));
      hosts.forEach((gh, i) => {
        if (i) h.appendChild(document.createTextNode("  ·  "));
        const s = document.createElement("b"); s.textContent = gh.host + (gh.user ? " (@" + gh.user + ")" : ""); h.appendChild(s);
        const x = document.createElement("button"); x.type = "button"; x.className = "linkish"; x.textContent = "disconnect";
        x.onclick = () => disconnectHost(gh.host); h.appendChild(document.createTextNode(" ")); h.appendChild(x);
      });
      box.appendChild(h);
    }
    if (!state.plugins.length) {
      const e = document.createElement("div");
      e.innerHTML = '<div class="empty-state"><b>No plugins found</b><span>' +
        'Add one above, or drop a folder under <span class="mono">plugins/</span> with a ' +
        '<span class="mono">plugin.json</span> that contributes skills and MCP servers. See plugins/README.md.</span></div>';
      box.appendChild(e);
      return;
    }
    for (const p of state.plugins) {
      const card = document.createElement("div");
      card.className = "card plugin-card" + (p.enabled ? " on" : "");
      const head = document.createElement("div");
      head.className = "skill-head";
      head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>' +
        '<button class="switch' + (p.enabled ? " on" : "") + '"><span></span></button>';
      head.querySelector("b").textContent = p.name;
      head.querySelector(".src").textContent = p.version ? "v" + p.version : "";
      head.querySelector(".switch").onclick = () => togglePlugin(p.name, !p.enabled);
      const desc = document.createElement("div");
      desc.className = "skill-desc";
      desc.textContent = p.description || "(no description)";
      card.appendChild(head); card.appendChild(desc);
      const bits = [];
      if (p.skills && p.skills.length) bits.push("skills: " + p.skills.join(", "));
      if (p.mcp_servers && p.mcp_servers.length) bits.push("MCP: " + p.mcp_servers.join(", "));
      if (p.git && p.git.remote) {
        let g = "git: " + p.git.remote;
        if (p.git.behind) g += "  ·  " + p.git.behind + " behind";
        if (p.git.dirty) g += "  ·  local edits";
        bits.push(g);
      }
      const t = document.createElement("div");
      t.className = "skill-tags mono";
      t.textContent = bits.length ? bits.join("  ·  ") : "contributes nothing loadable";
      card.appendChild(t);
      const row = document.createElement("div");
      row.className = "plugin-actions";
      if (p.git) {
        const sync = document.createElement("button");
        sync.type = "button"; sync.className = "ghost-btn";
        sync.textContent = p.git.behind ? "Sync (" + p.git.behind + " new)" : "Sync from GitHub";
        sync.onclick = () => syncPlugin(p.name, sync);
        row.appendChild(sync);
      }
      const rm = document.createElement("button");
      rm.type = "button"; rm.className = "ghost-btn danger"; rm.textContent = "Remove";
      rm.onclick = () => removePlugin(p.name);
      row.appendChild(rm);
      card.appendChild(row);
      box.appendChild(card);
    }
  }

  async function syncPlugin(name, btn) {
    const was = btn.textContent;
    btn.disabled = true; btn.textContent = "Syncing…";
    try {
      const r = await fetch("/api/plugins", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "sync", name }),
      });
      const d = await r.json();
      if (!r.ok) { showNotice(d.error || "sync failed"); btn.disabled = false; btn.textContent = was; return; }
    } catch (e) { showNotice("sync failed: " + e); }
    await renderPlugins();
    await loadSkills();
    loadTools();
  }

  async function togglePlugin(name, on) {
    try {
      await fetch("/api/plugins", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: on ? "enable" : "disable", name }),
      });
    } catch (e) {}
    await renderPlugins();
    await loadSkills();              // a plugin's skills came or went
    if (state.cfg.mcp || on) loadTools();   // and its MCP servers
  }

  /* ---------------- settings ---------------- */
  async function renderSettings() {
    let d = {};
    try { d = await (await fetch("/api/settings")).json(); } catch (e) {}
    if ($("brand-version") && d.version) $("brand-version").textContent = "v" + d.version;
    $("settings-sub").textContent = "ByteBunker " + (d.version || "") + (d.desktop ? " \u00b7 desktop" : " \u00b7 server") + " \u00b7 " + (d.platform || "") + " \u00b7 Python " + (d.python || "");
    const box = $("settings-box"); box.textContent = "";
    const barHost = $("settings-bar"); barHost.textContent = "";
    const bar = document.createElement("div"); bar.className = "seg-bar"; bar.id = "settings-tabs";
    for (const [k, label] of SETTINGS_TABS) {
      const b = document.createElement("button"); b.type = "button"; b.dataset.stab = k; b.textContent = label;
      b.onclick = () => settingsTab(k); bar.appendChild(b);
    }
    barHost.appendChild(bar);
    const card = (title, sub) => { const c = document.createElement("div"); c.className = "card"; c.style.gap = "10px"; c.dataset.stab = SETTINGS_TAB_OF[title] || "general"; const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>'; h.querySelector("b").textContent = title; h.querySelector(".src").textContent = sub || ""; c.appendChild(h); box.appendChild(c); return c; };
    const line = (c, k, v) => { const r = document.createElement("div"); r.className = "mono"; r.style.cssText = "font-size:12px;color:var(--muted);word-break:break-all"; r.textContent = k + "  " + v; c.appendChild(r); return r; };
    const api = window.pywebview && window.pywebview.api;
    // the command sandbox: what a chat's terminal commands run in
    const sb = d.sandbox || {};
    const sbc = card("Command sandbox", "where a chat's terminal commands run, unless the chat has full access");
    const sbt = document.createElement("div"); sbt.className = "hint";
    sbt.textContent = sb.kind === "seatbelt" ? "Seatbelt, macOS's own sandbox: each command sees the project's folder and your tools, never your keys or the rest of your home folder; the network only in Web chats."
      : sb.kind === "bwrap" ? "bubblewrap: each command sees the project's folder and your tools, never your keys or the rest of your home folder; the network only in Web chats."
      : sb.kind === "wsl" ? "WSL2 with bubblewrap: commands run in Linux, sandboxed; the project's folder is shared with them."
      : "None on this computer: every command asks before it runs.";
    sbc.appendChild(sbt);
    if (d.platform === "win32" && sb.kind !== "wsl") {
      const w = sb.wsl || {};
      const steps = document.createElement("ol"); steps.className = "wsl-steps";
      const step = (t, done) => { const li = document.createElement("li"); li.textContent = (done ? "\u2713 " : "") + t; if (done) li.className = "done"; steps.appendChild(li); };
      step("Turn on WSL2 and install Ubuntu (Windows asks for permission)", w.wsl && w.distro);
      step("Restart Windows", !sb.wsl_restart_pending && w.wsl && w.distro);
      step("Finish: bubblewrap in Ubuntu (ByteBunker does this)", w.bwrap);
      sbc.appendChild(steps);
      const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
      const note = document.createElement("span"); note.className = "hint";
      const btn = document.createElement("button"); btn.type = "button"; btn.className = "solid-btn";
      const finishing = sb.wsl_restart_pending || (w.wsl && w.distro);
      btn.textContent = finishing ? "Finish setup" : "Enable WSL2";
      btn.onclick = async () => {
        btn.disabled = true; note.textContent = finishing ? "installing bubblewrap in Ubuntu\u2026 (a few minutes)" : "Windows will ask for permission\u2026";
        try {
          const r = await (await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: finishing ? "finish_wsl" : "enable_wsl" }) })).json();
          note.textContent = finishing ? (r.ok ? "Done: commands are sandboxed now." : (r.lines || []).join(" \u00b7 ") || r.error || "it did not finish")
            : (r.ok ? "When the installer is done, restart Windows, then come back here and press Finish setup." : r.error || "could not start it");
        } catch (e) { note.textContent = e.message; }
        btn.disabled = false; if (finishing) renderSettings();
      };
      row.appendChild(btn); row.appendChild(note); sbc.appendChild(row);
    }
    // where things live
    const where = card("Your data", "everything you own lives here; the app itself holds none of it");
    line(where, "folder", d.home_dir || ""); line(where, "config", d.config_path || ""); line(where, "traces, usage, sessions", d.data_dir || ""); line(where, "attachments", d.uploads_dir || "");
    const wrow = document.createElement("div"); wrow.style.cssText = "display:flex;gap:10px;flex-wrap:wrap";
    if (api && api.open_folder) { const b = document.createElement("button"); b.type = "button"; b.className = "ghost-btn"; b.textContent = "Open folder"; b.onclick = () => api.open_folder(d.home_dir); wrow.appendChild(b); }
    const ex = document.createElement("button"); ex.type = "button"; ex.className = "ghost-btn"; ex.textContent = "Export everything (JSONL)"; ex.onclick = () => downloadApi("/api/export", "bytebunker-train.jsonl"); wrow.appendChild(ex);
    where.appendChild(wrow);
    // name
    const who = card("Name", "shown in the sidebar and stamped on exports");
    const user = inputEl("name"); user.value = (d.identity || {}).user || ""; const host = inputEl("machine"); host.value = (d.identity || {}).host || "";
    who.appendChild(formRow("name", user)); who.appendChild(formRow("machine", host));
    // rates
    const rt = card("Frontier-API equivalent", "the price per million tokens Usage compares your local tokens against");
    const rin = inputEl("input $/Mtok"); rin.type = "number"; rin.step = "0.01"; rin.value = (d.rates || {}).input ?? 3;
    const rout = inputEl("output $/Mtok"); rout.type = "number"; rout.step = "0.01"; rout.value = (d.rates || {}).output ?? 15;
    rt.appendChild(formRow("input, $ per million tokens", rin)); rt.appendChild(formRow("output, $ per million tokens", rout));
    const srow = document.createElement("div"); srow.style.cssText = "display:flex;gap:10px;align-items:center";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = "Save";
    const note = document.createElement("span"); note.className = "hint";
    save.onclick = async () => {
      try {
        const res = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user: user.value, host: host.value, rates: { input: parseFloat(rin.value), output: parseFloat(rout.value) } }) });
        const j = await res.json().catch(() => ({}));
        if (!res.ok || j.error) throw new Error(j.error || ("HTTP " + res.status));
        note.textContent = "saved";
        await refreshConfig();
        $("who-user").textContent = state.cfg.identity.user || "local";
        $("who-host").textContent = state.cfg.identity.host || "";
      } catch (e) { note.textContent = e.message; }
    };
    srow.appendChild(save); srow.appendChild(note); rt.appendChild(srow);
    // roles: what each kind of work runs on; role:fast anywhere a model goes
    const rc = card("Roles", "what each kind of work runs on: role:fast in a profile, a workflow, a job or bb -m. The court's master runs on big, its thinking roles on thinking, its minions on fast (a worker with an older harness keeps its own)");
    const roleHelp = {
      big: "the strongest model, for hard questions",
      fast: "a quick one, for small steps",
      vision: "one that reads images",
      thinking: "one that reasons before it answers",
      decision: "optional small fast router model that picks relevant tools & skills per turn (uses built-in zero-bloat matcher when unset)",
    };
    for (const role of ["big", "fast", "vision", "thinking", "decision"]) {
      const sel = document.createElement("select"); sel.className = "text-input";
      const o0 = document.createElement("option"); o0.value = ""; o0.textContent = "(none)"; sel.appendChild(o0);
      const cur = (d.roles || {})[role] || "";
      for (const id of (state.models || []).concat(cur && !(state.models || []).includes(cur) ? [cur] : [])) {
        const o = document.createElement("option"); o.value = id; o.textContent = id + ((state.models || []).includes(id) ? "" : "  (not served now)"); sel.appendChild(o);
      }
      sel.value = cur;
      sel.onchange = () => fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ roles: { [role]: sel.value } }) }).catch(() => {});
      rc.appendChild(formRow(role + " · " + roleHelp[role], sel));
    }
    state.roles = d.roles || {};
    // profiles: the settings a turn runs with (bb -p NAME, a workflow's, a job's)
    const pc = card("Profiles", "named turn settings: bb -p NAME, a workflow's profile, a job's");
    let pd = { profiles: {}, default: "Default" };
    try { pd = await (await fetch("/api/profiles")).json(); } catch (e) {}
    const profPost = async (payload) => {
      const r = await fetch("/api/profiles", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const x = await r.json(); if (!r.ok || x.error) throw new Error(x.error || ("HTTP " + r.status)); return x;
    };
    const profForm = (name, p) => {
      p = p || {};
      const f = document.createElement("div"); f.style.cssText = "display:flex;flex-direction:column;gap:8px;padding:10px;border:1px solid var(--border);border-radius:9px";
      const nm = inputEl("Careful"); nm.value = name || ""; if (name) nm.disabled = true;
      const ds = inputEl("what it is for"); ds.value = p.description || "";
      const ef = document.createElement("select"); ef.className = "text-input";
      for (const v of ["", "off", "low", "medium", "high", "max"]) { const o = document.createElement("option"); o.value = v; o.textContent = v || "(the model's default)"; ef.appendChild(o); }
      ef.value = p.effort || "";
      const mt = inputEl("max tokens: empty is Auto"); mt.type = "number"; mt.value = (p.params || {}).max_tokens || "";
      const md = document.createElement("select"); md.className = "text-input";
      const m0 = document.createElement("option"); m0.value = ""; m0.textContent = "(whatever is picked)"; md.appendChild(m0);
      for (const r of ["big", "fast", "vision", "thinking", "decision"]) { const o = document.createElement("option"); o.value = "role:" + r; o.textContent = "role: " + r + ((d.roles || {})[r] ? " (" + d.roles[r] + ")" : " (not set)"); md.appendChild(o); }
      for (const id of state.models || []) { const o = document.createElement("option"); o.value = id; o.textContent = id; md.appendChild(o); }
      md.value = p.model || "";
      const sy = textareaEl("standing instructions (optional)", 3); sy.value = p.system || "";
      const tp = textareaEl("tool rules, one per line:\nterminal__* = ask\nfs__read_* = allow\nweb__* = deny", 3);
      tp.value = Object.entries(p.tool_policy || {}).map(([k, v]) => k + " = " + v).join("\n");
      [formRow("name", nm), formRow("description", ds), formRow("effort", ef), formRow("max tokens", mt), formRow("model", md), formRow("system prompt", sy), formRow("tools", tp)].forEach((e) => f.appendChild(e));
      const r = document.createElement("div"); r.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
      const sv = document.createElement("button"); sv.type = "button"; sv.className = "solid-btn"; sv.textContent = "Save profile";
      const nt = document.createElement("span"); nt.className = "hint";
      sv.onclick = async () => {
        const policy = {};
        for (const line of tp.value.split("\n")) { const m = /^\s*(\S+)\s*=\s*(allow|ask|deny)\s*$/.exec(line); if (m) policy[m[1]] = m[2]; else if (line.trim()) { nt.textContent = "a tool rule is: pattern = allow, ask or deny"; return; } }
        const prof = { description: ds.value, effort: ef.value || null, model: md.value || null, system: sy.value || null, tool_policy: policy };
        if (mt.value) prof.params = { max_tokens: parseInt(mt.value, 10) };
        try { await profPost({ action: "save", name: nm.value.trim(), profile: prof }); renderSettings(); } catch (e) { nt.textContent = e.message; }
      };
      r.appendChild(sv); r.appendChild(nt); f.appendChild(r);
      return f;
    };
    for (const [n, p] of Object.entries(pd.profiles || {})) {
      const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:baseline;flex-wrap:wrap";
      const b = document.createElement("b"); b.textContent = n + (n === pd.default ? " (default)" : ""); b.style.fontSize = "12.5px";
      const sm = document.createElement("span"); sm.className = "hint"; sm.style.flex = "1";
      sm.textContent = [p.description, p.effort ? "effort " + p.effort : "", (p.params || {}).max_tokens ? fmtTok(p.params.max_tokens) + " tokens" : "", p.model || ""].filter(Boolean).join(" · ");
      row.appendChild(b); row.appendChild(sm);
      const mk = (label, fn) => { const x = document.createElement("button"); x.type = "button"; x.className = "linky"; x.textContent = label; x.onclick = fn; row.appendChild(x); };
      const slot = document.createElement("div");
      mk("edit", () => { slot.textContent = ""; slot.appendChild(profForm(n, p)); });
      if (n !== pd.default) mk("make default", async () => { try { await profPost({ action: "default", name: n }); renderSettings(); } catch (e) { showNotice(e.message); } });
      if (p.saved) mk(p.builtin ? "reset" : "delete", async () => {
        if (!(await askConfirm(p.builtin ? "Put " + n + " back as it shipped?" : "Delete profile " + n + "?", { danger: !p.builtin, okLabel: p.builtin ? "Reset" : "Delete" }))) return;
        try { await profPost({ action: "delete", name: n }); renderSettings(); } catch (e) { showNotice(e.message); }
      });
      pc.appendChild(row); pc.appendChild(slot);
    }
    const addSlot = document.createElement("div");
    const addBtn = document.createElement("button"); addBtn.type = "button"; addBtn.className = "ghost-btn"; addBtn.textContent = "＋ New profile";
    addBtn.onclick = () => { addSlot.textContent = ""; addSlot.appendChild(profForm(null)); };
    pc.appendChild(addBtn); pc.appendChild(addSlot);
    // where the Playground's turns run
    const ce = card("Chats", "where the Playground's turns run");
    const cl = document.createElement("label"); cl.style.cssText = "display:flex;gap:8px;align-items:flex-start;font-size:12.5px;color:var(--muted)";
    const cx = document.createElement("input"); cx.type = "checkbox"; cx.checked = serverRunner(); cx.id = "server-runner";
    cl.appendChild(cx); cl.appendChild(document.createTextNode("Run them on the server: a turn keeps going when the tab closes, the app and bb follow each other's turns live, and tools can ask before they run. Turned off, this tab runs them itself, as before 0.8."));
    cx.onchange = async () => {
      try { await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ features: { server_runner: cx.checked } }) }); } catch (e) {}
      await refreshConfig();
    };
    ce.appendChild(cl);
    const trl = document.createElement("label"); trl.style.cssText = "display:flex;gap:8px;align-items:flex-start;font-size:12.5px;color:var(--muted)";
    const trx = document.createElement("input"); trx.type = "checkbox"; trx.id = "smart-tool-routing"; trx.checked = (d.tool_routing || "smart") !== "all";
    trl.appendChild(trx);
    trl.appendChild(document.createTextNode("Zero-bloat smart tool routing: keep prompts fast by loading sandboxed Bash + pinned/relevant tools and an on-demand loader (bb__use_tools) instead of sending every MCP schema on every turn. Uses role:decision when set."));
    trx.onchange = async () => {
      try { await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tool_routing: trx.checked ? "smart" : "all" }) }); } catch (e) {}
      await refreshConfig();
    };
    ce.appendChild(trl);
    // the terminal: bb runs on this same server; its chats show up in Sessions
    const cli = card("Command line", "bb: chat, agents and jobs from a terminal, on this same server");
    const crow = document.createElement("div"); crow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const cb = document.createElement("button"); cb.type = "button"; cb.className = "ghost-btn"; cb.textContent = "Install command-line tool";
    const cn = document.createElement("span"); cn.className = "hint";
    cb.onclick = async () => {
      cn.textContent = "writing\u2026";
      try {
        const r = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "install_cli" }) });
        const x = await r.json(); if (!r.ok || x.error) throw new Error(x.error || ("HTTP " + r.status));
        cn.textContent = "installed: " + x.written.join(", ") + (x.skipped.length ? " \u00b7 not written: " + x.skipped.join("; ") : "") + (x.hint ? " \u00b7 " + x.hint : " \u00b7 try: bb \"hello\"");
      } catch (e) { cn.textContent = e.message; }
    };
    crow.appendChild(cb); crow.appendChild(cn); cli.appendChild(crow);
    const kl = document.createElement("label"); kl.style.cssText = "display:flex;gap:8px;align-items:flex-start;font-size:12.5px;color:var(--muted)";
    const kx = document.createElement("input"); kx.type = "checkbox"; kx.checked = !!d.keep_running;
    kl.appendChild(kx); kl.appendChild(document.createTextNode("Keep the server running in the background. Otherwise a server bb started leaves after 30 idle minutes, and the next bb starts it again."));
    kx.onchange = () => fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_running: kx.checked }) }).catch(() => {});
    cli.appendChild(kl);
    // updates: only when asked (or at start, if turned on): the app does not phone home on its own
    if (d.desktop) {
      const up = card("Updates", "ByteBunker " + (d.version || "") + " \u00b7 GitHub is asked only when you press the button");
      const urow = document.createElement("div"); urow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
      const ub = document.createElement("button"); ub.type = "button"; ub.className = "ghost-btn"; ub.textContent = "Check for updates";
      const wn = document.createElement("button"); wn.type = "button"; wn.className = "ghost-btn"; wn.textContent = "What's new";
      const un = document.createElement("span"); un.className = "hint";
      urow.appendChild(ub); urow.appendChild(wn); urow.appendChild(un); up.appendChild(urow);
      const detail = document.createElement("div"); detail.style.cssText = "display:flex;flex-direction:column;gap:8px"; up.appendChild(detail);
      const sl = document.createElement("label"); sl.className = "hint"; sl.style.cssText = "display:flex;gap:8px;align-items:center";
      const sx = document.createElement("input"); sx.type = "checkbox"; sx.checked = !!d.update_check_at_start;
      sl.appendChild(sx); sl.appendChild(document.createTextNode("Check for a newer version when ByteBunker starts"));
      sx.onchange = () => fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ update_check_at_start: sx.checked }) }).catch(() => {});
      up.appendChild(sl);
      ub.onclick = () => checkUpdate(un, detail);
      wn.onclick = () => showWhatsNew();
    }
    settingsTab(state.settingsTab);
  }
  // Settings in four tabs; each card names its tab by its title
  const SETTINGS_TABS = [["general", "General"], ["models", "Models & chats"], ["sandbox", "Sandbox"], ["cli", "Command line"]];
  const SETTINGS_TAB_OF = { "Name": "general", "Your data": "general", "Updates": "general", "Frontier-API equivalent": "general",
    "Roles": "models", "Profiles": "models", "Chats": "models", "Command sandbox": "sandbox", "Command line": "cli" };
  try { state.settingsTab = localStorage.getItem("bb.settingsTab") || "general"; } catch (e) { state.settingsTab = "general"; }
  function settingsTab(tab) {
    if (!SETTINGS_TABS.some(([k]) => k === tab)) tab = "general";
    state.settingsTab = tab;
    try { localStorage.setItem("bb.settingsTab", tab); } catch (e) {}
    for (const b of document.querySelectorAll("#settings-tabs button")) b.classList.toggle("on", b.dataset.stab === tab);
    for (const c of document.querySelectorAll("#settings-box > .card")) c.hidden = c.dataset.stab !== tab;
  }

  /* ---------------- updates and what's new ---------------- */
  const mb = (n) => ((n || 0) / 1048576).toFixed(1) + " MB";
  async function checkUpdate(note, detail) {
    note.textContent = "asking GitHub\u2026"; detail.textContent = "";
    let r;
    try {
      const resp = await fetch("/api/update/check"); r = await resp.json();
      if (!resp.ok) throw new Error(r.error || ("HTTP " + resp.status));
    } catch (e) { note.textContent = "could not check: " + e.message; return; }
    if (r.none_published) { note.textContent = "no published release yet"; return; }
    if (!r.newer) { note.textContent = "you have the latest (" + r.current + ")"; return; }
    note.textContent = "ByteBunker " + r.latest + " is available (you have " + r.current + ")";
    updateChip(r);
    const notes = document.createElement("div"); notes.style.cssText = "border:1px solid var(--border);border-radius:9px;padding:10px 14px;max-height:340px;overflow:auto";
    notes.appendChild(helpDom(r.notes || "This release has no notes."));
    detail.appendChild(notes);
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const prog = document.createElement("span"); prog.className = "hint";
    if (r.can_update) {
      const b = document.createElement("button"); b.type = "button"; b.className = "solid-btn"; b.textContent = "Install " + r.latest + " and restart";
      b.onclick = () => updateDialog(r);
      row.appendChild(b);
    } else if (r.why_not) {
      prog.textContent = r.why_not;
    }
    if (r.page) { const a = document.createElement("button"); a.type = "button"; a.className = "linky"; a.textContent = "release page"; a.onclick = () => openOut(r.page); row.appendChild(a); }
    row.appendChild(prog); detail.appendChild(row);
  }
  /* the sidebar's version chip: click to check; it lights up when a newer version is out */
  let updateKnown = null;
  function updateChip(r, current) {
    const chip = $("update-chip");
    if (r && r.newer) updateKnown = r;
    chip.hidden = false;
    chip.classList.toggle("newer", !!(updateKnown && updateKnown.newer));
    $("update-chip-text").textContent = updateKnown && updateKnown.newer
      ? "Update to " + updateKnown.latest : "ByteBunker " + (current || (r && r.current) || "");
    chip.title = updateKnown && updateKnown.newer ? "Install " + updateKnown.latest + " and restart" : "Check for a newer ByteBunker";
  }
  async function checkForUpdates() {
    if (updateKnown && updateKnown.newer) return updateDialog(updateKnown);
    const chip = $("update-chip"); const was = $("update-chip-text").textContent;
    chip.disabled = true; $("update-chip-text").textContent = "Checking\u2026";
    let r = null;
    try { const resp = await fetch("/api/update/check"); r = await resp.json(); if (!resp.ok) throw new Error(r.error || "HTTP " + resp.status); }
    catch (e) { r = { error: e.message }; }
    chip.disabled = false; $("update-chip-text").textContent = was;
    if (r.newer) updateChip(r);
    updateDialog(r);
  }
  $("update-chip").onclick = checkForUpdates;

  // Install and restart: the notes, then download, check, install and restart with a progress bar;
  // the page waits for the new version to answer and reloads into it
  function updateDialog(r) {
    if ($("update-dialog")) return;
    const wrap = document.createElement("div"); wrap.id = "update-dialog"; wrap.className = "palette-wrap";
    const box = document.createElement("div"); box.className = "palette update-box"; wrap.appendChild(box);
    const close = () => wrap.remove();
    wrap.onclick = (e) => { if (e.target === wrap && !busy) close(); };
    let busy = false;
    const h = document.createElement("h2"); box.appendChild(h);
    const sub = document.createElement("div"); sub.className = "hint"; box.appendChild(sub);
    if (r.error || r.none_published || !r.newer) {
      h.textContent = r.error ? "Could not check for updates" : "You have the latest";
      sub.textContent = r.error ? r.error : r.none_published ? "No release is published yet." : "ByteBunker " + (r.current || "") + " is the newest version.";
      const row = document.createElement("div"); row.className = "update-actions";
      const ok = document.createElement("button"); ok.type = "button"; ok.className = "ghost-btn"; ok.textContent = "Close"; ok.onclick = close;
      const wn = document.createElement("button"); wn.type = "button"; wn.className = "linky"; wn.textContent = "What's new"; wn.onclick = () => { close(); showWhatsNew(); };
      row.appendChild(wn); row.appendChild(ok); box.appendChild(row);
      document.body.appendChild(wrap); ok.focus();
      return;
    }
    h.textContent = "ByteBunker " + r.latest + " is ready";
    sub.textContent = "You have " + r.current + ". Installing takes a moment; ByteBunker restarts by itself, and your chats, settings and runs stay as they are.";
    const notes = document.createElement("div"); notes.className = "update-notes"; notes.appendChild(helpDom(r.notes || "This release has no notes.")); box.appendChild(notes);
    const steps = document.createElement("ol"); steps.className = "update-steps";
    const names = [["download", "Download"], ["verify", "Check"], ["unpack", "Install"], ["ready", "Restart"]];
    const li = {};
    for (const [k, t] of names) { const x = document.createElement("li"); x.textContent = t; li[k] = x; steps.appendChild(x); }
    const bar = document.createElement("div"); bar.className = "update-bar"; const fill = document.createElement("div"); bar.appendChild(fill);
    const status = document.createElement("div"); status.className = "hint update-status";
    const row = document.createElement("div"); row.className = "update-actions";
    const later = document.createElement("button"); later.type = "button"; later.className = "ghost-btn"; later.textContent = "Later"; later.onclick = close;
    const go = document.createElement("button"); go.type = "button"; go.className = "solid-btn"; go.id = "update-install";
    go.textContent = r.can_update ? "Install and restart" : "Open the release page";
    if (r.page) { const rp = document.createElement("button"); rp.type = "button"; rp.className = "linky"; rp.textContent = "release page"; rp.onclick = () => openOut(r.page); row.appendChild(rp); }
    row.appendChild(later); row.appendChild(go);
    if (!r.can_update && r.why_not) status.textContent = r.why_not;
    if (r.can_update) { box.appendChild(steps); box.appendChild(bar); }
    box.appendChild(status); box.appendChild(row);
    document.body.appendChild(wrap); go.focus();
    const phase = (k) => {
      let past = true;
      for (const [n] of names) { li[n].className = n === k ? "on" : past ? "done" : ""; if (n === k) past = false; }
    };
    go.onclick = async () => {
      if (!r.can_update) { if (r.page) openOut(r.page); return; }
      busy = true; go.disabled = true; later.disabled = true; wrap.classList.add("busy"); box.classList.add("running");
      phase("download"); status.textContent = "Downloading\u2026";
      try {
        const resp = await fetch("/api/update/apply", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        if (!resp.ok) { let e = {}; try { e = await resp.json(); } catch (x) {} throw new Error(e.error || "could not start the update (HTTP " + resp.status + ")"); }
        const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "", ready = null;
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const parts = buf.split("\n"); buf = parts.pop();
          for (const ln of parts) {
            if (!ln.startsWith("data:")) continue;
            let o; try { o = JSON.parse(ln.slice(5).trim()); } catch (e) { continue; }
            if (o.error) throw new Error(o.error);
            if (o.phase === "download") {
              phase("download");
              const pct = o.total ? Math.round(100 * o.got / o.total) : 0;
              fill.style.width = (o.total ? pct * 0.8 : 10) + "%";
              status.textContent = "Downloading " + mb(o.got) + (o.total ? " of " + mb(o.total) : "");
            } else if (o.phase === "verify") { phase("verify"); fill.style.width = "84%"; status.textContent = "Checking the download against its checksum\u2026"; }
            else if (o.phase === "unpack") { phase("unpack"); fill.style.width = "92%"; status.textContent = "Installing\u2026"; }
            else if (o.phase === "ready") { ready = o; }
          }
        }
        if (!ready) throw new Error("the update ended without finishing");
        phase("ready"); fill.style.width = "100%";
        status.textContent = "Restarting into " + ready.version + "\u2026";
        restartInto(ready.version, status);
      } catch (e) {
        busy = false; go.disabled = false; later.disabled = false; wrap.classList.remove("busy"); box.classList.remove("running");
        status.textContent = "The update stopped: " + e.message + ". Nothing changed; you can try again.";
        go.textContent = "Try again";
      }
    };
  }
  function restartInto(version, status) {
    const api = window.pywebview && window.pywebview.api;
    setTimeout(() => { if (api && api.quit_for_update) api.quit_for_update(); }, 700);
    // a browser tab (or a window that outlives the swap) waits for the new version, then reloads into it
    const t0 = Date.now();
    const poll = async () => {
      try {
        const h = await (await fetch("/api/hello", { cache: "no-store" })).json();
        if (h.version === version) { location.reload(); return; }
      } catch (e) {}
      if (Date.now() - t0 > 120000) { status.textContent = "ByteBunker " + version + " is installed. If it did not open by itself, open ByteBunker again."; return; }
      setTimeout(poll, 1500);
    };
    setTimeout(poll, 2500);
  }

  async function showWhatsNew() {
    let d = { sections: [] };
    try { d = await (await fetch("/api/changelog")).json(); } catch (e) {}
    const body = $("help-body"); body.textContent = "";
    const h = document.createElement("h2"); h.textContent = "What's new"; h.style.cssText = "font-size:15px;margin:0 0 6px"; body.appendChild(h);
    if (!(d.sections || []).length) { const e = document.createElement("div"); e.className = "hint"; e.textContent = "This build has no changelog."; body.appendChild(e); }
    for (const sec of d.sections || []) {
      const t = document.createElement("h2"); t.style.cssText = "font-size:14px;margin:14px 0 2px";
      t.textContent = sec.version + (sec.date ? "  \u00b7  " + sec.date : "") + (sec.version === d.current ? "  \u00b7  this version" : "");
      body.appendChild(t); body.appendChild(helpDom(sec.body));
    }
    showHelp();
  }
  function appBanner(build, onDismiss) {
    const t = $("app-banner-text"); t.textContent = ""; build(t);
    $("app-banner").hidden = false;
    $("app-banner-close").onclick = () => { $("app-banner").hidden = true; if (onDismiss) onDismiss(); };
  }
  async function updateNotices() {
    let s = {};
    try { s = await (await fetch("/api/settings")).json(); } catch (e) { return; }
    if (!s.desktop) return;
    updateChip(null, s.version);
    const seen = () => fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "update_seen" }) }).catch(() => {});
    const link = (text, fn) => { const a = document.createElement("button"); a.type = "button"; a.className = "linky"; a.textContent = text; a.onclick = fn; return a; };
    if (s.updated) {
      appBanner((t) => { t.appendChild(document.createTextNode("Updated to ByteBunker " + s.updated.to + ". ")); t.appendChild(link("See what's new", showWhatsNew)); }, seen);
    } else if (s.update_failed) {
      appBanner((t) => {
        t.appendChild(document.createTextNode("The update to " + s.update_failed.to + " did not finish (" + s.update_failed.why + "); this is still " + s.version + ". "));
        if (s.update_failed.page) t.appendChild(link("release page", () => openOut(s.update_failed.page)));
      }, seen);
    } else if (s.update_check_at_start) {
      try {
        const r = await (await fetch("/api/update/check")).json();
        if (r.newer) {
          updateChip(r);
          appBanner((t) => { t.appendChild(document.createTextNode("ByteBunker " + r.latest + " is available. ")); t.appendChild(link("Install and restart", () => updateDialog(r))); }, null);
        }
      } catch (e) {}
    }
  }

  /* ---------------- gateways ---------------- */
  function openOut(u) {
    let parsed;
    try { parsed = new URL(u, location.href); } catch (e) { return; }
    if (!["https:", "http:", "mailto:"].includes(parsed.protocol)) return;
    const abs = parsed.href;
    const api = window.pywebview && window.pywebview.api;
    if (api && api.open_external) return api.open_external(abs);
    window.open(abs, "_blank", "noopener,noreferrer");
  }
  async function downloadApi(path, fallbackName) {
    const isDesktop = !!(window.pywebview && window.pywebview.api);
    try {
      if (isDesktop && path.startsWith("/api/export")) {
        const u = new URL(path, location.href);
        const body = {};
        u.searchParams.forEach((v, k) => { body[k] = v; });
        const r = await fetch("/api/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const d = await r.json();
        if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
        appBanner((t) => { t.textContent = "Saved " + (d.examples === 1 ? "1 example" : d.examples + " examples") + " to " + d.path; }, null);
        return;
      }
      if (isDesktop && path.startsWith("/api/uploads/")) {
        const r = await fetch("/api/upload", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "download", url: path }) });
        const d = await r.json();
        if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
        appBanner((t) => { t.textContent = "Saved to " + d.path; }, null);
        return;
      }
      const r = await fetch(path);
      if (!r.ok) {
        let msg = "HTTP " + r.status;
        try { const d = await r.json(); if (d && d.error) msg = d.error; } catch (e) {}
        throw new Error(msg);
      }
      let fname = fallbackName || "download";
      const cd = r.headers.get("Content-Disposition") || "";
      const m = /filename="([^"]+)"/.exec(cd);
      if (m && m[1]) fname = m[1];
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = fname;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) {
      showNotice("Could not download: " + e.message);
    }
  }
  function previewImage(src, name) {
    if ($("preview-dialog")) $("preview-dialog").remove();
    const wrap = document.createElement("div"); wrap.id = "preview-dialog"; wrap.className = "palette-wrap";
    const box = document.createElement("div"); box.className = "palette update-box";
    box.style.cssText = "max-width:min(92vw,1080px);width:auto;display:flex;flex-direction:column;gap:10px";
    const onKey = (ev) => { if (ev.key === "Escape") close(); };
    const close = () => { document.removeEventListener("keydown", onKey); wrap.remove(); };
    document.addEventListener("keydown", onKey);
    wrap.onclick = (e) => { if (e.target === wrap) close(); };
    const head = document.createElement("div"); head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:12px";
    const title = document.createElement("b"); title.className = "mono"; title.style.fontSize = "13px"; title.textContent = name || "Image preview";
    const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;align-items:center";
    if (src && src.startsWith("/api/uploads/")) {
      const dl = document.createElement("button"); dl.type = "button"; dl.className = "ghost-btn"; dl.textContent = "Save";
      dl.onclick = () => downloadApi(src, name || "image");
      acts.appendChild(dl);
    }
    const cls = document.createElement("button"); cls.type = "button"; cls.className = "ghost-btn"; cls.textContent = "Close"; cls.onclick = close;
    acts.appendChild(cls); head.append(title, acts);
    const img = document.createElement("img"); img.src = src; img.alt = name || "";
    img.style.cssText = "max-width:100%;max-height:76vh;object-fit:contain;border-radius:6px;align-self:center";
    box.append(head, img); wrap.appendChild(box); document.body.appendChild(wrap);
  }
  async function previewArchive(archiveId) {
    if ($("preview-dialog")) $("preview-dialog").remove();
    const wrap = document.createElement("div"); wrap.id = "preview-dialog"; wrap.className = "palette-wrap";
    const box = document.createElement("div"); box.className = "palette update-box";
    box.style.cssText = "max-width:min(92vw,860px);width:860px;display:flex;flex-direction:column;gap:10px";
    const onKey = (ev) => { if (ev.key === "Escape") close(); };
    const close = () => { document.removeEventListener("keydown", onKey); wrap.remove(); };
    document.addEventListener("keydown", onKey);
    wrap.onclick = (e) => { if (e.target === wrap) close(); };
    const head = document.createElement("div"); head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:12px";
    const title = document.createElement("b"); title.className = "mono"; title.style.fontSize = "13px"; title.textContent = "Archive · " + archiveId + ".md";
    const pre = document.createElement("pre"); pre.className = "skill-body";
    pre.style.cssText = "max-height:72vh;overflow:auto;white-space:pre-wrap;margin:0";
    pre.textContent = "Loading…";
    const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;align-items:center";
    acts.appendChild(copyBtn(() => pre.textContent));
    const cls = document.createElement("button"); cls.type = "button"; cls.className = "ghost-btn"; cls.textContent = "Close"; cls.onclick = close;
    acts.appendChild(cls); head.append(title, acts);
    box.append(head, pre); wrap.appendChild(box); document.body.appendChild(wrap);
    try {
      const r = await fetch("/api/archive/" + encodeURIComponent(archiveId) + ".md");
      pre.textContent = r.ok ? await r.text() : ("Could not load archive (HTTP " + r.status + ").");
    } catch (e) {
      pre.textContent = "Could not load archive: " + e.message;
    }
  }
  function gatewayEditor(g) {
    const pane = $("gateways-detail"); pane.textContent = "";
    const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b></b><span class="src mono">changes apply at once; the key is stored in this app\u2019s settings on this computer</span></div>';
    h.querySelector("b").textContent = "Edit " + g.name; pane.appendChild(h);
    const nm = inputEl("name"); nm.value = g.name;
    const url = inputEl("http://host:port/v1"); url.value = g.url;
    const key = inputEl(g.has_key ? "a key is set \u2014 type to replace, or clear below" : "API key (optional)"); key.type = "password";
    const clear = document.createElement("input"); clear.type = "checkbox";
    const clearRow = document.createElement("label"); clearRow.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)"; clearRow.appendChild(clear); clearRow.appendChild(document.createTextNode("remove the stored key"));
    const kind = document.createElement("select"); kind.className = "text-input";
    for (const k of ["", "litellm", "vllm", "ollama", "lmstudio", "llama.cpp", "openai-compatible"]) { const o = document.createElement("option"); o.value = k; o.textContent = k || "(detect)"; kind.appendChild(o); }
    kind.value = g.kind || "";
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = "Save";
    const note = document.createElement("span"); note.className = "hint";
    save.onclick = async () => {
      const body = { action: "update", name: g.name, url: url.value.trim(), kind: kind.value };
      if (nm.value.trim() && nm.value.trim() !== g.name) body.new_name = nm.value.trim();
      if (key.value) body.key = key.value; else if (clear.checked) body.key = "";
      save.disabled = true;
      try { await gwPost(body); note.textContent = "saved"; renderGateways(); afterGatewayChange(); } catch (e) { note.textContent = e.message; save.disabled = false; }
    };
    row.appendChild(save); row.appendChild(note);
    [formRow("name", nm), formRow("address", url), formRow("key", key), clearRow, formRow("kind", kind), row].forEach((e) => pane.appendChild(e));
  }
  async function refreshConfig() {
    try { state.cfg = await (await fetch("/api/config")).json(); } catch (e) {}
    updateFirstRun();
    showWarnings();
  }
  // what happened to config.json (migrated, unreadable, kept aside): once per message
  const seenWarnings = new Set();
  function showWarnings() {
    const fresh = ((state.cfg && state.cfg.warnings) || []).filter((w) => !seenWarnings.has(w));
    if (!fresh.length) return;
    $("app-banner-text").textContent = fresh.join(" ");
    $("app-banner").hidden = false;
    $("app-banner-close").onclick = () => { fresh.forEach((w) => seenWarnings.add(w)); $("app-banner").hidden = true; };
  }
  onLive("config", () => refreshConfig());
  function updateFirstRun() {
    const none = !((state.cfg && state.cfg.gateways) || []).length;
    $("first-run").hidden = !none;
    $("starter-chips").hidden = none;
    if (none && !state._checkedSetupRun) {
      state._checkedSetupRun = true;
      fetch("/api/setup").then((r) => r.json()).then((d) => {
        const w = d && d.wizard;
        if (w && (w.run || w.state === "stopped" || w.state === "error")) openFirstRunSetup();
      }).catch(() => {});
    }
  }
  async function openFirstRunSetup() {
    const host = $("first-run-wizard");
    if (!host) return;
    host.hidden = false;
    host.textContent = "Checking this computer\u2026";
    let w = {};
    try {
      const d = await (await fetch("/api/setup?wizard=1")).json();
      w = d.wizard || {};
    } catch (e) {
      host.textContent = "Could not inspect this computer: " + e.message;
      return;
    }
    host.textContent = "";
    const here = w.here || {};
    const title = document.createElement("div");
    title.style.cssText = "display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap";
    const tb = document.createElement("b");
    tb.style.fontSize = "13.5px";
    tb.textContent = "Set up ByteBunker on this computer";
    const hw = document.createElement("span");
    hw.className = "hint mono";
    hw.textContent = here.description || "this computer";
    title.append(tb, hw);
    host.appendChild(title);
    if (here.platform === "unsupported") {
      const why = document.createElement("div");
      why.className = "hint";
      why.textContent = (here.why_not || "This computer has no supported GPU for dgx-serve.") + " You can still pair a remote GPU machine on Deploy or connect an engine on Gateways.";
      const depBtn = document.createElement("button");
      depBtn.type = "button"; depBtn.className = "ghost-btn"; depBtn.textContent = "Open Deploy (remote machines)";
      depBtn.onclick = () => go("recipes");
      host.append(why, depBtn);
      return;
    }
    const recs = w.recipes || [];
    // a recipe can be chosen when it is not known to be too big for this computer's memory or its disk
    const usable = (r) => r.fits !== false && r.disk_ok !== false;
    if (!w.suggested && !w.run) {
      // nothing fits both: the first one listed is never offered in its place
      const none = document.createElement("div");
      none.className = "hint";
      none.textContent = "No recipe is known to fit this computer's memory and free disk" + (here.disk_free_gb != null ? " (" + here.disk_free_gb + " GB free)" : "") + ". Deploy lists them all, and serves on your other machines.";
      const depBtn = document.createElement("button");
      depBtn.type = "button"; depBtn.className = "ghost-btn"; depBtn.textContent = "Open Deploy";
      depBtn.onclick = () => go("recipes");
      host.append(none, depBtn);
      return;
    }
    const pickRow = document.createElement("div");
    pickRow.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const pickLab = document.createElement("span");
    pickLab.className = "hint";
    pickLab.textContent = "Model:";
    const sel = document.createElement("select");
    sel.className = "text-input";
    sel.id = "setup-recipe-select";
    sel.style.cssText = "flex:1;min-width:200px";
    for (const r of recs) {
      const o = document.createElement("option");
      o.value = r.name;
      const sz = r.weights_gb ? r.weights_gb.toFixed(1) + " GB" : "size ?";
      const fit = r.fits === true ? "fits" : r.fits === false ? "too big" : "check fit";
      o.textContent = r.name + "  \u00b7  " + sz + "  \u00b7  " + fit + (r.disk_ok === false ? "  \u00b7  not enough free disk" : "");
      o.disabled = !usable(r);
      sel.appendChild(o);
    }
    // the one chosen before when it can still be served here, else the suggestion; never just the first in the list
    const pick = recs.find((r) => r.name === w.recipe && usable(r)) || w.suggested;
    sel.value = pick ? pick.name : "";
    pickRow.append(pickLab, sel);
    host.appendChild(pickRow);

    const stepList = document.createElement("ol");
    stepList.className = "setup-steps";
    const stepNodes = {};
    for (const s of (w.steps || [])) {
      const li = document.createElement("li");
      const mk = document.createElement("span"); mk.className = "mk";
      const tx = document.createElement("span"); tx.textContent = s.title;
      const dt = document.createElement("span"); dt.className = "dt";
      li.append(mk, tx, dt);
      stepNodes[s.id] = { mk, dt };
      stepList.appendChild(li);
    }
    const syncStep = (id, status, detail) => {
      const n = stepNodes[id];
      if (!n) return;
      n.mk.textContent = status === "done" ? "\u2713" : status === "running" ? "\u25cf" : status === "failed" ? "\u2717" : "\u25cb";
      n.mk.style.color = status === "done" ? "var(--ok)" : status === "running" ? "var(--accent)" : status === "failed" ? "var(--err)" : "var(--faint)";
      n.dt.textContent = detail ? "\u00b7 " + detail : "";
    };
    (w.steps || []).forEach((s) => syncStep(s.id, s.status, s.detail));
    host.appendChild(stepList);

    const acts = document.createElement("div");
    acts.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const runBtn = document.createElement("button");
    runBtn.type = "button"; runBtn.className = "solid-btn"; runBtn.id = "setup-go-btn";
    runBtn.textContent = (w.state === "stopped" || w.state === "error") ? "Resume setup" : "Set it all up";
    const stopBtn = document.createElement("button");
    stopBtn.type = "button"; stopBtn.className = "ghost-btn danger"; stopBtn.textContent = "Stop"; stopBtn.hidden = true;
    const otherBtn = document.createElement("button");
    otherBtn.type = "button"; otherBtn.className = "ghost-btn"; otherBtn.textContent = "Find my other machines";
    otherBtn.onclick = () => go("recipes");
    const statusNote = document.createElement("span");
    statusNote.className = "hint";
    if (w.error) statusNote.textContent = w.error;
    acts.append(runBtn, stopBtn, otherBtn, statusNote);
    host.appendChild(acts);

    const logDet = document.createElement("details");
    const logSum = document.createElement("summary"); logSum.className = "hint"; logSum.style.cursor = "pointer"; logSum.textContent = "Setup log";
    const logPre = document.createElement("pre"); logPre.className = "skill-body"; logPre.style.cssText = "max-height:180px;overflow:auto;white-space:pre-wrap;margin-top:6px";
    logDet.append(logSum, logPre);
    logDet.hidden = true;
    host.appendChild(logDet);

    let activeRun = w.run || null;
    stopBtn.onclick = () => {
      if (activeRun) fetch("/api/runs/" + encodeURIComponent(activeRun) + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
    };

    const handleFrame = async (o) => {
      if (o.run) { activeRun = o.run; stopBtn.hidden = false; runBtn.disabled = true; sel.disabled = true; }
      if (o.step) syncStep(o.step, o.status, o.detail);
      if (o.line != null) { logDet.hidden = false; logPre.textContent += o.line + "\n"; logPre.scrollTop = logPre.scrollHeight; }
      if (o.error) { statusNote.textContent = o.error; logDet.hidden = false; logPre.textContent += "error: " + o.error + "\n"; }
      if (o.setup_done) {
        const ev = o.setup_done.eval;
        const sc = ev && ev.total ? " \u00b7 maths check " + ev.passed + "/" + ev.total : "";
        await afterGatewayChange();
        appBanner((t) => {
          t.appendChild(document.createTextNode("Ready: serving " + o.setup_done.model + sc + ". "));
          const mLink = document.createElement("button"); mLink.type = "button"; mLink.className = "linky"; mLink.textContent = "Find my other machines";
          mLink.onclick = () => go("recipes");
          t.appendChild(mLink);
        }, null);
      }
      if (o.phase === "done") {
        stopBtn.hidden = true; runBtn.disabled = false; sel.disabled = false; activeRun = null;
        if (o.exit !== 0) runBtn.textContent = "Resume setup";
      }
    };

    if (activeRun) {
      logDet.hidden = false; stopBtn.hidden = false; runBtn.disabled = true; sel.disabled = true;
      attachDataFrames(activeRun, handleFrame);
    }

    runBtn.onclick = async () => {
      const chosenName = sel.value || "";
      const chosenObj = recs.find((r) => r.name === chosenName) || {};
      // what this computer serves now, asked again at the click: the page may have been open a while
      let serving = w.serving || "";
      statusNote.textContent = "checking what this computer serves\u2026";
      try { serving = ((await (await fetch("/api/setup?wizard=1")).json()).wizard || {}).serving || ""; } catch (e) {}
      statusNote.textContent = "";
      const stops = serving && serving !== chosenName ? serving : "";
      let approved = w.approved_recipe === chosenName && !!chosenName;
      if ((!approved || stops) && chosenName) {
        const sz = chosenObj.weights_gb ? chosenObj.weights_gb.toFixed(1) + " GB" : "its model weights";
        const ok = await askConfirm(
          "Download " + sz + " and serve " + chosenName + " on this computer?" +
          (stops ? "\n\n" + stops + " is serving on this computer now: it will be stopped, and chats using it stop answering." : "") +
          "\n\nByteBunker will install dgx-serve if needed, serve " + chosenName + ", connect it to the Playground, and run 10 quick maths tests.",
          { title: (stops ? "Stop " + stops + ", download" : "Download") + " & serve " + chosenName, okLabel: stops ? "Stop " + stops + " & serve" : "Download & serve" }
        );
        if (!ok) return;
        approved = true;
      }
      runBtn.disabled = true; sel.disabled = true; statusNote.textContent = "starting\u2026";
      try {
        // replace names what the person agreed to stop: the server goes on only when that is what serves
        await postFrames("/api/setup", { action: "auto", recipe: chosenName, approved, replace: stops }, handleFrame);
      } catch (e) {
        statusNote.textContent = e.message;
        stopBtn.hidden = true; runBtn.disabled = false; sel.disabled = false;
      }
    };
  }
  async function attachDataFrames(rid, onObj) {
    try {
      const resp = await fetch("/api/runs/" + encodeURIComponent(rid) + "/events?format=data");
      if (!resp.ok) return;
      const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n"); buf = parts.pop();
        for (const ln of parts) {
          if (!ln.startsWith("data:")) continue;
          let o; try { o = JSON.parse(ln.slice(5).trim()); } catch (e) { continue; }
          await onObj(o);
        }
      }
    } catch (e) {}
  }
  if ($("first-run-setup")) $("first-run-setup").onclick = openFirstRunSetup;
  $("first-run-find").onclick = () => { state.autoDiscover = true; go("gateways"); };
  $("first-run-add").onclick = () => { state.focusAddGateway = true; go("gateways"); };
  async function afterGatewayChange() { await refreshConfig(); await loadModels(); }
  async function gwPost(payload) {
    const r = await fetch("/api/gateways", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status)); return d;
  }
  async function renderGateways() {
    let d = { gateways: [], models: 0 };
    try { d = await (await fetch("/api/gateways")).json(); } catch (e) {}
    const left = $("gateways-left"); left.textContent = "";
    const up = d.gateways.filter((g) => g.ok).length;
    $("gateways-sub").textContent = d.gateways.length + " configured \u00b7 " + up + " reachable \u00b7 " + plural(d.models, "model");
    for (const g of d.gateways) {
      const card = document.createElement("div"); card.className = "card"; card.style.gap = "8px"; if (!g.enabled) card.style.opacity = ".6";
      const head = document.createElement("div"); head.className = "skill-head";
      head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div><span class="pill"><span class="d"></span><span class="pt"></span></span>';
      head.querySelector("b").textContent = g.name;
      head.querySelector(".src").textContent = g.url + (g.kind ? "  \u00b7  " + g.kind : "") + (g.has_key ? "  \u00b7  key set" : "  \u00b7  no key");
      head.querySelector(".pt").textContent = !g.enabled ? "disabled" : g.ok ? plural(g.models.length, "model") + " \u00b7 " + g.ms + " ms" : "unreachable";
      if (!g.ok) head.querySelector(".pill").style.opacity = ".6";
      card.appendChild(head);
      if (g.error) { const e = document.createElement("div"); e.className = "hint"; e.style.color = "var(--err)"; e.textContent = g.error; card.appendChild(e); }
      const ml = document.createElement("div"); ml.className = "skill-tags mono"; ml.textContent = g.models.length ? g.models.slice(0, 12).join(", ") + (g.models.length > 12 ? " +" + (g.models.length - 12) : "") : ""; card.appendChild(ml);
      const lv = document.createElement("div"); lv.className = "mono gw-live"; lv.dataset.gw = g.name; lv.style.cssText = "font-size:11.5px;color:var(--muted)"; card.appendChild(lv);
      const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;align-items:center";
      const mk = (label, cls, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; b.onclick = fn; acts.appendChild(b); };
      mk(g.enabled ? "Disable" : "Enable", "ghost-btn", async () => { try { await gwPost({ action: "toggle", name: g.name }); } catch (e) { showNotice(e.message); } renderGateways(); afterGatewayChange(); });
      mk("Edit", "ghost-btn", () => gatewayEditor(g));
      mk("Remove", "ghost-btn danger", async () => { if (!(await askConfirm("Remove gateway " + g.name + "?", { danger: true, okLabel: "Remove" }))) return; try { await gwPost({ action: "remove", name: g.name }); } catch (e) { showNotice(e.message); } renderGateways(); afterGatewayChange(); });
      card.appendChild(acts); left.appendChild(card);
    }
    // the two buttons at the top right open these forms (the add form is open while there is no gateway yet)
    const closeIn = (card) => { const b = document.createElement("button"); b.type = "button"; b.className = "ghost-btn"; b.textContent = "Close"; b.onclick = () => { card.hidden = true; }; card.querySelector(".skill-head").appendChild(b); };
    // add by address
    const add = document.createElement("div"); add.className = "card"; add.style.gap = "8px"; add.id = "gw-add";
    add.innerHTML = '<div class="skill-head"><div class="skill-id"><b>Add a gateway</b><span class="src mono">an IP and port is enough: 192.0.2.10:8000 becomes http://192.0.2.10:8000/v1</span></div></div>';
    const url = inputEl("host:port, or a full http://host:port/v1"), nm = inputEl("name (optional)"), key = inputEl("API key (optional)"); key.type = "password";
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "solid-btn"; btn.textContent = "Add"; const note = document.createElement("span"); note.className = "hint";
    btn.onclick = async () => { btn.disabled = true; note.textContent = "checking\u2026"; try { const r = await gwPost({ action: "add", url: url.value.trim(), name: nm.value.trim(), key: key.value }); note.textContent = "added \u00b7 " + r.models + " models now"; url.value = ""; nm.value = ""; key.value = ""; renderGateways(); afterGatewayChange(); } catch (e) { note.textContent = e.message; } btn.disabled = false; };
    row.appendChild(btn); row.appendChild(note);
    [formRow("address", url), formRow("name", nm), formRow("key", key), row].forEach((e) => add.appendChild(e)); left.appendChild(add);
    closeIn(add);
    // discovery
    const disc = document.createElement("div"); disc.className = "card"; disc.style.gap = "8px"; disc.id = "gw-find";
    disc.innerHTML = '<div class="skill-head"><div class="skill-id"><b>Find engines</b><span class="src mono">this machine \u00b7 hosts of known gateways \u00b7 tailnet peers \u00b7 optionally the whole LAN \u00b7 ports 11434 1234 4000 8000 8001 8080 8888 5000 3000</span></div></div>';
    const hosts = inputEl("extra hosts to probe, comma-separated (optional)");
    const lan = document.createElement("input"); lan.type = "checkbox"; const lanRow = document.createElement("label"); lanRow.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)"; lanRow.appendChild(lan); lanRow.appendChild(document.createTextNode("scan my whole LAN (/24, ~20 s)"));
    const drow = document.createElement("div"); drow.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const dbtn = document.createElement("button"); dbtn.type = "button"; dbtn.className = "solid-btn"; dbtn.textContent = "Find engines"; const dnote = document.createElement("span"); dnote.className = "hint";
    drow.appendChild(dbtn); drow.appendChild(lanRow); drow.appendChild(dnote);
    disc.appendChild(formRow("hosts", hosts)); disc.appendChild(drow); left.appendChild(disc);
    closeIn(disc);
    add.hidden = !(state.focusAddGateway || !d.gateways.length);
    disc.hidden = !state.autoDiscover;
    const openAdd = () => { add.hidden = false; add.scrollIntoView({ block: "nearest" }); url.focus(); };
    const openFind = () => { disc.hidden = false; disc.scrollIntoView({ block: "nearest" }); hosts.focus(); };
    if ($("gw-header-add")) $("gw-header-add").onclick = openAdd;
    if ($("gw-header-find")) $("gw-header-find").onclick = openFind;
    if (state.focusAddGateway) { state.focusAddGateway = false; url.focus(); }
    dbtn.onclick = async () => {
      dbtn.disabled = true; dnote.textContent = "probing\u2026";
      const pane = $("gateways-detail"); pane.textContent = "";
      try {
        const r = await gwPost({ action: "discover", hosts: hosts.value, scan_lan: lan.checked });
        dnote.textContent = r.found.length + " found on " + r.hosts_probed + " hosts in " + Math.round(r.ms / 1000) + " s";
        const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b>Engines found</b></div>'; pane.appendChild(h);
        if (!r.found.length) {
          const n = document.createElement("div"); n.className = "hint";
          n.textContent = "Nothing answered on the usual ports. Add by address if you know it, or tick the LAN scan." +
            (state.cfg.platform === "darwin" ? " On a Mac, the first search can come back empty while macOS asks whether ByteBunker may use the local network: allow it in the prompt (or System Settings \u203a Privacy & Security \u203a Local Network) and search again." : "") +
            (state.cfg.platform === "win32" ? " On Windows, allow ByteBunker through the firewall if it asked, then search again." : "");
          pane.appendChild(n);
        }
        for (const f of r.found) {
          const c = document.createElement("div"); c.className = "card"; c.style.gap = "6px";
          const t = document.createElement("div"); t.className = "skill-head"; t.innerHTML = '<div class="skill-id"><b class="mono"></b><span class="src mono"></span></div>';
          t.querySelector("b").textContent = f.url; t.querySelector(".src").textContent = (f.kind || "openai-compatible") + (f.configured ? "  \u00b7  already configured" : "") + (f.needs_key ? "  \u00b7  needs a key" : "");
          c.appendChild(t);
          if (f.models && f.models.length) { const m = document.createElement("div"); m.className = "skill-tags mono"; m.textContent = f.models.slice(0, 10).join(", ") + (f.models.length > 10 ? " +" + (f.models.length - 10) : ""); c.appendChild(m); }
          if (!f.configured) {
            const rowx = document.createElement("div"); rowx.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
            const kin = f.needs_key ? inputEl("API key") : null; if (kin) { kin.type = "password"; rowx.appendChild(kin); }
            const ab = document.createElement("button"); ab.type = "button"; ab.className = "solid-btn"; ab.textContent = "Add"; const an = document.createElement("span"); an.className = "hint";
            ab.onclick = async () => { ab.disabled = true; try { const x = await gwPost({ action: "add", url: f.url, name: f.host + ":" + f.port, key: kin ? kin.value : "", kind: f.kind }); an.textContent = "added \u00b7 " + x.models + " models now"; renderGateways(); afterGatewayChange(); } catch (e) { an.textContent = e.message; ab.disabled = false; } };
            rowx.appendChild(ab); rowx.appendChild(an); c.appendChild(rowx);
          }
          pane.appendChild(c);
        }
      } catch (e) { dnote.textContent = e.message; }
      dbtn.disabled = false;
    };
    const clientKeysHost = document.createElement("div"); clientKeysHost.id = "client-keys-card"; left.appendChild(clientKeysHost);
    if (window.BBModules && window.BBModules.gatewayKeys) window.BBModules.gatewayKeys.mount(clientKeysHost);
    if (state.autoDiscover) { state.autoDiscover = false; dbtn.click(); }
    pollGatewayLive();
    clearInterval(state.gwLiveTimer);
    state.gwLiveTimer = setInterval(() => { if (state.screen === "gateways") pollGatewayLive(); else clearInterval(state.gwLiveTimer); }, 15000);
  }
  // what each engine is doing now, filled into the cards without rebuilding
  // the screen (a rebuild would eat a half-typed address)
  async function pollGatewayLive() {
    let d = {};
    try { d = await (await fetch("/api/gateways?live=1")).json(); } catch (e) { return; }
    const live = d.live || {};
    document.querySelectorAll(".gw-live").forEach((el) => {
      const st = live[el.dataset.gw] || {};
      const bits = [];
      if ("running" in st) {
        bits.push(st.running + " running \u00b7 " + st.waiting + " waiting", "KV " + st.kv_pct + "%");
        if (st.gen_tps != null) bits.push(st.gen_tps + " tok/s out \u00b7 " + st.prompt_tps + " tok/s in");
      }
      if (st.loaded) bits.push(st.loaded.length ? "loaded: " + st.loaded.map((m) => m.name + (m.vram_gb ? " (" + m.vram_gb + " GB)" : "")).join(", ") : "nothing loaded");
      if (st.error) bits.push("live stats unavailable: " + st.error);
      el.textContent = bits.join("  \u00b7  ");
    });
  }

  /* ---------------- scheduled jobs ---------------- */
  let jobsTimer = null, jobsSelected = null, jobsDetail = "runs";   // jobsDetail: "runs" or "edit"
  function fmtWhen(ts) { if (!ts) return "\u2014"; const d = new Date(ts * 1000); return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + " " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }); }
  function jobForm(existing) {
    const j = existing || {};
    // a new job is one prompt: a goal on a schedule is a schedule of the Court (Agents, the Court, Setup). A job
    // that runs a goal, made before 0.9.1, keeps running and keeps its type here; so does an agent's own
    const goalJob = !!existing && j.kind === "agent";
    const card = document.createElement("div"); card.className = "card"; card.style.gap = "8px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>';
    head.querySelector(".src").textContent = "cron or every N minutes \u00b7 " + (goalJob ? "one goal for the agents" : "one prompt, with your tools and skills");
    head.querySelector("b").textContent = existing ? "Edit job" : "New job";
    const tgl = document.createElement("button"); tgl.type = "button"; tgl.className = existing ? "ghost-btn" : "solid-btn"; tgl.textContent = existing ? "Close" : "\uff0b New job";
    head.appendChild(tgl); card.appendChild(head);
    const form = document.createElement("div"); form.hidden = !existing; form.style.cssText = "display:flex;flex-direction:column;gap:8px";
    const name = inputEl("name"); name.value = j.name || "";
    const wfSel = document.createElement("select"); wfSel.className = "text-input";
    const wf0 = document.createElement("option"); wf0.value = ""; wf0.textContent = "(custom prompt below)"; wfSel.appendChild(wf0);
    for (const wn of Object.keys(state.workflowsCache || {}).sort()) {
      const o = document.createElement("option"); o.value = wn; o.textContent = wn + ((state.workflowsCache[wn] || {}).description ? " · " + state.workflowsCache[wn].description : "");
      wfSel.appendChild(o);
    }
    wfSel.value = j.workflow || "";
    const kind = document.createElement("select"); kind.className = "text-input";
    for (const [v, l] of [["chat", "chat: one prompt, with tools and skills"]].concat(goalJob ? [["agent", j.agent ? "agent: wakes " + j.agent : "agent: a goal for the agents"]] : [])) { const o = document.createElement("option"); o.value = v; o.textContent = l; kind.appendChild(o); }
    kind.value = goalJob ? "agent" : "chat";
    const skind = document.createElement("select"); skind.className = "text-input";
    for (const [v, l] of [["cron", "cron expression"], ["interval", "every N minutes"]]) { const o = document.createElement("option"); o.value = v; o.textContent = l; skind.appendChild(o); }
    skind.value = (j.schedule || {}).kind || "cron";
    const cron = inputEl("minute hour day month weekday \u2014 e.g. 0 9 * * mon-fri"); cron.value = (j.schedule || {}).cron || "0 9 * * mon-fri";
    const every = inputEl("minutes"); every.type = "number"; every.min = "1"; every.value = (j.schedule || {}).every_min || 60;
    const prompt = textareaEl("What should the model do each time? Be concrete: what to look at, what to produce, where to write it.", 5); prompt.value = j.prompt || "";
    const model = document.createElement("select"); model.className = "text-input";
    for (const r of ["fast", "big", "thinking", "vision", "decision"]) { const o = document.createElement("option"); o.value = "role:" + r; o.textContent = "role: " + r + (((state.cfg || {}).roles || {})[r] ? " (" + state.cfg.roles[r] + ")" : " (not set)"); model.appendChild(o); }
    for (const m of (state.models || [])) { const o = document.createElement("option"); o.value = m.id || m; o.textContent = m.id || m; model.appendChild(o); }
    model.value = j.model || state.model || "";
    const tools = document.createElement("input"); tools.type = "checkbox"; tools.checked = j.tools !== false;
    const toolsRow = document.createElement("label"); toolsRow.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)"; toolsRow.appendChild(tools); toolsRow.appendChild(document.createTextNode("let it use the MCP tools"));
    const skills = inputEl("skills to attach, comma-separated (optional): web-research, cve-lookup"); skills.value = (j.skills || []).join(", ");
    const sys = textareaEl("standing instructions for this job (optional)", 2); sys.value = j.system || "";
    const hops = inputEl("max tool hops"); hops.type = "number"; hops.min = "1"; hops.max = "30"; hops.value = j.max_hops || 12;
    const promptRow = formRow(kind.value === "chat" ? "prompt" : "goal", prompt);
    const chatOnly = [formRow("model", model), toolsRow, formRow("skills", skills), formRow("instructions", sys), formRow("max tool hops", hops)];
    const cronRow = formRow("cron", cron), everyRow = formRow("every (minutes)", every);
    // a workflow's blanks: a job that runs one gives each blank its value here (without one, every run fails)
    const blanks = document.createElement("div"); blanks.className = "job-blanks"; blanks.style.cssText = "display:flex;flex-direction:column;gap:8px"; blanks.hidden = true;
    let blankInputs = {}, blanksFor = null;
    const drawBlanks = () => {
      const wn = wfSel.value;
      if (wn === blanksFor) return;
      blanksFor = wn; blankInputs = {}; blanks.textContent = "";
      const ps = wn ? ((state.workflowsCache || {})[wn] || {}).params || [] : [];
      blanks.hidden = !ps.length;
      for (const p of ps) {
        const el = /diff|code|text|log|body|content/i.test(p.name) ? textareaEl(p.help || "", 3) : inputEl(p.help || "");
        if (p.default) el.placeholder = "left empty: " + p.default;
        else if (!p.help) el.placeholder = "the value for {{" + p.name + "}}";
        const had = j.workflow === wn && j.params ? j.params[p.name] : undefined;
        el.value = had === undefined || had === null ? "" : String(had);
        el.dataset.blank = p.name;
        el.maxLength = 2000;                                // what a job keeps of a value
        blankInputs[p.name] = el;
        blanks.appendChild(formRow("{{" + p.name + "}}" + (p.help ? " \u00b7 " + p.help : ""), el));
      }
    };
    const sync = () => {
      const c = kind.value === "chat";
      const hasWf = !!wfSel.value;
      drawBlanks();
      promptRow.hidden = hasWf;
      chatOnly.forEach((e) => (e.hidden = !c));
      cronRow.hidden = skind.value !== "cron";
      everyRow.hidden = skind.value !== "interval";
      if (hasWf && !name.value.trim()) name.value = wfSel.value;
      prompt.placeholder = c ? "What should the model do each time? Be concrete: what to look at, what to produce, where to write it." : "The goal for the agents, as you would type it on the Agents screen.";
    };
    kind.onchange = sync; skind.onchange = sync; wfSel.onchange = sync;
    const typeRow = formRow("type", kind); typeRow.hidden = !goalJob;
    const wfRow = formRow("workflow template (optional)", wfSel); wfRow.hidden = goalJob || !Object.keys(state.workflowsCache || {}).length;
    const toCourt = document.createElement("div"); toCourt.className = "hint"; toCourt.id = "job-court-hint"; toCourt.hidden = goalJob;
    toCourt.appendChild(document.createTextNode("A goal for the agents on a schedule is a schedule of the Court. "));
    const toCourtBtn = document.createElement("button"); toCourtBtn.type = "button"; toCourtBtn.className = "linky"; toCourtBtn.textContent = "Open the Court's schedules";
    toCourtBtn.onclick = () => { go("agents"); agentsTab("agents"); openPA("court", "setup"); };
    toCourt.appendChild(toCourtBtn);
    [formRow("name", name), wfRow, blanks, typeRow, toCourt, formRow("schedule", skind), cronRow, everyRow, promptRow].concat(chatOnly).forEach((e) => form.appendChild(e));
    sync();
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = existing ? "Save changes" : "Create job";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(save); row.appendChild(note); form.appendChild(row); card.appendChild(form);
    if (existing) tgl.onclick = () => { jobsDetail = "runs"; renderJobs(); };
    else card.newForm = newFormCard(card, form, tgl, name);
    card.pickWorkflow = (wn) => { wfSel.value = wn; sync(); };
    save.onclick = async () => {
      save.disabled = true; note.textContent = "saving\u2026";
      const params = {};
      if (wfSel.value) for (const k of Object.keys(blankInputs)) { if (blankInputs[k].value !== "") params[k] = blankInputs[k].value; }
      const job = { id: j.id, name: name.value.trim(), kind: kind.value, workflow: wfSel.value || "", params, prompt: wfSel.value ? "" : prompt.value, enabled: j.enabled !== false,
        schedule: skind.value === "cron" ? { kind: "cron", cron: cron.value.trim() } : { kind: "interval", every_min: parseInt(every.value, 10) || 60 },
        model: model.value, tools: tools.checked, skills: skills.value.split(",").map((x) => x.trim()).filter(Boolean), system: sys.value, max_hops: parseInt(hops.value, 10) || 12 };
      try {
        const r = await fetch("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "save", job }) });
        const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
        jobsSelected = d.job.id; jobsDetail = "runs"; renderJobs();
      } catch (e) { note.textContent = e.message; save.disabled = false; }
    };
    return card;
  }
  // listOnly: what changed is the jobs, not the screen. The new-job form and
  // an open edit form stay as they are (a refresh used to wipe them mid-typing).
  async function renderJobs(listOnly) {
    let d = { jobs: [], running: {} };
    try { d = await (await fetch("/api/jobs")).json(); } catch (e) { if (listOnly) return; }
    if (!listOnly) {
      try { state.workflowsCache = ((await (await fetch("/api/workflows")).json()).workflows) || {}; } catch (e) {}
    }
    const running = d.running || {};
    const left = $("jobs-left");
    if (listOnly && left.querySelector(".job-new")) {
      left.querySelectorAll(".job-item").forEach((e) => e.remove());
    } else {
      left.textContent = "";
      const f = jobForm(null); f.classList.add("job-new"); left.appendChild(f);
      if (state.pendingScheduleWorkflow) {
        const wn = state.pendingScheduleWorkflow;
        state.pendingScheduleWorkflow = null;
        f.pickWorkflow(wn);
        f.newForm.open();
        const firstBlank = f.querySelector(".job-blanks input, .job-blanks textarea");
        if (firstBlank) firstBlank.focus();
      }
    }
    if ($("jobs-header-new")) {
      $("jobs-header-new").onclick = () => {
        const card = left.querySelector(".job-new");
        if (card && card.newForm) card.newForm.open();
      };
    }
    const on = d.jobs.filter((j) => j.enabled).length;
    const nrun = Object.keys(running).length;
    $("jobs-sub").textContent = plural(d.jobs.length, "job") + " \u00b7 " + on + " enabled" + (nrun ? " \u00b7 " + nrun + " running" : "");
    if (!d.jobs.length) { const e = document.createElement("div"); e.className = "hint job-item"; e.textContent = "No jobs yet. A morning summary of the trace log, a nightly CVE sweep for your products, a weekly report written to a file: anything you would ask in the Playground, on a timer."; left.appendChild(e); }
    for (const j of d.jobs) {
      const card = document.createElement("div"); card.className = "card job-item" + (jobsSelected === j.id ? " skill-card on" : ""); card.style.gap = "8px"; card.style.cursor = "pointer";
      const head = document.createElement("div"); head.className = "skill-head";
      head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div><span class="src mono" style="text-align:right"></span>';
      head.querySelector("b").textContent = (j.enabled ? "" : "\u23f8 ") + j.name;
      head.querySelectorAll(".src")[0].textContent = (j.agent ? "wakes " + j.agent : j.kind) + " \u00b7 " + j.schedule_text + (j.model && j.kind === "chat" ? " \u00b7 " + j.model : "") + (j.created_by && j.created_by !== "you" && !j.agent ? " \u00b7 filed by " + j.created_by : "");
      head.querySelectorAll(".src")[1].textContent = (j.enabled && j.next_run ? "next " + fmtWhen(j.next_run) : "paused") + (running[j.id] ? " \u00b7 " + (running[j.id].state === "queued" ? "QUEUED" : "RUNNING") : "");
      const desc = document.createElement("div"); desc.className = "skill-desc"; desc.textContent = j.prompt.length > 220 ? j.prompt.slice(0, 220) + "\u2026" : j.prompt;
      const last = document.createElement("div"); last.className = "skill-tags mono";
      last.textContent = j.last ? ("last " + fmtWhen(j.last.ts) + " \u00b7 " + (j.last.ok ? "ok" : "failed") + " \u00b7 " + Math.round((j.last.ms || 0) / 1000) + " s" + (j.last.tokens ? " \u00b7 " + j.last.tokens + " tok" : "") + " \u00b7 " + (j.runs || 0) + " runs") : "never run";
      const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;flex-wrap:wrap";
      const mk = (label, cls, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; b.onclick = (e) => { e.stopPropagation(); fn(); }; acts.appendChild(b); };
      const post = async (payload) => { try { const r = await fetch("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }); const x = await r.json(); if (x.error) showNotice(x.error); } catch (e) { showNotice(e.message); } renderJobs(true); };
      mk("Run now", "solid-btn", () => post({ action: "run_now", id: j.id }));
      mk(j.enabled ? "Pause" : "Resume", "ghost-btn", () => post({ action: "toggle", id: j.id }));
      mk("Edit", "ghost-btn", () => { jobsDetail = "edit"; const pane = $("jobs-detail"); pane.textContent = ""; pane.appendChild(jobForm(j)); });
      mk("Delete", "ghost-btn danger", async () => { if (await askConfirm("Delete job \"" + j.name + "\" and its history?", { danger: true, okLabel: "Delete" })) post({ action: "delete", id: j.id }); });
      card.appendChild(head); card.appendChild(desc);
      // a job that was filed switched off says why (an agent filed it while working on a mail, a feed or a file)
      if (!j.enabled && j.reason) { const why = document.createElement("div"); why.className = "hint job-why"; why.textContent = j.reason; card.appendChild(why); }
      card.appendChild(last); card.appendChild(acts);
      card.onclick = () => { jobsSelected = j.id; showJobRuns(j); };
      left.appendChild(card);
    }
    if (jobsSelected && jobsDetail === "runs") { const j = d.jobs.find((x) => x.id === jobsSelected); if (j) showJobRuns(j); }
    // the event stream refreshes this as jobs change; the timer is a fallback
    clearInterval(jobsTimer);
    jobsTimer = setInterval(() => { if (state.screen === "jobs") renderJobs(true); else clearInterval(jobsTimer); }, 60000);
  }
  async function showJobRuns(j) {
    jobsDetail = "runs";
    const pane = $("jobs-detail"); pane.textContent = "";
    const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>';
    h.querySelector("b").textContent = j.name; h.querySelector(".src").textContent = j.kind + " \u00b7 " + j.schedule_text; pane.appendChild(h);
    let d = { runs: [] };
    try { d = await (await fetch("/api/jobs/runs?id=" + encodeURIComponent(j.id))).json(); } catch (e) {}
    if (!d.runs.length) { const n = document.createElement("div"); n.className = "hint"; n.textContent = "No runs yet. Use \"run now\" to try it."; pane.appendChild(n); return; }
    for (const r of d.runs) {
      const c = document.createElement("div"); c.className = "card"; c.style.gap = "6px";
      const top = document.createElement("div"); top.className = "skill-tags mono";
      top.textContent = fmtWhen(r.ts) + " \u00b7 " + r.trigger + " \u00b7 " + (r.missed ? "MISSED" : (r.ok ? "ok" : "FAILED") + " \u00b7 " + Math.round((r.ms || 0) / 1000) + " s") + (r.hops ? " \u00b7 " + r.hops + " hops" : "") + (r.tokens ? " \u00b7 " + r.tokens + " tok" : "");
      c.appendChild(top);
      const pre = document.createElement("pre"); pre.className = "skill-body"; pre.style.whiteSpace = "pre-wrap"; pre.style.maxHeight = "420px";
      pre.textContent = r.error ? ("error: " + r.error) : (r.output || "(no output)");
      c.appendChild(pre); pane.appendChild(c);
    }
  }

  // which guide explains an error, by what it says
  const ERROR_HELP = [
    [/context is full|over the context window/i, "troubleshooting"],
    [/tool support|tool-call-parser|auto-tool-choice/i, "troubleshooting"],
    [/approval needed/i, "cli"],
    [/closed the stream before|stream failed/i, "troubleshooting"],
    [/ role names no model| role is .* no gateway serves/i, "settings"],
    [/no gateway|no model|Gateways screen|could not start the turn/i, "gateways"],
    [/agents are not set up|connect a worker/i, "agents"],
    [/Local Network/i, "troubleshooting"],
  ];
  function helpFor(text) { const hit = ERROR_HELP.find(([re]) => re.test(text || "")); return hit ? hit[1] : null; }

  /* ---------------- help ---------------- */
  // Guides from docs/help, drawn by a small Markdown subset (no raw HTML):
  // headings, paragraphs, lists, tables, > callouts, ``` code with a copy
  // button, ::: mac / windows / linux blocks (yours first), and links:
  // help:id opens a guide, #screen opens a screen.
  const help = { guides: null, open: false };
  function myOS() { const p = (state.cfg && state.cfg.platform) || navigator.platform || ""; return /darwin|mac/i.test(p) ? "mac" : /win/i.test(p) ? "windows" : "linux"; }
  function helpInline(text, el, chatOnly) {
    const re = /`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|~~([^~]+)~~|\[([^\]]+)\]\(([^)\s]+)\)|\*([^*\s][^*]*)\*/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) el.appendChild(document.createTextNode(text.slice(last, m.index)));
      if (m[1] !== undefined) { const c = document.createElement("code"); c.textContent = m[1]; el.appendChild(c); }
      else if (m[2] !== undefined || m[3] !== undefined) { const b = document.createElement("b"); b.textContent = m[2] !== undefined ? m[2] : m[3]; el.appendChild(b); }
      else if (m[4] !== undefined) { const s = document.createElement("del"); s.textContent = m[4]; el.appendChild(s); }
      else if (m[5] !== undefined) {
        const a = document.createElement("a"); a.textContent = m[5]; const href = m[6];
        a.href = "#";
        a.onclick = (e) => {
          e.preventDefault();
          if (!chatOnly && href.startsWith("help:")) openHelp(href.slice(5));
          else if (!chatOnly && href.startsWith("#")) go(href.slice(1));
          else openOut(href);
        };
        el.appendChild(a);
      } else if (m[7] !== undefined) { const i = document.createElement("i"); i.textContent = m[7]; el.appendChild(i); }
      last = re.lastIndex;
    }
    if (last < text.length) el.appendChild(document.createTextNode(text.slice(last)));
    return el;
  }
  function splitTableCells(row) {
    const trimmed = row.trim().replace(/^\||\|$/g, "");
    const cells = [];
    let cur = "";
    for (let k = 0; k < trimmed.length; k++) {
      if (trimmed[k] === "\\" && trimmed[k + 1] === "|") { cur += "|"; k++; }
      else if (trimmed[k] === "|") { cells.push(cur.trim()); cur = ""; }
      else cur += trimmed[k];
    }
    cells.push(cur.trim());
    return cells;
  }
  function chatMarkdownDom(md) {
    const root = document.createElement("div"); root.className = "help-doc md-chat";
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    const isHr = (l) => /^\s*(?:[-]{3,}|[*]{3,}|[_]{3,})\s*$/.test(l);
    const isTable = (idx) => idx + 1 < lines.length && /^\|.*\|/.test(lines[idx].trim()) && /^[\s|:-]+$/.test(lines[idx + 1]) && lines[idx + 1].includes("-");
    const isBlock = (l, idx) => !l.trim() || isHr(l) || /^(#{1,4} |\s*[-*+] |\s*\d+\. |> ?)/.test(l) || isTable(idx);
    let i = 0;
    while (i < lines.length) {
      const l = lines[i];
      if (!l.trim()) { i++; continue; }
      if (isHr(l)) { root.appendChild(document.createElement("hr")); i++; continue; }
      const h = /^(#{1,4}) (.*)$/.exec(l);
      if (h) { const el = document.createElement("h" + h[1].length); helpInline(h[2], el, true); root.appendChild(el); i++; continue; }
      if (isTable(i)) {
        const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]);
        const aligns = splitTableCells(rows[1] || "").map((c) => /^:-+:$/.test(c) ? "center" : /^-+:$/.test(c) ? "right" : "left");
        const wrap = document.createElement("div"); wrap.className = "md-table-wrap";
        const t = document.createElement("table");
        rows.forEach((r, n) => {
          if (n === 1) return;
          const tr = document.createElement("tr");
          splitTableCells(r).forEach((c, ci) => {
            const cell = document.createElement(n === 0 ? "th" : "td");
            if (aligns[ci] && aligns[ci] !== "left") cell.style.textAlign = aligns[ci];
            tr.appendChild(helpInline(c, cell, true));
          });
          t.appendChild(tr);
        });
        wrap.appendChild(t); root.appendChild(wrap); continue;
      }
      if (/^\s*([-*+]|\d+\.) /.test(l)) {
        const ordered = /^\s*\d+\. /.test(l);
        const list = document.createElement(ordered ? "ol" : "ul");
        while (i < lines.length && /^\s*([-*+]|\d+\.) /.test(lines[i])) {
          const num = /^\s*(\d{1,9})\. /.exec(lines[i]);
          let item = lines[i].replace(/^\s*([-*+]|\d+\.) /, ""); i++;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+\.) /.test(lines[i])) item += "\n" + lines[i++].trim();
          const li = helpInline(item, document.createElement("li"), true);
          // a numbered item shows the number the text gave it: a list may start at 2, or go on after a code block
          if (ordered && num) li.value = +num[1];
          list.appendChild(li);
        }
        root.appendChild(list); continue;
      }
      if (/^> ?/.test(l)) {
        const body = [];
        while (i < lines.length && /^> ?/.test(lines[i])) body.push(lines[i++].replace(/^> ?/, ""));
        const c = document.createElement("div"); c.className = "callout";
        c.style.whiteSpace = "pre-wrap";
        helpInline(body.join("\n"), c, true); root.appendChild(c); continue;
      }
      const para = [l]; i++;
      while (i < lines.length && !isBlock(lines[i], i)) para.push(lines[i++]);
      root.appendChild(helpInline(para.join("\n"), document.createElement("p"), true));
    }
    return root;
  }
  function helpDom(md) {
    const root = document.createElement("div"); root.className = "help-doc";
    const lines = md.replace(/\r\n/g, "\n").split("\n");
    const isBlock = (l) => /^(```|:::|#{1,3} |\s*[-*] |\s*\d+\. |\||> )/.test(l) || !l.trim();
    let i = 0;
    const osBlocks = [];
    const flushOS = () => {
      if (!osBlocks.length) return;
      const mine = osBlocks.find((b) => b.os === myOS()) || osBlocks[0];
      root.appendChild(helpDom(mine.md));
      const others = osBlocks.filter((b) => b !== mine);
      if (others.length) {
        const d = document.createElement("details"); d.className = "os-other";
        const sm = document.createElement("summary"); sm.textContent = "On " + others.map((b) => ({ mac: "macOS", windows: "Windows", linux: "Linux" }[b.os] || b.os)).join(" or ");
        d.appendChild(sm);
        for (const b of others) { const h = document.createElement("h3"); h.textContent = { mac: "macOS", windows: "Windows", linux: "Linux" }[b.os] || b.os; d.appendChild(h); d.appendChild(helpDom(b.md)); }
        root.appendChild(d);
      }
      osBlocks.length = 0;
    };
    while (i < lines.length) {
      const l = lines[i];
      const osm = /^:::\s*(mac|windows|linux)\s*$/.exec(l);
      if (osm) {
        const body = []; i++;
        while (i < lines.length && !/^:::\s*$/.test(lines[i])) body.push(lines[i++]);
        i++; osBlocks.push({ os: osm[1], md: body.join("\n") });
        continue;
      }
      if (l.trim()) flushOS();
      if (/^```/.test(l)) {
        const body = []; i++;
        while (i < lines.length && !/^```/.test(lines[i])) body.push(lines[i++]);
        i++;
        const w = document.createElement("div"); w.className = "code";
        const pre = document.createElement("pre"); pre.textContent = body.join("\n");
        w.appendChild(pre); w.appendChild(copyBtn(() => pre.textContent)); root.appendChild(w);
        continue;
      }
      const h = /^(#{1,3}) (.*)$/.exec(l);
      if (h) { const el = document.createElement("h" + h[1].length); helpInline(h[2], el); root.appendChild(el); i++; continue; }
      if (/^\s*([-*]|\d+\.) /.test(l)) {
        const ordered = /^\s*\d+\. /.test(l);
        const list = document.createElement(ordered ? "ol" : "ul");
        while (i < lines.length && /^\s*([-*]|\d+\.) /.test(lines[i])) {
          let item = lines[i].replace(/^\s*([-*]|\d+\.) /, ""); i++;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.) /.test(lines[i])) item += " " + lines[i++].trim();
          list.appendChild(helpInline(item, document.createElement("li")));
        }
        root.appendChild(list); continue;
      }
      if (/^\|/.test(l)) {
        const rows = [];
        while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
        const cells = (r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const t = document.createElement("table");
        rows.forEach((r, n) => {
          if (n === 1 && /^[\s|:-]+$/.test(r)) return;
          const tr = document.createElement("tr");
          for (const c of cells(r)) tr.appendChild(helpInline(c, document.createElement(n === 0 ? "th" : "td")));
          t.appendChild(tr);
        });
        root.appendChild(t); continue;
      }
      if (/^> /.test(l)) {
        const body = [];
        while (i < lines.length && /^> ?/.test(lines[i]) && lines[i].trim()) body.push(lines[i++].replace(/^> ?/, ""));
        const text = body.join(" ");
        const c = document.createElement("div"); c.className = "callout" + (/^\*\*(Warning|Careful|Stop)/.test(text) ? " warn" : "");
        helpInline(text, c); root.appendChild(c); continue;
      }
      if (!l.trim()) { i++; continue; }
      const para = [l]; i++;
      while (i < lines.length && !isBlock(lines[i])) para.push(lines[i++]);
      root.appendChild(helpInline(para.join(" "), document.createElement("p")));
    }
    flushOS();
    return root;
  }
  async function helpIndex() {
    if (!help.guides) { try { help.guides = (await (await fetch("/api/help")).json()).guides || []; } catch (e) { help.guides = []; } }
    return help.guides;
  }
  function showHelp() { $("help-panel").hidden = false; help.open = true; }
  async function openHelp(id) {
    showHelp();
    const body = $("help-body"); body.textContent = "";
    let g = null;
    try { const r = await fetch("/api/help/" + encodeURIComponent(id)); if (r.ok) g = await r.json(); } catch (e) {}
    if (!g) { body.innerHTML = "<div class='hint'>That guide is not here.</div>"; return; }
    const doc = helpDom("# " + g.title + "\n\n" + g.body);
    body.appendChild(doc); body.scrollTop = 0;
  }
  async function helpHome(query) {
    showHelp();
    const body = $("help-body"); body.textContent = "";
    if (!query) {
      const h = document.createElement("h2"); h.textContent = "Setup"; h.style.cssText = "font-size:15px;margin:0 0 6px"; body.appendChild(h);
      const cl = document.createElement("div"); cl.className = "checklist"; body.appendChild(cl);
      try {
        const items = (await (await fetch("/api/setup")).json()).items || [];
        for (const it of items) {
          const r = document.createElement("div"); r.className = "ci";
          r.innerHTML = "<span class='mark'></span><b></b><span class='d'></span>";
          r.querySelector(".mark").textContent = it.ok ? "✓" : (it.optional ? "○" : "✗");
          r.querySelector(".mark").style.color = it.ok ? "var(--ok)" : (it.optional ? "var(--faint)" : "var(--err)");
          r.querySelector("b").textContent = it.title; r.querySelector(".d").textContent = it.detail || "";
          if (!it.ok) {
            const a = document.createElement("a"); a.className = "linky"; a.textContent = it.action ? it.action.label : "how"; a.style.cursor = "pointer";
            a.onclick = () => { if (it.action && it.action.screen) go(it.action.screen); if (it.help) openHelp(it.help); };
            r.appendChild(a);
          }
          cl.appendChild(r);
        }
      } catch (e) {}
    }
    const guides = await helpIndex();
    const q = (query || "").toLowerCase();
    const h2 = document.createElement("h2"); h2.textContent = q ? "Guides about “" + query + "”" : "Guides"; h2.style.cssText = "font-size:15px;margin:10px 0 0"; body.appendChild(h2);
    const list = document.createElement("div"); list.className = "help-list";
    let n = 0;
    for (const g of guides) {
      if (q && !(g.title + " " + g.summary + " " + g.id).toLowerCase().includes(q)) {
        // the body too, for search: fetched once
        if (!g._body) { try { g._body = ((await (await fetch("/api/help/" + encodeURIComponent(g.id))).json()).body || "").toLowerCase(); } catch (e) { g._body = ""; } }
        if (!g._body.includes(q)) continue;
      }
      const b = document.createElement("button"); b.type = "button"; b.textContent = g.title;
      const sm = document.createElement("small"); sm.textContent = g.summary; b.appendChild(sm);
      b.onclick = () => openHelp(g.id);
      list.appendChild(b); n++;
    }
    if (!n) { const e = document.createElement("div"); e.className = "hint"; e.textContent = "Nothing found."; list.appendChild(e); }
    body.appendChild(list);
    if (!q) {
      // where ByteBunker comes from: links only, opened in your browser; the app fetches nothing from them
      const h3 = document.createElement("h2"); h3.textContent = "ByteBunker Labs"; h3.style.cssText = "font-size:15px;margin:14px 0 0"; body.appendChild(h3);
      const labs = helpDom("ByteBunker and dgx-serve are made by ByteBunker Labs.\n\n" +
        "- [bytebunkerlabs.ai](https://bytebunkerlabs.ai): the website\n" +
        "- [Docs for ByteBunker](https://docs.bytebunkerlabs.ai/bytebunker/) and [for dgx-serve](https://docs.bytebunkerlabs.ai/dgx-serve/): these guides and more, online\n" +
        "- [Blog](https://blog.bytebunkerlabs.ai): builds, benchmarks and releases\n" +
        "- [Support ByteBunker Labs](https://bytebunkerlabs.ai/#support)\n" +
        "- Questions, bugs or a recipe for a new model: [support@bytebunkerlabs.ai](mailto:support@bytebunkerlabs.ai)");
      labs.id = "help-labs"; body.appendChild(labs);
    }
  }
  $("help-close").onclick = () => { $("help-panel").hidden = true; help.open = false; };
  $("nav-help").onclick = () => helpHome();
  $("help-home").onclick = () => helpHome();
  let helpSearchT = 0;
  $("help-search").oninput = (e) => { clearTimeout(helpSearchT); helpSearchT = setTimeout(() => helpHome(e.target.value.trim()), 200); };
  // a "?" in every screen's header opens its guide
  async function addHelpButtons() {
    const guides = await helpIndex();
    for (const sec of document.querySelectorAll("section.screen")) {
      const screen = sec.id.replace("screen-", "");
      const g = guides.find((x) => x.screen === screen);
      const hdr = sec.querySelector("header");
      if (!g || !hdr || hdr.querySelector(".help-q")) continue;
      const b = document.createElement("button"); b.type = "button"; b.className = "help-q"; b.textContent = "?"; b.title = "Help: " + g.title;
      b.onclick = () => openHelp(g.id);
      const h1 = hdr.querySelector("h1"); if (h1) h1.after(b); else hdr.appendChild(b);
    }
  }

  /* ---------------- runs, followed live ---------------- */
  // A run's events from its start, then live, until it finishes. EventSource
  // reconnects by itself, so it is closed on "finished" or it would replay.
  function followRun(rid, on, onError) {
    const es = new EventSource("/api/runs/" + encodeURIComponent(rid) + "/events");
    const handle = (e) => { let evt; try { evt = JSON.parse(e.data); } catch (x) { return; } on(evt); if (evt.topic === "runs" && evt.type === "finished") es.close(); };
    es.addEventListener("output", handle);
    es.addEventListener("runs", handle);
    es.onerror = async () => {
      try {
        const r = await fetch("/api/config");
        if (r.status === 401 || document.getElementById("locked")) { es.close(); if (onError) onError("locked"); return; }
      } catch (e) {}
      if (onError) onError("error");
    };
    return es;
  }
  // a run drawn as text: the answer as it streams, tools and notes as lines
  function runPane(pre) {
    let text = "";
    const draw = () => { pre.textContent = text; pre.scrollTop = pre.scrollHeight; };
    return (e) => {
      const d = e.data || {};
      if (e.type === "delta" && d.content) text += d.content;
      else if (e.type === "tool_call") text += "\n⚙ " + d.name + " " + oneLine(d.args, 160) + "\n";
      else if (e.type === "tool_result") text += (d.is_error ? "  ↳ error: " + oneLine(d.content, 200) : "  ↳ " + (d.chars || 0).toLocaleString() + " chars") + "\n";
      else if (e.type === "notice") text += "\nnote: " + d.text + "\n";
      else if (e.type === "approval") text += "\n— waiting: " + d.tool + " asks before it runs —\n";
      else if (e.type === "out" && d.line != null) text += d.line + "\n";
      else if (e.type === "out" && d.error) text += "error: " + d.error + "\n";
      else if (e.type === "done") text += (d.message && d.message.error ? "\n" + d.message.error : "") + "\n— " + (d.meta || "done") + " —";
      else if (e.type === "finished" && d.state !== "done") text += "\n— " + d.state + (d.error ? ": " + d.error : "") + " —";
      else return;
      draw();
    };
  }

  /* ---------------- approvals ---------------- */
  // A tool that asks before it runs, in any session (the app's or bb's):
  // answer here or in the terminal; the first answer wins.
  async function renderApprovals() {
    let d = { pending: [] };
    try { d = await (await fetch("/api/approvals")).json(); } catch (e) { return; }
    const box = $("approvals"); box.textContent = "";
    box.hidden = !d.pending.length;
    for (const a of d.pending) {
      const c = document.createElement("div"); c.className = "approval";
      const outside = a.kind === "outside";
      if (outside) c.classList.add("outside");
      const h = document.createElement("div"); h.innerHTML = outside ? "<b>Run outside the sandbox?</b> <span class='hint'></span>" : "<b></b> asks before it runs<span class='hint'></span>";
      // an agent's request says who asks and for what ("Ops wants to remember"), then the thing itself in words
      if (!outside && a.title) { h.innerHTML = "<b></b><span class='hint'></span>"; h.querySelector("b").textContent = a.title; }
      else if (!outside) h.querySelector("b").textContent = a.tool;
      h.querySelector(".hint").textContent = outside ? ((a.args || {}).why || "") + " \u00b7 as you, with your files, keys and network"
        : a.title ? (a.run ? " \u00b7 run " + a.run : "") : (a.session ? " · session " + a.session : "");
      const pre = document.createElement("pre"); pre.textContent = outside ? String((a.args || {}).command || "") : (a.title && a.words) ? a.words : prettyJson(JSON.stringify(a.args || {}));
      const acts = document.createElement("div"); acts.className = "acts";
      const choices = outside
        ? [["Allow once", "allow", "solid-btn"], ["Allow every time in this chat", "always", "ghost-btn"], ["Don't allow", "deny", "ghost-btn danger"]]
        : [["Allow", "allow", "solid-btn"], ["Always allow", "always", "ghost-btn"], ["Deny", "deny", "rate-btn bad"]];
      for (const [label, decision, cls] of choices) {
        const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label;
        b.onclick = async () => {
          acts.querySelectorAll("button").forEach((x) => x.disabled = true);
          try { await fetch("/api/approvals", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: a.id, decision }) }); } catch (e) {}
          renderApprovals();
        };
        acts.appendChild(b);
      }
      c.appendChild(h); c.appendChild(pre); c.appendChild(acts); box.appendChild(c);
    }
  }

  /* ---------------- projects ---------------- */
  // A project keeps related work together: a folder (where bb works, and where
  // a chat opened in a terminal starts), instructions every chat in it follows
  // and a default profile. The open chat's project shows in the Playground.
  state.projects = [];
  try { state.project = localStorage.getItem("bb.project") || ""; } catch (e) { state.project = ""; }
  const projectById = (id) => (state.projects || []).find((p) => p.id === id) || null;
  async function loadProjects() {
    try { state.projects = ((await (await fetch("/api/projects")).json()).projects) || []; } catch (e) { state.projects = []; }
    if (state.project && !projectById(state.project)) setProject("");
    syncProjectSelect();
    return state.projects;
  }
  function syncProjectSelect() {
    const sel = $("project-select"); if (!sel) return;
    sel.textContent = "";
    const o0 = document.createElement("option"); o0.value = ""; o0.textContent = "No project"; sel.appendChild(o0);
    for (const p of state.projects) { const o = document.createElement("option"); o.value = p.id; o.textContent = p.name; sel.appendChild(o); }
    sel.value = state.project || "";
    sel.hidden = !state.projects.length;
  }
  function setProject(id) {
    state.project = id || "";
    try { localStorage.setItem("bb.project", state.project); } catch (e) {}
    syncProjectSelect();
  }
  function projectSystem() {
    const p = projectById(state.project);
    return p && (p.instructions || "").trim() ? "# Project: " + p.name + "\n\n" + p.instructions.trim() : "";
  }
  async function openTerminal(opts, note) {
    let r = {};
    try {
      const resp = await fetch("/api/terminal", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(opts) });
      r = await resp.json();
      if (!resp.ok || r.error) throw new Error(r.error || ("HTTP " + resp.status));
    } catch (e) { showNotice("Could not open a terminal: " + e.message); return; }
    if (r.opened) { if (note) note.textContent = "opened in your terminal"; return; }
    // a server reached from a browser cannot open a window here: the command, to run where it runs
    const body = $("help-body"); body.textContent = "";
    const h = document.createElement("h2"); h.textContent = "Continue in a terminal"; h.style.cssText = "font-size:15px;margin:0 0 6px"; body.appendChild(h);
    body.appendChild(helpDom("Only the desktop app opens a terminal window by itself. In a terminal on the computer this ByteBunker runs on, run:\n\n```\n" + r.command +
      "\n```\n\nbb picks up this chat, in the project's folder, with the project's instructions and your tools there. Whatever it does shows here as it happens."));
    showHelp();
  }
  async function openSession(sid) {
    // the list is summaries; the messages come with the one session
    let full = null;
    try { const res = await fetch("/api/sessions?id=" + encodeURIComponent(sid)); if (res.ok) full = await res.json(); } catch (e) {}
    if (!full) { showNotice("This session could not be opened: the server did not return it."); return false; }
    leaveCompare();
    closeTurnStream();
    state.streaming = false; state.turnRun = null;
    $("send-btn").classList.remove("stop");
    state.session = sid;
    state.messages = (full.messages || []).map((m) => ({ ...m }));
    state.ctxUsed = null;
    state.calib = null;
    setActiveSkills(full.activeSkills || []);
    if (full.model && state.models.includes(full.model)) { state.model = full.model; $("model-select").value = full.model; servingLine(); }
    setProject(full.project && projectById(full.project) ? full.project : "");
    setAccess(full.access || "local");
    drawSideRecent();
    go("playground");
    renderMessages();
    attachRunningTurn();
    return true;
  }

  /* ---------------- what a chat's commands may reach ---------------- */
  // local (sandboxed, no network), web (sandboxed, network), full (no sandbox, this chat only).
  // It can change mid-chat: the next command runs in the new mode.
  state.access = "local";
  // a Windows PC with no sandbox yet: the chip says commands ask, and where to fix it
  fetch("/api/settings").then((r) => r.json()).then((d) => {
    if (d.sandbox && !d.sandbox.kind) $("access-select").title = "No sandbox on this computer yet: every command asks before it runs. Settings \u2192 Command sandbox sets one up.";
  }).catch(() => {});
  function setAccess(mode) {
    state.access = ["local", "web", "full"].includes(mode) ? mode : "local";
    $("access-select").value = state.access;
    $("access-select").dataset.mode = state.access;
    $("full-access-bar").hidden = state.access !== "full";
  }
  $("access-select").onchange = async () => {
    const want = $("access-select").value;
    if (want === "full" && !(await askConfirm("Full access for this chat?\n\nIts terminal commands run as you, with no sandbox: every file, your keys, the network. Only this chat; a new chat starts sandboxed again.", { danger: true, okLabel: "Allow full access" }))) {
      $("access-select").value = state.access; return;
    }
    setAccess(want);
    if (state.session) {
      try { await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "access", id: state.session, access: want }) }); } catch (e) {}
    }
  };
  async function renderProjects() {
    await loadProjects();
    if (!state.profiles || !Object.keys(state.profiles).length) {
      try { state.profiles = (await (await fetch("/api/profiles")).json()).profiles || {}; } catch (e) {}
    }
    const box = $("projects-box"); box.textContent = "";
    const n = state.projects.length;
    $("projects-sub").textContent = n ? n + " project" + (n === 1 ? "" : "s") + " · each with its chats, its folder and its instructions" : "related work in one place: its chats, its folder, its instructions";
    const formHost = document.createElement("div"); box.appendChild(formHost);
    $("new-project").onclick = () => projectForm(formHost, null);
    if (!n) {
      const e = document.createElement("div"); e.className = "empty-state";
      e.innerHTML = "<b>No projects yet</b><span>A project keeps related chats together, with a folder bb works in and instructions every chat in it follows. Run bb in its folder and it joins the project.</span>";
      box.appendChild(e);
      return;
    }
    for (const p of state.projects) box.appendChild(projectCard(p, formHost));
  }
  function projectCard(p, formHost) {
    const card = document.createElement("div"); card.className = "card"; card.style.gap = "8px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>';
    head.querySelector("b").textContent = p.name + (p.id === state.project ? "  ·  current" : "");
    head.querySelector(".src").textContent = [p.chats + " chat" + (p.chats === 1 ? "" : "s"), p.profile ? "profile " + p.profile : "",
      p.updated ? relTime(p.updated) : ""].filter(Boolean).join("  ·  ");
    card.appendChild(head);
    const where = document.createElement("div"); where.className = "mono"; where.style.cssText = "font-size:12px;color:var(--muted);word-break:break-all";
    where.textContent = p.folder ? "folder  " + p.folder : "no folder: bb joins it with -P \u201c" + p.name + "\u201d";
    card.appendChild(where);
    if ((p.allowed_targets || []).length || (p.mcp_servers || []).length || (p.skills || []).length) {
      const badges = document.createElement("div"); badges.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;align-items:center";
      if ((p.allowed_targets || []).length) {
        const sp = document.createElement("span"); sp.className = "scope-pill";
        sp.textContent = "lab scope: " + p.allowed_targets.join(", ");
        badges.appendChild(sp);
      }
      if ((p.mcp_servers || []).length) {
        const tp = document.createElement("span"); tp.className = "pill mono";
        tp.textContent = "tools: " + p.mcp_servers.join(", ");
        badges.appendChild(tp);
      }
      if ((p.skills || []).length) {
        const skp = document.createElement("span"); skp.className = "pill mono";
        skp.textContent = "skills: " + p.skills.join(", ");
        badges.appendChild(skp);
      }
      card.appendChild(badges);
    }
    if ((p.instructions || "").trim()) {
      const d = document.createElement("div"); d.className = "skill-desc";
      d.textContent = p.instructions.trim().slice(0, 240) + (p.instructions.trim().length > 240 ? "…" : "");
      card.appendChild(d);
    }
    const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;align-items:center";
    const mk = (label, cls, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; b.onclick = fn; acts.appendChild(b); return b; };
    const note = document.createElement("span"); note.className = "hint";
    const list = document.createElement("div"); list.hidden = true; list.style.cssText = "display:flex;flex-direction:column;gap:4px;align-items:flex-start";
    mk("New chat", "solid-btn", () => { setProject(p.id); newChat(); });
    mk("Open in terminal", "ghost-btn", () => openTerminal({ project: p.id }, note));
    mk("Chats", "ghost-btn", async () => { list.hidden = !list.hidden; if (!list.hidden) await fillProjectChats(p, list); });
    mk("Edit", "ghost-btn", () => projectForm(formHost, p));
    mk("Delete", "ghost-btn danger", async () => {
      if (!(await askConfirm("Delete the project “" + p.name + "”? Its chats stay, without a project, and its folder is not touched.", { danger: true, okLabel: "Delete" }))) return;
      await fetch("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "delete", id: p.id }) }).catch(() => {});
      if (state.project === p.id) setProject("");
      renderProjects();
    });
    acts.appendChild(note);
    card.appendChild(acts); card.appendChild(list);
    if ((p.workflows || []).length) { const w = document.createElement("div"); w.className = "hint"; w.textContent = "workflows: " + p.workflows.join(", "); card.appendChild(w); }
    return card;
  }
  async function fillProjectChats(p, list) {
    list.textContent = "loading…";
    let items = [];
    try { items = await (await fetch("/api/sessions?project=" + encodeURIComponent(p.id))).json(); } catch (e) {}
    list.textContent = "";
    if (!items.length) {
      const e = document.createElement("div"); e.className = "hint";
      e.textContent = "No chats yet. New chat starts one, and so does bb in " + (p.folder || "the project's folder") + ".";
      list.appendChild(e);
      return;
    }
    for (const s of items) {
      const b = document.createElement("button"); b.type = "button"; b.className = "linky"; b.style.textAlign = "left";
      b.textContent = (s.title || "untitled") + "  ·  " + relTime(s.updated || 0) + (s.source === "cli" ? "  ·  terminal" : "");
      b.onclick = () => openSession(s.id);
      list.appendChild(b);
    }
  }
  function projectForm(host, p) {
    p = p || {};
    host.textContent = "";
    const card = document.createElement("div"); card.className = "card"; card.style.gap = "8px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono">bb joins it in its folder; every chat in it follows its instructions</span></div>';
    head.querySelector("b").textContent = p.id ? "Edit " + p.name : "New project";
    card.appendChild(head);
    const nm = inputEl("a name: billing service"); nm.value = p.name || "";
    const folder = inputEl("its folder: ~/code/billing (made when it is not there)"); folder.value = p.folder || "";
    const frow = document.createElement("div"); frow.style.cssText = "display:flex;gap:8px;align-items:center;width:100%"; frow.appendChild(folder);
    const api = window.pywebview && window.pywebview.api;
    if (api && api.pick_folder) {
      const pick = document.createElement("button"); pick.type = "button"; pick.className = "ghost-btn"; pick.textContent = "Choose…";
      pick.onclick = async () => { const f = await api.pick_folder(folder.value || "~"); if (f) folder.value = f; };
      frow.appendChild(pick);
    }
    const instr = textareaEl("What every chat in this project should know: the codebase, its conventions, what to avoid.", 6); instr.value = p.instructions || "";
    const prof = document.createElement("select"); prof.className = "text-input";
    const o0 = document.createElement("option"); o0.value = ""; o0.textContent = "(the default profile)"; prof.appendChild(o0);
    for (const k of Object.keys(state.profiles || {})) { const o = document.createElement("option"); o.value = k; o.textContent = k; prof.appendChild(o); }
    prof.value = p.profile || "";
    const mcpIn = inputEl("e.g. burp, artex (loaded only in this project — no global tool bloat)");
    mcpIn.value = (p.mcp_servers || []).join(", ");
    const skIn = inputEl("e.g. lab-audit, web-research (auto-attached in this project)");
    skIn.value = (p.skills || []).join(", ");
    const scopeIn = inputEl("e.g. 127.0.0.1, 10.10.0.0/16, 192.168.50.0/24, *.lab.local (leave empty for any target)");
    scopeIn.value = (p.allowed_targets || []).join(", ");
    [formRow("name", nm), formRow("folder", frow), formRow("instructions", instr), formRow("profile", prof),
     formRow("pinned tool packs (MCP / CLI, optional)", mcpIn), formRow("attached skills (optional)", skIn),
     formRow("allowed lab target scope (enforced before tool calls run, optional)", scopeIn)].forEach((e) => card.appendChild(e));
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = p.id ? "Save changes" : "Create project";
    const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "ghost-btn"; cancel.textContent = "Cancel";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(save); row.appendChild(cancel); row.appendChild(note); card.appendChild(row);
    host.appendChild(card);
    cancel.onclick = () => { host.textContent = ""; };
    save.onclick = async () => {
      save.disabled = true; note.textContent = "saving…";
      const splitCsv = (v) => v.split(",").map((x) => x.trim()).filter(Boolean);
      try {
        const r = await fetch("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "save", project: {
            id: p.id, name: nm.value.trim(), folder: folder.value.trim(), instructions: instr.value, profile: prof.value,
            mcp_servers: splitCsv(mcpIn.value), skills: splitCsv(skIn.value), allowed_targets: splitCsv(scopeIn.value),
          } }) });
        const d = await r.json();
        if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
        if (!p.id) setProject(d.id);
        host.textContent = "";
        renderProjects();
      } catch (e) { note.textContent = e.message; save.disabled = false; }
    };
    nm.focus();
  }

  /* ---------------- workflows ---------------- */
  let wfSelected = null, wfDetail = "run";
  async function wfPost(payload) {
    const r = await fetch("/api/workflows", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status)); return d;
  }
  function workflowForm(name, w) {
    w = w || {};
    const card = document.createElement("div"); card.className = "card wf-new"; card.style.gap = "8px";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono">a name you can type: bb run NAME</span></div>';
    head.querySelector("b").textContent = name ? "Edit " + name : "New workflow";
    const tgl = document.createElement("button"); tgl.type = "button"; tgl.className = name ? "ghost-btn" : "solid-btn"; tgl.textContent = name ? "Close" : "＋ New workflow";
    head.appendChild(tgl); card.appendChild(head);
    const form = document.createElement("div"); form.hidden = !name; form.style.cssText = "display:flex;flex-direction:column;gap:8px";
    const nm = inputEl("review-diff"); nm.value = name || ""; if (name) nm.disabled = true;
    const desc = inputEl("what it is for (optional)"); desc.value = w.description || "";
    const kind = document.createElement("select"); kind.className = "text-input";
    for (const [v, l] of [["chat", "chat: one turn, with your tools and skills"], ["agents", "agents: a goal for the agents"]]) { const o = document.createElement("option"); o.value = v; o.textContent = l; kind.appendChild(o); }
    kind.value = w.kind || "chat";
    const prof = document.createElement("select"); prof.className = "text-input";
    const o0 = document.createElement("option"); o0.value = ""; o0.textContent = "(the default profile)"; prof.appendChild(o0);
    for (const p of Object.keys(state.profiles || {})) { const o = document.createElement("option"); o.value = p; o.textContent = p; prof.appendChild(o); }
    prof.value = w.profile || "";
    const prompt = textareaEl("Review this diff for bugs and risky changes:\n\n{{diff}}", 6); prompt.value = w.prompt || "";
    const folder = inputEl("a folder bb works in (optional): ~/code/app"); folder.value = w.folder || "";
    const proj = document.createElement("select"); proj.className = "text-input";
    for (const [v, l] of [["", "(no project)"]].concat((state.projects || []).map((p) => [p.id, p.name]))) { const o = document.createElement("option"); o.value = v; o.textContent = l; proj.appendChild(o); }
    proj.value = w.project || "";
    [formRow("name", nm), formRow("description", desc), formRow("type", kind), formRow("profile", prof), formRow("prompt ({{name}} marks a blank)", prompt), formRow("folder", folder), formRow("project", proj)].forEach((e) => form.appendChild(e));
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = name ? "Save changes" : "Create workflow";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(save); row.appendChild(note); form.appendChild(row); card.appendChild(form);
    if (name) tgl.onclick = () => { wfDetail = "run"; renderWorkflows(); };
    else card.newForm = newFormCard(card, form, tgl, nm);
    save.onclick = async () => {
      save.disabled = true; note.textContent = "saving…";
      const params = (w.params || []).filter((p) => p.default || p.help);
      try {
        await wfPost({ action: "save", name: nm.value.trim(), workflow: { description: desc.value, kind: kind.value, profile: prof.value, prompt: prompt.value, folder: folder.value, project: proj.value, params } });
        wfSelected = nm.value.trim(); wfDetail = "run"; renderWorkflows();
      } catch (e) { note.textContent = e.message; save.disabled = false; }
    };
    return card;
  }
  async function renderWorkflows(listOnly) {
    let d = { workflows: {} };
    try { d = await (await fetch("/api/workflows")).json(); } catch (e) { if (listOnly) return; }
    try { state.profiles = (await (await fetch("/api/profiles")).json()).profiles || {}; } catch (e) {}
    const wfs = d.workflows || {};
    const left = $("workflows-left");
    if (listOnly && left.querySelector(".wf-new")) left.querySelectorAll(".wf-item").forEach((e) => e.remove());
    else { left.textContent = ""; left.appendChild(workflowForm(null)); }
    if ($("wf-header-new")) {
      $("wf-header-new").onclick = () => {
        const card = left.querySelector(".wf-new");
        if (card && card.newForm) card.newForm.open();
      };
    }
    const names = Object.keys(wfs).sort();
    $("workflows-sub").textContent = names.length + " workflow" + (names.length === 1 ? "" : "s");
    if (!names.length) { const e = document.createElement("div"); e.className = "hint wf-item"; e.textContent = "No workflows yet. A code review, a release-notes draft, a log triage: write it once with blanks, run it from here, from a job, or with bb run."; left.appendChild(e); }
    for (const n of names) {
      const w = wfs[n];
      const card = document.createElement("div"); card.className = "card wf-item" + (wfSelected === n ? " skill-card on" : ""); card.style.gap = "6px"; card.style.cursor = "pointer";
      const head = document.createElement("div"); head.className = "skill-head";
      head.innerHTML = '<div class="skill-id"><b class="mono"></b><span class="src mono"></span></div>';
      head.querySelector("b").textContent = n;
      head.querySelector(".src").textContent = w.kind + (w.profile ? " · " + w.profile : "") + ((w.params || []).length ? " · takes " + w.params.map((p) => p.name).join(", ") : "");
      const desc = document.createElement("div"); desc.className = "skill-desc"; desc.textContent = w.description || oneLine(w.prompt, 200);
      const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;flex-wrap:wrap";
      const mk = (label, cls, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; b.onclick = (e) => { e.stopPropagation(); fn(); }; acts.appendChild(b); };
      mk("Run", "solid-btn", () => { wfSelected = n; wfDetail = "run"; showWorkflowRun(n, w); });
      mk("Schedule…", "ghost-btn", () => { state.pendingScheduleWorkflow = n; go("jobs"); });
      mk("Edit", "ghost-btn", () => { wfSelected = n; wfDetail = "edit"; const pane = $("workflows-detail"); pane.textContent = ""; pane.appendChild(workflowForm(n, w)); });
      mk("Delete", "ghost-btn danger", async () => { if (!(await askConfirm("Delete workflow " + n + "? Jobs that run it will fail until you pick another.", { danger: true, okLabel: "Delete" }))) return; try { await wfPost({ action: "delete", name: n }); } catch (e) { showNotice(e.message); } renderWorkflows(); });
      card.appendChild(head); card.appendChild(desc); card.appendChild(acts);
      card.onclick = () => { wfSelected = n; wfDetail = "run"; showWorkflowRun(n, w); };
      left.appendChild(card);
    }
    if (wfSelected && wfs[wfSelected] && wfDetail === "run" && !listOnly) showWorkflowRun(wfSelected, wfs[wfSelected]);
  }
  function showWorkflowRun(n, w) {
    const pane = $("workflows-detail"); pane.textContent = "";
    const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b class="mono"></b><span class="src mono"></span></div>';
    h.querySelector("b").textContent = n; h.querySelector(".src").textContent = "bb run " + n + (w.params || []).map((p) => " -p " + p.name + "=…").join("");
    pane.appendChild(h);
    const inputs = {};
    for (const p of w.params || []) {
      const big = /diff|code|text|log|body|content/i.test(p.name);
      const el = big ? textareaEl(p.help || "", 5) : inputEl(p.help || "");
      el.value = p.default || ""; inputs[p.name] = el;
      pane.appendChild(formRow(p.name + (p.help ? " · " + p.help : ""), el));
    }
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const go = document.createElement("button"); go.type = "button"; go.className = "solid-btn"; go.textContent = "Run";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(go); row.appendChild(note); pane.appendChild(row);
    const pre = preBlock(pane, "output", ""); pre.style.maxHeight = "460px";
    go.onclick = async () => {
      const params = {}; for (const k of Object.keys(inputs)) params[k] = inputs[k].value;
      go.disabled = true; note.textContent = "starting…"; pre.textContent = "";
      try {
        const r = await fetch("/api/workflows/" + encodeURIComponent(n) + "/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params }) });
        const x = await r.json(); if (!r.ok || x.error) throw new Error(x.error || ("HTTP " + r.status));
        note.textContent = x.kind === "chat" ? "running · saved as a session" : "running on the agents worker";
        const draw = runPane(pre);
        followRun(x.run, (e) => {
          draw(e);
          if (e.topic === "runs" && e.type === "finished") {
            go.disabled = false;
            note.textContent = e.data.state === "done" ? "done" : e.data.state;
            if (x.session) { const open = document.createElement("button"); open.type = "button"; open.className = "linky"; open.textContent = " open the session"; open.onclick = () => openSession(x.session); note.appendChild(open); }
          }
        });
      } catch (e) { note.textContent = e.message; go.disabled = false; }
    };
  }

  /* ---------------- MCP screen ---------------- */
  function mcpPane(title) {
    const pane = $("mcp-detail"); pane.textContent = "";
    const h = document.createElement("div"); h.className = "skill-head"; h.innerHTML = '<div class="skill-id"><b></b></div>';
    h.querySelector("b").textContent = title; pane.appendChild(h);
    return pane;
  }
  async function showServerTools(name) {
    const pane = mcpPane(name + " \u00b7 tools");
    let full = { defs: [] };
    try { full = await (await fetch("/api/tools?full=1")).json(); } catch (e) {}
    const defs = (full.defs || []).filter((d) => d.function.name.startsWith(name + "__"));
    if (!defs.length) { const n = document.createElement("div"); n.className = "hint"; n.textContent = "no tools reported (server not ready, or disabled)"; pane.appendChild(n); return; }
    for (const d of defs) {
      const c = document.createElement("div"); c.className = "card"; c.style.gap = "4px";
      const b = document.createElement("b"); b.className = "mono"; b.style.fontSize = "12.5px"; b.textContent = d.function.name.slice(name.length + 2);
      const t = document.createElement("div"); t.className = "skill-desc"; t.textContent = d.function.description || "";
      const props = Object.keys((d.function.parameters || {}).properties || {});
      const a = document.createElement("div"); a.className = "skill-tags mono"; a.textContent = props.length ? "args: " + props.join(", ") : "no arguments";
      c.appendChild(b); c.appendChild(t); c.appendChild(a); pane.appendChild(c);
    }
  }
  async function mcpPost(payload) {
    const r = await fetch("/api/mcp", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const d = await r.json();
    if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
    return d;
  }
  async function renderMcp() {
    let d = { catalog: [], runtimes: {}, servers: {}, config: {} };
    try { d = await (await fetch("/api/mcp/catalog")).json(); } catch (e) {}
    const left = $("mcp-left"); left.textContent = "";
    const names = Object.keys(Object.assign({}, d.config, d.servers)).filter((n) => !n.startsWith("_"));
    const ready = names.filter((n) => (d.servers[n] || {}).state === "ready").length;
    $("mcp-sub").textContent = names.length + " configured \u00b7 " + ready + " ready \u00b7 runtimes: " + Object.entries(d.runtimes || {}).filter(([k, v]) => v).map(([k]) => k).join(", ");

    // configured servers
    const cfgCard = document.createElement("div"); cfgCard.className = "card"; cfgCard.style.gap = "8px";
    cfgCard.innerHTML = '<div class="skill-head"><div class="skill-id"><b>Configured servers</b><span class="src mono">started by the app on this computer</span></div></div>';
    if (!names.length) { const n = document.createElement("div"); n.className = "hint"; n.textContent = "None yet. Add one from the catalog below."; cfgCard.appendChild(n); }
    for (const name of names) {
      const st = d.servers[name] || { state: "unknown", tools: 0 };
      const cfg = d.config[name] || {};
      const on = cfg.enabled !== false;
      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid var(--border);border-radius:9px;flex-wrap:wrap" + (on ? "" : ";opacity:.6");
      row.innerHTML = '<span class="d" style="width:8px;height:8px;border-radius:50%;flex:none"></span><b class="mono" style="font-size:13px"></b><span class="s mono" style="font-size:11.5px;color:var(--muted)"></span><span class="cmd mono" style="font-size:11px;color:var(--faint);flex:1;min-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"></span><span class="acts" style="display:flex;gap:6px"></span>';
      row.querySelector(".d").style.background = st.state === "ready" ? "var(--ok)" : st.state === "error" ? "var(--err)" : "var(--faint)";
      row.querySelector("b").textContent = name;
      const isTerminal = /(^|[\\/])mcp_terminal\.py$/.test((cfg.args || [])[0] || "");
      row.querySelector(".s").textContent = (!on ? (isTerminal ? "off \u00b7 gives the model a shell on this computer" : "off")
        : st.state === "ready" ? plural(st.tools, "tool") : (st.state || "") + (st.error ? " \u00b7 " + st.error.slice(0, 160) : ""))
        + (cfg.on_demand ? " \u00b7 on-demand" : "");
      row.querySelector(".cmd").textContent = cfg.url ? ("HTTP/SSE " + cfg.url) : cfg.cli_wrap ? ("CLI/Docker " + cfg.cli_wrap) : ((cfg.command || "") + " " + (cfg.args || []).join(" "));
      row.querySelector(".cmd").title = row.querySelector(".cmd").textContent;
      const acts = row.querySelector(".acts");
      const mk = (label, cls, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; b.onclick = fn; acts.appendChild(b); };
      mk("Tools", "ghost-btn", () => showServerTools(name));
      if (!isTerminal) mk(cfg.on_demand ? "Auto-load" : "On-demand", "ghost-btn", async () => { try { await mcpPost({ action: "set_on_demand", name, on_demand: !cfg.on_demand }); } catch (e) { showNotice(e.message); } renderMcp(); loadTools(); });
      mk(on ? "Disable" : "Enable", "ghost-btn", async () => { try { await mcpPost({ action: "toggle", name }); } catch (e) { showNotice(e.message); } renderMcp(); loadTools(); });
      mk("Restart", "ghost-btn", async () => { try { await mcpPost({ action: "restart", name }); } catch (e) { showNotice(e.message); } renderMcp(); loadTools(); });
      const envKeys = Object.keys(cfg.env || {});
      const hasSecretSet = new Set(cfg.has_env || []);
      mk("Env" + (envKeys.length ? " (" + envKeys.length + ")" : ""), "ghost-btn", () => {
        const pane = mcpPane(name + " \u00b7 environment");
        const hint = document.createElement("div"); hint.className = "hint"; hint.textContent = "Values are stored in this app's settings and passed only to this server's process. Leave a stored secret blank to keep it, or tick clear to remove it."; pane.appendChild(hint);
        const form = document.createElement("div"); form.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:8px";
        const inputs = {}, clears = {};
        const addRow = (k, v) => {
          const isSecret = hasSecretSet.has(k) || /token|key|secret|password|auth|bearer|credential/i.test(k);
          const stored = hasSecretSet.has(k);
          const i = inputEl(stored ? "a secret is set \u2014 leave blank to keep, or type to replace" : "value");
          i.value = stored ? "" : (v || "");
          if (isSecret) i.type = "password";
          inputs[k] = i;
          if (stored) {
            const wrap = document.createElement("div"); wrap.style.cssText = "display:flex;gap:8px;align-items:center";
            i.style.flex = "1"; wrap.appendChild(i);
            const lbl = document.createElement("label"); lbl.className = "hint"; lbl.style.cssText = "display:flex;gap:4px;align-items:center;white-space:nowrap;cursor:pointer";
            const cb = document.createElement("input"); cb.type = "checkbox"; clears[k] = cb;
            lbl.append(cb, "clear"); wrap.appendChild(lbl);
            form.appendChild(formRow(k, wrap));
          } else {
            form.appendChild(formRow(k, i));
          }
        };
        envKeys.forEach((k) => addRow(k, cfg.env[k]));
        const nk = inputEl("NEW_VARIABLE"); const nv = inputEl("value"); form.appendChild(formRow("add a variable", nk)); form.appendChild(formRow("its value", nv));
        const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = "Save and restart";
        const note = document.createElement("span"); note.className = "hint";
        save.onclick = async () => {
          const env = {}, clear = [];
          for (const k in inputs) env[k] = inputs[k].value;
          for (const k in clears) { if (clears[k].checked) clear.push(k); }
          if (nk.value.trim()) env[nk.value.trim()] = nv.value;
          try { await mcpPost({ action: "set_env", name, env, clear }); note.textContent = "saved"; renderMcp(); loadTools(); } catch (e) { note.textContent = e.message; }
        };
        const row2 = document.createElement("div"); row2.style.cssText = "display:flex;gap:10px;align-items:center"; row2.appendChild(save); row2.appendChild(note);
        form.appendChild(row2); pane.appendChild(form);
      });
      mk("Remove", "ghost-btn danger", async () => { if (!(await askConfirm("Remove MCP server \"" + name + "\"?", { danger: true, okLabel: "Remove" }))) return; try { await mcpPost({ action: "remove", name }); } catch (e) { showNotice(e.message); } renderMcp(); loadTools(); });
      cfgCard.appendChild(row);
    }
    left.appendChild(cfgCard);

    // catalog
    const cat = document.createElement("div"); cat.className = "card"; cat.style.gap = "8px";
    cat.innerHTML = '<div class="skill-head"><div class="skill-id"><b>Catalog</b><span class="src mono">local stdio servers \u00b7 Add starts it on first use; Install locally pre-installs the package first</span></div></div>';
    const grid = document.createElement("div"); grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px";
    for (const c of d.catalog || []) {
      const card = document.createElement("div"); card.style.cssText = "border:1px solid var(--border);border-radius:10px;padding:10px 12px;display:flex;flex-direction:column;gap:6px;background:var(--surface)";
      const head = document.createElement("div"); head.style.cssText = "display:flex;align-items:baseline;gap:8px";
      const b = document.createElement("b"); b.textContent = c.name; b.style.fontSize = "13.5px";
      const rt = document.createElement("span"); rt.className = "mono"; rt.style.cssText = "font-size:10.5px;color:var(--faint)"; rt.textContent = c.runtime + (d.runtimes && d.runtimes[c.command] === false ? " \u00b7 " + c.command + " missing" : "");
      head.appendChild(b); head.appendChild(rt); card.appendChild(head);
      const desc = document.createElement("div"); desc.className = "skill-desc"; desc.textContent = c.description; card.appendChild(desc);
      const st = document.createElement("div"); st.className = "skill-tags mono"; st.textContent = c.status + (c.installed_as ? "  \u00b7  configured as " + c.installed_as : ""); card.appendChild(st);
      const cmdl = document.createElement("div"); cmdl.className = "mono"; cmdl.style.cssText = "font-size:10.5px;color:var(--faint);white-space:pre-wrap"; cmdl.textContent = c.command + " " + c.args.join(" "); card.appendChild(cmdl);
      const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:2px";
      // one terminal: its card turns the built-in on, or moves it, rather than adding a second
      const again = c.single && c.installed_as ? (c.installed_enabled ? "Change folder" : "Turn on") : null;
      const addBtn = document.createElement("button"); addBtn.type = "button"; addBtn.className = c.installed_as && !(again === "Turn on") ? "ghost-btn" : "solid-btn"; addBtn.textContent = again || (c.installed_as ? "Add another" : "Add");
      acts.appendChild(addBtn);
      if (c.docs) { const a = document.createElement("a"); a.href = c.docs; a.target = "_blank"; a.rel = "noopener"; a.className = "linky"; a.textContent = "docs"; acts.appendChild(a); }
      card.appendChild(acts);
      const form = document.createElement("div"); form.hidden = true; form.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:4px";
      const nameIn = inputEl("server name"); nameIn.value = c.single && c.installed_as ? c.installed_as : c.installed_as ? c.id + "-2" : c.id;
      if (!again) form.appendChild(formRow("name", nameIn));
      const pin = {}; for (const p of c.params || []) { const i = inputEl(p.help || ""); i.value = p.default || ""; pin[p.name] = i; form.appendChild(formRow(p.label, i)); }
      const ein = {}; for (const e of c.env || []) { const i = inputEl(e.label); i.value = e.default || ""; if (e.secret) i.type = "password"; ein[e.name] = i; form.appendChild(formRow(e.name + (e.secret ? "  \u00b7  stored in config.json" : ""), i)); }
      const row = document.createElement("div"); row.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
      const go1 = document.createElement("button"); go1.type = "button"; go1.className = "solid-btn"; go1.textContent = again || "Add";
      const go2 = document.createElement("button"); go2.type = "button"; go2.className = "ghost-btn"; go2.textContent = (c.install || []).length ? "Install locally + add" : "Add"; if (!(c.install || []).length) go2.hidden = true;
      const note = document.createElement("span"); note.className = "hint"; if (c.install_note) note.textContent = c.install_note;
      row.appendChild(go1); row.appendChild(go2); row.appendChild(note); form.appendChild(row); card.appendChild(form);
      addBtn.onclick = () => { form.hidden = !form.hidden; };
      const payload = () => { const params = {}; for (const k in pin) params[k] = pin[k].value; const env = {}; for (const k in ein) env[k] = ein[k].value; return { id: c.id, name: nameIn.value.trim(), params, env }; };
      go1.onclick = async () => {
        go1.disabled = true;
        try {
          const r = await mcpPost(Object.assign({ action: "catalog_add" }, payload()));
          const st2 = (r.servers || {})[r.name || nameIn.value.trim()] || {};
          const made = (st2.created || []).length ? " \u00b7 created " + st2.created.join(", ") : "";
          note.textContent = st2.state === "ready" ? (again ? "on" : "added") + " \u00b7 " + plural(st2.tools, "tool") + made
            : "added \u00b7 " + (st2.state || "") + (st2.error ? ": " + st2.error.slice(0, 200) : "");
          renderMcp(); loadTools();
        } catch (e) { note.textContent = e.message; go1.disabled = false; }
      };
      go2.onclick = () => installCatalog(payload(), c);
      grid.appendChild(card);
    }
    cat.appendChild(grid); left.appendChild(cat);

    // custom server: CLI / Docker wrapper, native HTTP / SSE MCP URL, or Stdio MCP command
    const cust = document.createElement("div"); cust.className = "card"; cust.style.gap = "10px";
    cust.innerHTML = '<div class="skill-head"><div class="skill-id"><b>Add custom tool or MCP server</b><span class="src mono">wrap any local CLI / Docker tool (e.g. artex), connect an HTTP/SSE MCP endpoint (e.g. Burp Suite), or run a stdio MCP server</span></div></div>';
    let custMode = "cli";
    const modeBar = document.createElement("div"); modeBar.className = "seg-bar";
    const cn = inputEl("name (letters, digits, - _), e.g. artex or burp-lab");
    const cdesc = inputEl("1-line summary so the smart tool router knows when to load it");
    const wrapCmd = inputEl("base CLI or Docker command, e.g. artex  or  docker run --rm --network host mylab/artex");
    const wrapCwd = inputEl("working folder (optional), e.g. ~/lab");
    const wrapRo = document.createElement("input"); wrapRo.type = "checkbox";
    const wrapRoLbl = document.createElement("label"); wrapRoLbl.className = "hint"; wrapRoLbl.style.cssText = "display:flex;gap:8px;align-items:center";
    wrapRoLbl.append(wrapRo, "Read-only tool (runs without asking)");
    const curl = inputEl("http://127.0.0.1:9876/  (native Python SSE & Streamable HTTP — no Node/npx needed)");
    const ctrans = document.createElement("select"); ctrans.className = "text-input";
    for (const [v, l] of [["auto", "Auto (Streamable HTTP, then SSE)"], ["sse", "SSE only (Burp Suite)"], ["http", "Streamable HTTP"]]) {
      const o = document.createElement("option"); o.value = v; o.textContent = l; ctrans.appendChild(o);
    }
    const cauth = inputEl("Bearer token or Authorization header (optional)"); cauth.type = "password";
    const cc = inputEl("command, e.g. npx or uvx or python3"), ca = inputEl("arguments, space-separated, e.g. -y some-mcp-package --flag");
    const ce = textareaEl('environment as JSON (optional), e.g. {"API_KEY": "..."}', 3);
    const onDem = document.createElement("input"); onDem.type = "checkbox";
    const onDemLbl = document.createElement("label"); onDemLbl.className = "hint"; onDemLbl.style.cssText = "display:flex;gap:8px;align-items:center";
    onDemLbl.append(onDem, "On-demand only (never load schemas upfront unless matched or requested via bb__use_tools)");

    const cliFields = [formRow("CLI or Docker command", wrapCmd), formRow("working folder", wrapCwd), wrapRoLbl];
    const urlFields = [formRow("endpoint URL", curl), formRow("transport", ctrans), formRow("authorization (optional)", cauth)];
    const stdioFields = [formRow("command", cc), formRow("arguments", ca)];
    const syncCust = () => {
      modeBar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.cmode === custMode));
      cliFields.forEach((e) => (e.hidden = custMode !== "cli"));
      urlFields.forEach((e) => (e.hidden = custMode !== "url"));
      stdioFields.forEach((e) => (e.hidden = custMode !== "stdio"));
    };
    for (const [m, label] of [["cli", "CLI / Docker tool"], ["url", "HTTP / SSE URL"], ["stdio", "Stdio MCP"]]) {
      const b = document.createElement("button"); b.type = "button"; b.dataset.cmode = m; b.textContent = label;
      b.onclick = () => { custMode = m; syncCust(); };
      modeBar.appendChild(b);
    }
    cust.appendChild(modeBar);
    [formRow("name", cn), formRow("when to use / summary", cdesc), ...cliFields, ...urlFields, ...stdioFields, formRow("environment", ce), onDemLbl].forEach((e) => cust.appendChild(e));
    syncCust();
    const crow = document.createElement("div"); crow.style.cssText = "display:flex;gap:10px;align-items:center";
    const cb = document.createElement("button"); cb.type = "button"; cb.className = "solid-btn"; cb.textContent = "Add tool server"; const cnote = document.createElement("span"); cnote.className = "hint";
    cb.onclick = async () => {
      let env = {};
      try { env = ce.value.trim() ? JSON.parse(ce.value) : {}; } catch (e) { cnote.textContent = "environment must be a JSON object"; return; }
      const body = { action: "add", name: cn.value.trim(), description: cdesc.value.trim(), env, on_demand: onDem.checked };
      if (custMode === "cli") {
        body.wrap_cmd = wrapCmd.value.trim();
        body.cwd = wrapCwd.value.trim();
        body.readonly = wrapRo.checked;
      } else if (custMode === "url") {
        body.url = curl.value.trim();
        body.transport = ctrans.value;
        if (cauth.value.trim()) body.headers = { Authorization: cauth.value.trim().startsWith("Bearer ") ? cauth.value.trim() : "Bearer " + cauth.value.trim() };
      } else {
        body.command = cc.value.trim();
        body.args = ca.value.trim();
      }
      try { await mcpPost(body); cnote.textContent = "added"; renderMcp(); loadTools(); } catch (e) { cnote.textContent = e.message; }
    };
    crow.appendChild(cb); crow.appendChild(cnote); cust.appendChild(crow); left.appendChild(cust);
  }
  async function installCatalog(payload, c) {
    const pane = mcpPane("installing " + c.name + " \u00b7 " + payload.name);
    const pre = document.createElement("pre"); pre.className = "skill-body"; pre.style.whiteSpace = "pre-wrap"; pane.appendChild(pre);
    const append = (t) => { pre.textContent += t + "\n"; pre.scrollTop = pre.scrollHeight; };
    try {
      const resp = await fetch("/api/mcp", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ action: "install" }, payload)) });
      if (!resp.ok) { append("error: " + upstreamText(await resp.text())); return; }
      const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true }); const parts = buf.split("\n"); buf = parts.pop();
        for (const ln of parts) {
          if (!ln.startsWith("data:")) continue; let o; try { o = JSON.parse(ln.slice(5).trim()); } catch (e) { continue; }
          if (o.phase === "start") append("\u2014 " + (o.steps || []).length + " install step(s) on this computer \u2014");
          else if (o.phase === "done") { append("\u2014 " + (o.added ? "installed and added" : "stopped: exit " + o.exit) + " \u2014"); renderMcp(); loadTools(); }
          else if (o.error) append("error: " + o.error);
          else if (o.line != null) append(o.line);
        }
      }
    } catch (e) { append("error: " + e.message); }
  }

  /* ---------------- Deploy: serve a model with dgx-serve ---------------- */
  let activeDeployRunId = null;
  async function renderRecipes() {
    const left = $("recipes-left"); left.textContent = "";
    $("recipes-sub").textContent = "this computer, or any machine you add";
    left.appendChild(await machinesCard());
    left.appendChild(await rackCard());
    reattachDeployRun();
  }
  async function reattachDeployRun() {
    if (activeDeployRunId) return;
    // only into a pane nothing has been asked into: a Status or a recipe the user has just opened stays
    const untouched = () => !$("recipes-detail").querySelector(".skill-head");
    if (!untouched()) return;
    try {
      // This screen's own runs, by the names the server gives them (its "update" is the app updating itself,
      // and is not one). Asked kind by kind: the newest runs of every kind lose a serve behind 20 chat turns.
      const lists = await Promise.all(["rack", "deploy", "install", "update-rack"].map((kind) =>
        fetch("/api/runs?kind=" + kind + "&limit=50").then((r) => r.json()).catch(() => ({}))));
      // (a Status or Logs run belongs to the tab that reads it, and ends with it)
      const live = lists.flatMap((d) => d.runs || []).find((r) => (r.state === "running" || r.state === "queued") &&
        !["logs", "status"].includes((r.meta || {}).action));
      if (!live || activeDeployRunId || !untouched()) return;
      const pane = recipePane(live.title || ("Running \u00b7 " + live.kind));
      pane._setRun(live.id);
      const out = preBlock(pane, "output (re-attached)", "");
      const append = (t) => { out.textContent += t + "\n"; out.scrollTop = out.scrollHeight; };
      await attachDataFrames(live.id, (o) => {
        if (o.run) pane._setRun(o.run);
        if (o.line != null) append(o.line);
        else if (o.error) append("error: " + o.error);
        else if (o.phase === "done") {
          append("\u2014 finished: " + (o.killed ? o.killed : "exit " + o.exit) + " \u2014");
          pane._clearRun();
          loadModels();
          if (state.screen === "recipes") setTimeout(renderRecipes, 1200);
        }
      });
    } catch (e) {}
  }

  // POST that answers with data: frames (a run streamed to this tab): each object to onObj
  async function postFrames(url, body, onObj) {
    const resp = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error(upstreamText(await resp.text()));
    const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n"); buf = parts.pop();
      for (const ln of parts) {
        if (!ln.startsWith("data:")) continue;
        let o; try { o = JSON.parse(ln.slice(5).trim()); } catch (e) { continue; }
        onObj(o);
      }
    }
  }
  try { state.rack = localStorage.getItem("bb.rack") || ""; } catch (e) { state.rack = ""; }
  function setRack(name) {
    state.rack = name || "";
    try { localStorage.setItem("bb.rack", state.rack); } catch (e) {}
  }

  async function rackCard() {
    // Deploy: this computer or a paired machine, driven by `rack` (here, or over ssh), never by a console-made docker command
    let d = { ok: false };
    const want = state.rack || "";
    try { d = await (await fetch("/api/rack" + (want ? "?rack=" + encodeURIComponent(want) : ""))).json(); } catch (e) { d = { ok: false, error: e.message }; }
    if (want && Array.isArray(d.racks) && !d.racks.some((x) => x.name === want)) { setRack(""); return rackCard(); }
    const label = (x) => x.local ? "This computer" : x.name;
    const card = document.createElement("div");
    card.className = "card"; card.style.gap = "10px"; card.id = "deploy-card";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono"></span></div>';
    head.querySelector("b").textContent = d.name ? label(d) : "Deploy";
    head.querySelector(".src").textContent = d.local ? "" : (d.host || "") + (d.dir ? ":" + d.dir : "");
    card.appendChild(head);
    const bar = document.createElement("div"); bar.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const pick = document.createElement("select"); pick.className = "text-input"; pick.id = "rack-select";
    for (const x of d.racks || []) { const o = document.createElement("option"); o.value = x.name; o.textContent = x.local ? "This computer" : x.name + "  ·  " + x.ssh; pick.appendChild(o); }
    pick.value = d.name || "";
    pick.onchange = () => { setRack(pick.value); renderRecipes(); };
    if ((d.racks || []).length) bar.appendChild(pick);
    const add = document.createElement("button"); add.type = "button"; add.className = "ghost-btn"; add.id = "add-rack"; add.textContent = "Add a machine";
    bar.appendChild(add);
    let rm = null;
    if (d.name && !d.local) { rm = document.createElement("button"); rm.type = "button"; rm.className = "ghost-btn danger"; rm.textContent = "Remove"; bar.appendChild(rm); }
    card.appendChild(bar);
    const addHost = document.createElement("div"); card.appendChild(addHost);
    add.onclick = () => addRackForm(addHost);
    if (rm) rm.onclick = async () => {
      if (!(await askConfirm("Remove " + d.name + "? What it serves keeps running; this app stops driving it" + (d.paired ? " and takes its key back from " + d.host : "") + ".", { danger: true, okLabel: "Remove" }))) return;
      const also = await askConfirm("Also remove the gateway and the monitor that pairing added for " + d.name + "?", { okLabel: "Remove gateway & monitor", cancelLabel: "Keep them" });
      try {
        const r = await (await fetch("/api/racks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "remove", name: d.name, gateway: also, monitor: also }) })).json();
        if (r.error) throw new Error(r.error);
        if (r.note) showNotice(r.note);
      } catch (e) { showNotice("Could not remove it: " + e.message); }
      setRack(""); loadModels(); renderRecipes();
    };
    const plat = d.platform || {};
    const facts = [plat.description, d.rack_version ? "dgx-serve " + d.rack_version : "", d.serving ? "serving " + d.serving : (d.ok ? "nothing serving" : "")].filter(Boolean);
    if (facts.length) { const f = document.createElement("div"); f.className = "skill-desc"; f.id = "deploy-facts"; f.textContent = facts.join("  ·  "); card.appendChild(f); }
    if (d.dgx_serve && d.dgx_serve.note) card.appendChild(dgxServeState(d));
    if (d.local && d.installed === false) { card.appendChild(installHere(plat)); card.appendChild(askRecipe(d)); return card; }
    if (!d.ok) {
      const n = document.createElement("div"); n.className = "hint";
      n.textContent = d.enabled === false ? "Nothing to deploy to yet." : ((d.local ? "dgx-serve on this computer did not answer: " : d.name + " did not answer: ") + (d.error || ""));
      card.appendChild(n); return card;
    }
    const note = document.createElement("span"); note.className = "hint";
    const stream = async (action, recipe, confirmText) => {
      if (confirmText && !(await askConfirm(confirmText))) return;
      const pane = recipePane((action === "up" ? "Serve " + recipe : "rack " + action) + " · " + label(d));
      const out = preBlock(pane, "output", "");
      const append = (t) => { out.textContent += t + "\n"; out.scrollTop = out.scrollHeight; };
      note.textContent = "running…";
      try {
        await postFrames("/api/rack", { action, recipe, rack: d.name }, (o) => {
          if (o.run) pane._setRun(o.run);
          if (o.phase === "start") append("— " + o.cmd + " on " + (d.local ? "this computer" : o.host) + " —");
          else if (o.phase === "done") { pane._clearRun(); append("— finished: " + (o.killed ? o.killed : "exit " + o.exit) + " —"); note.textContent = o.exit === 0 ? "done" : "exit " + o.exit; if (o.exit === 0 && (action === "up" || action === "switch")) loadModels(); if (state.screen === "recipes") setTimeout(renderRecipes, 1500); }
          else if (o.error) append("error: " + o.error);
          else if (o.line != null) append(o.line);
        });
      } catch (e) { pane._clearRun(); append("error: " + e.message); note.textContent = ""; }
    };
    const read = async (name) => {
      note.textContent = "reading…";
      try {
        const x = await (await fetch("/api/rack", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "show", recipe: name, rack: d.name }) })).json();
        note.textContent = "";
        const pane = recipePane(x.file || ("recipes/" + name + ".env"));
        preBlock(pane, "recipe", x.text || x.error || "");
      } catch (e) { note.textContent = "failed: " + e.message; }
    };
    const all = d.recipes || [];
    const known = all.some((r) => r.here !== undefined) && !!d.here;
    const here = known ? all.filter((r) => r.here) : all;
    const other = known ? all.filter((r) => !r.here) : [];
    const lab = document.createElement("div"); lab.className = "glabel";
    lab.textContent = here.length ? "Recipes for " + (d.local ? "this computer" : d.name) : "No recipe runs on " + (d.local ? "this computer" : d.name) + " yet";
    card.appendChild(lab);
    const list = document.createElement("div"); list.style.cssText = "display:flex;flex-direction:column;gap:6px"; list.id = "deploy-recipes";
    const row = (r, runs) => {
      const el = document.createElement("div"); el.className = "deploy-row"; el.dataset.recipe = r.name;
      const id = document.createElement("div"); id.className = "deploy-id";
      const b = document.createElement("b"); b.textContent = r.name; id.appendChild(b);
      const m = document.createElement("span"); m.className = "deploy-meta"; m.textContent = [r.model, r.mode !== "solo" ? r.mode : "", r.weights_gb ? r.weights_gb.toFixed(1) + " GB" : "", r.engine].filter(Boolean).join("  ·  "); id.appendChild(m);
      el.appendChild(id);
      const verdict = document.createElement("span"); verdict.className = "pill deploy-fit";
      if (d.serving === r.name) { verdict.textContent = "serving now"; verdict.classList.add("ok"); }
      else if (!runs) { verdict.textContent = (r.platforms || []).join(", ") || "other machines"; }
      else if (r.fits === true) { verdict.textContent = "fits"; verdict.classList.add("ok"); }
      else if (r.fits === false) { verdict.textContent = "too big here"; verdict.classList.add("bad"); }
      else verdict.textContent = "size unknown";
      el.appendChild(verdict);
      const rd = document.createElement("button"); rd.type = "button"; rd.className = "ghost-btn"; rd.textContent = "Read"; rd.onclick = () => read(r.name);
      el.appendChild(rd);
      if (runs) {
        const up = document.createElement("button"); up.type = "button"; up.className = "solid-btn"; up.textContent = d.serving === r.name ? "Restart" : "Serve";
        up.onclick = () => stream("up", r.name, (r.fits === false ? r.name + " looks too big for " + label(d) + ": dgx-serve will say so before it starts. " : "") +
          "Serve " + r.name + " on " + label(d) + "? " + (d.serving ? "It stops " + d.serving + " first. " : "") + (r.weights_gb ? "The first time downloads about " + r.weights_gb.toFixed(1) + " GB." : ""));
        el.appendChild(up);
      }
      return el;
    };
    here.forEach((r) => list.appendChild(row(r, true)));
    card.appendChild(list);
    if (other.length) {
      const det = document.createElement("details"); det.className = "deploy-other";
      const sm = document.createElement("summary"); sm.className = "hint"; sm.textContent = "Recipes for other machines (" + other.length + ")";
      det.appendChild(sm);
      const ol = document.createElement("div"); ol.style.cssText = "display:flex;flex-direction:column;gap:6px;margin-top:6px";
      other.forEach((r) => ol.appendChild(row(r, false)));
      det.appendChild(ol); card.appendChild(det);
    }
    const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const down = document.createElement("button"); down.type = "button"; down.className = "ghost-btn"; down.textContent = "Stop serving";
    down.disabled = !d.serving;
    const st = document.createElement("button"); st.type = "button"; st.className = "ghost-btn"; st.textContent = "Status";
    const logs = document.createElement("button"); logs.type = "button"; logs.className = "ghost-btn"; logs.textContent = "Logs";
    [down, st, logs, note].forEach((e) => acts.appendChild(e));
    card.appendChild(acts);
    down.onclick = () => stream("down", "", "Stop serving on " + (d.local ? "this computer" : "every node of " + d.name) + "?");
    st.onclick = () => stream("status", "");
    logs.onclick = () => stream("logs", "");
    card.appendChild(hfPullBox(d, stream));
    card.appendChild(askRecipe(d));
    return card;
  }

  // Machines: what your ssh reaches, what each one is, what would serve there; one click to deploy
  async function machinesCard() {
    let d = { machines: [], here: null, at: 0 };
    try { d = await (await fetch("/api/machines")).json(); } catch (e) {}
    const card = document.createElement("div"); card.className = "card"; card.style.gap = "10px"; card.id = "machines-card";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b>Machines</b><span class="src mono"></span></div>';
    head.querySelector(".src").textContent = d.at ? "looked " + new Date(d.at).toLocaleTimeString() : "your ssh hosts and tailnet";
    const find = document.createElement("button"); find.type = "button"; find.className = "solid-btn"; find.id = "machines-find";
    find.textContent = d.at ? "Look again" : "Find machines"; head.appendChild(find);
    card.appendChild(head);
    const how = document.createElement("div"); how.className = "hint";
    how.textContent = "Asks the hosts in your ~/.ssh/config and your tailnet's machines, with your own ssh and never a password, what they are: OS, memory, GPU, disk. Nothing is installed by looking.";
    card.appendChild(how);
    const list = document.createElement("div"); list.style.cssText = "display:flex;flex-direction:column;gap:2px"; list.id = "machines-list";
    card.appendChild(list);
    find.onclick = async () => {
      find.disabled = true; find.textContent = "Looking…";
      try {
        const r = await fetch("/api/machines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "find" }) });
        if (!r.ok) throw new Error(upstreamText(await r.text()));
      } catch (e) { how.textContent = "Could not look: " + e.message; }
      renderRecipes();
    };
    const rows = (d.here && d.here.ok ? [d.here] : []).concat((d.machines || []).filter((m) => m.ok));
    state.needInfo = d.need_info || {};
    for (const m of rows) list.appendChild(machineRow(m));
    const off = (d.machines || []).filter((m) => !m.ok);
    if (off.length) {
      const det = document.createElement("details");
      const sm = document.createElement("summary"); sm.className = "hint"; sm.textContent = "Did not answer (" + off.length + ")";
      det.appendChild(sm);
      for (const m of off) {
        const r = document.createElement("div"); r.className = "deploy-meta"; r.style.padding = "4px 0";
        r.textContent = m.target + " — " + m.error + (m.kind === "password" ? ". Once, in a terminal: ssh-copy-id " + m.target + ", then look again." : "");
        det.appendChild(r);
      }
      card.appendChild(det);
    }
    return card;
  }
  function machineRow(m) {
    const local = m.target === "local";
    const el = document.createElement("div"); el.className = "deploy-row"; el.dataset.machine = m.target;
    const id = document.createElement("div"); id.className = "deploy-id";
    const b = document.createElement("b");
    b.textContent = local ? "This computer" : m.target + ((m.aliases || []).length > 1 ? "  (" + m.aliases.filter((a) => a !== m.target).join(", ") + ")" : "");
    id.appendChild(b);
    const meta = document.createElement("span"); meta.className = "deploy-meta"; meta.textContent = m.description || ""; id.appendChild(meta);
    const tags = document.createElement("span"); tags.className = "deploy-meta";
    tags.textContent = [m.rack ? m.rack.replace(/^rack /, "dgx-serve ").replace(/ \(.*$/, "") : "no dgx-serve yet", m.paired_as ? "paired as " + m.paired_as : "",
      m.serving ? "serving " + m.serving + " now" : "",
      m.platform !== "unsupported" ? "about " + Math.round((m.budget_mb || 0) / 1024) + " GiB for models" : ""].filter(Boolean).join("  ·  ");
    id.appendChild(tags);
    el.appendChild(id);
    if (m.platform === "unsupported") {
      const n = document.createElement("span"); n.className = "pill"; n.textContent = m.why_not || "cannot serve"; el.appendChild(n);
      return el;
    }
    if (m.worker_of) {
      const n = document.createElement("span"); n.className = "pill"; n.textContent = "a worker in " + m.worker_of + "'s rack: deploy on " + m.worker_of; el.appendChild(n);
      return el;
    }
    if (m.share) {
      const n = document.createElement("span"); n.className = "pill"; n.textContent = "a rack's worker: it serves its share of a model from another machine; deploy on that rack's head"; el.appendChild(n);
      return el;
    }
    const recs = m.recipes || [];
    const sel = document.createElement("select"); sel.className = "text-input"; sel.style.maxWidth = "260px";
    for (const r of recs) {
      const o = document.createElement("option"); o.value = r.name;
      o.textContent = r.name + "  ·  " + (r.weights_gb ? r.weights_gb.toFixed(1) + " GB" : "size ?") + "  ·  " + (r.fits === true ? "fits" : r.fits === false ? (r.note || "too big") : r.note || "size unknown");
      o.disabled = r.fits === false;
      sel.appendChild(o);
    }
    const best = recs.find((r) => r.fits === true);
    if (best) sel.value = best.name;
    const sug = document.createElement("span"); sug.className = "pill ok"; sug.textContent = best ? "suggested: " + best.name : "nothing fits";
    if (!best) sug.className = "pill";
    const dep = document.createElement("button"); dep.type = "button"; dep.className = "solid-btn"; dep.textContent = "Deploy"; dep.disabled = !recs.length;
    [sug, sel, dep].forEach((x) => el.appendChild(x));
    dep.onclick = () => deployTo(m, sel.value);
    // what only the user can install there (it asks for a password): one line each, in a terminal
    for (const what of m.needs || []) {
      dep.disabled = true; dep.title = "install what it needs first, then Find machines again";
      const nr = document.createElement("div"); nr.className = "plane-need"; nr.dataset.need = what;
      const t = document.createElement("span"); t.textContent = "Needs " + ((state.needInfo || {})[what] || what) + "."; nr.appendChild(t);
      const ib = document.createElement("button"); ib.type = "button"; ib.className = "ghost-btn"; ib.textContent = "Install in a terminal";
      ib.onclick = async () => {
        ib.disabled = true;
        try {
          const r = await (await fetch("/api/machines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "install", target: m.target, what }) })).json();
          if (r.error) throw new Error(r.error);
          if (r.opened) ib.textContent = "Opened: run it, then Find machines again";
          else { ib.hidden = true; const c = document.createElement("code"); c.textContent = r.command; nr.appendChild(document.createTextNode(" Run this there: ")); nr.appendChild(c); }
        } catch (e) { ib.textContent = "Could not open a terminal: " + e.message; }
      };
      nr.appendChild(ib); id.appendChild(nr);
    }
    return el;
  }
  async function deployTo(m, recipe) {
    const local = m.target === "local";
    const where = local ? "this computer" : m.target;
    const steps = (m.rack ? "" : "install dgx-serve there (into ~/dgx-serve), ") + (local || m.paired_as ? "" : "pair it (this app's own key, allowed to run rack and nothing else), ") + "serve " + recipe + " and add it as a gateway";
    if (!(await askConfirm("Deploy " + recipe + " on " + where + "?\n\nByteBunker will " + steps + ". " + (m.serving ? m.serving + ", which " + where + " serves now, stops." : "Whatever " + where + " serves now stops."), { okLabel: "Deploy" }))) return;
    const pane = recipePane("Deploy " + recipe + " · " + where);
    const out = preBlock(pane, "output", "");
    const append = (t) => { out.textContent += t + "\n"; out.scrollTop = out.scrollHeight; };
    let rack = null;
    try {
      await postFrames("/api/machines", { action: "deploy", target: m.target, recipe }, (o) => {
        if (o.run) pane._setRun(o.run);
        if (o.line != null) append(o.line);
        else if (o.error) append("error: " + o.error);
        else if (o.needs_key) { append("Your ssh to " + o.needs_key.target + " wants a password. On it, run once:\n  " + o.needs_key.command + "\nthen Deploy again."); }
        else if (o.deployed) rack = o.deployed.rack;
        else if (o.phase === "done") { pane._clearRun(); append("— " + (o.exit === 0 ? "done" : "stopped (exit " + o.exit + ")") + " —"); }
      });
    } catch (e) { pane._clearRun(); append("error: " + e.message); }
    if (rack) { setRack(rack); loadModels(); setTimeout(renderRecipes, 800); }
  }

  // This computer, before dgx-serve is here: what serving here takes, and one button
  function installHere(plat) {
    const box = document.createElement("div"); box.style.cssText = "display:flex;flex-direction:column;gap:8px"; box.id = "install-here";
    const t = document.createElement("div"); t.className = "skill-desc";
    t.textContent = "Serve models on this computer with dgx-serve, ByteBunker's model server. It installs into ~/dgx-serve and adds the rack command; nothing runs until you pick a recipe and Serve. After that, what it serves shows up in the Playground by itself.";
    box.appendChild(t);
    if (plat.support_note) { const n = document.createElement("div"); n.className = "hint"; n.textContent = plat.support_note; box.appendChild(n); }
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center";
    const go = document.createElement("button"); go.type = "button"; go.className = "solid-btn"; go.id = "install-here-btn"; go.textContent = "Install dgx-serve on this computer";
    go.disabled = plat.supported === false;
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(go); row.appendChild(note); box.appendChild(row);
    go.onclick = async () => {
      go.disabled = true; note.textContent = "installing…";
      const pane = recipePane("Install dgx-serve · this computer");
      const out = preBlock(pane, "output", "");
      const append = (x) => { out.textContent += x + "\n"; out.scrollTop = out.scrollHeight; };
      let ok = false;
      try {
        await postFrames("/api/racks", { action: "install", target: "local" }, (o) => {
          if (o.run) pane._setRun(o.run);
          if (o.line != null) append(o.line);
          else if (o.error) append("error: " + o.error);
          else if (o.installed) ok = true;
          else if (o.phase === "done") pane._clearRun();
        });
      } catch (e) { pane._clearRun(); append("error: " + e.message); }
      note.textContent = ok ? "done" : "did not finish: the log says why";
      go.disabled = false;
      if (ok) { setRack("local"); renderRecipes(); }
    };
    return box;
  }

  // A machine whose dgx-serve is not the one this app carries: what it is, and Update where this app may
  function dgxServeState(d) {
    const ds = d.dgx_serve, where = d.local ? "this computer" : d.name;
    const row = document.createElement("div"); row.id = "dgx-serve-state"; row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const say = document.createElement("span"); say.className = "hint"; say.textContent = "dgx-serve on " + where + ": " + ds.note + ".";
    row.appendChild(say);
    if (!ds.can_update) return row;
    const go = document.createElement("button"); go.type = "button"; go.className = "ghost-btn"; go.id = "dgx-serve-update"; go.textContent = "Update dgx-serve";
    const note = document.createElement("span"); note.className = "hint";
    row.appendChild(go); row.appendChild(note);
    go.onclick = async () => {
      const blind = ds.state === "unknown" ? "\n\nIt does not say which commit it is, so this app cannot tell whether it is older or newer than " + ds.here + "." : "";
      if (!(await askConfirm("Update dgx-serve on " + where + " to " + ds.here + "?\n\nWhat it serves keeps running." + (d.local ? "" : " This uses your own ssh to " + d.host + ".") + blind, { okLabel: "Update" }))) return;
      go.disabled = true; note.textContent = "updating…";
      const pane = recipePane("Update dgx-serve · " + where);
      const out = preBlock(pane, "output", "");
      const append = (x) => { out.textContent += x + "\n"; out.scrollTop = out.scrollHeight; };
      let ok = false;
      try {
        await postFrames("/api/racks", { action: "update", name: d.name }, (o) => {
          if (o.run) pane._setRun(o.run);
          if (o.line != null) append(o.line);
          else if (o.error) append("error: " + o.error);
          else if (o.updated) ok = true;
          else if (o.phase === "done") pane._clearRun();
        });
      } catch (e) { pane._clearRun(); append("error: " + e.message); }
      note.textContent = ok ? "done" : "did not finish: the log says why";
      go.disabled = false;
      if (ok) renderRecipes();
    };
    return row;
  }

  // What `rack fit --json` prints (dgx-serve's py/fit.py), in words: a verdict for
  // each node count or, for a repo of GGUF files, one for each file. It fits
  // when one of them does. null: nothing it prints that this knows.
  function fitSays(f) {
    const says = (v, usable) => "needs ~" + v.needs_gb + " GB of " + usable + " usable, " + (v.fits ? "fits" : "does not fit") +
      (v.fits && v.max_context ? ", up to " + (v.max_context < 10000 ? v.max_context.toLocaleString() : Math.floor(v.max_context / 1000) + "k") + " tokens of context" : "");
    const rows = (f.verdicts || []).map((v) => [!!v.fits, plural(v.nodes, "node") + ": " + says(v, v.usable_gb)])
      .concat((f.quants || []).map((q) => [!!q.fits, q.file + ": " + says(q, f.usable_gb)]));
    return rows.length ? { fits: rows.some((r) => r[0]), text: rows.map((r) => r[1]).join("\n") } : null;
  }

  // Direct Hugging Face check/pull/scaffold: rack fit, rack pull, and rack new
  function hfPullBox(d, stream) {
    const box = document.createElement("div");
    box.id = "hf-pull-box";
    box.style.cssText = "display:flex;flex-direction:column;gap:8px;padding-top:10px;border-top:1px solid var(--soft)";
    const top = document.createElement("div");
    top.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const lab = document.createElement("span");
    lab.className = "hint";
    lab.textContent = "Hugging Face model:";
    const inp = inputEl("org/model (e.g. Qwen/Qwen3-8B or bartowski/Qwen3-8B-GGUF)");
    inp.id = "hf-model-input";
    inp.style.cssText = "flex:1;min-width:240px";
    const fitBtn = document.createElement("button");
    fitBtn.type = "button"; fitBtn.className = "ghost-btn"; fitBtn.id = "hf-fit-btn"; fitBtn.textContent = "Check fit";
    const pullBtn = document.createElement("button");
    pullBtn.type = "button"; pullBtn.className = "ghost-btn"; pullBtn.id = "hf-pull-btn"; pullBtn.textContent = "Pull weights";
    top.append(lab, inp, fitBtn, pullBtn);
    const canNew = d.local || !d.paired;
    let newBtn = null;
    if (canNew) {
      newBtn = document.createElement("button");
      newBtn.type = "button"; newBtn.className = "ghost-btn"; newBtn.id = "hf-new-btn"; newBtn.textContent = "New recipe";
      newBtn.title = "Scaffold a custom dgx-serve recipe for this Hugging Face repo";
      top.appendChild(newBtn);
    }
    const verdict = document.createElement("div");
    verdict.className = "hint mono";
    verdict.hidden = true;
    box.append(top, verdict);

    fitBtn.onclick = async () => {
      const ref = inp.value.trim();
      if (!ref) { inp.focus(); return; }
      fitBtn.disabled = true; verdict.hidden = false; verdict.style.color = "var(--muted)"; verdict.textContent = "Checking memory fit on Hugging Face\u2026";
      try {
        const res = await (await fetch("/api/rack", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "fit", ref, rack: d.name }),
        })).json();
        if (res.error && !res.fit) throw new Error(res.error);
        const f = fitSays(res.fit || {});
        verdict.style.whiteSpace = "pre-wrap";      // (a line for each verdict)
        if (f && f.fits) {
          verdict.style.color = "var(--ok)";
          verdict.textContent = "\u2713 fits here\n" + f.text;
        } else if (f) {
          verdict.style.color = "var(--err)";
          verdict.textContent = "\u2717 too large here\n" + f.text;
        } else {
          verdict.style.color = "var(--fg)";
          verdict.textContent = res.text || JSON.stringify(res.fit || {});
        }
      } catch (e) {
        verdict.style.color = "var(--err)";
        verdict.textContent = "fit check failed: " + e.message;
      } finally {
        fitBtn.disabled = false;
      }
    };

    pullBtn.onclick = () => {
      const ref = inp.value.trim();
      if (!ref) { inp.focus(); return; }
      const where = d.local ? "this computer" : d.name;
      stream("pull", ref, "Pull " + ref + " onto " + where + "?\n\ndgx-serve downloads and verifies shards into the Hugging Face cache.");
    };

    if (newBtn) {
      newBtn.onclick = async () => {
        const hf = inp.value.trim();
        if (!hf || !hf.includes("/")) {
          verdict.hidden = false; verdict.style.color = "var(--err)";
          verdict.textContent = "Enter a Hugging Face repo id as org/model first.";
          inp.focus(); return;
        }
        const slug = hf.split("/").pop().toLowerCase().replace(/-(gguf|mlx|awq|gptq)$/i, "").replace(/[^a-z0-9._-]+/g, "-").replace(/^-|-$/g, "").slice(0, 48) || "custom-model";
        newBtn.disabled = true;
        try {
          const res = await (await fetch("/api/rack", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "new", recipe: slug, hf, rack: d.name }),
          })).json();
          if (res.error) throw new Error(res.error);
          const pane = recipePane("New recipe \u00b7 " + slug);
          preBlock(pane, "scaffolded", res.text || ("Created recipe " + slug + " for " + hf));
          renderRecipes();
        } catch (e) {
          verdict.hidden = false; verdict.style.color = "var(--err)";
          verdict.textContent = e.message;
        } finally {
          newBtn.disabled = false;
        }
      };
    }
    return box;
  }

  // Ask for a recipe: the user's own mail app, filled in; nothing leaves from here
  function askRecipe(d) {
    const box = document.createElement("div"); box.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding-top:8px;border-top:1px solid var(--soft)";
    const lab = document.createElement("span"); lab.className = "hint"; lab.textContent = "A model with no recipe yet?";
    const what = inputEl("model name or Hugging Face link"); what.id = "ask-recipe-model"; what.style.minWidth = "240px";
    const ask = document.createElement("button"); ask.type = "button"; ask.className = "ghost-btn"; ask.id = "ask-recipe"; ask.textContent = "Ask for a recipe";
    [lab, what, ask].forEach((e) => box.appendChild(e));
    ask.onclick = () => {
      const m = what.value.trim();
      if (!m) { what.focus(); return; }
      const plat = d.platform || {};
      const body = "Please add a dgx-serve recipe for:\n" + m + "\n\nWhere I would serve it: " + (plat.description || (d.local ? "this computer" : "a " + (d.here || "machine"))) +
        (d.rack_version ? "\ndgx-serve: " + d.rack_version : "") + "\nByteBunker: " + (d.app_version || "") + "\n";
      openOut("mailto:support@bytebunkerlabs.ai?subject=" + encodeURIComponent("Recipe request: " + m) + "&body=" + encodeURIComponent(body));
    };
    return box;
  }

  // Add a rack: pair over ssh, show what was found, keep what you tick
  function addRackForm(host) {
    host.textContent = "";
    const box = document.createElement("div"); box.className = "card"; box.style.gap = "8px"; box.id = "add-rack-form";
    const h = document.createElement("div"); h.className = "skill-head";
    h.innerHTML = '<div class="skill-id"><b>Add a machine</b><span class="src mono">a Spark, a Linux GPU box, a Mac, a Windows PC&rsquo;s WSL2: as you reach it with ssh (the head, for a cluster)</span></div>';
    box.appendChild(h);
    const how = document.createElement("div"); how.className = "hint";
    how.textContent = "ByteBunker asks it once with your own ssh. dgx-serve there adds this app's own key, allowed to run rack and nothing else, and says where its engine and monitor are.";
    box.appendChild(how);
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const target = inputEl("you@host, or a host from ~/.ssh/config"); target.id = "rack-target"; target.style.minWidth = "260px";
    const pair = document.createElement("button"); pair.type = "button"; pair.className = "solid-btn"; pair.textContent = "Pair"; pair.id = "rack-pair";
    const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "ghost-btn"; cancel.textContent = "Cancel";
    const note = document.createElement("span"); note.className = "hint";
    [target, pair, cancel, note].forEach((e) => row.appendChild(e));
    box.appendChild(row);
    const log = document.createElement("pre"); log.className = "skill-body"; log.style.whiteSpace = "pre-wrap"; log.hidden = true;
    const result = document.createElement("div"); result.style.cssText = "display:flex;flex-direction:column;gap:8px";
    box.appendChild(log); box.appendChild(result);
    host.appendChild(box);
    cancel.onclick = () => { host.textContent = ""; };
    const go = async () => {
      const t = target.value.trim();
      if (!t) { target.focus(); return; }
      log.hidden = false; log.textContent = ""; result.textContent = ""; pair.disabled = true; note.textContent = "pairing…";
      const say = (x) => { log.textContent += x + "\n"; };
      try {
        await postFrames("/api/racks", { action: "pair", target: t }, (o) => {
          if (o.line != null) say(o.line);
          else if (o.error) { say("error: " + o.error); note.textContent = ""; if (/dgx-serve is not on /.test(o.error)) offerInstall(result, t, say, host); }
          else if (o.needs_key) needsKey(result, o.needs_key, go);
          else if (o.found) foundRack(result, o.found, host);
          else if (o.phase === "done") note.textContent = o.exit === 0 ? "" : note.textContent;
        });
      } catch (e) { say("error: " + e.message); }
      pair.disabled = false; if (note.textContent === "pairing…") note.textContent = "";
    };
    pair.onclick = go;
    target.onkeydown = (e) => { if (e.key === "Enter") go(); };
    target.focus();
  }
  // pairing found no rack there: install dgx-serve with your own ssh, then pair, in one run
  function offerInstall(box, target, say, host) {
    box.textContent = "";
    const t = document.createElement("div"); t.className = "skill-desc";
    t.textContent = "ByteBunker can install dgx-serve on " + target + " now, with your own ssh: it puts dgx-serve into ~/dgx-serve there, adds the rack command and checks what serving there needs, then pairs. (A Windows PC: give its WSL2 Ubuntu, as you reach it with ssh.)";
    box.appendChild(t);
    const b = document.createElement("button"); b.type = "button"; b.className = "solid-btn"; b.id = "rack-install"; b.textContent = "Install dgx-serve on " + target;
    box.appendChild(b);
    b.onclick = async () => {
      b.disabled = true;
      try {
        await postFrames("/api/racks", { action: "install", target }, (o) => {
          if (o.line != null) say(o.line);
          else if (o.error) say("error: " + o.error);
          else if (o.needs_key) needsKey(box, o.needs_key, () => offerInstall(box, target, say, host));
          else if (o.found) foundRack(box, o.found, host);
        });
      } catch (e) { say("error: " + e.message); }
      b.disabled = false;
    };
  }
  function needsKey(box, need, again) {
    box.textContent = "";
    const t = document.createElement("div"); t.className = "skill-desc";
    t.textContent = "Your ssh to " + need.target + " wants a password, so ByteBunker cannot sign in by itself. On " + need.target + ", run this once (it adds this app's key, allowed to run rack and nothing else), then pair again:";
    box.appendChild(t);
    box.appendChild(helpDom("```\n" + need.command + "\n```"));
    const b = document.createElement("button"); b.type = "button"; b.className = "solid-btn"; b.textContent = "Pair again"; b.onclick = again;
    box.appendChild(b);
  }
  function foundRack(box, f, host) {
    box.textContent = "";
    const t = document.createElement("div"); t.className = "skill-desc"; t.id = "rack-found";
    const s = (f.engine || {}).serving;
    t.textContent = f.name + " · " + (f.platform || "?") + " · dgx-serve " + (f.rack_version || "?") +
      "\nengine: " + (f.engine.url ? f.engine.url + (s ? "  ·  serving " + (s.recipe || s.model) + (s.served_name ? " as " + s.served_name : "") : "  ·  nothing serving yet") : "not reachable from here (tried " + (f.tried || []).join(", ") + ")") +
      "\nmonitor: " + (f.monitor.url ? f.monitor.url : f.monitor.running ? "running, but not reachable from here" : "not running (on the rack: rack monitor up)");
    t.style.whiteSpace = "pre-wrap";
    box.appendChild(t);
    const tick = (label, on, id) => {
      const l = document.createElement("label"); l.style.cssText = "display:flex;gap:8px;align-items:center";
      const c = document.createElement("input"); c.type = "checkbox"; c.checked = on; c.disabled = !on; c.id = id;
      l.appendChild(c); l.appendChild(document.createTextNode(label)); box.appendChild(l); return c;
    };
    const gw = tick("Chat with what it serves (its engine becomes a gateway)", !!f.engine.url, "rack-add-gateway");
    const mon = tick("Show it on Cluster (its monitor)", !!f.monitor.url, "rack-add-monitor");
    const save = document.createElement("button"); save.type = "button"; save.className = "solid-btn"; save.textContent = "Save " + f.name; save.id = "rack-save";
    const note = document.createElement("span"); note.className = "hint";
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center"; row.appendChild(save); row.appendChild(note);
    box.appendChild(row);
    save.onclick = async () => {
      save.disabled = true;
      try {
        const r = await (await fetch("/api/racks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "save", pairing: f.pairing, gateway: gw.checked, monitor: mon.checked }) })).json();
        if (r.error) throw new Error(r.error);
        setRack(r.rack.name);
        host.textContent = "";
        loadModels();
        renderRecipes();
      } catch (e) { note.textContent = e.message; save.disabled = false; }
    };
  }

  function recipePane(title) {
    const pane = $("recipes-detail"); pane.textContent = "";
    const h = document.createElement("div"); h.className = "skill-head";
    const idDiv = document.createElement("div"); idDiv.className = "skill-id";
    const b = document.createElement("b"); b.textContent = title;
    idDiv.appendChild(b);
    const stopBtn = document.createElement("button");
    stopBtn.type = "button"; stopBtn.className = "ghost-btn danger"; stopBtn.id = "deploy-stop-btn"; stopBtn.textContent = "Stop";
    stopBtn.hidden = true;
    let currentRid = null;
    stopBtn.onclick = () => {
      if (!currentRid) return;
      stopBtn.disabled = true; stopBtn.textContent = "Stopping\u2026";
      fetch("/api/runs/" + encodeURIComponent(currentRid) + "/cancel", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }).catch(() => {});
    };
    pane._setRun = (rid) => {
      currentRid = rid; activeDeployRunId = rid;
      stopBtn.hidden = !rid; stopBtn.disabled = false; stopBtn.textContent = "Stop";
    };
    pane._clearRun = () => {
      currentRid = null; activeDeployRunId = null; stopBtn.hidden = true;
    };
    h.append(idDiv, stopBtn);
    pane.appendChild(h);
    return pane;
  }

  function preBlock(pane, label, text) {
    const l = document.createElement("div"); l.className = "glabel"; l.textContent = label;
    const pre = document.createElement("pre"); pre.className = "skill-body"; pre.style.whiteSpace = "pre-wrap"; pre.textContent = text;
    pane.appendChild(l); pane.appendChild(pre);
    return pre;
  }

  /* ---------------- agents (harness) ---------------- */
  // Court: the master's roles, named and tuned by you; sent with every run
  async function courtCard() {
    let d = { defaults: [], court: { roles: {} } };
    try { d = await (await fetch("/api/agents/court")).json(); } catch (e) {}
    let card = $("agents-court");
    if (card && card.dataset.dirty === "1") return;          // never redraw over your unsaved edits
    if (!card) {
      card = document.createElement("div"); card.className = "card"; card.id = "agents-court"; card.style.gap = "8px"; card.dataset.apane = "settings";
      $("agents-master").parentNode.insertBefore(card, $("agents-master").nextSibling);
    }
    card.textContent = "";
    card.oninput = card.onchange = () => { card.dataset.dirty = "1"; };
    // what a hand wrote into the config (or a server that could not answer) draws the card all the same
    const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
    if (!Array.isArray(d.defaults)) d.defaults = [];
    const court = JSON.parse(JSON.stringify(isObj(d.court) ? d.court : { roles: {} }));
    if (!isObj(court.roles)) court.roles = {};
    if (!isObj(court.access)) court.access = { folders: {}, mcp_servers: [] };
    if (!isObj(court.access.folders)) court.access.folders = {};
    // a list of names; a config written by hand (or by an old version) may hold an object of settings
    const shared = court.access.mcp_servers;
    court.access.mcp_servers = Array.isArray(shared) ? shared : shared && typeof shared === "object" ? Object.keys(shared)
      : typeof shared === "string" && shared.trim() ? [shared.trim()] : [];
    const defaultsById = Object.fromEntries((d.defaults || []).map((r) => [r.id, r]));
    // a role may hold data only if it never uses the network (the data could leave)
    const canHold = (rid, o) => { const b = defaultsById[rid] || defaultsById[o.base] || {}; return !o.network && !(b.network && o.network !== false); };
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b></b><span class="src mono">the roles your master spawns</span></div>';
    head.querySelector("b").textContent = (d.master_name || "Sultan") + "'s court";
    card.appendChild(head);
    const how = document.createElement("div"); how.className = "hint";
    how.appendChild(helpDom("Name each role in your own words, turn roles off, or add your own. The master still spawns them by their id; your names are how it and this app speak of them. Sent with every run. → [The court](help:court)"));
    card.appendChild(how);
    if (!d.harness_knows) {
      const n = document.createElement("div"); n.className = "msg-note";
      n.textContent = "The worker's harness is older and runs the built-in court: Work here (Agent plane) brings the newer one.";
      card.appendChild(n);
    }
    const list = document.createElement("div"); list.style.cssText = "display:flex;flex-direction:column"; card.appendChild(list);
    const ids = d.defaults.map((r) => r.id);
    const rows = d.defaults.map((r) => ({ id: r.id, builtin: r })).concat(
      Object.keys(court.roles).filter((id) => !ids.includes(id)).map((id) => ({ id, builtin: null })));
    const num = (v, ph, title) => { const i = inputEl(ph); i.type = "number"; i.min = "1"; i.value = v == null ? "" : v; i.title = title; i.style.width = "92px"; return i; };
    for (const row of rows) {
      const b = row.builtin, o = court.roles[row.id] || (court.roles[row.id] = {});
      const el = document.createElement("div"); el.className = "deploy-row court-row"; el.dataset.role = row.id;
      const on = document.createElement("input"); on.type = "checkbox"; on.checked = o.enabled !== false; on.title = "in this court";
      on.onchange = () => { if (on.checked) delete o.enabled; else o.enabled = false; el.classList.toggle("off", !on.checked); };
      el.classList.toggle("off", o.enabled === false);
      const id = document.createElement("div"); id.className = "deploy-id";
      const top = document.createElement("div"); top.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
      const rid = document.createElement("code"); rid.textContent = row.id; top.appendChild(rid);
      const name = inputEl(b && b.suggest ? "your name, e.g. " + b.suggest : "your name for it"); name.value = o.display || ""; name.style.maxWidth = "240px";
      name.oninput = () => { o.display = name.value.trim(); };
      top.appendChild(name);
      if (!b) { const base = document.createElement("span"); base.className = "pill"; base.textContent = "yours, from " + (o.base || "?"); top.appendChild(base); }
      id.appendChild(top);
      const what = document.createElement("span"); what.className = "deploy-meta";
      what.textContent = (o.description || (b && b.what) || "") + (b ? "  ·  " + (b.thinking ? "thinks deeply" : "fast") + (b.network ? ", may use the network" : "") : "");
      id.appendChild(what);
      const tune = document.createElement("div"); tune.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
      const tok = num(o.max_tokens, b && b.max_tokens ? String(b.max_tokens) : "tokens", "longest answer, in tokens");
      const min = num(o.timeout_s ? Math.round(o.timeout_s / 60) : null, b && b.timeout_s ? String(Math.round(b.timeout_s / 60)) : "minutes", "time limit, in minutes");
      tok.oninput = () => { o.max_tokens = tok.value ? +tok.value : undefined; };
      min.oninput = () => { o.timeout_s = min.value ? +min.value * 60 : undefined; };
      const tl = document.createElement("span"); tl.className = "deploy-meta"; tl.textContent = "tokens";
      const ml = document.createElement("span"); ml.className = "deploy-meta"; ml.textContent = "min";
      [tok, tl, min, ml].forEach((x) => tune.appendChild(x));
      if (!b) {
        const rm = document.createElement("button"); rm.type = "button"; rm.className = "ghost-btn danger"; rm.textContent = "Remove";
        rm.onclick = () => { delete court.roles[row.id]; el.remove(); }; tune.appendChild(rm);
      }
      id.appendChild(tune);
      // what this role may read: folders and MCP servers from Access, below
      const folders = Object.keys(court.access.folders), servers = court.access.mcp_servers;
      if (canHold(row.id, o) && (folders.length || servers.length || (b && b.needs_access))) {
        const acc = document.createElement("div"); acc.className = "court-access";
        const lab = document.createElement("span"); lab.className = "deploy-meta"; lab.textContent = "reads:"; acc.appendChild(lab);
        const chip = (text, checked, onchange, title) => {
          const l = document.createElement("label"); l.className = "chk"; l.title = title || "";
          const c = document.createElement("input"); c.type = "checkbox"; c.checked = checked; c.onchange = () => onchange(c.checked);
          l.appendChild(c); l.appendChild(document.createTextNode(" " + text)); acc.appendChild(l); return c;
        };
        const toggle = (key, val, on) => { const set = new Set(o[key] || []); if (on) set.add(val); else set.delete(val); o[key] = [...set]; if (!o[key].length) delete o[key]; };
        for (const f of folders) chip("/data/" + f, (o.data || []).includes(f), (v) => toggle("data", f, v), court.access.folders[f] + " on the worker, read-only");
        for (const sname of servers) {
          const g = sname + "__*";
          chip(sname + " tools", (o.mcp || []).includes(g), (v) => toggle("mcp", g, v), "its read-only tools, through the broker");
          chip("and changes", (o.write_tools || []).includes(g), (v) => toggle("write_tools", g, v), sname + ": also the tools that may change things");
        }
        if (!folders.length && !servers.length) {
          const n = document.createElement("span"); n.className = "deploy-meta";
          n.textContent = "nothing yet: add a folder or share an MCP server under Access"; acc.appendChild(n);
        }
        id.appendChild(acc);
      } else if (!canHold(row.id, o) && (o.data || o.mcp)) {
        delete o.data; delete o.mcp; delete o.write_tools;
      }
      el.appendChild(on); el.appendChild(id);
      list.appendChild(el);
    }
    // Access: what the court can give roles to read
    const acc = document.createElement("details"); acc.className = "court-access-box"; acc.open = !!(Object.keys(court.access.folders).length || court.access.mcp_servers.length);
    const asum = document.createElement("summary"); asum.className = "hint"; asum.textContent = "Access: folders and MCP tools roles may read"; acc.appendChild(asum);
    const aw = document.createElement("div"); aw.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:6px"; acc.appendChild(aw);
    const ah = document.createElement("div"); ah.className = "hint";
    ah.appendChild(helpDom("A role you tick above reads these and nothing else: folders read-only at /data/<name>, MCP tools through the worker's broker (read-only ones unless you tick \u201cand changes\u201d). A role that uses the network can never hold data. → [Agents and your data](help:court)"));
    aw.appendChild(ah);
    if (!d.harness_access) { const n = document.createElement("div"); n.className = "msg-note"; n.textContent = "The worker's harness is older and gives roles no data: Work here (Agent plane) brings the newer one."; aw.appendChild(n); }
    for (const [fname, fpath] of Object.entries(court.access.folders)) {
      const r = document.createElement("div"); r.className = "court-folder"; r.style.cssText = "display:flex;gap:8px;align-items:center";
      const c = document.createElement("code"); c.textContent = "/data/" + fname; r.appendChild(c);
      const pth = document.createElement("span"); pth.className = "deploy-meta mono"; pth.textContent = fpath; r.appendChild(pth);
      const x = document.createElement("button"); x.type = "button"; x.className = "ghost-btn danger"; x.textContent = "Remove";
      x.onclick = () => { delete court.access.folders[fname]; for (const k of Object.keys(court.roles)) { const ro = court.roles[k]; if (ro.data) { ro.data = ro.data.filter((y) => y !== fname); if (!ro.data.length) delete ro.data; } } save().then(courtCard); };
      r.appendChild(x); aw.appendChild(r);
    }
    const fr = document.createElement("div"); fr.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const fn = inputEl("name, e.g. sales"); fn.style.maxWidth = "140px"; fn.id = "court-folder-name";
    const fp = inputEl("path on the worker, e.g. ~/data/sales"); fp.style.flex = "1"; fp.style.minWidth = "200px"; fp.id = "court-folder-path";
    const fb = document.createElement("button"); fb.type = "button"; fb.className = "ghost-btn"; fb.textContent = "Add folder"; fb.id = "court-folder-add";
    fb.onclick = () => {
      const k = fn.value.trim().toLowerCase(), v = fp.value.trim();
      if (!/^[a-z][a-z0-9_-]{0,31}$/.test(k)) { fn.focus(); note.textContent = "a folder name of lower-case letters"; return; }
      if (!/^[\/~]/.test(v)) { fp.focus(); note.textContent = "a full path on the worker: /… or ~/…"; return; }
      court.access.folders[k] = v; save().then(courtCard);
    };
    [fn, fp, fb].forEach((x) => fr.appendChild(x)); aw.appendChild(fr);
    const ms = document.createElement("div"); ms.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const ml0 = document.createElement("span"); ml0.className = "deploy-meta"; ml0.textContent = "MCP servers shared with agents:"; ms.appendChild(ml0);
    if (!(d.mcp || []).length) { const n = document.createElement("span"); n.className = "deploy-meta"; n.textContent = "none yet: add one in Tools \u2192 MCP servers"; ms.appendChild(n); }
    for (const m of d.mcp || []) {
      const l = document.createElement("label"); l.className = "chk"; l.title = m.ok_name ? "runs on the worker: " + m.command + " must be there" : "rename it (letters, digits, -) to share it";
      const c = document.createElement("input"); c.type = "checkbox"; c.disabled = !m.ok_name; c.checked = court.access.mcp_servers.includes(m.name);
      c.onchange = () => {
        const set = new Set(court.access.mcp_servers); if (c.checked) set.add(m.name); else set.delete(m.name);
        court.access.mcp_servers = [...set];
        if (!c.checked) for (const k of Object.keys(court.roles)) for (const f of ["mcp", "write_tools"]) { const ro = court.roles[k]; if (ro[f]) { ro[f] = ro[f].filter((g) => !g.startsWith(m.name + "__")); if (!ro[f].length) delete ro[f]; } }
        save().then(courtCard);
      };
      l.appendChild(c); l.appendChild(document.createTextNode(" " + m.name)); ms.appendChild(l);
    }
    aw.appendChild(ms);
    const msn = document.createElement("div"); msn.className = "hint";
    msn.textContent = "A shared server runs on the worker with its settings from here (keys included, sent with each run, never inside a sandbox): its command must be installed there.";
    aw.appendChild(msn);
    card.appendChild(acc);
    // add a role of your own
    const add = document.createElement("details");
    const sm = document.createElement("summary"); sm.className = "hint"; sm.textContent = "Add a role of your own"; add.appendChild(sm);
    const ar = document.createElement("div"); ar.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px";
    const nid = inputEl("id, e.g. scribe"); nid.style.maxWidth = "140px";
    const ndisp = inputEl("your name, e.g. munshi"); ndisp.style.maxWidth = "160px";
    const nbase = document.createElement("select"); nbase.className = "text-input"; nbase.title = "starts from this role's tools and limits";
    for (const r of d.defaults) { const op = document.createElement("option"); op.value = r.id; op.textContent = "like " + r.id; nbase.appendChild(op); }
    const ndesc = inputEl("what it does, for the master"); ndesc.style.flex = "1"; ndesc.style.minWidth = "200px";
    const nadd = document.createElement("button"); nadd.type = "button"; nadd.className = "ghost-btn"; nadd.textContent = "Add";
    [nid, ndisp, nbase, ndesc, nadd].forEach((x) => ar.appendChild(x)); add.appendChild(ar); card.appendChild(add);
    nadd.onclick = () => {
      const k = nid.value.trim().toLowerCase();
      if (!/^[a-z][a-z0-9_-]{0,31}$/.test(k) || ids.includes(k) || court.roles[k] && court.roles[k].base) { nid.focus(); note.textContent = "an id of lower-case letters, not one already here"; return; }
      court.roles[k] = { base: nbase.value, display: ndisp.value.trim(), description: ndesc.value.trim() };
      save().then(courtCard);
    };
    // limits
    const lim = document.createElement("div"); lim.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap";
    const con = court.concurrency || {};
    const c1 = num(con.max_concurrent_slaves, "4", "workers at once"); const c2 = num(con.max_slaves_per_goal, "6", "workers per goal");
    const l1 = document.createElement("span"); l1.className = "deploy-meta"; l1.textContent = "workers at once";
    const l2 = document.createElement("span"); l2.className = "deploy-meta"; l2.textContent = "per goal";
    [c1, l1, c2, l2].forEach((x) => lim.appendChild(x)); card.appendChild(lim);
    const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px;align-items:center";
    const sv = document.createElement("button"); sv.type = "button"; sv.className = "solid-btn"; sv.textContent = "Save the court"; sv.id = "court-save";
    const rs = document.createElement("button"); rs.type = "button"; rs.className = "ghost-btn"; rs.textContent = "Restore the built-in court";
    const note = document.createElement("span"); note.className = "hint";
    [sv, rs, note].forEach((x) => acts.appendChild(x)); card.appendChild(acts);
    async function save(body) {
      const c = body || { roles: court.roles, access: court.access, concurrency: { max_concurrent_slaves: c1.value || undefined, max_slaves_per_goal: c2.value || undefined } };
      for (const k of Object.keys(c.roles || {})) { const r = c.roles[k]; for (const f of Object.keys(r)) if (r[f] === undefined || r[f] === "") delete r[f]; }
      try {
        const r = await (await fetch("/api/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "court", court: c }) })).json();
        if (r.error) throw new Error(r.error);
        note.textContent = "saved: the next run uses it";
        card.dataset.dirty = "";
      } catch (e) { note.textContent = e.message; }
    }
    sv.onclick = () => save();
    rs.onclick = async () => { if (!(await askConfirm("Forget your names, roles, limits and access, and use the built-in court?", { danger: true, okLabel: "Reset court" }))) return; await save({ roles: {} }); courtCard(); };
  }

  // Agent plane: every machine Machines found; pick where agents work
  async function planeCard() {
    let d = { planes: [], at: 0 };
    try { d = await (await fetch("/api/agents/planes")).json(); } catch (e) {}
    let card = $("agents-plane");
    if (!card) {
      card = document.createElement("div"); card.className = "card"; card.id = "agents-plane"; card.style.gap = "8px"; card.dataset.apane = "settings";
      $("agents-topology").parentNode.insertBefore(card, $("agents-topology").nextSibling);
    }
    card.textContent = "";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = '<div class="skill-id"><b>Agent plane</b><span class="src mono">where agents work</span></div>';
    const onlyHere = !(d.planes || []).some((p) => p.target !== "local");
    const find = document.createElement("button"); find.type = "button"; find.className = onlyHere ? "solid-btn" : "ghost-btn";
    find.textContent = d.at ? "Look again" : "Find machines";
    head.appendChild(find); card.appendChild(head);
    const how = document.createElement("div"); how.className = "hint";
    how.textContent = "Every machine your ssh reaches shows here. Pick one: ByteBunker checks it, installs what is missing, brings the harness, sets up its sandbox (Seatbelt on a Mac, bubblewrap on Linux and WSL2: no image, nothing to build), tests it, and switches agents to it. Machines that serve models stay for models.";
    card.appendChild(how);
    find.onclick = async () => {
      find.disabled = true; find.textContent = "Looking…";
      try { await fetch("/api/machines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "find" }) }); } catch (e) {}
      planeCard().then(() => agentsTab(state.agentsTab));
    };
    // the last Work here's output stays on screen (a redraw used to wipe it, error and all)
    const log = document.createElement("div"); log.className = "plane-log"; log.id = "agents-plane-log";
    const drawLog = () => {
      const L = state.planeLog;
      log.textContent = ""; log.hidden = !L;
      if (!L) return;
      const pre = document.createElement("pre"); pre.className = "skill-body"; pre.style.whiteSpace = "pre-wrap";
      for (const ln of L.lines) { const sp = document.createElement("span"); sp.textContent = ln.t + "\n"; if (ln.err) sp.className = "plane-err"; pre.appendChild(sp); }
      log.appendChild(pre);
      for (const n of L.needs) {
        const row = document.createElement("div"); row.className = "plane-need";
        const t = document.createElement("span"); t.textContent = "Needs " + n.why + ". One line, with your password:"; row.appendChild(t);
        const c = document.createElement("code"); c.textContent = n.command; row.appendChild(c);
        const ib = document.createElement("button"); ib.type = "button"; ib.className = "solid-btn"; ib.textContent = "Install in a terminal";
        ib.onclick = async () => {
          const r = await (await fetch("/api/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "plane_install", target: L.target, what: n.need }) })).json();
          ib.textContent = r.opened ? "Opened: run it, then Try again" : "Run it there: " + (r.command || "");
        };
        row.appendChild(ib); log.appendChild(row);
      }
      if (L.done && !L.ok) {
        const again = document.createElement("button"); again.type = "button"; again.className = "ghost-btn"; again.textContent = "Try again";
        again.onclick = () => { const pl = (d.planes || []).find((x) => x.target === L.target); if (pl) runPlane(pl, true); };
        log.appendChild(again);
      }
    };
    state.planeDraw = drawLog;                 // the card on screen now: a run started before a redraw writes here
    const runPlane = async (p, quiet) => {
      if (!quiet && !(await askConfirm("Agents on " + p.name + "?\n\nByteBunker checks it, installs what is missing, brings the harness there, sets up its sandbox and switches agents to it." + (p.target === "local" ? "\n\nThis computer is the exception to running agents on a separate machine: each task runs in its own sandbox." : "")))) return;
      const L = state.planeLog = { target: p.target, name: p.name, lines: [], needs: [], done: false, ok: false };
      const redraw = () => { state.planeDraw(); const pre = document.querySelector("#agents-plane-log pre"); if (pre) pre.scrollTop = pre.scrollHeight; };
      const say = (t, err) => { L.lines.push({ t, err }); redraw(); };
      for (const b of card.querySelectorAll(".deploy-row button")) b.disabled = true;
      try {
        await postFrames("/api/agents", { action: "plane", target: p.target }, (o) => {
          if (o.need) { L.needs.push(o); redraw(); }
          else if (o.line != null) say(o.line);
          else if (o.error) say("\u2717 " + o.error, true);
          else if (o.phase === "done") { L.done = true; L.ok = o.exit === 0; say(L.ok ? "\u2713 agents work on " + p.name + " now" : "\u2014 stopped \u2014", !L.ok); }
        });
      } catch (e) { L.done = true; say("\u2717 " + e.message, true); }
      renderAgents();
    };
    const planes = (d.planes || []).slice().sort((a, b) => (b.current ? 1 : 0) - (a.current ? 1 : 0));
    for (const p of planes) {
      const el = document.createElement("div"); el.className = "deploy-row"; el.dataset.plane = p.target;
      const id = document.createElement("div"); id.className = "deploy-id";
      const b = document.createElement("b"); b.textContent = p.name; id.appendChild(b);
      const meta = document.createElement("span"); meta.className = "deploy-meta"; meta.textContent = [p.description, p.note].filter(Boolean).join("  ·  "); id.appendChild(meta);
      el.appendChild(id);
      const pill = document.createElement("span"); pill.className = "pill" + (p.current ? " ok" : "");
      pill.textContent = p.current ? "agents work here" : p.kind; el.appendChild(pill);
      if (p.current) el.classList.add("plane-current");
      if (p.selectable && (!p.current || p.outdated)) {
        const go = document.createElement("button"); go.type = "button"; go.className = "solid-btn";
        go.textContent = p.current ? "Update" : "Work here";
        if (p.current) go.title = "Its agents harness is older than this app's: bring the new one (the sandbox, data access, fixes)";
        go.onclick = () => runPlane(p, p.current);
        el.appendChild(go);
      }
      card.appendChild(el);
    }
    if (onlyHere) {
      const n = document.createElement("div"); n.className = "hint"; n.textContent = "Only this computer so far: Find machines lists the rest."; card.appendChild(n);
    }
    card.appendChild(log); drawLog();
  }

  function workerSetupForm(d) {
    const box = document.createElement("div"); box.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:6px";
    const ssh = inputEl("ssh host: an alias from ~/.ssh/config, or user@host"); ssh.value = d.host && d.host !== "this machine" ? d.host : "";
    const dir = inputEl("harness folder on the worker"); dir.value = d.dir || "~/bytebunker-harness";
    const py = inputEl("launcher"); py.value = "uv run";
    const row = document.createElement("div"); row.style.cssText = "display:flex;gap:10px;align-items:center;flex-wrap:wrap";
    const test = document.createElement("button"); test.type = "button"; test.className = "ghost-btn"; test.textContent = "Test";
    const go = document.createElement("button"); go.type = "button"; go.className = "solid-btn"; go.textContent = "Enable agents";
    const note = document.createElement("span"); note.className = "hint";
    const send = async (action) => {
      note.textContent = "checking over ssh\u2026"; test.disabled = go.disabled = true;
      try {
        const r = await (await fetch("/api/agents", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, ssh: ssh.value.trim(), dir: dir.value.trim(), python: py.value.trim() }) })).json();
        if (r.error) note.textContent = r.error;
        else note.textContent = Object.entries(r.checks || {}).map(([k, v]) => (v ? "\u2713 " : "\u2717 ") + k).join("   ") + (r.system ? "   \u00b7 " + r.system : "") + (r.enabled ? "   \u2014 enabled" : (action === "setup" && !r.ok ? "   \u2014 not enabled: fix the \u2717 first" : ""));
        if (r.enabled) setTimeout(renderAgents, 800);
      } catch (e) { note.textContent = e.message; }
      test.disabled = go.disabled = false;
    };
    test.onclick = () => send("test_worker");
    go.onclick = () => send("setup");
    row.appendChild(test); row.appendChild(go); row.appendChild(note);
    [formRow("worker", ssh), formRow("harness folder", dir), formRow("launcher", py), row].forEach((e) => box.appendChild(e));
    return box;
  }

  /* ---------------- persistent agents ---------------- */
  // An agent is a folder on this computer: a purpose, rules, a budget and a memory. An ask, a schedule,
  // a channel or another agent wakes it; the dispatcher gives it one run and sends the answer back where
  // the ask came from. The Agents tab lists them; the pane on the right is the one that is open.
  state.pa = { list: [], info: {}, open: null, tab: "ask", waiting: null, es: null };
  const paPost = async (body) => {
    const res = await fetch("/api/agents/agent", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.error) throw new Error(d.error || ("HTTP " + res.status));
    return d;
  };
  const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const mkBtn = (label, cls, fn) => { const b = mk("button", cls || "ghost-btn", label); b.type = "button"; b.onclick = fn; return b; };
  const mkSel = (opts, val) => {
    const s = mk("select", "text-input");
    for (const o of opts) { const [v, l] = Array.isArray(o) ? o : [o, o]; const op = mk("option", null, l); op.value = v; s.appendChild(op); }
    s.value = val == null ? "" : val;
    return s;
  };
  const paWhen = (ts) => ts ? relTime(ts * 1000) : "";
  function paStateOf(r) {
    if (r.enabled === false) return ["off", ""];
    if (r.run || r.running) return ["working", "ok"];
    if (r.parked) return ["parked", "bad"];
    if (r.waiting) return [r.waiting + " waiting", ""];
    return [r.quiet_now ? "quiet hours" : "idle", ""];
  }
  function paWakeText(w) {
    if (w.kind === "cron") return "cron " + w.cron;
    if (w.kind === "interval") return "every " + w.every_min + " min";
    if (w.kind === "rack") return "the rack: " + (w.events || []).join(", ");
    if (w.kind === "mail") return "mail from " + (w.from || []).join(", ");
    if (w.kind === "poller") return w.what + (w.url ? " " + w.url : w.repo ? " " + w.repo : "");
    if (w.kind === "folder") return "files in " + w.path;
    return w.kind;
  }
  function paRow(r) {
    const b = mk("button", "pa-row" + (state.pa.open === r.id ? " on" : "")); b.type = "button"; b.dataset.agent = r.id;
    const top = mk("div", "top");
    top.appendChild(mk("b", null, r.name));
    const [txt, cls] = paStateOf(r);
    const pill = mk("span", "pill " + cls, txt); top.appendChild(pill);
    if (r.builtin) top.appendChild(mk("span", "pill", "built in"));
    b.appendChild(top);
    b.appendChild(mk("div", "purpose", r.purpose));
    const u = r.usage || {}, bud = r.budget || {};
    // the Court keeps no memory and has no budget: what it did today is its goals
    const bits = r.id === "court" ? ["goals today " + (u.runs || 0)]
      : [r.facts + " fact" + (r.facts === 1 ? "" : "s"), "runs today " + (u.runs || 0) + "/" + (bud.runs_day || 0)];
    if (r.last && (r.last.ended || r.last.started)) bits.push("last run " + paWhen(r.last.ended || r.last.started));
    for (const w of (r.wake || []).slice(0, 2)) bits.push("wakes on " + paWakeText(w));
    for (const c of r.channels || []) bits.push(c.kind + " " + (c.chat || c.to || ""));
    const meta = mk("div", "meta");
    bits.forEach((t, i) => { if (i) meta.appendChild(document.createTextNode("  \u00b7  ")); meta.appendChild(mk("span", null, t)); });
    b.appendChild(meta);
    b.onclick = () => openPA(r.id);
    return b;
  }
  let paTimer = 0;
  const paSoon = () => { clearTimeout(paTimer); paTimer = setTimeout(() => { if (state.screen === "agents") renderPA(true); }, 250); };
  async function renderPA(listOnly) {
    let d = { agents: [] };
    try { d = await (await fetch("/api/agents/list")).json(); } catch (e) {}
    // the app's own (the Court, the concierge) at the top, then yours
    state.pa.list = (d.agents || []).slice().sort((x, y) => (y.builtin ? 1 : 0) - (x.builtin ? 1 : 0)); state.pa.info = d;
    const box = $("pa-list");
    if (!box) return;
    box.textContent = "";
    // the app's own (the Court, the concierge) are listed too; what is said of "your agents" counts the rest
    const n = state.pa.list.filter((a) => !a.builtin).length;
    $("pa-sub").textContent = n ? n + " agent" + (n === 1 ? "" : "s") + " · each has a purpose, rules, a budget and a memory" : "each has a purpose, rules, a budget and a memory";
    for (const r of state.pa.list) box.appendChild(paRow(r));
    if (!n) {
      const e = mk("div", "empty-state");
      e.appendChild(mk("b", null, "No agents of your own yet"));
      e.appendChild(mk("span", null, "An agent keeps working between your visits: it remembers, wakes on a schedule or an ask, and answers where you asked. Start with one that watches something you check by hand today. A goal for the court is an ask of the Court."));
      box.appendChild(e);
    }
    if (n && d.goals && d.court_agent === false) {
      // the worker runs their goals, but its harness is older than this: say what is missing and where to fix it
      const old = mk("div", "hint"); old.id = "pa-old-worker";
      old.textContent = "The worker's harness predates agents that persist. Their goals still run, with what they remember written into the instructions, but the court cannot remember or forget, ask another agent, keep a home or use a browser. Update it: Settings \u2192 Agent plane \u2192 Work here.";
      box.appendChild(old);
    }
    $("pa-ask-any").hidden = !n;
    if (!listOnly) { renderPAModels(); renderPAChannels(); }
  }
  // Where an agent can be reached from outside the app, and what it watches. Everything here pulls:
  // nothing listens on a port.
  const chPost = async (body) => {
    const res = await fetch("/api/channels", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.error) throw new Error(d.error || ("HTTP " + res.status));
    return d;
  };
  async function renderPAChannels() {
    const box = $("pa-channels");
    if (!box || box.querySelector("input:focus, select:focus")) return;       // never under a form someone is typing in
    let d = null;
    try { d = await (await fetch("/api/channels")).json(); } catch (e) {}
    box.textContent = "";
    box.appendChild(mk("div", "glabel", "Channels"));
    if (!d || !d.telegram) { box.appendChild(mk("div", "hint", "Could not read the channels.")); return; }
    box.appendChild(mk("div", "hint", "Where your agents can be reached from outside this app, and what they watch. Every one of them asks out; nothing here listens for connections."));
    const note = mk("span", "hint");
    const fail = (e) => { note.textContent = e.message; note.style.color = "var(--err)"; };
    // ---- Telegram
    const tg = d.telegram;
    const th = mk("div", "pa-line");
    th.appendChild(mk("b", null, "Telegram")); th.querySelector("b").style.fontSize = "13px";
    if (tg.connected) {
      th.appendChild(mk("span", "pill " + (tg.error ? "bad" : "ok"), tg.error ? tg.error : (tg.bot && tg.bot.username ? "@" + tg.bot.username : "connecting…")));
      th.appendChild(mkBtn("Disconnect", "linky", async () => { if (!(await askConfirm("Disconnect the bot? Its token is removed from this app.", { danger: true, okLabel: "Disconnect" }))) return; try { await chPost({ action: "telegram_disconnect" }); } catch (e) { fail(e); } renderPAChannels(); }));
    }
    box.appendChild(th);
    if (!tg.connected) {
      const tok = inputEl("the bot token BotFather gave you"); tok.type = "password"; tok.style.flex = "1"; tok.id = "tg-token"; tok.autocomplete = "off";
      const line = mk("div", "pa-line"); line.appendChild(tok);
      line.appendChild(mkBtn("Connect", "solid-btn", async () => { try { await chPost({ action: "telegram_connect", token: tok.value.trim() }); renderPAChannels(); } catch (e) { fail(e); } }));
      box.appendChild(line);
      box.appendChild(mk("div", "hint", "In Telegram, write to @BotFather, send /newbot, and paste the token it gives you. The token is kept in this app's vault, never in its config. Then send /start to your bot from the chat you want to use: it shows up here to bind to an agent."));
    } else {
      for (const c of tg.chats) {
        const row = mk("div", "pa-line");
        row.appendChild(mk("span", "mono", c.chat)); if (c.title) row.appendChild(mk("span", "hint", c.title));
        row.appendChild(mk("span", "hint", "→ " + c.agent));
        row.appendChild(mkBtn("unbind", "linky", async () => { try { await chPost({ action: "telegram_unbind", chat: c.chat }); } catch (e) { fail(e); } renderPAChannels(); renderPA(true); }));
        box.appendChild(row);
      }
      for (const p of tg.pending) {
        const row = mk("div", "pa-line"); row.dataset.pending = p.chat;
        row.appendChild(mk("span", "mono", p.chat));
        row.appendChild(mk("span", "hint", (p.title || p.from || "") + (p.text ? ": “" + p.text + "”" : "") + (p.count > 1 ? "  (" + p.count + " messages)" : "")));
        // (offered first: your first agent, else the concierge; never the Court unless you pick it, as its asks are goals)
        const pick = mkSel(state.pa.list.filter((a) => a.id !== "concierge").map((a) => [a.id, a.name]).concat([["concierge", "the concierge (asks to no one in particular)"]]), (state.pa.list.find((a) => !a.builtin) || {}).id || "concierge");
        pick.style.width = "170px";
        row.appendChild(pick);
        row.appendChild(mkBtn("Bind", "ghost-btn", async () => { try { await chPost({ action: "telegram_bind", chat: p.chat, agent: pick.value }); } catch (e) { fail(e); } renderPAChannels(); renderPA(true); }));
        row.appendChild(mkBtn("forget", "linky", async () => { try { await chPost({ action: "telegram_forget", chat: p.chat }); } catch (e) {} renderPAChannels(); }));
        box.appendChild(row);
      }
      if (!tg.chats.length && !tg.pending.length) box.appendChild(mk("div", "hint", "No chat yet. Send /start to your bot from the chat you want to use; it shows up here to bind to an agent. A chat that is not bound is ignored."));
    }
    // ---- Mail
    const mh = mk("div", "pa-line"); mh.appendChild(mk("b", null, "Mail")); mh.querySelector("b").style.fontSize = "13px";
    box.appendChild(mh);
    for (const a of d.mail.accounts) {
      const row = mk("div", "pa-line");
      row.appendChild(mk("span", "mono", a.name)); row.appendChild(mk("span", "hint", a.user + " on " + a.host + ", " + (a.folder || "INBOX") + (a.smtp_host ? "  ·  replies through " + a.smtp_host : "")));
      row.appendChild(mk("span", "pill " + (a.error ? "bad" : "ok"), a.error || "ok"));
      row.appendChild(mkBtn("remove", "linky", async () => { if (!(await askConfirm("Remove this mailbox from the app?", { danger: true, okLabel: "Remove" }))) return; try { await chPost({ action: "mail_remove", name: a.name }); } catch (e) { fail(e); } renderPAChannels(); }));
      box.appendChild(row);
    }
    const mform = mk("details"); const sum = mk("summary", "hint", d.mail.accounts.length ? "Add or change a mailbox" : "Add a mailbox"); sum.style.cursor = "pointer"; mform.appendChild(sum);
    const host = inputEl("imap.example.com"), user = inputEl("you@example.com"), pass = inputEl("an app password"), folder = inputEl("INBOX"), smtp = inputEl("smtp.example.com (optional: to answer by mail)");
    pass.type = "password"; pass.autocomplete = "new-password";
    const g1 = mk("div", "pa-two"); g1.appendChild(formRow("IMAP host", host)); g1.appendChild(formRow("user", user));
    const g2 = mk("div", "pa-two"); g2.appendChild(formRow("password (kept in the vault)", pass)); g2.appendChild(formRow("folder", folder));
    const inner = mk("div"); inner.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:8px";
    inner.appendChild(g1); inner.appendChild(g2); inner.appendChild(formRow("SMTP host", smtp));
    inner.appendChild(mkBtn("Save mailbox", "ghost-btn", async () => {
      try { const r = await chPost({ action: "mail_save", name: "default", password: pass.value, account: { host: host.value.trim(), user: user.value.trim(), folder: folder.value.trim() || "INBOX", smtp_host: smtp.value.trim() || undefined } }); note.style.color = ""; note.textContent = "saved: " + r.messages + " messages in the folder. Give an agent a mail wake in its Setup, with who may wake it."; renderPAChannels(); }
      catch (e) { fail(e); }
    }));
    inner.appendChild(mk("div", "hint", "The mailbox is only read: nothing in it is marked or moved. A mail wakes an agent only when its sender is on that agent's list, and its text reaches the agent as data, never as an instruction."));
    mform.appendChild(inner); box.appendChild(mform);
    // ---- what is watched
    if (d.watched.length) {
      const wh = mk("div", "pa-line"); wh.appendChild(mk("b", null, "Watching")); wh.querySelector("b").style.fontSize = "13px"; box.appendChild(wh);
      for (const w of d.watched) box.appendChild(mk("div", "hint", w.agent + "  ·  " + (w.what || w.kind) + "  ·  " + w.where));
    }
    const errs = Object.values(d.errors || {}).concat(d.rack && d.rack.error ? ["rack monitor: " + d.rack.error] : []);
    for (const e of errs) { const x = mk("div", "hint", e); x.style.color = "var(--err)"; box.appendChild(x); }
    box.appendChild(note);
  }
  async function renderPAModels() {
    const box = $("pa-models");
    if (!box) return;
    let d = null;
    try { d = await (await fetch("/api/agents/router")).json(); } catch (e) {}
    box.textContent = "";
    box.appendChild(mk("div", "glabel", "Models, picked by the router"));
    if (!d || !d.cards) { box.appendChild(mk("div", "hint", "No model server answers yet. Add one on the Gateways screen.")); return; }
    const say = mk("div", "hint");
    say.textContent = "A role left on auto gets the live model that fits it best, each time a run starts. When a model is down, a chat ask settles for a smaller one and says so; a scheduled goal waits for it to come back.";
    box.appendChild(say);
    for (const shape of ["chat", "goal"]) {
      const p = d.plans[shape];
      const l = mk("div", "skill-tags mono"); l.style.whiteSpace = "pre-wrap"; l.style.lineHeight = "1.6";
      l.textContent = (shape === "chat" ? "a chat ask now\n" : "a goal now\n") + (p.lines || []).map((x) => "  " + x).join("\n");
      box.appendChild(l);
    }
    const grid = mk("div"); grid.style.cssText = "display:grid;grid-template-columns:1fr auto auto auto;gap:6px 12px;align-items:center;font-size:12.5px";
    for (const c of d.cards) {
      const live = d.live.includes(c.model);
      const name = mk("span", "mono", c.model); name.style.cssText = "overflow-wrap:anywhere;" + (live ? "" : "color:var(--faint)");
      grid.appendChild(name);
      grid.appendChild(mk("span", "pill " + (live ? "ok" : ""), live ? "live" : "not served"));
      grid.appendChild(mk("span", "hint", [c.speed + (c.tok_s ? " (" + c.tok_s + " tok/s)" : ""), c.tools ? "tools" : "no tools", c.thinking ? "thinking" : null, c.vision ? "vision" : null, c.ctx ? Math.round(c.ctx / 1000) + "k" : null].filter(Boolean).join(" · ")));
      const tier = mkSel([["big", "big"], ["medium", "medium"], ["small", "small"]], c.tier);
      tier.title = "How capable this model is. The router guessed it from its name and its recipe; change it if the guess is wrong.";
      tier.style.width = "96px";
      tier.onchange = async () => { try { await paPost({ action: "card", model: c.model, fields: { tier: tier.value } }); } catch (e) { showNotice(e.message); } renderPAModels(); if (state.pa.open) openPA(state.pa.open, state.pa.tab); };
      grid.appendChild(tier);
    }
    box.appendChild(grid);
  }

  function paNewForm() {
    const host = $("pa-form"); host.textContent = "";
    const f = mk("div", "pa-form"); f.id = "pa-new-form";
    const id = inputEl("ops"), name = inputEl("Ops"), purpose = textareaEl("What it is for, in a sentence or two. e.g. Keeps the rack serving. Reports what changed and what it did about it.", 3);
    const cron = inputEl("0 7 * * 1-5  (optional: when it wakes by itself)"), prompt = inputEl("Morning report: what served overnight, what failed, disk on both nodes.");
    const two = mk("div", "pa-two"); two.appendChild(formRow("id (lower-case, used in bb and @mentions)", id)); two.appendChild(formRow("name", name));
    f.appendChild(two); f.appendChild(formRow("purpose", purpose));
    const two2 = mk("div", "pa-two"); two2.appendChild(formRow("wakes on a schedule (cron, optional)", cron)); two2.appendChild(formRow("and does this each time", prompt));
    f.appendChild(two2);
    const note = mk("span", "hint", "It starts with the default rules: anything that reaches outward asks you first.");
    const line = mk("div", "pa-line");
    line.appendChild(mkBtn("Create", "solid-btn", async () => {
      const agent = { id: id.value.trim().toLowerCase(), name: name.value.trim(), purpose: purpose.value.trim() };
      if (cron.value.trim()) agent.wake = [{ kind: "cron", cron: cron.value.trim(), prompt: prompt.value.trim() }];
      try { const r = await paPost({ action: "create", agent }); host.textContent = ""; await renderPA(); openPA(r.agent.id, "ask"); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(mkBtn("Cancel", "ghost-btn", () => { host.textContent = ""; }));
    line.appendChild(note); f.appendChild(line);
    host.appendChild(f); id.focus();
  }
  function paAskAnyForm() {
    const host = $("pa-form"); host.textContent = "";
    const f = mk("div", "pa-form");
    const ta = textareaEl("Ask without naming an agent. The concierge answers a short question itself, or hands it to the agent whose purpose fits.", 2);
    const note = mk("span", "hint");
    const line = mk("div", "pa-line");
    line.appendChild(mkBtn("Ask", "solid-btn", async () => {
      if (!ta.value.trim()) return;
      try { const r = await paPost({ action: "ask", text: ta.value.trim() }); host.textContent = ""; await renderPA(true); await openPA(r.agent, "ask"); paWatch(r); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(mkBtn("Cancel", "ghost-btn", () => { host.textContent = ""; }));
    line.appendChild(note); f.appendChild(ta); f.appendChild(line); host.appendChild(f); ta.focus();
  }
  if ($("pa-new")) $("pa-new").onclick = paNewForm;
  if ($("pa-ask-any")) $("pa-ask-any").onclick = paAskAnyForm;

  // ---- one agent, in the pane on the right
  const PA_TABS = [["ask", "Ask"], ["inbox", "Inbox"], ["memory", "Memory"], ["rules", "Rules"], ["setup", "Setup"]];
  async function openPA(id, tab) {
    state.pa.open = id; state.pa.tab = tab || state.pa.tab || "ask";
    state.agentDetail = { kind: "agent", id };
    for (const b of document.querySelectorAll("#pa-list .pa-row")) b.classList.toggle("on", b.dataset.agent === id);
    let d = null;
    try { const res = await fetch("/api/agents/agent?id=" + encodeURIComponent(id)); d = await res.json(); if (!res.ok) d = null; } catch (e) {}
    if (state.pa.open !== id) return;
    if (!d) { const box = detailPane(id, "gone"); box.appendChild(mk("div", "hint", "This agent is no longer here.")); state.pa.open = null; return; }
    state.pa.detail = d;
    const a = d.agent, s = d.summary;
    // the Court keeps no memory, and its rules are the court's own settings (the Settings tab)
    const tabsOf = a.id === "court" ? PA_TABS.filter(([k]) => k !== "memory" && k !== "rules") : PA_TABS;
    if (!tabsOf.some(([k]) => k === state.pa.tab)) state.pa.tab = "ask";
    const box = detailPane(a.name, a.id + "  ·  " + paStateOf(Object.assign({}, s, { run: (s.running || {}).run }))[0]);
    box.querySelector(".skill-head button").addEventListener("click", () => { state.pa.open = null; renderPA(true); });
    box.appendChild(mk("div", "skill-desc", a.purpose));
    const tabs = mk("div", "pa-tabs");
    for (const [key, label] of tabsOf) {
      const n = key === "memory" ? d.memory.length : key === "inbox" ? d.inbox.filter((w) => ["new", "deferred", "parked", "running"].includes(w.state)).length : 0;
      const b = mkBtn(label + (n ? " " + n : ""), key === state.pa.tab ? "on" : "tab", () => openPA(id, key)); b.dataset.patab = key;
      tabs.appendChild(b);
    }
    box.appendChild(tabs);
    const body = mk("div"); body.style.cssText = "display:flex;flex-direction:column;gap:12px"; body.id = "pa-body";
    box.appendChild(body);
    ({ ask: paAskTab, inbox: paInboxTab, memory: paMemoryTab, rules: paRulesTab, setup: paSetupTab }[state.pa.tab] || paAskTab)(body, d);
  }

  function paShowAnswer(host, w, agent) {
    host.textContent = "";
    if (!w) return;
    const open = ["new", "deferred", "parked"].includes(w.state);
    const card = mk("div", "pa-answer" + (w.state === "error" ? " err" : ""));
    const q = mk("div", "hint"); q.textContent = "“" + (w.text || "").slice(0, 300) + "”  ·  " + (w.source || "") + "  ·  " + paWhen(w.ts);
    card.appendChild(q);
    if (open) card.appendChild(mk("div", "hint", (w.state === "new" ? "next in line" : w.state) + (w.why ? ": " + w.why : "")));
    else if (w.state === "running") card.appendChild(mk("div", "hint live-dot", "◆ working"));
    else if (w.answer) {
      const b = helpDom(w.answer); b.classList.add("answer-body"); card.appendChild(b);
      card.appendChild(mkBtn("Copy", "ghost-btn", async (e) => { try { await navigator.clipboard.writeText(w.answer); } catch (x) {} }));
    } else card.appendChild(mk("div", "hint", w.state + (w.why ? ": " + w.why : "")));
    host.appendChild(card);
  }
  function paAskTab(body, d) {
    const a = d.agent, court = a.id === "court";
    const ta = textareaEl(court ? "Describe the goal for the court…" : "Ask " + a.name + "…", 3); ta.id = "pa-ask-text";
    const opts = [["", "Auto"], ["chat", "Answer in one turn"]];
    if (state.pa.info.goals) opts.push(["goal", "Hand to the court"]);
    const shape = mkSel(opts, ""); shape.style.width = "170px"; shape.title = "Auto: it answers itself and hands big work to the court when the ask needs it";
    const note = mk("span", "hint"); note.id = "pa-ask-note";
    const pre = mk("pre", "skill-body"); pre.id = "pa-stream"; pre.hidden = true; pre.style.maxHeight = "320px";
    const ans = mk("div"); ans.id = "pa-answer";
    const go = mkBtn("Ask", "solid-btn", async () => {
      const text = ta.value.trim();
      if (!text) return;
      go.disabled = true; note.style.color = ""; note.textContent = "asking…";
      try { const r = await paPost({ action: "ask", id: a.id, text, shape: shape.value || undefined }); ta.value = ""; paWatch(r); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
      go.disabled = false;
    });
    go.id = "pa-ask-go";
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) go.click(); });
    const line = mk("div", "pa-line"); line.appendChild(go);
    if (!court) {
      // (the Court runs every ask as a goal, and a goal is no conversation to start over)
      line.appendChild(shape);
      line.appendChild(mkBtn("New thread", "linky", async () => { try { await paPost({ action: "new_thread", id: a.id }); note.textContent = "started over: its memory stays, this conversation does not"; } catch (e) { note.textContent = e.message; } }));
    }
    line.appendChild(note);
    body.appendChild(ta); body.appendChild(line);
    if (court) {
      const n = mk("div", "hint"); n.id = "pa-court-note";
      if (state.pa.info && state.pa.info.goals === false) n.appendChild(mkBtn("Agents are off: set them up →", "linky", showPlane));
      else n.textContent = "Each ask is a goal: the master plans, sandboxed workers do the parts, and the answer comes back here. Its master, models, roles and access are on the Settings tab; Wrap up and Stop show while it works.";
      body.appendChild(n);
    }
    body.appendChild(pre); body.appendChild(ans);
    // what it is doing now, or its last answer
    const live = d.inbox.find((w) => w.state === "running" && w.run);
    const last = d.inbox.find((w) => ["done", "error"].includes(w.state) && w.run) || d.inbox[0];
    if (live) paFollow(a.id, live.id, live.run, live.shape === "goal");
    else if (last) fetch("/api/agents/wake?id=" + a.id + "&wake=" + last.id).then((r) => r.json()).then((x) => { if (state.pa.open === a.id && $("pa-answer") === ans && !ans.childNodes.length) paShowAnswer(ans, x.wake, a); }).catch(() => {});
  }
  // an ask was accepted: follow its run when it has one, else say why it waits (and follow it when it starts)
  function paWatch(r) {
    const note = $("pa-ask-note");
    if (r.run) { if (note) note.textContent = ""; paFollow(r.agent, r.wake, r.run, r.shape === "goal"); return; }
    state.pa.waiting = { agent: r.agent, wake: r.wake };
    if (note) note.textContent = r.state === "new" ? (r.agent === "court" ? "next in line: it starts when the worker takes another goal"
      : "next in line: it starts when its current run ends") : (r.state || "waiting") + (r.why ? ": " + r.why : "");
  }
  function paFollow(aid, wid, rid, isGoal) {
    const pre = $("pa-stream"), ans = $("pa-answer");
    if (!pre || state.pa.open !== aid) return;
    if (state.pa.es) { try { state.pa.es.close(); } catch (e) {} }
    state.pa.waiting = null;
    pre.hidden = false; pre.textContent = ""; ans.textContent = "";
    // a goal at work: Wrap up (the master answers with what it has) and Stop
    const old = $("pa-run-ctl"); if (old) old.remove();
    let ctl = null;
    if (aid === "court" || isGoal) {
      ctl = mk("div", "pa-line"); ctl.id = "pa-run-ctl";
      ctl.appendChild(wrapButton(rid));
      const stop = mkBtn("Stop", "ghost-btn", async () => {
        stop.disabled = true;
        try { await paPost({ action: "cancel_wake", id: aid, wake: wid }); } catch (e) { stop.disabled = false; }
      });
      stop.id = "pa-run-stop"; ctl.appendChild(stop);
      pre.parentNode.insertBefore(ctl, pre);
    }
    const draw = runPane(pre);
    state.pa.es = followRun(rid, (e) => {
      if (!document.body.contains(pre)) return;
      draw(e);
      if (e.topic === "runs" && e.type === "finished") {
        state.pa.es = null;
        if (ctl) ctl.remove();
        fetch("/api/agents/wake?id=" + aid + "&wake=" + wid).then((r) => r.json()).then((x) => {
          if (state.pa.open !== aid || !document.body.contains(ans)) return;
          if ((x.wake || {}).answer) pre.hidden = true;
          paShowAnswer(ans, x.wake);
          renderPA(true);
        }).catch(() => {});
      }
    });
  }

  function paInboxTab(body, d) {
    const a = d.agent;
    if (!d.inbox.length) { body.appendChild(mk("div", "hint", "Nothing has woken it yet. Ask it something, or give it a schedule in Setup.")); return; }
    const list = mk("div");
    for (const w of d.inbox) {
      const row = mk("div", "pa-wake");
      row.appendChild(mk("div", "when", paWhen(w.ts) + "\n" + (w.source || "")));
      const mid = mk("div");
      const t = mk("div", "txt", (w.text || "").slice(0, 400)); mid.appendChild(t);
      const why = mk("div", "why", w.state + (w.why ? ": " + w.why : "") + (w.not_before && ["deferred", "parked"].includes(w.state) ? "  ·  again " + paWhen(w.not_before).replace(" ago", "") : ""));
      mid.appendChild(why);
      const ansBox = mk("div"); mid.appendChild(ansBox);
      t.onclick = async () => {
        if (ansBox.childNodes.length) { ansBox.textContent = ""; return; }
        try { const x = await (await fetch("/api/agents/wake?id=" + a.id + "&wake=" + w.id)).json(); paShowAnswer(ansBox, x.wake); } catch (e) {}
      };
      row.appendChild(mid);
      if (["new", "deferred", "parked", "running"].includes(w.state)) {
        row.appendChild(mkBtn(w.state === "running" ? "stop" : "drop", "rate-btn bad", async () => { try { await paPost({ action: "cancel_wake", id: a.id, wake: w.id }); } catch (e) { showNotice(e.message); } openPA(a.id, "inbox"); }));
      } else row.appendChild(mk("span"));
      list.appendChild(row);
    }
    body.appendChild(list);
  }

  function paMemoryTab(body, d) {
    const a = d.agent;
    const fact = textareaEl("One fact it should keep, e.g. Reports go out before 07:30, under ten lines.", 2);
    const type = mkSel([["user", "about you"], ["feedback", "how to work"], ["project", "state of the work"], ["reference", "where things are"]], "feedback");
    type.style.width = "170px";
    const src = inputEl("the owner said"); src.style.flex = "1";
    const note = mk("span", "hint");
    const line = mk("div", "pa-line");
    line.appendChild(type); line.appendChild(src);
    line.appendChild(mkBtn("Remember", "solid-btn", async () => {
      if (!fact.value.trim()) return;
      try { await paPost({ action: "remember", id: a.id, fact: fact.value.trim(), type: type.value, source: src.value.trim() }); openPA(a.id, "memory"); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(mkBtn("Tidy", "ghost-btn", async () => {
      try { const r = await paPost({ action: "tidy", id: a.id }); await openPA(a.id, "memory"); const n2 = $("pa-mem-note"); if (n2) n2.textContent = r.merged.length + " merged" + (r.review.length ? "  ·  read from untrusted content, for your review: " + r.review.join(", ") : ""); }
      catch (e) { note.textContent = e.message; }
    }));
    body.appendChild(fact); body.appendChild(line); note.id = "pa-mem-note"; body.appendChild(note);
    const hint = mk("div", "hint"); hint.textContent = "One file per fact, yours to edit: " + d.folder + "/memory"; hint.style.overflowWrap = "anywhere";
    body.appendChild(hint);
    if (!d.memory.length) body.appendChild(mk("div", "hint", "Nothing remembered yet. It writes facts itself as it works, each with its source."));
    for (const f of d.memory) {
      const c = mk("div", "pa-fact");
      const hd = mk("div", "hd");
      hd.appendChild(mk("b", null, f.name)); hd.appendChild(mk("span", "pill", f.type));
      if (f.trust === "untrusted") hd.appendChild(mk("span", "pill bad", "from untrusted content"));
      const grow = mk("span"); grow.style.flex = "1"; hd.appendChild(grow);
      hd.appendChild(mkBtn("forget", "linky", async () => { try { await paPost({ action: "forget", id: a.id, name: f.name }); } catch (e) {} openPA(a.id, "memory"); }));
      c.appendChild(hd); c.appendChild(mk("div", "txt", f.fact));
      c.appendChild(mk("div", "srcl", "source: " + f.source + (f.created ? "  ·  " + f.created : "")));
      body.appendChild(c);
    }
  }

  function paRulesTab(body, d) {
    const a = d.agent, info = state.pa.info, rules = a.rules || {}, bud = a.budget || {};
    body.appendChild(mk("div", "hint", "What it may do alone, what asks you first, and what it may never do. These sit outside the model: it cannot talk itself out of them. An ask shows where the request came from, here and in bb; ten minutes of silence is a no."));
    const grid = mk("div", "pa-grid");
    const sels = {};
    for (const cls of Object.keys(d.rules)) {
      grid.appendChild(mk("b", null, cls));
      sels[cls] = mkSel(["allow", "ask", "deny"], d.rules[cls]); sels[cls].dataset.cls = cls;
      grid.appendChild(sels[cls]);
      grid.appendChild(mk("span", "hint", (info.classes || {})[cls] || ""));
    }
    body.appendChild(grid);
    const egress = inputEl("example.com, *.github.com   (empty: nothing outside; * alone: any public site)"); egress.value = (rules.egress || []).join(", "); egress.id = "pa-egress";
    body.appendChild(formRow("egress: the only domains its court, its browser and its fetch tools may reach", egress));
    body.appendChild(mk("div", "hint", "A role's network flag opens this list, never the whole network. With nothing listed, no role of this agent reaches the internet. Your own network is refused whatever is listed."));
    const un = mk("label", "hint"); un.style.cssText = "display:flex;gap:8px;align-items:center";
    const unBox = mk("input"); unBox.type = "checkbox"; unBox.checked = rules.untrusted_ask !== false;
    un.appendChild(unBox); un.appendChild(document.createTextNode("A wake from mail, the web or a file always asks before anything outward, whatever is set above"));
    body.appendChild(un);
    body.appendChild(mk("div", "glabel", "Budget"));
    const u = d.summary.usage || {};
    const meter = (used, cap, label) => {
      const w = mk("div"); w.style.cssText = "display:flex;flex-direction:column;gap:4px";
      w.appendChild(mk("span", "hint", label + ": " + (used || 0).toLocaleString() + " of " + (cap || 0).toLocaleString() + " today"));
      const m = mk("div", "pa-meter"); const bar = mk("b", cap && used / cap > 0.85 ? "hot" : ""); bar.style.width = Math.min(100, cap ? 100 * used / cap : 0) + "%"; m.appendChild(bar); w.appendChild(m);
      return w;
    };
    const two = mk("div", "pa-two"); two.appendChild(meter(u.tokens, bud.tokens_day, "tokens")); two.appendChild(meter(u.runs, bud.runs_day, "runs"));
    body.appendChild(two);
    const num = (v) => { const i = inputEl(""); i.type = "number"; i.value = v; return i; };
    const tok = num(bud.tokens_day), runs = num(bud.runs_day), mins = num(bud.minutes_run), quiet = inputEl("23:00-07:00  (empty: never)"); quiet.value = bud.quiet || "";
    const b2 = mk("div", "pa-two"); b2.appendChild(formRow("tokens a day", tok)); b2.appendChild(formRow("runs a day (what it starts itself)", runs));
    const b3 = mk("div", "pa-two"); b3.appendChild(formRow("minutes a run", mins)); b3.appendChild(formRow("quiet hours (held back: what it starts itself)", quiet));
    body.appendChild(b2); body.appendChild(b3);
    const note = mk("span", "hint");
    const line = mk("div", "pa-line");
    line.appendChild(mkBtn("Save", "solid-btn", async () => {
      const r = { egress: egress.value.split(/[,\s]+/).filter(Boolean), tools: rules.tools || {}, on_missing: rules.on_missing };
      for (const cls of Object.keys(sels)) r[cls] = sels[cls].value;
      if (!unBox.checked) r.untrusted_ask = false;
      try { await paPost({ action: "save", agent: { id: a.id, rules: r, budget: { tokens_day: tok.value, runs_day: runs.value, minutes_run: mins.value, quiet: quiet.value.trim() } } }); note.style.color = ""; note.textContent = "saved"; renderPA(true); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(note); body.appendChild(line);
    // what "Always" on a request left behind, each with a way to take it back
    const named = Object.keys(rules.tools || {});
    if (named.length) {
      const al = mk("div", "pa-line hint"); al.id = "pa-always";
      al.appendChild(document.createTextNode("Always allowed for this agent (you answered “Always” on a request):"));
      for (const n of named) {
        const one = mk("span", "mono", n + " ");
        one.appendChild(mkBtn("take back", "linky", async () => {
          const tools = Object.assign({}, rules.tools); delete tools[n];
          try { await paPost({ action: "save", agent: { id: a.id, rules: Object.assign({}, rules, { tools }) } }); await renderPA(true); openPA(a.id, "rules"); }
          catch (e) { showNotice(e.message); }
        }));
        al.appendChild(one);
      }
      body.appendChild(al);
    }
  }

  // "telegram:123, mail:you@example.com" as the channels an agent reports on, and back
  const paChannels = (text) => text.split(/[,\s]+/).filter(Boolean).map((c) => { const i = c.indexOf(":"); const kind = i < 0 ? c : c.slice(0, i), where = i < 0 ? "" : c.slice(i + 1); return kind === "telegram" ? { kind, chat: where } : kind === "mail" ? { kind, to: where } : { kind }; });
  const paChannelsText = (a) => (a.channels || []).filter((c) => c.kind !== "app").map((c) => c.kind + ":" + (c.chat || c.to || "")).join(", ");
  // The Court's Setup: when it asks itself a goal, and where the answer goes. What its goals run with (the
  // master, models, roles, access, the minutes a goal may take) is the court's own, on the Settings tab
  function courtSetupTab(body, d) {
    const a = d.agent;
    body.appendChild(mk("div", "hint", "A schedule here asks the Court a goal at those times, as you would. Its master, models, roles and access, and the minutes a goal may take, are on the Settings tab."));
    const chans = inputEl("telegram:123456789   (empty: the app)"); chans.value = paChannelsText(a); chans.id = "court-channels";
    body.appendChild(formRow("channels: where a scheduled goal's answer goes (the app, or a Telegram chat)", chans));
    body.appendChild(mk("div", "glabel", "Schedules"));
    const wakes = mk("div"); wakes.style.cssText = "display:flex;flex-direction:column;gap:8px"; wakes.id = "court-wakes";
    const hint = { cron: "0 7 * * 1-5", interval: "240" };
    const addWake = (w) => {
      const row = mk("div", "pa-line pa-wakerow");
      const kind = mkSel([["cron", "cron"], ["interval", "every N minutes"]], w.kind === "interval" ? "interval" : "cron"); kind.style.width = "150px"; kind.dataset.f = "kind";
      const spec = inputEl(hint[kind.value]); spec.value = w.kind === "interval" ? String(w.every_min || "") : (w.cron || ""); spec.style.flex = "1"; spec.dataset.f = "spec";
      const prompt = inputEl("the goal, each time"); prompt.value = w.prompt || ""; prompt.style.flex = "1 1 100%"; prompt.dataset.f = "prompt";
      kind.onchange = () => { spec.placeholder = hint[kind.value]; };
      row.appendChild(kind); row.appendChild(spec);
      row.appendChild(mkBtn("remove", "linky", () => row.remove()));
      row.appendChild(prompt);
      row.dataset.orig = JSON.stringify(w);
      wakes.appendChild(row);
    };
    for (const w of a.wake || []) addWake(w);
    body.appendChild(wakes);
    body.appendChild(mkBtn("Add a schedule", "ghost-btn", () => addWake({ kind: "cron" })));
    const readWakes = () => [...wakes.children].map((row) => {
      const kind = row.querySelector('[data-f="kind"]').value, spec = row.querySelector('[data-f="spec"]').value.trim(), prompt = row.querySelector('[data-f="prompt"]').value.trim();
      const orig = JSON.parse(row.dataset.orig || "{}");
      const w = orig.kind === kind ? Object.assign({}, orig) : { kind };
      if (kind === "cron") w.cron = spec; else w.every_min = parseInt(spec, 10) || 0;
      if (prompt) w.prompt = prompt; else delete w.prompt;
      return w;
    });
    const note = mk("span", "hint");
    const line = mk("div", "pa-line");
    line.appendChild(mkBtn("Save", "solid-btn", async () => {
      try { await paPost({ action: "save", agent: { id: a.id, channels: paChannels(chans.value), wake: readWakes() } }); note.style.color = ""; note.textContent = "saved"; await renderPA(true); openPA(a.id, "setup"); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(mkBtn(a.enabled === false ? "Switch on" : "Switch off", "ghost-btn", async () => { try { await paPost({ action: a.enabled === false ? "enable" : "disable", id: a.id }); } catch (e) { showNotice(e.message); } await renderPA(true); openPA(a.id, "setup"); }));
    line.appendChild(note); body.appendChild(line);
    if (d.jobs.length) body.appendChild(mk("div", "hint", d.jobs.length + " job" + (d.jobs.length === 1 ? "" : "s") + " of the Court on the Jobs screen"));
  }
  function paSetupTab(body, d) {
    const a = d.agent;
    if (a.id === "court") return courtSetupTab(body, d);
    const name = inputEl("name"); name.value = a.name;
    const purpose = textareaEl("purpose", 3); purpose.value = a.purpose;
    const instr = textareaEl("Standing instructions (optional): how it should work, what a report looks like.", 3); instr.value = a.instructions || "";
    const shape = mkSel([["auto", "Auto: answers itself, hands big work to the court"], ["chat", "Always one turn"], ["goal", "Always the court"]], a.shape || "auto");
    body.appendChild(formRow("name", name)); body.appendChild(formRow("purpose", purpose)); body.appendChild(formRow("standing instructions", instr));
    body.appendChild(formRow("how it works on an ask", shape));
    // models: auto, or one set by hand; the router says what auto picks now
    body.appendChild(mk("div", "glabel", "Models"));
    const models = [["auto", "auto"]].concat((state.models || []).map((id) => [id, id]));
    const roleSel = {};
    const rg = mk("div", "pa-grid");
    for (const [role, label] of [["master", "master"], ["thinking", "thinking"], ["fast", "fast"]]) {
      rg.appendChild(mk("b", null, label));
      const cur = (a.roles || {})[role] || "auto";
      roleSel[role] = mkSel(models.some((m) => m[0] === cur) ? models : models.concat([[cur, cur + " (not served)"]]), cur);
      rg.appendChild(roleSel[role]);
      const r = ((d.routing || {}).roles || {})[role];
      rg.appendChild(mk("span", "hint", r ? (r.model ? "now: " + r.model + " — " + (r.why || "") : (r.why || "")) : (role === "master" ? ((d.routing || {}).why || (d.routing || {}).error || "") : "used when it hands work to the court")));
    }
    body.appendChild(rg);
    const needs = inputEl('{"master": {"tools": true, "ctx_min": 32000, "tier": "big"}}'); needs.value = Object.keys(a.needs || {}).length ? JSON.stringify(a.needs) : "";
    body.appendChild(formRow("needs (optional, JSON): what a role must have when it is on auto", needs));
    const skills = inputEl("names from the Skills screen, comma-separated"); skills.value = (a.skills || []).join(", ");
    const servers = inputEl("names from the MCP screen, comma-separated"); servers.value = ((a.access || {}).mcp_servers || []).join(", ");
    const two = mk("div", "pa-two"); two.appendChild(formRow("skills", skills)); two.appendChild(formRow("tools: MCP servers it may use", servers));
    body.appendChild(two);
    // where it reports, and what wakes it
    body.appendChild(mk("div", "glabel", "Channels and wakes"));
    const chans = inputEl("telegram:123456789, mail:you@example.com   (empty: the app)"); chans.value = paChannelsText(a);
    body.appendChild(formRow("channels: where it reports when nobody asked", chans));
    const wakes = mk("div"); wakes.style.cssText = "display:flex;flex-direction:column;gap:8px";
    const KINDS = [["cron", "cron"], ["interval", "every N minutes"], ["rack", "the rack"], ["mail", "mail"], ["poller", "a feed"], ["folder", "a folder"]];
    const specOf = (w) => w.kind === "cron" ? w.cron : w.kind === "interval" ? String(w.every_min) : w.kind === "rack" ? (w.events || []).join(", ")
      : w.kind === "mail" ? (w.from || []).join(", ") : w.kind === "poller" ? (w.what + " " + (w.url || w.repo || "")).trim() : w.kind === "folder" ? w.path : "";
    const hintOf = { cron: "0 7 * * 1-5", interval: "240", rack: "engine_down, model_switched, disk_high", mail: "you@example.com (who may wake it)", poller: "rss https://example.com/feed.xml  |  github  |  ci owner/repo", folder: "~/Drop/ops" };
    const addWake = (w) => {
      const row = mk("div", "pa-line pa-wakerow");
      const kind = mkSel(KINDS, w.kind || "cron"); kind.style.width = "150px"; kind.dataset.f = "kind";
      const spec = inputEl(hintOf[w.kind || "cron"]); spec.value = specOf(w) || ""; spec.style.flex = "1"; spec.dataset.f = "spec";
      const prompt = inputEl("what to do each time"); prompt.value = w.prompt || ""; prompt.style.flex = "1 1 100%"; prompt.dataset.f = "prompt";
      kind.onchange = () => { spec.placeholder = hintOf[kind.value]; };
      row.appendChild(kind); row.appendChild(spec);
      row.appendChild(mkBtn("remove", "linky", () => row.remove()));
      row.appendChild(prompt);        // a sentence: the whole second line
      row.dataset.orig = JSON.stringify(w);
      wakes.appendChild(row);
    };
    for (const w of a.wake || []) addWake(w);
    body.appendChild(wakes);
    body.appendChild(mkBtn("Add a wake", "ghost-btn", () => addWake({ kind: "cron" })));
    const readWakes = () => [...wakes.children].map((row) => {
      const kind = row.querySelector('[data-f="kind"]').value, spec = row.querySelector('[data-f="spec"]').value.trim(), prompt = row.querySelector('[data-f="prompt"]').value.trim();
      // what this form does not show (a mail wake's folder, account and reply, a rack wake's recipe and
      // threshold, a feed's interval) stays as it was; a wake changed to another kind starts clean
      const orig = JSON.parse(row.dataset.orig || "{}");
      const w = orig.kind === kind ? Object.assign({}, orig) : { kind };
      if (kind === "cron") w.cron = spec;
      else if (kind === "interval") w.every_min = parseInt(spec, 10) || 0;
      else if (kind === "rack") w.events = spec.split(/[,\s]+/).filter(Boolean);
      else if (kind === "mail") w.from = spec.split(/[,\s]+/).filter(Boolean);
      else if (kind === "poller") { const [what, ...rest] = spec.split(/\s+/); const arg = rest.join(" "); w.what = what; delete w.url; delete w.repo; if (what === "ci") w.repo = arg; else if (arg) w.url = arg; }
      else if (kind === "folder") w.path = spec;
      if (prompt) w.prompt = prompt; else delete w.prompt;
      return w;
    });
    const note = mk("span", "hint");
    const line = mk("div", "pa-line");
    line.appendChild(mkBtn("Save", "solid-btn", async () => {
      let n = {};
      try { n = needs.value.trim() ? JSON.parse(needs.value) : {}; } catch (e) { note.textContent = "needs is not valid JSON"; note.style.color = "var(--err)"; return; }
      const split = (v) => v.split(/[,\s]+/).filter(Boolean);
      const agent = {
        id: a.id, name: name.value.trim(), purpose: purpose.value.trim(), instructions: instr.value.trim(), shape: shape.value,
        roles: { master: roleSel.master.value, thinking: roleSel.thinking.value, fast: roleSel.fast.value }, needs: n,
        skills: split(skills.value), access: Object.assign({}, a.access || {}, { mcp_servers: split(servers.value) }),
        channels: paChannels(chans.value),
        wake: readWakes(),
      };
      try { await paPost({ action: "save", agent }); note.style.color = ""; note.textContent = "saved"; await renderPA(true); openPA(a.id, "setup"); }
      catch (e) { note.textContent = e.message; note.style.color = "var(--err)"; }
    }));
    line.appendChild(mkBtn(a.enabled === false ? "Switch on" : "Switch off", "ghost-btn", async () => { try { await paPost({ action: a.enabled === false ? "enable" : "disable", id: a.id }); } catch (e) { showNotice(e.message); } await renderPA(true); openPA(a.id, "setup"); }));
    if (!a.builtin) line.appendChild(mkBtn("Delete", "ghost-btn danger", async () => {
      if (!(await askConfirm("Remove " + a.name + "? Its folder, memory and all, moves to the agents folder's .trash.", { danger: true, okLabel: "Delete" }))) return;
      try { await paPost({ action: "delete", id: a.id }); } catch (e) { showNotice(e.message); return; }
      state.pa.open = null; $("agents-detail").innerHTML = "<div class='empty-state'><b>Nothing open</b><span>Click an agent on the left to open it here.</span></div>"; renderPA();
    }));
    line.appendChild(note); body.appendChild(line);
    const where = mk("div", "hint"); where.style.overflowWrap = "anywhere";
    where.textContent = "Its folder: " + d.folder + (d.jobs.length ? "  \u00b7  " + d.jobs.length + " job" + (d.jobs.length === 1 ? "" : "s") + " on the Jobs screen" : "");
    body.appendChild(where);
    // its own computer: a folder on the worker that outlives a run (notes, downloads, its browser's profile)
    if (state.pa.info.goals) {
      const home = mk("div", "pa-line"); home.id = "pa-home";
      const txt = mk("span", "hint", "Its home on the worker: " + d.home + "  \u00b7  \u2026");
      home.appendChild(txt); body.appendChild(home);
      fetch("/api/agents/home?id=" + a.id).then((r) => r.json()).then((h) => {
        if (!document.body.contains(home)) return;
        txt.textContent = "Its home on the worker: " + d.home + "  \u00b7  " + (!h.ok ? (h.error || "could not ask the worker") : !h.exists ? "empty: nothing kept yet" : h.files + " file" + (h.files === 1 ? "" : "s") + ", " + fmtBytes(h.bytes));
        if (h.ok && h.exists) home.appendChild(mkBtn("Reset home", "linky", async () => {
          if (!(await askConfirm("Empty " + a.name + "'s home on the worker? Its files and its browser's logins go. Its memory stays.", { danger: true, okLabel: "Empty home" }))) return;
          try { await paPost({ action: "reset_home", id: a.id }); } catch (e) { showNotice(e.message); }
          openPA(a.id, "setup");
        }));
      }).catch(() => {});
    }
  }

  // live: the list follows every change; the open agent follows what happens to it
  onLive("agents", () => paSoon());
  onLive("channels", () => { if (state.screen === "agents") renderPAChannels(); });
  onLive("inbox", (e) => {
    const d = e.data || {};
    paSoon();
    const w = state.pa.waiting;
    if (w && d.agent === w.agent && d.id === w.wake && e.type === "state") {
      if (d.run && d.state === "running") paFollow(w.agent, w.wake, d.run, d.shape === "goal");
      else { const note = $("pa-ask-note"); if (note && d.state !== "new") note.textContent = d.state + (d.why ? ": " + d.why : ""); }
    } else if (e.type === "state" && d.state === "running" && d.run && state.screen === "agents" && state.pa.open === d.agent &&
               state.pa.tab === "ask" && !state.pa.es) {
      // a run of the agent open here that was asked elsewhere (bb, Telegram, its schedule): followed here too
      paFollow(d.agent, d.id, d.run, d.shape === "goal");
    }
    if (state.screen === "agents" && state.pa.open === d.agent && state.pa.tab === "inbox" && e.type === "state") openPA(d.agent, "inbox");
  });

  // "@ops what served overnight?" in the Playground: the agent answers in this chat
  async function askAgentInChat(aid, ask, raw) {
    const agent = state.pa.list.find((x) => x.id === aid);
    state.messages.push({ role: "user", content: raw }, { role: "bot", content: "", reasoning: "", meta: "", model: "@" + aid, thinkOpen: true });
    const bot = state.messages[state.messages.length - 1];
    state.streaming = true; $("send-btn").classList.add("stop"); renderMessages();
    const finish = (err) => {
      if (err) bot.error = err;
      bot.status = null; state.streaming = false; state.turnRun = null; $("send-btn").classList.remove("stop");
      bot.meta = (agent ? agent.name : aid) + " · agent"; renderMessages(); saveSession();
    };
    let r;
    try { r = await paPost({ action: "ask", id: aid, text: ask, thread: "pg" }); } catch (e) { finish("could not ask " + aid + ": " + e.message); return; }
    const follow = (rid) => {
      state.turnRun = rid;
      followRun(rid, (e) => {
        const d = e.data || {};
        if (e.type === "delta" && d.content) bot.content = (bot.content || "") + d.content;
        else if (e.type === "hop") bot.content = "";
        else if (e.type === "tool_call") bot.toolUse = (bot.toolUse || []).concat([{ name: d.name, args: d.args || "{}", result: "", error: false }]);
        else if (e.type === "out" && d.line != null) bot.status = { text: String(d.line).slice(0, 160), slow: false };
        else if (e.type === "approval") bot.status = { text: "waiting: " + d.tool + " asks before it runs", slow: false };
        else if (e.topic === "runs" && e.type === "finished") {
          fetch("/api/agents/wake?id=" + aid + "&wake=" + r.wake).then((x) => x.json()).then((x) => {
            const w = x.wake || {};
            if (w.answer) bot.content = w.answer;
            finish(w.state === "error" && !w.answer ? (w.why || "it did not finish") : null);
          }).catch(() => finish(null));
          return;
        } else return;
        renderMessages(true);
      });
    };
    if (r.run) { follow(r.run); return; }
    bot.status = { text: r.state === "new" ? (agent ? agent.name : aid) + " is busy; your ask is next in line" : (r.state || "waiting") + (r.why ? ": " + r.why : ""), slow: false };
    renderMessages(true);
    const t0 = Date.now();
    const poll = setInterval(async () => {
      try {
        const w = (await (await fetch("/api/agents/wake?id=" + aid + "&wake=" + r.wake)).json()).wake || {};
        if (w.run) { clearInterval(poll); follow(w.run); }
        else if (["deferred", "parked", "dropped"].includes(w.state) || Date.now() - t0 > 900000) { clearInterval(poll); bot.content = (agent ? agent.name : aid) + " will answer later: " + (w.why || w.state) + ". The answer will be in its inbox, on the Agents screen."; finish(null); }
      } catch (e) {}
    }, 1500);
  }

  // Agents has two tabs: Agents (the ones that persist, the Court among them: a goal through the court is
  // an ask of the Court) and Settings (where agents work, the court's setup)
  try { state.agentsTab = localStorage.getItem("bb.agentsTab") || "agents"; } catch (e) { state.agentsTab = "agents"; }
  function agentsTab(tab) {
    if (tab !== "settings" && tab !== "court") tab = "agents";          // (a Master tab remembered from before 0.9.1 is the Court/Agents now)
    state.agentsTab = tab;
    try { localStorage.setItem("bb.agentsTab", tab); } catch (e) {}
    for (const b of document.querySelectorAll("#agents-tabs button")) b.classList.toggle("on", b.dataset.atab === tab);
    for (const el of document.querySelectorAll("#screen-agents .agents-left > [data-apane]")) {
      const panes = (el.dataset.apane || "").split(/\s+/).filter(Boolean);
      el.hidden = el.dataset.off === "1" || !panes.includes(tab);
    }
    if (tab === "court" && state.pa && state.pa.open !== "court") {
      openPA("court", "ask");
    }
  }
  for (const b of document.querySelectorAll("#agents-tabs button")) b.onclick = () => agentsTab(b.dataset.atab);
  if ($("court-open-settings")) $("court-open-settings").onclick = () => agentsTab("settings");
  if ($("court-new-goal")) $("court-new-goal").onclick = () => {
    openPA("court", "ask").then(() => { const ta = $("pa-ask-text"); if (ta) ta.focus(); }).catch(() => {});
  };
  // Agents > Settings, scrolled to the Agent plane card, which flashes once
  function showPlane() {
    agentsTab("settings");
    const c = $("agents-plane");
    if (c) { c.scrollIntoView({ behavior: "smooth", block: "start" }); c.classList.remove("flash"); void c.offsetWidth; c.classList.add("flash"); }
  }
  async function renderAgents() {
    renderPA();
    if (state.pa.open && state.pa.tab !== "rules" && state.pa.tab !== "setup") openPA(state.pa.open, state.pa.tab);
    let d = {};
    try { d = await (await fetch("/api/agents")).json(); } catch (e) {}
    state.agents = d;
    $("agents-sub").textContent = d.enabled
      ? (d.mode === "ssh" ? "working on " + d.host : "working on this computer")
      : "off";

    let gws = [];
    try { gws = ((await (await fetch("/api/gateways")).json()).gateways || []).filter((g) => g.enabled !== false); } catch (e) {}
    const hostOf = (u) => { try { const h = new URL(u).hostname; return /^(127\.|localhost$|\[?::1)/.test(h) ? "this computer" : h; } catch (e) { return u; } };
    const modelHosts = [...new Set(gws.map((g) => hostOf(g.url)))];
    let warn = $("agents-one-machine");
    if (!warn) {
      warn = document.createElement("div"); warn.id = "agents-one-machine"; warn.className = "card agents-warn"; warn.dataset.apane = "agents";
      $("pa-models").parentNode.insertBefore(warn, $("pa-models"));
    }
    const one = modelHosts.length <= 1 || d.mode === "local" || (d.host && modelHosts.includes(d.host));
    warn.dataset.off = one ? "" : "1";
    if (one) {
      warn.textContent = "";
      warn.appendChild(helpDom("**One machine?** Agents send many requests at once: a master and several workers, each with long prompts. " +
        "On a single machine they share its GPU with everything else, and every answer, yours included, slows down dramatically. " +
        "With one machine, use the [Playground](#playground), a [Project](#projects) or `bb` in a terminal instead. " +
        "Agents pay off with a second machine for the workers' model, or a separate worker. → [Agents](help:agents)"));
    }

    // where everything runs, in one line: models, this app, agents
    const topo = $("agents-topology");
    topo.textContent = "";
    const tl = document.createElement("div"); tl.className = "topo-line";
    const part = (k, v) => { const sp = document.createElement("span"); const b = document.createElement("b"); b.textContent = k + " "; sp.appendChild(b); sp.appendChild(document.createTextNode(v)); tl.appendChild(sp); };
    part("Models", gws.filter((g) => g.name !== "this computer").map((g) => g.name).join(", ") || (gws.length ? "this computer" : "none yet"));
    part("Control", "this app");
    part("Agents", !d.enabled ? "off: pick a machine below" : d.mode === "ssh" ? d.host : "this computer");
    topo.appendChild(tl);
    if (d.enabled) {
      const off = document.createElement("button"); off.type = "button"; off.className = "linky"; off.style.marginTop = "6px";
      off.textContent = "disconnect this worker";
      off.onclick = async () => {
        if (!(await askConfirm("Turn agents off? The worker and its harness are not touched; you can reconnect any time.", { okLabel: "Turn off" }))) return;
        await fetch("/api/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "disable" }) });
        renderAgents();
      };
      topo.appendChild(off);
    }
    if (!d.enabled) {
      const warn = document.createElement("div");
      warn.className = "msg-note";
      warn.textContent = "Agents are off. Pick where they work under Agent plane below, or connect a worker by hand.";
      topo.appendChild(warn);
      const byHand = document.createElement("details");
      const sm = document.createElement("summary"); sm.className = "hint"; sm.textContent = "Connect a worker by hand"; byHand.appendChild(sm);
      byHand.appendChild(workerSetupForm(d));
      topo.appendChild(byHand);
    } else if (!d.isolated) {
      const warn = document.createElement("div");
      warn.className = "msg-note";
      warn.textContent = "Agents work on this computer, beside the app: the exception to a separate worker. Each task runs in its own sandbox; " +
        "the master runs here.";
      topo.appendChild(warn);
    }
    agentsTab(state.agentsTab);
    Promise.all([planeCard(), courtCard()]).then(() => agentsTab(state.agentsTab));

    // master persona (only overwrite when not focused/editing)
    if (document.activeElement !== $("master-name")) $("master-name").value = d.master_name || "";
    if (document.activeElement !== $("master-instructions")) $("master-instructions").value = d.master_instructions || "";
    if (document.activeElement !== $("run-timeout") && d.run_timeout_s) $("run-timeout").value = Math.round(d.run_timeout_s / 60);
    // which model each of the court's roles runs on: the app's roles (Settings, Roles). A role that names
    // no model leaves it to the worker's own config
    const courtLine = $("court-models"), cm = d.court_models || {}, unused = d.roles_unused || [];
    if (courtLine) {
      courtLine.textContent = "";
      for (const [role, label, app] of [["master", "master", "big"], ["thinking", "thinking (wazir, Malikah, panels)", "thinking"], ["fast", "minions", "fast"]]) {
        const item = document.createElement("span"); item.dataset.role = role;
        item.textContent = label + ": " + (cm[role] || "the worker's default");
        item.title = cm[role] ? "the " + app + " role"
          : unused.includes(role) ? "the " + app + " role names a model, and this worker is not handed it"
          : "the " + app + " role names no model, so the worker's own config decides";
        const missing = (d.unserved || {})[role];
        if (missing) {
          // a model no gateway serves: a goal will not start with it
          const warn = document.createElement("span"); warn.className = "not-served"; warn.textContent = "not served anywhere";
          warn.title = missing + " is not served by any gateway right now: give the " + app + " role another model, or serve it on Deploy";
          item.appendChild(document.createTextNode(" ")); item.appendChild(warn);
        }
        courtLine.appendChild(item);
      }
      // what this worker's harness does with the roles, where that is not simply "runs on them": too old for
      // them, not readable (a goal takes that as old), or a worker over ssh nobody has asked yet
      const named = Object.values(cm).some(Boolean);
      const said = d.harness_state === "old" && unused.length ? "this worker's harness is too old to take your roles: Work here updates it"
        : d.harness_state === "unread" && unused.length ? "this worker's harness could not be read, so it keeps its own models: Work here sets one up"
        : d.harness_state === "unasked" && named ? "this worker has not said yet whether it takes your roles: Test asks it"
        : "";
      if (said) {
        const old = document.createElement("span"); old.className = "not-served"; old.id = "court-models-old";
        old.dataset.state = d.harness_state; old.textContent = said;
        courtLine.appendChild(old);
      }
      $("court-models-roles").onclick = () => { state.settingsTab = "models"; try { localStorage.setItem("bb.settingsTab", "models"); } catch (e) {} go("settings"); };
    }
    renderMinionPool(d);
    for (const sel of document.querySelectorAll(".effort-sel")) {
      if (document.activeElement === sel) continue;
      const plan = sel.dataset.plan === "1";
      sel.textContent = "";
      for (const [v, label] of [["", plan ? "quick (default)" : "model default"], ["off", "off"], ["low", "low"], ["medium", "medium"],
                                ["high", "high"], ["max", "max"]].concat(plan ? [["same", "same as answering"]] : [])) {
        const o = document.createElement("option"); o.value = v; o.textContent = label; sel.appendChild(o);
      }
      sel.value = d[sel.dataset.key] || "";
    }

    state.agentsOn = !!d.enabled;
    renderAgentSlaves();
    renderRecentGoals(d.recent || []);
  }

  // Every goal of the last two weeks, whoever asked it (the Court, an agent, bb, a job): its whole log a click away
  function renderRecentGoals(recent) {
    const runs = $("agents-runs");
    if (!runs) return;
    runs.textContent = "";
    if (!recent.length) {
      runs.innerHTML = "<div class='empty-state'><b>No goals yet</b><span>Each goal shows here, the Court's or an agent's. Click one to read its full log.</span></div>";
      return;
    }
    const whose = (via) => !via || via === "app" ? "bb" : String(via).startsWith("agent:") ? String(via).slice(6) : String(via).startsWith("job:") ? "a job" : String(via);
    for (const r of recent) {
      const card = document.createElement("div");
      card.className = "card run-card";
      card.style.gap = "6px"; card.style.cursor = "pointer";
      const top = document.createElement("div");
      top.className = "skill-head";
      top.innerHTML = "<b style='font-size:13px;font-weight:500'></b><span class='src mono'></span>";
      top.children[0].textContent = (r.goal || "").slice(0, 120) || "(no goal)";
      top.children[1].textContent = (r.killed ? r.killed : ("exit " + r.exit)) + " · " + (r.lines || 0) + " lines";
      const when = document.createElement("div");
      when.className = "skill-tags mono";
      when.textContent = whose(r.via) + " · " + (r.host || "") + " · " + relTime((r.ts || 0) * 1000) + (r.id ? "  ·  click to read" : "");
      card.appendChild(top); card.appendChild(when);
      if (r.id) { card.dataset.run = r.id; card.onclick = () => openRunLog(r.id); }
      runs.appendChild(card);
    }
  }

  function detailPane(title, sub) {
    const box = $("agents-detail");
    box.textContent = "";
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = "<div class='skill-id'><b></b><span class='src mono'></span></div><button class='linky' type='button'>close</button>";
    head.querySelector("b").textContent = title;
    head.querySelector(".src").textContent = sub || "";
    head.querySelector("button").onclick = () => {
      state.agentDetail = null;
      box.innerHTML = "<div class='empty-state'><b>Nothing open</b><span>Click an agent, a goal or a worker of the court to read it here.</span></div>";
    };
    box.appendChild(head);
    return box;
  }

  async function openRunLog(id) {
    state.agentDetail = { kind: "run", id };
    const box = detailPane("goal " + id, "loading…");
    try {
      const d = await (await fetch("/api/agents/log?id=" + encodeURIComponent(id))).json();
      if (d.error) { box.appendChild(document.createTextNode("error: " + d.error)); return; }
      box.querySelector(".src").textContent = (d.host || "") + "  ·  " + (d.killed ? d.killed : "exit " + d.exit) +
        "  ·  " + (d.output || []).length + " lines";
      const g = document.createElement("div"); g.className = "skill-desc"; g.textContent = d.goal || ""; box.appendChild(g);
      const pre = document.createElement("pre"); pre.className = "skill-body"; pre.id = "run-log";
      pre.textContent = (d.output || []).join("\n") || "(no output recorded)";
      box.appendChild(pre);
    } catch (e) { box.appendChild(document.createTextNode("error: " + e.message)); }
  }

  function fmtEvent(e) {
    const t = e.ts ? new Date(e.ts * 1000).toLocaleTimeString([], { hour12: false }) : "";
    let what = e.kind || "";
    if (e.kind === "llm_call") what = "step " + e.step + " \u2192 model (" + Math.round((e.prompt_chars || 0) / 1000) + "k chars)";
    else if (e.kind === "llm_reply") what = "model \u2192 " + ((e.tool_calls || []).length ? "calls " + e.tool_calls.join(", ") : (e.text || "").slice(0, 120));
    else if (e.kind === "tool") what = (e.ok ? "\u2713 " : "\u2717 ") + e.name + " " + (e.args || "").slice(0, 160);
    else if (e.kind === "verdict") what = "verifier: " + (e.passed ? "passed" : "failed \u2014 " + (e.failures || []).join("; ").slice(0, 200));
    else if (e.kind === "transcript_trim") what = "trimmed " + e.chars + " chars of old tool output";
    else if (e.kind === "bad_submission") what = "submission rejected: " + (e.error || "");
    else if (e.kind === "spawn") what = "spawned " + (e.slave_id || "") + " (" + (e.role || "") + ", " + (e.depth || "") + ")";
    else if (e.kind === "llm") what = "round " + (e.step != null ? e.step : "?") + " \u00b7 " + (e.elapsed_s != null ? e.elapsed_s + " s" : "") + " \u00b7 " + (e.completion_tokens || 0) + " tok out \u00b7 " + ((e.tools || []).length ? "called " + e.tools.join(", ") : "wrote prose: " + (e.text || "").slice(0, 200));
    else if (e.kind === "final_answer") what = "final answer" + (e.source ? " (" + e.source + ")" : "") + ": " + (e.text || "").slice(0, 300);
    else if (e.kind === "bail") what = "gave up: " + (e.reason || "");
    else if (e.kind === "panel") what = "skeptic panel on " + (e.slave_id || "") + ": " + (e.passed ? "passed" : (e.unverifiable ? "unverifiable" : "failed")) + ((e.failures || []).length ? " \u2014 " + e.failures.join("; ").slice(0, 200) : "");
    else if (e.kind === "llm_timeout_retry") what = "model call timed out; retry " + (e.attempt || "");
    else if (e.kind === "reply_cut") what = "reply cut off at the output cap (" + (e.completion_tokens || 0) + " tok); lost call: " + ((e.tools || []).join(", ") || "none");
    else if (e.kind === "spawn_result") what = "finished: " + (e.success ? "success" : (/unverified|partial result recovered/.test(e.error || "") ? "answered, unverified" : "failed")) + " \u00b7 " + (e.tokens || 0) + " tok" + (e.error ? " \u00b7 " + e.error : "");
    else { const rest = Object.assign({}, e); delete rest.ts; delete rest.kind; delete rest.actor; what = e.kind + " " + JSON.stringify(rest).slice(0, 160); }
    return t + "  " + what;
  }

  async function openSlaveDetail(id, quiet) {
    state.agentDetail = { kind: "slave", id };
    let d = {};
    try { d = await (await fetch("/api/agents/slave?id=" + encodeURIComponent(id))).json(); } catch (e) { d = { error: e.message }; }
    if (!state.agentDetail || state.agentDetail.id !== id) return;   // user opened something else meanwhile
    const box = detailPane(id, "");
    if (!d.ok || !d.found) { box.appendChild(document.createTextNode(d.error || "nothing recorded for " + id)); return; }
    const r = d.record || {};
    const add = (label, text, mono) => {
      if (text == null || text === "" || (Array.isArray(text) && !text.length)) return;
      const h = document.createElement("div"); h.className = "glabel"; h.textContent = label; box.appendChild(h);
      const b = document.createElement(mono ? "pre" : "div");
      b.className = mono ? "skill-body" : "skill-desc"; b.style.whiteSpace = "pre-wrap";
      b.textContent = Array.isArray(text) ? text.join("\n") : String(text);
      box.appendChild(b);
    };
    const head = box.querySelector(".skill-head");
    head.querySelector("b").textContent = (r.role || id) + " \u00b7 " + id;
    if (d.running) {
      const sb = document.createElement("button"); sb.type = "button"; sb.className = "rate-btn bad"; sb.textContent = "stop";
      sb.style.marginRight = "8px"; sb.onclick = () => stopSlave(id);
      head.insertBefore(sb, head.querySelector("button"));
    }
    head.querySelector(".src").textContent = [
      d.running ? "running" : (r.success === true ? "\u2713 success" : (r.success === false ? (r.answer ? "\u25b3 answered, unverified" : "\u2717 failed") : "")),
      r.depth, r.network ? "network" : (r.network === false ? "no-network" : null),
      r.tokens != null ? r.tokens + " tok" : null,
      r.confidence != null ? "confidence " + r.confidence : null,
      (r.skills || []).length ? "skills: " + r.skills.join(", ") : null,
    ].filter(Boolean).join("  \u00b7  ");
    add("Brief", d.brief || r.brief, true);
    add("Answer", r.answer, true);
    if ((r.evidence || []).length) add("Evidence", r.evidence.map((e, i) => (i + 1) + ". " + (e.claim || "") + "\n   \u2190 " + (e.source || "")), true);
    add("Unknowns", r.unknowns, true);
    add("Error", r.error, true);
    add("What it did \u00b7 " + (d.events || []).length + " events", (d.events || []).map(fmtEvent), true);
  }

  // The goal's result, on top: what was asked, the master's answer drawn from its
  // workers' results, and how it ended (or that it is still working).
  function answerCard(d) {
    const a = d.answer || {};
    const card = document.createElement("div"); card.className = "card answer-card"; card.style.gap = "8px";
    if (!a.goal_id && !d.running) { card.hidden = true; return card; }
    const head = document.createElement("div"); head.className = "skill-head";
    head.innerHTML = "<div class='skill-id'><b>Answer</b><span class='src mono'></span></div><span class='src mono answer-state'></span>";
    const st = head.querySelector(".answer-state");
    const mins = (s) => s >= 90 ? Math.round(s / 60) + " min" : Math.round(s || 0) + " s";
    if (d.running) { st.textContent = "◆ working — the answer comes here"; st.classList.add("live-dot"); }
    else if (a.outcome === "answered" || a.text) st.textContent = "✓ answered" + (a.elapsed_s ? " in " + mins(a.elapsed_s) : "") + (a.ended ? " · " + relTime(a.ended * 1000) : "");
    else if (a.outcome) { st.textContent = "⚠ " + a.outcome.replace("_", " ") + (a.reason ? ": " + a.reason : ""); st.style.color = "var(--err)"; }
    head.querySelector(".src").textContent = a.goal ? "“" + (a.goal.length > 140 ? a.goal.slice(0, 140) + "…" : a.goal) + "”" : "";
    card.appendChild(head);
    if (a.text && !(d.running && a.goal_id && d.progress && !a.outcome)) {
      const body = helpDom(a.text); body.classList.add("answer-body");
      card.appendChild(body);
      const acts = document.createElement("div"); acts.style.cssText = "display:flex;gap:8px";
      const cp = document.createElement("button"); cp.type = "button"; cp.className = "ghost-btn"; cp.textContent = "Copy";
      cp.onclick = async () => { try { await navigator.clipboard.writeText(a.text); cp.textContent = "Copied"; setTimeout(() => (cp.textContent = "Copy"), 1500); } catch (e) {} };
      acts.appendChild(cp); card.appendChild(acts);
    } else if (!d.running && a.outcome && !a.text) {
      const n = document.createElement("div"); n.className = "hint"; n.textContent = "No answer came back. The master's decisions below say where it stopped.";
      card.appendChild(n);
    }
    return card;
  }

  // Wrap up: the master answers now with what it has (unlike Stop, you still get an answer)
  function wrapButton(run, wrapping) {
    const b = mkBtn(wrapping ? "Wrapping up…" : "Wrap up", "ghost-btn", async () => {
      b.disabled = true;
      try {
        const r = await (await fetch("/api/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "wrapup", run }) })).json();
        b.textContent = r.ok ? "Wrapping up…" : (r.error || "could not ask");
      } catch (e) { b.disabled = false; }
    });
    b.disabled = !!wrapping; b.dataset.wrap = run;
    b.title = "The master answers now with what it has: no new workers";
    return b;
  }

  // What the court is doing, on the Agents tab: the goal running now (the Court's, or another agent's), else
  // the last one. While one runs it looks again every few seconds, and so does a worker open on the right
  async function renderAgentSlaves() {
    const box = $("agents-slaves");
    let d = { ok: false };
    try { d = await (await fetch("/api/agents/slaves")).json(); } catch (e) {}
    const live = $("agents-live");
    if (live) { live.dataset.off = state.agentsOn === false ? "1" : ""; live.hidden = live.dataset.off === "1" || !(live.dataset.apane || "").split(/\s+/).includes(state.agentsTab); }
    clearTimeout(state.slavesTimer);
    if (d.running) state.slavesTimer = setTimeout(() => {
      if (state.screen !== "agents") return;
      renderAgentSlaves();
      if (state.agentDetail && state.agentDetail.kind === "slave") openSlaveDetail(state.agentDetail.id, true);
    }, 5000);
    box.textContent = "";
    box.appendChild(answerCard(d));
    // The master's own decisions, live: spawns, waits, results collected,
    // synthesis. This is the Sultan working, not just its minions.
    if ((d.master || []).length) {
      const mc = document.createElement("div");
      mc.className = "card live-card"; mc.style.gap = "6px";
      const mh = document.createElement("div"); mh.className = "skill-head";
      mh.innerHTML = "<div class='skill-id'><b></b><span class='src mono'></span></div><span class='src mono master-state'></span>";
      mh.querySelector("b").textContent = (d.master_name || "Master") + " \u00b7 master";
      // working only while a goal runs; afterwards, how its last goal ended
      const last = d.master[d.master.length - 1] || {};
      const ended = last.name === "final_answer" || last.kind === "final_answer";
      const st = mh.querySelector(".master-state");
      mh.querySelector(".src").textContent = d.master.length + " recent decisions";
      if (d.running) {
        const g = d.progress || {};
        const mins = (x) => Math.round((x || 0) / 60);
        st.textContent = g.wrapping ? "\u25c6 wrapping up" : "\u25c6 deciding"; st.classList.add("live-dot");
        if (g.round) mh.querySelector(".src").textContent = "round " + g.round + "  \u00b7  " + mins(g.elapsed_s) + (g.deadline_s ? " of " + mins(g.deadline_s) : "") + " min  \u00b7  workers " + (g.done || 0) + " of " + (g.spawned || 0) + " done" + (g.running ? ", " + g.running + " running" : "");
        const run = ((d.goals || [])[0] || {}).run;
        if (run) mh.appendChild(wrapButton(run, g.wrapping));
      }
      else { st.textContent = ended ? "\u2713 answered" + (last.ts ? " \u00b7 " + relTime(last.ts * 1000) : "") : "idle"; mc.classList.remove("live-card"); }
      mc.appendChild(mh);
      const ev = document.createElement("div");
      ev.className = "skill-tags mono"; ev.style.whiteSpace = "pre-wrap"; ev.style.lineHeight = "1.55";
      ev.textContent = d.master.slice(-10).map((e) => {
        const t = e.ts ? new Date(e.ts * 1000).toLocaleTimeString([], { hour12: false }) : "";
        if (e.kind === "tool") return t + "  " + (e.name || "tool") + (e.args ? " " + String(e.args).slice(0, 110) : "") + (e.result ? " \u2192 " + String(e.result).slice(0, 90) : "");
        return fmtEvent(e);
      }).join("\n");
      mc.appendChild(ev);
      box.appendChild(mc);
    }
    // Running right now: each live slave streams its events to the worker,
    // and this is them, as they happen — the LLM steps, every tool call,
    // verdicts — so a working agent is never a black box.
    for (const l of (d.live || [])) {
      const card = document.createElement("div");
      card.className = "card live-card"; card.style.gap = "6px";
      const head = document.createElement("div");
      head.className = "skill-head";
      head.innerHTML = "<div class='skill-id'><b></b><span class='src mono'></span></div><span style='display:flex;gap:8px;align-items:center'><span class='src mono live-dot'>\u25cf running</span><button class='rate-btn bad' type='button' title='Stop this agent now'>stop</button></span>";
      head.querySelector("b").textContent = l.name || "slave";
      head.querySelector(".src").textContent = (l.events || []).length + " recent events";
      head.querySelector("button").onclick = (ev) => { ev.stopPropagation(); stopSlave(l.name); };
      card.appendChild(head);
      const ev = document.createElement("div");
      ev.className = "skill-tags mono"; ev.style.whiteSpace = "pre-wrap"; ev.style.lineHeight = "1.55";
      ev.textContent = (l.events || []).slice(-8).map(fmtEvent).join("\n");
      card.appendChild(ev);
      card.style.cursor = "pointer"; card.title = "Click to read everything this agent has done";
      card.onclick = () => openSlaveDetail(l.name);
      box.appendChild(card);
    }
    if (!d.ok || (!(d.slaves || []).length && !(d.live || []).length)) {
      if (d.running) {
        // a goal has started and no worker yet: say so under what the master has decided so far
        const n = document.createElement("div"); n.className = "hint"; n.id = "court-live-wait";
        n.textContent = "A goal is running: the workers its master spawns show here as they start.";
        box.appendChild(n);
        return;
      }
      box.textContent = "";
      const empty = document.createElement("div"); empty.className = "empty-state";
      const eb = document.createElement("b"); eb.textContent = "No agent activity yet";
      const esp = document.createElement("span");
      esp.textContent = state.agentsOn === false ? "Agents are off: pick where they work in Settings." :
        d.error && /No such file/.test(d.error) ? "Nothing has run on this worker yet." :
        d.error ? "Could not read the worker's activity (" + d.error + ")." :
        "Each slave the master spawns appears here — its role, whether it had network, whether it succeeded, and what it found.";
      empty.append(eb, esp);
      box.appendChild(empty);
      return;
    }
    for (const sl of d.slaves) {
      const card = document.createElement("div");
      card.className = "card"; card.style.gap = "6px";
      const head = document.createElement("div");
      head.className = "skill-head";
      const ok = sl.success ? "✓ done" : (sl.answer ? "△ answered, unverified" : (sl.error ? "✗ failed" : "…"));
      head.innerHTML = "<div class='skill-id'><b></b><span class='src mono'></span></div><span class='src mono'></span>";
      head.querySelector("b").textContent = sl.role || "slave";
      head.querySelectorAll(".src")[0].textContent =
        (sl.network ? "network" : "no-network") + " · " + (sl.depth || "") +
        (sl.engine ? " · on " + sl.engine + (sl.model ? " (" + sl.model + ")" : "") : "");
      head.querySelectorAll(".src")[1].textContent = ok + " · " + (sl.tokens || 0) + " tok";
      const brief = document.createElement("div");
      brief.className = "skill-desc";
      brief.textContent = sl.brief || "";
      card.appendChild(head); card.appendChild(brief);
      const detail = sl.success ? sl.answer : (sl.answer ? sl.answer + (sl.error ? "\n[unverified: " + sl.error + "]" : "") : sl.error);
      if (detail) {
        const dv = document.createElement("div");
        dv.className = "skill-tags mono"; dv.style.whiteSpace = "pre-wrap";
        dv.textContent = detail;
        card.appendChild(dv);
      }
      if (sl.id) {
        card.style.cursor = "pointer"; card.title = "Click to read the full answer, evidence and every step";
        card.onclick = () => openSlaveDetail(sl.id);
      }
      box.appendChild(card);
    }
  }

  async function stopSlave(id) {
    if (!(await askConfirm("Stop agent " + id + " now? The master will see it end and decide what to do.", { danger: true, okLabel: "Stop agent" }))) return;
    try {
      const r = await (await fetch("/api/agents/slave", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "kill", id }) })).json();
      if (!r.ok) showNotice("could not stop " + id + ": " + (r.error || r.result || "unknown"));
    } catch (e) { showNotice("could not stop " + id + ": " + e.message); }
    renderAgentSlaves();
    if (state.agentDetail && state.agentDetail.id === id) openSlaveDetail(id, true);
  }

  async function saveMaster() {
    const btn = $("master-save"); btn.disabled = true;
    try {
      const res = await fetch("/api/agents", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "config",
          master_name: $("master-name").value.trim(),
          master_instructions: $("master-instructions").value.trim(),
          run_timeout_s: Math.max(5, parseInt($("run-timeout").value, 10) || 180) * 60,
          minion_pool: minionPoolValue(), minion_slots: parseInt($("minion-slots").value, 10) || 4,
          ...Object.fromEntries([...document.querySelectorAll(".effort-sel")].map((x) => [x.dataset.key, x.value])) }),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok || j.error) throw new Error(j.error || ("HTTP " + res.status));
      $("master-note").textContent = "Saved. The master uses this on the next run.";
    } catch (e) { $("master-note").textContent = "save failed: " + e.message; }
    btn.disabled = false;
  }

  // More engines for the minions: the same model (or a like one) served on other machines.
  // Each run's minions spread over them by free room, and fail over when one stops answering.
  function renderMinionPool(d) {
    const box = $("minion-pool");
    if (!box || box.contains(document.activeElement)) return;
    box.textContent = "";
    const chosen = new Map((d.minion_pool || []).map((e) => [e.model, e.slots || 4]));
    if (document.activeElement !== $("minion-slots")) $("minion-slots").value = d.minion_slots || 4;
    const main = (d.court_models || {}).fast || "";
    const ids = (state.models || []).filter((m) => m !== main);
    if (!ids.length) { const h = document.createElement("span"); h.className = "hint"; h.textContent = "Serve a model on another machine (or the same model on a second one) and it appears here."; box.appendChild(h); }
    for (const m of ids) {
      const row = document.createElement("label"); row.className = "pool-row";
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.dataset.model = m; cb.checked = chosen.has(m);
      const name = document.createElement("span"); name.className = "mono"; name.textContent = baseId(m);
      const gw = document.createElement("span"); gw.className = "hint"; gw.textContent = gatewayOf(m) ? "on " + gatewayOf(m) : "";
      const n = document.createElement("input"); n.type = "number"; n.min = 1; n.max = 64; n.className = "text-input pool-slots";
      n.value = chosen.get(m) || 4; n.title = "How many minions it runs at once";
      const at = document.createElement("span"); at.className = "hint"; at.textContent = "at once";
      row.append(cb, name, gw, n, at);
      box.appendChild(row);
    }
    const eng = d.pool_engines || [];
    const now = $("minion-pool-now");
    now.textContent = !main ? "" : eng.length > 1
      ? (d.pool_supported ? "Minions spread over " : "Chosen, but this worker's harness predates engine pools (Update it): ") +
        eng.map((e) => e.name + " (" + e.model + ", " + e.slots + " at once)").join(" · ") +
        " — up to " + eng.reduce((a, e) => a + e.slots, 0) + " minions at once."
      : "Minions run on " + (eng[0] ? eng[0].name + " (" + eng[0].model + ")" : "the fast role's model") + ". Tick more engines to spread them.";
  }
  function minionPoolValue() {
    return [...document.querySelectorAll("#minion-pool input[type=checkbox]:checked")].map((cb) => ({
      model: cb.dataset.model, slots: parseInt(cb.parentElement.querySelector(".pool-slots").value, 10) || 4 }));
  }

  function renderServers(status, cfg) {
    const box = $("tools-box");
    if (!box) return;
    box.textContent = "";
    const names = Object.keys(Object.assign({}, cfg, status));
    if (!names.length) {
      box.innerHTML = '<span class="hint">No MCP servers yet. Add one on the MCP screen — the model can then read and write through it.</span>';
      return;
    }
    for (const name of names) {
      const st = status[name] || { state: "unknown", tools: 0 };
      const on = !cfg[name] || cfg[name].enabled !== false;
      const r = document.createElement("div");
      r.className = "srv-row" + (on ? "" : " off");
      r.innerHTML = '<span class="d"></span><span class="n mono"></span><span class="s"></span>' +
        '<span class="acts"><button class="t" title="Enable/disable">\u25cf</button></span>';
      r.querySelector(".d").style.background =
        st.state === "ready" ? "var(--ok)" : st.state === "error" ? "var(--err)" : "var(--faint)";
      r.querySelector(".n").textContent = name;
      r.querySelector(".s").textContent =
        st.state === "ready" ? plural(st.tools, "tool")
        : st.state === "error" ? "error" : st.state;
      if (st.error) r.querySelector(".s").title = st.error;
      r.querySelector(".t").onclick = () => mcpAdmin({ action: "toggle", name });
      box.appendChild(r);
    }
  }

  async function mcpAdmin(payload) {
    const box = $("tools-box");
    box.innerHTML = '<span class="hint">applying…</span>';
    try {
      const r = await fetch("/api/mcp", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) showNotice(d.error || "failed");
    } catch (e) {
      showNotice(e.message);
    }
    await loadTools();   // re-read status and tool schemas after any change
  }

  /* ---------------- cluster ---------------- */
  // One view of every machine. Nodes come from rack monitors: `rack monitor
  // up` on a head node prints a URL, `rack monitor token` its token, and the
  // console fetches /v1/cluster server-side. Each node is drawn as a rack
  // unit: a faceplate, four meters (GPU, memory, CPU, power and heat), the
  // engines it serves, its links and disk, and its containers. The monitor
  // keeps 15 minutes of samples, so the traces are full the moment the
  // screen opens. The agents worker's own GPU (read over ssh by the agents
  // poll) is drawn as one more unit of the same shape.
  const GiB = 1073741824;
  const fmtUp = (s) => {
    if (s == null) return "—";
    const d = Math.floor(s / 86400), hr = Math.floor((s % 86400) / 3600);
    return d ? d + "d " + String(hr).padStart(2, "0") + "h" : hr + "h " + String(Math.floor((s % 3600) / 60)).padStart(2, "0") + "m";
  };
  const fmtGiB = (b) => (b == null ? "—" : (b / GiB >= 100 ? Math.round(b / GiB) : (b / GiB).toFixed(1)) + " GiB");
  const fmtRate = (bps) => {
    if (bps == null) return "—";
    const units = ["B/s", "kB/s", "MB/s", "GB/s"];
    let v = bps, i = 0;
    while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
    return (i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)) + " " + units[i];
  };
  const fmtCount = (n) => (n == null ? "—" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : n >= 1e3 ? (n / 1e3).toFixed(1) + "k" : String(Math.round(n)));
  const fmtPct = (v) => (v == null ? "—" : Math.round(v) + "%");
  const avg = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  const BAD_THROTTLE = ["power cap", "hw slowdown", "thermal", "hw thermal", "power brake"];
  state.rkOpen = {};          // node name -> containers list unfolded
  state.cluster = null;

  function rkEl(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // An area trace over the monitor's history. Gaps (null) are skipped, not
  // drawn as zero; `max` pins the scale (100 for percentages), else it fits
  // the data with headroom but never below `floor`, so an idle 10 W reads as
  // a low line rather than a full-height block.
  function rkSpark(values, max, cls, floor) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 100 32");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "rk-spark" + (cls ? " " + cls : ""));
    const vals = (values || []).map((v) => (v == null || isNaN(v) ? null : +v));
    const real = vals.filter((v) => v != null);
    if (real.length < 2) { svg.classList.add("empty"); return svg; }
    const top = max != null && max > 0 ? max : Math.max(floor || 1e-9, Math.max(...real) * 1.25);
    const n = vals.length;
    let line = "", first = null, last = null;
    vals.forEach((v, i) => {
      if (v == null) return;
      const x = (i * 100) / (n - 1), y = 31 - Math.max(0, Math.min(1, v / top)) * 29;
      line += (line ? " L" : "M") + x.toFixed(2) + " " + y.toFixed(2);
      if (first == null) first = x;
      last = x;
    });
    const area = document.createElementNS(NS, "path");
    area.setAttribute("d", line + " L" + last.toFixed(2) + " 32 L" + first.toFixed(2) + " 32 Z");
    area.setAttribute("class", "fill");
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", line);
    path.setAttribute("class", "line");
    path.setAttribute("vector-effect", "non-scaling-stroke");
    svg.append(area, path);
    return svg;
  }

  function rkMeter(label, big) {
    const m = rkEl("div", "rk-meter");
    m.appendChild(rkEl("div", "rk-k", label));
    m.appendChild(rkEl("div", "rk-big", big));
    return m;
  }

  function rkEngine(e, hist) {
    const row = rkEl("div", "rk-engine");
    const head = rkEl("div", "rk-ehead");
    const names = { vllm: "vLLM", sglang: "SGLang", "llama.cpp": "llama.cpp", ollama: "Ollama", openai: "OpenAI API" };
    head.appendChild(rkEl("span", "rk-kind", names[e.kind] || e.kind || "engine"));
    head.appendChild(rkEl("span", "rk-model", (e.models || []).join(", ") || "no model listed"));
    const meta = [];
    if (e.port != null) meta.push(":" + e.port);
    if (e.max_model_len) meta.push(Math.round(e.max_model_len / 1024) + "k context");
    head.appendChild(rkEl("span", "rk-emeta", meta.join(" · ")));
    const busy = (e.running || 0) + (e.waiting || 0);
    const stateTxt = e.ok === false ? "not answering" : busy ? "serving" : "idle";
    head.appendChild(rkEl("span", "rk-state " + (e.ok === false ? "err" : busy ? "busy" : "idle"), stateTxt));
    row.appendChild(head);
    if (e.ok === false) { row.appendChild(rkEl("div", "rk-sub", e.error || "")); return row; }
    if (e.kind === "ollama") { row.appendChild(rkEl("div", "rk-sub", e.loaded_bytes ? fmtGiB(e.loaded_bytes) + " loaded" : "nothing loaded")); return row; }
    if (e.kind === "openai") return row;
    const grid = rkEl("div", "rk-egrid");
    const cell = (label, big, sub, extra) => {
      const c = rkEl("div", "rk-cell");
      c.appendChild(rkEl("div", "rk-k", label));
      c.appendChild(rkEl("div", "rk-mid", big));
      if (extra) c.appendChild(extra);
      if (sub) c.appendChild(rkEl("div", "rk-sub", sub));
      grid.appendChild(c);
    };
    cell("Output", e.gen_tps != null ? e.gen_tps.toFixed(1) + " tok/s" : "—",
      "prompt " + (e.prompt_tps != null ? fmtCount(e.prompt_tps) + " tok/s" : "—"), rkSpark(hist.gen_tps, null, null, 10));
    cell("Requests", (e.running || 0) + " running", (e.waiting || 0) + " waiting" + (e.e2e_avg != null ? " · " + e.e2e_avg.toFixed(1) + " s each" : ""));
    const kv = rkEl("div", "rk-stack");
    const kb = rkEl("b", "kv");
    kb.style.width = Math.min(100, e.kv_pct || 0) + "%";
    kv.appendChild(kb);
    cell("KV cache", fmtPct(e.kv_pct), e.kv_tokens ? "of " + fmtCount(e.kv_tokens) + " tokens" : "", kv);
    cell("First token", e.ttft_p50 != null ? e.ttft_p50.toFixed(2) + " s" : "—",
      e.ttft_p95 != null ? "p95 " + e.ttft_p95.toFixed(2) + " s, last minute" : "no requests in the last minute");
    // one decode step can emit several tokens (speculative decoding: MTP,
    // EAGLE), so the step's latency is not a per-token latency
    const tps = e.tokens_per_step;
    cell("Decode step", e.itl_ms != null ? Math.round(e.itl_ms) + " ms" : "—",
      tps ? tps.toFixed(1) + " tokens a step" + (e.spec_accept_pct != null ? " · " + Math.round(e.spec_accept_pct) + "% of drafts kept" : "") + (e.spec_window === "start" ? " (since start)" : "")
        : e.itl_ms != null ? "one token a step" : "");
    const hit = e.prefix_hit_pct != null ? e.prefix_hit_pct : (e.prefix_queries ? (100 * (e.prefix_hits || 0)) / e.prefix_queries : null);
    cell("Prefix cache", fmtPct(hit), e.prefix_hit_pct != null ? "hits, last minute" : e.prefix_queries ? "hits since start" : "");
    cell("Served", fmtCount(e.requests_ok) + " requests",
      (e.preemptions ? fmtCount(e.preemptions) + " preempted · " : "") + fmtCount(e.gen_total) + " tokens out");
    row.appendChild(grid);
    return row;
  }

  function rackUnit(n) {
    const sys = n.system || {};
    const gpus = n.gpus || [];
    const hist = n.history || {};
    const down = n.ok === false;
    const age = n.sampled_at ? Date.now() / 1000 - n.sampled_at : 0;
    const u = rkEl("article", "rk-unit" + (down ? " down" : ""));

    // the faceplate: LED, name, role, what the box is, where the numbers come from
    const face = rkEl("div", "rk-face");
    face.appendChild(rkEl("span", "rk-led" + (down ? " err" : age > 20 ? " warn" : "")));
    const id = rkEl("div", "rk-id");
    const l1 = rkEl("div", "rk-line");
    l1.appendChild(rkEl("span", "rk-name", n.name || "?"));
    if (n.role) l1.appendChild(rkEl("span", "rk-role", n.role));
    const bad = gpus.flatMap((g) => g.throttle || []).filter((r) => BAD_THROTTLE.includes(r));
    if (bad.length) l1.appendChild(rkEl("span", "rk-role bad", "throttled: " + [...new Set(bad)].join(", ")));
    id.appendChild(l1);
    const gname = gpus.length ? gpus[0].name.replace(/^NVIDIA (GeForce )?/, "") + (gpus.length > 1 ? " ×" + gpus.length : "") : null;
    const spec = [sys.product, gname, sys.cpu_model,
      n.mem && n.mem.total ? fmtGiB(n.mem.total) + (sys.unified_memory ? " unified" : " RAM") : null].filter(Boolean).join(" · ");
    id.appendChild(rkEl("div", "rk-spec", down ? (n.error || "not answering") : spec));
    face.appendChild(id);
    face.appendChild(rkEl("div", "rk-vents"));
    const meta = rkEl("div", "rk-meta");
    meta.appendChild(rkEl("span", null, [sys.hostname && sys.hostname !== n.name ? sys.hostname : null, sys.os, sys.uptime_s ? "up " + fmtUp(sys.uptime_s) : null].filter(Boolean).join(" · ")));
    meta.appendChild(rkEl("span", "rk-src", [n.monitor ? "via " + n.monitor : null, n.latency_ms != null ? n.latency_ms + " ms" : null,
      age > 20 ? Math.round(age) + " s old" : null].filter(Boolean).join(" · ")));
    face.appendChild(meta);
    u.appendChild(face);
    if (down) return u;

    const body = rkEl("div", "rk-body");
    // GPU
    {
      const util = avg(gpus.map((g) => g.util).filter((v) => v != null));
      const g = gpus[0] || {};
      const m = rkMeter("GPU", gpus.length ? fmtPct(util) : "—");
      m.appendChild(rkSpark(hist.gpu, 100));
      const sub = [];
      if (g.sm_clock != null) sub.push(g.sm_clock + (g.sm_clock_max ? " / " + g.sm_clock_max : "") + " MHz");
      if (g.pstate) sub.push(g.pstate);
      if (g.mem_total) sub.push("VRAM " + fmtGiB(g.mem_used) + " / " + fmtGiB(g.mem_total));
      m.appendChild(rkEl("div", "rk-sub", gpus.length ? sub.join(" · ") : (n.gpu_error || "no GPU on this node")));
      body.appendChild(m);
    }
    // memory: on unified memory, what the GPU processes hold is part of this bar
    {
      const mem = n.mem || {};
      const m = rkMeter(sys.unified_memory ? "Unified memory" : "Memory", mem.total ? fmtGiB(mem.used) + " / " + fmtGiB(mem.total) : "—");
      const bar = rkEl("div", "rk-stack");
      if (mem.total) {
        const gp = Math.min(mem.gpu_procs || 0, mem.used || 0);
        const seg = (cls, v, title) => { const b = rkEl("b", cls); b.style.width = ((100 * v) / mem.total).toFixed(2) + "%"; b.title = title; bar.appendChild(b); };
        if (gp) seg("gpu", gp, "GPU processes " + fmtGiB(gp));
        seg("used", Math.max(0, (mem.used || 0) - gp), "everything else in use");
      }
      m.appendChild(bar);
      m.appendChild(rkSpark(hist.mem, mem.total ? mem.total / 1e9 : null, "mem"));
      const sub = [];
      if (mem.gpu_procs) sub.push("GPU processes " + fmtGiB(mem.gpu_procs));
      if (mem.available != null) sub.push(fmtGiB(mem.available) + " free");
      if (mem.swap_used) sub.push("swap " + fmtGiB(mem.swap_used));
      m.appendChild(rkEl("div", "rk-sub", sub.join(" · ")));
      body.appendChild(m);
    }
    // CPU: every core as its own bar
    {
      const c = n.cpu || {};
      const m = rkMeter("CPU" + (sys.cores ? " · " + sys.cores + " cores" : ""), fmtPct(c.pct));
      const cores = c.cores_pct || [];
      if (cores.length) {
        const strip = rkEl("div", "rk-cores");
        strip.style.gridTemplateColumns = "repeat(" + cores.length + ",1fr)";
        cores.forEach((v, i) => { const b = rkEl("i"); b.style.height = Math.max(5, v || 0) + "%"; b.title = "core " + i + ": " + fmtPct(v); strip.appendChild(b); });
        m.appendChild(strip);
      } else {
        m.appendChild(rkSpark(hist.cpu, 100));
      }
      m.appendChild(rkEl("div", "rk-sub", c.load ? "load " + c.load.map((x) => x.toFixed(2)).join(" · ") : ""));
      body.appendChild(m);
    }
    // power and heat
    {
      const watts = gpus.map((g) => g.power_w).filter((v) => v != null);
      const m = rkMeter("Power · heat", watts.length ? Math.round(watts.reduce((a, b) => a + b, 0)) + " W" : "—");
      m.appendChild(rkSpark(hist.power, null, "warm", 60));
      const temps = rkEl("div", "rk-temps");
      const t = n.temps || {};
      for (const [k, label] of [["gpu", "GPU"], ["soc", "SoC"], ["cpu", "CPU"], ["nvme", "NVMe"], ["nic", "NIC"]]) {
        if (t[k] == null) continue;
        const s = rkEl("span", t[k] >= 90 ? "hot" : t[k] >= 80 ? "warm" : "");
        s.appendChild(rkEl("b", null, label));
        s.appendChild(document.createTextNode(" " + Math.round(t[k]) + "°C"));
        temps.appendChild(s);
      }
      m.appendChild(temps);
      body.appendChild(m);
    }
    u.appendChild(body);

    for (const e of n.engines || []) u.appendChild(rkEngine(e, hist));
    if (n.engineNote) u.appendChild(rkEl("div", "rk-row rk-note", n.engineNote));

    // links and disk
    const links = (n.net || []).filter((x) => x.up !== false);
    const disks = n.disks || [];
    if (links.length || disks.length) {
      const row = rkEl("div", "rk-row");
      for (const x of links) {
        const c = rkEl("span", "rk-chip " + x.kind);
        c.title = x.iface + (x.ip ? "  " + x.ip : "");
        c.appendChild(rkEl("b", null, x.kind));
        const speed = x.speed_mbps ? (x.speed_mbps >= 1000 ? x.speed_mbps / 1000 + "G" : x.speed_mbps + "M") + " " : "";
        c.appendChild(document.createTextNode(" " + speed + "↓ " + fmtRate(x.rx_bps) + "  ↑ " + fmtRate(x.tx_bps)));
        row.appendChild(c);
      }
      for (const d of disks) {
        const c = rkEl("span", "rk-chip disk");
        c.appendChild(rkEl("b", null, "disk " + d.mount));
        c.appendChild(document.createTextNode(" " + (d.used / 1e12).toFixed(1) + " / " + (d.total / 1e12).toFixed(1) + " TB "));
        const bar = rkEl("span", "rk-mini");
        const fill = rkEl("i");
        fill.style.width = ((100 * d.used) / d.total).toFixed(1) + "%";
        bar.appendChild(fill);
        c.appendChild(bar);
        row.appendChild(c);
      }
      u.appendChild(row);
    }

    // containers, folded; the ones holding GPU memory are marked
    const ctrs = n.containers || [];
    if (ctrs.length || n.containers_error) {
      const det = rkEl("details", "rk-ctrs");
      const running = ctrs.filter((c) => c.state === "running");
      const gpuHolders = [...new Set(gpus.flatMap((g) => (g.procs || []).map((p) => p.container)).filter(Boolean))];
      det.appendChild(rkEl("summary", null, n.containers_error ? "containers: " + n.containers_error
        : running.length + " containers running" + (ctrs.length > running.length ? " · " + (ctrs.length - running.length) + " stopped" : "")
          + (gpuHolders.length ? " · on the GPU: " + gpuHolders.join(", ") : "")));
      if (ctrs.length) {
        const tbl = rkEl("div", "rk-table");
        for (const c of ctrs) {
          const r = rkEl("div", "rk-tr" + (c.state === "running" ? "" : " off"));
          r.appendChild(rkEl("span", "d"));
          r.appendChild(rkEl("span", "nm", c.name + (gpuHolders.includes(c.name) ? "  ◆ GPU" : "")));
          r.appendChild(rkEl("span", "im", c.image || ""));
          r.appendChild(rkEl("span", "st", c.status || c.state || ""));
          r.appendChild(rkEl("span", "num", c.cpu_cores != null ? c.cpu_cores.toFixed(2) + " cores" : ""));
          r.appendChild(rkEl("span", "num", c.mem != null ? fmtGiB(c.mem) : ""));
          tbl.appendChild(r);
        }
        det.appendChild(tbl);
      }
      det.open = !!state.rkOpen[n.name];
      det.addEventListener("toggle", () => { state.rkOpen[n.name] = det.open; });
      u.appendChild(det);
    }
    return u;
  }

  // The agents worker's GPU and model, from the agents poll, in the shape of
  // a monitor node so it draws as one more unit.
  function workerUnit() {
    const fm = state.fastModel, w = state.workerStats || {};
    if (!fm || !(fm.gpu || fm.up)) return null;
    const g = fm.gpu;
    return {
      name: (fm.label || "agent worker").split(" on ").slice(-1)[0],
      role: "agents", ok: true, monitor: "the agents poll (ssh)",
      system: { hostname: w.host || null },
      gpus: g ? [{ name: g.name, util: g.util, temp: g.temp, mem_used: g.mem_used_mb * 1048576, mem_total: g.mem_total_mb * 1048576, procs: [] }] : [],
      mem: w.mem_total_gb ? { total: w.mem_total_gb * GiB, used: w.mem_used_gb * GiB } : null,
      cpu: w.load1 != null ? { load: [w.load1] } : null,
      temps: g ? { gpu: g.temp } : {},
      engines: fm.up ? [{ kind: "vllm", models: fm.model ? [fm.model] : [], ok: true, running: fm.running, waiting: fm.waiting,
        kv_pct: fm.kv_pct, gen_tps: fm.gen_tps, prompt_tps: fm.prompt_tps, requests_ok: fm.requests_total, gen_total: fm.gen_total,
        prefix_hits: fm.prefix_hits, prefix_queries: fm.prefix_queries }] : [],
      history: { gpu: state.hist.wgpu, gen_tps: state.hist.wgen },
      engineNote: fm.up ? null : "model server not reachable from the worker" + (fm.error ? ": " + fm.error : ""),
    };
  }

  function rkSummary(nodes) {
    const box = $("cluster-summary");
    box.textContent = "";
    box.hidden = !nodes.length;
    if (!nodes.length) return;
    const up = nodes.filter((n) => n.ok !== false);
    const gpus = up.flatMap((n) => n.gpus || []);
    const util = avg(gpus.map((g) => g.util).filter((v) => v != null));
    const memT = up.reduce((a, n) => a + ((n.mem || {}).total || 0), 0);
    const memU = up.reduce((a, n) => a + ((n.mem || {}).used || 0), 0);
    const watts = gpus.map((g) => g.power_w).filter((v) => v != null);
    const engines = up.flatMap((n) => n.engines || []).filter((e) => e.ok !== false);
    const tps = engines.map((e) => e.gen_tps).filter((v) => v != null);
    const fabric = up.flatMap((n) => n.net || []).filter((x) => x.kind === "fabric");
    const cell = (label, v, s) => {
      const c = rkEl("div");
      c.appendChild(rkEl("span", "rk-k", label));
      c.appendChild(rkEl("span", "v", v));
      c.appendChild(rkEl("span", "s", s));
      box.appendChild(c);
    };
    cell("Nodes", up.length + " / " + nodes.length, up.length === nodes.length ? "all reporting" : nodes.length - up.length + " not answering");
    cell("GPU", fmtPct(util), gpus.length + " GPU" + (gpus.length === 1 ? "" : "s") + ", average");
    cell("Memory", memT ? Math.round(memU / GiB) + "/" + Math.round(memT / GiB) + " GiB" : "—", memT ? fmtPct((100 * memU) / memT) + " in use" : "");
    cell("Power", watts.length ? Math.round(watts.reduce((a, b) => a + b, 0)) + " W" : "—", "GPUs, now");
    cell("Output", tps.length ? tps.reduce((a, b) => a + b, 0).toFixed(1) + " tok/s" : "—",
      engines.length ? engines.length + " engine" + (engines.length === 1 ? "" : "s") + " · " + engines.reduce((a, e) => a + (e.running || 0), 0) + " running" : "no engine");
    if (fabric.length) cell("Fabric", fmtRate(fabric.reduce((a, x) => a + (x.rx_bps || 0) + (x.tx_bps || 0), 0) / 2), "between nodes");
  }

  function renderClusterSide(d) {
    const side = $("side-nodes");
    side.textContent = "";
    const nodes = ((d && d.nodes) || []).slice();
    const w = workerUnit();
    if (w) nodes.push(w);
    let healthy = 0;
    for (const n of nodes) {
      const util = avg((n.gpus || []).map((g) => g.util).filter((v) => v != null));
      if (n.ok !== false) healthy++;
      const mini = rkEl("div", "node-mini");
      const row = rkEl("div", "row");
      const nm = rkEl("span", "mono", n.name);
      nm.style.color = "var(--muted)";
      row.appendChild(nm);
      row.appendChild(rkEl("b", "mono", n.ok === false ? "down" : util != null ? "GPU " + Math.round(util) + "%" : "—"));
      mini.appendChild(row);
      const mem = n.mem || {};
      mini.title = n.ok === false ? n.name + " is not answering"
        : n.name + ": GPU " + (util != null ? Math.round(util) + "% busy" : "use unknown")
          + (mem.total ? " · memory " + Math.round((mem.used || 0) / GiB) + " of " + Math.round(mem.total / GiB) + " GiB" : "");
      const bar = rkEl("div", "bar");
      const f = rkEl("div");
      f.style.width = (util || 0) + "%";
      bar.appendChild(f);
      mini.appendChild(bar);
      side.appendChild(mini);
    }
    const hEl = $("side-health");
    if (!d || !d.configured) hEl.innerHTML = '<span class="dot" style="background:var(--faint);animation:none"></span>no monitor';
    else if (healthy === nodes.length && healthy) hEl.innerHTML = '<span class="dot"></span>healthy';
    else hEl.innerHTML = '<span class="dot err"></span>' + healthy + "/" + nodes.length;
  }
  $("side-nodes").onclick = () => go("cluster");

  function renderCluster(d) {
    const nodes = (d && d.nodes) || [];
    const mons = (d && d.monitors) || [];
    const configured = d ? d.configured : 0;
    $("cluster-sub").textContent = configured
      ? nodes.length + " node" + (nodes.length === 1 ? "" : "s") + " · " + mons.map((m) => m.cluster && m.cluster !== m.name ? m.name + " (" + m.cluster + ")" : m.name).join(", ")
      : "every node, GPU, engine and container, from one rack monitor";
    const failing = mons.filter((m) => !m.ok);
    $("cluster-poll").innerHTML = !configured ? '<span class="dot" style="background:var(--faint);animation:none"></span>no monitor'
      : failing.length ? '<span class="dot err"></span>' + failing.length + " monitor" + (failing.length === 1 ? "" : "s") + " failing"
      : '<span class="dot"></span>live · 5 s';
    const note = $("cluster-note");
    note.textContent = "";
    for (const m of failing) {
      const e = rkEl("div", "rk-alert");
      e.appendChild(rkEl("b", null, m.name));
      e.appendChild(document.createTextNode(" (" + m.url + "): " + (m.error || "not answering")));
      note.appendChild(e);
    }
    const all = nodes.slice();
    const w = workerUnit();
    if (w) all.push(w);
    rkSummary(all);
    const units = $("node-cards");
    units.textContent = "";
    for (const n of all) units.appendChild(rackUnit(n));
    if (!configured && !state.monPanelShown) { state.monPanelShown = true; renderMonitorsPanel(true); }
  }

  // ---- monitors: add, find, toggle, remove ----
  async function monPost(payload) {
    const r = await fetch("/api/monitors", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    let d = {};
    try { d = await r.json(); } catch (e) {}
    return Object.assign({ status: r.status }, d);
  }

  async function renderMonitorsPanel(open) {
    const box = $("cluster-monitors");
    if (open === false) { box.hidden = true; return; }
    box.hidden = false;
    let list = [];
    try { list = (await (await fetch("/api/monitors")).json()).monitors || []; } catch (e) {}
    box.textContent = "";
    const card = rkEl("div", "card rk-mons");
    const head = rkEl("div", "skill-head");
    const title = rkEl("div", "skill-id");
    title.appendChild(rkEl("b", null, "Monitors"));
    title.appendChild(rkEl("span", "src mono", list.length ? list.length + " configured" : "none yet"));
    head.appendChild(title);
    const close = rkEl("button", "ghost-btn", "close");
    close.type = "button";
    close.onclick = () => { box.hidden = true; };
    head.appendChild(close);
    card.appendChild(head);

    for (const m of list) {
      const row = rkEl("div", "rk-monrow");
      const st = m.status || {};
      row.appendChild(rkEl("span", "rk-led" + (!m.enabled ? " off" : st.ok ? "" : st.ok === false ? " err" : " warn")));
      const id = rkEl("div", "rk-monid");
      id.appendChild(rkEl("b", "mono", m.name));
      id.appendChild(rkEl("span", "mono", m.url + (m.has_token ? "" : " · no token")));
      id.appendChild(rkEl("span", "rk-sub", !m.enabled ? "disabled" : st.ok ? plural(st.nodes || 0, "node") + " · " + st.ms + " ms · rack-monitor " + (st.version || "") : st.error || "checking…"));
      row.appendChild(id);
      const act = async (payload) => { const r = await monPost(payload); if (r.error) showNotice(r.error); renderMonitorsPanel(true); pollCluster(true); };
      const tok = rkEl("button", "ghost-btn", "token");
      tok.type = "button";
      tok.onclick = () => {
        const f = rkEl("form", "rk-inline");
        const inp = rkEl("input");
        inp.type = "password"; inp.placeholder = "new token (rack monitor token)"; inp.autocomplete = "off";
        const ok = rkEl("button", "solid-btn", "save");
        f.append(inp, ok);
        f.onsubmit = (ev) => { ev.preventDefault(); act({ action: "update", name: m.name, token: inp.value.trim() }); };
        id.appendChild(f);
        inp.focus();
      };
      const tg = rkEl("button", "ghost-btn", m.enabled ? "disable" : "enable");
      tg.type = "button";
      tg.onclick = () => act({ action: "toggle", name: m.name });
      const rm = rkEl("button", "ghost-btn danger", "Remove");
      rm.type = "button";
      rm.onclick = async () => { if (await askConfirm("Remove monitor " + m.name + "? The rack keeps running; this app stops reading it.", { danger: true, okLabel: "Remove" })) act({ action: "remove", name: m.name }); };
      row.append(tok, tg, rm);
      card.appendChild(row);
    }

    // add
    const form = rkEl("form", "rk-add");
    const url = rkEl("input", "mono");
    url.placeholder = "http://192.0.2.10:9177";
    url.autocomplete = "off"; url.spellcheck = false;
    const tok = rkEl("input", "mono");
    tok.type = "password"; tok.placeholder = "token"; tok.autocomplete = "off";
    const name = rkEl("input");
    name.placeholder = "name (optional)";
    const add = rkEl("button", "solid-btn", "Connect");
    const find = rkEl("button", "ghost-btn", "Find on this network");
    find.type = "button";
    const lbl = (t, inp) => { const l = rkEl("label"); l.appendChild(rkEl("span", "rk-k", t)); l.appendChild(inp); return l; };
    form.append(lbl("Endpoint", url), lbl("Token", tok), lbl("Name", name));
    const btns = rkEl("div", "rk-btns");
    btns.append(add, find);
    form.appendChild(btns);
    const hint = rkEl("div", "hint");
    hint.innerHTML = "On the head node, <code>rack monitor up</code> starts a monitor on every node and prints the endpoint; <code>rack monitor token</code> prints the token. Pasting <code>http://rack:TOKEN@host:9177</code> into Endpoint fills both. Any other Linux box: <code>python3 rackmon.py serve</code> from dgx-spark-serve's <code>monitor/</code>.";
    const out = rkEl("div", "rk-out");
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      out.textContent = "checking " + (url.value.trim() || "…");
      add.disabled = true;
      const payload = { action: "add", url: url.value.trim(), token: tok.value.trim(), name: name.value.trim() };
      const r = await monPost(payload);
      add.disabled = false;
      if (r.ok) {
        // the units appearing below is the confirmation; the panel steps aside
        state.cfg.monitors = (r.monitors || []).length;
        tok.value = "";
        $("cluster-monitors").hidden = true;
        pollCluster(true);
        return;
      }
      out.textContent = "";
      out.appendChild(rkEl("span", "rk-bad", (r.stage === "auth" ? "Reached it, but " : "") + (r.error || "failed")));
      if (r.status === 422) {
        const force = rkEl("button", "ghost-btn", "save anyway");
        force.type = "button";
        force.onclick = async () => { const f = await monPost(Object.assign({}, payload, { force: true })); if (f.ok) { renderMonitorsPanel(true); pollCluster(true); } else { out.textContent = f.error || "failed"; } };
        out.appendChild(force);
      }
    };
    find.onclick = async () => {
      out.textContent = "asking this machine, known hosts and tailnet peers on :9177…";
      find.disabled = true;
      const r = await monPost({ action: "discover" });
      find.disabled = false;
      out.textContent = "";
      const found = r.found || [];
      if (!found.length) {
        out.textContent = "No monitor answered (" + (r.hosts_probed || 0) + " hosts, " + (r.ms || 0) + " ms). Run rack monitor up on the head node. On macOS, allow ByteBunker under System Settings › Privacy & Security › Local Network.";
        return;
      }
      for (const f of found) {
        const line = rkEl("div", "rk-found");
        line.appendChild(rkEl("b", "mono", f.name || f.host));
        line.appendChild(rkEl("span", "mono", f.url));
        line.appendChild(rkEl("span", "rk-sub", (f.cluster ? f.cluster + " · " : "") + (f.role || "") + (f.peers ? " · covers " + (f.peers + 1) + " nodes" : "")));
        if (f.configured) line.appendChild(rkEl("span", "rk-sub", "already added"));
        else {
          const use = rkEl("button", "ghost-btn", "use");
          use.type = "button";
          use.onclick = () => { url.value = f.url; if (!name.value) name.value = f.cluster || ""; tok.focus(); };
          line.appendChild(use);
        }
        out.appendChild(line);
      }
    };
    card.append(form, hint, out);
    box.appendChild(card);
    if (!list.length) url.focus();
  }
  $("cluster-monitors-btn").onclick = () => renderMonitorsPanel($("cluster-monitors").hidden);

  let agentsObsTick = 0, clusterBusy = false;
  async function pollCluster(force) {
    if (!force && document.hidden) return;
    const onScreen = state.screen === "cluster";
    const hasMonitors = !!((state.cfg && state.cfg.monitors) || 0);
    const agentsOn = !!((state.cfg && state.cfg.agents && state.cfg.agents.enabled) || (state.agents && state.agents.enabled));
    if (!force && !onScreen && !hasMonitors && !agentsOn) return;
    if (clusterBusy && !force) return;
    clusterBusy = true;
    try {
      if ((force && agentsOn) || (agentsOn && (agentsObsTick++ % 2) === 0)) pollAgentsObs();      // every 10 s alongside when enabled
      let d = null;
      try { d = await (await fetch("/api/cluster?history=" + (onScreen ? 150 : 0))).json(); } catch (e) { d = null; }
      if (d && !onScreen && state.cluster && state.cluster.nodes) {
        // keep the last full history for when the screen opens again
        for (const n of d.nodes || []) { const old = state.cluster.nodes.find((x) => x.name === n.name); if (old && old.history) n.history = old.history; }
      }
      state.cluster = d;
      renderClusterSide(d);
      if (onScreen) renderCluster(d);
    } finally {
      clusterBusy = false;
    }
  }

  async function pollAgentsObs() {
    const box = $("agents-obs");
    if (!box) return;
    let d = {};
    try { d = await (await fetch("/api/agents/stats")).json(); } catch (e) { d = { ok: false, error: e.message }; }
    state.fastModel = d.fast_model || null;
    state.workerStats = d.ok ? d : null;
    const fm = state.fastModel;
    if (fm && fm.gpu) { (state.hist.wgpu = state.hist.wgpu || []).push(fm.gpu.util); state.hist.wgpu = state.hist.wgpu.slice(-150); }
    if (fm && fm.up) { (state.hist.wgen = state.hist.wgen || []).push(fm.gen_tps); state.hist.wgen = state.hist.wgen.slice(-150); }
    box.textContent = "";
    if (!d.enabled && !d.ok) { renderClusterSide(state.cluster); return; }
    const card = document.createElement("div");
    card.className = "card";
    const title = document.createElement("div");
    title.style.cssText = "display:flex;align-items:baseline;gap:10px";
    title.innerHTML = "<span class='mono' style='font-size:15px;font-weight:600'>agents</span><span class='spec' style='font-size:11.5px;color:var(--faint)'></span><div style='flex:1'></div><span class='pill'><span class='d'></span><span class='pt'></span></span>";
    title.querySelector(".spec").textContent = d.host ? (d.host + (d.isolated ? " · isolated worker" : " · NOT isolated")) : "";
    title.querySelector(".pt").textContent = d.ok ? ((d.containers || []).length ? "working" : "idle") : "unreachable";
    if (!d.ok) title.querySelector(".pill").style.opacity = ".6";
    card.appendChild(title);
    if (!d.ok) {
      const n = document.createElement("div"); n.className = "hint"; n.textContent = "Worker not reachable: " + (d.error || ""); card.appendChild(n);
      box.appendChild(card);
      renderClusterSide(state.cluster);
      return;
    }
    const day = d.day || {};
    const stat = (label, value, sub) => {
      const w = document.createElement("div");
      w.innerHTML = "<div style='font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--faint)'></div><div class='mono' style='font-size:20px;font-weight:600;line-height:1.2'></div><div style='font-size:11.5px;color:var(--muted)'></div>";
      w.children[0].textContent = label; w.children[1].textContent = value; w.children[2].textContent = sub || "";
      return w;
    };
    const grid = document.createElement("div");
    grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:14px";
    grid.appendChild(stat("containers", String((d.containers || []).length), (d.containers || []).slice(0, 4).join(", ") || "none running"));
    grid.appendChild(stat("masters", d.masters == null ? "—" : String(d.masters), d.masters ? "goal in progress" : "no goal running"));
    grid.appendChild(stat("live agents", String((d.live || []).length), (d.live || []).slice(0, 3).join(", ") || "—"));
    grid.appendChild(stat("spawns · 24h", String(day.n || 0), (day.ok || 0) + " ok · " + (day.unverified || 0) + " unverified · " + (day.failed || 0) + " failed"));
    grid.appendChild(stat("tokens · 24h", (day.tokens || 0) >= 1000 ? Math.round((day.tokens || 0) / 1000) + "k" : String(day.tokens || 0), Object.keys(day.roles || {}).length ? Object.entries(day.roles).map(([r, n]) => n + " " + r).join(", ").slice(0, 60) : ""));
    card.appendChild(grid);
    box.appendChild(card);
    renderClusterSide(state.cluster);
    if (state.screen === "cluster") renderCluster(state.cluster);
  }

  /* ---------------- usage ---------------- */
  /* ---------------- audit log ---------------- */
  const audit = { cat: "", open: null, timer: null };
  const AUDIT_CATS = [["", "All"], ["access", "Access"], ["settings", "Settings"], ["tools", "Tools"], ["serving", "Serving"],
                      ["agents", "Agents"], ["runs", "Runs"], ["data", "Data"]];
  const AUDIT_LABELS = {
    "command.outside_sandbox": "Command outside the sandbox", "session.delete": "Deleted a chat",
    "sessions.access": "Changed a chat's access", "sessions.rename": "Renamed a chat", "sessions.set_project": "Moved a chat to a project",
    "approval.allow": "Allowed a tool once", "approval.always": "Always allowed a tool", "approval.deny": "Refused a tool",
    "agents.run": "Started an agents goal", "agents.run.finished": "Agents goal ended", "agents.settings": "Changed agents settings",
    "agents.court": "Changed the court", "agents.wrapup": "Wrapped up a goal", "agents.plane_install": "Set up agents on a machine",
    "agents.slave.kill": "Stopped a helper", "run.cancel": "Stopped a run", "workflow.run": "Ran a workflow",
    "update.apply": "Installed an update", "export.training_data": "Exported training data", "audit.export": "Exported the audit log",
    "settings.enable_wsl": "Started WSL2 setup", "settings.finish_wsl": "Finished WSL2 setup", "settings.install_cli": "Installed the bb command",
    "terminal": "Opened a terminal", "settings": "Changed settings", "profiles": "Changed profiles",
    "gateways.add": "Added a gateway", "gateways.remove": "Removed a gateway", "gateways.discover": "Looked for engines",
    "monitors.add": "Added a monitor", "monitors.remove": "Removed a monitor", "monitors.discover": "Looked for monitors",
    "rack.up": "Started serving", "rack.down": "Stopped serving", "rack.up.finished": "Serving started",
    "rack.down.finished": "Serving stopped", "racks.pair": "Paired a machine", "racks.remove": "Removed a machine",
    "racks.install": "Installed dgx-serve", "racks.update": "Updated dgx-serve",
    "rack.install.finished": "dgx-serve install ended", "rack.update.finished": "dgx-serve update ended",
    "rack.pair.finished": "Pairing ended", "machine.deploy.finished": "Deploy ended", "machines.find": "Looked for machines",
    "mcp.add": "Added an MCP server", "mcp.remove": "Removed an MCP server", "mcp.toggle": "Turned an MCP server on or off",
    "mcp.catalog_add": "Added an MCP server from the catalog", "mcp.install.finished": "MCP server install ended",
    "skills.create": "Created a skill", "skills.delete": "Deleted a skill", "plugins.add": "Added a plugin", "plugins.remove": "Removed a plugin",
    "jobs.save": "Saved a job", "jobs.delete": "Deleted a job", "jobs.run_now": "Ran a job", "jobs.toggle": "Paused or resumed a job",
    "projects.save": "Saved a project", "projects.delete": "Deleted a project",
    "health.alert": "An alert fired", "health.resolved": "An alert cleared", "health.rules": "Changed the alert rules",
    "evals.run": "Started an eval", "evals.resume": "Went on with an eval", "evals.delete_run": "Deleted an eval's results",
    "evals.save_set": "Saved a test set", "evals.delete_set": "Deleted a test set", "evals.add_item": "Added a test",
    "evals.delete_item": "Removed a test",
    "agents.agent.create": "Made an agent", "agents.agent.save": "Changed an agent", "agents.agent.delete": "Deleted an agent",
    "agents.agent.enable": "Switched an agent on", "agents.agent.disable": "Switched an agent off",
    "agents.agent.remember": "Told an agent a fact", "agents.agent.forget": "Removed a fact from an agent",
    "agents.agent.tidy": "Tidied an agent's memory", "agents.agent.cancel_wake": "Dropped an ask",
    "agents.agent.new_thread": "Started an agent's thread over", "agents.agent.reset_home": "Emptied an agent's home",
    "agents.agent.card": "Corrected a model's card",
    "agent.run": "Agent run", "agent.action": "Agent action", "agent.ask": "Asked another agent", "agent.handoff": "Handed an ask to another agent",
    "agent.budget": "Held back by its budget", "agent.wake.dropped": "Dropped a wake", "agent.reply.blocked": "Held back an agent's reply",
    "agent.tool.blocked": "Blocked an agent's tool call", "agent.rack.switch.asked": "Agent asked to switch the rack",
    "agent.rack.switch": "Agent switched the rack", "agent.rules.always_allow": "Always allowed a tool for an agent",
    "agent.job.held": "Agent filed a job, switched off",
    "agent.memory.tidy": "Tidied an agent's memory", "agent.delete": "Deleted an agent", "agent.reset_home": "Emptied an agent's home",
    "channels.telegram_connect": "Connected a Telegram bot", "channels.telegram_disconnect": "Disconnected the Telegram bot",
    "channels.telegram_bind": "Bound a Telegram chat to an agent", "channels.telegram_unbind": "Unbound a Telegram chat",
    "channels.telegram_forget": "Forgot a waiting Telegram chat", "channels.mail_save": "Saved a mailbox",
    "channels.mail_remove": "Removed a mailbox", "channels.telegram.ignored": "Ignored a Telegram chat that is not bound",
    "channels.mail.ignored": "Ignored mail from a sender not on a list",
  };
  const AUDIT_DECISIONS = { allow: "allowed once", always: "always allowed", deny: "refused" };
  function auditWhat(e) {
    const d = e.detail || {};
    let label = AUDIT_LABELS[e.action] || e.action;
    if (e.action === "sessions.access" && d.access) label += " to " + d.access;
    if (e.action === "agent.run" && d.source) label += ", from " + d.source;
    if (e.action === "agent.action" && d.tool) label = "Agent action: " + d.tool + (d.decision ? ", " + (AUDIT_DECISIONS[d.decision] || d.decision) : "");
    if (e.action === "channels.telegram_bind" && d.agent) label = "Bound a Telegram chat to " + d.agent;
    return { label, cmd: e.action === "command.outside_sandbox" ? (d.command || "") + " · " + (d.how || "") : "" };
  }
  function auditRow(e) {
    const row = document.createElement("div"); row.className = "audit-row";
    const t = document.createElement("span"); t.className = "t mono"; t.textContent = new Date(e.ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const st = document.createElement("span"); st.className = "st" + (e.ok === true ? " ok" : e.ok === false ? " bad" : "");
    st.title = e.ok === true ? "worked" : e.ok === false ? "failed or refused" : "";
    const who = document.createElement("span"); who.className = "who mono"; who.textContent = e.actor === "app" ? "app" : e.actor;
    const cat = document.createElement("span"); cat.className = "cat"; cat.textContent = e.category;
    const what = document.createElement("span"); what.className = "what";
    const w = auditWhat(e);
    const b = document.createElement("span"); b.textContent = w.label; what.appendChild(b);
    if (w.cmd) { const c = document.createElement("span"); c.className = "tg mono cmd"; c.textContent = w.cmd; what.appendChild(c); }
    else if (e.target) { const g = document.createElement("span"); g.className = "tg mono"; g.textContent = e.target; what.appendChild(g); }
    if (e.detail && e.detail.error) { const x = document.createElement("span"); x.className = "tg"; x.style.color = "var(--err)"; x.textContent = e.detail.error; what.appendChild(x); }
    row.append(t, st, who, cat, what);
    row.onclick = (ev) => {
      if (ev.target.closest(".audit-detail")) return;
      const open = row.querySelector(".audit-detail");
      if (open) { open.remove(); audit.open = null; return; }
      const pre = document.createElement("div"); pre.className = "audit-detail mono";
      pre.textContent = JSON.stringify({ seq: e.seq, when: new Date(e.ts * 1000).toString(), who: e.actor, category: e.category, action: e.action,
        target: e.target, ok: e.ok, detail: e.detail, hash: e.hash }, null, 2);
      row.appendChild(pre); audit.open = e.seq;
    };
    if (audit.open === e.seq) row.onclick({ target: row });
    return row;
  }
  async function renderAudit(live, before) {
    const cats = $("audit-cats");
    if (!cats.childElementCount) {
      for (const [c, label] of AUDIT_CATS) {
        const b = document.createElement("button"); b.type = "button"; b.textContent = label; b.dataset.cat = c;
        b.onclick = () => { audit.cat = c; renderAudit(); };
        cats.appendChild(b);
      }
      $("audit-q").oninput = () => { clearTimeout(audit.timer); audit.timer = setTimeout(() => renderAudit(), 250); };
      $("audit-who").onchange = () => renderAudit();
      $("audit-export").onclick = async () => {
        const v = $("audit-verdict"); v.hidden = false; v.className = "hint audit-verdict";
        try {
          const r = await (await fetch("/api/audit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "export" }) })).json();
          if (r.error) throw new Error(r.error);
          v.classList.add("ok"); v.textContent = "Saved " + (r.entries === 1 ? "1 entry" : r.entries + " entries") + " to " + r.path;
        } catch (e) { v.classList.add("bad"); v.textContent = "Could not export: " + e.message; }
      };
      $("audit-verify").onclick = async () => {
        const v = $("audit-verdict"); v.hidden = false; v.className = "hint audit-verdict"; v.textContent = "Checking every line…";
        try {
          const r = await (await fetch("/api/audit/verify")).json();
          v.classList.add(r.ok ? "ok" : "bad");
          v.textContent = r.ok ? "✓ Intact: " + (r.entries === 1 ? "the 1 entry is" : "all " + r.entries + " entries are") + " as written, in order."
                               : "⚠ The log was changed: " + r.why + ". Entries before it are intact.";
        } catch (e) { v.classList.add("bad"); v.textContent = "Could not check: " + e.message; }
      };
    }
    cats.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.cat === audit.cat));
    const p = new URLSearchParams({ limit: "200" });
    if (audit.cat) p.set("category", audit.cat);
    const q = $("audit-q").value.trim(); if (q) p.set("q", q);
    const who = $("audit-who").value; if (who) p.set("who", who);
    if (before) p.set("before", before);
    let d = { entries: [], stats: {} };
    try { d = await (await fetch("/api/audit?" + p)).json(); } catch (e) { if (live) return; }
    const n = (d.stats && d.stats.entries) || 0;
    $("audit-sub").textContent = n === 1 ? "1 entry" : n + " entries";
    const list = $("audit-list");
    if (!before) list.textContent = "";
    else { const m = list.querySelector(".audit-more"); if (m) m.remove(); }
    if (!d.entries.length && !before) {
      const h = document.createElement("div"); h.className = "hint";
      h.textContent = q || audit.cat || who ? "Nothing matches." : "Nothing yet. Changes you make in ByteBunker (settings, access, tools, machines, agents, deletions) are written here as they happen, with who made them.";
      list.appendChild(h); return;
    }
    let day = before ? list.dataset.lastDay : "";
    for (const e of d.entries) {
      const dd = new Date(e.ts * 1000).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
      if (dd !== day) { const h = document.createElement("div"); h.className = "audit-day"; h.textContent = dd; list.appendChild(h); day = dd; }
      list.appendChild(auditRow(e));
    }
    list.dataset.lastDay = day;
    if (d.entries.length >= 200) {
      const more = document.createElement("button"); more.type = "button"; more.className = "ghost-btn audit-more"; more.textContent = "Older entries";
      more.onclick = () => renderAudit(false, d.entries[d.entries.length - 1].seq);
      list.appendChild(more);
    }
  }

  /* ---------------- health ---------------- */
  // What the Cluster screen shows now, as it was: an hour to a month of every engine and machine, and the alerts.
  const health = { window: 3600, seq: 0, rulesOpen: false };
  const HEALTH_WINDOWS = [[3600, "1 hour"], [86400, "24 hours"], [604800, "7 days"], [2592000, "30 days"]];
  // each rule: its name, the number you set, and the sentence around that number (from the rule as it stands)
  const HEALTH_RULES = [
    ["engine_down", "minutes", () => ["A machine that serves a model has no engine that answers, for", "minutes"]],
    ["node_down", "minutes", () => ["A machine, or its monitor, stops answering, for", "minutes"]],
    ["waiting", "minutes", () => ["Requests wait in an engine's queue, for", "minutes"]],
    ["kv_full", "pct", (r) => ["An engine's context memory stays at", "% full or more, for " + plural(r.minutes, "minute")]],
    ["disk_high", "pct", () => ["A disk is", "% full or more"]],
    ["errors", "count", (r) => ["At least", "model calls from this app fail within " + plural(r.minutes, "minute") + ", and they are " + r.pct + "% of the calls or more"]],
  ];
  // the numbers beside a chart come from every sample (the server's stats), not from the chart's points
  const healthStat = (item, k, which) => { const s = (item.stats || {})[k]; return s && typeof s[which] === "number" ? s[which] : null; };
  // A chart over a window. Unlike the Cluster screen's, a time with no sample is a break in the line: the app was
  // closed or the monitor away, and a stroke across it would say something was measured there.
  function healthSpark(values, max, cls, floor) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 100 32");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "rk-spark" + (cls ? " " + cls : ""));
    const vals = (values || []).map((v) => (v == null || typeof v !== "number" || isNaN(v) ? null : v));
    const real = vals.filter((v) => v != null);
    if (!real.length) { svg.classList.add("empty"); return svg; }
    const top = max != null && max > 0 ? max : Math.max(floor || 1e-9, Math.max(...real) * 1.25);
    const n = vals.length;
    const runs = [];
    let run = null;
    vals.forEach((v, i) => {
      if (v == null) { run = null; return; }
      if (!run) { run = []; runs.push(run); }
      run.push([(i * 100) / Math.max(1, n - 1), 31 - Math.max(0, Math.min(1, v / top)) * 29]);
    });
    let line = "", area = "";
    for (const r of runs) {
      if (r.length === 1) r.push([Math.min(100, r[0][0] + 100 / n), r[0][1]]);      // one sample alone: a dash, not nothing
      const d = r.map(([x, y], i) => (i ? "L" : "M") + x.toFixed(2) + " " + y.toFixed(2)).join(" ");
      line += d + " ";
      area += d + " L" + r[r.length - 1][0].toFixed(2) + " 32 L" + r[0][0].toFixed(2) + " 32 Z ";
    }
    const fill = document.createElementNS(NS, "path"); fill.setAttribute("d", area.trim()); fill.setAttribute("class", "fill");
    const path = document.createElementNS(NS, "path"); path.setAttribute("d", line.trim()); path.setAttribute("class", "line");
    path.setAttribute("vector-effect", "non-scaling-stroke");
    svg.dataset.runs = String(runs.length);
    svg.append(fill, path);
    return svg;
  }
  // the dot and firing count on Health in the sidebar: an alert that fires is seen from any screen
  async function healthBadge() {
    let n = 0;
    try { n = ((await (await fetch("/api/health/alerts")).json()).firing || []).length; } catch (e) { return; }
    const b = document.querySelector('[data-nav="health"]'); if (b) b.classList.toggle("alerting", n > 0);
    const hb = document.querySelector('[data-hub="cluster"]'); if (hb) hb.classList.toggle("alerting", n > 0);
    const c = $("health-n"); if (c) c.textContent = n ? String(n) : "";
    const hc = $("health-hub-n"); if (hc) hc.textContent = n ? String(n) : "";
  }
  function healthAlertRow(a, cls) {
    const row = evalEl("div", "health-alert");
    row.append(evalEl("span", "st " + cls), evalEl("span", "", a.text),
      evalEl("span", "when", cls === "" ? "since " + new Date(a.since * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) + ", " + relTime(a.since * 1000)
        : (a.state === "resolved" ? "cleared " : "fired ") + relTime(a.t * 1000) + (a.lasted != null ? ", lasted " + fmtTook(a.lasted * 1000) : "")));
    return row;
  }
  async function renderHealth(quiet) {
    const seq = ++health.seq;
    let d = null;
    try { const res = await fetch("/api/health?window=" + health.window); if (res.ok) d = await res.json(); } catch (e) {}
    if (seq !== health.seq) return;
    const box = $("health-box");
    if (!d) { if (!quiet) { box.textContent = ""; box.appendChild(evalEl("div", "hint", "Health could not be read from the app's server.")); } return; }
    if (quiet && box.querySelector("input:focus")) return;        // someone is setting a rule: do not redraw under them
    healthBadge();
    $("health-sub").textContent = d.last ? "last look " + new Date(d.last * 1000).toLocaleTimeString() : d.monitors ? "the first look is on its way" : "no monitor to look at";
    const keep = box.scrollTop;
    box.textContent = "";
    // ---- alerts
    const al = evalEl("div", "health-card"); al.id = "health-alerts";
    const firing = d.alerts.firing || [];
    al.appendChild(evalEl("b", "", firing.length ? plural(firing.length, "alert") + " now" : "All clear"));
    for (const a of firing) al.appendChild(healthAlertRow(a, ""));
    // (an alert that fires now is above: lately lists what cleared, and what fired before)
    const now = new Set(firing.map((a) => a.rule + "|" + a.target + "|" + a.since));
    const past = (d.alerts.recent || []).filter((a) => !(a.state === "firing" && now.has(a.rule + "|" + a.target + "|" + a.since))).slice(0, 12);
    if (past.length) {
      al.appendChild(evalEl("div", "rk-k", "Lately"));
      for (const a of past) al.appendChild(healthAlertRow(a, a.state === "resolved" ? "resolved" : "past"));
    } else if (!firing.length) al.appendChild(evalEl("div", "eval-note", "No alert has fired. The rules are below."));
    box.appendChild(al);
    // ---- the window
    const wbar = evalEl("div", "health-toolbar");
    const wlbl = evalEl("span", "toolbar-label", "Window");
    const tabs = evalEl("div", "seg-bar"); tabs.id = "health-windows";
    for (const [w, label] of HEALTH_WINDOWS) { const b = evalBtn(label, w === health.window ? "on" : "", () => { health.window = w; renderHealth(); }); b.dataset.window = w; tabs.appendChild(b); }
    const span = evalEl("span", "eval-note", "Each chart runs from " + new Date(d.from * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) + ", on the left, to now.");
    wbar.append(wlbl, tabs, span);
    box.appendChild(wbar);
    if (!d.monitors) {
      const e = evalEl("div", "empty-state");
      e.append(evalEl("b", "", "No rack monitor to read"), evalEl("span", "", "Health keeps what a rack monitor reports about each engine and machine. Add a monitor on Cluster, or deploy a model with dgx-serve, which runs one. Failing model calls are watched without one."));
      box.appendChild(e);
    } else if (!d.engines.length && !d.nodes.length) {
      box.appendChild(evalEl("div", "hint", d.last ? "Nothing was sampled in this time." : "The first sample is taken within a minute."));
    }
    const cell = (grid, label, big, sub, spark) => {
      const c = evalEl("div", "rk-cell");
      c.append(evalEl("div", "rk-k", label), evalEl("div", "rk-mid", big));
      if (spark) c.appendChild(spark);
      if (sub) c.appendChild(evalEl("div", "rk-sub", sub));
      grid.appendChild(c);
    };
    const num = (v, digits, unit) => v == null ? "—" : v.toFixed(digits) + (unit || "");
    const answered = (col) => { const v = (col || []).filter((x) => x != null); return v.length ? Math.round(100 * v.filter(Boolean).length / v.length) : null; };
    for (const e of d.engines) {
      const card = evalEl("div", "health-card"); card.dataset.id = e.id;
      const head = evalEl("div", "rk-ehead");
      const up = answered(e.ok);
      head.append(evalEl("span", "rk-model", (e.models || []).join(", ") || e.id), evalEl("span", "rk-emeta", e.id),
        evalEl("span", "rk-state " + (up === 100 ? "busy" : up == null ? "" : "err"), up == null ? "not seen" : up === 100 ? "answered every time" : "answered " + up + "% of the time"));
      card.appendChild(head);
      const grid = evalEl("div", "rk-egrid");
      const kvTop = healthStat(e, "kv", "max");
      cell(grid, "Speed", num(healthStat(e, "gen_tps", "mean"), 1, " tok/s"), "highest " + num(healthStat(e, "gen_tps", "max"), 1), healthSpark(e.gen_tps, null, null, 10));
      cell(grid, "Requests", num(healthStat(e, "running", "max"), 0, " at once"), "most waiting: " + num(healthStat(e, "waiting", "max"), 0), healthSpark(e.waiting, null, "warm", 1));
      cell(grid, "First token", num(healthStat(e, "ttft", "mean"), 2, " s"), "worst " + num(healthStat(e, "ttft95", "max"), 2, " s"), healthSpark(e.ttft95, null, "mem", 1));
      cell(grid, "Context memory", kvTop == null ? "—" : Math.round(kvTop) + "% at most", "usual " + num(healthStat(e, "kv", "mean"), 0, "%"), healthSpark(e.kv, 100, kvTop >= 95 ? "warm" : null));
      cell(grid, "Prefix cache", num(healthStat(e, "hit", "mean"), 0, "% hits"), "", healthSpark(e.hit, 100, "mem"));
      card.appendChild(grid);
      box.appendChild(card);
    }
    for (const n of d.nodes) {
      const card = evalEl("div", "health-card"); card.dataset.id = n.id;
      const head = evalEl("div", "rk-ehead");
      const up = answered(n.ok);
      head.append(evalEl("span", "rk-model", n.id), evalEl("span", "rk-emeta", "machine"),
        evalEl("span", "rk-state " + (up === 100 ? "busy" : up == null ? "" : "err"), up == null ? "not seen" : up === 100 ? "answered every time" : "answered " + up + "% of the time"));
      card.appendChild(head);
      const grid = evalEl("div", "rk-egrid");
      cell(grid, "GPU", num(healthStat(n, "gpu", "mean"), 0, "%"), "highest " + num(healthStat(n, "gpu", "max"), 0, "%"), healthSpark(n.gpu, 100));
      cell(grid, "Memory", num(healthStat(n, "mem", "mean"), 0, "%"), "highest " + num(healthStat(n, "mem", "max"), 0, "%"), healthSpark(n.mem, 100, "mem"));
      cell(grid, "Fullest disk", num(healthStat(n, "disk", "max"), 0, "%"), "", healthSpark(n.disk, 100, healthStat(n, "disk", "max") >= 90 ? "warm" : "mem"));
      card.appendChild(grid);
      box.appendChild(card);
    }
    // ---- the rules
    const rc = evalEl("div", "health-card"); rc.id = "health-rules";
    const rh = evalEl("div", "rk-ehead");
    rh.append(evalEl("b", "", "Alert rules"), evalEl("span", "rk-emeta", HEALTH_RULES.filter(([k]) => d.rules[k].on).length + " of " + HEALTH_RULES.length + " on"));
    const tg = evalBtn(health.rulesOpen ? "Close" : "Change", "ghost-btn", () => { health.rulesOpen = !health.rulesOpen; renderHealth(); }); tg.style.marginLeft = "auto"; tg.id = "health-rules-toggle";
    rh.appendChild(tg);
    rc.appendChild(rh);
    if (health.rulesOpen) {
      const inputs = {};
      for (const [k, field, words] of HEALTH_RULES) {
        const r = d.rules[k];
        const [before, after] = words(r);
        const row = evalEl("label", "health-rule" + (r.on ? "" : " off")); row.dataset.rule = k;
        const on = document.createElement("input"); on.type = "checkbox"; on.checked = !!r.on;
        const n = document.createElement("input"); n.type = "number"; n.min = "0"; n.value = r[field];
        row.append(on, evalEl("span", "", before), n, evalEl("span", "", after));
        inputs[k] = { on, n, field };
        rc.appendChild(row);
      }
      const foot = evalEl("div", "line"); foot.style.cssText = "display:flex;gap:10px;align-items:center";
      const msg = evalEl("span", "eval-note");
      foot.append(evalBtn("Save", "solid-btn", async () => {
        const rules = {};
        msg.className = "eval-note bad";
        for (const k of Object.keys(inputs)) {
          const raw = inputs[k].n.value.trim();
          // an emptied box is not a number: say so, and change nothing (it would otherwise be saved as the smallest allowed)
          if (!/^\d+$/.test(raw)) { msg.textContent = "Give every rule a whole number."; inputs[k].n.focus(); return; }
          rules[k] = { on: inputs[k].on.checked, [inputs[k].field]: Number(raw) };
        }
        try {
          const res = await fetch("/api/health", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "rules", rules }) });
          const out = await res.json();
          if (!res.ok) throw new Error(out.error || "HTTP " + res.status);
          health.rulesOpen = false; renderHealth();
        } catch (e) { msg.className = "eval-note bad"; msg.textContent = e.message; }
      }), msg);
      rc.appendChild(foot);
    }
    rc.appendChild(evalEl("div", "eval-note", "An alert shows here, puts a dot on Observe, and is written to the Audit log. To be told away from the app, give an agent a rack wake on Agents: it writes to you on Telegram or by mail when an engine or a machine goes down."));
    box.appendChild(rc);
    box.scrollTop = keep;
  }

  /* ---------------- evals ---------------- */
  // Test sets, runs and their results. A run is one model answering every test of a set; the server
  // keeps each scored answer as it lands, so this screen only reads.
  const evals = { tab: "runs", data: null, open: null, openSet: null, picked: null, set: "", limit: "", judge: "", profile: "",
                  only: "", against: "", watch: null, seq: 0, items: {} };
  const EVAL_SCORERS = [["judge", "A judge model reads the answer"], ["contains", "The answer must contain…"], ["exact", "The answer must be exactly…"],
                        ["number", "The answer must come to a number"], ["regex", "The answer must match a pattern"], ["json", "The answer must be JSON"]];
  const EVAL_HOW = { number: "the number it comes to", exact: "an exact answer", contains: "what it must contain", regex: "a pattern", json: "valid JSON",
                     python: "running the code in the sandbox", judge: "a judge model" };
  const EVAL_WHY = { correct: "passed", wrong: "wrong", no_answer: "gave no answer", failed: "its checks failed", timeout: "ran out of time", error: "not scored" };
  const evalPost = async (body) => {
    const res = await fetch("/api/evals", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || "HTTP " + res.status);
    return d;
  };
  // a share as a percentage: 199 of 200 is 99.5%, never 100%, and 1 of 300 is not 0%
  const evalPct = (x) => x == null ? "–" : (x < 1 && x >= 0.995) || (x > 0 && x < 0.005) ? (Math.floor(x * 1000) / 10).toFixed(1) + "%" : Math.round(x * 100) + "%";
  const evalEl = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const evalBtn = (label, cls, fn) => { const b = evalEl("button", cls, label); b.type = "button"; b.onclick = fn; return b; };
  function evalSelect(options, value, onchange) {
    const sel = evalEl("select", "text-input");
    for (const [v, label] of options) { const o = document.createElement("option"); o.value = v; o.textContent = label; sel.appendChild(o); }
    sel.value = options.some(([v]) => v === value) ? value : (options[0] || [""])[0];
    if (onchange) sel.onchange = () => onchange(sel.value);
    return sel;
  }
  const evalLive = (r) => r.state === "running" || r.state === "queued";
  // while a run is going, look again every two seconds; the event stream covers its start and its end
  function evalsWatch(on) {
    if (!on) { clearInterval(evals.watch); evals.watch = null; return; }
    if (!evals.watch) evals.watch = setInterval(() => { if (state.screen === "evals") renderEvals(true); else evalsWatch(false); }, 2000);
  }
  async function renderEvals(quiet) {
    const seq = ++evals.seq;
    let d = null;
    try { d = await (await fetch("/api/evals")).json(); } catch (e) {}
    if (seq !== evals.seq) return;
    if (!d || !d.sets) { if (!quiet) { $("evals-box").textContent = ""; $("evals-box").appendChild(evalEl("div", "hint", "Evals could not be read from the app's server.")); } return; }
    evals.data = d;
    const n = d.runs.length;
    $("evals-sub").textContent = plural(d.sets.length, "test set") + " · " + plural(n, "run");
    evalsWatch(d.runs.some(evalLive));
    const box = $("evals-box");
    if (quiet && box.childElementCount && evalsRefresh(d)) return;
    evals.sig = d.runs.map((r) => r.id + ":" + r.state).join(",") + "|" + d.sets.map((s) => s.id + ":" + s.n).join(",");
    const keep = box.scrollTop;
    box.textContent = "";
    const barHost = $("evals-bar"); barHost.textContent = "";
    const tabs = evalEl("div", "seg-bar"); tabs.id = "evals-tabs";
    for (const [k, label] of [["runs", "Runs"], ["sets", "Test sets"]]) {
      const b = evalBtn(label, k === evals.tab ? "on" : "", () => { evals.tab = k; renderEvals(); }); b.dataset.etab = k;
      tabs.appendChild(b);
    }
    barHost.appendChild(tabs);
    if ($("evals-header-new-set")) {
      $("evals-header-new-set").onclick = async () => {
        // a form for a new set that is already open stays as it is: a second press must not wipe it
        if (!(evals.tab === "sets" && evals.editSet === null && $("eval-set-name"))) { evals.tab = "sets"; evals.editSet = null; await renderEvals(); }
        const n = $("eval-set-name");
        if (n) { n.scrollIntoView({ block: "nearest" }); n.focus(); }
      };
    }
    if (evals.tab === "sets") evalsSets(box, d); else evalsRuns(box, d);
    box.scrollTop = keep;
  }
  function evalSetNote(set, d) {
    const how = (set.scorers || []).map((k) => EVAL_HOW[k] || k).join(", ");
    let note = plural(set.n, "test") + ", scored by " + how + ".";
    if (set.about) note = set.about + " " + (set.builtin ? "" : note);
    if (set.source && set.source.name) note += " From " + set.source.name + (set.source.license ? ", under the " + set.source.license + " licence" : "") + ".";
    return note;
  }
  function evalsRuns(box, d) {
    // ---- start a run
    const card = evalEl("div", "card"); card.id = "eval-new"; card.style.gap = "12px";
    card.appendChild(evalEl("b", "", "Run a test set"));
    const form = evalEl("div", "eval-form");
    const sets = d.sets.filter((s) => s.n > 0);
    if (!sets.some((s) => s.id === evals.set)) evals.set = (sets[0] || {}).id || "";
    const set = sets.find((s) => s.id === evals.set);
    const setSel = evalSelect(sets.map((s) => [s.id, s.name + " · " + plural(s.n, "test") + (s.builtin ? "" : " · yours")]), evals.set, (v) => { evals.set = v; renderEvals(); });
    setSel.id = "eval-set";
    form.append(evalEl("label", "", "Test set"), setSel);
    const note = evalEl("div", "eval-note", set ? evalSetNote(set, d) : "There is no test set with tests yet.");
    form.append(evalEl("span"), note);
    const needsCode = set && (set.scorers || []).includes("python");
    if (needsCode && (!d.sandbox.kind || !d.sandbox.python)) {
      form.append(evalEl("span"), evalEl("div", "eval-note bad", !d.sandbox.kind
        ? "Code from a model only runs in a sandbox, and this computer has none: these tests will not be scored here."
        : "These tests run Python, and no python3 was found on this computer: install Python 3, then run them."));
    }
    const models = evalEl("div", "eval-models"); models.id = "eval-models";
    if (!evals.picked) evals.picked = state.model ? { [state.model]: true } : {};
    for (const m of state.models || []) {
      const id = m.id || m;
      const b = evalBtn(id, evals.picked[id] ? "on" : "", () => { evals.picked[id] = !evals.picked[id]; b.classList.toggle("on", !!evals.picked[id]); });
      models.appendChild(b);
    }
    if (!(state.models || []).length) models.appendChild(evalEl("span", "eval-note", "No model is being served. Add one on Gateways or Deploy."));
    form.append(evalEl("label", "", "Models"), models);
    const many = evalSelect([["", "Every test"], ["10", "The first 10"], ["25", "The first 25"], ["50", "The first 50"], ["100", "The first 100"]], evals.limit, (v) => (evals.limit = v));
    many.id = "eval-limit";
    form.append(evalEl("label", "", "How many"), many);
    const prof = evalSelect([["", "Your default profile (" + d.default_profile + ")"]].concat((d.profiles || []).map((n) => [n, n])), evals.profile, (v) => (evals.profile = v));
    prof.id = "eval-profile";
    form.append(evalEl("label", "", "Asked with"), prof);
    const conc = evalSelect([["1", "1 at a time (sequential)"], ["2", "2 in parallel"], ["4", "4 in parallel"], ["8", "8 in parallel"]], String(evals.concurrency || "1"), (v) => (evals.concurrency = v));
    conc.id = "eval-concurrency";
    form.append(evalEl("label", "", "Concurrency"), conc);
    const temp = evalSelect([["", "Profile default"], ["0", "0.0 (deterministic)"], ["0.2", "0.2"], ["0.7", "0.7"], ["1.0", "1.0"]], evals.temperature == null ? "" : String(evals.temperature), (v) => (evals.temperature = v));
    temp.id = "eval-temperature";
    form.append(evalEl("label", "", "Temperature"), temp);
    const needsJudge = set && (set.scorers || []).includes("judge");
    if (needsJudge) {
      const judge = evalSelect([["", "Choose a judge…"]].concat((state.models || []).map((m) => [m.id || m, m.id || m])), evals.judge, (v) => (evals.judge = v));
      judge.id = "eval-judge";
      form.append(evalEl("label", "", "Judge"), judge);
      form.append(evalEl("span"), evalEl("div", "eval-note", "The judge reads each question, the answer and what a passing answer must do. Use your strongest model, and not the one being tested when you can."));
    }
    card.appendChild(form);
    const foot = evalEl("div", "eval-detail"); foot.style.cssText = "border:0;padding:0;flex-direction:row;align-items:center;gap:12px";
    const msg = evalEl("span", "eval-note"); msg.id = "eval-msg";
    const start = evalBtn("Start", "solid-btn", async () => {
      const picked = Object.keys(evals.picked).filter((k) => evals.picked[k]);
      msg.className = "eval-note bad";
      if (!set) { msg.textContent = "Choose a test set."; return; }
      if (!picked.length) { msg.textContent = "Choose at least one model."; return; }
      if (needsJudge && !evals.judge) { msg.textContent = "Choose a judge model."; return; }
      start.disabled = true;
      try {
        const r = await evalPost({
          action: "run",
          set: set.id,
          models: picked,
          limit: evals.limit ? Number(evals.limit) : 0,
          concurrency: evals.concurrency ? Number(evals.concurrency) : 1,
          temperature: evals.temperature !== undefined && evals.temperature !== "" ? Number(evals.temperature) : undefined,
          profile: evals.profile || undefined,
          judge: evals.judge || undefined,
        });
        evals.open = r.runs[0].id; evals.only = ""; evals.against = "";      // the new run, with every test: not the last one's filter
        renderEvals();
      } catch (e) { msg.textContent = e.message; start.disabled = false; }
    });
    start.id = "eval-start";
    foot.append(start, msg);
    card.appendChild(foot);
    box.appendChild(card);
    // ---- the runs
    if (!d.runs.length) {
      const empty = evalEl("div", "empty-state");
      empty.append(evalEl("b", "", "No runs yet"), evalEl("span", "", "Pick a test set and a model above. Each run is kept here with its score, so you can compare a new model, a new quant or a new profile with the last one."));
      box.appendChild(empty);
      return;
    }
    const list = evalEl("div", "cards-col"); list.id = "eval-runs"; list.style.maxWidth = "none"; list.style.gap = "8px";
    for (const r of d.runs) list.appendChild(evalRunRow(r, d));
    box.appendChild(list);
  }
  function evalRunHead(r) {
    const h = evalEl("div", "h");
    const live = evalLive(r);
    const st = evalEl("span", "st " + (r.state === "done" ? "done" : live ? "running" : r.state === "error" ? "error" : ""));
    st.title = { done: "finished", running: "running", queued: "waiting for another run to end", stopped: "stopped before the end", interrupted: "cut short when the app stopped", error: "the engine failed" }[r.state] || r.state;
    const name = evalEl("div", "name");
    name.append(evalEl("b", "", r.model), evalEl("small", "", r.set_name + (r.limit ? " · first " + r.limit : "") + (r.profile ? " · " + r.profile : "")
      + " · " + (r.finished ? relTime(r.finished * 1000) : "started " + relTime(r.started * 1000))));
    const score = evalEl("div", "score");
    score.appendChild(evalEl("b", "", evalPct(r.score)));
    if (r.interval) { const s = evalEl("small", "", Math.round(r.interval[0] * 100) + " to " + Math.round(r.interval[1] * 100)); s.title = "The range the true pass rate is in, 19 times in 20, given how many tests were scored"; score.appendChild(s); }
    const counts = evalEl("div", "counts");
    const done = r.done || 0, total = r.total || done;
    const scored = (r.passed || 0) + (r.failed || 0);
    counts.appendChild(evalEl("span", "", live || r.state !== "done"
      ? scored + " of " + total + " scored" + (r.state === "queued" ? " · waiting its turn" : r.state === "stopped" ? " · stopped" : r.state === "interrupted" ? " · cut short" : r.state === "error" ? " · the engine failed" : "")
      : (r.passed || 0) + " passed · " + (r.failed || 0) + " failed"));
    if (r.errors) { const ns = evalEl("span", "bad", r.errors + " not scored"); ns.title = "The engine failed, the judge gave no verdict, or the code could not be run here. They are not in the score."; counts.appendChild(ns); }
    if (live || r.state !== "done") { const bar = evalEl("div", "bar5"); const fill = evalEl("div", "accent"); fill.style.width = (total ? scored / total * 100 : 0) + "%"; bar.appendChild(fill); counts.appendChild(bar); }
    const acts = evalEl("div", "acts");
    if (live && r.run) acts.appendChild(evalBtn("Stop", "ghost-btn", async (ev) => { ev.stopPropagation(); await fetch("/api/runs/" + r.run + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {}); renderEvals(); }));
    const left = total - scored;
    if (!live && left > 0) acts.appendChild(evalBtn(r.state === "done" ? "Ask the " + left + " not scored again" : "Go on", "ghost-btn", async (ev) => {
      ev.stopPropagation();
      try { await evalPost({ action: "resume", id: r.id }); } catch (e) { showNotice(e.message); }
      renderEvals();
    }));
    h.append(st, name, score, counts, acts);
    h.onclick = () => { evals.open = evals.open === r.id ? null : r.id; evals.only = ""; evals.against = ""; renderEvals(); };
    return h;
  }
  function evalRunRow(r, d) {
    const row = evalEl("div", "eval-run"); row.dataset.id = r.id;
    row.appendChild(evalRunHead(r));
    if (evals.open === r.id) { const det = evalEl("div", "eval-detail"); row.appendChild(det); evalRunDetail(det, r, d); }
    return row;
  }
  // A look that only brings newer numbers changes the numbers and nothing else: an answer someone opened stays
  // open, a form someone is filling keeps what they typed. Returns false when the page has to be drawn again.
  function evalsRefresh(d) {
    const box = $("evals-box");
    const sig = d.runs.map((r) => r.id + ":" + r.state).join(",") + "|" + d.sets.map((s) => s.id + ":" + s.n).join(",");
    const same = sig === evals.sig;
    const busy = !!(box.querySelector(".eval-open, #eval-set-form") || box.querySelector("textarea:focus, input:focus, select:focus")
      || [...box.querySelectorAll("#eval-item-form textarea")].some((t) => t.value.trim()));
    if (!same && !busy) return false;
    for (const r of d.runs) {
      const row = box.querySelector('.eval-run[data-id="' + r.id + '"]');
      if (!row) continue;
      row.querySelector(".h").replaceWith(evalRunHead(r));
      const det = row.querySelector(".eval-detail");
      if (det && evalLive(r) && !det.querySelector(".eval-open")) evalRunDetail(det, r, d);     // its new answers, unless one is being read
    }
    if (same) evals.sig = sig;
    return true;
  }
  async function evalItems(setId) {
    if (!evals.items[setId]) {
      try { const v = await (await fetch("/api/evals/set?id=" + encodeURIComponent(setId))).json(); evals.items[setId] = { hash: v.set.hash, by: Object.fromEntries(v.items.map((i) => [i.id, i])) }; }
      catch (e) { return { hash: "", by: {} }; }
    }
    return evals.items[setId];
  }
  async function evalRunDetail(det, r, d) {
    let run = null, cmp = null;
    try { run = await (await fetch("/api/evals/run?id=" + r.id)).json(); } catch (e) {}
    if (!run || !run.run) { det.appendChild(evalEl("div", "hint", "This run's answers could not be read.")); return; }
    const set = await evalItems(r.set);
    if (evals.against) { try { cmp = await (await fetch("/api/evals/compare?a=" + r.id + "&b=" + evals.against)).json(); } catch (e) {} }
    if (evals.open !== r.id || !det.isConnected) return;
    det.textContent = "";
    const rr = run.run;
    const line = evalEl("div", "line");
    const bits = [];
    if (rr.judge) bits.push("judged by " + rr.judge);
    if (rr.tps) bits.push(rr.tps + " tokens a second");
    if (rr.tokens) bits.push(fmtK(rr.tokens) + " tokens out");
    if (rr.ms) bits.push("answers took " + fmtTook(rr.ms));
    bits.push(set.hash && set.hash !== rr.hash ? "the set has changed since this run" : "set version " + rr.hash);
    line.appendChild(evalEl("span", "", bits.join(" · ")));
    det.appendChild(line);
    if (rr.problem) det.appendChild(evalEl("div", "eval-note bad", rr.problem));
    // filters, and another run of the same set to hold it against
    const tools = evalEl("div", "line");
    const filt = evalEl("div", "filter-pills");
    for (const [k, label] of [["", "Every test"], ["failed", "Failed"], ["error", "Not scored"]].concat(cmp && !cmp.error ? [["changed", "Changed"]] : [])) {
      const b = evalBtn(label, evals.only === k ? "on" : "", () => { evals.only = k; renderEvals(); }); b.dataset.only = k;
      filt.appendChild(b);
    }
    tools.appendChild(filt);
    const others = d.runs.filter((x) => x.id !== r.id && x.set === r.set && (x.done || 0) > 0);
    if (others.length) {
      const sel = evalSelect([["", "Compare with…"]].concat(others.map((x) => [x.id, x.model + " · " + evalPct(x.score) + " · " + relTime((x.finished || x.started) * 1000)])), evals.against,
        (v) => { evals.against = v; evals.only = v ? "changed" : ""; renderEvals(); });
      sel.className = ""; sel.id = "eval-against";
      tools.appendChild(sel);
    }
    const grow = evalEl("span"); grow.style.flex = "1"; tools.appendChild(grow);
    if (!run.active) tools.appendChild(evalBtn("Delete", "ghost-btn danger", async () => {
      if (!(await askConfirm("Delete this run and its answers?", { danger: true, okLabel: "Delete" }))) return;
      try { await evalPost({ action: "delete_run", id: r.id }); evals.open = null; } catch (e) { showNotice(e.message); }
      renderEvals();
    }));
    det.appendChild(tools);
    const other = {};
    if (cmp && !cmp.error) {
      for (const x of cmp.rows) other[x.id] = x;
      det.appendChild(evalEl("div", "eval-note", (cmp.same_set ? "" : "These two ran different versions of the set. ")
        + "Of " + plural(cmp.both, "test") + " both answered: " + cmp.both_pass + " both passed, " + cmp.only_a + " only this run passed, "
        + cmp.only_b + " only the other passed, " + cmp.both_fail + " both failed."));
    }
    const rows = run.results.filter((x) => evals.only === "failed" ? x.ok === false : evals.only === "error" ? x.ok == null
      : evals.only === "changed" ? (other[x.id] && typeof other[x.id].b === "boolean" && typeof x.ok === "boolean" && other[x.id].b !== x.ok) : true);
    if (!rows.length) det.appendChild(evalEl("div", "hint", run.results.length ? "No test fits that." : run.active ? "The first answer is on its way." : "No answer was scored."));
    const list = evalEl("div"); list.className = "eval-items";
    for (const x of rows) {
      const it = evalEl("div", "eval-item"); it.dataset.id = x.id;
      const st = evalEl("span", "st " + (x.ok === true ? "ok" : x.ok === false ? "bad" : "none")); st.title = x.ok === true ? "passed" : x.ok === false ? "failed" : "not scored";
      const o = other[x.id];
      const st2 = evalEl("span", "st " + (!o || o.b == null ? "none" : o.b ? "ok" : "bad")); st2.title = "the other run"; if (!cmp || cmp.error) st2.style.visibility = "hidden";
      const what = evalEl("span", "what");
      what.appendChild(evalEl("span", "", (EVAL_WHY[x.why] || x.why) + (x.note ? ": " + x.note : "")));
      const q = (set.by[x.id] || {}).prompt; if (q) what.appendChild(evalEl("span", "tg", q.replace(/\s+/g, " ").slice(0, 160)));
      it.append(st, st2, evalEl("span", "id mono", x.id), what);
      it.onclick = (ev) => {
        if (ev.target.closest(".eval-open")) return;
        const open = it.querySelector(".eval-open");
        if (open) { open.remove(); return; }
        const o2 = evalEl("div", "eval-open");
        const t = set.by[x.id] || {};
        if (t.prompt) o2.appendChild(traceMsg("question", t.prompt + (t.history ? "\n\n(asked after " + plural(t.history, "earlier message") + " of the chat it came from)" : "")));
        if (t.expect != null) o2.appendChild(traceMsg("expected", typeof t.expect === "string" ? t.expect : JSON.stringify(t.expect), { mono: true }));
        if (t.reference) o2.appendChild(traceMsg("a good answer", t.reference));
        o2.appendChild(traceMsg("answer", x.answer || "", { open: true }));
        const acts = evalEl("div", "line");
        if (x.session) acts.appendChild(evalBtn("Open in Traces", "ghost-btn", () => openTracesFor(x.session, "one test of an eval")));
        const facts = [x.tokens != null ? fmtK(x.tokens) + " tokens out" : "", x.tps ? x.tps + " t/s" : "", x.ms != null ? "took " + fmtTook(x.ms) : ""].filter(Boolean).join(" · ");
        if (facts) acts.appendChild(evalEl("span", "", facts));
        o2.appendChild(acts);
        it.appendChild(o2);
      };
      list.appendChild(it);
    }
    det.appendChild(list);
  }
  // ---- test sets
  function evalSetForm(existing, after) {
    const s = existing || {};
    const card = evalEl("div", "card"); card.style.gap = "10px"; card.id = "eval-set-form";
    card.appendChild(evalEl("b", "", existing ? "Change " + s.name : "New test set"));
    const form = evalEl("div", "eval-form");
    const name = inputEl("what these tests are about"); name.value = s.name || ""; name.id = "eval-set-name";
    const about = inputEl("a line for you, later (optional)"); about.value = s.about || "";
    const how = evalSelect(EVAL_SCORERS, (s.scorer || {}).type || "judge"); how.id = "eval-set-how";
    const rubric = textareaEl("What must a passing answer do? Leave empty for: correct, and answers what was asked.", 3); rubric.value = (s.scorer || {}).rubric || "";
    const inst = textareaEl("Added after every test's prompt (optional). For example: Answer in one sentence.", 2); inst.value = s.instruction || "";
    const rubricLabel = evalEl("label", "", "A pass is");
    const sync = () => { const j = how.value === "judge"; rubric.hidden = !j; rubricLabel.hidden = !j; };
    how.onchange = sync;
    form.append(evalEl("label", "", "Name"), name, evalEl("label", "", "Notes"), about, evalEl("label", "", "Scored by"), how, rubricLabel, rubric, evalEl("label", "", "Instruction"), inst);
    sync();
    card.appendChild(form);
    const foot = evalEl("div", "line"); foot.style.cssText = "display:flex;gap:10px;align-items:center";
    const msg = evalEl("span", "eval-note bad");
    foot.append(evalBtn("Save", "solid-btn", async () => {
      try {
        const scorer = { type: how.value }; if (how.value === "judge" && rubric.value.trim()) scorer.rubric = rubric.value.trim();
        const r = await evalPost({ action: "save_set", id: s.id || undefined, name: name.value, about: about.value, instruction: inst.value, scorer });
        delete evals.items[r.id];
        after(r.id);
      } catch (e) { msg.textContent = e.message; }
    }), evalBtn("Cancel", "ghost-btn", () => after(null)), msg);
    card.appendChild(foot);
    return card;
  }
  function evalItemForm(set, after) {
    const card = evalEl("div", "eval-open"); card.id = "eval-item-form";
    const form = evalEl("div", "eval-form");
    const prompt = textareaEl("The question or task, as you would type it in a chat.", 3); prompt.id = "eval-item-prompt";
    const how = evalSelect([["", "As the set says (" + (EVAL_HOW[(set.scorer || {}).type] || "a judge model") + ")"]].concat(EVAL_SCORERS), ""); how.id = "eval-item-how";
    const expect = textareaEl("", 3); expect.id = "eval-item-expect";
    const label = evalEl("label", "", "");
    const sync = () => {
      const k = how.value || (set.scorer || {}).type || "judge";
      label.textContent = k === "judge" ? "A good answer" : k === "json" ? "Must hold" : "Expected";
      expect.placeholder = { judge: "One good answer, for the judge to compare with (optional).", contains: "What the answer must contain. One per line.", exact: "The exact answer.",
        number: "The number.", regex: "A pattern, for example ^\\d{4}-\\d{2}-\\d{2}$", json: "Keys and values the JSON must hold, as JSON. Leave empty for any valid JSON." }[k] || "";
    };
    how.onchange = sync; sync();
    form.append(evalEl("label", "", "Prompt"), prompt, evalEl("label", "", "Scored by"), how, label, expect);
    card.appendChild(form);
    const foot = evalEl("div", "line"); const msg = evalEl("span", "eval-note bad");
    foot.append(evalBtn("Add the test", "solid-btn", async () => {
      const k = how.value || (set.scorer || {}).type || "judge";
      const item = { prompt: prompt.value };
      if (how.value) item.scorer = how.value;
      const v = expect.value.trim();
      if (k === "judge") { if (v) item.reference = v; }
      else if (k === "contains") item.expect = v.split("\n").map((x) => x.trim()).filter(Boolean);
      else if (v) item.expect = v;
      try { await evalPost({ action: "add_item", set: set.id, item }); delete evals.items[set.id]; after(); } catch (e) { msg.textContent = e.message; }
    }), msg);
    card.appendChild(foot);
    return card;
  }
  function evalsSets(box, d) {
    if (evals.editSet !== undefined) {
      const existing = evals.editSet ? d.sets.find((s) => s.id === evals.editSet) : null;
      box.appendChild(evalSetForm(existing, (id) => { evals.editSet = undefined; if (id) evals.openSet = id; renderEvals(); }));
    }
    for (const s of d.sets) {
      const card = evalEl("div", "eval-set"); card.dataset.id = s.id;
      const h = evalEl("div", "h");
      const name = evalEl("div", "name");
      name.append(evalEl("b", "", s.name), evalEl("small", "", (s.builtin ? "comes with the app" : "yours") + " · " + plural(s.n, "test") + " · scored by "
        + (s.scorers || []).map((k) => EVAL_HOW[k] || k).join(", ")));
      h.appendChild(name);
      h.appendChild(evalBtn(evals.openSet === s.id ? "Close" : "Open", "ghost-btn", () => { evals.openSet = evals.openSet === s.id ? null : s.id; renderEvals(); }));
      if (!s.builtin) {
        h.appendChild(evalBtn("Change", "ghost-btn", () => { evals.editSet = s.id; renderEvals(); }));
        h.appendChild(evalBtn("Delete", "ghost-btn danger", async () => {
          if (!(await askConfirm("Delete the test set " + s.name + " and its " + plural(s.n, "test") + "? Runs already made keep their scores.", { danger: true, okLabel: "Delete" }))) return;
          try { await evalPost({ action: "delete_set", id: s.id }); delete evals.items[s.id]; } catch (e) { showNotice(e.message); }
          renderEvals();
        }));
      }
      card.appendChild(h);
      if (s.about || s.source) card.appendChild(evalEl("div", "eval-note", evalSetNote(s, d)));
      if (evals.openSet === s.id) evalSetItems(card, s);
      box.appendChild(card);
    }
  }
  async function evalSetItems(card, s) {
    let v = null;
    try { v = await (await fetch("/api/evals/set?id=" + encodeURIComponent(s.id))).json(); } catch (e) {}
    if (!v || !v.items || evals.openSet !== s.id || !card.isConnected) return;
    if (!s.builtin) card.appendChild(evalItemForm(v.set, () => renderEvals()));
    if (!v.items.length) card.appendChild(evalEl("div", "hint", "No tests yet. Add one above, or press test under an answer in a chat."));
    const list = evalEl("div", "eval-items");
    const shown = v.items.slice(0, 200);
    for (const t of shown) {
      const it = evalEl("div", "eval-item"); it.dataset.id = t.id;
      const what = evalEl("span", "what");
      what.appendChild(evalEl("span", "", t.prompt.replace(/\s+/g, " ").slice(0, 200)));
      const exp = t.expect != null ? (typeof t.expect === "string" ? t.expect : JSON.stringify(t.expect)) : t.reference ? t.reference.replace(/\s+/g, " ").slice(0, 80) : "";
      if (exp) what.appendChild(evalEl("span", "tg", exp));
      const st = evalEl("span", "st none"); st.style.visibility = "hidden";
      it.append(st, st.cloneNode(), evalEl("span", "id mono", t.id), what);
      it.onclick = (ev) => {
        if (ev.target.closest(".eval-open")) return;
        const open = it.querySelector(".eval-open");
        if (open) { open.remove(); return; }
        const o = evalEl("div", "eval-open");
        o.appendChild(traceMsg("prompt", t.prompt + (t.history ? "\n\n(asked after " + plural(t.history, "earlier message") + " of the chat it came from)" : ""), { open: true }));
        if (t.expect != null) o.appendChild(traceMsg("expected", typeof t.expect === "string" ? t.expect : JSON.stringify(t.expect), { mono: true, open: true }));
        if (t.reference) o.appendChild(traceMsg("a good answer", t.reference, { open: true }));
        if (t.rubric) o.appendChild(traceMsg("a pass is", t.rubric, { open: true }));
        if (t.test_chars) o.appendChild(evalEl("div", "eval-note", "Checked by running " + t.entry_point + " against its inputs: " + t.test_chars.toLocaleString() + " characters of checks."));
        const acts = evalEl("div", "line");
        acts.appendChild(evalEl("span", "", "scored by " + (EVAL_HOW[t.scorer] || t.scorer)));
        if (!s.builtin) acts.appendChild(evalBtn("Remove this test", "ghost-btn danger", async () => {
          try { await evalPost({ action: "delete_item", set: s.id, id: t.id }); delete evals.items[s.id]; } catch (e) { showNotice(e.message); }
          renderEvals();
        }));
        o.appendChild(acts);
        it.appendChild(o);
      };
      list.appendChild(it);
    }
    card.appendChild(list);
    if (v.items.length > shown.length) card.appendChild(evalEl("div", "hint", "The first " + shown.length + " of " + v.items.length + " tests."));
  }
  // ---- from a chat: this question and this answer become a test
  async function saveAsTest(m) {
    const at = state.messages.indexOf(m);
    let ui = at - 1;
    while (ui >= 0 && state.messages[ui].role !== "user") ui--;
    if (at < 0 || ui < 0) return;
    const asked = state.messages[ui];
    const history = state.messages.slice(0, ui).filter((x) => !x.kind && (x.content || "").trim()).map((x) => ({ role: x.role === "user" ? "user" : "bot", content: x.content }));
    let d = null;
    try { d = await (await fetch("/api/evals")).json(); } catch (e) {}
    const mine = ((d && d.sets) || []).filter((s) => !s.builtin);
    const wrap = document.createElement("div"); wrap.id = "eval-dialog"; wrap.className = "palette-wrap";
    const box = evalEl("div", "palette update-box eval-dialog"); wrap.appendChild(box);
    const close = () => wrap.remove();
    wrap.onclick = (e) => { if (e.target === wrap) close(); };
    box.appendChild(evalEl("h3", "", "Save as a test"));
    box.appendChild(evalEl("div", "eval-note", "The question becomes a test you can put to any model on the Evals screen"
      + (history.length ? ", asked after the " + plural(history.length, "message") + " that came before it in this chat." : ".")));
    const form = evalEl("div", "eval-form");
    const setSel = evalSelect(mine.map((s) => [s.id, s.name + " · " + plural(s.n, "test")]).concat([["", "A new test set…"]]), mine.length ? mine[0].id : ""); setSel.id = "eval-save-set";
    const newName = inputEl("name of the new set"); newName.id = "eval-save-name"; newName.value = mine.length ? "" : "From my chats";
    const how = evalSelect(EVAL_SCORERS, "judge"); how.id = "eval-save-how";
    const expect = textareaEl("", 5); expect.id = "eval-save-expect";
    const label = evalEl("label", "", "");
    const answer = (m.content || "").trim();
    const sync = () => {
      newName.hidden = setSel.value !== "";
      const k = how.value;
      label.textContent = k === "judge" ? "A good answer" : k === "json" ? "Must hold" : "Expected";
      expect.value = k === "judge" || k === "exact" ? answer : "";
      expect.placeholder = { contains: "What a right answer must contain. One per line.", number: "The number.", regex: "A pattern.", json: "Keys and values, as JSON. Empty for any valid JSON." }[k] || "";
    };
    setSel.onchange = sync; how.onchange = sync; sync();
    form.append(evalEl("label", "", "Test set"), setSel, evalEl("span"), newName, evalEl("label", "", "Scored by"), how, label, expect);
    box.appendChild(form);
    const foot = evalEl("div", "line"); foot.style.cssText = "display:flex;gap:10px;align-items:center";
    const msg = evalEl("span", "eval-note bad");
    foot.append(evalBtn("Save the test", "solid-btn", async () => {
      try {
        let sid = setSel.value;
        if (!sid) sid = (await evalPost({ action: "save_set", name: newName.value, scorer: { type: "judge" } })).id;
        const item = { prompt: asked.content || "", history, from: { session: state.session || "", turn: m.turn || "", model: m.model || "" }, scorer: how.value };
        const v = expect.value.trim();
        if (how.value === "judge") { if (v) item.reference = v; }
        else if (how.value === "contains") item.expect = v.split("\n").map((x) => x.trim()).filter(Boolean);
        else if (v) item.expect = v;
        await evalPost({ action: "add_item", set: sid, item });
        delete evals.items[sid];
        box.textContent = "";
        box.appendChild(evalEl("h3", "", "Saved"));
        box.appendChild(evalEl("div", "eval-note ok", "The test is in your set. Run the set against any model on the Evals screen."));
        const f2 = evalEl("div", "line"); f2.style.cssText = "display:flex;gap:10px";
        f2.append(evalBtn("Open Evals", "solid-btn", () => { close(); evals.tab = "sets"; evals.openSet = sid; go("evals"); }), evalBtn("Close", "ghost-btn", close));
        box.appendChild(f2);
      } catch (e) { msg.textContent = e.message; }
    }), evalBtn("Cancel", "ghost-btn", close), msg);
    box.appendChild(foot);
    document.body.appendChild(wrap);
  }

  /* ---------------- traces ---------------- */
  // Every model call and tool run in the trace log, newest first. A row is a summary: the prompt,
  // the reply and a tool's output are read from the log when a row is opened.
  const traces = { kind: "", open: null, tab: "", timer: null, soon: null, next: null, chats: {}, seq: 0, pages: 0 };
  const TRACE_KINDS = [["", "All"], ["llm", "Model calls"], ["tool", "Tool runs"]];
  const TRACE_SLOW_MS = 30000;
  const fmtTook = (ms) => {
    if (ms == null) return "";
    if (ms < 1000) return Math.round(ms) + " ms";
    if (ms < 59950) return (ms / 1000).toFixed(1) + " s";
    const s = Math.round(ms / 1000);                  // whole seconds first: 119.6 s is 2 min 0 s, never 1 min 60 s
    return Math.floor(s / 60) + " min " + (s % 60) + " s";
  };
  const fmtK = (n) => n == null ? "?" : n < 1000 ? String(n) : n < 100000 ? (n / 1000).toFixed(1) + "k" : Math.round(n / 1000) + "k";
  const traceSpan = (cls, text, title) => { const s = document.createElement("span"); s.className = cls; s.textContent = text; if (title) s.title = title; return s; };
  const traceName = (r) => r.kind === "llm" ? (r.model || "a model") : (r.name || "a tool");
  function traceChat(r) {
    const c = r.session ? traces.chats[r.session] : null;
    if (!c) return "";
    return c.title || (c.source === "job" ? "a job" : c.source === "agent" ? "an agent" : c.source === "eval" ? "an eval" : "");
  }
  // Traces, keeping only one chat's or one test's calls
  function openTracesFor(session, label) { traces.session = session; traces.sessionLabel = label; closeTrace(); go("traces"); }
  function tracePretty(v) {
    if (typeof v !== "string") return JSON.stringify(v == null ? {} : v, null, 2);
    try { return JSON.stringify(JSON.parse(v), null, 2); } catch (e) { return v; }
  }
  function traceCopyBtn(label, getText) {
    const b = document.createElement("button"); b.type = "button"; b.className = "ghost-btn"; b.textContent = label;
    b.onclick = async () => {
      const done = (ok) => { b.textContent = ok ? "Copied" : "Could not copy"; setTimeout(() => (b.textContent = label), 1500); };
      const byHand = (txt) => {
        const t = document.createElement("textarea"); t.value = txt; document.body.appendChild(t); t.select();
        let ok = false; try { ok = document.execCommand("copy"); } catch (e) {}
        t.remove(); return ok;
      };
      // The text may have to be fetched first, and a browser (Safari, so the Mac app's window) only lets a click
      // write the clipboard while the click is still being handled: hand it the text as a promise, in the click.
      const text = Promise.resolve().then(getText);
      if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        try {
          await navigator.clipboard.write([new ClipboardItem({ "text/plain": text.then((t) => new Blob([t], { type: "text/plain" })) })]);
          done(true); return;
        } catch (e) {}
      }
      let txt = "";
      try { txt = await text; } catch (e) { done(false); return; }
      if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(txt).then(() => done(true), () => done(byHand(txt))); return; }
      done(byHand(txt));
    };
    return b;
  }
  function traceRow(r) {
    const row = document.createElement("div"); row.className = "trace-row" + (traces.open === r.id ? " on" : ""); row.dataset.id = r.id;
    const t = traceSpan("t mono", new Date(r.ts * 1000 - r.ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
    const st = traceSpan("st " + r.state, "", r.state === "ok" ? "worked" : r.state === "stopped" ? "stopped before it finished" : "failed");
    const what = document.createElement("span"); what.className = "what";
    what.appendChild(traceSpan("k", r.kind === "tool" ? "tool" : r.purpose && r.purpose !== "chat" ? r.purpose : "model"));
    what.appendChild(traceSpan(r.kind === "tool" ? "mono" : "", traceName(r)));
    const chat = traceChat(r); if (chat) what.appendChild(traceSpan("tg", chat));
    if (r.state === "error" && r.error) what.appendChild(traceSpan("bad", r.error));
    else if (r.kind === "llm" && r.finish === "length") what.appendChild(traceSpan("tg", "stopped at Max tokens"));
    const io = r.kind === "llm" ? (r.pt == null && r.ct == null ? "" : fmtK(r.pt) + " / " + fmtK(r.ct)) : fmtK(r.chars) + " chars";
    row.append(t, st, what,
      traceSpan("r x mono", io, r.kind === "llm" ? "tokens in / tokens out" : "characters the tool returned"),
      traceSpan("r x mono", r.kind === "llm" && r.ttft != null ? fmtTook(r.ttft) : "", "time to the first token"),
      traceSpan("r x mono", r.tps != null ? r.tps + " t/s" : "", "tokens a second after the first"),
      traceSpan("r mono" + (r.ms >= TRACE_SLOW_MS ? " slow" : ""), fmtTook(r.ms)));
    row.onclick = () => openTrace(r);
    return row;
  }
  // new spans arrive in bursts (a turn's hops): one look a second, and only while the newest page is all that shows
  function tracesSoon() {
    if (traces.soon || traces.pages > 1) return;
    traces.soon = setTimeout(() => { traces.soon = null; if (state.screen === "traces" && traces.pages <= 1) renderTraces(false, true); }, 1000);
  }
  async function renderTraces(more, live) {
    const kinds = $("traces-kinds");
    if (!kinds.childElementCount) {
      for (const [k, label] of TRACE_KINDS) {
        const b = document.createElement("button"); b.type = "button"; b.textContent = label; b.dataset.kind = k;
        b.onclick = () => { traces.kind = k; renderTraces(); };
        kinds.appendChild(b);
      }
      $("traces-q").oninput = () => { clearTimeout(traces.timer); traces.timer = setTimeout(() => renderTraces(), 250); };
      for (const id of ["traces-errors", "traces-slow", "traces-day"]) $(id).onchange = () => renderTraces();
      $("traces-refresh").onclick = () => renderTraces();
    }
    kinds.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.kind === traces.kind));
    const p = new URLSearchParams({ limit: "150" });
    if (traces.kind) p.set("kind", traces.kind);
    if ($("traces-errors").checked) p.set("state", "error");
    if ($("traces-slow").checked) p.set("slow_ms", String(TRACE_SLOW_MS));
    const q = $("traces-q").value.trim(); if (q) p.set("q", q);
    const day = $("traces-day").value; if (day) p.set("day", day);
    if (traces.session) p.set("session", traces.session);
    const only = $("traces-only");
    only.hidden = !traces.session;
    only.textContent = traces.session ? "Only " + (traces.sessionLabel || "one chat") + "  ×" : "";
    only.onclick = () => { traces.session = ""; renderTraces(); };
    if (more && traces.next) p.set("before", traces.next);
    const filtered = !!(traces.kind || q || day || traces.session || p.has("state") || p.has("slow_ms"));
    const seq = ++traces.seq;
    let d;
    try {
      const res = await fetch("/api/traces/spans?" + p);
      d = await res.json();
      if (!res.ok) throw new Error(d.error || "HTTP " + res.status);
    } catch (e) { if (live) return; d = { spans: [], failed: e.message }; }
    if (seq !== traces.seq) return;                   // a newer look started while this one was read
    const list = $("traces-list");
    const keep = live ? list.scrollTop : 0;
    if (!more) { list.textContent = ""; traces.chats = {}; traces.pages = 0; }
    else { list.querySelectorAll(".audit-more, .hint").forEach((x) => x.remove()); }
    traces.pages += 1;
    Object.assign(traces.chats, d.chats || {});
    traces.next = d.next || null;
    const sel = $("traces-day");
    if (d.days && sel.options.length !== d.days.length + 1) {
      const was = sel.value;
      sel.textContent = "";
      const all = document.createElement("option"); all.value = ""; all.textContent = "Every day"; sel.appendChild(all);
      for (const dd of d.days) { const o = document.createElement("option"); o.value = dd; o.textContent = dd; sel.appendChild(o); }
      sel.value = d.days.includes(was) ? was : "";
    }
    if (d.days) $("traces-count").textContent = d.days.length ? plural(d.days.length, "day") + " kept" : "nothing yet";
    const older = () => {
      const btn = document.createElement("button"); btn.type = "button"; btn.className = "ghost-btn audit-more"; btn.textContent = d.spans.length ? "Older" : "Look further back";
      btn.onclick = () => renderTraces(true);
      list.appendChild(btn);
    };
    if (!d.spans.length) {
      // (a look that found nothing may only have read the newest days: next says there is further to go)
      const h = document.createElement("div"); h.className = "hint";
      h.textContent = d.failed ? "The trace log could not be read: " + d.failed
        : d.next ? "Nothing matches in the days read so far."
        : more ? "Nothing more matches."
        : filtered ? "Nothing matches."
        : "Nothing yet. Every model call and tool run is written here as it happens: send a message in the Playground and it shows up.";
      list.appendChild(h);
      if (d.next) older();
      return;
    }
    if (!list.querySelector(".trace-head")) {
      const head = document.createElement("div"); head.className = "trace-head";
      head.append(traceSpan("", "Started"), traceSpan("", ""), traceSpan("", "What"), traceSpan("r x", "In / out"),
                  traceSpan("r x", "First token"), traceSpan("r x", "Speed"), traceSpan("r", "Took"));
      list.appendChild(head);
    }
    let dayLabel = more ? list.dataset.lastDay : "";
    for (const r of d.spans) {
      const dd = new Date(r.ts * 1000).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
      if (dd !== dayLabel) { const h = document.createElement("div"); h.className = "audit-day"; h.textContent = dd; list.appendChild(h); dayLabel = dd; }
      list.appendChild(traceRow(r));
    }
    list.dataset.lastDay = dayLabel;
    if (d.next) older();
    if (live) list.scrollTop = keep;
  }
  function closeTrace() {
    traces.open = null;
    const box = $("traces-detail"); box.hidden = true; box.textContent = "";
    box.parentNode.classList.remove("open");
    document.querySelectorAll("#traces-list .trace-row.on").forEach((x) => x.classList.remove("on"));
  }
  // one message of a prompt or a reply: a line that opens to the whole text, built when first opened
  function traceMsg(role, text, opts) {
    const o = opts || {};
    const box = document.createElement("div"); box.className = "trace-msg";
    const h = document.createElement("div"); h.className = "h";
    h.append(traceSpan("role", role), traceSpan("peek", text.replace(/\s+/g, " ").slice(0, 200)), traceSpan("mono", text.length.toLocaleString() + " chars"));
    box.appendChild(h);
    const toggle = () => {
      const b = box.querySelector(".b");
      if (b) { b.remove(); return; }
      const body = document.createElement("div"); body.className = "b" + (o.mono ? " mono" : "");
      body.textContent = text || "(empty)";
      box.appendChild(body);
    };
    h.onclick = toggle;
    if (o.open) toggle();
    return box;
  }
  function traceMsgText(m) {
    const parts = [];
    if (m.reasoning_content) parts.push("[thinking]\n" + m.reasoning_content);
    if (Array.isArray(m.content)) {
      parts.push(m.content.map((c) => c && c.type === "text" ? c.text : c && c.type === "image_url"
        ? "[image " + String((c.image_url || {}).url || "").slice(0, 80) + "]" : "[" + ((c && c.type) || "part") + "]").join("\n"));
    } else if (m.content != null && m.content !== "") parts.push(String(m.content));
    for (const tc of m.tool_calls || []) parts.push("[calls " + (((tc || {}).function || {}).name || "?") + "]\n" + tracePretty(((tc || {}).function || {}).arguments));
    return parts.join("\n\n");
  }
  function traceBody(rec, tab) {
    const out = document.createElement("div"); out.className = "trace-msgs";
    const hint = (text) => { const h = document.createElement("div"); h.className = "hint"; h.textContent = text; out.appendChild(h); };
    if (tab === "raw") {
      const full = JSON.stringify(rec, null, 2);
      const pre = document.createElement("div"); pre.className = "trace-raw mono";
      pre.textContent = full.length > 300000 ? full.slice(0, 300000) + "\n… " + (full.length - 300000).toLocaleString() + " more characters: Copy takes all of it." : full;
      const bar = document.createElement("div"); bar.style.display = "flex"; bar.appendChild(traceCopyBtn("Copy", () => full));
      out.append(bar, pre);
    } else if (rec.kind === "tool") {
      out.appendChild(traceMsg("arguments", tracePretty(rec.arguments), { open: true, mono: true }));
      out.appendChild(traceMsg(rec.is_error ? "error" : "result", String(rec.result == null ? "" : rec.result), { open: true, mono: true }));
    } else if (tab === "reply") {
      const resp = rec.response || {};
      if (!rec.response) hint(rec.error ? "The engine refused the request, so there is no reply." : "No reply was recorded.");
      if (resp.reasoning) out.appendChild(traceMsg("thinking", resp.reasoning));
      if (resp.content) out.appendChild(traceMsg("answer", resp.content, { open: true }));
      for (const tc of resp.tool_calls || []) out.appendChild(traceMsg("calls " + ((tc.function || {}).name || "?"), tracePretty((tc.function || {}).arguments), { open: true, mono: true }));
      if (rec.response && !resp.content && !resp.reasoning && !(resp.tool_calls || []).length) hint("The reply was empty.");
    } else {
      const req = rec.request || {};
      const msgs = Array.isArray(req.messages) ? req.messages : [];
      const knobs = Object.keys(req).filter((k) => !["messages", "tools", "model", "stream", "stream_options"].includes(k)).sort()
        .map((k) => k + " " + (typeof req[k] === "object" ? JSON.stringify(req[k]) : req[k]));
      if (knobs.length) hint("Sent with: " + knobs.join(" · "));
      msgs.forEach((m, i) => out.appendChild(traceMsg((m && m.role) || "?", traceMsgText(m || {}), { open: i === msgs.length - 1, mono: m && m.role === "tool" })));
      if (!msgs.length) hint("The request carried no messages.");
      const tools = Array.isArray(req.tools) ? req.tools : [];
      if (tools.length) out.appendChild(traceMsg(plural(tools.length, "tool") + " offered", tools.map((t) => ((t || {}).function || {}).name || "?").join("\n"), { mono: true }));
    }
    return out;
  }
  async function openTrace(r) {
    const mine = (traces.opening = (traces.opening || 0) + 1);    // a second click on the same row must not draw the pane twice
    traces.open = r.id;
    document.querySelectorAll("#traces-list .trace-row").forEach((x) => x.classList.toggle("on", x.dataset.id === r.id));
    const box = $("traces-detail"); box.hidden = false; box.textContent = "";
    box.parentNode.classList.add("open");
    const top = document.createElement("div"); top.className = "top";
    const h = document.createElement("h2"); h.textContent = traceName(r); if (r.kind === "tool") h.className = "mono";
    const grow = document.createElement("div"); grow.style.flex = "1";
    const close = document.createElement("button"); close.type = "button"; close.className = "ghost-btn"; close.id = "trace-close"; close.textContent = "Close";
    close.onclick = closeTrace;
    top.append(h, grow, close); box.appendChild(top);
    let d = null;
    try {
      const res = await fetch("/api/traces/span?day=" + encodeURIComponent(r.day) + "&id=" + encodeURIComponent(r.id));
      if (res.ok) d = await res.json();
    } catch (e) {}
    if (traces.open !== r.id || mine !== traces.opening) return;     // another row, or this one again, was opened meanwhile
    if (!d) { const x = document.createElement("div"); x.className = "hint"; x.textContent = "This line of the log could not be read."; box.appendChild(x); return; }
    Object.assign(traces.chats, d.chats || {});
    const s = d.span, rec = d.record;
    const chips = document.createElement("div"); chips.className = "trace-chips";
    const chip = (text, cls, title) => { const c = traceSpan("pill" + (cls ? " " + cls : ""), text, title); chips.appendChild(c); return c; };
    chip(s.state === "ok" ? "worked" : s.state === "stopped" ? "stopped" : "failed", s.state === "ok" ? "ok" : s.state === "error" ? "bad" : "");
    chip("took " + fmtTook(s.ms));
    if (s.kind === "llm") {
      if (s.pt != null || s.ct != null) chip(fmtK(s.pt) + " tokens in, " + fmtK(s.ct) + " out");
      if (s.ttft != null) chip("first token after " + fmtTook(s.ttft));
      if (s.tps != null) chip(s.tps + " tokens a second");
      if (s.finish) chip(s.finish === "length" ? "stopped at Max tokens" : s.finish === "tool_calls" ? "ended on a tool call" : "ended: " + s.finish);
      if (s.gateway) chip("via " + s.gateway);
      if (s.purpose && s.purpose !== "chat") chip(s.purpose);
    } else if (s.where) chip(s.where === "client" ? "ran in bb" : "ran in the app");
    chip(new Date(s.ts * 1000 - s.ms).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }));
    box.appendChild(chips);
    const acts = document.createElement("div"); acts.style.display = "flex"; acts.style.gap = "8px"; acts.style.flexWrap = "wrap";
    const c = s.session ? traces.chats[s.session] : null;
    if (c && c.saved) {
      const b = document.createElement("button"); b.type = "button"; b.className = "ghost-btn"; b.textContent = "Open the chat" + (c.title ? ": " + c.title.slice(0, 40) : "");
      b.onclick = () => openSession(s.session);
      acts.appendChild(b);
    }
    acts.appendChild(traceCopyBtn("Copy as OpenTelemetry", async () => {
      const res = await fetch("/api/traces/span?otel=1&day=" + encodeURIComponent(s.day) + "&id=" + encodeURIComponent(s.id));
      return JSON.stringify((await res.json()).otel, null, 2);
    }));
    acts.lastChild.title = "This turn as an OpenTelemetry trace (OTLP JSON, OpenInference attribute names), for any tool that reads one";
    box.appendChild(acts);
    if (s.state === "error" && s.error && s.kind === "llm") { const e = document.createElement("div"); e.className = "bad-line"; e.textContent = rec.error || (rec.response || {}).error || s.error; box.appendChild(e); }
    if (d.turn.length > 1) {
      const fall = document.createElement("div"); fall.className = "trace-fall";
      const t0 = Math.min(...d.turn.map((x) => x.ts * 1000 - x.ms)), t1 = Math.max(...d.turn.map((x) => x.ts * 1000));
      const whole = Math.max(1, t1 - t0);
      const lbl = document.createElement("div"); lbl.className = "lbl"; lbl.textContent = "This turn: " + plural(d.turn.length, "step") + " in " + fmtTook(Math.round(whole));
      fall.appendChild(lbl);
      for (const x of d.turn) {
        const row = document.createElement("div"); row.className = "fall-row" + (x.id === s.id ? " on" : "");
        const lane = document.createElement("div"); lane.className = "lane";
        const bar = document.createElement("div"); bar.className = "bar" + (x.kind === "tool" ? " tool" : "") + (x.state !== "ok" ? " " + x.state : "");
        bar.style.left = Math.min(99, (x.ts * 1000 - x.ms - t0) / whole * 100) + "%";
        bar.style.width = Math.max(0.5, x.ms / whole * 100) + "%";
        lane.appendChild(bar);
        row.append(traceSpan("n" + (x.kind === "tool" ? " mono" : ""), traceName(x)), lane, traceSpan("d mono", fmtTook(x.ms)));
        row.title = (x.kind === "llm" ? "Model call" : "Tool run") + (x.state === "ok" ? "" : ", " + (x.state === "error" ? "failed" : "stopped"));
        row.onclick = () => openTrace(x);
        fall.appendChild(row);
      }
      box.appendChild(fall);
    }
    const tabs = s.kind === "llm" ? [["prompt", "Prompt"], ["reply", "Reply"], ["raw", "As logged"]] : [["call", "Call"], ["raw", "As logged"]];
    if (!tabs.some(([k]) => k === traces.tab)) traces.tab = s.kind === "llm" ? (rec.response ? "reply" : "prompt") : "call";
    const strip = document.createElement("div"); strip.className = "inspector-tabs";
    const body = document.createElement("div");
    const show = (k) => {
      traces.tab = k;
      strip.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.tab === k));
      body.textContent = ""; body.appendChild(traceBody(rec, k));
    };
    for (const [k, label] of tabs) {
      const b = document.createElement("button"); b.type = "button"; b.textContent = label; b.dataset.tab = k;
      b.onclick = () => show(k);
      strip.appendChild(b);
    }
    box.append(strip, body);
    show(traces.tab);
  }

  async function renderUsage() {
    let u = {};
    try { u = await (await fetch("/api/usage")).json(); } catch (e) {}
    const box = $("usage-box");
    box.textContent = "";
    const cards = document.createElement("div");
    cards.className = "usage-cards";
    const mk = (label, big, small) => {
      const c = document.createElement("div");
      c.className = "card";
      c.innerHTML = '<span class="kv-label"></span><span class="big"></span><small></small>';
      c.children[0].textContent = label;
      c.children[1].textContent = big;
      c.children[2].textContent = small;
      cards.appendChild(c);
    };
    const tot = u.total_out || 0;
    mk("Tokens generated", tot >= 1e6 ? (tot / 1e6).toFixed(1) + " M" : tot.toLocaleString(), "completion tokens, 14 days");
    mk("Median throughput", u.median_tok_s ? u.median_tok_s.toFixed(1) : "—", "tok/s per request");
    mk("Requests", u.requests != null ? String(u.requests) : "—", "through this app");
    const ag = u.agents && !u.agents.error && !u.agents.pending ? u.agents : null;
    const fmtTok = (n) => (n || 0) >= 1e6 ? ((n || 0) / 1e6).toFixed(1) + " M" : (n || 0).toLocaleString();
    if (ag) mk("Agent tokens", fmtTok(ag.total), (ag.goals || 0) + " goals \u00b7 " + (ag.slaves || 0) + " agents \u00b7 " + (ag.master_rounds || 0) + " master rounds, 14 days");
    mk("Frontier-API equivalent", "$" + (u.frontier_saved_usd || 0).toFixed(2), ag ? "chat $" + (u.chat_saved_usd || 0).toFixed(2) + " + agents $" + (ag.frontier_saved_usd || 0).toFixed(2) : "not spent, at configured rates");
    box.appendChild(cards);
    if (u.agents && (u.agents.error || u.agents.pending || u.agents.stale)) {
      // the worker's numbers come later; the event stream re-renders this when they do
      const n = document.createElement("div"); n.className = "hint";
      n.textContent = u.agents.pending ? "Agent usage: asking the worker\u2026"
        : u.agents.error ? "Agent usage not available: " + u.agents.error
        : "Agent usage as of " + new Date(u.agents.as_of * 1000).toLocaleTimeString() + "; refreshing from the worker\u2026";
      box.appendChild(n);
    }

    const days = u.days || {};
    const keys = Object.keys(days).sort();
    if (keys.length) {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = '<div style="display:flex;align-items:baseline;gap:10px"><span style="font-size:13.5px;font-weight:600">Tokens per day</span><span style="font-size:11.5px;color:var(--faint)">output only</span></div><div class="bars"></div>';
      const bars = card.querySelector(".bars");
      const mx = Math.max(...keys.map((k) => days[k]));
      keys.forEach((k, i) => {
        const d = document.createElement("div");
        d.innerHTML = '<div class="b"></div><small class="mono"></small>';
        d.querySelector(".b").style.height = (18 + (days[k] / mx) * 82) + "%";
        if (i === keys.length - 1) d.querySelector(".b").classList.add("hot");
        d.querySelector("small").textContent = k;
        d.querySelector(".b").title = days[k].toLocaleString() + " tokens";
        bars.appendChild(d);
      });
      box.appendChild(card);
    }

    // the agent plane: per-day stack (agents / Sultan / panels), then by role and by model
    if (ag && ag.days && Object.keys(ag.days).length) {
      const dk = Object.keys(ag.days).sort();
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = '<div style="display:flex;align-items:baseline;gap:10px"><span style="font-size:13.5px;font-weight:600">Agent tokens per day</span><span style="font-size:11.5px;color:var(--faint)">prompt + completion \u00b7 agents, the master, skeptic panels</span></div><div class="bars"></div>';
      const bars = card.querySelector(".bars");
      const tot = (d) => (d.slaves || 0) + (d.master || 0) + (d.panels || 0);
      const mx = Math.max(...dk.map((k) => tot(ag.days[k]))) || 1;
      dk.forEach((k, i) => {
        const d = ag.days[k];
        const w = document.createElement("div");
        w.innerHTML = '<div class="b" style="display:flex;flex-direction:column-reverse;overflow:hidden"></div><small class="mono"></small>';
        const b = w.querySelector(".b");
        b.style.height = (18 + (tot(d) / mx) * 82) + "%";
        b.style.background = "transparent";
        const seg = (v, color, label) => { if (!v) return; const s2 = document.createElement("div"); s2.style.cssText = "flex:0 0 " + (v / tot(d) * 100) + "%;background:" + color; s2.title = label + ": " + v.toLocaleString(); b.appendChild(s2); };
        seg(d.slaves, "var(--accent)", "agents"); seg(d.master, "var(--warn)", "the master"); seg(d.panels, "var(--faint)", "skeptic panels");
        if (i === dk.length - 1) b.classList.add("hot");
        w.querySelector("small").textContent = k;
        b.title = tot(d).toLocaleString() + " tokens";
        bars.appendChild(w);
      });
      const legend = document.createElement("div"); legend.className = "hint"; legend.style.marginTop = "6px";
      legend.textContent = "agents " + fmtTok(ag.slave_tokens) + " \u00b7 the master " + fmtTok((ag.master_prompt || 0) + (ag.master_completion || 0)) + " (" + fmtTok(ag.master_completion) + " out) \u00b7 panels " + fmtTok(ag.panel_tokens) + " over " + (ag.panels || 0) + " panels";
      card.appendChild(legend);
      box.appendChild(card);
      const mix = (title, obj) => {
        const ks = Object.keys(obj || {}).sort((a, b) => obj[b] - obj[a]);
        if (!ks.length) return;
        const c = document.createElement("div"); c.className = "card";
        c.innerHTML = '<span style="font-size:13.5px;font-weight:600"></span>'; c.firstChild.textContent = title;
        const top = obj[ks[0]] || 1;
        for (const k of ks) {
          const r = document.createElement("div"); r.className = "mix-row";
          r.innerHTML = '<span class="n mono"></span><div class="bar8"><div></div></div><span class="v mono"></span>';
          r.querySelector(".n").textContent = k; r.querySelector(".bar8>div").style.width = (obj[k] / top) * 100 + "%"; r.querySelector(".v").textContent = fmtTok(obj[k]);
          c.appendChild(r);
        }
        box.appendChild(c);
      };
      mix("Agents by role", ag.by_role);
      mix("Agents by model", ag.by_model);
      const note = document.createElement("div"); note.className = "hint";
      note.textContent = "By model is exact for runs since the spawn ledger started recording the model (30 Sep 2026); older agent records are attributed to the current default slave model.";
      box.appendChild(note);
    }

    const gws = u.by_gateway || {};
    const gkeys = Object.keys(gws).sort((a, b) => gws[b] - gws[a]);
    if (gkeys.length) {
      const card = document.createElement("div"); card.className = "card";
      card.innerHTML = '<span style="font-size:13.5px;font-weight:600">By gateway</span><span class="hint">chat tokens in + out, plus agent tokens routed by model</span>';
      const mx = gws[gkeys[0]] || 1;
      for (const k of gkeys) {
        const r = document.createElement("div"); r.className = "mix-row";
        r.innerHTML = '<span class="n mono"></span><div class="bar8"><div></div></div><span class="v mono"></span>';
        r.querySelector(".n").textContent = k; r.querySelector(".bar8>div").style.width = (gws[k] / mx) * 100 + "%";
        r.querySelector(".v").textContent = gws[k] >= 1e6 ? (gws[k] / 1e6).toFixed(1) + " M" : gws[k].toLocaleString();
        card.appendChild(r);
      }
      box.appendChild(card);
    }
    const models = u.by_model || {};
    const mkeys = Object.keys(models).sort((a, b) => models[b] - models[a]);
    if (mkeys.length) {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = '<span style="font-size:13.5px;font-weight:600">By model</span>';
      const mx = models[mkeys[0]] || 1;
      for (const k of mkeys) {
        const r = document.createElement("div");
        r.className = "mix-row";
        r.innerHTML = '<span class="n mono"></span><div class="bar8"><div></div></div><span class="v mono"></span>';
        r.querySelector(".n").textContent = k;
        r.querySelector(".bar8>div").style.width = (models[k] / mx) * 100 + "%";
        r.querySelector(".v").textContent = models[k] >= 1e6
          ? (models[k] / 1e6).toFixed(1) + " M" : models[k].toLocaleString();
        card.appendChild(r);
      }
      box.appendChild(card);
    }
    if (!keys.length && !ag) {
      box.innerHTML += '<div class="empty-state"><b>Nothing logged yet</b><span>Every completion through the Playground lands in this ledger.</span></div>';
    }
    usageQuality(box);
  }
  // how the calls went, from the trace log: which model failed, which was slow, which tool lets you down
  async function usageQuality(box) {
    let q = null;
    try { q = await (await fetch("/api/traces/quality?days=14")).json(); } catch (e) { return; }
    if (!q || !(q.models || []).length || state.screen !== "usage" || box.querySelector("#usage-quality")) return;
    const card = evalEl("div", "card"); card.id = "usage-quality"; card.style.gap = "10px";
    const head = evalEl("div"); head.style.cssText = "display:flex;align-items:baseline;gap:10px;flex-wrap:wrap";
    head.append(evalEl("span", "", "How the calls went"), evalEl("span", "eval-note", "last " + q.days + " days, from the trace log"));
    head.firstChild.style.cssText = "font-size:13.5px;font-weight:600";
    const grow = evalEl("span"); grow.style.flex = "1";
    head.append(grow, evalBtn("See the failed ones", "ghost-btn", () => { $("traces-errors").checked = true; traces.session = ""; go("traces"); }));
    card.appendChild(head);
    const row = (cls, cells) => { const r = evalEl("div", "q-row" + (cls ? " " + cls : "")); cells.forEach(([text, c, title]) => { const s = evalEl("span", c || "", text); if (title) s.title = title; r.appendChild(s); }); return r; };
    card.appendChild(row("head", [["Model"], ["Calls", "r"], ["Failed", "r"], ["Stopped", "r", "Calls you stopped"], ["Slow", "r", "Calls that took 30 seconds or more"],
                                  ["First token", "r", "The usual wait before a reply began"], ["Speed", "r", "The usual tokens a second"]]));
    for (const m of q.models.slice(0, 12)) {
      card.appendChild(row("", [[m.model, "mono n"], [m.calls.toLocaleString(), "r mono"],
        [m.failed ? m.failed + " (" + evalPct(m.failed / m.calls) + ")" : "0", "r mono" + (m.failed ? " bad" : "")], [String(m.stopped), "r mono"],
        [String(m.slow), "r mono"], [m.ttft_ms == null ? "—" : fmtTook(m.ttft_ms), "r mono"], [m.tps == null ? "—" : m.tps + " t/s", "r mono"]]));
    }
    const bad = (q.tools || []).filter((t) => t.failed).slice(0, 8);
    if (bad.length) {
      card.appendChild(row("head", [["Tools that failed"], ["Runs", "r"], ["Failed", "r"], [""], [""], [""], [""]]));
      for (const t of bad) card.appendChild(row("", [[t.name, "mono n"], [t.runs.toLocaleString(), "r mono"], [t.failed + " (" + evalPct(t.failed / t.runs) + ")", "r mono bad"], [""], [""], [""], [""]]));
    }
    box.appendChild(card);
  }

  $("export-all").onclick = () => downloadApi("/api/export", "bytebunker-train.jsonl");
  $("master-save").onclick = saveMaster;
  $("export-good").onclick = () => downloadApi("/api/export?rated=up", "bytebunker-train-good.jsonl");
  $("new-chat").onclick = newChat;
  $("new-chat-2").onclick = newChat;
  document.addEventListener("keydown", (e) => {
    // cmd/ctrl-shift-O: new chat, the convention every chat app shares
    if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "o") {
      e.preventDefault(); newChat();
    }
  });

  /* ---------------- Cmd/Ctrl-K: jump to any screen, guide or action ---------------- */
  // [the name on the screen, the screen, words to find it by, the name it had before 0.9.2a]
  const JUMPS = [
    ["Playground", "playground", "chat"], ["Chat History", "sessions", "history chats traces", "Sessions"], ["Projects", "projects", "folders lab scope"],
    ["Loaded Models", "models", "list", "Models"], ["Deploy", "recipes", "recipes serve machines install dgx-serve"], ["Gateways & Keys", "gateways", "endpoints engines client keys", "Gateways"],
    ["Live Rack", "cluster", "gpu monitor nodes", "Cluster"], ["MCP & CLI Tools", "mcp", "tools extensions wrap command", "MCP servers"], ["Skills", "skills", "tools extensions"], ["Plugins", "plugins", "tools extensions"],
    ["Agents & Court", "agents", "master sultan run goal", "Agents"], ["Templates", "workflows", "prompts automations", "Workflows"], ["Schedules", "jobs", "schedule cron automations", "Jobs"],
    ["14-Day Usage", "usage", "tokens cost", "Usage"], ["Call & Tool Traces", "traces", "model calls tool runs prompt reply slow errors spans opentelemetry", "Traces"], ["Evals", "evals", "tests score benchmark judge compare measure quality"], ["Health & Alerts", "health", "alerts history engine down queue uptime charts", "Health"], ["Audit Log", "audit", "changes history who security sandbox", "Audit log"], ["Settings", "settings", "profiles roles updates", "App Settings"], ["Video studio", "video", ""],
  ];
  function paletteItems() {
    const items = JUMPS.filter(([, s]) => { const n = document.querySelector(`[data-nav="${s}"]`); return n && !n.hidden; })
      .map(([label, s, kw, was]) => ({ label, kind: "screen", kw: kw + (was ? " " + was : ""), was, run: () => go(s) }));
    items.push({ label: "Agents settings", kind: "screen", kw: "court plane workers", run: () => { go("agents"); agentsTab("settings"); } });
    items.push({ label: "New chat", kind: "action", kw: "", run: newChat });
    items.push({ label: "Light or dark theme", kind: "action", kw: "theme", run: () => $("theme-btn").click() });
    if (!$("update-chip").hidden) items.push({ label: "Check for updates", kind: "action", kw: "update upgrade install version new", run: checkForUpdates });
    items.push({ label: "Help contents", kind: "help", kw: "guides docs", run: () => helpHome() });
    for (const g of help.guides || []) items.push({ label: g.title, kind: "help", kw: g.summary || "", run: () => openHelp(g.id) });
    return items;
  }
  function openPalette() {
    if ($("palette")) return;
    helpIndex();   // guides join the list once they have loaded
    const wrap = document.createElement("div"); wrap.id = "palette"; wrap.className = "palette-wrap";
    const box = document.createElement("div"); box.className = "palette";
    const inp = document.createElement("input"); inp.className = "text-input"; inp.placeholder = "Go to a screen, a guide or an action";
    const list = document.createElement("div"); list.className = "palette-list";
    box.appendChild(inp); box.appendChild(list); wrap.appendChild(box); document.body.appendChild(wrap);
    let shown = [], sel = 0;
    const close = () => wrap.remove();
    const draw = () => {
      const q = inp.value.trim().toLowerCase();
      // a title that starts with the text first, then one that contains it, then a keyword match
      // (a screen is ranked by the name it has and by the name it had: either one typed finds it first)
      const rank1 = (l) => (l.startsWith(q) ? 0 : l.split(/\W+/).some((w) => w.startsWith(q)) ? 1 : l.includes(q) ? 2 : 3);
      const rank = (it) => Math.min(rank1(it.label.toLowerCase()), it.was ? rank1(it.was.toLowerCase()) : 3);
      shown = paletteItems().filter((it) => !q || (it.label + " " + it.kw).toLowerCase().includes(q))
        .map((it, i) => [q ? rank(it) : 0, i, it]).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map((x) => x[2]).slice(0, 12);
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      list.textContent = "";
      shown.forEach((it, i) => {
        const b = document.createElement("button"); b.type = "button"; b.className = "palette-item" + (i === sel ? " on" : "");
        const l = document.createElement("span"); l.textContent = it.label;
        const k = document.createElement("small"); k.textContent = it.kind === "help" ? "guide" : it.kind;
        b.appendChild(l); b.appendChild(k);
        b.onclick = () => { close(); it.run(); };
        list.appendChild(b);
      });
      if (!shown.length) { const e = document.createElement("div"); e.className = "hint"; e.style.padding = "8px 10px"; e.textContent = "Nothing matches."; list.appendChild(e); }
    };
    inp.oninput = () => { sel = 0; draw(); };
    inp.onkeydown = (e) => {
      if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, shown.length - 1); draw(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); draw(); }
      else if (e.key === "Enter" && shown[sel]) { e.preventDefault(); const it = shown[sel]; close(); it.run(); }
    };
    wrap.onclick = (e) => { if (e.target === wrap) close(); };
    draw(); inp.focus();
    helpIndex().then(() => { if ($("palette")) draw(); });
  }
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if ($("palette")) $("palette").remove(); else openPalette();
    }
  });
  $("jump-btn").onclick = openPalette;
  $("jump-btn").querySelector("kbd").textContent = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? "\u2318K" : "Ctrl K";

  // how agents run: on bytebunkerlabs.ai, in the real browser
  $("agents-how").onclick = () => openOut("https://blog.bytebunkerlabs.ai/posts/keeper-of-the-treasury/");

  /* ---------------- panel links into screens ---------------- */
  $("mcp-manage").onclick = () => go("mcp");
  $("models-to-recipes").onclick = () => go("recipes");

  /* ---------------- netcheck (Cluster: "is it local?") ---------------- */
  // The verdict comes from rack net on the head node — an in-container /proc
  // audit of every serving engine's established connections. The server
  // caches it for 5 minutes; the button forces a fresh run.
  async function netcheckRun(fresh) {
    const btn = $("netcheck-btn"), out = $("netcheck-out"), ver = $("netcheck-verdict");
    btn.disabled = true; btn.textContent = "auditing…";
    ver.textContent = ""; ver.className = "netcheck-verdict mono";
    try {
      const r = await fetch("/api/netcheck" + (fresh ? "?fresh=1" : ""));
      const d = await r.json();
      if (!d.ok && d.error) throw new Error(d.error);
      const lines = d.lines || [];
      out.hidden = !lines.length;
      out.textContent = lines.filter((l) => !/^VERDICT|verdict:/i.test(l.trim())).join("\n");
      const bad = lines.some((l) => l.includes("INTERNET"));
      ver.classList.add(bad ? "bad" : "good");
      ver.textContent = (bad
        ? "✗ internet traffic present — see audit above"
        : "✓ all connections local — nothing leaves the rack")
        + "  ·  checked " + new Date((d.at || 0) * 1000).toLocaleTimeString();
    } catch (e) {
      out.hidden = true;
      ver.classList.add("bad");
      ver.textContent = "audit failed: " + (e.message || e);
    } finally {
      btn.disabled = false; btn.textContent = "Verify now";
    }
  }
  $("netcheck-btn").onclick = () => netcheckRun(true);

  /* ---------------- video studio (MiniMax-H3 via /api/video) ---------------- */
  // A different animal from the chat upstream: multipart form in, an async job
  // out, an MP4 with its own soundtrack at the end. Jobs live on the engine,
  // not in this tab — everything re-renders from GET /api/video, and cards
  // update their mutable bits in place so a poll never tears down a playing
  // <video>. FL2VA partition serves t2va + fl2va; ref2va needs the Ref2VA
  // partition racked instead, and the engine says so honestly if it isn't.
  const VID = {
    files: [],          // File objects attached to the composer
    prompts: {},        // job id -> prompt, best-effort (jobs born in this tab)
    cards: new Map(),   // job id -> live DOM refs
    steps: 50,
    timer: null,        // 5 s status poll
    tick: null,         // 1 s elapsed repaint
  };
  const VID_DONE = new Set(["completed", "succeeded"]);
  const VID_FAIL = new Set(["failed", "error", "cancelled"]);
  const VID_TASK_HINT = {
    t2va: "prompt only — the model invents the shot and its soundtrack",
    fl2va: "one image; the clip starts on that exact frame (size follows it, 768p short edge)",
    ref2va: "needs the Ref2VA partition serving — one image + one audio, or 1–3 videos",
  };

  const vidKind = (f) =>
    /^image\//.test(f.type) ? "image" : /^video\//.test(f.type) ? "video" :
    /^audio\//.test(f.type) ? "audio" : "other";
  const fmtMB = (n) => (n / 1048576).toFixed(1) + " MB";
  const fmtElapsed = (s) => s >= 3600
    ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
    : s >= 60 ? `${Math.floor(s / 60)}m ${Math.floor(s % 60)}s` : `${Math.floor(s)}s`;
  const asDataURL = (f) => new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result); r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });

  function vidTaskUI() {
    const t = $("vid-task").value;
    $("vid-task-hint").textContent = VID_TASK_HINT[t];
    $("vid-ref-row").hidden = t === "t2va";
    $("vid-attach-label").textContent =
      t === "fl2va" ? "Attach first frame" : "Attach image · audio · video";
    $("vid-file").accept = t === "fl2va" ? "image/*" : "image/*,audio/*,video/*";
    $("vid-file").multiple = t === "ref2va";
    $("vid-size").disabled = t === "fl2va";
    if (t === "fl2va") VID.files = VID.files.filter((f) => vidKind(f) === "image").slice(0, 1);
    if (t === "t2va") VID.files = [];
    vidChips();
  }

  function vidChips() {
    const box = $("vid-chips");
    box.textContent = "";
    VID.files.forEach((f, i) => {
      const c = document.createElement("span"); c.className = "vfile-chip";
      const n = document.createElement("span"); n.className = "fn"; n.textContent = f.name;
      const s = document.createElement("small"); s.textContent = fmtMB(f.size);
      const x = document.createElement("button"); x.textContent = "×"; x.title = "remove";
      x.onclick = () => { VID.files.splice(i, 1); vidChips(); };
      c.append(n, s, x);
      box.appendChild(c);
    });
  }

  function vidProblem() {
    const task = $("vid-task").value;
    const prompt = $("vid-prompt").value.trim();
    if (!prompt) return "write a prompt first";
    if (prompt.length > 7000) return "prompt is over the 7,000-character limit";
    const dur = parseFloat($("vid-dur").value);
    if (!(dur >= 4 && dur <= 15)) return "duration must be 4–15 seconds";
    const kinds = VID.files.map(vidKind);
    if (VID.files.reduce((a, f) => a + f.size, 0) > 60 * 1048576)
      return "references exceed 60 MB — the engine caps the whole request at 64";
    if (task === "fl2va" && kinds.join() !== "image")
      return "first-frame mode needs exactly one image";
    if (task === "ref2va") {
      const img = kinds.filter((k) => k === "image").length;
      const aud = kinds.filter((k) => k === "audio").length;
      const vid = kinds.filter((k) => k === "video").length;
      if (!((vid >= 1 && vid <= 3 && !img && !aud) || (img === 1 && aud === 1 && !vid)))
        return "reference mode takes one image + one audio, or 1–3 videos";
    }
    return null;
  }

  async function vidGenerate() {
    const bad = vidProblem();
    $("vid-err").textContent = bad || "";
    if (bad) return;
    const task = $("vid-task").value;
    const fd = new FormData();
    fd.append("prompt", $("vid-prompt").value.trim());
    fd.append("fps", "24");
    fd.append("num_inference_steps", String(VID.steps));
    fd.append("flow_shift", "12");
    const seed = $("vid-seed").value.trim();
    if (seed) fd.append("seed", seed);
    if (task !== "fl2va") {
      const wh = $("vid-size").value.split("x");
      fd.append("width", wh[0]); fd.append("height", wh[1]);
    }
    fd.append("extra_params", JSON.stringify(
      { task, duration: parseFloat($("vid-dur").value), audio_flow_shift: 3.0 }));
    const vids = VID.files.filter((f) => vidKind(f) === "video");
    if (task === "fl2va") fd.append("input_reference", VID.files[0]);
    else if (task === "ref2va" && vids.length)
      vids.forEach((f) => fd.append("input_references", f));
    else if (task === "ref2va") {
      fd.append("input_reference", VID.files.find((f) => vidKind(f) === "image"));
      fd.append("audio_reference", JSON.stringify(
        { audio_url: await asDataURL(VID.files.find((f) => vidKind(f) === "audio")) }));
    }
    $("vid-go").disabled = true;
    try {
      const r = await fetch("/api/video", { method: "POST", body: fd });
      const body = await r.json();
      if (!r.ok || body.error) throw new Error(body.error || "HTTP " + r.status);
      VID.prompts[body.id] = $("vid-prompt").value.trim();
      $("vid-prompt").value = "";
      VID.files = []; vidChips();
      await vidRefresh();
    } catch (e) {
      $("vid-err").textContent = "submit failed: " + (e.message || e);
    } finally {
      $("vid-go").disabled = false;
    }
  }

  function vidLive(ok) {
    const box = $("video-live");
    while (box.childNodes.length > 1) box.removeChild(box.lastChild);
    box.appendChild(document.createTextNode(ok ? "engine ready" : "offline"));
    box.style.color = ok ? "var(--ok)" : "var(--muted)";
  }

  function vidEmpty(title, body) {
    $("vid-empty").hidden = false;
    $("vid-empty-title").textContent = title;
    $("vid-empty-body").textContent = body;
  }

  function vidTime(c) {
    if (!c.created) { c.time.textContent = ""; return; }
    c.time.textContent = c.pending
      ? fmtElapsed(Math.max(0, Date.now() / 1000 - c.created)) + " elapsed"
      : "started " + new Date(c.created * 1000).toLocaleTimeString();
  }

  function vidCard(j) {
    let c = VID.cards.get(j.id);
    if (!c) {
      const root = document.createElement("div"); root.className = "vjob";
      const head = document.createElement("div"); head.className = "vjob-head";
      const pill = document.createElement("span"); pill.className = "vpill";
      const id = document.createElement("span"); id.className = "mono";
      id.style.cssText = "font-size:12px;color:var(--faint)"; id.textContent = j.id;
      const time = document.createElement("span"); time.className = "mono";
      time.style.cssText = "font-size:12px;color:var(--muted)";
      const grow = document.createElement("span"); grow.className = "grow";
      const del = document.createElement("button"); del.className = "ghost-btn danger";
      del.textContent = "Delete";
      del.onclick = async () => {
        del.disabled = true;
        try { await fetch("/api/video/" + j.id, { method: "DELETE" }); } catch (e) {}
        vidRefresh();
      };
      head.append(pill, id, time, grow, del);
      const prompt = document.createElement("div"); prompt.className = "vjob-prompt";
      prompt.textContent = VID.prompts[j.id] || j.prompt || "";
      const media = document.createElement("div");
      media.style.cssText = "display:flex;flex-direction:column;gap:8px;align-items:flex-start";
      const err = document.createElement("div"); err.className = "verr";
      root.append(head, prompt, media, err);
      c = { root, pill, time, media, err, created: j.created_at, done: false, pending: true };
      VID.cards.set(j.id, c);
      $("vid-jobs").appendChild(root);
    }
    c.created = j.created_at || c.created;
    const st = (j.status || "queued").toLowerCase();
    const done = VID_DONE.has(st), fail = VID_FAIL.has(st);
    c.pending = !done && !fail;
    c.pill.textContent = st;
    c.pill.className = "vpill " + (done ? "done" : fail ? "fail" : "run");
    c.err.textContent = fail
      ? (typeof j.error === "string" ? j.error : (j.error && j.error.message) || "generation failed")
      : "";
    if (done && !c.done) {
      c.done = true;
      const v = document.createElement("video");
      v.controls = true; v.preload = "metadata";
      v.src = "/api/video/" + j.id + "/content";
      const dl = document.createElement("a"); dl.className = "ghost-btn";
      dl.style.textDecoration = "none";
      dl.textContent = "Download MP4"; dl.href = v.src; dl.download = j.id + ".mp4";
      c.media.append(v, dl);
    }
    vidTime(c);
  }

  async function vidRefresh() {
    let jobs;
    try {
      const r = await fetch("/api/video");
      const body = await r.json();
      if (!r.ok || body.error) throw new Error(body.error || "HTTP " + r.status);
      jobs = body.data || body.jobs || (Array.isArray(body) ? body : []);
    } catch (e) {
      vidLive(false);
      if (!VID.cards.size) vidEmpty("Engine offline",
        "Nothing answers on the H3 tunnel. On spark-1: rack down, then rack up h3 — " +
        "loading takes a while, and the first render pays a torch.compile warmup on top.");
      vidPollControl([]);
      return;
    }
    vidLive(true);
    jobs.sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
    if (!jobs.length) vidEmpty("No renders yet",
      "Describe a shot above and hit Generate. The job runs on the engine, so you can " +
      "close this tab and come back — it will still be here.");
    else $("vid-empty").hidden = true;
    for (const j of jobs) vidCard(j);
    for (const [id, c] of VID.cards)
      if (!jobs.some((j) => j.id === id)) { c.root.remove(); VID.cards.delete(id); }
    // settle order without touching nodes already in place — moving a node
    // reloads its <video>, so only genuinely out-of-place cards move
    let prev = null;
    for (const j of jobs) {
      const node = VID.cards.get(j.id).root;
      const want = prev ? prev.nextSibling : $("vid-jobs").firstChild;
      if (node !== want) $("vid-jobs").insertBefore(node, want);
      prev = node;
    }
    vidPollControl(jobs);
  }

  function vidPollControl(jobs) {
    const pending = jobs.some((j) => {
      const s = (j.status || "queued").toLowerCase();
      return !VID_DONE.has(s) && !VID_FAIL.has(s);
    });
    const want = pending || state.screen === "video";
    if (want && !VID.timer) {
      VID.timer = setInterval(vidRefresh, 5000);
      VID.tick = setInterval(() => {
        for (const c of VID.cards.values()) if (c.pending) vidTime(c);
      }, 1000);
    } else if (!want && VID.timer) {
      clearInterval(VID.timer); clearInterval(VID.tick);
      VID.timer = VID.tick = null;
    }
  }

  $("vid-task").onchange = vidTaskUI;
  $("vid-attach").onclick = () => $("vid-file").click();
  $("vid-file").onchange = (e) => {
    const task = $("vid-task").value;
    for (const f of e.target.files) {
      const kind = vidKind(f);
      if (kind === "other") continue;
      if (task === "fl2va") { if (kind === "image") VID.files = [f]; }
      else VID.files.push(f);
    }
    e.target.value = "";
    vidChips();
  };
  $("vid-steps").oninput = (e) => {
    VID.steps = +e.target.value;
    $("vid-steps-val").textContent = e.target.value;
  };
  $("vid-go").onclick = vidGenerate;
  vidTaskUI();

  /* ---------------- boot ---------------- */
  (async () => {
    try { state.cfg = await (await fetch("/api/config")).json(); } catch (e) {}
    if ($("brand-version") && state.cfg && state.cfg.version) $("brand-version").textContent = "v" + state.cfg.version;
    $("who-user").textContent = state.cfg.identity.user || "local";
    $("who-host").textContent = state.cfg.identity.host || "";
    $("avatar").textContent = (state.cfg.identity.user || "B")[0].toUpperCase();
    updateFirstRun();
    showWarnings();
    if (state.cfg.video) { $("nav-video").hidden = false; vidRefresh(); sideMore(); }
    if (state.cfg.netcheck) $("netcheck-card").hidden = false;
    await loadModels();
    if (state.cfg.mcp) loadTools();
    loadSkills();
    pollCluster(true);
    setInterval(pollCluster, 5000);
    startLive();
    renderPA(true);            // the agents by name, so "@ops ..." works in the Playground from the start
    renderApprovals();
    addHelpButtons();
    updateNotices();
    loadProjects();
    refreshSideRecent();
    onLive("config", () => loadProjects());
    $("project-select").onchange = async () => {
      const id = $("project-select").value;
      if (state.messages.length && state.session) {
        // a chat belongs to one project: move this one there, or start a new one in it
        const name = id ? (projectById(id) || {}).name : "no project";
        if (await askConfirm("Move this chat to " + (id ? "\u201c" + name + "\u201d" : name) + "?\n\nCancel starts a new chat there instead.", { okLabel: "Move chat", cancelLabel: "Start new chat" })) {
          await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "set_project", id: state.session, project: id || null }) }).catch(() => {});
          setProject(id);
        } else { setProject(id); newChat(); }
      } else setProject(id);
    };
    $("terminal-btn").onclick = () => openTerminal({ session: state.messages.length ? state.session : null, project: state.project || null });
    const deep = location.hash.slice(1);
    if (deep && screens.includes(deep) && deep !== state.screen) go(deep);
    setInterval(() => {
      if (!document.hidden && !state.models.length && ((state.cfg && state.cfg.gateways) || []).length) loadModels();
    }, 15000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        pollCluster();
        if (!state.models.length && ((state.cfg && state.cfg.gateways) || []).length) loadModels();
      }
    });
  })();
})();
