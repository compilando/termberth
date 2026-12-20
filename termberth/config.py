"""Portable configuration. Importing the package never touches the user's desktop."""

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

DEFAULTS = Path(__file__).with_name("defaults.toml")


LIMITS = {
    "save_interval_seconds": (5, 86400),
    "keep_snapshots": (1, 50),
    "capture_timeout_seconds": (1, 60),
    "monitor_wait_seconds": (0, 300),
    "placement_timeout_seconds": (1, 120),
}


def config_file():
    return Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "termberth/config.toml"


def state_dir():
    return Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "termberth"


def runtime_dir():
    if not os.getenv("XDG_RUNTIME_DIR"):
        raise ValueError("XDG_RUNTIME_DIR is required inside a graphical login")
    return Path(os.environ["XDG_RUNTIME_DIR"]) / "termberth"


@dataclass(frozen=True)
class Settings:
    desktop: str
    terminals: tuple[str, ...]
    save_interval_seconds: int
    save_on_logout: bool
    restore_on_login: bool
    capture_timeout_seconds: int
    monitor_wait_seconds: int
    placement_timeout_seconds: int
    keep_snapshots: int
    resume_hints: bool
    layout_only: bool
    exclude_dirs: tuple[str, ...]

    @classmethod
    def load(cls, path=None):
        path = path or config_file()
        return cls.parse(path.read_bytes() if path.exists() else b"")

    @classmethod
    def parse(cls, raw: bytes):
        data = tomllib.loads(DEFAULTS.read_text(encoding="utf-8"))
        data.update(tomllib.loads(raw.decode("utf-8")))
        return cls.from_values(data)

    @classmethod
    def from_values(cls, data: dict):
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"Unknown settings: {sorted(unknown)}")
        for key in ("save_on_logout", "restore_on_login", "resume_hints", "layout_only"):
            if type(data[key]) is not bool:
                raise ValueError(f"{key} must be a boolean")
        for key, (low, high) in LIMITS.items():
            if type(data[key]) is not int or not low <= data[key] <= high:
                raise ValueError(f"{key} must be an integer in {low}..{high}")
        names = data["terminals"]
        if (
            not isinstance(names, list)
            or not names
            or not all(isinstance(n, str) for n in names)
            or len(set(names)) != len(names)
        ):
            raise ValueError("terminals must be a non-empty array of unique names")
        if not isinstance(data["desktop"], str):
            raise ValueError("desktop must be a name")
        dirs = data["exclude_dirs"]
        if not isinstance(dirs, list) or any(
            not isinstance(d, str)
            or not (d.startswith("/") or d.startswith("~/"))
            or any(c in d for c in "\n\r\x00")
            for d in dirs
        ):
            raise ValueError("Excluded folders must start with / or ~/")
        return cls(**{**data, "terminals": tuple(names), "exclude_dirs": tuple(dirs)})

    def excludes(self, directory):
        path = Path(directory).resolve()
        return any(path.is_relative_to(Path(d).expanduser().resolve()) for d in self.exclude_dirs)
