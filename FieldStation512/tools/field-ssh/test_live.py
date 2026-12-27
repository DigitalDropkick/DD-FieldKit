"""Offline tests for encrypted startup and fallback. No live identity required."""
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import subprocess
import install
import live_boot as boot
import render


class Live(TestCase):
    def test_manual(self):
        path=Path(__file__).resolve().parents[2]/'live/project/fieldstation-tailnet'
        script=install.render(path.read_text())
        subprocess.run(['bash','-n'], input=script, text=True, check=True)
        self.assertIn('--ssh=false --shields-up', script)
        self.assertLess(script.index('systemctl start ddk-field-access'),script.index('--shields-up=false'))

    def test_enrollment_safety(self):
        with TemporaryDirectory() as tmp, patch.object(boot,'verify'), patch.object(boot,'seal') as seal:
            disk=Path(tmp)/'media'
            disk.write_bytes(b'already in use')
            with patch.object(boot,'DISK',disk),self.assertRaises(SystemExit):
                boot.enroll()
            seal.assert_not_called()
            self.assertEqual(disk.read_bytes(),b'already in use')

    def test_network(self):
        for fault in ['none','identity','listener','empty']:
            calls=[]
            def fake(*args,**kwargs):
                calls.append(args)
                out=b'default'
                if args[:2]==('tailscale','ip'):
                    out=b'wrong' if fault=='identity' else install.IP.encode()
                if args[0]=='ss':
                    out=b'' if fault=='listener' else (install.IP+':22').encode()
                return CompletedProcess(args,0,stdout=out)
            with TemporaryDirectory() as tmp:
                disk=Path(tmp)/'access'
                disk.write_bytes(b'' if fault=='empty' else boot.MAGIC+b'fixture')
                with patch.object(boot,'verify'),patch.object(boot,'DISK',disk),patch.object(boot,'unlock') as unlock,patch.object(boot,'run',fake),patch('builtins.open',lambda *args:tempfile_handle(tmp)),patch.object(boot.os.path,'ismount',return_value=False):
                    if fault=='none':
                        boot.start()
                    else:
                        with self.assertRaises(SystemExit):
                            boot.start()
                    self.assertEqual(unlock.called,fault!='empty')
                self.assertEqual(('tailscale','set','--ssh=false','--shields-up=false') in calls,fault=='none')
                if fault in ('identity','listener'):
                    self.assertIn(('systemctl','stop','ddk-field-access.service','ddk-tailscale.service'),calls)

    def test_private_copy(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'copy'
            render.render(dest,['100.100.1.'+str(i) for i in range(1,5)])
            for file in dest.glob('*.py'):
                self.assertNotIn('_IP@',file.read_text())
                compile(file.read_text(),str(file),'exec')


def tempfile_handle(tmp):
    return (Path(tmp)/'lock').open('a')


if __name__=='__main__':
    main()
