# NOTICE — 第三方组件与数据来源

本项目（鸟迹 BirdTrace for Windows）的**源码**以 **AGPL-3.0**（见 [LICENSE](LICENSE)）许可。
识别管线移植自同为 AGPL-3.0 的 SuperPicky，因此本项目选择兼容的 copyleft 许可。

软件免费、开源、非商业；本文件各条目均核对过官方条款（2026-12-13），未能核实的
已如实标注，条目后附来源链接。

软件是便携版整体分发的：第三方**代码库**随包分发（下表标"随包分发"）；
**模型与数据**在发布包里外置于 `assets/`（本源码仓库不含，见
[README](README.md)「从源码构建」）；**在线服务**只在用户使用对应功能时按需访问。

## 识别模型与算法来源

### SuperPicky（慧眼选鸟）
- **用到的部分**：识别管线的移植来源——检测→方形裁剪→分类→关键点→地区先验
  重排各环节做法、连拍分组（burst grouping）思路；`assets/models/cub200_keypoint.onnx`
  关键点模型来自 SuperPicky 作者（`app/ai/keypoints.py`）。选片清晰度评分算法
  （头部锐度 Tenengrad + 尺寸补偿 + ISO 折算，`app/core/sharpness.py`）移植自
  SuperPicky `core/keypoint_detector.py` 与 `core/iso_sharpness.py`。
- **许可**：AGPL-3.0（仓库 LICENSE 原文，GitHub 已归档，归档不影响许可效力）。
  本项目对其衍生（管线移植部分）因此以 AGPL-3.0 发布；分发须保留许可与来源声明。
- **落实方式**：本文件与「关于」对话框署名；随包 `cub200_keypoint.onnx` /
  `.onnx.data` 的来源、权重来源与许可不确定性见下文「CUB-200 关键点模型」。
- 来源： https://github.com/superpickyapp/SuperPicky 、
  https://github.com/jamesphotography/SuperPicky （核对版本 `v4.6.4-rc12` @
  `9aa383d52841629ebc4034e3aa78276b92f677be`；LICENSE：AGPL-3.0）

### CUB-200 关键点模型（`cub200_keypoint.onnx` + `.onnx.data`）
- **用到的部分**：`assets/models/cub200_keypoint.onnx` 与
  `assets/models/cub200_keypoint.onnx.data`（眼点/喙关键点检测，供
  `app/ai/keypoints.py` 的眼锚定取景与自动评星头部锐度使用；随发布包分发）。
  二者由 `cub200_keypoint_resnet50_slim.pth` 经 `tools/export_keypoint_onnx.py`
  转换为 ONNX（opset 18，权重外置为同目录 `.data`），转换流程与完整性校验见
  [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md)。
- **来源 / 权重来源**：
  - 源权重 `cub200_keypoint_resnet50_slim.pth` 来自 SuperPicky 的 Hugging Face
    模型仓库 `https://huggingface.co/jamesphotography/SuperPicky-models`
    （文件 SHA-256 `25bee11a4846e9065185bf22512e0ce4f81a62da79aece8f1683209f375904a6`）；
    网络结构来自 SuperPicky `core/keypoint_detector.py` 的 `PartLocalizer`
    （ResNet-50 backbone + MLP head）。
  - 上游项目说明该模型使用 **CUB-200**（Caltech-UCSD Birds）数据训练；
    门禁核实按 **CUB-200-2011** 数据集条款评估，记录见
    [docs/GATE_10_SUPERPICKY.md](docs/GATE_10_SUPERPICKY.md)。
  - 本仓库与发布包均**不包含** `.pth` 源权重；发布包只包含转换后的
    `cub200_keypoint.onnx` 与 `cub200_keypoint.onnx.data`。
- **已知许可条件**：
  - SuperPicky 代码仓库的 LICENSE 为 **AGPL-3.0**；其模型文件的 Hugging Face
    仓库页面标注的许可为 **gpl-3.0**（截至 2026-12-19 门禁核对时）；SuperPicky
    公开发布版随软件公开分发该权重。
  - CUB-200 / CUB-200-2011 数据集官方页面说明：数据集创作者不拥有这些图像的
    版权，图像的使用**限于非商业研究与教育用途**
    （"Their use is restricted to non-commercial research and educational purposes"）。
  - 上游未提供独立的模型权重许可全文，也未提供训练数据授权证明。
