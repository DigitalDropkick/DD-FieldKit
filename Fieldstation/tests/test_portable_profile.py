import copy
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import core
import portable_profile as profile


VM_UUID = "38820cc9-5b2c-4e88-a051-8e17e44d4297"
SOURCE_DISK = "/mnt/fieldstation/VM/DDK-FieldStation.raw"
KIT_UUID = "14ba0820-3069-44b9-a6ad-7edb498d1994"


def source_xml():
    ports = "".join(
        f"<controller type='pci' index='{index}' model='pcie-root-port'>"
        f"<model name='pcie-root-port'/><target chassis='{index}' port='0x{15 + index:x}'/>"
        f"<address type='pci' domain='0x0000' bus='0x00' slot='0x{2 + (index - 1) // 8:02x}' "
        f"function='0x{(index - 1) % 8:x}'/></controller>" for index in range(1, 15))
    return f"""<domain type='kvm'>
  <name>DDK-FieldStation</name><uuid>{VM_UUID}</uuid>
  <memory unit='KiB'>8388608</memory><currentMemory unit='KiB'>8388608</currentMemory>
  <vcpu placement='static'>4</vcpu>
  <os firmware='efi'><type arch='x86_64' machine='pc-q35-10.2'>hvm</type>
    <firmware><feature enabled='yes' name='enrolled-keys'/><feature enabled='yes' name='secure-boot'/></firmware>
    <loader readonly='yes' secure='yes' type='pflash' format='raw'>/usr/share/OVMF/OVMF_CODE_4M.ms.fd</loader>
    <nvram template='/usr/share/OVMF/OVMF_VARS_4M.ms.fd' templateFormat='raw' format='raw'>/home/astro/.config/libvirt/qemu/nvram/DDK-FieldStation_VARS.fd</nvram>
    <boot dev='hd'/>
  </os>
  <features><acpi/><apic/><smm state='on'/></features><cpu mode='host-model' check='partial'/>
  <clock offset='utc'><timer name='rtc' tickpolicy='catchup'/><timer name='pit' tickpolicy='delay'/><timer name='hpet' present='no'/></clock>
  <on_poweroff>destroy</on_poweroff><on_reboot>restart</on_reboot><on_crash>destroy</on_crash>
  <pm><suspend-to-mem enabled='no'/><suspend-to-disk enabled='no'/></pm>
  <devices>
    <emulator>/usr/bin/qemu-system-x86_64</emulator>
    <disk type='file' device='disk'><driver name='qemu' type='raw'/><source file='{SOURCE_DISK}'/>
      <target dev='vda' bus='virtio'/><address type='pci' domain='0x0000' bus='0x02' slot='0x00' function='0x0'/></disk>
    <disk type='file' device='cdrom'><driver name='qemu' type='raw'/><target dev='sda' bus='sata'/><readonly/>
      <address type='drive' controller='0' bus='0' target='0' unit='0'/></disk>
    <controller type='usb' index='0' model='ich9-ehci1'><address type='pci' domain='0x0000' bus='0x00' slot='0x1d' function='0x7'/></controller>
    <controller type='usb' index='0' model='ich9-uhci1'><master startport='0'/><address type='pci' domain='0x0000' bus='0x00' slot='0x1d' function='0x0' multifunction='on'/></controller>
    <controller type='usb' index='0' model='ich9-uhci2'><master startport='2'/><address type='pci' domain='0x0000' bus='0x00' slot='0x1d' function='0x1'/></controller>
    <controller type='usb' index='0' model='ich9-uhci3'><master startport='4'/><address type='pci' domain='0x0000' bus='0x00' slot='0x1d' function='0x2'/></controller>
    <controller type='pci' index='0' model='pcie-root'/>{ports}
    <controller type='sata' index='0'><address type='pci' domain='0x0000' bus='0x00' slot='0x1f' function='0x2'/></controller>
    <interface type='user'><mac address='52:54:00:95:a4:4d'/><model type='virtio'/><address type='pci' domain='0x0000' bus='0x01' slot='0x00' function='0x0'/></interface>
    <serial type='pty'><target type='isa-serial' port='0'><model name='isa-serial'/></target></serial>
    <console type='pty'><target type='serial' port='0'/></console>
    <input type='tablet' bus='usb'><address type='usb' bus='0' port='1'/></input>
    <input type='mouse' bus='ps2'/><input type='keyboard' bus='ps2'/>
    <tpm model='tpm-crb'><backend type='emulator' version='2.0'/></tpm>
    <graphics type='vnc' port='-1' autoport='yes' listen='127.0.0.1'><listen type='address' address='127.0.0.1'/></graphics>
    <audio id='1' type='none'/><video><model type='virtio' heads='1' primary='yes'/><address type='pci' domain='0x0000' bus='0x00' slot='0x01' function='0x0'/></video>
    <watchdog model='itco' action='reset'/><memballoon model='virtio'><address type='pci' domain='0x0000' bus='0x03' slot='0x00' function='0x0'/></memballoon>
  </devices>
</domain>"""


