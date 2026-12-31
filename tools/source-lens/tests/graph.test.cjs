const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { buildSourceGraph } = require("../dist/graph.js");

async function fixture(files, fn) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "lens-graph-"));
  try {
    for (const [name, source] of Object.entries(files)) {
      const target = path.join(root, name);
      await fs.mkdir(path.dirname(target), { recursive: true });
      await fs.writeFile(target, source);
    }
    return await fn(root);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
}
const symbols = (graph) => graph.nodes.filter((n) => n.kind === "symbol");
const calls = (graph) => graph.edges.filter((n) => n.kind === "calls");
const byId = (graph) => new Map(graph.nodes.map((n) => [n.id, n]));

test("real JS/TS bindings cross files and preserve exact lexical owners", async () => {
  await fixture(
    {
      "a.ts": "export function leaf() { return 1; }\n",
      "b.ts":
        "import {leaf as renamed} from './a';\nexport function outer(){ function inner(){ return renamed(); } return inner(); }\nouter();\nfunction after() {}\n",
      "c.js":
        "import {leaf} from './a.js'; function run(){return leaf()} run();",
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      assert.equal(g.status, "ready");
      assert.ok(
        calls(g).some(
          (e) =>
            nodes.get(e.source).label === "inner" &&
            nodes.get(e.target).label === "leaf",
        ),
      );
      assert.ok(
        calls(g).some(
          (e) =>
            nodes.get(e.source).label === "outer" &&
            nodes.get(e.target).label === "inner",
        ),
      );
      assert.ok(
        calls(g).some(
          (e) =>
            nodes.get(e.source).kind === "file" &&
            nodes.get(e.target).label === "outer",
        ),
      );
      const inner = symbols(g).find((n) => n.label === "inner");
      assert.equal(nodes.get(inner.parent).label, "outer");
      assert.equal(inner.file_id, "file:b.ts");
      assert.ok(
        calls(g).some(
          (e) =>
            nodes.get(e.source).label === "run" &&
            nodes.get(e.target).label === "leaf",
        ),
      );
      for (const node of g.nodes) {
        assert.match(node.sha256, /^[a-f0-9]{64}$/);
        assert.ok(node.line >= 1 && node.end_line >= node.line);
      }
    },
  );
});

test("Python, Rust and C++ syntax establishes local and imported static calls", async () => {
  await fixture(
    {
      "helper.py": "def leaf():\n return 1\n",
      "main.py":
        "from helper import leaf as imported\ndef outer():\n def inner():\n  return imported()\n return inner()\nouter()\n",
      "lib.rs":
        "mod helper; use crate::helper::leaf as imported; fn outer(){ fn inner(){} inner(); imported(); }",
      "helper.rs": "pub fn leaf() {}",
      "helper.hpp": "inline int leaf(){return 1;}",
      "main.cpp":
        '#include "helper.hpp"\nint outer(){ return leaf(); } int main(){return outer();}',
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      for (const language of ["python", "rust", "cpp"]) {
        assert.ok(
          calls(g).some(
            (e) =>
              nodes.get(e.source).language === language &&
              nodes.get(e.source).label ===
                (language === "python" ? "inner" : "outer") &&
              nodes.get(e.target).label === "leaf",
          ),
          language + " imported call",
        );
        assert.ok(
          g.edges.some(
            (e) =>
              e.kind === "imports" && nodes.get(e.source).language === language,
          ),
          language + " import",
        );
      }
      for (const language of ["python", "rust"]) {
        const inner = symbols(g).find(
          (n) => n.language === language && n.label === "inner",
        );
        assert.equal(nodes.get(inner.parent).label, "outer");
      }
    },
  );
});

