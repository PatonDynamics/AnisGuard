const assert = require("node:assert/strict");
const test = require("node:test");
const { parseNative } = require("../dist/native-parser.js");

const parse = (language, source, limits = {}) =>
  parseNative({
    path: `fixture.${{ cpp: "cpp", rust: "rs", python: "py" }[language]}`,
    language,
    source,
    maxAstNodes: 100000,
    maxFacts: 1000,
    ...limits,
  });
const imports = (result) =>
  result.facts.filter((fact) => fact.kind === "import");
const find = (result, kind, name) =>
  result.facts.find((fact) => fact.kind === kind && fact.name === name);

test("C++ AST includes, modern modules and declarations exclude text decoys", async () => {
  const result = await parse(
    "cpp",
    [
      '// #include "decoy.hpp"; decoy_call();',
      'const char* text = R"text(#include "string.hpp"; string_call())text";',
      '#include "local.hpp"',
      "#include <vector>",
      "#include HEADER",
      "#if FEATURE",
      '#include "optional.hpp"',
      "#endif",
      "export module demo;",
      "import demo.util;",
      "namespace café {",
      "class Box {}; using Alias = Box;",
      "template<class T> [[nodiscard]] T visible(T item) { return helper<T>(item); }",
      "int prototype(); int (*callback)(int);",
      "}",
    ].join("\n"),
  );
  assert.equal(result.parseErrors, 0);
  assert.equal(result.astLimited, false);
  assert.deepEqual(
    imports(result).map((fact) => fact.name),
    ["local.hpp", "vector", "[computed]", "optional.hpp", "demo.util"],
  );
  assert.equal(find(result, "import", "local.hpp").includeStyle, "quoted");
  assert.equal(find(result, "import", "vector").includeStyle, "system");
  assert.equal(find(result, "import", "[computed]").dynamic, true);
  assert.equal(find(result, "import", "optional.hpp").conditional, true);
  assert.equal(find(result, "declaration", "demo").declarationKind, "module");
  assert.equal(find(result, "declaration", "café").line, 11);
  assert.equal(find(result, "declaration", "Alias").declarationKind, "type");
  assert.equal(
    find(result, "declaration", "visible").declarationKind,
    "function",
  );
  assert.ok(find(result, "declaration", "prototype"));
  assert.equal(find(result, "declaration", "callback"), undefined);
  assert.ok(find(result, "call", "helper"));
  assert.equal(
    result.facts.some((fact) => /decoy|string_call/.test(fact.name)),
    false,
  );
});

test("Rust AST expands nested use leaves, aliases and self without macro expansion", async () => {
  const result = await parse(
    "rust",
    [
      "// use comment::Decoy; comment_call();",
      'const TEXT: &str = r#"use string::Decoy; string_call();"#;',
      "use crate::service::{self, Item as Renamed, nested::{run, *}, /* decoy::Name */ other};",
      '#[cfg(feature = "optional")]',
      "mod optional;",
      '#[path = "different/location.rs"]',
      "mod custom;",
      "mod outer { mod inner; }",
      'pub async fn café<T>(item: T) { service::run::<T>(item); object.send(); println!("run()"); }',
      "pub struct Box; trait Trait {} type Alias = Box;",
    ].join("\n"),
  );
  assert.equal(result.parseErrors, 0);
  assert.deepEqual(
    imports(result).map((fact) => fact.name),
    [
      "crate::service",
      "crate::service::Item",
      "crate::service::nested::run",
      "crate::service::nested::*",
      "crate::service::other",
      "optional",
      "custom",
      "inner",
    ],
  );
  assert.equal(find(result, "import", "optional").conditional, true);
  assert.equal(
    find(result, "import", "custom").modulePath,
    "different/location.rs",
  );
  assert.deepEqual(find(result, "import", "inner").inlineModules, ["outer"]);
  assert.ok(find(result, "call", "service::run"));
  assert.ok(find(result, "call", "object.send"));
  assert.ok(find(result, "signal", "println!"));
  assert.equal(find(result, "call", "println"), undefined);
  assert.equal(find(result, "declaration", "café").line, 9);
  assert.equal(find(result, "declaration", "Trait").declarationKind, "trait");
  assert.equal(find(result, "declaration", "Alias").declarationKind, "type");
  assert.equal(
    result.facts.some((fact) =>
      /comment_call|string_call|decoy/.test(fact.name),
    ),
    false,
  );
});

