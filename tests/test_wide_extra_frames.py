from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'melonDS' / 'src'


class WideExtraFramesTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++') and sys.platform in ('darwin', 'linux'), 'C++ linker required')
    def test_geometry_steps_and_publication(self):
        harness = r'''
#include "GPU3D_Wide.cpp"
#include <cassert>
#include <limits>

using namespace melonDS;

std::unique_ptr<WideGpuBackend> melonDS::WideGpuCurrent;

static void Queue(u32 normal, u32 before)
{
    *WideAccess::BackFor(Wide.Width, Wide.Height, false) = normal;
    if (before)
    {
        WideAccess::Bufs[WideAccess::Next].Extra.assign(Wide.Width * Wide.Height, before);
        WideAccess::ExtraPendingLayout = WideAccess::CurrentExtraLayout();
        WideAccess::PendingExtra = true;
    }
}

int main()
{
    for (s32 previous : {-51, -42, -1, 0, 1, 32, 51})
    for (s32 current : {-57, -42, -1, 0, 1, 32, 57})
        assert(WideAccess::QuarterLerp(previous, current, 2) == (previous + current) / 2);
    assert(WideAccess::QuarterLerp(-9, -2, 1) == -7);
    assert(WideAccess::QuarterLerp(-9, -2, 2) == -5);
    assert(WideAccess::QuarterLerp(-9, -2, 3) == -3);
    assert(WideAccess::QuarterLerp(7, -6, 1) == 3);
    assert(WideAccess::QuarterLerp(7, -6, 3) == -2);
    const s32 lo = std::numeric_limits<s32>::min(), hi = std::numeric_limits<s32>::max();
    assert(WideAccess::QuarterLerp(lo, hi, 2) == 0);
    assert(WideAccess::QuarterLerp(lo, lo, 3) == lo);

    assert(!Wide.ExtraFramesEnabled);
    Wide.ExtraFramesEnabled = true;
    Wide.Width = Wide.Height = 2;
    Queue(2, 1);
    assert(!Wide.FrontExtra);
    WideAccess::Publish();
    assert(Wide.Front[0] == 2 && Wide.FrontExtra[0] == 1);
    assert(Wide.FrontW == 2 && Wide.FrontH == 2);
    assert(Wide.FrontExtraForSerial == Wide.FrontSerial);

    Queue(4, 3);
    assert(Wide.Front[0] == 2 && Wide.FrontExtra[0] == 1);
    WideAccess::Publish();
    assert(Wide.Front[0] == 4 && Wide.FrontExtra[0] == 3);
    assert(Wide.FrontExtraForSerial == Wide.FrontSerial);

    Queue(5, 0);
    WideAccess::Publish();
    assert(Wide.Front[0] == 5 && !Wide.FrontExtra && !Wide.FrontExtraForSerial);

    Queue(6, 5);
    Wide.Width = 3;
    WideAccess::Publish();
    assert(Wide.Front[0] == 6 && !Wide.FrontExtra && !Wide.FrontExtraForSerial);

    Queue(8, 7);
    WideAccess::Publish();
    assert(Wide.Front[0] == 8 && Wide.FrontExtra[0] == 7);
    Queue(10, 9);
    WideAccess::PendingPublish = true;
    WideAccess::ExtraPairVBlank = 12;
    WideAccess::ExtraMidpointDrawn = true;
    WideAccess::ExtraMidpointOnly = true;
    WideResetExtraFrames();
    assert(Wide.Front[0] == 8 && !Wide.FrontExtra && !Wide.FrontExtraForSerial);
    assert(WideAccess::PendingPublish && !WideAccess::PendingExtra);
    assert(!WideAccess::ExtraPairVBlank && !WideAccess::ExtraMidpointDrawn && !WideAccess::ExtraMidpointOnly);
    WideAccess::Publish();
    assert(Wide.Front[0] == 10 && !Wide.FrontExtra && !Wide.FrontExtraForSerial);
}
'''
        dead_strip = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'test.cpp'
            executable = Path(temp) / 'wide-extra-frames'
            source.write_text(harness)
            subprocess.run([
                'c++', '-std=c++17', '-O2', '-ffunction-sections', '-fdata-sections',
                '-I', str(SOURCE), '-I', str(SOURCE / 'teakra/include'),
                dead_strip, str(source), '-o', str(executable),
            ], check=True)
            subprocess.run([str(executable)], check=True)
