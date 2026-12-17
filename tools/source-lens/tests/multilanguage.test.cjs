const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { analyzeWorkspace } = require("../dist/index.js");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "source-lens-languages-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const write = (name, content) => {
    const file = path.join(root, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, content);
    return file;
  };
  return { root, write };
}

function source(report, name) {
  const found = report.sources.find((entry) => entry.path === name);
  assert.ok(found, `Expected parsed evidence for ${name}`);
  return found;
}

function fact(file, kind, name) {
  const found = file.facts.find(
    (entry) => entry.kind === kind && entry.name === name,
  );
  assert.ok(found, `Expected ${kind} ${name} in ${file.path}`);
  return found;
}

function unresolved(edge) {
  assert.equal(edge.resolution, "unresolved-in-selection");
  assert.equal(edge.target, undefined);
}

test("reports real mixed-language syntax evidence, source identity and honest coverage", async (t) => {
  const { root, write } = fixture(t);
  const contents = {
    "app.js": "export function jsVisible() { return jsHelper(); }\n",
    "app.ts":
      "export interface Shape {}\nexport function tsVisible(): number { return tsHelper(); }\n",
    "engine.cpp": "int cppVisible() { return cppHelper(); }\n",
    "engine.hpp": "class Widget { public: int value(); };\n",
    "engine.rs": "pub fn rust_visible() { rust_helper(); }\n",
    "engine.py": "def python_visible():\n    python_helper()\n",
  };
  for (const [name, content] of Object.entries(contents)) write(name, content);
  write("other.ipynb", '{"cells":[]}\n');
  const report = await analyzeWorkspace(root);
  assert.equal(report.schemaVersion, 2);
  assert.equal(report.operation, "static-source-analysis");
  assert.equal(report.coverage, "partial");
  assert.equal(report.runtimeVerified, false);
  assert.equal(report.sourceDataIsUntrusted, true);
  for (const core of [
    "cpp",
    "javascript",
    "python",
    "rust",
    "typescript",
    "asm",
    "lua",
    "go",
    "solidity",
    "llvm",
    "wat",
  ]) {
    assert.ok(
      report.languages.supported.includes(core),
      `Expected ${core} in supported languages`,
    );
  }
  assert.deepEqual(report.languages.inventory, {
    javascript: 1,
    typescript: 1,
    cpp: 2,
    rust: 1,
    python: 1,
  });
  assert.deepEqual(report.languages.parsed, report.languages.inventory);
  assert.deepEqual(report.languages.returned, report.languages.parsed);
  assert.equal(report.languages.unsupportedExtensions[".ipynb"], 1);
  const expectedLanguages = {
    "app.js": "javascript",
    "app.ts": "typescript",
    "engine.cpp": "cpp",
    "engine.hpp": "cpp",
    "engine.rs": "rust",
    "engine.py": "python",
  };
  for (const [name, language] of Object.entries(expectedLanguages)) {
    const evidence = source(report, name);
    assert.equal(evidence.language, language);
    assert.equal(
      evidence.parser,
      ["javascript", "typescript"].includes(language)
        ? "typescript"
        : "tree-sitter-wasm",
    );
    assert.equal(evidence.parseErrors, 0);
    assert.equal(
      evidence.sha256,
      createHash("sha256").update(contents[name]).digest("hex"),
    );
    assert.equal(evidence.bytes, Buffer.byteLength(contents[name]));
  }
  for (const [name, declaration, call] of [
    ["app.js", "jsVisible", "jsHelper"],
    ["app.ts", "tsVisible", "tsHelper"],
    ["engine.cpp", "cppVisible", "cppHelper"],
    ["engine.rs", "rust_visible", "rust_helper"],
    ["engine.py", "python_visible", "python_helper"],
  ]) {
    fact(source(report, name), "declaration", declaration);
    fact(source(report, name), "call", call);
  }
  fact(source(report, "engine.hpp"), "declaration", "Widget");
  assert.ok(
    report.limitations.some((entry) =>
      /binding|runtime|compiler|linking/i.test(entry),
    ),
  );
  assert.deepEqual(report, await analyzeWorkspace(root));
});

