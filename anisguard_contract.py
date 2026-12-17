# GENERATED from capability_ledger.json by
# scripts/generate_capability_docs.py. DO NOT EDIT DIRECTLY.
"""Generated AnisGuard product and runtime identity constants."""

PRODUCT_NAME = "AnisGuard"
PRODUCT_VERSION = "3.5.0"
MCP_SERVER_NAME = "anisguard-memory"
MCP_PROTOCOL = "2024-11-05"
PYTHON_REFERENCE_IMPLEMENTATION = "python_reference"
PYTHON_REFERENCE_VERSION = "1.9.0"
NATIVE_IMPLEMENTATION = "native_cpp"
NATIVE_VERSION = "1.11.2"
BUILD_PROVENANCE = "generated_from_capability_ledger@2026-12-02.v3.5.0-world-class-verified.1"
SCHEMAS = {
    "agent_launch_manifest": 1,
    "capability_ledger": 1,
    "client_capability": 1,
    "context_estimate": 1,
    "evidence_gap_plan": 1,
    "global_context": 1,
    "hela_consolidation": 1,
    "hela_state": 2,
    "memory_health": 2,
    "memory_lifecycle": 1,
    "plugin_context": 3,
    "query_decomposition": 1,
    "real_task_replay": 1,
    "workflow_contract": 1,
    "working_set": 1
}
WORKFLOW_DEPTH_MINIMUM = 0
WORKFLOW_DEPTH_MAXIMUM = 100
WORKFLOW_DEPTH_DEFAULT = 50
WORKFLOW_DEFAULT_PROFILE = "balanced"
WORKFLOW_CONTROL = {'advanced_overrides': ['query_branches',
                        'gap_cycles',
                        'hypothesis_frontier',
                        'relationship_depth',
                        'memory_tier_policy',
                        'retrieval_mode',
                        'hela_process_mode',
                        'reflection_policy',
                        'checkpoint_interval',
                        'response_detail'],
 'calibration': {'basis': 'bounded_codex_minimal_research_pair_plus_synthetic_retrieval_plus_t606_measurement_contract_pilot',
                 'measurement_contract': {'aggregation_order': ['matched task and '
                                                                'variant runs',
                                                                'task class within one '
                                                                'repository',
                                                                'conversation rolling '
                                                                'trend',
                                                                'repository trend',
                                                                'reviewed workspace '
                                                                'workflow preference'],
                                          'evidence_boundaries': {'legacy_rag_telemetry': 'Historical '
                                                                                          'local '
                                                                                          'compression '
                                                                                          'aggregate '
                                                                                          'only; '
                                                                                          'excluded '
                                                                                          'from '
                                                                                          'task/profile '
                                                                                          'calibration '
                                                                                          'because '
                                                                                          'it '
                                                                                          'lacks '
                                                                                          'run, '
                                                                                          'scope, '
                                                                                          'client, '
                                                                                          'and '
                                                                                          'native-process '
                                                                                          'provenance.',
                                                                  'local_context_bytes': 'Measured '
                                                                                         'local '
                                                                                         'packet, '
                                                                                         'instruction, '
                                                                                         'launch-payload, '
                                                                                         'or '
                                                                                         'controlled-run '
                                                                                         'bytes '
                                                                                         'with '
                                                                                         'source '
                                                                                         'labels; '
                                                                                         'unavailable '
                                                                                         'components '
                                                                                         'remain '
                                                                                         'unavailable.',
                                                                  'local_token_estimate': 'Optional '
                                                                                          'tokenizer-independent '
                                                                                          'local '
                                                                                          'range '
                                                                                          'or '
                                                                                          'heuristic, '
                                                                                          'never '
                                                                                          'provider '
                                                                                          'billing '
                                                                                          'evidence.',
                                                                  'provider_reported_usage': 'Nullable '
                                                                                             'and '
                                                                                             'accepted '
                                                                                             'only '
                                                                                             'with '
                                                                                             'explicit '
                                                                                             'client '
                                                                                             'or '
                                                                                             'provider '
                                                                                             'provenance.'},
                                          'owner_requirement': 'Determine over time '
                                                               'where additional '
                                                               'context stops '
                                                               'improving real work '
                                                               'and begins adding '
                                                               'noise, loops, latency, '
                                                               'unsupported claims, '
                                                               'duplication, or '
                                                               'unjustified cost.',
                                          'primary_unit': 'task_version_x_execution_variant_x_client_model_x_run',
                                          'privacy': {'aggregate_results_only': True,
                                                      'credentials_stored': False,
                                                      'cross_repository_join_automatic': False,
                                                      'free_text_preference_rationale_stored': False,
                                                      'raw_chats_stored': False,
                                                      'raw_prompts_stored': False,
                                                      'raw_responses_stored': False,
                                                      'review_required': True,
                                                      'source_bodies_stored': False},
                                          'required_metrics': ['task_success',
                                                               'relevant_questions',
                                                               'evidence_recall',
                                                               'unsupported_claims',
                                                               'repeated_loops',
                                                               'local_context_bytes',
                                                               'tool_calls',
                                                               'wall_latency_ms',
                                                               'developer_preference'],
                                          'required_variants': ['no_anisguard_baseline',
                                                                'minimal',
                                                                'focused',
                                                                'balanced',
                                                                'exploratory',
                                                                'research'],
                                          'revision': '2026-09-06.t606.2',
                                          'schema_version': 1,
                                          'selection': {'automatic_default_promotion': False,
                                                        'automatic_knee_selection': False,
                                                        'candidate_definition': 'A '
                                                                                'non-dominated '
                                                                                'task-class '
                                                                                'region '
                                                                                'that '
                                                                                'preserves '
                                                                                'success '
                                                                                'and '
                                                                                'evidence '
                                                                                'support '
                                                                                'while '
                                                                                'reducing '
                                                                                'unsupported '
                                                                                'claims, '
                                                                                'loops, '
                                                                                'local '
                                                                                'context '
                                                                                'bytes, '
                                                                                'tool '
                                                                                'calls, '
                                                                                'and '
                                                                                'latency.',
                                                        'method': 'hard_quality_gates_then_pareto_frontier',
                                                        'owner_review_required': True,
                                                        'universal_token_cap': False},
                                          'status': 'pilot',
                                          'strata': ['task_class',
                                                     'repository_snapshot',
                                                     'conversation_stage',
                                                     'client',
                                                     'model',
                                                     'build_provenance',
                                                     'workflow_contract_revision',
                                                     'evidence_allowance',
                                                     'observed_at']},
                 'rule': 'Numeric presets are transparent starting values, not claims '
                         'of provider reasoning control or empirically optimal '
                         'defaults.',
                 'stable_defaults_require': ['versioned multi-task all-profile dogfood '
                                             'in T606',
                                             'multi-run retrieval quality and latency '
                                             'benchmarks',
                                             'advertised-client and '
                                             'restart-persistence matrix in T702'],
                 'status': 'provisional'},
 'codex_auto_compaction': {'application': 'preference_only_until_an_explicit_repository_config_transaction',
                           'claim_boundary': 'The input bounds prevent invalid values; '
                                             'they are not recommendations. Host '
                                             'default remains selected until the '
                                             'developer supplies a threshold, and no '
                                             'saved preference proves a running client '
                                             'loaded it.',
                           'default_mode': 'host_default',
                           'maximum_input_validation_tokens': 10000000,
                           'minimum_input_validation_tokens': 1,
                           'modes': ['host_default', 'custom_threshold'],
                           'preference_store': '~/.anisguard/config.json',
                           'preset_thresholds': [],
                           'restart_required_after_application': True,
                           'schema_version': 1,
                           'scopes': ['total', 'body_after_prefix'],
                           'settings': ['model_auto_compact_token_limit',
                                        'model_auto_compact_token_limit_scope'],
                           'status': 'documented_optional_experiment',
                           'supported_client': 'codex',
                           'unsupported_clients': ['antigravity',
                                                   'claude',
                                                   'cursor',
                                                   'vscode_copilot']},
 'controls': [{'description': 'Native upper bound on the deduplicated structural '
                              'question set; it remains an instruction-side upper '
                              'bound for broader hypothesis handling.',
               'enforcement_class': 'native_and_instruction',
               'enforcement_status': 'available',
               'id': 'query_branches',
               'label': 'Question branches',
               'maximum': 16,
               'minimum': 1,
               'type': 'integer'},
              {'description': 'Native per-call upper bound for caller-attested '
                              'missing-information follow-up retrieval and an '
                              'instruction-side maximum across a stateless client '
                              'session.',
               'enforcement_class': 'native_and_instruction',
               'enforcement_status': 'available',
               'id': 'gap_cycles',
               'label': 'Evidence-gap cycles',
               'maximum': 12,
               'minimum': 0,
               'type': 'integer'},
              {'description': 'Maximum unresolved alternatives tracked together before '
                              'consolidation.',
               'enforcement_class': 'instruction_backed',
               'enforcement_status': 'available',
               'id': 'hypothesis_frontier',
               'label': 'Hypothesis frontier',
               'maximum': 24,
               'minimum': 1,
               'type': 'integer'},
              {'description': 'Soft depth for following relevant code, evidence, '
                              'memory, or concept relationships.',
               'enforcement_class': 'instruction_backed',
               'enforcement_status': 'available',
               'id': 'relationship_depth',
               'label': 'Relationship depth',
               'maximum': 8,
               'minimum': 0,
               'type': 'integer'},
              {'description': 'Order and breadth for bounded repository memory '
                              'retrieval; it never grants access outside the bound '
                              'repository.',
               'enforcement_class': 'instruction_backed',
               'enforcement_status': 'available',
               'id': 'memory_tier_policy',
               'label': 'Repository memory policy',
               'type': 'enum',
               'values': ['core_then_source',
                          'core_episodic_then_source',
                          'all_repository',
                          'all_repository_plus_archive',
                          'archive_with_current_validation']},
              {'description': 'Select lexical retrieval, adaptive expansion, or '
                              'association-aware exploration when supported.',
               'enforcement_class': 'native_and_instruction',
               'enforcement_status': 'available',
               'id': 'retrieval_mode',
               'label': 'Retrieval mode',
               'type': 'enum',
               'values': ['lexical', 'adaptive', 'associative']},
              {'description': 'Set the native process boundary: off disables '
                              'association use, read-only permits association '
                              'retrieval without graph updates, and learn permits '
                              'bounded generated-state co-activation. A changed mode '
                              'requires the client process to restart.',
               'enforcement_class': 'native_process_environment',
               'enforcement_status': 'available',
               'id': 'hela_process_mode',
               'label': 'HeLa process mode',
               'type': 'enum',
               'values': ['off', 'read_only', 'learn']},
              {'description': 'When to compare results with expectations, surface '
                              'contradictions, and revise the next action.',
               'enforcement_class': 'instruction_backed',
               'enforcement_status': 'available',
               'id': 'reflection_policy',
               'label': 'Reflection checkpoints',
               'type': 'enum',
               'values': ['final_only', 'milestone', 'each_gap_cycle']},
              {'description': 'Soft checkpoint cadence measured in Antigravity '
                              'PostInvocation events; it is not a tool-call or '
                              'model-call count, hard termination cap, or mutation '
                              'permission.',
               'enforcement_class': 'checkpoint_hook',
               'enforcement_status': 'available',
               'id': 'checkpoint_interval',
               'label': 'Checkpoint interval',
               'maximum': 128,
               'minimum': 1,
               'type': 'integer'},
              {'description': 'Requested answer detail while preserving evidence '
                              "honesty and the client's active authority chain.",
               'enforcement_class': 'instruction_backed',
               'enforcement_status': 'available',
               'id': 'response_detail',
               'label': 'Response detail',
               'type': 'enum',
               'values': ['brief', 'concise', 'standard', 'detailed', 'expansive']}],
 'depth': {'default_profile': 'balanced',
           'default_value': 50,
           'maximum': 100,
           'minimum': 0},
 'evidence_gap_planning': {'boundaries': {'automatic_memory_promotion': False,
                                          'cross_call_sequence_enforced': False,
                                          'numerical_limits_calibrated': False,
                                          'query_text_persisted': False,
                                          'semantic_sufficiency_inferred': False,
                                          'source_text_persisted': False,
                                          'working_frontier_written': False},
                           'mode': 'caller_attested_stateless',
                           'required_together': ['preliminary_query_id',
                                                 'gap_source_question_id',
                                                 'gap_query',
                                                 'gap_reason',
                                                 'gap_cycle'],
                           'schema_version': 1,
                           'scope': 'current_request',
                           'status': 'provisional',
                           'stop_condition': 'Open at most one extra exact-scope '
                                             'retrieval branch per valid call; stop '
                                             'when no explicit gap is supplied, '
                                             'metadata is incomplete or mismatched, '
                                             'the gap duplicates a preliminary '
                                             'question, gap cycles are disabled, or '
                                             'the supplied cycle exceeds the active '
                                             'profile cap.',
                           'strategy_version': 'explicit-gap-v1'},
 'frontend_control': 'workflow-depth-slider',
 'frontend_element_id': 'slider-workflow-depth',
 'planned_controls': [{'enforcement_class': 'unavailable',
                       'id': 'working_set_capacity_ttl',
                       'label': 'Working-set capacity and TTL',
                       'reason': 'T301/T305 provide explicit core transactions and a '
                                 'Python-backed working-frontier UI; workflow-profile '
                                 'binding and configurable capacity/TTL controls '
                                 'remain unavailable.'},
                      {'enforcement_class': 'unavailable',
                       'id': 'skill_agent_bundle',
                       'label': 'Active skill and agent bundle',
                       'reason': 'Catalogue provenance and client compatibility '
                                 'controls are scheduled for Day 5.'}],
 'query_decomposition': {'boundaries': {'automatic_memory_promotion': False,
                                        'gap_retrieval_implemented': True,
                                        'numerical_limits_calibrated': False,
                                        'ordinary_conjunction_split': False,
                                        'query_text_persisted': False},
                         'complexity_signals': ['multiple_non_empty_lines',
                                                'explicit_list_items',
                                                'step_markers',
                                                'semicolon_clauses',
                                                'multiple_question_clauses'],
                         'mode': 'deterministic_non_llm',
                         'schema_version': 1,
                         'scope': 'current_request',
                         'source': 'caller_query',
                         'status': 'provisional',
                         'stop_condition': 'Stop after the preliminary exact-scope '
                                           'retrieval. A later call may add one '
                                           'caller-attested unresolved-gap branch only '
                                           'under the evidence_gap_planning contract.',
                         'strategy_version': 'structural-v1'},
 'schema_version': 1,
 'separate_from': ['local evidence packet budget',
                   'action autonomy and permissions',
                   'repository scope and recovery invariants'],
 'status': 'source_contract'}
