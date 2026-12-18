// Offline typography and composition for BIOS, GRUB, XFCE and small native icons.
// NODE_PATH=<folder containing playwright> node celestial/render.cjs
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path')
const out=path.resolve(__dirname,'../live/project/art')
const img=name=>'data:image/'+(name.endsWith('png')?'png':'jpeg')+';base64,'+fs.readFileSync(path.join(__dirname,name)).toString('base64')
async function render(){
 const browser=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/google-chrome'})
 try{
 const page=await browser.newPage({offline:true})
 async function paint(file,width,height,type,scene){
  await page.setViewportSize({width,height})
  const result=await page.evaluate(async ({width:w,height:h,src,logo,type,png})=>{
   const load=async u=>{const i=new Image();i.src=u;await i.decode();return i}
   const c=document.createElement('canvas');c.width=w;c.height=h
   const g=c.getContext('2d'),mark=await load(logo)
   g.imageSmoothingQuality='high'
   const aqua='#98f6f3',pearl='#f2f8ff',sand='#ffcc95',ink='#030812'
   function line(x,y,x2,y2,color,weight=1){
    g.strokeStyle=color;g.lineWidth=weight;g.beginPath();g.moveTo(x,y);g.lineTo(x2,y2);g.stroke()
   }
   function point(x,y,r,color){g.fillStyle=color;g.beginPath();g.arc(x,y,r,0,Math.PI*2);g.fill()}
   function signature(x,y,s){
    g.save();g.translate(x,y);g.scale(s/256,s/256)
    g.beginPath();g.ellipse(0,0,130,48,-.46,0,2*Math.PI);g.strokeStyle=aqua;g.lineWidth=4;g.stroke()
    point(0,0,101,ink);point(0,0,96,'#f4fbfb')
    g.save();g.beginPath();g.arc(0,0,94,0,2*Math.PI);g.clip()
    g.globalCompositeOperation='multiply';g.drawImage(mark,-80,-81,161,161);g.restore()
    point(108,-62,11,ink);point(108,-62,8,sand);g.restore()
   }
   if(type==='icon')signature(128,128,256)
   else{
    const art=await load(src)
    g.fillStyle=ink;g.fillRect(0,0,w,h)
    const text=(s,x,y,size,spacing,weight,color=pearl,face='Lato')=>{
     g.font=weight+' '+size+'px '+face;g.letterSpacing=spacing+'px';g.fillStyle=color;g.fillText(s,x,y)
    }
    const image=(x,y,wide)=>g.drawImage(art,x,y,wide,wide*art.height/art.width)
    const wash=(x,y,x2,y2,...stops)=>{
     const gradient=g.createLinearGradient(x,y,x2,y2)
     for(const [n,color] of stops)gradient.addColorStop(n,color)
     g.fillStyle=gradient;g.fillRect(0,0,w,h)
    }
    if(type==='banner'||type==='wall'){
     image(0,0,w)
     if(type==='wall'){
      const x=w*.092,y=h*.813
      signature(x,y,74)
      text('FIELDSTATION',x+52,y+3,29,6,800)
      text('DIGITAL DROPKICK',x+54,y+29,14,4,700,aqua)
      for(let i=0;i<81;i++)line(x-32+i*5,y+67,x-32+i*5,y+67-(i%10===0?11:4),i===70?sand:'#dae7ff6b',i===70?4:1)
     }
    }else{
     const ventoy=type==='ventoy',bios=type==='bios'
     const a=ventoy?.267:bios?.198:.296,y=h*a,x=w*.066
     image(0,0,w*1.15)
     wash(0,0,0,h,[0,'#00021100'],[a-.022,'#02081733'],[a,'#030916be'],[a+.17,'#050b1bf4'],[.81,'#030914ed'],[.97,'#071228ee'])
     image(w*.374,y*.49-w*.14,w*.555)
     wash(w*.374,0,w*.929,0,[0,ink],[.25,'#03081255'],[.57,'#00000000'],[.95,'#06091900'],[1,ink])
     wash(0,0,0,h,[0,'#04071941'],[a*.7,'#04081500'],[a,'#060d1ceb'],[a+.1,'#090f20f2'],[.95,'#030710ff'])
     g.save();g.scale(w/1024,w/1024)
     const yy=y*1024/w
     signature(91,yy*.265,53)
     text('DIGITAL DROPKICK',128,yy*.265+5,15,3.5,700,aqua)
     text('FieldStation',61,yy*.707,yy*.384,-2,800)
     text(ventoy?'BOOT LIBRARY':'LIVE   /   1.0',67,yy*.896,14,4.5,700,sand)
     line(65,yy,955,yy,'#46617d')
     line(65,yy,153,yy,aqua,3)
     for(let i=0;i<51;i++)line(957,yy+25+i*8,957-(i%5===0?10:4),yy+25+i*8,'#7db3e056')
     if(!bios){
      line(65,656,955,656,'#40576c')
      text(ventoy?'01   /   VENTOY':'02   /   FIELDSTATION',65,741,13,2,600,'#a5c6db','monospace')
      text('rₛ  =  2GM / c²',799,741,14,1,500,sand,'monospace')
     }
     g.restore()
    }
   }
   return c.toDataURL(png?'image/png':'image/jpeg',.94).split(',')[1]
  },{width,height,type,src:scene&&img(scene+'.jpg'),logo:img('dropkick-guy.png'),png:file.endsWith('.png')})
  fs.writeFileSync(path.join(out,file),Buffer.from(result,'base64'))
 }
 await paint('orbit.png',256,256,'icon')
 await paint('galaxy.jpg',1920,1080,'wall','pelagos')
 await paint('vesper.jpg',1920,1080,'wall','vesper')
 await paint('banner.jpg',1424,801,'banner','pelagos')
 for(const [name,w] of [['boot',800],['bios',640],['ventoy',1024]])await paint(name+'.png',w,w*.75,name,'horizon')
 }finally{await browser.close()}
}
render().catch(e=>{console.error(e);process.exitCode=1})
