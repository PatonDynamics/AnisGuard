#!/usr/bin/env bash
# Option A: Local QEMU/KVM Windows 11 VM Testbed Bootstrap for AnisGuard (Ubuntu/Debian Linux)
# Hardware already verified on this host: 8 cores, VT-x/AMD-V=True, /dev/kvm rw=True, 15.8 GB RAM, 181 GB free.
# Run interactively from a terminal when ready to install KVM packages and boot the Windows 11 VM.

set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VM_DIR="${ANISGUARD_WIN_VM_DIR:-$HOME/vms/anisguard-win11}"
BUNDLE_DIR="$REPO_ROOT/release-bundle"

echo "========================================================================"
echo "  AnisGuard Option A: Local QEMU/KVM Windows 11 Testbed Helper"
echo "========================================================================"
python3 "$REPO_ROOT/scripts/windows_testbed_preflight.py"

MISSING=()
for bin in qemu-system-x86_64 swtpm; do
    command -v "$bin" >/dev/null 2>&1 || MISSING+=("$bin")
done
[[ -f /usr/share/OVMF/OVMF_CODE_4M.secboot.fd || -f /usr/share/OVMF/OVMF_CODE.fd ]] || MISSING+=("ovmf")

if [[ ${#MISSING[@]} -gt 0 ]]; then
    echo ""
    echo "[STEP 1] Missing KVM host packages: ${MISSING[*]}"
    echo "Run this single command in your terminal (requires sudo password):"
    echo ""
    echo "  sudo apt update && sudo apt install -y qemu-system-x86 qemu-utils ovmf swtpm swtpm-tools virt-viewer"
    echo ""
    if [[ "${1:-}" == "--install" ]]; then
        sudo apt update && sudo apt install -y qemu-system-x86 qemu-utils ovmf swtpm swtpm-tools virt-viewer
    else
        echo "Re-run with '--install' to execute the apt install automatically, or '--create-disk' after installing."
        exit 0
    fi
fi

mkdir -p "$VM_DIR/tpm"
DISK="$VM_DIR/win11-testbed.qcow2"
if [[ ! -f "$DISK" ]]; then
    echo "[STEP 2] Creating 50 GB sparse QCOW2 disk at $DISK (uses disk space only as written)..."
    qemu-img create -f qcow2 "$DISK" 50G
fi

echo ""
echo "[STEP 3] Place your official Microsoft Windows 11 ISO at:"
echo "  $VM_DIR/Win11.iso"
echo "And place the latest VirtIO driver ISO (optional, for fast disk/network) at:"
echo "  $VM_DIR/virtio-win.iso"
echo ""
echo "Once Win11.iso is in place, launch the VM with TPM 2.0 + UEFI + 6 GB RAM + 4 vCPUs:"
echo ""
cat <<EOF
  swtpm socket --tpmstate dir="$VM_DIR/tpm" --ctrl type=unixio,path="$VM_DIR/tpm/swtpm-sock" --tpm2 --daemon
  qemu-system-x86_64 \\
    -enable-kvm -cpu host -smp 4 -m 6144 \\
    -machine q35,smm=on \\
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd \\
    -drive if=pflash,format=raw,file="$VM_DIR/OVMF_VARS.fd" \\
    -chardev socket,id=chrtpm,path="$VM_DIR/tpm/swtpm-sock" \\
    -tpmdev emulator,id=tpm0,chardev=chrtpm \\
    -device tpm-tis,tpmdev=tpm0 \\
    -drive file="$DISK",if=virtio,cache=writeback \\
    -cdrom "$VM_DIR/Win11.iso" \\
    -nic user,model=virtio-net-pci,smb="$BUNDLE_DIR" \\
    -display gtk
EOF
echo ""
echo "Inside Windows 11, open \\\\10.0.2.4\\qemu to grab AnisGuard-Windows-*.zip directly!"
echo "Then run inside PowerShell 5.1:"
echo "  powershell -ExecutionPolicy Bypass -File scripts\\verify_windows_bundle_pwsh.ps1"
echo "  Setup-AnisGuard.bat"
echo "========================================================================"
