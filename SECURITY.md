# Security Policy

AnisGuard operates strictly locally by default and treats indexed repository files, retrieved memory packets, and external inputs as untrusted data.

## Built-In Security Boundaries

- **Loopback-first networking:** Local dashboards, warm sockets, and companion bridges bind to `127.0.0.1` by default. Any LAN or Tailscale exposure is strictly opt-in (see `docs/LAN_TAILSCALE_GUIDE.md`).
- **Fail-closed scope enforcement:** Native MCP calls validate `repo_scope` against the process-bound canonical repository root (and directory descriptor identity on POSIX) before reading or writing repository state.
- **Read-only peer and observer isolation:** Peer repositories (`read_only_peer_repos` / `connected_scopes`) and observer processes (`ANISGUARD_OBSERVER_MODE=1`) are strictly write-locked: mutation tools are rejected, HeLa learning is forced to `read_only` or `off`, and PDGD prior updates are skipped.
- **Bounded packet & prompt-injection framing:** Retrieved evidence is wrapped in explicit untrusted-data tags, size-capped by `continuity_packet_max_bytes`, and never automatically promoted into curated `core_memory.md` without explicit review.
- **Privacy-reviewed source exports:** `scripts/export_public_source.py` strips `.git/`, `.codex/`, `.agents/memory/`, `.agents/working/`, and private audit records, and fails closed if any forbidden marker appears in an exported tree.

## Reporting a Vulnerability

If you discover a scope-escape bug, unintended write in read-only/observer mode, symlink traversal issue, or secret leakage path:

1. Do **not** publish exploit payloads containing private tokens or repository paths in public issue trackers.
2. Prepare a minimal local reproduction against a disposable temporary directory (for example via `pytest` with `tmp_path`).
3. Report the affected file path, reproduction steps, and expected boundary invariant privately to the repository maintainer.
