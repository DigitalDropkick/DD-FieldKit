import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import core
import libvirt_backend as backend


VM_UUID = "38820cc9-5b2c-4e88-a051-8e17e44d4297"
XML = """<domain type='kvm'>
 <name>DDK-FieldStation</name><uuid>38820cc9-5b2c-4e88-a051-8e17e44d4297</uuid>
 <memory unit='KiB'>8388608</memory><currentMemory unit='KiB'>8388608</currentMemory><vcpu placement='static'>4</vcpu>
 <os firmware='efi'><type arch='x86_64' machine='pc-q35-10.2'>hvm</type>
  <firmware><feature enabled='yes' name='enrolled-keys'/><feature enabled='yes' name='secure-boot'/></firmware>
  <loader readonly='yes' secure='yes' type='pflash' format='raw'>/usr/share/OVMF/OVMF_CODE_4M.ms.fd</loader>
  <nvram format='raw'>/home/astro/.config/libvirt/qemu/nvram/DDK-FieldStation_VARS.fd</nvram>
 </os><features><acpi/><apic/><smm state='on'/></features><cpu mode='host-model' check='partial'/>
 <devices><emulator>/usr/bin/qemu-system-x86_64</emulator>
  <disk type='file' device='disk'><driver name='qemu' type='raw'/><source file='SOURCE_DISK'/><target dev='vda' bus='virtio'/><address type='pci' bus='0x04' slot='0x00'/></disk>
  <disk type='file' device='cdrom'><driver name='qemu' type='raw'/><target dev='sda' bus='sata'/><readonly/></disk>
  <controller type='pci' model='pcie-root'/><controller type='sata' index='0'/>
  <interface type='user'><mac address='52:54:00:95:a4:4d'/><model type='virtio'/></interface>
  <graphics type='vnc' port='-1' autoport='yes' listen='127.0.0.1'/>
  <tpm model='tpm-crb'><backend type='emulator' version='2.0'/></tpm>
  <watchdog model='itco' action='reset'/><memballoon model='virtio'/>
 </devices></domain>"""


def config_for(drive, original=None):
    return {"schema_version": 1, "kit_id": "14ba0820-3069-44b9-a6ad-7edb498d1994",
            "vm": {"backend": "libvirt", "uuid": VM_UUID, "image": "VM/guest.raw", "format": "raw",
                   "architecture": "x86_64", "machine": "pc-q35-10.2", "source_disk": str(original or drive / "VM/guest.raw"),
                   "source_libvirt": {"connection": "qemu:///session", "domain": "DDK-FieldStation", "host": "acer"},
                   "firmware": {"managed_by": "libvirt"}}, "defaults": {"ram_mib": 4096, "vcpus": 2}}


class Fixture:
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.drive = Path(self.temporary.name)
        self.disk = self.drive / "VM/guest.raw"
        self.disk.parent.mkdir()
        self.disk.write_bytes(b"guest" * 1024)
        self.config = config_for(self.drive)
        self.xml = XML.replace("SOURCE_DISK", str(self.disk))

    def tearDown(self):
        self.temporary.cleanup()


