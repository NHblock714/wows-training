'use strict';

// All commands below are selected from the engine's per-seat legal action list.
const byId = id => document.getElementById(id);
const world = byId('world');
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
const names = {ship:'舰船', order:'指令', reaction:'反应', achievement:'成就'};
const classes = {DD:'驱逐舰', CA:'巡洋舰', BB:'战列舰', CV:'航空母舰', SS:'潜艇'};
const grade = {'白':'普通','绿':'罕见','蓝':'稀有','紫':'史诗','金':'传奇','红':'神话'};
const shellInfo = {
  AP:{name:'穿甲弹',tip:'穿深随距离变化，跳弹区间由本舰炮弹决定。换位可改变入射角。'},
  HE:{name:'高爆弹',tip:'按固定穿深比较装甲，免于跳弹。可点火的 HE 碎弹时也有机会起火。'},
  SAP:{name:'半穿甲弹',tip:'使用本弹固定穿深及跳弹角。380 mm 及以上击穿驱逐舰时按齐射的三分之一限伤。'}
};
const shellEffects = {
  ap_citadel:'AP 核心区命中', he_citadel:'HE 核心区命中', sap_citadel:'SAP 核心区命中',
  ap_overpen:'过穿', ap_ricochet:'穿甲跳弹', ap_shatter:'穿甲未击穿',
  ap_overmatch:'口径碾压', ap_penetration:'穿甲击穿', he_blast:'高爆命中', he_shatter:'高爆未击穿',
  sap_penetration:'半穿甲穿透', sap_deep_penetration:'大口径 SAP 穿透', sap_overpen:'大口径限伤',
  sap_shatter:'半穿甲未击穿', sap_ricochet:'半穿甲跳弹', sap_overmatch:'半穿甲口径碾压'
};
const armorZones={bow:'舰艏外板',midsection:'中段外板',side:'侧舷装甲带',superstructure:'上层建筑',citadel:'核心防护'};
const combatNames = {
  high:'高', low:'低', fast:'高速', ordinary:'常规', precise:'集中', wide:'较宽', slow:'慢速', rapid:'快速'
};
const accuracyStyles = {
  close_range:{label:'近中距集中',compact:'近中距',tip:'同位或相邻交战时散布集中，相差两格及以上时散布变宽。同位炮击可压制主动规避。'},
  long_range:{label:'远距集中',compact:'远距',tip:'同位或相邻交战时散布常规，相差两格及以上时散布集中。'}
};
const rangeNames = {near:'近距',mid:'中距',far:'远距'};
const tacticalStatuses=new Set(['initiative_prepared','radar_lock','slow_reload','evading','swift_maneuver',
  'precision_spotter','combat_instruction_ready','combat_instruction_active','auxiliary_aa','weapon_mode_active']);
let bridge = null, state = {screen:'home',catalog:[],fleets:[]}, view = null, seat = 0, selected = '', intent = '';
let modal = '', picks = new Set(), deckDraft = null, tab = 'ship';
let matchDraft=null;
let overlayEpoch = 0, overlayOrigin = null, deckInspector = null, overlayClosing = false;
let requestedFleet = null, accountSearch = '', promptedFleet = false;
let dragging = null, ignoreClickUntil = 0, hoverUid = '', inspectTimer, lastEventId = 0, lastRevision = -1;
let particleFrame = 0, sparks = [], locked = false, dispatchTimer, pendingEffects = [];
let detailReturn = '';
const fleetPageSize = 12;
const minimumRoster=6,maximumHonors=4;
const maximumRoster=()=>state.max_ship_count??12;
const matchOptions=()=>[
  ['best_of','赛制',[1,3,5],1,n=>n===1?'BO1 · 单局':'BO'+n+' · 先胜 '+((n+1)/2)+' 局'],
  ['ship_count','参战舰船',Array.from({length:maximumRoster()-minimumRoster+1},(_,i)=>minimumRoster+i),minimumRoster,n=>n+' 种'],
  ['honor_count','成就牌位',[0,1,2,3,4],2,n=>n+' 张'],
  ['hp_percent','舰船与旗舰耐久',[100,125,150,175,200],200,n=>n+'%'],
  ['turn_seconds','回合限时',[0,30,45,60,90,120,180],0,n=>n?n+' 秒':'不限时'],
  ['score_target','海图胜利分数',[1000,1200,1400,1600],1000,n=>n.toLocaleString('zh-CN')+' 分']
];
const firstHulls = ['tide','dusk','reef','wake','cape','dawn','squall','foam','shoal','meridian','citadel','solstice'];
const nationNames = {usa:'美国',japan:'日本',uk:'英国',united_kingdom:'英国',ussr:'苏联',russia:'苏联',germany:'德国',france:'法国',italy:'意大利',europe:'欧洲',pan_asia:'泛亚',pan_america:'泛美',commonwealth:'联邦',netherlands:'荷兰',spain:'西班牙'};
const fleetRegions = {asia:'亚服',eu:'欧服',na:'北美服',ru:'俄服'};
const freshFilter = () => ({q:'', cls:'', rarity:'', edition:'', source:'', page:0});
const freshAchievementFilter = () => ({scope:'earned', q:'', rarity:'', group:''});
let fleetFilter=freshFilter(), deckSwap='', catalogIndex=new Map(), catalogById=new Map(), orderedHulls=[];
let achievementFilter=freshAchievementFilter(), pendingFeatured=null;
let fleetShipKeys=new Set();
let forecastTarget=null;
const inspectedWings=new Map();
let expandedGear=null;
const shellChoices=new Map();
let clientEquipment = {}, equipmentBuild='', clientSquadrons={}, artKinds=null, earnedTitles = new Set(), usedFleet = '';
let audioCommitTimer = 0, nativeAudioStamp = '', matchHistory = [];
let turnTicker=0;
let pendingAudio = {};
let reactionStamp='', releaseOrigin=null, retainedSelection=null;
let torpedoContactTimer=0;
const presets={teaching:{name:'教学舰队',keys:['tide','dusk','reef','wake','cape','dawn']},smoke:{name:'烟幕协同',keys:['tide','estuary','vampire','daring','reef','battery']},aviation:{name:'重炮航空',keys:['flight','dawn','burst','wake','cape','foam']}};
const reducedFx = () => reduced.matches || state.reduced_motion === true;
const watching = () => state.mode==='room' && state.spectating===true;
const seatTitle = side => side===0?'甲席':'乙席';
const $active = () => watching()?[]:view?.legal || [];
const boardLimit = () => view?.sector_battle?(view.conquest?.sectors?.zones?.[0]?.positions?.[0]?.length??4):(view?.board_limit??4);
const fleetLanes = () => Array.from({length:boardLimit()},(_,lane)=>lane);
const my = () => view.players[seat], enemy = () => view.players[1-seat];
const torpedoWaves = () => view?.phase!=='finished'&&Array.isArray(view?.torpedo_waves)?view.torpedo_waves:[];
const visibleEvents = () => (view?.events||[]).filter(ev=>ev.seat===seat||!['torpedo_launch','torpedo_contact'].includes(ev.type));
const allCards = () => view ? [...my().hand,...my().board,...enemy().board,my().trap,enemy().trap].filter(c=>c?.uid&&!c.hidden) : [];
const cardByUid = uid => allCards().find(c => c.uid === uid);
const qUid = uid => [...document.querySelectorAll('#battle [data-uid]')].find(n => n.dataset.uid === uid);
const e = escapeHtml;
const cardKey = c => String(c.key || '');
const cardArtKeys = new Set(['pursuit','repair','salvo','smoke','flare','watch_bill','relay_crew','crossfire','lifeboat','watch','bulwark','mines','hero']);
const cardArtPath = key => cardArtKeys.has(key) ? 'cards/'+key+'.webp' : '';
const honorEmblems = {
  record:['单场纪录','✦'], mastery:['战舰专精','⌖'], career:['生涯积累','✥'],
  fleet:['舰队构成','◈'], collection:['战舰收藏','❖'], battle:['战斗成就','✷']
};
function rarityBadge(c){
  if(c.kind!=='ship'&&c.kind!=='achievement')return '';
  if(c.kind==='ship')return '<span class="detail-ship-rarity">'+e(grade[c.rarity]||'普通')+'</span>';
  return '<span class="rarity-badge rarity-medal"><i aria-hidden="true"></i>'+
    e(grade[c.rarity]||'普通')+'</span>';
}
function rarityAttrs(c){
  return 'data-kind="'+e(c.kind)+'" data-rarity="'+e(c.rarity)+'"';
}
const archiveRanks={
  '白':['white','common'],'绿':['green','uncommon'],'蓝':['blue','rare'],
  '紫':['purple','epic'],'金':['gold','legendary'],'红':['red','mythic']
};
function rankRibbon(c){
  if(c.kind!=='ship')return '';
  const [colour]=archiveRanks[c.rarity]||archiveRanks['白'];
  return '<img class="rank-ribbon" width="96" height="226" decoding="sync" src="folio_art/ribbon-'+colour+'.webp" alt="'+
    e((grade[c.rarity]||'普通')+'舰船')+'" draggable="false">';
}
function archiveWordmark(c){
  if(c.kind!=='ship'&&c.kind!=='achievement')return '';
  const [,rank]=archiveRanks[c.rarity]||archiveRanks['白'];
  return '<img class="archive-wordmark" src="folio_art/wordmark-'+rank+'.png" alt="'+
    e(grade[c.rarity]||'普通')+' · '+rank.toUpperCase()+'" draggable="false">';
}
function artMark(c){
  if(c.kind!=='achievement'||cardArtPath(cardKey(c)))return '';
  const [group,mark]=honorEmblems[c.achievement_group]||['成就','✦'];
  if(art(c)){
    const caption=DuelAbilityArt.caption(c.achievement_id)||group;
    return '<span class="merit-ribbon" data-group="'+e(c.achievement_group)+'" aria-hidden="true"><i>'+e(mark)+'</i><small>'+e(caption)+'</small></span>';
  }
  return '<span class="honor-engraving" aria-hidden="true"><i>'+mark+'</i><small>'+group+'</small></span>';
}
const classArt={DD:'destroyer',CA:'cruiser',BB:'battleship',CV:'aircarrier',SS:'submarine'};
function shipArt(c){
  const key=cardKey(c);
  if(c.art_available!==false&&/^[a-z0-9_-]+$/i.test(key)&&(!artKinds||artKinds[key]))return 'hulls/'+key+'.webp';
  if(c.base_key&&artKinds?.[c.base_key]&&/^[a-z0-9_-]+$/i.test(c.base_key))return 'hulls/'+c.base_key+'.webp';
  return classArt[c.ship_class]?'native_fx/minimap_'+classArt[c.ship_class]+'.svg':'';
}
function art(c) {
  const custom = String(c.image || c.hull_art || '');
  if (/^(?:hulls\/[\w-]+\.(?:webp|png)|data:image\/(?:png|webp|jpeg);base64,[a-zA-Z0-9+/=]+)$/.test(custom)) return custom;
  if (c.kind === 'ship') return shipArt(c);
  const artwork=cardArtPath(cardKey(c));
  if(artwork)return artwork;
  if (c.kind === 'achievement') {
    const spec=catalogIndex.get(cardKey(c));
    const artwork=DuelAbilityArt.scene(c.achievement_effect||spec?.achievement_effect,c.achievement_id||spec?.achievement_id);
    return artwork||(c.achievement_group?'':'honor.webp');
  }
  if (c.kind === 'reaction' || c.art === 'fog') return 'fog.webp';
  if (['salvo','pursuit'].includes(cardKey(c))) return 'salvo.webp';
  return 'signal.webp';
}
function artStyle(c) {
  const url=art(c);
  if(c.kind==='achievement'&&!url)return '';
  return (c.kind==='ship'?'--art':'background-image')+':'+(url?'url('+url+')':'none');
}
function artClass(c) {
  if(c.kind==='ship')return ' hull';
  if(c.kind==='achievement'&&!cardArtPath(cardKey(c)))return art(c)?' merit-scene':' honor-plate';
  return '';
}
function signatureOf(c){return c.signature||c.abilities?.find(a=>a.key==='signature')||c.traits?.find(t=>t.key==='signature');}
function editionOf(c){return c.variant||Boolean(c.base_key&&c.base_key!==c.key);}
function baseOf(c){return editionOf(c)?catalogIndex.get(c.base_key)||catalogById.get(String(c.base_ship_id)):null;}
function nationOf(c){return nationNames[String(c.nation||'').toLowerCase()]||c.nation||'';}
function hullCaption(c){return [classes[c.ship_class]||'舰船',nationOf(c)].filter(Boolean).join(' / ');}
function isDeploymentLocked(c){return c.kind==='ship'&&view?.active===seat&&Boolean(c.deployment_locked||my()?.deployed_ship_ids?.some(id=>String(id)===String(c.ship_id)));}
function indexCatalog(rows){
  catalogIndex=new Map(rows.map(c=>[c.key,c]));catalogById=new Map(rows.filter(c=>c.ship_id).map(c=>[String(c.ship_id),c]));
  const originals=rows.filter(c=>c.kind==='ship');
  const first=new Set(firstHulls);
  orderedHulls=[...firstHulls.map(k=>catalogIndex.get(k)).filter(Boolean),...originals.filter(c=>!first.has(c.key))];
}
function safeSend(msg) {
  if (!bridge) { DuelNotices.show('client','请从「港口演习」进入舰历对决。'); return false; }
  bridge.dispatch(JSON.stringify(msg)); return true;
}
function emitAction(action, releasedAt) {
  if (watching() || !action || locked || !$active().some(a => a === action)) return;
  if (!safeSend({type:'action',action,revision:view.revision,...(view.lesson?{lesson_id:view.lesson.id}:{}),
                ...(state.mode==='room'?{series_id:state.room_series_id}:{})})) return;
  if(action.contest&&DuelSectors.enabled()&&byId('rightRail').contains(document.activeElement))
    byId('sectorBar').querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
  const deployed=releasedAt&&action.type==='play'&&cardByUid(action.card)?.kind==='ship';
  releaseOrigin=deployed?{uid:action.card,rect:releasedAt,revision:view.revision}:null;
  const keepShip=action.type==='ability'&&(action.ability==='torpedo_switch'||action.sector&&!Array.isArray(action.lanes)||
    cardByUid(action.card)?.abilities?.some(a=>a.key===action.ability&&a.timed));
  retainedSelection=keepShip?{uid:action.card,revision:view.revision}:null;
  locked = true; clearTimeout(dispatchTimer); dispatchTimer = setTimeout(()=>{locked=false},2200);
  selected=keepShip?action.card:''; intent=''; DuelTorpedoes.reset(); closeInspect();
}
function actionNote(message) {
  const readout=byId('actionReadout');
  if(readout)readout.textContent=message;
}
function missingCommand(uid, operation){
  return view?.command_shortfalls?.[uid]?.[operation]||0;
}
function warnCommand(uid, operation){
  if(!missingCommand(uid,operation)||locked||modal||view?.actor!==seat)return false;
  flashCommand();
  return true;
}
function flashCommand(){
  const counter=byId('playerHUD').querySelector('.flag-command');
  if(counter&&!counter.classList.contains('command-short')){
    counter.classList.add('command-short');
    setTimeout(()=>counter.classList.remove('command-short'),620);
  }
}
function soundCue(key){window.DuelAudio?.play(key);}
// Delegation covers dynamically painted deck files, book controls and battle actions.
world.addEventListener('click',ev=>{
  const button=ev.target.closest('button:not(:disabled)');
  if(!button || button.id==='previewSound' || button.id==='mute' ||
      button.hasAttribute('data-paging') || button.hasAttribute('data-manual-step') ||
      button.hasAttribute('data-manual-jump'))return;
  const control=button.dataset.modal || button.dataset.cmd || button.id;
  const confirm=['confirmPick','keep','saveDeck','soloButton','roomButton','play','set','ability','fireTorpedoes','react','endPlain','confirmExit'];
  const cancel=['close','dismissDetail','cancel','home','homeButton','closeSound','stayInMatch'];
  const key=confirm.includes(control)?'confirm':cancel.includes(control)?'cancel':
    button.matches('.hand-card,[data-deck-card]')?'card_select':'click';
  soundCue(key);
},true);
world.addEventListener('pointerover',ev=>{
  const button=ev.target.closest('button:not(:disabled)');
  if(ev.pointerType==='mouse' && button && !button.contains(ev.relatedTarget) &&
      !button.closest('#hand,.row,#modal .deck-list,[data-view-sector]'))soundCue('hover');
});
const previewCue=byId('previewCue');
const cueLabels=Object.assign({},...Object.values(window.DuelAudio?.cueGroups || {}));
for(const [group,choices] of Object.entries(window.DuelAudio?.cueGroups || {})){
  const section=document.createElement('optgroup');
  section.label=group;
  for(const [key,label] of Object.entries(choices))section.append(new Option(label,key));
  previewCue.append(section);
}
previewCue.value='radar';
let localCueCount=0;
let importedCues=new Set();
function soundSourceLabel(){
  const cue=previewCue.value, audio=window.DuelAudio;
  const source=audio?.localSource(cue);
  const bank=importedCues.has(source)?'WoWS 原声':'本机录音';
  const label=audio?.activitySource(cue)?'太平洋战线活动原声':
    audio?.tactileSource(cue)?(cue.startsWith('page')?'CC0 纸页拟音':'CC0 木键拟音'):
    source===cue?bank:source?bank+' · '+cueLabels[source]:'内置混音';
  const originalCount=[...importedCues].filter(key=>!audio?.tactileSource(key)).length;
  const countLabel=originalCount?'原声 '+originalCount+' 项':'本机音效 '+localCueCount+' 项';
  byId('localSoundInfo').textContent=localCueCount?countLabel+'　/　'+label:label;
  byId('previewSound').disabled=!audio?.canPlay(cue);
}
previewCue.onchange=soundSourceLabel;
function musicStatus(){
  const status=window.DuelMusic?.status(),opts=window.DuelAudio?.settings();
  if(!status||!opts)return;
  const toggle=byId('muteMusic');
  toggle.setAttribute('aria-pressed',String(opts.musicMuted));
  toggle.textContent=opts.musicMuted?'开启配乐':'关闭配乐';
  const scene=status.scene==='port'?'港口':'战斗';
  byId('musicTitle').textContent=!status.loaded?'本机尚未导入配乐':opts.musicMuted?'配乐已关闭':
    status.failed?'配乐读取失败':status.track?scene+' · '+status.track:scene+'配乐';
}
document.addEventListener('duel-music-change',musicStatus);
function refreshSound(){
  const audio=window.DuelAudio;if(!audio)return;
  const opts=audio.settings();byId('mute').setAttribute('aria-pressed',String(opts.muted));byId('mute').textContent=opts.muted?'已静音':'静音';
  byId('master').value=Math.round(opts.master*100);byId('buttonVolume').value=Math.round(opts.buttons*100);
  byId('effectVolume').value=Math.round(opts.sfx*100);
  byId('musicVolume').value=Math.round(opts.music*100);musicStatus();
  byId('soundButton').textContent=opts.muted?'声音 · 静音':'声音';
  soundSourceLabel();
}
function loadLocalSound(clips,native,pacific){
  if(!clips||typeof clips!=='object')return;
  window.DuelAudio?.setLocalClips?.(clips,pacific);
  localCueCount=Object.keys(clips).length;
  importedCues=new Set(Array.isArray(native)?native:[]);
  soundSourceLabel();
}
function restoreAudio(settings, force=false){
  if(!window.DuelAudio||!settings||typeof settings.muted!=='boolean'||![settings.master,settings.sfx].every(v=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1))return;
  settings={buttons:.70,music:.36,musicMuted:false,...settings};
  const stamp=JSON.stringify([settings.muted,settings.master,settings.buttons,settings.sfx,settings.music,settings.musicMuted]);
  if(!force&&stamp===nativeAudioStamp)return;
  nativeAudioStamp=stamp;
  window.DuelAudio.setSettings({...settings,...pendingAudio});refreshSound();
}
function commitAudio(){
  clearTimeout(audioCommitTimer);audioCommitTimer=0;
  const patch=pendingAudio;
  pendingAudio={};
  if(bridge&&Object.keys(patch).length)safeSend({type:'audio',audio:patch});
}
function updateAudioInput(patch, saveNow=false){
  if(!window.DuelAudio)return;
  window.DuelAudio.setSettings(patch);
  Object.assign(pendingAudio,patch);
  refreshSound();
  clearTimeout(audioCommitTimer);
  if(saveNow)commitAudio();
  else audioCommitTimer=setTimeout(commitAudio,140);
}
let soundEpoch=0;
function soundPanel(open){
  const pane=byId('soundPanel'), button=byId('soundButton'), epoch=++soundEpoch;
  cancelMotion(pane);
  button.setAttribute('aria-expanded',String(open));
  pane.inert=!open;
  if(open){
    pane.hidden=false;
    window.DuelAudio?.unlock();refreshSound();byId('master').focus();
    motion(pane,[{opacity:0,transform:'translate(9px,-8px) scale(.97)'},{opacity:1,transform:'none'}],190);
  }else if(!pane.hidden){
    if(audioCommitTimer)commitAudio();
    motion(pane,[{opacity:1,transform:'none'},{opacity:0,transform:'translate(5px,-6px)'}],130,
           ()=>{if(epoch===soundEpoch)pane.hidden=true;});
  }
}
byId('soundButton').onclick=()=>soundPanel(byId('soundButton').getAttribute('aria-expanded')!=='true');
byId('closeSound').onclick=()=>{soundPanel(false);byId('soundButton').focus()};
byId('mute').onclick=()=>{const a=window.DuelAudio;if(a)updateAudioInput({muted:!a.settings().muted},true)};
byId('muteMusic').onclick=()=>{const a=window.DuelAudio;if(a)updateAudioInput({musicMuted:!a.settings().musicMuted},true)};
for(const [id,k] of [['master','master'],['buttonVolume','buttons'],['effectVolume','sfx'],['musicVolume','music']]){
  byId(id).oninput=()=>updateAudioInput({[k]:Number(byId(id).value)/100});
}
document.addEventListener('visibilitychange',()=>{if(document.hidden&&audioCommitTimer)commitAudio();});
byId('previewSound').onclick=()=>{window.DuelAudio?.preview(previewCue.value).then(soundSourceLabel);};
world.addEventListener('pointerdown',ev=>{
  if(!byId('soundPanel').inert&&!byId('soundPanel').hidden&&!ev.target.closest('#soundButton,#soundPanel'))soundPanel(false);
});
refreshSound();
function scaleStage(){
  const mast=document.querySelector('.mast').offsetHeight,lesson=byId('lessonBar').offsetHeight,compact=world.clientWidth<1040;
  world.classList.toggle('compact',compact);
  world.style.setProperty('--lesson-mast',mast+'px');world.style.setProperty('--lesson-height',lesson+'px');
  world.style.setProperty('--screen',Math.min(world.clientWidth/(compact?1016:1320),(world.clientHeight-mast-lesson)/736));
  if(view){positionBattleRail();drawGuards();DuelSectors.paintSurface();}
}
new ResizeObserver(scaleStage).observe(world); scaleStage();

