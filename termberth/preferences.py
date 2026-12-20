"""One editing model for the interactive and scriptable settings interfaces."""

import json
import os
import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .adapters import Factory
from .config import LIMITS, Settings, config_file


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    help: str
    alias: str = ""


FIELDS = (
    Field(
        "save_interval_seconds",
        "Save every",
        "Enter a duration such as 30s, 15m or 1h.",
        "interval",
    ),
    Field(
        "keep_snapshots",
        "Snapshots to keep",
        "Older snapshots are removed after the next successful save.",
        "keep",
    ),
    Field(
        "save_on_logout",
        "Save on logout",
        "Request a final snapshot when Plasma starts closing.",
        "on-logout",
    ),
    Field(
        "restore_on_login",
        "Restore on login",
        "Reopen the saved workspace once per graphical login.",
        "on-login",
    ),
    Field(
        "resume_hints",
        "Resume hints",
        "Show Claude, Codex, tmux and Zellij suggestions in Kitty.",
        "hints",
    ),
    Field(
        "monitor_wait_seconds",
        "Wait for monitors",
        "How long to wait for the original screens. Use 0 to skip.",
        "monitor-wait",
    ),
    Field(
        "capture_timeout_seconds",
        "Capture timeout",
        "How long to wait for a desktop or terminal response.",
        "capture-timeout",
    ),
    Field(
        "placement_timeout_seconds",
        "Placement timeout",
        "How long to retry window placement before switching desktops.",
        "placement-timeout",
    ),
    Field(
        "layout_only",
        "Layout only",
        "Skip terminal text, pane titles and resume hints in new saves.",
        "private",
    ),
    Field(
        "exclude_dirs",
        "Excluded folders",
        "Comma-separated absolute folders or ~/paths. Use - to clear.",
        "exclude",
    ),
    Field("desktop", "Desktop", "The desktop adapter places windows and tracks virtual desktops."),
    Field("terminals", "Terminals", "Comma-separated list of terminal adapters to capture."),
)


def field_for(name: str) -> Field:
    for field in FIELDS:
        if name == field.key or (name and name == field.alias):
            return field
    raise ValueError(f"Unknown setting {name!r}. Run termberth config show to list settings.")


def display(key: str, value) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if key.endswith("_seconds"):
        for suffix, scale in (("h", 3600), ("m", 60), ("s", 1)):
            if (value or scale == 1) and value % scale == 0:
                return f"{value // scale}{suffix}"
    if key in ("terminals", "exclude_dirs"):
        return ", ".join(value) or "-"
    return str(value)


def parse_value(key: str, text: str):
    if key == "exclude_dirs":
        return [] if text.strip() == "-" else [part.strip() for part in text.split(",")]
    value = text.lower().strip()
    if key == "terminals":
        return [s.strip() for s in value.split(",")]
    if key == "desktop":
        return value
    if key in LIMITS:
        match = re.fullmatch(r"([0-9]+)\s*([smh]?)", value)
        if not match or (key == "keep_snapshots" and match[2]):
            raise ValueError(
                "Enter a whole number." if key == "keep_snapshots" else "Use seconds, 15m or 1h."
            )
        amount = int(match[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[match[2]]
        low, high = LIMITS[key]
        if not low <= amount <= high:
            raise ValueError(f"Choose between {display(key, low)} and {display(key, high)}.")
        return amount
    if value in ("true", "on", "yes", "1"):
        return True
    if value in ("false", "off", "no", "0"):
        return False
    raise ValueError("Choose on or off.")


def serialize(data: dict) -> str:
    return "".join(f"{key} = {json.dumps(value)}\n" for key, value in data.items())


def render(original: bytes, old: dict, new: dict) -> bytes:
    """Preserve comments for simple assignments. Reparse to guard against unintended edits."""
    if not original:
        return serialize(new).encode()
    text = original.decode("utf-8")
    for key, value in new.items():
        if old[key] == value:
            continue
        line = re.compile(rf"^([ \t]*{key}[ \t]*=[ \t]*)([^#\r\n]*?)([ \t]*(?:#.*)?\r?)$", re.M)
        replacement = json.dumps(value)

        def replace_value(match: re.Match[str], val: str = replacement) -> str:
            return match[1] + val + match[3]

        text, count = line.subn(replace_value, text)
        if not count:
            text = text.rstrip("\r\n") + f"\n{key} = {replacement}\n"
    try:
        if asdict(Settings.parse(text.encode())) == new:
            return text.encode()
    except ValueError:
        pass
    # Quoted keys and multiline arrays can span arbitrary source lines.
    # The complete original is always retained in config.toml.bak.
    return serialize(new).encode()


def atomic_write(path: Path, content: bytes):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


class Preferences:
    def __init__(self):
        self.path = config_file()
        self.original = self.path.read_bytes() if self.path.exists() else b""
        self.saved = asdict(Settings.parse(self.original))
        self.values = self.saved.copy()
        self.defaults = asdict(Settings.parse(b""))
        self.factory = Factory()

    @property
    def dirty(self):
        return self.saved != self.values

    def change(self, key: str, text: str):
        data = {**self.values, key: parse_value(key, text)}
        for name in ("terminals", "exclude_dirs"):
            data[name] = list(data[name])
        settings = Settings.from_values(data)
        self.factory.create(settings)
        self.values = asdict(settings)

    def save(self):
        if self.path.is_symlink():
            raise ValueError("Config is a symlink. Edit its target directly.")
        current = self.path.read_bytes() if self.path.exists() else b""
        if current != self.original:
            raise ValueError("File changed elsewhere. Reopen settings.")
        if self.path.exists() and not self.dirty:
            self.factory.create(Settings.parse(self.original))
            return
        result = render(self.original, self.saved, self.values)
        self.factory.create(Settings.parse(result))
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.original:
            atomic_write(self.path.with_suffix(".toml.bak"), self.original)
        atomic_write(self.path, result)
        self.original = result
        self.saved = self.values.copy()


def service_state() -> str:
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", "termberth.service"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return result.stdout.strip() or "unavailable"
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"


def apply_settings():
    if service_state() != "active":
        return "Saved. Settings take effect when Termberth starts."
    try:
        subprocess.run(
            ["systemctl", "--user", "try-restart", "termberth.service"],
            capture_output=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Saved. Could not restart termberth.service.") from exc
    return "Saved. Restart requested for the Termberth service."