def source_config():
    return {"schema_version": 1, "kit_id": KIT_UUID,
            "vm": {"backend": "libvirt", "uuid": VM_UUID, "architecture": "x86_64", "format": "raw",
                   "machine": "pc-q35-10.2", "disk_bus": "virtio", "nic_model": "virtio-net-pci",
                   "mac": "52:54:00:95:a4:4d", "image": "VM/DDK-FieldStation.raw", "source_disk": SOURCE_DISK,
                   "source_libvirt": {"connection": "qemu:///session", "domain": "DDK-FieldStation", "host": "Acer-U26", "user": "astro", "uid": 1000},
                   "firmware": {"type": "uefi", "secure_boot": True, "managed_by": "libvirt"}},
            "defaults": {"ram_mib": 4096, "vcpus": 2, "mode": "desktop"}}


class Fixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.drive = Path(self.tmp.name)
        self.original = source_config()
        self.xml = source_xml()
        self.text = profile.make_profile(self.xml, self.original)
        self.config = copy.deepcopy(self.original)
        self.config["schema_version"] = 2
        vm = self.config["vm"]
        vm["backend"] = "portable-libvirt"
        state = f"Fieldstation/state/portable-{VM_UUID}"
        vm["profile"] = {"path": state + "/domain.xml", "sha256": profile.profile_hash(self.text)}
        vm["firmware"] = {"type": "uefi", "secure_boot": True, "code": state + "/OVMF_CODE.fd",
                          "code_sha256": hashlib.sha256(b"imported-immutable-code").hexdigest(),
                          "vars": state + "/OVMF_VARS.fd", "vars_size": 32,
                          "template": state + "/OVMF_VARS_TEMPLATE.fd"}
        vm["tpm"] = {"model": "tpm-crb", "version": "2.0", "state_dir": state + "/tpm", "state_file": "tpm2-00.permall"}
        vm["runtime_requirements"] = copy.deepcopy(profile.REQUIREMENTS)
        for relative, content in ((vm["image"], b"existing-guest-disk"), (vm["profile"]["path"], self.text.encode()),
                                  (vm["firmware"]["code"], b"imported-immutable-code"),
                                  (vm["firmware"]["vars"], b"V" * 32), (vm["firmware"]["template"], b"T" * 32),
                                  (vm["tpm"]["state_dir"] + "/tpm2-00.permall", b"existing-tpm-state")):
            path = self.drive / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def tearDown(self):
        self.tmp.cleanup()

    def native(self):
        return profile.render_profile(self.config, self.drive, 4096, 2)

    def canonical(self, node):
        return ET.canonicalize(ET.tostring(node, encoding="unicode"), strip_text=True)


