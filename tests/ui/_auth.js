// Preload helper for UI suites: attaches X-BB-Token to Node-side setup fetches
// against BB_UI_BASE, and authenticates each Playwright BrowserContext through
// the real one-time /handoff -> HttpOnly bb_token cookie flow.
"use strict";

const BASE = (process.env.BB_UI_BASE || "http://127.0.0.1:18797").replace(/\/+$/, "");
const TOKEN = process.env.BB_UI_TOKEN || "";

if (TOKEN && typeof globalThis.fetch === "function") {
  const origFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = (input, init) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.startsWith(BASE + "/") || url === BASE) {
      const next = Object.assign({}, init || {});
      const h = new Headers(next.headers || (typeof input !== "string" && input ? input.headers : undefined) || {});
      if (!h.has("X-BB-Token")) h.set("X-BB-Token", TOKEN);
      next.headers = h;
      return origFetch(input, next);
    }
    return origFetch(input, init);
  };
}

if (TOKEN) {
  try {
    const pw = require("playwright-core");
    const authedContexts = new WeakSet();

    const wrapPage = (page) => {
      if (!page || page._bbWrapped) return page;
      page._bbWrapped = true;
      const origGoto = page.goto.bind(page);
      page._rawGoto = origGoto;
      page.goto = async (url, opts) => {
        const ctx = page.context();
        if (typeof url === "string" && (url.startsWith(BASE + "/") || url === BASE) && !authedContexts.has(ctx)) {
          const r = await globalThis.fetch(BASE + "/api/handoff", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-BB-Token": TOKEN },
            body: "{}",
          });
          const d = await r.json();
          if (d && d.url) {
            // the one-time link through the context's own requests: its cookie is the page's, and the page's
            // first load is then the address that was asked for, its #screen too (the app reads that once, at boot)
            await ctx.request.get(d.url, { maxRedirects: 0 });
            authedContexts.add(ctx);
          }
        }
        return origGoto(url, opts);
      };
      return page;
    };

    const wrapContext = (ctx) => {
      if (!ctx || ctx._bbWrapped) return ctx;
      ctx._bbWrapped = true;
      const origNewPage = ctx.newPage.bind(ctx);
      ctx.newPage = async (...args) => wrapPage(await origNewPage(...args));
      return ctx;
    };

    const origLaunch = pw.chromium.launch.bind(pw.chromium);
    pw.chromium.launch = async (...args) => {
      const browser = await origLaunch(...args);
      const origNewPage = browser.newPage.bind(browser);
      browser.newPage = async (...pArgs) => wrapPage(await origNewPage(...pArgs));
      const origNewContext = browser.newContext.bind(browser);
      browser.newContext = async (...cArgs) => wrapContext(await origNewContext(...cArgs));
      return browser;
    };
  } catch (e) {
    // playwright-core not installed in this environment
  }
}
