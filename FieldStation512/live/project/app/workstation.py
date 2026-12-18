"""Start the existing Ubuntu disk only from the TUF's live Linux host."""
import subprocess,os,sys,time,tempfile,hashlib,json,shutil
from pathlib import Path
from gi import require_version
require_version('Gtk','3.0')
from gi.repository import Gtk
ROOT=Path('/mnt/TUF')
R=Path('/opt/fieldstation/runtime')
def check(ok,s):
    if not ok:raise ValueError(s)
def cmd(name):
    return [str(R/'ld-linux-x86-64.so.2'),'--library-path',str(R),str(R/name)]
def profile():
    cfg=ROOT/'Fieldstation/fieldstation.json'
    check(ROOT.is_mount() and cfg.is_file(),'Connect the original TUF and boot this entry in Ventoy normal mode.')
    check(hashlib.sha256(cfg.read_bytes()).hexdigest()=='@PROFILE_SHA@','The drive profile has changed.')
    vm=json.loads(cfg.read_text())['vm'];fw=vm['firmware']
    check((ROOT/vm['image']).stat().st_size==120*2**30 and (ROOT/fw['vars']).stat().st_size==fw['vars_size'],'Check Ubuntu virtual disk and firmware sizes.')
    check(hashlib.sha256((ROOT/fw['code']).read_bytes()).hexdigest()==fw['code_sha256'],'Check firmware integrity.')
    check((ROOT/vm['tpm']['state_dir']/vm['tpm']['state_file']).stat().st_size>0,'The portable TPM is missing.')
    check(not (ROOT/'Fieldstation/state/vm-running.lock').exists(),'A VM lock is present. Verify a clean shutdown first.')
    check(os.access('/dev/kvm',os.R_OK|os.W_OK),'Hardware virtualization is unavailable. Check KVM access and firmware virtualization.')
    return vm
def start(vm,ram,cpu):
    fw=vm['firmware']
    env={**os.environ,'QEMU_MODULE_DIR':str(R),'SDL_VIDEODRIVER':'x11','SDL_RENDER_DRIVER':'software','SDL_FRAMEBUFFER_ACCELERATION':'0','SDL_AUDIODRIVER':'dummy'}
    lock=ROOT/'Fieldstation/state/vm-running.lock'
    lock.mkdir()
    clean=False
    try:
        with tempfile.TemporaryDirectory(prefix='ddkvm-') as td:
            sock=td+'/tpm.sock'
            tpm=subprocess.Popen(cmd('swtpm')+['socket','--tpm2','--tpmstate','dir='+str(ROOT/vm['tpm']['state_dir']),
                '--ctrl','type=unixio,path='+sock,'--terminate','--flags','not-need-init'],env=env)
            try:
                for _ in range(70):
                    if Path(sock).is_socket() or tpm.poll() is not None:break
                    time.sleep(.1)
                check(Path(sock).is_socket(),'TPM startup failed. Verify portable state on the Acer.')
                args=cmd('qemu-system-x86_64')+['-L',str(R),'-no-user-config','-nodefaults','-machine',vm['machine']+',smm=on,accel=kvm','-cpu','host','-uuid',vm['uuid'],
                     '-name','Digital Dropkick Ubuntu','-m',str(ram),'-smp',str(cpu),'-global','driver=cfi.pflash01,property=secure,value=on',
                     '-drive','if=pflash,unit=0,format=raw,readonly=on,file='+str(ROOT/fw['code']),'-drive','if=pflash,unit=1,format=raw,file='+str(ROOT/fw['vars']),
                     '-drive','if=none,format=raw,id=ubuntu,file='+str(ROOT/vm['image']),'-device','virtio-blk-pci,drive=ubuntu,bootindex=1',
                     '-chardev','socket,id=chrtpm,path='+sock,'-tpmdev','emulator,id=tpm0,chardev=chrtpm','-device','tpm-crb,tpmdev=tpm0',
                     '-drive','if=none,id=tools,media=cdrom,format=raw,readonly=on,file='+str(ROOT/'ISO/DDK-FieldStation-Live-1.0-amd64.iso'),'-device','ide-cd,drive=tools',
                     *(['-drive','if=none,id=atlas,media=cdrom,format=raw,readonly=on,file='+str(ROOT/'Tools/Atlas/DDK-Atlas.iso'),'-device','ide-cd,drive=atlas'] if (ROOT/'Tools/Atlas/DDK-Atlas.iso').is_file() else []),
                     '-device','virtio-vga','-device','qemu-xhci','-device','usb-tablet','-display','sdl,gl=off,window-close=off',
                     '-netdev','user,id=n0','-device','virtio-net-pci,netdev=n0,mac='+vm['mac']]
                rc=subprocess.run(args,env=env).returncode
                check(rc==0,'Ubuntu exited unexpectedly. Check the disk and TPM before restarting.')
            finally:
                if tpm.poll() is None:
                    try:tpm.wait(timeout=4)
                    except subprocess.TimeoutExpired:tpm.terminate();tpm.wait(timeout=5)
            clean=True
    finally:
        os.sync()
        if clean:lock.rmdir()
