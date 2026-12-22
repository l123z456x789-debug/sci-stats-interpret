---
name: series-figure-style-unify
description: >-
  科研绘图系列图统一管线。当任务要求对一组（2 张及以上）科研 SVG 图稿做素材复用与风格统一、
  新增或替换系列中的图稿、或要求产出风格一致且内容不篡改的系列图（SVG + PNG 预览）、
  可复用的素材对应关系与样式配置、以及 result.json 时使用。输入来自 /input/case.json、
  /input/task.md 及随附的 series SVG、style.json、assets_map.json、terms.csv。
  核心原则：只改风格不改内容；优先确定性 SVG 属性级改写，生图模型仅用于无本地渲染器时的
  PNG 栅格化与题目明确要求的新图生成。不适用于单张图的自由创作、数据图表绘制或内容创作。
license: MIT
---

# 系列图素材与风格统一（G01）

本 Skill 把「把一组图稿统一成同一套画法/配色/字体，并复用给定素材」变成可执行的确定性流程。
评分点四条，按优先级处理：**指定对象和素材用对 > 风格统一 > 内容保留 > 交付合规**。

## 铁律（不可违反）

1. **只改风格，不改内容。** 除题目明确给的文件（terms.csv、assets_map.json、style.json、
   task.md 中的替换/新增指令）外，不得增删元素、移动位置、改动路径数据、修改文字内容、
   改变节点数量与版面方向。原图的科学内容必须完整保留。
2. **优先确定性 SVG 管线。** 先用本包脚本做属性级改写；生图模型只用于：
   (a) 本地没有任何 SVG 栅格化手段时的 PNG 渲染；(b) 题目明确要求生成输入中不存在的
   新图稿。绝不拿生图模型重画已有图稿（像素级重画必然篡改内容）。
3. **诚实汇报。** 所有状态、来源、限制写入 result.json / qa_report.json；任何失败如实记录，
   不编造未完成的检查。result.json 永远带 case_id。
4. **先读输入再动手。** 先读 /input/case.json、/input/task.md 与全部随附文件，再执行；
   task.md 或 case.json 的明确要求覆盖本 Skill 的默认行为。

## 运行环境

- 输入：`/input/`（case.json、task.md、以及题目材料，可能嵌套子目录）
- 输出：`/app/output/`（全部最终产物）
- 工作目录：`/app/work`（中间产物）
- Skill 路径：`/skills/weekly-skill`（若不可见，用 `/app/submission`）
- 脚本：`<SKILL>/tools/unify_series.py`、`svg_render.py`、`build_result.py`、`qa_check.py`，
  均为 Python 3 标准库实现，无需安装依赖。
- 可用工具见 `environment/resources.yaml`（若存在）；生图模型入口以系统提示中列出的工具名为准
  （常见名：image_gen / generate_image / draw_image）。**执行前先确认系统提示里有哪些工具。**

## 标准流程（每步必做，失败按「失败处理」降级）

> 一步式：`sh <SKILL>/tools/run_pipeline.sh` 会依次执行第 2–5 步并保存各步摘要到 /app/work。
> 下面按步骤展开，便于失败时单步重跑与人工干预。

### 第 1 步：清点输入

```bash
ls -R /input
cat /input/case.json
cat /input/task.md
```

确认三件事：
- **case_id**（case.json 的 case_id / id）；
- **图稿清单**：所有 series*.svg / fig*.svg 输入图（素材 SVG 不是图稿，见下）；
- **output_contract**（case.json 的 output_contract / contract / outputs 字段）：里面要求的
  输出字段与文件是验收依据，全部照办。合同里指定的输出文件名优先于默认同名输出。

同时确认随附材料：`style.json`（样式规则）、`assets_map.json`（对象→素材映射）及其引用的
素材 SVG、`terms.csv`（术语规范化）。这些文件可能嵌套在子目录；用 `find /input -name '*.json' -o -name '*.svg' -o -name '*.csv'` 定位。

### 第 2 步：运行统一管线

