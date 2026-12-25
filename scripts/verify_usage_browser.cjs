/* Usage guide regression: fixture server only, all business/remote requests blocked. */
const {chromium}=require('playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const base=process.env.BUMO_QA_URL||'http://127.0.0.1:18514';
const output=path.resolve('_runtime/ui-browser-2.3.4');fs.mkdirSync(output,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true});
 const page=await context.newPage(),errors=[],business=[],report={};
 page.on('pageerror',e=>errors.push(e.message));
 await context.route('**/*',route=>{
  const url=new URL(route.request().url());
  if(!['127.0.0.1','localhost'].includes(url.hostname))return route.abort();
  if(['/api/once','/api/probe','/api/toggle'].includes(url.pathname)){business.push(url.pathname);return route.abort();}
  return route.continue();
 });
 try{
  const meta=await (await context.request.get(base+'/api/meta')).json();
  await page.route('**/api/meta',route=>route.fulfill({json:{...meta,need_disclaimer:true}}));
  let attempts=0;
  await page.route('**/api/disclaimer/ack',route=>{attempts++;return route.fulfill(attempts===1?{status:503,json:{ok:false,error:'模拟保存失败'}}:{json:{ok:true}});});
  await page.goto(base+'/');await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  assert.equal(await page.locator('#disclaimerLead').evaluate(e=>getComputedStyle(e).color),'rgb(170, 36, 53)');
  await page.screenshot({path:path.join(output,'mobile-warning.png')});
  await page.locator('#disclaimerDoc').click();await page.waitForFunction(()=>document.getElementById('mDoc')?.open);
  assert.equal(await page.locator('.guide-important-list li').count(),4);
  assert.equal(await page.locator('.guide-important-list li').first().textContent(),'千万不要申诉。');
  assert.equal(await page.locator('.guide-heading img').evaluate(e=>e.complete&&e.naturalWidth>0),true);
  await page.screenshot({path:path.join(output,'mobile-guide.png')});
  await page.locator('#docClose').click();await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  assert.equal(await page.locator('#disclaimerChk').isChecked(),false);assert.equal(attempts,0);
  await page.locator('#disclaimerChk').check();await page.locator('#disclaimerOk').click();
  await page.locator('#disclaimerError').filter({hasText:'保存失败'}).waitFor();
  assert.equal(await page.locator('#mDisclaimer').evaluate(e=>e.open),true);
  await page.locator('#disclaimerOk').click();await page.waitForFunction(()=>document.body.dataset.confirmation==='ready');
  report.warning_guide_not_acknowledged=true;report.ack_failure_retry=true;
  await page.goto(base+'/map');await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  await page.locator('#disclaimerDoc').click();await page.waitForFunction(()=>document.getElementById('mDoc')?.open);
  await page.locator('#docClose').click();await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  report.direct_map_guide=true;
  await page.route('**/api/meta',route=>route.fulfill({json:{...meta,need_disclaimer:false}}));
  await page.goto(base+'/panel#settings');await page.locator('#f_school_name').waitFor();
  await page.locator('.guide-entry').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,'mobile-settings-help.png')});
  await page.locator('.guide-entry [data-act="doc"]').click();await page.waitForFunction(()=>document.getElementById('mDoc')?.open);
  await page.evaluate(()=>document.documentElement.style.fontSize='200%');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  assert.equal(await page.locator('#docBody').evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
  await page.locator('#docClose').click();await page.setViewportSize({width:1280,height:900});
  await page.evaluate(()=>document.documentElement.style.fontSize='100%');
  await page.locator('.guide-entry [data-act="doc"]').click();await page.waitForFunction(()=>document.getElementById('mDoc')?.open);
  await page.screenshot({path:path.join(output,'desktop-guide.png')});
  assert.ok((await page.locator('#docBody').textContent()).includes('miumuiliaison@gmail.com'));
  report.settings_guide=true;report.large_text_no_horizontal_overflow=true;report.offline_flower_and_ui=true;
  await page.goto(base.replace('18514','18515')+'/map');await page.locator('.leaflet-container').waitFor();
  assert.equal(await page.locator('#mDisclaimer').count(),0);report.map_only_isolated=true;
  assert.deepEqual(errors,[]);assert.deepEqual(business,[]);report.javascript_errors=errors;report.business_requests=business;
  fs.writeFileSync(path.join(output,'results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
