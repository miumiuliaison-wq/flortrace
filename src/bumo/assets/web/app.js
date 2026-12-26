'use strict';
const $=id=>document.getElementById(id),ui=window.BumoUI;
let formFields=[],formLoaded=false,loadingConfig=null,configDirty=false,currentView='home',statusBusy=false,logBusy=false;
let allLogLines=[],logFilter='all';
const pending=new Set();
let historySignature,lastStatus=null;
let authOperationBusy=false;

const WEEKDAY_SHORT=['一','二','三','四','五','六','日'];
const PHASE_NAMES={
 preparing:'正在准备路线与参数…',
 login:'正在验证登录会话…',
 task:'正在读取学校跑步任务…',
 starting:'正在创建跑步记录…',
 running:'正在按配速上传轨迹…',
 finishing:'正在提交结束结算…',
};

const androidBridge={
 raw(){return window.FlortraceAndroid||null;},
 isAndroid(){try{return !!(this.raw()&&this.raw().isAndroid());}catch(_){return false;}},
 env(){
  if(!this.isAndroid())return {is_android:false,service_active:false,notifications_enabled:true,ignoring_battery_optimizations:true};
  try{return JSON.parse(this.raw().getEnvironment()||'{}');}
  catch(_){return {is_android:true,service_active:false,notifications_enabled:false,ignoring_battery_optimizations:false};}
 },
 sync(shouldKeep){
  if(!this.isAndroid())return;
  try{
   if(shouldKeep)this.raw().syncKeepAlive();
   else this.raw().stopKeepAlive();
  }catch(_){}
 },
 requestNotifications(){try{this.raw()&&this.raw().requestNotificationPermission();}catch(_){}},
 requestBattery(){try{this.raw()&&this.raw().requestIgnoreBatteryOptimizations();}catch(_){}},
 moveToBackground(){try{this.raw()&&this.raw().moveToBackground();}catch(_){}},
};

function message(text){$('messageBody').textContent=text;$('messageDialog').open=true;}

function formatDays(days){
 if(!Array.isArray(days)||!days.length)return '未选星期';
 const sorted=[...new Set(days.map(Number))].sort((a,b)=>a-b);
 if(sorted.length===7)return '每天';
 if(sorted.join(',')==='0,1,2,3,4')return '工作日';
 if(sorted.join(',')==='5,6')return '周末';
 return sorted.map(d=>'周'+WEEKDAY_SHORT[d]).join('·');
}

function formatEta(seconds){
 const s=Math.max(0,Number(seconds)||0);
 if(!s)return '即将完成';
 return '约剩 '+Math.ceil(s/60)+' 分钟';
}

function formatPace(sec){
 const n=Number(sec);
 if(!Number.isFinite(n)||n<=0)return '—';
 const m=Math.floor(n/60),s=Math.round(n%60);
 return `${m}'${String(s).padStart(2,'0')}"`;
}

function updatePaceHint(){
 const el=$('pacePreviewNote');
 if(!el)return;
 const a=$('f_pace_min')?.value,b=$('f_pace_max')?.value;
 el.textContent=`当前配速区间：${formatPace(a)} ～ ${formatPace(b)} / 公里（数字越小跑得越快）`;
}

