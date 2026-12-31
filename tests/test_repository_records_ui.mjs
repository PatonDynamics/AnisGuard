import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const moduleUrl = pathToFileURL(path.resolve("ui/repository-records.js")).href;

class Element {
  constructor(id) {
    this.id = id;
    this.value = "";
    this.checked = false;
    this.disabled = false;
    this.hidden = false;
    this.textContent = "";
    this.innerHTML = "";
    this.listeners = new Map();
    this.attributes = {};
  }

  addEventListener(name, callback) {
    const callbacks = this.listeners.get(name) || [];
    callbacks.push(callback);
    this.listeners.set(name, callbacks);
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
  }

  appendChild(child) {
    this.children ||= [];
    this.children.push(child);
  }

  querySelector() {
    return { addEventListener() {} };
  }

  scrollIntoView() {}

  async emit(name, event = {}) {
    for (const callback of this.listeners.get(name) || [])
      await callback(event);
  }
}

async function harness(fetchImpl) {
  const elements = new Map();
  const documentListeners = new Map();
  const ids = [
    "active-project-select",
    "repository-records-panel",
    "repository-records-open",
    "repository-records-close",
    "repository-records-message",
    "repository-records-scope",
    "repository-records-tier",
    "repository-records-kind",
    "repository-records-status",
    "repository-records-pending",
    "repository-records-search-input",
    "repository-records-list",
    "repository-records-page-info",
    "repository-records-prev",
    "repository-records-next",
    "repository-records-detail",
    "repository-records-detail-content",
    "repository-records-detail-title",
    "repository-records-note-preview",
    "repository-records-apply-note",
    "repository-records-note-ack",
    "repository-records-note-result",
    "rr-note-kind",
    "rr-note-summary",
    "rr-note-evidence",
    "rr-note-confidence",
    "rr-note-next-step",
    "rr-note-reviewer",
    "rr-preview-id",
    "rr-preview-expires",
    "rr-preview-reviewer",
    "rr-preview-arguments",
  ];
  for (const id of ids) elements.set(id, new Element(id));
  elements.get("active-project-select").value = "/repo-a";
  elements.get("repository-records-tier").value = "all";
  elements.get("rr-note-kind").value = "decision";
  elements.get("rr-note-confidence").value = "verified";
  elements.get("rr-note-summary").value = "Keep the renderer";
  elements.get("rr-note-evidence").value = "Observed in the source";
  elements.get("rr-note-reviewer").value = "owner";

  globalThis.document = {
    readyState: "complete",
    getElementById: (id) => elements.get(id) || null,
    createElement: () => new Element("created"),
    addEventListener(name, callback) {
      documentListeners.set(name, callback);
    },
  };
  globalThis.window = {
    __ANISGUARD_TOKEN__: "",
    URLSearchParams,
    URL,
    location: { search: "" },
  };
  globalThis.fetch = fetchImpl;
  const mod = await import(`${moduleUrl}?test=${Math.random()}`);
  return { elements, mod, documentListeners };
}

function response(data) {
  return { ok: true, json: async () => data };
}

test("preview displays exact native arguments and any note edit invalidates its acknowledgement", async () => {
  let applied = 0;
  const preview = {
    preview_id: "preview-1",
    reviewer: "owner",
    expires_at: "2026-10-26T00:00:00Z",
    arguments: {
      repo_scope: "/repo-a",
      kind: "decision",
      summary: "Keep the renderer",
      evidence: "Observed in the source",
      confidence: "verified",
      next_step: "",
    },
  };
  const { elements, mod } = await harness(async (_url, options = {}) => {
    if (JSON.parse(options.body || "{}").preview) applied += 1;
    return response(
      options.method === "POST" && _url.endsWith("/preview")
        ? { preview }
        : { result: { receipt_id: "receipt" } },
    );
  });

  await mod.previewNote();
  assert.equal(elements.get("repository-records-note-preview").hidden, false);
  assert.equal(elements.get("rr-preview-id").textContent, "preview-1");
  assert.notEqual(
    elements.get("rr-preview-expires").textContent,
    "Invalid Date",
  );
  assert.equal(
    JSON.parse(elements.get("rr-preview-arguments").textContent).repo_scope,
    "/repo-a",
  );
  elements.get("repository-records-note-ack").checked = true;
  elements.get("rr-note-summary").value = "Changed after preview";
  await elements.get("rr-note-summary").emit("input");
  assert.equal(elements.get("repository-records-note-preview").hidden, true);
  assert.equal(elements.get("repository-records-note-ack").checked, false);
  await mod.applyNote();
  assert.equal(applied, 0);
});

