# 统计分析与结果解读报告

案例：`demo-synthetic-stats-001`

> 数字由 `results.json` 同源生成；所有区间为 95% 区间，显著性阈值为 0.05。描述与关联结果不作因果推断。

## 数据表：measurements.csv

### 数据口径

- 原始行数：86；纳入行数：84；精确重复剔除：2；主键重复剔除：0。
- 缺失/未检出/低于检出限不填补；异常值仅标记不剔除（5 条）。
- 分组字段：`GROUP`；结局字段：`None`。

### 逐字段质量

| 字段 | 有效/合法 | 录入缺失 | 未检测 | 低于检出限 | 非法数值 | 不可用率 |
|---|---:|---:|---:|---:|---:|---:|
| SAMPLE_ID | 84 | 0 | 0 | 0 | 0 | 0.00% |
| GROUP | 84 | 0 | 0 | 0 | 0 | 0.00% |
| X1 | 83 | 1 | 0 | 0 | 0 | 1.19% |
| X2 | 82 | 0 | 1 | 1 | 0 | 2.38% |

### 描述统计

| 字段 | n | 均值 (95%CI) | 样本SD | 中位数 [Q1,Q3] | min～max | 单位 |
|---|---:|---|---:|---|---|---|
| X1 | 83 | 1.2505 [0.73703, 1.7639] | 2.3514 | 0.8353 [0.31445, 1.8887] | -1.02～20 | mg/L |
| X2 | 82 | 2.638 [2.2952, 2.9809] | 1.5603 | 2.2705 [1.7386, 3.3234] | 0.59～8.0729 | μg/mL |

### 推断统计、效应量与解释

#### X1
- 主检验：`Kruskal-Wallis`，结果：`{"method": "Kruskal-Wallis", "statistic_h": 47.40987999158397, "df": 2, "p": 5.0707869734362007e-11, "p_holm_across_features": 1.0141573946872401e-10}`。
- 方法选择：`min group n<30 and at least one Shapiro–Wilk p<alpha -> Kruskal–Wallis`。
- 效应量：`{"name": "epsilon_squared", "estimate": 0.5676234998947997, "lower": 0.3838428286816594, "upper": 0.7159428459606434, "level": 0.95, "method": "percentile_group_bootstrap", "bootstrap_B": 400, "bootstrap_seed": 20261222, "negative_values_truncated_to_zero": true}`。
- 事后比较：`Dunn_with_Holm`，共 3 对；每对包含校正后 p 值及相应的差值或效应量区间。

| 对比 | 校正后 p | 差值或效应量（95%CI） |
|---|---:|---|
| A vs B | 0.000768 | rank-biserial -0.71958 [-1, -0.4116] |
| A vs C | 1.73e-11 | rank-biserial -0.91534 [-1, -0.60737] |
| B vs C | 0.000768 | rank-biserial -0.67985 [-0.98496, -0.37473] |

- 解释：X1：Kruskal-Wallis，p=5.071e-11；跨字段 Holm p=1.014e-10，epsilon_squared=0.5676（95%CI 0.3838～0.7159，percentile_group_bootstrap）；统计上差异有统计学意义（α=0.05）。关联结果不作因果解释；区间反映估计不确定性，不是个体观测范围。

#### X2
- 主检验：`Kruskal-Wallis`，结果：`{"method": "Kruskal-Wallis", "statistic_h": 18.11376677979672, "df": 2, "p": 0.00011658576332704252, "p_holm_across_features": 0.00011658576332704252}`。
- 方法选择：`min group n<30 and at least one Shapiro–Wilk p<alpha -> Kruskal–Wallis`。
- 效应量：`{"name": "epsilon_squared", "estimate": 0.2039717313898319, "lower": 0.0982453805388484, "upper": 0.381168256881388, "level": 0.95, "method": "percentile_group_bootstrap", "bootstrap_B": 400, "bootstrap_seed": 20261222, "negative_values_truncated_to_zero": true}`。
- 事后比较：`Dunn_with_Holm`，共 3 对；每对包含校正后 p 值及相应的差值或效应量区间。

| 对比 | 校正后 p | 差值或效应量（95%CI） |
|---|---:|---|
| A vs B | 0.01893 | rank-biserial -0.4011 [-0.71213, -0.090068] |
| A vs C | 7.009e-05 | rank-biserial -0.67857 [-0.9896, -0.36754] |
| B vs C | 0.09561 | rank-biserial -0.25 [-0.55512, 0.055117] |

- 解释：X2：Kruskal-Wallis，p=0.0001166；跨字段 Holm p=0.0001166，epsilon_squared=0.204（95%CI 0.09825～0.3812，percentile_group_bootstrap）；统计上差异有统计学意义（α=0.05）。关联结果不作因果解释；区间反映估计不确定性，不是个体观测范围。

### 结果解释（与计算结果同源）

- 数据口径：原始 86 行，纳入 84 行；精确重复 2 行、主键重复 0 行已记录；缺失不填补，5 条异常仅标记并保留。
- X1：Kruskal-Wallis，p=5.071e-11；跨字段 Holm p=1.014e-10，epsilon_squared=0.5676（95%CI 0.3838～0.7159，percentile_group_bootstrap）；统计上差异有统计学意义（α=0.05）。关联结果不作因果解释；区间反映估计不确定性，不是个体观测范围。
- X2：Kruskal-Wallis，p=0.0001166；跨字段 Holm p=0.0001166，epsilon_squared=0.204（95%CI 0.09825～0.3812，percentile_group_bootstrap）；统计上差异有统计学意义（α=0.05）。关联结果不作因果解释；区间反映估计不确定性，不是个体观测范围。

## 复现与限制

- 原始输入快照、清洗记录、运行日志、分析代码与结果文件均随结果保存。
- 缺失与异常口径见各表 cleaning 字段；不能把缺失当作 0，也不能把均值区间当作个体取值范围。
- p<0.05 仅表示在当前模型与假设下与零假设不相容，不等于证明有效或具有实际重要性；应结合效应量、区间与研究背景判断。
