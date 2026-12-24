<h1 align="center">
  <img src="docs/assets/lebs.svg" width="100%" alt="LEBS · Last Exam Before Submission，示例曲线用前 140 点拟合、后 60 点验证">
</h1>

<p align="center">
  <strong>投稿前的最后一场考试</strong><br>
  在本地核查论文图表、基线和实验声明，生成可逐项复算的中文报告。
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#报告示例">报告示例</a> ·
  <a href="#检查自己的论文">查论文</a> ·
  <a href="#安装-skill">Skill</a> ·
  <a href="#验证记录">验证记录</a>
</p>

## 快速开始

在 macOS 或 Linux 上用 **Git** 和 **Python 3.10+** 跑通页头的[示例曲线](examples/curve.csv)。本地核查无需模型密钥。

```bash
git clone https://github.com/tlysanhuo/last-exam-before-submission.git
cd last-exam-before-submission
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
lebs examples/curve.csv -o out/curve
```

打开 **`out/curve/report.md`** 查看结果。再次运行时，请用新的输出目录，例如 `-o out/curve-2`。

| 示例文件 | LEBS 会检查什么 |
| :--- | :--- |
| [`curve.csv`](examples/curve.csv) | **随机流**　曲线去掉趋势后的波动能否用固定种子的随机数重建？ |
| [`paper.csv`](examples/paper.csv) | **成绩表**　平均分能否复算？两行是否重复，或每列都相差同一个数？ |
| [`reference.csv`](examples/reference.csv) | **基线**　换回原论文的基线分数后，第一名会不会改变？ |
| [`claims.json`](examples/claims.json) | **声明**　提升幅度与表格是否一致？超参数与代码里的常量是否一致？ |

## 报告示例

### 01　找出曲线里的随机种子

示例中的 `reward` 有 200 个点。LEBS 先搜索候选随机流，再用前 140 个点拟合趋势与噪声幅度，检查余下 60 个点能否由同一公式预测。

| 序列 | 匹配结果 | 随机数生成器 | 起始位置 | 相关系数 |
| :--- | :--- | :--- | ---: | ---: |
| `reward` | **完整重建** | `np.random.default_rng(42)` | 0 | 1.0000 |

> **如何判断这条结果？** 这条曲线是为了演示而合成的。真实论文中，模拟实验、示意图和为避免散点重叠而加入的抖动都可能命中。先读图注，再对照原始数据和绘图代码。

### 02　核对一张会改变排名的成绩表

这份合成的[成绩表](examples/paper.csv)把 Standard 的 Accuracy 写成了 **73.2**。按[对照表](examples/reference.csv)改回 **75.1** 后，Standard 就超过了得分 **74.7** 的 Variant。

```bash
lebs examples/paper.csv --reference examples/reference.csv \
  --claims examples/claims.json --project examples \
  --tables-only -o out/table
```

| 核查项 | 稿件中的数值 | 复算或对照结果 |
| :--- | :--- | :--- |
| **基线排名** | Variant 第一 | **Standard 第一**，75.1 > 74.7 |
| 等权均值 | Variant 平均分 75.6 | 四项均值为 73.575 |
| 行间差值 | Variant 四项均高于 Standard | 四列的差值均为 +1.5 |
| 提升幅度 | Accuracy 提升 3.5 个百分点 | 74.7 − 73.2 = 1.5 个百分点 |
| 训练配置 | 批量大小为 32 | [配置文件](examples/config.py)中为 16 |

核查正文和代码时，先把要验证的句子、位置和数值写入[声明清单](examples/claims.json)，具体格式见[基线与声明核验](references/review.md)。

## 检查自己的论文

```bash
# 扫描整篇论文，或只检查指定页
lebs paper.pdf -o out/paper
lebs paper.pdf --pages 6,9-11 -o out/pages

# 批量检查目录中的 PDF 和 CSV
lebs papers/ -o out/batch

# 只用曲线前 70% 的点重新搜索，检查候选种子是否一致
lebs curves.csv --confirm-prefix -o out/curves

# 用原论文的成绩表核对基线，指定 Loss 越低越好
lebs scores.csv --reference prior.csv --direction 'Loss=min' -o out/compare
```

