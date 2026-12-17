// GENERATED from capability_ledger.json by
// scripts/generate_capability_docs.py. DO NOT EDIT DIRECTLY.
#pragma once

namespace anisguard_contract {
inline constexpr char kProductName[] = "AnisGuard";
inline constexpr char kProductVersion[] = "3.5.0";
inline constexpr char kMcpServerName[] = "anisguard-memory";
inline constexpr char kMcpProtocol[] = "2024-11-05";
inline constexpr char kNativeImplementation[] = "native_cpp";
inline constexpr char kNativeVersion[] = "1.11.2";
inline constexpr char kBuildProvenance[] = "generated_from_capability_ledger@2026-12-02.v3.5.0-world-class-verified.1";
inline constexpr int kAgentLaunchManifestSchema = 1;
inline constexpr int kCapabilityLedgerSchema = 1;
inline constexpr int kClientCapabilitySchema = 1;
inline constexpr int kContextEstimateSchema = 1;
inline constexpr int kEvidenceGapPlanSchema = 1;
inline constexpr int kGlobalContextSchema = 1;
inline constexpr int kHelaConsolidationSchema = 1;
inline constexpr int kHelaStateSchema = 2;
inline constexpr int kMemoryHealthSchema = 2;
inline constexpr int kMemoryLifecycleSchema = 1;
inline constexpr int kPluginContextSchema = 3;
inline constexpr int kQueryDecompositionSchema = 1;
inline constexpr int kRealTaskReplaySchema = 1;
inline constexpr int kWorkflowContractSchema = 1;
inline constexpr int kWorkingSetSchema = 1;
inline constexpr int kWorkflowDepthMinimum = 0;
inline constexpr int kWorkflowDepthMaximum = 100;
inline constexpr int kWorkflowDepthDefault = 50;
inline constexpr char kWorkflowDefaultProfile[] = "balanced";
inline constexpr char kWorkflowCalibrationStatus[] = "provisional";
inline constexpr char kQueryDecompositionStrategyVersion[] = "structural-v1";
inline constexpr char kQueryDecompositionStatus[] = "provisional";
inline constexpr char kQueryDecompositionMode[] = "deterministic_non_llm";
inline constexpr char kQueryDecompositionStopCondition[] = "Stop after the preliminary exact-scope retrieval. A later call may add one caller-attested unresolved-gap branch only under the evidence_gap_planning contract.";
inline constexpr char kEvidenceGapStrategyVersion[] = "explicit-gap-v1";
inline constexpr char kEvidenceGapStatus[] = "provisional";
inline constexpr char kEvidenceGapMode[] = "caller_attested_stateless";
inline constexpr char kEvidenceGapStopCondition[] = "Open at most one extra exact-scope retrieval branch per valid call; stop when no explicit gap is supplied, metadata is incomplete or mismatched, the gap duplicates a preliminary question, gap cycles are disabled, or the supplied cycle exceeds the active profile cap.";
inline constexpr int kQueryBranchesMinimum = 1;
inline constexpr int kQueryBranchesMaximum = 16;
inline constexpr int kGapCyclesMinimum = 0;
inline constexpr int kGapCyclesMaximum = 12;
inline constexpr int kHypothesisFrontierMinimum = 1;
inline constexpr int kHypothesisFrontierMaximum = 24;
inline constexpr int kRelationshipDepthMinimum = 0;
inline constexpr int kRelationshipDepthMaximum = 8;
inline constexpr const char* kMemoryTierPolicyValues[] = {"core_then_source", "core_episodic_then_source", "all_repository", "all_repository_plus_archive", "archive_with_current_validation"};
inline constexpr int kMemoryTierPolicyValueCount = static_cast<int>(sizeof(kMemoryTierPolicyValues) / sizeof(kMemoryTierPolicyValues[0]));
inline constexpr const char* kRetrievalModeValues[] = {"lexical", "adaptive", "associative"};
inline constexpr int kRetrievalModeValueCount = static_cast<int>(sizeof(kRetrievalModeValues) / sizeof(kRetrievalModeValues[0]));
inline constexpr const char* kHelaProcessModeValues[] = {"off", "read_only", "learn"};
inline constexpr int kHelaProcessModeValueCount = static_cast<int>(sizeof(kHelaProcessModeValues) / sizeof(kHelaProcessModeValues[0]));
inline constexpr const char* kReflectionPolicyValues[] = {"final_only", "milestone", "each_gap_cycle"};
inline constexpr int kReflectionPolicyValueCount = static_cast<int>(sizeof(kReflectionPolicyValues) / sizeof(kReflectionPolicyValues[0]));
inline constexpr int kCheckpointIntervalMinimum = 1;
inline constexpr int kCheckpointIntervalMaximum = 128;
inline constexpr const char* kResponseDetailValues[] = {"brief", "concise", "standard", "detailed", "expansive"};
inline constexpr int kResponseDetailValueCount = static_cast<int>(sizeof(kResponseDetailValues) / sizeof(kResponseDetailValues[0]));

struct WorkflowProfile {
    const char* id;
    const char* label;
    int rangeMin;
    int rangeMax;
    int presetValue;
    int queryBranches;
    int gapCycles;
    int hypothesisFrontier;
    int relationshipDepth;
    const char* memoryTierPolicy;
    const char* retrievalMode;
    const char* heLaProcessMode;
    const char* reflectionPolicy;
    int checkpointInterval;
    const char* responseDetail;
    int recommendedEvidencePercent;
};
inline constexpr WorkflowProfile kWorkflowProfiles[] = {
    {"minimal", "Minimal", 0, 19, 10, 1, 0, 1, 0, "core_then_source", "lexical", "off", "final_only", 6, "brief", 10},
    {"focused", "Focused", 20, 39, 30, 1, 1, 2, 1, "core_episodic_then_source", "adaptive", "read_only", "final_only", 12, "concise", 25},
    {"balanced", "Balanced", 40, 59, 50, 3, 2, 4, 2, "all_repository", "adaptive", "learn", "milestone", 24, "standard", 50},
    {"exploratory", "Exploratory", 60, 79, 70, 5, 4, 8, 3, "all_repository_plus_archive", "associative", "learn", "each_gap_cycle", 40, "detailed", 75},
    {"research", "Research", 80, 100, 90, 8, 6, 12, 4, "archive_with_current_validation", "associative", "learn", "each_gap_cycle", 64, "expansive", 100},
};
inline constexpr int kWorkflowProfileCount = static_cast<int>(sizeof(kWorkflowProfiles) / sizeof(kWorkflowProfiles[0]));

struct EvidencePacketProfile {
    const char* id;
    const char* label;
    int rangeMin;
    int rangeMax;
    int maxBytes;
    int maxFiles;
    int maxCandidates;
    int maxLines;
};
inline constexpr char kEvidenceSelectionDefaultMode[] = "pinned";
inline constexpr char kEvidenceSelectionStrategyVersion[] = "structural-band-v1";
inline constexpr int kContinuityPacketMinimumBytes = 1024;
inline constexpr int kContinuityPacketMaximumBytes = 65536;
inline constexpr int kEvidencePacketDefaultPercent = 20;
inline constexpr int kEvidencePacketOuterEnvelopeAllowanceBytes = 512;
inline constexpr EvidencePacketProfile kEvidencePacketProfiles[] = {
    {"saver", "Saver", 0, 14, 4096, 2, 8, 28},
    {"balanced", "Balanced", 15, 34, 16384, 8, 32, 64},
    {"deep", "Deep", 35, 69, 49152, 20, 96, 120},
    {"forensic", "Forensic", 70, 100, 131072, 48, 256, 200},
};
inline constexpr int kEvidencePacketProfileCount = static_cast<int>(sizeof(kEvidencePacketProfiles) / sizeof(kEvidencePacketProfiles[0]));
inline constexpr char kGlobalContextDefaultMode[] = "on_demand";
inline constexpr const char* kGlobalContextModeValues[] = {"off", "on_demand", "session_bootstrap"};
inline constexpr int kGlobalContextModeValueCount = static_cast<int>(sizeof(kGlobalContextModeValues) / sizeof(kGlobalContextModeValues[0]));
inline constexpr const char* kGlobalContextTypeValues[] = {"workflow_preference", "machine_capability", "installed_client_fact", "operating_playbook", "system_change"};
inline constexpr int kGlobalContextTypeValueCount = static_cast<int>(sizeof(kGlobalContextTypeValues) / sizeof(kGlobalContextTypeValues[0]));
inline constexpr const char* kGlobalContextStatusValues[] = {"active", "superseded", "retired"};
inline constexpr int kGlobalContextStatusValueCount = static_cast<int>(sizeof(kGlobalContextStatusValues) / sizeof(kGlobalContextStatusValues[0]));
inline constexpr const char* kGlobalContextConfidenceValues[] = {"verified", "likely", "uncertain"};
inline constexpr int kGlobalContextConfidenceValueCount = static_cast<int>(sizeof(kGlobalContextConfidenceValues) / sizeof(kGlobalContextConfidenceValues[0]));
inline constexpr char kGlobalContextScopeValue[] = "system_workflow";
inline constexpr char kGlobalContextHeadingPrefix[] = "### Global Context ";
inline constexpr int kGlobalContextMaximumQueryCharacters = 500;
inline constexpr int kGlobalContextMaximumRecordSummaryCharacters = 1000;
inline constexpr int kGlobalContextMaximumBootstrapRecords = 8;
inline constexpr int kGlobalContextMaximumBootstrapBytes = 4096;
inline constexpr int kGlobalContextMaximumOnDemandRecords = 16;
inline constexpr int kGlobalContextMaximumOnDemandBytes = 8192;
inline constexpr int kGlobalContextMaximumResponseEnvelopeBytes = 8704;
}  // namespace anisguard_contract