function renderAndroidChecklist(){
 const env=androidBridge.env();
 const permBar=$('androidPermBar');
 if(permBar){
  const needNotif=env.is_android&&!env.notifications_enabled;
  const needBat=env.is_android&&!env.ignoring_battery_optimizations;
  permBar.hidden=!(needNotif||needBat);
  $('btnReqNotif').hidden=!needNotif;
  $('btnReqBattery').hidden=!needBat;
 }
 const list=$('androidCheckItems');
 if(!list)return;
 list.replaceChildren();
 if(!env.is_android){
  const note=document.createElement('p');
  note.className='muted';
  note.style.margin='0';
  note.style.fontSize='0.75rem';
  note.textContent='当前在普通浏览器中访问。安装 Android APK 后，此处会自动检测前台常驻服务、通知权限与忽略电池优化状态。';
  list.append(note);
  return;
 }
 const items=[
  ['前台保活服务',env.service_active?'运行中':'未启动',env.service_active,null],
  ['状态栏通知权限',env.notifications_enabled?'已开启':'未开启',env.notifications_enabled,{label:'去开启',act:'req-notif'}],
  ['忽略电池优化',env.ignoring_battery_optimizations?'已加入白名单':'未设置（建议开启）',env.ignoring_battery_optimizations,{label:'去设置',act:'req-battery'}],
 ];
 for(const [label,value,ok,btn] of items){
  const row=document.createElement('div');row.className='check-item';
  const left=document.createElement('span');left.textContent=label;
  const right=document.createElement('div');right.style.display='flex';right.style.alignItems='center';right.style.gap='8px';
  const badge=document.createElement('span');badge.className=ok?'check-ok':'check-warn';badge.textContent=value;
  right.append(badge);
  if(!ok&&btn){
   const actionBtn=document.createElement('button');actionBtn.type='button';actionBtn.className='chip-btn';actionBtn.textContent=btn.label;actionBtn.dataset.act=btn.act;
   right.append(actionBtn);
  }
  row.append(left,right);list.append(row);
 }
}

async function action(key,element,fn){
 if(pending.has(key))return;pending.add(key);if(element)element.disabled=true;
 try{await fn();}catch(error){if(key==='once')message(error.message);else ui.toast(error.message);}
 finally{
  pending.delete(key);
  if(element&&key!=='once')element.disabled=authOperationBusy&&['probe','reauth'].includes(key);
  if(['once','probe','reauth','reroll','clear-alert','toggle','keepalive'].includes(key))await loadStatus();
 }
}

