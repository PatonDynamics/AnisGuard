#!/usr/bin/env node
import { analyzeWorkspace, AnalysisLimits } from "./index";

async function main(): Promise<void> {
  const args = process.argv.slice(2);
  let workspace: string | undefined;
  let selection = ".";
  let page: string | undefined;
  const limits: Partial<AnalysisLimits> = {};
  for (let index = 0; index < args.length; index += 2) {
    const value = args[index + 1];
    if (value === undefined)
      throw new Error(
        "Expected --workspace ROOT [--path RELATIVE] [--page CURSOR] [--maxFiles N ...].",
      );
    if (args[index] === "--workspace") workspace = value;
    else if (args[index] === "--path") selection = value;
    else if (args[index] === "--page") page = value;
    else if (args[index].startsWith("--"))
      limits[args[index].slice(2) as keyof AnalysisLimits] = Number(value);
    else throw new Error("Unknown CLI argument.");
  }
  if (!workspace)
    throw new Error(
      "--workspace ROOT is required; no implicit outside-repository root.",
    );
  process.stdout.write(
    JSON.stringify(
      await analyzeWorkspace(workspace, { path: selection, page, limits }),
    ) + "\n",
  );
}
void main().catch((error) => {
  console.error(error instanceof Error ? error.message : "Analysis failed.");
  process.exitCode = 1;
});
