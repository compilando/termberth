"""Simulate two graphical logins with private KWin instances and real Kitty windows."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from termberth.config import Settings, runtime_dir, state_dir
from termberth.diagnostics import connect
from termberth.service import serve
from termberth.storage import Store
from termberth.terminals.kitty import WATCHER, Kitty, prepare
from termberth.workspace import Workspace


def daemon():
    # Keep test clients inside the disposable Wayland session, away from user systemd.
    def launch(adapter, payload, metadata):
        env = dict(os.environ, KITTY_RESTORE_LOGOUT_SNAPSHOT=str(prepare(payload, metadata)))
        return subprocess.Popen(["kitty", *metadata["options"]], env=env).pid

    with patch.object(Kitty, "launch", launch):
        serve(Settings.load())


def login():
    from contextlib import ExitStack

    settings = Settings.load()
    connect(settings)
    store = Store(state_dir(), 2)
    ws = Workspace(settings, store, "test")

    def stop(p):
        p.terminate()
        p.wait(timeout=5)

    with ExitStack() as stack:

        def spawn(*args, **kwargs):
            p = subprocess.Popen(args, **kwargs)
            stack.callback(stop, p)
            return p

        compositor = spawn(
            "kwin_wayland",
            "--virtual",
            "--width",
            "1280",
            "--height",
            "800",
            "--socket",
            "test-wayland",
            "--no-lockscreen",
            "--no-kactivities",
            "--no-global-shortcuts",
        )
        for _ in range(60):
            assert compositor.poll() is None
            try:
                if ws.desktop.inspect()["outputs"]:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise TimeoutError("Virtual KWin unavailable")
        first = os.environ["XDG_SESSION_ID"] == "one"
        if first:
            spawn(
                "kitty",
                "/bin/sh",
                "-c",
                "printf 'SYNTHETIC-OUTPUT\\n'; sleep 90",
                cwd=Path.home() / "project",
            )
            for _ in range(60):
                if ws.desktop.inspect()["windows"] and list(runtime_dir().glob("ready-*")):
                    break
                time.sleep(0.1)
            time.sleep(0.4)
        for _ in range(2):
            previous, old = store.current()
            p = spawn(sys.executable, "-c", "from tests.smoke_login import daemon; daemon()")
            for _ in range(120):
                assert p.poll() is None
                path, layout = store.current()
                if path and path != previous:
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError("No new snapshot")
            assert len(layout["windows"]) == 1
            w = layout["windows"][0]
            assert w["metadata"]["folders"] == [str(Path.home() / "project")]
            assert b"SYNTHETIC-OUTPUT" in (path / w["uid"] / "scrollback/1").read_bytes()
            assert "sleep 90" not in (path / w["uid"] / "session.kitty-session").read_text()
            if old:
                assert old["windows"][0]["rect"] == w["rect"]
            stop(p)
        print(
            "Verified graphical login",
            os.environ["XDG_SESSION_ID"],
            "and daemon restart",
            flush=True,
        )


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "project").mkdir()
        (home / ".config/kitty").mkdir(parents=True)
        (home / ".config/termberth").mkdir()
        (home / ".config/termberth/config.toml").write_text(
            "save_on_logout=false\nmonitor_wait_seconds=0\nresume_hints=false\n"
        )
        (home / ".config/kitty/kitty.conf").write_text(
            f"watcher {WATCHER}\nshell /usr/bin/sleep 90\nlinux_display_server wayland\n"
        )
        for sid in ("one", "two"):
            runtime = home / sid
            runtime.mkdir(mode=0o700)
            env = dict(
                HOME=tmp,
                PATH="/usr/bin",
                XDG_RUNTIME_DIR=str(runtime),
                XDG_SESSION_ID=sid,
                XDG_SESSION_TYPE="wayland",
                LANG="C.UTF-8",
                SHELL="/bin/bash",
                WAYLAND_DISPLAY="test-wayland",
                LIBGL_ALWAYS_SOFTWARE="1",
                QT_QUICK_BACKEND="software",
            )
            subprocess.run(
                [
                    "dbus-run-session",
                    "--",
                    sys.executable,
                    "-c",
                    "from tests.smoke_login import login; login()",
                ],
                env=env,
                check=True,
                timeout=45,
            )


if __name__ == "__main__":
    main()