QUERY_DECOMPOSITION = {'boundaries': {'automatic_memory_promotion': False,
                'gap_retrieval_implemented': True,
                'numerical_limits_calibrated': False,
                'ordinary_conjunction_split': False,
                'query_text_persisted': False},
 'complexity_signals': ['multiple_non_empty_lines',
                        'explicit_list_items',
                        'step_markers',
                        'semicolon_clauses',
                        'multiple_question_clauses'],
 'mode': 'deterministic_non_llm',
 'schema_version': 1,
 'scope': 'current_request',
 'source': 'caller_query',
 'status': 'provisional',
 'stop_condition': 'Stop after the preliminary exact-scope retrieval. A later call may '
                   'add one caller-attested unresolved-gap branch only under the '
                   'evidence_gap_planning contract.',
 'strategy_version': 'structural-v1'}
EVIDENCE_GAP_PLANNING = {'boundaries': {'automatic_memory_promotion': False,
                'cross_call_sequence_enforced': False,
                'numerical_limits_calibrated': False,
                'query_text_persisted': False,
                'semantic_sufficiency_inferred': False,
                'source_text_persisted': False,
                'working_frontier_written': False},
 'mode': 'caller_attested_stateless',
 'required_together': ['preliminary_query_id',
                       'gap_source_question_id',
                       'gap_query',
                       'gap_reason',
                       'gap_cycle'],
 'schema_version': 1,
 'scope': 'current_request',
 'status': 'provisional',
 'stop_condition': 'Open at most one extra exact-scope retrieval branch per valid '
                   'call; stop when no explicit gap is supplied, metadata is '
                   'incomplete or mismatched, the gap duplicates a preliminary '
                   'question, gap cycles are disabled, or the supplied cycle exceeds '
                   'the active profile cap.',
 'strategy_version': 'explicit-gap-v1'}