async function loadStatus(){
 if(statusBusy)return;statusBusy=true;
 try{
  const s=await ui.request('/api/status');
  lastStatus=s;
  authOperationBusy=!!s.running||!!s.checking;
  const signature=[s.week,s.done,s.today,s.running].join(':');
  if(historySignature!==undefined&&historySignature!==signature&&currentView==='home')loadCalendar();
  historySignature=signature;

  $('ver').textContent=s.version||'—';
  const sched=s.schedule||{};
  const prog=s.progress||{};
  const keepAlive=s.keep_alive!==false;
  const shouldKeepService=!!s.running||!!s.checking||!!s.auto||keepAlive;
  androidBridge.sync(shouldKeepService);

  $('todayText').textContent=s.today?'已完成':'尚未打卡';
  $('todayDot').classList.toggle('complete',!!s.today);
  $('routeText').textContent=s.route_ready?'路线已就绪':'设置路线';

  const kaDot=$('keepAliveDot');
  kaDot.classList.remove('online','complete','warn');
  if(s.running){$('keepAliveBadge').textContent='跑步保活中';kaDot.classList.add('online');}
  else if(s.auth_state==='expired'||s.background_alert){$('keepAliveBadge').textContent='需处理提醒';kaDot.classList.add('warn');}
  else if(s.auto){$('keepAliveBadge').textContent='定时待机';kaDot.classList.add('online');}
  else if(keepAlive){$('keepAliveBadge').textContent='后台在线';kaDot.classList.add('complete');}
  else{$('keepAliveBadge').textContent='仅前台';}

  const authNames={not_logged_in:'尚未登录',checking:'检查中',ready:'认证就绪',expired:'登录已失效',error:'检查异常'};
  const authFull={not_logged_in:'尚未登录',checking:'正在验证认证',ready:'认证已通过',expired:'登录已失效，请重新登录并检查',error:'检查未完成，请查看日志或脱敏诊断'};
  const phases={'app/lisshtcool':'学校目录','school_catalog':'学校目录','login':'登录','login/appLoginHGD':'登录','login/appLoginCHZU':'登录','login/appLogin':'登录','run/getHomeRunInfo':'任务查询','run/myInfoCrsRunInfo':'今日数据','run/crsReocordInfoList':'记录查询'};
  $('authStatus').textContent=s.checking?'正在检查：'+(phases[s.auth_phase]||'准备中')+'…':authFull[s.auth_state]||'尚未登录';
  const pill=$('authPillHome');
  pill.textContent=s.checking?'检查中…':(authNames[s.auth_state]||'尚未登录');
  pill.className='status-pill '+(s.auth_state==='ready'?'ready':(s.auth_state==='expired'||s.auth_state==='error')?'error':'muted-pill');

  const progressBox=$('runProgressBox');
  progressBox.hidden=!s.running;
  if(s.running){
   const pct=Math.max(0,Math.min(100,Number(prog.percent)||0));
   const sourceTag=prog.source==='auto'?'[自动定时] ':'';
   $('runPhaseText').textContent=sourceTag+(PHASE_NAMES[prog.phase]||'跑步进行中…');
   $('runPercentText').textContent=pct+'%';
   $('runProgressFill').style.width=pct+'%';
   $('runProgressTrack').setAttribute('aria-valuenow',pct);
   $('runKmText').textContent=prog.target_km?('目标 '+Number(prog.target_km).toFixed(2)+' km'):'计算轨迹中…';
   $('runMetaText').textContent=prog.total?('点位 '+prog.sent+'/'+prog.total+' · '+formatEta(prog.eta_s)):'正在连接接口…';
  }

  const alertText=s.auth_state==='expired'?'登录已失效，自动定时与手动跑步均已暂停，请重新登录并检查。':(sched.paused_error||s.background_alert||'');
  $('homeAlertBox').hidden=!alertText;
  $('homeAlertText').textContent=alertText;
  $('reauthHome').hidden=s.auth_state!=='expired';
  $('resumeAutoBtn').hidden=!(alertText&&s.auth_state!=='expired'&&s.auto);

  $('runOnce').disabled=!s.route_ready||!!s.running||!!s.checking||s.auth_state==='expired'||pending.has('once');
  $('runOnce').textContent=s.running?'运行中…':'跑一次';
  $('toBackgroundBtn').hidden=!(androidBridge.isAndroid()&&shouldKeepService);
  if(s.running){
   $('stateText').textContent=keepAlive?'运行中 · 后台保活已护航，可安心切换应用或锁屏':'运行中 · 建议开启后台保活，防止切后台中断';
  }else if(s.auth_state==='expired'){
   $('stateText').textContent=authFull.expired;
  }else if(s.checking){
   $('stateText').textContent='正在只读检查，完成后可运行';
  }else if(!s.route_ready){
   $('stateText').textContent='请先到路线页搜索操场并保存闭合路线';
  }else if(s.auto&&sched.planned_time){
   $('stateText').textContent='定时待机中 · 今日 '+sched.planned_time+' 自动开跑，也可随时手动跑一次';
  }else{
   $('stateText').textContent='准备就绪，可立即跑一次或开启下方自动定时';
  }
  $('homeHint').textContent=s.route_ready?'本机完成表示接口已接受；官方路线审核请在云运动查看。':'先到路线页搜索定位操场，画一圈并保存。';

  const autoSw=$('autoSwitch');
  if(!pending.has('toggle'))autoSw.checked=!!s.auto;
  autoSw.disabled=!!s.checking||s.auth_state==='expired'||pending.has('toggle');
  $('autoSummary').textContent=s.auto?(sched.message||'自动定时运行中'):'未开启 · 设定时间段后，每天在段内随机时间自动开跑';
  $('autoDetailRow').hidden=!s.auto;
  if(s.auto){
   $('nextRunBadge').textContent='下次：'+(sched.next_run_label||'待计算');
   const win=sched.window||['06:30','22:00'];
   $('scheduleMetaText').textContent=win[0]+'–'+win[1]+' · '+formatDays(sched.days)+' · 每周 '+(sched.per_week||7)+' 天';
   $('rerollBtn').disabled=!!s.running||!sched.planned_time||pending.has('reroll');
  }

  const kaSw=$('keepAliveSwitch');
  if(!pending.has('keepalive'))kaSw.checked=keepAlive;
  kaSw.disabled=pending.has('keepalive');
  $('keepAliveSummary').textContent=keepAlive?'已开启 · 切后台或按返回键将常驻通知栏保持在线':'已关闭 · 仅在当前页面前台运行，切后台可能被系统暂停';

  const done=Number(s.done)||0,target=Math.max(1,Math.min(7,Number(s.per_week)||7));
  $('weekDone').textContent=done;
  $('weekTargetText').textContent=target;
  $('weekLabel').textContent='本周 '+(s.week||'');
  $('prog').textContent=done>=target?'本周目标已达成，手动运行不受限制':`本周还差 ${target-done} 天达标 · 手动运行不限次数`;
  const progress=$('petalProgress');progress.setAttribute('aria-valuemax',target);progress.setAttribute('aria-valuenow',Math.min(done,target));
  progress.replaceChildren(...Array.from({length:target},(_,i)=>{const span=document.createElement('span');span.className='progress-petal'+(i<done?' filled':'');return span;}));

  document.querySelectorAll('[data-act="probe"],[data-act="reauth"]').forEach(button=>{button.disabled=!!s.running||!!s.checking||pending.has(button.dataset.act);});
  renderAndroidChecklist();
 }catch(error){
  $('stateText').textContent='状态读取失败，请稍后重试';
 }finally{statusBusy=false;}
}

