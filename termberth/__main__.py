import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime

from . import actions
from .adapters import Factory
from .config import DEFAULTS, Settings, config_file, state_dir
from .preferences import FIELDS, Preferences, apply_settings, display, field_for, serialize
from .storage import Store


def build_parser():
    parser = argparse.ArgumentParser(
        prog="termberth",
        description="Restore terminal workspaces across Linux desktop sessions.",
        epilog="Run termberth without arguments in a terminal to open the dashboard.",
    )
    commands = parser.add_subparsers(dest="command")
    config = commands.add_parser(
        "config",
        help="Edit settings interactively or from the shell",
        description="Open the settings menu, or use one of the commands below.",
        epilog="Examples: termberth config set interval 15m   |   termberth config set hints off",
    )
    config_actions = config.add_subparsers(dest="action")
    config_actions.add_parser("show", help="Print the effective configuration as TOML")
    for action, help_text in (
        ("get", "Read one value"),
        ("set", "Change one value"),
        ("reset", "Reset one setting to its default"),
    ):
        command = config_actions.add_parser(action, help=help_text)
        command.add_argument(
            "name",
            help="Setting name or shortcut (" + ", ".join(f.alias or f.key for f in FIELDS) + ")",
        )
        if action == "set":
            command.add_argument("value", help="For example 30s, 15m, 1h, on, off, 3 or kitty")
        if action != "get":
            command.add_argument(
                "--apply",
                action="store_true",
                help="Restart the Termberth user service only if already active",
            )
    for name, description in (
        ("init", "Create a default configuration if absent"),
        ("check", "Validate settings and selected adapters"),
        ("status", "Show the most recent snapshot or restore failure"),
        ("save", "Request a snapshot from the running service"),
        ("serve", "Run the workspace service"),
    ):
        commands.add_parser(name, help=description)
    actions.options(commands)
    commands.add_parser("dashboard", help="Open the interactive control center")
    return parser


def preferences(args):
    prefs = Preferences()
    if args.action is None and sys.stdin.isatty() and sys.stdout.isatty():
        from .tui import configure

        configure(prefs)
        return
    if args.action in (None, "show"):
        print(serialize(prefs.values), end="")
        return
    key = field_for(args.name).key
    if args.action == "get":
        print(json.dumps(prefs.values[key]))
        return
    if args.action == "reset":
        prefs.values[key] = prefs.defaults[key]
    else:
        prefs.change(key, args.value)
    prefs.save()
    print(f"{key} = {display(key, prefs.values[key])}  ({prefs.path})")
    if args.apply:
        print(apply_settings())
    else:
        print("Saved for the next Termberth start.")


def main():
    os.umask(0o077)
    parser = build_parser()
    args = parser.parse_args()
    if args.command is None:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.print_help()
            return
        args = parser.parse_args(["dashboard"])
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.command == "init":
        path = config_file()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            shutil.copyfile(DEFAULTS, path)
        print(path)
        return
    try:
        if args.command == "dashboard":
            from .dashboard import dashboard

            dashboard()
            return
        if args.command == "config":
            preferences(args)
            return
        settings = Settings.load()
        Factory().create(settings)
        if args.command == "check":
            print(
                f"Desktop {settings.desktop}, terminals {', '.join(settings.terminals)}, interval {settings.save_interval_seconds}s"
            )
            return
        if args.command == "status":
            if (state_dir() / "failed.json").exists():
                parser.exit(
                    1,
                    "Restore failed. Check journalctl --user -u termberth.service -b before retrying.\n",
                )
            if not (state_dir() / "current.json").exists():
                print("No snapshot yet")
                return
            _, layout = Store(state_dir(), settings.keep_snapshots).current()
            when = datetime.fromtimestamp(layout["saved"]).astimezone().isoformat()
            print(f"Last snapshot {when}, {len(layout['windows'])} windows")
            return
        if args.command == "save":
            subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "reload",
                    "termberth.service",
                ],
                check=True,
            )
            print("Capture requested")
            return
        if args.command != "serve":
            actions.run(args, settings)
            return
        from .service import serve

        serve(settings)
    except KeyboardInterrupt:
        parser.exit(130, "Cancelled.\n")
    except (
        TypeError,
        OSError,
        ValueError,
        RuntimeError,
        ImportError,
        subprocess.SubprocessError,
        KeyError,
    ) as exc:
        parser.exit(1, f"termberth: {exc}\n")


if __name__ == "__main__":
    main()
