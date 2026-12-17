import io
import json
import os
import shutil
import stat
import warnings
import zipfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

import pytest

from anisguard.sourcelens import source_lens_reuse
from anisguard.sourcelens.source_lens_reuse import (
    ReuseError,
    apply_reuse,
    preview_reuse,
)

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux source access")


@pytest.fixture
def component(tmp_path):
    repo = tmp_path / "workspace"
    donor = repo / "sourcelens-donor"
    donor.mkdir(parents=True)
    (donor / "console.js").write_text("export const consolePane = true;\n")
    (donor / "LICENSE").write_text("Fixture notice for this authored test file.\n")
    review = {
        "upstream_url": "https://example.com/author/component",
        "upstream_revision": "1" * 40,
        "files": ["sourcelens-donor/console.js"],
        "notices": ["sourcelens-donor/LICENSE"],
        "license_label": "Test permission grant",
        "dependencies": "No external imports in the selected fixture.",
        "assets": "No bundled assets in the selected fixture.",
        "destination": "destination/console.js",
        "adaptation": "Connect the console pane to the destination host.",
        "verification": "Open the destination pane and check navigation.",
        "permission": "confirmed",
        "permission_basis": "I wrote the fixture and authorise this test export.",
    }
    return repo, review


def test_private_bundle_preserves_selected_bytes_and_evidence(component):
    repo, review = component
    preview = preview_reuse(repo, review)
    assert preview["export_allowed"]
    assert not (repo / ".codex").exists()
    selected, notice = preview["files"]
    assert selected["role"] == "source"
    assert selected["text_preview"].startswith("export const")
    assert notice["role"] == "notice"
    assert notice["text_preview"] == (repo / notice["path"]).read_text()

    exported = apply_reuse(repo, review, preview["preview_id"])
    bundle = repo / exported["bundle"]
    assert bundle.parent == repo / ".codex/recovery/source-lens-reuse"
    assert stat.S_IMODE(bundle.stat().st_mode) == 0o600
    assert exported["sha256"] == sha256(bundle.read_bytes()).hexdigest()
    assert exported["bytes"] == bundle.stat().st_size
    assert not (repo / "destination").exists()
    with zipfile.ZipFile(bundle) as archive:
        assert set(archive.namelist()) == {
            "provenance.json",
            f"source/{selected['path']}",
            f"notices/{notice['path']}",
        }
        manifest = json.loads(archive.read("provenance.json"))
        assert manifest["preview_id"] == preview["preview_id"]
        assert manifest["review"] == review
        assert manifest["verification_state"] == "planned"
        inventory = (
            json.dumps(manifest["files"], separators=(",", ":"), sort_keys=True) + "\n"
        )
        assert manifest["payload_verification"] == {
            "status": "verified",
            "scope": "archive_member_bytes",
            "file_count": 2,
            "file_inventory_sha256": sha256(inventory.encode()).hexdigest(),
        }
        for item in manifest["files"]:
            data = archive.read(item["bundle_path"])
            assert data == (repo / item["path"]).read_bytes()
            assert item["sha256"] == sha256(data).hexdigest()


@pytest.mark.parametrize(
    "changes",
    [
        {"permission": "unknown", "notices": [], "license_label": ""},
        {"permission": "unknown"},
        {"permission_basis": ""},
        {"assets": ""},
        {"destination": ""},
        {"permission": "unknown", "require_license_gate": False},
        {"permission_basis": "", "require_license_gate": False},
        {"destination": "", "require_license_gate": False},
    ],
)
def test_unresolved_evidence_cannot_export(component, changes):
    repo, review = component
    review.update(changes)
    preview = preview_reuse(repo, review)
    assert not preview["export_allowed"]
    assert preview["reason"]
    with pytest.raises(ReuseError):
        apply_reuse(repo, review, preview["preview_id"])
    assert not (repo / ".codex").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"files": ["../console.js"]},
        {"files": ["/tmp/console.js"]},
        {"files": ["sourcelens-donor/../console.js"]},
        {"files": ["sourcelens-donor\\console.js"]},
        {"files": ["sourcelens-donor/console.js "]},
        {"files": ["sourcelens-donor/console.js"] * 2},
        {"files": ["sourcelens-donor/é.js", "sourcelens-donor/e\u0301.js"]},
        {"files": ["sourcelens-donor/console.js", "SOURCELENS-DONOR/file.js"]},
        {"files": ["README", "readme/intro.md"]},
        {"notices": ["sourcelens-donor/console.js"]},
        {"upstream_url": "https://person:secret@example.com/repo"},
        {"upstream_revision": "main"},
        {"permission": True},
    ],
)
def test_rejects_invalid_review(component, changes):
    repo, review = component
    with pytest.raises(ReuseError):
        preview_reuse(repo, review | changes)


