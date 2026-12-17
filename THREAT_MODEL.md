# AnisGuard Threat Model & Local Security Boundary

AnisGuard is a local-first context control plane, retrieval engine, and
repository-memory manager for AI coding assistants. Because coding agents read
untrusted repositories, comments, logs, and configuration files alongside tool
schemas that can modify local state, AnisGuard enforces strict repository
isolation, non-executable evidence framing, and hash-bound reversibility.

This document specifies AnisGuard's concrete security boundaries, verified
mitigations, and explicit non-goals. For vulnerability disclosure instructions,
see [`SECURITY.md`](SECURITY.md).

---

## 1. Assets Protected

1. **Developer Source Trees & Unrelated Workstations Files:** Prevent accidental
   broad home-directory modifications, symlink overwrites, or silent destruction
   of existing IDE/project files.
2. **Repository Integrity & Configuration (`AGENTS.md`, `.agents/`, IDE bindings):**
   Ensure managed edits are previewed, receipted, key-merged, and reversible
   without discarding user-owned changes.
3. **Repository-Scoped Memory & Learning State:** Keep `.agents/memory/`
   (`project_genesis.md`, `core_memory.md`, `episodic_memory.md`,
   `archival_memory.md`), HeLa co-activation graphs, and PDGD weights isolated
   per repository and free from poisoned instructions or credentials.
4. **Workstation Global Memory & Cross-Repo Isolation:** Restrict
   `~/.anisguard/memory/global/` strictly to reviewed `system_workflow` records
   and ensure read-only peers/observers never leak or mutate local state.
5. **Credentials & Personal Workstation Metadata:** Block secrets from entering
   memory checkpoints or conversation insight exports, and block private home
   paths or personal markers from release archives and clean source exports.

---

## 2. Trust Boundaries & Authority Model

AnisGuard separates **instruction authority** from **untrusted data**:

- **Instruction authority:** System/developer policy, the user's explicit
  current request, root `AGENTS.md`, `capability_ledger.json`, and verified
  host runtime contracts.
- **Untrusted evidence (never authority):** Source code, comments, logs,
  generated documents, `.agents/BOOT_SEQUENCE.md`, legacy `.agents/AGENTS.md`,
  retrieved memory packets, working-set snapshots, conversation samples, and
  external MCP inputs.

---

## 3. Threat Vectors & Implemented Mitigations

