from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

from wows_training.desktop.duel_local_audio import (
    load_audio_library, load_duel_audio, load_local_clips, pacific_button_path,
)


def _write_wav(path, *, width=2, seconds=1, channels=1, rate=8_000):
    with wave.open(str(path), 'wb') as audio:
        audio.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(bytes(int(rate * seconds) * channels * width))


class LocalDuelAudioTests(unittest.TestCase):
    def test_verified_pacific_buttons_supply_both_playback_routes(self):
        with TemporaryDirectory() as root:
            directory = Path(root, 'duel_paper_audio')
            directory.mkdir()
            click = directory / 'click.wav'
            _write_wav(click, seconds=.18)
            manifest = directory / 'native_sources.json'
            record = {'source': 'World of Warships', 'pack': 'Pacific Front',
                      'clips': {'click': {'sha256': sha256(click.read_bytes()).hexdigest()}}}
            manifest.write_text(json.dumps(record), encoding='utf8')
            self.assertEqual(pacific_button_path(root, 'click'), click.resolve())
            clips, native, pacific = load_duel_audio(root)
            self.assertEqual((native,pacific), ({'click'},{'click'}))
            self.assertEqual(b64decode(clips['click']), click.read_bytes())
            _write_wav(click, seconds=.25)
            self.assertIsNone(pacific_button_path(root, 'click'))
            self.assertEqual(load_duel_audio(root)[2], set())

    def test_verified_activity_paper_replaces_stock_but_preserves_custom_page(self):
        with TemporaryDirectory() as root:
            for folder, seconds in (('duel_audio_overrides', 1), ('duel_paper_audio', 2)):
                directory = Path(root, folder)
                directory.mkdir()
                page = directory / 'page.wav'
                _write_wav(page, seconds=seconds)
                record = {'source': 'World of Warships', 'clips': {'page': {'sha256': sha256(page.read_bytes()).hexdigest()}}}
                (directory / 'native_sources.json').write_text(json.dumps(record), encoding='utf8')
            custom = Path(root, 'duel_audio_overrides', 'page.wav')
            self.assertEqual(b64decode(load_local_clips(root)['page']), page.read_bytes())
            _write_wav(custom, channels=2)
            clips, native = load_audio_library(root)
            self.assertEqual(b64decode(clips['page']), custom.read_bytes())
            self.assertNotIn('page', native)

    def test_only_named_short_pcm_cues_are_loaded(self):
        with TemporaryDirectory() as root:
            directory = Path(root) / 'duel_audio_overrides'
            self.assertEqual(load_local_clips(root), {})
            directory.mkdir()
            accepted = directory / 'radar.wav'
            _write_wav(accepted)
            _write_wav(directory / 'unknown.wav')
            _write_wav(directory / 'hydro.wav', width=1)
            _write_wav(directory / 'short_smoke.wav', seconds=4)
            (directory / 'cannon_fire.wav').write_bytes(b'RIFFbad')
            (directory / 'torpedo_hit.wav').write_bytes(accepted.read_bytes()[:-100])
            clips = load_local_clips(root)
            self.assertEqual(set(clips), {'radar'})
            self.assertEqual(b64decode(clips['radar']), accepted.read_bytes())

    def test_native_library_preserves_controls_hits_and_longer_outcomes_together(self):
        with TemporaryDirectory() as root:
            bank = Path(root) / 'duel_audio_overrides'
            bank.mkdir()
            names = ('click', 'page', 'cannon_hit', 'torpedo_hit', 'air_hit', 'shield',
                     'repair_party', 'air_smoke', 'engine_boost', 'torpedo_reload')
            for cue in names:
                _write_wav(bank / f'{cue}.wav', rate=44_100, channels=2, seconds=2)
            _write_wav(bank / 'result_draw.wav', seconds=6)
            _write_wav(bank / 'victory.wav', seconds=9)
            self.assertEqual(set(load_local_clips(root)), {*names, 'result_draw'})

    def test_replacing_a_game_sample_retains_audio_and_updates_source_label(self):
        with TemporaryDirectory() as root:
            bank = Path(root) / 'duel_audio_overrides'
            bank.mkdir()
            click = bank / 'click.wav'
            _write_wav(click)
            record = {'source': 'World of Warships', 'clips': {'click': {'sha256': sha256(click.read_bytes()).hexdigest()}}}
            (bank / 'native_sources.json').write_text(json.dumps(record), encoding='utf-8')
            self.assertEqual(load_audio_library(root)[1], {'click'})
            _write_wav(click, seconds=2)
            audio, native = load_audio_library(root)
            self.assertIn('click', audio)
            self.assertEqual(native, set())
