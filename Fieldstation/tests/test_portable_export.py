import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from xml.sax.saxutils import escape


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("ddk_export_portable", ROOT / "tools/export_portable.py")
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)
import state_probe


UUID = "38820cc9-5b2c-4e88-a051-8e17e44d4297"
KIT = "685e008a-9872-4221-a4d3-06e28bc0c386"


def source_xml(disk, files):
    return f'''<domain type="kvm">
      <name>DDK-FieldStation</name><uuid>{UUID}</uuid>
      <memory unit="KiB">8388608</memory><currentMemory unit="KiB">8388608</currentMemory>
      <vcpu placement="static">4</vcpu>
      <os firmware="efi"><type arch="x86_64" machine="pc-q35-10.2">hvm</type>
      <firmware><feature enabled="yes" name="secure-boot"/><feature enabled="yes" name="enrolled-keys"/></firmware>
      <loader readonly="yes" secure="yes" type="pflash" format="raw">{escape(str(files['OVMF_CODE.fd']))}</loader>
      <nvram template="{escape(str(files['OVMF_VARS_TEMPLATE.fd']))}" templateFormat="raw" format="raw">{escape(str(files['OVMF_VARS.fd']))}</nvram><boot dev="hd"/></os>
      <features><acpi/><apic/><smm state="on"/></features><cpu mode="host-model" check="partial"/>
      <devices><emulator>/usr/bin/qemu-system-x86_64</emulator>
      <disk type="file" device="disk"><driver name="qemu" type="raw"/><source file="{escape(str(disk))}"/><target dev="vda" bus="virtio"/></disk>
      <disk type="file" device="cdrom"><driver name="qemu" type="raw"/><target dev="sda" bus="sata"/><readonly/></disk>
      <interface type="user"><mac address="52:54:00:95:a4:4d"/><model type="virtio"/></interface>
      <tpm model="tpm-crb"><backend type="emulator" version="2.0"/></tpm>
      <graphics type="vnc" port="-1" autoport="yes" listen="127.0.0.1"><listen type="address" address="127.0.0.1"/></graphics>
      </devices></domain>'''


class PortableExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.drive = self.work / "drive"
        (self.drive / "Fieldstation").mkdir(parents=True)
        (self.drive / "VM").mkdir()
        self.disk = self.drive / "VM/DDK-FieldStation.raw"
        self.disk.write_bytes(b"existing raw guest disk".ljust(4096, b"\0"))
        self.local = self.work / "local"
        self.local.mkdir()
        self.files = {name: self.local / name for name in
                      ("OVMF_CODE.fd", "OVMF_VARS.fd", "OVMF_VARS_TEMPLATE.fd")}
        self.files["OVMF_CODE.fd"].write_bytes(b"code" * 1024)
        self.files["OVMF_VARS.fd"].write_bytes(b"current variables".ljust(1024, b"\0"))
        self.files["OVMF_VARS_TEMPLATE.fd"].write_bytes(b"template".ljust(1024, b"\0"))
        self.tpm = self.local / "config/libvirt/qemu/swtpm" / UUID / "tpm2"
        self.tpm.mkdir(parents=True)
        (self.tpm / state_probe.PERMANENT).write_bytes(b"existing original TPM secrets")
        (self.tpm / ".lock").write_bytes(b"")
        self.xml = source_xml(self.disk, self.files)
        self.current_xml = self.xml
        self.config = {"schema_version": 1, "kit_id": KIT, "display_name": "DDK Fieldstation",
                       "defaults": {"ram_mib": 4096, "vcpus": 2, "mode": "desktop"},
                       "vm": {"backend": "libvirt", "format": "raw", "architecture": "x86_64",
                              "machine": "pc-q35-10.2", "disk_bus": "virtio", "nic_model": "virtio-net-pci",
                              "mac": "52:54:00:95:a4:4d", "uuid": UUID,
                              "image": "VM/DDK-FieldStation.raw", "source_disk": str(self.disk),
                              "source_libvirt": {"connection": "qemu:///session", "domain": "DDK-FieldStation",
                                                 "host": "test-acer", "user": "astro", "uid": os.getuid()},
                              "firmware": {"type": "uefi", "secure_boot": True, "managed_by": "libvirt"},
                              "tpm_present": True}}
        self.config_path = self.drive / "Fieldstation/fieldstation.json"
        self.config_path.write_text(json.dumps(self.config))
        self.config_bytes = self.config_path.read_bytes()
        self.definitions = []
        self.final = self.drive / "Fieldstation/state" / ("portable-" + UUID)
        self.lock = self.drive / "Fieldstation/state/vm-running.lock"

    def tearDown(self):
        self.temporary.cleanup()

    def virsh(self, *args, input_text=None):
        if args[0] == "define":
            self.definitions.append(input_text)
            self.current_xml = input_text
            return "Domain defined"
        raise AssertionError(args)

    def context(self):
        stack = ExitStack()
        stack.enter_context(patch.object(export, "_source_binding"))
        stack.enter_context(patch.object(export, "stopped"))
        stack.enter_context(patch.object(export, "dump_xml", side_effect=lambda *a: self.current_xml))
        stack.enter_context(patch.object(export, "virsh", side_effect=self.virsh))
        stack.enter_context(patch.object(export, "versions", return_value={"swtpm": "0.10.1"}))
        stack.enter_context(patch.object(export.os.path, "ismount", return_value=True))
        stack.enter_context(patch.object(export.core, "local_data_dir", return_value=self.local / "data"))
        stack.enter_context(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.local / "config")}))
        return stack

    def succeed(self, *, install_helper=False):
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}):
            return export.export_portable(self.drive, install_helper=install_helper)

    def test_success_preserves_state_identity_and_commits_all_three_paths(self):
        old_disk, old_tpm = self.disk.read_bytes(), (self.tpm / state_probe.PERMANENT).read_bytes()
        result = self.succeed()
        updated = json.loads(self.config_path.read_text())
        self.assertEqual(updated["schema_version"], 2)
        self.assertEqual(updated["kit_id"], KIT)
        self.assertEqual(updated["vm"]["source_libvirt"], self.config["vm"]["source_libvirt"])
        self.assertEqual((self.final / "tpm" / state_probe.PERMANENT).read_bytes(), old_tpm)
        self.assertEqual((self.tpm / state_probe.PERMANENT).read_bytes(), old_tpm)
        self.assertEqual(self.disk.read_bytes(), old_disk)
        self.assertEqual((self.final / "OVMF_VARS.fd").read_bytes(), self.files["OVMF_VARS.fd"].read_bytes())
        self.assertIn(str(self.final / "tpm"), self.current_xml)
        self.assertIn(str(self.final / "OVMF_VARS.fd"), self.current_xml)
        self.assertEqual(len(self.definitions), 1)
        self.assertFalse(self.lock.exists())
        self.assertFalse(result["source_vm_started"])
        backup = Path(result["private_source_backup"])
        self.assertEqual((backup / "source-domain.xml").read_text(), self.xml)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
        self.assertEqual((backup / state_probe.PERMANENT).stat().st_mode & 0o777, 0o600)

    def test_copy_probe_failure_prevents_any_source_definition_mutation(self):
        with self.context(), patch.object(state_probe, "probe_tpm_copy", side_effect=state_probe.StateProbeError("AppArmor denied")):
            with self.assertRaisesRegex(export.ExportError, "AppArmor denied"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual(self.config_path.read_bytes(), self.config_bytes)
        self.assertEqual(self.current_xml, self.xml)
        self.assertEqual(self.definitions, [])
        self.assertFalse(self.final.exists())
        self.assertFalse(self.lock.exists())

    def test_definition_failure_after_mutation_is_verified_and_rolled_back(self):
        def define(*args, input_text=None):
            self.virsh(*args, input_text=input_text)
            if len(self.definitions) == 1:
                raise export.ExportError("simulated transport error")
            return "restored"
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "virsh", side_effect=define):
            with self.assertRaisesRegex(export.ExportError, "not committed"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual(len(self.definitions), 2)
        self.assertEqual(self.current_xml, self.xml)
        self.assertEqual(self.config_path.read_bytes(), self.config_bytes)
        self.assertFalse(self.final.exists())
        self.assertFalse(self.lock.exists())

    def test_prepublication_failure_rolls_back_but_postpublication_failure_does_not(self):
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "publish_config", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(export.ExportError, "not committed"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual(self.current_xml, self.xml)
        self.assertFalse(self.final.exists())
        self.definitions.clear()
        def committed_then_error(path, payload):
            path.write_bytes(payload)
            raise OSError("directory sync failed")
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "publish_config", side_effect=committed_then_error):
            with self.assertRaisesRegex(export.ExportError, "committed; the old state was not restored"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual(len(self.definitions), 1)
        self.assertEqual(json.loads(self.config_path.read_text())["schema_version"], 2)
        self.assertTrue(self.final.exists())

    def test_changed_canonical_state_forbids_rollback_and_retains_drive_lock(self):
        def changed_then_error(path, payload):
            (self.final / "tpm" / state_probe.PERMANENT).write_bytes(b"newer canonical TPM")
            raise OSError("uncertain publication")
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "publish_config", side_effect=changed_then_error):
            with self.assertRaisesRegex(export.ExportError, "safe rollback could not be verified"):
                export.export_portable(self.drive, install_helper=False)
        self.assertTrue(self.lock.exists())
        self.assertEqual(len(self.definitions), 1)
        self.assertEqual((self.final / "tpm" / state_probe.PERMANENT).read_bytes(), b"newer canonical TPM")

    def test_schema2_reenrollment_never_recopies_old_home_state(self):
        self.succeed()
        (self.tpm / state_probe.PERMANENT).write_bytes(b"stale old home state")
        (self.final / "tpm" / state_probe.PERMANENT).write_bytes(b"current authoritative state")
        with self.context(), patch.object(state_probe, "probe_tpm_copy") as probe:
            result = export.export_portable(self.drive, install_helper=False)
        probe.assert_not_called()
        self.assertTrue(result["already_portable"])
        self.assertFalse(result["state_recopied"])
        self.assertEqual((self.final / "tpm" / state_probe.PERMANENT).read_bytes(), b"current authoritative state")

    def test_changed_original_nvram_forbids_automatic_rollback(self):
        def change_old_state(path, payload):
            self.files["OVMF_VARS.fd"].write_bytes(b"unexpected original firmware write")
            raise OSError("publication failed")
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "publish_config", side_effect=change_old_state):
            with self.assertRaisesRegex(export.ExportError, "Source firmware/state changed"):
                export.export_portable(self.drive, install_helper=False)
        self.assertTrue(self.lock.exists())
        self.assertEqual(len(self.definitions), 1)
        self.assertTrue(self.final.exists())

    def test_existing_uncommitted_portable_state_is_not_overwritten(self):
        self.final.mkdir(parents=True)
        (self.final / "evidence").write_bytes(b"keep")
        with self.context():
            with self.assertRaisesRegex(export.ExportError, "already exists"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual((self.final / "evidence").read_bytes(), b"keep")
        self.assertEqual(self.definitions, [])

    def test_source_change_during_copy_probe_prevents_define(self):
        def change_source(*args, **kwargs):
            self.files["OVMF_VARS.fd"].write_bytes(b"source changed")
            return {"ok": True}
        with self.context(), patch.object(state_probe, "probe_tpm_copy", side_effect=change_source):
            with self.assertRaisesRegex(export.ExportError, "UEFI bytes changed"):
                export.export_portable(self.drive, install_helper=False)
        self.assertEqual(self.definitions, [])
        self.assertEqual(self.config_path.read_bytes(), self.config_bytes)

    def test_helper_failure_does_not_roll_back_committed_state(self):
        with self.context(), patch.object(state_probe, "probe_tpm_copy", return_value={"ok": True}), \
                patch.object(export, "install_source_helper", side_effect=RuntimeError("helper failed")):
            with self.assertRaisesRegex(export.ExportError, "committed; the old state was not restored"):
                export.export_portable(self.drive)
        self.assertEqual(len(self.definitions), 1)
        self.assertEqual(json.loads(self.config_path.read_text())["schema_version"], 2)
        self.assertTrue(self.final.exists())

    def test_autostart_is_rejected_before_conversion(self):
        with patch.object(export, "virsh", side_effect=["shut off\n", "Managed save: no\nAutostart: enable\n"]):
            with self.assertRaisesRegex(export.ExportError, "autostart.*--disable"):
                export.stopped(UUID)

    def test_original_directory_lock_blocks_a_separate_swtpm_style_writer(self):
        with export.TpmDirectoryLock(self.tpm):
            child = subprocess.run([sys.executable, "-c",
                                    "import fcntl,sys; f=open(sys.argv[1],'r+'); "
                                    "fcntl.lockf(f,fcntl.LOCK_EX|fcntl.LOCK_NB)", str(self.tpm / ".lock")],
                                   capture_output=True)
            self.assertNotEqual(child.returncode, 0)
        with export.TpmDirectoryLock(self.tpm):
            pass


class StateCopyProbeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source, self.scratch, self.local = [self.root / name for name in ("source", "drive", "local")]
        for path in (self.source, self.scratch, self.local):
            path.mkdir()
        (self.source / state_probe.PERMANENT).write_bytes(b"original secret state")

    def tearDown(self):
        self.temporary.cleanup()

    def test_two_cycles_use_disposable_copy_and_leave_source_byte_exact(self):
        seen = []
        def cycle(state, local, number, *unused):
            self.assertTrue(state.is_relative_to(self.scratch))
            self.assertTrue(local.is_relative_to(self.local))
            self.assertNotEqual(state, self.source)
            seen.append((number, (state / state_probe.PERMANENT).read_bytes()))
            (state / state_probe.PERMANENT).write_bytes(b"copy updated by TPM " + str(number).encode())
            return {0x81000001: "public identity hash"}
        with patch.object(state_probe, "_cycle", side_effect=cycle):
            result = state_probe.probe_tpm_copy(self.source, self.scratch, self.local,
                                                swtpm_path=sys.executable, ioctl_path=sys.executable)
        self.assertEqual(seen, [(1, b"original secret state"), (2, b"copy updated by TPM 1")])
        self.assertEqual((self.source / state_probe.PERMANENT).read_bytes(), b"original secret state")
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertFalse(result["manufactured_tpm"])

    def test_reopening_identity_mismatch_is_a_failure(self):
        def different(state, local, number, *unused):
            (state / state_probe.PERMANENT).write_bytes(str(number).encode())
            return {1: "old" if number == 1 else "new"}
        with patch.object(state_probe, "_cycle", side_effect=different):
            with self.assertRaisesRegex(state_probe.StateProbeError, "identities changed"):
                state_probe.probe_tpm_copy(self.source, self.scratch, self.local,
                                           swtpm_path=sys.executable, ioctl_path=sys.executable)

    def test_loading_without_observed_persistent_write_is_not_a_pass(self):
        with patch.object(state_probe, "_cycle", return_value={}):
            with self.assertRaisesRegex(state_probe.StateProbeError, "No persistent TPM state write"):
                state_probe.probe_tpm_copy(self.source, self.scratch, self.local,
                                           swtpm_path=sys.executable, ioctl_path=sys.executable)

    def test_missing_symlink_or_volatile_state_is_rejected(self):
        permanent = self.source / state_probe.PERMANENT
        permanent.unlink()
        with self.assertRaises(state_probe.StateProbeError):
            state_probe.permanent_bytes(self.source)
        target = self.root / "not-state"
        target.write_bytes(b"wrong")
        permanent.symlink_to(target)
        with self.assertRaises(state_probe.StateProbeError):
            state_probe.permanent_bytes(self.source)
        permanent.unlink()
        permanent.write_bytes(b"valid")
        (self.source / "tpm2-00.volatilestate").write_bytes(b"not fully shut down")
        with self.assertRaisesRegex(state_probe.StateProbeError, "saved/volatile"):
            state_probe.permanent_bytes(self.source)


if __name__ == "__main__":
    unittest.main()
