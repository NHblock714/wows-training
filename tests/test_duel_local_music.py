import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import QUrl

from wows_training.desktop.duel_local_music import load_music_tracks


class DuelMusicLibraryTests(unittest.TestCase):
    def test_catalog_contains_only_present_in_library_audio_with_encoded_file_urls(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / 'duel_music'
            directory.mkdir()
            clip = directory / '港口 #1.ogg'
            clip.write_bytes(b'OggS')
            (root / 'elsewhere.ogg').write_bytes(b'OggS')
            (directory / 'other.json').write_text('{}')
            row = dict(scene='port', file=clip.name, name='港口配乐')
            rows = [row, row, dict(row, scene='battle'), dict(row, file='../elsewhere.ogg'),
                    dict(row, file='other.json'), dict(row, file='missing.ogg'), dict(row, scene='remote')]
            (directory / 'music.json').write_text(json.dumps(dict(source='World of Warships', tracks=rows)))
            tracks = load_music_tracks(root)
            self.assertEqual([item['scene'] for item in tracks], ['port', 'battle'])
            self.assertEqual([item['name'] for item in tracks], ['港口配乐'] * 2)
            self.assertEqual(Path(QUrl(tracks[0]['url']).toLocalFile()), clip)
            self.assertNotIn('#', tracks[0]['url'])

    def test_invalid_missing_or_non_object_manifest_is_ignored(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(load_music_tracks(root), [])
            directory = root / 'duel_music'
            directory.mkdir()
            for data in ('{', '[]', 'null', '{"source":"World of Warships","tracks":{}}'):
                (directory / 'music.json').write_text(data)
                self.assertEqual(load_music_tracks(root), [])
