'use strict';
window.BumoUI = (() => {
  const iconNames = {home:'home', route:'map-pinned', logs:'scroll-text', settings:'sliders-horizontal'};
  const fallbackShapes = {
    home:'<path d="m3 10 9-7 9 7v10H3Z"/><path d="M9 20v-7h6v7"/>',
    route:'<circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M8 5h7a4 4 0 0 1 0 8H9a3 3 0 0 0 0 6h7"/>',
    logs:'<path d="M5 3h14v18H5Z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    settings:'<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="18" r="2" fill="currentColor"/>'
  };
  const entries = [['home','首页','/panel'],['route','路线','/map'],['logs','日志','/panel#logs'],['settings','设置','/panel#settings']];
  let navigationGuard=null,mounted=false,current='home',navigating=false;

  function renderIcons(root) {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      try {
        window.lucide.createIcons({
          root: root || document,
          attrs: { class: 'lucide', 'stroke-width': 1.85 }
        });
      } catch (_) {}
    }
  }

  function icon(name, slotAttr='') {
    const lucideName = iconNames[name] || name;
    if (window.lucide) {
      return `<i data-lucide="${lucideName}" class="ui-icon"${slotAttr ? ' ' + slotAttr : ''} aria-hidden="true"></i>`;
    }
    return `<svg class="ui-icon"${slotAttr ? ' ' + slotAttr : ''} viewBox="0 0 24 24" aria-hidden="true">${fallbackShapes[name] || fallbackShapes.route}</svg>`;
  }

  async function request(path,body,method) {
    if(document.body.classList.contains('awaiting-confirmation') && ['/api/once','/api/toggle','/api/probe','/api/schedule'].includes(path))throw new Error('请先阅读并确认使用说明');
    const response=await fetch(path,{method:method || (body===undefined?'GET':'POST'),headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
    const data=await response.json();
    if(!response.ok || data.ok===false)throw new Error(data.error || data.msg || '操作未完成，请重试');
    return data;
  }

  async function showDoc(meta) {
    meta=meta || await request('/api/meta');
    let dialog=document.getElementById('mDoc');
    if(!dialog){
      dialog=document.createElement('mdui-dialog');dialog.id='mDoc';dialog.className='ui-dialog guide-dialog';
      dialog.headline='使用说明';dialog.setAttribute('close-on-esc','');dialog.setAttribute('close-on-overlay-click','');
      dialog.innerHTML='<div class="guide-heading"><div><h2 lang="en">A Little Guidance</h2><p>开始之前，读一读。</p></div><img src="/static/floral.svg" alt="" aria-hidden="true"></div><div class="dialog-copy" id="docBody"></div><mdui-button slot="action" id="docClose">返回</mdui-button>';
      document.body.append(dialog);dialog.querySelector('#docClose').onclick=()=>{dialog.open=false;};
    }
    const body=dialog.querySelector('#docBody');body.replaceChildren();
    for(const block of meta.doc.split(/\n\s*\n/)){
      if(block.startsWith('【flortrace'))continue;
      if(block.startsWith('【重要提醒】')){
        const heading=document.createElement('h3');heading.className='guide-important-title';heading.textContent='重要提醒';body.append(heading);
        const list=document.createElement('ol');list.className='guide-important-list';
        block.split('\n').slice(1).forEach(line=>{const item=document.createElement('li');item.textContent=line.replace(/^\d+\.\s*/, '');list.append(item);});body.append(list);
      }else{const paragraph=document.createElement('p');paragraph.textContent=block;body.append(paragraph);}
    }
    return new Promise(resolve=>{dialog.addEventListener('closed',resolve,{once:true});dialog.open=true;});
  }

  let disclaimerCheck;
  async function ensureDisclaimer(mapOnly=false) {
    if(mapOnly){document.body.classList.remove('awaiting-confirmation');document.body.dataset.confirmation='ready';return;}
    if(disclaimerCheck)return disclaimerCheck;
    disclaimerCheck=(async()=>{
      document.body.classList.add('awaiting-confirmation');
      try {
        const meta=await request('/api/meta');
        if(!meta.need_disclaimer){document.body.classList.remove('awaiting-confirmation');document.body.dataset.confirmation='ready';return;}
        let dialog=document.getElementById('mDisclaimer');
        if(!dialog){
          dialog=document.createElement('mdui-dialog');dialog.id='mDisclaimer';dialog.className='ui-dialog';dialog.headline='使用前请阅读';
          dialog.innerHTML='<p class="disclaimer-lead" id="disclaimerLead"></p><mdui-button variant="outlined" id="disclaimerDoc">查看使用说明</mdui-button><div class="dialog-copy" id="disclaimerBody"></div><label class="dialog-check"><input type="checkbox" id="disclaimerChk"><span>我已阅读并理解以上说明</span></label><p id="disclaimerError" class="error-text" role="alert"></p><mdui-button slot="action" id="disclaimerOk" disabled>同意并继续</mdui-button>';
          document.body.append(dialog);
        }
        dialog.querySelector('#disclaimerBody').textContent=meta.disclaimer;
        dialog.querySelector('#disclaimerLead').textContent=meta.disclaimer_lead;
        dialog.querySelector('#disclaimerDoc').onclick=async()=>{dialog.open=false;await showDoc(meta);dialog.open=true;};
        const check=dialog.querySelector('#disclaimerChk'),button=dialog.querySelector('#disclaimerOk');
        check.checked=false;button.disabled=true;
        await new Promise(resolve=>{
          check.onchange=()=>{button.disabled=!check.checked;};
          button.onclick=async()=>{
            if(!check.checked||button.disabled)return;button.disabled=true;check.disabled=true;
            try{await request('/api/disclaimer/ack',{});dialog.open=false;document.body.classList.remove('awaiting-confirmation');document.body.dataset.confirmation='ready';resolve();}
            catch(error){dialog.querySelector('#disclaimerError').textContent='确认保存失败：'+error.message;button.disabled=false;}
            finally{check.disabled=false;}
          };dialog.open=true;
        });
      }catch(error){
        const box=document.getElementById('globalError');if(box){box.hidden=false;box.textContent='使用说明读取失败，请刷新重试。';}
        throw error;
      }
    })();return disclaimerCheck;
  }

  let activeToast;
  function toast(message) {
    if(window.mdui){
      if(activeToast)activeToast.open=false;
      activeToast=mdui.snackbar({message:'',placement:'bottom',autoCloseDelay:2200});
      activeToast.textContent=message;activeToast.classList.add('ui-toast');
    }else{const box=document.getElementById('globalError');if(box){box.textContent=message;box.hidden=false;}}
  }

  function confirm(message,options={}) {
    return new Promise(resolve=>{
      const dialog=document.getElementById('leaveDialog');
      dialog.headline=options.title||'离开路线编辑？';
      dialog.querySelector('[data-confirm-yes]').textContent=options.confirmText||'离开';
      dialog.querySelector('[data-confirm-no]').textContent=options.cancelText||'继续编辑';
      dialog.querySelector('[data-confirm-copy]').textContent=message;
      const finish=value=>{dialog.open=false;resolve(value);};
      dialog.querySelector('[data-confirm-no]').onclick=()=>finish(false);
      dialog.querySelector('[data-confirm-yes]').onclick=()=>finish(true);
      dialog.open=true;
    });
  }

  async function navigate(href) {
    if(navigating)return false;navigating=true;
    try{if(navigationGuard && !(await navigationGuard()))return false;location.href=href;return true;}
    finally{navigating=false;}
  }

  function activate(value) {
    current=value;
    document.querySelectorAll('.nav-link').forEach(a=>{
      const active=a.dataset.page===value;
      a.classList.toggle('active',active);
      if(active)a.setAttribute('aria-current','page');
      else a.removeAttribute('aria-current');
    });
    const nav=document.getElementById('mobileNav');
    if(nav)nav.value=value;
  }

  function mount(value,mapOnly=false) {
    if(mounted){activate(value);renderIcons();return;}
    mounted=true;
    const holder=document.getElementById('shell');
    if(!holder)return;
    holder.innerHTML=`<div id="globalError" class="global-error" role="alert" hidden></div><mdui-dialog id="leaveDialog" class="ui-dialog" headline="离开路线编辑？"><p data-confirm-copy></p><mdui-button slot="action" variant="text" data-confirm-no>继续编辑</mdui-button><mdui-button slot="action" data-confirm-yes>离开</mdui-button></mdui-dialog>`;
    if(mapOnly){document.body.classList.add('map-only');renderIcons();return;}
    holder.insertAdjacentHTML('afterbegin',
      `<nav class="shell-nav" aria-label="主导航">`+
      `<a class="rail-brand" href="/panel"><img src="/static/brand/lily-icon.png" alt=""><span>flortrace</span></a>`+
      `<div class="nav-links">${entries.map(([id,title,href])=>`<a class="nav-link" href="${href}" data-page="${id}">${icon(id)}<span>${title}</span></a>`).join('')}</div>`+
      `<span class="nav-sign" aria-hidden="true">循路而行</span></nav>`+
      `<div class="mobile-navigation"><mdui-layout><mdui-navigation-bar id="mobileNav" label-visibility="labeled" aria-label="主导航">`+
      `${entries.map(([id,title])=>`<mdui-navigation-bar-item value="${id}">${icon(id,'slot="icon"')}<span>${title}</span></mdui-navigation-bar-item>`).join('')}`+
      `</mdui-navigation-bar></mdui-layout></div>`);
    holder.querySelectorAll('a[href]').forEach(a=>a.addEventListener('click',event=>{event.preventDefault();navigate(a.getAttribute('href'));}));
    document.getElementById('mobileNav').addEventListener('change',async event=>{
      const entry=entries.find(e=>e[0]===event.target.value);
      if(entry && !(await navigate(entry[2])))activate(current);
    });
    activate(value);
    renderIcons();
  }

  return {icon,renderIcons,request,showDoc,ensureDisclaimer,toast,confirm,mount,activate,navigate,setNavigationGuard:fn=>{navigationGuard=fn;}};
})();
