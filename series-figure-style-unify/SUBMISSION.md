# SUBMISSION.md

## 好任务

本作品面向「科研绘图·系列图的素材与风格统一（G01）」中的**整系列图稿风格归一并复用给定素材**这类任务：

- **适用对象与场景**：一篇论文或一套汇报中的多张科研插图（以可编辑 SVG 为主），同类对象画法不一、
  配色与字体不一致；需要按给定样式规则统一，或按给定素材替换对象；新增/替换图稿时沿用已确认的样式。
- **典型输入**：`/input/case.json`、`task.md`，以及系列图稿（`series_*.svg`）、样式规则（`style.json`）、
  素材映射（`assets_map.json`）与素材 SVG、术语表（`terms.csv`）；样式规则可缺省（以第一张图为参考推导）。
- **期望产出**：统一后的系列图 SVG + PNG 预览；可复用的 `style_config.json`（字体/调色板/线宽/对象规则）、
  `asset_mapping.json`（对象→素材及用量）、`term_mapping.json`；满足 output_contract 的 `result.json`；
  以及如实记录的自检与渲染报告。
- **明确不处理**：单张图自由创作、数据图（统计图）绘制、改变科学内容或数值、出版级排版美化、
  题目未给素材时的对象原创设计。
- **为什么值得做**：系列图风格漂移是论文图稿返工的主要来源；人工统一易漏改、不可复核。把统一过程
  固化为确定性规则加脚本，可以一次定义、整系列套用，新增图稿时用同一配置继续复用，且每一步都有
  可复核的改动记录，直接服务“内容不可篡改、风格必须统一”的出版要求。

## 好作品

- **入口与分工**：`SKILL.md`（name/description YAML frontmatter）给出铁律与六步流程；五个脚本各自负责
  一段：`tools/unify_series.py`（风格提取与统一、术语规范化、素材替换、可复用配置导出，纯标准库）、
  `tools/svg_render.py`（PNG 渲染链，支持按合同文件名的命名对渲染）、`tools/build_result.py`
  （**按案例 output_contract 把每个 `value` 文件名实际产出**并生成 result.json，顶层字段与
  `output_contract` 嵌套镜像双形态）、`tools/qa_check.py`（内容保留/风格一致性/素材用量/交付齐全性/
  合同文件存在性自检）、`tools/run_all.py`（零参数一键管线，`run_pipeline.sh` 为兼容入口）。
- **主要步骤与判断规则**：① 清点输入并确认 case_id、output_contract（每个字段 `value` 即期望输出
  文件名，含子目录时按路径产出）与每案例 task.md 的明确要求（对象科学含义、素材、数量、保留范围）；
  ② 运行统一管线：术语规范化 → 字体统一 → 线宽统一 → 调色板统一（按每图内使用频率对位系列调色板，
  使平行角色跨图对齐；显式 color_map/objects 规则优先）→ 按 assets_map 做素材替换（等比缩放入原包围盒、
  保留原 id 与文字标注、素材内部颜色按“素材用对优先”原则原样保留、替换处打 `data-asset` 标记、
  支持 count 与 per-figure 限定）→ 无 style.json 时以参考图推导调色板/字体/线宽/墨水色；
  ③ 渲染 PNG（cairosvg/rsvg/inkscape/ImageMagick/svglib 依序，最后用包内纯标准库栅格器
  `raster_fallback.py` 兜底——任何无渲染器的环境都能产出合法 PNG；仍失败才调用生图模型并附逐字
  列出文字/颜色/结构的严格提示词）；④ 按合同生成 result.json（合同文件缺失时按字段语义从管线
  产物复制/改名补齐，仍缺失的字段显式列出要求人工补齐，绝不虚构）；⑤ QA 自检循环；⑥ 收尾汇报。
- **生图模型使用边界**：只用于无本地渲染器时的栅格化与题目点名的新图生成，提示词强制要求逐字保留
  标注、数量与版面；绝不用于重画已有图稿。
- **如何复用**：新案例只需把材料放入 `/input` 后执行 `python3 tools/run_all.py`；产出的
  `style_config.json` + `asset_mapping.json` 即下一批图稿的样式与素材配置，可直接再次喂给同一管线。

