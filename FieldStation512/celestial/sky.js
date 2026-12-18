// Use one isolated dialog. Never inspect or capture the contents of a repair.
;(()=>{
 const open=document.querySelector('.skyview')
 if(!open||typeof HTMLDialogElement==='undefined'||!HTMLDialogElement.prototype.showModal)return
 open.hidden=false
 __GRAVITY__
 const stations=__STATIONS__
 const picker=open.dataset.host==='picker'
 const guest=open.dataset.host==="guest"
 let current=stations.findIndex(s=>s.file===open.dataset.host)
 const modal=document.createElement('dialog')
 modal.className='orrery'
 modal.setAttribute('aria-label','Star map and Observatory')
 modal.innerHTML=`<div class="starplate"></div>
 <div class="star-map">
  <div class="skyrow">
   <div class="charttabs"><button class="skyplain" data-map>Star map</button><button class="skyplain" data-lab>Observatory</button><button class="skyplain" data-well>Gravity</button></div>
   <button data-close aria-label="Return to the previous screen" autofocus>Return &nbsp; ×</button>
  </div>
  <div class="mapscene">
   <div class="destination"><small></small><h2></h2><p></p><button data-go></button><div class="arrival" role="status"></div></div>
   <div class="orbits" role="group" aria-label="Destinations">
    <svg aria-hidden="true" viewBox="0 0 720 560" fill="none">
     <g stroke="#c2edff" transform="rotate(-19 360 280)">
      <ellipse cx="360" cy="280" rx="168" ry="103" opacity=".49"/>
      <ellipse cx="360" cy="280" rx="292" ry="176" opacity=".34"/>
      <ellipse cx="360" cy="280" rx="330" ry="220" opacity=".65" stroke-dasharray="1 7"/>
      <ellipse cx="360" cy="280" rx="414" ry="236" opacity=".26"/>
     </g>
     <path d="M343 280h34M360 263v34" stroke="#fff4d9" opacity=".8"/>
     <path class="course" stroke="#fbffdc" stroke-dasharray="3 6"/>
    </svg>
   </div>
  </div>
  <div class="gravity" hidden>
   <div><small>Particle lab &nbsp; / &nbsp; 1,350 grains</small>
    <h2>Gravity well</h2>
    <p>Change the central mass. Pull the dust into tighter orbits or let it escape. Drag across the disk to tilt your view.</p>
    <label>Relative mass <output>1 ×</output><input type="range" min=".15" max="3" step=".05" value="1"></label>
    <div class="skynext"><button data-pause>Pause</button><button data-reset>Reset</button></div>
    <div class="skytune">Illustration with Newtonian gravity. Dust is replenished at the edge.</div>
   </div>
   <canvas width="680" height="510" tabindex="0" aria-label="Orbiting dust. Drag or use arrow keys to rotate."></canvas>
  </div>
  <div class="skytext" hidden>
   <small></small><h2></h2><p></p>
   <canvas width="800" height="254" aria-label="Simplified physics diagram"></canvas>
   <label><span></span><input type="range"></label>
   <output aria-live="polite"></output><div class="skytune"></div>
  </div>
  <div class="skyrow skyfoot">
   <div class="charttabs"></div><div class="skynext"><button aria-label="Previous">←</button><button aria-label="Next">→</button></div>
  </div>
 </div>`
 document.body.append(modal)
 const q=s=>modal.querySelector(s),scene=q('.mapscene'),info=q('.skytext'),slider=q('.skytext input'),dest=q('.destination')
 const plate=q('.starplate'),graph=q('.skytext canvas'),ctx=graph.getContext('2d')
 const well=q('.gravity')
 const dust=gravityLab(well,()=>modal.open&&!well.hidden)
 const reduced=matchMedia('(prefers-reduced-motion: reduce)')
 const f=n=>Number(n.toFixed(2)).toLocaleString('en-US')
 // The plates are illustrations. The stated relationships, units and limiting assumptions drive the instruments.
 const labs=[
  ['Horizon','horizon','Black hole','A non-rotating black hole has an event horizon twice as wide when you double its mass. The fine outer ring marks the photon sphere.',1,150,1,65,'Mass','solar masses',m=>f(2.95325*m)+' km horizon radius','rₛ = 2GM / c²    ·    photon sphere at 1.5 rₛ'],
  ['Pelagos','pelagos','Radio link','How long would a reply take if a distant station relayed your call instantly? This assumes a clear path through vacuum.',1,800,1,384,'One-way distance','thousand km',d=>f(2000*d/299792.458)+' s round trip','t = 2d / c    ·    c ≈ 299,792 km/s'],
  ['Vesper','vesper','Orbital mechanics','Move a small planet around a star with the mass of the Sun. A wider circular orbit takes longer to complete.',.1,12,.1,1,'Orbit radius','AU',r=>f(365.256*r**1.5)+' days per orbit','P² ≈ a³    ·    years and astronomical units'],
  ['Bridge','bridge','Special relativity','Imagine crossing 10 light-years at constant speed. The traveler ages more slowly than a clock back home. The painted wormhole is speculative and plays no part in this calculation.',1,99.9,.1,90,'Speed','% of light speed',v=>f(1000/v*Math.sqrt(1-(v/100)**2))+' years aboard · '+f(1000/v)+' at home','Δτ = Δt √(1 − v²/c²)    ·    no acceleration']
 ]
 const palette=['#80efff','#fdc98b','#a396ff','#68f0c7','#ff9b87','#ffdc86','#83c5ff','#ec99e3']
 const coords=[[14,35],[41,11],[75,12],[88,42],[75,72],[47,84],[14,76],[36,53]]
 const dots=stations.map((s,i)=>{
  const b=document.createElement('button'),[x,y]=coords[i]
  b.className='planet';b.style.cssText=`--c:${palette[i]};left:${x}%;top:${y}%;--d:${[39,28,37,24,34,26,30,22][i]}px`
  b.innerHTML='<i aria-hidden="true"></i><span>'+s.label+'</span>'
  b.onfocus=b.onpointerenter=()=>select(i)
  b.onclick=()=>go(i)
  q('.orbits').append(b);return b
 })
 let selected=Math.max(0,current),experiment=0,chart=true,frame=0,openedBy,opening=false
 function select(i){
  selected=i
  const s=stations[i]
  dots.forEach((b,j)=>b.setAttribute('aria-current',String(i===j)))
  dest.querySelector('small').textContent='0'+(i+1)+'  /  '+(i===current?'Current station':'FieldStation')
  dest.querySelector('h2').textContent=s.label
  dest.querySelector('p').textContent=s.hint
  dest.style.setProperty('--c',palette[i])
  q('[data-go]').textContent=(i===current?'Return to ':'Open ')+s.label+'   ↗'
  const [x,y]=coords[i]
  q('.course').setAttribute('d',`M360 280 Q ${x*7.2} 280 ${x*7.2} ${y*5.6}`)
 }
 async function go(i){
  if(opening)return
  if(i===current){modal.close();return}
  if(guest){modal.close();document.querySelectorAll('#nav button')[i]?.click();return}
  const target=stations[i].file+'.html'
  if(!picker){location.assign(target);return}
  opening=true
  q('.arrival').textContent='Opening '+stations[i].label+'…'
  try{
   const r=await fetch('library',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({page:target})})
   if(!r.ok)throw Error()
   q('.arrival').textContent='Opened in your browser. Return here to launch a VM.'
  }catch{q('.arrival').textContent='Open '+target+' on the TUF directly. Check the drive and picker.'}
  finally{opening=false}
 }
 const markers=labs.map(([name],i)=>{
  const b=document.createElement('button')
  b.className='skyplain';b.textContent=name;b.onclick=()=>show(false,i)
  q('.skyfoot .charttabs').append(b);return b
 })
 function show(map,i=experiment){
  dust.stop();well.hidden=true;modal.classList.remove('gravity-mode')
  q('[data-well]').setAttribute('aria-current','false')
  chart=map;experiment=i;scene.hidden=!map;info.hidden=map
  modal.classList.toggle('chart',map)
  q('[data-map]').setAttribute('aria-current',String(map))
  q('[data-lab]').setAttribute('aria-current',String(!map))
  markers.forEach((m,j)=>m.setAttribute('aria-current',String(!map&&i===j)))
  plate.style.setProperty('--plate','var(--'+(map?'bridge':labs[i][1])+')')
  if(map){select(selected);stop();return}
  const [title,,kind,description,min,max,step,value]=labs[i]
  info.querySelector('small').textContent='0'+(i+1)+'  /  '+kind
  info.querySelector('h2').textContent=title
  info.querySelector('p').textContent=description
  Object.assign(slider,{min,max,step,value})
  update()
 }
 function update(){
  const v=Number(slider.value),lab=labs[experiment]
  info.querySelector('label span').textContent=lab[8]+'   ·   '+f(v)+' '+lab[9]
  info.querySelector('output').textContent=lab[10](v)
  info.querySelector('.skytune').textContent=lab[11]
  paint(0);stop();animate()
 }
 let start=0,last=0
 function stop(){cancelAnimationFrame(frame);frame=0;start=0;last=0}
 function animate(){
  if(reduced.matches||!modal.open||chart||document.hidden)return
  const draw=t=>{
   if(!start)start=t
   if(t-last>40){paint((t-start)/1000);last=t}
   if(t-start<4200)frame=requestAnimationFrame(draw)
  }
  frame=requestAnimationFrame(draw)
 }
 function paint(t){
  const v=Number(slider.value),g=ctx,blue='#82ecff',gold='#ffc488',pale='#f7fafc'
  if(!g)return
  g.clearRect(0,0,800,254)
  const circle=(x,y,r,c,fill=false)=>{
   g.beginPath();g.arc(x,y,r,0,Math.PI*2);g.fillStyle=g.strokeStyle=c;g.lineWidth=2
   if(fill)g.fill();else g.stroke()
  }
  const line=(x,y,u,z,c,w=2)=>{g.lineWidth=w;g.strokeStyle=c;g.beginPath();g.moveTo(x,y);g.lineTo(u,z);g.stroke()}
  for(let i=0;i<80;i++)line(i*10,240,i*10,i%5?234:225,'#93bbd970')
  if(experiment===0){
   const r=68*v/150
   line(25,127,775,127,'#627f99')
   circle(400,127,r*1.5,blue);circle(400,127,r,'#000',true);circle(400,127,r,gold)
   circle(400+Math.cos(t*2)*1.5*r,127+Math.sin(t*2)*1.5*r,5,pale,true)
   for(let i=0;i<2;i++){
    g.beginPath();g.moveTo(25,127+(i?1:-1)*85)
    g.bezierCurveTo(390,127+(i?1:-1)*85,430,127+(i?1:-1)*85,775,127+(i?1:-1)*(85-r*3))
    g.strokeStyle='#ffc188ba';g.lineWidth=2;g.stroke()
   }
  }else if(experiment===1){
   const x=65+v*.83
   line(65,127,x,127,blue);circle(65,127,23,blue,true);circle(x,127,15,gold,true)
   const f=1-Math.abs(1-((t+.4)/(v*2000/299792.458)*2)%2)
   circle(65+(x-65)*f,127,8,pale,true)
  }else if(experiment===2){
   const r=22+v*26,a=(.8+t*Math.min(6,2/v**1.5))
   g.strokeStyle=blue;g.beginPath();g.ellipse(400,122,r,r*.29,-.12,0,Math.PI*2);g.stroke()
   circle(400,122,14,gold,true)
   g.save();g.translate(400,122);g.rotate(-.12);circle(r*Math.cos(a),r*.29*Math.sin(a),8,blue,true);g.restore()
  }else{
   for(const [x,c,rate] of [[240,blue,Math.sqrt(1-(v/100)**2)],[560,gold,1]]){
    circle(x,122,88,c);line(x,122,x+73*Math.sin((t+1)*rate*2),122-73*Math.cos((t+1)*rate*2),c,5)
    circle(x,122,7,pale,true)
   }
  }
 }
 q('[data-well]').onclick=()=>{
  show(true);scene.hidden=true;well.hidden=false
  q('[data-map]').setAttribute('aria-current','false')
  q('[data-well]').setAttribute('aria-current','true')
  modal.classList.add('gravity-mode')
  dust.run()
 }
 const cycle=d=>{if(!well.hidden)show(false);else if(chart){select((selected+d+dots.length)%dots.length);dots[selected].focus()}else show(false,(experiment+d+labs.length)%labs.length)}
 q('[data-close]').onclick=()=>modal.close()
 q('[data-map]').onclick=()=>show(true);q('[data-lab]').onclick=()=>show(false)
 q('.skyfoot .skynext button').onclick=()=>cycle(-1);q('.skyfoot .skynext button:last-child').onclick=()=>cycle(1)
 slider.oninput=update
 modal.addEventListener('keydown',e=>{
  e.stopPropagation()
  if(e.target===slider||e.metaKey||e.altKey||e.ctrlKey)return
  if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();cycle(e.key==='ArrowLeft'?-1:1)}
 })
 const launch=(e,map=true)=>{
  if(guest){
   current=[...document.querySelectorAll('#nav button')].findIndex(b=>b.getAttribute('aria-current')==='true')
   selected=Math.max(0,current)
  }
  openedBy=e.currentTarget
  q('.arrival').textContent=''
  modal.showModal();modal.scrollTop=0;show(map)
 }
 open.onclick=e=>launch(e)
 document.querySelectorAll('[data-observatory]').forEach(b=>b.onclick=e=>launch(e,false))
 modal.onclose=()=>{stop();dust.stop();openedBy?.focus({preventScroll:true})}
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()})
 reduced.addEventListener?.('change',stop)
})()
