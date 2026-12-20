"""One GLib loop per graphical login, with an explicit logout cooldown."""

import fcntl
import logging
import os
import signal
import subprocess
import time
from pathlib import Path

from .config import runtime_dir, state_dir
from .storage import Store, write
from .workspace import Workspace


class Scheduler:
    def __init__(self, workspace, clock=time.monotonic):
        self.workspace = workspace
        self.clock = clock
        self.busy = False
        self.pause_until = 0
        self.pending = False

    def save(self, final=False):
        if self.clock() < self.pause_until:
            return True
        if self.busy:
            self.pending |= final
            return True
        self.busy = True
        if final:
            self.pause_until = self.clock() + 60
        try:
            layout = self.workspace.capture(final)
            logging.info("Saved %d windows", len(layout["windows"]))
        except Exception:
            logging.exception("Capture failed. Keeping the last successful snapshot")
        finally:
            self.busy = False
        if self.pending:
            self.pending = False
            self.save(True)
        return True

    def logout(self):
        if self.workspace.settings.save_on_logout:
            self.save(True)


def serve(settings):
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    try:
        from gi.repository import GLibUnix

        add_signal = GLibUnix.signal_add
    except ImportError:
        add_signal = GLib.unix_signal_add

    DBusGMainLoop(set_as_default=True)
    runtime = runtime_dir()
    runtime.mkdir(exist_ok=True, mode=0o700)
    lock = (runtime / "lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    login = login_id()
    store = Store(state_dir(), settings.keep_snapshots)
    workspace = Workspace(settings, store, login)
    failed = store.root / "failed.json"
    try:
        if failed.exists():
            raise RuntimeError(f"Check the previous restore before removing {failed}")
        pending = workspace.restore()
        if pending:
            logging.warning("Check the placement of %d restored windows", len(pending))
    except Exception:
        if not failed.exists():
            write(failed, {"login": login, "time": time.time()})
        raise

    scheduler = Scheduler(workspace)
    if settings.save_on_logout:
        workspace.desktop.watch_logout(scheduler.logout)
        system = dbus.SystemBus()
        system.add_signal_receiver(
            lambda active: scheduler.logout() if active else None,
            signal_name="PrepareForShutdown",
            dbus_interface="org.freedesktop.login1.Manager",
            bus_name="org.freedesktop.login1",
        )
    add_signal(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda *args: scheduler.save())
    scheduler.save()
    GLib.timeout_add_seconds(settings.save_interval_seconds, scheduler.save)
    logging.info("Automatic save interval: %d seconds", settings.save_interval_seconds)
    GLib.MainLoop().run()


def login_id():
    session_id = os.getenv("XDG_SESSION_ID")
    if not session_id:
        # The user bus can outlive a logout. Plasma's startup invocation is login-specific.
        session_id = (
            subprocess.check_output(
                [
                    "systemctl",
                    "--user",
                    "show",
                    "graphical-session.target",
                    "-p",
                    "InvocationID",
                    "--value",
                ],
                text=True,
                timeout=5,
            ).strip()
            or "boot"
        )
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + "-" + session_id
