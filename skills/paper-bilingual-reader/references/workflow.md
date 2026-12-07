# 无 MinerU 时的端到端流程

这套流程用于**有文本层的 born-digital PDF**。扫描件应先 OCR，或仍走 [MinerU](mineru.md)。左栏始终渲染原始 PDF 页，因此抽取质量只影响右栏译文与热区，不改变原页。

## 脚本

| 脚本 | 作用 |
| --- | --- |
| `scripts/prepare.py` | 用 PyMuPDF 抽取段落、句子边界、逐句坐标；写 `blocks.json`、`meta.json`、`input.tsv` |
| `scripts/check_translation.py` | 检查译文缺失、多余、重复、空行和可疑短译 |
| `scripts/assemble.py` | 合并 `blocks.json`、`meta.json`、`zh.tsv`，生成 reader 的 `plan.json` |
| `scripts/link_crosspage.py` | 给跨页句的两个可见片段分配同一高亮标识 |
| `scripts/add_assets.py` | 把图、表、展示公式的原版裁图插入右栏，并删除被裁图替代的公式文本行 |
| `scripts/reader.py` | 从 PDF 与 `plan.json` 生成离线 HTML |
| `scripts/qa_output.py` | 检查页数、句数、空译、裁图数、越界热区、目录失配与文件大小 |

先确认依赖：`python3 -c "import fitz, PIL"`。缺包时装 `pymupdf pillow`，不要改动系统 Python。

## 步骤

```sh
# 1. 抽取。body 到参考文献/附录前；all 全译。
python3 scripts/prepare.py paper.pdf work --scope body --two-col auto

# 2. 翻译 work/input.tsv -> work/zh.tsv
#    每行 sentence_id<TAB>中文；# 开头是上下文，不翻译。
python3 scripts/check_translation.py work/input.tsv work/zh.tsv

# 3. 组装并构建
python3 scripts/assemble.py work/blocks.json work/meta.json work/zh.tsv \
  -o work/plan.json --title "中文标题" --book-meta "版本与范围" \
  --url "https://arxiv.org/abs/XXXX.XXXXX"
python3 scripts/link_crosspage.py work/plan.json -o work/plan-linked.json
python3 scripts/add_assets.py paper.pdf work/plan-linked.json -o work/plan-assets.json
python3 scripts/reader.py build paper.pdf work/plan-assets.json --scale 2.0 -o bilingual.html

# 4. 结构验收
python3 scripts/qa_output.py bilingual.html
```

`prepare.py` 的关键输出：

- `meta.json` 的 `two_col_pages` 是右栏需要重排的页；`toc` 是可用章节。
- `input.tsv` 的 `# context:` 是上一句；页首小写续句必须据此翻译。
- 每句都带 `rects`，`reader.py` 不再依赖“段内唯一匹配”，可处理同段重复词（如 `Contributions.` 出现两次）。

## 翻译格式

- 严格一句一行，ID 原样照抄；不增句、不减句、不合并、不拆分。
- 标题保留编号；图注 `图 N：`、表注 `表 N：`、算法 `算法 N：`。
- 公式、变量、引用、模型名、基准名、数字原样保留；中文用全角标点。
- 译文内部不能有制表符或换行；不要写译注。
- 术语先定表；同一缩写、角色名、指标、预算单位全文一致。

分块写 `zh_part1.tsv`、`zh_part2.tsv`…，最后 `cat` 合并，便于长论文断点续写。

## 图表与公式裁图

`add_assets.py` 从 PDF 原处裁图，插入右栏：

- **图/表**：`page.cluster_drawings()` 的矢量簇 + 位图 bbox；相邻小图合并，表格裁图会向上/下扩展到紧邻的表头行。
- **展示公式**：数学字体（CMMI/CMSY/CMEX/NewTXMI 等）或数学符号密集、且几乎没有小写散文的文本块；相邻碎片合并为一个公式。
- **宽度**：按裁图宽度相对半页宽度计算 `width` 百分比，避免把窄公式拉满右栏；`reader.py` 与模板支持该字段。
- **去重**：被公式裁图覆盖的纯公式文本行会从 plan 删除，避免“图片 + 乱码文本”重复。
- **排除**：正文密集的标题/摘要箱、定理框、与首页正文行重叠的图形、极短的等宽代码碎片都会被跳过。

自动结果仍要人工抽查首页、图表页、公式页和表格页。常见漏网/误判：

1. 带长段注释的图可能被判为“正文箱”而跳过；需要时手动补 `asset` row。
2. 无框线的纯文本表格不会被矢量簇捕获；可手动按 caption 与数据行 bbox 补裁图。
3. 多行公式若被拆成相距较远的块，可能只裁到一行；检查后补 `rects` 或扩大 `crop`。
4. 裁图里若混入英文图注或正文，调整 `crop` 的 `y0/y1`，不要让它覆盖译文段落。
5. 公式图是原版内容，不翻译；图内英文标签保留是预期行为。

## 常见抽取问题

1. **双栏阅读顺序**：PDF 内容流通常已是作者阅读顺序（左栏到底，再右栏），不要按 `y` 全局排序。`--two-col auto` 只决定右栏是否重排，不改变行顺序。首两页、图表页和附录页要逐页看一遍。
2. **首页摘要跨栏**：不要为了“视觉上更对齐”把右栏顶部移到摘要前；先读内容判断它承接摘要还是引言。`prepare.py` 保留内容流顺序。
3. **跨页句**：`input.tsv` 的 `# context:` 标出上一句；翻译时接续。`link_crosspage.py` 让两页片段共享同一 ID，悬停时同时高亮。
4. **连字符与缺空格**：`prepare.py` 按字符间距拼词并保留行末连字符；若仍出现 `thestrength` 一类错误，以同版本 PDF 校对，不要凭语义猜。
5. **控制字符**：抽取可能带入 NUL 或其他控制字符；脚本会清理。若译文文件出现异常字符，先查 `input.tsv`。
6. **作者/机构行**：首页会在摘要前过滤；漏网时从 `blocks.json` 删除该 row 后重建，不要只删 `zh.tsv` 行。
7. **图内标签与表格数据**：按小字号、数字比例、无句末标点过滤；仍漏网时手动删除对应 row。表格数据留在左栏原页即可。
8. **展示公式**：可保留原式；若抽取出现乱码，删除该 row，左栏仍显示原公式。不要为了“覆盖”把公式硬译成文字。
9. **参考文献与正文合并**：若 `References` 没有独立标题，`prepare.py` 会用“References + 两个年份”判断截断；务必检查最后几页是否混入文献条目。
10. **跨页共享 ID 的数量**：正常论文通常只有几处；若出现大量共享 ID，说明句首小写判断过宽或阅读顺序有误。

## 范围

- 默认 `--scope body`：正文、摘要、图注、表注、脚注译到参考文献/附录前；附录与参考文献保留英文原版。
- `--scope all`：连参考文献和附录一起输出；参考文献通常不值得翻译，交付前说明。
- 无论哪种范围，都要在 `meta` 和最终汇报中写明；不要声称译了未译的页。

## 质量门槛

- `check_translation.py`：缺失、多余、重复均为 0；“可疑”逐条判断，合理短译不注水。
- `reader.py build`：退出码 0，无坐标/唯一匹配警告。
- `qa_output.py`：空译 0、越界热区 0、目录失配 0。
- 浏览器抽查：首页、双栏页、图表页、跨页句所在页、附录边界页；悬停跨行/跨页/公式均联动；本地文件离线可开。
- 只报告实际验证过的页码与范围。
