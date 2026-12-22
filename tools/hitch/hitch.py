#!/usr/bin/env python3
"""Finds frame drops in a play session and says what each one was.

    hitch.py play --build <ssrecomp> --funcs <IREO.txt>   back up the saves, play, then report (Mac)
    hitch.py report <session folder>                      the report again
    hitch.py selftest

It reads what the program already writes: --timing's line per frame and game.log's events.
"""
import argparse
import csv
import datetime
import os
import re
import statistics
import subprocess
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

SUPPORT = Path.home() / 'Library/Application Support/Pokemon DS Widescreen'
SESSIONS = Path.home() / 'Library/Logs/Fulldex Hitches'
PHASES = ('input', 'emulate', 'scene', 'compose', 'present', 'wait')
WARMUP = 120        # frames after the start that are loading, not play
EVENT = re.compile(r'^\[(auto-state|battle-retry|undo-turn)\] (?:writing|saved|kept) frame=(\d+)')
LAG = re.compile(r"^\[60fps\] vblank (\d+): .*3D frame took (\d+) display frames")


def read_rows(path):
    """Frames of play: menus (no DS frame run), loads (the frame number jumps) and the start left out."""
    rows, last, ran = [], None, 0
    with open(path, newline='') as f:
        for raw in csv.DictReader(f):
            try:
                r = {k: float(raw[k]) for k in ('total', 'wait_3d', 'wait_wide') + PHASES}
                r['frame'] = int(raw['frame'])
            except (TypeError, ValueError):
                continue  # the last line, cut short
            step = r['frame'] - last if last is not None else 0
            last = r['frame']
            if not 0 < step <= 16:
                continue
            ran += step
            r.update(step=step, ran=ran, other=r['total'] - sum(r[p] for p in PHASES))
            if ran > WARMUP:
                rows.append(r)
    return rows


def read_log(path):
    events, lag = defaultdict(set), []
    for line in open(path, errors='replace'):
        if m := EVENT.match(line):
            events[int(m[2])].add(m[1])
        elif m := LAG.match(line):
            lag.append((int(m[1]), int(m[2])))
    return events, lag


def analyse(rows, events):
    by_step = defaultdict(list)
    for r in rows:
        by_step[r['step']].append(r)
    # (A speed seen for under two seconds has no normal to compare with.)
    usual = {s: {k: statistics.median(r[k] for r in g) for k in PHASES + ('total', 'other')}
             for s, g in by_step.items() if len(g) >= 120}

    def cause(r, u):
        over = {k: r[k] - u[k] for k in PHASES + ('other',)}
        phase = max(over, key=over.get)
        ran = range(r['frame'] - r['step'] + 1, r['frame'] + 1)
        named = sorted({e for f in ran for e in events.get(f, ())})
        # A state is taken on the game's own thread, outside the timed phases or inside emulate.
        if named and max(over['other'], over['emulate']) > 2:
            return '+'.join(named) + ' snapshot'
        if phase == 'emulate':
            if any((f - 1) % 60 == 0 for f in ran):
                return 'rewind snapshot'
            if r['wait_3d'] > over[phase] / 2:
                return 'emulate: waiting for the 3D thread'
            if r['wait_wide'] > over[phase] / 2:
                return 'emulate: waiting for the widescreen drawing'
        return {'present': 'present: the screen or graphics driver', 'wait': 'wait: frame pacing or the Mac busy',
                'other': 'outside the timed phases'}.get(phase, phase)

    hitches = []
    for r in rows:
        u = usual.get(r['step'])
        if u and r['total'] > max(1.5 * u['total'], u['total'] + 8):
            hitches.append(dict(r, lost=r['total'] - u['total'], cause=cause(r, u)))

    slow, window, run = [], deque(maxlen=30), None
    for r in rows:
        u = usual.get(r['step'])
        if not u:
            window.clear()
            run = None
            continue
        window.append((r, r['total'] / u['total']))
        # (The median: one long frame is a hitch, not a slowdown.)
        if len(window) == 30 and statistics.median(x for _, x in window) > 1.2:
            if run is None:
                run = [x for x, _ in window]
                slow.append(run)
            else:
                run.append(r)
        else:
            run = None
    slowdowns = []
    for g in slow:
        over = {k: statistics.mean(r[k] - usual[r['step']][k] for r in g) for k in PHASES + ('other',)}
        ms = sum(r['total'] for r in g)
        slowdowns.append(dict(frame=g[0]['frame'], ms=ms, fps=1000 * sum(r['step'] for r in g) / ms, phase=max(over, key=over.get)))
    return hitches, slowdowns


