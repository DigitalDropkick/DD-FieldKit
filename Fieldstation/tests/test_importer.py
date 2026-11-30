import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "import_existing_vm.py"
SPEC = importlib.util.spec_from_file_location("fieldstation_importer", MODULE_PATH)
imp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(imp)


BASE_XML = """<domain type='kvm'>
  <name>DDK-FieldStation</name>
  <uuid>93323518-95ad-4f63-8724-e586535db86d</uuid>
  <os><type arch='x86_64' machine='pc-q35-9.2'>hvm</type><boot dev='hd'/></os>
  <cpu mode='host-passthrough'/>
  <devices>
    <disk type='file' device='disk'>
      <driver name='qemu' type='raw'/><source file='/media/test/VM/disk.raw'/>
      <target dev='vda' bus='virtio'/><backingStore/>
    </disk>
    <controller type='pci' model='pcie-root'/>
    <controller type='sata' index='0'/>
    <interface type='network'><source network='default'/><mac address='52:54:00:12:34:56'/><model type='virtio'/></interface>
    <graphics type='spice' autoport='yes'/><video><model type='qxl'/></video>
  </devices>
</domain>"""


def add_device(xml, text):
    return xml.replace("</devices>", text + "</devices>")


def uefi_xml():
    return BASE_XML.replace("</os>", "<loader readonly='yes' type='pflash' format='raw'>/usr/share/OVMF/OVMF_CODE.fd</loader>"
                            "<nvram format='raw'>/var/lib/libvirt/qemu/nvram/ddk_VARS.fd</nvram></os>")


