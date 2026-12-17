import { build } from "esbuild";
import { readFile, rename, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const output = resolve(root, "ui/vendor/gitdiagram/source-map-viewer.js");
const legalOutput = `${output}.LEGAL.txt`;
const checkOnly = process.argv.includes("--check");

const result = await build({
  absWorkingDir: root,
  entryPoints: ["ui/source-map-viewer.js"],
  outfile: "ui/vendor/gitdiagram/source-map-viewer.js",
  bundle: true,
  minify: true,
  format: "iife",
  globalName: "AnisGuardGitDiagramViewBundle",
  platform: "browser",
  target: "es2022",
  legalComments: "external",
  write: false,
  plugins: [
    {
      name: "gitdiagram-source-alias",
      setup(buildApi) {
        buildApi.onResolve(
          { filter: /^~[/]components[/]mermaid-diagram-helpers$/ },
          () => ({
            path: resolve(
              root,
              "ui/vendor/gitdiagram/mermaid-diagram-helpers.ts",
            ),
          }),
        );
      },
    },
  ],
});

const outputs = new Map(
  result.outputFiles.map((file) => [resolve(root, file.path), file.contents]),
);
if (!outputs.has(output) || !outputs.has(legalOutput)) {
  throw new Error("The viewer bundle or its license sidecar was not emitted.");
}

if (checkOnly) {
  for (const path of [output, legalOutput]) {
    let current;
    try {
      current = await readFile(path);
    } catch {
      throw new Error(`Missing generated viewer file: ${path}`);
    }
    if (!current.equals(outputs.get(path)))
      throw new Error(`Generated viewer is stale: ${path}`);
  }
  process.stdout.write(
    "Source Map viewer bundle and license sidecar are current.\n",
  );
} else {
  for (const [path, bytes] of outputs) {
    const temporary = `${path}.tmp`;
    await writeFile(temporary, bytes, { mode: 0o644 });
    await rename(temporary, path);
  }
  process.stdout.write(
    `Built Source Map viewer (${outputs.get(output).byteLength} bytes).\n`,
  );
}
