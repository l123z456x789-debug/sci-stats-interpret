# 最小调用示例（合成数据，非正式案例答案）

> **声明**：本目录数据由固定随机种子 42 人工合成，仅演示输入、调用和输出结构。`output/` 为本机实际运行生成的**示意输出**，不是组织方正式案例、白板或预制答案。为便于公开发布，示意输出中的来源位置统一改写为包内相对路径；文件哈希和统计结果未改。正式运行时请去掉 `--no-charts` 以生成实际图表。

## 示例内容

`input/measurements.csv` 含 86 行、A/B/C 三个独立组和两个数值字段，注入以下故障：

- `-999` 录入缺失、`ND` 未检测、`<0.1` 低于检出限；
- 一条完全重复记录和一条规范化后重复记录；
- 一个超出物理界限 [-5,5] 的 X1 异常值；
- 一个带尾空格、大小写不同的主键变体。

## 调用

```bash
# 1. 结构发现
python3 resources/stat_analysis.py inspect example/case.json

# 2. 端到端分析（示例为纯文本交付，故加 --no-charts）
python3 resources/stat_analysis.py run example/case.json example/work \
  --outdir example/output --no-charts

# 3. 一致性检查
python3 resources/stat_analysis.py check example/output

# 4. 统计库自检
python3 tests/selfcheck.py
```

## 本机示意结果

- 清洗后 84 行；2 条规范化整行重复被记录并剔除，缺失和异常不填补、不静默删除。
- X1、X2 均按预设规则进入 Kruskal–Wallis + Dunn–Holm 路径；结果包含 H、df、精确 p、$\epsilon^2$ 及固定种子 bootstrap 95%CI。
- 报告列出三对事后比较的 Holm 校正 p 值和秩双列相关区间；8 个 output_contract 字段均填入实际结果。
- `check` 对清洗表重算 n 与均值，diff 为空。

回归/SQLite 路径另以独立合成数据验证过：CSV 与 SQLite 同内容来源只分析一次，元信息表记录性跳过，简单/多元 OLS 系数及 95%CI 均生成；这些验证结果不混入本示例输出。
