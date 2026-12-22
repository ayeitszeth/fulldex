from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DisplayPacingTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_present_deadlines_with_ignored_and_working_vsync(self):
        source = (ROOT / 'frontend/main.cpp').read_text()
        period = source[source.index('    auto picturePeriod ='):source.index('    uint64_t lastExtraSource =')]
        present = source[source.index('    auto presentFrame ='):source.index('    auto drawFrame =')]
        harness = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
static uint64_t clockNow, lastDriverReturn;
static bool driverBlocks;
static uint64_t SDL_GetPerformanceCounter() { return ++clockNow; }
static uint32_t SDL_GetTicks() { return clockNow / 1000; }
static int SDL_GL_SetSwapInterval(int) { return 0; }
static void SleepPrecise(double seconds) { clockNow += (uint64_t)(seconds * 1000000); }
static double perfNow() { return clockNow / 1000.0; }
static void SDL_RenderPresent(void*) {
    if (driverBlocks) {
        uint64_t next = lastDriverReturn + 16667;
        while (next < clockNow) next += 16667;
        clockNow = next;
        lastDriverReturn = next;
    }
}
struct DrawJob { bool wantShot = false; };
static void Run(bool blocks, bool sync, bool swapAccepted) {
    clockNow = 1; lastDriverReturn = 0; driverBlocks = blocks;
    bool syncToDisplay = sync, swapPaced = swapAccepted, pipelined = false, perfOn = false;
    int swapQuick = 0, swapSlow = 0, swapShort = 0;
    uint64_t perfFreq = 1000000, nextTick = 0, lastShownAt = 0, lastPresentRet = 0, lastRefresh = 0;
    int shownGaps = 0, shownGapsLong = 0, presented = 0, shownFps = 0, refreshSamples = 0;
    uint32_t fpsSince = 0;
    double refreshPeriod = 1.0 / 240, paceTime = 1.0 / 59.8261;
    int refreshesPerFrame = 4, ffRefreshes = 1;
    bool fast120Active = false;
    uint64_t fast120WindowStart = 0, fast120RetryAt = 0;
    unsigned fast120WindowPictures = 0;
    PICTURE_PERIOD
    std::vector<double> presentIntervals;
    void* renderer = nullptr;
    bool ffPictureTimed = false;
    double pictureWorkFrom = 0, emuFramesMs = 0, emuBeginMs = 0, ffPictureMs = 0;
    auto perfMark = [](int) {};
PRESENT
    DrawJob job;
    for (int i = 0; i < 20; ++i) { clockNow += 2000; presentFrame(job, true); }
    const uint64_t settled = clockNow;
    for (int i = 0; i < 100; ++i) { clockNow += 2000; presentFrame(job, true); }
    // An ignored swap interval is noticed within a few pictures and then paced (not 500 fps);
    // a driver that does hold them, and a refused swap interval, stay at 60.
    assert(clockNow - settled > 1600000 && clockNow - settled < 1900000);
    assert(!swapAccepted || blocks || !swapPaced);
    // The ahead queue owns its deadlines; pace=false must not sleep or advance nextTick.
    const uint64_t before = clockNow;
    nextTick = clockNow + 100000;
    const uint64_t deadline = nextTick;
    driverBlocks = false;
    presentFrame(job, false);
    assert(clockNow - before < 100 && nextTick == deadline);
    // Fast forward still runs multiple emulation frames per presentation; ffRefreshes is
    // the existing adaptive presentation interval, and release returns to one interval.
    ffRefreshes = 2;
    presentFrame(job, true);
    uint64_t gap = nextTick - clockNow;
    assert(gap > 30000 && gap < 34000);
    ffRefreshes = 1;
    presentFrame(job, true);
    gap = nextTick - clockNow;
    assert(gap > 15000 && gap < 18000);
    // A stall is not repaid with an unthrottled burst.
    clockNow += 1000000;
    presentFrame(job, true);
    assert(nextTick > clockNow && nextTick - clockNow < 18000);
    // Fast forward's picture work besides its frames (ffPictureMs): from the last picture
    // handed over to this one, before any wait, less the frames' own time.
    driverBlocks = false;
    presentFrame(job, true);
    clockNow += 9000; emuFramesMs = 4; ffPictureTimed = true;
    presentFrame(job, true);
    assert(ffPictureMs > 4.9 && ffPictureMs < 5.2 && !ffPictureTimed);
    // A picture with no fast forward frames run for it is not measured.
    clockNow += 30000;
    presentFrame(job, true);
    assert(ffPictureMs > 4.9 && ffPictureMs < 5.2);
    fast120Active = true;
    for (int i = 0; i < 64; ++i) { clockNow += 2000; presentFrame(job, true); }
    assert(!fast120RetryAt);
    gap = nextTick - clockNow;
    assert(gap > 7900 && gap < 8700);
    for (int i = 0; i < 120 && !fast120RetryAt; ++i) { clockNow += 12000; presentFrame(job, true); }
    assert(fast120RetryAt > clockNow);
    fast120Active = false;
    presentFrame(job, true);
    gap = nextTick - clockNow;
    assert(gap > 15500 && gap < 17500);
}
int main() {
    Run(false, true, true);
    Run(true, true, true);
    Run(false, true, false);
    Run(false, false, false);
}
'''.replace('PRESENT', present).replace('PICTURE_PERIOD', period)
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / 'pacing.cpp'
            exe = Path(folder) / 'pacing'
            cpp.write_text(harness)
            subprocess.run(['c++', '-std=c++17', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_extra_presents_keep_regular_deadlines_and_recover_from_overruns(self):
        source = (ROOT / 'frontend/main.cpp').read_text()
        period = source[source.index('    auto picturePeriod ='):source.index('    uint64_t lastExtraSource =')]
        draw = source[source.index('    auto presentFrame ='):source.index('    // One frame further ahead')]
        enable = source[source.index('        auto enableExtraFrames ='):source.index('        if (paused) enableExtraFrames(false);')]
        harness = r'''
