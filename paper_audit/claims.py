"""Check reviewer-specified assertions, keeping ambiguous observations unresolved."""

import ast
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

from .tables import direction, key, metric, number, radius, record


def load(path):
    items = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or not items:
        raise ValueError("主张清单应为非空 JSON 数组")
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("kind") not in ("gain", "setting"):
            raise ValueError(f"第 {n} 项缺少有效 kind")
        keys = ["file", "where", "statement", "value"]
        if item["kind"] == "gain":
            keys += ["method", "baseline", "column", "unit", "direction"]
            if item.get("unit") not in ("points", "relative_percent") or item.get("direction") not in (
                "max",
                "min",
            ):
                raise ValueError(f"第 {n} 项需要 unit 和 direction")
            if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", str(item.get("value"))):
                raise ValueError(f"第 {n} 项 value 必须是数值，单位单列")
        else:
            keys += ["source", "name"]
            if type(item.get("value")) not in (int, float, str, bool):
                raise ValueError(f"第 {n} 项需要标量 value")
        if any(
            k not in item or (k != "value" and (not isinstance(item[k], str) or not item[k].strip()))
            for k in keys
        ):
            raise ValueError(f"第 {n} 项需要字段 {keys}")
    return items


def gain(item, groups):
    candidates = []
    for group in groups:
        for col, header in enumerate(group.columns):
            if metric(header) != metric(item["column"]):
                continue
            for lhs in group.rows:
                if key(lhs.label) != key(item["method"]):
                    continue
                for rhs in group.rows:
                    if key(rhs.label) == key(item["baseline"]) and lhs is not rhs:
                        candidates.append((group, col, lhs, rhs))
    if len(candidates) != 1:
        raise ValueError(f"方法、基线和列名组合有 {len(candidates)} 个候选")
    group, col, lhs, rhs = candidates[0]
    if direction(group.columns[col], {metric(item["column"]): item["direction"]}) == "conflict":
        raise ValueError("清单与表头的指标方向冲突")
    x, y = lhs.cells[col], rhs.cells[col]
    a, b = number(x), number(y)
    if a is None or b is None or x.rstrip("*†‡").endswith("%") != y.rstrip("*†‡").endswith("%"):
        raise ValueError("分数缺失或单位不一致")
    sign = 1 if item["direction"] == "max" else -1
    relative = item["unit"] == "relative_percent"
    if relative and b <= radius(b):
        raise ValueError("相对提升需要严格为正且舍入区间不含零的基线")

    def calculate(u, v):
        return sign * (u - v) * 100 / v if relative else sign * (u - v)

    bounds = [calculate(a + i * radius(a), b + j * radius(b)) for i in [-1, 1] for j in [-1, 1]]
    actual = calculate(a, b)
    expected = Decimal(str(item["value"]))
    mismatch = expected + radius(expected) < min(bounds) or expected - radius(expected) > max(bounds)
    unit = "%" if relative else "（原表单位）"
    location = f"{group.location} / {lhs.location} ↔ {rhs.location}"
    return mismatch, dict(
        target=location,
        inferred=group.inferred,
        values=[x, y],
        calculated=float(actual),
        bounds=list(map(float, [min(bounds), max(bounds)])),
        observation=f"{item['column']}：{item['method']} {x}，{item['baseline']} {y}。声明 {expected}{unit}，复算 {float(actual):.6g}{unit}。",
    )


def setting(item, root):
    """Only module-level literal assignments are interpretable without execution."""
    if not root:
        raise ValueError("未提供 --project")
    root = Path(root).resolve(strict=True)
    rel = Path(item["source"])
    f = (root / rel).resolve(strict=True)
    if rel.is_absolute() or not f.is_relative_to(root) or f.suffix != ".py" or not f.is_file():
        raise ValueError("只接受项目目录内的 Python 相对文件")
    data = f.read_bytes()
    tree = ast.parse(data)
    name = item["name"]
    writes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)
    ]
    if len(writes) != 1:
        raise ValueError(f"{name} 有 {len(writes)} 处写入，需要核对作用域与运行入口")
    for node in tree.body:
        if isinstance(node, ast.Assign) and writes[0] in node.targets:
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.target is writes[0]:
            value = node.value
        else:
            continue
        if not isinstance(value, ast.Constant) or type(value.value) not in (int, float, str, bool):
            break
        actual = value.value
        expected = item["value"]
        same = actual == expected and isinstance(expected, bool) == isinstance(actual, bool)
        return not same, dict(
            target=f"{rel}:{node.lineno}",
            inferred=False,
            source_sha256=hashlib.sha256(data).hexdigest(),
            literal=actual,
            observation=f"{name} 声明值 {expected!r}，源码顶层字面量 {actual!r}。实际运行值待日志确认。",
        )
    raise ValueError("只核对单一顶层常量，动态配置或条件赋值需提供运行记录")


def verify(docs, items, root):
    evidence = []
    for item in items:
        result = dict(claim=item, status="未核验")
        evidence.append(result)
        matches = [d for d in docs if d["file"] == item["file"] and d["role"] == "input"]
        try:
            if len(matches) != 1 or matches[0]["error"]:
                raise ValueError("输入文件名未唯一匹配或读取失败")
            doc = matches[0]
            is_gain = item["kind"] == "gain"
            result["input_sha256"] = doc["sha256"]
            mismatch, details = gain(item, doc["_groups"]) if is_gain else setting(item, root)
        except (ValueError, OSError, SyntaxError, RuntimeError) as exc:
            result["observation"] = str(exc)
            continue
        action = "核对指标口径、百分比与百分点。" if is_gain else "核对启动参数、配置覆盖与实际日志。"
        result.update(details, status="需复核" if mismatch else "展示值相容", next_step=action)
        if mismatch:
            record(
                doc,
                item["kind"],
                item["where"] + " ↔ " + details["target"],
                details["observation"],
                action,
                **{k: v for k, v in details.items() if k != "observation"},
            )
    return evidence
