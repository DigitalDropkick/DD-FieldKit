"""Convert private mirror input files to a plain-text local library. Never evaluate MDX or JavaScript."""
from pathlib import Path
import hashlib, gzip, json, re, subprocess, sys, tarfile
from bs4 import BeautifulSoup

here=Path(__file__).resolve().parent
def clean(text):
    text=re.sub(r'(?m)^(import .*|export .*|:::(?:note|info|warning|tip|caution)?\s*$)','',text)
    text=re.sub(r'(?s)<(?:script|style)\b.*?</(?:script|style)>',' ',text,flags=re.I)
    text=re.sub(r'</?[A-Za-z][^<>\n]{0,500}>',' ',text)
    text=re.sub(r'!\[.*?\]\(.*?\)',' ',text)
    text=re.sub(r'\[(.*?)\]\(.*?\)',r'\1',text)
    text=re.sub(r'[\x00-\x08\x0b-\x1f<>]',' ',text)
    return '\n'.join(' '.join(line.strip(' #*').split()) for line in text.splitlines() if line.strip(' #*'))

def build(root,output):
    groups={}
    def add(group,title,body,source):
        body=clean(body)
        if len(body)>70:
            groups.setdefault(group,[]).append([clean(title)[:140],body,source])
    for card in (here/'field.txt').read_text().strip().split('\n---\n'):
        title,body=card.strip().split('\n',1)
        add('field',title,body,'Digital Dropkick • field notes')
    for card in (here.parent/'incident/guide.txt').read_text().strip().split('\n---\n'):
        title,body=card.strip().split('\n',1)
        add('case',title,body,'Digital Dropkick • incident notes')
    scenarios=json.loads((here.parent/'incident/scenarios.json').read_text())
    for scenario in scenarios.values():
        body=['Get authorization. Preserve evidence first. Stop changes for an evidence hold.']
        for k,label in [('review','Review'),('repair','Only with cleanup approval'),('verify','Verify')]:
            if scenario[k]:body.extend([label]+scenario[k])
        add('case','Cyber checklist • '+scenario['title'],'\n'.join(body),'Digital Dropkick • Cyber desk')
    spec=json.loads((here/'inputs.json').read_text())
    for name,record in spec.items():
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==record['sha256'],name
    web='https://github.com/meshtastic/meshtastic/blob/'+spec['mesh.tar.gz']['url'].split('/')[-1]+'/'
    with tarfile.open(root/'mesh.tar.gz') as tar:
        for entry in tar:
            if not entry.isfile() or entry.size>3000000:continue
            path=entry.name.partition('/')[2]
            if not path.startswith('docs/') or not path.endswith(('.md','.mdx')):continue
            raw=tar.extractfile(entry).read().decode()
            title=re.search(r'(?m)^title:\s*(.*)$',raw)
            body=re.sub(r'\A---.*?\n---\s*','',raw,flags=re.S)
            add('mesh',(title[1].strip(' "\'') if title else Path(path).stem)+' • '+path[5:].rsplit('.',1)[0],body,web+path)
    for name,record in sorted(spec.items()):
        url=record['url']
        if name.startswith('sdrtree_') and name!='sdrtree_LICENSE':
            add('sdr','SDRangel • '+name[8:],(root/name).read_text(),url)
        elif name.endswith('.pdf'):
            pages=subprocess.check_output(['pdftotext','-enc','UTF-8',str(root/name),'-']).decode().split('\f')
            group='sdr' if name=='sdrmanual.pdf' else 'packet'
            label={'sdrmanual.pdf':'SDR++ manual','User-Guide.pdf':'Dire Wolf user guide'}.get(name,Path(name).stem)
            for i,page in enumerate(pages,1):add(group,label+' • p. '+str(i),page,url)
        elif name in ('wsjt','spaceweather','gqrxdocs'):
            doc=BeautifulSoup((root/name).read_bytes(),'html.parser')
            for tag in doc.select('script,style,nav,footer,header,noscript,iframe,form'):tag.decompose()
            if name=='wsjt':
                for part in doc.select('div.sect1'):
                    add('wsjt','WSJT-X 2.7 • '+part.h2.get_text(),part.get_text('\n'),url)
            else:
                add('sdr','Gqrx • practical tips' if name=='gqrxdocs' else 'NOAA • space weather and radio blackouts',(doc.find('article') or doc.find('main') or doc).get_text('\n'),url)
    stations=json.JSONDecoder().raw_decode((root/'nwr.js').read_text().split('=',1)[1].strip())[0]
    for station in sorted(stations,key=lambda s: (s['sitestate']!='KY',s['callsign']!='KIH41',s['callsign'])):
        title='{sitename} {sitestate} • {callsign} • {freq} MHz'.format(**station)
        areas=['{county} {st}   SAME {same}   {remarks}'.format(**c) for c in station['counties']]
        add('wx',title,'NWS directory • 2026-12-18 • Confirm local reception and current coverage.\n'+title+'\n'+'\n'.join(areas),'https://www.weather.gov/nwr/stations')
    print({k:len(v) for k,v in groups.items()})
    assert len(groups['mesh'])>250 and len(groups['wx'])>=1000 and len(groups['sdr'])>30 and len(groups['wsjt'])>5
    data=json.dumps(groups,ensure_ascii=False,separators=(',',':')).encode()
    output.write_bytes(gzip.compress(data,mtime=0))
if __name__=='__main__':build(Path(sys.argv[1]),Path(sys.argv[2]))
