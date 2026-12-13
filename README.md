# 鸟迹 BirdTrace for Windows

**本地优先的拍鸟人工作台——识别准、不动原图、数据跟着照片走、一键成片**。
A local-first workbench for bird photographers: accurate on-device ID,
originals untouched, data that travels with your photos, one-click
polished output.

- **识别准**：识别全程在本机完成、不联网——检测 → 裁剪 → 分类 →
  地区×月份先验重排；11171 种图鉴配中文名，把握度低自动进**待复核**，
  从 Top5 候选里确认或纠正。
- **不动原图**：默认导入方式是「引用原位置（文件不动）」，原始照片
  不移动、不修改；只有设置页里两个**默认关闭**的写回开关（星级写回、
  XMP 鸟种写回），首次开启都会弹确认，之后才会改照片文件。
- **数据跟着照片走**：确认的鸟种、无鸟标记、星级、鸟点（名+经纬度）
  存在照片文件夹旁的 `.birdtrace.json` 里，照片文件夹拷到哪标注跟到哪
  （作品集是库内策展，不随这个文件走）。
- **一键成片**：单张/批量分享卡、今日收获卡、A4 年度年鉴 PDF、双语
  静态展示站（本地输出，或用你自己的 Cloudflare 凭据同步到云端）、
  照片导出与 eBird 兼容 CSV，都是界面里的现成入口。

**BirdTrace for Windows** is a local-first desktop app for bird photographers:
offline AI bird species identification, culling with star ratings and
keep/pending/reject marks, a life list with a year-in-review, share cards,
a static website exporter and a printable yearbook PDF. Recognition runs
100% on your machine — photos never leave it unless you explicitly publish
them. 中文说明见下。

---

## 这是什么 · 给谁用

**鸟迹**是给鸟类摄影爱好者（拍鸟人）用的 Windows 桌面软件：把一批鸟照
导进来，后台自动完成**本地 AI 鸟种识别**，再用星级和
**保留 / 待定 / 拒绝** 三态标记选出代表作，沉淀成**观鸟生涯**（个人首见、
年度回顾、年鉴），一键做出**分享卡、个人展示网站和可打印的年度年鉴**。

- 照片和标注全部留在本机，识别不联网、无账号、无遥测；
- 中文界面为主（可切英文），11171 种图鉴配中文名/拼音搜索；
- 绿色便携版，解压即用，原始照片永不移动、修改或删除。

## 核心能力

- **本地识别**：检测 → 裁剪 → 分类 → 地区×月份先验重排（503 个可选拍摄
  地区）；一张照片多只鸟生成多条鸟种记录；把握度低自动进**待复核**，
  从 Top5 候选里确认或纠正；另有 **AI 美学评分**与连拍自动分组。
- **选片**：过片模式逐张打标记（星级 1–5、保留/待定/拒绝），批量标记、
  待复核快捷键；星级可**写回照片文件**（XMP/EXIF），也可从照片读入。
- **观鸟生涯**：时间线按年月浏览（首见角标）、鸟种库图鉴（11171 种，
  中文名/拼音/学名/英文搜索，IUCN 保护等级）、统计图表、年度回顾
  （逐月柱图 / 今年新种 / 年度十八图 / 足迹地图）、鸟点地图。
- **分享**：单张/批量分享卡（「个人第 N 种鸟」、署名、浅深主题，
  复制或存 PNG）；eBird 兼容的观鸟记录 CSV 导出；视频播放与抽帧。
- **静态网站**：一键生成双语展示站（本地输出，或用你自己的 Cloudflare
  凭据「同步到云端」发布）。
- **年度年鉴**：A4 PDF 导出（浅/深主题、两种封面样式），带进度可取消。

## 截图

> 截图待补充。计划放置（尚未入库）：
> `docs/images/home.png`（首页）· `timeline.png`（时间线）·
> `viewer.png`（大图查看器）· `yearbook.png`（年度年鉴）。

## 下载与快速开始

