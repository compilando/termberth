"""Short-lived KWin scripts for Plasma 6."""

import json
import tempfile
from pathlib import Path
from uuid import uuid4

from ..config import runtime_dir


class KWin:
    def __init__(self, settings):
        self.settings = settings

    def watch_logout(self, callback):
        import dbus

        self.bus = dbus.SessionBus()
        self.bus.add_signal_receiver(
            lambda name, old, new: callback() if new else None,
            signal_name="NameOwnerChanged",
            dbus_interface="org.freedesktop.DBus",
            bus_name="org.freedesktop.DBus",
            arg0="org.kde.Shutdown",
        )

    def inspect(self):
        return self._query({})

    def place(self, targets, desktop, finalize):
        return self._query(dict(targets=targets, desktop=desktop, finalize=finalize))

    def _query(self, request):
        import dbus.service
        from gi.repository import GLib

        bus = dbus.SessionBus()
        address = "org.termberth.Layout.p" + uuid4().hex
        name = dbus.service.BusName(address, bus=bus, do_not_queue=True)
        loop = GLib.MainLoop()
        replies = []
        owner = bus.get_name_owner("org.kde.KWin")

        class Receiver(dbus.service.Object):
            @dbus.service.method(
                "org.termberth.Layout", in_signature="s", out_signature="", sender_keyword="sender"
            )
            def Report(self, result, sender=None):
                if sender == owner:
                    replies.append(str(result))
                    loop.quit()

        receiver = Receiver(name, "/Layout")
        code = f"const receiver={json.dumps(address)}, request={json.dumps(request)};\n"
        code += Path(__file__).with_suffix(".js").read_text()
        scripting = dbus.Interface(bus.get_object(owner, "/Scripting"), "org.kde.kwin.Scripting")
        try:
            with tempfile.NamedTemporaryFile("w", dir=runtime_dir(), suffix=".js") as f:
                f.write(code)
                f.flush()
                number = scripting.loadScript(f.name)
                if number < 0:
                    raise RuntimeError("KWin rejected the layout script")
                try:
                    script = bus.get_object(owner, "/Scripting/Script" + str(number))
                    dbus.Interface(script, "org.kde.kwin.Script").run()
                    timer = GLib.timeout_add_seconds(
                        self.settings.capture_timeout_seconds, loop.quit
                    )
                    loop.run()
                    if not replies:
                        raise TimeoutError("KWin did not return a layout")
                    GLib.source_remove(timer)
                finally:
                    scripting.unloadScript(f.name)
        finally:
            receiver.remove_from_connection()
        result = json.loads(replies[0])
        if "error" in result:
            raise RuntimeError(result["error"])
        return result
