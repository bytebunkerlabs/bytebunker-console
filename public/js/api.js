// Zero-build API client, SSE reader, and sequence cancellation guard.

export function createSeqGuard() {
  let current = 0;
  return {
    next() { current += 1; return current; },
    isCurrent(seq) { return seq === current; },
    invalidate() { current += 1; },
  };
}

export async function apiJson(path, opts = {}) {
  const init = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: { ...(opts.headers || {}) } };
  if (opts.signal) init.signal = opts.signal;
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
  }
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch (_) { data = {}; }
  if (res.status === 401 && data && data.locked) {
    const locked = document.getElementById("locked");
    if (locked) locked.hidden = false;
  }
  const error = (!res.ok || (data && data.error)) ? ((data && data.error) || ("HTTP " + res.status)) : null;
  return { ok: res.ok && !error, status: res.status, data: data || {}, error };
}

export async function readSseFrames(response, onFrame, signal) {
  if (!response.body) return;
  const reader = response.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  let eventType = "message";
  let dataLines = [];
  const abortHandler = () => { try { reader.cancel(); } catch (_) {} };
  if (signal) signal.addEventListener("abort", abortHandler, { once: true });
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).replace(/\r$/, "");
        buf = buf.slice(nl + 1);
        if (!line) {
          if (dataLines.length) {
            const raw = dataLines.join("\n");
            let parsed = raw;
            try { parsed = JSON.parse(raw); } catch (_) {}
            onFrame({ event: eventType, data: parsed, raw });
          }
          eventType = "message";
          dataLines = [];
        } else if (line.startsWith("event:")) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).replace(/^ /, ""));
        }
      }
    }
  } finally {
    if (signal) signal.removeEventListener("abort", abortHandler);
  }
}
