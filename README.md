<p align="center">
  <img src="docs/assets/anisguard-banner.jpg" alt="AnisGuard" width="680">
</p>

<h3 align="center">Local-first memory, code search, and context control for AI coding assistants</h3>

<p align="center">
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-3.5.0-22c55e?style=flat-square" alt="Version 3.5.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-3b82f6?style=flat-square" alt="License: Apache-2.0"></a>
  <a href="#quick-start-zero-footprint-standalone-mcp"><img src="https://img.shields.io/badge/platform-Linux%20%7C%20Windows-0ea5e9?style=flat-square" alt="Platform: Linux | Windows"></a>
  <a href="docs/ANISGUARD_CLIENT_HOST_BINDING.md"><img src="https://img.shields.io/badge/protocol-MCP-10b981?style=flat-square" alt="Protocol: MCP"></a>
</p>

<p align="center">
  <a href="#quick-start-zero-footprint-standalone-mcp"><strong>Quick Start</strong></a> ·
  <a href="docs/AnisGuard-Guide.md">User Guide</a> ·
  <a href="ARCHITECTURE.md">Architecture</a> ·
  <a href="BENCHMARKS.md">Benchmarks</a> ·
  <a href="SECURITY.md">Security</a>
</p>

---

AnisGuard gives your AI coding assistant fast, local search across your codebase and recorded engineering decisions — compiled into a single zero-dependency **C++17** MCP binary (`gem-core`). Ask where a setting takes effect, which test covers it, or why an earlier approach was rejected; AnisGuard returns bounded excerpts with exact file references so you can verify every answer against your repository.

[Start with the User Guide](docs/AnisGuard-Guide.md) for everyday workflows and reproducible examples (or open [the offline HTML edition](docs/AnisGuard-Guide.html) from a local clone).

---

## Why AnisGuard Is Different from Generic RAG Wrappers

Most "AI memory" and code-RAG tools are thin wrappers over SQLite + paid embedding APIs, or require Docker, Postgres/Qdrant, and a modern GPU just to index one repository.

