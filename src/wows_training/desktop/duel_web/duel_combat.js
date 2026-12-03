/* Short-lived illustrations drawn in the same viewport coordinates as the cards. */
'use strict';
window.DuelCombat = (() => {
  const tau = 2 * Math.PI;
  const paints = [];
  const sprites = Object.fromEntries(['smoke','splash','wake','hydro','radar','repair','torpedo','sonar-pulse'].map(key=>{
    const bitmap = new Image();
    bitmap.src = 'native_fx/'+key+'.webp';
    return [key,bitmap];
  }));
  let canvas, ctx, frame;

  function sprite(g,key,x,y,width,height=width,progress=0){
    const image=sprites[key];
    if(!image.complete||!image.naturalWidth)return false;
    const frames=image.naturalWidth/image.naturalHeight===8?8:1,cell=image.naturalWidth/frames;
    const index=Math.min(frames-1,Math.max(0,Math.floor(progress*frames)));
    g.drawImage(image,cell*index,0,cell,image.naturalHeight,x-width/2,y-height/2,width,height);
    return true;
  }

  function clear() {
    cancelAnimationFrame(frame);
    paints.length = 0;
    canvas?.remove();
    canvas = ctx = frame = null;
  }
  function refresh(now) {
    if (!canvas?.isConnected || document.hidden || reducedFx()) { clear(); return; }
    const w = document.documentElement.clientWidth, h = document.documentElement.clientHeight;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    if (canvas.width !== Math.round(w*dpr) || canvas.height !== Math.round(h*dpr)) {
      canvas.width = Math.round(w*dpr); canvas.height = Math.round(h*dpr);
    }
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.clearRect(0,0,w,h);
    for (let i=0; i<paints.length;) {
      const item=paints[i], t=(now-item.start)/item.duration;
      if (t>=1) { paints.splice(i,1); continue; }
      i++;
      if (t<0) continue;
      ctx.save();
      ctx.translate(item.at.x,item.at.y);
      ctx.scale(item.scale,item.scale);
      ctx.lineCap='round'; ctx.lineJoin='round';
      ctx.globalAlpha=Math.min(1, t*15, (1-t)*4);
      item.draw(ctx,t);
      ctx.restore();
    }
    if (paints.length) frame=requestAnimationFrame(refresh);
    else clear();
  }
  function add(at,duration,draw,scale=1) {
    if (!at || document.hidden || reducedFx()) return;
    if (!canvas) {
      canvas=document.createElement('canvas'); canvas.className='combat-illustration';
      canvas.setAttribute('aria-hidden','true'); document.getElementById('fx').append(canvas);
      ctx=canvas.getContext('2d');
      if (!ctx) { clear(); return; }
    }
    if (paints.length===24) paints.shift();
    paints.push({at,duration,draw,scale,start:performance.now()});
    if (!frame) frame=requestAnimationFrame(refresh);
  }
  function arc(g,x,y,r,color,width=1,start=0,end=tau) {
    g.beginPath(); g.strokeStyle=color; g.lineWidth=width;
    g.arc(x,y,Math.max(.01,r),start,end); g.stroke();
  }
  function stroke(g,color,width,points) {
    g.beginPath(); g.strokeStyle=color; g.lineWidth=width;
    points.forEach(([x,y],i)=>{ if (i) g.lineTo(x,y); else g.moveTo(x,y); }); g.stroke();
  }
  function fill(g,color,points) {
    g.fillStyle=color; g.beginPath(); points.forEach(([x,y],i)=>{if(i)g.lineTo(x,y);else g.moveTo(x,y);});
    g.closePath();g.fill();
  }
  function glow(g,x,y,r,core,edge) {
    const grad=g.createRadialGradient(x,y,0,x,y,r);
    grad.addColorStop(0,core); grad.addColorStop(.46,edge); grad.addColorStop(1,'transparent');
    g.fillStyle=grad; g.fillRect(x-r,y-r,2*r,2*r);
  }
  function brackets(g,r,color) {
    for(let i=0;i<4;i++){
      g.save();g.rotate(i*Math.PI/2);
      stroke(g,color,2,[[-r+10,-r],[-r,-r],[-r,-r+10]]);g.restore();
    }
  }
  function plane(g,x,y,angle,scale=1) {
    g.save();g.translate(x,y);g.rotate(angle);g.scale(scale,scale);
    const wing=[[12,0],[1,2],[-5,12],[-7,11],[-4,2],[-10,3],[-12,6],[-12,-6],[-10,-3],[-4,-2],[-7,-11],[-5,-12],[1,-2]];
    fill(g,'#233f53',wing);g.strokeStyle='#f4f2da';g.lineWidth=1.15;g.stroke();
    stroke(g,'#e4c98a',1,[[6,0],[-7,0]]);g.restore();
  }
  const travelTime={cannon:225,secondary:255,torpedo:365,air:320,bomb:210,rocket:190,asw:290};
  function approach(defender,attacker) {
    if(!defender||!attacker)return null;
    const dx=attacker.x-defender.x,dy=attacker.y-defender.y,dist=Math.hypot(dx,dy);
    const fraction=dist?Math.min(.46,110/dist):0;
    return {x:defender.x+dx*fraction,y:defender.y+dy*fraction};
  }
  function aim(source,target,color) {
    if (!source || !target) return;
    add(target,310,(g,t)=>{
      brackets(g,34-14*t,color); arc(g,0,0,12,color,1,t*2,t*2+Math.PI);
    });
  }
  function launch(kind,source,target,showMuzzle=true) {
    if (!source || !target || !travelTime[kind]) return 0;
    const dx=target.x-source.x,dy=target.y-source.y;
    if (Math.hypot(dx,dy)<20) return 0;
    const duration=travelTime[kind], tilt=Math.atan2(dy,dx);
    add(source,duration,(g,t)=>{
      const sideX=-Math.sin(tilt),sideY=Math.cos(tilt);
      if(showMuzzle&&(kind==='cannon'||kind==='secondary')&&t<.38){
        g.save();g.rotate(tilt);
        const flash=(1-t/.38)*(kind==='cannon'?36:20);
        fill(g,'#ffd990cc',[[0,-4],[flash*.46,-6],[flash,-2],[flash*.33,1],[flash*.62,5],[0,4]]);
        glow(g,0,0,flash*.8+1,'#fff1bd','#ffc27683');g.restore();
      }
      const point=(u,k=0)=>{
        const bend=(kind==='torpedo'?0:kind==='asw'?44:kind==='air'?27:17)*Math.sin(u*Math.PI);
        return [dx*u+sideX*k*Math.sin(Math.PI*u),dy*u-bend+sideY*k*Math.sin(Math.PI*u)];
      };
      const tracks=kind==='secondary'?4:(kind==='torpedo'||kind==='rocket')?2:kind==='air'?3:1;
      for(let i=0;i<tracks;i++){
        const u=Math.min(1,Math.max(0,t*(1+.10*(tracks-1))-.10*i));
        if(!u)continue;
        const lane=(i-(tracks-1)/2)*(kind==='air'?21:12);
        const [x,y]=point(u,lane),[px,py]=point(Math.max(0,u-.03),lane);
        const direction=Math.atan2(y-py,x-px);
        const trail=Array.from({length:7},(_,j)=>point(Math.max(0,u-(6-j)*.026),lane));
        if(kind==='air'){
          stroke(g,'#daedf678',2,trail);plane(g,x,y,direction,.75);
        }else if(kind==='torpedo'){
          g.save();g.translate(x,y);g.rotate(direction);
          const length=Math.min(52,Math.hypot(dx,dy)*u);
          sprite(g,'wake',-length/2,0,length,15,(t+i*.31)%1);
          stroke(g,'#ade4dd7a',1,[[-length,-5],[-4,0],[-length,5]]);
          g.rotate(Math.PI/4);
          sprite(g,'torpedo',0,0,22);
          g.restore();
        }else if(kind==='bomb'){
          stroke(g,'#f4deae99',2.1,trail);
          g.save();g.translate(x,y);g.rotate(direction);fill(g,'#6f533b',[[7,0],[2,-3],[-4,-3],[-8,-5],[-7,5],[-4,3],[2,3]]);
          g.strokeStyle='#ffe4a8';g.lineWidth=1;g.stroke();g.restore();
        }else if(kind==='asw'){
          stroke(g,'#d1eae391',2,trail);
          g.save();g.translate(x,y);g.rotate(direction);g.fillStyle='#25455d';
          g.fillRect(-7,-4,14,8);g.strokeStyle='#e1dbab';g.strokeRect(-7,-4,14,8);
          stroke(g,'#d4d4a7',2,[[-2,-4],[-2,4]]);g.restore();
        }else{
          stroke(g,kind==='secondary'?'#ffc48e99':'#e98841bf',kind==='secondary'?3:5,trail);
          stroke(g,'#fff3c7',kind==='secondary'?1.3:2.3,trail.slice(4));
          glow(g,x,y,kind==='secondary'?7:11,'#fffbe4','#ffe0a17d');
        }
      }
    });
    return duration;
  }
  function impact(kind,at,blocked=false) {
    if(!at)return;
    add(at,blocked?410:490,(g,t)=>{
      const q=1-(1-t)**2;
      if(blocked){
        shield(g,25+8*q,'#b9e9e8','#619baa52');
      }else if(kind==='torpedo'||kind==='asw'){
        g.save();g.scale(1,.32);
        arc(g,0,4,9+q*47,'#d9fff5d9',2.5);arc(g,0,4,4+q*33,'#82dae7',2);g.restore();
        sprite(g,'splash',0,-10*q,75+40*q,65+50*q,t);
      }else{
        const air=kind==='air', secondary=kind==='secondary';
        for(let i=0;i<(air?3:1);i++){
          const x=air?(i-1)*15:0,y=air?(i%2)*10-6:0;
          glow(g,x,y,(secondary?19:32)*(1+.36*q),'#fff4bc','#ffa954a6');
          for(let j=0;j<8;j++){
            const a=j*tau/8+i, length=(secondary?18:28)+(j%3)*5;
            stroke(g,j%2?'#fff0bb':'#ef955d',1.6,[
              [x+Math.cos(a)*(7+q*length*.48),y+Math.sin(a)*(7+q*length*.48)],
              [x+Math.cos(a)*(8+q*length),y+Math.sin(a)*(8+q*length)+5*t*t]]);
          }
        }
      }
    });
  }
  function shield(g,r,ink,body) {
    const outline=[[0,-r],[r*.83,-r*.67],[r*.73,r*.31],[0,r],[-r*.73,r*.31],[-r*.83,-r*.67]];
    fill(g,body,outline);g.strokeStyle=ink;g.lineWidth=2;g.stroke();
    stroke(g,ink,2,[[-r*.42,1],[-r*.08,r*.29],[r*.48,-r*.32]]);
  }
  function scanner(g,t,sonar) {
    const r=32+9*t, ink=sonar?'#a7e6ff':'#afffd9';
    if(sonar)sprite(g,'sonar-pulse',0,0,r*2);
    if(!sonar){
      g.save();g.rotate(-2.8+4.8*t);
      g.beginPath();g.moveTo(0,0);g.arc(0,0,r,0,.85);g.closePath();g.fillStyle='#6de7aea6';g.fill();
      stroke(g,ink,2,[[0,0],[r,0]]);g.restore();
    }
    for(let i=0;i<3;i++)arc(g,0,0,sonar?5+((t+i/3)%1)*38:r*(i+1)/3,ink,sonar?1.6:1);
    for(let i=0;i<16;i++){
      const a=i*tau/16;
      stroke(g,ink,1,[[Math.cos(a)*r,Math.sin(a)*r],[Math.cos(a)*(r+(i%4?2:5)),Math.sin(a)*(r+(i%4?2:5))]]);
    }
    sprite(g,sonar?'hydro':'radar',0,0,27);
  }
  function cloud(g,t,key) {
    const creep=key==='creeping_smoke',fuel=key==='fuel_smoke',short=key==='short_smoke',air=key==='air_smoke';
    const count=short?4:7;
    for(let i=0;i<count;i++){
      const lane=i/(count-1)-.5;
      const x=lane*(creep?102:short?45:72)+(fuel?34*t:Math.sin(i+3*t)*6);
      const y=(air?-20+21*t:4)-11*t+Math.cos(i*2)*6;
      sprite(g,'smoke',x,y,30+34*t,32+30*t,Math.min(.98,t*.72+i*.027));
    }
    if(air)plane(g,75*t-32,-29,0,.64);
  }
  function machinery(g,t,reload) {
    for(let i=0;i<8;i++){
      const a=t*1.2+i*tau/8;
      arc(g,0,0,27,'#f0d7a3',3,a,a+.5);
    }
    if(reload){
      for(let i=-1;i<=1;i++)fill(g,'#ffdfa5',[[i*8-2,10],[i*8-2,-6],[i*8,-11],[i*8+2,-6],[i*8+2,10]]);
    }else{
      sprite(g,'repair',0,-3*t,40+7*t);
    }
  }
  function pennon(g,t) {
    const y=9-7*t;
    stroke(g,'#ffebbf',2,[[-13,23],[-13,-26]]);
    fill(g,'#c65358',[[-12,-25],[15,-23+3*Math.sin(4*t)],[25,-17],[-1,-14],[-12,-12]]);
    for(let i=0;i<2;i++)stroke(g,'#ffe19d',2,[[-2,y+i*7],[5,y-5+i*7],[12,y+i*7]]);
  }
  function equipment(key,at) {
    add(at, /smoke|radar|hydro/.test(key)?780:570,(g,t)=>{
      if(/smoke/.test(key))cloud(g,t,key);
      else if(['radar','hydro','sonar_ping','revealed'].includes(key))scanner(g,t,key!=='radar'&&key!=='revealed');
      else if(key==='dive'){
        for(let i=0;i<3;i++){g.save();g.translate(0,6*i);g.scale(1,.25);arc(g,0,0,12+30*t+i*3,'#9be3e3b0',2);g.restore();}
        stroke(g,'#c8efe6',2,[[-8,-12+12*t],[0,-5+12*t],[8,-12+12*t]]);
      }else if(key==='air_evade'||key==='air_cooling'){
        const u=t*Math.PI*1.35;
        stroke(g,'#b3e4edad',1.5,Array.from({length:12},(_,i)=>[(i-6)*4,Math.sin(u+i*.33)*8]));
        plane(g,23,Math.sin(u+3.63)*8,0,.85);
      }else if(['engine_boost','boost'].includes(key)){
        for(let i=0;i<3;i++)stroke(g,'#a9ffe5',3,[[i*11-28,-12],[i*11-17+6*t,0],[i*11-28,12]]);
      }else if(key==='air_repair'||key==='air_dcp'){
        g.translate(0,t*20-15);
        arc(g,0,-7,20,'#d8f5e8',2,Math.PI,tau);
        stroke(g,'#c4e7d6',1,[[-20,-7],[-5,10],[5,10],[20,-7]]);
        stroke(g,'#c4e7d6',1,[[0,-7],[0,10]]);
        g.fillStyle='#396963';g.fillRect(-8,10,16,12);
        stroke(g,'#e5f9d7',2,[[-4,16],[4,16]]);stroke(g,'#e5f9d7',2,[[0,12],[0,20]]);
      }else if(key==='hull_dcp'){
        brackets(g,26,'#b5f4de');
        const y=t*38-19;
        stroke(g,'#e1ffe9',2,[[-17,y],[17,y]]);
        stroke(g,'#79cfae',2,[[-10,3],[-2,9],[11,-7]]);
      }else if(['repair_party','timed_heal','pooled_repair','specialized_repair','support_repair'].includes(key))machinery(g,t,false);
      else if(key==='torpedo_reload'){
        for(let i=0;i<2;i++){
          const x=3*i-8*t,y=11*i-6;
          fill(g,'#8adad2',[[x-15,y-2],[x+9,y-2],[x+16,y],[x+9,y+2],[x-15,y+2]]);
        }
        arc(g,0,0,26,'#c8dfbf',2,t*2,t*2+5);
      }else if(['gun_reload','burst','disrupt'].includes(key))machinery(g,t,true);
      else if(['patrol','hull_fighter','squadron','flight'].includes(key)){
        arc(g,0,0,28,'#c5e9efad',1);
        for(let i=0;i<2;i++){const a=t*2.3+i*Math.PI;plane(g,Math.cos(a)*28,Math.sin(a)*28,a+Math.PI/2,.78);}
      }else if(key==='armor'||key==='piercing')shield(g,25,'#e9d3a4','#8170484d');
      else brackets(g,30-8*t,'#e7c98b');
    });
  }
  function honor(key,at) {
    if(!at || !['watch','mines','hero','bulwark'].includes(key))return;
    add(at,780,(g,t)=>{
      const r=27+9*(1-t)**2;
      g.scale(.95+.14*Math.sin(t*Math.PI),.95+.14*Math.sin(t*Math.PI));
      if(key==='bulwark')shield(g,r,'#d5c2ff','#595189a8');
      else if(key==='hero')pennon(g,t);
      else if(key==='watch'){
        for(const x of [-13,13]){
          glow(g,x,0,16,'#88c5bd','#355e64');
          arc(g,x,0,13,'#ebd59d',2);arc(g,x,0,10,'#a4dfd6',1);
          stroke(g,'#e5f4dc',1,[[x-5,0],[x+5,0]]);
        }
        stroke(g,'#ebd59d',2,[[-9,-13],[0,-17],[9,-13]]);
        brackets(g,29+7*(1-t),'#e5dfb2');
      }else{
        g.translate(0,3*Math.sin(t*6));arc(g,0,0,12,'#b9ece3',2);
        for(let i=0;i<8;i++){const a=i*tau/8;stroke(g,'#b9ece3',2,[[Math.cos(a)*12,Math.sin(a)*12],[Math.cos(a)*18,Math.sin(a)*18]]);}
        stroke(g,'#7ec6bc',1,[[0,13],[0,21],[3,27],[0,34]]);
        arc(g,0,0,r,'#9cddd177',1);
      }
    });
  }
  function link(key,from,to) {
    if(!from||!to)return;
    const dx=to.x-from.x,dy=to.y-from.y;
    if(Math.hypot(dx,dy)<30)return;
    const color={hero:'#f2b777',mines:'#83dbcb',watch:'#e5ca8a',bulwark:'#cdb4f1'}[key];
    if(!color)return;
    const point=u=>[dx*u,dy*u-24*Math.sin(u*Math.PI)];
    add(from,460,(g,t)=>{
      const end=Math.min(1,t*1.65), start=Math.max(0,end-.45);
      const points=Array.from({length:9},(_,i)=>point(start+(end-start)*i/8));
      stroke(g,'#283e4e83',4,points);
      g.setLineDash([7,4]);g.lineDashOffset=-20*t;stroke(g,color,2,points);g.setLineDash([]);
      const [x,y]=point(end);fill(g,color,[[x,y-4],[x+4,y],[x,y+4],[x-4,y]]);
    });
  }
  function airDefense(defender,attacker,intercept,loss) {
    if(!defender||!attacker)return;
    const dx=attacker.x-defender.x,dy=attacker.y-defender.y, distance=Math.hypot(dx,dy);
    if(!distance)return;
    const x=dx/distance,y=dy/distance,reach=Math.min(110,distance*.46);
    const inboundAngle=Math.atan2(-dy,-dx);
    add(defender,intercept?620:520,(g,t)=>{
      const range=reach*(1.12-.60*t);
      const dodge=t>.56?(t-.56)*30:0;
      const px=x*range-y*dodge,py=y*range+x*dodge;
      plane(g,px,py,inboundAngle+t*.32,.9);
      if(intercept){
        const pass=(t-.44)*95;
        plane(g,px-y*pass,py+x*pass,Math.atan2(x,-y),.87);
        stroke(g,'#c4ebffc9',2,[[px-y*pass+y*20,py+x*pass-x*20],[px-y*pass+y*9,py+x*pass-x*9]]);
      }else{
        for(let i=0;i<5;i++){
          const u=(t*2.25+i*.24)%1, offset=(i-1.5)*5;
          const barrel=(i%2?1:-1)*15;
          const sx=x*12-y*barrel,sy=y*12+x*barrel;
          const ex=px-y*offset-sx,ey=py+x*offset-sy,start=Math.max(0,u-.22);
          const trace=[[sx+ex*start,sy+ey*start],[sx+ex*u,sy+ey*u]];
          stroke(g,'#664534b8',3.5,trace);stroke(g,i%2?'#fff2bc':'#ffc078',1.9,trace);
          if(u<.35)glow(g,sx,sy,(.4-u)*30,'#fff0bc','#ea9e62a6');
        }
      }
      if(loss&&t>.52){
        const s=(t-.52)*2;
        glow(g,px,py,8+s*9,'#fff4ca','#e6a36998');
        for(let i=0;i<3;i++)arc(g,px,py,3+s*(9+3*i),'#cbd3bf88',1.4,i*2,i*2+1.2);
      }
    });
    return {x:defender.x+x*reach,y:defender.y+y*reach};
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden)clear();});
  return Object.freeze({aim,launch,impact,equipment,honor,link,airDefense,approach,clear,travelTime:Object.freeze(travelTime)});
})();
