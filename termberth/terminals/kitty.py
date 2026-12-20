"""Kitty watcher handshake and isolated window launch."""

import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from ..config import runtime_dir
from ..hints import hint, open_codex_sessions, process_name
from ..storage import read, write

WATCHER = Path(__file__).with_name("kitty_watcher.py")


def request(root, pids, timeout):
    for pid in pids:
        (root / str(pid)).mkdir()
    tmp = root.parent / "request.tmp"
    tmp.write_text(root.name)
    tmp.replace(root.parent / "request")
    replies: dict[int, dict] = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for pid in pids - replies.keys():
            f = root / str(pid) / "reply.json"
            if f.exists():
                replies[pid] = read(f)
        if len(replies) == len(pids):
            break
        time.sleep(0.04)
    return replies


def choose(window, options, previous):
    if not options:
        raise RuntimeError(f"No response from Kitty PID {window['pid']}. Check the watcher.")

    def score(option):
        stable = previous.get("id") == option["id"]
        title = bool(option["title"]) and window["title"].startswith(option["title"])
        if title and window["title"] == option["title"]:
            return stable, 2
        return stable, title

    best = max(options, key=score)
    if sum(score(option) == score(best) for option in options) != 1:
        raise RuntimeError(
            "Ambiguous Kitty windows. Set distinct titles or use separate processes."
        )
    options.remove(best)
    return best


def validate_hints(hints):
    for wid, cmd in hints.items():
        if not wid.isdigit() or not re.fullmatch(
            r"(?:(?:codex resume|claude --resume)(?: [a-f0-9-]{36})?|tmux attach-session(?: -t =[A-Za-z0-9_-]+)?|zellij attach(?: [A-Za-z0-9_-]+)?)",
            cmd,
        ):
            raise ValueError("Invalid manual resume hint")


def prepare(payload, metadata):
    # Kitty consumes its input. Restore from a disposable copy.
    root = runtime_dir() / "launch"
    root.mkdir(exist_ok=True, mode=0o700)
    path = root / uuid4().hex
    hints = metadata["hints"]
    validate_hints(hints)
    shutil.copytree(payload, path)
    for wid, cmd in hints.items():
        with (path / "scrollback" / wid).open("ab") as f:
            f.write(("\r\n\r\nResume manually with\r\n  " + cmd + "\r\n").encode())
    return path


class Kitty:
    def __init__(self, settings):
        self.settings = settings

    def matches(self, window):
        return window["app"].lower() == "kitty" and process_name(window["pid"]) == "kitty"

    def capture(self, windows, destination, previous):
        result: dict[str, dict | None] = {}
        with tempfile.TemporaryDirectory(dir=runtime_dir(), prefix="capture-") as tmp:
            root = Path(tmp)
            write(
                root / "policy.json",
                dict(
                    layout_only=self.settings.layout_only, exclude_dirs=self.settings.exclude_dirs
                ),
            )
            hints = self.settings.resume_hints and not self.settings.layout_only
            replies = request(
                root, {w["pid"] for w in windows}, self.settings.capture_timeout_seconds
            )
            active = open_codex_sessions() if hints else {}
            # Resolve known IDs before new windows can consume their matches.
            for w in sorted(windows, key=lambda w: w["uid"] not in previous):
                uid, pid = w["uid"], w["pid"]
                response = replies.get(pid, {})
                if "error" in response:
                    raise RuntimeError(f"Kitty PID {pid} failed: {response['error']}")
                meta = choose(w, response.get("windows", []), previous.get(uid, {}))
                if meta.get("excluded"):
                    result[uid] = None
                    continue
                panes = meta.pop("panes")
                meta["folders"] = [p["cwd"] for p in panes.values()]
                meta["layout_only"] = self.settings.layout_only
                meta.pop("title")
                meta["pane_ids"] = list(panes)
                meta["hints"] = {}
                if hints:
                    meta["hints"] = {k: c for k, i in panes.items() if (c := hint(i, active))}
                shutil.copytree(root / str(pid) / str(int(meta["id"])), destination / uid)
                result[uid] = meta
        return result

    def validate(self, payload, metadata):
        if any(f.is_symlink() for f in payload.rglob("*")):
            raise ValueError("Unexpected symbolic link in Kitty snapshot")
        session = payload / "session.kitty-session"
        if not session.is_file() or not session.stat().st_size:
            raise ValueError("Missing or empty Kitty session")
        process = read(payload / "process.json")
        if process.get("environ") != {} or process.get("argv") != metadata["options"]:
            raise ValueError("Inconsistent Kitty process settings")
        if not isinstance(metadata["options"], list) or not isinstance(metadata["hints"], dict):
            raise ValueError("Invalid Kitty metadata")
        options = metadata["options"]
        if len(options) % 2 or any(
            flag != "-o"
            or not re.fullmatch(
                r"background=#[A-Fa-f0-9]{6}|(?:font_size|background_opacity)=[0-9.]+", value
            )
            for flag, value in zip(options[::2], options[1::2], strict=True)
        ):
            raise ValueError("Unexpected Kitty launch options")
        validate_hints(metadata["hints"])
        history = payload / "scrollback"
        # Earlier preview snapshots did not record explicit pane IDs.
        ids = metadata.get("pane_ids", list(metadata["hints"]))
        if (
            not history.is_dir()
            or any(not wid.isdigit() or not (history / wid).is_file() for wid in ids)
            or not metadata["hints"].keys() <= set(ids)
        ):
            raise ValueError("Missing Kitty scrollback")

    def launch(self, payload, metadata):
        path = prepare(payload, metadata)
        unit = "app-termberth-" + uuid4().hex + ".service"
        args = [
            "systemd-run",
            "--user",
            "--quiet",
            "--collect",
            "--service-type=exec",
            "--unit=" + unit,
            "--property=PartOf=graphical-session.target",
            "--setenv=KITTY_RESTORE_LOGOUT_SNAPSHOT=" + str(path),
            "--working-directory=" + str(Path.home()),
            "/usr/bin/kitty" if Path("/usr/bin/kitty").exists() else "kitty",
            *metadata["options"],
        ]
        subprocess.run(args, check=True, timeout=10)
        pid = int(
            subprocess.check_output(
                ["systemctl", "--user", "show", "-p", "MainPID", "--value", unit], timeout=5
            )
        )
        if pid <= 1:
            raise RuntimeError("Unable to identify restored Kitty window")
        return pid
