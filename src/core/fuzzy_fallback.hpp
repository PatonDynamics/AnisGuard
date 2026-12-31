#pragma once
// AnisGuard C++17 Core Module: Repo-Scoped Dictation & Typo Fuzzy Fallback
// Exact matches ALWAYS win at 1.0x weight. Only out-of-vocabulary (OOV) tokens
// of length >= 5 (never short IDs like B6/66) or adjacent split voice-dictation
// compounds (e.g. "anis guard" -> "anisguard", "check point" -> "checkpoint")
// that exist verbatim in the ACTIVE repository's inverted index receive a
// bounded secondary weight. Controlled cleanly via ANISGUARD_DISABLE_FUZZY=1
// for reproducible ablation benchmarks.

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

inline int boundedDamerauLevenshtein(std::string_view a, std::string_view b, int maxDist) {
    if (maxDist < 0) return 0;
    const int cappedDist = std::min(maxDist, 40);
    if (a.size() > 40 || b.size() > 40) return cappedDist + 1;
    const int n = static_cast<int>(a.size());
    const int m = static_cast<int>(b.size());
    if (std::abs(n - m) > cappedDist) return cappedDist + 1;
    if (n == 0) return m;
    if (m == 0) return n;

    int prev2[42];
    int prev1[42];
    int curr[42];
    for (int j = 0; j <= m; ++j) prev1[j] = j;

    for (int i = 1; i <= n; ++i) {
        curr[0] = i;
        int rowMin = curr[0];
        for (int j = 1; j <= m; ++j) {
            const int cost = (a[static_cast<size_t>(i - 1)] == b[static_cast<size_t>(j - 1)]) ? 0 : 1;
            int val = std::min({prev1[j] + 1, curr[j - 1] + 1, prev1[j - 1] + cost});
            if (i > 1 && j > 1 &&
                a[static_cast<size_t>(i - 1)] == b[static_cast<size_t>(j - 2)] &&
                a[static_cast<size_t>(i - 2)] == b[static_cast<size_t>(j - 1)]) {
                val = std::min(val, prev2[j - 2] + 1);
            }
            curr[j] = val;
            if (val < rowMin) rowMin = val;
        }
        if (rowMin > cappedDist) return cappedDist + 1;
        for (int j = 0; j <= m; ++j) {
            prev2[j] = prev1[j];
            prev1[j] = curr[j];
        }
    }
    return prev1[m];
}

inline bool fuzzyFallbackEnabled() {
    const char* env = std::getenv("ANISGUARD_DISABLE_FUZZY");
    return !(env && std::string_view(env) == "1");
}

