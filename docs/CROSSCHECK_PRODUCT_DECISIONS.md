# Post-Audit Cross-Check 待产品负责人确认事项（D2–D5）

> 本文件只列**当前实现、数据来源、影响与可选方案**；按任务书要求，D2–D5 均**未擅自改变产品行为**。
> 前一轮 post-audit 的五项产品决策仍见 `docs/POST_AUDIT_PRODUCT_DECISIONS.md`（P1-22 单实例锁、P2-03 统计口径、P2-04 年鉴隐私、P1-13 符号链接、P2-02 撤销语义）；
> 本次交叉核对提供了更细的源码依据，结论一致。

## D2. 静态站统计范围（器材 / 拍摄时段 / 署名 / 年度与作品集计数）

### 当前实现（源码依据）
- 公开图片清单/鸟种页/月墙/日墙/地区照片墙/标签/作品集照片列表/精选/`meta.photos`/`meta.species`：
  统一走 `site_data()` 中的 `pm` 查询（`app/db.py:3792` 起），同时应用 `SITE_OK_SQL`（`app/db.py:186`：非视频 + pick 非 reject/pending + rating 非 1/2 星）、
  rank=1 置信门（`confirmed_code IS NOT NULL OR confidence>=0.5`）与 `file_hash/文件存在` 校验（缺失文件在 `static_site._prune_missing` 剔除）。
- **未使用统一公开口径的统计/字段**：
  1. `about.gear.body`：`site_data()` 直接按全部 `exif` 行 `GROUP BY make/model` 计数（无 `SITE_OK`/置信门/文件存在过滤）；`about.gear.lens` 来自 `Library.gear_stats()`（`app/db.py:4256`），同样全库统计。
  2. `about.hours`：来自 `Library.hour_stats()`（`app/db.py:4269`），按全部 `exif/photos` 的拍摄小时计数，无公开过滤。
  3. `regions[].ns`（各省鸟种数）：来自 `Library.province_species_counts()`（`app/db.py:2511`，`v_records rank=1 DISTINCT eff_code`，无 `SITE_OK`/置信门），与其旁边的 `regions[].n`（走 `pm` 的公开口径）口径不一致。
  4. 年度统计：`yearly_report()`（`app/db.py:3392`）、`year_species()`（`app/db.py:3443`）、`year_geo()`（`app/db.py:3516`）按全库 `v_records` 记录计算（年度照片数/天数/月分布/鸟种/新种/省份/鸟点），源码注释与页面文案有意称“记录”；但静态站公开页面同时显示公开口径的总照片/总鸟种与全库口径的年度数字，存在口径混用。
  5. `collections` 卡片上的 `n/species/first/last` 来自 `collection_stats()`（`app/db.py:1235`，全库成员记录），而卡片内照片列表走 `pm` 公开过滤；卡片数字可大于可见照片数。
  6. `meta.creator` 取最后一条照片的 `effective_copyright`（`app/db.py:3792` 内），不区分该照片是否公开；`site_title` 在未设置时回落到该值。
- 静态站当前隐私边界仍成立：不输出鸟点名称/坐标/文件路径/pick_note/artist 等（既有 `verify_static_site.py` 断言）。

### 影响分析
- 被用户拒绝/待定/1~2 星/视频/低置信/离线隐藏的照片**不会出现在公开照片列表**，但仍会计入器材榜、拍摄时段图、各省鸟种数、年度统计或作品集卡片数字；公开页面会出现“数字包含未上站照片”的现象，存在轻度隐私/一致性风险。
- 年度统计全库口径可能泄露私人照片的存在与拍摄时间/省份聚合；`meta.spots` 仅 `SITE_OK` 无置信门/文件存在过滤（已剔离线照片后仍可能多算）。

### 可选方案（未实施）
- **A（推荐）统一公开口径**：静态站所有统计（器材/时段/省份鸟种/年度/作品集卡片/署名默认）都基于 `pm` 公开照片集合；页面注明“仅统计公开作品”。
- **B 保持现状 + 明示**：保留现有全库统计，并在公开页面明确写“统计含未公开记录”。
- **C 可配置**：站点设置增加“统计仅含公开照片”，默认按 A。

