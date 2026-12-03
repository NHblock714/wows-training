'use strict';

// Connection and operational failures remain readable until acknowledged.
const DuelNotices=(()=>{
  const card=document.getElementById('bridgeNotice');
  const body=card.querySelector('p'), title=card.querySelector('strong');
  const titles={client:'客户端连接不可用',connection:'联机通信中断',room:'联机房间提醒',storage:'本地资料读写失败',
                account:'账号资料暂不可用',action:'行动未提交',settings:'设置未保存'};
  let kind='',previousMessage='',reconnecting=false;
  function mount(){
    if(card.hidden)return;
    const panel=modal&&!overlayClosing?activeDialog():null;
    const parent=panel||world;
    if(card.parentElement!==parent)parent.prepend(card);
  }
  function clear(){
    card.hidden=true;kind='';
    if(card.parentElement!==world)world.append(card);
  }
  function show(type,message){
    kind=type;
    title.textContent=titles[type]||'演习提醒';
    body.textContent=message;
    card.hidden=false;mount();
  }
  function sync(s){
    const lost=s.room_status==='reconnecting';
    if(lost&&!reconnecting)show('connection',s.reconnect_message||'等待恢复原席位，重连期间暂停提交行动。');
    if(!lost&&reconnecting&&kind==='connection')clear();
    reconnecting=lost;
    const message=s.message||'';
    if(message&&message!==previousMessage&&!lost&&s.notice_kind!=='lesson')show(s.notice_kind||'action',message);
    previousMessage=message;
  }
  card.querySelector('button').addEventListener('click',()=>{
    clear();
    if(modal)activeDialog()?.focus({preventScroll:true});
    else (view?byId('logButton'):byId('fleetPicker'))?.focus({preventScroll:true});
  });
  return {show,sync,mount};
})();
