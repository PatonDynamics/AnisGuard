import { test, expect } from "@playwright/test";
import fs from "node:fs";

test("floating viewer button uses scoped launch only and reports startup failure", async ({
  page,
}) => {
  const calls = [];
  let fail = false;
  await page.exposeFunction("viewerRequest", async (scope, payload) => {
    if (payload) {
      calls.push({ scope, ...payload });
      if (fail) throw new Error("No local desktop display is available");
      return { repo_scope: scope, viewer: "ready", read_only: true };
    }
    return {
      repo_scope: scope,
      worker_active: false,
      objectives: [],
      events: [],
    };
  });
  const markup = fs
    .readFileSync("ui/index.html", "utf8")
    .match(/<dialog id="liaison-station-dialog"[\s\S]*?<\/dialog>/)[0];
  await page.setContent(
    '<button id="btn-liaison-station">Liaison station</button>' + markup,
  );
  await page.addScriptTag({ path: "ui/liaison-station.js" });
  await page.evaluate(() =>
    window.AnisGuardLiaisonStation.attach({
      selectedScope: () => "/fixture/workspace-shield",
      request: window.viewerRequest,
    }),
  );
  await page
    .getByRole("button", { name: "Liaison station", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Floating view", exact: true })
    .click();
  await expect(page.locator("#liaison-station-action-status")).toContainText(
    "Floating view opened",
  );
  expect(calls).toEqual([
    { scope: "/fixture/workspace-shield", operation: "viewer" },
  ]);
  fail = true;
  await page
    .getByRole("button", { name: "Floating view", exact: true })
    .click();
  await expect(page.locator("#liaison-station-action-status")).toContainText(
    "No local desktop",
  );
  await expect(
    page.getByRole("button", { name: "Floating view", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.locator("#liaison-station-dialog")).not.toBeVisible();
  expect(calls.every((call) => call.operation === "viewer")).toBeTruthy();
});
