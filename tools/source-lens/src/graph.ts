import * as fs from "node:fs/promises";
import { constants } from "node:fs";
import * as path from "node:path";
import { createHash } from "node:crypto";
import ts from "typescript";
import {
  languageForPath,
  parserForLanguage,
  unsupportedSourceExtension,
} from "./languages";
import { resolveDependencies } from "./resolve";
import { nativeGraph } from "./graph-native";
import { analyzeRea, REA_PIN } from "./rea-analysis";
import type { SourceEvidence, SourceFact } from "./types";
import type {
  GraphEvidence,
  GraphLimits,
  GraphReport,
  GraphSource,
  LexicalScope,
} from "./graph-types";

export const GRAPH_LIMITS: Readonly<GraphLimits> = Object.freeze({
  maxFiles: 1024,
  maxInventoryFiles: 4096,
  maxEntries: 40000,
  maxDepth: 24,
  maxFileBytes: 512 * 1024,
  maxTotalBytes: 32 * 1024 * 1024,
  maxAstNodesPerFile: 160000,
  maxSymbolsPerFile: 1600,
  maxReferencesPerFile: 2400,
  maxNodes: 40000,
  maxEdges: 60000,
  maxUnresolved: 30000,
  maxOutputBytes: 24 * 1024 * 1024,
  timeoutMs: 45000,
});
const hash = (s: string | Buffer) =>
  createHash("sha256").update(s).digest("hex");
const short = (s: string) => s.replace(/\p{Cc}/gu, " ").slice(0, 160);
const excluded = new Set([
  "node_modules",
  "vendor",
  "dist",
  "build",
  "release",
  "coverage",
  "logs",
  "artifacts",
  "archive",
  "archives",
  "target",
  "__pycache__",
  "secrets",
  "credentials",
  "private",
  "download",
  "downloads",
  "backups",
  "backup",
  "snapshots",
  "recovery",
  "venv",
  "env",
  "test-results",
  "playwright-report",
  "blob-report",
]);
const defaultOnly = new Set(["tests", "test", "tools", "research", "drafts"]);
const excludedName = (s: string) =>
  s.startsWith(".") ||
  excluded.has(s.toLowerCase()) ||
  /^reference-source(?:$|[_.-])/i.test(s) ||
  /^(?:release|build|package|review)[_-]bundle(?:[_-]|$)/i.test(s) ||
  /(?:^|[_.-])(?:secret|credentials)(?:[_.-]|$)/i.test(s);
const excludedRelativePath = (relative: string) => {
  const lower = relative.toLowerCase();
  return (
    /^(?:memory|memories)(?:\/|$)/.test(lower) ||
    /(?:^|\/)(?:_agents|_agent|\.agents|\.agent|\.codex)\/(?:memory|memories)(?:\/|$)/.test(lower) ||
    /^runtime\/(?:releases|qualifications)(?:\/|$)/.test(lower) ||
    /(?:^|\/)anisguard-runtime\/versions(?:\/|$)/.test(lower)
  );
};
const LARGE_CPP_INCLUDE_LANGUAGES = new Set(["cpp", "c", "cuda", "objc"]);
const MAX_LARGE_CPP_INCLUDE_BYTES = 4 * 1024 * 1024;
const MAX_LARGE_CPP_INCLUDE_FILES = 64;
const MAX_LARGE_CPP_INCLUDE_FACTS = 256;
const LARGE_CPP_INCLUDE_RE = /^\s*#\s*include\s+"([^"\r\n]{1,240})"/;

async function scanLargeCppIncludes(
  root: string,
  file: GraphSource,
  absolute: string,
  expectedStat: { dev: number; ino: number; size: number },
): Promise<{ sha256: string; lines: number; facts: SourceFact[] } | null> {
  let handle;
  try {
    await checkedPath(root, file.path);
    handle = await fs.open(
      absolute,
      constants.O_RDONLY | constants.O_NOFOLLOW,
    );
    const before = await handle.stat();
    if (
      !before.isFile() ||
      before.dev !== expectedStat.dev ||
      before.ino !== expectedStat.ino ||
      before.size !== expectedStat.size ||
      before.size > MAX_LARGE_CPP_INCLUDE_BYTES
    )
      return null;
    const digest = createHash("sha256");
    const chunkBuf = Buffer.allocUnsafe(65536);
    const facts: SourceFact[] = [];
    let offset = 0;
    let lineNo = 1;
    let carry = "";
    while (offset < expectedStat.size) {
      const toRead = Math.min(chunkBuf.length, expectedStat.size - offset);
      const { bytesRead } = await handle.read(chunkBuf, 0, toRead, offset);
      if (!bytesRead) break;
      const slice = chunkBuf.subarray(0, bytesRead);
      if (slice.includes(0)) return null;
      digest.update(slice);
      offset += bytesRead;
      const text = carry + slice.toString("utf8");
      const lines = text.split("\n");
      carry = lines.pop() ?? "";
      for (const rawLine of lines) {
        if (facts.length < MAX_LARGE_CPP_INCLUDE_FACTS) {
          const m = LARGE_CPP_INCLUDE_RE.exec(rawLine);
          if (m) {
            facts.push({
              kind: "import",
              line: lineNo,
              name: short(m[1].trim()),
              dependencyKind: "include",
              includeStyle: "quoted",
            });
          }
        }
        lineNo++;
      }
    }
    if (carry && facts.length < MAX_LARGE_CPP_INCLUDE_FACTS) {
      const m = LARGE_CPP_INCLUDE_RE.exec(carry);
      if (m) {
        facts.push({
          kind: "import",
          line: lineNo,
          name: short(m[1].trim()),
          dependencyKind: "include",
          includeStyle: "quoted",
        });
      }
    }
    const after = await handle.stat();
    if (
      offset !== expectedStat.size ||
      before.mtimeMs !== after.mtimeMs ||
      before.ctimeMs !== after.ctimeMs ||
      before.size !== after.size
    )
      return null;
    return { sha256: digest.digest("hex"), lines: lineNo, facts };
  } catch {
    return null;
  } finally {
    await handle?.close();
  }
}

