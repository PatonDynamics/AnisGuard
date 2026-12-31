import { expect, test as base } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";

export const FORKED_SERVER_SPAWN =
  process.platform === "win32" ? {} : { detached: true };

function isProcessGroupAlive(pid) {
  try {
    process.kill(-pid, 0);
    return true;
  } catch (error) {
    return error?.code === "EPERM";
  }
}

function signalProcessGroup(child, signal) {
  if (!child?.pid) return;
  const posix = process.platform !== "win32";
  try {
    if (posix) process.kill(-child.pid, signal);
    else child.kill(signal);
  } catch (error) {
    if (error?.code !== "ESRCH") {
      try {
        child.kill(signal);
      } catch {
        /* child already exited */
      }
    }
  }
}

export async function stopForkedServer(child, { page } = {}) {
  if (page && typeof page.close === "function" && !page.isClosed()) {
    await page.close().catch(() => {});
  }
  if (!child?.pid) return;
  if (child.exitCode === null && child.signalCode === null) {
    const exited = once(child, "exit");
    signalProcessGroup(child, "SIGTERM");
    let timer;
    const deadline = new Promise((resolve) => {
      timer = setTimeout(() => resolve("timeout"), 3000);
      timer.unref?.();
    });
    const outcome = await Promise.race([exited, deadline]);
    clearTimeout(timer);
    if (outcome === "timeout") {
      signalProcessGroup(child, "SIGKILL");
      await exited;
    }
  }
  if (process.platform !== "win32" && isProcessGroupAlive(child.pid)) {
    signalProcessGroup(child, "SIGTERM");
    const termUntil = Date.now() + 2000;
    while (isProcessGroupAlive(child.pid) && Date.now() < termUntil) {
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
    if (isProcessGroupAlive(child.pid)) {
      signalProcessGroup(child, "SIGKILL");
      const killUntil = Date.now() + 3000;
      while (isProcessGroupAlive(child.pid) && Date.now() < killUntil) {
        await new Promise((resolve) => setTimeout(resolve, 25));
      }
    }
  }
}

export function removeTempDir(dir) {
  fs.rmSync(dir, {
    recursive: true,
    force: true,
    maxRetries: 10,
    retryDelay: 200,
  });
}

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
      ...FORKED_SERVER_SPAWN,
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
      await stopForkedServer(child);
      removeTempDir(root);
    }
  },
});

export { expect };