test("native syntax trees reject comment and string decoys while retaining executable calls", async (t) => {
  const { root, write } = fixture(t);
  write(
    "actual.cpp",
    [
      '// #include "fake-comment.hpp"',
      'const char* text = "fake_cpp_call();";',
      'const char* raw = R"tag(#include "fake-raw.hpp"; fake_raw_call();)tag";',
      "int actual_cpp() { return cpp_helper(); }",
    ].join("\n"),
  );
  write(
    "actual.rs",
    [
      "// mod fake_comment;",
      'const TEXT: &str = "fake_rust_call();";',
      'const RAW: &str = r###"use fake_raw::value; fake_raw_call();"###;',
      "pub fn actual_rust() { rust_helper(); }",
    ].join("\n"),
  );
  write(
    "actual.py",
    [
      "# from fake_comment import hidden",
      'text = "fake_python_call()"',
      'doc = """import fake_doc\nfake_doc_call()"""',
      "def actual_python():",
      "    python_helper()",
    ].join("\n"),
  );
  const report = await analyzeWorkspace(root);
  for (const [name, declaration, call] of [
    ["actual.cpp", "actual_cpp", "cpp_helper"],
    ["actual.rs", "actual_rust", "rust_helper"],
    ["actual.py", "actual_python", "python_helper"],
  ]) {
    const evidence = source(report, name);
    assert.equal(evidence.parseErrors, 0);
    fact(evidence, "declaration", declaration);
    fact(evidence, "call", call);
    assert.ok(!JSON.stringify(evidence.facts).includes("fake_"));
    assert.ok(!JSON.stringify(evidence.facts).includes("fake-"));
  }
});

test("JavaScript literal dynamic imports retain existing observed-edge behavior", async (t) => {
  const { root, write } = fixture(t);
  write(
    "app.js",
    'const selected = require("./selected");\nimport("./selected");\nimport(computed);\n',
  );
  write("selected.js", "export const value = 1;\n");
  const report = await analyzeWorkspace(root);
  const imports = source(report, "app.js").facts.filter(
    (entry) => entry.kind === "import",
  );
  const literals = imports.filter((entry) => entry.name === "./selected");
  assert.equal(literals.length, 2);
  for (const edge of literals) {
    assert.equal(edge.dynamic, true);
    assert.equal(edge.resolution, "observed");
    assert.equal(edge.target, "selected.js");
  }
  unresolved(imports.find((entry) => entry.name === "[computed]"));
});

test("C++ include evidence resolves quoted observed files without guessing compiler search paths", async (t) => {
  const { root, write } = fixture(t);
  write("src/local.hpp", "int helper();\n");
  write("vector", "SHOULD_NOT_BE_A_COMPILER_INCLUDE\n");
  write(
    "src/engine.cpp",
    [
      '#include "local.hpp"',
      "#include <vector>",
      '#include "missing.hpp"',
      "#include HEADER_NAME",
      "int engine() { return helper(); }",
    ].join("\n"),
  );
  const report = await analyzeWorkspace(root);
  const evidence = source(report, "src/engine.cpp");
  const local = fact(evidence, "import", "local.hpp");
  assert.equal(local.dependencyKind, "include");
  assert.equal(local.includeStyle, "quoted");
  assert.equal(local.resolution, "observed");
  assert.equal(local.target, "src/local.hpp");
  const system = fact(evidence, "import", "vector");
  assert.equal(system.includeStyle, "system");
  assert.equal(system.resolution, "external");
  assert.equal(system.target, undefined);
  unresolved(fact(evidence, "import", "missing.hpp"));
  unresolved(fact(evidence, "import", "[computed]"));
  const selected = await analyzeWorkspace(root, { path: "src/engine.cpp" });
  unresolved(fact(source(selected, "src/engine.cpp"), "import", "local.hpp"));
});

