"""A common evidence export for independently reproducible review steps."""

import csv
import re

from .evidence import TIERS

NAMES = {
    "setting": "静态参数差异",
    "gain": "提升差异",
    "mean": "等权均值差异",
    "offset": "行间固定偏移",
    "repeat": "同表行数值相同",
    "baseline": "对照数值差异",
}


def coverage():
    return dict.fromkeys(
        ("groups", "averages", "row_pairs", "skipped_rows", "baseline_rows", "baseline_cells", "rank_checks"),
        0,
    )


def evidence_rows(report):
    for result in report["claims"]:
        item = result["claim"]
        yield [
            item["file"],
            result.get("input_sha256", ""),
            item["where"],
            result["status"],
            item["statement"] + " ｜ " + result["observation"],
            result.get("target", ""),
            result.get("source_sha256", ""),
            result.get("next_step", "请补充可唯一对齐的证据。"),
        ]
    for doc in report["documents"]:
        if doc["error"]:
            yield [doc["file"], doc["sha256"], "", "读取失败", doc["error"], "", "", "检查文件与格式。"]
        for hit in doc["findings"]:
            where = f"第 {hit['page']} 页 / " if hit["page"] else ""
            info = f"{hit['family']} seed={hit['seed']} offset={hit['offset']} r={hit['r']:.6g}"
            if "prefix" in hit:
                info += "，前段重搜" + hit["prefix"]["status"]
            yield [
                doc["file"],
                doc["sha256"],
                where + hit["series"],
                TIERS[hit["tier"]],
                info,
                "",
                "",
                "确认图注是否已声明模拟、示意或随机抖动，对照原始日志。",
            ]
        for item in doc["checks"]:
            if item["rule"] in ("gain", "setting"):
                continue
            d = item["details"]
            ref = " ".join(filter(None, [d.get("reference"), d.get("reference_location")]))
            yield [
                doc["file"],
                doc["sha256"],
                item["location"],
                NAMES[item["rule"]],
                item["observation"],
                ref,
                d.get("reference_sha256", ""),
                item["next_step"],
            ]


def write_csv(report, path):
    def cell(v):
        # Prevent values supplied by a paper or filename from becoming spreadsheet formulae.
        return "'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v

    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(["文件", "SHA256", "位置", "核查项", "观察", "对照位置", "对照 SHA256", "下一步"])
        for row in evidence_rows(report):
            w.writerow([cell(v) for v in row])


def md(text):
    return (
        re.sub(r"([\\\\`*_\[\]|])", r"\\\1", " ".join(text.split())).replace("<", "&lt;").replace(">", "&gt;")
    )


def coverage_text(doc, has_reference):
    stats = doc["coverage"]
    if doc["role"] == "reference":
        return [f"用于对照的表格组：{stats['groups']}。对照文件不参与曲线扫描。", ""]

    def status(n, rules, unit):
        found = sum(t["rule"] in rules for t in doc["checks"])
        return f"{n} {unit} / {found} 条提示" if n else "未执行"

    rng = f"{doc['series']} 条序列 / {len(doc['findings'])} 条提示" if doc["series"] else "未执行"
    lines = [
        "| 检查 | 实际覆盖 |",
        "|---|---|",
        f"| 随机流 | {rng} |",
        f"| 均值复算 | {status(stats['averages'], ('mean',), '行')} |",
        f"| 固定偏移或重复 | {status(stats['row_pairs'], ('offset', 'repeat'), '对')} |",
    ]
    if has_reference:
        lines.append(f"| 对照基线 | {status(stats['baseline_cells'], ('baseline',), '格')} |")
        count = stats["rank_checks"]
        lines.append(f"| 替换后比较第一名 | {str(count) + ' 格' if count else '未执行'} |")
    lines.append("")
    if stats["skipped_rows"]:
        lines += [f"有 {stats['skipped_rows']} 个分组行存在缺项、非纯数值或不同单位，未纳入复算。", ""]
    checks = [x for x in doc["checks"] if x["rule"] not in ("gain", "setting")]
    if checks:
        lines += ["| 位置 | 核查项 | 可复核的差异 | 下一步 |", "|---|---|---|---|"]
        for item in checks:
            details = item["details"]
            pos = item["location"]
            if "reference" in details:
                pos += f" ↔ {details['reference']} / {details['reference_location']}"
            if details["inferred"]:
                pos += "（PDF 推断）"
            lines.append(
                "| "
                + " | ".join(map(md, [pos, NAMES[item["rule"]], item["observation"], item["next_step"]]))
                + " |"
            )
        lines.append("")
    return lines


def claim_text(report):
    if not report["claims"]:
        return []
    lines = [
        "## 指定主张",
        "",
        "主张和位置由清单提供。结果只反映展示数字或静态赋值，不验证原文摘录或训练是否实际发生。",
        "",
        "| 输入及位置 | 主张 | 结果 | 对照 | 观察 |",
        "|---|---|---|---|---|",
    ]
    for r in report["claims"]:
        c = r["claim"]
        fields = [
            c["file"] + " / " + c["where"],
            c["statement"],
            r["status"],
            r.get("target", "—"),
            r["observation"],
        ]
        lines.append("| " + " | ".join(map(md, fields)) + " |")
    return lines + [""]
