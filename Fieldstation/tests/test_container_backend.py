import copy
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import core
import container_backend as backend
import container_runner as runner


KIT = "14ba0820-3069-44b9-a6ad-7edb498d1994"
VM = "38820cc9-5b2c-4e88-a051-8e17e44d4297"
TOKEN = "a" * 32
CID = "b" * 64
IMAGE = "sha256:" + "c" * 64


def record(work="/local/run"):
    return {"schema_version": 1, "host_uid": os.getuid(), "host": platform.node(),
            "token": TOKEN, "kit_id": KIT, "uuid": VM, "image_id": IMAGE,
            "container_id": CID, "name": "ddk-fieldstation-" + TOKEN,
            "work": str(work), "config": {"vm": {"uuid": VM}}}


def inspected(*, running=False, exit_code=0):
    return {"Id": CID, "Image": IMAGE,
            "Config": {"Labels": {backend.LABEL_OWNER: backend.OWNER,
                                   backend.LABEL_KIT: KIT, backend.LABEL_UUID: VM,
                                   backend.LABEL_TOKEN: TOKEN}},
            "State": {"Running": running, "ExitCode": exit_code}}


class ContainerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.drive = self.root / "drive"
        self.drive.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def manager(self):
        manager = backend.ContainerVMManager(self.drive, {"kit_id": KIT})
        manager.started = True
        manager.finished.clear()
        manager._record = record(self.root / "local-run")
        manager._active_config = {"vm": {"uuid": VM}}
        manager._docker = MagicMock()
        manager.lock = MagicMock()
        return manager

    def test_run_has_only_kvm_and_local_control_code_with_loopback_console(self):
        work = self.root / "control"
        (work / "control").mkdir(parents=True)
        (work / "status").mkdir()
        args = backend.container_arguments({"image_id": IMAGE}, {"kit_id": KIT, "vm": {"uuid": VM}},
                                           self.drive, work, TOKEN, 108)
        self.assertNotIn("--privileged", args)
        self.assertNotIn("--pid", args)
        self.assertNotIn("--security-opt=apparmor=unconfined", args)
        self.assertEqual(args[args.index("--publish") + 1], "127.0.0.1::5900/tcp")
        self.assertEqual(args[args.index("--device") + 1], "/dev/kvm:/dev/kvm:rw")
        self.assertEqual(args[args.index("--cap-drop") + 1], "ALL")
        mounts = [args[index + 1] for index, value in enumerate(args) if value == "--mount"]
        self.assertEqual(len(mounts), 3)
        self.assertTrue(any("dst=/fieldstation-control,readonly" in value for value in mounts))
        self.assertFalse(any("docker.sock" in value for value in mounts))
        self.assertIn("/fieldstation-control/container_runner.py", args)

    def test_mount_option_injection_is_rejected(self):
        path = self.root / "drive,readonly"
        path.mkdir()
        with self.assertRaises(core.FieldstationError):
            backend.bind_mount(path, "/fieldstation-drive")

    def test_changed_container_token_uuid_or_image_cannot_be_managed(self):
        for key, value in ((backend.LABEL_TOKEN, "d" * 32), (backend.LABEL_UUID, "wrong"),
                           (backend.LABEL_KIT, "another kit")):
            item = inspected(running=True)
            item["Config"]["Labels"][key] = value
            with self.subTest(key=key), self.assertRaises(core.FieldstationError):
                backend.validate_container(item, record())
        item = inspected()
        item["Image"] = "sha256:" + "d" * 64
        with self.assertRaises(core.FieldstationError):
            backend.validate_container(item, record())

    def test_exit_zero_without_clean_event_retains_lock(self):
        manager = self.manager()
        status = {"phase": "running", "safe_to_release": False}
        with patch.object(manager, "_inspect", return_value=inspected()), \
                patch.object(manager, "_read_status", return_value=status):
            manager._refresh()
        manager.lock.release.assert_not_called()
        manager._docker.required.assert_not_called()
        self.assertFalse(manager.finished.is_set())
        self.assertIn("retained", manager.last_error)

    def test_container_crash_retains_lock_even_if_status_claims_safe(self):
        manager = self.manager()
        status = {"phase": "stopped", "safe_to_release": True,
                  "clean_shutdown_event": True, "emulators_exited": True}
        with patch.object(manager, "_inspect", return_value=inspected(exit_code=137)), \
                patch.object(manager, "_read_status", return_value=status):
            manager._refresh()
        manager.lock.release.assert_not_called()
        self.assertFalse(manager.finished.is_set())

    def test_clean_stop_removes_only_stopped_container_then_releases_lock(self):
        manager = self.manager()
        lock = manager.lock
        status = {"phase": "stopped", "safe_to_release": True,
                  "clean_shutdown_event": True, "emulators_exited": True}
        with patch.object(manager, "_inspect", return_value=inspected()), \
                patch.object(manager, "_read_status", return_value=status), \
                patch.object(core, "write_json"):
            manager._refresh()
        manager._docker.required.assert_called_once_with("rm", CID, timeout=10)
        lock.release.assert_called_once_with()
        self.assertTrue(manager.finished.is_set())
        self.assertIsNone(manager._active_config)

    def test_shutdown_does_not_reload_or_retarget_from_usb_configuration(self):
        manager = self.manager()
        with patch.object(manager, "_inspect", return_value=inspected(running=True)), \
                patch.object(core, "load_config", side_effect=FileNotFoundError("drive removed")) as loader:
            result = manager.shutdown()
        loader.assert_not_called()
        self.assertTrue(result["requested"])
        manager._docker.required.assert_called_once_with(
            "exec", CID, "/usr/bin/python3", "/fieldstation-control/container_runner.py",
            "shutdown", "--token", TOKEN, timeout=15)

    def test_docker_environment_cannot_select_remote_engine(self):
        with patch.dict(os.environ, {"DOCKER_CONTEXT": "remote", "DOCKER_HOST": "ssh://remote",
                                     "DOCKER_API_VERSION": "1.20", "DOCKER_TLS_VERIFY": "1"}):
            env = backend.docker_environment()
        for key in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_API_VERSION", "DOCKER_TLS_VERIFY"):
            self.assertNotIn(key, env)

    def test_existing_container_lookup_uses_docker_label_filter(self):
        docker = MagicMock()
        docker.required.return_value = CID + "\n"
        self.assertEqual(backend.existing_containers(docker, {"vm": {"uuid": VM}}), [CID])
        self.assertIn("label=" + backend.LABEL_UUID + "=" + VM, docker.required.call_args.args)

    def test_native_domain_name_or_uuid_collision_blocks_enrollment(self):
        config = {"vm": {"uuid": VM, "source_libvirt": {"domain": "DDK-FieldStation"}}}
        for identifiers, names in ((VM + "\n", "another name\n"), ("another-uuid\n", "DDK-FieldStation\n")):
            results = [subprocess.CompletedProcess([], 0, identifiers, ""),
                       subprocess.CompletedProcess([], 0, names, "")]
            with self.subTest(names=names), patch.object(backend.shutil, "which", return_value="/usr/bin/virsh"), \
                    patch.object(core, "run_capture", side_effect=results) as call:
                with self.assertRaisesRegex(core.FieldstationError, "already has a native"):
                    backend.assert_no_native_collision(config)
            for item in call.call_args_list:
                self.assertIn("--readonly", item.args[0])
                self.assertIn("qemu:///session", item.args[0])

    def test_native_inventory_failure_is_not_treated_as_empty(self):
        config = {"vm": {"uuid": VM, "source_libvirt": {"domain": "DDK-FieldStation"}}}
        result = subprocess.CompletedProcess([], 127, "", "Connection timed out")
        with patch.object(backend.shutil, "which", return_value="/usr/bin/virsh"), \
                patch.object(core, "run_capture", return_value=result):
            with self.assertRaisesRegex(core.FieldstationError, "Cannot verify"):
                backend.assert_no_native_collision(config)

    def test_empty_native_inventory_allows_container_enrollment_check(self):
        config = {"vm": {"uuid": VM, "source_libvirt": {"domain": "DDK-FieldStation"}}}
        result = subprocess.CompletedProcess([], 0, "\n", "")
        with patch.object(backend.shutil, "which", return_value="/usr/bin/virsh"), \
                patch.object(core, "run_capture", return_value=result):
            backend.assert_no_native_collision(config)