- **许可不确定之处（如实披露）**：
  - Hugging Face 的 `gpl-3.0` 标签与 SuperPicky 的 AGPL-3.0 代码许可是否、
    以及如何适用于模型权重本身，上游没有单独说明；模型权重的许可条件在
    法律上并不清晰。
  - CUB-200 数据集仅限非商业研究/教育使用，图像版权归原拍摄者；训练数据的
    完整授权链，以及“模型权重是否构成数据集的衍生作品”，在法律上均无定论。
  - 上游 SuperPicky 曾公开分发该权重，不构成对下游使用者的额外再许可或
    权利瑕疵担保。
  - 因此本项目**不声称**已取得该模型权重的完整许可，也不声称相关许可风险
    已消除；维护者在知悉上述风险后于 2026-12-19 决定维持随包分发现状
    （见 `docs/GATE_10_SUPERPICKY.md`），本说明不构成法律意见。
- **分发与使用限制**：
  - 该模型仅随本项目用于**非商业、研究/教育**用途；不得用于商业目的，
    不得假定可以再分发、再许可或用于商业模型训练。
  - 再分发包含该模型的本项目发布包时，必须保留本 NOTICE 的出处、许可说明
    与不确定性披露，不得改写成“已完全获得许可”的表述。
  - 如需商业使用或需要明确权属，请自行取得相关权利人的许可，或替换/移除
    `cub200_keypoint.onnx` 与 `cub200_keypoint.onnx.data`（届时依赖关键点的
    功能将降级）。
  - 本项目不随包分发 CUB-200 数据集或其图像；该模型按“现状”提供，不附带
    任何明示或默示担保。

### BirdTrace（Android 版，by WarDen）
- **用到的部分**：`birdtrace.apk` 内的识别主模型 FastViT-MA36（10480 类）、
  鸟体检测 YOLO 模型，以及 `labels.json`、`species_catalog.json`、
  `geo_prior.sqlite`、`regions.json`、`model_manifest.properties` 等数据，
  经 `tools/extract_assets.py` 从 APK 提取（仓库不含这些文件）。
- **许可**：经 BirdTrace（WarDen）作者**同意**，上述模型与数据随本 Windows 版
  公开再分发，无附加条件。
- 来源： BirdTrace（Android 版，by WarDen）

### TOPIQ-IAA（照片美学评分模型，来自 IQA-PyTorch）
- **用到的部分**：`assets/models/AestheticTOPIQ_fp16.onnx`（随发布包分发；
  整图美学评分 1–10 分，用于查重组内辅助排序；输入 384×384）。模型权重
  来自上游 `cfanet_iaa_ava_res50-3cd62bb3.pth`（Hugging Face
  `chaofengc/IQA-PyTorch-Weights`，在 AVA 美学数据集训练），由
  `tools/export_aesthetic_onnx.py` 以 pyiqa/torch 机械转换导出
  （PyTorch→ONNX，fp16 量化、输入输出保持 fp32）。
- **许可**：模型权重 **CC BY-NC-SA 4.0**（非商业、署名、相同方式共享）；
  **模型文件独立按 CC BY-NC-SA 4.0 授权，不随本项目的 AGPL-3.0 覆盖**
  （本项目源码 AGPL-3.0，模型除外）；本项目为免费、非商业分发。
  上游代码许可 PolyForm Noncommercial 1.0.0
  （`Required Notice: Copyright (c) 2022 Chaofeng Chen`）——代码仅构建期
  使用、不随包分发，该 Required Notice 随本文件保留。
- **署名**：IQA-PyTorch Copyright (c) 2022 Chaofeng Chen；论文
  Chen, C., et al. "TOPIQ: A Top-down Approach from Semantics to
  Distortions for Image Quality Assessment", IEEE TIP 2024
  （arXiv:2308.03060）。
- **落实方式**：本文件随包分发（包根 NOTICE.md）；「关于」对话框署名；
  包内 `licenses/CC-BY-NC-SA-4.0.txt` 附许可全文；打包门禁校验
  （`packaging/make_release.py` 的 `verify_model_attributions`）。
- 来源： https://github.com/chaofengc/IQA-PyTorch 、
  https://huggingface.co/chaofengc/IQA-PyTorch-Weights 、
  https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode 、
  https://arxiv.org/abs/2308.03060

