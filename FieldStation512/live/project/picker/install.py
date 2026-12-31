"""Install the local picker on the already enrolled Acer. Stop both guests and close the idle picker first."""
from pathlib import Path
import hashlib,os,json,sys,time,subprocess,stat,tempfile
DIR=Path(__file__).resolve().parent
ROOT=DIR.parent.parent
if (ROOT/'picker/app').is_dir():APP=ROOT/'picker/app'
else:APP=ROOT.parent/'picker/app'
KIT='@KIT_ID@'
BASE=Path.home()/'.local/share/ddk-fieldstation'/KIT
DST=BASE/'app'
SOURCE=Path('/run/media/astro/Ventoy')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def move(src,dst):
    with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as f:
        f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
    os.replace(f.name,dst)
def safe():
    check(os.geteuid()!=0 and sys.flags.optimize==0,'Run as the enrolled user.')
    check(SOURCE.is_mount() and digest(SOURCE/'Fieldstation/fieldstation.json')=='@PROFILE_SHA@','Mount the correct TUF first.')
    check(not (SOURCE/'Fieldstation/state/vm-running.lock').exists(),'VM lock is present.')
    state=subprocess.check_output(['virsh','-c','qemu:///session','domstate','DDK-FieldStation-512'],text=True,env={**os.environ,'LC_ALL':'C'}).strip()
    check(state=='shut off','Shut down Ubuntu first.')
    check(DST.resolve()==DST and DST.parent.is_relative_to(Path.home()) and (BASE/'host.json').is_file(),'Check local enrollment.')
    check(json.load(open(BASE/'host.json'))['kit_id']==KIT,'Check host identity.')
    check(not (BASE/'session.json').exists(),'Close the previous picker first.')
    for p in (BASE,DST):
        st=p.stat()
        check(st.st_uid==os.getuid() and not st.st_mode&0o022,'Check host app owner or permissions.')
def companion():
    pin="93ef3e716698ddef18f2520ea8233e3cdfb6c5fc85547f030a1b0f13af915cc5"
    dest=BASE/('wifi-'+pin)
    if not dest.exists():
        src=SOURCE/'Tools/WiFi/linux-amd64'
        check(src.resolve()==src and not dest.is_symlink() and digest(src)==pin,'Verify the portable companion first.')
        move(src,dest)
        check(digest(dest)==pin,'Companion changed while copying.')
        dest.chmod(0o700)
    check(dest.resolve()==dest and digest(dest)==pin and dest.stat().st_uid==os.getuid()
          and not dest.stat().st_mode&0o077 and os.access(dest,os.X_OK),'Check the installed Wi-Fi helper.')
def verified_previous(folder):
    # Accept whole known releases only, including the December 26 native-display build.
    for name in ('previous.json','native-display.json'):
        pins=json.loads((DIR/name).read_text())
        if all(not (folder/n).is_symlink() and digest(folder/n)==h for n,h in pins.items()):
            return pins
    raise RuntimeError('Previous launcher differs from known releases.')
def deploy():
    safe()
    os.umask(0o077)
    companion()
    prev=json.loads((DIR/'baseline.json').read_text())
    new={n:digest(APP/n) for n in ['fieldstation.py','ui.html','dual.py']}
    if all((DST/n).exists() and digest(DST/n)==v for n,v in new.items()):print('Already installed');return
    if (DST/'dual.py').exists():
        previous=verified_previous(DST)
        expected=dict(prev,**previous)
        for n,h in expected.items():
            check(not (DST/n).is_symlink() and digest(DST/n)==h,'Existing launcher differs.')
        backup=BASE/('before-live-'+time.strftime('%Y%m%d-%H%M%S'))
        backup.mkdir()
        for n in new:move(DST/n,backup/n)
        (backup/'added.json').write_text(json.dumps(new,indent=2))
        safe()
        try:
            for n in new:move(APP/n,DST/n)
            check(all(digest(DST/n)==new[n] for n in new),'Picker update failed.')
        except BaseException:
            for n in new:move(backup/n,DST/n)
            raise
        print('Verified picker upgrade. Rollback folder',backup)
        return
    check(not (DST/'dual.py').is_symlink(),'Unexpected launcher link.')
    for n,h in prev.items():
        check(not (DST/n).is_symlink() and digest(DST/n)==h,'Local host code changed. No changes applied.')
    backup=BASE/('before-live-'+time.strftime('%Y%m%d-%H%M%S'))
    backup.mkdir()
    for n in ('fieldstation.py','ui.html'):move(DST/n,backup/n)
    (backup/'added.json').write_text(json.dumps(new,indent=2))
    safe()
    for n in ('dual.py','ui.html','fieldstation.py'):move(APP/n,DST/n)
    check(all(digest(DST/n)==v for n,v in new.items()),'Picker verification failed.')
    print('Verified user-local installation. Rollback folder',backup)
def restore(folder):
    safe()
    p=Path(folder).resolve()
    check(p.parent==BASE and p.name.startswith('before-live-'),'Unknown rollback folder.')
    added=json.loads((p/'added.json').read_text())
    if (p/'dual.py').is_file():
        previous=verified_previous(p)
        for n in previous:
            check(digest(DST/n)==added[n],'A newer launcher exists.')
        for n in previous:move(p/n,DST/n)
        print('Restored previous Live picker')
        return
    prev=json.loads((DIR/'baseline.json').read_text())
    for n in ('fieldstation.py','ui.html'):
        check(digest(p/n)==prev[n],'Previous version changed.')
    for n in ('fieldstation.py','ui.html','dual.py'):
        check(digest(DST/n)==added[n],'Newer installation exists.')
    for n in ('fieldstation.py','ui.html'):move(p/n,DST/n)
    check(not (p/'dual.py').exists(),'Archive already exists.')
    (DST/'dual.py').rename(p/'dual.py')
    print('Original picker restored')
if __name__=='__main__':
    if sys.argv[1:]==['--install']:deploy()
    elif len(sys.argv)==3 and sys.argv[1]=='--restore':restore(sys.argv[2])
    else:print('Use --install or --restore BACKUP_FOLDER.')
