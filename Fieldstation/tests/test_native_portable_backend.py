"""Native portable integration across real profile/config/host-install code.

Hypervisor invocations are mocked; these checks exercise the complete observed
device fixture and rejection before any guest-create command can be issued.
"""
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import core
import libvirt_backend
import portable_profile
import install_host_unix
from test_portable_profile import Fixture, KIT_UUID, VM_UUID


class NativePortableTests(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        core.write_json(self.drive / "Fieldstation/fieldstation.json", self.config)
        self.host = {"schema_version": 1, "kit_id": KIT_UUID,
                     "portable_binding": {
                         "schema_version": 1, "runtime": "native", "host": "Acer-U26", "uid": os.getuid(),
                         "domain": "DDK-FieldStation", "uuid": VM_UUID, "kit_id": KIT_UUID,
                         "profile_sha256": self.config["vm"]["profile"]["sha256"],
                         "layout_sha256": portable_profile.layout_hash(self.config),
                         "connection": "qemu:///session"}}

    def environment(self):
        stack = ExitStack()
        stack.enter_context(patch.object(portable_profile.platform, "node", return_value="Acer-U26"))
        stack.enter_context(patch.object(portable_profile.platform, "system", return_value="Linux"))
        stack.enter_context(patch.object(core, "native_host_arch", return_value="x86_64"))
        stack.enter_context(patch.object(libvirt_backend.shutil, "which", return_value="/usr/bin/virsh"))
        stack.enter_context(patch.object(libvirt_backend, "check_portable_runtime_versions"))
        stack.enter_context(patch.object(core, "host_resources", return_value={"max_ram_mib": 16384, "cpu_threads": 16}))
        original_file, original_access = Path.is_file, os.access
        stack.enter_context(patch.object(Path, "is_file", autospec=True,
                                         side_effect=lambda path: str(path) == "/usr/bin/qemu-system-x86_64" or original_file(path)))
        stack.enter_context(patch.object(os, "access", side_effect=lambda path, mode:
                                         str(path) == "/usr/bin/qemu-system-x86_64" or original_access(path, mode)))
        return stack

    def test_real_config_binding_and_profile_produce_preserved_native_plan(self):
        with self.environment():
            manager = libvirt_backend.LibvirtVMManager(self.drive, self.host)
            with patch.object(manager, "_stopped"), patch.object(manager, "_xml", return_value=self.native()):
                config, command, xml, emulator = manager._plan(6144, 3, "background")
        root = ET.fromstring(xml)
        self.assertEqual(config["schema_version"], 2)
        self.assertEqual(len(root.findall("devices/controller")), 20)
        self.assertEqual(root.find("features/smm").get("state"), "on")
        self.assertEqual(root.find("os/loader").get("secure"), "yes")
        self.assertEqual(root.find("devices/tpm/backend/source").get("path"),
                         str(self.drive / self.config["vm"]["tpm"]["state_dir"]))
        self.assertEqual(root.findtext("memory"), str(6144 * 1024))
        self.assertEqual(root.findtext("vcpu"), "3")
        self.assertEqual(command, ["/usr/bin/virsh", "--connect", "qemu:///session", "create", "/dev/stdin", "--validate"])
        self.assertEqual(emulator, "/usr/bin/qemu-system-x86_64")

    def test_definition_swapped_back_to_home_state_after_plan_is_not_started(self):
        good = self.native()
        old = ET.fromstring(good)
        old.find("os/nvram").text = "/home/astro/.config/libvirt/qemu/nvram/DDK-FieldStation_VARS.fd"
        with self.environment():
            manager = libvirt_backend.LibvirtVMManager(self.drive, self.host)
            with patch.object(manager, "_stopped"), \
                 patch.object(manager, "_xml", side_effect=[good, ET.tostring(old, encoding="unicode")]), \
                 patch.object(core, "validate_disk_format"), patch.object(core, "run_capture") as command:
                with self.assertRaises(core.FieldstationError):
                    manager.start(4096, 2, "background")
                command.assert_not_called()
        self.assertFalse((self.drive / "Fieldstation/state/vm-running.lock").exists())

    def test_tpm_removed_between_plan_and_start_is_not_recreated(self):
        good = self.native()
        permanent = self.drive / self.config["vm"]["tpm"]["state_dir"] / "tpm2-00.permall"
        reads = 0
        def source():
            nonlocal reads
            reads += 1
            if reads == 2:
                permanent.unlink()
            return good
        with self.environment():
            manager = libvirt_backend.LibvirtVMManager(self.drive, self.host)
            with patch.object(manager, "_stopped"), patch.object(manager, "_xml", side_effect=source), \
                 patch.object(core, "validate_disk_format"), patch.object(core, "run_capture") as command:
                with self.assertRaisesRegex(core.FieldstationError, "no fresh state"):
                    manager.start(4096, 2, "background")
                command.assert_not_called()
        self.assertFalse(permanent.exists())
        self.assertFalse((self.drive / "Fieldstation/state/vm-running.lock").exists())

    def test_old_host_binding_cannot_start_modified_layout(self):
        changed = copy.deepcopy(self.config)
        changed["vm"]["source_libvirt"]["host"] = "another-source"
        core.write_json(self.drive / "Fieldstation/fieldstation.json", changed)
        with self.environment():
            manager = libvirt_backend.LibvirtVMManager(self.drive, self.host)
            with self.assertRaisesRegex(core.FieldstationError, "identity no longer matches"):
                manager._load()

    def test_local_helper_reinstall_preserves_existing_approved_binding(self):
        # Use source code from the actual kit, a separate fake home, and the real
        # fieldstation/config/profile validators. No watcher is started.
        kit = Path(__file__).resolve().parents[1]
        home = self.drive.parent / (self.drive.name + "-host")
        home.mkdir()
        self.addCleanup(lambda: __import__("shutil").rmtree(home))
        with self.environment(), patch.object(install_host_unix, "read_drive_config", return_value=self.config), \
             patch.object(install_host_unix.time, "sleep"):
            first = install_host_unix.install(kit, self.drive, system="Linux", home=home,
                                              portable_binding=self.host["portable_binding"], start_now=False)
            first_config = json.loads(Path(first["host_config"]).read_text())
            second = install_host_unix.install(kit, self.drive, system="Linux", home=home, start_now=False)
            second_config = json.loads(Path(second["host_config"]).read_text())
        self.assertEqual(first_config["portable_binding"], self.host["portable_binding"])
        self.assertEqual(second_config["portable_binding"], first_config["portable_binding"])
        copied_app = Path(second["host_config"]).parent / "app"
        for name in install_host_unix.APP_FILES:
            self.assertTrue((copied_app / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
