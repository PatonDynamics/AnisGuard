#pragma once
// AnisGuard C++17 Core Module: Live Submodular Discrete Context Bundle Optimizer
// Harvested and streamlined from experimental_controller_dynamics.hpp's discrete
// bundle objective. Reorders top candidates under the active focus budget to maximize:
//   Relevance + Multi-Aspect Query Coverage + Graph Companion Diversity
//   - Pairwise Redundancy (FlyHash / directory overlap)
// while keeping mandatory protected locators & active corrections pinned first.

#include <algorithm>
#include <cmath>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "continuous_ranker.hpp"

namespace anisguard_bundle {

inline std::string parentDir(const std::string& relPath) {
    const size_t slash = relPath.find_last_of('/');
    return slash == std::string::npos ? std::string(".") : relPath.substr(0, slash);
}

inline int classifyEvidenceRole(const std::string& relPath) {
    std::string low = relPath;
    for (char& ch : low) {
        if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    if (low.find(".agents/memory/") != std::string::npos ||
        low.find("memory/") == 0 || low.find("docs/") == 0 ||
        (low.size() >= 3 && low.compare(low.size() - 3, 3, ".md") == 0)) {
        return 2; // memory / decision / docs
    }
    if (low.find("tests/") == 0 || low.find("/tests/") != std::string::npos ||
        low.find("test_") != std::string::npos || low.find(".test.") != std::string::npos) {
        return 4; // tests / evaluation
    }
    if (low.find(".hpp") != std::string::npos ||
        (low.size() >= 2 && low.compare(low.size() - 2, 2, ".h") == 0) ||
        low.find(".d.ts") != std::string::npos || low.find("schema") != std::string::npos ||
        low.find("contract") != std::string::npos) {
        return 1; // header / contract / schema
    }
    if (low.find(".json") != std::string::npos || low.find(".yaml") != std::string::npos ||
        low.find(".yml") != std::string::npos || low.find(".toml") != std::string::npos ||
        low.find("makefile") != std::string::npos || low.find("packaging/") == 0) {
        return 3; // config / packaging / build
    }
    return 0; // implementation source
}

struct RepresentativeGroupState {
    std::vector<size_t> groupOf;
    std::vector<double> groupMaxUtil;
    std::vector<int> roleOf;
    size_t numGroups = 0;
};

inline RepresentativeGroupState buildRepresentativeGroups(
    const std::vector<size_t>& order,
    const std::vector<anisguard_v3::ScoredCandidateMeta>& metas,
    const std::vector<double>& util,
    size_t poolSize
) {
    RepresentativeGroupState st;
    st.groupOf.assign(poolSize, 0);
    st.roleOf.assign(poolSize, 0);
    std::vector<size_t> groupMedoid;
    groupMedoid.reserve(poolSize);

    for (size_t p = 0; p < poolSize; ++p) {
        const size_t idx = order[p];
        st.roleOf[p] = classifyEvidenceRole(metas[idx].relPath);
        size_t assigned = groupMedoid.size();
        for (size_t g = 0; g < groupMedoid.size(); ++g) {
            const size_t mIdx = order[groupMedoid[g]];
            if (metas[idx].relPath == metas[mIdx].relPath ||
                anisguard_flyhash::flySimilarity(metas[idx].flyCode, metas[mIdx].flyCode) >= 0.56) {
                assigned = g;
                break;
            }
        }
        if (assigned == groupMedoid.size()) {
            groupMedoid.push_back(p);
            st.groupMaxUtil.push_back(util[p]);
        } else if (util[p] > st.groupMaxUtil[assigned]) {
            st.groupMaxUtil[assigned] = util[p];
        }
        st.groupOf[p] = assigned;
    }
    st.numGroups = groupMedoid.size();
    return st;
}

inline void optimizeEvidenceBundleOrder(
    std::vector<RankedEvidence>& ranked,
    std::vector<anisguard_v3::ScoredCandidateMeta>& metas,
    const IndexData& /*index*/,
    const std::string& queryText,
    size_t maxFocusFiles,
    const anisguard_v3::QueryIntentSignals* precomputedIntent = nullptr
) {
    auto finiteScore = [](double s) -> double {
        return std::isfinite(s) ? s : -1e300;
    };
    auto defaultSort = [&]() {
        if (metas.size() == ranked.size() && !ranked.empty()) {
            std::vector<size_t> idxOrder(ranked.size());
            for (size_t i = 0; i < ranked.size(); ++i) idxOrder[i] = i;
            std::stable_sort(idxOrder.begin(), idxOrder.end(), [&](size_t a, size_t b) {
                if (ranked[a].selectionPriority != ranked[b].selectionPriority) {
                    return ranked[a].selectionPriority > ranked[b].selectionPriority;
                }
                const double sa = finiteScore(ranked[a].score);
                const double sb = finiteScore(ranked[b].score);
                if (sa != sb) return sa > sb;
                return ranked[a].docId < ranked[b].docId;
            });
            std::vector<RankedEvidence> sortedRanked;
            std::vector<anisguard_v3::ScoredCandidateMeta> sortedMetas;
            sortedRanked.reserve(ranked.size());
            sortedMetas.reserve(metas.size());
            for (size_t i : idxOrder) {
                sortedRanked.push_back(std::move(ranked[i]));
                sortedMetas.push_back(std::move(metas[i]));
            }
            ranked.swap(sortedRanked);
            metas.swap(sortedMetas);
            return;
        }
        std::stable_sort(ranked.begin(), ranked.end(), [&](const RankedEvidence& a, const RankedEvidence& b) {
            if (a.selectionPriority != b.selectionPriority) {
                return a.selectionPriority > b.selectionPriority;
            }
            const double sa = finiteScore(a.score);
            const double sb = finiteScore(b.score);
            if (sa != sb) return sa > sb;
            return a.docId < b.docId;
        });
    };
    if (!anisguard_v3::envFlagEnabled("ANISGUARD_V3_BUNDLE", true) ||
        ranked.size() <= 2 || metas.size() != ranked.size() || maxFocusFiles < 2) {
        defaultSort();
        return;
    }

    // Work over a bounded top pool (K <= 48) sorted by continuous v3 score.
    const size_t poolSize = std::min<size_t>(ranked.size(), 48);
    std::vector<size_t> order(ranked.size());
    for (size_t i = 0; i < ranked.size(); ++i) order[i] = i;
    std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
        if (ranked[a].selectionPriority != ranked[b].selectionPriority) {
            return ranked[a].selectionPriority > ranked[b].selectionPriority;
        }
        const double sa = finiteScore(ranked[a].score);
        const double sb = finiteScore(ranked[b].score);
        if (sa != sb) return sa > sb;
        return ranked[a].docId < ranked[b].docId;
    });

