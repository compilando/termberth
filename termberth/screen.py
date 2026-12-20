"""Small curses drawing helpers shared by the browser and the settings editor."""

import curses
import os
import unicodedata
from contextlib import suppress

PAGES = ("Home", "Snapshots", "Workspaces", "Settings", "Diagnostics")
NAMES = {"kwin": "KWin", "kitty": "Kitty", "wezterm": "WezTerm", "hyprland": "Hyprland"}


def title(name):
    return NAMES.get(name, name.capitalize())


def cells(text):
    return sum(
        0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
        for c in text
    )


def clip(text, width):
    text = "".join(c if c.isprintable() else " " for c in str(text))
    if width <= 0:
        return ""
    if cells(text) <= width:
        return text
    used = 0
    for i, c in enumerate(text):
        used += cells(c)
        if used >= width:
            return text[:i] + "…"
    return text


class Theme:
    """Use terminal colors for accents and leave the user's background untouched."""

    accent = good = warn = secondary = key = curses.A_BOLD
    dim = line = curses.A_DIM
    selected = curses.A_REVERSE
    tiles = (curses.A_BOLD,) * 4
    filled = False

    def __init__(self):
        if os.environ.get("NO_COLOR") or not curses.has_colors():
            return
        with suppress(curses.error):
            curses.use_default_colors()
            rich = curses.COLORS >= 256

            def color(index, bright, basic, background=-1):
                curses.init_pair(index, bright if rich else basic, background)
                return curses.color_pair(index)

            self.accent = color(1, 81, curses.COLOR_CYAN) | curses.A_BOLD
            self.good = color(2, 114, curses.COLOR_GREEN)
            self.warn = color(3, 215, curses.COLOR_YELLOW)
            self.secondary = color(4, 147, curses.COLOR_MAGENTA)
            self.key = self.accent
            if rich:
                self.line = color(5, 60, 7)
                self.dim = color(6, 146, 7)
                self.selected = color(7, 159, 0, 24) | curses.A_BOLD
                self.filled = True
                self.tiles = tuple(
                    color(i + 8, 17, 0, bg) | curses.A_BOLD
                    for i, bg in enumerate((116, 147, 151, 181))
                )


def interval(index, count, room):
    start = max(0, min(index - room // 2, count - room))
    return range(start, min(start + room, count))


class View:
    def __init__(self, screen, theme):
        self.screen, self.t = screen, theme
        self.h, columns = screen.getmaxyx()
        self.w = min(columns - (4 if columns >= 68 else 2), 104)
        self.left = (columns - self.w) // 2
        self.small = self.h < 12 or columns < 44
        self.top = 5 if self.h >= 20 else 3
        self.bottom = self.h - (3 if self.h >= 18 else 2)
        screen.erase()
        if self.small:
            self.put(0, 0, "Resize to 44 x 12 or press q.")

    def put(self, y, x, text, style=0, width=None):
        if 0 <= y < self.h and 0 <= x < self.w:
            limit = self.w - x if width is None else min(width, self.w - x)
            value = clip(text, limit)
            if value:
                with suppress(curses.error):
                    self.screen.addstr(y, self.left + x, value, style)

    def right(self, y, text, style=0, pad=0):
        self.put(y, self.w - pad - cells(text), text, style)

    def header(self, state, page=None, context=""):
        self.put(0, 0, "◈", self.t.accent)
        self.put(0, 3, "Termberth", curses.A_BOLD)
        status = "● " + state.capitalize()
        self.right(0, status, self.t.good if state == "active" else self.t.warn)
        if 19 + cells(context) + cells(status) <= self.w:
            self.right(0, context, self.t.dim, cells(status) + 4)
        y = 1 if self.top == 3 else 2
        self.put(y + 1, 0, "─" * self.w, self.t.line)
        if isinstance(page, str):
            self.put(y, 0, page, self.t.accent)
            return
        labels = PAGES if self.w >= 63 else ("Home", "Saved", "Spaces", "Edit", "Checks")
        total = sum(len(name) + 2 for name in labels)
        spare = self.w - total
        x = 0
        for i, name in enumerate(labels):
            label = f"{i + 1} {name}"
            self.put(y, x, label, self.t.accent if i == page else self.t.dim)
            if i == page:
                self.put(y + 1, x, "━" * len(label), self.t.accent)
            x += len(label) + spare // 4 + int(i < spare % 4)

    def heading(self, y, text, detail=""):
        self.put(y, 0, text, curses.A_BOLD)
        if detail:
            self.right(y, detail, self.t.dim)

    def footer(self, actions, message="", back=False, move=True, editor=False):
        if self.h >= 18:
            self.put(self.bottom, 0, "─" * self.w, self.t.line)
        if message:
            self.put(self.h - 2, 0, message, self.t.warn)
        else:
            self.shortcuts(self.h - 2, actions)
        nav = (
            [("↑↓", "Move"), ("q", "Back")]
            if back
            else [("Tab", "Switch"), ("↑↓", "Move"), ("q", "Quit")]
        )
        if editor:
            nav = [("↑↓", "Move"), ("←→", "Adjust"), ("q", "Quit")]
        self.shortcuts(self.h - 1, [pair for pair in nav if move or pair[0] != "↑↓"])

    def shortcuts(self, y, actions):
        gap = 4 if self.w >= 76 else 2
        x = 0
        for key, label in actions:
            size = cells(key) + 1 + cells(label)
            if x + size > self.w:
                break
            self.put(y, x, key, self.t.key)
            self.put(y, x + cells(key) + 1, label)
            x += size + gap

    def box(self, y, height, label, detail=""):
        self.put(y, 0, "╭" + "─" * (self.w - 2) + "╮", self.t.line)
        self.put(y, 2, " " + label + " ", self.t.accent)
        self.right(y, " " + detail + " ", self.t.dim, 2)
        for row in range(y + 1, y + height - 1):
            self.put(row, 0, "│", self.t.line)
            self.right(row, "│", self.t.line)
        self.put(y + height - 1, 0, "╰" + "─" * (self.w - 2) + "╯", self.t.line)
