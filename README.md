# 鸟迹 BirdTrace for Windows

[![CI](https://github.com/passant2000/birdtrace-win/actions/workflows/ci.yml/badge.svg)](https://github.com/passant2000/birdtrace-win/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/passant2000/birdtrace-win?include_prereleases)](https://github.com/passant2000/birdtrace-win/releases)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

简体中文 | [English](README_EN.md)

**本地优先的拍鸟人工作台——识别准、默认不搬原图、数据跟着照片走、一键成片**。
A local-first workbench for bird photographers: accurate on-device ID,
reference-in-place import by default, data that travels with your photos,
one-click polished output.

- **识别准**：识别核心在本机完成，不依赖在线识别服务——检测 → 裁剪 →
  分类 → 地区×月份先验重排；11171 种图鉴配中文名，把握度低自动进
  **待复核**，从 Top5 候选里确认或纠正。地图瓦片、迁徙图数据、云端
  同步、检查更新等联网功能按需访问网络，见下文说明。
- **默认不搬原图**：默认导入方式是「引用原位置」，导入时不移动原照片；
  复制模式保留源文件，移动模式会改变原照片位置。只有用户主动开启
  设置页里两个**默认关闭**的写回开关（星级写回、XMP 鸟种写回；首次
  开启会弹确认），才会修改照片文件；重命名、移动、隔离区等操作也只在
  用户主动发起时按所选模式执行。
- **数据跟着照片走**：确认的鸟种、无鸟标记、星级、鸟点（名+经纬度）
  存在照片文件夹旁的 `.birdtrace.json` 里（SQLite 图库数据库是工作
  数据源，该文件是随文件夹携带的镜像/同步与恢复机制）；照片文件夹
  拷到哪，标注副本跟到哪（作品集是库内策展，不随这个文件走）。
- **一键成片**：单张/批量分享卡、今日收获卡、A4 年度年鉴 PDF、双语
  静态展示站（本地输出，或用你自己的 Cloudflare 凭据同步到云端）、
  照片导出与 eBird 兼容 CSV，都是界面里的现成入口。

**BirdTrace for Windows** is a local-first desktop app for bird photographers:
on-device AI bird species ID, culling with star ratings and
keep/pending/reject marks, a life list with a year-in-review, share cards,
a static website exporter and a printable yearbook PDF. Core recognition
runs on your machine without an online recognition service; online features
such as map tiles, migration data, cloud sync and update checks access the
network when used. Photos are not uploaded automatically; cloud sync or
manual sharing sends content only when you initiate it — see
[docs/PRIVACY.md](docs/PRIVACY.md). Full English documentation:
[README_EN.md](README_EN.md).

---

## 这是什么 · 给谁用

**鸟迹**是给鸟类摄影爱好者（拍鸟人）用的 Windows 桌面软件：把一批鸟照
导进来，后台自动完成**本地 AI 鸟种识别**，再用星级和
**保留 / 待定 / 拒绝** 三态标记选出代表作，沉淀成**观鸟生涯**（个人首见、
年度回顾、年鉴），一键做出**分享卡、个人展示网站和可打印的年度年鉴**。

- 照片和标注默认存储在本机；核心识别不依赖在线服务，核心功能无需账号。
  联网功能按需访问网络，数据范围见 [docs/PRIVACY.md](docs/PRIVACY.md)；
- 中文界面为主（可切英文），11171 种图鉴配中文名/拼音搜索；
- 绿色便携版，解压即用；默认引用导入不移动原图，复制/移动与写回、
  重命名、隔离区等操作按用户主动选择执行。

**产品原则**：简洁优先，克制增加功能。先做好现有核心流程；新功能必须有真实用户需求，并权衡用户价值、理解成本、操作成本和长期维护成本；常用功能容易发现，低频高级功能适当收纳；不以功能数量为目标。完整原则、架构红线与贡献规则见 [项目治理规范](docs/PROJECT_GOVERNANCE.md) 和 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 核心能力

- **本地识别**：检测 → 裁剪 → 分类 → 地区×月份先验重排（503 个可选拍摄
  地区）；一张照片多只鸟生成多条鸟种记录；把握度低自动进**待复核**，
  从 Top5 候选里确认或纠正；另有 **AI 美学评分**与连拍自动分组；
  不在库里的照片用**临时识别**页直接识别（多鸟/漏检可用「框选识别」
  拖框补识别），不导入。
- **选片**：过片模式逐张打标记（星级 1–5、保留/待定/拒绝），批量标记、
  待复核快捷键；导入后后台自动给出 1–3★ **建议星**（不覆盖人工星级，
  查看器/过片/导入小结可「采纳建议」）；星级可**写回照片文件**
  （XMP/EXIF），也可从照片读入。过片窗口可「自动预选」：与查重取舍共用
  分组，完全相同的文件留最早导入的一张、画面相似的只建议留一张，先预览
  再应用，Ctrl+Z 一次撤销整批。
- **查重取舍**：画面相近的照片成组并排比较，单击选中、空格标「不要」、
  回车留下其余并跳下一组，两张也能择优对比；已取舍的组不再打扰，随时
  回头再改。
- **观鸟生涯**：时间线按年月浏览（首见角标）、鸟种库图鉴（11171 种，
  中文名/拼音/学名/英文搜索）、统计图表、年度回顾（逐月柱图 /
  今年新种 / 年度十八图 / 足迹地图）、鸟点地图。
- **分享**：单张/批量分享卡（「个人第 N 种鸟」、署名、浅深主题，
  复制或存 PNG）；eBird 兼容的观鸟记录 CSV 导出；视频播放与抽帧。
- **分享视频**：时间线多选 →「分享卡…」→「生成分享视频」，输出 9:16
  竖屏（1080×1920、30fps）影集视频：片头、照片页（鸟种 · 日期 · 鸟点
  字幕）、转场与尾页署名卡；导出前可预览平台叠加层与安全区参考。
- **静态网站**：一键生成双语展示站（本地输出，或用你自己的 Cloudflare
  凭据「同步到云端」发布）。
- **年度年鉴**：A4 PDF 导出（浅/深主题、两种封面样式），带进度可取消。

> 关于 **IUCN 保护等级**：发布包包含 IUCN 红色名录各鸟种的**等级码**
> （IUCN Red List **Version 2026-2**，仅等级码，经官方 API 取得，
> 非商业使用）。与鸟种库的对应关系以 **AviList v2026** 对应表为准
> （eBird 代码直连 IUCN 评估条目，97.8%；其余 9 条用 GBIF 物种名录
> 核对的学名对照表 `tools/iucn_name_aliases.json` 补充；仍对不上的
> 多为 eBird 新拆分种，暂不显示等级）。AviList 为 CC BY 4.0，署名见
> 「关于」页与 [NOTICE.md](NOTICE.md)；从源码构建时用
> `tools/build_iucn_status.py` 和你自己的免费 IUCN 账号
> API token（环境变量 `IUCN_API_TOKEN`）生成该文件。

## 截图

**首页**：最近导入、快速开始与档案统计

![首页：最近导入、快速开始与档案统计](docs/images/08-home.webp)

**时间线**：按年月归档，缩略图带星级与「首见」角标，鸟种名来自 AI 识别

![时间线：按年月归档，缩略图带星级与首见角标](docs/images/01-timeline.webp)

**查看器**：右侧信息栏是识别结果与把握度、星级与选片标记

![查看器：识别结果与把握度、星级与选片标记](docs/images/02-viewer.webp)

**过片模式**：星标与保留/待定/拒绝一把过

![过片模式：星标与保留/待定/拒绝一把过](docs/images/05-cull.webp)

**单张分享卡**：鸟种名、日期与拍摄参数一键成卡

![单张分享卡：鸟种名、日期与拍摄参数一键成卡](docs/images/03-share-card.webp)

**今日收获卡**：把一天的记录拼成一张卡

![今日收获卡：把一天的记录拼成一张卡](docs/images/04-day-card.webp)

**静态展示网站**：一键生成可部署的双语作品站

![静态展示网站：一键生成可部署的双语作品站](docs/images/06-site-desktop.webp)

> 截图均使用作者本人的照片、仅作功能演示（版权归作者，不得单独转载，
> 见 [NOTICE.md](NOTICE.md)）；演示照片无 EXIF 拍摄日期，
> 卡上日期为导入日期。

## 下载与快速开始

1. 推荐正式版 **[BirdTrace 1.1.0](https://github.com/passant2000/birdtrace-win/releases/tag/v1.1.0)**
   （附件 `BirdTrace-1.1.0-portable-win64.zip`）。使用前请先备份照片库和
   数据库（见 [1.1.0 发布说明](packaging/发布说明-1.1.0-公开版.md)）。
   历史 RC 与测试版本（如 RC1、test12、test13）仅供追溯，不是新用户首选。
   到 [Releases](https://github.com/passant2000/birdtrace-win/releases)
   可查看全部版本；下载 portable zip 解压即用——没有安装器，不写注册表。
2. 系统要求：**Windows 10 / 11，x64**。
3. 解压到任意**可写**文件夹（例如 `D:\BirdTrace`），别放在 Program Files
   这类需要管理员权限的目录；双击 `鸟迹BirdTrace.exe` 启动。
4. 第一次启动时 Windows Defender / SmartScreen 会对新 exe 完整扫描一遍，
   **首次打开会慢几十秒**，属正常，之后就是秒开；启动后还会后台补算
   缩略图与 AI 美学分，不影响使用。
5. 照片库默认建在 `文档\BirdTraceWin`（数据库 + 缩略图 + 自动备份），
   可用启动参数 `--library <照片库目录>` 换位置；导入时选「引用原位置」
   则导入过程不移动原照片；星级/XMP 写回只在手动开启后才会修改文件。
6. 默认地图是免 Key 的高德栅格瓦片，切到高德 JS 引擎或用地名搜索才需要
   在设置页自填高德 Key（源码与公开构建不内置任何 Key）；网站"同步到云端"
   需自填 Cloudflare 凭据；迁徙地图不用填任何凭据：数据来自
   `migration.birdtrace.org`（服务端不在本仓库），打开某个鸟种的迁徙图时
   按鸟种代码下载（无账号、无鉴权），该服务不可用时只影响迁徙图层。
   不填也不影响识别等本地功能。

## 检查更新

- **软件本体不自动更新**：有新版本时到
  [Releases](https://github.com/passant2000/birdtrace-win/releases)
  下载新的 portable zip 即可，你的图库与标注不受影响。
- **数据包「检查更新」**：设置 → 数据与更新 里可手动点「检查更新」，
  也可开启「自动检查更新」（默认关闭，开着时启动后后台查一次）。内置
  更新地址指向本仓库 GitHub Releases 的专用 `data-latest` 标签
  （`https://github.com/passant2000/birdtrace-win/releases/download/data-latest/`，
  与软件版本发布解耦，软件发新版不影响数据包检查）；首个数据包发布
  之前，点了会提示当前没有可更新的数据包（HTTP 404），属正常；也可在
  设置页自填更新地址。

## 从源码构建

```bash
git clone https://github.com/passant2000/birdtrace-win.git
cd birdtrace-win
python -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
.venv/Scripts/python.exe -X utf8 -m app.main        # 运行（可选 --library 目录 / --no-gpu）
```

- 需要 **Python 3.14**。
- **保护等级数据自行生成**：从源码构建时，用
  `tools/build_iucn_status.py` 和你自己的免费 IUCN 账号 API token
  （环境变量 `IUCN_API_TOKEN`）生成 `assets/data/iucn_status.json` 与
  `iucn_meta.json`（见 `--api` 模式，或 `--input` 离线 JSON）。鸟种与
  IUCN 评估的对应关系用仓库内的 AviList v2026 对应表
  `tools/avilist_iucn_crosswalk.json`（CC BY 4.0，生成办法见该文件头注
  与 `tools/build_avilist_crosswalk.py`），其余少数用
  `tools/iucn_name_aliases.json` 补充。
- **模型与数据不在仓库**：`assets/models/**` 与大部分 `assets/data/**`
  被 gitignore。`python tools/extract_assets.py <birdtrace.apk路径>` 只提取
  **BirdTrace Android 版 APK 内含**的识别主模型
  `BirdTraceRecognitionModel.onnx`、FP32 检测模型
  `BirdTraceBirdDetector_FP32.onnx` 及标签/图鉴/地理先验等数据（同时校验
  哈希并对识别模型做 DML 兼容修正，需 `pip install onnx`）；APK **不含**
  其余打包模型，需按 [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md) 用对应
  脚本导出：`tools/export_yolo_models.py`
  （`BirdTraceBirdDetector_YOLO11lSeg.onnx`）、
  `tools/export_aesthetic_onnx.py`（`AestheticTOPIQ_fp16.onnx`）、
  `tools/export_keypoint_onnx.py`（`cub200_keypoint.onnx` + `.data`）。
  资产清单、来源、转换依赖与 SHA-256 见
  [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md)，准备完运行
  `tools/verify_model_assets.py` 做完整性+运行时加载校验。地区名录
  `assets/data/sp_regions.json` 与静态站模板在仓库内，仓库里也已有
  `assets/data/help_guide*.txt`（内置说明书）与
  `assets/data/data_manifest.json`（数据包内置清单）。发布包已含全部模型，
  只有从源码构建才需要自己准备；没有模型时界面与大部分功能可跑，
  识别不可用。
- 打便携包（**个人构建**，仅限自己的构建机）：
  `.venv/Scripts/python.exe -X utf8 packaging/make_release.py`——会把
  构建机本地的凭据模块打进包里（见下），只能自用，**不得公开**；产物在
  `packaging/dist/birdtrace/`（PyInstaller onedir，模型资产外置于
  旁侧 `assets/`）。
- 打**公开包**（发布用）：`.venv/Scripts/python.exe -X utf8
  packaging/make_release.py --public`（排除本机凭据模块，包内不含
  任何 Key），发布前必须再跑 `.venv/Scripts/python.exe -X utf8
  tools/assert_pkg_100.py --public`；公开构建产物在
  `packaging/dist-public/birdtrace/`（构建目录 `packaging/build-public/`），
  与个人构建的 `packaging/dist/birdtrace/`（构建目录 `packaging/build/`）
  相互隔离，不需要先删除个人构建产物。
- **公开构建不得内嵌凭据**：个人凭据只放在构建机本地的
  `app/core/credentials_local.py`（已 gitignore，不入仓库）；fresh clone
  没有它，默认值为空、构建照常成功。
- 改代码请先读 [CONTRIBUTING.md](CONTRIBUTING.md)：验证脚本惯例、
  双语规则、静态检查与识别管线冻结红线都在里面。

## 隐私与数据

识别与美学评分在本机推理，照片不会自动上传，核心功能无需账号。哪些
功能会在什么时机访问什么服务、标注数据（含鸟点经纬度）存在哪、把
照片文件夹打包分享时会带上什么，一页纸说清：见
[docs/PRIVACY.md](docs/PRIVACY.md)。

## 参与贡献

欢迎提 Issue 与 PR：流程、环境、验证脚本写法与提交约定见
[CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证与致谢

- 本项目以 **AGPL-3.0** 许可发布（识别管线移植自同为 AGPL-3.0 的
  SuperPicky），全文见 [LICENSE](LICENSE)；发布包根同带 `LICENSE.txt`。
- 识别 / 检测模型与名录数据来自 BirdTrace 安卓版，经其作者同意随本
  软件公开分发。
- 第三方组件与数据来源（SuperPicky、BirdTrace 模型、eBird 分类体系与
  Status & Trends、《中国观鸟年报》中文名、IUCN、AviList、高德、MapLibre、
  PySide6/Qt、onnxruntime 等）的许可与署名要求逐项列在
  [NOTICE.md](NOTICE.md)；发布包根同带 `NOTICE.md`。

## 反馈渠道

- 问题与建议请走
  [GitHub Issues](https://github.com/passant2000/birdtrace-win/issues)，
  有现成模板。
- **发反馈前请注意：不要粘贴任何 API Key、令牌等凭据，也不要贴你的
  真实照片路径**；贴日志先打码。
- 安全漏洞请勿公开提交，按 [SECURITY.md](SECURITY.md) 私密报告。
