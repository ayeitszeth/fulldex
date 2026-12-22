#!/usr/bin/env python3
"""Finds frame drops in a play session and says what each one was.

    hitch.py attach <session folder> <pid>   follow a running game, then report (Mac)
    hitch.py report <session folder>         the report again
    hitch.py selftest

It reads what the program already writes: --timing's line per frame and game.log's events.
tools/hitch/install_mac.sh builds the app with attach started at each launch.
"""
import argparse
import csv
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

SUPPORT = Path.home() / 'Library/Application Support/Pokemon DS Widescreen'
KEEP_BACKUPS = 10
PHASES = ('input', 'emulate', 'scene', 'compose', 'present', 'wait')
WARMUP = 120
EVENT = re.compile(r'^\[(auto-state|battle-retry|undo-turn)\] (?:writing|saved|kept) frame=(\d+)')
FAST = re.compile(r'^\[ff\] frame=(\d+) (\d+) refreshes a picture')
HALVED = 'fast forward holding pictures for two pacing intervals'
LAG = re.compile(r"^\[60fps\] vblank (\d+): .*3D frame took (\d+) display frames")


def read_rows(path):
    """Frames of play: menus (no DS frame run), loads (the frame number jumps) and the start left out."""
    rows, last, ran = [], None, 0
    with open(path, newline='') as f:
        for raw in csv.DictReader(f):
            try:
                r = {k: float(raw[k]) for k in ('total', 'wait_3d', 'wait_wide') + PHASES}
                r['frame'] = int(raw['frame'])
                if 'ff_target_ms' in raw:
                    r['ff_target_ms'] = float(raw['ff_target_ms'])
            except (TypeError, ValueError):
                continue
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
    events, lag, fast = defaultdict(set), [], []
    for line in open(path, errors='replace'):
        if m := EVENT.match(line):
            events[int(m[2])].add(m[1])
        elif m := LAG.match(line):
            lag.append((int(m[1]), int(m[2])))
        elif m := FAST.match(line):
            fast.append((int(m[1]), int(m[2])))
    return events, lag, fast


def mark_halved(rows, fast):
    """The pictures fast forward held for two refreshes on purpose: it said so last, and they took just that."""
    normal = [r['total'] for r in rows if 'ff_target_ms' not in r and r['step'] == 1]
    legacy_target = 2 * statistics.median(normal) if normal and fast else 0.0
    changes, refreshes = deque(fast), 1
    for r in rows:
        before = refreshes
        while changes and changes[0][0] < r['frame']:
            refreshes = changes.popleft()[1]
        target = r.get('ff_target_ms', legacy_target if 2 in (before, refreshes) else 0.0)
        r['halved'] = target > 0 and abs(r['total'] - target) < 1


def analyse(rows, events, fast=()):
    mark_halved(rows, fast)
    by_step = defaultdict(list)
    for r in rows:
        by_step[r['step']].append(r)
    usual = {s: {k: statistics.median(r[k] for r in g) for k in PHASES + ('total', 'other')}
             for s, g in by_step.items() if len(g) >= 120}

    def cause(r, u):
        if r['halved']:
            return HALVED
        over = {k: r[k] - u[k] for k in PHASES + ('other',)}
        phase = max(over, key=over.get)
        ran = range(r['frame'] - r['step'] + 1, r['frame'] + 1)
        named = sorted({e for f in ran for e in events.get(f, ())})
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
        if not u:
            continue
        threshold = 1.5 * u['total']
        if not r['halved']:
            threshold = max(threshold, u['total'] + 8)
        if r['total'] > threshold:
            hitches.append(dict(r, lost=r['total'] - u['total'], cause=cause(r, u)))

    slow, window, run = [], deque(maxlen=30), None
    for r in rows:
        u = usual.get(r['step'])
        if not u:
            window.clear()
            run = None
            continue
        window.append((r, r['total'] / u['total']))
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
        halved = sum(r['halved'] for r in g) > len(g) / 2
        slowdowns.append(dict(frame=g[0]['frame'], ms=ms, fps=1000 * sum(r['step'] for r in g) / ms, phase=HALVED if halved else max(over, key=over.get)))
    return hitches, slowdowns


def report(session):
    rows = read_rows(session / 'frames.csv')
    if not rows:
        return 'No frames of play recorded.'
    events, lag, fast = read_log(session / 'game.log')
    hitches, slowdowns = analyse(rows, events, fast)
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
    near = [(v, n) for v, n in lag if 3 <= n <= 12]
    out += ['', "## The game's own lag", '',
            f'{len(near)} 3D frames took 3 to 12 display frames, not 2 (longer ones are menus and loading).']
    if near:
        start = next(r['frame'] - r['ran'] for r in rows)
        out.append('Worst: ' + ', '.join(f'frame {start + v} ({n})' for v, n in sorted(near, key=lambda x: -x[1])[:5]) + '.')
    busy = sorted(p.name for p in session.glob('slow-*.txt'))
    if busy:
        out += ['', 'Busiest programs during slowdowns: ' + ', '.join(busy)]
    return '\n'.join(out)


