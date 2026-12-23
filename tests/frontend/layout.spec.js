import { expect, test } from "@playwright/test";
import path from "node:path";
import { pathToFileURL } from "node:url";

const pageUrl = pathToFileURL(
  path.join(process.cwd(), "ui", "index.html"),
).href;

async function installOfflineApi(
  page,
  confirmDeactivation,
  preferredView = "advanced",
  frontierAlignment = null,
  workingTransactionsAvailable = true,
  hookScenario = null,
) {
  await page.addInitScript(
    ({
      confirmed,
      view,
      suppliedFrontierAlignment,
      suppliedWorkingTransactionsAvailable,
      suppliedHookScenario,
    }) => {
      if (view) window.localStorage.setItem("anisguard_active_view", view);
      else window.localStorage.removeItem("anisguard_active_view");
      if (view === "guided")
        window.localStorage.setItem("anisguard_guided_preview", "1");
      else window.localStorage.removeItem("anisguard_guided_preview");
      window.__removeRequests = [];
      window.__confirmMessages = [];
      window.__telemetryUrls = [];
      window.__pluginContextRequests = [];
      window.__hookRequests = [];
      window.__runtimeRequests = [];
      window.__workflowRequests = [];
      window.__codexContextRequests = [];
      window.__globalContextRequests = [];
      window.__agentLaunchRequests = [];
      window.__workingFrontierRequests = [];
      window.__conversationContextRequests = [];
      window.__localPreferenceRequests = [];
      window.__optimizerRequests = [];
      window.__undoRequests = [];
      window.__helaRequests = [];
      window.__guidedRequests = [];
      window.__readRequests = [];
      window.__copiedConversationContext = "";
      Object.defineProperty(window.navigator, "clipboard", {
        configurable: true,
        value: {
          writeText: async (content) => {
            window.__copiedConversationContext = content;
          },
        },
      });
      let workingFrontierPresent = true;
      let savedWorkflowPreference = JSON.parse(
        window.localStorage.getItem("anisguard_test_saved_workflow") ||
          JSON.stringify({
            schema_version: 1,
            depth: 50,
            profile: "balanced",
            overrides: {},
          }),
      );
      let workingFrontierState =
        suppliedFrontierAlignment?.frontier_guidance_usable
          ? "active"
          : suppliedFrontierAlignment
            ? "contradictory_stale"
            : "active";
      let workingFrontierHash = "a".repeat(64);
      let workingFrontierRequest = {
        working_set_id: "work-offline-test",
        owner: "repository owner",
        ttl_seconds: 604800,
        status: "active",
        goal: {
          summary: "Finish T305.",
          success_condition: "The review UI is verified.",
          status: "active",
        },
        questions: [],
        hypotheses: [],
        evidence_pointers: [],
        gaps: [],
        contradictions: [],
        pending_decisions: [],
        tried_approaches: [],
        next_actions: [
          { summary: "Run browser acceptance.", status: "pending" },
        ],
      };
      const workflowSettings = (values) => ({
        query_branches: values[0],
        gap_cycles: values[1],
        hypothesis_frontier: values[2],
        relationship_depth: values[3],
        memory_tier_policy: values[4],
        retrieval_mode: values[5],
        reflection_policy: values[6],
        checkpoint_interval: values[7],
        response_detail: values[8],
      });
      const workflowProfiles = [
        {
          id: "minimal",
          label: "Minimal",
          range_min: 0,
          range_max: 19,
          preset_value: 10,
          intent: "Fast, concise work.",
          recommended_evidence_percent: 10,
          settings: workflowSettings([
            1,
            0,
            1,
            0,
            "core_then_source",
            "lexical",
            "final_only",
            6,
            "brief",
          ]),
        },
        {
          id: "focused",
          label: "Focused",
          range_min: 20,
          range_max: 39,
          preset_value: 30,
          intent: "Contained engineering.",
          recommended_evidence_percent: 25,
          settings: workflowSettings([
            1,
            1,
            2,
            1,
            "core_episodic_then_source",
            "adaptive",
            "final_only",
            12,
            "concise",
          ]),
        },
        {
          id: "balanced",
          label: "Balanced",
          range_min: 40,
          range_max: 59,
          preset_value: 50,
          intent: "General development with explicit evidence.",
          recommended_evidence_percent: 50,
          settings: workflowSettings([
            3,
            2,
            4,
            2,
            "all_repository",
            "adaptive",
            "milestone",
            24,
            "standard",
          ]),
        },
        {
          id: "exploratory",
          label: "Exploratory",
          range_min: 60,
          range_max: 79,
          preset_value: 70,
          intent: "Broad investigation without premature convergence.",
          recommended_evidence_percent: 75,
          settings: workflowSettings([
            5,
            4,
            8,
            3,
            "all_repository_plus_archive",
            "associative",
            "each_gap_cycle",
            40,
            "detailed",
          ]),
        },
        {
          id: "research",
          label: "Research",
          range_min: 80,
          range_max: 100,
          preset_value: 90,
          intent: "Maximum bounded exploration.",
          recommended_evidence_percent: 100,
          settings: workflowSettings([
            8,
            6,
            12,
            4,
            "archive_with_current_validation",
            "associative",
            "each_gap_cycle",
            64,
            "expansive",
          ]),
        },
      ];
      const integerControl = (
        id,
        label,
        minimum,
        maximum,
        enforcementClass,
      ) => ({
        id,
        label,
        type: "integer",
        minimum,
        maximum,
        enforcement_class: enforcementClass,
        enforcement_status: "available",
      });
      const enumControl = (id, label, values, enforcementClass) => ({
        id,
        label,
        type: "enum",
        values,
        enforcement_class: enforcementClass,
        enforcement_status: "available",
      });
      const workflowContract = {
        schema_version: 1,
        frontend_control: "workflow-depth-slider",
        depth: { minimum: 0, maximum: 100, default_value: 50 },
        profiles: workflowProfiles,
        controls: [
          integerControl(
            "query_branches",
            "Question branches",
            1,
            16,
            "instruction_backed",
          ),
          integerControl(
            "gap_cycles",
            "Evidence-gap cycles",
            0,
            12,
            "instruction_backed",
          ),
          integerControl(
            "hypothesis_frontier",
            "Hypothesis frontier",
            1,
            24,
            "instruction_backed",
          ),
          integerControl(
            "relationship_depth",
            "Relationship depth",
            0,
            8,
            "instruction_backed",
          ),
          enumControl(
            "memory_tier_policy",
            "Repository memory policy",
            [
              "core_then_source",
              "core_episodic_then_source",
              "all_repository",
              "all_repository_plus_archive",
              "archive_with_current_validation",
            ],
            "native_and_instruction",
          ),
          enumControl(
            "retrieval_mode",
            "Retrieval mode",
            ["lexical", "adaptive", "associative"],
            "native_and_instruction",
          ),
          enumControl(
            "reflection_policy",
            "Reflection checkpoints",
            ["final_only", "milestone", "each_gap_cycle"],
            "instruction_backed",
          ),
          integerControl(
            "checkpoint_interval",
            "Checkpoint interval",
            1,
            128,
            "checkpoint_hook",
          ),
          enumControl(
            "response_detail",
            "Response detail",
            ["brief", "concise", "standard", "detailed", "expansive"],
            "instruction_backed",
          ),
        ],
        planned_controls: [
          {
            id: "working_set_capacity_ttl",
            label: "Working-set capacity and TTL",
          },
        ],
        evidence_packet: {
          independent_from_workflow_depth: true,
          outer_envelope_allowance_bytes: 512,
          profiles: [
            {
              id: "saver",
              label: "Saver",
              range_min: 0,
              range_max: 14,
              max_bytes: 4096,
              max_files: 2,
              max_candidates: 8,
              max_lines: 28,
            },
            {
              id: "balanced",
              label: "Balanced",
              range_min: 15,
              range_max: 34,
              max_bytes: 16384,
              max_files: 8,
              max_candidates: 32,
              max_lines: 64,
            },
            {
              id: "deep",
              label: "Deep",
              range_min: 35,
              range_max: 69,
              max_bytes: 49152,
              max_files: 20,
              max_candidates: 96,
              max_lines: 120,
            },
            {
              id: "forensic",
              label: "Forensic",
              range_min: 70,
              range_max: 100,
              max_bytes: 131072,
              max_files: 48,
              max_candidates: 256,
              max_lines: 200,
            },
          ],
        },
      };
      const agentLaunchContract = {
        schema_version: 1,
        default_fork_turns: "none",
        recent_turns: { minimum: 1, maximum: 8, default_value: 3 },
        host_capability_observation: {
          host: "Codex",
          tool: "spawn_agent",
          state: "observed_active_callable_tool_schema",
          supported_modes: ["none", "all"],
          scope:
            "current active host session; recheck after tooling schema changes",
          observed_on: "2026-10-20",
        },
        fork_modes: [
          { id: "none", label: "No parent turns", host_supported: true },
          {
            id: "recent",
            label: "Bounded recent turns",
            host_supported: false,
            host_support_reason:
              "Current active Codex spawn_agent schema accepts fork_turns only as none or all.",
          },
          { id: "all", label: "All parent turns", host_supported: true },
        ],
        working_frontier: {
          lifecycle: "temporary_launch_payload",
          persistence: "not_written_by_preview",
        },
        enforcement: {
          manifest_validation: "backend_enforced",
          caller_launch_behavior: "instruction_guided",
          host_spawn_interception: "unavailable",
          host_observation: "not_observed_by_http_backend",
          codex_limitation:
            "AnisGuard cannot intercept or rewrite Codex spawn_agent calls.",
        },
      };
      const globalContextContract = {
        schema_version: 1,
        default_mode: "on_demand",
        modes: [
          {
            id: "off",
            label: "Off",
            description: "Native global-context retrieval is refused.",
          },
          {
            id: "on_demand",
            label: "On demand",
            description: "A caller must make an explicit bounded query.",
          },
          {
            id: "session_bootstrap",
            label: "Session bootstrap",
            description: "begin_session returns one bounded typed packet.",
          },
        ],
      };
      window.confirm = (message) => {
        window.__confirmMessages.push(message);
        return confirmed;
      };
      window.fetch = async (input, init = {}) => {
        const url = String(input);
        const method = init.method || "GET";
        if (method === "GET") window.__readRequests.push(url);
        if (url.endsWith("/api/undo/preview")) {
          return new window.Response(
            JSON.stringify({
              success: true,
              available: true,
              state: "ready",
              message: "Ready to review one verified file change.",
              receipt_family: "backup_manager.single_file",
              receipt_id: "backup-receipt-1234",
              operation: "MODIFY",
              target_path: "/profile/Code/User/settings.json",
              target_current_hash: "b".repeat(64),
              recorded_post_hash: "b".repeat(64),
              recorded_pre_hash: "a".repeat(64),
              restore_source_path:
                "/profile/.anisguard/backups/settings.json.bak",
              restore_source_hash: "a".repeat(64),
              preview_id: "c".repeat(64),
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.endsWith("/api/undo")) {
          const body = JSON.parse(init.body || "{}");
          window.__undoRequests.push({ url, body });
          return new window.Response(
            JSON.stringify({
              success: true,
              receipt_id: body.receipt_id,
              log: "SUCCESS: Reversed MODIFY on /profile/Code/User/settings.json; recovery copies preserved.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/scan")) {
          const mixedRepos = [
            { name: "already", path: "/projects/already" },
            { name: "clean", path: "/projects/clean" },
            { name: "other", path: "/projects/other" },
          ];
          return new window.Response(
            JSON.stringify({
              repos: suppliedHookScenario
                ? mixedRepos.map((repo) => ({
                    ...repo,
                    copilotignore_present: false,
                    aiexclude_present: false,
                    shield_exclusion_files_present: false,
                    shield_managed_markers_present: false,
                    firewall_managed_markers_present: false,
                    reason: "manifest",
                  }))
                : [
                    {
                      name: "demo-workspace",
                      path: "/projects/demo-workspace",
                      copilotignore_present: true,
                      aiexclude_present: true,
                      shield_exclusion_files_present: true,
                      shield_managed_markers_present: true,
                      firewall_managed_markers_present: true,
                      reason: "git",
                    },
                  ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/identity")) {
          return new window.Response(
            JSON.stringify({
              product: "anisguard",
              runtime_root: "/projects/anisguard",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/status")) {
          return new window.Response(
            JSON.stringify({
              host_system: "linux",
              backend_capabilities: {
                schema_version: 1,
                backend: "powershell_fallback",
                target_platform: "windows",
                execution_platform: "linux",
                report_scope:
                  "route presence and known runtime limits; not client loading or behavior acceptance",
                features: [
                  {
                    id: "conversation_sampling",
                    endpoint: "/api/conversation-context/sample",
                    state: "unavailable_on_powershell_fallback",
                    detail:
                      "The PowerShell fallback has no conversation sampling route.",
                  },
                  {
                    id: "project_map",
                    endpoint: "/api/project-map",
                    state: "unavailable_on_powershell_fallback",
                    detail:
                      "Bounded project traversal returns HTTP 501 on this fallback.",
                  },
                  {
                    id: "live_retrieval_transactions",
                    endpoint: "/api/live-settings",
                    state: "partial_requires_python_helper",
                    detail:
                      "Transaction operations call a Python helper; this is not zero-Python parity.",
                  },
                ],
              },
              repos: [],
              vscode_optimized: null,
              vscode_policy_status: "not_verified",
              vscode_copilot_disabled: false,
              plugin_manager_available: false,
              antigravity_hook_guard_available: true,
              antigravity_hook_client_loaded:
                "not_tested_requires_fresh_client",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/context-health")) {
          window.__guidedRequests.push({ url, method: init.method || "GET" });
          return new window.Response(
            JSON.stringify({
              success: true,
              schema_version: 1,
              generated_at: "2026-09-09T01:00:00Z",
              read_only: true,
              background_monitor: false,
              workspace: {
                requested_path: "/projects/demo-workspace",
                canonical_path: "/projects/demo-workspace",
                selection_source: "guided_workspace_input",
                scan_truncation: "not_applicable_exact_repository",
                foreign_scope_refusal:
                  "not_tested_requires_native_protocol_probe",
              },
              client_evidence: {
                evidence_ladder: [
                  "configured",
                  "process_observed",
                  "protocol_responsive",
                  "client_loaded",
                  "build_package_provenance",
                  "behavior_accepted",
                ],
                clients: [
                  {
                    id: "antigravity",
                    label: "Antigravity",
                    advertised: true,
                    version: { state: "observed", current_version: "2.12.0" },
                    configured: { state: "verified_exact_scope" },
                    process_observed: { state: "observed", processes: [] },
                    protocol_responsive: { state: "not_tested" },
                    client_loaded: {
                      state: "not_tested_requires_fresh_client",
                    },
                    behavior_accepted: { state: "not_tested" },
                  },
                ],
                build_package_provenance: {
                  expected: {
                    build_provenance:
                      "generated_from_capability_ledger@2026-09-07.t606.4",
                  },
                  package_verified: false,
                  package_state:
                    "not_tested_no_package_built_by_read_only_probe",
                },
                restart_persistence: "not_tested",
                launch_options: [
                  {
                    id: "antigravity",
                    label: "Antigravity",
                    version: "2.12.0",
                  },
                  { id: "terminal", label: "Terminal", version: null },
                ],
              },
              continuity: {
                state: "sources_available",
                source_count: 24,
                source_count_by_client: { codex: 20, antigravity: 4 },
                newest_by_client: {
                  codex: "2026-09-09T00:20:00Z",
                  antigravity: "2026-09-08T22:00:00Z",
                },
                truncated: false,
                source_content_read: false,
                selected_section_count: null,
                packet_bytes: null,
                sample_state: "not_sampled_in_health_refresh",
              },
              memory: {
                repository_tiers_observed: 3,
                shared_global_tiers_observed: 3,
                expected_tiers_each: 3,
              },
              auxiliary: {
                working_frontier: { state: "active", recovery_required: false },
              },
              retrieval_controls: {
                workflow: { depth: 50, profile: "balanced" },
                evidence_allowance: { percent: 20 },
              },
              context_accounting: {
                provider_reported_usage: {
                  state: "observed_codex_session_log",
                  value: {
                    cumulative_input_tokens: 1200000,
                    cached_input_share: 0.75,
                  },
                },
                client_context_pressure: {
                  state: "observed_codex_session_log",
                  value: {
                    active_total_tokens: 64000,
                    model_context_window: 256000,
                    active_window_share: 0.25,
                  },
                },
                client_compaction: {
                  state: "observed_codex_session_log",
                  value: { compaction_events: 2 },
                },
              },
              attention: [
                {
                  id: "package_evidence_not_tested",
                  severity: "informational",
                  message: "This refresh did not verify a package.",
                },
              ],
              claim_boundary:
                "Configured, process-observed, protocol-responsive, client-loaded, package, behavior, and restart evidence remain separate.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/client-capabilities")) {
          return new window.Response(
            JSON.stringify({ read_only: true, clients: [] }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.startsWith("/api/project-flow?")) {
          const params = new window.URL(url, window.location.href).searchParams;
          return new window.Response(
            JSON.stringify({
              repo_scope: params.get("dir"),
              selection: params.get("selection"),
              status: "not_analyzed",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (
          url.includes("/api/work-tree") ||
          url.includes("/api/project-map")
        ) {
          window.__guidedRequests.push({ url, method: init.method || "GET" });
          return new window.Response(
            JSON.stringify({
              success: true,
              schema_version: 1,
              state: "complete",
              repo_scope: "/projects/demo-workspace",
              generated_at: "2026-09-09T01:01:00Z",
              read_only: true,
              file_contents_read: false,
              truncated: false,
              truncation_reason: null,
              scanned_entries: 5,
              maximum_entries: 1500,
              maximum_depth: 8,
              maximum_elapsed_ms: 1200,
              maximum_line_probe_bytes: 1048576,
              source_graph_state: "link_counts_deferred",
              elapsed_ms: 3.25,
              entries: [
                {
                  id: ".",
                  path: ".",
                  name: "demo-workspace",
                  parent: null,
                  depth: 0,
                  kind: "directory",
                  git_state: "repository_root",
                  scan_state: "observed",
                  anisguard_surface: null,
                },
                {
                  id: "src",
                  path: "src",
                  name: "src",
                  parent: ".",
                  depth: 1,
                  kind: "directory",
                  git_state: "tracked_change",
                  scan_state: "observed",
                  anisguard_surface: null,
                },
                {
                  id: "src/app.js",
                  path: "src/app.js",
                  name: "app.js",
                  parent: "src",
                  depth: 2,
                  kind: "file",
                  git_state: "tracked_change",
                  scan_state: "observed",
                  anisguard_surface: null,
                },
                {
                  id: "src/<unsafe>.js",
                  path: "src/<unsafe>.js",
                  name: "<unsafe>.js",
                  parent: "src",
                  depth: 2,
                  kind: "file",
                  git_state: "untracked",
                  scan_state: "observed",
                  anisguard_surface: null,
                },
                {
                  id: "AGENTS.md",
                  path: "AGENTS.md",
                  name: "AGENTS.md",
                  parent: ".",
                  depth: 1,
                  kind: "file",
                  git_state: "tracked_change",
                  scan_state: "observed",
                  anisguard_surface: "repository_instructions",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/client-launch/preview")) {
          const body = JSON.parse(init.body || "{}");
          window.__guidedRequests.push({
            url: "/api/client-launch/preview",
            method: init.method,
            body,
          });
          return new window.Response(
            JSON.stringify({
              success: true,
              available: true,
              preview_id: "client-launch-offline-test",
              client_id: body.client_id,
              client_label: "Antigravity",
              repo_scope: body.repo_scope,
              working_directory: body.repo_scope,
              platform: "linux",
              adapter: "direct_workspace_argument",
              argv: ["/opt/antigravity/bin/antigravity", body.repo_scope],
              display_command: `/opt/antigravity/bin/antigravity '${body.repo_scope}'`,
              resolved_executables: [
                {
                  path: "/opt/antigravity/bin/antigravity",
                  size: 1234,
                },
              ],
              environment_additions: [],
              environment_removals: ["ELECTRON_RUN_AS_NODE"],
              process_observation_seconds: 1,
              configuration: { state: "verified_exact_scope" },
              version: { state: "observed", current_version: "2.12.0" },
              evidence_ladder: {
                configured: { state: "verified_exact_scope" },
                process_observed: { state: "observed" },
                protocol_responsive: { state: "not_tested" },
                client_loaded: {
                  state: "not_tested_requires_fresh_client",
                },
                behavior_accepted: { state: "not_tested" },
                restart_persistent: { state: "not_tested" },
              },
              build_package_provenance: { package_verified: false },
              shell: false,
              confirmation_required: true,
              mutation_performed: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/client-launch/launch")) {
          const body = JSON.parse(init.body || "{}");
          window.__guidedRequests.push({
            url: "/api/client-launch/launch",
            method: init.method,
            body,
          });
          return new window.Response(
            JSON.stringify({
              success: true,
              preview_id: body.preview_id,
              launch_requested: true,
              process_observed: true,
              evidence_ladder: {
                process_observed: "observed_running",
                protocol_responsive: "not_tested",
                client_loaded: "not_tested_requires_fresh_client",
                behavior_accepted: "not_tested",
                restart_persistent: "not_tested",
              },
              message:
                "Client opened; verifying the AnisGuard connection is still required.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/hela-status")) {
          window.__helaRequests.push(url);
          const requestedHelaDir =
            new window.URL(url, window.location.href).searchParams.get("dir") ||
            "/projects/demo-workspace";
          return new window.Response(
            JSON.stringify({
              success: true,
              repo_scope: requestedHelaDir,
              state: "inspected",
              read_only: true,
              process_mode: "learn",
              native: {
                server: { name: "anisguard-memory", version: "1.10.0" },
                identity: { build_provenance: "generated@day5.1" },
                protocol_responsive: true,
                client_loaded: false,
              },
              retrieval_paths: {
                direct: { label: "direct-bm25", available: true },
                associated: {
                  label: "associative",
                  available: true,
                  learning: true,
                },
              },
              memory: {
                active_episodes: 7,
                max_active_episodes: 12,
                episodic_bytes: 8438,
                max_episodic_bytes: 24576,
                association_memory: { nodes: 3, edges: 2, retrievals: 7 },
              },
              lifecycle: {
                active_nodes: 2,
                retired_nodes: 1,
                hub_candidate_count: 1,
                lifecycle_activity: {
                  retirements: 1,
                  reactivations: 2,
                  reversals: 1,
                },
              },
              consolidation: {
                pending_review: 1,
                approved: 2,
                rejected: 0,
                reversed: 1,
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/get-config")) {
          return new window.Response(JSON.stringify({ config: {} }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("/api/codex-context-contract")) {
          return new window.Response(
            JSON.stringify({
              schema_version: 1,
              status: "documented_optional_experiment",
              supported_client: "codex",
              unsupported_clients: ["antigravity"],
              preference: {
                schema_version: 1,
                mode: "host_default",
                token_limit: null,
                scope: "total",
              },
              config_snippet: "",
              preference_saved: false,
              repository_applied: false,
              process_observed: "not_tested",
              client_loaded: "not_tested",
              behavior_accepted: "not_tested",
              restart_required_after_application: true,
              preset_thresholds: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/workflow-contract")) {
          const response = new window.Response(
            JSON.stringify({
              contract: workflowContract,
              preference: savedWorkflowPreference,
              evidence_states: {
                configured_preference: "saved",
                repository_config: { state: "missing" },
                managed_instruction: { state: "missing_managed_block" },
                checkpoint_hook: {
                  state: "missing_managed_hook",
                  receipt_bound: false,
                },
                process_observed: "not_observed_by_http_backend",
                protocol_verified: "not_tested",
                client_loaded: "not_tested_requires_fresh_client",
                behavior_accepted: "not_tested",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
          if (window.__holdInitialProjectReads && !window.__releaseWorkflowRead)
            return new Promise((resolve) => {
              window.__releaseWorkflowRead = () => resolve(response);
            });
          return response;
        }
        if (url.includes("/api/agent-launch/contract")) {
          return new window.Response(
            JSON.stringify({
              contract: agentLaunchContract,
              scope: {
                state: "canonical_repository_resolved",
                repo_scope: "/projects/demo-workspace",
              },
              managed_instruction: { state: "missing_managed_block" },
              enforcement_states: {
                manifest_validation: {
                  class: "backend_enforced",
                  state: "available",
                },
                caller_launch_behavior: {
                  class: "instruction_guided",
                  state: "available",
                },
                host_spawn_interception: {
                  class: "host_enforced",
                  state: "unavailable",
                  reason: agentLaunchContract.enforcement.codex_limitation,
                },
                host_observation: "not_observed_by_http_backend",
                client_loaded: "not_tested_requires_fresh_client",
                behavior_accepted: "not_tested",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/global-context/contract")) {
          return new window.Response(
            JSON.stringify({
              contract: globalContextContract,
              preference: { schema_version: 1, mode: "on_demand" },
              effective: {
                schema_version: 1,
                mode: "on_demand",
                label: "On demand",
                description: "A caller must make an explicit bounded query.",
              },
              evidence_states: {
                configured_preference: "saved",
                repository_config: { state: "matches_saved_preference" },
                managed_instruction: { state: "current_generated_block" },
                native_backend: "not_observed_by_http_backend",
                protocol_verified: "not_tested",
                host_invocation: "instruction_guided_unverified",
                client_loaded: "not_tested_requires_fresh_client",
                behavior_accepted: "not_tested",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/working-set/contract")) {
          const inspection = workingFrontierPresent
            ? {
                success: true,
                state: workingFrontierState,
                repo_scope: "/projects/demo-workspace",
                target:
                  "/projects/demo-workspace/.agents/working/working-set-v1.json",
                state_hash: workingFrontierHash,
                is_memory_tier: false,
                recovery_required: false,
                canonical_alignment: suppliedFrontierAlignment,
                editable_request: workingFrontierRequest,
                working_set: {
                  ...workingFrontierRequest,
                  repo_scope: "/projects/demo-workspace",
                  lifecycle: "auxiliary_working_set",
                  is_memory_tier: false,
                  item_count: workingFrontierRequest.next_actions.length,
                },
              }
            : {
                success: true,
                state: "absent",
                repo_scope: "/projects/demo-workspace",
                target:
                  "/projects/demo-workspace/.agents/working/working-set-v1.json",
                is_memory_tier: false,
                recovery_required: false,
              };
          return new window.Response(
            JSON.stringify({
              contract: {
                schema_version: 1,
                is_memory_tier: false,
                transactions: {
                  clear_confirmation: "CLEAR AUXILIARY WORKING SET",
                },
                promotion: {
                  checkpoint_proposal: {
                    kind_values: [
                      "decision",
                      "fix",
                      "handoff",
                      "blocker",
                      "discovery",
                    ],
                    confidence_values: ["verified", "likely", "uncertain"],
                  },
                },
              },
              scope: {
                state: "canonical_repository_resolved",
                repo_scope: "/projects/demo-workspace",
              },
              inspection,
              backend_states: {
                working_set_transactions: {
                  class: "backend_enforced",
                  state: suppliedWorkingTransactionsAvailable
                    ? "available"
                    : "unavailable_on_powershell_backend",
                },
                checkpoint_proposal: {
                  class: "backend_enforced",
                  state: "proposal_only",
                },
                checkpoint_invocation: {
                  class: "instruction_guided",
                  state: "not_performed_by_http_backend",
                },
                native_checkpoint_validation: "not_tested",
                client_loaded: "not_tested_requires_fresh_client",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/conversation-context/sample")) {
          const body = JSON.parse(init.body || "{}");
          window.__conversationContextRequests.push({ url, body });
          return new window.Response(
            JSON.stringify({
              schema_version: 1,
              packet_kind: "bounded_workspace_conversation_context",
              repo_scope: body.repo_scope,
              generated_at: "2026-09-03T04:45:00Z",
              query_sha256: "d".repeat(64),
              query_text_stored: false,
              calibration: "provisional",
              source_count: 24,
              source_count_by_client: { codex: 20, antigravity: 4 },
              source_bytes_read: 123456,
              sources_skipped_for_budget: 13,
              candidate_section_count: 80,
              selected_section_count: 4,
              packet_bytes: 8192,
              parser_stats: {
                invalid_lines: 0,
                oversized_lines: 0,
                excluded_records: 140,
              },
              memory_boundary: {
                output_persisted: false,
                output_is_memory_tier: false,
                durable_memory_written: false,
                original_sources_mutated: false,
                complete_conversations_copied: false,
              },
              backend_states: {
                conversation_sampling: {
                  class: "backend_enforced",
                  state: "available_read_only",
                },
                workspace_association: {
                  class: "backend_enforced",
                  state: "exact_client_metadata",
                },
                host_invocation: {
                  class: "instruction_guided",
                  state: "explicit_only",
                },
                native_mcp: "not_implemented",
                client_loaded: "not_tested_requires_fresh_client",
              },
              sections: [
                {
                  client: "codex",
                  section_kind: "user_request",
                  timestamp: "2026-09-03T04:40:00Z",
                  locator: "response_item:line:10:part:0",
                  content: "Keep the continuity path relevant and bounded.",
                  content_truncated: false,
                  relevance_score: 24,
                },
                {
                  client: "codex",
                  section_kind: "assistant_outcome",
                  timestamp: "2026-09-03T04:41:00Z",
                  locator: "response_item:line:11:part:0",
                  content: "The Codex context path is verified.",
                  content_truncated: false,
                  relevance_score: 20,
                },
                {
                  client: "antigravity",
                  section_kind: "user_request",
                  timestamp: "2026-09-02T04:40:00Z",
                  locator: "step:1:line:1",
                  content: "Preserve the Antigravity decision trail.",
                  content_truncated: false,
                  relevance_score: 18,
                },
                {
                  client: "antigravity",
                  section_kind: "assistant_outcome",
                  timestamp: "2026-09-02T04:41:00Z",
                  locator: "step:2:line:2",
                  content:
                    "The Antigravity outcome remains historical evidence.",
                  content_truncated: false,
                  relevance_score: 16,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/working-set/preview")) {
          const body = JSON.parse(init.body || "{}");
          window.__workingFrontierRequests.push({ url, body });
          if (body.operation === "checkpoint") {
            return new window.Response(
              JSON.stringify({
                success: true,
                action: "propose_checkpoint",
                proposal_id: "checkpoint-proposal-offline",
                repo_scope: body.repo_scope,
                source: {
                  kind: "auxiliary_working_set",
                  working_set_id: "work-offline-test",
                  state_hash: workingFrontierHash,
                  is_memory_tier: false,
                },
                native_call: {
                  tool: "record_memory_checkpoint",
                  arguments: {
                    repo_scope: body.repo_scope,
                    kind: body.checkpoint.kind,
                    summary: "Finish T305.",
                    evidence: `working-set work-offline-test sha256:${workingFrontierHash}`,
                    confidence: body.checkpoint.confidence,
                  },
                },
                boundaries: {
                  owner_review_required: true,
                  automatic_promotion: false,
                  repository_memory_written: false,
                  global_memory_written: false,
                  host_invocation: "instruction_guided",
                },
                side_effects: "none_proposal_only",
                repository_state_written: false,
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          }
          const action = body.operation;
          const postHash =
            action === "clear"
              ? null
              : action === "expire"
                ? "c".repeat(64)
                : "b".repeat(64);
          return new window.Response(
            JSON.stringify({
              success: true,
              action,
              preview_id: `preview-${action}-offline`,
              transaction_id: `working-${action}-offline`,
              repo_scope: body.repo_scope,
              expected_pre_hash: workingFrontierPresent
                ? workingFrontierHash
                : null,
              post_hash: postHash,
              change_required: true,
              ...(action === "update"
                ? {
                    working_set: {
                      ...body.working_set,
                      repo_scope: body.repo_scope,
                      lifecycle: "auxiliary_working_set",
                      is_memory_tier: false,
                    },
                    editable_request: body.working_set,
                  }
                : {}),
              side_effects: "none_preview_only",
              repository_state_written: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/working-set/apply")) {
          const body = JSON.parse(init.body || "{}");
          window.__workingFrontierRequests.push({ url, body });
          const action = body.preview.action;
          if (action === "update") {
            workingFrontierRequest = body.preview.editable_request;
            workingFrontierPresent = true;
            workingFrontierState = "active";
          } else if (action === "expire") {
            workingFrontierState = "expired";
          } else if (action === "clear") {
            workingFrontierPresent = false;
            workingFrontierState = "absent";
          }
          workingFrontierHash = body.preview.post_hash;
          return new window.Response(
            JSON.stringify({
              success: true,
              changed: true,
              action,
              repo_scope: body.repo_scope,
              receipt_id: `working-${action}-offline`,
              post_hash: body.preview.post_hash,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/working-set/reverse")) {
          const body = JSON.parse(init.body || "{}");
          window.__workingFrontierRequests.push({ url, body });
          workingFrontierPresent = true;
          workingFrontierState = "active";
          workingFrontierHash = "b".repeat(64);
          return new window.Response(
            JSON.stringify({
              success: true,
              changed: true,
              action: "reverse",
              repo_scope: body.repo_scope,
              receipt_id: "reverse-offline",
              reversed_receipt_id: body.receipt_id,
              post_hash: workingFrontierHash,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/agent-launch/preview")) {
          const body = JSON.parse(init.body || "{}");
          window.__agentLaunchRequests.push(body);
          const forkTurns =
            body.fork_mode === "recent"
              ? String(body.recent_turns)
              : body.fork_mode || "none";
          const approvalRequired = body.fork_mode === "all";
          const hostSupported = body.fork_mode !== "recent";
          const previewAckMatches =
            body.context_cost_preview_ack === "launch-offline-test";
          const approvalRequested = body.owner_approved_all_context === true;
          const approved = approvalRequested && previewAckMatches;
          const launchReady = hostSupported && (!approvalRequired || approved);
          return new window.Response(
            JSON.stringify({
              success: true,
              launch_ready: launchReady,
              side_effects: "none_preview_only",
              repository_state_written: false,
              manifest: {
                schema_version: 1,
                manifest_id: "launch-offline-test",
                repo_scope: body.repo_scope,
                agent_id: body.agent_id,
                task: body.task,
                fork_mode: body.fork_mode || "none",
                requested_fork_turns: forkTurns,
                fork_turns: hostSupported ? forkTurns : null,
                caller_arguments: hostSupported
                  ? { fork_turns: forkTurns }
                  : null,
                host_capability: {
                  state: hostSupported
                    ? "observed_supported"
                    : "observed_unsupported",
                  selected_mode: body.fork_mode || "none",
                  supported: hostSupported,
                  reason: hostSupported
                    ? null
                    : "Current active Codex spawn_agent schema accepts fork_turns only as none or all.",
                },
                context_cost_preview: {
                  present: true,
                  fork_context: {
                    cost_class:
                      body.fork_mode === "all"
                        ? "all_unknown"
                        : body.fork_mode === "recent"
                          ? "bounded_recent_unknown"
                          : "none",
                    estimated_tokens: body.fork_mode === "none" ? 0 : null,
                  },
                  launch_payload: { estimated_tokens: 240 },
                },
                owner_approval: {
                  required: approvalRequired,
                  requested: approvalRequired && approvalRequested,
                  preview_ack: body.context_cost_preview_ack || null,
                  preview_ack_matches: approvalRequired && previewAckMatches,
                  approved: approvalRequired && approved,
                },
                workflow: { independent_from_fork_context: true },
                evidence_allowance: { independent_from_fork_context: true },
                working_frontier: {
                  lifecycle: "temporary_launch_payload",
                  durable_memory_tier: false,
                },
                enforcement: {
                  host_spawn_interception: "unavailable",
                  host_mode_supported: hostSupported,
                  caller_arguments_available: hostSupported,
                  host_spawn_call_performed: false,
                },
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/save-workflow-preference")) {
          const body = JSON.parse(init.body || "{}");
          window.__workflowRequests.push(body);
          savedWorkflowPreference = body.workflow;
          window.localStorage.setItem(
            "anisguard_test_saved_workflow",
            JSON.stringify(savedWorkflowPreference),
          );
          return new window.Response(
            JSON.stringify({
              success: true,
              preference: body.workflow,
              side_effects: "preference_store_only",
              repository_applied: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/save-codex-context-preference")) {
          const body = JSON.parse(init.body || "{}");
          const preference = body.codex_context;
          window.__codexContextRequests.push(body);
          return new window.Response(
            JSON.stringify({
              success: true,
              schema_version: 1,
              status: "documented_optional_experiment",
              supported_client: "codex",
              unsupported_clients: ["antigravity"],
              preference,
              config_snippet:
                preference.mode === "custom_threshold"
                  ? `model_auto_compact_token_limit = ${preference.token_limit}\nmodel_auto_compact_token_limit_scope = "${preference.scope}"\n`
                  : "",
              preference_saved: true,
              repository_applied: false,
              process_observed: "not_tested",
              client_loaded: "not_tested",
              behavior_accepted: "not_tested",
              restart_required_after_application: true,
              preset_thresholds: [],
              side_effects: "preference_store_only",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/save-global-context-preference")) {
          const body = JSON.parse(init.body || "{}");
          window.__globalContextRequests.push(body);
          return new window.Response(
            JSON.stringify({
              success: true,
              preference: body.global_context,
              side_effects: "preference_store_only",
              global_memory_read: false,
              repository_applied: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/save-local-preferences")) {
          const body = JSON.parse(init.body || "{}");
          window.__localPreferenceRequests.push(body);
          return new window.Response(
            JSON.stringify({
              success: true,
              preferences: body,
              side_effects: "preference_store_only",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/editor-live")) {
          const body = JSON.parse(init.body || "{}");
          if (window.__failEditorLive) {
            return new window.Response(
              JSON.stringify({
                success: false,
                error: "Live settings policy unavailable.",
              }),
              { status: 503, headers: { "Content-Type": "application/json" } },
            );
          }
          if (body.action === "preview") {
            return new window.Response(
              JSON.stringify({
                success: true,
                kind: "editor_live",
                enabled: true,
                preview_id: "offline-editor-live-preview",
                review_token: "offline-editor-live-token",
                scope: "Exact default editor profiles.",
                profiles: [
                  {
                    path: "/profile/Code/User/settings.json",
                    before_hash: null,
                  },
                ],
                policy: {},
                source_hashes: {},
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          }
          if (body.action === "apply") window.__editorLiveState = "running";
          if (body.action === "stop") window.__editorLiveState = "stopped";
          return new window.Response(
            JSON.stringify({
              success: true,
              state: window.__editorLiveState || "stopped",
              saved_enabled: false,
              saved_policy_state: "valid",
              restart_policy: "fresh_review_after_backend_restart",
              last_attempt: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/optimize-vscode")) {
          const body = JSON.parse(init.body || "{}");
          window.__optimizerRequests.push(body);
          return new window.Response(
            JSON.stringify({
              success: true,
              log: "Optimizer switches consumed.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/plugin-context/inventory")) {
          window.__pluginContextRequests.push(url);
          return new window.Response(
            JSON.stringify(
              window.__pluginContextFixture || {
                read_only: true,
                mutations_available: false,
                fresh_client_discovery: "not_tested",
                client_acceptance: "not_tested",
                locations: [{ path: "/profile/.claude/skills" }],
                catalog_summary: {
                  state_counts: {
                    active_repository: 0,
                    configured_user: 1,
                    installed_third_party: 1,
                    client_bundled: 0,
                    catalog_cache: 0,
                    staging: 0,
                    dormant: 0,
                    preserved_historical: 0,
                    incompatible: 0,
                    unknown: 1,
                  },
                },
                items: [
                  {
                    scope: "user",
                    client: "claude",
                    profile: "user",
                    item_type: "plugin",
                    catalog_state: "installed_third_party",
                    provenance_class: "third_party",
                    compatibility_state: "requires_fresh_client",
                    name: "demo-plugin",
                    source_path: "/profile/.claude/plugins/demo-plugin",
                    discovery_state: "documented_cache_not_active_proof",
                    sha256: "abc123",
                    manifest_name: "demo-plugin",
                    manifest_version: "1.2.3",
                  },
                  {
                    scope: "user",
                    client: "codex",
                    profile: "user",
                    item_type: "skill",
                    catalog_state: "configured_user",
                    provenance_class: "user_profile",
                    compatibility_state: "requires_fresh_client",
                    name: "reviewer",
                    source_path: "/profile/.codex/skills/reviewer",
                    discovery_state: "host_state_candidate_only",
                  },
                  {
                    scope: "user",
                    client: "unknown",
                    profile: "legacy",
                    item_type: "unknown",
                    catalog_state: "unknown",
                    provenance_class: "unknown",
                    compatibility_state: "unknown",
                    name: "old-layout",
                    source_path: "/profile/.plugins/old-layout",
                    discovery_state:
                      "directory_name_never_implies_compatibility",
                  },
                ],
                collision_reporting: {
                  state: "candidate_only",
                  duplicates: [],
                  collision_risks: [
                    {
                      item_type: "plugin",
                      normalized_name: "demo-plugin",
                      source_paths: [
                        "/profile/.claude/plugins/demo-plugin",
                        "/profile/.gemini/extensions/demo-plugin",
                      ],
                    },
                  ],
                },
              },
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/antigravity-hooks/")) {
          const body = JSON.parse(init.body || "{}");
          window.__hookRequests.push({ url, body });
          if (suppliedHookScenario === "mixed-apply") {
            const repo = "/projects/clean";
            let results;
            if (url.endsWith("/preview")) {
              results = [
                {
                  available: true,
                  repo: "/projects/already",
                  action: "already_configured",
                  change_required: false,
                },
                {
                  available: true,
                  repo,
                  action: "add_managed_entry",
                  change_required: true,
                  pre_hash: null,
                  post_hash: "a".repeat(64),
                },
                {
                  available: false,
                  repo: "/projects/other",
                  reason: "hooks.json is malformed",
                },
              ];
            } else {
              results = body.repos.map((selectedRepo) => ({
                available: true,
                repo: selectedRepo,
                applied: true,
                receipt_id: "hook-mixed-apply-1234abcd",
              }));
            }
            return new window.Response(
              JSON.stringify({
                success: true,
                client_loaded: "not_tested_requires_fresh_client",
                results,
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          }
          if (suppliedHookScenario === "mixed-reverse") {
            let results;
            if (url.endsWith("/preview-reverse")) {
              results = [
                {
                  available: true,
                  repo: "/projects/already",
                  action: "restore_exact_pre_state",
                  change_required: true,
                  receipt_id: "hook-reverse-1234abcd",
                },
                {
                  available: true,
                  repo: "/projects/clean",
                  action: "nothing_receipted",
                  change_required: false,
                },
                {
                  available: false,
                  repo: "/projects/other",
                  reason: "hooks.json changed after apply",
                },
              ];
            } else {
              results = body.repos.map((selectedRepo) => ({
                available: true,
                repo: selectedRepo,
                reversed: true,
                receipt_id: body.receipt_ids[selectedRepo],
              }));
            }
            return new window.Response(
              JSON.stringify({
                success: true,
                client_loaded: "not_tested_requires_fresh_client",
                results,
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          }
          const repo = "/projects/demo-workspace";
          let result;
          if (url.endsWith("/preview-reverse")) {
            result = {
              available: true,
              repo,
              target: `${repo}/.agents/hooks.json`,
              action: "restore_exact_pre_state",
              change_required: true,
              receipt_id: "hook-20260815T081229Z-1234abcd",
            };
          } else if (url.endsWith("/reverse")) {
            result = { available: true, repo, reversed: true };
          } else if (url.endsWith("/apply")) {
            result = {
              available: true,
              repo,
              applied: true,
              receipt_id: "hook-20260815T081229Z-1234abcd",
            };
          } else {
            result = {
              available: true,
              repo,
              target: `${repo}/.agents/hooks.json`,
              action: "add_managed_entry",
              change_required: true,
              pre_hash: null,
              post_hash: "a".repeat(64),
              preserved_hook_names: ["user-hook"],
            };
          }
          return new window.Response(
            JSON.stringify({
              success: true,
              client_loaded: "not_tested_requires_fresh_client",
              results: [result],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/runtime/")) {
          const body = JSON.parse(init.body || "{}");
          window.__runtimeRequests.push({ url, body });
          return new window.Response(
            JSON.stringify({
              success: true,
              kind: "runtime",
              preview_id: "offline-runtime-preview",
              repos: body.repos,
              changes: body.clients.map((client) => ({
                scope: client,
                path: `/projects/demo-workspace/${client}`,
                diff: "Previewed client configuration",
              })),
              receipt_root: "/projects/.anisguard-runtime-recovery",
              recovery_scope: "Selected client files only.",
              followups: { running_client_verified: false },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/api/telemetry")) {
          window.__telemetryUrls.push(url);
          const response = new window.Response(
            JSON.stringify({
              status: "success",
              telemetry: {
                context_estimate: {
                  indexable_corpus: {
                    estimated_tokens: { lower: 12000, upper: 16000 },
                  },
                  evidence_packet_budget: {
                    mode: "Balanced",
                    estimated_tokens: { lower: 4224, upper: 5632 },
                  },
                  instruction_surfaces: {
                    antigravity: {
                      estimated_tokens: { lower: 300, upper: 400 },
                    },
                    claude: {
                      estimated_tokens: { lower: 100, upper: 150 },
                    },
                  },
                  potential_context_delta: { lower: 0, upper: 11776 },
                },
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
          if (
            window.__holdInitialProjectReads &&
            !window.__releaseTelemetryRead
          )
            return new Promise((resolve) => {
              window.__releaseTelemetryRead = () => resolve(response);
            });
          return response;
        }
        if (url.includes("/api/remove")) {
          window.__removeRequests.push(JSON.parse(init.body));
          return new window.Response(
            "managed deactivation preview/apply\n[DEACTIVATION_RESULT] " +
              JSON.stringify({
                success: true,
                preview_id: "a".repeat(64),
                script_exit_code: 0,
                review_token: "b".repeat(48),
                files: [],
                scheduler: {
                  jobs: [],
                  root: "/projects",
                  repos: ["/projects"],
                  enable: false,
                  user_root: "/owner",
                },
              }) +
              "\n",
            {
              status: 200,
              headers: { "Content-Type": "text/plain" },
            },
          );
        }
        return new window.Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      };
    },
    {
      confirmed: confirmDeactivation,
      view: preferredView,
      suppliedFrontierAlignment: frontierAlignment,
      suppliedWorkingTransactionsAvailable: workingTransactionsAvailable,
      suppliedHookScenario: hookScenario,
    },
  );
}

async function expectHelpBeside(page, helpName) {
  const anchor = page.locator(`.info-icon[data-help="${helpName}"]`).first();
  await anchor.scrollIntoViewIfNeeded();
  await anchor.click();

  const popout = page.locator("#help-popout");
  await expect(popout).toHaveClass(/open/);
  await expect
    .poll(() => popout.evaluate((element) => getComputedStyle(element).opacity))
    .toBe("1");

  const geometry = await page.evaluate(() => {
    const anchor = document.querySelector('.info-icon[aria-expanded="true"]');
    const popout = document.querySelector("#help-popout");
    const anchorRect = anchor.getBoundingClientRect();
    const popoutRect = popout.getBoundingClientRect();
    return {
      scrollY: window.scrollY,
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight,
      anchor: anchorRect.toJSON(),
      popout: popoutRect.toJSON(),
      position: getComputedStyle(popout).position,
      arrowSide: popout.dataset.arrow,
      arrowY: Number.parseFloat(
        getComputedStyle(popout).getPropertyValue("--arrow-y"),
      ),
    };
  });

  expect(geometry.scrollY).toBeGreaterThan(100);
  expect(geometry.position).toBe("fixed");
  expect(geometry.popout.left).toBeGreaterThanOrEqual(8);
  expect(geometry.popout.top).toBeGreaterThanOrEqual(8);
  expect(geometry.popout.right).toBeLessThanOrEqual(geometry.viewportWidth - 8);
  expect(geometry.popout.bottom).toBeLessThanOrEqual(
    geometry.viewportHeight - 8,
  );

  const anchorCenter = geometry.anchor.top + geometry.anchor.height / 2;
  const verticalGap = Math.max(
    geometry.popout.top - anchorCenter,
    anchorCenter - geometry.popout.bottom,
    0,
  );
  expect(verticalGap).toBeLessThanOrEqual(12);
  if (geometry.arrowSide !== "none") {
    expect(
      Math.abs(anchorCenter - (geometry.popout.top + geometry.arrowY)),
    ).toBeLessThan(20);
  }

  return { anchor, popout };
}

for (const scenario of [
  "success",
  "failed",
  "followup-failed",
  "missing",
  "malformed",
  "duplicate",
  "trailing",
  "interrupted",
]) {
  test(`deployment requires a terminal result: ${scenario}`, async ({
    page,
  }) => {
    await installOfflineApi(page, false);
    await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
    await page.locator("#target-dir-input").fill("/projects");
    await page.locator("#btn-scan").click();
    await expect(page.locator("#runtime-repos label").first()).toBeVisible();
    await page.evaluate((mode) => {
      window.__deploymentChimes = 0;
      const original = window.fetch;
      window.fetch = async (url, options) => {
        if (!String(url).includes("/api/deploy")) return original(url, options);
        if (JSON.parse(options.body).action === "preview") {
          return new window.Response(
            JSON.stringify({
              success: true,
              preview_id: "reviewed-test-plan",
              repos: ["/projects/café"],
              changes: [],
              recovery_scope: "Test file preview",
              followups: {
                indexing: "Test index",
                scheduler: "Test scheduler",
                rotation: false,
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        const result = {
          schema_version: 1,
          success: !["failed", "followup-failed"].includes(mode),
          script_exit_code: mode === "failed" ? 3 : 0,
          followups_completed: mode !== "followup-failed",
          running_client_verified: false,
        };
        const marker = "[DEPLOYMENT_RESULT] " + JSON.stringify(result) + "\n";
        const body =
          "Selected project: café\n" +
          (mode === "missing"
            ? ""
            : mode === "malformed"
              ? "[DEPLOYMENT_RESULT] {broken}\n"
              : marker) +
          (mode === "duplicate"
            ? marker
            : mode === "trailing"
              ? "Unexpected later output\n"
              : "");
        const bytes = new window.TextEncoder().encode(body);
        return new window.Response(
          new window.ReadableStream({
            start(controller) {
              // Exercise UTF-8 and result records split across network chunks.
              for (const byte of bytes)
                controller.enqueue(new Uint8Array([byte]));
              if (mode === "interrupted")
                controller.error(new Error("connection interrupted"));
              else controller.close();
            },
          }),
          { status: 200 },
        );
      };
    }, scenario);
    await page.evaluate(
      "synth.playSuccessChime = () => { window.__deploymentChimes += 1; }",
    );
    await page.locator("#btn-deploy").click();
    await expect(page.locator("#deployment-review")).toBeVisible();
    await page.locator("#deployment-review-apply").click();
    const log = page.locator("#terminal-output");
    await expect(log).toContainText(
      scenario === "success" ? "Deployment completed" : "[ERROR]",
    );
    expect(await page.evaluate(() => window.__deploymentChimes)).toBe(
      scenario === "success" ? 1 : 0,
    );
    await expect(page.locator("#btn-deploy")).toBeEnabled();
    if (scenario !== "interrupted") await expect(log).toContainText("café");
  });
}

for (const saveState of ["saved", "denied", "offline", "unconfirmed"]) {
  test(`configuration save reports ${saveState} without claiming deployment`, async ({
    page,
  }) => {
    await installOfflineApi(page, false);
    await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
    await expect(page.locator("#btn-apply-features")).toBeVisible();
    await page.evaluate((state) => {
      const previousFetch = window.fetch;
      window.fetch = async (url, options) => {
        if (!String(url).includes("/api/save-config"))
          return previousFetch(url, options);
        if (state === "offline") throw new Error("test backend unavailable");
        return {
          ok: state !== "denied",
          status: state === "denied" ? 403 : 200,
          json: async () => ({
            success: state === "saved",
            error: state === "denied" ? "token rejected" : undefined,
            side_effects:
              state === "saved" ? "preference_store_only" : undefined,
            client_profile_applied: false,
          }),
        };
      };
    }, saveState);
    await page.locator("#btn-apply-features").click();
    const log = page.locator("#terminal-output");
    await expect(log).not.toContainText("FEATURE SUITE CONFIGURATION APPLIED");
    await expect(log).toContainText(
      "Next for project settings: scan the project folder",
    );
    if (saveState === "saved") {
      await expect(log).toContainText("CONFIGURATION SAVED");
      await expect(log).toContainText("Saved your starting choices only");
      await expect(log).toContainText(
        "No project, editor profile, Antigravity profile, scheduler, or running process was changed",
      );
      await expect(log).not.toContainText("Client-wide preference result");
    } else {
      await expect(log).toContainText("CONFIGURATION NOT SAVED TO DISK");
      await expect(log).not.toContainText("CONFIGURATION SAVED");
      await expect(log).toContainText("Retry saving before deployment");
    }
  });
}

test("Antigravity user-profile apply is separate from Save Choices", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    const previousFetch = window.fetch;
    window.confirm = () => true;
    window.__profileActionRequests = [];
    window.fetch = async (url, options = {}) => {
      const path = String(url);
      if (path.includes("/api/save-config")) {
        window.__profileActionRequests.push({ path, body: options.body });
        return {
          ok: true,
          status: 200,
          json: async () => ({
            success: true,
            side_effects: "preference_store_only",
            client_profile_applied: false,
          }),
        };
      }
      if (path.includes("/api/apply-antigravity-preferences")) {
        window.__profileActionRequests.push({ path, body: options.body });
        return {
          ok: true,
          status: 200,
          json: async () => ({
            success: true,
            outcome: "applied",
            scope: "antigravity_user_profile",
            side_effects: "client_wide_receipted_apply",
            repository_applied: false,
            process_observed: false,
            client_loaded: "not_tested_requires_fresh_client",
            antigravity_config_log:
              "Antigravity preferences updated with a recovery receipt.",
            global_prompt_log:
              "Global prompt rules written to ~/.gemini/GEMINI.md.",
          }),
        };
      }
      return previousFetch(url, options);
    };
  });

  await page.locator("#btn-apply-features").click();
  let requests = await page.evaluate(() => window.__profileActionRequests);
  expect(requests).toHaveLength(1);
  expect(requests[0].path).toContain("/api/save-config");

  await page.locator("#card-antigravity .feature-card-header").click();
  const apply = page.locator("#btn-apply-antigravity-preferences");
  await expect(apply).toBeVisible();
  await apply.click();

  requests = await page.evaluate(() => window.__profileActionRequests);
  expect(requests).toHaveLength(2);
  expect(requests[1].path).toContain("/api/apply-antigravity-preferences");
  expect(JSON.parse(requests[1].body)).toEqual({
    confirmation: "APPLY ANTIGRAVITY USER SETTINGS",
  });
  await expect(page.locator("#antigravity-preference-summary")).toContainText(
    "APPLIED",
  );
  await expect(page.locator("#antigravity-preference-summary")).toContainText(
    "Running client: NOT TESTED",
  );
  await expect(page.locator("#terminal-output")).toContainText(
    "Project applied: NO. Running/client-loaded state: NOT TESTED",
  );
});

test("startup stays bounded and does not leave continuous decorative work", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1200);
  await page.locator("#btn-panic").evaluate((button) => {
    button.disabled = false;
  });
  await page.locator("#btn-panic").hover({ force: true });

  const evidence = await page.evaluate(() => {
    const logo = document.querySelector(".logo-icon");
    const led = document.querySelector(".led.green-glow");
    const radar = document.querySelector(".guided-radar");
    const panic = document.querySelector("#btn-panic");
    led.classList.add("active");
    const result = {
      logoIterations: getComputedStyle(logo).animationIterationCount,
      ledIterations: getComputedStyle(led).animationIterationCount,
      radarAnimation: getComputedStyle(radar, "::after").animationName,
      panicHoverIterations: getComputedStyle(panic).animationIterationCount,
      recordedRuntimeErrors: window.__ANISGUARD_RUNTIME_ERRORS__,
      telemetryReads: window.__telemetryUrls.length,
      contractReads: [
        "/api/workflow-contract",
        "/api/global-context/contract",
        "/api/agent-launch/contract",
        "/api/working-set/contract",
      ].map(
        (endpoint) =>
          window.__readRequests.filter((url) => url.includes(endpoint)).length,
      ),
    };
    led.classList.remove("active");
    return result;
  });

  expect(pageErrors).toEqual([]);
  expect(evidence.logoIterations).toBe("1");
  expect(evidence.ledIterations).toBe("1");
  expect(evidence.radarAnimation).toBe("none");
  expect(evidence.panicHoverIterations).toBe("1");
  expect(evidence.recordedRuntimeErrors).toEqual([]);
  expect(evidence.telemetryReads).toBe(0);
  // Global context and workflow cards remain in the console; removed
  // agent-launch and working-frontier cards no longer issue startup fetches.
  expect(evidence.contractReads).toEqual([1, 1, 0, 0]);
});

test("control actions and runtime adapter stay inside the control panel", async ({
  page,
}) => {
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();

  const runtime = page.locator("#runtime-adapter-panel");
  await runtime.scrollIntoViewIfNeeded();

  const layout = await page.evaluate(() => {
    const panel = document.querySelector(".control-panel");
    const runtime = document.querySelector("#runtime-adapter-panel");
    const actions = document.querySelector(".actions-container");
    const panelRect = panel.getBoundingClientRect();
    const runtimeRect = runtime.getBoundingClientRect();
    return {
      panel: panelRect.toJSON(),
      runtime: runtimeRect.toJSON(),
      panelOverflow: panel.scrollWidth - panel.clientWidth,
      actionColumns:
        getComputedStyle(actions).gridTemplateColumns.split(" ").length,
    };
  });

  expect(layout.actionColumns).toBe(2);
  expect(layout.panelOverflow).toBeLessThanOrEqual(1);
  expect(layout.runtime.left).toBeGreaterThanOrEqual(layout.panel.left);
  expect(layout.runtime.right).toBeLessThanOrEqual(layout.panel.right);
  await expect(runtime.locator(".feature-apply-btn")).toHaveCount(3);
});

test("runtime adapter carries the explicit shared-memory opt-in", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#backend-status")).toHaveText("READY");
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  await expect(page.locator("#terminal-output")).toContainText(
    "[MANAGED EXCLUSION MARKERS PRESENT; CLIENT EFFECT UNVERIFIED]",
  );
  await expect(page.locator("#terminal-output")).toContainText(
    "[AGENT MARKERS PRESENT; CLIENT LOADING UNVERIFIED]",
  );
  await page.locator("#card-memory .feature-card-header").click();
  await page.locator('label[for="cb-globalmemory"]').click();
  await expect(page.locator("#cb-globalmemory")).toBeChecked();
  await page.locator("#btn-runtime-preview").click();

  const requests = await page.evaluate(() => window.__runtimeRequests);
  expect(requests).toHaveLength(1);
  expect(requests[0].url).toBe("/api/runtime/preview");
  expect(requests[0].body.global_memory).toBe(true);
});

test("Antigravity hook guard previews, applies, and previews reverse explicitly", async ({
  page,
}) => {
  await installOfflineApi(page, true);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#backend-status")).toHaveText("READY");
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  await page.locator("#antigravity-hook-panel").scrollIntoViewIfNeeded();
  await page.locator("#hook-loop-cap-enabled").check();
  await expect(page.locator("#hook-loop-cap")).toBeEnabled();
  await page.locator("#btn-hook-preview").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 change(s) ready; 0 already configured or unchanged; 0 refused",
  );
  await page.locator("#btn-hook-apply").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 hook receipt(s) applied; 0 unchanged; 0 refused",
  );
  await page.locator("#btn-hook-reverse").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 exact hook change(s) reversed; 0 unchanged; 0 refused",
  );

  const requests = await page.evaluate(() => window.__hookRequests);
  expect(requests.map((entry) => entry.url)).toEqual([
    "/api/antigravity-hooks/preview",
    "/api/antigravity-hooks/apply",
    "/api/antigravity-hooks/preview-reverse",
    "/api/antigravity-hooks/reverse",
  ]);
  expect(requests[0].body.checkpoint_interval).toBe(24);
  expect(requests[1].body.confirm).toBe("APPLY HOOKS");
  expect(
    requests[1].body.previews["/projects/demo-workspace"].post_hash,
  ).toHaveLength(64);
  expect(requests[3].body.confirm).toBe("REVERSE HOOKS");
  expect(requests[3].body.receipt_ids["/projects/demo-workspace"]).toBe(
    "hook-20260815T081229Z-1234abcd",
  );
});

test("hook apply refuses a changed selection after preview", async ({
  page,
}) => {
  await installOfflineApi(page, true, "advanced", null, true, "mixed-apply");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(3);
  await page.locator("#antigravity-hook-panel").scrollIntoViewIfNeeded();
  await page.locator("#btn-hook-preview").click();
  await page.locator("#runtime-repos input").first().uncheck();
  await page.locator("#btn-hook-apply").click();

  await expect(page.locator("#terminal-output")).toContainText(
    "The checked repositories, folder, or checkpoint interval changed; preview the full selection again.",
  );
  const requests = await page.evaluate(() => window.__hookRequests);
  expect(requests.map((entry) => entry.url)).toEqual([
    "/api/antigravity-hooks/preview",
  ]);
  expect(await page.evaluate(() => window.__confirmMessages)).toEqual([]);
});

test("mixed hook apply reviews all rows and sends only the actionable repository", async ({
  page,
}) => {
  await installOfflineApi(page, true, "advanced", null, true, "mixed-apply");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(3);
  await page.locator("#antigravity-hook-panel").scrollIntoViewIfNeeded();

  await page.locator("#btn-hook-preview").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 change(s) ready; 1 already configured or unchanged; 1 refused",
  );
  await page.locator("#btn-hook-apply").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 hook receipt(s) applied; 1 unchanged; 1 refused",
  );

  const confirmation = await page.evaluate(() =>
    window.__confirmMessages.at(-1),
  );
  expect(confirmation).toContain("/projects/clean");
  expect(confirmation).toContain("/projects/already");
  expect(confirmation).toContain("/projects/other: hooks.json is malformed");
  expect(confirmation).toContain(
    "Only the 1 actionable entry will be sent for apply.",
  );

  const requests = await page.evaluate(() => window.__hookRequests);
  expect(requests.map((entry) => entry.url)).toEqual([
    "/api/antigravity-hooks/preview",
    "/api/antigravity-hooks/apply",
  ]);
  expect(requests[1].body.repos).toEqual(["/projects/clean"]);
  expect(Object.keys(requests[1].body.previews)).toEqual(["/projects/clean"]);
});

test("mixed hook reverse reviews all rows and sends only the reversible repository", async ({
  page,
}) => {
  await installOfflineApi(page, true, "advanced", null, true, "mixed-reverse");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(3);
  await page.locator("#antigravity-hook-panel").scrollIntoViewIfNeeded();
  await page.locator("#btn-hook-reverse").click();
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "1 exact hook change(s) reversed; 1 unchanged; 1 refused",
  );

  const confirmation = await page.evaluate(() =>
    window.__confirmMessages.at(-1),
  );
  expect(confirmation).toContain("/projects/already");
  expect(confirmation).toContain("/projects/clean");
  expect(confirmation).toContain(
    "/projects/other: hooks.json changed after apply",
  );
  expect(confirmation).toContain(
    "Only the 1 actionable entry will be sent for reverse.",
  );

  const requests = await page.evaluate(() => window.__hookRequests);
  expect(requests.map((entry) => entry.url)).toEqual([
    "/api/antigravity-hooks/preview-reverse",
    "/api/antigravity-hooks/reverse",
  ]);
  expect(requests[1].body.repos).toEqual(["/projects/already"]);
  expect(requests[1].body.receipt_ids).toEqual({
    "/projects/already": "hook-reverse-1234abcd",
  });
});

test("single-file undo reviews the exact receipt and cancel sends no restore", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  const undoButton = page.locator("#btn-undo");
  await undoButton.scrollIntoViewIfNeeded();
  await undoButton.click();

  const review = page.locator("#deployment-review");
  await expect(review).toBeVisible();
  await expect(page.locator("#deployment-review-title")).toHaveText(
    "Review one file restore",
  );
  await expect(page.locator("#deployment-review-scope")).toContainText(
    "Restores this one verified file receipt only.",
  );
  await expect(page.locator("#deployment-review-content")).toContainText(
    "Operation: MODIFY",
  );
  await expect(page.locator("#deployment-review-content")).toContainText(
    "Target file: /profile/Code/User/settings.json",
  );
  await expect(page.locator("#deployment-review-content")).toContainText(
    "Receipt ID: backup-receipt-1234",
  );
  await page.locator("#deployment-review-cancel").click();
  await expect(review).not.toBeVisible();
  expect(await page.evaluate(() => window.__undoRequests)).toEqual([]);

  await undoButton.click();
  await expect(review).toBeVisible();
  await page.locator("#deployment-review-apply").click();
  await expect(page.locator("#terminal-output")).toContainText(
    "SUCCESS: Reversed MODIFY on /profile/Code/User/settings.json",
  );
  const requests = await page.evaluate(() => window.__undoRequests);
  expect(requests).toHaveLength(1);
  expect(requests[0].body).toEqual({
    preview_id: "c".repeat(64),
    receipt_id: "backup-receipt-1234",
    post_hash: "b".repeat(64),
  });
});

test("initial viewport uses the screen efficiently without the dead migration toggle", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#guided-journey")).toBeVisible();
  await expect(page.locator("#view-guided")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.locator("#view-advanced").click();

  const layout = await page.evaluate(() => {
    const device = document
      .querySelector("#device-wrapper")
      .getBoundingClientRect();
    return {
      top: device.top,
      width: device.width,
      viewportWidth: window.innerWidth,
    };
  });

  expect(layout.top).toBeLessThanOrEqual(36);
  expect(layout.width / layout.viewportWidth).toBeGreaterThan(0.8);
  await expect(page.locator(".feature-suite-title")).toHaveText(
    "ANISGUARD SUITE",
  );
  await expect(page.getByText("ANTIGRAVITY FEATURE SUITE")).toHaveCount(0);
  await expect(page.locator("#cb-migrate")).toHaveCount(0);
  await expect(page.getByText("MIGRATE PLUGINS (LOCKED)")).toHaveCount(0);
  await expect(page.locator(".backend-required-banner")).toHaveCount(0);
  await expect(page.locator("#rag-card-status")).toHaveText("ACTIVE · 3 NODES");
  await expect(page.locator("#rag-card-status")).toHaveClass(/status-active/);
  await expect(page.locator("#rag-card-status")).not.toHaveClass(
    /status-warning/,
  );
  await expect(page.locator("#vscode-card-status")).toHaveText("READY");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-neutral/,
  );
  await expect(page.locator("#project-map-card-status")).toHaveText(
    "ON DEMAND",
  );
  await expect(page.locator("#project-map-card-status")).toHaveClass(
    /status-neutral/,
  );
  await expect(page.locator("#btn-card-rag-bubble-map")).toHaveCount(0);
  await expect(page.locator("#btn-open-bubble-map")).toBeVisible();
  await expect(page.locator("#vscode-state-val")).toHaveText(
    "POLICY UNVERIFIED",
  );
  await expect(
    page.locator("#antigravity-hook-panel .feature-fixed-state"),
  ).toHaveText("POLICY DEFINED");
  await expect(page.locator("#hook-guard-summary")).toContainText(
    "Fresh-client loading is unverified.",
  );
});

test("narrow viewport keeps the console aligned and the Help path usable", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();
  await expect(page.locator("#rag-card-status")).toHaveText("READY");
  await expect(page.locator("#rag-card-status")).toHaveClass(/status-neutral/);
  await expect(page.locator("#rag-card-status")).not.toHaveClass(
    /status-active/,
  );
  await expect(page.locator("#rag-card-status")).not.toHaveClass(
    /status-warning/,
  );
  await expect(page.locator("#vscode-card-status")).toHaveText("UNAVAILABLE");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-backend/,
  );
  await expect(page.locator("#vscode-card-status")).not.toHaveClass(
    /status-warning/,
  );
  await expect(page.locator("#project-map-card-status")).toHaveText(
    "ON DEMAND",
  );

  const layout = await page.evaluate(() => {
    const geometry = (selector) => {
      const element = document.querySelector(selector);
      const rect = element.getBoundingClientRect();
      return {
        left: rect.left,
        right: rect.right,
        width: rect.width,
        clientWidth: element.clientWidth,
        scrollWidth: element.scrollWidth,
      };
    };
    return {
      viewportWidth: window.innerWidth,
      chassis: geometry("#device-wrapper"),
      console: geometry(".hardware-console"),
      body: geometry(".console-body"),
      controls: geometry(".control-panel"),
      suite: geometry(".feature-suite-panel"),
    };
  });

  expect(layout.chassis.left).toBeGreaterThanOrEqual(0);
  expect(layout.chassis.right).toBeLessThanOrEqual(layout.viewportWidth);
  expect(layout.console.scrollWidth).toBeLessThanOrEqual(
    layout.console.clientWidth + 1,
  );
  expect(layout.body.scrollWidth).toBeLessThanOrEqual(
    layout.body.clientWidth + 1,
  );
  expect(layout.controls.right).toBeLessThanOrEqual(layout.console.right + 1);
  expect(layout.suite.right).toBeLessThanOrEqual(layout.chassis.right + 1);

  await page.locator("#tab-help").scrollIntoViewIfNeeded();
  await page.locator("#tab-help").click();
  await expect(page.locator("#pane-help")).toHaveClass(/active/);
  await expect(page.locator("#btn-help-nontech")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.locator("#help-view-nontech")).toBeVisible();
  await expect(page.locator("#help-view-tech")).toBeHidden();
  await expect(page.locator("#help-view-nontech")).toContainText(
    "Four simple steps to sharper, safer AI coding",
  );
  await expect(page.locator("#help-view-nontech")).toContainText(
    "Apply Saved Antigravity Settings",
  );

  await page.locator("#btn-help-tech").click();
  await expect(page.locator("#btn-help-tech")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.locator("#product-story")).toBeVisible();
  await expect(page.locator("#help-research-credits")).toBeVisible();
  await expect(page.locator("#help-research-credits")).not.toHaveAttribute(
    "open",
    "",
  );
  const helpGeometry = await page.evaluate(() => {
    const help = document.querySelector("#pane-help");
    const story = document.querySelector("#product-story");
    const credits = document.querySelector("#help-research-credits");
    return {
      helpClientWidth: help.clientWidth,
      helpScrollWidth: help.scrollWidth,
      storyRight: story.getBoundingClientRect().right,
      creditsRight: credits.getBoundingClientRect().right,
      viewportWidth: window.innerWidth,
    };
  });
  expect(helpGeometry.helpScrollWidth).toBeLessThanOrEqual(
    helpGeometry.helpClientWidth + 1,
  );
  expect(helpGeometry.storyRight).toBeLessThanOrEqual(
    helpGeometry.viewportWidth + 1,
  );
  expect(helpGeometry.creditsRight).toBeLessThanOrEqual(
    helpGeometry.viewportWidth + 1,
  );
  await expect(page.getByText("NOTICE OF LIMITED LIABILITY")).toHaveCount(0);
});

test("Help tells the product story and exposes a static primary research map", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();
  await page.locator("#tab-help").scrollIntoViewIfNeeded();
  await page.locator("#tab-help").click();

  await expect(page.locator("#btn-help-nontech")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.locator("#help-view-nontech")).toBeVisible();
  await expect(page.locator("#help-view-tech")).toBeHidden();

  await page.locator("#btn-help-tech").click();
  await expect(page.locator("#btn-help-tech")).toHaveAttribute(
    "aria-selected",
    "true",
  );

  const story = page.locator("#product-story");
  const math = page.locator("#help-math-foundations");
  const credits = page.locator("#help-research-credits");
  const research = page.locator("#research-capability-map");
  await expect(story).toBeVisible();
  await expect(story).toContainText("WHY ANISGUARD EXISTS");
  await expect(story).toContainText(
    "Keep your project thread intact without losing control",
  );
  await expect(story).not.toContainText("Around May 9");
  await expect(story).not.toContainText("IMPLEMENTED CORE");
  await expect(story.locator(".help-story-step")).toHaveCount(6);
  await expect(math).toBeVisible();
  await expect(math.locator(".help-story-step")).toHaveCount(8);

  await expect(credits).not.toHaveAttribute("open", "");
  await expect(research.locator(".help-research-list")).toBeHidden();

  await credits.locator("summary").click();
  await expect(credits).toHaveAttribute("open", "");
  await expect(research.locator(".help-research-list")).toBeVisible();
  await expect(research.locator(".help-research-item")).toHaveCount(9);
  await expect(
    research.locator('a[href="https://arxiv.org/abs/2604.16839"]'),
  ).toHaveText(/HeLa-Mem/);
  await expect(
    research.locator('a[href="https://arxiv.org/abs/2606.28270"]'),
  ).toHaveText(/ANIS/);
  await expect(research.locator("input, button")).toHaveCount(0);

  await credits.locator("summary").click();
  await expect(credits).not.toHaveAttribute("open", "");
  await expect(research.locator(".help-research-list")).toBeHidden();
});

test("Capability catalogue classifies and filters bounded metadata", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  const panel = page.locator("#plugin-context-inventory-panel");
  await panel.scrollIntoViewIfNeeded();
  await panel.locator("#btn-plugin-context-inventory").click();

  await expect(page.locator("#plugin-context-inventory-summary")).toContainText(
    "Capability catalogue: 3 entries",
  );
  await expect(page.locator("#plugin-context-state-summary")).toContainText(
    "1 installed third party",
  );
  await expect
    .poll(() => page.evaluate(() => window.__pluginContextRequests))
    .toHaveLength(1);
  await expect(panel.locator("button")).toHaveCount(1);
  await expect(page.locator("#plugin-context-inventory-results")).toBeVisible();
  await page.locator("#plugin-context-inventory-results > summary").click();
  await expect(page.locator("#plugin-context-inventory-rows tr")).toHaveCount(
    3,
  );
  await expect(page.locator("#plugin-context-inventory-rows")).toContainText(
    "/profile/.claude/plugins/demo-plugin",
  );
  await expect(page.locator("#plugin-context-inventory-rows")).toContainText(
    "SHA-256 abc123",
  );
  await expect(page.locator("#plugin-context-inventory-rows")).toContainText(
    "installed third party",
  );
  await page
    .locator("#plugin-context-client-filter")
    .selectOption("codex|user");
  await expect(page.locator("#plugin-context-inventory-rows tr")).toHaveCount(
    1,
  );
  await expect(page.locator("#plugin-context-inventory-rows")).toContainText(
    "reviewer",
  );
  await page.locator("#plugin-context-client-filter").selectOption("");
  await page
    .locator("#plugin-context-state-filter")
    .selectOption("installed_third_party");
  await expect(page.locator("#plugin-context-inventory-rows tr")).toHaveCount(
    1,
  );
  await expect(page.locator("#plugin-context-inventory-rows")).toContainText(
    "demo-plugin",
  );
  await expect(page.locator("#plugin-context-collision-list")).toContainText(
    "Same plugin name “demo-plugin”",
  );
  await expect(page.locator("#plugin-context-collisions")).not.toHaveAttribute(
    "open",
  );
  await expect(
    panel.getByText("Read-only catalogue.", { exact: false }),
  ).toBeVisible();
});

for (const [name, viewport] of [
  ["desktop", { width: 1024, height: 728 }],
  ["mobile", { width: 390, height: 844 }],
]) {
  test(`Capability catalogue metadata filters and evidence on ${name}`, async ({
    page,
  }, testInfo) => {
    test.setTimeout(90_000);
    await page.setViewportSize(viewport);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") {
        const text = message.text();
        if (
          !text.includes("blocked by CORS policy") &&
          !text.includes("net::ERR_FAILED")
        ) {
          errors.push(text);
        }
      }
    });
    await installOfflineApi(page, false);
    await page.addInitScript(() => {
      const path = "/profile/.claude/plugins/demo-plugin/plugin.json";
      const declared = (value, key) => ({
        state: "declared_unverified",
        value,
        evidence: { path, key },
      });
      const skill = {
        scope: "user",
        client: "codex",
        profile: "user",
        item_type: "skill",
        catalog_state: "configured_user",
        provenance_class: "user_profile",
        compatibility_state: "requires_fresh_client",
      };
      window.__pluginContextFixture = {
        read_only: true,
        mutations_available: false,
        locations: [{ path: "/profile/.claude/plugins" }],
        catalog_summary: {
          state_counts: {
            installed_third_party: 1,
            configured_user: 12,
            unknown: 1,
          },
        },
        collision_reporting: {
          state: "candidate_only",
          duplicates: [],
          collision_risks: [],
        },
        items: [
          {
            scope: "user",
            client: "claude",
            profile: "user",
            item_type: "plugin",
            catalog_state: "installed_third_party",
            provenance_class: "third_party",
            compatibility_state: "requires_fresh_client",
            name: "demo-plugin",
            source_path: "/profile/.claude/plugins/demo-plugin",
            catalogue_metadata: {
              fields: {
                title: declared("Review tools", "title"),
                description: declared(
                  "Review the selected source. <img src=x onerror=window.catalogueInjection=true> " +
                    "x".repeat(300),
                  "description",
                ),
                trigger: declared(
                  "Only on an explicit review request",
                  "trigger",
                ),
                license: declared("MIT", "license"),
                permissions: declared(["read_files"], "permissions"),
                bundle: declared("Review tools", "bundle"),
                modification_rights: { state: "unknown", value: null },
              },
              source: {
                path,
                hash_basis: "plugin_manifest",
                sha256: "a".repeat(64),
              },
            },
            capability_states: {
              installed: "installed_layout_observed",
              discoverable: "not_tested",
              callable: "not_tested",
              body_loaded: "not_observed",
            },
          },
          ...Array.from({ length: 12 }, (_, index) => ({
            ...skill,
            name: `skill-${index}`,
            source_path: `/profile/.codex/skills/skill-${index}`,
          })),
          {
            scope: "user",
            client: "unknown",
            profile: "legacy",
            item_type: "unknown",
            name: "legacy-item",
            catalog_state: "unknown",
            source_path: "/profile/.plugins/legacy-item",
          },
        ],
      };
    });
    await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
    await expect(page).toHaveTitle(/AnisGuard/);
    const panel = page.locator("#plugin-context-inventory-panel");
    await panel.scrollIntoViewIfNeeded();
    await panel.locator("#btn-plugin-context-inventory").click();
    await panel.locator("#plugin-context-inventory-results > summary").click();
    const rows = panel.locator("#plugin-context-inventory-rows tr");
    await expect(rows).toHaveCount(14);
    await expect(panel.locator("#plugin-context-filter-summary")).toHaveText(
      "Showing 14 of 14 catalogue entries.",
    );
    await expect(panel.locator(".plugin-context-metadata ul")).toHaveCount(0);
    await expect(panel.locator("select")).toHaveCount(8);
    await expect(panel.locator("button")).toHaveCount(1);
    await panel
      .locator("#plugin-context-client-filter")
      .selectOption("codex|user");
    await panel.locator("#plugin-context-profile-filter").selectOption("user");
    await panel
      .locator("#plugin-context-source-filter")
      .selectOption("user_profile");
    await panel.locator("#plugin-context-type-filter").selectOption("skill");
    await panel
      .locator("#plugin-context-state-filter")
      .selectOption("configured_user");
    await panel
      .locator("#plugin-context-compatibility-filter")
      .selectOption("requires_fresh_client");
    await panel
      .locator("#plugin-context-license-filter")
      .selectOption("unknown");
    await panel
      .locator("#plugin-context-bundle-filter")
      .selectOption("unknown");
    await expect(rows).toHaveCount(12);
    await expect(panel.locator("#plugin-context-filter-summary")).toHaveText(
      "Showing 12 of 14 catalogue entries.",
    );
    for (const select of await panel.locator("select").all())
      await select.selectOption("");
    await panel
      .locator("#plugin-context-license-filter")
      .selectOption({ label: "MIT (declared, unverified)" });
    await panel
      .locator("#plugin-context-bundle-filter")
      .selectOption({ label: "Review tools (declared, unverified)" });
    await expect(rows).toHaveCount(1);
    const detail = rows.locator(".plugin-context-metadata");
    await detail.locator("summary").focus();
    await page.keyboard.press("Enter");
    await expect(detail).toHaveAttribute("open", "");
    await expect(detail).toContainText(
      "When to use: Only on an explicit review request",
    );
    await expect(detail).toContainText(
      "Licence: MIT · source declaration, unverified",
    );
    await expect(detail).toContainText("Modification rights: Unknown");
    await expect(detail).toContainText(
      "Permissions: read_files · source declaration, unverified",
    );
    await expect(detail).toContainText("Client discovery: not tested");
    await expect(detail).toContainText("Callable: not tested");
    await expect(detail).toContainText("Instructions loaded: not observed");
    await expect(detail).toContainText(
      "Redistribution decision: Not reviewed; no action",
    );
    await expect(detail).toContainText("plugin.json · key license");
    await expect(detail).toContainText("excerpt; see source");
    expect((await detail.boundingBox()).width).toBeGreaterThan(200);
    await expect(detail.locator("img")).toHaveCount(0);
    expect(
      await page.evaluate(() => window.catalogueInjection),
    ).toBeUndefined();
    await panel.screenshot({
      path: testInfo.outputPath(`catalogue-${name}.png`),
    });
    for (const select of await panel.locator("select").all())
      await select.selectOption("");
    await panel
      .locator("#plugin-context-source-filter")
      .selectOption("unknown");
    await expect(rows).toHaveCount(1);
    await expect(rows).toContainText("legacy-item");
    await panel
      .locator("#plugin-context-bundle-filter")
      .selectOption({ label: "Review tools (declared, unverified)" });
    await expect(rows).toContainText("No inventory candidates match");
    expect(
      await page.evaluate(() => window.__pluginContextRequests),
    ).toHaveLength(1);
    expect(errors).toEqual([]);
    const bounds = await panel.evaluate((element) => ({
      width: element.scrollWidth,
      client: element.clientWidth,
    }));
    expect(bounds.width).toBeLessThanOrEqual(bounds.client + 1);
  });
}

test("HeLa help states plain-English summary and full technical consolidation boundaries", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#card-rag .feature-card-header").click();
  const anchor = page.locator(
    '.info-icon[data-help="Hebbian spreading activation"]',
  );
  await anchor.scrollIntoViewIfNeeded();
  await anchor.click();
  const popout = page.locator("#help-popout");
  await expect(popout).toContainText("Intelligent Memory Associations");
  await expect(popout).toContainText("connects related files and topics");

  await page.locator("#help-popout-more").click();
  const technicalHelp = page.locator("#pane-help");
  await expect(technicalHelp).toHaveClass(/active/);
  await page.locator("#btn-help-tech").click();
  await page.locator("#help-research-credits > summary").click();
  await expect(technicalHelp).toContainText("HeLa-Mem");
  await expect(technicalHelp).toContainText("co-activation");
  await expect(technicalHelp).toContainText("Protected core nodes never decay");
  await expect(technicalHelp).toContainText(
    "co-activated concepts strengthen links",
  );
});

test("existing BM25 card renders native HeLa activity for the selected repository", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await page
    .locator("#active-project-select")
    .selectOption("/projects/demo-workspace");
  await page.locator("#card-rag .feature-card-header").click();

  await expect(page.locator("#rag-card-status")).toHaveText("ACTIVE · 3 NODES");
  await expect(page.locator("#rag-card-status")).toHaveClass(/status-active/);
  await expect(page.locator("#hela-repository")).toHaveText(
    "/projects/demo-workspace",
  );
  await expect(page.locator("#hela-direct-status")).toHaveText("AVAILABLE");
  await expect(page.locator("#hela-associated-status")).toHaveText(
    "LEARN MODE",
  );
  await expect(page.locator("#hela-coactivation")).toHaveText("7 retrievals");
  await expect(page.locator("#hela-graph")).toHaveText("3 nodes · 2 links");
  await expect(page.locator("#hela-hubs")).toHaveText("1 candidate");
  await expect(page.locator("#hela-lifecycle")).toHaveText(
    "2 active · 1 retired",
  );
  await expect(page.locator("#hela-review-line")).toContainText(
    "1 retirement, 2 reactivations, 1 reversal",
  );
  await expect(page.locator("#hela-review-line")).toContainText(
    "1 pending, 2 approved, 0 rejected, 1 reversed",
  );
  await expect(page.locator("#hela-native-line")).toContainText(
    "Native 1.10.0 · Day 5.1 build · Active episodes 7/12 · bytes 8438/24576 · native memory status",
  );
  await page.locator("#card-memory .feature-card-header").click();
  await expect(page.locator("#card-memory")).toContainText(
    "Run archival rotation in the reviewed deployment plan",
  );
  await expect(page.locator("#card-memory")).toContainText(
    "The reviewed Deploy Shield plan stages archival rotation on both Python and PowerShell backends",
  );
  await expect(page.locator("#card-memory")).toContainText(
    "Only legacy PowerShell /api/deploy reports rotation unavailable",
  );
  await expect(page.locator("#card-memory")).toContainText(
    "may complete recovery when a valid interrupted memory transaction is pending",
  );
  await expect(page.locator("#card-memory")).toContainText(
    "This control does not change the runtime cap",
  );
  await expect(page.locator("#slider-episodes")).toHaveValue("50");
  await expect(page.locator("#cb-rotate")).toBeChecked();
  await expect(page.locator("#slider-episodes-display")).toHaveText(
    "50 episodes",
  );
  const rotationHelp = page.locator(
    '.info-icon[data-help="Episodic Log Rotation Capacity"]',
  );
  await rotationHelp.scrollIntoViewIfNeeded();
  await rotationHelp.click();
  await expect(page.locator("#help-popout")).toContainText(
    "recent sessions the AI keeps in active memory",
  );
  await expect(page.locator("#help-popout")).toContainText("permanent archive");
  const helaRequests = await page.evaluate(() => window.__helaRequests);
  expect(helaRequests[helaRequests.length - 1]).toBe(
    "/api/hela-status?dir=%2Fprojects%2Fdemo-workspace",
  );
});

test("relevance help separates what matters from quantity and future control", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#card-context .feature-card-header").click();

  const evidenceHelp = page.locator(
    '.info-icon[data-help="Local Evidence Packet Budget"]',
  );
  await evidenceHelp.scrollIntoViewIfNeeded();
  await evidenceHelp.click();
  const popout = page.locator("#help-popout");
  await expect(popout).toContainText("Limit the amount of project evidence");
  await expect(popout).toContainText(
    "Ranking chooses relevance; this slider limits size",
  );
  await expect(popout).toContainText(
    "provisional pending real-task calibration",
  );
  await page.locator("#help-popout-close").click();
  await page.locator("#card-workflow .feature-card-header").click();

  const workflowHelp = page.locator(
    '.info-icon[data-help="Workflow Exploration Depth"]',
  );
  await workflowHelp.scrollIntoViewIfNeeded();
  await workflowHelp.click();
  await expect(popout).toContainText("Tell the AI how widely to investigate");
  await expect(popout).toContainText(
    "does not grant more permissions or automatically decide how much work each turn needs",
  );
  await expect(popout).toContainText("not a provider spending limit");

  await page.locator("#tab-help").click();
  const technicalHelp = page.locator("#pane-help");
  await expect(technicalHelp).toContainText("Relevance versus quantity");
  await expect(technicalHelp).toContainText(
    "Automatic conversation-conditioned ranking is a future controller contract",
  );
  await expect(technicalHelp).toContainText("must exclude irrelevant personal");
  await expect(technicalHelp).toContainText(
    "must not infer a hidden personality",
  );
});

async function installRadarProbe(page) {
  await page.addInitScript(() => {
    const pendingTimers = new Set();
    const listeners = new Map();
    const observers = new Set();
    const draws = { "radar-canvas": 0, "guided-radar-canvas": 0 };
    const sweeps = {};
    let callbacks = 0;
    const originalTimeout = window.setTimeout;
    const originalClear = window.clearTimeout;
    window.setTimeout = (callback, delay, ...args) => {
      const handle = originalTimeout(() => {
        pendingTimers.delete(handle);
        callbacks += 1;
        callback(...args);
      }, delay);
      pendingTimers.add(handle);
      return handle;
    };
    window.clearTimeout = (handle) => {
      pendingTimers.delete(handle);
      return originalClear(handle);
    };
    const lifecycleEvents = new Set([
      "visibilitychange",
      "anisguard:view-change",
      "anisguard:radar-signal",
      "pagehide",
      "pageshow",
    ]);
    const trackedType = (target, type) =>
      lifecycleEvents.has(type) ||
      (type === "change" && target instanceof window.MediaQueryList);
    const eventPrototype = window.EventTarget.prototype;
    const originalAdd = eventPrototype.addEventListener;
    const originalRemove = eventPrototype.removeEventListener;
    eventPrototype.addEventListener = function (type, listener, options) {
      if (trackedType(this, type)) {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type).add(listener);
      }
      return originalAdd.call(this, type, listener, options);
    };
    eventPrototype.removeEventListener = function (type, listener, options) {
      if (trackedType(this, type)) listeners.get(type)?.delete(listener);
      return originalRemove.call(this, type, listener, options);
    };
    const OriginalObserver = window.IntersectionObserver;
    window.IntersectionObserver = class extends OriginalObserver {
      constructor(callback, options) {
        super(callback, options);
        observers.add(this);
      }
      disconnect() {
        observers.delete(this);
        super.disconnect();
      }
    };
    const canvasPrototype = CanvasRenderingContext2D.prototype;
    const originalFill = canvasPrototype.fillRect;
    const originalLine = canvasPrototype.lineTo;
    const awaitingSweep = new WeakSet();
    canvasPrototype.fillRect = function (...args) {
      if (Object.hasOwn(draws, this.canvas.id)) {
        draws[this.canvas.id] += 1;
        awaitingSweep.add(this);
      }
      return originalFill.apply(this, args);
    };
    canvasPrototype.lineTo = function (x, y) {
      if (awaitingSweep.delete(this)) {
        const id = this.canvas.id;
        const angle = Math.atan2(
          y - this.canvas.height / 2,
          x - this.canvas.width / 2,
        );
        const previous = sweeps[id];
        const travel = previous
          ? (angle - previous.angle + Math.PI * 2) % (Math.PI * 2)
          : 0;
        sweeps[id] = {
          angle,
          travel: (previous?.travel || 0) + travel,
          firstAt: previous?.firstAt || window.performance.now(),
          lastAt: window.performance.now(),
        };
      }
      return originalLine.call(this, x, y);
    };
    window.__radarSnapshot = () => ({
      draws: { ...draws },
      sweeps: window.structuredClone(sweeps),
      pendingTimers: pendingTimers.size,
      callbacks,
      observers: observers.size,
      listeners: Object.fromEntries(
        [...listeners].map(([type, entries]) => [type, entries.size]),
      ),
    });
  });
}

test("radar keeps a capped visible sweep beyond seven seconds", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await installRadarProbe(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#guided-radar-canvas").scrollIntoViewIfNeeded();
  await page.waitForTimeout(7600);
  const before = await page.evaluate(() => window.__radarSnapshot());
  await page.waitForTimeout(1100);
  const after = await page.evaluate(() => window.__radarSnapshot());
  const lateDraws =
    after.draws["guided-radar-canvas"] - before.draws["guided-radar-canvas"];
  expect(lateDraws).toBeGreaterThanOrEqual(8);
  expect(lateDraws).toBeLessThanOrEqual(20);
  expect(after.draws["radar-canvas"]).toBe(0);
  expect(after.pendingTimers).toBe(1);
  const sweep = after.sweeps["guided-radar-canvas"];
  expect(sweep.travel).toBeGreaterThan(Math.PI * 2);
  expect(sweep.travel / ((sweep.lastAt - sweep.firstAt) / 1000)).toBeCloseTo(
    (Math.PI * 2) / 5,
    1,
  );
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});

test("radar does not accumulate callbacks or listeners across view switches and replacement", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await installOfflineApi(page, false, "guided");
  await installRadarProbe(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#guided-radar-canvas").scrollIntoViewIfNeeded();
  await page.waitForTimeout(1200);
  const baseline = await page.evaluate(() => window.__radarSnapshot());
  for (let cycle = 0; cycle < 12; cycle += 1) {
    const view = cycle % 2 === 0 ? "advanced" : "guided";
    const id = view === "guided" ? "guided-radar-canvas" : "radar-canvas";
    await page.evaluate(
      ({ selectedView, canvasId }) => {
        document.getElementById(`view-${selectedView}`).click();
        // RadarSweep is a top-level class in the page's classic script.
        // eslint-disable-next-line no-undef
        new RadarSweep(canvasId);
        document.dispatchEvent(
          new window.CustomEvent("anisguard:radar-signal", {
            detail: { type: "health", attentionCount: 1 },
          }),
        );
      },
      { selectedView: view, canvasId: id },
    );
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
    await page.waitForTimeout(100);
    const current = await page.evaluate(() => window.__radarSnapshot());
    expect(current.pendingTimers).toBeLessThanOrEqual(1);
    expect(current.listeners).toEqual(baseline.listeners);
    expect(current.observers).toBe(baseline.observers);
  }
  const before = await page.evaluate(() => window.__radarSnapshot());
  await page.waitForTimeout(1100);
  const after = await page.evaluate(() => window.__radarSnapshot());
  expect(after.callbacks - before.callbacks).toBeGreaterThanOrEqual(8);
  expect(after.callbacks - before.callbacks).toBeLessThanOrEqual(20);
  expect(after.draws["radar-canvas"] - before.draws["radar-canvas"]).toBe(0);
  expect(after.pendingTimers).toBe(1);
  await expect(page.locator("#guided-radar-status")).toHaveText(
    "HEALTH · 1 ATTENTION",
  );
});

test("radar suspends offscreen, hidden, reduced-motion and cached-page lifecycles", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await installRadarProbe(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#guided-radar-canvas").scrollIntoViewIfNeeded();
  await page.waitForTimeout(1200);
  const expectIdle = async () => {
    // The browser reports these changes with its next redraw, which a busy machine
    // can delay past any fixed wait. Stopping clears the timer and draws the final
    // still frame in one step, so nothing may be drawn once the timer is gone.
    await expect
      .poll(() => page.evaluate(() => window.__radarSnapshot().pendingTimers))
      .toBe(0);
    const before = await page.evaluate(() => window.__radarSnapshot());
    await page.waitForTimeout(400);
    const after = await page.evaluate(() => window.__radarSnapshot());
    expect(after.draws).toEqual(before.draws);
    expect(after.callbacks).toBe(before.callbacks);
    expect(after.pendingTimers).toBe(0);
  };
  const expectResumed = async () => {
    const before = await page.evaluate(() => window.__radarSnapshot());
    await expect
      .poll(async () => {
        const after = await page.evaluate(() => window.__radarSnapshot());
        return (
          after.draws["guided-radar-canvas"] -
          before.draws["guided-radar-canvas"]
        );
      })
      .toBeGreaterThanOrEqual(3);
  };
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expectIdle();
  await page.locator("#guided-radar-canvas").scrollIntoViewIfNeeded();
  await expectResumed();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expectIdle();
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expectResumed();
  // Synthetic lifecycle events exercise the BFCache contract without assuming
  // this local file URL is eligible for the browser's navigation cache.
  await page.evaluate(() => {
    window.dispatchEvent(
      new window.PageTransitionEvent("pagehide", { persisted: true }),
    );
  });
  await expectIdle();
  await page.evaluate(() => {
    window.dispatchEvent(
      new window.PageTransitionEvent("pageshow", { persisted: true }),
    );
  });
  await expectResumed();
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new window.Event("visibilitychange"));
  });
  await expectIdle();
  await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new window.Event("visibilitychange"));
  });
  await expectResumed();
});

test("radar repository contacts remain stable across repeated scans", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#radar-canvas")).toHaveAttribute(
    "data-contact-signature",
    /.+/,
  );
  const firstSignature = await page
    .locator("#radar-canvas")
    .getAttribute("data-contact-signature");
  expect(firstSignature).toBeTruthy();

  await page.locator("#btn-scan").click();
  await expect(page.locator("#radar-canvas")).toHaveAttribute(
    "data-contact-signature",
    firstSignature,
  );
});

test("help remains beside its icon after scrolling both UI sections", async ({
  page,
}) => {
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();

  const first = await expectHelpBeside(page, "MCP Client Adapter");
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          Math.max(
            document.body.scrollHeight,
            document.documentElement.scrollHeight,
          ) - window.innerHeight,
      ),
    )
    .toBeGreaterThan(0);
  const scrollYBefore = await page.evaluate(() => window.scrollY);
  await page.evaluate(() => window.scrollBy(0, 80));
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(scrollYBefore);
  const afterScroll = await first.popout.boundingBox();
  expect(afterScroll).not.toBeNull();
  await expect
    .poll(() =>
      page.evaluate(() => {
        const anchor = document.querySelector(
          '.info-icon[aria-expanded="true"]',
        );
        const popout = document.querySelector("#help-popout");
        const anchorRect = anchor.getBoundingClientRect();
        const popoutRect = popout.getBoundingClientRect();
        const arrowY = Number.parseFloat(
          getComputedStyle(popout).getPropertyValue("--arrow-y"),
        );
        return Math.abs(
          anchorRect.top + anchorRect.height / 2 - (popoutRect.top + arrowY),
        );
      }),
    )
    .toBeLessThan(20);

  await page.locator("#help-popout-close").click();
  await page.locator("#card-antigravity .feature-card-header").click();
  await expectHelpBeside(page, "Allow Antigravity AI credit overages");
});

test("the display remains useful while the longer controls scroll", async ({
  page,
}) => {
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();
  await page.locator("#runtime-adapter-panel").scrollIntoViewIfNeeded();

  const display = await page.locator(".display-panel").boundingBox();
  const screen = await page.locator(".crt-screen").boundingBox();
  expect(display).not.toBeNull();
  expect(screen).not.toBeNull();
  // The chassis has a subtle perspective tilt, so its projected top can sit
  // slightly above the raw sticky offset while the screen remains visible.
  expect(display.y).toBeGreaterThanOrEqual(-60);
  expect(display.y).toBeLessThan(40);
  expect(screen.height).toBeGreaterThan(350);
});

test("expanded feature cards preserve the aligned 9-row panel rhythm", async ({
  page,
}) => {
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();
  const collapsedRows = await page
    .locator(".feature-card")
    .evaluateAll((cards) => {
      const grouped = new Map();
      cards.forEach((card) => {
        const rect = card.getBoundingClientRect();
        const row = grouped.get(card.offsetTop) || [];
        row.push({ id: card.id, left: rect.left, right: rect.right });
        grouped.set(card.offsetTop, row);
      });
      return [...grouped.values()];
    });
  expect(collapsedRows).toHaveLength(9);
  for (const row of collapsedRows) {
    row.sort((a, b) => a.left - b.left);
    for (let index = 1; index < row.length; index += 1) {
      expect(row[index].left).toBeGreaterThan(row[index - 1].right);
    }
  }

  await page.locator(".feature-card-header").evaluateAll((headers) => {
    headers.forEach((header) => header.click());
  });

  const rows = await page.locator(".feature-card").evaluateAll((cards) => {
    const grouped = new Map();
    cards.forEach((card) => {
      const rect = card.getBoundingClientRect();
      const row = grouped.get(card.offsetTop) || [];
      row.push({
        id: card.id,
        left: rect.left,
        right: rect.right,
        height: card.offsetHeight,
      });
      grouped.set(card.offsetTop, row);
    });
    return [...grouped.values()];
  });

  expect(rows).toHaveLength(9);
  expect(rows.flat().map((card) => card.id)).toContain("card-project-map");
  for (const row of rows) {
    row.sort((a, b) => a.left - b.left);
    const heights = row.map((card) => card.height);
    expect(Math.max(...heights) - Math.min(...heights)).toBeLessThanOrEqual(2);
    if (row.length === 2) {
      const widths = row.map((card) => card.right - card.left);
      expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(2);
    }
    for (let index = 0; index < row.length; index += 1) {
      expect(row[index].height).toBeGreaterThan(80);
      if (index > 0) {
        expect(row[index].left).toBeGreaterThan(row[index - 1].right);
      }
    }
  }
  const widthCheck = await page.evaluate(() => {
    const workflow = document
      .getElementById("card-workflow")
      .getBoundingClientRect().width;
    const context = document
      .getElementById("card-context")
      .getBoundingClientRect().width;
    return { workflow, context };
  });
  expect(
    Math.abs(widthCheck.workflow - widthCheck.context),
  ).toBeLessThanOrEqual(2);
});

test("all main feature sections are keyboard-operable at constrained sizes", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const viewports = [
    { width: 1280, height: 900 },
    { width: 800, height: 520 },
    { width: 390, height: 780 },
  ];

  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#view-advanced").click();
  const headers = page.locator("#advanced-suite .feature-card-header");
  await expect(headers).toHaveCount(11);

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    const interactionIndexes =
      viewport.width === 1280 ? [...Array(11).keys()] : [0, 10];

    for (const index of interactionIndexes) {
      const header = headers.nth(index);
      const controlsId = await header.getAttribute("aria-controls");
      expect(await header.evaluate((element) => element.tagName)).toBe(
        "BUTTON",
      );
      expect(controlsId).toBeTruthy();
      await expect(page.locator(`#${controlsId}`)).toBeAttached();
      await expect(header).toHaveAttribute("aria-expanded", "false");

      await header.focus();
      await page.keyboard.press("Enter");
      await expect(header).toHaveAttribute("aria-expanded", "true");
      await expect(page.locator(`#${controlsId}`)).toBeVisible();
      await page.keyboard.press("Space");
      await expect(header).toHaveAttribute("aria-expanded", "false");
      await expect(page.locator(`#${controlsId}`)).toBeHidden();
    }

    await headers.first().focus();
    for (let index = 0; index < 11; index += 1) {
      await expect(headers.nth(index)).toBeFocused();
      if (index === 1) {
        expect(
          await headers
            .nth(index)
            .evaluate((element) => getComputedStyle(element).outlineStyle),
        ).toBe("solid");
      }
      if (index < 10) await page.keyboard.press("Tab");
    }
  }
});

test("context estimate follows the selected target and states its limits", async ({
  page,
}) => {
  await installOfflineApi(page, true);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects/demo-workspace");
  await page.locator("#btn-scan").click();
  await page
    .locator("#active-project-select")
    .selectOption("/projects/demo-workspace");

  await expect
    .poll(() => page.evaluate(() => window.__telemetryUrls))
    .toContain("/api/telemetry?dir=%2Fprojects%2Fdemo-workspace");
  await expect(page.locator("#context-measured-repo")).toHaveText(
    "demo-workspace",
  );
  await expect(page.locator("#tokens-saved-val")).toHaveText("≤5.6K est.");
  await expect(page.locator("#context-delta-estimate")).toHaveText(
    "0–11.8K est.",
  );
  await expect(
    page
      .locator("#card-context .feature-note")
      .filter({ hasText: "Possible reduction begins at zero" }),
  ).toContainText("Possible reduction begins at zero");
});

test("overlapping scans and refresh share one estimate and publish only the latest scan", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.addInitScript(() => {
    window.__holdInitialProjectReads = true;
    window.__scanCompletions = [];
    document.addEventListener("anisguard:scan-complete", ({ detail }) => {
      const names = (detail.repos || []).map((repo) => repo.name);
      window.__scanCompletions.push(
        ...names.filter((name) =>
          ["demo-workspace", "older-status", "newer-scan"].includes(name),
        ),
      );
    });
  });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__releaseWorkflowRead)))
    .toBe(true);
  await expect(page.locator("#active-project-select")).toHaveValue(
    "/projects/anisguard",
  );
  expect(await page.evaluate(() => window.__telemetryUrls)).toEqual([]);

  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__releaseTelemetryRead)))
    .toBe(true);
  await page.locator("#btn-active-project-refresh").click();

  await page.evaluate(() => window.__releaseWorkflowRead());
  await expect(page.locator("#workflow-card-status")).toHaveText(
    "CONTRACT LOADED",
  );
  await page.locator("#btn-active-project-refresh").click();
  await page.evaluate(() => {
    const fetch = window.fetch;
    let statusReads = 0;
    window.fetch = (url, options) => {
      const path = new window.URL(url, window.location.href);
      const folder = path.searchParams.get("dir");
      if (path.pathname === "/api/status" && ++statusReads === 2) {
        return new Promise((_resolve, reject) => {
          window.__releaseOldStatusError = () =>
            reject(new Error("Superseded status failure"));
        });
      }
      if (
        path.pathname === "/api/status" ||
        folder === "/projects/newer-scan"
      ) {
        const name =
          path.pathname === "/api/status" ? "older-status" : "newer-scan";
        return Promise.resolve(
          window.Response.json({
            repos: [{ name, path: `/projects/${name}` }],
          }),
        );
      }
      if (folder === "/projects/older-http-error") {
        return new Promise((resolve) => {
          window.__releaseOldHttpError = () =>
            resolve({
              ok: false,
              async json() {
                window.__oldHttpBodyRead = true;
                return { error: "Superseded HTTP failure" };
              },
            });
        });
      }
      if (folder === "/projects/older-network-error") {
        return new Promise((_resolve, reject) => {
          window.__releaseOldNetworkError = () =>
            reject(new Error("Superseded network failure"));
        });
      }
      return fetch(url, options);
    };
  });
  await page.locator("#card-vscode .feature-card-header").click();
  await page.locator("#btn-optimize").click();
  await page.locator("#deployment-review-apply").click();
  await expect(
    page.locator(
      '#active-project-select option[value="/projects/older-status"]',
    ),
  ).toHaveCount(1);
  await page.locator("#btn-optimize").click();
  await page.locator("#deployment-review-apply").click();
  await page.waitForFunction(() => Boolean(window.__releaseOldStatusError));

  await page.locator("#target-dir-input").fill("/projects/older-http-error");
  await page.locator("#btn-scan").click();
  await page.waitForFunction(() => Boolean(window.__releaseOldHttpError));
  await page.locator("#target-dir-input").fill("/projects/older-network-error");
  await page.locator("#btn-scan").click();
  await page.waitForFunction(() => Boolean(window.__releaseOldNetworkError));

  await page.locator("#target-dir-input").fill("/projects/newer-scan");
  await page.locator("#btn-scan").click();
  await expect(
    page.locator('#active-project-select option[value="/projects/newer-scan"]'),
  ).toHaveCount(1);
  await page.evaluate(() => window.__releaseTelemetryRead());

  await expect(page.locator("#terminal-output")).toContainText(
    "Scan complete.",
  );
  await expect(page.locator("#context-measured-repo")).toHaveText("anisguard");
  await page.evaluate(() => {
    window.__releaseOldHttpError();
    window.__releaseOldNetworkError();
    window.__releaseOldStatusError();
  });
  await page.waitForFunction(() => window.__oldHttpBodyRead === true);
  await expect(page.locator("#terminal-output")).not.toContainText(
    /Superseded HTTP failure|Could not scan local directories|Failed to reach local loopback daemon/,
  );
  expect(await page.evaluate(() => window.__scanCompletions)).toEqual([
    "newer-scan",
  ]);
  expect(await page.evaluate(() => window.__telemetryUrls)).toEqual([
    "/api/telemetry?dir=%2Fprojects%2Fanisguard",
  ]);
  expect(
    await page.evaluate(() =>
      window.__readRequests.filter((url) =>
        url.startsWith("/api/workflow-contract?"),
      ),
    ),
  ).toEqual(["/api/workflow-contract?dir=%2Fprojects%2Fanisguard"]);
});

test("VS Code Optimize submits every visible optimizer switch", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page.locator("#card-vscode .feature-card-header").click();
  const policyNote = page.locator("#vscode-optimizer-policy-note");
  await expect(policyNote).toContainText(
    "exact per-key before-and-after review",
  );
  await expect(policyNote).toContainText("**/docs");
  await expect(policyNote).toContainText("chat.useNestedAgentsMdFiles");
  await expect(policyNote).toContainText(
    "github.copilot.nextEditSuggestions.enabled",
  );
  await expect(policyNote).toContainText("Named profiles and arbitrary forks");
  await page.locator('label[for="cb-wsindex"]').click();
  await page.locator('label[for="cb-watchers"]').click();
  await page.locator('label[for="cb-telemetry"]').click();
  await page.locator('label[for="autocomplete-checkbox"]').click();
  await page.locator("#btn-optimize").click();
  await expect(page.locator("#deployment-review-title")).toHaveText(
    "Review editor optimizer effects",
  );
  await expect(page.locator("#deployment-review-scope")).toContainText(
    "No exact per-profile key diff",
  );
  await expect(page.locator("#deployment-review-content")).toContainText(
    "github.copilot.nextEditSuggestions.enabled",
  );
  await page.locator("#deployment-review-apply").click();
  await expect(page.locator("#deployment-review")).not.toBeVisible();
  await expect
    .poll(() => page.evaluate(() => window.__optimizerRequests.at(-1)))
    .toEqual({
      enableCompletions: false,
      config: {
        "cb-wsindex": false,
        "cb-localindex": true,
        "cb-watchers": false,
        "cb-symlinks": true,
        "cb-telemetry": false,
      },
    });
  expect(pageErrors).toEqual([]);
});

test("optimizer disclosure can be canceled before profile changes", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#btn-optimize").click();
  await expect(page.locator("#deployment-review")).toBeVisible();
  await expect(page.locator("#deployment-review-content")).toContainText(
    "exact per-key",
  );
  await page.locator("#deployment-review-cancel").click();
  await expect(page.locator("#deployment-review")).not.toBeVisible();
  expect(await page.evaluate(() => window.__optimizerRequests)).toEqual([]);
});

test("workflow depth loads generated presets and saves real overrides independently", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await expect(page.locator("#workflow-card-status")).toHaveText(
    "CONTRACT LOADED",
  );
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("50");
  await expect(page.locator("#workflow-depth-display")).toContainText(
    "BALANCED",
  );
  await expect(page.locator(".workflow-preset-button")).toHaveCount(5);
  await expect(page.locator("#slider-context")).toHaveValue("20");

  await page.locator("#card-workflow .feature-card-header").click();
  await page.getByRole("button", { name: "RESEARCH", exact: true }).click();
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("90");
  await expect(page.locator("#cb-reasoning")).toBeChecked();
  await expect(page.locator("#slider-context")).toHaveValue("20");
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 90, overrides: {} } });

  await page.locator("#workflow-profile-overrides summary").click();
  await expect(
    page.locator("#workflow-profile-overrides .workflow-advanced-control"),
  ).toHaveCount(9);
  const branchesToggle = page.locator(
    '[data-workflow-override="query_branches"]',
  );
  const branchesInput = page.locator(
    '[data-workflow-control="query_branches"]',
  );
  await branchesToggle.check();
  await branchesInput.fill("9");
  await branchesInput.press("Tab");
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({
      workflow: { depth: 90, overrides: { query_branches: 9 } },
    });

  await page.getByRole("button", { name: "BALANCED", exact: true }).click();
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("50");
  await expect(branchesToggle).not.toBeChecked();
  await expect(branchesInput).toBeDisabled();
  await expect(branchesInput).toHaveValue("3");
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 50, overrides: {} } });

  await branchesToggle.check();
  await branchesInput.fill("7");
  await branchesInput.press("Tab");
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({
      workflow: { depth: 50, overrides: { query_branches: 7 } },
    });

  await page.locator('label[for="cb-reasoning"]').click();
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("70");
  await expect(branchesToggle).not.toBeChecked();
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 70, overrides: {} } });
  await page.locator('label[for="cb-reasoning"]').click();
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("30");
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 30 } });
});

test("workflow override edits survive a delayed post-save contract refresh", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await expect(page.locator("#workflow-card-status")).toHaveText(
    "CONTRACT LOADED",
  );
  await page.locator("#card-workflow .feature-card-header").click();
  await page.getByRole("button", { name: "RESEARCH", exact: true }).click();
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 90, overrides: {} } });

  await page.locator("#workflow-profile-overrides summary").click();
  await page.evaluate(() => {
    const original = window.fetch;
    window.__releaseWorkflowRefreshes = [];
    window.__restoreWorkflowFetch = () => {
      window.fetch = original;
    };
    window.fetch = async (url, options) => {
      if (String(url).includes("/api/workflow-contract")) {
        const response = await original(url, options);
        return new Promise((resolve) => {
          window.__releaseWorkflowRefreshes.push(() => resolve(response));
        });
      }
      return original(url, options);
    };
  });

  const branchesToggle = page.locator(
    '[data-workflow-override="query_branches"]',
  );
  const branchesInput = page.locator(
    '[data-workflow-control="query_branches"]',
  );
  await branchesToggle.check();
  await expect
    .poll(() =>
      page.evaluate(() => window.__releaseWorkflowRefreshes.length > 0),
    )
    .toBe(true);

  await branchesInput.focus();
  await page.evaluate(() => {
    const input = document.querySelector(
      '[data-workflow-control="query_branches"]',
    );
    window.__branchesInputRef = input;
    input.value = "9";
  });
  await page.evaluate(() => {
    window.__restoreWorkflowFetch();
    while (window.__releaseWorkflowRefreshes.length) {
      window.__releaseWorkflowRefreshes.shift()();
    }
  });
  await expect(branchesInput).toHaveValue("9");
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          document.querySelector('[data-workflow-control="query_branches"]') ===
          window.__branchesInputRef,
      ),
    )
    .toBe(true);
  await branchesInput.dispatchEvent("change");

  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({
      workflow: { depth: 90, overrides: { query_branches: 9 } },
    });
});

test("Codex auto-compaction remains host-default until a developer saves an experiment", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page.locator("#card-workflow .feature-card-header").click();
  await page.locator("#codex-context-panel summary").click();
  await expect(page.locator("#codex-context-mode")).toHaveValue("host_default");
  await expect(page.locator("#codex-context-token-limit")).toBeDisabled();
  await expect(page.locator("#codex-context-status")).toHaveText(
    "NOT SAVED · REPOSITORY NOT APPLIED · CLIENT NOT TESTED",
  );

  await page.locator("#codex-context-mode").selectOption("custom_threshold");
  await page.locator("#codex-context-token-limit").fill("200000");
  await page.locator("#codex-context-scope").selectOption("body_after_prefix");
  await page.locator("#btn-save-codex-context").click();

  await expect
    .poll(() => page.evaluate(() => window.__codexContextRequests.at(-1)))
    .toEqual({
      codex_context: {
        schema_version: 1,
        mode: "custom_threshold",
        token_limit: 200000,
        scope: "body_after_prefix",
      },
    });
  await expect(page.locator("#codex-context-status")).toHaveText(
    "SAVED · REPOSITORY NOT APPLIED · CLIENT NOT TESTED",
  );
  await expect(page.locator("#codex-context-snippet")).toContainText(
    "model_auto_compact_token_limit = 200000",
  );
});

test("workflow preference survives reopen without becoming applied or running evidence", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page.locator("#card-workflow .feature-card-header").click();
  await page.getByRole("button", { name: "RESEARCH", exact: true }).click();
  await expect
    .poll(() => page.evaluate(() => window.__workflowRequests.at(-1)))
    .toMatchObject({ workflow: { depth: 90, overrides: {} } });

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("90");
  await expect(page.locator("#workflow-preference-status")).toHaveText("SAVED");
  await expect(page.locator("#workflow-config-status")).toHaveText("MISSING");
  await expect(page.locator("#workflow-runtime-status")).toHaveText(
    "NOT CHECKED FOR CURRENT PROJECT",
  );
  await expect(page.locator("#workflow-client-status")).toHaveText(
    "NOT TESTED REQUIRES FRESH CLIENT / NOT TESTED",
  );
});

test("global context keeps host invocation separate from native policy evidence", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page.locator("#card-memory .feature-card-header").click();
  await page.locator("#global-context-settings > summary").click();
  await expect(page.locator("#global-context-mode")).toHaveValue("on_demand");
  await expect(page.locator("#global-context-config-status")).toHaveText(
    "MATCHES SAVED PREFERENCE",
  );
  await expect(page.locator("#global-context-instruction-status")).toHaveText(
    "CURRENT GENERATED BLOCK",
  );
  await expect(page.locator("#global-context-native-status")).toHaveText(
    "NOT OBSERVED BY HTTP BACKEND / NOT TESTED",
  );
  await expect(page.locator("#global-context-host-status")).toHaveText(
    "INSTRUCTION GUIDED UNVERIFIED",
  );
  await expect(page.locator("#global-context-client-status")).toHaveText(
    "NOT TESTED REQUIRES FRESH CLIENT / NOT TESTED",
  );

  await page.locator("#global-context-mode").selectOption("session_bootstrap");
  await expect
    .poll(() => page.evaluate(() => window.__globalContextRequests.at(-1)))
    .toEqual({
      global_context: { schema_version: 1, mode: "session_bootstrap" },
    });
  await expect(page.locator("#global-context-preference-status")).toHaveText(
    "SAVED",
  );
  await expect(page.locator("#global-context-config-status")).toHaveText(
    "NOT YET REDEPLOYED",
  );
  await expect(page.locator("#global-context-instruction-status")).toHaveText(
    "NOT YET REDEPLOYED",
  );
});

test("platform route view separates fallback target from execution host", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#backend-capability-summary")).toHaveText(
    "POWERSHELL FALLBACK · LINUX",
  );
  await expect(page.locator("#backend-capability-scope")).toContainText(
    "Target: windows",
  );
  await expect(page.locator("#backend-capability-scope")).toContainText(
    "not client loading or behavior acceptance",
  );
  const samplingRoute = page
    .locator("#backend-capability-list li")
    .filter({ hasText: "Conversation sampling" });
  await expect(samplingRoute).toContainText(
    "unavailable on powershell fallback",
  );
  const retrievalRoute = page
    .locator("#backend-capability-list li")
    .filter({ hasText: "Live retrieval transactions" });
  await expect(retrievalRoute).toContainText("partial requires python helper");
});

test("removed agent-launch card stays absent from the console without runtime errors", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page.locator("#target-dir-input").fill("/projects/demo-workspace");
  await page.locator("#btn-scan").click();
  await page
    .locator("#active-project-select")
    .selectOption("/projects/demo-workspace");

  await expect(page.locator("#card-agent-launch")).toHaveCount(0);
  await expect(page.locator("#agent-launch-card-status")).toHaveCount(0);
  expect(await page.evaluate(() => window.__agentLaunchRequests)).toEqual([]);
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("removed working-frontier card stays absent from the console on project scans", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);

  await expect(page.locator("#card-working-frontier")).toHaveCount(0);
  await expect(page.locator("#working-frontier-card-status")).toHaveCount(0);
  expect(await page.evaluate(() => window.__workingFrontierRequests)).toEqual(
    [],
  );
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("removed working-frontier card remains error-free even with stale ledger payloads", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await installOfflineApi(
    page,
    false,
    "advanced",
    {
      state: "contradictory_stale",
      current_task: "T705",
      conflicting_completed_tasks: ["T704"],
      frontier_guidance_usable: false,
      reason:
        "Active frontier guidance references task(s) the canonical ledger marks done: T704.",
    },
    false,
  );
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();

  await expect(page.locator("#card-working-frontier")).toHaveCount(0);
  await expect(page.locator("#working-frontier-card-status")).toHaveCount(0);
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("conversation continuity renders paired evidence and copies a bounded packet", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  await page
    .locator("#active-project-select")
    .selectOption("/projects/demo-workspace");
  await page.locator("#card-context .feature-card-header").click();

  const panel = page.locator("#conversation-context-details");
  await panel.locator("summary").click();
  await panel.scrollIntoViewIfNeeded();
  await expect(page.locator("#conversation-context-scope")).toHaveText(
    "/projects/demo-workspace",
  );
  await page
    .locator("#conversation-context-query")
    .fill("continuity ontology decisions and open loops");
  await page.locator("#btn-conversation-context-sample").click();

  await expect(page.locator("#conversation-context-status")).toHaveText(
    "READY",
  );
  await expect(page.locator("#conversation-context-sources")).toHaveText(
    "20 CODEX / 4 ANTIGRAVITY · 37 FOUND",
  );
  await expect(page.locator("#conversation-context-packet")).toHaveText(
    "4 SECTIONS · 8.0 KIB",
  );
  await expect(page.locator("#conversation-context-backend")).toHaveText(
    "AVAILABLE READ ONLY",
  );
  await expect(page.locator("#conversation-context-host")).toHaveText(
    "EXPLICIT ONLY",
  );
  await expect(page.locator("#conversation-context-client")).toHaveText(
    "PENDING ACCEPTANCE",
  );
  await expect(page.locator(".conversation-context-result")).toHaveCount(4);
  await expect(page.locator("#conversation-context-results")).toContainText(
    "Keep the continuity path relevant and bounded.",
  );
  await expect(page.locator("#conversation-context-results")).toContainText(
    "The Antigravity outcome remains historical evidence.",
  );
  await expect(page.locator("#btn-conversation-context-copy")).toBeEnabled();

  await page.locator("#btn-conversation-context-copy").click();
  await expect(page.locator("#conversation-context-summary")).toContainText(
    "COPIED",
  );
  const copied = await page.evaluate(() => window.__copiedConversationContext);
  expect(copied).toContain("Repository: /projects/demo-workspace");
  expect(copied).toContain("codex user_request");
  expect(copied).toContain("antigravity assistant_outcome");
  expect(copied).not.toContain("query_sha256");

  const requests = await page.evaluate(
    () => window.__conversationContextRequests,
  );
  expect(requests).toEqual([
    {
      url: "/api/conversation-context/sample",
      body: {
        repo_scope: "/projects/demo-workspace",
        query: "continuity ontology decisions and open loops",
      },
    },
  ]);
  const geometry = await panel.evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.clientWidth + 1);
  await page.setViewportSize({ width: 390, height: 844 });
  await panel.scrollIntoViewIfNeeded();
  const narrowGeometry = await page
    .locator("#conversation-context-results")
    .evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
  expect(narrowGeometry.scrollWidth).toBeLessThanOrEqual(
    narrowGeometry.clientWidth + 1,
  );
});

test("Advanced is the default view while Guided Setup toggle remains visible", async ({
  page,
}) => {
  await installOfflineApi(page, false, null);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await expect(page.locator("#guided-journey")).toBeHidden();
  await expect(page.locator("#view-guided")).toBeVisible();
  await expect(page.locator("#view-guided")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await expect(page.locator("#view-advanced")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator("#advanced-console")).toBeVisible();
  await expect(page.locator("#advanced-suite")).toBeVisible();
  const featureToggles = page.locator(
    '#advanced-suite .feature-toggle input[type="checkbox"]',
  );
  await expect(featureToggles.first()).toBeEnabled();
  await expect(featureToggles.and(page.locator(":disabled"))).toHaveCount(0);

  const writesAfterSwitch = await page.evaluate(() => ({
    workflow: window.__workflowRequests.length,
    evidence: window.__localPreferenceRequests.length,
    runtime: window.__runtimeRequests.length,
    hooks: window.__hookRequests.length,
  }));
  expect(writesAfterSwitch).toEqual({
    workflow: 0,
    evidence: 0,
    runtime: 0,
    hooks: 0,
  });

  await expect
    .poll(() =>
      page.evaluate(() => window.localStorage.getItem("anisguard_active_view")),
    )
    .toBe("advanced");
});

test("Guided completes the same depth, evidence, continuity, and confirmed launch journey", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#guided-depth-state")).toHaveText(
    "REVIEW CHOICES",
  );

  await page
    .locator("#guided-workspace-input")
    .fill("/projects/demo-workspace");
  await page.locator("#btn-guided-workspace").click();
  await expect(page.locator("#guided-workspace-state")).toHaveText("CONFIRMED");
  await expect(page.locator("#guided-persistent-scope")).toHaveText(
    "/projects/demo-workspace",
  );
  await expect(page.locator("#guided-health-continuity")).toHaveText(
    "24 SOURCES · NOT SAMPLED",
  );
  await expect(page.locator("#guided-health-memory")).toHaveText(
    "3/3 REPO · 3/3 GLOBAL · GENESIS NOT REPORTED",
  );
  await expect(page.locator("#guided-health-usage")).toHaveText(
    "64.0K / 256.0K",
  );
  await expect(page.locator("#guided-health-usage")).toHaveAttribute(
    "title",
    /Cumulative session input: 1\.2M; 75\.0% cached/,
  );
  await expect(page.locator("#guided-health-boundary")).toContainText(
    "a high cached share does not measure useful recall",
  );
  await expect(page.locator("#guided-health-boundary")).toContainText(
    "not billing or proof of savings",
  );
  await expect(page.locator("#guided-radar-status")).toHaveText(
    "HEALTH · 1 ATTENTION",
  );
  await expect(page.locator("#guided-radar-canvas")).toHaveAttribute(
    "data-track-kind",
    "ship",
  );

  await page.locator("#guided-evidence-slider").evaluate((element) => {
    element.value = "37";
    element.dispatchEvent(new window.Event("input", { bubbles: true }));
    element.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await page.locator('.guided-choice[data-profile-id="research"]').click();
  await expect(page.locator("#guided-evidence-slider")).toHaveValue("37");
  await expect(page.locator("#guided-depth-independence")).toHaveText(
    "Depth changed; evidence stayed at 37%.",
  );
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("90");
  await expect(page.locator("#slider-context")).toHaveValue("37");

  await page
    .locator("#guided-continuity-query")
    .fill("Continue the verified T609 work");
  await page.locator("#btn-guided-continuity").click();
  await expect(page.locator("#guided-continuity-summary")).toContainText(
    "4 relevant section(s), 8,192 bytes",
  );
  await expect(page.locator("#guided-health-continuity")).toHaveText(
    "4 SECTIONS · 8,192 BYTES",
  );
  await expect(page.locator("#guided-radar-status")).toHaveText(
    "CONTEXT DIVE · 4",
  );
  await expect(page.locator("#guided-radar-canvas")).toHaveAttribute(
    "data-track-kind",
    "submarine",
  );

  await page.locator("#btn-guided-keep-choices").click();
  await page.locator("#btn-guided-launch-preview").click();
  await expect(page.locator("#guided-client-state")).toHaveText(
    "PREVIEW READY",
  );
  await expect(page.locator("#guided-launch-command")).toContainText(
    "client-launch-offline-test",
  );
  await expect(page.locator("#guided-launch-command")).toContainText(
    '"shell": false',
  );
  await expect(page.locator("#guided-launch-command")).toContainText(
    '"ELECTRON_RUN_AS_NODE"',
  );
  await expect(page.locator("#guided-radar-status")).toHaveText(
    "LAUNCH VECTOR · READY",
  );
  await expect(page.locator("#guided-radar-canvas")).toHaveAttribute(
    "data-track-kind",
    "vector",
  );
  await page.locator("#guided-launch-ack").check();
  await expect(page.locator("#btn-guided-launch")).toBeEnabled();
  await page.locator("#btn-guided-launch").click();
  await expect(page.locator("#guided-client-state")).toHaveText(
    "OPENED · VERIFY",
  );
  await expect(page.locator("#guided-ready-title")).toContainText(
    "Check the connection in your new chat",
  );
  await expect(page.locator("#guided-radar-status")).toHaveText(
    "CLIENT · OUTBOUND",
  );
  await expect(page.locator("#guided-radar-canvas")).toHaveAttribute(
    "data-track-kind",
    "rocket",
  );
  await page
    .locator("#guided-step-client")
    .screenshot({ path: test.info().outputPath("guided-client.png") });

  const evidence = await page.evaluate(() => ({
    workflow: window.__workflowRequests.at(-1),
    local: window.__localPreferenceRequests.at(-1),
    continuity: window.__conversationContextRequests.at(-1),
    guided: window.__guidedRequests,
  }));
  expect(evidence.workflow.workflow.depth).toBe(90);
  expect(evidence.local).toEqual({ "slider-context": "37" });
  expect(evidence.continuity.body).toEqual({
    repo_scope: "/projects/demo-workspace",
    query: "Continue the verified T609 work",
  });
  expect(
    evidence.guided.filter((entry) => entry.url.includes("context-health")),
  ).toHaveLength(1);
  expect(evidence.guided.at(-1)).toMatchObject({
    url: "/api/client-launch/launch",
    method: "POST",
    body: {
      preview_id: "client-launch-offline-test",
      confirmation: true,
    },
  });
});

const sourceMapConsoleUrl = "http://source-map-console.test/";

async function installSourceMapConsole(page) {
  await installOfflineApi(page, false, null);
  await page.route(`${sourceMapConsoleUrl}**`, async (route) => {
    const pathname = new globalThis.URL(route.request().url()).pathname;
    const asset = pathname === "/" ? "index.html" : pathname.slice(1);
    if (
      !/^(?:[\w.-]+\.(?:html|css|js|png)|modules\/[\w.-]+\.js|fonts\/[\w.-]+\.woff2|vendor\/gitdiagram\/source-map-viewer\.js)$/.test(
        asset,
      )
    )
      return route.abort();
    return route.fulfill({ path: path.join(process.cwd(), "ui", asset) });
  });
  await page.route("https://fonts.googleapis.com/**", (route) => route.abort());
}

async function expectOpenedSourceMap(page, scope, openCount = 1) {
  const dialog = page.getByRole("dialog", {
    name: "Explore project connections",
  });
  await expect(dialog.locator(".sm-repo")).toHaveText(scope);
  await expect(dialog.locator(".sm-message")).toContainText(
    "No saved map exists for this source scope",
  );
  const reads = await page.evaluate(() =>
    window.__readRequests.filter((url) => url.startsWith("/api/project-flow?")),
  );
  expect(reads).toHaveLength(openCount);
  for (const read of reads) {
    const params = new globalThis.URL(read, sourceMapConsoleUrl).searchParams;
    expect(params.get("dir")).toBe(scope);
    expect(params.get("selection")).toBe(".");
  }
  return dialog;
}

test("Source Map header opens the selected project and remains visible on mobile", async ({
  page,
}) => {
  await installSourceMapConsole(page);
  await page.goto(sourceMapConsoleUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await page
    .locator("#active-project-select")
    .selectOption("/projects/demo-workspace");
  const launch = page.getByRole("button", { name: "SOURCE MAP", exact: true });
  await expect(launch).toBeInViewport();
  await expect(page.locator("#card-project-map")).not.toHaveClass(/open/);
  await launch.click();
  const dialog = await expectOpenedSourceMap(page, "/projects/demo-workspace");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(launch).toBeInViewport();
  await expect(launch).toHaveText("SOURCE MAP");
  await launch.press("Enter");
  await expectOpenedSourceMap(page, "/projects/demo-workspace", 2);
  await expect(
    dialog.getByRole("button", { name: "Close", exact: true }),
  ).toBeInViewport();
  await page.keyboard.press("Escape");
  await expect(launch).toBeFocused();
});

test("Source Map header defaults to the observed app repository without saving a project", async ({
  page,
}) => {
  await installSourceMapConsole(page);
  await page.goto(sourceMapConsoleUrl, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "SOURCE MAP", exact: true }).click();
  await expectOpenedSourceMap(page, "/projects/anisguard");
  await expect(page.locator("#target-dir-input")).toHaveValue("");
  expect(
    await page.evaluate(() =>
      window.localStorage.getItem("anisguard_active_project"),
    ),
  ).toBeNull();
});

test("Source Map direct link opens its exact scope without replacing the remembered project", async ({
  page,
}) => {
  await installSourceMapConsole(page);
  await page.addInitScript(() => {
    window.localStorage.setItem("anisguard_target_dir", "/projects/remembered");
    if (!window.localStorage.getItem("anisguard_active_project")) {
      window.localStorage.setItem(
        "anisguard_active_project",
        "/projects/remembered",
      );
    }
  });
  const link = `${sourceMapConsoleUrl}?view=source-map&dir=${encodeURIComponent("/projects/linked space")}`;
  await page.goto(link, { waitUntil: "domcontentloaded" });
  await expectOpenedSourceMap(page, "/projects/linked space");
  const activeProject = page.locator("#active-project-select");
  await expect(activeProject).toHaveValue("/projects/remembered");
  await expect(page.locator("#project-map-scope")).toHaveText(
    "/projects/remembered",
  );
  await expect(page.locator("#target-dir-input")).toHaveValue(
    "/projects/remembered",
  );
  expect(
    await page.evaluate(() => ({
      active: window.localStorage.getItem("anisguard_active_project"),
      target: window.localStorage.getItem("anisguard_target_dir"),
    })),
  ).toEqual({ active: "/projects/remembered", target: "/projects/remembered" });
  await page.keyboard.press("Escape");
  await activeProject.selectOption("/projects/anisguard");
  await expect(page).toHaveURL(link);
  await page.reload();
  await expectOpenedSourceMap(page, "/projects/linked space");
  await expect(activeProject).toHaveValue("/projects/anisguard");
});

test("Project Map is explicit, keyboard-collapsible, escaped, and scope-stable", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  const activeProject = page.locator("#active-project-select");
  await activeProject.selectOption("/projects/demo-workspace");
  await page.locator("#card-project-map .feature-card-header").click();
  await expect(page.locator("#project-map-tree")).toBeHidden();
  const mapReads = () =>
    page.evaluate(() =>
      window.__readRequests.filter((url) => url.startsWith("/api/work-tree?")),
    );
  expect(await mapReads()).toEqual([]);
  await page.locator("#btn-project-map-refresh").click();

  await expect(page.locator("#project-map-tree")).toBeVisible();
  await expect(page.locator("#project-map-card-status")).toHaveText(
    "LOADED · 3 FILES",
  );
  await expect(page.locator("#project-map-card-status")).toHaveClass(
    /status-active/,
  );
  expect(await mapReads()).toEqual([
    "/api/work-tree?dir=%2Fprojects%2Fdemo-workspace&show_ignored=false",
  ]);
  await expect(page.locator(".project-map-row:visible")).toHaveCount(3);
  await page.locator("#btn-project-map-expand").click();
  await expect(page.locator(".project-map-row:visible")).toHaveCount(5);
  await expect(page.locator("#project-map-scope")).toHaveText(
    "/projects/demo-workspace",
  );
  await expect(page.locator("#project-map-summary")).toContainText(
    "5 entries shown",
  );
  await expect(page.locator("#project-map-summary")).toContainText(
    "Line counts use bounded reads",
  );
  await expect(page.locator("#project-map-tree script")).toHaveCount(0);
  await expect(page.locator("#project-map-tree")).toContainText("<unsafe>.js");

  await page.locator("#project-map-name-filter").fill("unsafe");
  await expect(page.locator(".project-map-row:visible")).toHaveCount(3);
  await expect(page.locator("#project-map-tree")).toContainText("<unsafe>.js");
  await page.locator("#project-map-name-filter").fill("");
  const rootToggle = page.locator(
    '.project-map-row[data-path="."] .project-map-toggle',
  );
  await rootToggle.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(page.locator(".project-map-row:visible")).toHaveCount(1);
  await expect(rootToggle).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".project-map-row:visible")).toHaveCount(5);
  await expect(rootToggle).toBeFocused();

  await activeProject.selectOption("/projects/anisguard");
  await expect(page.locator("#project-map-tree")).toBeHidden();
  await expect(page.locator("#project-map-tree .project-map-row")).toHaveCount(
    0,
  );
  await expect(page.locator("#project-map-scope")).toHaveText(
    "/projects/anisguard",
  );
  await expect(page.locator("#project-map-card-status")).toHaveText(
    "ON DEMAND",
  );
  await expect(page.locator("#project-map-card-status")).toHaveClass(
    /status-neutral/,
  );
  await expect(page.locator("#project-map-refreshed")).toHaveText("NEVER");
  await expect(page.locator("#btn-project-map-expand")).toBeDisabled();
  expect(await mapReads()).toHaveLength(1);
  await expect(page.locator("#target-dir-input")).toHaveValue("/projects");
});

test("Guided copies useful context and a scoped connection check without requiring old chats", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#guided-client-value")).toContainText(
    "Check your project in step 1",
  );
  await page
    .locator("#guided-workspace-input")
    .fill("/projects/demo-workspace");
  await page.locator("#btn-guided-find-clients").click();
  await expect(page.locator("#guided-workspace-state")).toHaveText("CONFIRMED");
  await expect(page.locator("#btn-guided-launch-preview")).toBeEnabled();
  await page.locator("#btn-guided-copy-prompt").click();
  await expect
    .poll(() => page.evaluate(() => window.__copiedConversationContext))
    .toContain("/projects/demo-workspace");
  expect(
    await page.evaluate(() => window.__copiedConversationContext),
  ).toContain("begin_session");
  expect(
    await page.evaluate(() => window.__conversationContextRequests.length),
  ).toBe(0);
  await page
    .locator("#guided-continuity-query")
    .fill("Continue the verified work");
  await page.locator("#btn-guided-continuity").click();
  await expect(page.locator("#guided-context-results")).toBeVisible();
  await expect(
    page.locator("#guided-context-results .conversation-context-result"),
  ).toHaveCount(4);
  await page.locator("#btn-guided-context-copy").click();
  await expect
    .poll(() => page.evaluate(() => window.__copiedConversationContext))
    .toContain("AnisGuard bounded conversation context");
  await page
    .locator("#guided-workspace-input")
    .fill("/projects/another-project");
  await expect(page.locator("#btn-guided-context-copy")).toBeDisabled();
  await expect(page.locator("#btn-guided-copy-prompt")).toBeDisabled();
  await expect(page.locator("#guided-chat-prompt")).toHaveValue("");
});

test("Guided refuses delayed health and launch previews after the project changes", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (url, options) => {
      if (String(url).includes("/api/context-health")) {
        const repo = new window.URL(url, "http://localhost").searchParams.get(
          "dir",
        );
        const report = await (await original(url, options)).json();
        report.workspace.canonical_path = repo;
        const response = () =>
          new window.Response(JSON.stringify(report), { status: 200 });
        if (repo === "/projects/old")
          return new Promise((resolve) => {
            window.__releaseOldHealth = () => resolve(response());
          });
        return response();
      }
      if (String(url).includes("/api/client-launch/preview")) {
        const response = await original(url, options);
        return new Promise((resolve) => {
          window.__releaseOldPreview = () => resolve(response);
        });
      }
      return original(url, options);
    };
  });
  await page.locator("#guided-workspace-input").fill("/projects/old");
  await page.locator("#btn-guided-workspace").click();
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__releaseOldHealth)))
    .toBe(true);
  await page.locator("#guided-workspace-input").fill("/projects/new");
  await page.locator("#btn-guided-workspace").click();
  await expect(page.locator("#guided-persistent-scope")).toHaveText(
    "/projects/new",
  );
  await page.evaluate(() => window.__releaseOldHealth());
  await expect(page.locator("#guided-persistent-scope")).toHaveText(
    "/projects/new",
  );
  await page.locator("#btn-guided-launch-preview").click();
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__releaseOldPreview)))
    .toBe(true);
  await page.locator("#guided-workspace-input").fill("/projects/third");
  await page.evaluate(() => window.__releaseOldPreview());
  await expect(page.locator("#guided-launch-confirmation")).toBeHidden();
  await expect(page.locator("#btn-guided-launch-preview")).toBeDisabled();
  await expect(page.locator("#btn-guided-launch")).toBeDisabled();
  await expect(page.locator("#guided-health-details")).not.toContainText(
    "/projects/new",
  );
});

test("Guided reports rejected slider and workflow saves with retry instructions", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator(".guided-choice")).toHaveCount(5);
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = (url, options) =>
      String(url).includes("/api/save-workflow-preference") ||
      String(url).includes("/api/save-local-preferences")
        ? Promise.resolve(
            new window.Response(
              JSON.stringify({ success: false, error: "test refused" }),
              { status: 200 },
            ),
          )
        : original(url, options);
  });
  await page.locator('.guided-choice[data-profile-id="focused"]').click();
  await expect(page.locator("#guided-preference-status")).toContainText(
    "not confirmed saved",
  );
  await expect(page.locator("#guided-preference-status")).toContainText(
    "retry",
  );
  await page.locator("#guided-evidence-slider").evaluate((element) => {
    element.value = "25";
    element.dispatchEvent(new window.Event("input", { bubbles: true }));
    element.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await expect(page.locator("#guided-evidence-save-status")).toContainText(
    "not confirmed saved",
  );
});

test("autocomplete views restore together and a scan preserves an edited choice", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#workflow-preference-status")).not.toHaveText(
    "LOADING",
  );
  const manual = page.locator("#cb-manualcompletions");
  const automatic = page.locator("#autocomplete-checkbox");
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          document.getElementById("autocomplete-checkbox").checked !==
          document.getElementById("cb-manualcompletions").checked,
      ),
    )
    .toBe(true);
  await automatic.evaluate((element) => {
    element.checked = false;
    element.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await expect(manual).toBeChecked();
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  await expect(automatic).not.toBeChecked();
  await expect(manual).toBeChecked();
});

test("autocomplete edits survive a delayed initial preference restore", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = async (url, options) => {
      if (!String(url).includes("/api/get-config"))
        return original(url, options);
      const payload = await (await original(url, options)).json();
      payload.config = { ...payload.config, "cb-manualcompletions": true };
      return new Promise((resolve) => {
        window.__releasePreferences = () =>
          resolve(new window.Response(JSON.stringify(payload)));
      });
    };
  });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__releasePreferences)))
    .toBe(true);
  await page.locator("#autocomplete-checkbox").evaluate((element) => {
    element.checked = true;
    element.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await page.evaluate(() => window.__releasePreferences());
  await expect(page.locator("#guided-depth-state")).toHaveText(
    "REVIEW CHOICES",
  );
  await expect(page.locator("#autocomplete-checkbox")).toBeChecked();
  await expect(page.locator("#cb-manualcompletions")).not.toBeChecked();
});

test("Guided serializes preference saves and keeps the latest failure visible", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await expect(page.locator(".guided-choice")).toHaveCount(5);
  await page.evaluate(() => {
    const original = window.fetch;
    window.__saveOrder = [];
    window.fetch = async (url, options) => {
      if (!String(url).includes("/api/save-workflow-preference"))
        return original(url, options);
      const body = JSON.parse(options.body);
      window.__saveOrder.push(body.workflow.depth);
      if (window.__saveOrder.length === 1)
        return new Promise((resolve) => {
          window.__releaseFirstSave = () =>
            resolve(new window.Response(JSON.stringify({ success: true })));
        });
      return new window.Response(
        JSON.stringify({ success: false, error: "latest choice refused" }),
        { status: 409 },
      );
    };
  });
  await page.locator('.guided-choice[data-profile-id="focused"]').click();
  await expect
    .poll(() => page.evaluate(() => window.__saveOrder.length))
    .toBe(1);
  await page.locator('.guided-choice[data-profile-id="exploratory"]').click();
  expect(await page.evaluate(() => window.__saveOrder.length)).toBe(1);
  await page.evaluate(() => window.__releaseFirstSave());
  await expect(page.locator("#guided-preference-status")).toContainText(
    "latest choice refused",
  );
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("70");
  expect(await page.evaluate(() => window.__saveOrder)).toEqual([30, 70]);
});

test("panic refuses missing preview evidence and unsuccessful streamed apply", async ({
  page,
}) => {
  await installOfflineApi(page, true);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    const original = window.fetch;
    window.__panicFailureMode = "missing";
    window.fetch = async (url, options) => {
      if (!String(url).includes("/api/remove")) return original(url, options);
      const payload = JSON.parse(options.body);
      window.__removeRequests.push(payload);
      if (window.__panicFailureMode === "missing")
        return new window.Response("No verified completion.\n");
      const result = {
        success: payload.preview,
        preview_id: "a".repeat(64),
        script_exit_code: payload.preview ? 0 : 1,
        error: "drift refused",
        review_token: "b".repeat(48),
        files: [],
        scheduler: {
          jobs: [],
          root: "/projects",
          repos: ["/projects"],
          enable: false,
          user_root: "/owner",
        },
      };
      return new window.Response(
        "[DEACTIVATION_RESULT] " + JSON.stringify(result) + "\n",
      );
    };
  });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#panic-glass-cover").click();
  await expect(page.locator("#panic-target-scope")).toHaveText(
    "Target: /projects",
  );
  await page.locator("#btn-panic").click();
  await expect(page.locator("#terminal-output")).toContainText(
    "No successful deactivation preview",
  );
  await expect(page.locator("#panic-confirm-dialog")).not.toBeVisible();
  await expect(page.locator("#btn-panic")).toBeEnabled();
  await page.evaluate(() => {
    window.__panicFailureMode = "apply";
  });
  await page.locator("#btn-panic").click();
  await expect(page.locator("#panic-confirm-dialog")).toBeVisible();
  await page.locator("#panic-confirm-apply").click();
  await expect(page.locator("#terminal-output")).toContainText(
    "Deactivation was not completed: drift refused",
  );
  await expect(page.locator("#terminal-output")).not.toContainText(
    "Reviewed deactivation completed",
  );
  await expect(page.locator("#btn-panic")).toBeEnabled();
});

test("Guided remains ordered and overflow-free on a narrow screen", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  const layout = await page.evaluate(() => {
    const journey = document.querySelector("#guided-journey");
    const steps = [...document.querySelectorAll(".guided-step")].map(
      (step) => step.getBoundingClientRect().top,
    );
    return {
      journeyRight: journey.getBoundingClientRect().right,
      viewportWidth: window.innerWidth,
      overflow: journey.scrollWidth - journey.clientWidth,
      steps,
    };
  });
  expect(layout.journeyRight).toBeLessThanOrEqual(layout.viewportWidth + 1);
  expect(layout.overflow).toBeLessThanOrEqual(1);
  expect(layout.steps).toEqual([...layout.steps].sort((a, b) => a - b));
  await expect(page.locator("#btn-guided-workspace")).toBeVisible();
  await expect(page.locator("#guided-open-advanced")).toBeVisible();
});

test("Guided fills and centres the chassis across common screen ratios", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await installOfflineApi(page, false, "guided");
  const ratios = [
    { width: 1440, height: 900 },
    { width: 1280, height: 720 },
    { width: 1024, height: 768 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ];

  for (const viewport of ratios) {
    await page.setViewportSize(viewport);
    await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
    const layout = await page.evaluate(() => {
      const chassis = document.querySelector("#device-wrapper");
      const journey = document.querySelector("#guided-journey");
      const rect = chassis.getBoundingClientRect();
      const brightSurfaces = [
        journey,
        ...document.querySelectorAll(
          ".guided-step, .guided-client-trigger, .guided-input-row input",
        ),
      ].filter((element) =>
        ["rgb(255, 255, 255)", "rgba(255, 255, 255, 1)"].includes(
          getComputedStyle(element).backgroundColor,
        ),
      ).length;
      return {
        left: rect.left,
        rightGutter: window.innerWidth - rect.right,
        width: rect.width,
        viewportWidth: window.innerWidth,
        chassisOverflow: chassis.scrollWidth - chassis.clientWidth,
        journeyOverflow: journey.scrollWidth - journey.clientWidth,
        brightSurfaces,
      };
    });
    expect(Math.abs(layout.left - layout.rightGutter)).toBeLessThanOrEqual(2);
    expect(layout.width).toBeGreaterThanOrEqual(layout.viewportWidth - 60);
    expect(layout.chassisOverflow).toBeLessThanOrEqual(1);
    expect(layout.journeyOverflow).toBeLessThanOrEqual(1);
    expect(layout.brightSurfaces).toBe(0);
    await expect(page.locator("#header-help-link")).toBeVisible();
    await expect(page.locator("#btn-sound")).toBeVisible();
  }
});

test("Guided client picker stays dark, bounded, and keyboard operable", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page
    .locator("#guided-workspace-input")
    .fill("/projects/demo-workspace");
  await page.locator("#btn-guided-workspace").click();

  const trigger = page.locator("#guided-client-select");
  await expect(trigger).toBeEnabled();
  await trigger.press("ArrowDown");
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#guided-client-options")).toBeVisible();
  await expect(
    page.locator('.guided-client-option[aria-selected="true"]'),
  ).toBeFocused();

  const picker = await page.evaluate(() => {
    const triggerRect = document
      .querySelector("#guided-client-select")
      .getBoundingClientRect();
    const list = document
      .querySelector("#guided-client-options")
      .getBoundingClientRect();
    return {
      triggerLeft: triggerRect.left,
      triggerRight: triggerRect.right,
      listLeft: list.left,
      listRight: list.right,
      listBackground: getComputedStyle(
        document.querySelector("#guided-client-options"),
      ).backgroundColor,
    };
  });
  expect(Math.abs(picker.triggerLeft - picker.listLeft)).toBeLessThanOrEqual(1);
  expect(Math.abs(picker.triggerRight - picker.listRight)).toBeLessThanOrEqual(
    1,
  );
  expect(picker.listBackground).not.toBe("rgb(255, 255, 255)");

  await page.keyboard.press("Enter");
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#guided-client-options")).toBeHidden();
  await expect(page.locator("#btn-guided-launch-preview")).toBeEnabled();
});

test("Guided question marks open inline popovers in Guided Setup and deep-link to matching Help topics", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  await page
    .locator('.guided-help-link[data-help-topic="help-check-context"]')
    .click();
  await expect(page.locator("#view-guided")).toHaveClass(/active/);
  await expect(page.locator("#help-popout")).toHaveClass(/open/);
  await expect(page.locator("#help-popout")).toContainText("anytime later");

  await page.locator("#help-popout-more").click();
  await expect(page.locator("#view-advanced")).toHaveClass(/active/);
  await expect(page.locator("#pane-help")).toHaveClass(/active/);
  await expect(page.locator("#help-check-context")).toBeVisible();
  await expect(page.locator("#help-check-context")).toBeFocused();
  await expect(page.locator("#help-check-context")).toContainText(
    "choose Find context, read the excerpts and copy",
  );

  await page.locator("#help-back-to-guided").click();
  await expect(page.locator("#guided-journey")).toBeVisible();
  await expect(page.locator("#view-guided")).toHaveClass(/active/);
});

test("Batch 2 honesty copy, deploy summary, Panel 2 scope/overrides, and Panel 3-6 floaters & limits", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  // WK-08: Optimize VS Code help is honest (never claims one-click AI tool setup)
  await page.locator('.info-icon[data-help="Optimize VS Code"]').click();
  await expect(page.locator("#help-popout")).toContainText("settings.json");
  await expect(page.locator("#help-popout")).not.toContainText(
    "sets up your AI tools with one click",
  );
  await page.locator("#help-popout-close").click();

  // WK-07: Deploy Shield shows live saved-settings summary
  await expect(page.locator("#deploy-settings-summary")).toContainText(
    "Will apply:",
  );
  await expect(page.locator("#deploy-settings-summary")).toContainText(
    ".aiexclude",
  );

  // WK-16 & WK-17: Panel 2 scope pill, Custom override labels, honest enforcement tags, and ? floaters
  await page.locator("#card-workflow .feature-card-header").click();
  await expect(page.locator("#workflow-scope-pill")).toContainText("Showing:");
  await page.locator("#workflow-profile-overrides > summary").click();
  const controlCount = await page
    .locator("#workflow-advanced-controls .workflow-advanced-control")
    .count();
  expect(controlCount).toBeGreaterThanOrEqual(9);
  await expect(
    page.locator(
      '#workflow-advanced-controls .info-icon[data-help^="Workflow Override:"]',
    ),
  ).toHaveCount(controlCount);
  await expect(
    page
      .locator("#workflow-advanced-controls .workflow-override-toggle")
      .first(),
  ).toContainText("Custom override");
  await expect(
    page.locator("#workflow-control-evidence-retrieval_mode"),
  ).toHaveText("Engine (immediate)");
  await expect(
    page.locator("#workflow-control-evidence-hypothesis_frontier"),
  ).toHaveText("AI guidance");
  await expect(
    page.locator("#workflow-control-evidence-checkpoint_interval"),
  ).toHaveText("AI guidance (checkpoint hook)");

  // WK-21 & WK-22 & WK-23b: Band markers, runtime cap note, and memory factor ? floaters
  await page.locator("#card-context .feature-card-header").click();
  await expect(page.locator(".evidence-band-markers")).toContainText(
    "0–14% Saver",
  );
  await expect(page.locator(".evidence-band-markers")).toContainText(
    "70–100% Forensic",
  );
  await page.locator("#card-memory .feature-card-header").click();
  await expect(page.locator(".slider-runtime-cap-note")).toContainText(
    "12 active episodes / 24 KiB",
  );
  await page.locator("#card-rag .feature-card-header").click();
  await page.locator('.info-icon[data-help="Episodic ACT-R Decay"]').click();
  await expect(page.locator("#help-popout")).toContainText("0.10–1.50");
  await page.locator("#help-popout-close").click();

  // WK-28: Repository Library offers 3, 5, 10, 20, 50 result limits and ? floaters
  await page.locator("#card-repo-tools .feature-card-header").click();
  const limitValues = await page
    .locator("#repository-library-query-limit option")
    .evaluateAll((nodes) => nodes.map((n) => n.value));
  expect(limitValues).toEqual(["3", "5", "10", "20", "50"]);
});

test("Sound remains visible in both views and remembers the owner's choice", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  const sound = page.locator("#btn-sound");
  await expect(sound).toBeVisible();
  await sound.click();
  await expect(sound).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("#sound-label")).toHaveText("SOUND OFF");

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(sound).toHaveAttribute("aria-pressed", "false");
  await page.locator("#view-advanced").click();
  await expect(sound).toBeVisible();
  await sound.click();
  await expect(sound).toHaveAttribute("aria-pressed", "true");
});

test("Guided preserves an unavailable-client state without offering a fake launch", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    const originalFetch = window.fetch;
    window.fetch = async (input, init = {}) => {
      if (!String(input).includes("/api/context-health"))
        return originalFetch(input, init);
      const response = await originalFetch(input, init);
      const report = await response.json();
      report.client_evidence.launch_options = [];
      report.client_evidence.clients[0].version = { state: "not_found" };
      report.client_evidence.clients[0].configured = {
        state: "not_configured",
      };
      report.client_evidence.clients[0].process_observed = {
        state: "not_observed",
      };
      return new window.Response(JSON.stringify(report), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };
  });

  await page
    .locator("#guided-workspace-input")
    .fill("/projects/demo-workspace");
  await page.locator("#btn-guided-workspace").click();
  await expect(page.locator("#guided-client-state")).toHaveText("UNAVAILABLE");
  await expect(page.locator("#guided-client-select")).toBeDisabled();
  await expect(page.locator("#btn-guided-launch-preview")).toBeDisabled();
  await expect(page.locator("#guided-client-select")).toHaveText(
    "No supported AI app found",
  );
  expect(
    await page.evaluate(() =>
      window.__guidedRequests.filter((entry) =>
        entry.url.includes("client-launch"),
      ),
    ),
  ).toEqual([]);
});

test("Guided Step 4 Find AI Apps falls back to active project or updates Step 4 directly when blank", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#guided-workspace-input").fill("");
  await page.locator("#btn-guided-find-clients").click();
  await expect(page.locator("#guided-workspace-state")).toHaveText("CONFIRMED");
  await expect(page.locator("#guided-workspace-input")).toHaveValue(
    "/projects/demo-workspace",
  );
  await expect(page.locator("#btn-guided-launch-preview")).toBeEnabled();
});

test("panic deactivation previews before a confirmed apply", async ({
  page,
}) => {
  await installOfflineApi(page, true);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#panic-glass-cover").click();
  await expect(page.locator("#panic-target-scope")).toHaveText(
    "Target: /projects",
  );
  await page.locator("#btn-panic").click();

  await expect(page.locator("#panic-confirm-dialog")).toBeVisible();
  await expect(page.locator("#panic-confirm-scope")).toHaveText(
    "Target: /projects",
  );
  await expect(page.locator("#panic-confirm-cancel")).toBeFocused();
  await page.locator("#panic-confirm-apply").click();

  await expect
    .poll(() => page.evaluate(() => window.__removeRequests))
    .toHaveLength(2);
  expect(await page.evaluate(() => window.__removeRequests)).toEqual([
    { dir: "/projects", sweepStrays: false, preview: true },
    {
      dir: "/projects",
      sweepStrays: false,
      preview: false,
      previewId: "a".repeat(64),
      review_token: "b".repeat(48),
    },
  ]);
  expect(await page.evaluate(() => window.__confirmMessages)).toHaveLength(0);
});

test("cancelling panic deactivation leaves the preview read-only", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#panic-glass-cover").click();
  await page.locator("#btn-panic").click();

  await expect(page.locator("#panic-confirm-dialog")).toBeVisible();
  await page.locator("#panic-confirm-cancel").click();
  await expect(page.locator("#panic-confirm-dialog")).not.toBeVisible();
  await expect(page.locator("#btn-panic")).toBeEnabled();

  await expect
    .poll(() => page.evaluate(() => window.__removeRequests))
    .toHaveLength(1);
  expect(await page.evaluate(() => window.__removeRequests)).toEqual([
    { dir: "/projects", sweepStrays: false, preview: true },
  ]);
});

for (const [provenance, expectedBuild] of [
  [
    "generated_from_capability_ledger@2026-10-12.context-packet.1",
    "generated_from_capability_ledger@2026-10-12.context-packet.1",
  ],
  [null, "build unknown"],
]) {
  test(`HeLa shows observed provenance without a packaged-build guess: ${expectedBuild}`, async ({
    page,
  }) => {
    await installOfflineApi(page, false);
    await page.goto(pageUrl, { waitUntil: "domcontentloaded" });
    await page.evaluate((observed) => {
      const originalFetch = window.fetch;
      window.fetch = async (...args) => {
        const response = await originalFetch(...args);
        if (!String(args[0]).includes("/api/hela-status")) return response;
        const data = await response.json();
        data.native.identity.build_provenance = observed;
        return new window.Response(JSON.stringify(data), {
          status: response.status,
          headers: { "Content-Type": "application/json" },
        });
      };
    }, provenance);
    await page.locator("#target-dir-input").fill("/projects");
    await page.locator("#btn-scan").click();
    await page
      .locator("#active-project-select")
      .selectOption("/projects/demo-workspace");
    await page.locator("#card-rag .feature-card-header").click();
    await expect(page.locator("#hela-native-line")).toHaveText(
      `Native 1.10.0 · ${expectedBuild} · Active episodes 7/12 · bytes 8438/24576 · native memory status`,
    );
    await expect(page.locator("#hela-native-line")).not.toContainText(
      "packaged build",
    );
  });
}

test("VS Code, Poison Shields, and Project Library cards update status honestly and align action buttons", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  // Card status starts calm/neutral (no stuck yellow CHECK/RETRIEVAL UNCHECKED/NOT LOADED)
  await expect(page.locator("#vscode-card-status")).toHaveText("READY");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-neutral/,
  );

  // Opening VS Code card and running live-watch apply / stop updates #vscode-card-status
  await page.locator("#card-vscode .feature-card-header").click();
  await page.locator("#btn-editor-live-apply").click();
  await page.locator("#deployment-review-apply").click();
  await expect(page.locator("#vscode-card-status")).toHaveText("LIVE WATCH ON");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-active/,
  );

  await page.locator("#btn-editor-live-stop").click();
  await expect(page.locator("#vscode-card-status")).toHaveText("READY");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-neutral/,
  );

  // Running Optimize VS Code updates #vscode-card-status to WRITTEN
  await page.locator("#btn-optimize").click();
  await page.locator("#deployment-review-apply").click();
  await expect(page.locator("#vscode-card-status")).toHaveText("WRITTEN");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-active/,
  );

  // Failed /api/editor-live inspect sets UNAVAILABLE when stopped
  await page.evaluate(() => {
    window.__failEditorLive = true;
  });
  await page.locator("#btn-editor-live-refresh").click();
  await expect(page.locator("#vscode-card-status")).toHaveText("UNAVAILABLE");
  await expect(page.locator("#vscode-card-status")).toHaveClass(
    /status-backend/,
  );

  // Safety Shields card shows ALWAYS ON · LOCKED pill without broken disabled checkbox
  await page.locator("#card-firewall .feature-card-header").click();
  await expect(page.locator("#card-firewall .feature-locked-pill")).toHaveText(
    "ALWAYS ON · LOCKED",
  );
  await expect(
    page.locator("#card-firewall input[type='checkbox']:disabled"),
  ).toHaveCount(0);

  // Help popout copy explains Continuously reapply settings default-OFF without toggling the checkbox
  await expectHelpBeside(page, "Continuously reapply settings");
  await expect(page.locator("#cb-liveenforce")).not.toBeChecked();
  await expect(page.locator("#help-popout-body")).toContainText(
    "Defaults to OFF",
  );
  await page.locator("#help-popout-close").click();

  // Project Library action row aligns evenly with consistent heights and zero overlap
  await page.locator("#card-repo-tools .feature-card-header").click();
  const repoActionBoxes = await page
    .locator("#card-repo-tools .feature-card-action-row > *")
    .evaluateAll((items) =>
      items.map((el) => {
        const rect = el.getBoundingClientRect();
        return {
          left: rect.left,
          right: rect.right,
          top: rect.top,
          height: rect.height,
        };
      }),
    );
  expect(repoActionBoxes).toHaveLength(4);
  for (const box of repoActionBoxes) {
    expect(box.height).toBeGreaterThanOrEqual(38);
  }
});

test("Batch 3 usability polish: receipts selector, clean repo rows, catalogue active filter, top-layer help, and pywebview external links", async ({
  page,
}) => {
  await installOfflineApi(page, false);
  await page.addInitScript(() => {
    window.__openedExternalUrls = [];
    window.pywebview = {
      api: {
        open_external_url: async (url) => {
          window.__openedExternalUrls.push(url);
          return { opened: true, url };
        },
      },
    };
    const origFetch = window.fetch;
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input?.url || "";
      if (url.includes("/api/deployment-plan") && init?.body) {
        const parsed = JSON.parse(init.body);
        if (parsed?.action === "list-receipts") {
          return new window.Response(
            JSON.stringify({
              success: true,
              receipts: [
                {
                  receipt_dir:
                    "/tmp/demo/.anisguard-deployment-recovery/r-2026",
                  name: "r-2026",
                  state: "applied",
                  file_count: 3,
                  has_scheduler: true,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
      }
      return origFetch(input, init);
    };
  });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  // WK-09: Restore deployment files loads recent receipts and populates #deployment-receipt
  await page.locator("#target-dir-input").fill("/tmp/demo");
  await page.locator("#deployment-recovery > summary").click();
  await expect(page.locator("#deployment-receipt-select option")).toHaveCount(
    2,
  );
  await page
    .locator("#deployment-receipt-select")
    .selectOption("/tmp/demo/.anisguard-deployment-recovery/r-2026");
  await expect(page.locator("#deployment-receipt")).toHaveValue(
    "/tmp/demo/.anisguard-deployment-recovery/r-2026",
  );
  await expectHelpBeside(page, "Restore deployment files");
  await page.locator("#help-popout-close").click();

  // WK-10: Scanned repo rows have USE PROJECT + COPY PATH without redundant ADD FOLDER
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos label")).toHaveCount(1);
  await expect(page.locator("#runtime-repos")).not.toContainText("ADD FOLDER");
  await expect(page.locator("#runtime-repos")).toContainText("COPY PATH");

  // WK-12: Capability catalogue Active & installed toggle narrows rows and chips explain states
  const panel = page.locator("#plugin-context-inventory-panel");
  await panel.locator("#btn-plugin-context-inventory").click();
  await page.locator("#plugin-context-inventory-results > summary").click();
  await expect(page.locator("#plugin-context-inventory-rows tr")).toHaveCount(
    3,
  );
  await page.locator("#plugin-context-active-only").check();
  await expect(page.locator("#plugin-context-inventory-rows tr")).toHaveCount(
    2,
  );
  await expect(
    page.locator(
      '#plugin-context-state-summary span[data-state="configured_user"]',
    ),
  ).toHaveAttribute("title", /personal user profile/i);

  // External https:// target=_blank links inside Help delegate to pywebview bridge
  await page.locator("#tab-help").click();
  await page.locator("#btn-help-tech").click();
  await page.locator("#help-research-credits > summary").click();
  const arxivLink = page
    .locator('#help-research-credits a[target="_blank"]')
    .first();
  await arxivLink.scrollIntoViewIfNeeded();
  await arxivLink.click();
  await expect
    .poll(() => page.evaluate(() => window.__openedExternalUrls.length))
    .toBe(1);
  expect(await page.evaluate(() => window.__openedExternalUrls[0])).toMatch(
    /^https:\/\/arxiv\.org\//,
  );
});

test("control panel switches, action buttons, info icons, Guided Step 2 grid, and feature-card typography hold crisp geometry at 1366x768 and 390x844", async ({
  page,
}) => {
  await installOfflineApi(page, false, "guided");
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto(pageUrl, { waitUntil: "domcontentloaded" });

  // 1. Guided Setup Step 2: Evidence box sits right next to Research on desktop
  await expect(
    page.locator("#guided-workflow-presets .guided-choice"),
  ).toHaveCount(5);
  const guidedDesktop = await page.evaluate(() => {
    const choices = [
      ...document.querySelectorAll("#guided-workflow-presets .guided-choice"),
    ];
    const research = choices[4].getBoundingClientRect();
    const evidence = document
      .querySelector("#guided-step-depth .guided-evidence-control")
      .getBoundingClientRect();
    const stepContent = document
      .querySelector("#guided-step-depth .guided-step-content")
      .getBoundingClientRect();
    const step1 = document
      .querySelector("#guided-step-workspace")
      .getBoundingClientRect();
    const step2 = document
      .querySelector("#guided-step-depth")
      .getBoundingClientRect();
    const journey = document.querySelector("#guided-journey");
    const healthStripOverflow = Math.max(
      ...[...document.querySelectorAll(".guided-health-strip > div")].map(
        (cell) => cell.scrollWidth - cell.clientWidth,
      ),
    );
    return {
      research: research.toJSON(),
      evidence: evidence.toJSON(),
      stepContent: stepContent.toJSON(),
      step1Height: step1.height,
      step2Height: step2.height,
      journeyOverflow: journey.scrollWidth - journey.clientWidth,
      healthStripOverflow,
    };
  });
  expect(guidedDesktop.journeyOverflow).toBeLessThanOrEqual(1);
  expect(guidedDesktop.healthStripOverflow).toBeLessThanOrEqual(1);
  expect(
    Math.abs(guidedDesktop.evidence.top - guidedDesktop.research.top),
  ).toBeLessThanOrEqual(6);
  expect(guidedDesktop.evidence.left).toBeGreaterThanOrEqual(
    guidedDesktop.research.right - 1,
  );
  expect(guidedDesktop.evidence.right).toBeLessThanOrEqual(
    guidedDesktop.stepContent.right + 1,
  );
  expect(guidedDesktop.evidence.width).toBeGreaterThan(
    guidedDesktop.research.width * 2,
  );

  // Switch to Advanced Console and check controls + feature cards at 1366x768
  await page.locator("#view-advanced").click();
  await page.locator("#card-workflow .feature-card-header").click();
  await page.locator("#workflow-profile-overrides > summary").click();

  const advancedGeom = await page.evaluate(() => {
    const switchLabel = document.querySelector("#deep-reasoning-switch label");
    const focused = switchLabel
      .querySelector(".state-off")
      .getBoundingClientRect();
    const explore = switchLabel
      .querySelector(".state-on")
      .getBoundingClientRect();
    const labelRect = switchLabel.getBoundingClientRect();

    const buttonIds = [
      "btn-runtime-preview",
      "btn-runtime-apply",
      "btn-runtime-reverse",
      "btn-hook-preview",
      "btn-hook-apply",
      "btn-hook-reverse",
      "btn-plugin-context-inventory",
    ];
    const buttons = buttonIds.map((id) => {
      const el = document.getElementById(id);
      const rect = el.getBoundingClientRect();
      return {
        id,
        overflow: el.scrollWidth - el.clientWidth,
        width: rect.width,
        left: rect.left,
        right: rect.right,
      };
    });

    const catPanel = document
      .getElementById("plugin-context-inventory-panel")
      .getBoundingClientRect();
    const catBtn = document
      .getElementById("btn-plugin-context-inventory")
      .getBoundingClientRect();

    const headingChecks = [
      "runtime-adapter-panel",
      "antigravity-cli-panel",
      "antigravity-hook-panel",
      "plugin-context-inventory-panel",
    ].map((id) => {
      const panel = document.getElementById(id).getBoundingClientRect();
      const heading = document
        .querySelector(`#${id} .runtime-adapter-heading`)
        .getBoundingClientRect();
      return { id, topInset: heading.top - panel.top };
    });

    const policyBadge = document
      .querySelector("#antigravity-hook-panel .feature-fixed-state")
      .getBoundingClientRect();
    const policyDesc = document
      .querySelector("#antigravity-hook-panel .hook-policy-banner > span")
      .getBoundingClientRect();

    const visibleInfoIcons = [...document.querySelectorAll(".info-icon")]
      .map((el) => el.getBoundingClientRect())
      .filter((rect) => rect.width > 0 && rect.height > 0)
      .map((rect) => ({
        width: rect.width,
        height: rect.height,
        delta: Math.abs(rect.width - rect.height),
      }));

    const fontPx = (selector) => {
      const el = document.querySelector(selector);
      return el ? parseFloat(getComputedStyle(el).fontSize) : 0;
    };

    return {
      switchOverflow: switchLabel.scrollWidth - switchLabel.clientWidth,
      focusedLeftInset: focused.left - labelRect.left,
      exploreRightInset: labelRect.right - explore.right,
      switchGap: explore.left - focused.right,
      buttons,
      catLeftMargin: catBtn.left - catPanel.left,
      catRightMargin: catPanel.right - catBtn.right,
      headingChecks,
      policyStacked: policyDesc.top >= policyBadge.bottom - 1,
      iconCount: visibleInfoIcons.length,
      maxIconDelta: Math.max(...visibleInfoIcons.map((i) => i.delta)),
      minIconWidth: Math.min(...visibleInfoIcons.map((i) => i.width)),
      fonts: {
        intent: fontPx("#workflow-profile-intent"),
        independent: fontPx("#card-workflow .workflow-independent-note"),
        overrideLabel: fontPx(".workflow-advanced-control label"),
        overrideSmall: fontPx(".workflow-advanced-control small"),
        presetBtn: fontPx(".workflow-preset-button"),
        optionLabel: fontPx("#card-workflow .feature-option-label"),
        featureNote: fontPx("#card-workflow .feature-note"),
      },
    };
  });

  // Switch geometry: FOCUSED & EXPLORE fit cleanly inside track without colliding
  expect(advancedGeom.switchOverflow).toBeLessThanOrEqual(1);
  expect(advancedGeom.focusedLeftInset).toBeGreaterThanOrEqual(0);
  expect(advancedGeom.exploreRightInset).toBeGreaterThanOrEqual(0);
  expect(advancedGeom.switchGap).toBeGreaterThanOrEqual(-1);

  // Action buttons: zero horizontal clipping, SCAN CATALOGUE fills panel width symmetrically
  for (const btn of advancedGeom.buttons) {
    expect(btn.overflow, `${btn.id} clipped text`).toBeLessThanOrEqual(1);
  }
  expect(
    Math.abs(advancedGeom.catLeftMargin - advancedGeom.catRightMargin),
  ).toBeLessThanOrEqual(2);

  // Card headings sit cleanly inside their top borders (zero legend straddle)
  for (const check of advancedGeom.headingChecks) {
    expect(
      check.topInset,
      `${check.id} heading cuts top border`,
    ).toBeGreaterThanOrEqual(8);
  }

  // POLICY DEFINED badge stacks cleanly above its explanation
  expect(advancedGeom.policyStacked).toBe(true);

  // Every visible ? info-icon stays circular (zero squashed ovals)
  expect(advancedGeom.iconCount).toBeGreaterThan(10);
  expect(advancedGeom.maxIconDelta).toBeLessThanOrEqual(1.5);
  expect(advancedGeom.minIconWidth).toBeGreaterThanOrEqual(16);

  // Feature-card typography is genuinely readable (>= 12px)
  expect(advancedGeom.fonts.intent).toBeGreaterThanOrEqual(12.5);
  expect(advancedGeom.fonts.independent).toBeGreaterThanOrEqual(12.5);
  expect(advancedGeom.fonts.overrideLabel).toBeGreaterThanOrEqual(12.5);
  expect(advancedGeom.fonts.overrideSmall).toBeGreaterThanOrEqual(12);
  expect(advancedGeom.fonts.presetBtn).toBeGreaterThanOrEqual(12);
  expect(advancedGeom.fonts.optionLabel).toBeGreaterThanOrEqual(12.5);
  expect(advancedGeom.fonts.featureNote).toBeGreaterThanOrEqual(12.5);

  // 2. Narrow mobile viewport (390x844): Guided Step 2 stacks cleanly with zero overflow
  await page.locator("#view-guided").click();
  await page.setViewportSize({ width: 390, height: 844 });
  const guidedMobile = await page.evaluate(() => {
    const choices = [
      ...document.querySelectorAll("#guided-workflow-presets .guided-choice"),
    ];
    const research = choices[4].getBoundingClientRect();
    const evidence = document
      .querySelector("#guided-step-depth .guided-evidence-control")
      .getBoundingClientRect();
    const journey = document.querySelector("#guided-journey");
    return {
      stacked: evidence.top >= research.bottom - 1,
      journeyOverflow: journey.scrollWidth - journey.clientWidth,
    };
  });
  expect(guidedMobile.stacked).toBe(true);
  expect(guidedMobile.journeyOverflow).toBeLessThanOrEqual(1);
});
