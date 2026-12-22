"""Infer adjacent score groups under printed mean headings in text PDFs."""

import re
from statistics import median

from .tables import Group, Row, is_average, number, radius


def _lines(words):
    # y-centres tolerate different font sizes in the same printed row.
    top = 0.0
    batch = []
    for x, y, r, b, text, *_ in sorted(words, key=lambda w: w[1] + w[3]):
        mid = (y + b) / 2
        if batch and mid - top > 2.3:
            yield top, sorted(batch)
            batch = []
        if not batch:
            top = mid
        batch.append(((x + r) / 2, text))
    if batch:
        yield top, sorted(batch)


def _body(lines, start, anchor, previous):
    top = last = lines[start][0]
    for y, words in lines[start + 1 :]:
        if y - last > 48 or y - top > 360:
            break
        if any(t.casefold() in {"table", "figure", "表", "图"} for _, t in words):
            break
        if any(is_average(t) and abs(x - anchor) < 12 for x, t in words):
            break
        numeric = [
            (i, x, t) for i, (x, t) in enumerate(words) if number(t) is not None or t in {"–", "—", "-"}
        ]
        if len(numeric) < 3:
            continue
        end = min(range(len(numeric)), key=lambda i: abs(numeric[i][1] - anchor))
        if abs(numeric[end][1] - anchor) > 9 or end < 2:
            continue
        # Find the nearest contiguous run, not a similarly aligned row in
        # the other column of a two-column paper.
        start = end
        while start and numeric[start][0] == numeric[start - 1][0] + 1:
            start -= 1
        left = numeric[start - 1][0] + 1 if start else 0
        label = " ".join(t for _, t in words[left : numeric[start][0]])
        if not label or len(label) > 70 or not re.search(r"[^\W\d_]", label):
            continue
        block = [(x, t) for _, x, t in numeric[start : end + 1] if x > previous + 8]
        if len(block) >= 3:
            last = y
            yield label, y, block


def _infer(candidates, header, previous):
    """Require repeated column positions and corroboration by other rows.

    For neighbouring mean columns the printed boundary fixes group width.
    For the first mean, infer the suffix only with a unique consensus.
    """
    ranked = []
    if len(candidates) < 2:
        return
    for width in range(3, min(21, max(len(t) for _, _, t in candidates)) + 1):
        spans = [
            t[-width:] for _, _, t in candidates if len(t) >= width and (previous < 0 or len(t) == width)
        ]
        if len(spans) * 2 <= len(candidates):
            continue
        centers = [median(x for x, _ in values) for values in zip(*spans)]
        if any(not 9 <= right - left <= 90 for left, right in zip(centers, centers[1:])):
            continue
        rows = []
        votes = 0
        for label, y, tokens in candidates:
            if len(tokens) < width or (previous >= 0 and len(tokens) != width):
                continue
            cells = tokens[-width:]
            if any(abs(x - target) > 5 for (x, _), target in zip(cells, centers)):
                continue
            strings = tuple(v for _, v in cells)
            rows.append(Row(label, f"y={y:.1f} pt", strings))
            vals = [number(t) for t in strings]
            if None in vals:
                continue
            n = width - 1
            if abs(sum(vals[:-1]) - vals[-1] * n) <= sum(map(radius, vals[:-1])) + n * radius(vals[-1]):
                votes += 1
        if len(rows) < 2:
            continue
        # A two-row group is allowed only with two explicit mean boundaries.
        if previous >= 0 and len(candidates) == 2:
            if votes < 1:
                continue
        elif votes < 2 or votes * 3 < len(candidates) * 2:
            continue
        labels = []
        for j, x in enumerate(centers[:-1]):
            left = (centers[j - 1] + x) / 2 if j else max(previous + 8, x - (centers[1] - x) / 2)
            right = (x + centers[j + 1]) / 2
            label = " ".join(t for pos, t in header if left < pos <= right)
            labels.append(label)
        if not all(labels):
            continue
        ranked.append((votes, labels, rows))
    if not ranked:
        return
    ranked.sort(key=lambda r: -r[0])
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return
    return ranked[0][1:]


def page_groups(page):
    lines = list(_lines(page.get_text("words")))
    groups = []
    notes = []
    for i, (y, header) in enumerate(lines):
        previous = -100
        for x, token in header:
            if not is_average(token):
                continue
            if len(header) < 3 or any(t.endswith((".", "。")) and len(t) > 12 for _, t in header):
                continue
            where = f"第 {page.number + 1} 页 / 均值列 x={x:.1f}, y={y:.1f} pt"
            candidates = list(_body(lines, i, x, previous))
            result = _infer(candidates, header, previous)
            previous = x
            if result is None:
                notes.append(f"{where} 分组或等权依据不足，未复算")
                continue
            labels, rows = result
            if len(rows) < len(candidates):
                notes.append(f"{where} 跳过 {len(candidates) - len(rows)} 行列位置不稳定的数据")
            groups.append(Group(where, tuple(labels), rows, token, True))
    return groups, notes
