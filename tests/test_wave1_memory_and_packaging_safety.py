"""Wave 1 regression tests: memory integrity (AG-01/AG-13) and packaging closure (AG-02)."""

from __future__ import annotations

import glob
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cold_archive  # noqa: E402
from anisguard.core import turn_router  # noqa: E402
from scripts import (  # noqa: E402
    check_public_artifacts,
    hook_capture,
    package_release,
)


def _write_archival_episodes(
    archival_path: Path, start: int, count: int, *, pad_bytes: int = 0
) -> None:
    archival_path.parent.mkdir(parents=True, exist_ok=True)
    blocks = ["# Archival Memory\n\n## Entries\n\n"]
    padding = "x" * pad_bytes
    for i in range(start, start + count):
        blocks.append(
            f"### Archived episode {i}: 2026-08-{(i % 28) + 1:02d}\n"
            f"- Observed-at: 2026-08-{(i % 28) + 1:02d}T00:{i % 60:02d}:00Z\n"
            f"- Summary: Episode {i} sentinel_token_{i} {padding}\n\n"
        )
    archival_path.write_text("".join(blocks), encoding="utf-8")


def _append_archival_episodes(
    archival_path: Path, start: int, count: int, *, pad_bytes: int = 0
) -> None:
    blocks = [archival_path.read_text(encoding="utf-8")]
    padding = "y" * pad_bytes
    for i in range(start, start + count):
        blocks.append(
            f"### Archived episode {i}: 2026-09-{(i % 28) + 1:02d}\n"
            f"- Observed-at: 2026-09-{(i % 28) + 1:02d}T00:{i % 60:02d}:00Z\n"
            f"- Summary: Followup episode {i} sentinel_token_{i} {padding}\n\n"
        )
    archival_path.write_text("".join(blocks), encoding="utf-8")


def _seed_packed_repo(tmp_path: Path) -> tuple[Path, Path, dict]:
    repo = tmp_path / "repo"
    mem = repo / ".agents" / "memory"
    _write_archival_episodes(mem / "archival_memory.md", 1, 10)
    res = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=3)
    assert res["status"] == "packed"
    assert res["cold_records_total"] == 7
    return repo, mem, res


def test_cold_archive_refuses_repack_on_corrupt_index_preserving_archive(
    tmp_path: Path,
) -> None:
    repo, mem, first = _seed_packed_repo(tmp_path)
    archive_path = Path(first["archive_path"])
    idx_path = mem / cold_archive.COLD_INDEX_NAME
    archival_path = mem / "archival_memory.md"

    _append_archival_episodes(archival_path, 20, 12, pad_bytes=450)
    idx_path.write_text("{truncated_json", encoding="utf-8")

    orig_archive = archive_path.read_bytes()
    orig_idx = idx_path.read_bytes()
    orig_archival = archival_path.read_bytes()

    res = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=3)
    assert res["status"] == "refused_corrupt_cold_store"
    assert res["error_code"] == "corrupt_index"
    assert res["packed"] is False
    assert archive_path.read_bytes() == orig_archive
    assert idx_path.read_bytes() == orig_idx
    assert archival_path.read_bytes() == orig_archival

    auto_res = cold_archive.auto_pack_archival_if_needed(
        repo, max_hot_bytes=4096, keep_recent_hot=3
    )
    assert auto_res["packed"] is False
    assert auto_res["status"] == "refused_corrupt_cold_store"
    assert archive_path.read_bytes() == orig_archive


