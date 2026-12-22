# Last Exam Before Submission

**LEBS · 投稿前的最后一场考试**

A local paper-auditing CLI and [Agent Skill](SKILL.md) for Codex and Claude Code. Check plots, scores, baseline rankings and experiment settings. Reports are in Chinese.

用一张成绩表就能试跑。示例论文写着“准确率高 3.5 个百分点”，表内两行相减只有 1.5。再把基线换回对照表的数值，第一名也变了。LEBS 把原始数字、计算条件与待核项写进同一份报告。

**输出是供人复查的证据。** 公开披露的模拟、图表抖动、加权方式和重跑条件都可能解释差异。未命中也不能证明数据真实。CLI 在本地处理材料，Agent 的公开检索能力取决于宿主环境。

## 安装为 Skill

仓库根目录就是一个完整的 Skill。选择下列一种安装路径，目录名保持为 `lebs`。已有同名目录时先检查本地修改。以下命令适用于 macOS 和 Linux，需 Git、Python 3.10 或以上版本，推荐 Python 3.12。

```bash
# Codex
LEBS_DIR="$HOME/.agents/skills/lebs"
# Claude Code 用户将上一行替换为 LEBS_DIR="$HOME/.claude/skills/lebs"

git clone https://github.com/tlysanhuo/last-exam-before-submission.git "$LEBS_DIR" &&
python3 -m venv "$LEBS_DIR/.venv" &&
"$LEBS_DIR/.venv/bin/python" -m pip install "$LEBS_DIR"
```

新开会话并附上论文。Codex 可用 `$lebs`，Claude Code 可用 `/lebs`。例如：

> $lebs 检查我附的论文和对照表。先看哪些排名会因基线变动而改变，给出页码、复算和替代解释。

> /lebs 请在本地核查当前未投稿的论文，不联网。检查关键均值和图表，明确哪些项目未能核验。

