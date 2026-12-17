"""Bound native freshness work without relying on machine-specific timing."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux syscall accounting")
def test_overlapping_chunks_validate_each_source_policy_once(tmp_path):
    compiler, tracer = shutil.which("g++"), shutil.which("strace")
    if not compiler or not tracer:
        pytest.skip("g++ and strace are required for filesystem work accounting")
    driver = tmp_path / "freshness.cpp"
    driver.write_text(
        "#define GEM_CORE_TEST\n"
        f'#include "{ROOT / "gem-core.cpp"}"\n'
        "int main(int argc, char** argv) {\n"
        " const fs::path root = argv[1];\n"
        ' fs::create_directories(root / "src");\n'
        ' const auto source = root / "src/owner.py";\n'
        ' { std::ofstream f(source); f << "owner_marker = True\\n"; }\n'
        " std::string content, metadata;\n"
        " if (!captureIndexedSource(source, content, metadata)) return 2;\n"
        " IndexData index; index.sourceManifestComplete = true;\n"
        " index.sources[source.string()] = {metadata, sha256Hex(content)};\n"
        ' index.chunks.assign(4000, Chunk{source.string(), 1, content, {"owner"}});\n'
        ' const auto saved = root / "snapshot.bin";\n'
        ' { std::ofstream f(saved); f << "fixture"; }\n'
        " if (indexNeedsRefresh(root, saved, &index)) return 3;\n"
        ' index.chunks.back().filePath = (root / "missing.py").string();\n'
        " if (!indexNeedsRefresh(root, saved, &index)) return 4;\n"
        " return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    binary = tmp_path / "freshness"
    built = subprocess.run(
        [compiler, "-std=c++17", "-O1", str(driver), "-o", str(binary)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert built.returncode == 0, built.stderr
    summary = tmp_path / "syscalls.txt"
    env = dict(os.environ)
    for key in ("ANISGUARD_STATE_ROOT", "ANISGUARD_HELA_STATE_PATH"):
        env.pop(key, None)
    result = subprocess.run(
        [
            tracer,
            "-c",
            "-e",
            "trace=%file",
            "-o",
            str(summary),
            str(binary),
            str(tmp_path / "repo"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    if result.returncode and "Operation not permitted" in result.stderr:
        pytest.skip("ptrace is unavailable in this environment")
    assert result.returncode == 0, result.stderr
    report = summary.read_text()
    total = next(line for line in report.splitlines() if line.endswith(" total"))
    calls = int(re.split(r"\s+", total.strip())[3])
    # Two traversals over one source, including refusal of a forged last chunk,
    # must stay independent of its thousands of overlapping evidence chunks.
    assert calls < 2000, report
