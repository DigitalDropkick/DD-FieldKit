"""Build the private Ubuntu SSH setup disc or run its installer inside Ubuntu."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import connect
import install as live

IP = '@UBUNTU_IP@'
BASE = Path('/etc/systemd/system')
SYNC = 'ddk-ubuntu-ssh-sync'
SSH = 'ddk-ubuntu-ssh.service'
CONFIG = live.CONFIG.replace(live.IP, IP)
UNIT = live.SERVICE.replace('FieldStation SSH after verified Tailscale unlock','Ubuntu SSH on Tailscale').replace(
    'BindsTo=ddk-tailscale.service\nAfter=ddk-tailscale.service\nConditionPathIsMountPoint=/run/ddk-private',
    'PartOf=tailscaled.service\nAfter=tailscaled.service').replace('Restart=on-failure\nRestartSec=5\n','')
SYNC_UNIT = """[Unit]
Description=Follow Ubuntu Tailscale connectivity for SSH
After=tailscaled.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ddk-ubuntu-ssh-sync
"""
TIMER = """[Unit]
Description=Check Ubuntu SSH on boot and Tailscale reconnect

[Timer]
OnBootSec=5
OnUnitInactiveSec=10
AccuracySec=1

[Install]
WantedBy=timers.target
"""
SCRIPT = f"""#!/bin/bash
set -eu -o pipefail
if systemctl is-active --quiet tailscaled.service &&
   ip -4 -o addr show dev tailscale0 2>/dev/null | grep -Fq 'inet {IP}/' &&
   timeout 5 tailscale status --json | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["BackendState"] != "Running")'
then
    systemctl start {SSH}
else
    systemctl stop {SSH}
fi
"""
FILES = {BASE/SSH:UNIT, BASE/(SYNC+'.service'):SYNC_UNIT, BASE/(SYNC+'.timer'):TIMER,
         Path('/usr/local/sbin')/SYNC:SCRIPT, live.CONF:CONFIG, live.GUARD:live.RULES}


def build(dest):
    src = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for name in ('connect.py','install.py','ubuntu.py'):
            (root/name).write_bytes((src/name).read_bytes())
        (root/'keys.pub').write_bytes(connect.selected())
        (root/'go').write_text("""#!/bin/bash
set -e
trap 'read -rp "Press Enter to close. " || true' EXIT
cd "$(dirname "$0")"
[[ $(id -un) == ddropkick ]] || { echo 'Run as ddropkick in Ubuntu.'; exit 1; }
sudo /usr/bin/python3 -IB ubuntu.py
""")
        live.run('xorriso','-as','mkisofs','-quiet','-J','-R','-V','UBUNTUSSH','-o',str(dest),folder)


def install():
    check, run = live.check, live.run
    check(os.geteuid()==0 and os.environ.get('SUDO_USER')=='ddropkick','Run bash go as ddropkick.')
    check('ID=ubuntu' in Path('/etc/os-release').read_text().splitlines(),'Ubuntu guest required.')
    run('systemd-detect-virt','--vm','--quiet')
    run('systemctl','is-active','--quiet','tailscaled')
    check(run('tailscale','ip','-4',capture_output=True,text=True).stdout.strip()==IP,'Unexpected Ubuntu tailnet IP.')
    check('sudo' in run('id','-nG','ddropkick',capture_output=True,text=True).stdout.split(),'Review sudo group first.')
    check(not os.environ.get('SSH_CONNECTION'),'Run from the guest console.')
    for path,content in FILES.items():
        check(not path.is_symlink() and (not path.exists() or path.read_text()==content),f'Review existing {path}.')
    keys = Path(__file__).with_name('keys.pub').read_bytes()
    check(len(keys.splitlines())==2 and all(k.startswith(b'ssh-ed25519 ') for k in keys.splitlines()),'Check public keys.')
    print('Preparing SSH for the Acer and iPhone on tailscale0 only.',flush=True)
    if not Path('/usr/sbin/nft').exists() or not Path('/usr/sbin/sshd').exists():
        run('apt-get','update')
    check(not run('ss','-Htn','state','established','sport = :22',capture_output=True).stdout,'Existing SSH session, leaving it running.')
    if not Path('/usr/sbin/nft').exists():
        run('apt-get','install','-y','--no-install-recommends','nftables')
    live.install_guard()
    for name in ('ssh.socket','ssh.service'):
        if subprocess.run(['systemctl','is-active','--quiet',name]).returncode==0:
            run('systemctl','stop',name)
        run('systemctl','mask',name)
    for name in ('ssh.socket','ssh.service'):
        check(subprocess.run(['systemctl','is-enabled',name],capture_output=True,text=True).stdout.strip()=='masked','Check SSH masks.')
    if not Path('/usr/sbin/sshd').exists():
        run('apt-get','install','-y','--no-install-recommends','openssh-server',
            env=dict(os.environ,DEBIAN_FRONTEND='noninteractive'))
    run('runuser','-u','ddropkick','--','/usr/bin/python3','-IB','-c',connect.ADD,input=keys)
    for path,content in FILES.items():
        if path!=live.GUARD:
            live.write(path,content,0o755 if path.name==SYNC else 0o600 if path==live.CONF else 0o644)
    run('systemd-analyze','verify',str(BASE/SSH),str(BASE/(SYNC+'.service')),str(BASE/(SYNC+'.timer')))
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','tailscaled.service',SYNC+'.timer')
    run('systemctl','start',SYNC+'.service')
    run('systemctl','is-active','--quiet',SSH)
    check(IP+':22' in run('ss','-Hltn','sport = :22',capture_output=True,text=True).stdout,'Check SSH bind.')
    print('Ordinary SSH only. Other services now follow tailnet policy.',flush=True)
    run('tailscale','set','--ssh=false','--shields-up=false')
    print('Ready: ssh ddropkick@'+IP,flush=True)
    run('ssh-keygen','-lf','/etc/ssh/ssh_host_ed25519_key.pub')


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--build':
        build(Path(sys.argv[2]).resolve())
    else:
        install()