const inside = (root: string, target: string) => {
  const rel = path.relative(root, target);
  return (
    rel === "" ||
    (!path.isAbsolute(rel) && rel !== ".." && !rel.startsWith(`..${path.sep}`))
  );
};
function selectionFor(input: string) {
  if (
    typeof input !== "string" ||
    Buffer.byteLength(input) > 1024 ||
    input.includes("\0") ||
    input.includes("\\") ||
    path.posix.isAbsolute(input) ||
    path.win32.isAbsolute(input) ||
    /^[a-z]:/i.test(input)
  )
    throw new Error("Selection must be a relative workspace path.");
  const parts = input.split("/").filter((p) => p && p !== ".");
  const normalized = parts.join("/") || ".";
  if (
    parts.some((p) => p === ".." || excludedName(p)) ||
    excludedRelativePath(normalized)
  )
    throw new Error("Excluded or traversing selection.");
  return normalized;
}
function limitsFor(input: Partial<GraphLimits>): GraphLimits {
  const limits = { ...GRAPH_LIMITS };
  for (const [key, value] of Object.entries(input)) {
    const k = key as keyof GraphLimits;
    if (
      !Object.hasOwn(limits, k) ||
      !Number.isSafeInteger(value) ||
      value! < (k === "maxOutputBytes" ? 4096 : 1) ||
      value! > GRAPH_LIMITS[k]
    )
      throw new Error(
        `Invalid graph limit ${key}; ceilings may only be lowered.`,
      );
    limits[k] = value!;
  }
  if (limits.maxNodes < limits.maxFiles)
    throw new Error(
      "maxNodes must hold maxFiles file nodes; lower maxFiles too.",
    );
  if (limits.maxInventoryFiles < limits.maxFiles)
    throw new Error(
      "maxInventoryFiles must hold maxFiles; lower maxFiles too.",
    );
  return limits;
}
async function checkedPath(root: string, relative: string) {
  let current = root;
  for (const part of relative.split("/").filter((p) => p && p !== ".")) {
    current = path.join(current, part);
    if ((await fs.lstat(current)).isSymbolicLink())
      throw new Error("Symbolic links are excluded.");
  }
  if (!inside(root, await fs.realpath(current)))
    throw new Error("Path escaped workspace.");
  return current;
}
type JSFile = {
  ast: ts.SourceFile;
  file: GraphSource;
  symbols: Map<ts.Node, string>;
  facts: SourceFact[];
  mutations: ts.Expression[];
  calls: { node: ts.CallExpression | ts.NewExpression; owner: string }[];
};
function jsCallee(expression: ts.Expression, depth = 0): string {
  if (depth > 24) return "[computed]";
  if (ts.isIdentifier(expression)) return expression.text;
  if (expression.kind === ts.SyntaxKind.ThisKeyword) return "this";
  if (expression.kind === ts.SyntaxKind.SuperKeyword) return "super";
  if (ts.isPropertyAccessExpression(expression))
    return `${jsCallee(expression.expression, depth + 1)}.${expression.name.text}`;
  return "[computed]";
}
const completeBinding = (file: GraphSource) =>
  ["parsed", "limited"].includes(file.status) &&
  !file.ast_limited &&
  !file.parse_errors &&
  !file.omitted_symbols;

/** Read-only source graph. Syntax and unique static bindings are evidence;
 * neither call order nor runtime reachability is inferred. */
