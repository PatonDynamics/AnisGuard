import * as path from "node:path";
import { Language, Parser, Node, Tree } from "@vscode/tree-sitter-wasm";
import { boundedLabel } from "./labels";
import {
  isTreeSitterLanguage,
  languageForPath,
  wasmGrammarName,
} from "./languages";
import {
  ParseRequest,
  ParseResult,
  SourceFact,
  TreeSitterLanguage,
} from "./types";

type Label = { name: string; altered: boolean };
type Frame = {
  node: Node;
  conditional: boolean;
  usePrefix: string;
  useAltered: boolean;
  useLeaf: boolean;
  from?: { module: Label; relativeLevel: number };
  inlineModules: string[];
  inlineAltered: boolean;
  ancestorDynamicPath: boolean;
  pendingCfg: boolean;
  pendingPath?: string;
  pendingDynamicPath: boolean;
  modulePath?: string;
  dynamicPath: boolean;
};

const VSCODE_BUNDLED = new Set<TreeSitterLanguage>(["cpp", "rust", "python"]);

function resolveWasmPath(language: TreeSitterLanguage): string {
  if (VSCODE_BUNDLED.has(language)) {
    return require.resolve(
      `@vscode/tree-sitter-wasm/wasm/tree-sitter-${language}.wasm`,
    );
  }
  const grammarName = wasmGrammarName(language);
  const manifestPath = require.resolve("tree-sitter-wasm/manifest.json");
  return path.join(
    path.dirname(manifestPath),
    "out",
    grammarName,
    `tree-sitter-${grammarName}.wasm`,
  );
}

// Cache only requested grammars within this worker. Target files are never loaded.
let initialized: Promise<void> | undefined;
const grammars = new Map<TreeSitterLanguage, Promise<Language>>();
export async function loadTreeSitterGrammar(
  language: TreeSitterLanguage,
): Promise<Language> {
  initialized ??= Parser.init();
  await initialized;
  let loaded = grammars.get(language);
  if (!loaded) {
    loaded = Language.load(resolveWasmPath(language));
    grammars.set(language, loaded);
  }
  return loaded;
}

function nativeLanguage(request: ParseRequest): TreeSitterLanguage {
  if (request.language !== undefined) {
    if (isTreeSitterLanguage(request.language)) return request.language;
    throw new Error("No native syntax grammar for the requested language.");
  }
  const detected = languageForPath(request.path);
  if (isTreeSitterLanguage(detected)) return detected;
  throw new Error("No native syntax grammar for the requested language.");
}

const conditionalNodes = new Set([
  "if_statement",
  "if_expression",
  "conditional_expression",
  "for_statement",
  "for_expression",
  "while_statement",
  "while_expression",
  "do_statement",
  "try_statement",
  "except_clause",
  "with_statement",
  "match_statement",
  "match_expression",
  "case_clause",
  "match_arm",
  "preproc_if",
  "preproc_ifdef",
  "preproc_elif",
  "preproc_elifdef",
  "preproc_else",
]);

const coreDeclarationKinds: Record<string, string> = {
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
  module_declaration: "module",
};

const extendedDeclarationKinds: Record<string, string> = {
  ...coreDeclarationKinds,
  function_declaration: "function",
  method_declaration: "function",
  method_definition: "function",
  constructor_declaration: "function",
  function_statement: "function",
  subroutine_declaration_statement: "function",
  proc_declaration: "function",
  func_declaration: "function",
  function: "function",
  subroutine: "function",
  class_declaration: "class",
  class: "class",
  class_interface: "class",
  class_implementation: "class",
  interface_declaration: "interface",
  protocol_declaration: "interface",
  struct_declaration: "struct",
  record_declaration: "struct",
  enum_declaration: "enum",
  trait_declaration: "trait",
  contract_declaration: "contract",
  library_declaration: "library",
  modifier_definition: "modifier",
  event_definition: "event",
  error_declaration: "error",
  object_definition: "object",
  object_declaration: "object",
  module: "module",
  module_definition: "module",
  namespace_declaration: "namespace",
  package_clause: "package",
  package_declaration: "package",
  package_header: "package",
  package_statement: "package",
  type_spec: "type",
  type_declaration: "type",
  type_definition: "type",
  data_type: "type",
  newtype: "type",
  component_declaration: "component",
  model_declaration: "model",
  datasource_declaration: "datasource",
  message: "message",
  service: "service",
  rpc: "rpc",
  recipe: "recipe",
  create_table: "table",
  create_function: "function",
  create_view: "view",
  create_index: "index",
};

const ASM_CALL_MNEMONICS = new Set([
  "call",
  "callq",
  "calll",
  "callw",
  "lcall",
  "bl",
  "blr",
  "blx",
  "jal",
  "jalr",
  "jsr",
  "bsr",
  "rcall",
  "icall",
]);

const ASM_SIGNAL_MNEMONICS = new Set([
  "syscall",
  "sysenter",
  "sysexit",
  "sysret",
  "int",
  "svc",
  "hvc",
  "smc",
  "ecall",
  "ebreak",
  "swi",
  "trap",
  "hlt",
  "cpuid",
  "rdtsc",
  "rdmsr",
  "wrmsr",
  "cli",
  "sti",
  "iret",
  "iretq",
  "lgdt",
  "lidt",
  "ltr",
]);

const LUA_IMPORT_CALLEES = new Set(["require", "dofile", "loadfile"]);
const LUA_SIGNAL_CALLEES = new Set([
  "os.execute",
  "io.popen",
  "load",
  "loadstring",
  "ffi.cdef",
  "ffi.load",
  "debug.sethook",
  "package.loadlib",
]);

const C_LIKE_PREPROC_LANGUAGES = new Set<TreeSitterLanguage>([
  "c",
  "cuda",
  "objc",
  "glsl",
  "gdshader",
]);

const STANDARD_CALL_NODES = new Set([
  "call",
  "call_expression",
  "function_call",
  "invocation_expression",
  "method_invocation",
  "function_call_expr",
  "call_statement",
  "message_expression",
]);

