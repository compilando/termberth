"""Draw a miniature monitor map from logical window rectangles."""

import curses

from .screen import cells, clip


def monitors(view, layout, y, x, width, height, selected=None, focus=None):
    outputs = sorted(layout["outputs"], key=lambda item: item[1][:2])
    if not outputs or height < 4 or width < 10 * len(outputs):
        return False
    gap = 2
    # Keep portrait and landscape monitors in proportion, allowing for tall text cells.
    tallest = max(bounds[3] for _, bounds in outputs)
    if not tallest:
        return False
    ratios = [b[2] / tallest for _, b in outputs]
    rows = height - 1
    while (
        rows > 3
        and sum(max(9, round(2.4 * rows * r)) for r in ratios) + gap * (len(outputs) - 1) > width
    ):
        rows -= 1
    widths = [max(9, round(2.4 * rows * r)) for r in ratios]
    total = sum(widths) + gap * (len(outputs) - 1)
    if total > width:
        return False
    if len(widths) == 2 and total + 5 <= width:
        widths[ratios.index(max(ratios))] += 5
        total += 5
    x += (width - total) // 2
    for (name, (ox, oy, ow, oh)), cols in zip(outputs, widths, strict=True):
        if min(ow, oh) <= 0:
            return False
        high = max(3, round(rows * oh / tallest))
        top = y + (height - 1 - high) // 2
        view.put(top, x, "╭" + "─" * (cols - 2) + "╮", view.t.dim)
        view.put(top + high - 1, x, "╰" + "─" * (cols - 2) + "╯", view.t.dim)
        for row in range(top + 1, top + high - 1):
            view.put(row, x, "│", view.t.dim)
            view.put(row, x + cols - 1, "│", view.t.dim)
        caption = clip(name, cols)
        view.put(top + high, x + (cols - cells(caption)) // 2, caption, view.t.dim)
        groups: dict[tuple, list[int]] = {}
        for i, window in enumerate(layout["windows"], 1):
            if window["output"] != name:
                continue
            px, py, w, h = window["rect"]
            a = max(0, min(cols - 3, round((px - ox) * (cols - 2) / ow)))
            b = max(0, min(high - 3, round((py - oy) * (high - 2) / oh)))
            right = min(cols - 2, max(a + 1, round((px + w - ox) * (cols - 2) / ow)))
            bottom = min(high - 2, max(b + 1, round((py + h - oy) * (high - 2) / oh)))
            groups.setdefault((a, b, right, bottom), []).append(window.get("number", i))
        for tile, ((a, b, right, bottom), numbers) in enumerate(sorted(groups.items())):
            active = [n for n in numbers if selected is None or n in selected]
            number = focus if focus in numbers else (active or numbers)[0]
            style = view.t.tiles[tile % len(view.t.tiles)] if active else view.t.dim
            if focus in numbers:
                style |= curses.A_REVERSE
            label = "·".join(map(str, active or numbers))
            if len(label) > right - a:
                label = f"{number}+"
            for row in range(b, bottom):
                text = label if row == (bottom + b - 1) // 2 else ""
                fill = " "
                if not view.t.filled and active:
                    fill = ("░", "▒")[tile % 2]
                    if text and len(text) + 2 <= right - a:
                        text = " " + text + " "
                if not active:
                    fill = "·"
                view.put(top + 1 + row, x + 1 + a, text.center(right - a, fill), style, right - a)
        x += cols + gap
    return True
