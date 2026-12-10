"""Asynchronous OTLP/HTTP JSON trace exporter (stdlib only).

Streams OpenInference-formatted `chat` and `tool` spans from `traces.py` to an
OpenTelemetry collector or observability backend (Arize Phoenix, Jaeger,
Langfuse, Grafana Tempo, OpenTelemetry Collector `/v1/traces`) when
`cfg["observability"]["otlp_endpoint"]` (or `cfg["otlp_endpoint"]`) is set.

Bounded queue (`max_queue`) and background worker thread ensure that slow or
unreachable collectors never block model turns or tool execution.
"""
import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import traces as tracemod


def normalize_otlp_url(raw):
    url = str(raw or "").strip()
    if not url:
        return ""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    if not parsed.path or parsed.path == "/":
        return url.rstrip("/") + "/v1/traces"
    return url


class OtlpExporter:
    def __init__(self, cfg_fn, version_fn=lambda: "", max_queue=1024, batch_size=32, flush_interval_s=2.0, opener=None):
        self._cfg_fn = cfg_fn
        self._version_fn = version_fn
        self._batch_size = max(1, int(batch_size))
        self._flush_interval = max(0.05, float(flush_interval_s))
        self._opener = opener or urllib.request.urlopen
        self._queue = queue.Queue(maxsize=max(16, int(max_queue)))
        self._lock = threading.Lock()
        self._sending = threading.Lock()        # one batch on its way at a time: flush waits for the worker's
        self._worker = None
        self._stop = threading.Event()
        self.sent = 0
        self.dropped = 0
        self.errors = 0
        self.last_error = None

    def _settings(self):
        cfg = self._cfg_fn() if callable(self._cfg_fn) else (self._cfg_fn or {})
        obs = cfg.get("observability") if isinstance(cfg.get("observability"), dict) else {}
        endpoint = normalize_otlp_url(obs.get("otlp_endpoint") or cfg.get("otlp_endpoint") or "")
        headers = obs.get("otlp_headers") if isinstance(obs.get("otlp_headers"), dict) else {}
        return endpoint, {str(k): str(v) for k, v in headers.items() if k and v is not None}

    def endpoint(self):
        return self._settings()[0]

    def _ensure_worker(self):
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._stop.clear()
                self._worker = threading.Thread(target=self._loop, name="otlp-exporter", daemon=True)
                self._worker.start()

    def enqueue(self, evt, start_worker=True):
        """Convert `evt` into an OpenInference span and queue it without blocking."""
        ep, _ = self._settings()
        if not ep or not isinstance(evt, dict):
            return False
        span = tracemod.openinference(evt)
        if span is None:
            return False
        # a turn's own span is made only when a whole turn is copied out (traces.turn_spans). Sent one by
        # one, a span that named it would name a parent the collector never gets: the turn is its trace id.
        span["parent_span_id"] = ""
        try:
            self._queue.put_nowait(span)
        except queue.Full:
            self.dropped += 1
            return False
        if start_worker:
            self._ensure_worker()
        return True

    def flush(self, timeout=5.0):
        """Send what is queued, in batches, within timeout seconds in all (the app calls it as it leaves).
        Returns how many spans were sent. What could not be sent in the time counts as dropped."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        ep, extra_headers = self._settings()
        # the batch the worker has in hand goes first: it is waited for, never cut across
        if not self._sending.acquire(timeout=max(0.0, deadline - time.monotonic())):
            return 0
        try:
            spans = []
            while True:
                try:
                    spans.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            if not spans or not ep:
                return 0
            exported = 0
            for idx in range(0, len(spans), self._batch_size):
                chunk = spans[idx:idx + self._batch_size]
                left = deadline - time.monotonic()
                if left <= 0:
                    self.dropped += len(spans) - idx
                    break
                if self._send_batch(ep, extra_headers, chunk, timeout=left):
                    exported += len(chunk)
            return exported
        finally:
            self._sending.release()

    def _send_batch(self, endpoint, extra_headers, spans, timeout=5.0):
        version = str(self._version_fn() or "") if callable(self._version_fn) else ""
        payload = tracemod.otlp(spans, version=version)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        headers.update(extra_headers or {})
        req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
        try:
            with self._opener(req, timeout=timeout) as resp:
                resp.read()
            self.sent += len(spans)
            self.last_error = None
            return True
        except Exception as e:   # noqa: BLE001
            self.errors += 1
            self.dropped += len(spans)           # they are not sent again: lost, and counted as lost
            self.last_error = "%s: %s" % (type(e).__name__, str(e)[:200])
            return False

    def _loop(self):
        while not self._stop.is_set():
            try:
                first = self._queue.get(timeout=self._flush_interval)
            except queue.Empty:
                continue
            batch = [first]
            while len(batch) < self._batch_size:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            ep, headers = self._settings()
            if ep and batch:
                with self._sending:
                    self._send_batch(ep, headers, batch)

    def stop(self):
        self._stop.set()

    def status(self):
        ep, _ = self._settings()
        return {
            "enabled": bool(ep),
            "endpoint": ep,
            "queued": self._queue.qsize(),
            "sent": self.sent,
            "dropped": self.dropped,
            "errors": self.errors,
            "last_error": self.last_error,
        }
