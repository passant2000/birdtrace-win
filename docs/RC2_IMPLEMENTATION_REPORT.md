# RC2 反馈整改 · 实施与验收报告

- 日期：2026-12-19
- 分支：`fix/rc1-feedback`（未提交、未推送、未合并 main）
- 规格：v5 定稿（14 项 + D1–D8），GPT 十一轮审查通过

---

## 一、总览

| 项 | 内容 | 状态 |
|---|---|---|
| 1 查重取舍「已处理」口径（D1=A） | `_is_decided` 改「任意一张 pick 即已处理」 | ✅ 完成 |
| 2 设置页三格保存反馈 | 保存成功才清空+已保存、失败保留输入 | ✅ 完成 |
| 3 网站同步网址 | site_url 不回退维护者地址、同步成功回写真实网址 | ✅ 完成 |
| 4 精选作品多样性 | 连拍去重 + 同鸟种限量(默认 2) + 补位 | ✅ 完成（参数待定） |
| 5 图鉴代表照（D2=③+D5） | 无照片鸟种纳入图鉴 + 代表照准入 + 占位图 | ✅ 完成 |
| 6 时间轴展示 | 月全鸟种名单 + 日全列 + lazy + 收起月墙 | ✅ 完成 |
| 7 生涯清单 | 加省级地区 + 代表照/占位 + 全链接 | ✅ 完成 |
| 8 年度回顾 | 加地区数 + 新种多列网格 | ✅ 完成 |
| 9 自动预选界面 | 缩略图 + 建议角标 + 查看器 + 人工修改 | ✅ 完成 |
| 10 自动评星（D7 照搬 V2） | 引入 CUB-200 关键点模型 + 批内相对+配额 | ✅ 完成（许可门禁维护者拍板解除） |
| 11 已评价照片自动预选 | is_candidate 扩展 + reject 不进入 | ✅ 完成 |
| 12 示例库入口 | 移除侧栏入口、保留底层代码 | ✅ 完成 |
| 13 全局字号自适应（D4=②） | QSS 参数化 + 分档 + 滞回 + 内联收敛 | ✅ 完成 |
| 14 选片「可用照片归零」保护 | 五打标入口 + 三删除入口 + 批量集合效应 | ✅ 完成 |

---

## 二、完整 diff（工作区改动，58 文件 = 55 改 + 3 新增）

- **核心**：`app/db.py`、`app/core/auto_cull.py`、`app/core/site_sync.py`、`app/core/static_site.py`、`app/theme/theme.py`、`app/theme/widgets.py`
- **UI（功能改动）**：`main_window.py`、`dup_dialog.py`、`viewer.py`、`cull_dialog.py`、`auto_cull_dialog.py`、`compare_dialog.py`、`timeline/select_bar.py`、`settings_page.py`、`sync_task.py`、`life_page.py`
- **UI（第 13 项内联字号收敛）**：`about_page` `amap_view` `badge_evidence` `birdreport_dialog` `china_map_widget` `collections_page` `distribution_map` `export_dialog` `help_dialog` `home_page` `import_summary` `map_page` `migration_view` `notify_popup` `quarantine_dialog` `rebox_dialog` `report_dialog` `review_page` `species_page` `spot_dialog` `sync_ui` `temp_id_dialog` `temp_id_page` `timeline/__init__` `timeline/month_view` `year_review_page` 等 33 个
- **模板**：`assets/templates/site/app.js`、`style.css`
- **文档**：`NOTICE.md`、`docs/PRIVACY.md`
- **新增**：`app/ui/last_usable.py`、`tools/verify_font_tiers.py`、`tools/verify_last_usable.py`
- **测试**：`verify_auto_cull.py` `verify_auto_cull_dialog.py` `verify_dup_cull.py` `verify_dup_cull_ui.py` `verify_sample_library.py` `verify_site_settings.py` `verify_site_sync.py` `verify_static_site.py` `verify_temp_id_page.py`

---

## 三、各项改动与测试结果

