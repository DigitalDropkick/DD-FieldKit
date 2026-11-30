"""Release boundaries, byte reproducibility, and preserved runtime assembly."""
import hashlib
from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "tools"))
import assemble_runtime_preparer as assembler
import build_release as builder


class ReleaseToolsTests(unittest.TestCase):
    def setUp(self):
        (REPOSITORY / "dist").mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="packaging-test-", dir=REPOSITORY / "dist")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        shutil.copytree(REPOSITORY / "Fieldstation", self.root / "Fieldstation",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "packaging").mkdir()
        self.allowlist = self.root / "packaging/kit-files.txt"
        shutil.copyfile(REPOSITORY / "packaging/kit-files.txt", self.allowlist)

    def test_archive_is_reproducible_with_exact_payload_and_generated_manifest(self):
        first = builder.build_release(self.root, self.root / "first.zip")
        source = self.root / "Fieldstation/app/core.py"
        os.utime(source, (1000000000, 1000000000))
        source.chmod(0o700)
        second = builder.build_release(self.root, self.root / "second.zip")
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual((self.root / "first.zip").read_bytes(), (self.root / "second.zip").read_bytes())
        modes = builder.read_allowlist(self.allowlist)
        with zipfile.ZipFile(first["archive"]) as archive:
            self.assertEqual(archive.namelist(), sorted(modes))
            manifest = []
            for info in archive.infolist():
                self.assertEqual(info.date_time, builder.ZIP_TIME)
                self.assertEqual((info.external_attr >> 16) & 0o777, modes[info.filename])
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                if info.filename != builder.MANIFEST:
                    data = archive.read(info.filename)
                    self.assertEqual(data, (REPOSITORY / info.filename).read_bytes())
                    manifest.append(hashlib.sha256(data).hexdigest() + "  "
                                    + info.filename.removeprefix("Fieldstation/") + "\n")
            self.assertEqual(archive.read(builder.MANIFEST), "".join(manifest).encode())
        self.assertTrue(builder.build_release(self.root, check=True)["manifest_matches"])

    def test_allowlist_escapes_duplicates_missing_sources_and_symlinks_are_rejected(self):
        original = self.allowlist.read_text()
        for path in ("/etc/passwd", "Fieldstation/../outside.py", "Fieldstation/app//core.py",
                     "Fieldstation/app/core.py", "Fieldstation/app/Core.py", "Fieldstation/session.json"):
            with self.subTest(path=path):
                self.allowlist.write_text(original + "0644 " + path + "\n")
                with self.assertRaises(builder.BuildError):
                    builder.release_payload(self.root)
        self.allowlist.write_text(original)
        source = self.root / "Fieldstation/app/ui.html"
        source.unlink()
        with self.assertRaisesRegex(builder.BuildError, "Missing source file"):
            builder.release_payload(self.root)
        source.symlink_to(REPOSITORY / "Fieldstation/app/ui.html")
        with self.assertRaisesRegex(builder.BuildError, "Symbolic links"):
            builder.release_payload(self.root)

    def test_unlisted_live_state_and_credentials_are_rejected(self):
        for relative in ("state/tpm2-00.permall", "fieldstation.json", "session.json", "status.json",
                         ".env", "tailscaled.state", "tailscaled.state.bak", "VM/guest.raw"):
            path = self.root / "Fieldstation" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("operational fixture\n")
            with self.subTest(relative=relative), self.assertRaisesRegex(builder.BuildError, "live state or credentials"):
                builder.release_payload(self.root)
            path.unlink()
            if path.parent != self.root / "Fieldstation":
                path.parent.rmdir()

    def test_runtime_assembly_matches_canonical_and_rejects_unsafe_literal(self):
        self.assertEqual(assembler.assemble(REPOSITORY), (REPOSITORY / assembler.TARGET).read_bytes())
        development = self.root / "development/runtime"
        development.mkdir(parents=True)
        for name in ("prepare_template.py", "runtime_probe.py"):
            shutil.copyfile(REPOSITORY / "development/runtime" / name, development / name)
        before = (self.root / assembler.TARGET).read_bytes()
        with (development / "runtime_probe.py").open("a") as handle:
            handle.write("# disallowed raw delimiter: '''\n")
        with self.assertRaises(assembler.AssemblyError):
            assembler.check_or_write(self.root, write=True)
        self.assertEqual((self.root / assembler.TARGET).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
