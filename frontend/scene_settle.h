// frontend/scene_settle.h -- how the layout chosen for a frame becomes the one on screen, and the screens drawn on
// below their last line, as main.cpp does it after pickSceneBw2, for a program with no melonDS (eidos's native Black
// and White, host/fdx_view.cpp). Kept in step with main.cpp by hand: the blocks after its pickSceneBw2 call
// ("An application's own layout stays while it fades out", "A new layout has to be asked for a few frames in a
// row", "Screens drawn on below their last line").
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iterator>
#include <string>
#include <vector>

#include "merged.h"
#include "belowscreen.h"
#include "platinum.h"

// A screen of one colour: nothing to look at (main.cpp's AutoFocus::Blank).
inline bool ScreenBlank(const uint32_t* fb)
{
    if (!fb) return true;
    const uint32_t c = fb[0] & 0xFFFFFF;
    for (int i = 1; i < 256 * 192; i++)
        if ((fb[i] & 0xFFFFFF) != c) return false;
    return true;
}

// An application's own layout stays while it fades out: the game is still ending it (and its picture is still what is
// on the screens) when only a general layout would be chosen, until the overworld runs again or a moment has passed.
// fieldRan: the overworld's function ran (Platinum's in the last 2 frames; Black 2's or Black and White's in the last
// 16, as it runs unevenly while it starts again).
inline void SceneAppHold(Scene& picked, uint32_t frame, bool fieldNow, bool appBottomNow, bool ptOn, bool fieldRan)
{
    static Scene lastApp;
    static uint32_t lastAppFrame = 0;
    static const char* const appScenes[] = { "bag", "summary", "phone", "pc-box", "map", "pokedex",
        "pokedex-cover", "pokedex-list", "pokedex-page", "mart", "naming" };
    const bool isApp = std::any_of(std::begin(appScenes), std::end(appScenes),
        [&](const char* n) { return !strcmp(picked.name, n); }) || (ptOn && PtFuncs::AppScene(picked.name));
    const bool generic = !strcmp(picked.name, "top") || !strcmp(picked.name, "bottom") || !strcmp(picked.name, "spread");
    if (isApp)
    {
        lastApp = picked;
        lastAppFrame = frame;
    }
    else if (generic && lastAppFrame && frame - lastAppFrame < 90 && !fieldNow && !appBottomNow && !fieldRan)
        picked = lastApp;
    else if (!generic)
        lastAppFrame = 0;
}

inline bool SceneSaveDuringWrite(const Scene& picked, bool writing)
{
    return writing && !strcmp(picked.name, "save");
}

// A new layout has to be asked for a few frames in a row before it replaces the one on screen, so that the frames of
// a transition in which the game is between two states do not flash a third layout. The battle panel stays longer:
// the game stops polling it while its buttons animate between menus. writing: the game is writing its save (the
// layout on screen stays). bothBlank: both screens are one colour (between menus the new layout can take over at once;
// main.cpp also keeps this from battles by their overlays, here by the layouts' names).
inline void SceneSettle(Scene& scene, const Scene& picked, bool writing, bool fieldNow, bool bothBlank, bool ptOn)
{
    auto menuScene = [&](const char* n) {
        static const char* const names[] = { "start-menu", "bottom", "bag", "summary", "phone", "pc-box", "map",
            "pokedex", "pokedex-cover", "pokedex-list", "pokedex-page", "mart", "naming" };
        return std::any_of(std::begin(names), std::end(names), [&](const char* m) { return !strcmp(n, m); }) ||
            (ptOn && PtFuncs::AppScene(n));
    };
    static std::string shownName, pendingName;
    static int pending = 0;
    const bool battle = !strncmp(picked.name, "battle", 6) || !shownName.compare(0, 6, "battle");
    const bool saveDuringWrite = SceneSaveDuringWrite(picked, writing);
    if (writing && !shownName.empty() && !saveDuringWrite)
        pending = 0;
    else if (shownName.empty() || shownName == picked.name ||
             saveDuringWrite ||
             (!strcmp(picked.name, "start-menu") && menuScene(shownName.c_str())) ||
             (!strcmp(picked.name, "pokedex-cover") && !shownName.compare(0, 7, "pokedex")) ||
             (bothBlank && !battle && (menuScene(picked.name) || menuScene(shownName.c_str()))))
    {
        scene = picked;
        shownName = picked.name;
        pending = 0;
    }
    else
    {
        if (pendingName != picked.name) pending = 0;
        pendingName = picked.name;
        const int need = shownName == "bottom" && fieldNow ? 1 :
            shownName == "battle-yesno" && pendingName == "battle" ? 2 :
            shownName == "battle-menu" && (pendingName == "top" || pendingName == "battle") ? 40 :
            (shownName == "starter" || shownName == "intro") && pendingName == "top" ? 16 : 4;
        if (++pending >= need)
        {
            scene = picked;
            shownName = picked.name;
            pending = 0;
        }
        else if (pendingName.compare(0, 6, "battle") != 0)
        {
            // Held while the next layout (not another of the battle's) waits its turn: without its holes and the
            // pieces drawn elsewhere, which belong to the screen they were made for.
            for (Element& el : scene.items) el.holeCount = 0;
            scene.items.erase(std::remove_if(scene.items.begin(), scene.items.end(),
                [](const Element& el) { return el.wideOnly; }), scene.items.end());
        }
    }
}

