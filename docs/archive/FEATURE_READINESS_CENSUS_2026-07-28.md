# AnisGuard Feature Readiness Census — 2026-07-28

Role: superseded July 28 readiness snapshot retained as historical evidence.
This is an engineering scorecard, not a marketing claim. Current structured
capability and task state lives in `capability_ledger.json` and its generated
views; the scores below must not be reported as current readiness.

## How the percentage is calculated

The denominator is the 19 user-visible capability families below. Each family
receives one maturity score:

- `0` — absent;
- `1` — designed, locked, or deliberately unavailable;
- `2` — materially wired in source, but incomplete or platform-limited;
- `3` — wired and covered by current automated evidence;
- `4` — accepted through a fresh supported client or visible target-machine
  workflow during this recovery.

The score does not award level 4 for a config file, passing unit test, old
acceptance result, or successful build. Equal weighting is used so the formula
is reproducible; it is not a claim that every feature has equal safety impact.

## Current census

| ID | Capability family | Score | Strongest current evidence | Remaining boundary |
| --- | --- | ---: | --- | --- |
| F01 | Bounded project discovery and exact GUI-selected deploy scope | 3 | Python and PowerShell paths plus automated tests | Visible messy-directory acceptance |
| F02 | Managed guardrail and instruction merges | 3 | Both deployers and mixed-content tests | Fresh client instruction discovery |
| F03 | Panic preview and preservation-first deactivation | 3 | Linux and PowerShell mixed-content integration tests | Visible Windows task/client acceptance |
| F04 | Receipt-v2 Undo, drift refusal, and displaced-byte preservation | 3 | Python and PowerShell recovery tests | Interrupted-write and visible upgrade drill on Windows |
| F05 | Repository-local native BM25 index and bounded evidence packets | 3 | Native, Python protocol, and packet tests | Fresh supported-client retrieval after packaging |
| F06 | Scoped MCP boundary and bounded inspection tools | 3 | Protocol and out-of-scope rejection tests | Fresh Antigravity, Codex, and VS Code discovery |
| F07 | Episodic checkpoint, deduplication, status, and rotation | 3 | Native tests and current live protocol checkpoint | Fresh-client checkpoint/status acceptance |
| F08 | Three repository tiers plus auxiliary lifecycle accounting | 3 | Native schema-2 health separates the core/episodic/archival tiers from journal/pattern auxiliaries and reports known counts, recovery, and rotation. HeLa H2b adds long-rotation typed retirement and reviewed promotion. T304 adds explicit Python contradiction, supersession, expiry, staleness, and archive transactions with archive-first apply, hash receipts, exact recovery payloads, and drift-safe reverse; the librarian is report-only. | Native MCP/UI lifecycle mutation, scheduled reviewed maintenance, semantic usefulness evaluation, and fresh-client acceptance |
| F09 | Three shared global tiers and reviewed promotion | 3 | Explicit tier-scoped native retrieval plus proposal/review tests | Public UI and fresh multi-client acceptance |
| F10 | Identity Firewall, deliberate engineering rules, and optional Claude bridge | 3 | Shared config keys reach both deployers and focused tests | Behavior evaluation in each advertised client |
| F11 | IDE settings, Antigravity preferences, AI credits, browser policy, and global prompt block | 3 | Key-level merges, receipts, and backend tests | Revalidate current client semantics and fresh-session loading |
| F12 | Auto-Shield only-new background deployment and deactivation | 3 | Both backend toggles and platform integration tests | Real Windows Task Scheduler and Linux timer acceptance |
| F13 | Continuous live enforcement | 2 | Explicit Linux Python watcher option, off by default | Windows parity and behavior/false-positive evaluation |
| F14 | Target-aware local context and packet estimator | 3 | Both backends, frontend, CLI measurement tool, and tests | Provider-reported usage adapter if a provider exposes reliable metrics |
| F15 | Canonical frontend, status model, and help | 3 | One `ui/` tree plus browser tests and corrected help contract | Observed runtime/client status instead of mainly disk/config status |
| F16 | Specialist profiles, skills, repository descriptors, and public instruction packs | 2 | Nine local profiles and four skills; architecture documented | Descriptor selection plus no-overwrite preview/apply/reverse and curated public packs |
| F17 | Plugin Context Manager | 3 | Cross-platform catalogue uses one packaged adapter contract, bounded fixed-depth metadata/provenance reads, exact installed versions where declared, repository/user/bundled/third-party/cache/staging/dormant/preserved/incompatible/unknown classification, duplicate candidates, UI client/type/state filters, and Python/PowerShell/browser tests; mutation stays locked | Selection, dependency/collision plan, exact preview, staged receipted apply, drift-safe reverse, and fresh-client acceptance |
| F18 | Reproducible public packages and fresh cross-platform/client acceptance | 1 | Allowlist packager and non-publishing CI exist | Rebuild new artifacts; visible Windows/Linux install/upgrade; fresh client matrix; hashes/signing |
| F19 | Antigravity owner-control hook | 3 | Documented workspace-hook schema; selected-repository preview; exact SHA-256 apply/reverse receipts; collision, symlink, foreign-scope, and drift refusal; Python, PowerShell, HTTP, package, and browser tests | Fresh Antigravity loading, visible `force_ask`/deny/loop-cap behavior, and real Windows acceptance |

Current score: **51 / 76 = 67% public-product maturity**.

If level 3 is treated as the ceiling for implementation plus automation, the
same evidence is **51 / 57 = 89% source-and-automated-contract completion**.
The difference is deliberate: a mostly recovered source tree is not yet a
publicly accepted product.