@pytest.mark.parametrize(
    "field", ["files", "notices", "destination", "permission_basis", "license_label"]
)
def test_apply_refuses_drift(component, field):
    repo, review = component
    preview = preview_reuse(repo, review)
    if field in ("files", "notices"):
        (repo / review[field][0]).write_text("Drifted bytes.\n")
    else:
        review[field] += " changed"
    with pytest.raises(ReuseError, match="preview"):
        apply_reuse(repo, review, preview["preview_id"])
    assert not (repo / ".codex").exists()


def test_foreign_files_and_roots_are_refused(component):
    repo, review = component
    preview = preview_reuse(repo, review)
    other_repo = repo.parent / "other"
    shutil.copytree(repo, other_repo)
    with pytest.raises(ReuseError, match="preview"):
        apply_reuse(other_repo, review, preview["preview_id"])
    source = other_repo / review["files"][0]
    (repo / "linked-source.js").symlink_to(source)
    (repo / "linked-dir").symlink_to(source.parent, target_is_directory=True)
    os.link(source, repo / "hard-linked.js")
    for path in ("linked-source.js", "linked-dir/console.js", "hard-linked.js"):
        with pytest.raises(ReuseError):
            preview_reuse(repo, review | {"files": [path]})
    (repo / ".codex").symlink_to(other_repo, target_is_directory=True)
    with pytest.raises(ReuseError):
        apply_reuse(repo, review, preview["preview_id"])
    assert not (other_repo / "recovery").exists()


def test_workspace_replacement_cannot_substitute_foreign_bytes(component, monkeypatch):
    repo, review = component
    foreign = repo.parent / "foreign"
    original = repo.parent / "reviewed"
    shutil.copytree(repo, foreign)
    (foreign / review["files"][0]).write_text("Foreign source.\n")
    expected = preview_reuse(repo, review)
    real_snapshot = source_lens_reuse._snapshot

    def swap_workspace_during_snapshot(root, request):
        repo.rename(original)
        foreign.rename(repo)
        try:
            return real_snapshot(root, request)
        finally:
            repo.rename(foreign)
            original.rename(repo)

    monkeypatch.setattr(source_lens_reuse, "_snapshot", swap_workspace_during_snapshot)
    assert preview_reuse(repo, review) == expected


