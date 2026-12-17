const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { analyzeWorkspace, buildSourceGraph } = require("../dist/index.js");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "source-lens-polyglot-"));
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
  assert.ok(
    found,
    `Expected ${kind} ${name} in ${file.path}; got ${JSON.stringify(file.facts.map((f) => `${f.kind}:${f.name}`))}`,
  );
  return found;
}

test("parses machine assembly labels, exports, externs, includes, calls and syscalls without comment decoys", async (t) => {
  const { root, write } = fixture(t);
  write("macros.s", "helper:\n  ret\n");
  write(
    "boot.s",
    [
      ".global _start",
      ".extern ext_handler",
      '.include "macros.s"',
      ".section .text",
      "/* call block_decoy */",
      "_start:",
      "  mov rax, 1 ; call inline_decoy",
      "  call helper",
      "  syscall",
      "  ret",
    ].join("\n") + "\n",
  );
  const report = await analyzeWorkspace(root);
  const boot = source(report, "boot.s");
  assert.equal(boot.language, "asm");
  assert.equal(boot.parser, "tree-sitter-wasm");
  assert.equal(boot.parseErrors, 0);
  fact(boot, "export", "_start");
  const ext = fact(boot, "import", "ext_handler");
  assert.equal(ext.dependencyKind, "extern");
  assert.equal(ext.resolution, "external");
  const inc = fact(boot, "import", "macros.s");
  assert.equal(inc.resolution, "observed");
  assert.equal(inc.target, "macros.s");
  fact(boot, "declaration", "_start");
  fact(boot, "call", "helper");
  fact(boot, "signal", "asm.syscall");
  assert.ok(!boot.facts.some((f) => /decoy/i.test(f.name)));
});

test("parses Lua functions, require resolution, dofile and FFI/exec signals without comment/string decoys", async (t) => {
  const { root, write } = fixture(t);
  write(
    "lua/app/util.lua",
    "local M = {}\nfunction M.fmt(x) return x end\nreturn M\n",
  );
  write("boot.lua", "return true\n");
  write(
    "init.lua",
    [
      '-- require("comment.decoy")',
      "local s = \"require('string.decoy')\"",
      'local util = require("app.util")',
      'local ffi = require("ffi")',
      "local function calc(x)",
      "  return util.fmt(x)",
      "end",
      "function M:serve(req)",
      '  dofile("boot.lua")',
      '  ffi.cdef("int printf(const char*, ...);")',
      '  os.execute("echo hi")',
      "  return calc(req)",
      "end",
      "return M",
    ].join("\n") + "\n",
  );
  const report = await analyzeWorkspace(root);
  const init = source(report, "init.lua");
  assert.equal(init.language, "lua");
  assert.equal(init.parser, "tree-sitter-wasm");
  assert.equal(init.parseErrors, 0);
  const utilReq = fact(init, "import", "app.util");
  assert.equal(utilReq.resolution, "observed");
  assert.equal(utilReq.target, "lua/app/util.lua");
  const bootInc = fact(init, "import", "boot.lua");
  assert.equal(bootInc.resolution, "observed");
  assert.equal(bootInc.target, "boot.lua");
  fact(init, "declaration", "calc");
  fact(init, "declaration", "M:serve");
  fact(init, "call", "util.fmt");
  fact(init, "signal", "ffi.cdef");
  fact(init, "signal", "os.execute");
  assert.ok(!init.facts.some((f) => f.name.includes("decoy")));
});