WORKFLOW_PROFILES = [
    {
        "behavior": [
            "single retrieval query",
            "lexical retrieval by default",
            "HeLa association and learning disabled at the process boundary",
            "no automatic gap cycle",
            "compact answer",
            "manual durable checkpoint"
        ],
        "id": "minimal",
        "intent": "Fast, concise work with the smallest relevant local packet.",
        "label": "Minimal",
        "preset_value": 10,
        "range_max": 19,
        "range_min": 0,
        "recommended_evidence_percent": 10,
        "settings": {
            "checkpoint_interval": 6,
            "gap_cycles": 0,
            "hela_process_mode": "off",
            "hypothesis_frontier": 1,
            "memory_tier_policy": "core_then_source",
            "query_branches": 1,
            "reflection_policy": "final_only",
            "relationship_depth": 0,
            "response_detail": "brief",
            "retrieval_mode": "lexical"
        }
    },
    {
        "behavior": [
            "bounded repository memory",
            "association retrieval allowed without generated-state learning",
            "one gap check",
            "small working frontier",
            "focused verification",
            "manual global retrieval"
        ],
        "id": "focused",
        "intent": "Contained engineering with one verification or missing-information pass.",
        "label": "Focused",
        "preset_value": 30,
        "range_max": 39,
        "range_min": 20,
        "recommended_evidence_percent": 25,
        "settings": {
            "checkpoint_interval": 12,
            "gap_cycles": 1,
            "hela_process_mode": "read_only",
            "hypothesis_frontier": 2,
            "memory_tier_policy": "core_episodic_then_source",
            "query_branches": 1,
            "reflection_policy": "final_only",
            "relationship_depth": 1,
            "response_detail": "concise",
            "retrieval_mode": "adaptive"
        }
    },
    {
        "behavior": [
            "query decomposition when useful",
            "adaptive repository retrieval",
            "bounded HeLa co-activation learning enabled",
            "explicit in-session question and evidence accounting",
            "result-versus-expectation reflection",
            "reviewed checkpoint proposal"
        ],
        "id": "balanced",
        "intent": "General development with explicit questions, evidence, and reflection.",
        "label": "Balanced",
        "preset_value": 50,
        "range_max": 59,
        "range_min": 40,
        "recommended_evidence_percent": 50,
        "settings": {
            "checkpoint_interval": 24,
            "gap_cycles": 2,
            "hela_process_mode": "learn",
            "hypothesis_frontier": 4,
            "memory_tier_policy": "all_repository",
            "query_branches": 3,
            "reflection_policy": "milestone",
            "relationship_depth": 2,
            "response_detail": "standard",
            "retrieval_mode": "adaptive"
        }
    },
    {
        "behavior": [
            "multi-branch question decomposition",
            "association-aware expansion when process mode permits",
            "multiple gap-planning cycles",
            "contradiction tracking",
            "less frequent PostInvocation checkpoints"
        ],
        "id": "exploratory",
        "intent": "Broad investigation across competing hypotheses without premature convergence.",
        "label": "Exploratory",
        "preset_value": 70,
        "range_max": 79,
        "range_min": 60,
        "recommended_evidence_percent": 75,
        "settings": {
            "checkpoint_interval": 40,
            "gap_cycles": 4,
            "hela_process_mode": "learn",
            "hypothesis_frontier": 8,
            "memory_tier_policy": "all_repository_plus_archive",
            "query_branches": 5,
            "reflection_policy": "each_gap_cycle",
            "relationship_depth": 3,
            "response_detail": "detailed",
            "retrieval_mode": "associative"
        }
    },
    {
        "behavior": [
            "larger in-session working frontier",
            "explicit alternative models and falsifiers",
            "deep relationship and archive retrieval",
            "no automatic global-memory bootstrap",
            "periodic context curation instead of hard loop suppression"
        ],
        "id": "research",
        "intent": "Long-horizon physics, mathematical, architectural, or forensic inquiry.",
        "label": "Research",
        "preset_value": 90,
        "range_max": 100,
        "range_min": 80,
        "recommended_evidence_percent": 100,
        "settings": {
            "checkpoint_interval": 64,
            "gap_cycles": 6,
            "hela_process_mode": "learn",
            "hypothesis_frontier": 12,
            "memory_tier_policy": "archive_with_current_validation",
            "query_branches": 8,
            "reflection_policy": "each_gap_cycle",
            "relationship_depth": 4,
            "response_detail": "expansive",
            "retrieval_mode": "associative"
        }
    }
]
AGENT_LAUNCH_POLICY = {'default_fork_turns': 'none',
 'enforcement': {'caller_launch_behavior': 'instruction_guided',
                 'codex_limitation': 'AnisGuard cannot intercept or rewrite Codex '
                                     'spawn_agent calls; the caller must use the '
                                     'validated manifest and pass fork_turns '
                                     'explicitly.',
                 'fork_mode_capability': 'observed_session_schema_snapshot',
                 'host_observation': 'not_observed_by_http_backend',
                 'host_spawn_interception': 'unavailable',
                 'manifest_validation': 'backend_enforced'},
 'fork_modes': [{'host_supported': True,
                 'id': 'none',
                 'label': 'No parent turns',
                 'requires_context_cost_preview': False,
                 'requires_owner_approval': False,
                 'requires_preview_ack': False,
                 'tool_value': 'none'},
                {'host_support_reason': 'Current active Codex spawn_agent schema '
                                        'accepts fork_turns only as none or all.',
                 'host_supported': False,
                 'id': 'recent',
                 'label': 'Bounded recent turns',
                 'requires_context_cost_preview': True,
                 'requires_owner_approval': False,
                 'requires_preview_ack': False,
                 'tool_value': 'positive_count_string'},
                {'host_supported': True,
                 'id': 'all',
                 'label': 'All parent turns',
                 'requires_context_cost_preview': True,
                 'requires_owner_approval': True,
                 'requires_preview_ack': True,
                 'tool_value': 'all'}],
 'frontend_control': 'agent-launch-preview',
 'host_capability_observation': {'host': 'Codex',
                                 'observed_on': '2026-10-20',
                                 'scope': 'current active host session; recheck after '
                                          'tooling schema changes',
                                 'source': 'active callable host tool schema exposed '
                                           'to this session',
                                 'state': 'observed_active_callable_tool_schema',
                                 'supported_modes': ['none', 'all'],
                                 'tool': 'spawn_agent'},
 'manifest': {'preview_only': True,
              'required_fields': ['schema_version',
                                  'manifest_id',
                                  'repo_scope',
                                  'agent_id',
                                  'task',
                                  'host_capability',
                                  'fork_turns',
                                  'context_cost_preview',
                                  'owner_approval',
                                  'workflow',
                                  'evidence_allowance',
                                  'working_frontier',
                                  'memory_boundaries',
                                  'enforcement'],
              'scope': 'one canonical repository and one delegated agent',
              'writes_repository_state': False},
 'memory_boundaries': {'automatic_promotion': False,
                       'frontier_is_memory_tier': False,
                       'global_allowed_context': ['system_context', 'workflow_context'],
                       'global_tiers': ['global_core.md',
                                        'global_episodic.md',
                                        'global_archival.md'],
                       'repository_tiers': ['core_memory.md',
                                            'episodic_memory.md',
                                            'archival_memory.md']},
 'recent_turns': {'default_value': 3, 'maximum': 8, 'minimum': 1},
 'schema_version': 1,
 'separate_from': ['workflow depth and its question, gap, hypothesis, and reflection '
                   'targets',
                   'local evidence packet allowance',
                   'action autonomy and permissions',
                   'durable repository and global memory'],
 'status': 'source_contract',
 'working_frontier': {'durable_memory_tier': False,
                      'expires': 'agent_completion_or_host_session_end',
                      'fields': ['goal',
                                 'questions',
                                 'hypotheses',
                                 'evidence_requirements',
                                 'evidence_pointers',
                                 'gaps',
                                 'contradictions',
                                 'pending_choices',
                                 'next_actions'],
                      'lifecycle': 'temporary_launch_payload',
                      'maximum_item_characters': 512,
                      'maximum_items_per_list': 16,
                      'persistence': 'not_written_by_preview'}}
