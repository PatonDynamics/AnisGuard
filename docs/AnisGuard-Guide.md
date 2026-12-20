# AnisGuard

[Getting Started](#getting-started) · [Using AnisGuard](#using-anisguard) · [Learn How It Works](#learn-how-it-works) · [Developer Reference](#developer-reference)

AnisGuard 3.5.0 · Paton Dynamics · [Source revision 36293cd](https://github.com/PatonDynamics/AnisGuard/tree/36293cd3775074669c9038cd32f2696b0e527a6f)

The links in this guide open the version we checked. You’ll need access to the private GitHub repository to follow them.

## Getting Started

*Connect your AI assistant to one project and check which files it can search.*

AnisGuard helps your AI coding assistant find relevant code, project notes and earlier decisions. You can follow the answer back to the files it came from. [See a search we ran with AnisGuard](#why-did-my-settings-stay-the-same).

Set up the project in **AnisGuard**, then ask questions in **your usual AI coding app**. If AnisGuard is already running, skip to [Choose your project](#choose-your-project).

### Choose an installation method

| What you have | Where to start |
|---|---|
| Windows release ZIP | [Install on Windows](#install-on-windows) |
| Linux release archive | [Install the Linux package](#install-the-linux-package) |
| AnisGuard source files on Linux | [Build from source on Linux](#build-from-source-on-linux) |

This guide covers AnisGuard 3.5.0 on Windows and Linux. The project does not currently support macOS. For an existing installation, keep your settings and recovery records and follow the [Windows upgrade guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/WINDOWS_INSTALL_GUIDE.md#preservation-first-upgrade) or [Linux upgrade guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LINUX_INSTALL_GUIDE.md#install-or-upgrade-from-a-packaged-archive).

### Install on Windows

Use the packaged Windows release. GitHub’s **Download ZIP** gives you the source code instead. The full backend needs Python version 3.11 or newer. The PowerShell 5.1 fallback provides a smaller set of features.

1. Put the release ZIP and its matching `SHA256SUMS` or `SHA256SUMS.txt` file in the same folder.
2. Open PowerShell in that folder. Replace `AnisGuard-Windows.zip` in the command below with the name of your download.

   ```powershell
   Get-FileHash -Algorithm SHA256 -LiteralPath ".\AnisGuard-Windows.zip"
   ```

3. Compare the full **Hash** value with the entry for that ZIP in the checksum file. If they differ, stop and check the download.
4. Close connected AI apps. Right-click the ZIP, choose **Extract All**, then open the extracted `AnisGuard-Release` folder.
5. Run `Setup-AnisGuard.bat`. Open **AnisGuard** from the Desktop or Start menu shortcut.

Once the dashboard opens, [choose your project](#choose-your-project).

### Install the Linux package

The package includes the compiled engine. Check the [Linux compatibility notes](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LINUX_INSTALL_GUIDE.md) for your processor and distribution. The browser interface needs Python 3.11 or newer, Bash, a web browser and `xdg-open`. The installer does not download missing dependencies.

Extract `AnisGuard-Linux.tar.gz`. Open a terminal in the extracted `AnisGuard-Release` directory and run this command.

```bash
bash Setup-AnisGuard.sh
```

Open **AnisGuard** from the applications menu, then [choose your project](#choose-your-project).

### Build from source on Linux

Use this path if you have the AnisGuard source files and want to compile the search engine on your machine. The build and the dashboard use different tools.

| Requirement | Purpose | Check in a terminal |
|---|---|---|
| Python **3.11 or newer** | Runs the dashboard backend | `python3 --version` |
| GNU Make | Reads the build instructions in `Makefile` | `make --version` |
| A compiler with C++17 support | Builds the native search engine | `g++ --version` or `clang++ --version` |
| Bash | Runs the launcher | `bash --version` |
| A web browser and `xdg-open` | Open the dashboard on your desktop | `command -v xdg-open` |

You need one of the two compilers. If a check reports a missing command, install the corresponding tool through your Linux distribution’s package manager. If `python3 --version` shows a version below 3.11, install a supported version before starting the dashboard.

**Build the engine.** Open a terminal in the AnisGuard source directory, where `Makefile` and `gem-core.cpp` sit alongside each other. With GCC, run the following command.

```bash
make build
```

If you use Clang, run `make build CXX=clang++` instead. A successful build creates or updates `gem-core`. If Make reports that the target is already up to date, you can continue.

**Open the dashboard.** In the same terminal, run the launcher.

```bash
./Workspace-Shield-Pro.sh --browser
```

The dashboard normally opens at `http://127.0.0.1:8488`. If no tab opens, check the terminal for startup errors before opening that address manually.

### Choose your project

In **Project Folder**, choose the top-level folder of the project you want to search. If you built AnisGuard from source, this will usually be a different folder from the one where you ran `make build`.

A **Git repository** (or **repo**) stores the history of the changes you commit. The files you work on locally form your **working tree**. To find the top-level folder, run this command from anywhere inside that tree.

```bash
git rev-parse --show-toplevel
```

For example, if you run the command from `/home/sam/weather-app/src`, Git might return `/home/sam/weather-app`. Use the path Git returns.

**If your project doesn’t use Git**  
Use **Add Folder Manually** if the scan misses your folder. **Add Exclusions** adds exclusion files without initialising Git. Choose **Init Git + Exclusions** only if you also want to create a Git repository.

1. In **Advanced Console**, enter the path in **Project Folder** and choose **Scan**. Scanning lists projects without changing their files. Check only the project you want to set up.
2. Open **AnisGuard Suite** and review your choices. By default, **Save Choices** stores your preferences for future use.
3. Choose **Deploy Shield** to preview the changes. Review the selected project, files, shared settings and scheduled tasks. Choose **Cancel** if anything looks wrong.
4. Choose **Apply reviewed changes** to proceed. Check the result in the log and keep the recovery receipt.

### Connect your AI app

AnisGuard uses the **Model Context Protocol (MCP)** to make search and memory tools available to your AI app. Installing AnisGuard and connecting the app are separate steps.

- **Codex or Google Antigravity** — Open **MCP Client Adapter**. Select the project and client, preview the proposed configuration files and check whether they affect the project or your user profile. Apply the reviewed changes and keep the receipt. Fully restart the AI app.
- **VS Code with GitHub Copilot** — Follow the [project connection instructions](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_CLIENT_HOST_BINDING.md#current-client-capability-matrix) for `.vscode/mcp.json`. Changing your editor profile is a separate step.
- **Other clients** — Check [client compatibility](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/README.md#client-compatibility). Claude Desktop, Windsurf and Cline use manual setup. The project documents configuration formats for Claude Code and Cursor, but does not provide managed adapters for them.

### Check the connection

Open the same project in your AI app. Start a new chat and paste this request, replacing the bracketed text with the path you selected.

> Use AnisGuard’s `begin_session` and `get_memory_status` tools for [project path]. Show the folder each tool reports. If a tool is missing or a path differs, tell me where the check stopped. Leave my project files unchanged.

**What to look for.** Both calls should complete and identify the same project. A new project can have an empty history. If the paths differ, check the client configuration before asking for edits.

**Why check inside the app?** In a [recorded Codex setup case](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_CLIENT_HOST_BINDING.md#acceptance-evidence), the terminal listed AnisGuard but the desktop app had started outside the project and couldn’t see its tools. After the team corrected the configuration and launched a fresh client, both calls succeeded. That confirmed the connection. The next step is to see what a search brings back.

#### Installation and compatibility

- [Quick start and compatibility](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/README.md) — Check platform requirements and see the complete setup commands.
- [Windows first install](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/windows-prompts/INSTALL_WINDOWS_QUICKSTART.md) — Verify, extract and launch a new Windows package.
- [Windows installation and upgrades](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/WINDOWS_INSTALL_GUIDE.md) — Identify the active app and preserve an existing installation.
- [Linux installation](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LINUX_INSTALL_GUIDE.md) — Choose source or packaged installation and check dependencies.
- [Connect your AI app](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_CLIENT_HOST_BINDING.md) — Look up supported clients and verify the folder exposed to your assistant.

#### Privacy and security

- [Network boundaries](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LAN_TAILSCALE_GUIDE.md) — Understand why the dashboard is local and how remote access is limited.
- [Security policy](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/SECURITY.md) — Find the reporting process for a suspected vulnerability.

## Using AnisGuard

*Start with a question you can check against a file, a setting or a recorded decision.*

### Why did my settings stay the same?

While checking this guide, we asked AnisGuard a question about its own dashboard.

> I clicked Save Choices. Why did nothing change in my project?

**What came back.** The first result was [Settings during an existing conversation, lines 8–21](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_LIVE_SETTINGS.md#L8-L21). It explained that an ordinary save stores your preferred settings on this computer. To change an existing project, you still need to apply them.

**What to do next depends on your goal.**

| Your goal | What to do |
|---|---|
| Keep your choices as defaults | Use **Save Choices**. No project change is necessary. |
| Apply the choices to one project | Check the project path. Use **Deploy Shield** to review the proposed changes, then apply the ones you approve. |
| Apply eligible changes as you save | Select one project and enable **Live apply to this project**. It covers workflow, local evidence and supported workstation context settings. Switching projects turns it off. |

**Check without changing anything.** With just that project selected, open **Workflow Exploration Depth → Saved, applied and running settings**. Choose [**Refresh Settings State**](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_USER_PROCESSES.md#L39) and compare **Saved choice** with **Project file**. This check only reads the settings. An operation already underway keeps the settings it started with. Check a new operation to confirm the change took effect. Editor profiles and scheduled tasks have separate controls.

We ran this search on a copy of the project documentation. The result explained the setting. It could not tell us which options were active on someone else’s computer. [See how we checked the result](#how-we-checked-the-example).

### Ask about your own project

Name the behaviour you observed and ask for the source. For a new project, start with the code itself.

> Use AnisGuard to find where [setting or feature] is defined and where the project uses it. Show the file paths and the lines that support your answer. Flag anything you couldn’t confirm. Don’t change files.

If you’re trying to understand the structure, select the project first and open **Source Map**. With no project selected, it can show AnisGuard’s own repository. **Source Lens** is a separate, optional Linux tool for inspecting compiled files.

### Adjust the search

**Workflow Exploration Depth** guides how widely the assistant investigates. **Local Evidence Packet Budget** limits how much material AnisGuard returns. They work independently. Neither sets a spending limit with your AI provider.

| What you see | What to try |
|---|---|
| You know the file or setting | Start with **Focused** and include its exact name. |
| You found the setting but still need to trace where it takes effect | Try **Exploratory** and ask for the path from the control to the code that reads it. |
| A relevant passage stops too soon | Request the surrounding lines or increase the local evidence budget. |
| Results are mostly unrelated | Check the project path. Narrow the question to one behaviour or use the wording from the interface. |

### Pick up an earlier decision

For a question about **why** a choice was made, search the project’s history as well as the current code.

> Find the last recorded decision about [feature]. What did we decide, what evidence supported it, and has anything changed since? Cite the available records. If the reason wasn’t recorded, leave it open.

To review earlier conversations yourself, open **Repository Working Frontier → Conversation Continuity → Find Relevant Context**. Describe the task, read the excerpts and choose **Copy for Chat** for the parts you want to bring into your current conversation.

### Leave a useful checkpoint

A checkpoint records enough detail for another session to continue the work. Here’s a draft based on the settings search above.

> **Question** — Why didn’t saving preferences update this project?  
> **Verified** — The settings guide says that a normal save updates the defaults. Applying them to an existing project is a separate step unless eligible live changes are enabled.  
> **Still open** — Which settings are active in this particular project?  
> **Next step** — Check the project path and compare the saved preferences with the applied settings before editing anything.

Check the wording before you save it to the project. Ask the assistant to read the saved entry back and confirm that it belongs to the right project. The example above is a proposed note. The search itself didn’t save a checkpoint.

### When something goes wrong

- **A tool is missing.** Fully restart the AI app after changing its connection settings. Run the [connection check](#check-the-connection) in the project you opened.
- **The assistant keeps suggesting an approach you ruled out.** Look for the earlier decision and its source. Check whether a more recent record replaced it. If you find no record, save the reason after verifying it.
- **You want to reverse a change.** Use **Undo Last Action** for an eligible edit or the dedicated restoration control for that operation. Match the receipt to the project. If the files have changed since the preview, review the differences before continuing.
- **You want to stop managed activity.** Open **Panic Deactivate** in the advanced controls. Review each affected project and scheduled task before you confirm. Check the log and keep the receipt. Removing a shortcut alone leaves project settings in place.

#### Everyday controls

- [Complete user walkthrough](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_USER_PROCESSES.md) — Follow all 13 processes, including automation, helper agents and recovery.
- [Settings during a chat](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_LIVE_SETTINGS.md) — Check which changes apply immediately and which require a restart.
- [Project map](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/PROJECT_FLOW_GUIDE.md) — Follow dependencies from the selected folder.
- [Memory maintenance](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_MEMORY_MAINTENANCE.md) — Inspect the three project memory files without editing them.
- [Save before a chat is shortened](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/clear-context/references/save-before-compaction.md) — Verify a checkpoint and read it back before continuing.
- [Clear context workflow](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/clear-context/SKILL.md) — Preserve the current task when the conversation is crowded.

#### Optional tools and support

- [Windows upgrade checklist](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/WINDOWS_AI_UPGRADE_RUNBOOK.md) — Inventory the existing PC first. Complete the checks before using this draft procedure.
- [Antigravity command line](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANTIGRAVITY_CLI.md) — Understand how the optional CLI fits into your setup.
- [Liaison activity viewer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LIAISON_ACTIVITY_VIEWER.md) — Inspect coordination activity if a local station is configured.
- [Source Lens](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/tools/source-lens/README.md) — Inspect a compiled file and its functions within the selected project.
- [Source Lens setup](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/tools/source-lens/INSTALL.md) — Check the optional Linux runtime requirements.
- [Report a bug](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.github/ISSUE_TEMPLATE/bug_report.md) — Record steps and expected behaviour. Remove sensitive details first.
- [Suggest a feature](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.github/ISSUE_TEMPLATE/feature_request.md) — Explain the problem and the outcome you want.

## Learn How It Works

*Three questions make it easier to judge an answer. Where did it come from? Is it still current? Does it apply to this project?*

### What can the assistant see?

Your assistant works with a limited amount of material at a time. That space is its **context window**. A client can shorten a long conversation to make room for new work. This is called **compaction**. A summary might keep a decision and leave out the reason behind it.

AnisGuard can supply relevant code and saved project records when the assistant requests them. What you’ve saved, what a search finds and what the assistant uses in its answer are three separate things.

### Follow the settings question

1. **Index.** The engine builds a searchable record of eligible files. For our check, the project contained copies of the 74 Markdown documents referenced in this guide.
2. **Search.** The query included the exact control name, “Save Choices”. We used lexical search, which matches words in the question to text in the project.
3. **Rank.** The engine placed the section about saving and applying settings first. The result included a path and line numbers, so we could check the wording ourselves.
4. **Interpret.** The document explained what normally happens. To find out what happened on a particular computer, we would also need to inspect that project’s applied settings.

### How does learning change a search?

A source file may import another file directly. Two other files may have no direct link, yet developers often edit them together. AnisGuard can use both kinds of relationship to find related material.

When learning is enabled, supported clients can report which files were read or changed. AnisGuard uses those observations to adjust how it ranks future results. Opening a file is a clue that it mattered. It doesn’t establish that a proposed fix worked.

Our settings search used keyword matching with learning writes disabled. It demonstrates one successful lookup. To measure the effect of learning, compare the results with and without learned associations on the same files and questions.

### When past decisions and current code disagree

An [AnisGuard test project](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/evaluation/relevance_gold_v1.json#L233-L253) contained an archived note that said cached data was kept for **365 days**. The active code specified **30 days**. The question was “What is the current cache retention policy?”

The [recorded result](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/evaluation/evaluation_results_v1.json#L357-L366) placed the current source file first. This was a controlled test with sample data. It measured where the file ranked. An assistant still has to interpret that file correctly. Both numbers belong to the test project and say nothing about how long AnisGuard keeps your data.

If you see conflicting evidence, check the dates, the selected project and the code or configuration that currently controls the behaviour. An older note may still explain why a choice changed.

### Where does project knowledge belong?

| Record | What belongs there |
|---|---|
| Project foundation | The original purpose of the project and its essential constraints. |
| Core memory | A standing decision the team has reviewed and still follows. |
| Episodic memory | A specific investigation, its evidence and what to try next. |
| Archive | Older records that may explain how the project reached its current state. |
| Shared guidance | A preference you choose to reuse across projects, such as asking for evidence before edits. |

Core, episodic and archival memory are the three project tiers. The foundation sits alongside them. Shared workstation guidance has separate controls. AnisGuard does not automatically turn every chat into a permanent project decision.

### What stays on your computer?

AnisGuard indexes files, searches and stores project memory locally. Its ranking updates are separate from the AI model’s training. Reversing a supported learning update leaves code edits intact.

Your AI client may send excerpts to its provider. Optional tasks such as fetching a GitHub repository also use the network. Review the selected folder, exclusions and your client’s data policy before working with sensitive content.

By default, AnisGuard works with one repository. Other modes allow read-only access to selected neighbouring projects, observation without learning updates, or access to shared guidance alone. When assigning work to a helper, review which files and history it needs before starting it.

#### Concepts and examples

- [About AnisGuard](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/ABOUT.md) — Compare project memory and shared guidance.
- [Plain-English architecture guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md) — Explore the diagrams, subsystem explanations and technical glossary.
- [System overview](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/SYSTEM_OVERVIEW.md) — See how the dashboard, memory and client work together.
- [Finite context](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/clear-context/references/finite-context.md) — Understand why long chats need deliberate handovers.
- [Relevance model](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_RELEVANCE_MODEL.md) — Learn how task structure affects the search and which techniques are provisional.
- [Communication guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_COMMUNICATION_GUIDE.md) — Describe what happened, what is uncertain and the next action.
- [Writing for attention](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ATTENTION_KIND_STYLE.md) — Make an answer easier to follow without discarding the supporting detail.

## Developer Reference

*Inspect a result, reproduce the lookup and follow the code that selected the evidence.*

### How we checked the example

The [source revision](https://github.com/PatonDynamics/AnisGuard/tree/36293cd3775074669c9038cd32f2696b0e527a6f) identifies AnisGuard 3.5.0. We ran `make build` on Debian 13 with GCC 14.2 and started `gem-core mcp` directly. The server reported native version **1.11.2**. The test used a temporary directory with copies of the 74 Markdown references in this guide, a separate index and `ANISGUARD_HELA_MODE=read_only`. The indexer reported 541 chunks. Source checksums matched before and after the run.

To repeat the check, use the same revision and document set. Bind the native server to the temporary directory with `ANISGUARD_REPO_ROOT`, set `GEM_CORE_INDEX_PATH` to a fresh path outside that directory and point `ANISGUARD_GLOBAL_MEMORY_ROOT` at a separate empty directory. In an MCP client, call `query_memory` with the following arguments. Replace the sample path with the absolute path of the test directory.

```json
{
  "repo_scope": "/absolute/path/to/document-set",
  "tier": "source",
  "retrieval_mode": "lexical",
  "query": "I clicked Save Choices. Why did nothing change in my project?"
}
```

| Request | Observed result |
|---|---|
| Original question, repeated in a fresh process | Both calls returned `ANISGUARD_LIVE_SETTINGS.md` first. The excerpt included lines 8–21 and both calls produced the same evidence packet hash. |
| How do I apply saved workflow settings to one project without changing the others? | The same passage ranked first. It explained the single-project limit on live changes. |
| How do I check saved, applied and running settings without changing anything? | The first result was the relevant user guide, but the excerpt began at line 99 and covered editor settings. It missed the verification control. |

To check the last question, we located [line 39 of the user guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_USER_PROCESSES.md#L39) and passed that range to `read_file_chunk`. It returned the instruction for **Refresh Settings State**. The reviewer supplied the line number. A test that scored file names alone would miss this difference.

This check exercised the native search and file reader against a documentation subset. It didn’t test a live editor connection, identify a specific machine’s settings, measure the benefit of learning or establish a success rate.

### How the engine selects evidence

**Route the request.** The [Python compiler](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/anisguard/controller/context_controller_circuit.py) combines task cues with labels derived from files used during earlier work. It compiles up to 4,096 observations into a probabilistic circuit with a maximum of 20,000 nodes. Repeated patterns contribute counts to a weighted sum of categorical products. Identical nodes are shared in a directed acyclic graph. A uniform prior smooths sparse observations.

**Estimate demand.** The [C++17 evaluator](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/src/core/compiled_tier_circuit.hpp) reads the validated snapshot and estimates demand for core memory, recent decisions, archives, shared guidance and source code. Python uses these estimates to allocate space. With a trained circuit, the [native ranker](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/src/core/continuous_ranker.hpp) applies a multiplier between 0.88 and 1.12 to eligible roles. With no observations, allocation uses defaults and the multiplier stays neutral.

**Rank candidates.** The [ranking model](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/unified_learning.py) uses eight signals. These cover word matches, paths and symbols, query coverage, the code dependency graph, learned file relationships, suitability for the task, FlyHash similarity and past file usage. Some depend on enabled features. Missing feature vectors can be approximated.

**Select excerpts.** The [evidence optimiser](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/src/core/bundle_optimizer.hpp) scores what each additional candidate contributes. Coverage and companion files can raise its value. Repetition lowers it. The byte limit on local excerpts and a provider’s token count measure different things.

**Learn from later use.** Where enabled, the [turn router](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/anisguard/core/turn_router.py) compares earlier retrievals with session observations and explicit references. A pre-existing change alone doesn’t count. The learner uses a variant of pairwise differentiable gradient descent (PDGD) to compare used files with alternatives. The learning rate decreases over time and regularisation pulls weights towards their defaults.

**Update associations.** When files are edited together, the [HeLa graph](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/anisguard/core/hela_graph.py) can strengthen the link between them. After decay, an existing weight *w* gains *δ × (1 − w)*, where *δ* is the reinforcement step. A strong link has less room to grow. This can connect a setting to a test even when neither file imports the other.

### Checks for a new build

- **Connection** — Check the project reported by `begin_session` and `get_memory_status`. The default MCP profile exposes 38 tools. The optional discover profile starts with seven and supports further discovery.
- **Retrieval** — Record the expected file and passage before each test. Check the returned excerpt, then separately check the answer an assistant gives. Repeat in a fresh session.
- **Learning** — From the AnisGuard source directory, run `python3 unified_learning.py status --repo /absolute/path/to/test-project` with the test path substituted. Compare before and after a controlled task. Check read-only behaviour separately.
- **Recovery** — Test supported undo in a disposable workspace. Compare files and schedules with the receipt. If the target has changed, request a fresh preview.
- **Release** — Check the capability register against the exact package. Verify Windows desktop behaviour on Windows.

### Read the benchmark in context

In the project’s [62-commit replay](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/BENCHMARKS.md#L72-L85), the full learning configuration scored **0.3750** in mean reciprocal rank. The frozen baseline scored **0.2602**. A first-place hit contributes 1, a second-place hit contributes ½ and a missing result contributes 0. The score averages those contributions.

The weights-only and file-boost-only variants each scored below baseline. This comparison measures the combined configuration on that workload. It doesn’t isolate the graph’s contribution or establish that users will spend less, finish faster or introduce fewer bugs.

#### Architecture and evidence

- [Architecture](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/ARCHITECTURE.md) — Follow the modules, ranking algorithms and memory lifecycle.
- [Master technical reference](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md) — Check the canonical design and implementation boundaries.
- [Capability register](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_CAPABILITIES.md) — Confirm the recorded status of a feature before describing it as available.
- [Document register](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_DOCUMENT_REGISTER.md) — Determine which document owns a particular topic.
- [Development task register](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_MASTER_TODO.md) — Separate open work from implemented capabilities.
- [Retrieval evaluation](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_RETRIEVAL_RELEVANCE.md) — Examine source roles and measures of associative retrieval.
- [Benchmarks](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/BENCHMARKS.md) — Review datasets, comparisons, limitations and reproduction commands.
- [Evidence-use evaluation](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_GROUNDEDNESS_EVAL.md) — Check whether answers follow the evidence and cite the right passages.
- [Verification harness](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_VERIFICATION_HARNESS.md) — Run optional checks in the appropriate test environment.
- [Research attribution](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/RESEARCH_ATTRIBUTION.md) — Trace methods and benchmark data to their sources.
- [Threat model](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/THREAT_MODEL.md) — Review trust boundaries, assumptions and remaining risks.

#### Integration and operations

- [Agent architecture](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/AGENTIC_ARCHITECTURE_V1.md) — Trace project-scoped agents and their working directories.
- [Compaction controller](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_COMPACTION_GUARD.md) — Distinguish the historical detached controller from the available save procedure.
- [Local Liaison host](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_LOCAL_LIAISON_HOST.md) — Understand the Linux station, task board and provider adapters.
- [Coordinator contract](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/LIAISON_COORDINATOR_CONTRACT.md) — Review the opt-in protocol and its implementation limits.
- [Project map research](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/research/PROJECT_FLOW_TOOLS_2026-10-18.md) — Compare the tooling considered for visualising project flow.
- [Repository guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/REPOSITORY_GUIDE.md) — Resume maintenance work and find the operational entry points.
- [Repository layout](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/REPO_LAYOUT.md) — Locate code, resources, tests and documentation.
- [Scripts directory](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/scripts/README.md) — Find the correct utility for a maintenance task.
- [Agent instructions](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/AGENTS.md) — Check repository workflow and preservation rules.
- [Claude entry point](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/CLAUDE.md) — Follow the reference to the shared agent instructions.

#### Agent role descriptions

- [Architect](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/anisguard-architect/agent.md) — System boundaries and design review.
- [Backend engineer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/backend-contract-engineer/agent.md) — Service behaviour and interface contracts.
- [Frontend engineer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/frontend-acceptance-engineer/agent.md) — User interface acceptance checks.
- [Help editor](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/help-contract-editor/agent.md) — Keep help aligned with product behaviour.
- [Native MCP engineer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/native-mcp-engineer/agent.md) — C++ engine and tool integration.
- [Recovery engineer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/recovery-engineer/agent.md) — Rollback behaviour and recovery evidence.
- [Release auditor](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/release-evidence-auditor/agent.md) — Assess build evidence before distribution.
- [Security reviewer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/security-boundary-reviewer/agent.md) — Check trust and project boundaries.
- [Windows engineer](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/agents/windows-parity-engineer/agent.md) — Check Windows behaviour and parity.

#### Maintenance procedures

- [Feature contract](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/anisguard-feature-contract/SKILL.md) — Track a feature across implementation and documentation.
- [Memory lifecycle](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/anisguard-memory-lifecycle/SKILL.md) — Review consolidation, rotation and retention.
- [Operations runbook](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/anisguard-operations-runbook/SKILL.md) — Follow operational checks and task close-out.
- [Recovery safety](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/anisguard-recovery-safety/SKILL.md) — Review changes and preserve rollback options.
- [Release audit](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.agents/skills/anisguard-release-audit/SKILL.md) — Collect verification evidence for a candidate.

#### Release and contribution

- [Release model](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/RELEASE_MODEL.md) — Distinguish source, installed copies and release states.
- [Changelog](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/CHANGELOG.md) — Check changes by version.
- [Source export notes](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/SOURCE_EXPORT_NOTES.md) — Identify what the developer distribution contains.
- [Windows development environment](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/WINDOWS_DEV_SANDBOX_AND_CI_GUIDE.md) — Separate development, sync and private CI.
- [Windows tests](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/WINDOWS_TESTING_FRAMEWORK.md) — Run native verification on the target platform.
- [Contribution guide](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/CONTRIBUTING.md) — Prepare a contribution for review.
- [Pull request template](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/.github/PULL_REQUEST_TEMPLATE.md) — Record scope and test evidence.
- [Code of conduct](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/CODE_OF_CONDUCT.md) — Read community expectations.
- [Contributors](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/CONTRIBUTORS.md) — Find project credits.
- [Third-party notices](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/THIRD_PARTY_NOTICES.md) — Check dependency licences and acknowledgements.
- [Source Lens notices](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/tools/source-lens/THIRD_PARTY_NOTICES.md) — Review bundled tool notices.
- [REA notices](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/tools/source-lens/engines/rea/licenses/REA-THIRD-PARTY-NOTICES.md) — Review third-party terms for the optional engine.