1. 到 [Releases](https://github.com/passant2000/birdtrace-win/releases)
   下载 **portable zip**，解压即用——没有安装器，不写注册表。
2. 第一次启动时 Windows Defender / SmartScreen 会对新 exe 完整扫描一遍，
   **首次打开会慢几十秒**，属正常，之后就是秒开。
3. 双击 `鸟迹BirdTrace.exe`。照片库默认建在 `文档\BirdTraceWin`
   （数据库 + 缩略图 + 自动备份），导入时选"引用原位置"则原始照片
   一律不动。
4. 默认地图是免 Key 的高德栅格瓦片，切到高德 JS 引擎或用地名搜索才需要
   在设置页自填高德 Key（源码与公开构建不内置任何 Key）；网站"同步到云端"
   需自填 Cloudflare 凭据；迁徙地图不用填任何凭据：数据来自作者自架的
   `migration.birdtrace.org`（服务端不在本仓库），打开某个鸟种的迁徙图时
   按鸟种代码下载（无账号、无鉴权），该服务不可用时只影响迁徙图层。
   不填也不影响识别等本地功能。

## 从源码构建

```bash
git clone https://github.com/passant2000/birdtrace-win.git
cd birdtrace-win
python -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
.venv/Scripts/python.exe -X utf8 -m app.main        # 运行（可选 --library 目录 / --no-gpu）
```

- 需要 **Python 3.14**。
- **模型与数据不在仓库**：`assets/models/**`（识别/检测/美学/关键点等
  onnx）与大部分 `assets/data/**` 被 gitignore，需要用
  `python tools/extract_assets.py <birdtrace.apk路径>` 从 **BirdTrace
  Android 版的 apk** 里提取到 `assets/`；地区名录
  `assets/data/sp_regions.json` 与静态站模板在仓库内。没有模型时界面与
  大部分功能可跑，识别不可用。
- 打便携包（**个人包**，仅限自己的构建机）：
  `.venv/Scripts/python.exe -X utf8 packaging/make_release.py`——会内置
  本机凭据（见下），只能自用，**不得公开**；产物在
  `packaging/dist/birdtrace/`（PyInstaller onedir，模型资产外置于
  旁侧 `assets/`）。
- 打**公开包**（发布用）：`.venv/Scripts/python.exe -X utf8
  packaging/make_release.py --public`（排除两个本机凭据模块，包内不含
  任何 Key），发布前必须再跑 `.venv/Scripts/python.exe -X utf8
  tools/assert_pkg_100.py --public`；两种包输出目录相同，换打另一种前
  先删掉 `packaging/dist`。
- **公开构建不得内嵌凭据**：个人凭据只放在构建机本地的
  `app/core/credentials_local.py`（已 gitignore，不入仓库）；fresh clone
  没有它，默认值为空、构建照常成功。
- 改代码请先读 [CONTRIBUTING.md](CONTRIBUTING.md)：验证脚本惯例、
  双语规则、静态检查与识别管线冻结红线都在里面。

## 隐私与数据

识别与美学评分 100% 本地推理，照片不自动上传，无遥测。哪些功能会在
什么时机访问什么服务、标注数据（含鸟点经纬度）存在哪、把照片文件夹
打包分享时会带上什么，一页纸说清：见 [docs/PRIVACY.md](docs/PRIVACY.md)。

## 参与贡献

欢迎提 Issue 与 PR：流程、环境、验证脚本写法与提交约定见
[CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证与致谢

- 本项目源码拟以 **AGPL-3.0** 许可（识别管线移植自 AGPL-3.0 的
  SuperPicky，许可证待所有者最终确认），全文见 [LICENSE](LICENSE)。
- 第三方组件与数据来源（SuperPicky、BirdTrace 模型、eBird 分类体系与
  Status & Trends、《中国观鸟年报》中文名、IUCN、高德、MapLibre、
  PySide6/Qt、onnxruntime 等）的许可与署名要求逐项列在
  [NOTICE.md](NOTICE.md)。

## 反馈渠道

- 问题与建议请走
  [GitHub Issues](https://github.com/passant2000/birdtrace-win/issues)，
  有现成模板。
- **发反馈前请注意：不要粘贴任何 API Key、令牌等凭据，也不要贴你的
  真实照片路径**；贴日志先打码。
- 安全漏洞请勿公开提交，按 [SECURITY.md](SECURITY.md) 私密报告。
