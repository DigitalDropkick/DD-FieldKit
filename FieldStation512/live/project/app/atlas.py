"""Offline FieldStation document retrieval. No server, network or query log."""
import html.parser
import radio
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
BOOKS = json.loads((HERE / 'atlas.json').read_text())
SKIP = set('a an and are as at be but by do does for from got have help how i if in into is it its me my of on or please should that the this to what when where which why will with would can you wont not could about has check fix find get no out need show use working looking tell first read make more give we steps after have your any using troubleshoot causes about best guide repair search'.split())
TOPICS = [
 ('ifixit', 'iphone ipad screen battery charging laptop cracked pixel replacement replace disassembly teardown connector samsung keyboard hinge macbook lenovo dell switch nintendo fan'),
 ('networkengineering', 'router routing switch switches ethernet vlan trunk tcp subnet port poe dhcp access packet dns cisco fortigate ip arp fiber'),
 ('openwrt', 'openwrt router luci bridge wifi wireless vlan dhcp wan lan'),
 ('electronics', 'voltage short resistor electronics transistor mosfet circuit current solder power capacitor multimeter diode led schematic ground fuse esr pcb'),
 ('apple', 'ipad ios imac mac apple macbook macos iphone icloud finder apfs'),
 ('android', 'android pixel nexus samsung oneplus adb fastboot'),
 ('askubuntu', 'ubuntu debian apt grub dpkg linux boot'),
 ('archlinux', 'linux kernel nvme alsa grub disk systemd laptop battery uefi wayland wifi bluetooth btrfs ext4 raid'),
 ('unix', 'linux unix bash permissions filesystem shell bash grep systemd ssh mount'),
 ('serverfault', 'server windows domain active directory dns dhcp raid exchange hypervisor proxmox hyperv backup nginx smb'),
 ('superuser', 'windows laptop boot pc drive recovery monitor office partition disk ntfs usb bios ssd mouse excel printer hdmi ram'),
 ('arduino','arduino esp32 sensor sketch serial'),
 ('raspberrypi','raspberry pi gpio raspbian'),
 ('ham','ham radio antenna lora vhf uhf coax sdr'),
 ('retrocomputing','retro dos floppy amiga atari'),
 ('3dprinting','filament nozzle extrusion slicer pla'),
 ('diy','wiring plumbing drywall wood'),
 ('photo','camera lens aperture photograph'),
 ('wiki-astronomy','star galaxy telescope moon sky astronomy orbit'),
 ('wiki-computer','computing computer processor cpu software hardware'),
 ('wiki-physics','physics magnet gravity'),
 ('wiki-knots','knot knots bowline'),
 ('wiki-mathematics','algebra geometry calculus maths mathematics'),
 ('wikibooks','book textbook'),
]
TOPICS= list(radio.TERMS.items())+TOPICS
BOOKS.update({key:dict(title=name) for key,name in radio.NAMES.items()})

def roots():
    yield Path('/mnt/Atlas/Books')
    yield Path('/mnt/TUF/Tools/Atlas/Books')
    yield Path('/run/media/astro/Ventoy/Tools/Atlas/Books')
    for base in (Path('/media'),Path('/run/media')):
        try: yield from base.glob('*/DDK_ATLAS/Books')
        except OSError: pass

def locate(mount=False):
    def scan():
        for p in roots():
            if p.is_dir() and not p.is_symlink():
                return p
    path = scan()
    if mount and not path:
        # Only attempt a user-session mount of our second virtual optical drive.
        dev = Path('/dev/disk/by-label/DDK_ATLAS').resolve()
        if re.fullmatch(r'/dev/sr[0-9]+',str(dev)) and dev.is_block_device():
            try:
                subprocess.run(['/usr/bin/udisksctl','mount','--no-user-interaction','-b',str(dev),
                                '-o','ro,nosuid,nodev,noexec'],stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,timeout=6)
                path=scan()
            except (OSError,subprocess.TimeoutExpired): pass
    return path

