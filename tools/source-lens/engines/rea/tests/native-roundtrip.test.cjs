const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const repository = path.resolve(__dirname, "../../../../..");
const launcher = path.join(repository, "scripts/source-lens.sh");
const fixture = path.join(__dirname, "fixtures/lens_probe.c");
const hash = bytes => createHash("sha256").update(bytes).digest("hex");

function run(command, args, timeout = 30000) {
  const result = spawnSync(command, args, {
    encoding: "utf8", timeout, maxBuffer: 8 * 1024 * 1024,
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return result.stdout;
}

test("a known Windows DLL function decompiles and behaves correctly rebuilt on Linux", { timeout: 180000 }, (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "source lens native fixture "));
  try {
    const binary = path.join(root, "lens_probe.dll");
    run("x86_64-w64-mingw32-gcc", ["-O0", "-shared", "-nostdlib",
      "-Wl,--entry,0", "-Wl,--export-all-symbols", "-o", binary, fixture]);
    const raw = run(launcher, ["rea", "decompile", binary, "--procedure", "lens_probe",
      "--provider", "ghidra", "--format", "json"], 150000);
    const evidence = JSON.parse(raw);
    assert.equal(evidence.operation, "procedure_pseudo_code");
    assert.equal(evidence.provider.id, "ghidra");
    assert.equal(evidence.provider.version, "12.2");
    const code = evidence.normalized_result;
    // This owned arithmetic fixture is the only recovered code executed here.
    // Reject extra constructs before compiling any decompiler-produced text.
    const plain = code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s/g, "");
    assert.equal(plain, "intlens_probe(intparam_1){returnparam_1*3+7;}");
    const recovered = path.join(root, "recovered.c");
    const executable = path.join(root, "recovered");
    const harness = `\n#include <stdio.h>\nint main(void) {\n  const int inputs[] = {-7, -1, 0, 5, 12};\n  for (int i = 0; i < 5; ++i) printf("%d %d\\n", inputs[i], lens_probe(inputs[i]));\n  return 0;\n}\n`;
    fs.writeFileSync(recovered, code + harness);
    run("gcc", ["-Wall", "-Wextra", "-Werror", "-o", executable, recovered]);
    const output = run(executable, []);
    const pairs = output.trim().split("\n").map(line => line.split(" ").map(Number));
    assert.deepEqual(pairs, [[-7, -14], [-1, 4], [0, 7], [5, 22], [12, 43]]);
    const proof = {
      operation: "owned_windows_dll_to_linux_function_roundtrip",
      source_sha256: hash(fs.readFileSync(fixture)),
      binary_sha256: hash(fs.readFileSync(binary)),
      decompiler_evidence_sha256: hash(raw),
      decompiler_evidence: evidence,
      recovered_source_sha256: hash(fs.readFileSync(recovered)),
      input_output_pairs: pairs,
      windows_binary_executed: false,
      limitation: "One owned arithmetic function only; no whole-application port or general semantic equivalence claim.",
    };
    if (process.env.SOURCE_LENS_NATIVE_PROOF) {
      fs.writeFileSync(process.env.SOURCE_LENS_NATIVE_PROOF, JSON.stringify(proof, null, 2) + "\n", { flag: "wx" });
    }
    t.diagnostic("Ghidra12.2; Windows DLL read as data; recovered Linux function matched 5 input/output pairs.");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