test("duplicate and shadowed names remain ambiguous or unresolved", async () => {
  await fixture(
    {
      "a.py":
        "def duplicate(): pass\ndef duplicate(): pass\ndef outer():\n duplicate()\ndef target(): pass\ndef caller(target):\n target()\n",
      "a.ts":
        "function target(){} function caller(target:()=>void){ target() } const value:any={}; value[choose()]();",
      "a.cpp":
        "int duplicate(int x){return x;} int duplicate(double x){return 1;} int run(){return duplicate(1);}",
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      assert.equal(
        calls(g).filter((e) => nodes.get(e.target).label === "duplicate")
          .length,
        0,
      );
      assert.equal(
        calls(g).filter(
          (e) =>
            nodes.get(e.source).label === "caller" &&
            nodes.get(e.target).label === "target",
        ).length,
        0,
      );
      assert.ok(
        g.unresolved.some(
          (u) => u.reason === "ambiguous-binding" && u.name === "duplicate",
        ),
      );
      assert.ok(g.unresolved.some((u) => u.reason === "computed-call"));
    },
  );
});

test("comments and literal text never invent declarations, calls or HTTP clients", async () => {
  await fixture(
    {
      "a.ts":
        "// function ghost(){fetch('/api/fake')}\nconst text = \"ghost(); fetch('/api/fake')\"; function real(){} real();",
      "a.py":
        "# def ghost(): ghost()\ntext = 'ghost()'\ndef real(): pass\nreal()",
      "a.rs":
        '// fn ghost(){ghost();}\nfn real(){let s="ghost()";} fn main(){real();}',
      "a.cpp":
        '// void ghost(){ghost();}\nvoid real(){const char *s="ghost()";} int main(){real();}',
    },
    async (root) => {
      const g = await buildSourceGraph(root);
      assert.equal(g.http_clients.length, 0);
      assert.equal(
        symbols(g).some((n) => n.label.includes("ghost")),
        false,
      );
      assert.equal(
        g.edges.some((n) => n.label.includes("ghost")),
        false,
      );
      assert.equal(
        g.unresolved.some((n) => n.name.includes("ghost")),
        false,
      );
    },
  );
});

test("native parameter patterns, variable declarations and lambda owners do not invent bindings", async () => {
  await fixture(
    {
      "a.py":
        "def target(): pass\ndef caller(target=None):\n target()\ndef tuplecaller():\n (target,x)=value\n target()\ndef lam():\n return lambda target: target()\n",
      "a.rs":
        "fn target(){} fn caller((target,x):(fn(),i32)){ target(); } fn lam(){ let f=|target| target(); }",
      "a.cpp":
        "void target(){} void caller(void (*target)()){target();} void local(){int target; target();} void lam(){auto x=[](int target){target();};}",
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      assert.equal(
        calls(g).filter((e) => nodes.get(e.target).label === "target").length,
        0,
      );
      for (const language of ["python", "rust", "cpp"]) {
        const lambda = symbols(g).find(
          (n) => n.language === language && n.label.startsWith("[lambda@"),
        );
        assert.ok(lambda, language + " lambda symbol");
        assert.ok(
          g.unresolved.some(
            (u) => u.owner === lambda.id && u.name === "target",
          ),
          language + " lambda call owner",
        );
      }
    },
  );
});

test("namespace calls resolve only exact observed ancestry and imports retain reassignment uncertainty", async () => {
  await fixture(
    {
      "a.cpp":
        "namespace n { int leaf(){return 1;} } int main(){return n::leaf();}",
      "helper.py": "def leaf(): pass\n",
      "a.py": "import helper as h\nh.leaf()\nh=other\nh.leaf()\n",
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      assert.ok(
        calls(g).some(
          (e) => e.label === "n::leaf" && nodes.get(e.target).label === "leaf",
        ),
      );
      assert.equal(
        calls(g).some((e) => e.evidence[0].path === "a.py"),
        false,
      );
      assert.ok(
        g.unresolved.some((u) => u.path === "a.py" && u.name === "h.leaf"),
      );
    },
  );
});

