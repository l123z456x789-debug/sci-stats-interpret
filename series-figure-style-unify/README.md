# series-figure-style-unify

可复用的科研绘图 Skill：**系列图的素材与风格统一（G01）**。

面向「一篇论文/一套汇报中的多张图稿」：把同一系列里画法、配色、字体不一致的图稿统一成同一套视觉规则，
按给定素材替换对象（素材复用），并沉淀可复用的样式配置与素材对应关系，供新增/替换图稿继续沿用。

## 设计原则

- **只改风格，不改内容**：所有科学内容（文字、数值、结构、节点数量、版面方向、路径数据）保持原样；
  仅按题目明确给定的规则（`style.json` / `assets_map.json` / `terms.csv` / task.md）改动视觉属性。
- **确定性 SVG 管线优先**：属性级改写保证可验证、可复现；生图模型只用于
  (a) 无本地渲染器时的 PNG 栅格化，(b) 题目明确要求生成输入中不存在的新图稿。
- **诚实汇报**：所有状态与限制写入 `result.json` / `qa_report.json`，不伪造检查结果。

## 包结构

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口（name/description YAML frontmatter + 完整操作流程） |
| `tools/unify_series.py` | 核心管线：样式提取、字体/线宽/调色板统一、术语规范化、素材替换、可复用配置导出（仅 Python 标准库） |
| `tools/svg_render.py` | PNG 渲染链：cairosvg → rsvg-convert → inkscape → ImageMagick → svglib，必要时自动 pip 安装 |
| `tools/build_result.py` | 依据 case.json 的 output_contract 生成 result.json（容错解析多种合同格式） |
| `tools/qa_check.py` | 自检：内容保留、系列风格一致性、素材用量、交付物齐全性 |
| `tools/run_pipeline.sh` | 一键串联以上四步 |
| `SUBMISSION.md` | 参赛说明（好任务/好作品/好效果） |
| `GITHUB_URL.txt` | 作品公开链接 |

## 调用方式（平台测试时）

```sh
sh /skills/weekly-skill/tools/run_pipeline.sh
```

或按 `SKILL.md` 的标准流程分步执行四个脚本。输入在 `/input`（case.json、task.md 与图稿材料），
输出在 `/app/output`，中间产物在 `/app/work`。

## 输入 / 输出

输入（以 `/input` 下实际文件为准，脚本按文件名自动发现，容忍嵌套目录）：

- 系列图稿 SVG（`series_*.svg` / `fig*.svg`）
- `style.json`：调色板、字体、线宽、按对象角色配色规则（可缺省，缺省时以第一张图为参考推导）
- `assets_map.json`：对象 → 素材 SVG 映射（可缺省）
- `terms.csv`：术语规范化两列表（可缺省）

输出（`/app/output`）：

- 统一后的系列 SVG（默认与原图同名）
- PNG 预览（`<名>.png`，渲染可用时）
- `style_config.json`：可复用样式配置（字体/调色板/线宽/对象规则/颜色映射）
- `asset_mapping.json`：对象→素材对应关系及每图替换数量
- `term_mapping.json`：术语映射
- `content_model.json`：每图内容清单（元素计数与文字逐字清单，用于核对内容保留）
- `change_log.json`：每图改动记录（操作类型与数量）
- `result.json`：含 case_id 并满足 output_contract（扁平字段 + output_contract 嵌套镜像双形态）
- `qa_report.json` / `verification.json`：自检（内容保留/风格一致/素材用量/交付齐全性）
- `render_report.json`：渲染记录

## 适用与限制

适用：多张科研 SVG 图稿的系列化风格统一、素材替换复用、术语统一、新增/替换图稿时的样式沿用。

不适用：单张图的自由创作；数据图（统计图/折线/柱状）绘制；改变科学内容或数值；
出版级排版美化；题目未提供素材时的对象"原创设计"。新图生成路径仅在题目明确要求时启用，并受生图模型可用性限制。

## 环境要求

Python 3.6+（标准库即可）；PNG 渲染任选其一：cairosvg / rsvg-convert / inkscape / ImageMagick / svglib。
无本地渲染器时按 SKILL.md 降级到平台生图模型。

## 许可证

MIT — 见 `LICENSE`。
