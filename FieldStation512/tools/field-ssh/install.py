"""Install on the saved FieldStation guest after the DDKSSH bootstrap."""
import hashlib
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile

USER = 'ddropkick'
IP = '@LIVE_IP@'
HOOK = Path('/usr/local/bin/fieldstation-tailnet')
BACKUP = HOOK.with_name('fieldstation-tailnet.before-ssh')
BASE_SHA = 'd3e9c3bcecb27929d1172cb7540eabf868f1554dac1ba6041cb2b5c6b7369c3c'
CONF = Path('/etc/ddk-field-sshd.conf')
UNIT = Path('/etc/systemd/system/ddk-field-access.service')
CONFIG = f"""Port 22
ListenAddress {IP}
HostKey /etc/ssh/ssh_host_ed25519_key
AllowUsers ddropkick@@ACER_IP@ ddropkick@@IPHONE_IP@
PermitRootLogin no
UsePAM yes
PasswordAuthentication yes
PubkeyAuthentication yes
AuthorizedKeysFile .ssh/authorized_keys
PermitEmptyPasswords no
KbdInteractiveAuthentication no
DisableForwarding yes
MaxAuthTries 3
"""
GUARD = Path('/etc/ddk-field-ssh.nft')
RULES = """add table inet ddk_field_ssh
add chain inet ddk_field_ssh input { type filter hook input priority -10; policy accept; }
flush chain inet ddk_field_ssh input
add rule inet ddk_field_ssh input tcp dport 22 iifname != "tailscale0" counter drop
add rule inet ddk_field_ssh input tcp dport 22 ip saddr { @ACER_IP@, @IPHONE_IP@ } counter return
add rule inet ddk_field_ssh input tcp dport 22 counter drop
"""
SERVICE = """[Unit]
Description=FieldStation SSH after verified Tailscale unlock
BindsTo=ddk-tailscale.service
After=ddk-tailscale.service
ConditionPathIsMountPoint=/run/ddk-private

[Service]
Type=exec
ExecStartPost=/bin/sleep 1
RuntimeDirectory=sshd
RuntimeDirectoryMode=0755
ExecStartPre=/usr/sbin/nft -f /etc/ddk-field-ssh.nft
ExecStartPre=/usr/sbin/sshd -t -f /etc/ddk-field-sshd.conf
ExecStart=/usr/sbin/sshd -D -e -f /etc/ddk-field-sshd.conf
Restart=on-failure
RestartSec=5
"""
START = """if [[ $(tailscale ip -4) == @LIVE_IP@ ]] &&
   systemctl start ddk-field-access.service &&
   ss -H -ltn "sport = :22" | grep -Fq "@LIVE_IP@:22" &&
   tailscale set --ssh=false --shields-up=false; then
    echo 'OpenSSH enabled for ddropkick from the Acer and iPhone.'
else
    systemctl stop ddk-field-access.service || true
    tailscale set --shields-up=true || systemctl stop "$unit"
    fatal 'SSH unavailable. Check ddk-field-access.service locally.'
fi
"""


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def render(original):
    check(hashlib.sha256(original.encode()).hexdigest() == BASE_SHA,
          'Unexpected launcher version. Preserving it for review.')
    return (original.replace('    systemctl stop "$unit"\n    umount "$clear"\n    echo',
                             '    tailscale set --shields-up=true || true\n    systemctl stop "$unit"\n    umount "$clear"\n    echo')
            .replace('Incoming connections blocked.','OpenSSH from Acer and iPhone. Other services follow tailnet policy.')
            .replace('--shields-up --accept-dns', '--ssh=false --shields-up --accept-dns')
            .replace("echo 'Tailscale returned success.", START+"echo 'Tailscale returned success."))


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def write(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as temp:
        temp.write(content)
        temp.flush()
        os.fchmod(temp.fileno(), mode)
        os.fsync(temp.fileno())
    os.replace(temp.name, path)


def prepare_keys(account):
    # Operate as the login user so links or races cannot change privileged files.
    def as_user():
        os.initgroups(USER, account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    run('/bin/bash', '-ec', '''
        umask 077
        cd "$1"
        test -O . && test ! -L .ssh
        mkdir -p .ssh
        test -O .ssh
        chmod 700 .ssh
        cd .ssh
        test ! -L authorized_keys
        if test ! -e authorized_keys; then (set -C; : > authorized_keys); fi
        test -f authorized_keys && test -O authorized_keys
        chmod 600 authorized_keys
    ''', 'prepare', account.pw_dir, preexec_fn=as_user)


PREVIOUS = SERVICE.replace("ExecStartPre=/usr/sbin/nft -f /etc/ddk-field-ssh.nft\n", "")


def install_guard():
    if not GUARD.exists():
        check(run('nft','list','tables',capture_output=True,text=True).stdout.splitlines().count(
            'table inet ddk_field_ssh') == 0, 'Firewall table already managed elsewhere.')
    run('ip','link','show','dev','tailscale0',stdout=subprocess.DEVNULL)
    run('nft','-c','-f','-',input=RULES,text=True)
    write(GUARD, RULES, 0o600)
    run('nft','-f',str(GUARD))


def main(undo=False):
    check(os.geteuid() == 0 and os.environ.get('SUDO_USER') == USER, 'Run with sudo as ddropkick.')
    check(Path('/opt/fieldstation/app/bench.py').is_file() and os.path.ismount('/mnt/FieldWork')
          and 'ddk.ram' not in Path('/proc/cmdline').read_text().split(), 'Saved FieldStation required.')
    check(not HOOK.is_symlink() and not BACKUP.is_symlink(), 'Unexpected launcher link.')
    original = (BACKUP if BACKUP.exists() else HOOK).read_text()
    patched = render(original)
    check(HOOK.read_text() in (original, patched), 'Launcher changed since backup.')
    for path, content in [(CONF, CONFIG), (UNIT, SERVICE), (GUARD, RULES)]:
        check(not path.is_symlink() and (not path.exists() or path.read_text() == content
              or (path == UNIT and path.read_text() == PREVIOUS)),
              'Existing configuration differs. Review before installing.')
    if undo:
        check(BACKUP.is_file(), 'No backup found.')
        write(HOOK, original, 0o755)
        print('Original launcher restored. LOCK locally before removing the SSH guard.')
        return
    check(os.path.ismount('/run/ddk-private'), 'Unlock Tailscale first.')
    check(run('tailscale','ip','-4',capture_output=True,text=True).stdout.strip() == IP, 'Wrong guest IP.')
    for name in ('ssh.service', 'ssh.socket'):
        state = subprocess.run(['systemctl','is-enabled',name],capture_output=True,text=True)
        check(state.stdout.strip() == 'masked', 'Check standard SSH listener masks first.')
    account = pwd.getpwnam(USER)
    run('bash','-n',input=patched,text=True)
    run('visudo','-cq')
    prepare_keys(account)
    if not BACKUP.exists():
        write(BACKUP, original, 0o700)
    write(CONF, CONFIG, 0o600)
    run('/usr/sbin/sshd','-t','-f',str(CONF))
    install_guard()
    write(UNIT, SERVICE, 0o644)
    run('systemd-analyze','verify',str(UNIT))
    run('systemctl','daemon-reload')
    if 'sudo' not in run('id','-nG',USER,capture_output=True,text=True).stdout.split():
        run('usermod','-aG','sudo',USER)
        print('Added sudo group. Reconnect to pick up membership.')
    run('sudo','-n','-l','-U',USER,'/usr/bin/id',stdout=subprocess.DEVNULL)
    write(HOOK, patched, 0o755)
    print('Verified SSH configuration, sudo eligibility and ~/.ssh. Next CONNECT starts SSH.')


if __name__ == '__main__':
    main(sys.argv[1:] == ['--restore'])
