"""Render a private build tree for a verified, already prepared kit outside Git."""
from pathlib import Path
import argparse,hashlib,json,os,re,shutil,subprocess,uuid
from recover import require,digest
ROOT=Path(__file__).resolve().parents[1]
TARGETS=('live/project/ddk-persist','live/project/mount-work','live/project/picker/install.py','live/project/app/workstation.py',
         'live/project/picker/dual.py','live/picker/app/dual.py','live/picker/app/fieldstation.py',
         'live/project/picker/ddk-field-live-launcher.service','live/project/picker/ddk-field-live-autostart.service',
         'lab/drive/live_lab.py','tools/library.py')
def render(src,dst,values):
    require(not dst.exists() and not dst.is_symlink() and not dst.is_relative_to(src.parent),'Choose a new private folder outside the repository')
    shutil.copytree(src,dst,ignore=shutil.ignore_patterns('work','build','bundle','__pycache__','*.pyc'))
    for p in TARGETS:
        f=dst/p
        s=f.read_text()
        for token,v in values.items():s=s.replace('@'+token+'@',v)
        require(not re.search(r'@(KIT_ID|WORK_ID|PROFILE_SHA|EXFAT_ID|EXFAT_SERIAL)@',s),'Unbound template')
        f.write_text(s)
    # Installer regression tests depend on the original kit tools and wrappers.
    for pattern in ('START-Linux.sh','START-Windows.cmd','START-Mac.command','SETUP-Linux.sh','SETUP-Windows.cmd','SETUP-Mac.command'):
        for p in (src.parent/'Fieldstation').glob(pattern):
            if p.is_file() and not p.is_symlink():
                shutil.copyfile(p,dst/'live/picker'/p.name)
    for k in ['app','tests','tools']:
        for p in (src.parent/'Fieldstation'/k).iterdir():
            if p.suffix in ('.py','.html') and p.is_file() and not p.is_symlink() and not (dst/'live/picker'/k/p.name).exists():
                d=dst/'live/picker'/k/p.name
                d.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(p,d)
    work=dst/'live/work'
    work.mkdir(exist_ok=True)
    (work/'work-uuid').write_text(values['WORK_ID']+'\n')
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('drive',type=Path)
    p.add_argument('target',type=Path)
    opt=p.parse_args()
    drive=opt.drive.resolve(strict=True)
    os.umask(0o077)
    require(drive.is_mount() and drive.name=='Ventoy','Mount the intended Ventoy volume first')
    require(not (drive/'Fieldstation/state/vm-running.lock').exists(),'An active lock exists')
    profile=drive/'Fieldstation/fieldstation.json'
    disk=drive/'VM/DDK-Live-Work-80.raw'
    for x in (profile,disk):
        require(x.is_file() and x.resolve()==x and x.stat().st_dev==drive.stat().st_dev,'Unexpected layout')
    require(disk.stat().st_size==80*2**30,'Unexpected FieldWork size')
    kit=str(uuid.UUID(json.loads(profile.read_text())['kit_id']))
    volume=subprocess.check_output(['findmnt','-n','-o','UUID','--target',drive],text=True).strip().upper()
    require(re.fullmatch('[0-9A-F]{4}-[0-9A-F]{4}',volume),'Check the exFAT volume')
    with disk.open('rb') as fp:
        fp.seek(1080)
        require(fp.read(2)==bytes.fromhex('53ef'),'Check the ext4 superblock')
        fp.seek(1128)
        work=str(uuid.UUID(bytes=fp.read(16)))
    print('Rendering source for the mounted kit. No state is copied.')
    render(ROOT,opt.target.resolve(),dict(KIT_ID=kit,WORK_ID=work,PROFILE_SHA=digest(profile),EXFAT_ID=volume,EXFAT_SERIAL=volume.replace('-','')))
if __name__=='__main__':main()