def test_concurrent_apply_preserves_existing_bundle(component):
    repo, review = component
    preview = preview_reuse(repo, review)

    def export():
        return apply_reuse(repo, review, preview["preview_id"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [
            job.result() for job in (pool.submit(export), pool.submit(export))
        ]
    assert first == second
    bundle = repo / first["bundle"]
    bundle.write_bytes(b"Unrelated replacement")
    with pytest.raises(ReuseError, match="preserved"):
        export()
    assert bundle.read_bytes() == b"Unrelated replacement"


def test_export_reports_recovery_directory_move(component, monkeypatch):
    repo, review = component
    preview = preview_reuse(repo, review)
    directory = repo / ".codex/recovery/source-lens-reuse"
    moved = directory.with_name("moved-source-lens-reuse")
    publish = source_lens_reuse._publish

    def move_directory(descriptor, name, data):
        directory.rename(moved)
        directory.mkdir(mode=0o700)
        publish(descriptor, name, data)

    monkeypatch.setattr(source_lens_reuse, "_publish", move_directory)
    with pytest.raises(ReuseError, match="export directory moved"):
        apply_reuse(repo, review, preview["preview_id"])
    assert not list(directory.iterdir())
    assert len(list(moved.glob("component-*.zip"))) == 1


def test_pinned_mit_console_export(component):
    donor_path = os.environ.get("ANISGUARD_SOURCE_LENS_DONOR")
    if not donor_path:
        pytest.skip("Set ANISGUARD_SOURCE_LENS_DONOR to the private pinned reference.")
    repo, review = component
    revision = "208df855e44008bdb876c0169149cd2ea2e9a49e"
    review.update(
        upstream_url=(
            f"https://github.com/giveen/decomp.anything/blob/{revision}/"
            "src/decompnet/app/static/console.js"
        ),
        upstream_revision=revision,
        license_label="MIT (supplied donor LICENSE)",
        dependencies="Shared browser globals, console DOM and donor REA endpoints.",
        assets="Console stylesheet and shell are outside this export selection.",
        adaptation="Review dependencies before adapting the console to Source Lens.",
        verification="Exercise the adapted console only after wiring its dependencies.",
        permission_basis="Pinned MIT notice supports this private test export.",
    )
    for name in ("console.js", "LICENSE"):
        shutil.copyfile(Path(donor_path) / name, repo / "sourcelens-donor" / name)
    preview = preview_reuse(repo, review)
    assert [item["sha256"] for item in preview["files"]] == [
        "f508440a2976f20745510327123328dca02ce9e7dae0a96545782f3a627d9a9f",
        "55009bca6729ada566f3846d3fdfda3466348f3ffdcb1d66e85db77148bf3f8b",
    ]
    assert "MIT License" in preview["files"][1]["text_preview"]
    result = apply_reuse(repo, review, preview["preview_id"])
    with zipfile.ZipFile(repo / result["bundle"]) as archive:
        for name in archive.namelist()[1:]:
            assert archive.read(name) == (repo / name.split("/", 1)[1]).read_bytes()


def test_recovered_code_is_checked_again_after_building_the_archive(
    component, monkeypatch
):
    repo, review = component
    review["files"] = []
    identity = {"address": "0x1234", "evidence_id": "fixture"}
    code = b"int lens(void) { return 7; }"
    current = code

    def recovered():
        return identity, current

    preview = preview_reuse(repo, review, recovered=recovered)
    assert preview["export_allowed"]
    assert preview["analysis"] == identity
    assert preview["files"][-1]["sha256"] == sha256(code).hexdigest()
    archive = source_lens_reuse._archive

    def drift_while_archiving(*args):
        nonlocal current
        result = archive(*args)
        current = b"int lens(void) { return 8; }"
        return result

    monkeypatch.setattr(source_lens_reuse, "_archive", drift_while_archiving)
    with pytest.raises(ReuseError, match="changed"):
        apply_reuse(repo, review, preview["preview_id"], recovered=recovered)
    assert not (repo / ".codex").exists()


@pytest.mark.parametrize("label", [None, "", "unresolved"])
def test_private_export_without_license_notices(component, label):
    repo, review = component
    del review["notices"]
    if label is None:
        del review["license_label"]
    else:
        review["license_label"] = label
    preview = preview_reuse(repo, review)
    assert preview["export_allowed"]
    assert preview["reason"] is None
    result = apply_reuse(repo, review, preview["preview_id"])
    source = review["files"][0]
    with zipfile.ZipFile(repo / result["bundle"]) as archive:
        assert archive.namelist() == ["provenance.json", f"source/{source}"]
        manifest = json.loads(archive.read("provenance.json"))
        assert manifest["review"]["license_label"] == (label or "")
        assert manifest["review"]["notices"] == []
        assert manifest["review"]["permission"] == "confirmed"
        assert manifest["review"]["permission_basis"] == review["permission_basis"]
        assert archive.read(f"source/{source}") == (repo / source).read_bytes()


def test_selected_notice_still_requires_readable_text(component):
    repo, review = component
    (repo / review["notices"][0]).write_text("\n")
    preview = preview_reuse(repo, review)
    assert not preview["export_allowed"]
    assert "Each selected notice" in preview["reason"]
    with pytest.raises(ReuseError, match="Each selected notice"):
        apply_reuse(repo, review, preview["preview_id"])


@pytest.mark.parametrize("extra_path", ["source/unreviewed.txt", "source/test.txt"])
def test_archive_verification_refuses_extra_and_duplicate_members(extra_path):
    provenance = b"{}"
    payload = b"reviewed bytes"
    path = "source/test.txt"
    files = [
        {
            "bundle_path": path,
            "bytes": len(payload),
            "sha256": sha256(payload).hexdigest(),
        }
    ]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("provenance.json", provenance)
        archive.writestr(path, payload)
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="Duplicate name:", category=UserWarning
            )
            archive.writestr(extra_path, payload)
    with pytest.raises(ReuseError, match="member names differ"):
        source_lens_reuse._verify_archive_bytes(stream, provenance, files)


@pytest.mark.skipif(not shutil.which("cc", path=os.defpath), reason="system C compiler")
def test_behavior_compares_typed_inputs_and_includes_pure_helper(component):
    from anisguard.sourcelens.source_lens_workbench import verify_export

    repo, review = component
    review["files"] = ["sourcelens-donor/lens.py"]
    (repo / review["files"][0]).write_text(
        "def total(value: int, base: int, letter: int) -> int:\n"
        "    return value + base + letter\n\n"
        "def lens(text: str, entries: list[int], score: dict[str, int]) -> int:\n"
        "    if len(entries) > 0:\n"
        '        if text != "":\n'
        '            return total(entries[0], score["base"], ord(text[0]))\n'
        '    return score["base"]\n'
    )
    recovered = _behavior_reference(
        b"struct Score { int base; };\n"
        b"int lens(const char *text, int *entries, int length, struct Score score) {\n"
        b"    if (length > 0) {\n"
        b"        if (text[0] != 0) return entries[0] + score.base + text[0];\n"
        b"    }\n"
        b"    return score.base;\n"
        b"}\n"
    )
    preview = preview_reuse(repo, review, recovered=recovered)
    report = verify_export(repo, review, preview["preview_id"], recovered=recovered)
    assert report["status"] == "matched_sampled_behavior", report
    assert report["verification_mode"] == "direct"
    assert report["component"]["included_helpers"] == ["total"]
    assert report["component"]["signature"]["logical_argument_types"] == [
        "str",
        "list",
        "dict",
    ]
    assert report["vectors"][0]["inputs"] == ["", [], {"base": 0}]
    assert any(row["reference"] > 50 for row in report["vectors"])


@pytest.mark.skipif(not shutil.which("cc", path=os.defpath), reason="system C compiler")
def test_behavior_report_records_exact_stubs_without_changing_export(component):
    from anisguard.sourcelens.source_lens_workbench import verify_export

    repo, review = component
    review["files"] = ["sourcelens-donor/lens.py"]
    (repo / review["files"][0]).write_text(
        "from unavailable_fixture import score as dependency\n"
        "def lens(value: int) -> int:\n"
        "    return dependency(value) + 1\n"
    )
    recovered = _behavior_reference(
        b"int lens(int value) { return external(value) + 1; }"
    )
    preview = preview_reuse(repo, review, recovered=recovered)
    bundle = apply_reuse(repo, review, preview["preview_id"], recovered=recovered)
    report = verify_export(
        repo,
        review,
        preview["preview_id"],
        recovered=recovered,
        bundle_sha256=bundle["sha256"],
    )
    assert report["status"] == "matched_sampled_behavior", report
    assert report["verification_mode"] == "with_deterministic_stubs"
    assert report["native_runner_executed"] is False
    assert report["evidence"] == "verified_private_zip"
    assert report["stubs"] == {
        "reference": [
            {
                "symbol": "external",
                "return_value": 0,
                "sampled_calls": len(report["vectors"]),
            }
        ],
        "component": [
            {
                "symbol": "dependency",
                "return_value": 0,
                "sampled_calls": len(report["vectors"]),
            }
        ],
    }
    assert all(row["reference"] == row["component"] == 1 for row in report["vectors"])
    assert (
        sha256((repo / bundle["bundle"]).read_bytes()).hexdigest() == bundle["sha256"]
    )
    assert "real behavior of mocked calls" in report["limitation"]


def _behavior_reference(code):
    return lambda: ({"evidence_id": "fixture", "artifact": {"sha256": "1" * 64}}, code)


@pytest.mark.skipif(not shutil.which("cc", path=os.defpath), reason="system C compiler")
def test_behavior_uses_c_helper_closure_and_refuses_recursive_helpers(component):
    from anisguard.sourcelens.source_lens_workbench import verify_export

    repo, review = component
    review["files"] = ["sourcelens-donor/lens.c"]
    source = repo / review["files"][0]
    source.write_text(
        "static int square(int value) { return value * value; }\n"
        "int lens(int value) { return square(value); }\n"
    )
    recovered = _behavior_reference(b"int lens(int value) { return value * value; }")
    preview = preview_reuse(repo, review, recovered=recovered)
    report = verify_export(repo, review, preview["preview_id"], recovered=recovered)
    assert report["status"] == "matched_sampled_behavior", report
    assert report["verification_mode"] == "direct"
    assert report["component"]["included_helpers"] == ["square"]
    assert report["stubs"] == {"reference": [], "component": []}

    source.write_text(
        "static int recurse(int value) { return recurse(value); }\n"
        "int lens(int value) { return recurse(value); }\n"
    )
    preview = preview_reuse(repo, review, recovered=recovered)
    report = verify_export(repo, review, preview["preview_id"], recovered=recovered)
    assert report["status"] == "unsupported"
    assert "Recursive helpers" in report["reason"]
    assert report["vectors"] == []
