import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from termberth.adapters import Factory
from termberth.config import Settings
from termberth.hints import hint
from termberth.service import Scheduler
from termberth.storage import Store
from termberth.terminals.kitty import choose
from termberth.workspace import Workspace


class Desktop:
    def __init__(self):
        self.items = [
            {
                "uid": app,
                "app": app,
                "pid": i,
                "title": "private",
                "rect": [10, 20, 600, 400],
                "desktops": ["desk"],
                "output": "A",
                "minimized": False,
            }
            for i, app in enumerate(["first", "second", "other"])
        ]
        self.calls = []

    def inspect(self):
        return dict(
            windows=[w.copy() for w in self.items],
            outputs=[["A", [0, 0, 800, 600]]],
            desktop="desk",
        )

    def place(self, targets, desktop, finalize):
        self.calls.append(finalize)
        self.items = [dict(w, pid=pid) for pid, w in targets.items()]
        return self.inspect()


class Adapter:
    def __init__(self, name, pid):
        self.name = name
        self.pid = pid
        self.started = []
        self.broken = False

    def matches(self, w):
        return w["app"] == self.name

    def capture(self, windows, dest, previous):
        if self.broken:
            return {}
        for w in windows:
            (dest / w["uid"]).mkdir()
        return {w["uid"]: {"id": self.name} for w in windows}

    def validate(self, path, meta):
        if meta["id"] != self.name:
            raise ValueError("Wrong payload")

    def launch(self, path, meta):
        self.started.append(meta["id"])
        return self.pid


class Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "config.toml"
        self.defaults = Settings.load(self.config)
        self.settings = replace(self.defaults, desktop="mock", terminals=("first", "second"))
        self.desktop = Desktop()
        self.first = Adapter("first", 10)
        self.second = Adapter("second", 11)
        self.factory = Factory(
            {"first": lambda s: self.first, "second": lambda s: self.second},
            {"mock": lambda s: self.desktop},
        )
        self.store = Store(self.root, 2)
        self.session = self.create("one")

    def create(self, login):
        return Workspace(self.settings, self.store, login, self.factory)

    def test_default_and_custom_intervals(self):
        self.assertEqual(self.defaults.save_interval_seconds, 900)
        self.config.write_text("save_interval_seconds = 1800\nresume_hints=false")
        settings = Settings.load(self.config)
        self.assertEqual(settings.save_interval_seconds, 1800)
        self.assertFalse(settings.resume_hints)

    def test_invalid_settings(self):
        for text in [
            "keep_snapshots=0",
            "save_interval_seconds=true",
            "save_interval_seconds=-5",
            "capture_timeout_seconds=0",
            "monitor_wait_seconds=-1",
            "terminals=[]",
            "bad_key=4",
            "save_on_logout=1",
            'terminals=["a","a"]',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.config.write_text(text)
                Settings.load(self.config)

    def test_unknown_adapter(self):
        for override in [dict(desktop="missing"), dict(terminals=("missing",))]:
            with self.assertRaises(ValueError):
                Factory().create(replace(self.defaults, **override))

    def test_factory_routes_multiple_terminals(self):
        snapshot = self.session.capture()
        self.assertEqual([w["adapter"] for w in snapshot["windows"]], ["first", "second"])
        self.assertNotIn("private", str(snapshot))

    def test_incomplete_capture_preserves_pointer(self):
        self.session.capture()
        path, _ = self.store.current()
        self.second.broken = True
        with self.assertRaises(RuntimeError):
            self.session.capture()
        self.assertEqual(self.store.current()[0], path)
        self.assertEqual(len(list(self.root.glob("snapshot-*"))), 1)

    def test_retention(self):
        for _ in range(5):
            self.session.capture()
        self.assertEqual(len(list(self.root.glob("snapshot-*"))), 2)
        self.assertTrue(self.store.current()[0].is_dir())

    def test_logout_preserves_disappearing_windows(self):
        self.session.capture()
        self.desktop.items = []
        self.assertEqual(len(self.session.capture(final=True)["windows"]), 2)
        self.assertEqual(self.session.capture()["windows"], [])

    @patch("termberth.workspace.time.sleep")
    def test_login_idempotent_and_size_before_desktops(self, sleep):
        self.session.capture()
        self.session.restore()
        self.assertFalse(self.first.started)
        second = self.create("two")
        self.assertEqual(second.restore(), [])
        second.restore()
        self.assertEqual(self.first.started, ["first"])
        self.assertEqual(self.second.started, ["second"])
        self.assertEqual(self.desktop.calls, [False, True])

    def test_disabled_restore(self):
        self.session.capture()
        self.settings = replace(self.settings, restore_on_login=False)
        self.create("two").restore()
        self.assertFalse(self.first.started)

    def test_missing_adapter_fails_before_launch(self):
        self.session.capture()
        self.settings = replace(self.settings, terminals=("first",))
        with self.assertRaises(RuntimeError):
            self.create("two").restore()
        self.assertFalse(self.first.started)

    def test_logout_cooldown(self):
        scheduler = Scheduler(self.session, lambda: 12)
        with patch.object(self.session, "capture", return_value={"windows": []}) as save:
            scheduler.logout()
            scheduler.logout()
            scheduler.save()
            save.assert_called_once_with(True)
            scheduler.clock = lambda: 73
            scheduler.save()
            self.assertEqual(save.call_count, 2)

    def test_disabled_logout(self):
        self.settings = replace(self.settings, save_on_logout=False)
        scheduler = Scheduler(self.create("two"))
        scheduler.logout()
        self.assertIsNone(self.store.current()[0])

    def test_multiple_kitty_windows(self):
        options = [dict(id=1, title="a"), dict(id=2, title="b")]
        self.assertEqual(choose({"title": "a"}, options, {"id": 2})["id"], 2)
        self.assertEqual(choose({"title": "a"}, options, {})["id"], 1)

    @patch("termberth.hints.process_name", return_value="codex")
    def test_ambiguous_hint_uses_picker(self, process):
        info = {"cwd": "/project", "pids": [12]}
        self.assertEqual(hint(info, {"/project": {"a", "b"}}), "codex resume")
        self.assertEqual(hint(info, {"/project": {"a"}}), "codex resume a")

    def test_invalid_window_id(self):
        self.desktop.items[0]["uid"] = "../outside"
        with self.assertRaises(ValueError):
            self.session.capture()

    def test_skip_missing_session(self):
        self.assertEqual(self.session.restore(), [])
        self.assertFalse(self.desktop.calls)

    def test_unavailable_displays_do_not_clear_snapshot(self):
        self.session.capture()
        before = self.store.current()[0]
        with (
            patch.object(self.desktop, "inspect", return_value=dict(outputs=[], windows=[])),
            self.assertRaises(RuntimeError),
        ):
            self.session.capture()
        self.assertEqual(self.store.current()[0], before)

    def test_unknown_snapshot_version(self):
        self.session.capture()
        path, _ = self.store.current()
        (path / "layout.json").write_text('{"version":99}')
        with self.assertRaises(ValueError):
            self.session.restore()

    def test_private_state_directory(self):
        self.root.chmod(0o755)
        with self.assertRaises(PermissionError):
            Store(self.root, 2)

    def test_no_incomplete_launch_on_ambiguous_adapters(self):
        self.second.matches = self.first.matches
        with self.assertRaises(RuntimeError):
            self.session.capture()
        self.assertIsNone(self.store.current()[0])

    def test_empty_periodic_snapshot_disables_reopen(self):
        self.session.capture()
        self.desktop.items = []
        self.session.capture()
        self.create("two").restore()
        self.assertFalse(self.first.started)

    def test_only_text_resume_hints(self):
        from termberth.terminals.kitty import prepare

        payload = self.root / "payload"
        (payload / "scrollback").mkdir(parents=True)
        text = payload / "scrollback/1"
        text.write_text("test")
        with patch("termberth.terminals.kitty.runtime_dir", return_value=self.root):
            with self.assertRaises(ValueError):
                prepare(payload, {"hints": {"1": "codex resume\nother"}})
            copy = prepare(payload, {"hints": {"1": "codex resume"}})
        self.assertEqual(text.read_text(), "test")
        self.assertIn("codex resume", (copy / "scrollback/1").read_text())

    def test_missing_last_payload_cannot_start_first_window(self):
        self.session.capture()
        path, _ = self.store.current()
        (path / "second").rmdir()
        with self.assertRaises(ValueError):
            self.create("two").restore()
        self.assertFalse(self.first.started)
        self.assertFalse((self.root / "login.json").exists())

    def test_preflight_validates_every_adapter_before_claim(self):
        self.session.capture()
        with (
            patch.object(self.second, "validate", side_effect=ValueError("broken")),
            self.assertRaises(ValueError),
        ):
            self.create("two").restore()
        self.assertFalse(self.first.started)
        self.assertFalse((self.root / "login.json").exists())

    def test_duplicate_window_ids_keep_previous_snapshot(self):
        self.session.capture()
        previous = self.store.current()[0]
        self.desktop.items[1]["uid"] = "first"
        with self.assertRaises(ValueError):
            self.session.capture()
        self.assertEqual(self.store.current()[0], previous)

    def test_ambiguous_window_mapping_keeps_candidates(self):
        choices = [dict(id=i, title="same") for i in [1, 2]]
        with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
            choose({"title": "same"}, choices, {})
        self.assertEqual(len(choices), 2)
        self.assertEqual(choose({"title": "same"}, choices, {"id": 2})["id"], 2)

    def test_exact_title_precedes_prefix(self):
        choices = [dict(id=1, title="api"), dict(id=2, title="api-tests")]
        self.assertEqual(choose({"title": "api-tests"}, choices, {})["id"], 2)

    def test_shutdown_while_capture_is_busy(self):
        scheduler = Scheduler(self.session, lambda: 12)
        calls = []

        def capture(final):
            calls.append(final)
            if not final:
                scheduler.logout()
            return {"windows": []}

        with patch.object(self.session, "capture", capture):
            scheduler.save()
        self.assertEqual(calls, [False, True])

    def test_adapter_validation_failure_keeps_previous_generation(self):
        self.session.capture()
        previous = self.store.current()[0]
        with (
            patch.object(self.second, "validate", side_effect=ValueError("broken")),
            self.assertRaises(ValueError),
        ):
            self.session.capture()
        self.assertEqual(self.store.current()[0], previous)

    def test_pins_and_names_outlive_retention(self):
        self.session.capture()
        first = self.store.current()[0]
        self.store.label("current", pin=True, name="Project")
        self.store.label("@Project", pin=False)
        for _ in range(3):
            self.session.capture()
        self.assertEqual(self.store.load("@Project")[0], first)
        self.store.label("current", name="Project", forget=True)
        self.session.capture()
        self.assertFalse(first.exists())

    def test_preserve_last_nonempty(self):
        self.session.capture()
        path = self.store.current()[0]
        self.desktop.items = []
        for _ in range(4):
            self.session.capture()
        self.assertTrue(path.exists())
        self.assertEqual(len(self.store.catalog()), 3)

    def test_bad_refs_and_labels(self):
        from termberth.storage import write

        self.session.capture()
        for ref in ("@absent", "../hidden", "snapshot-../a"):
            with self.assertRaises(ValueError):
                self.store.load(ref)
        with self.assertRaises(ValueError):
            self.store.label("current", name="../bad")
        write(self.root / "current.json", {"snapshot": "current"})
        with self.assertRaises(ValueError):
            self.store.current()

    @patch("termberth.workspace.time.sleep")
    def test_selective_manual_restore(self, sleep):
        self.session.capture()
        self.session.restore("current", only=[2])
        self.assertFalse(self.first.started)
        self.assertEqual(self.second.started, ["second"])
        self.assertFalse((self.root / "login.json").exists())

    @patch("termberth.workspace.process_stamp", return_value="test")
    @patch("termberth.workspace.time.sleep")
    def test_retry_keeps_confirmed_launch(self, sleep, stamp):
        self.session.capture()
        ws = self.create("next")
        with (
            patch.object(self.second, "launch", side_effect=RuntimeError()),
            self.assertRaises(RuntimeError),
        ):
            ws.restore()
        ws.restore("current", retry=True)
        self.assertEqual(self.first.started, ["first"])
        self.assertEqual(self.second.started, ["second"])
        with self.assertRaises(ValueError):
            ws.restore("current", retry=True)

    def test_logout_cooldown_expires(self):
        clock = [1]
        scheduler = Scheduler(self.session, lambda: clock[0])
        scheduler.logout()
        scheduler.logout()
        scheduler.save()
        self.assertEqual(len(self.store.catalog()), 1)
        clock[0] += 61
        scheduler.save()
        self.assertEqual(len(self.store.catalog()), 2)
