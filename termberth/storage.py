"""Private, atomic snapshots with independent pins and named workspace references."""

import fcntl
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(json.dumps(data).encode())
            handle.flush()
            os.fsync(handle.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path, keep: int, *, create=True):
        self.root, self.keep = root, keep
        if not create and not root.exists():
            return
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise PermissionError(f"Expected a private directory (0700): {root}")

    @contextmanager
    def lock(self):
        with (self.root / ".catalog.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def labels(self):
        path = self.root / "labels.json"
        return read(path) if path.exists() else {"pins": [], "names": {}}

    def current(self):
        pointer = self.root / "current.json"
        if not pointer.exists():
            return None, {}
        ref = read(pointer)["snapshot"]
        if not isinstance(ref, str) or not ref.startswith("snapshot-"):
            raise ValueError("Invalid snapshot pointer")
        return self.load(ref)

    def load(self, ref):
        if ref == "current":
            path, layout = self.current()
            if path is None:
                raise ValueError("No current snapshot")
            return path, layout
        if ref.startswith("@"):
            ref = self.labels()["names"].get(ref[1:], "")
        if not re.fullmatch(r"snapshot-[A-Za-z0-9_-]+", ref):
            raise ValueError("Unknown workspace or invalid snapshot ID")
        path = self.root / ref
        if (
            path.is_symlink()
            or not (path / "layout.json").is_file()
            or (path / "layout.json").is_symlink()
        ):
            raise ValueError("Snapshot unavailable")
        data = read(path / "layout.json")
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("windows"), list)
        ):
            raise ValueError("Unsupported snapshot version")
        return path, data

    def catalog(self):
        labels = self.labels()
        rows = []
        for path in self.root.glob("snapshot-*"):
            try:
                _, layout = self.load(path.name)
                rows.append(
                    dict(
                        id=path.name,
                        saved=layout["saved"],
                        windows=len(layout["windows"]),
                        pinned=path.name in labels["pins"],
                        names=[k for k, v in labels["names"].items() if v == path.name],
                    )
                )
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return sorted(rows, key=lambda r: r["saved"], reverse=True)

    def label(self, ref, *, pin=None, name=None, forget=False):
        with self.lock():
            labels = self.labels()
            if forget:
                if name not in labels["names"]:
                    raise ValueError("Unknown workspace")
                del labels["names"][name]
            else:
                path, _ = self.load(ref)
                if name is not None:
                    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}", name):
                        raise ValueError("Use a short name with letters, numbers, spaces, . - or _")
                    labels["names"][name] = path.name
                if pin is not None:
                    pins = set(labels["pins"])
                    (pins.add if pin else pins.discard)(path.name)
                    labels["pins"] = sorted(pins)
            write(self.root / "labels.json", labels)

    def _prune(self, current):
        rows = self.catalog()
        keep = {current}
        progress = self.root / "progress.json"
        if progress.exists():
            receipt = read(progress)
            if not receipt["complete"]:
                keep.add(receipt["snapshot"])
        keep.update(row["id"] for row in rows if row["pinned"] or row["names"])
        keep.update(row["id"] for row in rows[: self.keep])
        nonempty = next((r for r in rows if r["windows"]), None)
        if nonempty:
            keep.add(nonempty["id"])
        for row in rows:
            if row["id"] not in keep:
                shutil.rmtree(self.root / row["id"], ignore_errors=True)

    @contextmanager
    def stage(self):
        with self.lock():
            with tempfile.TemporaryDirectory(prefix=".staging-", dir=self.root) as tmp:
                path = Path(tmp)
                yield path
                if not (path / "layout.json").is_file():
                    raise RuntimeError("Missing layout")
                final = self.root / ("snapshot-" + path.name.removeprefix(".staging-"))
                path.rename(final)
                write(self.root / "current.json", {"snapshot": final.name})
            self._prune(final.name)

    def claim_login(self, login):
        marker = self.root / "login.json"
        if marker.exists() and read(marker)["login"] == login:
            return False
        write(marker, dict(login=login, started=time.time()))
        return True
