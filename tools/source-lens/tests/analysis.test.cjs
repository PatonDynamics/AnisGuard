const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { analyzeWorkspace, DEFAULT_LIMITS } = require("../dist/index.js");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "pleb-source-test-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const write = (name, content) => {
    const file = path.join(root, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, content);
  };
  return { root, write };
}

test("parses actual TS/TSX imports, exports and calls without comment/string/regex decoys", async (t) => {
  const { root, write } = fixture(t);
  write("lib.ts", "export interface Shape {}\nexport const value = 1;");
  write(
    "app.tsx",
    [
      '// import "fake-comment";',
      "const text = \"require('fake-string')\";",
      'const re = /require\("fake-regex"\)/;',
      'import type { Shape } from "./lib.js";',
      'export { value } from "./lib";',
      'const jsx = <span>import "fake-jsx"</span>;',
      'const template = `${import("./lib")}`;',
      "import(variable);",
      'ipcMain.handle("channel", handler);',
      'function require(x) { return x; } require("shadowed");',
    ].join("\n"),
  );
  const report = await analyzeWorkspace(root);
  const facts = report.sources.find((f) => f.path === "app.tsx").facts;
  assert.ok(
    facts.some(
      (f) => f.name === "./lib.js" && f.typeOnly && f.target === "lib.ts",
    ),
  );
  assert.ok(
    facts.some(
      (f) =>
        f.name === "[computed]" && f.resolution === "unresolved-in-selection",
    ),
  );
  assert.ok(facts.some((f) => f.name === "ipcMain.handle" && f.line === 9));
  assert.ok(facts.some((f) => f.name === "shadowed" && f.dynamic));
  assert.ok(!JSON.stringify(facts).includes("fake-"));
  assert.equal(report.runtimeVerified, false);
  assert.equal(report.coverage, "partial");
  assert.equal(report.sourceDataIsUntrusted, true);
  assert.match(report.sources[0].sha256, /^[a-f0-9]{64}$/);
  assert.deepEqual(report, await analyzeWorkspace(root));
});

test("rejects root escapes and direct hidden/dependency/build selections", async (t) => {
  const { root, write } = fixture(t);
  write("ok.ts", "export const okay=1");
  for (const selection of [
    "../escape",
    "/etc/passwd",
    "C:/secret",
    "C:secret",
    "\\\\host\\share",
    "bad\0.ts",
    ".private/memory",
    "node_modules/a",
    "src/../ok.ts",
    "dist",
  ]) {
    await assert.rejects(analyzeWorkspace(root, { path: selection }));
  }
  await assert.rejects(
    analyzeWorkspace(root, {
      limits: { maxFiles: DEFAULT_LIMITS.maxFiles + 1 },
    }),
  );
  for (const value of [NaN, Infinity, 0, -1, 1.2, "3"])
    await assert.rejects(
      analyzeWorkspace(root, { limits: { maxFiles: value } }),
    );
  await assert.rejects(
    analyzeWorkspace(root, { limits: { constructor: 1 } }),
    /Unknown/,
  );
});

test("excludes internal/external/dangling symlinks, state and binary files", async (t) => {
  const { root, write } = fixture(t);
  write("src/ok.ts", "export const okay=1");
  write(".private/secret.ts", "SENSITIVE_STATE");
  write("node_modules/a.ts", "DEPENDENCY_BODY");
  write("bad.ts", Buffer.from([0, 65]));
  fs.symlinkSync(path.join(root, "src"), path.join(root, "linked-dir"));
  fs.symlinkSync(path.join(root, "src/ok.ts"), path.join(root, "linked.ts"));
  fs.symlinkSync("/etc/passwd", path.join(root, "external.ts"));
  fs.symlinkSync("/missing-pleb-test", path.join(root, "dangling.ts"));
  const report = await analyzeWorkspace(root);
  assert.deepEqual(
    report.sources.map((f) => f.path),
    ["src/ok.ts"],
  );
  await assert.rejects(
    analyzeWorkspace(root, { path: "linked-dir/ok.ts" }),
    /links/,
  );
  await assert.rejects(analyzeWorkspace(root, { path: "linked.ts" }), /links/);
});

test("host per-file policy cannot be overridden by subtree selection", async (t) => {
  const { root, write } = fixture(t);
  write("src/allowed.ts", "export const permitted=1;");
  write("src/private.ts", "export const forbidden=1;");
  const report = await analyzeWorkspace(root, {
    path: "src",
    includePath: (file) => file === "src/allowed.ts",
  });
  assert.deepEqual(
    report.sources.map((f) => f.path),
    ["src/allowed.ts"],
  );
});

