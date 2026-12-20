# Code and documentation review

20 December 2026 · Review of the pre-publication prototype · [Roadmap](../ROADMAP.md)

**Verdict.** Suitable for a supervised Kitty and KWin preview. Keep the release labeled experimental until the packaged service has passed a full login cycle and a user can recover from a partial launch. A successful two-window smoke test does not establish those guarantees.

## Findings addressed in this review

| Severity | Evidence in the baseline | Change and regression check |
| --- | --- | --- |
| High | The restore loop claimed the login and launched each window before checking the next payload. | Validate all window directories and adapter payloads before claiming a login. Tests remove the final payload and make the second adapter reject its data. Neither case opens the first window. |
| High | Equal Kitty title scores silently selected the first candidate in iteration order. | Process known window IDs first, prefer exact titles over prefixes and reject unresolved ties. A test verifies that rejection leaves both candidates untouched. |
| High | A directory alone counted as a complete Kitty payload. | Check session file presence, pane history files, environment omission, option consistency, resume hints and symbolic links. Reject duplicate window IDs. Captures that fail validation keep the last published pointer. |
| Medium | A failed restore could look like a healthy snapshot in the CLI. | `status` reports a failure marker with a nonzero exit code. CLI tests cover missing, saved and failed states. |
| Medium | Static checks found five initial typing errors. The test job omitted type and lint checks. | Type the adapter boundary, fix layout updates and add checks to CI. Separate system bindings from the headless test path. |
| Medium | The project had no license, duplicated setup instructions across languages and lacked a capability comparison. | Add GPL-3.0-only metadata and license text. Consolidate English instructions and link supporting evidence, operating limits and release criteria. |

## Remaining risks, in order

1. **Recovery after launch.** A new PID and correct rectangle do not prove that Kitty loaded every tab. Retries reuse recorded PIDs with matching process start times. An adapter failure before the PID is returned still needs manual inspection. Add per-window watcher receipts. Preflight checks structure, not the authenticity of snapshot contents. Only use trusted local snapshots.
2. **Private data.** The state directory is private but plaintext. Output can include credentials, and terminal applications can print arbitrary text. Titles used for matching are removed from the layout. Kitty payloads can still contain tab names and paths. Exclusions and layout-only settings apply to future saves. A directory change can leave earlier sensitive output in the scrollback.
3. **Lifecycle timing.** KDE and logind can signal at different times. The final save is best effort. Retention protects the last nonempty snapshot. A cancelled logout still needs testing on a physical desktop. Atomic pointer replacement alone does not guarantee persistence through a power failure.
4. **Adapter boundaries.** The watcher uses internal Kitty APIs, and one PID per restored window limits multiplexed terminals. KWin currently returns captions for normal windows in memory. Filter earlier when adapters can declare their application classes. Keep user-supplied names out of dynamic imports.
5. **Maintenance.** The headless suite does not execute Kitty's embedded interpreter, live D-Bus calls or a real login. Add versioned fixtures and a disposable desktop job. The source installer and wheel serve different purposes. The wheel alone does not install a user service or configure Kitty.

## Measurements for the 0.2 preview

The 72 unit tests passed on Python 3.11 through 3.14. Combined statement and branch coverage was 64% for the package, 85% for the dashboard and 91% for workspace orchestration. Measure with `coverage run --branch --source=termberth -m unittest discover -s tests` and `coverage report`. Embedded Kitty code and live D-Bus tests run separately.

- On Plasma 6.8.4 with Kitty 0.51.1 the live smoke test checked synthetic text, current directory, placement, layout-only history, exclusion and automatic test exit.
- Two disposable KWin sessions verified login restoration and daemon restarts. The test substitutes a local process for systemd launch. A full logout and physical reboot remain release gates.
- The [Konsole probe](SYSTEMS.md#konsole-experiment) ran on a temporary bus. Simulated tests cover WezTerm tab data and both tiling adapters.

The review used Ruff for lint and formatting and mypy with untyped function bodies checked. Platform libraries without local stubs are excluded from missing-import diagnostics. See [Contributing](../CONTRIBUTING.md) to reproduce the checks.