class PreservationTests(Fixture, unittest.TestCase):
    def test_complete_original_hardware_preserved(self):
        before, after = ET.fromstring(self.xml), ET.fromstring(self.text)
        for tag in ("features", "cpu", "clock", "pm"):
            self.assertEqual(self.canonical(before.find(tag)), self.canonical(after.find(tag)))
        for tag in ("controller", "interface", "serial", "console", "input", "audio", "video", "watchdog", "memballoon"):
            self.assertEqual([self.canonical(node) for node in before.findall("devices/" + tag)],
                             [self.canonical(node) for node in after.findall("devices/" + tag)], tag)
        self.assertEqual(len(after.findall("devices/controller")), 20)
        self.assertEqual(after.find("os/loader").attrib, before.find("os/loader").attrib)
        self.assertIsNone(after.find("os").get("firmware"))
        self.assertIsNone(after.find("os/firmware"))
        self.assertEqual(after.find("devices/tpm/backend").get("persistent_state"), "yes")

    def test_missing_original_alias_is_accepted_only_with_exact_pin(self):
        with patch.object(Path, "exists", side_effect=AssertionError("make_profile must not stat the missing alias")):
            profile.make_profile(self.xml, self.original)
        changed = self.xml.replace(SOURCE_DISK, "/another-disk.raw")
        with self.assertRaisesRegex(core.FieldstationError, "pinned"):
            profile.make_profile(changed, self.original)

    def test_native_render_changes_only_paths_and_resources(self):
        before_bytes = {path: path.read_bytes() for path in self.drive.rglob("*") if path.is_file()}
        root = ET.fromstring(self.native())
        self.assertEqual(root.findtext("memory"), str(4096 * 1024))
        self.assertEqual(root.findtext("vcpu"), "2")
        self.assertEqual(root.find("devices/disk/source").get("file"), str(self.drive / self.config["vm"]["image"]))
        self.assertNotIn("@", self.native())
        self.assertEqual(root.find("os/loader").get("secure"), "yes")
        self.assertEqual(root.find("features/smm").get("state"), "on")
        for path, data in before_bytes.items():
            self.assertEqual(path.read_bytes(), data)

    def test_container_routes_only_storage_and_display(self):
        root = ET.fromstring(profile.render_profile(self.config, self.drive, 6144, 3,
                                                     guest_root="/fieldstation-drive", container=True))
        self.assertEqual(root.find("devices/graphics").get("listen"), "0.0.0.0")
        self.assertEqual(root.find("devices/graphics/listen").get("address"), "0.0.0.0")
        self.assertEqual(root.find("devices/graphics").get("port"), "5900")
        self.assertEqual(root.find("devices/graphics").get("autoport"), "no")
        self.assertEqual(root.find("devices/tpm/backend/source").get("path"),
                         "/fieldstation-drive/" + self.config["vm"]["tpm"]["state_dir"])
        self.assertEqual(root.find("devices/interface/mac").get("address"), self.config["vm"]["mac"])
        with self.assertRaises(core.FieldstationError):
            profile.render_profile(self.config, self.drive, 4096, 2, guest_root="/host", container=True)

    def test_hash_ignores_indentation_and_attribute_order(self):
        tree = ET.fromstring(self.text)
        for node in tree.iter():
            node.attrib = dict(reversed(list(node.attrib.items())))
        ET.indent(tree)
        self.assertEqual(profile.profile_hash(self.text), profile.profile_hash(ET.tostring(tree, encoding="unicode")))


