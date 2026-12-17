import * as path from "node:path";
import { constants } from "node:fs";
import * as fs from "node:fs/promises";
import { createHash } from "node:crypto";
import { Worker } from "node:worker_threads";
import {
  AnalysisLimits,
  AnalysisReport,
  ManifestEvidence,
  ModuleSummary,
  ParseRequest,
  ParseResult,
} from "./types";
import {
  languageForPath,
  parserForLanguage,
  SUPPORTED_LANGUAGES,
  unsupportedSourceExtension,
} from "./languages";
import { resolveDependencies } from "./resolve";
import {
  CargoManifestSummary,
  CargoModulePlan,
  interleaveCargoSources,
  moduleForPath,
  parseCargoManifest,
  planCargoModules,
} from "./cargo";
export type { AnalysisLimits, AnalysisReport } from "./types";
export { buildSourceGraph, GRAPH_LIMITS } from "./graph";
export type { GraphLimits, GraphReport } from "./graph-types";
export { SUPPORTED_LANGUAGES } from "./languages";

export const DEFAULT_LIMITS: Readonly<AnalysisLimits> = Object.freeze({
  maxFiles: 512,
  maxEntries: 20_000,
  maxDepth: 16,
  maxFileBytes: 512 * 1024,
  maxTotalBytes: 8 * 1024 * 1024,
  maxAstNodes: 80_000,
  maxFacts: 2_000,
  maxOutputBytes: 64 * 1024,
  timeoutMs: 10_000,
});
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
]);
const isExcluded = (name: string) =>
  name.startsWith(".") || excluded.has(name.toLowerCase());
const isExcludedRelativePath = (relative: string) => {
  const lower = relative.toLowerCase();
  return (
    /^runtime\/(?:releases|qualifications)(?:\/|$)/.test(lower) ||
    /(?:^|\/)anisguard-runtime\/versions(?:\/|$)/.test(lower)
  );
};
const hash = (buffer: Buffer) =>
  createHash("sha256").update(buffer).digest("hex");

function pageToken(plan: string, sourceOffset: number, factOffset = 0): string {
  return `sl2:${plan}:${sourceOffset}:${factOffset}`;
}

function pagePosition(
  token: string | undefined,
  plan: string,
  sourceCount: number,
): { sourceOffset: number; factOffset: number } {
  if (token === undefined) return { sourceOffset: 0, factOffset: 0 };
  if (Buffer.byteLength(token) > 256)
    throw new Error("Page cursor is too long.");
  const match = token.match(/^sl2:([a-f0-9]{64}):(\d+):(\d+)$/u);
  if (!match || match[1] !== plan)
    throw new Error("Page cursor does not match the current source inventory.");
  const sourceOffset = Number(match[2]);
  const factOffset = Number(match[3]);
  if (
    !Number.isSafeInteger(sourceOffset) ||
    sourceOffset < 0 ||
    sourceOffset >= sourceCount ||
    !Number.isSafeInteger(factOffset) ||
    factOffset < 0 ||
    factOffset > DEFAULT_LIMITS.maxFacts
  )
    throw new Error("Page cursor is outside the current source inventory.");
  return { sourceOffset, factOffset };
}

function limitsFor(input: Partial<AnalysisLimits> = {}): AnalysisLimits {
  const limits = { ...DEFAULT_LIMITS };
  for (const [key, value] of Object.entries(input)) {
    if (!Object.hasOwn(DEFAULT_LIMITS, key))
      throw new Error(`Unknown analysis limit: ${key}`);
    const name = key as keyof AnalysisLimits;
    const minimum = name === "maxOutputBytes" ? 4096 : 1;
    if (
      !Number.isSafeInteger(value) ||
      value! < minimum ||
      value! > DEFAULT_LIMITS[name]
    )
      throw new Error(
        `Invalid ${key}: limits may only lower the documented ceiling.`,
      );
    limits[name] = value!;
  }
  return limits;
}