---

## D3. 生涯清单置信门

### 当前实现（源码依据）
- `Library.lifers()`（`app/db.py:2361`）按 `v_records JOIN species` 以最早 `taken_at` 排序，**没有 rank=1、置信门、`SITE_OK_SQL` 或 `file_hash` 过滤**；返回全库所有出现过的生效鸟种。
- 静态站生涯页 `static_site.py:1842` 直接调用 `lib.lifers()` 生成全部行；`_life_row()`（`static_site.py:496`）只对缩略图/链接做公开集合门禁（不在 `data.species` 的鸟种行无图无链接），行本身（编号/名称/首见日期）仍为全库口径。
- 现有测试锁定该行为：
  - `tools/verify_static_site.py` 夹具中低置信整种（conf=0.3）无公开照片：断言 `lifers()==4`、页面“生涯 4 种”、4 行渲染、3 行有链接 + 1 行“站外 1 种(低置信整种)”无链接。
  - `tools/verify_count_logic.py` 验证编号连续/清库归零；`verify_b5_db_stats.py` 验证顺序与代表照稳定；`verify_life.py`/`verify_feedback_test3.py` 验证软件内生涯页与鸟点生涯口径。

### 影响分析 / 可选方案（未实施）
- 当前规则：静态站生涯页会列出仅由低置信/待定/拒绝等照片支撑的鸟种（虽不显示其照片和链接），与站内其他页面“低置信整种不上站”口径不同。
- **A 保持现状**：把生涯清单定义为“个人生涯记录（全库）”，页面/说明明确区分于公开作品。
- **B 公开口径**：生涯清单只列有至少一张公开照片的鸟种（低置信/拒绝整种不进生涯页）；需修改 `site_data()`/`_life_row()` 数据源并更新 `verify_static_site.py` 等既有测试预期。
- **C 两栏显示**：公开作品鸟种 + 全库生涯清单并标注来源。
- 建议由产品负责人确认后再改；本轮**不改变现有行为**。

---

## D4. 年鉴精确鸟点 / 隐私暴露面

### 当前实现（源码依据）
- 数据源：`yearbook.build_doc()`（`app/core/yearbook.py:1420`）调用 `yearly_report`、`year_species`、**`year_geo`**（`app/db.py:3516`，返回每个鸟点的 `name/lat/lon/照片数/鸟种数`）、`year_timeline`、`year_month_stats`、`busiest_day`，均为全库口径。
- 年鉴预览与 PDF 共用同一 `YearbookDoc`（`app/ui/yearbook_page.py`，`app/ui/yearbook_pdf.py`），导出内容一致。暴露精确位置/点名的字段：
  1. 年度足迹地图（`yearbook.py:806` `_map`）：按 `year_geo.spots` 的 `lat/lon` 投影绘制鸟点圆点（圆点大小=照片数）。
  2. 统计行“鸟点 N”与“最多产的鸟点 · <鸟点名称> M 张”（`yearbook.py:973-1002`，`top_spot = spots[0]`）。
  3. 年度新种卡片 `first_site`（`yearbook.py:1279`，来自 `year_species` 每年最早记录鸟点名称）。
  4. 封面/概览统计的鸟点数（`yearbook.py:408/421`）。
- 对比：静态站明确只到省市，不输出鸟点名称/坐标（`site_data` 查询不选 spots 字段；`verify_static_site.py` 有断言）。
- 现有测试锁定当前行为：`verify_yearbook_v2.py` 断言“最多产的鸟点”包含鸟点名称、地图至少 8 个鸟点、夹具含真实 lat/lon 鸟点。