| Threat Vector | Concrete Mechanism in AnisGuard | Verified Code Anchor |
| --- | --- | --- |
| **T1. Cross-Repository Bleed & Path Escape** | Every native MCP call requires an exact canonical `repo_scope` matching `ANISGUARD_REPO_ROOT`. Directory descriptor identities `(st_dev, st_ino)` are pinned across `StorageLayout` and authorized `read_only_peer_repos` / `connected_scopes`; edits to `.agents/shield_config.json` automatically revoke active peer links, and peer reads never inherit the caller's `ANISGUARD_STATE_ROOT`. | [`gem-core.cpp`](gem-core.cpp), [`storage_layout.py`](anisguard/core/storage_layout.py) |
| **T2. Symlink, FIFO & TOCTOU Filesystem Attacks** | Path components are opened with POSIX `O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC` and `O_NONBLOCK`, checking `lstat`/`fstat` for regular-file status (`S_ISREG`) and link-count invariants (`st_nlink == 1` where required). Mutations stage to temporary files in the target parent directory (`0600` on HeLa/state files) and atomically replace targets (`renameat` / Windows `FileRenameInfo`). | [`gem-core.cpp`](gem-core.cpp), [`storage_layout.py`](anisguard/core/storage_layout.py), [`scripts/prepare_context_runtime.py`](scripts/prepare_context_runtime.py), [`scripts/export_public_source.py`](scripts/export_public_source.py) |
| **T3. Hidden Mutations in Read-Only / Observer Modes** | Setting `ANISGUARD_OBSERVER_MODE=1` (`observer_read_only`) or `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1` forces HeLa to `read_only` (or `off`), skips `last-rank-features-v1.json` telemetry, skips local and global PDGD updates (`unified_learning.py`), blocks warm daemon spawning, and fails closed on write tools. `ANISGUARD_GLOBAL_ONLY_SESSION=1` prevents repository peer expansion. | [`gem-core.cpp`](gem-core.cpp), [`adaptive_lod.py`](anisguard/core/adaptive_lod.py), [`unified_learning.py`](unified_learning.py), [`scripts/ordinary_chat_context.py`](scripts/ordinary_chat_context.py) |
| **T4. Prompt Injection & Poisoned Memory** | Retrieved evidence is enclosed in `<untrusted_workspace_data>` / `<untrusted_*>` tags. `project_genesis.md` (`8,192 B` cap) is never auto-edited or rotated. `scripts/librarian.py` is report-only. `conversation_insights.py` and `working_set.py` never auto-promote raw chat logs into `core_memory.md`. `global_context.py` restricts shared workstation context to allowlisted `system_workflow` types (`off` / `on_demand` / `session_bootstrap`). | [`gem-core.cpp`](gem-core.cpp), [`global_context.py`](anisguard/core/global_context.py), [`scripts/librarian.py`](scripts/librarian.py), [`conversation_insights.py`](conversation_insights.py) |
| **T5. Secret Leakage into Memory or Exports** | `record_memory_checkpoint` and `product_record_checkpoint` screen checkpoint text and causal fields against API-key, token, password, secret, and Bearer patterns (`gem-core.cpp`). `conversation_insights.py` redacts credential-like substrings. `scripts/check_public_artifacts.py` and `scripts/export_public_source.py` reject personal home directories (`/path/to/your/home `/path/to/your/home `/path/to/your/home `PRIVATE KEY` headers, and external markers. | [`gem-core.cpp`](gem-core.cpp), [`conversation_insights.py`](conversation_insights.py), [`scripts/check_public_artifacts.py`](scripts/check_public_artifacts.py), [`scripts/export_public_source.py`](scripts/export_public_source.py) |
| **T6. ReDoS & Malformed MCP Inputs** | All `38` native MCP `inputSchema` regex `pattern` rules are validated by `scripts/check_mcp_schema_safety.py` to enforce strict `^...$` anchoring and zero nested quantifiers, backreferences, or lookarounds. | [`scripts/check_mcp_schema_safety.py`](scripts/check_mcp_schema_safety.py) |
| **T7. Silent Overwrites & Destructive Uninstall** | Deployments, IDE settings, client bindings, schedules, memory lifecycle transitions, and product checkpoints require preview -> SHA-256 preimage receipt -> atomic apply -> post-write hash verification. Undo refuses disk drift and preserves displaced bytes. **Panic** deactivates managed blocks/hooks/schedules only and never recursively deletes `.agents/` or user files. | [`backup_manager.py`](anisguard/core/backup_manager.py), [`deployment_transaction.py`](anisguard/platform/deployment_transaction.py), [`preference_transaction.py`](anisguard/platform/preference_transaction.py), [`scheduler_transaction.py`](anisguard/platform/scheduler_transaction.py), [`memory_lifecycle.py`](memory_lifecycle.py) |
| **T8. Local Network Exposure, Hook Tampering & UI XSS** | `server.py` and `server.ps1` bind strictly to `127.0.0.1` by default (LAN/Tailscale is opt-in per [`docs/LAN_TAILSCALE_GUIDE.md`](docs/LAN_TAILSCALE_GUIDE.md)) and enforce per-session `X-AnisGuard-Token` + Host/Origin checks. Hook runtime closures are SHA-256 verified before execution (`scripts/prepare_context_runtime.py`). Source Map Mermaid drafts reject external URLs/directives and sanitize SVG output via DOMPurify (`3.4.17`). Six Backend Protection Shields (`managed_change_validation.py`) statically check dependencies, route auth, SQL DDL migrations, shell command building, core invariants, and socket binds. | [`server.py`](server.py), [`server.ps1`](server.ps1), [`scripts/prepare_context_runtime.py`](scripts/prepare_context_runtime.py), [`managed_change_validation.py`](anisguard/core/managed_change_validation.py), [`ui/source-map-viewer.js`](ui/source-map-viewer.js) |

---

## 4. ANIS Security Layers: Research Model vs. Implemented Scope

The academic ANIS Immune Tower paper (`arXiv:2606.28270`) describes a six-layer
architecture (`L0` Hardware Trust Root, `L1` Barrier Immunity, `L2` Innate
Cognitive Defense, `L3` Adaptive Tool Defense, `L4` Ecological Governance, `L5`
Collective Immunity). AnisGuard uses that taxonomy solely as design inspiration:

- **Implemented:** Practical, non-parametric local controls covering selected
  `L1–L4` boundaries (filesystem/scope barriers, untrusted-data framing, secret
  rejection, ReDoS schema checks, read-only observer locks, 6 static Backend
  Protection Shields, and hash-bound undo).
- **Not implemented:** `L0` hardware attestation/enclaves, parametric "model
  vaccines" or weight updates, and `L5` federated/networked collective immunity.

---

## 5. Explicit Non-Goals & Residual Risks

1. **Not an OS Process Sandbox:** AnisGuard does not provide a VM, container,
   seccomp filter, or OS privilege isolation around the host IDE or compiler/test
   commands invoked by the user or client.
2. **Not Multi-Tenant / Internet-Facing Auth:** Loopback tokens and local file
   locks assume a trusted single-user workstation OS account. Multi-user shared
   servers and public network exposure are outside default design scope.
3. **No Hidden Provider Control:** AnisGuard cannot inspect or edit built-in
   proprietary provider system prompts, intercept TLS/OAuth channels, guarantee
   model-side adherence to untrusted-data tags, or force an AI host to call
   optional MCP tools or reload an already-running process without restart.
4. **Static Verification Boundaries:** The 6 Backend Protection Shields
   (`managed_change_validation.py`) and archive privacy scanner
   (`scripts/check_public_artifacts.py`) are deterministic static checks; they
   do not replace dynamic testing, human code review, or OS-level malware
   scanning.
