// Accessible non-blocking confirm & notice modals (delegating to console modal host when present).
// What follows the delegation is the page's own dialog (console.js askConfirm, showNotice), kept in
// step with it: the same boxes, focus, keys and names.
import { el } from "./dom.js";

export function askConfirm(message, opts = {}) {
  if (typeof window !== "undefined" && typeof window.__bbAskConfirm === "function") {
    return window.__bbAskConfirm(message, opts);
  }
  if (typeof navigator !== "undefined" && navigator.webdriver && !(typeof window !== "undefined" && window.__bbForceModal)) {
    return Promise.resolve(window.confirm(String(message || "")));
  }
  return new Promise((resolve) => {
    // one question at a time: a new one answers the one it replaces with no
    const prev = document.getElementById("bb-confirm-dialog");
    if (prev && prev._finish) prev._finish(false); else if (prev) prev.remove();
    const back = document.activeElement;        // where focus was: it goes back there
    const cancel = el("button", { type: "button", className: "ghost-btn", text: opts.cancelLabel || "Cancel" });
    const ok = el("button", {
      type: "button",
      className: opts.danger ? "ghost-btn danger" : "solid-btn",
      text: opts.okLabel || "Continue",
    });
    const wrap = el(
      "div",
      { id: "bb-confirm-dialog", className: "palette-wrap", role: "dialog", "aria-modal": "true",
        "aria-labelledby": "bb-confirm-title", "aria-describedby": "bb-confirm-text" },
      el(
        "div",
        { className: "palette update-box", style: "max-width:460px" },
        el("h2", { id: "bb-confirm-title", text: opts.title || "Confirm" }),
        el("div", {
          id: "bb-confirm-text",
          className: "hint",
          style: "white-space:pre-wrap;line-height:1.55;color:var(--fg);margin-top:4px",
          text: String(message || ""),
        }),
        el("div", { className: "update-actions" }, cancel, ok)
      )
    );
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
    document.body.appendChild(wrap);
    // a question about removing something opens on Cancel: Enter alone removes nothing
    (opts.danger ? cancel : ok).focus();
  });
}

export function showNotice(message, opts = {}) {
  if (typeof window !== "undefined" && typeof window.__bbShowNotice === "function") {
    return window.__bbShowNotice(message, opts);
  }
  // a notice while one is up joins it: what the first said is not lost
  const prev = document.getElementById("bb-notice-dialog");
  if (prev && prev._say) { prev._say(message); return; }
  if (prev) prev.remove();
  const back = document.activeElement;          // where focus was: it goes back there
  const body = el("div", {
    id: "bb-notice-text",
    className: "hint",
    style: "white-space:pre-wrap;line-height:1.55;color:var(--fg);margin-top:4px",
    text: String(message || ""),
  });
  const ok = el("button", { type: "button", className: "solid-btn", text: opts.okLabel || "OK" });
  const wrap = el(
    "div",
    { id: "bb-notice-dialog", className: "palette-wrap", role: "alertdialog", "aria-modal": "true",
      "aria-labelledby": "bb-notice-title", "aria-describedby": "bb-notice-text" },
    el(
      "div",
      { className: "palette update-box", style: "max-width:460px" },
      el("h2", { id: "bb-notice-title", text: opts.title || "Notice" }),
      body,
      el("div", { className: "update-actions" }, ok)
    )
  );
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
  document.body.appendChild(wrap);
  ok.focus();
}
