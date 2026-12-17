"""Source graph safety and actual static-relationship contracts."""

import ast
import copy
import hashlib
import json
import multiprocessing
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anisguard.core import source_graph as graph


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / ".git").mkdir()
    monkeypatch.setattr(graph, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(graph, "_engine_identity", lambda: "engine-1")
    return root


def write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def report(root, paths, selection="."):
    result = {
        "schema_version": 1,
        "repo_scope": str(root),
        "selection": selection,
        "status": "ready",
        "graph_id": "original",
        "generated_at": "test",
        "analysis": {
            "engine": "Source Lens",
            "runtime_verified": False,
            "coverage": {},
            "limits": {},
            "limitations": [],
        },
        "nodes": [],
        "edges": [],
        "unresolved": [],
        "http_clients": [],
        "source_manifest": [],
    }
    for relative in paths:
        data = (root / relative).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        file_id = "file:" + relative
        where = {
            "path": relative,
            "sha256": sha,
            "line": 1,
            "end_line": len(data.decode().splitlines()) or 1,
        }
        result["nodes"].append(
            {
                **where,
                "id": file_id,
                "kind": "file",
                "file_id": file_id,
                "label": Path(relative).name,
                "language": "python" if relative.endswith(".py") else "javascript",
            }
        )
        result["source_manifest"].append(
            {
                "path": relative,
                "sha256": sha,
                "bytes": len(data),
                "language": "python" if relative.endswith(".py") else "javascript",
                "status": "parsed",
            }
        )
        if relative.endswith(".py"):
            tree = ast.parse(data)

            def visit(node, parent, relative=relative, where=where, file_id=file_id):
                for child in ast.iter_child_nodes(node):
                    owner = parent
                    if isinstance(
                        child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                    ):
                        owner = f"symbol:{relative}:{child.lineno}:{child.name}"
                        result["nodes"].append(
                            {
                                **where,
                                "line": child.lineno,
                                "end_line": child.end_lineno,
                                "id": owner,
                                "kind": "symbol",
                                "file_id": file_id,
                                "parent": parent,
                                "label": child.name,
                                "symbol_kind": "class"
                                if isinstance(child, ast.ClassDef)
                                else "function",
                            }
                        )
                    visit(child, owner)

            visit(tree, file_id)
    return result


def stub(monkeypatch, value):
    monkeypatch.setattr(graph, "_run_cli", lambda root, selection: copy.deepcopy(value))


def test_no_cache_inspection_does_not_scan_or_launch(project, monkeypatch):
    monkeypatch.setattr(
        graph, "_directory_snapshot", lambda *_: pytest.fail("No scan on uncached GET")
    )
    monkeypatch.setattr(graph, "_run_cli", lambda *_: pytest.fail("No process on GET"))
    assert graph.inspect(str(project)) == {
        "schema_version": 1,
        "repo_scope": str(project),
        "selection": ".",
        "status": "not_analyzed",
        "freshness": "not_analyzed",
    }


def test_hierarchy_preserves_lexical_nesting_and_private_cache(project, monkeypatch):
    write(
        project,
        "package/api.py",
        "class API:\n    def outer(self):\n        def inner():\n"
        "            return 1\n        return inner()\n",
    )
    stub(monkeypatch, report(project, ["package/api.py"]))
    result = graph.analyze(str(project))
    nodes = {node["label"]: node for node in result["nodes"]}
    assert nodes["api.py"]["parent"] == nodes["package"]["id"]
    assert nodes["outer"]["parent"] == nodes["API"]["id"]
    assert nodes["inner"]["parent"] == nodes["outer"]["id"]
    assert nodes["inner"]["file_id"] == nodes["api.py"]["id"]
    assert graph.inspect(str(project))["freshness"] == "current"
    assert graph.CACHE_DIR.stat().st_mode & 0o077 == 0
    assert next(graph.CACHE_DIR.glob("*.json")).stat().st_mode & 0o077 == 0
    assert not (project / ".codex").exists()


def test_first_app_cache_creation_does_not_mark_snapshot_stale(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    monkeypatch.setattr(graph, "APP_ROOT", project)
    monkeypatch.setattr(graph, "CACHE_DIR", project / ".codex/cache/project-flow")
    stub(monkeypatch, report(project, ["main.py"]))
    graph.analyze(str(project))
    assert graph.inspect(str(project))["freshness"] == "current"


def test_curated_labels_only_for_actual_app_root(project):
    value = {
        "nodes": [
            {"id": "file:server.py", "kind": "file", "path": "server.py"},
            {"id": "file:ui/app.js", "kind": "file", "path": "ui/app.js"},
        ],
        "source_manifest": [],
        "analysis": {},
    }
    graph._module_groups(value, graph.APP_ROOT)
    assert {node["label"] for node in value["nodes"] if node["kind"] == "module"} == {
        "HTTP / API",
        "Interface",
    }
    other = {
        "nodes": [{"id": "file:server.py", "kind": "file", "path": "server.py"}],
        "source_manifest": [],
        "analysis": {},
    }
    graph._module_groups(other, project)
    assert other["nodes"][0]["label"] == "Root files"


def test_synthetic_root_files_group_does_not_collide_with_real_folder(
    project, monkeypatch
):
    write(project, "main.py", "value = 1\n")
    write(project, "root-files/module.py", "value = 2\n")
    stub(monkeypatch, report(project, ["main.py", "root-files/module.py"]))
    result = graph.analyze(str(project))
    nodes = {node["id"]: node for node in result["nodes"]}
    synthetic = nodes[nodes["file:main.py"]["parent"]]
    directory = nodes[nodes["file:root-files/module.py"]["parent"]]
    assert synthetic["id"] != directory["id"]
    assert synthetic["label"] == "Root files"
    assert synthetic["path"] == "."
    assert synthetic["grouping"] == "synthetic"
    assert directory["path"] == "root-files"
    assert directory["grouping"] == "directory"


def test_http_actual_dispatch_routes_have_two_ast_locations(project, monkeypatch):
    source = """class API:
    def do_GET(self):
        return self.dispatch('/api/info')
    def dispatch(self, path):
        routes = {'/api/info': (self.info, ())}
        handler, args = routes.get(path)
        handler(*args)
    def info(self):
        return 1
"""
    write(project, "api.py", source)
    write(project, "ui/client.js", "fetch(`/api/info?q=${value}`);\n")
    value = report(project, ["api.py", "ui/client.js"])
    client = value["nodes"][-1]
    value["http_clients"] = [
        {
            **{key: client[key] for key in ("path", "sha256", "line", "end_line")},
            "owner": client["id"],
            "route": "/api/info",
            "method": "GET",
        }
    ]
    stub(monkeypatch, value)
    result = graph.analyze(str(project))
    edges = [edge for edge in result["edges"] if edge["kind"] == "http"]
    assert len(edges) == 1
    assert edges[0]["target"].endswith(":info")
    assert [where["path"] for where in edges[0]["evidence"]] == [
        "ui/client.js",
        "api.py",
    ]
    assert edges[0]["evidence"][1]["line"] == 5
    assert edges[0]["confidence"] == "static"


def test_http_flask_and_no_comment_name_or_dynamic_guessing(project, monkeypatch):
    write(
        project,
        "api.py",
        "from flask import Flask\napp = Flask(__name__)\n"
        "# @app.get('/api/fake')\n@app.route('/api/real', methods=['POST'])\n"
        "def save():\n    return 1\n",
    )
    write(project, "client.js", "fetch('/api/real');\n")
    value = report(project, ["api.py", "client.js"])
    file = next(node for node in value["nodes"] if node["id"] == "file:client.js")
    for route, method in [
        ("/api/real", "POST"),
        ("/api/fake", "GET"),
        ("/api/real", "GET"),
        ("/api/${part}", "POST"),
        ("https://other/api/real", "POST"),
    ]:
        value["http_clients"].append(
            {
                **{key: file[key] for key in ("path", "sha256", "line", "end_line")},
                "owner": file["id"],
                "route": route,
                "method": method,
            }
        )
    stub(monkeypatch, value)
    result = graph.analyze(str(project))
    assert len([edge for edge in result["edges"] if edge["kind"] == "http"]) == 1
    assert result["analysis"]["http_adapter"]["unresolved"] == 4


def test_ambiguous_routes_are_unresolved(project, monkeypatch):
    write(
        project,
        "api.py",
        "from flask import Flask\napp = Flask(__name__)\n@app.get('/same')\n"
        "def one():\n    pass\n@app.get('/same')\ndef two():\n    pass\n",
    )
    value = report(project, ["api.py"])
    file = value["nodes"][0]
    value["http_clients"] = [
        {
            **{key: file[key] for key in ("path", "sha256", "line", "end_line")},
            "owner": file["id"],
            "route": "/same",
            "method": "GET",
        }
    ]
    stub(monkeypatch, value)
    result = graph.analyze(str(project))
    assert not result["edges"]
    assert result["unresolved"][-1]["reason"] == "ambiguous-local-handler"


@pytest.mark.parametrize(
    "bad",
    [
        "../main.py",
        "/etc/passwd",
        "a/../main.py",
        "a\\main.py",
        ".git/main.py",
        "private/main.py",
        "node_modules/main.py",
        "archive/main.py",
        "docs/research/main.py",
        "reference-source-1/main.py",
        "release-bundle/main.py",
        "credentials.py",
        "image.png",
    ],
)
def test_source_paths_refuse_private_and_escape_before_cache(project, bad):
    with pytest.raises(graph.SourceGraphError):
        graph.read_source(str(project), bad, "a" * 64)


def test_source_allowlist_hash_drift_and_bounded_lines(project, monkeypatch):
    path = write(project, "main.py", "\n".join(f"value_{i} = {i}" for i in range(150)))
    value = report(project, ["main.py"])
    stub(monkeypatch, value)
    result = graph.analyze(str(project))
    sha = result["source_manifest"][0]["sha256"]
    excerpt = graph.read_source(str(project), "main.py", sha, 90)
    assert excerpt["start_line"] == 70
    assert excerpt["end_line"] == 130
    assert len(excerpt["text"].splitlines()) == 61
    with pytest.raises(graph.SourceGraphError, match="manifest"):
        graph.read_source(str(project), "other.py", sha)
    path.write_text("changed = 1\n")
    assert graph.inspect(str(project))["status"] == "stale"
    assert graph.inspect(str(project))["freshness"] == "source_changed"
    with pytest.raises(graph.SourceGraphError) as error:
        graph.read_source(str(project), "main.py", sha)
    assert error.value.http_status == 409


def test_added_source_directory_and_engine_invalidate_cache(project, monkeypatch):
    write(project, "src/main.py", "value = 1\n")
    stub(monkeypatch, report(project, ["src/main.py"]))
    graph.analyze(str(project))
    write(project, "src/new.py", "value = 2\n")
    assert graph.inspect(str(project))["freshness"] == "source_changed"
    graph.analyze(str(project))
    monkeypatch.setattr(graph, "_engine_identity", lambda: "engine-2")
    assert graph.inspect(str(project))["freshness"] == "engine_changed"


def test_symlink_component_and_special_file_are_never_read(project, tmp_path):
    outside = write(tmp_path, "outside/main.py", "private = 1\n")
    (project / "link").symlink_to(outside.parent, target_is_directory=True)
    (project / "direct.py").symlink_to(outside)
    for relative in ("link/main.py", "direct.py"):
        with pytest.raises(graph.SourceGraphError):
            graph._source(project, relative)
    os.mkfifo(project / "pipe.py")
    with pytest.raises(graph.SourceGraphError, match="regular"):
        graph._source(project, "pipe.py")


def test_source_size_limit(project):
    (project / "huge.py").write_bytes(b"a" * (graph.MAX_SOURCE_BYTES + 1))
    with pytest.raises(graph.SourceGraphError) as error:
        graph._source(project, "huge.py")
    assert error.value.http_status == 413


def test_unparsed_inventory_stays_visible_without_source_authority(
    project, monkeypatch
):
    write(project, "main.py", "value = 1\n")
    write(project, "late/extra.py", "value = 2\n")
    value = report(project, ["main.py"])
    value["source_manifest"].append(
        {
            "path": "late/extra.py",
            "sha256": "",
            "status": "file-limit",
            "bytes": 10,
            "language": "python",
        }
    )
    value["status"] = "partial"
    stub(monkeypatch, value)
    result = graph.analyze(str(project))
    file = next(node for node in result["nodes"] if node.get("path") == "late/extra.py")
    assert file["analysis_status"] == "file-limit"
    assert file["parsed"] is False and file["source_available"] is False
    assert graph.inspect(str(project))["status"] == "partial"
    with pytest.raises(graph.SourceGraphError, match="manifest"):
        graph.read_source(
            str(project),
            "late/extra.py",
            hashlib.sha256((project / "late/extra.py").read_bytes()).hexdigest(),
        )


def test_memory_source_is_allowed_but_private_memory_state_is_excluded(
    project, monkeypatch
):
    write(project, "memory_lifecycle.py", "def rotate_memory():\n    return 1\n")
    stub(monkeypatch, report(project, ["memory_lifecycle.py"]))
    result = graph.analyze(str(project))
    sha = result["source_manifest"][0]["sha256"]
    assert (
        "rotate_memory"
        in graph.read_source(str(project), "memory_lifecycle.py", sha)["text"]
    )
    with pytest.raises(graph.SourceGraphError):
        graph._relative("memory/core_memory.py")


def test_foreign_scope_and_manifest_output_do_not_replace_cache(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    good = report(project, ["main.py"])
    stub(monkeypatch, good)
    graph.analyze(str(project))
    original = next(graph.CACHE_DIR.glob("*.json")).read_bytes()
    for mutate in (
        lambda x: x.update(repo_scope="/other/project"),
        lambda x: x["source_manifest"][0].update(path="../escape.py"),
        lambda x: x["nodes"][0].update(sha256="f" * 64),
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        stub(monkeypatch, bad)
        with pytest.raises(graph.SourceGraphError):
            graph.analyze(str(project))
        assert next(graph.CACHE_DIR.glob("*.json")).read_bytes() == original


@pytest.mark.parametrize("path", ["../main.py", "./main.py", "other.py", ["main.py"]])
def test_graph_evidence_requires_an_exact_manifest_path(project, path):
    write(project, "main.py", "value = 1\n")
    value = report(project, ["main.py"])
    source = value["nodes"][0]
    value["edges"] = [
        {
            "id": "reference",
            "source": source["id"],
            "target": source["id"],
            "kind": "references",
            "confidence": "static",
            "evidence": [
                {"path": path, "sha256": source["sha256"], "line": 1, "end_line": 1}
            ],
        }
    ]
    with pytest.raises(graph.SourceGraphError) as error:
        graph._validate_graph(value, project)
    assert error.value.http_status == 502


def test_source_mutation_during_build_refuses_publication(project, monkeypatch):
    path = write(project, "main.py", "value = 1\n")
    value = report(project, ["main.py"])

    def changing(*_):
        path.write_text("value = 2\n")
        return value

    monkeypatch.setattr(graph, "_run_cli", changing)
    with pytest.raises(graph.SourceGraphError) as error:
        graph.analyze(str(project))
    assert error.value.http_status == 409
    assert not graph.CACHE_DIR.exists()


@pytest.mark.parametrize("status", [502, 503, 504])
def test_cli_failure_retains_prior_cache(project, monkeypatch, status):
    write(project, "main.py", "value = 1\n")
    stub(monkeypatch, report(project, ["main.py"]))
    graph.analyze(str(project))
    cache = next(graph.CACHE_DIR.glob("*.json"))
    before = cache.read_bytes()

    def fail(*_):
        raise graph.SourceGraphError("controlled unavailable engine", status)

    monkeypatch.setattr(graph, "_run_cli", fail)
    with pytest.raises(graph.SourceGraphError):
        graph.analyze(str(project))
    assert cache.read_bytes() == before
    assert graph.inspect(str(project))["status"] == "ready"


def test_source_mutation_after_read_refuses_publication(project, monkeypatch):
    path = write(project, "main.py", "value = 1\n")
    stub(monkeypatch, report(project, ["main.py"]))
    original = graph._http_links

    def changing(value, contents):
        original(value, contents)
        path.write_text("value = 2\n")

    monkeypatch.setattr(graph, "_http_links", changing)
    with pytest.raises(graph.SourceGraphError, match="publication"):
        graph.analyze(str(project))
    assert not graph.CACHE_DIR.exists()


def test_selection_and_scope_caches_are_isolated(project, tmp_path, monkeypatch):
    second = tmp_path / "second"
    second.mkdir()
    (second / ".git").mkdir()
    write(project, "one/main.py", "value = 1\n")
    write(project, "two/main.py", "value = 2\n")
    write(second, "one/main.py", "value = 3\n")
    monkeypatch.setattr(
        graph,
        "_run_cli",
        lambda root, selection: report(root, [selection + "/main.py"], selection),
    )
    first = graph.analyze(str(project), "one")
    graph.analyze(str(project), "two")
    graph.analyze(str(second), "one")
    assert len(list(graph.CACHE_DIR.glob("*.json"))) == 3
    assert graph.inspect(str(project))["status"] == "not_analyzed"
    assert (
        graph.inspect(str(project), "one")["source_manifest"][0]["sha256"]
        == first["source_manifest"][0]["sha256"]
    )
    with pytest.raises(graph.SourceGraphError):
        graph.read_source(
            str(project),
            "one/main.py",
            first["source_manifest"][0]["sha256"],
            selection="two",
        )


def test_two_same_scope_clients_serialize(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    value = report(project, ["main.py"])
    active = 0
    peak = 0
    guard = threading.Lock()

    def run(*_):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.03)
        with guard:
            active -= 1
        return copy.deepcopy(value)

    monkeypatch.setattr(graph, "_run_cli", run)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: graph.analyze(str(project)), range(2)))
    assert peak == 1
    assert results[0]["graph_id"] == results[1]["graph_id"]
    assert graph.inspect(str(project))["status"] == "ready"


def test_parallel_scopes_obey_global_cpu_bound(project, tmp_path, monkeypatch):
    roots = []
    for index in range(3):
        root = tmp_path / f"parallel-{index}"
        root.mkdir()
        (root / ".git").mkdir()
        write(root, "main.py", f"value = {index}\n")
        roots.append(root)
    guard = threading.Lock()
    active = peak = 0

    def run(root, selection):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.04)
        with guard:
            active -= 1
        return report(root, ["main.py"])

    monkeypatch.setattr(graph, "_run_cli", run)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda root: graph.analyze(str(root)), roots))
    assert peak == 2
    assert len({value["graph_id"] for value in results}) == 3


