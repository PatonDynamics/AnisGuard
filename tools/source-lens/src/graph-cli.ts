#!/usr/bin/env node
import { buildSourceGraph, GRAPH_LIMITS } from "./graph";
import type { GraphLimits } from "./graph-types";

async function main() {
  let workspace: string | undefined, selection: string | undefined;
  const limits: Partial<GraphLimits> = {};
  const args = process.argv.slice(2);
  for (let index = 0; index < args.length; index++) {
    const flag = args[index];
    if (flag === "--help") {
      process.stdout.write(
        "Usage: graph-cli --workspace /absolute/workspace [--path relative] [--maxFiles N ...]\n",
      );
      return;
    }
    const value = args[++index];
    if (!value) throw new Error(`Missing value for ${flag}`);
    if (flag === "--workspace") workspace = value;
    else if (flag === "--path") selection = value;
    else if (
      flag.startsWith("--") &&
      Object.hasOwn(GRAPH_LIMITS, flag.slice(2))
    )
      limits[flag.slice(2) as keyof GraphLimits] = Number(value);
    else throw new Error(`Unknown option ${flag}`);
  }
  if (!workspace) throw new Error("--workspace is required.");
  process.stdout.write(
    JSON.stringify(
      await buildSourceGraph(workspace, { path: selection, limits }),
    ) + "\n",
  );
}
main().catch((error) => {
  process.stderr.write(
    `Source Lens graph: ${error instanceof Error ? error.message : String(error)}\n`,
  );
  process.exitCode = 1;
});
