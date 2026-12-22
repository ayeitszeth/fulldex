#pragma once

#include <algorithm>
#include <cstdint>

namespace DS120Pacing
{
inline bool DisplaySupports(int refreshHz)
{
    return refreshHz >= 119;
}

inline double RefreshPeriod(int hz)
{
    const bool pulledDown = hz == 23 || hz == 29 || hz == 47 || hz == 59 || hz == 71 || hz == 95 || hz == 119 || hz == 143 || hz == 239;
    return hz <= 0 ? 1001.0 / 60000.0 : pulledDown ? 1001.0 / ((hz + 1) * 1000.0) : 1.0 / hz;
}

struct Deadline
{
    uint64_t submit = 0;
    uint64_t latest = 0;
};

inline Deadline ExtraDeadline(uint64_t normalDeadline, uint64_t normalPeriod, uint64_t now,
    uint64_t composeBudget, uint64_t presentBudget, uint64_t frequency)
{
    if (!normalPeriod || normalDeadline <= normalPeriod / 2 || normalDeadline <= composeBudget + presentBudget)
        return {};
    const uint64_t submit = normalDeadline - normalPeriod / 2;
    const uint64_t latest = std::min(submit + frequency / 2000, normalDeadline - composeBudget - presentBudget);
    if (submit > latest || now >= latest || composeBudget > latest - now)
        return {};
    return {submit, latest};
}
}