AnisGuard was engineered and benchmarked on a **2012 HP EliteBook 8570p** (`Intel i7-3630QM`, paired with a GTX 1050 Ti over ExpressCard — while AnisGuard's indexing and retrieval run **100% CPU-only** with **zero GPU, zero Docker, zero external database, and zero LLM indexing calls**). Building under 14-year-old hardware constraints forced every millisecond and every kilobyte to earn its keep:

- **Single C++17 binary (`~40–125 ms` p50 on a 2012 CPU):** Combines exact BM25F field scoring (path, filename, symbol declarations), AST import/test graph PageRank, near-duplicate bundle deduplication (`1024-bit SWAR FlyHash`), and optional static embeddings inside one native executable.
- **Learns your repository's real wiring — with 1-click undo:** Tracks which files you inspect and edit together via a **file co-access graph** (`HeLa`) and adapts 8 ranking weights via **online ranking adaptation** (`PDGD`). On lookahead-free chronological replay across `62` real commits, learned associations lifted `MRR` from `0.2602` → **`0.3750`** (`+11.48 pp`, `p < 0.0001`), without retraining a model or uploading code.
- **Compressing older memory *improves* recall:** On the official ICLR 2025 `LongMemEval_S` benchmark (all `500` questions), moving 50% of older sessions into AnisGuard's Zstd cold archive lifted `Recall@5` from `61.30%` (uncompressed BM25) to **`80.33%`** (`p < 0.0001`) while running faster (`97.4 ms` vs `124.0 ms`), because stale noise stops crowding out active evidence.
- **Compact 7-tool MCP footprint by default (`~9 KB`):** Ships in progressive **`discover`** mode out of the box — **>60% smaller** than flat 38-tool catalogs so you don't burn ~4,000 prompt tokens on Turn 1 — while keeping **all 38 tools reachable on demand** (or switchable to flat `full` mode with one environment variable).
- **Hard process isolation & hash-bound undo:** One native MCP OS process per repository (zero cross-repo bleed unless you explicitly grant read-only peering), fail-closed git-tracked config guards, and SHA-256 preview/apply/reverse receipts for every managed change.

---

## Quick Start (Zero-Footprint Standalone MCP)

Try AnisGuard in a single repository with **zero background schedulers, zero desktop shortcuts, and zero global config changes**.

### Prerequisites
- **Linux (source build):** `make` and a C++17 compiler (`g++` or `clang++`). *(Prebuilt Linux release binaries target `GLIBC >= 2.38`; on Ubuntu 22.04, Debian 12, or ARM64, `make build` compiles natively in seconds.)* Python 3.11+ (stdlib only) is needed only for optional Python sidecars, hooks, or the desktop console.
- **Windows:** Grab the statically linked `gem-core.exe` from the [Releases page](https://github.com/PatonDynamics/AnisGuard/releases) (zero compiler or MinGW DLLs required).
- **macOS:** Not currently supported or tested in CI.

### 1. Build, index, and query locally in 3 commands

```bash
# 1. Compile the native C++17 engine (use CXX=clang++ for Clang)
make build

# 2. Index any local repository without writing anything inside it yet
GEM_CORE_INDEX_PATH=/tmp/anisguard-demo.bin ./gem-core index /abs/path/to/your-repo

# 3. Search your code locally (0 LLM calls, 0 Docker, 0 GPU)
GEM_CORE_INDEX_PATH=/tmp/anisguard-demo.bin ./gem-core query "where is authentication configured"
```

### 2. Connect your AI coding client over standard stdio MCP

Add one entry bound to your repository (works with Claude Code, Claude Desktop, Cursor, VS Code / GitHub Copilot, Codex, Google Antigravity, Windsurf, Cline, or any stdio MCP client):

```json
{
  "mcpServers": {
    "anisguard-my-repo": {
      "command": "/abs/path/to/AnisGuard/gem-core",
      "args": ["mcp"],
      "env": {
        "ANISGUARD_REPO_ROOT": "/abs/path/to/your-repo",
        "GEM_CORE_INDEX_PATH": "/abs/path/to/your-repo/.agents/anisguard-index.bin"
      }
    }
  }
}
```

Restart your client and verify `begin_session` and `get_memory_status` report your exact repository path. Want all 38 tools listed flat upfront instead of the default 7-tool discovery profile? Add `"ANISGUARD_MCP_PROFILE": "full"` inside `"env"` (or pass `"args": ["mcp", "--mcp-profile", "full"]`).

---

## Choosing Your MCP Tool Profile (`discover` vs. `full`)

Every MCP client includes active server tool schemas on **every prompt**. AnisGuard supports both profiles on the exact same `gem-core` binary without turning off a single capability:

| Profile | Tools exposed upfront | Schema size | Best for |
| :--- | :---: | :---: | :--- |
| **`discover`** *(default)* | `7` tools (`5` core + `2` discovery) | `~9 KB` *(>60% smaller)* | Everyday coding on tighter context windows or multi-MCP setups. Pins `query_memory`, `record_memory_checkpoint`, `get_memory_status`, `begin_session`, and `execute_context_flow`, while `discover_anisguard_tools` + `invoke_anisguard_tool` keep **all 38 tools reachable on demand**. |
| **`full`** *(opt-in via `ANISGUARD_MCP_PROFILE=full` or `--mcp-profile full`)* | All `38` tools | `~25 KB` | Direct one-step access to every tool (memory, associative consolidation, Repository Library, Liaison, Live Settings, Global memory) or lazy-loading hosts that prefer flat catalogs. |

---

## Optional: Desktop Console, Automated Workflow Hooks & Installers

If you only want the standalone MCP server above, you can stop there. When you want a visual local dashboard (`http://127.0.0.1:8488`), managed client adapters, automatic session-capture hooks, or one-click Windows installation:

- **Linux (from a source clone):**
  ```bash
  # Launch in your browser or optional native desktop window (pywebview)
  ./scripts/linux/Workspace-Shield-Pro.sh --browser
  ./scripts/linux/Workspace-Shield-Pro.sh --app
  ```
  See [Linux installation & removal](docs/LINUX_INSTALL_GUIDE.md).

- **Windows (packaged release ZIP):**
  Download a release ZIP (`anisguard-<version>-windows-x86_64.zip`, not GitHub's source ZIP) and verify its checksum against `SHA256SUMS`:
  ```powershell
  Get-FileHash -Algorithm SHA256 .\anisguard-3.5.0-windows-x86_64.zip
  ```
  Close connected AI clients, extract the archive, open `AnisGuard-Release`, and run `Setup-AnisGuard.bat`. Launch afterward from the **AnisGuard** desktop shortcut. See [Windows installation and upgrade](docs/WINDOWS_INSTALL_GUIDE.md).

- **Optional Antigravity 2.0 drop-in plugin (side-pane MCP App):**
  ```bash
  python3 plugins/anisguard-antigravity/install_plugin.py preview
  python3 plugins/anisguard-antigravity/install_plugin.py apply
  ```
  Reload or restart Antigravity after installing or upgrading plugins or native binaries.

- **Connect a project from the UI:**
  Enter your project's exact folder under **PROJECT FOLDER**, click **SCAN**, select only that repository, and click **DEPLOY SHIELD** to preview exact file and schedule diffs before choosing **Apply reviewed changes**. See [Client host binding](docs/ANISGUARD_CLIENT_HOST_BINDING.md).

### Uninstall or Disconnect

Every managed change is previewed and hash-bound so you can reverse it cleanly without deleting your repository, memory, or user files:

- **In the UI:** Open **ADVANCED → PANIC DEACTIVATE**, review the listed project files and schedules, and confirm. Keep the printed recovery receipt path.
- **Linux CLI:** Run `./scripts/linux/Remove-Shield.sh -t /absolute/project -d --plan-file "$plan"` (or `./Remove-Shield.sh` inside an installed release) where `$plan` is a new `<32-hex-chars>.json` path under `~/.anisguard/scheduler-reviews-v1/`. After reviewing the preview (before `valid_until`), repeat with `--apply <PREVIEW_ID>` instead of `-d`.
- **Windows PowerShell:** From your installed AnisGuard folder (or `scripts\windows\`), run `powershell.exe -ExecutionPolicy Bypass -NoProfile -File .\Remove-Shield.ps1 -TargetDirectory 'C:\path\to\project'` (add `-DryRun` to preview only).

App binaries, desktop shortcuts (`./scripts/linux/Create-Desktop-Shortcuts.sh -r`), and user-level client configs are removed separately. See [Using AnisGuard](docs/ANISGUARD_USER_PROCESSES.md).

---

## How It Works (Plain English Under the Hood)

The native C++17 engine owns indexing, search, and MCP delivery; the optional local dashboard, project hooks, and stdlib Python modules connect it to your workflow.

- **Fast local code & memory search (native C++17 engine):** Ranks source code and saved decisions with field-weighted BM25F (paths, filenames, symbol declarations), bounded typo/dictation fallback, and memory-mapped index caching.
- **Code structure awareness (AST import & test graph):** Propagates relevance along `#include`, import, and test edges using Personalized PageRank so searching an implementation also surfaces its caller or test file.
- **File co-access graph (`HeLa` associative memory):** Learns which files you repeatedly inspect or modify together across sessions, with full inspection, lifecycle retirement, and 1-click reversal.
- **Online ranking adaptation (`PDGD`):** Tunes 8 continuous ranking weights from implicit search outcomes (with an optional ~250 B weight-only cold-start prior — zero paths or source text ever leave a repository).
- **Near-duplicate bundle optimization (`1024-bit SWAR FlyHash`):** Reorders top candidates for multi-aspect coverage and directory/code diversity instead of dumping redundant chunks from the same file.
- **Automatic tier routing (compiled tier circuit):** Selects which memory tiers to consult per request and keeps retrieved packets strictly inside your configured byte budget (**Adaptive LOD**).
- **Tiered Markdown memory + Zstd cold archive:** Keeps permanent project foundations (`project_genesis.md`), durable facts (`core_memory.md`), recent causal checkpoints (`episodic_memory.md`), and rotated history (`archival_memory.md` + Zstd cold archive) in plain, inspectable files, strictly separate from optional shared workstation guidance (`~/.anisguard/memory/global/`).

---

## Measured Benchmarks (CPU-Only, 0 LLM Indexing/Query Calls)

All evaluations below ran CPU-only on Linux (`i7-3630QM`) with zero LLM calls during indexing or retrieval. Full confidence intervals, row-level p-values, ablations, and honest limits live in [BENCHMARKS.md](BENCHMARKS.md).

| Benchmark | What It Measures | AnisGuard Result | Baseline Comparison |
| :--- | :--- | :--- | :--- |
| **`SWE-bench_Lite`** *(stratified 60, 12 OSS repos)* | Real-world file localization | **MRR `0.4686`**, Recall@1 **`40.0%`**, Recall@5 `55.0%`, p50 `124.5 ms` | Pure BM25: MRR `0.3567` (`p = 0.018`), Recall@1 `26.7%`; Repo-Map: MRR `0.3655`, Recall@1 `23.3%` *(Recall@10 `60.0%` vs Repo-Map `61.7%`)* |
| **`LongMemEval_S`** *(ICLR 2025, all 500 questions)* | Long-horizon memory + Zstd cold archive | **Recall@5 `80.33%`**, nDCG@5 `0.7715`, p50 **`97.4 ms`** | 100%-uncompressed Pure BM25: Recall@5 `61.30%`, p50 `124.0 ms` (`p < 0.0001`; top-1 MRR `0.8690` vs `0.8989`) |
| **Chronological Prequential Replay** *(`n = 62` real commits)* | Lookahead-free online learning lift | **MRR `0.3750`** (`+11.48 pp`, suffix-undo `PASS`) | Unlearned retrieval: MRR `0.2602` (`p < 0.0001`; 3-way ablation proves co-access graph drives the lift) |
| **`CoIR-Retrieval/cosqa`** *(500 queries, 6,267 snippets)* | Natural-language code search *(optional static `potion-base-8M`)* | **MRR@10 `0.3384`**, Recall@10 `53.0%`, p50 **`40.8 ms`** | Pure BM25: MRR@10 `0.3204`, Recall@10 `51.0%` (`p = 0.009` vs lexical-only) |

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

## Privacy & What Uses the Network

- **Always offline:** Local indexing, code search, memory retrieval, checkpointing, learning updates, and the loopback-only dashboard (`127.0.0.1:8488`).
- **Only when you explicitly trigger optional features:** Mapping or shallow-cloning a public GitHub repository (sends `owner/repo` and file requests to GitHub), downloading optional local static embedding weights, or running approved provider tasks/quota checks.
- **Your AI coding client:** Whatever code excerpts your coding assistant requests from AnisGuard are sent by that client to its own model provider under your provider's policy. See [SECURITY.md](SECURITY.md) and [THREAT_MODEL.md](THREAT_MODEL.md).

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
  bash scripts/linux/test-core.sh                         # C++17 gem-core tests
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
- [Linux Installation](docs/LINUX_INSTALL_GUIDE.md) · [Windows Installation](docs/WINDOWS_INSTALL_GUIDE.md) · [Client Host Binding](docs/ANISGUARD_CLIENT_HOST_BINDING.md)
- [Benchmarks & Ablations](BENCHMARKS.md) · [Verification Harness](docs/ANISGUARD_VERIFICATION_HARNESS.md)
- [Security Policy](SECURITY.md) · [Threat Model](THREAT_MODEL.md) · [Local-Only Network Boundary](docs/LAN_TAILSCALE_GUIDE.md)
- [Contributing](CONTRIBUTING.md) · [Contributors](CONTRIBUTORS.md) · [Code of Conduct](CODE_OF_CONDUCT.md)
- [Repository Layout](docs/REPO_LAYOUT.md) · [Repository Guide](docs/REPOSITORY_GUIDE.md) · [Capabilities](docs/ANISGUARD_CAPABILITIES.md) · [Master Source of Truth](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md)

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
