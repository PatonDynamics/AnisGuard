const assert = require("node:assert/strict");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const { test } = require("node:test");

const repository = path.resolve(__dirname, "../../../../..");
const launcher = path.join(repository, "scripts/source-lens.sh");
const runtime = path.join(repository, "tools/source-lens/engines/rea/node_modules/rea-agents");

function run(args) {
  const result = spawnSync(launcher, ["rea", ...args], {
    cwd: os.tmpdir(), encoding: "utf8", timeout: 30000,
    maxBuffer: 16 * 1024 * 1024,
  });
  assert.ifError(result.error);
  return result;
}

test("pinned REA launches through Source Lens from outside the repository", () => {
  const result = run(["--version"]);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), "7.1.0");
});

test("full analysis builds relationships without executing target JavaScript", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "source lens inert fixture "));
  const marker = path.join(root, "EXECUTED");
  try {
    fs.writeFileSync(path.join(root, "index.js"),
      `import { writeFileSync } from "node:fs";\nimport { answer } from "./answer.js";\nwriteFileSync(${JSON.stringify(marker)}, "bad");\nexport const result = answer();\nfunction localAnswer() { return 42; }\nexport const localResult = localAnswer();\n`);
    fs.writeFileSync(path.join(root, "answer.js"), "export function answer() { return 42; }\n");
    const before = fs.readdirSync(root).map(name => [name, fs.readFileSync(path.join(root, name), "hex")]);
    const result = run(["analyze-javascript-application", root,
      "--artifact-format", "directory", "--max-heap-mb", "256",
      "--analysis-timeout-ms", "10000", "--max-semantic-nodes", "2000",
      "--max-semantic-nodes-per-file", "1000", "--detail", "complete", "--format", "json"]);
    assert.equal(result.status, 0, result.stderr);
    const evidence = JSON.parse(result.stdout);
    assert.equal(evidence.operation, "analyze_javascript_application");
    assert.ok(evidence.normalized_result.graph.edges.some(edge => edge.relation === "imports"));
    assert.ok(evidence.normalized_result.semantic_graph.relations.some(edge => edge.relation === "calls"));
    assert.ok(evidence.normalized_result.graph.nodes.some(node => JSON.stringify(node).includes("answer.js")));
    assert.equal(fs.existsSync(marker), false);
    assert.deepEqual(fs.readdirSync(root).map(name => [name, fs.readFileSync(path.join(root, name), "hex")]), before);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("Windows PE artifact inspection runs on Linux without loading the binary", () => {
  const artifact = path.join(runtime, "native/windows/build/rea-windows-x64.node");
  const result = run(["inspect-artifact", artifact, "--format", "json"]);
  assert.equal(result.status, 0, result.stderr);
  const evidence = JSON.parse(result.stdout);
  assert.equal(evidence.operation, "inspect_artifact");
  assert.equal(evidence.normalized_result.subject.root_format, "pe");
  assert.equal(evidence.normalized_result.substeps[0].status, "completed");
});

test("a missing target fails rather than producing successful analysis", () => {
  const result = run(["inspect-artifact", path.join(os.tmpdir(), "source-lens-absent", "missing.exe"), "--format", "json"]);
  assert.notEqual(result.status, 0);
});

test("upstream MCP initializes, lists tools and analyzes inert source", { timeout: 45000 }, async (t) => {
  const fixture = fs.mkdtempSync(path.join(os.tmpdir(), "source lens mcp fixture "));
  fs.writeFileSync(path.join(fixture, "index.js"), "export function answer() { return 42; }\n");
  const child = spawn(launcher, ["rea", "mcp"], { cwd: os.tmpdir(), stdio: ["pipe", "pipe", "pipe"] });
  const reader = readline.createInterface({ input: child.stdout });
  const pending = new Map();
  let nextId = 0;
  let stderr = "";
  child.stderr.on("data", data => { stderr = (stderr + data).slice(-16384); });
  reader.on("line", line => {
    let message;
    try { message = JSON.parse(line); } catch { return; }
    const waiter = pending.get(message.id);
    if (!waiter) return;
    pending.delete(message.id);
    clearTimeout(waiter.timer);
    if (message.error) waiter.reject(new Error(JSON.stringify(message.error)));
    else waiter.resolve(message.result);
  });
  function rejectPending(error) {
    for (const waiter of pending.values()) {
      clearTimeout(waiter.timer);
      waiter.reject(error);
    }
    pending.clear();
  }
  child.on("error", rejectPending);
  child.stdin.on("error", rejectPending);
  child.on("exit", () => rejectPending(new Error("MCP exited: " + stderr)));
  function request(method, params) {
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error("MCP request timed out: " + method + " " + stderr));
      }, 15000);
      pending.set(id, { resolve, reject, timer });
      child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
    });
  }
  try {
    const initialized = await request("initialize", {
      protocolVersion: "2024-11-05", capabilities: {},
      clientInfo: { name: "source-lens-local-proof", version: "0.1.0" },
    });
    assert.ok(initialized.serverInfo);
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
    const tools = [];
    let cursor;
    let pages = 0;
    do {
      const catalog = await request("tools/list", cursor ? { cursor } : {});
      tools.push(...catalog.tools);
      cursor = catalog.nextCursor;
      assert.ok(++pages <= 16, "MCP catalog pagination did not terminate");
    } while (cursor);
    assert.ok(tools.some(tool => tool.name === "analyze_javascript_application"));
    assert.ok(tools.some(tool => tool.name === "inspect_artifact"));
    t.diagnostic(JSON.stringify({ server: initialized.serverInfo, tools: tools.length,
      decompilation_tool_names: tools.filter(tool => /decompil|pseudocode/.test(tool.name)).map(tool => tool.name) }));
    const inspected = await request("tools/call", {
      name: "analyze_javascript_application",
      arguments: { input_path: fixture, format: "directory", detail: "summary",
        max_heap_mb: 256, analysis_timeout_ms: 10000,
        max_semantic_nodes: 2000, max_semantic_nodes_per_file: 1000 },
    });
    assert.notEqual(inspected.isError, true, JSON.stringify(inspected));
    assert.ok(JSON.stringify(inspected).includes("analyze_javascript_application"));
    assert.equal(fs.readFileSync(path.join(fixture, "index.js"), "utf8"), "export function answer() { return 42; }\n");
  } finally {
    reader.close();
    child.stdin.end();
    child.kill("SIGTERM");
    rejectPending(new Error("MCP proof finished"));
    if (child.exitCode === null && child.signalCode === null) {
      await new Promise(resolve => {
        const timer = setTimeout(() => { child.kill("SIGKILL"); resolve(); }, 3000);
        child.once("exit", () => { clearTimeout(timer); resolve(); });
      });
    }
    fs.rmSync(fixture, { recursive: true, force: true });
  }
});