def test_cold_archive_refuses_repack_on_tampered_missing_or_orphan_blob(
    tmp_path: Path,
) -> None:
    # 1. Tampered archive bytes (SHA mismatch)
    repo1, mem1, first1 = _seed_packed_repo(tmp_path / "tamper")
    arc1 = Path(first1["archive_path"])
    _append_archival_episodes(mem1 / "archival_memory.md", 30, 6)
    tampered = bytearray(arc1.read_bytes())
    tampered[-1] ^= 0xFF
    arc1.write_bytes(bytes(tampered))
    res1 = cold_archive.pack_archival_to_cold_store(repo1, keep_recent_hot=2)
    assert res1["status"] == "refused_corrupt_cold_store"
    assert res1["error_code"] == "archive_sha_mismatch"
    assert arc1.read_bytes() == bytes(tampered)
    assert cold_archive.cold_archive_status(repo1).get("corrupt") is True

    # 2. Missing archive blob referenced by index
    repo2, mem2, first2 = _seed_packed_repo(tmp_path / "missing")
    Path(first2["archive_path"]).unlink()
    _append_archival_episodes(mem2 / "archival_memory.md", 30, 6)
    res2 = cold_archive.pack_archival_to_cold_store(repo2, keep_recent_hot=2)
    assert res2["status"] == "refused_corrupt_cold_store"
    assert res2["error_code"] == "missing_archive"
    assert cold_archive.cold_archive_status(repo2).get("corrupt") is True

    # 3. Orphan archive blob without index
    repo3, mem3, first3 = _seed_packed_repo(tmp_path / "orphan")
    (mem3 / cold_archive.COLD_INDEX_NAME).unlink()
    _append_archival_episodes(mem3 / "archival_memory.md", 30, 6)
    orig_blob = Path(first3["archive_path"]).read_bytes()
    res3 = cold_archive.pack_archival_to_cold_store(repo3, keep_recent_hot=2)
    assert res3["status"] == "refused_corrupt_cold_store"
    assert res3["error_code"] == "index_missing"
    assert Path(first3["archive_path"]).read_bytes() == orig_blob
    assert cold_archive.cold_archive_status(repo3).get("corrupt") is True


def test_cold_archive_refuses_repack_when_decompression_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, mem, first = _seed_packed_repo(tmp_path)
    arc = Path(first["archive_path"])
    archival = mem / "archival_memory.md"
    _append_archival_episodes(archival, 40, 6)
    orig_arc = arc.read_bytes()
    orig_archival = archival.read_bytes()

    def _boom(_blob: bytes, _codec: str) -> bytes:
        raise RuntimeError("zstd binary unavailable for cold archive decompression")

    monkeypatch.setattr(cold_archive, "_decompress_payload", _boom)
    res = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=2)
    assert res["status"] == "refused_corrupt_cold_store"
    assert res["error_code"] == "unreadable_archive"
    assert arc.read_bytes() == orig_arc
    assert archival.read_bytes() == orig_archival


def test_cold_archive_saves_all_preimages_and_restores_cleanly(tmp_path: Path) -> None:
    repo, mem, first = _seed_packed_repo(tmp_path)
    arc = Path(first["archive_path"])
    idx = mem / cold_archive.COLD_INDEX_NAME
    archival = mem / "archival_memory.md"

    _append_archival_episodes(archival, 50, 8)
    before_archival = archival.read_bytes()
    before_idx = idx.read_bytes()
    before_arc = arc.read_bytes()

    second = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=3)
    assert second["status"] == "packed"
    assert second["cold_records_total"] == 15
    assert second["preimage_sha256"] == hashlib.sha256(before_archival).hexdigest()
    assert (
        second["cold_index_preimage_sha256"] == hashlib.sha256(before_idx).hexdigest()
    )
    assert (
        second["cold_archive_preimage_sha256"] == hashlib.sha256(before_arc).hexdigest()
    )
    assert Path(second["preimage_manifest_path"]).is_file()

    receipt_dir = Path(second["preimage_manifest_path"]).parent
    restored = cold_archive.restore_cold_archive_from_receipt(repo, receipt_dir)
    assert restored["status"] == "restored"
    assert archival.read_bytes() == before_archival
    assert idx.read_bytes() == before_idx
    assert arc.read_bytes() == before_arc