function classifyLogLine(line){
 if(/失败|错误|异常|401|失效|中断/.test(line))return 'error';
 if(/完成|成功|通过/.test(line))return 'ok';
 if(/定时|调度|随机|计划|保活/.test(line))return 'sched';
 if(/开跑|上传点位|轨迹|校区|打卡/.test(line))return 'run';
 return 'info';
}

function renderFilteredLogs(){
 const box=$('log');
 const filtered=allLogLines.filter(line=>{
  if(logFilter==='all')return true;
  const kind=classifyLogLine(line);
  if(logFilter==='error')return kind==='error';
  if(logFilter==='sched')return kind==='sched';
  if(logFilter==='run')return kind==='run'||kind==='ok';
  return true;
 });
 $('logCount').textContent=`${filtered.length} / ${allLogLines.length} 条日志`;
 box.classList.toggle('empty-log',!filtered.length);
 box.replaceChildren();
 if(!filtered.length){
  box.textContent=allLogLines.length?'当前筛选下暂无日志。':'暂无运行日志。';
  return;
 }
 const frag=document.createDocumentFragment();
 for(const line of filtered){
  const span=document.createElement('span');
  const kind=classifyLogLine(line);
  span.className='log-line'+(kind==='error'?' is-error':kind==='ok'?' is-ok':kind==='sched'?' is-sched':'');
  span.textContent=line;
  frag.append(span);
 }
 box.append(frag);
 box.scrollTop=box.scrollHeight;
}

async function loadLog(){
 if(logBusy)return;logBusy=true;
 try{
  const data=await ui.request('/api/log');
  allLogLines=data.lines||[];
  renderFilteredLogs();
 }catch(error){
  $('logCount').textContent='读取失败，可点击刷新重试';
 }finally{logBusy=false;}
}

const groups=[
 ['账号与学校','user-round',['user','password','school_name','school_id'],false],
 ['运动参数','gauge',['min_km','max_km','pace_min','pace_max'],false],
 ['地图服务','map',['map_tile_url','map_road_tile_url','map_search_url'],true],
 ['高级配置','settings-2',[],true]
];

function markConfigDirty(){
 configDirty=true;
 $('configState').textContent='有未保存的修改';
 $('configState').classList.remove('error-text');
}

function setSelectedDays(days){
 const set=new Set((days||[]).map(Number));
 document.querySelectorAll('#weekdayChips .day-chip').forEach(btn=>{
  btn.setAttribute('aria-pressed',String(set.has(Number(btn.dataset.day))));
 });
}

