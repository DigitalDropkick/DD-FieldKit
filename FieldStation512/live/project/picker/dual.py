"""Two choices on an enrolled Linux desktop. No USB-provided host commands."""
import re,threading,os,subprocess,time,json,socket,tempfile,shutil,hashlib,xml.etree.ElementTree as ET
from pathlib import Path
import core
from libvirt_backend import LibvirtVMManager
ISO='ISO/DDK-FieldStation-Live-1.0-amd64.iso'
DISK='VM/DDK-Live-Work-80.raw'
SIZE=14068844544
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
def live_video():
    # Advertise the primary monitor as the preferred mode through virtio EDID.
    # Never use the combined desktop dimensions on multi-monitor hosts.
    try:
        monitors=subprocess.check_output(['/usr/bin/xrandr','--listactivemonitors'],
            stderr=subprocess.DEVNULL,timeout=2,text=True,env={**os.environ,'LC_ALL':'C'})
    except (OSError,subprocess.SubprocessError,UnicodeError):
        return ['-vga','virtio']
    modes=[]
    for line in monitors.splitlines():
        match=re.match(r'\s*\d+:\s+(\S+)\s+(\d{3,4})/\d+x(\d{3,4})/\d+[+-]',line)
        if match:
            name,width,height=match.groups()
            modes.append(('*' in name,int(width),int(height)))
    if modes:
        _,width,height=next((m for m in modes if m[0]),modes[0])
        if 800<=width<=4095 and 600<=height<=4095:
            return ['-device',f'virtio-vga,edid=on,xres={width},yres={height}']
    return ['-vga','virtio']

def saved_access():
    # Only the enrolled Acer has this extra disk. Never look for it on the USB.
    path=Path(__file__).resolve().parents[1]/'live-access.raw'
    if not path.exists():return None
    info=path.stat()
    require(path.resolve()==path and path.is_file() and info.st_uid==os.getuid()
            and not info.st_mode&0o077 and info.st_nlink==1 and info.st_size==1048576
            and ',' not in str(path),'Check the private Live access disk.')
    return path

def live_args(iso,work,ram,cpu,folder,network=False):
    require(not any(',' in str(p) for p in (iso,work,folder)),'Use paths without commas.')
    return ['/usr/bin/qemu-system-x86_64','-no-user-config','-name','FieldStation Live','-machine','q35,accel=kvm','-cpu','host','-m',str(ram),'-smp',str(cpu),
        '-smbios','type=1,product=DDK Live VM','-drive','if=pflash,unit=0,readonly=on,format=raw,file=/usr/share/OVMF/OVMF_CODE_4M.fd',
        '-drive','if=pflash,unit=1,format=raw,file='+str(folder/'vars.fd'),
        '-drive','file='+str(iso)+',media=cdrom,readonly=on,format=raw','-boot','d',
        *(['-drive','file='+str(atlas(iso))+',media=cdrom,readonly=on,format=raw'] if atlas(iso) else []),
        '-drive','file='+str(work)+',format=raw,id=work,if=none','-device','virtio-blk-pci,drive=work,serial=DDK-LIVE-WORK-1',
        '-nic',('user,model=virtio-net-pci' if network is True else 'none'),*live_video(),'-device','qemu-xhci','-device','usb-tablet','-display','gtk,gl=off,window-close=off,full-screen=on,zoom-to-fit=on',
        '-vnc','unix:'+str(folder/'screen'),
        '-qmp','unix:'+str(folder/'monitor')+',server=on,wait=off','-no-reboot']
# The local picker may lease a single wired adapter. Remote actions cannot opt in.

