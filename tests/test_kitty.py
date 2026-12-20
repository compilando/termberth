import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from termberth.config import Settings
from termberth.hints import hint
from termberth.storage import write
from termberth.terminals.kitty import Kitty


class KittyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.adapter = Kitty(Settings.load(self.root / "missing"))
        self.meta = dict(options=[], hints={}, pane_ids=["1"])
        (self.root / "session.kitty-session").write_text("launch")
        (self.root / "scrollback").mkdir()
        (self.root / "scrollback/1").write_text("example")
        write(self.root / "process.json", dict(argv=[], environ={}))

    def test_valid_payload(self):
        self.adapter.validate(self.root, self.meta)

    def test_missing_history(self):
        self.meta["pane_ids"].append("2")
        with self.assertRaises(ValueError):
            self.adapter.validate(self.root, self.meta)

    def test_unexpected_environment(self):
        write(self.root / "process.json", dict(argv=[], environ={"NAME": "test"}))
        with self.assertRaises(ValueError):
            self.adapter.validate(self.root, self.meta)

    def test_symbolic_link(self):
        (self.root / "extra").symlink_to(self.root / "process.json")
        with self.assertRaises(ValueError):
            self.adapter.validate(self.root, self.meta)

    @patch("termberth.hints.process_name", return_value="claude")
    def test_wrong_directory_uses_picker(self, process_name):
        with patch("termberth.hints.read", return_value=dict(pid=123, cwd="/different")):
            self.assertEqual(hint(dict(pids=[123], cwd="/example"), {}), "claude --resume")
