import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";
import { URL } from "node:url";
import {
  FORKED_SERVER_SPAWN,
  removeTempDir,
  stopForkedServer,
} from "./support/backend.js";

const serverCode = `
import json, sys
from datetime import timedelta
from pathlib import Path
import liaison
import pytest
import server
from tests.test_liaison_host import agenda
from tests.test_liaison_station import _antigravity_objective, _objective
project = Path(sys.argv[1])
repo, env, _ = agenda.__wrapped__(project)
env['timeout_seconds'] = 30
objective = {**_objective(repo, env, behavior='command-approval'), 'review_between_steps': True}
(project / "station-objective.json").write_text(json.dumps(objective))
fixture = pytest.MonkeyPatch()
ag = _antigravity_objective(repo, fixture)
(project / "station-antigravity.json").write_text(json.dumps(ag))
scheduled = {
    **objective,
    "trigger": {
        "kind": "time",
        "at": (liaison._now() + timedelta(minutes=2)).isoformat(sep="|"),
    },
    "expires_at": liaison._time(objective["expires_at"]).isoformat(sep="|"),
}
(project / "station-scheduled.json").write_text(json.dumps(scheduled))
httpd = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
print("READY " + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

test("the station reviews exact prepared work and controls it through the real HTTP backend", async ({
  page,
}) => {
  test.skip(process.platform !== "linux", "Linux station");
  test.setTimeout(120000);
  const folder = fs.mkdtempSync(
    path.join(os.tmpdir(), "anisguard-station-ui-"),
  );
  const project = path.join(folder, "project");
  fs.mkdirSync(project);
  const venv = path.join(process.cwd(), ".venv", "bin", "python");
  const python = process.env.PYTHON || (fs.existsSync(venv) ? venv : "python3");
  const child = spawn(python, ["-c", serverCode, project], {
    cwd: process.cwd(),
    env: {
      ...process.env,
      ANISGUARD_USER_HOME: folder,
      ANISGUARD_STATE_DIR: path.join(folder, "state"),
    },
    ...FORKED_SERVER_SPAWN,
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderr = "";
  let worker;
  child.stderr.on("data", (data) => (stderr += data.toString()));
  const lines = createInterface({ input: child.stdout });
  try {
    const port = await new Promise((resolve, reject) => {
      const deadline = setTimeout(
        () => reject(new Error(`Station backend timed out. ${stderr}`)),
        10000,
      );
      lines.on("line", (line) => {
        if (line.startsWith("READY ")) {
          clearTimeout(deadline);
          resolve(Number(line.slice(6)));
        }
      });
      child.once("error", (error) => {
        clearTimeout(deadline);
        reject(error);
      });
      child.once("exit", () => {
        clearTimeout(deadline);
        reject(new Error(stderr));
      });
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/*", (route) => {
      const local = `http://127.0.0.1:${port}/`;
      return route.request().url().startsWith(local)
        ? route.continue()
        : route.abort();
    });
    await page.goto(
      `http://127.0.0.1:${port}/?dir=${encodeURIComponent(project + "/")}`,
    );
    const launch = page.getByRole("button", { name: "Liaison station" });
    await launch.click();
    const dialog = page.getByRole("dialog", { name: "Liaison station" });
    await expect(dialog.locator("#liaison-station-project")).toHaveText(
      project,
    );
    await expect(dialog).toContainText("No objectives have been authorized.");
    const objectiveFile = dialog.getByLabel("Prepared objective file");
    const previewButton = dialog.getByRole("button", {
      name: "Preview objective",
    });
    const preview = dialog.locator("#liaison-station-preview-details");
    await objectiveFile.setInputFiles(
      path.join(project, "station-scheduled.json"),
    );
    const [scheduledPreview] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().endsWith("/api/liaison-station") &&
          response.request().method() === "POST",
      ),
      previewButton.click(),
    ]);
    expect(scheduledPreview.ok()).toBe(true);
    const { station: normalized } = await scheduledPreview.json();
    const [scheduledTime, expiresAt] = await page.evaluate(
      ({ trigger, expires_at }) =>
        [trigger.at, expires_at].map((value) =>
          new Date(value).toLocaleString(),
        ),
      normalized,
    );
    await expect(preview).toContainText(`Scheduled for ${scheduledTime}`);
    await expect(preview).toContainText(`Expires ${expiresAt}.`);
    await objectiveFile.setInputFiles(
      path.join(project, "station-antigravity.json"),
    );
    await previewButton.click();
    await expect(preview).toContainText("Read Antigravity evidence");
    await expect(preview).toContainText("ag-proof.txt");
    await expect(preview).toContainText("gemini-3.8-flash-low");
    await expect(preview).toContainText("Provider network access allowed");
    await expect(preview).toContainText("Tool execution · denied");
    await page.goto(
      `http://127.0.0.1:${port}/?dir=${encodeURIComponent(project)}`,
    );
    await launch.click();
    await expect(dialog).toContainText("No objectives have been authorized.");
    await dialog
      .getByLabel("Prepared objective file")
      .setInputFiles(path.join(project, "station-objective.json"));
    await previewButton.click();
    await expect(preview).toContainText("Read evidence");
    await expect(preview).toContainText("proof.txt");
    await expect(preview).toContainText("requested-model");
    await expect(preview).toContainText("Reply with a short inert proof");
    await expect(preview).toContainText("Caller reviews the short answer");
    await expect(preview).toContainText(
      "Review each answer before work continues.",
    );
    expect(
      fs.existsSync(
        path.join(project, ".agents/working/liaison-station-v1.json"),
      ),
    ).toBe(false);
    await dialog.getByRole("button", { name: "Authorize these steps" }).click();
    const objective = dialog
      .getByRole("article")
      .filter({ hasText: "Read evidence" });
    await expect(objective).toContainText("armed");
    await objective.getByRole("button", { name: "Pause" }).click();
    await expect(objective).toContainText("paused");
    await objective.getByRole("button", { name: "Resume" }).click();
    await expect(objective).toContainText("armed");
    await expect(dialog.locator("#liaison-station-events")).toContainText(
      "resume",
    );
    await objective.getByLabel("Renew work for").selectOption("900");
    const [renewal] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().endsWith("/api/liaison-station") &&
          response.request().method() === "POST" &&
          response.request().postDataJSON().operation === "renew",
      ),
      objective.getByRole("button", { name: "Renew lease" }).click(),
    ]);
    expect(renewal.ok()).toBe(true);
    const { station: renewed } = await renewal.json();
    const renewedRow = renewed.objectives[0];
    expect(Date.parse(renewedRow.expires_at)).toBeGreaterThan(
      Date.parse(renewedRow.approved_expires_at),
    );
    await expect(dialog.locator("#liaison-station-events")).toContainText(
      "lease renewed",
    );
    await expect(dialog).toContainText("The background worker is offline");
    const prepared = JSON.parse(
      fs.readFileSync(path.join(project, "station-objective.json"), "utf8"),
    );
    worker = spawn(
      python,
      [
        "scripts/liaison_station.py",
        "serve",
        "--repo",
        project,
        "--codex-path",
        prepared.workers[0].prepared.envelope.codex_executable,
      ],
      { cwd: process.cwd(), stdio: "ignore" },
    );
    await objective.getByRole("button", { name: "Wake now" }).click();
    const approval = objective.getByRole("region", {
      name: "Worker approval request",
    });
    await expect(approval).toContainText(`Working directory · ${project}`, {
      timeout: 15000,
    });
    expect(await approval.locator("pre").textContent()).toBe("printf fixture");
    await page.screenshot({
      path: test.info().outputPath("station-pending-approval.png"),
    });
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByRole("button", { name: "Mini companion" }).click();
    const mini = page.locator("#mini-companion-dock");
    const summary = mini.getByRole("region", {
      name: "Liaison Station",
      exact: true,
    });
    await expect(summary).toContainText("Approval needed");
    await expect(
      summary.getByRole("list", { name: "Recent station activity" }),
    ).toBeVisible();
    await expect(summary).not.toContainText("printf fixture");
    await page.screenshot({
      path: test.info().outputPath("mini-pending-approval.png"),
    });
    await summary.getByRole("button", { name: "Review in station" }).click();
    await expect(dialog).toBeVisible();
    await expect(approval.locator("pre")).toHaveText("printf fixture");
    await approval
      .getByRole("button", { name: "Approve this request" })
      .click();
    await expect(objective).toContainText("awaiting review", {
      timeout: 15000,
    });
    expect(
      JSON.parse(
        fs.readFileSync(path.join(project, "approval-response.json"), "utf8"),
      ),
    ).toEqual({
      id: "approval-a",
      result: { decision: "accept" },
    });
    const viewResult = objective.getByRole("button", {
      name: "View result for review",
    });
    const acceptResult = objective.getByRole("button", {
      name: "Accept result",
    });
    await expect(acceptResult).toHaveCount(0);
    const [resultResponse] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().endsWith("/api/liaison-station") &&
          response.request().method() === "POST" &&
          response.request().postDataJSON().operation === "result",
      ),
      viewResult.click(),
    ]);
    const { station: openedResult } = await resultResponse.json();
    await expect(
      objective.locator(".liaison-station-result[aria-live]"),
    ).toHaveText("Station proof");
    await expect(acceptResult).toBeVisible();
    await expect(
      objective.getByRole("button", { name: "Needs more work" }),
    ).toBeVisible();
    const [review] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().endsWith("/api/liaison-station") &&
          response.request().method() === "POST" &&
          response.request().postDataJSON().operation === "review",
      ),
      acceptResult.click(),
    ]);
    expect(review.ok()).toBe(true);
    expect(review.request().postDataJSON()).toEqual({
      operation: "review",
      objective_id: openedResult.objective_id,
      request_id: openedResult.request_id,
      result_sha256: openedResult.result_sha256,
      decision: "accept",
      repo_scope: project,
    });
    await expect(
      objective.locator(".liaison-station-objective-heading span"),
    ).toHaveText("completed");
    await viewResult.click();
    await expect(
      objective.locator(".liaison-station-result[aria-live]"),
    ).toHaveText("Station proof");
    const [dialogueResponse] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().endsWith("/api/liaison-station") &&
          response.request().method() === "POST" &&
          response.request().postDataJSON().operation === "dialogue",
      ),
      objective.getByText("Role-attributed dialogue", { exact: true }).click(),
    ]);
    expect(dialogueResponse.ok()).toBe(true);
    const dialogue = objective.locator("details").filter({
      has: page.getByText("Role-attributed dialogue", { exact: true }),
    });
    await expect(dialogue).toContainText("Antigravity · No worker bound");
    await expect(dialogue).toContainText("Peer Workstation · No worker bound");
    await expect(dialogue).toContainText("Worker answer · codex · Codex");
    await expect(dialogue).toContainText("Station review");
    await expect(dialogue).toContainText("Station proof");
    await objectiveFile.setInputFiles(
      path.join(project, "station-antigravity.json"),
    );
    await previewButton.click();
    await dialog.getByRole("button", { name: "Authorize these steps" }).click();
    await expect(
      dialog
        .getByRole("article")
        .filter({ hasText: "Read Antigravity evidence" }),
    ).toContainText("armed");
    await expect(
      objective.locator(".liaison-station-result[aria-live]"),
    ).toHaveText("Station proof");
    await expect(acceptResult).toHaveCount(0);
    const journal = path.join(
      project,
      ".agents/working/liaison-host-v1/owner.json",
    );
    const originalJournal = fs.readFileSync(journal);
    fs.writeFileSync(journal, "{}\n");
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(objective).toContainText("Codex journal · unavailable");
    await expect(
      objective.getByRole("button", { name: "View result for review" }),
    ).toHaveCount(0);
    fs.writeFileSync(journal, originalJournal);
    execFileSync(
      python,
      [
        "-c",
        "from pathlib import Path; import sys; from tests.test_liaison_host import update; update(Path(sys.argv[1]), 'close_session')",
        project,
      ],
      { cwd: process.cwd() },
    );
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await objective
      .getByRole("button", { name: "View result for review" })
      .click();
    await expect(objective).toContainText(
      "Saved answer. Board reporting requires a current task binding.",
    );
    await expect(
      objective.locator(".liaison-station-result[aria-live]"),
    ).toHaveText("Station proof");

    for (const [width, height] of [
      [1366, 768],
      [1024, 480],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height });
      const body = dialog.locator(".liaison-station-body");
      await body.evaluate((element) => (element.scrollTop = 0));
      const canScroll = await body.evaluate(
        (element) => element.scrollHeight > element.clientHeight,
      );
      if (canScroll) {
        await body.hover();
        await page.mouse.wheel(0, 300);
        await expect
          .poll(() => body.evaluate((element) => element.scrollTop))
          .toBeGreaterThan(0);
        await body.evaluate((element) => (element.scrollTop = 0));
        await body.focus();
        await page.keyboard.press("PageDown");
        await expect
          .poll(() => body.evaluate((element) => element.scrollTop))
          .toBeGreaterThan(0);
      }
      await expect(
        dialog.getByRole("button", { name: "Close", exact: true }),
      ).toBeInViewport();
      await page.screenshot({
        path: test.info().outputPath(`station-${width}.png`),
      });
    }
    await page.keyboard.press("Escape");
    await expect(dialog).not.toBeVisible();
    await expect(launch).toBeFocused();
    expect(errors).toEqual([]);
  } finally {
    lines.close();
    if (worker && worker.exitCode === null) {
      worker.kill();
      await once(worker, "exit");
    }
    await stopForkedServer(child, { page });
    removeTempDir(folder);
  }
});

