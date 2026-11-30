"""Reproducible installer transaction checks; no Windows programs are run.

PowerShell shortcut creation and the QEMU version call are mocked. These tests
do not claim to verify Windows Startup, batch execution, WHPX or an actual VM.
"""

import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


KIT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "install_host_windows", KIT / "tools" / "install_host_windows.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class WindowsInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.drive = self.root / "drive with spaces"
        self.kit = self.drive / "Fieldstation"
        (self.kit / "app").mkdir(parents=True)
        for name in ("fieldstation.py", "core.py", "ui.html"):
            (self.kit / "app" / name).write_text("fixture application\n")
        self.kit_id = "a7bfbbd8-1f57-40c3-9ad9-1511247d0de1"
        self.config = {"schema_version": 1, "kit_id": self.kit_id}
        (self.kit / "fieldstation.json").write_text(json.dumps(self.config))
        (self.drive / "VM").mkdir()
        self.disk = self.drive / "VM" / "DDK-FieldStation.raw"
        self.disk.write_bytes(b"existing guest disk must stay unchanged")
        self.installed = self.root / "Local App Data" / self.kit_id
        self.shortcut = self.root / "Startup" / f"DDK-Fieldstation-{self.kit_id}.lnk"

    def tearDown(self):
        self.temp.cleanup()

    def do_install(self, *, portable=False, fail_shortcut=False):
        runtime = self.kit / "runtime/windows-x86_64" if portable else self.root / "host runtime"
        python_dir = runtime / "python"
        qemu_dir = runtime / "qemu"
        python_dir.mkdir(parents=True, exist_ok=True)
        qemu_dir.mkdir(parents=True, exist_ok=True)
        for name in ("python.exe", "pythonw.exe"):
            (python_dir / name).write_bytes(b"mock interpreter")
        if portable:
            (python_dir / "python314._pth").write_text("python314.zip\n.\n")
            (python_dir / "python314.zip").write_bytes(b"mock stdlib")
        qemu = qemu_dir / "qemu-system-x86_64.exe"
        qemu.write_bytes(b"mock QEMU")
        (qemu_dir / "dependency.dll").write_bytes(b"required DLL")
        (qemu_dir / "share").mkdir(exist_ok=True)
        (qemu_dir / "share/bios.bin").write_bytes(b"required firmware")

        def create_shortcut(script):
            pending = self.installed / ".startup-pending.lnk"
            self.assertIn(str(pending), script)
            self.assertIn(str(self.installed / "app/fieldstation.py"), script)
            self.assertNotIn(str(self.kit / "app/fieldstation.py"), script)
            self.assertIn("--watch --host-config", script)
            pending.write_bytes(b"owned shortcut fixture")
            if fail_shortcut:
                raise module.SetupError("Simulated failure after partial shortcut write")

        args = argparse.Namespace(qemu=str(qemu), no_start=True)
        version = subprocess.CompletedProcess([], 0, "QEMU emulator version fixture\n", "")
        with patch.object(module.sys, "executable", str(python_dir / "python.exe")), \
                patch.object(module.subprocess, "run", return_value=version), \
                patch.object(module, "run_powershell", side_effect=create_shortcut), \
                contextlib.redirect_stdout(io.StringIO()):
            module.install(args, self.kit, self.drive, self.kit_id, self.installed, self.shortcut)
        return qemu, python_dir

    def test_kit_identity_requires_canonical_uuid(self):
        self.assertEqual(module.kit_identity(self.kit), self.kit_id)
        for bad in ("../../outside", self.kit_id.upper(), self.kit_id.replace("-", ""), None):
            with self.subTest(value=bad):
                self.config["kit_id"] = bad
                (self.kit / "fieldstation.json").write_text(json.dumps(self.config))
                with self.assertRaises(module.SetupError):
                    module.kit_identity(self.kit)

    def test_libvirt_profile_is_rejected_before_runtime_or_startup_changes(self):
        self.config["vm"] = {
            "backend": "libvirt",
            "source_libvirt": {"host": "acer-fixture", "connection": "qemu:///session"},
        }
        (self.kit / "fieldstation.json").write_text(json.dumps(self.config))
        args = argparse.Namespace(qemu=None, no_start=True)
        with patch.object(module, "find_qemu") as find_qemu, \
                patch.object(module, "copy_tree") as copy_tree, \
                patch.object(module, "run_powershell") as powershell, \
                patch.object(module.subprocess, "run") as run:
            with self.assertRaisesRegex(module.SetupError, "acer-fixture"):
                module.install(args, self.kit, self.drive, self.kit_id,
                               self.installed, self.shortcut)
        find_qemu.assert_not_called()
        copy_tree.assert_not_called()
        powershell.assert_not_called()
        run.assert_not_called()
        self.assertFalse(self.installed.parent.exists())
        self.assertFalse(self.shortcut.parent.exists())
        self.assertEqual(self.disk.read_bytes(), b"existing guest disk must stay unchanged")

    def test_host_runtime_installs_local_app_without_copying_guest(self):
        qemu, python_dir = self.do_install()
        host = json.loads((self.installed / "host.json").read_text())
        manifest = json.loads((self.installed / "installation.json").read_text())
        self.assertEqual(host["kit_id"], self.kit_id)
        self.assertEqual(host["known_drive"], str(self.drive))
        self.assertEqual(host["qemu_path"], str(qemu))
        self.assertEqual(manifest["pythonw"], str(python_dir / "pythonw.exe"))
        self.assertFalse(manifest["copied_python"])
        self.assertTrue((self.installed / "app/ui.html").is_file())
        self.assertTrue(self.shortcut.is_file())
        self.assertEqual(self.disk.read_bytes(), b"existing guest disk must stay unchanged")

    def test_usb_runtime_copies_complete_dependencies_locally(self):
        self.do_install(portable=True)
        host = json.loads((self.installed / "host.json").read_text())
        manifest = json.loads((self.installed / "installation.json").read_text())
        self.assertEqual(host["qemu_path"], str(self.installed / "qemu/qemu-system-x86_64.exe"))
        self.assertEqual(manifest["pythonw"], str(self.installed / "python/pythonw.exe"))
        self.assertTrue(manifest["copied_python"])
        self.assertTrue(manifest["copied_qemu"])
        self.assertEqual((self.installed / "python/python314.zip").read_bytes(), b"mock stdlib")
        self.assertEqual((self.installed / "qemu/dependency.dll").read_bytes(), b"required DLL")
        self.assertEqual((self.installed / "qemu/share/bios.bin").read_bytes(), b"required firmware")
        self.assertEqual(self.disk.read_bytes(), b"existing guest disk must stay unchanged")

    def test_uninstall_removes_only_owned_startup_entry(self):
        self.do_install()
        unrelated = self.shortcut.parent / "unrelated.lnk"
        unrelated.write_bytes(b"keep unrelated startup")
        with contextlib.redirect_stdout(io.StringIO()):
            module.uninstall(self.installed, self.shortcut, self.kit_id)
        self.assertFalse(self.shortcut.exists())
        self.assertTrue((self.installed / "host.stop").is_file())
        self.assertTrue((self.installed / "app/fieldstation.py").is_file())
        self.assertEqual(unrelated.read_bytes(), b"keep unrelated startup")
        self.assertEqual(self.disk.read_bytes(), b"existing guest disk must stay unchanged")

    def test_modified_startup_shortcut_is_not_deleted(self):
        self.do_install()
        self.shortcut.write_bytes(b"changed after setup")
        with self.assertRaises(module.SetupError):
            module.uninstall(self.installed, self.shortcut, self.kit_id)
        self.assertEqual(self.shortcut.read_bytes(), b"changed after setup")

    def test_partial_shortcut_failure_rolls_back_only_new_host_copy(self):
        with self.assertRaises(module.SetupError):
            self.do_install(fail_shortcut=True)
        self.assertFalse(self.installed.exists())
        self.assertFalse(self.shortcut.exists())
        self.assertEqual(list(self.installed.parent.glob(".fieldstation-setup-*")), [])
        self.assertTrue((self.kit / "app/fieldstation.py").is_file())
        self.assertEqual(self.disk.read_bytes(), b"existing guest disk must stay unchanged")


if __name__ == "__main__":
    unittest.main()
