/* 2.3.1 regression checks. Fixture HTTP only; no production login or run writes. */
const {chromium}=require('playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const base=process.env.BUMO_QA_URL||'http://127.0.0.1:18510';
const output=path.resolve('_runtime/ui-browser-2.3.1');
fs.mkdirSync(output,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const report={},context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 const page=await context.newPage(),errors=[],writes=[];
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/once',route=>{writes.push('once');return route.fulfill({json:{ok:true}});});
 await page.route('**/api/toggle',route=>{writes.push('toggle');return route.fulfill({json:{ok:true}});});
 try{
  const meta=await (await context.request.get(base+'/api/meta')).json();
  await page.route('**/api/meta',route=>route.fulfill({json:{...meta,need_disclaimer:true}}));
  let attempts=0;
  await page.route('**/api/disclaimer/ack',route=>{attempts++;return route.fulfill(attempts===1?{status:503,json:{ok:false,error:'本地模拟：保存失败'}}:{json:{ok:true}});});
  const month=new Date().toISOString().slice(0,7);
  await page.route('**/api/history?*',route=>{
   const requested=new URL(route.request().url()).searchParams.get('month');
   return route.fulfill({json:{month:requested,records:requested===month?[
    {date:month+'-02',time:'08:10:00',km:2.4,record:'qa-a'},
    {date:month+'-02',time:'18:30:00',km:2,record:'qa-b'},
    {date:month+'-05',time:'08:10:00',km:3,record:'qa-c'}]:[]}});
  });
  await page.goto(base+'/');
  await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  assert.equal(await page.locator('#disclaimerOk').evaluate(e=>e.disabled),true);
  await page.locator('#disclaimerChk').check();await page.locator('#disclaimerOk').click();
  await page.locator('#disclaimerError').filter({hasText:'保存失败'}).waitFor();
  assert.equal(await page.locator('#mDisclaimer').evaluate(e=>e.open),true);
  await page.screenshot({path:path.join(output,'mobile-warning.png')});
  await page.locator('#disclaimerOk').click();
  await page.waitForFunction(()=>document.body.dataset.confirmation==='ready');
  assert.equal(attempts,2);report.warning_save_failure_and_retry=true;
  await page.locator('.calendar-day.completed').first().waitFor();
  assert.equal(await page.locator('.calendar-day.completed').count(),2);
  await page.locator('[data-date="'+month+'-02"]').click();
  await page.locator('#calendarDetail').filter({hasText:'已完成'}).waitFor();
  assert.ok((await page.locator('#calendarDetail').textContent()).includes('2.00 公里'));
  assert.ok(!(await page.locator('#calendarDetail').textContent()).includes('2.40 公里'));
  await page.locator('#calendarTitle').scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(output,'mobile-calendar.png')});
  await page.locator('#calendarPrev').click();
  await page.waitForFunction(()=>document.querySelectorAll('.calendar-day.completed').length===0);
  await page.locator('#calendarToday').click();await page.locator('.calendar-day.completed').first().waitFor();
  report.calendar_month_navigation_and_details=true;
  await page.route('**/api/history?*',route=>route.fulfill({status:503,json:{ok:false,error:'本地模拟：记录读取失败'}}));
  await page.locator('#calendarNext').click();await page.locator('#calendarError').waitFor();
  assert.equal(await page.locator('.calendar-day.completed').count(),0);
  report.calendar_failure_clears_stale_marks=true;
  await page.goto(base+'/map');
  await page.waitForFunction(()=>document.getElementById('mDisclaimer')?.open);
  assert.equal(await page.locator('.leaflet-container').count(),0);
  await page.locator('#disclaimerChk').check();await page.locator('#disclaimerOk').click();
  await page.locator('.leaflet-container').waitFor();report.direct_map_warning=true;
  await page.unroute('**/api/meta');
  await page.route('https://**',route=>route.abort());
  await page.goto(base+'/');await page.waitForFunction(()=>document.body.dataset.confirmation==='ready');
  await page.evaluate(()=>document.fonts.ready);
  assert.equal(await page.evaluate(()=>document.fonts.check('32px "Bodoni Moda"')),true);
  assert.equal(await page.locator('.hero-flower').evaluate(e=>e.complete&&e.naturalWidth>0),true);
  await page.setViewportSize({width:360,height:800});await page.evaluate(()=>document.documentElement.style.fontSize='200%');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  const overlap=await page.evaluate(()=>{
   const text=document.querySelector('.hero-copy').getBoundingClientRect(),art=document.querySelector('.hero-flower').getBoundingClientRect();
   return text.right>art.left;
  });
  assert.equal(overlap,false);report.offline_static_font_and_flower=true;report.large_text_hero_no_overlap=true;
  await page.setViewportSize({width:390,height:844});await page.evaluate(()=>document.documentElement.style.fontSize='100%');
  await page.goto(base+'/panel#settings');await page.locator('#f_school_name').waitFor();await page.evaluate(()=>scrollTo(0,0));
  await page.screenshot({path:path.join(output,'mobile-settings-top.png')});
  assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);report.business_writes=0;report.console_errors=errors;
 }finally{await browser.close();}
 fs.writeFileSync(path.join(output,'flortrace-results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
})().catch(error=>{console.error(error);process.exitCode=1;});
