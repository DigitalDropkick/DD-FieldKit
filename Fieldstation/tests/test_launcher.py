"""Safety and protocol tests with a simulated QEMU process; no real VM boot."""
import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import core
import fieldstation

RESOURCES = {"hostname":"test-host", "os":"Linux", "architecture":"x86_64", "cpu_threads":4,
             "total_mib":8192, "available_mib":6144, "max_ram_mib":4096, "reserve_mib":2048}


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.drive = Path(self.temp.name) / "drive with spaces,comma"
        (self.drive / "VM").mkdir(parents=True)
        (self.drive / "Fieldstation").mkdir()
        self.image = self.drive / "VM/guest.raw"
        self.image.write_bytes(b"known disk contents; never modify")
        self.config = {"schema_version":1,"kit_id":str(uuid.uuid4()), "display_name":"Test VM",
            "vm":{"image":"VM/guest.raw","format":"raw","architecture":"x86_64", "machine":"pc-q35-9.2",
                  "disk_bus":"virtio","firmware":{"type":"bios"},"nic_model":"virtio-net-pci",
                  "mac":"52:54:00:12:34:56"},"defaults":{"ram_mib":2048,"vcpus":2,"mode":"background"}}
        self.save()
        self.runtime = Path(self.temp.name) / "runtime"
        self.runtime.mkdir()
        self.qemu = self.runtime / "qemu-system-x86_64"
        self.qemu.write_text('#!' + sys.executable + '\n' + r'''
import sys,json
a=sys.argv[1:]
if a==['-machine','help']:
    print('pc-q35-9.2 Test PC\nq35 Test PC\npc Test PC');sys.exit(0)
if a==['-display','help']:
    print('Available display backend types:\ngtk\nsdl\nnone');sys.exit(0)
if a==['--version']:
    print('QEMU simulated test runtime');sys.exit(0)
print(json.dumps({'QMP':{'version':{}}}),flush=True)
for line in sys.stdin:
    m=json.loads(line)
    print(json.dumps({'return':{},'id':m.get('id')}),flush=True)
    if m['execute'] in ('quit','system_powerdown'):sys.exit(0)
''')
        self.qemu.chmod(0o755)
        image_tool = self.runtime / "qemu-img"
        image_tool.write_text('#!' + sys.executable + '\nimport json\nprint(json.dumps({"format":"raw","virtual-size":32}))\n')
        image_tool.chmod(0o755)
        self.data = Path(self.temp.name) / "local"
        self.host = {"kit_id":self.config["kit_id"],"qemu_path":str(self.qemu)}
        self.mocks = [patch.object(core, "host_resources", return_value=RESOURCES),
                      patch.object(core, "local_data_dir", return_value=self.data)]
        for mock in self.mocks:
            mock.start()
            self.addCleanup(mock.stop)

    def save(self):
        (self.drive / "Fieldstation/fieldstation.json").write_text(json.dumps(self.config))

    def test_resource_limits_and_boolean_rejection(self):
        for ram, cpus in ((8192,2),(512,2),(2048,5),(True,2),(2048,False)):
            with self.subTest(ram=ram, cpus=cpus), self.assertRaises(core.FieldstationError):
                core.validate_resources(ram, cpus, RESOURCES)
        core.validate_resources(2048,2,RESOURCES)

    def test_traversal_and_symlink_escape_rejected(self):
        outside = Path(self.temp.name) / "outside.raw"
        outside.write_text("outside")
        for bad in ("../outside.raw", "/etc/passwd", "C:/disk.raw", "VM\\guest.raw"):
            with self.subTest(path=bad), self.assertRaises(core.FieldstationError):
                core.drive_file(self.drive, bad)
        link = self.drive / "VM/link.raw"
        link.symlink_to(outside)
        with self.assertRaises(core.FieldstationError):
            core.drive_file(self.drive, "VM/link.raw")

    def test_missing_prepared_runtime_never_falls_back(self):
        with patch.object(core.shutil, "which", return_value=str(self.qemu)), self.assertRaises(core.FieldstationError):
            core.find_qemu(self.drive, {"qemu_path":str(self.runtime / "missing")})

    def test_acceleration_follows_native_architecture(self):
        self.assertEqual(core.preferred_accelerator("Darwin", "arm64"), "tcg")
        self.assertEqual(core.preferred_accelerator("Darwin", "x86_64"), "hvf")
        self.assertEqual(core.preferred_accelerator("Windows", "x86_64"), "whpx")
        self.assertEqual(core.preferred_accelerator("Linux", "x86_64"), "kvm")

    def test_malformed_configuration_is_an_actionable_error(self):
        original = copy.deepcopy(self.config)
        for key, value in (("vm", None), ("defaults", [])):
            self.config = copy.deepcopy(original)
            self.config[key] = value
            self.save()
            with self.assertRaises(core.FieldstationError):
                core.load_config(self.drive)
        self.config = copy.deepcopy(original)
        self.config['vm']['firmware'] = None
        self.save()
        with self.assertRaises(core.FieldstationError):
            core.load_config(self.drive)

    def test_source_connection_cannot_invoke_remote_transport(self):
        self.config['vm']['source_libvirt']={'host':core.platform.node(),'domain':'DDK-FieldStation','connection':'qemu+ssh://elsewhere/system'}
        self.save()
        with self.assertRaises(core.FieldstationError):
            core.load_config(self.drive)

    def test_secure_libvirt_profile_cannot_use_direct_qemu(self):
        self.config['vm'].update({
            'backend':'libvirt', 'uuid':str(uuid.uuid4()),
            'source_disk':str(self.image),
            'source_libvirt':{'host':core.platform.node(), 'domain':'DDK-FieldStation',
                              'connection':'qemu:///session'},
            'firmware':{'type':'uefi','secure_boot':True,'managed_by':'libvirt'}})
        self.save()
        self.assertEqual(core.load_config(self.drive)['vm']['backend'],'libvirt')
        from libvirt_backend import LibvirtVMManager
        self.assertIsInstance(fieldstation.make_manager(self.drive,self.host),LibvirtVMManager)
        with self.assertRaisesRegex(core.FieldstationError,'libvirt backend'):
            core.build_command(str(self.qemu),self.drive,self.config,2048,2,'background','kvm',RESOURCES)
        self.config['vm']['backend']='qemu'
        self.save()
        with self.assertRaisesRegex(core.FieldstationError,'Secure Boot'):
            core.load_config(self.drive)

    def test_native_profile_requires_pinned_source(self):
        self.config['vm'].update({'backend':'libvirt','uuid':str(uuid.uuid4()),
            'source_libvirt':{'host':core.platform.node(),'domain':'DDK-FieldStation',
                              'connection':'qemu:///session'},
            'firmware':{'type':'uefi','secure_boot':True,'managed_by':'libvirt'}})
        self.save()
        with self.assertRaisesRegex(core.FieldstationError,'source disk'):
            core.load_config(self.drive)

    def test_desktop_close_and_lock_path_protection(self):
        self.assertEqual(core.choose_display(str(self.qemu),'Linux'),'gtk,window-close=off')
        outside=Path(self.temp.name)/'outside-state'
        outside.mkdir()
        (self.drive/'Fieldstation/state').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(core.FieldstationError):
            core.DriveLock(self.drive,self.config['kit_id']).acquire()
        self.assertEqual(list(outside.iterdir()),[])

    def test_command_uses_json_paths_and_no_shell(self):
        command = core.build_command(str(self.qemu), self.drive, self.config, 2048,2,"background","kvm",RESOURCES)
        blocks = [json.loads(command[i+1]) for i,x in enumerate(command) if x == "-blockdev"]
        files = [x["filename"] for x in blocks if "filename" in x]
        self.assertEqual(files,[str(self.image)])
        self.assertNotIn("/dev/sda", command)
        self.assertEqual(command[command.index("-qmp")+1], "stdio")
        self.assertEqual(command[command.index("-display")+1], "none")

    def test_identity_rechecked_at_start(self):
        manager = core.VMManager(self.drive,self.host)
        self.config["kit_id"] = str(uuid.uuid4())
        self.save()
        with self.assertRaisesRegex(core.FieldstationError,"identity"):
            manager.plan(2048,2,"background")

    def test_single_writer_lock(self):
        first = core.DriveLock(self.drive,self.config["kit_id"])
        second = core.DriveLock(self.drive,self.config["kit_id"])
        first.acquire()
        with self.assertRaises(core.FieldstationError):
            second.acquire()
        first.release()
        second.acquire()
        second.release()

    def test_disk_format_mismatch_blocks_start(self):
        self.config["vm"]["format"] = "qcow2"
        self.save()
        manager = core.VMManager(self.drive,self.host)
        with self.assertRaisesRegex(core.FieldstationError,"format"):
            manager.start(2048,2,"background")
        self.assertFalse((self.drive/"Fieldstation/state/vm-running.lock").exists())

    def test_qmp_graceful_shutdown_releases_lock_and_preserves_image(self):
        original = self.image.read_bytes()
        manager = core.VMManager(self.drive,self.host)
        self.assertTrue(manager.readiness()["ready"])
        result = manager.start(2048,2,"background",remember=True)
        self.assertTrue(result["started"])
        self.assertTrue(manager.qmp_ready.wait(3))
        with self.assertRaises(core.FieldstationError):
            manager.start(2048,2,"background")
        if hasattr(os, "getsid"):
            self.assertNotEqual(os.getsid(manager.process.pid),os.getsid(0))
        manager.shutdown()
        self.assertTrue(manager.finished.wait(5))
        self.assertEqual(manager.last_exit,0)
        self.assertFalse((self.drive/"Fieldstation/state/vm-running.lock").exists())
        self.assertEqual(original,self.image.read_bytes())
        self.assertTrue((self.data/self.config['kit_id']/'resources.json').is_file())

    def test_managed_save_rejected_even_when_shut_off(self):
        self.config['vm']['source_libvirt']={'host':core.platform.node(),'domain':'DDK-FieldStation','connection':'qemu:///system'}
        responses=[subprocess.CompletedProcess([],0,'shut off\n',''),subprocess.CompletedProcess([],0,'Managed save: yes\n','')]
        with patch.object(core.shutil,'which',return_value='/usr/bin/virsh'),patch.object(core,'run_capture',side_effect=responses):
            with self.assertRaisesRegex(core.FieldstationError,'managed-save'):
                core.check_original_domain(self.config)

    def test_http_token_origin_and_no_start_on_get(self):
        manager=core.VMManager(self.drive,self.host)
        server=fieldstation.LauncherServer(manager)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with urllib.request.urlopen(server.url) as response:
            html=response.read().decode()
            self.assertIn('Choose resources',html)
            self.assertIn('frame-ancestors',response.headers['Content-Security-Policy'])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(server.origin+'/wrong/state')
        self.assertEqual(caught.exception.code,403)
        request=urllib.request.Request(server.url+'start',data=b'{}',headers={'Content-Type':'application/json','Origin':'https://unrelated.example'})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code,403)
        self.assertIsNone(manager.process)
        request=urllib.request.Request(server.url+'start',data=json.dumps({'ram_mib':99999,'vcpus':2,'mode':'background'}).encode(),headers={'Content-Type':'application/json','Origin':server.origin})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code,400)
        self.assertIsNone(manager.process)


if __name__=='__main__':
    unittest.main()
