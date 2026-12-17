# AnisGuard Verification Harness Kit (Opt-In)

The **AnisGuard Verification Harness Kit** (`scripts/verification_harness_kit.py`) packages the structural verification discipline proven across AnisGuard `v3.5.0` into a portable, zero-dependency, opt-in scaffold for any managed repository.

## Why It Exists

Self-written unit tests alone rarely catch silent fallbacks, benchmark overfitting, or quiet test skips. Structurally separating verification from implementation turns truthful engineering into the default outcome:

1. **SHA-256-Locked External Judge (`eval-judge/JUDGE_MANIFEST.sha256`):** Hashes the judge runner, AST guardrail script, and command config. If any byte changes without an explicit owner `lock`, verification exits immediately with `[LOCK CHECK] FAIL`.
2. **Zero-Dependency Anti-Amputation AST Checker (`eval-judge/anti_amputation_check.py`):** Blocks newly added bare `except: pass`, unannotated broad `except Exception: pass` (must carry `# silent-fallback-allow:` justification), and unapproved `@pytest.mark.skip` / `unittest.skip` decorators (`# skip-allow:`).
3. **Append-Only Flight Log (`flight-logs/FLIGHT_LOG.md`):** Preserves chronological commit SHAs, verification commands, and proof summaries across sessions and compactions.

## Usage (Strictly Opt-In)

```bash
# 1. Initialize .anisguard-harness/ inside any target repository
python3 scripts/verification_harness_kit.py init --repo /path/to/repo --name "My App"

# 2. Verify SHA-256 lock + AST anti-amputation gates + configured test commands
python3 scripts/verification_harness_kit.py verify --repo /path/to/repo

# 3. Append a verified milestone entry to the flight log
python3 scripts/verification_harness_kit.py log \
  --repo /path/to/repo \
  --title "Shipped parser fix" \
  --summary "pytest 42/42 PASS; judge lock verified" \
  --commit abc1234

# 4. Re-lock manifest ONLY after owner-approved judge/config edits
python3 scripts/verification_harness_kit.py lock --repo /path/to/repo
```

Nothing is written to any repository until the owner explicitly runs `init`.
