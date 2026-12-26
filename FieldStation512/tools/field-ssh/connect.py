"""Run interactively on the Acer. Only the selected public keys go over stdin."""
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ADD = """
import fcntl, os, pathlib, sys
os.umask(0o077)
directory=pathlib.Path.home()/'.ssh'
directory.mkdir(mode=0o700,exist_ok=True)
fd=os.open(directory,os.O_DIRECTORY|os.O_NOFOLLOW)
if os.fstat(fd).st_uid!=os.getuid(): raise SystemExit('Unexpected .ssh owner')
os.fchmod(fd,0o700)
with os.fdopen(os.open('authorized_keys',os.O_RDWR|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=fd),'a+b') as f:
    fcntl.flock(f,fcntl.LOCK_EX)
    st=os.fstat(f.fileno())
    if st.st_uid!=os.getuid() or st.st_nlink!=1: raise SystemExit('Check authorized_keys owner or links')
    os.fchmod(f.fileno(),0o600)
    f.seek(0)
    old=f.read()
    for line in sys.stdin.buffer:
        if line.split()[1] not in old.split():
            if old and not old.endswith(b'\\n'): f.write(b'\\n')
            f.write(line)
            old+=line
    f.flush()
    os.fsync(f.fileno())
print('Acer and iPhone public keys present.')
"""


def selected():
    folder = Path.home()/'.ssh'
    acer = (folder/'id_ed25519.pub').read_text().split()[:2]
    phone = {tuple(line.split()[:2]) for line in (folder/'authorized_keys').read_text().splitlines()
             if line.startswith('ssh-ed25519 ') and 'iphone' in line.lower() and 'termius' in line.lower()}
    if len(phone)!=1 or acer[0]!='ssh-ed25519':
        raise SystemExit('Check public key selection.')
    return (' '.join(acer)+' Acer\n'+' '.join(phone.pop())+' iPhone-Termius\n').encode()


def main():
    if sys.argv[1:] not in ([], ['--restore']):
        raise SystemExit('Use connect.py or connect.py --restore')
    code = Path(__file__).with_name('install.py').read_text()
    compile(code, 'install.py', 'exec')
    command = shlex.join(['sudo', '/usr/bin/python3', '-IB', '-c', code, *sys.argv[1:]])
    with tempfile.TemporaryDirectory() as tmp:
        ssh = ['ssh','-oStrictHostKeyChecking=yes','-oForwardAgent=no',
               '-oClearAllForwardings=yes','-oConnectTimeout=10','-S',tmp+'/mux']
        dest = 'ddropkick@@LIVE_IP@'
        try:
            if not sys.argv[1:]:
                subprocess.run(ssh+['-T','-oControlMaster=auto','-oControlPersist=90',dest,
                                    shlex.join(['python3','-IB','-c',ADD])],input=selected(),check=True)
            return subprocess.run(ssh+['-tt',dest,command]).returncode
        finally:
            subprocess.run(ssh+['-O','exit',dest],capture_output=True)


if __name__ == '__main__':
    sys.exit(main())
