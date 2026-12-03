"""Read explicitly named local WebAudio overrides from the current library."""
from base64 import b64encode
import hashlib
import io
import json
from pathlib import Path
import struct
import wave


OVERRIDE_CUES = (
    'click', 'hover', 'confirm', 'cancel', 'page', 'draw', 'deploy', 'set', 'react', 'turn',
    'sink', 'victory', 'defeat', 'result_draw', 'chart', 'signature', 'shield',
    'cannon_fire', 'cannon_hit', 'torpedo', 'torpedo_hit', 'air', 'air_hit',
    'radar', 'hydro', 'smoke', 'fuel_smoke', 'creeping_smoke', 'short_smoke', 'air_smoke',
    'secondary', 'secondary_hit', 'asw_hit', 'repair_party', 'hull_dcp', 'engine_boost', 'torpedo_reload', 'gun_reload',
    'asw', 'dive', 'sonar_ping', 'hull_fighter', 'patrol', 'air_evade', 'air_cooling',
    'air_dcp', 'air_repair', 'burst', 'page_back', 'card_select', 'aa_fire', 'air_launch', 'laser_charge', 'recon_lock', 'shield_relay',
)
_MAX_BANK_BYTES = 24_000_000
PACIFIC_BUTTONS = ('click', 'confirm', 'cancel', 'hover', 'card_select')


def load_local_clips(library_root):
    return load_audio_library(library_root)[0]


def load_audio_library(library_root):
    """Load short PCM cues and identify exact native imports by their output hash."""
    clips, native, _ = load_duel_audio(library_root)
    return clips, native


def load_duel_audio(library_root):
    root = Path(library_root).resolve()
    clips = {}
    native = set()
    pacific = set()
    remaining = _load_pack(root, 'duel_audio_overrides', OVERRIDE_CUES, clips, native, _MAX_BANK_BYTES)
    remaining = _load_pack(root, 'duel_paper_audio', ('page', 'page_back', 'draw', 'set'),
                           clips, native, remaining, verified_only=True)
    remaining = _load_pack(root, 'duel_paper_audio', PACIFIC_BUTTONS, clips, native, remaining,
                           verified_only=True, expected_pack='Pacific Front', loaded=pacific)
    _load_pack(root, 'duel_special_audio', ('aa_fire', 'air_launch', 'laser_charge', 'recon_lock', 'shield_relay'),
               clips, native, remaining, verified_only=True)
    return clips, native, pacific


def pacific_button_path(library_root, cue):
    """Look up an event button on disk for the native Qt sound dispatcher."""
    if cue not in PACIFIC_BUTTONS:
        return None
    try:
        directory = _pack_directory(Path(library_root).resolve(), 'duel_paper_audio')
        if directory is None:
            return None
        source = _native_manifest(directory, expected_pack='Pacific Front').get(cue)
        data = _read_pcm(directory, cue, 0.4, 80_000)
        if data and _matches_native(data, source):
            return directory / f'{cue}.wav'
    except (OSError, ValueError, RuntimeError, RecursionError):
        pass
    return None


def _pack_directory(root, folder):
    directory = root / folder
    if not directory.is_dir() or directory.resolve().parent != root:
        return None
    return directory.resolve()


def _native_manifest(directory, expected_pack=None):
    sources = directory / 'native_sources.json'
    try:
        if sources.resolve().parent == directory and sources.stat().st_size <= 128_000:
            parsed = json.loads(sources.read_text(encoding='utf-8'))
            if (isinstance(parsed, dict) and parsed.get('source') == 'World of Warships'
                    and isinstance(parsed.get('clips'), dict)
                    and (expected_pack is None or parsed.get('pack') == expected_pack)):
                return parsed['clips']
    except (OSError, ValueError):
        pass
    return {}


def _read_pcm(directory, cue, max_seconds, max_bytes):
    path = directory / f'{cue}.wav'
    if not path.is_file() or path.resolve().parent != directory:
        return None
    limit = min(max_bytes, max_seconds * 48_000 * 4 + 4096)
    with path.open('rb') as file:
        data = file.read(limit + 1)
    if len(data) <= limit and valid_pcm_wave(data, max_seconds):
        return data
    return None


def _matches_native(data, provenance):
    return isinstance(provenance, dict) and provenance.get('sha256') == hashlib.sha256(data).hexdigest()


def _load_pack(root, folder, cues, clips, native, remaining, *, verified_only=False,
               expected_pack=None, loaded=None):
    directory = _pack_directory(root, folder)
    if directory is None:
        return remaining
    manifest = _native_manifest(directory, expected_pack)
    for cue in cues:
        if verified_only and cue in clips and cue not in native:
            continue
        prior = clips.get(cue, '')
        prior_bytes = len(prior) // 4 * 3 - prior[-2:].count('=')
        max_seconds = 8 if cue in ('victory', 'defeat', 'result_draw') else 3
        try:
            data = _read_pcm(directory, cue, max_seconds, remaining + prior_bytes)
        except (OSError, ValueError):
            continue
        if data is None:
            continue
        verified = _matches_native(data, manifest.get(cue))
        if verified_only and not verified:
            continue
        clips[cue] = b64encode(data).decode('ascii')
        if verified:
            native.add(cue)
        if loaded is not None:
            loaded.add(cue)
        remaining += prior_bytes - len(data)
    return remaining


def valid_pcm_wave(data, max_seconds):
    try:
        with wave.open(io.BytesIO(data), 'rb') as audio:
            rate = audio.getframerate()
            channels = audio.getnchannels()
            frames = audio.getnframes()
            return (audio.getcomptype() == 'NONE' and audio.getsampwidth() == 2
                    and channels in (1, 2) and 8_000 <= rate <= 48_000
                    and rate // 80 <= frames <= max_seconds * rate
                    and len(audio.readframes(frames)) == frames * channels * 2)
    except (wave.Error, EOFError, struct.error):
        return False
