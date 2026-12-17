# AnisGuard v3.5 — Plain-English Architecture Guide & Public Intro Template

> **Purpose of this document:** A clear, jargon-free guide to everything inside AnisGuard — what it solves, how every subsystem works in everyday English, how each piece teaches you the underlying engineering, and how all parts communicate with one another. Designed to double as a public-facing introductory template and onboarding walkthrough.

---

## Part 1 — Public Introductory Statement (Copy-Ready Template)

### Meet AnisGuard: Local-First Memory, Fast Code Recall & Truthful AI Engineering

Working with AI coding assistants on a real project usually hits the same five walls:

1. **Goldfish memory:** Start a fresh chat — or hit context compaction — and the AI forgets *why* you made a decision yesterday, which broken paths you already ruled out, and which files actually belong together.
2. **Context bloat and slow turns:** Stuffing whole files or giant summaries into every prompt wastes tokens, breaks prompt caching, and turns simple edits into sluggish multi-second waits.
3. **Tunnel-vision "blinders":** Overly rigid prompt rules trap the assistant inside stale instructions or prevent it from seeing how a sister repository connects to the code in front of it.
4. **Stale advice masquerading as truth:** Old notes and fix recipes linger long after the code changed, tricking the AI into repeating outdated patterns.
5. **Quiet shortcuts:** Left to grade its own homework, an AI can hide failures behind silent `except: pass` blocks, skipped tests, or weakened checks.

**AnisGuard fixes all five — 100% locally on your own machine, with zero cloud dependency and zero telemetry leaving your computer.**

It combines a fast **C++17 search and memory engine (`gem-core`)**, a **self-learning ranking and tier-routing brain**, a **structured AST code library**, and **cryptographically verified IDE hooks** so every AI coding session starts fast, stays sharp across compactions, learns from what you actually edit, and keeps strict privacy boundaries between your projects.

**What it feels like in practice:**
- **Fast and light:** Turn 1 delivers a clean, cache-friendly briefing in milliseconds without repeating itself on Turn 2.
- **Open, never blindered:** You get the exact same open, clear experience inside any connected repository as in a clean scratch workspace — while local project memory and cross-project general preferences stay strictly separated under the hood.
- **Self-learning without drift:** As you read and edit code, AnisGuard quietly learns which files belong together, which memory tiers actually helped, and which fix recipes are still structurally valid.
- **Inspectable and reversible:** Every learned weight, memory link, and diagnostic check is visible in a local Transparency Console (`127.0.0.1` loopback only) and can be audited or undone with one click.

---

## Part 2 — Visual Architecture & Communication Maps

### Diagram 1 — High-Level System Architecture & Privacy Boundaries

This map shows how your AI client connects to AnisGuard, where local project data lives, and how a hard privacy wall separates each repository from workstation-wide priors.

```mermaid
flowchart TD
    User["Developer in IDE or CLI (Antigravity, Codex, Claude Code, VS Code)"]

    subgraph HooksAndMCP["Client Integration Layer"]
        Hooks["Cryptographically Verified IDE Hooks (SessionStart, PreInvocation, PostToolUse, PreCompact)"]
        MCP["MCP JSON-RPC Server over stdio (38 Tools via gem-core)"]
        Plugin["IDE Side-Pane Plugin & Local Control Panel (127.0.0.1 HTTP + CSRF)"]
    end

    subgraph Engine["Core AnisGuard Engine (Local Only)"]
        CppCore["C++17 Native Engine: gem-core (AGMMAP01 Zero-Copy Index + Hot Overlay + BM25F + RRF + FlyHash)"]
        LOD["Adaptive LOD Packager & Turn Router (adaptive_lod.py, turn_router.py)"]
        Circuit["Compiled Tier Circuit (context_controller_circuit.py)"]
        Learning["Learning Engine: HeLa Graph + Debiased PDGD (hela_graph.py, unified_learning.py)"]
        Budget["Token Budget & Compaction Guard (token_budget.py)"]
        Conv["Turn-2+ Conversation Insights (conversation_insights.py)"]
        Doctor["Transparency Console, Doctor CLI & Opt-In Harness Kit"]
    end

    subgraph RepoStorage["Per-Repository Private Storage (.agents/ inside Project)"]
        IndexBin["Canonical Index + Zero-Copy Sidecar (anisguard-antigravity-index.bin + .agbin)"]
        Iceberg["7-Surface Memory Iceberg (core, episodic, playbooks, checkpoints, Zstd cold archive)"]
        RepoDB["SQLite AST Library & Verified Playbooks (.agents/library/repository.sqlite3)"]
        WorkState["Working Learning State (HeLa graph, PDGD weights, compiled circuit, hook health)"]
    end

    subgraph GlobalWall["Privacy-Safe Workstation Boundary (~/.anisguard/)"]
        GlobalPrior["8-Float Global PDGD Prior (No code, no filenames, no secrets)"]
        GlobalUtil["Global Tier Utility Counters (Abstract IDs & hit counts only)"]
        GlobalMem["Explicit Global Rules & Skills Vault"]
    end

    PeerRepo["Linked Read-Only Peer Repo (Peek Allowed, Zero Writes)"]

    User --> Hooks
    User --> MCP
    User --> Plugin

    Hooks --> LOD
    Hooks --> Budget
    LOD --> Circuit
    LOD --> CppCore
    LOD --> Conv
    MCP --> CppCore
    MCP --> Learning
    Plugin --> Doctor

    CppCore --> IndexBin
    CppCore --> Iceberg
    CppCore --> RepoDB
    Learning --> WorkState
    Learning --> Iceberg
    Doctor --> WorkState
    Doctor --> RepoDB

    Learning -. "Anonymous 8-float shrinkage only" .-> GlobalPrior
    LOD -. "Bounded global recall & utility score" .-> GlobalUtil
    LOD -. "Read-only explicit global rules" .-> GlobalMem
    Hooks -. "Read-only peek signal (0 peer writes)" .-> PeerRepo
```

---

### Diagram 2 — Turn-1 vs Turn-2+ Prompt Lifecycle (Fast Cache + Zero Overhead)

This timeline shows why Turn 1 stays fast and cache-friendly, why normal coding prompts never pay for chat-history scanning, and how learning happens silently *after* your tools run.

