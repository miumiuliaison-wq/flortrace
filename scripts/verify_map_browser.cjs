/* Local browser acceptance against scripts/map_smoke_server.py --fixture. */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert/strict');

async function main() {
  const url = process.argv[2] || 'http://127.0.0.1:18510/map';
  const output = path.resolve('_runtime/map-browser'); fs.mkdirSync(output, {recursive:true});
  const browser = await chromium.launch({channel:'chrome', headless:true});
  const report = {};
  try {
    for (const mobile of (process.argv.includes('--mobile-only') ? [true] : [false, true])) {
      const context = await browser.newContext({viewport:mobile ? {width:390,height:844}:{width:1440,height:1000},
        isMobile:mobile, hasTouch:mobile, deviceScaleFactor:1});
      const page = await context.newPage(); const errors=[];
      page.on('pageerror', error=>errors.push(error.message));
      await context.request.put(new URL('/api/map/route',url).href,{data:{route:null}});
      await page.goto(url);
      await page.locator('.place-result').first().waitFor();
      assert.equal((await (await context.request.get(new URL('/api/map/route',url).href)).json()).route,null);
      await page.locator('.place-result').first().click();
      await page.locator('#campusConfirmed').check();
      await page.locator('#stepTab1').click();
      await page.locator('#drawRoute').click();
      const map = page.locator('#routeMap'); await map.scrollIntoViewIfNeeded();
      const bounds=await map.boundingBox();
      const points=[[.28,.36],[.7,.36],[.7,.74],[.28,.74]];
      for (const [x,y] of points) {
        const position={x:bounds.x+bounds.width*x,y:bounds.y+bounds.height*y};
        if(mobile) await page.touchscreen.tap(position.x,position.y);
        else await page.mouse.click(position.x,position.y);
      }
      await page.locator('.start-label').click();
      await page.locator('#stepTab2').click();
      await page.locator('#previewRoute').click();
      await page.locator('#previewStats').filter({hasText:'完整圈'}).waitFor();
      await page.locator('#stepTab1').click();
      await page.locator('#deleteVertex').click();
      await map.scrollIntoViewIfNeeded();
      await page.locator('.marker-icon').first().click();
      await page.locator('#nodeCount').filter({hasText:'3 个节点'}).waitFor({state:'attached'});
      await page.locator('#stepTab1').click();
      await page.locator('#undoRoute').click();
      await page.locator('#nodeCount').filter({hasText:'4 个节点'}).waitFor();
      await page.locator('#stepTab2').click();
      await page.locator('#previewRoute').click();
      await page.locator('#previewStats').filter({hasText:'完整圈'}).waitFor();
      await page.locator('#saveRoute').click();
      await page.locator('#saveState').filter({hasText:'已保存'}).waitFor();
      const saved=(await (await context.request.get(new URL('/api/map/route',url).href)).json()).route;
      assert.equal(saved.properties.crs,'WGS84');
      assert.equal(saved.geometry.coordinates.length,5);
      await page.locator('#playRoute').click();
      await page.locator('.runner-dot').waitFor();
      await page.locator('#playRoute').click();
      await page.reload();
      await page.locator('#saveState').filter({hasText:'已恢复'}).waitFor();
      await page.locator('#stepTab0').click();
      await page.locator('#campusName').fill('本地测试操场（编辑名称）');
      assert.equal(await page.locator('#campusConfirmed').isChecked(),false);
      assert.equal(await page.locator('#saveRoute').isDisabled(),true);
      const invalidated = page.waitForResponse(response=>response.url().endsWith('/api/map/route') && response.request().method()==='PUT');
      await page.locator('#campusName').press('Tab');
      await invalidated;
      await page.locator('#campusConfirmed').check();
      await page.locator('#stepTab2').click();
      await page.locator('#saveRoute').click();
      await page.locator('#saveState').filter({hasText:'已保存'}).waitFor();
      await page.locator('#stepTab1').click();
      await page.locator('#editRoute').click();
      await map.scrollIntoViewIfNeeded();
      const handle=page.locator('.marker-icon').first();
      const marker=await handle.boundingBox();
      assert.ok(marker,'Geoman edit handle');
      await page.mouse.move(marker.x+marker.width/2,marker.y+marker.height/2);
      await page.mouse.down(); await page.mouse.move(marker.x+marker.width/2+15,marker.y+marker.height/2+12,{steps:8}); await page.mouse.up();
      assert.equal((await (await context.request.get(new URL('/api/map/route',url).href)).json()).route,null);
      await page.locator('#stepTab1').click();
      await page.locator('#undoRoute').click();
      await page.locator('#stepTab2').click();
      await page.locator('#previewRoute').click();
      await page.locator('#previewStats').filter({hasText:'完整圈'}).waitFor();
      await page.screenshot({path:path.join(output,mobile?'mobile.png':'desktop.png'),fullPage:mobile});
      await page.locator('#stepTab1').click();
      await page.locator('#clearRoute').click();
      assert.equal(await page.locator('#campusConfirmed').isChecked(),false);
      assert.equal(await page.locator('#previewRoute').isDisabled(),true);
      await page.locator('#stepTab0').click();
      await page.locator('#placeQuery').fill('offline search');
      await page.locator('#searchButton').click();
      await page.locator('#mapNotice').filter({hasText:'搜索暂不可用'}).waitFor();
      await page.route('**/tiles/**',route=>route.abort());
      await page.reload();
      await page.locator('#tileError').waitFor({state:'visible'});
      await page.unroute('**/tiles/**');
      await page.locator('#retryTiles').click();
      await page.locator('#tileError').waitFor({state:'hidden'});
      assert.equal(errors.length,0,errors.join('\n'));
      report[mobile?'mobile':'desktop']={selection:true,draw:true,close:true,preview:true,save_reload:true,
        playback:true,edit:true,delete_vertex:true,undo:true,campus_reconfirmation:true,clear_invalidates:true,search_failure:true,tile_failure_recovery:true,console_errors:errors};
      await context.close();
    }
  } finally { await browser.close(); }
  fs.writeFileSync(path.join(output,'results.json'),JSON.stringify(report,null,2));
  console.log(JSON.stringify(report,null,2));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
