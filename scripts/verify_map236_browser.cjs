/* Local fixtures only: no production login, search, run or upload requests. */
const {chromium}=require('playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const base=process.env.BUMO_QA_URL||'http://127.0.0.1:18514';
const out=path.resolve('_runtime/ui-browser-2.3.6');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true});
 const page=await context.newPage(),errors=[],business=[],searches=[];
 const report={};page.on('pageerror',e=>errors.push(e.message));
 await context.route('**/*',route=>{
  const url=new URL(route.request().url());
  if(url.hostname!=='127.0.0.1'){
   if(/MapServer\/tile|tile.openstreetmap/.test(url.href))return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1cAAAAASUVORK5CYII=','base64')});
   return route.abort();
  }
  if(['/api/once','/api/probe','/api/toggle'].includes(url.pathname)){business.push(url.pathname);return route.abort();}
  if(url.pathname==='/api/map/search'){searches.push(url.href);return route.abort();}
  return route.continue();
 });
 const meta=await(await context.request.get(base+'/api/meta')).json();
 await page.route('**/api/meta',r=>r.fulfill({json:{...meta,need_disclaimer:false}}));
 const config=await(await context.request.get(base+'/api/config')).json();
 assert.equal(config.form.school_name,'合肥工业大学');assert.equal(config.form.school_id,'100');
 assert.equal(config.form.user,'');assert.equal(config.form.password,'');
 const initial=await(await context.request.get(base+'/api/map/context')).json();
 assert.equal(initial.route.geometry.coordinates.length,37);assert.ok(Math.abs(initial.route.properties.lap_m-384.3381666)<1e-6);
 const checkpoints=Array.from({length:6},(_,i)=>({lng:117.2005+(i%2)*.00065,lat:31.7755+Math.floor(i/2)*.0004,index:i+1,radius_m:20}));
 await page.route('**/api/map/context',async r=>{const response=await r.fetch();return r.fulfill({json:{...(await response.json()),checkpoints,checkpoint_note:'本地验收点位：半径 20 米，非真实任务查询。'}});});
 const expand=async()=>{if(await page.locator('#routeSheet').evaluate(e=>e.classList.contains('collapsed')))await page.locator('#toggleSheet').click();};
 try{
  await page.goto(base+'/map');await page.locator('#saveState').filter({hasText:'已恢复'}).waitFor();
  assert.equal(await page.locator('#nodeCount').textContent(),'36 个节点');
  assert.equal(await page.locator('#searchForm,#importRoute,#routeBackupText,#exportRoute').count(),0);
  await page.locator('#stepTab0').click();await page.locator('.library-item').first().waitFor();
  assert.equal(await page.locator('.library-item.current').count(),1);
  await page.locator('#routeLibrary').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(out,'mobile-library.png')});
  report.default_route_and_school=true;report.search_and_import_removed=true;
  await page.locator('#stepTab1').click();assert.equal(await page.locator('.checkpoint-label').count(),6);
  await page.locator('.checkpoint-label').first().click();
  await page.locator('.checkpoint-popup').filter({hasText:'服务端有效半径：20 米'}).waitFor();
  assert.equal(await page.locator('#nodeCount').textContent(),'36 个节点');
  await page.waitForFunction(()=>Number(getComputedStyle(document.querySelector('.leaflet-popup')).opacity)===1);
  await page.screenshot({path:path.join(out,'mobile-checkpoint.png')});
  await page.locator('.checkpoint-popup button').click();
  await page.locator('#zoomDetail').filter({hasText:'19'}).waitFor();
  await expand();await page.locator('.leaflet-popup-close-button').click();
  await page.locator('#showCheckpoints').uncheck();assert.equal(await page.locator('.checkpoint-label').count(),0);
  await page.locator('#showCheckpoints').check();assert.equal(await page.locator('.checkpoint-label').count(),6);
  await page.locator('#showCheckpointRanges').uncheck();await page.locator('#showCheckpointRanges').check();
  await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});
  await page.locator('.checkpoint-label').first().locator('..').focus();await page.keyboard.press('Enter');
  await page.locator('.checkpoint-popup').waitFor();await page.locator('.leaflet-popup-close-button').click();
  await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});
  report.checkpoint_click_radius_locate_keyboard_and_visibility=true;
  await expand();await page.locator('#drawRoute').click();await page.waitForFunction(()=>document.getElementById('drawRoute').classList.contains('is-active'));
  const map=page.locator('#routeMap');const bounds=await map.boundingBox();
  for(const [x,y] of [[100,120],[210,120],[210,210],[100,210]])await page.mouse.click(bounds.x+x,bounds.y+y);
  await page.locator('.start-label').click();
  assert.equal(await page.locator('#nodeCount').textContent(),'4 个节点');
  // A deliberate click on a checkpoint while drawing must not become a route vertex.
  await expand();await page.locator('#stepTab2').click();await page.locator('#routeName').fill('应用内新路线');
  await page.locator('#saveRoute').click();await page.locator('#saveState').filter({hasText:'已保存并设为当前路线'}).waitFor();
  await page.reload();await page.locator('#saveState').filter({hasText:'已恢复'}).waitFor();
  assert.equal(await page.locator('#routeName').inputValue(),'应用内新路线');
  await page.locator('#stepTab0').click();assert.equal(await page.locator('.library-item').count(),2);
  await page.locator('.library-item').filter({hasText:'翡翠湖操场·默认路线'}).locator('input').check();
  await page.locator('#loadLibraryRoute').click();await page.locator('#saveState').filter({hasText:'已设为当前路线：翡翠湖操场·默认路线'}).waitFor({state:'attached'});
  assert.equal(await page.locator('#campusConfirmed').isChecked(),true);
  assert.deepEqual((await(await context.request.get(base+'/api/map/route')).json()).route.geometry,initial.route.geometry);
  report.draw_name_save_reload_and_direct_use=true;
  await page.locator('#stepTab1').click();await page.locator('#drawRoute').click();await page.waitForFunction(()=>document.getElementById('drawRoute').classList.contains('is-active'));
  await page.locator('.checkpoint-label').first().click();await page.locator('.checkpoint-popup').waitFor();
  assert.equal(await page.locator('#nodeCount').textContent(),'0 个节点');await page.locator('.leaflet-popup-close-button').click();
  await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});
  const bounds2=await map.boundingBox();await page.mouse.click(bounds2.x+50,bounds2.y+bounds2.height-90);
  assert.equal(await page.locator('#nodeCount').textContent(),'1 个节点');
  await expand();await page.locator('#stepTab0').click();await page.locator('#loadLibraryRoute').click();
  await page.waitForFunction(()=>document.getElementById('leaveDialog').open);
  await page.locator('[data-confirm-no]').click();assert.equal(await page.locator('#nodeCount').textContent(),'1 个节点');
  await page.locator('#loadLibraryRoute').click();await page.waitForFunction(()=>document.getElementById('leaveDialog').open);
  await page.locator('[data-confirm-yes]').click();await page.locator('#saveState').filter({hasText:'已设为当前路线'}).waitFor({state:'attached'});
  report.unsaved_cancel_and_confirm=true;report.checkpoint_does_not_draw_vertex=true;
  await page.evaluate(()=>document.documentElement.style.fontSize='200%');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.evaluate(()=>document.documentElement.style.fontSize='100%');await page.setViewportSize({width:1280,height:900});
  await page.locator('#stepTab1').click();await page.locator('.checkpoint-label').first().click();
  await page.waitForFunction(()=>Number(getComputedStyle(document.querySelector('.leaflet-popup')).opacity)===1);
  await page.screenshot({path:path.join(out,'desktop-checkpoint.png')});
  await page.locator('.leaflet-popup-close-button').click();await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});await page.locator('#stepTab0').click();
  await page.screenshot({path:path.join(out,'desktop-library.png')});
  assert.deepEqual(errors,[]);assert.deepEqual(searches,[]);assert.deepEqual(business,[]);
  report.javascript_errors=errors;report.search_requests=searches;report.business_requests=business;
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
 }catch(error){await page.screenshot({path:path.join(out,'failure.png')});console.error('Page errors:',errors);throw error;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
