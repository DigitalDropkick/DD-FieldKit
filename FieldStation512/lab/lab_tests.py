from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import tempfile,sys,threading,hashlib,os,subprocess
sys.path.insert(0,str(Path('bundle/Tools/Night-Shift').resolve()))
import live_lab as lab
with tempfile.TemporaryDirectory() as td:
    root=Path(td)
    (root/'ISO').mkdir()
    image=root/'ISO/test.iso'
    image.write_bytes(b'fixture')
    with patch.object(lab,'DRIVE',root),patch.object(lab,'preflight',lambda a,b: None),patch.object(lab,'DISCS',[('sample','',image.name,7,hashlib.sha256(b'fixture').hexdigest())]):
        lock=root/'Fieldstation/state/vm-running.lock'
        s=threading.Event()
        def no_launch(*a,**kw):
            raise AssertionError('Unexpected QEMU launch')
        def rejected(why):
            try:lab.run(0,6,4,print,s,execute=no_launch)
            except (RuntimeError,lab.core.FieldstationError) as exc:assert why in str(exc),(why,str(exc))
            else:raise AssertionError
        other=lab.core.DriveLock(root,lab.KIT)
        other.acquire()
        rejected('lock already exists')
        assert lock.exists()
        other.release()
        assert not lock.exists()
        s.set()
        rejected('cancelled')
        assert not lock.exists()
        s.clear()
        image.write_bytes(b'changed')
        rejected('verification failed')
        assert not lock.exists()
        image.write_bytes(b'short')
        rejected('different size')
        assert not lock.exists()
        image.write_bytes(b'fixture')
        def owner_crash(*a,**kw):
            assert lock.exists()
            raise RuntimeError('fixture prevents launch')
        try:lab.run(0,6,4,print,s,execute=owner_crash)
        except RuntimeError as e:assert 'fixture prevents launch' in str(e)
        else:raise AssertionError()
        assert not lock.exists()
        print('PASS busy refusal, cancel, changed hash, short file, startup failure and safe release')
for n in range(len(lab.DISCS)):
 a=lab.command(lab.DISCS[n][0],6,4,7,Path('/dev/shm/mock'))
 assert a[a.index('-nic')+1]=='none' and '-nodefaults' in a
 assert sum('if=pflash' in k for k in a)==(0 if lab.DISCS[n][0].startswith('FreeDOS') else 2) and sum('read-only=on' in k for k in a)==2
 assert not any('.raw' in k or 'tpm' in k or 'netdev' in k for k in a)
print('PASS all launch plans')
try:lab.preflight(12,77)
except lab.core.FieldstationError as e:assert 'CPU' in str(e) or 'memory' in str(e)
else:raise AssertionError()
print('PASS excessive resource request refused')