    const anisguard_v3::QueryIntentSignals localIntent = precomputedIntent
        ? anisguard_v3::QueryIntentSignals{}
        : anisguard_v3::analyzeQueryIntent(queryText);
    const anisguard_v3::QueryIntentSignals& intent = precomputedIntent ? *precomputedIntent : localIntent;
    const size_t nTokens = std::min<size_t>(intent.highSignalTokens.size(), 32);

    // Reuse precomputed query-aspect bitmasks from continuous_ranker.hpp (zero re-tokenization!)
    std::vector<uint32_t> covMask(poolSize, 0U);
    std::vector<std::string> dirs(poolSize);
    std::vector<double> util(poolSize, 0.0);
    double maxScore = 1e-9;
    for (size_t p = 0; p < poolSize; ++p) {
        const double s = ranked[order[p]].score;
        if (std::isfinite(s) && s > maxScore) maxScore = s;
    }

    for (size_t p = 0; p < poolSize; ++p) {
        const size_t idx = order[p];
        const double s = ranked[idx].score;
        util[p] = (std::isfinite(s) && s > 0.0) ? std::min(1.0, s / maxScore) : 0.0;
        dirs[p] = parentDir(metas[idx].relPath);
        covMask[p] = metas[idx].coveredMask;
    }

    auto pairwiseRedundancy = [&](size_t a, size_t b) -> double {
        const size_t ia = order[a];
        const size_t ib = order[b];
        double red = 0.0;
        if (metas[ia].relPath == metas[ib].relPath) {
            red += 0.85;
        } else if (dirs[a] == dirs[b]) {
            red += 0.06;
        }
        const double fly = anisguard_flyhash::flySimilarity(metas[ia].flyCode, metas[ib].flyCode);
        if (fly > 0.35) {
            red += 0.22 * (fly - 0.35) / 0.65;
        }
        return std::min(1.0, red);
    };

