# Termberth

Restore a terminal workspace after a Linux desktop login. Keep your project tabs, scrollback and window positions across monitors and virtual desktops. Resume Claude Code or Codex conversations manually when you're ready.

**0.2 preview** · The main target is KDE Plasma 6 on Wayland with Kitty. A virtual login test covers capture and recovery. A full logout and cold boot with the packaged service still need verification.

[Roadmap](ROADMAP.md) · [Systems comparison](docs/SYSTEMS.md) · [Code review](docs/REVIEW.md) · [Contributing](CONTRIBUTING.md) · [GPL-3.0-only](LICENSE)

> **Before enabling automatic saves** — Terminal output is stored locally in plaintext. Keep snapshots private and use only snapshots you created and trust.

## Configure in a terminal

Run **`termberth`** to open the dashboard. Use the number keys or Tab to change pages, arrows to move and `q` to close the current view. The layout fits terminals down to 44 columns and 12 rows. A larger window shows the monitor map, additional controls and more detail. Set `NO_COLOR=1` for a monochrome view.

| Page | Actions |
| --- | --- |
| 1 Home | Check the latest layout, save time and service state. Press Enter to preview, `s` to save or `f` to refresh. Home also refreshes automatically. |
| 2 Snapshots | Press Enter for a numbered display map, `p` to pin or unpin and `n` to assign a name. |
| 3 Workspaces | Open a named preview or press `d` to forget the name. |
| 4 Settings | Edit a setting with Enter, adjust durations with Left/Right and toggle switches with Space. |
| 5 Diagnostics | Inspect installation, displays and the latest snapshot. Press `f` to repeat checks. |

The map groups windows that share a position at this scale. For example, `1·5` means windows 1 and 5 occupy the same area. Desk numbers identify distinct virtual desktops in order of appearance in the snapshot. They can differ from the desktop numbers in the compositor.

In a preview, move with Up/Down, toggle windows with Space and select all with `a`. Use `w` to enter window numbers separated by spaces or `l` to switch between saved and connected displays. Press `r` then type `y` and Enter to open the selection. Manual restores add windows to your desktop. Existing terminals stay open.

Run **`termberth config`** to go straight to settings. The top right shows the state of the Termberth user service. Move with the arrow keys, press Enter to edit a value and use Space to toggle a switch. Each row explains its purpose and limits. Press Esc to cancel an edit.

| Key | Action |
| --- | --- |
| `r` | Reset the selected field to its default |
| `s` | Save for the next service start |
| `a` | Save and restart an already active Termberth user service |
| `q` | Quit, with confirmation if edits are pending |

For scripts, use the same settings through the CLI.

```sh
termberth config show
termberth config set interval 15m
termberth config set keep 4
termberth config set hints off --apply
termberth config get interval
termberth config reset hints
```

Durations accept whole seconds or the suffixes `s`, `m` and `h`. The CLI returns durations in seconds. Use a TOML key or a shortcut listed by `termberth config set --help`. With redirected I/O, `termberth config` prints TOML. Saving validates the settings and retains the previous file as `config.toml.bak`. Simple inline comments are preserved. Complex TOML may be reformatted. If the file changed during editing, reopen it to avoid losing the newer edits.

## What happens at login

Termberth opens a fresh shell in each saved working directory. Kitty restores the tab layouts and retained terminal text. KWin positions the windows while they are visible, then moves them to their saved virtual desktops. When a supported conversation is detected, the terminal shows the command to resume it. A folder with ambiguous Codex sessions gets the session picker.

Running processes, SSH connections, shell variables and unsaved editor buffers are outside the snapshot. A sudden shutdown can lose changes since the last successful save. Closing every window and waiting for the next periodic save records an empty workspace. The most recent nonempty snapshot remains available for manual recovery.

## Platforms