class EscapeLoop(BaseException):
    pass


class SupervisorTests(unittest.TestCase):
    def supervisor(self):
        return runner.Supervisor({"token": TOKEN, "kit_id": KIT, "uuid": VM})

    def event_record(self):
        events = object.__new__(runner.LifecycleEvents)
        events.started = False
        events.clean_stop = False
        events.unsafe_stop = None
        return events

    def test_real_domain_runtime_socket_paths_fit_linux_limit(self):
        launch = {"token": TOKEN, "kit_id": KIT, "uuid": VM, "domain": "DDK-FieldStation"}
        runtime = runner.runtime_path(launch)
        self.assertEqual(runtime, Path("/tmp/fs-" + TOKEN[:12]))
        short_name = "1-DDK-FieldStation"
        paths = [runtime / "libvirt/libvirt-sock",
                 runtime / "libvirt/virtlogd-sock",
                 runtime / "config/libvirt/qemu/lib" / ("domain-" + short_name) / "monitor.sock",
                 runtime / "libvirt/qemu/run/swtpm" / (short_name + "-swtpm.sock")]
        for path in paths:
            with self.subTest(path=path):
                self.assertLess(len(os.fsencode(path)), 108)
        self.assertEqual(runner.session_uri(launch),
                         "qemu+unix:///session?socket=" + str(paths[0]))

    def test_shutdown_uses_same_short_runtime_socket_and_full_token(self):
        launch = {"token": TOKEN, "kit_id": KIT, "uuid": VM, "domain": "DDK-FieldStation"}
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(runner, "OUTPUT", Path(temporary)), \
                patch.object(runner, "command", return_value=subprocess.CompletedProcess([], 0, "", "")) as command, \
                patch("builtins.print"):
            self.assertEqual(runner.shutdown_command(launch, TOKEN), 0)
            self.assertEqual(json.loads((Path(temporary) / "shutdown-request.json").read_text())["token"], TOKEN)
        self.assertEqual(command.call_args.args[0],
                         ["/usr/bin/virsh", "--connect", runner.session_uri(launch),
                          "shutdown", VM, "--mode", "acpi"])

    def test_crash_or_force_destroy_does_not_become_clean_shutdown(self):
        for detail in (1, 2, 4, 5):
            events = self.event_record()
            events.record(2, 0)
            events.record(5, detail)
            self.assertTrue(events.started)
            self.assertFalse(events.clean_stop)
            self.assertEqual(events.unsafe_stop, detail)
        events = self.event_record()
        events.record(5, 0)
        events.record(5, 2)
        self.assertIsNotNone(events.unsafe_stop)

    def test_clean_event_and_absent_emulators_required_before_supervisor_exit(self):
        supervisor = self.supervisor()
        supervisor.events = MagicMock(started=True, clean_stop=True, unsafe_stop=None)
        supervisor.events.healthy.return_value = True
        with patch.object(runner, "validate_storage"), patch.object(supervisor, "setup"), \
                patch.object(supervisor, "status") as status, patch.object(supervisor, "quiescent", return_value=True), \
                patch.object(supervisor, "stop_daemons") as stop, \
                patch.object(runner, "virsh", return_value=subprocess.CompletedProcess([], 0, "", "")), \
                patch.object(runner.time, "sleep"):
            self.assertEqual(supervisor.run(), 0)
        stop.assert_called_once_with()
        self.assertEqual(status.call_args.args, ("stopped",))
        self.assertTrue(status.call_args.kwargs["safe"])

    def test_missing_clean_event_keeps_supervision_alive(self):
        supervisor = self.supervisor()
        supervisor.events = MagicMock(started=True, clean_stop=False, unsafe_stop=2)
        supervisor.events.healthy.return_value = True
        with patch.object(runner, "validate_storage"), patch.object(supervisor, "setup"), \
                patch.object(supervisor, "status"), patch.object(supervisor, "quiescent", return_value=True), \
                patch.object(supervisor, "stop_daemons") as stop, \
                patch.object(runner, "virsh", return_value=subprocess.CompletedProcess([], 0, "", "")), \
                patch.object(runner.time, "sleep", side_effect=EscapeLoop):
            with self.assertRaises(EscapeLoop):
                supervisor.run()
        stop.assert_not_called()
        self.assertIn("unexpectedly", supervisor.last_error)

    def test_failed_preflight_does_not_attempt_guest_create(self):
        supervisor = self.supervisor()
        with patch.object(runner, "validate_storage", side_effect=runner.RunnerError("TPM missing")), \
                patch.object(supervisor, "stop_daemons") as stop, patch.object(supervisor, "status") as status, \
                patch.object(runner, "virsh") as virsh:
            self.assertEqual(supervisor.run(), 2)
        virsh.assert_not_called()
        stop.assert_called_once_with()
        self.assertEqual(status.call_args.args, ("failed_before_start",))
        self.assertTrue(status.call_args.kwargs["safe"])

    def test_disk_full_status_logging_cannot_stop_guest_supervision(self):
        supervisor = self.supervisor()
        with patch.object(Path, "open", side_effect=OSError("No space left")), \
                patch("builtins.print", side_effect=BrokenPipeError()):
            supervisor.status("running")


if __name__ == "__main__":
    unittest.main()
