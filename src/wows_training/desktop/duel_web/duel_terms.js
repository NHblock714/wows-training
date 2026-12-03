'use strict';

const DuelTerms = (() => {
  const groups = [
    ['clock', [
      ['行动回合', '任意一方完成一次行动，海图推进 20 秒。双方武器的装填各推进一格。'],
      ['己方回合', '从轮到这艘舰的指挥官行动开始，直到该玩家结束回合。标为“己方回合”的冷却只随本方轮次推进。'],
      ['航段', '双方各行动一次后，同步推进一次海图航行。航速和距离决定到达需要几个航段。'],
      ['整备阶段', '己方回合刚开始的窗口，可开启计时舰装，也可关闭已经生效过一回合的舰装。第一项正式行动结束整备。'],
      ['静默戒备', '回合末留舰准备先制。雷达探测可解除戒备。'],
      ['先制', '先于对手结算炮击。首炮击沉对方时，被击沉舰船无法再开炮。'],
      ['冷却', '使用后到下次可用的等待时间。舰装栏注明按行动回合或己方回合计时，限次消耗品另列剩余次数。']
    ]],
    ['stock', [
      ['本回合补给上限', '指挥框右侧是本回合的补给额度，左侧是现在还能花的点数。舰历规则下，开局额度与整局上限可分别获得至多 1 点账号战力加成。'],
      ['部署上限', '每个战区有四个己方舰位，全队在场舰数上限取决于本局编成。新舰从待命区入列。待命区已满时，先派一艘舰出航。'],
      ['指挥', '己方回合支付的行动费用。舰卡左上角标明从待命区出航的价格；盖放反应牌免费。'],
      ['储备', '回合结束时至少剩 1 点指挥，可保留 1 点储备，供对方炮击时翻开反应牌。'],
      ['战备', '航空中队可出击的余量。出击、防空损耗和整备会改变它。'],
      ['计时舰装', '在己方整备阶段开启，至少生效 1 回合。开始行动后扣除本次时长。下次己方整备可关闭，保留余量。'],
      ['检索', '按牌面条件从牌库找牌并加入手牌。可获得的数量受牌库剩余符合条件的牌限制。'],
      ['伏牌', '背面盖放的反应牌。符合牌面触发条件且储备足够时，可以翻开响应。']
    ]],
    ['chart', [
      ['据点', '海图上的争夺区域，例如 A 点。完成占领后按本图的频率跳分。'],
      ['驻守', '抵达目的点后留在当地，参与占领或与来敌接战，直到调离、撤回或沉没。'],
      ['权重', '在场舰船争夺该点的贡献。双方比较总权重决定推进占领的一方，平手时互相牵制。'],
      ['密令', '己方提交的调遣目的地。双方行动后才同步执行；敌方需要侦察才能看到航迹。'],
      ['跳分', '据点按地图设定的秒数间隔给控制方加分。具体分值和间隔见当前海图。'],
      ['舰位', '牌桌上从 1 至 4 编号的位置。舰位影响炮击间隔、角度及鱼雷预判。'],
      ['掩护', '派符合条件的友舰保护旗舰，使对方无法直接选择旗舰为攻击目标。'],
      ['旗舰失联', '海图模式下旗舰耐久归零，备用指挥部接管。后两个己方回合各少补 2 指挥。']
    ]],
    ['combat', [
      ['火力', '舰炮交战的基础点数。选用弹种、目标护甲与命中修正会改变实际伤害。'],
      ['耐久', '当前可承受的伤害。战舰耐久降至零就会沉没。'],
      ['DPM', '舰炮每分钟理论伤害，取决于炮管数、炮弹伤害和装填时间。'],
      ['开火暴露', '主炮开火后，这艘舰在一个 20 秒行动格内更容易被发现。格末重新按当前距离、隐蔽、火灾与探测设备判定。'],
      ['未定位敌舰', '右上角的牌背汇总全海图已上场但尚未点亮的敌舰。点亮后可在对应战区看到舰名和舰位。'],
      ['未发现', '己方尚未取得这艘敌舰的视野。炮击需要先点亮目标，鱼雷可以向射程内的舰位盲射。'],
      ['共享视野', '一艘友舰点亮目标，全队都能看到。其他友舰只要武器就绪、射程与攻击条件满足，就能利用该视野开火。'],
      ['满隐蔽', '原舰海面被发现距离乘两次 0.9。距离越小，越接近侦察舰才会暴露航迹。'],
      ['DPM', '普通主炮在持续装填、全炮管齐射条件下，一分钟能打出的理论弹药伤害。各弹种单独计算，最高值用于卡面火力。'],
      ['防空暴露', '飞机经过目标的防空火力时累计的损耗。每满 4 点额外损失 1 点中队战备。'],
      ['水声搜索', '原舰对舰距离达到 5 km 时可点亮本区正对一格的敌舰，可穿烟。低于 5 km 时仅探雷。探雷与深潜探测另看原舰各自的半径。'],
      ['监视雷达', '可穿烟点亮水面敌舰。不足 9 km 时照正对一格，另从左右相邻舰位择一艘。9 至不足 12 km 照本区四位，12 km 及以上再照每个直接相邻前线战区的一处接壤舰位。'],
      ['固定烟区', '烟幕留在施放位置直至消散。现舰驶离后，接替的水面舰可进入同一烟区获得掩护。'],
      ['烟中开火', '主炮口径达到 380 mm 时，开火舰会亮牌 1 个行动回合。较小口径开火可保持烟幕遮蔽，雷达和水声搜索仍可穿烟探测。'],
      ['声呐标定', '潜艇给目标附加的状态，下一次鱼雷命中可获得伤害加成。水听或损管可清除。'],
      ['舰中防雷', '原舰中段防雷带的减伤比例。鱼雷从侧面命中时结算，正对舰艏或舰艉时不启用。'],
      ['规避率', '一次原本可以命中的攻击被这艘舰躲开的概率。舰速、转向半径、转舵时间、交战距离和主动规避都会影响它。'],
      ['主动规避', '水面舰在分区牌桌实际花费指挥换位后，暂时更容易躲开炮弹和鱼雷，持续到下个己方回合开始。'],
      ['主炮装填', '主炮再次可用前的等待，按原舰秒数除以 20 向上取整。还击也会进入装填。'],
      ['碾压', '口径足以压过命中部位的装甲时，可越过角度跳弹判定，随后继续结算命中和伤害。'],
      ['过穿', '穿过舰体但未充分释放威力的命中，直接伤害较低。'],
      ['AP', '穿甲弹。角度和装甲会影响跳弹、穿透、核心命中或过穿。'],
      ['SAP', '半穿甲弹。大口径 SAP 命中驱逐舰时按受限伤害结算。'],
      ['HE', '高爆弹。符合炮弹及目标条件的命中可引发火灾。'],
      ['起火', '火灾在受伤舰所属方回合末扣耐久，损管可扑灭。火灾损伤全部进入可维修池。'],
      ['进水', '航线鱼雷对存活舰实际造成至少 2 点伤害时出现。下次己方回合末损失 1 点耐久，可提前损管。'],
      ['可维修', '表示伤势可通过维修恢复。一次实际回复仍受本舰维修能力和缺失耐久限制。']
    ]],
    ['unit', [
      ['本舰', '发动此项舰装、战法或带有此状态的舰船。'],
      ['该舰', '前文已经指定的那一艘舰船。例如“选择一艘友舰，该舰……”指刚选中的友舰。'],
      ['主动炮击', '由行动方选舰、选弹并指定目标的炮击。目标若有合法还击条件，会在同一次交火中还击。'],
      ['友舰', '效果所属玩家的在场舰船。文字指定“另一艘”时，发动者本身不能入选。'],
      ['敌舰', '对方的在场舰船。旗舰是独立的目标，只有效果明确允许时才可选它。']
    ]]
  ];
  const entries = new Map(groups.flatMap(([tone, items]) => items.map(([word, definition]) => [word,{tone,definition}])));
  const pattern = new RegExp([...entries.keys()].sort((a,b)=>b.length-a.length).join('|'),'gu');
  // Keep the quantities, control names and limits legible even in non-interactive instructions.
  const anchors = /「[^「」\n]{1,28}」|(?:至少|至多|最多|不足|还需|还差|需要|消耗)?\s*\d+(?:\.\d+)?\s*(?:个行动回合|个己方回合|个航段|个舰位|秒钟?|公里|千米|km|点|格|张|艘|分|次|%|％)|(?:直接)?结束回合|补给上限|起手换牌|公开随机战|成就牌|稀有度|封堵进水|扑灭火灾/gu;
  function emphasize(text){
    let html='',end=0;
    for(const match of text.matchAll(anchors)){
      html+=e(text.slice(end,match.index))+'<strong class="rule-emphasis">'+e(match[0])+'</strong>';
      end=match.index+match[0].length;
    }
    return html+e(text.slice(end));
  }
  function render(text, owner='', interactive=true) {
    const source=String(text??''), seen=new Set();
    let output='',end=0;
    for(const hit of source.matchAll(pattern)){
      const word=hit[0];
      if(seen.has(word))continue;
      seen.add(word);
      const attrs='class="rule-word tone-'+entries.get(word).tone+'"';
      output+=emphasize(source.slice(end,hit.index))+(interactive&&seen.size<=4?
        '<button type="button" '+attrs+' data-term="'+e(word)+'"'+(word==='本舰'&&owner?' data-referent="'+e(owner)+'"':'')+'>'+e(word)+'</button>':
        '<strong '+attrs+'>'+e(word)+'</strong>');
      end=hit.index+word.length;
    }
    return output+emphasize(source.slice(end));
  }

  let anchor=null;
  const note=document.createElement('div');
  note.id='duelTermNote';note.setAttribute('role','tooltip');note.hidden=true;document.body.append(note);
  const observer=new MutationObserver(()=>{
    if(anchor&&(!anchor.isConnected||anchor.closest('[inert],[hidden]')))close();
  });
  function close(){
    observer.disconnect();
    anchor?.removeAttribute('aria-describedby');anchor=null;note.hidden=true;
  }
  function show(target){
    if(!target||anchor===target)return;
    close();
    const word=target.dataset.term,entry=entries.get(word);
    if(!entry)return;
    anchor=target;anchor.setAttribute('aria-describedby',note.id);
    const definition=word==='本舰'&&target.dataset.referent?'这段文字中的本舰是「'+target.dataset.referent+'」。':entry.definition;
    note.innerHTML='<b>'+e(word)+'</b><span>'+e(definition)+'</span>';
    note.hidden=false;
    const box=anchor.getBoundingClientRect(),width=note.offsetWidth,height=note.offsetHeight;
    note.style.left=Math.max(8,Math.min(box.left,innerWidth-width-8))+'px';
    note.style.top=Math.max(8,box.bottom+height+12>innerHeight?box.top-height-6:box.bottom+6)+'px';
    observer.observe(document.querySelector('#world'),{subtree:true,childList:true,attributes:true,attributeFilter:['inert','hidden']});
  }
  document.addEventListener('pointerover',ev=>{if(ev.pointerType==='mouse')show(ev.target.closest?.('button[data-term]'));});
  document.addEventListener('pointerout',ev=>{if(anchor?.contains(ev.target)&&!anchor.contains(ev.relatedTarget)&&document.activeElement!==anchor)close();});
  document.addEventListener('focusin',ev=>{const target=ev.target.closest?.('button[data-term]');if(target)show(target);else close();});
  document.addEventListener('click',ev=>{
    const term=ev.target.closest?.('button[data-term]');
    if(term){ev.stopPropagation();show(term);}else close();
  },true);
  window.addEventListener('keydown',ev=>{if(ev.key==='Escape'&&anchor){ev.preventDefault();ev.stopImmediatePropagation();close();}},true);
  window.addEventListener('resize',close);
  document.addEventListener('scroll',close,true);
  return {render};
})();
