'use strict';

// The live page receives focus and input. These noninteractive print fragments
// show the two sides of one bending sheet until it settles on the binding.
const duelBook = (() => {
  const turns = new WeakMap();

  function capture(spread) {
    const bounds = spread.getBoundingClientRect();
    const geometry=getComputedStyle(spread);
    const width=parseFloat(geometry.width),height=parseFloat(geometry.height);
    const scale = bounds.width / width, tiles=[];
    for(const element of spread.children){
      const rect = element.getBoundingClientRect();
      if(rect.bottom<=bounds.top || rect.top>=bounds.bottom || rect.right<=bounds.left || rect.left>=bounds.right)continue;
      tiles.push({element, left:(rect.left - bounds.left) / scale, top:(rect.top - bounds.top) / scale,
        width:rect.width / scale, height:rect.height / scale, scroll:element.scrollTop});
    }
    return {tiles,width,height};
  }

  function paperCopy(tile){
    if(!tile.template){
      const print=tile.element.cloneNode(true);
      print.classList.remove('archive-appearing');
      for(const unused of print.querySelectorAll('.archive-slip,.foil-layer'))unused.remove();
      for(const node of [print,...print.querySelectorAll('[id],button,input,select,a,[tabindex]')]){
        node.removeAttribute('id');
        if(node.matches('button,input,select,a,[tabindex]')){
          node.tabIndex=-1;
          for(const attr of [...node.attributes]){
            if(/^data-(deck-|manual-|paging|clear-filter|all-achievements)/.test(attr.name))node.removeAttribute(attr.name);
          }
        }
      }
      tile.template=print;
    }
    return tile.template.isConnected || tile.template.parentElement ? tile.template.cloneNode(true) : tile.template;
  }

  function printWindow(snapshot, start, width, blank=false) {
    const paper = document.createElement('div');
    paper.className = 'book-print';
    // Clip one full-size piece of stock. Each strip then keeps the same
    // cover crop and grain coordinates as the page underneath it.
    paper.style.setProperty('--print-width',snapshot.width+'px');
    paper.style.setProperty('--print-height',snapshot.height+'px');
    paper.style.setProperty('--print-left',-start+'px');
    if(blank)return paper;
    const ink=document.createElement('div');
    ink.className='book-ink';paper.append(ink);
    for (const tile of snapshot.tiles) {
      if (Math.min(tile.left+tile.width,start+width)-Math.max(tile.left,start)<=.75 ||
          tile.top >= snapshot.height || tile.top + tile.height <= 0) continue;
      const copy = paperCopy(tile);
      Object.assign(copy.style, {position:'absolute', margin:'0', left:(tile.left - start) + 'px',
        top:tile.top + 'px', width:tile.width + 'px', height:tile.height + 'px'});
      ink.append(copy);
      if (tile.scroll) copy.dataset.printScroll = tile.scroll;
    }
    return paper;
  }

  function stop(stage) {
    stage?.querySelector(':scope > .archive-leaving')?.remove();
    const active = stage && turns.get(stage);
    if (active) {
      active.sizeObserver.disconnect();
      clearTimeout(active.cleanup);
      active.layer.remove();
      turns.delete(stage);
    }
  }

  function archivePrint(grid){
    if(!grid?.children.length||!grid.offsetWidth||!grid.offsetHeight||reducedFx())return null;
    return {key:grid.dataset.cardsKey,sheet:capture(grid)};
  }
  function fadeCards(grid, previous, artwork){
    if(reducedFx()||!grid.offsetWidth)return;
    if(previous){
      const ghost=printWindow(previous.sheet,0,previous.sheet.width);
      ghost.classList.add('archive-leaving');
      ghost.inert=true;ghost.setAttribute('aria-hidden','true');
      grid.parentElement.append(ghost);
      // Removing the print on a timeout also works when motion is disabled mid-fade.
      setTimeout(()=>ghost.remove(),165);
    }
    Array.from(grid.children).forEach((entry,index)=>{
      entry.style.setProperty('--entry-delay',(Math.min(index,9)*16+(previous?35:0))+'ms');
      entry.classList.add('archive-appearing');
      const photo=entry.querySelector('.gallery-art'), url=artwork[index];
      if(!photo||!url||DuelArtCache.peek(url))return;
      photo.classList.add('archive-awaiting-photo');
      DuelArtCache.load(url).then(ready=>{
        photo.classList.remove('archive-awaiting-photo');
        if(ready&&photo.isConnected&&!reducedFx())photo.classList.add('archive-photo-ready');
      });
    });
  }

  // For each strip, project its two vertical edges onto a trapezoid. A
  // continuous variation in the local angle makes the free edge lead the
  // spine. Both sides can be visible at once along the changing bend.
  function stripTransform(left, right, width, height) {
    const scaleLeft = (left.bottom - left.top) / height;
    const scaleRight = (right.bottom - right.top) / height;
    const perspective = scaleLeft / scaleRight;
    const horizontal = (right.x * perspective - left.x) / width;
    const tilt = (right.top * perspective - left.top) / width;
    return 'matrix3d(' + [horizontal, tilt, 0, (perspective - 1) / width,
      0, scaleLeft, 0, 0, 0, 0, 1, 0, left.x, left.top, 0, 1].join(',') + ')';
  }

  // Photographs mounted on the page bend mainly at their edges. Keep each
  // card column in a single facet and place the additional bend in the gutters.
  function foldEdges(old,next,width,hinge,delta,archive){
    if(!archive)return [0,.09,.34,.66,.91,1].map(s=>s*width);
    const spans=[];
    for(const [snapshot,sign] of [[old,delta],[next,-delta]]){
      for(const tile of snapshot.tiles){
        const a=sign*(tile.left-hinge), b=sign*(tile.left+tile.width-hinge);
        const lo=Math.max(0,Math.min(a,b)), hi=Math.min(width,Math.max(a,b));
        if(hi>lo)spans.push([lo,hi]);
      }
    }
    spans.sort((a,b)=>a[0]-b[0]);
    const columns=[];
    for(const [lo,hi] of spans){
      const last=columns[columns.length-1];
      if(last&&lo<=last[1]+1)last[1]=Math.max(last[1],hi);
      else columns.push([lo,hi]);
    }
    const edges=[0];
    function add(x){if(x-edges[edges.length-1]>.75)edges.push(x);}
    for(const [lo,hi] of columns){
      add(lo);
      // A single broad column on a small window still curves at mid-span.
      if(hi-lo>width*.65)add((lo+hi)/2);
      add(hi);
    }
    add(width);edges[edges.length-1]=width;
    return edges.length>1?edges:[0,width];
  }

  function turn(stage, delta, change) {
    stop(stage);
    if (reducedFx() || !stage.offsetWidth || !stage.offsetHeight) { change(); return; }
    const spread = stage.firstElementChild;
    const old = capture(spread);
    change();
    const next = capture(spread);
    const single = stage.classList.contains('manual-stage') && compactManual.matches;
    const width = next.width / (single ? 1 : 2), height = next.height;
    const forward = delta > 0;
    const hinge = single ? (forward ? 0 : width) : width;
    const layer = document.createElement('div');
    layer.className = 'book-turn' + (single ? ' single-leaf' : '');
    if(spread.id==='fileGrid')layer.classList.add('archive-turn');
    layer.inert = true;
    layer.setAttribute('aria-hidden','true');
    if (!single) {
      const stationary = printWindow(old, forward ? 0 : width, width);
      stationary.classList.add('book-stationary');
      stationary.style.left = forward ? '0' : '50%';
      layer.append(stationary);
    }
    const shadow = document.createElement('div');
    shadow.className = 'book-cast-shadow';
    layer.append(shadow);
    const edges=foldEdges(old,next,width,hinge,delta,spread.id==='fileGrid');
    const strips = edges.slice(1).map((end,i) => {
      const begin=edges[i], step=end-begin;
      const slice = document.createElement('div');
      slice.className = 'book-strip';
      slice.style.width = (step + .5) + 'px';
      slice.style.zIndex=String(3+i);
      const frontStart = forward ? hinge+begin : hinge-end;
      const front = printWindow(old, frontStart, step + .5);
      const backStart = single ? next.width-frontStart-step
        : forward ? hinge-end : hinge+begin;
      const back = printWindow(next, backStart, step + .5, single);
      back.classList.add('book-print','back-print');
      const shade=document.createElement('i'),shine=document.createElement('i');
      shade.className='book-curvature';shine.className='book-reflection';
      slice.append(front,back,shade,shine);
      layer.append(slice);
      return {slice,front,back,shade,shine,step,middle:(begin+end)/(2*width),s:end/width,
        transforms:[],dark:[],light:[],cross:1};
    });
    stage.append(layer);
    for (const copy of layer.querySelectorAll('[data-print-scroll]')) copy.scrollTop = Number(copy.dataset.printScroll);
    // Submit the curl once. The compositor can advance it without repeatedly
    // measuring the stage, cloning card art, or repainting gradients in JavaScript.
    const shadowFrames=[],samples=40,duration=740;
    for(let frame=0;frame<=samples;frame++){
      const t=frame/samples;
      const progress = t*t*(3-2*t);
      const lift = Math.sin(Math.PI*progress);
      const angle = s => Math.PI*progress + lift*(1.96*s-.82);
      let x = 0, depth = 0;
      let edge = {x:hinge,top:0,bottom:height};
      for (const strip of strips) {
        const {step,middle,s}=strip;
        const a = angle(middle);
        x += step * Math.cos(a);
        depth += step * Math.sin(a);
        const h = Math.max(0,depth/width);
        const curl = lift*s*s;
        const outer = {x:hinge + delta*x*(1+.12*h),
          top:-height*.07*h + height*.10*curl, bottom:height*(1+.06*h-.20*curl)};
        const increasing = outer.x >= edge.x;
        const frontFacing = forward === increasing;
        if(!frontFacing&&strip.cross===1)strip.cross=t;
        strip.transforms.push({transform:stripTransform(increasing?edge:outer,increasing?outer:edge,step,height)});
        strip.dark.push({opacity:lift*(.04+.23*Math.sin(a)**2)});
        strip.light.push({opacity:lift*.24*Math.max(0,Math.cos(a-1.16))**10});
        edge = outer;
      }
      const shadowWidth = width*(.12+.5*lift);
      shadowFrames.push({transform:'translateX('+(edge.x-shadowWidth*.52)+'px) scaleX('+shadowWidth/width+')',opacity:lift*.48});
    }
    const timing={duration,fill:'both'};
    for(const strip of strips){
      strip.slice.animate(strip.transforms,timing);
      strip.shade.animate(strip.dark,timing);
      strip.shine.animate(strip.light,timing);
      // The back face is opaque paper; bringing it to the front edge-on also
      // covers the front without a second animation or a mid-turn layout pass.
      strip.back.animate([{offset:0,opacity:0},{offset:strip.cross,opacity:0},
        {offset:strip.cross,opacity:1},{offset:1,opacity:1}],timing);
    }
    shadow.style.width=width+'px';shadow.style.transformOrigin='left center';
    const clock=shadow.animate(shadowFrames,timing);
    const finish=()=>{if(turns.get(stage)?.layer===layer)stop(stage);};
    const originalWidth=stage.clientWidth,originalHeight=stage.clientHeight;
    const sizeObserver=new ResizeObserver(()=>{
      if(stage.clientWidth!==originalWidth||stage.clientHeight!==originalHeight)finish();
    });
    turns.set(stage,{layer,sizeObserver,cleanup:setTimeout(finish,duration+100)});
    sizeObserver.observe(stage);
    clock.onfinish=finish;
  }

const chapters = [
    {
      title: '开局与回合',
      lead: '起手换牌后，舰船可免费部署到待命区。出航才支付舰卡左上角的指挥费用。回合末可密令一艘舰转点；双方各行动一次后，所有前出舰队同步航行与争点。',
      art: ['hulls/tide.webp', '基林', '待命时可用消耗品，抵达前线后可向射程内已点亮的敌舰开火。'],
      metrics: [['4 张','起手至少 2 艘舰'],['18 张','默认牌组'],['4 个','每个战区的己方舰位']],
      entries: [
        ['借舰练完一局', '进入「新手教学局」后，检视得梅因的舰中防雷，免费部署并付费出航，在前线使用雷达、开炮和翻伏牌。随后调岛风争点、换位、投雷并返港核对耐久与装填。最后自由指挥，直到产生正式战报。'],
        ['编成与设置', '演习和好友房可设 6～12 种舰、0～4 个成就牌位、耐久倍率、限时及胜利分数。编成牌库右侧可点击出战舰船或成就牌名额跳转。单人初次默认入门，以后沿用上次选的难度。关闭成就牌位时双方都不带成就牌。'],
        ['怎么选对手', '入门的舰卡以白档为主，适合练部署与读图。标准开始搭配更高档的舰卡与成就；老练会用金、红成就组织检索与压制，优先比较它的可用指挥和已部署舰。对手的借用卡不写入你的账号。'],
        ['系列赛', 'BO1 一局定结果；BO3 先胜两局，BO5 先胜三局。多局赛遇到平局时胜场不变。每局沿用开赛编成，重抽海图和起手，先后手互换。好友双方在战报上确认就绪后继续。'],
        ['换牌', '双方各拿 4 张起手牌。点选想换掉的牌，再确认起手；也可全部保留。先手首回合不抽牌，之后每个己方回合开始抽 1 张。'],
        ['部署与行动', '点一张舰卡并确认部署，舰船进入本阵最靠左的空位。本阵与各据点分别容纳双方各四艘，总在场数受本局编成限制。敌方只会看到匿名牌背。在港可维修、使用消耗品和等待装填。'],
        ['转点与返港', '回合末可调遣一艘前线舰前往另一据点或返回待命区。两种调遣均按原舰航速收费。40 节及以上免费，27～不足 40 节花 1 指挥，低于 27 节花 2。引擎增压开启后减 1，最低免费。返港途中可能被攻击，抵港后进入隐蔽保护。再次出航按舰卡当前出航价收费。'],
        ['操作限时', '可选的操作限时用真实秒数。主行动超时会直接结束回合，伏牌响应超时会自动放行。海图另外有固定 20 分钟模拟时间，每方结束一次行动回合扣 20 秒。'],
        ['结束回合', '可直接结束，也可用合格舰船执行一项回合末命令。掩护旗舰可拦下敌方的直接炮击，静默戒备可准备先制，海图调遣可推进争点。选定舰船下令后，回合立即交给对手。'],
        ['读牌与看目标', '检视卡牌可查详细效果。点选手牌或场上舰船后，按高亮舰位和右侧行动栏执行。切换弹种后，行动栏随目标更新本次炮击信息。']
      ],
      example: '首回合有 8 指挥。先免费部署两艘舰，再派一艘出航价为 5 的舰去 A 点。此时支付 5 点，余下指挥按回合末储备规则结算。'
    },
    {
      title: '牌面数字',
      lead: '牌面常驻费用、火力和耐久。鼠标悬停或用键盘聚焦可查防空、满隐蔽、射程与装填。场上耐久与火力会随交战和技能变化。',
      art: ['hulls/dawn.webp', '白档大和', '下面是满耐久时的舰卡数值。检视舰卡还能看到专长与舰装。'],
      metrics: [['5 指挥','出航费用'],['⚔ 5','舰炮交战的基础火力'],['♥ 7/7','当前耐久 / 最大耐久'],['防空 2','敌方中队出击时增加 2 暴露']],
      entries: [
        ['左上角数字 · 费用', '舰卡标的是从待命区出航所需的指挥。指令和成就牌在打出时付费。反应牌标的是翻牌时要付的储备，盖放时免费。舰装费用写在技能栏。'],
        ['⚔ 火力 · 持续输出', '以本舰普通模式各可选弹种中最高的理论分钟伤害（DPM）计算白档火力：每 80,000 点折 1 点，四舍五入，有炮为 1～8 点。无主炮舰不能发动舰炮或还击，可用实际配备的航空、鱼雷等武器。'],
        ['一次齐射', '白档火力乘原装主炮的装填格数，再加一次稀有度和临时火力修正。快速炮把 20 秒内的持续射击合并到一次行动，慢速炮在装填完成后集中打出；之后仍要结算弹种、护甲、射角和减伤。分弹种 DPM 见舰卡详情。'],
        ['♥ 耐久 · 舰船生命', '例如 3/6 表示当前剩 3 点，最多可修到 6。耐久归零即击沉。100% 时旗舰耐久为 18，默认 200% 时为 36；舰牌耐久也随倍率调整，按最终牌面读数。'],
        ['舰种与防空', 'X 是舰船等级。DD 驱逐、CA 巡洋、BB 战列、CV 航母、SS 潜艇。舰种影响争点权重。防空数字表示敌方中队攻击本舰时增加多少暴露。'],
        ['稀有度 · 舰历规则', '舰船稀有度按账号单舰战力映射，同服单舰 PR 前十经核实后为红档。命中修正先提高基础命中至多 100%，多出的部分可抵消目标稀有度闪避。接着计入目标规避，机动和换位照常生效。成就牌按牌面效果结算。']
      ],
      example: '白、绿、蓝、紫、金、红舰卡的火力／耐久加成依次是 +0/+0、+0/+1、+1/+1、+1/+2、+2/+2、+2/+3。命中与闪避修正均从白档的 0 起，每级增加 1 个百分点，红档为 5 个百分点。'
    },
    {
      title: '指挥与储备',
      lead: '指挥用于己方行动，储备用于敌方主动炮击时翻伏牌。两者都在双方舰队栏显示。',
      art: ['cards/smoke.webp', '雾幕转向', '友舰被主动炮击时翻开，本次受伤减少 2 点。'],
      metrics: [['8 → 12','海图演习的基础指挥额度'],['0 / 1','回合外可用的储备'],['1 张','每方的反应槽']],
      entries: [
        ['指挥 3/8', '左边的 3 是现在能花的指挥，右边的 8 是本回合补给额度。海图演习的基础补给依次为 8、10、11、12 点，此后维持 12 点。'],
        ['账号战力与指挥', '舰历规则下，账号综合战力达到 40,000，首回合多补 1 指挥；达到 90,000，第五个己方回合起上限再加 1。高档账号前五次海图补给为 9、10、11、12、13。好友房的标准规则和新手教学使用基础补给。'],
        ['回合结束时留点', '结束回合时，剩 1 点或更多指挥都会转成 1 点储备。剩 0 点则没有储备。没花掉的储备在下个己方回合开始时清空。'],
        ['勤务调度', '补给签收单花 1 指挥，从牌库检索首张勤务或反应牌。装填接班花 1 指挥，为一艘友舰的主炮装填推进 20 秒。已开炮的舰船仍要等攻击机会刷新。'],
        ['盖放伏牌', '己方回合可把反应牌免费放进反应槽。新盖的牌会替换已有伏牌。敌方的主动炮击符合牌面条件且你有储备时，才会出现翻牌机会。'],
        ['反击与救援', '交叉校射在友舰能够还击时使该次还击火力加 2。海上救援在交火结束后抽 1 张牌，受击友舰沉没时改抽 2 张。'],
        ['翻开或放行', '翻牌消耗 1 储备，随后继续结算炮击。放行会留下伏牌与现有储备。雾幕转向护友舰，警戒曳光则为旗舰减免 3 点。'],
        ['手牌与牌库', '舰队栏的「手」是手牌数，「库」是尚未抽出的牌数。手牌和场上合计不足两艘舰时，例行抽牌优先补充一艘符合条件的舰船。换牌后仍保底两艘舰。海图演习牌库耗尽后，该次抽牌结束；场上和手里的舰船仍可争点、换位与返港再出航。']
      ],
      example: '先盖一张雾幕转向。本回合有 4 指挥，派一艘 3 费舰出航。结束后有 1 储备。下次敌舰主动炮击符合条件的友舰时，就可以翻牌减伤。'
    },
    {
      title: '炮战与舰位',
      lead: '先选已就绪的己方舰，再看目标和预估。直接打旗舰、打护航舰和打其他舰的结果不同。',
      art: ['hulls/dawn.webp', '舰炮交战', '火力决定基础炮击和还击。重炮穿甲可在主动炮击时忽略目标重装防护。'],
      metrics: [['每舰 1 次','通常每个己方回合主动炮击'],['1 指挥','普通编队换位'],['36 耐久','默认 200% 的开局旗舰生命']],
      entries: [
        ['就绪与已开火', '新入列舰通常在下个己方回合才可主动炮击。本回合开火后会失去就绪。引擎增压和主炮装填助推可以按技能条件提前或再次就绪。'],
        ['还击与击沉', '主炮开火会引起开火暴露。敌方取得攻击者视野后，受击舰还须有就绪的主炮、合法射程和开火条件才能还击。双方同时开火时，已经打出的炮弹仍会结算。旗舰不还击。'],
        ['旗舰失联', '控制过据点或击沉敌舰即可获得敌方旗舰坐标。旗舰耐久归零后，由备用指挥部接替。接下来两个己方回合各少补 2 指挥，随后补给恢复；已失联的旗舰退出攻击和维修目标。海图胜负由全歼、比分和时间决定。'],
        ['旗舰掩护', '结束回合时，可派一艘在水面、未主动炮击、未隐蔽且未增压的舰船掩护旗舰。对手不能直接炮击受掩护的旗舰，仍可攻击其他可见舰船。掩护在你下个回合开始时解除。'],
        ['舰位与换位', '每边有 1～4 号舰位。每个己方回合可花 1 指挥换位一次，移入空位或与可换位友舰交换。深潜舰不能换位。舰位关系到炮击角度、鱼雷命中、水声探测和本土烟区。'],
        ['读目标信息', '悬停敌舰，先看实际距离和最终命中率，再比较命中伤害与期望伤害。可还击的对手单独计算命中率。移动指针可比较另一艘已点亮敌舰。']
      ],
      example: '正对佛蒙特的 32 毫米舰艏时，大和的 460 毫米 AP 可以碾压外板。换到侧面后再悬停目标，比较命中率、命中后的跳弹率与期望伤害。'
    },
    {
      title: '主炮弹种',
      lead: '选中已就绪的舰船，在行动栏选弹，再观察敌舰的交战预估。舰卡只列出该主炮经核验的可用弹种。',
      art: ['cards/salvo.webp', '瞄准与装填', '同一艘舰换弹后，目标的舰种、护甲和舰位会决定这轮齐射的收益。'],
      metrics: [['AP','穿甲弹 · 穿深随距离变化'],['HE','高爆弹 · 免跳弹与起火'],['SAP','半穿甲弹 · 固定穿深']],
      entries: [
        ['舰位与入射角', '正对舰位打舰艏，错开一格打中段，错开两格或三格打侧舷。对应入射角为 60°、40°、20°、0°。目标掩护旗舰时依次为 85°、75°、52°、25°。0° 表示垂直击中装甲。'],
        ['起跳角与必跳角', 'AP 和 SAP 命中后按本舰炮弹判定。在起跳角至必跳角之间，跳弹率从 0% 升至 100%。普通 AP 多为 45°～60°，得梅因 AP 为 60°～67.5°，威尼斯 SAP 为 70°～80°。口径大于板厚的 14.3 倍时可碾压。'],
        ['距离穿深与核心区', 'AP 穿深随距离变化，在两个距离采样点间按比例换算。HE 与 SAP 使用本弹固定穿深。侧舷露出且目标未掩护旗舰时，三种炮弹均可在穿深达到侧舷及核心防护门槛后打出核心伤害。有核心区的舰种是战列、巡洋和航母。'],
        ['转瞄薄甲', '中段或侧舷取得穿透伤害的机会低于 35% 时，舰炮会尝试转瞄更薄的装甲。预估里的箭头依次标出原定部位和实际瞄准部位。转瞄击穿可造成半伤，AP 也可能过穿。'],
        ['对驱逐的弹种选择', '380 毫米及以上的 AP、SAP 击穿驱逐后按原齐射的三分之一限伤，向上取整。HE 保留常规直伤并免于跳弹，可点火的 HE 碎弹时也有机会点燃目标。大口径舰还击驱逐或在据点自动接敌时，优先使用可用的 HE 对付驱逐。']
      ],
      example: '用劳里亚对付米诺陶时，先比较正对与错开两格的目标预估。侧舷暴露且未掩护时，劳里亚的 457 mm SAP 有 114 mm 固定穿深，可击穿米诺陶的 101 mm 核心。开火后点「交战记录」核对命中部位。'
    },
    {
      title: '隐蔽与先制',
      lead: '隐蔽决定谁能准备先制，航速和转向决定怎么抢位、怎么规避。先制改变一次舰炮交火中的先后顺序。',
      art: ['hulls/wake.webp', '克莱贝尔', '原舰航速 44 节，适合配合引擎增压快速换线。'],
      metrics: [['水面隐蔽','原舰海面被发现距离 × 0.9 × 0.9'],['航速','原舰最高速度，单位为节'],['机动','综合转向半径与转舵时间']],
      entries: [
        ['满隐蔽与暗牌', '隐蔽技能与隐蔽插分别乘 0.9，岛风满隐蔽为 5.6 km。待命区内的敌舰持续隐蔽。右上角的牌背汇总待命和其他未定位的敌舰。任一友舰点亮目标后，全队可在对应舰位看到明牌。再次灭点时，海图白框保留最后观测位置。'],
        ['实时点亮与白框', '绿色舰标是我方，红色是实时点亮的敌舰。待命和驻守舰的舰艏朝向对面阵位，航行中指向已走过的航向。灭点白框冻结最后看见的坐标、朝向与时间。对手可能早已改航。'],
        ['开火与火灾', '水面舰在烟外开火，海面被发现距离扩大至至少该舰当前炮程。烟中按主炮口径判定：380 mm 及以上开火会亮牌 1 个行动回合，低于 380 mm 开火保持烟幕隐蔽。雷达与水声搜索可穿烟点亮目标。起火时海面被发现距离额外增加 2 km。'],
        ['静默戒备', '回合末可指派一艘符合掩护条件的高隐蔽水面舰进入静默戒备。这个选择和掩护旗舰、争点互斥。戒备持续到第一次舰对舰炮战，最长到本舰所属方下次回合结束。'],
        ['先制与还击', '双方先处理可用伏牌，再开炮。只有一方拥有先制时，它先打；若第一炮击沉对手，对手的炮击取消。双方都拥有先制，或双方都没有先制时，按同时开炮处理。'],
        ['雷达看哪些舰位', '不足 9 km 时照正对的同号舰位，另可从同区左右相邻舰位中点亮一艘水面敌舰。达到 9 km 且不足 12 km 时照本区全部四位。达到 12 km 时再照每个相邻前线战区的一处接壤舰位。舰装栏的「侧翼择一」列出候选舰位。'],
        ['穿烟与解除戒备', '监视雷达穿透烟幕，点亮覆盖舰位上的水面敌舰并解除静默戒备。待命区受保护。扫描随舰船移动更新，友舰共享视野。遇到转点中的敌舰，可在它的「雷达锁定」状态查看实际扫到的位置。'],
        ['水听对舰与探雷', '水声搜索的原舰对舰距离达到 5 km 时，可探测本区正对一格的水面舰和潜望镜深度敌艇。低于 5 km 时只探雷。探雷半径按原舰单独计算，可在舰装栏查看。'],
        ['高速换位', '换位仍按己方每回合一次计。高速舰可借引擎增压获得一次免指挥的换位。选择航线时，也要考虑鱼雷正在往哪个舰位走。'],
        ['主动规避', '水面舰实际花费指挥换位后，直到下个己方回合开始都会获得额外规避率，期间的炮击和鱼雷分别判定。免费换位仍可离开原航线。']
      ],
      example: '春云和果敢的航速接近，分别为 35.7 节和 35 节。果敢的转向半径是 630 米，春云是 830 米。春云的炮火能持续压制，果敢更适合换位后接一轮炮。'
    },
    {
      title: '散布与装填',
      lead: '齐射以当前火力为基础，计算连续压制、弹种与命中修正，再处理伏牌和装甲。舰卡详览可查看原舰数据与牌桌档位。',
      art: ['hulls/solstice.webp', '佛蒙特', '原舰装填 40 秒。牌桌上适合选择重炮目标，有计划地留出装填时间。'],
      metrics: [['实测公里','按舰船在海图上的位置量距'],['精度','同距离散布与 Sigma 共同决定'],['装填','原舰秒数除以 20，向上取整']],
      entries: [
        ['近、中、远怎么读', '预估中的公里数是两舰在本局海图上的距离。主炮基础命中率使用本舰散布、Sigma 与距离。光荣擅长远距集中射击；克里姆林和适用近距曲线的苏联重巡更适合压近。'],
        ['跨位和高机动', '目标舰速越高、转舵越快、转向半径越小，越有机会躲开本来会命中的炮弹或鱼雷。远距离给机动留出更多时间。盲投时只能估计航线基础准度。'],
        ['锁定与规避', '比较同一目标在远、近两处的预估。雷达锁定或精度支援会提高炮击准度，并将对方这次炮击的规避率减半。'],
        ['基础准度与实际命中', '最终命中率等于基础命中率乘以未被规避的概率。例如基础 80%、条件规避率 15%，最终命中率为 68%。命中后再结算弹种、装甲和伏牌。'],
        ['速射压制', '原舰装填 5 秒及以下的主炮，连续两个己方回合从同一舰位攻击同一舰位的同一目标时，本回合首炮火力加 1。目标换位或转火会打断追射。'],
        ['炮击与还击', '己方有视野且射程能覆盖目标所在位置时才可定向交火。在 A 点选好开火舰，可切换到可达的 B 点挑选目标。敌舰的还击有自己的射程、装填与规避判定。'],
        ['武器装填', '主炮、鱼雷、副炮、反潜武器和声呐脉冲按原舰装填时间换算，每 20 秒占 1 格，余数进一格。敌我任意一方结束回合，这些武器均推进一格，待命区的舰船也会继续装填。装填完成后可再次使用。'],
        ['读交火结果', '悬停已点亮敌舰可读到含规避的最终概率。主机按对局种子判定这一炮；战报会区分偏离、目标规避和命中后被减伤。争点自动交火也使用双方的实际机动。']
      ],
      example: '白档佛蒙特的原装主炮装填 40 秒，占 2 格。选择 AP 瞄准果敢，可以在预估中同时看到齐射经过过穿、散布和规避结算后的伤害。雷达锁定能抵消瞄准减伤。'
    },
    {
      title: '舰装与状态',
      lead: '点场上己舰展开行动栏，可查看武器装填进度、消耗品余量和各项指挥费用。牌桌上的状态图标可查看持续时间。',
      art: ['cards/repair.webp', '维修与损管', '维修恢复耐久；损管扑火并清除水雷和声呐标定。'],
      metrics: [['1 指挥','这次发动所花费用示例'],['剩余 1/2 次','当前次数 / 初始上限'],['冷却 2 回合','两个己方回合开始后归零']],
      entries: [
        ['读消耗品数字', '例如「1 指挥 · 剩余 1/2 次 · 冷却 2 个己方回合」表示还可使用一次。等到第二个己方回合开始，再支付 1 指挥即可发动。'],
        ['可反复使用的武器', '鱼雷、副炮、反潜武器和声呐标定都可在装填完成后再次使用，整局不限次数。行动栏显示指挥费用、装填时长，以及还要等几个行动回合。'],
        ['固定烟区 · 舰船轮换', '普通烟幕留在施放位置。即使发烟舰灭点或驶离，已被我方观察到的烟团仍在原位显示，直到倒计时结束。其他水面舰驶入后也能借烟。'],
        ['随舰烟幕 · 燃油与徐进', '威尼斯的燃油烟可随舰全速航行 40 秒。吸血鬼 II 的徐进烟可随舰半速航行 102 秒。敌舰在已知位置发烟后灭点，标为「末次观测」的烟团停在最后看见它的位置。烟中隐蔽会暂停驻点、目视侦察与旗舰掩护。'],
        ['烟中开火与穿烟探测', '主炮口径达到 380 mm 时，从烟中开火会向敌方亮牌 1 个行动回合；较小口径开火可继续借烟。监视雷达、水声搜索仍可点亮其范围内的水面舰。开火暴露到期或离开探测范围后，按剩余烟幕与其他视野来源重新判定。'],
        ['看舰照识别状态', '烟幕覆盖舰照，雷达扫描标出锁定目标，水听以同心水波标记目标，维修以绿色十字显示。状态栏与检视页列出效果名称。'],
        ['船体进水', '航线鱼雷对存活舰船造成至少 2 点实际伤害时会造成进水。若未抢修，受击舰在自己的下个回合结束时损失 1 点耐久。重复命中不会叠加进水层数。'],
        ['把握状态时机', '「主炮装填」期间无法主动炮击；「舰体起火」每个己方回合结束扣 1 耐久，可用舰体损管处理；「声呐标定」会让下一次鱼雷命中多造成 1 点伤害。'],
        ['开局准备', '舰装从开战起计时，留在牌库或手牌也会推进。得梅因的雷达开局可用；先驱、托尔、罗德岛的雷达需 270 秒，开战后经过 14 个行动回合方可发动。多数潜艇的潜艇监视需 330 秒。再次使用的冷却和开局准备分别显示。'],
        ['普通与快速损管', '普通损管可以反复使用，每次施放后进入冷却。快速损管冷却较短，每局次数按舰船配备计算。两者都可扑火、清除水雷与声呐标定。'],
        ['短烟与计时烟', '短烟和计时烟在施放位置形成固定烟区。发烟舰获得的短烟减伤可减免下一次主动炮击的 2 点伤害；接替舰驶入时获得烟区遮蔽。'],
        ['计时舰装', '在己方整备阶段开启后，舰装至少生效 1 个行动回合。下次己方整备时可关闭。继续开启则每回合消耗 20 秒存量，最后不足 20 秒也可作用一回合。'],
        ['维修与伤势', '火灾、进水和过穿可全额纳入恢复池，普通命中与核心伤害按本舰原版维修比例计入。每次还能回多少取决于可恢复伤势、本舰维修速率与持续时长。'],
        ['特化维修', '征服者可恢复普通伤害的 75% 和核心伤害的 10%，一次特化维修上限为最大耐久的 40%。不足 1 点的已修进度会保留。写明直接恢复的卡牌按牌面结算。']
      ],
      example: '看到冷却 2 回合时，即使仍有使用次数和足够指挥，下一次轮到你时冷却也只是降至 1。再下一次己方回合开始，冷却才归零。'
    },
    {
      title: '特殊舰装与 F 键',
      lead: '战斗指令可以是手动 F，也可以在充能满足后自动触发。允许换弹或连射的舰船用 F 切换主炮模式，右侧行动栏显示当前状态。',
      art: ['cards/salvo.webp', '射击控制', '搭载特殊装备的舰船会显示独立效果，精度与装填按舰船使用的模式处理。'],
      metrics: [['观测机','本次齐射的命中修正'],['战斗指令','按原舰的触发方式攒进度'],['替代射击','换取爆发与装填时间']],
      entries: [
        ['丰后 · 高精度侦察机', '使用消耗品校射本回合下一次主炮，压住散布与规避损失。远距能进一步发挥校射收益。选定目标时可同时看实际装甲判定。'],
        ['威斯康星 · 快速系统装填', '靠主动主炮命中攒进度。符合条件后发动 F，可加快主炮及正在冷却的舰装，便于安排同回合的后续行动。'],
        ['西伯利亚 · 校准主炮', '受到敌方主炮瞄射，或用本舰副炮命中后积攒进度。发动 F 后，下一轮主炮压住散布和规避造成的命中损失。'],
        ['自由 · 强化副炮', '主动主炮命中与承受敌方主炮瞄射都能积攒进度。F 强化副炮伤害与作用舰位，适合在有多个目标可选时使用。'],
        ['卡斯蒂利亚与拉菲 · 连射', 'F 可切换标准炮和连射。两艘舰的原版连射轮数不同。用连射开炮后要预留主炮装填空窗。'],
        ['单发替代弹药', '远笠、太宗和夏威夷等也可用 F 切换单发模式。改进炮弹会按舰改变伤害、穿深、装填或射程，选目标前可查看行动栏的射程提示。'],
        ['自动指令', '克莱贝尔 TE、七月二十日、皮耶特罗·卡尔维和射水鱼的指令会在满足触发条件时自动发动。充能条件与效果可在舰卡详览查看。']
      ],
      example: '面对高机动目标，丰后可以先开高精度侦察机再开炮。威斯康星则可在打出一炮后，用已经攒好的 F 缩短装填。'
    },
    {
      title: '鱼雷与规避',
      lead: '瞄准敌方舰位前，先看当前雷型能命中哪些舰种。鱼雷抵达时按该舰位上当时的舰种与潜深结算。',
      art: ['ability_art/ambush.webp', '鱼雷齐射', '选好预判舰位再发射，允许将空舰位当作目标。'],
      metrics: [['1 / 2 / 3 路','齐射可覆盖的舰位数'],['公里 / 节','距离和雷速决定预计航时'],['2 / 3 点','现役北上两种雷各集中一路的基础伤害']],
      entries: [
        ['管数与覆盖', '单向管数少于 6、为 6～11、至少 12，基础上限分别为 1、2、3 路。鱼雷装填助推可立即完成装填，并使下次齐射多覆盖 1 路，上限仍是 3。'],
        ['鱼雷射程与再装填', '按原舰雷距选择能覆盖的舰位。每次齐射后，发射管重新装填。例如 120 秒需经过 6 个行动回合，随后就能在己方行动时再次发射。普通鱼雷和重雷均可如此反复使用。'],
        ['先避雷，再看防雷', '鱼雷需与舰船航迹相交。基础准度在前 40% 射程为满值，之后降到极限射程的 65%。已识别目标还可以机动规避。鱼雷命中时，来向与舰身纵轴的锐角达到 45° 算舰中；更小的角度算舰艏艉。'],
        ['比较两种入射方向', '大和的舰中防雷为 55%。岛风集中一路的重雷，命中大和舰艏时基础伤害可为 3 点，同一枚雷由侧面打中时可降至 1 点。航行中的舰艇按实际交会方向判定，水听还可进一步抵消伤害。'],
        ['岳阳 · 深水鱼雷', '13.5 km 深水鱼雷可命中巡洋舰、战列舰与航母。若抵达时该位是驱逐舰或潜艇，鱼雷会从舰底穿过。可预判战列舰将换入的舰位。'],
        ['现役北上 · 战时换雷', '12 km、86 节的普通雷适合近线速攻。20 km、67 节的深水雷可瞄准更远舰位，只命中战列舰与航母。换雷需提前一个行动格，两种雷共用发射管装填。旧版北上的配置单独计算。'],
        ['岛风 · 港口选型', '岛风的研发鱼雷属于港口配装。教学借舰按牌面所列雷型发射；实战预判时读这组雷的射程、航速和抵达回合。'],
        ['航速与倒计时', '先切到目标战区选择航线，读取实际公里数和预计抵达时间。北上的普通雷快，深水雷能游得更远。每个目标方回合末推进，鱼雷沿途遇到可命中的舰船可提前结算。'],
        ['伤害与标定', '港口标伤按每 7,000 换算 1 点牌面耐久。两路、三路散布的每路系数分别为 0.75 和 0.45。侧面中雷时先乘防雷带的保留比例再取整，声呐标定和水听另计。详览中的 0% 有已知数值，「资料待核」表示缺少公开资料。'],
        ['在途鱼雷与水声搜索', '发射方能看到自己鱼雷的路线和倒计时。水声搜索以施放舰为中心，防守方只会看到进入探测范围的航线，可据此换位。'],
        ['盲雷命中回报', '鱼雷击中未发现的舰船时，交战记录旁会提示命中与实际伤害。多次同时命中时提示合计，记录中可逐条查看。即使伤害全部抵消，仍会收到 0 点的命中回报。该敌舰仍保持原有隐蔽状态。'],
        ['换位的代价', '分区对局中，每个己方回合可在本区换位一次。水面舰花指挥换位后取得主动规避，持续至下个己方回合开始。主动收益随本舰机动性提高；换位仍可能驶入别的雷线。']
      ],
      example: '现役北上预判敌方战列舰将进入远处的 3 号位，提前换上 20 km 深水雷。航程越长，抵达前需要的敌方回合越多。若抵达时该位换成巡洋舰，这一线会穿过。'
    },
    {
      title: '航空与防空',
      lead: '战备用来发动中队，暴露用来追踪它经过的防空。两项都属于具体中队，可在航空技能旁查看。',
      art: ['ability_art/airstrike.webp', '航空出击', '选择中队与目标后，指向目标可查看防空和拦截预估。'],
      metrics: [['战备 1/2','可用战备 / 上限示例'],['暴露 0～3/4','暴露累计到 4 时结算'],['每回合 1 队','每艘航母的中队选择']],
      entries: [
        ['分战区海图 · 先侦察再打击', '航母中队或战术航空中队先选敌方本阵或一个据点出击，起飞时一次扣除费用和战备或可用次数。本回合飞机在该区中心搜索，距目标小于等于其空中被发现距离时全队共享视野。这个距离按原舰空隐与统一隐蔽加成计算。'],
        ['同次出击 · 决定是否攻击', '可让友舰先利用视野开火，再由中队选区内合法目标实施一次打击；也可只侦察、结束回合返航。攻击阶段沿用这次出击的费用，照常结算防空与战斗机拦截。返航后若无人接续点亮，海图只留下最后一次点亮的白框。'],
        ['烟幕与潜艇', '飞机无法独自点亮烟区内或水下的舰船。队友在合适距离用雷达或水听点亮后，中队可打该区可见的水面舰，以及已直接探测的潜望镜深度目标。深潜敌艇仍免疫航空。'],
        ['舰体与中队', '航母既有舰体设备，也有中队专属装备。本回合先用某中队的机载技能会锁定该队；舰体设备独立。'],
        ['出击费用与战备', '常规中队出击花 2 指挥和 1 战备。上个己方回合没出击的机队，通常在回合开始时恢复 1 战备，上限 2。航空战舰的战术航空中队另有次数与整备规则。'],
        ['目标防空', '出击会把目标舰的防空值加到该中队的暴露。每跨过 4 点追加损失 1 战备；若已没有余量，航母中队的下一次补充会推迟。剩余暴露带到后续出击。'],
        ['战斗机是另一层', '空中掩护使下次航空伤害少 1 点。拦截航母中队时，还会消耗该中队额外 1 战备（有余量时），冷却增加 1 回合。规避机动可绕开拦截，目标防空仍累加暴露。'],
        ['选目标', '对水面舰、已探测的潜望镜敌艇或暴露的旗舰，能否出击以行动栏标出的合法目标为准。深潜敌艇免疫航空。航空鱼雷即时结算，无需等待舰载鱼雷的航行回合。']
      ],
      example: '埃塞克斯鱼雷机满战备 2/2，出击花 1，再因佛蒙特的防空 4 损失 1，剩 0/2 战备。佛蒙特仍受到 2 点伤害。若中队原先已有 1/4 暴露，结算后也会保留这 1 点。'
    },
    {
      title: '潜艇与探测',
      lead: '先看潜艇的深度，再看有无探测。水听接触只给方位，完整探测才会开放对应武器的攻击。',
      art: ['hulls/ship_4074157872.webp', 'U-2501', '下潜期间可用鱼雷和声呐，但不能炮击、还击、掩护或争点。'],
      metrics: [['水面','按一般舰船处理'],['潜望镜','被探测后可被炮击和航空攻击'],['深潜','被探测后可被符合条件的反潜攻击处理']],
      entries: [
        ['下潜与上浮', '可从水面选择潜望镜深度或紧急下潜；两种深度都持续到下个己方回合开始。深潜时向水面目标发雷或标定，需要水面友舰观测、已有标定或水听接触。'],
        ['潜望镜敌艇', '水声搜索或潜艇监视可探测它。探测后除了反潜，也能用主炮或航空打击；被命中仍在原深度。'],
        ['深潜敌艇', '原舰对舰距离达到 5 km 的水听，可搜寻本区正对的潜艇。目标处于深潜时，还要进入这部水听的深潜探测半径。潜艇监视可扫出本舰所在战区的水下敌艇。发现深潜艇后可用反潜或适用的水下鱼雷攻击。'],
        ['水听器与监视雷达', '水听器为鱼雷和声呐提供水面或潜望镜目标的方位。只有方位时舰炮仍不能开火。监视雷达可探测烟中的水面舰，水下敌艇要用水声搜索或潜艇监视探测。'],
        ['反潜与标定', '反潜攻击对可见水面敌潜艇或已探测水下敌艇造成 2 点伤害。声呐标定为下一次鱼雷命中增加 1 点，可由水声搜索或舰体损管清除。']
      ],
      example: '敌艇在本区 2 号位深潜。我方 2 号位舰船开启 6 km 水声搜索，还要等敌艇进入原舰深潜探测半径才能点亮它。点亮后可用反潜攻击。'
    },
    {
      title: '据点与胜负',
      lead: '点击小地图可查看据点、己方航迹与已侦察敌舰。牌桌上的比分与旗舰耐久分别结算。',
      art: ['maps/20_NE_two_brothers.webp', '海图', '地图和布局随对局抽取。所有据点同时开放，双方各行动一次后同步航行与接战。'],
      metrics: [['20:00','海图的整局模拟时间'],['−00:20','每次行动回合结束'],['+50','己方首次取得该点'],['1,000','默认分数胜利目标']],
      entries: [
        ['航线密令', '选目的地和一艘尚可调遣的舰，确认后结束回合。双方各行动一次才统一航行。注意区分已签发、途中和抵达；抵达以后才能以驻守舰身份参与争夺。'],
        ['航速与侦察', '航行时间由地图距离与原舰航速决定；引擎增压让航段前进距离提高 25%。己方可查目的地和预计航段。敌舰进入前出侦察舰的目视、雷达或水听范围后才显示位置；海面被发现距离越短，越容易隐蔽转点。'],
        ['海图与四舰位', '每个点和本阵各有双方四个位置。点海图或战区签可查看邻桌、比较射程。选择视角不会消耗指挥或推进时间。海图各舰艏的方向帮助判断侧面来雷；灭点白框只保留最后观测姿态。'],
        ['驻守与接战', '同点舰队每航段自动交火一次，各派争夺权重最高的合格舰领战，同权重时选耐久较高的舰。主炮就绪才可齐射。转点中不能主动炮击或还击。已驻守的舰船开火后仍能守点，但本航段不额外齐射。下潜或藏烟暂停争夺。增压可转点，不能驻守。'],
        ['点亮守舰再决定转点', '同点驻守会切断敌占点的跳分。放大海图先看哪些敌舰仍在实时视野，再比较己方航段与到点后的权重。敌舰只剩白框时，白框不能证明它还在守点。可让前出舰侦察，后方舰保留炮击机会。'],
        ['夺点进度', '每航段按幸存舰权重差推进，最多 2 格；中立点需 2 格，敌占点需 3 格。相持消除夺点进度，敌方驻守会切断原点主跳分。驱逐权重 2，战列和航母为 1，巡洋宽点 2／窄点 1，潜艇宽点 1／窄点 2。'],
        ['看跳分和收益', '每次结束回合扣除 20 秒，并按地图原跳分频率给已占点计分。未满一次的跳分时间会累积到下回合。己方首次拿下各点加 50 分，下个回合开始持续跳分。每击沉一艘敌舰，己方加 40，对方减 60。'],
        ['获胜与平局', '全歼敌舰牌、达到目标分或令敌方比分归零都可以提前结束。模拟时间为 00:00 时，先结算最后一次争点和跳分，然后按舰队比分判胜。同分判平。'],
        ['读终局战报', '先看胜负原因，再对照最终比分、损失舰数和所占据点。教学局首占后仍会继续；自由指挥阶段可用「换条建议」查看当前可选行动。']
      ],
      example: 'A 点每 5 秒跳 3 分。夺点时先拿 50 分，比分从 300 变成 350。下一次结束任一方的回合，A 点连续持有 20 秒就跳 12 分，比分变成 362。'
    }
  ];

  const compactManual = window.matchMedia('(max-width: 760px)');
  compactManual.addEventListener('change', () => {
    const stage = byId('manualSpread')?.parentElement;
    if (!stage) return;
    stop(stage);
    stage.parentElement.querySelector('[aria-current="page"]')?.scrollIntoView({block:'nearest',inline:'nearest'});
  });
  let manualPage = 0;

  function manualContents() {
    const chapter = chapters[manualPage];
    const [url, name, caption] = chapter.art;
    const visual = url.startsWith('hulls/') ? 'hull' : url.startsWith('maps/') ? 'chart' : 'scene';
    const figure = '<figure class="manual-plate ' + visual + '"><div class="manual-image"><img src="' + e(url) + '" alt=""></div>' +
      '<figcaption><strong>' + e(name) + '</strong><span>' + e(caption) + '</span></figcaption></figure>';
    const metrics = chapter.metrics.map(([value, label]) =>
      '<div class="manual-metric"><dt>' + e(value) + '</dt><dd>' + e(label) + '</dd></div>').join('');
    const entries = chapter.entries.map(([label, text]) =>
      '<div class="manual-entry"><dt>' + e(label) + '</dt><dd>' + DuelTerms.render(text) + '</dd></div>').join('');
    return '<section class="manual-left" aria-label="本章数值速查" data-book-scroll>' + figure +
      '<dl class="manual-metrics">' + metrics + '</dl>' +
      '<aside class="manual-example"><b>实战例子</b><p>' + DuelTerms.render(chapter.example) + '</p></aside></section>' +
      '<article class="manual-right" aria-labelledby="manualChapter" tabindex="0" data-book-scroll>' +
      '<header class="manual-heading"><h3 id="manualChapter">' + e(chapter.title) + '</h3><p>' + DuelTerms.render(chapter.lead) + '</p></header>' +
      '<dl class="manual-entries">' + entries + '</dl></article>';
  }

  function updateManual() {
    const spread = byId('manualSpread'), chapter = chapters[manualPage];
    const reading = spread.contains(document.activeElement);
    spread.innerHTML = manualContents();
    spread.scrollTop = 0;
    if (reading) spread.querySelector('.manual-right').focus({preventScroll:true});
    const status = byId('manualPage');
    status.textContent = (manualPage + 1) + ' / ' + chapters.length;
    status.setAttribute('aria-label', '第 ' + (manualPage + 1) + ' 章，共 ' + chapters.length + ' 章。' + chapter.title);
    const panel = byId('modal');
    panel.querySelectorAll('[data-manual-jump]').forEach((button, index) => {
      button.setAttribute('aria-current', index === manualPage ? 'page' : 'false');
      if (index === manualPage) button.scrollIntoView({block:'nearest',inline:'nearest'});
    });
    panel.querySelector('[data-manual-step="-1"]').disabled = manualPage === 0;
    panel.querySelector('[data-manual-step="1"]').disabled = manualPage === chapters.length - 1;
  }

  function openManual() {
    manualPage = 0;
    const index = chapters.map((chapter, i) =>
      '<button type="button" data-manual-jump="' + i + '"><span class="manual-index-number" aria-hidden="true">' +
      String(i + 1).padStart(2, '0') + '</span><span>' + e(chapter.title) + '</span></button>').join('');
    dialog('rules', '<header class="folio-top"><div><h2>舰历对决教程</h2></div></header>' +
      '<div class="manual-body"><nav class="manual-index" aria-label="教程目录">' + index + '</nav>' +
      '<div class="book-stage manual-stage"><div class="manual-spread" id="manualSpread"></div></div></div>' +
      '<footer class="manual-footer"><nav class="book-controls" aria-label="教程翻页">' +
      '<button class="secondary" data-manual-step="-1">‹ 上一章</button><b id="manualPage" aria-live="polite"></b>' +
      '<button class="secondary" data-manual-step="1">下一章 ›</button></nav>' +
      (!view ? '<button class="secondary" data-modal="history">对局记录</button>' : '') +
      (!view && state.mode!=='room'?'<button data-lesson-entry>进入教学局</button>':'') +
      '<button data-modal="close">返回</button></footer>', 'manual-dialog');
    updateManual();
  }

  function showChapter(next) {
    if (!Number.isInteger(next) || next === manualPage || next < 0 || next >= chapters.length) return false;
    const delta = Math.sign(next - manualPage), spread = byId('manualSpread');
    const change = () => { manualPage = next; updateManual(); };
    soundCue(delta > 0 ? 'page' : 'page_back');
    turn(spread.parentElement, delta, change);
    return true;
  }

  function stepManual(delta) { showChapter(manualPage + delta); }

  return {openManual, stepManual, showChapter, stop, turn, archivePrint, fadeCards};
})();
