#pragma once

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace anisguard_mcp {

enum class McpToolProfile {
    Full,
    Discover
};

struct McpCatalogEntry {
    std::string name;
    std::string category;
    std::string description;
    std::string rawJson;
};

inline std::string toLowerAscii(const std::string& input) {
    std::string out;
    out.reserve(input.size());
    for (char raw : input) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(raw))));
    }
    return out;
}

inline std::string escapeJsonString(const std::string& input) {
    std::string out;
    out.reserve(input.size() + 16);
    out.push_back('"');
    const std::size_t n = input.size();
    for (std::size_t i = 0; i < n; ) {
        const unsigned char ch = static_cast<unsigned char>(input[i]);
        switch (ch) {
            case '"': out += "\\\""; ++i; break;
            case '\\': out += "\\\\"; ++i; break;
            case '\b': out += "\\b"; ++i; break;
            case '\f': out += "\\f"; ++i; break;
            case '\n': out += "\\n"; ++i; break;
            case '\r': out += "\\r"; ++i; break;
            case '\t': out += "\\t"; ++i; break;
            default:
                if (ch < 0x20) {
                    const char hex[] = "0123456789abcdef";
                    out += "\\u00";
                    out.push_back(hex[(ch >> 4) & 0x0f]);
                    out.push_back(hex[ch & 0x0f]);
                    ++i;
                } else if (ch < 0x80) {
                    out.push_back(static_cast<char>(ch));
                    ++i;
                } else if (ch >= 0xC2 && ch <= 0xDF && i + 1 < n &&
                           (static_cast<unsigned char>(input[i + 1]) & 0xC0) == 0x80) {
                    out.append(input, i, 2);
                    i += 2;
                } else if (ch >= 0xE0 && ch <= 0xEF && i + 2 < n) {
                    const unsigned char c1 = static_cast<unsigned char>(input[i + 1]);
                    const unsigned char c2 = static_cast<unsigned char>(input[i + 2]);
                    if (((c1 & 0xC0) == 0x80) && ((c2 & 0xC0) == 0x80) &&
                        !(ch == 0xE0 && c1 < 0xA0) && !(ch == 0xED && c1 >= 0xA0)) {
                        out.append(input, i, 3);
                        i += 3;
                    } else {
                        out += "\\ufffd";
                        ++i;
                    }
                } else if (ch >= 0xF0 && ch <= 0xF4 && i + 3 < n) {
                    const unsigned char c1 = static_cast<unsigned char>(input[i + 1]);
                    const unsigned char c2 = static_cast<unsigned char>(input[i + 2]);
                    const unsigned char c3 = static_cast<unsigned char>(input[i + 3]);
                    if (((c1 & 0xC0) == 0x80) && ((c2 & 0xC0) == 0x80) && ((c3 & 0xC0) == 0x80) &&
                        !(ch == 0xF0 && c1 < 0x90) && !(ch == 0xF4 && c1 >= 0x90)) {
                        out.append(input, i, 4);
                        i += 4;
                    } else {
                        out += "\\ufffd";
                        ++i;
                    }
                } else {
                    out += "\\ufffd";
                    ++i;
                }
        }
    }
    out.push_back('"');
    return out;
}

inline McpToolProfile resolveMcpToolProfile(int argc, char* argv[]) {
    std::string raw;
    for (int i = 2; i < argc; ++i) {
        const std::string arg = argv[i] ? std::string(argv[i]) : std::string();
        if ((arg == "--profile" || arg == "--mcp-profile") && i + 1 < argc && argv[i + 1]) {
            raw = argv[++i];
        } else if (arg.rfind("--profile=", 0) == 0) {
            raw = arg.substr(10);
        } else if (arg.rfind("--mcp-profile=", 0) == 0) {
            raw = arg.substr(14);
        }
    }
    if (raw.empty()) {
        const char* envVal = std::getenv("ANISGUARD_MCP_PROFILE");
        if (envVal && *envVal) raw = envVal;
    }
    const std::string norm = toLowerAscii(raw);
    if (norm == "discover" || norm == "slim") {
        return McpToolProfile::Discover;
    }
    return McpToolProfile::Full;
}

