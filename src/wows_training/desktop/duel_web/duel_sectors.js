'use strict';

const DuelSectors = (() => {
  let current='home';
  let outgoing=null, animations=[], lastPageSound=-Infinity;
  const enabled=()=>Boolean(view?.sector_battle&&view.conquest);
  const ids=()=>['home',...(view?.conquest?.points||[]).map(p=>p.name)];
  const name=id=>id==='home'?'待命区':id+' 点';
  const here=()=>current;
  function stopMotion(){
    for(const animation of animations)animation.cancel();
    animations=[];
    outgoing?.remove();outgoing=null;
    for(const face of byId('fx').querySelectorAll('.sector-order-card'))face.remove();
  }
  function clearReceipt(){
    const slip=byId('sectorReceipt');
    slip.hidden=true;slip.replaceChildren();
  }
  function reset(){stopMotion();clearReceipt();current='home';lastPageSound=-Infinity;}
  function set(id){
    if(!enabled()||!ids().includes(id))return false;
    if(current!==id){
      stopMotion();DuelCombat.clear();
      byId('fx').querySelectorAll('.damage-slip,.sunk-seal,.wreck-plate').forEach(node=>node.remove());
    }
    current=id;
    return true;
  }
  function lanes(board,id=current){
    if(!enabled())return board;
    return board.filter(c=>c.sector===id&&Number.isInteger(c.lane));
  }
  function flights(){
    return enabled()?view.conquest.air_patrols||[]:[];
  }
  function paintSurface(){
    if(enabled())DuelTides.sectorPrint(view.conquest,view.conquest.sectors?.zones?.find(z=>z.id===current),seat,reducedFx());
  }
  function availableSectors(options){
    const aimed=new Set();
    for(const a of options){
      if(a.sector)aimed.add(a.sector);
      const target=a.target==='flagship'?'home':a.target&&cardByUid(a.target)?.sector;
      if(target)aimed.add(target);
    }
    return aimed;
  }
  function render(options){
    const bar=byId('sectorBar');
    bar.hidden=!enabled();
    if(bar.hidden){bar.replaceChildren();return;}
    if(!ids().includes(current))reset();
    const active=bar.contains(document.activeElement)?document.activeElement.dataset.viewSector:null;
    const aimed=availableSectors(options);
    const actionLabel=intent==='ability:torpedo'?'射界':options.some(a=>a.sector&&!a.lanes)?'可飞':
      options.some(a=>a.type==='attack')?'可打':'可选';
    const chart=view.conquest,zone=chart.sectors?.zones?.find(z=>z.id===current);
    DuelTides.sectorPrint(chart,zone,seat,reducedFx());
    const center=current==='home'?zone?.origins?.[seat]:zone?.center;
    const map=Array.isArray(center)&&/^[a-z0-9_-]+$/i.test(chart.map_id)?
      '<i class="sector-map-index" aria-hidden="true" style="background-image:url(maps/'+chart.map_id+'.webp);background-position:'+
        Number(center[0])*100+'% '+Number(center[1])*100+'%"></i>':'';
    bar.innerHTML=map+'<span class="sector-legend">战区<small>我 / 可见敌</small></span>'+ids().map(id=>{
      const ours=lanes(my().board,id).filter(c=>!c.hidden).length;
      const contacts=lanes(enemy().board,id).filter(c=>!c.hidden).length;
      const air=flights().some(p=>p.sector===id&&p.side===seat);
      const hint=air?'空中侦察':aimed.has(id)?'可选目标':'';
      return '<button type="button" data-view-sector="'+e(id)+'" aria-pressed="'+(current===id)+'"'+
        (aimed.has(id)?' data-sector-target':'')+' aria-label="'+e(name(id)+'，我方 '+ours+' 艘，已发现敌舰 '+contacts+' 艘'+(hint?'，'+hint:''))+'">'+
        '<b>'+e(name(id))+'</b><small>'+e(air?'侦察':aimed.has(id)?actionLabel:[ours,contacts].join(' / '))+'</small></button>';
    }).join('');
    if(active)bar.querySelector('[data-view-sector="'+CSS.escape(active)+'"]')?.focus({preventScroll:true});
  }
  function tableSheets(){
    // Keep the actual printed cards for the short outgoing exposure. This inert
    // sibling stays outside #battle, where selectors resolve actionable ships.
    const sheet=document.createElement('div');
    sheet.className='battle sector-outgoing';sheet.inert=true;sheet.setAttribute('aria-hidden','true');
    const inner=document.createElement('div');inner.className='battle-inner';sheet.append(inner);
    for(const row of [byId('enemyRow'),byId('allyRow')]){
      const parked=document.createElement('div');parked.className=row.className;
      while(row.firstChild)parked.append(row.firstChild);
      inner.append(parked);
    }
    byId('battle').after(sheet);return sheet;
  }
  function animateSheet(node,frames,timing,finish){
    const animation=node.animate(frames,timing);
    animations.push(animation);
    animation.onfinish=()=>{
      animations=animations.filter(other=>other!==animation);
      animation.cancel();finish?.();
    };
  }
  function turnSheets(sheet,dir){
    const out={duration:175,easing:'cubic-bezier(.4,0,.8,.55)'};
    const enter={duration:245,delay:110,easing:'cubic-bezier(.15,.70,.23,1)',fill:'backwards'};
    for(const row of sheet.querySelectorAll('.row')){
      animateSheet(row,[{opacity:1,transform:'none'},
        {opacity:0,transform:'translateX('+(-dir*68)+'px) scale(.85)'}],{...out,fill:'forwards'},()=>{
        row.remove();if(!sheet.querySelector('.row')){sheet.remove();if(outgoing===sheet)outgoing=null;}
      });
    }
    for(const row of [byId('enemyRow'),byId('allyRow')]){
      animateSheet(row,[{opacity:0,transform:'translateX('+(dir*62)+'px) scale(.88)'},
        {opacity:1,offset:.64},{opacity:1,transform:'none'}],enter);
    }
  }
  function choose(id){
    const from=current,changed=id!==from;
    if(!set(id))return;
    if(modal==='chart')closeDialog(true);
    if(changed){
      const dir=ids().indexOf(id)>ids().indexOf(from)?1:-1;
      if(!reducedFx()&&!document.hidden)outgoing=tableSheets();
      if(intent==='ability:torpedo')DuelTorpedoes.reset();
      closeInspect();renderSelection(true);
      if(outgoing)turnSheets(outgoing,dir);
      const now=performance.now();
      if(now-lastPageSound>180){soundCue(dir>0?'page':'page_back');lastPageSound=now;}
    }
    byId('sectorBar').querySelector('[data-view-sector="'+CSS.escape(id)+'"]')?.focus({preventScroll:true});
  }
  function updatePassages(previous,oldRects){
    if(!enabled()||previous.seat!==view.seat)return;
    const before=new Map(previous.players[seat].board.map(card=>[card.uid,card]));
    const reports=[];
    // Only our commander's projection contains a destination while under way.
    // Return to home removes the route on arrival, but the same hull remains.
    for(const card of my().board){
      const old=before.get(card.uid);
      if(!old)continue;
      const departed=old.sector!==card.sector, arrived=!card.in_transit&&(departed||old.in_transit);
      if(!departed&&!arrived)continue;
      const route=view.conquest.routes[seat].find(r=>r.uid===card.uid);
      reports.push({card,old,departed,arrived,eta:route?.eta});
    }
    if(!reports.length)return;
    const slip=byId('sectorReceipt'),landed=reports.some(r=>r.arrived);
    slip.hidden=false;
    slip.innerHTML='<header><b>航行回执</b><small>T'+e(view.turn)+'</small></header>'+reports.map(r=>{
      const destination=name(r.card.sector);
      const course=r.departed?name(r.old.sector)+' → '+destination:destination+' · '+(r.card.lane+1)+' 号位';
      const stamp=r.arrived?'已抵达':'已出航';
      return '<div class="receipt-line"><strong>'+e(r.card.name)+'</strong><em data-landed="'+r.arrived+'">'+stamp+'</em>'+
        '<small>'+e(course)+(!r.arrived&&Number.isInteger(r.eta)?' · 预计 '+r.eta+' 航段':'')+'</small></div>';
    }).join('');
    if(document.hidden||!albumPanelActive)return;
    if(reports.some(r=>r.departed&&!r.arrived))soundCue('sector_depart');
    if(landed)soundCue('sector_arrive');
    if(reducedFx())return;
    animateSheet(slip,[{opacity:.4,transform:'translateY(-8px) rotate(-1deg)'},{opacity:1,transform:'none'}],
      {duration:230,easing:'ease-out'});
    for(const r of reports){
      const tab=byId('sectorBar').querySelector('[data-view-sector="'+CSS.escape(r.card.sector)+'"]');
      if(!tab)continue;
      const node=r.arrived&&r.card.sector===current?qUid(r.card.uid):tab;
      if(node)animateSheet(node,[{outline:'2px solid #f1cc83'},{outline:'2px solid transparent'}],{duration:730});
      const origin=r.departed&&r.old.sector===current&&oldRects.get(r.card.uid);
      if(!origin)continue;
      const face=wreckPlate(r.old,origin),dest=tab.getBoundingClientRect();
      face.classList.add('sector-order-card');byId('fx').append(face);
      const dx=dest.x+dest.width/2-origin.x-origin.width/2,dy=dest.y+dest.height/2-origin.y-origin.height/2;
      const glide=face.animate([{opacity:.94,transform:'none'},
        {opacity:.65,offset:.74},{opacity:0,transform:'translate('+dx+'px,'+dy+'px) scale(.18) rotate(-4deg)'}],
        {duration:330,easing:'ease-in-out'});
      glide.onfinish=()=>face.remove();
    }
  }
  function sectorOrders(){
    if(!enabled()||!intent.startsWith('ability:'))return [];
    return $active().filter(a=>a.type==='ability'&&a.card===selected&&a.ability===intent.slice(8)&&a.sector&&!a.lanes);
  }
  return {enabled,ids,name,here,reset,set,lanes,flights,render,choose,sectorOrders,paintSurface,stopMotion,clearReceipt,updatePassages};
})();

document.addEventListener('click',ev=>{
  const key=ev.target.closest('[data-view-sector]');
  if(!key||!DuelSectors.enabled()||(modal&&modal!=='chart'))return;
  ev.preventDefault();ev.stopPropagation();DuelSectors.choose(key.dataset.viewSector);
},true);
document.addEventListener('keydown',ev=>{
  const key=ev.target.closest('[data-view-sector]');
  if(!key||key.tagName==='BUTTON'||!DuelSectors.enabled()||!['Enter',' '].includes(ev.key))return;
  ev.preventDefault();key.click();
});