inline std::vector<std::pair<std::string, double>> collectFuzzyFallbackTokens(
    const std::vector<std::string>& queryTokens,
    const IndexData& index,
    const ExperimentalCompactSourceSnapshot* compact = nullptr
) {
    std::vector<std::pair<std::string, double>> expanded;
    const bool hasCompactTerms = compact && !compact->terms.empty();
    const bool hasMapped = index.hasMappedTerms();
    if (!fuzzyFallbackEnabled() || queryTokens.empty() ||
        (!hasMapped && index.invertedIndex.empty() && !hasCompactTerms)) {
        return expanded;
    }

    auto hasExactTerm = [&](const std::string& term) -> bool {
        if (hasMapped && index.findTermDf(term) > 0) return true;
        const auto invIt = index.invertedIndex.find(term);
        if (invIt != index.invertedIndex.end() && !invIt->second.empty()) return true;
        if (hasCompactTerms) {
            const auto* ct = compact->find(term);
            if (ct && ct->documentFrequency > 0) return true;
        }
        return false;
    };

    auto termIdf = [&](const std::string& term) -> double {
        if (!hasCompactTerms) {
            return index.findTermIdf(term);
        }
        size_t df = 0;
        if (const auto* ct = compact->find(term)) df += ct->documentFrequency;
        if (hasMapped) {
            df += index.findTermDf(term);
        } else {
            const auto invIt = index.invertedIndex.find(term);
            if (invIt != index.invertedIndex.end()) df += invIt->second.size();
        }
        if (df == 0) return 0.0;
        return std::log1p((static_cast<double>(index.chunks.size()) - static_cast<double>(df) + 0.5) / (static_cast<double>(df) + 0.5));
    };

    std::unordered_set<std::string> exactPresent;
    exactPresent.reserve(queryTokens.size() * 2);
    for (const auto& tok : queryTokens) exactPresent.insert(tok);

    std::unordered_set<std::string> added;
    added.reserve(16);

    // 1. Voice-dictation compound recovery: adjacent words that exist verbatim as
    // a single compound token inside THIS active repository (e.g. "anis guard" -> "anisguard",
    // "check point" -> "checkpoint", "peer workstation" -> "peerworkstation").
    for (size_t i = 0; i + 1 < queryTokens.size() && expanded.size() < 12; ++i) {
        const std::string& left = queryTokens[i];
        const std::string& right = queryTokens[i + 1];
        if (left.size() < 3 || right.size() < 3 || left.size() + right.size() > 32) continue;
        const std::string joined = left + right;
        if (exactPresent.count(joined) || added.count(joined)) continue;
        if (hasExactTerm(joined)) {
            expanded.push_back({joined, 0.65});
            added.insert(joined);
        }
    }

    // 1b. Lightweight English inflectional stem recovery (plural/verb forms -> base stem
    // that exists verbatim in this active repository, e.g. typos->typo, exclusions->exclusion,
    // identifiers->identifier, resizing->resize, launches->launch). Bounded secondary weight.
    size_t stemAdded = 0;
    for (const auto& tok : queryTokens) {
        if (stemAdded >= 12 || expanded.size() >= 18) break;
        if (tok.size() < 5 || tok.size() > 32 || isEnglishStopWord(tok)) continue;
        std::vector<std::string> candidates;
        if (tok.size() >= 6 && tok.compare(tok.size() - 3, 3, "ies") == 0) {
            candidates.push_back(tok.substr(0, tok.size() - 3) + "y");
        }
        if (tok.size() >= 6 && tok.compare(tok.size() - 3, 3, "ing") == 0) {
            const std::string base = tok.substr(0, tok.size() - 3);
            if (base.size() >= 4) {
                candidates.push_back(base);
                candidates.push_back(base + "e");
                if (base.size() >= 5 && base[base.size() - 1] == base[base.size() - 2]) {
                    candidates.push_back(base.substr(0, base.size() - 1));
                }
            }
        }
        if (tok.size() >= 6 && tok.compare(tok.size() - 2, 2, "ed") == 0) {
            const std::string base = tok.substr(0, tok.size() - 2);
            if (base.size() >= 4) {
                candidates.push_back(base);
                candidates.push_back(base + "e");
                if (base.size() >= 5 && base[base.size() - 1] == base[base.size() - 2]) {
                    candidates.push_back(base.substr(0, base.size() - 1));
                }
            }
        }
        if (tok.size() >= 6 && tok.compare(tok.size() - 2, 2, "es") == 0) {
            candidates.push_back(tok.substr(0, tok.size() - 2));
        }
        if (tok.back() == 's' && tok[tok.size() - 2] != 's') {
            candidates.push_back(tok.substr(0, tok.size() - 1));
        }
        for (const auto& stem : candidates) {
            if (stem.size() < 4 || isEnglishStopWord(stem)) continue;
            if (exactPresent.count(stem) || added.count(stem)) continue;
            if (hasExactTerm(stem)) {
                expanded.push_back({stem, 0.42});
                added.insert(stem);
                ++stemAdded;
                break;
            }
        }
    }

    // 2. Repo-scoped Damerau-Levenshtein typo/dictation fallback for OOV tokens >= 5 chars.
    // Never touches short identifiers (e.g. B6, 66) or tokens already matched verbatim.
    std::unordered_set<std::string> seenOov;
    size_t oovChecked = 0;
    for (const auto& tok : queryTokens) {
        if (oovChecked >= 12 || expanded.size() >= 16) break;
        if (tok.size() < 5 || tok.size() > 32) continue;
        if (hasExactTerm(tok)) continue;
        if (!seenOov.insert(tok).second) continue;

        bool hasAlpha = false;
        for (unsigned char ch : tok) {
            if (std::isalpha(ch)) {
                hasAlpha = true;
                break;
            }
        }
        if (!hasAlpha) continue;
        ++oovChecked;

        const int maxDist = (tok.size() >= 8) ? 2 : 1;
        const char firstChar = tok.front();

        std::string bestCand;
        int bestDist = maxDist + 1;
        double bestIdf = -1.0;

        auto considerCandidate = [&](std::string_view candView) {
            if (candView.size() < 5 || candView.size() > 34) return;
            const int lenDiff = std::abs(static_cast<int>(candView.size()) - static_cast<int>(tok.size()));
            if (lenDiff > maxDist) return;
            // Require matching leading character so rhyme collisions like
            // "watching" <-> "matching" or "season" <-> "reason" never fire.
            if (candView.front() != firstChar) return;

            const int d = boundedDamerauLevenshtein(tok, candView, maxDist);
            if (d > maxDist || d == 0) return;
            const double maxLen = static_cast<double>(std::max(tok.size(), candView.size()));
            const double sim = 1.0 - (static_cast<double>(d) / maxLen);
            if (sim < 0.72) return;

            if (index.hotOverlayGeneration > 0 && index.findTermDf(candView) == 0) return;
            const std::string cand(candView);
            if (isEnglishStopWord(cand) || exactPresent.count(cand)) return;

            const double candIdf = termIdf(cand);
            if (d < bestDist ||
                (d == bestDist && candIdf > bestIdf) ||
                (d == bestDist && candIdf == bestIdf && cand < bestCand)) {
                bestDist = d;
                bestIdf = candIdf;
                bestCand = cand;
            }
        };

        if (hasMapped) {
            const auto& mv = *index.mmapView;
            const uint32_t totalTerms = mv.numTerms();
            for (uint32_t idx = mv.lowerBoundChar(firstChar); idx < totalTerms; ++idx) {
                const std::string_view termView = mv.termText(idx);
                if (termView.empty() || termView.front() != firstChar) break;
                if (mv.termRec(idx).postingCount == 0) continue;
                considerCandidate(termView);
            }
            if (!index.hotOverlayPostings.empty()) {
                for (const auto& kv : index.hotOverlayPostings) {
                    if (!kv.first.empty() && kv.first.front() == firstChar && !kv.second.empty()) {
                        considerCandidate(kv.first);
                    }
                }
            }
        } else {
            // invertedIndex is a lexicographically sorted std::map: jump straight to firstChar.
            const std::string lowerKey(1, firstChar);
            for (auto it = index.invertedIndex.lower_bound(lowerKey);
                 it != index.invertedIndex.end(); ++it) {
                if (it->first.empty() || it->first.front() != firstChar) break;
                if (it->second.empty()) continue;
                considerCandidate(it->first);
            }
        }
        if (hasCompactTerms) {
            // compact->terms is lexicographically sorted, so jump straight to firstChar.
            const std::string lowerKey(1, firstChar);
            auto it = std::lower_bound(
                compact->terms.begin(),
                compact->terms.end(),
                lowerKey,
                [](const ExperimentalCompactSourceSnapshot::Term& term, const std::string& key) {
                    return term.text < key;
                }
            );
            for (; it != compact->terms.end(); ++it) {
                if (it->text.empty() || it->text.front() != firstChar) break;
                if (it->documentFrequency == 0) continue;
                considerCandidate(it->text);
            }
        }

        if (!bestCand.empty() && !added.count(bestCand)) {
            const double weight = (bestDist == 1) ? 0.35 : 0.22;
            expanded.push_back({bestCand, weight});
            added.insert(bestCand);
        }
    }

    return expanded;
}

