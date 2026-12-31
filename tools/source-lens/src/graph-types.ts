import type { ApplicationAnalysis, SourceFact, SourceLanguage } from "./types";

export interface GraphLimits {
  maxFiles: number;
  maxInventoryFiles: number;
  maxEntries: number;
  maxDepth: number;
  maxFileBytes: number;
  maxTotalBytes: number;
  maxAstNodesPerFile: number;
  maxSymbolsPerFile: number;
  maxReferencesPerFile: number;
  maxNodes: number;
  maxEdges: number;
  maxUnresolved: number;
  maxOutputBytes: number;
  timeoutMs: number;
}
export interface GraphEvidence {
  path: string;
  sha256: string;
  line: number;
  end_line: number;
}
export interface GraphNode extends GraphEvidence {
  id: string;
  kind: "file" | "symbol";
  label: string;
  language: SourceLanguage;
  parent?: string;
  file_id: string;
  symbol_kind?: string;
}
export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "imports" | "calls";
  confidence: "static";
  label: string;
  evidence: GraphEvidence[];
}
export interface GraphUnresolved extends GraphEvidence {
  owner: string;
  kind: "import" | "call" | "http";
  name: string;
  reason: string;
  candidates?: string[];
}
export interface GraphClient extends GraphEvidence {
  owner: string;
  route: string;
  method: string;
}
export interface GraphDerivedPacket
  extends GraphEvidence, Omit<SourceFact, "line"> {
  id: string;
  engine: "rea-static";
  pin: string;
}
export interface GraphSource {
  path: string;
  sha256: string;
  bytes: number;
  language: SourceLanguage;
  status: string;
  symbols: number;
  references: number;
  ast_nodes: number;
  omitted_symbols: number;
  omitted_references: number;
  ast_limited: boolean;
  parse_errors: number;
}
export interface GraphReport {
  schema_version: 1;
  repo_scope: string;
  selection: string;
  graph_id: string;
  generated_at: string;
  status: "ready" | "partial";
  analysis: {
    engine: "Source Lens";
    runtime_verified: false;
    limits: GraphLimits;
    coverage: Record<string, unknown>;
    limitations: string[];
  };
  nodes: GraphNode[];
  edges: GraphEdge[];
  unresolved: GraphUnresolved[];
  http_clients: GraphClient[];
  source_manifest: GraphSource[];
  derived_packets?: GraphDerivedPacket[];
  application_analysis?: (ApplicationAnalysis & GraphEvidence)[];
}
export interface LexicalScope {
  parent?: LexicalScope;
  owner: string;
  bindings: Map<string, (string | null)[]>;
  kind: string;
}
export interface NativeCall extends GraphEvidence {
  owner: string;
  name: string;
  scope: LexicalScope;
}
export interface NativeImport {
  local: string;
  imported: string;
  module: string;
  line: number;
  scope: LexicalScope;
}
