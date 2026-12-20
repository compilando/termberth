"""Desktop-independent snapshot and restore orchestration."""

import logging
import re
import time
from pathlib import Path

from .adapters import Factory, Window
from .preview import plan_layout
from .storage import read, write


class Workspace:
    def __init__(self, settings, store, login, factory: Factory | None = None):
        self.settings, self.store, self.login = settings, store, login
        self.desktop, self.terminals = (factory or Factory()).create(settings)

    def capture(self, final=False):
        _, old = self.store.current()
        layout = self.desktop.inspect()
        if not layout["outputs"]:
            raise RuntimeError("No outputs reported")
        groups: dict[str, list[Window]] = {}
        selected = []
        seen: set[str] = set()
        for window in layout["windows"]:
            matches = [name for name, adapter in self.terminals.items() if adapter.matches(window)]
            if not matches:
                continue
            if len(matches) > 1:
                raise RuntimeError("Several adapters claimed the same window")
            uid = window["uid"]
            if not re.fullmatch(r"[a-zA-Z0-9_{}.-]+", uid) or uid in (".", ".."):
                raise ValueError("Invalid window ID")
            if uid in seen:
                raise ValueError("Duplicate window ID")
            seen.add(uid)
            name = matches[0]
            window["adapter"] = name
            groups.setdefault(name, []).append(window)
            selected.append(window)
        if final and old.get("login") == self.login and len(selected) < len(old["windows"]):
            logging.warning("Windows already closing. Keeping the last complete snapshot.")
            return old
        layout["version"] = 1
        layout["login"] = self.login
        layout["saved"] = time.time()
        layout["windows"] = selected
        previous = {w["uid"]: w["metadata"] for w in old.get("windows", [])}
        with self.store.stage() as path:
            skipped = set()
            for name, windows in groups.items():
                records = self.terminals[name].capture(windows, path, previous)
                for w in windows:
                    if w["uid"] in records and records[w["uid"]] is None:
                        skipped.add(w["uid"])
                        continue
                    if w["uid"] not in records or not (path / w["uid"]).is_dir():
                        raise RuntimeError(f"Incomplete capture from {name}")
                    self.terminals[name].validate(path / w["uid"], records[w["uid"]])
                    w["metadata"] = records[w["uid"]]
                    w.pop("title", None)
            layout["windows"] = [w for w in selected if w["uid"] not in skipped]
            write(path / "layout.json", layout)
        return layout

    def validate(self, path, layout):
        unknown = {w["adapter"] for w in layout["windows"]} - self.terminals.keys()
        if unknown:
            raise RuntimeError(f"Missing adapters for saved session: {sorted(unknown)}")
        # Check the whole snapshot before claiming the login or opening the first window.
        plan: list[tuple] = []
        seen: set[str] = set()
        for w in layout["windows"]:
            uid = w["uid"]
            payload = path / uid
            if (
                uid in seen
                or not re.fullmatch(r"[a-zA-Z0-9_{}.-]+", uid)
                or uid in (".", "..")
                or payload.is_symlink()
                or not payload.is_dir()
            ):
                raise ValueError(
                    f"Window {w.get('number', len(plan) + 1)} has a missing or invalid payload"
                )
            seen.add(uid)
            adapter = self.terminals[w["adapter"]]
            try:
                adapter.validate(payload, w["metadata"])
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise ValueError(
                    f"Window {w.get('number', len(plan) + 1)} has an invalid payload"
                ) from exc
            plan.append((adapter, payload, w))
        return plan

    def restore(self, ref=None, *, only=(), desk=None, mapping=None, missing="map", retry=False):
        with self.store.lock():
            return self._restore(ref, only, desk, mapping, missing, retry)

    def _restore(self, ref, only, desk, mapping, missing, retry):
        manual = ref is not None
        path, layout = self.store.load(ref) if manual else self.store.current()
        if not manual and (
            not self.settings.restore_on_login
            or not layout.get("windows")
            or layout["login"] == self.login
        ):
            return []
        if not manual:
            self.validate(path, layout)
        deadline = time.monotonic() + (0 if manual else self.settings.monitor_wait_seconds)
        while True:
            current = self.desktop.inspect()
            if (
                sorted(current["outputs"]) == sorted(layout["outputs"])
                or time.monotonic() >= deadline
            ):
                break
            time.sleep(0.5)
        layout = plan_layout(layout, current["outputs"], only, desk, mapping, missing)
        if not layout["windows"] and manual:
            raise ValueError("No windows matched this selection")
        plan = self.validate(path, layout)
        if not manual and not self.store.claim_login(self.login):
            return []
        progress = self.store.root / "progress.json"
        record = dict(
            login=self.login,
            snapshot=path.name,
            started={},
            complete=False,
            windows=[w["uid"] for _, _, w in plan],
        )
        if retry:
            last = read(progress)
            if (last["login"], last["snapshot"], last["complete"]) != (
                self.login,
                path.name,
                False,
            ):
                raise ValueError("No interrupted restore for this snapshot in this login")
            if last.get("windows") != record["windows"]:
                raise ValueError("Retry with the same window and desktop selection")
            record = last
        write(progress, record)
        targets: dict[int, Window] = {}
        for adapter, payload, w in plan:
            prev = record["started"].get(w["uid"])
            if prev and process_stamp(prev["pid"]) == prev["stamp"] and prev["stamp"]:
                pid = prev["pid"]
            else:
                pid = adapter.launch(payload, w["metadata"])
                record["started"][w["uid"]] = dict(pid=pid, stamp=process_stamp(pid))
                write(progress, record)
            if pid in targets:
                raise RuntimeError("Each restored window must have a distinct process ID")
            targets[pid] = w.copy()
            targets[pid].pop("metadata", None)
        deadline = time.monotonic() + self.settings.placement_timeout_seconds
        while True:
            current = self.desktop.place(targets, layout["desktop"], False)
            live = {w["pid"]: w for w in current["windows"]}
            if all(
                pid in live
                and (
                    live[pid]["rect"] == g["rect"]
                    or live[pid]["maximized"]
                    or live[pid]["fullscreen"]
                    or g.get("floating") is False
                )
                for pid, g in targets.items()
            ):
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.35)
        self.desktop.place(targets, layout["desktop"], True)
        time.sleep(0.5)
        live = {w["pid"]: w for w in self.desktop.inspect()["windows"]}
        missing = targets.keys() - live.keys()
        if missing:
            raise RuntimeError(f"{len(missing)} terminal windows failed to open")

        def position(window: Window):
            return window["rect"], window["output"], window["desktops"], window["minimized"]

        pending = [pid for pid, g in targets.items() if position(g) != position(live[pid])]
        write(
            self.store.root / "restore.json",
            dict(login=self.login, pending=pending, windows=len(targets)),
        )
        record["complete"] = True
        write(progress, record)
        if retry:
            (self.store.root / "failed.json").unlink(missing_ok=True)
        return pending


def process_stamp(pid):
    try:
        return Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None
