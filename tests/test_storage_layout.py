"""One source checkout can serve process-owned, non-overlapping state namespaces."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_python(repo, state, program):
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT),
        PYTHONDONTWRITEBYTECODE="1",
        ANISGUARD_REPO_ROOT=str(repo),
    )
    env.pop("ANISGUARD_STATE_ROOT", None)
    if state is not None:
        env["ANISGUARD_STATE_ROOT"] = str(state)
    result = subprocess.run(
        [sys.executable, "-c", program, str(repo)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("replace", [False, True])
def test_controller_turn_reuses_layout_but_rechecks_the_state_boundary(
    tmp_path, replace
):
    repo = tmp_path / "workspace"
    repo.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    output = run_python(
        repo,
        state,
        """
from pathlib import Path
import sys
from context_controller_contract import (
    candidate_evidence_path, evidence_read_scope, relative_evidence_path,
)
from anisguard.core.storage_layout import StorageLayoutError
source = Path(sys.argv[1])
state = source.parent / "state"
(state / "memory").mkdir()
memory = state / "memory" / "core_memory.md"
memory.write_text("reviewed memory")
(source / "controller.py").touch()
try:
    with evidence_read_scope(source):
        assert candidate_evidence_path(source, "controller.py") == source / "controller.py"
        assert relative_evidence_path(source, str(memory)) == ".agents/memory/core_memory.md"
        state.rename(state.with_name("held"))
        if REPLACE:
            state.mkdir()
except StorageLayoutError as exc:
    assert "identity changed" in str(exc)
else:
    raise AssertionError("Controller returned after the state directory was replaced")
print("guarded")
""".replace("REPLACE", str(replace)),
    )
    assert output.strip() == "guarded"


def test_default_layout_preserves_repository_identity_and_paths(tmp_path):
    output = json.loads(
        run_python(
            tmp_path,
            None,
            """
import json, sys
from anisguard.core.storage_layout import storage_layout
s = storage_layout(sys.argv[1])
print(json.dumps(s.metadata()))
""",
        )
    )
    assert output["repo_scope"] == str(tmp_path)
    assert output["state_root"] == str(tmp_path / ".agents")
    assert output["memory_root"] == str(tmp_path / ".agents/memory")
    assert not (tmp_path / ".agents").exists()


def test_same_source_separate_process_namespaces_isolate_real_consumers(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    source = repo / "engine.py"
    source.write_text("SOURCE_IDENTITY = 'real-source'\n")
    developer = repo / ".agents/working"
    developer.mkdir(parents=True)
    (developer / "task-focus-v1.json").write_text("DEVELOPER_ONLY_INVALID_RECORD")
    program = """
import hashlib, json, os, sys
from pathlib import Path
from anisguard.core.storage_layout import storage_layout
from anisguard.controller.context_controller_learning import ControllerLearning
from anisguard.controller.context_controller_config import ConfigurationScopes
import working_set, conversation_insights; from anisguard.core import developer_profile, task_focus, live_settings, repository_library, repository_library_controls
repo = Path(sys.argv[1])
s = storage_layout(repo)
learning = ControllerLearning(repo)
captured = learning.capture({'request': {'schema_version':1, 'repo_scope':str(repo), 'request_id':'isolation-fixture', 'text':'Inspect during implementation', 'project_purpose':'Authored isolation fixture', 'observations':[], 'constraints':[]}, 'effective_configuration_ack': {}, 'candidates':[]}, 'fixture-handle', 'fixture-client')
assert captured['captured']
for name in ('episodes/probe.json', 'review/probe.json', 'models/probe.json'):
    learning._write(name, {'marker': s.state_root.name})
assert learning._read('models/probe.json')['repo_scope'] == str(repo)
controls = ConfigurationScopes(repo)
preview = controls.preview_repository({'max_bytes': 12000})
applied = controls.apply_repository(preview, preview['preview_id'])
controls.rollback_repository(applied['receipt_id'], applied['post_sha256'])
developer_profile.create_profile(repo, s.state_root.name, 'Namespace owner')
assert task_focus.get_focus_state(repo)['repo_scope'] == str(repo)
with task_focus._directory(repo, '.agents/working', create=True) as fd:
    os.close(os.open('focus-probe', os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=fd))
paths = working_set._paths(repo, working_set.load_working_set_contract())
assert paths['target'].parent == s.state_root / 'working'
assert working_set._checkpoint_directory(repo).is_relative_to(s.state_root)
assert not working_set.checkpoint_record_matches(repo, {'repo_scope': str(repo), 'kind':'discovery', 'summary':'Namespace probe', 'evidence':'Authored fixture', 'confidence':'verified'})
assert live_settings.capture(repo).repo_scope == str(repo)
live = live_settings.preview(repo, {'response_detail':'detailed'})
receipt = live_settings.apply(repo, live, live['preview_id'])
assert Path(receipt['receipt_dir']).is_relative_to(s.state_root)
reverse = live_settings.preview_reverse(repo, receipt['receipt_id'])
assert reverse['success']
assert repository_library_controls._repo_config_path(repo).is_relative_to(s.state_root)
assert repository_library_controls.app_config_path().is_relative_to(s.state_root)
with repository_library._library_directory(repo, create=True):
    pass
(s.state_root / 'memory').mkdir(exist_ok=True)
(s.state_root / 'memory/core_memory.md').write_text('selected_semantic_marker')
source = conversation_insights._read_semantic_source(repo, '.agents/memory/core_memory.md', 4096)
assert source and source[2] == 'selected_semantic_marker'
from context_controller_contract import ControllerError, candidate_evidence_path
from anisguard.core.storage_layout import memory_reference, StorageLayoutError
assert candidate_evidence_path(repo, os.path.relpath(source[0], repo)) == source[0]
try:
    candidate_evidence_path(repo, '../arbitrary-outside.md')
