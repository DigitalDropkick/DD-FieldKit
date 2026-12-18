"""Rebuild the technician pages and Ventoy metadata in a local workspace."""
from pathlib import Path
import base64,shutil,json,html,hashlib,subprocess,sys
from pages import build,root,out
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def write(rel,s):
    p=out/rel
    p.parent.mkdir(exist_ok=True,parents=True)
    p.write_text(s,encoding='utf8')
def copy(path,rel):
    (out/rel).parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(path,out/rel)
def main():
    build()
    base=root/'library/original'
    additions=json.loads((root/'catalog/additions.json').read_text())
    ventoy=json.loads((base/'ventoy/ventoy.json').read_text())
    data=(base/'ISO-CATALOG.tsv').read_text().splitlines()
    newboot=newtools=''
    for x in additions:
        name,group,path,size=x['name'],x['group'],x['path'],x['size']
        title,_,hint=x['title'].partition(' | ')
        if group in ('ISO','Live'):
            row='\t'.join(map(str,[x['title'],name,size,x['provenance']+' | '+x['url']]))
            if group=='Live':
                data[next(i for i,d in enumerate(data) if '\t'+name+'\t' in d)]=row
                continue
            data.append(row)
            ventoy['menu_alias'].append(dict(image='/'+path,alias=x['title']))
            newboot+=f'<article class="iso item " data-os="PC"><div><h3>{html.escape(x["title"])}</h3><div class="location">{path}</div></div><span>{size/2**30:.2f} GiB</span><a download class="download" href="{path}">Save ISO</a></article>\n'
            continue
        platform=group.split()[0]
        if group=='Readers':
            platform='Windows' if 'Windows' in title else 'Mac' if 'Mac' in title else 'Linux'
            hint='Open an offline archive in Tools/Atlas/Books.'
        if platform not in ('Windows','Mac'):continue
        label=group if group.startswith(platform) else platform
        newtools+=f'<article class="tool item" data-os="{platform}"><div class="meta">{label} &nbsp;/&nbsp; Field Atlas</div><h3>{html.escape(title)}</h3><p>{html.escape(hint)}</p><div class="location">{path}</div><div class="act"><a download class="download" href="{path}">Save file · {size/2**20:.1f} MiB</a><span>Check compatibility</span></div></article>\n'
    assert len(data)==42 and len(ventoy['menu_alias'])==41
    write('ISO-CATALOG.tsv','\n'.join(data)+'\n')
    write('ventoy/ventoy.json',json.dumps(ventoy,indent=2)+'\n')
    copy(root/'live/project/art/ventoy.png','ventoy/galaxy/ventoy.png')
    copy(base/'ventoy/galaxy/theme.txt','ventoy/galaxy/theme.txt')
    shortcuts='''<div class="addline"><a href="INCIDENT.html"><b>Cyber</b> · Guided incident checks</a><a href="FIELD-ATLAS.html">Offline books and new tools</a><a href="RADIO.html">Radio desk</a><a href="SCOPE.html">Signal viewer</a><a href="NIGHT-SHIFT.html">Bench tests</a><a href="ARCADE.html">Arcade</a></div>'''
    for file in ('OPEN-TOOLS.html','REPAIR-DESK.html'):
        text=(base/file).read_text().replace('@ART@',base64.b64encode((root/'live/project/art/banner.jpg').read_bytes()).decode())
        text=text.replace('35 PC boot images','41 PC boot images').replace('36 included packages','77 included packages').replace('17 Dec 2026','18 Dec 2026')
        text=text.replace('<div class="addline">',shortcuts+'\n<div class="addline">',1)
        for kind,extra in [('iso',newboot),('tool',newtools)]:
            i=text.index('<article class="'+kind+' item')
            text=text[:i]+extra+text[i:]
        assert text.count('class="iso item')==41 and text.count('class="tool item')==79
        write(file,text)
    page=out/'OPEN-TOOLS.html'
    auto='Tools/AutoOpen/'
    files=['OPEN-TOOLS.html']
    for template in sorted((root/'library/auto').iterdir()):
        s=template.read_text().replace('@LENGTH@',str(page.stat().st_size)).replace('@DIGEST@',sha(page)).replace('@SERIAL@','@EXFAT_SERIAL@')
        if template.suffix in ('.cmd','.ps1'):s=s.replace('\n','\r\n')
        write(auto+template.name,s)
        files.append(auto+template.name)
    write(auto+'SHA256-AUTOOPEN.txt',''.join(sha(out/p)+'  '+p+'\n' for p in files))
    s=(base/'REPAIR-README.txt').read_text().replace('DECEMBER 17','DECEMBER 18').replace('all 35 files','all 41 files').replace('the 35 ISOs','the 41 ISOs')
    write('REPAIR-README.txt',s+'\nChoose Cyber in Host tools for a guided incident checklist.\nOpen FIELD-ATLAS.html for the offline library, radio manuals and expansion software.\n')
    for rel in ('Tools/FieldStation/FIELDSTATION.txt','START-HERE.txt'):
        copy(root/'live/project/FIELDSTATION.txt',rel)
    for parent in ('My-Tools','Tools/Repair'):
        for p in (base/parent).rglob('*'):
            if p.is_file():copy(p,p.relative_to(base))
    for name in ('Start-Windows.cmd','Start-Mac.command','Sweep.ps1','Report.template.html','guide.txt','remote.tsv'):
        copy(root/'incident'/name,'Tools/Incident/'+name)
    (out/'Tools/Incident/Start-Mac.command').chmod(0o755)
    copy(root/'catalog/disc-map.json','Tools/Atlas/disc-map.json')
    copy(root/'radio/mesh_local.py','Tools/Atlas/Radio/mesh_local.py')
    copy(root/'catalog/additions.json','Tools/Atlas/CONTENTS.json')
    subprocess.run([sys.executable,'-B',root/'lab/build.py'],check=True)
    for p in (root/'lab/bundle').rglob('*'):
        if p.is_file():copy(p,p.relative_to(root/'lab/bundle'))
if __name__=='__main__':main()
