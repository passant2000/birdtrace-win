# 参与贡献

欢迎给鸟迹提交代码。动手前先读一遍本文的约定——它们都来自这个仓库
踩过的坑，照着做能省掉大量返工。

> 关于 `docs/` 目录：这里既有当前对外文档入口（`docs/README.md`、隐私说明
> `PRIVACY.md`、截图等），也保留了历史开发、复核、整改与验收材料归档
> （例如 `docs/final_1_0_evidence/`、`docs/impl_41/` 及各类阶段报告）。
> 新增文档请按 [docs/README.md](docs/README.md) 的分类与索引规则放置并登记
> 入口；历史证据材料原则上保留用于追溯，不必为了目录整洁而搬移或删除。

## 开发环境

- Windows 10/11，**Python 3.14**（与发布一致；CI 静态检查用 3.13 也能过）。
- Git Bash / PowerShell 均可。所有命令一律**在仓库根目录**执行。
- 统一用虚拟环境里的解释器，且**先设编码**，否则中文输出会乱：

  ```bash
  export PYTHONIOENCODING=utf-8
  python -m venv .venv
  .venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
  ```

- 仓库里**不含模型与大部分数据文件**（`assets/` 大部分被 gitignore，见
  README「从源码构建」）。多数 `verify_*.py` 需要配好 `assets/` 的开发机
  才能跑；三个静态检查与 `check_secrets.py` 纯标准库，任何机器都能跑。

## 验证脚本（改动必须带验证）

每个功能/修复配一个 `tools/verify_<名字>.py`，写法照
`tools/verify_culling_fix.py`。硬性写法：

1. **自包含**：临时库与合成照片一律放 `data/_<名字>/`（`data/` 已
   gitignore，不入仓库），脚本结束时整个删除；
2. **合成图片**：用 Pillow 现画，绝不依赖任何真实照片；
3. **真实窗口平台**：不要设 `QT_QPA_PLATFORM`，按真实桌面窗口跑
   （过程中会短暂弹窗），也不跑识别模型；
4. **绝不碰开发者的真实图库**（`文档\BirdTraceWin`）——一切读写都在
   `data/_<名字>/` 临时库里；
5. 断言用 `check(cond, msg)` 打印 `✓`/`✗`，收尾统计，**有失败退出码非 0**
   （`sys.exit(1)`）；全过打印 `ALL PASS`。

回归批跑用各人本机的 `data/_run_verify.py`（不入 git）：
`python data/_run_verify.py <日志> ALL` 或指定脚本名。

## 静态检查（提交前四件套，均为纯标准库、只读）

```bash
.venv/Scripts/python.exe -X utf8 tools/check_undef_names.py    # 未定义名字，基线 0
.venv/Scripts/python.exe -X utf8 tools/check_dead_code.py      # 死代码，基线 0
.venv/Scripts/python.exe -X utf8 tools/check_i18n_static.py    # 裸中文，须 CLEAN
.venv/Scripts/python.exe -X utf8 tools/check_secrets.py        # 明文密钥，基线 0
```

任何**新增命中**都不允许进仓库（历史基线见各脚本文件头 docstring）。
`check_undef_names.py` 抓的是"槽函数漏导入 → 按钮点了没反应"这类运行期
极难定位的问题；`check_dead_code.py` 抓"断言写在 return 之后 → 验证脚本
看似全绿实际什么都没验"——本仓库真踩过，请认真跑。

## 国际化规则

- **所有界面文字一律内联双语**：`t("中文", "English")`（来自 `app.i18n`；
  页面里已有 `self.t` 的沿用）。带数量用 `tn(中, 英单, 英复, n)`，
  物种名用 `sname(cn, en)`。没有 key 表，中英对照在调用处一目了然。
- **模块级常量**（如表格列名、文案字典）存 `(中, 英)` 元组，在显示处
  `t(*pair)` 展开——不要在 import 时就调 `t()`（语言切换靠整窗重建，
  提前求值会固化一种语言）。