test("form options use only values accepted by the native checkpoint writer", async () => {
  const html = await fs.readFile("ui/index.html", "utf8");
  const form = html.match(
    /<select id="rr-note-kind">([\s\S]*?)<\/select>[\s\S]*?<select id="rr-note-confidence">([\s\S]*?)<\/select>/,
  );
  assert.ok(form);
  const values = (markup) =>
    [...markup.matchAll(/<option value="([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(values(form[1]), [
    "decision",
    "fix",
    "handoff",
    "blocker",
    "discovery",
  ]);
  assert.deepEqual(values(form[2]), ["verified", "likely", "uncertain"]);
});

test("a delayed browse response for the prior repository is discarded", async () => {
  let resolveA;
  const { elements, mod, documentListeners } = await harness((url) => {
    const scope = new URL(url, "http://local").searchParams.get("repo_scope");
    if (scope === "/repo-a")
      return new Promise((resolve) => {
        resolveA = resolve;
      });
    return Promise.resolve(
      response({
        success: true,
        repo_scope: scope,
        records: [],
        total_count: 0,
        next_offset: null,
      }),
    );
  });

  const oldBrowse = mod.loadRecords(0);
  elements.get("active-project-select").value = "/repo-b";
  await documentListeners.get("anisguard:active-project-changed")();
  resolveA(
    response({
      success: true,
      repo_scope: "/repo-a",
      records: [],
      total_count: 99,
      next_offset: 15,
    }),
  );
  await oldBrowse;
  assert.equal(elements.get("repository-records-scope").textContent, "/repo-b");
  assert.equal(
    elements.get("repository-records-page-info").textContent,
    "0–0 of 0",
  );
});

test("a delayed preview response is discarded after a form edit", async () => {
  let resolvePreview;
  const { elements, mod } = await harness((url) => {
    if (url.endsWith("/preview")) {
      return new Promise((resolve) => {
        resolvePreview = resolve;
      });
    }
    return Promise.resolve(response({}));
  });
  const pending = mod.previewNote();
  elements.get("rr-note-evidence").value = "Edited while preview was pending";
  await elements.get("rr-note-evidence").emit("input");
  resolvePreview(response({ preview: { preview_id: "stale", arguments: {} } }));
  await pending;
  assert.equal(elements.get("repository-records-note-preview").hidden, true);
  assert.equal(elements.get("repository-records-apply-note").disabled, true);
});

test("native query pages use the exact cursor and original search tier", async () => {
  const calls = [];
  const { elements, mod } = await harness(async (url, options = {}) => {
    calls.push({ url, options });
    return response({
      success: true,
      records: Array.from({ length: 20 }, (_, i) => ({ record_id: `r-${i}` })),
      total_count: 45,
      offset: options.method === "POST" ? 0 : 20,
      limit: 20,
      next_offset: options.method === "POST" ? 20 : 40,
      native_acknowledgement: { operation_success: true },
    });
  });
  elements.get("repository-records-search-input").value = "renderer";
  await mod.runNativeQuery();
  assert.equal(elements.get("repository-records-next").disabled, false);
  assert.equal(
    elements.get("repository-records-page-info").textContent,
    "1–20 of 45",
  );
  await elements.get("repository-records-next").emit("click");
  const params = new URL(calls[1].url, "http://local").searchParams;
  assert.equal(params.get("offset"), "20");
  assert.equal(params.get("tier"), "episodic");
  assert.equal(params.get("query"), "renderer");
  assert.equal(params.get("limit"), "20");
  await elements.get("repository-records-prev").emit("click");
  assert.equal(
    new URL(calls[2].url, "http://local").searchParams.get("offset"),
    "0",
  );
});

test("a late browse cannot overwrite a newer native search in the same repository", async () => {
  let resolveBrowse;
  const { elements, mod } = await harness((_url, options = {}) => {
    if (options.method === "POST")
      return Promise.resolve(
        response({
          records: [],
          total_count: 0,
          offset: 0,
          next_offset: null,
          native_acknowledgement: { operation_success: true },
        }),
      );
    return new Promise((resolve) => {
      resolveBrowse = resolve;
    });
  });
  const oldBrowse = mod.loadRecords(0);
  elements.get("repository-records-search-input").value = "renderer";
  await mod.runNativeQuery();
  resolveBrowse(response({ records: [], total_count: 99, next_offset: 15 }));
  await oldBrowse;
  assert.equal(
    elements.get("repository-records-page-info").textContent,
    "0–0 of 0",
  );
});
