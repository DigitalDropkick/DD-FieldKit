"""Compose the offline frame from checked-in artwork. Keep local pages self-contained."""
import base64,json,re
from functools import lru_cache
from pathlib import Path

root=Path(__file__).resolve().parents[1]
art=root/'celestial'
stations=[
 dict(file='OPEN-TOOLS',label='Tools',hint='Windows and Mac utilities. Filter packages for the computer on your bench.'),
 dict(file='REPAIR-DESK',label='Repair',hint='Start with a symptom, follow the repair guides or browse 41 boot images.'),
 dict(file='INCIDENT',label='Cyber',hint='Choose a platform, scenario and incident level. Keep a trail of what you checked.'),
 dict(file='FIELD-ATLAS',label='Atlas',hint='Explore the offline library, field references, OS images and companion software.'),
 dict(file='RADIO',label='Radio',hint='Find radio manuals, Meshtastic field cards and antenna calculations.'),
 dict(file='SCOPE',label='Signal',hint='Inspect saved IQ and audio samples or try a synthetic recording.'),
 dict(file='NIGHT-SHIFT',label='Bench',hint='Test displays, sound, input, camera and more on the host.'),
 dict(file='ARCADE',label='Arcade',hint='A short break with Night Signals. Three local games, no internet needed.')]
scenes=['horizon','pelagos','vesper','bridge']
groups=['horizon','pelagos','bridge','pelagos','vesper','bridge','vesper','horizon']
codes=['Host utilities','Service guides','Incident response','Offline library','Field communications','Spectrum analysis','Hardware tests','Night Signals']
withmark='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="12" cy="12" r="4"/><ellipse cx="12" cy="12" rx="12" ry="5" transform="rotate(-34 12 12)"/><path d="M5 2v6M2 5h6m11 11v6m-3-3h6"/></svg>'
def encode(f):
    return base64.b64encode(f.read_bytes()).decode('ascii')
@lru_cache
def rules():
    s=(art/'sky.css').read_text()
    for n in scenes:
        s=s.replace('@'+n+'@',encode(art/(n+'.jpg')))
    return s
def brand():
    return '<img width="48" height="48" alt="" src="data:image/png;base64,'+encode(root/'live/project/art/orbit.png')+'">'
def frame(page):
    links=''
    if page!='picker':
        links='<div class="routes">'+''.join('<a href="'+s['file']+'.html"'+(' aria-current="page"' if s['file']==page else '')+'>'+s['label']+'</a>' for s in stations)+'</div>'
    return ('<div class="skybar" role="navigation" aria-label="FieldStation"><div class="identity">'+brand()+
        '<div>FieldStation<em>Digital Dropkick</em></div></div>'+links+
        '<button type="button" class="skyview" data-host="'+page+'" hidden>'+withmark+'Star map</button></div>')
guest_stations=[
 dict(file='overview',label='Overview',hint='Review hardware, storage, temperature and link status.'),
 dict(file='storage',label='Storage',hint='Read drive health and check storage devices.'),
 dict(file='power',label='Power',hint='Inspect battery and temperature data.'),
 dict(file='network',label='Network',hint='Check interfaces, connectivity and Tailscale.'),
 dict(file='tools',label='Repair',hint='Browse the local repair utilities.'),
 dict(file='book',label='Guides',hint='Find the right checks for a symptom.'),
 dict(file='ai',label='Assistant',hint='Search offline references or ask a local model.'),
 dict(file='report',label='Reports',hint='Save an inspection or compare it with a prior report.')]
def guest_chart():
    return '<style>'+rules()+'</style>'+script(guest=True)
def script(nonce=False,guest=False):
    js=(art/'sky.js').read_text().replace('__GRAVITY__',(art/'gravity.js').read_text()).replace('__STATIONS__',json.dumps(guest_stations if guest else stations,separators=(',',':')))
    return '<script'+(' nonce="__NONCE__"' if nonce else '')+'>'+js+'</script>'