### 输出文件

| 文件 | 适合谁看 | 包含什么 |
| :--- | :--- | :--- |
| **`report.md`** | 作者与审稿人 | 中文报告、检查范围和跳过原因 |
| **`evidence.csv`** | 合作复核的团队 | 逐条疑点、对照位置、建议核查的材料 |
| **`report.json`** | 复算和自动化脚本 | 数值、输入文件哈希、随机流命中的复现代码 |

批量检查遇到无法读取的文件时，LEBS 会继续处理其余文件，最后返回退出码 `2`。请先确认报告里的检查范围，再解读结果。

<details>
<summary><strong>输入要求 · 矢量图、扫描件、成绩表和 Python 配置</strong></summary>

| 输入 | 要求与限制 |
| :--- | :--- |
| 曲线 | 矢量 PDF 或 CSV。每条曲线至少 24 点，等间距采样。CSV 第一列为步数，其余每列一条曲线。 |
| 散点 | PDF 中同组至少 24 个矢量标记。若同组点来自多个独立的簇，整组比对可能漏检。 |
| 图片和扫描件 | 无法直接提取位图中的曲线与散点。建议提供原始矢量 PDF 或绘图数据。 |
| PDF 表格 | 需能提取文字，有清晰的单行表头和均值列。复杂表格建议整理成 CSV。 |
| CSV 表格 | 第一列标题为 Method、Model、System、Algorithm、方法、模型或算法时自动识别。其他标题可用 `--table` 指定。 |
| Python 配置 | 仅静态读取指定文件中的顶层常量，不导入或执行被查项目。 |

</details>

<details>
<summary><strong>常用参数 · 页码、基线、随机种子和声明清单</strong></summary>

| 参数 | 用途 |
| :--- | :--- |
| `--pages 6,9-11` | 限定页码范围，同样作用于对照 PDF |
| `--reference 文件` | 添加对照 CSV 或 PDF，可重复指定 |
| `--direction 'Loss=min'` | 指定指标方向，支持 `min` 和 `max`。表头已有 ↑ 或 ↓ 时可省略 |
| `--tables-only` | 只检查表格和指定声明，跳过随机数搜索。所有输入 CSV 均按成绩表读取 |
| `--table 文件` | 将输入中的指定 CSV 按成绩表读取 |
| `--claims 文件` | 指定需要核对的 JSON 声明清单 |
| `--project 目录` | 指定声明清单引用的源码根目录 |
| `--seeds 7777,31415` | 在默认种子之外追加候选种子 |
| `--confirm-prefix` | 对命中曲线的前 70% 重新搜索，单独记录结果，不改变原有分档 |

完整用法可运行 `lebs --help` 查看。

</details>

<details>
<summary><strong>证据分档 · 完整重建、随机流匹配、部分匹配与单轴吻合</strong></summary>

| 报告用语 | 如何解读 |
| :--- | :--- |
| **完整重建** | 曲线的后段预测误差通过阈值，且更换种子后误差明显增大。散点需结合横、纵坐标的匹配结果解读。 |
| **随机流匹配** | 去掉趋势后的波动与候选随机流高度相关，尚未还原完整公式。 |
| **部分匹配** | 只有部分点或区间吻合，需回看对应位置。 |
| **单轴吻合** | 散点只有一个坐标轴吻合。先排查为避免点重叠而添加的抖动。 |

默认搜索 127 个种子，覆盖 NumPy 的 `default_rng`、`RandomState` 和 Python 的 `random`。候选由全序列搜索得出。判定阈值、平滑还原与表格规则见[检查方法](references/method.md)。

</details>

## 安装 Skill

把仓库安装到名为 `lebs` 的目录，安装后新开会话并附上论文。[查看 Skill 说明](SKILL.md)

