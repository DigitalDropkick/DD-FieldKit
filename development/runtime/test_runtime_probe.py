"""Focused checks of protocol validation and version guard failures.

These do not simulate a successful host KVM/TPM probe. That requires Flux.
"""
import contextlib
import io
import json
import struct
import unittest
from unittest import mock

import runtime_probe as probe


class SocketDouble:
    def __init__(self, data, chunk_size=4):
        self.data = bytearray(data)
        self.chunk_size = chunk_size
        self.sent = []
        self.closed = False

    def connect(self, _):
        pass

    def settimeout(self, _):
        pass

    def recv(self, size):
        amount = min(size, self.chunk_size, len(self.data))
        data = self.data[:amount]
        del self.data[:amount]
        return bytes(data)

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


def tpm_response(payload=b"", status=0):
    return struct.pack(">HII", 0x8001, 10 + len(payload), status) + payload


class VersionTests(unittest.TestCase):
    def test_source_families_accept_security_revision(self):
        versions = {name: ".".join(map(str, required + ((9,) if len(required) == 2 else ())))
                         + "-0ubuntu1.19" for name, required in probe.REQUIRED_VERSIONS.items()}
        versions["qemu-system-x86"] = "1:10.2.1+ds-1ubuntu3.3"
        probe.validate_package_versions(versions)

    def test_noble_stack_is_rejected(self):
        versions = {name: ".".join(map(str, required + ((0,) if len(required) == 2 else ())))
                    for name, required in probe.REQUIRED_VERSIONS.items()}
        versions["libtpms0"] = "0.9.3-0ubuntu4.24.04.1"
        with self.assertRaisesRegex(probe.ProbeError, "libtpms0=.*requires 0.10.2"):
            probe.validate_package_versions(versions)

    def test_different_tpm_patch_does_not_silently_pass(self):
        versions = {name: ".".join(map(str, required + ((0,) if len(required) == 2 else ())))
                    for name, required in probe.REQUIRED_VERSIONS.items()}
        versions["swtpm"] = "0.10.2-1"
        with self.assertRaisesRegex(probe.ProbeError, "swtpm=.*requires 0.10.1"):
            probe.validate_package_versions(versions)

    def test_malformed_version_rejected(self):
        for version in ("10.2", "v10.2.1", "10.2.1garbage"):
            with self.assertRaises(probe.ProbeError):
                probe.upstream_version(version)


class QMPTests(unittest.TestCase):
    def stream(self, *messages):
        return SocketDouble(b"".join(json.dumps(message).encode() + b"\r\n" for message in messages))

    def test_fragmented_messages_and_async_event(self):
        connection = self.stream({"QMP": {}}, {"return": {}, "id": 1},
                                 {"event": "STOP"},
                                 {"return": {"present": True, "enabled": True}, "id": 2})
        with mock.patch.object(probe.socket, "socket", return_value=connection):
            client = probe.QMP("/irrelevant")
            self.assertEqual(client.execute("query-kvm"), {"present": True, "enabled": True})
            client.close()
        self.assertTrue(connection.closed)
        self.assertEqual(json.loads(connection.sent[1])["id"], 2)

    def test_qmp_error_is_never_treated_as_success(self):
        connection = self.stream({"QMP": {}}, {"return": {}, "id": 1},
                                 {"error": {"desc": "no KVM"}, "id": 2})
        with mock.patch.object(probe.socket, "socket", return_value=connection):
            client = probe.QMP("/irrelevant")
            with self.assertRaisesRegex(probe.ProbeError, "no KVM"):
                client.execute("query-kvm")
            client.close()

    def test_greeting_failure_closes_socket(self):
        connection = self.stream({"return": {}})
        with mock.patch.object(probe.socket, "socket", return_value=connection):
            with self.assertRaisesRegex(probe.ProbeError, "greeting"):
                probe.QMP("/irrelevant")
        self.assertTrue(connection.closed)


class TPMTests(unittest.TestCase):
    def test_public_identity_hash_changes_when_key_changes(self):
        handles = struct.pack(">BIII", 0, 1, 1, 0x81010001)
        first = probe.persistent_identity(SocketDouble(tpm_response(handles) + tpm_response(b"public-key-A")))
        second = probe.persistent_identity(SocketDouble(tpm_response(handles) + tpm_response(b"public-key-B")))
        self.assertNotEqual(first, second)
        self.assertEqual(list(first), ["0x81010001"])

    def test_no_persistent_key_is_failure(self):
        handles = struct.pack(">BII", 0, 1, 0)
        with self.assertRaisesRegex(probe.ProbeError, "persistent key"):
            probe.persistent_identity(SocketDouble(tpm_response(handles)))

    def test_truncated_payload_is_failure(self):
        connection = SocketDouble(struct.pack(">HII", 0x8001, 20, 0))
        with self.assertRaisesRegex(probe.ProbeError, "complete"):
            probe.tpm_command(connection, 0x17A)

    def test_tpm_return_code_is_failure(self):
        with self.assertRaisesRegex(probe.ProbeError, "0x100"):
            probe.tpm_command(SocketDouble(tpm_response(status=0x100)), 0x17A)

    def test_reject_unbounded_response_size(self):
        connection = SocketDouble(struct.pack(">HII", 0x8001, 2000000, 0))
        with self.assertRaisesRegex(probe.ProbeError, "header"):
            probe.tpm_command(connection, 0x17A)


class OutputTests(unittest.TestCase):
    def test_environment_failure_has_machine_readable_contract(self):
        stream = io.StringIO()
        with mock.patch.object(probe.os, "geteuid", return_value=0), contextlib.redirect_stdout(stream):
            code = probe.main()
        prefix, serialized = stream.getvalue().strip().split("=", 1)
        report = json.loads(serialized)
        self.assertEqual(code, 1)
        self.assertEqual(prefix, "DDK_FIELDSTATION_PROBE_RESULT")
        self.assertEqual(report["schema_version"], 1)
        self.assertFalse(report["ok"])
        self.assertIn("uid", report)
        self.assertIn("gid", report)
        self.assertIn("package_versions", report)
        self.assertIn("error", report)


if __name__ == "__main__":
    unittest.main()
