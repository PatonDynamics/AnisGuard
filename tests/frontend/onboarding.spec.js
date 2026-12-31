import { expect, test } from "@playwright/test";
import path from "node:path";
import { pathToFileURL } from "node:url";

const pageUrl =
  pathToFileURL(path.join(process.cwd(), "ui", "index.html")).href +
  "?dir=" +
  encodeURIComponent(process.cwd());

test.setTimeout(60_000);

test.describe("Repository Context Onboarding Wizard", () => {
  test.beforeEach(async ({ page }) => {
    // Mock the backend API responses for onboarding
    await page.route("**/api/repository-onboarding/inspect", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          repo_scope: "/home/developer/workspace-shield",
          is_new_setup: true,
          sources_consulted: ["package.json", "README.md"],
          markdown_files: ["README.md", "docs/setup/Installation.md"],
          cards: {
            identity: {
              name: "workspace-shield",
              purpose:
                "ANISGuard desktop and local AI context security shield.",
              entrypoints: ["server.py", "ui/index.html"],
            },
            connections: {
              external_services: ["OpenAI API"],
              databases: ["SQLite"],
              protected_paths: [".git", ".env*", ".agents"],
              sensitive_env_keys: ["API_KEY"],
            },
            invariants: {
              test_command: "pytest tests/",
              build_command: "npm run build",
              rules: [
                "Non-destructive changes only",
                "Maintain recovery receipts",
              ],
            },
          },
        }),
      });
    });

    await page.route("**/api/repository-onboarding/preview", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          preview_id: "prev-onb-1234567890abcdef",
          repo_scope: "/home/developer/workspace-shield",
          status: "ready",
          total_targets: 2,
          targets: [
            {
              path: "/home/developer/workspace-shield/.agents/memory/core_memory.md",
              relative_path: ".agents/memory/core_memory.md",
              exists: true,
              pre_hash: "aaa",
              post_hash: "bbb",
              diff: "--- a/.agents/memory/core_memory.md\n+++ b/.agents/memory/core_memory.md\n@@ -1,3 +1,3 @@\n+# R1 — workspace-shield Core Memory",
              content: "# R1 — workspace-shield Core Memory\n",
            },
            {
              path: "/home/developer/workspace-shield/.agents/memory/project_patterns.md",
              relative_path: ".agents/memory/project_patterns.md",
              exists: false,
              pre_hash: null,
              post_hash: "ccc",
              diff: "--- /dev/null\n+++ b/.agents/memory/project_patterns.md\n@@ -0,0 +1,5 @@\n+# Project Patterns",
              content: "# Project Patterns\n",
            },
          ],
        }),
      });
    });

    await page.route("**/api/repository-onboarding/apply", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          status: "applied",
          receipt_id: "rcpt-onb-abcdef1234567890",
          targets_written: [
            ".agents/memory/core_memory.md",
            ".agents/memory/project_patterns.md",
          ],
          message: "Repository context initialized successfully.",
        }),
      });
    });

    await page.route("**/api/repository-onboarding/reverse", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          reversed: true,
          receipt_id: "rcpt-onb-abcdef1234567890",
          message: "Successfully reversed onboarding setup.",
        }),
      });
    });
  });

  test("opens wizard, auto-inspects repository, navigates 3 cards, previews, applies, and undos", async ({
    page,
  }) => {
    await page.goto(pageUrl);

    // Check that Initialize Context button exists in active project bar
    const openBtn = page.locator("#btn-open-onboarding");
    await expect(openBtn).toBeVisible();

    // Modal is initially hidden
    const backdrop = page.locator("#onboarding-modal-backdrop");
    await expect(backdrop).toBeHidden();

    // Open wizard
    await openBtn.click();
    await expect(backdrop).toBeVisible();

    // Check Card 1 visible and auto-inspected fields populated
    const card1 = page.locator("#onb-card-1");
    await expect(card1).toBeVisible();
    await expect(page.locator("#onb-input-name")).toHaveValue(
      "workspace-shield",
    );
    await expect(page.locator("#onb-sources-banner")).toBeVisible();
    await page
      .getByRole("button", { name: "What does Initialize Context do?" })
      .click();
    await expect(page.locator("#onb-help")).toContainText(
      "saved as references",
    );
    await page
      .getByRole("checkbox", { name: "docs/setup/Installation.md" })
      .check();
    await page.locator("#onb-input-markdown").fill("docs/another-guide.md");

    // Next button moves to Card 2
    const nextBtn = page.locator("#btn-onb-next");
    await nextBtn.click();

    const card2 = page.locator("#onb-card-2");
    await expect(card2).toBeVisible();
    await expect(card1).toBeHidden();
    await expect(page.locator("#onb-input-services")).toHaveValue("OpenAI API");

    // Next button moves to Card 3
    await nextBtn.click();
    const card3 = page.locator("#onb-card-3");
    await expect(card3).toBeVisible();
    await expect(card2).toBeHidden();
    await expect(page.locator("#onb-input-test-cmd")).toHaveValue(
      "pytest tests/",
    );

    // Preview button is now visible
    const previewBtn = page.locator("#btn-onb-preview");
    await expect(previewBtn).toBeVisible();

    // Click Preview
    const previewRequest = page.waitForRequest(
      "**/api/repository-onboarding/preview",
    );
    await previewBtn.click();
    expect(
      (await previewRequest).postDataJSON().cards.identity.markdown_files,
    ).toEqual(["docs/setup/Installation.md", "docs/another-guide.md"]);
    const previewView = page.locator("#onb-view-preview");
    await expect(previewView).toBeVisible();
    await expect(page.locator("#onb-preview-id-badge")).toContainText(
      "prev-onb-1234567890abcdef",
    );

    // Confirm & Apply button is visible
    const applyBtn = page.locator("#btn-onb-apply");
    await expect(applyBtn).toBeVisible();

    // Click Apply
    await applyBtn.click();
    const resultView = page.locator("#onb-view-result");
    await expect(resultView).toBeVisible();
    await expect(page.locator("#onb-receipt-id-code")).toContainText(
      "rcpt-onb-abcdef1234567890",
    );

    // Click Undo
    const undoBtn = page.locator("#btn-onb-undo");
    await expect(undoBtn).toBeVisible();
    await undoBtn.click();
    await expect(page.locator("#onb-undo-status")).toContainText(
      "Successfully reversed",
    );

    // Close wizard via Done button
    const doneBtn = page.locator("#btn-onb-done");
    await expect(doneBtn).toBeVisible();
    await doneBtn.click();
    await expect(backdrop).toBeHidden();
  });

  test("Escape key closes the onboarding wizard", async ({ page }) => {
    await page.goto(pageUrl);
    const openBtn = page.locator("#btn-open-onboarding");
    await openBtn.click();

    const backdrop = page.locator("#onboarding-modal-backdrop");
    await expect(backdrop).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(backdrop).toBeHidden();
  });

  test("a partial apply offers Undo for the original project after a project change", async ({
    page,
  }) => {
    const receipt = "onb-0123456789abcdef";
    let finishApply;
    const applyPending = new Promise((resolve) => {
      finishApply = resolve;
    });
    await page.route("**/api/repository-onboarding/apply", async (route) => {
      await applyPending;
      await route.fulfill({
        status: 500,
        json: {
          success: false,
          status: "apply_incomplete",
          error:
            "Apply incomplete. Use Undo setup to restore the previous files.",
          receipt_id: receipt,
        },
      });
    });
    await page.goto(pageUrl);
    await page.locator("#btn-open-onboarding").click();
    await expect(page.locator("#onb-input-name")).toHaveValue(
      "workspace-shield",
    );
    await page.getByRole("button", { name: /Testing, Build & Rules/ }).click();
    await page.locator("#btn-onb-preview").click();
    const applyRequest = page.waitForRequest(
      "**/api/repository-onboarding/apply",
    );
    await page.locator("#btn-onb-apply").click();
    const originalRepo = (await applyRequest).postDataJSON().repo_scope;
    await page.evaluate((scope) => {
      document.dispatchEvent(
        new CustomEvent("anisguard:active-project-changed", {
          detail: { repo_scope: `${scope}/other-project` },
        }),
      );
    }, originalRepo);
    finishApply();
    await expect(page.locator("#onboarding-modal-backdrop")).toBeVisible();
    await expect(page.locator("#onb-result-heading")).toHaveText(
      "Context setup stopped",
    );
    await expect(page.locator("#onb-receipt-id-code")).toHaveText(receipt);
    const undoRequest = page.waitForRequest(
      "**/api/repository-onboarding/reverse",
    );
    await page.locator("#btn-onb-undo").click();
    expect((await undoRequest).postDataJSON()).toEqual({
      repo_scope: originalRepo,
      receipt_id: receipt,
    });
    await expect(page.locator("#onb-result-heading")).toHaveText(
      "Context setup undone",
    );
  });

  test("short, narrow setup keeps wheel and keyboard scrolling inside the modal", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 470 });
    await page.goto(pageUrl);
    const openBtn = page.locator("#btn-open-onboarding");
    await openBtn.click();
    await expect(page.locator("#onb-input-name")).toHaveValue(
      "workspace-shield",
    );
    const pageTop = await page.evaluate(() => window.scrollY);
    const scroll = page.locator("#onb-scroll");
    await scroll.hover();
    await page.mouse.wheel(0, 230);
    await expect
      .poll(() => scroll.evaluate((element) => element.scrollTop))
      .toBeGreaterThan(0);
    await page.mouse.wheel(0, 1000);
    await scroll.focus();
    await page.keyboard.press("End");
    await expect
      .poll(() =>
        scroll.evaluate(
          (element) =>
            element.scrollHeight - element.clientHeight - element.scrollTop,
        ),
      )
      .toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => window.scrollY)).toBe(pageTop);
    await expect(page.locator("#btn-onb-next")).toBeInViewport();
    await page.keyboard.press("Escape");
    await expect(openBtn).toBeFocused();
  });

  test("attaches idempotent plain-English notes, supports 1-click Select Recommended Basics with full user control, and handles missing basics or failed inspect", async ({
    page,
  }) => {
    let inspectPayload = {
      success: true,
      repo_scope: "/home/developer/workspace-shield",
      is_new_setup: true,
      sources_consulted: ["README.md", "package.json"],
      markdown_files: [
        "README.md",
        "AGENTS.md",
        "ARCHITECTURE.md",
        "docs/setup/Installation.md",
      ],
      cards: {
        identity: {
          name: "workspace-shield",
          purpose: "Local AI context security shield.",
          entrypoints: ["server.py"],
        },
        connections: {
          external_services: [],
          databases: [],
          protected_paths: [".git", ".env*", ".agents"],
          sensitive_env_keys: [],
        },
        invariants: {
          test_command: "",
          build_command: "",
          rules: [],
        },
      },
    };
    let failInspect = false;
    await page.route("**/api/repository-onboarding/inspect", async (route) => {
      if (failInspect) {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error:
              "Inspect failed: <img src=x onerror=window.onbInjected=true>",
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(inspectPayload),
      });
    });

    await page.goto(pageUrl);
    await page.locator("#btn-open-onboarding").click();
    await expect(page.locator("#onb-card-1")).toBeVisible();

    // Card 1: plain-English permission note and unchecked defaults
    await expect(page.locator("#onb-markdown-permission-note")).toContainText(
      "Files start unchecked on purpose so AnisGuard never copies anything into AI memory without your permission.",
    );
    const readmeBox = page.getByRole("checkbox", {
      name: "README.md",
      exact: true,
    });
    const agentsBox = page.getByRole("checkbox", {
      name: "AGENTS.md",
      exact: true,
    });
    const archBox = page.getByRole("checkbox", {
      name: "ARCHITECTURE.md",
      exact: true,
    });
    const installBox = page.getByRole("checkbox", {
      name: "docs/setup/Installation.md",
      exact: true,
    });
    await expect(readmeBox).not.toBeChecked();
    await expect(agentsBox).not.toBeChecked();
    await expect(archBox).not.toBeChecked();
    await expect(installBox).not.toBeChecked();

    // Click Select Recommended Basics: checks only overview files and never auto-previews
    const basicsBtn = page.getByRole("button", {
      name: "Select Recommended Basics",
    });
    await expect(basicsBtn).toBeEnabled();
    await basicsBtn.click();
    await expect(readmeBox).toBeChecked();
    await expect(agentsBox).toBeChecked();
    await expect(archBox).toBeChecked();
    await expect(installBox).not.toBeChecked();
    await expect(page.locator("#onb-view-preview")).toBeHidden();

    // User stays in 100% control before Preview
    await agentsBox.uncheck();
    await expect(agentsBox).not.toBeChecked();

    // Card 2: stack note and Secret Key Names note linked via aria-describedby
    await page.locator("#btn-onb-next").click();
    await expect(page.locator("#onb-card-2")).toBeVisible();
    await expect(page.locator("#onb-note-stack")).toContainText(
      "Leave blank for local-only apps! Only list external services (like Postgres or Stripe) so future AIs don't guess the wrong stack.",
    );
    await expect(page.locator("#onb-input-services")).toHaveAttribute(
      "aria-describedby",
      /onb-note-stack/,
    );
    await expect(page.locator("#onb-input-databases")).toHaveAttribute(
      "aria-describedby",
      /onb-note-stack/,
    );
    await expect(page.locator("#onb-note-envkeys")).toContainText(
      "List environment variable NAMES only (e.g. OPENAI_API_KEY) — never paste real secrets. This teaches the AI which names are off-limits.",
    );
    await expect(page.locator("#onb-input-envkeys")).toHaveAttribute(
      "aria-describedby",
      /onb-note-envkeys/,
    );

    // Card 3: test/build commands note and House Rules note linked via aria-describedby
    await page.locator("#btn-onb-next").click();
    await expect(page.locator("#onb-card-3")).toBeVisible();
    await expect(page.locator("#onb-note-commands")).toContainText(
      "The exact terminal command the AI should run to verify its work (e.g. pytest or npm test / make build).",
    );
    await expect(page.locator("#onb-input-test-cmd")).toHaveAttribute(
      "aria-describedby",
      /onb-note-commands/,
    );
    await expect(page.locator("#onb-input-build-cmd")).toHaveAttribute(
      "aria-describedby",
      /onb-note-commands/,
    );
    await expect(page.locator("#onb-note-rules")).toContainText(
      "Your personal ground rules saved into Project Genesis so every AI session respects them from Turn 1.",
    );
    await expect(page.locator("#onb-input-rules")).toHaveAttribute(
      "aria-describedby",
      /onb-note-rules/,
    );

    const previewRequest = page.waitForRequest(
      "**/api/repository-onboarding/preview",
    );
    await page.locator("#btn-onb-preview").click();
    expect(
      (await previewRequest).postDataJSON().cards.identity.markdown_files,
    ).toEqual(["README.md", "ARCHITECTURE.md"]);

    // Close and reopen: idempotent attachment, disabled basics button when absent
    await page.keyboard.press("Escape");
    await expect(page.locator("#onboarding-modal-backdrop")).toBeHidden();

    inspectPayload = {
      ...inspectPayload,
      markdown_files: ["docs/only-subdoc.md"],
    };
    await page.locator("#btn-open-onboarding").click();
    await expect(page.locator("#onb-markdown-permission-note")).toHaveCount(1);
    await expect(page.locator("#btn-onb-select-basics")).toHaveCount(1);
    await expect(page.locator("#onb-note-stack")).toHaveCount(1);
    await expect(page.locator("#onb-note-envkeys")).toHaveCount(1);
    await expect(page.locator("#onb-note-commands")).toHaveCount(1);
    await expect(page.locator("#onb-note-rules")).toHaveCount(1);
    await expect(page.locator("#btn-onb-select-basics")).toBeDisabled();
    await expect(page.locator("#onb-basics-hint")).toContainText(
      "No README.md, AGENTS.md, or ARCHITECTURE.md found",
    );

    // Failed inspect shows error status safely without HTML injection
    await page.keyboard.press("Escape");
    failInspect = true;
    await page.locator("#btn-open-onboarding").click();
    await expect(page.locator("#onb-status-text")).toContainText(
      "Inspect failed: <img src=x onerror=window.onbInjected=true>",
    );
    expect(await page.evaluate(() => window.onbInjected)).toBeUndefined();
    await expect(page.locator("#btn-onb-select-basics")).toBeDisabled();
  });

  test("WK-05 starter layout preset merges editable suggestions without overwriting custom values", async ({
    page,
  }) => {
    await page.goto(pageUrl);
    await page.locator("#btn-open-onboarding").click();
    await expect(page.locator("#onb-preset-select")).toBeVisible();
    await page.locator("#onb-preset-select").selectOption("python_service");
    await page.locator("#btn-onb-apply-preset").click();
    await expect(page.locator("#onb-status-text")).toContainText(
      "Merged Python Service / CLI suggestions",
    );
    await page.locator("#btn-onb-next").click();
    await expect(page.locator("#onb-input-protected")).toHaveValue(/\.venv/);
    await page.locator("#btn-onb-next").click();
    await expect(page.locator("#onb-input-rules")).toHaveValue(/pytest/);
  });
});