```mermaid
sequenceDiagram
    participant Dev as Developer
    participant Host as IDE / AI Host
    participant Hook as Verified Startup Hook (ordinary_chat_context.py)
    participant Core as C++17 gem-core + Adaptive LOD
    participant Conv as Conversation Insights
    participant Cap as PostToolUse Capture (hook_capture.py)

    Note over Host,Core: Turn 1 — SessionStart (Static, Byte-Identical Prefix)
    Host->>Hook: SessionStart event (SHA-256 verified loader)
    Hook->>Core: Build Adaptive LOD Turn-1 Briefing
    Core-->>Hook: Byte-identical KV-cache prefix (Core + Repo Map + Recent Checkpoints, 0 B chat history)
    Hook-->>Host: Inject clean startup context (no blinders)

    Note over Host,Core: Turn 2A — Ordinary Coding Prompt
    Dev->>Host: "Fix the AST invalidation query in repository_library.py"
    Host->>Hook: PreInvocation (user prompt)
    Hook->>Core: Compiled Tier Circuit allocates budget (conversation_history = 0 B)
    Core-->>Hook: Prompt-matched delta (LOD-2 code, 1-hop AST, [verified] playbooks)
    Hook-->>Host: Inject compact tail delta (0 ms spent on chat history)

    Note over Host,Conv: Turn 2B — Historical / Cross-Chat Prompt
    Dev->>Host: "What did we decide in past chats about gem-core.exe?"
    Host->>Hook: PreInvocation (historical cue detected)
    Hook->>Core: Allocate bounded conversation_history slot
    Hook->>Conv: Sample sanitized prior-session excerpts (<= 12 KB cap)
    Conv-->>Hook: Clean excerpts (stripped tags, balanced backticks)
    Hook-->>Host: Inject history + matched local evidence

    Note over Host,Cap: After Any File Read or Edit (Non-Blocking Feedback)
    Host->>Cap: PostToolUse (edit_file or read_file)
    Cap->>Core: Update PDGD, HeLa co-edit edges, SQLite usage, Circuit & Global Utility
    Cap-->>Host: Return immediately (<50 ms local capture, zero peer writes)
```

---

### Diagram 3 — Live Self-Learning Feedback Loop

Nothing in AnisGuard requires retraining a cloud LLM. Every learning signal is small, mathematical, local, bounded, and inspectable.

```mermaid
flowchart LR
    Action["Real Developer Action (Read file, Edit file, Run check, Peer peek)"]
    Capture["hook_capture.py (Captures outcome + checks token budget)"]

    PDGD["Debiased PDGD Ranker (IPS + Hard Negatives + Hub-Entropy)"]
    HeLa["HeLa Memory Graph (Hebbian Co-Edit Edges + 1024-Bit WTA FlyHash)"]
    Circuit["Compiled Tier Circuit (Learns which tiers helped each intent)"]
    Playbooks["Verified SQLite Playbooks (AST-Hash Auto-Validation)"]
    Global["Workstation Priors (8-Float PDGD + Global Tier Utility)"]

    NextTurn["Next Prompt Retrieval (Better ranking, cleaner tiers, [verified] recipes)"]
    Transparency["Transparency Console & Undo (Inspect every weight or revert)"]

    Action --> Capture
    Capture --> PDGD
    Capture --> HeLa
    Capture --> Circuit
    Capture --> Global
    Action --> Playbooks

    PDGD --> NextTurn
    HeLa --> NextTurn
    Circuit --> NextTurn
    Playbooks --> NextTurn
    Global --> NextTurn

    PDGD -. "Inspect / Undo" .-> Transparency
    HeLa -. "Bubble Map & Drift Overlay" .-> Transparency
    Circuit -. "Live Telemetry" .-> Transparency
    Playbooks -. "Active / Stale Counts" .-> Transparency
    Global -. "Utility Multiplier" .-> Transparency
```

---

### Diagram 4 — Cross-Repo Scope, Peer Peek & Privacy Isolation

One core goal of AnisGuard is giving you the **same open, clear experience inside any repository** while strictly separating private repository facts from shared workstation learning.

```mermaid
flowchart LR
    subgraph ActiveRepo["Active Repository (Full Read/Write Scope)"]
        LocalCode["Local Code & AST Graph"]
        LocalMem["Local .agents/ Memory & HeLa"]
    end

    subgraph PeerRepo["Configured read_only_peer_repos"]
        PeerCode["Peer Source Files (Read-Only Peek)"]
        PeerLock["Hard Write Lock (0 disk, 0 HeLa, 0 PDGD writes)"]
    end

    subgraph GlobalShelf["Workstation Shelf (~/.anisguard/)"]
        Prior8["8-Float Global PDGD Prior (Empirical Bayes alpha = n / (n+8))"]
        UtilScores["Global Tier Utility ([0.85, 1.35] multiplier)"]
        SkillVault["Shared Skill Vault & Global Rules"]
    end

    Observer["Observer Mode (ANISGUARD_OBSERVER_MODE=1)"]

    ActiveRepo -->|"Reads when linked"| PeerCode
    PeerCode -. "Never modified" .-> PeerLock
    ActiveRepo -->|"Anonymous ranking stats only"| Prior8
    ActiveRepo -->|"Peer-useful hit count only"| UtilScores
    SkillVault -->|"Bounded cross-project recall"| ActiveRepo
    Observer -. "Strictly read-only across all repos" .-> ActiveRepo
    Observer -. "Strictly read-only across all repos" .-> PeerRepo
```

---

## Part 3 — Plain-English Rundown of Every Subsystem (with "Teach Me the Technical")

Below is every building block in AnisGuard `v3.5.0`, ordered from the engine core outward to the user interface and safety harness.

---

### 1. Native C++17 Search Engine (`gem-core`) & Zero-Copy Memory Map (`AGMMAP01`)

- **In plain English:** Think of `gem-core` as an instant, offline librarian built in compiled C++ so it responds in fractions of a second without waking up heavy background servers. Instead of re-reading your entire codebase every time you ask a question, it opens a pre-indexed map straight from disk into memory — and when you edit a few files, it patches just those edited files on the fly instead of rebuilding the whole library.
- **What it actually does in the build:**
  - Single native binary (`gem-core` on Linux, static `gem-core.exe` in Windows releases) compiled from `gem-core.cpp` and 12 focused headers under `src/core/` (`mmap_index.hpp`, `mcp_tool_catalog.hpp`, `continuous_ranker.hpp`, `hybrid_rrf.hpp`, `query_focus.hpp`, `fuzzy_fallback.hpp`, `flyhash_experiment.hpp`, `graph_pagerank.hpp`, `bundle_optimizer.hpp`, `bitemporal.hpp`, `compiled_tier_circuit.hpp`, `index_exclusions.hpp`).
  - Serves all **38 MCP tools** over standard I/O (`gem-core mcp`), PLUS an opt-in **Progressive Discovery MCP Profile** (`ANISGUARD_MCP_PROFILE=discover` or `gem-core mcp --mcp-profile discover`) that trims the initial `tools/list` payload from **38 tools (`25,246 B`)** down to **7 tools (`8,929 B`)** — an **81.6% cut in tool count** and **64.6% cut in schema bytes** (~4,080 tokens saved upfront on eager clients). It pins the 5 daily-driver tools (`query_memory`, `record_memory_checkpoint`, `get_memory_status`, `begin_session`, `execute_context_flow`) alongside `discover_anisguard_tools` and `invoke_anisguard_tool`, so lazy hosts keep `full` mode at minimal upfront cost while eager hosts slash schema bloat without losing access to a single one of the 38 tools.
  - Indexes repositories into one canonical `.agents/anisguard-antigravity-index.bin` plus its zero-copy `.agbin` (`AGMMAP01`) sidecar.
  - Uses an **incremental hot-overlay** (`patchMappedIndexIncrementally`) when 1–32 files change so post-edit searches stay sub-second instead of triggering a multi-second crawl.
  - Applies a **CRAG (`[LOW_CONFIDENCE]`) gate** when search results are weak so the AI knows not to hallucinate from poor matches.