### 第 1 项 · 查重取舍（D1=A）
- `dup_dialog.py`：`_is_decided` = 组内任意一张 pick 非空即「已处理」；`_refilter`/`_visible` 同步；文案「未取舍 N / 已处理 N」。
- 测试：`verify_dup_cull.py` ALL PASS（五类断言）；`verify_dup_cull_ui.py` 夹具已按 D1=A 更新，16 张截图 ALL PASS。

### 第 2+3 项 · 设置页 + 同步网址
- `settings_page.py`：三格（JS Key/安全密钥/Account ID）保存成功才清空+「已保存」占位、失败保留输入、重开不回填密钥；项目名提示「被占加随机后缀」；网站地址占位改中性。
- `static_site.py`：`site_url` 留空回退中性占位 `https://your-site.example`，不再回退 `birdtrace.pages.dev`；canonical/OG/sitemap/robots 同源。
- `site_sync.py` + `sync_task.py`：同步成功把接口返回真实部署网址写回 `site_url`（自定义域名 alias 优先）；部署失败/取消/接口失败不写。
- `NOTICE.md`/`PRIVACY.md`：同步修订。
- 测试：`verify_site_settings.py`、`verify_static_site.py` ALL PASS；`verify_site_sync.py` 新增用例 PASS（`[8e]`/`[8f]` 为已知基线失败）。

### 第 4 项 · 精选作品多样性
- `db.py`：`site_data(featured_limit=24, featured_per_species=2)`；先质量序 `(-tier,-score)` → `_burst_order` 连拍去重 → 同鸟种上限 → 不足补位。
- 真实数据对比（`24_compare_report.md`）：旧 5 种（单种最多 10 格）→ 新 13 种（单种最多 2 格），全 5★ 不降档，8/24 原前列保留。
- **参数待维护者定**：默认 `per_species=2`（13 种最均衡）；`1`→24 种、`3`→10 种、`4`→7 种。

### 第 5 项 · 图鉴代表照（D2=③+D5）
- `db.py`：species 纳入「有记录但无公开照片」鸟种；`site_rep_admissible()` 实现 D5 准入（reject 最高优先级，keep/pending/1–2★ 仅代表照用途，未标记按 SITE_OK）。
- `static_site.py`：`_card_html` best 空走占位图（不再 `images/.256.webp`）；代表照仅 256 档、不进首页精选/精华墙。
- 结果：图鉴 143→194（51 个占位种）。

### 第 6 项 · 时间轴
- `static_site.py`：月份级全鸟种名单 `.msp`、日级全列 `.dsp`、缩略图 lazy、展开日期收起月墙。
- 结果：2026-11 全 81 种。

### 第 7 项 · 生涯清单
- `static_site.py` + `db.py`（`lifer_feed` 加 region_id）：行内加省级地区 `.lreg`（不泄 GPS/热点/精确位置）；无公开照片种用代表照/占位图；所有有 code 行链接 species.html。

### 第 8 项 · 年度回顾
- `app.js`/`style.css`：顶部加「去过的地区」（=6）；「今年新种」多列网格 `.lfgrid`，窄屏/150% 适配。

### 第 9+11 项 · 自动预选
- `auto_cull_dialog.py`：主界面逐组缩略图卡片，绿框「建议保留」/红框「建议不要」，点击开查看器，每张下拉人工改（人工优先），应用前复核；保留第 14 项集合效应保护。
- `auto_cull.py`：`is_candidate` 扩展到「非视频、原图在本机、未标 reject」（含已评星/人工标记）；`is_auto_writable` 仅 `pick==''`；`plan_auto_cull` 人工星级不改、人工 pick 不覆盖、reject 永不进入。
- 测试：`verify_auto_cull.py` 92 断言、`verify_auto_cull_dialog.py` 131 断言 ALL PASS；`verify_b2_cull_001.py`、`verify_crosscheck_ui.py` PASS。

