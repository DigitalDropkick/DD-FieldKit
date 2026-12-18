// Headless synthetic clients with a self-signed, loopback-only test endpoint.
const {chromium}=require('playwright'),fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome',args:['--disable-background-networking','--disable-sync']});
 let step='start';
 try{
 const host=await b.newPage({viewport:{width:1050,height:760}});
 const pad=await b.newPage({viewport:{width:820,height:1024},hasTouch:true,isMobile:true,ignoreHTTPSErrors:true});
 const errors=[];
 for(const page of [host,pad]){
 page.setDefaultTimeout(11000);
 page.on('pageerror',()=>errors.push('script'));
 await page.route('**/*',route=>/^https?:\/\/127\.0\.0\.1:/.test(route.request().url())?route.continue():route.abort());
 }
 const capture=async(p,n)=>{if(process.env.FIELD_TEST_PROOF)await p.screenshot({path:process.env.FIELD_TEST_PROOF+'/'+n+'.jpg'})};
 await host.goto(fs.readFileSync(0,'utf8'));
 await host.waitForSelector('#network option',{state:'attached'});await capture(host,'first-flight');
 step='share';
 await host.selectOption('#network','127.0.0.1');
 await host.click('#share');await host.waitForSelector('#qr[src]');const url=await host.innerText('#url');
 assert.match(url,/^https:\/\/127\.0\.0\.1:\d+$/);
 await pad.goto(url);assert.equal((await pad.request.get(url+'/kit/OPEN-TOOLS.html')).status(),403);
 const pair=async(mode)=>{
 await host.click('#enroll');await pad.click('#ask');await host.waitForSelector('.digits');
 assert.equal(await pad.innerText('#digits'),await host.innerText('.digits'));
 await host.getByText(mode,{exact:true}).click();await pad.waitForSelector('#desk')
 };
 step='tools approval';await pair('Allow once');assert(!await pad.isVisible('#machines'));
 step='second device';
 const other=await b.newPage({ignoreHTTPSErrors:true});
 await other.goto(url);assert.equal((await other.request.get(url+'/kit/OPEN-TOOLS.html')).status(),403);await other.close();
 step='library';
 for(const item of ['All tools','Repair','Cyber','Atlas','Radio','Scope','Night shift','Arcade']){
 await pad.getByText(item,{exact:true}).first().click();
 await pad.frameLocator('#frame').locator('body').waitFor();
 await pad.frameLocator('#frame').locator('.skybar').waitFor();
 if(item==='All tools')await capture(pad,'tablet-library');
 await pad.click('#back')
 }
 assert.equal((await pad.request.get(url+'/kit/Tools/Repair/FIELD-GUIDE.txt')).status(),200);
 assert.equal((await pad.request.get(url+'/kit/Fieldstation/fieldstation.json')).status(),404);
 step='revoke';
 await host.click('#revoke');await pad.waitForSelector('#pair');
 assert.equal((await pad.request.get(url+'/kit/OPEN-TOOLS.html')).status(),403);
 step='remember';await pair('Remember device');assert(!await pad.isVisible('#machines'));
 await host.click('#stop');await host.waitForSelector('#intro');await host.click('#share');await host.waitForSelector('#qr[src]');
 assert.equal(await host.innerText('#url'),url);
 step='reconnect';await pad.goto(url);await pad.waitForSelector('#desk');assert(!await pad.isVisible('#machines'));
 if(process.env.FIELD_TEST_SOCKET){
 step='vm approval';await host.click('#guest');await pad.waitForSelector('#start:enabled');
 await pad.selectOption('#choice','live');await pad.fill('#ram','3');await pad.fill('#cpu','1');
 await capture(pad,'tablet-picker');step='vm command';await pad.click('#start');await pad.waitForSelector('#view');
 step='guest display';await pad.click('#view');await pad.getByText('Guest only',{exact:true}).waitFor();
 await pad.waitForSelector('#screen canvas');await pad.waitForTimeout(1100);await capture(pad,'guest');
 step='keyboard';await pad.click('#keys');await pad.fill('#type','a');await pad.click('#escape');
 step='end active display';await host.click('#revoke');await pad.waitForSelector('#pair');assert(!await pad.isVisible('#viewer'));
 }
 step='forget';await host.click('#summary');host.once('dialog',d=>d.accept());await host.getByText('Remove',{exact:true}).click();
 await host.locator('.device').waitFor({state:'detached'});
 await pad.goto(url);await pad.waitForSelector('#ask');assert(!await pad.isVisible('#desk'));
 assert.equal((await pad.request.get(url+'/kit/OPEN-TOOLS.html')).status(),403);
 await host.click('#stop');await host.waitForSelector('#intro');
 step='script errors';assert.deepEqual(errors,[])
 }catch(e){
 if(process.env.FIELD_TEST_PROOF)fs.writeFileSync(process.env.FIELD_TEST_PROOF+'/failure',step+' '+e.name);
 process.exitCode=1
 }finally{await b.close()}
})()
