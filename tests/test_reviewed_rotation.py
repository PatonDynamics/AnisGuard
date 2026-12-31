"Review, apply and recovery of the episodic/archive pair, in temporary roots."

import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.platform import deployment_transaction as transaction
from scripts.compress_memory import (
    MEMORY_FILES,
    compress_memory,
    rotated_bytes,
    rotation_plan,
)
from tests import test_deployment_plan_http as http

backend = http.backend
transaction_backend = http.transaction_backend
ROOT = Path(__file__).resolve().parents[1]


def memory(repo, newline="\n"):
    folder = repo / ".agents/memory"
    folder.mkdir(parents=True, exist_ok=True)
    ep = (
        "\ufeffOwner preamble 🐍"
        + newline * 2
        + "".join(
            f"### Episode {n}: decision{newline}Unique evidence {n}{newline}{newline}"
            for n in range(5)
        )
    ).encode()
    arc = b"# Archive\nOwner archive content\n"
    (folder / "episodic_memory.md").write_bytes(ep)
    (folder / "archival_memory.md").write_bytes(arc)
    return ep, arc


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_rotation_preserves_preamble_whole_records_and_bytes(newline):
    ep = (
        "Owner preamble"
        + newline * 7
        + "".join(f"### Episode {n}{newline}Decision {n}{newline}" for n in range(5))
    ).encode()
    arc = b"Archive preamble\n"
    after_ep, after_arc = rotated_bytes(ep, arc, "2")
    assert after_ep.startswith(("Owner preamble" + newline * 7).encode())
    assert after_ep.count(b"### Episode ") == 2
    assert after_arc.count(b"### Episode ") == 3
    for n in range(5):
        assert (after_ep + after_arc).count(f"Decision {n}".encode()) == 1
    assert rotated_bytes(after_ep, after_arc, 2) == (after_ep, after_arc)


@pytest.mark.parametrize("limit", [False, 0, -1, 2.5, "NaN", "0", None])
def test_invalid_limit_is_refused(limit):
    with pytest.raises(ValueError, match="positive integer"):
        rotated_bytes(b"Owner", b"Archive", limit)


def test_size_rotation_preserves_one_whole_episode_and_never_splits():
    episode = b"### Episode 1\n" + b"x" * 60000
    assert rotated_bytes(episode, b"Archive", 50) == (episode, b"Archive")
    doubled = episode + b"\n### Episode 2\nKeep this\n"
    ep, arc = rotated_bytes(doubled, b"Archive", 50)
    assert ep == b"### Episode 2\nKeep this\n"
    assert episode in arc


def test_cli_receipt_restores_exact_pair_and_refuses_drift(tmp_path):
    before = memory(tmp_path)
    plan = rotation_plan(2, tmp_path)
    preview = compress_memory(2, tmp_path, preview=True)
    assert preview["preview_id"] == plan["preview_id"]
    result = compress_memory(2, tmp_path, preview["preview_id"])
    receipt = result["receipt_dir"]
    reverse = transaction.reverse(
        tmp_path,
        receipt,
        operation="memory_rotation",
        project_files=MEMORY_FILES,
        global_files=(),
    )
    transaction.reverse(
        tmp_path,
        receipt,
        reverse["preview_id"],
        operation="memory_rotation",
        project_files=MEMORY_FILES,
        global_files=(),
    )
    folder = tmp_path / ".agents/memory"
    assert (folder / "episodic_memory.md").read_bytes() == before[0]
    assert (folder / "archival_memory.md").read_bytes() == before[1]
    with pytest.raises(ValueError, match="eligible"):
        transaction.reverse(tmp_path, receipt, operation="memory_rotation")
    preview = compress_memory(2, tmp_path, preview=True)
    (folder / "episodic_memory.md").write_bytes(before[0] + b"Owner append\n")
    with pytest.raises(ValueError, match="Preview no longer"):
        compress_memory(2, tmp_path, preview["preview_id"])
    assert (folder / "archival_memory.md").read_bytes() == before[1]


def test_interrupted_pair_preserves_receipt_and_restores(tmp_path, monkeypatch):
    before = memory(tmp_path)
    real_atomic = transaction.atomic

    def fail_episode(path, *args, **kwargs):
        if str(path).endswith("/episodic_memory.md"):
            assert (path.parent / ".checkpoint.lock").is_dir()
            raise OSError("simulated interruption after archive write")
        return real_atomic(path, *args, **kwargs)

    monkeypatch.setattr(transaction, "atomic", fail_episode)
    with pytest.raises(ValueError, match="receipt"):
        compress_memory(2, tmp_path)
    folder = tmp_path / ".agents/memory"
    assert (folder / "episodic_memory.md").read_bytes() == before[0]
    assert b"Unique evidence 0" in (folder / "archival_memory.md").read_bytes()
    assert not (folder / ".checkpoint.lock").exists()
    receipt = next((tmp_path / transaction.RECOVERY).iterdir())
    monkeypatch.setattr(transaction, "atomic", real_atomic)
    preview = transaction.reverse(tmp_path, receipt, operation="memory_rotation")
    transaction.reverse(
        tmp_path, receipt, preview["preview_id"], operation="memory_rotation"
    )
    assert (folder / "archival_memory.md").read_bytes() == before[1]


