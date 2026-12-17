# Contributing to AnisGuard

Thank you for contributing to AnisGuard. Contributions should preserve local-first operation, deterministic verification, and strict cross-platform (Linux + Windows) parity.

## Local Development Setup

```bash
# Build native C++17 engine
make build

# Run core C++ & Python verification suites
make test

# Verify MCP tool schema safety & release metadata
python3 scripts/check_mcp_schema_safety.py
python3 scripts/check_release_metadata.py
```

### Windows Static Parity (Cross-Compile from Linux)

```bash
make build-windows
python3 scripts/check_windows_compat.py
```

## Engineering Contracts

- **Fail-loud error handling:** Never introduce broad silent `except Exception:` blocks that hide primary-path failures. Catch narrow exception types, surface structured diagnostics, and propagate unexpected errors.
- **Zero hidden mutation in read-only / observer modes:** Any code path running under `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1` or `ANISGUARD_OBSERVER_MODE=1` must perform zero writes to repository files, `.agents/`, HeLa state, or PDGD learning files.
- **No private data or attribution in tracked files:** Never commit API keys, personal home paths, machine-local configs, or attribution metadata. Run `python3 scripts/export_public_source.py` tests (`pytest tests/test_source_export.py`) whenever modifying public-facing docs or exporter rules.
- **Minimal starter skills:** Keep `.agents/skills/` in the source tree limited to portable starter skills; store personal skill vaults outside the repository.
