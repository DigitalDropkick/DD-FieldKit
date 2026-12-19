"""Build an additive, kit-bound overlay in a fresh directory outside the repo."""
from pathlib import Path
from shortcuts import shortcuts
from subprocess import run, check_output
from zipfile import ZipFile, ZIP_DEFLATED
import argparse, hashlib, shutil, os, json, tempfile, re
import gi
gi.require_version('Rsvg','2.0')
from gi.repository import Rsvg
import cairo
from PIL import Image
from io import BytesIO

HERE=Path(__file__).resolve().parent
WIN='qemu-w64-setup-20261218.exe'
PIN='ce9e978ccf715a9cb987c7097ce7e99eb60567af771672eb215895943e89e3e0fa86dafa21394cd4dcfcb9b3f796515c43daa3dd1bef8983917bcc0466a6d2c8'
def sha(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def icons(src,dest,kind):
    svg=Rsvg.Handle.new_from_file(str(src/'assets'/(kind+'.svg')))
    image=cairo.ImageSurface(cairo.FORMAT_ARGB32,256,256)
    box=Rsvg.Rectangle()
    box.width=box.height=256
    svg.render_document(cairo.Context(image),box)
    data=BytesIO()
    image.write_to_png(data)
    Image.open(data).save(dest/'app.ico',sizes=[(i,i) for i in [16,24,32,48,64,128,256]])
    (dest/'app.rc').write_text('1 ICON "app.ico"\n')
    run(['x86_64-w64-mingw32-windres','--preprocessor=gcc','--preprocessor-arg=-E','--preprocessor-arg=-xc','-i','app.rc','-o','icon_windows_amd64.syso'],cwd=dest,check=True)

def linux(rt):
    files=[]
    for n,h in json.loads((rt/'components.json').read_bytes()).items():
        f=rt/Path(n).name
        if sha(f)!=h:raise ValueError('Linux runtime mismatch '+f.name)
        files.append(f)
    return files+[Path('/usr/share/seabios/bios-256k.bin')]

def windows(installer,work,dest):
    with installer.open('rb') as f:
        if hashlib.file_digest(f,'sha512').hexdigest()!=PIN:raise ValueError('Unexpected Windows QEMU installer')
    w=work/'win'
    run(['7z','x','-y','-o'+str(w),str(installer)],check=True,stdout=-3)
    for name in ['COPYING','COPYING.LIB','VERSION']:
        shutil.copyfile(w/name,dest/('QEMU-'+name+'.txt'))
    dll={p.name.lower():p for p in w.glob('*.dll')}
    # SDL2 here is a compatibility layer. It opens SDL3 dynamically.
    # PE import inspection alone misses this required dependency.
    todo=[w/'qemu-system-x86_64.exe', w/'SDL3.dll']
    objects=set()
    while todo:
        obj=todo.pop()
        if obj in objects:continue
        objects.add(obj)
        deps=re.findall('DLL Name: (.+)',check_output(['objdump','-p',str(obj)],text=True,errors='ignore'))
        if not deps:raise ValueError(obj.name)
        for name in deps:
            name=name.lower().strip()
            if name in dll:todo.append(dll[name])
            elif name.startswith('lib') or name.startswith('sdl'):raise ValueError('Missing '+name)
    print('Windows QEMU and bundled PE dependencies',len(objects),flush=True)
    return sorted(objects)+[w/'share'/f for f in ['bios-256k.bin','vgabios-virtio.bin','efi-virtio.rom','kvmvapic.bin','linuxboot_dma.bin']]

def build(base,rt,installer,out):
    if out.is_relative_to(HERE.parent.parent) or out.is_relative_to(base):raise ValueError('Choose a fresh staging path')
    out.mkdir()
    dest=out/'Tools/VM-Chooser'
    dest.mkdir(parents=True)
    shortcuts(base,out)
    shutil.copyfile(HERE/'README.md',dest/'README.md')
    with tempfile.TemporaryDirectory(prefix='ddk-build-') as folder:
        work=Path(folder)
        src=work/'src'
        shutil.copytree(HERE,src,ignore=shutil.ignore_patterns('__pycache__'))
        for name in ['orbit.png','horizon.jpg']:
            shutil.copyfile(HERE.parent/'remote'/name,src/'assets'/name)
        for name in ['orbit.png','horizon.jpg','vm.svg','tools.svg','sky.css']:
            shutil.copyfile(src/'assets'/name,dest/name)
        for name in ['vm','tools']:icons(src,src if name=='vm' else src/'toolswin',name)
        profile=sha(base/'Fieldstation/fieldstation.json')
        with (base/'VM/DDK-Live-Work-80.raw').open('rb') as disk:
            disk.seek(1080)
            if disk.read(2)!=b'\x53\xef':raise ValueError('Expected ext4')
            disk.seek(1128)
            uid=hashlib.sha256(disk.read(16)).hexdigest()
        flags=f'-s -w -buildid= -X main.profileSHA={profile} -X main.workSHA={uid}'
        def compile(osname,arch,target,pkg='.'):
            print('Building',target.name,flush=True)
            run(['go','build','-trimpath','-buildvcs=false','-ldflags',flags+(' -H windowsgui' if osname=='windows' else ''),'-o',str(target),pkg],cwd=src,env=dict(os.environ,GOOS=osname,GOARCH=arch,CGO_ENABLED='0'),check=True)
        bundle=src/'assets/runtime.zip'
        for osname in ['linux','windows','darwin']:
            if osname!='darwin':
                files=linux(rt) if osname=='linux' else windows(installer,work,dest)
                with ZipFile(bundle,'w',compression=ZIP_DEFLATED,compresslevel=3) as z:
                    for p in files:z.write(p,p.name)
                (dest/(osname+'-components.txt')).write_text(''.join(sha(f)+'  '+f.name+'\n' for f in files))
            elif bundle.exists():bundle.unlink()
            if osname=='windows':
                compile(osname,'amd64',out/'1-Tools-Windows.exe','./toolswin')
                compile(osname,'amd64',out/'2-VM-Windows.exe')
            else:
                for arch in (['amd64'] if osname=='linux' else ['amd64','arm64']):
                    compile(osname,arch,dest/(osname+'-'+arch))
        for name in ['2-VM-Linux.sh','2-VM-Mac.command']:
            text=(HERE/name).read_text()
            for exe in ['linux-amd64','darwin-amd64','darwin-arm64']:text=text.replace('@'+exe+'@',sha(dest/exe))
            (out/name).write_text(text)
            (out/name).chmod(0o755)
    (dest/'SHA256SUMS').write_text(''.join(sha(f)+'  '+str(f.relative_to(out))+'\n' for f in sorted(out.rglob('*')) if f.is_file()))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ['drive','runtime','installer','out']:parser.add_argument(key,type=Path)
    opt=parser.parse_args()
    build(*[p.resolve() for p in vars(opt).values()])
