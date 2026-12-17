import { expect, test } from "@playwright/test";
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";

const serverCode = `
import signal
import server
signal.signal(signal.SIGTERM, server._terminate_process)
with server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler) as httpd:
    print("READY " + str(httpd.server_address[1]), flush=True)
    httpd.serve_forever()
`;

function digest(file) {
  return createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

async function startSourceLensServer(folder) {
  const venv = path.join(process.cwd(), ".venv", "bin", "python");
  const python = process.env.PYTHON || (fs.existsSync(venv) ? venv : "python3");
  const child = spawn(python, ["-c", serverCode], {
    env: {
      ...process.env,
      ANISGUARD_USER_HOME: folder,
      ANISGUARD_STATE_DIR: path.join(folder, "state"),
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const lines = createInterface({ input: child.stdout });
  let stderr = "";
  child.stderr.on("data", (data) => (stderr += data.toString()));
  async function close() {
    lines.close();
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      child.kill();
      await once(child, "exit");
    }
  }
  try {
    const port = await new Promise((resolve, reject) => {
      lines.on("line", (line) => {
        if (line.startsWith("READY ")) resolve(Number(line.slice(6)));
      });
      child.once("error", reject);
      child.once("exit", () => reject(new Error(stderr)));
    });
    return { origin: "http://127.0.0.1:" + port, python, close };
  } catch (error) {
    await close();
    throw error;
  }
}

test("Source Lens browses only the workspace and passes the picked path to inspection", async ({
  page,
}) => {
  test.skip(process.platform !== "linux", "Linux Source Lens backend");
  test.setTimeout(90_000);
  const folder = fs.mkdtempSync(
    path.join(os.tmpdir(), "anisguard-lens-picker-"),
  );
  const project = path.join(folder, "workspace [literal]");
  const foreign = project + "-other";
  const build = path.join(project, "build");
  fs.mkdirSync(build, { recursive: true });
  fs.mkdirSync(foreign);
  fs.symlinkSync(foreign, path.join(project, "linked"));
  fs.writeFileSync(path.join(project, "package.json"), "{}");
  const file = path.join(build, "workspace file.js");
  fs.writeFileSync(file, "const number = 1;\n");
  fs.writeFileSync(
    path.join(build, "invalid\nfile.js"),
    "preserve this file too",
  );
  for (let index = 0; index < 150; index += 1) {
    const filename = `entry-${String(index).padStart(3, "0")}.txt`;
    fs.writeFileSync(path.join(project, filename), "");
  }
  const local = await startSourceLensServer(folder);
  try {
    const { origin } = local;
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(
      origin + "/source-lens-console.html?dir=" + encodeURIComponent(project),
    );
    await expect(page).toHaveTitle("Source Lens");
    await expect(page.locator("#rcScope")).toHaveText(project);
    const browse = page.getByRole("button", { name: "BROWSE…" });
    const picker = page.getByRole("dialog", {
      name: "Choose a workspace file",
    });
    const input = page.getByRole("textbox", {
      name: "Artifact path in this workspace",
    });
    const contents = picker.getByRole("region", { name: "Folder contents" });
    const up = picker.getByRole("button", { name: "Up a folder" });
    const cancel = picker.getByRole("button", { name: "Cancel", exact: true });
    const next = picker.getByRole("button", { name: "Next page" });
    const previous = picker.getByRole("button", { name: "Previous page" });
    const openBuild = picker.getByRole("button", { name: "Open folder build" });
    await input.fill("unchanged.txt");
    await page.getByText("Review a source component for reuse").click();
    const draft = page.getByRole("textbox", { name: "Source files" });
    await draft.fill("reviewed-source.c");
    await page.getByText("Review a source component for reuse").click();

    for (const [width, height] of [
      [1440, 900],
      [1024, 768],
      [360, 640],
    ]) {
      await page.setViewportSize({ width, height });
      await browse.focus();
      await page.keyboard.press("Enter");
      await expect(picker).toBeVisible();
      await expect(openBuild).toBeVisible();
      await expect(up).toBeDisabled();
      await expect(picker.getByRole("button", { name: /linked/ })).toHaveCount(
        0,
      );
      const bounds = await picker.boundingBox();
      expect(bounds.x).toBeGreaterThanOrEqual(0);
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(height);
      await contents.hover();
      await page.mouse.wheel(0, 320);
      await expect
        .poll(() => contents.evaluate((el) => el.scrollTop))
        .toBeGreaterThan(0);
      await contents.evaluate((el) => (el.scrollTop = 0));
      await contents.focus();
      await page.keyboard.press("PageDown");
      await expect
        .poll(() => contents.evaluate((el) => el.scrollTop))
        .toBeGreaterThan(0);
      await page.screenshot({
        path: test.info().outputPath(`picker-${width}.png`),
      });
      if (width === 360) await cancel.click();
      else await page.keyboard.press("Escape");
      await expect(picker).toBeHidden();
      await expect(browse).toBeFocused();
      await expect(input).toHaveValue("unchanged.txt");
    }

    await browse.click();
    await next.click();
    await expect(
      picker.getByRole("button", { name: "Choose file package.json" }),
    ).toBeVisible();
    await previous.click();
    await openBuild.click();
    await expect(up).toBeEnabled();
    await up.click();
    await expect(up).toBeDisabled();
    await openBuild.focus();
    await page.keyboard.press("Enter");
    const invalid = picker.getByRole("button", {
      name: "Choose file invalid file.js",
    });
    await invalid.click();
    await expect(picker.getByRole("status")).toContainText("cannot be entered");
    const choice = picker.getByRole("button", {
      name: "Choose file workspace file.js",
    });
    await choice.focus();
    await page.keyboard.press("Enter");
    await expect(picker).toBeHidden();
    await expect(input).toHaveValue(file);
    await page.getByText("Review a source component for reuse").click();
    await expect(draft).toHaveValue("reviewed-source.c");
    await page.getByText("Review a source component for reuse").click();
    await page.getByText("Protection checks and optional engines").click();
    const inspection = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/source-lens-workbench") &&
        response.request().postDataJSON()?.operation === "preflight",
    );
    await page
      .getByRole("button", { name: "Check for protection markers" })
      .click();
    const response = await inspection;
    expect(response.ok()).toBe(true);
    expect(response.request().postDataJSON()).toMatchObject({
      repo_scope: project,
      path: file,
    });
    expect((await response.json()).result.artifact.path).toBe(
      "build/workspace file.js",
    );
    expect(fs.readFileSync(file, "utf8")).toBe("const number = 1;\n");

    const apiToken = await page.evaluate(
      () => window.__ANISGUARD_TOKEN__ || "",
    );
    async function browseHttp(target, scope = project) {
      const query = new globalThis.URLSearchParams({
        path: target,
        repo_scope: scope,
      });
      return page.request.get(`${origin}/api/fs-browse?${query}`, {
        headers: { "X-AnisGuard-Token": apiToken },
      });
    }
    const root = await browseHttp(project);
    expect(await root.json()).toMatchObject({
      repo_scope: project,
      current: project,
      parent: null,
    });
    for (const target of [
      folder,
      foreign,
      path.join(project, "linked"),
      path.join(project, "missing"),
      file,
    ]) {
      const refused = await browseHttp(target);
      expect(refused.ok()).toBe(false);
      expect(await refused.json()).not.toHaveProperty("files");
    }
    expect((await browseHttp(project, "")).ok()).toBe(false);

    await page.setViewportSize({ width: 1024, height: 768 });
    await page.goto(
      origin +
        "/?" +
        new globalThis.URLSearchParams({ dir: project, view: "source-map" }),
    );
    const sourceMap = page.locator(".sm-tool");
    await sourceMap
      .getByRole("button", { name: "Source Lens", exact: true })
      .click();
    await sourceMap
      .getByRole("button", { name: "Local binary", exact: true })
      .click();
    const frame = sourceMap.frameLocator(
      'iframe[title="Local binary workbench"]',
    );
    const embeddedBrowse = frame.getByRole("button", { name: "BROWSE…" });
    const embeddedPicker = frame.getByRole("dialog", {
      name: "Choose a workspace file",
    });
    await embeddedBrowse.click();
    await expect(
      embeddedPicker.getByRole("button", { name: "Open folder build" }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(embeddedPicker).toBeHidden();
    await expect(sourceMap).toBeVisible();
    await expect(embeddedBrowse).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(sourceMap).toHaveCount(0);
    expect(errors).toEqual([]);
  } finally {
    await local.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("Source Lens follows native references and exports an exactly reviewed function", async ({
  page,
}) => {
  test.skip(process.platform !== "linux", "Linux native provider");
  test.skip(
    process.env.ANISGUARD_TEST_SOURCE_LENS_NATIVE !== "1",
    "Requires installed REA/Ghidra/JDK and mingw-w64",
  );
  test.setTimeout(300000);
  const folder = fs.mkdtempSync(
    path.join(os.tmpdir(), "anisguard-source-lens-"),
  );
  const project = path.join(folder, "project");
  fs.mkdirSync(project);
  fs.writeFileSync(path.join(project, "package.json"), "{}");
  fs.writeFileSync(
    path.join(project, "LICENSE"),
    "Fixture authors permit unrestricted reuse of this fixture.\n",
  );
  fs.writeFileSync(
    path.join(project, "fixture.c"),
    `
    __attribute__((used)) static const char protection_fixture[] = "UPX!";
    __attribute__((noinline)) int lens_helper(int value) { return value * 3 + 7; }
    __attribute__((noinline)) int lens_probe(int value) {
      return value >= 0 ? lens_helper(value) : lens_helper(-value) + 1;
    }
  `,
  );
  const binary = path.join(project, "fixture.dll");
  const compilation = spawnSync(
    "x86_64-w64-mingw32-gcc",
    ["-O0", "-shared", "-nostdlib", "-Wl,--entry,0", "-o", binary, "fixture.c"],
    { cwd: project, encoding: "utf8" },
  );
  if (compilation.status !== 0) {
    fs.rmSync(folder, { recursive: true, force: true });
    throw new Error(compilation.error?.message || compilation.stderr);
  }
  const binaryDigest = digest(binary);
  const local = await startSourceLensServer(folder);
  try {
    const { origin, python } = local;
    const errors = [];
    await page.goto(
      origin + "/source-lens-console.html?dir=" + encodeURIComponent(project),
    );
    const consolePage = page;
    consolePage.on("pageerror", (error) => errors.push(error.message));
    await expect(consolePage.locator("#rcScope")).toHaveText(project);
    const openButton = consolePage.getByRole("button", {
      name: "Open artifact",
    });
    await expect(openButton).toBeEnabled();
    const input = consolePage.getByRole("textbox", {
      name: "Artifact path in this workspace",
    });
    await input.fill("fixture.dll");
    await consolePage
      .getByText("Protection checks and optional engines")
      .click();
    await consolePage
      .getByRole("button", { name: "Check for protection markers" })
      .click();
    await expect(consolePage.locator("#rcProtection")).toContainText(
      "A packer or protection marker",
    );
    await expect(
      consolePage.getByRole("combobox", { name: "Engine" }).locator("option"),
    ).toHaveText(["Kuna", "rust_ASC", "Wakaru"]);
    await consolePage
      .getByText("Protection checks and optional engines")
      .click();
    await openButton.click();
    await expect(consolePage.locator("#rcLed")).toHaveClass(
      /\brc-led (ready|off)\b/,
      { timeout: 245000 },
    );
    await expect(consolePage.locator("#rcState")).toContainText(
      "Ghidra completed analysis",
    );
    const list = consolePage.getByLabel("Analysis entries");
    await expect(list.getByRole("button", { name: /lens_probe/ })).toBeVisible({
      timeout: 15000,
    });
    await expect(consolePage.locator("#rcNativeProtection")).toContainText(
      "Protection markers found",
    );

    await consolePage.reload();
    await expect(list.getByRole("button", { name: /lens_probe/ })).toBeVisible({
      timeout: 15000,
    });
    await list.getByRole("button", { name: /lens_probe/ }).click();
    await expect(
      consolePage.getByLabel("Pseudocode", { exact: true }),
    ).toContainText("lens_helper");
    await expect(
      consolePage.getByLabel("Assembly", { exact: true }),
    ).toContainText("CALL");
    await consolePage
      .getByRole("button", { name: "Flow", exact: true })
      .click();
    await expect(
      consolePage.getByRole("heading", { name: "Basic blocks" }),
    ).toBeVisible();
    await consolePage
      .getByRole("button", { name: "References", exact: true })
      .click();
    await consolePage
      .getByRole("button", { name: /lens_helper/ })
      .last()
      .click();
    await expect(
      consolePage.getByRole("heading", { name: "lens_helper" }),
    ).toBeVisible();
    await consolePage
      .getByRole("button", { name: "Previous function" })
      .click();
    await expect(
      consolePage.getByRole("heading", { name: "lens_probe" }),
    ).toBeVisible();
    await consolePage.getByRole("button", { name: "Evidence" }).click();
    await expect(consolePage.locator("#rcStage")).toContainText(binaryDigest);

    await consolePage
      .getByRole("button", { name: "Strings", exact: true })
      .click();
    await expect(
      list.getByRole("button", { name: /fixture\.dll/ }),
    ).toBeVisible();
    await list.getByRole("button", { name: /fixture\.dll/ }).click();
    await expect(consolePage.locator("#rcStage")).toContainText(
      /References|No references returned/,
    );
    await consolePage
      .getByRole("button", { name: "Memory", exact: true })
      .click();
    await expect(list.getByRole("button", { name: /\.text/ })).toBeVisible();

    await consolePage
      .getByRole("button", { name: "Functions", exact: true })
      .click();
    await list.getByRole("button", { name: /lens_probe/ }).click();
    const pseudocode = await consolePage
      .getByLabel("Pseudocode", { exact: true })
      .textContent();
    const confidence = consolePage.locator("#rcStage").getByRole("region", {
      name: "Pseudocode confidence",
    });
    await expect(confidence).toContainText("Review suggested");
    await expect(consolePage.locator("#rcNativeProtection")).toContainText(
      "packer or protection marker",
    );
    await consolePage
      .getByRole("button", { name: "Review recovered pseudocode" })
      .click();
    const review = consolePage.locator("#rcReuse");
    for (const [label, value] of [
      ["License name (optional)", "Fixture permission"],
      ["Upstream repository", "https://example.com/fixture/source-lens"],
      ["Upstream revision", "b".repeat(40)],
      ["Intended destination", "reviewed/lens_probe.c"],
      ["License and notice files (optional)", "LICENSE"],
      ["Dependencies", "The fixture calls lens_helper."],
      ["Assets", "No assets."],
      ["Planned changes", "Review recovered code and adapt names."],
      [
        "Verification plan",
        "Compare against the original for positive and negative inputs.",
      ],
      ["Permission basis", "The test authored the fixture and permits reuse."],
    ])
      await review.getByLabel(label, { exact: true }).fill(value);
    const preview = review.getByRole("button", { name: "Review export" });
    const exportButton = review.getByRole("button", {
      name: "Export reviewed component",
    });
    await preview.click();
    await expect(review.getByRole("status")).toContainText(
      "permission is unresolved",
    );
    await expect(exportButton).not.toBeVisible();
    await review.getByRole("checkbox").check();
    await preview.click();
    await expect(review).toContainText(binaryDigest);
    await expect(
      review.getByRole("region", { name: "Pseudocode confidence" }),
    ).toContainText("packer-associated marker");
    await expect(exportButton).toBeVisible();
    await exportButton.click();
    await expect(review.getByRole("status")).toContainText(
      "Saved .codex/recovery/source-lens-reuse/",
    );
    const exportDir = path.join(
      project,
      ".codex",
      "recovery",
      "source-lens-reuse",
    );
    const [bundle] = fs.readdirSync(exportDir);
    const inspected = spawnSync(
      python,
      [
        "-c",
        `
import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    print(json.dumps({
        "manifest": json.loads(archive.read("provenance.json")),
        "code": archive.read("decompiled/function.pseudocode.c").decode(),
        "license": archive.read("notices/LICENSE").decode(),
    }))
`,
        path.join(exportDir, bundle),
      ],
      { encoding: "utf8" },
    );
    expect(inspected.status, inspected.stderr).toBe(0);
    const exported = JSON.parse(inspected.stdout);
    expect(exported.code).toBe(pseudocode);
    expect(exported.manifest.analysis.artifact.sha256).toBe(binaryDigest);
    expect(exported.manifest.payload_verification).toMatchObject({
      status: "verified",
      scope: "archive_member_bytes",
    });
    expect(exported.manifest.verification_state).toBe("planned");
    const quality = exported.manifest.analysis.pseudocode_quality;
    expect(quality.pseudocode_sha256).toBe(
      createHash("sha256").update(pseudocode).digest("hex"),
    );
    expect(quality.warnings).toContainEqual(
      expect.objectContaining({
        id: "artifact_packer_marker",
        sample_sha256: expect.stringMatching(/^[a-f0-9]{64}$/),
      }),
    );
    expect(exported.license).toBe(
      fs.readFileSync(path.join(project, "LICENSE"), "utf8"),
    );
    expect(fs.existsSync(path.join(project, "reviewed"))).toBe(false);
    fs.copyFileSync(
      path.join(exportDir, bundle),
      test.info().outputPath("reviewed-native-function.zip"),
    );

    for (const [width, height] of [
      [1366, 768],
      [1024, 480],
      [390, 844],
    ]) {
      await consolePage.setViewportSize({ width, height });
      await consolePage
        .getByRole("heading", { name: "lens_probe" })
        .scrollIntoViewIfNeeded();
      const stage = consolePage.getByRole("region", {
        name: "Function evidence",
      });
      const maxScroll = await stage.evaluate(
        (el) => el.scrollHeight - el.clientHeight,
      );
      if (maxScroll > 0) {
        await stage.evaluate((el) => (el.scrollTop = 0));
        await stage.hover({ position: { x: 7, y: 55 } });
        await consolePage.mouse.wheel(0, 240);
        await expect
          .poll(() => stage.evaluate((el) => el.scrollTop))
          .toBeGreaterThan(0);
        await stage.evaluate((el) => (el.scrollTop = 0));
        await stage.focus();
        await consolePage.keyboard.press("PageDown");
        await expect
          .poll(() => stage.evaluate((el) => el.scrollTop))
          .toBeGreaterThan(0);
        await stage.evaluate((el) => (el.scrollTop = 0));
      } else {
        const scrollPosition = () => consolePage.evaluate(() => window.scrollY);
        await consolePage.evaluate(() => window.scrollTo(0, 0));
        await consolePage.getByLabel("Analysis scope").hover();
        await consolePage.mouse.wheel(0, 240);
        await expect.poll(scrollPosition).toBeGreaterThan(0);
        await consolePage.evaluate(() => window.scrollTo(0, 0));
        await consolePage
          .getByRole("link", { name: "Source Map", exact: true })
          .focus();
        await consolePage.keyboard.press("PageDown");
        await expect.poll(scrollPosition).toBeGreaterThan(0);
        await consolePage.evaluate(() => window.scrollTo(0, 0));
      }
      await consolePage.screenshot({
        path: test.info().outputPath(`source-lens-${width}.png`),
      });
    }
    await consolePage.getByRole("button", { name: "Close artifact" }).click();
    await expect(openButton).toBeEnabled({ timeout: 15000 });
    const native = path.join(project, "gem-core");
    fs.copyFileSync(path.join(process.cwd(), "gem-core"), native);
    const nativeDigest = digest(native);
    const symbol = "_Z14pathWithinRootRKNSt10filesystem7__cxx114pathES3_";
    await input.fill("gem-core");
    await consolePage
      .getByRole("textbox", { name: "Exact ELF function symbol (optional)" })
      .fill(symbol);
    await consolePage.getByRole("button", { name: "Analyze function" }).click();
    await expect(
      consolePage.getByText("Selected-function analysis.", { exact: false }),
    ).toBeVisible({ timeout: 90000 });
    await expect(
      consolePage.getByLabel("Pseudocode", { exact: true }),
    ).toBeVisible();
    await expect(
      consolePage.getByRole("button", { name: "Strings", exact: true }),
    ).toBeDisabled();
    await expect(
      consolePage.getByRole("button", { name: "Review recovered pseudocode" }),
    ).toHaveCount(0);
    await consolePage
      .getByRole("button", { name: "Evidence", exact: true })
      .click();
    await expect(
      consolePage.getByRole("region", { name: "Function evidence" }),
    ).toContainText(nativeDigest);
    await consolePage.getByRole("button", { name: "Close artifact" }).click();
    await expect(
      consolePage.getByRole("button", { name: "Analyze function" }),
    ).toBeEnabled({ timeout: 15000 });
    await consolePage
      .getByRole("link", { name: "Source Map", exact: true })
      .click();
    await expect(consolePage).toHaveURL(
      origin +
        "/?" +
        new globalThis.URLSearchParams({ dir: project, view: "source-map" }),
    );
    await expect(
      consolePage.getByRole("button", { name: /^Source Lens$/i }),
    ).toBeEnabled();
    expect(digest(binary)).toBe(binaryDigest);
    expect(digest(native)).toBe(nativeDigest);
    expect(errors).toEqual([]);
  } finally {
    await local.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("Source Lens renders floating explainers, Linear Flow stages, execution story, and cached dossiers without unsafe HTML", async ({
  page,
}) => {
  const ROOT = process.cwd();
  const scope = "/fixture/lens-project";
  const hostileName = 'entry_main <img src=x onerror="window.lensXss=1">';
  const functionCalls = [];
  const session = {
    session_id: "sess-1",
    generation: 1,
    status: "ready",
    analysis_scope: "full",
    message: "Ready",
    artifact: {
      path: "build/app.dll",
      format: "PE32+",
      sha256: "a".repeat(64),
    },
  };
  const dossiers = {
    "0x1000": {
      session_id: "sess-1",
      generation: 1,
      name: hostileName,
      address: "0x1000",
      pseudocode: "int entry_main(void) { return core_dispatch(); }",
      assembly: ["CALL 0x2000", "RET"],
      callers: [],
      callees: [{ name: "core_dispatch", address: "0x2000" }],
      incoming_references: [],
      outgoing_references: [],
      basic_blocks: [
        { start: "0x1000", end: "0x1010", successors: ["0x2000"] },
      ],
      referenced_strings: [{ address: "0x4000", value: "startup-ok" }],
      referenced_names: [],
      coverage: {
        pseudocode: { available: true, truncated: false },
        assembly: { available: true, truncated: false },
        callers: { available: true, truncated: false },
        callees: { available: true, truncated: false },
        basic_blocks: { available: true, truncated: false },
      },
      artifact: session.artifact,
      evidence_id: "ev-1",
    },
    "0x2000": {
      session_id: "sess-1",
      generation: 1,
      name: "core_dispatch",
      address: "0x2000",
      pseudocode: "int core_dispatch(void) { return helper_save(); }",
      assembly: ["CALL 0x3000", "RET"],
      callers: [{ name: hostileName, address: "0x1000" }],
      callees: [{ name: "helper_save", address: "0x3000" }],
      incoming_references: [],
      outgoing_references: [],
      basic_blocks: [
        { start: "0x2000", end: "0x2020", successors: ["0x3000"] },
      ],
      referenced_strings: [],
      referenced_names: [],
      coverage: {
        pseudocode: { available: true, truncated: false },
        assembly: { available: true, truncated: false },
        callers: { available: true, truncated: false },
        callees: { available: true, truncated: false },
        basic_blocks: { available: true, truncated: false },
      },
      artifact: session.artifact,
      evidence_id: "ev-2",
    },
    "0x3000": {
      session_id: "sess-1",
      generation: 1,
      name: "helper_save",
      address: "0x3000",
      pseudocode: "int helper_save(void) { return 1; }",
      assembly: ["RET"],
      callers: [{ name: "core_dispatch", address: "0x2000" }],
      callees: [],
      incoming_references: [],
      outgoing_references: [],
      basic_blocks: [{ start: "0x3000", end: "0x3008", successors: [] }],
      referenced_strings: [],
      referenced_names: [],
      coverage: {
        pseudocode: { available: true, truncated: false },
        assembly: { available: true, truncated: false },
        callers: { available: true, truncated: false },
        callees: { available: true, truncated: false },
        basic_blocks: { available: true, truncated: false },
      },
      artifact: session.artifact,
      evidence_id: "ev-3",
    },
  };
  const projectFlowGraph = {
    repo_scope: scope,
    selection: ".",
    status: "ready",
    nodes: [
      { id: "m_ui", kind: "module", label: "Frontend UI", path: "ui" },
      { id: "m_api", kind: "module", label: "Backend API", path: "server" },
      { id: "m_db", kind: "module", label: "Memory Storage", path: "memory" },
      { id: "m_test", kind: "module", label: "Test Suite", path: "tests" },
    ],
    edges: [
      { source: "m_ui", target: "m_api", kind: "http", confidence: "static" },
      { source: "m_api", target: "m_db", kind: "calls", confidence: "static" },
      {
        source: "m_test",
        target: "m_api",
        kind: "calls",
        confidence: "static",
      },
    ],
  };

  await page.route("**/*", async (route) => {
    const url = new globalThis.URL(route.request().url());
    if (url.origin !== "http://lens-console.test") return route.abort();
    if (url.pathname === "/source-lens-console.html") {
      const html = fs.readFileSync(
        path.join(ROOT, "ui/source-lens-console.html"),
        "utf8",
      );
      return route.fulfill({
        contentType: "text/html",
        body: html.replace(
          "</head>",
          '<script>window.__ANISGUARD_TOKEN__ = "test-lens-token";</script></head>',
        ),
      });
    }
    if (
      [
        "/source-lens-console.js",
        "/source-lens-console.css",
        "/theme-tokens.css",
        "/vendor/decomp-anything/console-components.css",
        "/vendor/decomp-anything/highlight.js",
      ].includes(url.pathname)
    ) {
      return route.fulfill({ path: path.join(ROOT, "ui", url.pathname) });
    }
    if (url.pathname === "/api/project-flow") {
      return route.fulfill({ json: projectFlowGraph });
    }
    if (url.pathname === "/api/source-lens-workbench") {
      const req = route.request().postDataJSON();
      if (req.operation === "availability") {
        return route.fulfill({
          json: {
            success: true,
            repo_scope: scope,
            result: { available: true, message: "Ready" },
          },
        });
      }
      if (req.operation === "current" || req.operation === "status") {
        return route.fulfill({
          json: { success: true, repo_scope: scope, result: { session } },
        });
      }
      if (req.operation === "procedures") {
        return route.fulfill({
          json: {
            success: true,
            repo_scope: scope,
            result: {
              session_id: "sess-1",
              generation: 1,
              procedures: [
                { name: hostileName, address: "0x1000" },
                { name: "core_dispatch", address: "0x2000" },
                { name: "helper_save", address: "0x3000" },
                { name: "FUN_00004000", address: "0x4000" },
              ],
              total: 4,
              next_offset: null,
            },
          },
        });
      }
      if (req.operation === "segments") {
        return route.fulfill({
          json: {
            success: true,
            repo_scope: scope,
            result: {
              session_id: "sess-1",
              generation: 1,
              segments: [
                {
                  name: ".text",
                  start: "0x1000",
                  end: "0x3000",
                  permissions: "r-x",
                  address_space: "ram",
                },
              ],
              total: 1,
              next_offset: null,
            },
          },
        });
      }
      if (req.operation === "function") {
        functionCalls.push(req.address);
        return route.fulfill({
          json: {
            success: true,
            repo_scope: scope,
            result: dossiers[req.address],
          },
        });
      }
    }
    return route.abort();
  });

  await page.goto(
    "http://lens-console.test/source-lens-console.html?dir=" +
      encodeURIComponent(scope),
  );
  const list = page.getByLabel("Analysis entries");
  await expect(
    list.getByRole("button", { name: /core_dispatch/ }),
  ).toBeVisible();

  // Hover & focus sidebar item -> floating plain-English explainer card + XSS safe
  const entryItem = list.getByRole("button", { name: /entry_main/ });
  await entryItem.focus();
  const explainer = page.getByRole("tooltip");
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("Binary Entrypoint");
  await expect(explainer).toContainText("<img src=x");
  expect(await explainer.locator("img, script").count()).toBe(0);
  expect(await page.evaluate(() => window.lensXss)).toBeUndefined();
  await page.keyboard.press("Escape");
  await expect(explainer).toBeHidden();

  // Memory section explainer gives plain-English explanation
  await page.getByRole("button", { name: "Memory", exact: true }).click();
  const textSeg = list.getByRole("button", { name: /\.text/ });
  await textSeg.hover();
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("Executable code region");
  await page.keyboard.press("Escape");

  // Switch back to Functions and open Linear Flow
  await page.getByRole("button", { name: "Functions", exact: true }).click();
  await page.getByRole("button", { name: "Linear Flow", exact: true }).click();
  const linearPanel = page.getByRole("region", { name: "Linear Flow" });
  await expect(linearPanel).toContainText("Stage 1 · Entrypoints & Exports");
  await expect(linearPanel).toContainText("Stage 2 · Core Logic & Dispatch");
  await expect(page.locator("#rc-linear-stage-4")).toBeHidden();

  // Clicking a function in Linear Flow highlights What calls this & What this calls next + syncs list
  await linearPanel
    .locator(".rc-linear-node", { hasText: "core_dispatch" })
    .click();
  await expect(linearPanel.locator(".rc-linear-spotlight")).toContainText(
    "What calls this (1)",
  );
  await expect(linearPanel.locator(".rc-linear-spotlight")).toContainText(
    "What this calls next (1)",
  );
  await expect(linearPanel.locator(".rc-linear-spotlight")).toContainText(
    "helper_save",
  );
  await expect(
    list.getByRole("button", { name: /core_dispatch/ }),
  ).toHaveAttribute("aria-pressed", "true");

  // Inspect pseudocode & assembly uses cached dossier (0 duplicate RPC calls) and Flow tab shows plain-English story
  const callsBeforeInspect = functionCalls.length;
  await linearPanel
    .getByRole("button", { name: "Inspect pseudocode & assembly" })
    .click();
  expect(functionCalls.length).toBe(callsBeforeInspect);
  await page.getByRole("button", { name: "Flow", exact: true }).click();
  await expect(page.locator(".rc-flow-story")).toContainText(
    "What calls this (1)",
  );
  await expect(page.locator(".rc-flow-story")).toContainText(
    "What this calls next (1)",
  );

  // Switch Linear Flow to Workspace modules view
  await page.getByRole("button", { name: "Linear Flow", exact: true }).click();
  await linearPanel
    .getByRole("button", { name: "Workspace modules", exact: true })
    .click();
  await expect(linearPanel).toContainText(
    "Stage 1 · Entrypoints & User Interface",
  );
  await expect(linearPanel).toContainText("Frontend UI");
  await expect(page.locator("#rc-linear-ws-stage-4")).toBeHidden();
  await linearPanel
    .locator(".rc-linear-node", { hasText: "Backend API" })
    .click();
  await expect(linearPanel.locator(".rc-linear-spotlight")).toContainText(
    "What calls this (2)",
  );
  await expect(linearPanel.locator(".rc-linear-spotlight")).toContainText(
    "What this calls next (1)",
  );
});
