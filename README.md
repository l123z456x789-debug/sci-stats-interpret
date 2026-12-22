# sci-stats-interpret：统计分析与结果解读 Skill

面向科研表格与 SQLite 数据的可复用 Skill。核心原则是：**设计先于检验、估计与区间先于口号、每个数字可复算**。本包不是预制作答；正式统计结果由平台 Agent 在案例数据上实际运行生成。

## 文件分工

| 路径 | 内容 |
|---|---|
| `SKILL.md` | 触发说明、不可违反规则、方法选择表、执行协议、预算与异常处置、交付自查 |
| `resources/stat_analysis.py` | 主流水线：`inspect` / `run` / `check` / `db` / `version`；导入、清洗、分析、图表、报告、合同装配 |
| `resources/inference.py` | 统计计算：描述统计、独立/配对/多组检验、相关、简单与多元 OLS、效应量及 95%CI |
| `resources/method_rules.yaml` | 可外置的统计口径与阈值模板 |
| `resources/report_template.md` | 同源报告模板与解释规范 |
| `resources/failure_cases.md` | 实际失败、独立对拍、修正方法与防回归证据 |
| `tests/selfcheck.py` | 可复跑统计自检（非平台正式测试） |
| `example/` | 固定种子合成最小示例与明确标注的示意输出 |
| `SUBMISSION.md` | 好任务、好作品、好效果说明 |

## 环境与依赖

- Python 3.9+；numpy、scipy 必需，matplotlib 用于图表。
- 题目资源已声明 `scientific-python` 与 `SQLite`，故不在包内捆绑第三方库；本地开发验证版本为 Python 3.12.14、numpy 2.5.3、scipy 1.18.1、matplotlib 3.11.2。
- 平台路径：输入 `/input/case.json` 与 `/input/task.md`，工作目录 `/app/work`，输出 `/app/output`，Skill 挂载 `/skills/weekly-skill`。

## 一次完整调用

```bash
# 读完 case.json/task.md 后，一次生成全部默认工件并做一致性重算
python3 /skills/weekly-skill/resources/stat_analysis.py

# 其他目录/本地复跑使用显式接口
python3 resources/stat_analysis.py run /path/case.json /path/work --outdir /path/output
python3 resources/stat_analysis.py check /path/output  # 仅修改输出后需重查

# 只读数据库查询（工单要求时）
python3 /skills/weekly-skill/resources/stat_analysis.py db /input/<数据库> "<SELECT/WITH/PRAGMA SQL>"
```

## 输入

案例 JSON 可提供：材料路径（CSV/TSV/文本表/SQLite）、内嵌或独立 JSON/CSV 数据字典（字段类型、单位、主键、分组、结局、别名）、QC/分析规则、工单和 `output_contract`。脚本会扫描 `/input` 中的实际材料与 dictionary/schema/fields 命名元数据；字典纳入哈希和快照但不作为观测表分析。未知结构由 Agent 按 SKILL.md 适配，不能凭文件名猜科学含义。

默认清洗口径：

- 缺失、未检出、低于检出限、非法值不作 0；不自动填补。
- 规范化整行重复保留首行；真实主键存在时才处理近似重复。
- 异常仅标记不剔除；只有工单明确授权时才改变这一口径。
- 内容相同的跨格式来源只分析一次，元信息表与无字典字段重叠表记录性跳过。

## 输出

`result.json`（`case_id` + 原合同全部字段，字段同时置于顶层与 `output_contract` 映射 + 状态/来源/不确定性/变更记录/一致性检查）、`results.json`（单一事实源）、`report.md`（含事后比较数值）、`cleaned/`、`raw/`（含输入哈希）、`code/`（实际运行脚本及哈希）、`charts/`（运行时生成）、`change_records.json`、`run_log.json`。

## 方法与边界

- 两组：Student/Welch t 或 Mann–Whitney；Hedges g 或秩双列相关及区间。
- 多组：ANOVA/Tukey、Welch/Games–Howell 或 Kruskal–Wallis/Dunn–Holm；$\eta^2$ 非中心 F 区间或 $\epsilon^2$ 固定种子 bootstrap 区间。
- 配对：库提供 paired t/Wilcoxon 与 Cohen dz 区间；没有配对键不得臆配。
- 相关：Pearson/Spearman 与 Fisher z 区间；连续结局另给探索性 OLS，多元模型仅在工单要求时建立。
- 不作因果夸大，不把 p 值当效应大小，不把置信区间当个体范围。复杂重复测量、生存分析等超出边界时应明确说明。

## 验证与维护

- `python3 tests/selfcheck.py`：主方法选择、效应量区间、配对、相关、OLS 的断言自检。
- 本机另用 statsmodels 0.15.0 对拍 Welch ANOVA、Games–Howell 和 OLS；Games–Howell 公式曾据此修正后复测一致。
- 真实 UCI 验证：Iris 150 行原始记录经完全重复处理后为 147 行、4 个数值特征；Wine 178 行、13 个数值特征；均正确识别分组并生成 ANOVA/Welch 路径。重复运行不会读入派生表。 [UCI Iris](https://archive.ics.uci.edu/dataset/53/iris) [UCI Wine](https://archive.ics.uci.edu/dataset/109/wine)
- Concrete 1030 行经完全重复处理后为 1005 行，正确识别连续结局 `strength`，完成 8 个预测变量的相关、简单 OLS 与多元 OLS。 [Concrete CSV mirror](https://raw.githubusercontent.com/stedy/Machine-Learning-with-R-datasets/master/concrete.csv)
- v1.1 对 `norm_text`、`parse_number`、`classify` 做有界缓存，分组构造改为单遍扫描；两份 Python 源码经 AST 语义保持压缩，从 79,960 bytes/1,681 行降至 65,947 bytes/1,313 行，压缩前后示例与 Wine 的 `results.json` 逐值相等。
- 修改统计方法时必须同步更新 SKILL.md、方法模板、自检与示例；不得只改报告文字。
