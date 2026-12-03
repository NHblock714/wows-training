'use strict';

const DuelChartContacts=(()=>{
  const symbols={DD:'destroyer',CA:'cruiser',BB:'battleship',CV:'aircarrier',SS:'submarine'};
  const titles={friendly:'我方',spotted:'已点亮',last_seen:'最后位置'};
  let observed;
  const observer=new ResizeObserver(entries=>entries.forEach(({target})=>arrange(target)));

  function render(chart,full=true){
    return (chart.contacts||[]).map(row=>{
      if(!Object.hasOwn(symbols,row.ship_class)||!Object.hasOwn(titles,row.status))return '';
      const last=row.status==='last_seen', name=e(row.label);
      const icon='native_fx/minimap_'+symbols[row.ship_class]+(last?'_last_visible':'')+'.svg';
      const heading=Number.isFinite(row.heading_deg)?row.heading_deg:(row.side===1?180:0);
      const caption=titles[row.status]+' · '+row.label+(last?' · 开局 '+formatClock(row.last_seen_elapsed_s):'');
      return '<span class="chart-contact '+row.status+'" style="left:'+Number(row.u)*100+'%;top:'+Number(row.v)*100+'%;--chart-heading:'+heading+'deg" '+
        'aria-label="'+e(caption)+'"><img alt="" src="'+icon+'">'+(full?'<span class="contact-label" title="'+e(caption)+'">'+name+'</span>':'')+'</span>';
    }).join('');
  }

  function arrange(map){
    const w=map.clientWidth,h=map.clientHeight;
    if(!w||!h)return;
    const placed=[];
    for(const marker of map.querySelectorAll('.chart-contact')){
      const label=marker.lastElementChild, width=label.offsetWidth, height=label.offsetHeight;
      const x=marker.offsetLeft,y=marker.offsetTop;
      let best=null, lowest=Infinity;
      for(let row=0;row<14;row++){
        const dy=row===0?0:Math.ceil(row/2)*(height+2)*(row%2?1:-1);
        for(const dx of [10,-width-10]){
          const left=Math.max(2,Math.min(w-width-2,x+dx));
          const top=Math.max(2,Math.min(h-height-2,y-height/2+dy));
          const overlap=placed.reduce((total,r)=>total+Math.max(0,Math.min(left+width,r.right)-Math.max(left,r.left))*
            Math.max(0,Math.min(top+height,r.bottom)-Math.max(top,r.top)),0);
          const score=overlap*100+Math.abs(dy)+Math.abs(left-x-dx);
          if(score<lowest){lowest=score;best={left,top};}
        }
        if(lowest<height*(row+1)/2)break;
      }
      label.style.left=(best.left-x)+'px';label.style.top=(best.top-y)+'px';
      placed.push({left:best.left,top:best.top,right:best.left+width,bottom:best.top+height});
    }
  }
  function layout(map){
    if(observed!==map){observer.disconnect();observed=map;if(map)observer.observe(map);}
    if(map)arrange(map);
  }
  function torpedoTracks(waves,viewer){
    const percent=n=>Math.max(0,Math.min(100,Number(n)*100));
    const lines=[];
    for(const wave of waves){
      if(wave.owner!==viewer && !wave.revealed)continue;
      for(const track of wave.tracks||[]){
        if(!track.position?.every(Number.isFinite))continue;
        const [x,y]=track.position.map(percent), own=wave.owner===viewer;
        if(own&&track.end?.every(Number.isFinite)){
          const [ex,ey]=track.end.map(percent);
          lines.push('<line x1="'+x+'" y1="'+y+'" x2="'+ex+'" y2="'+ey+'" />');
        }
        lines.push('<circle class="'+(own?'outgoing':'incoming')+'" cx="'+x+'" cy="'+y+'" r=".75"><title>'+
          (own?'我方在途鱼雷':'水听探明的来雷')+'</title></circle>');
      }
    }
    return lines.length?'<svg class="chart-waves" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="可见鱼雷航迹">'+lines.join('')+'</svg>':'';
  }
  return {render,layout,torpedoTracks};
})();