test("clipped definitions never give calls a false enclosing owner and output caps stay bounded", async () => {
  await fixture(
    {
      "a.ts": "function outer(){function inner(){ outer(); }} outer();",
      "z.ts": "function last(){} last();",
    },
    async (root) => {
      const g = await buildSourceGraph(root, {
        limits: { maxSymbolsPerFile: 1 },
      });
      assert.equal(
        calls(g).some((e) => e.evidence[0].path === "a.ts"),
        false,
      );
      const capped = await buildSourceGraph(root, {
        limits: { maxOutputBytes: 4096 },
      });
      assert.ok(Buffer.byteLength(JSON.stringify(capped)) <= 4096);
      assert.equal(capped.source_manifest.length, 2);
      const ids = new Set(capped.nodes.map((n) => n.id));
      assert.ok(
        capped.edges.every((e) => ids.has(e.source) && ids.has(e.target)),
      );
      await assert.rejects(
        buildSourceGraph(root, { limits: { maxFiles: 1, maxNodes: 0 } }),
      );
    },
  );
});

test("fetch routes use AST literal paths and static method, respecting shadowing", async () => {
  await fixture(
    {
      "a.ts":
        "fetch('/api/known?x=secret', {method:'POST'}); fetch(`/api/items?q=${term}`); fetch(`/api/items/${id}`); fetch(path); fetch('/api/x', {method: m}); function local(fetch:any){fetch('/api/fake')}",
    },
    async (root) => {
      const g = await buildSourceGraph(root);
      assert.deepEqual(
        g.http_clients.map((c) => [c.route, c.method]),
        [
          ["/api/known", "POST"],
          ["/api/items", "GET"],
        ],
      );
      assert.equal(g.unresolved.filter((u) => u.kind === "http").length, 3);
      assert.equal(JSON.stringify(g.http_clients).includes("secret"), false);
    },
  );
});

test("unsupported fetch options never fabricate default GET method evidence", async () => {
  const source = [
    "const method='POST'; const key='method'; const options={method:'POST'}; const headers={};",
    "fetch('/api/shorthand', {method});",
    "fetch('/api/computed-literal', {['method']:'POST'});",
    "fetch('/api/computed-dynamic', {[key]:'POST'});",
    "fetch('/api/getter', {get method(){return 'POST'}});",
    "fetch('/api/setter', {set method(value){}});",
    "fetch('/api/function', {method(){return 'POST'}});",
    "fetch('/api/spread', {...options});",
    "fetch('/api/spread-first', {...options, method:'POST'});",
    "fetch('/api/spread-last', {method:'POST', ...options});",
    "fetch('/api/prototype', {__proto__:{method:'POST'}});",
    "fetch('/api/other-shorthand', {headers});",
    "fetch('/api/plain', {method:'POST'});",
    "fetch('/api/quoted', {'method':'DELETE'});",
    "fetch('/api/default');",
    "fetch('/api/empty', {});",
    "fetch('/api/nonmethod', {headers:{accept:'application/json'}});",
  ].join("\n");
  await fixture({ "a.ts": source }, async (root) => {
    const g = await buildSourceGraph(root);
    assert.deepEqual(
      g.http_clients.map((c) => [c.route, c.method]),
      [
        ["/api/plain", "POST"],
        ["/api/quoted", "DELETE"],
        ["/api/default", "GET"],
        ["/api/empty", "GET"],
        ["/api/nonmethod", "GET"],
      ],
    );
    const unresolved = g.unresolved.filter((u) => u.kind === "http");
    assert.equal(unresolved.length, 11);
    assert.deepEqual(
      unresolved.map((u) => u.line),
      Array.from({ length: 11 }, (_, index) => index + 2),
    );
    assert.ok(unresolved.every((u) => u.reason === "dynamic-path-or-method"));
  });
});

