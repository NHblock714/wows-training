/* Stream local originals through the same output and recorder as the effects. */
window.DuelMusic = (() => {
  'use strict';
  const fadeSeconds = 1.45;
  let context, bus, current, retiring;
  let tracks = [], signature = '', scene = 'port', result = false, panelActive = true;
  let volume = .36, muted = false;
  const unavailable = new Set(), positions = {port: 0, battle: 0};
  const notify = () => document.dispatchEvent(new Event('duel-music-change'));

  function dispose(voice) {
    if (!voice) return;
    clearTimeout(voice.timer);
    voice.media.onended = voice.media.onerror = null;
    voice.media.pause();
    voice.source.disconnect();
    voice.gain.disconnect();
    voice.media.removeAttribute('src');
    voice.media.load();
  }
  function clearRetiring() {
    dispose(retiring);
    retiring = null;
  }
  function ramp(parameter, value, seconds) {
    const now = context.currentTime;
    parameter.cancelAndHoldAtTime(now);
    parameter.linearRampToValueAtTime(value, now + seconds);
  }
  function retireCurrent() {
    clearRetiring();
    if (!current) return;
    const old = current;
    current = null;
    if (old.media.paused) { dispose(old); return; }
    retiring = old;
    ramp(old.gain.gain, 0, fadeSeconds);
    old.timer = setTimeout(() => { if (retiring === old) clearRetiring(); }, fadeSeconds * 1000 + 65);
  }
  function pause() {
    clearRetiring();
    current?.media.pause();
    notify();
  }
  function failed(voice) {
    if (current !== voice) return;
    unavailable.add(voice.track.url);
    current = null;
    dispose(voice);
    sync();
  }
  function start(voice) {
    if (!voice.media.paused || voice.pending) return;
    voice.pending = true;
    voice.media.play().catch(error => {
      if (error.name !== 'AbortError' && error.name !== 'NotAllowedError') failed(voice);
    }).finally(() => { voice.pending = false; notify(); });
  }
  function sync() {
    if (!context) return;
    if (document.hidden || !panelActive || muted || !volume || context.state !== 'running') {
      pause();
      return;
    }
    const playlist = tracks.filter(track => track.scene === scene && !unavailable.has(track.url));
    if (current && !playlist.some(track => track.url === current.track.url)) retireCurrent();
    if (!playlist.length) { notify(); return; }
    if (!current) {
      const track = playlist[positions[scene] % playlist.length];
      positions[scene] = (positions[scene] + 1) % playlist.length;
      const media = new Audio();
      media.preload = 'auto';
      const source = context.createMediaElementSource(media), gain = context.createGain();
      gain.gain.value = 0;
      source.connect(gain).connect(bus);
      const voice = {track, media, source, gain};
      current = voice;
      media.onended = () => {
        if (current !== voice) return;
        current = null;
        dispose(voice);
        sync();
      };
      media.onerror = () => failed(voice);
      media.onplaying = () => {
        if (current === voice) ramp(gain.gain, 10 ** ((voice.track.gain_db || 0) / 20), fadeSeconds);
      };
      media.src = track.url;
    }
    start(current);
    notify();
  }
  function attach(ctx, output) {
    if (context) return;
    context = ctx;
    bus = context.createGain();
    bus.gain.value = volume * (result ? .22 : 1);
    bus.connect(output);
    context.addEventListener('statechange', sync);
    sync();
  }
  function setSettings(settings) {
    volume = settings.music ?? .36;
    muted = settings.muted || settings.musicMuted || !settings.master;
    if (bus) ramp(bus.gain, muted ? 0 : volume * (result ? .22 : 1), .12);
    sync();
  }
  function updateCatalog(rows) {
    const next = JSON.stringify(rows);
    if (signature === next) return;
    signature = next;
    tracks = rows;
    unavailable.clear();
    positions.port = positions.battle = 0;
    const updated = current && tracks.find(track => track.scene === current.track.scene && track.url === current.track.url);
    if (updated) {
      current.track = updated;
      if (!current.media.paused) ramp(current.gain.gain, 10 ** ((updated.gain_db || 0) / 20), .25);
    }
    sync();
  }
  function setScene(value) {
    const next = value === 'port' ? 'port' : 'battle';
    const debrief = value === 'result';
    if (next === scene && debrief === result) return;
    scene = next;
    result = debrief;
    if (bus) ramp(bus.gain, muted ? 0 : volume * (result ? .22 : 1), .6);
    sync();
  }
  function setActive(active) {
    panelActive = Boolean(active);
    if (panelActive && tracks.length && (!context || context.state === 'suspended')) {
      window.DuelAudio?.unlock();
    }
    sync();
  }
  function status() {
    return {scene, track: current?.track.name || '', loaded: tracks.length,
      failed: tracks.some(track => track.scene === scene) &&
        tracks.filter(track => track.scene === scene).every(track => unavailable.has(track.url))};
  }
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('pagehide', pause);
  return {attach, setSettings, setActive, updateCatalog, setScene, resume: sync, status};
})();