class RuntimeXMLTests(Fixture, unittest.TestCase):
    def test_one_time_resources_preserve_security_and_device_graph(self):
        output = backend.build_runtime_xml(self.xml, self.config, self.drive, 4096, 2)
        before, after = ET.fromstring(self.xml), ET.fromstring(output)
        for xpath in ("os", "features", "cpu", "devices/tpm", "devices/interface", "devices/graphics", "devices/watchdog", "devices/memballoon"):
            self.assertEqual(ET.tostring(before.find(xpath)), ET.tostring(after.find(xpath)), xpath)
        self.assertEqual(after.findtext("uuid"), VM_UUID)
        self.assertEqual(after.findtext("memory"), str(4096 * 1024))
        self.assertEqual(after.findtext("currentMemory"), str(4096 * 1024))
        self.assertEqual(after.findtext("vcpu"), "2")
        self.assertEqual(self.disk.read_bytes(), b"guest" * 1024)

    def test_samefile_alias_accepted(self):
        alias = self.drive / "alias.raw"
        alias.symlink_to(self.disk)
        xml = self.xml.replace(str(self.disk), str(alias))
        output = ET.fromstring(backend.build_runtime_xml(xml, self.config, self.drive, 4096, 2))
        self.assertEqual(output.find("devices/disk/source").get("file"), str(self.disk))

    def test_missing_mount_requires_imported_exact_source_pin(self):
        missing = "/missing-original-mount/VM/DDK-FieldStation.raw"
        xml = self.xml.replace(str(self.disk), missing)
        with self.assertRaises(core.FieldstationError):
            backend.build_runtime_xml(xml, self.config, self.drive, 4096, 2)
        self.config["vm"]["source_disk"] = missing
        self.assertIn(str(self.disk), backend.build_runtime_xml(xml, self.config, self.drive, 4096, 2))

    def test_existing_different_disk_is_never_substituted(self):
        other = self.drive / "other.raw"
        other.write_bytes(b"other")
        xml = self.xml.replace(str(self.disk), str(other))
        self.config["vm"]["source_disk"] = str(other)
        with self.assertRaises(core.FieldstationError):
            backend.build_runtime_xml(xml, self.config, self.drive, 4096, 2)

    def test_rejects_changed_identity_and_extra_disks(self):
        for changed in (self.xml.replace(VM_UUID, str(__import__("uuid").uuid4())),
                        self.xml.replace("DDK-FieldStation</name>", "Another</name>"),
                        self.xml.replace("arch='x86_64'", "arch='aarch64'"),
                        self.xml.replace("</devices>", "<disk type='file' device='disk'/></devices>"),
                        self.xml.replace("pc-q35-10.2", "pc-q35-9.2")):
            with self.subTest(xml=changed), self.assertRaises(core.FieldstationError):
                backend.build_runtime_xml(changed, self.config, self.drive, 4096, 2)

    def test_fixed_topology_not_silently_changed(self):
        xml = self.xml.replace("<cpu mode='host-model' check='partial'/>", "<cpu mode='host-model'><topology sockets='1' cores='4' threads='1'/></cpu>")
        with self.assertRaises(core.FieldstationError):
            backend.build_runtime_xml(xml, self.config, self.drive, 4096, 2)

    def test_binding_is_session_original_linux_host_only(self):
        with patch.object(backend.platform, "system", return_value="Linux"), patch.object(backend.platform, "node", return_value="acer"), patch.object(core, "native_host_arch", return_value="x86_64"):
            backend.check_binding(self.config)
            wrong = copy.deepcopy(self.config)
            wrong["vm"]["source_libvirt"]["connection"] = "qemu:///system"
            with self.assertRaises(core.FieldstationError):
                backend.check_binding(wrong)
            wrong = copy.deepcopy(self.config)
            wrong["vm"]["source_libvirt"]["uid"] = os.getuid() + 1
            with self.assertRaises(core.FieldstationError):
                backend.check_binding(wrong)
            wrong = copy.deepcopy(self.config)
            wrong["vm"]["source_libvirt"]["host"] = "flux"
            with self.assertRaises(core.FieldstationError):
                backend.check_binding(wrong)