function getSelectedDays(){
 return Array.from(document.querySelectorAll('#weekdayChips .day-chip[aria-pressed="true"]')).map(btn=>Number(btn.dataset.day));
}

function setSelectedQuota(val){
 const num=Math.max(1,Math.min(7,Number(val)||7));
 $('s_per_week').value=String(num);
 document.querySelectorAll('#quotaPicker .quota-btn').forEach(btn=>{
  btn.classList.toggle('active',Number(btn.dataset.quota)===num);
  btn.setAttribute('aria-pressed',String(Number(btn.dataset.quota)===num));
 });
}

async function loadConfig(){
 if(formLoaded){renderAndroidChecklist();return;}
 if(loadingConfig)return loadingConfig;
 loadingConfig=(async()=>{
  const result=await ui.request('/api/config');
  formFields=result.fields||[];
  const cfg=result.cfg||{},values=result.form||{},assigned=new Set();

  $('s_auto_enabled').checked=!!cfg.auto_enabled;
  $('s_keep_alive').checked=cfg.keep_alive!==false;
  const win=Array.isArray(cfg.time_window)&&cfg.time_window.length===2?cfg.time_window:['06:30','22:00'];
  $('s_window_start').value=win[0];
  $('s_window_end').value=win[1];
  setSelectedDays(Array.isArray(cfg.schedule_days)&&cfg.schedule_days.length?cfg.schedule_days:(cfg.allow_weekend===false?[0,1,2,3,4]:[0,1,2,3,4,5,6]));
  setSelectedQuota(cfg.per_week||7);
  renderAndroidChecklist();

  $('configBody').replaceChildren();
  groups.forEach(([title,iconName,keys,collapsible],index)=>{
   const group=document.createElement(collapsible?'details':'section');group.className='settings-group';
   const heading=document.createElement(collapsible?'summary':'h2');
   heading.innerHTML=`<i data-lucide="${iconName}" class="lucide"></i><span>${title}</span>`;
   group.append(heading);
   const grid=document.createElement('div');grid.className='settings-fields';
   formFields.forEach(([key,label])=>{
    if(index<groups.length-1?!keys.includes(key):assigned.has(key))return;
    assigned.add(key);const wrap=document.createElement('div');wrap.className='setting-field';
    const text=document.createElement('label');text.htmlFor='f_'+key;text.textContent=label;
    const inputWrap=document.createElement('div');inputWrap.className='input-wrap';
    const input=document.createElement('input');input.id='f_'+key;input.name=key;input.value=values[key]==null?'':values[key];
    input.type=key==='password'?'password':'text';input.autocomplete=key==='password'?'current-password':key==='user'?'username':'off';
    if(['min_km','max_km','pace_min','pace_max','per_week','lat','lng'].includes(key))input.inputMode='decimal';
    input.addEventListener('input',()=>{markConfigDirty();if(key==='pace_min'||key==='pace_max')updatePaceHint();});
    inputWrap.append(input);
    if(key==='password'){
     input.style.paddingRight='44px';
     const eye=document.createElement('button');eye.type='button';eye.className='pw-toggle';eye.setAttribute('aria-label','显示或隐藏密码');
     eye.innerHTML='<i data-lucide="eye" class="lucide"></i>';
     eye.onclick=()=>{
      const show=input.type==='password';
      input.type=show?'text':'password';
      eye.innerHTML=`<i data-lucide="${show?'eye-off':'eye'}" class="lucide"></i>`;
      ui.renderIcons(eye);
     };
     inputWrap.append(eye);
    }
    wrap.append(text,inputWrap);grid.append(wrap);
   });
   group.append(grid);
   if(title==='运动参数'){
    const note=document.createElement('p');note.id='pacePreviewNote';note.className='pace-preview-note';
    group.append(note);
   }
   $('configBody').append(group);
  });
  updatePaceHint();
  ui.renderIcons($('configBody'));
  formLoaded=true;
 })();
 try{await loadingConfig;}finally{loadingConfig=null;}
}