| Adapter | Capabilities | Evidence and limits |
| --- | --- | --- |
| `kwin` + `kitty` | Folders, tabs, pane layout, retained text, manual hints, geometry, monitor and virtual desktop | Live on Plasma 6.8.4 Wayland and Kitty 0.51.1. Uses internal Kitty APIs. Window rules and display changes can affect placement. |
| `konsole` | Local directories, simple tabs and active session | Two tabs tested offscreen with Konsole 26.12.0 and D-Bus. Splits, profiles, text and mixed desktop placement remain unverified. |
| `wezterm` | Simple local tabs through the GUI socket and CLI | Experimental. Simulated input only. Rejects split panes and remote directory URIs. Requires `wezterm-gui` and `wezterm`. |
| `sway`, `hyprland` | Workspace assignment and floating geometry through `swaymsg` or `hyprctl` | Experimental. Simulated input only. The compositor controls tiled placement. |
| tmux, Zellij, Claude Code, Codex | Text suggestions in restored Kitty windows when recognizable | Resume manually. A suggestion can be generic or absent. A multiplexer session must still be available to attach. |

Select terminals with `termberth config set terminals kitty,konsole`. Keep the adapters required by the saved workspace enabled. For experimental compositors, set `desktop` to the adapter name and run `termberth serve` inside the compositor session with its IPC environment, a running user systemd manager and a distinct graphical login ID. The packaged unit targets Plasma. Use a disposable account for adapter tests.

## Install from source

Use a Plasma Wayland session with systemd user services, Python 3.11 or newer, dbus-python, PyGObject, GNU Make and Kitty with its logout snapshot API. The service uses the system Python. The source installer installs the service unit. A Python wheel alone only provides the package and CLI. On Arch-based systems the Python bindings are packaged as `python-dbus` and `python-gobject`.

```sh
git clone https://github.com/compilando/termberth.git
cd termberth
make test
make install
```

To try just the settings editor, run `make install-cli` instead of `make install`. This installs the program and launcher without adding a service, enabling automatic saves or changing Kitty. The menu needs Python's curses module. If `~/.local/bin` is missing from your PATH, use `~/.local/bin/termberth`.

The full installation copies the application into `~/.local/lib/termberth`, writes a user service and creates the default configuration if absent. It leaves service activation and the Kitty configuration to you.

Use one restorer for the same windows. Disable conflicting startup tools and Kitty's `restore_session_after_logout` before activation. Run `termberth setup` to register the watcher. It keeps a one-time backup of an existing main configuration in `kitty.conf.before-termberth`. For symlinked configurations, add the watcher line printed by the installer to the target manually and enable the unit with systemctl.

Open fresh Kitty instances with the watcher loaded. Save any work before reopening old ones. Unresponsive matching windows block a new save. Start the service and check the window count.

```sh
termberth setup
# Once the watcher is loaded in every Kitty process
termberth setup --enable
termberth doctor
termberth status
```

The first save takes a few seconds. Repeat diagnostics before logging out. The doctor checks the main Kitty config, executable availability, watcher processes, monitors and snapshot integrity. It returns a nonzero status on warnings. Check included configuration files for additional restorers.

## Browse and recover

```sh
termberth snapshots
termberth verify
termberth workspace save Desk
termberth workspace list
termberth preview @Desk
termberth preview @Desk --live --json
termberth restore @Desk --window 1
```

Commands accept `current`, a snapshot ID from the list or `@Name`. Saving a name points it at an existing capture. Use `termberth save` first and check the time if you need a fresh one. Reusing the name moves it to the selected snapshot. `termberth workspace forget Desk` releases that reference. Use `termberth pin` and `termberth unpin` for independent retention.

Repeat `--window` or filter with `--desktop ID` from JSON. A live preview and a restore fit logical rectangles to the available displays. Use `--map DP-1=eDP-1` for explicit placement. The default `--missing map` maps missing monitors to the first live one. Choose `--missing skip` or `--missing stop` to omit affected windows or abort. Name the original layout before changing displays. Only automatic login waits for monitors. Use `--yes` for unattended setup or restore.

