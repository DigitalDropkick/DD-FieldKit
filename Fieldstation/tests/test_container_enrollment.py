"""First enrollment must not look like an unowned existing installation."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "app"))
sys.path.insert(0, str(KIT / "tools"))
import core
import container_backend as backend
import enroll_container_host as enrollment
import install_host_unix as installer
from test_portable_profile import Fixture


class FirstContainerEnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.drive, self.config = self.fixture.drive, self.fixture.config
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "home"
        self.home.mkdir(mode=0o700)
        self.data = self.home / ".local/share/ddk-fieldstation"
        self.manifest = self.data / "runtimes/ubuntu26.04/runtime.json"
        self.image = "sha256:" + "c" * 64
        self.recipe = "d" * 64
        self.container_id = "b" * 64
        self.runtime = {
            "schema_version": 1, "owner": backend.OWNER, "backend": "linux-docker-libvirt",
            "status": "runtime-probe-passed", "host": backend.platform.node(),
            "host_uid": os.getuid(), "host_gid": os.getgid(), "docker_endpoint": backend.ENDPOINT,
            "image_id": self.image, "recipe_sha256": self.recipe,
            "required_machine": "pc-q35-10.2", "probe": {"ok": True},
        }
        core.write_json(self.manifest, self.runtime)
        self.manifest.chmod(0o600)
        self.manifest_before = self.manifest.read_bytes()
        core.write_json(self.drive / "Fieldstation/fieldstation.json", self.config)
        app = self.drive / "Fieldstation/app"
        app.mkdir()
        for name in installer.APP_FILES:
            shutil.copyfile(KIT / "app" / name, app / name)
        self.before = self.drive_files()
        self.paths = installer.paths_for(self.config["kit_id"], "Linux", self.home)
        self.assertFalse(self.paths["root"].exists())
        self.docker = backend.DockerClient(executable="/test/docker")
        self.calls = []
        self.probe_failed = False
        self.removed = False

    def drive_files(self):
        return {str(path.relative_to(self.drive)): path.read_bytes()
                for path in self.drive.rglob("*") if path.is_file()}

    def inventory(self, arguments, **kwargs):
        # Only a read-only empty native inventory is available in this fixture.
        self.assertEqual(arguments[:-1],
                         ["/test/virsh", "--readonly", "--connect", "qemu:///session", "list", "--all"])
        self.assertIn(arguments[-1], {"--uuid", "--name"})
        return subprocess.CompletedProcess(arguments, 0, "", "")

    def docker_run(self, *arguments, **kwargs):
        self.calls.append(arguments)
        output, error, returncode = "", "", 0
        if arguments[0] == "info":
            output = json.dumps({"OSType": "linux", "Architecture": "x86_64",
                                 "Name": socket.gethostname(), "OperatingSystem": "Ubuntu 24.04.5 LTS",
                                 "SecurityOptions": ["name=apparmor", "name=seccomp,profile=builtin"]})
        elif arguments[:2] == ("image", "inspect"):
            self.assertEqual(arguments[2], self.image)
            output = json.dumps([{"Id": self.image, "Architecture": "amd64", "Os": "linux",
                                  "Config": {"Labels": {backend.LABEL_OWNER: backend.OWNER,
                                                        backend.LABEL_RECIPE: self.recipe}}}])
        elif arguments[0] == "ps":
            self.assertIn("label=" + backend.LABEL_UUID + "=" + self.config["vm"]["uuid"], arguments)
        elif arguments[0] == "create":
            self.assertIn("/fieldstation-probe-code/state_probe.py", arguments)
            self.assertNotIn("/fieldstation-control/container_runner.py", arguments)
            labels = [arguments[index + 1] for index, value in enumerate(arguments) if value == "--label"]
            self.labels = dict(value.split("=", 1) for value in labels)
            mounts = [arguments[index + 1] for index, value in enumerate(arguments) if value == "--mount"]
            self.assertEqual(len(mounts), 3)
            parsed = {}
            for mount in mounts:
                fields = dict(part.split("=", 1) for part in mount.split(",") if "=" in part)
                parsed[fields["dst"]] = (Path(fields["src"]), "readonly" in mount.split(","))
            self.local, readonly = parsed["/fieldstation-probe-code"]
            self.assertTrue(readonly)
            self.assertEqual((self.local / "state_probe.py").read_bytes(), (KIT / "app/state_probe.py").read_bytes())
            state, readonly = parsed["/fieldstation-tpm-source"]
            self.assertTrue(readonly)
            self.assertEqual(state, self.drive / self.config["vm"]["tpm"]["state_dir"])
            self.scratch, readonly = parsed["/fieldstation-tpm-scratch"]
            self.assertFalse(readonly)
            self.assertEqual(self.scratch.parent, self.drive / "Fieldstation/state")
            self.kit_root_during_probe = self.paths["root"].exists()
            # Simulate writes made by the external probe only inside its disposable mount.
            disposable = self.scratch / "copy"
            disposable.mkdir()
            (disposable / "tpm2-00.permall").write_bytes(b"disposable updated TPM state")
            output = self.container_id + "\n"
        elif arguments[:2] == ("start", "--attach"):
            self.assertEqual(arguments[2], self.container_id)
            if self.probe_failed:
                returncode, error = 1, "simulated disposable TPM incompatibility"
            else:
                output = json.dumps({"ok": True, "source_bytes_unchanged": True,
                                     "disposable_copy_reopened": True,
                                     "persistent_state_writes_observed": True, "manufactured_tpm": False})
        elif arguments[:2] == ("container", "inspect"):
            self.assertEqual(arguments[2], self.container_id)
            output = json.dumps([{"Id": self.container_id, "Image": self.image,
                                  "Config": {"Labels": self.labels}}])
        elif arguments[:2] == ("rm", "--force"):
            self.assertEqual(arguments[2], self.container_id)
            self.removed = True
        else:
            self.fail("Unexpected external Docker operation: " + repr(arguments))
        return subprocess.CompletedProcess(arguments, returncode, output, error)

    def environment(self):
        stack = ExitStack()
        original_which = shutil.which
        stack.enter_context(patch.object(Path, "home", return_value=self.home))
        stack.enter_context(patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / ".local/share")}))
        stack.enter_context(patch.object(backend, "DockerClient", return_value=self.docker))
        stack.enter_context(patch.object(self.docker, "run", side_effect=self.docker_run))
        stack.enter_context(patch.object(shutil, "which", side_effect=lambda name:
                                        "/test/virsh" if name == "virsh" else original_which(name)))
        stack.enter_context(patch.object(core, "run_capture", side_effect=self.inventory))
        return stack

    def assert_probe_cleaned(self):
        self.assertTrue(self.removed)
        self.assertFalse(self.local.exists())
        self.assertFalse(self.scratch.exists())
        self.assertFalse((self.drive / "Fieldstation/state/vm-running.lock").exists())
        self.assertEqual(self.drive_files(), self.before)
        self.assertEqual(self.manifest.read_bytes(), self.manifest_before)

    def test_first_probe_then_real_install_creates_owned_host_without_guest_changes(self):
        with self.environment():
            result = enrollment.enroll(self.drive, runtime_manifest=self.manifest, start_now=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["runtime"], "docker")
        self.assertFalse(self.kit_root_during_probe)
        self.assertEqual(self.local.parent, self.data / "enrollment-probes")
        installer.validate_existing_install(self.paths, self.config["kit_id"])
        marker = core.read_json(self.paths["manifest"])
        self.assertEqual(marker["owner"], installer.OWNER)
        self.assertEqual(marker["kit_id"], self.config["kit_id"])
        host = core.read_json(self.paths["config"])
        self.assertEqual(host["portable_binding"]["runtime"], "docker")
        self.assertEqual(host["portable_binding"]["runtime_manifest"], str(self.manifest))
        self.assertTrue(self.paths["startup"].is_file())
        self.assert_probe_cleaned()

    def test_failed_probe_cleans_disposable_files_without_creating_install_or_changing_guest(self):
        self.probe_failed = True
        with self.environment(), self.assertRaisesRegex(core.FieldstationError, "simulated disposable TPM incompatibility"):
            enrollment.enroll(self.drive, runtime_manifest=self.manifest, start_now=False)
        self.assertFalse(self.paths["root"].exists())
        self.assertFalse(self.paths["startup"].exists())
        self.assert_probe_cleaned()


if __name__ == "__main__":
    unittest.main()
