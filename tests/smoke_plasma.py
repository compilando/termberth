"""Opt-in live smoke test. Run as python3 -m tests.smoke_plasma inside Plasma."""

import os
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from dbus.mainloop.glib import DBusGMainLoop

from termberth.config import Settings, runtime_dir
from termberth.desktops.kwin import KWin
from termberth.storage import read
from termberth.terminals.kitty import WATCHER, Kitty


def main():
    os.umask(0o077)
    DBusGMainLoop(set_as_default=True)
    settings = replace(Settings.load(), resume_hints=False)
    desktop = KWin(settings)
    adapter = Kitty(settings)
    runtime_dir().mkdir(exist_ok=True, mode=0o700)

    def window(pid):
        for _ in range(24):
            for w in desktop.inspect()["windows"]:
                if w["pid"] == pid:
                    return w
            time.sleep(0.15)
        raise TimeoutError("Test window did not appear")

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        shell = base / "test-shell"
        shell.write_text("#!/bin/sh\nexec /usr/bin/sleep 8\n")
        shell.chmod(0o700)
        options = [
            "--config",
            "NONE",
            "--class",
            "termberth-test",
            "-o",
            f"watcher={WATCHER}",
            "-o",
            f"shell={shell}",
        ]
        original = subprocess.Popen(
            [
                "/usr/bin/kitty",
                *options,
                "/bin/sh",
                "-c",
                "printf 'Termberth smoke test\\n'; sleep 9",
            ],
            cwd=base,
        )
        before = window(original.pid)
        meta = adapter.capture([before], base, {})[before["uid"]]
        payload = base / before["uid"]
        adapter.validate(payload, meta)
        assert not read(payload / "process.json")["environ"]
        assert "sleep 9" not in (payload / "session.kitty-session").read_text()
        redacted = base / "redacted"
        redacted.mkdir()
        private = Kitty(replace(settings, layout_only=True))
        record = private.capture([before], redacted, {})[before["uid"]]
        private.validate(redacted / before["uid"], record)
        assert not record["hints"] and record["layout_only"]
        assert not (redacted / before["uid"] / "scrollback/1").read_bytes()
        excluded = Kitty(replace(settings, exclude_dirs=(str(base),)))
        assert excluded.capture([before], base, {})[before["uid"]] is None
        meta["options"] = options
        restored = adapter.launch(payload, meta)
        after = window(restored)
        layout = desktop.inspect()
        target = dict(before, active=False)
        x, y, width, height = target["rect"]
        target["rect"] = [x + 10, y + 10, width - 40, height - 40]
        desktop.place({restored: target}, layout["desktop"], False)
        time.sleep(0.6)
        desktop.place({restored: target}, layout["desktop"], True)
        time.sleep(0.4)
        after = window(restored)
        assert after["rect"] == target["rect"], (after["rect"], target["rect"])
        adapter.capture([after], base, {})
        second = base / after["uid"]
        assert b"Termberth smoke test" in (second / "scrollback/1").read_bytes()
        assert str(base) in (second / "session.kitty-session").read_text()
        original.wait(timeout=12)
        time.sleep(1)
        assert not any(w["pid"] in (restored, original.pid) for w in desktop.inspect()["windows"])
        print("Verified capture, launch, scrollback, directory, placement and automatic test exit.")


if __name__ == "__main__":
    main()