WORKING_SET_POLICY = {'capacity': {'maximum_detail_characters': 4096,
              'maximum_document_bytes': 131072,
              'maximum_items_per_section': 32,
              'maximum_list_item_characters': 512,
              'maximum_list_items': 16,
              'maximum_summary_characters': 1024,
              'maximum_total_items': 128},
 'common_entry_fields': ['id',
                         'summary',
                         'status',
                         'source',
                         'created_at',
                         'updated_at'],
 'conversation_insight_import': {'candidate_relative_directory': '.agents/working/conversation-insights',
                                 'forbidden_content': ['raw prompts',
                                                       'raw conversations',
                                                       'source dumps',
                                                       'credentials',
                                                       'secrets',
                                                       'unreviewed model claims'],
                                 'forbidden_field_names': ['prompt',
                                                           'raw_prompt',
                                                           'conversation',
                                                           'transcript',
                                                           'source_dump',
                                                           'credential',
                                                           'credentials',
                                                           'secret',
                                                           'secrets',
                                                           'messages'],
                                 'global_candidate_policy': {'allowed_context_types': ['workflow_preference',
                                                                                       'machine_capability',
                                                                                       'installed_client_fact',
                                                                                       'operating_playbook',
                                                                                       'system_change'],
                                                             'context_type_required': True,
                                                             'owner_scope_attestation_required': True,
                                                             'repository_facts_forbidden': True,
                                                             'writes_global_memory': False},
                                 'insight_types': ['question',
                                                   'hypothesis',
                                                   'decision',
                                                   'preference',
                                                   'failure',
                                                   'open_loop'],
                                 'is_memory_tier': False,
                                 'limits': {'maximum_candidate_bytes': 131072,
                                            'maximum_details_characters': 3000,
                                            'maximum_insights': 32,
                                            'maximum_reviewer_characters': 128,
                                            'maximum_source_locator_characters': 256,
                                            'maximum_source_locators': 32,
                                            'maximum_summary_characters': 1000},
                                 'lock_relative_path': '.agents/working/conversation-insight.lock',
                                 'optional_insight_fields': ['details',
                                                             'global_context_type'],
                                 'promotion': {'automatic': False,
                                               'candidate_only': True,
                                               'global_memory_written': False,
                                               'repository_memory_written': False,
                                               'review_tasks': ['T304', 'T305']},
                                 'purpose': 'Turn explicitly reviewed conversation '
                                            'insights into scoped auxiliary candidates '
                                            'without copying or mutating the source '
                                            'chat.',
                                 'receipt_relative_directory': '.agents/working/conversation-insight-receipts',
                                 'required_insight_fields': ['id',
                                                             'type',
                                                             'scope',
                                                             'summary'],
                                 'required_provenance_fields': ['source_path',
                                                                'source_sha256',
                                                                'source_kind',
                                                                'source_observed_at',
                                                                'source_locators',
                                                                'reviewed_at',
                                                                'reviewer'],
                                 'review': {'automatic_summarization': False,
                                            'owner_review_required': True,
                                            'schema_and_hash_validation': 'backend_enforced',
                                            'semantic_scope_classification': 'reviewer_attested_instruction_guided'},
                                 'sampling': {'calibration': 'provisional',
                                              'catalogue': {'append_integrity': 'append_only_assumed_with_scope_identity_tail_and_record_guards',
                                                            'generated_state_relative_path': '.agents/working/conversation-catalogue-v1.json',
                                                            'generated_state_written_locally': True,
                                                            'is_memory_tier': False,
                                                            'lock_relative_path': '.agents/working/conversation-catalogue.lock',
                                                            'original_sources_mutated': False,
                                                            'partial_eof_policy': 'pending_newline',
                                                            'provider_savings_claim': False,
                                                            'query_text_persisted': False,
                                                            'source_byte_basis': 'logical_reader_bytes',
                                                            'source_text_persisted': False,
                                                            'state_kind': 'generated_metadata_offsets',
                                                            'unknown_existing_state': 'refuse_preserve_and_report'},
                                              'clients': ['codex', 'antigravity'],
                                              'complete_conversations_copied': False,
                                              'credential_like_values_redacted': True,
                                              'durable_memory_written': False,
                                              'exact_workspace_match_required': True,
                                              'excluded_sections': ['developer and '
                                                                    'system '
                                                                    'instructions',
                                                                    'model reasoning '
                                                                    'and thinking',
                                                                    'assistant '
                                                                    'commentary '
                                                                    'fragments',
                                                                    'tool calls and '
                                                                    'outputs',
                                                                    'injected client '
                                                                    'context',
                                                                    'duplicate text'],
                                              'included_sections': ['user request',
                                                                    'final assistant '
                                                                    'outcome'],
                                              'limits': {'maximum_discovered_sources': 64,
                                                         'maximum_line_bytes': 1048576,
                                                         'maximum_metadata_scan_bytes': 1048576,
                                                         'maximum_packet_bytes': 65536,
                                                         'maximum_query_characters': 32768,
                                                         'maximum_query_intent_characters': 1000,
                                                         'maximum_sampled_sources': 24,
                                                         'maximum_section_characters': 1400,
                                                         'maximum_sections': 12,
                                                         'maximum_total_source_bytes': 268435456,
                                                         'minimum_sources_per_available_client': 4},
                                              'native_composition': {'behavior_acceptance': 'fresh_primary_client_behavior_verified_2026_09_03',
                                                                     'client_loaded_state': 'fresh_codex_and_antigravity_verified_with_t306.2',
                                                                     'consumer': 'existing '
                                                                                 'native '
                                                                                 'MCP '
                                                                                 'runtime',
                                                                     'current_request_argument': 'optional '
                                                                                                 'current_request; '
                                                                                                 'bootstrap '
                                                                                                 'semantic '
                                                                                                 'cues '
                                                                                                 'are '
                                                                                                 'used '
                                                                                                 'when '
                                                                                                 'omitted',
                                                                     'entry_point': 'begin_session',
                                                                     'host_invocation': 'instruction_guided',
                                                                     'latest_antigravity_acceptance': 'Antigravity '
                                                                                                      '2.12.0 '
                                                                                                      'loaded '
                                                                                                      'T306.2 '
                                                                                                      'at '
                                                                                                      'the '
                                                                                                      'exact '
                                                                                                      'workspace-shield '
                                                                                                      'scope, '
                                                                                                      'reported '
                                                                                                      'healthy '
                                                                                                      '3+3 '
                                                                                                      'memory, '
                                                                                                      'and '
                                                                                                      'returned '
                                                                                                      '6 '
                                                                                                      'conversation-context '
                                                                                                      'sections; '
                                                                                                      'see '
                                                                                                      'the '
                                                                                                      '20260903T160035Z '
                                                                                                      'upgrade '
                                                                                                      'receipt',
                                                                     'missing_runtime_behavior': 'explicit '
                                                                                                 'unavailable '
                                                                                                 'state '
                                                                                                 'without '
                                                                                                 'simulated '
                                                                                                 'context',
                                                                     'packet_limit': 'minimum '
                                                                                     'of '
                                                                                     'the '
                                                                                     'active '
                                                                                     'native '
                                                                                     'evidence '
                                                                                     'allowance '
                                                                                     'and '
                                                                                     'the '
                                                                                     'provisional '
                                                                                     'conversation '
                                                                                     'packet '
                                                                                     'maximum',
                                                                     'query_text_stored': False,
                                                                     'runtime_adapter': 'existing '
                                                                                        'packaged '
                                                                                        'conversation_insights.py '
                                                                                        'Python '
                                                                                        'sidecar',
                                                                     'scope_enforcement': 'native '
                                                                                          'repo_scope '
                                                                                          'equality '
                                                                                          'followed '
                                                                                          'by '
                                                                                          'Python '
                                                                                          'exact '
                                                                                          'client-metadata '
                                                                                          'matching',
                                                                     'source_state': 'implemented_and_transient_protocol_proven'},
                                              'original_sources_mutated': False,
                                              'output_is_memory_tier': False,
                                              'output_persisted': False,
                                              'read_only': True,
                                              'relevance_signals': ['exact repository '
                                                                    'scope',
                                                                    'recency',
                                                                    'current-query '
                                                                    'overlap',
                                                                    'bounded '
                                                                    'repository '
                                                                    'relationship',
                                                                    'correction',
                                                                    'constraint',
                                                                    'decision',
                                                                    'open loop',
                                                                    'failure',
                                                                    'verified outcome'],
                                              'selection_floors': ['newest sources per '
                                                                   'available client',
                                                                   'highest-relevance '
                                                                   'section first and '
                                                                   'best available '
                                                                   'section per client '
                                                                   'before remaining '
                                                                   'relevance order'],
                                              'status': 'implemented_read_only_sampling_and_native_session_composition_source',
                                              'workspace_match': 'exact_canonical_path_from_client_metadata'},
                                 'scope_values': ['repository', 'system_workflow'],
                                 'separate_from': ['source conversations',
                                                   'repository core, episodic, and '
                                                   'archival memory',
                                                   'shared global core, episodic, and '
                                                   'archival memory',
                                                   'working-set current-task state',
                                                   'per-agent fork context',
                                                   'automatic memory promotion'],
                                 'source_policy': {'content_copied': False,
                                                   'content_parsed': False,
                                                   'explicit_path_required': True,
                                                   'maximum_source_bytes': 268435456,
                                                   'read_only': True,
                                                   'source_kinds': ['codex_session',
                                                                    'antigravity_conversation',
                                                                    'chat_export',
                                                                    'handoff',
                                                                    'other']},
                                 'status': 'implemented_python_candidate_transactions_read_only_sampling_and_native_session_composition',
                                 'transactions': {'apply_requires_exact_preview_ack': True,
                                                  'atomic_create': True,
                                                  'operations': ['inspect',
                                                                 'preview_import',
                                                                 'apply_import',
                                                                 'reverse'],
                                                  'pending_receipt_before_mutation': True,
                                                  'post_hash_verification': True,
                                                  'preview_writes_state': False,
                                                  'reverse_preserves_candidate_bytes': True,
                                                  'source_drift_refusal': True,
                                                  'stale_lock_fails_closed': True,
                                                  'target_drift_refusal': True}},
 'default_status': 'active',
 'expiry': {'automatic_transition': False,
            'frontend_task': 'T305',
            'inspect_reports_effective_expiry': True,
            'transition_status': 'implemented_explicit_receipted_expiry_no_automatic_mutation',
            'transition_task': 'T305'},
 'forbidden_content': ['raw prompts',
                       'raw conversations',
                       'source dumps',
                       'credentials',
                       'secrets',
                       'unverifiable conclusions'],
 'forbidden_field_names': ['prompt',
                           'raw_prompt',
                           'conversation',
                           'transcript',
                           'source_dump',
                           'credential',
                           'credentials',
                           'secret',
                           'secrets'],
 'frontend': {'checkpoint_apply_control': 'not_exposed',
              'client_loaded': 'not_tested_requires_fresh_client',
              'operations': ['inspect',
                             'edit',
                             'expire',
                             'clear',
                             'reverse',
                             'propose_checkpoint'],
              'powershell_backend': 'unavailable_truthful_status',
              'python_backend': 'available',
              'status': 'implemented_python_backend'},
 'goal': {'required_fields': ['summary', 'success_condition', 'status'],
          'status_values': ['active', 'blocked', 'achieved']},
 'is_memory_tier': False,
 'lock_relative_path': '.agents/working/transaction.lock',
 'promotion': {'allowed_path': 'Explicit reviewed checkpoint or global candidate only.',
               'automatic': False,
               'checkpoint_proposal': {'confidence_values': ['verified',
                                                             'likely',
                                                             'uncertain'],
                                       'global_memory_written': False,
                                       'host_invocation': 'instruction_guided',
                                       'http_backend_invokes_native_tool': False,
                                       'kind_values': ['decision',
                                                       'fix',
                                                       'handoff',
                                                       'blocker',
                                                       'discovery'],
                                       'maximum_evidence_characters': 300,
                                       'maximum_next_step_characters': 200,
                                       'maximum_summary_characters': 500,
                                       'native_tool': 'record_memory_checkpoint',
                                       'repository_memory_written': False,
                                       'source_hash_required': True,
                                       'source_scope_required': True,
                                       'status': 'implemented_proposal_only'},
               'review_tasks': ['T303', 'T304', 'T305']},
 'purpose': 'Crash-resilient current goal, questions, hypotheses, evidence pointers, '
            'contradictions, pending decisions, and next actions.',
 'receipt_relative_directory': '.agents/working/receipts',
 'schema_version': 1,
 'section_optional_fields': {'contradictions': ['evidence_ids', 'details'],
                             'evidence_pointers': ['reference',
                                                   'observed_at',
                                                   'content_hash',
                                                   'details'],
                             'gaps': ['evidence_requirements', 'details'],
                             'hypotheses': ['falsifiers', 'details'],
                             'next_actions': ['dependencies',
                                              'retry_count',
                                              'evidence_requirements',
                                              'stop_condition',
                                              'details'],
                             'pending_decisions': ['options', 'details'],
                             'questions': ['parent_id', 'details'],
                             'tried_approaches': ['outcome',
                                                  'failure_cause',
                                                  'expires_at',
                                                  'details']},
 'sections': {'contradictions': ['open', 'resolved'],
              'evidence_pointers': ['supports', 'partial', 'conflicts'],
              'gaps': ['open', 'closed'],
              'hypotheses': ['active', 'supported', 'refuted'],
              'next_actions': ['pending', 'in_progress', 'done', 'blocked'],
              'pending_decisions': ['pending', 'decided'],
              'questions': ['open', 'answered', 'blocked'],
              'tried_approaches': ['succeeded', 'failed', 'inconclusive']},
 'separate_from': ['repository core, episodic, and archival memory tiers',
                   'shared global core, episodic, and archival memory tiers',
                   'temporary per-agent launch manifests',
                   'workflow depth and evidence allowance',
                   'action permissions and autonomous scheduling'],
 'source_kinds': ['owner', 'agent', 'tool', 'document', 'runtime'],
 'status': 'implemented_python_frontend_transactions',
 'status_values': ['active', 'paused', 'completed'],
 'target_relative_path': '.agents/working/working-set-v1.json',
 'transactions': {'apply_requires_exact_preview_ack': True,
                  'atomic_replace': True,
                  'clear_confirmation': 'CLEAR AUXILIARY WORKING SET',
                  'drift_refusal': True,
                  'editable_request_excludes_generated_fields': True,
                  'operations': ['inspect',
                                 'preview_update',
                                 'apply_update',
                                 'preview_expire',
                                 'expire',
                                 'preview_clear',
                                 'clear',
                                 'reverse'],
                  'pending_receipt_before_mutation': True,
                  'post_hash_verification': True,
                  'preview_writes_state': False,
                  'reverse_preserves_displaced_bytes': True,
                  'stale_lock_fails_closed': True},
 'ttl_seconds': {'default': 604800, 'maximum': 2592000, 'minimum': 3600}}