## 数据来源

### eBird 分类体系与地区鸟种清单（Cornell Lab of Ornithology）
- **用到的部分**：鸟种分类体系（eBird/Clements v2025，随包的
  `species_catalog.json` 等）；503 个可选拍摄地区的鸟种清单
  （`assets/data/sp_regions.json`，仓库内，由 `tools/export_sp_regions.py`
  经 eBird API 的地区物种清单端点 `api.ebird.org/v2/product/spplist` 抓取生成）。
- **许可/条款**：eBird Data Access Terms of Use 与 eBird API Terms of Use——
  数据免费供**非商业**用途；随包的派生清单按条款要求附带与本条相同的条款说明；
  使用时须署名 eBird.org 并尽可能回链。本项目免费、非商业，按上述条件使用。
- **引用/署名**： Cornell Lab of Ornithology eBird（ https://ebird.org ）；
  分类体系引用格式（以对应版本页为准）：
  Clements, J. F., et al. The eBird/Clements checklist of Birds of the World:
  v2025. Downloaded from https://www.birds.cornell.edu/clementschecklist/download/
- 来源： https://www.birds.cornell.edu/home/ebird-data-access-terms-of-use/ 、
  https://www.birds.cornell.edu/home/ebird-api-terms-of-use/ 、
  https://www.birds.cornell.edu/clementschecklist/introduction/updateindex/october-2025/2026-citation-checklist-downloads/

### eBird Status & Trends（迁徙地图数据）
- **用到的部分**：鸟种迁徙热力图（2023 按周数据）。数据不进发布包，
  由 migration.birdtrace.org 按需提供（瘦客户端，见
  `app/core/migration.py`；服务端不在本仓库），本端只下载、不再分发。
- **许可/条款**：eBird S&T Products Terms of Use——非商业用途可用；
  数据产品的再分发须经 Cornell Lab 书面许可；展示其数据须带来源声明。
  本端只下载到本地使用、不再分发，不触发其再分发限制；向本端转供数据的
  服务器侧授权安排属于该服务（migration.birdtrace.org）的运营者。
- **引用/署名**：迁徙图界面显示来源声明
  "This material uses data from the eBird Status and Trends Project at the
  Cornell Lab of Ornithology, eBird.org."；数据引用
  Fink, D., et al. 2024. eBird Status and Trends, Data Version: 2023;
  Released: 2025. Cornell Lab of Ornithology, Ithaca, New York.
  https://doi.org/10.2173/WZTW8903 （完整作者名单见官方引用页）。
- 来源： https://science.ebird.org/status-and-trends/products-access-terms-of-use 、
  https://science.ebird.org/status-and-trends/recommended-citation

### 《中国观鸟年报》中文名
- **用到的部分**：鸟种中文俗名对照（`cn_name_overrides.json` 等）。
- **许可/条款**：版权归《中国观鸟年报》（中国观鸟记录中心）；记录中心服务协议
  要求非商业使用、转载署名（用户贡献数据以 CC BY-NC-SA 4.0 授权）。本项目
  免费、非商业、署名随本文件与「关于」对话框保留，符合其非商业使用框架。
  现行年报版本的正式再分发条款未能核实到官方文本，特此如实说明。
- **署名**：《中国观鸟年报》（中国观鸟记录中心， https://www.birdreport.cn ）
- 来源： https://www.birdreport.cn/home/terms/page.html （服务协议第 6 条知识产权）、
  https://www.chinabirdnet.org/document/china_bird_list_v3.0.pdf （年报版权声明示例）、
  https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode.zh-Hans

### IUCN 红色名录保护等级
- **用到的部分**：鸟种受威胁等级码（`iucn_status.json`，每个鸟种一个
  2 字母 Red List 等级码，如 EN/VU/LC；不包含种群趋势等其它数据）。
  所用版本见 `iucn_meta.json`（当前为 **Version 2026-2**），「关于」页
  与设置页也注明版本与出处。等级数据全部取自官方 IUCN 发布；与 eBird
  鸟种库的对应关系以 **AviList v2026 对应表**为准（见下节，eBird 物种
  代码直连 IUCN 评估条目编号），其余 9 条用仓库里的学名对照表
  `tools/iucn_name_aliases.json`（每条都用 GBIF 物种名录核对过）补充，
  仍无法对应的鸟种（约 2%，多为 eBird 新拆分种）不显示等级。
