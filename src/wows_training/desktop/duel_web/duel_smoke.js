'use strict';

const DuelSmoke = (() => {
  const names={smoke:'固定烟区',fuel_smoke:'燃油烟幕',creeping_smoke:'徐进烟幕'};
  const movement={
    smoke:'普通烟幕留在施放位置，换位或转点后，接替舰可驶入借烟。',
    fuel_smoke:'烟幕随本舰全速移动。',
    creeping_smoke:'烟幕随本舰移动，航行速度降为一半。'
  };
  const zones=()=>Array.isArray(view?.smoke_zones)?view.smoke_zones.filter(z=>Object.hasOwn(names,z.kind)&&z.remaining_s>0):[];
  const time=z=>formatClock(Math.ceil(z.remaining_s));
  const zoneName=z=>names[z.kind]+(z.last_seen?' · 末次观测':'');
  const position=z=>Number.isInteger(z.lane)?
    (z.sector?DuelSectors.name(z.sector)+' · ':'')+(z.lane+1)+' 号位':pointGrid(z);

  function gear(a){
    const profile=a.smoke_profile;
    if(!profile||!Object.hasOwn(names,a.key))return '';
    const properties=[];
    if(Number.isFinite(profile.duration_s))properties.push('牌桌持续 '+profile.duration_s+' 秒');
    if(Number.isFinite(profile.radius_km))properties.push((a.key==='smoke'?'烟区半径 ':'原舰烟团半径 ')+profile.radius_km+' km');
    if(Number.isFinite(profile.working_s))properties.push('原舰发烟 '+profile.working_s+' 秒');
    if(Number.isFinite(profile.linger_s))properties.push('单团存留 '+profile.linger_s+' 秒');
    return '<span class="native-mode-stats smoke-gear-notes">'+e(movement[a.key]+properties.join(' · '))+'</span>';
  }
  function gearSummary(a){
    if(!Number.isFinite(a.smoke_profile?.duration_s))return '';
    const mode={smoke:'固定烟区',fuel_smoke:'全速随舰',creeping_smoke:'半速随舰'}[a.key];
    return mode?' · '+mode+' '+a.smoke_profile.duration_s+' 秒':'';
  }
  function cover(screen){
    if(!screen||!Object.hasOwn(names,screen.kind))return '';
    return '<div class="smoke-cover"><b>'+e(names[screen.kind])+'</b> · 剩余 '+e(time(screen))+
      '<small>'+e(movement[screen.kind])+(screen.screened===false?'烟幕遮蔽暂时失效。':'烟幕遮蔽生效。')+'</small></div>';
  }
  function slot(owner,lane,ship){
    const clouds=zones().filter(z=>z.seat===owner&&z.lane===lane&&
      (!DuelSectors.enabled()||(z.sector||'home')===DuelSectors.here()));
    const anchored=clouds.filter(z=>z.kind==='smoke').sort((a,b)=>b.remaining_s-a.remaining_s)[0];
    const screen=anchored||ship?.smoke_cover||clouds.find(z=>!z.last_seen)||clouds[0];
    if(!screen||!Object.hasOwn(names,screen.kind))return '';
    const observed=screen.last_seen?' data-last-seen="true"':'';
    const fog='<i class="berth-smoke-cloud" data-smoke-kind="'+e(screen.kind)+'"'+observed+' aria-hidden="true"></i>';
    const label=zoneName(screen)+' · '+time(screen);
    return fog+'<small class="slot-smoke" data-smoke-kind="'+e(screen.kind)+'"'+observed+' aria-label="'+e(zoneName(screen)+'，剩余 '+screen.remaining_s+' 秒')+
      '"><i aria-hidden="true"></i>'+e(label)+'</small>';
  }
  function markers(chart){
    return zones().filter(z=>Number.isFinite(z.u)&&Number.isFinite(z.v)&&chart.width_km>0&&chart.height_km>0).map(z=>{
      const footprint=z.kind==='smoke'?';width:'+200*z.radius_km/chart.width_km+'%;height:'+200*z.radius_km/chart.height_km+'%':'';
      return '<i class="map-smoke" data-smoke-kind="'+e(z.kind)+'"'+(z.last_seen?' data-last-seen="true"':'')+' aria-hidden="true" style="left:'+z.u*100+'%;top:'+z.v*100+
        '%'+footprint+'"></i>';
    }).join('');
  }
  function chartReadout(full){
    const areas=zones().sort((a,b)=>a.remaining_s-b.remaining_s);
    if(!areas.length)return '';
    if(!full)return '<span id="chartSmokeReadout" class="smoke-chart-summary">烟区 '+areas.length+' · '+
      (areas.length===1?'剩余 ':'最近消散 ')+e(time(areas[0]))+'</span>';
    return '<section class="chart-smoke-list"><h3>已知烟区</h3><ul>'+areas.map(z=>'<li><b>'+e(zoneName(z))+'</b> '+
      e((z.seat===seat?'我方':'敌方')+' · '+position(z))+'<span>余 '+e(time(z))+'</span></li>').join('')+'</ul></section>';
  }
  return {gear,gearSummary,cover,slot,markers,chartReadout};
})();
