// External Local API Gateway card (OpenAI /v1/chat/completions + Anthropic /v1/messages + scoped sk-bb-* keys).
import { el, clear, copyText } from "./dom.js";
import { apiJson, createSeqGuard } from "./api.js";
import { askConfirm, showNotice } from "./dialogs.js";

const loadSeq = createSeqGuard();

function snippetRow(label, codeText) {
  const copyBtn = el("button", {
    type: "button",
    className: "ghost-btn",
    style: "font-size:11.5px;padding:3px 9px",
    text: "Copy",
  });
  copyBtn.onclick = () => copyText(codeText, copyBtn);
  return el(
    "div",
    { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap" },
    el("span", { className: "hint", style: "min-width:110px", text: label }),
    el("code", {
      className: "mono",
      style: "font-size:11.5px;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel-2);flex:1;min-width:220px;overflow-wrap:anywhere",
      text: codeText,
    }),
    copyBtn
  );
}

export async function mount(container, revealedKey = null) {
  if (!container) return;
  const seq = loadSeq.next();
  let r;
  try { r = await apiJson("/api/client-keys"); } catch (e) { r = { ok: false, data: {}, error: e.message }; }
  if (!loadSeq.isCurrent(seq)) return;
  clear(container);

  const origin = window.location.origin || "http://127.0.0.1:8765";
  const keys = (r.ok && Array.isArray(r.data.keys)) ? r.data.keys : [];
  const card = el("div", { className: "card", style: "gap:10px" });

  card.appendChild(
    el(
      "div",
      { className: "skill-head" },
      el(
        "div",
        { className: "skill-id" },
        el("b", { text: "Local API gateway for external tools" }),
        el("span", {
          className: "src mono",
          text: "OpenAI /v1/chat/completions \u00b7 Anthropic /v1/messages \u00b7 virtual roles (role:big, role:fast, role:thinking, auto)",
        })
      ),
      el(
        "span",
        { className: "pill", style: "flex:none;white-space:nowrap" },
        el("span", { className: "d" }),
        el("span", { className: "pt", text: !r.ok ? "keys not read" : keys.length + (keys.length === 1 ? " client key" : " client keys") })
      )
    )
  );
  if (!r.ok) {
    // not "0 client keys": the keys that exist still work
    card.appendChild(el("div", { className: "hint", style: "color:var(--err)", text: "The client keys could not be read: " + (r.error || "no answer") + "." }));
  }

  card.appendChild(
    el("div", {
      className: "hint",
      text: "Point Claude Code, Cursor, Continue, Aider, or any OpenAI / Anthropic SDK at ByteBunker. Scoped client keys (sk-bb-\u2026) grant inference on /v1/* only and never expose admin, terminal, or config routes.",
    })
  );

  const sampleKey = (revealedKey && revealedKey.token) ? revealedKey.token : "sk-bb-your-key";
  card.appendChild(snippetRow("OpenAI SDK / tools", `OPENAI_BASE_URL=${origin}/v1 OPENAI_API_KEY=${sampleKey}`));
  card.appendChild(snippetRow("Claude Code", `ANTHROPIC_BASE_URL=${origin} ANTHROPIC_API_KEY=${sampleKey} claude --model role:big`));

  if (revealedKey && revealedKey.token) {
    const copyNew = el("button", { type: "button", className: "solid-btn", text: "Copy key" });
    copyNew.onclick = () => copyText(revealedKey.token, copyNew);
    card.appendChild(
      el(
        "div",
        {
          style: "padding:10px 12px;border:1px solid var(--accent, var(--line-2));border-radius:8px;background:var(--panel-2);display:flex;flex-direction:column;gap:6px",
        },
        el("b", { style: "font-size:12.5px", text: `New key "${revealedKey.name}" (copy now \u2014 shown once)` }),
        el(
          "div",
          { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" },
          el("code", { className: "mono", style: "font-size:12px;word-break:break-all;flex:1", text: revealedKey.token }),
          copyNew
        )
      )
    );
  }

  if (keys.length) {
    const list = el("div", { style: "display:flex;flex-direction:column;gap:6px" });
    for (const k of keys) {
      const revokeBtn = el("button", {
        type: "button",
        className: "ghost-btn danger",
        style: "font-size:11.5px;padding:3px 9px",
        text: "Revoke",
      });
      revokeBtn.onclick = async () => {
        if (!(await askConfirm(`Revoke client key "${k.name}" (${k.prefix}\u2026)?`, { danger: true, okLabel: "Revoke" }))) return;
        const del = await apiJson("/api/client-keys", { body: { action: "revoke", id: k.id } });
        if (!del.ok) { await showNotice(del.error || "Could not revoke key"); return; }
        mount(container);
      };
      const used = k.last_used ? " \u00b7 last used " + new Date(k.last_used * 1000).toLocaleString() : " \u00b7 never used";
      list.appendChild(
        el(
          "div",
          {
            style: "display:flex;align-items:center;gap:8px;padding:6px 10px;border:1px solid var(--line);border-radius:7px;flex-wrap:wrap",
          },
          el("b", { style: "font-size:12.5px", text: k.name }),
          el("span", { className: "mono hint", style: "flex:1", text: `${k.prefix}\u2026${used}` }),
          revokeBtn
        )
      );
    }
    card.appendChild(list);
  }

  const nameInput = el("input", {
    type: "text",
    className: "text-input",
    placeholder: "Key label (e.g. claude-code, cursor, aider)",
    style: "flex:1;min-width:180px",
  });
  const createBtn = el("button", { type: "button", className: "solid-btn", text: "Create client key" });
  const statusHint = el("span", { className: "hint" });
  createBtn.onclick = async () => {
    const label = nameInput.value.trim() || "local-tool";
    createBtn.disabled = true;
    statusHint.textContent = "creating\u2026";
    const res = await apiJson("/api/client-keys", { body: { action: "create", name: label } });
    createBtn.disabled = false;
    if (!res.ok) {
      statusHint.textContent = res.error || "Failed";
      return;
    }
    nameInput.value = "";
    mount(container, res.data.key || null);
  };
  nameInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); createBtn.click(); }
  });
  card.appendChild(
    el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, nameInput, createBtn, statusHint)
  );

  container.appendChild(card);
}
