const {chromium}=require('playwright');
const assert=require('assert/strict');
const fs=require('fs');
const path=require('path');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:393,height:796},isMobile:true,hasTouch:true});
  const page=await context.newPage(), errors=[], zoomRequests=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{const m=r.url().match(/\/tiles\/(\d+)\//);if(m)zoomRequests.push(Number(m[1]));});
  await context.request.put('http://127.0.0.1:18510/api/map/route',{data:{route:null}});
  await page.goto('http://127.0.0.1:18510/map');
  await page.locator('.place-result').first().click();
  await page.locator('#routeMap').scrollIntoViewIfNeeded();
  await page.route('**/tiles/19/**',r=>r.fulfill({status:404,body:'missing high-resolution tile'}));
  for(let i=0;i<8;i++){
    if((await page.locator('#zoomDetail').textContent()).includes('22 级'))break;
    await page.locator('.leaflet-control-zoom-in').click();
  }
  await page.locator('#zoomDetail').filter({hasText:'22 级'}).waitFor();
  await page.waitForFunction(()=>[...document.querySelectorAll('.leaflet-tile')].some(i=>i.complete&&i.naturalWidth>0&&i.src.includes('/tiles/18/')));
  assert.ok(zoomRequests.every(z=>z<=19));
  assert.ok(await page.locator('.leaflet-control-scale-line').count());
  await page.locator('#tileError').waitFor({state:'visible'});
  assert.match(await page.locator('#tileErrorText').textContent(),/回退/);
  assert.match(await page.locator('#zoomDetail').textContent(),/19级底图放大/);
  await page.unroute('**/tiles/19/**');
  let failedOne=false;
  await page.route('**/tiles/**',r=>{
    if(!failedOne){failedOne=true;r.abort();}else r.continue();
  });
  await page.locator('#retryTiles').click();
  // A single failed tile is allowed to use its parent; successful peers do not hide that warning.
  await page.locator('#tileError').waitFor({state:'visible'});
  await page.unroute('**/tiles/**');
  await page.locator('#retryTiles').click();
  await page.locator('#tileError').waitFor({state:'hidden'});
  await page.getByLabel('道路地图',{exact:true}).check();
  await page.locator('#zoomDetail').filter({hasText:'道路地图'}).waitFor();
  await page.getByLabel('卫星影像',{exact:true}).check();
  await page.locator('#zoomDetail').filter({hasText:'卫星影像'}).waitFor();
  assert.deepEqual(errors,[]);
  const directory=path.resolve('_runtime/map-browser-2.3.1');fs.mkdirSync(directory,{recursive:true});
  await page.screenshot({path:path.join(directory,'zoom22.png')});
  const result={zoom22:true,no_native_requests_above19:true,parent_fallback:true,partial_failure_visible:true,
    retry_recovery:true,metric_scale:true,layer_switch:true,console_errors:errors};
  fs.writeFileSync(path.join(directory,'imagery-results.json'),JSON.stringify(result,null,2));
  console.log(JSON.stringify(result,null,2));await browser.close();
})().catch(e=>{console.error(e);process.exit(1);});