inline std::string classifyMcpToolCategory(const std::string& name) {
    if (name == "query_memory" || name == "record_memory_checkpoint" ||
        name == "get_memory_status" || name == "begin_session") {
        return "memory";
    }
    if (name.find("global") != std::string::npos) return "global";
    if (name.find("hela") != std::string::npos) return "hela";
    if (name.find("liaison") != std::string::npos) return "liaison";
    if (name.find("settings") != std::string::npos) return "settings";
    if (name.compare(0, 8, "product_") == 0) return "product";
    if (name == "execute_context_flow" || name == "get_workflow_profile" ||
        name == "recommend_turn_capabilities") {
        return "workflow";
    }
    return "library";
}

inline std::string extractShallowString(const std::string& objJson, const std::string& key) {
    const std::string needle = "\"" + key + "\"";
    std::size_t pos = 0;
    int depth = 0;
    bool inStr = false;
    bool escaped = false;
    while (pos < objJson.size()) {
        const char c = objJson[pos];
        if (inStr) {
            if (escaped) {
                escaped = false;
            } else if (c == '\\') {
                escaped = true;
            } else if (c == '"') {
                inStr = false;
            }
            ++pos;
            continue;
        }
        if (c == '{' || c == '[') {
            ++depth;
            ++pos;
            continue;
        }
        if (c == '}' || c == ']') {
            --depth;
            ++pos;
            continue;
        }
        if (depth == 1 && c == '"' && objJson.compare(pos, needle.size(), needle) == 0) {
            std::size_t q = pos + needle.size();
            while (q < objJson.size() && std::isspace(static_cast<unsigned char>(objJson[q]))) ++q;
            if (q < objJson.size() && objJson[q] == ':') {
                ++q;
                while (q < objJson.size() && std::isspace(static_cast<unsigned char>(objJson[q]))) ++q;
                if (q < objJson.size() && objJson[q] == '"') {
                    ++q;
                    std::string val;
                    bool esc = false;
                    while (q < objJson.size()) {
                        const char ch = objJson[q++];
                        if (esc) {
                            if (ch == 'n') val.push_back('\n');
                            else if (ch == 't') val.push_back('\t');
                            else val.push_back(ch);
                            esc = false;
                        } else if (ch == '\\') {
                            esc = true;
                        } else if (ch == '"') {
                            return val;
                        } else {
                            val.push_back(ch);
                        }
                    }
                }
            }
        }
        if (c == '"') {
            inStr = true;
        }
        ++pos;
    }
    return "";
}

inline std::vector<McpCatalogEntry> parseMcpToolCatalogEntries(const std::string& fullArrayJson) {
    std::vector<McpCatalogEntry> entries;
    int depth = 0;
    bool inStr = false;
    bool escaped = false;
    std::size_t objStart = std::string::npos;

    for (std::size_t i = 0; i < fullArrayJson.size(); ++i) {
        const char c = fullArrayJson[i];
        if (inStr) {
            if (escaped) {
                escaped = false;
            } else if (c == '\\') {
                escaped = true;
            } else if (c == '"') {
                inStr = false;
            }
            continue;
        }
        if (c == '"') {
            inStr = true;
            continue;
        }
        if (c == '{') {
            if (depth == 0) objStart = i;
            ++depth;
        } else if (c == '}') {
            --depth;
            if (depth == 0 && objStart != std::string::npos) {
                McpCatalogEntry entry;
                entry.rawJson = fullArrayJson.substr(objStart, i - objStart + 1);
                entry.name = extractShallowString(entry.rawJson, "name");
                entry.description = extractShallowString(entry.rawJson, "description");
                entry.category = classifyMcpToolCategory(entry.name);
                if (!entry.name.empty()) {
                    entries.push_back(std::move(entry));
                }
                objStart = std::string::npos;
            }
        }
    }
    return entries;
}

inline bool isKnownCatalogTool(const std::vector<McpCatalogEntry>& entries, const std::string& name) {
    if (name.empty() || name == "discover_anisguard_tools" || name == "invoke_anisguard_tool") {
        return false;
    }
    for (const auto& entry : entries) {
        if (entry.name == name) return true;
    }
    return false;
}

