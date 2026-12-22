#pragma once
#include <cstdint>
#include <cstring>

// Share edge detection across DS/GBA and all input sources. A held button must
// be released after a menu/focus transition before it can toggle playback.
struct FastForwardButton
{
    bool downBefore = false, armed = true;
    void Block() { armed = false; }
    bool Update(bool toggle, bool down, bool active, bool& latched)
    {
        const bool edge = down && !downBefore;
        if (!active) armed = false;
        bool changed = false;
        if (active && armed && toggle && edge) { latched = !latched; changed = true; }
        downBefore = down;
        if (active && !down) armed = true;
        return changed;
    }
    bool Requested(bool toggle, bool down, bool latched) const
    {
        return latched || (!toggle && armed && down);
    }
};

// Analog triggers need distinct press/release thresholds. A single 0.5 threshold
// turns harmless pressure noise into alternating button edges (including Toggle).
struct FastForwardTrigger
{
    bool held = false;
    bool Update(float value)
    {
        if (held) { if (value <= 0.25f) held = false; }
        else if (value > 0.5f) held = true;
        return held;
    }
};

// HOLD with SMART FAST off is explicit, continuous fast forward, in menus too.
// The direction-tap brake belongs to Smart Fast, never the physical hold itself.
inline bool FastForwardTapBrake(bool smart, bool directions, bool freeWalk,
                                bool latched, uint32_t elapsed, int speed)
{
    return smart && speed > 1 && directions && !freeWalk && !latched && elapsed < 250;
}

struct FastForwardWindow
{
    double from = 0, seen = 0;
    int frames = 0;
    bool counting = false;
    void Restart(double now) { from = now; frames = 0; }
    bool Next(double now)
    {
        const bool was = counting;
        if (!was) from += now - seen;
        seen = now;
        counting = false;
        return was;
    }
    void Ran(int n) { if (counting) frames += n; }
    double Ms(double now) const { return now - from; }
    double Fps(double now) const { return frames * 1000.0 / Ms(now); }
};

// Function-watch games have no recompiled SoulSilver field probe. Use their own
// watched field and the immediate scene, not the delayed display-layout hysteresis.
inline bool FastForwardWatchedField(bool fieldSeen, const char* scene)
{
    return fieldSeen && scene && std::strcmp(scene, "top") == 0;
}
