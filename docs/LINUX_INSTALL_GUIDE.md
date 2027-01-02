# AnisGuard Linux installation guide

The supplied native candidate is architecture-specific. An x86-64 `gem-core`
requires an x86-64 Linux system with compatible glibc, libstdc++ and libgcc.
ARM64 needs a separately compiled ARM64 binary and its own candidate acceptance;
a successful x86-64 package check does not qualify ARM64.

The browser backend requires Python 3.11+ and only the Python standard library
(`settings_state.py` uses `tomllib`). A desktop browser and `xdg-open` are needed
to open the local interface. Installation uses Bash and the standard filesystem
tools; desktop shortcuts use the freedesktop applications directory. Node/npm
and PyInstaller are development/build tools and need not be installed to run
the extracted package. The installer does not download dependencies.

Optional native-window mode requires `pywebview` plus Python GI bindings,
GTK 3 and WebKit2 4.1 supplied by the distribution. The Python reference MCP
server separately requires the pinned `mcp` dependency in `requirements.txt`;
native MCP does not use that Python gateway, but calls the packaged Python
conversation sidecar. The complete Python-backed application needs Python 3.11+. Keep the binary's library requirements
and exact Linux distribution in the dated acceptance report.

## Install from source (recommended for Ubuntu 22.04 / older glibc)

Prebuilt x86-64 binaries target modern glibc (`>= 2.38`, e.g., Ubuntu 24.04+).
On Ubuntu 22.04, Debian 12, ARM64, or any system where you prefer building from
source, install `make`, Python 3.11+, and a C++17 compiler (`g++` or `clang++`),
then run:

```bash
make build
./scripts/linux/Workspace-Shield-Pro.sh --browser
```

For Clang, use `make build CXX=clang++`.

## Install or upgrade from a packaged archive

1. Download `AnisGuard-Linux.tar.gz`.
2. Extract the archive.
3. Open a terminal in the extracted `AnisGuard-Release` folder.
4. Run:

   ```bash
   bash Setup-AnisGuard.sh
   ```

The installer creates one active application copy under
`${XDG_DATA_HOME:-$HOME/.local/share}/anisguard` and one launcher in the
applications menu. A Desktop launcher is also created when a Desktop directory
is available.

Existing `~/.anisguard` preferences and recovery state remain separate from the
application files and are preserved during upgrades.

## Desktop versus browser mode

AnisGuard uses a native pywebview window when the required GTK/WebKit packages
are available. Otherwise it opens the same local interface in the system
browser. Both modes use the loopback-only backend.

Force a mode from the installed directory (or `./scripts/linux/Workspace-Shield-Pro.sh` in a source checkout) with:

```bash
./Workspace-Shield-Pro.sh --app
./Workspace-Shield-Pro.sh --browser
```

## Remove the launcher vs. deactivate a project

Removing the desktop launcher only removes shortcuts and leaves projects and
`~/.anisguard` untouched (use `./scripts/linux/Create-Desktop-Shortcuts.sh -r` in a source checkout):

```bash
./Create-Desktop-Shortcuts.sh -r
```

To deactivate managed AnisGuard files and schedules for a specific repository,
use **PANIC DEACTIVATE** in the UI or run `./Remove-Shield.sh` (or `./scripts/linux/Remove-Shield.sh` in a source checkout) with a reviewed
preview plan (see [Using AnisGuard](ANISGUARD_USER_PROCESSES.md)).

## Optional Antigravity owner-control hook

The hook panel is separate from Deploy Shield. Scan the narrowest projects
folder, check the exact repositories in the MCP/client area, then use
**Preview** before **Apply**. The preview reports the target
`.agents/hooks.json`, existing hook names retained, and exact pre/post hashes.
Apply requires confirmation and stores receipts under
`~/.anisguard/hook-receipts`. **Preview + Reverse** refuses a changed target and
restores exact prior bytes when the receipt still matches.

Linux invokes the packaged `scripts/antigravity_hook_guard.py` with Python 3.
The handler reads Antigravity's stdin JSON only; it does not read transcripts or
make network calls. Opening a fresh Antigravity project and observing a real
`force_ask` remains the acceptance step after configuration.


## Recover an app-directory upgrade

Each setup writes a pending/completed inventory receipt below
`anisguard-upgrade-backups` and gives the prior app a unique backup path.
A producer change or an unresolved install receipt stops a new upgrade; staging
and recovery evidence remain available. Use `--recover` with the exact pending
receipt to restore an interrupted app when its recorded bytes still match.
A failed move of the new stage restores
the prior app when its recorded bytes still match.

For a completed upgrade, reverse the exact app-directory receipt:

```bash
bash Setup-AnisGuard.sh --reverse /exact/path/Install-AnisGuard-ID.json
bash Setup-AnisGuard.sh --recover /exact/path/Install-AnisGuard-ID.json
```

Reversal refuses changed app/backup bytes and retains the displaced candidate.
It covers the application directory. Review desktop launcher paths separately;
client configuration, `~/.anisguard`, project content and repository memory are
outside this operation. A first-install reversal leaves the candidate in recovery
and removes its active app-directory binding by moving it, without deletion.
