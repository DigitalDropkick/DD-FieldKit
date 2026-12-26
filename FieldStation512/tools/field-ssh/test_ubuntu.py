"""Exercise the Ubuntu sync helper with synthetic commands, without touching the VM."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
import ubuntu


class Sync(unittest.TestCase):
    def test_states(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, body in {
                'systemctl': 'if [ "$1" = is-active ]; then exit "$SERVICE"; fi; echo "$@"',
                'ip': 'echo "inet $ADDR/32"',
                'tailscale': 'echo "$STATUS"',
            }.items():
                path = root / name
                path.write_text('#!/bin/sh\n' + body + '\n')
                path.chmod(0o700)
            for service, ip, mode, action in [
                ('0',ubuntu.IP,'Running','start'),
                ('0',ubuntu.IP,'Stopped','stop'),
                ('0',ubuntu.IP,'NeedsLogin','stop'),
                ('0',ubuntu.live.IP,'Running','stop'),
                ('1',ubuntu.IP,'Running','stop'),
                ('0',ubuntu.IP,'Running','start'),
            ]:
                env = dict(os.environ, PATH=folder+':/usr/bin:/bin', SERVICE=service,
                           ADDR=ip, STATUS='{"BackendState":"'+mode+'"}')
                result = subprocess.check_output(['bash','-c',ubuntu.SCRIPT],env=env,text=True)
                self.assertEqual(result.strip(),action+' '+ubuntu.SSH)

    def test_access(self):
        self.assertIn('ListenAddress '+ubuntu.IP,ubuntu.CONFIG)
        self.assertNotIn(ubuntu.live.IP,ubuntu.CONFIG)
        self.assertIn('PermitRootLogin no',ubuntu.CONFIG)
        self.assertIn('AllowUsers ddropkick@@ACER_IP@ ddropkick@@IPHONE_IP@',ubuntu.CONFIG)
        self.assertIn('iifname != "tailscale0" counter drop',ubuntu.live.RULES)
        self.assertLess(ubuntu.UNIT.index('/usr/sbin/nft'),ubuntu.UNIT.index('/usr/sbin/sshd'))


if __name__=='__main__':
    unittest.main()
