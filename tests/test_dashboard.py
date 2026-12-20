import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

from termberth.__main__ import main
from termberth.config import config_file, state_dir
from termberth.dashboard import Dashboard
from termberth.storage import Store, write


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.addCleanup(os.umask, os.umask(0o022))
        self.enterContext(
            patch.dict(os.environ, XDG_CONFIG_HOME=tmp, XDG_STATE_HOME=os.path.join(tmp, "state"))
        )
        self.enterContext(patch("termberth.dashboard.service_state", return_value="active"))
        self.enterContext(patch("termberth.dashboard.curses.has_colors", return_value=False))
        self.enterContext(patch("termberth.dashboard.curses.curs_set"))
        self.enterContext(patch("termberth.dashboard.curses.set_escdelay"))
        self.enterContext(patch("termberth.dashboard.checks", return_value=[("OK", "healthy")]))
        self.enterContext(patch("termberth.dashboard.connect"))
        self.enterContext(patch("termberth.dashboard.login_id", return_value="manual"))
        config_file().parent.mkdir(parents=True, exist_ok=True)
        config_file().write_text('terminals=["konsole"]')
        self.store = Store(state_dir(), 2)
        with self.store.stage() as path:
            (path / "sample").mkdir()
            write(path / "sample/tabs.json", ["/"])
            window = dict(
                uid="sample",
                output="A",
                desktops=["1"],
                rect=[1, 2, 300, 200],
                adapter="konsole",
                metadata=dict(active=0, folders=["/"], tabs=1, layout_only=True),
            )
            write(
                path / "layout.json",
                dict(version=1, saved=100, windows=[window], outputs=[["A", [0, 0, 800, 600]]]),
            )
        self.screen = Mock()
        self.screen.getmaxyx.return_value = (24, 80)

    def play(self, keys):
        self.screen.getch.side_effect = map(ord, keys)
        Dashboard(self.screen).run()

    def test_name_pin_and_forget(self):
        self.play("2pnExample\n3q")
        self.assertIn("Example", self.store.labels()["names"])
        self.assertTrue(self.store.catalog()[0]["pinned"])
        self.play("3dy\n2p451fq")
        self.assertEqual(self.store.labels(), dict(names={}, pins=[]))

    @patch("termberth.dashboard.Workspace.restore")
    def test_confirm_selection(self, restore):
        restore.return_value = []
        self.play("2\nw1\nry\nq")
        restore.assert_called_once_with(self.store.current()[0].name, only=[1])

    @patch("termberth.dashboard.Workspace.restore")
    def test_decline_restore(self, restore):
        self.play("2\njkrn\nqq")
        restore.assert_not_called()

    def command(self, *args):
        stream = StringIO()
        with (
            patch("sys.argv", ["termberth", *args]),
            redirect_stdout(stream),
            redirect_stderr(stream),
        ):
            main()
        return stream.getvalue()

    def test_recovery_commands(self):
        self.assertIn("1 windows", self.command("verify"))
        self.command("workspace", "save", "Desk")
        self.assertIn("@Desk", self.command("workspace", "list"))
        self.command("pin", "@Desk")
        self.assertTrue(json.loads(self.command("snapshots", "--json"))[0]["pinned"])
        self.assertEqual(json.loads(self.command("preview", "@Desk", "--json"))[0]["window"], 1)
        self.command("unpin")
        self.command("workspace", "forget", "Desk")
        self.assertEqual(self.store.labels(), dict(names={}, pins=[]))

    def test_unattended_restore_needs_confirmation(self):
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(SystemExit):
            self.command("restore")