def report(session):
    rows = read_rows(session / 'frames.csv')
    if not rows:
        return 'No frames of play recorded.'
    events, lag = read_log(session / 'game.log')
    hitches, slowdowns = analyse(rows, events)
    secs = sum(r['total'] for r in rows) / 1000
    out = [f'# Hitch report: {session.name}', '',
           f'{len(rows)} pictures over {secs / 60:.1f} min; {len(hitches)} hitches, {len(slowdowns)} slowdowns.', '',
           '| Cause | Times | Worst frame | Time lost | Frames |', '| --- | --: | --: | --: | --- |']
    groups = defaultdict(list)
    for h in hitches:
        groups[h['cause']].append(h)
    for name, g in sorted(groups.items(), key=lambda x: -sum(h['lost'] for h in x[1])):
        g.sort(key=lambda h: -h['lost'])
        out.append(f"| {name} | {len(g)} | {g[0]['total']:.1f} ms | {sum(h['lost'] for h in g):.0f} ms | "
                   f"{', '.join(str(h['frame']) for h in g[:5])} |")
    out += ['', '## Slowdowns (half a second or more)', '']
    out += [f"- frame {s['frame']}: {s['ms'] / 1000:.1f} s at {s['fps']:.0f} DS fps; the extra time is in **{s['phase']}**"
            for s in slowdowns] or ['None.']
    # The DS game itself late with its picture: slow on a real DS too, so no frame above is long.
    near = [(v, n) for v, n in lag if 3 <= n <= 12]
    out += ['', "## The game's own lag", '',
            f'{len(near)} 3D frames took 3 to 12 display frames, not 2 (longer ones are menus and loading).']
    if near:
        start = next(r['frame'] - r['ran'] for r in rows)
        # ponytail: right until a state is loaded mid-session, which moves the frame numbers
        out.append('Worst: ' + ', '.join(f'frame {start + v} ({n})' for v, n in sorted(near, key=lambda x: -x[1])[:5]) + '.')
    stacks = sorted(p.name for p in session.glob('slow-*.txt'))
    if stacks:
        out += ['', 'Stacks and busy programs taken during slowdowns: ' + ', '.join(stacks)]
    return '\n'.join(out)


def watch(proc, session):
    """While the game runs: a stack sample when it stays slow, at most one a minute."""
    seen, recent, last, tail, taken = defaultdict(list), deque(maxlen=30), None, '', -60.0
    path = session / 'frames.csv'
    while proc.poll() is None and not path.exists():
        time.sleep(0.2)
    if not path.exists():
        return
    with open(path) as f:
        while proc.poll() is None:
            time.sleep(0.5)
            tail += f.read()
            *lines, tail = tail.split('\n')
            for line in lines:
                try:
                    frame, total = line.split(',')[:2]
                    frame, total = int(frame), float(total)
                except ValueError:
                    continue
                step, last = frame - (last if last is not None else frame), frame
                if not 0 < step <= 16:
                    recent.clear()
                    continue
                times = seen[step]
                if len(times) < 3600:
                    times.append(total)
                recent.append((step, total))
            if len(recent) == 30 and time.monotonic() - taken > 60:
                ratio = [t / statistics.median(seen[s]) for s, t in recent if len(seen[s]) > 300]
                if len(ratio) > 20 and statistics.median(ratio) > 1.2:
                    taken = time.monotonic()
                    name = session / f'slow-{last}.txt'
                    subprocess.run(['sample', str(proc.pid), '2', '-file', str(name)], capture_output=True)
                    busy = subprocess.run(['ps', '-Aro', 'pcpu,comm'], capture_output=True, text=True).stdout
                    with open(name, 'a') as o:
                        o.write('\n\nBusiest programs:\n' + '\n'.join(busy.split('\n')[:9]) + '\n')