test("C++ named modules use unique observed declarations and retain duplicate-module ambiguity", async (t) => {
  const { root, write } = fixture(t);
  write("consumer.cpp", "import unique;\nimport ambiguous;\nimport absent;\n");
  write("unique.cpp", "export module unique;\nexport int value();\n");
  write("first.cpp", "export module ambiguous;\n");
  write("second.cpp", "export module ambiguous;\n");
  const report = await analyzeWorkspace(root);
  const evidence = source(report, "consumer.cpp");
  assert.equal(evidence.parseErrors, 0);
  const unique = fact(evidence, "import", "unique");
  assert.equal(unique.dependencyKind, "module");
  assert.equal(unique.resolution, "observed");
  assert.equal(unique.target, "unique.cpp");
  assert.equal(
    fact(source(report, "unique.cpp"), "declaration", "unique").declarationKind,
    "module",
  );
  unresolved(fact(evidence, "import", "ambiguous"));
  unresolved(fact(evidence, "import", "absent"));
  const selected = await analyzeWorkspace(root, { path: "consumer.cpp" });
  unresolved(fact(source(selected, "consumer.cpp"), "import", "unique"));
});

test("Rust module paths resolve only explicit local evidence and preserve ambiguity", async (t) => {
  const { root, write } = fixture(t);
  write(
    "src/lib.rs",
    [
      "mod child;",
      "mod ambiguous;",
      "mod missing;",
      "use crate::child::helper;",
      "use serde::Serialize;",
      "pub fn run() { helper(); }",
    ].join("\n"),
  );
  write("src/child.rs", "pub fn helper() {}\n");
  write("src/ambiguous.rs", "pub fn first() {}\n");
  write("src/ambiguous/mod.rs", "pub fn second() {}\n");
  write("src/serde.rs", "pub struct Serialize;\n");
  const report = await analyzeWorkspace(root);
  const evidence = source(report, "src/lib.rs");
  const child = fact(evidence, "import", "child");
  assert.equal(child.dependencyKind, "module");
  assert.equal(child.resolution, "observed");
  assert.equal(child.target, "src/child.rs");
  const localUse = fact(evidence, "import", "crate::child::helper");
  assert.equal(localUse.dependencyKind, "use");
  assert.equal(localUse.resolution, "observed");
  assert.equal(localUse.target, "src/child.rs");
  const external = fact(evidence, "import", "serde::Serialize");
  assert.equal(external.resolution, "external");
  assert.equal(external.target, undefined);
  unresolved(fact(evidence, "import", "ambiguous"));
  unresolved(fact(evidence, "import", "missing"));
  const selected = await analyzeWorkspace(root, { path: "src/lib.rs" });
  unresolved(fact(source(selected, "src/lib.rs"), "import", "child"));
});

test("Rust out-of-line modules own their child directory while explicit paths use the source directory", async (t) => {
  const { root, write } = fixture(t);
  write("src/lib.rs", "mod parent;\nmod sibling;\n");
  write(
    "src/parent.rs",
    [
      "mod child;",
      '#[path = "alternate.rs"]',
      "mod renamed;",
      "use self::child::helper;",
      "use super::sibling::helper;",
    ].join("\n"),
  );
  write("src/parent/child.rs", "pub fn helper() {}\n");
  write("src/child.rs", "pub fn wrong_child() {}\n");
  write("src/alternate.rs", "pub fn alternate() {}\n");
  write("src/parent/alternate.rs", "pub fn wrong_alternate() {}\n");
  write("src/sibling.rs", "pub fn helper() {}\n");
  const evidence = source(await analyzeWorkspace(root), "src/parent.rs");
  for (const [name, target] of [
    ["child", "src/parent/child.rs"],
    ["renamed", "src/alternate.rs"],
    ["self::child::helper", "src/parent/child.rs"],
    ["super::sibling::helper", "src/sibling.rs"],
  ]) {
    const edge = fact(evidence, "import", name);
    assert.equal(edge.resolution, "observed");
    assert.equal(edge.target, target);
  }
  assert.equal(fact(evidence, "import", "renamed").modulePath, "alternate.rs");
});

