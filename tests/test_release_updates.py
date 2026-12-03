import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from wows_training.release_updates import LATEST_URL, ReleaseInstaller, UpdateCancelled, UpdateError
from wows_training.release_updates import download_installer, find_update


_PAYLOAD = b"example installer bytes"
_INSTALLER = ReleaseInstaller("0.34.10", len(_PAYLOAD), hashlib.sha256(_PAYLOAD).hexdigest())


def _release(**changes):
    asset = {"name": _INSTALLER.name, "size": _INSTALLER.size, "state": "uploaded",
             "digest": "sha256:" + _INSTALLER.sha256, "browser_download_url": _INSTALLER.url}
    return {"tag_name": "v" + _INSTALLER.version, "draft": False, "prerelease": False, "assets": [asset], **changes}


class UpdateTests(unittest.TestCase):
    def test_040_supersedes_the_four_previously_published_034_releases(self):
        def latest(version):
            installer=ReleaseInstaller(version,_INSTALLER.size,_INSTALLER.sha256)
            release=_release(tag_name='v'+version,assets=[dict(name=installer.name,size=installer.size,state='uploaded',
                             digest='sha256:'+installer.sha256,browser_download_url=installer.url)])
            return lambda *_:BytesIO(json.dumps(release).encode())
        for old in ('0.34.0','0.34.1','0.34.2','0.34.3'):
            self.assertIsNone(find_update('0.40.0',open_url=latest(old)))
            self.assertEqual(find_update(old,open_url=latest('0.40.0')).version,'0.40.0')
        self.assertEqual(find_update('0.40.0',open_url=latest('0.40.1')).version,'0.40.1')

    def test_update_requires_a_newer_stable_release_and_matching_asset(self):
        def open_url(url, **kwargs):
            self.assertEqual(url, LATEST_URL)
            self.assertFalse(kwargs)
            return BytesIO(json.dumps(_release()).encode())

        self.assertEqual(find_update("0.34.9", open_url=open_url), _INSTALLER)
        self.assertIsNone(find_update("0.34.10", open_url=open_url))
        draft = _release(draft=True)
        self.assertIsNone(find_update("0.34.9", open_url=lambda *_: BytesIO(json.dumps(draft).encode())))

        for key, value in (("browser_download_url", "https://example.com/setup.exe"), ("digest", None)):
            with self.subTest(key=key):
                release = _release()
                release["assets"][0][key] = value
                with self.assertRaises(UpdateError):
                    find_update("0.34.9", open_url=lambda *_: BytesIO(json.dumps(release).encode()))

    def test_verified_download_is_reused_and_failed_or_cancelled_download_leaves_no_temp_file(self):
        requested = []

        def open_url(url, *, binary):
            self.assertTrue(binary)
            self.assertEqual(url, _INSTALLER.url)
            requested.append(url)
            response = BytesIO(_PAYLOAD)
            response.headers = {"Content-Length": str(len(_PAYLOAD))}
            return response

        with TemporaryDirectory() as folder:
            path = download_installer(_INSTALLER, folder, open_url=open_url)
            self.assertEqual(path.read_bytes(), _PAYLOAD)
            self.assertEqual(download_installer(_INSTALLER, folder, open_url=open_url), path)
            self.assertEqual(len(requested), 1)
        with TemporaryDirectory() as folder:
            def corrupted(_url, *, binary):
                response = BytesIO(b"!" * len(_PAYLOAD))
                response.headers = {"Content-Length": str(len(_PAYLOAD))}
                return response
            with self.assertRaises(UpdateError):
                download_installer(_INSTALLER, folder, open_url=corrupted)
            self.assertEqual(list(Path(folder).iterdir()), [])
            cancellation = Event()
            with self.assertRaises(UpdateCancelled):
                download_installer(_INSTALLER, folder, open_url=open_url, cancel=cancellation,
                                   progress=lambda *_: cancellation.set())
            self.assertEqual(list(Path(folder).iterdir()), [])