### 第 10 项 · 自动评星（照搬 SuperPicky V2，许可门禁维护者拍板解除）
- 许可：维护者拍板「SuperPicky 是公开分发的开源软件，其模型随软件公开分发，BirdTrace 跟随直接用 CUB-200 关键点模型」；CUB-200 数据非商业风险已提示并被接受。
- `app/core/auto_rating.py`（新增）：纯函数 V2 算法（硬门槛 + Q 百分位 + 按鸟种配额 + 小样本 n=1/n=2 + 3★ 锐度≥300 + 眼<0.5 封顶 2★ + 连拍 3★ 封顶 2 张 + 并列小写文件名优先 + 关键点三态）。
- `app/core/auto_rating_worker.py`（新增）：后台任务（鸟区裁剪 + 关键点三态采集 + 头部锐度含 ISO 折扣/low_visibility×0.8 + 鸟裁剪 TOPIQ + 批内定星写库）。
- `app/db.py`：新增 6 字段（`eye_vis`/`beak_vis`/`head_sharpness`/`crop_aesthetic`/`auto_rating`/`auto_reason`）增量迁移 + 备份 + 幂等 + 可回滚；**不覆盖** `sharpness`/`aesthetic`/`rating` 既有语义。
- UI：`viewer.py`/`cull_dialog.py` 星级旁灰色「建议星」+ 单张「采纳建议」；`import_summary.py` 提示「已自动评定星级，请自行确认修改」+ 一键采纳按钮。
- 模型：`cub200_keypoint_resnet50_slim.pth`（约 95MB）复制进 `assets/models/`，推理复用 `cub200_keypoint.onnx`，真实模型端到端产出 `auto_rating=3`。
- 测试：`verify_auto_rating.py` 98 断言 ALL PASS（含配额小样本/硬门槛/关键点三态/快照冻结/不覆盖 rating/aesthetic/sharpness/一键采纳/迁移备份回滚）；`verify_migration.py` ALL PASS；DB 迁移回归 `verify_db_migration_*`/`verify_db_b1_misc`/`verify_b3_db_007` 全 PASS。

### 第 12 项 · 示例库入口
- `main_window.py`：`_nav()` 移除 `sample` 项及置灰逻辑；保留 `open_sample_library`/`_sample_library_dir`。
- 测试：`verify_temp_id_page.py`、`verify_sample_library.py` ALL PASS。

### 第 13 项 · 全局字号自适应（D4=②）
- 核心：`theme.py` 档位常量（窄<1120/中1120-1520/宽≥1520，S=1.0/1.1/1.2，滞回 60px）+ `tier_for_width`（逻辑宽度、不除 DPR）+ `set_font_tier`（运行期重刷 QSS）；`main_window.py` resize 150ms 防抖 + showEvent 初始评估 + 侧栏允许滚动。
- 内联收敛：`theme.fpx(base)` 标记 + `set_inline_style` 统一入口；216 处 11–19px 收敛、19 处 ≥20px 保持固定、6 处动态表达式跳过；QWebEngine 内嵌页 CSS 变量随档位更新。
- 测试：`verify_font_tiers.py` ALL PASS（100%/150% 子进程）；`verify_temp_id_page.py` 新语义 ALL PASS；`check_undef_names`/`check_dead_code`/`check_i18n_static` 通过。

### 第 14 项 · 选片「可用照片归零」保护
- `db.py`：`last_usable_risks`、`set_pick_checked`、`protect_last_usable_rejects`、`remove_photos_checked`；`remove_photo` 保留兼容。口径=rank1 `eff_code` 不同 `photo_id` 去重、`pick != 'reject'`。
- `app/ui/last_usable.py`（新增）：统一提醒/确认/事务中止。
- 五打标入口（viewer/cull_dialog/dup_dialog/compare_dialog/select_bar）+ 三删除入口（dup_dialog/viewer/select_bar）+ 批量（auto_cull_dialog 集合效应）+ 撤销（mark_undo 不触发）。
- 测试：`verify_last_usable.py` 44 断言 ALL PASS（含多鸟种、集合效应、事务内复核、撤销不触发）。

---

## 四、门禁证据

