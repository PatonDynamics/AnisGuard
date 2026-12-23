# AnisGuard 3.5.0

[![AnisGuard CI](https://github.com/PatonDynamics/AnisGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/PatonDynamics/AnisGuard/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**Adaptive learning and persistent memory for AI-assisted development.**

AnisGuard gives your coding assistant local search across your project files and recorded decisions. Ask where a setting takes effect, which test covers it, or why an earlier approach was rejected. AnisGuard returns excerpts with source references so you can check the answer against the project.

When learning is enabled, AnisGuard can use project activity and feedback to improve what it brings back, without retraining your coding assistant.

[Start with the user guide](docs/AnisGuard-Guide.md) for setup, everyday workflows and reproducible examples. For offline search within the guide, open [the HTML edition](docs/AnisGuard-Guide.html) from a local copy of this repository so its reference links can open the accompanying files.

## What AnisGuard does

| Feature | What it means for you |
|---|---|
| **Persistent memory** | Retains project knowledge, decisions and development history across sessions. |
| **Adaptive learning** | Learns from your development activity to refine future searches. |
| **Code search** | Returns source excerpts and can surface related files through indexed relationships. |
| **Context management** | Controls how much information is retrieved for each task. |
| **Historical recall** | Searches recorded decisions and archived checkpoints when included in the selected memory policy. |
| **Project isolation** | Keeps individual projects separate unless you choose to connect them. |
| **Reversible learning** | Allows you to inspect and reverse learned adjustments. |
| **Safety controls** | Lets you preview, approve and reverse supported configuration changes. |

## How it works

1. **Connect** — Select your project and connect a compatible AI coding assistant.
2. **Index** — AnisGuard maps your codebase and organises existing project knowledge.
3. **Learn** — It observes development activity and builds associations between related files.
4. **Retrieve** — It supplies relevant code and historical information according to your configured limits.
5. **Adapt** — It updates retrieval behaviour as your project develops.

## Under the hood

The native engine handles search and retrieval; the dashboard, project hooks and helper modules connect it to your workflow.

- **Native C++17 engine** for code indexing, search and retrieval.
- **Compiled tier circuit** for ranking which memory tiers to consult for a request.
- **Online learning-to-rank (PDGD)** for adapting search relevance.
- **HeLa associative memory** for learning relationships between files.
- **Graph-based analysis** for understanding code structure and dependencies.
- **Adaptive context allocation** for managing the amount of information returned.
- **Tiered memory storage** for permanent knowledge, recent activity and archived history.

Local indexing and retrieval require no additional language model calls, dedicated GPU, Docker installation or external vector database.

## Privacy and control

AnisGuard performs indexing, memory management, learning and code searches locally on your computer. The dashboard runs on your machine at `127.0.0.1`.

You choose which projects it can access, how deeply it searches and how much information it retrieves.

Your connected AI assistant remains responsible for any information it sends to its own model provider.

## Getting started

- [Linux installation](docs/LINUX_INSTALL_GUIDE.md) · [Windows installation](docs/WINDOWS_INSTALL_GUIDE.md) · [Quick Start](#quick-start)
- [Client compatibility](#client-compatibility) · [Connecting your AI assistant](docs/ANISGUARD_CLIENT_HOST_BINDING.md)
- [Architecture and algorithms](ARCHITECTURE.md) · [Plain-English guide](docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md)
- [Capabilities](docs/ANISGUARD_CAPABILITIES.md) · [Benchmarks](BENCHMARKS.md)

**Developed by Paton Dynamics · Apache 2.0 Licence**

---

## Quick Start

1. **Check your prerequisites.**
   - **Linux (source build):** Python 3.11+, `make`, a C++17 compiler (`g++` or `clang++`), Bash, and a browser. The core server and hooks need only the Python standard library; optional native desktop window (`pywebview`) and Python MCP reference gateway extras are in `requirements.txt`.
   - **Windows:** Use a packaged Windows release ZIP (no compiler required). Python 3.11+ enables the full backend; the built-in PowerShell 5.1 fallback runs without Python with a documented reduced feature set.
   - **macOS:** Not currently supported or tested in CI.

2. **Build and launch.**
   - **Linux (fresh clone — also recommended on Ubuntu 22.04 / Debian 12 / older glibc):**
     ```bash
     # Compile the native C++17 engine (use CXX=clang++ for Clang)
     make build

     # Launch in your browser (http://127.0.0.1:8488) or native desktop window
     ./Workspace-Shield-Pro.sh --browser
     ./Workspace-Shield-Pro.sh --app
     ```
     *(Prebuilt x86-64 Linux binaries target `GLIBC >= 2.38`, e.g., Ubuntu 24.04+. On older distros or ARM64, `make build` compiles natively in seconds.)*

   - **Windows (packaged release ZIP):**
     Download a release ZIP (`AnisGuard-Windows-*.zip`, not GitHub's source ZIP) and verify its hash against `SHA256SUMS`:
     ```powershell
     Get-FileHash -Algorithm SHA256 .\AnisGuard-Windows.zip
     ```
     Close connected AI clients, extract the archive, open `AnisGuard-Release`, and run `Setup-AnisGuard.bat`. Then launch via the **AnisGuard** desktop shortcut. See [Windows installation and upgrade](docs/WINDOWS_INSTALL_GUIDE.md).

   - **Optional Antigravity 2.0 drop-in plugin (side-pane MCP App):**
     ```bash
     python3 plugins/anisguard-antigravity/install_plugin.py preview
     python3 plugins/anisguard-antigravity/install_plugin.py apply
     ```
     Reload or restart Antigravity after installing or upgrading plugins or native binaries.

3. **Connect one project.**
   Enter your project's exact folder under **PROJECT FOLDER**, click **SCAN**, and select only that repository. Click **DEPLOY SHIELD** to preview exact file and schedule diffs before choosing **Apply reviewed changes**. For Codex or Google Antigravity, review the separate **MCP CLIENT ADAPTER** preview, restart your client, and verify `begin_session` and `get_memory_status` report your exact project. See [Client host binding](docs/ANISGUARD_CLIENT_HOST_BINDING.md).

### Uninstall or Disconnect

Every managed change is previewed and hash-bound so you can reverse it cleanly without deleting your repository, memory, or user files:

- **In the UI:** Open **ADVANCED → PANIC DEACTIVATE**, review the listed project files and schedules, and confirm. Keep the printed recovery receipt path.
- **Linux CLI:** Run `./Remove-Shield.sh -t /absolute/project -d --plan-file "$plan"` where `$plan` is a new `<32-hex-chars>.json` path under `~/.anisguard/scheduler-reviews-v1/`. After reviewing the preview (before `valid_until`), repeat with `--apply <PREVIEW_ID>` instead of `-d`.
- **Windows PowerShell:** From your installed AnisGuard folder, run `powershell.exe -ExecutionPolicy Bypass -NoProfile -File .\Remove-Shield.ps1 -TargetDirectory 'C:\path\to\project'` (add `-DryRun` to preview only).

App binaries, desktop shortcuts (`./Create-Desktop-Shortcuts.sh -r`), and user-level client configs are removed separately. See [Linux installation & removal](docs/LINUX_INSTALL_GUIDE.md), [Windows installation & cleanup](docs/WINDOWS_INSTALL_GUIDE.md), and [Using AnisGuard](docs/ANISGUARD_USER_PROCESSES.md).

---

## Choosing Your MCP Tool Profile (Full vs. Discover)

Every MCP client sends the active server's tool definitions to the AI model on **every prompt**. AnisGuard gives you the choice of two profiles on the exact same `gem-core` binary:

| Profile | Tools exposed upfront | Schema size | Best for |
| :--- | :---: | :---: | :--- |
| **`full`** *(default)* | All `38` tools | `~25 KB` | Direct one-step access to every tool (memory, HeLa consolidation, Repository Library, Liaison, Settings, Global memory) or clients that prefer flat tool catalogs. |
| **`discover`** *(opt-in via `ANISGUARD_MCP_PROFILE=discover` or `--mcp-profile discover`)* | `7` tools (`5` core + `2` discovery) | `~9 KB` *(>60% smaller)* | Everyday coding on tighter context windows or setups running multiple MCP servers. Pins `query_memory`, `record_memory_checkpoint`, `get_memory_status`, `begin_session`, and `execute_context_flow`, while `discover_anisguard_tools` + `invoke_anisguard_tool` keep **all 38 tools reachable on demand**. |

Example manual MCP entry (bind one canonical repository per server; omit `ANISGUARD_MCP_PROFILE` to use all 38 tools upfront, or keep `"discover"` for the compact 7-tool footprint):

```json
{
  "mcpServers": {
    "anisguard-my-repo": {
      "command": "/abs/path/to/AnisGuard/gem-core",
      "args": ["mcp"],
      "env": {
        "ANISGUARD_REPO_ROOT": "/abs/path/to/your-repo",
        "GEM_CORE_INDEX_PATH": "/abs/path/to/your-repo/.agents/anisguard-index.bin",
        "ANISGUARD_MCP_PROFILE": "discover"
      }
    }
  }
}
```

---

## Client Compatibility

| Client | Support level in v3.5.0 |
| :--- | :--- |
| **Google Antigravity, Codex** | Managed project and user-level adapters (preview, hash-bound apply, reverse) plus Antigravity side-pane plugin. Restart client and verify target scope. |
| **VS Code / GitHub Copilot** | Project-level `.vscode/mcp.json` binding supported; user-level profile optimization is separate and explicitly reviewed. |
| **Claude Code** | Managed project adapter (preview, hash-bound apply, reverse) for `.mcp.json`. On Linux it also adds activity capture, compaction snapshots and save prompts; a sealed Linux runtime adds startup context. Restart Claude Code and approve the project server. |
| **Cursor** | Configuration format is documented in the capability matrix; a dedicated managed adapter is not yet built. |
| **Claude Desktop, Windsurf, Cline** | Manual stdio MCP configuration via `gem-core mcp` above; verify returned `repo_scope` before relying on it. |

---

## How Is AnisGuard Different from Plain MCP Memory Servers?

Plain MCP memory servers mostly store and fetch flat notes. AnisGuard combines four local layers inside a single C++17 binary (`gem-core`) and stdlib Python console:

- **Repository code search + memory together:** Ranks source files and saved decisions using BM25F field scoring, AST import/test graph PageRank, near-duplicate filtering, and optional static embeddings — without Docker, vector databases, or cloud indexing.
- **3 + 3 memory tiers (plus foundation & cold archive):** Each repository keeps three tiers — durable facts (`core_memory.md`), recent causal checkpoints (`episodic_memory.md`), and rotated history (`archival_memory.md`, compressible into Zstd cold archive) — anchored by a small founding note (`project_genesis.md`). Optional shared workstation tiers (`~/.anisguard/memory/global/`) stay separate and require explicit attestation to modify.
- **Adaptive LOD (level of detail):** Fits startup briefings and retrieval packets into your chosen byte budget (from a compact index up to fuller code/decision blocks) while keeping static prefix order deterministic across turns.
- **Preview-before-apply & hash-bound undo:** Every managed config, hook, or memory transition previews exact changes, records a SHA-256 preimage receipt, writes atomically, and refuses to undo if a file changed afterward.

For algorithms, ranking weights (HeLa co-activation, 8-float PDGD, SWAR FlyHash), and module layout, see [ARCHITECTURE.md](ARCHITECTURE.md), [ABOUT.md](ABOUT.md), and [docs/REPO_LAYOUT.md](docs/REPO_LAYOUT.md).

---

## What Uses the Network?

- **Always offline:** Local indexing, code search, memory retrieval, checkpointing, and the loopback-only dashboard (`127.0.0.1:8488`).
- **Only when you explicitly trigger optional features:** Mapping or shallow-cloning a public GitHub repository (sends `owner/repo` and file requests to GitHub), downloading optional local embedding weights, or running approved provider tasks/quota checks.
- **Your AI coding client:** Whatever code excerpts your coding assistant requests from AnisGuard are sent by that client to its own model provider under your provider's policy. See [SECURITY.md](SECURITY.md) and [THREAT_MODEL.md](THREAT_MODEL.md).

---

## How Well Does Search Work?

On a 60-issue sample of `SWE-bench_Lite` across 12 real open-source repositories (CPU-only Linux, zero LLM calls during indexing or retrieval), AnisGuard (`ANISGUARD_V3_FLYHASH=0`, full-corpus scan off) ranked the first gold-patch file higher than both Pure BM25 and Repo-Map: **MRR `0.4686`** vs. `0.3567` (BM25) and `0.3655` (Repo-Map), and **Recall@1 `40.0%`** vs. `26.7%` and `23.3%`. **Recall@5 (`55.0%`)** matched Repo-Map and beat BM25 (`46.7%`), while **Recall@10 (`60.0%`)** trailed Repo-Map (`61.7%`) by `1.7 pp` because AnisGuard packs bounded source blocks rather than bare filename lists.

This benchmark measures file localization (not end-to-end issue resolution) on a modest sample. Full ablation tables, exact row-level p-values, confidence intervals, `CoSQA`, `LongMemEval_S`, and prequential online-learning results are in [BENCHMARKS.md](BENCHMARKS.md).

<details>
<summary>Technical notes: component versions, verification commands, and memory lifecycle CLIs</summary>

- **Component versions (`3.5.0` product release):** Native `gem-core` MCP server reports `1.11.2`; Python reference gateway (`mcp_server.py`) reports `1.9.0` (MCP protocol `2024-11-05`); `@local/source-lens` reports `0.3.0`. These are internal component wire versions, not separate AnisGuard releases.
- **Reviewed memory lifecycle CLIs:** Conversation insight candidates are **never promoted automatically** into durable memory. Inspect the preview commands with:
  ```bash
  python3 conversation_insights.py preview --help
  python3 working_set.py preview-expire --help
  python3 working_set.py propose-checkpoint --help
  python3 memory_lifecycle.py preview --help
  ```
  **No global record is changed by a repository transition.** Shared-global lifecycle changes require separate review and the explicit `GLOBAL SYSTEM WORKFLOW ONLY` attestation.
- **Everyday CLI utilities:**
  ```bash
  python3 scripts/live_pulse.py                           # Live native MCP health check
  python3 scripts/audit_context_overhead.py               # Local rule/skill/schema byte audit
  python3 cold_archive.py pack --repo . --keep-hot 30     # Zstd-pack aged archival entries
  python3 unified_learning.py status --repo .             # Inspect or reverse PDGD weights
  python3 agent_launch.py swarm-brief --repo . --worker worker-1 --goal "Audit API routes"
  ```
- **Maintainer verification commands:**
  ```bash
  bash test-core.sh                                       # C++17 gem-core tests
  python3 scripts/check_mcp_schema_safety.py              # ReDoS gate across full & discover schemas
  python3 scripts/check_release_metadata.py               # Registry alignment
  python3 scripts/verify.py fast                          # Lint, formatting & capability ledger gate
  ```

</details>

---

## Honest Scope: What AnisGuard Does Not Claim

- It does **not** alter model weights, act as a parametric "model vaccine", or implement ANIS hardware attestation or federated collective immunity.
- It does **not** guarantee provider prompt/KV-cache hit rates, observe hidden provider tokenizers or system prompts, or guarantee API billing reductions (local estimators report local packet bytes and deterministic prefix hashes honestly).
- It does **not** treat source checks, `connect_anisguard.py` probes, or sealed runtime checksums as proof that an already-open IDE session reloaded the updated binary or plugin.
- It does **not** auto-promote raw chat logs into durable memory or silently delete user files.
- Native Windows acceptance requires running `Setup-AnisGuard.bat` on a real Windows machine or local Windows VM (Linux cross-compilation and PowerShell syntax/parity tests verify packaging and scripts, not physical Windows desktop UX).

---

## Documentation Index

- [About AnisGuard](ABOUT.md) · [Architecture](ARCHITECTURE.md) · [Plain-English Guide](docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md)
- [Benchmarks & Ablations](BENCHMARKS.md) · [Verification Harness](docs/ANISGUARD_VERIFICATION_HARNESS.md)
- [Security Policy](SECURITY.md) · [Threat Model](THREAT_MODEL.md) · [Local-Only Network Boundary](docs/LAN_TAILSCALE_GUIDE.md)
- [Contributing](CONTRIBUTING.md) · [Contributors](CONTRIBUTORS.md) · [Code of Conduct](CODE_OF_CONDUCT.md)
- [Repository Layout](docs/REPO_LAYOUT.md) · [Repository Guide](docs/REPOSITORY_GUIDE.md) · [Master Source of Truth](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md)

---

## Support AnisGuard

AnisGuard is free, open-source, and local-first. If it saves you time or helps your workflow and you would like to support ongoing development:

- **Stripe:** [Support AnisGuard via Stripe](https://buy.stripe.com/28E7sN8REelpbQM9Zd7AI00)
- **Solana (Phantom):** `GDzPEcneTPgsb4FFx9YoZ9B5dQ9j2YzFBPtqV9WLSxjz`

## License

Licensed under the **Apache License, Version 2.0**. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
