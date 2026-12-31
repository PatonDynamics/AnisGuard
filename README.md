<p align="center">
  <img src="docs/assets/anisguard-banner.jpg" alt="AnisGuard" width="680">
</p>

<h3 align="center">Local-first memory, code search, and context control for AI coding assistants</h3>

<p align="center">
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-3.5.0-22c55e?style=flat-square" alt="Version 3.5.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-3b82f6?style=flat-square" alt="License: Apache-2.0"></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/platform-Linux%20%7C%20Windows-0ea5e9?style=flat-square" alt="Platform: Linux | Windows"></a>
  <a href="docs/ANISGUARD_CLIENT_HOST_BINDING.md"><img src="https://img.shields.io/badge/protocol-MCP-10b981?style=flat-square" alt="Protocol: MCP"></a>
</p>

<p align="center">
  <a href="docs/AnisGuard-Guide.md"><strong>User Guide</strong></a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="ARCHITECTURE.md">Architecture</a> ·
  <a href="BENCHMARKS.md">Benchmarks</a> ·
  <a href="SECURITY.md">Security</a>
</p>

---

AnisGuard gives your coding assistant fast, local search across your project files and recorded decisions. Ask where a setting takes effect, which test covers it, or why an earlier approach was rejected — AnisGuard returns bounded excerpts with exact source references so you can verify every answer against your codebase.

When learning is enabled, AnisGuard uses project activity and feedback to sharpen what it surfaces next, without retraining your model or sending your source tree to an external indexing service.

[Start with the User Guide](docs/AnisGuard-Guide.md) for setup, everyday workflows, and reproducible examples. For offline search inside the guide, open [the HTML edition](docs/AnisGuard-Guide.html) from a local copy of this repository so its reference links open the accompanying files.

## What AnisGuard Does

| Capability | What It Gives You |
|---|---|
| **Persistent memory** | Retains project knowledge, decisions, and development history across sessions. |
| **Adaptive learning** | Learns from your development activity to refine future searches. |
| **Code search** | Returns bounded source excerpts and surfaces related files through indexed relationships. |
| **Context control** | Enforces how much evidence is delivered for each task and model window. |
| **Historical recall** | Searches recorded decisions and archived checkpoints when included in your memory policy. |
| **Project isolation** | Keeps individual repositories strictly separated unless you explicitly allow read-only peering. |
| **Reversible learning** | Lets you inspect and roll back learned ranking adjustments at any time. |
| **Safety controls** | Lets you preview, approve, and reverse supported configuration changes with hash checks. |

## How It Works

1. **Connect** — Select your project and link a compatible AI coding assistant.
2. **Index** — AnisGuard maps your codebase and organizes existing project knowledge locally.
3. **Learn** — It observes development activity and builds reversible associations between related files.
4. **Retrieve** — It delivers relevant source excerpts and history within your configured limits.
5. **Adapt** — It refines retrieval relevance as your repository evolves.

## Under the Hood

The native C++17 engine handles indexing, search, and MCP delivery; the local dashboard, project hooks, and helper modules connect it cleanly to your workflow.

- **Native C++17 engine** for fast code indexing, search, and retrieval.
- **Compiled tier circuit** for selecting which memory tiers to consult for a request.
- **Online learning-to-rank (PDGD)** for adapting search relevance from feedback.
- **HeLa associative memory** for learning co-activation relationships between files.
- **Graph-based analysis** for understanding code structure, imports, and test dependencies.
- **Adaptive context allocation** for keeping retrieved packets within your configured budget.
- **Tiered memory storage** separating permanent project foundations, recent work, and compressed archives.

Local indexing and retrieval require no extra language model calls, dedicated GPU, Docker daemon, or external vector database.

## Privacy & Local Control

AnisGuard runs indexing, memory management, learning, and code search strictly on your machine, with its local dashboard bound to loopback (`127.0.0.1`).

You choose which projects it can access, how deeply it searches, and how much evidence it returns. Your connected AI coding assistant remains responsible for whatever prompt context it sends to its own model provider.

## Explore Further

- [Linux installation](docs/LINUX_INSTALL_GUIDE.md) · [Windows installation](docs/WINDOWS_INSTALL_GUIDE.md) · [Quick Start](#quick-start)
- [Client compatibility](#client-compatibility) · [Connecting your AI assistant](docs/ANISGUARD_CLIENT_HOST_BINDING.md)
- [Architecture and algorithms](ARCHITECTURE.md) · [Plain-English guide](docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md)
- [Capabilities](docs/ANISGUARD_CAPABILITIES.md) · [Benchmarks](BENCHMARKS.md)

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
     Download a release ZIP (`anisguard-<version>-windows-x86_64.zip` or CI candidate `AnisGuard-Windows-candidate.zip`, not GitHub's source ZIP) and verify its hash against `SHA256SUMS`:
     ```powershell
     Get-FileHash -Algorithm SHA256 .\anisguard-3.5.0-windows-x86_64.zip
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

This benchmark measures file localization (not end-to-end issue resolution). Full ablation tables, exact row-level p-values, confidence intervals, `CoSQA`, `LongMemEval_S`, and chronological online-learning results are in [BENCHMARKS.md](BENCHMARKS.md).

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

## Scope & Boundaries

- **Local context layer only:** AnisGuard operates strictly on your local index, repository memory, and reviewed configuration files — it never modifies model weights or sits in the middle of model-provider API traffic.
- **Transparent local estimates:** Context and byte-budget reporting measures local packet sizes and recorded client usage directly, without guessing hidden provider cache behavior or billing.
- **Reload after upgrades:** After installing or updating a runtime or plugin, restart your AI client so active sessions pick up the new binary.
- **Explicit memory & safe deactivation:** Raw chat logs are never promoted into durable memory automatically, and deactivating AnisGuard never deletes your repository files or `.agents/` history.
- **Native Linux & Windows builds:** Releases ship native `gem-core` binaries for Linux (`GLIBC >= 2.38`, or `make build` on older distros) and a statically linked `gem-core.exe` for Windows (Python 3.11+ recommended, with a built-in PowerShell 5.1 fallback).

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

---

<p align="center">
  <a href="https://github.com/PatonDynamics">
    <img src="docs/assets/paton-dynamics.jpg" alt="Paton Dynamics" width="220">
  </a>
</p>
