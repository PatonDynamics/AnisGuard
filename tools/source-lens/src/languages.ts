import * as path from "node:path";
import {
  SourceLanguage,
  SourceParserEngine,
  StructuralLexerLanguage,
  TreeSitterLanguage,
} from "./types";

export const TREE_SITTER_LANGUAGES: readonly TreeSitterLanguage[] = [
  "cpp",
  "rust",
  "python",
  "asm",
  "lua",
  "c",
  "go",
  "java",
  "csharp",
  "ruby",
  "php",
  "bash",
  "powershell",
  "zig",
  "ada",
  "fortran",
  "haskell",
  "ocaml",
  "elixir",
  "erlang",
  "gleam",
  "commonlisp",
  "scheme",
  "racket",
  "elisp",
  "nim",
  "d",
  "solidity",
  "cuda",
  "glsl",
  "gdscript",
  "gdshader",
  "swift",
  "kotlin",
  "scala",
  "dart",
  "objc",
  "perl",
  "julia",
  "r",
  "matlab",
  "sql",
  "nix",
  "hcl",
  "dockerfile",
  "cmake",
  "make",
  "just",
  "proto",
  "graphql",
  "prisma",
  "elm",
  "rescript",
  "vim",
  "groovy",
  "vue",
  "svelte",
  "astro",
  "templ",
  "latex",
  "typst",
  "qmljs",
];

export const STRUCTURAL_LEXER_LANGUAGES: readonly StructuralLexerLanguage[] = [
  "llvm",
  "wat",
  "cobol",
  "verilog",
  "vhdl",
  "forth",
  "prolog",
  "pascal",
  "move",
  "cairo",
  "vyper",
  "wgsl",
  "odin",
  "fsharp",
  "clojure",
  "brainfuck",
];

export const SUPPORTED_LANGUAGES: SourceLanguage[] = [
  "javascript",
  "typescript",
  ...TREE_SITTER_LANGUAGES,
  ...STRUCTURAL_LEXER_LANGUAGES,
];

const treeSitterSet = new Set<string>(TREE_SITTER_LANGUAGES);
const structuralSet = new Set<string>(STRUCTURAL_LEXER_LANGUAGES);

export function isTreeSitterLanguage(
  language: SourceLanguage | undefined,
): language is TreeSitterLanguage {
  return language !== undefined && treeSitterSet.has(language);
}

export function isStructuralLexerLanguage(
  language: SourceLanguage | undefined,
): language is StructuralLexerLanguage {
  return language !== undefined && structuralSet.has(language);
}

export function parserForLanguage(
  language: SourceLanguage,
): SourceParserEngine {
  if (language === "javascript" || language === "typescript")
    return "typescript";
  if (isTreeSitterLanguage(language)) return "tree-sitter-wasm";
  return "structural-lexer";
}

/** Map SourceLanguage to tree-sitter-wasm grammar directory and filename stem. */
export function wasmGrammarName(language: TreeSitterLanguage): string {
  if (language === "csharp") return "c_sharp";
  return language;
}

const EXACT_BASENAMES: Record<string, SourceLanguage> = {
  dockerfile: "dockerfile",
  makefile: "make",
  gnumakefile: "make",
  "cmakelists.txt": "cmake",
  justfile: "just",
};

