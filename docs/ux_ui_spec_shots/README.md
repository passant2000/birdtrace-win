# 1.0 UX/UI 整改规格 · 关键截图

[UX_UI_REMEDIATION_SPEC_V1.md](../UX_UI_REMEDIATION_SPEC_V1.md) 引用的关键界面截图，供独立审查对照。
English: key UI screenshots referenced by the UX/UI remediation spec (v1.1), for review.

## 来源

- 全部来自 BirdTrace v1.0.0（`d89757c`）源码在本机真实窗口里的截图，不是设计稿；100% 缩放，主窗口 1280×820，对话框为各自默认尺寸。
- 图库是隔离的临时库（148 张、13 种），照片是维护者本人的作品。
- `light_100/` 浅色主题，`dark_100/` 深色主题，两边同名、同一界面状态。

## 清单（两个目录各 11 张）

| 文件 | 画面 | 对应规格条目 |
|---|---|---|
| `p01b_home_settled.png` | 首页（看过导览后的稳定态） | —（整体观感） |
| `p02_timeline.png` | 时间线 | 2.4、11.3 |
| `p03_timeline_selectbar.png` | 时间线多选状态：工具条折成三行 | R6 |
| `d01_viewer.png` | 查看器（未标记时「清除」呈蓝色高亮） | R4-a、R11 |
| `d05_cull_default.png` | 过片对话框 | R3、R4 |
| `d09_cull_summary.png` | 过片小结页（2×2 网格留一个空格子） | R3-S |
| `p11_species_detail_overview.png` | 鸟种库 → 鸟种详情 · 概览 | 5.10、B14 |
| `p15_collections.png` | 作品集 | R8 |
| `p19_settings.png` | 设置页上半部分（开关贴边、灰色提示文字） | B5、V07 |
| `d18_quarantine_paths_hidden.png` | 隔离区对话框（两个主按钮；空的「已隔离」列表） | V09 |
| `d12_help.png` | 帮助对话框（目录里较长的章节标题被截断） | V08 |

## 一处遮盖

`d18_quarantine_paths_hidden.png` 的「路径」列原本显示图库文件的本机路径，入库的这份只把这一列的数据行用灰色块盖住了。
表头、文件列、SHA-256 列、两个主按钮和空的「已隔离」列表都与原图逐像素一致。原图没有入库。

## 没有入库的

规格附录 B 列出的其余截图（4×65 张基线、860×540 最小窗口、150% 缩放、补拍）体量大，留在编制机本地。

## 补充规格的截图

[补充规格 V1](../UX_UI_SUPPLEMENT_SPEC_V1.md)（云端网站、软件内年度年鉴、年鉴 PDF 导出）引用的 16 张关键图在 `supplement/`，清单见其中的 README。
English: the 16 screenshots referenced by the supplementary spec (cloud site, in-app yearbook, yearbook PDF export) are in `supplement/`.