test("counts ignored entries and makes file/byte/depth clipping visible", async (t) => {
  const { root, write } = fixture(t);
  for (let i = 0; i < 20; i++) write(`ignored-${i}.txt`, "x");
  write("src/a.ts", "export const a=1;");
  write("src/deep/b.ts", "export const b=2;");
  write("large.ts", "x".repeat(300));
  const entries = await analyzeWorkspace(root, { limits: { maxEntries: 3 } });
  assert.ok(entries.counts.entries <= 4);
  assert.ok(entries.limitations.some((s) => /entry limit/.test(s)));
  const bytes = await analyzeWorkspace(root, {
    limits: { maxFileBytes: 100, maxTotalBytes: 100, maxDepth: 1 },
  });
  assert.ok(bytes.counts.bytes <= 101);
  assert.ok(bytes.limitations.some((s) => /byte limit/.test(s)));
  assert.ok(bytes.limitations.some((s) => /depth limit/.test(s)));
  const files = await analyzeWorkspace(root, { limits: { maxFiles: 1 } });
  assert.ok(files.counts.files <= 1);
  assert.ok(files.limitations.some((s) => /inventory limit/.test(s)));
});

test("bounds AST/facts separately and redacted labels never resolve as a different import", async (t) => {
  const { root, write } = fixture(t);
  write(
    "a.ts",
    'export const a=1; export const b=2; fetch("private"); import("https://user:SECRET@example.org/module?key=SECRET"); import("./b\\u0000");',
  );
  write("b?.ts", "export const b=1;");
  const report = await analyzeWorkspace(root);
  const altered = report.sources
    .find((f) => f.path === "a.ts")
    .facts.filter((f) => f.labelAltered);
  assert.equal(altered.length, 2);
  assert.ok(
    altered.every(
      (f) => f.resolution === "unresolved-in-selection" && !f.target,
    ),
  );
  assert.ok(!JSON.stringify(report).includes("SECRET"));
  const clipped = await analyzeWorkspace(root, { limits: { maxFacts: 1 } });
  assert.ok(clipped.omissions.facts > 0);
  assert.equal(clipped.sources[0].astLimited, false);
  const ast = await analyzeWorkspace(root, { limits: { maxAstNodes: 1 } });
  assert.ok(ast.sources[0].astLimited);
  assert.equal(ast.sources[0].omittedFacts, 0);
});

test("validates manifests, hides scripts and records declaration limits", async (t) => {
  const { root, write } = fixture(t);
  write(
    "package.json",
    JSON.stringify({
      name: "fixture",
      main: "index.js",
      scripts: { evil: "SECRET_BODY" },
      dependencies: Object.fromEntries(
        Array.from({ length: 150 }, (_, i) => ["dep" + i, "1"]),
      ),
    }),
  );
  write("bad/package.json", "null");
  const report = await analyzeWorkspace(root);
  assert.equal(report.manifests.length, 1);
  assert.deepEqual(report.manifests[0].declaredEntries, ["index.js"]);
  assert.equal(report.manifests[0].dependencies.length, 128);
  assert.ok(!JSON.stringify(report).includes("SECRET_BODY"));
  assert.ok(report.limitations.some((s) => /declarations omitted/.test(s)));
  assert.ok(report.limitations.some((s) => /Invalid package/.test(s)));
});

test("returns valid bounded JSON under output pressure and does not execute source", async (t) => {
  const { root, write } = fixture(t);
  for (let i = 0; i < 25; i++)
    write(`file${i}.ts`, "export const " + "x".repeat(120) + i + "=1;");
  write(
    "dangerous.js",
    'require("node:fs").writeFileSync("' +
      path.join(root, "EXECUTED") +
      '", "bad");',
  );
  const report = await analyzeWorkspace(root, {
    limits: { maxOutputBytes: 4096 },
  });
  assert.ok(Buffer.byteLength(JSON.stringify(report)) <= 4096);
  assert.doesNotThrow(() => JSON.parse(JSON.stringify(report)));
  assert.ok(report.omissions.sources + report.omissions.facts > 0);
  assert.ok(!fs.existsSync(path.join(root, "EXECUTED")));
});

test("parser deadline handles pathological source without leaving a target process", async (t) => {
  const { root, write } = fixture(t);
  write("deep.ts", "(".repeat(150000) + "1" + ")".repeat(150000));
  const started = Date.now();
  const report = await analyzeWorkspace(root, { limits: { timeoutMs: 100 } });
  assert.ok(Date.now() - started < 4000);
  assert.ok(report.limitations.some((s) => /limit|resource/.test(s)));
});

test("standalone CLI requires an explicit root and emits analysis JSON", (t) => {
  const { root, write } = fixture(t);
  write("a.ts", "export const a=1;");
  const cli = path.join(__dirname, "../dist/cli.js");
  assert.notEqual(
    spawnSync(process.execPath, [cli], { encoding: "utf8" }).status,
    0,
  );
  const run = spawnSync(process.execPath, [cli, "--workspace", root], {
    encoding: "utf8",
  });
  assert.equal(run.status, 0, run.stderr);
  assert.equal(JSON.parse(run.stdout).sources[0].path, "a.ts");
});

