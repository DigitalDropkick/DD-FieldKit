const {chromium,webkit}=require('playwright')
const assert=require('node:assert/strict'), {pathToFileURL}=require('node:url')
;(async()=>{
 for(let engine of [chromium]){
 let b=await engine.launch({executablePath:'/usr/bin/google-chrome',headless:true})
 try{
 const page=await b.newPage({viewport:{width:960,height:850},offline:true})
 const errors=[]
 page.on('request',r=>{if(!r.url().startsWith('file:'))errors.push('network')})
 page.on('pageerror',e=>errors.push(e.message))
 await page.goto(pathToFileURL(process.argv[2]||'bundle/NIGHT-SHIFT.html').href)
 const check=await page.evaluate(()=>{
 const tabs=document.querySelectorAll('#tabs button')
 for(const t of tabs)t.click()
 tabs[6].click()
 let timer=0,callback
 Object.defineProperty(performance,'now',{value:()=>timer})
 window.requestAnimationFrame=f=>{callback=f;return 1}
 tabs[6].click()
 function advance(n){while(n--){timer+=10;callback(timer)}}
 function key(code,down){window.dispatchEvent(new KeyboardEvent(down?'keydown':'keyup',{code}))}
 const btn=document.getElementById('launch')
 btn.click();advance(440)
 const missed=document.getElementById('flightStatus').textContent
 btn.click()
 key('ArrowRight',true);advance(130);key('ArrowRight',false)
 key('ArrowLeft',true);advance(130);key('ArrowLeft',false)
 advance(77);key('ArrowUp',true);advance(190);key('ArrowUp',false)
 return [missed,document.getElementById('flightStatus').textContent]
 })
 assert.deepEqual(errors,[])
 assert.match(check[0],/Missed/)
 assert.match(check[1],/Soft landing/)
 console.log(engine.name(),'PASS offline navigation and both missed and successful lunar landing')
 }finally{await b.close()}
 }
})().catch(e=>{console.error(e);process.exitCode=1})
