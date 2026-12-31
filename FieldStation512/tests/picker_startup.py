"""Exercise the Acer watcher with synthetic mounts, no guests or real browser."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
PICKER = ROOT / "live/project/picker"
sys.path[:0] = [str(ROOT / "live/picker/app"), str(ROOT.parent / "Fieldstation/app"), str(PICKER)]
import fieldstation as app
import install


class Startup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.config = self.root / "host.json"
        self.config.write_text(json.dumps(dict(schema_version=1, kit_id="expected")))

    def test_headless_watcher_never_takes_lock(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(sys, "platform", "linux"):
            with self.assertRaisesRegex(app.FieldstationError, "graphical desktop"):
                app.watch(self.config)
        self.assertFalse(self.config.with_suffix(".watcher-lock").exists())

    def test_mount_at_login_and_reinsertion(self):
        for name in ("other", "expected"):
            folder = self.root / name / "Fieldstation"
            folder.mkdir(parents=True)
            (folder / "fieldstation.json").write_text(json.dumps(dict(kit_id=name)))
        mounted = [self.root / "other", self.root / "expected"]
        for display in ("WAYLAND_DISPLAY", "DISPLAY"):
            env = {display: "test", "DDK_PICKER_SCOPE": "1"}
            with self.subTest(display=display), patch.dict(os.environ, env, clear=True), \
                    patch.object(sys, "platform", "linux"), patch.object(app.time, "sleep"), \
                    patch.object(app, "mounted_roots", side_effect=[mounted, mounted, [], mounted]), \
                    patch.object(app.subprocess, "Popen") as spawn:
                with self.assertRaises(StopIteration):
                    app.watch(self.config)
                self.assertEqual(spawn.call_count, 2)
                for invocation in spawn.call_args_list:
                    args = invocation.args[0]
                    self.assertEqual(args[:4], ["/usr/bin/systemd-run", "--user", "--scope", "--quiet"])
                    self.assertEqual(args[-4:], ["--drive", str(mounted[1]), "--host-config", str(self.config)])

    def test_existing_picker_requests_window_and_honors_no_browser(self):
        with patch.object(app, "make_manager", return_value=SimpleNamespace(drive=self.root)), \
                patch.object(app, "load_config", return_value={"kit_id": "expected"}), \
                patch.object(app, "find_existing_session", return_value="fixture"), \
                patch.object(app.webbrowser, "open", return_value=True) as browser:
            app.serve(self.root, no_browser=True)
            browser.assert_not_called()
            app.serve(self.root)
            browser.assert_called_once_with("fixture", new=1)

    def test_bounded_retry_and_private_diagnostics(self):
        log = io.StringIO()
        with patch.object(app.time, "sleep") as pause, contextlib.redirect_stderr(log), \
                patch.object(app.webbrowser, "open", side_effect=[False, True, OSError("private"), False, False]):
            self.assertTrue(app.open_picker("private"))
            self.assertEqual(log.getvalue(), "")
            self.assertFalse(app.open_picker("private"))
        self.assertEqual(pause.call_args_list, [call(1), call(1), call(3)])
        self.assertIn("Could not open", log.getvalue())
        self.assertNotIn("private", log.getvalue())

    def test_both_units_follow_desktop(self):
        for role in ("launcher", "autostart"):
            unit = (PICKER / f"ddk-field-live-{role}.service").read_text()
            self.assertIn("WantedBy=graphical-session.target", unit)
            self.assertIn("PartOf=graphical-session.target", unit)
            self.assertIn("After=graphical-session.target", unit)
            self.assertIn("Requisite=graphical-session.target", unit)
            self.assertNotIn("default.target", unit)
            self.assertIn("ConditionEnvironment=|WAYLAND_DISPLAY", unit)
            self.assertIn("ConditionEnvironment=|DISPLAY", unit)

    def test_only_complete_prior_releases_are_accepted(self):
        old, new = (json.loads((PICKER / name).read_text()) for name in ("previous.json", "native-display.json"))
        for release in (old, new):
            with patch.object(install, "digest", side_effect=lambda path: release[path.name]):
                self.assertEqual(install.verified_previous(self.root), release)
        mixed = dict(new, **{"ui.html": old["ui.html"]})
        with patch.object(install, "digest", side_effect=lambda path: mixed[path.name]):
            with self.assertRaises(RuntimeError):
                install.verified_previous(self.root)


if __name__ == "__main__":
    unittest.main()
