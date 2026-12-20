"""Opt-in offscreen Konsole test on a private session bus."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from termberth.config import Settings
from termberth.storage import write
from termberth.terminals.folders import Konsole


def exercise():
    root = Path.home()
    folders = [str(root / name) for name in ("one", "two")]
    for path in folders:
        Path(path).mkdir()
    write(root / "tabs.json", folders)
    adapter = Konsole(Settings.parse(b""))
    processes = []

    def start(args):
        p = subprocess.Popen(args, cwd=root, stderr=subprocess.DEVNULL)
        processes.append(p)
        return p.pid

    try:
        with patch("termberth.terminals.folders.start", start):
            pid = adapter.launch(root, dict(active=0))
        time.sleep(0.7)
        meta = adapter.capture([dict(uid="test", title="demo", pid=pid)], root, {})["test"]
        adapter.validate(root / "test", meta)
        assert meta["folders"] == folders and meta["active"] == 0, meta
        print("Verified Konsole directories, two tabs and active session.")
    finally:
        for p in processes:
            p.terminate()
            p.wait(timeout=5)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(
            HOME=tmp,
            PATH="/usr/bin",
            XDG_RUNTIME_DIR=tmp,
            QT_QPA_PLATFORM="offscreen",
            LANG="C.UTF-8",
            SHELL="/bin/bash",
        )
        subprocess.run(
            [
                "dbus-run-session",
                "--",
                sys.executable,
                "-c",
                "from tests.smoke_konsole import exercise; exercise()",
            ],
            env=env,
            check=True,
            timeout=25,
        )


if __name__ == "__main__":
    main()
