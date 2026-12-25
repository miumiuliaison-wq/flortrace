/* Manual-mode acceptance against localhost fixtures; all run requests are intercepted. */
const {chromium}=require('playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const base=process.env.BUMO_QA_URL||'http://127.0.0.1:18510',output=path.resolve('_runtime/ui-browser-2.3.1');
const feature={type:'Feature',geometry:{type:'LineString',coordinates:[[117.2,31.77],[117.201,31.77],[117.201,31.771],[117.2,31.771],[117.2,31.77]]},properties:{school_id:'100',school_name:'合肥工业大学',campus:'本地模拟操场',crs:'WGS84',confirmed:true}};
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  await context.request.put(base+'/api/map/route',{data:{route:feature}});
  let running=false,requests=0,reject=false;
  const status=await(await context.request.get(base+'/api/status')).json();
  await page.route('**/api/status',r=>r.fulfill({json:{...status,done:1,today:true,running,route_ready:true}}));
  await page.route('**/api/once',r=>{requests++;if(reject)return r.fulfill({status:503,json:{error:'本地模拟：启动失败，请重试'}});running=true;return r.fulfill({json:{ok:true}});});
  await page.goto(base+'/');await page.waitForFunction(()=>document.body.dataset.confirmation==='ready');
  assert.equal(await page.locator('#autoSw').count(),0);
  assert.equal(await page.locator('#runOnce').evaluate(e=>e.disabled),false);
  await page.locator('#runOnce').click();await page.locator('#runOnce').filter({hasText:'运行中'}).waitFor();
  assert.equal(await page.locator('#runOnce').evaluate(e=>e.disabled),true);assert.equal(requests,1);
  running=false;await page.waitForFunction(()=>!document.getElementById('runOnce').disabled);
  await page.locator('#runOnce').click();assert.equal(requests,2);
  running=false;await page.waitForFunction(()=>!document.getElementById('runOnce').disabled);
  reject=true;await page.locator('#runOnce').click();await page.waitForFunction(()=>document.getElementById('messageDialog').open);
  assert.ok((await page.locator('#messageBody').textContent()).includes('请重试'));
  await page.locator('#messageDialog [data-act="close"]').click();
  await page.goto(base+'/map');await page.locator('#saveState').filter({hasText:'已恢复'}).waitFor();
  await page.locator('#stepTab2').click();await page.locator('#saveRoute').click();
  await page.locator('#saveState').filter({hasText:'已保存'}).waitFor();
  assert.equal(await page.locator('mdui-snackbar[open]').count(),0);
  assert.equal(await page.locator('#saveState').evaluate(e=>e.classList.contains('flower-success')),true);
  await page.screenshot({path:path.join(output,'mobile-map-saved.png')});
  await page.evaluate(()=>BumoUI.toast('测试成功提示'));
  await page.waitForFunction(()=>document.querySelector('mdui-snackbar')?.open);
  await page.waitForFunction(()=>!document.querySelector('mdui-snackbar')?.open,{},{timeout:3000});
  assert.deepEqual(errors,[]);
  const result={manual_after_today_completed:true,button_busy_and_recovery:true,repeat_click_after_completion:true,error_dialog_and_retry:true,run_requests_mocked:requests,route_saved_without_overlay:true,success_toast_two_seconds:true,console_errors:errors};
  fs.writeFileSync(path.join(output,'manual.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
