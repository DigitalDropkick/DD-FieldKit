"""Two choices on an enrolled Linux desktop. No USB-provided host commands."""
import threading,os,subprocess,time,json,socket,tempfile,shutil,hashlib,xml.etree.ElementTree as ET
from pathlib import Path
import core
from libvirt_backend import LibvirtVMManager
ISO='ISO/DDK-FieldStation-Live-1.0-amd64.iso'
DISK='VM/DDK-Live-Work-80.raw'
SIZE=14057457664
WORK_UUID='@WORK_ID@'
def require(ok,msg):
    if not ok:raise core.FieldstationError(msg)
def optical(drive):
    f=core.drive_file(drive,ISO)
    require(f.stat().st_size==SIZE,'The Live disc is incomplete. Check its SHA-256.')
    with f.open('rb') as fp:
        fp.seek(32769)
        require(fp.read(5)==b'CD001','Invalid Live optical image.')
        fp.seek(32808)
        require(fp.read(32).strip()==b'DDK_FIELDSTATION','Unexpected Live disc.')
    return f
def disk(drive):
    f=core.drive_file(drive,DISK,writable=True)
    require(f.stat().st_size==80*2**30,'Check the 80 GiB FieldWork disk.')
    with f.open('rb') as fp:
        fp.seek(1024+104)
        require(fp.read(16)==bytes.fromhex(WORK_UUID.replace('-','')),'FieldWork disk identity differs.')
    return f
def atlas(iso):
    if not (iso.parent.parent/'Tools/Atlas/DDK-Atlas.iso').exists():return None
    f=core.drive_file(iso.parent.parent,'Tools/Atlas/DDK-Atlas.iso')
    with f.open('rb') as stream:
        stream.seek(32769)
        require(stream.read(5)==b'CD001','Invalid Atlas disc.')
        stream.seek(32808)
        require(stream.read(32).strip()==b'DDK_ATLAS','Check Atlas label.')
    return f
def live_args(iso,work,ram,cpu,folder,network=False):
    require(not any(',' in str(p) for p in (iso,work,folder)),'Use paths without commas.')
    return ['/usr/bin/qemu-system-x86_64','-no-user-config','-name','FieldStation Live','-machine','q35,accel=kvm','-cpu','host','-m',str(ram),'-smp',str(cpu),
        '-smbios','type=1,product=DDK Live VM','-drive','if=pflash,unit=0,readonly=on,format=raw,file=/usr/share/OVMF/OVMF_CODE_4M.fd',
        '-drive','if=pflash,unit=1,format=raw,file='+str(folder/'vars.fd'),
        '-drive','file='+str(iso)+',media=cdrom,readonly=on,format=raw','-boot','d',
        *(['-drive','file='+str(atlas(iso))+',media=cdrom,readonly=on,format=raw'] if atlas(iso) else []),
        '-drive','file='+str(work)+',format=raw,id=work,if=none','-device','virtio-blk-pci,drive=work,serial=DDK-LIVE-WORK-1',
        '-nic',('user,model=virtio-net-pci' if network is True else 'none'),'-vga','virtio','-device','qemu-xhci','-device','usb-tablet','-display','gtk,gl=off,window-close=off',
        '-qmp','unix:'+str(folder/'monitor')+',server=on,wait=off','-no-reboot']
