"""Interactive workspace browser. All restore actions require confirmation."""

import curses
import subprocess
import time
from contextlib import suppress
from datetime import datetime

from .config import Settings, state_dir
from .diagnostics import checks, connect
from .maps import monitors
from .preferences import Preferences, display, service_state
from .preview import plan_layout
from .screen import Theme, View, clip, interval, title
from .service import login_id
from .storage import Store
from .tui import BACKSPACE, ENTER, Editor
from .workspace import Workspace

UP = (curses.KEY_UP, ord("k"))
DOWN = (curses.KEY_DOWN, ord("j"))
ERRORS = (ValueError, KeyError, RuntimeError, ImportError, OSError, subprocess.SubprocessError)


def count(n, what):
    return f"{n} {what}" + ("s" if n != 1 else "")


def when(stamp):
    saved = datetime.fromtimestamp(stamp)
    days = (datetime.now().date() - saved.date()).days
    return (
        "Today" if days == 0 else "Yesterday" if days == 1 else saved.strftime("%d %b %Y")
    ) + saved.strftime("  %H:%M")


def age(stamp):
    elapsed = max(0, int(time.time() - stamp))
    if elapsed < 60:
        return "Just now"
    if elapsed < 3600:
        return f"{elapsed // 60} min ago"
    if elapsed < 86400:
        return f"{elapsed // 3600} h ago"
    return count(elapsed // 86400, "day") + " ago"


def summary(layout):
    windows = layout["windows"]
    tabs = sum(w["metadata"].get("tabs", 1) for w in windows)
    desktops = {d for w in windows for d in w["desktops"]}
    return (
        count(len(windows), "window"),
        count(tabs, "tab"),
        count(len(layout["outputs"]), "display"),
        count(len(desktops), "desktop") if desktops else "All desktops",
    )


class Dashboard:
    def __init__(self, screen):
        self.screen = screen
        self.theme = Theme()
        self.page = self.cursor = 0
        self.message = ""
        self.editor: Editor | None = None
        self.saving_until = 0.0
        self.latest = None
        self.refresh()

    def refresh(self):
        self.settings = Settings.load()
        self.store = Store(state_dir(), self.settings.keep_snapshots, create=False)
        self.rows = self.store.catalog()
        self.names = sorted(self.store.labels()["names"].items())
        self.state = service_state()
        self.results = (
            sorted(checks(self.settings), key=lambda result: result[0] != "WARN")
            if self.page == 4
            else []
        )
        if self.page == 0:
            if self.message == "Snapshot saved.":
                self.message = ""
            previous = self.latest
            self.latest = None
            self.layout = {}
            if self.rows:
                ref = self.rows[0]["id"]
                _, self.layout = self.store.load(ref)
                self.latest = ref
            if self.saving_until and self.latest and previous != self.latest:
                self.message = "Snapshot saved."
                self.saving_until = 0
            elif self.saving_until and time.monotonic() > self.saving_until:
                self.message = "No new snapshot yet. Check Diagnostics."
                self.saving_until = 0

    def prompt(self, label):
        value = ""
        self.screen.timeout(-1)
        while True:
            h, w = self.screen.getmaxyx()
            if h < 3 or w < 12:
                return None
            self.screen.move(h - 2, 0)
            self.screen.clrtoeol()
            text = label + "  " + value + "_"
            self.screen.addstr(h - 2, 1, clip(text[-(w - 3) :], w - 3), self.theme.accent)
            key = self.screen.getch()
            if key == 27:
                return None
            if key in ENTER:
                return value.strip()
            if key in BACKSPACE:
                value = value[:-1]
            elif 32 <= key <= 126 and len(value) < 100:
                value += chr(key)

    def confirm(self, label):
        return (self.prompt(label + " [y/N]") or "").lower() == "y"

    def home(self, v):
        s = self.settings
        y = v.top
        room = v.bottom - y
        height = min(14, max(7, room - 6) if room >= 12 else room - 1)
        if v.w < 54:
            height = min(6, height)
        if self.latest:
            stamp = self.layout["saved"]
            v.box(y, height, "Latest snapshot", age(stamp))
            info = summary(self.layout)
            start = y + max(1, (height - 3) // 2)
            v.put(start, 3, when(stamp), curses.A_BOLD)
            mapped = (
                height >= 7
                and v.w >= 54
                and monitors(v, self.layout, y + 1, 28, v.w - 30, height - 2)
            )
            if mapped:
                v.put(start + 2, 3, " · ".join(info[:2]), v.t.accent, 23)
                v.put(start + 3, 3, " · ".join(info[2:]), v.t.dim, 25)
            else:
                v.put(start + 1, 3, " · ".join(info[:2]), v.t.accent)
                if height >= 5:
                    v.put(start + 2, 3, " · ".join(info[2:]), v.t.dim)
        else:
            height = min(height, 7)
            v.box(y, height, "Latest snapshot")
            v.put(y + 1, 3, "No snapshots yet", curses.A_BOLD)
            hint = (
                "Press s to save your first layout."
                if self.state == "active"
                else "Open Diagnostics to check setup."
            )
            v.put(y + 2, 3, hint, v.t.dim, v.w - 6)
        y += height
        if v.bottom - y >= 5:
            y += int(v.bottom - y >= 6)
            half = v.w // 2
            sections: list[tuple[int, str, list[tuple[str, str | int | bool]]]] = [
                (
                    1,
                    "Automation",
                    [
                        ("Save every", display("save_interval_seconds", s.save_interval_seconds)),
                        ("Save on logout" if v.w >= 56 else "On logout", s.save_on_logout),
                        ("Restore on login" if v.w >= 56 else "On login", s.restore_on_login),
                    ],
                ),
                (
                    half + 2,
                    "Library",
                    [
                        ("Snapshots", len(self.rows)),
                        ("Workspaces", len(self.names)),
                        (
                            "Terminal history" if v.w >= 56 else "History",
                            not s.layout_only and "kitty" in s.terminals,
                        ),
                    ],
                ),
            ]
            for x, label, rows in sections:
                v.put(y, x, label, v.t.secondary | curses.A_BOLD)
                for i, (name, value) in enumerate(rows, 1):
                    text = ("On" if value else "Off") if isinstance(value, bool) else str(value)
                    v.put(y + i, x, name, v.t.dim)
                    v.put(
                        y + i,
                        x + half - 4 - len(text),
                        text,
                        v.t.good if value is True else curses.A_BOLD,
                    )
        elif v.bottom - y >= 1:
            v.put(
                y,
                1,
                "Every "
                + display("save_interval_seconds", s.save_interval_seconds)
                + " · "
                + count(len(self.rows), "snapshot")
                + " · "
                + count(len(self.names), "workspace"),
                v.t.dim,
            )
        actions = [("s", "Save now")]
        if self.latest:
            actions.append(("Enter", "Preview"))
        actions.append(("f", "Refresh"))
        v.footer(actions, self.message, move=False)

    def collection(self, v):
        named = self.page == 2
        n = len(self.names if named else self.rows)
        self.cursor = max(0, min(self.cursor, n - 1))
        v.heading(
            v.top,
            "Named workspaces" if named else "Snapshot history",
            f"{self.cursor + 1} / {n}" if n else "",
        )
        if not n:
            info = (
                "Choose a snapshot and press n to name it."
                if named
                else "Press s on Home to save a snapshot."
            )
            v.put(v.top + 2, 0, info, v.t.dim)
            v.footer([("2", "Snapshots")] if named else [("1", "Home")], self.message)
            return
        by_ref = {r["id"]: r for r in self.rows}
        wide = v.w >= 62
        col = 24 if wide else 17
        v.put(v.top + 1, 2, "WORKSPACE" if named else "SAVED", v.t.dim)
        v.put(v.top + 1, col, "WINDOWS", v.t.dim)
        v.put(v.top + 1, col + 10, "SNAPSHOT" if named else "DETAILS", v.t.dim)
        room = v.bottom - v.top - 2
        if room >= 9:
            height = min(10, room - max(4, min(n, 7)))
            if height >= 5:
                ref = self.names[self.cursor][1] if named else self.rows[self.cursor]["id"]
                if ref in by_ref:
                    with suppress(OSError, ValueError, KeyError):
                        _, layout = self.store.load(ref)
                        y = v.bottom - height
                        v.box(y, height, ref, age(layout["saved"]))
                        info = summary(layout)
                        v.put(y + 1, 3, " · ".join(info[:2]), v.t.accent)
                        v.put(y + 2, 3, " · ".join(info[2:]), v.t.dim)
                        if v.w >= 56:
                            monitors(v, layout, y + 1, 28, v.w - 30, height - 2)
                        room -= height + 1
        for y, i in enumerate(interval(self.cursor, n, room), v.top + 2):
            if named:
                label, ref = self.names[i]
                row = by_ref.get(ref)
                detail = when(row["saved"]) if row else "Missing"
            else:
                row = self.rows[i]
                label = (
                    when(row["saved"])
                    if wide
                    else datetime.fromtimestamp(row["saved"]).strftime("%d %b  %H:%M")
                )
                tags = (
                    (["Latest"] if i == 0 else [])
                    + (["Pinned"] if row["pinned"] else [])
                    + ["@" + name for name in row["names"]]
                )
                detail = " · ".join(tags) or row["id"].removeprefix("snapshot-")
            active = i == self.cursor
            style = v.t.selected if active else 0
            if active:
                v.put(y, 0, "▸".ljust(v.w), style)
            v.put(y, 2, label, style, col - 3)
            v.put(y, col, str(row["windows"]) if row else "—", style)
            v.put(y, col + 10, detail, style or v.t.secondary)
        actions = [("Enter", "Preview")]
        if named:
            actions.append(("d", "Forget"))
        else:
            actions.extend(
                [("p", "Unpin" if self.rows[self.cursor]["pinned"] else "Pin"), ("n", "Name")]
            )
        actions.append(("f", "Refresh"))
        v.footer(actions, self.message)

    def diagnostics(self, v):
        n = len(self.results)
        warnings = sum(level == "WARN" for level, _ in self.results)
        self.cursor = max(0, min(self.cursor, n - 1))
        v.heading(v.top, "System checks", count(warnings, "warning") if warnings else f"{n} passed")
        room = v.bottom - v.top - 2
        for y, i in enumerate(interval(self.cursor, n, room), v.top + 2):
            level, text = self.results[i]
            if i == self.cursor:
                v.put(y, 0, "▸", v.t.accent)
            v.put(y, 2, "✓" if level == "OK" else "!", v.t.good if level == "OK" else v.t.warn)
            v.put(y, 5, text, curses.A_BOLD if i == self.cursor else 0)
        v.footer([("f", "Run again")], self.message)

    def draw(self):
        v = View(self.screen, self.theme)
        if v.small:
            return
        s = self.settings
        context = title(s.desktop) + "  /  " + ", ".join(map(title, s.terminals))
        v.header(self.state, self.page, context)
        if self.page == 0:
            self.home(v)
        elif self.page in (1, 2):
            self.collection(v)
        elif self.page == 3 and self.editor:
            self.editor.draw(v)
        else:
            self.diagnostics(v)

    def preview(self, ref):
        path, layout = self.store.load(ref)
        ws = Workspace(self.settings, self.store, "preview")
        chosen = set(range(1, len(layout["windows"]) + 1))
        outputs = layout["outputs"]
        live = False
        index = 0
        error = ""
        desktop_ids = list(dict.fromkeys(d for w in layout["windows"] for d in w["desktops"]))
        self.screen.timeout(-1)
        plan = plan_layout(layout, outputs)
        while True:
            rows = plan["windows"]
            v = View(self.screen, self.theme)
            if not v.small:
                v.header(
                    self.state,
                    "Connected displays" if live else "Saved layout",
                    f"{len(chosen)} of {len(rows)} selected",
                )
                y = v.top
                height = min(12, v.bottom - y - min(6, len(rows)) - 1)
                if height >= 4 and monitors(v, plan, y, 0, v.w, height, chosen, index + 1):
                    y += height + 1
                for line, i in enumerate(interval(index, len(rows), v.bottom - y), y):
                    row = rows[i]
                    style = v.t.selected if i == index else 0
                    mark = "✓" if i + 1 in chosen else " "
                    meta = row["metadata"]
                    detail = count(meta.get("tabs", 1), "tab")
                    if v.w >= 58:
                        detail = detail.ljust(10) + (
                            "Layout only" if meta.get("layout_only") else "With text"
                        )
                    if v.w >= 65:
                        desks = (
                            ",".join(str(desktop_ids.index(d) + 1) for d in row["desktops"])
                            or "All"
                        )
                        detail = f"Desk {desks:<4} " + detail
                    text = f" [{mark}]  {i + 1:>2}   {title(row['adapter']):<9} {clip(row['output'], 11):<11} {detail}"
                    v.put(line, 0, text.ljust(v.w), style)
                if not rows:
                    v.put(y, 0, "Empty workspace", v.t.dim)
                v.footer(
                    [
                        ("Space", "Toggle"),
                        ("r", "Restore"),
                        ("l", "Saved" if live else "Live"),
                        ("w", "Select"),
                        ("a", "All"),
                    ],
                    error,
                    True,
                )
            key = self.screen.getch()
            if key in (27, ord("q")):
                return
            if v.small:
                continue
            error = ""
            if key in UP + DOWN and rows:
                index = (index + (1 if key in DOWN else -1)) % len(rows)
            elif key == ord(" ") and rows:
                chosen.symmetric_difference_update({index + 1})
            elif key == ord("a"):
                chosen = set(range(1, len(rows) + 1))
            elif key == ord("l"):
                if not live:
                    connect(self.settings)
                    outputs = ws.desktop.inspect()["outputs"]
                else:
                    outputs = layout["outputs"]
                plan = plan_layout(layout, outputs)
                live = not live
            elif key == ord("w"):
                raw = self.prompt("Numbers e.g. 1 3 (blank = all)")
                if raw is not None:
                    try:
                        numbers = {int(x) for x in raw.replace(",", " ").split()}
                        if not numbers <= set(range(1, len(rows) + 1)):
                            raise ValueError
                        chosen = numbers or set(range(1, len(rows) + 1))
                    except ValueError:
                        error = "Enter valid window numbers."
            elif key == ord("r"):
                if not chosen:
                    error = "Select a window first."
                    continue
                ws.validate(path, plan_layout(layout, outputs, chosen))
                if self.confirm(f"Open {count(len(chosen), 'new window')}?"):
                    connect(self.settings)
                    pending = Workspace(self.settings, self.store, login_id()).restore(
                        path.name, only=sorted(chosen)
                    )
                    self.message = (
                        "Restored."
                        if not pending
                        else f"Check placement of {len(pending)} window(s)."
                    )
                    return

    def switch(self, page):
        self.page = page
        self.cursor = 0
        self.refresh()
        self.editor = Editor(Preferences()) if page == 3 else None

    def handle(self, key):
        self.message = ""
        editor = self.editor
        if editor and editor.edit is not None:
            editor.handle(key)
            return
        if (
            key in (9, curses.KEY_BTAB)
            or 49 <= key <= 53
            or (not editor and key in (curses.KEY_RIGHT, curses.KEY_LEFT))
        ):
            delta = -1 if key in (curses.KEY_LEFT, curses.KEY_BTAB) else 1
            page = key - 49 if 49 <= key <= 53 else (self.page + delta) % 5
            if page != self.page and (
                not editor or not editor.prefs.dirty or self.confirm("Discard changes?")
            ):
                self.switch(page)
        elif editor:
            editor.handle(key)
            self.state = editor.service
        elif key == ord("f"):
            self.refresh()
        elif self.page == 0 and key == ord("s"):
            subprocess.run(
                ["systemctl", "--user", "reload", "termberth.service"],
                check=True,
                capture_output=True,
                timeout=10,
            )
            self.saving_until = time.monotonic() + self.settings.capture_timeout_seconds * 2 + 3
            self.message = "Saving snapshot…"
        elif self.page == 0 and key in ENTER and self.latest:
            self.preview(self.latest)
        elif key in UP + DOWN and self.page != 0:
            self.cursor += 1 if key in DOWN else -1
        elif self.page in (1, 2) and (self.rows if self.page == 1 else self.names):
            if self.page == 1:
                row = self.rows[self.cursor]
                ref = row["id"]
                if key == ord("p"):
                    self.store.label(ref, pin=not row["pinned"])
                    self.refresh()
                if key == ord("n"):
                    name = self.prompt("Workspace name")
                    if name and (name not in dict(self.names) or self.confirm("Replace name?")):
                        self.store.label(ref, name=name)
                        self.refresh()
            else:
                name, ref = self.names[self.cursor]
                if key == ord("d") and self.confirm("Forget name?"):
                    self.store.label(ref, name=name, forget=True)
                    self.refresh()
            if key in ENTER:
                self.preview(ref)

    def run(self):
        with suppress(curses.error):
            curses.curs_set(0)
        curses.set_escdelay(40)
        while True:
            self.draw()
            delay = 500 if self.saving_until else 10000
            self.screen.timeout(delay if self.page == 0 else -1)
            key = self.screen.getch()
            try:
                if key == -1:
                    self.refresh()
                    continue
                if key in (27, ord("q")) and not (self.editor and self.editor.edit is not None):
                    if (
                        not self.editor
                        or not self.editor.prefs.dirty
                        or self.confirm("Discard changes?")
                    ):
                        return
                    continue
                h, w = self.screen.getmaxyx()
                if h >= 12 and w >= 44:
                    self.handle(key)
            except ERRORS as exc:
                if self.editor:
                    self.editor.message = str(exc)
                else:
                    self.message = str(exc)


def dashboard():
    try:
        curses.wrapper(lambda screen: Dashboard(screen).run())
    except curses.error as exc:
        raise RuntimeError("Interactive display unavailable. Use termberth --help.") from exc
