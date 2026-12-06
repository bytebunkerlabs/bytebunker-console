// Accessible non-blocking confirm & notice modals (delegating to console modal host when present).
import { el } from "./dom.js";

export function askConfirm(message, opts = {}) {
  if (typeof window !== "undefined" && typeof window.__bbAskConfirm === "function") {
    return window.__bbAskConfirm(message, opts);
  }
  if (typeof navigator !== "undefined" && navigator.webdriver && !(typeof window !== "undefined" && window.__bbForceModal)) {
    return Promise.resolve(window.confirm(String(message || "")));
  }
  return new Promise((resolve) => {
    const prevFocus = document.activeElement;
    const back = el("div", { className: "modal-back", role: "dialog", "aria-modal": "true" });
    const card = el("div", { className: "modal confirm-modal" });
    if (opts.title) card.appendChild(el("div", { className: "modal-title", text: opts.title }));
    card.appendChild(el("div", { className: "confirm-msg", text: String(message || "") }));
    const cancelBtn = el("button", { type: "button", className: "ghost-btn", text: opts.cancelLabel || "Cancel" });
    const okBtn = el("button", {
      type: "button",
      className: opts.danger ? "ghost-btn danger" : "solid-btn",
      text: opts.okLabel || "Confirm",
    });
    const acts = el("div", { className: "confirm-actions" }, cancelBtn, okBtn);
    card.appendChild(acts);
    back.appendChild(card);
    const finish = (val) => {
      document.removeEventListener("keydown", onKey, true);
      back.remove();
      if (prevFocus && typeof prevFocus.focus === "function") {
        try { prevFocus.focus(); } catch (_) {}
      }
      resolve(val);
    };
    const onKey = (ev) => {
      if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); finish(false); }
      else if (ev.key === "Enter" && document.activeElement !== cancelBtn) { ev.preventDefault(); ev.stopPropagation(); finish(true); }
    };
    document.addEventListener("keydown", onKey, true);
    cancelBtn.onclick = () => finish(false);
    okBtn.onclick = () => finish(true);
    back.onclick = (ev) => { if (ev.target === back) finish(false); };
    document.body.appendChild(back);
    (opts.danger ? cancelBtn : okBtn).focus();
  });
}

export function showNotice(message, opts = {}) {
  if (typeof window !== "undefined" && typeof window.__bbShowNotice === "function") {
    return window.__bbShowNotice(message, opts);
  }
  return new Promise((resolve) => {
    const prevFocus = document.activeElement;
    const back = el("div", { className: "modal-back", role: "alertdialog", "aria-modal": "true" });
    const card = el("div", { className: "modal confirm-modal" });
    if (opts.title) card.appendChild(el("div", { className: "modal-title", text: opts.title }));
    card.appendChild(el("div", { className: "confirm-msg", text: String(message || "") }));
    const okBtn = el("button", { type: "button", className: "solid-btn", text: opts.okLabel || "OK" });
    card.appendChild(el("div", { className: "confirm-actions" }, okBtn));
    back.appendChild(card);
    const finish = () => {
      document.removeEventListener("keydown", onKey, true);
      back.remove();
      if (prevFocus && typeof prevFocus.focus === "function") {
        try { prevFocus.focus(); } catch (_) {}
      }
      resolve();
    };
    const onKey = (ev) => {
      if (ev.key === "Escape" || ev.key === "Enter") { ev.preventDefault(); ev.stopPropagation(); finish(); }
    };
    document.addEventListener("keydown", onKey, true);
    okBtn.onclick = finish;
    back.onclick = (ev) => { if (ev.target === back) finish(); };
    document.body.appendChild(back);
    okBtn.focus();
  });
}
