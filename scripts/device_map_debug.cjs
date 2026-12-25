/* Read-only USB WebView inspection; no account/config payloads or run APIs. */
const {chromium}=require('playwright');
const fs=require('fs');
const path=require('path');
(async()=>{
  const browser=await chromium.connectOverCDP('http://127.0.0.1:19222');
  const page=browser.contexts()[0].pages()[0];
  if(process.argv.includes('--verify-new')) {
    await page.locator('#zoomDetail').waitFor();
    const option=page.locator('.place-result').filter({hasText:'翡翠湖'}).first();
    await option.waitFor({timeout:20000});await option.click();
    await page.locator('#routeMap').scrollIntoViewIfNeeded();
    for(let i=0;i<12;i++){
      if((await page.locator('#zoomDetail').textContent()).includes('22 级'))break;
      await page.locator('.leaflet-control-zoom-in').click();
    }
    await page.locator('#zoomDetail').filter({hasText:'22 级'}).waitFor();
    await page.waitForFunction(()=>[...document.querySelectorAll('.leaflet-tile')].some(i=>i.complete&&i.naturalWidth>0&&i.src.includes('World_Imagery')),{},{timeout:40000});
  }
  if(process.argv.includes('--overview')) {
    for(let i=0;i<8;i++) {
      const text=await page.locator('#zoomDetail').textContent();
      if(text.includes('18 级'))break;
      await page.locator('.leaflet-control-zoom-out').click();
    }
    await page.waitForFunction(()=>[...document.querySelectorAll('.leaflet-tile')].some(i=>i.complete&&i.naturalWidth>0&&i.src.includes('/tile/18/')),{},{timeout:30000});
  }
  const report=await page.evaluate(()=>({url:location.href,title:document.title,
    viewport:[innerWidth,innerHeight],notice:document.getElementById('mapNotice')?.textContent,
    tileError:!document.getElementById('tileError')?.hidden,
    tileImages:[...document.querySelectorAll('.leaflet-tile')].map(i=>({url:i.src,complete:i.complete,width:i.naturalWidth})),
    routeLength:document.getElementById('lapLength')?.textContent,
    zoomDetail:document.getElementById('zoomDetail')?.textContent,
    metricScale:document.querySelector('.leaflet-control-scale-line')?.textContent}));
  const dir=path.resolve('_runtime/device-map-2.1.1');fs.mkdirSync(dir,{recursive:true});
  fs.writeFileSync(path.join(dir,process.argv.includes('--verify-new')?'after.json':process.argv.includes('--overview')?'overview.json':'before.json'),JSON.stringify(report,null,2));
  console.log(JSON.stringify(report,null,2));
  if(process.argv.includes('--probe-imagery')) {
    const places=await page.evaluate(async()=>{
      const r=await fetch('/api/map/search?q='+encodeURIComponent('合肥工业大学')); return r.json();
    });
    console.log(JSON.stringify({places},null,2));
    const place=places.results?.find(p=>p.lat>31&&p.lat<33&&p.lng>116&&p.lng<119);
    if(!place) throw new Error('No verified Hefei search result');
    const z=18, x=Math.floor((place.lng+180)/360*2**z);
    const lat=place.lat*Math.PI/180, y=Math.floor((1-Math.asinh(Math.tan(lat))/Math.PI)/2*2**z);
    const url=`https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}?blankTile=false`;
    const imageResult=await page.evaluate((url)=>new Promise(resolve=>{
      const image=new Image(), timer=setTimeout(()=>resolve({url,status:'timeout'}),12000);
      image.onload=()=>{clearTimeout(timer);resolve({url,status:'loaded',width:image.naturalWidth,height:image.naturalHeight});};
      image.onerror=()=>{clearTimeout(timer);resolve({url,status:'failed'});};image.src=url;
    }),url);
    fs.writeFileSync(path.join(dir,'imagery-probe.json'),JSON.stringify({place,imageResult},null,2));
    console.log(JSON.stringify(imageResult,null,2));
  }
  process.exit(0);
})().catch(e=>{console.error(e);process.exit(1);});