class RejectionTests(Fixture, unittest.TestCase):
    def test_host_dependent_devices_and_overrides_rejected(self):
        for fragment in ("<filesystem type='mount'><source dir='/etc'/></filesystem>",
                         "<hostdev mode='subsystem' type='usb'/>",
                         "<channel type='unix'><source path='/tmp/socket'/></channel>",
                         "<rng model='virtio'><backend model='random'>/dev/random</backend></rng>",
                         "<qemu:commandline xmlns:qemu='http://libvirt.org/schemas/domain/qemu/1.0'><qemu:arg value='-drive'/></qemu:commandline>"):
            with self.subTest(fragment=fragment), self.assertRaises(core.FieldstationError):
                profile.make_profile(self.xml.replace("</devices>", fragment + "</devices>"), self.original)

    def test_secure_boot_smm_and_tpm_changes_rejected(self):
        for old, new in (("secure='yes'", "secure='no'"), ("state='on'", "state='off'"),
                         ("model='tpm-crb'", "model='tpm-tis'"), ("version='2.0'", "version='1.2'"),
                         ("type='emulator'", "type='passthrough'")):
            with self.subTest(new=new), self.assertRaises(core.FieldstationError):
                profile.make_profile(self.xml.replace(old, new), self.original)

    def test_extra_disk_or_attached_iso_rejected(self):
        changed = self.xml.replace("<target dev='sda'", "<source file='/tmp/install.iso'/><target dev='sda'")
        with self.assertRaisesRegex(core.FieldstationError, "optical"):
            profile.make_profile(changed, self.original)

    def test_entities_and_malformed_xml_rejected(self):
        for text in ("<!DOCTYPE domain [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><domain>&x;</domain>", "<domain>"):
            with self.assertRaises(core.FieldstationError):
                profile.profile_hash(text)

    def test_missing_canonical_state_never_recreated(self):
        path = self.drive / self.config["vm"]["firmware"]["vars"]
        path.unlink()
        with self.assertRaisesRegex(core.FieldstationError, "no fresh state"):
            profile.validate_config(self.config, self.drive)
        self.assertFalse(path.exists())

    def test_mutable_state_content_is_not_pinned_to_old_hash(self):
        variables = self.drive / self.config["vm"]["firmware"]["vars"]
        permanent = self.drive / self.config["vm"]["tpm"]["state_dir"] / "tpm2-00.permall"
        variables.write_bytes(b"X" * 32)
        permanent.write_bytes(b"new valid state produced by later guest use")
        profile.validate_config(self.config, self.drive)

    def test_empty_tpm_and_wrong_nvram_size_rejected(self):
        permanent = self.drive / self.config["vm"]["tpm"]["state_dir"] / "tpm2-00.permall"
        permanent.write_bytes(b"")
        with self.assertRaisesRegex(core.FieldstationError, "empty"):
            profile.validate_config(self.config, self.drive)
        permanent.write_bytes(b"restored test fixture")
        (self.drive / self.config["vm"]["firmware"]["vars"]).write_bytes(b"too short")
        with self.assertRaisesRegex(core.FieldstationError, "size"):
            profile.validate_config(self.config, self.drive)

    def test_immutable_firmware_and_profile_checksums(self):
        firmware = self.drive / self.config["vm"]["firmware"]["code"]
        firmware.write_bytes(b"different-firmware")
        with self.assertRaisesRegex(core.FieldstationError, "firmware code"):
            profile.load_profile(self.config, self.drive)
        firmware.write_bytes(b"imported-immutable-code")
        path = self.drive / self.config["vm"]["profile"]["path"]
        path.write_text(self.text.replace("slot=\"0x01\"", "slot=\"0x05\""))
        with self.assertRaisesRegex(core.FieldstationError, "profile changed"):
            profile.load_profile(self.config, self.drive)

    def test_traversal_symlink_and_hardlink_rejected(self):
        config = copy.deepcopy(self.config)
        config["vm"]["firmware"]["vars"] = "../outside.fd"
        with self.assertRaises(core.FieldstationError):
            profile.validate_config(config, self.drive)
        template = self.drive / self.config["vm"]["firmware"]["template"]
        variables = self.drive / self.config["vm"]["firmware"]["vars"]
        template.unlink()
        template.symlink_to(variables)
        with self.assertRaisesRegex(core.FieldstationError, "symbolic"):
            profile.validate_config(self.config, self.drive)
        template.unlink()
        os.link(variables, template)
        with self.assertRaisesRegex(core.FieldstationError, "distinct"):
            profile.validate_config(self.config, self.drive)

    def test_profile_cannot_escape_tokens_even_with_recomputed_hash(self):
        text = self.text.replace("@TPM_DIR@", "/home/astro/old-tpm")
        path = self.drive / self.config["vm"]["profile"]["path"]
        path.write_text(text)
        self.config["vm"]["profile"]["sha256"] = profile.profile_hash(text)
        with self.assertRaisesRegex(core.FieldstationError, "token"):
            profile.load_profile(self.config, self.drive)


