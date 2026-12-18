"""Build a private, relocatable runtime from distro executables and their runtime libraries."""
import subprocess,shutil,hashlib,json,os,re
from pathlib import Path
def bundle(out):
    out.mkdir(parents=True)
    q=Path('/usr/lib/x86_64-linux-gnu/qemu')
    sources=[Path('/usr/bin/qemu-system-x86_64'),Path('/usr/bin/swtpm'),q/'ui-sdl.so',q/'ui-opengl.so',q/'hw-display-virtio-vga.so',q/'hw-display-virtio-gpu.so',q/'hw-display-virtio-gpu-pci.so']
    deps={}
    for f in sources:
        text=subprocess.check_output(['ldd',str(f)],text=True)
        assert 'not found' not in text
        for path in re.findall(r'(/[^ \n]+) \(0x',text):
            lib=Path(path)
            assert str(lib.resolve()).startswith('/usr/lib/')
            deps[lib.name]=lib
    for n in ['libnss_files.so.2','libnss_dns.so.2','ld-linux-x86-64.so.2']:
        f=q.parent/n
        if f.exists():deps[n]=f
    data=[Path('/usr/share/qemu')/n for n in ('kvmvapic.bin','efi-virtio.rom','linuxboot_dma.bin','qboot.rom')]+[Path('/usr/share/seabios/vgabios-virtio.bin'),Path('/usr/share/seabios/vgabios-stdvga.bin')]
    hashes={}
    for f in [*sources,*deps.values(),*data]:
        d=out/f.name
        shutil.copyfile(f,d)
        d.chmod(0o755 if f.name in ('ld-linux-x86-64.so.2','qemu-system-x86_64','swtpm') else 0o644)
        hashes[str(f)]=hashlib.sha256(d.read_bytes()).hexdigest()
    (out/'components.json').write_text(json.dumps(hashes,indent=2))
    for binname in ['qemu-system-x86_64','swtpm']:
        subprocess.run([str(out/'ld-linux-x86-64.so.2'),'--library-path',str(out),str(out/binname),'--version'],check=True)
