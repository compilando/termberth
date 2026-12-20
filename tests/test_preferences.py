import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import fields
from io import StringIO
from unittest.mock import patch

from termberth.__main__ import main
from termberth.config import Settings, config_file
from termberth.preferences import FIELDS, Preferences, apply_settings, display, parse_value
from termberth.tui import Editor


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name))
        self.addCleanup(os.umask, os.umask(0o077))
        self.path = config_file()
        self.enterContext(patch("termberth.tui.service_state", return_value="inactive"))

    def command(self, *args, code=0):
        stream = StringIO()
        with (
            patch("sys.argv", ["termberth", "config", *args]),
            redirect_stdout(stream),
            redirect_stderr(stream),
        ):
            if code:
                with self.assertRaises(SystemExit) as exc:
                    main()
                self.assertEqual(exc.exception.code, code)
            else:
                main()
        return stream.getvalue()

    def test_all_fields_exposed(self):
        self.assertCountEqual([f.name for f in fields(Settings)], [f.key for f in FIELDS])
        for f in FIELDS:
            value = Preferences().values[f.key]
            self.assertEqual(
                parse_value(f.key, display(f.key, value)),
                list(value) if isinstance(value, tuple) else value,
            )

    def test_noninteractive_show_and_get_never_create_files(self):
        self.assertEqual(tomllib.loads(self.command())["save_interval_seconds"], 900)
        self.assertEqual(self.command("get", "interval"), "900\n")
        self.assertEqual(self.command("get", "resume_hints"), "true\n")
        self.assertFalse(self.path.exists())

    def test_set_and_reset(self):
        self.command("set", "interval", "2h")
        self.command("set", "on-login", "off")
        self.command("set", "keep", "4")
        self.assertEqual(self.command("get", "save_interval_seconds"), "7200\n")
        self.command("reset", "interval")
        settings = Settings.load()
        self.assertEqual(settings.save_interval_seconds, 900)
        self.assertFalse(settings.restore_on_login)
        self.assertEqual(settings.keep_snapshots, 4)

    def test_invalid_changes_leave_original(self):
        self.command("set", "interval", "10m")
        original = self.path.read_bytes()
        for key, value in [
            ("keep", "0"),
            ("keep", "2m"),
            ("interval", "1s"),
            ("interval", "25h"),
            ("hints", "sometimes"),
            ("desktop", "unknown"),
            ("terminals", "kitty,kitty"),
            ("typo", "15m"),
            ("capture-timeout", "1.5s"),
        ]:
            with self.subTest(key=key, value=value):
                self.command("set", key, value, code=1)
                self.assertEqual(self.path.read_bytes(), original)

    def test_comments_backup_and_permissions(self):
        original = b"# user settings\nkeep_snapshots = 3  # keep three\n"
        self.path.parent.mkdir()
        self.path.write_bytes(original)
        self.command("set", "keep", "4")
        self.assertEqual(self.path.read_bytes(), original.replace(b"= 3", b"= 4"))
        backup = self.path.with_suffix(".toml.bak")
        self.assertEqual(backup.read_bytes(), original)
        for path in (backup, self.path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_stale_editor_does_not_overwrite_newer_file(self):
        editor = Preferences()
        self.command("set", "keep", "5")
        editor.change("keep_snapshots", "6")
        with self.assertRaises(ValueError):
            editor.save()
        self.assertEqual(Settings.load().keep_snapshots, 5)

    def test_symlink_preserved(self):
        self.path.parent.mkdir()
        target = self.path.parent / "target"
        target.write_text("keep_snapshots = 5")
        self.path.symlink_to(target)
        self.command("set", "keep", "4", code=1)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(Settings.load().keep_snapshots, 5)

    def test_quoted_keys_roundtrip(self):
        self.path.parent.mkdir()
        self.path.write_text('"keep_snapshots"=4\nterminals=[\n"kitty",\n]\n')
        self.command("set", "keep", "6")
        self.assertEqual(Settings.load().keep_snapshots, 6)
        self.assertEqual(Settings.load().terminals, ("kitty",))

    @patch("termberth.preferences.subprocess.run")
    def test_inactive_service_never_started(self, run):
        run.return_value.stdout = "inactive"
        self.command("set", "hints", "off", "--apply")
        self.assertEqual(run.call_count, 1)
        self.assertIn("is-active", run.call_args.args[0])

    @patch("termberth.preferences.subprocess.run")
    def test_apply_only_to_active_service(self, run):
        run.return_value.stdout = "active"
        self.assertIn("Restart requested", apply_settings())
        self.assertEqual(
            run.call_args.args[0], ["systemctl", "--user", "try-restart", "termberth.service"]
        )

    def test_editor_changes_remain_pending_until_save(self):
        editor = Editor(Preferences())
        for key in "\n30m\njj ":
            self.assertTrue(editor.handle(ord(key)))
        self.assertTrue(editor.prefs.dirty)
        self.assertFalse(self.path.exists())
        editor.handle(ord("s"))
        self.assertFalse(editor.prefs.dirty)
        self.assertEqual(Settings.load().save_interval_seconds, 1800)
        self.assertFalse(Settings.load().save_on_logout)
        self.assertFalse(editor.handle(ord("q")))

    def test_editor_cancel_and_quit(self):
        editor = Editor(Preferences())
        for key in "\n15\x1bjj qn":
            self.assertTrue(editor.handle(ord(key)))
        self.assertEqual(editor.prefs.values["save_interval_seconds"], 900)
        self.assertTrue(editor.prefs.dirty)
        self.assertTrue(editor.handle(ord("q")))
        self.assertFalse(editor.handle(ord("y")))
        self.assertFalse(self.path.exists())

    def test_editor_reset_default(self):
        editor = Editor(Preferences())
        for key in "\n1h\nr":
            editor.handle(ord(key))
        self.assertFalse(editor.prefs.dirty)

    def test_disabled_settings_are_readable(self):
        self.command("set", "monitor-wait", "0")
        self.assertEqual(display("monitor_wait_seconds", 0), "0s")
