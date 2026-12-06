// Safe GFM Markdown DOM renderer (tables, fenced code, headings, lists, blockquotes, links).
import { el } from "./dom.js";

export function splitTableCells(line) {
  let s = String(line || "").trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "\\" && i + 1 < s.length && s[i + 1] === "|") {
      cur += "|";
      i += 1;
    } else if (s[i] === "|") {
      cells.push(cur.trim());
      cur = "";
    } else {
      cur += s[i];
    }
  }
  cells.push(cur.trim());
  return cells;
}

export function safeHref(url) {
  try {
    const parsed = new URL(String(url || ""), window.location.origin);
    if (parsed.protocol === "http:" || parsed.protocol === "https:" || parsed.protocol === "mailto:") {
      return parsed.href;
    }
  } catch (_) {}
  return null;
}

export function renderInline(parent, text, opts = {}) {
  const re = /`([^`]+)`|\*\*([^*]+)\*\*|~~([^~]+)~~|\*([^*\n]+)\*|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let pos = 0;
  let m;
  const s = String(text || "");
  while ((m = re.exec(s))) {
    if (m.index > pos) parent.appendChild(document.createTextNode(s.slice(pos, m.index)));
    if (m[1] !== undefined) {
      parent.appendChild(el("code", { text: m[1] }));
    } else if (m[2] !== undefined) {
      parent.appendChild(el("strong", { text: m[2] }));
    } else if (m[3] !== undefined) {
      parent.appendChild(el("del", { text: m[3] }));
    } else if (m[4] !== undefined) {
      parent.appendChild(el("em", { text: m[4] }));
    } else if (m[5] !== undefined) {
      const href = safeHref(m[6]);
      if (href) {
        const a = el("a", {
          href,
          target: "_blank",
          rel: "noopener noreferrer",
          text: m[5],
        });
        if (typeof opts.onLink === "function") {
          a.onclick = (ev) => { ev.preventDefault(); opts.onLink(href); };
        }
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(m[0]));
      }
    }
    pos = re.lastIndex;
  }
  if (pos < s.length) parent.appendChild(document.createTextNode(s.slice(pos)));
}

export function renderMarkdown(rawText, opts = {}) {
  const frag = document.createDocumentFragment();
  const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
  const isSepRow = (ln) => {
    if (!ln || !ln.includes("|")) return false;
    const cells = splitTableCells(ln);
    return cells.length >= 1 && cells.every((c) => /^:?-{3,}:?$/.test(c));
  };
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    if (!ln.trim()) { i += 1; continue; }
    const fence = ln.match(/^(\s*)(`{3,}|~{3,})\s*([^\s`~]*)/);
    if (fence) {
      const marker = fence[2];
      const lang = fence[3] || "code";
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trimStart().startsWith(marker)) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      const body = codeLines.join("\n");
      if (typeof opts.onCodeBlock === "function") {
        frag.appendChild(opts.onCodeBlock(lang, body));
      } else {
        frag.appendChild(el("pre", {}, el("code", { className: "lang-" + lang, text: body })));
      }
      continue;
    }
    const hm = ln.match(/^(#{1,4})\s+(.+)$/);
    if (hm) {
      const h = el("h" + hm[1].length);
      renderInline(h, hm[2].trim(), opts);
      frag.appendChild(h);
      i += 1;
      continue;
    }
    if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(ln)) {
      frag.appendChild(el("hr"));
      i += 1;
      continue;
    }
    if (ln.includes("|") && i + 1 < lines.length && isSepRow(lines[i + 1])) {
      const headers = splitTableCells(ln);
      const aligns = splitTableCells(lines[i + 1]).map((c) =>
        c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : ""
      );
      const table = el("table", { className: "md-table" });
      const trH = el("tr");
      headers.forEach((cell, idx) => {
        const th = el("th", aligns[idx] ? { style: { textAlign: aligns[idx] } } : {});
        renderInline(th, cell, opts);
        trH.appendChild(th);
      });
      table.appendChild(el("thead", {}, trH));
      const tbody = el("tbody");
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const rowCells = splitTableCells(lines[i]);
        const tr = el("tr");
        for (let c = 0; c < headers.length; c++) {
          const td = el("td", aligns[c] ? { style: { textAlign: aligns[c] } } : {});
          renderInline(td, rowCells[c] !== undefined ? rowCells[c] : "", opts);
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
        i += 1;
      }
      table.appendChild(tbody);
      frag.appendChild(el("div", { className: "md-table-wrap" }, table));
      continue;
    }
    if (/^\s*>\s?/.test(ln)) {
      const bqLines = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        bqLines.push(lines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      const bq = el("blockquote");
      renderInline(bq, bqLines.join("\n"), opts);
      frag.appendChild(bq);
      continue;
    }
    if (/^\s*(?:[-*+]|\d+\.)\s+/.test(ln)) {
      const ordered = /^\s*\d+\.\s+/.test(ln);
      const list = el(ordered ? "ol" : "ul");
      while (i < lines.length && (ordered ? /^\s*\d+\.\s+/ : /^\s*[-*+]\s+/).test(lines[i])) {
        const li = el("li");
        renderInline(li, lines[i].replace(ordered ? /^\s*\d+\.\s+/ : /^\s*[-*+]\s+/, ""), opts);
        list.appendChild(li);
        i += 1;
      }
      frag.appendChild(list);
      continue;
    }
    const para = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(\s*)(`{3,}|~{3,})/.test(lines[i]) &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i]) &&
      !/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i]) &&
      !(lines[i].includes("|") && i + 1 < lines.length && isSepRow(lines[i + 1]))
    ) {
      para.push(lines[i]);
      i += 1;
    }
    const p = el("p");
    para.forEach((pl, idx) => {
      if (idx > 0) p.appendChild(el("br"));
      renderInline(p, pl, opts);
    });
    frag.appendChild(p);
  }
  return frag;
}
