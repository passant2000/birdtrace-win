# 全端 UX/UI 整改 · 补充规格关键截图

[UX_UI_SUPPLEMENT_SPEC_V1.md](../../UX_UI_SUPPLEMENT_SPEC_V1.md)（网站 · 软件内年度年鉴 · 年鉴 PDF 导出）引用的关键图，供独立审查对照。
English: key screenshots referenced by the supplementary spec (cloud site, in-app yearbook, yearbook PDF export), for review.

## 来源

- **网站**：用当前 `main`（`338581d`，未做任何改动）的站点生成器，在一个隔离样片库（148 张、13 种，照片是维护者本人的作品）上本地生成站点；再用真实浏览器（无头 Edge，DevTools 协议）拍摄。桌面 1440×900，手机 390×844（移动端仿真）。整页截图保持真实布局，不靠拉高视口。只拍本地生成的站点，没有部署。
- **软件内年鉴页**：v1.0.0 真实窗口截图（1280×820，浅色主题）。
- **PDF 对照图**：用应用自己的导出函数在隔离库副本上生成，分别用 PDFium（Chrome / Edge 的引擎）与 MuPDF 渲染。不含维护者提供的年鉴原件。

## 清单

| 文件 | 内容 | 对应规格 |
|---|---|---|
| `pdf_d1_cover_variants.png` | 封面压暗层 8 种写法在 PDF 阅读引擎下的渲染（从左到右：不压暗、**现行写法**、渐变条图像、整页图像、64 条横带、setOpacity、圆角裁切、Darken 合成） | 2.2、PD-1 |
| `pdf_d2_preview_vs_pdf.png` | 同一页：左为软件内预览路径，右为导出的 PDF（两张代表照的原图不可用） | 2.3、PD-2 |
| `app_yearbook_page.png` | 软件内年度年鉴页 | 第 4 章 |
| `site_desktop_home_fold.png` | 网站首页首屏（桌面） | 6.2 |
| `site_desktop_gallery.png` | 鸟种图鉴（桌面，浅色） | W-V3 |
| `site_desktop_gallery_dark.png` | 鸟种图鉴（桌面，深色） | 6.3 |
| `site_desktop_gallery_noresult.png` | 图鉴搜索无结果 | W-B3 |
| `site_desktop_species.png` | 鸟种详情 | W-V9 |
| `site_desktop_timeline.png` | 时间轴（桌面） | W-V4 |
| `site_desktop_year.png` | 年度回顾（桌面整页） | W-V2、W-V7 |
| `site_desktop_collection_top.png` | 作品集顶部（桌面） | W-V5 |
| `site_desktop_regions.png` | 地区（照片没有省市信息） | W-V10 |
| `site_mobile_home.png` | 首页（手机，三屏并排） | W-B2 |
| `site_mobile_gallery.png` | 鸟种图鉴（手机） | 6.2 |
| `site_mobile_timeline.png` | 时间轴（手机） | W-V8 |
| `site_mobile_collection_top.png` | 作品集顶部（手机，右侧被截断） | W-B1 |

## 没有入库的

76 张网站截图的全集、年鉴 PDF 的逐页渲染、字体与压暗层实验的原始输出，体量大或含本机信息，留在编制机本地。