test("the station shows a partial renewal receipt and an exact file diff", async ({
  page,
}) => {
  const scope = "/fixture";
  const diff =
    "@@ -1 +1 @@\n-inert source evidence\n+<script>fixture</script>\n";
  const approval = {
    request_id: "file-request",
    request_sha256: "a".repeat(64),
    allowed_decisions: ["accept", "decline"],
    details: {
      kind: "file",
      files: [
        { path: "proof.txt", kind: { type: "update", move_path: null }, diff },
      ],
    },
  };
  const objective = {
    objective_id: "file-objective",
    title: "Fixture file review",
    state: "working",
    renewal_receipt: {
      receipt_id: `station-renewal-${"a".repeat(24)}`,
      status: "partial",
      claims: [
        { task_id: "task-a", receipt_id: "receipt-a", status: "applied" },
        { task_id: "task-b", receipt_id: "receipt-b", status: "not-applied" },
      ],
    },
    workers: [{ request_id: approval.request_id, approval }],
  };
  const operations = [];
  await page.exposeFunction("fixtureStationRequest", (repo, payload) => {
    if (payload) {
      operations.push({ ...payload, repo_scope: repo });
      objective.workers = [];
    }
    return { repo_scope: repo, worker_active: true, objectives: [objective] };
  });
  const markup = fs.readFileSync("ui/index.html", "utf8");
  const dialogMarkup = markup.match(
    /<dialog id="liaison-station-dialog"[\s\S]*?<\/dialog>/,
  )[0];
  await page.setContent(
    '<button id="btn-liaison-station">Liaison station</button>' + dialogMarkup,
  );
  await page.addScriptTag({ path: "ui/liaison-station.js" });
  await page.evaluate((selected) => {
    window.AnisGuardLiaisonStation.attach({
      selectedScope: () => selected,
      request: window.fixtureStationRequest,
    });
  }, scope);
  await page.getByRole("button", { name: "Liaison station" }).click();
  const receipt = page.getByRole("region", { name: "Lease renewal receipt" });
  await expect(receipt).toContainText("Lease renewal · partial");
  await expect(
    receipt.getByText(objective.renewal_receipt.receipt_id, { exact: true }),
  ).toBeVisible();
  await receipt.getByText("Claim receipts", { exact: true }).click();
  await expect(receipt.getByText("task-a · applied · receipt-a")).toBeVisible();
  await expect(
    receipt.getByText("task-b · not applied · receipt-b"),
  ).toBeVisible();
  const prompt = page.getByRole("region", { name: "Worker approval request" });
  await expect(prompt).toContainText("update · proof.txt");
  expect(await prompt.locator("pre").textContent()).toBe(diff);
  await expect(prompt.locator("script")).toHaveCount(0);
  await prompt.getByRole("button", { name: "Decline this request" }).click();
  await expect(prompt).toHaveCount(0);
  expect(operations).toEqual([
    {
      operation: "approve",
      objective_id: objective.objective_id,
      request_id: approval.request_id,
      request_sha256: approval.request_sha256,
      decision: "decline",
      repo_scope: scope,
    },
  ]);
});