- **来源与引用**：通过 **IUCN Red List 官方 API**
  （ https://api.iucnredlist.org/api/v4 ）取得，引用格式：
  IUCN 2026. IUCN Red List of Threatened Species. Version 2026-2.
  https://www.iucnredlist.org
- **用途**：免费、非商业的开源软件，用于展示用户所拍鸟种的保护等级
  （保护/教育用途）；使用该数据不构成 IUCN 对本软件的认可。
- **自行构建**：从源码构建者须按上文方式自行生成该文件（见 README
  「从源码构建」）。
- 来源： https://www.iucnredlist.org/terms/terms-of-use 、
  https://api.iucnredlist.org/

### AviList v2026（鸟种代码 ↔ IUCN 评估条目对应表）
- **用到的部分**：仅「对应关系」——从 AviList v2026 官方表格的 species
  行提取 Cornell（eBird）物种代码 → BirdLife DataZone 资料页编号
  （= IUCN `sis_taxon_id`）的子集，存为仓库内构建工具数据
  `tools/avilist_iucn_crosswalk.json`，由
  `tools/build_iucn_status.py` 在构建等级表时使用；**不含 AviList 的
  分类学内容，也不含保护等级**（等级一律取官方 IUCN 数据）。对应表
  本身不随发布包分发，仅存在于源码仓库。
- **许可/条款**：**CC BY 4.0**。衍生数据（上述对应表子集）按许可要求
  署名如下；「关于」页在显示保护等级时也一并注明。
- **署名**：AviList Core Team. 2026. AviList: The Global Avian
  Checklist, v2026. https://doi.org/10.2173/avilist.v2026
- 来源： https://www.avilist.org/checklist/v2026/

### 高德开放平台（AMap，在线服务，不随包分发）
- **用到的部分**：地图底图栅格瓦片（webst01–04.is.autonavi.com，程序默认
  直接加载且不带 Key）、高德 JS API（webapi.amap.com，用户切换地图引擎时）、
  地名搜索（restapi.amap.com，用户搜索地名时）。Key 由用户自备（设置页填写）。
- **许可/条款**：《高德开放平台服务条款》。经逐条核对：**(a) 免 Key 直连
  autonavi 瓦片**——条款中未找到任何允许该用法的明文条款，且第 3.5 条
  （不得直接存储、缓存或技术手段抓取、使用本服务内部数据、图片等相关内容）、
  第 7.3 条（禁止爬取、存储、缓存、下载、镜像、复制、二次包装等）、
  第 4.12.2 条（禁止以非经授权的工具或服务接入）、第 4.12.9 条（禁止开发
  重现或复制高德地图服务的产品）按文义覆盖该用法；条款也没有针对开源
  软件分发的专门豁免。**本项目保留该默认底图并在此如实披露其条款状态**；
  如需完全按条款使用，可在设置页把地图引擎切换到高德官方 JS 引擎
  （Key 需自行申请）。**(b)(c) 用户自备 Key 使用 JS API / Web 服务 API**——
  由用户与高德成立各自授权，本项目不内置任何 Key，符合第 4.5 条
  （一 Key 一应用）要求；地图页面按第 7.7 条保留署名
  「本服务来源于'高德地图'」。
- 来源： https://lbs.amap.com/home/terms/

### 阿里 DataV 开放数据（中国省市边界 GeoJSON）
- **用到的部分**：省界数据 `assets/map/china_provinces.json`（发布包内置，
  仓库不含；来源 https://geo.datav.aliyun.com/areas_v3/bound/100000_full.json ）。
- **许可/条款**：阿里云官方文档明文「DataV.GeoAtlas 工具中的数据来自高德
  开放平台，仅供学习和交流使用」「如有版权相关问题，请前往高德开放平台进行
  确认」——版权在高德，**未见允许随软件再分发的官方条款**。**本项目保留该
  文件并在此如实披露其条款状态**；该文件可由构建者自行更换为其它边界数据源。
- 来源： https://help.aliyun.com/zh/datav/datav-7-0/user-guide/datav-geoatlas-widgets

## 在线服务