function cardCostUnit(c){
  if(c.kind==='ship'&&(!view||DuelSectors.enabled()))return '出航';
  return c.kind==='reaction'||c.key==='bulwark'?'储备':'指挥';
}
function abilityResources(a,compact=false){
  const cost=a.cost+' 指挥';
  const unit=a.cooldown_unit==='action_turn'?' 个行动回合':' 个己方回合';
  const cooldown=a.cooldown?' · 冷却 '+a.cooldown+unit:'';
  if(a.hidden_state){
    if(a.weapon||a.key==='torpedo')return cost+' · 装填状态未公开';
    if(a.key==='torpedo_reload')return cost+' · 使用状态未公开';
    return a.timed?'剩余时长未公开':cost+' · 战备未公开';
  }
  if(a.initial_remaining_s>0)return cost+' · 开局准备 '+formatClock(a.initial_remaining_s)+
    '（还需 '+a.initial_remaining_turns+' 个行动回合）';
  if(a.weapon){
    if(a.key==='torpedo'&&a.battery)return [cost,DuelTorpedoes.loadedSummary(a),DuelTorpedoes.batteryStatus(a.battery)].join(' · ');
    const ready=a.cooldown>0?'装填还需 '+a.cooldown+unit:'装填完成';
    if(compact&&a.key==='torpedo')return [cost,ready,DuelTorpedoes.loadedSummary(a)].filter(Boolean).join(' · ');
    const specs=DuelTorpedoes.spec(a)||[
      Number.isFinite(a.range_km)?'射程 '+a.range_km.toFixed(1)+' km':'',
      Number.isFinite(a.reload_seconds)?'再装填 '+a.reload_seconds+' 秒 / '+a.cooldown_turns+' 格':
        '再装填 '+a.cooldown_turns+unit
    ].filter(Boolean).join(' · ');
    return cost+' · '+ready+' · 可反复使用 · '+specs;
  }
  if(a.unlimited)return cost+' · 次数不限'+cooldown;
  if(a.timed){
    const mode=a.timed_effective?'生效中':a.timed_minimum_locked?'首回合锁定':
      a.duration_remaining===0?'存量用尽':a.timed_active?'已开启':'已关闭';
    return Number.isFinite(a.duration_remaining)&&Number.isFinite(a.duration_max)?
      mode+' · 剩余 '+formatClock(a.duration_remaining)+' / '+formatClock(a.duration_max):mode;
  }
  const limitedAmmo=Number.isFinite(a.special_ammo_remaining)&&Number.isFinite(a.special_ammo_max)?
    ' · 限量弹 '+a.special_ammo_remaining+'/'+a.special_ammo_max+' 发':'';
  if(Number.isFinite(a.charge_progress)&&Number.isFinite(a.charge_max)){
    return (a.auto_trigger?'自动触发':cost)+' · 充能 '+a.charge_progress+'/'+a.charge_max+cooldown;
  }
  if(a.key==='weapon_mode'){
    const ammo=a.mode_active?a.native?.alternate_shell_types:a.native?.normal_shell_types;
    const available=Array.isArray(ammo)?ammo.filter(shell=>Object.hasOwn(shellInfo,shell)).join(' / '):'';
    return (a.mode_active?'改进弹模式':'普通弹模式')+(available?' · '+available:'')+limitedAmmo+cooldown;
  }
  if(Number.isFinite(a.pool_remaining)&&Number.isFinite(a.pool_max)){
    return cost+' · '+(a.key==='pooled_repair'?'维修储量 ':'烟幕池 ')+a.pool_remaining+'/'+a.pool_max+
      ' · 每次 '+a.pool_cost+' 格'+cooldown;
  }
  if(a.reusable){
    const shots=a.native?.shots_count;
    return cost+(Number.isFinite(shots)?' · 原舰 '+shots+' 发连射':' · 可重复发动')+limitedAmmo+cooldown;
  }
  if(!Number.isFinite(a.charges)||!Number.isFinite(a.max_charges))return cost+' · 战备未公开';
  const stock=a.effect==='squadron'?'战备 '+a.charges+'/'+a.max_charges:'剩余 '+a.charges+'/'+a.max_charges+' 次';
  const attrition=a.aa_limit?' · 防空暴露 '+a.aa_exposure+'/'+a.aa_limit:'';
  const active=a.active_turns>0?' · 探测中 '+a.active_turns+' 个行动回合':'';
  return cost+' · '+stock+active+cooldown+attrition+DuelSmoke.gearSummary(a)+
    (a.aa_recovery_delayed?' · 下次战备补充推迟':'')+(a.hybrid_refit?' · 后备机整备 '+a.hybrid_refit+' 回合':'');
}
const manualF=a=>a.hotkey==='F'&&!a.auto_trigger;
function equipTip(a){return a.name+(manualF(a)?' · F 键':'')+' · '+abilityResources(a)+'　'+a.text;}
function functionEquipment(c,legal){
  const gear=(c?.abilities||[]).filter(manualF);
  const usable=gear.filter(a=>legal.some(action=>action.type==='ability'&&action.card===c.uid&&action.ability===a.key));
  return usable.find(a=>a.key==='combat_instruction')||usable[0]||gear[0];
}
function hotkeyBadge(a){
  return manualF(a)?'<kbd class="equipment-hotkey" aria-label="F 键">F</kbd>':'';
}
function sensorCoverage(ability,id){
  const radar=ability.key==='radar',hydro=ability.key==='hydro';
  const coverage=radar?ability.radar_coverage:hydro?ability.hydro_coverage:null;
  if(!coverage)return '';
  const row=(label,value)=>'<div><dt>'+e(label)+'</dt><dd>'+e(value)+'</dd></div>';
  const places=lanes=>lanes.length===4?'全区 1–4 号位':lanes.map(l=>l+1).join('、')+' 号位';
  const km=ability.native?.ship_range_km;
  const torp=ability.native?.torpedo_range_km;
  const rows=[];
  for(const [zone,lanes] of Object.entries(coverage)){
    rows.push(row(DuelSectors.enabled()?DuelSectors.name(zone):'本区',places(lanes)));
    const flanks=ability.radar_flanks?.[zone];
    if(flanks?.length)rows.push(row('侧翼择一',places(flanks)));
  }
  if(!rows.length)rows.push(hydro&&km<5?row('模式','仅探雷'):row('对舰','未覆盖前线舰位'));
  if(hydro&&Number.isFinite(torp))rows.push(row('探雷半径',torp+' km'));
  return '<div class="sensor-coverage '+ability.key+'-coverage" id="'+e(id)+'"><div class="radar-heading"><b>'+
    (radar?'照射舰位':'水声搜索范围')+'</b>'+(Number.isFinite(km)?'<small>'+e(hydro?'原舰 '+km:km)+' km</small>':'')+
    '</div><dl>'+rows.join('')+'</dl></div>';
}
function equipmentMeter(a){
  if(a.hidden_state)return '';
  const filled=a.timed?a.duration_remaining:a.charge_progress, max=a.timed?a.duration_max:a.charge_max;
  if(!Number.isFinite(filled)||!Number.isFinite(max)||max<=0)return '';
  const progress=Math.min(max,Math.max(0,filled));
  return '<span class="equipment-meter" data-meter="'+(a.timed?'time':'charge')+'" role="meter" aria-label="'+
    (a.timed?'舰装剩余时长':'战斗指令充能')+'" aria-valuemin="0" aria-valuenow="'+e(progress)+'" aria-valuemax="'+e(max)+'"'+
    (a.timed?' aria-valuetext="'+e(formatClock(progress)+' / '+formatClock(max))+'"':'')+'><i style="--gear-fill:'+progress/max*100+'%"></i></span>';
}
function nativeModeInfo(a){
  if(a.smoke_profile)return DuelSmoke.gear(a);
  const preparation=a.initial_delay_s>0?'<span class="native-mode-stats">原舰开局准备 '+
    e(a.initial_delay_s)+' 秒，从本局开战时起算。</span>':'';
  if(a.native&&['radar','hydro','hull_dcp'].includes(a.key)){
    const n=a.native;
    const metrics=[['原舰对舰',n.ship_range_km,' km'],['探雷',n.torpedo_range_km,' km'],
      ['深潜探测',n.deep_range_km,' km'],['作用时长',n.duration_s,' 秒'],['冷却',n.cooldown_s,' 秒']];
    const values=metrics.filter(([,v])=>Number.isFinite(v)&&v>0).map(([label,v,unit])=>label+' '+v+unit);
    return preparation+(values.length?'<span class="native-mode-stats">'+e(values.join(' · '))+'</span>':'');
  }
  if(a.key!=='weapon_mode'||!a.native)return preparation;
  const native=a.native;
  const metrics=[Number.isFinite(native.range_factor)?'射程 ×'+native.range_factor:'',
    Number.isFinite(native.dispersion_factor)?'散布 ×'+native.dispersion_factor:'',
    Number.isFinite(native.reload_s)?'装填 '+native.reload_s+' 秒':''].filter(Boolean);
  return metrics.length?'<span class="native-mode-stats">原舰改进模式 · '+e(metrics.join(' · '))+'</span>':'';
}
function equipmentBadge(a,c){
  return '<span class="equip-badge" title="'+e(equipTip(a))+'">'+DuelAbilityArt.icon(a,c)+'</span>';
}
function printedStats(c){
  const values=[[cardCostUnit(c),c.cost]];
  if(c.kind==='ship')values.push(['主炮火力',c.combat_profile?.main_gun_status==='not_fitted'?'无主炮':c.attack],['耐久',c.hp+'/'+c.max_hp],['防空',c.aa_effective??c.aa??'待核']);
  return '<dl class="detail-stats" aria-label="牌面数值">'+values.map(([label,value])=>
    '<div><dt>'+label+'</dt><dd><b>'+e(value)+'</b></dd></div>').join('')+'</dl>';
}
function recoveryReadout(c,compact=false){
  const r=c.recovery;
  if(c.kind!=='ship'||!Number.isFinite(r?.heal_potential)||compact&&c.hp>=c.max_hp)return '';
  const number=value=>value.toLocaleString('zh-CN',{maximumFractionDigits:2});
  const timeLabel=Number.isFinite(r.timed_window_seconds)?number(r.timed_window_seconds)+' 秒':'';
  const cap=Number.isFinite(r.full_use_cap)?(timeLabel?timeLabel+'维修上限 ':'完整维修上限 ')+number(r.full_use_cap):'';
  const next=Number.isFinite(r.next_full_use)?(timeLabel?timeLabel+'预计恢复 ':'预计单次恢复 ')+number(r.next_full_use):'';
  const breakDown=[['常规伤害','ordinary'],['核心伤害','citadel'],['持续伤害','dot']].map(([label,key])=>{
    const rate=r[key+'_fraction'], heal=r.recoverable?.[key];
    if(!Number.isFinite(rate))return '';
    return '<div><dt>'+label+'</dt><dd>'+e(number(rate*100))+'%</dd>'+
      (Number.isFinite(heal)?'<small>可恢复 '+e(number(heal))+'</small>':'')+'</div>';
  }).join('');
  const indicator=compact?next:cap;
  return '<div class="recovery-readout'+(compact?' compact-recovery':'')+'"><div class="recovery-summary"><span>可恢复耐久</span><b>'+
    e(number(r.heal_potential))+'</b>'+(indicator?'<small>'+e(indicator)+'</small>':'')+'</div>'+
    (!compact&&breakDown?'<dl class="recovery-breakdown" aria-label="各类损伤恢复率">'+breakDown+'</dl>':'')+'</div>';
}
function shipShells(c){
  return c?.kind==='ship'&&Array.isArray(c.shell_types)?c.shell_types.filter(shell=>Object.hasOwn(shellInfo,shell)):[];
}
function usableShells(c,actions){
  return shipShells(c).filter(shell=>actions.some(a=>a.type==='attack'&&a.card===c.uid&&a.shell===shell));
}
function loadedShell(c,shells){
  const choice=shellChoices.get(c?.uid);
  return shells.includes(choice)?choice:shells[0];
}
function shellTooltip(shell){
  const info=shellInfo[shell];
  return shell+' · '+info.name+'。'+info.tip;
}
function shellBadge(shell){
  return '<span class="shell-badge" data-shell="'+shell+'" title="'+e(shellTooltip(shell))+'">'+shell+'</span>';
}
function shellReadout(c,compact=false){
  const shells=shipShells(c);
  const caliber=Number.isFinite(c.gun_caliber)&&c.gun_caliber>0?c.gun_caliber+' mm':'';
  if(c.kind!=='ship'||!caliber&&!shells.length)return '';
  return '<div class="shell-readout"><span>主炮'+(caliber?' <b>'+e(caliber)+'</b>':'')+'</span>'+
    (shells.length?'<ul aria-label="可用弹种">'+shells.map(shell=>'<li>'+shellBadge(shell)+
      (compact?'':e(shellInfo[shell].name))+'</li>').join('')+'</ul>':'')+'</div>';
}
function shellSelector(shells,current){
  return '<div class="shell-selector" role="group" aria-label="主炮弹种"><span>主炮弹种</span><div class="shell-options">'+
    shells.map(shell=>'<button type="button" data-shell-pick="'+shell+'" data-shell="'+shell+'" aria-pressed="'+
      (shell===current)+'" aria-label="'+e(shell+' '+shellInfo[shell].name)+'" title="'+e(shellTooltip(shell))+'">'+shell+'</button>').join('')+'</div></div>';
}
function combatReadout(c,compact=false){
  const p=c.combat_profile;
  if(c.kind!=='ship'||!p)return '';
  const unit=(value,suffix)=>Number.isFinite(value)?value+' '+suffix:'';
  const style=Object.hasOwn(accuracyStyles,p.accuracy_style)?accuracyStyles[p.accuracy_style]:null;
  const battery=Object.entries(p.batteries||{}).sort((a,b)=>b[1].dpm-a[1].dpm);
  const numbers=n=>Math.round(n).toLocaleString('zh-CN');
  const rarityRows=compact?[]:[
    ['稀有度命中',c.rarity_accuracy_bonus],
    ['稀有度闪避',c.rarity_evasion_bonus]
  ].filter(([,value])=>Number.isFinite(value))
    .map(([label,value])=>[label,null,'+'+Math.round(value*100)+' 个百分点']);
  const rows=[
    ['满隐蔽',p.concealment,Number.isFinite(p.detect_km)?p.detect_km.toFixed(1)+' km':''],
    ...(c.visibility?[['当前目视距离',null,c.visibility.range_km.toFixed(1)+' km'+
      (c.visibility.fire_bonus_km?' · 火灾 +'+c.visibility.fire_bonus_km+' km':'')],
      ['侦察状态',null,(c.visibility.detected?'已点亮':'未发现')+
      (c.visibility.bloom_turns?' · 开火暴露':'')]]:[]),
    ['航速',p.speed,unit(p.speed_knots,'节')],
    ['机动',p.maneuver,[unit(p.turning_radius_m,'m'),unit(p.rudder_s,'s')].filter(Boolean).join(' / ')],
    ...rarityRows,
    ['舰中防雷',null,Number.isFinite(p.torpedo_protection_pct)?p.torpedo_protection_pct+'%':'资料待核'],
    ['散布',p.accuracy,[unit(p.dispersion_10km_m,'m / 10 km'),unit(p.dispersion_15km_m,'m / 15 km'),
      Number.isFinite(p.sigma)?'σ '+p.sigma:''].filter(Boolean).join(' · '),style],
    ['主炮射程',null,Number.isFinite(p.main_range_km)?p.main_range_km.toFixed(1)+' km':''],
    ['主炮装填',null,Number.isFinite(p.gun_reload_s)?p.gun_reload_s+' 秒 / '+p.gun_reload_turns+' 格':''],
    ['主炮 DPM',null,battery.length?battery[0][0]+' '+numbers(battery[0][1].dpm):
      p.main_gun_status==='not_fitted'?'未装主炮':'无可核验炮组'],
    ...(battery.length?[['齐射基值',null,p.salvo_power+' 点']]:[]),
    ...(!compact?battery.map(([shell,b])=>[shell+' 原舰',null,b.barrels+' 管 · 齐射 '+numbers(b.salvo_alpha)+' · 每分钟 '+numbers(b.dpm)]):[]),
    ...(p.ordnance_bonus?[['舰装火力',null,'+'+p.ordnance_bonus+' · 航空主目标、单路鱼雷、副炮或反潜']]:[])
  ];
  if(rows.every(([, ,v])=>!v))return '';
  return '<dl class="combat-readout'+(compact?' compact-facts':'')+'" aria-label="舰船战术属性">'+
    rows.map(([name,level,value,band])=>'<div'+(band?' title="'+e(band.tip)+'"':'')+'><dt>'+name+'</dt><dd>'+
      e(band?(compact?band.compact:band.label):compact&&value?value:level&&value?combatNames[level]||'—':value||'—')+
      (!compact&&level&&value?'<small>'+e(value)+'</small>':'')+'</dd></div>').join('')+'</dl>';
}
function statusCaption(status,card){
  const cell=card.radar_contact_cell;
  return status.key==='radar_lock'&&cell?status.name+' · '+DuelSectors.name(cell.sector)+' '+(cell.lane+1)+' 号位':status.name;
}
function tacticalFlags(c){
  const active=(c.statuses||[]).filter(status=>tacticalStatuses.has(status.key));
  if(!active.length)return '';
  return '<div class="tactical-flags" aria-label="战术状态">'+active.map(status=>
    '<span data-tactical-status="'+e(status.key)+'" title="'+e(status.text)+'">'+e(status.name)+'</span>').join('')+'</div>';
}
function armorReadout(c){
  const armor=c.armor_profile;
  if(c.kind!=='ship'||!armor)return '';
  const zones=Object.entries(armorZones).filter(([zone])=>zone!=='citadel'||!['DD','SS'].includes(c.ship_class));
  if(!zones.some(([zone])=>Number.isFinite(armor[zone+'_mm'])))return '';
  const rows=zones.map(([zone,label])=>{
    const thickness=armor[zone+'_mm'];
    const value=Number.isFinite(thickness)?thickness+' mm':armor.absent_zones?.includes(zone)?'无独立部位':'待核';
    return '<div><dt>'+label+'</dt><dd>'+e(value)+'</dd></div>';
  });
  return '<div class="armor-readout"><span>原舰装甲</span><dl aria-label="原舰装甲">'+rows.join('')+'</dl></div>';
}
function armorNote(p){
  if(!Object.hasOwn(armorZones,p.armor_zone))return '';
  const first=armorZones[p.primary_zone];
  return (first?first+' → ':'')+armorZones[p.armor_zone]+(Number.isFinite(p.armor_mm)?' '+p.armor_mm+' mm':'待核');
}
function gunArmorEvidence(p,shell){
  const plate=armorNote(p);
  if(!plate)return '';
  const lines=[plate];
  if(Number.isFinite(p.penetration_mm))lines.push((p.penetration_estimated?'估算穿深 ':'穿深 ')+p.penetration_mm+' mm');
  if(Number.isFinite(p.angle_deg))lines.push('入射 '+p.angle_deg+'°');
  if(Number.isFinite(p.ricochet_start_deg)&&Number.isFinite(p.ricochet_always_deg)){
    lines.push('起跳 '+p.ricochet_start_deg+'°／必跳 '+p.ricochet_always_deg+'°');
    lines.push('命中后跳弹 '+DuelTorpedoes.percent(p.ricochet_chance));
  }else if(shell==='HE')lines.push('HE 免跳弹');
  return lines.join(' · ');
}
function aaNote(c){
  if(c.kind!=='ship')return '';
  let text='原舰防空配备待核，此舰暂不累加航空暴露。';
  if(c.aa===0)text='原舰装配中没有有效的防空火力圈。';
  else if(c.aa>0)text='原舰防空火力指数 '+c.aa_native_index+'，最远作用距离 '+c.aa_range_km+
    ' 公里。攻击本舰的中队暴露增加 '+c.aa+'，每满 4 点额外损失 1 战备。';
  return '<p class="native-aa-note">'+e(text)+'</p>';
}
function cardProse(c,interactive=true){
  const sig=signatureOf(c);
  if(!c.text||(sig&&c.text===sig.name+'：'+sig.text))return '';
  return '<p class="printed-rule">'+DuelTerms.render(c.text,c.kind==='ship'?c.name:'',interactive)+'</p>';
}
const stockWear='<span class="stock-wear" aria-hidden="true"></span>';
function archiveSlip(c){
  const p=c.combat_profile||{};
  if(c.kind!=='ship')return '<span class="archive-slip"><span class="slip-caption">'+e(names[c.kind])+
    '</span><span class="slip-rule">'+DuelTerms.render(c.text,'',false)+'</span></span>';
  const facts=[['防空',c.aa_effective??c.aa,''],['射程',p.main_range_km,'km'],['满隐蔽',p.detect_km,'km'],
    ['航速',p.speed_knots,'节'],['装填',p.gun_reload_s??p.reload_s,'s']];
  const entries=facts.filter(([,value])=>Number.isFinite(value)).map(([name,value,unit])=>
    '<span><small>'+name+'</small><b>'+e(Number(value.toFixed(1)))+' <i>'+unit+'</i></b></span>');
  if(!entries.length)return '';
  return '<span class="archive-slip"><span class="slip-figures">'+entries.join('')+'</span></span>';
}
function equipmentGroups(c, items, draw, compact=false){
  if(c.ship_class!=='CV')return items.map(draw).join('');
  const groups = new Map();
  for(const a of items){
    const group=a.key==='signature'?'signature':a.scope==='squadron'?a.squadron:'hull';
    if(!groups.has(group))groups.set(group,[]);
    groups.get(group).push(a);
  }
  const airKeys=[...groups.keys()].filter(k=>k!=='hull'&&k!=='signature');
  const wings=c.squadrons||[],active=wings.find(w=>w.active)?.key;
  const selectedWing=airKeys.includes(inspectedWings.get(c.uid))?inspectedWings.get(c.uid):airKeys.includes(active)?active:airKeys[0];
  function group(key){
    const abilities=groups.get(key);if(!abilities)return '';
    const wing=wings.find(w=>w.key===key);
    const name=key==='hull'?'母舰装备':key==='signature'?'专属战法':abilities[0].squadron_label||'航空中队';
    const ready=wing&&Number.isFinite(wing.readiness)?' · 战备 '+wing.readiness+'/'+wing.max_readiness+(wing.flown?' · 已出击':''):'';
    const header=e(name+ready);
    if(!compact&&wing)return '<details class="kit-scope wing-fold" '+(selectedWing===key?'open':'')+'><summary class="scope-tab">'+header+'</summary>'+abilities.map(draw).join('')+'</details>';
    return '<div class="kit-scope '+(compact?'rail-scope':'')+'"><span class="scope-tab">'+header+'</span>'+abilities.map(draw).join('')+'</div>';
  }
  const selector=compact&&airKeys.length>1?'<label class="wing-select">航空中队<select data-wing-choice="'+e(c.uid)+'" aria-label="切换中队装备">'+airKeys.map(k=>'<option value="'+e(k)+'" '+(k===selectedWing?'selected':'')+'>'+e(groups.get(k)[0].squadron_label||k)+'</option>').join('')+'</select></label>':'';
  return group('hull')+selector+(compact?group(selectedWing):airKeys.map(group).join(''))+group('signature');
}
// Persistent effects follow the visible card state, including after joining a room mid-turn.
const shipEffectKeys={
  smoke:'fog',fuel_smoke:'fog',creeping_smoke:'fog',short_smoke:'fog',
  radar_lock:'radar',radar_emitting:'radar',hydro_emitting:'sonar',hydro:'sonar',hydrophone_contact:'sonar',sonar_ping:'sonar',sub_detected:'sonar',
  engine_boost:'wake',swift_maneuver:'wake',evading:'wake',dive:'depth',periscope:'depth',
  air_cover:'patrol',auxiliary_aa:'patrol',precision_spotter:'patrol',timed_spotter:'patrol',
  timed_heal:'repair',achievement_fire:'fire',flooding:'flood',timed_gun_reload:'loader',burst:'loader',
  combat_instruction_active:'command',signature_boost:'command',merit_boost:'command',boosted:'command'
};
function persistentShipEffects(c,statuses){
  const effects=new Set(statuses.map(status=>shipEffectKeys[status.key]).filter(Boolean));
  if(c.smoke_cover)effects.add('fog');
  if(!effects.size)return '';
  const layer=kind=>'<span class="ship-fx-'+kind+'"><i></i><i></i><i></i></span>';
  const waterline=['fire','flood','wake'].filter(kind=>effects.has(kind));
  const nativeHull=waterline.length&&art(c);
  let hullLayers='';
  if(nativeHull){
    waterline.forEach(kind=>effects.delete(kind));
    // Match the contained, cropped hull photograph. Its beam and height vary by ship.
    hullLayers='<span class="hull-fx-box"><span class="hull-fx-anchor"><img alt="" src="'+e(nativeHull)+'">'+
      waterline.map(layer).join('')+'</span></span>';
  }
  return '<span class="ship-fx" aria-hidden="true">'+hullLayers+Array.from(effects,layer).join('')+'</span>';
}
function visibleRoute(uid){
  for(const side of view?.conquest?.routes||[]){
    const route=side.find(ship=>ship.uid===uid);
    if(route)return route;
  }
  return null;
}
function cardHtml(c, where, extra=''){
  const onBoard=where==='board',route=onBoard?visibleRoute(c.uid):null,already=where==='hand'&&isDeploymentLocked(c);
  const status=already?(c.off_board?'撤回锁定':'回合锁定'):c.off_board?'撤回待部署':c.guard?'掩护':
    c.in_transit?(Number.isInteger(route?.eta)?'转场中 · '+route.eta+' 段':'转场中'):
    c.in_reserve?'隐蔽待命':route?(route.arrived?'驻守 '+route.point:'转点中'):onBoard?(c.ready?'待命':'未就绪'):names[c.kind];
  const cost = Number(c.cost) || 0;
  const code=c.kind==='ship'?'X '+(classes[c.ship_class]||c.ship_class||'舰船'):c.kind==='achievement'?'成就':c.kind==='reaction'?'REACT':'ORDER';
  const delta=Number.isFinite(c.base_attack)?c.attack-c.base_attack:0;
  const attackState=delta>0?' raised':delta<0?' lowered':'';
  const noBattery=c.kind==='ship'&&c.combat_profile?.main_gun_status&&c.combat_profile.main_gun_status!=='verified';
  const attackTip=noBattery?'本舰无可用常规主炮；可选舰装见行动栏':delta?'基础火力 '+c.base_attack+'，当前 '+c.attack:'当前火力 '+c.attack;
  const stats=c.kind==='ship'?'<b class="attack'+attackState+'" title="'+e(attackTip)+'">⚔ '+(noBattery?'—':e(c.attack))+'</b><i>'+e(noBattery&&onBoard&&status==='未就绪'?'舰装作战':status)+'</i><b class="hp '+(c.hp<c.max_hp?'wounded':'')+'">♥ '+e(c.hp)+'</b>':'<i class="kind-only">'+e(names[c.kind])+'</i>';
  const sig=signatureOf(c),descriptor=c.kind==='ship'?[classes[c.ship_class],sig?.name].filter(Boolean).join(' · '):c.text;
  const abilities=c.abilities||[],statuses=c.statuses||[];
  let tokens=abilities.map(a=>equipmentBadge(a,c));
  if(c.ship_class==='CV'&&abilities.some(a=>a.scope==='squadron')){
    const wings=c.squadrons||[],air=abilities.filter(a=>a.scope==='squadron');
    tokens=abilities.filter(a=>a.scope!=='squadron').map(a=>equipmentBadge(a,c));
    tokens.unshift('<span class="equip-badge wing-count" title="'+e(air.map(a=>a.name).join(' / '))+'">'+DuelAbilityArt.nativeIcon('fighter_he')+(wings.length||new Set(air.map(a=>a.squadron)).size)+'</span>');
  }
  const stateKeys=statuses.map(s=>s.key).join(' ');
  const orderedStatus=[...statuses.filter(s=>tacticalStatuses.has(s.key)),...statuses.filter(s=>!tacticalStatuses.has(s.key))];
  const badges=[...orderedStatus.slice(0,2).map(s=>'<span class="status-badge" data-tactical-status="'+e(s.key)+'" title="'+e(statusCaption(s,c)+'。'+s.text)+'">'+e(s.name)+'</span>'),
    ...(orderedStatus.length>2?['<span class="status-badge" title="'+e(orderedStatus.slice(2).map(s=>s.name).join(' / '))+'">+'+(orderedStatus.length-2)+'</span>']:[]),...tokens].join('');
  const ranked=c.kind==='ship'||c.kind==='achievement';
  const label=c.name+(ranked?'，'+(grade[c.rarity]||'普通')+names[c.kind]:'')+'，'+cardCostUnit(c)+' '+cost;
  return '<button type="button" class="card '+(onBoard?'board-card':where==='hand'?'hand-card':'')+' '+extra+(already?' deploy-locked':'')+
    '" data-uid="'+e(c.uid)+'" data-state="'+e(stateKeys)+'" data-class="'+e(c.ship_class)+'" '+rarityAttrs(c)+' aria-label="'+e(label)+
    (c.kind==='ship'?'，火力 '+e(c.attack)+'，耐久 '+e(c.hp):'')+(already?'，同舰本回合不可再次部署':'')+'">'+
    stockWear+rankRibbon(c)+(c.kind==='ship'?'<span class="dossier-frame" aria-hidden="true"></span>':'')+
    '<span class="c-art'+artClass(c)+'" style="'+e(artStyle(c))+'">'+artMark(c)+
    (onBoard||c.off_board?persistentShipEffects(c,statuses):'')+'</span><span class="foil-layer" aria-hidden="true"></span>'+
    '<span class="cost">'+cost+'<small>'+cardCostUnit(c)+'</small></span><span class="code">'+
    '<span class="code-caption">'+e(code)+'</span></span><span class="card-badges">'+badges+'</span><span class="c-main"><strong title="'+
    e(c.name)+'">'+e(c.name)+'</strong><small title="'+e(descriptor)+'">'+(c.kind==='ship'?e(descriptor):DuelTerms.render(descriptor,'',false))+'</small></span><span class="c-bar">'+stats+'</span></button>';
}
function nameOf(uid){return uid==='flagship'?'对方旗舰':cardByUid(uid)?.name||'目标舰';}
function torpedoSavings(ev){
  return [['防雷',ev.torpedo_protection_saved],['水听',ev.torpedo_hydro_saved],['空中掩护',ev.torpedo_air_cover_saved]]
    .filter(([,n])=>n>0).map(([kind,n])=>kind+'抵消 '+n+' 点');
}
function eventText(ev,detail=false){
  if(ev.type==='torpedo_contact')return '鱼雷命中未发现的敌舰 · 实际伤害 '+ev.amount;
  if(ev.type==='air_patrol'){
    const mine=ev.seat===seat, destination=ev.sector==='home'?(mine?'敌方本阵':'我方本阵'):ev.sector+' 点';
    return (mine?'我方':'敌方')+'中队前往'+destination+'侦察';
  }
  const value=String(ev.text||'');
  if(ev.type==='hit'||ev.type==='torpedo_evaded'){
    const kind=ev.air_torpedo?'航空鱼雷':ev.impact==='torpedo'?'鱼雷':ev.point?ev.point+' 点接敌':ev.retaliation?'还击':
      ev.impact==='cannon'?'炮击':'攻击';
    let result=value;
    if(ev.type==='hit'&&ev.missed)result=value.replace(/承受 \d+ 点伤害$/,ev.evaded?'机动避开'+kind:'未被'+kind+'命中');
    else if(Number.isFinite(ev.actual_damage)&&ev.actual_damage!==ev.amount)
      result=value.replace(/承受 \d+ 点伤害$/,'实际损失 '+ev.actual_damage+' 点耐久');
    if(!detail)return result;
    const angle=Number.isFinite(ev.torpedo_aspect_deg)?'入射 '+ev.torpedo_aspect_deg+'°':'';
    const chance=ev.hit_chance??ev.torpedo_hit_chance;
    const gun=ev.impact==='cannon'&&!ev.missed&&ev.shell;
    return [result,ev.missed||ev.type==='torpedo_evaded'?'':ev.point||ev.retaliation||ev.air_torpedo?kind:'',
      Number.isFinite(chance)?'命中率 '+DuelTorpedoes.percent(chance):'',DuelTorpedoes.accuracyText(ev),
      gun?gunArmorEvidence(ev,ev.shell):'',gun?shellEffects[ev.shell_effect]:'',
      DuelTorpedoes.protectionText(ev),angle,...torpedoSavings(ev)].filter(Boolean).join(' · ');
  }
  return ev.type==='conquest'?value.replace(/蓝方|红方/g, side=>((side==='蓝方'?0:1)===seat?'我方':'敌方')):value;
}
let dispatchPoint='';
function actionOptions(){
  const legal=$active();
  if(intent==='end')return legal.filter(a=>a.type==='end'&&a.guard);
  if(intent==='contest')return legal.filter(a=>a.type==='end'&&a.contest&&a.point===dispatchPoint);
  if(intent==='prepare')return legal.filter(a=>a.type==='end'&&a.prepare);
  if(intent==='withdraw')return legal.filter(a=>a.type==='withdraw');
  if(intent==='react')return legal.filter(a=>a.type==='react');
  if(intent==='reposition')return legal.filter(a=>a.type==='reposition'&&a.card===selected&&
    (!DuelSectors.enabled()||cardByUid(selected)?.sector===DuelSectors.here()));
  if(intent.startsWith('ability:'))return legal.filter(a=>a.card===selected&&a.type==='ability'&&a.ability===intent.slice(8)&&
    (intent!=='ability:torpedo'||!DuelSectors.enabled()||a.sector===DuelSectors.here()));
  if(!selected)return [];
  const c=cardByUid(selected), actions=legal.filter(a=>a.card===selected&&!['ability','reposition','withdraw'].includes(a.type));
  if(!shipShells(c).length)return actions.filter(a=>a.type!=='attack'||!a.shell);
  const current=loadedShell(c,usableShells(c,actions));
  return actions.filter(a=>a.type!=='attack'||Boolean(current)&&a.shell===current);
}
function applicableTarget(id){
  const field={end:'guard',contest:'contest',prepare:'prepare',withdraw:'card'}[intent]||'target';
  return actionOptions().find(a=>a[field]===id);
}
function hud(p,owner){
  const mine=owner===seat, label=mine?'我方旗舰':'敌方旗舰';
  const captain=state.names?.[owner]||(mine?'我方指挥部':state.mode==='solo'?'演习舰队':'对方指挥部');
  const maxHp=p.max_hp??18,hull=Math.max(0,Math.min(maxHp,Number(p.hp)||0));
  const guard=p.flagship_lost?'<span class="flag-guard disrupted">失联</span>':
    p.board.some(c=>c.guard)?'<span class="flag-guard">掩护中</span>':
    p.flagship_exposed===false?'<span class="flag-guard">坐标隐蔽</span>':'';
  const cap=p.command_cap??view.command_cap??Math.max(...view.players.map(player=>player.max_energy));
  const pips=Array.from({length:cap},(_,i)=>'<i class="'+(i<p.energy?'filled':i<p.max_energy?'capacity':'')+'"></i>').join('');
  const counter=(title,value,channel='')=>'<div class="flag-counter '+channel+'"><dt>'+title+'</dt><dd>'+e(value)+'</dd></div>';
  const info=mine?'<button class="fleet-info-btn" type="button" data-fleet-summary aria-haspopup="dialog">舰队详情 <span aria-hidden="true">↗</span></button>':'';
  const tile=state.avatars?.[owner];
  const insignia=typeof tile==='string'&&tile.startsWith('data:image/png;base64,')?tile:'folio_art/anchor-avatar.webp';
  return '<div class="flag-identity"><span class="flag-insignia" aria-hidden="true"><img class="flag-avatar" alt="" src="'+e(insignia)+'"></span>'+
    '<div class="flag-captain"><span>'+label+guard+'</span><strong title="'+e(captain)+'">'+e(captain)+'</strong></div></div>'+
    '<div class="flag-health" data-critical="'+(hull<=maxHp*.3)+'"><span class="flag-health-label">旗舰耐久</span><strong>'+e(hull)+
    '<small> / '+e(maxHp)+'</small></strong><span class="flag-health-meter" aria-hidden="true"><i style="--hull-fill:'+hull/maxHp*100+'%"></i></span></div>'+
    '<dl class="flag-stocks"><div class="flag-counter flag-command" title="本回合可用 '+e(p.energy)+' / '+e(p.max_energy)+'，整局指挥上限 '+e(cap)+'"><dt>指挥'+(p.command_penalty?' −'+e(p.command_penalty):'')+'</dt><dd>'+e(p.energy)+'<small> / '+e(p.max_energy)+
    '</small><span class="flag-command-pips" aria-hidden="true">'+pips+'</span></dd></div>'+
    counter('储备',p.reserve,'flag-reserve')+counter('手牌',p.hand_count)+counter(p.supply_delayed?'补给延迟':'牌库',p.deck_count)+'</dl>'+info;
}
function renderRow(p, isMine){
  const legal=$active(), options=actionOptions();
  const torpedo=intent==='ability:torpedo'&&cardByUid(selected)?.abilities?.find(a=>a.key==='torpedo');
  const hulls=DuelSectors.lanes(p.board);
  const lanes=fleetLanes(),firstFree=lanes.find(lane=>!hulls.some(c=>c.lane===lane));
  const side=isMine?'mine':'enemy', owner=isMine?seat:1-seat, waves=torpedoWaves();
  return lanes.map(lane=>{
    const contacts=hulls.filter((c,index)=>(Number.isInteger(c.lane)?c.lane:index)===lane);
    const c=contacts.find(card=>!card.in_transit)||contacts[0];
    const marker=DuelSmoke.slot(owner,lane,c)+DuelTorpedoes.laneControl(side,lane,c,intent,options,torpedo)+DuelTorpedoes.laneAlert(waves,owner,lane,seat);
    const identity=' data-slot="'+lane+'" data-board-side="'+side+'"';
    if(!c){
      const deploy=isMine&&(!DuelSectors.enabled()||DuelSectors.here()==='home')&&lane===firstFree&&options.some(a=>a.type==='play'&&!a.target)&&cardByUid(selected)?.kind==='ship';
      const fog=!isMine&&DuelSectors.enabled()?'<span class="sector-contact">'+(DuelSectors.here()==='home'?'隐蔽泊位':'未见接触')+'</span>':'';
      return '<div class="slot empty'+(deploy?' deployable':'')+'"'+identity+' data-empty="'+(deploy?'mine':'inactive')+'">'+fog+marker+'</div>';
    }
    if(!isMine&&contacts.length>1){
      const ships=contacts.map(ship=>{
        const disposition=ship.in_transit?'航行中':'驻守';
        return '<button type="button" class="traffic-contact board-card enemy-card'+(applicableTarget(ship.uid)?' targetable':'')+
          '" data-uid="'+e(ship.uid)+'" aria-label="'+e(disposition+' · '+ship.name)+'">'+
          '<span>'+e(disposition)+'</span><b>'+e(ship.name)+'</b><small>♥ '+e(ship.hp)+'</small></button>';
      }).join('');
      return '<div class="slot occupied lane-traffic"'+identity+'><div class="traffic-manifest"><strong>'+
        (lane+1)+' 号位 · 目视接触</strong>'+ships+'</div>'+marker+'</div>';
    }
    if(c.hidden){
      const bearing=c.bearing&&c.contact_id;
      const aim=bearing&&applicableTarget(bearing);
      const label=bearing?'水听方位':'未发现';
      return '<div class="slot occupied"'+identity+'><button type="button" class="unspotted-card'+(aim?' targetable':'')+
        '" data-contact-lane="'+lane+'"'+(bearing?' data-bearing="'+e(bearing)+'"':'')+
        ' aria-label="敌方 '+(lane+1)+' 号位 · '+label+'"><span>'+label+'</span></button>'+marker+'</div>';
    }
    const cls=[isMine?'':'enemy-card',c.guard?'guarding':'',c.statuses?.some(s=>/smoke/.test(s.key))?'is-smoked':'',isMine&&legal.some(a=>a.type==='attack'&&a.card===c.uid)?'ready':'',applicableTarget(c.uid)?'targetable':'',selected===c.uid?'selected':''].join(' ');
    return '<div class="slot occupied"'+identity+'>'+cardHtml(c,'board',cls)+marker+'</div>';
  }).join('');
}
function renderTorpedoTrack(){
  const track=byId('torpedoTrack');
  const html=DuelTorpedoes.renderTrack(torpedoWaves(),seat);
  if(track.innerHTML!==html)track.innerHTML=html;
  track.hidden=!html;
  positionBattleRail();
}
function unlocatedCount(board){
  return board.filter(c=>c.hidden&&!Number.isInteger(c.lane)).length;
}
function renderUnlocatedFleet(){
  // An unlocated contact is public across the table, but belongs to no known berth.
  const count=DuelSectors.enabled()?unlocatedCount(enemy().board):0;
  const rack=byId('unlocatedFleet');
  rack.hidden=!count;
  if(!count)return;
  byId('unlocatedCount').textContent=count;
  const backs=rack.querySelectorAll('.unlocated-back');
  backs.forEach((back,i)=>{back.hidden=backs.length-i>count;});
}
function turnContactCards(previous){
  if(reducedFx()||!previous)return;
  const side=1-seat;
  const oldBoard=previous.players[side].board,nowBoard=view.players[side].board;
  const earlier=new Map(DuelSectors.lanes(oldBoard).map(c=>[c.lane,c]));
  const resolved=DuelSectors.enabled()&&unlocatedCount(oldBoard)>unlocatedCount(nowBoard);
  for(const current of DuelSectors.lanes(view.players[side].board)){
    const before=earlier.get(current.lane);
    const revealed=resolved&&current.uid&&!oldBoard.some(c=>c.uid===current.uid);
    if(!revealed&&(!before||Boolean(before.hidden)===Boolean(current.hidden)))continue;
    const slot=byId('enemyRow').querySelector('[data-slot="'+current.lane+'"]');
    const plate=current.uid?slot?.querySelector('[data-uid="'+CSS.escape(current.uid)+'"]'):slot?.querySelector('.unspotted-card');
    if(!plate)continue;
    const mount=plate.classList.contains('traffic-contact')?plate:slot;
    const cover=document.createElement('span');
    cover.className=current.hidden?'contact-turn blank-print':'contact-turn';
    cover.setAttribute('aria-hidden','true');mount.append(cover);
    const turn=cover.animate([{transform:'perspective(600px) rotateY(0deg)'},{transform:'perspective(600px) rotateY(90deg)'}],
      {duration:135,easing:'ease-in',fill:'both'});
    turn.finished.then(()=>cover.remove(),()=>cover.remove());
    plate.animate([{opacity:0,transform:'perspective(600px) rotateY(-90deg)'},{opacity:1,offset:.22},
      {opacity:1,transform:'none'}],{duration:180,delay:125,easing:'ease-out',fill:'backwards'});
  }
}
function positionBattleRail(){
  const track=byId('torpedoTrack'),chart=byId('chartHud'),inspect=byId('inspect');
  const lower=chart.hidden?0:chart.offsetTop+chart.offsetHeight+9;
  let railBottom=lower;
  if(!track.hidden){
    const compact=world.classList.contains('compact');
    const top=Math.max(compact?225:240,lower);
    track.style.top=top+'px';
    const limit=compact?120:Math.min(109,document.querySelector('.left-rail').offsetTop-top-8);
    track.style.maxHeight=Math.max(50,limit)+'px';
    railBottom=top+track.offsetHeight+9;
  }
  if(chart.hidden)inspect.style.removeProperty('--inspect-top');
  else inspect.style.setProperty('--inspect-top',railBottom+'px');
}
function renderHand(){
  const p=my(), legal=$active(), count=p.hand.length;
  const available=world.classList.contains('compact')?830:1020;
  const overlap=Math.max(9,145-(available-145)/Math.max(1,count-1));
  byId('handCount').textContent=count+' 张';
  byId('hand').innerHTML=p.hand.map((c,index)=>{
    const pos=count===1?0:(index-(count-1)/2)/Math.max(2,(count-1)/2);
    const allowed=watching()||legal.some(a=>a.card===c.uid);
    return cardHtml(c,'hand',(allowed?'affordable':'unavailable')+(selected===c.uid?' selected':'')).replace('type="button"',
      'type="button" style="--arc:'+String(pos*6)+'deg;--arc-y:'+String(Math.abs(pos)*9)+'px;--stack:'+String(index+1)+';--overlap:-'+overlap+'px"');
  }).join('');
}
function actionButton(label, cmd, secondary=false, reaction=false, disabled=false, missingCost=0){
  return '<button type="button" class="battle-button '+(secondary?'secondary ':'')+(reaction?'reaction':'')+
    '" data-cmd="'+cmd+'"'+(disabled?' disabled':missingCost?' aria-disabled="true" data-short-command="true"':'')+'>'+e(label)+'</button>';
}
const withdrawalCost=c=>c.withdraw_cost??Math.ceil(c.cost/2);
function withdrawalPrice(c){
  const cost=withdrawalCost(c);
  return cost===0?'免费':cost+' 指挥';
}
function withdrawalOptions(actions){
  return '<div class="contest-list withdrawal-list">'+actions.map(action=>{
    const c=cardByUid(action.card);
    if(!c)return '';
    return '<button type="button" data-withdraw-ship="'+e(c.uid)+'">'+e(c.name)+' <b>'+e(withdrawalPrice(c))+'</b></button>';
  }).join('')+'</div>';
}
function dispatchChoices(legal){
  const choices=legal.filter(a=>a.type==='end'&&a.contest);
  if(!DuelSectors.enabled()||view.phase!=='main'||view.actor!==seat||view.lesson&&view.lesson.step!=='battle')return choices;
  for(const [uid,routes] of Object.entries(view.conquest.dispatch_cost||{})){
    for(const [point,cost] of Object.entries(routes)){
      if(cost>my().energy)choices.push({type:'end',contest:uid,point,short:true});
    }
  }
  return choices;
}
function voyagePrice(amount){
  return amount===0?'免费':amount+' 指挥';
}
function dispatchDestinations(points,orders){
  const destinations=new Set(orders.filter(a=>a.type==='end'&&a.contest).map(a=>a.point));
  return '<div class="dispatch-tabs" role="group" aria-label="调遣目的地">'+points.filter(p=>destinations.has(p.name)).map(p=>{
    const home=p.name==='home',owner=home?'返港':siteOwner(p.owner);
    return '<button type="button" data-dispatch-point="'+e(p.name)+'" aria-pressed="'+(dispatchPoint===p.name)+
      '" aria-label="'+e(DuelSectors.name(p.name)+'，'+owner+(p.disputed?'，争夺中':''))+'"><b>'+e(home?'待命区':p.name)+'</b>'+
      (home?'':'<small>'+e(owner)+(p.disputed?'<span>争夺中</span>':'')+'</small>')+'</button>';
  }).join('')+'</div>';
}
function dispatchRoster(chart,point,orders){
  const routes=chart.routes?.[seat]||[],assigned=routes.filter(r=>r.point===point.name);
  const cards=orders.map(order=>{
    const ship=cardByUid(order.contest),hull=art(ship),route=routes.find(r=>r.uid===ship.uid);
    const eta=chart.dispatch_eta?.[ship.uid]?.[point.name];
    const fee=chart.dispatch_cost?.[ship.uid]?.[point.name];
    const movement=point.name==='home'?'返港':ship.sector==='home'?'出航':'转点';
    const weight=point.weight_by_class?.[ship.ship_class];
    const bonus=Number(ship.statuses?.some(s=>s.key==='contest_bonus')||false);
    const origin=route?(route.arrived?'驻守 ':'原航向 ')+DuelSectors.name(route.point):'';
    return '<button type="button" class="dispatch-ship" data-contest-ship="'+e(ship.uid)+'" aria-describedby="actionReadout"'+
      (order.short?' aria-disabled="true" data-short-command="true"':'')+'>'+
      '<span class="dispatch-hull" aria-hidden="true">'+(hull?'<img src="'+e(hull)+'" alt="" draggable="false">':e(ship.ship_class))+'</span>'+
      '<span class="dispatch-identity"><b>'+e(ship.name)+'</b><small><span>'+e(classes[ship.ship_class]||ship.ship_class)+'</span>'+
      (origin?'<span>'+e(origin)+'</span>':'')+'</small></span><span class="dispatch-arrow" aria-hidden="true"></span>'+
      '<span class="dispatch-measures">'+(Number.isFinite(fee)?'<span>'+movement+' <b>'+e(voyagePrice(fee))+'</b></span>':'')+'<span>预计 <b>'+e(Number.isFinite(eta)?eta:'—')+'</b> 航段</span>'+
      (order.short?'<span>还差 <b>'+e(fee-my().energy)+'</b> 指挥</span>':'')+
      (point.name==='home'?'':'<span>争点权重 <b>'+e(Number.isFinite(weight)?weight+bonus:'—')+'</b></span>')+'</span></button>';
  }).join('');
  const stationed=assigned.map(r=>'<span>'+e(r.name)+' · '+(r.arrived?'已驻守':'在途，余 '+e(r.eta)+' 航段')+'</span>').join('');
  const destination=DuelSectors.name(point.name);
  return '<div class="dispatch-roster" role="group" aria-label="调往 '+e(destination)+'的舰船">'+
    '<div class="dispatch-heading"><b>调往 '+e(destination)+'</b><span>'+orders.filter(a=>!a.short).length+' 艘可选</span></div>'+
    (stationed?'<div class="dispatch-assigned">'+stationed+'</div>':'')+cards+'</div>';
}
function trapRow(trap, mine){
  const label=(mine?'我方':'对手')+'反应位';
  const owner=mine?seat:1-seat;
  if(trap?.uid&&!trap.hidden){
    const artwork=art(trap);
    return '<button type="button" class="trap-card" data-trap-seat="'+owner+'" data-inspect="'+e(trap.uid)+'" aria-label="'+e(label+' · 检视'+trap.name)+'"><span class="trap-thumb" aria-hidden="true" style="background-image:url('+artwork+')"></span><span>'+label+'<br><b>'+e(trap.name)+'</b></span></button>';
  }
  return '<div data-trap-seat="'+owner+'" class="trap-card '+(trap?'':'empty')+'"><i class="'+(trap?'sealed-back':'')+'" aria-hidden="true">◇</i><span>'+label+'<br><b>'+(trap?'已盖伏牌':'空')+'</b></span></div>';
}
function renderRail(){
  const options=actionOptions(),legal=$active();
  let title,copy='',buttons='';
  if(watching()){
    title=seatTitle(seat)+'观测台';
    const captain=state.names?.[view.actor]||seatTitle(view.active);
    copy=view.phase==='finished'?'本局已结算。':view.phase==='mulligan'?'选手正在整备起手牌。':
      captain+(view.phase==='reaction'?' 正在响应炮击。':' 正在行动。');
    buttons=actionButton(view.phase==='finished'?'查看战报':'交战记录',view.phase==='finished'?'finish':'watchLog',true);
  }else if(view.phase==='reaction'&&view.actor===seat){
    const shell=view.pending?.shell;
    title='反应窗口';copy=nameOf(view.pending?.attacker)+' 已宣告'+(Object.hasOwn(shellInfo,shell)?' '+shell+' '+shellInfo[shell].name+' ':'')+'攻击。';
    if(view.pending?.initiative==='attacker')copy+=' 敌方先制。';
    if(view.pending?.initiative==='defender')copy+=' 我方先制反击。';
    if(intent==='react'){copy='点选代为承受伤害的己方舰。';buttons+=actionButton('取消选择','cancel',true);}
    else if(legal.some(a=>a.type==='react'))buttons+=actionButton('翻开 · '+(my().trap?.name||'反应牌'),'react',false,true);
    buttons+=actionButton('放行攻击','pass',true);
  }else if(view.phase==='finished'){title='对局结束';buttons=actionButton('查看结算','finish');}
  else if(view.phase==='mulligan'){title='起手整备';copy=legal.length?'选择需要更换的手牌。':'等待对手完成整备。';if(legal.length)buttons=actionButton('选择起手','mulligan');}
  else if(!legal.length&&view.lesson?.reading){title='教学指引';copy='读完当前提示后，点击教学条继续。';}
  else if(!legal.length){title=state.room_status==='reconnecting'?'正在重连':view.phase==='reaction'?'等待防守方':'对方行动';copy=state.room_status==='reconnecting'?'连接恢复后将同步当前牌桌。':view.phase==='reaction'?'等待对手决定是否回应。':'可检视场上舰牌与交战记录。';}
  else if(intent==='end'){
    title='选择掩护舰';copy='点选亮起的友舰守护旗舰。';buttons=actionButton('直接结束','endPlain')+actionButton('取消','cancel',true);
  }else if(intent==='contest'&&view.conquest){
    const q=view.conquest,points=DuelSectors.enabled()?[...q.points,{name:'home'}]:q.points;
    const point=points.find(p=>p.name===dispatchPoint);
    title=selected?'调遣 · '+cardByUid(selected).name:'海图调遣';
    copy=point?'点选舰船即下达调令，并结束本回合。':'先选目的地，再点选舰船下令并结束回合。';
    const choices=dispatchChoices(legal).filter(a=>!selected||a.contest===selected);
    buttons=dispatchDestinations(points,choices);
    if(point)buttons+=dispatchRoster(q,point,choices.filter(a=>a.point===point.name));
    buttons+=actionButton('取消调遣','cancel',true);
  }else if(intent==='prepare'){
    title='选择静默戒备舰';copy='点击高亮的高隐蔽友舰，完成静默戒备并结束回合。与掩护和争点只能选一项。';
    buttons=actionButton('取消','cancel',true);
  }else if(intent==='withdraw'){
    title='撤舰回手';copy='选择一艘可撤回的友舰。撤回后本回合不能再部署同舰，也不能重复撤舰。'+(view.conquest?'本轮放弃争点。':'');
    buttons=withdrawalOptions(options)+actionButton('取消撤舰','cancel',true);
  }else if(intent==='reposition'){
    const swift=cardByUid(selected)?.statuses?.some(s=>s.key==='swift_maneuver');
    title=swift?'高速换位':'编队换位';copy='选择己方舰位。移入空位或与在位舰交换。'+
      (swift?'本次换位免费。':'消耗 1 点指挥。')+'每个己方回合可换位一次。';
    buttons=actionButton('取消换位','cancel',true);
  }else if(intent==='ability:torpedo'){
    const ability=cardByUid(selected)?.abilities?.find(a=>a.key==='torpedo');
    const picked=DuelTorpedoes.count(),damage=ability?.damage_by_width?.[picked-1];
    title='鱼雷预判';
    copy=options.length?(view.conquest?'选择投射舰位，鱼雷沿途可与敌舰相交。':'选择投射舰位，抵达时按该位舰船结算。'):
      '本战区超出当前射界或未满足发射条件。可切换到标有目标的战区。';
    buttons=DuelTorpedoes.aimBrief(ability,options)+'<span class="torpedo-aim-counter" aria-live="polite">已选 '+picked+
      ' / '+DuelTorpedoes.capacity(options)+' 线'+(Number.isFinite(damage)?' · 每线基础 '+damage+' 点':'')+'</span>'+
      actionButton('发射鱼雷','fireTorpedoes',false,false,!DuelTorpedoes.command(options))+
      actionButton('取消瞄准','cancel',true);
  }else if(DuelSectors.sectorOrders().length){
    const ability=cardByUid(selected)?.abilities?.find(a=>a.key===intent.slice(8));
    const sector=DuelSectors.here(),place=DuelSectors.name(sector);
    title=ability?.name||'中队出击';
    copy='切换战区选择出击海域。中队抵达后，本回合可共享视野并攻击已发现的合法目标。';
    buttons=actionButton('派往'+place+(Number.isFinite(ability?.cost)?' · '+ability.cost+' 指挥':''),'airSector',false,false,
      !DuelSectors.sectorOrders().some(a=>a.sector===sector))+actionButton('取消出击','cancel',true);
  }else if(intent.startsWith('ability:')){
    const ability=cardByUid(selected)?.abilities?.find(a=>a.key===intent.slice(8));
    title=ability?.name||'舰载装备';copy=ability?.text||'选择装备目标。';
    if(options.some(a=>!a.target))buttons=actionButton('确认发动','ability');
    const patrol=DuelSectors.flights().find(p=>p.carrier===selected&&p.ability===intent.slice(8));
    if(patrol){title='空中侦察 · '+DuelSectors.name(patrol.sector);copy='视野维持至本回合结束。'+
      (options.some(a=>a.target)?'点选区内高亮目标，本次攻击已在起飞时支付战备和指挥。':'本次侦察范围内暂无可攻击目标。');}
    if(options.some(a=>a.target))buttons+='<small class="target-prompt">点选金色描边的目标</small>';
    const bearings=enemy().board.filter(c=>c.hidden&&c.bearing&&!Number.isInteger(c.lane)&&options.some(a=>a.target===c.contact_id));
    bearings.sort((a,b)=>String(a.contact_id).localeCompare(String(b.contact_id))).forEach((contact,index)=>{
      buttons+='<button type="button" class="battle-button secondary" data-target-bearing="'+e(contact.contact_id)+'">标定水听方位 '+
        (index+1)+'</button>';
    });
    if(patrol&&legal.some(a=>a.type==='end'&&!a.contest&&!a.guard&&!a.prepare))buttons+=actionButton('结束本回合','endPlain',true);
    buttons+=actionButton('取消','cancel',true);
  }else if(selected){
    const c=cardByUid(selected),deployed=my().board.some(s=>s.uid===selected);
    title=c?.name||'出牌';const targets=options.filter(a=>a.target);
    const shells=usableShells(c,legal),current=loadedShell(c,shells);
    copy=targets.length?'点选金色描边的目标。':options.some(a=>a.type==='set')?'盖入反应位，保留指挥可获得储备。':options.length?'确认执行这张牌。':c?.text||'';
    if(deployed&&!options.length)copy='可检视舰装与当前状态。';
    const route=deployed&&view.conquest?.routes?.[seat]?.find(r=>r.uid===selected);
    if(c.in_reserve)copy='隐蔽待命，可使用消耗品。出航需 '+c.cost+' 指挥。';
    if(route&&!route.arrived)copy='驶向'+DuelSectors.name(route.point)+' · 约 '+route.eta+' 航段，途中可能被发现和攻击。';
    if(current){
      copy='已选 '+current+' '+shellInfo[current].name+'，点击高亮目标。';
      if(Number.isFinite(c.combat_profile?.main_range_km)){
        copy+=' 射程 '+c.combat_profile.main_range_km.toFixed(1)+' km'+
          (DuelSectors.enabled()?'，按海图实距与战区射界判定。':c.combat_profile.max_lane_gap?'，最远跨 '+c.combat_profile.max_lane_gap+' 个舰位。':'，仅可炮击正对舰位。');
      }
      buttons+=shellSelector(shells,current);
    }
    if(options.some(a=>a.type==='play'&&!a.target))buttons+=actionButton(c?.kind==='ship'?(DuelSectors.enabled()?'免费部署至待命区':targets.length?'部署 · 跳过登场目标':'部署舰船'):'发动指令','play');
    if(deployed&&DuelSectors.enabled()&&c.sector!==DuelSectors.here())copy='已选'+DuelSectors.name(c.sector)+'的'+c.name+'。'+copy;
    if(options.some(a=>a.type==='set'))buttons+=actionButton('盖下伏牌','set');
    if(deployed){
      if(DuelSectors.enabled()){
        const choices=dispatchChoices(legal).filter(a=>a.contest===selected);
        const home=choices.find(a=>a.point==='home');
        if(home){
          const fee=view.conquest.dispatch_cost?.[selected]?.home;
          buttons+=actionButton('返港并结束回合'+(Number.isFinite(fee)?' · '+voyagePrice(fee):''),'returnHome',true,false,false,home.short);
        }else if(c.sector==='home'&&choices.length){
          buttons+=actionButton('选择出航目的地 · '+voyagePrice(c.cost),'sailShip');
        }
      }
      buttons+=tacticalFlags(c);
      buttons+=DuelSmoke.cover(c.smoke_cover);
      buttons+=recoveryReadout(c,true);
      const functionKey=functionEquipment(c,legal)?.key;
      const featured=a=>a.timed||a.key===functionKey||a.key==='precision_spotter'||a.auto_trigger;
      const drawEquipment=a=>{
        const usable=legal.some(act=>act.type==='ability'&&act.card===selected&&act.ability===a.key);
        const short=missingCommand(c.uid,a.key);
        const status=abilityResources(a,true),keyed=a.key===functionKey;
        const icon=DuelAbilityArt.icon(a,c),meter=equipmentMeter(a);
        const noteId='gear-note-'+c.uid+'-'+a.key,open=expandedGear===noteId;
        const coverageId='reach-'+c.uid+'-'+a.key,coverage=sensorCoverage(a,coverageId);
        const toggle=a.timed&&usable?'<small class="timed-switch-label">'+(a.timed_active?'关闭':'开启')+'</small>':'';
        const control=a.auto_trigger?'<div class="equip-passive" data-auto-ability="'+e(a.key)+'">'+icon+
          '<div><b>'+e(a.name)+'</b><small>'+e(status)+'</small>'+meter+'</div></div>':
          '<button type="button" class="equip-button" data-ability="'+e(a.key)+'"'+
          (coverage?' aria-describedby="'+e(coverageId)+'"':'')+
          (keyed?' aria-keyshortcuts="F"':'')+(a.mode_active?' data-mode-active="true"':'')+
          (a.timed?' data-timed-active="'+Boolean(a.timed_active)+'" aria-pressed="'+Boolean(a.timed_active)+'"':'')+
          (usable?'':short?' aria-disabled="true" data-short-command="true"':' disabled')+'>'+icon+'<span><b>'+e(a.name)+(keyed?hotkeyBadge(a):'')+toggle+'</b><small>'+e(status)+'</small>'+meter+'</span></button>';
        return '<div class="gear-item" data-ready="'+(usable||a.auto_trigger)+'">'+control+
          '<button type="button" class="gear-info" data-gear-note="'+e(noteId)+'" aria-label="'+e(a.name+'使用说明')+
          '" aria-expanded="'+open+'" aria-controls="'+e(noteId)+'">i</button>'+coverage+
          '<div class="gear-note" id="'+e(noteId)+'"'+(open?'':' hidden')+'>'+DuelTerms.render(a.text,c.name)+nativeModeInfo(a)+DuelTorpedoes.loadout(a)+'</div>'+
          (a.key==='torpedo'?DuelTorpedoes.switchControl(a,c.uid,!!torpedoSwitchOrder(c.uid)):'')+'</div>';
      };
      const kit=c.abilities||[];
      if(kit.length)buttons+='<section class="gear-kit"><h4>舰装 <small>'+kit.length+'</small></h4>'+
        (kit.some(a=>a.timed)?'<small class="timed-gear-hint">计时舰装开启后至少生效 1 回合，下次己方整备时可关闭。</small>':'')+
        kit.filter(featured).map(drawEquipment).join('')+equipmentGroups(c,kit.filter(a=>!featured(a)&&a.key!=='torpedo_switch'),drawEquipment,true)+'</section>';
      if(legal.some(a=>a.type==='withdraw'&&a.card===selected)||missingCommand(c.uid,'withdraw')){
        buttons+=actionButton('撤回本舰 · '+withdrawalPrice(c),'withdrawSelected',true,false,false,missingCommand(c.uid,'withdraw'));
        if(view.conquest)buttons+='<small class="withdrawal-closed">撤回将放弃本回合争点</small>';
      }
      if(legal.some(a=>a.type==='reposition'&&a.card===selected)||missingCommand(c.uid,'reposition')){
        const swift=c.statuses?.some(s=>s.key==='swift_maneuver');
        const cost=missingCommand(c.uid,'reposition');
        buttons+=actionButton(swift?'高速换位 · 免费':cost?'编队换位 · '+cost+' 指挥':'编队换位','reposition',true,false,false,cost);
      }
    }
    buttons+=actionButton('取消','cancel',true);
  }else{
    title='我方行动';copy=DuelSectors.enabled()?'舰牌可免费入港。用海图调遣出航，或点选前线舰船交战。':'选牌部署，点选已就绪的舰船攻击。';
    const withdrawals=legal.filter(a=>a.type==='withdraw');
    if(withdrawals.length){
      const free=withdrawals.every(action=>withdrawalCost(cardByUid(action.card))===0);
      copy='整备阶段可'+(free?'免费':'')+'撤回一艘友舰。行动开始后，撤舰窗口关闭。';
      buttons+=actionButton(free?'免费撤回舰船':'撤回舰船','withdraw',true);
    }else if(!DuelSectors.enabled()&&my().board.length&&view.withdraw_open===false){
      buttons+='<small class="withdrawal-closed">本回合撤舰窗口已关闭</small>';
    }
    const canPrepare=legal.some(a=>a.type==='end'&&a.prepare);
    if(view.conquest||canPrepare){
      if(dispatchChoices(legal).length)buttons+=actionButton('海图调遣并结束','contest');
      if(legal.some(a=>a.type==='end'&&a.guard))buttons+=actionButton('掩护旗舰并结束','end',true);
      if(canPrepare)buttons+=actionButton('静默戒备并结束','prepare',true);
      if(legal.some(a=>a.type==='end'&&!a.guard&&!a.contest&&!a.prepare))buttons+=actionButton('直接结束回合','endPlain',true);
    }else buttons=actionButton('结束回合','end');
  }
  const rail=byId('rightRail'), reacting=!watching()&&view.phase==='reaction'&&view.actor===seat;
  const flightNotes=DuelSectors.flights().filter(p=>p.sector===DuelSectors.here()).map(p=>{
    const ours=p.side===seat,source=ours?cardByUid(p.carrier)?.name:'';
    return '<small class="sector-flight">'+e([source|| (ours?'我方中队':'敌方中队'),DuelSectors.name(p.sector)+'空中侦察',
      p.strike_available?'可攻击一次':'已完成攻击','本回合结束时撤离'].join(' · '))+'</small>';
  }).join('');
  const token=rail.contains(document.activeElement)?focusToken(document.activeElement):[];
  const context=JSON.stringify([view.phase,view.actor,selected,intent]);
  const scroll=rail.dataset.context===context?rail.scrollTop:0;
  rail.dataset.context=context;
  byId('commandContents').innerHTML=trapRow(enemy().trap,false)+'<div class="action-box'+(reacting?' reaction-box':'')+'"><strong>'+e(title)+'</strong>'+
    (selected?'<button class="inspect-link" data-cmd="inspect">详览</button>':'')+
    '<p id="actionReadout" data-prompt="'+e(copy)+'" aria-live="polite">'+DuelTerms.render(copy,'',false)+'</p>'+flightNotes+buttons+'</div>'+trapRow(my().trap,true);
  rail.scrollTop=scroll;
  restoreFocus(rail,token);
  const stamp=reacting?String(view.revision):'';
  if(stamp&&stamp!==reactionStamp){
    const box=rail.querySelector('.reaction-box');
    motion(box,[{opacity:.52,translate:'9px 0',filter:'brightness(1.22)'},{opacity:1,translate:'none',filter:'none'}],260);
    if(!modal&&!overlayClosing)rail.querySelector('[data-cmd="react"]')?.focus({preventScroll:true});
  }
  reactionStamp=stamp;
}
function renderSelection(browsingSector=false){
  if(!view)return;
  clearForecast();
  const previousFocus=document.activeElement;
  const laneFocus=previousFocus?.matches('[data-torpedo-lane],[data-reposition-lane]')?focusToken(previousFocus):[];
  const across=intent==='ability:torpedo'?$active().filter(a=>a.card===selected&&a.ability==='torpedo'):actionOptions();
  DuelSectors.render(across);
  renderUnlocatedFleet();
  byId('enemyRow').innerHTML=renderRow(enemy(),false);byId('allyRow').innerHTML=renderRow(my(),true);
  if(!browsingSector)renderHand();
  renderRail();
  byId('battle').style.setProperty('--lane-count',boardLimit());
  restoreFocus(byId('battle'),laneFocus);
  const flag=byId('opponentHUD'),flagLegal=!!applicableTarget('flagship');
  flag.classList.toggle('targetable',flagLegal);flag.tabIndex=flagLegal?0:-1;
  if(flagLegal)flag.setAttribute('aria-label','攻击敌方旗舰，耐久 '+enemy().hp+' / '+(enemy().max_hp??18));
  else flag.removeAttribute('aria-label');
  drawGuards();
  DuelLesson.render(view.lesson);
}
function clearForecast(){
  forecastTarget?.classList.remove('aim-current');forecastTarget=null;
  const readout=byId('actionReadout');
  if(readout?.classList.contains('target-readout')){
    readout.classList.remove('target-readout');
    readout.innerHTML=DuelTerms.render(readout.dataset.prompt,'',false);
  }
}
function forecast(node){
  if(!node||!view||modal){clearForecast();return;}
  const uid=node.id==='opponentHUD'?'flagship':node.dataset.uid||node.dataset.bearing;
  const aim=uid&&applicableTarget(uid);
  if(!aim){clearForecast();return;}
  if(node===forecastTarget)return;
  clearForecast();forecastTarget=node;node.classList.add('aim-current');
  const striker=cardByUid(selected),readout=byId('actionReadout');
  if(node.dataset.bearing&&aim.ability==='sonar_ping'&&readout){
    readout.classList.add('target-readout');readout.textContent='水听方位已确认，可标定该舰位。';return;
  }
  const target=uid==='flagship'?enemy():cardByUid(uid);
  if(!striker||!target||!readout)return;
  const launch=aim.type==='ability'&&striker.abilities?.find(a=>a.key===aim.ability&&a.aa_limit);
  const targetName=uid==='flagship'?'敌方旗舰':target.name;
  let title=targetName,summary='',note='',odds='';
  if(launch){
    const flak=uid==='flagship'?0:target.aa_effective??target.aa;
    const total=launch.aa_exposure+(flak??0);
    summary='防空 '+(flak??'待核')+' · 暴露 '+total%launch.aa_limit+'/'+launch.aa_limit;
    note=[flak>target.aa&&target.statuses?.some(s=>s.key==='auxiliary_aa')?'辅助防空 +1':'',
      target.statuses?.some(s=>s.key==='air_cover')?'目标有战斗机掩护':total>=launch.aa_limit?'将触发防空损耗':''].filter(Boolean).join(' · ');
    const drop=view.air_torpedo_previews?.[selected]?.[aim.ability]?.[uid];
    const sortie=drop||view.weapon_previews?.[selected]?.[aim.ability]?.[uid];
    if(sortie){
      title+=(drop?' · 航空鱼雷命中率 ':' · 命中率 ')+DuelTorpedoes.percent(sortie.hit_chance);
      odds=[DuelTorpedoes.accuracyText(sortie),DuelTorpedoes.protectionText(sortie),'命中 '+sortie.damage+' 点',
        '期望 '+sortie.expected_damage,...torpedoSavings(sortie)].filter(Boolean).join(' · ');
    }
  }else if(aim.type==='attack'){
    const preview=view.attack_previews?.[selected]?.[uid],p=aim.shell?preview?.shells?.[aim.shell]:preview;
    if(!p)return;
    const range=Object.hasOwn(rangeNames,p.range_band)?rangeNames[p.range_band]:'';
    if(range)title+=' · '+range+(Number.isFinite(p.distance_km)?' '+p.distance_km+' km':'');
    if(Number.isFinite(p.chart_distance_km))title+=' · 海图 '+p.chart_distance_km+' km';
    if(Number.isFinite(p.hit_chance))title+=' · 命中率 '+DuelTorpedoes.percent(p.hit_chance);
    if(Number.isFinite(p.damage)&&Number.isFinite(p.retaliation))summary=
      Number.isFinite(p.expected_damage)?(p.ricochet_chance>0&&p.ricochet_chance<1?'未跳弹伤害 ':'预估造成 ')+p.damage+' · 期望 '+p.expected_damage:'预估造成 '+p.damage+' · 还击 '+p.retaliation;
    odds=DuelTorpedoes.accuracyText(p);
    if(Number.isFinite(p.counter_hit_chance)){
      const counter=DuelTorpedoes.accuracyText({base_hit_chance:p.counter_base_hit_chance,evasion_chance:p.counter_evasion_chance,
        hit_bonus:p.counter_hit_bonus,evasion_bonus:p.counter_evasion_bonus,
        accuracy_bonus:p.counter_accuracy_bonus,evasion_offset:p.counter_evasion_offset});
      odds+=' / '+(p.counter_shell?p.counter_shell+' ':'')+'还击命中率 '+DuelTorpedoes.percent(p.counter_hit_chance)+(counter?'（'+counter+'）':'')+
        (p.counter_ricochet_chance>0?' · 命中后跳弹 '+DuelTorpedoes.percent(p.counter_ricochet_chance):'')+
        ' · 还击 '+p.retaliation+' 点 · 期望 '+p.expected_retaliation;
    }
    const label=Object.hasOwn(shellEffects,p.effect)?shellEffects[p.effect]:'';
    const timing=p.canceled_shot==='attacker'?'我方炮击被打断':p.canceled_shot==='defender'?'敌方还击被打断':
      p.initiative==='attacker'?'我方先制':p.initiative==='defender'?'敌方先制':'';
    const support=p.artillery_support==='precision_spotter'?'侦察机校射'+(p.spotter_bonus?' +'+p.spotter_bonus:''):
      p.artillery_support==='combat_instruction'?'战斗指令'+(p.instruction_bonus?' +'+p.instruction_bonus:''):'';
    const improved=p.weapon_damage_bonus?'改进弹 '+(p.weapon_damage_bonus>0?'+':'−')+Math.abs(p.weapon_damage_bonus):'';
    const outcome=p.overmatch&&!p.effect?.endsWith('_overmatch')?['碾压',label].filter(Boolean).join('／'):label;
    const shot=p.canceled_shot==='attacker'?[]:[gunArmorEvidence(p,aim.shell),outcome,support,improved,p.aim_penalty?'命中伤害 −'+p.aim_penalty:''];
    const exposure=p.opened_from_concealment?(p.bloom_detected?'开火后暴露':'开火后仍未被发现'):'';
    const interrupt=!p.canceled_shot&&p.interrupt_on_hit?(p.interrupt_on_hit==='defender'?'命中可打断还击':'还击命中可打断我方'):'';
    note=[timing,interrupt,p.shared_spot?'友舰共享视野':'',exposure,...shot,p.can_counter===false&&uid!=='flagship'?'对方无法还击':'',
      p.can_ignite?'可起火':'',p.possible_response?'对手可能回应':''].filter(Boolean).join(' · ');
  }else{
    const weapon=view.weapon_previews?.[selected]?.[aim.ability]?.[uid];
    if(!weapon)return;
    title+=' · 命中率 '+DuelTorpedoes.percent(weapon.hit_chance);
    summary='命中伤害 '+weapon.damage+' · 期望 '+weapon.expected_damage;
    odds=DuelTorpedoes.accuracyText(weapon);
  }
  readout.classList.add('target-readout');
  readout.innerHTML='<b>'+e(title)+'</b>'+(summary?'<span>'+e(summary)+'</span>':'')+
    (odds?'<small class="forecast-odds">'+e(odds)+'</small>':'')+(note?'<small>'+e(note)+'</small>':'');
}
function popSelected(uid){
  if(reducedFx())return;
  const node=qUid(uid);if(!node)return;
  node.animate([{scale:'.94'},{offset:.52,scale:'1.045'},{scale:'1'}],{duration:270,easing:'cubic-bezier(.18,.65,.28,1)'});
}
function drawGuards(){
  const inner=document.querySelector('.battle-inner');
  let cv=byId('guardOverlay');if(!cv){cv=document.createElement('canvas');cv.id='guardOverlay';cv.setAttribute('aria-hidden','true');inner.insertBefore(cv,byId('opponentHUD'));}
  if(cv.width!==inner.offsetWidth||cv.height!==736){cv.width=inner.offsetWidth;cv.height=736;}
  const g=cv.getContext('2d');g.clearRect(0,0,cv.width,736);const area=inner.getBoundingClientRect(),s=area.width/cv.width;if(!s)return;
  for(const [owner,hud] of [[seat,byId('playerHUD')],[1-seat,byId('opponentHUD')]]){
    const guard=view.players[owner].board.find(c=>c.guard),node=guard&&qUid(guard.uid);if(!node)continue;
    const r=node.getBoundingClientRect(),h=hud.getBoundingClientRect(),mine=owner===seat;
    const x=(r.x+r.width/2-area.x)/s,y=((mine?r.bottom:r.top)-area.y)/s+(mine?3:-3),hx=(h.x+h.width*.47-area.x)/s,hy=((mine?h.top:h.bottom)-area.y)/s;
    g.strokeStyle=mine?'#8aded3':'#d492a0';g.setLineDash([5,4]);g.lineWidth=1.4;g.beginPath();g.moveTo(x,y);g.lineTo(x,y+(mine?8:-8));g.lineTo(hx,y+(mine?8:-8));g.lineTo(hx,hy);g.stroke();
  }
  if(intent!=='ability:torpedo'||!DuelTorpedoes.count())return;
  const launcher=qUid(selected);
  if(!launcher)return;
  const source=launcher.getBoundingClientRect(),x0=(source.left+source.width/2-area.left)/s,y0=(source.top-area.top)/s-4;
  g.strokeStyle='#f5d78ab5';g.fillStyle='#f5d78a';g.setLineDash([5,6]);g.lineWidth=1.65;
  for(const lane of DuelTorpedoes.draft()){
    const node=byId('enemyRow').querySelector('[data-slot="'+lane+'"]');
    if(!node)continue;
    const target=node.getBoundingClientRect(),x1=(target.left+target.width/2-area.left)/s,y1=(target.bottom-area.top)/s+13;
    g.beginPath();g.moveTo(x0,y0);g.bezierCurveTo(x0,y0-24,x1,y1+24,x1,y1);g.stroke();
    g.beginPath();g.moveTo(x1,y1);g.lineTo(x1-4,y1+7);g.lineTo(x1+4,y1+7);g.closePath();g.fill();
  }
}
function cardFacts(c,verbose=true){
 const signature=signatureOf(c);
 const active=(c.abilities||[]).find(a=>a.key==='signature');
 const signatureHtml=signature?'<div class="signature-fact kit-fact">'+DuelAbilityArt.icon({key:'signature'},c)+'<div><small>专属战法'+(active?' · '+e(abilityResources(active)):'')+'</small><b>'+e(signature.name)+'</b><span>'+DuelTerms.render(signature.text,c.name,verbose)+'</span></div></div>':'';
 if(!verbose)return signatureHtml+(c.statuses||[]).map(s=>'<div class="ability-fact applied"><b>'+e(statusCaption(s,c))+'</b></div>').join('');
 const traits=(c.traits||[]).filter(t=>t.key!=='signature').map(t=>'<div class="ability-fact trait kit-fact">'+DuelAbilityArt.icon(t,c)+'<div><b>'+e(t.name)+'</b><span>'+DuelTerms.render(t.text,c.name)+'</span></div></div>');
 const equipment=equipmentGroups(c,(c.abilities||[]).filter(a=>!['signature','torpedo_switch'].includes(a.key)),a=>'<div class="ability-fact kit-fact" data-ability-fact="'+e(a.key)+'">'+
   DuelAbilityArt.icon(a,c)+'<div><b>'+e(a.name)+hotkeyBadge(a)+' <small>'+e(abilityResources(a))+'</small></b><span>'+DuelTerms.render(a.text,c.name)+
   '</span>'+nativeModeInfo(a)+equipmentMeter(a)+(a.key==='torpedo'?torpedoDetail(c,a):'')+'</div></div>');
 const effects=(c.statuses||[]).map(s=>'<div class="ability-fact applied"><b>'+e(statusCaption(s,c))+'</b><span>'+DuelTerms.render(s.text,c.name)+'</span></div>');
 const cover=view&&c.kind==='ship'?'<div data-smoke-detail>'+DuelSmoke.cover(c.smoke_cover)+'</div>':'';
 return [cover,signatureHtml,...traits,equipment,...effects].join('');
}
function torpedoSwitchOrder(uid){
  return $active().find(a=>a.type==='ability'&&a.card===uid&&a.ability==='torpedo_switch');
}
function chooseTorpedoAmmo(target){
  const button=target.closest('[data-torpedo-switch]');
  if(!button)return false;
  if(!button.disabled)emitAction(torpedoSwitchOrder(button.dataset.torpedoSwitch));
  return true;
}
function torpedoDetail(c,a){
  const sheet=DuelTorpedoes.loadout(a);
  if(!sheet)return '';
  const own=view?.players?.[seat]?.board?.includes(c);
  return '<div data-torpedo-detail="'+e(c.uid)+'">'+sheet+
    (own?DuelTorpedoes.switchControl(a,c.uid,!!torpedoSwitchOrder(c.uid)):'')+'</div>';
}
function paintGame(){
  const friendly=view.active===seat;
  byId('opponentHUD').innerHTML=hud(enemy(),1-seat);byId('playerHUD').innerHTML=hud(my(),seat);
  renderChartHud();
  const phase=view.phase==='reaction'?'反应窗口':view.phase==='mulligan'?'起手整备':view.phase==='finished'?'演习结束':
    friendly?(view.preparation_open?'我方整备':'我方回合'):'敌方回合';
  byId('turnSignal').classList.toggle('react',view.phase==='reaction');
  byId('turnSignal').classList.toggle('rival',!friendly);
  const remaining=view.turn_remaining_ms;
  byId('turnSignal').innerHTML='<span><b>TURN '+String(view.turn||0).padStart(2,'0')+'</b><strong>'+e(phase)+'</strong></span>'+
    (Number.isFinite(remaining)?'<span class="turn-clock"><small>操作限时</small><b id="turnClock" role="timer" aria-label="剩余操作时间"></b></span>':'');
  paintTurnClock(remaining);
  byId('briefLog').innerHTML=visibleEvents().slice(-3).map(ev=>'<div class="brief-event">'+e(eventText(ev))+'</div>').join('');
  renderTorpedoTrack();
  renderSelection();
}
function paintTurnClock(remaining){
  clearInterval(turnTicker);
  const node=byId('turnClock');
  if(!node||!Number.isFinite(remaining))return;
  const until=performance.now()+remaining;
  const tick=()=>{
    const seconds=Math.max(0,Math.ceil((until-performance.now())/1000));
    node.textContent=formatClock(seconds);
    node.parentElement.classList.toggle('urgent',seconds<=8);
    if(seconds===0)clearInterval(turnTicker);
  };
  if(remaining>0)turnTicker=setInterval(tick,200);
  tick();
}
function inspectCard(c){
  if(!c||modal||overlayClosing||dragging?.active)return closeInspect();
  clearTimeout(inspectTimer);hoverUid=c.uid;
  const wasHidden=byId('inspect').hidden;
  const el=byId('inspect');el.dataset.kind=c.kind;el.dataset.rarity=c.rarity;
  el.innerHTML='<div class="inspect-art'+artClass(c)+'" style="'+e(artStyle(c))+'">'+artMark(c)+
    '</div><div class="inspect-body"><div class="detail-meta">'+e(c.kind==='ship'?'X · '+(classes[c.ship_class]||'舰船'):names[c.kind])+
    '</div><h3>'+e(c.name)+'</h3>'+printedStats(c)+recoveryReadout(c,true)+shellReadout(c,true)+combatReadout(c,true)+cardProse(c,false)+'</div>';el.hidden=false;
  el.querySelector('.inspect-body').insertAdjacentHTML('beforeend',cardFacts(c,false));
  if(wasHidden)motion(el,[{opacity:0,translate:'0 13px',clipPath:'inset(16% 0 0)'},{opacity:1,translate:'none',clipPath:'inset(0)'}],200);
}
function closeInspect(){clearTimeout(inspectTimer);hoverUid='';byId('inspect').hidden=true;}
function selectCard(uid){
  const c=cardByUid(uid);if(!c)return;
  if(watching()){showDetails(c);return;}
  const target=applicableTarget(uid);if(target){emitAction(target);return;}
  if(intent)return;
  const opts=$active().filter(a=>a.card===uid);
  if(warnCommand(uid,'play'))return;
  if(selected===uid){selected='';closeInspect();renderSelection();return;}
  if(!opts.length&&!(my().board.some(s=>s.uid===uid)&&c.abilities?.length&&$active().length)){
    if(view?.phase==='main'&&view.actor===seat&&my().hand.some(h=>h.uid===uid)){
      if(isDeploymentLocked(c))actionNote('这艘舰在下个己方回合可再次部署。');
      else if(c.kind==='ship'&&DuelSectors.lanes(my().board,'home').length>=boardLimit())actionNote('待命区四个舰位已满。');
      else actionNote('当前没有满足这张牌使用条件的目标。');
    }
    inspectCard(c);return;
  }
  selected=uid;intent='';closeInspect();renderSelection();popSelected(uid);
}
function beginAbility(key){
  if(warnCommand(selected,key))return;
  DuelTorpedoes.reset();
  if(key==='torpedo'&&DuelSectors.enabled()){
    const orders=$active().filter(a=>a.card===selected&&a.ability==='torpedo'&&a.sector);
    if(orders.length&&!orders.some(a=>a.sector===DuelSectors.here()))DuelSectors.set(orders[0].sector);
  }
  intent='ability:'+key;closeInspect();renderSelection();
  if(key==='torpedo')byId('enemyRow').querySelector('[data-torpedo-lane]:not(:disabled)')?.focus({preventScroll:true});
}
function activateEquipment(key){
  if(warnCommand(selected,key))return;
  const actions=$active().filter(action=>action.type==='ability'&&action.card===selected&&action.ability===key);
  if(!actions.length)return;
  if(actions.length===1&&!actions[0].target&&!actions[0].sector&&!Array.isArray(actions[0].lanes))emitAction(actions[0]);
  else beginAbility(key);
}
function chooseBattleLane(slot){
  const lane=Number(slot.dataset.slot);
  const side=slot.dataset.boardSide;
  if(intent==='ability:torpedo'&&side==='enemy'){
    if(DuelTorpedoes.toggle(lane,actionOptions())){
      closeInspect();renderSelection();
      byId('enemyRow').querySelector('[data-torpedo-lane="'+lane+'"]')?.focus({preventScroll:true});
    }
    return true;
  }
  if(intent==='reposition'&&side==='mine'){
    emitAction(actionOptions().find(a=>a.lane===lane));
    return true;
  }
  return false;
}
function cmd(key){
  if(key==='watchLog'){showLog();return;}
  if(key==='withdrawSelected'&&warnCommand(selected,'withdraw')||key==='reposition'&&warnCommand(selected,'reposition'))return;
  const legal=$active();let action=null;
  switch(key){
    case 'cancel': selected='';intent='';DuelTorpedoes.reset();renderSelection();break;
    case 'react': action=legal.find(a=>a.type==='react'&&!a.target);if(!action){intent='react';selected='';renderSelection();}break;
    case 'pass': action=legal.find(a=>a.type==='pass');break;
    case 'end': if(legal.some(a=>a.type==='end'&&a.guard)){intent='end';selected='';renderSelection();}else action=legal.find(a=>a.type==='end'&&!a.contest&&!a.prepare);break;
    case 'returnHome':{
      const option=dispatchChoices(legal).find(a=>a.point==='home'&&a.contest===selected);
      if(option?.short){flashCommand();break;}
      action=option;break;
    }
    case 'sailShip':case 'contest':
      if(dispatchChoices(legal).length){
        dispatchPoint='';intent='contest';if(key==='contest')selected='';renderSelection();
        byId('rightRail').querySelector('[data-dispatch-point]')?.focus({preventScroll:true});
      }
      break;
    case 'prepare': if(legal.some(a=>a.type==='end'&&a.prepare)){intent='prepare';selected='';renderSelection();}break;
    case 'withdraw': if(legal.some(a=>a.type==='withdraw')){intent='withdraw';selected='';renderSelection();}break;
    case 'withdrawSelected':action=legal.find(a=>a.type==='withdraw'&&a.card===selected);break;
    case 'endPlain': action=legal.find(a=>a.type==='end'&&!a.guard&&!a.contest&&!a.prepare);break;
    case 'reposition':
      if(!legal.some(a=>a.type==='reposition'&&a.card===selected))break;
      if(DuelSectors.enabled())DuelSectors.set(cardByUid(selected)?.sector);
      intent='reposition';closeInspect();renderSelection();
      byId('allyRow').querySelector('[data-reposition-lane]')?.focus({preventScroll:true});
      break;
    case 'play':case 'set':action=actionOptions().find(a=>a.type===key&&!a.target);break;
    case 'ability':action=actionOptions().find(a=>!a.target&&!Array.isArray(a.lanes));break;
    case 'fireTorpedoes':action=DuelTorpedoes.command(actionOptions());break;
    case 'airSector':action=DuelSectors.sectorOrders().find(a=>a.sector===DuelSectors.here());break;
    case 'mulligan':showMulligan();break;
    case 'finish':showResult();break;
    case 'inspect':showDetails(cardByUid(selected));break;
  }
  if(action)emitAction(action);
}
byId('battle').addEventListener('click',ev=>{
  if(performance.now()<ignoreClickUntil||modal)return;
  if(chooseTorpedoAmmo(ev.target))return;
  const contact=ev.target.closest('[data-target-bearing]');
  if(contact){emitAction(applicableTarget(contact.dataset.targetBearing));return;}
  const disclosure=ev.target.closest('[data-gear-note]');
  if(disclosure){
    expandedGear=expandedGear===disclosure.dataset.gearNote?null:disclosure.dataset.gearNote;
    for(const info of byId('rightRail').querySelectorAll('[data-gear-note]')){
      const open=info.dataset.gearNote===expandedGear;
      info.setAttribute('aria-expanded',String(open));
      byId(info.dataset.gearNote).hidden=!open;
    }
    return;
  }
  const shell=ev.target.closest('[data-shell-pick]');
  if(shell){
    const c=cardByUid(selected),choice=shell.dataset.shellPick;
    if(!shell.disabled&&!intent&&usableShells(c,$active()).includes(choice)){
      shellChoices.set(c.uid,choice);renderSelection();
    }
    return;
  }
  const orderPoint=ev.target.closest('[data-dispatch-point]');
  if(orderPoint&&intent==='contest'){
    dispatchPoint=orderPoint.dataset.dispatchPoint;renderSelection();
    byId('rightRail').querySelector('[data-contest-ship]')?.focus({preventScroll:true});return;
  }
  const lane=ev.target.closest('[data-slot]');
  if(lane&&chooseBattleLane(lane))return;
  const back=ev.target.closest('[data-contact-lane]');
  if(back){
    const bearing=back.dataset.bearing, aim=bearing&&applicableTarget(bearing);
    if(aim)emitAction(aim);
    else actionNote(bearing?'水听方位 · 可用声呐标定。':'敌舰未被发现，暂不能定向炮击。');
    return;
  }
  const node=ev.target.closest('[data-cmd],[data-ability],[data-contest-ship],[data-withdraw-ship],[data-uid],[data-inspect],#opponentHUD,[data-empty]');
  if(!node){closeInspect();return;}
  if(node.dataset.contestShip){
    if(node.dataset.shortCommand){flashCommand();return;}
    const a=applicableTarget(node.dataset.contestShip);if(a)emitAction(a);
  }
  else if(node.dataset.withdrawShip){const a=applicableTarget(node.dataset.withdrawShip);if(a)emitAction(a);}
  else if(node.dataset.ability&&!node.disabled){
    if(node.hasAttribute('aria-keyshortcuts')||node.hasAttribute('data-timed-active')||['radar','hydro'].includes(node.dataset.ability))activateEquipment(node.dataset.ability);
    else beginAbility(node.dataset.ability);
  }
  else if(node.dataset.cmd)cmd(node.dataset.cmd);
  else if(node.dataset.uid)selectCard(node.dataset.uid);
  else if(node.dataset.inspect)inspectCard(cardByUid(node.dataset.inspect));
  else if(node.id==='opponentHUD'){
    const a=applicableTarget('flagship');
    if(a)emitAction(a);
    else if(intent!=='ability:torpedo')actionNote(enemy().flagship_lost?'敌方旗舰已失联，继续攻击敌舰或争夺据点':
      enemy().flagship_exposed===false?'先占领据点或击沉敌舰，即可获得敌方旗舰坐标':
      enemy().board.some(c=>c.guard)?'旗舰受掩护舰保护':'选择待命舰后可指定合法目标');
  }
  else if(node.dataset.empty==='mine'){const a=actionOptions().find(a=>a.type==='play'&&!a.target);if(a&&cardByUid(selected)?.kind==='ship')emitAction(a);}
  if(ev.detail===0&&!modal&&(selected||intent)&&
     !document.activeElement?.matches('[data-torpedo-lane],[data-reposition-lane],[data-dispatch-point],[data-contest-ship]'))
    (byId('rightRail').querySelector('[data-shell-pick][aria-pressed="true"]')||
      document.querySelector('#battle .targetable,#rightRail [data-cmd]:not(:disabled)'))?.focus();
});
byId('battle').addEventListener('pointerover',ev=>{
  if(intent==='ability:torpedo'||intent==='reposition'||dragging||modal)return;
  const target=ev.target.closest('.targetable');if(target){closeInspect();forecast(target);return;}
  const node=ev.target.closest('[data-uid],[data-inspect]');if(!node||node.contains(ev.relatedTarget))return;
  clearTimeout(inspectTimer);inspectTimer=setTimeout(()=>{
    if(!forecastTarget)inspectCard(cardByUid(node.dataset.uid||node.dataset.inspect));
  },280);
});
byId('battle').addEventListener('pointerout',ev=>{
  const node=ev.target.closest('[data-uid],[data-inspect],.targetable');
  if(!node||node.contains(ev.relatedTarget))return;
  closeInspect();
  if(!dragging&&node===forecastTarget&&!node.contains(document.activeElement))clearForecast();
});
byId('battle').addEventListener('pointermove',ev=>{
  if(dragging||modal||ev.pointerType!=='mouse'||reducedFx())return;
  const card=ev.target.closest('.hand-card,.board-card');
  if(!card)return;
  const rect=card.getBoundingClientRect();
  const percent=(n,length)=>Math.round(Math.max(0,Math.min(1,n/length))*100)+'%';
  card.style.setProperty('--foil-x',percent(ev.clientX-rect.left,rect.width));
  card.style.setProperty('--foil-y',percent(ev.clientY-rect.top,rect.height));
});
byId('battle').addEventListener('focusin',ev=>{
  const node=ev.target.closest('.targetable');
  if(node){closeInspect();forecast(node);}
  else if(!modal&&!dragging&&ev.target.matches('[data-uid]:focus-visible'))inspectCard(cardByUid(ev.target.dataset.uid));
});
byId('battle').addEventListener('focusout',ev=>{
  if(forecastTarget?.contains(ev.target)&&!forecastTarget.contains(ev.relatedTarget))clearForecast();
  if(hoverUid&&hoverUid===ev.target.dataset.uid)closeInspect();
});
byId('rightRail').addEventListener('change',ev=>{
  const node=ev.target.closest('[data-wing-choice]');if(!node)return;
  inspectedWings.set(node.dataset.wingChoice,node.value);intent='';renderSelection();
  byId('rightRail').querySelector('[data-wing-choice]')?.focus({preventScroll:true});
});
byId('opponentHUD').setAttribute('role','button');
byId('opponentHUD').addEventListener('keydown',ev=>{if(['Enter',' '].includes(ev.key)&&applicableTarget('flagship')){ev.preventDefault();byId('opponentHUD').click();}});
byId('battle').addEventListener('contextmenu',ev=>{const node=ev.target.closest('[data-uid],[data-inspect]');if(node){ev.preventDefault();showDetails(cardByUid(node.dataset.uid||node.dataset.inspect));}});
byId('battle').addEventListener('pointerdown',ev=>{
  const node=ev.target.closest('[data-uid]');if(!node||ev.button!==0||modal||intent)return;
  if(node.matches('.hand-card')&&warnCommand(node.dataset.uid,'play'))return;
  if(!$active().some(a=>a.card===node.dataset.uid))return;
  dragging={uid:node.dataset.uid,x:ev.clientX,y:ev.clientY,start:node.getBoundingClientRect(),active:false,pointer:ev.pointerId};
});
function dropZone(x,y){
  const node=document.elementFromPoint(x,y)?.closest('[data-uid],[data-bearing],#opponentHUD,[data-empty],.trap-card');
  if(!node)return null;
  const target=node.id==='opponentHUD'?'flagship':node.dataset.uid||node.dataset.bearing;
  let action=target?applicableTarget(target):null;
  if(!action&&node.dataset.empty==='mine')action=actionOptions().find(a=>a.type==='play'&&!a.target);
  if(!action&&node.classList.contains('trap-card')&&node===byId('rightRail').lastElementChild)action=actionOptions().find(a=>a.type==='set');
  return action?{action,node}:null;
}
function stopDrag(returnHome=false){
  if(!dragging)return;
  const d=dragging;dragging=null;d.aim?.remove();d.snap?.classList.remove('drop-snap');clearForecast();
  qUid(d.uid)?.classList.remove('held-source');
  world.classList.remove('handling-card');
  if(world.hasPointerCapture(d.pointer))world.releasePointerCapture(d.pointer);
  if(!d.ghost)return;
  const ghost=d.ghost;ghost.classList.add('retiring');
  if(!returnHome||reducedFx()){ghost.remove();return;}
  const orig=qUid(d.uid)?.getBoundingClientRect()||d.start,current=ghost.getBoundingClientRect();
  const x=orig.x+orig.width/2-current.x-current.width/2,y=orig.y+orig.height/2-current.y-current.height/2;
  const a=ghost.animate([{translate:'0 0',opacity:1},{translate:x+'px '+y+'px',opacity:.15}],{duration:205,easing:'cubic-bezier(.25,.6,.18,1)',fill:'forwards'});
  a.onfinish=()=>ghost.remove();
}
function cancelDrag(){
  if(!dragging)return;
  stopDrag(true);selected='';intent='';if(view)renderSelection();
}
window.addEventListener('pointercancel',cancelDrag);
window.addEventListener('blur',cancelDrag);
window.addEventListener('pointermove',ev=>{
  if(!dragging||ev.pointerId!==dragging.pointer)return;
  if(!dragging.active&&Math.hypot(ev.clientX-dragging.x,ev.clientY-dragging.y)>6){
    const c=cardByUid(dragging.uid);if(!c)return stopDrag();
    dragging.active=true;selected=dragging.uid;intent='';closeInspect();renderSelection();
    world.setPointerCapture(ev.pointerId);soundCue('card_select');world.classList.add('handling-card');
    qUid(c.uid)?.classList.add('held-source');
    const ghost=document.createElement('div'),bounds=dragging.start;
    ghost.className='lifted-card';ghost.setAttribute('aria-hidden','true');ghost.inert=true;
    ghost.style.width=bounds.width+'px';ghost.style.height=bounds.height+'px';
    ghost.style.setProperty('--grip-x',(dragging.x-bounds.left)+'px');
    ghost.style.setProperty('--grip-y',(dragging.y-bounds.top)+'px');
    ghost.innerHTML=cardHtml(c,'board');const face=ghost.firstElementChild;face.tabIndex=-1;face.removeAttribute('data-uid');
    world.append(ghost);dragging.ghost=ghost;dragging.lastX=ev.clientX;
    const aim=document.createElement('div');aim.className='aim-guide';aim.style.left=dragging.x+'px';aim.style.top=dragging.y+'px';document.body.append(aim);dragging.aim=aim;
  }
  if(dragging.active){
    const d=dragging,zone=dropZone(ev.clientX,ev.clientY),x=ev.clientX,y=ev.clientY;
    if(d.snap!==zone?.node){d.snap?.classList.remove('drop-snap');d.snap=zone?.node;d.snap?.classList.add('drop-snap');}
    d.ghost.classList.toggle('aiming',!!zone);
    if(zone)forecast(zone.node);else clearForecast();
    d.ghost.style.left=x+'px';d.ghost.style.top=y+'px';
    d.ghost.style.setProperty('--tilt',(reducedFx()?0:Math.max(-2,Math.min(2,(ev.clientX-d.lastX)*.06)))+'deg');d.lastX=ev.clientX;
    const dx=x-d.x,dy=y-d.y;d.aim.style.width=Math.hypot(dx,dy)+'px';d.aim.style.transform='rotate('+Math.atan2(dy,dx)+'rad)';
  }
});
window.addEventListener('pointerup',ev=>{
  if(!dragging||ev.pointerId!==dragging.pointer)return;
  if(!dragging.active){stopDrag();return;}
  const zone=dropZone(ev.clientX,ev.clientY),releasedAt=dragging.ghost?.getBoundingClientRect();stopDrag(!zone);
  ignoreClickUntil=performance.now()+180;
  if(zone)emitAction(zone.action,releasedAt);
  else{selected='';intent='';renderSelection();}
});

