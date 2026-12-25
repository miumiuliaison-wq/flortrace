'use strict';
const $=id=>document.getElementById(id),ui=window.BumoUI;
let formFields=[],formLoaded=false,loadingConfig=null,configDirty=false,currentView='home',statusBusy=false,logBusy=false;
const pending=new Set();
let historySignature;
let authOperationBusy=false;
function message(text){$('messageBody').textContent=text;$('messageDialog').open=true;}
async function action(key,element,fn){
 if(pending.has(key))return;pending.add(key);if(element)element.disabled=true;
 try{await fn();}catch(error){if(key==='once')message(error.message);else ui.toast(error.message);}
 finally{pending.delete(key);if(element&&key!=='once')element.disabled=authOperationBusy&&['probe','reauth'].includes(key);if(['once','probe','reauth'].includes(key))await loadStatus();}
}
async function loadStatus(){
 if(statusBusy)return;statusBusy=true;
 try{
  const s=await ui.request('/api/status');
  authOperationBusy=!!s.running||!!s.checking;
  const signature=[s.week,s.done,s.today,s.running].join(':');
  if(historySignature!==undefined&&historySignature!==signature&&currentView==='home')loadCalendar();
  historySignature=signature;
  $('ver').textContent=s.version||'—';
  $('runOnce').disabled=!s.route_ready||!!s.running||!!s.checking||s.auth_state==='expired'||pending.has('once');
  $('runOnce').textContent=s.running?'运行中…':'跑一次';
  $('stateText').textContent=s.running?'运行中，请保持应用前台亮屏；进度可在日志查看':s.route_ready?'点击启动一轮，结束后可再次运行':'请先确认校区并保存路线';
  const done=Number(s.done)||0,target=7;
  $('weekDone').textContent=done;$('weekLabel').textContent=s.week||'';
  $('prog').textContent='本周已有 '+done+' 天完成，手动运行不限次数';
  const progress=$('petalProgress');progress.setAttribute('aria-valuemax',target);progress.setAttribute('aria-valuenow',Math.min(done,target));
  progress.replaceChildren(...Array.from({length:Math.min(target,14)},(_,i)=>{const span=document.createElement('span');span.className='progress-petal'+(i<Math.round(Math.min(1,done/target)*Math.min(target,14))?' filled':'');return span;}));
  $('todayText').textContent=s.today?'已完成':'尚未打卡';$('todayDot').classList.toggle('complete',!!s.today);
  $('routeText').textContent=s.route_ready?'已就绪':'待设置';
  $('homeHint').textContent=s.route_ready?'本机完成仅表示接口已接受；官方路线审核请在云运动查看。':'先到路线页找到操场，画一圈并确认保存。';
  const names={not_logged_in:'尚未登录',checking:'正在验证认证',ready:'认证已通过',expired:'登录已失效，请重新登录并检查',error:'检查未完成，请查看日志或脱敏诊断'};
  const phases={'app/lisshtcool':'学校目录','school_catalog':'学校目录','login':'登录','login/appLoginHGD':'登录','login/appLoginCHZU':'登录','login/appLogin':'登录','run/getHomeRunInfo':'任务查询','run/myInfoCrsRunInfo':'今日数据','run/crsReocordInfoList':'记录查询'};
  $('authStatus').textContent=s.checking?'正在检查：'+(phases[s.auth_phase]||'准备中')+'…':names[s.auth_state]||'尚未登录';
  $('reauthHome').hidden=s.auth_state!=='expired';
  if(s.auth_state==='expired')$('stateText').textContent=names.expired;
  if(s.checking)$('stateText').textContent='正在只读检查，完成后可手动运行';
  document.querySelectorAll('[data-act="probe"],[data-act="reauth"]').forEach(button=>{button.disabled=!!s.running||!!s.checking||pending.has(button.dataset.act);});
 }catch(error){$('stateText').textContent='状态读取失败，请稍后重试';}finally{statusBusy=false;}
}
async function loadLog(){
 if(logBusy)return;logBusy=true;
 try{const data=await ui.request('/api/log');$('log').textContent=(data.lines||[]).join('\n')||'暂无运行日志。';$('logCount').textContent=(data.lines||[]).length+' 条日志';$('log').classList.toggle('empty-log',!(data.lines||[]).length);}
 catch(error){$('logCount').textContent='读取失败，可点击刷新重试';}finally{logBusy=false;}
}
const groups=[
 ['账号与学校',['user','password','school_name','school_id']],
 ['运动参数',['min_km','max_km','pace_min','pace_max']],
 ['地图服务',['map_tile_url','map_road_tile_url','map_search_url']],
 ['高级配置',[]]
];
async function loadConfig(){
 if(formLoaded)return;if(loadingConfig)return loadingConfig;
 loadingConfig=(async()=>{
  const result=await ui.request('/api/config');formFields=result.fields||[];const values=result.form||{},assigned=new Set();
  $('configBody').replaceChildren();
  groups.forEach(([title,keys],index)=>{
   const group=document.createElement(index===groups.length-1?'details':'section');group.className='settings-group';
   const heading=document.createElement(index===groups.length-1?'summary':'h2');heading.textContent=title;group.append(heading);
   const grid=document.createElement('div');grid.className='settings-fields';
   formFields.forEach(([key,label])=>{
    if(index<groups.length-1?!keys.includes(key):assigned.has(key))return;
    assigned.add(key);const wrap=document.createElement('div');wrap.className='setting-field';
    const text=document.createElement('label');text.htmlFor='f_'+key;text.textContent=label;
    const input=document.createElement('input');input.id='f_'+key;input.name=key;input.value=values[key]==null?'':values[key];
    input.type=key==='password'?'password':'text';input.autocomplete=key==='password'?'current-password':key==='user'?'username':'off';
    if(['min_km','max_km','pace_min','pace_max','per_week','lat','lng'].includes(key))input.inputMode='decimal';
    input.addEventListener('input',()=>{configDirty=true;$('configState').textContent='有未保存的修改';$('configState').classList.remove('error-text');});
    wrap.append(text,input);grid.append(wrap);
   });group.append(grid);$('configBody').append(group);
  });formLoaded=true;
 })();try{await loadingConfig;}finally{loadingConfig=null;}
}
async function saveConfig(){
 const payload={};formFields.forEach(([key])=>{payload[key]=$('f_'+key).value;});
 try{await ui.request('/api/config',payload);configDirty=false;$('configState').textContent='已保存到本机';$('configState').classList.remove('error-text');ui.toast('设置已保存');await loadStatus();const context=await ui.request('/api/map/context');$('homeSchool').textContent=context.school_name||'你的日常路线';}
 catch(error){$('configState').textContent=error.message;$('configState').classList.add('error-text');throw error;}
}
async function showView(){
 const next=location.hash==='#logs'?'logs':location.hash==='#settings'?'settings':'home';
 currentView=next;
 for(const id of ['home','logs','settings'])$(id+'View').hidden=id!==next;
 $('pageTitle').textContent=next==='home'?'flortrace':next==='logs'?'运行日志':'设置';
 document.title=(next==='home'?'':$('pageTitle').textContent+' · ')+'flortrace';ui.activate(next);
 if(next==='home')await loadCalendar();if(next==='logs')await loadLog();if(next==='settings'){try{await loadConfig();}catch(error){$('configState').textContent='设置读取失败，请刷新重试';ui.toast(error.message);}}
 window.scrollTo(0,0);
}
// A local month view; opening it never signs in to the sports service.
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