    const size_t targetSelect = std::min<size_t>(poolSize, std::max<size_t>(maxFocusFiles, 10));
    std::vector<uint8_t> chosen(poolSize, 0);
    std::vector<size_t> selected;
    selected.reserve(targetSelect);

    // 1. Lock protected items (explicit path locator / required correction / top #1 anchor)
    for (size_t p = 0; p < poolSize && selected.size() < targetSelect; ++p) {
        const auto& c = ranked[order[p]];
        if (c.selectionPriority >= 3 || c.requiredCorrection) {
            chosen[p] = 1;
            selected.push_back(p);
        }
    }
    if (selected.empty() && poolSize > 0) {
        chosen[0] = 1;
        selected.push_back(0);
    }

    const bool repSelectEnabled =
        anisguard_v3::envFlagEnabled("ANISGUARD_V3_REP_SELECT", true);
    const RepresentativeGroupState repGroups = repSelectEnabled
        ? buildRepresentativeGroups(order, metas, util, poolSize)
        : RepresentativeGroupState{};
    std::vector<size_t> groupSelectedCount(repGroups.numGroups, 0);
    std::unordered_set<int> coveredRoles;

    uint32_t coveredMask = 0U;
    std::unordered_set<std::string> coveredDirs;
    for (size_t p : selected) {
        coveredMask |= covMask[p];
        coveredDirs.insert(dirs[p]);
        if (repSelectEnabled && p < repGroups.groupOf.size()) {
            ++groupSelectedCount[repGroups.groupOf[p]];
            coveredRoles.insert(repGroups.roleOf[p]);
        }
    }

    // 2. Submodular greedy selection maximizing marginal gain
    constexpr double kLambdaCov = 0.18;
    constexpr double kLambdaPprComp = 0.08;
    constexpr double kLambdaDirDiv = 0.025;
    constexpr double kLambdaRed = 0.14;
    constexpr double kLambdaGroupRep = 0.11;
    constexpr double kLambdaRoleDiv = 0.035;
    constexpr double kGroupRelevanceFloor = 0.28;