inline std::string discoverMetaToolSchemasJson() {
    return
        "{\"name\":\"discover_anisguard_tools\","
        "\"description\":\"Progressive tool discovery: search AnisGuard's full 38-tool catalog by keyword or category (memory, global, hela, library, liaison, settings, workflow, product) and retrieve only the exact matching schemas on demand.\","
        "\"inputSchema\":{\"type\":\"object\",\"properties\":{"
        "\"query\":{\"type\":\"string\",\"maxLength\":256,\"description\":\"Keywords describing what you need (e.g. 'hela consolidation', 'settings', 'repository library', 'liaison'). Omit to list by category.\"},"
        "\"category\":{\"type\":\"string\",\"enum\":[\"all\",\"memory\",\"global\",\"hela\",\"library\",\"liaison\",\"settings\",\"workflow\",\"product\"],\"default\":\"all\"},"
        "\"limit\":{\"type\":\"integer\",\"minimum\":1,\"maximum\":12,\"default\":5},"
        "\"include_schema\":{\"type\":\"boolean\",\"default\":true,\"description\":\"Include full inputSchema JSON for each matched tool (default true).\"}"
        "}}},"
        "{\"name\":\"invoke_anisguard_tool\","
        "\"description\":\"Invoke any tool discovered via discover_anisguard_tools using its exact tool_name and arguments object under the same repository scope and security guards.\","
        "\"inputSchema\":{\"type\":\"object\",\"properties\":{"
        "\"tool_name\":{\"type\":\"string\",\"minLength\":1,\"maxLength\":64,\"pattern\":\"^[a-z][a-z0-9_]{1,63}$\"},"
        "\"arguments\":{\"type\":\"object\",\"description\":\"Arguments object matching the discovered tool's inputSchema (including repo_scope).\"}"
        "},\"required\":[\"tool_name\",\"arguments\"]}}";
}

inline std::string buildDiscoverMcpToolsArrayJson(const std::vector<McpCatalogEntry>& entries) {
    static const std::vector<std::string> kPinnedNames = {
        "query_memory",
        "record_memory_checkpoint",
        "get_memory_status",
        "begin_session",
        "execute_context_flow"
    };
    std::string out = "[";
    bool first = true;
    for (const auto& pinned : kPinnedNames) {
        for (const auto& entry : entries) {
            if (entry.name == pinned) {
                if (!first) out.push_back(',');
                out += entry.rawJson;
                first = false;
                break;
            }
        }
    }
    if (!first) out.push_back(',');
    out += discoverMetaToolSchemasJson();
    out.push_back(']');
    return out;
}

inline std::vector<std::string> tokenizeQueryTerms(const std::string& query) {
    std::vector<std::string> terms;
    std::string cur;
    for (unsigned char ch : query) {
        if (std::isalnum(ch) || ch == '_') {
            cur.push_back(static_cast<char>(std::tolower(ch)));
        } else if (!cur.empty()) {
            if (cur.size() >= 2) terms.push_back(cur);
            cur.clear();
        }
    }
    if (cur.size() >= 2) terms.push_back(cur);
    return terms;
}

inline std::string classifyMcpToolDoor(const std::string& name) {
    if (name == "begin_session" || name == "get_memory_status" ||
        name == "get_workflow_profile" || name == "get_global_context" ||
        name == "record_repository_library_usage" ||
        name == "recommend_turn_capabilities") {
        return "background_plumbing";
    }
    if (name == "query_memory" || name == "record_memory_checkpoint" ||
        name == "execute_context_flow" || name == "query_global_memory" ||
        name == "read_file_chunk" || name == "get_file_skeleton" ||
        name == "query_relationships" || name == "query_repository_library") {
        return "agent_rag";
    }
    return "console_admin";
}

inline std::string discoverWorkflowGuideJson() {
    return
        "{"
        "\"auto_hooks\":\"IDE hooks automatically inject Turn-1 briefings, Turn-2+ deltas, and capture PostToolUse/PreCompact learning; skip redundant begin_session when startup context already arrived.\","
        "\"agent_rag_door\":\"Use query_memory, execute_context_flow, and record_memory_checkpoint directly; use discover_anisguard_tools + invoke_anisguard_tool for any other catalog tool.\","
        "\"console_and_skills_door\":\"Human Console UI, stacked skills (search_skill_vault / load_vault_skill), and domain-collapsed admin inspection (console_admin_router) live on the companion anisguard_console MCP server.\","
        "\"nuance_toggles\":\"Toggle harvested capabilities via ANISGUARD_INTENT_POLARITY=1|0, ANISGUARD_CROSS_LAYER_PACK=1|0, ANISGUARD_NEGATIVE_INVARIANTS=1|0, ANISGUARD_SEQUENTIAL_PREDICTOR=shadow|on|off.\""
        "}";
}

