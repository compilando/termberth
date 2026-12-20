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

    def test_dashboard_scales_to_compact_and_wide_terminals(self):
        from termberth.screen import cells

        for h, w in ((12, 44), (15, 71), (24, 80), (32, 120)):
            with self.subTest(size=(h, w)):
                self.screen.reset_mock()
                self.screen.getmaxyx.return_value = (h, w)
                self.play("1\nq23451q")
                output = []
                for call in self.screen.addstr.call_args_list:
                    y, x, text, _ = call.args
                    self.assertLess(y, h)
                    self.assertLessEqual(x + cells(text), w)
                    output.append(text)
                self.assertIn("Latest snapshot", " ".join(output))
                self.assertIn("Save now", output)
                self.assertIn("Save every", " ".join(output))
                self.assertNotIn(str(state_dir()), " ".join(output))

    @patch("termberth.dashboard.Workspace.restore")
    def test_empty_selection_cannot_restore_everything(self, restore):
        self.play("\n rqq")
        restore.assert_not_called()

    @patch("termberth.dashboard.Workspace.restore")
    def test_keyboard_selection(self, restore):
        path, layout = self.store.current()
        (path / "sample2").mkdir()
        write(path / "sample2/tabs.json", ["/"])
        layout["windows"].append(dict(layout["windows"][0], uid="sample2"))
        write(path / "layout.json", layout)
        restore.return_value = []
        self.play("\n w\x1bry\nq")
        restore.assert_called_once_with(path.name, only=[2])

    def test_switching_pages_protects_unsaved_settings(self):
        original = config_file().read_bytes()
        with patch("termberth.tui.service_state", return_value="active"):
            self.play("4\n30m\n2n\n2y\nq")
        self.assertEqual(config_file().read_bytes(), original)

    def test_map_stacks_matching_rectangles(self):
        from termberth.maps import monitors
        from termberth.screen import Theme, View

        view = View(self.screen, Theme())
        _, layout = self.store.current()
        layout["windows"].append(dict(layout["windows"][0], uid="other"))
        self.assertTrue(monitors(view, layout, 3, 0, 60, 8))
        self.assertIn("1·2", " ".join(c.args[2] for c in self.screen.addstr.call_args_list))

    def test_wide_labels_are_clipped_by_column(self):
        from termberth.screen import clip

        self.assertEqual(clip("猫猫猫", 5), "猫猫…")
        self.assertEqual(clip("a\nb", 4), "a b")

    def test_idle_refresh_notices_completed_save(self):
        dashboard = Dashboard(self.screen)
        with patch("termberth.dashboard.subprocess.run"):
            dashboard.handle(ord("s"))
        self.assertTrue(dashboard.saving_until)
        _, layout = self.store.current()
        with self.store.stage() as path:
            write(path / "layout.json", dict(layout, saved=200, windows=[]))
        dashboard.refresh()
        self.assertFalse(dashboard.saving_until)
        self.assertEqual(dashboard.message, "Snapshot saved.")

    def test_color_map(self):
        import curses

        from termberth.screen import Theme

        with (
            patch.dict(os.environ, NO_COLOR=""),
            patch("curses.has_colors", return_value=True),
            patch("curses.use_default_colors"),
            patch("curses.COLORS", 256, create=True),
            patch("curses.init_pair"),
            patch("curses.color_pair", side_effect=lambda n: n << 8),
        ):
            theme = Theme()
            self.assertTrue(theme.filled)
            self.assertNotEqual(theme.tiles[0], theme.tiles[1])
            self.assertNotEqual(theme.selected, curses.A_REVERSE)