test("Python AST preserves relative imports, original aliases, decorators and Unicode rows", async () => {
  const result = await parse(
    "python",
    [
      "# import comment_decoy; comment_call()",
      'text = "import string_decoy; string_call()"',
      'emoji = "🙂"; café()',
      "import os, package.sub as renamed",
      "from ..util import helper as h, Other",
      "from . import sibling",
      "if enabled:",
      "    from pkg import *",
      "@decorators.wrap()",
      "async def visible[T](value: T):",
      "    return helper(value)",
      "class Box(Base): pass",
      "type Vector[T] = list[T]",
    ].join("\n"),
  );
  assert.equal(result.parseErrors, 0);
  assert.deepEqual(
    imports(result).map((fact) => fact.name),
    ["os", "package.sub", "util", "util", "", "pkg"],
  );
  assert.deepEqual(
    imports(result)
      .filter((fact) => fact.name === "util")
      .map((fact) => fact.importedNames),
    [["helper"], ["Other"]],
  );
  assert.equal(find(result, "import", "util").relativeLevel, 2);
  assert.deepEqual(find(result, "import", "").importedNames, ["sibling"]);
  assert.equal(find(result, "import", "").relativeLevel, 1);
  assert.equal(find(result, "import", "pkg").conditional, true);
  assert.equal(find(result, "call", "café").line, 3);
  assert.ok(find(result, "signal", "@decorators.wrap"));
  assert.ok(find(result, "call", "decorators.wrap"));
  assert.equal(find(result, "declaration", "visible").line, 10);
  assert.equal(find(result, "declaration", "Vector").declarationKind, "type");
  assert.equal(
    result.facts.some((fact) => /comment_|string_/.test(fact.name)),
    false,
  );
});

for (const [language, source, broken] of [
  [
    "cpp",
    '#include "one.hpp"\nint visible() { return helper(); }',
    "int broken( {",
  ],
  ["rust", "mod child; fn visible() { helper(); }", "fn broken( {"],
  ["python", "import os\ndef visible():\n    helper()\n", "def broken(\n"],
]) {
  test(`${language} reports exact visited-node and fact clipping boundaries`, async () => {
    const full = await parse(language, source);
    assert.ok(full.astNodes > 1);
    const exact = await parse(language, source, { maxAstNodes: full.astNodes });
    assert.equal(exact.astLimited, false);
    assert.deepEqual(exact.facts, full.facts);
    const clipped = await parse(language, source, {
      maxAstNodes: full.astNodes - 1,
    });
    assert.equal(clipped.astNodes, full.astNodes - 1);
    assert.equal(clipped.astLimited, true);
    const oneNode = await parse(language, source, { maxAstNodes: 1 });
    assert.equal(oneNode.astNodes, 1);
    assert.equal(oneNode.astLimited, true);
    const oneFact = await parse(language, source, { maxFacts: 1 });
    assert.equal(oneFact.facts.length, 1);
    assert.equal(oneFact.omittedFacts, full.facts.length - 1);
    const noFacts = await parse(language, source, { maxFacts: 0 });
    assert.equal(noFacts.omittedFacts, full.facts.length);
    assert.equal(noFacts.facts.length, 0);
    const invalid = await parse(language, broken);
    assert.ok(invalid.parseErrors > 0);
    const invalidClipped = await parse(language, broken, { maxAstNodes: 1 });
    assert.ok(invalidClipped.parseErrors > 0);
    assert.equal(invalidClipped.astLimited, true);
  });
}

