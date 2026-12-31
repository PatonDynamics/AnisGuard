const API = "https://api.github.com/repos/";
const MAX_TREE_BYTES = 4 * 1024 * 1024;
const MAX_FILE_BYTES = 128 * 1024;
const MAX_FILES = 2000;
const PAGE_SIZE = 60;
const OBJECT_ID = /^[a-f0-9]{40}$/u;

function repositoryAddress(input) {
  const match =
    /^https:\/\/github\.com\/([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)\/([a-z0-9_.-]{1,100})\/?$/i.exec(
      input.trim(),
    );
  const name = match?.[2].replace(/\.git$/iu, "");
  if (!name || name === "." || name === "..")
    throw new Error(
      "Paste a public GitHub repository URL, such as https://github.com/owner/repository.",
    );
  return `${match[1]}/${name}`;
}

async function readGitHub(
  path,
  maxBytes,
  signal,
  accept = "application/vnd.github+json",
) {
  const controller = new window.AbortController();
  const cancel = () => controller.abort();
  signal.addEventListener("abort", cancel, { once: true });
  if (signal.aborted) cancel();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    cancel();
  }, 12_000);
  try {
    const response = await fetch(API + path, {
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: { Accept: accept },
      signal: controller.signal,
    });
    return await readResponse(response, maxBytes);
  } catch (error) {
    if (timedOut)
      throw new Error("GitHub took too long to respond. Try again.", {
        cause: error,
      });
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
  }
}

