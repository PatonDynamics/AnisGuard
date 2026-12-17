const test = require("node:test");
const assert = require("node:assert/strict");

async function analyze(source, changes = {}) {
  const { analyzeRea } = await import("../dist/rea-analysis.js");
  return analyzeRea({
    path: "fixture.ts", source, maxAstNodes: 80_000, maxFacts: 2_000,
    analysisDeadline: Date.now() + 10_000, ...changes,
  });
}

test("pinned REA projects real Electron aliases, IPC channels and application paths", async () => {
  const report = await analyze(`
    import { ipcMain as main, ipcRenderer as renderer, BrowserWindow, contextBridge } from "electron";
    main.handle("lens:ping", (event) => {
      if (event.senderFrame.url.startsWith("file://")) return "PRIVATE_HANDLER_BODY";
      return null;
    });
    renderer.invoke("lens:ping");
    new BrowserWindow({ webPreferences: { preload: "./preload.js" } });
    contextBridge.exposeInMainWorld("api", { ping: () => renderer.invoke("lens:ping"), nested: { ready: true } });
    router.get("/users", () => null);
    router.route("/defined-route");
    const page = { path: "/profile" };
    fetch("https://operator:password@example.test/users?token=private#fragment");
    localStorage.setItem("preferences", "PRIVATE_STORED_VALUE");
  `);
  assert.equal(report.applicationAnalysis.engine, "rea-static");
  assert.equal(report.applicationAnalysis.pin, "e55ef7213515ba204c3d88a4487b4ee6a2773b06");
  assert.ok(report.applicationAnalysis.inspectedSteps > 0);
  const ipc = report.facts.filter(fact => fact.category === "ipc");
  assert.ok(ipc.some(fact => fact.name === "ipcMain.handle" && fact.value === "lens:ping" && fact.metadata.handlerLine > 0));
  assert.ok(ipc.some(fact => fact.name === "ipcRenderer.invoke" && fact.metadata.receiverIdentity === "electron-module"));
  assert.ok(report.facts.some(fact => fact.category === "browser-window" && fact.value === "./preload.js"));
  assert.ok(report.facts.some(fact => fact.category === "bridge-member" && fact.name === "nested.ready"));
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.value === "/users"));
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.name === "route" && fact.value === "/defined-route" && fact.mechanism === "call:router.route"));
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.name === "route" && fact.value === "/profile" && fact.mechanism === "property:path"));
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.value === "https://example.test/users"));
  assert.ok(report.facts.some(fact => fact.category === "storage" && fact.value === "preferences"));
  const serialized = JSON.stringify(report);
  for (const secret of ["PRIVATE_HANDLER_BODY", "PRIVATE_STORED_VALUE", "operator:password", "token=private", "fragment"])
    assert.ok(!serialized.includes(secret), secret);
});

test("REA identity distinguishes shadowed local APIs, reassigned imports and inert decoys", async () => {
  const report = await analyze(`
    import { ipcMain } from "electron";
    ipcMain.handle("real:channel", () => null);
    function decoy(ipcMain) { ipcMain.handle("local:channel", () => null); }
    const text = 'ipcMain.handle("quoted:channel", () => null)';
    // ipcMain.handle("comment:channel", () => null)
  `);
  assert.deepEqual(report.facts.filter(fact => fact.category === "ipc").map(fact => fact.value), ["real:channel"]);
  const reassigned = await analyze(`let { ipcMain } = require("electron"); ipcMain = localApi; ipcMain.handle("overwritten", () => null);`);
  assert.equal(reassigned.facts.filter(fact => fact.category === "ipc").length, 0);
});

test("source maps are read from comment tokens and inline bodies are withheld", async () => {
  const report = await analyze(`
    const decoy = "//# sourceMappingURL=quoted-secret.map";
    //# sourceMappingURL=https://operator:secret@example.test/app.map?token=hidden
    /*# sourceMappingURL=data:application/json;base64,INLINE_SECRET_BODY */
  `);
  const maps = report.facts.filter(fact => fact.category === "source-map");
  assert.deepEqual(maps.map(fact => fact.value), ["https://example.test/app.map", "[inline-data]"]);
  assert.equal(maps[1].metadata.inline, true);
  assert.ok(maps.every(fact => fact.metadata.contentsReturned === false));
  assert.ok(!JSON.stringify(report).includes("INLINE_SECRET_BODY"));
  assert.ok(!JSON.stringify(report).includes("quoted-secret"));
});

