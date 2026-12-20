# What other systems can restore

Study date 20 December 2026 · [Roadmap](../ROADMAP.md) · [Code review](REVIEW.md)

**Recommendation.** Keep KWin fixed while adding Konsole, then keep Kitty fixed while adding another desktop. Changing one component at a time makes a failed restore easier to diagnose. The biggest product opportunity is to let people see which terminal will land where and choose what to reopen.

A **live test** below exercises the listed behavior on one machine. **Documented** means the upstream project describes an interface or feature. It says nothing about Termberth support until an adapter passes its own tests.

## Terminal candidates

| System and evidence | What it offers | What to verify before shipping |
| --- | --- | --- |
| [Kitty sessions](https://sw.kovidgoyal.net/kitty/sessions/) · live test | Native snapshots include retained text, tabs and geometry. Termberth uses a watcher to make periodic snapshots and KWin to position them on Wayland. | The watcher imports private APIs. Test a second Kitty version and multiple windows sharing a process. Detect competing native restoration. |
| [Konsole CLI](https://docs.kde.org/stable_kf6/en/konsole/konsole/command-line-options.html) and [D-Bus](https://docs.kde.org/stable_kf6/en/konsole/konsole/konsole.pdf) · headless experiment | Session IDs, foreground PIDs, working directories via local process lookup, tab creation, separate processes and JSON layout loading. This fits Plasma users and our existing process matching. | Start with simple local tabs. Verify profile behavior, active tab, split views and normal shells. History size alone does not demonstrate text export or reinsertion. |
| [WezTerm list](https://wezterm.org/cli/cli/list.html), [get-text](https://wezterm.org/cli/cli/get-text.html) and [spawn](https://wezterm.org/cli/cli/spawn.html) · documented | Structured window, tab and pane IDs, workspace names, directory URIs, text reads and window creation. [resurrect.wezterm](https://github.com/MLFlexer/resurrect.wezterm) offers an existing plugin to investigate. | Map a mux window ID to a compositor window. Respect remote domains. Reading text does not prove native scrollback restoration. Compare plugin reuse with a CLI adapter. |
| [Ghostty](https://ghostty.org/docs/config/reference#window-save-state) · documented | The window state option describes tabs, splits and working directories on macOS. Its documentation limits that option to macOS. | Recheck Linux support before committing to a full adapter. Offer explicit placement-only support only if windows can be matched reliably. |

### Konsole experiment

The current adapter also passed a two-tab round trip with separate directories and active-tab selection in [the offscreen test](../tests/smoke_konsole.py). The earlier tab-file probe follows.

On Konsole 26.12.0, a private D-Bus session ran the Qt offscreen backend against an empty temporary home. Test commands were short-lived sleep processes. No personal profiles or terminal histories were used.

| Input | Observation |
| --- | --- |
| Two entries A and B in a tab file, separate process | D-Bus exposed three session objects. The third used the launch folder. The first run exceeded the test timeout with the default shell still open. A repeat with a bounded lifetime confirmed the extra session. |
| One entry A plus B as the initial working directory, separate process | Exactly two sessions. The process directories resolved to A then B. Both commands exited normally. |

To reproduce, use a temporary home and a private bus. Supply a test file with a single line like `title: A;;workdir: /tmp/example-a;;command: /usr/bin/sleep 10`, using real temporary directories. Run `konsole --separate --workdir /tmp/example-b --tabs-from-file FILE -e /usr/bin/sleep 10`. Query the instance's `/Windows/1` with `org.kde.konsole.Window.sessionList`, then each `/Sessions/ID` with `org.kde.konsole.Session.processId`. Compare the corresponding `/proc/PID/cwd` links.

The production experiment must use a known shell profile and omit arbitrary commands. Test directory names containing spaces, non-ASCII characters and field separators. Try D-Bus tab creation if file syntax cannot preserve a path. This test did not cover on-screen placement, tab ordering after manual rearrangement, SSH, splits or extracting scrollback.

## Desktop candidates

| Desktop and evidence | Feasibility and decision |
| --- | --- |
| [KWin scripting](https://develop.kde.org/docs/plasma/kwin/api/) · live test | On Plasma 6.8.4 the test resized a visible window, then finalized desktop membership. Use the same sequence in placement tests. Keep platform-specific geometry out of terminal adapters. |
| [Sway IPC](https://man.archlinux.org/man/sway-ipc.7.en) · documented | The layout tree exposes containers, outputs and workspaces. Prototype floating windows first. For tiled containers model tree order and split ratios instead of assigning rectangles. |
| [Hyprland IPC](https://wiki.hypr.land/0.57.0/configuring/core/advanced-configuration/using-hyprctl/) · documented | Client, workspace and monitor queries make a second tiling experiment plausible. Verify dispatcher behavior and window identity across supported versions before sharing code with Sway. |
| [GNOME Mutter](https://gnome.pages.gitlab.gnome.org/mutter/meta/class.Window.html) · documented | Window APIs exist inside the compositor. Budget for a Shell extension and version-specific testing. Do not promise a generic external Wayland placement API. |
| [Wayland session management](https://wayland.app/protocols/xdg-session-management-v1) · protocol | Clients request restoration using persistent names before mapping a surface. Track terminal and compositor adoption together. Prefer native placement when both ends cooperate and disable duplicate placement. |

## Other models worth adopting

- [iTerm2 arrangements](https://iterm2.com/documentation-one-page.html) suggest named workspaces with a visual preview. Let a user save “Desk” and “Travel” without retaining terminal text.
- [Windows Terminal](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/startup#first-window-preference) saves a persisted layout and defines what happens on last-window close. Make empty-workspace behavior explicit and offer a way back.
- [tmux-resurrect](https://github.com/tmux-plugins/tmux-resurrect) and [Zellij](https://zellij.dev/documentation/session-resurrection) own multiplexed panes and can preserve content. Show a manual attach hint and let the multiplexer own its pane tree. Avoid launching a second copy of every pane.
- [Remember Window Positions](https://github.com/rxappdev/RememberWindowPositions) covers the KWin placement layer. Detect overlap and let users delegate placement.
- [ClaudeRestore](https://github.com/Mahrkeenerh/ClaudeRestore) tracks conversations against terminals. Preserve Termberth's opt-in control over resuming work. A suggested session is useful only when its identity is clear.

Windows and macOS are design references. A port would require alternatives to procfs, the user service, compositor scripting and local launch tracking. No port is scheduled.
