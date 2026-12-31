#pragma once
// AnisGuard C++17 Core Module: High-Signal Query Token Focusing for Long Voice Prompts
// When a prompt stays <= 40 tokens (normal queries and unit tests), tokens pass through
// identically. When a multi-paragraph voice prompt supplies 100-400+ tokens, this keeps
// the top 40 highest-IDF / identifier-rich tokens so BM25 + HeLa stays fast (< 1 s)
// without drowning in conversational filler words.

inline std::vector<std::string> selectFocusedQueryTokens(
    const std::vector<std::string>& rawTokens,
    const IndexData& index,
    size_t maxUniqueTokens = 40,
    const ExperimentalCompactSourceSnapshot* compact = nullptr
) {
    if (rawTokens.size() <= maxUniqueTokens) return rawTokens;

    struct TokenWeight {
        std::string token;
        double weight;
        size_t firstPos;
    };

    const double totalDocs = static_cast<double>(std::max<size_t>(1, index.chunks.size()));
    std::unordered_map<std::string, size_t> counts;
    std::unordered_map<std::string, size_t> firstPos;
    counts.reserve(rawTokens.size());
    firstPos.reserve(rawTokens.size());

    for (size_t i = 0; i < rawTokens.size(); ++i) {
        const std::string& tok = rawTokens[i];
        ++counts[tok];
        firstPos.emplace(tok, i);
    }
    if (counts.size() <= maxUniqueTokens) {
        // Still deduplicate excessive repetitions (cap multiplicity at 2 per token)
        std::unordered_map<std::string, size_t> emitted;
        std::vector<std::string> compactTokens;
        compactTokens.reserve(std::min(rawTokens.size(), maxUniqueTokens * 2));
        for (const auto& tok : rawTokens) {
            if (++emitted[tok] <= 2) compactTokens.push_back(tok);
        }
        return compactTokens;
    }

    std::vector<TokenWeight> scored;
    scored.reserve(counts.size());
    for (const auto& kv : counts) {
        const std::string& tok = kv.first;
        size_t dfCount = 0;
        if (compact) {
            if (const auto* compactTerm = compact->find(tok)) {
                dfCount += compactTerm->documentFrequency;
            }
        }
        if (index.hasMappedTerms()) {
            dfCount += index.findTermDf(tok);
        } else {
            const auto invIt = index.invertedIndex.find(tok);
            if (invIt != index.invertedIndex.end()) {
                dfCount += invIt->second.size();
            }
        }
        if (dfCount == 0) continue;
        const double df = static_cast<double>(dfCount);
        const double idf = std::log1p((totalDocs - df + 0.5) / (df + 0.5));
        double bonus = 0.0;
        for (char c : tok) {
            if (c == '_' || c == '.' || c == '/' || c == '-' || std::isdigit(static_cast<unsigned char>(c))) {
                bonus = 1.4;
                break;
            }
        }
        if (tok.size() >= 12) bonus += 0.85;
        else if (tok.size() >= 7) bonus += 0.35;
        const double repeatBoost = kv.second >= 2 ? 0.25 : 0.0;
        scored.push_back({tok, idf + bonus + repeatBoost, firstPos[tok]});
    }
    if (scored.empty()) return std::vector<std::string>(rawTokens.begin(), rawTokens.begin() + std::min(rawTokens.size(), maxUniqueTokens));

    if (scored.size() > maxUniqueTokens) {
        std::nth_element(
            scored.begin(),
            scored.begin() + static_cast<std::ptrdiff_t>(maxUniqueTokens),
            scored.end(),
            [](const TokenWeight& a, const TokenWeight& b) {
                const double wa = std::isfinite(a.weight) ? a.weight : -1e300;
                const double wb = std::isfinite(b.weight) ? b.weight : -1e300;
                if (wa != wb) return wa > wb;
                return a.firstPos < b.firstPos;
            }
        );
        scored.resize(maxUniqueTokens);
    }
    std::sort(scored.begin(), scored.end(), [](const TokenWeight& a, const TokenWeight& b) {
        return a.firstPos < b.firstPos;
    });

    std::vector<std::string> focused;
    focused.reserve(scored.size());
    for (auto& item : scored) focused.push_back(std::move(item.token));
    return focused;
}

struct ParsedQueryNegation {
    std::string positiveText;
    std::vector<std::string> negatedTargets;
};