### 可选保护方案（未实施）
- **A 保持现状**：年鉴作为个人完整档案含精确鸟点；在年鉴页/导出前增加“分享前请确认是否包含鸟点位置”提示。
- **B（推荐）默认省级隐私 + 主动选择**：默认地图只显示省份分布（点位落省域中心，不显示鸟点名称/坐标/最多产鸟点名称/`first_site` 名称）；年鉴页增加显式勾选“包含我的精确鸟点与名称”，仅用户主动选择后预览/PDF 含精确信息。
- **C 强制去除**：年鉴彻底移除鸟点坐标/名称，仅保留省市。
- 改动落点：`yearbook.build_doc`/`YearbookDoc` 数据裁剪、`_map` 点位循环、`top_spot` 块、`_cover_stats`/`_overview`/统计行、`first_site` 渲染（或 `year_species` 上游置空），并更新 `verify_yearbook_v2.py` 断言。
- 本轮**不改变现有年鉴内容**，等待产品负责人决定。

---

## D5. 同图库多实例并发安全（D5/P1-22）

### 当前锁与保护范围
- `LibraryLock`（`.birdtrace.lock`，`app/core/db_safety.py:409`）：只覆盖启动窗口（`startup_gate` T5–T11，`db_recovery.py:1440` 起，返回前释放）、`importer` 单文件导入临界区、`exporter` 批量导出/改名临界区、恢复/回滚若干步骤。
- `InterProcessFileLock`（`app/core/fs_safety.py:133`）：隔离区专用 `quarantine_ops/.lock`（`quarantine_ops.py:482/501/593`）。
- 启动阶段 SQLite WAL + `busy_timeout` + 每连接外键；`db.py` 支持线程本地连接。
- **无全生命周期单实例锁**；以下路径无跨进程互斥：
  - 静态站 `build_site()`/`_swap_site_dir()`（只有 TOCTOU 身份复核，无跨进程锁；两实例同时构建/替换会竞争输出目录）；
  - XMP/星级写回（`xmp_write.py`/`rating_sync.py` 只有内容 SHA-256 冲突检测 + 原子 replace，无进程锁；并发写最后写入者生效）；
  - Sidecar 运行时 flush（`db.py` dirty generation 只在单进程 DB 内一致；两实例导出的最后写入覆盖，可能丢另一实例未 flush 标注）；
  - `data_pack.apply_pending` 在 `main.py:392` 于 startup_gate 释放锁后执行；两实例同时启动可能竞争应用同一 pending；
  - 备份创建/轮转清理（启动保护备份/正常备份/数据包备份）无跨进程排除；
  - 业务层跨实例的识别/美学/标注/扫描/重链/导出/隔离区/回收/恢复没有全局协调（SQLite 仅保证单条事务）。

### 并发风险摘要
- 同图库两实例可同时运行：Sidecar 后写覆盖、数据包重复应用/备份竞争、站点输出替换竞争、XMP 写回竞争、备份轮转互相删除、业务状态基于旧内存快照写库。文件级日志/回滚降低单进程崩溃风险，但替代不了多实例业务一致性。
- 现有测试：`verify_db_startup_gate.py` 覆盖启动锁互斥/启动后释放；隔离区测试覆盖 `.lock` 并发；`verify_post_audit_quarantine.py` 覆盖跨进程锁。

### 方案与影响（未实施）
- **A（推荐）全生命周期单实例锁**：启动成功持有 `.birdtrace.lock` 独占至进程退出；第二实例打开同图库提示“已在另一窗口打开”，要求关闭另一实例或选择其他图库（如需只读需另定义只读范围）。需覆盖崩溃自动释放、锁释放、重启、worker/子进程不继承锁等测试。改变用户可见行为，须用户确认。
- **B 支持多实例**：为所有共享文件/DB 操作定义跨进程协调协议（目录锁、Sidecar 合并冲突、备份/升级/隔离区/导出/并发识别语义）并逐项证明安全；成本/风险显著更高。
- 本轮**未擅自引入全生命周期锁**；相关决策延续 `docs/POST_AUDIT_PRODUCT_DECISIONS.md` 第 3 节。