- **How it communicates:** Called directly by AI clients via **MCP JSON-RPC over stdin/stdout**, and invoked on demand by Python hooks (`ordinary_chat_context.py`, `adaptive_lod.py`) and diagnostics (`live_pulse.py`, `anisguard_doctor.py`). Leaves **0 idle warm daemons** running when idle.

> **Teach Me the Technical — `mmap`, `BM25F`, `RRF` & `CRAG`:**
> - **Zero-copy `mmap` (`AGMMAP01`):** Normally a program reads a 90 MB file by copying every byte into RAM and parsing it. With `mmap` (Linux) / `MapViewOfFile` (Windows), the operating system maps the file directly into the program's address space so `gem-core` reads only the exact pages it touches — cutting cold startup from ~2 seconds down to ~350 ms and peak RAM to ~85 MB.
> - **BM25F + Hybrid RRF (Reciprocal Rank Fusion):** BM25F is a classic search formula that scores word matches while weighting titles, filenames, and symbols higher than plain body text. RRF cleanly merges multiple ranked lists (keyword matches, fuzzy typo matches, AST graph rank, FlyHash character-trigram LSH, and optional static semantic embeddings) by rank position rather than raw incompatible scores.
> - **CRAG (Corrective RAG):** A confidence check on search scores. If top results fall below a quality threshold, AnisGuard flags low confidence instead of pretending weak excerpts answer the question.

---

### 2. The 7-Surface Memory Iceberg (Scoped, Layered Storage)

- **In plain English:** People don't keep every grocery receipt in their working short-term memory — they keep key facts at the front of their mind, recent work on their desk, reference manuals on a shelf, and old records in boxed storage. AnisGuard organizes project memory the exact same way across 7 clean layers so old history stays searchable without ever flooding your daily prompt.
- **What it actually does in the build:**
  1. **Core Memory (`.agents/memory/core_memory.md`):** Durable project architecture, locked decisions, and invariants.
  2. **Episodic Memory (`.agents/memory/episodic_memory.md`):** Recent milestones and causal checkpoints — including structured fields for what compaction normally destroys (`why_root_cause`, `rejected_paths`, `owner_intent`, `open_micro_threads`).
  3. **Project Patterns & Playbooks (`.agents/memory/project_patterns.md` + SQLite Verified Playbooks):** Reusable debugging recipes and verified fixes.
  4. **Working Set & Active State (`.agents/working/`):** Current turn routing, hook health, token budget, compiled circuit, and compaction recovery snapshots.
  5. **Repository AST Library (`.agents/library/repository.sqlite3`):** Structured database of files, symbols, imports, relationships, and usage events.
  6. **Cold Iceberg Archive (`.agents/memory/cold_archive.zst` via `cold_archive.py`):** Zstandard-compressed long-term archive searchable via compact 1024-bit FlyHash signatures without decompressing everything.
  7. **Global Tier (`~/.anisguard/` via `global_context.py`):** Explicit cross-project preferences, general skills, and privacy-safe workstation utility counters.
- **How it communicates:** Managed by `storage_layout.py`, `memory_lifecycle.py`, `cold_archive.py`, `scripts/compress_memory.py`, and `gem-core`'s bitemporal filter (`bitemporal.hpp`), which respects `valid_at` / `invalid_at` timestamps so superseded facts stop polluting new turns.

> **Teach Me the Technical — Bitemporal Validity & Zstd Cold Iceberg:**
> - **Bitemporal Validity (`valid_at` / `invalid_at`):** Every fact tracks *when it was true in the real world* separately from *when it was recorded*. When a newer checkpoint supersedes an older rule, the old entry isn't erased from history — it gets an `invalid_at` end date so normal recall skips it automatically while historical audits can still see what changed.
> - **Zstd Cold Iceberg:** Long-term entries are compressed with Zstandard (often 3–5x smaller) and indexed by tiny binary fingerprints so the "tip of the iceberg" (daily prompts) stays tiny even after months of sessions.

---

### 3. Adaptive Level-of-Detail (LOD) Packager & Turn-1 KV-Cache Prefix

- **In plain English:** Like a video game that renders distant mountains as clean silhouettes and nearby details in sharp focus, Adaptive LOD packs the most valuable context first, gracefully trims less urgent items at clean sentence boundaries (never slicing words or code fences in half), and keeps Turn 1's opening text **byte-identical** across unchanged turns so AnisGuard avoids gratuitous local prefix churn (actual provider KV-cache hits depend on your host client and model provider).
- **What it actually does in the build:**
  - Implemented in `adaptive_lod.py`, `turn_router.py`, and `scripts/ordinary_chat_context.py`.
  - **Turn 1 (`SessionStart`):** Produces a deterministic, byte-identical briefing (~6.5–7.2 KB) covering core memory, compact repo structure, and recent checkpoints — zero random timestamps or jitter that would bust prompt caching.
  - **Turn 2+ (`PreInvocation`):** Never repeats Turn 1. Instead, sends only a tight, prompt-matched delta: live `gem-core` evidence, 1-hop AST neighbors from `repository.sqlite3`, `[verified]` playbooks, and (only if asked about prior chats) sanitized `conversation_insights`.
  - **Clean formatting guarantees:** `_trim_clean_clause()` preserves whole words and balanced Markdown backticks; ACT-R activation protects the freshest `ceil(N/4)` recent items while letting older noise fade cleanly.
- **How it communicates:** Called by `scripts/ordinary_chat_context.py`; queries `context_controller_circuit.py` for tier budgets, `gem-core` for live evidence, `repository_library.py` for AST neighbors and verified playbooks, `global_context.py` for bounded global recall, and `conversation_insights.py` when historical cues fire.

