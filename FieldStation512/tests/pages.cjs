const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),{pathToFileURL}=require('url'),path=require('path')
;(async()=>{
const root=path.resolve(process.argv[2]||'build'),b=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/google-chrome',args:['--disable-background-networking','--disable-sync','--no-first-run']})
try{
 const p=await b.newPage({offline:true,viewport:{width:1240,height:830}}),bad=[]
 p.on('pageerror',e=>bad.push(e.message));p.on('request',r=>{if(/^https?:/.test(r.url()))bad.push('Network request')})
 const open=async n=>{await p.goto(pathToFileURL(path.join(root,n+'.html')).href);await p.waitForTimeout(75);assert.deepEqual(bad,[])}
 const text=s=>p.locator(s).innerText(),tap=s=>p.locator(s).click()
 await open('SCOPE')
 assert.match(await text('#peak'),/128,000 Hz/)
 const set=async(name,buf,id='#file')=>p.setInputFiles(id,{name,mimeType:'application/octet-stream',buffer:buf})
 const run=async()=>{await tap('#run');await p.waitForFunction(()=>!document.querySelector('#run').disabled)}
 for(const [name,width] of [['cu8',1],['cs16',2],['cf32',4]]){
  let buf=Buffer.alloc(width*2*4096)
  for(let j=0;j<4096;j++)for(let k=0;k<2;k++){
   let a=-64*j*2*Math.PI/1024,v=.5*(k?Math.sin(a):Math.cos(a)),i=(j*2+k)*width
   if(width===1)buf[i]=Math.round(127.5+v*128);else if(width===2)buf.writeInt16LE(Math.round(v*32768),i);else buf.writeFloatLE(v,i)
  }
  await set('tone.'+name,buf);await p.fill('#rate','1024000');await p.fill('#center','162400000');await run();assert.match(await text('#peak'),/162,336,000 Hz.*-6\.\d dBFS/)
  if(width===4){
   await set('tone.sigmf-data',buf)
   let meta={global:{'core:datatype':'cf32_le','core:sample_rate':1024000},captures:[{'core:sample_start':0,'core:frequency':100000000}]}
   await set('tone.sigmf-meta',Buffer.from(JSON.stringify(meta)),'#meta');await run();assert.match(await text('#peak'),/99,936,000 Hz/)
   meta.captures.push({});await set('tone.sigmf-meta',Buffer.from(JSON.stringify(meta)),'#meta');await run();assert.match(await text('#status'),/single-capture/);assert(await p.isDisabled('#save'))
  }
 }
 let w=Buffer.alloc(44+4096)
 w.write('RIFF');w.writeUInt32LE(w.length-8,4);w.write('WAVEfmt ',8);w.writeUInt32LE(16,16);w.writeUInt16LE(1,20);w.writeUInt16LE(1,22);w.writeUInt32LE(8192,24);w.writeUInt32LE(16384,28);w.writeUInt16LE(2,32);w.writeUInt16LE(16,34);w.write('data',36);w.writeUInt32LE(4096,40)
 for(let j=0;j<2048;j++)w.writeInt16LE(Math.round(16384*Math.sin(j*2*Math.PI/8)),44+2*j)
 await set('tone.wav',w);await run();assert.match(await text('#peak'),/1,024 Hz.*-6\.0 dBFS/)
 await set('bad.wav',w.subarray(0,100));await run();assert.match(await text('#status'),/Truncated/)
 await set('test.csv',Buffer.from('2026-12-18,00:00,1000,1300,100,9,-20,-12,-24\n2026-12-18,00:01,1000,1300,100,9,-21,-14,-9\n2026-12-18,00:02,2000,2300,100,9,-5,-1,-4'));await run()
 assert.match(await text('#peak'),/1,200 Hz.*-9\.0/);assert.match(await text('#status'),/1 rows skipped/)
 const [dl]=await Promise.all([p.waitForEvent('download'),tap('#save')]);assert.match(fs.readFileSync(await dl.path(),'utf-8'),/1200,-9.0000/)
 console.log('PASS raw CU8, CS16, CF32, SigMF, WAV, rtl_power, malformed files, peak export')
 await open('RADIO')
 for(const [query,title] of [['range test','Range Test'],['SigMF file input','sigmffileinput'],['KIH41','Lexington'],['solar m6','M6']]){
  await p.fill('#q',query);assert.match((await text('#list')).toLowerCase(),new RegExp(title.toLowerCase()))
 }
 await tap('button:has-text("Mobile RAK")');assert.equal((await text('#id')).trim().split(' ').at(-1),'field:4')
 assert.match(await p.locator('#math').textContent(),/46\.2 cm/)
 console.log('PASS radio index, gear cards and calculations')
 await open('ARCADE')
 for(let i=0;i<3;i++){
  await p.locator('nav button').nth(i).click();await tap('#play');await p.waitForTimeout(180)
  assert.equal(await p.evaluate(()=>state),'play');assert.equal(await p.evaluate(()=>mode),i)
  if(i===2){await p.evaluate(()=>{angle=target;pulse()});assert.equal(await p.evaluate(()=>score),3)}
  await p.keyboard.press('Enter');assert.equal(await p.evaluate(()=>state),'paused')
 }
 console.log('PASS three arcade modes, controls and pause')
 for(const name of ['RADIO','SCOPE','ARCADE','FIELD-ATLAS','INCIDENT']){
  if(!fs.existsSync(path.join(root,name+'.html')))continue
  await open(name)
  if(name==='FIELD-ATLAS'){await p.fill('#q','sdrangel');assert.match(await text('#cards'),/SDRangel/);await p.fill('#q','');await tap('[data-filter="Books"]');assert.equal(await p.locator('#cards article').count(),52)}
  for(const width of [360,820,1270]){
   await p.setViewportSize({width,height:780});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name+width)
   if(process.env.PREVIEWS)await p.screenshot({path:path.join(process.env.PREVIEWS,name+'-'+width+'.jpg')})
  }
 }
 assert.deepEqual(bad,[]);console.log('PASS local-only pages, phone/tablet/desktop widths')
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
