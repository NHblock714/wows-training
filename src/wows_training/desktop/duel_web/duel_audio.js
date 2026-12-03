/* Offline card-duel mixer. Source credits and checksums are in audio/. */
(() => {
  'use strict';
  const storeKey = 'harbor.duel.audio.v1';
  const defaults = {master: 0.72, buttons: 0.70, sfx: 0.75, music: 0.36, muted: false, musicMuted: false};
  const interfaceVolume = new Map(Object.entries({click:.69,hover:.28,confirm:.69,cancel:.69,card_select:.69,page:.72,page_back:.72}));
  const nativeButtons = new Set(['click','confirm','cancel','card_select']);
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  function settingsFor(input, previous) {
    const next = {...previous};
    if (!input || typeof input !== 'object') return next;
    for (const k of ['master', 'buttons', 'sfx', 'music']) {
      if (typeof input[k] === 'number' && Number.isFinite(input[k])) next[k] = clamp(input[k], 0, 1);
    }
    if (typeof input.muted === 'boolean') next.muted = input.muted;
    if (typeof input.musicMuted === 'boolean') next.musicMuted = input.musicMuted;
    return next;
  }
  let settings = {...defaults};
  try { settings = settingsFor(JSON.parse(localStorage.getItem(storeKey)), defaults); } catch (_) {}
  let context, channel, buttonChannel, limiter, master, mixOutput, captureOutput, noiseBuffer;
  let previewVoice=null, buttonPlayer=null;
  const samples = new Map(), active = new Set(), lastPlayed = new Map(), lastNativeButton = new Map();
  const overrides = new Map();
  let pacific = new Set();
  const tactile = new Map(Object.entries(window.DUEL_TACTILE_BANK || {})
    .map(([key, encoded])=>[key,{encoded, buffer:null}]));
  const cueGroups = {
    '舰桥与牌桌': {click:'按钮点击',hover:'按钮悬停',confirm:'确认',cancel:'返回',page:'向后翻页',page_back:'向前翻页',card_select:'选牌',draw:'抽牌',deploy:'部署',set:'盖伏',
      react:'翻牌',turn:'回合交接',chart:'争点',sector_depart:'调令签发',sector_arrive:'舰船抵达',signature:'专属战法',sink:'击沉',victory:'演习胜利',defeat:'演习失利',result_draw:'演习平局'},
    '武器与命中': {cannon_fire:'主炮开火',cannon_hit:'炮弹命中',torpedo:'鱼雷发射',torpedo_hit:'鱼雷命中',
      secondary:'副炮开火',secondary_hit:'副炮命中',asw:'反潜投射',asw_hit:'深水炸弹命中',air:'航空中队发动机',air_hit:'航空命中',aa_fire:'防空炮迎击',air_launch:'航空中队起飞',laser_charge:'激光充能',recon_lock:'声呐锁定',shield_relay:'能量盾恢复',shield:'装甲抵挡',burst:'连射'},
    '侦察与隐蔽': {radar:'雷达',hydro:'水听',sonar_ping:'声呐脉冲',dive:'下潜',smoke:'普通烟幕',fuel_smoke:'燃油烟幕',
      creeping_smoke:'徐进烟幕',short_smoke:'短烟幕',air_smoke:'航空布烟'},
    '舰体与中队': {repair_party:'维修小组',hull_dcp:'损害管制',engine_boost:'引擎增压',torpedo_reload:'鱼雷装填',
      gun_reload:'主炮装填',hull_fighter:'舰载战斗机',patrol:'巡逻战斗机',air_evade:'规避机动',
      air_cooling:'引擎冷却',air_dcp:'机载应急支援',air_repair:'空投维修'},
  };
  const nativeKeys = new Set(Object.values(cueGroups).flatMap(group=>Object.keys(group)));
  const commonCue = {page_back:'page',card_select:'click',aa_fire:'secondary',air_launch:'air',laser_charge:'react',recon_lock:'radar',shield_relay:'shield',confirm:'click',cancel:'click',fuel_smoke:'smoke',creeping_smoke:'smoke',short_smoke:'smoke',secondary_hit:'cannon_hit'};
  const bankUrl = new URL('audio/kenney_bank.js', document.currentScript.src).href;
  const ready = new Promise(resolve => {
    if (window.DUEL_SAMPLE_BANK) return resolve(true);
    const tag = document.createElement('script');
    tag.onload = () => resolve(!!window.DUEL_SAMPLE_BANK);
    tag.onerror = () => resolve(false);
    tag.src = bankUrl;
    document.head.appendChild(tag);
  });

  function buttonGain() {
    // Keep button transients audible at low battle volumes while the master still reaches silence.
    return settings.buttons * Math.sqrt(settings.master);
  }
  function graph() {
    if (context) return context;
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) return null;
    try { context = new Audio({latencyHint: 'interactive'}); } catch (_) { return null; }
    channel = context.createGain();
    buttonChannel = context.createGain();
    limiter = context.createDynamicsCompressor();
    limiter.threshold.value = -14;
    limiter.knee.value = 9;
    limiter.ratio.value = 6;
    limiter.attack.value = .003;
    limiter.release.value = .15;
    master = context.createGain();
    mixOutput = context.createGain();
    channel.gain.value = settings.sfx;
    buttonChannel.gain.value = buttonGain();
    master.gain.value = settings.master;
    mixOutput.gain.value = settings.muted ? 0 : 1;
    channel.connect(limiter).connect(master).connect(mixOutput).connect(context.destination);
    buttonChannel.connect(mixOutput);
    window.DuelMusic?.setSettings(settings);
    window.DuelMusic?.attach(context, limiter);
    return context;
  }
  function unlock() {
    const ctx = graph();
    if (!ctx) return Promise.resolve(false);
    return (ctx.state === 'suspended' ? ctx.resume() : Promise.resolve())
      .then(() => { window.DuelMusic?.resume(); return ctx.state === 'running'; }, () => false);
  }
  function setSettings(input) {
    settings = settingsFor(input, settings);
    try { localStorage.setItem(storeKey, JSON.stringify(settings)); } catch (_) {}
    if (context) {
      channel.gain.setTargetAtTime(settings.sfx, context.currentTime, .012);
      buttonChannel.gain.setTargetAtTime(buttonGain(), context.currentTime, .012);
      master.gain.setTargetAtTime(settings.master, context.currentTime, .009);
      mixOutput.gain.setTargetAtTime(settings.muted ? 0 : 1, context.currentTime, .009);
    }
    window.DuelMusic?.setSettings(settings);
    return {...settings};
  }
  function sampleBuffer(key) {
    if (samples.has(key)) return samples.get(key);
    const packed = window.DUEL_SAMPLE_BANK?.[key];
    if (!packed) return null;
    const bytes = atob(packed);
    const b = context.createBuffer(1, bytes.length / 2, 22050);
    const data = b.getChannelData(0);
    for (let i = 0; i < data.length; i++) {
      const u = bytes.charCodeAt(2*i) | (bytes.charCodeAt(2*i+1) << 8);
      data[i] = (u >= 32768 ? u-65536 : u) / 32768;
    }
    samples.set(key, b);
    return b;
  }
  // The bridge has validated these PCM files. Decode on first use so that a
  // first click after unlock sounds identical to subsequent clicks.
  function unpackLocal(encoded) {
    const raw = atob(encoded);
    if (raw.slice(0,4)!=='RIFF' || raw.slice(8,12)!=='WAVE') return null;
    const bytes = Uint8Array.from(raw, c=>c.charCodeAt(0));
    const view = new DataView(bytes.buffer);
    let channels=0, rate=0;
    for (let offset=12; offset+8<=bytes.length;) {
      const id=raw.slice(offset,offset+4), size=view.getUint32(offset+4,true), start=offset+8;
      if (start+size>bytes.length) return null;
      if (id==='fmt ' && size>=16) {
        const tag=view.getUint16(start,true);
        if ((tag!==1 && !(tag===65534 && size>=40 && view.getUint32(start+24,true)===1)) ||
            view.getUint16(start+14,true)!==16) return null;
        channels=view.getUint16(start+2,true);rate=view.getUint32(start+4,true);
      }
      if (id==='data' && channels>=1 && channels<=2 && rate>=8000 && rate<=48000) {
        const frames=Math.floor(size/(channels*2));
        if (!frames || frames>8*rate) return null;
        const buffer=context.createBuffer(channels,frames,rate);
        for (let ch=0;ch<channels;ch++) {
          const output=buffer.getChannelData(ch);
          for (let i=0;i<frames;i++) output[i]=view.getInt16(start+2*(i*channels+ch),true)/32768;
        }
        return buffer;
      }
      offset=start+size+(size%2);
    }
    return null;
  }
  function setLocalClips(input, activity) {
    if (!input || typeof input !== 'object') return;
    pacific = new Set(Array.isArray(activity) ? activity : []);
    for (const key of nativeKeys) {
      const encoded = input[key];
      if (typeof encoded !== 'string' || !encoded || encoded.length > 2_100_000) {
        overrides.delete(key);
      } else if (overrides.get(key)?.encoded !== encoded) {
        overrides.set(key,{encoded,buffer:null});
      }
    }
  }
  function localSource(key) {
    if (overrides.has(key)) return key;
    return overrides.has(commonCue[key]) ? commonCue[key] : null;
  }
  function tactileSource(key) {
    return tactile.has(key) && !activitySource(key);
  }
  function activitySource(key) {
    return pacific.has(key) && overrides.has(key);
  }
  function localClip(voice, key) {
    const useTactile=tactileSource(key);
    const bank=useTactile?tactile:overrides;
    const sourceKey=useTactile?key:localSource(key), record=bank.get(sourceKey);
    if (!record) return false;
    if (!record.buffer) {
      try { record.buffer=unpackLocal(record.encoded); } catch (_) {}
      if (!record.buffer) { bank.delete(sourceKey);return false; }
    }
    const buffer=record.buffer;
    const source = context.createBufferSource(), gain = context.createGain();
    source.buffer = buffer;
    // Shared clicks use the desktop's reference even when the tactile pack is active.
    const paperCue=useTactile && ['page','page_back','card_select'].includes(key);
    gain.gain.setValueAtTime(paperCue ? 1.45 : .82, voice.time);
    attach(voice, source, [gain]);
    source.start(voice.time);
    return true;
  }
  function noise() {
    if (noiseBuffer) return noiseBuffer;
    const b = context.createBuffer(1, context.sampleRate * 1.7 | 0, context.sampleRate);
    const data = b.getChannelData(0);
    let x = 713;
    for (let i=0; i<data.length; i++) {
      x = (Math.imul(1664525, x) + 1013904223) >>> 0;
      data[i] = x / 2147483648 - 1;
    }
    noiseBuffer = b;
    return b;
  }

  function endVoice(voice, fade) {
    if (!active.delete(voice)) return;
    if (previewVoice===voice) previewVoice=null;
    if (fade) {
      voice.bus.gain.setTargetAtTime(0, context.currentTime, .007);
      for (const source of voice.sources) {
        try { source.stop(context.currentTime + .026); } catch (_) {}
      }
    }
    const clean = () => { voice.bus.disconnect(); voice.pan.disconnect(); };
    if (fade) setTimeout(clean,50); else clean();
  }
  function begin(importance, pan, volume, delay, output) {
    const group = [...active].filter(v => v.output === output);
    if (group.length >= (output === buttonChannel ? 3 : 9)) {
      const victim = group.sort((a,b) => a.importance - b.importance || a.time - b.time)[0];
      if (victim.importance > importance) return null;
      endVoice(victim,true);
    }
    const ctx = context;
    const bus = ctx.createGain(), stereo = ctx.createStereoPanner();
    bus.gain.value = volume; stereo.pan.value = pan;
    bus.connect(stereo).connect(output);
    const voice = {bus, pan:stereo, output, importance, time:ctx.currentTime + delay, sources:new Set()};
    active.add(voice);
    return voice;
  }
  function attach(v, source, nodes) {
    v.sources.add(source);
    let previous = source;
    for (const node of nodes) { previous.connect(node); previous = node; }
    previous.connect(v.bus);
    source.onended = () => {
      v.sources.delete(source);
      source.disconnect();
      for (const node of nodes) node.disconnect();
      if (!v.sources.size) endVoice(v, false);
    };
  }
  function clip(v,key,gain,rate=1,delay=0,cutoff=7500) {
    const b = sampleBuffer(key);
    if (!b) return;
    const src = context.createBufferSource(), lp = context.createBiquadFilter(), amp = context.createGain();
    src.buffer = b; src.playbackRate.value = rate;
    lp.type = 'lowpass'; lp.frequency.value = cutoff; lp.Q.value = .65;
    amp.gain.value = gain;
    attach(v,src,[lp,amp]);
    src.start(v.time + delay);
  }
  function tone(v,f0,f1,duration,gain,delay=0,wave='sine',attack=.008) {
    const t=v.time+delay, osc=context.createOscillator(), amp=context.createGain();
    osc.type=wave; osc.frequency.setValueAtTime(f0,t);
    osc.frequency.exponentialRampToValueAtTime(f1,t+duration);
    amp.gain.setValueAtTime(.0001,t);
    amp.gain.exponentialRampToValueAtTime(gain,t+attack);
    amp.gain.exponentialRampToValueAtTime(.0001,t+duration);
    attach(v,osc,[amp]);
    osc.start(t); osc.stop(t+duration+.01);
  }
  function breath(v,from,to,duration,gain,delay=0) {
    const t=v.time+delay, src=context.createBufferSource(), bp=context.createBiquadFilter(), amp=context.createGain();
    src.buffer=noise(); src.loop=true;
    bp.type='bandpass'; bp.Q.value=.9;
    bp.frequency.setValueAtTime(from,t); bp.frequency.exponentialRampToValueAtTime(to,t+duration);
    amp.gain.setValueAtTime(.0001,t);
    amp.gain.exponentialRampToValueAtTime(gain,t+Math.min(duration*.27,.08));
    amp.gain.exponentialRampToValueAtTime(.0001,t+duration);
    attach(v,src,[bp,amp]);
    src.start(t);src.stop(t+duration+.01);
  }

  const cues = {
    hover(v) {clip(v,'tick',.12,1.1,0,3400);},
    select(v) {clip(v,'switch',.21,1.10,0,5100); tone(v,640,930,.075,.075);},
    draw(v) {clip(v,'slide',.33,1.36,0,4600); clip(v,'drop',.13,1.22,.08);},
    deploy(v) {clip(v,'drop',.42,.82); clip(v,'plate',.19,.78,.035,2400);tone(v,124,77,.24,.24);},
    attack(v) {clip(v,'thump',.69,.83,0,3800); clip(v,'blast',.42,1.28,.025,1550); tone(v,112,48,.29,.40);},
    hit(v) {clip(v,'metal',.43,.91); clip(v,'thump',.31,1.31,.014,1900);},
    cannon_hit(v) {cues.hit(v);},
    torpedo_hit(v) {
      clip(v,'thump',.54,.68,0,1200);
      tone(v,89,35,.54,.43,.015,'sine',.016);
      breath(v,1680,390,.53,.28,.065);
    },
    air_hit(v) {
      clip(v,'blast',.45,1.25,0,2400);
      clip(v,'plate',.29,1.15,.055,3800);
      breath(v,3200,1070,.29,.19,.02);
    },
    shield(v) {clip(v,'plate',.32,1.31,0,4700);tone(v,682,380,.14,.12);},
    sink(v) {clip(v,'crunch',.48,.77,0,2300); clip(v,'plate',.19,.62,.10,1650);tone(v,100,34,.72,.33,.08);breath(v,1650,370,1,.26,.18);},
    guard(v) {clip(v,'metal',.25,1.12,0,3900);tone(v,296,370,.15,.16,.018);},
    set(v) {clip(v,'slide',.28,.8,0,3800);clip(v,'switch',.22,.9,.10,3400);},
    react(v) {clip(v,'switch',.36,1.21);tone(v,440,880,.16,.19,.016,'triangle');tone(v,880,635,.21,.12,.13);},
    turn(v) {tone(v,390,392,.17,.23);tone(v,584,587,.24,.17,.09);},
    smoke(v) {clip(v,'switch',.19,.86);breath(v,3100,760,.90,.50);breath(v,1810,550,1,.16,.14);},
    fuel_smoke(v) {breath(v,740,300,1.15,.46);tone(v,144,71,.65,.23,.06,'triangle');},
    creeping_smoke(v) {breath(v,1850,730,.79,.39);breath(v,1630,610,1.10,.25,.31);},
    short_smoke(v) {clip(v,'switch',.24,1.2,0,4100);breath(v,3100,1420,.35,.34,.022);},
    air_smoke(v) {clip(v,'jet',.31,.79,0,3000);breath(v,2300,870,.82,.37,.18);},
    radar(v) {tone(v,1190,1000,.28,.26);tone(v,1090,985,.24,.14,.25);clip(v,'tick',.11,.80,.48);},
    hydro(v) {tone(v,392,350,.39,.36);tone(v,370,330,.43,.13,.27);breath(v,520,300,.54,.12,.04);},
    torpedo(v) {clip(v,'thump',.22,1.18,0,1800);breath(v,680,2350,.47,.42,.025);tone(v,131,238,.34,.22,.03);},
    air(v) {clip(v,'jet',.39,.91,0,4200);breath(v,640,1740,.65,.22,.02);},
    repair(v) {clip(v,'metal',.24,1.08,0,3400);tone(v,426,564,.17,.19,.05);tone(v,564,704,.19,.14,.15);},
    reload(v) {clip(v,'switch',.35,.84,0,4200);clip(v,'plate',.22,1.3,.08,2900);clip(v,'metal',.20,1.18,.16);},
    secondary(v) {clip(v,'thump',.49,1.38);clip(v,'thump',.34,1.52,.11);tone(v,136,68,.22,.19);},
    burst(v) {clip(v,'switch',.28,1.28);clip(v,'metal',.20,1.40,.065);tone(v,540,272,.18,.16,.06,'triangle');},
    chart(v) {clip(v,'slide',.13,.85,0,3100);clip(v,'drop',.23,.67,.07);tone(v,408,515,.16,.11,.09);},
    sector_depart(v) {clip(v,'slide',.23,1.15,0,4400);clip(v,'drop',.26,.90,.085);tone(v,326,246,.10,.09,.09);},
    sector_arrive(v) {clip(v,'plate',.17,1.24,0,3600);tone(v,440,440,.14,.16,.025);tone(v,659,659,.21,.13,.13);},
    signature(v) {clip(v,'switch',.20,1.15);clip(v,'bell',.18,1.05,.045,3200);tone(v,510,760,.18,.14,.065);},
    victory(v) {clip(v,'bell',.25,.80,0,3300);[392,493.88,587.33,783.99].forEach((f,i)=>tone(v,f,f,.56,.24,i*.115));},
    defeat(v) {clip(v,'bell',.22,.66,0,1800);[392,349.23,293.66].forEach((f,i)=>tone(v,f,f,.62,.21,i*.145));},
  };
  const aliases = {attack:'cannon_fire',select:'click',flight:'air',squadron:'air',
    periscope:'dive',hydrophone:'hydro',sub_surveillance:'recon_lock'};
  const timedCues = {
    timed_heal:'repair_party', timed_boost:'engine_boost', timed_smoke:'short_smoke',
    timed_spotter:'air_launch', timed_gun_reload:'gun_reload',
  };
  const fallback = {page_back:'draw',card_select:'select',aa_fire:'secondary',air_launch:'air',laser_charge:'react',recon_lock:'radar',shield_relay:'shield',click:'select',confirm:'select',cancel:'set',page:'draw',result_draw:'turn',cannon_fire:'attack',repair_party:'repair',
    hull_dcp:'repair',engine_boost:'air',torpedo_reload:'reload',gun_reload:'reload',asw:'secondary',asw_hit:'torpedo_hit',secondary_hit:'cannon_hit',
    dive:'hydro',sonar_ping:'hydro',hull_fighter:'air',patrol:'air',air_evade:'air',air_cooling:'reload',
    air_dcp:'repair',air_repair:'repair'};
  const rank = {hover:0,click:1,cancel:1,confirm:2,hit:3,cannon_hit:3,shield:3,torpedo_hit:4,
    air_hit:4,react:5,sink:6,victory:9,defeat:9,result_draw:9};
  const retrigger = {hover:.18, click:.05, hit:.045, cannon_hit:.045, shield:.05, turn:.10,
    chart:.38, victory:.7, defeat:.7};
  let healingAbility=null;
  function canPlay(key) {
    key=aliases[key] || key;
    return !settings.muted && settings.master > 0 && (interfaceVolume.has(key) ? settings.buttons : settings.sfx) > 0;
  }
  function play(key, opts={}) {
    key=aliases[key] || key;
    const synth=cues[fallback[key] || key];
    if (typeof synth!=='function' || !canPlay(key)) return false;
    if (buttonPlayer && !captureOutput && nativeButtons.has(key) && !opts.delay && !opts.pan && opts.volume === undefined &&
        (!localSource(key) || activitySource(key))) {
      const now=performance.now()/1000;
      if (!opts.preview && now-(lastNativeButton.get(key) ?? -100) < (retrigger[key] ?? .035)) return false;
      lastNativeButton.set(key, now);
      // Native controls share a Windows audio session. Keep browser-only mixes and recordings on Web Audio.
      buttonPlayer(key,buttonGain(),played=>{if (!played) playWeb(key,synth,opts);});
      return true;
    }
    return playWeb(key,synth,opts);
  }
  function playWeb(key, synth, opts) {
    if (!canPlay(key)) return false;
    const ctx = context;
    if (!ctx || ctx.state === 'closed') return false;
    if (ctx.state !== 'running' && !navigator.userActivation?.hasBeenActive) return false;
    const delay=Number.isFinite(opts.delay)?clamp(opts.delay,0,1):0;
    const t=ctx.currentTime+delay;
    if (!opts.preview && Math.abs(t-(lastPlayed.get(key) ?? -100)) < (retrigger[key] ?? .035)) return false;
    const pan=Number.isFinite(opts.pan)?clamp(opts.pan,-.48,.48):0;
    const volume=Number.isFinite(opts.volume)?clamp(opts.volume,0,1.3):(interfaceVolume.get(key) ?? 1);
    if (opts.preview && previewVoice) endVoice(previewVoice,true);
    const v=begin(opts.preview?8:rank[key] ?? 3,pan,volume,delay,interfaceVolume.has(key)?buttonChannel:channel);
    if (!v) return false;
    if (opts.preview) previewVoice=v;
    else lastPlayed.set(key,t);
    if (!localClip(v,key)) synth(v);
    if (!v.sources.size) endVoice(v,false);
    return true;
  }
  function event(e, seat) {
    if (!e || typeof e !== 'object') return;
    const pan=e.seat===seat ? -.14 : .14;
    switch(e.type) {
      case 'react': return play(e.key==='bulwark'?'shield_relay':'react',{pan});
      case 'attack': return e.initiative!=='defender'&&play('attack',{pan});
      case 'initiative': return e.order==='defender'&&play('attack',{pan});
      case 'deploy': case 'set': case 'guard':
        return play(e.type,{pan});
      case 'torpedo_launch': return e.seat===seat&&play('torpedo',{pan});
      case 'air_patrol': return play('air_launch',{pan:0,volume:.72});
      case 'torpedo_contact': return e.seat===seat&&play('torpedo_hit',{pan:0,volume:.83});
      case 'status': {
        const cue=timedCues[e.key];
        if (!cue || e.timed_phase!=='applied') return false;
        // Multiple ships can commit the same equipment together, including in reduced motion.
        const delay=Math.max(0,(lastPlayed.get(cue)??-100)+.055-(context?.currentTime??0));
        return play(cue,{pan,volume:.82,delay});
      }
      case 'reposition': return play('card_select',{pan,volume:.64});
      case 'aa_fire': return play('aa_fire',{pan,volume:.84});
      case 'hit': {
        if(e.missed)return false;
        const cue = e.amount===0 ? 'shield' : ({cannon:'cannon_hit',torpedo:'torpedo_hit',air:'air_hit',
          secondary:'secondary_hit',asw:'asw_hit'}[e.impact] || 'hit');
        return play(cue,{pan:e.target_seat===seat?-.18:.18,delay:.07,volume:.83});
      }
      case 'heal':
        if (e.key==='timed_heal') return false;
        if (healingAbility && healingAbility.card===e.card && healingAbility.revision===e.revision) return;
        return play('repair_party',{pan,delay:.09,volume:.74});
      case 'sink': return play('sink',{pan,delay:.20});
      case 'trait': return play(e.key==='piercing'?'burst':'shield',{pan,delay:.055,volume:.7});
      case 'ability': {
        const key=e.scope==='squadron'?e.effect:e.ability || e.key;
        if (Object.hasOwn(timedCues,key)) return false;
        if (key==='repair_party' || key==='air_repair') healingAbility=e;
        return play(key==='squadron'||key==='flight'?'air_launch':key,{pan});
      }
      case 'order': {
        const merit={strike:'attack',strip:'attack',flank:'attack',last_stand:'attack',revenge:'attack',
          salvage:'draw',tutor:'draw',truce:'draw',veil:'smoke',bulkhead:'shield_relay',
          reveal:'recon_lock',screen:'hull_fighter',ambush:'torpedo',rally:'laser_charge',airstrike:'air'};
        const order={salvo:'attack',pursuit:'attack',watch:'recon_lock',mines:'torpedo',hero:'laser_charge',repair:'select'};
        return play(merit[e.achievement_effect]||order[e.key]||'select',{pan});
      }
      case 'mulligan': return play('draw',{pan,volume:.72});
      case 'turn': return play('turn',{pan,delay:.05,volume:e.seat===seat ? .85 : .58});
      case 'conquest': return play('chart',{pan,volume:.72});
      case 'finish': return play(e.seat==null?'result_draw':e.seat===seat?'victory':'defeat',{delay:.27});
    }
  }
  function reset() {
    for (const v of [...active]) endVoice(v, true);
    lastPlayed.clear();
    lastNativeButton.clear();
    healingAbility=null;
  }
  function preview(key='radar') {
    const cue = nativeKeys.has(key) ? key : 'radar';
    return unlock().then(ok=>ok && play(cue,{preview:true}));
  }
  function captureStream() {
    if (!graph()) return null;
    if (!captureOutput) {
      captureOutput=context.createMediaStreamDestination();
      mixOutput.connect(captureOutput);
    }
    return captureOutput.stream;
  }
  function gesture() { unlock(); }
  document.addEventListener('pointerdown',gesture,{capture:true,passive:true});
  document.addEventListener('keydown',gesture,{capture:true});
  document.addEventListener('visibilitychange',()=>{if(document.hidden) reset();});
  window.DuelAudio=Object.freeze({unlock,play,canPlay,event,reset,preview,captureStream,ready,cueGroups,localSource,tactileSource,
    activitySource,
    settings:()=>({...settings}),setSettings,setLocalClips,
    setButtonPlayer:player=>{buttonPlayer=typeof player==='function'?player:null;}});
})();
