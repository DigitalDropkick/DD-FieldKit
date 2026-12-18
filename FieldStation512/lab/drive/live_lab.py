"""DDK Live Lab. Run from the prepared Acer with the installed Python interpreter."""
import hashlib, json, os, shutil, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVE = Path('/run/media/astro/Ventoy')
KIT = '@KIT_ID@'
APP = Path.home() / '.local/share/ddk-fieldstation' / KIT / 'app'
OVMF = Path('/usr/share/OVMF')
QEMU = '/usr/bin/qemu-system-x86_64'

def require(ok, why):
    if not ok:
        raise RuntimeError(why)

def pinned(path, digest):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, 'Check the installed copy of ' + path.name)
    return data

pinned(APP/'core.py','038f42d1e4861e39e7d480b94cf2c550f9e2802be4b06408dfb39942faef3a9a')
sys.path.insert(0, str(APP))
import core
DISCS = json.loads(pinned(HERE/'images.json','040cc3445fe194d4a1940c65e9d0979b995c5a20f646b997e32e40ac20a8f18e'))

def preflight(ram, cpu):
    require(os.geteuid() != 0, 'Open as the enrolled desktop user.')
    vol = Path('/dev/disk/by-uuid/@EXFAT_ID@')
    require(DRIVE.is_mount() and vol.exists() and DRIVE.stat().st_dev == vol.stat().st_rdev,
            'Mount the enrolled TUF Ventoy volume first.')
    pinned(DRIVE/'Fieldstation/fieldstation.json','@PROFILE_SHA@')
    require(os.access('/dev/kvm', os.R_OK|os.W_OK), 'Hardware virtualization is unavailable.')
    state = subprocess.run(['/usr/bin/virsh','-c','qemu:///session','domstate','DDK-FieldStation-512'],
            timeout=8, capture_output=True, text=True, env={**os.environ,'LC_ALL':'C'})
    require(state.returncode==0 and state.stdout.strip()=='shut off', 'Check that Ubuntu is fully shut down.')
    res = core.host_resources()
    core.validate_resources(ram*1024, cpu, res)
    require(4 <= ram <= 12 and 2 <= cpu <= min(6,res['cpu_threads']-1), 'Leave resources for the Acer.')

def verify(stream, size, expected, notify, cancel):
    info = os.fstat(stream.fileno())
    require(stat.S_ISREG(info.st_mode) and info.st_size==size, 'The selected ISO has a different size.')
    h = hashlib.sha256()
    last = -1
    while True:
        if cancel.is_set():
            raise RuntimeError('Check cancelled. No guest started.')
        chunk = stream.read(2**22)
        if not chunk:
            break
        h.update(chunk)
        pct = int(100 * stream.tell() / size)
        if last != pct:
            notify('Checking the ISO  ·  %d%%' % pct)
            last = pct
    require(h.hexdigest()==expected and os.fstat(stream.fileno()).st_mtime_ns==info.st_mtime_ns,
            'Image verification failed. Check the TUF against your private manifest.')
    stream.seek(0)

def command(name, ram, cpu, fd, temp):
    legacy=name.startswith('FreeDOS')
    vga=legacy or name.startswith(('Haiku','FreeBSD','Ubuntu Studio'))
    return [QEMU,'-no-user-config','-nodefaults','-name','Live Lab / '+name,
        '-machine',('pc' if legacy else 'q35')+',accel=kvm','-cpu','host','-smp',str(cpu),'-m',str(512 if legacy else ram*1024),
        *([] if legacy else ['-drive','if=pflash,format=raw,readonly=on,file='+str(OVMF/'OVMF_CODE_4M.fd'),
        '-drive','if=pflash,format=raw,file='+str(temp/'vars.fd')]),
        '-add-fd','fd=%d,set=1'%fd,
        '-blockdev','driver=file,filename=/dev/fdset/1,node-name=medium,read-only=on',
        '-blockdev','driver=raw,file=medium,node-name=disc,read-only=on',
        '-device','ide-cd,drive=disc,bootindex=1','-nic','none','-device','VGA' if vga else 'virtio-vga',
        '-device','qemu-xhci','-device','usb-tablet','-display','gtk,gl=off,window-close=on',
        '-no-reboot']

def run(index, ram, cpu, notify, cancel, execute=subprocess.Popen):
    require(0 <= index < len(DISCS), 'Choose an image first.')
    name, _, filename, size, digest = DISCS[index]
    preflight(ram,cpu)
    lock = core.DriveLock(DRIVE,KIT)
    lock.acquire()
    try:
        path = DRIVE/'ISO'/filename
        require(path.resolve()==path and path.stat().st_dev==DRIVE.stat().st_dev, 'Unexpected disc location.')
        with path.open('rb') as stream, tempfile.TemporaryDirectory(dir='/dev/shm',prefix='ddk-lab-') as tmp:
            verify(stream,size,digest,notify,cancel)
            preflight(ram,cpu)
            require(not cancel.is_set(), 'Check cancelled. No guest started.')
            temp = Path(tmp)
            shutil.copyfile(OVMF/'OVMF_VARS_4M.fd', temp/'vars.fd')
            fd = stream.fileno()
            args = command(name,ram,cpu,fd,temp)
            with execute(args, pass_fds=(fd,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True) as proc:
                notify('Running  ·  '+name+'   /   Close the guest window to discard.')
                rc = proc.wait()
            require(rc == 0, 'QEMU stopped unexpectedly. Check available resources.')
    finally:
        lock.release()
    require(not lock.path.exists(), 'Check the drive lock before using another guest.')
    return 'Session ended. Temporary firmware discarded and drive lock released.'

if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    from ui import launch
    launch(sys.modules[__name__])