- 数据比对值、日志行、QSS 样式串等**合法的非界面中文**，行尾加
  `# i18n:ok` 豁免；新增对话框/页面要在 `tools/verify_i18n.py` 登记，
  并跑 `check_i18n_static.py` 到 CLEAN。

## 识别管线冻结（红线）

`app/ai/**`、`app/core/worker.py`、`app/core/aesthetic_worker.py`
是**冻结区**：模型输入输出、预处理、阈值等都是实验定过的精度敏感参数
（对照实验与结论在 `data/` 的诊断记录与各文件头注释里），随手"优化"会
直接掉准确率。新功能一律**只调现成接口**，不进冻结文件改实现。
确实要动，先开 Issue 说明动机与实验方案。

## 新增分享卡版式 / 导出器

对外可贡献的扩展集中在三块：分享卡与今日收获卡（`app/core/sharecard.py`）、
年鉴（`app/core/yearbook.py`，与分享卡是两套独立机制）、导出向导
（`app/core/exporter.py`）。改动按下面步骤走，验证一律真实窗口跑
（见「验证脚本」节）。

### 分享卡版式

- 版式与主题的定义集中在 `app/core/sharecard.py`：
  - 固定版式表 `XHS_LAYOUTS`：键是版式名（现 `"3:5"` / `"3:4"` 两档），
    值为 `(设计总高, 照片区高)`；布局与字体按设计宽 `DESIGN_W`（1600）
    绘制。`"classic"` 不在这张表里——它是照片比例自适应的历史版式。
  - 主题表 `THEMES`：现 `"light"` / `"dark"` 两套色板。
  - 输出尺寸不由版式决定：界面分辨率档（标准 2000 / 高清 3000 / 原图）
    经 `render_card(…, width=…, layout=…)` 的 `width` 传入，整卡按
    `width / DESIGN_W` 等比放大（原图档卡宽=照片像素宽，下限 1200）。
- 界面上的版式下拉**不是自动生成的**，加版式要同步改两处对话框：
  - `app/ui/share_dialog.py`：`lay_seg` 段控件选项（自动/竖 3:5/横 3:4/
    经典）与渲染处 `("auto", "3:5", "3:4", "classic")` 下标→版式串映射；
  - `app/ui/batch_share_dialog.py`：同款段控件与同一下标映射。
  记忆值存的是段控件下标——优先把新档**追加在末尾**，往中间插会让
  旧记忆值错位。
- 新增一个固定版式的步骤：
  1. `sharecard.py` 的 `XHS_LAYOUTS` 加一行 `(总高, 照片区高)`；
  2. 检查 `render_card` 里的 `compact`（现只对 `"3:5"` 压 meta 行，
     走 `META_TALL` 手工偏移表）与 `resolve_layout`（`"auto"` 现只在
     3:5/3:4 两档间按裁切量择优）是否需要照顾新档；
  3. 两个对话框各加选项与下标映射；
  4. 验证：`tools/verify_share_layout.py`（几何断言，width=1600 时可
     精确预测，新档补对应断言），另跑 `tools/verify_share_dialog.py`、
     `tools/verify_batch_share.py`、`tools/verify_sharecard_dpi.py`。
- 今日收获卡 `build_day_card`（同文件）复用 `XHS_LAYOUTS`/`THEMES`，
  但只认表内两档（版式串不在表里兜底回 `"3:5"`）；动版式表后跑
  `tools/verify_day_card.py`。
- 年鉴别往 sharecard 里塞：A4 毫米制页面模型与色板在
  `app/core/yearbook.py`（`Palette` 派生的 `LIGHT`/`DARK` 两常量，
  封面 `"full"`/`"split"` 两样式在 `_cover` 里画）；主题/封面下拉在
  `app/ui/yearbook_pdf.py`。验证跑 `tools/verify_yearbook.py` 与
  `tools/verify_yearbook_preview.py`。

