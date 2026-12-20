"""Non-destructive checks. Avoid reporting terminal text, directories and session IDs."""

import contextlib
import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path

from .adapters import Factory
from .config import runtime_dir, state_dir
from .preferences import service_state
from .preview import summary
from .storage import Store
from .terminals.kitty import WATCHER
from .workspace import Workspace, process_stamp


def kitty_conf():
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.environ.get("KITTY_CONFIG_DIRECTORY") or root / "kitty") / "kitty.conf"


def connect(settings):
    runtime_dir().mkdir(mode=0o700, exist_ok=True)
    if settings.desktop == "kwin" or "konsole" in settings.terminals:
        from dbus.mainloop.glib import DBusGMainLoop

        DBusGMainLoop(set_as_default=True)


def checks(settings):
    results = []

    def check(ok, text):
        results.append(("OK" if ok else "WARN", text))

    state = service_state()
    check(state == "active", f"User service {state}")
    for module in ("dbus", "gi"):
        check(importlib.util.find_spec(module) is not None, f"Python binding {module}")
    binaries = ["systemctl", "systemd-run", *settings.terminals]
    if "wezterm" in settings.terminals:
        binaries.append("wezterm-gui")
    if settings.desktop in ("sway", "hyprland"):
        binaries.append("swaymsg" if settings.desktop == "sway" else "hyprctl")
    for binary in binaries:
        check(shutil.which(binary) is not None, f"Executable {binary}")
    if "kitty" in settings.terminals:
        conf = kitty_conf()
        raw = conf.read_text() if conf.is_file() else ""
        check(f"watcher {WATCHER}" in raw.splitlines(), "Kitty watcher registered in main config")
        check(
            not re.search(r"(?im)^\s*restore_session_after_logout\s+(yes|true|1|on)\b", raw),
            "Kitty native logout restore disabled in main config",
        )
        api = False
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            api = (
                subprocess.run(
                    [
                        "/usr/bin/kitty" if Path("/usr/bin/kitty").exists() else "kitty",
                        "+runpy",
                        "from kitty.logout_session import save_snapshot, load_snapshot, scrollback_for_restore",
                    ],
                    capture_output=True,
                    timeout=4,
                ).returncode
                == 0
            )
        check(api, "Kitty snapshot API")
    desktop, terminals = Factory().create(settings)
    layout = None
    try:
        connect(settings)
        layout = desktop.inspect()
        check(
            bool(layout["outputs"]),
            f"{settings.desktop} reported {len(layout['outputs'])} monitor(s)",
        )
        if "kitty" in terminals:
            pids = {w["pid"] for w in layout["windows"] if terminals["kitty"].matches(w)}
            ready = 0
            for pid in pids:
                path = runtime_dir() / f"ready-{pid}"
                if path.exists() and path.read_text() == process_stamp(pid):
                    ready += 1
            check(len(pids) == ready, f"Kitty watchers ready {ready}/{len(pids)}")
    except Exception as exc:
        check(False, f"Desktop inspection unavailable ({type(exc).__name__})")
    try:
        store = Store(state_dir(), settings.keep_snapshots, create=False)
        path, saved = store.current()
        if path:
            Workspace(settings, store, "check").validate(path, saved)
            check(True, f"Validated {len(saved['windows'])} saved windows")
            count = sum(row["missing_folders"] for row in summary(saved))
            check(not count, f"Missing folders {count}")
            if layout:
                missing = set(dict(saved["outputs"])) - set(dict(layout["outputs"]))
                check(not missing, f"Missing monitors {len(missing)}")
        else:
            check(False, "No snapshot yet")
        check(not (store.root / "failed.json").exists(), "No unresolved restore failure")
    except (ValueError, RuntimeError, KeyError, OSError) as exc:
        check(False, f"Snapshot check failed ({type(exc).__name__}). Run termberth verify.")
    return results
