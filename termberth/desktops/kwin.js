// KWin reports normal windows. Terminal adapters select the windows to persist.
function rect(r) { return [r.x, r.y, r.width, r.height]; }
function describe(w) {
    return {
        pid: w.pid, uid: String(w.internalId), title: String(w.caption),
        app: String(w.resourceClass), output: w.output.name, rect: rect(w.frameGeometry),
        desktops: w.desktops.map(d => d.id), minimized: w.minimized, fullscreen: w.fullScreen,
        maximized: w.maximizeMode, above: w.keepAbove, below: w.keepBelow,
        active: w === workspace.activeWindow
    };
}
function place(windows, request) {
    let focus = null;
    for (const w of windows) {
        const g = request.targets[String(w.pid)];
        if (!g) continue;
        if (!request.finalize) {
            if (w.fullScreen || w.maximizeMode || !workspace.screens.some(s => s.name === g.output)) continue;
            // A detached KWin rectangle is writable. Moving a hidden window can stall its resize.
            const r = workspace.clientArea(KWin.MaximizeArea, w);
            r.x = g.rect[0]; r.y = g.rect[1]; r.width = g.rect[2]; r.height = g.rect[3];
            w.frameGeometry = r;
            continue;
        }
        const desks = workspace.desktops.filter(d => g.desktops.includes(d.id));
        if (desks.length === g.desktops.length) w.desktops = desks;
        w.keepAbove = g.above;
        w.keepBelow = g.below;
        if (g.maximized) w.setMaximize(Boolean(g.maximized & 1), Boolean(g.maximized & 2));
        if (g.fullscreen) w.fullScreen = true;
        w.minimized = g.minimized;
        if (g.active && !g.minimized) focus = w;
    }
    if (request.finalize) {
        const current = workspace.desktops.find(d => d.id === request.desktop);
        if (current) workspace.currentDesktop = current;
        if (focus) workspace.activeWindow = focus;
    }
}
let result;
try {
    const windows = workspace.stackingOrder.filter(w => w.normalWindow && w.output);
    if (request.targets) place(windows, request);
    result = {
        outputs: workspace.screens.map(s => [s.name, rect(s.geometry)]),
        desktop: workspace.currentDesktop.id, windows: windows.map(describe)
    };
} catch (e) { result = {error: String(e)}; }
callDBus(receiver, "/Layout", "org.termberth.Layout", "Report", JSON.stringify(result));