    while (selected.size() < targetSelect) {
        bool hasNonZeroPriority = false;
        for (size_t p = 0; p < poolSize; ++p) {
            if (chosen[p]) continue;
            if (ranked[order[p]].selectionPriority >= 1) {
                hasNonZeroPriority = true;
                break;
            }
        }
        bool hasGroundedAlternative = false;
        for (size_t p = 0; p < poolSize; ++p) {
            if (chosen[p]) continue;
            const size_t idx = order[p];
            if (hasNonZeroPriority && ranked[idx].selectionPriority == 0) continue;
            if (repSelectEnabled && p < repGroups.groupOf.size() &&
                groupSelectedCount[repGroups.groupOf[p]] == 0 &&
                util[p] >= kGroupRelevanceFloor) {
                const uint32_t altNewlyCovered = covMask[p] & ~coveredMask;
                if (altNewlyCovered != 0U ||
                    metas[idx].features[1] >= 0.08 ||
                    metas[idx].pprScore >= 0.05 ||
                    metas[idx].features[4] >= 0.05 ||
                    metas[idx].features[6] >= 0.42) {
                    hasGroundedAlternative = true;
                    break;
                }
            }
        }
        size_t bestP = poolSize;
        double bestGain = -1e18;
        for (size_t p = 0; p < poolSize; ++p) {
            if (chosen[p]) continue;
            const size_t idx = order[p];
            if (hasNonZeroPriority && ranked[idx].selectionPriority == 0) continue;
            // Never elevate near-zero noise over real hits
            if (util[p] < 0.22 && selected.size() >= 3) continue;

            const uint32_t newlyCovered = covMask[p] & ~coveredMask;
            const double covGain = (nTokens > 0)
                ? static_cast<double>(anisguard_flyhash::portablePopcount64(newlyCovered)) / static_cast<double>(nTokens)
                : 0.0;
            const double dirBonus = coveredDirs.count(dirs[p]) ? 0.0 : 1.0;
            const double pprBonus = metas[idx].pprScore;

            double maxRed = 0.0;
            bool sameFileAlreadySelected = false;
            for (size_t s : selected) {
                if (metas[order[s]].relPath == metas[idx].relPath) {
                    sameFileAlreadySelected = true;
                }
                const double r = pairwiseRedundancy(p, s);
                if (r > maxRed) maxRed = r;
            }

            double repBonus = 0.0;
            double repSaturation = 0.0;
            if (repSelectEnabled && p < repGroups.groupOf.size()) {
                const size_t gid = repGroups.groupOf[p];
                const size_t gCount = groupSelectedCount[gid];
                const double gRel = repGroups.groupMaxUtil[gid];
                // Require at least one grounded distinction (new query token, path/symbol match,
                // AST PPR structural link, or HeLa co-edit link) before awarding cross-group
                // representative bonuses so weak lexical stragglers cannot overtake stronger hits.
                const bool hasGroundedDistinctSignal =
                    newlyCovered != 0U ||
                    metas[idx].features[1] >= 0.08 ||
                    pprBonus >= 0.05 ||
                    metas[idx].features[4] >= 0.05 ||
                    metas[idx].features[6] >= 0.42;
                if (gRel >= kGroupRelevanceFloor && util[p] >= kGroupRelevanceFloor &&
                    gCount == 0 && hasGroundedDistinctSignal) {
                    repBonus += kLambdaGroupRep * gRel;
                }
                if (util[p] >= 0.35 && hasGroundedDistinctSignal &&
                    !coveredRoles.count(repGroups.roleOf[p])) {
                    repBonus += kLambdaRoleDiv;
                }
                if (gCount >= 1) {
                    if (sameFileAlreadySelected && selected.size() >= 1) {
                        repSaturation = std::min(0.16, 0.08 * static_cast<double>(gCount));
                    } else if (hasGroundedAlternative && selected.size() >= 2) {
                        repSaturation = std::min(0.10, 0.05 * static_cast<double>(gCount));
                    }
                }
            }

            const double gain = util[p]
                + kLambdaCov * covGain
                + kLambdaPprComp * pprBonus
                + kLambdaDirDiv * dirBonus
                + repBonus
                - kLambdaRed * maxRed
                - repSaturation;
            if (gain > bestGain) {
                bestGain = gain;
                bestP = p;
            }
        }
        if (bestP == poolSize) break;
        chosen[bestP] = 1;
        selected.push_back(bestP);
        coveredMask |= covMask[bestP];
        coveredDirs.insert(dirs[bestP]);
        if (repSelectEnabled && bestP < repGroups.groupOf.size()) {
            ++groupSelectedCount[repGroups.groupOf[bestP]];
            coveredRoles.insert(repGroups.roleOf[bestP]);
        }
    }

    // Reassemble ranked and metas vectors in lockstep: bundle-selected items first
    // (in marginal-gain order), followed by remaining candidates in continuous score order.
    std::vector<RankedEvidence> reordered;
    std::vector<anisguard_v3::ScoredCandidateMeta> reorderedMetas;
    reordered.reserve(ranked.size());
    reorderedMetas.reserve(metas.size());
    for (size_t p : selected) {
        reordered.push_back(std::move(ranked[order[p]]));
        reorderedMetas.push_back(std::move(metas[order[p]]));
    }
    for (size_t p = 0; p < poolSize; ++p) {
        if (!chosen[p]) {
            reordered.push_back(std::move(ranked[order[p]]));
            reorderedMetas.push_back(std::move(metas[order[p]]));
        }
    }
    for (size_t p = poolSize; p < order.size(); ++p) {
        reordered.push_back(std::move(ranked[order[p]]));
        reorderedMetas.push_back(std::move(metas[order[p]]));
    }
    ranked.swap(reordered);
    metas.swap(reorderedMetas);
}

} // namespace anisguard_bundle
