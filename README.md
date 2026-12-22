# LEBS · 投稿前的最后一场考试

**Last Exam Before Submission** 在本地核查论文里的图、表和实验声明，列出疑点，生成一份能逐条复算的中文报告。可以当命令行用，也可以作为 Codex 和 Claude Code 的 [Skill](SKILL.md)。

| 查什么 | 能发现的疑点 |
|---|---|
| 曲线和散点 | 图上的“实验结果”与 `np.random.seed(42)` 这类固定种子的随机数逐点吻合 |
| 成绩表 | 平均分与各分项对不上；两行在每一列都相差同一个数，或完全相同 |
| 基线 | 引用的基线与原论文的数值不同，换回去后第一名是否改变 |
| 声明 | 正文写的提升幅度与表格不符，写的超参数与代码里的不符 |

2026 年 12 月，ETH Zürich SRI Lab 检查了 ICLR 2027 的 42,705 篇投稿，发现有论文把随机数生成器的输出画成了实验结果（[报告原文](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities)）。报告公开了方法和案例，没有公开检测代码。LEBS 按其中的描述独立实现了随机数检查，并增加了表格、基线和声明的核对。

## 快速开始

需要 Git 和 Python 3.10 以上，以下命令适用于 macOS 和 Linux。不需要模型密钥。

```bash
git clone https://github.com/tlysanhuo/last-exam-before-submission.git
cd last-exam-before-submission
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

**示例一：一条用随机数画出来的曲线。** [curve.csv](examples/curve.csv) 是一条平滑上升的曲线，加上种子 42 的随机噪声。

```bash
lebs examples/curve.csv -o out/curve
```

报告会指出噪声来自哪个生成器、哪个种子、从第几个随机数开始：

| 位置 | 证据档次 | 吻合的随机流 | 点数 | 相关系数 |
|---|---|---|---:|---:|
| reward | 完整重建 | np.random.default_rng(42) 的正态随机数，第 0 个起，未平滑 | 200 | 1.0000 |

**示例二：一张有五处疑点的成绩表。** 材料是合成的：[成绩表](examples/paper.csv)、[对照表](examples/reference.csv)、[声明清单](examples/claims.json)和[配置文件](examples/config.py)。

```bash
lebs examples/paper.csv --reference examples/reference.csv \
  --claims examples/claims.json --project examples --tables-only -o out/table
```

| 疑点 | 报告里的依据 |
|---|---|
| 平均分不对 | Variant 印的是 75.6，四项等权平均是 73.575 |
| 整行平移 | Variant 的四项都恰好比 Standard 高 1.5 |
| 基线变低 | Standard 的 Accuracy 在对照表里是 75.1，这里写成 73.2；换回去，第一名由 Variant 变为 Standard |
| 提升幅度不符 | 声明提升 3.5 个百分点，表内只差 1.5 |
| 超参数不符 | 声明 batch size 为 32，配置文件里是 16 |

## 检查自己的论文

```bash
lebs paper.pdf -o out/paper                    # 整篇论文
lebs paper.pdf --pages 6,9-11 -o out/pages     # 只查指定页
lebs papers/ -o out/batch                      # 目录下所有 PDF 和 CSV
lebs curves.csv -o out/curves                  # 第一列是步数，其余每列一条曲线
lebs scores.csv --reference prior.csv --direction 'Loss=min' -o out/compare
```

PDF 会同时检查图和表。CSV 的第一列标题是 Method、Model、方法、模型等名称时按成绩表读取，否则按曲线读取。

| 选项 | 作用 |
|---|---|
| `--reference 文件` | 对照用的 CSV 或 PDF，可重复 |
| `--direction 列名=max` 或 `=min` | 指标越大越好还是越小越好；表头带 ↑ 或 ↓ 时不用写 |
| `--tables-only` | 只查表格，跳过较慢的随机数搜索；输入的 CSV 都按成绩表读取 |
| `--table 文件` | 把指定的 CSV 当成绩表读取 |
| `--claims 文件` | 要核对的声明清单，[写法见此](references/review.md) |
| `--project 目录` | 声明清单引用的代码目录，只读取，不运行 |
| `--seeds 7777,31415` | 在默认种子之外追加 |
| `--confirm-prefix` | 对命中的曲线只用前 70% 再搜一次，看结果是否一致 |

输出目录必须是新目录，里面有三份文件：

- `report.md`：供阅读，写明每项检查实际覆盖了多少、跳过了什么。
- `report.json`：全部数值、输入文件哈希，以及每条随机数命中的复现代码。
- `evidence.csv`：疑点清单，便于分工复核。

有文件读取失败时，其余文件照常检查，命令返回 2。

## 作为 Skill 使用

仓库本身就是一个完整的 Skill，装到对应目录即可。目录名保持为 `lebs`。

```bash
# Claude Code
LEBS_DIR="$HOME/.claude/skills/lebs"
# Codex 用户改用：LEBS_DIR="$HOME/.agents/skills/lebs"