def chart(n):
    return '''<svg aria-hidden="true" class="chart-lines" viewBox="0 0 600 300" fill="none">
    <g stroke="#bde9ff" opacity=".45" stroke-width=".85">
    <path class="trace" d="M-156 312 Q296 280 570 -32"/>
    <path d="M-60 314 Q359 276 590 42" stroke-dasharray="1 6" />
    <path d="M541 62h20m-10-10v20M96 204h14m-7-7v14"/><circle cx="551" cy="62" r="22" stroke-dasharray="1 4"/>
    </g><circle cx="551" cy="62" r="2.4" fill="#fff5e3"/>
    </svg><span aria-hidden="true" class="plate-id">'''+n+'</span>'
def picker():
    s=(root/'live/project/picker/ui.html').read_text()
    return (s.replace('@SKIN@',rules()).replace('@BAR@',frame('picker'))
           .replace('@CHART@',chart('01  /  Horizon')).replace('@LAB@',script(True)))
def skin(text,filename):
    page=filename.split('.')[0]
    idx=next(i for i,s in enumerate(stations) if s['file']==page)
    scene=groups[idx]
    css=rules()+'\n'+(art/'desk.css').read_text()
    text=text.replace('</style>',css+'</style>',1)
    top=frame(page)
    if page=='NIGHT-SHIFT':
        text=re.sub(r'<div class="brand">.*?</div><div class="row">','<div class="row">',text,count=1)
        text=text.replace('<header>',top+'<header class="night-top">',1)
        text=text.replace('<div class="hero">','<div class="hero skyhero" style="--sky:var(--vesper)">'+chart('03  /  Vesper'),1)
    elif page=='ARCADE':
        text=text.replace('<header>',top+'<header class="game-top">',1)
        text=text.replace('window.onkeydown=e=>{','window.onkeydown=e=>{if(e.target.closest(".skybar,.orrery"))return;',1)
    else:
        text=re.sub(r'<div class="eyebrow">.*?</div>|<header><span class="tag">.*?</span>',lambda m:'' if idx<2 else '<header>',text,count=1)
        if page=='FIELD-ATLAS':
            text=re.sub(r'<nav>.*?</nav></header>','</header>',text,count=1)
        label='<div class="skycode">0'+str(idx+1)+' &nbsp; / &nbsp; '+codes[idx]+'</div>'
        line=chart('0'+str(scenes.index(scene)+1)+'  /  '+scene.title())
        text=text.replace('<header>'+('<div>' if idx<2 else ''),top+'<header class="skyhero" style="--sky:var(--'+scene+')">'+line+'<div class="intro">'+label,1)
        if idx>=2:text=text.replace('</header>','</div></header>',1)
    if '</body>' in text:return text.replace('</body>',script()+'</body>',1)
    return text+script()
def compact(text,report):
    title='Incident desk' if report else 'Personal library'
    css=(art/'compact.css').read_text()
    if not report:css+=(art/'refresh.css').read_text()
    text=text.replace("default-src 'none';","default-src 'none';img-src data:;",1)
    bar='<div class="signature">'+brand()+'FieldStation &nbsp; / &nbsp; '+title+'</div>'
    return text.replace('</style>',css+'</style>',1).replace('<small>DDK / INCIDENT DESK',bar+'<small>DDK / INCIDENT DESK',1) if report else text.replace('</style>',css+'</style>',1).replace('<main>',bar+'<main>',1)
def pin_pages():
    import hashlib
    base=root/'build'
    files=[s['file']+'.html' for s in stations]
    checks={n:hashlib.sha256((base/n).read_bytes()).hexdigest() for n in files}
    f=root/'live/picker/app/fieldstation.py'
    code,count=re.subn(r'^LIBRARY = .*?  # Generated','LIBRARY = '+json.dumps(checks,indent=4)+'  # Generated',f.read_text(),flags=re.S|re.M)
    assert count==1
    f.write_text(code)

if __name__=='__main__':
    pin_pages()
    (root/'live/picker/app/ui.html').write_text(picker())