<details>
<summary><strong>Codex 安装与调用</strong></summary>

```bash
LEBS_DIR="$HOME/.agents/skills/lebs"
git clone https://github.com/tlysanhuo/last-exam-before-submission.git "$LEBS_DIR" &&
python3 -m venv "$LEBS_DIR/.venv" &&
"$LEBS_DIR/.venv/bin/python" -m pip install "$LEBS_DIR"
```

> $lebs 检查这篇论文和对照表。哪些排名会因为基线变动而改变？请给出页码和复算过程。

[Codex Skills 文档](https://developers.openai.com/codex/skills/)

</details>

<details>
<summary><strong>Claude Code 安装与调用</strong></summary>

```bash
LEBS_DIR="$HOME/.claude/skills/lebs"
git clone https://github.com/tlysanhuo/last-exam-before-submission.git "$LEBS_DIR" &&
python3 -m venv "$LEBS_DIR/.venv" &&
"$LEBS_DIR/.venv/bin/python" -m pip install "$LEBS_DIR"
```

> /lebs 这篇稿件尚未公开，请不要联网。检查平均分和曲线，并说明哪些内容没能核验。

[Claude Code Skills 文档](https://code.claude.com/docs/en/skills)

</details>

**保密稿件**建议优先使用本地命令行。作为 Skill 使用时，论文内容会经过相应的模型服务，请先确认服务的数据政策。

## 验证记录

| 样例 | 检查结果 |
| :--- | :--- |
| 仓库合成样例 | 9 类曲线、2 类散点命中预期种子和起点。另有表格、基线及声明核验测试。 |
| [Agent-Reflex v1 · 第 9 页](https://arxiv.org/pdf/2610.17953v1#page=9) | 24 条曲线均命中种子 7，18 组细线与粗线的差值达到完整重建。作者已公开更正材料。 |
| [ToolSpace v1 · 图 8](https://arxiv.org/pdf/2611.05036v1#page=14) | 当前公开版未检出。**开发版**增加分段比对后重建了 2,031 个散点，对应种子 7、11、23、42。该预印本已撤回。 |

<details>
<summary><strong>更多样本、漏检与误报记录</strong></summary>

- **合成负对照**　把随机种子换为候选列表之外的值，多轮测试未出现误报。
- **ETH 报告其他案例（开发版）**　另找到 10 篇可访问的 arXiv 论文。8 篇涉及随机数，其中 5 篇命中 ETH 公布的种子，1 篇只匹配到一小段，2 篇漏检。另 2 篇需要跨论文对照。
- **随机抽取的 30 篇论文（开发版）**　共 616 条序列，2 篇触发提示。一篇涉及示意图与防重叠抖动，另一篇把架构图中的装饰圆点误判为散点。
- **早期版本的 117 篇论文**　仅运行随机数检查，共 510 条序列，2 篇命中。人工判断均为正常绘图抖动，现归为单轴吻合。

这些结果来自不同样本与版本，不能直接用来估算总体误报率。

</details>

在仓库根目录运行测试。

```bash
python -m unittest discover tests
```

## 方法与许可

ETH Zürich SRI Lab 在检查 ICLR 2027 的 42,705 篇投稿时发现，部分实验图中的数值可以用随机数生成器重建。LEBS 依据公开的方法描述独立实现了随机流检查，并增加了成绩表、基线和实验声明核验。

> N. Mündler, J. Dekoninck, M. Vechev. [Numerical Irregularities in ICLR 2027 Submissions](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities). SRI Lab, ETH Zürich, 2026-12-18.

本项目采用 [MIT 许可](LICENSE)。依赖的 PyMuPDF 采用 AGPL 许可，再分发时请留意。

<p align="center">
  <a href="references/method.md">检查方法</a> ·
  <a href="references/review.md">基线与声明核验</a> ·
  <a href="SKILL.md">Skill 说明</a> ·
  <a href="#快速开始">回到快速开始 ↑</a>
</p>
