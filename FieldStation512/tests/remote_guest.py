"""Disposable, diskless QEMU display and a fake manager. Never import an enrolled VM."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace


root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'live/picker/app'),str(root.parent/'Fieldstation/app')]
import dual


class Manager:
    guard=threading.RLock()
    started=False
    finished=threading.Event()
    choice='live'
    def __init__(self):self.finished.set()
    def readiness(self):
        return dict(ready=True,live_ready=True,running=self.started,owns_vm=self.started,
                    hardware_accelerated=True,host=dict(cpu_threads=6,max_ram_mib=6144))
    def is_running(self):return self.started
    def start(self,ram,cpu,mode,remember):
        assert (ram,cpu,mode,remember)==(4096,2,'background',False)
        self.ubuntu=True
    def start_live(self,ram,cpu,network):
        assert (ram,cpu,network)==(3072,1,False)
        self.finished.clear()
        self.started=True

def command(m,**kw):
    src,dst=socket.socketpair()
    with src:
        src.sendall(json.dumps(dict(Op='/start',**kw)).encode()+b'\n')
        dual.handle_remote(m,dst)
        return bool(src.recv(1024))

def main():
    m=Manager()
    assert command(m,Choice='ubuntu',RAM=4096,CPU=2) and m.ubuntu
    for guest,ram,cpu in [('other',4096,1),('live',12000,2),('ubuntu',3072,6),('live',1024,1),('live',4096,True)]:
        assert not command(m,Choice=guest,RAM=ram,CPU=cpu)
    assert not m.started
    with tempfile.TemporaryDirectory() as temp:
        p=Path(temp)
        m.private=SimpleNamespace(name=temp)
        addr=str(p/'bridge')
        listener=socket.socket(socket.AF_UNIX)
        listener.bind(addr)
        listener.listen(5)
        with listener:
            def loop():
                while True:
                    try:client,_=listener.accept()
                    except OSError:return
                    threading.Thread(target=dual.handle_remote,args=(m,client),daemon=True).start()
            threading.Thread(target=loop,daemon=True).start()
            args=['qemu-system-x86_64','-nodefaults','-no-user-config','-m','128','-vga','std','-nic','none',
                  '-display','gtk,gl=off,window-close=off','-vnc','unix:'+str(p/'screen')]
            with subprocess.Popen(args,stdin=subprocess.DEVNULL) as proc:
                try:
                    m.workproc=proc
                    for _ in range(100):
                        if (p/'screen').is_socket():break
                        time.sleep(.05)
                    assert proc.poll() is None and (p/'screen').is_socket()
                    env=dict(os.environ,FIELD_TEST_SOCKET=addr,FIELD_TEST_LIBRARY=str(Path(sys.argv[1]).resolve()))
                    subprocess.run(['go','test','-buildvcs=false','-count=1','-v','-run','TestTablet'],env=env,cwd=root/'remote',check=True)
                    assert m.started
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)

if __name__=='__main__':main()
