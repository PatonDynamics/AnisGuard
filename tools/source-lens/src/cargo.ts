import * as path from "node:path";

export interface CargoManifestSummary {
  hasPackage: boolean;
  name?: string;
  workspaceMembers: string[];
  workspaceExcludes: string[];
  declaredEntries: string[];
}

export interface CargoModulePlan {
  kind: "cargo-crate";
  path: string;
  manifestPath: string;
  name?: string;
}

const stringPattern = /"(?:\\.|[^"\\])*"|'[^']*'/gu;

function withoutComment(line: string): string {
  let quote: '"' | "'" | undefined;
  let escaped = false;
  for (let index = 0; index < line.length; index++) {
    const character = line[index];
    if (quote === '"' && escaped) {
      escaped = false;
      continue;
    }
    if (quote === '"' && character === "\\") {
      escaped = true;
      continue;
    }
    if (quote) {
      if (character === quote) quote = undefined;
      continue;
    }
    if (character === '"' || character === "'") quote = character;
    else if (character === "#") return line.slice(0, index);
  }
  return line;
}

function quotedStrings(value: string): string[] {
  const output: string[] = [];
  for (const match of value.matchAll(stringPattern)) {
    const literal = match[0];
    try {
      output.push(
        literal.startsWith('"') ? JSON.parse(literal) : literal.slice(1, -1),
      );
    } catch {
      // An invalid TOML string makes this declaration unusable, not executable.
    }
  }
  return output;
}

function assignmentValue(
  lines: string[],
  start: number,
): { value: string; end: number } {
  let value = withoutComment(lines[start]).split(/=(.*)/su, 2)[1] ?? "";
  let square = 0;
  let quote: '"' | "'" | undefined;
  let escaped = false;
  const balance = (text: string) => {
    for (const character of text) {
      if (quote === '"' && escaped) {
        escaped = false;
        continue;
      }
      if (quote === '"' && character === "\\") {
        escaped = true;
        continue;
      }
      if (quote) {
        if (character === quote) quote = undefined;
      } else if (character === '"' || character === "'") quote = character;
      else if (character === "[") square++;
      else if (character === "]") square--;
    }
  };
  balance(value);
  let end = start;
  while (square > 0 && ++end < lines.length) {
    const next = withoutComment(lines[end]);
    value += `\n${next}`;
    balance(next);
  }
  return { value, end };
}

/** Parse only the bounded Cargo fields used to plan source coverage. */
export function parseCargoManifest(source: string): CargoManifestSummary {
  const summary: CargoManifestSummary = {
    hasPackage: false,
    workspaceMembers: [],
    workspaceExcludes: [],
    declaredEntries: [],
  };
  const lines = source.split(/\r?\n/u);
  let section = "";
  for (let index = 0; index < lines.length; index++) {
    const line = withoutComment(lines[index]).trim();
    const table = line.match(/^\[\[?\s*([^\]]+?)\s*\]\]?$/u);
    if (table) {
      section = table[1].trim().toLowerCase();
      if (section === "package") summary.hasPackage = true;
      continue;
    }
    const assignment = line.match(/^([A-Za-z0-9_-]+)\s*=/u);
    if (!assignment) continue;
    const { value, end } = assignmentValue(lines, index);
    index = end;
    const key = assignment[1].toLowerCase();
    const strings = quotedStrings(value);
    if (section === "package" && key === "name" && strings[0])
      summary.name = strings[0].slice(0, 160);
    else if (section === "workspace" && key === "members")
      summary.workspaceMembers.push(...strings);
    else if (section === "workspace" && key === "exclude")
      summary.workspaceExcludes.push(...strings);
    else if (
      (section === "lib" || section === "bin") &&
      key === "path" &&
      strings[0]
    )
      summary.declaredEntries.push(strings[0]);
  }
  return summary;
}

function safeCargoPattern(value: string): string | undefined {
  if (
    !value ||
    value.includes("\0") ||
    value.includes("\\") ||
    path.posix.isAbsolute(value) ||
    path.win32.isAbsolute(value)
  )
    return undefined;
  const pieces = value.split("/").filter((piece) => piece && piece !== ".");
  if (pieces.some((piece) => piece === ".." || piece.startsWith(".")))
    return undefined;
  return pieces.join("/") || ".";
}

