# Extending Termberth

Start with `make test`. The unit suite uses temporary directories and fake adapters. It runs without a desktop, Kitty or D-Bus. Run `/usr/bin/python3 -m tests.smoke_plasma` only from a Plasma session with Kitty available. It opens two disposable test windows with synthetic output and checks the directory, text and final coordinates.

## Adapter contracts

The [factory](termberth/adapters.py) maps explicit names to constructors accepting immutable settings. Configuration selects registered names. Imports of desktop dependencies stay inside the adapter methods. Tests can pass a factory to `Workspace`.

- A terminal implements `matches`, `capture`, `validate` and `launch`. Capture receives all its windows together. Store one payload per desktop window ID under the staging directory and return JSON metadata keyed by ID, using an explicit `None` value for policy exclusions. An incomplete result aborts publication. Validate every payload before publication and before claiming a login. Validation must leave files and running processes untouched. Launch returns the PID of a fresh window so the desktop can match it. Keep commands and environment variables out of launch data. Copy any payload that the terminal consumes on restore.
- A desktop implements `inspect`, `place` and `watch_logout`. The layout includes outputs, the active desktop ID and a list of windows. Each window carries its ID, PID, application class, rectangle, output, desktops and flags. Transient titles are removed before publication. Apply visible geometry first and desktop membership when `finalize` is true. Keep desktop-specific D-Bus calls in the adapter.
- Register the constructor, document required software and add fake tests covering coexistence with another adapter. For other desktops also supply a suitable session startup unit. The included service targets Plasma.

## Snapshot lifecycle

The daemon serializes saves and suppresses repeat shutdown signals for one minute. A snapshot is staged privately, then published by replacing `current.json` atomically. Cleanup runs only after publication. A login marker prevents duplicate launches on restart. The versioned layout is separate from application-specific payloads.

Never commit snapshots, live terminal output or real conversation IDs. Use fixtures with synthetic data.

## Quality checks

Run these commands in a development environment with Ruff, mypy and coverage.py. The installed service uses the system Python for the desktop bindings.

```sh
ruff check termberth tests
ruff format --check termberth tests
mypy termberth
coverage run --branch --source=termberth -m unittest discover -s tests
coverage report
```

Include the desktop, terminal versions, observed behavior and rollback steps in changes touching restoration. Add at least one failure-case test per new adapter. Keep documentation and user-facing messages in English. See the [review](docs/REVIEW.md) for known gaps. Contributions are licensed under [GPL-3.0-only](LICENSE).

## Login exercise

Run the following separately from the unit suite on a machine with the named applications and system Python bindings.

- `/usr/bin/python3 -m tests.smoke_konsole` creates a private bus and temporary home. It opens two offscreen tabs and verifies their directories and active session.
- `/usr/bin/python3 -m tests.smoke_login` starts two virtual KWin instances in sequence. It uses real Kitty, the service loop and temporary state. It substitutes a local child launcher for user systemd, disables logout monitoring and restarts the daemon in both sessions. It checks text, geometry, directory, command omission and window count.
- `/usr/bin/python3 -m tests.smoke_plasma` uses live Plasma and user systemd. Run it outside a scheduled save. It also checks layout-only capture and folder exclusions.

For the release gate use a disposable Plasma account. Install the user unit and start two Kitty windows on different desktops. Put a synthetic marker in each folder, request a save and verify the snapshot. Restart the service and confirm the same two windows remain. Cancel a logout, wait over a minute and check for a later successful save. Log out and back in, then repeat after a cold boot. Check positions, tab count, current folders, marker text, fresh shells and a single restore per login. Save only redacted counts and versions in the report. Disable the service and remove the watcher afterward.
