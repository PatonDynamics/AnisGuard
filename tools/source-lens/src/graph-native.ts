import { Language, Parser, Node } from "@vscode/tree-sitter-wasm";
import { createHash } from "node:crypto";
import { isStructuralLexerLanguage } from "./languages";
import { loadTreeSitterGrammar, parseNative } from "./native-parser";
import { parseStructural } from "./structural-parser";
import type {
  GraphEvidence,
  GraphLimits,
  GraphNode,
  GraphSource,
  LexicalScope,
  NativeCall,
  NativeImport,
} from "./graph-types";
import type { SourceFact, TreeSitterLanguage } from "./types";

const CORE_GRAPH_LANGUAGES = new Set(["cpp", "rust", "python"]);
const digest = (s: string) =>
  createHash("sha256").update(s).digest("hex").slice(0, 24);
const short = (s: string) => s.replace(/\p{Cc}/gu, " ").slice(0, 160);
const declarations: Record<string, string> = {
  function_definition: "function",
  function_item: "function",
  function_signature_item: "function",
  class_definition: "class",
  class_specifier: "class",
  struct_specifier: "struct",
  struct_item: "struct",
  enum_specifier: "enum",
  enum_item: "enum",
  union_specifier: "union",
  union_item: "union",
  trait_item: "trait",
  type_item: "type",
  alias_declaration: "type",
  const_item: "constant",
  static_item: "constant",
  namespace_definition: "namespace",
  mod_item: "module",
  impl_item: "impl",
  lambda: "function",
  lambda_expression: "function",
  closure_expression: "function",
};
function bind(scope: LexicalScope, name: string, id: string | null) {
  if (!name || name.length > 160) return;
  scope.bindings.set(name, [...(scope.bindings.get(name) ?? []), id]);
}
function callableName(node: Node | null, depth = 0): string {
  if (!node || depth > 32) return "[computed]";
  if (
    [
      "identifier",
      "field_identifier",
      "namespace_identifier",
      "type_identifier",
      "self",
      "super",
      "crate",
    ].includes(node.type)
  )
    return short(node.text);
  if (
    [
      "scoped_identifier",
      "scoped_type_identifier",
      "qualified_identifier",
    ].includes(node.type)
  ) {
    const a = node.childForFieldName("path") ?? node.childForFieldName("scope");
    const b = node.childForFieldName("name");
    return `${callableName(a, depth + 1)}::${callableName(b, depth + 1)}`;
  }
  if (["attribute", "field_expression"].includes(node.type)) {
    const a =
      node.childForFieldName("object") ??
      node.childForFieldName("value") ??
      node.childForFieldName("argument");
    const b =
      node.childForFieldName("attribute") ?? node.childForFieldName("field");
    return `${callableName(a, depth + 1)}.${callableName(b, depth + 1)}`;
  }
  if (
    [
      "generic_function",
      "template_function",
      "parenthesized_expression",
    ].includes(node.type)
  )
    return callableName(
      node.childForFieldName("function") ?? node.firstNamedChild,
      depth + 1,
    );
  return "[computed]";
}
function cppDeclarator(node: Node | null): Node | null {
  for (let n = 0; node && n < 32; n++) {
    if (node.type === "function_declarator")
      return node.childForFieldName("declarator");
    node = node.childForFieldName("declarator");
  }
  return null;
}
function patternNames(node: Node | null, depth = 0): string[] {
  if (!node || depth > 32) return [];
  if (node.type === "identifier") return [node.text];
  if (
    [
      "tuple_pattern",
      "list_pattern",
      "pattern_list",
      "list_splat_pattern",
      "dictionary_splat_pattern",
      "mut_pattern",
      "ref_pattern",
      "reference_pattern",
      "slice_pattern",
      "captured_pattern",
      "as_pattern_target",
    ].includes(node.type)
  )
    return node.namedChildren.flatMap((child) =>
      patternNames(child, depth + 1),
    );
  return [];
}
function cppVariableNames(node: Node | null, depth = 0): string[] {
  if (!node || depth > 32) return [];
  if (node.type === "identifier") return [node.text];
  const declared = node.childForFieldName("declarator");
  if (declared) return cppVariableNames(declared, depth + 1);
  if (
    [
      "reference_declarator",
      "parenthesized_declarator",
      "structured_binding_declarator",
    ].includes(node.type)
  )
    return node.namedChildren.flatMap((child) =>
      cppVariableNames(child, depth + 1),
    );
  return [];
}
export async function nativeGraph(
  source: string,
  file: GraphSource,
  limits: GraphLimits,
  deadline: number,
) {
  const fileId = `file:${file.path}`;
  const scope: LexicalScope = {
    owner: fileId,
    kind: "file",
    bindings: new Map(),
  };
  if (!CORE_GRAPH_LANGUAGES.has(file.language)) {
    const parsed = isStructuralLexerLanguage(file.language)
      ? parseStructural({
          path: file.path,
          source,
          language: file.language,
          maxAstNodes: limits.maxAstNodesPerFile,
          maxFacts: Math.max(
            limits.maxSymbolsPerFile,
            limits.maxReferencesPerFile,
          ),
          analysisDeadline: deadline,
        })
      : await parseNative({
          path: file.path,
          source,
          language: file.language as TreeSitterLanguage,
          maxAstNodes: limits.maxAstNodesPerFile,
          maxFacts: Math.max(
            limits.maxSymbolsPerFile,
            limits.maxReferencesPerFile,
          ),
          analysisDeadline: deadline,
        });
    const nodes: GraphNode[] = [];
    const seenNodeIds = new Set<string>();
    const calls: NativeCall[] = [];
    const imports: NativeImport[] = [];
    const facts: SourceFact[] = [];
    file.parse_errors = parsed.parseErrors;
    file.ast_nodes = parsed.astNodes ?? 0;
    file.ast_limited = parsed.astLimited;
    for (const fact of parsed.facts) {
      if (fact.kind === "declaration") {
        const kind = fact.declarationKind ?? "symbol";
        const id = `symbol:${digest(`${file.path}:${fact.line}:${kind}:${fact.name}`)}`;
        if (seenNodeIds.has(id)) continue;
        seenNodeIds.add(id);
        file.symbols++;
        if (nodes.length < limits.maxSymbolsPerFile) {
          nodes.push({
            path: file.path,
            sha256: file.sha256,
            line: fact.line,
            end_line: fact.line,
            id,
            kind: "symbol",
            label: short(fact.name),
            language: file.language,
            parent: fileId,
            file_id: fileId,
            symbol_kind: kind,
          });
          bind(scope, fact.name, id);
        } else {
          file.omitted_symbols++;
          bind(scope, fact.name, null);
        }
      } else if (fact.kind === "call") {
        file.references++;
        if (calls.length < limits.maxReferencesPerFile) {
          calls.push({
            path: file.path,
            sha256: file.sha256,
            line: fact.line,
            end_line: fact.line,
            owner: fileId,
            scope,
            name: short(fact.name),
          });
        } else {
          file.omitted_references++;
        }
      } else if (fact.kind === "import") {
        facts.push(fact);
      }
    }
    return { nodes, calls, imports, facts, scope };
  }

  const language = file.language as "cpp" | "rust" | "python";
  const grammar: Language = await loadTreeSitterGrammar(language);
  const parser = new Parser();
  parser.setLanguage(grammar);
  const tree = parser.parse(source);
  if (!tree) {
    parser.delete();
    throw new Error("No syntax tree");
  }
  const nodes: GraphNode[] = [],
    calls: NativeCall[] = [],
    imports: NativeImport[] = [];
  const evidence = (node: Node): GraphEvidence => ({
    path: file.path,
    sha256: file.sha256,
    line: node.startPosition.row + 1,
    end_line: node.endPosition.row + 1,
  });
  // Iterative syntax traversal retains real ancestry. A preceding declaration
  // is never used to guess the owner of a subsequent call.
  type Frame = { node: Node; scope: LexicalScope; owner: string };
  const stack: Frame[] = [{ node: tree.rootNode, scope, owner: fileId }];
  try {
    file.parse_errors = tree.rootNode.hasError ? 1 : 0;
    while (stack.length) {
      if (
        ++file.ast_nodes > limits.maxAstNodesPerFile ||
        Date.now() > deadline
      ) {
        file.ast_limited = true;
        break;
      }
      const frame = stack.pop()!;
      const node = frame.node;
      let current = frame.scope,
        owner = frame.owner;
      let kind = declarations[node.type];
      let nameNode = node.childForFieldName("name");
      if (language === "cpp" && node.type === "function_definition")
        nameNode = cppDeclarator(node.childForFieldName("declarator"));
      if (
        language === "cpp" &&
        node.type === "function_declarator" &&
        node.parent?.type === "declaration"
      ) {
        kind = "function";
        nameNode = node.childForFieldName("declarator");
      }
      const name = [
        "lambda",
        "lambda_expression",
        "closure_expression",
      ].includes(node.type)
        ? `[lambda@${node.startPosition.row + 1}:${node.startPosition.column + 1}]`
        : node.type === "impl_item"
          ? `impl ${short(node.childForFieldName("type")?.text ?? "anonymous")}`
          : nameNode
            ? short(nameNode.text)
            : "";
      if (kind && name) {
        const id = `symbol:${digest(`${file.path}:${node.startIndex}:${kind}:${name}`)}`;
        file.symbols++;
        if (nodes.length < limits.maxSymbolsPerFile) {
          nodes.push({
            ...evidence(node),
            id,
            kind: "symbol",
            label: name,
            language,
            parent: owner,
            file_id: fileId,
            symbol_kind: kind,
          });
          bind(current, name, id);
          owner = id;
        } else {
          file.omitted_symbols++;
          bind(current, name, null);
        }
        if (
          [
            "function",
            "class",
            "struct",
            "trait",
            "namespace",
            "module",
            "impl",
          ].includes(kind)
        ) {
          let parent = current;
          // Python class locals are not closure variables of its methods.
          if (
            language === "python" &&
            kind === "function" &&
            current.kind === "class"
          )
            parent = current.parent ?? current;
          current = { parent, owner, kind, bindings: new Map() };
        }
      } else if (
        language !== "python" &&
        ["block", "compound_statement", "lambda_expression"].includes(node.type)
      ) {
        current = {
          parent: current,
          owner,
          kind: "block",
          bindings: new Map(),
        };
      }
      // Shadowing facts are recorded even when the initializer is not a known
      // function. They prevent an outer same-name function becoming a false edge.
      if (language === "python") {
        if (["parameters", "lambda_parameters"].includes(node.type))
          for (const child of node.namedChildren) {
            if (!child) continue;
            const parameter = [
              "default_parameter",
              "typed_default_parameter",
            ].includes(child.type)
              ? child.childForFieldName("name")
              : child.type === "typed_parameter"
                ? child.firstNamedChild
                : child;
            for (const itemName of patternNames(parameter))
              bind(current, itemName, null);
          }
        if (
          ["assignment", "named_expression", "for_statement"].includes(
            node.type,
          )
        )
          for (const itemName of patternNames(
            node.childForFieldName("left") ?? node.childForFieldName("name"),
          ))
            bind(current, itemName, null);
        if (node.type === "as_pattern_target")
          for (const itemName of patternNames(node))
            bind(current, itemName, null);
      }
      if (
        language === "rust" &&
        ["parameter", "let_declaration"].includes(node.type)
      ) {
        const pat = node.childForFieldName("pattern");
        for (const itemName of patternNames(pat)) bind(current, itemName, null);
      }
      if (language === "rust" && node.type === "closure_parameters")
        for (const child of node.namedChildren)
          for (const itemName of patternNames(child))
            bind(current, itemName, null);
      if (
        language === "cpp" &&
        ["parameter_declaration", "init_declarator"].includes(node.type)
      ) {
        const dec = node.childForFieldName("declarator");
        for (const itemName of cppVariableNames(dec))
          bind(current, itemName, null);
      }
      if (language === "cpp" && node.type === "declaration") {
        for (const dec of node.childrenForFieldName("declarator")) {
          // A plain function declarator is a prototype; function pointers and
          // variable declarations introduce shadowing variables instead.
          if (
            !dec ||
            dec.type === "init_declarator" ||
            (dec.type === "function_declarator" &&
              dec.childForFieldName("declarator")?.type === "identifier")
          )
            continue;
          for (const itemName of cppVariableNames(dec))
            bind(current, itemName, null);
        }
      }
      if (["call", "call_expression"].includes(node.type)) {
        file.references++;
        if (calls.length < limits.maxReferencesPerFile)
          calls.push({
            ...evidence(node),
            owner,
            scope: current,
            name: short(callableName(node.childForFieldName("function"))),
          });
        else file.omitted_references++;
      }
      if (language === "python" && node.type === "import_from_statement") {
        const module = node.childForFieldName("module_name")?.text ?? "";
        for (const child of node.namedChildren) {
          if (!child) continue;
          if (child.id === node.childForFieldName("module_name")?.id) continue;
          const imported =
            child.type === "aliased_import"
              ? child.childForFieldName("name")?.text
              : child.text;
          const local =
            child.type === "aliased_import"
              ? child.childForFieldName("alias")?.text
              : imported;
          if (local && imported && local !== "*")
            imports.push({
              local,
              imported,
              module,
              line: node.startPosition.row + 1,
              scope: current,
            });
        }
      }
      if (language === "python" && node.type === "import_statement") {
        for (const child of node.namedChildren) {
          if (!child) continue;
          const module =
            child.type === "aliased_import"
              ? child.childForFieldName("name")?.text
              : child.text;
          const local =
            child.type === "aliased_import"
              ? child.childForFieldName("alias")?.text
              : module?.split(".")[0];
          if (local && module)
            imports.push({
              local,
              imported: "*",
              module,
              line: node.startPosition.row + 1,
              scope: current,
            });
        }
      }
      if (language === "rust" && node.type === "use_declaration") {
        const arg = node.childForFieldName("argument");
        const module =
          arg?.type === "use_as_clause"
            ? arg.childForFieldName("path")?.text
            : arg?.text;
        const local =
          arg?.type === "use_as_clause"
            ? arg.childForFieldName("alias")?.text
            : module?.split("::").at(-1);
        if (module && local && /^[\w:]+$/.test(module))
          imports.push({
            local,
            imported: module.split("::").at(-1)!,
            module,
            line: node.startPosition.row + 1,
            scope: current,
          });
      }
      for (let i = node.namedChildCount - 1; i >= 0; i--) {
        const child = node.namedChild(i);
        if (child) stack.push({ node: child, scope: current, owner });
      }
    }
    const dependencyResult = await parseNative({
      path: file.path,
      source,
      language,
      maxAstNodes: limits.maxAstNodesPerFile,
      maxFacts: limits.maxAstNodesPerFile,
      analysisDeadline: deadline,
    });
    const facts: SourceFact[] = dependencyResult.facts.filter(
      (f) => f.kind === "import",
    );
    // If a per-file traversal clipped, any unseen declaration could change
    // binding. Keep symbols but refuse call binding for that file.
    file.ast_limited ||= dependencyResult.astLimited;
    return { nodes, calls, imports, facts, scope };
  } finally {
    tree.delete();
    parser.delete();
  }
}
