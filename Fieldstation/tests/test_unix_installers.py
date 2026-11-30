import importlib.util
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


KIT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("install_host_unix", KIT / "tools" / "install_host_unix.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class UnixInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.drive = self.root / "drive with spaces"
        self.kit = self.drive / "Fieldstation"
        self.home = self.root / 'home with spaces $and%quotes"'
        (self.kit / "app").mkdir(parents=True)
        self.home.mkdir()
        (self.drive / "VM").mkdir()
        self.disk = self.drive / "VM" / "DDK-FieldStation.raw"
        self.disk.write_bytes(b"existing-image-contents")
        for name in module.APP_FILES:
            (self.kit / "app" / name).write_text("# fixture\n", encoding="utf-8")
        self.kit_id = "a7bfbbd8-1f57-40c3-9ad9-1511247d0de1"
        self.config = {"schema_version": 1, "kit_id": self.kit_id,
                       "vm": {"image": "VM/DDK-FieldStation.raw"}}
        (self.kit / "fieldstation.json").write_text(json.dumps(self.config))
        self.qemu = self.root / "host-qemu"
        self.qemu.write_text("#!/bin/sh\nexit 0\n")
        self.qemu.chmod(0o700)

    def tearDown(self):
        self.temp.cleanup()

    def do_install(self, system="Linux"):
        return module.install(self.kit, self.drive, system=system, home=self.home,
                              python_exe=Path(sys.executable), qemu_path=str(self.qemu),
                              start_now=False)

    def test_linux_installs_local_code_and_preserves_guest(self):
        result = self.do_install()
        host = json.loads(Path(result["host_config"]).read_text())
        self.assertEqual(host["known_drive"], str(self.drive))
        self.assertEqual(host["kit_id"], self.kit_id)
        self.assertEqual(host["qemu_path"], str(self.qemu))
        paths = module.paths_for(self.kit_id, "Linux", self.home)
        runner = paths["runner"].read_text()
        self.assertIn(str(paths["app"] / "fieldstation.py"), runner)
        self.assertNotIn(str(self.kit / "app"), runner)
        self.assertEqual(self.disk.read_bytes(), b"existing-image-contents")
        self.assertTrue(Path(result["startup_entry"]).is_file())

    def test_mac_program_arguments_are_not_shell_strings(self):
        result = self.do_install("Darwin")
        plist = plistlib.loads(Path(result["startup_entry"]).read_bytes())
        self.assertIsInstance(plist["ProgramArguments"], list)
        self.assertIn("--watch", plist["ProgramArguments"])
        self.assertEqual(plist["ProgramArguments"][-1], result["host_config"])
        self.assertFalse(plist["KeepAlive"])
        self.assertTrue(plist["RunAtLoad"])

    def test_uninstall_is_scoped_and_does_not_stop_or_delete_guest(self):
        result = self.do_install()
        unrelated = Path(result["startup_entry"]).parent / "unrelated.desktop"
        unrelated.write_text("keep me")
        removed = module.uninstall(self.kit_id, system="Linux", home=self.home)
        paths = module.paths_for(self.kit_id, "Linux", self.home)
        self.assertFalse(paths["startup"].exists())
        self.assertFalse(paths["config"].exists())
        self.assertTrue(paths["stop"].is_file())
        self.assertTrue((paths["app"] / "fieldstation.py").is_file())
        self.assertEqual(unrelated.read_text(), "keep me")
        self.assertEqual(self.disk.read_bytes(), b"existing-image-contents")
        self.assertIn("continues", removed["preserved"])

    def test_reinstall_removes_stop_marker(self):
        self.do_install()
        module.uninstall(self.kit_id, system="Linux", home=self.home)
        with patch.object(module.time, "sleep"):
            self.do_install()
        self.assertFalse(module.paths_for(self.kit_id, "Linux", self.home)["stop"].exists())

    def test_rejects_image_outside_drive(self):
        self.config["vm"]["image"] = "../host-qemu"
        (self.kit / "fieldstation.json").write_text(json.dumps(self.config))
        with self.assertRaises(module.SetupError):
            self.do_install()

    def test_rejects_removable_interpreter_for_persistent_helper(self):
        python = self.kit / "python3"
        python.write_text("fake")
        python.chmod(0o700)
        with self.assertRaises(module.SetupError):
            module.install(self.kit, self.drive, system="Linux", home=self.home,
                           python_exe=python, qemu_path=str(self.qemu), start_now=False)

    def native_config(self, host=None):
        self.config["vm"].update({"backend":"libvirt", "source_libvirt":{
            "connection":"qemu:///session", "host":host or module.platform.node(), "uid":os.getuid()}})
        (self.kit / "fieldstation.json").write_text(json.dumps(self.config))

    def test_native_profile_rejects_other_host_before_any_local_write(self):
        self.native_config(host="another-host")
        with self.assertRaisesRegex(module.SetupError, "not yet portable"):
            self.do_install()
        self.assertEqual(list(self.home.iterdir()), [])

    def test_native_profile_rejects_macos_before_any_local_write(self):
        self.native_config()
        with self.assertRaisesRegex(module.SetupError, "not yet portable"):
            self.do_install("Darwin")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_native_profile_reuses_libvirt_without_qemu_path(self):
        self.native_config()
        with patch.object(module, "find_host_qemu", side_effect=AssertionError("should not need QEMU CLI")):
            result = self.do_install()
        host = json.loads(Path(result["host_config"]).read_text())
        self.assertNotIn("qemu_path", host)

    def test_rejects_unknown_existing_startup_entry(self):
        paths = module.paths_for(self.kit_id, "Linux", self.home)
        paths["startup"].parent.mkdir(parents=True)
        paths["startup"].write_text("unrelated startup entry")
        with self.assertRaises(module.SetupError):
            self.do_install()
        self.assertEqual(paths["startup"].read_text(), "unrelated startup entry")

    def test_desktop_escaping(self):
        self.assertEqual(module.desktop_argument("a b%"), '"a b%%"')
        self.assertIn("\\\\$", module.desktop_argument("a$b"))
        with self.assertRaises(module.SetupError):
            module.desktop_argument("a\nb")

    def test_manual_linux_launcher_forwards_paths_without_shell_expansion(self):
        shutil.copyfile(KIT / "START-Linux.sh", self.kit / "START-Linux.sh")
        (self.kit / "app" / "fieldstation.py").write_text("import json,sys; print(json.dumps(sys.argv[1:]))\n")
        result = subprocess.run(["bash", str(self.kit / "START-Linux.sh"), "--check"],
                                check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout), ["--drive", str(self.drive), "--check"])


if __name__ == "__main__":
    unittest.main()
