"""Geometry-only previews with no terminal titles, paths or contents."""

from pathlib import Path


def fit(rect, source, target):
    """Scale edges in logical display coordinates and keep every window reachable."""
    x, y, width, height = rect
    sx, sy, sw, sh = source
    tx, ty, tw, th = target
    if min(sw, sh, tw, th) <= 0:
        raise ValueError("Invalid output geometry")
    width = min(tw, max(min(160, tw), round(width * tw / sw)))
    height = min(th, max(min(90, th), round(height * th / sh)))
    left = min(tx + tw - width, max(tx, tx + round((x - sx) * tw / sw)))
    top = min(ty + th - height, max(ty, ty + round((y - sy) * th / sh)))
    return [left, top, width, height]


def plan_layout(layout, outputs, only=(), desk=None, mapping=None, missing="map"):
    old = dict(layout["outputs"])
    live = dict(outputs)
    if any(len(bounds) != 4 or min(bounds[2:]) <= 0 for bounds in [*old.values(), *live.values()]):
        raise ValueError("Invalid display dimensions")
    if not live:
        raise RuntimeError("No displays available")
    if set(only) - set(range(1, len(layout["windows"]) + 1)):
        raise ValueError("Unknown window number")
    mapping = mapping or {}
    if set(mapping) - old.keys() or set(mapping.values()) - live.keys():
        raise ValueError("Unknown source or destination monitor")
    result = []
    for number, saved in enumerate(layout["windows"], 1):
        if only and number not in only:
            continue
        if desk and saved["desktops"] and desk not in saved["desktops"]:
            continue
        w = saved.copy()
        source = w["output"]
        output = mapping.get(source, source)
        if output not in live:
            if missing == "skip":
                continue
            if missing == "stop":
                raise ValueError("Missing monitor. Connect it or provide a mapping.")
            output = next(iter(live))
        if old.get(source) != live[output]:
            w["rect"] = fit(w["rect"], old.get(source, live[output]), live[output])
        w["output"] = output
        w["number"] = number
        result.append(w)
    return {**layout, "outputs": outputs, "windows": result}


def summary(layout):
    return [
        {
            "window": w.get("number", i),
            "adapter": w["adapter"],
            "output": w["output"],
            "rect": w["rect"],
            "desktops": w["desktops"],
            "tabs": w["metadata"].get("tabs", 1),
            "layout_only": w["metadata"].get("layout_only", False),
            "missing_folders": sum(not Path(p).is_dir() for p in w["metadata"].get("folders", [])),
        }
        for i, w in enumerate(layout["windows"], 1)
    ]


def diagram(layout, width=72):
    """One numbered diagram per screen and virtual desktop, including overlaps."""
    rows = summary(layout)
    lines = []
    for output, (ox, oy, ow, oh) in layout["outputs"]:
        members = [r for r in rows if r["output"] == output]
        if not members:
            continue
        desktops = list(dict.fromkeys(d for r in members for d in (r["desktops"] or ["all"])))
        for desk in desktops:
            active = [r for r in members if desk in (r["desktops"] or ["all"])]
            cols = min(42, max(10, width - 6))
            height = min(12, max(4, round(oh * cols / (ow * 2))))
            cols = min(cols, max(10, round(ow * height * 2 / oh)))
            grid = [[" "] * cols for _ in range(height)]
            for r in active:
                x, y, w, h = r["rect"]
                x0 = max(0, min(cols - 1, round((x - ox) * cols / ow)))
                y0 = max(0, min(height - 1, round((y - oy) * height / oh)))
                x1 = min(cols, max(x0 + 1, round((x + w - ox) * cols / ow)))
                y1 = min(height, max(y0 + 1, round((y + h - oy) * height / oh)))
                for j in range(y0, y1):
                    for i in range(x0, x1):
                        grid[j][i] = "-" if j in (y0, y1 - 1) else "|" if i in (x0, x1 - 1) else " "
                label = str(r["window"])
                col = max(x0, (x0 + x1 - len(label)) // 2)
                for k, c in enumerate(label[: x1 - col]):
                    grid[(y0 + y1) // 2][col + k] = c
            lines.append(f"{output}  {ow}x{oh}  desktop {desk[:8]}")
            lines.extend("".join(row) for row in grid)
            for r in active:
                kind = "layout" if r["layout_only"] else "text"
                lines.append(f"  {r['window']}  {r['adapter']}   {r['tabs']} tab(s)   {kind}")
    return lines or ["Empty workspace"]