const EXTENSION_MAP: Record<string, SourceLanguage> = {
  // TypeScript / JavaScript
  ".ts": "typescript",
  ".mts": "typescript",
  ".cts": "typescript",
  ".tsx": "typescript",
  ".js": "javascript",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".jsx": "javascript",
  // C++ / C / Systems / GPU
  ".cpp": "cpp",
  ".cxx": "cpp",
  ".cc": "cpp",
  ".h": "cpp",
  ".hpp": "cpp",
  ".hxx": "cpp",
  ".hh": "cpp",
  ".ixx": "cpp",
  ".cppm": "cpp",
  ".tpp": "cpp",
  ".inl": "cpp",
  ".c": "c",
  ".rs": "rust",
  ".py": "python",
  ".pyi": "python",
  // Machine Assembly (GAS, NASM, MASM, ARM, RISC-V, 8051)
  ".s": "asm",
  ".asm": "asm",
  ".nasm": "asm",
  ".masm": "asm",
  ".a51": "asm",
  // Lua & embedded scripting
  ".lua": "lua",
  ".luau": "lua",
  // Mainstream backend, JVM, mobile, shell
  ".go": "go",
  ".java": "java",
  ".cs": "csharp",
  ".rb": "ruby",
  ".rake": "ruby",
  ".gemspec": "ruby",
  ".php": "php",
  ".phtml": "php",
  ".sh": "bash",
  ".bash": "bash",
  ".zsh": "bash",
  ".ps1": "powershell",
  ".psm1": "powershell",
  ".psd1": "powershell",
  ".swift": "swift",
  ".kt": "kotlin",
  ".kts": "kotlin",
  ".scala": "scala",
  ".sc": "scala",
  ".dart": "dart",
  ".groovy": "groovy",
  ".gradle": "groovy",
  ".pl": "perl",
  ".pm": "perl",
  ".m": "objc",
  ".mm": "objc",
  ".templ": "templ",
  // Systems, historical & obscure compiled languages
  ".zig": "zig",
  ".nim": "nim",
  ".nims": "nim",
  ".d": "d",
  ".adb": "ada",
  ".ads": "ada",
  ".ada": "ada",
  ".f": "fortran",
  ".for": "fortran",
  ".f77": "fortran",
  ".f90": "fortran",
  ".f95": "fortran",
  ".f03": "fortran",
  ".f08": "fortran",
  // GPU / Game Shaders & Scripting
  ".cu": "cuda",
  ".cuh": "cuda",
  ".glsl": "glsl",
  ".vert": "glsl",
  ".frag": "glsl",
  ".comp": "glsl",
  ".geom": "glsl",
  ".tesc": "glsl",
  ".tese": "glsl",
  ".gd": "gdscript",
  ".gdshader": "gdshader",
  ".gdshaderinc": "gdshader",
  // Functional, BEAM, ML & Lisp family
  ".hs": "haskell",
  ".lhs": "haskell",
  ".ml": "ocaml",
  ".mli": "ocaml",
  ".ex": "elixir",
  ".exs": "elixir",
  ".erl": "erlang",
  ".hrl": "erlang",
  ".gleam": "gleam",
  ".elm": "elm",
  ".res": "rescript",
  ".resi": "rescript",
  ".lisp": "commonlisp",
  ".lsp": "commonlisp",
  ".cl": "commonlisp",
  ".asd": "commonlisp",
  ".scm": "scheme",
  ".ss": "scheme",
  ".sld": "scheme",
  ".rkt": "racket",
  ".el": "elisp",
  // Smart Contracts, Scientific & Query
  ".sol": "solidity",
  ".jl": "julia",
  ".r": "r",
  ".octave": "matlab",
  ".matlab": "matlab",
  ".sql": "sql",
  // Web components, UI, Schema & Infra code
  ".vue": "vue",
  ".svelte": "svelte",
  ".astro": "astro",
  ".qml": "qmljs",
  ".proto": "proto",
  ".graphql": "graphql",
  ".gql": "graphql",
  ".prisma": "prisma",
  ".nix": "nix",
  ".hcl": "hcl",
  ".tf": "hcl",
  ".tfvars": "hcl",
  ".dockerfile": "dockerfile",
  ".cmake": "cmake",
  ".mk": "make",
  ".mak": "make",
  ".just": "just",
  ".vim": "vim",
  ".tex": "latex",
  ".sty": "latex",
  ".cls": "latex",
  ".typ": "typst",
  // Tier 3 structural-lexer: low-level IR, HDL, mainframe, smart-contract, esolang
  ".ll": "llvm",
  ".wat": "wat",
  ".wast": "wat",
  ".cob": "cobol",
  ".cbl": "cobol",
  ".cpy": "cobol",
  ".v": "verilog",
  ".sv": "verilog",
  ".svh": "verilog",
  ".vhd": "vhdl",
  ".vhdl": "vhdl",
  ".fth": "forth",
  ".4th": "forth",
  ".forth": "forth",
  ".pro": "prolog",
  ".plg": "prolog",
  ".pas": "pascal",
  ".pp": "pascal",
  ".dpr": "pascal",
  ".move": "move",
  ".cairo": "cairo",
  ".vy": "vyper",
  ".wgsl": "wgsl",
  ".odin": "odin",
  ".fs": "fsharp",
  ".fsi": "fsharp",
  ".fsx": "fsharp",
  ".clj": "clojure",
  ".cljs": "clojure",
  ".cljc": "clojure",
  ".edn": "clojure",
  ".bb": "clojure",
  ".bf": "brainfuck",
};

export function languageForPath(filename: string): SourceLanguage | undefined {
  const base = path.posix.basename(filename.replace(/\\/g, "/")).toLowerCase();
  if (Object.hasOwn(EXACT_BASENAMES, base)) return EXACT_BASENAMES[base];
  const ext = path.posix.extname(base);
  if (ext && Object.hasOwn(EXTENSION_MAP, ext)) return EXTENSION_MAP[ext];
  return undefined;
}

/** Observed source-like extensions that remain explicitly unsupported. */
export const unsupportedSourceExtension =
  /\.(?:ipynb|abap|vb|vbs|bat|cmd|awk|sed|coffee|hx|cr|tcl|raku|sml|agda|idr|coq|lean|html|css)$/i;