def volumes(root):
    out={k:k for k in radio.NAMES if HERE.joinpath('radio.json.gz').is_file()}
    if root:
        for key, spec in BOOKS.items():
            if key in radio.NAMES:continue
            p=root/spec['name']
            try:
                if p.is_file() and not p.is_symlink() and p.stat().st_size==spec['size']:
                    out[key]=p
            except OSError: pass
    return out

def keywords(q):
    # Use keywords only. Strip URLs, addresses and long identifiers first.
    q=re.sub(r'(?:https?://|www\.)\S+|\S+@\S+|\b(?:\d+\.){3}\d+\b',' ',q.lower())
    return list(dict.fromkeys(s for s in re.findall(r'\b(?:[a-z][a-z0-9]{1,20}|3dprinting)\b',q) if s not in SKIP and sum(c.isdigit() for c in s)<5))[:8]

def select(words,available):
    scores={}
    for key,group in TOPICS:
        scores[key]=sum(1 for w in words if w in group.split())
    for key in available:
        if key.startswith('dev-') and key[4:] in words:
            scores[key]=4
    order=sorted(scores,key=scores.get,reverse=True)
    ranked=[k for k in order if k in available and scores[k]]
    return list(dict.fromkeys(ranked+[k for k in ['superuser','ifixit','archlinux','networkengineering','electronics','wiki-computer'] if k in available]))[:4]

class Plain(html.parser.HTMLParser):
    hidden={'script','style','head','noscript','svg','form','nav','footer','aside','template'}
    def __init__(self):
        super().__init__()
        self.level=0
        self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag in self.hidden:self.level+=1
        if tag in ('p','div','br','li','h1','h2','h3'):self.text.append('\n')
    def handle_endtag(self,tag):
        if tag in self.hidden:self.level=max(0,self.level-1)
    def handle_data(self,s):
        if not self.level:self.text.append(s)
    def clean(self):
        s=' '.join(self.text)
        s=re.sub(r'[\x00-\x09\x0b-\x1f<>]',' ',s)
        return '\n'.join(' '.join(row.split()) for row in s.splitlines() if row.strip())

def call(args,limit=131072):
    # No shell. Limit decompression, output and wall time independently.
    runner=Path('/usr/bin/prlimit')
    argv=list(map(str,args))
    if runner.exists():
        argv=[str(runner),'--cpu=6','--as=68719476736','--fsize=0','--']+argv
    try:
        with subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LC_ALL':'C.UTF-8','HOME':'/nonexistent'}) as p:
            import selectors,time
            data=bytearray()
            deadline=time.monotonic()+9
            with selectors.DefaultSelector() as poll:
                poll.register(p.stdout,selectors.EVENT_READ)
                while len(data)<limit:
                    left=deadline-time.monotonic()
                    if left<=0 or not poll.select(left):break
                    b=os.read(p.stdout.fileno(),min(32768,limit-len(data)))
                    if not b:break
                    data.extend(b)
            if p.poll() is None:
                try:p.wait(timeout=.05)
                except subprocess.TimeoutExpired:p.kill()
            return data.decode('utf8','replace')
    except (OSError,subprocess.SubprocessError):return ''

def search_one(engine,key,p,words):
    if key in radio.NAMES:return radio.search(key,words)
    terms=words[:5]
    candidates=[terms,terms[:2],terms[:1]]
    for q in dict.fromkeys(' '.join(x) for x in candidates if x):
        found=[]
        result=call([engine/'zimsearch',p,q])
        for ident,score,title in re.findall(r'article (\d+)\s+score (\d+)\s*:\s*([^\n]+)',result):
            title=title.replace('<',' ').replace('>',' ')[:160]
            title_hits=len(set(keywords(title))&set(words))
            rank=int(score)+24*title_hits+10*len(q.split())
            found.append((rank,key,int(ident),title))
            if len(found)==25:break
        if found:return sorted(found,reverse=True)[:5]
    return []

