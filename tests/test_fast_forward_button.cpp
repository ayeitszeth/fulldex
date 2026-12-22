#include "fast_forward_button.h"
#include <cassert>
#include <initializer_list>

static double Measured(int slow, double pictureMs)
{
    FastForwardWindow w;
    double now = 1000;
    w.Next(now);
    w.Restart(now);
    w.counting = true;
    for (int i = 0;; i++)
    {
        const bool fast = i == 0 || i % 10 >= slow;
        if (i) { w.Next(now); if (fast && w.Ms(now) >= 500) return w.Fps(now); w.counting = fast; }
        w.Ran(fast ? 2 : 1);
        now += pictureMs;
    }
}

int main()
{
    FastForwardButton input;
    bool latch = false;
    assert(!input.Update(false, true, true, latch));
    assert(input.Requested(false, true, latch));
    input.Update(false, false, true, latch);
    assert(!input.Requested(false, false, latch));
    assert(input.Update(true, true, true, latch) && latch);
    for (int i=0;i<100;i++) assert(!input.Update(true, true, true, latch) && latch);
    input.Update(true, false, true, latch);
    assert(input.Update(true, true, true, latch) && !latch);
    assert(!input.Requested(true, true, latch));
    // Opening menus/remapping while held must not produce a second press.
    input.Update(true, true, false, latch);
    assert(!input.Update(true, true, true, latch) && !latch);
    input.Update(true, false, true, latch);
    assert(input.Update(true, true, true, latch) && latch);
    // Focus loss and reconnect require a release before the next press.
    input.Block();
    assert(!input.Update(true, true, true, latch) && latch);
    input.Update(true, false, true, latch);
    assert(input.Update(true, true, true, latch) && !latch);
    input.Update(true, false, true, latch);
    assert(!input.Update(true, true, false, latch));
    assert(!input.Update(true, true, true, latch));
    input.Update(true, false, true, latch);
    assert(input.Update(true, true, true, latch) && latch);
    // Keyboard input may be suppressed by a menu; release there is not rearming.
    latch = false;
    input.Update(true, false, false, latch);
    assert(!input.Update(true, true, true, latch) && !latch);
    input.Update(true, false, true, latch);
    assert(input.Update(true, true, true, latch) && latch);
    // A menu-latched preference still works in Hold mode.
    assert(input.Requested(false, false, latch));

    // Analog pressure around 0.5 must not release a held trigger or toggle twice.
    {
        FastForwardTrigger trigger;
        FastForwardButton hold;
        bool lock = false;
        assert(!trigger.Update(0.49f));
        assert(trigger.Update(0.51f));
        for (int n=0; n<1000; ++n) {
            const float pressure[] = {0.49f, 0.51f, 0.47f, 0.7f, 0.3f, 1.0f};
            bool down = trigger.Update(pressure[n%6]);
            assert(down);
            assert(!hold.Update(false, down, true, lock));
            assert(hold.Requested(false, down, lock));
        }
        assert(!trigger.Update(0.0f));
        hold.Update(false, false, true, lock);
        assert(!hold.Requested(false, false, lock));
        FastForwardButton toggle;
        assert(toggle.Update(true, trigger.Update(1.0f), true, lock) && lock);
        for (float value : {0.49f, 0.51f, 0.4f, 0.75f})
            assert(!toggle.Update(true, trigger.Update(value), true, lock) && lock);
        toggle.Update(true, trigger.Update(0.0f), true, lock);
        assert(toggle.Update(true, trigger.Update(1.0f), true, lock) && !lock);
    }
    // Explicit Hold must never be throttled for a new direction with Smart Fast off.
    for (uint32_t elapsed : {0u, 1u, 100u, 249u, 250u, 500u}) {
        assert(!FastForwardTapBrake(false, true, false, false, elapsed, 8));
        assert(!FastForwardTapBrake(true, true, true, false, elapsed, 8));
        assert(!FastForwardTapBrake(true, true, false, true, elapsed, 8));
    }
    assert(FastForwardTapBrake(true, true, false, false, 0, 8));
    assert(!FastForwardTapBrake(true, true, false, false, 250, 8));
    assert(!FastForwardTapBrake(true, false, false, false, 0, 8));
    for (int slow = 0; slow < 10; slow++)
    {
        const double fps = Measured(slow, 1000 / 59.8261);
        assert(fps > 119.6 && fps < 119.7);
        assert(Measured(slow, 1000 / 45.0) < 91);
    }
    assert(FastForwardWatchedField(true, "top"));
    for (const char* scene : {"bag", "start-menu", "battle", "summary", "intro"})
        assert(!FastForwardWatchedField(true, scene));
    assert(!FastForwardWatchedField(false, "top"));
    assert(!FastForwardWatchedField(true, nullptr));
}