def resources():
    import probe
    m=probe.memory()
    limit=int(min(.65*m['MemTotal'],m['MemAvailable']-max(2,.15*m['MemTotal']))*4)*256
    check(limit>=3072,'Free more memory or boot on a larger PC. Ubuntu needs at least 3 GiB plus room for the live desktop.')
    return min(16384,limit),min(os.cpu_count() or 1,16)
def main():
    try:
        vm=profile()
        ram,cpu=resources()
        d=Gtk.Dialog(title='Digital Dropkick  •  Ubuntu Workstation')
        d.add_buttons('Return to Live',Gtk.ResponseType.CANCEL,'Start Ubuntu',Gtk.ResponseType.OK)
        b=d.get_content_area();b.set_border_width(24);b.set_spacing(12)
        sky=Path(__file__).resolve().parent.parent/'art'
        d.set_icon_from_file(str(sky/'orbit.png'))
        title=Gtk.Label(label='Digital Dropkick     /     Ubuntu Workstation',xalign=0)
        style=Gtk.CssProvider()
        style.load_from_data(('label {padding:24px 14px;color:#fff9f4;font:bold 17px Sans;border-radius:12px;background-image:linear-gradient(to right,#0c1024,rgba(10,10,26,.66)),url("'+(sky/'vesper.jpg').as_uri()+'");background-size:cover;background-position:center}').encode())
        title.get_style_context().add_provider(style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        b.add(title)
        b.add(Gtk.Label(label='Ubuntu Workstation   /   120 GiB on the TUF\nUses this PC’s CPU and RAM. Shut down inside Ubuntu before leaving.\nNetwork uses the live host. Leave the drive connected.'))
        sp=[]
        for text,lo,hi,step,value in [('Memory in MiB',3072,ram,256,8192),('CPU threads',1,cpu,1,4)]:
            b.add(Gtk.Label(label=text));s=Gtk.SpinButton.new_with_range(lo,hi,step);s.set_value(min(value,hi));b.add(s);sp.append(s)
        d.set_default_response(Gtk.ResponseType.OK);d.show_all();reply=d.run()
        vals=[s.get_value_as_int() for s in sp];d.destroy()
        while Gtk.events_pending():Gtk.main_iteration()
        if reply==Gtk.ResponseType.OK:
            check(all(a<=b for a,b in zip(vals,resources())),'Available resources changed. Try again.')
            start(profile(),*vals)
    except Exception as e:
        d=Gtk.MessageDialog(message_type=Gtk.MessageType.WARNING,buttons=Gtk.ButtonsType.OK,text='Ubuntu did not start or close cleanly.')
        d.format_secondary_text(str(e)[:230]);d.run();d.destroy()
if __name__=='__main__':main()