test("absolute native dependency paths never become relative observed-edge guesses", async (t) => {
  const { root, write } = fixture(t);
  write("src/engine.cpp", '#include "/absolute.hpp"\n');
  write("src/absolute.hpp", "int wrong_absolute();\n");
  write("src/lib.rs", '#[path = "/absolute.rs"]\nmod absolute;\n');
  write("src/absolute.rs", "pub fn wrong_absolute() {}\n");
  const report = await analyzeWorkspace(root);
  const include = fact(
    source(report, "src/engine.cpp"),
    "import",
    "/absolute.hpp",
  );
  assert.notEqual(include.resolution, "observed");
  assert.equal(include.target, undefined);
  const module = fact(source(report, "src/lib.rs"), "import", "absolute");
  assert.equal(module.modulePath, "/absolute.rs");
  assert.notEqual(module.resolution, "observed");
  assert.equal(module.target, undefined);
});

test("Rust super paths cannot cross an observed crate root into repository siblings", async (t) => {
  const { root, write } = fixture(t);
  write("safe.rs", "pub fn value() {}\n");
  write("src/lib.rs", "mod child;\nuse super::safe::value;\n");
  write("src/child.rs", "use super::super::safe::value;\n");
  const report = await analyzeWorkspace(root);
  unresolved(
    fact(source(report, "src/lib.rs"), "import", "super::safe::value"),
  );
  unresolved(
    fact(source(report, "src/child.rs"), "import", "super::super::safe::value"),
  );
});

test("Rust crate-qualified use needs an observed crate-root candidate", async (t) => {
  const { root, write } = fixture(t);
  write("src/lib.rs", "mod child;\nmod helper;\n");
  write("src/child.rs", "use crate::helper::value;\n");
  write("src/helper.rs", "pub fn value() {}\n");
  const full = await analyzeWorkspace(root);
  const local = fact(
    source(full, "src/child.rs"),
    "import",
    "crate::helper::value",
  );
  assert.equal(local.resolution, "observed");
  assert.equal(local.target, "src/helper.rs");
  const selected = await analyzeWorkspace(root, {
    includePath: (name) => name !== "src/lib.rs",
  });
  unresolved(
    fact(source(selected, "src/child.rs"), "import", "crate::helper::value"),
  );
});

test("Python import evidence keeps relative levels and imported names without importing target modules", async (t) => {
  const { root, write } = fixture(t);
  write("pkg/__init__.py", "\n");
  write("pkg/util.py", "def helper():\n    pass\n");
  write("pkg/peer.py", "def peer_helper():\n    pass\n");
  write("top.py", "value = 1\n");
  write("pkg/inner/__init__.py", "\n");
  write(
    "pkg/inner/app.py",
    [
      "from ..util import helper as renamed",
      "from .. import peer",
      "from ...top import value",
      "from .missing import absent",
      "import os",
      "import top as top_alias",
      "def run():",
      "    renamed()",
    ].join("\n"),
  );
  const report = await analyzeWorkspace(root);
  const evidence = source(report, "pkg/inner/app.py");
  const relative = fact(evidence, "import", "util");
  assert.equal(relative.dependencyKind, "from");
  assert.equal(relative.relativeLevel, 2);
  assert.deepEqual(relative.importedNames, ["helper"]);
  assert.equal(relative.resolution, "observed");
  assert.equal(relative.target, "pkg/util.py");
  const emptyFrom = evidence.facts.find(
    (entry) =>
      entry.kind === "import" &&
      entry.relativeLevel === 2 &&
      entry.importedNames?.includes("peer"),
  );
  assert.ok(
    emptyFrom,
    "from .. import peer must retain level and imported names",
  );
  const top = fact(evidence, "import", "top");
  assert.equal(top.relativeLevel, 3);
  assert.equal(top.resolution, "observed");
  assert.equal(top.target, "top.py");
  unresolved(fact(evidence, "import", "missing"));
  const external = fact(evidence, "import", "os");
  assert.equal(external.resolution, "external");
  assert.equal(external.target, undefined);
  const bare = evidence.facts.find(
    (entry) =>
      entry.kind === "import" && entry.name === "top" && !entry.relativeLevel,
  );
  assert.ok(bare);
  assert.equal(bare.resolution, "observed");
  assert.equal(bare.target, "top.py");
  const selected = await analyzeWorkspace(root, { path: "pkg/inner/app.py" });
  unresolved(fact(source(selected, "pkg/inner/app.py"), "import", "util"));
});

