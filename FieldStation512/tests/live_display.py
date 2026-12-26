"""Run with python3 -B tests/live_display.py. No attached drive required."""
import sys
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'live/picker/app'),str(root.parent/'Fieldstation/app')]
import dual


class Display(unittest.TestCase):
    def test_primary(self):
        monitors=" 0: +eDP 1366/300x768/180+0+0 eDP\n 1: +*HDMI 1920/530x1080/300-1920+0 HDMI"
        with patch.object(subprocess,'check_output',return_value=monitors):
            args=dual.live_args(Path('/iso'),Path('/disk'),4096,2,Path('/tmp'))
        self.assertIn('virtio-vga,edid=on,xres=1920,yres=1080',args)
        self.assertNotIn('-vga',args)
        self.assertIn('full-screen=on',args[args.index('-display')+1])
        self.assertEqual(args[args.index('-nic')+1],'none')

    def test_no_primary(self):
        with patch.object(subprocess,'check_output',return_value=' 0: +DP 2560/0x1440/0+0+0 DP'):
            self.assertIn('xres=2560,yres=1440',dual.live_video()[1])

    def test_fallback(self):
        for response in ['', ' 0: +DP 7680/0x4320/0+0+0 DP',OSError(),subprocess.TimeoutExpired('xrandr',2)]:
            with patch.object(subprocess,'check_output',side_effect=[response]):
                self.assertEqual(dual.live_video(),['-vga','virtio'])

    def test_templates(self):
        self.assertEqual((root/'live/picker/app/dual.py').read_bytes(),
                         (root/'live/project/picker/dual.py').read_bytes())


if __name__=='__main__':
    unittest.main()
