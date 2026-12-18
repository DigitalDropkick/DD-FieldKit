"""Two choices on an enrolled Linux desktop. No USB-provided host commands."""
import threading,os,subprocess,time,json,socket,tempfile,shutil,hashlib,xml.etree.ElementTree as ET
from pathlib import Path
import core
from libvirt_backend import LibvirtVMManager
ISO='ISO/DDK-FieldStation-Live-1.0-amd64.iso'
DISK='VM/DDK-Live-Work-80.raw'
SIZE=14059763712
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
        '-vnc','unix:'+str(folder/'screen'),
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

# The controller accepts only requests from the companion on a private Unix
# socket. It never exports the picker URL, a drive path or the libvirt socket.
REMOTE_SHA='5c73b1c09b71fe466ae6eae59430f25681be678defb6cf73e451b6ae79a13275'

def remote_state(manager):
    s=manager.readiness()
    h=s['host']
    cpu=min(64,max(h['cpu_threads']-1,1))
    free=not (s['running'] or s.get('cleanup_pending'))
    ready=free and s.get('hardware_accelerated') and h['max_ram_mib']>=3072
    return dict(ok=True,ram=h['max_ram_mib'],cpu=cpu,choice=s.get('choice','ubuntu'),
                running=bool(s['running']),owned=bool(s.get('owns_vm')),
                live=bool(ready and s.get('live_ready')),ubuntu=bool(ready and s.get('ready')))

def guest_channel(manager):
    with manager.guard:
        require(manager.started and not manager.finished.is_set() and manager.is_running(),
                'No owned guest.')
        if manager.workproc is not None:
            require(manager.workproc.poll() is None,'Guest stopped.')
            sock=socket.socket(socket.AF_UNIX)
            try:
                sock.connect(str(Path(manager.private.name)/'screen'))
                return sock
            except BaseException:
                sock.close()
                raise
        import libvirt
        conn=libvirt.open('qemu:///session')
        try:
            dom=conn.lookupByUUIDString(manager._active_config['vm']['uuid'])
            require(dom.isActive(),'Guest stopped.')
            return socket.socket(fileno=dom.openGraphicsFD(0,0))
        finally:
            conn.close()

def handle_remote(manager,client):
    import select
    with client:
        client.settimeout(10)
        try:
            with client.makefile('rb',buffering=0) as stream:
                data=json.loads(stream.readline(1024))
            require(type(data) is dict,'Invalid request.')
            if data['Op']=='/screen':
                with guest_channel(manager) as guest:
                    guest.settimeout(10)
                    while True:
                        for src in select.select([client,guest],[],[],30)[0]:
                            chunk=src.recv(65536)
                            if not chunk:return
                            (guest if src is client else client).sendall(chunk)
            elif data['Op']=='/state':
                out=remote_state(manager)
            elif data['Op']=='/start':
                mode,ram,cpu=data['Choice'],data['RAM'],data['CPU']
                with manager.guard:
                    s=remote_state(manager)
                    require(mode in ('live','ubuntu') and s[mode],'Unavailable.')
                    require(type(ram) is int and type(cpu) is int and 3072<=ram<=s['ram']
                            and 1<=cpu<=s['cpu'],'Invalid resources.')
                    if mode=='live':manager.start_live(ram,cpu,network=False)
                    else:manager.start(ram,cpu,'background',remember=False)
                    out={'ok':True}
            else:return
            client.sendall(json.dumps(out).encode()+b'\n')
        except Exception:
            # No backend errors, paths or other local information cross the socket.
            return

def remote_loop(server,folder,listener,child):
    with folder,listener:
        listener.settimeout(1)
        try:
            while child.poll() is None and not server.remote_closed.is_set():
                server.last_activity=time.monotonic()
                try:client,_=listener.accept()
                except socket.timeout:continue
                threading.Thread(target=handle_remote,args=(server.manager,client),daemon=True).start()
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)

def launch_remote(server):
    with server.remote_guard:
        require(not server.remote_closed.is_set(),'Picker is closing.')
        require(not server.remote_thread or not server.remote_thread.is_alive(),
                'Companion already open. Check the First flight tab, or wait two minutes after closing it.')
        binary=Path(__file__).resolve().parent.parent/('wifi-'+REMOTE_SHA)
        require(binary.resolve()==binary and binary.is_file() and binary.stat().st_uid==os.getuid()
                and not binary.stat().st_mode&0o077 and hashlib.sha256(binary.read_bytes()).hexdigest()==REMOTE_SHA,
                'Reinstall the verified companion on this host.')
        folder=tempfile.TemporaryDirectory(prefix='ddk-wifi-',dir='/tmp')
        listener=socket.socket(socket.AF_UNIX)
        try:
            address=str(Path(folder.name)/'bridge')
            listener.bind(address)
            listener.listen(5)
            child=subprocess.Popen([str(binary),'--drive',str(server.manager.drive),'--bridge',address,'--share-trusted'],
                                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except BaseException:
            listener.close()
            folder.cleanup()
            raise
        server.remote_thread=threading.Thread(target=remote_loop,args=(server,folder,listener,child),daemon=True)
        server.remote_thread.start()
        return {'opened':True}
