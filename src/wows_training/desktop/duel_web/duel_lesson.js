'use strict';

const DuelLesson = (() => {
  const bar = document.getElementById('lessonBar');
  const primary = document.getElementById('lessonPrimary');
  const restart = document.getElementById('lessonRestart');
  const start = document.getElementById('lessonStart');
  const nextTip = document.getElementById('lessonNextTip');
  const own = uid => '#allyRow [data-uid="'+CSS.escape(uid)+'"]';
  const foe = uid => '#enemyRow [data-uid="'+CSS.escape(uid)+'"]';
  const hand = uid => '#hand [data-uid="'+CSS.escape(uid)+'"]';
  const command = key => '#rightRail [data-cmd="'+CSS.escape(key)+'"]';
  const gear = key => '#rightRail [data-ability="'+CSS.escape(key)+'"]';
  const chartReading = step => step==='contacts'||step==='map_control';
  let anchors = [];
  let adviceContext = '', adviceIndex = 0;

  function startLesson() {
    if(view && !view.lesson)return;
    const message={type:'lessonStart'};
    if(view?.lesson)message.lesson_id=view.lesson.id;
    safeSend(message);
  }
  function read(lesson) {
    safeSend({type:'lessonRead',lesson_id:lesson.id,step:lesson.step});
  }
  start.addEventListener('click',startLesson);
  restart.addEventListener('click',startLesson);
  nextTip.addEventListener('click',()=>{
    if(view?.lesson?.step==='battle'){adviceIndex++;render(view.lesson);}
  });
  primary.addEventListener('click',()=>{
    const lesson=view?.lesson;
    if(!lesson)return;
    if(view.phase==='finished'){showResult();return;}
    if(chartReading(lesson.step)){showChart();return;}
    if(lesson.step==='belt'){showDetails(cardByUid(lesson.cruiser),primary);return;}
    const sector=anchors.find(node=>node.dataset.viewSector);
    if(sector){DuelSectors.choose(sector.dataset.viewSector);return;}
    if(lesson.reading){read(lesson);return;}
    const target=anchors.find(node=>node.tabIndex>=0&&!node.disabled)||anchors[0];
    if(target){
      target.scrollIntoView({block:'nearest',inline:'nearest'});
      if(lesson.step==='battle')target.classList.add('lesson-focus');
      target.focus({preventScroll:true});
    }
  });
  document.addEventListener('click',ev=>{
    const picker=ev.target.closest?.('[data-lesson-entry]');
    if(picker){ev.stopPropagation();startLesson();return;}
    if(!view?.lesson||modal||!ev.target.closest?.('#battle'))return;
    if(view.lesson.step==='battle'||view.phase==='reaction'||view.phase==='finished')return;
    if(anchors.some(node=>node.contains(ev.target))){
      if(chartReading(view.lesson.step)&&ev.target.closest('#chartHud'))return;
      if(view.lesson.step==='belt'){
        ev.stopPropagation();showDetails(cardByUid(view.lesson.cruiser),ev.target);return;
      }
      if(view.lesson.reading){ev.stopPropagation();read(view.lesson);}
      return;
    }
    if(ev.target.closest('[data-uid],[data-ability],[data-cmd],[data-slot]') &&
       !ev.target.closest('[data-cmd="cancel"],[data-shell-pick],[data-gear-note],[data-cmd="inspect"]')){
      ev.preventDefault();ev.stopPropagation();
    }
  },true);

  function describe(lesson) {
    const cruiser=cardByUid(lesson.cruiser),target=cardByUid(lesson.target);
    const next='读懂了，继续', locate='定位到操作';
    switch(lesson.step){
      case 'command': return ['指挥 · 入港与出航','左侧是当前可用的指挥，右侧是本回合补给上限。得梅因入待命区花 0 点，出航时再付卡角的 '+cruiser.cost+' 点指挥。',next,'#playerHUD .flag-command'];
      case 'deploy':
      case 'scout': {
        const first=lesson.step==='deploy', ship=cardByUid(first?lesson.cruiser:lesson.scout);
        const picked=selected===ship.uid;
        return [first?'部署第一艘战舰':'部署争点舰 · 岛风',
          (picked?'点击右侧部署按钮或高亮空位，让'+ship.name+'免费入港。':'点选手牌中的'+ship.name+'，把它免费部署到待命区。')+' 港内舰对敌方保持隐蔽，可以使用消耗品。',
          locate,picked?'#rightRail [data-cmd="play"],#allyRow .slot.deployable':hand(ship.uid)];
      }
      case 'firepower': return ['火力 · 读左下角',cruiser.name+'当前火力为 '+cruiser.attack+'，由原舰主炮 DPM 换算。这艘舰的基础齐射值是 '+cruiser.combat_profile.salvo_power+' 点，再按弹种、护甲与减伤结算。',next,own(cruiser.uid)+' .attack'];
      case 'health': return ['耐久 · 读右下角',cruiser.name+'当前还有 '+cruiser.hp+' 点耐久。受到伤害会扣减这项数值，降至零即沉没。',next,own(cruiser.uid)+' .hp'];
      case 'belt': return ['检视舰体 · 防雷带','点开得梅因的档案，查看「舰中防雷」。它决定侧面中雷时能抵消多少雷伤。舰艏、舰艉中雷另算，水听防护也会单独结算。','检视得梅因',own(cruiser.uid)];
      case 'end': return ['留出储备','得梅因已在待命区就位。直接结束本回合，留至少 1 点指挥用于积累储备。',locate,command('endPlain')];
      case 'reserve': return ['储备 · 回合外响应','回合结束时留下的指挥已转成 '+my().reserve+' 点储备，供伏牌响应。继续后，陪练会派舰前往前线演练区。','观察敌方行动','#playerHUD .flag-reserve'];
      case 'sortie':
      case 'return':
      case 'dispatch': {
        const returning=lesson.step==='return',first=lesson.step==='sortie';
        const ship=first?cruiser:cardByUid(lesson.scout);
        const point=returning?'home':first?lesson.firing_point:dispatchPoint;
        const name=point?DuelSectors.name(point):'侧翼据点';
        const costs=view.conquest.dispatch_cost?.[ship.uid]||{};
        const cost=costs[point]??ship.cost;
        const title=returning?'从前线返港':first?'由待命区出航':'派岛风争点';
        if(intent!=='contest')return [title,returning?'岛风已投雷。用海图调遣把它派回待命区，途中仍可能接敌，抵达后继续装填。':'打开海图调遣，派'+ship.name+'前往'+name+'。出航时支付这艘舰的指挥费用。',locate,command('contest')+',#chartHud'];
        if(!dispatchPoint)return [title,returning?'选择「待命区」。返港费用随本舰航速和增压状态变化。':first?'选择 '+name+'，本次派得梅因出航花 '+cost+' 点指挥。':'选择一处侧翼据点，比较航段与争点收益。',locate,point?'#rightRail [data-dispatch-point="'+CSS.escape(point)+'"]':'#rightRail [data-dispatch-point]'];
        return [title+' · '+name,'核对航段和费用，点击'+ship.name+'签发调令，支付 '+cost+' 点指挥并结束回合。',locate,'#rightRail [data-contest-ship]'];
      }
      case 'approach':
      case 'homebound': {
        const returning=lesson.step==='homebound', ship=returning?cardByUid(lesson.scout):cruiser;
        const route=view.conquest.routes[seat].find(r=>r.uid===ship.uid);
        return [returning?'驶回待命区':'抵近 '+lesson.firing_point+' 点',ship.name+'还需 '+(route?.eta??1)+' 个航段。结束回合推进航行；'+(returning?'抵达后才进入待命区保护。':'抵达后用雷达搜索烟中的陪练舰。'),locate,command('endPlain')];
      }
      case 'radar': return ['发动消耗品 · 监视雷达',selected===cruiser.uid?
        '先看「照射舰位」。烟团只标记已观测的烟区，敌舰可能已经驶离。点「监视雷达」扫描本区四个敌方舰位，找到基林。':'右上角「未定位敌舰」显示尚未确认位置的敌舰。点选得梅因，用 10 km 雷达搜索当前战区。',
        locate,selected===cruiser.uid?'#rightRail [data-ability="radar"]':own(cruiser.uid)];
      case 'shoot': {
        if(selected!==cruiser.uid)return ['向基林开火','雷达已点亮基林。点选得梅因，比较两种炮弹打在同一舰位的效果。',locate,own(cruiser.uid)];
        const rounds=view.attack_previews?.[cruiser.uid]?.[target.uid]?.shells;
        const damage=Number.isFinite(rounds?.AP?.damage)&&Number.isFinite(rounds?.HE?.damage)?
          '本次预估直伤为 AP '+rounds.AP.damage+' 点、HE '+rounds.HE.damage+' 点。':'';
        return ['选弹练习 · 向基林开火','依次选 AP、HE，每次悬停基林，比较「命中后跳弹」与点火提示。'+damage+'选好后点击基林开火。',locate,foe(target.uid)];
      }
      case 'contacts': return ['雷达点亮后，谁能开火','打开海图辨认红色基林与绿色友舰。看舰艏朝哪一边；白框只记住最后观测的位置和朝向。友舰共享点亮，开火仍需自己的射程和装填。','打开海图','#chartHud'];
      case 'map_control': return ['首占 '+lesson.point+' 点 · 读海图','打开海图，核对首占加分、占领进度和跳分间隔，再比较留下守点与派另一艘舰转点的收益。','打开海图','#chartHud'];
      case 'sail': {
        const route=view.conquest.routes[seat].find(row=>row.uid===lesson.scout);
        return ['推进至 '+lesson.point+' 点',route?.arrived?'岛风已抵达，直接结束回合以推进占领。':
          '岛风前往 '+lesson.point+' 点，还需 '+(route?.eta??1)+' 个航段。点击左侧海图可查航迹，直接结束回合让它继续前进。',
          locate,'#rightRail [data-cmd="endPlain"]'];
      }
      case 'torpedo': {
        const scout=cardByUid(lesson.scout);
        if(selected!==scout.uid)return ['首占 '+lesson.point+' 点 · 预判鱼雷','我方首次占领该点，获得 50 分。点选岛风，打开鱼雷发射管。',locate,own(scout.uid)];
        const weapon=scout.abilities.find(a=>a.key==='torpedo');
        if(intent!=='ability:torpedo')return ['选择鱼雷发射管','岛风当前雷型射程 '+weapon.range_km+' km、航速 '+weapon.speed_knots+' 节。点右侧鱼雷，对现有目标或预计会有敌舰驶入的空位发射。',locate,gear('torpedo')];
        const count=DuelTorpedoes.count(),lanes='#enemyRow [data-torpedo-lane]:not(:disabled)';
        return ['选择鱼雷航线',count?'已选 '+count+' 路，每路 '+weapon.damage_by_width[count-1]+' 点基础伤害。比较航线准度、可见目标的规避与侧面防雷，再点「发射鱼雷」。':
          '用战区签查看可达舰位。盲投只能预估航线基础准度；已点亮的敌舰可进一步估算规避和受击部位。',locate,count?command('fireTorpedoes')+','+lanes:lanes];
      }
      case 'maneuver': {
        const scout=cardByUid(lesson.scout);
        if(selected!==scout.uid)return ['岛风换位 · 主动规避','点击刚驻守的岛风。同区换位会改变相对位置，也能为本舰争取规避炮弹和鱼雷的机会。',locate,own(scout.uid)];
        if(intent!=='reposition')return ['准备机动','点击「编队换位」。这次换位花 1 指挥，主动规避持续到下个己方回合开始。',locate,command('reposition')];
        return ['选择新舰位','点击任一高亮的己方舰位。换位后对方仍可能命中；舰速、转舵时间、转向半径和交战距离都会影响规避率。',locate,'#allyRow [data-reposition-lane]:not(:disabled)'];
      }
      case 'reload': {
        const wave=torpedoWaves().find(w=>w.owner===seat);
        const weapon=cardByUid(lesson.scout).abilities.find(a=>a.key==='torpedo');
        const lanes=wave?.lanes.map(n=>n+1).join('、');
        return ['鱼雷航迹与再装填',(wave?'已瞄准敌方 '+lanes+' 号位，敌方再结束 '+wave.eta+' 个回合后结算。':'鱼雷已发射。')+
          '发射管另计装填，还需 '+weapon.cooldown+' 个行动回合。双方每次结束行动都会推进装填。',next,'#torpedoTrack'];
      }
      case 'set_trap': {
        const trap=cardByUid(lesson.trap);
        return ['把反应牌留到敌方回合',selected===trap.uid?'点「盖下伏牌」，免费将「'+trap.name+'」放入反应位。':'点选手中的「'+trap.name+'」。它会在友舰受到主动炮击时提供减伤机会。',locate,selected===trap.uid?command('set'):hand(trap.uid)];
      }
      case 'hold': return ['为伏牌留下储备','右侧反应位已有「'+my().trap.name+'」。现在还有 '+my().energy+' 指挥，直接结束回合可留下 1 储备，等待敌舰宣告炮击。',locate,command('endPlain')];
      case 'react': return reaction();
      case 'harbor_ready': {
        const ship=cardByUid(lesson.scout), tubes=ship.abilities.find(a=>a.key==='torpedo');
        return ['岛风已返港 · 核对整备','还是刚才这张岛风，当前耐久 '+ship.hp+' / '+ship.max_hp+'，鱼雷'+(tubes.cooldown?'还需 '+tubes.cooldown+' 个行动回合装填':'已装填完毕')+'。在港可使用消耗品，再次出航要重新支付舰牌指挥值。接下来由你自由指挥至结算。',next,own(ship.uid)];
      }
      case 'complete': {
        const result=view.winner==='draw'?'平局':view.winner===seat?'我方获胜':'对手获胜';
        return ['新手教学完成 · '+result,view.victory_reason+'。我方 '+view.conquest.score[seat]+' 分，对手 '+view.conquest.score[1-seat]+' 分。可在结算中回看本局。','查看结算',command('finish')];
      }
    }
  }

  function reaction(){
    const threatened=cardByUid(view.pending?.target)?.name||(view.pending?.target==='flagship'?'我方旗舰':'我方舰船');
    const trap=my().trap, canReact=$active().some(a=>a.type==='react');
    if(intent==='react')return ['选择承伤舰','点选高亮友舰，替'+threatened+'承受部分伤害。也可放行这次攻击，保留伏牌。','定位到操作','#allyRow .targetable,'+command('pass')];
    const choice=canReact?(trap.key==='smoke'?'翻开「'+trap.name+'」花 1 储备，这次少受 2 点伤害。':'「'+trap.name+'」可响应。'+trap.text)+'也可点「放行攻击」，保留伏牌。':'点「放行攻击」继续结算。';
    return ['响应来袭炮击',threatened+'受到主动炮击。'+choice,'定位到操作',canReact?command('react')+','+command('pass'):command('pass')];
  }

  function chartAdvice(){
    const q=view.conquest, difference=q.score[seat]-q.score[1-seat];
    const disputed=q.points.find(p=>p.disputed);
    const held=q.points.find(p=>p.owner===seat);
    const needed=Math.max(0,q.target-q.score[seat]);
    if(q.remaining_seconds<=120){
      const position=difference>0?'我方领先 '+difference+' 分，保住能跳分的据点。':difference<0?'我方落后 '+(-difference)+' 分，压住敌占点可切断跳分；击沉敌舰能同时改变双方比分。':'当前同分，争取一次跳分或击沉。';
      return ['最后 '+formatClock(q.remaining_seconds)+' · 争取比分优势',position+'时间归零后按最终比分判定，同分平局。'];
    }
    if(disputed)return ['争夺中的 '+disputed.name+' 点','双方在点内按存活舰船的争夺权重推进。可派未开火的舰增援，或攻击守舰。敌方驻守会切断原点主的跳分。'];
    if(held)return ['守住 '+held.name+' 点，还是转点',held.name+' 点每 '+held.interval_seconds+' 秒加 '+held.points_per_tick+' 分，我方距目标还差 '+needed+' 分。留舰可防止敌军轻取该点，也可派另一艘未开火舰去争新点。'];
    return ['争夺下一个据点','我方距目标还差 '+needed+' 分。看海图比较航段和争夺权重，先占中立点要推进 2 格，从敌方手中夺点要推进 3 格。'];
  }

  function firingAdvice(attacks){
    const action=attacks.find(a=>a.target!=='flagship')||attacks[0];
    const ship=cardByUid(action.card);
    if(action.target==='flagship')return [ship.name+'可以打旗舰','打掉旗舰会使对手此后两个己方回合各少补 2 指挥。取胜仍看全歼、积分和海图时间。',selected===ship.uid?'#opponentHUD':own(ship.uid)];
    const target=cardByUid(action.target), preview=view.attack_previews[ship.uid][target.uid];
    const shells=Object.entries(preview.shells);
    const summary=shells.map(([name,p])=>name+' '+p.damage+' 点'+(p.can_ignite?'，可起火':'')).join('；');
    const loaded=loadedShell(ship,usableShells(ship,attacks));
    const p=preview.shells[loaded]||preview;
    const plate=[armorNote(p),shellEffects[p.effect]].filter(Boolean).join('，');
    const odds=Number.isFinite(p.hit_chance)?'对该舰最终命中 '+Math.round(p.hit_chance*100)+'%。':'';
    return ['比较炮击 · '+ship.name+' → '+target.name,odds+(summary?'命中伤害 '+summary+'。':'命中时造成 '+p.damage+' 点。')+
      (plate?plate+'。':'')+'对方预计还击 '+p.retaliation+' 点。'+(p.possible_response?'对手有伏牌，实伤可能变化。':'开火会放弃本回合调遣该舰的机会。'),
      selected===ship.uid?foe(target.uid):own(ship.uid)];
  }

  function torpedoAdvice(weapon){
    const targetRule=weapon.excluded_target_classes?.length?DuelTorpedoes.targetClasses(weapon)+'。':'空位也可瞄准，抵达时看该位的舰船和潜深。';
    return (weapon.ammo_name||'鱼雷')+(Number.isFinite(weapon.range_km)?'射程 '+weapon.range_km+' km。':'。')+
      '集中一路的基础伤害为 '+weapon.damage_by_width[0]+' 点，舰中防雷和水听可能减伤。'+(view.sector_battle?
        '先看瞄准线上标出的距离与预计航时；目标在航行期间也能转点，途中舰船可能提前截雷。':
        '预计经过 '+weapon.arrival_turns+' 个目标方回合末抵达。')+targetRule;
  }

  // Advice is computed solely from the current seat's visible cards and legal moves.
  function battleAdvice(){
    if(view.phase==='reaction'&&view.actor===seat)return [reaction()];
    if(view.actor!==seat)return [['观察陪练行动','交战记录会显示已经公开的攻击、伤害与占点。轮到你响应或行动时，右侧会出现可用按钮。','查看位置','#logButton']];
    const legal=$active(), player=my(), picked=cardByUid(selected);
    const moves=selected?legal.filter(a=>a.card===selected):legal;
    const notes=[];
    const add=(title,body,selector)=>notes.push([title,body,'查看位置',selector]);
    const onGear=(ship,key)=>selected===ship.uid&&!intent&&document.querySelector(gear(key))?gear(key):own(ship.uid);
    const isUsable=(ship,key)=>legal.some(a=>a.card===ship.uid&&a.ability===key);
    const q=view.conquest;

    if(intent==='contest'){
      const site=q.points.find(p=>p.name===dispatchPoint);
      add('调遣前核对航程',dispatchPoint==='home'?'选择返港的舰船，核对返港费用和航段。抵达待命区后保留耐久、舰装和装填进度。':site?'前往 '+site.name+' 点的舰船已列在右侧。比较指挥费用、航段和争夺权重，选舰即提交并结束回合。':
        '选择点位或待命区可比较航程和费用。出港支付舰卡费用。据点间转点和返港均按原舰航速计费，启用增压再减 1 点，最低免费。',dispatchPoint?'[data-contest-ship]':'[data-dispatch-point]');
    }else if(intent==='ability:torpedo'){
      add('鱼雷瞄准舰位',torpedoAdvice(picked.abilities.find(a=>a.key==='torpedo')),'#enemyRow [data-torpedo-lane]:not(:disabled)');
    }else if(intent==='reposition'){
      add('移入空位或交换','每个己方回合可换位一次。换位能躲避已探明的鱼雷，也会改变射角。交换舰船时，驶入来雷舰位的那一艘仍有危险。','#allyRow [data-reposition-lane]');
    }else if(intent==='end'||intent==='prepare'){
      add(intent==='end'?'选一艘舰掩护旗舰':'选一艘舰静默戒备',intent==='end'?'点选高亮友舰即可结束回合。对手要等掩护解除，或先解决掩护舰，才能直接炮击旗舰。':'合格的高隐蔽水面舰可准备先制。第一轮交火若率先击沉对手，就能免受还击。', '#allyRow .targetable');
    }else if(intent.startsWith('ability:')&&picked){
      const ability=picked.abilities.find(a=>a.key===intent.slice(8));
      if(ability)add(ability.name+' · 选目标',ability.text,'#battle .targetable,'+command('ability'));
    }

    if(picked&&player.hand.some(c=>c.uid===picked.uid)){
      const price=picked.kind==='ship'?'免费编入待命区，出航时支付 '+picked.cost+' 指挥。':picked.kind==='reaction'?'免费盖入反应位。翻开要 1 储备，结束回合时至少留 1 指挥。':
        '花 '+picked.cost+' 指挥，余下 '+Math.max(0,player.energy-picked.cost)+' 点。';
      const control=moves.some(a=>a.type==='set')?command('set'):moves.some(a=>a.type==='play'&&!a.target)?command('play'):'#battle .targetable';
      if(moves.length)add(picked.name+' · '+names[picked.kind],price+(picked.kind==='ship'?'舰船在港期间可使用就绪的消耗品。':picked.text),control);
    }

    const damage=player.board.find(s=>s.statuses.some(x=>x.key==='achievement_fire'||x.key==='flooding'));
    if(damage){
      const statuses=damage.statuses.filter(s=>s.key==='achievement_fire'||s.key==='flooding');
      const dcp=damage.abilities.find(a=>a.key==='hull_dcp');
      add(damage.name+' · '+statuses.map(s=>s.name).join('、'),'当前耐久 '+damage.hp+'/'+damage.max_hp+'。本回合末每项状态分别扣 1 点。'+(isUsable(damage,'hull_dcp')?'可花 '+dcp.cost+' 指挥发动「'+dcp.name+'」，一次清除火灾和进水。':'此时本舰无法发动损管，先评估它能否撑过回合末。'),onGear(damage,'hull_dcp'));
    }
    const wave=torpedoWaves().filter(w=>w.target_seat===seat&&w.revealed&&Array.isArray(w.lanes)).sort((a,b)=>a.eta-b.eta)[0];
    if(wave){
      const exposed=player.board.find(c=>wave.lanes.includes(c.lane)&&!wave.excluded_target_classes?.includes(c.ship_class)&&legal.some(a=>a.type==='reposition'&&a.card===c.uid&&!wave.lanes.includes(a.lane)));
      add('我方 '+wave.lanes.map(n=>n+1).join('、')+' 号位发现来雷','还剩 '+wave.eta+' 个己方回合末就会命中。'+(exposed?'可将'+exposed.name+'换出该航线；优先移入空位，免得友舰替它吃雷。':'结算时看舰位里的舰船，空位会使该路鱼雷落空。'),exposed?own(exposed.uid):'#torpedoTrack');
    }
    const repairs=moves.find(a=>['repair_party','specialized_repair','pooled_repair'].includes(a.ability));
    if(repairs){
      const ship=cardByUid(repairs.card), hp=ship.recovery?.next_full_use;
      if(hp!==0||ship.uid===selected){
        const estimate=hp===0?'可修伤势暂时不足 1 整点。现在使用只会积累修复进度，也可保留这次维修。':
          Number.isInteger(hp)?'此时一次维修预计能回 '+hp+' 点。先比较它可能遭到的还击，再决定本回合修不修。':'可用维修恢复部分耐久。持续伤害另由损管清除。';
        add(ship.name+' · 维修时机','当前 '+ship.hp+'/'+ship.max_hp+' 耐久。'+estimate,onGear(ship,repairs.ability));
      }
    }
    const sub=player.board.find(c=>c.ship_class==='SS'&&(!selected||c.uid===selected));
    if(sub)add(sub.name+' · 深度与视野',sub.depth==='surface'?'水面可参与争点。潜望镜深度被探测后仍可能受炮击；深潜可避开舰炮和航空，但无法驻守。':
      '下潜期间暂停争点和炮击。用水听方位或友舰观测引导鱼雷，查看右侧舰装可用目标。',own(sub.uid));
    const patrol=q.air_patrols?.find(p=>p.side===seat&&(!selected||p.carrier===selected));
    if(patrol){
      const area=patrol.sector==='home'?'敌方本阵':patrol.sector+' 点';
      const strike=legal.find(a=>a.card===patrol.carrier&&a.ability===patrol.ability&&a.target);
      const decision=strike?'可选择当地亮起的目标完成这次打击，选目标无需再次消耗指挥或战备。':
        patrol.strike_available?'当前没有合法攻击目标。可让友舰利用已经取得的视野，也可直接结束回合。':'本次打击已完成。友舰仍可利用航空视野开火，回合末飞机撤离。';
      add('中队在'+area+'上空侦察',decision+'烟幕和深潜仍能隐蔽目标。',strike?onGear(cardByUid(strike.card),strike.ability):'#chartHud');
    }
    const flight=moves.find(a=>a.type==='ability'&&(!patrol||a.card!==patrol.carrier)&&cardByUid(a.card)?.abilities.some(b=>b.key===a.ability&&(b.effect==='squadron'||b.key==='flight')));
    if(flight){
      const ship=cardByUid(flight.card), launch=ship.abilities.find(a=>a.key===flight.ability);
      const order=flight.sector?'先选择战区，飞机本回合会共享当地侦察视野，再选目标实施一次打击。':'可比较目标防空，再选目标出击。';
      add(ship.name+' · 选择出击中队',launch.name+'当前'+(launch.key==='flight'?'次数 ':'战备 ')+launch.charges+'/'+launch.max_charges+'，暴露 '+launch.aa_exposure+'/'+launch.aa_limit+'。'+order,onGear(ship,launch.key));
    }
    const support=player.hand.find(c=>c.kind==='achievement'&&legal.some(a=>a.type==='play'&&a.card===c.uid));
    if(support&&support.uid!==selected)add('可发动成就牌 · '+support.name,'花 '+support.cost+' 指挥。'+support.text,hand(support.uid));
    const attacks=moves.filter(a=>a.type==='attack');
    if(attacks.length)add(...firingAdvice(attacks));
    const launcher=moves.find(a=>a.ability==='torpedo');
    if(launcher&&intent!=='ability:torpedo'){
      const ship=cardByUid(launcher.card), torpedo=ship.abilities.find(a=>a.key==='torpedo');
      add(ship.name+' · 预判雷击',torpedoAdvice(torpedo),onGear(ship,'torpedo'));
    }
    const switchOrder=moves.find(a=>a.ability==='torpedo_switch');
    if(switchOrder){
      const ship=cardByUid(switchOrder.card),weapon=ship.abilities.find(a=>a.key==='torpedo');
      const next=weapon.ammo_options.find(a=>a.index!==weapon.ammo_index);
      add(ship.name+' · 是否换装'+next.name,'现装'+weapon.ammo_name+'。换上'+next.name+'后射程 '+next.range_km+' km、航速 '+next.speed_knots+' 节。'+
        DuelTorpedoes.targetClasses(next)+'。提前 '+weapon.battery.switch_turns+' 个行动格换弹，发射管继续原有装填。',selected===ship.uid?'#rightRail [data-torpedo-switch]':own(ship.uid));
    }
    const deployment=moves.find(a=>a.type==='play'&&player.hand.find(c=>c.uid===a.card)?.kind==='ship');
    if(deployment&&!selected){
      const ship=cardByUid(deployment.card), available=boardLimit()-player.board.length;
      add('增援 · '+ship.name,'舰队还可增加 '+available+' 艘在场舰。入待命区免费，出航时支付 '+ship.cost+' 指挥。',hand(ship.uid));
    }
    const set=moves.find(a=>a.type==='set');
    if(set&&!selected&&!player.trap){
      const trap=cardByUid(set.card);
      add('盖伏牌 · '+trap.name,'盖放免费。'+trap.text+'结束时留至少 1 指挥，才能取得翻牌所需的储备。',hand(trap.uid));
    }
    const sensor=moves.find(a=>['radar','hydro','hydrophone','sub_surveillance'].includes(a.ability));
    if(sensor&&enemy().board.some(c=>c.hidden)){
      const ship=cardByUid(sensor.card), skill=ship.abilities.find(a=>a.key===sensor.ability);
      add('搜索未定位敌舰',ship.name+'可用「'+skill.name+'」。'+skill.text,onGear(ship,skill.key));
    }
    const lastSeen=q.contacts?.find(c=>c.side!==seat&&c.status==='last_seen');
    if(lastSeen){
      const ago=q.total_seconds-q.remaining_seconds-lastSeen.last_seen_elapsed_s;
      add('白框是最后一次点亮的位置',lastSeen.label+'在 '+Math.max(0,ago)+' 模拟秒前于白框位置出现。它可能已经转点。派舰前出侦察或用覆盖到该区域的探测装备重新点亮，友舰即可共享实时视野。','#chartHud');
    }
    const sheltered=player.board.find(c=>c.smoke_cover&&(!selected||c.uid===selected));
    if(sheltered){
      const cover=sheltered.smoke_cover;
      const movement=cover.kind==='smoke'?'烟区留在原处，驶出会失去掩护，另一艘水面舰可进区借烟。':
        cover.kind==='creeping_smoke'?'烟幕跟随本舰，转点航速减半，需比平时更早下令。':'烟幕随本舰全速转点。';
      add(sheltered.name+' · 烟幕剩余 '+cover.remaining_s+' 秒',movement+(cover.screened?'本舰正在烟中隐蔽，暂停驻点和目视侦察。':'当前遮蔽被压制，先看敌舰射界再决定继续航行。'),own(sheltered.uid));
    }
    if(picked&&player.board.includes(picked)){
      const route=q.routes[seat].find(r=>r.uid===picked.uid);
      if(route&&!route.arrived)add(picked.name+'正在航行','目的地 '+route.point+' 点，还需 '+route.eta+' 个航段。途中无法主动炮击或还击，可先指挥其他舰船。','#chartHud');
    }
    add(...chartAdvice(),'#chartHud');
    const end=legal.filter(a=>a.type==='end');
    if(end.length){
      const choices=[end.some(a=>a.contest)&&'派舰争点',end.some(a=>a.guard)&&'掩护旗舰',end.some(a=>a.prepare)&&'静默戒备'].filter(Boolean);
      const reserve=player.trap?'反应位已盖「'+player.trap.name+'」。结束时'+(player.energy?'留下的指挥会转为 1 储备。':'没有指挥，无法取得储备。'):
        '若要回应对手炮击，需提前盖下合适伏牌，并在结束时留 1 指挥。';
      add('回合末 · 余下 '+player.energy+' 指挥',reserve+(choices.length?'可'+choices.join('、')+'，也可直接结束。':'可以直接结束。'),selected||intent?command('cancel'):command('endPlain'));
    }
    return notes;
  }

  function render(lesson){
    start.disabled=!bridge||Boolean(view)||state.mode==='room';
    start.hidden=Boolean(view);
    const previouslyOpen=!bar.hidden;
    bar.hidden=!lesson;
    world.classList.toggle('lesson-active',Boolean(lesson));
    anchors.forEach(node=>node.classList.remove('lesson-focus'));
    anchors=[];
    if(lesson){
      const free=lesson.step==='battle';
      const context=JSON.stringify([lesson.id,lesson.step,view.revision,selected,intent,dispatchPoint]);
      if(context!==adviceContext){adviceContext=context;adviceIndex=0;}
      const notes=free?battleAdvice():[describe(lesson)];
      const index=adviceIndex%notes.length;
      const [title,body,button,selector]=notes[index];
      const copy=(id,text)=>{const el=byId(id);if(el.textContent!==text)el.textContent=text;};
      copy('lessonTitle',title);
      const instructions=byId('lessonText');
      if(instructions.textContent!==body)instructions.innerHTML=DuelTerms.render(body,'',false);
      copy('lessonIndex',free?'自由指挥':lesson.number+' / '+lesson.total);
      byId('lessonSituation').hidden=!free;
      if(free){
        const q=view.conquest;
        copy('lessonSituation','我方 '+q.score[seat]+' ∶ '+q.score[1-seat]+' 对手　·　剩余 '+formatClock(q.remaining_seconds));
      }
      nextTip.hidden=notes.length<2;
      if(!nextTip.hidden)copy('lessonNextTip','换条建议 '+(index+1)+'/'+notes.length);
      copy('lessonPrimary',button);
      anchors=[...document.querySelectorAll(selector)];
      if(!anchors.length&&DuelSectors.enabled()){
        const ship=allCards().find(c=>selector.includes(own(c.uid))||selector.includes(foe(c.uid)));
        const destination=ship?.sector||(intent==='ability:torpedo'&&$active().find(a=>a.card===selected&&a.ability==='torpedo')?.sector);
        const control=destination&&byId('sectorBar').querySelector('[data-view-sector="'+CSS.escape(destination)+'"]');
        if(control){anchors=[control];copy('lessonPrimary','切换到'+DuelSectors.name(destination));}
      }
      primary.disabled=!lesson.reading&&view.phase!=='finished'&&!anchors.length;
      if(!free)anchors.forEach(node=>node.classList.add('lesson-focus'));
      if(['radar','torpedo'].includes(lesson.step)&&anchors[0]?.matches('[data-ability]'))anchors[0].scrollIntoView({block:'nearest'});
    }
    if(previouslyOpen!==Boolean(lesson))scaleStage();
  }
  new ResizeObserver(()=>{if(!bar.hidden)scaleStage();}).observe(bar);
  return {render};
})();