test("Python observed module candidates remain unresolved when namespace or file/package evidence is ambiguous", async (t) => {
  const { root, write } = fixture(t);
  write("app.py", "import ambiguous\nimport duplicate\n");
  write("ambiguous.py", "value = 1\n");
  write("ambiguous/__init__.py", "value = 2\n");
  write("duplicate.py", "value = 1\n");
  write("src/duplicate.py", "value = 2\n");
  const evidence = source(await analyzeWorkspace(root), "app.py");
  unresolved(fact(evidence, "import", "ambiguous"));
  unresolved(fact(evidence, "import", "duplicate"));
});

test("Python relative imports above the workspace boundary cannot clamp to an observed root module", async (t) => {
  const { root, write } = fixture(t);
  write("safe.py", "value = 1\n");
  write("pkg/safe.py", "value = 2\n");
  write("pkg/app.py", "from .safe import value\nfrom ...safe import value\n");
  write("pkg/inner/app.py", "from ....safe import value\n");
  const report = await analyzeWorkspace(root);
  const evidence = source(report, "pkg/app.py");
  const local = evidence.facts.find(
    (entry) => entry.kind === "import" && entry.relativeLevel === 1,
  );
  assert.ok(local);
  assert.equal(local.resolution, "observed");
  assert.equal(local.target, "pkg/safe.py");
  const escape = evidence.facts.find(
    (entry) => entry.kind === "import" && entry.relativeLevel === 3,
  );
  assert.ok(escape);
  unresolved(escape);
  unresolved(fact(source(report, "pkg/inner/app.py"), "import", "safe"));
});

test("conditional native imports preserve the conditional boundary", async (t) => {
  const { root, write } = fixture(t);
  write(
    "conditional.cpp",
    '#if OPTIONAL_FEATURE\n#include "optional.hpp"\n#endif\n',
  );
  write("optional.hpp", "int optional();\n");
  write("conditional.rs", '#[cfg(feature = "optional")]\nmod optional;\n');
  write("optional.rs", "pub fn optional() {}\n");
  write("conditional.py", "if optional_feature:\n    import optional_python\n");
  write("optional_python.py", "value = 1\n");
  const report = await analyzeWorkspace(root);
  for (const [name, dependency] of [
    ["conditional.cpp", "optional.hpp"],
    ["conditional.rs", "optional"],
    ["conditional.py", "optional_python"],
  ]) {
    const edge = fact(source(report, name), "import", dependency);
    assert.equal(
      edge.conditional,
      true,
      `${name} must not imply unconditional loading`,
    );
  }
});

test("malformed native syntax remains provisional evidence with parse-error disclosure", async (t) => {
  const { root, write } = fixture(t);
  write("broken.cpp", "int broken( { return missing( ;\n");
  write("broken.rs", "fn broken( { missing( ;\n");
  write("broken.py", "def broken(:\n    missing(\n");
  const report = await analyzeWorkspace(root);
  for (const name of ["broken.cpp", "broken.rs", "broken.py"]) {
    const evidence = source(report, name);
    assert.ok(evidence.parseErrors > 0, `${name} must not look syntax-clean`);
    assert.equal(evidence.parser, "tree-sitter-wasm");
  }
  assert.ok(
    report.limitations.some((entry) => /syntax|provisional/i.test(entry)),
  );
  assert.equal(report.runtimeVerified, false);
});