class Dual(LibvirtVMManager):
    choice='ubuntu'
    workproc=None
    def _runtime_xml(self,xml,config,ram,cpus):
        raw=super()._runtime_xml(xml,config,ram,cpus)
        if not (self.drive/ISO).exists():return raw
        root=ET.fromstring(raw)
        cd=root.find("./devices/disk[@device='cdrom']")
        require(cd is not None and cd.find('readonly') is not None and cd.find('source') is None,'Existing optical device changed.')
        ET.SubElement(cd,'source',{'file':str(optical(self.drive))})
        if not atlas(optical(self.drive)):return ET.tostring(root,encoding='unicode')
        devices=root.find('devices')
        require(not any(e.get('dev')=='sdb' for e in devices.findall('disk/target')),'Reserved CD slot already occupied.')
        extra=ET.SubElement(devices,'disk',{'type':'file','device':'cdrom'})
        ET.SubElement(extra,'driver',{'name':'qemu','type':'raw'})
        ET.SubElement(extra,'source',{'file':str(atlas(optical(self.drive)))})
        ET.SubElement(extra,'target',{'dev':'sdb','bus':'sata'})
        ET.SubElement(extra,'readonly')
        return ET.tostring(root,encoding='unicode')
    def readiness(self,force_probe=False):
        with self.guard:
            if self.workproc is not None:
                return dict(self.live_state,choice='live',running=True,started=True,owns_vm=True,ready=False,shutdown_requested=self.shutdown_requested)
            state=super().readiness(force_probe)
            state['choice']=self.choice
            state['live_ready']=False
            try:
                atlas(optical(self.drive));disk(self.drive)
                require(state.get('hardware_accelerated') and state.get('desktop_available'),'KVM desktop required.')
                require(state['host']['max_ram_mib']>=3072,'Free at least 3 GiB for Live plus host headroom.')
                require(Path('/usr/share/OVMF/OVMF_CODE_4M.fd').is_file(),'Missing UEFI firmware.')
                require(not (self.drive/'Fieldstation/state/vm-running.lock').exists(),'Another session holds the drive lock.')
                state['live_ready']=state['ready']
            except (core.FieldstationError,ValueError,OSError) as e:state['live_error']=str(e)[:190]
            return state
    def start(self,*args,**kwargs):
        with self.guard:
            require(self.workproc is None,'Wait for Live to shut down.')
            self.choice='ubuntu'
            return super().start(*args,**kwargs)
    def start_live(self,ram,cpus,network=False):
        with self.guard:
            require(self.finished.is_set() and not self.is_running(),'A VM is active.')
            state=self.readiness(True)
            require(state.get('live_ready'),'Live disk or host is unavailable.')
            core.validate_resources(ram,cpus,core.host_resources())
            require(ram>=3072,'Live needs 3 GiB or more.')
            self._stopped()
            lock=core.DriveLock(self.drive,self.expected_kit_id)
            lock.acquire()
            try:
                self._stopped()
                iso=optical(self.drive);work=disk(self.drive)
                self.private=tempfile.TemporaryDirectory(prefix='field-live-',dir='/tmp')
                loc=Path(self.private.name)
                shutil.copyfile('/usr/share/OVMF/OVMF_VARS_4M.fd',loc/'vars.fd')
                args=live_args(iso,work,ram,cpus,loc,network)
                self.workproc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            except BaseException:
                lock.release()
                raise
            self.live_state=state;self.choice='live';self.lock=lock
            self.started=True;self.finished.clear();self._may_be_running=True
            self.shutdown_requested=False;self.last_error=''
            threading.Thread(target=self.monitor_live,daemon=True).start()
            return {'started':True,'choice':'live'}
    def monitor_live(self):
        rc=self.workproc.wait()
        with self.guard:
            self.private.cleanup()
            self.workproc=None
            self._release_verified()
            self.last_exit=rc
            if rc:self.last_error='Live exited unexpectedly. Verify FieldWork before reusing the drive.'
    def shutdown(self):
        with self.guard:
            if self.workproc is None:return super().shutdown()
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(5);conn.connect(str(Path(self.private.name)/'monitor'))
                io=conn.makefile('rwb',buffering=0)
                require('QMP' in json.loads(io.readline()),'Cannot reach Live. Shut down via its desktop.')
                for op in ['qmp_capabilities','system_powerdown']:
                    io.write(json.dumps({'execute':op}).encode()+b'\n')
                    while True:
                        r=json.loads(io.readline())
                        if 'event' not in r:break
                    require('return' in r,'Use the guest power menu.')
            self.shutdown_requested=True
            return {'requested':True}