test("candidate checks remain inspectable and unresolved approval stays explicit", async ({
  page,
}) => {
  const report = {
    schema: "managed_change_validation.v1",
    rule_version: "managed-change-validation/1",
    repo_scope: "/fixture",
    candidate_files: [
      {
        path: "example.py",
        before_sha256: "a".repeat(64),
        candidate_sha256: "b".repeat(64),
      },
    ],
    overall_status: "unknown",
    report_sha256: "c".repeat(64),
    checks: [
      {
        id: "syntax.python:example.py",
        status: "pass",
        evidence: "Proposed bytes compile",
        limitations: [],
      },
      {
        id: "shell.boundary:example.py",
        status: "unknown",
        evidence: "<script>window.badReport = true</script>",
        limitations: ["Data flow is not established"],
      },
    ],
  };
  const objective = {
    objective_id: "candidate-review",
    title: "Review proposed source",
    state: "working",
    workers: [
      {
        request_id: "candidate-request",
        approval: {
          request_id: "candidate-request",
          request_sha256: "d".repeat(64),
          allowed_decisions: ["accept", "decline"],
          validation: report,
          details: {
            kind: "file",
            files: [
              {
                path: "example.py",
                diff: "@@ -1 +1 @@\n-old\n+new\n",
                kind: { type: "update" },
              },
            ],
          },
        },
      },
    ],
  };
  await page.exposeFunction("fixtureCandidateStation", () => ({
    repo_scope: "/fixture",
    worker_active: true,
    objectives: [objective],
  }));
  const markup = fs
    .readFileSync("ui/index.html", "utf8")
    .match(/<dialog id="liaison-station-dialog"[\s\S]*?<\/dialog>/)[0];
  await page.setContent(
    '<button id="btn-liaison-station">Liaison station</button>' + markup,
  );
  await page.addStyleTag({ path: "ui/style.css" });
  await page.addScriptTag({ path: "ui/liaison-station.js" });
  await page.evaluate(() =>
    window.AnisGuardLiaisonStation.attach({
      selectedScope: () => "/fixture",
      request: window.fixtureCandidateStation,
    }),
  );
  await page.getByRole("button", { name: "Liaison station" }).click();
  const prompt = page.getByRole("region", { name: "Worker approval request" });
  await expect(prompt).toContainText("Candidate validation · unknown");
  await expect(prompt).toContainText(
    "Some checks could not establish the result",
  );
  await prompt.getByText("Inspect candidate checks", { exact: true }).click();
  await expect(prompt).toContainText("shell.boundary:example.py");
  await expect(prompt.locator("script")).toHaveCount(0);
  expect(await page.evaluate(() => window.badReport)).toBeUndefined();
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1024, height: 480 },
    { width: 360, height: 640 },
  ]) {
    await page.setViewportSize(viewport);
    const approve = prompt.getByRole("button", {
      name: "Approve this request",
    });
    await approve.scrollIntoViewIfNeeded();
    await expect(approve).toBeInViewport();
    await approve.focus();
    await expect(approve).toBeFocused();
    await page.keyboard.press("PageUp");
    await page.mouse.wheel(0, 200);
  }
});

