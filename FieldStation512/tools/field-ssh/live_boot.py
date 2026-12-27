#!/usr/bin/python3 -I
"""Acer-only automatic startup for the persistent Live VM."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

DISK = Path('/dev/disk/by-id/virtio-DDK-ACCESS-1')
SIZE = 1024*1024
MAGIC = b'DDK-ACCESS-1\n'
STORE = Path('/run/live/ddk/store')
WORK = Path('/mnt/FieldWork')
EXEC = Path('/usr/local/sbin/ddk-live-boot')
UNIT = Path('/etc/systemd/system/ddk-live-boot.service')
SERVICE = """[Unit]
Description=Start FieldStation SSH on the enrolled Acer
After=network.target
ConditionKernelCommandLine=ddk.saved
ConditionPathExists=/dev/disk/by-id/virtio-DDK-ACCESS-1

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/ddk-live-boot
TimeoutStartSec=180
StandardOutput=null
StandardError=journal
UMask=0077

[Install]
WantedBy=multi-user.target
"""
VAULT = WORK/'.ddk-tailnet'
MOUNT = Path('/run/ddk-private')


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def verify():
    check(os.geteuid()==0 and 'ddk.saved' in Path('/proc/cmdline').read_text().split(),
          'Requires the saved Live session.')
    check(Path('/sys/class/dmi/id/product_name').read_text().strip()=='DDK Live VM','Wrong VM.')
    device=DISK.resolve(strict=True)
    check(device.is_block_device() and (Path('/sys/class/block')/device.name/'serial').read_text().strip()=='DDK-ACCESS-1',
          'Check the dedicated access device.')
    check(run('blockdev','--getsize64',device,capture_output=True).stdout.strip()==str(SIZE).encode(),
          'Unexpected access disk size.')
    check(os.path.ismount(STORE), 'Persistent storage is unavailable.')
    if not os.path.ismount(WORK):
        run('mount','--bind',STORE,WORK)
        run('mount','-o','remount,bind,nodev,nosuid,noexec',WORK)
    check(WORK.samefile(STORE) and not VAULT.is_symlink() and (VAULT/'gocryptfs.conf').is_file(),
          'Use the existing FieldWork identity.')
    check(VAULT.stat().st_uid==0 and not VAULT.stat().st_mode&0o077,'Check vault permissions.')


def seal():
    # Plaintext stays inside the guest between the terminal prompt and systemd.
    with subprocess.Popen(['systemd-ask-password','Live Tailscale vault passphrase:'],
                          stdout=subprocess.PIPE) as prompt:
        blob=run('systemd-creds','encrypt','--with-key=host','--name=live-access','-','-',
                 stdin=prompt.stdout,stdout=subprocess.PIPE).stdout
        check(prompt.wait()==0 and blob,'No credential supplied.')
    return blob


def unlock(blob):
    MOUNT.mkdir(mode=0o700,exist_ok=True)
    check(not os.path.ismount(MOUNT),'Lock the existing session before enrollment.')
    with subprocess.Popen(['systemd-creds','decrypt','--name=live-access','-','-'],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as decoder:
        with subprocess.Popen(['gocryptfs','-quiet','-passfile','/dev/stdin',VAULT,MOUNT],
                              stdin=decoder.stdout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as mount:
            decoder.stdout.close()
            decoder.stdin.write(blob)
            decoder.stdin.close()
            check(decoder.wait()==0 and mount.wait()==0 and os.path.ismount(MOUNT),
                  'Vault unlock failed. Verify the passphrase in the guest.')


def enroll():
    verify()
    check(not any(DISK.read_bytes()), 'Access disk already initialized. No changes made.')
    check(not os.path.ismount(MOUNT),'Use LOCK in the network menu first.')
    blob=seal()
    check(0<len(blob)<16384,'Unexpected credential size.')
    unlock(blob)
    run('umount',MOUNT)
    with DISK.open('r+b',buffering=0) as f:
        check(not any(f.read()),'Access disk changed.')
        f.seek(0)
        record=MAGIC+blob
        check(f.write(record)==len(record),'Incomplete enrollment.')
        os.fsync(f.fileno())


def start():
    import fcntl
    verify()
    with open('/run/ddk-tailnet.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if os.path.ismount(MOUNT):
            return
        for _ in range(60):
            if run('ip','route','show','default',capture_output=True).stdout:
                break
            time.sleep(1)
        else:
            raise SystemExit('No network route.')
        data=DISK.read_bytes().rstrip(b'\0')
        check(data.startswith(MAGIC) and len(data)<16400,'No enrolled access disk.')
        unlock(data[len(MAGIC):])
        try:
            run('systemctl','start','ddk-tailscale.service')
            run('tailscale','up','--timeout=60s','--hostname=ddk-field-live','--ssh=false',
                '--shields-up','--accept-dns=false','--accept-routes=false',stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
            check(run('tailscale','ip','-4',capture_output=True).stdout.strip()==b'@LIVE_IP@','Wrong address.')
            run('systemctl','start','ddk-field-access.service')
            check(b'@LIVE_IP@:22' in run('ss','-Hltn','sport = :22',capture_output=True).stdout,'SSH unavailable.')
            run('tailscale','set','--ssh=false','--shields-up=false')
        except BaseException:
            run('systemctl','stop','ddk-field-access.service','ddk-tailscale.service')
            run('umount',MOUNT)
            raise


if __name__=='__main__':
    if sys.argv[1:]==['--build']:
        check(not '@LIVE_IP@'.startswith('@'), 'Use a rendered copy.')
        target = Path.cwd()/'live-setup.iso'
        check(not target.exists(), 'Choose a fresh build directory.')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'live_boot.py').write_bytes(Path(__file__).read_bytes())
            (root/'go').write_text("""#!/bin/bash
set -e
trap 'read -rp "Press Enter to close. " || true' EXIT
cd "$(dirname "$0")"
echo 'This stores an encrypted unlock credential on the Acer for automatic Live SSH.'
echo 'Keep the Acer and USB secure. Together they can unlock the vault.'
echo 'Cancel with Ctrl+C or enter the vault passphrase at the prompt.'
sudo /usr/bin/python3 -IB live_boot.py --enroll
""")
            run('xorriso','-as','mkisofs','-quiet','-J','-R','-V','LIVEBOOT','-o',target,root)
    elif sys.argv[1:]==['--enroll']:
        check(os.environ.get('SUDO_USER')=='ddropkick','Run from the guest console with sudo.')
        check(not os.environ.get('SSH_CONNECTION'), 'Enroll from the local console.')
        check(Path('/etc/systemd/system/ddk-field-access.service').is_file(),'Install FieldStation SSH first.')
        check(not EXEC.exists() and not UNIT.exists(),'Boot helper already present.')
        enroll()
        run('install','-m','0700',__file__,EXEC)
        UNIT.write_text(SERVICE)
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now',UNIT.name)
        print('Live SSH ready. Automatic startup enabled.')
    elif not sys.argv[1:]:
        start()