class Tail:
    """What is added to a file, copied to another: the game starts its files afresh for each game chosen."""
    def __init__(self, path, copy):
        self.path, self.out, self.f, self.inode = path, open(copy, 'a'), None, None

    def read(self):
        try:
            now = os.stat(self.path)
        except FileNotFoundError:
            return ''
        text = ''
        if self.f and (now.st_ino != self.inode or now.st_size < self.f.tell()):
            text = self.f.read()
            self.f.close()
            self.f = None
        if not self.f:
            self.f, self.inode = open(self.path, errors='replace'), now.st_ino
        text += self.f.read()
        self.out.write(text)
        self.out.flush()
        return text


def running(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def attach(session, pid):
    """Until the game ends: its files kept, and the busiest programs when it stays slow, at most once a minute."""
    os.setsid()
    for old in sorted(session.parent.glob('*/backup'))[:-KEEP_BACKUPS]:
        shutil.rmtree(old)
    frames = Tail(session / 'live.csv', session / 'frames.csv')
    log = Tail(SUPPORT / 'game.log', session / 'game.log')
    seen, recent, last, tail, taken = defaultdict(list), deque(maxlen=30), None, '', -60.0
    alive = True
    while alive:
        time.sleep(0.5)
        alive = running(pid)
        log.read()
        tail += frames.read()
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
        if alive and len(recent) == 30 and time.monotonic() - taken > 60:
            ratio = [t / statistics.median(seen[s]) for s, t in recent if len(seen[s]) > 300]
            if len(ratio) > 20 and statistics.median(ratio) > 1.2:
                taken = time.monotonic()
                busy = subprocess.run(['ps', '-Aro', 'pcpu,comm'], capture_output=True, text=True).stdout
                (session / f'slow-{last}.txt').write_text('\n'.join(busy.split('\n')[:9]) + '\n')
    (session / 'live.csv').unlink(missing_ok=True)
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
        tick = 1000 / 60
        rows = []
        for f in range(1000, 3000):
            emulate, present, other = 2, tick - 4, 0
            if f == 1501: emulate = 30
            if f == 1700: other = 40
            if f == 1810: present = 50
            if 2200 <= f < 2300: emulate = 20
            if 2500 <= f < 2541: present = 2 * tick - 4
            if f == 2700: present = 2 * tick - 4
            rows.append(f'{f},{emulate + present + 2 + other},0,{emulate},0,2,{present},0,0,0,720,0\n')
        (d / 'frames.csv').write_text(head + ''.join(rows) + '3000,1')
        (d / 'game.log').write_text('[auto-state] writing frame=1700\n'
                                    "[60fps] vblank 900: no in-between frame: the game's 3D frame took 5 display frames, not 2\n"
                                    '[ff] frame=2499 2 refreshes a picture, 4 frames, the speed set 2\n'
                                    '[ff] frame=2539 1 refreshes a picture, 2 frames, the speed set 2\n')
        events, _, fast = read_log(d / 'game.log')
        hitches, slow = analyse(read_rows(d / 'frames.csv'), events, fast)
        found = {h['frame']: h['cause'] for h in hitches}
        assert found[1501] == 'rewind snapshot', found
        assert found[1700] == 'auto-state snapshot', found
        assert found[1810].startswith('present'), found
        assert {f for f, c in found.items() if c == HALVED} == set(range(2500, 2541)), found
        assert found[2700].startswith('present'), found
        assert set(found) - set(range(2200, 2300)) - set(range(2500, 2541)) == {1501, 1700, 1810, 2700}, found
        assert [s['phase'] for s in slow] == ['emulate', HALVED], slow
        assert 'frame 1900 (5)' in report(d), report(d)
        base = dict.fromkeys(PHASES + ('other', 'wait_3d', 'wait_wide'), 0)
        rows = [
            dict(base, frame=f, step=1, total=1000 / 120, ff_target_ms=0)
            for f in range(200)
        ]
        rows.extend([
            dict(base, frame=200, step=1, total=16.5, ff_target_ms=1000 / 60),
            dict(base, frame=201, step=1, total=1000 / 60, ff_target_ms=0),
            dict(base, frame=202, step=1, total=26, ff_target_ms=1000 / 60),
        ])
        hitches, _ = analyse(rows, {}, [(199, 2)])
        assert [h['frame'] for h in hitches if h['cause'] == HALVED] == [200], hitches
    print('ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('attach')
    p.add_argument('session', type=Path)
    p.add_argument('pid', type=int)
    sub.add_parser('report').add_argument('session', type=Path)
    sub.add_parser('selftest')
    args = ap.parse_args()
    if args.cmd == 'attach':
        attach(args.session, args.pid)
    elif args.cmd == 'report':
        finish(args.session)
    else:
        selftest()


if __name__ == '__main__':
    main()