def article(engine,path,ident):
    if path in radio.NAMES:return radio.article(path,ident)
    if ident>4294967295:return ''
    result=call([engine/'zimdump','show','--idx='+str(ident),path],1024*1024)
    if not result or '\x00' in result[:150]:return ''
    p=Plain()
    try:p.feed(result);return p.clean()
    except (AssertionError,ValueError):return ''

def excerpt(s,words,limit=510):
    chunks=[]
    for i in range(0,len(s),max(limit-120,80)):
        part=s[i:i+limit]
        matches=len(set(re.findall('[a-z0-9]+',part.lower()))&set(words))
        chunks.append((matches,-i,part))
    return ('… ' if max(chunks)[1]<0 else '')+' '.join(max(chunks)[2].split())+(' …' if len(s)>limit else '')

def lookup(question,engine,root=None):
    """Return a direct reply or evidence for generation. References stay outside the model."""
    q=question.strip()
    mode='auto'
    if q.lower().startswith(('/find ','/ask ','/read ')):
        mode,q=q.split(None,1)
        mode=mode[1:].lower()
    elif q.lower() in ('/books','/find','/ask','/read'):mode='books'
    if mode=='auto' and (q.startswith('Write a short first-person continuity note') or q.startswith('/plain ')):
        return None,[]
    sources=volumes(root or locate(mount=True))
    if mode=='books':
        return ('Atlas · %d available\n'%len(sources)+'Use /find @case password, /find @field M6, /ask @mesh range test or /find @ifixit battery. Open a result with /read followed by its reference.\n\n'+'\n'.join('@'+k+'  '+BOOKS[k]['title'] for k in sorted(sources))),[]
    if not sources:
        if mode=='auto':return None,[]
        return 'Mount the TUF or open the DDK_ATLAS disc in Files first. No matching archives found.',[]
    if mode=='read':
        match=re.fullmatch(r'@?([a-z0-9._-]+)[: ](\d{1,10})(?: +(\d{1,4}))?',q.lower())
        if not match or match[1] not in sources:return 'Use /read book:number from a search result.',[]
        k,idx,page=match.groups()
        body=article(engine,sources[k],int(idx))
        start=(max(1,int(page or 1))-1)*3600
        ref=k+':'+idx
        return (BOOKS[k]['title']+' · '+ref+'\n\n'+(body[start:start+3600] or 'No text at this position.')+
                ('\n\nNext page  /read '+ref+' '+str(start//3600+2) if start+3600<len(body) else '')),[]
    key=''
    if q.startswith('@'):
        key,_,q=q[1:].partition(' ')
        key=key.lower()
        if key not in sources:return 'Mount the TUF or DDK_ATLAS disc. Archive unavailable. Use /books to list the attached volumes.',[]
    words=keywords(q)
    keys=[key] if key else select(words,sources)
    if not words or not keys:
        return (None if mode=='auto' else 'Enter specific terms, or use /books to pick an archive.'),[]
    if mode=='auto' and not key and not any(set(words)&set(group.split()) for _,group in TOPICS) and not any('dev-'+k in sources for k in words):
        return None,[]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results=[pool.submit(search_one,engine,k,sources[k],words) for k in keys]
        found=[row for future in results for row in future.result()]
    refs=[]
    for rank,k,ident,title in sorted(found,key=lambda x:-x[0])[:7]:
        body=article(engine,sources[k],ident)
        if not body:continue
        refs.append((BOOKS[k]['title']+' · '+title+'  [/read '+k+':'+str(ident)+']',excerpt(body,words)))
        if len(refs)>=(4 if mode=='find' else 2):break
    if not refs:
        return (None if mode=='auto' else 'No matching article text. Try fewer terms or choose another archive with /books.'),[]
    if mode=='find':return '\n\n'.join(name+'\n'+text for name,text in refs),[]
    return None,refs