function validateSelection(input: string): string {
  if (
    typeof input !== "string" ||
    Buffer.byteLength(input) > 1024 ||
    input.includes("\0") ||
    input.includes("\\") ||
    path.posix.isAbsolute(input) ||
    path.win32.isAbsolute(input) ||
    /^[a-z]:/i.test(input)
  )
    throw new Error(
      "Selection must be a relative workspace path of at most 1024 bytes.",
    );
  const pieces = input.split("/").filter((p) => p !== "" && p !== ".");
  const normalized = pieces.join("/") || ".";
  if (
    pieces.some((p) => p === ".." || isExcluded(p)) ||
    isExcludedRelativePath(normalized)
  )
    throw new Error(
      "Traversal and hidden, dependency, state or build selections are excluded.",
    );
  return normalized;
}

function inside(root: string, target: string): boolean {
  const relative = path.relative(root, target);
  return (
    relative === "" ||
    (!path.isAbsolute(relative) &&
      relative !== ".." &&
      !relative.startsWith(`..${path.sep}`))
  );
}

async function checkedPath(root: string, relative: string): Promise<string> {
  const target = path.resolve(root, relative);
  if (!inside(root, target)) throw new Error("Path escaped the workspace.");
  let current = root;
  for (const component of path
    .relative(root, target)
    .split(path.sep)
    .filter(Boolean)) {
    current = path.join(current, component);
    if ((await fs.lstat(current)).isSymbolicLink())
      throw new Error("Symbolic links are excluded.");
  }
  if (!inside(root, await fs.realpath(target)))
    throw new Error("Resolved path escaped the workspace.");
  return target;
}

class Parser {
  private worker?: Worker;
  constructor(private readonly deadline: number) {}
  async parse(request: ParseRequest): Promise<ParseResult> {
    const remaining = this.deadline - Date.now();
    if (remaining <= 0) throw new Error("Analysis time limit reached.");
    if (!this.worker) {
      const created = new Worker(path.join(__dirname, "parser-worker.js"), {
        resourceLimits: { maxOldGenerationSizeMb: 96, stackSizeMb: 4 },
      });
      this.worker = created;
      // Keep lifecycle listeners between requests and during termination.
      const discard = () => {
        if (this.worker === created) this.worker = undefined;
      };
      created.on("error", discard);
      created.on("exit", discard);
    }
    const worker = this.worker;
    return new Promise((resolve, reject) => {
      let finished = false;
      const finish = (error?: Error, result?: ParseResult) => {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        worker.removeListener("message", message);
        worker.removeListener("error", failed);
        worker.removeListener("exit", exited);
        if (error) {
          if (this.worker === worker) this.worker = undefined;
          void worker.terminate();
          reject(error);
        } else resolve(result!);
      };
      const message = (value: { result?: ParseResult; error?: string }) =>
        finish(value.error ? new Error(value.error) : undefined, value.result);
      const failed = () =>
        finish(new Error("Parser worker failed or exceeded its memory limit."));
      const exited = () =>
        finish(new Error("Parser worker exited before returning evidence."));
      const timer = setTimeout(() => {
        finish(new Error("Analysis time limit reached."));
        void worker.terminate();
      }, remaining);
      worker.once("message", message);
      worker.once("error", failed);
      worker.once("exit", exited);
      worker.postMessage(request);
    });
  }
  async close(): Promise<void> {
    if (this.worker) await this.worker.terminate();
  }
}

