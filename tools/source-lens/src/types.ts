export interface AnalysisLimits {
  maxFiles: number;
  maxEntries: number;
  maxDepth: number;
  maxFileBytes: number;
  maxTotalBytes: number;
  maxAstNodes: number;
  maxFacts: number;
  maxOutputBytes: number;
  timeoutMs: number;
}

export type SourceParserEngine =
  "typescript" | "tree-sitter-wasm" | "structural-lexer";

export type TreeSitterLanguage =
  | "cpp"
  | "rust"
  | "python"
  | "asm"
  | "lua"
  | "c"
  | "go"
  | "java"
  | "csharp"
  | "ruby"
  | "php"
  | "bash"
  | "powershell"
  | "zig"
  | "ada"
  | "fortran"
  | "haskell"
  | "ocaml"
  | "elixir"
  | "erlang"
  | "gleam"
  | "commonlisp"
  | "scheme"
  | "racket"
  | "elisp"
  | "nim"
  | "d"
  | "solidity"
  | "cuda"
  | "glsl"
  | "gdscript"
  | "gdshader"
  | "swift"
  | "kotlin"
  | "scala"
  | "dart"
  | "objc"
  | "perl"
  | "julia"
  | "r"
  | "matlab"
  | "sql"
  | "nix"
  | "hcl"
  | "dockerfile"
  | "cmake"
  | "make"
  | "just"
  | "proto"
  | "graphql"
  | "prisma"
  | "elm"
  | "rescript"
  | "vim"
  | "groovy"
  | "vue"
  | "svelte"
  | "astro"
  | "templ"
  | "latex"
  | "typst"
  | "qmljs";

export type StructuralLexerLanguage =
  | "llvm"
  | "wat"
  | "cobol"
  | "verilog"
  | "vhdl"
  | "forth"
  | "prolog"
  | "pascal"
  | "move"
  | "cairo"
  | "vyper"
  | "wgsl"
  | "odin"
  | "fsharp"
  | "clojure"
  | "brainfuck";

export type SourceLanguage =
  "javascript" | "typescript" | TreeSitterLanguage | StructuralLexerLanguage;

export interface SourceFact {
  kind: "import" | "export" | "signal" | "declaration" | "call";
  line: number;
  name: string;
  typeOnly?: boolean;
  dynamic?: boolean;
  labelAltered?: boolean;
  resolution?: "external" | "observed" | "unresolved-in-selection";
  target?: string;
  dependencyKind?:
    | "include"
    | "module"
    | "use"
    | "from"
    | "require"
    | "import"
    | "source"
    | "copy"
    | "extern";
  includeStyle?: "quoted" | "system";
  relativeLevel?: number;
  importedNames?: string[];
  declarationKind?: string;
  conditional?: boolean;
  modulePath?: string;
  inlineModules?: string[];
  candidates?: string[];
  resolutionBasis?:
    | "observed-module-path"
    | "observed-include-path"
    | "observed-module-declaration";
  category?: string;
  mechanism?: string;
  value?: string;
  metadata?: Record<string, string | number | boolean | null>;
}

export interface ApplicationAnalysis {
  engine: "rea-static";
  pin: string;
  status: "complete" | "partial" | "limited" | "failed";
  inspectedSteps: number;
  parseErrors: number;
  omittedFindings: number;
  limitations: string[];
}

export interface SourceEvidence {
  path: string;
  language: SourceLanguage;
  parser: SourceParserEngine;
  sha256: string;
  bytes: number;
  facts: SourceFact[];
  parseErrors: number;
  omittedFacts: number;
  astLimited: boolean;
  astNodes?: number;
  applicationAnalysis?: ApplicationAnalysis;
}

export interface ManifestEvidence {
  path: string;
  sha256: string;
  format?: "package-json" | "cargo";
  name?: string;
  declaredEntries: string[];
  dependencies: string[];
  workspaceMembers?: string[];
}

export interface ModuleSummary {
  kind: "cargo-crate";
  path: string;
  manifestPath: string;
  name?: string;
  sourceFiles: number;
  parsedFiles: number;
  returnedFiles: number;
  returnedFacts: number;
  omittedFiles: number;
  omittedFacts: number;
  status: "complete" | "partial" | "unread";
}

export interface AnalysisPagination {
  strategy: "cargo-workspace-round-robin" | "lexical";
  plan: string;
  cursor: string | null;
  next: string | null;
  sourceOffset: number;
  totalSources: number;
  inventoryComplete: boolean;
  unknownRemainder: boolean;
}

export interface AnalysisReport {
  schemaVersion: 2;
  operation: "static-source-analysis";
  selection: string;
  sourceDataIsUntrusted: true;
  runtimeVerified: false;
  coverage: "partial";
  limits: AnalysisLimits;
  counts: { entries: number; files: number; bytes: number; skipped: number };
  limitations: string[];
  sources: SourceEvidence[];
  manifests: ManifestEvidence[];
  modules: ModuleSummary[];
  pagination: AnalysisPagination;
  omissions: {
    sources: number;
    manifests: number;
    facts: number;
    modules: number;
  };
  languages: {
    supported: SourceLanguage[];
    inventory: Partial<Record<SourceLanguage, number>>;
    parsed: Partial<Record<SourceLanguage, number>>;
    returned: Partial<Record<SourceLanguage, number>>;
    unsupportedExtensions: Record<string, number>;
  };
}

export interface ParseRequest {
  path: string;
  language?: SourceLanguage;
  source: string;
  maxAstNodes: number;
  maxFacts: number;
  analysisDeadline?: number;
}

export type ParseResult = Pick<
  SourceEvidence,
  | "facts"
  | "parseErrors"
  | "omittedFacts"
  | "astLimited"
  | "astNodes"
  | "applicationAnalysis"
>;