test("parses expanded Tree-sitter WASM languages across systems, functional, Lisp, smart-contract and infra ecosystems", async (t) => {
  const { root, write } = fixture(t);
  write("hdr.h", "int helper(int x);\n");
  write(
    "main.c",
    '#include "hdr.h"\n#include <stdio.h>\nint compute(int x) { return helper(x); }\n',
  );
  write(
    "svc.go",
    'package main\nimport "fmt"\ntype Service struct{}\nfunc (s *Service) Run() { fmt.Println("ok") }\n',
  );
  write("util.zig", "pub fn run() void {}\n");
  write(
    "main.zig",
    'const std = @import("std");\nconst util = @import("./util.zig");\npub fn main() void { util.run(); }\n',
  );
  write(
    "IERC20.sol",
    "pragma solidity ^0.8.24;\ninterface IERC20 { function totalSupply() external view returns (uint256); }\n",
  );
  write(
    "Vault.sol",
    'pragma solidity ^0.8.24;\nimport "./IERC20.sol";\ncontract Vault { function deposit(uint256 a) external { assembly { pop(a) } } }\n',
  );
  write(
    "Main.hs",
    "module Main where\nimport Data.List (sort)\ndata Tree a = Leaf a\nmain = print (sort [1,2])\n",
  );
  write(
    "math.f90",
    "module math\n  use iso_fortran_env\ncontains\n  subroutine solve(x)\n    call helper(x)\n  end subroutine\nend module\n",
  );
  write(
    "main.adb",
    'with Ada.Text_IO;\nprocedure Main is\nbegin\n  Ada.Text_IO.Put_Line("Hi");\nend Main;\n',
  );
  write(
    "worker.ex",
    "defmodule MyApp.Worker do\n  alias MyApp.Util\n  def run(x), do: Util.call(x)\nend\n",
  );
  write("fib.lisp", "(require :alexandria)\n(defun fib (n) (helper n))\n");
  write(
    "kernel.cu",
    "#include <cuda_runtime.h>\n__global__ void kernel(float* x) { device_fn(x); }\n",
  );
  write(
    "schema.proto",
    'syntax = "proto3";\nmessage Req { string id = 1; }\nservice Api { rpc Call(Req) returns (Req); }\n',
  );
  write("Dockerfile", "FROM node:22-alpine\nRUN npm ci\n");
  write("script.sh", "source ./env.sh\nbuild() { echo ok; }\nbuild\n");
  write("env.sh", "export MODE=1\n");

  const report = await analyzeWorkspace(root);
  const cFile = source(report, "main.c");
  assert.equal(cFile.language, "c");
  assert.equal(cFile.parser, "tree-sitter-wasm");
  assert.equal(fact(cFile, "import", "hdr.h").target, "hdr.h");
  fact(cFile, "declaration", "compute");

  const goFile = source(report, "svc.go");
  assert.equal(goFile.language, "go");
  fact(goFile, "import", "fmt");
  fact(goFile, "declaration", "Service");
  fact(goFile, "declaration", "Run");

  const zigFile = source(report, "main.zig");
  assert.equal(zigFile.language, "zig");
  assert.equal(fact(zigFile, "import", "./util.zig").target, "util.zig");
  fact(zigFile, "declaration", "main");

  const solFile = source(report, "Vault.sol");
  assert.equal(solFile.language, "solidity");
  assert.equal(fact(solFile, "import", "./IERC20.sol").target, "IERC20.sol");
  fact(solFile, "declaration", "Vault");
  fact(solFile, "signal", "solidity.inline_assembly");

  const hsFile = source(report, "Main.hs");
  assert.equal(hsFile.language, "haskell");
  fact(hsFile, "import", "Data.List");
  fact(hsFile, "declaration", "Tree");

  const f90File = source(report, "math.f90");
  assert.equal(f90File.language, "fortran");
  fact(f90File, "import", "iso_fortran_env");
  fact(f90File, "declaration", "solve");

  const adaFile = source(report, "main.adb");
  assert.equal(adaFile.language, "ada");
  fact(adaFile, "import", "Ada.Text_IO");
  fact(adaFile, "declaration", "Main");

  const exFile = source(report, "worker.ex");
  assert.equal(exFile.language, "elixir");
  fact(exFile, "declaration", "MyApp.Worker");
  fact(exFile, "declaration", "run");

  const lispFile = source(report, "fib.lisp");
  assert.equal(lispFile.language, "commonlisp");
  fact(lispFile, "declaration", "fib");

  const cuFile = source(report, "kernel.cu");
  assert.equal(cuFile.language, "cuda");
  fact(cuFile, "declaration", "kernel");

  const protoFile = source(report, "schema.proto");
  assert.equal(protoFile.language, "proto");
  fact(protoFile, "declaration", "Req");
  fact(protoFile, "declaration", "Api");

  const dockerFile = source(report, "Dockerfile");
  assert.equal(dockerFile.language, "dockerfile");
  fact(dockerFile, "import", "node:22-alpine");
  fact(dockerFile, "signal", "dockerfile.RUN");

  const shFile = source(report, "script.sh");
  assert.equal(shFile.language, "bash");
  assert.equal(fact(shFile, "import", "./env.sh").target, "env.sh");
  fact(shFile, "declaration", "build");
});

