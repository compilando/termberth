"""Standalone watcher loaded inside Kitty. Do not import the host package here."""

import json
import os
import re
import time
from pathlib import Path


def capture(boss, destination):
    from kitty import logout_session as ls
    from kitty.constants import unserialize_launch_flag as flag
    from kitty.fast_data_types import get_options
    from kitty.session import default_save_as_session_opts, parse_session, session_launch_line
    from kitty.utils import shlex_split

    policy = json.loads((destination.parent / "policy.json").read_text())
    private = policy["layout_only"]
    excluded = [Path(folder).expanduser().resolve() for folder in policy["exclude_dirs"]]
    opts = default_save_as_session_opts()
    opts.os_window_geometry = True
    overrides = []
    for arg in ls.process_state.argv:
        if re.fullmatch(
            r"background=#[A-Fa-f0-9]{6}|(?:font_size|background_opacity)=[0-9.]+", arg
        ):
            overrides.extend(["-o", arg])
    state = ls.ProcessState(tuple(overrides), str(Path.home()), {}, time.time())
    records = []
    for tm in boss.all_tab_managers:
        windows = {w.id: w for tab in tm for w in tab}
        folders = [
            Path(w.child.current_cwd or w.cwd_for_serialization or str(Path.home())).resolve()
            for w in windows.values()
        ]
        if any(cwd.is_relative_to(folder) for cwd in folders for folder in excluded):
            records.append(dict(id=tm.os_window_id, title="", excluded=True))
            continue
        lines, contents, panes = [], {}, {}
        # One payload per OS window, even for single-instance mode.
        for line in tm.serialize_state_as_session("", None, opts, is_first=True):
            if private and line.startswith("new_tab "):
                line = "new_tab"
            if private and line.startswith(
                ("os_window_title ", "os_window_name ", "os_window_class ")
            ):
                continue
            if line.startswith("cd "):
                continue
            if line.startswith("launch "):
                args = list(shlex_split(line, True))
                wid = json.loads(args[1].removeprefix(flag))["id"]
                w = windows[wid]
                cwd = w.child.current_cwd or w.cwd_for_serialization
                if not cwd or not os.path.isdir(cwd):
                    cwd = str(Path.home())
                # Rebuild from scratch. Never restore foreground commands or environment variables.
                args = ["launch", flag + json.dumps({"id": wid}), "--cwd=" + cwd] + [
                    a
                    for a in args[2:]
                    if a.startswith(("--spacing=", "--location=", "--bias="))
                    or (not private and a.startswith("--title="))
                ]
                line = session_launch_line(args)
                content = b"" if private else ls.scrollback_for_restore(w.screen)
                if not private and w.screen.is_using_alternate_linebuf():
                    content += b"\r\n" + w.as_text().rstrip().replace("\n", "\r\n").encode()
                contents[wid] = content
                panes[wid] = {"cwd": cwd, "pids": [p["pid"] for p in w.child.foreground_processes]}
            lines.append(line)
        if not contents:
            continue
        session = "\n".join(lines)
        sessions = list(parse_session(session, get_options()))
        if len(sessions) != 1:
            raise ValueError("Unexpected window count")
        for tab in sessions[0].tabs:
            for spec in tab.windows:
                if (
                    spec.run_command_at_shell_startup
                    or spec.launch_spec.args
                    or spec.is_background_process
                ):
                    raise ValueError("Refusing to replay a command")
                if spec.launch_spec.opts.cwd != panes[spec.serialized_id]["cwd"]:
                    raise ValueError("Ambiguous directory")
        path = ls.save_snapshot(str(destination), tm.os_window_id, session, contents, state, None)
        if not ls.load_snapshot(path, get_options(), None):
            raise ValueError("Invalid snapshot")
        records.append(
            dict(
                id=tm.os_window_id,
                title="" if private else tm.active_tab.effective_title,
                tabs=len(sessions[0].tabs),
                panes=panes,
                options=overrides,
            )
        )
    return records


def on_load(boss, data):
    if boss is None or hasattr(boss, "_termberth_timer"):
        return
    from kitty.fast_data_types import add_timer

    root = Path(os.environ["XDG_RUNTIME_DIR"]) / "termberth"
    root.mkdir(exist_ok=True, mode=0o700)
    request = root / "request"
    pid = str(os.getpid())
    (root / f"ready-{pid}").write_text(
        Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    )
    last = 0

    def poll(timer):
        nonlocal last
        try:
            stamp = request.stat().st_mtime_ns
            if last == stamp:
                return
            last = stamp
            name = request.read_text().strip()
            if not re.fullmatch("capture-[a-z0-9_]+", name):
                return
            destination = root / name / pid
            if not destination.is_dir():
                return
            try:
                result = {"windows": capture(boss, destination)}
            except Exception as exc:
                result = {"error": type(exc).__name__}
            tmp = destination / "reply.tmp"
            tmp.write_text(json.dumps(result))
            tmp.replace(destination / "reply.json")
        except OSError:
            pass

    boss._termberth_timer = add_timer(poll, 0.4, True)