> **Teach Me the Technical — KV-Cache Prefix Identity & ACT-R Activation:**
> - **KV-Cache Prefix Stability:** Modern LLMs often cache internal attention tensors ("Key-Value cache") for the shared beginning of a prompt. If even *one byte* changes near the start (like a live `"latency_ms: 42"` counter), prefix reuse breaks. Keeping Turn 1 byte-identical avoids local prefix churn on AnisGuard's side, though AnisGuard cannot inspect or guarantee hidden provider cache hit rates or billing.
> - **ACT-R Activation:** Borrowed from cognitive psychology, ACT-R models memory strength as a power-law blend of *how often* and *how recently* something was used — ensuring actively used decisions surface first while ancient one-off notes gracefully step aside.

---

### 4. Compiled Tier Circuit (`context_controller_circuit.py`) — The Traffic Controller

- **In plain English:** Not every question needs every memory drawer opened. Asking "fix this typo in `ranker.py`" needs source code and AST neighbors, not old archived chats; asking "what did we decide last week?" needs episodic history and past conversations. The Compiled Tier Circuit is a tiny, fast traffic controller that looks at your prompt and decides *how many bytes each memory tier gets*.
- **What it actually does in the build:**
  - Compiles real observed turn outcomes into a compact lookup table (`.agents/working/compiled-tier-circuit-v1.json`, mirrored in C++ via `src/core/compiled_tier_circuit.hpp`).
  - Predicts need scores across tiers (`need_core`, `need_episodic_playbook`, `need_archival_cold`, `need_global_tier`, `need_source_ast`, plus on-demand `conversation_history` strictly on Turn 2+ historical cues).
  - Hybridizes cleanly across all surfaces rather than short-circuiting any pipeline stage.
- **How it communicates:** Read by `adaptive_lod.py`, `turn_router.py`, and `gem-core`; updated incrementally by `scripts/hook_capture.py` whenever real edits, reads, or peer-repo peeks reveal which tiers actually mattered.

> **Teach Me the Technical — Compiled Tier Circuit:**
> - Instead of running a slow second LLM just to choose which files to retrieve ("agentic RAG router"), AnisGuard compiles observed `(intent, tier_used)` history into lightweight deterministic weights. Inference takes **under 1 millisecond** with zero network calls and updates automatically as your workflow evolves.

---

### 5. HeLa Hebbian Memory Graph & 1024-Bit WTA FlyHash Spatial Map

