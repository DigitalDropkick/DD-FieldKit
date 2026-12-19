"""Apply or restore the TUF root presentation without moving fixed-path files."""
from pathlib import Path
import argparse
import fcntl
import json
import os
import struct
import subprocess

# Only these original kit items are eligible. Never hide new user files.
ORIGINAL = """
1-START-Linux.sh 1-START-Mac.command 1-START-Windows.cmd 2-ENROLL-Windows.cmd
ARCADE.html FIELD-ATLAS.html INCIDENT.html NIGHT-SHIFT.html OPEN-TOOLS.html
RADIO.html READY.html REPAIR-DESK.html SCOPE.html ISO-CATALOG.tsv
REPAIR-README.txt SHA256SUMS START-HERE.txt Enrollment Fieldstation ISO
My-Tools VM ventoy .fieldstation-512-staging .ddk-celestial-20261218b
""".split()

def hidden(path, state=None):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        # FAT_IOCTL_GET_ATTRIBUTES / FAT_IOCTL_SET_ATTRIBUTES on Linux x86-64
        before=struct.unpack('I',fcntl.ioctl(fd,0x80047210,bytes(4)))[0]
        if state is not None and bool(before & 2)!=state:
            fcntl.ioctl(fd,0x40047211,struct.pack('I',(before & ~2) | (2 if state else 0)))
        return bool(before & 2)
    finally:
        os.close(fd)

def layout(root,action):
    if not root.is_mount() or subprocess.check_output(['findmnt','-nro','FSTYPE',str(root)]).strip()!=b'exfat':
        raise ValueError('Expected a mounted exFAT drive')
    if not (root/'Fieldstation/fieldstation.json').is_file() or (root/'Fieldstation/state/vm-running.lock').exists():
        raise ValueError('Check kit and VM state')
    manifest=root/'Tools/VM-Chooser/layout.json'
    listing=root/'.hidden'
    allowed=set(ORIGINAL)|{p.name for p in root.glob('.ddk-*') if p.is_dir() and p.name[-8:].isdigit()}
    if action=='apply':
        if listing.exists() or manifest.exists():raise ValueError('Existing layout, inspect first')
        subprocess.run(['sha256sum','--check','--quiet','Tools/VM-Chooser/SHA256SUMS'],cwd=root,check=True)
        before={n:hidden(root/n) for n in sorted(allowed) if (root/n).exists()}
        with manifest.open('x') as f:json.dump(before,f,indent=2)
    else:
        before=json.loads(manifest.read_text())
        if set(before)-allowed or not all(isinstance(v,bool) for v in before.values()):raise ValueError('Unknown entry')
    content=''.join(n+'\n' for n in before)
    if action=='apply':
        with listing.open('x') as f:f.write(content)
        hidden(listing,True)
    elif listing.exists() and listing.read_text()!=content:
        raise ValueError('The file manager list has changed. Review it first.')
    for name,old in before.items():
        target=True if action=='apply' else old
        hidden(root/name,target)
        if hidden(root/name)!=target:raise OSError('Visibility check failed on '+name)
    if action=='restore':
        if listing.exists():listing.unlink()
        manifest.unlink()
    print(action,len(before),'original entries. No payloads moved.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['apply','restore'])
    parser.add_argument('drive',type=Path)
    args=parser.parse_args()
    layout(args.drive.resolve(),args.action)