git clone https://github.com/tlysanhuo/last-exam-before-submission.git "$LEBS_DIR" &&
python3 -m venv "$LEBS_DIR/.venv" &&
"$LEBS_DIR/.venv/bin/python" -m pip install "$LEBS_DIR"
```

新开会话，附上论文，然后直接说要查什么。Claude Code 用 `/lebs`，Codex 用 `$lebs`：

> /lebs 检查这篇论文和对照表。先看哪些排名会因为基线变动而改变，给出页码和复算过程。

> /lebs 这篇还没投稿，请不要联网。检查平均分和曲线，并说明哪些内容没能核验。

命令行工具只在本地读取文件，不联网。作为 Skill 使用时，论文内容会经过 Codex 或 Claude Code，处理保密稿件前请先确认它们的数据政策。安装位置见 [Claude Code 文档](https://code.claude.com/docs/en/skills)和 [Codex 文档](https://developers.openai.com/codex/skills/)。

## 随机数疑点的分档

| 证据档次 | 含义 |
|---|---|
| 完整重建 | 用前 70% 的点拟合，后 30% 几乎分毫不差，换一个种子就对不上。散点则是每个坐标都吻合 |
| 随机流匹配 | 去掉趋势后的波动与随机数高度相关，但没有还原出完整公式 |
| 部分匹配 | 相关显著但不高，可能只有一部分点来自这串随机数 |
| 单轴吻合 | 散点只有一个坐标吻合，多半是为避免重叠加的绘图抖动 |

默认搜索 127 个常见种子（0 至 100，以及 123、1234、2020 至 2028、3407 等），覆盖 NumPy 的 `default_rng`、`RandomState` 和 Python 的 `random`。趋势拟合、平滑还原、判定阈值和表格规则见[检查方法](references/method.md)。

## 支持的输入

- **曲线和散点**：PDF 里的矢量图，或 CSV；每条至少 24 个点，横向间距均匀。
- **表格**：PDF 里能提取文字、带均值列的单行表头表格。其他表格抄成 CSV 即可检查。
- **代码**：Python 文件里的顶层常量。

## 验证情况

- **合成数据**：9 类曲线和 2 类散点全部命中，种子和起始位置正确；换成列表外的种子，多轮测试没有误报。表格、基线和声明核对也有对应测试。
- **ETH 报告的第一个案例**（arXiv:2610.17953v1 第 9 页，作者已公开更正）：24 条曲线全部命中，18 条细线与粗线之差被完整重建，全部指向 `default_rng(7)`。
- **另外 117 篇论文的 510 条曲线和散点序列**（早期版本，仅随机数检查）：2 篇命中，人工查看后都是正常的绘图抖动，现在归为“单轴吻合”。

运行测试：`python -m unittest discover tests`

## 引用与许可

方法背景：N. Mündler, J. Dekoninck, M. Vechev. [Numerical Irregularities in ICLR 2027 Submissions](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities). SRI Lab, ETH Zürich, 2026-12-18.

本项目采用 MIT 许可。依赖的 PyMuPDF 采用 AGPL 许可，再分发时请留意。
