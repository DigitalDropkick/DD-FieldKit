const {chromium}=require('playwright'),path=require('node:path'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/google-chrome',args:['--disable-background-networking']})
 try{
 for(const host of ['win','mac']){
  const p=await b.newPage({offline:true,viewport:{width:370,height:820}}),errors=[]
  p.on('pageerror',e=>errors.push(e.message));p.on('dialog',async d=>{errors.push('dialog');await d.dismiss()})
  p.on('request',r=>{if(!r.url().startsWith('file:'))errors.push('external')})
  await p.goto(pathToFileURL(path.join(process.argv[2],'DDK-fixture-'+host,'Report.html')).href)
  assert.match(await p.innerText('#body'),/Reported complete/)
  await p.getByText('Differences',{exact:true}).click()
  assert.match(await p.innerText('#body'),/AnyDesk/);assert.match(await p.innerText('#body'),/Missing/)
  await p.fill('#search','unlikely-match');assert.equal(await p.locator('tbody tr').count(),0)
  await p.getByText('Work log',{exact:true}).click();assert.match(await p.innerText('#body'),/Saved SHA-256/)
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  const input=x=>p.setInputFiles('#checklist',{name:'example.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(x))})
  const test={version:1,platform:host,scenario:'remote',level:2,steps:['<img src=x onerror=alert(1)> step'],events:[[new Date().toISOString(),0,'Unverified']],opened:new Date().toISOString()}
  await input(test);await p.getByText(/Unverified operator overlay/).waitFor()
  assert.match(await p.innerText('#body'),/img src=x/);assert.equal(await p.locator('img').count(),0)
  await input({...test,platform:host==='win'?'mac':'win'});await p.getByText(/Cannot use that file/).waitFor()
  assert(!/img src=x/.test(await p.innerText('#body')))
  await p.fill('#facts','Evidence reviewed');await p.evaluate(()=>preparePrint());assert.match(await p.textContent('#notes'),/Evidence reviewed/)
  assert.deepEqual(errors,[]);await p.close();console.log('PASS offline case report, mobile view, changes, action journal and print notes',host)
 }
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