ui.mount('home');
ui.setNavigationGuard(async()=>{if(!configDirty)return true;const leave=await ui.confirm('设置尚未保存。离开后，未保存的输入将丢失。');if(leave)configDirty=false;return leave;});
document.querySelectorAll('[data-navigation]').forEach(a=>a.addEventListener('click',event=>{event.preventDefault();ui.navigate(a.getAttribute('href'));}));
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-act]');if(!target)return;
 const act=target.dataset.act;
 if(act==='close'){document.querySelectorAll('mdui-dialog').forEach(dialog=>{dialog.open=false;});return;}
 action(act,target,async()=>{
  if(act==='once'){await ui.request('/api/once',{});ui.toast('已提交，请在日志中查看进度');}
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
(async()=>{
 await Promise.all([customElements.whenDefined('mdui-switch'),customElements.whenDefined('mdui-dialog'),customElements.whenDefined('mdui-navigation-bar')]);
 await showView();await loadStatus();
 try{const context=await ui.request('/api/map/context');$('homeSchool').textContent=context.school_name||'你的日常路线';}catch(error){/* route status remains available */}
 try{await ui.ensureDisclaimer();}catch(error){return;}
 await loadCalendar();
})();
setInterval(()=>{if(!document.hidden)loadStatus();},2000);
setInterval(()=>{if(!document.hidden&&currentView==='logs')loadLog();},8000);
