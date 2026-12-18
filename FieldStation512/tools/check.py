"""Fast offline consistency checks on a clean checkout, with no access to an enrolled kit."""
import ast,json,sys
from pathlib import Path
from recover import manifest,require,digest,ROOT as root
from atlas_disc import files
def main():
    sources=0
    for path in root.rglob('*.py'):
        if set(path.relative_to(root).parts)&{'build','work','bundle','__pycache__'}:continue
        ast.parse(path.read_text(),str(path))
        sources+=1
    from celestial import picker,stations
    require((root/'live/picker/app/ui.html').read_text()==picker(),'Regenerate the picker with tools/celestial.py')
    code=ast.parse((root/'live/picker/app/fieldstation.py').read_text())
    pins=next(ast.literal_eval(node.value) for node in code.body if isinstance(node,ast.Assign) and any(getattr(x,'id',None)=='LIBRARY' for x in node.targets))
    shared=manifest(root/'catalog/shared.sha256')
    require(pins=={s['file']+'.html':shared[s['file']+'.html'] for s in stations},'Library hashes differ from picker')
    exposed=manifest(root/'remote/public.sha256')
    for key,h in exposed.items():
        require(shared.get(key)==h and (key in pins or key in {'ISO-CATALOG.tsv','REPAIR-README.txt'} or key.startswith(('ISO/','Tools/Atlas/','Tools/Incident/','Tools/Repair/','Tools/Windows/','Tools/Night-Shift/','Tools/Ventoy/'))),'Review remote file '+key)
    require(pins.keys()<=exposed.keys(),'Missing browser destination')
    helper=shared['Tools/WiFi/linux-amd64']
    for k in ('live/picker/app/dual.py','live/project/picker/install.py'):
        require(helper in (root/k).read_text(),'Unpinned companion')
    require(digest(root/'remote/README.md')==shared['Tools/WiFi/README.md'],'Update portable guide')
    extra=manifest(root/'catalog/drive-extra.sha256')
    data=json.loads((root/'catalog/additions.json').read_text())
    seen=set()
    for d in data:
        p=d['path']
        require(d['size']>0 and p not in seen and shared[p]==d['sha256'],p)
        seen.add(p)
    require(len(seen)==126,'Incomplete expansion')
    books=files()
    for name,spec in books.items():
        require(shared['Tools/Atlas/Books/'+name]==spec['digest'],name)
    disc=json.loads((root/'catalog/disc-map.json').read_text())
    require(len(books)==52 and sorted(name for _,name in disc['files'])==sorted(books),'Disc index differs')
    require(extra['Tools/Atlas/DDK-Atlas.iso']==disc['sha256'],'Disc integrity record differs')
    menu=json.loads((root/'recovery/ventoy/ventoy.json').read_text())
    media={k for k in shared if k.startswith('ISO/')}
    require(len(media)==41 and {'/'+k for k in media}=={r['image'] for r in menu['menu_alias']},'Menu differs')
    lab=json.loads((root/'lab/drive/images.json').read_text())
    require(len(lab)==11 and all(shared['ISO/'+row[2]]==row[4] for row in lab),'Live Lab differs')
    require(digest(root/'lab/drive/images.json') in (root/'lab/drive/live_lab.py').read_text(),'Unpinned lab catalog')
    require((root/'live/picker/app/dual.py').read_bytes()==(root/'live/project/picker/dual.py').read_bytes(),'Different launcher templates')
    for path,key in [('recovery/ventoy/ventoy.json','ventoy/ventoy.json'),('recovery/ventoy/galaxy/theme.txt','ventoy/galaxy/theme.txt'),('live/project/art/ventoy.png','ventoy/galaxy/ventoy.png'),('live/project/FIELDSTATION.txt','START-HERE.txt')]:
        require(digest(root/path)==extra[key],key)
    require(all(not k.startswith(('Fieldstation/','VM/')) for k in shared.keys()|extra.keys()),'Private state in static manifest')
    print('Checked',sources,'Python files,',len(shared),'library hashes,',len(media),'boot options,',len(lab),'guest recipes and',len(books),'books')
if __name__=='__main__':main()
