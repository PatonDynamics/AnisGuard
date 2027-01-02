# AnisGuard release model

AnisGuard has one canonical source tree. Personal installations are runtime
state, not source forks and not separate editions.

## The four supported states

| State | Code | Personal state | Distribution |
| --- | --- | --- | --- |
| Private Linux installation | Canonical Linux build | `~/.anisguard` and selected repositories | Never published |
| Private Windows installation | Canonical Windows build | `%USERPROFILE%\.anisguard` and selected repositories | Never published |
| Public Linux release | Canonical Linux build | None | `anisguard-<version>-linux-x86_64.tar.gz` (`AnisGuard-Linux-candidate.tar.gz` in CI) |
| Public Windows release | Canonical Windows build | None | `anisguard-<version>-windows-x86_64.zip` (`AnisGuard-Windows-candidate.zip` in CI) |

This model keeps personal paths, conversations, memory, IDE preferences,
project selections, and recovery state outside public artifacts. A private
installation may be configured differently, but it must not require a forked UI
or a copied source tree.

## Canonical surfaces

- `server.py` and `server.ps1`: local backend implementations.
- `ui/`: one frontend for every supported state.
- `gem-core.cpp`: one native retrieval implementation, compiled per platform.
- `Deploy-Shield.*`, `Remove-Shield.*`, and `Enable-AutoShield.*`: platform
  pairs with tested behavioral parity.
- `scripts/package_release.py`: one runtime allowlist and reviewed export derivation.

The retired `community/`, `lite/`, Nuclear, and duplicate source-of-truth
layouts are not products and must not return.

## Public release boundary

The packaging tool accepts `linux` or `windows` and defaults to the `public`
export profile. Its runtime allowlist excludes local memory, editor settings,
test fixtures, repository bindings and build caches. The public export replaces
only the reviewed owner-path examples in copied ledger/research/compaction
files, supplies a runtime repository guide, and labels references to omitted
source or private evidence. Canonical files are preserved. Any new private
marker fails the unchanged privacy scanner before an archive is emitted.

`--profile personal` retains canonical allowlisted documentation and ledger bytes
for a private candidate. It never includes local memory or client configuration,
and that profile must not be published. This is an export choice, not a source
fork or another product edition. `RELEASE_MANIFEST.json` identifies the profile,
platform, provenance, source/packaged SHA-256 hashes and derived copies.

Use a new dated `--output` path and, when needed, `--native-binary` pointing to a
fresh current-source build. Existing archives are refused rather than replaced.
Node/npm and PyInstaller are development/build tools, not runtime prerequisites.
The Python browser backend needs Python 3.11+ and the standard library; optional
native desktop mode additionally needs pywebview and its platform GUI backend.
The Python reference MCP gateway needs the pinned `mcp` package. Native MCP uses a packaged Python conversation sidecar; the complete
Python-backed application requires Python 3.11+. Linux and Windows
installer guides describe the platform-specific runtime paths.

Build both public artifacts with:

```bash
bash scripts/linux/Package-Linux.sh
bash scripts/linux/Package-Release.sh
```

Then validate them with:

```bash
bash tests/test_linux_package.sh
bash tests/test_release_package.sh
```

Release artifacts are built on demand and verified with SHA-256 checksums.
Signing and target-machine acceptance remain mandatory before a public release
tag and downloadable archives are published.
