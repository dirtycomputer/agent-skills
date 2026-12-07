# 构建离线阅读器

`scripts/reader.py` 使用 PyMuPDF 和 Pillow。优先用已有的文档运行时，确有缺包时在任务工作区准备依赖。脚本不联网，也不负责翻译或替代 MinerU。

用 `inspect` 导出按页标记的 PDF 原文字形行、边界框、宽高。这份数据用于核对 MinerU 的阅读顺序与句子边界。坐标单位为页面显示方向上的 PDF 点，原点在左上角。

```sh
python3 scripts/reader.py inspect paper.pdf -o layout.json
python3 scripts/reader.py build paper.pdf plan.json -o bilingual.html
```

## 配对文件

`pages` 按 PDF 页序逐页列出，即使某页无需翻译也要保留该页的空 `rows`。每页 `rows` 按阅读顺序排列。`y` 是右栏首行期望对齐的左栏顶部坐标。右栏使用字号与间距近似对齐，溢出在右栏自行重排。双栏论文的右栏要按自然阅读顺序重排时，该页可设 `"align_rows": false`。

```json
{
  "title": "论文中文标题",
  "meta": "版本与作者，可省略",
  "source_url": "https://example.org/paper.pdf",
  "target_lang": "zh-CN",
  "source_lang": "en",
  "pages": [
    {
      "rows": [
        {
          "id": "intro",
          "kind": "heading",
          "y": 80,
          "parts": [{"id": "heading-intro", "source": "Introduction", "zh": "引言"}]
        },
        {
          "id": "p1",
          "kind": "text",
          "y": 105,
          "bounds": [95, 103, 510, 149],
          "parts": [
            {"id": "s1", "source": "The first sentence ends here.", "zh": "这是第一句话。"},
            {"id": "s2", "source": "The result is given by", "zh": "结果由下式给出"}
          ]
        },
        {
          "kind": "asset",
          "label": "公式 1（原式）",
          "y": 154,
          "crop": [95, 152, 510, 179],
          "sentence": "s2",
          "rects": [[211, 156, 386, 176]]
        }
      ]
    }
  ],
  "toc": [{"label": "引言", "target": "intro"}]
}
```

- 支持 `heading`、`text`、`caption`、`code`、`algorithm-line` 和 `asset`。普通段落的 `id` 用于导航，每个右栏段落的 `id` 唯一。段落内部的 `parts[].id` 用于高亮，可在跨页或公式前后的片段重复。
- 自动定位使用 PDF 文本层，在 `bounds` 内按句序精确匹配。无 `bounds` 时，使用本段到下一块的纵向范围。对复杂公式、同文重复、双栏或扫描件，优先提供明确的 `bounds` 和从原页测得的 `parts[].rects`。一个跨行句使用多个紧贴字形的矩形。带 `rects` 的句子可省略 `source`，但提供原句片段有助于无障碍阅读。脚本拒绝缺失或歧义的匹配，需根据报错校对原页。
- 图片、表格和展示公式用 `asset`。仅当需要与句子联动时设置 `sentence`，并用 `rects` 指明公式字形范围（省略时用 `crop`）。图表标注可通过独立的 `caption` 行翻译。需要保留原版书目或伪代码时也可用裁图。
- 跨页的同一句分别在两页写入真实可见的原文片段与相应译文片段，复用同一标识。附在公式后面的句子续文也复用该标识。裁图适用展示公式；行内数学留在相应句内。
- 页面模板在 `assets/reader.html`。左栏固定为一张完整原页，缩放时热区随同一套坐标等比变化。要更紧凑，改模板的 `.translation` 字号或行距，别通过修改左栏尺寸来补齐文字。

## 图表与公式裁图

`asset` row 支持可选的 `width`（百分比，5–100）。不设置时用模板默认的 79.7%；窄公式建议按原页比例设置，避免把 80pt 宽的公式拉满右栏。

```json
{
  "kind": "asset",
  "label": "公式（原版裁图）",
  "y": 452,
  "crop": [218, 451, 506, 468],
  "width": 75.3
}
```

`scripts/add_assets.py` 会自动检测并插入：

- 矢量图簇（`page.cluster_drawings()`）与位图 bbox；
- 数学字体/数学符号密集的展示公式，相邻碎片合并；
- 表格裁图向相邻表头行扩展；
- 与首页标题/摘要正文重叠的箱体、正文密集的定理框、极短等宽代码碎片会被排除；
- 被公式裁图覆盖的纯公式文本行会从 plan 删除，避免重复。

裁图放在 caption 之前还是之后由裁图中心与行的 `y` 决定：图上方/表格下方都能保持与左栏相同的相对位置。自动结果必须抽查；把英文图注或整段正文裁进去，通常说明 `crop` 的 `y0/y1` 需要收紧。

## 使用回退脚本时的坐标

`scripts/prepare.py` 为每个 `part` 生成 `rects`：按句序在块内字形流中匹配，再按行合并为紧贴字形的矩形。优先使用这些矩形，不要让 `reader.py` 再在 `bounds` 内自动匹配——同段重复词（如 `Contributions.` 两次出现）会被判定为歧义。

若某句匹配失败，`prepare.py` 会在 stderr 打出 `警告：<id> 有句子无法定位`。回到原页，检查：

- 连字符跨行是否被正确拼接；
- 行内公式的 Unicode 字形是否与源文一致；
- 句子边界是否落在引用、数字或公式中间。

必要时给该句手写 `rects`，或把它并入相邻句，不要静默丢句。

## 双栏与跨页

- 双栏论文的右栏通常设 `align_rows: false`，按自然阅读顺序连续排；`prepare.py --two-col auto` 会自动标记。  
- PDF 内容流一般已是阅读顺序（左栏到底，再右栏）。不要按 `y` 全局排序；首页摘要跨栏、图表页尤要人工核对。
- 跨页句：两页各放一个可见片段，`parts[].id` 相同。先 `assemble.py`，再 `link_crosspage.py`，最后 `reader.py build`；不要手工在 HTML 里改 ID。
- 跨页片段的中文可以各自不完整（一句被页边界切开），拼起来才成句；这是预期行为。

## 结构验收

```sh
python3 scripts/qa_output.py bilingual.html
```

检查项：页数与 PDF 一致、句数为 0 空译、所有 `rects` 在页面内、`toc` 目标存在。再在浏览器抽查：

- 首页、双栏页、图表页、跨页句所在页、附录边界页；
- 悬停镜像文字、跨行、跨页和公式时是否同时高亮；
- 章节与页码导航、离线打开。

只报告实际看过的页码和通过的项目。