@pytest.mark.parametrize("kind", ["busy", "pending", "linked", "missing", "readonly"])
def test_rotation_refuses_unsafe_pair_without_memory_writes(tmp_path, kind):
    before = memory(tmp_path)
    folder = tmp_path / ".agents/memory"
    if kind == "busy":
        (folder / ".checkpoint.lock").mkdir()
    elif kind == "pending":
        (folder / ".memory-consolidation.pending").write_text("preserved")
    elif kind == "linked":
        original = folder / "episodic_memory.md"
        original.rename(folder / "owner-original")
        original.symlink_to(folder / "owner-original")
    elif kind == "missing":
        (folder / "archival_memory.md").unlink()
    else:
        (folder / "episodic_memory.md").chmod(0o444)
    with pytest.raises(ValueError):
        compress_memory(2, tmp_path)
    assert (folder / "episodic_memory.md").read_bytes() == before[0]
    if kind != "missing":
        assert (folder / "archival_memory.md").read_bytes() == before[1]


def test_standalone_preview_cli_is_read_only(tmp_path):
    before = memory(tmp_path)
    output = subprocess.check_output(
        [
            sys.executable,
            str(ROOT / "scripts/compress_memory.py"),
            "2",
            str(tmp_path),
            "--preview",
        ],
        text=True,
    )
    assert json.loads(output)["changes"]
    assert (tmp_path / ".agents/memory/episodic_memory.md").read_bytes() == before[0]
    assert not (tmp_path / transaction.RECOVERY).exists()


def test_reviewed_deployment_rotation_both_backends(transaction_backend):
    _, _, _, runtime, repo, state = transaction_backend
    before = memory(repo, "\r\n")
    (state / "config.json").write_text(
        json.dumps(
            {
                "cb-rotate": True,
                "slider-episodes": "2",
                "cb-globalmemory": False,
            }
        )
    )
    status, preview = http.request(transaction_backend, "preview")
    assert status == 200, preview
    assert preview["followups"]["rotation_in_file_receipt"]
    assert (
        len(
            [
                e
                for e in preview["changes"]
                if e["path"].endswith(("episodic_memory.md", "archival_memory.md"))
            ]
        )
        == 2
    )
    folder = repo / ".agents/memory"
    assert (folder / "episodic_memory.md").read_bytes() == before[0]
    status, applied = http.request(
        transaction_backend,
        "apply",
        preview_id=preview["preview_id"],
        scheduler_review_token=preview["scheduler_review_token"],
    )
    assert status == 200 and applied["success"], applied
    assert not (runtime / "rotation-calls").exists()
    assert (folder / "episodic_memory.md").read_bytes() == rotated_bytes(*before, 2)[0]
    assert (folder / "archival_memory.md").read_bytes() == rotated_bytes(*before, 2)[1]
    status, reverse = http.request(
        transaction_backend, "reverse-preview", receipt_dir=applied["receipt_dir"]
    )
    assert status == 200, reverse
    status, restored = http.request(
        transaction_backend,
        "reverse",
        receipt_dir=applied["receipt_dir"],
        preview_id=reverse["preview_id"],
    )
    assert status == 200 and restored["reversed"], restored
    assert (folder / "episodic_memory.md").read_bytes() == before[0]
    assert (folder / "archival_memory.md").read_bytes() == before[1]


@pytest.mark.parametrize("kind", ["drift", "busy", "pending"])
def test_deployment_rotation_refuses_conflicting_memory(transaction_backend, kind):
    platform, _, _, runtime, repo, state = transaction_backend
    before = memory(repo)
    (state / "config.json").write_text(
        json.dumps({"cb-rotate": True, "slider-episodes": 2})
    )
    status, preview = http.request(transaction_backend, "preview")
    assert status == 200, preview
    folder = repo / ".agents/memory"
    if kind == "drift":
        (folder / "episodic_memory.md").write_bytes(before[0] + b"Owner append\n")
    elif kind == "busy":
        (folder / ".checkpoint.lock").mkdir()
    else:
        (folder / ".memory-consolidation.pending").write_text(
            "preserve pending native work"
        )
    before_apply = http.snapshot(repo)
    status, result = http.request(
        transaction_backend,
        "apply",
        preview_id=preview["preview_id"],
        scheduler_review_token=preview["scheduler_review_token"],
    )
    assert not result["success"], result
    if platform == "powershell":
        # A started child with a nonzero exit has the conservative unverified
        # envelope, even when its memory guard refused before writing files.
        assert status == 200, result
        assert result["outcome"] == "unverified_requires_inspection"
        assert result["error_code"] == "child_unverified_result"
        assert result["inspection_required"] is True
        assert result["recovery_requires_inspection"] is True
        assert result["receipt_dir"] is None
    else:
        assert status == 409, result
        assert {
            "drift": "Preview no longer matches",
            "busy": "Memory checkpoint busy",
            "pending": "Native memory recovery required",
        }[kind] in result["error"], result
    assert http.snapshot(repo) == before_apply
    assert not (runtime / "deployment-started").exists()
    assert not (runtime / "scheduler-calls").exists()
    assert (folder / "episodic_memory.md").read_bytes() == (
        before[0] + b"Owner append\n" if kind == "drift" else before[0]
    )
    assert (folder / "archival_memory.md").read_bytes() == before[1]


