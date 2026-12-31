const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { analyzeWorkspace } = require("../dist/index.js");

test("generic call names with computed receivers never return argument or expression bodies", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "source-lens-labels-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.writeFileSync(path.join(root, "app.ts"), 'factory("PRIVATE_CALL_BODY").work();\nclass Example { [factory("PRIVATE_METHOD_BODY")]() {} }\n');
  fs.writeFileSync(path.join(root, "app.py"), 'factory("PRIVATE_PYTHON_BODY").work()\n');
  fs.writeFileSync(path.join(root, "app.rs"), 'fn main() { factory("PRIVATE_RUST_BODY").work(); }\n');
  fs.writeFileSync(path.join(root, "app.cpp"), 'void run() { factory("PRIVATE_CPP_BODY").work(); }\n');
  const report = await analyzeWorkspace(root);
  assert.equal(report.sources.length, 4);
  assert.ok(!JSON.stringify(report).includes("PRIVATE_"));
  for (const source of report.sources)
    assert.ok(source.facts.some((fact) => fact.kind === "call" && fact.name.includes("[computed]")));
});
