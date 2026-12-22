#pragma once
#include <algorithm>
#include <bitset>
#include <cstdint>

struct HitchWatch
{
    enum Found { NOTHING, HITCH, SLOWDOWN };

    Found Add(uint32_t frame, double total)
    {
        const uint32_t step = started ? frame - last : 0;
        started = true;
        last = frame;
        if (step == 0 || step > 16) { recent = 0; return NOTHING; }
        if (ran <= 120) { ran += step; return NOTHING; }
        Usual& u = usual[step];
        const double was = u.ms;
        if (!u.n++) u.ms = total;
        else u.ms += (total > u.ms ? 1 : total < u.ms ? -1 : 0) * std::max(0.002, 8.0 / u.n);
        if (u.n <= 120) { recent = 0; return NOTHING; }
        const bool wasSlow = Slow();
        recent = (recent << 1 | (total > 1.2 * was ? 1u : 0u)) & 0x3FFFFFFF;
        if (Slow() && !wasSlow) return SLOWDOWN;
        return total > std::max(1.5 * was, was + 8) ? HITCH : NOTHING;
    }

private:
    bool Slow() const { return std::bitset<30>(recent).count() > 15; }
    struct Usual { double ms = 0; uint32_t n = 0; } usual[17];
    uint32_t last = 0, ran = 0, recent = 0;
    bool started = false;
};