### GitHub Releases（数据包更新，本仓库 data-latest 标签）
- **用到的部分**：数据包「检查更新」的内置服务地址（`app/core/data_pack.py`
  的 `DEFAULT_DATA_URL`）：本仓库
  https://github.com/passant2000/birdtrace-win/releases/download/data-latest/
  发布下的 `datapack-manifest.json` 清单与数据包 zip。请求自带
  `User-Agent: BirdTrace-Win/<版本>`，只下载清单与数据包文件，不上传
  任何本机数据。
- **现状**：数据包发布走该仓库专用的 `data-latest` Release 标签，与软件
  版本发布解耦（软件发新版不影响数据包检查）。首个数据包发布之前，
  用户点「检查更新」，或开启设置里默认关闭的「自动检查更新」（开着时
  启动后后台查一次），会提示当前没有可更新的数据包（远端清单 HTTP 404），
  属正常；发布后不用换版本即可使用；也可在设置页自填镜像地址。
- 来源： https://github.com/passant2000/birdtrace-win/releases/download/data-latest/

### Cloudflare Pages（网站「同步到云端」，用户自己的账号）
- **用到的部分**：用户把生成的静态网站发布到自己的 Cloudflare Pages 项目时，
  程序用**用户在设置页自填**的凭据访问 `api.cloudflare.com`；本项目不内置
  任何 Cloudflare 凭据。
- **说明**：程序不会访问维护者地址 `https://birdtrace.pages.dev`，也不再
  把它作为设置页「网站地址」的预填示例或静态站的默认回退地址。设置页
  「网站地址」留空时，生成的静态站（canonical/OG/sitemap/robots）使用
  中性占位地址；同步成功后程序会把接口返回的真实部署网址（可能是带随机
  后缀的 `*.pages.dev` 或你绑定的自定义域名）自动写入「网站地址」。
- 来源： https://developers.cloudflare.com/pages/ 、 https://api.cloudflare.com

## 随包分发的代码库

| 组件 | 版本（开发环境实测） | 许可 | 出处 |
|---|---|---|---|
| PySide6 + Shiboken6（Qt 6） | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only（另有 Qt 商业许可；本项目按 LGPLv3 动态链接使用，义务见下） | requirements.txt |
| FFmpeg（Qt Multimedia 的 FFmpeg 后端，含 avcodec / avformat / avutil / swresample / swscale 动态库与 `plugins/multimedia/ffmpegmediaplugin.dll`） | 9.0.1 | LGPL-2.1-or-later（随 PySide6 / Qt Multimedia 动态链接分发，非独立引入） | 随 PySide6 6.12.0 分发，来源 https://ffmpeg.org/ |
| ONNX Runtime（DirectML） | 1.24.4 | MIT | requirements.txt |
| numpy | 2.5.4 | BSD-3-Clause（捆绑表达式另含 0BSD/MIT/Zlib/CC0-1.0 组件） | requirements.txt |
| Pillow | 13.0.0 | MIT-CMU | requirements.txt |
| pillow-heif | 1.8.1 | BSD-3-Clause | requirements.txt |
| pypinyin | 0.55.0 | MIT | requirements.txt |
| Babel | 2.18.0 | BSD-3-Clause | requirements.txt |
| rawpy | 0.27.1 | MIT（© 2014 Maik Riechert）；其捆绑的底层 LibRaw 为 LGPL-2.1 / CDDL-1.0 双许可（官方仓库 LICENSE.LGPL / LICENSE.CDDL；wheel 默认不含 GPL demosaic pack 代码），包内 `licenses/rawpy-*/` 随包保留 rawpy 许可与 `LICENSE.LibRaw`、LibRaw 源码可自官方获取 | requirements.txt |
| blake3 | 1.0.11 | CC0-1.0 OR Apache-2.0 | requirements.txt |
| MapLibre GL JS | 5.9.0 | BSD 3-Clause（Copyright (c) 2023, MapLibre contributors；`assets/map/maplibre-gl.js`，文件头带许可声明，随包分发时保留） | 随包资产 |
| PyInstaller | 6.22.3 | GPLv2-or-later + 引导程序例外（允许把引导程序嵌入任意程序并无限制分发该组合，成品不因此受 GPL 约束）；运行时钩子与附加运行时模块为 Apache-2.0。引导程序与运行时钩子会嵌入成品，声明随本文件保留 | 打包用 |

