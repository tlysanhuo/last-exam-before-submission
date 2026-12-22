"""Curves and ordered markers from vector PDF pages, in PDF points with y pointing up."""
from collections import defaultdict
from itertools import combinations

import numpy as np

from .streams import MIN_POINTS

MAX_DIFFERENCES = 60


def _paths(drawing):
    pts = []
    for it in drawing["items"]:
        if it[0] != "l":
            if len(pts) > 1:
                yield pts
            pts = []
            continue
        a, b = tuple(it[1]), tuple(it[2])
        if pts and max(abs(a[0] - pts[-1][0]), abs(a[1] - pts[-1][1])) > 0.005:
            yield pts
            pts = []
        if not pts:
            pts = [a]
        pts.append(b)
    if len(pts) > 1:
        yield pts


def page_series(page):
    """Series to search on one page, and notes on what could not be read."""
    curves, marks, notes, out = [], defaultdict(list), [], []
    for d in page.get_drawings():
        r = d["rect"]
        if d.get("color") and r.width >= 24:
            for pts in _paths(d):
                a = np.array(pts, float)
                if len(a) < MIN_POINTS or np.min(np.diff(a[:, 0])) <= 0 or np.ptp(a[:, 1]) < 0.5:
                    continue
                step = np.diff(a[:, 0])
                if np.ptp(step) > 0.05 * np.median(step) + 0.01:
                    notes.append("一条曲线的横向间距不均匀（可能被绘图库简化过），已跳过")
                    continue
                a[:, 1] *= -1
                curves.append((a, tuple(round(c, 3) for c in d["color"])))
        if 0.5 < r.width < 14 and 0.5 < r.height < 14 and 0.5 < r.width / r.height < 2 and (d.get("fill") or d.get("color")):
            key = (round(r.width, 1), round(r.height, 1), "".join(i[0] for i in d["items"]),
                   tuple(round(c, 3) for c in (d.get("fill") or d["color"])))
            marks[key].append(((r.x0 + r.x1) / 2, -(r.y0 + r.y1) / 2))

    def box(a):
        return [float(a[:, 0].min()), float(-a[:, 1].max()), float(a[:, 0].max()), float(-a[:, 1].min())]

    for k, (a, _) in enumerate(curves):
        out.append(dict(label=f"曲线 {k + 1}", mode="curve", y=a[:, 1], x=None, box=box(a)))
    pairs = 0
    for (i, (a, ca)), (j, (b, cb)) in combinations(enumerate(curves), 2):
        if ca != cb or len(a) != len(b) or np.max(np.abs(a[:, 0] - b[:, 0])) > 0.01:
            continue
        diff = a[:, 1] - b[:, 1]
        if np.std(diff) < 0.02:
            continue
        pairs += 1
        if pairs > MAX_DIFFERENCES:
            notes.append(f"同色曲线差值超过 {MAX_DIFFERENCES} 组，其余未查")
            break
        out.append(dict(label=f"曲线 {i + 1} 减曲线 {j + 1}", mode="curve", y=diff, x=None,
                        box=box(np.vstack([a, b]))))
    for k, pts in enumerate(marks.values()):
        a = np.array(pts, float)
        if len(a) < MIN_POINTS:
            continue
        step = np.diff(a[:, 0])
        regular = np.ptp(step) < 0.05 * abs(np.median(step)) + 0.01
        if np.ptp(a[:, 1]) < 1 or np.ptp(a[:, 0]) < 1:
            continue
        if regular:                                   # markers on a line plot
            out.append(dict(label=f"标记组 {k + 1}", mode="curve", y=a[:, 1], x=None, box=box(a)))
            continue
        out.append(dict(label=f"散点组 {k + 1} 横坐标", mode="points", y=a[:, 0], x=None, box=box(a)))
        out.append(dict(label=f"散点组 {k + 1} 纵坐标", mode="points", y=a[:, 1], x=a[:, 0], box=box(a),
                        x_of=len(out) - 1))
    return out, sorted(set(notes))
