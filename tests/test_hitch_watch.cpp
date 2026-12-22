#undef NDEBUG
#include "hitch_watch.h"
#include <cassert>
#include <cstdio>

int main()
{
    HitchWatch w;
    int hitches = 0, slowdowns = 0;
    auto play = [&](uint32_t from, uint32_t to, double ms, uint32_t step = 1) {
        for (uint32_t f = from; f < to; f += step)
        {
            const auto found = w.Add(f, ms + (f % 3) * 0.1);
            hitches += found == HitchWatch::HITCH;
            slowdowns += found == HitchWatch::SLOWDOWN;
        }
    };
    play(1000, 1010, 300);
    play(1010, 2000, 16.7);
    assert(!hitches && !slowdowns);
    assert(w.Add(2000, 45) == HitchWatch::HITCH);
    play(2001, 2500, 16.7);
    assert(!hitches && !slowdowns);
    play(2500, 2700, 22);
    assert(!hitches && slowdowns == 1);
    play(2700, 3000, 16.7);
    assert(w.Add(2999, 500) == HitchWatch::NOTHING);
    assert(w.Add(9000, 500) == HitchWatch::NOTHING);
    play(9003, 9900, 33, 3);
    assert(!hitches && slowdowns == 1);
    puts("ok");
}
