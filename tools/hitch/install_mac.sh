#!/usr/bin/env bash
# Builds this checkout and puts it, with the hitch reporter, in the installed Mac app, so that its Dock
# icon opens it. The official app is kept beside it. No ROM needed: DS games other than HeartGold and
# SoulSilver (their tables come from a ROM), no GBA games. The app's other files (3DS, SDL) stay.
#
#   tools/hitch/install_mac.sh [app]
set -euo pipefail
cd "$(dirname "$0")/../.."
APP="${1:-$HOME/Applications/Pokemon Fulldex.app}"
OFFICIAL="${APP%.app} (official).app"
OUT=build-hitch
[ -d "$APP" ] || { echo "No app at $APP" >&2; exit 1; }

mkdir -p "$OUT/gen" "$OUT/bw2"
if [ ! -f "$OUT/gen/sources.cmake" ]; then
    python3 -c "import sys, pathlib; sys.path.insert(0, 'tests'); import native_smoke; native_smoke.fixture(pathlib.Path('$OUT/gen'))"
fi
if [ ! -f "$OUT/IREO.txt" ]; then # (as tools/mac/build_all.sh)
    git init -q "$OUT/bw2"
    git -C "$OUT/bw2" sparse-checkout set --no-cone '/config/b2_us/arm9/symbols.txt' '/config/b2_us/arm9/*/symbols.txt' '/config/b2_us/arm9/overlays/*/symbols.txt'
    git -C "$OUT/bw2" fetch -q --depth 1 --filter=blob:none https://github.com/fuddlesworth/pokebw2.git 753b3fd97683fc619bb98b52e7276afac3d5e32f
    git -C "$OUT/bw2" checkout -q --force FETCH_HEAD
    python3 tools/bw2/funcmap.py "$OUT/bw2/config/b2_us/arm9" - "$OUT/IREO.txt"
fi
# (Line tables, so that a stack sample names the functions.)
cmake -S . -B "$OUT/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DSSR_JIT=ON -DSSR_PC_ALL_GAMES=ON -DSSR_PNG=OFF \
    -DSSR_GPU3D=OFF -DSSR_PORTABLE_X86=ON -DSSR_GENERATED_DIR="$PWD/$OUT/gen" \
    -DCMAKE_CXX_FLAGS=-gline-tables-only -DCMAKE_C_FLAGS=-gline-tables-only >"$OUT/cmake.log"
ninja -C "$OUT/build" ssrecomp

if pgrep -x pokemon-ds-wide >/dev/null; then echo "Built. Quit Fulldex, then run this again to install it." >&2; exit 1; fi
[ -d "$OFFICIAL" ] || cp -cR "$APP" "$OFFICIAL"
# (Changed in place: the Dock follows an app that is moved.)
C="$APP/Contents"
rm -f "$C/MacOS/pokemon-ds-wide"
cp "$OUT/build/ssrecomp" "$C/MacOS/pokemon-ds-wide"
cp tools/hitch/launch.sh "$C/MacOS/fulldex-hitch"
chmod +x "$C/MacOS/fulldex-hitch"
cp tools/hitch/hitch.py "$C/Resources/hitch.py"
cp "$OUT/IREO.txt" "$C/Resources/data/funcs/IREO.txt"
plutil -replace CFBundleExecutable -string fulldex-hitch "$C/Info.plist"
plutil -replace LSRequiresNativeExecution -bool YES "$C/Info.plist" # (a script starts it: never under Rosetta)
codesign --force --deep --sign - "$APP" 2>/dev/null
codesign --verify --deep --strict "$APP"
echo "Installed $(git log -1 --format='%h %s') in $APP"
