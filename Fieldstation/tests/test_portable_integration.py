import json
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import core
import fieldstation
import libvirt_backend
import portable_profile
from test_portable_profile import Fixture


class PortableIntegrationTests(unittest.TestCase):
    def test_manual_usb_launch_hands_off_to_trusted_local_app_without_recursion(self):
        fixture = Fixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        core.write_json(fixture.drive / "Fieldstation/fieldstation.json", fixture.config)
        usb_app = fixture.drive / "Fieldstation/app/fieldstation.py"
        usb_app.parent.mkdir()
        usb_app.write_text("# removable bootstrap\n")
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            root = home / ".local/share/ddk-fieldstation" / fixture.config["kit_id"]
            app = root / "app/fieldstation.py"
            app.parent.mkdir(parents=True)
            app.write_text("# enrolled host copy\n")
            recorded_python = home / "bin/python3"
            recorded_python.parent.mkdir()
            recorded_python.write_text("#!/bin/sh\nexit 99\n")
            recorded_python.chmod(0o700)
            host_path = root / "host.json"
            host = {"schema_version": 1, "kit_id": fixture.config["kit_id"],
                    "portable_binding": {
                        "schema_version": 1, "runtime": "docker", "host": "flux-SER9", "uid": os.getuid(),
                        "domain": fixture.config["vm"]["source_libvirt"]["domain"],
                        "uuid": fixture.config["vm"]["uuid"], "kit_id": fixture.config["kit_id"],
                        "profile_sha256": fixture.config["vm"]["profile"]["sha256"],
                        "layout_sha256": portable_profile.layout_hash(fixture.config),
                        "runtime_manifest": str(home / ".local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json")}}
            host_path.write_text(json.dumps(host))
            (root / "install.json").write_text(json.dumps({
                "owner": "Digital Dropkick Fieldstation Host", "schema_version": 1,
                "kit_id": fixture.config["kit_id"], "system": "Linux", "python": str(recorded_python)}))
            argv = [str(usb_app), "--drive", str(fixture.drive), "--dry-run", "--ram", "6144", "--cpus", "3",
                    "--mode", "background", "--no-browser", "--allow-emulation"]
            with patch.object(fieldstation.Path, "home", return_value=home), \
                 patch.object(fieldstation.platform, "node", return_value="flux-SER9"), \
                 patch.object(fieldstation.platform, "system", return_value="Linux"), \
                 patch.object(core, "native_host_arch", return_value="x86_64"), \
                 patch.object(fieldstation.os, "execv") as execute, \
                 patch.object(fieldstation, "make_manager") as make_manager:
                with patch.object(fieldstation, "__file__", str(usb_app)), patch.object(sys, "argv", argv):
                    self.assertEqual(fieldstation.main(), 0)
                make_manager.assert_not_called()
                execute.assert_called_once()
                python, command = execute.call_args.args
                self.assertEqual(python, str(recorded_python))
                self.assertEqual(command[:2], [str(recorded_python), str(app)])
                self.assertEqual(command[command.index("--drive") + 1], str(fixture.drive))
                self.assertEqual(command[command.index("--host-config") + 1], str(host_path))
                for flag in ("--dry-run", "--no-browser", "--allow-emulation"):
                    self.assertIn(flag, command)
                execute.reset_mock()
                manager = Mock()
                manager.plan.return_value = (fixture.config, ["validated-runtime"])
                make_manager.return_value = manager
                with patch.object(fieldstation, "__file__", str(app)), patch.object(sys, "argv", command[1:]), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(fieldstation.main(), 0)
                execute.assert_not_called()
                manager.plan.assert_called_once_with(6144, 3, "background", True)
                # A locally installed app made writable by others is not executed.
                app.chmod(0o666)
                with patch.object(fieldstation, "__file__", str(usb_app)), patch.object(sys, "argv", argv), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(fieldstation.main(), 2)
                execute.assert_not_called()

    def test_lock_replacement_cannot_be_released_by_old_owner(self):
        with tempfile.TemporaryDirectory() as temporary:
            drive = Path(temporary)
            lock = core.DriveLock(drive, "kit")
            lock.acquire()
            owner = core.read_json(lock.path / "owner.json")
            owner["token"] = "replacement-launch-token"
            core.write_json(lock.path / "owner.json", owner)
            lock.release()
            self.assertTrue(lock.path.is_dir())
            self.assertEqual(core.read_json(lock.path / "owner.json")["token"], owner["token"])

    def test_new_lock_releases_normally(self):
        with tempfile.TemporaryDirectory() as temporary:
            lock = core.DriveLock(Path(temporary), "kit")
            lock.acquire()
            self.assertEqual(core.read_json(lock.path / "owner.json")["token"], lock.token)
            lock.release()
            self.assertFalse(lock.path.exists())

    def test_manual_portable_launch_reads_matching_host_enrollment(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            path = home / ".local/share/ddk-fieldstation/kit/host.json"
            path.parent.mkdir(parents=True)
            expected = {"kit_id": "kit", "portable_binding": {"runtime": "docker"}}
            path.write_text(json.dumps(expected))
            config = {"kit_id": "kit", "vm": {"backend": "portable-libvirt"}}
            with patch.object(fieldstation, "load_config", return_value=config), \
                 patch.object(fieldstation.Path, "home", return_value=home), \
                 patch.object(fieldstation.platform, "system", return_value="Linux"):
                self.assertEqual(fieldstation.installed_host_for_drive(Path("/drive")), expected)
                path.unlink()
                with self.assertRaises(core.FieldstationError):
                    fieldstation.installed_host_for_drive(Path("/drive"))

    def test_native_versions_accept_packaging_security_updates(self):
        config = {"vm": {"runtime_requirements": {"qemu": "10.2", "libvirt": "12.0",
                                                  "swtpm": "0.10.1", "libtpms": "0.10.2"}}}
        output = ("qemu-system-x86\t1:10.2.1+ds-1ubuntu3.3\tinstalled\n"
                  "libvirt0\t12.0.0-1ubuntu5.7\tinstalled\n"
                  "swtpm\t0.10.1+ds-1ubuntu3\tinstalled\n"
                  "libtpms0\t0.10.2-2ubuntu1\tinstalled\n")
        with patch.object(core, "run_capture", return_value=subprocess.CompletedProcess([], 0, output, "")):
            libvirt_backend.check_portable_runtime_versions(config)
        with patch.object(core, "run_capture", return_value=subprocess.CompletedProcess([], 0,
                          output.replace("0.10.2-2ubuntu1", "0.9.3-0ubuntu4"), "")):
            with self.assertRaises(core.FieldstationError):
                libvirt_backend.check_portable_runtime_versions(config)

    def test_schema_cannot_relabel_a_portable_profile_as_legacy(self):
        config = {"schema_version": 1, "kit_id": "11111111-1111-4111-8111-111111111111",
                  "vm": {"backend": "portable-libvirt"}}
        with tempfile.TemporaryDirectory() as temporary:
            drive = Path(temporary)
            (drive / "Fieldstation").mkdir()
            core.write_json(drive / "Fieldstation/fieldstation.json", config)
            with self.assertRaisesRegex(core.FieldstationError, "schema"):
                core.load_config(drive)


if __name__ == "__main__":
    unittest.main()