except ControllerError:
    pass
else:
    raise AssertionError('arbitrary external candidate accepted')
developer_path = repo / '.agents/working/task-focus-v1.json'
assert not working_set._controller_source_matches(repo, str(developer_path), hashlib.sha256(developer_path.read_bytes()).hexdigest())

assert conversation_insights._paths(repo, conversation_insights.load_conversation_insight_policy())['candidates'].is_relative_to(s.state_root)

assert developer_profile.profile_learning_dir(repo, s.state_root.name).is_relative_to(s.state_root)
print(json.dumps(s.metadata()))
"""
    roots = [tmp_path / "product", tmp_path / "codex"]
    for state in roots:
        result = json.loads(run_python(repo, state, program))
        assert result["repo_scope"] == str(repo)
        assert result["state_root"] == str(state)
        assert (state / "working/developer-profiles-v1.json").is_file()
        assert (state / "experimental-controller/controls/current.json").is_file()
        model = json.loads(
            (state / "experimental-controller/learning/models/probe.json").read_text()
        )
        assert model["marker"] == state.name
    assert (
        developer / "task-focus-v1.json"
    ).read_text() == "DEVELOPER_ONLY_INVALID_RECORD"
    assert source.read_text() == "SOURCE_IDENTITY = 'real-source'\n"


@pytest.mark.parametrize("kind", ["relative", "symlink", "parent_symlink", "traversal"])
def test_refuses_unsafe_explicit_state_roots(tmp_path, kind):
    repo = tmp_path / "source"
    repo.mkdir()
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)
    state = {
        "relative": Path("relative"),
        "symlink": linked,
        "parent_symlink": linked / "child",
        "traversal": tmp_path / "real" / ".." / "other",
    }[kind]
    with pytest.raises(AssertionError) as failure:
        run_python(
            repo,
            state,
            "from anisguard.core.storage_layout import storage_layout; import sys; storage_layout(sys.argv[1])",
        )
    assert "state root" in str(failure.value).lower()


def test_configuration_is_process_bound_and_no_request_argument(tmp_path):
    state = tmp_path / "state"
    result = run_python(
        tmp_path,
        state,
        """
import os, sys
from anisguard.core.storage_layout import storage_layout
s = storage_layout(sys.argv[1])
os.environ['ANISGUARD_STATE_ROOT'] = '/tmp/untrusted-request-override'
assert storage_layout(sys.argv[1]).state_root == s.state_root
try:
    storage_layout(sys.argv[1], state_root='/tmp/request')
except TypeError:
    print('refused')
else:
    raise AssertionError('request override accepted')
""",
    )
    assert result.strip() == "refused"


def test_replaced_state_directory_identity_is_refused(tmp_path):
    result = run_python(
        tmp_path,
        tmp_path / "state",
        """
import sys
from anisguard.core.storage_layout import storage_layout, StorageLayoutError
layout = storage_layout(sys.argv[1])
layout.state_root.mkdir()
layout.check()
layout.state_root.rename(layout.state_root.with_name('old-state'))
layout.state_root.mkdir()
try:
    layout.check()
except StorageLayoutError as error:
    assert 'identity changed' in str(error)
    print('refused')
else:
    raise AssertionError('replaced state root accepted')
""",
    )
    assert result.strip() == "refused"


@pytest.mark.parametrize("mode", ["state_leaf", "traversal"])
def test_frontier_provenance_keeps_real_repository_and_refuses_developer_aliases(
    tmp_path, mode
):
    repo = tmp_path / "source"
    repo.mkdir()
    result = run_python(
        repo,
        tmp_path / "product",
        "MODE = "
        + repr(mode)
        + "\n"
        + r"""
import hashlib, sys
from pathlib import Path
import working_set
from anisguard.core.storage_layout import state_path
repo = Path(sys.argv[1])
if MODE == 'state_leaf':
    target = state_path(repo, '.agents/working/working-set-v1.json')
    target.parent.mkdir(parents=True)
    target.write_text('authored_frontier_fixture')
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    assert working_set._controller_orientation_matches(repo, str(target), digest)
    assert working_set._controller_orientation_matches(repo, '.agents/working/working-set-v1.json', digest)
    target.write_text('changed_authored_frontier_fixture')
    assert not working_set._controller_orientation_matches(repo, str(target), digest)
else:
    target = repo / '.agents/working/working-set-v1.json'
    target.parent.mkdir(parents=True)
    target.write_text('developer_private_frontier_fixture')
    (repo / 'docs').mkdir()
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    assert not working_set._controller_source_matches(repo, str(repo / 'docs/../.agents/working/working-set-v1.json'), digest)
print('verified')
""",
    )
    assert result.strip() == "verified"


def test_selected_memory_candidate_matches_its_actual_observation_reference(tmp_path):
    result = run_python(
        tmp_path,
        tmp_path / "product",
        r"""
import os, sys
from pathlib import Path
from anisguard.core.storage_layout import state_path
from anisguard.controller.context_controller import _matches_observation
from context_controller_contract import observation_refs
repo = Path(sys.argv[1])
memory = state_path(repo, '.agents/memory/core_memory.md')
memory.parent.mkdir(parents=True)
memory.write_text('Authored selected-memory fixture')
actual = os.path.relpath(memory, repo)
candidate = {'path':actual, 'line_start':1, 'line_end':3}
for reference in (actual, str(memory)):
    observation = {'evidence_refs':[{'path':reference, 'line_start':2, 'line_end':2}]}
    assert observation_refs(observation, repo) == [actual]
    assert _matches_observation(candidate, observation, repo)
print('verified')
""",
    )
    assert result.strip() == "verified"