inline std::string handleDiscoverAnisguardTools(
    const std::vector<McpCatalogEntry>& entries,
    const std::string& query,
    const std::string& category,
    int limit,
    bool includeSchema
) {
    const std::string catNorm = category.empty() ? "all" : toLowerAscii(category);
    const int clampedLimit = std::max(1, std::min(12, limit <= 0 ? 5 : limit));
    const std::string qLower = toLowerAscii(query);
    const std::vector<std::string> terms = tokenizeQueryTerms(qLower);

    std::map<std::string, int> catCounts;
    std::map<std::string, int> doorCounts;
    for (const auto& e : entries) {
        catCounts[e.category] += 1;
        doorCounts[classifyMcpToolDoor(e.name)] += 1;
    }

    struct Scored {
        int score;
        std::size_t idx;
    };
    std::vector<Scored> scored;
    for (std::size_t i = 0; i < entries.size(); ++i) {
        const auto& e = entries[i];
        if (catNorm != "all" && e.category != catNorm) continue;
        const std::string nameL = toLowerAscii(e.name);
        const std::string descL = toLowerAscii(e.description);
        const std::string door = classifyMcpToolDoor(e.name);
        int s = 0;
        if (terms.empty() || qLower == "help" || qLower == "guide") {
            s = 1;
        } else {
            if (nameL == qLower) s += 25;
            for (const auto& t : terms) {
                if (nameL.find(t) != std::string::npos) s += 6;
                if (e.category.find(t) != std::string::npos) s += 4;
                if (door.find(t) != std::string::npos) s += 3;
                if (descL.find(t) != std::string::npos) s += 2;
            }
        }
        if (s > 0) scored.push_back({s, i});
    }

    std::stable_sort(scored.begin(), scored.end(), [&](const Scored& a, const Scored& b) {
        if (a.score != b.score) return a.score > b.score;
        return entries[a.idx].name < entries[b.idx].name;
    });
    if (scored.size() > static_cast<std::size_t>(clampedLimit)) {
        scored.resize(static_cast<std::size_t>(clampedLimit));
    }

    std::ostringstream out;
    out << "{\"success\":true,\"profile\":\"discover\",\"total_catalog_tools\":" << entries.size()
        << ",\"query\":" << escapeJsonString(query)
        << ",\"category\":" << escapeJsonString(catNorm)
        << ",\"returned_count\":" << scored.size()
        << ",\"categories\":{";
    bool firstCat = true;
    for (const auto& kv : catCounts) {
        if (!firstCat) out << ',';
        out << escapeJsonString(kv.first) << ':' << kv.second;
        firstCat = false;
    }
    out << "},\"door_counts\":{";
    bool firstDoor = true;
    for (const auto& kv : doorCounts) {
        if (!firstDoor) out << ',';
        out << escapeJsonString(kv.first) << ':' << kv.second;
        firstDoor = false;
    }
    out << "},\"workflow_guide\":" << discoverWorkflowGuideJson()
        << ",\"tools\":[";
    for (std::size_t k = 0; k < scored.size(); ++k) {
        if (k > 0) out << ',';
        const auto& e = entries[scored[k].idx];
        const std::string door = classifyMcpToolDoor(e.name);
        if (includeSchema) {
            out << "{\"category\":" << escapeJsonString(e.category)
                << ",\"door\":" << escapeJsonString(door)
                << ",\"score\":" << scored[k].score
                << ",\"tool\":" << e.rawJson << "}";
        } else {
            out << "{\"name\":" << escapeJsonString(e.name)
                << ",\"category\":" << escapeJsonString(e.category)
                << ",\"door\":" << escapeJsonString(door)
                << ",\"score\":" << scored[k].score
                << ",\"description\":" << escapeJsonString(e.description) << "}";
        }
    }
    out << "],\"usage\":\"Call invoke_anisguard_tool with tool_name and arguments matching the discovered tool schema.\"}";
    return out.str();
}

}  // namespace anisguard_mcp