#include "ds120_pacing.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string_view>
#include <vector>

struct WideImage { const uint32_t* pixels; uint64_t serial; int w, h; bool centerOnly = false; };
struct Scene { const char* name = "field"; bool wide = true; uint8_t besideBg = 0; };
struct DrawJob { Scene scene; WideImage wide; bool extraWide = false, wantShot = false; };
namespace melonDS {
    struct {
        bool ExtraFramesEnabled = false, ExtraBattleFramesEnabled = false;
        const uint32_t* FrontExtra = nullptr;
        uint64_t FrontExtraForSerial = 0, FrontSerial = 0;
        bool Owner = true;
    } Wide;
    bool WideGpuCurrent = false;
    void WideResetExtraFrames() {
        Wide.FrontExtra = nullptr;
        Wide.FrontExtraForSerial = 0;
    }
}
static uint64_t clockNow, presentDelay, extraAt;
static bool extraDrawn;
static uint64_t SDL_GetPerformanceCounter() { return ++clockNow; }
static uint32_t SDL_GetTicks() { return clockNow / 1000; }
static int SDL_GL_SetSwapInterval(int) { return 0; }
static void SleepPrecise(double seconds) { clockNow += (uint64_t)(seconds * 1000000); }
static double perfNow() { return clockNow / 1000.0; }
static void SDL_RenderPresent(void*) {
    if (extraDrawn) {
        extraAt = clockNow;
        clockNow += presentDelay;
    }
}

