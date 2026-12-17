import { expect, test as base } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";

const serverCode = `
import server
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), server.ShieldProHandler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

export const test = base.extend({
  backend: async ({ browserName }, use) => {
    const root = fs.mkdtempSync(
      path.join(os.tmpdir(), `anisguard-context-${browserName}-`),
    );
    const state = path.join(root, "state");
    fs.mkdirSync(state);
    const configPath = path.join(state, "config.json");
    fs.writeFileSync(
      configPath,
      JSON.stringify({
        "slider-context": "0",
        workflow: { depth: 70 },
        owner_custom: "preserve",
      }),
    );
    const localPython = path.join(
      process.cwd(),
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
    );
    const python =
      process.env.PYTHON ||
      (fs.existsSync(localPython)
        ? localPython
        : process.platform === "win32"
          ? "python"
          : "python3");
    const child = spawn(python, ["-c", serverCode], {
      cwd: process.cwd(),
      env: {
        ...process.env,
        PYTHONDONTWRITEBYTECODE: "1",
        ANISGUARD_USER_HOME: root,
        ANISGUARD_STATE_DIR: state,
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stderr = "";
    child.stderr.on("data", (data) => {
      stderr += data.toString();
    });
    const lines = readline.createInterface({ input: child.stdout });
    try {
      const port = await new Promise((resolve, reject) => {
        const timeout = setTimeout(
          () => reject(new Error(`Backend timeout: ${stderr}`)),
          10000,
        );
        lines.on("line", (line) => {
          if (line.startsWith("READY ")) {
            clearTimeout(timeout);
            resolve(Number(line.slice(6)));
          }
        });
        child.once("error", (error) => {
          clearTimeout(timeout);
          reject(error);
        });
        child.once("exit", () => {
          clearTimeout(timeout);
          reject(new Error(stderr));
        });
      });
      await use({ url: `http://127.0.0.1:${port}/`, configPath, root });
    } finally {
      lines.close();
      if (child.exitCode === null && child.signalCode === null) {
        const exited = once(child, "exit");
        child.kill("SIGTERM");
        await exited;
      }
      fs.rmSync(root, { recursive: true, force: true });
    }
  },
});

export { expect };
