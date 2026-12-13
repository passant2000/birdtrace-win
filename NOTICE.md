# NOTICE — 第三方组件与数据来源

本项目（鸟迹 BirdTrace for Windows）的**源码**拟以 **AGPL-3.0**（见 [LICENSE](LICENSE)）许可。

> **注意：开源许可证（AGPL-3.0）尚待项目所有者最终确认**，确认前本文件与
> LICENSE 的许可选择都可能调整。下方各条目中标注「待确认」的许可/条款，
> 在写明核实结果之前，请勿当作定论引用，也不要自行编造。

软件是便携版整体分发的：第三方**代码库**随包分发（下表标"随包分发"）；
**模型与数据**在发布包里外置于 `assets/`（本源码仓库不含，见
[README](README.md)「从源码构建」）；**在线服务**只在用户使用对应功能时按需访问。

## 识别模型与算法来源

### SuperPicky（慧眼选鸟）
- **用到的部分**：识别管线的移植来源——检测→方形裁剪→分类→关键点→地区先验
  重排各环节做法、连拍分组（burst grouping）思路；`assets/models/cub200_keypoint.onnx`
  关键点模型来自 SuperPicky 作者（`app/ai/keypoints.py`）。
- **许可**：AGPL-3.0。本项目对其衍生（管线移植部分）因此必须选择兼容的
  copyleft 许可，这是本项目拟选 AGPL-3.0 的直接原因。

### BirdTrace（Android 版，by WarDen）
- **用到的部分**：`birdtrace.apk` 内的识别主模型 FastViT-MA36（10480 类）、
  鸟体检测 YOLO 模型，以及 `labels.json`、`species_catalog.json`、
  `geo_prior.sqlite`、`regions.json`、`model_manifest.properties` 等数据，
  经 `tools/extract_assets.py` 从 APK 提取（仓库不含这些文件）。
- **许可**：**待确认** —— 需向 BirdTrace（WarDen）作者确认模型与数据的
  再分发许可及署名要求后，方可公开发布包含它们的包。

## 数据来源

### eBird 分类体系与地区鸟种清单（Cornell Lab of Ornithology）
- **用到的部分**：鸟种分类体系（eBird/Clements v2025，随包的
  `species_catalog.json` 等）；503 个可选拍摄地区的鸟种清单
  （`assets/data/sp_regions.json`，仓库内，由 `tools/export_sp_regions.py`
  从 eBird 地区清单生成）。
- **许可/条款**：须遵守 eBird 数据使用条款（eBird Terms of Use，
  https://birds.cornell.edu/data/use ），注明数据来源 Cornell Lab of
  Ornithology eBird；**再分发与署名的具体格式：待确认**。

### eBird Status & Trends（迁徙地图数据）
- **用到的部分**：鸟种迁徙热力图（2023 按周数据）。数据不进发布包，
  由作者服务器 migration.birdtrace.org 按需提供（瘦客户端，见
  `app/core/migration.py`），本端不做再分发。
- **许可/条款**：**待确认** —— 需确认经自有服务器转供 S&T 派生视图
  是否满足 eBird S&T 的使用条款。

### 《中国观鸟年报》中文名
- **用到的部分**：鸟种中文俗名对照（`cn_name_overrides.json` 等）。
- **许可/条款**：**待确认** —— 需确认署名方式与再分发条款；署名
  《中国观鸟年报》（中国观鸟记录中心）必须保留。

### IUCN 红色名录保护等级
- **用到的部分**：鸟种受威胁等级（`iucn_status.json`，随包分发）。
- **许可/条款**：须注明来源 IUCN Red List of Threatened Species；
  **再分发条款：待确认**。

### 高德开放平台（AMap，在线服务，不随包分发）
- **用到的部分**：地图底图栅格瓦片（webst01–04.is.autonavi.com）、
  高德 JS API（webapi.amap.com，用户切换地图引擎时）、地名搜索
  （restapi.amap.com，用户搜索地名时）。Key 由用户自备（设置页填写）。
- **许可/条款**：遵守《高德开放平台服务条款》，按其要求在地图上
  保留高德署名；**面向开源分发时的条款适用：待确认**。

### 阿里 DataV 开放数据（中国省市边界 GeoJSON）
- **用到的部分**：省界数据 `assets/map/china_provinces.json`（发布包内置，
  仓库不含；来源 https://geo.datav.aliyun.com/areas_v3/bound/100000_full.json ）。
- **许可/条款**：**待确认** —— DataV 开放数据的再分发条款需核实。

## 随包分发的代码库

| 组件 | 版本（开发环境实测） | 许可 | 出处 |
|---|---|---|---|
| PySide6 + Shiboken6（Qt 6） | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only（另有 Qt 商业许可；本项目按 LGPLv3 动态链接使用） | requirements.txt |
| ONNX Runtime（DirectML） | 1.24.4 | MIT | requirements.txt |
| numpy | 2.5.4 | BSD-3-Clause（捆绑表达式另含 0BSD/MIT/Zlib/CC0-1.0 组件） | requirements.txt |
| Pillow | 13.0.0 | MIT-CMU | requirements.txt |
| pillow-heif | 1.8.1 | BSD-3-Clause | requirements.txt |
| pypinyin | 0.55.0 | MIT | requirements.txt |
| Babel | 2.18.0 | BSD-3-Clause | requirements.txt |
| rawpy | 0.27.1 | MIT（其捆绑的底层 LibRaw 许可：**待确认**，按 rawpy 发布物条款随包传递） | requirements.txt |
| blake3 | 1.0.11 | CC0-1.0 OR Apache-2.0 | requirements.txt |
| MapLibre GL JS | 5.9.0 | BSD 3-Clause（`assets/map/maplibre-gl.js`，文件头带许可声明，随包分发） | 随包资产 |
| PyInstaller | 6.22.3 | GPLv2-or-later，带特殊例外（允许用 PyInstaller 构建并分发非自由程序；**打出的成品不因此受 GPL 约束**）。仅构建工具，不随成品分发 | 打包用 |

上表 pip 依赖的许可字段取自开发机 `.venv` 内各包 `dist-info/METADATA`，
版本为开发环境当前锁定值；新版本请以对应 PyPI 页面的许可声明为准。

## 系统字体与图标（不随包分发）

- **界面图标**：`app/theme/icons.py` 调用 Windows 自带的图标字体
  （Segoe Fluent Icons / Segoe MDL2 Assets）绘制单色矢量图标，不往包里带
  任何图标文件；这些字体是 Windows 操作系统的一部分，随系统许可。
- **年鉴 / 作品集 PDF 与界面文字**：使用 Windows 系统中文字体，导出 PDF 时
  由 QPdfWriter 子集嵌入；本项目**不内嵌、不再分发任何字体文件**。
  （若未来内嵌开源中文字体，必须在本文件补上该字体的许可条目。）

## 未随包分发的内容

- `assets/models/**` 与大部分 `assets/data/**`、`assets/map/china_provinces.json`：
  由构建者自备（见 README「从源码构建」），发布包外置于 `assets/`。
- `app/core/credentials_local.py`（高德 / Cloudflare 等个人凭据）：
  gitignore 排除，只存在于构建者本机；**公开构建一律不带内置凭据**
  （见 [SECURITY.md](SECURITY.md)）。