```bash
mkdir -p /app/work /app/output
cd /app/work
python3 /skills/weekly-skill/tools/unify_series.py \
    --input-dir /input --output-dir /app/output --work-dir /app/work --json
```

脚本自动完成：定位输入图与 style/assets_map/terms → 提取样式规则 →（无 style.json 时以
第一张图为参考图推导调色板/字体/线宽）→ 对每张图执行：术语规范化 → 字体统一 → 线宽统一 →
调色板统一 → 按 assets_map 做素材替换（等比缩放到原位置、保留原 id、素材内容随后同样套用
系列配色）→ 写出同名 SVG → 生成可复用配置 `style_config.json`、`asset_mapping.json`、
`term_mapping.json` 与 `/app/work/unify_run.log`。

- 若题目指定的图稿文件名与默认发现不一致，用 `--figures a.svg,b.svg` 显式指定；
- 若要求按指定图推导风格，用 `--reference <图名>`；
- 若输出文件名必须不同，用 `--names outa.svg,outb.svg`（同时保留同名输出，双份保险）。

**检查 `--json` 输出**：`assets[].resolved` 必须为 true（素材 SVG 是否找到）；
`failures` 非空时按「失败处理」处置。

### 第 3 步：渲染 PNG 预览

```bash
python3 /skills/weekly-skill/tools/svg_render.py --output-dir /app/output --json
```

脚本按序尝试 cairosvg → rsvg-convert → inkscape → ImageMagick → svglib，必要时自动
`pip install cairosvg`，并把结果写入 `render_report.json`。

- 若 `render_report.json` 中仍有 `failed`：**此时才调用生图模型**。对每张失败的 SVG：
  1. 先用图像读取能力查看该 SVG 的渲染效果（若可）；将 SVG 文件本身作为参考图传入生图模型；
  2. 提示词必须包含："Reproduce this scientific figure as a PNG raster preview. Keep every
     label, symbol, number, position, node count and layout exactly as in the reference SVG.
     Do not add, remove, redraw or paraphrase anything. Flat white background, no extra
     frames, no watermark, no caption."
  3. 生成图保存为同名 `.png`；在 `render_report.json` 的该条目补 `"renderer": "image_model"`。
- 生图模型不可用且无本地渲染器：如实保持 PNG 缺失，在 result.json notes 写明原因，不伪造。

### 第 4 步：result.json（按合同）

```bash
python3 /skills/weekly-skill/tools/build_result.py \
    --case /input/case.json --output-dir /app/output --json
```

脚本读取 output_contract 并自动填充能识别的字段（figures/svg_files/png_files/previews/
style_config/asset_mapping/term_mapping/status 等别名），未知字段置 null 并列出
`missing_fields`。**对每个 missing 字段**：重读 task.md 与 case.json，按其定义手工补上
（例如合同要求 "change_log" 就写 `change_log.json` 记录每次改动的对象/属性/来源）。

最终 result.json 必须：是合法 JSON；包含 `case_id`；覆盖合同要求的全部字段且值为
输出目录内的真实相对路径；不含任何凭证。

### 第 5 步：自检与修复（循环至通过或时间耗尽）

```bash
python3 /skills/weekly-skill/tools/qa_check.py \
    --input-dir /input --output-dir /app/output --json
```

按 qa_report.json 逐项处理：
- `missing_texts` 非空 → 属于术语替换/素材替换影响的文本可忽略并记入 notes；其他缺失说明
  管线误删内容，回查 unify_series 输出或手工补齐（只改回原文，不加新内容）；
- `fonts_consistent` false → 重跑管线，确认 style.json 字体规则被读取（如 style.json 缺字体，
  脚本应已从参考图推导）；
- `element_count_delta` 异常（非素材替换引入）→ 检查 assets_map 匹配是否过宽（误替换），
  必要时用 `--figures` 与手写映射文件收窄；
- `deliverables` 任一项 false → 补产该文件（PNG 见第 3 步；result.json 见第 4 步）。