GLOBAL_CONTEXT_POLICY = {'config_key': 'global_context_mode',
 'context_types': [{'bootstrap': True,
                    'id': 'workflow_preference',
                    'label': 'Stable workflow preference'},
                   {'bootstrap': True,
                    'id': 'machine_capability',
                    'label': 'Machine capability'},
                   {'bootstrap': True,
                    'id': 'installed_client_fact',
                    'label': 'Installed client fact'},
                   {'bootstrap': True,
                    'id': 'operating_playbook',
                    'label': 'Cross-repository operating playbook'},
                   {'bootstrap': True,
                    'id': 'system_change',
                    'label': 'System-level change or supersession'}],
 'default_mode': 'on_demand',
 'enforcement': {'codex_limitation': 'AnisGuard cannot force Codex or another host to '
                                     'call begin_session; automatic orientation '
                                     'requires host cooperation and fresh-client '
                                     'acceptance.',
                 'host_session_invocation': 'unavailable',
                 'managed_instruction': 'instruction_guided',
                 'mode_and_type_filter': 'native_backend_enforced',
                 'packet_limits': 'native_backend_enforced',
                 'preference_save': 'http_backend_validated',
                 'repository_apply': 'deployer_written_and_disk_verified',
                 'repository_scope': 'native_process_enforced'},
 'forbidden': ['repository source',
               'repository-specific decisions',
               'raw chats',
               'credentials and secrets',
               'unreviewed model claims',
               'untyped legacy global material'],
 'frontend_control': 'global-context-mode',
 'limits': {'maximum_bootstrap_bytes': 4096,
            'maximum_bootstrap_records': 8,
            'maximum_on_demand_bytes': 8192,
            'maximum_on_demand_records': 16,
            'maximum_query_characters': 500,
            'maximum_record_summary_characters': 1000,
            'maximum_response_envelope_bytes': 8704},
 'modes': [{'description': 'Native global-context retrieval is refused.',
            'explicit_query': False,
            'id': 'off',
            'label': 'Off',
            'session_bootstrap': False},
           {'description': 'A caller must make an explicit bounded global-context '
                           'query.',
            'explicit_query': True,
            'id': 'on_demand',
            'label': 'On demand',
            'session_bootstrap': False},
           {'description': 'begin_session returns one bounded typed orientation '
                           'packet; later queries remain explicit.',
            'explicit_query': True,
            'id': 'session_bootstrap',
            'label': 'Session bootstrap',
            'session_bootstrap': True}],
 'preference_key': 'global_context',
 'promotion': {'automatic': False,
               'legacy_untyped_candidates_preserved': True,
               'review_required': True,
               'typed_candidate_field': 'context_type'},
 'record_contract': {'confidence_values': ['verified', 'likely', 'uncertain'],
                     'heading_prefix': '### Global Context ',
                     'inactive_policy': 'preserve_and_exclude',
                     'required_fields': ['context_type',
                                         'scope',
                                         'status',
                                         'summary',
                                         'observed_at',
                                         'source',
                                         'confidence'],
                     'scope_value': 'system_workflow',
                     'status_values': ['active', 'superseded', 'retired'],
                     'untyped_legacy_policy': 'preserve_and_exclude'},
 'retrieval': {'explicit_query_tool': 'query_global_memory',
               'lexical': True,
               'native_tool': 'get_global_context',
               'records_include_provenance': True,
               'repository_memory_queried': False,
               'requires_bound_repository_scope': True,
               'session_orientation_tool': 'begin_session',
               'typed_records_only': True,
               'untyped_records_returned': False},
 'schema_version': 1,
 'separate_from': ['repository core, episodic, and archival memory',
                   'working-set state',
                   'per-agent fork context',
                   'workflow depth and local evidence allowance',
                   'mutation permission and memory promotion'],
 'status': 'implemented_typed_native_policy',
 'tiers': ['global_core', 'global_episodic', 'global_archival']}
