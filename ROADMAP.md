# Termberth roadmap

[Current capabilities](README.md#platforms) · [Systems study and sources](docs/SYSTEMS.md) · [Quality review](docs/REVIEW.md)

## Available in the 0.2 preview

- Inspect the service and edit settings in the dashboard or from the shell. Run setup and diagnostics, request saves, verify snapshots and preview window placement.
- Pin a snapshot or give it a workspace name. Retain the last nonempty save. Retry interrupted launches using process start times and the original selection.
- Skip text and titles in Kitty or exclude whole windows by folder. Keep saved data local. Offer manual resume hints for Claude Code, Codex, tmux and Zellij.
- Restore selected windows or a virtual desktop. Map missing outputs, skip their windows or stop. Preview the saved or proposed placement using numbered display maps.
- Test Kitty on KWin, Konsole through D-Bus and optional adapters for WezTerm, Sway and Hyprland. See the [platform table](README.md#platforms) for test depth.

## Before a stable release

1. **Desktop lifecycle.** Run the [disposable account exercise](CONTRIBUTING.md#login-exercise) across real Plasma logouts, cancellation and cold boot. Record save time and disk usage at different history sizes. Exercise a second Kitty version.
2. **Recovery.** Verify every opened tab using a watcher receipt. Persist partial launches even when an adapter fails before returning its PID. Exercise a failed secondary tab, a disappearing monitor and a full disk.
3. **Privacy.** Test sensitive titles and output against more Kitty versions. Detect native restore settings in included config files. Add separate retention controls for text, paths and hints.
4. **Displays.** Compare two saved layouts side by side. Record scale, rotation and usable work areas. Keep a named multi-monitor layout intact while testing one project on a smaller display.
5. **Compatibility.** Test two Kitty and two Konsole windows across two desktops. Add per-window launch tokens for shared processes. Test WezTerm against real GUI sockets. Exercise Sway and Hyprland in compositor sessions and provide tested startup units. Evaluate tiled trees separately from floating geometry.

## Further research

Track native Wayland session management, Ghostty on Linux and the cost of a GNOME Shell extension. Keep automatic replay of foreground commands and cloud sync outside the current scope.
