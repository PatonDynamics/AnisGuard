# Contributing to AnisGuard

Thank you for contributing to AnisGuard. Keep local-first operation as the default, keep tests deterministic, and verify both Linux and Windows compatibility when possible (if you could not test one platform, state that clearly in your pull request).

## Before You Start

- Use the issue templates in `.github/ISSUE_TEMPLATE/` for bug reports and feature requests.
- Report security issues privately via [SECURITY.md](SECURITY.md) — never in a public issue.
- Keep pull requests focused and fill out `.github/PULL_REQUEST_TEMPLATE.md`.

## Local Development Setup (Linux)

Prerequisites: Git, Python 3.11+, `make`, and a C++17 compiler (`g++` or `clang++`). Installing the optional desktop/development dependencies (`requirements-dev.txt` includes `pycairo`) requires Cairo headers, `pkg-config`, and Python headers (on Ubuntu/Debian: `sudo apt install libcairo2-dev pkg-config python3-dev`). UI checks also require Node.js and npm.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make build
```

## Running Verification Suites

`make test` runs the native C++17 test suite and core Python checks. To run the same gates as GitHub Actions CI:

```bash
PYTHON=python bash scripts/ci.sh python    # Python, MCP, and dependency checks
bash scripts/ci.sh native                  # Native C++17 engine & ReDoS schema checks
bash scripts/ci.sh frontend                # UI ESLint, Prettier, and Playwright tests
```

Before running Playwright UI tests for the first time, install Chromium:

```bash
npm ci
npx playwright install --with-deps chromium
```

If you modify MCP tool schemas or version surfaces, also run:

```bash
python3 scripts/check_mcp_schema_safety.py
python3 scripts/check_release_metadata.py
```

## Windows Build Check (Cross-Compile on Linux)

```bash
# Requires x86_64-w64-mingw32-g++ (Ubuntu/Debian package: g++-mingw-w64-x86-64)
make build-windows
python3 scripts/check_windows_compat.py
```

Cross-compiling proves static Windows build parity; real Windows desktop acceptance still requires running on Windows (see `docs/WINDOWS_TESTING_FRAMEWORK.md`).

## Engineering Rules

- **Report errors clearly:** Never silence failures with broad `except Exception:` blocks. Catch specific errors, surface a clear diagnostic message, and let unexpected failures fail loudly.
- **Read-only stays read-only:** In read-only peer sessions (`ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`) or observer sessions (`ANISGUARD_OBSERVER_MODE=1`), never mutate repository files, `.agents/`, HeLa state, or PDGD weights.
- **Preview and hash-bound undo:** Any user-facing feature that edits user files, hooks, or client configs must provide a read-only preview first, save a SHA-256 preimage receipt, write atomically, and refuse reversal if the file drifted afterward.
- **Keep private data out and preserve notices:** Never commit credentials, local machine paths, personal logs, or machine-specific configs. Always preserve required Apache-2.0 copyright, `NOTICE`, and `THIRD_PARTY_NOTICES.md` attributions. If you touch public docs or export rules, run `python -m pytest -q tests/test_source_export.py`.
- **Do not hand-edit generated files:** `docs/ANISGUARD_CAPABILITIES.md`, `docs/ANISGUARD_MASTER_TODO.md`, and `docs/ANISGUARD_DOCUMENT_REGISTER.md` are generated from `capability_ledger.json`. Edit `capability_ledger.json` and run `python3 scripts/generate_capability_docs.py`.
- **Portable shared skills only:** Keep tracked `.agents/skills/` strictly to portable skills useful to any contributor; keep personal skill vaults outside the repository.
