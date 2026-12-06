// Safe zero-build DOM helpers (no innerHTML).

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  if (attrs && typeof attrs === "object") {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "className" || k === "class") node.className = String(v);
      else if (k === "text") node.textContent = String(v);
      else if (k === "style" && typeof v === "string") node.style.cssText = v;
      else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
      else if (k === "dataset" && typeof v === "object") {
        for (const [dk, dv] of Object.entries(v)) {
          if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
        }
      } else if (k.startsWith("on") && typeof v === "function") {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (k === "hidden" || k === "disabled" || k === "checked" || k === "readOnly") {
        node[k] = Boolean(v);
      } else if (k in node && k !== "list" && k !== "form") {
        try { node[k] = v; } catch (_) { node.setAttribute(k, String(v)); }
      } else {
        node.setAttribute(k, v === true ? "" : String(v));
      }
    }
  }
  appendChildren(node, children);
  return node;
}

export function appendChildren(parent, children) {
  for (const child of children) {
    if (child === undefined || child === null || child === false) continue;
    if (Array.isArray(child)) appendChildren(parent, child);
    else if (child instanceof Node) parent.appendChild(child);
    else parent.appendChild(document.createTextNode(String(child)));
  }
  return parent;
}

export function clear(node) {
  if (node) node.replaceChildren();
  return node;
}

export async function copyText(value, buttonEl, doneText = "Copied") {
  try {
    await navigator.clipboard.writeText(String(value || ""));
    if (buttonEl) {
      const prev = buttonEl.textContent;
      buttonEl.textContent = doneText;
      setTimeout(() => { buttonEl.textContent = prev; }, 1400);
    }
    return true;
  } catch (_) {
    return false;
  }
}
