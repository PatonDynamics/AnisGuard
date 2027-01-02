# AnisGuard Canonical Build, Verification & Release Makefile
.PHONY: build build-windows test test-core test-source-lens pulse spot-check budget schema-check preflight verify-windows

CXX ?= g++
WIN_CXX ?= x86_64-w64-mingw32-g++
CXXFLAGS := -std=c++17 -O2 -Wall -Wextra -pthread
PYTHON ?= python3

CORE_HEADERS := anisguard_contract.hpp src/core/dense_semantic_clustering.hpp src/core/experimental_controller_dynamics.hpp src/core/index_exclusions.hpp src/core/bitemporal.hpp src/core/hybrid_rrf.hpp src/core/query_focus.hpp src/core/fuzzy_fallback.hpp src/core/flyhash_experiment.hpp src/core/graph_pagerank.hpp src/core/continuous_ranker.hpp src/core/bundle_optimizer.hpp src/core/mmap_index.hpp src/core/static_embeddings.hpp src/core/compiled_tier_circuit.hpp src/core/mcp_tool_catalog.hpp

build: gem-core

gem-core: gem-core.cpp $(CORE_HEADERS)
	nice -n 10 $(CXX) $(CXXFLAGS) gem-core.cpp -o gem-core

build-windows: gem-core.exe

gem-core.exe: gem-core.cpp $(CORE_HEADERS)
	nice -n 10 $(WIN_CXX) $(CXXFLAGS) -static gem-core.cpp -o gem-core.exe

test-core:
	bash scripts/linux/test-core.sh

test-source-lens:
	cd tools/source-lens && npm test

test: test-core
	$(PYTHON) -m pytest -q tests/test_v18_cognitive_router.py tests/test_longmem_eval.py tests/test_v17_final_upgrades.py tests/test_ordinary_chat_context.py tests/test_context_runtime_bundle.py tests/test_controller_meaning.py tests/test_live_pulse.py tests/test_two_machine_sync_contract.py

pulse:
	$(PYTHON) scripts/live_pulse.py

spot-check:
	$(PYTHON) scripts/spot_check_ritual.py

budget:
	$(PYTHON) scripts/audit_context_overhead.py

schema-check:
	$(PYTHON) scripts/check_mcp_schema_safety.py

preflight:
	$(PYTHON) scripts/windows_testbed_preflight.py --strict

verify-windows:
	pwsh -NoProfile -File scripts/verify_windows_bundle_pwsh.ps1
