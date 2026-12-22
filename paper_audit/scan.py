"""Screen PDF and CSV inputs and export structured evidence."""

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import DISPLAY_NAME, __version__, claims, review, tables
from .evidence import THRESHOLD, TIERS, grade, replay
from .extract import page_series
from .pdf_tables import page_groups
from .streams import MAX_POINTS, MIN_POINTS, SEEDS, Bank, continuation, search

FILTERS = {
    "none": "未平滑",
    "cumsum": "逐步累加",
    "ema": "指数滑动平均",
    "even": "隔一取一（偶数位）",
    "odd": "隔一取一（奇数位）",
}


def read_pdf(path, pages=None, *, groups=None, tables_only=False):
    import pymupdf

    series, notes, read = [], [], 0
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密")
        for k in range(len(doc)):
            if pages and k + 1 not in pages:
                continue
            page = doc[k]
            if groups is not None:
                try:
                    extracted, problems = page_groups(page)
                    groups.extend(extracted)
                    notes.extend(problems)
                except Exception as exc:
                    notes.append(f"第 {k + 1} 页表格提取失败：{exc}")
            if tables_only:
                read += 1
                continue
            try:
                found, why = page_series(page)
            except Exception as exc:
                notes.append(f"第 {k + 1} 页曲线提取失败：{exc}")
                read += 1
                continue
            read += 1
            for s in found:
                s["page"] = k + 1
            series += found
            notes += [f"第 {k + 1} 页：{w}" for w in why]
    if not read:
        notes.append("没有位于所选页码范围内的页面")
    return series, notes, read


