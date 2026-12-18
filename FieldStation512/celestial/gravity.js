// Softened two-body integrator. Each grain feels the central mass, never its neighbors.
function gravityLab(panel,visible){
 const c=panel.querySelector('canvas'),g=c.getContext('2d'),slider=panel.querySelector('input')
 const control=panel.querySelector('[data-pause]'),reset=panel.querySelector('[data-reset]')
 const output=panel.querySelector('output')
 const stars=[],colors=['#ffeac8','#ffbb85','#f59273','#8ce6ff','#afa8ff']
 const reduce=matchMedia('(prefers-reduced-motion: reduce)')
 let task=0,paused=reduce.matches,last=0,tilt=.44,yaw=-.25,mass=1,seed=61
 const rand=()=>((seed=seed*16807%2147483647)-1)/2147483646
 function make(star,far){
  const a=rand()*2*Math.PI,r=far?210+rand()*60:49+rand()**1.3*221
  const v=Math.sqrt(1450000/r)*(.91+.13*rand())
  Object.assign(star,{x:r*Math.cos(a),y:r*Math.sin(a),vx:-Math.sin(a)*v,vy:Math.cos(a)*v,z:(rand()-.5)*(6+r*.077),size:.9+rand()*2,color:colors[Math.floor(rand()*(r<135?3:5))]})
  return star
 }
 function populate(){
  seed=61;stars.length=0
  for(let i=0;i<1350;i++)stars.push(make({},false))
 }
 function step(s,dt){
  const r2=s.x*s.x+s.y*s.y
  if(r2<600||r2>310000){make(s,true);return}
  const a=dt*1450000*mass/(r2+180)**1.5
  s.vx-=a*s.x;s.vy-=a*s.y
  s.x+=dt*s.vx;s.y+=dt*s.vy
 }
 function draw(dt){
  if(!g)return
  g.clearRect(0,0,c.width,c.height)
  g.save()
  g.translate(340,254);g.rotate(yaw)
  const halo=g.createRadialGradient(0,0,14,0,0,164)
  halo.addColorStop(0,'#ffcb87ac');halo.addColorStop(.22,'#ff913832');halo.addColorStop(1,'#ff723000')
  g.fillStyle=halo;g.fillRect(-165,-165,330,330)
  for(const r of [92,165,256]){
   g.beginPath();g.ellipse(0,0,r,tilt*r,0,0,Math.PI*2);g.strokeStyle='#b9e5ff32';g.lineWidth=1;g.stroke()
  }
  g.globalCompositeOperation='lighter'
  for(const s of stars){
   const x=s.x,y=s.y
   if(dt)for(let n=0;n<4;n++)step(s,dt*.25)
   g.fillStyle=s.color;g.globalAlpha=.79
   const v=tilt*s.y+s.z
   if(Math.hypot(s.x,s.y)<104&&dt&&Math.abs(s.x-x)<20){
    g.lineWidth=s.size*.64;g.strokeStyle=s.color;g.beginPath();g.moveTo(x,tilt*y+s.z);g.lineTo(s.x,v);g.stroke()
   }else g.fillRect(s.x,v,s.size,s.size)
  }
  g.globalCompositeOperation='source-over';g.globalAlpha=1
  g.beginPath();g.arc(0,0,14+mass*5,0,Math.PI*2);g.fillStyle='#030510';g.fill();g.strokeStyle='#ffe0ac';g.lineWidth=2;g.stroke()
  g.restore()
 }
 function stop(){cancelAnimationFrame(task);last=0;task=0}
 function loop(now){
  if(paused||!visible()||document.hidden){stop();return}
  if(!last||now-last>=32){draw(last?Math.min(.05,(now-last)/1000):0);last=now}
  task=requestAnimationFrame(loop)
 }
 function run(){
  stop();draw(0);control.textContent=paused?'Play':'Pause'
  if(!paused&&visible())task=requestAnimationFrame(loop)
 }
 function adjust(){
  mass=+slider.value;output.textContent=mass.toFixed(2)+' ×';draw(0)
 }
 slider.oninput=adjust
 control.onclick=()=>{paused=!paused;run()}
 reset.onclick=()=>{slider.value='1';tilt=.44;yaw=-.25;populate();adjust()}
 c.onpointerdown=e=>c.setPointerCapture(e.pointerId)
 c.onpointermove=e=>{
  if(!c.hasPointerCapture(e.pointerId))return
  const r=c.getBoundingClientRect()
  yaw=((e.clientX-r.left)/r.width-.5)*Math.PI
  tilt=Math.max(.13,Math.min(.88,(e.clientY-r.top)/r.height))
  draw(0)
 }
 c.onkeydown=e=>{
  if(!e.key.startsWith('Arrow'))return
  e.stopPropagation();e.preventDefault()
  if(e.key==='ArrowLeft'||e.key==='ArrowRight')yaw+=e.key==='ArrowLeft'?-.1:.1
  else tilt=Math.max(.13,Math.min(.88,tilt+(e.key==='ArrowUp'?-.06:.06)))
  draw(0)
 }
 reduce.addEventListener?.('change',()=>{if(reduce.matches){paused=true;run()}})
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();else if(visible())run()})
 populate();adjust()
 return {stop,run}
}