function stripQuotes(raw: string): string {
  const trimmed = raw.trim();
  if (
    trimmed.length >= 2 &&
    ((trimmed.startsWith('"') && trimmed.endsWith('"')) ||
      (trimmed.startsWith("'") && trimmed.endsWith("'")) ||
      (trimmed.startsWith("`") && trimmed.endsWith("`")) ||
      (trimmed.startsWith("<") && trimmed.endsWith(">")))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

export async function parseNative(request: ParseRequest): Promise<ParseResult> {
  const language = nativeLanguage(request);
  const loaded = await loadTreeSitterGrammar(language);
  const parser = new Parser();
  let tree: Tree | null = null;
  try {
    parser.setLanguage(loaded);
    tree = parser.parse(request.source);
    if (!tree) throw new Error("Native syntax parsing did not produce a tree.");
    const facts: SourceFact[] = [];
    let omittedFacts = 0;
    let astNodes = 0;
    let parseErrors = 0;
    let astLimited = false;
    const rootHasError = tree.rootNode.hasError;

    // Runtime node indices refer to UTF-16 positions. Slice labels before copying
    // giant source fragments; a changed label cannot later establish resolution.
    const text = (node: Node | null | undefined): string =>
      node
        ? request.source.slice(
            node.startIndex,
            Math.min(node.endIndex, node.startIndex + 512),
          )
        : "";
    const label = (node: Node | null | undefined): Label => {
      const raw = text(node);
      const name = boundedLabel(raw);
      return {
        name,
        altered:
          name !== raw ||
          Boolean(node && node.endIndex - node.startIndex > 512),
      };
    };
    const stringLabel = (node: Node | null | undefined): Label => {
      const raw = stripQuotes(text(node));
      const name = boundedLabel(raw);
      return {
        name,
        altered:
          name !== raw ||
          Boolean(node && node.endIndex - node.startIndex > 512),
      };
    };
    const emit = (node: Node, frame: Frame, fact: Omit<SourceFact, "line">) => {
      if (facts.length >= request.maxFacts) {
        omittedFacts++;
        return;
      }
      facts.push({
        line: node.startPosition.row + 1,
        ...fact,
        ...(frame.conditional ? { conditional: true } : {}),
      });
    };
    const namedFact = (
      node: Node,
      frame: Frame,
      kind: "declaration" | "call" | "signal" | "export",
      name: Label,
      fields: Partial<SourceFact> = {},
    ) => {
      if (!name.name) return;
      emit(node, frame, {
        kind,
        name: name.name,
        ...(name.altered ? { labelAltered: true } : {}),
        ...fields,
      });
    };
    const dependency = (
      node: Node,
      frame: Frame,
      name: Label,
      fields: Partial<SourceFact>,
    ) => {
      if (!name.name && language !== "python") return;
      emit(node, frame, {
        kind: "import",
        name: name.name,
        ...(name.altered || (language === "rust" && frame.inlineAltered)
          ? { labelAltered: true }
          : {}),
        ...(language === "rust" && frame.inlineModules.length
          ? { inlineModules: frame.inlineModules }
          : {}),
        ...(language === "rust" && frame.ancestorDynamicPath
          ? { dynamic: true }
          : {}),
        ...fields,
      });
    };
    // Recognize a callee from syntax fields only. Arbitrary receiver expressions
    // retain a computed marker rather than pretending their value was resolved.
    const callee = (node: Node | null, depth = 0): Label => {
      if (!node || depth >= 32) return { name: "[computed]", altered: false };
      if (
        [
          "identifier",
          "simple_identifier",
          "field_identifier",
          "namespace_identifier",
          "type_identifier",
          "scoped_identifier",
          "scoped_type_identifier",
          "destructor_name",
          "operator_name",
          "name",
          "word",
          "atom",
          "symbol",
          "sym_lit",
          "bareword",
          "builtin_identifier",
          "constant",
          "lower_case_identifier",
          "upper_case_identifier",
          "value_name",
          "value_identifier",
        ].includes(node.type)
      )
        return label(node);
      if (
        [
          "generic_function",
          "template_function",
          "template_method",
          "dependent_name",
          "value_expr",
          "variable",
        ].includes(node.type)
      )
        return callee(
          node.childForFieldName("function") ??
            node.childForFieldName("name") ??
            node.firstNamedChild,
          depth + 1,
        );
      if (node.type === "qualified_identifier") {
        const scope = callee(node.childForFieldName("scope"), depth + 1);
        const name = callee(node.childForFieldName("name"), depth + 1);
        return {
          name: boundedLabel(`${scope.name}::${name.name}`),
          altered:
            scope.altered ||
            name.altered ||
            `${scope.name}::${name.name}`.length > 160,
        };
      }
      if (
        [
          "attribute",
          "field_expression",
          "selector_expression",
          "member_access_expression",
          "navigation_expression",
          "dot_index_expression",
          "method_index_expression",
          "selected_component",
          "dot_expression",
        ].includes(node.type)
      ) {
        const sep = node.type === "method_index_expression" ? ":" : ".";
        const object = callee(
          node.childForFieldName("object") ??
            node.childForFieldName("value") ??
            node.childForFieldName("argument") ??
            node.childForFieldName("operand") ??
            node.childForFieldName("table") ??
            node.childForFieldName("expression") ??
            node.namedChild(0),
          depth + 1,
        );
        const member = callee(
          node.childForFieldName("attribute") ??
            node.childForFieldName("field") ??
            node.childForFieldName("method") ??
            node.childForFieldName("name") ??
            node.namedChild(1),
          depth + 1,
        );
        const raw = `${object.name}${sep}${member.name}`;
        return {
          name: boundedLabel(raw),
          altered: object.altered || member.altered || raw.length > 160,
        };
      }
      if (node.type === "parenthesized_expression")
        return callee(node.firstNamedChild, depth + 1);
      return { name: "[computed]", altered: false };
    };
    const joinedUse = (prefix: string, leaf: string): Label => {
      const raw =
        leaf === "self" && prefix
          ? prefix
          : prefix
            ? `${prefix}::${leaf}`
            : leaf;
      return { name: boundedLabel(raw), altered: boundedLabel(raw) !== raw };
    };
    const literalPath = (value: Node | null): string | undefined => {
      if (!value || value.endIndex - value.startIndex > 512) return undefined;
      const raw = text(value);
      if (value.type === "raw_string_literal") {
        const match = /^r(#+)?"([\s\S]*)"\1$/.exec(raw);
        return match?.[2];
      }
      if (value.type === "string_literal") {
        try {
          const decoded: unknown = JSON.parse(raw);
          return typeof decoded === "string" ? decoded : undefined;
        } catch {
          return undefined;
        }
      }
      return undefined;
    };
    const firstChildOfType = (node: Node, types: string[]): Node | null => {
      for (let i = 0; i < node.namedChildCount; i++) {
        const child = node.namedChild(i);
        if (child && types.includes(child.type)) return child;
      }
      return null;
    };
    const findFirstString = (node: Node | null, depth = 0): Node | null => {
      if (!node || depth > 4) return null;
      if (
        [
          "string",
          "string_literal",
          "interpreted_string_literal",
          "raw_string_literal",
          "encapsed_string",
          "string_lit",
          "string_content",
        ].includes(node.type)
      )
        return node;
      for (let i = 0; i < node.namedChildCount; i++) {
        const found = findFirstString(node.namedChild(i), depth + 1);
        if (found) return found;
      }
      return null;
    };

    const isCoreLanguage =
      language === "cpp" || language === "rust" || language === "python";
    const activeDeclarationKinds = isCoreLanguage
      ? coreDeclarationKinds
      : extendedDeclarationKinds;

    const frames: Frame[] = [];
    const cursor = tree.walk();
    try {
      let more = true;
      while (more) {
        if (astNodes >= request.maxAstNodes) {
          astLimited = true;
          break;
        }
        const node = cursor.currentNode;
        const parent = frames.at(-1);
        const isRustAttribute =
          language === "rust" &&
          ["attribute_item", "inner_attribute_item"].includes(node.type);
        const frame: Frame = {
          node,
          conditional:
            Boolean(
              parent &&
              (parent.conditional ||
                conditionalNodes.has(parent.node.type) ||
                (language === "python" &&
                  ["function_definition", "lambda"].includes(
                    parent.node.type,
                  ))),
            ) ||
            Boolean(
              language === "rust" &&
              parent?.pendingCfg &&
              !isRustAttribute &&
              node.isNamed &&
              node.type !== "line_comment" &&
              node.type !== "block_comment",
            ),
          usePrefix: parent?.usePrefix ?? "",
          useAltered: parent?.useAltered ?? false,
          useLeaf: parent?.useLeaf ?? false,
          from: parent?.from,
          inlineModules: parent?.inlineModules ?? [],
          inlineAltered: parent?.inlineAltered ?? false,
          pendingCfg: false,
          ancestorDynamicPath: parent?.ancestorDynamicPath ?? false,
          pendingDynamicPath: false,
          dynamicPath: false,
        };
        astNodes++;
        if (node.isError || node.isMissing) parseErrors++;

        // --- Existing Rust, Python, C++ exact handlers (unchanged) ---
        if (
          language === "rust" &&
          parent &&
          node.isNamed &&
          !isRustAttribute &&
          node.type !== "line_comment" &&
          node.type !== "block_comment"
        ) {
          frame.modulePath = parent.pendingPath;
          frame.dynamicPath = parent.pendingDynamicPath;
          parent.pendingCfg = false;
          parent.pendingPath = undefined;
          parent.pendingDynamicPath = false;
        }
        if (isRustAttribute && parent) {
          const attribute = node.firstNamedChild;
          const name = label(attribute?.firstNamedChild);
          namedFact(node, frame, "signal", {
            name: boundedLabel(`#[${name.name}]`),
            altered: name.altered,
          });
          if (name.name === "cfg" || name.name === "cfg_attr") {
            if (node.type === "inner_attribute_item") parent.conditional = true;
            else parent.pendingCfg = true;
          }
          if (name.name === "cfg_attr") parent.pendingDynamicPath = true;
          if (name.name === "path") {
            const modPath = literalPath(
              attribute?.childForFieldName("value") ?? null,
            );
            if (modPath !== undefined && boundedLabel(modPath) === modPath)
              parent.pendingPath = modPath;
            else parent.pendingDynamicPath = true;
          }
        }
        if (language === "python") {
          if (node.type === "import_from_statement") {
            const module = node.childForFieldName("module_name");
            const raw = text(module);
            const prefix = /^\.+/.exec(raw)?.[0] ?? "";
            const name = boundedLabel(raw.slice(prefix.length));
            frame.from = {
              module: {
                name,
                altered:
                  name !== raw.slice(prefix.length) ||
                  Boolean(module && module.endIndex - module.startIndex > 512),
              },
              relativeLevel: prefix.length,
            };
          }
          if (
            parent?.node.type === "import_statement" &&
            ["dotted_name", "aliased_import"].includes(node.type)
          ) {
            const imported =
              node.type === "aliased_import"
                ? node.childForFieldName("name")
                : node;
            dependency(node, frame, label(imported), {
              dependencyKind: "module",
            });
          }
          if (
            parent?.node.type === "import_from_statement" &&
            ["dotted_name", "aliased_import", "wildcard_import"].includes(
              node.type,
            ) &&
            node.id !== parent.node.childForFieldName("module_name")?.id &&
            frame.from
          ) {
            const imported =
              node.type === "aliased_import"
                ? label(node.childForFieldName("name"))
                : label(node);
            dependency(node, frame, frame.from.module, {
              dependencyKind: "from",
              relativeLevel: frame.from.relativeLevel,
              importedNames: [imported.name],
              ...(imported.altered ? { labelAltered: true } : {}),
            });
          }
          if (node.type === "decorator") {
            const expression = node.firstNamedChild;
            const name = callee(
              expression?.type === "call"
                ? expression.childForFieldName("function")
                : expression,
            );
            namedFact(node, frame, "signal", {
              name: boundedLabel(`@${name.name}`),
              altered: name.altered,
            });
          }
          if (node.type === "type_alias_statement") {
            let name = node.childForFieldName("left");
            for (
              let depth = 0;
              name && name.type !== "identifier" && depth < 32;
              depth++
            )
              name = name.firstNamedChild;
            if (name?.type === "identifier")
              namedFact(node, frame, "declaration", label(name), {
                declarationKind: "type",
              });
          }
        }
        if (language === "rust") {
          if (node.type === "scoped_use_list") {
            const usePath = label(node.childForFieldName("path"));
            const prefix = joinedUse(frame.usePrefix, usePath.name);
            frame.usePrefix = prefix.name;
            frame.useAltered ||= usePath.altered || prefix.altered;
          }
          const useRoot =
            parent?.node.type === "use_declaration" &&
            node.id === parent.node.childForFieldName("argument")?.id;
          const useListLeaf =
            parent?.node.type === "use_list" &&
            [
              "identifier",
              "scoped_identifier",
              "scoped_type_identifier",
              "use_as_clause",
              "use_wildcard",
              "self",
              "super",
              "crate",
            ].includes(node.type);
          if (
            !frame.useLeaf &&
            (useRoot || useListLeaf) &&
            node.type !== "scoped_use_list" &&
            node.type !== "use_list"
          ) {
            let leaf: Label;
            if (node.type === "use_as_clause")
              leaf = label(node.childForFieldName("path"));
            else if (node.type === "use_wildcard") {
              const usePath = label(node.firstNamedChild);
              leaf = {
                name: usePath.name ? `${usePath.name}::*` : "*",
                altered: usePath.altered,
              };
            } else leaf = label(node);
            const name = joinedUse(frame.usePrefix, leaf.name);
            dependency(
              node,
              frame,
              {
                name: name.name,
                altered: name.altered || leaf.altered || frame.useAltered,
              },
              { dependencyKind: "use" },
            );
            frame.useLeaf = true;
          }
          if (node.type === "extern_crate_declaration")
            dependency(node, frame, label(node.childForFieldName("name")), {
              dependencyKind: "use",
            });
          if (node.type === "mod_item") {
            const name = label(node.childForFieldName("name"));
            if (node.childForFieldName("body")) {
              frame.inlineModules = [...frame.inlineModules, name.name];
              frame.inlineAltered ||= name.altered;
              frame.ancestorDynamicPath ||=
                frame.modulePath !== undefined || frame.dynamicPath;
            } else
              dependency(
                node,
                frame,
                {
                  name: name.name,
                  altered: name.altered || frame.inlineAltered,
                },
                {
                  dependencyKind: "module",
                  ...(frame.inlineModules.length
                    ? { inlineModules: frame.inlineModules }
                    : {}),
                  ...(frame.modulePath !== undefined
                    ? { modulePath: frame.modulePath }
                    : {}),
                  ...(frame.dynamicPath || frame.ancestorDynamicPath
                    ? { dynamic: true }
                    : {}),
                },
              );
          }
          if (node.type === "macro_invocation") {
            const name = label(node.childForFieldName("macro"));
            namedFact(node, frame, "signal", {
              name: boundedLabel(`${name.name}!`),
              altered: name.altered,
            });
          }
        }
        if (language === "cpp" || C_LIKE_PREPROC_LANGUAGES.has(language)) {
          if (node.type === "preproc_include") {
            const incPath =
              node.childForFieldName("path") ??
              firstChildOfType(node, ["string_literal", "system_lib_string"]);
            if (
              incPath &&
              (incPath.type === "string_literal" ||
                incPath.type === "system_lib_string")
            ) {
              const raw = request.source.slice(
                incPath.startIndex + 1,
                Math.min(incPath.endIndex - 1, incPath.startIndex + 513),
              );
              const name = boundedLabel(raw);
              dependency(
                node,
                frame,
                {
                  name,
                  altered:
                    name !== raw || incPath.endIndex - incPath.startIndex > 514,
                },
                {
                  dependencyKind: "include",
                  includeStyle:
                    incPath.type === "string_literal" ? "quoted" : "system",
                },
              );
            } else
              dependency(
                node,
                frame,
                { name: "[computed]", altered: false },
                { dependencyKind: "include", dynamic: true },
              );
          }
          if (language === "cpp" && node.type === "import_declaration") {
            const name = node.childForFieldName("name");
            const header = node.childForFieldName("header");
            const partition = node.childForFieldName("partition");
            if (
              header &&
              ["string_literal", "system_lib_string"].includes(header.type)
            ) {
              const raw = request.source.slice(
                header.startIndex + 1,
                Math.min(header.endIndex - 1, header.startIndex + 513),
              );
              const hdrName = boundedLabel(raw);
              dependency(
                node,
                frame,
                {
                  name: hdrName,
                  altered:
                    hdrName !== raw ||
                    header.endIndex - header.startIndex > 514,
                },
                {
                  dependencyKind: "include",
                  includeStyle:
                    header.type === "string_literal" ? "quoted" : "system",
                },
              );
            } else if (name || partition) {
              const moduleName = label(name),
                part = label(partition);
              const raw = `${moduleName.name}${part.name}`;
              dependency(
                node,
                frame,
                {
                  name: boundedLabel(raw),
                  altered:
                    moduleName.altered ||
                    part.altered ||
                    boundedLabel(raw) !== raw,
                },
                { dependencyKind: "module" },
              );
            } else
              dependency(
                node,
                frame,
                { name: "[computed]", altered: false },
                { dependencyKind: "module", dynamic: true },
              );
          }
          if (
            parent?.node.type === "type_definition" &&
            node.type === "type_identifier" &&
            node.id !== parent.node.childForFieldName("type")?.id
          )
            namedFact(node, frame, "declaration", label(node), {
              declarationKind: "type",
            });
          if (node.type === "function_declarator") {
            const name = node.childForFieldName("declarator");
            if (
              name &&
              [
                "identifier",
                "field_identifier",
                "qualified_identifier",
                "destructor_name",
                "operator_name",
              ].includes(name.type)
            )
              namedFact(node, frame, "declaration", callee(name), {
                declarationKind: "function",
              });
          }
          if (language === "cpp" && node.type === "attribute") {
            const name = label(node.childForFieldName("name"));
            namedFact(node, frame, "signal", {
              name: boundedLabel(`[[${name.name}]]`),
              altered: name.altered,
            });
          }
        }

        // --- Machine Assembly (GAS / NASM / MASM / ARM / RISC-V / x86-64) ---
        if (language === "asm") {
          if (node.type === "label") {
            const sym = firstChildOfType(node, ["ident", "word"]);
            namedFact(node, frame, "declaration", label(sym), {
              declarationKind: "label",
            });
          } else if (node.type === "meta") {
            const kindNode = firstChildOfType(node, [
              "meta_ident",
              "word",
              "ident",
            ]);
            const directive = text(kindNode).toLowerCase();
            if (
              [".global", ".globl", "global", ".export", "export"].includes(
                directive,
              )
            ) {
              for (let i = 1; i < node.namedChildCount; i++) {
                const target = node.namedChild(i);
                if (target)
                  namedFact(node, frame, "export", label(target), {
                    mechanism: directive,
                  });
              }
            } else if (
              [
                ".extern",
                "extern",
                ".extrn",
                "extrn",
                ".import",
                "import",
              ].includes(directive)
            ) {
              for (let i = 1; i < node.namedChildCount; i++) {
                const target = node.namedChild(i);
                if (target)
                  dependency(node, frame, label(target), {
                    dependencyKind: "extern",
                    mechanism: directive,
                  });
              }
            } else if (
              [".include", "%include", "include", ".incbin"].includes(directive)
            ) {
              const str = findFirstString(node);
              if (str) {
                dependency(node, frame, stringLabel(str), {
                  dependencyKind: "include",
                  includeStyle: "quoted",
                });
              } else {
                dependency(
                  node,
                  frame,
                  { name: "[computed]", altered: false },
                  { dependencyKind: "include", dynamic: true },
                );
              }
            } else if (
              [
                ".section",
                "section",
                ".segment",
                ".text",
                ".data",
                ".bss",
                ".rodata",
                ".macro",
                "%macro",
                ".arch",
                ".cpu",
                ".syntax",
              ].includes(directive)
            ) {
              const arg = node.namedChild(1);
              const sig = arg ? `${directive} ${text(arg)}` : directive;
              namedFact(node, frame, "signal", {
                name: boundedLabel(sig),
                altered: boundedLabel(sig) !== sig,
              });
            }
          } else if (node.type === "instruction") {
            const opNode = firstChildOfType(node, ["word", "ident"]);
            const mnemonic = text(opNode).toLowerCase();
            if (ASM_CALL_MNEMONICS.has(mnemonic)) {
              const target = node.namedChild(1);
              const isIndirect =
                !target ||
                target.type === "ptr" ||
                Boolean(
                  firstChildOfType(target, ["reg"]) &&
                  !/^[A-Za-z_.]/.test(text(target)),
                );
              const targetLabel =
                target && !isIndirect
                  ? label(target)
                  : { name: "[computed]", altered: false };
              namedFact(node, frame, "call", targetLabel, {
                mechanism: mnemonic,
                ...(targetLabel.name === "[computed]" ? { dynamic: true } : {}),
              });
            } else if (ASM_SIGNAL_MNEMONICS.has(mnemonic)) {
              namedFact(node, frame, "signal", {
                name: boundedLabel(`asm.${mnemonic}`),
                altered: false,
              });
            }
          }
        }

        // --- Lua / Luau / LuaJIT ---
        if (language === "lua") {
          if (node.type === "function_declaration") {
            const nameNode =
              node.childForFieldName("name") ??
              firstChildOfType(node, [
                "identifier",
                "dot_index_expression",
                "method_index_expression",
              ]);
            namedFact(node, frame, "declaration", callee(nameNode), {
              declarationKind: "function",
            });
          } else if (node.type === "function_call") {
            const fnNode =
              node.childForFieldName("name") ?? node.firstNamedChild;
            const fnName = callee(fnNode);
            namedFact(node, frame, "call", fnName, {
              ...(fnName.name.includes("[computed]") ? { dynamic: true } : {}),
            });
            if (LUA_IMPORT_CALLEES.has(fnName.name)) {
              const args =
                node.childForFieldName("arguments") ?? node.namedChild(1);
              const str = findFirstString(args);
              if (str) {
                dependency(node, frame, stringLabel(str), {
                  dependencyKind: "require",
                  mechanism: fnName.name,
                });
              } else {
                dependency(
                  node,
                  frame,
                  { name: "[computed]", altered: false },
                  {
                    dependencyKind: "require",
                    mechanism: fnName.name,
                    dynamic: true,
                  },
                );
              }
            }
            if (LUA_SIGNAL_CALLEES.has(fnName.name)) {
              namedFact(node, frame, "signal", fnName);
            }
          } else if (node.type === "assignment_statement") {
            const vars = node.namedChild(0);
            const exprs = node.namedChild(1);
            if (
              vars?.type === "variable_list" &&
              exprs?.type === "expression_list"
            ) {
              const count = Math.min(
                vars.namedChildCount,
                exprs.namedChildCount,
              );
              for (let i = 0; i < count; i++) {
                const rhs = exprs.namedChild(i);
                if (rhs?.type === "function_definition") {
                  namedFact(
                    node,
                    frame,
                    "declaration",
                    callee(vars.namedChild(i)),
                    { declarationKind: "function" },
                  );
                }
              }
            }
          }
        }

        // --- Go & Templ ---
        if (language === "go" || language === "templ") {
          if (node.type === "import_spec") {
            const specPath =
              node.childForFieldName("path") ?? findFirstString(node);
            if (specPath) {
              dependency(node, frame, stringLabel(specPath), {
                dependencyKind: "import",
              });
            }
          }
        }

        // --- Zig ---
        if (language === "zig") {
          if (node.type === "builtin_function") {
            const bi = text(firstChildOfType(node, ["builtin_identifier"]));
            if (bi === "@import" || bi === "@embedFile" || bi === "@cInclude") {
              const str = findFirstString(node);
              dependency(
                node,
                frame,
                str ? stringLabel(str) : { name: "[computed]", altered: false },
                {
                  dependencyKind: bi === "@cInclude" ? "include" : "import",
                  mechanism: bi,
                  ...(str ? {} : { dynamic: true }),
                },
              );
            }
            if (bi === "@cImport" || bi === "@extern" || bi === "@export") {
              namedFact(node, frame, "signal", { name: bi, altered: false });
            }
          } else if (node.type === "variable_declaration") {
            const nameNode = firstChildOfType(node, ["identifier"]);
            const structLike = firstChildOfType(node, [
              "struct_declaration",
              "enum_declaration",
              "union_declaration",
              "error_set_declaration",
            ]);
            if (nameNode && structLike) {
              namedFact(node, frame, "declaration", label(nameNode), {
                declarationKind: structLike.type.replace(/_declaration$/, ""),
              });
            }
          }
        }

        // --- Solidity (EVM Smart Contracts) ---
        if (language === "solidity") {
          if (node.type === "pragma_directive") {
            namedFact(node, frame, "signal", label(node));
          } else if (node.type === "import_directive") {
            const str = findFirstString(node);
            dependency(
              node,
              frame,
              str ? stringLabel(str) : { name: "[computed]", altered: false },
              {
                dependencyKind: "import",
                ...(str ? {} : { dynamic: true }),
              },
            );
          } else if (node.type === "assembly_statement") {
            namedFact(node, frame, "signal", {
              name: "solidity.inline_assembly",
              altered: false,
            });
          }
        }

        // --- Java, C#, Kotlin, Scala, Swift, Dart, Groovy ---
        if (
          [
            "java",
            "csharp",
            "kotlin",
            "scala",
            "swift",
            "dart",
            "groovy",
          ].includes(language)
        ) {
          if (
            [
              "import_declaration",
              "using_directive",
              "import_header",
              "groovy_import",
              "import_or_export",
            ].includes(node.type)
          ) {
            const str = findFirstString(node);
            const rawTarget = str
              ? stringLabel(str)
              : label(
                  node.childForFieldName("name") ??
                    firstChildOfType(node, [
                      "scoped_identifier",
                      "qualified_name",
                      "identifier",
                    ]) ??
                    node,
                );
            const cleaned = rawTarget.name
              .replace(/^(?:import|using)\s+(?:static\s+)?/u, "")
              .replace(/;$/, "")
              .trim();
            dependency(
              node,
              frame,
              {
                name: boundedLabel(cleaned),
                altered: rawTarget.altered || boundedLabel(cleaned) !== cleaned,
              },
              { dependencyKind: "import" },
            );
          }
        }

        // --- Ruby, PHP, Perl, Bash, PowerShell, Vim, GDScript ---
        if (language === "ruby") {
          if (node.type === "call") {
            const method = text(
              node.childForFieldName("method") ??
                firstChildOfType(node, ["identifier"]),
            );
            if (
              method === "require" ||
              method === "require_relative" ||
              method === "load"
            ) {
              const str = findFirstString(node);
              dependency(
                node,
                frame,
                str ? stringLabel(str) : { name: "[computed]", altered: false },
                {
                  dependencyKind: "require",
                  mechanism: method,
                  ...(str ? {} : { dynamic: true }),
                },
              );
            }
          }
        }
        if (language === "php") {
          if (
            [
              "namespace_use_clause",
              "require_expression",
              "require_once_expression",
              "include_expression",
              "include_once_expression",
            ].includes(node.type)
          ) {
            const str = findFirstString(node);
            const target = str
              ? stringLabel(str)
              : label(
                  firstChildOfType(node, ["qualified_name", "name"]) ?? node,
                );
            dependency(node, frame, target, {
              dependencyKind: node.type.includes("use") ? "use" : "require",
            });
          }
        }
        if (language === "perl") {
          if (
            node.type === "use_statement" ||
            node.type === "require_expression"
          ) {
            const pkg = firstChildOfType(node, [
              "package",
              "bareword",
              "string",
            ]);
            if (pkg)
              dependency(node, frame, stringLabel(pkg), {
                dependencyKind: "use",
              });
          }
        }
        if (language === "bash") {
          if (node.type === "command") {
            const cmdName = text(
              node.childForFieldName("name") ?? node.firstNamedChild,
            );
            if (cmdName === "source" || cmdName === ".") {
              const arg = node.namedChild(1);
              dependency(
                node,
                frame,
                arg ? stringLabel(arg) : { name: "[computed]", altered: false },
                { dependencyKind: "source", ...(arg ? {} : { dynamic: true }) },
              );
            } else if (cmdName) {
              namedFact(node, frame, "call", {
                name: boundedLabel(cmdName),
                altered: boundedLabel(cmdName) !== cmdName,
              });
            }
          }
        }
        if (language === "powershell") {
          if (node.type === "command") {
            const cmdName = text(node.firstNamedChild);
            if (/^Import-Module$/i.test(cmdName)) {
              const arg = node.namedChild(1);
              if (arg)
                dependency(node, frame, stringLabel(arg), {
                  dependencyKind: "import",
                });
            } else if (cmdName) {
              namedFact(node, frame, "call", {
                name: boundedLabel(cmdName),
                altered: boundedLabel(cmdName) !== cmdName,
              });
            }
          }
        }
        if (language === "vim" && node.type === "source_statement") {
          const fname = firstChildOfType(node, ["filename", "string"]);
          if (fname)
            dependency(node, frame, stringLabel(fname), {
              dependencyKind: "source",
            });
        }
        if (language === "gdscript") {
          if (node.type === "extends_statement") {
            const base = firstChildOfType(node, [
              "type",
              "identifier",
              "string",
            ]);
            if (base)
              dependency(node, frame, stringLabel(base), {
                dependencyKind: "import",
                mechanism: "extends",
              });
          } else if (node.type === "class_name_statement") {
            const cn = firstChildOfType(node, ["name", "identifier"]);
            if (cn)
              namedFact(node, frame, "declaration", label(cn), {
                declarationKind: "class",
              });
          }
        }

        // --- Functional, Systems, Lisp, Scientific, Infra, Build, Schema ---
        if (language === "ada") {
          if (node.type === "with_clause" || node.type === "use_clause") {
            const target = node.firstNamedChild;
            if (target)
              dependency(node, frame, label(target), {
                dependencyKind: node.type === "with_clause" ? "import" : "use",
              });
          } else if (
            node.type === "procedure_specification" ||
            node.type === "function_specification"
          ) {
            const nameNode =
              node.childForFieldName("name") ??
              firstChildOfType(node, ["identifier", "selected_component"]);
            namedFact(node, frame, "declaration", label(nameNode), {
              declarationKind:
                node.type === "procedure_specification"
                  ? "procedure"
                  : "function",
            });
          }
        }
        if (language === "fortran") {
          if (node.type === "use_statement") {
            const mod = firstChildOfType(node, ["module_name", "name"]);
            if (mod)
              dependency(node, frame, label(mod), { dependencyKind: "use" });
          } else if (
            node.type === "subroutine_statement" ||
            node.type === "function_statement" ||
            node.type === "module_statement"
          ) {
            const n = firstChildOfType(node, ["name"]);
            if (n)
              namedFact(node, frame, "declaration", label(n), {
                declarationKind: node.type.replace(/_statement$/, ""),
              });
          } else if (node.type === "subroutine_call") {
            const n = firstChildOfType(node, ["identifier", "name"]);
            if (n) namedFact(node, frame, "call", label(n));
          }
        }
        if (language === "haskell") {
          if (node.type === "import") {
            const mod = firstChildOfType(node, ["module", "module_id"]);
            if (mod)
              dependency(node, frame, label(mod), { dependencyKind: "import" });
          } else if (node.type === "bind" || node.type === "signature") {
            if (node.type === "bind") {
              const v = firstChildOfType(node, ["variable"]);
              if (v)
                namedFact(node, frame, "declaration", label(v), {
                  declarationKind: "function",
                });
            }
          }
        }
        if (language === "ocaml") {
          if (node.type === "open_module") {
            const mp = firstChildOfType(node, ["module_path", "module_name"]);
            if (mp)
              dependency(node, frame, label(mp), { dependencyKind: "use" });
          } else if (node.type === "let_binding") {
            const v = firstChildOfType(node, ["value_name"]);
            if (v)
              namedFact(node, frame, "declaration", label(v), {
                declarationKind: "function",
              });
          } else if (node.type === "module_binding") {
            const m = firstChildOfType(node, ["module_name"]);
            if (m)
              namedFact(node, frame, "declaration", label(m), {
                declarationKind: "module",
              });
          }
        }
        if (language === "elixir" && node.type === "call") {
          const target = text(firstChildOfType(node, ["identifier"]));
          const args = firstChildOfType(node, ["arguments"]);
          const firstArg = args?.firstNamedChild;
          if (
            ["import", "alias", "use", "require"].includes(target) &&
            firstArg
          ) {
            dependency(node, frame, label(firstArg), {
              dependencyKind: target === "require" ? "require" : "use",
            });
          } else if (
            ["defmodule", "defprotocol", "def", "defp", "defmacro"].includes(
              target,
            ) &&
            firstArg
          ) {
            const fnName =
              firstArg.type === "call"
                ? firstChildOfType(firstArg, ["identifier"])
                : firstArg;
            if (fnName)
              namedFact(node, frame, "declaration", label(fnName), {
                declarationKind:
                  target === "defmodule"
                    ? "module"
                    : target === "defprotocol"
                      ? "protocol"
                      : target === "defmacro"
                        ? "macro"
                        : "function",
              });
          }
        }
        if (language === "erlang") {
          if (node.type === "pp_include" || node.type === "pp_include_lib") {
            const str = findFirstString(node);
            if (str)
              dependency(node, frame, stringLabel(str), {
                dependencyKind: "include",
                includeStyle: "quoted",
              });
          } else if (node.type === "module_attribute") {
            const a = firstChildOfType(node, ["atom"]);
            if (a)
              namedFact(node, frame, "declaration", label(a), {
                declarationKind: "module",
              });
          } else if (node.type === "export_attribute") {
            for (let i = 0; i < node.namedChildCount; i++) {
              const fa = node.namedChild(i);
              if (fa?.type === "fa")
                namedFact(node, frame, "export", label(fa));
            }
          } else if (node.type === "function_clause") {
            const a = firstChildOfType(node, ["atom"]);
            if (a)
              namedFact(node, frame, "declaration", label(a), {
                declarationKind: "function",
              });
          }
        }
        if (language === "gleam") {
          if (node.type === "import") {
            const m = firstChildOfType(node, ["module"]);
            if (m)
              dependency(node, frame, label(m), { dependencyKind: "import" });
          }
        }
        if (language === "elm") {
          if (node.type === "import_clause") {
            const q = firstChildOfType(node, ["upper_case_qid"]);
            if (q)
              dependency(node, frame, label(q), { dependencyKind: "import" });
          } else if (node.type === "function_declaration_left") {
            const id = firstChildOfType(node, ["lower_case_identifier"]);
            if (id)
              namedFact(node, frame, "declaration", label(id), {
                declarationKind: "function",
              });
          }
        }
        if (language === "rescript") {
          if (node.type === "open_statement") {
            const m = firstChildOfType(node, ["module_identifier"]);
            if (m) dependency(node, frame, label(m), { dependencyKind: "use" });
          } else if (node.type === "let_binding") {
            const v = firstChildOfType(node, ["value_identifier"]);
            if (v)
              namedFact(node, frame, "declaration", label(v), {
                declarationKind: "function",
              });
          }
        }
        if (["commonlisp", "scheme", "racket", "elisp"].includes(language)) {
          if (node.type === "defun") {
            const hdr = firstChildOfType(node, ["defun_header"]);
            const sym =
              hdr?.childForFieldName("function_name") ??
              hdr?.namedChild(1) ??
              hdr?.firstNamedChild;
            if (sym)
              namedFact(node, frame, "declaration", label(sym), {
                declarationKind: "function",
              });
          } else if (node.type === "list_lit" || node.type === "list") {
            const head = node.namedChild(0);
            const second = node.namedChild(1);
            const headText = text(head).toLowerCase();
            if (
              [
                "require",
                "import",
                "load",
                "use-package",
                "in-package",
              ].includes(headText) &&
              second
            ) {
              dependency(node, frame, stringLabel(second), {
                dependencyKind: "require",
              });
            } else if (headText === "provide" && second) {
              namedFact(node, frame, "export", stringLabel(second));
            } else if (
              [
                "defun",
                "defmacro",
                "defstruct",
                "defclass",
                "defgeneric",
                "defmethod",
                "define",
                "define-syntax",
              ].includes(headText) &&
              second
            ) {
              const target =
                second.type === "list" || second.type === "list_lit"
                  ? second.firstNamedChild
                  : second;
              if (target)
                namedFact(node, frame, "declaration", label(target), {
                  declarationKind: headText.includes("struct")
                    ? "struct"
                    : headText.includes("class")
                      ? "class"
                      : headText.includes("macro") ||
                          headText.includes("syntax")
                        ? "macro"
                        : "function",
                });
            }
          }
        }
        if (
          language === "nim" &&
          (node.type === "import_statement" ||
            node.type === "include_statement")
        ) {
          const exprs = firstChildOfType(node, ["expression_list"]);
          if (exprs) {
            for (let i = 0; i < exprs.namedChildCount; i++) {
              const item = exprs.namedChild(i);
              if (item)
                dependency(node, frame, label(item), {
                  dependencyKind:
                    node.type === "include_statement" ? "include" : "import",
                });
            }
          }
        }
        if (language === "d" && node.type === "import_declaration") {
          const imp = firstChildOfType(node, ["imported", "module_fqn"]);
          if (imp)
            dependency(node, frame, label(imp), { dependencyKind: "import" });
        }
        if (language === "julia") {
          if (
            node.type === "using_statement" ||
            node.type === "import_statement"
          ) {
            const mod = node.firstNamedChild;
            if (mod)
              dependency(node, frame, label(mod), { dependencyKind: "use" });
          } else if (node.type === "call_expression") {
            const fn = text(node.firstNamedChild);
            if (fn === "include") {
              const str = findFirstString(node);
              if (str)
                dependency(node, frame, stringLabel(str), {
                  dependencyKind: "include",
                  includeStyle: "quoted",
                });
            }
          }
        }
        if (language === "r" && node.type === "call") {
          const fn = text(node.firstNamedChild);
          if (fn === "library" || fn === "require" || fn === "source") {
            const args = firstChildOfType(node, ["arguments"]);
            const firstArg = args?.firstNamedChild;
            if (firstArg)
              dependency(node, frame, stringLabel(firstArg), {
                dependencyKind: fn === "source" ? "source" : "require",
              });
          }
        }
        if (language === "dockerfile") {
          if (node.type === "from_instruction") {
            const spec = firstChildOfType(node, ["image_spec"]);
            if (spec)
              dependency(node, frame, label(spec), {
                dependencyKind: "from",
              });
          } else if (node.type === "run_instruction") {
            namedFact(node, frame, "signal", {
              name: "dockerfile.RUN",
              altered: false,
            });
          }
        }
        if (language === "cmake") {
          if (node.type === "normal_command") {
            const cmd = text(
              firstChildOfType(node, ["identifier"]),
            ).toLowerCase();
            const args = firstChildOfType(node, ["argument_list"]);
            const firstArg = args?.firstNamedChild;
            if (
              (cmd === "include" ||
                cmd === "find_package" ||
                cmd === "add_subdirectory") &&
              firstArg
            ) {
              dependency(node, frame, stringLabel(firstArg), {
                dependencyKind: "include",
                mechanism: cmd,
              });
            } else if (cmd) {
              namedFact(node, frame, "call", {
                name: boundedLabel(cmd),
                altered: false,
              });
            }
          } else if (
            node.type === "function_command" ||
            node.type === "macro_command"
          ) {
            const args = firstChildOfType(node, ["argument_list"]);
            const nameArg = args?.firstNamedChild;
            if (nameArg)
              namedFact(node, frame, "declaration", label(nameArg), {
                declarationKind:
                  node.type === "macro_command" ? "macro" : "function",
              });
          }
        }
        if (language === "make") {
          if (node.type === "include_directive") {
            const list = firstChildOfType(node, ["list"]);
            if (list) {
              for (let i = 0; i < list.namedChildCount; i++) {
                const w = list.namedChild(i);
                if (w)
                  dependency(node, frame, label(w), {
                    dependencyKind: "include",
                    includeStyle: "quoted",
                  });
              }
            }
          } else if (node.type === "rule") {
            const targets = firstChildOfType(node, ["targets"]);
            if (targets?.firstNamedChild)
              namedFact(
                node,
                frame,
                "declaration",
                label(targets.firstNamedChild),
                {
                  declarationKind: "target",
                },
              );
          }
        }
        if (language === "just" && node.type === "import") {
          const str = findFirstString(node);
          if (str)
            dependency(node, frame, stringLabel(str), {
              dependencyKind: "import",
            });
        }
        if (language === "proto" && node.type === "import") {
          const str = findFirstString(node);
          if (str)
            dependency(node, frame, stringLabel(str), {
              dependencyKind: "import",
            });
        }
        if (language === "hcl" && node.type === "block") {
          const kindId = text(firstChildOfType(node, ["identifier"]));
          const labels: string[] = [];
          for (let i = 0; i < node.namedChildCount; i++) {
            const c = node.namedChild(i);
            if (c?.type === "string_lit") labels.push(stripQuotes(text(c)));
          }
          if (kindId) {
            namedFact(
              node,
              frame,
              "declaration",
              {
                name: boundedLabel(
                  labels.length ? `${kindId}.${labels.join(".")}` : kindId,
                ),
                altered: false,
              },
              { declarationKind: kindId },
            );
          }
        }
        if (language === "latex") {
          if (
            ["package_include", "latex_include", "class_include"].includes(
              node.type,
            )
          ) {
            const p = firstChildOfType(node, [
              "curly_group_path",
              "curly_group_path_list",
            ]);
            if (p) {
              const cleaned = text(p)
                .replace(/^\{|\}$/g, "")
                .trim();
              dependency(
                node,
                frame,
                {
                  name: boundedLabel(cleaned),
                  altered: boundedLabel(cleaned) !== cleaned,
                },
                { dependencyKind: "include" },
              );
            }
          }
        }
        if (language === "typst" && node.type === "import") {
          const str = findFirstString(node);
          if (str)
            dependency(node, frame, stringLabel(str), {
              dependencyKind: "import",
            });
        }
        if (language === "qmljs" && node.type === "ui_import") {
          const target = firstChildOfType(node, ["identifier", "string"]);
          if (target)
            dependency(node, frame, stringLabel(target), {
              dependencyKind: "import",
            });
        }
        if (language === "nix" && node.type === "apply_expression") {
          const fn = text(node.firstNamedChild);
          if (fn === "import") {
            const arg = node.namedChild(1);
            if (arg)
              dependency(node, frame, label(arg), { dependencyKind: "import" });
          }
        }
        if (language === "graphql") {
          if (
            [
              "object_type_definition",
              "interface_type_definition",
              "input_object_type_definition",
              "enum_type_definition",
              "union_type_definition",
              "scalar_type_definition",
            ].includes(node.type)
          ) {
            const n = firstChildOfType(node, ["name"]);
            if (n)
              namedFact(node, frame, "declaration", label(n), {
                declarationKind: node.type.replace(/_definition$/, ""),
              });
          }
        }

        // --- Unified AST Declaration Extraction ---
        const declarationKind = activeDeclarationKinds[node.type];
        if (
          declarationKind &&
          !(
            (language === "cpp" || C_LIKE_PREPROC_LANGUAGES.has(language)) &&
            node.type === "function_definition"
          ) &&
          !(language === "lua" && node.type === "function_declaration") &&
          !(language === "fortran" && node.type === "subroutine") &&
          !(language === "fortran" && node.type === "module")
        ) {
          let nameNode: Node | null = node.childForFieldName("name");
          if (!nameNode && !isCoreLanguage) {
            nameNode = firstChildOfType(node, [
              "identifier",
              "simple_identifier",
              "type_identifier",
              "field_identifier",
              "package_identifier",
              "component_identifier",
              "name",
              "constant",
              "word",
              "function_name",
              "bareword",
              "symbol",
              "exported_symbol",
              "type_name",
              "message_name",
              "service_name",
              "rpc_name",
              "recipe_header",
              "object_reference",
              "module_fqn",
              "qualified_name",
              "upper_case_qid",
              "type_symbol_declaration",
              "function_declaration",
            ]);
            if (
              nameNode?.type === "recipe_header" ||
              nameNode?.type === "function_declaration"
            ) {
              nameNode =
                firstChildOfType(nameNode, ["identifier", "name"]) ?? nameNode;
            }
          }
          let name = label(nameNode);
          if (language === "cpp" && node.type === "module_declaration") {
            const partition = label(node.childForFieldName("partition"));
            const raw = `${name.name}${partition.name}`;
            name = {
              name: boundedLabel(raw),
              altered:
                name.altered || partition.altered || boundedLabel(raw) !== raw,
            };
          }
          namedFact(node, frame, "declaration", name, { declarationKind });
        }

        // --- Unified AST Call Extraction ---
        if (
          STANDARD_CALL_NODES.has(node.type) &&
          language !== "lua" &&
          !(language === "elixir" && node.type === "call")
        ) {
          const fnNode =
            node.childForFieldName("function") ??
            node.childForFieldName("name") ??
            node.childForFieldName("method") ??
            (isCoreLanguage ? null : node.firstNamedChild);
          const name = callee(fnNode);
          namedFact(node, frame, "call", name, {
            ...(name.name.includes("[computed]") ? { dynamic: true } : {}),
          });
        }

        if (cursor.gotoFirstChild()) frames.push(frame);
        else {
          more = cursor.gotoNextSibling();
          while (!more && frames.length) {
            cursor.gotoParent();
            frames.pop();
            more = cursor.gotoNextSibling();
          }
        }
      }
    } finally {
      cursor.delete();
    }
    // On a clipped traversal the error count is a lower bound. The root's
    // aggregate error bit still prevents reporting invalid syntax as clean.
    if (rootHasError && parseErrors === 0) parseErrors = 1;
    return { facts, parseErrors, omittedFacts, astLimited, astNodes };
  } finally {
    tree?.delete();
    parser.delete();
  }
}