const overlayProfiles={
  deck:{from:'translateY(21px) rotateX(-5deg) scale(.98)',ms:300},
  detail:{from:'translateX(18px) rotateY(-3deg) scale(.98)',ms:245},
  chart:{from:'translateY(10px) scale(.94,.98)',ms:270},
  history:{from:'translateX(14px) translateY(6px)',ms:220},
  log:{from:'translateY(13px)',ms:220},
  mulligan:{from:'translateY(19px) scale(.98)',ms:270},
  finish:{from:'translateY(12px) scale(.94)',ms:325},
  fleet:{from:'translateY(16px) rotateX(-4deg) scale(.98)',ms:275},
  rules:{from:'translateY(12px) scale(.99)',ms:210},
  leave:{from:'translateY(9px) scale(.98)',ms:190}
};
function cancelMotion(node){node?.getAnimations().forEach(animation=>animation.cancel());}
function motion(node,frames,ms,done){
  if(reducedFx()){done?.();return;}
  const a=node.animate(frames,{duration:ms,easing:'cubic-bezier(.2,.72,.22,1)',fill:'both'});
  a.onfinish=()=>{a.cancel();done?.();};
}
let passageTimer;
function changeScene(entering){
  const strips=byId('scenePass');
  clearTimeout(passageTimer);
  strips.className='scene-pass';
  strips.hidden=true;
  if(reducedFx())return;
  strips.hidden=false;
  strips.getBoundingClientRect();
  strips.classList.add(entering?'inbound':'outbound');
  passageTimer=setTimeout(()=>{strips.hidden=true;},690);
  const subjects=entering?[byId('opponentHUD'),byId('playerHUD')]:
    [document.querySelector('.home-title'),document.querySelector('.hero-deck')];
  subjects.forEach((node,index)=>{
    cancelMotion(node);
    motion(node,[{opacity:.45,translate:(index?15:-15)+'px 0'},{opacity:1,translate:'0 0'}],360+index*70);
  });
}
function focusToken(node){
  if(!node)return [];
  return [...node.attributes].filter(a=>a.name==='id'||a.name.startsWith('data-'))
    .map(a=>[a.name,a.value]);
}
function restoreFocus(scope,token){
  if(token.length){
    const selector=token.map(([name,value])=>'['+name+'="'+CSS.escape(value)+'"]').join('');
    const target=scope.querySelector(selector);
    if(target&&!target.disabled){target.focus({preventScroll:true});return true;}
  }
  return false;
}
function isolateTable(active){
  for(const node of [document.querySelector('.mast'),byId('home'),byId('battle'),byId('lessonBar')])node.inert=active;
}
function activeDialog(){
  const root=byId('modal');
  return root.querySelector(':scope > .deck-detail-layer > .dialog')||root.firstElementChild;
}
function dialog(kind, body, clazz='', trigger=null){
  const m=byId('modal'),opening=m.hidden||overlayClosing,changed=modal!==kind;
  const previous=activeDialog(), scroll=previous?.scrollTop||0;
  const outgoingBounds=!opening&&changed&&!reducedFx()?previous?.getBoundingClientRect():null;
  const currentFocus=document.activeElement;
  const keepFocus=!changed&&previous?.contains(currentFocus);
  const token=keepFocus?focusToken(currentFocus):[];
  const layered=kind==='detail'&&(modal==='deck'||(modal==='detail'&&deckInspector));
  let stage=m;
  if(layered){
    stage=m.querySelector(':scope > .deck-detail-layer');
    if(!stage){
      const deck=m.firstElementChild;
      const anchor=deck.contains(trigger)?trigger:deck.contains(currentFocus)?currentFocus:null;
      deckInspector={deck,anchor,token:focusToken(anchor),page:fleetFilter.page,
                     featured:state.featured_ship,earned:[...earnedTitles].join('|')};
      duelBook.stop(byId('fileGrid').parentElement);
      deck.inert=true;
      deck.setAttribute('aria-hidden','true');
      deck.removeAttribute('aria-modal');
      stage=document.createElement('div');
      stage.className='deck-detail-layer';
      m.append(stage);
    }
    cancelMotion(stage);
    stage.inert=false;
  }else{
    deckInspector=null;
  }
  if(opening&&m.hidden)overlayOrigin=currentFocus;
  if(opening||changed)cancelMotion(m);
  overlayEpoch++;overlayClosing=false;modal=kind;
  closeInspect();clearForecast();
  if(!byId('soundPanel').hidden)soundPanel(false);
  stage.innerHTML='<section class="dialog '+clazz+'" data-overlay="'+kind+'" role="dialog" aria-modal="true" tabindex="-1">'+body+'</section>';
  const panel=stage.firstElementChild, heading=panel.querySelector('h2');
  DuelNotices.mount();
  if(heading){heading.id=layered?'deckDetailTitle':'overlayTitle';panel.setAttribute('aria-labelledby',heading.id);}
  m.hidden=false;m.inert=false;isolateTable(true);
  if(!changed)panel.scrollTop=scroll;
  if(!restoreFocus(panel,token)&&(!keepFocus||document.activeElement===document.body))panel.focus({preventScroll:true});
  if(opening||changed){
    const profile=overlayProfiles[kind]||overlayProfiles.rules;
    if(!reducedFx())panel.classList.add('folio-arrived');
    if(opening)motion(m,[{opacity:0},{opacity:1}],175);
    if(layered)motion(stage,[{opacity:0},{opacity:1}],190);
    if(kind==='detail'){
      motion(panel,[{opacity:.45,transform:'translateY(16px) rotate(-.6deg)'},{opacity:1,transform:'none'}],265);
      motion(panel.querySelector('.detail-large'),[
        {transform:'translateY(20%) rotate(1.4deg)',clipPath:'inset(0 0 38% 0)',opacity:.5},
        {offset:.62,transform:'translateY(3%) rotate(-.35deg)',clipPath:'inset(0 0 6% 0)',opacity:1},
        {transform:'none',clipPath:'inset(0)',opacity:1}],430);
    }else if(outgoingBounds&&!layered){
      const next=panel.getBoundingClientRect();
      const dx=Math.max(-24,Math.min(24,(outgoingBounds.x-next.x)*.32));
      const dy=Math.max(-28,Math.min(28,(outgoingBounds.y-next.y)*.32));
      const scale=Math.max(.955,Math.min(1.035,outgoingBounds.width/Math.max(1,next.width)));
      motion(panel,[{opacity:.55,transform:'translate('+dx+'px,'+dy+'px) scale('+scale+')'},{opacity:1,transform:'none'}],220);
    }else motion(panel,[{opacity:.2,transform:profile.from},{opacity:1,transform:'none'}],profile.ms);
    if(kind==='mulligan'&&!reducedFx()){
      const cards=panel.querySelectorAll('.pick-cards .card');
      cards.forEach((card,i)=>{
        const travel=(cards.length-i-.6)*Math.min(card.offsetWidth*.74,72);
        card.animate([
          {opacity:0,transform:'perspective(740px) translate('+travel+'px,18px) rotateY(-54deg) rotate(6deg)',filter:'brightness(.73)'},
          {offset:.38,opacity:1,transform:'perspective(740px) translate('+travel*.42+'px,-5px) rotateY(-18deg) rotate(3deg)',filter:'brightness(.94)'},
          {transform:'none',opacity:1,filter:'brightness(1)'}
        ],{duration:440,delay:i*59+40,easing:'cubic-bezier(.22,.63,.27,1)',fill:'backwards'});
      });
    }
  }
}
function closeDialog(immediate=false){
  const m=byId('modal');
  if(m.hidden||overlayClosing&&!immediate)return;
  if(modal==='chart')DuelChartContacts.layout(null);
  const epoch=++overlayEpoch;
  const leaf=activeDialog();
  const pose=leaf&&!immediate&&!reducedFx()?getComputedStyle(leaf).transform:'none';
  overlayClosing=true;modal='';m.inert=true;
  cancelMotion(m);
  cancelMotion(activeDialog());
  cancelMotion(m.querySelector(':scope > .deck-detail-layer'));
  const finish=()=>{
    if(epoch!==overlayEpoch)return;
    overlayClosing=false;deckInspector=null;m.hidden=true;m.replaceChildren();isolateTable(false);
    DuelNotices.mount();
    const origin=overlayOrigin;overlayOrigin=null;
    if(origin?.isConnected&&!origin.disabled&&origin.getClientRects().length)origin.focus({preventScroll:true});
    else if(view)byId('logButton').focus({preventScroll:true});
  };
  if(immediate)finish();
  else{
    if(leaf)motion(leaf,[{transform:pose},{transform:'translateY(9px) scale(.984)'}],155);
    motion(m,[{opacity:1},{offset:.25,opacity:.92},{opacity:0}],155,finish);
  }
}