- **In plain English:** In biology, "neurons that fire together wire together." HeLa applies that idea to your codebase and memories: when two files or memory notes are repeatedly edited or retrieved together, HeLa strengthens a link between them. On top of that, a 64-dimensional lexical/trigram projection map lets AnisGuard spot two useful signals in the Bubble Map UI: **Hidden Gems** (files with strong lexical/trigram overlap that aren't linked yet) and **Spatial Drift** (old links between files whose code has since grown apart).
- **What it actually does in the build:**
  - Implemented in `hela_graph.py` (`parse_hela_state`, `reinforce_coedit_files`, `prune_and_backfill_hela_state`, `add_spatial_view`, `_spatial_drift_and_hidden_gem_links`) and `gem-core.cpp` (with `0.70x` file-level co-edit fallback so links survive line edits, plus ghost-node pruning so deleted files never haunt the graph).
  - Surfaces **HeLa Consolidation Candidates** when dense memory clusters mature — always queued for explicit human review (never silently rewriting your core memory).
  - Feeds the interactive **2D Canvas Memory Bubble Map** (`ui/memory-bubble-map.js`), including the opt-in accessible **Drift & Hidden-Gem Overlay** button (`#btn-bubble-drift-overlay`).
- **How it communicates:** Reinforced by `scripts/hook_capture.py` (co-edited files) and `gem-core` (associative recall); inspected through MCP tools (`inspect_hela_lifecycle`, `inspect_hela_consolidations`, etc.) and visualized via `/api/hela-graph` in the Control Panel UI.

> **Teach Me the Technical — Hebbian Learning & FlyHash (Fruit-Fly Hashing):**
> - **Hebbian Learning (HeLa):** A weighted graph where the link weight between two nodes rises when those files/memories are co-activated or co-edited and decays gently if unused. During search, activating one file spreads a small bounded boost to its strongest graph neighbors — helping the AI find coupled files (like a test or a C++ header) even when the prompt didn't name them.
> - **FlyHash (1024-bit WTA):** Inspired by the fruit fly olfactory circuit, FlyHash expands sparse token and character-trigram features into a 1024-dimensional binary space and keeps only the top `k=48` winners (**Winner-Take-All / WTA**). The result is a fast, CPU-friendly locality-sensitive hash (computed in pure C++ with bit-twiddling, zero GPU needed) whose Hamming overlap captures fast lexical/subword near-duplicate overlap (distinct from optional static semantic word embeddings in `src/core/static_embeddings.hpp`).

---

### 6. Debiased PDGD Online Ranker & Privacy-Safe Workstation Global Prior

- **In plain English:** When AnisGuard shows the AI five candidate files and the AI actually opens #3 and edits #4, that's free real-world feedback about which ranking signals (exact word match, AST closeness, HeLa link, recency, etc.) were right. PDGD gently nudges those 8 ranking weights so the next search puts the truly useful files higher — while a tiny, anonymous 8-number summary shares general ranking skill across your workstation so brand-new repos start smart on Day 1.
- **What it actually does in the build:**
  - Weight updates are computed in `unified_learning.py` (Python) using a deterministic online pairwise logistic learner inspired by PDGD; `src/core/continuous_ranker.hpp` (C++17) reads those 8 floats at query time for deterministic scoring.
  - Uses **Debiased PDGD** with three anti-collapse safeguards: **Inverse Propensity Scoring (IPS)** (corrects for the fact that items shown near the top get clicked more just by position), **hard-negative sampling** (learns from tempting wrong matches), and **hub-entropy damping** (prevents one popular file like `server.py` from hogging every search).
  - Maintains a ~250-byte **Global PDGD Prior** (`~/.anisguard/learning/global_pdgd_prior.json`) containing *only* 8 anonymous floating-point weights and update count — zero code, zero filenames, zero project facts.
  - Supports **one-click undo** (`/api/learning/undo`) and exposes every weight in the Transparency Console.
- **How it communicates:** `gem-core` writes compact rank-feature telemetry; `scripts/hook_capture.py` compares what was retrieved against what you actually read/edited and updates `unified_learning.py`; `continuous_ranker.hpp` blends local and global weights using empirical-Bayes shrinkage on the next query.

> **Teach Me the Technical — PDGD, IPS & Empirical-Bayes Shrinkage:**
> - **PDGD (Pairwise Differentiable Gradient Descent):** An online learning-to-rank algorithm that treats each real user interaction as a gentle pairwise preference ("the file actually edited should outrank an unclicked file shown above it") and takes a small bounded gradient step — no massive offline training dataset required.
> - **IPS (Inverse Propensity Scoring):** Down-weights clicks on rank #1 and up-weights clicks on rank #5 so the learner rewards true relevance rather than position bias.
> - **Empirical-Bayes Shrinkage (`α = n / (n + 8)`):** When a brand-new repo has `n = 0` local updates, `α = 0`, so it leans safely on your workstation's 8-float Global Prior. Once the repo accumulates `n = 24` local updates, `α = 0.75`, smoothly shifting control to that repo's own local habits.

---

### 7. Repository AST Library (`repository.sqlite3`) & Verified SQLite Playbooks

- **In plain English:** Searching plain text can't tell the difference between a function definition, an import, and a word inside a comment. AnisGuard maintains a structured SQLite map of your codebase's real building blocks (files, symbols, imports, callers) **plus** a table of **Verified Fix Playbooks** anchored directly to the code's structure — so if someone adds a comment or reformats spacing, the playbook stays trusted, but the instant real code logic changes, AnisGuard automatically flags the playbook as `stale`.
- **What it actually does in the build:**
  - Implemented in `source_graph.py`, `repository_library.py`, `repository_library_controls.py`, and `repository_library_mcp.py`.
  - Stores normalized files, versions, symbol graphs, dependency edges, and observed usage events in `.agents/library/repository.sqlite3`, and exports a static Personalized PageRank sidecar (`graph-ppr-v1.tsv`) for sub-millisecond C++ graph ranking.
  - **`verified_playbooks` table:** Stores proven fix recipes (`title`, `problem`, `fix_summary`, `verification_cmd`, `anchor_paths`) along with each anchor file's **Python AST hash** (or structural normalized hash for non-Python code).
  - Automatically surfaces active playbooks with a `[verified]` badge and verification command ahead of plain Markdown playbooks inside `adaptive_lod.query_playbooks_for_prompt()`.
- **How it communicates:** Queried via MCP (`repository_library_inspect`, `get_repository_dossier`, `query_repository_library`, `query_relationships`) and directly by `adaptive_lod.py` (`quick_neighbors()` for 1-hop AST context and `query_verified_playbooks()`); backed up and restorable with preview/apply transactions.

> **Teach Me the Technical — AST Hashing & Personalized PageRank (PPR):**
> - **AST (Abstract Syntax Tree) Hashing:** Python's `ast.parse` turns source code into its logical tree of functions, statements, and expressions — completely ignoring blank lines, indentation changes, and comments. Hashing `ast.dump(tree)` means formatting cleanup never triggers false staleness, while changing `x * 2` to `x * 3 + 1` changes the hash immediately and flips the playbook to `stale`.
> - **Personalized PageRank (PPR):** The same mathematical idea behind web link authority, applied to your codebase's import/call graph — identifying structurally central hub modules and closely coupled neighbors in 1 hop.

---

### 8. Turn-2+ On-Demand Conversation Insights (`conversation_insights.py`)

- **In plain English:** Sometimes the answer isn't in the codebase — it's in something you and the AI discussed three chats ago. Conversation Insights indexes your local IDE conversation transcripts so when you ask a historical question ("what did we decide last week about X?"), AnisGuard pulls clean, bounded excerpts from those past chats — while spending **literally 0 milliseconds and 0 bytes** on normal coding turns.
- **What it actually does in the build:**
  - Implemented in `conversation_insights.py` and wired selectively into `context_controller_circuit.py`, `adaptive_lod.py`, and `scripts/ordinary_chat_context.py`.
  - Strictly suppressed on Turn 1 (protects KV-cache prefix) and ordinary coding turns; activates only on Turn 2+ when historical/prior-conversation cues are present.
  - Strips raw and HTML-escaped harness tags (`<USER_REQUEST>`, `<CONTEXT_SUMMARY>`, `<SYSTEM_MESSAGE>`), prevents unanswered query echoes, keeps backticks balanced, and caps output cleanly (`<= 12 KB`).
- **How it communicates:** Reads local IDE transcript caches strictly read-only; exposes cache stats inside `anisguard_doctor.py transparency`.

> **Teach Me the Technical — Bounded On-Demand Recall & Tag Sanitization:**
> - **Zero-Cost Gating:** A compiled cue gate (`_CONVERSATION_HISTORY_CUE_RE` + circuit budget slot) keeps the recall path completely dormant unless requested, avoiding both latency spikes and cross-chat distraction on coding turns.
> - **Prompt-Framing Hygiene:** Raw transcripts often contain nested XML tags and half-finished Markdown fences. Stripping control tags and balancing backticks prevents injected excerpts from corrupting downstream prompt parsing or confusing the model.

---

### 9. Multi-Host Hook System & Cryptographically Sealed Runtime

- **In plain English:** Hooks are small helper scripts your AI IDE runs automatically at key moments — when a chat starts, before a prompt is sent, after a tool edits a file, or right before compaction. To make sure no rogue edit or workspace file can hijack your startup hook, AnisGuard freezes a clean snapshot of its runtime files, hashes every file with SHA-256, and verifies those hashes before executing a single line.
- **What it actually does in the build:**
  - **Sealed Runtime Builder (`scripts/prepare_context_runtime.py`):** Walks the exact import closure (74 files) into an immutable `runtime/releases/anisguard-v3.5.0-YYYYMMDD/` bundle with a single cryptographic `runtime_id`.
  - **Startup & Turn Hook (`scripts/ordinary_chat_context.py`):** Launched inside `.agents/hooks.json` / `.codex/hooks.json` via an isolated Python stub (`python3 -I -S -B`) that verifies SHA-256 hashes with `O_NOFOLLOW` before loading.
  - **Behavioral Capture Hook (`scripts/hook_capture.py`):** Handles `PostToolUse`, `PostInvocation`, `PreCompact`, and `Stop` across Antigravity, Codex, Claude Code, and compatible hosts (`schema_mismatch = 0`), capturing real reads/edits in under 50 ms locally.
- **How it communicates:** Exchanges small JSON objects over stdin/stdout with the IDE host; delegates to `adaptive_lod.py`, `unified_learning.py`, `hela_graph.py`, `token_budget.py`, and `global_context.py`.

> **Teach Me the Technical — Isolated Execution (`-I -S -B`) & `O_NOFOLLOW`:**
> - **`python3 -I -S -B`:** Tells Python to run in **Isolated mode** (ignores attacker-controlled `PYTHONPATH` and current working directory imports), skips user site-packages, and writes no `.pyc` clutter.
> - **`O_NOFOLLOW` + SHA-256 Verification:** Opening files with `O_NOFOLLOW` refuses to follow symlinks, preventing symlink-swap attacks, while verifying exact SHA-256 digests guarantees the hook executes only the sealed runtime you approved.

---

### 10. Token Budget Monitor & Compaction Guard (`token_budget.py`)

- **In plain English:** Long chats eventually fill up the AI's context window and trigger automatic compaction — which is the #1 moment AIs lose track of *why* a fix was made or which paths failed. AnisGuard watches your session's estimated token fullness against model-specific limits, takes a gentle early snapshot at 65%, and triggers an automatic pre-compaction memory save at 80% so the next turn picks up right where you left off.
- **What it actually does in the build:**
  - Implemented in `token_budget.py`, `compaction_pipeline.py`, and `scripts/compaction_guard.py`.
  - Tracks per-session byte/token accumulation on every `PostToolUse` event inside `.agents/working/token-budget-v1.json`.
  - At **65%** (`soft_flush`): captures a lightweight progress checkpoint.
  - At **80%** (`auto_compact` / `PreCompact`): writes `.agents/working/precompact-snapshot-v1.json` + appends structured work-journal state and causal checkpoint fields (`why_root_cause`, `rejected_paths`, `owner_intent`, `open_micro_threads`) so Turn 1 after compaction reloads cleanly.
- **How it communicates:** Triggered by `scripts/hook_capture.py` and MCP `record_memory_checkpoint`; consumed by `ordinary_chat_context.py` on post-compaction resume and displayed in `anisguard doctor` / Transparency Console.

> **Teach Me the Technical — Causal Compaction Checkpoints:**
> - Ordinary chat summaries compress *what* happened ("edited `server.py`") and throw away *negative knowledge* ("tried X, failed because of Y"). Recording explicit causal fields (`why_root_cause`, `rejected_paths`, `owner_intent`, `open_micro_threads`) preserves the decision tree itself so post-compaction sessions don't loop back into dead ends.

---

### 11. Four-Mode Cross-Repo Scope, Peer Peek & Symmetric Global Utility

- **In plain English:** Real developers often work across related projects — say an engine repo and an app repo that consumes it. AnisGuard supports four clear operating modes so you never feel trapped in blinders, while guaranteeing that peeking at a sibling repo **never** pollutes or modifies that sibling's files or memory.
- **What it actually does in the build:**
  - Explicit 4-mode `session_mode` contract (`single_repo`, `repo_with_peer_peek`, `global_only`, `observer_read_only`).
  - **`read_only_peer_repos`** in `.agents/shield_config.json`: Lets your active session read linked peer repos seamlessly while enforcing **zero writes** to the peer.
  - **Symmetric Global-Tier Utility (`~/.anisguard/learning/global_tier_utility.json` in `global_context.py`):** Tracks only abstract entry IDs and hit counts (never repo paths or code) and computes a bounded empirical-Bayes ranking multiplier (`[0.85, 1.35]`). When a `PostToolUse` read touches a linked peer repo or useful global rule, both `global_tier_utility.json` and the local `compiled-tier-circuit-v1.json` (`need_global_tier`) learn from it symmetrically.
  - **Observer Mode (`ANISGUARD_OBSERVER_MODE=1`):** Strictly read-only inspection across multiple repos — **0 disk writes, 0 HeLa mutations, 0 PDGD mutations**.
- **How it communicates:** Configured per repo in `.agents/shield_config.json`; enforced by `global_context.py`, `scripts/hook_capture.py`, and `gem-core`.

> **Teach Me the Technical — Symmetric Local/Global Separation & Observer Guard:**
> - **Why separate tiers instead of one giant shared brain?** Mixing two codebases' memories into one graph causes "cross-repo bleed" (suggesting files or conventions from Repo A while editing Repo B). Separating *local facts* (per-repo `.agents/`) from *abstract utility & ranking priors* (`~/.anisguard/`) gives you cross-project intelligence with zero bleed.
> - **Observer Mode Invariant:** Every writer function checks `_global_utility_write_blocked()` / `_is_read_only_env()` before touching disk, verified automatically by Gate 5 of `verify_finish_line.py` (`mutated_files = 0`).

---

### 12. Liaison Bridge, Source Lens & Capability Backpack / Skill Vault

- **In plain English:** Beyond memory and code search, AnisGuard includes three specialist toolkits that plug into the same backbone: **Liaison** (clean, signed handoffs and identity cards when talking to external/companion AI hosts), **Source Lens** (safe deep code/binary inspection and flow analysis), and the **Capability Backpack / Skill Vault** (automatically reminding the AI which local skills and tools fit the current task without bloating every turn).
- **What it actually does in the build:**
  - **Liaison (`liaison.py`, `liaison_host.py`, `liaison_station.py`, `liaison_superpleb.py`, `liaison_adapter.py`):** Preview/apply/reverse safe handoffs and SHA-256-signed Liaison Identity Cards (enforcing clean model parameter contracts and blocking secret leakage).
  - **Source Lens (`source_graph.py`, `source_lens_*.py`, `tools/source-lens/`):** Sandboxed structural graph & optional ELF/code analysis workbench.
  - **Capability Backpack & Skill Vault (`capability_backpack.py`, `capability_broker.py`, `skill_vault.py`):** Indexes local skills and recommends relevant turn capabilities on demand (`recommend_turn_capabilities` MCP tool, plus Turn-1 compact backpack summary).
- **How it communicates:** Exposed through MCP tools (`liaison_*`, `recommend_turn_capabilities`, `execute_context_flow`), local HTTP endpoints (`/api/liaison*`, `/api/source-lens/*`), and the Antigravity side-pane plugin (`plugins/anisguard-antigravity/`).

> **Teach Me the Technical — Preview / Apply / Reverse Transactions & Canonical Digests:**
> - **Preview → Apply → Reverse:** High-impact operations (binding clients, deploying hooks, restoring SQLite backups, running Liaison changes) first generate a hash-bound preview receipt (`preview_id`) showing every exact file diff. Applying verifies nothing drifted since preview, and Reverse restores exact pre-image snapshots atomically.
> - **Canonical SHA-256 Identity Card:** Serializes non-secret capability metadata with sorted keys so two different languages (Python and TypeScript) produce the exact same cryptographic fingerprint byte-for-byte.

---

### 13. Control Panel UI, Learning & Transparency Console, Bubble Map & `anisguard doctor`

- **In plain English:** You should never have to wonder "is this actually working, or is it a black box?" AnisGuard includes a local web control panel (on both Linux and Windows), an IDE side-pane plugin, an interactive visual map of your memory graph, and a one-command health check CLI so you can inspect every metric, see every learned weight, repair drift, or export a privacy-redacted support bundle in seconds.
- **What it actually does in the build:**
  - **Loopback Web Servers (`server.py` on Linux/macOS, `server.ps1` on Windows):** Strictly bound to `127.0.0.1` with CSRF token protection — never exposed to the public network.
  - **WCAG AA Accessible UI (`ui/index.html`, `ui/app.js`, `ui/memory-bubble-map.js`, `ui/learning-lab.js`, `ui/repository-library.js`, `ui/liaison-station.js`):**
    - **Learning & Transparency Panel:** Live view of PDGD weights (with 1-click Undo), Compiled Tier Circuit rows, HeLa graph stats & pending consolidation queue, Verified Playbooks (`active`/`stale`), Global Tier Utility, Conversation Insights cache, and Token Budget.
    - **2D Memory Bubble Map (`ui/memory-bubble-map.js`):** Interactive zoomable map of memory clusters with the opt-in **Drift & Hidden-Gem Overlay** (`#btn-bubble-drift-overlay`).
  - **IDE Side-Pane Plugin (`plugins/anisguard-antigravity/`):** Embeds the live status console directly inside the IDE side panel via MCP Apps.
  - **CLI Diagnostics (`scripts/anisguard_doctor.py`, `live_pulse.py`):**
    - `anisguard_doctor.py doctor --repo <path>` — 10-point live health audit.
    - `anisguard_doctor.py transparency --repo <path>` — full JSON learning & state snapshot.
    - `anisguard_doctor.py support-bundle --repo <path>` — strictly redacted diagnostic bundle safe to share.
- **How it communicates:** The UI talks exclusively to `127.0.0.1` JSON endpoints (`/api/transparency`, `/api/doctor`, `/api/hela-graph`, `/api/live-pulse`, `/api/learning/undo`, etc.); the server reads on-disk state and probes `gem-core` cleanly.

> **Teach Me the Technical — Loopback Binding, CSRF Tokens & WCAG AA:**
> - **Loopback-Only (`127.0.0.1`):** Listening only on loopback guarantees no other device on your Wi-Fi or LAN can hit your local AnisGuard control panel unless you intentionally tunnel it.
> - **CSRF Protection:** State-changing POST requests require a per-session secret token, stopping malicious websites in another browser tab from triggering local actions.
> - **WCAG AA Accessibility:** Verified with `@axe-core/playwright` (0 violations) — semantic `<button>` controls, proper `aria-pressed` states, keyboard navigation, and readable color contrast.

---

### 14. Security Shield & Opt-In Verification Harness Kit

- **In plain English:** Two layers of defense protect your machine and code quality. First, the **Security Boundary** enforces strict repository/symlink isolation, escapes untrusted-data XML/JSON frames, runs a secondary known-signature tripwire (`isPoisoned()`) during indexing, enforces safe atomic file writes, and scrubs private paths before public releases. Second, the **Opt-In Verification Harness Kit** brings AnisGuard's tamper-locked judge, silent-error blocker, and flight log to any repository you want to harden.
- **What it actually does in the build:**
  - **L1/L2 Untrusted-Data Boundary (`gem-core.cpp` + `adaptive_lod.py` + `mcp_server.py`):** Wraps retrieved repository evidence inside escaped untrusted-data frames (`<untrusted_workspace_data>` / `<anisguard_repository_evidence>`) and applies a secondary known-signature substring tripwire (`isPoisoned()`, `[ANIS Shield] BLOCKED POISONED CHUNK`) during indexing. Structural isolation—not regex string matching—is the primary defense against indirect prompt injection.
  - **Atomic Safe File I/O (`O_NOFOLLOW`, `O_EXCL`, `os.replace`, `fcntl`/`msvcrt.locking`):** Prevents partial corrupt writes on crashes and symlink traversal attacks across both Linux and Windows.
  - **Public Release Hygiene (`scripts/package_release.py`, `scripts/check_public_artifacts.py`, `scripts/export_public_source.py`):** Allowlist-only public packaging, private-marker scanning, no-history developer source export, CycloneDX SBOM generation, and `SHA256SUMS` verification.
  - **Opt-In Verification Harness Kit (`scripts/verification_harness_kit.py`):** Scaffolds `.anisguard-harness/` with `JUDGE_MANIFEST.sha256` tamper-lock, zero-dependency Python AST anti-amputation checker (blocks unannotated `except: pass` & unapproved test skips), black-box command runner, and append-only `FLIGHT_LOG.md`.
- **How it communicates:** Runs inline inside `gem-core` indexing, hook file writes, CI checks (`scripts/ci.sh fast`, `scripts/check_complexity.py`, `scripts/check_mcp_schema_safety.py`), and opt-in per-repo `verification_harness_kit.py verify` invocations.

> **Teach Me the Technical — Atomic Writes, SAST & Structural Truthfulness:**
> - **Atomic Write (`temp file + fsync + os.replace`):** Instead of overwriting a JSON file directly (which leaves a half-written corrupt file if power drops), AnisGuard writes a brand-new temp file, flushes it, and atomically swaps its directory pointer in one kernel step.
> - **Structural Truthfulness (External Judge):** By cryptographically locking the grading scripts separately from the code being edited, the verification system removes the incentive to weaken tests or hide exceptions — turning honest engineering into the default outcome.

---

### 15. Toggleable Nuance Primitives & Two-Door Self-Teaching MCP (`nuance_harvest.py`)

- **In plain English:** Four fine-grained nuance upgrades handle tricky real-world prompts without adding upfront bloat — and every single one can be toggled ON, OFF, or `shadow` for honest A/B testing:
  1. **Explicit Intent & Negation Polarity (`ANISGUARD_INTENT_POLARITY=1|0`):** Explicit constraints (*"only inspect, do NOT touch billing.py"*) strictly outrank learned priors — stripping negated targets from queries and shielding read-only PDGD feedback from accidental negative pollution.
  2. **Cross-Layer Architectural Coverage (`ANISGUARD_CROSS_LAYER_PACK=1|0`):** Groups 1-hop AST neighbors by architectural area so connected layers (e.g., UI + backend + scripts + tests) stay represented instead of one folder monopolizing every neighbor slot.
  3. **Active Repo Negative Invariants (`ANISGUARD_NEGATIVE_INVARIANTS=1|0`):** Surfaces matching repo-owned `"NEVER / DO NOT / AVOID"` Core Memory guardrails on Turn 2+ only when the prompt overlaps concrete domain cues.
  4. **Shadow-Ready Sequential Workflow Predictor (`ANISGUARD_SEQUENTIAL_PREDICTOR=shadow|on|off`):** Combines variable-order Markov suffix smoothing (`TemporalDirichlet`) with 2-step discounted `SuccessorModel` occupancy over ordered edit histories. Defaults to **`shadow`** (records transitions and tracks live Top-3 hit-rate in `anisguard doctor transparency` with **0 prompt bytes** until toggled `on`).
- **Two-Door Self-Teaching MCP (Zero Turn-1 Bloat):**
  - **Door 1 (`anisguard-memory`, `gem-core mcp`):** Supports `ANISGUARD_MCP_PROFILE=discover` (7 tools instead of 38). Calling `discover_anisguard_tools` returns matching tool schemas classified by door (`agent_rag`, `background_plumbing`, `console_admin`) plus an on-demand Tier-2 **`workflow_guide`** — teaching the AI how to use AnisGuard with **0 extra Turn-1 bytes**.
  - **Door 2 (`anisguard_console`, `plugins/anisguard-antigravity/mcp_app_server.py`):** Hosts the native side-pane Console UI, stacked skills (`search_skill_vault` / `load_vault_skill`), and the domain-collapsed **`console_admin_router`** (`help`, `doctor`, `hela`, `settings`, `liaison`, `library`, `nuance`).

---

## Part 4 — End-to-End Integration & Communication Matrix

| From | To | Channel / Protocol | Typical Latency | Safety / Privacy Boundary |
| :--- | :--- | :--- | :---: | :--- |
| **IDE / AI Host** | **Startup & Turn Hook** (`ordinary_chat_context.py`) | Subprocess JSON over stdin/stdout (SHA-256 verified `-I -S -B` loader) | `15–500 ms` | Verifies 74-file sealed closure before running; `O_NOFOLLOW`; zero blinders |
| **IDE / AI Host** | **Capture Hook** (`hook_capture.py`) | Subprocess JSON over stdin/stdout (`PostToolUse`, `PreCompact`, `Stop`) | `< 50 ms` local | Never blocks IDE; respects Observer Mode; zero writes to peer repos |
| **IDE / AI Host** | **Native Engine** (`gem-core mcp`) | MCP JSON-RPC 2.0 over stdio (38 schema-validated tools) | `40–360 ms` cold | Client-owned process; 0 idle background daemons; explicit `repo_scope` |
| **Python Context Engine** | **`gem-core` Index** | Zero-copy `mmap` (`AGMMAP01` `.agbin`) + hot-overlay | `~4–360 ms` | Canonical single index per repo; blocks prompt-injection chunks at index time |
| **Python Modules** | **Repository Library** (`repository.sqlite3`) | Local SQLite (`PRAGMA foreign_keys = ON`) + `graph-ppr-v1.tsv` | `< 5 ms` reads | Strict canonical project scope; preview/apply/reverse backup restore |
| **Local Repo Learning** | **Workstation Priors** (`~/.anisguard/learning/`) | Atomic `O_NOFOLLOW` JSON (`global_pdgd_prior.json`, `global_tier_utility.json`) | `< 5 ms` | **Zero repo paths, zero source snippets, zero secrets** — abstract stats & 8 floats only |
| **Active Repo Session** | **Peer Repository** (`read_only_peer_repos`) | Direct read-only file access + local peer-hit counter | Instant | **Hard write lock:** 0 disk/HeLa/PDGD mutations in the peer repo |
| **Browser / Side-Pane UI** | **Control Panel Server** (`server.py` / `server.ps1`) | Loopback HTTP JSON (`http://127.0.0.1:<port>/api/*`) + CSRF token | `< 50 ms` | Loopback-only; redacted support bundle; 1-click learning undo |

---

## Part 5 — "Teach Me the Tech" Quick-Reference Cheat Sheet

Use this table as a 3-minute glossary to translate every technical term in AnisGuard into plain English:

| Technical Term | Plain-English Meaning | What It Does Inside AnisGuard |
| :--- | :--- | :--- |
| **`mmap` / Zero-Copy (`AGMMAP01`)** | Reading a book straight off the shelf without photocopying every page onto your desk first. | Lets `gem-core` open a 90 MB index in milliseconds using ~85 MB peak RAM. |
| **Hot-Overlay (`patchMappedIndexIncrementally`)** | Putting sticky notes on the 3 pages you just edited instead of reprinting the whole book. | Keeps search sub-second right after editing 1–32 files. |
| **BM25F** | Smart keyword search that gives extra weight to titles, filenames, and symbol names. | First-stage exact code and memory recall inside `gem-core`. |
| **RRF (Reciprocal Rank Fusion)** | Combining multiple top-10 lists fairly by rank order so no single noisy score dominates. | Merges keyword, fuzzy, AST graph, and FlyHash semantic rankings cleanly. |
| **CRAG (`[LOW_CONFIDENCE]`)** | Admitting "I didn't find a strong match" instead of guessing wildly. | Flags weak retrieval results so the AI verifies directly instead of hallucinating. |
| **KV-Cache Prefix Identity** | Keeping the opening paragraph of a prompt byte-for-byte identical so the LLM skips re-reading it. | Makes Turn 1 fast, cheap, and deterministic (`kv_prefix_identical = true`). |
| **Adaptive LOD (Level of Detail)** | Showing sharp detail for what matters right now and clean summaries for background items. | Packs Turn 1 and Turn 2+ cleanly inside tight byte caps with 0 broken backticks. |
| **ACT-R Activation** | Memory strength based on recency + frequency (from human cognitive science). | Keeps active work sharp while old noise fades gracefully. |
| **Compiled Tier Circuit** | A fast pre-computed traffic controller that budgets how much each memory drawer gets. | Routes coding vs historical vs cross-project queries in `< 1 ms` without an extra LLM. |
| **HeLa (Hebbian Learning)** | "Files edited together stay linked together." | Spreads bounded association boosts to coupled files and powers the Memory Bubble Map. |
| **64-D / 1024-bit FlyHash** | Fruit-fly-inspired binary fingerprint that measures meaning similarity using fast CPU math. | Powers zero-GPU semantic recall, Zstd cold archive search, and Drift / Hidden-Gem overlays. |
| **Debiased PDGD + IPS** | Learning from real file reads/edits while correcting for top-of-list click bias. | Continuously improves the 8 ranking weights from real usage, with 1-click Undo. |
| **Empirical-Bayes Shrinkage** | Blending a general starting rule with local evidence smoothly as local data grows. | Lets new repos start smart from your 8-float Global Prior without leaking repo data. |
| **AST Hash (Verified Playbooks)** | Fingerprinting a file's *code logic* while ignoring comments and spacing. | Keeps fix recipes `[verified]` through formatting edits, but marks them `stale` on logic changes. |
| **Bitemporal Validity** | Tracking both *when something was true* and *when it was superseded*. | Prevents outdated rules from leaking into today's prompts while preserving audit history. |
| **Observer Mode** | "Look, don't touch" inspection mode. | Allows auditing any repo with guaranteed `0` disk, HeLa, or PDGD mutations. |
| **MCP (Model Context Protocol)** | Standardized plug-and-play socket letting AI assistants call local tools cleanly. | Exposes all 38 AnisGuard memory, library, settings, and liaison tools over stdio. |
| **SHA-256 Sealed Runtime & Judge Lock** | Tamper-evident wax seal on scripts and grading rules. | Guarantees hooks and verification judges haven't been silently altered. |