async function saveConfig(){
 const days=getSelectedDays();
 if(!days.length)throw new Error('请至少选择一个执行星期');
 const start=$('s_window_start').value,end=$('s_window_end').value;
 if(!start||!end||start>end)throw new Error('请填写有效时间段，且开始时间不能晚于结束时间');
 const payload={
  auto_enabled:$('s_auto_enabled').checked,
  keep_alive:$('s_keep_alive').checked,
  time_window:[start,end],
  schedule_days:days,
  per_week:Number($('s_per_week').value)||7,
 };
 formFields.forEach(([key])=>{payload[key]=$('f_'+key).value;});
 try{
  await ui.request('/api/config',payload);
  configDirty=false;
  $('configState').textContent='已保存到本机';
  $('configState').classList.remove('error-text');
  ui.toast('设置已保存');
  await loadStatus();
  const context=await ui.request('/api/map/context');
  $('homeSchool').textContent=context.school_name||'你的日常路线';
 }catch(error){
  $('configState').textContent=error.message;
  $('configState').classList.add('error-text');
  throw error;
 }
}

async function showView(){
 const next=location.hash==='#logs'?'logs':location.hash==='#settings'?'settings':'home';
 currentView=next;
 for(const id of ['home','logs','settings'])$(id+'View').hidden=id!==next;
 $('pageTitle').textContent=next==='home'?'flortrace':next==='logs'?'运行日志':'设置';
 document.title=(next==='home'?'':$('pageTitle').textContent+' · ')+'flortrace';ui.activate(next);
 if(next==='home')await loadCalendar();
 if(next==='logs')await loadLog();
 if(next==='settings'){
  try{await loadConfig();}catch(error){$('configState').textContent='设置读取失败，请刷新重试';ui.toast(error.message);}
 }
 ui.renderIcons();
 window.scrollTo(0,0);
}

let calendarDate=new Date(new Date().getFullYear(),new Date().getMonth(),1),calendarRecords=[],calendarSequence=0;
function dayKey(date){return date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0');}
function showDay(key){
 const records=calendarRecords.filter(record=>record.date===key),box=$('calendarDetail');box.replaceChildren();
 const title=document.createElement('strong');title.textContent=key+(records.length?' · 已完成':' · 暂无本机成功记录');box.append(title);
 for(const record of records.slice().sort((a,b)=>String(a.time).localeCompare(String(b.time))).slice(-1)){const row=document.createElement('span');row.textContent=(record.time||'时间未记录')+'  '+Number(record.km).toFixed(2)+' 公里';box.append(row);}
 document.querySelectorAll('.calendar-day').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.date===key)));
}
async function loadCalendar(){
 const sequence=++calendarSequence,month=dayKey(calendarDate).slice(0,7);$('calendarMonth').textContent=calendarDate.getFullYear()+' 年 '+(calendarDate.getMonth()+1)+' 月';
 $('calendarGrid').setAttribute('aria-busy','true');$('calendarError').hidden=true;
 try{
  const result=await ui.request('/api/history?month='+month);if(sequence!==calendarSequence)return;
  calendarRecords=result.records||[];const grid=$('calendarGrid');grid.replaceChildren();
  const first=new Date(calendarDate.getFullYear(),calendarDate.getMonth(),1),offset=(first.getDay()+6)%7,days=new Date(calendarDate.getFullYear(),calendarDate.getMonth()+1,0).getDate();
  for(let i=0;i<offset;i++){const blank=document.createElement('span');blank.className='calendar-blank';grid.append(blank);}
  for(let day=1;day<=days;day++){
   const key=month+'-'+String(day).padStart(2,'0'),records=calendarRecords.filter(record=>record.date===key),button=document.createElement('button');
   button.type='button';button.className='calendar-day'+(records.length?' completed':'')+(key===dayKey(new Date())?' is-today':'');button.dataset.date=key;button.textContent=day;
   button.setAttribute('aria-label',key+(records.length?'，已完成':'，暂无本机成功记录'));button.setAttribute('aria-pressed','false');button.onclick=()=>showDay(key);grid.append(button);
  }
  showDay(month===dayKey(new Date()).slice(0,7)?dayKey(new Date()):month+'-01');
 }catch(error){if(sequence!==calendarSequence)return;calendarRecords=[];$('calendarGrid').replaceChildren();$('calendarDetail').textContent='记录暂时无法读取。';$('calendarError').textContent='日历读取失败，可切换月份或返回本月重试。';$('calendarError').hidden=false;}
 finally{if(sequence===calendarSequence)$('calendarGrid').setAttribute('aria-busy','false');}
}
$('calendarPrev').onclick=()=>{calendarDate.setMonth(calendarDate.getMonth()-1);loadCalendar();};
$('calendarNext').onclick=()=>{calendarDate.setMonth(calendarDate.getMonth()+1);loadCalendar();};
$('calendarToday').onclick=()=>{calendarDate=new Date(new Date().getFullYear(),new Date().getMonth(),1);loadCalendar();};

