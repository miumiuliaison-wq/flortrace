/* Targeted browser checks; local fixtures, no business actions. */
const {chromium}=require('playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true,reducedMotion:'reduce'});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const base='http://127.0.0.1:18510';
 await page.goto(base+'/');await page.locator('#weekDone').filter({hasText:/\d/}).waitFor();
 await page.evaluate(()=>document.documentElement.style.fontSize='200%');
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 assert.equal(await page.locator('#mobileNav').evaluate(e=>Math.round(e.getBoundingClientRect().width)===innerWidth),true);
 await page.locator('#mobileNav mdui-navigation-bar-item[value="settings"]').click();await page.locator('#f_school_name').waitFor();
 await page.evaluate(()=>document.documentElement.style.fontSize='200%');
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 await page.locator('#f_school_name').focus();await page.locator('#f_school_name').scrollIntoViewIfNeeded();
 await page.setViewportSize({width:360,height:480});await page.locator('#f_school_name').scrollIntoViewIfNeeded();
 const field=await page.locator('#f_school_name').boundingBox(),save=await page.locator('.settings-save').boundingBox();
 assert.ok(field.y>=0 && field.y+field.height<=save.y,'Focused input stays above sticky actions in shortened viewport');
 await page.setViewportSize({width:360,height:800});
 await page.goto(base+'/map');await page.locator('#stepTab0').waitFor();
 await page.evaluate(()=>document.documentElement.style.fontSize='200%');
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 await page.locator('#stepTab1').click();await page.locator('#stepTab1').press('ArrowRight');
 assert.equal(await page.locator('#stepTab2').getAttribute('aria-selected'),'true');
 const focusStyle=await page.locator('#stepTab2').evaluate(e=>({width:getComputedStyle(e).outlineWidth,style:getComputedStyle(e).outlineStyle}));
 assert.notEqual(focusStyle.style,'none');
 await page.evaluate(()=>BumoUI.toast('<img src=x onerror="window.__unsafeToast=true">'));
 assert.equal(await page.locator('mdui-snackbar img').count(),0);
 assert.equal(await page.evaluate(()=>window.__unsafeToast===true),false);
 const dir=path.resolve('_runtime/ui-browser-2.3.1');
 await page.screenshot({path:path.join(dir,'mobile-large-text.png')});
 assert.deepEqual(errors,[]);
 const result={width360:true,text200_percent:true,short_viewport_input_visible:true,keyboard_tabs:true,focus_visible:focusStyle,
 reduced_motion:await page.evaluate(()=>matchMedia('(prefers-reduced-motion: reduce)').matches),toast_plain_text:true,console_errors:errors};
 fs.writeFileSync(path.join(dir,'accessibility.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));await browser.close();
})().catch(error=>{console.error(error);process.exitCode=1;});
