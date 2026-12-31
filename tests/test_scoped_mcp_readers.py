"""Python MCP file reads remain bound across path replacement races."""

import asyncio
from pathlib import Path

import pytest

import mcp_server as mcp


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    source = repo / "src/target.py"
    source.write_text("def local_function():\n    return 'LOCAL_WORKSPACE'\n")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "target.py").write_text(
        "def foreign_function():\n    return 'FOREIGN_WORKSPACE_SENTINEL'\n"
    )
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(repo))
    return repo, source, foreign


def call(reader, repo, filepath):
    arguments = {"repo_scope": str(repo), "filepath": str(filepath)}
    if reader == "read_file_chunk":
        arguments.update(start_line=1, end_line=2)
    result = asyncio.run(mcp.call_tool(reader, arguments))
    return "\n".join(item.text for item in result)


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
@pytest.mark.parametrize("path_form", ["absolute", "relative", "uri"])
def test_ordinary_nonlinked_reads_preserve_source_and_skeleton(
    workspace, reader, path_form
):
    repo, source, _ = workspace
    path = (
        source
        if path_form == "absolute"
        else "src/target.py"
        if path_form == "relative"
        else source.as_uri()
    )
    before = source.read_bytes()
    output = call(reader, repo, path)
    assert "def local_function" in output
    assert "foreign_function" not in output
    assert source.read_bytes() == before


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
def test_parent_swap_after_validation_cannot_open_foreign_source(
    workspace, reader, monkeypatch
):
    repo, source, foreign = workspace
    original = mcp._resolve_scoped_file
    calls = 0
    swapped = False

    def swap_after_guard_check(filepath, scope):
        nonlocal calls, swapped
        checked = original(filepath, scope)
        calls += 1
        if calls == 2:
            (repo / "src").rename(repo / "original-src")
            (repo / "src").symlink_to(foreign, target_is_directory=True)
            # This is the former check/open behavior: the same checked pathname
            # now resolves to another workspace. The new fd walk must refuse it.
            assert "FOREIGN_WORKSPACE_SENTINEL" in Path(checked).read_text()
            swapped = True
        return checked

    monkeypatch.setattr(mcp, "_resolve_scoped_file", swap_after_guard_check)
    output = call(reader, repo, source)
    assert swapped
    assert "ERROR" in output
    assert "foreign_function" not in output
    assert "FOREIGN_WORKSPACE_SENTINEL" not in output


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
def test_leaf_symlink_and_foreign_absolute_reads_are_refused(workspace, reader):
    repo, source, foreign = workspace
    assert "OUTSIDE REPOSITORY SCOPE" in call(reader, repo, foreign / "target.py")
    alias = repo / "linked.py"
    alias.symlink_to(source)
    output = call(reader, repo, alias)
    assert "ERROR" in output
    assert "def local_function" not in output


def test_skeleton_uses_opened_text_without_reopening_selected_path(
    workspace, monkeypatch
):
    repo, source, _ = workspace
    original = mcp._read_scoped_source

    def read_then_remove(filepath, scope):
        text = original(filepath, scope)
        source.unlink()
        return text

    monkeypatch.setattr(mcp, "_read_scoped_source", read_then_remove)
    output = call("get_file_skeleton", repo, source)
    assert "def local_function" in output
    assert not source.exists()


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
@pytest.mark.parametrize(
    "replacement", ["root_symlink", "ancestor_symlink", "directory"]
)
def test_bound_repository_cannot_be_rebound_to_foreign_root(
    tmp_path, monkeypatch, reader, replacement
):
    parent = tmp_path / "selected-parent"
    repo = parent / "repo"
    repo.mkdir(parents=True)
    (repo / "target.py").write_text("def local_function():\n    return 'LOCAL'\n")
    foreign_parent = tmp_path / "foreign-parent"
    foreign = foreign_parent / "repo"
    foreign.mkdir(parents=True)
    (foreign / "target.py").write_text(
        "def foreign_function():\n    return 'FOREIGN_ROOT_SENTINEL'\n"
    )
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(repo))
    assert "def local_function" in call(reader, repo, "target.py")

    if replacement == "ancestor_symlink":
        parent.rename(tmp_path / "original-parent")
        parent.symlink_to(foreign_parent, target_is_directory=True)
    else:
        repo.rename(parent / "original-repo")
        if replacement == "root_symlink":
            repo.symlink_to(foreign, target_is_directory=True)
        else:
            foreign.rename(repo)
    assert "FOREIGN_ROOT_SENTINEL" in (repo / "target.py").read_text()
    output = call(reader, repo, "target.py")
    assert "not bound" in output
    assert "FOREIGN_ROOT_SENTINEL" not in output
    assert "foreign_function" not in output


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
def test_regular_root_swap_after_authorization_refuses_opened_foreign_identity(
    workspace, reader, monkeypatch
):
    repo, source, foreign = workspace
    (foreign / "src").mkdir()
    (foreign / "src/target.py").write_text(
        "def foreign_function():\n    return 'FOREIGN_ROOT_SENTINEL'\n"
    )
    original = mcp._resolve_scoped_file
    calls = 0

    def replace_after_validation(filepath, scope):
        nonlocal calls
        checked = original(filepath, scope)
        calls += 1
        if calls == 2:
            repo.rename(repo.parent / "original-repository")
            foreign.rename(repo)
            assert "FOREIGN_ROOT_SENTINEL" in Path(checked).read_text()
        return checked

    monkeypatch.setattr(mcp, "_resolve_scoped_file", replace_after_validation)
    output = call(reader, repo, source)
    assert calls == 2
    assert "ERROR" in output
    assert "foreign_function" not in output
    assert "FOREIGN_ROOT_SENTINEL" not in output


@pytest.mark.parametrize("reader", ["read_file_chunk", "get_file_skeleton"])
def test_missing_directory_handle_support_fails_closed(workspace, reader, monkeypatch):
    repo, source, _ = workspace
    monkeypatch.setattr(mcp.os, "supports_dir_fd", set())
    output = call(reader, repo, source)
    assert "Safe scoped file handles are unavailable" in output
    assert "local_function" not in output
