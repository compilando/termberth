"""Directory-only adapters. Never serialize a terminal's foreground command."""

import json
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from ..config import runtime_dir
from ..storage import read, write


def start(command):
    unit = f"app-termberth-{uuid4().hex}.service"
    subprocess.run(
        [
            "systemd-run",
            "--user",
            "--quiet",
            "--collect",
            "--service-type=exec",
            "--unit=" + unit,
            "--property=PartOf=graphical-session.target",
            "--working-directory=" + str(Path.home()),
            *command,
        ],
        check=True,
        timeout=10,
    )
    pid = int(
        subprocess.check_output(
            ["systemctl", "--user", "show", "-p", "MainPID", "--value", unit], timeout=5
        )
    )
    if pid <= 1:
        raise RuntimeError("Terminal exited during launch")
    return pid


def local_folder(uri):
    parsed = urlsplit(uri)
    if parsed.scheme != "file" or parsed.netloc not in (
        "",
        "localhost",
        socket.gethostname(),
        socket.getfqdn(),
    ):
        raise ValueError("Remote directories require manual resume")
    path = unquote(parsed.path)
    if not Path(path).is_absolute():
        raise ValueError("Missing local directory")
    return path


class Folders:
    classes: tuple[str, ...] = ()

    def __init__(self, settings):
        self.settings = settings

    def matches(self, window):
        return window["app"].lower() in self.classes

    def inspect(self, pid):
        raise NotImplementedError

    def capture(self, windows, destination, previous):
        result: dict[str, dict | None] = {}
        for pid in {w["pid"] for w in windows}:
            instance = self.inspect(pid)
            group = [w for w in windows if w["pid"] == pid]
            if len(group) != len(instance):
                raise ValueError("Cannot match all terminal windows")
            for w in sorted(group, key=lambda w: w["uid"] not in previous):
                uid = w["uid"]
                known = previous.get(uid, {}).get("id")
                choices = [i for i in instance if i["id"] == known] or [
                    i for i in instance if i.get("title") and w["title"].startswith(i["title"])
                ]
                if len(instance) == 1:
                    choices = instance
                if len(choices) != 1:
                    raise ValueError("Ambiguous shared terminal process")
                record = choices[0]
                instance.remove(record)
                folders = record["folders"]
                if any(self.settings.excludes(folder) for folder in folders):
                    result[uid] = None
                    continue
                path = destination / uid
                path.mkdir()
                write(path / "tabs.json", folders)
                result[uid] = dict(
                    id=record["id"],
                    tabs=len(folders),
                    folders=folders,
                    layout_only=True,
                    active=record.get("active", 0),
                )
        return result

    def validate(self, payload, metadata):
        path = payload / "tabs.json"
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing terminal tabs")
        folders = read(path)
        if not folders or folders != metadata["folders"] or len(folders) != metadata["tabs"]:
            raise ValueError("Invalid tab count")
        active = metadata.get("active")
        if type(active) is not int or not 0 <= active < len(folders):
            raise ValueError("Invalid active tab")
        for cwd in folders:
            if (
                not isinstance(cwd, str)
                or not Path(cwd).is_absolute()
                or any(c in cwd for c in "\n\r\0")
            ):
                raise ValueError("Invalid tab directory")


class Konsole(Folders):
    classes = ("org.kde.konsole", "konsole")

    def inspect(self, pid):
        import dbus

        bus = dbus.SessionBus()
        service = f"org.kde.konsole-{int(pid)}"
        if not bus.name_has_owner(service):
            raise RuntimeError("Konsole D-Bus service unavailable")

        def obj(path):
            return bus.get_object(service, path)

        from xml.etree import ElementTree

        xml = dbus.Interface(obj("/Windows"), "org.freedesktop.DBus.Introspectable").Introspect()
        result = []
        for node in ElementTree.fromstring(str(xml)).findall("node"):
            wid = node.attrib["name"]
            window = dbus.Interface(obj("/Windows/" + wid), "org.kde.konsole.Window")
            ids = list(map(int, window.sessionList()))
            active = ids.index(int(window.currentSession()))
            folders = []
            title = ""
            for index, sid in enumerate(ids):
                tab = dbus.Interface(obj(f"/Sessions/{sid}"), "org.kde.konsole.Session")
                cwd = Path(f"/proc/{int(tab.processId())}/cwd").readlink()
                folders.append(str(cwd))
                if index == active:
                    title = str(tab.title(1))
            result.append(dict(id=wid, folders=folders, active=active, title=title))
        return result

    def launch(self, payload, metadata):
        import dbus

        folders = read(payload / "tabs.json")
        pid = start(["konsole", "--separate", "--workdir", folders[0]])
        bus = dbus.SessionBus()
        name = f"org.kde.konsole-{pid}"
        deadline = time.monotonic() + self.settings.placement_timeout_seconds
        while True:
            try:
                if bus.name_has_owner(name):
                    window = dbus.Interface(
                        bus.get_object(name, "/Windows/1"), "org.kde.konsole.Window"
                    )
                    if window.sessionCount():
                        break
            except dbus.DBusException:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError("Konsole did not register its window")
            time.sleep(0.15)
        for cwd in folders[1:]:
            window.newSession("", cwd)
        ids = list(map(int, window.sessionList()))
        if len(ids) != len(folders):
            raise RuntimeError("Unexpected Konsole tab count")
        window.setCurrentSession(ids[metadata["active"]])
        return pid


class WezTerm(Folders):
    classes = ("org.wezfurlong.wezterm", "wezterm", "wezterm-gui")

    def cli(self, pid, *args):
        sock = runtime_dir().parent / "wezterm" / f"gui-sock-{int(pid)}"
        if not sock.is_socket():
            raise RuntimeError("WezTerm GUI socket not ready")
        return subprocess.check_output(
            ["wezterm", "cli", *args],
            env=dict(os.environ, WEZTERM_UNIX_SOCKET=str(sock)),
            text=True,
            timeout=self.settings.capture_timeout_seconds,
        )

    def inspect(self, pid):
        panes = json.loads(self.cli(pid, "list", "--format", "json"))
        groups: dict[int, dict] = {}
        for p in panes:
            group = groups.setdefault(p["window_id"], {})
            if p["tab_id"] in group:
                raise ValueError("WezTerm split panes are unsupported")
            group[p["tab_id"]] = p
        return [
            dict(
                id=wid,
                folders=[local_folder(p["cwd"]) for p in tabs.values()],
                title=next(iter(tabs.values())).get("title", ""),
            )
            for wid, tabs in groups.items()
        ]

    def launch(self, payload, metadata):
        folders = read(payload / "tabs.json")
        pid = start(["wezterm-gui", "start", "--always-new-process", "--cwd", folders[0]])
        deadline = time.monotonic() + self.settings.placement_timeout_seconds
        while True:
            try:
                windows = self.inspect(pid)
                if len(windows) == 1:
                    break
            except (RuntimeError, subprocess.CalledProcessError):
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError("WezTerm startup timed out")
            time.sleep(0.2)
        for folder in folders[1:]:
            self.cli(pid, "spawn", "--window-id", str(windows[0]["id"]), "--cwd", folder)
        return pid
