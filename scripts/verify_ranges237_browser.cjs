/* Fresh install, no task cache: exercise real local fallback, not injected points. */
const {chromium}=require('playwright'),assert=require('assert/strict'),fs=require('fs'),path=require('path');
const base=process.env.BUMO_QA_URL||'http://127.0.0.1:18514',out=path.resolve('_runtime/ui-browser-2.3.7');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true});
 const page=await context.newPage(),errors=[],business=[];page.on('pageerror',e=>errors.push(e.message));
 await context.route('**/*',r=>{
  const url=new URL(r.request().url());
  if(url.hostname!=='127.0.0.1'){
   if(/MapServer\/tile|tile.openstreetmap/.test(url.href))return r.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1cAAAAASUVORK5CYII=','base64')});
   return r.abort();
  }
  if(['/api/once','/api/probe','/api/toggle','/api/map/search'].includes(url.pathname)){business.push(url.pathname);return r.abort();}
  return r.continue();
 });
 try{
  const meta=await(await context.request.get(base+'/api/meta')).json();await page.route('**/api/meta',r=>r.fulfill({json:{...meta,need_disclaimer:false}}));
  const config=await(await context.request.get(base+'/api/config')).json();assert.equal(config.form.user,'');assert.equal(config.form.password,'');
  const data=await(await context.request.get(base+'/api/map/context')).json();assert.equal(data.checkpoint_source,'reference');assert.equal(data.checkpoints.length,6);assert.ok(data.route);
  await page.goto(base+'/map');await page.locator('.checkpoint-range-reference').first().waitFor({state:'attached'});
  assert.equal(await page.locator('.checkpoint-range-reference').count(),6);assert.equal(await page.locator('.checkpoint-label.reference').count(),6);
  assert.ok((await page.locator('#rangeSource').textContent()).includes('非实时'));
  assert.equal(await page.locator('.checkpoint-range-reference').first().evaluate(e=>e.getBoundingClientRect().width>0),true);
  assert.ok(await page.locator('.checkpoint-range-reference').first().getAttribute('stroke-dasharray'));
  await page.locator('#stepTab1').click();await page.screenshot({path:path.join(out,'fresh-offline-ranges.png')});
  await page.locator('#showCheckpointRanges').uncheck();assert.equal(await page.locator('.checkpoint-range-reference').count(),0);
  await page.locator('#showCheckpoints').uncheck();assert.equal(await page.locator('.checkpoint-label').count(),0);assert.equal(await page.locator('#rangeSource').isVisible(),false);
  await page.locator('#showCheckpointRanges').check();assert.equal(await page.locator('.checkpoint-range-reference').count(),6);
  await page.locator('#showCheckpoints').check();await page.locator('.checkpoint-label').nth(2).click();
  await page.locator('.checkpoint-popup').filter({hasText:'参考点 3'}).waitFor();await page.locator('.leaflet-popup-close-button').click();await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});
  await page.locator('.checkpoint-label').first().click();
  await page.locator('.checkpoint-popup').filter({hasText:'参考半径：20 米（非实时任务）'}).waitFor();
  await page.waitForFunction(()=>{const e=document.querySelector('.leaflet-popup');return e&&Number(getComputedStyle(e).opacity)===1;});
  await page.screenshot({path:path.join(out,'reference-popup.png')});
  assert.equal(await page.locator('.checkpoint-label').first().evaluate(e=>e.getBoundingClientRect().width),32);
  assert.equal(await page.locator('.checkpoint-label').first().locator('..').evaluate(e=>e.getBoundingClientRect().width),44);
  await page.locator('.checkpoint-popup button').click();await page.locator('#zoomDetail').filter({hasText:'19'}).waitFor();
  // A valid task cache must replace all reference styling and keep its own radius.
  await page.route('**/api/map/context',r=>r.fulfill({json:{...data,checkpoint_source:'task_cache',checkpoint_note:'本地模拟任务缓存：13 米',checkpoints:[{...data.checkpoints[0],source:'task_cache',radius_m:13}]}}));
  await page.reload();await page.locator('.checkpoint-range-task').waitFor({state:'attached'});
  assert.equal(await page.locator('.checkpoint-range-reference').count(),0);assert.equal(await page.locator('.checkpoint-range-task').count(),1);
  assert.equal(await page.locator('#rangeSource').textContent(),'任务缓存范围');
  await page.locator('.checkpoint-label').click();await page.locator('.checkpoint-popup').filter({hasText:'服务端有效半径：13 米'}).waitFor();
  await page.locator('.leaflet-popup-close-button').click();await page.locator('.leaflet-popup-close-button').waitFor({state:'detached'});
  await page.locator('#toggleSheet').click();await page.locator('#stepTab1').click();await page.locator('#drawRoute').click();
  await page.waitForFunction(()=>document.getElementById('drawRoute').classList.contains('is-active'));
  await page.locator('#toggleSheet').click();await page.locator('#showCheckpoints').uncheck();await page.locator('#toggleSheet').click();
  const map=page.locator('#routeMap');await map.click({position:{x:70,y:180}});assert.equal(await page.locator('#nodeCount').textContent(),'1 个节点');
  assert.deepEqual(errors,[]);assert.deepEqual(business,[]);
  const result={fresh_without_account_or_task_cache_has_six_reference_ranges:true,reference_labels_not_live_rules:true,svg_paths_and_visibility:true,marker_32px_target_44px:true,popup_and_locate:true,valid_task_cache_replaces_reference:true,drawing_not_blocked_by_svg:true,javascript_errors:errors,business_requests:business};
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
 }catch(e){await page.screenshot({path:path.join(out,'failure.png')});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
