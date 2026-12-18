const { chromium }=require('playwright');
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),{pathToFileURL}=require('node:url');
const directory=path.resolve(process.argv[2]||'desk');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:true,args:['--disable-background-networking','--disable-sync','--no-first-run']});
 try{
 const manifest=new Set(fs.readFileSync(path.join(directory,'SHA256SUMS'),'utf8').trim().split('\n').map(t=>t.slice(66)));manifest.add('SHA256SUMS');
 for(const width of [1150,375,320]){
 const p=await browser.newPage({viewport:{width,height:820},offline:true});
 p.setDefaultTimeout(4500);
 const errs=[];p.on('pageerror',e=>errs.push(e.message));p.on('request',r=>{if(!r.url().startsWith('file:'))errs.push('external')});
 await p.goto(pathToFileURL(path.join(directory,'REPAIR-DESK.html')).href);
 const nooverflow=async()=>assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 const count=s=>p.locator(s+':visible').count();
 const click=s=>p.locator(s).first().click();
 const search=s=>p.fill('#query',s);
 const paths=await p.locator('a').evaluateAll(a=>a.map(t=>t.getAttribute('href')));
 const local=paths.filter(s=>!s.startsWith('https')&&s!=='#top');
 assert.ok(local.every(s=>manifest.has(s)),local.filter(s=>!manifest.has(s)).join(' '));
 assert.equal([...new Set(local.filter(k=>k.startsWith('ISO/')))].length,40);
 assert.equal([...new Set(local.filter(k=>k.startsWith('Tools/')&&!/\.(tsv|txt)$/.test(k)))].length,79);
 assert.equal(await count('details'),12);assert.match(await p.locator('#local-status').innerText(),/Add your own packages/);await nooverflow();
 await click('summary');await nooverflow();
 await p.evaluate(()=>document.querySelectorAll('details').forEach(d=>d.open=true));await nooverflow();
 await click('button[data-os=Mac]');assert.equal(await count('details'),8);
 await search('dfu');assert.equal(await count('details'),1);
 await click('#reset');await search('DISM');assert.equal(await count('details'),1);
 await click('[data-view=Tools]');await click('#reset');assert.equal(await count('.tool'),79);await nooverflow();
 await click('button[data-os=Windows]');assert.equal(await count('.tool'),40);
 await click('button[data-os=Mac]');assert.equal(await count('.tool'),39);
 await search('onyx');assert.equal(await count('.tool'),6);
 await search('unknownquery');assert.equal(await count('#empty'),1);
 await click('#reset');await click('[data-view=ISOs]');assert.equal(await count('.iso'),41);await nooverflow();
 assert.equal(await p.locator('.hazard a').count(),0);
 await search('windows 11');assert.equal(await count('.iso'),1);
 await click('#reset');await click('[data-view=Tools]');await search('mac-check.sh');
 const [download]=await Promise.all([p.waitForEvent('download'),click('.tool:visible a.download')]);
 assert.equal(download.suggestedFilename(),'Mac-Check.sh');
 assert.ok(fs.readFileSync(await download.path()).equals(fs.readFileSync(path.join(directory,'Tools/Repair/Mac/Mac-Check.sh'))));
 assert.deepEqual(errs,[]);await p.close();
 console.log('PASS offline Chromium, '+width+'px, file links, local download, OS filters, counts, searches, no remote requests or overflow');
 }
 const p=await browser.newPage({javaScriptEnabled:false,offline:true});
 await p.goto(pathToFileURL(path.join(directory,'REPAIR-DESK.html')).href);
 assert.equal(await p.locator('section:visible').count(),3);assert.equal(await p.locator('details:visible').count(),12);
 console.log('PASS JavaScript-disabled fallback');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
