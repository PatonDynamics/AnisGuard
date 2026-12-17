---
name: Bug report
about: Report a reproducible defect in AnisGuard (without private paths or tokens)
title: "[Bug]: "
labels: ["bug"]
assignees: []
---

> **Security notice:** If this issue involves a scope escape, unintended write
> in `observer_read_only` / `connected_scope_read_only` mode, symlink bypass,
> or secret exposure, follow `SECURITY.md` instead of posting exploit details
> publicly. **Do not paste personal home paths, API tokens, or private logs.**

## Summary
A concise description of the unexpected behavior and what you expected instead.

## Environment
- OS & architecture: (e.g., Ubuntu 24.04 x86_64, Windows 11 x64)
- Entrypoint used: (`gem-core` native MCP / `mcp_server.py` / `server.py` / `server.ps1` / hook)
- Python / PowerShell / C++ compiler version:
- Client (if applicable): (Antigravity / Codex / VS Code / standalone CLI)

## Reproduction Steps
1. Create a minimal disposable repository or temporary fixture (no private data).
2. Run command / invoke tool / open UI panel:
   ```text
   <exact command or sanitized JSON-RPC payload>
   ```
3. Observe actual output vs. expected output.

## Verification & Diagnostics
- Did `python3 scripts/live_pulse.py` or `python3 scripts/check_mcp_schema_safety.py` report anything?
- Relevant sanitized error text or stderr output:
  ```text
  <paste sanitized snippet>
  ```
