'use strict';

// Store only a local draft. Legal combinations and visible wave data come from
// the server; target slots are never inferred from a concealed enemy salvo.
const DuelTorpedoes = (() => {
  const picked = new Set();
  const label = lane => (lane + 1) + '号位';
  const sorted = lanes => [...lanes].sort((a,b)=>a-b);
  const escape = value => String(value ?? '').replace(/[&<>"']/g,c=>({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[c]);
  const combinations = actions => actions.filter(action=>Array.isArray(action.lanes)&&action.lanes.length);
  const visible = (wave,seat) => (wave.owner===seat||wave.revealed===true)&&Array.isArray(wave.lanes);
  const percent=value=>(Math.round(value*1000)/10)+'%';
  const points=value=>(Math.round(value*1000)/10)+' 个百分点';
  function accuracyText(shot) {
    if(!Number.isFinite(shot?.base_hit_chance)||!Number.isFinite(shot?.evasion_chance))return '';
    const lift=shot.accuracy_bonus??shot.hit_bonus;
    return [
      '基础 '+percent(shot.base_hit_chance)+(lift>0?'（稀有度 +'+points(lift)+'）':''),
      '规避 '+percent(shot.evasion_chance)+(shot.evasion_bonus>0?'（稀有度 +'+points(shot.evasion_bonus)+'）':''),
      shot.evasion_offset>0?'命中抵消规避 '+points(shot.evasion_offset):''
    ].filter(Boolean).join(' · ');
  }
  function protectionText(shot) {
    if(shot?.torpedo_section==='ends')return '艏艉 · 绕过防雷带';
    if(shot?.torpedo_section==='unknown')return '命中部位待定';
    if(shot?.torpedo_section!=='midship')return '';
    return '舰中防雷'+(Number.isFinite(shot.torpedo_protection_pct)?' '+shot.torpedo_protection_pct+'%':'待核');
  }
  function aimChance(shot,compact=false) {
    if(!Number.isFinite(shot?.hit_chance))return '—';
    if(shot.target_eligible===false)return '不可命中';
    const label=shot.target?(compact?'':'命中率 '):(compact?'盲投 ':'盲投基础 ');
    return label+percent(shot.hit_chance);
  }

  function reset() { picked.clear(); }
  function count() { return picked.size; }
  function draft() { return sorted(picked); }
  function capacity(actions) { return Math.max(0,...combinations(actions).map(a=>a.lanes.length)); }
  function available(lane,actions) { return combinations(actions).some(a=>a.lanes.includes(lane)); }
  function canToggle(lane,actions) {
    return picked.has(lane)||combinations(actions).some(a=>a.lanes.includes(lane)&&
      [...picked].every(current=>a.lanes.includes(current)));
  }
  function toggle(lane,actions) {
    if(!canToggle(lane,actions))return false;
    if(picked.has(lane))picked.delete(lane);
    else picked.add(lane);
    return true;
  }
  function command(actions) {
    return combinations(actions).find(a=>a.lanes.length===picked.size&&a.lanes.every(lane=>picked.has(lane)));
  }
  function targetClasses(ammo) {
    if(!Array.isArray(ammo?.excluded_target_classes))return '';
    const excluded=ammo.excluded_target_classes.filter(key=>Object.hasOwn(classes,key));
    if(!excluded.length)return '可命中全部舰种';
    const targets=Object.keys(classes).filter(key=>!excluded.includes(key)).map(key=>classes[key]);
    return '可命中'+targets.join('、')+'。'+excluded.map(key=>classes[key]).join('、')+'免疫';
  }
  function ammoLabel(ammo) {
    return ammo?.ammo_name||(ammo?.deep_water===true?'深水鱼雷':ammo?.deep_water===false?'普通鱼雷':'');
  }
  function arrival(ammo) {
    if(!Number.isFinite(ammo?.arrival_turns))return '';
    return ammo.arrival_turns===1?'敌方下个回合末抵达':'敌方第 '+ammo.arrival_turns+' 个回合末抵达';
  }
  function batteryStatus(battery) {
    if(!battery)return '';
    const lines=['当前舷就绪 '+battery.ready_launchers+' / '+battery.launchers_per_group+' 座'];
    if(battery.reload_remaining_s>0)lines.push('下一座还需 '+battery.reload_remaining_s+' 秒');
    if(battery.fired_this_turn)lines.push('本回合已发射');
    if(battery.switch_remaining_turns>0)lines.push('换弹还需 '+battery.switch_remaining_turns+' 个行动回合');
    return lines.join(' · ');
  }
  function loadedSummary(ability){
    const details=[ammoLabel(ability)];
    if(Number.isFinite(ability.range_km))details.push(ability.range_km+' km');
    if(Number.isFinite(ability.speed_knots))details.push(ability.speed_knots+' 节');
    return details.filter(Boolean).join(' · ');
  }
  function switchControl(ability,uid,canSwitch) {
    if(ability?.hidden_state||!(ability?.ammo_options?.length>1))return '';
    const next=ability.ammo_options.find(a=>a.index!==ability.ammo_index);
    return '<button type="button" class="torpedo-switch" data-torpedo-switch="'+escape(uid)+'"'+(canSwitch?'':' disabled')+
      '>'+DuelAbilityArt.icon({key:'torpedo_switch'})+'换装'+escape(next.name)+'</button>';
  }
  function loadout(ability) {
    if(ability?.key!=='torpedo'||ability.hidden_state||!ability.ammo_options?.length)return '';
    const spatial=!view||DuelSectors.enabled();
    const variants=ability.ammo_options.map(ammo=>{
      const current=ammo.index===ability.ammo_index;
      const data=[Number.isFinite(ammo.range_km)?ammo.range_km+' km':'射程待核',
        !spatial&&Number.isFinite(ammo.max_lane_gap)?(ammo.max_lane_gap?'最远跨 '+ammo.max_lane_gap+' 位':'仅正对舰位'):'',
        Number.isFinite(ammo.speed_knots)?ammo.speed_knots+' 节':'雷速待核',spatial?'航时按目标距离计算':arrival(ammo)].filter(Boolean);
      const damage=[];
      if(Number.isFinite(ammo.native_max_damage))damage.push('原舰单雷标伤 '+ammo.native_max_damage.toLocaleString('zh-CN'));
      if(Array.isArray(ammo.damage_by_width)&&ability.max_lanes)damage.push('按 '+ammo.damage_by_width.slice(0,ability.max_lanes).map((_,i)=>i+1).join('/')+
        ' 线散布，每线 '+ammo.damage_by_width.slice(0,ability.max_lanes).join('/')+' 点');
      return '<li data-ammo-index="'+escape(ammo.index)+'"><b>'+escape(ammo.name)+'</b>'+
        (current?'<small class="torpedo-loaded">现装</small>':'')+
        '<span>'+escape(data.join(' · '))+'</span><span>'+escape(targetClasses(ammo))+'</span>'+
        (damage.length?'<span>'+escape(damage.join(' · '))+'</span>':'')+'</li>';
    }).join('');
    const b=ability.battery;
    const current=ability.sector_aim?'<p>当前可预判战区　'+escape(Object.keys(ability.sector_aim).map(DuelSectors.name).join('、')||'暂无')+'</p>':
      Array.isArray(ability.aim_lanes)?'<p>'+escape(ability.aim_lanes.length?'当前舰位可预判 '+ability.aim_lanes.map(l=>l+1).join('、')+' 号位':'当前没有可预判舰位')+'</p>':'';
    const hardware=b?'<p><b>分组装填</b>　'+escape(b.groups)+' 舷，每舷 '+escape(b.launchers_per_group)+' 座 × '+
      escape(b.tubes_per_launcher)+' 管，每舷同时装填 '+escape(b.loaders_per_group)+' 座。</p><p>'+
      escape(batteryStatus(b))+'。每座装填 '+escape(ability.reload_seconds)+' 秒。</p><p>换弹 '+escape(b.switch_seconds)+' 秒'+
      (Number.isFinite(b.switch_turns)?' / '+escape(b.switch_turns)+' 个行动回合':'')+'</p>':'';
    const curve=ability.accuracy_curve;
    const accuracy=curve&&Number.isFinite(curve.full_range_fraction)&&Number.isFinite(curve.edge_chance)?
      '<p><b>分区鱼雷命中率</b>　前 '+percent(curve.full_range_fraction)+' 射程内航线基础准度 100%，随后线性降至极限射程的 '+
      percent(curve.edge_chance)+'。与舰船相交时，再乘以（1 − 目标规避率）。</p>':'';
    return '<section class="torpedo-loadout" aria-label="鱼雷弹种与射界"><ul>'+variants+'</ul>'+current+hardware+accuracy+'</section>';
  }
  function spec(ability) {
    if(ability?.key!=='torpedo'||ability.hidden_state||!Number.isFinite(ability.arrival_turns))return '';
    const details=[ammoLabel(ability),targetClasses(ability)].filter(Boolean);
    details.push(Number.isFinite(ability.salvo_tubes)?ability.salvo_tubes+' 管齐射':'齐射管数待核');
    details.push(Number.isFinite(ability.speed_knots)?ability.speed_knots+' 节':'雷速待核');
    details.push(!view||DuelSectors.enabled()?'航时按目标距离计算':arrival(ability),'最多 '+ability.max_lanes+' 线');
    if(Number.isFinite(ability.range_km))details.push('射程 '+ability.range_km.toFixed(1)+' km');
    if(Number.isFinite(ability.reload_turns)){
      const seconds=Number.isFinite(ability.reload_seconds)?ability.reload_seconds+' 秒 / ':'';
      details.push('再装填 '+seconds+ability.reload_turns+' 格');
    }
    if(ability.reload_spread)details.push('装填助推已就绪');
    return details.join(' · ');
  }
  function aimBrief(ability,options) {
    if(!ability||ability.hidden_state)return '';
    const allowed=fleetLanes().filter(lane=>available(lane,options));
    const range=Number.isFinite(ability.range_km)?ability.range_km+' km':'射程待核';
    const speed=Number.isFinite(ability.speed_knots)?ability.speed_knots+' 节':'雷速待核';
    const sector=DuelSectors.enabled()?DuelSectors.here():null;
    const plots=sector?ability.sector_aim?.[sector]:null;
    const width=Math.max(1,picked.size);
    const course=sector?allowed.map(lane=>{
      const aim=plots?.[lane];
      const name=aim?.target?nameOf(aim.target):'';
      const damage=aim?.damage_by_width?.[width-1];
      const saved=aim?.torpedo_protection_saved_by_width?.[width-1];
      let detail=name?'<b>'+escape(name)+'</b>':'';
      if(name&&aim.target_eligible!==false){
        detail+=' · '+escape(protectionText(aim))+'<br>'+escape(accuracyText(aim));
        if(Number.isFinite(damage))detail+='<br>'+width+' 线命中 '+escape(damage)+' 点'+(saved>0?' · 防雷抵消 '+escape(saved)+' 点':'');
      }
      return '<tr data-aim-lane="'+lane+'"><th scope="row">'+(lane+1)+'</th><td>'+
        (Number.isFinite(aim?.distance_km)?escape(aim.distance_km):'—')+'</td><td>'+
        (Number.isFinite(aim?.eta)?escape(aim.eta):'—')+'</td><td>'+
        escape(aimChance(aim,true))+'</td></tr>'+
        (detail?'<tr class="aim-hull-detail"><td colspan="4">'+detail+'</td></tr>':'');
    }).join(''):'';
    const reach=allowed.length?'可预判 '+allowed.map(lane=>lane+1).join('、')+' 号位':'本区无可预判舰位';
    return '<section class="torpedo-aim-brief" aria-label="当前鱼雷射界"><header><b>'+escape(ammoLabel(ability)||'鱼雷')+
      '</b><span>'+escape(ability.cost)+' 指挥</span></header><p><b>'+escape(range)+'</b> · '+
      (sector?escape(DuelSectors.name(sector))+' · ':'')+escape(reach)+'</p><p>'+escape(speed)+
      (course?' · 敌方回合末抵达':sector?'':' · '+escape(arrival(ability)))+'</p>'+(course?'<table class="torpedo-sector-reach" aria-label="每条预判雷线的距离、到时和命中率">'+
      '<thead><tr><th>舰位</th><th>km</th><th>回合</th><th>命中率</th></tr></thead><tbody>'+course+'</tbody></table>':'')+
      (plots&&allowed.some(i=>plots[i]&&!plots[i].target)?'<p>盲投列航线基础准度，交会时再计目标规避。</p>':'')+
      '<p>'+escape(targetClasses(ability))+'</p></section>';
  }
  function laneControl(side,lane,actor,intent,options,ability) {
    const occupied=actor?.hidden?'未发现的舰船':actor?.name||(side==='enemy'&&DuelSectors.enabled()?'敌情未确认':'空位');
    if(intent==='ability:torpedo'&&side==='enemy'){
      if(!available(lane,options))return '<small class="duel-lane-index torpedo-unavailable">'+label(lane)+' · 不可预判</small>';
      const on=picked.has(lane);
      const immune=actor&&!actor.hidden&&ability?.excluded_target_classes?.includes(actor.ship_class);
      return '<button type="button" class="lane-choice torpedo-aim" data-torpedo-lane="'+lane+'" aria-pressed="'+on+
        '" aria-label="预判敌方'+label(lane)+'，当前'+escape(occupied)+(immune?'，该舰种免疫':'')+'"'+
        (!canToggle(lane,options)?' disabled':'')+'><i aria-hidden="true"></i><span>'+label(lane)+
        '</span><b>'+(on?'已选':immune?'当前舰免疫':'瞄准')+'</b></button>';
    }
    if(intent==='reposition'&&side==='mine'&&options.some(a=>a.lane===lane)){
      return '<button type="button" class="lane-choice fleet-shift" data-reposition-lane="'+lane+
        '" aria-label="'+(actor?'与'+escape(occupied)+'交换至':'移动至')+label(lane)+'"><i aria-hidden="true"></i><span>'+
        label(lane)+'</span><b>'+(actor?'交换':'移入')+'</b></button>';
    }
    return '<small class="duel-lane-index">'+label(lane)+'</small>';
  }
  function laneAlert(waves,owner,lane,seat) {
    const relevant=waves.filter(w=>visible(w,seat)&&w.target_seat===owner&&w.lanes.includes(lane)&&
      (!DuelSectors.enabled()||w.sector===DuelSectors.here()));
    if(!relevant.length)return '';
    const eta=Math.min(...relevant.map(w=>w.eta));
    const incoming=owner===seat;
    return '<small class="lane-watch '+(incoming?'inbound':'outbound')+'" title="'+
      (incoming?'已探明的敌方航迹':'本方已发射的鱼雷航迹')+'">'+
      (incoming?'来雷':'待命中')+' · '+eta+' 回合'+(relevant.length>1?' · '+relevant.length+' 波':'')+'</small>';
  }
  function renderTrack(waves,seat) {
    const ordered=waves.filter(wave=>visible(wave,seat))
      .sort((a,b)=>Number(b.target_seat===seat)-Number(a.target_seat===seat)||a.eta-b.eta);
    if(!ordered.length)return '';
    return '<div class="torpedo-track-heading"><i aria-hidden="true"></i><b>在途鱼雷</b><span>'+ordered.length+
      ' 波</span></div><ul>'+ordered.map(wave=>{
      const danger=wave.target_seat===seat;
      const detail=(wave.sector?DuelSectors.name(wave.sector)+' · ':'')+sorted(wave.lanes).map(label).join('、');
      const side=danger?'我方':'敌方';
      const clock=wave.eta===1?side+'回合末':side+'第 '+wave.eta+' 个回合末';
      const impact=Number.isFinite(wave.damage)?' · 每线基础 '+wave.damage:'';
      const ammo=wave.owner===seat?[ammoLabel(wave),Number.isFinite(wave.range_km)?wave.range_km+' km':'',
        Number.isFinite(wave.speed_knots)?wave.speed_knots+' 节':''].filter(Boolean).join(' · '):'';
      const tracks=wave.owner===seat&&Array.isArray(wave.tracks)?wave.tracks.map(track=>{
        const detail=[label(track.lane),'余 '+track.eta+' 回合',aimChance(track)];
        if(track.target&&track.target_eligible!==false)detail.push(nameOf(track.target),accuracyText(track),protectionText(track),
          Number.isFinite(track.damage_on_hit)?'命中 '+track.damage_on_hit+' 点':'');
        return '<small>'+escape(detail.filter(Boolean).join(' · '))+'</small>';
      }).join(''):'';
      return '<li class="'+(danger?'inbound':'outbound')+'"><b>'+escape(wave.source_name||
        (danger?'敌方鱼雷':'我方鱼雷'))+'</b><span>'+escape(clock)+'</span><small>'+escape(detail)+
        ' · '+(danger?'已探明 ':'')+escape(wave.lanes.length)+' 线'+(ammo?' · '+escape(ammo):'')+impact+'</small>'+tracks+'</li>';
    }).join('')+'</ul>';
  }
  return {reset,count,draft,capacity,toggle,command,spec,targetClasses,loadedSummary,batteryStatus,switchControl,loadout,aimBrief,laneControl,laneAlert,renderTrack,
    percent,accuracyText,protectionText};
})();