static void Run(int hz, bool battle = false) {
    clockNow = 1000000;
    bool syncToDisplay = false, swapPaced = false, pipelined = false, perfOn = false;
    int swapQuick = 0, swapSlow = 0, swapShort = 0;
    uint64_t perfFreq = 1000000, nextTick = clockNow + 16715, lastShownAt = 0, lastPresentRet = 0, lastRefresh = 0;
    int shownGaps = 0, shownGapsLong = 0, presented = 0, shownFps = 0, refreshSamples = 0;
    uint32_t fpsSince = 1000;
    double refreshPeriod = DS120Pacing::RefreshPeriod(hz), paceTime = 1.0 / 59.8261;
    int refreshesPerFrame = 2, ffRefreshes = 1;
    bool fast120Active = false;
    uint64_t fast120WindowStart = 0, fast120RetryAt = 0;
    unsigned fast120WindowPictures = 0;
    PICTURE_PERIOD
    std::vector<double> presentIntervals;
    void* renderer = nullptr;
    bool ffPictureTimed = false;
    double pictureWorkFrom = 0, emuFramesMs = 0, emuBeginMs = 0, ffPictureMs = 0;
    auto perfMark = [](int) {};
    uint64_t lastExtraSource = 0, extraBlockedUntil = 0;
    std::string_view lastExtraScene;
    int lastExtraWidth = 0, lastExtraHeight = 0;
    bool lastExtraCenterOnly = false;
    uint64_t extraComposeBudget = 2000, extraPresentBudget = 2000;
    unsigned fps120Base = 0, fps120Extra = 0, fps120Candidates = 0, fps120Late = 0, fps120Overruns = 0;
    const bool fps120Diag = true, fps120DisplayReady = DS120Pacing::DisplaySupports(hz);
    bool paused = false, fastRequested = false, UseGpu3D = false, UseDSGpu = false, merged = true;
    bool live = true;
    auto liveWideForExtra = [&]() { return live; };
    struct { bool open = false; } menu;
    struct { bool fps60 = true; int slowDivisor = 1; } cfg;
    Scene scene;
    if (battle) { scene.name = "battle"; scene.besideBg = 8; }
    const bool funcWatchOn = true;
    const struct { bool on = false; } pt;
    bool extraPrepared = true;
    const auto prepareBattleExtra = [&](const DrawJob&, WideImage&) { return extraPrepared; };
    const uint32_t regular = 0, additional = 1;
    const auto renderFrame = [&](DrawJob& job, bool isExtra = false) {
        extraDrawn = isExtra;
        assert(job.wide.pixels == (isExtra ? &additional : &regular));
        assert((job.wide.serial == 0) == (isExtra || battle));
        clockNow += 1200;
    };
    DRAW_LAMBDAS
    ENABLE_LAMBDA
    for (uint64_t tick = 0; tick < 40; ++tick) {
        paused = tick == 3;
        fastRequested = tick == 6;
        live = tick != 9;
        cfg.fps60 = tick != 12;
        menu.open = tick == 14;
        presentDelay = tick == 20 ? 11000 : 0;
        extraAt = 0;
        const auto deadline = nextTick;
        enableExtraFrames(!paused && !fastRequested);
        const bool usable = hz >= 119 && !paused && !fastRequested && live && cfg.fps60 && !menu.open;
        assert(melonDS::Wide.ExtraFramesEnabled == usable);
        assert(melonDS::Wide.ExtraBattleFramesEnabled == (usable && battle));
        melonDS::Wide.FrontSerial = tick + 1;
        extraPrepared = !battle || tick != 11;
        melonDS::Wide.FrontExtra = usable ? &additional : nullptr;
        melonDS::Wide.FrontExtraForSerial = tick == 16 ? tick : tick + 1;
        DrawJob job {scene, {&regular, battle ? 0 : tick + 1, tick < 37 ? 960 : 1200, 720}, usable};
        clockNow += tick == 18 ? 24000 : 4200;
        drawFrame(job);
        if (extraAt)
            assert(extraAt >= deadline - 8358 && extraAt < deadline - 7000);
        assert(job.wide.pixels == &regular && job.wide.serial == (battle ? 0 : tick + 1));
        const bool expectedExtra = hz >= 119 &&
            (tick == 1 || tick == 2 || tick == 5 || tick == 8 || (tick == 11 && !battle) ||
             tick == 17 || tick == 20 || tick == 36 || tick == 38 || tick == 39);
        assert((extraAt != 0) == expectedExtra);
        if (tick != 18 && (tick != 20 || hz < 119))
            assert(lastShownAt >= deadline && lastShownAt <= deadline + 3);
        assert(nextTick > lastShownAt && nextTick - lastShownAt > 12000);
    }
    assert(fps120Base == 40 && presented == 40 + fps120Extra);
    assert(fps120Overruns == (hz >= 119 ? 1 : 0));
}