## Settings

Edit `~/.config/termberth/config.toml` or the equivalent directory under `XDG_CONFIG_HOME`. All settings are optional. [Default configuration](termberth/defaults.toml)

| Setting | Default | Effect |
| --- | --- | --- |
| `desktop` | `"kwin"` | Desktop adapter |
| `terminals` | `["kitty"]` | Enabled terminal adapters |
| `save_interval_seconds` | 900 | Periodic saves, from 5 seconds to 24 hours |
| `save_on_logout` | true | Attempt an extra capture when KDE or logind signals shutdown |
| `restore_on_login` | true | Restore once per graphical login |
| `capture_timeout_seconds` | 4 | Wait for terminal or desktop responses |
| `monitor_wait_seconds` | 30 | Allow outputs to reconnect before positioning |
| `placement_timeout_seconds` | 12 | Retry size and position before switching desktops |
| `keep_snapshots` | 2 | Keep 1 to 50 complete snapshots |
| `resume_hints` | true | Show manual resume suggestions in Kitty |
| `layout_only` | false | Omit Kitty text, pane titles and hints in new snapshots |
| `exclude_dirs` | [] | Skip a whole window when a pane is inside an excluded folder |

Validate edits with `termberth check`. The menu's apply action and the CLI's `--apply` flag restart the Termberth user service only if it is running. They leave inactive services stopped. Use `termberth save` to request an immediate snapshot.

## Privacy and recovery

**Snapshots contain plaintext terminal output**, which can include secrets. The state directory is `$XDG_STATE_HOME/termberth`, defaulting to `~/.local/state/termberth`. Exclude it from shared backups. The watcher omits the original process environment and builds fresh shell launch instructions. Commands visible in scrollback remain readable. Resume hints inspect local process and session metadata. Disable them with `resume_hints = false`. Nothing is uploaded.

For future captures, use `termberth config set private on --apply` or `termberth config set exclude '~/private,/srv/secret' --apply`. Clear exclusions with `termberth config set exclude - --apply`. Layout-only snapshots still contain paths. Exclusions check current folders at capture time. Earlier text can remain in another folder's history or in retained snapshots. Pins, workspace names, interrupted recovery and the last nonempty capture may extend retention beyond the configured count.

Termberth checks each window before replacing the current snapshot. It uses internal Kitty APIs, which may change between releases. If several Kitty windows share a process and cannot be distinguished, the save stops and keeps the previous snapshot. Give the windows distinct titles or launch separate processes. Custom application classes, missing directories and changed monitor layouts may require manual adjustment.

- Inspect logs with `journalctl --user -u termberth.service -b`. The current snapshot is named in `current.json`. Check `restore.json` for windows that need repositioning.
- A failed restore creates `failed.json` to protect the old snapshot. Back up the state directory and fix the logged issue before removing the marker. If launching had begun, run `termberth restore ID --retry` in the same login with the original selection. Termberth reuses recorded processes whose start times still match. Inspect open windows first, since an adapter can fail before returning its PID. A successful retry clears the failure marker. Restart the stopped service with `systemctl --user start termberth.service`. If validation failed before launch, repair or back up the snapshot and resolve the marker before starting again.
- To disable, run `systemctl --user disable --now termberth.service` and remove the watcher line from Kitty. You decide when to delete private snapshots.

## Removal

Disable the service and remove the watcher line from Kitty first. Remove the launcher `~/.local/bin/termberth`, the installed files under `~/.local/lib/termberth` and the unit `termberth.service` under your user systemd configuration directory. Run `systemctl --user daemon-reload` afterward. The configuration and snapshots remain available until you delete them separately.

## License

Copyright 2026 Termberth contributors. Termberth is distributed under the [GNU General Public License, version 3 only](LICENSE) (SPDX `GPL-3.0-only`).