function pointGrid(p){return p?'ABCDEFGHIJ'[Math.max(0,Math.min(9,Math.floor(p.v*10)))]+String(1+Math.max(0,Math.min(9,Math.floor(p.u*10)))):'—';}
function siteOwner(owner){return owner===seat?'我方':owner===1-seat?'敌方':'中立';}
function mapPlate(q,full=false){
  const url=/^[A-Za-z0-9_-]+$/.test(q.map_id)?'maps/'+q.map_id+'.webp':'';
  const pct=n=>String(Math.max(0,Math.min(100,(Number(n)||0)*100)))+'%';
  const tracks=(q.routes?.[seat]||[]).filter(r=>!r.arrived).map(r=>{
    const berth=q.sectors?.zones?.find(z=>z.id===r.point)?.positions?.[seat]?.[cardByUid(r.uid)?.lane];
    const dest=berth?{u:berth[0],v:berth[1]}:q.points.find(p=>p.name===r.point);
    if(!dest)return '';
    const du=dest.u-r.u,dv=dest.v-r.v,angle=Math.atan2(dv,du);
    return '<i class="chart-course" aria-hidden="true" style="left:'+pct(r.u)+';top:'+pct(r.v)+';width:'+
      (100*Math.hypot(du,dv))+'%;transform:rotate('+angle+'rad)"></i>';
  }).join('');
  return '<span class="map-plate '+(full?'large':'')+'" style="'+(url?'background-image:url('+e(url)+')':'')+'">'+DuelSmoke.markers(q)+tracks+
    (full?DuelChartContacts.torpedoTracks(torpedoWaves(),seat):'')+(q.points||[]).map(p=>{
    const active=p.disputed||p.claimant!=null;
    const select=q.sectors?' data-view-sector="'+e(p.name)+'"'+(full?' role="button" tabindex="0"':''):'';
    return '<i'+select+' aria-label="'+e(p.name+' 点 · '+siteOwner(p.owner))+'" class="map-node '+(p.owner===seat?'ours':p.owner===1-seat?'theirs':'neutral')+(active?' active':'')+'" style="left:'+pct(p.u)+';top:'+pct(p.v)+';width:'+pct(2*p.radius_u)+';height:'+pct(2*p.radius_v)+'"><b>'+e(p.name)+'</b></i>';
  }).join('')+DuelChartContacts.render(q,full)+'</span>';
}
function scores(q){
  return '<span class="chart-scores"><i>我 '+e(q.score[seat])+'</i><small><span class="score-target-mark">/ </span>'+
    '<span class="score-target-copy">目标 </span>'+e(q.target)+'</small><i>敌 '+e(q.score[1-seat])+'</i></span>';
}
function formatClock(seconds){
  const whole=Math.max(0,Math.floor(seconds));
  return String(Math.floor(whole/60)).padStart(2,'0')+':'+String(whole%60).padStart(2,'0');
}
function chartCountdown(q,expanded=false){
  if(!Number.isFinite(q.remaining_seconds))return '';
  const remaining=formatClock(q.remaining_seconds);
  const total=Number.isFinite(q.total_seconds)?formatClock(q.total_seconds):'';
  const period=Number.isFinite(q.turn_cost_seconds)?formatClock(q.turn_cost_seconds):'';
  const label=expanded&&total?'<small>整场 '+e(total)+(period?' · 每结束一回合推进 '+e(period):'')+'</small>':'';
  return '<span class="chart-countdown'+(expanded?' expanded':'')+'" data-chart-remaining="'+e(q.remaining_seconds)+'">'+
    '<span>海图倒计时</span><b>'+e(remaining)+'</b>'+label+'</span>';
}
function renderChartHud(){
  const q=view?.conquest,btn=byId('chartHud');btn.hidden=!q;world.classList.toggle('with-chart',!!q);
  if(!q)return;
  btn.title=q.map_name+' · '+q.mode+' · 点击查看据点权重与跳分';
  const ours=(q.contacts||[]).filter(c=>c.status==='friendly'), enemy=(q.contacts||[]).filter(c=>c.status==='spotted');
  const clock=Number.isFinite(q.remaining_seconds)?'，海图剩余 '+formatClock(q.remaining_seconds):'';
  btn.setAttribute('aria-label','展开'+q.map_name+'海图，我方 '+q.score[seat]+'，敌方 '+q.score[1-seat]+clock);
  btn.innerHTML='<span class="chart-name">'+e(q.map_name)+' <i>↗</i></span><span class="chart-mode">'+e(q.mode)+'</span>'+mapPlate(q)+
    scores(q)+chartCountdown(q)+DuelSmoke.chartReadout(false)+'<span class="chart-objective">'+(q.pending_order?'密令已发 · '+e(DuelSectors.name(q.pending_order.point)):'第 '+e(q.round)+' 航段')+
    '<b>我方 '+ours.length+' · 接触 '+enemy.length+'</b></span>';
  if(byId('chartSmokeReadout'))btn.setAttribute('aria-describedby','chartSmokeReadout');
  else btn.removeAttribute('aria-describedby');
  if(modal==='chart'){
    const scroll=byId('modal').firstElementChild?.scrollTop||0;
    showChart();byId('modal').firstElementChild.scrollTop=scroll;
  }
}
function showChart(){
  const q=view?.conquest;if(!q)return;
  const dispatchable=new Set(dispatchChoices($active()).map(a=>a.point));
  const text=q.points.map(p=>{
    const progress=p.claimant!=null?' · '+siteOwner(p.claimant)+'占领 '+p.pressure+'/'+(p.owner==null?2:3):'';
    const button=dispatchable.has(p.name)?'<button type="button" data-chart-dispatch="'+e(p.name)+'" aria-label="调遣至 '+e(p.name)+' 点">调遣</button>':'';
    return '<li class="'+(p.disputed?'active':'')+'"><b>'+e(p.name)+' <small>'+pointGrid(p)+'</small></b><span>'+siteOwner(p.owner)+
      (p.disputed?' · 争夺中':'')+e(progress)+'</span><span>'+e(p.points_per_tick)+' 分 / '+e(p.interval_seconds)+' 秒</span><strong>+'+e(p.yield_points)+'</strong>'+button+'</li>';
  }).join('');
  const list=side=>(q.routes?.[side]||[]).map(s=>'<li><b>'+e(s.name)+'</b><span>'+pointGrid(s)+' · '+
    (s.arrived?e(DuelSectors.name(s.point))+'驻守':side===seat?'前往 '+e(DuelSectors.name(s.point))+' · '+s.eta+' 航段':'航行中')+'</span></li>').join('');
  const orders=q.pending_order?'<p>已密令 '+e(cardByUid(q.pending_order.uid)?.name||'友舰')+' 驶向 '+e(DuelSectors.name(q.pending_order.point))+'</p>':'';
  const routes='<div class="chart-routes">'+[seat,1-seat].map(side=>'<section><h3>'+(side===seat?'我方航迹':'已侦察敌舰')+'</h3><ul>'+
    (list(side)||'<li>暂无</li>')+'</ul></section>').join('')+'</div>';
  const sites='<div class="chart-key"><span>据点</span><span>原图跳分</span><span>航时收益</span></div><ul class="chart-sites">'+text+'</ul>';
  const exchanges=Object.entries(view.objective_previews||{}).map(([zone,shots])=>
    '<section><h3>'+e(zone)+' 点接敌预估</h3><ul>'+shots.map(s=>'<li><b>'+e(nameOf(s.card))+' → '+e(nameOf(s.target))+
      '</b><span>'+e([s.shell,'命中率 '+DuelTorpedoes.percent(s.hit_chance),DuelTorpedoes.accuracyText(s),
        s.ricochet_chance>0?'命中后跳弹 '+DuelTorpedoes.percent(s.ricochet_chance):'',armorNote(s),
        '预估造成 '+s.damage+' 点','期望 '+s.expected_damage].filter(Boolean).join(' · '))+'</span></li>').join('')+'</ul></section>').join('');
  const contacts=q.contacts||[], ghosts=contacts.filter(c=>c.status==='last_seen');
  const lastSeen=ghosts.length?'<section class="chart-routes"><div><h3>最后观测</h3><ul>'+ghosts.map(c=>
    '<li><b>'+e(c.label)+'</b><span>'+e(pointGrid(c))+' · 开局 '+e(formatClock(c.last_seen_elapsed_s))+'</span></li>').join('')+'</ul></div></section>':'';
  const key='<div class="contact-key"><span><i></i>我方</span><span><i class="spotted"></i>已点亮</span><span><i class="last_seen"></i>最后位置</span></div>';
  const step=view.lesson?.step,readChart=step==='contacts'||step==='map_control';
  const site=q.points.find(p=>p.name===view.lesson?.point);
  const guidance=step==='contacts'?'红色舰名是全队当前能看见的敌舰。雷达探明目标后，其他友舰也能在射程内攻击。敌舰灭点时白框只记住它最后出现的位置；可以预判投雷，定向炮击则要重新点亮。':
    step==='map_control'&&site?site.name+' 点现在由我方控制，每 '+site.interval_seconds+' 秒增加 '+site.points_per_tick+' 分。岛风可以驻守保住收入，也可以转点；在途时不贡献驻守权重，敌舰进点会切断跳分。':'';
  const zone=q.sectors?.zones.find(z=>z.id===DuelSectors.here()), local=zone?.id!=='home'&&zone;
  const brief=zone?'<p class="chart-sector-note"><b>'+e(zone.label)+'</b> · '+(local?'点宽 '+(2*local.radius_u*q.width_km).toFixed(1)+' km · ':'')+
    '相邻 '+e(zone.neighbors.map(DuelSectors.name).join('、'))+
    (local?'。争点权重 '+Object.entries(local.weight_by_class).map(([cls,n])=>e(classes[cls]||cls)+' '+e(n)).join(' / '):'')+'</p>':'';
  const details='<div class="chart-spread"><div>'+mapPlate(q,true)+key+brief+'</div><section>'+scores(q)+chartCountdown(q,true)+sites+orders+
    (exchanges?'<div class="chart-routes objective-forecasts">'+exchanges+'</div>':'')+routes+lastSeen+DuelSmoke.chartReadout(true)+'</section></div>';
  const rule='<p class="rule-desc">'+DuelTerms.render('每方回合末可下达一条密令。双方行动后同步航行一段，航速越高转点越快。同点舰队自动接战，幸存舰按权重争夺。中立点需 2 格，占领敌方据点需 3 格。敌方驻守会切断原点主跳分。每方首次取得同一据点得 50 分。')+'</p>';
  dialog('chart','<span class="sub">OPERATION CHART</span><h2>'+e(q.map_name)+'</h2>'+
                 (guidance?'<p class="chart-study">'+DuelTerms.render(guidance)+'</p>':'')+details+rule+
                 '<footer><button data-modal="close">返回牌桌</button>'+
                 (readChart?'<button data-lesson-chart-read>读图完成，继续</button>':'')+'</footer>','chart-dialog');
  DuelChartContacts.layout(activeDialog().querySelector('.map-plate.large'));
}
byId('chartHud').onclick=showChart;
byId('modal').addEventListener('click',ev=>{
  if(modal==='chart'&&ev.target.closest('[data-lesson-chart-read]')&&view?.lesson){
    const lesson=view.lesson;
    closeDialog(true);safeSend({type:'lessonRead',lesson_id:lesson.id,step:lesson.step});return;
  }
  const pick=ev.target.closest('[data-chart-dispatch]');
  if(modal!=='chart'||!pick)return;
  dispatchPoint=pick.dataset.chartDispatch;intent='contest';selected='';
  closeDialog(true);renderSelection();byId('rightRail').querySelector('[data-contest-ship]')?.focus({preventScroll:true});
});
byId('playerHUD').addEventListener('click',ev=>{
  if(ev.target.closest('[data-fleet-summary]'))showFleetSummary();
});
function showFleetSummary(){
  if(!view)return;
  const p=my();
  const metrics=[
    {label:'旗舰耐久',value:p.hp,max:p.max_hp??18,channel:'health'},
    {label:'指挥',value:p.energy,max:p.max_energy,channel:'command'},
    {label:'储备',value:p.reserve,channel:'reserve'},
    {label:'手牌 / 牌库',value:p.hand_count,max:p.deck_count,channel:'cards'}
  ];
  const items=metrics.map(({label,value,max,channel})=>{
    const meter=channel==='health'||channel==='command';
    const fill=meter?Math.max(0,Math.min(100,(value/Math.max(1,max))*100)):0;
    return '<div class="fleet-readout" data-channel="'+channel+'"><dt>'+label+'</dt><dd>'+
      '<b>'+e(value)+'</b>'+(max===undefined?'':'<small> / '+e(max)+'</small>')+'</dd>'+
      (meter?'<span class="fleet-meter" aria-hidden="true" style="--fleet-fill:'+fill+'%"></span>':'')+'</div>';
  }).join('');
  function vessel(c,lane){
    const slot='<span class="fleet-lane" aria-label="'+(lane+1)+' 号舰位">'+(lane+1)+'</span>';
    if(!c)return '<div class="fleet-vessel fleet-vacant" data-fleet-slot="'+lane+'">'+slot+'<span>空舰位</span></div>';
    const hull=art(c);
    return '<button type="button" class="fleet-vessel" '+rarityAttrs(c)+' data-fleet-unit="'+e(c.uid)+'" data-fleet-slot="'+lane+
      '" aria-label="'+e((lane+1)+' 号舰位 · 查看 '+c.name+' 详情')+'">'+slot+
      '<span class="fleet-hull" aria-hidden="true">'+(hull?'<img src="'+e(hull)+'" alt="">':'')+'</span>'+
      '<span class="fleet-vessel-name"><b>'+e(c.name)+'</b><small>'+e(classes[c.ship_class]||'舰船')+(c.in_transit?' · 转场中':'')+'</small></span>'+
      '<span class="fleet-vessel-stats"><span><i>火力</i><b>'+e(c.attack)+'</b></span><span><i>耐久</i><b>'+
      e(c.hp)+'<small> / '+e(c.max_hp)+'</small></b></span></span><span class="fleet-vessel-chevron" aria-hidden="true">›</span></button>';
  }
  const sectors=DuelSectors.enabled()?DuelSectors.ids().filter(id=>id==='home'||DuelSectors.lanes(p.board,id).length):['home'];
  const ships=sectors.map(id=>{
    const hulls=new Map(DuelSectors.lanes(p.board,id).map((c,index)=>[c.lane??index,c]));
    return (DuelSectors.enabled()?'<h4 class="fleet-sector-name">'+e(DuelSectors.name(id))+'</h4>':'')+
      fleetLanes().map(lane=>vessel(hulls.get(lane),lane)).join('');
  }).join('');
  const config=view.config;
  const commandLimits=Number.isInteger(p.opening_command)&&Number.isInteger(p.command_cap)?
    '<span>开局指挥 <b>'+e(p.opening_command)+'</b></span><span>整局指挥上限 <b>'+e(p.command_cap)+'</b></span>':'';
  const settings=config?'<div class="fleet-match-readout" aria-label="当前对局设置">'+matchOptions().map(([key,label,choices,,display])=>
    choices.includes(config[key])?'<span>'+label+' <b>'+e(display(config[key]))+'</b></span>':'').join('')+commandLimits+'</div>':'';
  dialog('fleet-sheet','<header class="fleet-summary-head"><img class="division-mark" src="folio_art/division-crest.webp" alt=""><h2>我方舰队</h2></header>'+
    '<div class="fleet-summary-paper"><dl class="fleet-readouts">'+items+'</dl>'+
    (p.flagship_lost?'<p class="fleet-disruption">旗舰已失联 · '+(p.command_penalty?'本回合补给减少 '+e(p.command_penalty)+' 点。':'')+
      (p.command_disruption_turns?'剩余 '+e(p.command_disruption_turns)+' 次补给受影响。':p.command_penalty?'下回合恢复全额补给。':'指挥补给已恢复。')+'</p>':'')+
    settings+'<div class="fleet-ships-heading"><h3>部署舰船</h3><b>'+
    p.board.length+' / '+(view.board_limit??boardLimit())+'</b></div><div class="fleet-ships">'+ships+
    '</div><footer><button data-modal="close">返回牌桌</button></footer></div>','fleet-summary');
}
function soloSettings(previous=null){
  if(!canSail())return;
  const saved=previous?.config||state.match_config||{}, limit=fleetShipKeys.size;
  const fields=matchOptions().map(([key,label,choices,initial,display])=>{
    const available=key==='ship_count'?choices.filter(n=>n<=limit):choices;
    const wanted=key==='ship_count'?Math.min(saved[key]??initial,limit):saved[key];
    const value=available.includes(wanted)?wanted:initial;
    return '<label><span>'+label+'</span><select data-match-option="'+key+'">'+available.map(n=>
      '<option value="'+n+'"'+(n===value?' selected':'')+'>'+e(display(n))+'</option>').join('')+'</select></label>';
  }).join('');
  const opponent='<label><span>对手强度</span><select data-solo-difficulty>'+Object.entries(state.solo_opponents).map(([id,plan])=>
    '<option value="'+e(id)+'"'+(id===(previous?.difficulty||state.difficulty||'cadet')?' selected':'')+'>'+e(plan.label)+'</option>').join('')+'</select></label>';
  const caps=Object.entries(classes).map(([key,label])=>'<label><span>'+e(label)+'</span><select data-class-limit="'+key+'">'+
    '<option value="">不限</option>'+Array.from({length:maximumRoster()+1},(_,n)=>'<option value="'+n+'"'+
      (saved.class_limits?.[key]===n?' selected':'')+'>'+(n===0?'禁用':n+' 艘')+'</option>').join('')+'</select></label>').join('');
  dialog('solo-settings','<header class="solo-settings-head"><h2>单人演习设置</h2></header>'+
    '<div class="solo-settings-fields">'+fields+opponent+'</div><fieldset class="class-limit-fields"><legend>每方舰种上限</legend>'+caps+
    '</fieldset><p class="solo-match-note" id="soloMatchNote" role="status"></p>'+
    '<footer><button class="secondary" data-modal="close">取消</button><button data-modal="startSolo">按规则编成</button></footer>','solo-settings');
  updateSoloSettings();
}
function currentSoloSettings(){
  const config=Object.fromEntries([...activeDialog().querySelectorAll('[data-match-option]')].map(field=>
    [field.dataset.matchOption,Number(field.value)]));
  config.class_limits=Object.fromEntries([...activeDialog().querySelectorAll('[data-class-limit]')].filter(field=>field.value!=='')
    .map(field=>[field.dataset.classLimit,Number(field.value)]));
  return config;
}
function updateSoloSettings(){
  const config=currentSoloSettings(),{ship_count:ships,honor_count:honors}=config;
  const plan=state.solo_opponents[activeDialog().querySelector('[data-solo-difficulty]').value];
  const grades=plan.grades.slice(0,ships);
  const shipsByGrade=Object.entries(grade).filter(([key])=>grades.includes(key)).map(([key,label])=>
    label+'×'+grades.filter(v=>v===key).length).join('、');
  const skills=plan.honors.slice(0,honors).map(card=>card.name+'（'+grade[card.rarity]+'）').join('、');
  const available=permittedShips(fleetShipKeys,config).length;
  const own='双方各编入 '+ships+' 艘舰，最多 '+honors+' 张成就牌。';
  const curated=Object.keys(config.class_limits).length>0;
  const bot=curated?plan.label+'对手按同一舰种上限编成。':plan.label+'对手舰卡为'+shipsByGrade+'。'+
    (honors?'对手成就牌为'+skills+'。':'本局关闭成就牌位。');
  byId('soloMatchNote').innerHTML=DuelTerms.render(own+bot+plan.tactics+
    (available<ships?' 当前账号按此规则最多可选 '+available+' 艘，请调整上限或参战舰数。':''),'',false);
  activeDialog().querySelector('[data-modal=startSolo]').disabled=available<ships;
}
function showDetails(c, trigger=null){
  if(!c)return;
  detailReturn=['deck','fleet-sheet'].includes(modal)?modal:deckInspector?'deck':'';
  const original=clientEquipment[String(c.ship_id)]||[];
  function list(slots){
    if(!Array.isArray(slots)||!slots.length)return '<p class="source-gap">本机资料未收录对应槽位。</p>';
    return '<ul class="native-slots">'+slots.map(row=>{
      if(typeof row==='string')return '<li>'+e(row)+'</li>';
      const choices=row.choices.map(x=>'<span class="native-choice">'+DuelAbilityArt.nativeIcon(x.icon)+e(x.label)+'</span>');
      return '<li><b>槽 '+e(row.slot)+'</b><div>'+choices.join('<small>或</small>')+'</div></li>';
    }).join('')+'</ul>';
  }
  let reference='';
  const equipmentTitle='原舰配备'+(equipmentBuild?' · 客户端 '+e(equipmentBuild):'');
  if(c.ship_class==='CV'){
    const wings=clientSquadrons[String(c.ship_id)];
    const selectedIndex=Array.isArray(wings)?wings.findIndex(w=>(w.type||'').includes('牌桌出击组')):-1;
    const details=Array.isArray(wings)&&wings.length?wings.map((w,i)=>
      '<details class="air-group" '+(i===Math.max(0,selectedIndex)?'open':'')+'><summary>'+
      e([w.name,w.type].filter(Boolean).join(' · '))+'</summary>'+list(w.slots)+'</details>').join(''):'<p class="source-gap">本机资料未收录该舰的中队配备。</p>';
    reference='<details class="ship-equipment cv-equipment"><summary>'+equipmentTitle+'</summary><div class="native-sheet"><section><h3>母舰消耗品</h3>'+list(original)+'</section><section><h3>航空中队消耗品</h3>'+details+'</section></div></details>';
  }else if(Array.isArray(original)&&original.length){
    reference='<details class="ship-equipment"><summary>'+equipmentTitle+'</summary>'+list(original)+'</details>';
  }
  const isAchievement=c.kind==='achievement';
  const signed=detailReturn==='deck'&&usedFleet&&isAchievement?
    '<span class="detail-unlock">'+(earnedTitles.has(c.key)?'已解锁':'未解锁')+'</span>':'';
  const base=baseOf(c),source=c.source_status==='client_only'?'客户端收录':c.source_status==='public_encyclopedia'?'公开百科':'';
  const hullImage=c.kind==='ship'?art(c):'';
  const artNote=hullImage.startsWith('native_fx/minimap_')?'舰种示意图':
    editionOf(c)&&hullImage==='hulls/'+c.base_key+'.webp'?'原型舰示意图':
    (c.art_status||artKinds?.[c.key])==='silhouette'?'客户端舰种图形':'';
  const labels=[editionOf(c)?(c.edition||'独立版本')+' · 继承 '+(base?.name||c.base_ship_id||c.base_key):'',source,c.test_ship?'测试舰 · 仅供演习':'',artNote].filter(Boolean);
  const lock=c.off_board?'<p class="lock-note">本舰已撤回。双方每个行动回合结束时，武器继续装填。其他舰装按各自的冷却计时。'+
    (isDeploymentLocked(c)?' 下个己方回合起可再次部署。':'')+'</p>':
    view&&isDeploymentLocked(c)&&my().hand.some(h=>h.uid===c.uid)?'<p class="lock-note">同一艘舰船本回合不可再次部署，下个己方回合可用。</p>':'';
  const meta=c.kind==='ship'?'<small class="file-index">'+e(c.ship_index||c.key)+'　/　'+e(c.ship_id||'')+'</small>':'';
  const photo='<div class="specimen" data-class="'+e(c.ship_class)+'">'+stockWear+'<div class="inspect-art'+artClass(c)+'" style="'+e(artStyle(c))+'">'+artMark(c)+'</div>'+rankRibbon(c)+meta+'</div>';
  const facts='<div class="duel-facts">'+cardFacts(c)+'</div>';
  const payload=c.ship_class==='CV'?reference+facts:facts+reference;
  const pinned=state.featured_ship===c.key;
  const pin=detailReturn==='deck'&&c.kind==='ship'&&fleetShipKeys.has(c.key)?
    '<button type="button" class="secondary pin-main-ship" data-featured-ship="'+e(pinned?'':c.key)+'">'+(pinned?'取消主力舰':'设为主力舰')+'</button>':'';
  const study=view?.lesson?.step==='belt'&&c.uid===view.lesson.cruiser;
  const back=study?'<button type="button" data-modal="readBelt">读懂防雷，继续</button>':'<button data-modal="dismissDetail">返回</button>';
  dialog('detail','<div class="detail-large" '+rarityAttrs(c)+'>'+photo+'<div><div class="detail-meta">'+
    e(c.kind==='ship'?'X · '+hullCaption(c):isAchievement?honorEmblems[c.achievement_group]?.[0]||'成就':names[c.kind])+
    rarityBadge(c)+signed+'</div><h2>'+e(c.name)+'</h2>'+printedStats(c)+recoveryReadout(c)+shellReadout(c)+combatReadout(c)+armorReadout(c)+aaNote(c)+
    (labels.length?'<div class="file-meta">'+labels.map(l=>'<span>'+e(l)+'</span>').join('')+'</div>':'')+
    lock+cardProse(c)+payload+'</div></div><footer>'+pin+back+'</footer>','detail-dialog',trigger);
  if(study){
    const row=[...activeDialog().querySelectorAll('.combat-readout dt')].find(el=>el.textContent==='舰中防雷')?.parentElement;
    row?.classList.add('belt-study');row?.scrollIntoView({block:'nearest'});
  }
  if(view&&c.uid)activeDialog().dataset.duelDetailUid=c.uid;
}
function rules(){duelBook.openManual();}
const recordDate=new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
function showHistory(){
  const names={win:'胜利',loss:'战败',draw:'平局'};
  const rows=matchHistory.map(row=>{
    const stamp=new Date(row.played_at),date=Number.isFinite(stamp.getTime())?recordDate.format(stamp):'—';
    const map=row.map_name?[row.map_name,row.mode_label].filter(Boolean).join(' · '):'';
    const score=Number.isFinite(row.score)&&Number.isFinite(row.enemy_score)?'比分 '+row.score+' : '+row.enemy_score:'旗舰 '+row.hp+' : '+row.enemy_hp;
    const series=row.best_of>1?'BO'+row.best_of+' 第 '+row.game_no+' 局 · '+(row.series_complete?'总比分':'系列比分')+' '+row.own_wins+'∶'+row.rival_wins:'';
    return '<li><b class="match-outcome '+e(row.winner)+'">'+e(names[row.winner]||'—')+'</b><span><strong>'+e(row.mode==='room'?'好友约战':'单人演习')+' · '+e(row.ruleset==='career'?'舰历规则':'标准规则')+'</strong><small>'+e([series,map,date].filter(Boolean).join('　'))+'</small></span><span class="match-score">'+e(score)+'<small>'+e(row.reason||('己方 '+row.turns+' 回合'))+'</small></span></li>';
  }).join('');
  dialog('history','<span class="sub">MATCH HISTORY</span><h2>对局记录</h2>'+(rows?'<ol class="match-list">'+rows+'</ol>':'<p>还没有已完成的演习。</p>')+'<footer><button class="secondary" data-modal="rules">交战规则</button><button data-modal="close">返回演习港</button></footer>');
}
function showLog(){
  if(!view)return;
  const previous=modal==='log'?byId('modal').querySelector('.event-log'):null;
  const follow=!previous||previous.scrollHeight-previous.scrollTop-previous.clientHeight<24;
  const top=previous?.scrollTop||0;
  dialog('log','<span class="sub">ACTION TRACK</span><h2>交战记录</h2><ol class="event-log">'+visibleEvents().map(ev=>'<li>'+e(eventText(ev,true))+'</li>').join('')+'</ol><footer><button data-modal="close">返回</button></footer>');
  const list=byId('modal').querySelector('ol');
  list.scrollTop=follow?list.scrollHeight:top;
}
function showMulligan(){
  const legal=$active().filter(a=>a.type==='mulligan');if(!legal.length||view.phase!=='mulligan')return closeDialog();
  const hand=my().hand;
  const caption=picks.size?'更换 '+picks.size+' 张':'确认起手';
  if(modal==='mulligan'){
    const panel=activeDialog(),cards=[...panel.querySelectorAll('.pick-cards .card')];
    if(cards.length===hand.length&&cards.every((card,i)=>card.dataset.uid===hand[i].uid)){
      for(const card of cards){
        const picked=picks.has(card.dataset.uid);
        card.classList.toggle('picked',picked);
        card.setAttribute('aria-pressed',String(picked));
      }
      panel.querySelector('[data-modal=confirmPick]').textContent=caption;
      return;
    }
  }
  const cards=hand.map(c=>cardHtml(c,'pick',picks.has(c.uid)?'picked':'').replace('type="button"','type="button" aria-pressed="'+picks.has(c.uid)+'"')).join('');
  dialog('mulligan','<header class="ready-heading"><h2>起手整备</h2><p>点击要更换的牌，未选中的牌将保留。</p></header><div class="pick-cards">'+cards+'</div><footer><button class="secondary exit-match" data-modal="leave">退出本局</button><button data-modal="keep" class="secondary">全部保留</button><button data-modal="confirmPick">'+caption+'</button></footer>','mulligan');
}
function seriesScore(series){
  if(watching())return 'BO'+series.best_of+' · 第 '+series.round+' 局 · 甲方 '+series.wins[0]+'∶'+series.wins[1]+' 乙方';
  return 'BO'+series.best_of+' · 第 '+series.round+' 局 · 我方 '+series.wins[seat]+'∶'+series.wins[1-seat]+' 对方';
}
function syncNextRound(){
  const button=activeDialog()?.querySelector('[data-modal=seriesReady]');
  if(!button||!view?.series)return;
  const ready=view.series.ready.includes(seat),other=view.series.ready.includes(1-seat);
  button.disabled=ready||!$active().some(a=>a.type==='series_ready');
  button.textContent=ready?'已就绪 · 等待对方':other?'对方已就绪 · 开始下一局':'准备下一局';
}
function showResult(){
  if(view?.phase!=='finished')return;
  const q=view.conquest, draw=view.winner==='draw', won=view.winner===seat;
  const outcome=draw?'draw':won?'victory':'defeat';
  const series=view.series?.best_of>1?view.series:null;
  const title=watching()?(draw?'本局平局':seatTitle(view.winner)+(series?.complete?'赢得系列赛':'获胜')):
    series&&series.complete?(won?'系列赛胜利':'系列赛失利'):
    draw?'演习平局':won?'演习胜利':'演习失利';
  const winner=won?'我方':'敌方', loser=won?'敌方':'我方';
  const reasons={
    '旗舰耐久归零':loser+'旗舰沉没',
    '敌方舰船全部击沉':loser+'全部舰船被击沉',
    '敌方比分归零':loser+'舰队比分归零',
    '对局时间耗尽，舰队比分领先':'海图时间耗尽 · '+winner+'比分领先',
    '对局时间耗尽，双方比分相同':'海图时间耗尽 · 双方比分相同'
  };
  const threshold=/^舰队比分达到 (\d+)$/.exec(view.victory_reason||'');
  const cause=threshold?winner+'舰队达到 '+threshold[1]+' 分':reasons[view.victory_reason]||view.victory_reason||'';
  const mapName=q?[q.map_name,q.mode].filter(Boolean).join(' · '):'舰炮演习';
  const mapStyle=q&&/^[a-zA-Z0-9_-]+$/.test(q.map_id)?' style="--report-map:url(maps/'+q.map_id+'.webp)"':'';
  // Only cards still publicly on the board can be pictured. Attribute a finishing
  // shot only when the authoritative terminal action records its flagship hit.
  const lastShot=view.victory_reason==='旗舰耐久归零'&&(view.events||[]).findLast(ev=>
    ev.revision===view.revision&&ev.type==='hit'&&ev.target==='flagship'&&ev.amount>0&&ev.seat===view.winner);
  const finisher=lastShot&&view.players[view.winner]?.board.find(c=>c.uid===lastShot.card);
  const survivor=finisher||my().board[0]||enemy().board.find(c=>!c.hidden);
  const hull=survivor&&art(survivor);
  const displayLabel=finisher?'击沉旗舰':my().board.includes(survivor)?'我方在场舰':'敌方在场舰';
  const figure='<div class="report-illustration" aria-hidden="true"><i class="report-azimuth"></i><i class="report-star"></i>'+
    (hull?'<img class="report-vessel" alt="" src="'+e(hull)+'">':'')+'</div>'+
    (hull?'<div class="report-hull-caption"><small>'+displayLabel+'</small><b>'+e(survivor.name)+'</b></div>':'');
  const sides=[seat,1-seat].map((side,i)=>{
    const name=state.names?.[side]||'', fleet=i?'敌方':'我方', player=view.players[side];
    return '<tr><th scope="row"><span class="report-side">'+fleet+'</span> <b>'+e(name==='我方指挥部'?'指挥部':name)+'</b></th>'+
      '<td>'+e(player.hp)+' / '+e(player.max_hp??18)+'</td><td>'+e(player.board.length)+' / '+(view.board_limit??boardLimit())+'</td>'+(q?'<td>'+e(q.score[side])+'</td>':'')+
      (Array.isArray(q?.losses)?'<td>'+e(q.losses[1-side])+'</td>':'')+'</tr>';
  }).join('');
  const lesson=view.lesson;
  const debrief=lesson?'<section class="lesson-debrief" aria-label="教学复盘"><strong>新手教学完成</strong><span>'+
    (lesson.point?'岛风首次受命前往 <b>'+e(lesson.point)+'</b> 点。':'')+
    (lesson.damage>0?'得梅因首次教学炮击造成 <b>'+e(lesson.damage)+'</b> 点伤害。':'')+
    '</span></section>':'';
  const content='<header class="report-hero"'+mapStyle+'><div class="report-mast"><span>'+e(mapName)+
    '</span><span>己方 '+e(my().turns)+' 回合</span></div>'+figure+
    '<div class="report-titles"><div class="report-word" aria-hidden="true">'+outcome.toUpperCase()+
    '</div><h2>'+title+'</h2>'+(cause?'<p>'+e(cause)+'</p>':'')+'</div></header>'+
    '<div class="report-paper">'+debrief+(series?'<div class="series-score-slip"><strong>'+e(seriesScore(series))+'</strong><small>'+
      e(series.complete?'系列赛结束':draw?'本局平局，双方交换先手重赛':'先胜 '+((series.best_of+1)/2)+' 局，下一局交换先手')+'</small></div>':'')+
    '<table aria-label="双方最终战绩"><thead><tr><th scope="col">参战舰队</th><th scope="col">旗舰耐久</th><th scope="col">在阵舰船</th>'+
    (q?'<th scope="col">舰队比分</th>':'')+(Array.isArray(q?.losses)?'<th scope="col">击沉舰船</th>':'')+
    '</tr></thead><tbody>'+sides+'</tbody></table><footer><button class="secondary" data-modal="log">回看交战记录</button>'+
    (state.mode==='room'?'<button data-modal="roomLobby">返回房间</button>':'')+
    (series&&!series.complete?(watching()?'':(state.mode==='room'?'':'<button class="secondary" data-modal="leave">退出系列赛</button>')+'<button data-modal="seriesReady">准备下一局</button>'):
      state.mode==='room'?'':'<button data-modal="home">返回演习港</button>')+'</footer></div>';
  dialog('finish',content,'result result-report report-'+outcome+(hull?' has-vessel':''));
  syncNextRound();
  if(!reducedFx()){
    const report=byId('modal').firstElementChild;
    report.classList.add('report-enter');
    window.setTimeout(()=>report.classList.remove('report-enter'),1050);
  }
}
function leave(){
  if(state.mode==='room'){
    if(watching()||!view||view.series?.complete)return safeSend({type:'lobby'});
    dialog('leave','<h2>弃赛并留在房间？</h2><p>本轮 BO 将中止，两席重新开放报名。</p>'+
      '<footer><button class="secondary" data-modal="stayInMatch">继续对局</button>'+
      '<button class="confirm-exit" data-modal="withdrawSeries">确认弃赛</button></footer>','leave-dialog');
    activeDialog().querySelector('[data-modal=stayInMatch]').focus();
    return;
  }
  if(!view||view.phase==='finished'&&view.series?.complete!==false)return goHome();
  const consequence=view.series?.best_of>1?'确认后中止本次系列赛，已完成的单局保留在战历中。':
    state.mode==='room'?'确认后将离开联机房间，返回演习港。':'确认后将结束本次演习，返回演习港。';
  dialog('leave','<h2>'+(view.series?.best_of>1?'退出系列赛？':'退出本局？')+'</h2><p id="leaveDescription">'+consequence+'</p><footer>'+
    '<button class="secondary" data-modal="stayInMatch">继续对局</button>'+
    '<button class="confirm-exit" data-modal="confirmExit">确认退出</button></footer>','leave-dialog');
  const prompt=byId('modal').firstElementChild;
  prompt.setAttribute('role','alertdialog');
  prompt.setAttribute('aria-describedby','leaveDescription');
  prompt.querySelector('[data-modal=stayInMatch]').focus({preventScroll:true});
}
function stayInMatch(){
  if(view?.phase==='mulligan'&&$active().some(a=>a.type==='mulligan'))showMulligan();
  else if(view?.phase==='finished')showResult();
  else closeDialog();
}
function goHome(){closeDialog();safeSend({type:'home'});}
let featured='dawn';
const featuredFallback={tide:{name:'基林',ship_class:'DD',cost:2,attack:3,hp:4,text:'下个己方回合起可攻击，每回合一次。'},cape:{name:'马赛',ship_class:'CA',cost:4,attack:3,hp:4,text:'登场可对一艘敌舰造成 2 点伤害。'},dawn:{name:'大和',ship_class:'BB',cost:5,attack:5,hp:7,text:'高耐久主力舰，适合守护旗舰或压制敌舰。'}};
const album=byId('album'), heroDeck=album.closest('.hero-deck'), home=byId('home');
const albumInterval=4600;
let albumKeys=[], albumScope='', albumTimer=0, albumTurn=null;
let albumPanelActive=true;
function albumCard(key){
  return catalogIndex.get(key)||(featuredFallback[key]&&{...featuredFallback[key],key,kind:'ship',rarity:'白'});
}
function feature(key){
  const c=albumCard(key);if(!c)return;featured=key;
  const img=byId('albumHull'), url=art(c);
  if(url){if(img.getAttribute('src')!==url)img.src=url;img.hidden=false;}else img.hidden=true;
  img.alt=c.name+'舰体';byId('albumCost').textContent=c.cost;byId('albumName').textContent=c.name;
  album.dataset.rarity=c.rarity;album.dataset.class=c.ship_class;album.dataset.kind='ship';
  byId('albumType').textContent='X / '+c.ship_class;
  byId('albumCorner').innerHTML=rankRibbon(c);
  byId('albumText').textContent=signatureOf(c)?.name||c.text;byId('albumStats').textContent='⚔ '+c.attack+'　 ♥ '+c.hp;
}
function scopedHulls(){
  const ships=orderedHulls.filter(c=>fleetShipKeys.has(c.key));
  const pinned=ships.find(card=>card.key===state.featured_ship);
  return pinned?[pinned,...ships.filter(card=>card!==pinned)]:ships;
}
function stopAlbumTurn(){
  if(!albumTurn)return;
  const {outgoing,enter,exit}=albumTurn;
  albumTurn=null;
  enter.cancel();exit.cancel();outgoing.remove();
  heroDeck.classList.remove('album-turning');
}
function turnAlbum(key){
  stopAlbumTurn();
  const outgoing=album.cloneNode(true);
  outgoing.removeAttribute('id');
  outgoing.querySelectorAll('[id]').forEach(node=>node.removeAttribute('id'));
  outgoing.setAttribute('aria-hidden','true');
  outgoing.inert=true;
  outgoing.classList.add('album-outgoing');
  album.before(outgoing);
  feature(key);
  heroDeck.classList.add('album-turning');
  const exit=outgoing.animate([
    {transform:'translate(0,0) perspective(1000px) rotateY(0) rotateZ(0)'},
    {offset:.42,transform:'translate(-7%,-2%) perspective(1000px) rotateY(32deg) rotateZ(-3deg)'},
    {offset:.88,opacity:1,transform:'translate(-11%,-3%) perspective(1000px) rotateY(79deg) rotateZ(-5deg)'},
    {opacity:0,transform:'translate(-11%,-3%) perspective(1000px) rotateY(90deg) rotateZ(-5deg)'}
  ],{duration:465,easing:'cubic-bezier(.35,.08,.38,1)',fill:'both'});
  const enter=album.animate([
    {transform:'translate(6%,3%) perspective(1000px) rotateY(-9deg) rotateZ(2deg)'},
    {transform:'translate(0,0) perspective(1000px) rotateY(0) rotateZ(0)'}
  ],{duration:515,easing:'cubic-bezier(.22,.64,.27,1)',fill:'both'});
  albumTurn={outgoing,enter,exit};
  enter.onfinish=()=>{if(albumTurn?.enter===enter)stopAlbumTurn();};
}
function albumCanRotate(){
  return albumPanelActive&&!document.hidden&&!home.hidden&&!home.inert&&!heroDeck.hidden&&
    !heroDeck.matches(':hover')&&!reducedFx()&&albumKeys.length>1;
}
function syncAlbumRotation(){
  if(!albumCanRotate()){
    clearTimeout(albumTimer);albumTimer=0;
    if(!albumPanelActive||document.hidden||home.hidden||home.inert||reducedFx())stopAlbumTurn();
    return;
  }
  if(albumTimer)return;
  const next=albumKeys[(albumKeys.indexOf(featured)+1)%albumKeys.length];
  const url=art(albumCard(next));
  const scope=albumScope, current=featured, ready=DuelArtCache.load(url);
  const timer=setTimeout(async()=>{
    await ready;
    if(albumTimer!==timer)return;
    albumTimer=0;
    if(albumCanRotate()&&albumScope===scope&&featured===current)turnAlbum(next);
    syncAlbumRotation();
  },albumInterval);
  albumTimer=timer;
}
function setAlbumPanelActive(active){albumPanelActive=active;syncAlbumRotation();}
heroDeck.addEventListener('mouseenter',syncAlbumRotation);
heroDeck.addEventListener('mouseleave',syncAlbumRotation);
document.addEventListener('visibilitychange',syncAlbumRotation);
reduced.addEventListener('change',syncAlbumRotation);
new MutationObserver(syncAlbumRotation).observe(home,{attributes:true,attributeFilter:['hidden','inert']});
function archiveTile(c){
  const ship=c.kind==='ship', isAchievement=c.kind==='achievement';
  const unlocked=isAchievement&&earnedTitles.has(c.key);
  const readonly=isAchievement&&(achievementFilter.scope==='all'||!unlocked);
  const chosen=ship?deckDraft.ships.has(c.key):isAchievement&&!readonly&&deckDraft.honors.has(c.key);
  const sig=signatureOf(c), ability=sig?.name||c.abilities?.[0]?.name;
  const banned=ship&&matchDraft?.config.class_limits?.[c.ship_class]===0;
  const status=banned?'本局禁用':readonly?'查看详情':chosen?'移出编成':ship||isAchievement?'编入或替换':'查看效果';
  const edition=editionOf(c)?'<span class="edition-stamp">'+e(c.edition||'版本舰')+'</span>':'';
  const pin=ship&&state.featured_ship===c.key?'<span class="main-ship-pin">主力舰</span>':'';
  const unlock=isAchievement?'<i class="archive-unlock">'+(unlocked?'已解锁':'未解锁')+'</i>':'';
  const slip=archiveSlip(c);
  return '<article class="deck-entry file-card" data-class="'+e(c.ship_class)+'" '+rarityAttrs(c)+'>'+
    '<button class="deck-card '+(chosen?'in-deck':'')+'" data-deck-card="'+e(c.key)+'" '+
    (readonly?'':'aria-pressed="'+chosen+'" ')+'aria-keyshortcuts="F" aria-description="点击插图、右键或按 F 查看资料" aria-label="'+e(c.name)+'，'+status+'">'+
    stockWear+rankRibbon(c)+(banned?'<span class="draft-ban">本局禁用</span>':'')+'<span class="photo-sheet'+(slip?' has-pocket':'')+'"><span class="gallery-art'+artClass(c)+'" style="'+e(artStyle(c))+'">'+
    (ship&&!art(c)?'<span class="no-plate">'+e(c.ship_id)+'</span>':artMark(c))+'</span><span class="foil-layer" aria-hidden="true"></span><i class="photo-corner"></i>'+pin+slip+'</span>'+
    '<span class="file-copy"><span class="file-overline"><i>'+e(ship?['X',hullCaption(c)].join(' / '):isAchievement?honorEmblems[c.achievement_group]?.[0]||'成就牌':names[c.kind])+'</i>'+archiveWordmark(c)+'</span>'+
    '<strong title="'+e(c.name)+'">'+e(c.name)+'</strong>'+
    '<span class="file-special" title="'+e(sig?.text||c.text)+'">'+e(ability||c.text)+
    (ship&&c.gun_caliber>0?'<small class="archive-caliber">'+e(c.gun_caliber)+' mm</small>':'')+'</span>'+
    '<span class="file-measures"><b>'+e(c.cost)+' '+e(cardCostUnit(c))+'</b>'+(isAchievement?unlock:'<i>'+e(ship?'⚔ '+c.attack+'　♥ '+c.hp:names[c.kind])+'</i>')+'</span></span>'+edition+
    '</button></article>';
}
function filteredCards(){
  if(tab==='support')return (state.catalog||[]).filter(c=>['order','reaction'].includes(c.kind));
  if(tab==='achievement'){
    const {scope,q,rarity,group}=achievementFilter;
    const words=q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const matches=(state.catalog||[]).filter(card=>{
      if(card.kind!=='achievement'||(scope==='earned'&&!earnedTitles.has(card.key)))return false;
      if((rarity&&card.rarity!==rarity)||(group&&card.achievement_group!==group))return false;
      const corpus=[card.name,card.achievement_id,card.text,card.requirement,card.achievement_requirement,
                    card.flavor,card.achievement_flavor].filter(Boolean).join(' ').toLocaleLowerCase();
      return words.every(word=>corpus.includes(word));
    });
    if(scope==='earned'){
      const tiers=Object.keys(grade);
      matches.sort((a,b)=>tiers.indexOf(b.rarity)-tiers.indexOf(a.rarity));
    }
    return matches;
  }
  const f=fleetFilter, words=f.q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return scopedHulls().filter(c=>{
    if(f.cls&&c.ship_class!==f.cls||f.rarity&&c.rarity!==f.rarity||f.source&&c.source_status!==f.source)return false;
    if(f.edition==='base'&&editionOf(c)||f.edition==='variant'&&!editionOf(c)||f.edition==='chosen'&&!deckDraft.ships.has(c.key))return false;
    if(!words.length)return true;
    const sig=signatureOf(c),base=baseOf(c);
    const corpus=[c.name,c.ship_id,c.ship_index,c.key,c.edition,nationOf(c),classes[c.ship_class],base?.name,
      sig?.name,sig?.text,...shipShells(c),...(c.abilities||[]).map(a=>a.name+' '+a.text)].filter(Boolean).join(' ').toLocaleLowerCase();
    return words.every(w=>corpus.includes(w));
  });
}
function rosterRows(keys){
  return [...keys].map((key,i)=>{
    const c=catalogIndex.get(key);if(!c)return '';
    const locked=deckSwap&&!canSwapRoster(key);
    return '<div class="roster-row" data-rarity="'+e(c.rarity)+'"><button type="button" class="roster-order" data-roster-up="'+e(key)+
      '" aria-label="'+e('将 '+c.name+' 提前一位')+'" title="'+e(i?'提前一位':'当前优先')+'" '+(i?'':'disabled')+'>'+String(i+1).padStart(2,'0')+'</button>'+
      '<button class="roster-member" data-deck-info="'+e(key)+'" title="查看 '+e(c.name)+'">'+e(c.name)+'<small>'+e(c.kind==='ship'?'X / '+c.ship_class+'　×1':names[c.kind]+'　×1')+'</small></button>'+
      '<button class="roster-adjust" data-roster="'+e(key)+'" aria-label="'+(deckSwap?'替换':'移出')+e(c.name)+'"'+(locked?' disabled':'')+'>'+(deckSwap?'换':'×')+'</button></div>';
  }).join('');
}
function achievementSlots(){
  return Math.min(matchDraft?.config.honor_count??maximumHonors,earnedTitles.size);
}
function permittedShips(keys,config){
  const counts={},allowed=[];
  for(const key of keys){
    const cls=catalogIndex.get(key)?.ship_class;
    if(!cls||!fleetShipKeys.has(key))continue;
    if((counts[cls]||0)>=(config.class_limits?.[cls]??maximumRoster()))continue;
    counts[cls]=(counts[cls]||0)+1;allowed.push(key);
  }
  return allowed;
}
function openMatchDeck(mode,config,difficulty){
  if(view||!state.fleet||!config)return;
  matchDraft={mode,config,difficulty,fleet:state.fleet,room_code:state.room_code,series_id:state.room_series_id};
  deckDraft={ships:new Set(permittedShips(state.lineup||[],config).slice(0,config.ship_count)),
    honors:new Set((state.achievements||[]).filter(k=>earnedTitles.has(k)).slice(0,achievementSlots()))};
  tab='ship';deckSwap='';fleetFilter=freshFilter();achievementFilter=freshAchievementFilter();drawDeck();
}
function cancelMatchDeck(){
  const previous=matchDraft;matchDraft=null;deckDraft=null;deckSwap='';
  if(previous.mode==='solo'){soloSettings(previous);return;}
  closeDialog(true);safeSend({type:'lobby'});
}
function validDeckDraft(){
  return deckDraft?.ships.size>=minimumRoster&&deckDraft.ships.size<=maximumRoster()&&deckDraft.honors.size<=achievementSlots()
    &&(!matchDraft||deckDraft.ships.size===matchDraft.config.ship_count&&permittedShips(deckDraft.ships,matchDraft.config).length===deckDraft.ships.size)
    &&[...deckDraft.ships].every(key=>fleetShipKeys.has(key))
    &&[...deckDraft.honors].every(key=>earnedTitles.has(key));
}
function drawDeckContents(resetScroll=false,previous=null,paperTurn=false){
  if(modal!=='deck')return;
  const grid=byId('fileGrid'), panel=byId('modal');
  duelBook.stop(grid.parentElement);
  const focus=document.activeElement, roster=byId('swappableRoster'), scroll=roster.scrollTop;
  const redrawFocus=grid.contains(focus)||roster.contains(focus)||byId('rosterIndex').contains(focus);
  const token=redrawFocus?focusToken(focus):[];
  const stack=filteredCards(), pages=Math.max(1,Math.ceil(stack.length/fleetPageSize));
  fleetFilter.page=Math.max(0,Math.min(pages-1,fleetFilter.page));
  const first=fleetFilter.page*fleetPageSize, cards=stack.slice(first,first+fleetPageSize);
  const key=JSON.stringify([tab,cards.map(c=>c.key)]);
  const changed=(previous?.key??grid.dataset.cardsKey)!==key;
  if(changed&&!previous&&!paperTurn)previous=duelBook.archivePrint(grid);
  const empty=tab==='ship'&&!fleetShipKeys.size?'该账号的快照中没有可用的 X 级舰船。'
    :tab==='achievement'&&achievementFilter.scope==='earned'&&!earnedTitles.size
      ?'该账号尚未解锁成就牌。<button data-all-achievements>查看成就总录</button>'
      :'没有符合条件的卡牌。<button data-clear-filter>清除筛选</button>';
  grid.innerHTML=cards.length?cards.map(archiveTile).join(''):'<div class="empty-files">'+empty+'</div>';
  grid.dataset.cardsKey=key;
  if(changed){
    duelBook.fadeCards(grid,previous,cards.map(art));
    if(first+cards.length<stack.length){
      const upcoming=stack.slice(first+cards.length,first+cards.length+fleetPageSize).map(art);
      setTimeout(()=>{
        if(modal==='deck'&&grid.isConnected&&grid.dataset.cardsKey===key)upcoming.forEach(DuelArtCache.load);
      },400);
    }
  }
  if(resetScroll)grid.scrollTop=0;
  byId('fileRange').textContent=stack.length?(first+1)+'–'+(first+cards.length)+' / '+stack.length:'0 / 0';
  byId('filePage').textContent=(fleetFilter.page+1)+' / '+pages;
  document.querySelector('[data-paging="-1"]').disabled=fleetFilter.page===0;
  document.querySelector('[data-paging="1"]').disabled=fleetFilter.page+1>=pages;
  const swappee=catalogIndex.get(deckSwap);
  const sections=[
    ['ships','出战舰船',deckDraft.ships,matchDraft?.config.ship_count??maximumRoster()],
    ['honors','成就牌',deckDraft.honors,achievementSlots()]
  ];
  byId('rosterIndex').innerHTML=sections.map(([id,label,cards,limit])=>
    '<button type="button" id="roster-heading-'+id+'" data-roster-section="'+id+'" aria-controls="roster-'+id+'">'+label+
    '<b>'+cards.size+' / '+limit+'</b></button>').join('');
  roster.innerHTML=sections.map(([id,label,cards])=>
    '<section id="roster-'+id+'" tabindex="-1" aria-labelledby="roster-heading-'+id+'">'+
    (swappee?.kind===(id==='ships'?'ship':'achievement')?'<div class="swap-note">用<b>'+e(swappee.name)+
      '</b>替换一张选牌 <button type="button" data-cancel-swap>取消</button></div>':'')+
    (rosterRows(cards)||'<p class="roster-empty">暂无'+label+'</p>')+'</section>').join('');
  if(swappee)jumpRosterSection(swappee.kind==='ship'?'ships':'honors');
  else roster.scrollTop=scroll;
  byId('saveFleet').disabled=!validDeckDraft()||Boolean(matchDraft?.submitting);
  if(redrawFocus&&!restoreFocus(panel,token))panel.firstElementChild.focus({preventScroll:true});
}
function jumpRosterSection(section,focus=false){
  const roster=byId('swappableRoster'), destination=byId('roster-'+section);
  if(!roster||!destination)return;
  roster.scrollTop+=destination.getBoundingClientRect().top-roster.getBoundingClientRect().top;
  if(focus)destination.focus({preventScroll:true});
}
function turnBookPage(delta){
  const manual=modal==='rules', attr=manual?'data-manual-step':'data-paging';
  const panel=byId('modal'), control=panel.querySelector('['+attr+'="'+delta+'"]');
  if(!control||control.disabled)return;
  const wasFocused=document.activeElement===control;
  if(manual)duelBook.stepManual(delta);
  else{
    soundCue(delta>0?'page':'page_back');
    duelBook.turn(byId('fileGrid').parentElement,delta,()=>{fleetFilter.page+=delta;drawDeckContents(true,null,true);});
  }
  if(wasFocused&&control.disabled)panel.querySelector('['+attr+'="'+(-delta)+'"]').focus({preventScroll:true});
}
function filterSelect(field, name, options){
  return '<select data-fleet-filter="'+field+'" aria-label="'+name+'"><option value="">'+name+'</option>'+options.map(([key,label])=>
    '<option value="'+e(key)+'" '+(fleetFilter[field]===key?'selected':'')+'>'+e(label)+'</option>').join('')+'</select>';
}
function achievementFilters(){
  const all=achievementFilter.scope==='all';
  const groups=new Set((state.catalog||[]).filter(card=>card.kind==='achievement').map(card=>card.achievement_group));
  function filter(field,name,options){
    return '<select data-achievement-filter="'+field+'" aria-label="'+name+'"><option value="">'+name+'</option>'+
      options.map(([key,label])=>'<option value="'+e(key)+'" '+(achievementFilter[field]===key?'selected':'')+'>'+e(label)+'</option>').join('')+'</select>';
  }
  return '<div class="fleet-filters achievement-filters">'+
    '<select data-achievement-filter="scope" aria-label="成就目录范围">'+
    '<option value="earned" '+(!all?'selected':'')+'>已解锁</option><option value="all" '+(all?'selected':'')+'>总录 · 只读</option></select>'+
    '<input id="achievementSearch" type="search" value="'+e(achievementFilter.q)+'" placeholder="名称、效果或达成条件" aria-label="搜索成就牌">'+
    filter('rarity','所有稀有度',Object.entries(grade))+
    filter('group','所有类型',Object.entries(honorEmblems).filter(([key])=>groups.has(key)).map(([key,[label]])=>[key,label]))+'</div>';
}
function drawDeck(){
  const previous=modal==='deck'?duelBook.archivePrint(byId('fileGrid')):null;
  if(!state.fleet){showFleetPicker();return;}
  if(!deckDraft)deckDraft={ships:new Set((state.lineup||[]).filter(key=>fleetShipKeys.has(key))),
                          honors:new Set((state.achievements||[]).filter(key=>earnedTitles.has(key)))};
  const compatiblePresets=Object.entries(presets).filter(([,p])=>p.keys.every(key=>fleetShipKeys.has(key))&&
    (!matchDraft||p.keys.length===matchDraft.config.ship_count&&permittedShips(p.keys,matchDraft.config).length===p.keys.length));
  const recommended=compatiblePresets.length?'<select data-preset aria-label="载入推荐编队"><option value="">预设编队</option>'+
    compatiblePresets.map(([k,p])=>'<option value="'+k+'">'+e(p.name)+'</option>').join('')+'</select>':'';
  const filters=tab==='ship'?'<div class="fleet-filters"><input id="fleetSearch" type="search" value="'+e(fleetFilter.q)+'" placeholder="舰名、舰号、弹种或舰装" aria-label="搜索舰名、舰号、弹种或舰装">'+
    filterSelect('cls','所有舰种',Object.entries(classes))+filterSelect('rarity','所有稀有度',Object.entries(grade))+
    filterSelect('edition','所有版本',[['base','独立设计'],['variant','换皮版本'],['chosen','已编入']])+
    filterSelect('source','所有来源',[['public_encyclopedia','公开百科'],['client_only','客户端收录']])+'</div>'
    :tab==='achievement'?achievementFilters():'';
  const account=pickableFleets().find(row=>String(row.id)===String(state.fleet));
  const scope=account?.label||account?.name||'映射账号';
  const hint=fleetShipKeys.size<minimumRoster?'<span class="deck-footnote">当前账号需至少 6 艘可用 X 级舰船才可出战。</span>':'';
  const constraints=matchDraft?Object.entries(matchDraft.config.class_limits||{}).map(([cls,n])=>e(classes[cls])+(n?' ≤ '+n:'禁用')):[];
  const capNote=matchDraft?'<p class="draft-class-limits">'+(constraints.join(' · ')||'本局舰种不限')+
    (permittedShips(fleetShipKeys,matchDraft.config).length<matchDraft.config.ship_count?'。本账号可用舰船不足以满足本局规则。':'')+'</p>':'';
  const submitText=matchDraft?(matchDraft.mode==='room'?'提交并准备':'开始演习'):'保存编成';
  const total=(state.catalog||[]).filter(card=>card.kind==='achievement').length;
  const count=tab==='achievement'?'<b>'+earnedTitles.size+'</b> / '+total+' 张已解锁':'<b>'+fleetShipKeys.size+'</b> 艘 X 级舰';
  const fittings=['top-left','top-right','bottom-left','bottom-right']
    .map(corner=>'<i class="folio-hardware '+corner+'" aria-hidden="true"></i>').join('');
  dialog('deck',fittings+
    '<header class="folio-top"><div><span class="sub">FLEET REGISTER</span><h2>编成牌库</h2></div><span class="catalog-count"><small>'+e(scope)+'</small> '+count+'</span></header>'+
    '<div class="file-tabs">'+[['ship','舰船档案'],['achievement','成就牌'],['support','勤务与反应']].map(x=>'<button data-deck-tab="'+x[0]+'" aria-pressed="'+(tab===x[0])+'">'+x[1]+'</button>').join('')+'</div>'+
    '<div class="folio-body"><section class="fleet-files">'+filters+'<div class="book-stage"><div class="deck-list" id="fileGrid" aria-label="舰卡列表"></div></div><div class="file-pagination"><span id="fileRange" aria-live="polite"></span><button data-paging="-1" aria-label="上一页">‹</button><b id="filePage"></b><button data-paging="1" aria-label="下一页">›</button></div></section>'+
    '<aside class="lineup-folder"><h3>'+(matchDraft?'本局编成':'当前编成')+'</h3>'+capNote+recommended+
    '<nav id="rosterIndex" aria-label="编成名额"></nav><div id="swappableRoster" role="region" aria-label="已编入卡牌" tabindex="0"></div></aside></div>'+
    '<footer>'+(matchDraft?'':'<button class="secondary" data-modal="query">战绩查询</button>')+hint+
    '<button class="secondary" data-modal="close">'+(matchDraft?(matchDraft.mode==='room'?'返回房间':'返回规则'):'取消')+'</button>'+
    '<button id="saveFleet" data-modal="saveDeck">'+submitText+'</button></footer>','gallery-dialog');
  drawDeckContents(false,previous);
}
function canSwapRoster(key){
  const c=catalogIndex.get(key),incoming=catalogIndex.get(deckSwap);
  if(!c||!incoming||c.kind!==incoming.kind)return false;
  if(c.kind==='achievement')return earnedTitles.has(incoming.key)&&deckDraft.honors.has(key);
  if(!deckDraft.ships.has(key))return false;
  const next=[...deckDraft.ships].map(k=>k===key?deckSwap:k);
  return !matchDraft||permittedShips(next,matchDraft.config).length===next.length;
}
function replacePicked(key){
  if(!canSwapRoster(key))return;
  const section=catalogIndex.get(key).kind==='ship'?'ships':'honors';
  deckDraft[section]=new Set([...deckDraft[section]].map(entry=>entry===key?deckSwap:entry));
  deckSwap='';drawDeckContents();
}
function advanceRoster(key){
  if(!deckDraft)return;
  const section=deckDraft.ships.has(key)?'ships':'honors',entries=[...deckDraft[section]];
  const i=entries.indexOf(key);
  if(i<=0)return;
  [entries[i-1],entries[i]]=[entries[i],entries[i-1]];
  deckDraft[section]=new Set(entries);
  drawDeckContents();
}
function deckClick(key, trigger=null){
 const c=catalogIndex.get(key);if(!c)return;
 if(c.kind==='ship'&&!fleetShipKeys.has(key))return;
 if(c.kind!=='ship'&&c.kind!=='achievement'){showDetails(c,trigger);return;}
 if(c.kind==='achievement'&&!earnedTitles.has(key)){showDetails(c,trigger);return;}
 const set=c.kind==='ship'?deckDraft.ships:deckDraft.honors,limit=c.kind==='ship'?(matchDraft?.config.ship_count??maximumRoster()):achievementSlots();
 if(!set.has(key)&&matchDraft&&c.kind==='ship'&&matchDraft.config.class_limits?.[c.ship_class]===0){showDetails(c,trigger);return;}
 if(!limit){showDetails(c,trigger);return;}
 if(deckSwap&&set.has(key))return replacePicked(key);
 const classFull=matchDraft&&c.kind==='ship'&&permittedShips([...set,key],matchDraft.config).length===set.size;
 if(set.has(key))set.delete(key);else if(set.size>=limit||classFull){deckSwap=key;drawDeckContents();return;}else set.add(key);
 deckSwap='';drawDeckContents();
}
function fleetDate(row){
  if(!row?.date)return '';
  return '快照 '+String(row.date).slice(0,10);
}
function fleetShipStatus(row){
  if(row?.ships_status==='error')return '船仓读取失败';
  if(row?.ships_status==='not_fetched')return '船仓尚未读取';
  if(row?.ships_status==='unsupported')return '船仓数据不可用';
  return '';
}
function fleetOptionMeta(row){
  return [fleetRegions[row?.region]||'公开战绩',fleetDate(row)].filter(Boolean).join(' · ');
}
function pickableFleets(){
  return (state.fleets||[]).filter(row=>row&&row.id!=null&&String(row.id)!=='');
}
function renderAccountList(){
  const panel=byId('accountFiles');
  if(!panel)return;
  const rows=pickableFleets(), query=accountSearch.trim().toLocaleLowerCase();
  const active=String(state.fleet??''), current=String(state.suggested_fleet??'');
  const priority=row=>String(row.id)===active?2:String(row.id)===current?1:0;
  const source=rows.filter(row=>[row.label,row.name,row.region,fleetOptionMeta(row),fleetShipStatus(row)].some(value=>String(value||'').toLocaleLowerCase().includes(query)))
    .sort((left,right)=>priority(right)-priority(left));
  const token=panel.contains(document.activeElement)?focusToken(document.activeElement):[];
  const scroll=panel.scrollTop;
  panel.innerHTML=source.map(row=>{
    const id=String(row.id);
    const mark=id===active?'已映射':id===current?'当前查询':'';
    return '<button type="button" class="account-file'+(id===active?' active':'')+'" data-profile-pick="'+e(id)+'" '+
      (id===active?'aria-current="true" ':'')+(requestedFleet!==null?'disabled':'')+'><span class="account-monogram" aria-hidden="true">'+e((fleetRegions[row.region]||'战')[0])+'</span>'+
      '<span class="account-card-copy"><b>'+e(row.label||row.name||'公开账号')+'</b><small>'+e([fleetOptionMeta(row),fleetShipStatus(row)].filter(Boolean).join(' · '))+'</small></span>'+
      (mark?'<span class="account-mark">'+mark+'</span>':'')+'<span class="account-chevron" aria-hidden="true">›</span></button>';
  }).join('')||'<p class="account-empty">'+(rows.length?'没有符合筛选条件的快照。':'暂无可用快照。请先在战绩查询载入公开随机战账号。')+'</p>';
  panel.scrollTop=scroll;restoreFocus(panel,token);
}
function showFleetPicker(){
  if(view||state.mode==='room'&&!state.room_can_prepare)return;
  promptedFleet=true;
  if(modal!=='fleet')accountSearch='';
  const rows=pickableFleets();
  dialog('fleet','<h2>选择映射账号</h2><p>'+DuelTerms.render('编成牌库使用所选账号的公开随机战舰船记录。','',false)+'</p>'+
    (rows.length>5?'<input id="accountSearch" type="search" placeholder="筛选账号或区服" aria-label="筛选账号或区服" value="'+e(accountSearch)+'">':'')+
    '<div id="accountFiles" class="account-files" aria-label="可映射的本机账号快照"></div>'+
    (state.mode==='room'?'<footer><button class="secondary" data-modal="roomLobby">返回房间</button>'+
      '<button data-modal="query">打开战绩查询</button></footer>':
      '<footer><button class="secondary" data-modal="close">返回演习港</button>'+
      '<button class="secondary" data-lesson-entry>借舰开始教学</button>'+
      '<button data-modal="query">打开战绩查询</button></footer>'),'account-dialog');
  renderAccountList();
}
function chooseMapping(id){
  if(requestedFleet!==null||view||state.mode==='room'&&!state.room_can_prepare)return;
  if(!id||!pickableFleets().some(row=>String(row.id)===id))return;
  requestedFleet=id;
  if(!safeSend({type:'fleet',fleet:id,...(state.mode==='room'?{series_id:state.room_series_id}:{})})){requestedFleet=null;return;}
  if(modal==='fleet')renderAccountList();
  renderHome();
}
function returnFromDetails(){
  if(detailReturn==='fleet-sheet'){showFleetSummary();return;}
  if(detailReturn!=='deck'||!deckInspector){closeDialog();return;}
  if(overlayClosing)return;
  const cached=deckInspector;
  const layer=activeDialog().parentElement;
  const epoch=++overlayEpoch;
  overlayClosing=true;
  layer.inert=true;
  cancelMotion(layer);
  cancelMotion(activeDialog());
  motion(activeDialog().querySelector('.detail-large'),[{transform:'none'},{transform:'translateY(13%) rotate(.6deg)'}],185);
  motion(layer,[{opacity:1},{offset:.4,opacity:1},{opacity:0}],195,()=>{
    if(epoch!==overlayEpoch)return;
    layer.remove();
    cached.deck.inert=false;
    cached.deck.removeAttribute('aria-hidden');
    cached.deck.setAttribute('aria-modal','true');
    modal='deck';
    detailReturn='';
    deckInspector=null;
    overlayClosing=false;
    // The mounted archive remains intact unless fresh data changed its contents.
    if(cached.earned!==[...earnedTitles].join('|')){
      const scroll=byId('fileGrid').scrollTop;
      drawDeck();
      byId('fileGrid').scrollTop=scroll;
    }else if(cached.page!==fleetFilter.page||cached.featured!==state.featured_ship){
      drawDeckContents(cached.page!==fleetFilter.page);
    }
    const deck=activeDialog();
    if(cached.anchor?.isConnected&&!cached.anchor.disabled&&cached.anchor.getClientRects().length){
      cached.anchor.focus({preventScroll:true});
    }else if(!restoreFocus(deck,cached.token))deck.focus({preventScroll:true});
  });
}
byId('modal').addEventListener('click',ev=>{
  if(overlayClosing)return;
  if(deckInspector&&!activeDialog().contains(ev.target)){
    if(ev.target.classList.contains('deck-detail-layer'))returnFromDetails();
    return;
  }
  if(modal==='detail'&&chooseTorpedoAmmo(ev.target))return;
  const fleetUnit=ev.target.closest('[data-fleet-unit]');
  if(fleetUnit&&view){showDetails(my().board.find(c=>c.uid===fleetUnit.dataset.fleetUnit));return;}
  const account=ev.target.closest('[data-profile-pick]');
  if(account){chooseMapping(account.dataset.profilePick);return;}
  const featuredButton=ev.target.closest('[data-featured-ship]');
  if(featuredButton&&pendingFeatured===null){
    const key=featuredButton.dataset.featuredShip;
    if(key&&!fleetShipKeys.has(key))return;
    pendingFeatured=key;
    featuredButton.disabled=true;
    if(!safeSend({type:'featured-ship',key,fleet:state.fleet})){
      pendingFeatured=null;
      featuredButton.disabled=false;
    }
    return;
  }
  const details=ev.target.closest('[data-deck-info]');if(details)return showDetails(catalogIndex.get(details.dataset.deckInfo),details);
  const tabBtn=ev.target.closest('[data-deck-tab]');
  if(tabBtn&&tab!==tabBtn.dataset.deckTab){
    tab=tabBtn.dataset.deckTab;deckSwap='';fleetFilter.page=0;drawDeck();
    motion(byId('fileGrid'),[{opacity:.3,translate:'0 5px'},{opacity:1,translate:'none'}],180);
    return;
  }
  const chapter=ev.target.closest('[data-manual-jump]');
  if(chapter&&modal==='rules'){duelBook.showChapter(Number(chapter.dataset.manualJump));return;}
  const page=ev.target.closest('[data-paging],[data-manual-step]');
  if(page){turnBookPage(Number(page.dataset.paging??page.dataset.manualStep));return;}
  const priority=ev.target.closest('[data-roster-up]');if(priority)return advanceRoster(priority.dataset.rosterUp);
  const rosterSection=ev.target.closest('[data-roster-section]');if(rosterSection)return jumpRosterSection(rosterSection.dataset.rosterSection,true);
  const roster=ev.target.closest('[data-roster]');if(roster)return deckSwap?replacePicked(roster.dataset.roster):deckClick(roster.dataset.roster);
  if(ev.target.closest('[data-clear-filter]')){
    if(tab==='achievement'){
      achievementFilter={...freshAchievementFilter(),scope:achievementFilter.scope};fleetFilter.page=0;
    }else fleetFilter=freshFilter();
    drawDeck();
    return;
  }
  if(ev.target.closest('[data-all-achievements]')){
    achievementFilter.scope='all';fleetFilter.page=0;drawDeck();
    return;
  }
  if(ev.target.closest('[data-cancel-swap]')){deckSwap='';drawDeckContents();return;}
  const card=ev.target.closest('[data-deck-card]');
  if(card){
    const key=card.dataset.deckCard;
    if(ev.target.closest('.photo-sheet')||tab==='achievement'&&achievementFilter.scope==='all')return showDetails(catalogIndex.get(key),card);
    return deckClick(key,card);
  }
  const pick=ev.target.closest('[data-uid]');if(modal==='mulligan'&&pick){const id=pick.dataset.uid;if(picks.has(id))picks.delete(id);else picks.add(id);return showMulligan();}
  const k=ev.target.closest('[data-modal]')?.dataset.modal;
  if(k==='close'){if(matchDraft&&modal==='deck'){cancelMatchDeck();return;}closeDialog();deckDraft=null;}
  else if(k==='startSolo'&&modal==='solo-settings'){
    if(canSail())openMatchDeck('solo',currentSoloSettings(),activeDialog().querySelector('[data-solo-difficulty]').value);
  }
  else if(k==='dismissDetail'){returnFromDetails();}
  else if(k==='readBelt'&&view?.lesson?.step==='belt'){
    const id=view.lesson.id;
    closeDialog(true);safeSend({type:'lessonRead',lesson_id:id,step:'belt'});
  }
  else if(k==='seriesReady'&&modal==='finish'){emitAction($active().find(a=>a.type==='series_ready'));}
  else if(k==='roomLobby'){closeDialog(true);safeSend({type:'lobby'});}
  else if(k==='withdrawSeries'&&modal==='leave'&&!watching()){
    closeDialog(true);safeSend({type:'withdraw-series',series_id:state.room_series_id});
  }
  else if(k==='leave')leave();
  else if(k==='stayInMatch')stayInMatch();
  else if(k==='confirmExit'||k==='home')goHome();else if(k==='log')showLog();else if(k==='rules')rules();else if(k==='history')showHistory();
  else if(k==='query'){closeDialog(true);safeSend({type:'query'});}
  else if(k==='saveDeck'){
    if(matchDraft){
      if(!validDeckDraft()||matchDraft.submitting)return;
      const orders={fleet:matchDraft.fleet,lineup:[...deckDraft.ships],achievements:[...deckDraft.honors]};
      const packet=matchDraft.mode==='room'?{type:'room-deck',room_code:matchDraft.room_code,series_id:matchDraft.series_id,...orders}:
        {type:'solo',config:matchDraft.config,difficulty:matchDraft.difficulty,...orders};
      if(safeSend(packet)){matchDraft.submitting=true;byId('saveFleet').disabled=true;}
      return;
    }
    if(validDeckDraft()&&safeSend({type:'deck',lineup:[...deckDraft.ships],achievements:[...deckDraft.honors]})){
      closeDialog();deckDraft=null;
    }
  } else if(k==='keep'||k==='confirmPick'){
    const ids=k==='keep'?new Set():picks;
    const a=$active().find(a=>a.type==='mulligan'&&a.cards.length===ids.size&&a.cards.every(uid=>ids.has(uid)));
    if(a){emitAction(a);picks.clear();closeDialog();}
  }
});
byId('modal').addEventListener('contextmenu',ev=>{
  const node=ev.target.closest('[data-deck-card],[data-uid]');if(!node)return;ev.preventDefault();
  if(modal==='deck')showDetails(catalogIndex.get(node.dataset.deckCard),node);
});
byId('modal').addEventListener('toggle',ev=>{
  const details=ev.target;
  if(details instanceof HTMLDetailsElement&&details.open&&modal==='detail'){
    const inner=[...details.children].find(node=>node.tagName!=='SUMMARY');
    if(inner)motion(inner,[{opacity:.35,translate:'0 -4px'},{opacity:1,translate:'none'}],170);
  }
},true);
byId('modal').addEventListener('input',ev=>{
  if(ev.target.id==='accountSearch'){accountSearch=ev.target.value;renderAccountList();return;}
  if(!deckDraft)return;
  if(ev.target.id==='fleetSearch')fleetFilter.q=ev.target.value;
  else if(ev.target.id==='achievementSearch')achievementFilter.q=ev.target.value;
  else return;
  fleetFilter.page=0;drawDeckContents(true);
});
byId('modal').addEventListener('change',ev=>{
  if(modal==='solo-settings'&&ev.target.matches('[data-match-option],[data-class-limit],[data-solo-difficulty]')){updateSoloSettings();return;}
  if(!deckDraft)return;
  if(ev.target.matches('[data-achievement-filter]')){
    achievementFilter[ev.target.dataset.achievementFilter]=ev.target.value;
    if(ev.target.dataset.achievementFilter==='scope')deckSwap='';
    fleetFilter.page=0;drawDeckContents(true);return;
  }
  if(ev.target.matches('[data-fleet-filter]')){
    fleetFilter[ev.target.dataset.fleetFilter]=ev.target.value;fleetFilter.page=0;drawDeckContents(true);return;
  }
  if(!ev.target.matches('[data-preset]'))return;
  const p=presets[ev.target.value];
  if(p?.keys.every(key=>fleetShipKeys.has(key))){
    deckDraft.ships=new Set(p.keys);deckSwap='';tab='ship';fleetFilter=freshFilter();drawDeck();
  }
});
byId('album').addEventListener('click',()=>{
  if(fleetShipKeys.has(featured))showDetails(catalogIndex.get(featured));
});
byId('fleet').addEventListener('change',()=>chooseMapping(byId('fleet').value));
byId('fleetPicker').onclick=showFleetPicker;
byId('deckButton').onclick=()=>{
  if(!state.fleet)return;
  matchDraft=null;tab='ship';deckDraft=null;deckSwap='';fleetFilter=freshFilter();achievementFilter=freshAchievementFilter();drawDeck();
};
byId('soloButton').onclick=soloSettings;
byId('roomButton').onclick=()=>safeSend({type:'lobby'});
byId('roomDesk').onclick=()=>safeSend({type:'lobby'});
byId('watchSelector').onclick=ev=>{
  const button=ev.target.closest('[data-watch-seat]');
  if(!button||!watching()||Number(button.dataset.watchSeat)===seat)return;
  safeSend({type:'watch-seat',seat:Number(button.dataset.watchSeat),series_id:state.room_series_id});
};
byId('homeButton').onclick=()=>{if(state.mode==='room')safeSend({type:'lobby'});else if(view)leave();};
byId('exitMatch').onclick=leave;
byId('rulesButton').onclick=rules;byId('logButton').onclick=showLog;
window.addEventListener('keydown',ev=>{
  if(overlayClosing)return;
  if(modal==='deck'&&ev.key.toLowerCase()==='f'&&!ev.repeat&&!ev.ctrlKey&&!ev.metaKey&&!ev.altKey){
    const file=ev.target.closest?.('[data-deck-card]');
    if(file){ev.preventDefault();showDetails(catalogIndex.get(file.dataset.deckCard),file);return;}
  }
  if(modal==='deck' && CSS.supports('selector(select:open)') && document.querySelector('.gallery-dialog select:open'))return;
  if(!byId('soundPanel').hidden&&!byId('soundPanel').inert){if(ev.key==='Escape'){soundPanel(false);byId('soundButton').focus();}return;}
  if(!modal&&view&&!ev.repeat&&!ev.ctrlKey&&!ev.metaKey&&!ev.altKey&&
     !ev.target.closest?.('input,select,textarea,[contenteditable]:not([contenteditable="false"])')){
    if(ev.key.toLowerCase()==='f'&&(selected||hoverUid)){
      ev.preventDefault();
      const c=cardByUid(selected),ability=c&&my().board.includes(c)?functionEquipment(c,$active()):null;
      if(ability){
        if(!intent&&!locked&&view.phase==='main'&&view.actor===seat)activateEquipment(ability.key);
      }else showDetails(cardByUid(selected||hoverUid));
      return;
    }
    if(selected&&['1','2'].includes(ev.key)){const a=cardByUid(selected)?.abilities?.[Number(ev.key)-1];if(a&&($active().some(x=>x.type==='ability'&&x.card===selected&&x.ability===a.key)||missingCommand(selected,a.key))){ev.preventDefault();activateEquipment(a.key);}return;}
  }
  if((modal==='rules'||modal==='deck')&&['ArrowLeft','ArrowRight'].includes(ev.key)&&
     !ev.altKey&&!ev.ctrlKey&&!ev.metaKey&&!ev.shiftKey&&!ev.target.closest?.('input,select,textarea,[contenteditable="true"]')){
    ev.preventDefault();turnBookPage(ev.key==='ArrowRight'?1:-1);return;
  }
  if(ev.key==='Tab'&&modal){const panel=activeDialog();const focusable=[...panel.querySelectorAll('button:not(:disabled),summary,input,select,[tabindex="0"]')].filter(el=>el.getClientRects().length&&!el.closest('[inert]'));if(focusable.length){
    if(ev.shiftKey&&(document.activeElement===focusable[0]||document.activeElement===panel)){ev.preventDefault();focusable[focusable.length-1].focus();}
    else if(!ev.shiftKey&&document.activeElement===focusable[focusable.length-1]){ev.preventDefault();focusable[0].focus();}
  }}
  if(ev.key==='Escape'){
    if(dragging){stopDrag(true);selected='';renderSelection();}
    else if(modal==='deck'&&deckSwap){deckSwap='';drawDeckContents();}
    else if(modal==='deck'&&matchDraft){cancelMatchDeck();}
    else if(modal==='fleet'&&state.mode==='room'){closeDialog(true);safeSend({type:'lobby'});}
    else if(modal==='leave')stayInMatch();
    else if(modal){if(modal==='detail')returnFromDetails();else if(modal!=='mulligan')closeDialog();}
    else{selected='';intent='';DuelTorpedoes.reset();closeInspect();if(view)renderSelection();}
    ev.preventDefault();
  }
});

