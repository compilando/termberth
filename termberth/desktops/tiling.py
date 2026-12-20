"""Optional Wayland adapters. Preserve compositor tiling and place floating windows."""

import json
import re
import subprocess


def rect(item):
    return [item[k] for k in ("x", "y", "width", "height")]


def safe_name(value):
    if not re.fullmatch(r"[a-zA-Z0-9._ -]+", value):
        raise ValueError("Unsupported workspace name")
    return value


class Tiling:
    def inspect(self):
        raise NotImplementedError

    def move(self, window, goal, finalize):
        raise NotImplementedError

    def __init__(self, settings):
        self.settings = settings

    def command(self, *args):
        return subprocess.check_output(
            args, text=True, timeout=self.settings.capture_timeout_seconds
        )

    def watch_logout(self, callback):
        # logind events are already handled by the shared service.
        pass

    def place(self, targets, desktop, finalize):
        layout = self.inspect()
        for w in layout["windows"]:
            goal = targets.get(w["pid"])
            if goal is not None:
                self.move(w, goal, finalize)
        return layout


class Sway(Tiling):
    def inspect(self):
        tree = json.loads(self.command("swaymsg", "-r", "-t", "get_tree"))
        outputs = []
        windows = []
        active = ""

        def visit(node, output="", desk="", floating=False):
            nonlocal active
            if node["type"] == "output":
                output = node["name"]
                if output.startswith("__"):
                    return
                outputs.append([output, rect(node["rect"])])
            if node["type"] == "workspace":
                desk = node["name"]
            if node.get("focused"):
                active = desk
            if node.get("pid") and desk:
                windows.append(
                    dict(
                        pid=node["pid"],
                        app=node.get("app_id")
                        or (node.get("window_properties") or {}).get("class", ""),
                        uid=str(node["id"]),
                        title=node.get("name") or "",
                        rect=rect(node["rect"]),
                        output=output,
                        desktops=[desk],
                        floating=floating,
                        active=node.get("focused", False),
                        fullscreen=bool(node.get("fullscreen_mode")),
                        maximized=0,
                        minimized=False,
                        above=False,
                        below=False,
                    )
                )
            for child in node.get("nodes", []):
                visit(child, output, desk, floating)
            for child in node.get("floating_nodes", []):
                visit(child, output, desk, True)

        visit(tree)
        return dict(windows=windows, outputs=outputs, desktop=active)

    def move(self, w, goal, finalize):
        prefix = f"[con_id={int(w['uid'])}] "
        commands = []
        if finalize:
            if goal["desktops"]:
                commands.append(
                    'move container to workspace "' + safe_name(goal["desktops"][0]) + '"'
                )
            if goal["active"]:
                commands.append("focus")
        elif goal.get("floating"):
            x, y, width, height = map(int, goal["rect"])
            commands = [
                "floating enable",
                f"resize set width {width} px height {height} px",
                f"move absolute position {x} px {y} px",
            ]
        for cmd in commands:
            reply = json.loads(self.command("swaymsg", "-r", prefix + cmd))
            if not all(r["success"] for r in reply):
                raise RuntimeError("Sway could not place a terminal")


class Hyprland(Tiling):
    def inspect(self):
        monitors = json.loads(self.command("hyprctl", "-j", "monitors"))
        clients = json.loads(self.command("hyprctl", "-j", "clients"))
        outputs = []
        for m in monitors:
            width, height = m["width"], m["height"]
            if m.get("transform", 0) % 2:
                width, height = height, width
            outputs.append(
                [m["name"], [m["x"], m["y"], round(width / m["scale"]), round(height / m["scale"])]]
            )
        names = {m["id"]: m["name"] for m in monitors}
        active = next((m["activeWorkspace"]["name"] for m in monitors if m["focused"]), "")
        windows = [
            dict(
                pid=c["pid"],
                app=c["class"],
                uid=c["address"],
                title=c["title"],
                rect=c["at"] + c["size"],
                output=names.get(c["monitor"], ""),
                desktops=[c["workspace"]["name"]],
                active=c.get("focusHistoryID") == 0,
                floating=c["floating"],
                fullscreen=bool(c.get("fullscreen")),
                maximized=0,
                minimized=False,
                above=False,
                below=False,
            )
            for c in clients
            if c.get("mapped") and c["pid"] > 0
        ]
        return dict(outputs=outputs, windows=windows, desktop=active)

    def move(self, w, goal, finalize):
        address = "address:" + hex(int(w["uid"], 16))

        def dispatch(action, arg):
            if self.command("hyprctl", "dispatch", action, arg).strip() != "ok":
                raise RuntimeError("Hyprland could not place a terminal")

        if finalize:
            if goal["desktops"]:
                desk = safe_name(goal["desktops"][0])
                dispatch(
                    "movetoworkspacesilent",
                    (desk if desk.isdecimal() else "name:" + desk) + "," + address,
                )
            if goal["active"]:
                dispatch("focuswindow", address)
        elif goal.get("floating"):
            x, y, width, height = map(int, goal["rect"])
            dispatch("setfloating", address)
            dispatch("resizewindowpixel", f"exact {width} {height},{address}")
            dispatch("movewindowpixel", f"exact {x} {y},{address}")