def test_cross_process_cache_publish_is_atomic(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    stub(monkeypatch, report(project, ["main.py"]))
    graph.analyze(str(project))
    cache_path = next(graph.CACHE_DIR.glob("*.json"))
    original = json.loads(cache_path.read_text())
    context = multiprocessing.get_context("fork")

    def publish(index):
        for revision in range(6):
            value = copy.deepcopy(original)
            value["graph"]["analysis"]["publisher"] = (
                f"{index}:{revision}:" + "x" * 20000
            )
            graph._save(project, ".", value)

    workers = [context.Process(target=publish, args=(index,)) for index in range(2)]
    for worker in workers:
        worker.start()
    while any(worker.is_alive() for worker in workers):
        try:
            current = graph.inspect(str(project))
        except graph.SourceGraphError as error:
            # Concurrent publication may prevent one stable named snapshot;
            # it must be explicit and retryable, never fake missing analysis.
            assert error.http_status == 409
            assert str(error) == "Graph cache changed during inspection; retry."
        else:
            assert current["status"] == "ready"
            assert current["repo_scope"] == str(project)
    for worker in workers:
        worker.join(timeout=5)
        assert worker.exitcode == 0
    current = graph.inspect(str(project))
    assert current["status"] == "ready" and current["repo_scope"] == str(project)
    assert current["analysis"]["publisher"].startswith(("0:", "1:"))
    assert not list(graph.CACHE_DIR.glob("*.tmp"))


def test_invalid_report_range_is_refused(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    value = report(project, ["main.py"])
    value["nodes"][0]["end_line"] = 1000
    stub(monkeypatch, value)
    with pytest.raises(graph.SourceGraphError, match="range"):
        graph.analyze(str(project))


def test_missing_node_and_cli_timeout_are_explicit(project, tmp_path, monkeypatch):
    monkeypatch.setattr(graph.shutil, "which", lambda _: None)
    with pytest.raises(graph.SourceGraphError) as error:
        graph._run_cli(project, ".")
    assert error.value.http_status == 503
    helper = tmp_path / "helper.py"
    helper.write_text("import time\ntime.sleep(10)\n")
    monkeypatch.setattr(graph.shutil, "which", lambda _: sys.executable)
    monkeypatch.setattr(graph, "GRAPH_CLI", helper)
    monkeypatch.setattr(graph, "ANALYSIS_TIMEOUT", 0.05)
    with pytest.raises(graph.SourceGraphError) as error:
        graph._run_cli(project, ".")
    assert error.value.http_status == 504


def test_cli_output_limit_and_malformed_json(project, tmp_path, monkeypatch):
    helper = tmp_path / "helper.py"
    monkeypatch.setattr(graph.shutil, "which", lambda _: sys.executable)
    monkeypatch.setattr(graph, "GRAPH_CLI", helper)
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", 128)
    helper.write_text("print('a'*1000)\n")
    with pytest.raises(graph.SourceGraphError, match="output limit"):
        graph._run_cli(project, ".")
    helper.write_text("print('invalid json')\n")
    with pytest.raises(graph.SourceGraphError, match="invalid graph"):
        graph._run_cli(project, ".")


def test_foreign_cache_cannot_be_served(project, monkeypatch):
    write(project, "main.py", "value = 1\n")
    stub(monkeypatch, report(project, ["main.py"]))
    graph.analyze(str(project))
    cache = next(graph.CACHE_DIR.glob("*.json"))
    value = json.loads(cache.read_text())
    value["graph"]["repo_scope"] = "/foreign/project"
    cache.write_text(json.dumps(value))
    assert graph.inspect(str(project))["status"] == "not_analyzed"


@pytest.mark.skipif(
    not graph.GRAPH_CLI.exists() or not graph.shutil.which("node"),
    reason="Bundled CLI or Node is unavailable",
)
def test_real_cli_python_calls_js_fetch_and_query_template(project, monkeypatch):
    write(
        project,
        "api.py",
        "class API:\n    def do_GET(self):\n"
        "        return self.dispatch('/api/real')\n"
        "    def dispatch(self, path):\n"
        "        routes = {'/api/real': (self.handle, ())}\n"
        "        handler, args = routes.get(path)\n"
        "        return handler(*args)\n"
        "    def handle(self):\n        return helper()\n"
        "\ndef helper():\n    return 1\n",
    )
    write(
        project,
        "client.js",
        "function refresh(value) { return fetch(`/api/real?q=${value}`); }\n",
    )
    result = graph.analyze(str(project))
    assert result["analysis"]["runtime_verified"] is False
    assert any(edge["kind"] == "calls" for edge in result["edges"])
    assert any(edge["kind"] == "http" for edge in result["edges"])
    assert graph.inspect(str(project))["freshness"] == "current"


def test_application_root_recognizes_runtime_releases_bundle(tmp_path):
    release_dir = tmp_path / "runtime" / "releases" / "anisguard-v2.2.4-20261127"
    release_dir.mkdir(parents=True)
    (release_dir / "CONTEXT_RUNTIME.json").write_text(
        '{"schema":1}\n', encoding="utf-8"
    )
    assert graph._application_root(release_dir) == tmp_path


@pytest.mark.skipif(
    not graph.GRAPH_CLI.exists() or not graph.shutil.which("node"),
    reason="Bundled CLI or Node is unavailable",
)
def test_real_cli_accepts_shell_scripts_in_source_manifest(project):
    write(project, "launch.sh", "#!/usr/bin/env bash\necho ok\n")
    write(project, "app.ts", "export function boot() { return 1; }\n")
    result = graph.analyze(str(project))
    paths = {entry["path"] for entry in result["source_manifest"]}
    assert "launch.sh" in paths
    assert "app.ts" in paths
    assert graph.inspect(str(project))["freshness"] == "current"


def test_anisguard_area_routes_windows_scripts_and_makefile():
    assert graph._anisguard_area("Setup-AnisGuard.ps1")[:2] == (
        "installation-recovery",
        "Installation / recovery",
    )
    assert graph._anisguard_area("START_HERE_WINDOWS.bat")[:2] == (
        "installation-recovery",
        "Installation / recovery",
    )
    assert graph._anisguard_area("Makefile")[:2] == (
        "scripts-tooling",
        "Scripts & Verification",
    )


def test_large_cpp_include_source_byte_limit_is_scoped_to_ast_limited_cpp():
    cpp_entry = {
        "status": "byte-limit",
        "ast_limited": True,
        "language": "cpp",
        "bytes": graph.MAX_SOURCE_BYTES + 1024,
    }
    py_entry = {
        "status": "byte-limit",
        "ast_limited": True,
        "language": "python",
        "bytes": graph.MAX_SOURCE_BYTES + 1024,
    }
    oversized_cpp = {
        "status": "byte-limit",
        "ast_limited": True,
        "language": "cpp",
        "bytes": graph.MAX_LARGE_CPP_INCLUDE_BYTES + 1,
    }
    assert graph._source_byte_limit(cpp_entry) == graph.MAX_LARGE_CPP_INCLUDE_BYTES
    assert graph._source_byte_limit(py_entry) == graph.MAX_SOURCE_BYTES
    assert graph._source_byte_limit(oversized_cpp) == graph.MAX_SOURCE_BYTES
