"""Optional session hints. Returned text is displayed, never executed."""

import json
import re
import subprocess
from pathlib import Path
from uuid import UUID

from .storage import read


def process_name(pid):
    try:
        return (Path("/proc") / str(pid) / "comm").read_text().strip()
    except OSError:
        return ""


def open_codex_sessions():
    # Read only the metadata header of files currently open in Codex.
    sessions: dict[str, set[str]] = {}
    seen = set()
    for proc in Path("/proc").glob("[0-9]*"):
        if process_name(proc.name) != "codex":
            continue
        for fd in (proc / "fd").glob("*"):
            try:
                path = fd.readlink()
                if (
                    not path.is_relative_to(Path.home() / ".codex/sessions")
                    or not path.match("rollout-*.jsonl")
                    or path in seen
                ):
                    continue
                seen.add(path)
                with path.open() as f:
                    header = json.loads(f.readline(262144))
                if header["type"] != "session_meta":
                    continue
                meta = header["payload"]
                sessions.setdefault(meta["cwd"], set()).add(str(UUID(meta["id"])))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return sessions


def hint(info, sessions):
    for pid in info["pids"]:
        app = process_name(pid)
        if app.startswith("tmux"):
            try:
                lines = subprocess.check_output(
                    ["tmux", "list-clients", "-F", "#{client_pid} #{session_name}"],
                    text=True,
                    timeout=1,
                    stderr=subprocess.DEVNULL,
                )
                for line in lines.splitlines():
                    p, _, name = line.partition(" ")
                    if p == str(pid) and re.fullmatch("[A-Za-z0-9_-]+", name):
                        return "tmux attach-session -t =" + name
            except (OSError, subprocess.SubprocessError):
                pass
            return "tmux attach-session"
        if app == "zellij":
            try:
                args = Path(f"/proc/{pid}/cmdline").read_bytes().decode().strip("\0").split("\0")
                if (
                    len(args) >= 3
                    and args[1] in ("attach", "a", "-s", "--session")
                    and re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_-]*", args[2])
                ):
                    return "zellij attach " + args[2]
            except (OSError, UnicodeError):
                pass
            return "zellij attach"
        if app == "claude":
            try:
                record = read(Path.home() / f".claude/sessions/{pid}.json")
                if record["pid"] == pid and record["cwd"] == info["cwd"]:
                    return "claude --resume " + str(UUID(record["sessionId"]))
            except (OSError, ValueError, KeyError, TypeError):
                pass
            return "claude --resume"
        if app == "codex":
            ids = sessions.get(info["cwd"], set())
            return "codex resume" + (" " + next(iter(ids)) if len(ids) == 1 else "")
    return ""