def test_cold_archive_aborts_before_truncating_archival_on_postwrite_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, mem, first = _seed_packed_repo(tmp_path)
    archival = mem / "archival_memory.md"
    _append_archival_episodes(archival, 60, 6)
    orig_archival = archival.read_bytes()

    real_inspect = cold_archive._inspect_existing_cold_store
    calls = {"n": 0}

    def _fail_second_inspect(mem_dir: Path):
        calls["n"] += 1
        if calls["n"] == 2:
            return (
                "corrupt_archive",
                [],
                {"reason": "simulated post-write verification error"},
            )
        return real_inspect(mem_dir)

    monkeypatch.setattr(
        cold_archive, "_inspect_existing_cold_store", _fail_second_inspect
    )
    with pytest.raises(RuntimeError, match="archival_memory.md left untouched"):
        cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=2)
    assert archival.read_bytes() == orig_archival


def test_cold_archive_observer_mode_refuses_mutation_zero_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "obs_repo"
    mem = repo / ".agents" / "memory"
    _write_archival_episodes(mem / "archival_memory.md", 1, 20, pad_bytes=300)
    orig = (mem / "archival_memory.md").read_bytes()
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")

    res = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=3)
    assert res["status"] == "refused_observer_mode"
    assert not (mem / ".cold_archive.lock").exists()
    assert not (mem / cold_archive.COLD_INDEX_NAME).exists()

    auto_res = cold_archive.auto_pack_archival_if_needed(repo, max_hot_bytes=4096)
    assert auto_res["status"] == "refused_observer_mode"
    assert auto_res["packed"] is False
    assert (mem / "archival_memory.md").read_bytes() == orig


def test_turn_router_records_degraded_signal_on_refused_cold_autopack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "router_repo"
    mem = repo / ".agents" / "memory"
    _write_archival_episodes(mem / "archival_memory.md", 1, 120, pad_bytes=450)
    (mem / cold_archive.COLD_INDEX_NAME).write_text("{corrupt", encoding="utf-8")
    (mem / cold_archive.COLD_ARCHIVE_ZST).write_bytes(b"PRESERVE_ME")

    degraded: list[str] = []
    trace: dict = {"prompt": "check router"}
    turn_router._persist_route_trace(repo, trace, degraded)

    assert any(s.startswith("cold_archive_autopack:corrupt_index") for s in degraded)
    assert (mem / cold_archive.COLD_ARCHIVE_ZST).read_bytes() == b"PRESERVE_ME"


def test_hook_capture_work_journal_refuses_overwrite_on_read_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "journal_repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    journal = mem / "work_journal.md"
    original = "# Work Journal\n\n- [2026-12-01T00:00:00Z] crucial historical entry\n"
    journal.write_text(original, encoding="utf-8")

    real_read_text = Path.read_text

    def _deny_journal_read(self: Path, *args, **kwargs):
        if self == journal:
            raise PermissionError("simulated unreadable work_journal.md")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _deny_journal_read)
    ok = hook_capture._append_work_journal_entry(
        repo,
        {
            "captured_at": "2026-12-14T00:00:00Z",
            "event": "PreCompact",
            "host": "codex",
            "snapshot_id": "snap-test123",
            "git_head": "abc123",
        },
        ["cold_archive.py"],
        "test prompt",
    )
    assert ok is False
    monkeypatch.undo()
    assert journal.read_text(encoding="utf-8") == original