test("JS/TS reassigned function and receiver bindings remain explicit unknowns", async () => {
  await fixture(
    {
      "a.ts":
        "function leaf(){} leaf=other; leaf(); let arrow=()=>1; arrow=other; arrow(); let obj={method(){}}; obj=other; obj.method(); const stable=()=>2; stable();",
    },
    async (root) => {
      const g = await buildSourceGraph(root),
        nodes = byId(g);
      assert.equal(
        calls(g).filter((e) =>
          ["leaf", "arrow", "method"].includes(nodes.get(e.target).label),
        ).length,
        0,
      );
      assert.equal(
        g.unresolved.filter((u) => u.reason === "reassigned-binding").length,
        3,
      );
      assert.ok(calls(g).some((e) => nodes.get(e.target).label === "stable"));
    },
  );
});

test("per-file symbol cap preserves later module inventory and marks omissions", async () => {
  await fixture(
    {
      "a.ts": "function first(){} function clipped(){} clipped();",
      "z.ts": "function last(){} last();",
    },
    async (root) => {
      const g = await buildSourceGraph(root, {
        limits: { maxSymbolsPerFile: 1 },
      });
      assert.equal(g.source_manifest.length, 2);
      assert.equal(g.status, "partial");
      assert.ok(symbols(g).some((n) => n.label === "last"));
      assert.equal(
        g.source_manifest.find((f) => f.path === "a.ts").omitted_symbols,
        1,
      );
      assert.ok(g.analysis.coverage.omissions.symbols >= 1);
    },
  );
});

test("AST limits, byte limits and unsupported languages are explicit", async () => {
  await fixture(
    {
      "a.ts": "function target(){return 1;} target();",
      "b.ts": "x".repeat(100),
      "other.ipynb": '{"cells":[]}',
    },
    async (root) => {
      const g = await buildSourceGraph(root, {
        limits: { maxAstNodesPerFile: 2, maxFileBytes: 60 },
      });
      assert.equal(
        g.source_manifest.find((f) => f.path === "b.ts").status,
        "byte-limit",
      );
      assert.ok(g.source_manifest.find((f) => f.path === "a.ts").ast_limited);
      assert.equal(calls(g).length, 0);
      assert.equal(g.analysis.coverage.unsupported[".ipynb"], 1);
    },
  );
});

test("parsed-file budget preserves complete later file and major-module inventory", async () => {
  await fixture(
    { "alpha/a.ts": "function first(){}", "zeta/z.ts": "function last(){}" },
    async (root) => {
      const g = await buildSourceGraph(root, { limits: { maxFiles: 1 } });
      assert.equal(g.source_manifest.length, 2);
      assert.equal(g.analysis.coverage.inventory_complete, true);
      assert.equal(
        g.source_manifest.find((f) => f.path === "zeta/z.ts").status,
        "file-limit",
      );
      assert.equal(
        g.source_manifest.find((f) => f.path === "zeta/z.ts").sha256,
        "",
      );
      assert.ok(
        g.analysis.coverage.module_inventory.some(
          (m) =>
            m.path === "zeta" && m.source_files === 1 && m.parsed_files === 0,
        ),
      );
      assert.equal(
        g.nodes.some((n) => n.path === "zeta/z.ts"),
        false,
      );
      assert.equal(g.status, "partial");
    },
  );
});

test("private, dependency, hidden and symlink paths are not read even directly", async () => {
  await fixture(
    {
      "a.ts": "function real(){}",
      ".agents/secret.ts": "function secret(){}",
      "node_modules/dep.ts": "function dep(){}",
      "memories/private.ts": "function secret(){}",
      "tests/test.ts": "function test(){}",
    },
    async (root) => {
      await fs.symlink(path.join(root, "a.ts"), path.join(root, "linked.ts"));
      const g = await buildSourceGraph(root);
      assert.deepEqual(
        g.source_manifest.map((f) => f.path),
        ["a.ts"],
      );
      assert.equal(g.analysis.coverage.symlinks, 1);
      for (const selection of [
        "../outside",
        ".agents",
        "node_modules/dep.ts",
        "linked.ts",
      ])
        await assert.rejects(buildSourceGraph(root, { path: selection }));
      assert.equal(
        (await buildSourceGraph(root, { path: "tests" })).source_manifest[0]
          .path,
        "tests/test.ts",
      );
    },
  );
});

