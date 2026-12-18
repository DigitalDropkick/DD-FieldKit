const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),{pathToFileURL}=require('url'),path=require('path')
;(async()=>{
 const root=path.resolve(process.argv[2]||'build')
 const b=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/google-chrome',args:['--disable-background-networking','--disable-sync','--no-first-run']})
 try{
  const p=await b.newPage({offline:true,viewport:{width:1160,height:800}}),errors=[]
  p.setDefaultTimeout(5000)
  p.setDefaultNavigationTimeout(90000) // Allow a cold NAS read. Keep action checks at five seconds.
  p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('Network request')})
  p.on('dialog',d=>d.accept())
  const click=s=>p.locator(s).click(),read=s=>p.locator(s).innerText(),pick=(s,v)=>p.selectOption(s,v)
  await p.goto(pathToFileURL(path.join(root,'OPEN-TOOLS.html')).href)
  await click('a[href="INCIDENT.html"]')
  // count() reads immediately. Cold USB and network mounts can still be streaming the inline art.
  await p.waitForURL(pathToFileURL(path.join(root,'INCIDENT.html')).href,{waitUntil:'load'})
  assert.equal(await p.locator('#cards summary').count(),9)
  const width=async n=>{await p.setViewportSize({width:n,height:820});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+n)}
  await width(320);await width(1140)
  let jobs=0
  for(const os of ['win','mac','net']){
   await pick('#platform',os)
   const choices=await p.locator('#scenario option').evaluateAll(set=>set.map(x=>x.value))
   assert.equal(choices.length,os==='net'?1:10)
   for(const scenario of choices){
    await pick('#scenario',scenario)
    const levels=await p.locator('#level option:enabled').evaluateAll(set=>set.map(x=>x.value))
    if(scenario==='remote')assert.deepEqual(levels,['2','3'])
    if(scenario==='evidence')assert.deepEqual(levels,['3'])
    for(const lvl of levels){
     await pick('#level',lvl);await click('#begin')
     const hold=lvl==='3',body=await read('#plan')
     assert.equal(await p.locator('#collector').isVisible(),!hold&&os!=='net'&&scenario!=='lockout')
     assert.equal(body.includes('Approved remediation'),!hold)
     if(hold){assert(!body.includes('Defender'));assert(body.includes('Handoff'))}
     else if(os==='net'){assert(body.includes('Outside')&&body.includes('IPv6')&&body.includes('Inside'))}
     else if(scenario!=='lockout'){assert(body.includes('ClamAV'));assert(body.includes(os==='mac'?'XProtect':'Defender'))}
     jobs++;await click('#reset')
    }
   }
  }
  await pick('#platform','win');await pick('#scenario','remote');await pick('#level','2');await click('#begin')
  await pick('#step-0','Started');await pick('#step-0','Done');await pick('#step-1','Unverified')
  assert.match(await read('#progress'),/2 \/ .*1 exceptions/)
  await click('#next');assert.equal(await p.evaluate(()=>document.activeElement.id),'step-2')
  await width(320);await width(1100)
  if(process.env.PREVIEWS){await p.evaluate(()=>window.scrollTo(0,0));await p.screenshot({path:path.join(process.env.PREVIEWS,'checklist.jpg')})}
  const [download]=await Promise.all([p.waitForEvent('download'),click('#save')])
  const data=JSON.parse(fs.readFileSync(await download.path(),'utf8'))
  assert.equal(data.events.length,3)
  await click('#reset');await click('#setup summary')
  const resume=value=>p.setInputFiles('#load',{name:'fixture.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(value))})
  await resume({...data,level:1});await p.waitForSelector('#error:not(:empty)')
  assert(await p.locator('#active').isHidden());await resume(data);await p.waitForSelector('#active')
  assert.equal(await p.inputValue('#step-1'),'Unverified')
  assert.match(await read('#timeline'),/Started/)
  await p.emulateMedia({media:'print'});assert(await p.locator('#plan .paper').first().isVisible())
  await p.emulateMedia({media:'screen'})
  await p.goto(pathToFileURL(path.join(root,'FIELD-ATLAS.html')).href+'#incident')
  assert.equal(await p.locator('#cards article').count(),17)
  assert.match(await read('#cards'),/ClamAV offline signatures/)
  assert.deepEqual(errors,[]);console.log('PASS',jobs,'case combinations, escalation, scan guidance, offline routing, log, export, invalid import, resume and print')
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