test("wide Rust and Python import lists obey both budgets", async () => {
  for (const [language, source] of [
    [
      "rust",
      `use crate::items::{${Array.from({ length: 500 }, (_, i) => `Item${i}`).join(",")}};`,
    ],
    [
      "python",
      `from package import ${Array.from({ length: 500 }, (_, i) => `Item${i}`).join(",")}`,
    ],
  ]) {
    const result = await parse(language, source, {
      maxAstNodes: 30,
      maxFacts: 3,
    });
    assert.equal(result.astNodes, 30);
    assert.equal(result.astLimited, true);
    assert.equal(result.facts.length, 3);
    assert.ok(result.omittedFacts > 0);
    assert.ok(result.omittedFacts < 500);
  }
});

test("labels and prefix truncation prevent exact dependency claims", async () => {
  const long = "A".repeat(180);
  const rust = await parse("rust", `use crate::${long}::{Thing};`);
  assert.equal(imports(rust)[0].labelAltered, true);
  assert.ok(imports(rust)[0].name.length <= 160);
  const cpp = await parse("cpp", `#include "${long}.hpp"`);
  assert.equal(imports(cpp)[0].labelAltered, true);
});

test("computed Rust module paths are recorded without executing target expressions", async () => {
  const result = await parse(
    "rust",
    '#[cfg_attr(feature = "x", path = "other.rs")]\nmod conditional;',
  );
  const fact = find(result, "import", "conditional");
  assert.equal(fact.dynamic, true);
  assert.equal(fact.conditional, true);
  assert.equal(fact.modulePath, undefined);
});

test("Rust literal path forms and file-level cfg preserve source evidence", async () => {
  const source = [
    "#![cfg(test)]",
    '#[path = r"raw.rs"]',
    "mod raw;",
    '#[path = r#"nested/hash.rs"#]',
    "mod hash;",
    'mod outer { #[path = "explicit.rs"] mod leaf; use self::leaf::Thing; }',
    '#[path = "override_dir"]',
    "mod renamed { mod guarded; use self::guarded::Thing; }",
  ].join("\n");
  const result = await parseNative({
    path: "src/a/b.rs",
    language: "rust",
    source,
    maxFacts: 100,
    maxAstNodes: 1000,
  });
  assert.equal(result.parseErrors, 0);
  assert.equal(find(result, "import", "raw").modulePath, "raw.rs");
  assert.equal(find(result, "import", "hash").modulePath, "nested/hash.rs");
  const leaf = find(result, "import", "leaf");
  assert.equal(leaf.modulePath, "explicit.rs");
  assert.deepEqual(leaf.inlineModules, ["outer"]);
  assert.equal(leaf.dynamic, undefined);
  assert.deepEqual(find(result, "import", "self::leaf::Thing").inlineModules, [
    "outer",
  ]);
  const guarded = find(result, "import", "guarded");
  assert.deepEqual(guarded.inlineModules, ["renamed"]);
  assert.equal(guarded.dynamic, true);
  assert.equal(find(result, "import", "self::guarded::Thing").dynamic, true);
  assert.ok(imports(result).every((fact) => fact.conditional === true));
});

test("C++ header units, partitions and typedefs retain actual AST names", async () => {
  const result = await parse(
    "cpp",
    [
      "export module demo:part;",
      "import other.module;",
      "import :sibling;",
      'import "local.hpp";',
      "import <vector>;",
      "typedef int Alias, Other;",
    ].join("\n"),
  );
  assert.equal(result.parseErrors, 0);
  assert.ok(find(result, "declaration", "demo:part"));
  assert.ok(find(result, "import", "other.module"));
  assert.ok(find(result, "import", ":sibling"));
  assert.equal(find(result, "import", "local.hpp").includeStyle, "quoted");
  assert.equal(find(result, "import", "vector").includeStyle, "system");
  assert.ok(find(result, "declaration", "Alias"));
  assert.ok(find(result, "declaration", "Other"));
});

test("C++ invalid qualified partition imports retain parse-error disclosure", async () => {
  // [module.import] permits either a module-name or :partition. Unlike a
  // module declaration, an import cannot combine module-name and :partition.
  const result = await parse("cpp", "import demo:other;");
  assert.equal(result.parseErrors, 1);
  assert.equal(result.astLimited, false);
  assert.equal(result.astNodes, 11);
  assert.equal(find(result, "import", "demo:other"), undefined);
  assert.deepEqual(
    imports(result).map((fact) => fact.name),
    [":other"],
  );
});