EVIDENCE_SELECTION_POLICY = {'allowance_role': {'auto': 'user_ceiling', 'pinned': 'exact_packet_band'},
 'applied_mode_key': 'evidence_selection_mode',
 'boundaries': {'automatic_memory_promotion': False,
                'cross_call_sequence_enforced': False,
                'per_query_choices_persisted': False,
                'provider_reasoning_control': False,
                'retrieval_mode_changed': False,
                'semantic_sufficiency_inferred': False,
                'workflow_depth_changed': False},
 'default_mode': 'pinned',
 'gap_expansion': 'initial_band_plus_validated_caller_cycle_ordinal_under_user_ceiling',
 'initial_selection': 'deterministic_query_structure_under_user_ceiling',
 'modes': ['auto', 'pinned'],
 'saved_mode_key': 'evidence-selection-mode',
 'schema_version': 1,
 'status': 'provisional',
 'strategy_version': 'structural-band-v1'}
EVIDENCE_SELECTION_DEFAULT_MODE = "pinned"
EVIDENCE_SELECTION_STRATEGY_VERSION = "structural-band-v1"
CONTINUITY_PACKET_MIN_BYTES = 1024
CONTINUITY_PACKET_MAX_BYTES = 65536
EVIDENCE_PACKET_DEFAULT_PERCENT = 20
EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES = 512
EVIDENCE_PACKET_PROFILES = [
    {
        "id": "saver",
        "label": "Saver",
        "max_bytes": 4096,
        "max_candidates": 8,
        "max_files": 2,
        "max_lines": 28,
        "range_max": 14,
        "range_min": 0
    },
    {
        "id": "balanced",
        "label": "Balanced",
        "max_bytes": 16384,
        "max_candidates": 32,
        "max_files": 8,
        "max_lines": 64,
        "range_max": 34,
        "range_min": 15
    },
    {
        "id": "deep",
        "label": "Deep",
        "max_bytes": 49152,
        "max_candidates": 96,
        "max_files": 20,
        "max_lines": 120,
        "range_max": 69,
        "range_min": 35
    },
    {
        "id": "forensic",
        "label": "Forensic",
        "max_bytes": 131072,
        "max_candidates": 256,
        "max_files": 48,
        "max_lines": 200,
        "range_max": 100,
        "range_min": 70
    }
]
