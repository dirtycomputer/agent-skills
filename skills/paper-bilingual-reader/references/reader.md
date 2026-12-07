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