inline double calculateWeightedFuzzyBM25(
    const std::vector<std::pair<std::string, double>>& fuzzyTerms,
    const Chunk& doc,
    const IndexData& index
) {
    if (fuzzyTerms.empty() || !(index.avgDocLen > 0.0) || !std::isfinite(index.avgDocLen)) return 0.0;
    const double k1 = 1.5;
    const double b = 0.75;
    const double docLen = static_cast<double>(doc.tokenCount());
    double score = 0.0;

    if (doc.snapshotText || doc.mmapContentPtr) {
        const auto snapshotTokens = tokenize(doc.text());
        for (const auto& entry : fuzzyTerms) {
            const std::string& qToken = entry.first;
            const double weight = entry.second;
            double termFreq = 0.0;
            for (const auto& tok : snapshotTokens) {
                if (tok == qToken) termFreq += 1.0;
            }
            if (termFreq == 0.0) continue;
            const double idf = index.findTermIdf(qToken);
            const double numerator = termFreq * (k1 + 1.0);
            const double denominator = termFreq + k1 * (1.0 - b + b * (docLen / index.avgDocLen));
            score += weight * idf * (numerator / denominator);
        }
        return score;
    }

    for (const auto& entry : fuzzyTerms) {
        const std::string& qToken = entry.first;
        const double weight = entry.second;
        double termFreq = 0.0;
        for (size_t i = 0; i < doc.tokenCount(); ++i) {
            if (doc.tokenAt(i) == qToken) termFreq += 1.0;
        }
        if (termFreq == 0.0) continue;
        const double idf = index.findTermIdf(qToken);
        const double numerator = termFreq * (k1 + 1.0);
        const double denominator = termFreq + k1 * (1.0 - b + b * (docLen / index.avgDocLen));
        score += weight * idf * (numerator / denominator);
    }
    return score;
}