export async function buildSourceGraph(
  workspace: string,
  options: { path?: string; limits?: Partial<GraphLimits> } = {},
): Promise<GraphReport> {
  if (!path.isAbsolute(workspace))
    throw new Error("Workspace must be absolute.");
  const root = await fs.realpath(workspace);
  if (!(await fs.stat(root)).isDirectory())
    throw new Error("Workspace must be a directory.");
  const selection = selectionFor(options.path ?? "."),
    limits = limitsFor(options.limits ?? {});
  await checkedPath(root, selection);
  const deadline = Date.now() + limits.timeoutMs;
  const coverage = {
    entries: 0,
    inventory_complete: true,
    source_files: 0,
    parsed_files: 0,
    inventoried_files: 0,
    excluded_entries: 0,
    symlinks: 0,
    unsupported: {} as Record<string, number>,
    omissions: {
      inventory: 0,
      files: 0,
      symbols: 0,
      references: 0,
      edges: 0,
      unresolved: 0,
      derived_packets: 0,
      application_analysis: 0,
    },
    root_default_omits: selection === "." ? [...defaultOnly] : [],
    elapsed_ms: 0,
    module_inventory: [] as {
      path: string;
      source_files: number;
      inventoried_files: number;
      read_files: number;
      parsed_files: number;
    }[],
  };
  const report: GraphReport = {
    schema_version: 1,
    repo_scope: root,
    selection,
    graph_id: "",
    generated_at: new Date().toISOString(),
    status: "ready",
    analysis: {
      engine: "Source Lens",
      runtime_verified: false,
      limits,
      coverage,
      limitations: [
        "Static source declarations, lexical nesting and unique call/import bindings; no runtime execution, order, complete control flow or reachability is claimed.",
        "JS/TS uses TypeScript binding over selected in-memory files without target configuration, dependencies or execution. Native calls use conservative lexical scope and uniquely observed imported declarations.",
        "C++ preprocessing/overload resolution, Rust macros/cfg/traits, Python dynamic loading/monkey patching and dynamic/computed calls require further evidence.",
        "Unsupported languages, excluded paths, symlinks and all per-file/global limits are reported. Inventory completeness applies only inside this declared scope; clipped syntax prevents call binding for that file.",
        "Hashes identify observed bytes, not an atomic repository snapshot. Filesystem race checks are not an OS sandbox.",
      ],
    },
    nodes: [],
    edges: [],
    unresolved: [],
    http_clients: [],
    source_manifest: [],
    derived_packets: [],
    application_analysis: [],
  };
  const started = Date.now(),
    contents = new Map<string, string>();
  const derivedPacketIds = new Set<string>();
  const stack: { relative: string; depth: number }[] = [
    { relative: selection, depth: 0 },
  ];
  let totalBytes = 0,
    readFiles = 0;
  const moduleCounts = new Map<
    string,
    {
      path: string;
      source_files: number;
      inventoried_files: number;
      read_files: number;
      parsed_files: number;
    }
  >();
  const moduleForPath = (relative: string) =>
    relative.includes("/") ? relative.split("/")[0] : ".";
  const largeCppIncludeQueue: Array<{
    file: GraphSource;
    absolute: string;
    stat: { dev: number; ino: number; size: number };
  }> = [];
  while (stack.length) {
    if (coverage.entries >= limits.maxEntries || Date.now() > deadline) {
      coverage.inventory_complete = false;
      coverage.omissions.inventory += stack.length;
      break;
    }
    const { relative, depth } = stack.pop()!;
    coverage.entries++;
    const absolute = path.join(root, relative);
    let stat;
    try {
      stat = await fs.lstat(absolute);
    } catch {
      coverage.omissions.inventory++;
      coverage.inventory_complete = false;
      continue;
    }
    if (stat.isSymbolicLink()) {
      coverage.symlinks++;
      continue;
    }
    if (stat.isDirectory()) {
      if (depth >= limits.maxDepth) {
        coverage.inventory_complete = false;
        coverage.omissions.inventory++;
        continue;
      }
      let entries;
      try {
        entries = await fs.readdir(absolute, { withFileTypes: true });
      } catch {
        coverage.inventory_complete = false;
        coverage.omissions.inventory++;
        continue;
      }
      entries.sort((a, b) => b.name.localeCompare(a.name, "en"));
      for (const entry of entries) {
        const child =
          relative === "." ? entry.name : `${relative}/${entry.name}`;
        if (
          excludedName(entry.name) ||
          excludedRelativePath(child) ||
          (selection === "." &&
            entry.isDirectory() &&
            defaultOnly.has(entry.name.toLowerCase()))
        ) {
          coverage.excluded_entries++;
          continue;
        }
        stack.push({ relative: child, depth: depth + 1 });
      }
      continue;
    }
    if (!stat.isFile()) continue;
    const language = languageForPath(relative);
    if (!language) {
      if (unsupportedSourceExtension.test(relative)) {
        const ext = path.extname(relative).toLowerCase();
        coverage.unsupported[ext] = (coverage.unsupported[ext] ?? 0) + 1;
      }
      continue;
    }
    coverage.source_files++;
    const moduleName = moduleForPath(relative);
    let module = moduleCounts.get(moduleName);
    if (!module && moduleCounts.size < limits.maxInventoryFiles) {
      module = {
        path: moduleName,
        source_files: 0,
        inventoried_files: 0,
        read_files: 0,
        parsed_files: 0,
      };
      moduleCounts.set(moduleName, module);
    }
    if (module) module.source_files++;
    else {
      coverage.omissions.inventory++;
      coverage.inventory_complete = false;
    }
    if (report.source_manifest.length >= limits.maxInventoryFiles) {
      coverage.omissions.files++;
      coverage.omissions.inventory++;
      coverage.inventory_complete = false;
      continue;
    }
    const file: GraphSource = {
      path: relative,
      sha256: "",
      bytes: stat.size,
      language,
      status: "inventoried",
      symbols: 0,
      references: 0,
      ast_nodes: 0,
      omitted_symbols: 0,
      omitted_references: 0,
      ast_limited: false,
      parse_errors: 0,
    };
    report.source_manifest.push(file);
    coverage.inventoried_files++;
    if (module) module.inventoried_files++;
    if (readFiles >= limits.maxFiles) {
      file.status = "file-limit";
      coverage.omissions.files++;
      continue;
    }
    if (
      stat.size > limits.maxFileBytes ||
      totalBytes + stat.size > limits.maxTotalBytes
    ) {
      file.status = "byte-limit";
      coverage.omissions.files++;
      if (
        LARGE_CPP_INCLUDE_LANGUAGES.has(language) &&
        stat.size <= MAX_LARGE_CPP_INCLUDE_BYTES &&
        largeCppIncludeQueue.length < MAX_LARGE_CPP_INCLUDE_FILES
      ) {
        largeCppIncludeQueue.push({
          file,
          absolute,
          stat: { dev: stat.dev, ino: stat.ino, size: stat.size },
        });
      }
      continue;
    }
    let handle;
    try {
      await checkedPath(root, relative);
      handle = await fs.open(
        absolute,
        constants.O_RDONLY | constants.O_NOFOLLOW,
      );
      const before = await handle.stat();
      if (
        !before.isFile() ||
        before.dev !== stat.dev ||
        before.ino !== stat.ino ||
        before.size !== stat.size
      )
        throw new Error("File changed before read");
      const bytes = Buffer.alloc(stat.size + 1);
      let length = 0;
      while (length < bytes.length) {
        const read = await handle.read(
          bytes,
          length,
          bytes.length - length,
          length,
        );
        if (!read.bytesRead) break;
        length += read.bytesRead;
      }
      const after = await handle.stat();
      if (
        length !== stat.size ||
        before.mtimeMs !== after.mtimeMs ||
        before.ctimeMs !== after.ctimeMs ||
        before.size !== after.size ||
        bytes.subarray(0, length).includes(0)
      )
        throw new Error("Changing or binary source");
      const data = bytes.subarray(0, length);
      file.sha256 = hash(data);
      totalBytes += data.length;
      contents.set(relative, data.toString("utf8"));
      file.status = "read";
      readFiles++;
      if (module) module.read_files++;
    } catch {
      file.status = "unreadable-changing-or-binary";
      coverage.omissions.files++;
    } finally {
      await handle?.close();
    }
  }
  // Inventory is collected before parsing. A large early file cannot consume
  // the next module's symbol/reference allowance or erase its inventory row.
  const jsFiles = new Map<string, JSFile>();
  const nativeFiles = new Map<
    string,
    Awaited<ReturnType<typeof nativeGraph>>
  >();
  const allFacts: SourceEvidence[] = [];
  const evidence = (
    file: { path: string; sha256: string },
    line: number,
    end = line,
  ): GraphEvidence => ({
    path: file.path,
    sha256: file.sha256,
    line,
    end_line: end,
  });
  const addUnresolved = (item: GraphReport["unresolved"][number]) => {
    if (report.unresolved.length < limits.maxUnresolved)
      report.unresolved.push(item);
    else coverage.omissions.unresolved++;
  };
  const addEdge = (
    source: string,
    target: string,
    kind: "imports" | "calls",
    label: string,
    where: GraphEvidence,
  ) => {
    if (report.edges.length >= limits.maxEdges) {
      coverage.omissions.edges++;
      return;
    }
    report.edges.push({
      id: `edge:${hash(`${source}:${target}:${kind}:${where.path}:${where.line}:${report.edges.length}`).slice(0, 24)}`,
      source,
      target,
      kind,
      confidence: "static",
      label: short(label),
      evidence: [where],
    });
  };
  for (const file of report.source_manifest) {
    const source = contents.get(file.path),
      fileId = `file:${file.path}`;
    // Unread rows remain in the inventory with an explicit status. They do not
    // become graph entities with a fabricated or missing content identity.
    if (source === undefined) continue;
    report.nodes.push({
      ...evidence(file, 1, source?.split("\n").length ?? 1),
      id: fileId,
      file_id: fileId,
      kind: "file",
      label: path.posix.basename(file.path),
      language: file.language,
    });
    if (Date.now() > deadline) {
      file.status = "timeout";
      coverage.omissions.files++;
      continue;
    }
    const facts: SourceFact[] = [];
    try {
      if (file.language === "javascript" || file.language === "typescript") {
        // Use the existing, pinned REA projection. These are source-derived
        // findings, not new call edges or evidence of runtime execution.
        const rea = analyzeRea({
          path: file.path,
          language: file.language,
          source,
          maxAstNodes: limits.maxAstNodesPerFile,
          maxFacts: limits.maxReferencesPerFile,
          analysisDeadline: deadline,
        });
        report.application_analysis!.push({
          ...evidence(file, 1, source.split("\n").length),
          ...rea.applicationAnalysis,
        });
        coverage.omissions.derived_packets +=
          rea.applicationAnalysis.omittedFindings;
        for (const fact of rea.facts) {
          const { line, ...finding } = fact;
          const id = `rea:${hash(`${file.path}:${file.sha256}:${line}:${JSON.stringify(finding)}`).slice(0, 24)}`;
          if (derivedPacketIds.has(id)) continue;
          if (
            report.derived_packets!.length >= Math.min(limits.maxEdges, 10000)
          ) {
            coverage.omissions.derived_packets++;
            continue;
          }
          derivedPacketIds.add(id);
          report.derived_packets!.push({
            ...finding,
            ...evidence(file, line, line),
            id,
            engine: "rea-static",
            pin: REA_PIN,
          });
        }
        const ast = ts.createSourceFile(
          path.join(root, file.path),
          source,
          ts.ScriptTarget.Latest,
          true,
        );
        file.parse_errors =
          (ast as ts.SourceFile & { parseDiagnostics?: unknown[] })
            .parseDiagnostics?.length ?? 0;
        const result: JSFile = {
          ast,
          file,
          facts,
          symbols: new Map(),
          mutations: [],
          calls: [],
        };
        jsFiles.set(path.join(root, file.path), result);
        const pending: { node: ts.Node; owner: string }[] = [
          { node: ast, owner: fileId },
        ];
        while (pending.length) {
          if (
            ++file.ast_nodes > limits.maxAstNodesPerFile ||
            Date.now() > deadline
          ) {
            file.ast_limited = true;
            break;
          }
          const { node, owner } = pending.pop()!;
          let currentOwner = owner;
          let label = "",
            kind = "";
          const named = node as ts.NamedDeclaration;
          if (
            ts.isFunctionDeclaration(node) ||
            ts.isMethodDeclaration(node) ||
            ts.isGetAccessorDeclaration(node) ||
            ts.isSetAccessorDeclaration(node) ||
            ts.isFunctionExpression(node) ||
            ts.isArrowFunction(node) ||
            ts.isConstructorDeclaration(node)
          ) {
            kind = ts.isMethodDeclaration(node) ? "method" : "function";
            label = ts.isConstructorDeclaration(node)
              ? "constructor"
              : (named.name?.getText(ast) ?? "");
            if (
              !label &&
              ts.isVariableDeclaration(node.parent) &&
              ts.isIdentifier(node.parent.name)
            )
              label = node.parent.name.text;
            if (!label && ts.isPropertyAssignment(node.parent))
              label = node.parent.name.getText(ast);
            label ||= `[anonymous@${ast.getLineAndCharacterOfPosition(node.getStart(ast)).line + 1}]`;
          } else if (
            ts.isClassDeclaration(node) ||
            ts.isClassExpression(node) ||
            ts.isInterfaceDeclaration(node) ||
            ts.isEnumDeclaration(node) ||
            ts.isTypeAliasDeclaration(node) ||
            ts.isModuleDeclaration(node)
          ) {
            kind =
              ts.isClassDeclaration(node) || ts.isClassExpression(node)
                ? "class"
                : ts.isInterfaceDeclaration(node)
                  ? "interface"
                  : ts.isEnumDeclaration(node)
                    ? "enum"
                    : ts.isModuleDeclaration(node)
                      ? "namespace"
                      : "type";
            label = named.name?.getText(ast) ?? "[anonymous class]";
          }
          if (kind) {
            file.symbols++;
            if (
              file.symbols <= limits.maxSymbolsPerFile &&
              report.nodes.length < limits.maxNodes - limits.maxFiles
            ) {
              const id = `symbol:${hash(`${file.path}:${node.getStart(ast)}:${kind}:${label}`).slice(0, 24)}`;
              report.nodes.push({
                ...evidence(
                  file,
                  ast.getLineAndCharacterOfPosition(node.getStart(ast)).line +
                    1,
                  ast.getLineAndCharacterOfPosition(node.end).line + 1,
                ),
                id,
                kind: "symbol",
                label: short(label),
                parent: owner,
                file_id: fileId,
                language: file.language,
                symbol_kind: kind,
              });
              result.symbols.set(node, id);
              if (
                (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) &&
                ts.isVariableDeclaration(node.parent)
              )
                result.symbols.set(node.parent, id);
              if (
                (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) &&
                ts.isPropertyAssignment(node.parent)
              )
                result.symbols.set(node.parent, id);
              currentOwner = id;
            } else file.omitted_symbols++;
          }
          if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
            const spec = node.moduleSpecifier;
            if (spec && ts.isStringLiteralLike(spec))
              facts.push({
                kind: "import",
                name: spec.text,
                line:
                  ast.getLineAndCharacterOfPosition(node.getStart(ast)).line +
                  1,
              });
          }
          if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
            file.references++;
            if (result.calls.length < limits.maxReferencesPerFile)
              result.calls.push({ node, owner: currentOwner });
            else file.omitted_references++;
          }
          if (
            ts.isBinaryExpression(node) &&
            node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
            node.operatorToken.kind <= ts.SyntaxKind.LastAssignment
          )
            result.mutations.push(node.left);
          if (
            (ts.isPrefixUnaryExpression(node) ||
              ts.isPostfixUnaryExpression(node)) &&
            [
              ts.SyntaxKind.PlusPlusToken,
              ts.SyntaxKind.MinusMinusToken,
            ].includes(node.operator)
          )
            result.mutations.push(node.operand);
          const children: ts.Node[] = [];
          ts.forEachChild(node, (child) => {
            children.push(child);
          });
          for (let i = children.length - 1; i >= 0; i--)
            pending.push({ node: children[i], owner: currentOwner });
        }
      } else {
        const result = await nativeGraph(source, file, limits, deadline);
        nativeFiles.set(file.path, result);
        for (const node of result.nodes) {
          if (report.nodes.length < limits.maxNodes - limits.maxFiles)
            report.nodes.push(node);
          else file.omitted_symbols++;
        }
        facts.push(...result.facts);
      }
      file.status =
        file.ast_limited || file.omitted_symbols || file.omitted_references
          ? "limited"
          : file.parse_errors
            ? "syntax-errors"
            : "parsed";
      coverage.parsed_files++;
      const module = moduleCounts.get(moduleForPath(file.path));
      if (module) module.parsed_files++;
    } catch {
      file.status = "parse-failed";
      coverage.omissions.files++;
    }
    allFacts.push({
      path: file.path,
      sha256: file.sha256,
      bytes: file.bytes,
      language: file.language,
      parser: parserForLanguage(file.language),
      facts,
      parseErrors: file.parse_errors,
      astLimited: file.ast_limited,
      omittedFacts: 0,
    });
  }
  for (const entry of largeCppIncludeQueue) {
    if (Date.now() > deadline) break;
    const scanned = await scanLargeCppIncludes(
      root,
      entry.file,
      entry.absolute,
      entry.stat,
    );
    if (!scanned) continue;
    entry.file.sha256 = scanned.sha256;
    entry.file.ast_limited = true;
    const fileId = `file:${entry.file.path}`;
    if (report.nodes.length < limits.maxNodes) {
      report.nodes.push({
        ...evidence(entry.file, 1, scanned.lines),
        id: fileId,
        file_id: fileId,
        kind: "file",
        label: path.posix.basename(entry.file.path),
        language: entry.file.language,
      });
    }
    allFacts.push({
      path: entry.file.path,
      sha256: entry.file.sha256,
      bytes: entry.file.bytes,
      language: entry.file.language,
      parser: parserForLanguage(entry.file.language),
      facts: scanned.facts,
      parseErrors: 0,
      astLimited: true,
      omittedFacts: 0,
    });
  }
  resolveDependencies(allFacts);
  const factsByFile = new Map(allFacts.map((f) => [f.path, f.facts]));
  const nodesById = new Map(report.nodes.map((n) => [n.id, n]));
  const filesByPath = new Map(report.source_manifest.map((f) => [f.path, f]));
  for (const file of allFacts)
    for (const fact of file.facts) {
      const where = evidence(file, fact.line);
      if (fact.target)
        addEdge(
          `file:${file.path}`,
          `file:${fact.target}`,
          "imports",
          fact.name,
          where,
        );
      else
        addUnresolved({
          ...where,
          owner: `file:${file.path}`,
          kind: "import",
          name: short(fact.name),
          reason: fact.candidates?.length
            ? "ambiguous-import"
            : fact.resolution === "external"
              ? "external-or-unobserved-module"
              : "unresolved-import",
          candidates: fact.candidates,
        });
    }
  if (jsFiles.size) {
    const compilerOptions: ts.CompilerOptions = {
      noLib: true,
      noResolve: false,
      allowJs: true,
      checkJs: true,
      target: ts.ScriptTarget.Latest,
      module: ts.ModuleKind.NodeNext,
      moduleResolution: ts.ModuleResolutionKind.NodeNext,
      skipLibCheck: true,
    };
    const host: ts.CompilerHost = {
      getSourceFile: (filename) => jsFiles.get(path.normalize(filename))?.ast,
      getDefaultLibFileName: () => "",
      writeFile: () => {
        throw new Error("Read-only graph host");
      },
      getCurrentDirectory: () => root,
      getDirectories: () => [],
      fileExists: (filename) => jsFiles.has(path.normalize(filename)),
      readFile: (filename) => jsFiles.get(path.normalize(filename))?.ast.text,
      directoryExists: (directory) =>
        directory === root ||
        [...jsFiles.keys()].some((f) => f.startsWith(directory + path.sep)),
      getCanonicalFileName: (filename) => filename,
      useCaseSensitiveFileNames: () => true,
      getNewLine: () => "\n",
    };
    const program = ts.createProgram(
        [...jsFiles.keys()],
        compilerOptions,
        host,
      ),
      checker = program.getTypeChecker();
    const mutatedSymbols = new Set<ts.Symbol>();
    const symbolFor = (expression: ts.Expression) => {
      let symbol = checker.getSymbolAtLocation(
        ts.isPropertyAccessExpression(expression)
          ? expression.name
          : expression,
      );
      if (symbol && symbol.flags & ts.SymbolFlags.Alias)
        symbol = checker.getAliasedSymbol(symbol);
      return symbol;
    };
    const mutationTargets = (expression: ts.Expression): ts.Expression[] => {
      if (ts.isParenthesizedExpression(expression))
        return mutationTargets(expression.expression);
      if (ts.isArrayLiteralExpression(expression))
        return expression.elements.flatMap((item) =>
          ts.isSpreadElement(item)
            ? mutationTargets(item.expression)
            : mutationTargets(item),
        );
      if (ts.isObjectLiteralExpression(expression))
        return expression.properties.flatMap((item) =>
          ts.isShorthandPropertyAssignment(item)
            ? [item.name]
            : ts.isPropertyAssignment(item)
              ? mutationTargets(item.initializer)
              : ts.isSpreadAssignment(item)
                ? mutationTargets(item.expression)
                : [],
        );
      return [expression];
    };
    for (const file of jsFiles.values())
      for (const mutation of file.mutations)
        for (const target of mutationTargets(mutation)) {
          const symbol = symbolFor(target);
          if (symbol) mutatedSymbols.add(symbol);
        }
    const isMutated = (expression: ts.Expression): boolean => {
      const symbol = symbolFor(expression);
      return (
        Boolean(symbol && mutatedSymbols.has(symbol)) ||
        (ts.isPropertyAccessExpression(expression) &&
          isMutated(expression.expression))
      );
    };
    const targetIds = (expression: ts.Expression): string[] => {
      const symbol = symbolFor(expression);
      return [
        ...new Set(
          (symbol?.declarations ?? []).flatMap((declaration) => {
            const file = jsFiles.get(declaration.getSourceFile().fileName);
            const id = file?.symbols.get(declaration);
            return id ? [id] : [];
          }),
        ),
      ];
    };
    for (const { ast, file, calls } of jsFiles.values())
      for (const { node, owner } of calls) {
        const where = evidence(
          file,
          ast.getLineAndCharacterOfPosition(node.getStart(ast)).line + 1,
          ast.getLineAndCharacterOfPosition(node.end).line + 1,
        );
        const expression = node.expression;
        const isRequire =
          ts.isIdentifier(expression) &&
          expression.text === "require" &&
          !checker.getSymbolAtLocation(expression)?.declarations?.length;
        const isImport = expression.kind === ts.SyntaxKind.ImportKeyword;
        if (isRequire || isImport) {
          const arg = node.arguments?.[0];
          const fact: SourceFact = {
            kind: "import",
            name: arg && ts.isStringLiteralLike(arg) ? arg.text : "[computed]",
            line: where.line,
          };
          const row = {
            path: file.path,
            facts: [fact],
            language: file.language,
          } as SourceEvidence;
          resolveDependencies([
            row,
            ...allFacts.filter((f) => f.path !== file.path),
          ]);
          if (fact.target)
            addEdge(
              owner,
              `file:${fact.target}`,
              "imports",
              `${isRequire ? "require" : "import"} ${fact.name}`,
              where,
            );
          else
            addUnresolved({
              ...where,
              owner,
              kind: "import",
              name: short(fact.name),
              reason: "dynamic-or-unobserved-import",
            });
          continue;
        }
        if (
          ts.isIdentifier(expression) &&
          expression.text === "fetch" &&
          !checker.getSymbolAtLocation(expression)?.declarations?.length
        ) {
          const arg = node.arguments?.[0];
          let route: string | undefined;
          if (arg && ts.isStringLiteralLike(arg))
            route = arg.text.split("?")[0];
          else if (
            arg &&
            ts.isTemplateExpression(arg) &&
            arg.head.text.includes("?")
          )
            route = arg.head.text.split("?")[0];
          let method: string | undefined = "GET";
          const opts = node.arguments?.[1];
          if (opts) {
            if (!ts.isObjectLiteralExpression(opts)) method = undefined;
            else {
              let uncertain = false;
              for (const property of opts.properties) {
                // Unsupported option syntax must not establish method absence.
                // Shorthand, computed keys, accessors and spreads may supply or
                // override method; __proto__ may supply an inherited method.
                if (
                  !ts.isPropertyAssignment(property) ||
                  ts.isComputedPropertyName(property.name) ||
                  !(
                    ts.isIdentifier(property.name) ||
                    ts.isStringLiteralLike(property.name) ||
                    ts.isNumericLiteral(property.name)
                  )
                ) {
                  uncertain = true;
                  continue;
                }
                if (property.name.text === "__proto__") {
                  uncertain = true;
                  continue;
                }
                if (property.name.text !== "method") continue;
                if (ts.isStringLiteralLike(property.initializer))
                  method = property.initializer.text.toUpperCase();
                else uncertain = true;
              }
              if (uncertain) method = undefined;
            }
          }
          if (
            route?.startsWith("/") &&
            !route.startsWith("//") &&
            route.length <= 512 &&
            method &&
            /^[A-Z]{3,12}$/.test(method)
          )
            report.http_clients.push({ ...where, owner, route, method });
          else
            addUnresolved({
              ...where,
              owner,
              kind: "http",
              name: "fetch",
              reason: "dynamic-path-or-method",
            });
        }
        const callee = jsCallee(expression),
          staticExpression = !callee.includes("[computed]");
        const mutated = staticExpression && isMutated(expression);
        const ids =
          staticExpression && !mutated && completeBinding(file)
            ? targetIds(expression)
            : [];
        const valid = ids.filter((id) => {
          const n = nodesById.get(id);
          const f = n && filesByPath.get(n.path);
          return (
            n &&
            f &&
            completeBinding(f) &&
            ["function", "method", "class"].includes(n.symbol_kind ?? "")
          );
        });
        if (valid.length === 1 && ids.length === 1)
          addEdge(owner, valid[0], "calls", short(callee), where);
        else
          addUnresolved({
            ...where,
            owner,
            kind: "call",
            name: short(callee),
            reason: !staticExpression
              ? "computed-call"
              : !completeBinding(file)
                ? "incomplete-source-binding"
                : mutated
                  ? "reassigned-binding"
                  : ids.length > 1
                    ? "ambiguous-binding"
                    : "unresolved-binding",
            ...(ids.length > 1 ? { candidates: ids.slice(0, 8) } : {}),
          });
      }
  }
  // Native imports are linked only to observed module declarations. Arbitrary
  // same-name functions elsewhere in the workspace are never candidate callees.
  const topSymbols = (filename: string, name?: string) =>
    report.nodes.filter(
      (n) =>
        n.path === filename &&
        n.kind === "symbol" &&
        n.parent === `file:${filename}` &&
        (!name || n.label === name),
    );
  const qualifiedSymbols = (filename: string) =>
    report.nodes.flatMap((node) => {
      if (node.path !== filename || node.kind !== "symbol") return [];
      let prefix = "",
        parent = node.parent;
      while (parent && parent !== node.file_id) {
        const ancestor = nodesById.get(parent);
        if (
          !ancestor ||
          !["namespace", "module"].includes(ancestor.symbol_kind ?? "")
        )
          return [];
        prefix = `${ancestor.label}::${prefix}`;
        parent = ancestor.parent;
      }
      return [{ node, name: `${prefix}${node.label}` }];
    });
  const bind = (scope: LexicalScope, name: string, ids: string[]) =>
    scope.bindings.set(name, [
      ...(scope.bindings.get(name) ?? []),
      ...(ids.length ? ids : [null]),
    ]);
  for (const [filename, native] of nativeFiles) {
    const file = filesByPath.get(filename)!;
    for (const { node, name } of qualifiedSymbols(filename))
      if (name !== node.label) bind(native.scope, name, [node.id]);
    for (const imp of native.imports) {
      const fact = (factsByFile.get(filename) ?? []).find(
        (f) =>
          f.line === imp.line &&
          (f.name === imp.module ||
            f.importedNames?.includes(imp.imported) ||
            imp.module.replace(/^\.+/, "") === f.name),
      );
      if (fact?.target) {
        if (imp.imported === "*") {
          bind(imp.scope, imp.local, []);
          for (const symbol of topSymbols(fact.target))
            bind(imp.scope, `${imp.local}.${symbol.label}`, [symbol.id]);
        } else
          bind(
            imp.scope,
            imp.local,
            topSymbols(fact.target, imp.imported).map((n) => n.id),
          );
      } else bind(imp.scope, imp.local, []);
    }
    for (const fact of factsByFile.get(filename) ?? [])
      if (fact.target) {
        if (file.language === "cpp")
          for (const { node, name } of qualifiedSymbols(fact.target))
            bind(native.scope, name, [node.id]);
        if (file.language === "rust" && fact.dependencyKind === "module")
          for (const symbol of topSymbols(fact.target))
            bind(native.scope, `${fact.name}::${symbol.label}`, [symbol.id]);
      }
    for (const call of native.calls) {
      let candidates: (string | null)[] = [];
      for (
        let scope: LexicalScope | undefined = call.scope;
        scope;
        scope = scope.parent
      ) {
        const receiver = call.name.split(/[.:]/)[0];
        if (
          receiver !== call.name &&
          (scope.bindings.get(receiver)?.length ?? 0) > 1
        )
          break;
        if (scope.bindings.has(call.name)) {
          candidates = scope.bindings.get(call.name)!;
          break;
        }
        if (receiver !== call.name && scope.bindings.has(receiver)) break;
      }
      const ids = [
        ...new Set(
          candidates.filter((s): s is string => s !== null && nodesById.has(s)),
        ),
      ];
      const valid = ids.filter((id) => {
        const node = nodesById.get(id)!;
        const f = filesByPath.get(node.path)!;
        return (
          completeBinding(f) &&
          ["function", "class", "struct"].includes(node.symbol_kind ?? "")
        );
      });
      if (
        valid.length === 1 &&
        ids.length === 1 &&
        !candidates.includes(null) &&
        completeBinding(file)
      )
        addEdge(call.owner, valid[0], "calls", call.name, {
          path: call.path,
          sha256: call.sha256,
          line: call.line,
          end_line: call.end_line,
        });
      else
        addUnresolved({
          path: call.path,
          sha256: call.sha256,
          line: call.line,
          end_line: call.end_line,
          owner: call.owner,
          kind: "call",
          name: call.name,
          reason: call.name.includes("[computed]")
            ? "computed-call"
            : !completeBinding(file)
              ? "incomplete-source-binding"
              : ids.length > 1
                ? "ambiguous-binding"
                : "unresolved-or-shadowed-binding",
          ...(ids.length > 1 ? { candidates: ids.slice(0, 8) } : {}),
        });
    }
  }
  coverage.omissions.symbols = report.source_manifest.reduce(
    (sum, file) => sum + file.omitted_symbols,
    0,
  );
  coverage.omissions.references = report.source_manifest.reduce(
    (sum, file) => sum + file.omitted_references,
    0,
  );
  coverage.elapsed_ms = Date.now() - started;
  coverage.module_inventory = [...moduleCounts.values()].sort((a, b) =>
    a.path.localeCompare(b.path, "en"),
  );
  report.graph_id = hash(
    JSON.stringify({
      selection,
      limits,
      files: report.source_manifest.map((f) => [f.path, f.sha256, f.status]),
      nodes: report.nodes.map((n) => n.id),
      edges: report.edges.map((e) => e.id),
      rea: { pin: REA_PIN, packets: report.derived_packets!.map((p) => p.id) },
    }),
  );
  if (
    !coverage.inventory_complete ||
    Object.values(coverage.omissions).some(Boolean) ||
    report.source_manifest.some((f) => f.status !== "parsed")
  )
    report.status = "partial";
  // Preserve the complete bounded file inventory when the relation payload hits
  // its envelope. Every dropped relation and symbol is counted explicitly.
  while (Buffer.byteLength(JSON.stringify(report)) > limits.maxOutputBytes) {
    report.status = "partial";
    if (report.derived_packets!.length) {
      const n = Math.max(1, Math.ceil(report.derived_packets!.length / 4));
      report.derived_packets!.splice(-n);
      coverage.omissions.derived_packets += n;
    } else if (report.application_analysis!.length) {
      const n = Math.max(1, Math.ceil(report.application_analysis!.length / 4));
      report.application_analysis!.splice(-n);
      coverage.omissions.application_analysis += n;
    } else if (report.unresolved.length) {
      const n = Math.max(1, Math.ceil(report.unresolved.length / 4));
      report.unresolved.splice(-n);
      coverage.omissions.unresolved += n;
    } else if (report.edges.length) {
      const n = Math.max(1, Math.ceil(report.edges.length / 4));
      report.edges.splice(-n);
      coverage.omissions.edges += n;
    } else if (report.http_clients.length) {
      coverage.omissions.references += report.http_clients.length;
      report.http_clients = [];
    } else if (report.nodes.some((n) => n.kind === "symbol")) {
      const symbols = report.nodes.filter((n) => n.kind === "symbol");
      const n = Math.max(1, Math.ceil(symbols.length / 4));
      const removed = new Set(symbols.slice(-n).map((s) => s.id));
      report.nodes = report.nodes.filter((s) => !removed.has(s.id));
      coverage.omissions.symbols += n;
    } else
      throw new Error(
        "Graph output limit cannot hold the file inventory; use a narrower --path.",
      );
  }
  return report;
}