// Screens drawn on below their last line (Scene::extraRows), or again without some of their layers
// (Scene::redrawSkip): copies with the rows added, two of each in turn (the pipeline shows one while the next is
// made). source(s): what the 2D engine of screen s draws from (belowscreen.h).
inline void SceneRedrawScreens(Scene& scene, ScreenImage* screens, uint32_t frame,
    const std::function<BelowScreenSource(int)>& source)
{
    for (int s = 0; s < 2; s++)
    {
        const int extra = std::max(scene.extraRows[s], 0), skip = scene.redrawSkip[s];
        if ((extra <= 0 && skip < 0) || !screens[s].pixels) continue;
        static std::vector<uint32_t> tallPx[2][2];
        static std::vector<uint8_t> tallFlags[2][2];
        std::vector<uint32_t>& px = tallPx[s][frame & 1];
        std::vector<uint8_t>& fl = tallFlags[s][frame & 1];
        px.assign((size_t)256 * (192 + extra), 0);
        fl.assign((size_t)256 * (192 + extra), 0);
        memcpy(px.data(), screens[s].pixels, 256 * 192 * 4);
        if (screens[s].flags) memcpy(fl.data(), screens[s].flags, 256 * 192);
        const BelowScreenSource src = source(s);
        if (skip >= 0)
        {
            // Drawn again without the layers left out (and the list's scroll undone); the sprites kept as they were
            // (moved with the scroll).
            int unscroll = 0;
            if (scene.redrawUnscroll[s] >= 0 && src.scroll)
            {
                unscroll = src.scroll(0, scene.redrawUnscroll[s] & 3, 1) & 511;
                if (unscroll >= 256) unscroll -= 512;
            }
            std::vector<uint32_t> again((size_t)256 * (192 + extra));
            std::vector<uint8_t> againFlags((size_t)256 * (192 + extra));
            if (RenderScreenRows(src, 0, 192 + extra, again.data(), againFlags.data(), skip, unscroll))
            {
                const size_t n = again.size();
                // The sprites seen at each place of the unscrolled list.
                static std::vector<uint32_t> spriteSeen[2];
                static std::vector<uint8_t> spriteSeenFlags[2];
                if (spriteSeen[s].size() != n)
                {
                    spriteSeen[s].assign(n, 0);
                    spriteSeenFlags[s].assign(n, 0);
                }
                for (size_t i = 0; i < n; i++)
                {
                    const long from = (long)i - (long)unscroll * 256;
                    if (from >= 0 && from < 256 * 192)
                    {
                        const bool sprite = LayerClass(fl[from]) == LAYER_OBJ;
                        spriteSeenFlags[s][i] = sprite ? fl[from] : 0;
                        spriteSeen[s][i] = px[from];
                        if (!sprite) continue;
                        again[i] = px[from];
                        againFlags[i] = fl[from];
                    }
                    else if (spriteSeenFlags[s][i])
                    {
                        again[i] = spriteSeen[s][i];
                        againFlags[i] = spriteSeenFlags[s][i];
                    }
                }
                px = again;
                fl = againFlags;
            }
        }
        else if (!RenderScreenRows(src, 192, extra, px.data() + 256 * 192, fl.data() + 256 * 192))
            for (int r = 0; r < extra; r++) // (the last line, repeated)
                memcpy(px.data() + 256 * (192 + r), screens[s].pixels + 256 * 191, 256 * 4);
        screens[s].pixels = px.data();
        screens[s].flags = fl.data();
        screens[s].edge = nullptr;
        screens[s].edgeBlend = nullptr;
        screens[s].edgeFlat = nullptr;
        screens[s].edgeUnder = nullptr;
    }
}