def test_deployment_rotation_requires_review_token(transaction_backend):
    _, _, _, runtime, repo, state = transaction_backend
    memory(repo)
    (state / "config.json").write_text(
        json.dumps({"cb-rotate": True, "slider-episodes": 2})
    )
    status, preview = http.request(transaction_backend, "preview")
    assert status == 200, preview
    before = http.snapshot(repo)
    status, result = http.request(
        transaction_backend, "apply", preview_id=preview["preview_id"]
    )
    assert status == 409 and not result["success"], result
    assert "Review the exact" in result["error"], result
    assert http.snapshot(repo) == before
    assert not (runtime / "deployment-started").exists()


def test_powershell_interrupted_pair_reverses_from_failed_receipt(tmp_path):
    import shutil

    pwsh = shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell unavailable")
    repo = tmp_path / "project"
    (repo / ".git").mkdir(parents=True)
    before = memory(repo)
    home = tmp_path / "home"
    home.mkdir()
    request_path = tmp_path / "request.json"
    request_path.write_text(
        json.dumps(
            {
                "root": str(repo),
                "repos": [str(repo)],
                "home": str(home),
                "config": {"cb-rotate": True, "slider-episodes": 2},
                "identity_firewall": True,
            }
        )
    )
    code = (
        "\n"
        "param($Library,$RequestPath)\n"
        ". $Library -LibraryOnly\n"
        "$request = Get-Content -LiteralPath $RequestPath -Raw | "
        "ConvertFrom-Json\n"
        "$plan = New-DeploymentPlan $request\n"
        "$failureTarget = Join-Path $request.root "
        "'.agents/memory/episodic_memory.md'\n"
        "Copy-Item Function:Write-TransactionFile "
        "Function:OriginalWriter\n"
        "function Write-TransactionFile([string]$Path,[byte[]]$Bytes) "
        "{\n"
        "    if ($Path -eq $failureTarget) {\n"
        "        if (-not (Test-Path (Join-Path "
        "([IO.Path]::GetDirectoryName($Path)) '.checkpoint.lock'))) {\n"
        "            throw 'Checkpoint lock missing'\n"
        "        }\n"
        "        throw 'Simulated episode write interruption'\n"
        "    }\n"
        "    OriginalWriter $Path $Bytes\n"
        "}\n"
        "try { Apply-DeploymentPlan $plan $plan.preview_id; throw "
        "'Apply should fail' }\n"
        "catch {\n"
        "    if ([string]$_ -notlike '*Simulated episode write "
        "interruption*') { throw }\n"
        "}\n"
        "Set-Item Function:Write-TransactionFile (Get-Item "
        "Function:OriginalWriter).ScriptBlock\n"
        "$receiptDir = @(Get-ChildItem -LiteralPath (Join-Path "
        "$request.root '.anisguard-deployment-recovery') "
        "-Directory)[0].FullName\n"
        "$receipt = Get-Content (Join-Path $receiptDir 'receipt.json') "
        "-Raw | ConvertFrom-Json\n"
        "if ($receipt.state -ne 'failed') { throw 'Failed receipt "
        "missing' }\n"
        "$reverse = [PSCustomObject]@{root=$request.root; "
        "home=$request.home; receipt_dir=$receiptDir; "
        "action='reverse-preview';preview_id=''}\n"
        "$preview = Reverse-Deployment $reverse\n"
        "$reverse.action='reverse';$reverse.preview_id=$preview.preview"
        "_id\n"
        "$result = Reverse-Deployment $reverse\n"
        "if (-not $result.reversed) { throw 'Reverse not completed' }\n"
    )
    script = tmp_path / "failure.ps1"
    script.write_text(code)
    result = subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-File",
            str(script),
            str(ROOT / "scripts/deployment_transaction.ps1"),
            str(request_path),
        ],
        capture_output=True,
        text=True,
        # Allow the renderer's 60-second budget plus the apply and reverse.
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (repo / ".agents/memory/episodic_memory.md").read_bytes() == before[0]
    assert (repo / ".agents/memory/archival_memory.md").read_bytes() == before[1]