**PySide6 的 LGPLv3 义务**（Qt 官方说明，本项目以动态链接满足）：应用可不以 LGPL
开源（"work that uses the library"）；用户可替换/重链包内 Qt 库；发布包内
`licenses/` 目录随包附 `LGPL-3.0.txt` 与 `GPL-3.0.txt` 全文（以及各第三方依赖的
许可文本，索引见 `licenses/README.txt`），并在关于对话框显著声明使用 Qt for Python；
指明库源码获取途径（ https://pypi.org/project/PySide6/ 、
https://doc.qt.io/qtforpython-6/ ）。
来源： https://www.qt.io/development/open-source-lgpl-obligations 、
https://pypi.org/project/PySide6/ 。

上表 pip 依赖的许可字段取自开发机 `.venv` 内各包 `dist-info/METADATA`
（rawpy / MapLibre / PyInstaller 另经官方仓库原文核实）；版本为开发环境当前
锁定值；新版本请以对应 PyPI 页面的许可声明为准。

## 示例库与截图中的照片

示例库与 README 等文档截图里出现的照片，版权归本项目作者所有，仅随本
软件用于功能演示，不得单独转载或另作他用。

## 系统字体与图标（不随包分发）

- **界面图标**：`app/theme/icons.py` 调用 Windows 自带的图标字体
  （Segoe Fluent Icons / Segoe MDL2 Assets）绘制单色矢量图标，不往包里带
  任何图标文件；这些字体是 Windows 操作系统的一部分，随系统许可。
- **年鉴 / 作品集 PDF 与界面文字**：使用 Windows 系统中文字体，导出 PDF 时
  由 QPdfWriter 子集嵌入；本项目**不内嵌、不再分发任何字体文件**。
  （若未来内嵌开源中文字体，必须在本文件补上该字体的许可条目。）

## 本地凭据、隐私与授权残余风险（如实披露）

- **公开版与个人包的凭据差异**：公开构建（`--public`）不含 `credentials_local` /
  `credentials_map_local` 等内置凭据，也不会在 PYZ 字符串常量里出现构建机 Key；
  个人构建可把构建机本地凭据打进包内（仅限自用，不得公开分发）。本项目不把
  这一差异表述为"无风险"，用户应只在可信设备上使用个人构建。
- **本地存储不是加密**：高德 Key、Cloudflare Account ID / Token 等第三方服务
  凭据保存在本机图库 SQLite 数据库的设置表中；Cloudflare Token 仅做可逆的
  简单混淆（XOR + Base64，属于编码/混淆而非加密），任何能读取图库或程序目录
  文件的人都可能还原凭据。按 2026-12-16 拍板维持现状：不轮换已有 Key、不重构
  凭据存储、不将混淆称为加密；设置页显示相应说明行。
- **高德免 Key 瓦片与随包省界数据**：默认地图引擎直接加载高德免 Key 栅格瓦片，
  随包分发 `assets/map/china_provinces.json`（阿里 DataV 转高德边界数据）；两者
  均未见允许再分发的明文授权条款，存在授权风险。按 2026-12-16 拍板维持现状并
  持续披露，不更换默认地图/省界、不改用户可见行为，也不宣称授权风险已消除。
  内部例外清单 `packaging/license_exceptions.json` 仅记录已接受风险
  （internal accepted-risk record; NOT a license grant），不自动扩展，不构成任何第三方许可；
  公开发布构建若发现组件缺许可文本且不在该清单，将直接失败。
- **静态站旧内容与缓存残余**：删除旧部署不等于清除 CDN/浏览器缓存；已访问者
  本地缓存或搜索引擎缓存无法远程收回，相关风险在设置页与同步结果中如实说明。

## 未随包分发的内容

- `assets/models/**` 与大部分 `assets/data/**`、`assets/map/china_provinces.json`：
  由构建者自备（见 README「从源码构建」与 [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md)），
  发布包外置于 `assets/`。
  其中 `assets/data/iucn_status.json`（IUCN 等级码）随发布包分发，
  来源与引用见上文 IUCN 条目；
  `china_provinces.json`（DataV/高德边界数据）随包分发、条款状态已如实披露。
- `app/core/credentials_local.py`（高德 / Cloudflare 等个人凭据）：
  gitignore 排除，只存在于构建者本机；**公开构建一律不带内置凭据**
  （见 [SECURITY.md](SECURITY.md)）。