class DomainParserTests(unittest.TestCase):
    def test_preserves_identity_machine_bus(self):
        result = imp.parse_domain_xml(BASE_XML, "DDK-FieldStation")
        vm = result["vm"]
        self.assertEqual(vm["machine"], "pc-q35-9.2")
        self.assertEqual(vm["disk_bus"], "virtio")
        self.assertEqual(vm["mac"], "52:54:00:12:34:56")
        self.assertEqual(vm["uuid"], "93323518-95ad-4f63-8724-e586535db86d")
        self.assertEqual(vm["firmware"], {"type": "bios"})
        self.assertEqual(result["disk_source"], "/media/test/VM/disk.raw")

    def test_uefi_preserves_source_not_fresh_template(self):
        result = imp.parse_domain_xml(uefi_xml())
        self.assertEqual(result["firmware_sources"]["vars"], "/var/lib/libvirt/qemu/nvram/ddk_VARS.fd")
        self.assertEqual(result["vm"]["firmware"]["vars"], "Fieldstation/state/OVMF_VARS.fd")

    def test_new_nvram_source_syntax(self):
        xml = uefi_xml().replace("<nvram format='raw'>/var/lib/libvirt/qemu/nvram/ddk_VARS.fd</nvram>",
                                 "<nvram type='file' format='raw'><source file='/tmp/existing.fd'/></nvram>")
        self.assertEqual(imp.parse_domain_xml(xml)["firmware_sources"]["vars"], "/tmp/existing.fd")

    def test_empty_cdrom_is_allowed(self):
        self.assertTrue(imp.parse_domain_xml(add_device(BASE_XML, "<disk type='file' device='cdrom'><readonly/></disk>")))

    def test_rejects_unsupported_and_dangerous_xml(self):
        fixtures = {
            "qcow2": BASE_XML.replace("type='raw'", "type='qcow2'"),
            "block-device": BASE_XML.replace("<disk type='file'", "<disk type='block'"),
            "two-disks": add_device(BASE_XML, "<disk type='file' device='disk'/>"),
            "iso-attached": add_device(BASE_XML, "<disk type='file' device='cdrom'><source file='/tmp/install.iso'/></disk>"),
            "hostdev": add_device(BASE_XML, "<hostdev type='pci'/>"),
            "tpm": add_device(BASE_XML, "<tpm model='tpm-crb'/>"),
            "shared-files": add_device(BASE_XML, "<filesystem type='mount'/>"),
            "backing-chain": BASE_XML.replace("<backingStore/>", "<backingStore type='file'><source file='/tmp/base.raw'/></backingStore>"),
            "encrypted": BASE_XML.replace("<backingStore/>", "<encryption format='luks'/>"),
            "shareable": BASE_XML.replace("<backingStore/>", "<shareable/>"),
            "scsi-bus": BASE_XML.replace("bus='virtio'", "bus='scsi'"),
            "scsi-controller": add_device(BASE_XML, "<controller type='scsi' model='virtio-scsi'/>"),
            "passthrough-network": BASE_XML.replace("<interface type='network'>", "<interface type='direct'>"),
            "cpu-requirement": BASE_XML.replace("<cpu mode='host-passthrough'/>", "<cpu><feature name='avx512f' policy='require'/></cpu>"),
            "kernel-boot": BASE_XML.replace("</os>", "<kernel>/tmp/kernel</kernel></os>"),
            "network-boot": BASE_XML.replace("dev='hd'", "dev='network'"),
            "arm-guest": BASE_XML.replace("arch='x86_64'", "arch='aarch64'"),
            "invalid-machine": BASE_XML.replace("pc-q35-9.2", "pc -kernel /bad"),
            "relative-disk": BASE_XML.replace("/media/test/VM/disk.raw", "VM/disk.raw"),
            "no-uuid": BASE_XML.replace("<uuid>93323518-95ad-4f63-8724-e586535db86d</uuid>", ""),
            "xml-entity": "<!DOCTYPE domain [<!ENTITY x SYSTEM 'file:///etc/passwd'>]>" + BASE_XML,
            "qemu-hook": BASE_XML.replace("<domain type='kvm'>", "<domain type='kvm' xmlns:qemu='http://libvirt.org/schemas/domain/qemu/1.0'>").replace("</domain>", "<qemu:commandline><qemu:arg value='-kernel'/></qemu:commandline></domain>"),
        }
        for label, xml in fixtures.items():
            with self.subTest(label=label), self.assertRaises(imp.ImportFailure):
                imp.parse_domain_xml(xml)

    def test_rejects_secure_or_ambiguous_firmware(self):
        fixtures = [
            uefi_xml().replace("readonly='yes'", "readonly='yes' secure='yes'"),
            uefi_xml().replace("OVMF_CODE.fd", "OVMF_CODE_4M.secboot.fd"),
            uefi_xml().replace("format='raw'", "format='qcow2'"),
            uefi_xml().replace("</os>", "<firmware><feature name='secure-boot' enabled='yes'/></firmware></os>"),
            uefi_xml().replace("<nvram format='raw'>/var/lib/libvirt/qemu/nvram/ddk_VARS.fd</nvram>", ""),
            uefi_xml().replace("<nvram format='raw'>/var/lib/libvirt/qemu/nvram/ddk_VARS.fd</nvram>", "<nvram template='/template.fd'/>"),
            uefi_xml().replace("<devices>", "<features><smm state='on'/></features><devices>"),
        ]
        for xml in fixtures:
            with self.subTest(xml=xml), self.assertRaises(imp.ImportFailure):
                imp.parse_domain_xml(xml)


class PathAndImageTests(unittest.TestCase):
    def test_image_must_be_regular_and_within_drive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            drive = root / "drive"
            drive.mkdir()
            disk = drive / "disk with spaces.raw"
            disk.write_bytes(b"x" * 1024)
            outside = root / "outside.raw"
            outside.write_bytes(b"x")
            self.assertEqual(imp.resolve_regular_file(disk, within=drive), disk)
            for candidate in (outside, drive):
                with self.assertRaises(imp.ImportFailure):
                    imp.resolve_regular_file(candidate, within=drive)
            link = drive / "escape.raw"
            link.symlink_to(outside)
            with self.assertRaises(imp.ImportFailure):
                imp.resolve_regular_file(link, within=drive)

    def test_destination_escape_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            drive = root / "drive"
            drive.mkdir()
            outside = root / "outside"
            outside.mkdir()
            (drive / "escape").symlink_to(outside, target_is_directory=True)
            for relative in ("../outside/file", "/tmp/file", "escape/file"):
                with self.assertRaises(imp.ImportFailure):
                    imp.safe_destination(drive, relative)

    def test_qemu_info_rejects_chain_and_mismatch(self):
        path = Path("/vm.raw")
        valid = {"format": "raw", "virtual-size": 4096}
        self.assertEqual(imp.validate_qemu_info([valid], path), valid)
        for data in ([valid, valid], {"format": "qcow2", "virtual-size": 4096},
                     {**valid, "backing-filename": "base.raw"}, {**valid, "encrypted": True},
                     {"format": "raw", "virtual-size": 0}):
            with self.assertRaises(imp.ImportFailure):
                imp.validate_qemu_info(data, path)

    def test_existing_nvram_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.fd"
            destination = root / "existing.fd"
            source.write_bytes(b"a" * 1024)
            destination.write_bytes(b"b" * 1024)
            with patch.object(imp.shutil, "which", return_value=None):
                evidence = imp.file_evidence(source)
            with self.assertRaises(imp.ImportFailure):
                imp.copy_verified_firmware(destination, evidence)
            self.assertEqual(destination.read_bytes(), b"b" * 1024)
            destination.unlink()
            self.assertTrue(imp.copy_verified_firmware(destination, evidence))
            self.assertFalse(imp.copy_verified_firmware(destination, evidence))
            self.assertEqual(destination.read_bytes(), source.read_bytes())