inline bool isNegatedFileOrIdentTarget(const std::string& cleanLower) {
    if (cleanLower.size() < 3) return false;
    if (cleanLower.find('/') != std::string::npos ||
        cleanLower.find('\\') != std::string::npos) {
        return true;
    }
    const size_t dot = cleanLower.find_last_of('.');
    if (dot != std::string::npos && dot + 1 < cleanLower.size()) {
        const std::string ext = cleanLower.substr(dot);
        static const std::unordered_set<std::string> kExts = {
            ".py", ".ts", ".tsx", ".js", ".jsx", ".cpp", ".hpp", ".cc", ".h", ".c",
            ".rs", ".go", ".java", ".cs", ".json", ".yaml", ".yml", ".toml", ".md",
            ".sh", ".ps1", ".css", ".html", ".sql"
        };
        if (dot > 0 && kExts.count(ext)) return true;
        // Dotfiles like .gitignore, .env, .eslintrc
        if (dot == 0 && cleanLower.size() >= 4) {
            bool allIdent = true;
            for (size_t k = 1; k < cleanLower.size(); ++k) {
                const unsigned char ch = static_cast<unsigned char>(cleanLower[k]);
                if (!std::isalnum(ch) && ch != '_' && ch != '-') {
                    allIdent = false;
                    break;
                }
            }
            if (allIdent) return true;
        }
    }
    if (cleanLower.size() >= 4 && cleanLower.find('_') != std::string::npos) {
        return true;
    }
    if (cleanLower.size() >= 5 && cleanLower.find('-') != std::string::npos) {
        // Ignore common hyphenated English modifiers (hard-coded, read-only, end-to-end,
        // re-running, built-in, up-to-date, non-ascii, etc.) so prose caveats never mask
        // or negate real targets.
        static const std::unordered_set<std::string> kEnglishHyphenWords = {
            "hard-coded", "read-only", "write-only", "end-to-end", "built-in", "up-to-date",
            "re-running", "re-run", "non-ascii", "zero-noise", "long-term", "short-term",
            "high-level", "low-level", "real-time", "in-place", "in-memory", "on-disk",
            "off-line", "on-line", "cross-file", "multi-file", "single-file", "well-known",
            "pre-existing", "post-compaction", "fail-closed", "fail-open", "top-level",
            "first-stage", "second-stage", "sub-millisecond", "zero-copy", "lock-free",
            "thread-safe", "case-sensitive", "case-insensitive", "self-contained"
        };
        if (kEnglishHyphenWords.count(cleanLower)) return false;
        // Reject generic re-*/non-*/pre-*/post-*/un-* prose prefixes unless they carry digits/code shape.
        const size_t dash = cleanLower.find('-');
        const std::string prefix = cleanLower.substr(0, dash);
        if (prefix == "re" || prefix == "non" || prefix == "pre" || prefix == "post" ||
            prefix == "un" || prefix == "self" || prefix == "anti" || prefix == "auto") {
            return false;
        }
        return true;
    }
    return false;
}

