// Offline interaction checks. Every attempted POST in the picker is intercepted.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs')
const path=require('node:path'),{pathToFileURL}=require('node:url')
;(async()=>{
 const root=path.resolve(process.argv[2]||'build')
 const browser=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/google-chrome',args:['--disable-background-networking']})
 const stations='OPEN-TOOLS REPAIR-DESK INCIDENT FIELD-ATLAS RADIO SCOPE NIGHT-SHIFT ARCADE'.split(' ')
 const errors=[],posts=[]
 try{
  const p=await browser.newPage({viewport:{width:1240,height:830},reducedMotion:'reduce'})
  p.setDefaultTimeout(3500)
  p.on('pageerror',e=>errors.push(e.message))
  await p.route('**/*',async r=>{
   const req=r.request(),u=req.url()
   if(u.startsWith('file:'))return r.continue()
   if(!u.startsWith('http://localhost:43210/')){errors.push('external request');return r.abort()}
   if(req.method()==='POST'){
    posts.push([u.split('/').pop(),req.postDataJSON()])
    return r.fulfill({json:{opened:true}})
   }
   if(u.endsWith('/state'))return r.fulfill({json:{host:{cpu_threads:12,available_mib:16384,total_mib:20480,max_ram_mib:13312,reserve_mib:4096},live_ready:true,ready:true,hardware_accelerated:true,desktop_available:true}})
   return r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../live/picker/app/ui.html'))})
  })
  const tap=s=>p.locator(s).click()
  const width=async width=>{
   await p.setViewportSize({width,height:780})
   assert(await p.evaluate(()=>[document.documentElement,...document.querySelectorAll('dialog[open]')].every(v=>v.scrollWidth<=innerWidth+1)),'Width '+width)
  }
  const validate=async()=>{
   await tap('.skyview')
   assert.equal(await p.locator('.orbits .planet').count(),8)
   await width(320);await width(768);await width(1280)
   await tap('[data-lab]')
   for(const [i,match] of [/191\.96 km/,/2\.56 s/,/365\.26 days/,/4\.84 years/].entries()){
    await p.locator('.skyfoot .skyplain').nth(i).click()
    assert.match(await p.locator('.skytext output').innerText(),match)
    await width(320);await width(1280)
   }
   await tap('[data-well]')
   assert.equal(await p.locator('[data-pause]').innerText(),'Play')
   await p.locator('.gravity input').fill('2')
   assert.match(await p.locator('.gravity output').innerText(),/2\.00/)
   await tap('[data-reset]');await tap('[data-pause]');await tap('[data-pause]')
   await width(320);await width(1280)
   await p.keyboard.press('Escape')
   assert.equal(await p.locator('dialog[open].orrery').count(),0)
  }
  await p.goto('http://localhost:43210/')
  await tap('#tune-live')
  await p.fill('#ram','4096');await validate()
  assert.equal(await p.inputValue('#ram'),'4096')
  assert.deepEqual(posts,[])
  await tap('.skyview')
  for(const [i,name] of stations.entries()){
   await p.locator('.orbits button').nth(i).click()
   await p.waitForFunction(()=>document.querySelector('.arrival').textContent.startsWith('Opened'))
   assert.deepEqual(posts.at(-1),['library',{page:name+'.html'}])
  }
  assert.equal(posts.length,8)
  for(const [i,name] of stations.entries()){
   await p.goto(pathToFileURL(path.join(root,name+'.html')).href)
   await width(320);await width(1260)
   if(name==='OPEN-TOOLS')await p.fill('#query','disk')
   await validate()
   if(name==='OPEN-TOOLS')assert.equal(await p.inputValue('#query'),'disk')
   await tap('.skyview')
   const next=(i+1)%stations.length
   await p.locator('.planet').nth(next).click()
   await p.waitForURL('**/'+stations[next]+'.html')
   assert.deepEqual(errors,[])
  }
  console.log('PASS eight mapped routes on host and picker, four instruments, gravity controls, 320–1280 px, reduced motion, filters and VM settings retained. No VM actions or external requests.')
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,500),e.stack.split('\n').at(-1));process.exitCode=1})