function rectangles(){
  const m=new Map();
  for(const n of document.querySelectorAll('#battle [data-uid]'))m.set(n.dataset.uid,n.getBoundingClientRect());
  for(const n of document.querySelectorAll('#rightRail [data-trap-seat]'))m.set('trap'+n.dataset.trapSeat,n.getBoundingClientRect());
  m.set('flag'+seat,byId('playerHUD').getBoundingClientRect());m.set('flag'+(1-seat),byId('opponentHUD').getBoundingClientRect());
  return m;
}
function center(rect){return rect?{x:rect.left+rect.width/2,y:rect.top+rect.height/2}:null;}
function dealIntoHand(previousCards){
  if(reducedFx()||!albumPanelActive||view.phase!=='main')return;
  const source=byId('playerHUD').querySelector('.flag-counter:last-child');
  if(!source)return;
  const start=center(source.getBoundingClientRect());
  const stageScale=byId('hand').getBoundingClientRect().height/byId('hand').offsetHeight;
  if(!stageScale)return;
  let dealt=0;
  for(const node of byId('hand').children){
    if(previousCards.has(node.dataset.uid))continue;
    const end=center(node.getBoundingClientRect());
    const dx=(start.x-end.x)/stageScale,dy=(start.y-end.y)/stageScale;
    const delay=Math.min(dealt++,4)*48;
    const back=document.createElement('i');
    back.className='draw-file-back';back.setAttribute('aria-hidden','true');
    const rect=node.getBoundingClientRect();
    back.style.cssText='left:'+rect.left+'px;top:'+rect.top+'px;width:'+rect.width+'px;height:'+rect.height+'px';
    byId('fx').append(back);
    const cover=back.animate([
      {opacity:0,transform:'translate('+dx*stageScale+'px,'+dy*stageScale+'px) rotate(9deg) scale(.32)'},
      {offset:.20,opacity:1},
      {opacity:1,transform:'perspective(720px) translate('+dx*stageScale*.38+'px,'+(dy*stageScale*.38-10)+'px) rotateY(87deg) rotate(4deg) scale(.82)'}
    ],{duration:185,delay,easing:'cubic-bezier(.28,.25,.46,.95)',fill:'backwards'});
    cover.onfinish=cover.oncancel=()=>back.remove();
    node.animate([
      {translate:dx*.38+'px '+(dy*.38-10/stageScale)+'px',rotate:'y -87deg',scale:'.82',opacity:0},
      {offset:.18,opacity:1},
      {translate:'0 0',rotate:'y 0deg',scale:'1',opacity:1}
    ],{duration:235,delay:delay+177,easing:'cubic-bezier(.2,.62,.22,1)',fill:'backwards'});
  }
}
function slotCenter(owner,lane){
  const row=byId(owner===seat?'allyRow':'enemyRow');
  return center(row.querySelector('[data-slot="'+lane+'"]')?.getBoundingClientRect());
}
function transient(cls,style,text,frames,duration,easing='cubic-bezier(.18,.7,.25,1)'){
  if(reducedFx())return;
  if(cls.includes('fx-banner'))byId('fx').querySelectorAll('.fx-banner').forEach(el=>el.remove());
  const n=document.createElement('div');n.className=cls;Object.assign(n.style,style);n.textContent=text||'';byId('fx').append(n);
  const a=n.animate(frames,{duration,easing,fill:'forwards'});a.onfinish=()=>n.remove();
  return n;
}
function burst(at,color,n=14){
  if(!at||reducedFx())return;
  for(let i=0;i<n;i++){const angle=i/n*Math.PI*2+.2,s=19+Math.random()*85;sparks.push({x:at.x,y:at.y,dx:Math.cos(angle)*s,dy:Math.sin(angle)*s,life:.5+Math.random()*.3,age:0,col:color});}
  if(!particleFrame){let last=performance.now();const cv=byId('particles'),ctx=cv.getContext('2d');
    function frame(now){const w=world.clientWidth,h=world.clientHeight;if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h}ctx.clearRect(0,0,w,h);let dt=Math.min(.07,(now-last)/1000);last=now;
      sparks=sparks.filter(p=>p.age<p.life);for(const p of sparks){p.age+=dt;p.x+=p.dx*dt;p.y+=p.dy*dt;p.dy+=38*dt;ctx.globalAlpha=Math.max(0,1-p.age/p.life);ctx.strokeStyle=p.col;ctx.lineWidth=1.6;ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(p.x-p.dx*.045,p.y-p.dy*.045);ctx.stroke();}ctx.globalAlpha=1;
      particleFrame=sparks.length?requestAnimationFrame(frame):0;
    }particleFrame=requestAnimationFrame(frame);
  }
}
function queueEffect(callback,delay){
  const timer=setTimeout(()=>{
    pendingEffects=pendingEffects.filter(item=>item!==timer);
    callback();
  },delay);
  pendingEffects.push(timer);
}
function clearEffects(){DuelCombat.clear();pendingEffects.forEach(clearTimeout);pendingEffects=[];releaseOrigin=null;byId('fx').replaceChildren();document.querySelectorAll('.lifted-card.retiring').forEach(n=>n.remove());clearForecast();sparks=[];}
reduced.addEventListener('change',()=>{
  world.classList.toggle('quiet',reducedFx());
  DuelTides.sync(view,view,seat,reducedFx());
  if(reducedFx()){DuelSectors.stopMotion();duelBook.stop(activeDialog()?.querySelector('.book-stage'));clearEffects();stopDrag();}
});
function wreckPlate(c,r){
  const plate=document.createElement('div');plate.className='wreck-plate';
  Object.assign(plate.style,{left:r.x+'px',top:r.y+'px',width:r.width+'px',height:r.height+'px'});
  plate.innerHTML=cardHtml(c,'board');const face=plate.firstElementChild;face.tabIndex=-1;face.removeAttribute('data-uid');plate.inert=true;plate.setAttribute('aria-hidden','true');
  return plate;
}
function deployment(c,origin,destination){
  if(!c||!origin||!destination)return;
  const start=center(origin),end=center(destination),dx=start.x-end.x,dy=start.y-end.y;
  const copy=wreckPlate(c,destination);
  copy.classList.add('deploy-flight');
  byId('fx').append(copy);
  const live=qUid(c.uid);
  live?.animate([{opacity:0},{offset:.83,opacity:0},{opacity:1}],{duration:375});
  const angle=dx<0?-3:3;
  const cardFlight=copy.animate([
    {transform:'perspective(700px) translate('+dx+'px,'+dy+'px) rotate('+angle+'deg) rotateX(9deg)',opacity:1,
      filter:'drop-shadow(3px 7px 5px #172b3099)'},
    {offset:.63,transform:'perspective(700px) translate('+dx*.12+'px,'+(dy*.12-6)+'px) rotate('+angle*.4+'deg) rotateX(4deg)',
      opacity:1,filter:'drop-shadow(2px 5px 4px #172b3080)'},
    {offset:.88,transform:'none',opacity:1,filter:'drop-shadow(0 1px 1px #172b3070)'},
    {transform:'none',opacity:0,filter:'drop-shadow(0 1px 1px #172b3050)'}
  ],{duration:375,easing:'cubic-bezier(.28,.64,.25,1)',fill:'both'});
  cardFlight.onfinish=()=>copy.remove();
  queueEffect(()=>{
    const foot={x:end.x,y:destination.bottom-4};
    transient('landing-wake',{left:foot.x+'px',top:foot.y+'px',width:destination.width+'px'},'',[
      {transform:'translate(-50%,-50%) scale(.34,.6)',opacity:.85},
      {transform:'translate(-50%,-50%) scale(1.42,1.2)',opacity:0}],370);
    burst(foot,'#b1e5d8',8);
  },245);
}
function reactionCard(event,railRect){
  if(!railRect)return;
  const sealed=event.type==='set',origin=center(railRect);
  const scale=Math.min(1,Math.max(.68,railRect.width/178));
  const width=Math.round(116*scale),height=Math.round(154*scale);
  const middle=byId('turnSignal').getBoundingClientRect();
  const end=sealed?origin:{x:Math.max(width*.6,origin.x-railRect.width*.61-width*.48),y:middle.top+middle.height/2};
  const stage=document.createElement('div');
  stage.className='reaction-fx '+(sealed?'trap-set':'trap-reveal');
  stage.inert=true;
  Object.assign(stage.style,{left:end.x-width/2+'px',top:end.y-height/2+'px',width:width+'px',height:height+'px'});
  const flip=document.createElement('div');
  flip.className='reaction-flip';
  const back=document.createElement('div');
  back.className='reaction-back sealed-back';
  back.innerHTML='<i>◇</i>';
  flip.append(back);
  if(!sealed){
    const face=document.createElement('div');
    face.className='reaction-face';
    const artwork=cardArtPath(event.key);
    if(artwork)face.style.setProperty('--card-art','url('+artwork+')');
    const name=catalogIndex.get(event.key)?.name||String(event.text||'反应牌').replace(/^发动\s*/,'');
    face.innerHTML='<small>反应发动</small><b>'+e(name)+'</b>';
    flip.append(face);
  }
  stage.append(flip);
  byId('fx').append(stage);
  if(!sealed)flip.animate([{transform:'rotateY(0deg)'},{offset:.16,transform:'rotateY(-8deg)'},{offset:.48,transform:'rotateY(183deg)'},{transform:'rotateY(180deg)'}],{duration:750,fill:'both',easing:'ease-in-out'});
  const dx=origin.x-end.x,dy=origin.y-end.y;
  const frames=sealed?[
    {opacity:0,transform:'translate(-30%,-20%) rotate(-12deg) scale(.78)'},{offset:.23,opacity:1},
    {offset:.72,opacity:1,transform:'translate(0,0) rotate(-3deg) scale(.34)'},{opacity:0,transform:'scale(.28)'}
  ]:[
    {opacity:.2,transform:'translate('+dx+'px,'+dy+'px) rotate(-8deg) scale(.35)'},{offset:.24,opacity:1,transform:'rotate(-4deg) scale(1.03)'},
    {offset:.43,transform:'rotate(1deg) scale(1)'},{offset:.82,opacity:1,transform:'none'},{opacity:0,transform:'translateY(7px) scale(.97)'}
  ];
  stage.animate(frames,{duration:sealed?425:1060,easing:'ease-out',fill:'both'}).onfinish=()=>stage.remove();
}
function hitFeedback(event,rect,held){
  const at=center(rect);
  if(!at)return;
  const node=held||((event.target==='flagship')?byId(event.target_seat===seat?'playerHUD':'opponentHUD'):qUid(event.target));
  const amount=Number(event.actual_damage??event.amount)||0;
  if(amount){
    node?.animate([{filter:'brightness(1)'},{offset:.22,filter:'brightness(1.28) sepia(.28)'},{filter:'brightness(1)'}],230);
    burst(at,'#e9bc79',9);
  }
  const savings=torpedoSavings(event);
  const result=event.missed?(event.evaded?'机动规避':'未命中'):
    amount?'−'+amount+(savings.length?' · '+savings.join(' / '):''):savings.join(' / ')||'未造成伤害';
  transient('damage-slip'+(event.missed?' missed':amount?'':' blocked'),{left:at.x+'px',top:(rect.top+rect.height*.23)+'px'},result,[
    {opacity:0,transform:'translate(-50%,4px) rotate(-7deg) scale(.8)'},{offset:.22,opacity:1,transform:'translate(-50%,0) rotate(-4deg) scale(1.04)'},
    {offset:.7,opacity:1},{opacity:0,transform:'translate(-50%,-13px) rotate(-4deg)'}],590,'linear');
}

