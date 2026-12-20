"""Commands shared by the shell and the interactive control center."""

import json
from datetime import datetime

from .config import state_dir
from .diagnostics import checks, connect
from .preview import diagram, plan_layout, summary
from .service import login_id
from .storage import Store
from .workspace import Workspace


def options(commands):
    commands.add_parser(
        "doctor", help="Check service, terminal integration, displays and latest snapshot"
    )
    setup = commands.add_parser(
        "setup", help="Register Kitty watcher and optionally enable the installed service"
    )
    setup.add_argument("--enable", action="store_true")
    setup.add_argument("--yes", action="store_true")
    listing = commands.add_parser("snapshots", help="List retained snapshots")
    listing.add_argument("--json", action="store_true")
    for action in ("pin", "unpin", "verify", "preview", "restore"):
        p = commands.add_parser(action, help=f"{action.title()} a snapshot or @workspace")
        p.add_argument("ref", nargs="?", default="current")
        if action in ("preview", "restore"):
            p.add_argument(
                "--window",
                dest="only",
                type=int,
                action="append",
                default=[],
                help="Window number, repeatable",
            )
            p.add_argument("--desktop", dest="desk", help="Saved virtual desktop ID")
            p.add_argument(
                "--map", action="append", default=[], metavar="OLD=NEW", help="Remap a monitor"
            )
            p.add_argument("--missing", choices=["map", "skip", "stop"], default="map")
        if action == "preview":
            p.add_argument("--json", action="store_true")
            p.add_argument(
                "--live", action="store_true", help="Fit windows to the connected monitors"
            )
        if action == "restore":
            p.add_argument("--yes", action="store_true")
            p.add_argument("--retry", action="store_true")
    ws = commands.add_parser("workspace", help="Manage named snapshots").add_subparsers(
        dest="action", required=True
    )
    ws.add_parser("list")
    save = ws.add_parser("save")
    save.add_argument("name")
    save.add_argument("ref", nargs="?", default="current")
    ws.add_parser("forget").add_argument("name")


def describe(row):
    when = datetime.fromtimestamp(row["saved"]).strftime("%Y-%m-%d %H:%M")
    tags = ["pin"] if row["pinned"] else []
    tags.extend("@" + name for name in row["names"])
    return f"{row['id']}  {when}   {row['windows']} windows  {' '.join(tags)}"


def confirm(args, prompt):
    if args.yes:
        return
    import sys

    if not sys.stdin.isatty() or input(prompt + " [y/N] ").strip().lower() != "y":
        raise ValueError("Cancelled. Use --yes for unattended operation.")


def run(args, settings):
    cmd = args.command
    if cmd == "doctor":
        results = checks(settings)
        for level, message in results:
            print(f"{level:4}  {message}")
        if any(level == "WARN" for level, _ in results):
            raise SystemExit(1)
        return
    if cmd == "setup":
        from .setup import setup

        confirm(
            args,
            "Register the watcher" + (" and start the user service" if args.enable else "") + "?",
        )
        setup(settings, args.enable)
        print("Setup complete. Run termberth doctor to check open terminals.")
        return
    store = Store(state_dir(), settings.keep_snapshots, create=False)
    if cmd == "snapshots":
        rows = store.catalog()
        print(
            json.dumps(rows) if args.json else "\n".join(map(describe, rows)) or "No snapshots yet"
        )
        return
    if cmd == "workspace" and args.action == "list":
        for name, ref in sorted(store.labels()["names"].items()):
            print(f"@{name}  {ref}")
        return
    if not store.root.exists():
        raise ValueError("No snapshots yet")
    if cmd == "workspace":
        store.label(getattr(args, "ref", "current"), name=args.name, forget=args.action == "forget")
        print("Workspaces updated")
        return
    if cmd in ("pin", "unpin"):
        store.label(args.ref, pin=cmd == "pin")
        print("Retention updated")
        return
    path, layout = store.load(args.ref)
    workspace = Workspace(settings, store, "preview")
    if cmd == "verify":
        workspace.validate(path, layout)
        print(f"Verified {len(layout['windows'])} windows")
        return
    if any("=" not in pair for pair in args.map):
        raise ValueError("Use --map OLD=NEW")
    selection = dict(
        only=args.only,
        desk=args.desk,
        mapping=dict(pair.split("=", 1) for pair in args.map),
        missing=args.missing,
    )
    if cmd == "preview":
        outputs = layout["outputs"]
        if args.live or args.map:
            connect(settings)
            outputs = workspace.desktop.inspect()["outputs"]
        plan = plan_layout(layout, outputs, **selection)
        workspace.validate(path, plan)
        print(json.dumps(summary(plan)) if args.json else "\n".join(diagram(plan)))
        return
    confirm(args, "Open new terminal windows from this snapshot?")
    connect(settings)
    pending = Workspace(settings, store, login_id()).restore(
        path.name, retry=args.retry, **selection
    )
    print(f"Restore completed. {len(pending)} windows need placement review.")
