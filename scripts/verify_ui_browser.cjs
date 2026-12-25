/* UI acceptance: local fixtures only. Business actions are intercepted. */
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const base=process.env.BUMO_QA_URL || 'http://127.0.0.1:18510';
const output=path.resolve('_runtime/ui-browser-2.3.1');fs.mkdirSync(output,{recursive:true});
const feature={type:'Feature',geometry:{type:'LineString',coordinates:[[117.2,31.77],[117.201,31.77],[117.201,31.771],[117.2,31.771],[117.2,31.77]]},properties:{school_id:'100',school_name:'合肥工业大学',campus:'本地模拟操场',crs:'WGS84',confirmed:true}};
async function capture(page,filename,fullPage=false){
 await page.locator('mdui-snackbar').evaluateAll(items=>items.forEach(item=>{item.open=false;}));
 await page.waitForTimeout(350);await page.screenshot({path:path.join(output,filename),fullPage});
}
async function navigate(page,id,mobile){
 await page.locator(mobile?'#mobileNav mdui-navigation-bar-item[value="'+id+'"]':'.nav-link[data-page="'+id+'"]').click();
 await page.locator('#'+id+'View').waitFor();
}
async function main(){
 const browser=await chromium.launch({channel:'chrome',headless:true}),report={};
 try{
  for(const [name,size,mobile] of [['desktop',{width:1440,height:1000},false],['mobile',{width:390,height:844},true],['narrow',{width:360,height:800},true]]){
   const context=await browser.newContext({viewport:size,isMobile:mobile,hasTouch:mobile,deviceScaleFactor:1});
   const page=await context.newPage(),errors=[],business=[];page.on('pageerror',e=>errors.push(e.message));
   page.on('dialog',dialog=>dialog.accept());
   await page.route('**/api/once',r=>{business.push('once');return r.fulfill({json:{ok:true}});});
   await page.route('**/api/toggle',r=>{business.push('toggle');return r.fulfill({json:{ok:true,auto:false}});});
   await context.request.put(base+'/api/map/route',{data:{route:null}});
   await page.goto(base+'/');
   await page.locator('#weekDone').filter({hasText:'0'}).waitFor();
   await page.waitForFunction(()=>document.body.dataset.confirmation==='ready'||document.getElementById('mDisclaimer')?.open);
   if(await page.locator('#mDisclaimer').count() && await page.locator('#mDisclaimer').evaluate(e=>e.open)){
    await page.locator('#disclaimerChk').check();await page.locator('#disclaimerOk').click();
    await page.waitForFunction(()=>!document.getElementById('mDisclaimer').open);
    await page.waitForTimeout(350);
   }
   assert.equal(await page.locator('#runOnce').evaluate(e=>e.disabled),true);
   assert.equal(await page.locator('#autoSw').count(),0);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   if(mobile)assert.equal(await page.locator('#mobileNav').evaluate(e=>Math.round(e.getBoundingClientRect().width)===innerWidth),true);
   await capture(page,name+'-home.png',!mobile);
   await navigate(page,'settings',mobile);await page.locator('#f_school_name').waitFor();
   const fields=(await (await context.request.get(base+'/api/config')).json()).fields;
   assert.equal(await page.locator('#configBody input').count(),fields.length);
   assert.equal(await page.locator('#f_password').getAttribute('type'),'password');
   assert.equal(await page.locator('details.settings-group').evaluate(e=>e.open),false);
   await page.locator('#f_min_km').fill('2.25');
   await page.route('**/api/config',r=>r.request().method()==='POST'?r.fulfill({status:503,json:{ok:false,error:'模拟保存失败，请重试'}}):r.continue());
   await page.locator('#configSave').click();
   await page.locator('#configState').filter({hasText:'模拟保存失败'}).waitFor();
   assert.equal(await page.locator('#f_min_km').inputValue(),'2.25');
   await page.unroute('**/api/config');
   await page.locator('#configSave').click();await page.locator('#configState').filter({hasText:'已保存到本机'}).waitFor();
   assert.equal((await (await context.request.get(base+'/api/config')).json()).form.min_km,'2.25');
   await capture(page,name+'-settings.png');
   await page.locator('[data-act="doc"]').click();await page.waitForFunction(()=>document.getElementById('mDoc').open);
   await page.locator('#mDoc [data-act="close"]').click();
   await navigate(page,'logs',mobile);await page.locator('#logCount').filter({hasText:'条日志'}).waitFor();
   await page.route('**/api/log',r=>r.fulfill({json:{lines:['本地模拟日志：'+('/a/very-long-path'.repeat(40)),'错误示例：请检查网络后重试。']}}));
   await page.locator('[data-act="log"]').click();await page.locator('#log').filter({hasText:'错误示例'}).waitFor();
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   await capture(page,name+'-logs.png');
   await page.goto(base+'/map');await page.locator('.place-result').first().click();
   await page.locator('#campusConfirmed').check();await page.locator('#stepTab1').click();await page.locator('#drawRoute').click();
   if(mobile)assert.equal(await page.locator('#toggleSheet').getAttribute('aria-expanded'),'false');
   await page.waitForTimeout(200);
   const box=await page.locator('#routeMap').boundingBox();
   for(const [x,y] of [[.32,.47],[.65,.47],[.65,.76],[.32,.76]]){
    if(mobile)await page.touchscreen.tap(box.x+box.width*x,box.y+box.height*y);
    else await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
   }
   await page.locator('.start-label').click();await page.locator('#stepTab2').click();
   await page.locator('#previewRoute').click();await page.locator('#previewStats').filter({hasText:'完整圈'}).waitFor();
   await page.locator('#playRoute').click();await page.locator('.runner-dot').waitFor();await page.locator('#playRoute').click();
   await page.locator('#saveRoute').click();await page.locator('#saveState').filter({hasText:'已保存'}).waitFor();
   await capture(page,name+'-map.png');
   await page.reload();await page.locator('#saveState').filter({hasText:'已恢复'}).waitFor();
   await page.locator('#stepTab1').click();await page.locator('#editRoute').click();
   if(mobile)await page.locator('#toggleSheet').click();
   // Changing to edit mode invalidates the saved route but has no geometry edits yet.
   await page.locator('#undoRoute').click();
   await page.locator('#stepTab0').click();await page.locator('#campusName').fill('本地模拟操场（未保存）');
   await page.locator('#campusName').press('Tab');
   await page.locator('#panelLink').click();await page.waitForFunction(()=>document.getElementById('leaveDialog').open);
   await page.locator('[data-confirm-no]').click();assert.equal(new URL(page.url()).pathname,'/map');
   await page.locator('#panelLink').click();await page.locator('[data-confirm-yes]').click();
   await page.waitForURL('**/panel');await page.locator('#homeView').waitFor();
   // Saved route enables the action; do not contact the production running service.
   await context.request.put(base+'/api/map/route',{data:{route:feature}});
   await page.reload();await page.waitForFunction(()=>!document.getElementById('runOnce').disabled);
   await page.locator('#runOnce').click();assert.deepEqual(business,['once']);
   await page.goto(base+'/panel#logs');await page.locator('#logsView').waitFor();
   await page.goBack();await page.locator('#homeView').waitFor();
   await page.emulateMedia({reducedMotion:'reduce'});
   await page.goto(base+'/');await page.locator('.hero-flower').waitFor();
   await page.route('https://**',r=>r.abort());await page.reload();
   await page.waitForFunction(()=>document.querySelector('.hero-flower').naturalWidth>0);
   assert.deepEqual(errors,[]);
   report[name]={home:true,settings_fields:fields.length,save_failure_retains_inputs:true,save_retry:true,
    password_masked:true,logs_wrap:true,dialogs:true,map_steps:true,sheet_collapse:mobile,draw_preview_save:true,
    route_reload:true,unsaved_navigation_guard:true,run_action_mocked:true,navigation:true,internet_blocked_ui:true,no_horizontal_overflow:true,console_errors:errors};
   await context.close();
  }
 }finally{await browser.close();}
 fs.writeFileSync(path.join(output,'results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