test("parses obscure structural-lexer languages honestly with comment/string decoy immunity", async (t) => {
  const { root, write } = fixture(t);
  write(
    "ir.ll",
    "; define i32 @decoy_fn()\ndeclare i32 @puts(ptr)\ndefine i32 @main() {\n  call i32 @puts(ptr null)\n  ret i32 0\n}\n",
  );
  write(
    "mod.wat",
    ';; (func $decoy)\n(module\n  (import "env" "log" (func $log))\n  (func $run (call $log))\n  (export "run" (func $run))\n)\n',
  );
  write(
    "ledger.cob",
    [
      "      * CALL 'DECOY-PROG'",
      "       IDENTIFICATION DIVISION.",
      "       PROGRAM-ID. PAYROLL.",
      "       PROCEDURE DIVISION.",
      "       MAIN-SEC SECTION.",
      "           COPY 'RATES.CPY'.",
      "           CALL 'TAXCALC'.",
      "           PERFORM WRITE-OUT.",
    ].join("\n") + "\n",
  );
  write(
    "alu.sv",
    '// module decoy_mod;\n`include "defs.svh"\nmodule alu(input logic clk);\n  function logic add(logic a); endfunction\nendmodule\n',
  );
  write("defs.svh", "package defs; endpackage\n");
  write(
    "chip.vhd",
    "-- entity decoy\nlibrary ieee;\nuse ieee.std_logic_1164.all;\nentity adder is end entity;\n",
  );
  write(
    "stack.fth",
    "\\ : decoy-word ;\n( : paren-decoy ; )\n: square dup * ;\n",
  );
  write(
    "logic.pro",
    "% decoy(X).\n:- module(planner, [plan/1]).\n:- use_module(library(lists)).\nplan(X) :- solve(X).\n",
  );
  write(
    "app.pas",
    "{ procedure Decoy; }\nprogram Demo;\nuses SysUtils, Math;\nprocedure Run;\nbegin end.\n",
  );
  write(
    "coin.move",
    "// fun decoy() {}\nmodule 0x1::coin {\n  use 0x1::signer;\n  struct Coin {}\n  public entry fun mint() {}\n}\n",
  );
  write(
    "vault.cairo",
    "// fn decoy() {}\nmod vault;\nuse core::traits;\n#[external]\nfn deposit() {}\n",
  );
  write(
    "pool.vy",
    "# def decoy():\nimport interfaces as iface\n@external\ndef swap():\n    pass\n",
  );
  write(
    "shader.wgsl",
    "// fn decoy() {}\nstruct Uniforms { t: f32 }\n@compute\nfn main() {}\n",
  );
  write(
    "main.odin",
    '// decoy :: proc() {}\npackage main\nimport "core:fmt"\nrun :: proc() {}\n',
  );
  write(
    "core.fs",
    "(* let decoy x = x *)\nmodule Core\nopen System\nlet compute x = x + 1\n",
  );
  write(
    "agent.clj",
    "; (defn decoy [])\n(ns app.agent (:require [clojure.string]))\n(defn step [x] x)\n",
  );
  write("hello.bf", "++++++++[>++++[>++>+++>+++>+<<<<-]>+>+>->>+[<]<-]>>.");

  const report = await analyzeWorkspace(root);
  const checks = [
    ["ir.ll", "llvm", "declaration", "main"],
    ["mod.wat", "wat", "declaration", "run"],
    ["ledger.cob", "cobol", "declaration", "PAYROLL"],
    ["alu.sv", "verilog", "declaration", "alu"],
    ["chip.vhd", "vhdl", "declaration", "adder"],
    ["stack.fth", "forth", "declaration", "square"],
    ["logic.pro", "prolog", "declaration", "planner"],
    ["app.pas", "pascal", "declaration", "Demo"],
    ["coin.move", "move", "declaration", "mint"],
    ["vault.cairo", "cairo", "declaration", "deposit"],
    ["pool.vy", "vyper", "declaration", "swap"],
    ["shader.wgsl", "wgsl", "declaration", "main"],
    ["main.odin", "odin", "declaration", "run"],
    ["core.fs", "fsharp", "declaration", "compute"],
    ["agent.clj", "clojure", "declaration", "step"],
    ["hello.bf", "brainfuck", "signal", "brainfuck.topology"],
  ];
  for (const [file, lang, kind, sym] of checks) {
    const ev = source(report, file);
    assert.equal(ev.language, lang);
    assert.equal(ev.parser, "structural-lexer");
    assert.equal(ev.parseErrors, 0);
    fact(ev, kind, sym);
    assert.ok(
      !ev.facts.some((f) => /decoy/i.test(f.name)),
      `Decoy leaked in ${file}`,
    );
  }
  assert.equal(
    fact(source(report, "alu.sv"), "import", "defs.svh").target,
    "defs.svh",
  );
  assert.ok(report.limitations.some((line) => /structural-lexer/i.test(line)));
});

test("buildSourceGraph extracts symbols and edges across ASM, Lua, Solidity and LLVM IR", async (t) => {
  const { root, write } = fixture(t);
  write("boot.s", ".global entry\nentry:\n  call sub\n  ret\nsub:\n  ret\n");
  write(
    "lua/util.lua",
    "local M = {}\nfunction M.ping() return 1 end\nreturn M\n",
  );
  write(
    "init.lua",
    'local u = require("util")\nfunction main() return u.ping() end\n',
  );
  write(
    "ir.ll",
    "define i32 @entry() {\n  call i32 @helper()\n  ret i32 0\n}\n",
  );

  const graph = await buildSourceGraph(root);
  assert.ok(
    graph.nodes.some((n) => n.label === "entry" && n.language === "asm"),
  );
  assert.ok(
    graph.nodes.some((n) => n.label === "main" && n.language === "lua"),
  );
  assert.ok(
    graph.nodes.some((n) => n.label === "entry" && n.language === "llvm"),
  );
  assert.ok(
    graph.edges.some(
      (e) =>
        e.kind === "imports" &&
        e.source === "file:init.lua" &&
        e.target === "file:lua/util.lua",
    ),
  );
});
