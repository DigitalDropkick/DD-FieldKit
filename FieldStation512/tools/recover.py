#!/usr/bin/env python3
"""Audit or reconstruct the static library. Never partition, format, install a service or write to an enrolled kit."""
import argparse, hashlib, json, os, shutil, sys
from pathlib import Path
from atlas_disc import assemble, digest, require

ROOT=Path(__file__).resolve().parents[1]
CAT=ROOT/'catalog'
def manifest(path):
    table={}
    for row in path.read_text().splitlines():
        h,sep,k=row.partition('  ')
        require(sep and len(h)==64 and all(c in '0123456789abcdef' for c in h),'Invalid checksum')
        require(k and not Path(k).is_absolute() and str(Path(k))==k and '..' not in Path(k).parts and k not in table and '\\' not in k,'Invalid path')
        table[k]=h
    return table
def acceptable(src,base):
    require(src.is_file() and src.resolve()==src and src.is_relative_to(base),'Missing or redirected '+str(src.relative_to(base)))
def copy_file(src,dst,h):
    dst.parent.mkdir(parents=True,exist_ok=True)
    with src.open('rb') as f,dst.open('xb') as out:
        size=0
        v=hashlib.sha256()
        while data:=f.read(4*1024*1024):
            out.write(data)
            v.update(data)
            size+=len(data)
        out.flush()
        os.fsync(out.fileno())
        require(v.hexdigest()==h,'Checksum mismatch reading '+src.name)
    if dst.name in {'1-START-Linux.sh','1-START-Mac.command'} or (dst.parent.name=='WiFi' and dst.name.startswith(('linux-','darwin-'))):
        dst.chmod(0o700)
    require(dst.stat().st_size==size and digest(dst)==h,'Bad copy '+dst.name)
def audit(base,files,quick=False):
    bad=[]
    for k,h in files.items():
        p=base/k
        try:
            acceptable(p,base)
            if not quick:require(digest(p)==h,'Mismatch')
        except (OSError,ValueError):bad.append(k)
    require(not bad,'Missing or changed files\n'+'\n'.join(bad))
    print(len(files),'static files present' if quick else 'SHA-256 checks passed',flush=True)

def restore(src,dst,files):
    require(not dst.exists() and not dst.is_symlink(),'Choose a new staging directory')
    require(dst.parent.is_dir() and dst.parent.resolve()==dst.parent,'Use an existing, real parent directory')
    require(not dst.is_relative_to(src) and not dst.is_relative_to(ROOT),'Stage outside the NAS source and the Git checkout')
    audit(src,files,True)
    recipe=json.loads((CAT/'disc-map.json').read_text())
    space=sum((src/k).stat().st_size for k in files)+recipe['size']+2**30
    require(shutil.disk_usage(dst.parent).free>=space,'Insufficient space for the static collection and data disc')
    dst.mkdir(mode=0o700)
    for k,h in files.items():
        print('Copying',k,flush=True)
        acceptable(src/k,src)
        copy_file(src/k,dst/k,h)
    copy_file(CAT/'shared.sha256',dst/'SHA256SUMS',digest(CAT/'shared.sha256'))
    for sub in ('Windows','Mac'):(dst/'My-Tools'/sub).mkdir(exist_ok=True)
    (dst/'My-Tools/INDEX.css').write_text('i{--ddk-filenames:DDK}\n')
    atlas=dst/'Tools/Atlas'
    assemble(atlas/'Books',atlas/'DDK-Atlas.iso',recipe)
    for name in ('ventoy/galaxy/theme.txt','ventoy/ventoy.json','ventoy/galaxy/ventoy.png','START-HERE.txt'):
        src=ROOT/'recovery'/name
        if name.endswith('.png'):src=ROOT/'live/project/art/ventoy.png'
        if name=='START-HERE.txt':src=ROOT/'live/project/FIELDSTATION.txt'
        copy_file(src,dst/name,digest(src))
    for k,h in manifest(CAT/'drive-extra.sha256').items():require(digest(dst/k)==h,k)
    print('Verified static staging tree. No boot loader, VM, machine profile or private state installed.')
def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path,help='Mounted NAS library or Ventoy root')
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--inventory',action='store_true',help='Check presence only')
    modes.add_argument('--stage',type=Path,help='New local destination. Stages the static library, not VM state.')
    modes.add_argument('--tuf',action='store_true',help='Check static drive extras as well')
    args=parser.parse_args()
    src=args.source.resolve(strict=True)
    files=manifest(CAT/'shared.sha256')
    require(digest(src/'SHA256SUMS')==digest(CAT/'shared.sha256'),'Wrong library version')
    if args.stage:
        restore(src,args.stage.absolute(),files)
    else:
        if args.tuf:files.update(manifest(CAT/'drive-extra.sha256'))
        audit(src,files,args.inventory)
if __name__=='__main__':main()