预算意识：整套管线约 4–6 次 shell 调用，远低于 64 次模型请求 / 900 秒上限；把节省的预算
留给自检修复与生图降级路径。

### 第 6 步：收尾

- `/app/output/` 下最终产物：统一后的系列 SVG、PNG 预览（能渲染时）、`style_config.json`、
  `asset_mapping.json`（有素材时）、`term_mapping.json`（有 terms.csv 时）、`result.json`、
  `qa_report.json`、`render_report.json`；
- 若任务要求「新增图稿」（输入中不存在的图）：**用生图模型生成**，提示词=内容规格
  （对象、数量、文字标注逐条照抄 task.md）+ 全套样式 token（调色板 hex 值、字体名、线宽，
  取自 style_config.json）+ "render as a clean editable-style scientific vector illustration
  in the exact same visual style as the provided reference figures"，并把参考图（统一后的
  系列 PNG 任一张）作为参考图传入。生成后保存 `series_new.svg`/`.png` 并纳入 result.json；
  注意此路径只在合同明确要求时启用。
- 输出完成后重读一遍 result.json 确认合同字段齐全；向用户报告 case_id、产出文件清单与
  未解决的限制。

## 输入文件格式说明（脚本支持这些变体，如遇其他结构先看内容再改脚本参数）

图稿、样式与素材规格可能来自独立文件，也可能直接写在 `/input/case.json` 里。管线按以下优先级读取：
图稿清单 = `--figures` > case.json `figures`（元素可为路径字符串或 `{id,path,format}`）> 自动发现
（series_*/fig* SVG，排除被素材映射引用的文件）；样式 = style.json > case.json
`style_requirements`/`style` > 参考图推导；素材映射 = assets_map.json > case.json
`objects_spec`/`assets_map`。

**style.json / style_requirements**（可缺省）：顶层键 `palette`（颜色数组，或命名字典
`{"primary","secondary","accent","line","text","background"}`，其中 line 作为描边色、text 作为
文字色、background 作为底色，其余按序组成调色板）、`font`/`font_family`/`fonts`（字体族名）、
`text_color`、`line`/`stroke`（width/stroke_width、color）、`color_map`（旧色→新色）、
`objects`（按对象名指定颜色/字体/线宽的规则）。颜色支持 #hex、rgb()、命名色。

**assets_map.json / objects_spec**（可缺省）：形如 `{"mapping": {"对象名": "素材.svg"}}`、
直接 `{"对象名": "素材.svg"}`、`{"对象名": {"asset": "素材.svg", "style_key": "角色",
"figures": ["series_b.svg"]}}`（figures/apply_to 限定只作用于指定图）、或对象数组
`[{"object","asset","count","match"}]`。素材名对应输入目录中的同名 SVG。替换策略：按
id/class/data-name/aria-label/文本 匹配对象，把素材内容等比缩放放进原对象包围盒，位置与 id 保留、
原对象文字标注保留（术语规范化后）、素材内部颜色按“素材用对优先”原样保留、替换数量与匹配数一致
（count 限定时不超过 count），替换处打 `data-asset` 标记。

**terms.csv**（可缺省）：两列（原文/规范），表头任意；对图内文字做精确或整词替换。
只替换列出的词条，其余文字一律不动。

## 失败处理

- 输入缺失（无 SVG）：result.json 写 `"status": "failed"` + notes，不编造图稿；
- 某张图处理异常：保留其余图，失败记入 notes 与 qa_report；
- 渲染器全缺且无生图模型：PNG 缺失如实记录；
- 合同字段无法确定含义：按最直接的字面理解填（真实路径/计数/清单），绝不虚构文件；
- 任何一步耗时异常（>120s 无输出）：杀进程重跑一次，仍失败则降级到跳过该图并记录。

## 不处理的情况

不创作新的科学内容；不改变数据的数值；不重绘已有图稿（除非题目点名生图模型重绘）；
不做出版级排版美化；不处理单张图与数据图绘制（另属 G02–G05 系列能力范围）。
