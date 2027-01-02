# AnisGuard

[Getting Started](#getting-started) · [Using AnisGuard](#using-anisguard) · [Learn How It Works](#learn-how-it-works) · [Developer Reference](#developer-reference)

## Getting Started

AnisGuard gives your AI coding assistant a way to search your project files and pick up earlier work. It runs the search locally and returns excerpts with source references. You still ask questions and review changes in your usual coding app.

### Install AnisGuard

| What you have | How to start |
|---|---|
| Windows release ZIP | Verify its SHA-256 against the release manifest. Extract it, run `Setup-AnisGuard.bat` in `AnisGuard-Release`, then open the AnisGuard shortcut. The full backend requires Python 3.11 or newer; the built-in PowerShell 5.1 backend supports a smaller set of operations. See [Windows installation and upgrades](WINDOWS_INSTALL_GUIDE.md). |
| Linux release archive | Extract `AnisGuard-Linux.tar.gz`, run `bash Setup-AnisGuard.sh` inside `AnisGuard-Release`, then open AnisGuard from the applications menu. Check the [Linux requirements and upgrade steps](LINUX_INSTALL_GUIDE.md) before using a prebuilt binary. |
| Linux source checkout | Install Python 3.11 or newer, GNU Make, Bash and a C++17 compiler. From the checkout, run `make build`, then `./scripts/linux/Workspace-Shield-Pro.sh --browser`. See [Linux source and desktop options](LINUX_INSTALL_GUIDE.md). |

On an existing installation, use the upgrade steps to preserve your settings and recovery records. macOS is not currently supported.

### Choose your project

1. Enter the exact project folder under **Project Folder**, then select **Scan**.
2. Select only that project. Choose **Deploy Shield** to see proposed changes before anything is applied.
3. Check the listed targets, apply the changes you approve, and keep the recovery receipt.

### Connect your AI app

For Codex or Antigravity, use the separate **MCP Client Adapter** review for the selected project. VS Code with GitHub Copilot uses its project-level binding. See [client setup and compatibility](ANISGUARD_CLIENT_HOST_BINDING.md) for instructions and which clients have managed setup.

Open a fresh chat in the intended project after configuring the client. Ask it to call AnisGuard's `begin_session` and `get_memory_status` tools and show the exact project path they report. A saved client entry or a running dashboard does not establish that the chat loaded the connection.

## Using AnisGuard

### Trace a change before you make it

Suppose you are changing how retries work. Start with a concrete question in your coding app:

> Find where `MAX_RETRIES` is set, where the retry loop uses it, and which test covers giving up. Show the file and line references before suggesting a change.

Replace `MAX_RETRIES` with a name from your project. If a result stops at a definition, ask for the caller or test and read the cited code before relying on the answer. Use **Focused** when you know the file or symbol and **Exploratory** when you need more room to follow related evidence.

### Pick up an earlier decision

Ask what was decided, where it was recorded, and whether the current code still agrees. An older record may explain why a previous approach was rejected without describing today's behavior.

At a useful stopping point, record a checkpoint with the decision, the files or checks that support it, and what remains unresolved. Keep credentials and raw conversation dumps out of memory. Checkpoints, the activity used to adapt search, and reviewed durable project knowledge are separate: learning an association does not turn it into a project fact.

### Save, apply and check settings

| Goal | Control |
|---|---|
| Keep preferences for later | **Save Choices** saves the workstation template. |
| Change one project | Review a deployment for that project, or use **Live apply to this project** for eligible settings when available. |
| See what took effect | With one project selected, open the saved/applied/running settings view and choose **Refresh Settings State**. Some changes, including the native worker's startup learning mode, require a new worker. |
| Reverse a supported change | Use its recovery receipt and review the proposed restoration. A changed target can require a fresh review rather than being overwritten. |

See [live settings](ANISGUARD_LIVE_SETTINGS.md) for coverage and backend limitations, and [everyday workflows and recovery](ANISGUARD_USER_PROCESSES.md) for the exact controls.

### Use the dashboard to inspect the project

Use [Project Map](PROJECT_FLOW_GUIDE.md) to orient yourself and the repository library to look up indexed source. [SourceLens](../tools/source-lens/README.md) provides deeper static inspection of selected source and, with optional local tools, compiled artifacts. If you coordinate multiple assistants, the optional [Liaison station and activity viewer](LIAISON_ACTIVITY_VIEWER.md) show their local coordination activity. These are separate from the basic search connection.

## Learn How It Works

### Search finds excerpts, not just filenames

AnisGuard checks the selected project's searchable files and the memory sources allowed by your settings. Exact words and file or symbol names are useful starting points. Depending on the search mode and the data available, the engine can also consider code relationships and learned file associations. Results are limited to an evidence budget; open the cited file when you need the surrounding code.

### A learned connection can find a file that keywords miss

In a controlled test project, a search for “orion destination” had a direct match in a resolver but did not return a separate route file. AnisGuard had seen the two files selected together in six training rounds using a different query, “bridge calibration.” After that, associative search returned the route file and reported the learned connection behind the result. Keyword-only search still did not return it.

In everyday terms: if you keep opening a resolver and a route file together, AnisGuard can learn that they belong together and bring the second file forward the next time one of them matches. The link comes from recorded activity in your project, not from retraining the coding assistant and not from guessing what a phrase means. The test shows that one learned link; it is not a measure of how well search handles questions worded differently from the code.

### Keep past decisions without treating them as current

A second controlled test asks for the current cache retention policy. The archive says the old policy was 365 days; the active source says 30 days. The current file ranks first. The older note still has a purpose: it explains the history rather than setting today's value.

| Where knowledge lives | What belongs there |
|---|---|
| Project foundation | The project's purpose and enduring constraints. This founding note is separate from the three memory tiers. |
| Core memory | Reviewed facts and standing project decisions. |
| Episodic memory | Recent investigations, decisions and checkpoints. |
| Archive | Older records that can be searched when the memory policy includes them. |
| Shared workstation memory | System and workflow guidance you choose to use across projects, not facts about another repository. |

### What stays local

AnisGuard's built-in indexing, retrieval and ranking updates run locally without calling a language model. The project's engine is bound to its repository; peer repositories require explicit read-only access. The coding assistant may send selected excerpts to its own provider according to that client's settings. Local retrieval is not a guarantee that the connected assistant works offline.

## Developer Reference

### How retrieval is implemented

The dashboard manages projects, settings and reviewed changes; the native `gem-core` process handles the main search and MCP connection. It binds operations to one repository scope and emits bounded evidence packets. A search can start with BM25 (ranking by term matches), augment candidates with indexed code relationships or HeLa file associations, and combine ranking signals. Learning can be off, read-only (use existing associations), or enabled for updates. The PDGD learner adjusts ranking weights from feedback; it does not train a language model.

See [architecture and algorithms](../ARCHITECTURE.md), the [source map](REPO_LAYOUT.md), the [retrieval relevance contract](ANISGUARD_RETRIEVAL_RELEVANCE.md), and the [capability register](ANISGUARD_CAPABILITIES.md) for current support and limits.

### Reproduce the examples

From a Linux source checkout:

```bash
make build
python3 scripts/evaluate_anisguard.py --binary ./gem-core
```

The [runner](../scripts/evaluate_anisguard.py) creates temporary repositories and calls the compiled engine over standard-input/output MCP. In its JSON output, `association_probe` compares associative retrieval before training, keyword retrieval after training, and read-only associative retrieval after training. `current-over-historical-conflict` in `retrieval.task_results` is the cache-policy fixture; its inputs and expected source are in the [gold set](../evaluation/relevance_gold_v1.json).

### Read the benchmark in context

The [benchmark report](../BENCHMARKS.md) separates file localization, code search, session recall and chronological learning. On a 60-issue SWE-bench Lite sample, the first result recovered an average of 40.0% of each issue's expected files with the tested V3 configuration (full-corpus FlyHash scan off), versus 26.7% for the BM25 baseline. An issue can have several expected files; this measures file retrieval, not whether an assistant solved the issues.

In a separate 62-commit replay, the combined learning setup moved mean reciprocal rank (higher rewards putting a relevant file nearer the top) from 0.2602 to 0.3750. That comparison measures the combined setup, not the independent contribution of its association graph. The report includes reproduction commands, settings and quality trade-offs.

A source trace explains what the implementation does. A fixture or benchmark measures behavior under its stated conditions. Neither establishes that a particular installed AI client loaded the correct engine or used the evidence in its answer. For those checks, see [client verification](ANISGUARD_CLIENT_HOST_BINDING.md), [answer groundedness](ANISGUARD_GROUNDEDNESS_EVAL.md) and the [verification harness](ANISGUARD_VERIFICATION_HARNESS.md).

### Build and maintain

- [Repository layout](REPO_LAYOUT.md) maps the dashboard, engine, libraries, hooks, test suites and release tooling.
- [Memory maintenance](ANISGUARD_MEMORY_MAINTENANCE.md) explains review, promotion, rotation and recovery.
- [Release model](RELEASE_MODEL.md) distinguishes source validation, packaged builds and fresh-client acceptance.