async function readResponse(response, maxBytes) {
  if (!response.ok) {
    await response.body?.cancel();
    if (response.status === 404)
      throw new Error("GitHub could not find that public repository or file.");
    if (response.status === 403 || response.status === 429)
      throw new Error(
        "GitHub denied the request or reached its anonymous rate limit. Try again later.",
      );
    throw new Error(
      `GitHub could not load this source (HTTP ${response.status}).`,
    );
  }
  if (Number(response.headers.get("content-length")) > maxBytes) {
    await response.body?.cancel();
    throw new Error("GitHub returned more data than Source Lens can display.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let text = "";
  let bytes = 0;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return text + decoder.decode();
      bytes += value.byteLength;
      if (bytes > maxBytes)
        throw new Error(
          "GitHub returned more data than Source Lens can display.",
        );
      text += decoder.decode(value, { stream: true });
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  }
}

async function gitHubTree(repo, signal) {
  const revision = (
    await readGitHub(
      `${repo}/commits/HEAD`,
      128,
      signal,
      "application/vnd.github.sha",
    )
  ).trim();
  if (!OBJECT_ID.test(revision))
    throw new Error("GitHub returned an invalid commit ID.");
  const result = JSON.parse(
    await readGitHub(
      `${repo}/git/trees/${revision}?recursive=1`,
      MAX_TREE_BYTES,
      signal,
    ),
  );
  if (!Array.isArray(result?.tree))
    throw new Error("GitHub did not return a file list.");
  const files = result.tree.filter(
    (entry) =>
      entry?.type === "blob" &&
      (entry.mode === "100644" || entry.mode === "100755") &&
      typeof entry.path === "string" &&
      entry.path.length <= 1024 &&
      typeof entry.sha === "string" &&
      OBJECT_ID.test(entry.sha) &&
      Number.isSafeInteger(entry.size) &&
      entry.size >= 0 &&
      entry.size <= MAX_FILE_BYTES,
  );
  return {
    revision,
    files: files.slice(0, MAX_FILES),
    partial: result.truncated === true || files.length > MAX_FILES,
  };
}

async function gitHubSource(repo, file, signal) {
  const result = JSON.parse(
    await readGitHub(
      `${repo}/git/blobs/${file.sha}`,
      MAX_FILE_BYTES * 2,
      signal,
    ),
  );
  if (
    result?.sha !== file.sha ||
    result.size !== file.size ||
    result.encoding !== "base64" ||
    typeof result.content !== "string"
  )
    throw new Error("GitHub returned a different file than the one selected.");

  const content = window.atob(result.content);
  if (content.length !== file.size)
    throw new Error("The file size differs from the repository listing.");
  const prefix = new TextEncoder().encode(`blob ${file.size}\0`);
  const object = new Uint8Array(prefix.length + file.size);
  object.set(prefix);
  const bytes = object.subarray(prefix.length);
  for (let i = 0; i < content.length; i++) bytes[i] = content.charCodeAt(i);
  const digest = await window.crypto.subtle.digest("SHA-1", object);
  const objectId = Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  if (objectId !== file.sha)
    throw new Error("The file contents differ from the repository listing.");

  try {
    if (bytes.includes(0)) throw new Error();
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new Error("This file cannot be displayed as UTF-8 text.");
  }
}

function requestError(error) {
  if (error.name === "TypeError")
    return "GitHub could not be reached directly. Check the URL and your connection.";
  if (error.name === "SyntaxError" || error.name === "InvalidCharacterError")
    return "GitHub returned data that Source Lens could not read.";
  return error.message;
}

export function createPublicRepositoryPanel(node, button, options = {}) {
  const { onOpenSandboxMap = null } = options;
  const panel = node("div", "sm-remote");
  const form = node("form", "sm-remote-form");
  const label = node("label", "", "Public GitHub repository URL");
  const input = node("input", "sm-search");
  input.id = "sm-remote-url";
  input.type = "url";
  input.required = true;
  input.maxLength = 180;
  input.placeholder = "https://github.com/owner/repository";
  input.spellcheck = false;
  label.htmlFor = input.id;
  const submit = node("button", "sm-button sm-primary", "Browse source");
  submit.type = "submit";
  const sandboxPreviewBtn = node(
    "button",
    "sm-button",
    "Clone into sandbox & analyze",
  );
  sandboxPreviewBtn.id = "sm-sandbox-preview-btn";
  sandboxPreviewBtn.type = "button";
  const sandboxReview = node("section", "sm-sandbox-review");
  sandboxReview.id = "sm-sandbox-review";
  sandboxReview.setAttribute("aria-label", "Review sandbox clone");
  sandboxReview.hidden = true;
  const status = node("p", "sm-remote-status");
  status.setAttribute("role", "status");
  const result = node("div", "sm-remote-results");
  result.hidden = true;
  const filesPanel = node("section", "sm-remote-files");
  filesPanel.setAttribute("aria-label", "Repository files");
  const filter = node("input", "sm-search");
  filter.type = "search";
  filter.setAttribute("aria-label", "Filter repository files");
  filter.placeholder = "Filter files…";
  const filesList = node("ul", "sm-remote-file-list");
  const pages = node("div", "sm-remote-pages");
  const pageLabel = node("span");
  pageLabel.setAttribute("aria-live", "polite");
  const back = button("Previous files", () => {
    offset -= PAGE_SIZE;
    listFiles();
  });
  const next = button("Next files", () => {
    offset += PAGE_SIZE;
    listFiles();
  });
  pages.append(back, pageLabel, next);
  filesPanel.append(filter, filesList, pages);
  const preview = node("section", "sm-remote-preview");
  preview.setAttribute("aria-label", "Source preview");
  const fileTitle = node("h2", "", "Choose a file to read");
  const code = node("pre", "sm-remote-code");
  code.hidden = true;
  code.tabIndex = 0;
  code.setAttribute("aria-label", "Repository source text");
  const fileStatus = node("p", "sm-remote-status");
  fileStatus.setAttribute("role", "status");
  preview.append(fileTitle, fileStatus, code);
  result.append(filesPanel, preview);
  form.append(label, input, submit, sandboxPreviewBtn);
  panel.append(form, sandboxReview, status, result);

  let repo;
  let files = [];
  let offset = 0;
  let selected;
  let pending;
  let sandboxBusy = false;

  async function sandboxApi(payload, signal) {
    const response = await fetch("/api/project-flow/analyze", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
      },
      body: JSON.stringify(payload),
      signal,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.error) {
      throw new Error(
        data.error || `Sandbox request failed (HTTP ${response.status}).`,
      );
    }
    return data;
  }

  function renderSandboxReview(info) {
    sandboxReview.replaceChildren();
    const heading = node(
      "h3",
      "",
      `Review read-only sandbox clone: ${info.repo_slug}`,
    );
    const urlLine = node("p", "", `Source URL: ${info.https_url}`);
    const dirLine = node("p", "", `Isolated folder: ${info.sandbox_dir}`);
    const list = node("ul", "sm-sandbox-safeguards");
    for (const item of info.safeguards || []) {
      list.append(node("li", "", item));
    }
    const actions = node("div", "sm-sandbox-actions");
    const confirmBtn = node(
      "button",
      "sm-button sm-primary",
      "Confirm clone & open in Source Map",
    );
    confirmBtn.id = "sm-sandbox-confirm-btn";
    confirmBtn.type = "button";
    confirmBtn.addEventListener("click", async () => {
      if (sandboxBusy) return;
      sandboxBusy = true;
      confirmBtn.disabled = true;
      sandboxPreviewBtn.disabled = true;
      status.textContent = `Cloning ${info.repo_slug} into isolated sandbox and analyzing…`;
      try {
        const packet = await sandboxApi({
          sandbox_action: "clone_analyze",
          repo_url: info.https_url,
        });
        sandboxReview.hidden = true;
        status.textContent = `Cloned ${info.repo_slug} into ${packet.sandbox_dir} and opened Source Map.`;
        onOpenSandboxMap?.(packet);
      } catch (error) {
        status.textContent = error.message;
      } finally {
        sandboxBusy = false;
        confirmBtn.disabled = false;
        sandboxPreviewBtn.disabled = false;
      }
    });
    const cancelBtn = node("button", "sm-button", "Cancel");
    cancelBtn.type = "button";
    cancelBtn.addEventListener("click", () => {
      sandboxReview.hidden = true;
      status.textContent = "Sandbox clone cancelled; nothing was downloaded.";
    });
    actions.append(confirmBtn, cancelBtn);
    if (info.exists) {
      const removeBtn = node("button", "sm-button", "Delete existing sandbox");
      removeBtn.id = "sm-sandbox-remove-btn";
      removeBtn.type = "button";
      removeBtn.addEventListener("click", async () => {
        if (sandboxBusy) return;
        sandboxBusy = true;
        removeBtn.disabled = true;
        try {
          await sandboxApi({
            sandbox_action: "remove",
            repo_url: info.https_url,
          });
          sandboxReview.hidden = true;
          status.textContent = `Removed sandbox for ${info.repo_slug}.`;
        } catch (error) {
          status.textContent = error.message;
        } finally {
          sandboxBusy = false;
          removeBtn.disabled = false;
        }
      });
      actions.append(removeBtn);
    }
    sandboxReview.append(heading, urlLine, dirLine, list, actions);
    sandboxReview.hidden = false;
  }

  sandboxPreviewBtn.addEventListener("click", async () => {
    if (sandboxBusy) return;
    sandboxReview.hidden = true;
    try {
      const normalized = repositoryAddress(input.value);
      sandboxBusy = true;
      sandboxPreviewBtn.disabled = true;
      status.textContent = "Preparing read-only sandbox clone review…";
      const info = await sandboxApi({
        sandbox_action: "preview",
        repo_url: `https://github.com/${normalized}`,
      });
      status.textContent =
        "Review the sandbox path and safeguards below before cloning.";
      renderSandboxReview(info);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      sandboxBusy = false;
      sandboxPreviewBtn.disabled = false;
    }
  });
  function startRequest() {
    pending?.abort();
    pending = new window.AbortController();
    return pending.signal;
  }

  function listFiles() {
    const query = filter.value.trim().toLowerCase();
    const matching = files.filter((file) =>
      file.path.toLowerCase().includes(query),
    );
    filesList.replaceChildren();
    for (const file of matching.slice(offset, offset + PAGE_SIZE)) {
      const row = node("li");
      const item = button(file.path, () => openFile(file, item));
      item.setAttribute("aria-pressed", String(file === selected));
      row.append(item);
      filesList.append(row);
    }
    back.disabled = offset === 0;
    next.disabled = offset + PAGE_SIZE >= matching.length;
    pageLabel.textContent = matching.length
      ? `${offset + 1}–${Math.min(offset + PAGE_SIZE, matching.length)} of ${matching.length}`
      : "No matching files";
  }

  async function openFile(file, item) {
    const signal = startRequest();
    selected = file;
    filesList
      .querySelector('[aria-pressed="true"]')
      ?.setAttribute("aria-pressed", "false");
    item.setAttribute("aria-pressed", "true");
    fileTitle.textContent = file.path;
    fileStatus.textContent = "Loading file from GitHub…";
    code.hidden = true;
    code.textContent = "";
    try {
      const content = await gitHubSource(repo, file, signal);
      if (signal.aborted) return;
      code.textContent = content;
      code.scrollTop = 0;
      code.scrollLeft = 0;
      code.hidden = !content;
      fileStatus.textContent = content ? "" : "This file is empty.";
    } catch (error) {
      if (!signal.aborted) fileStatus.textContent = requestError(error);
    }
  }

  filter.addEventListener("input", () => {
    offset = 0;
    listFiles();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const signal = startRequest();
    result.hidden = true;
    submit.disabled = true;
    try {
      repo = repositoryAddress(input.value);
      status.textContent = "Loading the default branch from GitHub…";
      const tree = await gitHubTree(repo, signal);
      if (signal.aborted) return;
      files = tree.files;
      offset = 0;
      selected = null;
      filter.value = "";
      code.textContent = "";
      code.hidden = true;
      fileTitle.textContent = "Choose a file to read";
      fileStatus.textContent = "";
      listFiles();
      status.replaceChildren(
        node("span", "", `${files.length} files up to 128 KiB · `),
      );
      const revision = node("a", "", `${repo} @ ${tree.revision.slice(0, 12)}`);
      revision.href = `https://github.com/${repo}/tree/${tree.revision}`;
      revision.target = "_blank";
      revision.rel = "noopener noreferrer";
      status.append(revision);
      if (tree.partial) status.append(" · Partial file list");
      result.hidden = false;
    } catch (error) {
      if (!signal.aborted) status.textContent = requestError(error);
    } finally {
      if (!signal.aborted) submit.disabled = false;
    }
  });
  return { panel, destroy: () => pending?.abort() };
}