def read_csv(path):
    """First column is the step. Every other numeric column is one curve."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise ValueError("CSV 为空")
    head, data = rows[0], np.array([[float(c) for c in r] for r in rows[1:] if r], float)
    if data.ndim != 2 or data.shape[1] != len(head) or len(head) < 2 or not len(data):
        raise ValueError("曲线 CSV 需要步号列及至少一条等长序列")
    if len(set(head)) != len(head):
        raise ValueError("曲线列名不能重复")
    if not np.isfinite(data).all():
        raise ValueError("曲线存在缺测或无效值")
    if len(data) > 1:
        dx = np.diff(data[:, 0])
        if dx.min() <= 0 or not np.allclose(dx, dx[0], rtol=1e-5, atol=0):
            return [], ["CSV 步号不等间隔或未递增，未检查曲线"], 0
    series = [
        dict(label=head[k], mode="curve", y=data[:, k], x=None, page=None, box=None)
        for k in range(1, data.shape[1])
    ]
    return series, [], 0


def scan(
    files,
    bank,
    pages=None,
    progress=lambda s: None,
    *,
    references=(),
    directions=None,
    tables_only=False,
    force_tables=(),
    confirm=False,
    statements=(),
    project=None,
):
    docs, total = [], 0
    forced = {Path(f).resolve() for f in force_tables}
    targets = [(Path(f), "input") for f in files] + [(Path(f), "reference") for f in references]
    for f, role in targets:
        doc = dict(file=f.name, sha256="", pages_read=0, series=0, findings=[], notes=[], error=None)
        doc.update(role=role, checks=[], coverage=review.coverage(), _groups=[])
        docs.append(doc)
        try:
            doc["sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
            only = tables_only or role == "reference"
            if f.suffix.lower() == ".csv":
                groups = tables.scores_csv(f, force=only or f.resolve() in forced)
                if groups is None:
                    seq, notes, read = read_csv(f)
                else:
                    doc["_groups"] = groups
                    seq, notes, read = [], [], 0
            else:
                seq, notes, read = read_pdf(f, pages, groups=doc["_groups"], tables_only=only)
                if not doc["_groups"]:
                    notes.append("未定位可复算的 PDF 均值分组。可提供带列名的成绩 CSV。")
            doc["pages_read"] = read
            doc["notes"] = notes
            doc["_series"] = []
            for item in seq:
                n = len(item["y"])
                if n < MIN_POINTS:
                    doc["notes"].append(f"{item['label']} 只有 {n} 点，未查随机流")
                    continue
                if n > MAX_POINTS:
                    doc["notes"].append(f"{item['label']} 只查前 {MAX_POINTS} 点")
                doc["_series"].append(item)
            if role == "input":
                tables.check_local(doc, doc["_groups"])
            else:
                doc["coverage"]["groups"] = len(doc["_groups"])
        except Exception as e:
            doc["error"] = repr(e)[:200]
            doc["_series"], doc["_groups"] = [], []
        doc["series"] = len(doc["_series"])
        total += doc["series"]
    checked = claims.verify(docs, statements, project)
    index = tables.reference_index(d for d in docs if d["role"] == "reference")
    for doc in docs:
        groups = doc.pop("_groups")
        if references and doc["role"] == "input" and not doc["error"]:
            tables.compare(doc, groups, index, directions or {})
            if not doc["coverage"]["baseline_rows"]:
                doc["notes"].append("未找到可唯一对齐的同名方法与指标组，未比较基线。")
    done = 0
    for doc in docs:
        hits, series = {}, doc.pop("_series")
        for k, s in enumerate(series):
            done += 1
            progress(f"{done}/{total}  {doc['file']}  {s['label']}")
            raw = search(bank, s["y"], x=s["x"], mode=s["mode"], series=total)
            hit = grade(bank, s["y"], raw)
            if hit and confirm and s["mode"] == "curve":
                hit["prefix"] = prefix_check(bank, s["y"], hit, total)
            if hit:
                hits[k] = hit, s
            pair = s.get("x_of")  # y axis of a scatter whose x matched a stream
            if hit is None and pair in hits and hits[pair][0]["mode"] == "points":
                hit = grade(bank, s["y"], continuation(bank, hits[pair][0], s["y"], s["x"], series=total))
                if hit:
                    hits[k] = hit, s
        for k, s in enumerate(series):  # a scatter with only one matching axis
            other = s.get("x_of")
            if other is not None and (k in hits) != (other in hits):
                hits[k if k in hits else other][0]["tier"] = "axis"
        for hit, s in hits.values():
            doc["findings"].append(
                dict(page=s["page"], series=s["label"], box=s["box"], **hit, replay=replay(hit))
            )
        doc["findings"].sort(key=lambda h: (list(TIERS).index(h["tier"]), h["log10_p"]))
    return dict(
        tool=f"paper-audit {__version__}",
        display_name=DISPLAY_NAME,
        numpy=np.__version__,
        seeds=len(set(k[1] for k in bank.keys)) if bank else 0,
        streams=len(bank.keys) if bank else 0,
        draws_per_stream=bank.length if bank else 0,
        threshold_log10_p=THRESHOLD,
        series_searched=total,
        documents=docs,
        prefix_check=confirm,
        tables_only=tables_only,
        directions=directions or {},
        claims=checked,
    )


def prefix_check(bank, y, hit, total):
    """Can the same generator and alignment be selected without seeing the tail?"""
    cut = int(0.7 * hit["points"])
    if cut < MIN_POINTS:
        return dict(points=cut, status="点数不足")
    probe = search(bank, y[:cut], series=total)
    if probe is None or probe["log10_p"] > THRESHOLD:
        return dict(points=cut, status="未命中")
    candidate = {k: probe[k] for k in ("family", "seed", "offset", "filter")}
    same = all(hit[k] == v for k, v in candidate.items())
    return dict(points=cut, status="一致" if same else "不一致", candidate=candidate)


def describe(h):
    kind, dist = h["family"].split(".")
    name = {
        "default_rng": "np.random.default_rng",
        "RandomState": "np.random.seed / RandomState",
        "random": "random.seed",
    }[kind]
    filt = FILTERS.get(h["filter"]) or f"{h['filter'][2:]} 点滑动平均"
    if h["filter"] == "ema":
        filt += f"（权重 {h['weight']:.3f}）"
    text = (
        f"{name}({h['seed']}) 的{'正态' if dist == 'normal' else '均匀'}随机数，第 {h['offset']} 个起，{filt}"
    )
    if h.get("after"):
        text += f"，紧接在横坐标用掉的 {h['after'][1]} 个随机数之后"
    return text


def markdown(report):
    out = [
        f"# {DISPLAY_NAME} · 论文图表核查报告",
        "",
        f"{report['tool']} · 比对 {report['streams']} 条随机流（{report['seeds']} 个种子，每条前 "
        f"{report['draws_per_stream']} 个随机数）· 共检查 {report['series_searched']} 条序列",
        "",
        "**命中只说明图上的数字与某条随机流吻合，不说明原因。** 声明过的模拟、示意图和绘图抖动都会命中，"
        "需要对照图注和正文人工判断。未命中也不代表数据真实：位图、冷门种子、手工输入的数字都查不出来。",
        "",
    ]
    if report["tables_only"]:
        out = [out[0], "", report["tool"] + " · 仅核查表格及指定主张，未搜索随机流。", ""]
    out += ["等权均值为对照假设。PDF 表格按位置推断，需核对列名和实际口径。未执行的检查不计为通过。", ""]
    out += review.claim_text(report)
    refs = any(d["role"] == "reference" for d in report["documents"])
    for d in report["documents"]:
        out += [f"## {review.md(d['file'])}", ""]
        if d["error"]:
            out += [f"读取失败：{review.md(d['error'])}", ""]
            continue
        where = f"读取 {d['pages_read']} 页，" if d["pages_read"] else ""
        if where:
            out += [where.rstrip("，"), ""]
        out += review.coverage_text(d, refs)
        if d["findings"]:
            out += [
                "| 位置 | 证据档次 | 吻合的随机流 | 点数 | 相关系数 | 校正筛查值 | 后段误差 | 换种子对照 |",
                "|---|---|---|---:|---:|---:|---:|---:|",
            ]
        for h in d["findings"]:
            fit = h.get("fit") or {}
            where = (f"第 {h['page']} 页 " if h["page"] else "") + h["series"]
            checked = (
                f"{fit['relative_error']:.2g} 倍噪声 | 差 {fit['control_ratio']:.3g} 倍 |"
                if fit
                else "— | — |"
            )
            if "prefix" in h:
                where += "（前段重搜" + h["prefix"]["status"] + "）"
            out.append(
                f"| {review.md(where)} | {TIERS[h['tier']]} | {describe(h)} | {h['points']} | {h['r']:.4f} | "
                f"10^{h['log10_p']:.0f} | {checked}"
            )
        out += [""] + [f"- {review.md(n)}" for n in d["notes"]] + ([""] if d["notes"] else [])
    if report["tables_only"]:
        return "\n".join(out)
    out += [
        "## 怎么读这份报告",
        "",
        "- **完整重建**：全序列搜索后，用前 70% 拟合参数，后 30% 误差通过阈值并优于换种子对照。"
        "散点则是每个坐标都与随机数逐点对应。",
        "- **随机流匹配**：去掉趋势后的波动与随机流高度相关，但没有还原出完整的生成公式。",
        "- **部分匹配**：相关显著但不高，可能只有一部分点来自该随机流。",
        "- **单轴吻合**：散点只有一个坐标与随机流吻合。分类图为避免重叠加的随机抖动就是这样，通常没有问题；"
        "需要确认吻合的那个轴不是数据轴。",
        f"- 随机流阈值为 10^{THRESHOLD:g}。该筛查值使用近似校正，不能解读为造假概率或实测误报率。",
        "- 前段重搜只比较生成器、种子、起点和滤波类型。全序列已用于初筛，后段不是独立盲测。",
        "",
    ]
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="lebs" if Path(sys.argv[0]).stem == "lebs" else "paper-audit",
        description=f"{DISPLAY_NAME} · 核查论文的随机流、实验表格、基线对照和指定主张",
    )
    p.add_argument("inputs", nargs="+", type=Path, help="PDF、CSV 或包含它们的目录")
    p.add_argument("-o", "--out", type=Path, required=True, help="输出目录，必须是新目录")
    p.add_argument("--pages", help="只查这些页，例如 6,9-11")
    p.add_argument("--seeds", help="额外种子，逗号分隔")
    p.add_argument(
        "--reference",
        action="append",
        type=Path,
        default=[],
        help="对照表或论文，可重复。与待查 PDF 共用页码范围",
    )
    p.add_argument("--tables-only", action="store_true", help="仅核查表格，跳过随机流搜索")
    p.add_argument(
        "--table", action="append", type=Path, default=[], help="将已传入的指定 CSV 作为成绩表读取"
    )
    p.add_argument(
        "--direction", action="append", default=[], metavar="COL=max|min", help="指定指标方向，可重复"
    )
    p.add_argument("--confirm-prefix", action="store_true", help="对已命中曲线只用前 70%% 重新搜索")
    p.add_argument("--claims", type=Path, help="逐条指定要核查的主张（JSON）")
    p.add_argument("--project", type=Path, help="只读取主张清单指定的 Python 源码，不执行")
    a = p.parse_args(argv)
    if a.project and not a.claims:
        p.error("--project 需要 --claims 指定文件和待核参数")
    try:
        statements = claims.load(a.claims) if a.claims else []
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    directions = {}
    for rule in a.direction:
        label, _, how = rule.rpartition("=")
        label = tables.metric(label)
        if not label or how not in ("max", "min") or directions.get(label, how) != how:
            p.error("方向应写成 指标=max 或 指标=min，不能冲突")
        directions[label] = how
    ref_files = {r.resolve() for r in a.reference}
    files = []
    for f in a.inputs:
        files += (
            sorted(
                q
                for q in f.rglob("*")
                if q.suffix.lower() in (".pdf", ".csv") and q.is_file() and q.resolve() not in ref_files
            )
            if f.is_dir()
            else [f]
        )
    files = list(dict.fromkeys(f.resolve() for f in files))
    if not files:
        p.error("未找到可读取的 PDF 或 CSV")
    if any(q.suffix.lower() != ".csv" or q.resolve() not in {f.resolve() for f in files} for q in a.table):
        p.error("--table 必须指向输入中的 CSV")
    if a.confirm_prefix and a.tables_only:
        p.error("仅检查表格时不能请求前段重搜")
    pages = None
    if a.pages:
        pages = set()
        try:
            for part in a.pages.split(","):
                lo, sep, hi = part.partition("-")
                start_page, end_page = int(lo), int(hi if sep else lo)
                if not 1 <= start_page <= end_page <= 100000:
                    raise ValueError
                pages.update(range(start_page, end_page + 1))
        except ValueError:
            p.error("页码需为正整数或升序区间，例如 6,9-11")
    try:
        seeds = SEEDS + tuple(int(v) for v in (a.seeds or "").split(",") if v)
        if any(not 0 <= v < 2**32 for v in seeds):
            raise ValueError
    except ValueError:
        p.error("种子应为 0 至 4294967295 的整数")
    a.out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    bank = None if a.tables_only else Bank(seeds=seeds)
    report = scan(
        files,
        bank,
        pages,
        lambda s: print(s, file=sys.stderr),
        references=list(dict.fromkeys(r.resolve() for r in a.reference)),
        directions=directions,
        tables_only=a.tables_only,
        force_tables=a.table,
        confirm=a.confirm_prefix,
        statements=statements,
        project=a.project,
    )
    review.write_csv(report, a.out / "evidence.csv")
    report["options"] = dict(
        pages=sorted(pages) if pages else None,
        seeds=sorted(set(seeds)) if bank else [],
        forced_tables=[p.name for p in a.table],
    )
    report["seconds"] = round(time.monotonic() - start, 1)
    (a.out / "report.json").write_text(
        json.dumps(
            report, ensure_ascii=False, indent=1, default=lambda v: v.item() if hasattr(v, "item") else str(v)
        )
    )
    (a.out / "report.md").write_text(markdown(report))
    n = sum(len(d["findings"]) for d in report["documents"])
    checks = sum(len(d["checks"]) for d in report["documents"])
    errors = sum(bool(d["error"]) for d in report["documents"])
    print(
        f"{len(files)} 个输入，{len(a.reference)} 个对照，读取失败 {errors} 个。"
        f"随机流命中 {n} 条，其他提示 {checks} 条。报告：{a.out / 'report.md'}"
    )
    return 2 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
