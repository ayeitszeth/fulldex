#include "gpucompose.h"
#include <cassert>
#include <cstdio>
int main() {
    std::vector<uint32_t> pixels(256 * 192);
    std::vector<uint8_t> flags(256 * 192, 2);
    uint32_t edge[384] = {};
    uint16_t blend[384]; std::fill(blend, blend + 384, 16);
    uint8_t flat[384] = {};
    ScreenImage top{pixels.data(), flags.data(), edge, blend, flat};
    Scene scene; scene.smartEdges = true; scene.items = {FullScreen(0)};
    for (int x = 0; x < 256; ++x) pixels[x] = (x % 16 < 4 ? 0x445566 : 0xCCDDEE);
    assert(MergedEdgeContinuation(scene, top, 0, 0).pattern);
    assert(MergedEdgeContinuation(scene, top, 0, 1).pattern);
    // A non-repeating window border and its advance arrow are not tiles.
    std::fill(pixels.begin(), pixels.end(), 0xEEEEEE);
    for (int x : {0, 3, 252, 255}) pixels[x] = 0x334455;
    pixels[246] = pixels[247] = 0x222222;
    assert(!MergedEdgeContinuation(scene, top, 0, 0).pattern);
    assert(!MergedEdgeContinuation(scene, top, 0, 1).pattern);
    // Flat fades and fills still extend, and a 3D edge remains transparent.
    flat[0] = 1;
    auto fill = MergedEdgeContinuation(scene, top, 0, 0);
    assert(!fill.none() && !fill.pattern && fill.evb == 0);
    flags[0] = flags[1] = 0x40; // (one 3D column alone is stepped over: Fly's sky band)
    assert(MergedEdgeContinuation(scene, top, 0, 0).none());
    // The flat strokes of the same closed window must not stick out either.
    std::fill(flags.begin(), flags.end(), 2);
    std::fill(flat, flat + 384, 1);
    flat[5 * 2] = 0;
    pixels[5 * 256] = 0x123456;
    MergedPrepareEdgeWindows(scene, &top);
    assert(MergedEdgeContinuation(scene, top, 0, 0).none());
    assert(MergedEdgeContinuation(scene, top, 5, 0).none());
    // Recomputing for the next frame must clear the mask: a full fade still fills.
    std::fill(flat, flat + 384, 1);
    MergedPrepareEdgeWindows(scene, &top);
    assert(!MergedEdgeContinuation(scene, top, 0, 0).none());
    // A fine pattern (the same 8 pixels twice) goes on though the next tile in has letters on it
    // (Black 2's SUMMER band at the right edge).
    std::fill(pixels.begin(), pixels.end(), 0xEEEEEE);
    std::fill(flags.begin(), flags.end(), 2);
    std::fill(flat, flat + 384, 0);
    for (int y = 40; y < 44; ++y)
        for (int x = 0; x < 256; ++x) pixels[y * 256 + x] = ((x + y) & 1) ? 0x202020 : 0x000000;
    for (int x = 226; x < 234; ++x) pixels[40 * 256 + x] = 0x66CCEE;
    MergedPrepareEdgeWindows(scene, &top);
    assert(MergedEdgeContinuation(scene, top, 40, 1).pattern);
    assert(MergedEdgeContinuation(scene, top, 40, 1).row == 40);
    // A sprite over the band's edge tile (the badge beside a place's name): the row goes on as
    // the band's row two away does.
    for (int x = 2; x < 12; ++x) { flags[40 * 256 + x] = 0x10; pixels[40 * 256 + x] = 0x118899; }
    const EdgeContinuation lent = MergedEdgeContinuation(scene, top, 40, 0);
    assert(lent.pattern && lent.row == 42);
    // HeartGold's falling leaves (Scene::weatherRepeat): a leaf of background 2 at the screen's edge
    // is no longer drawn out into a streak to the view's edge; beside the screen the leaves are
    // the screen's own, one screen width over, and the world and the sprites there are not.
    {
        std::fill(pixels.begin(), pixels.end(), 0x000000);
        std::fill(flags.begin(), flags.end(), 0x40); // the world (3D)
        std::fill(flat, flat + 384, 0);
        Scene leaves; leaves.items = {FullScreen(0)};
        flags[60 * 256 + 0] = flags[60 * 256 + 1] = 0x04;
        pixels[60 * 256 + 0] = pixels[60 * 256 + 1] = 0xE07030;
        assert(!MergedEdgeContinuation(leaves, top, 60, 0).none()); // (without weatherRepeat: the streak)
        leaves.weatherRepeat = LAYER_BG2 | LAYER_BG3;
        assert(MergedEdgeContinuation(leaves, top, 60, 0).none());
        assert(MergedWeatherRow(leaves, top, 60));
        uint32_t rgb = 0;
        assert(MergedWeatherPixel(top, -256, 60, rgb, leaves.WeatherClasses()) && rgb == 0xE07030);
        assert(MergedWeatherPixel(top, 257, 60, rgb, leaves.WeatherClasses()) && rgb == 0xE07030);
        assert(!MergedWeatherPixel(top, -245, 60, rgb, leaves.WeatherClasses()));
        flags[61 * 256 + 5] = 0x10; // a sprite: repeated only with weatherObj
        assert(!MergedWeatherPixel(top, 261, 61, rgb, leaves.WeatherClasses()));
        leaves.weatherObj = true;
        assert(MergedWeatherPixel(top, 261, 61, rgb, leaves.WeatherClasses()));
    }
    {
        // GPU3D alpha zero exposes the palette backdrop (raw flag 0x20),
        // while an opaque 3D sample records flag 0x40 plus alpha 0x1F.
        constexpr int height = 192, width = 342, row = 32, wing = 330;
        constexpr uint32_t world = 0xFF239963;
        std::fill(pixels.begin(), pixels.end(), world);
        std::fill(flags.begin(), flags.end(), 0x5F);
        auto edgeAt = [&](int y, uint8_t flag, uint32_t rgb) {
            pixels[y * 256 + 255] = rgb;
            flags[y * 256 + 255] = flag;
        };
        Scene field;
        field.items = { FullScreen(0) };
        field.wide = true;
        const ScreenImage screens[2] = { top, top };
        std::vector<uint32_t> worldPixels(width * height, world), composed;
        WideImage wide { worldPixels.data(), width, height };
        auto wingAt = [&](int y) {
            MergedCompose(field, screens, width, height, composed, false, &wide);
            return composed[y * width + wing];
        };

        edgeAt(row, 0x20, 0xFF000000);
        assert(wingAt(row) == 0xFF000000);
        field.suppressIsolatedRightBackdrop = true;
        field.keepWideOverBackdrop = true; // the isolated right-edge fallback also works without gap metadata
        assert(wingAt(row) == world);
        edgeAt(row + 1, 0x20, 0xFF08080C);
        assert(wingAt(row) == world && wingAt(row + 1) == world);
        edgeAt(row + 2, 0x20, 0xFF000000);
        assert(wingAt(row + 1) == 0xFF08080C);
        edgeAt(row + 1, 0x5F, world);
        edgeAt(row + 2, 0x5F, world);
        edgeAt(row, 0x04, 0xFF000000); // a real BG2 overlay, even on an isolated row
        assert(wingAt(row) == 0xFF000000);
        edgeAt(row, 0x00, 0xFF000000); // class resemblance alone lacks the producer's backdrop flag
        assert(wingAt(row) == 0xFF000000);
        edgeAt(row, 0x20, 0xFF406040); // a visible backdrop colour
        assert(wingAt(row) == 0xFF406040);
        edgeAt(row, 0x20, 0xFF000000);
        flags[row * 256] = 0x20;
        pixels[row * 256] = 0xFF000000;
        assert(MergedEdgeContinuation(field, top, row, 0).rgb == 0 &&
               !MergedEdgeContinuation(field, top, row, 0).none());

        std::fill_n(pixels.data() + row * 256, 256, 0xFF000000);
        std::fill_n(flags.data() + row * 256, 256, 0x20);
        assert(wingAt(row) == 0xFF000000); // a full black wipe row
        wide.fadeMode = 2;
        wide.fade = 16;
        assert(wingAt(row + 1) == 0xFF000000); // the wide 3D fade itself
    }
    for (int side : { 0, 1 })
    {
        // The guard works on the producer's sampled gap, including the one-column inset
        // chosen by MergedEdgeColumn. Its coverage comes from actual wide alpha.
        constexpr int height = 192, width = 342, y = 75;
        const int covered = side ? 310 : width - 1 - 310;
        const int uncovered = side ? 334 : width - 1 - 334;
        const int edgeX = side ? 255 : 0, insetX = side ? 247 : 1;
        const int uncoveredStart = side ? 325 : 0;
        constexpr uint32_t world = 0xFF239963, backdrop = 0xFF061826;
        std::fill(pixels.begin(), pixels.end(), world);
        std::fill(flags.begin(), flags.end(), 0x5F);
        std::fill(edge, edge + 384, 0);
        std::fill(blend, blend + 384, 16);
        std::fill(flat, flat + 384, 0);
        Scene field;
        field.items = { FullScreen(0) };
        field.wide = true;
        field.keepWideOverBackdrop = true;
        const ScreenImage screens[2] = { top, top };
        std::vector<uint32_t> worldPixels(width * height, world), cpu, sdl(width * height);
        WideImage wide { worldPixels.data(), width, height };
        wide.transparentRear = true;
        SDL_Surface* surface = SDL_CreateRGBSurfaceWithFormat(0, width, height, 32, SDL_PIXELFORMAT_ARGB8888);
        assert(surface);
        SDL_Renderer* renderer = SDL_CreateSoftwareRenderer(surface);
        assert(renderer);
        GpuCompositor compositor(renderer);
        auto compareWing = [&](uint32_t near, uint32_t far) {
            for (bool smooth : { false, true })
            {
                MergedCompose(field, screens, width, height, cpu, smooth, &wide);
                compositor.Draw(field, screens, width, height, smooth, &wide);
                assert(SDL_RenderReadPixels(renderer, nullptr, SDL_PIXELFORMAT_ARGB8888, sdl.data(), width * 4) == 0);
                for (const auto* image : { &cpu, &sdl })
                {
                    assert((*image)[y * width + covered] == near);
                    assert((*image)[y * width + uncovered] == far);
                }
            }
        };
        for (int row = y - 1; row <= y + 1; ++row)
        {
            pixels[row * 256 + edgeX] = backdrop;
            flags[row * 256 + edgeX] = 0x20;
            flat[row * 2 + side] = melonDS::SsrEdge3DGap;
        }
        compareWing(world, world);
        for (int row = 0; row < height; ++row)
            std::fill_n(worldPixels.data() + row * width + uncoveredStart, width - 325, 0);
        compareWing(world, backdrop); // the display's synthetic hole fill is outside the coverage proof
        for (int row = 0; row < height; ++row)
            std::fill_n(worldPixels.data() + row * width + uncoveredStart, width - 325, 0x7F239963);
        compareWing(world, backdrop); // partial alpha leaves the original backdrop
        wide.transparentRear = false;
        compareWing(backdrop, backdrop);
        wide.transparentRear = true;
        flat[y * 2 + side] = 0; // window exclusions, forced blank and unproven slots set no proof
        compareWing(backdrop, backdrop);
        flat[y * 2 + side] = melonDS::SsrEdge3DGap;
        blend[y * 2 + side] = 0x0808; // a blended edge cannot be a bare backdrop
        compareWing(backdrop, backdrop);
        blend[y * 2 + side] = 16;
        flags[y * 256 + edgeX] = 0x04; // real BG2 contradicts the producer bit
        compareWing(backdrop, backdrop);
        flags[y * 256 + edgeX] = 0x00; // backdrop-like classification, invalid raw flag
        compareWing(backdrop, backdrop);
        for (int row = y - 1; row <= y + 1; ++row)
        {
            flags[row * 256 + edgeX] = 0x5F;
            pixels[row * 256 + edgeX] = world;
            std::fill_n(pixels.data() + row * 256 + insetX, 8, backdrop);
            std::fill_n(flags.data() + row * 256 + insetX, 8, 0x20);
        }
        compareWing(world, backdrop); // selected x1/x254 has the same provenance
        wide.fadeMode = 1;
        wide.fade = 1;
        compareWing(backdrop, backdrop);
        wide.fadeMode = 0;
        std::fill_n(flags.data() + y * 256, 256, 0x20);
        std::fill_n(pixels.data() + y * 256, 256, 0xFF000000);
        compareWing(0xFF000000, 0xFF000000);
        SDL_DestroyRenderer(renderer);
        SDL_FreeSurface(surface);
    }
    {
        constexpr int width = 343, height = 193, row = 74;
        constexpr uint32_t world = 0xFFE7EFE7, banner = 0xFF181818;
        std::fill(pixels.begin(), pixels.end(), world);
        std::fill(flags.begin(), flags.end(), 0x5F);
        for (int y = 60; y < 80; ++y)
        {
            std::fill_n(pixels.data() + y * 256, 256, banner);
            std::fill_n(flags.data() + y * 256, 256, LAYER_BG1);
        }
        Scene battle;
        battle.items = { FullScreen(0) };
        battle.wide = true;
        const ScreenImage screens[2] = {{ pixels.data(), flags.data() }, {}};
        const std::vector<uint32_t> worldPixels(width * height, world);
        const WideImage wide { worldPixels.data(), width, height };
        std::vector<uint32_t> output;
        auto checkRow = [&] {
            const auto first = output.begin() + row * width;
            assert(std::all_of(first, first + width, [](uint32_t pixel) { return pixel == banner; }));
        };
        MergedCompose(battle, screens, width, height, output, false, &wide);
        checkRow();

        SDL_Surface* surface = SDL_CreateRGBSurfaceWithFormat(0, width, height, 32, SDL_PIXELFORMAT_ARGB8888);
        assert(surface);
        SDL_Renderer* renderer = SDL_CreateSoftwareRenderer(surface);
        assert(renderer);
        GpuCompositor compositor(renderer);
        compositor.Draw(battle, screens, width, height, false, &wide);
        assert(SDL_RenderReadPixels(renderer, nullptr, SDL_PIXELFORMAT_ARGB8888, output.data(), width * 4) == 0);
        checkRow();
        SDL_DestroyRenderer(renderer);
        SDL_FreeSurface(surface);
    }
    puts("Wide edges: tiled banners preserved; frame borders/arrows not repeated; falling leaves repeated, not streaked");
}