技能入口见 [SKILL.md](SKILL.md)。安装位置见 [Codex 文档](https://developers.openai.com/codex/skills/) 和 [Claude Code 文档](https://code.claude.com/docs/en/skills)。处理保密稿件前应确认宿主的数据处理权限。

## 单独使用命令行

不需要 Agent 或模型密钥。已按上文安装时，在终端执行 `source "$LEBS_DIR/.venv/bin/activate"` 和 `cd "$LEBS_DIR"` 即可跳到示例。只安装 CLI 时运行以下命令。

```bash
git clone https://github.com/tlysanhuo/last-exam-before-submission.git
cd last-exam-before-submission
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
lebs --help
```

```bash
lebs paper.pdf -o out/paper            # 一篇论文
lebs paper.pdf --pages 6,9 -o out/p9   # 只查指定页
lebs papers/ -o out/batch              # 目录下所有 PDF 和 CSV
lebs curves.csv -o out/mine            # 第一列是步号，其余每列一条曲线
```

兼容原命令 `paper-audit`。输出目录必须是新目录。打开 `report.md` 查看各规则的覆盖范围及待核项目。`report.json` 包含输入哈希、选项、每条随机流命中的复现代码与表格数值。`evidence.csv` 便于分发复核任务。读取失败的文件在报告中单列，其他文件仍会处理，进程最终返回 2。未执行、未核验与已执行但未发现差异分开记录。

## 试跑一份含五处疑点的合成示例

在仓库根目录运行。示例材料均为合成数据，可直接打开 [成绩表](examples/paper.csv)、[对照表](examples/reference.csv) 和 [主张清单](examples/claims.json)。

```bash
paper-audit examples/paper.csv --reference examples/reference.csv \
  --tables-only --claims examples/claims.json --project examples -o out/my-first-review
```

- 表内 Variant 的四项数值比 Standard 各高 1.5，等权均值 73.575，印刷值为 75.6。另一行 72.075 显示为 72.1 在舍入范围内。
- 对照表的列顺序不同。按名称对齐后，若把 Standard 的 Accuracy 从 73.2 换回 75.1，第一名从 Variant 变为 Standard。确认版本和评测设置一致后，才有理由使用这项比较。
- 清单中的提升幅度 3.5 与表内差值 1.5 不符。配置文件里 batch_size 的字面量为 16，清单声明 32。静态检查不能确定实际生效值。

## 表格、对照与指定主张

```bash
paper-audit paper.pdf --pages 14 --tables-only -o out/table
paper-audit scores.csv --reference prior.csv --direction 'Loss=min' -o out/compare
paper-audit paper.pdf --confirm-prefix -o out/curves
```

1. **成绩表输入**。CSV 第一列标题为 Method、Model、System、Algorithm、方法、模型或算法时自动识别，其他 CSV 默认按曲线读取。非标准标题可用 `--tables-only` 将所有输入 CSV 当成绩表，或指定 `paper-audit data.csv --table data.csv -o out/custom`。每个 Avg、Mean、Average、均值或平均值列汇总前一组数字。请把参数量等无关列移出组。带缺测、混合单位、非纯数字的行会跳过。
2. **PDF 分组**。按均值列的位置和相邻表头切分，检查列对齐和其他行是否支持该分组。PDF 坐标从左上角计，单位为 pt。只支持能提取文字且有清晰均值列的表格。多行表头、跨页、多栏、加权均值会误报或漏报。可另附人工核对过的 CSV。若整张表的均值都错，缺少推断分组的依据，也可能被跳过。
3. **对照规则**。均值容差取报告值的半个末位单位加各分项半个末位单位的均值。行间比对至少需要四项，检查不同方法的固定差值与逐项相同。`--reference` 可重复指定本地 CSV 或 PDF，仅用于对照，页码筛选也作用于对照 PDF。要求方法名及整组列名能唯一对齐。逐个替换超出舍入容差的基线值，按表头 ↑、↓ 或 `--direction 列名=max|min` 核对第一名和并列。缺少方向、方向冲突或表内缺行时不作排名判断。
4. **主张清单**。由复核人摘录原文、填写页码和唯一的输入文件名，程序不自动验证摘录。gain 的 points 使用原表单位，表内写 0.8 到 0.9 时填 0.1。若写 80 到 90 则填 10。relative_percent 以正基线为分母。使用字符串保留末尾零。setting 仅核对 `--project` 下指定 Python 文件的单一顶层常量赋值，不导入或运行被查项目。重复定义、动态表达式和无法对齐的记录标为未核验。
5. **随机流复核**。`--confirm-prefix` 对命中的曲线只取前 70% 重新搜索，记录是否仍选中同一生成器、种子、起点与滤波类型。前段重搜与全序列筛查共享数据，这不是独立盲测。该选项增加计算量，不改变原始分档。

## 曲线与散点的四档证据

| 档次 | 含义 |
|---|---|
| 完整重建 | 全序列搜索候选后，前 70% 拟合，后 30% 误差低于噪声标准差的 2%，各点偏差均不超过该尺度的 10%，换种子误差超过 20 倍。散点按未解释比例判定 |
| 随机流匹配 | 去掉趋势后的波动与随机流高度相关，但没有还原出完整的生成公式 |
| 部分匹配 | 相关显著但不高，可能只有一部分点来自该随机流 |
| 单轴吻合 | 散点只有一个坐标吻合。分类图为避免重叠加的随机抖动就是这样，通常没有问题 |

随机流筛查的阈值为校正后 log10 分值不高于 −3。该值使用近似统计假设，不等同于实际误报率或个人造假概率。

## 随机流检查范围

- **输入**：PDF 里的矢量折线和散点标记，或 CSV。
- **随机数**：NumPy 的 `default_rng`、`RandomState`（即 `np.random.seed`）和 Python 的 `random`，正态与均匀分布。
- **种子**：0 至 100，加上 26 个常见取值（123、1234、2020 至 2028、3407 等）。`--seeds` 可追加。
- **起始位置**：每条随机流的前 4,096 个随机数内的任意位置。
- **趋势**：不需要事先知道。平滑趋势（指数饱和、逻辑斯蒂、多项式）和最多两处转折的分段线性趋势会被自动去除。
- **噪声处理**：原始噪声、指数滑动平均（权重自动估计）、一阶自回归、3 至 9 点滑动平均、累加成随机游走、幅度随时间衰减。
- **多次运行**：同色曲线两两相减后再查，用来发现“细线等于粗线加噪声”的假重复实验。
- **散点**：横坐标命中后，接着检查同一个生成器随后的输出能否解释纵坐标。

## 随机流检查方法

1. **提取**。从 PDF 取出折线顶点和标记中心，保留绘制顺序。
2. **去趋势**。曲线写成“趋势 + 幅度 × 滤波后的噪声”。先在观测一侧把滤波还原（差分，或对指数滑动平均取 `y[i] − w·y[i−1]`），再投影掉一组平滑基函数。
3. **搜索**。用快速傅里叶变换把剩下的波动与每条随机流的每个起始位置做相关。
4. **校正**。对最好的候选精确计算偏相关。根据自相关近似估计有效自由度，按尝试过的窗口总数和本次检查的序列总数校正。
5. **分档**。对命中的曲线拟合完整的生成公式，在后 30% 上做外推检查，并换种子做对照。

## 验证

合成测试（`python -m unittest discover tests`）覆盖表格分组、基线替换、声明与静态配置、前段重搜和以下随机流场景。

- 按 ETH 报告描述的配方生成 9 类曲线和 2 类散点，全部命中并报出正确的种子和起始位置。
- 把同样的配方换成不在列表里的种子，重复多轮，没有误报。
- 改动一个点后，不再判为完整重建。

早期随机流算法在真实 PDF 上的测试（仅针对随机流检查）：

- ETH 报告的第一个案例（arXiv:2610.17953v1 第 9 页，作者已公开更正）：24 条曲线全部命中，其中 18 条细线与粗线之差被完整重建，全部指向 `default_rng(7)` 的连续区块。
- 另外 117 篇论文的 510 条序列：2 篇命中，人工查看后都是分类图上的随机抖动，属于良性情况，现在标为“单轴吻合”。

这些数字来自小样本，不能当作漏报率和误报率。更大规模的验证还没有做。

## 查不出来的情况

- 位图（PNG、JPEG）里的曲线。
- 列表之外的种子或生成器（PyTorch、R、MATLAB），以及没有设种子的随机数。
- 来源不明但内部自洽的手工数字，以及未公开的失败实验。
- 被绘图库简化过、横向间距不均匀的折线（报告会注明已跳过）。
- 少于 24 个点的序列。

**未命中不代表数据真实。**

## 使用时请注意

- 结论要回到原文核对：图注是否说明是示意图或模拟，正文是否把它当作实验结果。
- 发现问题后，先联系作者或会议，给对方解释的机会。
- 依赖的 PyMuPDF 采用 AGPL 许可，再分发时请留意。

## 方法背景

随机数筛查受以下公开报告启发。项目独立实现了随机流搜索和证据核对。

N. Mündler, J. Dekoninck, M. Vechev. [Numerical Irregularities in ICLR 2027 Submissions](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities). SRI Lab, ETH Zürich, 2026-12-18.

## 许可

MIT
