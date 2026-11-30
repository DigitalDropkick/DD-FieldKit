import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


artifact = Path(__file__).resolve().parents[2] / "Fieldstation/tools/prepare_container_runtime.py"
spec = importlib.util.spec_from_file_location("prepare_runtime", artifact)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def good_report():
    return {"schema_version": 1, "ok": True, "uid": os.getuid(), "gid": os.getgid(),
            "package_versions": {"qemu-system-x86": "1:10.2.1+ds-1ubuntu3.3"},
            "checks": {
                "kvm_smm": {"machine": "pc-q35-10.2", "kvm_enabled": True,
                            "smm": "on", "guest_disks": 0, "clean_qmp_quit": True},
                "libvirt_session": {"user_session": True, "tpm_crb_emulator_2_0": True},
                "disposable_tpm": {"reopened": True, "persistent_public_keys_unchanged": True}}}


class FakeDocker:
    def __init__(self, interrupt=False, wrong_owner=False, failed=False):
        self.calls = []
        self.interrupt = interrupt
        self.wrong_owner = wrong_owner
        self.failed = failed
        self.item = None

    def run(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if args[0] == "create":
            labels = dict(args[index + 1].split("=", 1)
                          for index, value in enumerate(args) if value == "--label")
            if self.wrong_owner:
                labels[mod.LABEL_OWNER] = "unrelated application"
            self.item = {"Id": "a" * 64,
                         "Config": {"Labels": labels, "Image": args[-1]},
                         "State": {"Running": False, "ExitCode": 0}}
            return subprocess.CompletedProcess(args, 0, "a" * 64 + "\n", "")
        if args[0] == "start":
            if self.interrupt:
                raise KeyboardInterrupt()
            report = good_report()
            if self.failed:
                report.update(ok=False, failed_check="kvm_smm", error="KVM unavailable")
                self.item["State"]["ExitCode"] = 1
            return subprocess.CompletedProcess(args, int(self.failed),
                    mod.RESULT_PREFIX + json.dumps(report) + "\n", "")
        if args[:2] == ("container", "inspect"):
            return subprocess.CompletedProcess(args, 0, json.dumps([self.item]), "")
        return subprocess.CompletedProcess(args, 0, "", "")

    def object(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return [self.item]


class RuntimePreparationTests(unittest.TestCase):
    def test_remote_overrides_removed(self):
        values = {name: "remote" for name in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY",
                  "DOCKER_CERT_PATH", "BUILDX_BUILDER", "BUILDKIT_HOST", "DOCKER_DEFAULT_PLATFORM",
                  "DOCKER_API_VERSION")}
        with patch.dict(os.environ, values):
            cleaned = mod.clean_environment()
        for name in values:
            self.assertNotIn(name, cleaned)
        self.assertEqual(cleaned["DOCKER_BUILDKIT"], "1")

    def test_daemon_identity_and_namespace_guard(self):
        info = {"Name": "flux-SER9", "OSType": "linux", "Architecture": "x86_64",
                "OperatingSystem": "Ubuntu 24.04.5 LTS", "SecurityOptions": ["name=apparmor"]}
        mod.validate_daemon(info, "flux-SER9")
        for modified in ({"Name": "other-host"}, {"OperatingSystem": "Docker Desktop"},
                         {"SecurityOptions": ["name=rootless"]},
                         {"SecurityOptions": ["name=userns"]}):
            with self.subTest(modified=modified), self.assertRaises(mod.PreparationError):
                mod.validate_daemon({**info, **modified}, "flux-SER9")

    def test_missing_real_kvm_check_is_failure(self):
        report = good_report()
        report["checks"]["kvm_smm"]["kvm_enabled"] = False
        with self.assertRaises(mod.PreparationError):
            mod.validate_probe_output(mod.RESULT_PREFIX + json.dumps(report), os.getuid(), os.getgid())

    def test_wrong_uid_is_failure(self):
        with self.assertRaises(mod.PreparationError):
            mod.validate_probe_output(mod.RESULT_PREFIX + json.dumps(good_report()), 9876, os.getgid())

    def test_probe_requires_one_result_and_complete_checks(self):
        payload = mod.RESULT_PREFIX + json.dumps(good_report())
        self.assertTrue(mod.validate_probe_output(payload, os.getuid(), os.getgid())["ok"])
        for text in (payload + "\n" + payload, "no result",
                     mod.RESULT_PREFIX + json.dumps({**good_report(), "checks": []})):
            with self.subTest(text=text[:40]), self.assertRaises(mod.PreparationError):
                mod.validate_probe_output(text, os.getuid(), os.getgid())

    def test_probe_has_no_host_mount_and_no_privilege_escalation(self):
        docker = FakeDocker()
        with contextlib.redirect_stdout(io.StringIO()):
            mod.run_probe(docker, "sha256:" + "b" * 64, 108)
        create = next(args for args, _ in docker.calls if args[0] == "create")
        for forbidden in ("--mount", "--volume", "-v", "--privileged", "--pid=host", "--network=host"):
            self.assertNotIn(forbidden, create)
        self.assertIn("/dev/kvm:/dev/kvm:rw", create)
        self.assertEqual(create[create.index("--network") + 1], "none")
        self.assertIn("no-new-privileges=true", create)
        self.assertTrue(any(args[:2] == ("rm", "--force") for args, _ in docker.calls))

    def test_interrupted_probe_removes_only_owned_container(self):
        docker = FakeDocker(interrupt=True)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            mod.run_probe(docker, "sha256:" + "b" * 64, 108)
        removed = [args for args, _ in docker.calls if args[0] == "rm"]
        self.assertEqual(removed, [("rm", "--force", "a" * 64)])

    def test_cleanup_refuses_unowned_container(self):
        docker = FakeDocker(interrupt=True, wrong_owner=True)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            mod.run_probe(docker, "sha256:" + "b" * 64, 108)
        self.assertFalse(any(args[0] == "rm" for args, _ in docker.calls))

    def test_failed_probe_cleans_up_and_raises(self):
        docker = FakeDocker(failed=True)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(mod.PreparationError, "KVM unavailable"):
            mod.run_probe(docker, "sha256:" + "b" * 64, 108)
        self.assertTrue(any(args[0] == "rm" for args, _ in docker.calls))

    def test_atomic_manifest_cannot_replace_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "original"
            original.write_text("keep")
            link = Path(directory) / "runtime.json"
            link.symlink_to(original)
            with self.assertRaises(mod.PreparationError):
                mod.atomic_json(link, {"replacement": True})
            self.assertEqual(original.read_text(), "keep")

    def test_manifest_requires_ownership(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "runtime.json"
            target.write_text(json.dumps({"owner": "someone else", "host_uid": os.getuid()}))
            with self.assertRaises(mod.PreparationError):
                mod.existing_manifest(target)

    def test_nonobject_manifest_fails_clearly(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "runtime.json"
            target.write_text("[]")
            with self.assertRaises(mod.PreparationError):
                mod.existing_manifest(target)

    def test_failed_probe_preserves_previous_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            manifest = destination / "runtime.json"
            old = {"owner": mod.OWNER, "host_uid": os.getuid(), "image_id": "previous"}
            manifest.write_text(json.dumps(old))
            with patch.object(sys := mod.sys, "argv", [str(artifact)]), \
                 patch.object(mod, "check_host", return_value=(object(), {"Name": "flux"}, 108)), \
                 patch.object(mod, "private_directory", return_value=destination), \
                 patch.object(mod, "build_image", return_value="sha256:" + "b" * 64), \
                 patch.object(mod, "run_probe", side_effect=mod.PreparationError("probe failed")), \
                 patch.object(mod, "publish_runtime") as publish, \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(mod.main(), 1)
                publish.assert_not_called()
            self.assertEqual(json.loads(manifest.read_text()), old)


if __name__ == "__main__":
    unittest.main()
