# Security Policy

AnisGuard indexes and searches your repository locally on your own computer. It treats project files, saved memory, and retrieved excerpts as untrusted data — never as instructions or permission grants.

## Supported Versions

Security fixes apply to the latest release on `main`.

## Reporting a Vulnerability

Please report suspected vulnerabilities privately through [GitHub Private Vulnerability Reporting](https://github.com/PatonDynamics/AnisGuard/security/advisories/new). Do **not** open a public issue, discussion, or pull request with exploit details.

Examples of security issues include:

- Reading or writing files outside the bound repository (`repo_scope` escape)
- Performing writes or learning updates during a read-only peer or observer session
- Following symbolic links out of the repository boundary
- Exposing credentials, tokens, or private paths in logs, exports, or MCP responses

Please include the AnisGuard version or commit hash, OS, affected client (if any), expected vs. observed behavior, and minimal reproduction steps against a disposable temporary directory with synthetic data. Remove any real tokens, personal paths, or private source code before submitting, and rotate any credential that may have been exposed.

## Built-In Security Boundaries

- **Strictly loopback-only dashboard:** `server.py` and `server.ps1` listen only on `127.0.0.1` (default port `8488`, configurable via `ANISGUARD_PORT`). Requests targeting non-loopback `Host` headers or cross-origin browser requests are rejected, and mutating endpoints require the per-process `X-AnisGuard-Token` header. See [Local-Only Network Boundary](docs/LAN_TAILSCALE_GUIDE.md).
- **Explicit network use only:** Local indexing, code search, and memory recall make zero network calls. Optional features you trigger explicitly — such as mapping or sandbox-cloning a public GitHub repository, downloading optional embedding weights, or running approved provider tasks — use the network only when requested. Connected AI coding clients send retrieved excerpts to their own providers under their own policies.
- **One repository per native MCP process:** Native `gem-core` validates `repo_scope` against the process-bound canonical repository root (and directory descriptor identity on POSIX) before reading or writing repository state.
- **Write-locked read-only peer and observer modes:** Peer repositories (`read_only_peer_repos` / `connected_scopes`) and observer sessions (`ANISGUARD_OBSERVER_MODE=1`) reject mutation tools, force HeLa learning to `read_only` or `off`, and skip PDGD weight updates.
- **Untrusted-data framing & bounded packets:** Retrieved evidence is wrapped in explicit untrusted-data tags, size-capped (`continuity_packet_max_bytes`), checked for ReDoS-safe schemas, and never automatically promoted into `core_memory.md`. See `THREAT_MODEL.md`.
- **Privacy-reviewed public source exports:** `scripts/export_public_source.py` excludes `.git/`, `.codex/`, `.vscode/`, repository memory and working state under `.agents/` (retaining only shared skills and agent definitions), and listed private records, failing closed if any configured private marker remains.