test("native files obey exclusions, per-file policy, UTF-8 validation and no target execution", async (t) => {
  const { root, write } = fixture(t);
  const marker = path.join(root, "EXECUTED");
  write("safe.cpp", "int safe() { return 1; }\n");
  write("safe.rs", "fn safe() {}\n");
  write(
    "dangerous.py",
    `from pathlib import Path\nPath(${JSON.stringify(marker)}).write_text("bad")\nraise RuntimeError("TARGET_EXECUTED")\n`,
  );
  write("target/hidden.rs", "fn PRIVATE_TARGET() {}\n");
  write("__pycache__/hidden.py", "PRIVATE_PYCACHE = 1\n");
  write("vendor/hidden.hpp", "int PRIVATE_VENDOR();\n");
  write(".state/hidden.cpp", "int PRIVATE_STATE();\n");
  write("invalid.py", Buffer.from([0xc3, 0x28]));
  write("binary.rs", Buffer.from([0, 65]));
  fs.symlinkSync(path.join(root, "safe.cpp"), path.join(root, "linked.cpp"));
  const report = await analyzeWorkspace(root);
  assert.deepEqual(
    report.sources.map((entry) => entry.path),
    ["dangerous.py", "safe.cpp", "safe.rs"],
  );
  assert.ok(!fs.existsSync(marker));
  assert.ok(!JSON.stringify(report).includes("PRIVATE_"));
  assert.ok(report.limitations.some((entry) => /UTF-8|Binary/i.test(entry)));
  const policy = await analyzeWorkspace(root, {
    includePath: (name) => name === "safe.rs",
  });
  assert.deepEqual(
    policy.sources.map((entry) => entry.path),
    ["safe.rs"],
  );
  assert.deepEqual(policy.languages.inventory, { rust: 1 });
  assert.ok(!fs.existsSync(marker));
});

test("mixed-language facts and AST budgets are separate and visible", async (t) => {
  const { root, write } = fixture(t);
  write("a.cpp", "int first() { one(); two(); three(); return 0; }\n");
  write("b.rs", "pub fn second() { four(); five(); }\n");
  write("c.py", "def third():\n    six()\n    seven()\n");
  const clipped = await analyzeWorkspace(root, { limits: { maxFacts: 2 } });
  assert.ok(
    clipped.sources.reduce((total, entry) => total + entry.facts.length, 0) <=
      2,
  );
  assert.ok(clipped.omissions.facts > 0);
  assert.ok(clipped.sources.every((entry) => !entry.astLimited));
  assert.deepEqual(clipped.languages.parsed, { cpp: 1, rust: 1, python: 1 });
  assert.deepEqual(clipped.languages.returned, clipped.languages.parsed);
  const ast = await analyzeWorkspace(root, { limits: { maxAstNodes: 1 } });
  assert.ok(ast.sources.every((entry) => entry.astLimited));
  assert.ok(ast.limitations.some((entry) => /AST|limit/i.test(entry)));
});

test("mixed-language inventory and byte exclusions distinguish selected from parsed files", async (t) => {
  const { root, write } = fixture(t);
  write("a.cpp", "int value = 1;\n");
  write("b.rs", "fn oversized() {}\n".repeat(30));
  write("c.py", "value = 1\n");
  const report = await analyzeWorkspace(root, {
    limits: { maxFileBytes: 100 },
  });
  assert.deepEqual(report.languages.inventory, { cpp: 1, rust: 1, python: 1 });
  assert.deepEqual(report.languages.parsed, { cpp: 1, python: 1 });
  assert.deepEqual(report.languages.returned, report.languages.parsed);
  assert.equal(report.omissions.sources, 1);
  assert.ok(report.limitations.some((entry) => /byte limit/i.test(entry)));
});

