import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from termberth.config import Settings
from termberth.desktops.tiling import Hyprland, Sway, safe_name
from termberth.hints import hint
from termberth.preview import diagram, plan_layout, summary
from termberth.setup import setup
from termberth.terminals.folders import WezTerm, local_folder
from termberth.terminals.kitty import WATCHER


class Extensions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings.parse(b"")
        self.enterContext(
            patch.dict(
                os.environ,
                XDG_CONFIG_HOME=str(self.root),
                KITTY_CONFIG_DIRECTORY=str(self.root / "kitty"),
            )
        )
        self.layout = dict(
            outputs=[["A", [-800, 0, 800, 600]]],
            windows=[
                dict(
                    adapter="kitty",
                    metadata=dict(tabs=2, folders=["/private/folder"]),
                    title="SECRET",
                    output="A",
                    rect=[-800, 0, 400, 300],
                    desktops=["test"],
                )
            ],
        )

    def test_exclusion_boundaries(self):
        private = self.root / "private"
        private.mkdir()
        (self.root / "link").symlink_to(private)
        settings = replace(self.settings, exclude_dirs=(str(private),))
        self.assertTrue(settings.excludes(self.root / "link/sub"))
        self.assertFalse(settings.excludes(self.root / "private2"))
        with self.assertRaises(ValueError):
            Settings.parse(b'exclude_dirs=["relative"]')

    def test_setup_idempotent(self):
        conf = self.root / "kitty/kitty.conf"
        conf.parent.mkdir()
        conf.write_text("# existing\n")
        setup(self.settings)
        setup(self.settings)
        self.assertEqual(conf.read_text().count(str(WATCHER)), 1)
        self.assertEqual(conf.with_name("kitty.conf.before-termberth").read_text(), "# existing\n")

    def test_setup_symlink(self):
        conf = self.root / "kitty/kitty.conf"
        conf.parent.mkdir()
        conf.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            setup(self.settings)

    def test_preview_remap_and_privacy(self):
        plan = plan_layout(self.layout, [["B", [0, 0, 1600, 1200]]], mapping={"A": "B"})
        self.assertEqual(plan["windows"][0]["rect"], [0, 0, 800, 600])
        self.assertEqual(self.layout["windows"][0]["output"], "A")
        rendered = str(summary(plan)) + str(diagram(plan))
        for value in ("SECRET", "private"):
            self.assertNotIn(value, rendered)

    def test_missing_screen_choices(self):
        outputs = [["B", [0, 0, 800, 600]]]
        self.assertFalse(plan_layout(self.layout, outputs, missing="skip")["windows"])
        self.assertFalse(plan_layout(self.layout, outputs, desk="other")["windows"])
        for args in (dict(missing="stop"), dict(only=[2]), dict(mapping={"A": "unknown"})):
            with self.assertRaises(ValueError):
                plan_layout(self.layout, outputs, **args)

    def test_sway(self):
        rect = dict(x=0, y=0, width=800, height=600)
        leaf = dict(id=42, pid=100, app_id="kitty", type="con", rect=rect, focused=True)
        ws = dict(type="workspace", name="1", floating_nodes=[leaf])
        tree = dict(type="output", name="DP", rect=rect, nodes=[ws])
        adapter = Sway(self.settings)
        with patch.object(adapter, "command", return_value=json.dumps(tree)):
            w = adapter.inspect()["windows"][0]
        self.assertTrue(w["floating"])
        with (
            patch.object(adapter, "command", return_value='[{"success":false}]'),
            self.assertRaises(RuntimeError),
        ):
            adapter.move(w, w, False)
        with self.assertRaises(ValueError):
            safe_name("x; exec something")

    def test_hyprland(self):
        adapter = Hyprland(self.settings)
        monitor = dict(
            id=0,
            x=0,
            y=0,
            width=1200,
            height=800,
            transform=1,
            scale=2,
            name="screen",
            focused=True,
            activeWorkspace={"name": "1"},
        )
        client = {
            "mapped": True,
            "pid": 123,
            "class": "kitty",
            "address": "0xff",
            "title": "test",
            "at": [0, 0],
            "size": [200, 100],
            "monitor": 0,
            "workspace": {"name": "1"},
            "floating": True,
        }
        with patch.object(
            adapter, "command", side_effect=[json.dumps([monitor]), json.dumps([client])]
        ):
            layout = adapter.inspect()
        self.assertEqual(layout["outputs"][0][1], [0, 0, 400, 600])
        w = layout["windows"][0]
        with (
            patch.object(adapter, "command", return_value="error"),
            self.assertRaises(RuntimeError),
        ):
            adapter.move(w, w, True)

    def test_wezterm_tabs(self):
        adapter = WezTerm(self.settings)
        pane = dict(tab_id=1, window_id=2, cwd="file:///tmp/hello%20world", title="demo")
        w = dict(pid=123, uid="item", title="demo")
        with patch.object(adapter, "cli", return_value=json.dumps([pane])):
            meta = adapter.capture([w], self.root, {})["item"]
        adapter.validate(self.root / "item", meta)
        self.assertEqual(meta["folders"], ["/tmp/hello world"])
        with (
            patch.object(adapter, "cli", return_value=json.dumps([pane, pane])),
            self.assertRaises(ValueError),
        ):
            adapter.inspect(123)
        with self.assertRaises(ValueError):
            local_folder("file://remote.invalid/project")

    def test_multiplexer_hints(self):
        with (
            patch("termberth.hints.process_name", return_value="tmux: client"),
            patch("termberth.hints.subprocess.check_output", return_value="11 demo"),
        ):
            self.assertEqual(hint(dict(pids=[11]), {}), "tmux attach-session -t =demo")
        with (
            patch("termberth.hints.process_name", return_value="zellij"),
            patch("pathlib.Path.read_bytes", return_value=b"zellij\0attach\0demo\0"),
        ):
            self.assertEqual(hint(dict(pids=[1]), {}), "zellij attach demo")
