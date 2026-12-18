"""Build a read-only optical library or reassemble its exact bytes from the loose NAS books."""
import argparse,base64,hashlib,json,re,subprocess,os,zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def require(cond,text):
    if not cond:raise ValueError(text)
def digest(src):
    with src.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def files():
    return {d['name']:d for d in json.loads((ROOT/'live/project/app/atlas.json').read_text()).values()}
def desc(image):
    out=subprocess.check_output(['xorriso','-no_rc','-indev',image,'-find','/Books','-type','f','-exec','report_lba','--'],text=True)
    extents={}
    for line in out.splitlines():
        m=re.fullmatch(r"File data lba:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*'/Books/([^/]+)'",line)
        if not m:continue
        _,lba,sectors,_,name=m.groups()
        extents.setdefault(name,[]).append([int(lba)*2048,int(sectors)*2048])
    require(set(extents)==set(files()),'Incomplete optical catalog')
    return extents
def chunks(f,n):
    while n:
        block=f.read(min(n,4*1024*1024))
        require(block,'Unexpected end of file')
        yield block
        n-=len(block)
def verify(image):
    specs=files()
    layout=desc(image)
    recipe={'files':[]}
    cap=1024*1024
    total=hashlib.sha256()
    def gap(f,n):
        require(0<=n<=cap,'Unexpected ISO padding')
        data=f.read(n)
        require(len(data)==n,'Unexpected EOF in padding')
        total.update(data)
        return base64.b64encode(zlib.compress(data)).decode()
    with image.open('rb') as f:
        for name,runs in sorted(layout.items(),key=lambda row:row[1][0][0]):
            pos=runs[0][0]
            pad=gap(f,pos-f.tell())
            for loc,count in runs:
                require(loc==pos,'Non-contiguous file')
                pos+=count
            spec=specs[name]
            require(0<=pos-f.tell()-spec['size']<2048,'Invalid multi-extent length')
            h=hashlib.sha256()
            for b in chunks(f,spec['size']):h.update(b);total.update(b)
            require(h.hexdigest()==spec['digest'],'Invalid book '+name)
            recipe['files'].append([pad,name])
        recipe['end']=gap(f,image.stat().st_size-f.tell())
    recipe['sha256']=total.hexdigest()
    recipe['size']=image.stat().st_size
    return recipe
def make(books,image):
    require(not image.exists() and not image.is_symlink(),'Use a new destination')
    args=['xorriso','-as','mkisofs','-iso-level','3','-r','-J','-joliet-long','-V','DDK_ATLAS','-o',image,'-graft-points']
    for n,spec in sorted(files().items()):
        src=books/n
        require(src.is_file() and not src.is_symlink() and src.stat().st_size==spec['size'],n)
        args.append('/Books/'+n+'='+str(src.resolve()))
    subprocess.run(args,check=True)
    with image.open('rb') as f:
        os.fsync(f.fileno())
        if hasattr(os,'posix_fadvise'):os.posix_fadvise(f.fileno(),0,0,os.POSIX_FADV_DONTNEED)
def assemble(books,image,recipe):
    specs=files()
    require(sorted(n for _,n in recipe['files'])==sorted(specs),'Bad disc map')
    def pad(encoded):
        raw=zlib.decompressobj().decompress(base64.b64decode(encoded,validate=True),1048577)
        require(len(raw)<=1048576,'Oversized ISO metadata')
        return raw
    with image.open('xb') as out:
        for pre,n in recipe['files']:
            out.write(pad(pre))
            spec=specs[n]
            src=books/n
            require(not src.is_symlink() and src.is_file() and src.stat().st_size==spec['size'],n)
            with src.open('rb') as fp:
                for b in chunks(fp,spec['size']):out.write(b)
        out.write(pad(recipe['end']))
        out.flush()
        os.fsync(out.fileno())
    require(image.stat().st_size==recipe['size'] and digest(image)==recipe['sha256'],'Reconstructed image differs')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('books',type=Path)
    p.add_argument('iso',type=Path)
    p.add_argument('--make-map',type=Path,help='Build a new ISO and generate a new disc map using xorriso')
    a=p.parse_args()
    if a.make_map:
        make(a.books,a.iso)
        with a.make_map.open('x') as f:json.dump(verify(a.iso),f,indent=2)
    else:assemble(a.books,a.iso,json.loads((ROOT/'catalog/disc-map.json').read_text()))