def test_package_release_python_import_closure_and_public_scan() -> None:
    required_track1 = {
        "anisguard/core/compaction_pipeline.py",
        "anisguard/core/elastic_budget.py",
        "anisguard/core/exploratory_diffusion.py",
        "anisguard/core/mcp_param_coercion.py",
        "anisguard/core/rank_fusion.py",
        "anisguard/core/secret_guard.py",
        "anisguard/platform/hook_harnesses.py",
    }
    assert required_track1 <= set(package_release.COMMON_FILES)
    for rel in sorted(required_track1):
        assert (
            check_public_artifacts.check_member(
                f"AnisGuard-Release/{rel}", (ROOT / rel).read_bytes()
            )
            == []
        )
    assert package_release.verify_python_import_closure("linux") == []
    assert package_release.verify_python_import_closure("windows") == []


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_packaged_entrypoints_import_cleanly_in_isolated_staging_outside_checkout(
    platform: str, tmp_path: Path
) -> None:
    staging = tmp_path / f"staged-{platform}"
    staging.mkdir()
    for rel in package_release.COMMON_FILES + package_release.PLATFORM_FILES[platform]:
        if Path(rel).suffix in {".py", ".json"}:
            package_release.copy_file(rel, staging)

    probe = tmp_path / f"probe_{platform}.py"
    probe.write_text(
        r"""
import importlib
import json
import sys
from pathlib import Path

staging = Path(sys.argv[1]).resolve()
platform = sys.argv[2]
sys.path.insert(0, str(staging))

modules = [
    "cold_archive",
    "unified_learning",
    "mcp_server",
    "anisguard.core.adaptive_lod",
    "anisguard.core.compaction_pipeline",
    "anisguard.core.elastic_budget",
    "anisguard.core.exploratory_diffusion",
    "anisguard.core.mcp_param_coercion",
    "anisguard.core.rank_fusion",
    "anisguard.core.secret_guard",
    "anisguard.platform.hook_harnesses",
    "anisguard.platform.runtime_registration",
    "scripts.anisguard_doctor",
    "scripts.hook_capture",
    "scripts.live_pulse",
    "scripts.save_before_compaction",
]
if platform == "linux":
    modules.append("scripts.ordinary_chat_context")
loaded = {}
for name in modules:
    mod = importlib.import_module(name)
    mod_file = Path(mod.__file__).resolve()
    assert mod_file.is_relative_to(staging), f"{name} loaded outside staging: {mod_file}"
    loaded[name] = str(mod_file.relative_to(staging))
print(json.dumps({"ok": True, "count": len(loaded)}))
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-I", str(probe), str(staging), platform],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    expected_count = 17 if platform == "linux" else 16
    assert json.loads(proc.stdout.splitlines()[-1]) == {
        "ok": True,
        "count": expected_count,
    }


def test_nfpm_yaml_has_no_stale_runtime_pins_and_closes_python_imports() -> None:
    nfpm_path = ROOT / "packaging" / "nfpm.yaml"
    text = nfpm_path.read_text(encoding="utf-8")
    assert "runtime/releases" not in text

    srcs = re.findall(r"^\s*-\s*src:\s*(\S+)", text, re.M)
    nfpm_files: set[str] = set()
    for src in srcs:
        if src.startswith("/"):
            continue
        pattern = str(ROOT / src.lstrip("./"))
        matched = glob.glob(pattern)
        assert matched, f"packaging/nfpm.yaml src matched nothing: {src}"
        for item in matched:
            p = Path(item)
            if p.is_file():
                nfpm_files.add(p.resolve().relative_to(ROOT).as_posix())

    assert "gem-core" in nfpm_files
    assert "context_controller_presets.json" in nfpm_files
    assert "scripts/anisguard_doctor.py" in nfpm_files
    assert {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"} <= set(
        package_release.COMMON_FILES
    )
    assert package_release.verify_python_import_closure("linux", files=nfpm_files) == []

    # Regression guard: recursive nfpm directory entries must never sweep in
    # local node_modules, .runtime downloads, or __pycache__ bytecode.
    forbidden_parts = {"node_modules", ".runtime", "__pycache__"}
    for src in srcs:
        if src.startswith("/"):
            continue
        for item in glob.glob(str(ROOT / src.lstrip("./"))):
            p = Path(item)
            assert not (set(p.parts) & forbidden_parts), f"forbidden nfpm match: {p}"
            if p.is_dir():
                for child in p.rglob("*"):
                    assert not (set(child.parts) & forbidden_parts), (
                        f"nfpm directory {src} sweeps forbidden path: {child}"
                    )
