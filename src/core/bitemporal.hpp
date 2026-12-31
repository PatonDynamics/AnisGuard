#pragma once
// AnisGuard C++17 Core Module: Bi-Temporal Fact Expiration
// Suppresses facts whose explicit Valid-until timestamp is earlier than current UTC time
// while preserving them on disk for historical audit queries.

#include <cctype>
#include <cstdint>
#include <ctime>
#include <string>

namespace anisguard_bitemporal {

// Pure integer Gregorian civil date to days since 1970-01-01 (Howard Hinnant algorithm).
inline int64_t daysFromCivil(int64_t y, unsigned m, unsigned d) {
    y -= (m <= 2) ? 1 : 0;
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(y - era * 400);
    const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

inline bool parseTwoDigits(const std::string& s, size_t pos, int& out) {
    if (pos + 2 > s.size()) return false;
    if (!std::isdigit(static_cast<unsigned char>(s[pos])) ||
        !std::isdigit(static_cast<unsigned char>(s[pos + 1]))) return false;
    out = (s[pos] - '0') * 10 + (s[pos + 1] - '0');
    return true;
}

inline bool parseFourDigits(const std::string& s, size_t pos, int& out) {
    int hi = 0, lo = 0;
    if (!parseTwoDigits(s, pos, hi) || !parseTwoDigits(s, pos + 2, lo)) return false;
    out = hi * 100 + lo;
    return true;
}

} // namespace anisguard_bitemporal

inline bool isBiTemporalExpired(const std::string& validUntil, std::time_t nowOverride = static_cast<std::time_t>(-1)) {
    if (validUntil.size() < 10) return false;
    // Accept ISO-8601 prefix YYYY-MM-DD or YYYY-MM-DD[T| ]HH:MM:SS[.fff][Z|+HH:MM|-HH:MM|+HHMM|-HHMM]
    int year = 0, month = 0, day = 0;
    if (validUntil[4] != '-' || validUntil[7] != '-' ||
        !anisguard_bitemporal::parseFourDigits(validUntil, 0, year) ||
        !anisguard_bitemporal::parseTwoDigits(validUntil, 5, month) ||
        !anisguard_bitemporal::parseTwoDigits(validUntil, 8, day)) {
        return false;
    }
    if (month < 1 || month > 12 || day < 1 || day > 31) return false;

    const std::time_t now = (nowOverride == static_cast<std::time_t>(-1)) ? std::time(nullptr) : nowOverride;
    if (now == static_cast<std::time_t>(-1)) return false;
    std::tm utc{};
#ifdef _WIN32
    if (gmtime_s(&utc, &now) != 0) return false;
#else
    if (gmtime_r(&now, &utc) == nullptr) return false;
#endif
    const bool hasFullTime =
        validUntil.size() >= 19 &&
        (validUntil[10] == 'T' || validUntil[10] == 't' || validUntil[10] == ' ') &&
        validUntil[13] == ':' && validUntil[16] == ':';
    if (hasFullTime) {
        int hour = 0, minute = 0, second = 0;
        if (!anisguard_bitemporal::parseTwoDigits(validUntil, 11, hour) ||
            !anisguard_bitemporal::parseTwoDigits(validUntil, 14, minute) ||
            !anisguard_bitemporal::parseTwoDigits(validUntil, 17, second)) {
            return false;
        }
        if (hour < 0 || hour > 23 || minute < 0 || minute > 59 || second < 0 || second > 59) {
            return false;
        }
        size_t pos = 19;
        // Skip optional fractional seconds (.123456)
        if (pos < validUntil.size() && validUntil[pos] == '.') {
            ++pos;
            while (pos < validUntil.size() && std::isdigit(static_cast<unsigned char>(validUntil[pos]))) {
                ++pos;
            }
        }
        int64_t tzOffsetSec = 0;
        if (pos < validUntil.size()) {
            const char tz = validUntil[pos];
            if (tz == 'Z' || tz == 'z') {
                tzOffsetSec = 0;
            } else if (tz == '+' || tz == '-') {
                const int64_t sign = (tz == '+') ? 1 : -1;
                int offH = 0, offM = 0;
                if (pos + 6 <= validUntil.size() && validUntil[pos + 3] == ':') {
                    if (!anisguard_bitemporal::parseTwoDigits(validUntil, pos + 1, offH) ||
                        !anisguard_bitemporal::parseTwoDigits(validUntil, pos + 4, offM)) {
                        return false;
                    }
                } else if (pos + 5 <= validUntil.size()) {
                    if (!anisguard_bitemporal::parseTwoDigits(validUntil, pos + 1, offH) ||
                        !anisguard_bitemporal::parseTwoDigits(validUntil, pos + 3, offM)) {
                        return false;
                    }
                } else {
                    return false;
                }
                if (offH < 0 || offH > 23 || offM < 0 || offM > 59) return false;
                tzOffsetSec = sign * (static_cast<int64_t>(offH) * 3600 + static_cast<int64_t>(offM) * 60);
            }
        }
        const int64_t days = anisguard_bitemporal::daysFromCivil(
            static_cast<int64_t>(year), static_cast<unsigned>(month), static_cast<unsigned>(day));
        const int64_t localEpoch = days * 86400 +
            static_cast<int64_t>(hour) * 3600 +
            static_cast<int64_t>(minute) * 60 +
            static_cast<int64_t>(second);
        const int64_t utcEpoch = localEpoch - tzOffsetSec;
        return utcEpoch < static_cast<int64_t>(now);
    }
    char buf[32]{};
    const size_t n = std::strftime(buf, sizeof(buf), "%Y-%m-%d", &utc);
    if (n < 10) return false;
    return validUntil.substr(0, 10) < std::string(buf, 10);
}
