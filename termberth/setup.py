"""First-run setup for the per-user installation."""

import os
import shutil
import subprocess
from pathlib import Path

from .config import DEFAULTS, config_file
from .diagnostics import kitty_conf
from .preferences import atomic_write
from .terminals.kitty import WATCHER


def setup(settings, enable=False):
    if enable and settings.desktop != "kwin":
        raise ValueError(
            "The installed unit targets Plasma. Use termberth serve in the compositor session."
        )
    if not config_file().exists():
        config_file().parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        atomic_write(config_file(), DEFAULTS.read_bytes())
    if "kitty" in settings.terminals:
        conf = kitty_conf()
        conf.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if conf.is_symlink():
            raise ValueError(f"Add watcher {WATCHER} to the linked Kitty config manually.")
        old = conf.read_bytes() if conf.exists() else b""
        line = f"watcher {WATCHER}".encode()
        if line not in old.splitlines():
            if old:
                backup = conf.with_name("kitty.conf.before-termberth")
                if not backup.exists():
                    shutil.copy2(conf, backup)
            atomic_write(conf, old + b"\n" + line + b"\n")
    if enable:
        if not (
            Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            / "systemd/user/termberth.service"
        ).exists():
            raise ValueError("Install the user unit with make install first.")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", "termberth.service"], check=True)