class LibvirtSafetyTests(unittest.TestCase):
    @staticmethod
    def result(stdout="", code=0, stderr=""):
        return subprocess.CompletedProcess([], code, stdout, stderr)

    def test_ambiguous_domain_rejected(self):
        with patch.object(imp, "virsh", return_value=self.result("DDK-FieldStation\n")):
            with self.assertRaises(imp.ImportFailure):
                imp.select_domain("DDK-FieldStation", None)

    def test_failed_connection_is_not_assumed_empty(self):
        with patch.object(imp, "virsh", side_effect=[self.result("DDK-FieldStation\n"), self.result(code=1, stderr="permission denied")]):
            with self.assertRaises(imp.ImportFailure):
                imp.select_domain("DDK-FieldStation", None)

    def test_running_or_saved_guest_rejected(self):
        with patch.object(imp, "virsh", return_value=self.result("running\n")):
            with self.assertRaises(imp.ImportFailure):
                imp.assert_stopped("qemu:///system", "vm")
        with patch.object(imp, "virsh", side_effect=[self.result("shut off\n"), self.result("Managed save: yes\n")]):
            with self.assertRaises(imp.ImportFailure):
                imp.assert_stopped("qemu:///system", "vm")

    def test_report_only_writes_nothing_and_setup_never_copies_disk(self):
        with tempfile.TemporaryDirectory() as temporary:
            drive = Path(temporary)
            disk = drive / "VM" / "disk.raw"
            disk.parent.mkdir()
            disk.write_bytes(b"disk" * 1024)
            xml = BASE_XML.replace("/media/test/VM/disk.raw", str(disk))

            def fake_virsh(connection, *args, **kwargs):
                if args[0] == "list":
                    return self.result("DDK-FieldStation\n")
                if args[0] == "domstate":
                    return self.result("shut off\n")
                if args[0] == "dominfo":
                    return self.result("Managed save: no\nAutostart: disable\n")
                if args[0] == "dumpxml":
                    return self.result(xml)
                self.fail(f"Unexpected mutating/other virsh call: {args}")

            before = sorted(str(path.relative_to(drive)) for path in drive.rglob("*"))
            with patch.object(imp, "virsh", side_effect=fake_virsh), patch.object(imp.shutil, "which", return_value=None):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    status = imp.main(["--drive", str(drive), "--connection", "qemu:///system", "--report-only"])
                self.assertEqual(status, 0)
                report = json.loads(output.getvalue())
                self.assertTrue(report["report_only"])
                self.assertEqual(before, sorted(str(path.relative_to(drive)) for path in drive.rglob("*")))
                original_disk = disk.read_bytes()
                result = imp.apply_import(report)
                self.assertFalse(result["disk_copied"])
                self.assertEqual(disk.read_bytes(), original_disk)
                config = json.loads((drive / "Fieldstation" / "fieldstation.json").read_text())
                self.assertEqual(config["vm"]["image"], "VM/disk.raw")
                with self.assertRaises(imp.ImportFailure):
                    imp.apply_import(report)
                result2 = imp.apply_import(report, overwrite=True)
                self.assertEqual(len(result2["backups"]), 2)
                config2 = json.loads((drive / "Fieldstation" / "fieldstation.json").read_text())
                self.assertEqual(config["kit_id"], config2["kit_id"])
                self.assertEqual(disk.read_bytes(), original_disk)


if __name__ == "__main__":
    unittest.main()