test("smallest output budget handles Unicode selectors and archive/nonregular exclusions", async (t) => {
  const { root, write } = fixture(t);
  const selection = Array.from({ length: 5 }, () => "界".repeat(60)).join("/");
  write(selection + "/a.ts", "export const okay=1;");
  write("archives/a.ts", "ARCHIVED_SOURCE");
  const report = await analyzeWorkspace(root, {
    path: selection,
    limits: { maxOutputBytes: 4096 },
  });
  assert.ok(Buffer.byteLength(JSON.stringify(report)) <= 4096);
  await assert.rejects(
    analyzeWorkspace(root, { path: "界".repeat(400) }),
    /1024 bytes/,
  );
  await assert.rejects(
    analyzeWorkspace(root, { path: "archives" }),
    /excluded/,
  );
  if (process.platform === "linux") {
    const pipe = path.join(root, "pipe.ts");
    assert.equal(spawnSync("mkfifo", [pipe]).status, 0);
    const all = await analyzeWorkspace(root);
    assert.ok(
      !all.sources.some(
        (file) => file.path === "pipe.ts" || file.path.startsWith("archives/"),
      ),
    );
  }
});

test("valid UTF-8 replacement characters are source data, malformed bytes are excluded", async (t) => {
  const { root, write } = fixture(t);
  write("valid.ts", 'export const label="\uFFFD";');
  write("invalid.ts", Buffer.from([0xc3, 0x28]));
  const report = await analyzeWorkspace(root);
  assert.deepEqual(
    report.sources.map((f) => f.path),
    ["valid.ts"],
  );
  assert.ok(report.limitations.some((s) => /invalid UTF-8/.test(s)));
});

test("large Cargo workspaces retain every crate summary and expose stable continuation pages", async (t) => {
  const crateNames = ["atlas", "beacon", "cipher", "delta", "ember", "zeta"];
  const makeWorkspace = (reverse) => {
    const fixtureRoot = fs.mkdtempSync(
      path.join(os.tmpdir(), "pleb-cargo-workspace-"),
    );
    t.after(() => fs.rmSync(fixtureRoot, { recursive: true, force: true }));
    const write = (name, content) => {
      const file = path.join(fixtureRoot, name);
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, content);
    };
    const members = crateNames.map((name) => `crates/${name}`);
    write(
      "Cargo.toml",
      `[workspace]\nmembers = [${members.map(JSON.stringify).join(", ")}]\nresolver = "2"\n`,
    );
    const ordered = reverse ? [...crateNames].reverse() : crateNames;
    for (const name of ordered) {
      write(
        `crates/${name}/Cargo.toml`,
        `[package]\nname = ${JSON.stringify(name)}\nversion = "0.1.0"\n`,
      );
      for (let file = 0; file < 3; file++) {
        const facts = Array.from(
          { length: 12 },
          (_, index) =>
            `pub fn ${name}_${file}_${index}_${"long_name_".repeat(4)}() { helper_${index}(); }`,
        ).join("\n");
        write(
          `crates/${name}/src/${file === 0 ? "lib" : `part_${file}`}.rs`,
          facts,
        );
      }
    }
    for (let index = 0; index < 8; index++)
      write(
        `aaa_companions/early_${index}.rs`,
        `pub fn companion_${index}() { helper(); }\n`,
      );
    return fixtureRoot;
  };
  const limits = { maxFiles: 32, maxFacts: 120, maxOutputBytes: 8192 };
  const firstRoot = makeWorkspace(false);
  const secondRoot = makeWorkspace(true);
  const first = await analyzeWorkspace(firstRoot, { limits });
  const reordered = await analyzeWorkspace(secondRoot, { limits });
  assert.deepEqual(
    first,
    reordered,
    "filesystem creation order must not change the bounded plan",
  );
  assert.equal(first.schemaVersion, 2);
  assert.equal(first.pagination.strategy, "cargo-workspace-round-robin");
  assert.deepEqual(
    first.modules.map((module) => module.name),
    crateNames,
  );
  assert.ok(first.modules.every((module) => module.sourceFiles === 3));
  assert.ok(first.modules.every((module) => module.status !== "unread"));
  assert.ok(first.omissions.sources > 0 || first.omissions.facts > 0);
  assert.ok(Buffer.byteLength(JSON.stringify(first)) <= limits.maxOutputBytes);
  assert.ok(
    first.pagination.next,
    "a clipped result must locate its deterministic next page",
  );

  const next = await analyzeWorkspace(firstRoot, {
    limits,
    page: first.pagination.next,
  });
  assert.equal(next.pagination.plan, first.pagination.plan);
  assert.equal(next.pagination.cursor, first.pagination.next);
  assert.notDeepEqual(
    next.sources.map((source) => [
      source.path,
      source.facts.map((fact) => [fact.kind, fact.line, fact.name]),
    ]),
    first.sources.map((source) => [
      source.path,
      source.facts.map((fact) => [fact.kind, fact.line, fact.name]),
    ]),
  );

  fs.writeFileSync(
    path.join(firstRoot, "crates/zeta/src/new.rs"),
    "pub fn changed_inventory() {}\n",
  );
  await assert.rejects(
    analyzeWorkspace(firstRoot, { limits, page: first.pagination.next }),
    /cursor does not match/,
  );
});