function matchGlobLinear(pattern: string, candidate: string): boolean {
  if (pattern.length > 256 || candidate.length > 1024) return false;
  let pi = 0;
  let ci = 0;
  let starPi = -1;
  let starCi = -1;
  let starDouble = false;
  while (ci < candidate.length) {
    if (pi < pattern.length && pattern[pi] === "*") {
      const isDouble = pattern[pi + 1] === "*";
      while (pi < pattern.length && pattern[pi] === "*") pi++;
      starPi = pi;
      starCi = ci;
      starDouble = isDouble;
    } else if (
      pi < pattern.length &&
      ((pattern[pi] === "?" && candidate[ci] !== "/") ||
        pattern[pi] === candidate[ci])
    ) {
      pi++;
      ci++;
    } else if (starPi !== -1) {
      if (!starDouble && candidate[starCi] === "/") return false;
      starCi++;
      ci = starCi;
      pi = starPi;
    } else {
      return false;
    }
  }
  while (pi < pattern.length && pattern[pi] === "*") pi++;
  return pi === pattern.length;
}

function matches(patterns: string[], candidate: string): boolean {
  return patterns.some((pattern) => matchGlobLinear(pattern, candidate));
}

export function planCargoModules(
  workspaceBase: string,
  root: CargoManifestSummary,
  cargoManifestPaths: string[],
): { modules: CargoModulePlan[]; invalidPatterns: number } {
  const memberPatterns = root.workspaceMembers.map(safeCargoPattern);
  const excludePatterns = root.workspaceExcludes.map(safeCargoPattern);
  const invalidPatterns =
    memberPatterns.filter((value) => !value).length +
    excludePatterns.filter((value) => !value).length;
  const members = memberPatterns.filter((value): value is string =>
    Boolean(value),
  );
  const excludes = excludePatterns.filter((value): value is string =>
    Boolean(value),
  );
  const prefix = workspaceBase === "." ? "" : `${workspaceBase}/`;
  const modules = new Map<string, CargoModulePlan>();
  if (root.hasPackage) {
    modules.set(workspaceBase, {
      kind: "cargo-crate",
      path: workspaceBase,
      manifestPath:
        workspaceBase === "." ? "Cargo.toml" : `${workspaceBase}/Cargo.toml`,
      name: root.name,
    });
  }
  for (const manifestPath of cargoManifestPaths) {
    if (
      !manifestPath.startsWith(prefix) ||
      manifestPath === `${prefix}Cargo.toml`
    )
      continue;
    const directory = path.posix.dirname(manifestPath);
    const relative = directory.slice(prefix.length) || ".";
    if (
      members.length &&
      matches(members, relative) &&
      !matches(excludes, relative)
    )
      modules.set(directory, {
        kind: "cargo-crate",
        path: directory,
        manifestPath,
      });
  }
  // Exact members remain visible even when their manifest was unreadable or the
  // traversal allowance ended before reaching them.
  for (const member of members) {
    if (/[*?]/u.test(member) || matches(excludes, member)) continue;
    const directory =
      workspaceBase === "." ? member : `${workspaceBase}/${member}`;
    modules.set(directory, {
      kind: "cargo-crate",
      path: directory,
      manifestPath: `${directory}/Cargo.toml`,
    });
  }
  return {
    modules: [...modules.values()].sort((left, right) =>
      left.path.localeCompare(right.path, "en"),
    ),
    invalidPatterns,
  };
}

export function moduleForPath(
  modules: CargoModulePlan[],
  sourcePath: string,
): CargoModulePlan | undefined {
  return modules
    .filter(
      (module) =>
        module.path === "." ||
        sourcePath === module.path ||
        sourcePath.startsWith(`${module.path}/`),
    )
    .sort((left, right) => right.path.length - left.path.length)[0];
}

export function interleaveCargoSources(
  modules: CargoModulePlan[],
  sources: string[],
): string[] {
  if (!modules.length)
    return [...sources].sort((left, right) => left.localeCompare(right, "en"));
  const buckets = new Map(
    modules.map((module) => [module.path, [] as string[]]),
  );
  const other: string[] = [];
  for (const source of sources) {
    const module = moduleForPath(modules, source);
    (module ? buckets.get(module.path)! : other).push(source);
  }
  for (const bucket of buckets.values())
    bucket.sort((left, right) => left.localeCompare(right, "en"));
  other.sort((left, right) => left.localeCompare(right, "en"));
  const ordered: string[] = [];
  for (let round = 0; ; round++) {
    let added = false;
    for (const module of modules) {
      const source = buckets.get(module.path)![round];
      if (source !== undefined) {
        ordered.push(source);
        added = true;
      }
    }
    if (!added) break;
  }
  return ordered.concat(other);
}