## 好效果

在本地用自建样例（模拟题面公开的案例清单结构）实测了三类场景，全部通过管线自检：

1. **独立规则文件（2 图 + style.json + assets_map.json + terms.csv，对应题面 01-03 结构）**：
   - 术语规范化：3 处/图全部命中（Ctrl→Control、Treat→Treatment、Tube A→Sample A），自检将全部
     文本变化解释为术语替换，`text_preserved_ratio = 1.0`，无任何未解释的文本增删；
   - 字体/线宽/文字墨水色：两图统一为 Arial、1.5、#1a1a1a（QA 确认 `fonts_consistent = true`）；
   - 调色板：两图语义角色对齐（泳道条带同色），浅色底纹保持不误染；
   - 素材替换：`sample_tube.svg` 在两图中各替换 1 次，等比缩放落入原对象包围盒、保留原 id 与
     原文字标注、素材内部颜色未被误改（替换处带 `data-asset` 标记），`asset_mapping.json` 记录每图用量；
   - 渲染：cairosvg 成功产出 2 张 PNG；result.json 合同字段全部填充、case_id 正确。
2. **样式规则内联在 case.json（2 图 + `figures` 清单 + `objects_spec` 素材映射 +
   `style_requirements` 命名调色板 {primary/secondary/accent/line/text}，对应 01-03 结构变体）**：
   图稿清单与素材映射均按 case.json 读取，命名调色板正确拆解（对象色 #1f6fb2/#d95319/#4f9d55、
   描边 #444444、文字 #1a1a1a、线宽 1.5），素材替换落地、asset 原色保留，result.json 以
   「扁平字段 + output_contract 嵌套镜像」双形态输出，5 个合同字段零缺失。
3. **无样式规则案例（3 图、无 style.json，对应 01-02 结构）**：以第一张图为参考自动推导调色板
   `[#4c72b0, #c44e52]`、字体 Arial、线宽 2、墨水色 #000000；三图统一后填充色集合完全一致、
   `fonts_consistent = true`、文本保留率 1.0、3 张 PNG 正常渲染。
4. **组织方同源案例结构（organizer-local-v1 风格 case.json：case_id + output_contract 指定确切
   文件名 + capability_scope.json + 每案例 task.md）**：合同要求 7 个文件（`series_a/b.svg`、
   `previews/series_a/b.png`、`style_config.json`、`assets_map.json`、`changes.md`），
   `run_all.py` 一键跑完全部流程后 7 个文件全部按合同路径实际产出（PNG 复制进 `previews/` 子目录、
   `assets_map.json` 由 asset_mapping.json 按字段语义补齐、`changes.md` 由 change_log.json 补齐），
   result.json 顶层与嵌套双形态 7 字段零缺失、case_id 正确、`contract_compliance.all_present = true`。
5. **无渲染器兜底与加固格式**：`raster_fallback.py`（纯标准库栅格器）单独验证产出合法 PNG
   （47KB、PNG 头正确、形状与文字可辨）；style.json 的 `{"style": {"colors": {"palette": [...],
   "text": ..., "line": ...}}}` 包裹结构与 assets_map.json 的 `{"assets": [{name, source, count,
   apply_to}]}` 数组结构实测解析正确，管线全流程通过（合同全 present、PNG 全产出）。

**已知限制（如实说明）**：素材 SVG 与目标对象包围盒长宽比差异大时，等比缩放会留白（未做裁剪变形，
以保证素材完整）；依赖 CSS 类选择器而非属性的复杂 SVG，统一以行内属性覆盖实现，效果等价但 SVG 会
多出行内属性；无 style.json 时按“每图颜色频率对位调色板”的假设对齐角色颜色，若各图颜色角色顺序
不一致可能错位（style.json 提供显式规则即可避免）；PNG 渲染依赖运行环境有任一渲染器或生图模型，
二者全无时如实保持 PNG 缺失并在 result.json 注明。以上限制均已在自检报告机制中显式暴露，不会静默失败。
