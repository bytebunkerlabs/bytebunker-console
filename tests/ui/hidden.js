const { chromium } = require("playwright-core");
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto((process.env.BB_UI_BASE || "http://127.0.0.1:18797") + "/");
  await page.waitForTimeout(1500);
  const leaks = new Set();
  for (const s of ["playground", "sessions", "projects", "agents", "workflows", "jobs", "gateways", "models", "recipes", "evals", "cluster", "settings", "usage", "traces", "health", "audit", "skills", "plugins", "mcp"]) {
    await page.evaluate((n) => { const b = document.querySelector('[data-nav="' + n + '"]'); if (b) b.click(); }, s).catch(() => {});
    await page.waitForTimeout(400);
    const found = await page.evaluate(() => [...document.querySelectorAll("[hidden]")]
      .filter((el) => getComputedStyle(el).display !== "none")
      .map((el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.split(" ")[0] : "")));
    found.forEach((f) => leaks.add(s + ": " + f));
  }
  console.log([...leaks].join("\n") || "ok    no hidden element is visible");
  await browser.close();
  process.exit(leaks.size ? 1 : 0);
})();