test("real memory application modules are included while memory data stays excluded", async () => {
  await fixture(
    {
      "memory_lifecycle.py": "def maintain(): pass",
      "compress_memory.py": "def compress(): pass",
      "memory_lifecycle/module.py": "def service(): pass",
      "memory/private.py": "def secret(): pass",
    },
    async (root) => {
      const g = await buildSourceGraph(root);
      assert.deepEqual(g.source_manifest.map((f) => f.path).sort(), [
        "compress_memory.py",
        "memory_lifecycle.py",
        "memory_lifecycle/module.py",
      ]);
    },
  );
});

test("generated bundles and test output cannot enter the graph through default or explicit selections", async () => {
  const generated = [
    "release-bundle",
    "release_bundle",
    "release-bundle-copy",
    "build-bundle",
    "package-bundle",
    "review-bundle",
    "test-results",
    "playwright-report",
    "blob-report",
    "build",
    "dist",
    "nested/release-bundle",
  ];
  const files = {
    "memory_lifecycle.py": "def maintain(): pass",
    "release_tools/example.py": "def package_source(): pass",
  };
  for (const directory of generated)
    files[`${directory}/example.py`] = "def generated_copy(): pass";
  await fixture(files, async (root) => {
    const g = await buildSourceGraph(root);
    assert.deepEqual(g.source_manifest.map((f) => f.path).sort(), [
      "memory_lifecycle.py",
      "release_tools/example.py",
    ]);
    assert.equal(
      g.nodes.some((n) => n.label === "generated_copy"),
      false,
    );
    for (const directory of generated) {
      await assert.rejects(
        buildSourceGraph(root, { path: directory }),
        /Excluded/,
      );
      await assert.rejects(
        buildSourceGraph(root, { path: `${directory}/example.py` }),
        /Excluded/,
      );
    }
    assert.equal(
      (await buildSourceGraph(root, { path: "memory_lifecycle.py" }))
        .source_manifest.length,
      1,
    );
  });
});

test("graph CLI emits one JSON document and never executes target code or changes target", async () => {
  await fixture(
    {
      "index.js":
        "require('node:fs').writeFileSync('EXECUTED','bad'); function leaf(){} leaf();",
    },
    async (root) => {
      const before = await fs.readFile(path.join(root, "index.js"));
      const result = spawnSync(
        process.execPath,
        [path.join(__dirname, "../dist/graph-cli.js"), "--workspace", root],
        { encoding: "utf8", timeout: 15000, cwd: root },
      );
      assert.equal(result.status, 0, result.stderr);
      assert.equal(result.stderr, "");
      assert.ok(JSON.parse(result.stdout).nodes.length);
      assert.equal(result.stdout.trim().split("\n").length, 1);
      assert.deepEqual(await fs.readdir(root), ["index.js"]);
      assert.deepEqual(await fs.readFile(path.join(root, "index.js")), before);
      const bad = spawnSync(
        process.execPath,
        [
          path.join(__dirname, "../dist/graph-cli.js"),
          "--workspace",
          root,
          "--path",
          "../bad",
        ],
        { encoding: "utf8" },
      );
      assert.notEqual(bad.status, 0);
      assert.equal(bad.stdout, "");
      assert.match(bad.stderr, /traversing/);
    },
  );
});

test("REA application packets share source hashes and never claim runtime use", async () => {
  await fixture(
    {
      "main.js":
        "export async function load(){ return fetch('https://example.test/api/items?token=private#hidden'); }\nload();\n",
    },
    async (root) => {
      const graph = await buildSourceGraph(root);
      const file = graph.source_manifest.find(
        (item) => item.path === "main.js",
      );
      const analysis = graph.application_analysis.find(
        (item) => item.path === "main.js",
      );
      assert.equal(analysis.engine, "rea-static");
      assert.equal(analysis.pin, "e55ef7213515ba204c3d88a4487b4ee6a2773b06");
      assert.equal(analysis.sha256, file.sha256);
      assert.equal(analysis.status, "complete");
      const findings = graph.derived_packets.filter(
        (item) => item.path === "main.js",
      );
      assert.ok(findings.length > 0);
      assert.equal(
        new Set(findings.map((item) => item.id)).size,
        findings.length,
      );
      for (const item of findings) {
        assert.equal(item.sha256, file.sha256);
        assert.ok(item.line >= 1 && item.end_line >= item.line);
        assert.equal(item.engine, "rea-static");
      }
      assert.ok(!JSON.stringify(findings).includes("token=private"));
      assert.equal(graph.analysis.runtime_verified, false);
    },
  );
});

