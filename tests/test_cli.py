import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from termberth.__main__ import main
from termberth.config import config_file, state_dir
from termberth.storage import Store, write


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(
            os.environ, XDG_CONFIG_HOME=tmp.name, XDG_STATE_HOME=str(Path(tmp.name) / "state")
        )
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.umask, os.umask(0o077))

    def command(self, name, code=0):
        stream = StringIO()
        with (
            patch("sys.argv", ["termberth", name]),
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

    def test_init_preserves_changes(self):
        self.command("init")
        config_file().write_text("save_interval_seconds=1234")
        self.command("init")
        self.assertIn("1234s", self.command("check"))

    def test_invalid_config(self):
        self.command("init")
        config_file().write_text("typo=true")
        self.assertIn("Unknown settings", self.command("check", 1))

    def test_status_distinguishes_empty_saved_and_failed(self):
        self.assertIn("No snapshot", self.command("status"))
        store = Store(state_dir(), 2)
        with store.stage() as path:
            write(path / "layout.json", dict(version=1, saved=100, windows=[]))
        self.assertIn("0 windows", self.command("status"))
        write(state_dir() / "failed.json", {})
        self.assertIn("Restore failed", self.command("status", 1))

    @patch("termberth.__main__.subprocess.run")
    def test_manual_save_requests_user_service(self, run):
        self.assertIn("requested", self.command("save"))
        run.assert_called_once_with(
            ["systemctl", "--user", "reload", "termberth.service"], check=True
        )
