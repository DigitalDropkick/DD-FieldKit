const {chromium}=require('playwright');
const assert=require('node:assert/strict'), fs=require('fs'), path=require('path'),{pathToFileURL}=require('node:url');
const root=path.resolve(process.argv[2]||'auto');
(async()=>{
 const b=await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:true,args:['--disable-sync','--disable-background-networking']});
 try{
 for(const [platform,touch,modern,expected,count] of [['Win32',0,'Windows','Windows',40],['MacIntel',0,'macOS','Mac',39],['MacIntel',0,'','Mac',39],['MacIntel',5,'','All',79],['Linux x86_64',0,'','All',79],['Win32',4,'','Windows',40]]){
 const p=await b.newPage({viewport:{width:platform==='Win32'?1140:380,height:780},offline:true});const errs=[];
 p.on('pageerror',err=>errs.push(err.message));p.on('request',req=>{if(!req.url().startsWith('file:'))errs.push('network')});
 await p.addInitScript(({platform,touch,modern})=>{for(const [key,val] of Object.entries({platform,maxTouchPoints:touch,userAgentData:modern?{platform:modern}:undefined})) Object.defineProperty(navigator,key,{value:val});},{platform,touch,modern});
 await p.goto(pathToFileURL(path.join(root,'OPEN-TOOLS.html')).href);
 assert.equal(await p.locator('[data-view=Tools]').getAttribute('aria-pressed'),'true');
 assert.equal(await p.locator('button[data-os='+expected+']').getAttribute('aria-pressed'),'true');
 assert.equal(await p.locator('article.tool:visible').count(),count);
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 if(expected!=='All')assert.equal(await p.locator('article.tool:not([data-os="'+expected+'"]):visible').count(),0);

 if(process.argv[2]){
 const local=await p.locator('a').evaluateAll(a=>a.map(t=>t.getAttribute('href')).filter(t=>!t.startsWith('#')&&!t.startsWith('https://')&&!t.startsWith('ISO/')));
 for(const rel of local)assert(fs.statSync(path.join(root,rel)).isFile());
 }
 await p.locator('button[data-os=All]').click();
 assert.equal(await p.locator('article.tool:visible').count(),79);assert.deepEqual(errs,[]);
 await p.close();
 }
 console.log('Passed Chromium for six simulated browser profiles, correct platform default, fallback, filters, all tools, no automatic network requests.');
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
