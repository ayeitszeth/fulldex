#!/bin/sh
# The app's start (install_mac.sh): the saves backed up, the hitch reporter beside the game, then the game.
HERE="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="$HOME/Library/Application Support/Pokemon DS Widescreen"
SESSION="$HOME/Library/Logs/Fulldex-Hitches/$(date +%Y-%m-%d_%H.%M.%S)"
if mkdir -p "$SESSION/backup"; then
    for f in saves states settings.cfg; do # (-c: a clone, which takes no space)
        [ -e "$SUPPORT/$f" ] && cp -cR "$SUPPORT/$f" "$SESSION/backup/"
    done
    # (SSR_TEST_ARGS is split at spaces: none in this path, unless the home folder has one.)
    case "$SESSION" in *" "*) ;; *) export SSR_TEST_ARGS="--timing $SESSION/live.csv" ;; esac
    export SSR_INTERP_LOG=1
    /usr/bin/python3 "$HERE/../Resources/hitch.py" attach "$SESSION" $$ </dev/null >"$SESSION/reporter.log" 2>&1 &
fi
exec "$HERE/pokemon-ds-wide" "$@"
