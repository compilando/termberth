"""Interactive workspace browser. All restore actions require confirmation."""

import curses
import os
import subprocess
from contextlib import suppress

from .actions import describe
from .config import Settings, state_dir
from .diagnostics import checks, connect
from .preferences import Preferences, display, service_state
from .preview import diagram, plan_layout
from .service import login_id
from .storage import Store
from .tui import BACKSPACE, ENTER, Editor
from .workspace import Workspace

PAGES = ("Dashboard", "Snapshots", "Workspaces", "Settings", "Diagnostics")


class Dashboard:
    def __init__(self, screen):
        self.screen = screen
        self.page = self.cursor = 0
        self.message = ""
        self.accent = curses.A_BOLD
        if curses.has_colors() and "NO_COLOR" not in os.environ:
            with suppress(curses.error):
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                self.accent = curses.color_pair(1) | curses.A_BOLD
        self.refresh()

    def refresh(self):
        self.settings = Settings.load()
        self.store = Store(state_dir(), self.settings.keep_snapshots, create=False)
        self.rows = self.store.catalog()
        self.names = sorted(self.store.labels()["names"].items())
        self.state = service_state()
        self.results = checks(self.settings) if self.page == 4 else []

    def prompt(self, label):
        value = ""
        while True:
            h, w = self.screen.getmaxyx()
            self.screen.move(h - 2, 0)
            self.screen.clrtoeol()
            self.screen.addnstr(
                h - 2, 1, (label + " " + value + "_")[-(w - 3) :], w - 3, self.accent
            )
            key = self.screen.getch()
            if key == 27:
                return ""
            if key in ENTER:
                return value.strip()
            if key in BACKSPACE:
                value = value[:-1]
            elif 32 <= key <= 126 and len(value) < 100:
                value += chr(key)

    def contents(self):
        s = self.settings
        if self.page == 0:
            return [
                f"{s.desktop}  /  {', '.join(s.terminals)}",
                f"Save every {display('save_interval_seconds', s.save_interval_seconds)}    On logout {'on' if s.save_on_logout else 'off'}",
                f"Restore on login {'on' if s.restore_on_login else 'off'}",
                f"Kitty history {'off' if s.layout_only else 'on'}    Excluded folders {len(s.exclude_dirs)}",
                "",
                f"{len(self.rows)} snapshots    {len(self.names)} named workspaces",
                describe(self.rows[0])
                if self.rows
                else "No snapshots yet. See Diagnostics for setup.",
                "",
                "s  Save now    2  Browse snapshots    4  Edit settings",
            ], "f refresh"
        if self.page == 1:
            return list(
                map(describe, self.rows)
            ), "Enter preview   p pin/unpin   n name   f refresh"
        if self.page == 2:
            return [
                f"@{n}   {ref}" for n, ref in self.names
            ], "Enter preview   d forget name   f refresh"
        if self.page == 3:
            return [
                "Press Enter to edit settings.",
                "Use q in the editor to return here.",
            ], "Enter edit"
        return [f"{level:5} {text}" for level, text in self.results], "f run checks again"

    def draw(self, lines, keys, preview=False):
        self.screen.erase()
        h, w = self.screen.getmaxyx()
        if h < 12 or w < 44:
            self.screen.addnstr(0, 0, "Resize to 44 x 12 or press q.", max(0, w - 1))
            return
        width = min(96, w - 2)
        left = (w - width) // 2

        def put(y, text, style=0):
            self.screen.addnstr(y, left, text, width, style)

        put(
            0,
            "Termberth    /    "
            + ("Preview" if preview else PAGES[self.page])
            + "    /    "
            + self.state,
            self.accent,
        )
        if not preview:
            labels = PAGES if w >= 72 else ("Home", "Saved", "Names", "Edit", "Tests")
            x = left
            for i, label in enumerate(labels):
                tab = f"{i + 1} {label} "
                self.screen.addstr(2, x, tab, curses.A_REVERSE if i == self.page else 0)
                x += len(tab)
        room = h - 8
        self.cursor = max(0, min(self.cursor, len(lines) - 1))
        start = max(0, min(self.cursor - room // 2, len(lines) - room))
        for i, line in enumerate(
            (lines or ["Nothing saved here yet."])[start : start + room], start
        ):
            active = i == self.cursor and not preview and self.page in (1, 2)
            put(4 + i - start, line.ljust(width), curses.A_REVERSE if active else 0)
        put(h - 3, self.message, self.accent)
        put(h - 2, keys)
        put(
            h - 1,
            "Up/Down scroll   q back" if preview else "1-5 or Tab switch   Up/Down move   q quit",
            curses.A_DIM,
        )

    def move(self, key):
        if key in (curses.KEY_DOWN, ord("j")):
            self.cursor += 1
        if key in (curses.KEY_UP, ord("k")):
            self.cursor -= 1

    def preview(self, ref):
        path, layout = self.store.load(ref)
        ws = Workspace(self.settings, self.store, "preview")
        chosen: list[int] = []
        outputs = layout["outputs"]
        live = False
        while True:
            plan = plan_layout(layout, outputs, chosen)
            ws.validate(path, plan)
            title = "Connected displays" if live else "Saved displays"
            self.draw(
                [title, *diagram(plan, self.screen.getmaxyx()[1] - 2)],
                "w select windows   l toggle live   r restore",
                True,
            )
            key = self.screen.getch()
            if key in (27, ord("q")):
                return
            self.move(key)
            if key == ord("l"):
                if not live:
                    connect(self.settings)
                    outputs = ws.desktop.inspect()["outputs"]
                else:
                    outputs = layout["outputs"]
                live = not live
            if key == ord("w"):
                raw = self.prompt("Numbers e.g. 1 3 (blank = all)")
                chosen = [int(x) for x in raw.replace(",", " ").split()]
            if (
                key == ord("r")
                and plan["windows"]
                and self.prompt(f"Open {len(plan['windows'])} new window(s)? [y/N]").lower() == "y"
            ):
                connect(self.settings)
                pending = Workspace(self.settings, self.store, login_id()).restore(
                    path.name, only=chosen
                )
                self.message = f"Restored. Check placement of {len(pending)} window(s)."
                return

    def handle(self, key):
        self.message = ""
        if key in (9, curses.KEY_RIGHT, curses.KEY_LEFT, curses.KEY_BTAB) or 49 <= key <= 53:
            delta = -1 if key in (curses.KEY_LEFT, curses.KEY_BTAB) else 1
            self.page = key - 49 if 49 <= key <= 53 else (self.page + delta) % 5
            self.cursor = 0
            self.refresh()
        elif key == ord("f"):
            self.refresh()
        elif self.page == 0 and key == ord("s"):
            subprocess.run(
                ["systemctl", "--user", "reload", "termberth.service"],
                check=True,
                capture_output=True,
                timeout=10,
            )
            self.message = "Capture requested. Press f to refresh."
        elif self.page == 3 and key in ENTER:
            Editor(Preferences()).run(self.screen)
            self.refresh()
        elif self.page in (1, 2) and (self.rows if self.page == 1 else self.names):
            if self.page == 1:
                row = self.rows[self.cursor]
                ref = row["id"]
                if key == ord("p"):
                    self.store.label(ref, pin=not row["pinned"])
                    self.refresh()
                if key == ord("n"):
                    name = self.prompt("Workspace name")
                    if name and (
                        name not in dict(self.names)
                        or self.prompt("Replace name? [y/N]").lower() == "y"
                    ):
                        self.store.label(ref, name=name)
                        self.refresh()
            else:
                name, ref = self.names[self.cursor]
                if key == ord("d") and self.prompt("Forget name? [y/N]").lower() == "y":
                    self.store.label(ref, name=name, forget=True)
                    self.refresh()
            if key in ENTER:
                saved = self.cursor
                self.cursor = 0
                try:
                    self.preview(ref)
                finally:
                    self.cursor = saved
            self.move(key)
        else:
            self.move(key)

    def run(self):
        with suppress(curses.error):
            curses.curs_set(0)
        curses.set_escdelay(40)
        while True:
            self.draw(*self.contents())
            key = self.screen.getch()
            if key in (27, ord("q")):
                return
            h, w = self.screen.getmaxyx()
            if h >= 12 and w >= 44:
                try:
                    self.handle(key)
                except (
                    ValueError,
                    KeyError,
                    RuntimeError,
                    ImportError,
                    OSError,
                    subprocess.SubprocessError,
                ) as exc:
                    self.message = str(exc)


def dashboard():
    try:
        curses.wrapper(lambda screen: Dashboard(screen).run())
    except curses.error as exc:
        raise RuntimeError("Interactive display unavailable. Use termberth --help.") from exc
