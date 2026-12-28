"use strict";
const $=s=>document.querySelector(s), modal=$('#modal');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon=k=>'<svg class="icon" aria-hidden="true"><use href="#'+k+'"/></svg>';
const button=(act,label,cls='outline',off=false,attrs='')=>'<button type="button" class="'+cls+'" data-act="'+act+'" '+(off?'disabled ':'')+attrs+'>'+label+'</button>';
const badge=(label,cls='')=>'<span class="badge '+cls+'">'+label+'</span>';
const timeLabel=t=>!t?'':t.startsWith(state.today)?'今天 '+t.slice(11):t.slice(5);
const short=(s,n=10)=>Array.from(s).slice(0,n).join('');
let state,dialog='',draft,revision,selection,toastTimer,poll,pollId=0,busy=false,waiting='',offline=false,first=true,oldTask='',dismissed='',pendingToken='',isLive=false;
let signup=false,epoch=0,pickerRow=-1,pickerTab='emoji';
let friendSel=null,friendQuery='',friendFilter='all',openFriendsAfter=false;
const EMOJIS=['🔥','❤️','❤️‍🔥','✨','☀️','🌙','😊','🥰','😘','🤗','👋','👍','🎉','💐','🌹','🍀','⭐','💫','🫶','🤝','😆','🥺','😎','🫡'];
const DY_EMOJIS=['[微笑]','[比心]','[玫瑰]','[赞]','[爱心]','[击掌]','[思考]','[捂脸]','[害羞]','[偷笑]','[呲牙]','[大笑]','[发呆]','[耶]','[抱抱你]','[抱拳]','[握手]','[666]','[灵机一动]','[看]','[鼓掌]','[庆祝]','[礼物]','[太阳]'];
const DY_STICKERS=['续火花','比心','早上好','晚上好','早点睡','开心','嗨','爱心','戳一戳','吃饺子','在干嘛','笑死','麻了','躺平','摇骰子','猜拳','吹泡泡','黑人问号','绝了','已阅','生日祝福'];
const DY_EMOJI_IDX=new Map(DY_EMOJIS.map((v,i)=>[v,i]));
const DY_STICKER_IDX=new Map(DY_STICKERS.map((v,i)=>[v,i]));
const STICKER_RE=/^\[(表情包|收藏表情):([^\[\]]+)\]$/;
const ANY_STICKER_RE=/\[(表情包|收藏表情):[^\[\]]*\]/;
function formatMsg(m){
 const raw=String(m||'');
 const hit=STICKER_RE.exec(raw);
 if(hit){
  if(hit[1]==='收藏表情')return badge('收藏表情 · 第 '+esc(hit[2])+' 个','hot');
  const idx=DY_STICKER_IDX.get(hit[2]);
  if(idx!==undefined)return '<span class="badge hot sticker-msg"><img class="mini-sticker" src="/assets/stickers/'+idx+'.webp" alt="'+esc(hit[2])+'"><span>'+esc(hit[2])+'</span></span>';
  return badge('表情包 · '+esc(hit[2]),'hot');
 }
 let out='',last=0;
 const re=/\[[^\[\]]+\]/g;
 for(const match of raw.matchAll(re)){
  const idx=DY_EMOJI_IDX.get(match[0]);
  if(idx===undefined)continue;
  out+=esc(raw.slice(last,match.index))+'<img class="mini-dy" src="/assets/dy/'+idx+'.webp" alt="'+esc(match[0])+'" title="'+esc(match[0])+'">';
  last=match.index+match[0].length;
 }
 return out+esc(raw.slice(last));
}
function formatStreak(st){
 const v=String(st||'').trim();
 if(!v)return '';
 return /^\d+$/.test(v)?'🔥 '+v+'天':'🔥 '+v;
}
function preferredMsg(){
 const base=(draft&&draft.length?draft:state?.contacts)||[];
 const counts=new Map();
 let best='',max=0;
 for(const c of base){
  const m=(c.message||'').trim();
  if(!m)continue;
  const n=(counts.get(m)||0)+1;
  counts.set(m,n);
  if(n>max){max=n;best=m}
 }
 return best||'来续火花啦 🔥';
}
const accountSync=typeof BroadcastChannel==='function'?new BroadcastChannel('spark-session'):null;
const pwdLength=v=>Array.from(v).length>=6&&Array.from(v).length<=128;
function gateMode(create){
 signup=create;
 $('#auth').setAttribute('action',create?'/api/register':'/api/auth');
 $('#autherr').textContent='';
 $('#userhelp').hidden=$('#again').hidden=!create;
 $('#repeat').disabled=!create;$('#repeat').required=create;
 $('#pwd').type='password';$('#pwd').value=$('#repeat').value='';
 $('#pwd').autocomplete=create?'new-password':'off';
 $('#pwd').placeholder=create?'设置至少 6 位密码':'请输入控制台密码';
 $('#gate-title').textContent=create?'创建个人账号':'登录控制台';
 $('#auth button[type=submit]').innerHTML=(create?'注册并登录':'登录控制台')+icon('arrow');
 const reveal=$('#auth [data-act=reveal]');
 reveal.innerHTML=icon('eye');reveal.setAttribute('aria-label','显示密码');
 for(const a of ['signin','signup']){
  const selected=(a==='signup')===create;
  const b=$('#auth [data-act='+a+']');b.classList.toggle('selected',selected);b.setAttribute('aria-pressed',String(selected));
 }
}
function profile(){
 view('password','账号与密码','<div class="identity">'+icon('person')+'<strong>'+esc(state.username)+'</strong>'+
 badge(state.admin?'管理员':'个人账号','hot')+'</div><form id="change" method="post" action="/api/password" autocomplete="off">'+
 '<label for="oldpass">当前控制台密码</label><input id="oldpass" type="password" autocomplete="off" placeholder="请输入当前密码" required>'+
 '<label for="newpass">新密码</label><input id="newpass" type="password" autocomplete="new-password" placeholder="至少 6 个字符" required>'+
 '<label for="checkpass">确认新密码</label><input id="checkpass" type="password" autocomplete="new-password" placeholder="请再次输入新密码" required></form>',
 cancel()+'<button class="primary" type="submit" form="change">修改密码</button>');
 $('#change').addEventListener('submit',e=>{
  e.preventDefault();
  const oldPassword=$('#oldpass').value,newPassword=$('#newpass').value;
  if(!pwdLength(newPassword))return toast('新密码最少需要 6 个字符。');
  if(newPassword!==$('#checkpass').value)return toast('两次输入的新密码不一致。');
  if(oldPassword===newPassword)return toast('新密码和当前密码相同，请重新设置。');
  post('password',{oldPassword,newPassword});
 });
}
function set(sel,v){const node=$(sel);if(node._content!==v){node.innerHTML=v;node._content=v}}
function toast(text){
 if(modal.open){const er=$('.err');if(er)er.textContent=text;return}
 clearTimeout(toastTimer);$('#toast').hidden=false;$('#toast').textContent=text;
 toastTimer=setTimeout(()=>$('#toast').hidden=true,4000);
}
function hide(){
 if(modal.open)modal.close();
 modal.replaceChildren();modal.className='';dialog='';isLive=false;pickerRow=-1;
 friendSel=null;friendQuery='';openFriendsAfter=false;
}
function clearAccount(){
 epoch++;busy=false;clearTimeout(toastTimer);clearTimeout(poll);
 state=null;draft=null;selection=null;revision=null;first=true;waiting='';pendingToken='';oldTask='';dismissed='';
 friendFilter='all';
 hide();$('#app').hidden=true;$('#gate').hidden=true;
 $('#search').value='';$('#auth').reset();gateMode(false);
 $('#username').textContent=$('#total').textContent=$('#toast').textContent='';
 $('#profile').title='';$('#profile').setAttribute('aria-label','账号与密码');$('#toast').hidden=true;$('#offline').hidden=true;offline=false;
 for(const el of ['#account','#schedule','#alerts','#rows'])set(el,'');
}
function unauth(){
 pollId++;clearAccount();$('#loading').hidden=true;$('#gate').hidden=false;
}
function recheckAccount(){
 clearAccount();$('#loading').hidden=false;sync();
}
if(accountSync)accountSync.onmessage=recheckAccount;
window.addEventListener('pageshow',e=>{if(e.persisted)recheckAccount()});
async function api(path,body){
 const opts={cache:'no-store',credentials:'same-origin',headers:{'X-Panel':'1'},signal:AbortSignal.timeout(20000)};
 if(body!==undefined){
  opts.method='POST';opts.headers['Content-Type']='application/json';opts.body=JSON.stringify(body);
  if(!['auth','register'].includes(path)){
   if(!state?.workspace)throw Error('请刷新页面，确认当前账号。');
   opts.headers['X-Workspace']=state.workspace;
  }
 }
 const r=await fetch('/api/'+path,opts);
 let data={};try{data=await r.json()}catch{throw Error('服务器响应异常，请稍后重试')}
 if(!r.ok||data.error){
  throw Object.assign(Error(data.error||'操作失败，请稍后重试'),{status:r.status})
 }
 return data;
}
const running=()=>['ready','running'].includes(state.task.status);
const taskName=kind=>({login:'抖音扫码登录',check:'确认好友',send:'单次发送',probe:'检查抖音登录状态',friends:'同步抖音好友列表'}[kind]||'任务');
function clock(){
 $('#now').textContent=new Date().toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'});
}
clock();setInterval(clock,1000);
function render(){
 const {contacts,schedule:s,douyin:d,task:t,pending}=state,wait=running();
 const ok=d.status==='ok',expired=d.status==='expired';
 $('#username').textContent=state.username;
 $('#profile').title=state.username+' · 账号与密码';
 $('#profile').setAttribute('aria-label',state.username+'，账号与密码');
 const noPlan=!state.approved||!contacts.length;
 set('#account','<svg class="art" aria-hidden="true"><use href="#friend"/></svg><div class="label">抖音账号</div>'+
 '<div class="stats"><span class="dot '+(ok?'good':expired?'bad':'')+'"></span>'+(ok?'已登录':expired?'需要登录':'待检查')+'</div>'+
 '<div class="sub">'+(d.checked?'检查于 '+esc(timeLabel(d.checked)):'登录后即可同步好友列表')+'</div>'+
 '<div class="actions">'+button('login',icon('qr')+'扫码登录','primary',wait)+button('probe',icon('refresh')+'检查状态','bare',wait)+'</div>');
 let result=(s.last?'上次运行 '+esc(timeLabel(s.last)):'');
 if(s.last&&s.result)result+='<br>'+(s.result==='success'?'运行完成':s.result==='failed'?'运行失败':esc(s.result));
 set('#schedule','<div class="label">'+icon('clock')+'发送计划</div>'+
 '<button class="switchbox" data-act="toggle" role="switch" aria-label="定时发送" aria-checked="'+Boolean(s.active)+'" '+(wait||noPlan&&!s.active?'disabled':'')+'>'+(s.active?'已开启':'已关闭')+'<span class="toggle"></span></button>'+
 '<div class="stats">'+(!s.active&&noPlan?'尚未设置':esc(s.start||'未设置')+(s.end?icon('arrow')+esc(s.end):'')+badge(s.end?'每日随机':'每日固定','hot'))+'</div>'+
 '<div class="sub">'+(s.active?(s.next?'下次启动 · '+esc(timeLabel(s.next)):'正在等待下一次调度'):noPlan?'确认好友名单后即可设置时间':'当前未开启定时发送')+'</div>'+
 '<div class="actions">'+button('plan',icon('edit')+(s.active?'调整时间':'设置时间'),'outline',wait||noPlan)+'<div class="sub">'+result+'</div></div>');
 let notices='';
 const note=(label,btn,extra='')=>'<div class="notice '+extra+'">'+icon('alert')+'<span>'+esc(label)+'</span>'+btn+'</div>';
 if(wait)notices+=note(taskName(t.kind)+'进行中',button('task','查看进度','bare'));
 else if(t.status==='error'&&oldTask!==dismissed)notices+=note(t.message||'任务未完成，请重试。',button('dismiss',icon('close'),'bare',false,'aria-label="关闭提示"'),'error');
 else if(t.status==='done'&&t.kind==='send'&&oldTask!==dismissed)notices+=note(t.message||'发送尝试已记录。请在抖音 App 核实。',button('dismiss',icon('close'),'bare',false,'aria-label="关闭提示"'));
 if(pending&&!wait)notices+=note('新名单待确认，确认后才会生效。',button('review','去确认','outline'));
 else if(!state.approved&&!wait&&contacts.length)notices+=note('当前名单未启用，请确认联系人。',button('edit','去确认','outline'));
 else if(draft&&!wait)notices+=note('有未保存的名单草稿。',button('edit','继续编辑','outline'));
 set('#alerts',notices);
 $('#total').textContent=contacts.length;
 $('#edit-btn').hidden=$('.find').hidden=!contacts.length;
 if(!contacts.length)$('#search').value='';
 $('#edit-btn').disabled=$('#add-btn').disabled=wait||!!pending;
 renderRows();
}
function renderRows(){
 if(!state)return;
 const q=$('#search').value.trim().toLocaleLowerCase();
 const friendMap=new Map((state.friends?.items||[]).map(f=>[f.name,f]));
 let list='';
 state.contacts.forEach((c,i)=>{
  if(!c.name.toLocaleLowerCase().includes(q))return;
  const today=c.day===state.today;
  const okState=c.state==='成功'||c.state==='网页出现新气泡';
  const failState=Boolean(c.state)&&!okState;
  const sentOkToday=today&&okState;
  const failedToday=today&&failState;
  const meta=friendMap.get(c.name);
  const st=meta?.streak||'';
  const status=okState?badge(icon('check')+'成功','green'):failState?badge(icon('alert')+'失败','fail'):'<span class="sub">尚未发送</span>';
  const reason=sentOkToday?'今天已发送成功':!state.approved?'请先确认并启用名单':state.douyin.status==='expired'?'需要登录抖音':running()?'请等待当前任务结束':'';
  const btnLabel=sentOkToday?'已发送':failedToday?'重试':'发一次';
  list+='<div class="row"><div class="name"><span aria-hidden="true" class="avatar a'+i%5+'">'+esc(short(c.name,1))+'</span><span class="name-label"><span>'+esc(c.name)+'</span>'+(meta?.group?badge('群聊','streak-tag'):'')+(st?badge(esc(formatStreak(st)),'hot streak-tag'):'')+'</span></div>'+
   '<div class="msg">'+formatMsg(c.message)+'</div><div class="record">'+status+(c.day?'<div class="sub">'+(today?'今天':esc(c.day))+'</div>':'')+'</div>'+
   button('send',icon('send')+btnLabel,'send',!!reason,'data-i="'+i+'" aria-label="'+esc(c.name)+' '+esc(reason||btnLabel)+'" title="'+esc(reason||(failedToday?'重新发送':'现在发一次'))+'"')+'</div>';
 });
 const lockAdd=running()||!!state.pending;
 set('#rows',list?'<div class="row tablehead"><span>好友备注</span><span>消息内容</span><span>最近发送</span><span>操作</span></div>'+list:
 '<div class="empty">'+(q?'没有匹配的好友':'<h3>从第一位好友开始</h3><div class="steps"><span class="'+(state.douyin.status==='ok'?'connected':'active')+'">① 扫码登录抖音</span>'+icon('arrow')+
 '<span class="'+(state.douyin.status==='ok'?'active':'')+'">② 从抖音选择好友</span>'+icon('arrow')+'<span>③ 开启发送计划</span></div><p class="sub">登录抖音后可直接同步近期私信列表并勾选好友，无需手动输入备注。</p>'+
 '<div class="empty-actions">'+button('pickfriends',icon('users')+'从抖音选择好友','primary',lockAdd)+button('add',icon('plus')+'手动输入','outline',lockAdd)+'</div>')+'</div>');
}
function view(id,title,content,buttons='',cls=''){
 dialog=id;isLive=cls==='live';modal.className=cls;
 modal.innerHTML='<div class="head"><h2 id="heading">'+esc(title)+'</h2>'+button('close',icon('close'),'bare',false,'aria-label="关闭"')+'</div>'+
 (isLive?content:'<div class="body">'+content+'</div>')+'<div class="err" role="alert"></div><div class="formfoot">'+buttons+'</div>';
 if(!modal.open)modal.showModal();
 if($('.body'))$('.body').scrollTop=0;
}
const cancel=()=>button('close','取消','bare');
function confirmAction(title,desc,act,label,cls='primary'){
 view(act,title,desc,cancel()+button(act,label,cls));
}
function friendItems(){
 return Array.isArray(state?.friends?.items)?state.friends.items:[];
}
function filteredFriends(){
 const q=friendQuery.trim().toLocaleLowerCase();
 return friendItems().filter(f=>(friendFilter!=='streak'||Boolean(f.streak))&&(!q||f.name.toLocaleLowerCase().includes(q)));
}
function updateFriendFooter(){
 const selCount=friendSel?friendSel.size:0;
 const eb=$('#fedit-btn');
 if(eb){eb.disabled=!selCount;eb.textContent='编辑消息 ('+selCount+')'}
 const itemSet=new Set(friendItems().map(f=>f.name));
 const hiddenKept=friendSel?[...friendSel].filter(n=>!itemSet.has(n)).length:0;
 const note=$('#fnote');
 if(note){
  note.hidden=!hiddenKept;
  if(hiddenKept)note.textContent='另有 '+hiddenKept+' 位已存好友不在本次近期会话列表中，提交时会自动保留。';
 }
}
function renderFriendList(){
 const listEl=$('#flist');
 if(!listEl)return;
 const base=draft||state.contacts;
 const baseNames=new Set(base.map(c=>c.name));
 const vis=filteredFriends();
 if(!vis.length){
  listEl.innerHTML='<div class="fempty">'+(friendQuery?'没有匹配的抖音会话':'当前筛选下暂无会话')+'</div>';
 }else{
  listEl.innerHTML=vis.map((f,idx)=>{
   const checked=!f.duplicate&&Boolean(friendSel?.has(f.name));
   const tags=(f.group?badge('群聊'):'')+
    (f.streak?badge(esc(formatStreak(f.streak)),'hot'):'')+
    (baseNames.has(f.name)?badge('已在名单','green'):'')+
    (f.duplicate?badge('有重名，请先改备注','warn'):'');
   return '<label class="frow'+(checked?' checked':'')+(f.duplicate?' dup':'')+'">'+
    '<input type="checkbox" data-fname="'+esc(f.name)+'" '+(checked?'checked ':'')+(f.duplicate?'disabled ':'')+'>'+
    '<span aria-hidden="true" class="avatar a'+idx%5+'">'+esc(short(f.name,1))+'</span>'+
    '<span class="finfo"><span class="fname">'+esc(f.name)+'</span>'+(tags?'<span class="ftags">'+tags+'</span>':'')+'</span>'+
    (f.time?'<span class="sub ftime">'+esc(f.time)+'</span>':'')+'</label>';
  }).join('');
 }
 for(const tab of modal.querySelectorAll('[data-act="ffilter"]')){
  tab.classList.toggle('selected',tab.dataset.f===friendFilter);
 }
 updateFriendFooter();
}
function pickFriends(preserveSel=false){
 const items=friendItems();
 if(!items.length){
  if(!preserveSel){
   openFriendsAfter=true;
   post('friends',{},'friends');
   return;
  }
  view('friends','从抖音选择好友','<div class="fempty"><p>暂未读取到抖音近期会话。</p><p class="sub">请确认抖音已登录，且私信列表中有近期聊天记录，再点下方重新同步。</p></div>',
   button('add','改为手动输入','bare')+button('syncfriends',icon('refresh')+'重新同步','primary',running()));
  return;
 }
 const base=draft||state.contacts;
 if(!preserveSel||!friendSel)friendSel=new Set(base.map(c=>c.name.trim()).filter(Boolean));
 const streakCount=items.filter(f=>f.streak).length;
 if(friendFilter==='streak'&&!streakCount)friendFilter='all';
 const updated=state.friends?.updated?'同步于 '+esc(timeLabel(state.friends.updated)):'';
 const html='<div class="fbar"><div class="field ffind">'+icon('ico-search')+'<input id="fsearch" type="search" placeholder="搜索抖音会话名称…" value="'+esc(friendQuery)+'"></div>'+
  button('syncfriends',icon('refresh')+'刷新列表','outline',running())+'</div>'+
  '<div class="fmeta"><div class="picker-tabs">'+
   button('ffilter','全部 ('+items.length+')',friendFilter==='all'?'selected':'',false,'data-f="all"')+
   button('ffilter','🔥 有火花 ('+streakCount+')',friendFilter==='streak'?'selected':'',!streakCount,'data-f="streak"')+
  '</div><div class="fquick">'+button('fselectall','全选当前','text')+button('fclearvis','取消当前','text')+'</div>'+
  (updated?'<span class="sub fupdated">'+updated+'</span>':'')+'</div>'+
  '<div id="flist" class="flist"></div><p id="fnote" class="sub" hidden></p>';
 view('friends','从抖音选择好友',html,
  button('edit','手动编辑','bare')+'<span class="spacer"></span>'+
  button('fedit','编辑消息','primary',true,'id="fedit-btn"'),'wide');
 renderFriendList();
}
function validateContacts(list){
 const contacts=list.map(c=>({name:c.name.trim(),message:c.message.trim()}));
 const seen=new Set();
 for(const [idx,c] of contacts.entries()){
  if(!c.name||!c.message){toast('请补全第 '+(idx+1)+' 行的好友备注和消息。');return null}
  if(ANY_STICKER_RE.test(c.message)){
   const m=STICKER_RE.exec(c.message);
   if(!m){toast('第 '+(idx+1)+' 行：表情包须单独发送，请勿与文字混写。');return null}
   if(m[1]==='收藏表情'&&(!/^\d+$/.test(m[2])||Number(m[2])<1||Number(m[2])>50)){toast('第 '+(idx+1)+' 行：收藏表情序号请填 1–50。');return null}
  }
  if(seen.has(c.name)){toast('存在重复备注，请检查第 '+(idx+1)+' 行。');return null}
  seen.add(c.name);
 }
 return contacts;
}
function commitFriendSelection(){
 if(!friendSel?.size){toast('请至少勾选一位好友。');return null}
 const base=(draft||state.contacts).map(c=>({name:c.name.trim(),message:c.message})).filter(c=>c.name);
 const baseMap=new Map(base.map(c=>[c.name,c.message]));
 const items=friendItems();
 const added=items.filter(f=>!f.duplicate&&friendSel.has(f.name)&&!baseMap.has(f.name));
 const defMsg=preferredMsg();
 const next=base.filter(c=>friendSel.has(c.name)).map(c=>({name:c.name,message:c.message}));
 for(const f of added)next.push({name:f.name,message:defMsg});
 if(!next.length){toast('请至少勾选一位好友。');return null}
 draft=next;
 if(!revision)revision=state.revision;
 return next;
}
function renderPicker(){
 if(pickerRow<0||!draft?.[pickerRow])return '';
 const who=draft[pickerRow].name.trim()||('第 '+(pickerRow+1)+' 行');
 let grid='';
 if(pickerTab==='emoji'){
  grid='<div class="picker-grid">'+EMOJIS.map((em,idx)=>button('ins',esc(em),'emoji-chip',false,'data-kind="emoji" data-p="'+idx+'" title="插入 '+esc(em)+'"')).join('')+'</div>'+
   '<p class="picker-note">点击插入到「'+esc(who)+'」的消息中，也可直接用系统输入法输入任意 Emoji。</p>';
 }else if(pickerTab==='dy'){
  grid='<div class="picker-grid dy-img-grid">'+DY_EMOJIS.map((em,idx)=>button('ins','<img src="/assets/dy/'+idx+'.webp" alt="'+esc(em)+'" loading="lazy">','dy-img-chip',false,'data-kind="dy" data-p="'+idx+'" title="'+esc(em)+'" aria-label="插入 '+esc(em)+'"')).join('')+'</div>'+
   '<p class="picker-note">抖音自带小表情，可与文字混排，点击即可插入到「'+esc(who)+'」的消息中。</p>';
 }else{
  grid='<div class="picker-grid sticker-grid">'+DY_STICKERS.map((st,idx)=>button('ins','<img src="/assets/stickers/'+idx+'.webp" alt="'+esc(st)+'" loading="lazy"><span>'+esc(st)+'</span>','sticker-tile',false,'data-kind="sticker" data-p="'+idx+'" title="'+esc(st)+'" aria-label="选择表情包 '+esc(st)+'"')).join('')+'</div>'+
   '<div class="picker-fav"><span>个人收藏表情：</span>'+[1,2,3,4,5,6].map(n=>button('ins','第 '+n+' 个','dy-chip',false,'data-kind="fav" data-p="'+n+'"')).join('')+'</div>'+
   '<p class="picker-note">表情包会作为独立大表情发送（不可与文字混写）；收藏表情支持手动填写 [收藏表情:1]–[收藏表情:50]。</p>';
 }
 return '<div class="picker"><div class="picker-head"><div class="picker-tabs" role="tablist">'+
  button('ptab','常用 Emoji',pickerTab==='emoji'?'selected':'',false,'data-t="emoji"')+
  button('ptab','抖音 [表情]',pickerTab==='dy'?'selected':'',false,'data-t="dy"')+
  button('ptab','抖音表情包',pickerTab==='sticker'?'selected':'',false,'data-t="sticker"')+
  '</div><span class="picker-for">插入到：'+esc(who)+'</span>'+button('closepick',icon('close'),'bare',false,'aria-label="收起表情面板"')+'</div>'+grid+'</div>';
}
function edit(add=false){
 if(!draft){draft=state.contacts.map(c=>({name:c.name,message:c.message}));revision=state.revision}
 if(add||!draft.length)draft.push({name:'',message:preferredMsg()});
 if(pickerRow>=draft.length)pickerRow=-1;
 const opts=friendItems().filter(f=>!f.duplicate).map(f=>'<option value="'+esc(f.name)+'">').join('');
 let html='<p class="sub">点输入框右侧笑脸可选择 Emoji、抖音表情或表情包。仅修改消息内容时点确定会直接生效，无需等待。</p>'+
 (opts?'<datalist id="dy-friends">'+opts+'</datalist>':'')+
 '<div class="item lead"><span>好友备注</span><span>消息内容</span><span></span></div>';
 draft.forEach((c,i)=>{html+='<div class="item'+(pickerRow===i?' picked':'')+'"><input data-i="'+i+'" data-k="name"'+(opts?' list="dy-friends"':'')+' placeholder="完整备注" aria-label="好友备注 '+(i+1)+'" value="'+esc(c.name)+'">'+
 '<div class="msgwrap"><input data-i="'+i+'" data-k="message" placeholder="单行消息或表情包" aria-label="消息内容 '+(i+1)+'" value="'+esc(c.message)+'">'+
 button('pick',icon('smile'),'bare pickbtn'+(pickerRow===i?' on':''),false,'data-i="'+i+'" title="选择表情 / 表情包" aria-label="为第 '+(i+1)+' 行选择表情"')+'</div>'+
 button('remove',icon('trash'),'bare danger',false,'data-i="'+i+'" aria-label="移除第 '+(i+1)+' 位好友"')+'</div>'});
 html+='<div class="edit-actions">'+button('more',icon('plus')+'手动添加一行','text')+button('pickfriends',icon('users')+'从抖音批量选择','text')+'</div>'+renderPicker();
 if(!draft.length)html+='<p class="sub">请保留至少一位好友。想暂停所有发送，可以关闭定时任务。</p>';
 view('editor','编辑好友名单',html,button('drop','放弃修改','bare')+button('check','确定','primary',!draft.length),'wide');
 if(add)modal.querySelectorAll('[data-k="name"]')[draft.length-1].focus();
}
function review(){
 const p=state.pending;if(!p)return hide();
 pendingToken=p.token;
 let html='<p>逐一核对会话截图、备注和消息。截图不清楚或对象不符时请取消。</p>';
 for(const c of p.contacts){
  const pic=String(c.preview||'');
  html+='<div class="preview"><div><strong>'+esc(c.name)+'</strong><p class="sub msg">'+formatMsg(c.message)+'</p></div>'+
    (pic.startsWith('/api/preview/')?'<img class="preview-shot" src="'+esc(pic)+'" alt="预览图不可用，请取消并重试">':'预览图不可用')+'</div>';
 }
 html+='<p class="sub">确认将替换现有名单。仅在平台允许、对方同意时启用。'+(state.schedule.active?'定时已开启，新名单将从下次任务起使用。':'定时发送仍将保持关闭。')+'</p>';
 view('review','确认好友名单 · '+p.contacts.length+' 人',html,button('discard','取消','bare')+button('apply','确定','primary'),'wide');
}
function plan(){
 const s=state.schedule;
 view('plan','发送时间','<div class="tabset">'+button('fixed','每日固定','')+button('random','每日随机','')+'</div>'+
 '<div class="times"><label><span id="when">开始时间</span><input id="start" type="time" value="'+esc(s.start||'08:00')+'"></label><label id="endwrap">结束时间<input id="end" type="time" value="'+esc(s.end||'')+'"></label></div>'+
 '<p class="sub" id="planhelp"></p><p class="sub">按北京时间运行。同一天内，每位好友最多尝试一次。</p>',cancel()+button('saveplan',s.active?'保存时间':'保存并开启','primary'));
 planMode(Boolean(s.end));
}
function planMode(r){
 for(const a of ['random','fixed'])modal.querySelector('[data-act="'+a+'"]').classList.toggle('selected',(a==='random')===r);
 $('#endwrap').hidden=!r;$('#when').textContent=r?'开始时间':'发送时间';
 $('#planhelp').textContent=r?'每天在范围内随机启动一次，按名单顺序发送。结束时间须晚于开始时间，不支持跨午夜。':'每天在指定时间启动一次，按名单顺序发送。';
}
function progress(){
 const t=state.task,live=t.kind==='login'&&t.status==='ready'&&String(t.view).startsWith('/view/');
 if(live){
  if(dialog==='progress'&&isLive&&modal.querySelector('iframe')?.getAttribute('src')===t.view)return;
  view('progress','抖音扫码登录','<iframe title="抖音官方登录页" src="'+esc(t.view)+'" referrerpolicy="no-referrer"></iframe>',
   '<span class="sub">请在上方抖音页面扫码并完成验证。手机可横屏操作。</span>'+button('full',icon('full')+'放大','outline')+button('stoplogin','结束登录','outline'),'live');
 }else{
  view('progress',taskName(t.kind),'<div class="wait"><div class="spin"></div><p>'+esc(t.message||'正在处理，请稍候…')+'</p></div>',
   (t.kind==='login'?button('stoplogin','取消登录','bare'):'')+button('close','收起'));
 }
}
function accept(next){
 if(!next.workspace||!next.username)throw Error('无效账号状态');
 if(state&&(state.workspace!==next.workspace||state.username!==next.username))clearAccount();
 const prior=state,wasBusy=prior&&running();
 state=next;
 const t=state.task,key=[t.kind,t.status,t.message].join('::');
 if(oldTask!==key) dismissed='';
 oldTask=key;
 $('#offline').hidden=true;offline=false;
 $('#loading').hidden=$('#gate').hidden=true;$('#app').hidden=false;
 render();
 if(running()){
   if(dialog==='progress'||waiting===t.kind){progress();waiting=''}
 }else if(dialog==='progress'||waiting||wasBusy){
   const opened=dialog==='progress'||Boolean(waiting);
   waiting='';
   if(t.kind==='check'&&state.pending&&opened)review();
   else if(t.kind==='friends'&&t.status==='done'&&(opened||openFriendsAfter)){
     openFriendsAfter=false;
     pickFriends(true);
   }else if(opened){
     openFriendsAfter=false;
     hide();
     if(t.status==='error'&&t.kind==='check'&&draft){edit();toast(t.message||'检查失败，请核实备注。')}
     else if(t.message)toast(t.message);
   }
 }else if(dialog==='review'&&state.pending?.token!==pendingToken)hide();
 if(first){first=false;if(state.pending)review()}
}
async function sync(){
 const id=++pollId;clearTimeout(poll);
 try{
  const data=await api('state');
  if(id===pollId)accept(data);
 }catch(e){
  if(id!==pollId)return;
  if(e.status===401){unauth();return}
  offline=true;
  if(!state){$('#loading').textContent='暂时无法连接，正在重试…'}
  else{$('#offline').hidden=false;$('#offline').textContent='连接中断，内容可能过期。正在尝试重新连接…'}
 }finally{
   if(id===pollId)poll=setTimeout(sync,state&&running()||offline?2000:15000);
 }
}
async function post(path,payload={},task=''){
 if(busy)return;
 if(offline&&state){toast('连接中断，请刷新后再试。');return}
 const operation=epoch;
 const entrance=path==='auth'||path==='register';
 busy=true;pollId++;clearTimeout(poll);
 try{
   const res=await api(path,payload);
   if(operation!==epoch)return;
   if(path==='logout'||entrance)accountSync?.postMessage('changed');
   if(path==='logout'){unauth();return}
   if(entrance){$('#auth').reset();$('#autherr').textContent='';$('#gate').hidden=true;$('#loading').hidden=false}
   if(['discard','apply'].includes(path)){draft=null;pendingToken=''}
   if(res?.instant){
     draft=null;pendingToken='';
     hide();
     toast(res.message||'名单已保存');
   }else if(task){waiting=task;view('progress',taskName(task),'<div class="wait"><div class="spin"></div>正在启动…</div>',button('close','收起'))}
   else{hide();if(path==='schedule')toast(payload.active?'发送计划已开启':'定时发送已关闭');if(path==='apply')toast('新名单已启用');if(path==='password')toast('控制台密码已更新。')}
 }catch(e){
   if(operation!==epoch)return;
   const text=e.name==='TimeoutError'||e.name==='TypeError'?'网络异常，请核实状态后再操作。':e.message;
   if(entrance)$('#autherr').textContent=text;
   else if(state)toast(text);
 }finally{
  if(operation===epoch){
    busy=false;
    if(state||$('#gate').hidden)await sync();
  }
 }
}
$('#auth').addEventListener('submit',async e=>{
 e.preventDefault();
 const username=$('#user').value.trim(),password=$('#pwd').value;
 const error=msg=>$('#autherr').textContent=msg;
 if(!username)return error('请输入用户名。');
 if(signup){
   if(!/^[\p{Script=Han}A-Za-z0-9_]{3,24}$/u.test(username))return error('用户名应为 3–24 位中文、英文字母、数字或下划线。');
   if(!pwdLength(password))return error('密码最少需要 6 个字符。');
   if(password!==$('#repeat').value)return error('两次输入的密码不一致。');
 }
 const b=$('#auth button[type=submit]');b.disabled=true;
 await post(signup?'register':'auth',{username,password});
 b.disabled=false;
});
$('#search').addEventListener('input',renderRows);
modal.addEventListener('input',e=>{
 if(e.target.id==='fsearch'){friendQuery=e.target.value;renderFriendList();return}
 const d=e.target.dataset;if(d.k&&draft?.[d.i])draft[d.i][d.k]=e.target.value;
});
modal.addEventListener('change',e=>{
 const fname=e.target.dataset?.fname;
 if(fname!==undefined&&friendSel){
  if(e.target.checked)friendSel.add(fname);
  else friendSel.delete(fname);
  e.target.closest('.frow')?.classList.toggle('checked',e.target.checked);
  updateFriendFooter();
 }
});
modal.addEventListener('cancel',e=>{e.preventDefault();if(!busy){hide();render()}});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state&&!busy)sync()});
document.addEventListener('click',async e=>{
 const b=e.target.closest('button[data-act]');
 if(!b||b.disabled||busy)return;
 const a=b.dataset.act,i=Number(b.dataset.i);
 if(a==='signin'||a==='signup'){
  if(signup!==(a==='signup'))gateMode(a==='signup');
  return
 }
 if(a==='reveal'){
  const show=$('#pwd').type==='password';$('#pwd').type=show?'text':'password';b.innerHTML=icon(show?'off':'eye');b.setAttribute('aria-label',show?'隐藏密码':'显示密码');return;
 }
 if(!state)return;
 const s=state.schedule;
 switch(a){
 case 'profile':profile();break;
 case 'close': hide();render();break;
 case 'dismiss': dismissed=oldTask;render();break;
 case 'refresh': b.disabled=true;await sync();b.disabled=false;if(!offline&&state)toast('状态已刷新');break;
 case 'logout':await post('logout');break;
 case 'task':progress();break;
 case 'login':await post('login',{},'login');break;
 case 'probe':await post('probe',{},'probe');break;
 case 'stoplogin':await post('cancel');break;
 case 'pickfriends':pickFriends(false);break;
 case 'syncfriends':openFriendsAfter=true;await post('friends',{},'friends');break;
 case 'ffilter':friendFilter=b.dataset.f||'all';renderFriendList();break;
 case 'fselectall':
   if(friendSel){for(const f of filteredFriends()){if(!f.duplicate)friendSel.add(f.name)}renderFriendList()}
   break;
 case 'fclearvis':
   if(friendSel){for(const f of filteredFriends())friendSel.delete(f.name);renderFriendList()}
   break;
 case 'fedit':{
   const next=commitFriendSelection();
   if(next)edit(false);
   break;
 }
 case 'full':{
    const grown=modal.classList.toggle('expanded');b.innerHTML=icon('full')+(grown?'还原':'放大');
    if(grown)modal.requestFullscreen?.().catch(()=>{});
    else if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
    break;
 }
 case 'toggle':
   if(s.active)confirmAction('关闭定时发送？','关闭后将不再自动发送，好友名单和登录状态保留。','off','关闭定时');
   else if(!s.start)plan();
   else confirmAction('开启定时发送？','每天北京时间 '+esc(s.start)+(s.end?' 至 '+esc(s.end)+' 随机':'')+'启动，依次给 '+state.contacts.length+' 位好友发送名单中的消息。','on','确认开启');
   break;
 case 'off': await post('schedule',{active:false});break;
 case 'on': await post('schedule',{active:true,start:s.start,end:s.end||''});break;
 case 'plan': plan(); break;
 case 'fixed':case 'random':planMode(a==='random');break;
 case 'saveplan':{
   const start=$('#start').value,end=$('#endwrap').hidden?'':$('#end').value;
   if(!start||(!$('#endwrap').hidden&&!end))return toast('请填写完整时间。');
   if(end&&end<=start)return toast('结束时间必须晚于开始时间。');
   await post('schedule',{active:true,start,end});break;
 }
 case 'send':{
  const c=state.contacts[i];if(!c)return;
  selection={name:c.name,revision:state.revision};
  confirmAction('确认发送一条私信？','<p>现在发送给 <strong>'+esc(c.name)+'</strong></p><p class="quote">'+formatMsg(c.message)+'</p><p class="sub">本次是真实发送，发送成功后今天的定时任务会跳过该好友，失败时可继续重试。</p>','sendnow','确认发送');
  break;
 }
 case 'sendnow': await post('send',selection,'send');break;
 case 'edit':case 'add':case 'more':edit(a!=='edit');break;
 case 'pick':pickerRow=pickerRow===i?-1:i;edit();break;
 case 'closepick':pickerRow=-1;edit();break;
 case 'ptab':pickerTab=b.dataset.t||'emoji';edit();break;
 case 'ins':{
   if(pickerRow<0||!draft?.[pickerRow])return;
   const kind=b.dataset.kind,p=Number(b.dataset.p);
   const inp=modal.querySelector('input[data-i="'+pickerRow+'"][data-k="message"]');
   if(kind==='sticker'||kind==='fav'){
     const val=kind==='sticker'?'[表情包:'+DY_STICKERS[p]+']':'[收藏表情:'+p+']';
     draft[pickerRow].message=val;
     if(inp){inp.value=val;inp.focus()}
   }else{
     const token=kind==='dy'?DY_EMOJIS[p]:EMOJIS[p];
     if(!token)return;
     const cur=STICKER_RE.test(draft[pickerRow].message.trim())?'':draft[pickerRow].message;
     const val=cur+token;
     draft[pickerRow].message=val;
     if(inp){inp.value=val;inp.focus();inp.setSelectionRange?.(val.length,val.length)}
   }
   break;
 }
 case 'remove':if(pickerRow===i)pickerRow=-1;else if(pickerRow>i)pickerRow--;draft.splice(i,1);edit();break;
 case 'drop':draft=null;pickerRow=-1;hide();render();break;
 case 'check':{
   if(!draft?.length)return;
   const contacts=validateContacts(draft);
   if(!contacts)return;
   await post('check',{contacts,revision},'check');break;
 }
 case 'review':review();break;
 case 'apply':{
   if(!state.pending||state.pending.token!==pendingToken)return toast('预览已失效，请重新检查。');
   const shots=[...modal.querySelectorAll('.preview > img.preview-shot')];
   if(shots.length!==state.pending.contacts.length||shots.some(img=>!img.complete||!img.naturalWidth))return toast('请等待所有截图加载，缺失时请取消后重新检查。');
   await post('apply',{token:pendingToken});break;
 }
 case 'discard':await post('discard');break;
 }
});
sync();
