# 作品说明：sci-stats-interpret（统计分析与结果解读）

## 好任务

科研统计的失败常不在计算速度，而在口径：缺失被当成 0、重复放大样本量、三组误用两样本 t、正态性与方差齐性无人检查、报告只有 p 值而没有效应量和区间，最后用“证明有效”替代对不确定性的判断。此类错误会沿导入、清洗、检验和报告一路传播，使形式正确的图和表承载错误结论。

本作品聚焦一个可检查的问题：**如何把带缺失、异常和重复的科研数据，按研究设计转化为可复核的描述统计、推断统计、效应量、置信区间与克制解释**。适用于独立/配对两组、多组比较、相关及工单要求的线性回归；不处理实验设计、样本量估算、复杂重复测量或论文写作，不把观察性关联包装成因果。

## 好作品

`SKILL.md` 先约束设计与解释，再规定计算步骤：先读数据字典、单位和工单；区分独立/配对与组数；缺失不作 0、近似重复需真实主键、异常默认只标记；按预定规则选择 Student/Welch、Mann–Whitney、ANOVA/Tukey、Welch/Games–Howell 或 Kruskal–Wallis/Dunn–Holm；主结论必须带方向、效应量、95%CI 和限制。

两条脚本承担可复跑计算：

- `resources/stat_analysis.py` 负责材料盘点、编码与分隔符识别、SQLite 读取、跨源等价判断、字段对齐、缺失分类、重复处理、异常标记、统计编排、图表、同源报告和 output_contract 装配。
- `resources/inference.py` 负责统计数值：描述统计及均值 t 区间、独立/配对/多组检验、Pearson/Spearman 与 Fisher z 区间、简单/多元 OLS、Hedges g、秩双列相关、Cohen dz、ANOVA $\eta^2$ 非中心 F 区间和 Kruskal–Wallis $\epsilon^2$ 固定种子 bootstrap 区间。每个区间条目注明方法，避免把不同近似当作同一精度承诺。

报告不只给 omnibus p 值，还列出逐对校正结果与区间。`results.json` 为唯一事实源，`check` 从清洗表重算 n 和均值。交付包含原始快照、变更记录、环境与版本、bootstrap 种子、运行日志及满足案例原合同字段的 result.json。

## 好效果

本地实际完成了以下验证；合成数据与公开 UCI 数据分别标明，均不是平台正式案例得分：

- 统计方法单元测试：独立两组、小样本非正态、三组 ANOVA、Kruskal–Wallis、Welch ANOVA、配对、相关和 OLS 全部通过；效应量与区间方向及边界断言通过。
- 独立实现对拍：Welch ANOVA 的 F、自由度和 p 与 statsmodels 0.15.0 一致；Games–Howell 在对拍中发现并修正标准误及学生化极差公式后，p 与置信区间同 statsmodels 一致；多元 OLS 系数、标准误和区间亦一致。
- 分组端到端示例：86 行合成数据经规范化重复处理后为 84 行；缺失/异常不填补、不静默剔除；X1、X2 生成 Kruskal–Wallis、Dunn–Holm、$\epsilon^2$ 及 bootstrap 区间；8 个合同字段全部填入实际结果，清洗表重算 diff 为空。
- 连续结局 + SQLite 示例：CSV 与 SQLite 同内容来源只分析一次，元信息表记录性跳过；生成相关、简单/多元 OLS、系数区间、VIF 和残差诊断；实际生成散点图并完成一致性检查。
- 真实 UCI 验证：Iris 的 150 行原始快照中 3 条完全重复按规则剔除，得到 147 行、4 个数值特征；Wine 为 178 行、13 个数值特征；分组字段分别识别为 species 与 class，主检验按假设进入 ANOVA 或 Welch 路径，重复运行不读入派生表。 [UCI Iris](https://archive.ics.uci.edu/dataset/53/iris) [UCI Wine](https://archive.ics.uci.edu/dataset/109/wine)
- Concrete 的 1030 行中识别出 25 条完全重复，清洗后 1005 行；正确识别 `strength` 为连续结局，完成 8 个预测变量的相关、简单 OLS 和多元 OLS。 [Concrete CSV mirror](https://raw.githubusercontent.com/stedy/Machine-Learning-with-R-datasets/master/concrete.csv)
- 性能与压缩：分组构造改为单遍行扫描，文本规范化、数值解析和单元格分类使用有界缓存；v1.1 两份 Python 源码由 79,960 bytes/1,681 行压缩到 65,947 bytes/1,313 行。压缩前后分组示例与真实 Wine 的 `results.json` 逐值相等，自检全部通过；不以受系统负载影响的单次计时宣称加速比例。
- 多重检验与异常路径：除 Tukey/Games–Howell/Dunn–Holm 外，跨字段 omnibus、相关族和多元回归非截距系数均保留原始 p 与 Holm 校正 p，解释以校正结果为准；Holm 已与 statsmodels 对拍一致。零方差、全同值、无输入/加载失败均经自检，失败时仍保存含全部合同字段及原因的 partial 结果。
- 调用与接口：平台标准路径下一次零参数命令完成全部分析及一致性重算；同时保留显式 `inspect/run/check/db`。支持内嵌及独立 JSON/CSV 数据字典，字典纳入哈希与快照但不误作观测表；合同字段兼容根部与映射结构，并按质量证据、异常、数据库、日志等语义填充。

限制：效应量部分区间使用正态或 Fisher 近似，小样本与大量并列秩时需谨慎；$\epsilon^2$ 区间依赖分组 bootstrap；脚本不会在没有配对键时臆造配对，也不会把分类标签当连续结局。平台正式案例上相对基础 Agent 的增益以实际测评结果为准，本说明不预设分数。