test("renders structured status header, scannable recorded jobs from board history, and clean empty-state guidance", async ({
  page,
  context,
}) => {
  const ORIGIN = "http://127.0.0.1:47129";
  const SCOPE_POPULATED = "/workspace/populated-board";
  const SCOPE_EMPTY = "/workspace/empty-board";
  const SCOPE_FOREIGN = "/workspace/foreign-board";

  const dialogMarkup = fs
    .readFileSync("ui/index.html", "utf8")
    .match(/<dialog id="liaison-station-dialog"[\s\S]*?<\/dialog>/)[0];
  const shellHtml = `<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="stylesheet" href="/theme-tokens.css"><link rel="stylesheet" href="/style.css"></head><body><button id="btn-liaison-station" type="button">Liaison station</button>${dialogMarkup}<script src="/liaison-station.js"></script></body></html>`;

  await context.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== ORIGIN) return route.abort();
    if (url.pathname === "/") {
      return route.fulfill({ contentType: "text/html", body: shellHtml });
    }
    if (
      url.pathname === "/theme-tokens.css" ||
      url.pathname === "/style.css" ||
      url.pathname === "/liaison-station.js"
    ) {
      return route.fulfill({
        path: path.join(process.cwd(), "ui", url.pathname.slice(1)),
      });
    }
    if (url.pathname === "/api/liaison-station") {
      const dir = url.searchParams.get("dir");
      return route.fulfill({
        json: {
          success: true,
          station: {
            repo_scope: dir,
            worker_active: false,
            revision: 0,
            objectives: [],
            provider_journals: {},
            events: [],
          },
        },
      });
    }
    if (url.pathname === "/api/liaison") {
      const dir = url.searchParams.get("dir");
      if (dir === SCOPE_FOREIGN) {
        return route.fulfill({
          json: {
            success: true,
            inspection: {
              repo_scope: "/wrong/repo",
              counts: { sessions: 9, tasks: 9, evidence: 0, events: 9 },
              tasks: [
                {
                  task_id: "foreign-leak-task",
                  title: "Foreign leak task",
                  client: "codex",
                  status: "completed",
                  created_at: "2026-11-29T10:00:00Z",
                },
              ],
              events: [],
            },
          },
        });
      }
      if (dir === SCOPE_POPULATED) {
        return route.fulfill({
          json: {
            success: true,
            inspection: {
              repo_scope: SCOPE_POPULATED,
              revision: 7,
              counts: { sessions: 2, tasks: 2, evidence: 1, events: 2 },
              tasks: [
                {
                  task_id: "older-needs-work",
                  title: "Audit older hook parser",
                  client: "antigravity",
                  actor: "antigravity-frontend",
                  status: "needs_work",
                  created_at: "2026-11-28T08:00:00Z",
                  effective_claim: "none",
                  result: {
                    actor: "antigravity-worker",
                    reported_at: "2026-11-28T08:15:00Z",
                    summary:
                      "Captured initial edge case <script>window.badJob=true</script>",
                  },
                  review: {
                    reviewed_at: "2026-11-28T08:20:00Z",
                    decision: "needs_work",
                    review_note: "Needs verification on Windows fallback path.",
                  },
                },
                {
                  task_id: "newer-accepted-job",
                  title: "Verify bounded retrieval packet",
                  client: "codex",
                  actor: "codex-backend",
                  status: "accepted",
                  created_at: "2026-11-30T09:00:00Z",
                  effective_claim: "none",
                  result: {
                    actor: "codex-worker",
                    reported_at: "2026-11-30T09:05:00Z",
                    summary: "Verified byte cap and SHA-256 receipt.",
                  },
                  review: {
                    reviewed_at: "2026-11-30T09:10:00Z",
                    decision: "accept",
                    review_note: "All retrieval gates passed.",
                  },
                },
              ],
              events: [
                {
                  sequence: 1,
                  operation: "submit_task",
                  client: "codex",
                  actor: "codex-backend",
                  task_id: "newer-accepted-job",
                  recorded_at: "2026-11-30T09:00:00Z",
                },
              ],
            },
          },
        });
      }
      return route.fulfill({
        json: {
          success: true,
          inspection: {
            repo_scope: dir,
            revision: 0,
            counts: { sessions: 0, tasks: 0, evidence: 0, events: 0 },
            tasks: [],
            events: [],
          },
        },
      });
    }
    if (url.pathname === "/api/liaison/handoffs") {
      return route.fulfill({
        json: {
          success: true,
          repo_scope: url.searchParams.get("dir"),
          board_revision: 0,
          handoffs: [],
          next_before: null,
        },
      });
    }
    return route.fulfill({ status: 404, body: "" });
  });

  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ORIGIN + "/");
  await page.evaluate((initialScope) => {
    window.__TEST_STATION_SCOPE__ = initialScope;
    window.AnisGuardLiaisonStation.attach({
      selectedScope: () => window.__TEST_STATION_SCOPE__,
      async request(scope, body, signal) {
        const res = await window.fetch(
          `/api/liaison-station?dir=${encodeURIComponent(scope)}`,
          { signal },
        );
        const data = await res.json();
        return data.station;
      },
    });
  }, SCOPE_EMPTY);

  await page.getByRole("button", { name: "Liaison station" }).click();
  const dialog = page.getByRole("dialog", { name: "Liaison station" });
  await expect(dialog.locator("[data-station-overview]")).toContainText(
    "Worker idle (offline)",
  );
  await expect(dialog.locator("[data-station-overview]")).toContainText(
    "coordinates side-by-side Codex ↔ Antigravity handoffs",
  );
  await expect(dialog.locator(".liaison-recorded-jobs")).toContainText(
    "0 recorded jobs in this project yet.",
  );
  await expect(dialog.locator(".liaison-recorded-jobs")).toContainText(
    "How recorded jobs appear here:",
  );
  await dialog.getByRole("button", { name: "Close", exact: true }).click();

  await page.evaluate((nextScope) => {
    window.__TEST_STATION_SCOPE__ = nextScope;
  }, SCOPE_POPULATED);
  await page.getByRole("button", { name: "Liaison station" }).click();
  const jobsSection = dialog.locator(".liaison-recorded-jobs");
  await expect(dialog.locator("[data-station-overview]")).toContainText(
    "2 total (2 board)",
  );
  await expect(dialog.locator("[data-station-overview]")).toContainText(
    "2 sessions · Rev 0",
  );
  await expect(jobsSection).toContainText("Verify bounded retrieval packet");
  await expect(jobsSection).toContainText("All retrieval gates passed.");
  await expect(jobsSection).toContainText("Audit older hook parser");
  await expect(jobsSection).toContainText("Antigravity");
  await expect(jobsSection).toContainText("needs work");
  await expect(jobsSection).toContainText(
    "Needs verification on Windows fallback path.",
  );
  const firstJob = jobsSection.locator(".liaison-station-job-card").first();
  await expect(firstJob).toContainText("Verify bounded retrieval packet");
  await expect(dialog.locator("#liaison-station-events")).toContainText(
    "newer-accepted-job",
  );
  await expect(dialog.locator("#liaison-station-events")).toContainText(
    "submit task",
  );
  expect(await page.evaluate(() => window.badJob)).toBeUndefined();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();

  await page.evaluate((nextScope) => {
    window.__TEST_STATION_SCOPE__ = nextScope;
  }, SCOPE_FOREIGN);
  await page.getByRole("button", { name: "Liaison station" }).click();
  await expect(jobsSection).not.toContainText("Foreign leak task");
  await expect(jobsSection).toContainText(
    "No authorized station worker jobs for this project yet.",
  );
  expect(errors).toEqual([]);
});

