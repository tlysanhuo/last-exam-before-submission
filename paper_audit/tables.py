"""Auditable arithmetic on named result columns. Never assume a metric direction."""

import csv
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations


def key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def is_average(label):
    return bool(
        re.search(r"(?:^|[ (])(?:avg|average|mean|均值|平均[分值]?)[.)。]*$", key(label).strip(" ↑↓"))
    )


def number(text):
    value = text.strip().replace("−", "-").rstrip("*†‡")
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)%?", value):
        return Decimal(value.rstrip("%"))
    return None


def radius(value):
    # Half of one unit at the printed precision.
    return Decimal(5).scaleb(value.as_tuple().exponent - 1)


@dataclass
class Row:
    label: str
    location: str
    cells: tuple


@dataclass
class Group:
    location: str
    columns: tuple
    rows: list
    average: str = ""
    inferred: bool = False

    def valid(self):
        for row in self.rows:
            values = tuple(number(x) for x in row.cells)
            if None not in values and len({x.rstrip("*†‡").endswith("%") for x in row.cells}) == 1:
                yield row, values


def scores_csv(path, force=False):
    """Return None for time series. Group each Avg column with the preceding block."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = [s.strip() for s in next(reader, [])]
        if not force and (
            not header
            or key(header[0]) not in {"method", "model", "system", "algorithm", "方法", "模型", "算法"}
        ):
            return None
        if len(header) < 3 or not all(header[1:]):
            raise ValueError("成绩表需要方法列和至少两个非空列名")
        records = []
        for fields in reader:
            if not fields or not any(s.strip() for s in fields):
                continue
            if len(fields) != len(header) or not fields[0].strip():
                raise ValueError(f"成绩表第 {reader.line_num} 行缺少行名或列数与表头不符")
            records.append(Row(fields[0].strip(), f"行 {reader.line_num}", tuple(v.strip() for v in fields)))
    groups = []
    start = 1
    for stop in range(1, len(header) + 1):
        if stop < len(header) and not is_average(header[stop]):
            continue
        if stop > start:
            avg = header[stop] if stop < len(header) else ""
            body = [Row(r.label, r.location, r.cells[start : stop + bool(avg)]) for r in records]
            groups.append(Group(f"列 {start + 1}–{stop + bool(avg)}", tuple(header[start:stop]), body, avg))
        elif stop < len(header):
            raise ValueError("无法判断相邻均值列的分组，请拆成独立表格")
        start = stop + 1
    if not records or not groups:
        raise ValueError("成绩表没有可读的数据行或指标")
    return groups


def record(doc, rule, where, observation, next_step, **details):
    doc["checks"].append(
        dict(rule=rule, location=where, observation=observation, next_step=next_step, details=details)
    )


def check_local(doc, groups):
    stats = doc["coverage"]
    for g in groups:
        valid = list(g.valid())
        stats["groups"] += 1
        stats["skipped_rows"] += len(g.rows) - len(valid)
        if not valid:
            doc["notes"].append(f"{g.location} 没有完整且单位一致的数值行")
            continue
        cols = list(g.columns)
        if len(cols) < 2:
            doc["notes"].append(f"{g.location} 分项不足两列，不复算均值")
            continue
        if g.average:
            for row, values in valid:
                stats["averages"] += 1
                parts, reported = values[:-1], values[-1]
                n = len(parts)
                # Test the intervals without dividing by n or rounding a repeating decimal.
                excess = reported * n - sum(parts)
                limit = radius(reported) * n + sum(map(radius, parts))
                if abs(excess) <= limit:
                    continue
                mean = sum(parts) / n
                text = (
                    f"{row.label} · {', '.join(cols)} · {g.average} 报告 {reported}，等权 {float(mean):.6g}，"
                    f"差额 {float(excess / n):+.5g}"
                )
                record(
                    doc,
                    "mean",
                    f"{g.location} / {row.location}",
                    text,
                    "核对分组、权重、缺测与分母。按展示精度计入舍入容差。",
                    label=row.label,
                    columns=cols,
                    printed=list(row.cells),
                    equal_mean=float(mean),
                    reported_minus_equal=float(excess / n),
                    rounding_bound=float(limit / n),
                    inferred=g.inferred,
                )
        if len(cols) < 4 or len(set(map(key, cols))) != len(cols):
            continue
        if len(valid) > 300:
            doc["notes"].append(f"{g.location} 超过 300 行，未做行间偏移检查")
            continue
        for (a, x), (b, y) in combinations(valid, 2):
            if key(a.label) == key(b.label) or len(set(x[: len(cols)])) < 3:
                continue
            if a.cells[0].rstrip("*†‡").endswith("%") != b.cells[0].rstrip("*†‡").endswith("%"):
                continue
            stats["row_pairs"] += 1
            delta = [y[j] - x[j] for j in range(len(cols))]
            if len(set(delta)) == 1:
                record(
                    doc,
                    "offset" if delta[0] else "repeat",
                    f"{g.location} / {a.location} ↔ {b.location}",
                    f"{b.label} 减 {a.label} 在 {len(cols)} 列均为 {delta[0]:+}。",
                    "检查是否重印基线、同一方法别名、校准或换算。",
                    columns=cols,
                    left=list(a.cells[: len(cols)]),
                    right=list(b.cells[: len(cols)]),
                    delta=float(delta[0]),
                    inferred=g.inferred,
                )


def metric(s):
    return key(s).strip(" ↑↓")


def direction(label, directions):
    explicit = directions.get(metric(label))
    arrow = {"↑": "max", "↓": "min"}.get(label.strip()[-1:])
    if arrow and explicit and explicit != arrow:
        return "conflict"
    return explicit or arrow


def reference_index(documents):
    index = {}
    for doc in documents:
        for g in doc["_groups"]:
            names = tuple(map(metric, g.columns))
            if len(set(names)) != len(names) or not all(names) or len(names) < 2:
                continue
            for row, values in g.valid():
                index.setdefault((key(row.label), frozenset(names)), []).append(
                    (doc, g, row, dict(zip(names, values)))
                )
    return index


def percent(row):
    return row.cells[0].rstrip("*†‡").endswith("%")


def compare(doc, groups, index, directions):
    """Change one named baseline at a time in an otherwise unchanged table."""
    for group in groups:
        names = tuple(map(metric, group.columns))
        if len(names) < 2 or not all(names) or len(set(names)) != len(names):
            doc["notes"].append(f"{group.location} 指标名重复或不足，无法唯一对齐基线")
            continue
        valid = list(group.valid())
        for row, values in valid:
            matches = index.get((key(row.label), frozenset(names)), [])
            if not matches:
                continue
            if len(matches) != 1 or sum(key(r.label) == key(row.label) for r in group.rows) != 1:
                doc["notes"].append(f"{group.location} / {row.label} 有多个同名候选，跳过对照")
                continue
            ref, other, original, source = matches[0]
            if sum(key(r.label) == key(row.label) for r in other.rows) != 1:
                doc["notes"].append(f"{row.label} 在对照表存在重名，未比较")
                continue
            if ref["sha256"] == doc["sha256"]:
                doc["notes"].append("对照与待查文件内容完全相同，跳过自比对")
                continue
            if percent(row) != percent(original):
                doc["notes"].append(f"{row.label} 百分号口径不一致，未比较")
                continue
            stats = doc["coverage"]
            stats["baseline_rows"] += 1
            for j, name in enumerate(names):
                a, b = values[j], source[name]
                stats["baseline_cells"] += 1
                if abs(a - b) <= radius(a) + radius(b):
                    continue
                col = group.columns[j]
                order = direction(col, directions)
                ref_order = direction(other.columns[list(map(metric, other.columns)).index(name)], directions)
                before = after = None
                reason = ""
                if "conflict" in (order, ref_order) or (ref_order and order and ref_order != order):
                    reason = "指标方向冲突"
                elif not order:
                    reason = "未声明指标方向"
                elif (
                    len(valid) != len(group.rows)
                    or len(valid) < 2
                    or len({key(r.label) for r, _ in valid}) != len(valid)
                    or any(percent(r) != percent(row) for r, _ in valid)
                ):
                    reason = "表中有缺项、重名、单位差异或缺少竞争行"
                else:
                    scores = {r.label: v[j] for r, v in valid}

                    def winners():
                        best = (max if order == "max" else min)(scores.values())
                        return [label for label, value in scores.items() if value == best]

                    before = winners()
                    scores[row.label] = b
                    after = winners()
                    stats["rank_checks"] += 1
                changed = before != after if before is not None else None
                text = f"{row.label} · {col} 从稿件值 {a} 换成对照值 {b}。"
                text += (
                    f"未比较排名（{reason}）。"
                    if reason
                    else f"第一名：{' / '.join(before)} → {' / '.join(after)}。"
                )
                record(
                    doc,
                    "baseline",
                    f"{group.location} / {row.location}",
                    text,
                    "确认基线版本、划分、预算、指标单位及是否重跑。排名仅按当前表内显示值。",
                    reference=ref["file"],
                    reference_sha256=ref["sha256"],
                    reference_location=f"{other.location} / {original.location}",
                    method=row.label,
                    column=col,
                    current=str(a),
                    reference_value=str(b),
                    direction=order,
                    winners_before=before,
                    winners_after=after,
                    winner_changed=changed,
                    rank_skipped=reason,
                    inferred=group.inferred or other.inferred,
                )