$('autoSwitch').addEventListener('change',event=>{
 const on=!!event.target.checked;
 action('toggle',event.target,async()=>{
  const res=await ui.request('/api/toggle',{on});
  if(formLoaded)$('s_auto_enabled').checked=!!res.auto;
  ui.toast(res.auto?'已开启自动定时跑步':'已关闭自动定时跑步');
 });
});

$('keepAliveSwitch').addEventListener('change',event=>{
 const on=!!event.target.checked;
 action('keepalive',event.target,async()=>{
  await ui.request('/api/schedule',{keep_alive:on});
  if(formLoaded)$('s_keep_alive').checked=on;
  ui.toast(on?'已开启切后台保持在线':'已关闭后台保活');
 });
});

document.querySelectorAll('#logFilters .filter-chip').forEach(btn=>{
 btn.addEventListener('click',()=>{
  logFilter=btn.dataset.logFilter||'all';
  document.querySelectorAll('#logFilters .filter-chip').forEach(b=>b.classList.toggle('active',b===btn));
  renderFilteredLogs();
 });
});

['s_auto_enabled','s_keep_alive','s_window_start','s_window_end'].forEach(id=>{
 $(id).addEventListener('change',markConfigDirty);
});
document.querySelectorAll('[data-window-preset]').forEach(btn=>{
 btn.addEventListener('click',()=>{
  const [start,end]=btn.dataset.windowPreset.split('-');
  $('s_window_start').value=start;$('s_window_end').value=end;
  markConfigDirty();
 });
});
document.querySelectorAll('[data-days-preset]').forEach(btn=>{
 btn.addEventListener('click',()=>{
  setSelectedDays(btn.dataset.daysPreset.split(',').map(Number));
  markConfigDirty();
 });
});
document.querySelectorAll('#weekdayChips .day-chip').forEach(btn=>{
 btn.addEventListener('click',()=>{
  const next=btn.getAttribute('aria-pressed')!=='true';
  btn.setAttribute('aria-pressed',String(next));
  markConfigDirty();
 });
});
document.querySelectorAll('#quotaPicker .quota-btn').forEach(btn=>{
 btn.addEventListener('click',()=>{
  setSelectedQuota(btn.dataset.quota);
  markConfigDirty();
 });
});

