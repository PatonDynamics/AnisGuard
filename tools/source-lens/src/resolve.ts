import * as path from "node:path";
import { SourceEvidence, SourceFact, SourceLanguage } from "./types";

const C_INCLUDE_LANGUAGES = new Set<SourceLanguage>([
  "cpp",
  "c",
  "cuda",
  "objc",
  "glsl",
  "gdshader",
]);

const RELATIVE_FILE_IMPORT_LANGUAGES = new Set<SourceLanguage>([
  "zig",
  "solidity",
  "bash",
  "php",
  "vim",
  "make",
  "just",
  "proto",
  "julia",
  "r",
  "latex",
  "typst",
  "verilog",
  "forth",
  "racket",
  "erlang",
  "cmake",
]);

/** Observed file relationships are clues, never compiler or runtime bindings. */
export function resolveDependencies(sources: SourceEvidence[]): void {
  const observed = new Set(sources.map((source) => source.path));
  const rustRoots = [
    ...new Set(
      sources
        .filter(
          (source) =>
            source.language === "rust" &&
            /\/(?:lib|main)\.rs$/.test("/" + source.path),
        )
        .map((source) => path.posix.dirname(source.path)),
    ),
  ];
  const rustRootFor = (filename: string) =>
    rustRoots
      .filter(
        (directory) =>
          directory === "." || filename.startsWith(`${directory}/`),
      )
      .sort((a, b) => b.length - a.length)[0];
  const moduleDeclarations = new Map<string, string[]>();
  for (const source of sources)
    if (source.language === "cpp")
      for (const fact of source.facts)
        if (fact.kind === "declaration" && fact.declarationKind === "module")
          moduleDeclarations.set(fact.name, [
            ...(moduleDeclarations.get(fact.name) ?? []),
            source.path,
          ]);

  const resolve = (
    fact: SourceFact,
    paths: string[],
    basis: SourceFact["resolutionBasis"],
  ) => {
    const candidates = [
      ...new Set(paths.map((p) => path.posix.normalize(p))),
    ].filter((p) => observed.has(p));
    if (candidates.length === 1) {
      fact.target = candidates[0];
      fact.resolution = "observed";
      fact.resolutionBasis = basis;
    } else {
      fact.resolution = "unresolved-in-selection";
      if (candidates.length > 1) fact.candidates = candidates.slice(0, 8);
    }
  };
  const pythonPaths = (stem: string) => [
    `${stem}.py`,
    `${stem}.pyi`,
    `${stem}/__init__.py`,
    `${stem}/__init__.pyi`,
  ];
  const rustPaths = (stem: string) => [`${stem}.rs`, `${stem}/mod.rs`];
  const luaPaths = (stem: string) => [
    `${stem}.lua`,
    `${stem}.luau`,
    `${stem}/init.lua`,
    `${stem}/init.luau`,
  ];
  for (const source of sources) {
    const directory = path.posix.dirname(source.path);
    for (const fact of source.facts) {
      if (fact.kind !== "import") continue;
      delete fact.target;
      delete fact.candidates;
      delete fact.resolutionBasis;
      if (
        fact.labelAltered ||
        (fact.dynamic &&
          source.language !== "javascript" &&
          source.language !== "typescript") ||
        fact.name === "[computed]"
      ) {
        fact.resolution = "unresolved-in-selection";
        continue;
      }
      if (
        (C_INCLUDE_LANGUAGES.has(source.language) ||
          source.language === "rust" ||
          source.language === "asm" ||
          source.language === "lua") &&
        [fact.name, fact.modulePath].some(
          (value) =>
            value &&
            (path.posix.isAbsolute(value) ||
              path.win32.isAbsolute(value) ||
              value.includes("\\")),
        )
      ) {
        fact.resolution = "unresolved-in-selection";
        continue;
      }
      if (C_INCLUDE_LANGUAGES.has(source.language)) {
        if (source.language === "cpp" && fact.dependencyKind === "module") {
          resolve(
            fact,
            moduleDeclarations.get(fact.name) ?? [],
            "observed-module-declaration",
          );
        } else if (fact.includeStyle === "quoted") {
          resolve(
            fact,
            [path.posix.join(directory, fact.name)],
            "observed-include-path",
          );
        } else fact.resolution = "external";
      } else if (source.language === "asm") {
        if (fact.dependencyKind === "include") {
          resolve(
            fact,
            [path.posix.join(directory, fact.name), fact.name],
            "observed-include-path",
          );
        } else {
          fact.resolution = "external";
        }
      } else if (source.language === "lua") {
        if (fact.mechanism === "dofile" || fact.mechanism === "loadfile") {
          resolve(
            fact,
            [path.posix.join(directory, fact.name), fact.name],
            "observed-module-path",
          );
        } else {
          const stem = fact.name.replace(/\./g, "/");
          const candidates = [
            ...luaPaths(stem),
            ...luaPaths(path.posix.join("lua", stem)),
            ...luaPaths(path.posix.join("src", stem)),
            ...luaPaths(path.posix.join(directory, stem)),
          ];
          const found = candidates.some((c) =>
            observed.has(path.posix.normalize(c)),
          );
          if (found) resolve(fact, candidates, "observed-module-path");
          else fact.resolution = "external";
        }
      } else if (source.language === "ruby") {
        if (fact.mechanism === "require_relative") {
          const base = path.posix.join(directory, fact.name);
          resolve(fact, [base, `${base}.rb`], "observed-module-path");
        } else {
          const candidates = [
            `${fact.name}.rb`,
            path.posix.join("lib", `${fact.name}.rb`),
          ];
          if (candidates.some((c) => observed.has(path.posix.normalize(c))))
            resolve(fact, candidates, "observed-module-path");
          else fact.resolution = "external";
        }
      } else if (source.language === "python") {
        const module = fact.name.replace(/\./g, "/");
        let stems: string[];
        if (fact.relativeLevel) {
          let base = directory;
          let outside = false;
          for (let level = 1; level < fact.relativeLevel; level++) {
            if (base === ".") {
              outside = true;
              break;
            }
            base = path.posix.dirname(base);
          }
          if (outside) {
            fact.resolution = "unresolved-in-selection";
            continue;
          }
          stems = [path.posix.join(base, module)];
        } else stems = [module, path.posix.join("src", module)];

        const importedNames = (fact.importedNames ?? []).filter(
          (name) => name && name !== "*",
        );
        const directModuleCandidates = fact.name
          ? stems.flatMap((stem) => [`${stem}.py`, `${stem}.pyi`])
          : [];
        const hasConcreteBaseModule = directModuleCandidates.some((candidate) =>
          observed.has(path.posix.normalize(candidate)),
        );
        const submoduleCandidates = importedNames.length
          ? stems.flatMap((stem) =>
              importedNames.flatMap((name) =>
                pythonPaths(path.posix.join(stem, name.replace(/\./g, "/"))),
              ),
            )
          : [];
        const hasObservedSubmodule = submoduleCandidates.some((candidate) =>
          observed.has(path.posix.normalize(candidate)),
        );

        let candidates: string[];
        if (hasObservedSubmodule && !hasConcreteBaseModule) {
          candidates = submoduleCandidates;
        } else if (!fact.name && importedNames.length) {
          candidates = submoduleCandidates;
        } else {
          candidates = stems.flatMap(pythonPaths);
        }
        const found = candidates.some((candidate) =>
          observed.has(path.posix.normalize(candidate)),
        );
        if (found || fact.relativeLevel)
          resolve(fact, candidates, "observed-module-path");
        else fact.resolution = "external";
      } else if (source.language === "rust") {
        const inlineDirectory = path.posix.join(
          directory,
          ...(fact.inlineModules ?? []),
        );
        if (fact.dependencyKind === "module") {
          const basename = path.posix.basename(source.path, ".rs");
          const owner = ["lib", "main", "mod"].includes(basename)
            ? inlineDirectory
            : path.posix.join(
                directory,
                basename,
                ...(fact.inlineModules ?? []),
              );
          const explicitDirectory = fact.inlineModules?.length
            ? owner
            : directory;
          const candidates = fact.modulePath
            ? [path.posix.join(explicitDirectory, fact.modulePath)]
            : rustPaths(path.posix.join(owner, fact.name));
          resolve(fact, candidates, "observed-module-path");
        } else {
          const parts = fact.name.split("::");
          if (!["crate", "self", "super"].includes(parts[0])) {
            fact.resolution = "external";
            continue;
          }
          let base = inlineDirectory;
          const root = rustRootFor(source.path);
          if (parts[0] === "crate") {
            if (root === undefined) {
              fact.resolution = "unresolved-in-selection";
              continue;
            }
            base = root;
            parts.shift();
          } else {
            const basename = path.posix.basename(source.path, ".rs");
            if (!["lib", "main", "mod"].includes(basename))
              base = path.posix.join(
                directory,
                basename,
                ...(fact.inlineModules ?? []),
              );
            if (parts[0] === "self") parts.shift();
            let outside = false;
            while (parts[0] === "super") {
              if (base === root || base === ".") {
                outside = true;
                break;
              }
              base = path.posix.dirname(base);
              parts.shift();
            }
            if (outside) {
              fact.resolution = "unresolved-in-selection";
              continue;
            }
          }
          // Keep the longest observed module prefix; an imported symbol is not a file.
          let candidates: string[] = [];
          for (let length = parts.length; length > 0; length--) {
            candidates = rustPaths(
              path.posix.join(base, ...parts.slice(0, length)),
            );
            if (candidates.some((candidate) => observed.has(candidate))) break;
          }
          resolve(fact, candidates, "observed-module-path");
        }
      } else if (
        source.language === "javascript" ||
        source.language === "typescript"
      ) {
        if (!fact.name.startsWith(".")) fact.resolution = "external";
        else {
          const base = path.posix.normalize(
            path.posix.join(directory, fact.name),
          );
          const stem = base.replace(/\.[cm]?js$/i, "");
          resolve(
            fact,
            [
              base,
              ...[
                ".ts",
                ".tsx",
                ".js",
                ".jsx",
                ".mts",
                ".cts",
                ".mjs",
                ".cjs",
              ].map((ext) => stem + ext),
              ...[".ts", ".tsx", ".js", ".jsx"].map(
                (ext) => `${base}/index${ext}`,
              ),
            ],
            "observed-module-path",
          );
        }
      } else if (RELATIVE_FILE_IMPORT_LANGUAGES.has(source.language)) {
        if (
          fact.name.startsWith(".") ||
          fact.includeStyle === "quoted" ||
          fact.name.includes("/")
        ) {
          const candidates = [path.posix.join(directory, fact.name), fact.name];
          if (candidates.some((c) => observed.has(path.posix.normalize(c)))) {
            resolve(
              fact,
              candidates,
              fact.dependencyKind === "include"
                ? "observed-include-path"
                : "observed-module-path",
            );
          } else if (fact.name.startsWith(".")) {
            fact.resolution = "unresolved-in-selection";
          } else {
            fact.resolution = "external";
          }
        } else {
          fact.resolution = "external";
        }
      } else {
        fact.resolution = "external";
      }
    }
  }
}
