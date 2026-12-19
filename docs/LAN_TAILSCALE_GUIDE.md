# Local-Only Network Boundary & Remote Access Notes

In AnisGuard `3.5.0`, the local control panel (`server.py` / `server.ps1`) is **strictly loopback-only**:

- `server.py` binds exclusively to `127.0.0.1` (port `8488` by default, configurable via `ANISGUARD_PORT`).
- Every HTTP `GET` and `POST` request is rejected unless the `Host` header matches `127.0.0.1:<port>`, `localhost:<port>`, or `[::1]:<port>`.
- Browser requests carrying a cross-origin `Origin` header from another host or website are rejected, and mutating endpoints require the per-process `X-AnisGuard-Token` header.

## Why Remote Reverse Proxies Are Not Enabled in v3.5.0

Because the dashboard enforces loopback `Host` and `Origin` checks and exposes local workspace controls, pointing a reverse proxy (such as `tailscale serve` or a LAN port forward) directly at the dashboard will be rejected by design.

Do **not** bind AnisGuard write endpoints to `0.0.0.0` or expose them on a LAN or public network.

## Safe Multi-Machine & Read-Only Workflows

- **Two-machine collaboration (Linux + Windows):** Sync only tracked source files through Git (or a private LAN bare Git repository) and let each machine run its own local AnisGuard instance and per-machine index. See `docs/WINDOWS_DEV_SANDBOX_AND_CI_GUIDE.md`.
- **Read-only cross-repository inspection:** Launch `gem-core` with `ANISGUARD_OBSERVER_MODE=1` and `ANISGUARD_OBSERVER_PEERS=/path/a:/path/b` so zero repository, memory, or learning mutations can occur.
