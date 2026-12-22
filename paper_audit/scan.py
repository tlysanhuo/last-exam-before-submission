"""Scan PDFs or CSV files and write report.json and report.md."""
import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import __version__
from .evidence import THRESHOLD, TIERS, grade, replay
from .extract import page_series
from .streams import SEEDS, Bank, continuation, search

FILTERS = {"none": "未平滑", "cumsum": "逐步累加", "ema": "指数滑动平均", "even": "隔一取一（偶数位）",
           "odd": "隔一取一（奇数位）"}


def read_pdf(path, pages=None):
    import pymupdf
    series, notes, read = [], [], 0
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密")
        for k in range(len(doc)):
            if pages and k + 1 not in pages:
                continue
            found, why = page_series(doc[k])
            read += 1
            for s in found:
                s["page"] = k + 1
            series += found
            notes += [f"第 {k + 1} 页：{w}" for w in why]
    return series, notes, read


def read_csv(path):
    """First column is the step. Every other numeric column is one curve."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    head, data = rows[0], np.array([[float(c) for c in r] for r in rows[1:] if r], float)
    series = [dict(label=head[k], mode="curve", y=data[:, k], x=None, page=None, box=None)
              for k in range(1, data.shape[1])]
    return series, [], 0


def scan(files, bank, pages=None, progress=lambda s: None):
    docs, total = [], 0
    for f in map(Path, files):
        doc = dict(file=f.name, sha256="", pages_read=0, series=0, findings=[], notes=[], error=None)
        docs.append(doc)
        try:
            doc["sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
            doc["_series"], doc["notes"], doc["pages_read"] = (
                read_csv(f) if f.suffix.lower() == ".csv" else read_pdf(f, pages))
        except Exception as e:
            doc["error"], doc["_series"] = repr(e)[:200], []
        doc["series"] = len(doc["_series"])
        total += doc["series"]
    done = 0
    for doc in docs:
        hits, series = {}, doc.pop("_series")
        for k, s in enumerate(series):
            done += 1
            progress(f"{done}/{total}  {doc['file']}  {s['label']}")
            raw = search(bank, s["y"], x=s["x"], mode=s["mode"], series=total)
            hit = grade(bank, s["y"], raw)
            if hit:
                hits[k] = hit, s
            pair = s.get("x_of")                      # y axis of a scatter whose x matched a stream
            if hit is None and pair in hits and hits[pair][0]["mode"] == "points":
                hit = grade(bank, s["y"], continuation(bank, hits[pair][0], s["y"], s["x"], series=total))
                if hit:
                    hits[k] = hit, s
        for k, s in enumerate(series):                # a scatter with only one matching axis
            other = s.get("x_of")
            if other is not None and (k in hits) != (other in hits):
                hits[k if k in hits else other][0]["tier"] = "axis"
        for hit, s in hits.values():
            doc["findings"].append(dict(page=s["page"], series=s["label"], box=s["box"], **hit, replay=replay(hit)))
        doc["findings"].sort(key=lambda h: (list(TIERS).index(h["tier"]), h["log10_p"]))
    return dict(tool=f"paper-audit {__version__}", numpy=np.__version__, seeds=len(set(k[1] for k in bank.keys)),
                streams=len(bank.keys), draws_per_stream=bank.length, threshold_log10_p=THRESHOLD,
                series_searched=total, documents=docs)


def describe(h):
    kind, dist = h["family"].split(".")
    name = {"default_rng": "np.random.default_rng", "RandomState": "np.random.seed / RandomState",
            "random": "random.seed"}[kind]
    filt = FILTERS.get(h["filter"]) or f"{h['filter'][2:]} 点滑动平均"
    if h["filter"] == "ema":
        filt += f"（权重 {h['weight']:.3f}）"
    text = f"{name}({h['seed']}) 的{'正态' if dist == 'normal' else '均匀'}随机数，第 {h['offset']} 个起，{filt}"
    if h.get("after"):
        text += f"，紧接在横坐标用掉的 {h['after'][1]} 个随机数之后"
    return text


def markdown(report):
    out = ["# 随机数吻合筛查报告", "",
           f"{report['tool']} · 比对 {report['streams']} 条随机流（{report['seeds']} 个种子，每条前 "
           f"{report['draws_per_stream']} 个随机数）· 共检查 {report['series_searched']} 条序列", "",
           "**命中只说明图上的数字与某条随机流吻合，不说明原因。** 声明过的模拟、示意图和绘图抖动都会命中，"
           "需要对照图注和正文人工判断。未命中也不代表数据真实：位图、冷门种子、手工输入的数字都查不出来。", ""]
    for d in report["documents"]:
        out += [f"## {d['file']}", ""]
        if d["error"]:
            out += [f"读取失败：{d['error']}", ""]
            continue
        where = f"读取 {d['pages_read']} 页，" if d["pages_read"] else ""
        out += [f"{where}检查 {d['series']} 条序列，命中 {len(d['findings'])} 条。", ""]
        if d["findings"]:
            out += ["| 位置 | 证据档次 | 吻合的随机流 | 点数 | 相关系数 | 偶然概率 | 留出段误差 | 换种子对照 |",
                    "|---|---|---|---:|---:|---:|---:|---:|"]
        for h in d["findings"]:
            fit = h.get("fit") or {}
            where = (f"第 {h['page']} 页 " if h["page"] else "") + h["series"]
            checked = f"{fit['relative_error']:.2g} 倍噪声 | 差 {fit['control_ratio']:.3g} 倍 |" if fit else "— | — |"
            out.append(f"| {where} | {TIERS[h['tier']]} | {describe(h)} | {h['points']} | {h['r']:.4f} | "
                       f"10^{h['log10_p']:.0f} | {checked}")
        out += [""] + [f"- {n}" for n in d["notes"]] + ([""] if d["notes"] else [])
    out += ["## 怎么读这份报告", "",
            "- **完整重建**：用前 70% 的点定出趋势和噪声后，后 30% 的点全部被预测出来，误差在坐标舍入范围内；"
            "散点则是每个坐标都与随机数逐点对应。",
            "- **随机流匹配**：去掉趋势后的波动与随机流高度相关，但没有还原出完整的生成公式。",
            "- **部分匹配**：相关显著但不高，可能只有一部分点来自该随机流。",
            "- **单轴吻合**：散点只有一个坐标与随机流吻合。分类图为避免重叠加的随机抖动就是这样，通常没有问题；"
            "需要确认吻合的那个轴不是数据轴。",
            f"- 只报告经搜索次数校正后偶然出现的概率低于 10^{THRESHOLD:g} 的吻合。", ""]
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(prog="paper-audit", description="筛查论文图表中与带种子随机数吻合的曲线和散点")
    p.add_argument("inputs", nargs="+", type=Path, help="PDF、CSV 或包含它们的目录")
    p.add_argument("-o", "--out", type=Path, required=True, help="输出目录，必须是新目录")
    p.add_argument("--pages", help="只查这些页，例如 6,9-11")
    p.add_argument("--seeds", help="额外种子，逗号分隔")
    a = p.parse_args(argv)
    files = []
    for f in a.inputs:
        files += sorted(q for q in f.rglob("*") if q.suffix.lower() in (".pdf", ".csv")) if f.is_dir() else [f]
    pages = None
    if a.pages:
        pages = set()
        for part in a.pages.split(","):
            lo, _, hi = part.partition("-")
            pages |= set(range(int(lo), int(hi or lo) + 1))
    a.out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    bank = Bank(seeds=SEEDS + tuple(int(s) for s in (a.seeds or "").split(",") if s))
    report = scan(files, bank, pages, lambda s: print(s, file=sys.stderr))
    report["seconds"] = round(time.monotonic() - start, 1)
    (a.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1,
                                                  default=lambda v: v.item() if hasattr(v, "item") else str(v)))
    (a.out / "report.md").write_text(markdown(report))
    n = sum(len(d["findings"]) for d in report["documents"])
    print(f"{len(files)} 个文件，{report['series_searched']} 条序列，命中 {n} 条。报告：{a.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