test("receiver classification distinguishes browser window opening from network calls", async () => {
  const report = await analyze(`
    window.open("https://browser-context.test/child");
    function network(window) { window.open("GET", "https://network.test/request"); }
    indexedDB.open("preferences");
    function local(indexedDB) { indexedDB.open("LOCAL_STORAGE_DECOY"); }
  `);
  assert.ok(!report.facts.some(fact => fact.category === "endpoint" && fact.value === "https://browser-context.test/child"));
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.value === "https://network.test/request"));
  assert.ok(report.facts.some(fact => fact.category === "storage" && fact.name === "indexed-db" && fact.value === "preferences"));
  assert.ok(!report.facts.some(fact => fact.category === "storage" && fact.value === "LOCAL_STORAGE_DECOY"));
});

test("bundle module factories retain identities and hashes without source bodies", async () => {
  const report = await analyze(`
    (self.webpackChunkdemo = self.webpackChunkdemo || []).push([[7], {
      42: function(module, exports, require) { require("./dependency"); exports.ping = function() { return "FACTORY_SECRET_BODY"; }; }
    }]);
  `, { path: "bundle.js" });
  const module = report.facts.find(fact => fact.category === "bundle-module" && fact.name === "42");
  assert.ok(module);
  assert.equal(module.mechanism, "webpack");
  assert.match(module.metadata.sourceSha256, /^[a-f0-9]{64}$/);
  assert.match(module.metadata.structuralFingerprintSha256, /^[a-f0-9]{64}$/);
  assert.ok(report.facts.some(fact => fact.category === "module-reference" && fact.name === "./dependency" && fact.metadata.moduleKey === "42"));
  assert.ok(!JSON.stringify(report).includes("FACTORY_SECRET_BODY"));
});

test("dynamic channels and malformed input preserve honest incomplete status", async () => {
  const dynamic = await analyze(`import { ipcMain } from "electron"; ipcMain.handle(secretExpression(), () => null);`);
  assert.equal(dynamic.applicationAnalysis.status, "partial");
  const ipc = dynamic.facts.find(fact => fact.category === "ipc");
  assert.equal(ipc.dynamic, true);
  assert.equal(ipc.value, undefined);
  assert.equal(ipc.metadata.channelKind, "dynamic");
  assert.ok(!JSON.stringify(dynamic).includes("secretExpression"));
  const failed = await analyze("const broken =");
  assert.equal(failed.applicationAnalysis.status, "failed");
  assert.equal(failed.applicationAnalysis.parseErrors, 1);
  assert.equal(failed.facts.length, 0);
});

test("AST, projected fact and host deadline limits are distinct", async () => {
  const source = `import { ipcMain } from "electron"; ipcMain.handle("one", () => null); ipcMain.handle("two", () => null);`;
  const smallAst = await analyze(source, { maxAstNodes: 3 });
  assert.equal(smallAst.applicationAnalysis.status, "limited");
  assert.equal(smallAst.facts.length, 0);
  assert.equal(smallAst.applicationAnalysis.inspectedSteps, 0);
  const smallFacts = await analyze(source, { maxFacts: 1 });
  assert.equal(smallFacts.facts.length, 1);
  assert.equal(smallFacts.applicationAnalysis.status, "partial");
  assert.ok(smallFacts.applicationAnalysis.omittedFindings >= 2);
  const expired = await analyze(source, { analysisDeadline: Date.now() - 1 });
  assert.equal(expired.applicationAnalysis.status, "limited");
  assert.equal(expired.applicationAnalysis.inspectedSteps, 0);
});

test("target source is parsed without evaluating top-level code", async () => {
  globalThis.__reaSourceExecution = 0;
  const report = await analyze(`globalThis.__reaSourceExecution = 999; throw new Error("TARGET_EXECUTED"); fetch("/observed-only");`);
  assert.equal(globalThis.__reaSourceExecution, 0);
  assert.ok(report.facts.some(fact => fact.category === "endpoint" && fact.value === "/observed-only"));
  delete globalThis.__reaSourceExecution;
});
