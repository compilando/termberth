"""Keyboard settings editor. Curses is loaded only for interactive use."""

import curses
import textwrap
from contextlib import suppress

from .config import LIMITS
from .preferences import FIELDS, Preferences, apply_settings, display, service_state
from .screen import Theme, View, clip, interval

GROUPS = {0: "SNAPSHOTS", 3: "RESTORE", 5: "TIMING", 8: "PRIVACY", 10: "ADAPTERS"}
ENTER = (10, 13, curses.KEY_ENTER)
BACKSPACE = (8, 127, curses.KEY_BACKSPACE)


class Editor:
    def __init__(self, prefs: Preferences):
        self.prefs = prefs
        self.index = 0
        self.edit: str | None = None
        self.confirm = False
        self.message = ""
        self.service = service_state()

    def handle(self, key: int) -> bool:
        """Return False to leave the editor."""
        field = FIELDS[self.index]
        name = field.key
        value = self.prefs.values[name]
        self.message = ""
        if key == curses.KEY_RESIZE:
            return True
        if self.confirm:
            self.confirm = False
            return key not in (ord("y"), ord("Y"))
        if self.edit is not None:
            if key == 27:
                self.edit = None
            elif key in ENTER:
                if self.edit.strip():
                    self.prefs.change(name, self.edit)
                self.edit = None
            elif key in BACKSPACE:
                self.edit = self.edit[:-1]
            elif 32 <= key <= 126 and len(self.edit) < 80:
                self.edit += chr(key)
            return True
        if key in (ord("q"), 27):
            if not self.prefs.dirty:
                return False
            self.confirm = True
        elif key in (curses.KEY_UP, ord("k"), curses.KEY_BTAB):
            self.index = (self.index - 1) % len(FIELDS)
        elif key in (curses.KEY_DOWN, ord("j"), 9):
            self.index = (self.index + 1) % len(FIELDS)
        elif key in (*ENTER, ord(" "), curses.KEY_LEFT, curses.KEY_RIGHT):
            if isinstance(value, bool):
                self.prefs.change(name, str(not value))
            elif name in LIMITS and key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                low, high = LIMITS[name]
                step = 60 if name == "save_interval_seconds" and value >= 60 else 1
                delta = step if key == curses.KEY_RIGHT else -step
                self.prefs.change(name, str(max(low, min(high, value + delta))))
            else:
                self.edit = ""
        elif key == ord("r"):
            self.prefs.values[name] = self.prefs.defaults[name]
        elif key in (ord("s"), ord("a")):
            self.prefs.save()
            if key == ord("a") and self.service == "active":
                self.message = apply_settings()
                self.service = service_state()
            else:
                self.message = (
                    "Saved. Press a to apply."
                    if self.service == "active"
                    else "Saved. Takes effect on the next Termberth start."
                )
        return True

    def draw(self, v, standalone=False):
        field = FIELDS[self.index]
        key = field.key
        lines: list[tuple[int | None, str]] = []
        for i, item in enumerate(FIELDS):
            if i in GROUPS:
                lines.append((None, GROUPS[i]))
            lines.append((i, item.label))
        cursor = next(i for i, row in enumerate(lines) if row[0] == self.index)
        room = v.bottom - v.top - (3 if v.h >= 18 else 1)
        for y, i in enumerate(interval(cursor, len(lines), room), v.top):
            idx, label = lines[i]
            if idx is None:
                v.put(y, 0, label, v.t.secondary | curses.A_BOLD)
                continue
            name = FIELDS[idx].key
            changed = self.prefs.values[name] != self.prefs.saved[name]
            value = display(name, self.prefs.values[name])
            active = idx == self.index
            style = v.t.selected if active else 0
            mark = "▸ " if active else "  "
            if active:
                v.put(y, 0, " " * v.w, style)
            v.put(y, 0, mark + label + (" *" if changed else ""), style)
            value = clip(value, v.w - 25)
            v.right(y, value, style or (v.t.good if value == "On" else v.t.dim), 1)
        help_text = field.help
        if key in LIMITS:
            lo, hi = LIMITS[key]
            help_text += f" Range {display(key, lo)} to {display(key, hi)}."
        elif key in ("desktop", "terminals"):
            names = (
                self.prefs.factory.terminals if key == "terminals" else self.prefs.factory.desktops
            )
            help_text = "Available options include " + ", ".join(names) + "."
        if v.h >= 18:
            for i, line in enumerate(textwrap.wrap(help_text, v.w)[:2]):
                v.put(v.bottom - 2 + i, 0, line, v.t.dim)
        else:
            v.put(v.bottom - 1, 0, help_text, v.t.dim)
        if self.edit is not None:
            v.put(
                v.h - 2,
                0,
                self.message or (field.label + "  ▸ " + self.edit + "_")[-v.w :],
                v.t.warn if self.message else v.t.accent,
            )
            v.shortcuts(v.h - 1, [("Enter", "Confirm"), ("Esc", "Cancel")])
        elif self.confirm:
            v.put(v.h - 2, 0, "Discard unsaved changes?  y / N", v.t.warn)
        else:
            actions = [("Enter", "Edit"), ("s", "Save")]
            if self.service == "active":
                actions.append(("a", "Apply"))
            actions.append(("r", "Reset"))
            v.footer(actions, self.message, editor=standalone)
            if self.prefs.dirty and v.h >= 18:
                v.put(v.bottom, 2, " Unsaved changes ", v.t.warn)

    def run(self, screen):
        with suppress(curses.error):
            curses.curs_set(0)
        curses.set_escdelay(40)
        theme = Theme()
        while True:
            v = View(screen, theme)
            if not v.small:
                v.header(self.service, "Settings")
                self.draw(v, standalone=True)
            key = screen.getch()
            height, width = screen.getmaxyx()
            if height < 12 or width < 44:
                if key == ord("q"):
                    self.edit = None
                elif not self.confirm:
                    continue
            try:
                if not self.handle(key):
                    return
            except (ValueError, OSError, RuntimeError) as exc:
                self.message = str(exc)


def configure(prefs: Preferences):
    try:
        curses.wrapper(Editor(prefs).run)
    except curses.error as exc:
        raise RuntimeError(
            "Interactive display unavailable. Use termberth config show or config set."
        ) from exc
