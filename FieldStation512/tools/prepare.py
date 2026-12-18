"""Make a private Linux remaster workspace from the pinned NAS assets. Never run as root."""
import argparse,os,json,subprocess,shutil,zipfile
from pathlib import Path
from recover import ROOT,manifest,digest,require,acceptable

def unpack(zpath,work):
    with zipfile.ZipFile(zpath) as z:
        for row in z.infolist():
            out=work/row.filename
            require(out.resolve()==out and out.is_relative_to(work) and not out.is_symlink(),'Unexpected input')
            out.parent.mkdir(exist_ok=True,parents=True)
            with z.open(row) as inp,out.open('xb') as f:shutil.copyfileobj(inp,f)
            out.chmod(0o755 if row.external_attr>>16 & 0o111 else 0o644)
    engine=work/'llama/llama-b13435'
    links=json.loads((work/'cpu-links.json').read_text())
    for k,v in links.items():
        require(k==Path(k).name and v==Path(v).name and k.startswith('lib') and v.startswith('lib'),'Unsafe link')
        (engine/k).symlink_to(v)
    for k in links:require((engine/k).is_file(),'Missing shared library')
def prepare(src,model_cache=None):
    work=ROOT/'live/work'
    require((work/'work-uuid').is_file() and not (work/'root.sq').exists(),'Start with a new bound workspace')
    shared=manifest(ROOT/'catalog/shared.sha256')
    def checked(k):
        p=src/k
        acceptable(p,src)
        require(digest(p)==shared[k],k)
        return p
    for name in json.loads((ROOT/'live/meta/tailnet.json').read_text()):
        (work/name).symlink_to(checked('Tools/Atlas/Tool/'+name))
    unpack(checked('Tools/Atlas/Tool/DDK-Live-build-inputs-20261218.zip'),work)
    (work/'debian.iso').symlink_to(checked('ISO/debian-live-13.6.0-amd64-xfce.iso'))
    def extract(iso,rows):
        cmd=['xorriso','-no_rc','-osirrox','on','-indev',iso]
        for path,dest in rows:cmd+=['-extract',path,work/dest]
        subprocess.run(cmd+['-end'],check=True)
    extract(work/'debian.iso',[('/md5sum.txt','base-md5'),('/sha256sum.txt','base-sha256'),('/boot/grub/grub.cfg','grub.cfg'),('/live/filesystem.squashfs','root.sq')])
    models=json.loads((ROOT/'live/project/app/models.json').read_text())
    if model_cache:
        (work/'models').symlink_to(model_cache.resolve())
    else:
        (work/'models').mkdir()
        extract(checked('ISO/DDK-FieldStation-Live-1.0-amd64.iso'),[('/fieldstation/'+m['file'],'models/'+m['file']) for m in models])
    for m in models:require(digest(work/'models'/m['file'])==m['sha256'],'Bad model '+m['file'])
    with zipfile.ZipFile(checked('Tools/Atlas/Radio/Radio-sources-20261218.zip')) as sources:
        inputs=json.loads((ROOT/'radio/inputs.json').read_text())
        folder=work/'radio'
        folder.mkdir()
        for k in inputs:
            require(k==Path(k).name,'Invalid radio input name')
            with (folder/k).open('xb') as f,sources.open(k) as stream:shutil.copyfileobj(stream,f)
    subprocess.run([os.sys.executable,'-B',ROOT/'radio/index.py',folder,work/'radio.json.gz'],check=True)
    print('Build inputs verified')
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--model-cache',type=Path,help='Use previously cached models matching the pinned weights')
    args=parser.parse_args()
    os.umask(0o077)
    require(os.geteuid()!=0 and not os.sys.flags.optimize,'Run as a normal desktop user without -O')
    prepare(args.source.resolve(),args.model_cache)
