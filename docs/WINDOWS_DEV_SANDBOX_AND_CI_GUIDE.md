# Windows Dev Sandbox, Two-Machine Sync, and Private CI Guide

This guide lays out all practical options for a Linux developer who needs to:
1. Verify Windows installers, PowerShell 5.1 scripts, native `gem-core.exe`, and desktop UIs (AnisGuard, Super Pleb, and future apps) without burning a family member's machine or AI allocation.
2. Test **two computers contributing to one shared algorithm in-house** (one Linux machine + one Windows machine collaborating through one shared repository while preserving each computer's local runtime and learning state).
3. Prepare methodically for a **private GitHub repository** later without rushing uploads or leaking local paths/state.

---

## 1. Honest Comparison of All 6 Options

You do **not** need an overcomplicated stack of tools. Pick the leanest 1 or 2 options that fit your hardware and workflow.

| Option | Runs Real Windows? | Interactive GUI + AI Client? | Cost | Local RAM / Disk Impact | Best For |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **A. Local QEMU/KVM Windows 11 VM** (`virt-manager` or `quickemu`) + local bare Git repo | **Yes** (real Win11 Evaluation ISO) | **Yes** + 2-second QCOW2 snapshots | **\$0** | `6 GB` RAM while running, `~45 GB` dynamic disk | **Best single all-in-one sandbox** for interactive Windows UI, `Setup-AnisGuard.bat`, Super Pleb Electron, and live 2-computer in-house sync before touching GitHub. |
| **B. Private GitHub Repo + `windows-latest` Actions** | **Yes** (Microsoft Windows Server VM) | Headless CLI/tests only | **\$0** (`1,000` free Windows mins/mo on Free plan) | `0` local RAM/disk | **Best unattended safety net**: compiles `gem-core.cpp` with real Visual Studio `cl.exe`, runs PowerShell 5.1 harness, checks MCP ReDoS schemas, and uploads private downloadable ZIP + logs. |
| **C. Dedicated Second Windows Mini-PC on Home LAN** (used Optiplex / ThinkCentre / N100) + Remmina RDP | **Yes** (bare metal) | **Yes** (full dedicated specs) | ~AUD \$150–\$250 one-time | `0` RAM contention on Linux host | **Best true "2 computers with similar specs"** setup if you want heavy AI clients running simultaneously on both machines with zero RAM sharing. |
| **D. Pay-Per-Hour Cloud Windows Desktop VM** (Azure / AWS / Hetzner via RDP) | **Yes** | **Yes** (over RDP) | ~\$0.10–\$0.25/hr (turn off when idle) | `0` local RAM/disk | Occasional high-RAM Windows sessions without buying hardware or storing a 45 GB VM image. |
| **E. `dockur/windows`** (Windows inside Docker using `/dev/kvm`) | **Yes** (real KVM VM inside container) | **Yes** (browser `noVNC` + RDP) | **\$0** | `6 GB` RAM + `~45 GB` disk | Reproducible `docker-compose.yml` disposable Windows sandboxes if you already standardize on Docker. |
| **F. Wine / Google Colab / RunPod** | **No** (Wine is a compatibility layer; Colab & RunPod are Linux containers) | No real Windows stack | \$0 / GPU rental | Low | `wine64` is only a 2-second `.exe` CLI smoke check. Keep **RunPod** strictly for Super Pleb's GPU open-source AI/image/video models. |

### Recommended Lean Architecture (Not a Bloated Conglomerate)
Instead of juggling 3+ overlapping tools, use **two clean layers**:
1. **In-House Live Testbed (Now, zero cloud required):**
   - Start with **Option A (Local KVM Windows 11 VM)** — your Linux host already has 8 cores, `VT-x/AMD-V`, `/dev/kvm` read-write enabled, `16 GB` RAM, and `180 GB` free disk — **OR** graduate to **Option C (dedicated LAN mini-PC)** later if you want simultaneous heavy AI sessions on both machines with zero RAM contention.
   - Connect Linux Machine A and Windows Machine B to a **local bare Git repo** right on your Linux host (over KVM virtual LAN `192.168.122.1` or home LAN) to test two-computer collaboration completely offline first.
2. **Automated Cloud Verification Gate (Later, when you are ready for GitHub):**
   - Connect a **private GitHub repository** (`Option B`) using the already-configured [.github/workflows/ci.yml](.github/workflows/ci.yml) (and [docs/templates/cross-app-windows-ci.yml](docs/templates/cross-app-windows-ci.yml) for sibling applications).

---

## 2. How "Two Computers Adding to One Algorithm In-House" Works Safely

When Linux (`Machine A`) and Windows (`Machine B`) both contribute to the same repository, separate **shared tracked state** from **machine-local runtime state**:

| Layer | Examples | Synced via Git? | Why |
| :--- | :--- | :--- | :--- |
| **Shared Tracked Algorithm & Contracts** | Source code (`gem-core.cpp`, `server.py`, `server.ps1`, `ui/`), tests, `capability_ledger.json`, curated `.agents/skills/**`, curated `.agents/agents/**`, docs | **Yes** | Both machines improve the exact same codebase and review each other's changes through normal Git commits/branches. |
| **Machine-Local Runtime & Generated State** | `.agents/index/`, `.agents/library/repository.sqlite3`, `.agents/anisguard-hela-state-v2.txt`, `.agents/shield_config.json`, `.agents/hooks.json`, `.agents/mcp_config.json`, `.codex/config.toml`, `runtime/releases/` | **Never** (gitignored) | Prevents `/path/to/your/home vs `/path/to/your/home conflicts, avoids clobbering each PC's local HeLa co-activation counts, and lets each PC rebuild its own native index cleanly after `git pull`. |
| **Reviewed Durable Memory Promotions (Optional, Explicit)** | Reviewed rules/patterns intentionally promoted into tracked docs or reviewed shared templates | **Only by explicit owner commit** | Raw session episodes stay private per machine in `.agents/memory/episodic_memory.md`; only owner-reviewed durable knowledge crosses machines. |

Automated proof of this boundary runs locally in [tests/test_two_machine_sync_contract.py](tests/test_two_machine_sync_contract.py) using a real bare Git repo + two independent machine clones + native `gem-core` MCP indexing.

---

## 3. Setting Up the Local KVM Windows 11 Snapshot VM (Option A)

### Step 1: Verify Host Readiness (Read-Only)
```bash
python3 scripts/windows_testbed_preflight.py
```

### Step 2: Install QEMU/KVM + UEFI + TPM 2.0 + Viewer on Ubuntu/Debian Linux
Run this yourself when ready (requires `sudo`):
```bash
sudo apt-get update
sudo apt-get install --yes qemu-kvm libvirt-daemon-system virt-manager ovmf swtpm swtpm-tools remmina
sudo usermod -aG libvirt,kvm "$USER"
```
Log out and back in once if group membership changed.

### Step 3: Create the Windows 11 Snapshot Sandbox
1. Download the official **Windows 11 Enterprise Evaluation ISO (90-day free dev evaluation)** directly from Microsoft Evaluation Center, plus the official **VirtIO Windows drivers ISO** (`virtio-win.iso`).
2. Open **Virtual Machine Manager (`virt-manager`)** → New VM:
   - Memory: `6144 MB` (`6 GB`), CPUs: `4`
   - Disk: `50 GB` QCOW2 (thin-provisioned — only uses actual written bytes)
   - Firmware: UEFI (`OVMF_CODE_4M.secboot.fd`) + emulated TPM 2.0 (`swtpm`)
   - Network: Default NAT (`192.168.122.0/24`) — gives the VM direct private LAN access to your Linux host at `192.168.122.1`.
3. Install Windows 11 + PowerShell/Git/Python/Node + your chosen AI client once.
4. Shut the VM down cleanly and create a baseline snapshot:
   ```bash
   virsh snapshot-create-as win11-testbed clean-win11 --description "Clean Windows 11 baseline before app tests"
   ```
5. To test any new release or 2-machine experiment:
   - Copy `release-bundle/v1.6-20261122/AnisGuard-Windows-v1.6-20261122.zip` + `SHA256SUMS` over shared folder or local HTTP/SSH.
   - Run `Setup-AnisGuard.bat` and test interactively (or let an AI inside the VM test against the local bare Git repo).
   - Reset back to clean Windows in 2 seconds anytime:
     ```bash
     virsh snapshot-revert win11-testbed clean-win11
     ```

### Step 4: Local In-House Bare Git Sync Between Linux Host and Windows VM (No GitHub Needed!)
To test **two computers contributing to one algorithm** completely inside your own machine/LAN first:
```bash
# On Linux host (outside the working checkout):
mkdir -p ~/inhouse-git-testbed
git clone --bare /path/to/workspace-shield ~/inhouse-git-testbed/anisguard-shared.git
```
From the Windows 11 VM (or a LAN Windows mini-PC), clone over SSH from your Linux host (`git clone ssh://<user>@192.168.122.1/home/<user>/inhouse-git-testbed/anisguard-shared.git`), make edits or run tests on Windows, commit, and push back — then pull on Linux and verify both machines' local `.agents/` state stays isolated and healthy.

---

## 4. Methodical Pre-GitHub Private Upload Checklist (Do This Last!)

Do **not** push until you complete every step below deliberately:

1. **Run the read-only privacy & cross-OS preflight:**
   ```bash
   python3 scripts/windows_testbed_preflight.py --strict
   ```
2. **Untrack any flagged machine-local config without deleting it on disk:**
   For example, if `.codex/config.toml` is flagged because it contains local `/path/to/your/home paths:
   ```bash
   git rm --cached .codex/config.toml
   echo "/.codex/config.toml" >> .gitignore
   git commit -m "Stop tracking machine-local .codex/config.toml for cross-OS sync"
   ```
   *(Your local `.codex/config.toml` stays untouched on disk so your Linux client keeps working, while Windows machines never inherit Linux paths.)*
3. **Verify clean-clone build & metadata gates locally:**
   ```bash
   .venv/bin/python scripts/generate_capability_docs.py --check
   .venv/bin/python scripts/check_release_metadata.py
   python3 scripts/check_mcp_schema_safety.py --binary ./gem-core
   python3 scripts/check_windows_compat.py
   ```
4. **Create the GitHub repository as PRIVATE** on github.com (do not initialize with README/license so history stays linear).
5. **Connect remote and push deliberately:**
   ```bash
   git remote add origin <your-private-repo-url>
   git push -u origin master
   ```
6. Open the **Actions** tab on your private GitHub repository:
   - `full-stack-contract` runs Linux full-stack + ReDoS schema checks.
   - `windows-native-contract` boots a real `windows-latest` runner, compiles `gem-core-ci.exe` with MSVC `cl.exe`, runs the ReDoS schema gate, builds `AnisGuard-Windows-candidate.zip` + `SHA256SUMS`, runs `Test-AnisGuardWindows.ps1 -RequireNativeMcp` under real Windows PowerShell 5.1, and attaches the ZIP + SHA256SUMS + full transcript as a **private 14-day downloadable artifact**.
