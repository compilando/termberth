"""Adapter contracts and explicit factories. Configuration never imports arbitrary modules."""

from collections.abc import Callable
from pathlib import Path
from typing import NotRequired, Protocol, TypedDict

from .config import Settings


class Window(TypedDict):
    """IDs belong to the desktop session. A terminal may own several windows."""

    uid: str
    pid: int
    app: str
    title: NotRequired[str]
    output: str
    rect: list[float]
    desktops: list[str]
    minimized: bool
    fullscreen: bool
    maximized: int
    above: bool
    below: bool
    active: bool
    adapter: NotRequired[str]
    metadata: NotRequired[dict]


class Layout(TypedDict):
    outputs: list
    desktop: str
    windows: list[Window]
    version: NotRequired[int]
    login: NotRequired[str]
    saved: NotRequired[float]


class Terminal(Protocol):
    def matches(self, window: Window) -> bool: ...
    def capture(self, windows: list[Window], destination: Path, previous: dict) -> dict:
        """Return metadata keyed by desktop window ID, with one payload per ID."""
        ...

    def validate(self, payload: Path, metadata: dict) -> None:
        """Check saved files without launching a process or changing the payload."""
        ...

    def launch(self, payload: Path, metadata: dict) -> int:
        """Start a fresh shell workspace and return its new process ID."""
        ...


class Desktop(Protocol):
    def inspect(self) -> Layout: ...
    def place(self, targets: dict[int, Window], desktop: str, finalize: bool) -> Layout: ...
    def watch_logout(self, callback: Callable[[], None]) -> None: ...


class Factory:
    def __init__(self, terminals=None, desktops=None):
        self.terminals = (
            terminals
            if terminals is not None
            else {"kitty": kitty, "konsole": konsole, "wezterm": wezterm}
        )
        self.desktops = (
            desktops if desktops is not None else {"kwin": kwin, "sway": sway, "hyprland": hyprland}
        )

    def create(self, settings: Settings) -> tuple[Desktop, dict[str, Terminal]]:
        if settings.desktop not in self.desktops:
            raise ValueError(
                f"Unknown desktop {settings.desktop!r}. Available: {list(self.desktops)}"
            )
        for name in settings.terminals:
            if name not in self.terminals:
                raise ValueError(f"Unknown terminal {name!r}. Available: {list(self.terminals)}")
        return (
            self.desktops[settings.desktop](settings),
            {name: self.terminals[name](settings) for name in settings.terminals},
        )


def kitty(settings):
    from .terminals.kitty import Kitty

    return Kitty(settings)


def kwin(settings):
    from .desktops.kwin import KWin

    return KWin(settings)


def konsole(settings):
    from .terminals.folders import Konsole

    return Konsole(settings)


def wezterm(settings):
    from .terminals.folders import WezTerm

    return WezTerm(settings)


def sway(settings):
    from .desktops.tiling import Sway

    return Sway(settings)


def hyprland(settings):
    from .desktops.tiling import Hyprland

    return Hyprland(settings)