class Edge:
    name='fsedge0'
    def __init__(self,mac):
        require(re.fullmatch('52:54:00(:[a-f0-9]{2}){3}',mac),'Invalid guest address.')
        self.mac=mac
        self.index=None
        self.fd=None

    @staticmethod
    def live():
        path=Path.home()/'.local/state/ddk-fieldstation/live-edge.mac'
        if not path.exists():
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with path.open('x') as f:f.write('52:54:00:'+os.urandom(3).hex(':')+'\n')
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid==os.getuid(),'Check the Live Ethernet address.')
        return Edge(path.read_text().strip())

    def info(self):
        return json.loads(subprocess.check_output(['/usr/sbin/ip','-j','-d','link','show','dev',self.name],timeout=5))[0]

    def admin(self,*args,output=subprocess.DEVNULL):
        subprocess.run(['/usr/bin/sudo','-n',*args],check=True,stdout=output,stderr=subprocess.DEVNULL,timeout=8)

    def open(self):
        ports=[]
        for path in Path('/sys/class/net').glob('en*'):
            dev=(path/'device').resolve()
            if (dev/'driver').resolve().name!='r8152':continue
            if (dev.parent/'idVendor').read_text().strip()!='0bda' or (dev.parent/'idProduct').read_text().strip()!='8153':continue
            if (path/'carrier').read_text().strip()=='1' and not (path/'master').exists():
                ports.append(path.name)
        require(len(ports)==1,'Connect one RTL8153 USB Ethernet adapter to a trusted wired LAN.')
        require(not Path('/sys/class/net',self.name).exists(),'The wired link is busy. Check the previous session.')
        require(not any(p.read_text().strip()==self.mac for p in Path('/sys/class/net').glob('*/address')),'This guest address is in use.')
        try:
            self.admin('/usr/sbin/ip','link','add','link',ports[0],'name',self.name,'address',self.mac,'type','macvtap','mode','bridge')
            info=self.info()
            require(info['address']==self.mac and info['link']==ports[0] and info['linkinfo']['info_kind']=='macvtap','Check virtual Ethernet.')
            self.index=info['ifindex']
            self.admin('/usr/sbin/sysctl','-qw','net.ipv6.conf.fsedge0.disable_ipv6=1')
            self.admin('/usr/sbin/ip','link','set',self.name,'up')
            tap=Path('/dev/tap'+str(self.index))
            for _ in range(40):
                if tap.is_char_device():break
                time.sleep(0.1)
            require(tap.is_char_device() and not tap.is_symlink(),'Virtual Ethernet is unavailable.')
            a,b=socket.socketpair()
            with a,b:
                self.admin('/usr/bin/python3','-I','-c',
                    'import os,socket,sys; fd=os.open(sys.argv[1],os.O_RDWR|os.O_NOFOLLOW); socket.send_fds(socket.socket(fileno=1),[b"t"],[fd])',
                    str(tap),output=b)
                b.close()
                a.settimeout(3)
                _,fds,_,_=socket.recv_fds(a,8,1)
                require(len(fds)==1,'Virtual Ethernet could not be opened.')
                self.fd=fds[0]
                os.set_inheritable(self.fd,False)
        except (OSError,subprocess.SubprocessError) as e:
            self.close()
            raise core.FieldstationError('Acer could not open wired Ethernet. Check local sudo access and the USB cable.') from e
        except BaseException:
            self.close()
            raise

    def release_fd(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd=None

    def close(self):
        self.release_fd()
        if self.index is None:return
        info=self.info()
        require(info['ifindex']==self.index and info['address']==self.mac and info['linkinfo']['info_kind']=='macvtap','Wired interface changed. Check fsedge0.')
        self.admin('/usr/sbin/ip','link','del',self.name,'type','macvtap')
        self.index=None

    def live_args(self,args):
        pos=args.index('-nic')
        require(args[pos+1]=='none','Choose wired or NAT.')
        args[pos:pos+2]=['-netdev','tap,id=ddkEdge,fd='+str(self.fd)+',vhost=off',
                          '-device','virtio-net-pci,netdev=ddkEdge,mac='+self.mac]

    def attach(self,domain):
        def call(cmd,send=False,**params):
            args=['/usr/bin/virsh','-c','qemu:///session','qemu-monitor-command',domain]
            if send:args+=['--pass-fds',str(self.fd)]
            args+=[json.dumps(dict(execute=cmd,arguments=params))]
            msg=json.loads(subprocess.check_output(args,timeout=8,pass_fds=(self.fd,) if send else (),stderr=subprocess.PIPE))
            require('return' in msg,'Ubuntu Ethernet failed at '+cmd+'. Shut down before retrying.')
        call('getfd',True,fdname='ddkLease')
        try:call('netdev_add',type='tap',id='ddkEdge',fd='ddkLease',vhost=False)
        except Exception:
            call('closefd',fdname='ddkLease')
            raise
        try:call('device_add',driver='virtio-net-pci',id='ddkLan',netdev='ddkEdge',mac=self.mac,bus='pci.14')
        except Exception:
            call('netdev_del',id='ddkEdge')
            raise

class Dual(LibvirtVMManager):
    edge=None
    wired_boot=False
    def _release_verified(self):
        super()._release_verified()
        if self.edge:
            try:self.edge.close()
            except Exception:self.last_error='Guest stopped. Check the fsedge0 Ethernet adapter before reuse.'
            self.edge=None

    choice='ubuntu'
    workproc=None
    def _runtime_xml(self,xml,config,ram,cpus):
        raw=super()._runtime_xml(xml,config,ram,cpus)
        if not (self.drive/ISO).exists():return raw
        root=ET.fromstring(raw)
        if self.wired_boot:
            devices=root.find('devices')
            nics=devices.findall('interface')
            require(len(nics)==1 and nics[0].get('type')=='user','Check Ubuntu networking before using Ethernet.')
            require(devices.find("controller[@type='pci'][@index='14'][@model='pcie-root-port']") is not None,'Ubuntu needs its reserved PCIe port.')
            require(not devices.findall("./*/address[@bus='0x0e']"),'PCIe port 14 is in use.')
            devices.remove(nics[0])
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
                state['live_access']=bool(saved_access())
                atlas(optical(self.drive));disk(self.drive)
                require(state.get('hardware_accelerated') and state.get('desktop_available'),'KVM desktop required.')
                require(state['host']['max_ram_mib']>=3072,'Free at least 3 GiB for Live plus host headroom.')
                require(Path('/usr/share/OVMF/OVMF_CODE_4M.fd').is_file(),'Missing UEFI firmware.')
                require(not (self.drive/'Fieldstation/state/vm-running.lock').exists(),'Another session holds the drive lock.')
                state['live_ready']=state['ready']
            except (core.FieldstationError,ValueError,OSError) as e:state['live_error']=str(e)[:190]
            return state
    def start(self,*args,edge=False,**kwargs):
        with self.guard:
            require(self.workproc is None,'Wait for Live to shut down.')
            self.choice='ubuntu'
            if not edge:return super().start(*args,**kwargs)
            require(self.finished.is_set() and not self.is_running(),'A VM is active.')
            require((self.drive/ISO).exists(),'Check the attached TUF.')
            config=self._load()
            lease=Edge(config['vm']['mac'])
            self.wired_boot=True
            try:
                lease.open()
                result=super().start(*args,**kwargs)
                lease.attach(config['vm']['uuid'])
                self.edge=lease
                return result
            except Exception:
                lease.close()
                if not self.finished.is_set():
                    self.last_error='Ubuntu launched without an Ethernet connection. Shut down before retrying.'
                    raise core.FieldstationError(self.last_error)
                raise
            finally:
                self.wired_boot=False
                lease.release_fd()
    def start_live(self,ram,cpus,network=False,edge=False):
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
                access=saved_access() if network or edge else None
                if access:
                    args.extend(['-drive','file='+str(access)+',format=raw,id=access,if=none',
                                 '-device','virtio-blk-pci,drive=access,serial=DDK-ACCESS-1'])
                if edge:
                    self.edge=Edge.live()
                    self.edge.open()
                    self.edge.live_args(args)
                self.workproc=subprocess.Popen(args,pass_fds=(self.edge.fd,) if edge else (),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            except BaseException:
                lock.release()
                if self.edge:
                    self.edge.close()
                    self.edge=None
                raise
            if self.edge:self.edge.release_fd()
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
REMOTE_SHA='93ef3e716698ddef18f2520ea8233e3cdfb6c5fc85547f030a1b0f13af915cc5'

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