test("output pruning reports retained languages and never retains edges to omitted rows", async (t) => {
  const { root, write } = fixture(t);
  write("a.cpp", '#include "z.hpp"\nint run() { return helper(); }\n');
  for (let index = 0; index < 35; index++) {
    write(
      `r${String(index).padStart(2, "0")}.rs`,
      `pub fn ${"long_name_".repeat(12)}${index}() { helper(); }\n`,
    );
    write(
      `p${String(index).padStart(2, "0")}.py`,
      `def ${"long_name_".repeat(12)}${index}():\n    helper()\n`,
    );
  }
  write("z.hpp", "int helper();\n");
  const report = await analyzeWorkspace(root, {
    limits: { maxOutputBytes: 4096 },
  });
  assert.ok(Buffer.byteLength(JSON.stringify(report)) <= 4096);
  assert.doesNotThrow(() => JSON.parse(JSON.stringify(report)));
  assert.ok(report.omissions.sources + report.omissions.facts > 0);
  const actualReturned = {};
  for (const evidence of report.sources)
    actualReturned[evidence.language] =
      (actualReturned[evidence.language] ?? 0) + 1;
  for (const language of report.languages.supported)
    assert.equal(
      report.languages.returned[language] ?? 0,
      actualReturned[language] ?? 0,
    );
  assert.equal(
    Object.values(report.languages.inventory).reduce(
      (sum, count) => sum + count,
      0,
    ),
    72,
  );
  assert.deepEqual(report.languages.parsed, report.languages.inventory);
  const retained = new Set(report.sources.map((entry) => entry.path));
  for (const evidence of report.sources) {
    for (const edge of evidence.facts.filter(
      (entry) => entry.kind === "import",
    )) {
      if (edge.resolution === "observed")
        assert.ok(
          retained.has(edge.target),
          "observed edge must have retained target evidence",
        );
    }
  }
});

test("single large source keeps useful facts and exact discovered omissions under output pressure", async (t) => {
  const { root, write } = fixture(t);
  const content = Array.from(
    { length: 100 },
    (_, index) =>
      `def ${"long_function_name_".repeat(5)}${index}():\n    helper()\n`,
  ).join("\n");
  write("large.py", content);
  const baseline = await analyzeWorkspace(root);
  const complete = source(baseline, "large.py");
  assert.equal(complete.facts.length, 200);
  assert.equal(complete.omittedFacts, 0);
  assert.equal(baseline.omissions.facts, 0);
  const report = await analyzeWorkspace(root, {
    limits: { maxOutputBytes: 4096 },
  });
  assert.ok(Buffer.byteLength(JSON.stringify(report)) <= 4096);
  const retained = source(report, "large.py");
  assert.ok(
    retained.facts.length > 0,
    "output clipping must preserve useful evidence from the only source",
  );
  assert.ok(retained.facts.length < complete.facts.length);
  assert.equal(retained.sha256, complete.sha256);
  assert.equal(retained.bytes, Buffer.byteLength(content));
  assert.deepEqual(
    retained.facts,
    complete.facts.slice(0, retained.facts.length),
  );
  const omitted = complete.facts.length - retained.facts.length;
  assert.equal(retained.omittedFacts, omitted);
  assert.equal(report.omissions.facts, omitted);
  assert.equal(report.omissions.sources, 0);
  assert.deepEqual(report.languages.returned, { python: 1 });
});

test("native parser deadlines terminate bounded analysis and leave later requests usable", async (t) => {
  const { root, write } = fixture(t);
  write("deep.cpp", "(".repeat(100000) + "1" + ")".repeat(100000));
  const started = Date.now();
  const report = await analyzeWorkspace(root, { limits: { timeoutMs: 100 } });
  assert.ok(Date.now() - started < 4000);
  assert.ok(report.limitations.some((entry) => /limit|resource/i.test(entry)));
  write("small.py", "def recovered():\n    pass\n");
  const next = await analyzeWorkspace(root, { path: "small.py" });
  fact(source(next, "small.py"), "declaration", "recovered");
  assert.equal(next.sources[0].parseErrors, 0);
});