def play(args):
    if subprocess.run(['pgrep', '-x', 'pokemon-ds-wide|ssrecomp'], capture_output=True).returncode == 0:
        sys.exit('Fulldex is already running. Save and quit it first: two copies would write the same save.')
    rom = Path(args.rom)
    for p in (rom, Path(args.build), Path(args.funcs), SUPPORT / 'saves' / args.save):
        if not p.is_file():
            sys.exit(f'Not found: {p}')
    session = SESSIONS / datetime.datetime.now().strftime('%Y-%m-%d %H.%M.%S')
    backup = session / 'backup'
    backup.mkdir(parents=True)
    for name in ('saves', 'states', 'settings.cfg'):  # (-c: a clone, which takes no space)
        if (SUPPORT / name).exists():
            subprocess.run(['cp', '-cR', str(SUPPORT / name), str(backup)], check=True)
    (session / 'build.txt').write_text(f'{Path(args.build).resolve()}\n')
    print(f'Saves backed up in {backup}\nPlay as usual; quit the game for the report.', flush=True)
    cmd = [args.build, str(rom), '--save', str(SUPPORT / 'saves' / args.save), '--config', str(SUPPORT / 'settings.cfg'),
           '--cloud-dir', str(SUPPORT / 'settings'), '--states', str(SUPPORT / 'states'),
           '--cheats', str(SUPPORT / 'cheats'), '--rom-hack', '--jit', '--funcs', args.funcs,
           '--timing', str(session / 'frames.csv')]
    with open(session / 'game.log', 'w') as log:
        proc = subprocess.Popen(cmd, stderr=log, stdout=log, env=dict(os.environ, SSR_INTERP_LOG='1'))
        try:
            watch(proc, session)
        finally:
            code = proc.wait()
    if code:
        print(f'The game ended with code {code}: see {session / "game.log"}')
    finish(session)


def finish(session):
    text = report(session)
    (session / 'report.md').write_text(text + '\n')
    print(f'\n{text}\n\nSaved in {session / "report.md"}')


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        head = 'frame,total,input,emulate,scene,compose,present,wait,wait_3d,wait_wide,wide_lines,shot\n'
        rows = []
        for f in range(1000, 3000):
            emulate, present, other = 2, 12, 0
            if f == 1501: emulate = 30          # rewind: one after a multiple of 60
            if f == 1700: other = 40            # the auto state
            if f == 1810: present = 50
            if 2200 <= f < 2300: emulate = 20   # a slowdown
            rows.append(f'{f},{emulate + present + 2 + other},0,{emulate},0,2,{present},0,0,0,720,0\n')
        (d / 'frames.csv').write_text(head + ''.join(rows) + '3000,1')
        (d / 'game.log').write_text('[auto-state] writing frame=1700\n'
                                    "[60fps] vblank 900: no in-between frame: the game's 3D frame took 5 display frames, not 2\n")
        hitches, slow = analyse(read_rows(d / 'frames.csv'), read_log(d / 'game.log')[0])
        found = {h['frame']: h['cause'] for h in hitches}
        assert found[1501] == 'rewind snapshot', found
        assert found[1700] == 'auto-state snapshot', found
        assert found[1810].startswith('present'), found
        assert set(found) - set(range(2200, 2300)) == {1501, 1700, 1810}, found
        assert len(slow) == 1 and slow[0]['phase'] == 'emulate', slow
        assert 'frame 1900 (5)' in report(d), report(d)
    print('ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('play')
    p.add_argument('--build', required=True)
    p.add_argument('--funcs', required=True)
    p.add_argument('--rom', default=str(SUPPORT / 'roms/Boundless Black 2 v1.1.0.nds'))
    p.add_argument('--save', default='boundless-black2.sav')
    sub.add_parser('report').add_argument('session', type=Path)
    sub.add_parser('selftest')
    args = ap.parse_args()
    if args.cmd == 'play':
        play(args)
    elif args.cmd == 'report':
        finish(args.session)
    else:
        selftest()


if __name__ == '__main__':
    main()
