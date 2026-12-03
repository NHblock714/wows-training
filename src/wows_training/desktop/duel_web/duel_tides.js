'use strict';

// The static harbor and animated reflections share one centered cover crop.
const DuelTides = (() => {
  const canvas = document.getElementById('harborWater');
  const home = document.getElementById('home');
  const ribbon = document.getElementById('watchChange');
  const table = document.getElementById('battle');
  const chart = table.querySelector('.seabed-print');
  const plate = new Image();
  const brush = canvas.getContext('2d');
  // Waterline in the 1672 × 941 painting, inset from the breakwater, quay and mooring post.
  const water = new Path2D('M65 464 H692 L751 483 L1120 483 L1410 491 L1672 502 ' +
    'V941 H866 L397 835 L377 826 L332 805 L211 779 L211 743 ' +
    'Q243 683 163 682 Q110 677 65 703 Z');
  let quiet = true, visible = true, timer = 0, foldTimer = 0;
  let cropKey='';

  function sectorPrint(q,zone,seat,reduced){
    if(!zone||!q||!/^\w[\w-]*$/.test(q.map_id)){
      if(chart.hasAttribute('data-sector')){chart.replaceChildren();delete chart.dataset.sector;cropKey='';}
      return;
    }
    const center=zone.id==='home'?zone.origins?.[seat]:zone.center;
    if(!Array.isArray(center))return;
    const surface=chart.parentElement,w=surface.clientWidth,h=surface.clientHeight;
    if(!w||!h)return;
    const key=[q.layout_id,zone.id,seat,w,h].join('/');
    if(key===cropKey){
      if(reduced&&chart.children.length>1){
        const final=chart.lastElementChild;
        final.getAnimations().forEach(a=>a.cancel());chart.replaceChildren(final);
      }
      return;
    }
    cropKey=key;
    // Fit the objective and its eight registered berths, including some surrounding water.
    const positions=(zone.positions||[]).flat();
    const rx=Math.max(.10,zone.radius_u||0,...positions.map(p=>Math.abs(p[0]-center[0])));
    const ry=Math.max(.10,zone.radius_v||0,...positions.map(p=>Math.abs(p[1]-center[1])));
    const size=Math.max(w,h,Math.min(w/(3*rx),h/(3*ry)));
    const offset=(axis,extent)=>Math.min(0,Math.max(extent-size,extent/2-center[axis]*size));
    const layer=document.createElement('i');
    layer.className='sector-chart-print';
    layer.style.backgroundImage='url("maps/'+q.map_id+'.webp")';
    layer.style.backgroundSize=size.toFixed(2)+'px '+size.toFixed(2)+'px';
    layer.style.backgroundPosition=offset(0,w).toFixed(2)+'px '+offset(1,h).toFixed(2)+'px';
    const old=chart.lastElementChild,changed=chart.dataset.sector!==zone.id;
    chart.dataset.sector=zone.id;
    if(old&&changed&&!reduced){
      old.getAnimations().forEach(anim=>anim.cancel());
      chart.replaceChildren(old,layer);
      const fade=layer.animate([{opacity:0},{opacity:1}],{duration:300,easing:'ease-out'});
      fade.onfinish=()=>old.remove();
    }else chart.replaceChildren(layer);
  }

  function sea() {
    clearTimeout(timer);
    if (!brush || !plate.naturalWidth || quiet || !visible || home.hidden || home.inert || document.hidden) {
      canvas.hidden = true;
      return;
    }
    canvas.hidden = false;
    const width = Math.min(1152, home.clientWidth);
    if (!width || !home.clientHeight) return;
    const height = Math.round(home.clientHeight * width / home.clientWidth);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const scale = Math.max(width / plate.width, height / plate.height);
    const cropX = (plate.width - width / scale) / 2;
    const cropY = (plate.height - height / scale) / 2;
    const horizon = Math.max(0, Math.floor((464 - cropY) * scale));
    const time = performance.now() / 1000;
    brush.clearRect(0, horizon, width, height - horizon);
    brush.save();
    brush.setTransform(scale, 0, 0, scale, -cropX * scale, -cropY * scale);
    brush.clip(water);
    brush.resetTransform();
    for (let y = horizon; y < height; y += 3) {
      const depth = (y - horizon) / Math.max(1, height - horizon);
      const wave = Math.sin(y * .125 - time * 1.65) + .56 * Math.sin(y * .065 + time * 1.04);
      const dx = wave * depth * 2.3;
      const dy = Math.sin(y * .105 + time * 1.33) * depth * 1.2;
      brush.drawImage(plate, 0, cropY + (y + dy) / scale, plate.width, 3 / scale,
                      dx - cropX * scale, y, plate.width * scale, 3);
    }
    brush.restore();
    timer = setTimeout(sea, 55);
  }
  plate.onload = sea;
  plate.src = 'harbor-evening.webp';
  new ResizeObserver(sea).observe(home);
  new MutationObserver(sea).observe(home, {attributes:true, attributeFilter:['inert','hidden']});
  new IntersectionObserver(entries => { visible = entries[0].isIntersecting; sea(); }).observe(home);
  document.addEventListener('visibilitychange', sea);

  function clearRibbon() {
    clearTimeout(foldTimer);
    ribbon.hidden = true;
    table.removeAttribute('data-handoff');
  }
  function announce(style, side, label, detail, badge) {
    clearRibbon();
    ribbon.dataset.side = side;
    ribbon.dataset.phase = style;
    ribbon.querySelector('small').textContent = detail;
    ribbon.querySelector('strong').textContent = label;
    ribbon.querySelector('em').textContent = badge;
    ribbon.hidden = false;
    // A fresh activation of the same side must replay the printed ribbon.
    ribbon.getBoundingClientRect();
    table.dataset.handoff = style;
    foldTimer = setTimeout(clearRibbon, 1120);
  }
  function sync(previous, next, seat, reduced) {
    if (quiet !== reduced) { quiet = reduced; sea(); }
    if (!next) { clearRibbon(); sectorPrint(null,null,seat,true); return; }
    const actor = next.phase === 'reaction' ? next.actor : next.active;
    const side = actor === seat ? 'ours' : 'theirs';
    table.dataset.watch = next.phase === 'finished' || next.phase === 'mulligan' ? 'none' : side;
    table.dataset.phase = next.phase;
    const q = next.conquest;
    sectorPrint(q,next.sector_battle?q?.sectors?.zones?.find(z=>z.id===DuelSectors.here()):null,seat,reduced);
    const mapId = /^[\w-]+$/.test(q?.map_id || '') ? q.map_id : '';
    if (chart.dataset.map !== mapId) {
      chart.dataset.map = mapId;
      chart.style.setProperty('--base-map-print',mapId?'url("maps/'+mapId+'.webp")':'none');
    }
    const point = q?.points.find(p => p.disputed || p.claimant != null);
    chart.style.setProperty('--site-u', ((point?.u ?? .5) * 100) + '%');
    chart.style.setProperty('--site-v', ((point?.v ?? .5) * 100) + '%');
    if (reduced || !previous || next.phase === 'finished' || next.revision < previous.revision) {
      clearRibbon();
      return;
    }
    if (next.revision === previous.revision) return;
    if (next.revision !== previous.revision + 1) { clearRibbon(); return; }
    const subject = side === 'ours' ? '我方' : '敌方';
    if (next.phase === 'reaction' && previous.phase !== 'reaction') {
      announce('reaction', side, subject + '响应', '来袭 · 反应窗口', '储备 ' + next.players[actor].reserve);
    } else if (next.phase === 'main' && previous.phase === 'reaction' && next.active === previous.active) {
      clearRibbon(); // The target and damage now take visual priority.
    } else if (next.phase === 'main' && (next.active !== previous.active || previous.phase === 'mulligan')) {
      announce('turn', side, subject + '接令', '第 ' + next.turn + ' 回合' + (point ? ' · 交锋 ' + point.name + ' 点' : ''),
               '指挥 ' + next.players[actor].energy);
    }
    if (!reduced && q && previous.conquest && q.round !== previous.conquest.round) {
      const node = document.getElementById('chartHud');
      const tally = document.createElement('b');
      tally.className = 'watch-tally';
      const delta = q.score[seat] - previous.conquest.score[seat];
      const other = q.score[1-seat] - previous.conquest.score[1-seat];
      const signed = n => n > 0 ? '+' + n : String(n);
      tally.textContent = '争点结算　' + signed(delta) + ' / ' + signed(other);
      node.append(tally);
      setTimeout(() => tally.remove(), 1120);
    }
  }
  return {sync,sectorPrint};
})();
