"""Keyboard settings editor. Curses is loaded only for interactive use."""

import curses
import os
import textwrap
from contextlib import suppress

from .config import LIMITS
from .preferences import FIELDS, Preferences, apply_settings, display, service_state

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

    def draw(self, screen, accent, selected):
        screen.erase()
        height, width = screen.getmaxyx()
        width = min(width, 88)
        left = (screen.getmaxyx()[1] - width) // 2

        def put(row, col, text, style=0):
            if 0 <= row < height and col < width - 1:
                screen.addnstr(row, left + col, text, width - col - 1, style)

        if height < 12 or width < 44:
            put(0, 0, "Resize to 44 x 12 or larger.")
            put(1, 0, "Press q to quit.")
            if self.confirm:
                put(2, 0, "Discard edits? [y/N]")
            return
        put(0, 2, "Termberth", accent | curses.A_BOLD)
        if width >= 50:
            put(0, 14, "Settings", curses.A_BOLD)
        state = "Service " + self.service
        put(0, width - len(state) - 2, state, curses.A_DIM)
        put(
            1,
            2,
            "Unsaved changes" if self.prefs.dirty else "No pending edits",
            accent if self.prefs.dirty else curses.A_DIM,
        )
        lines: list[tuple[int | None, str]] = []
        for i, item in enumerate(FIELDS):
            if i in GROUPS:
                lines.append((None, GROUPS[i]))
            lines.append((i, item.label))
        cursor = next(i for i, row in enumerate(lines) if row[0] == self.index)
        room = height - 9
        start = max(0, min(cursor - room // 2, len(lines) - room))
        for y, (idx, label) in enumerate(lines[start : start + room], 3):
            if idx is None:
                put(y, 2, label, accent | curses.A_BOLD)
                continue
            name = FIELDS[idx].key
            changed = self.prefs.values[name] != self.prefs.saved[name]
            value = display(name, self.prefs.values[name])
            if len(value) > 13:
                value = value[:10] + "..."
            style = selected if idx == self.index else 0
            mark = ">" if idx == self.index else " "
            suffix = " *" if changed else "  "
            put(y, 2, f"{mark} {label:<{width - 23}}{value:>13}{suffix} ", style)
        field = FIELDS[self.index]
        name = field.key
        help_text = field.help
        if name in LIMITS:
            lo, hi = LIMITS[name]
            help_text += f" Range {display(name, lo)} to {display(name, hi)}."
        elif name in ("terminals", "desktop"):
            names = (
                self.prefs.factory.terminals if name == "terminals" else self.prefs.factory.desktops
            )
            help_text = "Available: " + ", ".join(names) + ". " + help_text
        for offset, line in enumerate(textwrap.wrap(help_text, width - 5)[:2]):
            put(height - 6 + offset, 2, line)
        if self.confirm:
            put(height - 3, 2, "Discard unsaved changes?  y / N", accent | curses.A_BOLD)
        elif self.edit is not None:
            put(height - 4, 2, f"{field.label} > {self.edit}_", accent | curses.A_BOLD)
            put(height - 2, 2, "Enter confirm   Esc cancel", curses.A_DIM)
        else:
            keys = "Up/Down move   Enter edit   r default"
            if width >= 62:
                keys = "Up/Down move   Left/Right adjust   Enter edit   r default"
            put(height - 2, 2, keys, curses.A_DIM)
            actions = "s save   q quit"
            if self.service == "active":
                actions = "s save  a save + restart service  q quit"
            put(height - 1, 2, actions, accent)
        if self.message:
            put(height - 3, 2, self.message, accent | curses.A_BOLD)

    def run(self, screen):
        with suppress(curses.error):
            curses.curs_set(0)
        curses.set_escdelay(40)
        accent, selected = curses.A_BOLD, curses.A_REVERSE
        if curses.has_colors() and "NO_COLOR" not in os.environ:
            try:
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
                accent, selected = curses.color_pair(1), curses.color_pair(2) | curses.A_BOLD
            except curses.error:
                pass
        while True:
            self.draw(screen, accent, selected)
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
