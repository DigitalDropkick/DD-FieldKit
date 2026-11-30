import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("ddk_native_importer", TOOLS / "import_libvirt_host.py")
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


def domain_xml(disk_path):
    from xml.sax.saxutils import escape
    return f'''<domain type="kvm">
      <name>DDK-FieldStation</name><uuid>6a6dd8f0-4afe-4ac2-9b14-01d95a7d37cd</uuid>
      <os firmware="efi"><type arch="x86_64" machine="pc-q35-8.2">hvm</type>
        <firmware><feature enabled="yes" name="secure-boot"/><feature enabled="yes" name="enrolled-keys"/></firmware>
        <loader readonly="yes" secure="yes" type="pflash">/host-only/OVMF_CODE.secboot.fd</loader>
        <nvram>/host-only/existing-vars.fd</nvram></os>
      <cpu mode="host-passthrough"><feature policy="require" name="aes"/></cpu>
      <features><smm state="on"/></features>
      <devices><disk type="file" device="disk"><driver name="qemu" type="raw"/>
        <source file="{escape(str(disk_path), {'"': '&quot;'})}"/><target dev="vda" bus="virtio"/></disk>
        <interface type="user"><mac address="52:54:00:12:34:56"/><model type="virtio"/></interface>
        <tpm model="tpm-crb"><backend type="emulator" version="2.0"/></tpm>
      </devices></domain>'''


class NativeImporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.drive = self.root / "drive"
        (self.drive / "Fieldstation").mkdir(parents=True)
        (self.drive / "VM").mkdir()
        self.disk = self.drive / "VM/DDK-FieldStation.raw"
        self.disk.write_bytes(b"original guest bytes".ljust(1024, b"\0"))
        self.alias = self.root / "existing-bind/VM/DDK-FieldStation.raw"
        self.alias.parent.mkdir(parents=True)
        # A hardlink models the file-identity property shared by a bind mount.
        os.link(self.disk, self.alias)
        self.xml = domain_xml(self.alias)

    def tearDown(self):
        self.temp.cleanup()

    def inspect(self):
        with patch.object(native, "select_domain", return_value=("qemu:///session", [])), \
             patch.object(native, "assert_stopped", return_value={"state":"shut off", "managed_save":False}), \
             patch.object(native, "virsh", return_value=subprocess.CompletedProcess([], 0, self.xml, "")), \
             patch.object(native, "inspect_image", return_value={"verified_by_qemu_img":True, "image":{"format":"raw"}}):
            return native.inspect_native(self.drive)

    def apply(self, report, overwrite=False):
        with patch.object(native, "assert_stopped", return_value={"state":"shut off"}), \
             patch.object(native, "virsh", return_value=subprocess.CompletedProcess([], 0, self.xml, "")):
            return native.apply_native(report, overwrite=overwrite)

    def test_secure_boot_tpm_are_preserved_as_host_managed_metadata(self):
        parsed = native.parse_native_xml(self.xml, "DDK-FieldStation")
        self.assertEqual(parsed["backend"], "libvirt")
        self.assertTrue(parsed["firmware"]["secure_boot"])
        self.assertEqual(parsed["firmware"]["managed_by"], "libvirt")
        self.assertNotIn("vars", parsed["firmware"])
        self.assertTrue(parsed["tpm_present"])
        self.assertEqual(parsed["source_disk"], str(self.alias))

    def test_software_emulated_domain_is_rejected(self):
        xml = self.xml.replace('<domain type="kvm">', '<domain type="qemu">')
        with self.assertRaisesRegex(native.ImportFailure, "KVM domains only"):
            native.parse_native_xml(xml, "DDK-FieldStation")

    def test_alias_must_resolve_to_same_file(self):
        disk, relative = native.resolve_image_identity(self.drive, str(self.alias))
        self.assertEqual(disk, self.disk)
        self.assertEqual(relative, "VM/DDK-FieldStation.raw")

    def test_missing_alias_is_not_replaced_by_candidate(self):
        self.alias.unlink()
        with self.assertRaisesRegex(native.ImportFailure, "identity cannot be proved"):
            native.resolve_image_identity(self.drive, str(self.alias))

    def test_matching_filename_and_size_are_not_enough(self):
        self.alias.unlink()
        self.alias.write_bytes(self.disk.read_bytes())
        with self.assertRaisesRegex(native.ImportFailure, "not the same file"):
            native.resolve_image_identity(self.drive, str(self.alias))

    def test_system_connection_rejected_before_any_query(self):
        with patch.object(native, "select_domain") as select:
            with self.assertRaisesRegex(native.ImportFailure, "user account only"):
                native.inspect_native(self.drive, connection="qemu:///system")
            select.assert_not_called()

    def test_read_only_inspection_does_not_copy_host_state_or_write_config(self):
        report = self.inspect()
        self.assertTrue(report["report_only"])
        self.assertEqual(report["guest_configuration"]["image"], "VM/DDK-FieldStation.raw")
        self.assertFalse(report["firmware_copied"])
        self.assertEqual(list((self.drive / "Fieldstation").iterdir()), [])

    def test_apply_writes_only_config_and_report(self):
        original = self.disk.read_bytes()
        report = self.inspect()
        result = self.apply(report)
        self.assertFalse(result["source_vm_modified"])
        config = json.loads((self.drive / "Fieldstation/fieldstation.json").read_text())
        self.assertEqual(config["vm"]["backend"], "libvirt")
        self.assertEqual(config["vm"]["source_disk"], str(self.alias))
        self.assertEqual(self.disk.read_bytes(), original)
        self.assertEqual({p.name for p in (self.drive / "Fieldstation").iterdir()},
                         {"fieldstation.json", "libvirt-host-import-report.json"})

    def test_changed_domain_rejected_before_writes(self):
        report = self.inspect()
        with patch.object(native, "assert_stopped"), \
             patch.object(native, "virsh", return_value=subprocess.CompletedProcess([], 0, self.xml + "\n", "")):
            with self.assertRaisesRegex(native.ImportFailure, "changed during inspection"):
                native.apply_native(report)
        self.assertEqual(list((self.drive / "Fieldstation").iterdir()), [])

    def test_explicit_upgrade_preserves_kit_id_and_backs_up_same_guest(self):
        report = self.inspect()
        self.apply(report)
        path = self.drive / "Fieldstation/fieldstation.json"
        before = json.loads(path.read_text())
        with self.assertRaises(native.ImportFailure):
            self.apply(report)
        result = self.apply(report, overwrite=True)
        after = json.loads(path.read_text())
        self.assertEqual(before["kit_id"], after["kit_id"])
        self.assertEqual(len(result["backups"]), 2)


if __name__ == "__main__":
    unittest.main()