## What this recovery actually removed or retired

| Change | Classification | Reason |
| --- | --- | --- |
| Recursive deletion of repository `.agents` during Windows Panic | Dangerous behavior removed | Could destroy user instructions, skills, hooks, and evolved memory |
| Whole-file deletion of `.aiexclude` and `.copilotignore` during removal | Dangerous behavior removed | Filename ownership was not proof of content ownership |
| Default-looking memory/container cleanup in repair | Dangerous behavior removed | Signature matching and empty-container guesses were not safe deletion proof |
| One-way global plugin relocation and router rewriting during ordinary deploy | Feature locked, not silently deleted | It had no safe preview, receipt, reverse, or client-acceptance contract |
| Fabricated universal “tokens saved” and compression-efficiency display | Misleading claim removed | Local bytes cannot prove provider prompt usage or billing |
| Automatic GitHub release publication from a partial gate | Unsafe release path retired | Replaced by non-publishing, read-only CI pending explicit release acceptance |
| Deprecated `/api/arxiv-search` endpoint | Historical network feature retired | Research citations remain documentation inputs; the local product no longer presents a stale research-search service |
| Fixed 8,000-character “Token Guillotine” story | Obsolete behavior/claim replaced | Current native retrieval uses tested mode-specific packet budgets |
| Unconditional ReflexShield rewriting | Default changed, capability retained | Continuous enforcement is now an explicit advanced Linux option, off by default |
| Community/Lite duplicate frontend layouts | Historical duplicate product surfaces retired | `ui/` is the single canonical frontend |

None of the following was removed in this recovery: the canonical UI, Python
backend, PowerShell fallback, native BM25/MCP runtime, repository and global
memory tiers or auxiliary lifecycle files,
`backup_manager.py`, `settings_optimizer.py`, runtime adapters, Panic, Undo,
Identity Firewall, Auto-Shield, or repository-scoped retrieval.

## What is working, and what “working” means here

The latest recovery test record covers:

- 188 Python tests;
- 12 native C++ tests;
- 6 browser/frontend tests;
- 35 PowerShell fallback integration assertions;
- Bash and PowerShell syntax/compatibility checks, MinGW compilation, package
  allowlist checks, formatting, and `git diff --check`.

Those results establish source and automated-contract behavior. They do not
establish that the stale `AnisGuard-Windows.zip` contains the recovery, that a
fresh Antigravity/Codex/VS Code process loaded it, or that Windows Task
Scheduler and visible desktop upgrade behavior succeeded on real hardware.

Test-runner caveat: `.venv/bin/pytest -q` currently omits the repository root
from the import path and fails while collecting `context_estimator.py`.
`.venv/bin/python -m pytest -q`, the repository-correct module invocation,
passes all 188 tests. Normalize the direct-console invocation before release so
contributors do not mistake an import-path difference for a product failure.

## F08 observability tranche — source evidence only

This row records the 2026-07-29 continuation without promoting it to package or
fresh-client acceptance.

| Contract field | State | Evidence |
| --- | --- | --- |
| Stable ID and purpose | `verified` | F08 keeps repository continuity bounded across exactly three tiers: core, episodic, and archival. Journal and pattern files are auxiliary lifecycle accounting. |
| Control and default | `partial` | Repository memory remains the optional `cb-repomemory` deploy choice; health is a read-only native MCP status operation. |
| Scope | `verified` | `get_memory_status` still requires the exact process-bound `repo_scope`; no workstation or foreign repository is inspected. |
| Native consumer | `verified` | `gem-core.cpp` builds schema-2 health for three repository tiers, three global tiers, and separately labelled auxiliary surfaces while retaining compatibility presence fields. |
| Known versus unknown state | `verified` | Episodic/archive counts and timestamps are reported when evidenced; unsupported stale, review, contradiction, core, and pattern counts are JSON `null`, not fabricated zeros (`gem-core.cpp:683-755`). |
| Rotation evidence | `verified` | Future native rotations add `Archived-at` while retaining the complete archived episode (`gem-core.cpp:523-527`, `gem-core.cpp:593-635`). |
| Preservation and recovery | `verified` | Status remains read-only except for completing an already-staged episodic recovery transaction; no core or pattern mutation path was added. |
| Help match | `verified` | Technical help and repository/global tooltips state the 3 + 3 tier boundary, implemented reviewed generated-state retirement, and the still-unavailable semantic/core promotion lifecycle. |
| Focused tests | `focused-tested` | `bash test-core.sh` passed 12 native tests; `.venv/bin/python -m pytest -q scripts/test_native_mcp.py` passed 1 executable protocol test on 2026-07-29. |
| Package/live-client state | `unknown` | No package was built or inspected, and no fresh Antigravity, Codex, VS Code, or Windows client was launched in this tranche. |

## Next completion tranche

1. Design the hash-bound transaction for core/pattern proposal, review,
   promotion, contradiction, supersession, and retirement; then expose the
   schema-2 tier and auxiliary-surface health report in a review UI without
   loading raw memory.
2. Build repository descriptors and instruction-pack preview/apply/reverse
   without overwriting existing developer instructions.
3. Extend Plugin Context P1 into P2 only through item-level selection,
   dependency/collision planning, exact preview, hash-bound receipts, staged
   apply, drift-safe reverse, and fresh-client acceptance; never restore the
   ordinary-deploy bulk move.
4. Add previewable native index-exclusion policy for large repositories.
5. Run the visible Windows/Linux and fresh-client acceptance matrix.
6. Build new allowlisted artifacts, compare hashes, sign where applicable, and
   only then consider publication.
