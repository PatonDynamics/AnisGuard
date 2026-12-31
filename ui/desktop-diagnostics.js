/* Early, bounded diagnostics for the native AnisGuard WebView. */
(() => {
  "use strict";

  const MAX_ENTRIES = 100;
  const MAX_TEXT = 512;
  const entries = [];
  let sequence = 0;
  let dropped = 0;
  const startedAt = Date.now();
  const coverage = {
    bootstrap: "installed-before-app-script",
    workers: "not-captured",
    nativeWebViewErrors: "not-captured",
    preBootstrapErrors: "not-captured",
    resourceBodiesOrHeaders: false,
    objectValues: "omitted-without-invoking-getters",
  };

  function redact(value) {
    return String(value)
      .slice(0, MAX_TEXT * 2)
      .replace(
        /(\b(?:(?:access|refresh)[_-]?token|client[_-]?secret|password|passwd|token|secret|authorization|cookie|api[_-]?key)\b["']?\s*[:=]\s*)[\s\S]*$/gi,
        "$1[redacted]",
      )
      .replace(
        /(\b(?:(?:access|refresh)[_-]?token|client[_-]?secret|password|passwd|token|secret|authorization|cookie|api[_-]?key)\b\s+)[\s\S]*$/gi,
        "$1[redacted]",
      )
      .replace(/\bBearer\s+[A-Za-z0-9._~+/-]+=*/gi, "Bearer [redacted]")
      .replace(
        /([?&](?:token|key|password|secret|auth|code)=)[^&#\s]*/gi,
        "$1[redacted]",
      )
      .slice(0, MAX_TEXT);
  }

  function safeValue(value) {
    if (typeof value === "string") return redact(value);
    if (
      value === null ||
      ["number", "boolean", "undefined"].includes(typeof value)
    )
      return String(value);
    if (typeof value === "object") {
      return "[object values omitted]";
    }
    return `[${typeof value}]`;
  }

  function record(kind, values) {
    // Redact after joining too: console.error('token', secret) is common.
    const text = redact(values.slice(0, 16).map(safeValue).join(" "));
    const item = Object.freeze({
      sequence: ++sequence,
      time_ms: Math.max(0, Date.now() - startedAt),
      kind,
      text,
    });
    if (entries.length === MAX_ENTRIES) {
      entries.shift();
      dropped += 1;
    }
    entries.push(item);
  }

  for (const level of ["log", "warn", "error"]) {
    const original = console[level].bind(console);
    console[level] = (...args) => {
      try {
        record(`console.${level}`, args);
      } catch {
        /* silent-fallback-allow: diagnostics console hook must not recurse or break caller */
      }
      return original(...args);
    };
  }

  addEventListener(
    "error",
    (event) => {
      if (event.target && event.target !== window) {
        const target = event.target;
        const url =
          typeof target.src === "string"
            ? safeResourceUrl(target.src)
            : typeof target.href === "string"
              ? safeResourceUrl(target.href)
              : "";
        record("resource.error", [
          target.tagName || "resource",
          url || "load failed",
        ]);
        return;
      }
      record("window.error", [
        event.message || "script error",
        event.filename || "",
        event.lineno || "",
      ]);
    },
    true,
  );

  addEventListener("unhandledrejection", (event) => {
    record("unhandledrejection", [event.reason]);
  });

  function safeResourceUrl(value) {
    try {
      const url = new URL(value, location.href);
      if (url.origin !== location.origin)
        return `${url.origin}/[external-resource]`;
      return `${url.origin}${url.pathname}`.slice(0, MAX_TEXT);
    } catch {
      return "[resource URL omitted]";
    }
  }

  function snapshotConsole(limit = 100) {
    const bounded = Number.isInteger(limit)
      ? Math.max(1, Math.min(100, limit))
      : 100;
    let resources = [];
    try {
      resources = performance
        .getEntriesByType("resource")
        .slice(-bounded)
        .map((entry) => ({
          name: safeResourceUrl(entry.name),
          duration_ms: Math.round(entry.duration),
          transfer_bytes: Number.isFinite(entry.transferSize)
            ? entry.transferSize
            : null,
          failed: entry.responseEnd === 0,
        }));
    } catch {
      /* silent-fallback-allow: unsupported timing API yields empty resource rows */
    }
    return Object.freeze({
      entries: entries.slice(-bounded).map((entry) => ({ ...entry })),
      resource_timings: resources,
      dropped_entries: dropped,
      started_at_ms: startedAt,
      coverage: { ...coverage },
    });
  }

  const api = Object.freeze({ snapshotConsole });
  Object.defineProperty(window, "__ANISGUARD_DESKTOP_DIAGNOSTICS__", {
    value: api,
    enumerable: false,
    writable: false,
    configurable: false,
  });
})();
