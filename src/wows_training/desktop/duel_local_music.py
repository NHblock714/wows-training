"""Read the imported music index. Chromium streams each selected track from disk."""
import json
from pathlib import Path

from PySide6.QtCore import QUrl


def load_music_tracks(library_root):
    root = Path(library_root).resolve()
    try:
        directory = (root / 'duel_music').resolve()
        manifest = (directory / 'music.json').resolve()
        if directory.parent != root or manifest.parent != directory or manifest.stat().st_size > 512_000:
            return []
        data = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, ValueError, RuntimeError):
        return []
    if not isinstance(data, dict) or data.get('source') != 'World of Warships' or not isinstance(data.get('tracks'), list):
        return []
    result = []
    seen = set()
    for row in data['tracks']:
        if not isinstance(row, dict) or row.get('scene') not in ('port', 'battle'):
            continue
        name = row.get('file')
        if not isinstance(name, str) or not name or Path(name).name != name or any(c in name for c in '/\\:\0'):
            continue
        if Path(name).suffix.lower() not in {'.ogg', '.opus', '.wav', '.mp3', '.webm'}:
            continue
        try:
            path = (directory / name).resolve()
            if path.parent != directory or not path.is_file():
                continue
            stat = path.stat()
        except (OSError, ValueError, RuntimeError):
            continue
        key = (row['scene'], path)
        if not stat.st_size or key in seen:
            continue
        seen.add(key)
        url = QUrl.fromLocalFile(str(path))
        url.setQuery(f'v={stat.st_mtime_ns:x}-{stat.st_size:x}')
        title = row.get('name')
        gain = row.get('gain_db', 0)
        if type(gain) not in (float, int) or not -12 <= gain <= 12:
            gain = 0
        result.append(dict(scene=row['scene'], name=title[:120] if isinstance(title, str) and title else path.stem,
                           url=url.toString(QUrl.ComponentFormattingOption.FullyEncoded), gain_db=gain))
    return result
