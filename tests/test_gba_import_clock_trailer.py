"""Import Save on a GBA game, through the real launcher: a save with a clock after its 128 KB (My Boy!, VBA)."""
from pathlib import Path
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

KB128 = 128 * 1024


@unittest.skipUnless(sys.platform.startswith('linux') and os.environ.get('SSR_TEST_LAUNCHER'), 'Built Linux launcher required')
class GbaImportClockTrailerTests(unittest.TestCase):
    def run_import(self, extra):
        with tempfile.TemporaryDirectory(prefix='gba-import-') as folder:
            temp = Path(folder)
            binary = temp / 'ssrecomp'
            shutil.copy2(os.environ['SSR_TEST_LAUNCHER'], binary)
            (temp / 'roms').mkdir()
            rom = bytearray(0x400)
            rom[0xA0:0xAC] = b'POKEMON EMER'
            rom[0xAC:0xB0] = b'BPEE'
            rom[0xB0:0xB2] = b'01'
            rom[0xB2] = 0x96
            (temp / 'roms/Synthetic.gba').write_bytes(rom)
            rng = random.Random(5)
            old = bytes(rng.randrange(256) for _ in range(KB128))
            new = bytes(rng.randrange(256) for _ in range(KB128))
            (temp / 'roms/Synthetic.sav').write_bytes(old)
            (temp / 'import').mkdir()
            mine = temp / 'import/myboy.sav'
            mine.write_bytes(new + bytes(rng.randrange(256) for _ in range(extra)))
            env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy', SSR_LIST_SIZE='1280x720',
                       SSR_LIST_SAVES='0', SSR_LIST_SAVESDO=f'pick:#import:{mine}|pick:#doimport:{mine}',
                       SSR_LIST_SHOT=str(temp / 'saves.bmp'), SSR_LIST_SHOT_WAIT='1',
                       FULLDEX_UPDATE_URL='http://127.0.0.1:0/unavailable')
            out = subprocess.run([str(binary)], cwd=temp, env=env, timeout=60, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE).stderr.decode(errors='replace')
            log = (temp / 'game.log').read_text(errors='replace') if (temp / 'game.log').exists() else ''
            # (The game's save, where the launcher keeps it: saves/<game>/save.sav in the tidy layout.)
            saves = {str(p.relative_to(temp)): p.read_bytes() for p in (temp / 'saves').rglob('*.sav')
                     if 'backup' not in str(p).lower()} if (temp / 'saves').exists() else {}
            return out + log, saves, new, old

    def test_clock_trailer_is_imported_as_its_128_kb(self):
        log, saves, new, old = self.run_import(16)
        self.assertIn('test: saves page for', log)
        self.assertIn('imported', log)
        self.assertTrue(saves)
        self.assertIn(new, saves.values(), (sorted(saves), log[-2000:]))
        self.assertTrue(all(len(d) == KB128 for d in saves.values()), sorted((k, len(d)) for k, d in saves.items()))

    def test_far_too_long_save_is_refused(self):
        log, saves, new, old = self.run_import(0x300)
        self.assertIn('Not imported', log)
        self.assertNotIn(new, saves.values(), (sorted(saves), log[-2000:]))


if __name__ == '__main__':
    unittest.main()