### 导出器

- 导出向导是「范围 → 计划 → 执行」三段，全在 `app/core/exporter.py`：
  `select_range`（日期/鸟种/鸟点/评分/作品集过滤）→ `plan_ops`
  （复制层级、`日期_鸟种_序号` 命名、RAW+JPG 成对、重名安全编号）→
  `execute_plan`（copy / rename）；原地重命名的库内 path 同步在
  `apply_rename_to_db`（按 file_hash 定位，sidecar 按同名键不受改名
  影响）。
- 界面在 `app/ui/export_dialog.py`：模式段控件（复制到新位置 /
  原地重命名）、目录层级与文件名模板选项、计划预览。
- 新增一种导出方式：逻辑进 `plan_ops`，遵守两条既有原则——
  「导出本质=复制+重命名」「重名安全编号绝不覆盖」；先用
  `tools/verify_export.py` 补断言再动界面。eBird 兼容 CSV 是独立入口
  （`app/ui/birdreport_dialog.py` 的 `_export_csv`），不要混进
  exporter。

### 地区名录与文化故事（走数据包）

两者都是数据文件，不随代码发版，更新走数据包链路。收发范围由
`app/core/data_pack.py` 的 `WHITELIST` 白名单决定（`sp_regions.json`、
`bird_culture.sqlite` 等）；白名单之外一律不进包，
`species_catalog.json`/`labels.json` 与识别模型一一对应，任何时候不得
进包。

- **贡献地区清单**：`assets/data/sp_regions.json` 由
  `tools/export_sp_regions.py` 重建（eBird 清单→模型标签映射，构建
  规则/依赖/退出码见该文件头 docstring；eBird Key 只进请求头，不得
  写进任何入库文件）。校验：`python tools/export_sp_regions.py
  --check`——内存构建与磁盘资产一致则退出码 0。
- **贡献文化故事**：故事存在 `assets/data/bird_culture.sqlite`，只读
  查询层在 `app/core/culture.py`（表结构见其文件头注释：`stories` /
  `localized_text`（zh-Hans 与 en 两语）/ `story_categories` /
  `story_taxa` / 来源表）。新故事必须给 `source_note` 可查出处；
  补完在 PR 里列新增的 story_id 清单。
- **出包与校验**：`tools/build_datapack.py --write-builtin`（生成内置
  清单，打包时由 `packaging/make_release.py` 自动执行）或
  `tools/build_datapack.py --pack <版本标签> --notes … --url …`
  （远端更新包）。两种模式出包前都会先跑 `tools/verify_sp_regions.py`
  的结构检查（part1~part4，纯离线），不过则退出码 2 拒绝出包；整链路
  回归跑 `tools/verify_data_pack.py`。

## 密钥红线

仓库任何文件里不得出现明文密钥（高德 Key、Cloudflare 令牌、eBird Key、
GitHub 令牌等）；个人凭据放构建机本地的 `app/core/credentials_local.py`
（已 gitignore）。公开包必须用 `--public` 构建，并通过
`tools/assert_pkg_100.py --public`。详见 [SECURITY.md](SECURITY.md)；提交前跑
`tools/check_secrets.py`。

## 提交约定

中文、一行，写清**做了什么 + 为什么**（可对照 `git log` 现有提交）：

```
XMP 写回遇 Windows 瞬时占用不再静默失败：临时文件改唯一名并对瞬时 PermissionError 做有上限退避重试
```

改动大的提交在行内用分号/冒号分段列举要点即可，不强制 body；
提交前确保对应 verify 脚本通过、四件套无新增命中。

## 反馈问题

功能建议与缺陷报告走 [GitHub Issues](https://github.com/passant2000/birdtrace-win/issues)，
请用现成的 Issue 模板——尤其注意**不要粘贴密钥或真实照片路径**。