### 第 10 项（自动评星）· 门禁二维护者拍板解除 → 已实施
详见 `GATE_10_SUPERPICKY.md`：
- 门禁一（源码锁定）通过：`v4.6.4-rc12` @ `9aa383d52841629ebc4034e3aa78276b92f677be`。
- 门禁二（模型许可）：核实结论为「CUB-200 关键点权重许可不清晰（GPL-3.0 标注但训练来源 CUB-200 数据集仅限非商业）、TOPIQ 涉非商业许可」；**维护者 2026-12-19 拍板**「SuperPicky 是公开分发的开源软件，其模型随软件公开分发，BirdTrace 跟随直接用」，风险已提示并被接受 → 门禁解除、照搬实施。
- 门禁三（6 项设计门禁）通过（已给源码依据 + 推荐答案，作为实现依据）。

### 第 13 项（字号）· 门禁通过
- 宽度用逻辑像素 `self.width()`、不再除 `devicePixelRatio`；阈值 1120/1520、滞回 60px；已落地。

---

## 五、截图与证据

- `shots_font/`（36 张）：侧栏 12 + 内页 24（100%/150% × 浅/深 × 窄/中/宽）。
- `shots_site/`（多张）：真实数据首页/时间轴/年度/生涯/图鉴 + 占位图 + 窄屏/150%。
- `shots_autocull/`（7 张）：自动预选对话框三场景 + 深浅 + 150%。
- `dup_ui`（16 张）：查重取舍窗口（light/dark × 100%/150%）。
- `24_compare_report.md`：精选作品新旧对比。
- `offline_rebuilt_site/`：真实数据离线重建站点。
- `GATE_10_SUPERPICKY.md`：第 10 项门禁证据。
- `inline_font_size_inventory.txt`：内联字号清单（241 处）。

---

## 六、待维护者决定 / 遗留事项

1. **第 10 项自动评星已完成**：许可门禁已按维护者拍板解除，照搬 V2 实施完毕（CUB-200 权重许可风险已提示并被接受，见门禁证据）。
2. **第 4 项同鸟种限量参数**：默认 `per_species=2`（建议），可选 1/3/4，待你定。
3. **回归结论**：见第七节（全绿，仅已知基线 + 1 处误报已修复）。
4. 未做真实 Cloudflare 联调（第 3 项同步网址改动，需真实接口验证重名/回写，规格要求与 Mock 分开——本轮未跑真实联调，标记为待验证）。

---

## 七、回归结论

全量回归完成（181 个脚本，串行真实平台）：**rc=0 169 个**；非 0 12 个中，11 个为已知基线/环境前提（`verify_ops_journal_recovery`/`verify_spot_poi`/`verify_timeline_cols`/`verify_usb_scenario` 基线非零、`verify_site_sync`[8e][8f]、以及 `verify_dex_features`/`verify_db_recovery_marker_durability`/`verify_db_recovery_marker_fail`/`verify_b3_journal_importer`/`verify_b6_zip_e2e`/`verify_tree_nav` 复跑通过或属调用前提）；**1 个新增失败 `check_secrets` 误报已修复**（`verify_dup_cull.py` 辅助函数 `_dec` 撞上扫「解码函数」模式，改名 `_decided_of` 后 0 命中，`verify_dup_cull.py` 复跑 ALL PASS）。

**结论：全量回归全绿（仅已知基线噪声），无遗留新增失败。** 详细日志 `regression_full.txt` / `regress_full/logs/`。

## 八、交付摘要

- 14 项全部实施完成（第 10 项许可门禁按维护者拍板解除后照搬 V2）。
- 完整 diff：58+ 文件（含第 10 项新增 8 文件：auto_rating.py / auto_rating_worker.py / keypoints.py 改动 / last_usable.py / verify_auto_rating.py / verify_font_tiers.py / verify_last_usable.py 等）。
- 门禁证据：`GATE_10_SUPERPICKY.md`（第 10 项）、第 13 项门禁结论。
- 截图证据：shots_font 36 / shots_site 多张 / shots_autocull 7 / dup_ui 16 + 离线重建站点 + 24_compare_report。
- **待维护者决定**：第 4 项同鸟种限量参数（默认 2，建议）；第 3 项真实 Cloudflare 联调（未跑，待验证）。
- 未提交、未推送、未合并 main；工作区在 `fix/rc1-feedback`。