class NativeDefinitionTests(Fixture, unittest.TestCase):
    def test_canonical_native_definition_and_resource_changes(self):
        root = profile.validate_native_definition(self.native(), self.config, self.drive)
        self.assertEqual(root.findtext("uuid"), VM_UUID)
        changed = self.native().replace("4194304", "6291456").replace(">2</vcpu>", ">3</vcpu>")
        profile.validate_native_definition(changed, self.config, self.drive)

    def test_original_home_state_is_never_accepted(self):
        root = ET.fromstring(self.native())
        root.find("os/nvram").text = "/home/astro/.config/libvirt/qemu/nvram/DDK-FieldStation_VARS.fd"
        with self.assertRaises(core.FieldstationError):
            profile.validate_native_definition(ET.tostring(root, encoding="unicode"), self.config, self.drive)

    def test_different_existing_tpm_directory_is_rejected(self):
        other = self.drive / "other-tpm"
        other.mkdir()
        (other / "tpm2-00.permall").write_bytes(b"different identity")
        root = ET.fromstring(self.native())
        root.find("devices/tpm/backend/source").set("path", str(other))
        with self.assertRaisesRegex(core.FieldstationError, "different tpm"):
            profile.validate_native_definition(ET.tostring(root, encoding="unicode"), self.config, self.drive)

    def test_nonresource_hardware_change_is_rejected(self):
        root = ET.fromstring(self.native())
        root.find("devices/video/address").set("slot", "0x05")
        with self.assertRaisesRegex(core.FieldstationError, "non-resource hardware"):
            profile.validate_native_definition(ET.tostring(root, encoding="unicode"), self.config, self.drive)

    def test_nonpersistent_tpm_state_is_rejected(self):
        xml = self.native().replace(' persistent_state="yes"', "")
        with self.assertRaisesRegex(core.FieldstationError, "preserve portable TPM"):
            profile.validate_native_definition(xml, self.config, self.drive)


class BindingTests(Fixture, unittest.TestCase):
    def binding(self, runtime="native"):
        result = {"schema_version": 1, "runtime": runtime, "host": "flux-SER9", "uid": os.getuid(),
                  "domain": "DDK-FieldStation", "uuid": VM_UUID, "kit_id": KIT_UUID,
                  "profile_sha256": self.config["vm"]["profile"]["sha256"],
                  "layout_sha256": profile.layout_hash(self.config)}
        result.update({"connection": "qemu:///session"} if runtime == "native" else
                      {"runtime_manifest": "/home/flux/.local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json"})
        return {"kit_id": KIT_UUID, "portable_binding": result}

    def test_native_and_docker_binding_return_independent_copy(self):
        with patch.object(profile.platform, "node", return_value="flux-SER9"), patch.object(profile.platform, "system", return_value="Linux"), patch.object(core, "native_host_arch", return_value="x86_64"):
            for runtime in ("native", "docker"):
                host = self.binding(runtime)
                approved = profile.check_binding(self.config, host)
                approved["host"] = "elsewhere"
                self.assertEqual(host["portable_binding"]["host"], "flux-SER9")

    def test_cross_host_uid_uuid_profile_and_connection_fail(self):
        with patch.object(profile.platform, "node", return_value="flux-SER9"), patch.object(profile.platform, "system", return_value="Linux"), patch.object(core, "native_host_arch", return_value="x86_64"):
            for key, value in (("host", "Acer-U26"), ("uid", True), ("uid", os.getuid() + 1),
                               ("uuid", KIT_UUID), ("profile_sha256", "0" * 64), ("connection", "qemu:///system")):
                host = self.binding()
                host["portable_binding"][key] = value
                with self.subTest(key=key), self.assertRaises(core.FieldstationError):
                    profile.check_binding(self.config, host)

    def test_changed_firmware_checksum_or_state_path_cannot_reuse_profile_approval(self):
        with patch.object(profile.platform, "node", return_value="flux-SER9"), patch.object(profile.platform, "system", return_value="Linux"), patch.object(core, "native_host_arch", return_value="x86_64"):
            host = self.binding("docker")
            for group, key, value in (("firmware", "code_sha256", "a" * 64),
                                      ("firmware", "vars", "Fieldstation/state/different-vars.fd"),
                                      ("tpm", "state_dir", "Fieldstation/state/different-tpm")):
                config = copy.deepcopy(self.config)
                config["vm"][group][key] = value
                self.assertEqual(config["vm"]["profile"], self.config["vm"]["profile"])
                with self.subTest(key=key), self.assertRaisesRegex(core.FieldstationError, "identity no longer matches"):
                    profile.check_binding(config, host)

    def test_layout_digest_excludes_resource_defaults_and_mutable_state(self):
        digest = profile.layout_hash(self.config)
        self.config["defaults"] = {"ram_mib": 8192, "vcpus": 4, "mode": "background"}
        (self.drive / self.config["vm"]["firmware"]["vars"]).write_bytes(b"N" * 32)
        (self.drive / self.config["vm"]["tpm"]["state_dir"] / "tpm2-00.permall").write_bytes(b"later TPM state")
        self.assertEqual(profile.layout_hash(self.config), digest)


if __name__ == "__main__":
    unittest.main()
