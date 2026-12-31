# Source Lens upstream notices

The static application-source extractor in `src/vendor/rea/` and its compiled
counterpart in `dist/vendor/rea/` are copied from REA commit
`e55ef7213515ba204c3d88a4487b4ee6a2773b06`, under MIT. The complete original
notice is in `licenses/REA-MIT.txt`. All 73 source files are hash-bound in
`UPSTREAM_PROVENANCE.json` and preserved unchanged. This is selective reuse,
not the entire REA application or its optional providers.

Pinned dependencies are @vscode/tree-sitter-wasm 0.3.1 (MIT), @babel/parser
8.0.4 (MIT), @babel/types 8.0.4 (MIT), @babel/helper-string-parser and
@babel/helper-validator-identifier 8.0.6 (MIT), zod 4.4.3 (MIT), canonicalize 3.0.0
(Apache-2.0) and TypeScript 6.0.3 (Apache-2.0). Their distributed notices,
including TypeScript third-party notices, are retained in `licenses/`.
The lockfile records exact package integrity values.

The WASM bundle includes the Tree-sitter runtime and C++, Rust and Python
grammars from `@vscode/tree-sitter-wasm` 0.3.1 (MIT), plus 59 additional
license-verified ABI-15 Tree-sitter WASM grammars (including Assembly, Lua, C,
Go, Java, C#, Ruby, PHP, Bash, PowerShell, Zig, Ada, Fortran, Haskell, OCaml,
Elixir, Erlang, Gleam, Common Lisp, Scheme, Racket, Emacs Lisp, Nim, D,
Solidity, CUDA, GLSL, GDScript, GDShader, Swift, Kotlin, Scala, Dart,
Objective-C, Perl, Julia, R, MATLAB, SQL, Nix, HCL, Dockerfile, CMake, Make,
Just, Protobuf, GraphQL, Prisma, Elm, ReScript, Vimscript, Groovy, Vue, Svelte,
Astro, Templ, LaTeX, Typst and QMLJS) from pinned `tree-sitter-wasm` 2.0.4
(MIT, SLSA level 3 / Cosign-signed upstream build; see
`licenses/TreeSitterWasm-MIT.txt`). Every activated upstream grammar was audited
for permissive licensing (MIT, Apache-2.0 or MPL-2.0); grammars without an
explicit license file (such as `tree-sitter-clojure`) are not loaded and are
instead handled by the independently authored structural lexer.

The remaining Source Lens orchestration, native adapters and 16-language
structural lexer (LLVM IR, WebAssembly Text, COBOL, Verilog/SystemVerilog,
VHDL, Forth, Prolog, Pascal, Move, Cairo, Vyper, WGSL, Odin, F#, Clojure and
Brainfuck) are independently authored. Target repositories retain their own
licences. Inspection does not authorize incorporating target implementation
into another project.