test("excludes runtime/releases and qualifications while keeping src/runtime and unique same-line symbols", async () => {
  await fixture(
    {
      "src/runtime/worker.py": "def run_worker():\n    return 1\n",
      "runtime/releases/anisguard-v2/worker.py": "def sealed_copy():\n    return 2\n",
      "runtime/qualifications/q1/worker.py": "def qual_copy():\n    return 3\n",
      "packages/anisguard-runtime/versions/v1/worker.py": "def vendored_copy():\n    return 4\n",
      "Deploy-Tool.ps1": "param([string]$Alpha, [string]$Beta)\nfunction Run-Tool { return $Alpha }\n",
    },
    async (root) => {
      const graph = await buildSourceGraph(root);
      assert.deepEqual(graph.source_manifest.map((f) => f.path).sort(), [
        "Deploy-Tool.ps1",
        "src/runtime/worker.py",
      ]);
      const ids = graph.nodes.map((n) => n.id);
      assert.equal(new Set(ids).size, ids.length);
      await assert.rejects(
        buildSourceGraph(root, { path: "runtime/releases" }),
        /Excluded/,
      );
      await assert.rejects(
        buildSourceGraph(root, { path: "runtime/qualifications" }),
        /Excluded/,
      );
      await assert.rejects(
        buildSourceGraph(root, { path: "packages/anisguard-runtime/versions" }),
        /Excluded/,
      );
    },
  );
});

test("Python from-package imports resolve concrete submodules before package __init__.py", async () => {
  await fixture(
    {
      "pkg/__init__.py": "PKG_CONST = 1\n",
      "pkg/sub_a.py": "def fn_a():\n    return 1\n",
      "pkg/sub_b.py": "def fn_b():\n    return 2\n",
      "mod_file.py": "def helper():\n    return 3\n",
      "consumer.py":
        "from pkg import sub_a, sub_b, PKG_CONST\n" +
        "from mod_file import helper\n",
    },
    async (root) => {
      const graph = await buildSourceGraph(root);
      const targets = graph.edges
        .filter((e) => e.source === "file:consumer.py" && e.kind === "imports")
        .map((e) => e.target)
        .sort();
      assert.deepEqual(targets, [
        "file:mod_file.py",
        "file:pkg/__init__.py",
        "file:pkg/sub_a.py",
        "file:pkg/sub_b.py",
      ]);
    },
  );
});

test("large C++ sources exceeding maxFileBytes retain byte-limit status while emitting bounded include edges", async () => {
  await fixture(
    {
      "src/helper.hpp": "#pragma once\nint helper();\n",
      "big_core.cpp":
        '#include "src/helper.hpp"\n' + "// filler line\n".repeat(40) + "int main(){return 0;}\n",
    },
    async (root) => {
      const graph = await buildSourceGraph(root, {
        limits: { maxFileBytes: 120 },
      });
      const entry = graph.source_manifest.find((f) => f.path === "big_core.cpp");
      assert.equal(entry.status, "byte-limit");
      assert.equal(entry.ast_limited, true);
      assert.ok(entry.sha256.length === 64);
      assert.ok(
        graph.edges.some(
          (e) =>
            e.source === "file:big_core.cpp" &&
            e.target === "file:src/helper.hpp" &&
            e.kind === "imports",
        ),
      );
    },
  );
});