function clearTorpedoContact(){
  clearTimeout(torpedoContactTimer);
  byId('torpedoContact').hidden=true;
}
function reportTorpedoContacts(contacts){
  if(!contacts.length)return;
  const notice=byId('torpedoContact');
  notice.querySelector('strong').textContent='盲雷命中'+(contacts.length>1?' ×'+contacts.length:'');
  notice.querySelector('span').textContent=(contacts.length>1?'合计伤害 ':'实际伤害 ')+contacts.reduce((sum,ev)=>sum+ev.amount,0);
  notice.hidden=false;
  positionBattleRail();
  window.DuelAudio?.event(contacts[0],seat);
  clearTimeout(torpedoContactTimer);
  torpedoContactTimer=setTimeout(()=>{notice.hidden=true;if(view)positionBattleRail();},5500);
}
function sinkCard(c,r){
  if(!r||!c||reducedFx())return;
  const plate=wreckPlate({...c,hp:0},r);
  plate.classList.add('sinking-hull');
  const water=document.createElement('i');water.className='waterline';plate.append(water);
  byId('fx').append(plate);
  const face=plate.firstElementChild;
  face.animate([{transform:'none',filter:'none'},{offset:.27,transform:'translateY(2%) rotate(-4deg)',filter:'saturate(.65)'},
    {transform:'translateY(106%) rotate(-18deg)',filter:'saturate(.15) brightness(.55)'}],{duration:800,fill:'both',easing:'ease-in'});
  water.animate([{transform:'scaleX(.08)',opacity:0},{offset:.28,opacity:.9},{offset:.7,opacity:.86,transform:'scaleX(1)'},{opacity:0,transform:'scaleX(1.18)'}],{duration:900,fill:'both'}).onfinish=()=>plate.remove();
  const pos=center(r);
  transient('sunk-seal',{left:pos.x+'px',top:(r.top+r.height*.54)+'px'},'击沉',[
    {opacity:0,transform:'translate(-50%,-52%) rotate(-14deg) scale(1.28)'},{offset:.19,opacity:1,transform:'translate(-50%,-50%) rotate(-9deg) scale(.98)'},
    {offset:.66,opacity:1},{opacity:0,transform:'translate(-50%,-28%) rotate(-9deg)'}],785,'linear');
}
function animateEvents(events,oldRects,oldCards){
  if(reducedFx()){events.forEach(ev=>window.DuelAudio?.event(ev,seat));return;}const now=rectangles();
  const currentCards=new Map(allCards().map(card=>[card.uid,card]));
  const findRect=(uid,owner)=>uid==='flagship'?now.get('flag'+owner):now.get(uid)||oldRects.get(uid);
  const sector=DuelSectors.enabled()?DuelSectors.here():null;
  const sameTable=()=>!sector||DuelSectors.here()===sector;
  const sectorKey=id=>id&&byId('sectorBar').querySelector('[data-view-sector="'+CSS.escape(id)+'"]');
  const keyCenter=id=>center(sectorKey(id)?.getBoundingClientRect());
  const markSector=id=>sectorKey(id)?.animate([{outline:'2px solid #f1cc83'},{outline:'2px solid transparent'}],460);
  function offTable(uid){
    const card=currentCards.get(uid);
    return sector&&card?.sector&&card.sector!==sector&&!card.in_transit?keyCenter(card.sector):null;
  }
  function course(ev){
    const origin=center(findRect(ev.card,ev.seat)),destination=center(findRect(ev.target,ev.target_seat??1-ev.seat));
    // At least one end belongs to this table. A public sector key is a chart
    // boundary, never a substitute ship or a location for a damage stamp.
    return {origin,destination,from:origin||(destination&&offTable(ev.card)),
      to:destination||(origin&&offTable(ev.target))};
  }
  const critical=events.filter(event=>['deploy','hit','sink','attack','initiative','react','order','finish','set','ability','trait',
    'heal','status','air_patrol','aa_fire','torpedo_launch','torpedo_arrival','torpedo_evaded','reposition'].includes(event.type));
  const held=new Map();
  for(const event of critical){
    const c=oldCards.get(event.card),r=oldRects.get(event.card);
    if(event.type==='sink'&&r&&c){const p=wreckPlate(c,r);byId('fx').append(p);held.set(event.card,p);}
  }
  for(const ev of events)if(!critical.includes(ev))window.DuelAudio?.event(ev,seat);
  const flight=events.find(ev=>ev.type==='ability'&&['flight','squadron'].includes(ev.effect||ev.ability));
  const carrier=flight&&(currentCards.get(flight.card)||oldCards.get(flight.card));
  const wing=carrier?.squadrons?.find(group=>group.key===flight.squadron);
  const flightCourse=flight&&course(flight);
  const patrol=flight&&sector&&DuelSectors.flights().find(p=>p.side===flight.seat&&
    p.sector===(flight.target==='flagship'?'home':currentCards.get(flight.target)?.sector)&&
    (p.side!==seat||p.carrier===flight.card));
  const airOrigin=patrol?(patrol.sector===sector?keyCenter(sector):null):flightCourse?.from;
  const release=flight&&DuelCombat.approach(flightCourse.to,airOrigin);
  const beat={deploy:290,react:355,hit:115,sink:145,aa_fire:275,torpedo_arrival:DuelCombat.travelTime.torpedo};
  let t=0, lastLanding=0, lastImpactEnd=0;
  for(const event of critical){
    if(event.type==='sink'||event.type==='finish')t=Math.max(t,lastLanding+70);
    const delay=t;
    const dropped=flight&&event.type==='hit'&&event.card===flight.card;
    const shotType=dropped&&event.impact==='air'?(wing?.kind==='Fighter'?'rocket':'bomb'):event.impact;
    const path=course(event);
    const shotTime=event.type==='hit'&&!event.wave_id&&shotType&&(dropped?release:path.from)&&path.to ?
      (DuelCombat.travelTime[shotType]||0):0;
    t+=event===flight?295:beat[event.type]||125;
    if(event.type==='hit')lastLanding=Math.max(lastLanding,delay+shotTime);
    if(event.type==='sink'||event.type==='hit')lastImpactEnd=Math.max(lastImpactEnd,delay+shotTime+(event.type==='sink'?900:590));
    queueEffect(()=>{
      if(!view)return;
      if(event.type!=='hit')window.DuelAudio?.event(event,seat);
      if(!sameTable()){
        if(event.type==='hit')window.DuelAudio?.event(event,seat);
        held.get(event.card)?.remove();return;
      }
      const from=path.from||((!sector||event.type==='order')?center(now.get('flag'+event.seat)):null);
      const to=['attack','initiative','hit','aa_fire'].includes(event.type)?path.to:path.destination;
      const tone=event.seat===seat?'#94fff1':'#ffb5a9';
      if(event.type==='deploy'){
        const toRect=now.get(event.card);if(!toRect)return;
        deployment(currentCards.get(event.card)||oldCards.get(event.card),oldRects.get(event.card)||oldRects.get('flag'+event.seat),toRect);
      }else if(event.type==='attack'||event.type==='initiative'){
        const activeShot=event.type==='attack'?event.initiative!=='defender':event.order==='defender';
        if(activeShot)DuelCombat.aim(from,to,tone);
      }
      else if(event.type==='torpedo_launch'&&path.origin){
        const direction=event.seat===seat?-1:1;
        const scale=Number(world.style.getPropertyValue('--screen'))||1;
        const exit=sector&&event.sector!==sector&&keyCenter(event.sector);
        DuelCombat.launch('torpedo',from,exit||{x:from.x,y:from.y+direction*86*scale});
      }else if(event.type==='torpedo_launch'&&sector&&event.seat===seat){
        const source=currentCards.get(event.card);
        if(source&&!source.in_transit)markSector(source.sector);
      }else if(event.type==='air_patrol'&&sector){
        markSector(event.sector);
      }else if(event.type==='torpedo_arrival'&&Array.isArray(event.lanes)&&
               (!DuelSectors.enabled()||event.sector===DuelSectors.here())){
        const direction=event.target_seat===seat?1:-1;
        const scale=Number(world.style.getPropertyValue('--screen'))||1;
        for(const lane of event.lanes){
          const at=slotCenter(event.target_seat,lane);
          if(!at)continue;
          DuelCombat.launch('torpedo',{x:at.x,y:at.y-direction*100*scale},at);
        }
      }else if(event.type==='withdraw'){
        const before=oldRects.get(event.card),after=now.get(event.card),node=qUid(event.card);
        if(before&&after&&node){
          const scale=Number(world.style.getPropertyValue('--screen'))||1;
          const dx=(before.left-after.left)/scale,dy=(before.top-after.top)/scale;
          motion(node,[{translate:dx+'px '+dy+'px',opacity:.60},{translate:'0 0',opacity:1}],350);
        }
      }else if(event.type==='reposition'){
        for(const uid of [event.card,event.swap_card]){
          const before=oldRects.get(uid), after=now.get(uid), node=qUid(uid);
          if(!node||!before||!after)continue;
          const scale=Number(world.style.getPropertyValue('--screen'))||1;
          const dx=(before.left-after.left)/scale;
          if(dx)motion(node,[{translate:dx+'px 0'},{translate:'0 0'}],270);
        }
      }
      else if(event.type==='torpedo_evaded'){
        const rect=findRect(event.target,event.target_seat);
        if(rect)hitFeedback(event,rect,held.get(event.target));
      }else if(event.type==='hit'){
        const rect=findRect(event.target,event.target_seat);
        const landing=event.missed&&rect?{x:rect.right+rect.width*.12,y:rect.top+rect.height*.64}:to;
        const travel=shotTime?DuelCombat.launch(shotType,(dropped&&release)||from,landing,Boolean(path.origin)):0;
        queueEffect(()=>{
          window.DuelAudio?.event(event,seat);
          if(!rect||!sameTable())return;
          if(!event.missed&&(event.impact||event.amount===0))DuelCombat.impact(event.impact,to,event.amount===0);
          hitFeedback(event,rect,held.get(event.target));
        },travel);
      }
      else if(event.type==='sink'){held.get(event.card)?.remove();sinkCard(oldCards.get(event.card),oldRects.get(event.card));}
      else if(event.type==='ability'||event.type==='trait'){
        const c=currentCards.get(event.card)||oldCards.get(event.card),a=c?.abilities?.find(a=>a.key===(event.ability||event.key))||c?.traits?.find(a=>a.key===event.key);
        const label=a?.name||event.text||'装备发动';
        const mechanic=event.effect||a?.effect||event.ability||event.key||'';
        const signatureFx={mend:'repair_party',supply:'repair_party',reveal:'radar',screening:'hydro',
          boost:'engine_boost',periscope:'dive',sub_surveillance:'hydro',hydrophone:'sonar_ping'};
        if(event===flight){
          if(release)DuelCombat.launch('air',airOrigin,release);
        }
        else if(event.ability==='signature'&&mechanic==='ambush')DuelCombat.honor('mines',to);
        else if(['torpedo','secondary','asw','strike','flank','strip'].includes(mechanic))DuelCombat.aim(from,to,tone);
        else if(!events.some(next=>next.type==='heal'&&next.card===event.card&&next.amount>0))
          DuelCombat.equipment(signatureFx[mechanic]||mechanic,to||from);
        if(mechanic==='creeping_smoke'&&event.target!==event.card)DuelCombat.equipment(mechanic,from);
        const banner=transient('fx-banner equip-banner',{},label,[{opacity:0,transform:'translate(-62%,-50%) skew(-8deg)'},{offset:.24,opacity:1},{offset:.76,opacity:1},{opacity:0,transform:'translate(-44%,-50%) skew(-8deg)'}],730);
        banner?.insertAdjacentHTML('afterbegin',DuelAbilityArt.icon(a||{key:event.ability||event.key,effect:event.effect},c));
      }else if(event.type==='react'||event.type==='set'){
        reactionCard(event,now.get('trap'+event.seat));
        if(event.type==='react'&&event.key==='bulwark'){
          const damage=events.find(next=>next.type==='hit'&&next.target_seat===event.seat);
          if(damage){
            const cover=center(findRect(damage.target,event.seat));
            DuelCombat.link('bulwark',center(now.get('trap'+event.seat)),cover);
            DuelCombat.honor('bulwark',cover);
          }
        }
      }else if(event.type==='heal' && event.amount>0){
        const airDrop=events.some(prior=>prior.card===event.card&&prior.type==='ability'&&prior.effect==='air_repair');
        DuelCombat.equipment(airDrop?'air_repair':'repair_party',to);
      }else if(event.type==='aa_fire'||(event.type==='status'&&event.key==='intercept')){
        const cross=DuelCombat.airDefense(path.origin,patrol?airOrigin:to,event.type==='status',event.readiness_loss>0);
        if(cross&&event.readiness_loss>0)transient('combat-readiness',
          {left:cross.x+'px',top:cross.y+'px'},'战备 −'+event.readiness_loss,[
            {opacity:0,transform:'translate(-50%,4px)'},{offset:.32,opacity:1},
            {offset:.72,opacity:1},{opacity:0,transform:'translate(-50%,-13px)'}],720);
      }else if(event.type==='status'&&event.key==='revealed'){
        DuelCombat.aim(from,to,'#abffda');
      }else if(event.type==='status'&&event.key==='sub_detected'){
        DuelCombat.aim(from,to,'#9de9ff');
        DuelCombat.equipment('hydro',to);
      }else if(event.type==='status'&&event.key==='hydrophone_contact'){
        DuelCombat.equipment('sonar_ping',to);
      }else if(event.type==='order'){
        const spec=catalogIndex.get(event.key);
        const isHonor=spec?.kind==='achievement';
        const label=isHonor?'成就发动':'指令发动';
        const artwork=spec?art(spec):cardArtPath(event.key)||DuelAbilityArt.scene(event.achievement_effect);
        if(isHonor){
          const marked=event.key==='watch'?center(now.get('trap'+(1-event.seat))):to;
          if(event.achievement_effect){
            const effect=event.achievement_effect;
            const cue={rally:'hero',blockade:'hero',ambush:'mines'}[effect];
            if(cue){
              DuelCombat.link(cue,from,marked);
              DuelCombat.honor(cue,marked);
            }else{
              const gear={reveal:'radar',designate:'radar',veil:'smoke',screen:'patrol',bulkhead:'armor'}[effect];
              if(gear)DuelCombat.equipment(gear,marked);
              if(effect==='fleet_screen')for(const ally of view.players[event.seat].board){
                DuelCombat.equipment('patrol',center(now.get(ally.uid)));
              }
              if(['strike','suppress','strip','flank','revenge','last_stand'].includes(effect))DuelCombat.aim(from,marked,tone);
              if(effect==='airstrike')DuelCombat.launch('air',from,marked);
            }
          }else{
            DuelCombat.link(event.key,from,marked);
            DuelCombat.honor(event.key,marked);
          }
        }
        const name=spec?.name;
        const banner=transient(artwork?'fx-banner fx-card-banner':'fx-banner',{},name?label+'　'+name:label,[{opacity:0,transform:'translate(-60%,-50%) skew(-7deg)'},{opacity:1,offset:.24},{opacity:1,offset:.69},{opacity:0,transform:'translate(-40%,-50%) skew(-7deg)'}],artwork?850:640);
        if(artwork)banner?.style.setProperty('--card-art','url('+artwork+')');
      }
    },delay);
  }
  return lastImpactEnd;
}
function canSail(){
  return Boolean(state.fleet)&&requestedFleet===null&&fleetShipKeys.size>=minimumRoster;
}
function renderHome(){
  const fleet=byId('fleet'),options=pickableFleets();
  const row=options.find(f=>String(f.id)===String(state.fleet));
  const hint='<option value="" disabled selected>请选择映射账号</option>';
  fleet.innerHTML=(row?'':hint)+options.map(f=>'<option value="'+e(f.id)+'">'+e(f.label||f.name||f.id)+(f.region?' · '+e(fleetRegions[f.region]||f.region):'')+'</option>').join('');
  fleet.value=row?String(row.id):'';
  const connected=state.mode==='room';
  byId('soloButton').disabled=!bridge||connected||!canSail();
  byId('roomButton').disabled=!bridge;
  byId('roomButton').querySelector('b').textContent=connected?'返回房间':'好友约战';
  byId('deckButton').disabled=connected||!row||requestedFleet!==null;
  fleet.disabled=connected||!bridge||!options.length||requestedFleet!==null;
  byId('fleetPicker').disabled=connected||!bridge;
  byId('fleetPicker').textContent=row?'切换映射账号':'选择映射账号';
  const shipStatus=fleetShipStatus(row);
  byId('fleetMeta').textContent=row?[fleetOptionMeta(row),
    shipStatus?shipStatus+'，请在战绩查询刷新账号':fleetShipKeys.size+' 艘可用 X 级舰',
    Number.isFinite(state.career_power)?'战力 '+state.career_power.toLocaleString('zh-CN'):'',
    state.career_command?'舰历指挥：开局 '+state.career_command.opening_command+'，上限 '+state.career_command.command_cap:'',
    !shipStatus&&fleetShipKeys.size<6?'出战需至少 6 艘舰船':''].filter(Boolean).join(' · ')
    :'选择公开战绩账号后可编成并出战。';
  const cards=row?scopedHulls():[];
  const keys=row?cards.map(card=>card.key):['dawn','tide','cape','flight'].filter(albumCard);
  const scope=JSON.stringify([row?.id,state.featured_ship,keys]);
  if(scope!==albumScope){
    clearTimeout(albumTimer);albumTimer=0;stopAlbumTurn();
    albumKeys=keys;albumScope=scope;
    featured=keys[0];
  }
  heroDeck.hidden=!keys.length;
  if(featured)feature(featured);
  syncAlbumRotation();
}
function receive(payload){
  let s;try{s=typeof payload==='string'?JSON.parse(payload):payload;}catch{return;}
  if(!s||typeof s!=='object')return;
  if(!s.view||s.view.revision!==view?.revision||s.reduced_motion||s.panel_active===false)DuelSectors.stopMotion();
  const old=view, oldRects=old?rectangles():new Map(),oldCards=new Map(allCards().map(c=>[c.uid,c]));
  const previousScreen=state.screen,previousRoomStatus=state.room_status,previousSeat=seat;
  const previousSeries=state.room_series_id,wasWatching=watching();
  let achievementsChanged=false;
  state=s;restoreAudio(s.audio);loadLocalSound(s.local_audio,s.native_audio,s.pacific_audio);
  if(Array.isArray(s.catalog))indexCatalog(s.catalog);
  if(Array.isArray(s.history))matchHistory=s.history.filter(row=>row&&typeof row==='object').slice(0,20);
  if(s.client_equipment)clientEquipment=s.client_equipment;
  if(s.equipment_build)equipmentBuild=s.equipment_build;
  if(Array.isArray(s.earned_titles)){
    const unlocked=new Set(s.earned_titles);
    achievementsChanged=unlocked.size!==earnedTitles.size||[...unlocked].some(key=>!earnedTitles.has(key));
    earnedTitles=unlocked;
    if(achievementsChanged&&s.screen==='home'&&deckDraft){
      const prior=matchDraft?[...deckDraft.honors]:(s.achievements||[]);
      deckDraft.honors=new Set(prior.filter(key=>earnedTitles.has(key)).slice(0,achievementSlots()));
      deckSwap='';
    }
  }
  if(s.art_kinds)artKinds=s.art_kinds;
  if(s.client_squadrons)clientSquadrons=s.client_squadrons;
  if(Object.hasOwn(s,'fleet')){
    if(usedFleet!==s.fleet){
      promptedFleet=false;
      deckDraft=null;
      deckSwap='';
      pendingFeatured=null;
      achievementFilter=freshAchievementFilter();
      if(modal==='deck'||(modal==='detail'&&detailReturn==='deck'))closeDialog(true);
    }
    usedFleet=s.fleet;
    fleetShipKeys=new Set(s.fleet_ship_keys||[]);
    const pinned=s.featured_ship||'';
    if(pendingFeatured!==null&&(pinned===pendingFeatured||s.message)){
      const applied=pinned===pendingFeatured;
      pendingFeatured=null;
      if(applied){
        fleetFilter.page=0;
        if(modal==='detail'&&detailReturn==='deck')returnFromDetails();
        else if(modal==='deck')drawDeckContents();
      }else if(modal==='detail'){
        const button=byId('modal').querySelector('[data-featured-ship]');
        if(button)button.disabled=false;
      }
    }
  }
  view=s.screen==='game'&&s.view?.players?.length===2?s.view:null;seat=view?.seat===1?1:0;world.classList.toggle('quiet',reducedFx());
  const cameraChanged=Boolean(old&&view&&(previousSeat!==seat||wasWatching!==watching()));
  const newSeries=Boolean(view&&old&&s.mode==='room'&&s.room_series_id!==previousSeries);
  if(cameraChanged||newSeries){
    DuelSectors.stopMotion();DuelSectors.clearReceipt();DuelTorpedoes.reset();DuelAudio.reset();
    stopDrag();clearEffects();closeInspect();closeDialog(true);picks.clear();inspectedWings.clear();shellChoices.clear();
    selected='';intent='';retainedSelection=null;expandedGear=null;reactionStamp='';
  }
  const nav=byId('watchSelector');
  nav.hidden=!view||!watching();
  world.classList.toggle('spectating',!!view&&watching());
  byId('roomDesk').hidden=!view||s.mode!=='room';
  if(!nav.hidden){
    for(const button of nav.querySelectorAll('button')){
      const side=Number(button.dataset.watchSeat),name=s.names?.[side]||seatTitle(side);
      button.querySelector('i').textContent=name;
      button.setAttribute('aria-pressed',String(side===seat));
      button.setAttribute('aria-label','观看'+seatTitle(side)+' · '+name);
      button.title=seatTitle(side)+' · '+name;
      button.disabled=s.room_status==='reconnecting'||s.room_pending===true;
    }
  }
  if(matchDraft){
    const roomDone=matchDraft.mode==='room'&&(s.mode!=='room'||s.room_code!==matchDraft.room_code||
      s.room_series_id!==matchDraft.series_id||s.room_seat==null||s.room_ready?.[s.room_seat]);
    if(view||roomDone||s.fleet!==matchDraft.fleet){
      matchDraft=null;deckDraft=null;
      if(modal==='deck'||modal==='detail'&&detailReturn==='deck')closeDialog(true);
    }else if(matchDraft.submitting&&s.message){
      matchDraft.submitting=false;if(modal==='deck')drawDeckContents();
    }
  }
  const inspected=modal==='detail'&&activeDialog()?.dataset.duelDetailUid;
  if(view&&inspected&&!cardByUid(inspected))closeDialog(true);
  if(typeof s.panel_active==='boolean'){
    window.DuelMusic?.setActive(s.panel_active);
    setAlbumPanelActive(s.panel_active);
  }
  window.DuelMusic?.setScene(!view?'port':view.phase==='finished'?'result':'battle');
  if(Array.isArray(s.music_tracks)){
    window.DuelMusic?.updateCatalog(s.music_tracks);
    if(s.music_tracks.length&&s.panel_active)window.DuelAudio?.unlock();
    musicStatus();
  }
  if(reducedFx()){
    duelBook.stop(activeDialog()?.querySelector('.book-stage'));
    for(const el of [byId('modal'),activeDialog(),byId('soundPanel')]){
      el?.getAnimations().forEach(animation=>animation.finish());
    }
  }
  clearTimeout(dispatchTimer);locked=false;
  DuelNotices.sync(s);
  world.classList.toggle('in-battle',!!view);world.classList.toggle('home-mode',!view);byId('battle').hidden=!view;byId('home').hidden=!!view;
  byId('exitMatch').hidden=!view||view.phase==='finished'||watching();
  byId('exitMatch').textContent=s.mode==='room'?'弃赛':'退出本局';
  byId('homeButton').title=s.mode==='room'?'打开房间大厅':'返回演习港';
  if(Boolean(old)!==Boolean(view))changeScene(Boolean(view));
  byId('mastLabel').textContent=view?((s.mode==='solo'?'单人演习':'好友约战')+'　/　'+
    (view.series?.best_of>1?seriesScore(view.series):s.ruleset==='career'?'舰历规则':'标准规则')):'舰桥演习室';
  if(view?.lesson)byId('mastLabel').textContent='新手教学局 · 借用舰队';
  if(view&&watching())byId('mastLabel').textContent='好友约战 · BO'+(view.series?.best_of||1);
  if(!view){
    DuelSectors.clearReceipt();
    clearTorpedoContact();
    DuelLesson.render(null);
    retainedSelection=null;
    paintTurnClock(null);
    DuelTides.sync(old,null,seat,reducedFx());
    if(old||previousScreen==='game'){window.DuelAudio?.reset();stopDrag();clearEffects();closeDialog();lastEventId=0;lastRevision=-1;picks.clear();selected='';intent='';DuelTorpedoes.reset();}
    if(requestedFleet!==null&&Object.hasOwn(s,'fleet')){
      const accepted=String(s.fleet??'')===requestedFleet&&!s.choose_fleet_on_entry;
      if(accepted||s.message){
        requestedFleet=null;
        if(accepted&&modal==='fleet')closeDialog();
      }
    }
    renderHome();
    if(old&&s.mode==='room'&&previousSeries!==s.room_series_id&&albumPanelActive&&!document.hidden)safeSend({type:'lobby'});
    if(achievementsChanged&&modal==='deck'&&deckDraft)drawDeck();
    if(modal==='fleet'||(s.choose_fleet_on_entry&&s.mode!=='room'&&!promptedFleet&&!modal&&!overlayClosing))showFleetPicker();
    return;
  }
  const revision=view.revision,isNewMatch=!old||newSeries||revision<lastRevision||view.series?.round!==old?.series?.round||view.lesson?.id!==old?.lesson?.id;
  const reconnecting=previousRoomStatus==='reconnecting'||s.room_status==='reconnecting';
  if(isNewMatch||reconnecting||cameraChanged)clearTorpedoContact();
  if(reconnecting){DuelSectors.clearReceipt();clearEffects();}
  if(isNewMatch){DuelSectors.reset();DuelArtCache.load('folio_art/contact-back.webp');lastEventId=0;picks.clear();inspectedWings.clear();shellChoices.clear();closeDialog();clearEffects();}
  else if(reducedFx())clearEffects();
  if(DuelSectors.enabled()&&view.lesson&&old?.lesson?.step!==view.lesson.step){
    const lesson=view.lesson;
    if(['maneuver','torpedo','return'].includes(lesson.step))DuelSectors.set(lesson.point);
    if(['radar','contacts','shoot','hold','react'].includes(lesson.step))DuelSectors.set(lesson.firing_point);
    if(['deploy','scout','firepower','health','belt','harbor_ready'].includes(lesson.step))DuelSectors.set('home');
  }
  if(revision!==lastRevision&&releaseOrigin){
    if(releaseOrigin.revision===lastRevision)oldRects.set(releaseOrigin.uid,releaseOrigin.rect);
    releaseOrigin=null;
  }
  if(isNewMatch||revision!==lastRevision){
    const keep=!isNewMatch&&retainedSelection&&selected===retainedSelection.uid&&revision===retainedSelection.revision+1&&
      view.phase==='main'&&view.actor===seat&&my().board.some(c=>c.uid===selected);
    if(!keep)selected='';
    const flight=keep&&DuelSectors.flights().find(p=>p.carrier===selected&&p.strike_available);
    retainedSelection=null;intent=flight?'ability:'+flight.ability:'';DuelTorpedoes.reset();closeInspect();stopDrag();
  }
  paintGame();
  if(!isNewMatch&&!cameraChanged&&!reconnecting&&revision===lastRevision+1)DuelSectors.updatePassages(old,oldRects);
  if(inspected&&modal==='detail'&&revision!==lastRevision){
    const card=cardByUid(inspected),ability=card?.abilities?.find(a=>a.key==='torpedo');
    const cover=activeDialog().querySelector('[data-smoke-detail]');
    if(cover)cover.innerHTML=DuelSmoke.cover(card?.smoke_cover);
    const holder=activeDialog().querySelector('[data-torpedo-detail]');
    if(holder&&ability){
      holder.closest('[data-ability-fact]').querySelector('b small').textContent=abilityResources(ability);
      holder.outerHTML=torpedoDetail(card,ability);
    }
  }
  if(!isNewMatch&&!cameraChanged&&revision!==lastRevision)turnContactCards(old);
  DuelTides.sync(cameraChanged||newSeries?null:old,view,seat,reducedFx());
  if(old&&!isNewMatch&&!cameraChanged&&!reducedFx()&&view.phase==='main'&&
     (old.active!==view.active||old.phase==='mulligan')){
    motion(byId('turnSignal').firstElementChild,
      [{opacity:.25,translate:(view.active===seat?'-14px':'14px')+' 0'},{opacity:1,translate:'0 0'}],410);
  }
  if(!cameraChanged&&!isNewMatch&&!reducedFx()&&view.conquest&&old?.conquest&&
     (old.conquest.round!==view.conquest.round||old.conquest.score.some((s,i)=>view.conquest.score[i]!==s))){
    const hud=byId('chartHud');
    hud.animate([{outline:'0px solid #ffe4a600'},{offset:.22,outline:'3px solid #ffe4a6'},{outline:'0px solid #ffe4a600'}],520);
  }
  const latest=visibleEvents(),newEvents=latest.filter(event=>event.id>lastEventId);
  if(latest.length)lastEventId=latest[latest.length-1].id;
  else if(cameraChanged)lastEventId=0;
  let lastImpactEnd=0;
  if(!isNewMatch&&!cameraChanged&&!reconnecting&&revision!==lastRevision){
    if(revision===lastRevision+1)dealIntoHand(oldCards);
    reportTorpedoContacts(newEvents.filter(event=>event.type==='torpedo_contact'));
    const effects=newEvents.filter(event=>event.type!=='torpedo_contact'&&(revision===lastRevision+1||event.revision===revision));
    lastImpactEnd=animateEvents(effects,oldRects,oldCards)||0;
  }
  if(view.phase==='mulligan'&&$active().some(a=>a.type==='mulligan')&&(!modal||modal==='mulligan'))showMulligan();
  else if(modal==='mulligan')closeDialog();
  if(view.phase==='finished'&&(isNewMatch||old?.phase!=='finished')){
    if(!lastImpactEnd)showResult();
    else{
      const atFinish=overlayEpoch;
      window.setTimeout(()=>{
        if(view?.phase==='finished'&&view.revision===revision&&overlayEpoch===atFinish)showResult();
      },lastImpactEnd);
    }
  }
  if(modal==='log')showLog();
  if(modal==='finish')syncNextRound();
  lastRevision=revision;
}
window.DuelUI={receive,openRoomAccount:()=>{if(state.mode==='room'&&state.room_can_prepare)showFleetPicker();},openRoomDeck:config=>{
  if(state.mode==='room'&&state.room_can_prepare)openMatchDeck('room',config);
}};
if(window.qt?.webChannelTransport&&window.QWebChannel){
  new QWebChannel(qt.webChannelTransport,channel=>{bridge=channel.objects.bridge;bridge.changed.connect(receive);
    bridge.audioChanged?.connect(raw=>restoreAudio(JSON.parse(raw),true));
    if(typeof bridge.playButtonCue==='function')window.DuelAudio?.setButtonPlayer(bridge.playButtonCue.bind(bridge));
    bridge.panelActive?.connect(active=>{
      if(!active)DuelSectors.stopMotion();
      if(!active&&audioCommitTimer)commitAudio();
      window.DuelMusic?.setActive(active);
      setAlbumPanelActive(active);
    });
    bridge.ready();});
}else renderHome();