int main() {
    Run(60);
    Run(119);
    Run(120);
    Run(120, true);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / 'extras.cpp'
            exe = Path(folder) / 'extras'
            cpp.write_text(harness.replace('DRAW_LAMBDAS', draw).replace('ENABLE_LAMBDA', enable).replace('PICTURE_PERIOD', period))
            subprocess.run(['c++', '-std=c++17', '-I', str(ROOT / 'frontend'), str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


class FastForwardPaceTests(unittest.TestCase):
    # (The pacer, taken from main.cpp and run against the costs the Air X measured for a
    # fast-forward picture, which change with the frames a picture holds: the picture stays two
    # refreshes apart when the speed set's frames do not fit them, and the frames a picture give
    # way instead, chosen by the intervals the pictures actually kept. Two frames a picture is
    # the count never chosen: both of its frames are their most expensive.)
    OLD = r'''
static void PaceOld()
{
    const int target = std::max(2, cfg.fastSpeed);
    const bool spaced = !ahead && !swapPaced;
    if (!spaced)
    {
        speed = ffFrameMs > 0 && !opt.headless ? std::clamp((int)(33.3 / ffFrameMs), 2, target) : target;
        ffRefreshes = 1;
    }
    else if (!opt.headless)
    {
        static int paceRefresh = 1, paceTarget = 0;
        static double paceAt = 0, paceSeen = 0, paceLast = 0;
        const double now = perfNow(); // (ms)
        if (target != paceTarget) { paceTarget = target; paceRefresh = 1; paceAt = now; paceFrames = 0; }
        else if (paceAt == 0) { paceAt = now; paceFrames = 0; }
        if (paceLast > 0 && now - paceLast > 150.0) { paceAt = now; paceFrames = 0; }
        paceLast = now;
        if (paceRefresh > 1 && ffShownMs > 0 && ffDrawnMs > 0)
        {
            const double hidden = ffHiddenMs > 0 ? std::min(ffHiddenMs, ffDrawnMs) : 2.0;
            const double other = pipelined ? 1.0 + ffMusicMs : std::max(3.0, ffPictureMs);
            const double paceMs = paceTime * 1000;
            auto fits = [&](int n, int r) {
                return (ffShownMs + ffDrawnMs + std::max(0, n - 2) * hidden + other) * 1.03
                    <= paceMs * r;
            };
            while (paceRefresh > 1 && !(halfRate3D && ((target * (paceRefresh - 1)) & 1))
                && fits(target * (paceRefresh - 1), paceRefresh - 1))
                paceRefresh--;
        }
        const double window = now - paceAt;
        if (window >= 500.0)
        {
            const double fps = paceFrames * 1000.0 / window;
            const double want = (1.0 / frameTime) * target;
            paceSeen = fps;
            if (fps < want * 0.92 && paceRefresh < 4) paceRefresh++;
            paceAt = now;
            paceFrames = 0;
        }
        speed = target * paceRefresh;
        ffRefreshes = paceRefresh;
        paceOn = true;
    }
    else
    {
        speed = target;
        ffRefreshes = 1;
    }
    if (halfRate3D && (speed & 1)) speed--;
}
'''
    MAIN = r'''
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "fast_forward_button.h"
static unsigned frame = 0;
static double Clock = 0; // (ms)
static double perfNow() { return Clock; }
static struct { int fastSpeed = 8, slowDivisor = 1; bool fps60 = true; } cfg;
static struct { bool headless = false, lockstep = false; } opt;
static bool paused = false, fastRequested = true, ahead = false, swapPaced = false, pipelined = true;
static double frameTime = 1.0 / 59.8261, paceTime = 1.0 / 59.8261;
static double ffShownMs = 0, ffDrawnMs = 0, ffHiddenMs = 0, ffMusicMs = 0, ffPictureMs = 0, ffFrameMs = 0;
static bool halfRate3D = false;
static int speed = 1, ffRefreshes = 1, emuSpeed = 1, paceFrames = 0;
static bool paceOn = false;
static FastForwardWindow paceWindow;

static void Pace();

// (The measured costs of a fast-forward picture of n frames, 540 lines, 8x, in ms: the shown
// frame, the one that draws the world, and each hidden one. Per frame they fall as the picture
// holds more (the fixed part is shared); at two frames both are their most, the widescreen world
// drawn and waited for inside them. Between the measured counts, linear; past six, the last
// slope, floored.)
struct Costs { double shown, drawn, hidden; };
static Costs At(const Costs& a, const Costs& b, double t)
{
    return { a.shown + (b.shown - a.shown) * t, a.drawn + (b.drawn - a.drawn) * t,
             a.hidden + (b.hidden - a.hidden) * t };
}
static Costs For(int n, const Costs& c2, const Costs& c4, const Costs& c6)
{
    if (n <= 2) return c2;
    if (n <= 4) return At(c2, c4, (n - 2) / 2.0);
    if (n <= 6) return At(c4, c6, (n - 4) / 2.0);
    const double t = (n - 6) / 2.0;
    return { std::max(std::min(c4.shown, 3.0), c6.shown + (c6.shown - c4.shown) * t),
             std::max(std::min(c4.drawn, 3.0), c6.drawn + (c6.drawn - c4.drawn) * t),
             std::max(std::min(c4.hidden, 3.0), c6.hidden + (c6.hidden - c4.hidden) * t) };
}
OLD
static void Pace()
{
    const bool paceWasOn = paceWindow.Next(perfNow());
    bool fast120Requested = false, fps120DisplayReady = false, syncToDisplay = false;
    int refreshesPerFrame = 2;
    uint64_t fast120RetryAt = 0;
    auto SDL_GetPerformanceCounter = []() { return 0; };
PACER
}

int main(int argc, char** argv)
{
    const int target = atoi(argv[1]);
    const char* scene = argv[2];
    bool old = false;
    double scale = 1.0, scaleAt = -1.0;
    for (int i = 3; i < argc; i++)
    {
        if (!strcmp(argv[i], "old")) old = true;
        else if (!strcmp(argv[i], "half")) halfRate3D = true;
        else if (argv[i][0] == 's')
        {
            char* end = nullptr;
            scale = strtod(argv[i] + 1, &end);
            scaleAt = end && *end == '@' ? strtod(end + 1, nullptr) : -1.0;
        }
        else return 2;
    }
    // (The battle points are the device's at n = 2, 4, 6. The other scenes keep their measured
    // n >= 4 parts and take the battle's two-frame shape, both frames their most.)
    Costs c2, c4, c6;
    if (!strcmp(scene, "light")) { c2 = { 9.8, 3.15, 2 }; c4 = { 4, 2, 2 }; c6 = { 4, 2, 2 }; }
    else if (!strcmp(scene, "light2")) { c2 = { 24.4, 15.75, 2 }; c4 = { 10, 10, 2 }; c6 = { 10, 10, 2 }; }
    else if (!strcmp(scene, "battle")) { c2 = { 31, 11.5, 6.5 }; c4 = { 12.7, 7.3, 6.5 }; c6 = { 9.5, 6.5, 6.0 }; }
    else if (!strcmp(scene, "battleB")) { c2 = { 7.3, 8.0, 5.1 }; c4 = { 3, 5.1, 5.1 }; c6 = { 3, 5.1, 5.1 }; }
    else if (!strcmp(scene, "heavy")) { c2 = { 48.8, 12.6, 8 }; c4 = { 20, 8, 8 }; c6 = { 20, 8, 8 }; }
    else return 2;
    cfg.fastSpeed = target;
    while (Clock < 8000.0)
    {
        (old ? PaceOld : Pace)();
        const int n = speed;
        printf("%.3f %d %d\n", Clock, ffRefreshes, n);
        const double sc = scaleAt >= 0 && Clock < scaleAt ? 1.0 : scale;
        const Costs c = For(n, c2, c4, c6);
        const double cost = (c.shown + c.drawn + std::max(0, n - 2) * c.hidden + 1.0) * sc;
        const double grid = paceTime * 1000.0 * ffRefreshes;
        Clock += std::max(cost, grid);
        if (old) paceFrames += n;
        else paceWindow.Ran(n);
        frame += n;
        auto ema = [](double& v, double x) { v = v > 0 ? v * 0.9 + 0.1 * x : x; };
        ema(ffShownMs, c.shown * sc);
        ema(ffDrawnMs, c.drawn * sc);
        ema(ffHiddenMs, c.hidden * sc);
    }
    return 0;
}
'''

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_the_picture_holds_two_refreshes_and_the_frames_give_way(self):
        source = (ROOT / 'frontend/main.cpp').read_text()
        start = source.index('            const int target = std::max(2, cfg.fastSpeed);')
        endmark = '            if (!fast120Requested && halfRate3D && (speed & 1)) speed--;\n'
        end = source.index(endmark, start) + len(endmark)
        pacer = source[start:end]
        self.assertIn('floorCount', pacer)
        self.assertIn('pacePicsLate', pacer)
        self.assertIn('ffDrawnMs', pacer)
        self.assertIn('pacePicMean', pacer)
        harness = '// (the pacer, as it is in frontend/main.cpp)\n' + self.MAIN.replace('PACER', pacer).replace('OLD', self.OLD)
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / 'pace.cpp'
            exe = Path(folder) / 'pace'
            cpp.write_text(harness)
            subprocess.run(['c++', '-std=c++17', '-I', str(ROOT / 'gba/frontend'),
                            str(cpp), '-o', str(exe)], check=True)

            def run(target, scene, old=False, half=False, scale=1.0, scale_at=-1.0):
                args = [str(exe), str(target), scene]
                if old: args.append('old')
                if half: args.append('half')
                if scale != 1.0:
                    args.append('s%g' % scale + ('@%g' % scale_at if scale_at >= 0 else ''))
                out = subprocess.run(args, capture_output=True, text=True, check=True)
                rows = [line.split() for line in out.stdout.strip().splitlines()]
                return [(float(at), int(r), int(n)) for at, r, n in rows]

            def tail(trace, after):
                return [n for at, r, n in trace if at >= after]

            scenes = ['light', 'light2', 'battle', 'battleB', 'heavy']
            table = {}
            for target in (2, 3, 4, 8):
                for scene in scenes:
                    new = run(target, scene, half=(scene == 'battle'))
                    table[(target, scene)] = new
                    # (Never past two refreshes, and never under four frames at two: that is the
                    # count whose two frames are both expensive, the world drawn and waited for
                    # inside them.)
                    self.assertLessEqual(max(r for _, r, _ in new), 2, (target, scene))
                    for _, r, n in new:
                        if r == 2:
                            self.assertGreaterEqual(n, 4, (target, scene))
                    # (The count holds still once the measure has settled: no flapping.)
                    settled = tail(new, 6000)
                    self.assertEqual(len(set(settled)), 1, (target, scene, settled))
            # (The battle at 8x, the game drawing its 3D every other frame: the device measured
            # 35 ms a picture at four frames and 42 at six, so four is where it stays, 30
            # pictures a second where the old rule ran 32 frames a picture and six.)
            self.assertEqual(table[(8, 'battle')][-1][2], 4)
            self.assertEqual(table[(8, 'battleB')][-1][2], 6)
            # (Too heavy for four frames in 33 ms: the floor holds, and the pictures are late.)
            self.assertEqual(table[(8, 'heavy')][-1][2], 4)
            # (The speed set's frames fit: unchanged.)
            self.assertEqual(table[(2, 'light')][-1][1:], (1, 2))
            self.assertEqual(table[(3, 'light')][-1][1:], (1, 3))
            self.assertEqual(table[(4, 'light')][-1][1:], (1, 4))
            self.assertEqual(table[(8, 'light')][-1][1:], (2, 14))
            self.assertEqual(table[(2, 'light2')][-1][1:], (2, 4))
            # (The 2x light case is exactly the old rule's: pictures every refresh.)
            self.assertEqual(table[(2, 'light')], run(2, 'light', old=True))
            self.assertEqual({(r, n) for at, r, n in run(2, 'light2', old=True) if at >= 1000},
                             {(2, 4)})
            self.assertEqual({(r, n) for at, r, n in table[(2, 'light2')] if at >= 1000},
                             {(2, 4)})
            # (The even-step rule: the game drawing its 3D every other frame keeps the frames a
            # picture even at 3x and 8x.)
            for target in (3, 8):
                for at, r, n in run(target, 'battle', half=True):
                    self.assertEqual(n % 2, 0)
            # (Every cost 25% lower: the pictures have room for two more frames, found by the
            # measurement, and six is where it settles: 31.7 ms of work in the 33.4 the two
            # refreshes give.)
            low = run(8, 'battle', half=True, scale=0.75)
            self.assertEqual(tail(low, 6000), [6] * len(tail(low, 6000)))
            # (The same change with the scene turning light at four seconds: four holds until
            # then, six after, and it does not fall back.)
            change = run(8, 'battle', half=True, scale=0.75, scale_at=4000.0)
            self.assertEqual({n for at, r, n in change if at < 4000.0 and r == 2}, {4})
            self.assertEqual(tail(change, 6000), [6] * len(tail(change, 6000)))
            # (Pictures a second: what the eye gets where the floor fits. The battle's 35 ms
            # pictures are 28 a second; the heavy scene cannot hold 30 and does not pretend to.)
            for target in (2, 3, 4, 8):
                for scene in ('light', 'light2', 'battle', 'battleB'):
                    trace = table[(target, scene)]
                    last = trace[-1][0]
                    shown = sum(1 for at, _, _ in trace if at >= last - 1000.0)
                    self.assertGreaterEqual(shown, 28, (target, scene, shown))
            # (The old rule, for the record: it left two refreshes in the scenes that did not fit
            # them, showing six pictures a second at 8x.)
            self.assertGreater(max(r for _, r, _ in run(8, 'battle', old=True)), 2)