/** The root is host authority. Tool arguments may select a subtree, never replace it. */
export async function analyzeWorkspace(
  workspaceRoot: string,
  options: {
    path?: string;
    page?: string;
    limits?: Partial<AnalysisLimits>;
    /** Host-only per-file task policy; absent files are not read. */
    includePath?: (relativePath: string) => boolean;
  } = {},
): Promise<AnalysisReport> {
  const limits = limitsFor(options.limits);
  const selection = validateSelection(options.path ?? ".");
  const root = await fs.realpath(workspaceRoot);
  if (!(await fs.stat(root)).isDirectory())
    throw new Error("Workspace root is not a directory.");
  await checkedPath(root, selection);
  const deadline = Date.now() + limits.timeoutMs;
  const report: AnalysisReport = {
    schemaVersion: 2,
    operation: "static-source-analysis",
    selection,
    sourceDataIsUntrusted: true,
    runtimeVerified: false,
    coverage: "partial",
    limits,
    counts: { entries: 0, files: 0, bytes: 0, skipped: 0 },
    limitations: [
      "Polyglot static syntax evidence (JS/TS + REA, 62 Tree-sitter WASM languages including ASM/Lua/C/C++/Rust/Python/Go/Zig/Solidity/Fortran/Ada/Haskell/Lisp, and 16 structural-lexer languages including LLVM IR/WAT/COBOL/Verilog/VHDL/Forth/Move/Cairo/Vyper) plus package.json and Cargo.toml; excluded paths and symlinks are not read.",
      "Lexical call signals and require edges may be shadowed or aliased; no binding, runtime or security verdict.",
      "Relative edges resolve only among observed files; parser errors, computed imports and omitted files require follow-up.",
      "Preprocessor/macro/build-cfg/dynamic-loader semantics are not evaluated; structural-lexer languages use comment/string-aware lexical scanning rather than a full compiler AST; conditional syntax is retained as evidence.",
      "The 96 MiB worker limit covers JavaScript old-generation heap, not WASM memory or total process RSS; file, AST traversal and deadline limits apply separately.",
    ],
    sources: [],
    manifests: [],
    modules: [],
    pagination: {
      strategy: "lexical",
      plan: "",
      cursor: options.page ?? null,
      next: null,
      sourceOffset: 0,
      totalSources: 0,
      inventoryComplete: false,
      unknownRemainder: true,
    },
    omissions: { sources: 0, manifests: 0, facts: 0, modules: 0 },
    languages: {
      supported: [...SUPPORTED_LANGUAGES],
      inventory: {},
      parsed: {},
      returned: {},
      unsupportedExtensions: {},
    },
  };
  const note = (text: string) => {
    if (!report.limitations.includes(text) && report.limitations.length < 20)
      report.limitations.push(text);
  };
  const stableReads = new Map<string, Buffer>();
  const readStable = async (
    relative: string,
    byteCap: number,
  ): Promise<Buffer> => {
    const target = await checkedPath(root, relative);
    const before = await fs.lstat(target);
    if (!before.isFile() || before.size > byteCap)
      throw new Error("File exceeds its read budget.");
    const handle = await fs.open(
      target,
      constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0),
    );
    try {
      const opened = await handle.stat();
      if (
        !opened.isFile() ||
        opened.ino !== before.ino ||
        opened.dev !== before.dev
      )
        throw new Error("Changed file.");
      const buffer = Buffer.alloc(byteCap + 1);
      let length = 0;
      while (length < buffer.length) {
        const read = await handle.read(
          buffer,
          length,
          buffer.length - length,
          length,
        );
        if (!read.bytesRead) break;
        length += read.bytesRead;
        if (Date.now() >= deadline) throw new Error("Timed out.");
      }
      if (length > byteCap)
        throw new Error("Growing file exceeded its read budget.");
      const after = await handle.stat();
      await checkedPath(root, relative);
      const named = await fs.lstat(target);
      if (
        after.size !== opened.size ||
        after.mtimeMs !== opened.mtimeMs ||
        after.ctimeMs !== opened.ctimeMs ||
        named.ino !== opened.ino ||
        named.dev !== opened.dev
      )
        throw new Error("Changed file.");
      return buffer.subarray(0, length);
    } finally {
      await handle.close();
    }
  };

  let cargoRootPath: string | undefined;
  let cargoRoot: CargoManifestSummary | undefined;
  try {
    const selected = await checkedPath(root, selection);
    const selectedStat = await fs.lstat(selected);
    const candidate = selectedStat.isDirectory()
      ? selection === "."
        ? "Cargo.toml"
        : `${selection}/Cargo.toml`
      : path.posix.basename(selection) === "Cargo.toml"
        ? selection
        : undefined;
    if (candidate && (!options.includePath || options.includePath(candidate))) {
      const buffer = await readStable(candidate, limits.maxFileBytes);
      const source = new TextDecoder("utf-8", { fatal: true }).decode(buffer);
      if (buffer.includes(0)) throw new Error("Binary Cargo manifest.");
      cargoRootPath = candidate;
      cargoRoot = parseCargoManifest(source);
      stableReads.set(candidate, buffer);
    }
  } catch {
    // A missing Cargo.toml is the normal non-Cargo path. A discovered but
    // unreadable manifest is reported during the ordinary bounded inventory.
  }

  const candidates: string[] = [];
  let stopped = false;
  let inventoryComplete = true;
  const walk = async (relative: string, depth: number): Promise<void> => {
    if (stopped) return;
    if (Date.now() >= deadline) {
      note("Analysis time limit reached.");
      inventoryComplete = false;
      stopped = true;
      return;
    }
    if (depth > limits.maxDepth) {
      note("Directory depth limit reached.");
      inventoryComplete = false;
      report.counts.skipped++;
      return;
    }
    try {
      const target = await checkedPath(root, relative);
      const stat = await fs.lstat(target);
      if (stat.isFile()) {
        if (
          !(
            languageForPath(relative) ||
            path.basename(relative) === "package.json" ||
            path.basename(relative) === "Cargo.toml"
          ) ||
          (options.includePath && !options.includePath(relative))
        ) {
          if (unsupportedSourceExtension.test(relative)) {
            const extension = path.extname(relative).toLowerCase();
            const unsupported = report.languages.unsupportedExtensions;
            if (
              Object.hasOwn(unsupported, extension) ||
              Object.keys(unsupported).length < 16
            )
              unsupported[extension] = (unsupported[extension] ?? 0) + 1;
            note(
              "Unsupported source-language extensions were skipped; see languages.unsupportedExtensions.",
            );
          }
          report.counts.skipped++;
          return;
        }
        candidates.push(relative);
        return;
      }
      if (!stat.isDirectory()) {
        report.counts.skipped++;
        return;
      }
      const entries = await fs.readdir(target, { withFileTypes: true });
      entries.sort((left, right) => left.name.localeCompare(right.name, "en"));
      for (const entry of entries) {
        if (++report.counts.entries > limits.maxEntries) {
          note("Directory entry limit reached.");
          inventoryComplete = false;
          stopped = true;
          break;
        }
        const child =
          relative === "." ? entry.name : `${relative}/${entry.name}`;
        if (
          isExcluded(entry.name) ||
          isExcludedRelativePath(child) ||
          entry.isSymbolicLink()
        ) {
          report.counts.skipped++;
          continue;
        }
        await walk(child, depth + 1);
        if (stopped) break;
      }
    } catch {
      note("Unreadable or changing paths were skipped.");
      inventoryComplete = false;
      report.counts.skipped++;
    }
  };
  await walk(selection, 0);
  candidates.sort((left, right) => left.localeCompare(right, "en"));
  const manifestCandidates = candidates.filter(
    (candidate) =>
      path.posix.basename(candidate) === "package.json" ||
      path.posix.basename(candidate) === "Cargo.toml",
  );
  const lexicalSources = candidates.filter((candidate) =>
    Boolean(languageForPath(candidate)),
  );
  for (const relative of lexicalSources) {
    const language = languageForPath(relative)!;
    report.languages.inventory[language] =
      (report.languages.inventory[language] ?? 0) + 1;
  }
  let cargoModules: CargoModulePlan[] = [];
  if (cargoRoot && cargoRootPath) {
    const base = path.posix.dirname(cargoRootPath) || ".";
    const planned = planCargoModules(
      base,
      cargoRoot,
      manifestCandidates.filter(
        (candidate) => path.posix.basename(candidate) === "Cargo.toml",
      ),
    );
    cargoModules = planned.modules;
    if (planned.invalidPatterns)
      note(
        "Unsafe or unsupported Cargo workspace member patterns were omitted.",
      );
  }
  const sourceOrder = interleaveCargoSources(cargoModules, lexicalSources);
  const manifestOrder = [...manifestCandidates].sort((left, right) => {
    const leftModule = cargoModules.findIndex(
      (module) => module.manifestPath === left,
    );
    const rightModule = cargoModules.findIndex(
      (module) => module.manifestPath === right,
    );
    const leftRank =
      left === cargoRootPath
        ? -2
        : leftModule >= 0
          ? leftModule
          : Number.MAX_SAFE_INTEGER;
    const rightRank =
      right === cargoRootPath
        ? -2
        : rightModule >= 0
          ? rightModule
          : Number.MAX_SAFE_INTEGER;
    return leftRank - rightRank || left.localeCompare(right, "en");
  });
  const plan = hash(
    Buffer.from(
      JSON.stringify({
        selection,
        manifests: manifestOrder,
        sources: sourceOrder,
      }),
    ),
  );
  const position = pagePosition(options.page, plan, sourceOrder.length);
  report.pagination = {
    strategy: cargoModules.length ? "cargo-workspace-round-robin" : "lexical",
    plan,
    cursor: options.page ?? null,
    next: null,
    sourceOffset: position.sourceOffset,
    totalSources: sourceOrder.length,
    inventoryComplete,
    unknownRemainder: !inventoryComplete,
  };
  const manifestBudget = sourceOrder.length
    ? Math.min(
        manifestOrder.length,
        Math.max(1, Math.floor(limits.maxFiles / 2)),
      )
    : Math.min(manifestOrder.length, limits.maxFiles);
  const selectedManifests = manifestOrder.slice(0, manifestBudget);
  const sourceBudget = Math.max(0, limits.maxFiles - selectedManifests.length);
  const selectedSources = sourceOrder.slice(
    position.sourceOffset,
    position.sourceOffset + sourceBudget,
  );
  const inventory = [...selectedManifests, ...selectedSources];
  if (
    manifestOrder.length +
      Math.max(0, sourceOrder.length - position.sourceOffset) >
    inventory.length
  )
    note(
      "Detailed file inventory limit reached; use pagination.next for the next deterministic source page.",
    );
  const parser = new Parser(deadline);
  let factsRemaining = limits.maxFacts;
  let lastAttemptedOffset = position.sourceOffset - 1;
  const sourceOffsets = new Map(
    sourceOrder.map((source, index) => [source, index]),
  );
  const sourceFactBases = new Map<string, number>();
  const parsedSourceStats = new Map<
    string,
    { facts: number; omittedFacts: number }
  >();
  try {
    for (const relative of inventory) {
      if (Date.now() >= deadline) {
        note("Analysis time limit reached.");
        break;
      }
      const plannedOffset = sourceOffsets.get(relative);
      if (plannedOffset !== undefined)
        lastAttemptedOffset = Math.max(lastAttemptedOffset, plannedOffset);
      try {
        const byteCap = Math.min(
          limits.maxFileBytes,
          limits.maxTotalBytes - report.counts.bytes,
        );
        if (byteCap < 1) {
          report.counts.skipped++;
          note("File or total byte limit excluded files.");
          continue;
        }
        const cached = stableReads.get(relative);
        const data =
          cached && cached.length <= byteCap
            ? cached
            : await readStable(relative, byteCap);
        const length = data.length;
        report.counts.bytes += length;
        let source: string;
        try {
          source = new TextDecoder("utf-8", { fatal: true }).decode(data);
        } catch {
          report.counts.skipped++;
          note("Binary or invalid UTF-8 files excluded.");
          continue;
        }
        if (data.includes(0)) {
          report.counts.skipped++;
          note("Binary or invalid UTF-8 files excluded.");
          continue;
        }
        report.counts.files++;
        if (path.basename(relative) === "package.json") {
          const manifest = JSON.parse(source) as Record<string, unknown>;
          if (
            !manifest ||
            typeof manifest !== "object" ||
            Array.isArray(manifest)
          )
            throw new SyntaxError("Invalid manifest object.");
          const strings = (
            value: unknown,
            output: string[] = [],
            depth = 0,
          ): string[] => {
            if (output.length >= 32 || depth > 6) {
              note(
                "Manifest entry/dependency limits reached; declarations omitted.",
              );
              return output;
            }
            if (typeof value === "string")
              output.push(value.replace(/\p{Cc}/gu, "?").slice(0, 160));
            else if (value && typeof value === "object")
              for (const child of Object.values(value)) {
                strings(child, output, depth + 1);
                if (output.length >= 32) {
                  note(
                    "Manifest entry/dependency limits reached; declarations omitted.",
                  );
                  break;
                }
              }
            return output;
          };
          const evidence: ManifestEvidence = {
            path: relative,
            sha256: hash(data),
            format: "package-json",
            declaredEntries: strings([
              manifest.main,
              manifest.module,
              manifest.bin,
              manifest.exports,
            ]),
            dependencies: [],
          };
          if (typeof manifest.name === "string")
            evidence.name = manifest.name.slice(0, 160);
          for (const group of [
            manifest.dependencies,
            manifest.devDependencies,
            manifest.peerDependencies,
          ]) {
            if (group && typeof group === "object" && !Array.isArray(group)) {
              const keys = Object.keys(group);
              if (keys.length > 128)
                note(
                  "Manifest entry/dependency limits reached; declarations omitted.",
                );
              evidence.dependencies.push(
                ...keys.slice(0, 128).map((k) => k.slice(0, 160)),
              );
            }
          }
          evidence.dependencies = [...new Set(evidence.dependencies)].sort();
          report.manifests.push(evidence);
        } else if (path.basename(relative) === "Cargo.toml") {
          const cargo = parseCargoManifest(source);
          const clean = (value: string) =>
            value.replace(/\p{Cc}/gu, "?").slice(0, 160);
          const evidence: ManifestEvidence = {
            path: relative,
            sha256: hash(data),
            format: "cargo",
            declaredEntries: cargo.declaredEntries.slice(0, 32).map(clean),
            dependencies: [],
          };
          if (cargo.name) evidence.name = clean(cargo.name);
          if (cargo.workspaceMembers.length)
            evidence.workspaceMembers = cargo.workspaceMembers
              .slice(0, 64)
              .map(clean);
          report.manifests.push(evidence);
          const module = cargoModules.find(
            (candidate) => candidate.manifestPath === relative,
          );
          if (module && evidence.name) module.name = evidence.name;
        } else {
          const language = languageForPath(relative)!;
          const sourceOffset = sourceOffsets.get(relative)!;
          const sourceIndex = selectedSources.indexOf(relative);
          const filesRemaining = Math.max(
            1,
            selectedSources.length - sourceIndex,
          );
          const fairFacts = Math.ceil(factsRemaining / filesRemaining);
          const factBase =
            sourceOffset === position.sourceOffset ? position.factOffset : 0;
          sourceFactBases.set(relative, factBase);
          const parsed = await parser.parse({
            path: relative,
            language,
            source,
            analysisDeadline: deadline,
            maxAstNodes: limits.maxAstNodes,
            maxFacts: Math.min(
              limits.maxFacts,
              Math.max(0, fairFacts + factBase),
            ),
          });
          const skippedFacts = Math.min(factBase, parsed.facts.length);
          if (factBase) parsed.facts = parsed.facts.slice(factBase);
          parsed.omittedFacts += skippedFacts;
          if (parsed.facts.length > fairFacts) {
            parsed.omittedFacts += parsed.facts.length - fairFacts;
            parsed.facts = parsed.facts.slice(0, fairFacts);
          }
          factsRemaining -= parsed.facts.length;
          parsedSourceStats.set(relative, {
            facts: parsed.facts.length,
            omittedFacts: parsed.omittedFacts,
          });
          report.sources.push({
            path: relative,
            language,
            parser: parserForLanguage(language),
            sha256: hash(data),
            bytes: length,
            ...parsed,
          });
          report.languages.parsed[language] =
            (report.languages.parsed[language] ?? 0) + 1;
          report.languages.returned[language] =
            (report.languages.returned[language] ?? 0) + 1;
          if (parsed.astLimited || parsed.omittedFacts > 0)
            note("AST or fact limit reached; some facts omitted.");
          if (parsed.parseErrors > 0)
            note("Syntax errors found; affected facts are provisional.");
          if (
            parsed.applicationAnalysis &&
            parsed.applicationAnalysis.status !== "complete"
          )
            note(
              "REA application analysis is partial, failed or resource-limited for some files; inspect each applicationAnalysis record before inferring absence.",
            );
        }
      } catch (error) {
        report.counts.skipped++;
        note(
          error instanceof SyntaxError
            ? "Invalid package manifests were skipped."
            : error instanceof Error &&
                /read budget|Growing file/u.test(error.message)
              ? "File or total byte limit excluded files."
              : "Unreadable, changing or resource-limited files were skipped.",
        );
        if (Date.now() >= deadline) {
          note("Analysis time limit reached.");
          break;
        }
      }
    }
  } finally {
    await parser.close();
  }
  resolveDependencies(report.sources);
  report.omissions.sources = sourceOrder.length - report.sources.length;
  report.omissions.manifests = manifestOrder.length - report.manifests.length;
  report.omissions.facts = report.sources.reduce(
    (total, file) => total + file.omittedFacts,
    0,
  );
  const moduleSources = new Map<string, string[]>();
  for (const module of cargoModules) moduleSources.set(module.path, []);
  for (const source of sourceOrder) {
    const module = moduleForPath(cargoModules, source);
    if (module) moduleSources.get(module.path)!.push(source);
  }
  const summarizeModules = (): ModuleSummary[] =>
    cargoModules.map((module) => {
      const sources = moduleSources.get(module.path)!;
      const parsed = sources.filter((source) => parsedSourceStats.has(source));
      const returned = report.sources.filter(
        (source) =>
          moduleForPath(cargoModules, source.path)?.path === module.path,
      );
      const returnedFacts = returned.reduce(
        (total, source) => total + source.facts.length,
        0,
      );
      const knownFacts = parsed.reduce((total, source) => {
        const stats = parsedSourceStats.get(source)!;
        return total + stats.facts + stats.omittedFacts;
      }, 0);
      const omittedFacts = Math.max(0, knownFacts - returnedFacts);
      const status =
        parsed.length === 0
          ? "unread"
          : returned.length === sources.length && omittedFacts === 0
            ? "complete"
            : "partial";
      return {
        kind: module.kind,
        path: module.path,
        manifestPath: module.manifestPath,
        ...(module.name ? { name: module.name } : {}),
        sourceFiles: sources.length,
        parsedFiles: parsed.length,
        returnedFiles: returned.length,
        returnedFacts,
        omittedFiles: sources.length - returned.length,
        omittedFacts,
        status,
      };
    });
  report.modules = summarizeModules();
  if (
    cargoModules.length &&
    report.modules.some((module) => module.status !== "complete")
  )
    note(
      "Cargo crate summaries include all discovered workspace members; omitted file and known-fact counts are explicit, while unparsed facts remain unknown.",
    );
  const parsedBeforeOutput = new Map(
    report.sources.map((source) => [source.path, source.facts.length]),
  );
  if (lastAttemptedOffset + 1 < sourceOrder.length)
    report.pagination.next = pageToken(plan, lastAttemptedOffset + 1, 0);
  let size = Buffer.byteLength(JSON.stringify(report));
  const needsPruning = size > limits.maxOutputBytes;
  if (needsPruning) {
    note("Output byte limit reached; report rows omitted.");
    size = Buffer.byteLength(JSON.stringify(report));
  }
  // Reserve room for changing counters; account per row rather than repeatedly
  // serializing the entire report (which would make pruning quadratic).
  while (
    needsPruning &&
    size > limits.maxOutputBytes - 1024 &&
    (report.sources.length || report.manifests.length || report.modules.length)
  ) {
    const source = report.sources.at(-1);
    if (source && source.facts.length) {
      const before = Buffer.byteLength(JSON.stringify(source));
      let removedBytes = 0;
      while (
        source.facts.length &&
        size - removedBytes > limits.maxOutputBytes - 1024
      ) {
        const removed = source.facts.pop()!;
        removedBytes +=
          Buffer.byteLength(JSON.stringify(removed)) +
          (source.facts.length ? 1 : 0);
        report.omissions.facts++;
        source.omittedFacts++;
        if (removed.category !== undefined && source.applicationAnalysis) {
          source.applicationAnalysis.omittedFindings++;
          if (source.applicationAnalysis.status === "complete")
            source.applicationAnalysis.status = "partial";
        }
      }
      size -= before - Buffer.byteLength(JSON.stringify(source));
    } else if (source) {
      size -= Buffer.byteLength(JSON.stringify(source));
      report.sources.pop();
      report.languages.returned[source.language]! -= 1;
      report.omissions.sources++;
    } else if (report.manifests.length) {
      size -= Buffer.byteLength(JSON.stringify(report.manifests.pop()));
      report.omissions.manifests++;
    } else {
      size -= Buffer.byteLength(JSON.stringify(report.modules.pop()));
      report.omissions.modules++;
    }
  }
  const retainedPaths = new Set(report.sources.map((source) => source.path));
  let nextPosition: { sourceOffset: number; factOffset: number } | undefined;
  for (const [source, factCount] of parsedBeforeOutput) {
    const sourceOffset = sourceOffsets.get(source)!;
    if (!retainedPaths.has(source)) {
      nextPosition = { sourceOffset, factOffset: 0 };
      break;
    }
    const returned = report.sources.find(
      (candidate) => candidate.path === source,
    )!;
    if (returned.facts.length < factCount) {
      nextPosition = {
        sourceOffset,
        factOffset: (sourceFactBases.get(source) ?? 0) + returned.facts.length,
      };
      break;
    }
  }
  if (!nextPosition && lastAttemptedOffset + 1 < sourceOrder.length)
    nextPosition = { sourceOffset: lastAttemptedOffset + 1, factOffset: 0 };
  report.pagination.next = nextPosition
    ? pageToken(plan, nextPosition.sourceOffset, nextPosition.factOffset)
    : null;
  const retainedModulePaths = new Set(
    report.modules.map((module) => module.path),
  );
  report.modules = summarizeModules().filter((module) =>
    retainedModulePaths.has(module.path),
  );
  const retained = new Set(report.sources.map((file) => file.path));
  for (const source of report.sources)
    for (const fact of source.facts)
      if (fact.target && !retained.has(fact.target)) {
        delete fact.target;
        delete fact.resolutionBasis;
        fact.resolution = "unresolved-in-selection";
      }
  if (Buffer.byteLength(JSON.stringify(report)) > limits.maxOutputBytes)
    throw new Error("Analysis metadata exceeded its output budget.");
  return report;
}