class LifecycleTests(Fixture, unittest.TestCase):
    def manager(self):
        with patch.object(core, "load_config", return_value=self.config):
            manager = backend.LibvirtVMManager(self.drive)
        manager._config = self.config
        manager._virsh_path = "/usr/bin/virsh"
        return manager

    def test_managed_saved_state_rejected(self):
        manager = self.manager()
        with patch.object(manager, "_state", return_value="shut off"), patch.object(manager, "_info", return_value={"persistent": "yes", "managed save": "yes"}):
            with self.assertRaises(core.FieldstationError):
                manager._stopped()

    def test_log_write_failure_cannot_interrupt_lifecycle_setup(self):
        manager = self.manager()
        manager.log_handle = MagicMock()
        manager.log_handle.write.side_effect = OSError("No space left on device")
        manager._log("Domain started")
        self.assertIn("management continues", manager.last_error)
        self.assertIn("No space left", manager.last_error)

    def test_active_uuid_is_pinned_despite_same_kit_config_swap(self):
        manager = self.manager()
        manager._active_config = copy.deepcopy(self.config)
        manager.finished.clear()
        manager._may_be_running = True
        manager.lock = MagicMock()
        changed = copy.deepcopy(self.config)
        changed["vm"]["uuid"] = "93323518-95ad-4f63-8724-e586535db86d"
        with patch.object(core, "load_config", return_value=changed):
            with self.assertRaisesRegex(core.FieldstationError, "changed during"):
                manager._load()
        self.assertEqual(manager._lifecycle_config()["vm"]["uuid"], VM_UUID)
        with patch.object(manager, "_required", return_value="running\n") as required:
            manager._state(force=True)
        required.assert_called_once_with("domstate", VM_UUID, timeout=4)
        manager.lock.release.assert_not_called()

    def test_active_shutdown_works_with_missing_drive_configuration(self):
        manager = self.manager()
        manager._active_config = copy.deepcopy(self.config)
        manager.finished.clear()
        manager.started = True
        manager._may_be_running = True
        with patch.object(core, "load_config", side_effect=FileNotFoundError("drive absent")) as loader, \
             patch.object(manager, "_virsh", return_value=subprocess.CompletedProcess([], 0, "", "")) as virsh:
            manager.shutdown()
        loader.assert_not_called()
        virsh.assert_called_once_with("shutdown", VM_UUID, "--mode", "acpi")

    def test_timeout_keeps_lock_and_never_destroys_vm(self):
        manager = self.manager()
        lock = MagicMock()
        command = ["/usr/bin/virsh", "--connect", "qemu:///session", "create", "/dev/stdin", "--validate"]
        timeout = subprocess.CompletedProcess(command, 127, "", "Command timed out after 30 seconds")
        with patch.object(manager, "_plan", return_value=(self.config, command, self.xml, "/usr/bin/qemu-system-x86_64")), \
             patch.object(manager, "_stopped"), patch.object(manager, "_xml", return_value=self.xml), \
             patch.object(core, "DriveLock", return_value=lock), patch.object(core, "validate_disk_format"), \
             patch.object(core, "validate_resources"), patch.object(core, "host_resources", return_value={}), \
             patch.object(core, "local_data_dir", return_value=self.drive / "hostdata"), \
             patch.object(core, "run_capture", return_value=timeout) as run, patch.object(backend.threading, "Thread"):
            with self.assertRaises(core.FieldstationError):
                manager.start(4096, 2, "background")
            lock.release.assert_not_called()
            self.assertTrue(manager.is_running())
            self.assertFalse(manager.finished.is_set())
            self.assertEqual(run.call_args.args[0], command)
            self.assertIn("<tpm model=\"tpm-crb\">", run.call_args.kwargs["input_text"])
        manager.log_handle.close()

    def test_verified_shutdown_releases_lock(self):
        manager = self.manager()
        manager.lock = MagicMock()
        lock = manager.lock
        manager.finished.clear()
        manager._may_be_running = True
        manager._create_confirmed = True
        with patch.object(manager, "_state", return_value="shut off"), patch.object(manager, "_info", return_value={"managed save": "no"}):
            manager._monitor()
        lock.release.assert_called_once()
        self.assertTrue(manager.finished.is_set())
        self.assertFalse(manager.is_running())

    def test_uncertain_status_retains_lock(self):
        manager = self.manager()
        manager.lock = MagicMock()
        manager.finished.clear()
        manager._may_be_running = True
        with patch.object(manager, "_state", side_effect=core.FieldstationError("daemon unavailable")), \
             patch.object(manager.finished, "wait", side_effect=lambda timeout: manager.finished.set()):
            manager._monitor()
        manager.lock.release.assert_not_called()
        self.assertTrue(manager.is_running())

    def test_shutdown_is_acpi_only(self):
        manager = self.manager()
        manager.started = True
        manager.finished.clear()
        manager._active_config = copy.deepcopy(self.config)
        with patch.object(manager, "_load", return_value=self.config), \
             patch.object(manager, "_virsh", return_value=subprocess.CompletedProcess([], 0, "", "")) as virsh:
            manager.shutdown()
        virsh.assert_called_once_with("shutdown", VM_UUID, "--mode", "acpi")

    def test_externally_started_vm_does_not_trap_or_belong_to_launcher(self):
        manager = self.manager()
        manager._last_state = "running"
        self.assertEqual(manager.process.poll(), 0)
        self.assertTrue(manager.finished.is_set())
        with patch.object(manager, "_load", return_value=self.config), patch.object(manager, "_state", return_value="running"), \
             patch.object(core, "host_resources", return_value={"max_ram_mib": 8192, "cpu_threads": 8}):
            status = manager.readiness()
        self.assertTrue(status["running"])
        self.assertFalse(status["owns_vm"])
        with patch.object(manager, "_virsh") as virsh, self.assertRaisesRegex(core.FieldstationError, "did not start"):
            manager.shutdown()
        virsh.assert_not_called()


if __name__ == "__main__":
    unittest.main()