test("WK-34b in-UI objective builder and worker start/stop controls dispatch reviewed operations", async ({
  page,
}) => {
  const ORIGIN = "http://127.0.0.1:41908";
  const SCOPE = "/tmp/anisguard-liaison-builder-fixture";
  const html = fs.readFileSync(
    path.join(process.cwd(), "ui/index.html"),
    "utf8",
  );
  const script = fs.readFileSync(
    path.join(process.cwd(), "ui/liaison-station.js"),
    "utf8",
  );

  await page.route(ORIGIN + "/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") {
      return route.fulfill({
        contentType: "text/html; charset=utf-8",
        body:
          html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "") +
          `<script>${script}</script>`,
      });
    }
    if (url.pathname === "/api/liaison") {
      return route.fulfill({
        json: {
          success: true,
          inspection: {
            repo_scope: SCOPE,
            revision: 1,
            counts: { sessions: 1, tasks: 1, evidence: 0, events: 1 },
            tasks: [],
            events: [],
          },
        },
      });
    }
    if (url.pathname === "/api/liaison/handoffs") {
      return route.fulfill({
        json: {
          success: true,
          repo_scope: SCOPE,
          board_revision: 1,
          handoffs: [],
          next_before: null,
        },
      });
    }
    return route.fulfill({ status: 404, body: "" });
  });

  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ORIGIN + "/");
  await page.evaluate(
    ({ scope }) => {
      document.getElementById("btn-liaison-station").disabled = false;
      window.__TEST_POSTED__ = [];
      window.__TEST_WORKER_ON__ = false;
      window.AnisGuardLiaisonStation.attach({
        selectedScope: () => scope,
        async request(reqScope, body) {
          if (body) window.__TEST_POSTED__.push(body);
          if (body?.operation === "worker_start") {
            window.__TEST_WORKER_ON__ = true;
          } else if (body?.operation === "worker_stop") {
            window.__TEST_WORKER_ON__ = false;
          } else if (body?.operation === "compose_preview") {
            const objective = {
              schema_version: 1,
              objective_id: "obj-ui-1",
              repo_scope: reqScope,
              title: body.draft.title,
              review_between_steps: body.draft.review_between_steps,
              workers: [],
            };
            return {
              objective,
              preview: {
                repo_scope: reqScope,
                objective_id: "obj-ui-1",
                preview_id: "prev-ui-1",
                title: body.draft.title,
                trigger: { kind: "manual" },
                budget_seconds: body.draft.timeout_seconds,
                budget_output_bytes: 65536,
                expires_at: "2026-12-16T12:30:00Z",
                interactive_approvals: true,
                review_between_steps: body.draft.review_between_steps,
                workers: [
                  {
                    task_id: "task-1",
                    session_id: "sess-1",
                    lead: "Antigravity",
                    execution_provider: body.draft.provider,
                    model: body.draft.model,
                    effort: body.draft.effort,
                    timeout_seconds: body.draft.timeout_seconds,
                    allowed_paths: String(body.draft.allowed_paths || "")
                      .split(",")
                      .map((item) => item.trim())
                      .filter(Boolean),
                    task: {
                      title: body.draft.title,
                      brief: body.draft.brief,
                      success_condition: body.draft.success_condition,
                    },
                  },
                ],
              },
            };
          }
          return {
            repo_scope: reqScope,
            worker_active: window.__TEST_WORKER_ON__,
            worker_managed: window.__TEST_WORKER_ON__,
            worker_pid: window.__TEST_WORKER_ON__ ? 42424 : null,
            objectives: [],
            events: [],
          };
        },
      });
    },
    { scope: SCOPE },
  );

  await page.getByRole("button", { name: "Liaison station" }).click();
  const dialog = page.getByRole("dialog", { name: "Liaison station" });
  await expect(dialog.locator("#liaison-station-worker-start")).toBeEnabled();
  await expect(dialog.locator("#liaison-station-worker-stop")).toBeDisabled();
  await dialog.locator("#liaison-station-worker-start").click();
  await expect(dialog.locator("#liaison-station-worker-stop")).toBeEnabled();
  await expect(dialog.locator("#liaison-station-action-status")).toContainText(
    "Background worker started",
  );
  await dialog.locator("#liaison-station-worker-stop").click();
  await expect(dialog.locator("#liaison-station-worker-start")).toBeEnabled();

  await dialog.locator("#liaison-compose-provider").selectOption("antigravity");
  await expect(dialog.locator("#liaison-compose-model")).toHaveValue(
    "gemini-3.8-flash-low",
  );
  await dialog.locator("#liaison-compose-title").fill("Audit HTTP headers");
  await dialog
    .locator("#liaison-compose-brief")
    .fill("Check security headers on server.py and server.ps1.");
  await dialog
    .locator("#liaison-compose-success")
    .fill("All header tests pass.");
  await dialog.locator("#liaison-compose-paths").fill("server.py, server.ps1");
  await dialog.locator("#liaison-compose-submit").click();
  await expect(
    dialog.locator("#liaison-station-preview-details"),
  ).toContainText("Audit HTTP headers");
  await expect(dialog.locator("#liaison-station-arm")).toBeVisible();
  const ops = await page.evaluate(() =>
    window.__TEST_POSTED__.map((item) => item.operation),
  );
  expect(ops).toEqual(["worker_start", "worker_stop", "compose_preview"]);
  expect(errors).toEqual([]);
});