ui.mount('home');
ui.setNavigationGuard(async()=>{if(!configDirty)return true;const leave=await ui.confirm('设置尚未保存。离开后，未保存的输入将丢失。');if(leave)configDirty=false;return leave;});
document.querySelectorAll('[data-navigation]').forEach(a=>a.addEventListener('click',event=>{event.preventDefault();ui.navigate(a.getAttribute('href'));}));
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-act]');if(!target)return;
 const act=target.dataset.act;
 if(act==='close'){document.querySelectorAll('mdui-dialog').forEach(dialog=>{dialog.open=false;});return;}
 if(act==='background'){androidBridge.moveToBackground();ui.toast('已转入后台保持在线');return;}
 if(act==='req-notif'){androidBridge.requestNotifications();return;}
 if(act==='req-battery'){androidBridge.requestBattery();return;}
 if(act==='refresh-env'){renderAndroidChecklist();ui.toast('已刷新保活状态');return;}
 if(act==='copy-log'){
  const text=allLogLines.join('\n')||'暂无日志';
  (navigator.clipboard?navigator.clipboard.writeText(text):Promise.reject()).then(()=>ui.toast('日志已复制')).catch(()=>ui.toast('当前环境不支持自动复制，请长按选取'));
  return;
 }
 action(act,target,async()=>{
  if(act==='once'){await ui.request('/api/once',{});ui.toast('已提交，可切后台保持在线');}
  if(act==='reroll'){
   const res=await ui.request('/api/schedule',{auto_enabled:true,reroll:true});
   const t=res.schedule&&res.schedule.planned_time;
   ui.toast(t?('已重随今日计划时间：'+t):'今日时间段已过，将在下一个计划日执行');
  }
  if(act==='clear-alert'){
   await ui.request('/api/schedule',{clear_alert:true});
   ui.toast('已清除异常提醒并恢复待机');
  }
  if(act==='probe'||act==='reauth'){
   if(configDirty)throw new Error('请先保存设置，再检查登录');
   if(act==='reauth'&&!await ui.confirm('将重新登录并只读检查，可能使官方云运动旧会话失效。是否继续？',{title:'重新登录并检查',confirmText:'继续检查',cancelText:'取消'}))return;
   await ui.request('/api/probe',act==='reauth'?{reauth:true}:{});ui.toast('正在只读检查，结果显示在日志中');await loadStatus();
  }
  if(act==='diagnostics'){
   const result=await ui.request('/api/diagnostics'),box=$('messageBody');box.replaceChildren();
   const note=document.createElement('span');note.textContent='以下为白名单脱敏诊断，不包含账号、令牌、设备标识或路线。';
   const text=document.createElement('textarea');text.readOnly=true;text.value=JSON.stringify(result,null,2);text.className='diagnostics-copy';text.setAttribute('aria-label','脱敏诊断内容');
   const copy=document.createElement('mdui-button');copy.textContent='复制诊断';copy.onclick=async()=>{try{await navigator.clipboard.writeText(text.value);ui.toast('诊断已复制');}catch(error){text.focus();text.select();ui.toast('请长按复制选中的诊断内容');}};
   box.append(note,text,copy);$('messageDialog').open=true;
  }
  if(act==='doc')await ui.showDoc();
  if(act==='update'){const result=await ui.request('/api/update',{});message(result.msg||'已处理');}
  if(act==='log')await loadLog();
 });
});
$('configForm').addEventListener('submit',event=>{event.preventDefault();if(formLoaded)action('configSave',$('configSave'),saveConfig);});
window.addEventListener('hashchange',showView);
window.addEventListener('beforeunload',event=>{if(configDirty){event.preventDefault();event.returnValue='';}});
document.addEventListener('visibilitychange',()=>{if(!document.hidden){loadStatus();renderAndroidChecklist();}});
(async()=>{
 await Promise.all([customElements.whenDefined('mdui-switch'),customElements.whenDefined('mdui-dialog'),customElements.whenDefined('mdui-navigation-bar')]);
 ui.renderIcons();
 await showView();await loadStatus();
 try{const context=await ui.request('/api/map/context');$('homeSchool').textContent=context.school_name||'你的日常路线';}catch(error){}
 try{await ui.ensureDisclaimer();}catch(error){return;}
 await loadCalendar();
})();
setInterval(()=>{if(!document.hidden)loadStatus();},2000);
setInterval(()=>{if(!document.hidden&&currentView==='logs')loadLog();},8000);