inline std::string stripQueryTokenPunct(const std::string& tok) {
    size_t start = 0;
    size_t end = tok.size();
    while (start < end) {
        const unsigned char c = static_cast<unsigned char>(tok[start]);
        if (c == '`' || c == '\'' || c == '"' || c == '(' || c == '[' || c == '{' ||
            c == ',' || c == ';' || c == ':') {
            ++start;
        } else if (c == '.') {
            // Preserve leading '.' for dotfiles (.gitignore) and relative paths (.agents/...),
            // strip only repeated ellipsis dots ("...").
            if (start + 1 < end && tok[start + 1] == '.') {
                ++start;
            } else {
                break;
            }
        } else {
            break;
        }
    }
    while (end > start) {
        const unsigned char c = static_cast<unsigned char>(tok[end - 1]);
        if (c == '`' || c == '\'' || c == '"' || c == ')' || c == ']' || c == '}' ||
            c == ',' || c == ';' || c == ':' || c == '?' || c == '!' || c == '.') {
            --end;
        } else {
            break;
        }
    }
    std::string out = tok.substr(start, end - start);
    // Strip trailing :line or :line:col locators (e.g. src/foo.cpp:42 -> src/foo.cpp)
    while (!out.empty()) {
        const size_t colon = out.find_last_of(':');
        if (colon == std::string::npos || colon == 0 || colon + 1 >= out.size()) break;
        bool allDigits = true;
        for (size_t k = colon + 1; k < out.size(); ++k) {
            if (!std::isdigit(static_cast<unsigned char>(out[k]))) {
                allDigits = false;
                break;
            }
        }
        if (!allDigits) break;
        out.resize(colon);
    }
    for (char& ch : out) {
        if (ch == '\\') ch = '/';
        else if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    return out;
}

inline ParsedQueryNegation parseQueryNegation(const std::string& queryText) {
    ParsedQueryNegation out;
    out.positiveText = queryText;
    if (queryText.empty()) return out;

    std::vector<std::string> rawWords;
    std::vector<std::string> lowWords;
    size_t pos = 0;
    while (pos < queryText.size()) {
        while (pos < queryText.size() && std::isspace(static_cast<unsigned char>(queryText[pos]))) {
            ++pos;
        }
        if (pos >= queryText.size()) break;
        const size_t start = pos;
        while (pos < queryText.size() && !std::isspace(static_cast<unsigned char>(queryText[pos]))) {
            ++pos;
        }
        rawWords.push_back(queryText.substr(start, pos - start));
        lowWords.push_back(stripQueryTokenPunct(rawWords.back()));
    }
    if (rawWords.size() < 2) return out;

    static const std::unordered_set<std::string> kSingleTriggers = {
        "without", "don't", "dont", "avoid", "exclude", "excluding", "except",
        "skip", "skipping", "ignore", "ignoring", "never",
        "cannot", "can't", "cant", "won't", "wont", "shouldn't", "shouldnt"
    };
    static const std::unordered_set<std::string> kSymptomVerbs = {
        "crash", "crashes", "crashed", "fail", "fails", "failed", "failing",
        "error", "errors", "throws", "throw", "threw", "hang", "hangs", "breaks", "broken"
    };
    static const std::unordered_set<std::string> kSymptomFollow = {
        "returns", "return", "calls", "call", "matches", "match", "fires", "fire",
        "runs", "run", "loads", "load", "saves", "save", "writes", "write", "finishes"
    };
    static const std::unordered_set<std::string> kNotSecond = {
        "touch", "touching", "modify", "modifying", "edit", "editing",
        "change", "changing", "update", "updating", "alter", "altering",
        "include", "including", "use", "using"
    };
    static const std::unordered_set<std::string> kAuthorityOnlyVerbs = {
        "implement", "implementing", "execute", "executing", "apply", "applying",
        "commit", "committing", "push", "pushing", "deploy", "deploying",
        "run", "running", "rewrite", "rewriting"
    };
    // "Don't", "never" and "can't" usually negate a thought or describe a symptom
    // ("I don't think server.py is right", "it can't load config.json"). They exclude
    // a file only when followed by an exclusion verb or by the file itself.
    static const std::unordered_set<std::string> kNegatedAuxiliaries = {
        "don't", "dont", "never", "cannot", "can't", "cant",
        "won't", "wont", "shouldn't", "shouldnt"
    };
    static const std::unordered_set<std::string> kInabilityAuxiliaries = {
        "cannot", "can't", "cant", "won't", "wont"
    };
    static const std::unordered_set<std::string> kExclusionVerbs = {
        "look", "search", "open", "read", "inspect", "check", "return", "show",
        "list", "mention", "consider", "delete", "remove", "rename", "overwrite",
        "break", "refactor", "mix"
    };
    static const std::unordered_set<std::string> kClauseStop = {
        "but", "instead", "only", "focus", "focusing", "while", "however"
    };

    auto hasExplicitLineLocator = [](const std::string& rawTok) -> bool {
        const size_t colon = rawTok.find_last_of(':');
        if (colon == std::string::npos || colon == 0 || colon + 1 >= rawTok.size()) return false;
        size_t end = rawTok.size();
        while (end > colon + 1 && !std::isalnum(static_cast<unsigned char>(rawTok[end - 1]))) {
            --end;
        }
        if (end <= colon + 1) return false;
        for (size_t k = colon + 1; k < end; ++k) {
            if (!std::isdigit(static_cast<unsigned char>(rawTok[k]))) return false;
        }
        return true;
    };

    auto excludesFile = [&](size_t next, bool inability) -> bool {
        if (next >= lowWords.size()) return false;
        const std::string& word = lowWords[next];
        return kNotSecond.count(word) || isNegatedFileOrIdentTarget(word) ||
               (!inability && kExclusionVerbs.count(word));
    };

    std::vector<uint8_t> masked(rawWords.size(), 0);
    std::unordered_set<std::string> negSet;
    for (size_t i = 0; i < lowWords.size(); ++i) {
        size_t clauseStart = i;
        size_t scan = i + 1;
        bool triggered = false;
        if (kSingleTriggers.count(lowWords[i])) {
            // Avoid mistaking bug-symptom prose ("crashes without user_token",
            // "never returns in foo_bar.py") or action-authority caveats
            // ("don't implement", "never push") for a retrieval exclusion directive.
            if (lowWords[i] == "without" && i > 0 && kSymptomVerbs.count(lowWords[i - 1])) {
                triggered = false;
            } else if (lowWords[i] == "never" && i + 1 < lowWords.size() &&
                       kSymptomFollow.count(lowWords[i + 1])) {
                triggered = false;
            } else if (i + 1 < lowWords.size() && kAuthorityOnlyVerbs.count(lowWords[i + 1])) {
                triggered = false;
            } else {
                triggered = !kNegatedAuxiliaries.count(lowWords[i]) ||
                            excludesFile(i + 1, kInabilityAuxiliaries.count(lowWords[i]) > 0);
            }
        } else if ((lowWords[i] == "do" || lowWords[i] == "must" || lowWords[i] == "should") &&
                   i + 1 < lowWords.size() && lowWords[i + 1] == "not") {
            if (i + 2 < lowWords.size() && kAuthorityOnlyVerbs.count(lowWords[i + 2])) {
                triggered = false;
            } else {
                triggered = excludesFile(i + 2, false);
                scan = i + 2;
            }
        } else if (lowWords[i] == "not" && i + 1 < lowWords.size() &&
                   kNotSecond.count(lowWords[i + 1])) {
            triggered = true;
            scan = i + 2;
        }
        if (!triggered) continue;

        std::vector<std::string> clauseTargets;
        size_t clauseEnd = scan;
        const size_t maxScan = std::min(lowWords.size(), scan + 8);
        for (size_t j = scan; j < maxScan; ++j) {
            if (kClauseStop.count(lowWords[j])) break;
            if (!hasExplicitLineLocator(rawWords[j]) && isNegatedFileOrIdentTarget(lowWords[j])) {
                clauseTargets.push_back(lowWords[j]);
            }
            clauseEnd = j + 1;
            const char tail = rawWords[j].empty() ? '\0' : rawWords[j].back();
            if (tail == ',' || tail == '.' || tail == ';' || tail == '?' || tail == '!') break;
        }
        if (!clauseTargets.empty()) {
            for (size_t k = clauseStart; k < clauseEnd; ++k) masked[k] = 1;
            for (const auto& tgt : clauseTargets) {
                if (negSet.insert(tgt).second) out.negatedTargets.push_back(tgt);
                // Only add bare basename when the user did NOT qualify a directory path;
                // negating "legacy/utils.py" must not demote "src/new/utils.py".
                const size_t slash = tgt.find_last_of('/');
                if (slash == std::string::npos && tgt.size() >= 3) {
                    if (negSet.insert(tgt).second) out.negatedTargets.push_back(tgt);
                }
            }
            i = (clauseEnd > 0) ? (clauseEnd - 1) : i;
        }
    }

    if (out.negatedTargets.empty()) return out;

    // Collect positively mentioned targets so a file requested both positively and
    // in a caveat is never demoted.
    std::unordered_set<std::string> positiveTokens;
    std::string rebuilt;
    for (size_t i = 0; i < rawWords.size(); ++i) {
        if (masked[i]) continue;
        if (!rebuilt.empty()) rebuilt += ' ';
        rebuilt += rawWords[i];
        if (isNegatedFileOrIdentTarget(lowWords[i])) {
            positiveTokens.insert(lowWords[i]);
            const size_t slash = lowWords[i].find_last_of('/');
            positiveTokens.insert(
                slash == std::string::npos ? lowWords[i] : lowWords[i].substr(slash + 1)
            );
        }
    }
    if (!rebuilt.empty()) out.positiveText = rebuilt;
    std::vector<std::string> filteredNeg;
    for (const auto& t : out.negatedTargets) {
        if (!positiveTokens.count(t)) filteredNeg.push_back(t);
    }
    out.negatedTargets.swap(filteredNeg);
    return out;
}

inline bool matchesNegatedTarget(
    const std::string& relPath,
    const std::vector<std::string>& negatedTargets
) {
    if (negatedTargets.empty() || relPath.empty()) return false;
    std::string low = relPath;
    for (char& ch : low) {
        if (ch == '\\') ch = '/';
        else if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    const size_t slash = low.find_last_of('/');
    const std::string base = (slash == std::string::npos) ? low : low.substr(slash + 1);
    const size_t dot = base.find_last_of('.');
    const std::string stem = (dot == std::string::npos) ? base : base.substr(0, dot);
    for (const auto& tgt : negatedTargets) {
        if (low == tgt || base == tgt || (tgt.size() >= 4 && stem == tgt)) {
            return true;
        }
        if (low.size() > tgt.size() &&
            low.compare(low.size() - tgt.size(), tgt.size(), tgt) == 0 &&
            low[low.size() - tgt.size() - 1] == '/') {
            return true;
        }
    }
    return false;
}
