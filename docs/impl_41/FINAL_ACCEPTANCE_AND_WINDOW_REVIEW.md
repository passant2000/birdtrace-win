# BirdTrace 1.0 — 41 轮整改最终独立验收 + 全软件独立窗口专项整改报告

- 验收/整改日期：2026-12-17
- 原整改基准提交：`2d003f19341b5db03a2feb55001a4e91f52b32ab`（`origin/impl-41`、`origin/b1-review` 均保持在该提交，未改写）
- 本轮工作分支：`final-accept-41`（从 `2d003f1` 新建）
- 本轮提交：
  - `0c5353f`：CI i18n/secrets/去 Qt 依赖、窗口生命周期、真实环境补测代码与证据
  - `db1739a`：CI functional 依赖补充（pillow-heif/pypinyin 等轻量 wheel）
  - 本报告提交：见交付回复
- 公开仓库：https://github.com/passant2000/birdtrace-win
- 原交付报告与证据：`docs/impl_41/FINAL_DELIVERY_REPORT.md`、`docs/impl_41/B6/raw/full_regression/`、`docs/impl_41/B6/raw_rc/`（注：任务书写的 `docs/impl_41/raw_rc/` 实际在 `docs/impl_41/B6/raw_rc/`）
- 保护声明：原提交与全部原审查证据未改写；未合并 `main`；未发布版本；主工作树 `D:/tmp2/birdtrace-win` 第五轮三个未提交文件未触碰（sha256 与保护快照一致）。


> **2026-12-17 Post-audit 更正声明**：本报告是 2026-12-17 首轮最终验收的历史记录；以下项目已按 post-audit 整改更新，最新结论见 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md`：
> 1. **W11 拆分**：原 W11 将“主窗口正常关闭”与“语言/主题切换整窗重建”混为一项且未调用 `_rebuild_window()`；现拆为 W11a 主窗关闭统一清理（通过）与 W11b 整窗重建（post-audit P1-16 已补统一后台任务关闭状态机与真实测试并通过）。因此窗口检查项为 14 项：通过 13 项、遗留 1 项（W13 人工桌面抽查）。
> 2. **CI**：本分支最终提交 `1e2cc26` 的 run #38 已全绿（static-checks/security-checks/functional-checks）；post-audit 分支提交的 CI 结果以实际 GitHub Actions 记录为准。CI 通过不等于所有 verify 脚本都在 CI 执行。
> 3. **脚本统计**：A5.5 中 151 个脚本是当时仓库的真实记录；当前仓库 verify 脚本数量已增加，最新统计与原始输出见新报告 `docs/post_audit_evidence/full_regression/`。
> 4. **XMP 表述**：产品不包含 Lightroom 插件、集成、API、双向同步或所谓“Lightroom 往返流程”；XMP 测试统一表述为 **“第三方 XMP 元数据兼容性测试”**。本报告中原先涉及 Lightroom 往返的验收/门槛表述已改写为第三方 XMP 元数据兼容性测试（真实照片样本），不再作为 Lightroom 集成验收项。
> 5. 当前是否允许合并 `main`/发布 RC 以新报告第三部分数字与门槛为准（截至本次整改仍为否，需完成新报告列表）。

---

## 入口：A 部分 · 41 轮、59 项整改最终独立验收

### A1. 独立验收方法与判定口径

- 不以任何批次自述或原最终报告作为通过依据：逐项回溯原 59 项问题（台账及附录 A）→ 实际修改源码与真实调用链（`app/db.py`、`app/core/db_safety.py`、`db_recovery.py`、`db_reconcile.py`、`ops_journal.py`、`importer.py`、`exporter.py`、`sidecar.py`、`controller.py`、`worker.py` 等）→ 对应测试脚本是否存在、是否真实执行（核对 raw 输出里的 `COMMAND/EXIT_CODE`）→ 并在本轮额外执行真实旧库副本、500 条/5 万级备份、冻结包真实模型 worker、Windows 真实 GUI 窗口专项等补测。
- 判定四类：
  - **通过**：实现正确、真实调用链核查无缺口、测试真实执行且覆盖原风险；无影响该问题成立的未验证关键条件。
  - **部分通过**：实现正确且本地/合成/部分真实证据通过，但仍存在原件验收口径下的真实环境/真机/外部条件或非阻塞测试缺口。
  - **不通过**：发现实现错误、测试虚假或原始风险仍存在。本次无此类。
  - **证据不足待验证**：问题本身依赖外部法律/授权判断或按拍板维持现状，代码只能披露，不能代码层证明其消除。
- 补充：原报告中“既有基线 98 处裸中文”的归属说法已修正——这 98 处均产生于 B1 新增的 `db_recovery/db_reconcile/db_safety/main.py`，属于本轮整改债务，本轮已全部处理（见 A5）；原报告与证据保留不改写，以本报告结论为准。

### A2. 原 59 项逐项验收表

> 说明：本表保留原 59 项编号、不合并/不删项；判定数量见第三部分。所有 raw 路径均相对仓库根。

| 编号 | 原问题摘要 | 批次 | 源码修改/调用链核查 | 实际测试证据 | 验收判定 | 未验证/说明 |
|---|---|---|---|---|---|---|
| BT-DB-001 | 启动迁移/去重发生在自动备份之前，异常时无迁移前恢复点 | B1 | `db_safety.py`/`db_recovery.py`/`db_reconcile.py`+`main.py`：启动 T0–T14、C-B 14 状态恢复、NTFS 自动恢复、对账/dirty/备份全序 | verify_db_startup_gate、verify_db_recovery_crash/partial_archive/marker_fail/fk_history/marker_durability/tmp_ownership/baseline_rebuild、verify_db_reconcile_*、verify_b4_exit 联合 | **部分通过** | 真实旧库/真实图库副本、F2/F3 断电崩溃、非 NTFS 未验。 本轮补强：无 forced 标记残留 ops_journal/dirty 也走对账（verify_final_acceptance_fixes PASS）；真实旧库副本迁移通过（760 照片）。F2/F3 仍待真机；真实 50k 新增备份耗时空间仅合成库。 |
| BT-DB-002 | 备份文件名只有分钟精度，同分钟多次备份覆盖 | B1 | `app/db.py` `maybe_backup`：备份名精确到秒、独占无覆盖落定 | verify_db_b1_misc、verify_db_startup_backup | **通过** | 同分钟命名/不覆盖已测；50k 合成库实际启动备份创建 40.7/43.3MB 备份并 quick_check ok。同秒 3 次未补测（非阻塞）。 |
| BT-DB-003 | 手动备份失败无明确提示，用户误以为成功 | B1 | `settings_page.py`：手动备份失败弹 `QMessageBox.warning` | verify_db_b1_misc（失败提示）；真窗口截图未单独产出 | **部分通过** | 失败提示 UI 真窗口截图未单独产出。 代码路径与 mock 失败断言通过；失败提示真窗口截图/真实 ACL/磁盘满权限场景未验。 |
| BT-DB-004 | Thread-local 连接未逐连接启用 `foreign_keys=ON` | B1 | `app/db.py` 每连接 `PRAGMA foreign_keys=ON`；启动 `foreign_key_check` 只报告并与恢复基线比对 | verify_db_startup_gate、verify_b2_fs_001、verify_b2_tax_001 联合；全量回归 DB 类脚本 | **通过** | 发布门禁联合验证已做；真实图库启用仍需最终复核（§5.8-1）。 每连接 FK=ON + 启动报告；B2 FS-001/TAX-001 联合测试 + 真实旧库副本 fill_species/迁移 FK=0 通过；正式发布门禁仍需最终签字。 |
| BT-DB-008 | tags/collections 关联表迁移检查不完整，部分旧库迁移状态永久遗留 | B1 | `app/db.py` `_migrate_assoc_tables`：按表/列/约束增量修复、备份+legacy 重建、幂等 | verify_db_migration_db008、verify_db_migration_db008_schema、verify_db_migration_backup_ownership | **部分通过** | 真实旧库结构 DB-008 迁移未在真实副本演练（仅合成夹具）。 合成异常/缺列 schema 夹具与幂等测试通过；真实旧库副本为正常旧 schema（迁移通过），未含异常关联表真实副本演练。 |
| BT-AI-001 | 增量重识别可能删除用户画框/manual 记录 | B2 | `db.py` `_has_human_edit` 补 `manual/rebox`；`reset_recognition` 保留人工/rebox，普通 AI 记录可重置 | verify_b2_ai_001；verify_rebox（fixture 补齐后通过） | **通过** |  |
| BT-CULL-001 | 自动预选混淆识别失败、无鸟、尚未识别 | B2 | `auto_cull.py` 按 `rec_fail` 四态（3=reject/nobird，1/2=pending/fail，0=pending/unrecognized）；UI 传整数 | verify_b2_cull_001、verify_auto_cull | **通过** |  |
| BT-FS-001 | 隔离恢复后的历史记录阻塞「从鸟迹移除」（外键） | B2 | `db.py` `quarantine.photo_id` 可空小迁移（备份/行数核对/回滚）+ `remove_photo` 置 NULL + `quarantine_restore` 安全拒绝 | verify_b2_fs_001 | **通过** | 迁移在真实旧库副本上实际执行：quarantine.photo_id 由 NOT NULL 迁移为可空、行数不变、quick_check/FK=0；合成行/回滚测试 PASS。 |
| BT-TAX-001 | 鸟种名录刷新用 `INSERT OR REPLACE` 触发外键失败，已有图库启动失败 | B2 | `db.py` `fill_species` 改 `ON CONFLICT(code) DO UPDATE`，不删被 records 引用的 species | verify_b2_tax_001 | **通过** | 合成 FK 二次 fill_species 测试 + 真实旧库副本 fill_species：records 756 不变、species 11171、FK=0、quick ok。 |
| BT-SHARE-001 | 分享卡署名优先级与统一版权数据源规则相反 | B2 | `share_dialog.py` `default_photographer`：照片级 > 库级 > EXIF Artist；显式清空不回退 | verify_b2_share_001、verify_share_dialog、verify_share_exif | **通过** |  |
| BT-MAP-001 | 地图 Marker 用 `innerHTML` 插入鸟点名称，存在持久化脚本注入 | B2 | `amap_view.py` 两引擎 `pinDiv` 改 DOM `createElement/textContent`，不再拼 innerHTML | verify_b2_map_001（Node DOM stub 行为） | **部分通过** | 真实 QtWebEngine/高德联网渲染与真实 XSS 页面未验（Node DOM stub 行为测试）。 Node DOM stub 行为测试通过；真实 QtWebEngine/高德页面渲染/XSS 实机未验。 |
| BT-TAG-001 | 删除标签未标记关联照片 Sidecar，旧标签可在他机回填重现 | B2 | `db.py` `tag_delete` 删除后同事务 `_mark_dirty_tx(paths=关联照片)` 标脏并落 sidecar | verify_b2_tag_001、verify_sidecar | **通过** |  |
| BT-IMP-001 | 移动/复制文件后入库失败留孤儿文件，无恢复路径 | B3 | `ops_journal.py`+`importer.py`：copy/move 接入原子日志、独占 tmp+身份+fsync+hash+无覆盖 rename、受限 INSERT、崩溃/取消恢复 | verify_b3_journal_importer、verify_ops_journal_writer/recovery、verify_db_reconcile_*、verify_b4_exit 联合 | **部分通过** | 真实图库副本端到端与断电场景未验；应用层崩溃/强制退出恢复已验证。 importer copy/move 日志/崩溃/取消 24 断言 + 恢复 234 断言 + 无 forced 残留对账新测试通过；真实图库副本导入/断电未验。 |
| BT-IMP-002 | 照片已入库但后续步骤失败仍报告整体失败，统计/批次计数失真 | B3 | `importer.py`：`added` 按 DB 插入计，后处理失败记 `warnings`，已入库不再误报整体失败 | verify_b3_journal_importer I9、verify_import_confirm、verify_import_enh（功能通过；全局 i18n 静态基线退出1） | **通过** | 真实大规模导入性能/失败恢复未验。 |
| BT-IMP-003 | RAW/JPG 配对函数扫描全库，与“只处理本批”注释不一致，可能改历史记录 | B3 | `importer.py` `_merge_pairs(lib,batch_id)` 仅处理本批/同目录配对，保留新 JPG↔RAW 且幂等 | verify_b3_imp_003 | **通过** |  |
| BT-IMP-004 | 导入失败只计数，用户无法定位哪张/哪阶段/何原因 | B3 | `importer.py` 返回 `failures/warnings[{path,stage,error,reason}]` + `pure_raw_skipped`；`import_page.py`/`import_summary.py` 展示明细 | verify_b3_journal_importer I10、verify_import_confirm、verify_import_enh（功能通过） | **部分通过** | stats 明细 + import_page/summary 接线；无真实 UI 截图；大规模导入性能未验。 |
| BT-FS-002 | 单张重链接未同步标记 Sidecar/失效文件状态缓存 | B3 | `db.py` `relink_one/relink_photos`：重链后同事务标脏+`invalidate_file_status()` 刷新 sidecar | verify_b3_fs_002_004、verify_relink | **通过** |  |
| BT-FS-003 | 按同名兼容重链接后未更新 DB `file_hash`，身份与内容不一致 | B3 | `db.py` `relink_photos(confirm_mismatch)`：同 hash 重链；不同 hash 显式确认才更新 path+hash，拒绝保留旧记录；恢复期不 UPDATE hash（needs_user）；UI 确认框 | verify_b3_fs_003、verify_offline、B1 recovery 系列 | **部分通过** | 真实损坏照片手工 UI 确认未截图；回调与恢复期规则测试通过。 正常期确认回调与恢复期 needs_user 双规则测试 PASS；真实损坏照片 UI 确认未截图。 |
| BT-FS-004 | 重链接扩展名白名单未覆盖 MPO/RAW/视频等受支持类型 | B3 | `db.py` `relink_photos` 按角色白名单匹配成品/视频/附属 RAW，孤立纯 RAW 跳过 | verify_b3_fs_002_004 | **通过** |  |
| BT-FS-005 | 增量扫描未覆盖 RAW 与视频，扫描结果与实际导入范围不一致 | B3 | `scan.py` `scan_increment` 覆盖视频与同名配对 RAW，排除孤立纯 RAW（拍板 6.3） | verify_b3_fs_005、verify_culling | **通过** |  |
| BT-RAW-001 | 原地重命名 RAW/JPG 配对文件后未同步 DB `raw_path` | B3 | 成对 RAW `photo_id=null`+`main_photo_id`；重命名/恢复同步 `raw_path` 与 hash（ops_journal/importer/exporter/db_reconcile） | verify_b3_journal_raw_001、verify_b3_journal_exporter/importer | **通过** |  |
| BT-EXP-001 | 原地批量重命名两阶段失败时 tmp 文件不恢复，可能遗留临时文件/冲突 | B3 | `exporter.py` rename 两阶段原子日志、独占临时名/无覆盖落定/回滚与恢复；`apply_rename_to_db` 条件更新+raw_path 同步 | verify_b3_journal_exporter、verify_export | **部分通过** | 真实 exporter rename 入口 + 崩溃/冲突/环换名 24 断言 + 无 forced 对账测试；真实图库副本/断电未验。 |
| BT-EXP-002 | 复制导出直接写最终目标，中断/磁盘不足留不完整目标文件 | B3 | `exporter.py` copy_export 先写 part（身份/fsync/hash 校验）再落定 final，日志可恢复 | verify_b3_journal_exporter | **部分通过** | copy_export part/final/恢复 24 断言 + 无 forced 对账；真实磁盘满/断电未验。 |
| BT-QUEUE-001 | 视频时长成功但首帧缩略图失败后无重新入队入口 | B3 | `controller.py` `queue_video_thumb_retry/_video_tick` + `settings_page.py`「重试缺失视频缩略图」，不无限自动重试 | verify_b3_queue_001、verify_video | **部分通过** | 真实坏视频解码失败样本/设置页按钮真窗口截图未验。 重试队列逻辑测试 + verify_video PASS；真实坏视频样本、设置页按钮真窗口截图未验。 |
| BT-DB-007 | Sidecar dirty 仅存内存，异常退出丢待写目录 | B3 | `db.py` `settings.sidecar_dirty_json` 持久 dirty+`_mark_dirty_tx` 业务同事务；26 个 db 调用点+exporter/importer/timeline actions 迁移；flush 成功才清 | verify_b3_db_007、verify_sidecar、verify_b4_exit 联合 | **通过** | 多线程极端并发压力未测；单连接事务/回滚语义通过。 逐调用点复核 28 个 db 函数 + 4 个外部写入点；lead 发现并补上 unify_burst_species dirty；B4 强制退出联合 flush PASS；极端并发压测未做。 |
| BT-DB-006 | 应用退出未停止/等待识别线程 | B4 | `controller.py` 统一退出状态机+`worker.py` RecognizeWorker stop/kill 策略；`main_window.py` closeEvent 超时/重试/强制退出标记 | verify_b4_exit（真实 MainWindow closeEvent+强制退出恢复联合） | **部分通过** | 全量模态对话框线程注册表未覆盖。 统一退出/强制退出+B1/B3 联合 106 断言通过；本轮补齐 Aesthetic/Burst/Sharpness/GroupRescue/UI worker 线程连接关闭；模态对话框线程覆盖仍遗留。 |
| BT-ASYNC-001 | 高德 POI 搜索无请求代际保护，旧响应可覆盖新结果 | B4 | `map_page.py` `PoiSearcher` 请求代际令牌，旧成功/错误/超时响应丢弃；页面关闭/重搜索失效 | verify_b4_async_001 | **通过** |  |
| BT-CULL-002 | 美学评分未先应用 EXIF Orientation，旋转图评分失真 | B5 | `aesthetic.py` `score_file` 评分前 `ImageOps.exif_transpose` 再 RGB/resize | verify_b5_media_exif、verify_rating_writeback、verify_file_rating | **部分通过** | 真实旋转 RAW/大批量评分性能未验。 评分前 exif_transpose 测试 PASS；真实旋转 RAW/批量性能未验。 |
| BT-REV-001 | 未识别照片批量人工标注非原子，中途失败留部分写入 | B5 | `db.py` `add_manual_records/remove_manual_records` 单事务+回滚+同事务 dirty；`species_page.py` 批量标注/撤销统一进 `MarkUndo`（lead `e3effc2`） | verify_b5_db_stats、verify_b5_ui_core、verify_marks_value、verify_notify_undo、verify_b3_db_007 | **通过** |  |
| BT-SP-001 | 鸟种页数据签名遗漏人工确认后的生效鸟种，改判后列表不刷新 | B5 | `species_page.py` `_data_sig` 纳入生效种/confirmed_code 变化摘要 | verify_b5_ui_core、verify_b5_cross | **通过** |  |
| BT-SP-002 | 生涯编号在多个鸟种首见时间相同时缺稳定次级排序 | B5 | `db.py` `lifers`/`species_overview` 加 `taken_at/photo_id/record_id/code` 确定性 tie-breaker | verify_b5_db_stats、verify_b5_cross | **通过** |  |
| BT-VIEW-001 | 人工确认鸟种不在 AI top5 时查看器下拉框可能显示错误当前鸟种 | B5 | `viewer.py` 候选下拉始终包含当前 `eff_code`（不在 top5 时追加选中），打开不改库 | verify_b5_ui_core、verify_rating_writeback、verify_viewer | **通过** |  |
| BT-CMP-001 | 对比模式打星/改选片后不重新计算推荐排序 | B5 | `compare_dialog.py` 打星/选片后重算推荐排序并保持两格当前照片/游标 | verify_b5_ui_core、verify_marks_value、verify_culling | **通过** |  |
| BT-CMP-002 | 对比模式未处理离线/丢失/无法解码照片，可能白屏 | B5 | `compare_dialog.py`/`viewer.py` 离线/丢失/无法解码占位说明，清空旧图、可继续操作 | verify_b5_ui_core、verify_b5_cross、verify_offline | **通过** |  |
| BT-TL-001 | 时间线数据签名遗漏标签/作品集关系，变化后刷新被跳过 | B5 | `timeline/__init__.py` `_data_sig` 纳入标签/作品集关系与确认种摘要 | verify_b5_ui_core、verify_b5_cross、verify_timeline_* 回归 | **通过** |  |
| BT-SELECT-001 | 时间线多选集合残留被其他页面移除照片的失效 ID | B5 | `timeline/__init__.py`/`select_bar.py` 刷新与批量前清理失效 ID；跨筛选隐藏保留并提示「隐藏项 N 张」 | verify_b5_ui_core、verify_timeline_select、verify_batch_ops | **通过** |  |
| BT-MAP-002 | 编辑鸟点时无法清空已有经纬度（None 同时表示未修改与清空） | B4 | `db.py` `update_spot(clear_lat/clear_lon/clear_coords)` 显式 SQL NULL；`map_page.py` 清空坐标入口/标记同步 | verify_b4_map_002、verify_spot_segments、verify_sidecar | **通过** |  |
| BT-MAP-003 | EXIF GPS 解析未校验经纬度及度分秒范围 | B5 | `exif.py` GPS DMS/Ref/范围校验（纬度±90、经度±180、分秒[0,60)），非法回 (None,None) | verify_b5_media_exif、verify_rating_writeback | **通过** |  |
| BT-PRIV-002 | 分享卡默认地点含精确鸟点名称，可能暴露敏感鸟点 | B5 | `share_dialog.py` 默认地点城市/地区级 + 「显示精确鸟点」开关（默认关）；`db.photo_detail` 带 `spot_city` | verify_b5_ui_core、verify_share_dialog、verify_share_exif、verify_b2_share_001 | **通过** |  |
| BT-TAG-002 | 标签/作品集对话框点击取消前已落库，留下空项目 | B5 | `tag_pick_dialog.py` 标签/作品集暂存到保存时统一落库；db `photo_tags_set`/`collection_set_photos` 异常回滚 | verify_b5_ui_core、verify_culling、verify_collections | **通过** |  |
| BT-BURST-001 | 手动合并相邻帧无时间过滤，可跨日期合并同鸟种照片 | B5 | `burst_actions.py` 手动合并相邻帧按 EXIF 时间链（≤2s）、同种/未锁定/同日期过滤并提示 | verify_b5_ui_core、verify_burst、verify_burst_ops | **通过** |  |
| BT-MED-001 | 原图存在但无法解码时查看器无明确提示，视口空白 | B5 | `viewer.py` 解码结果判定、清旧图并显示含路径/原因类别的明确占位；`media_problem_text` | verify_b5_ui_core、verify_b5_cross、verify_offline | **通过** |  |
| BT-MED-002 | 缩略图缓存损坏不保证自愈，长期空图 | B5 | `media.py` 缩略图可解码校验/损坏缓存自愈/原子替换/`ensure_thumbnail_status`，不删原图 | verify_b5_media_exif、verify_b5_cross、verify_video、verify_grid_virtual | **通过** |  |
| BT-META-001 | XMP 明确无星/拒绝旗标仍回退旧 EXIF 星级 | B5 | `exif.py` `_rating_from_sources` 区分 XMP Rating 缺失与显式 0/拒绝旗标，显式值不回落 EXIF/Percent | verify_file_rating、verify_b5_media_exif、verify_rating_writeback | **通过** |  |
| BT-PRIV-001 | 静态站重建不清理旧图片，已撤下照片可能继续公开 | B6 | `static_site.py`/`site_sync.py`：独立临时目录完整构建→唯一引用集校验→原子替换/失败恢复；同步清单仅引用集；旧部署保护清理+state_dir+清理摘要（lead 接线） | verify_b6_priv_001、verify_static_site、verify_site_sync（临时桩凭据通过；真机 Cloudflare 未验） | **部分通过** | 真实 Cloudflare Pages 旧生产/预览 URL、删除 API 权限与 CDN/浏览器缓存未真机验证。 本地静态站/同步清单/旧部署保护清理测试 PASS；真实 Cloudflare Pages 旧生产/预览 URL、删除 API 权限、CDN/浏览器缓存未验。 |
| BT-XMP-001 | 写回 XMP 整体替换，丢失第三方元数据 | B6 | `xmp_write.py` DOM 命名空间合并只改管理字段、保留第三方字段；完整文件验证+备份+原子替换/失败保全；`maybe_write_for_photo_detail`（lead 接线批量原因） | verify_b6_xmp_001（59 断言）、verify_xmp、verify_rating_writeback | **部分通过** | 真实照片样本的第三方 XMP 元数据兼容性测试与海量真实照片写回性能未验（产品范围不含 Lightroom 集成/插件/往返）。合成 JPEG/第三方 XMP 元数据兼容性测试 59 断言 + verify_xmp/rating_writeback PASS。 |
| BT-DB-005 | 缺完整性检查与用户恢复流程 | B6 | `settings_page.py`/`main.py`：只读完整 integrity_check 分级、需人工项统一读取、recovery_reports 明细、诊断 JSON 导出、非 NTFS 指引、启动 notices；B1 底座 | verify_b6_db_005（含 B1 G/H/K/M/N 复核）、verify_db_startup_gate、verify_db_recovery_* | **通过** | 真实旧图库副本损坏/恢复演练未做（不碰真实图库约束）。 integrity_check/诊断 UI/报告导出测试 + 真实旧库副本损坏恢复（从备份恢复 760 照片，报告写入）通过；真实 UI 手工点击恢复未做。 |
| BT-PACK-001 | 多次增量数据包后「恢复内置数据」只能恢复最近一次涉及文件，无法回完整出厂状态 | B6 | `data_pack.py` 出厂快照校验（manifest/逐文件 sha/大小）+ `restore_builtin` 按出厂快照恢复全部不一致管理文件 | verify_b6_pack_001_002、verify_data_pack | **通过** |  |
| BT-PACK-002 | 恢复内置数据不是事务操作，中途失败留半恢复状态 | B6 | `data_pack.py` 恢复前备份现状、逐文件 tmp+fsync+sha+replace，失败全量回滚，幂等，来源缺失不改文件 | verify_b6_pack_001_002（失败回滚/幂等/来源缺失） | **通过** |  |
| BT-PKG-001 | 缺模型资产时 GUI 便携版可能无可见提示直接退出 | B6 | `main.py` `missing_model_assets/missing_optional_models`+Qt QMessageBox/原生 MessageBoxW 双语文案；缺主/检测模型 exit 2，可选缺失降级提示 | verify_b6_pkg_001 | **部分通过** | 合成/桩测试 PASS；真实冻结 exe 删除模型后的可见对话框截图未验。 |
| BT-PKG-VERIFY-001 | 包内断言未覆盖全部运行时资源，不能单独证明便携包完整 | B6 | `runtime_resources.json`+`runtime_manifest.py`+`assert_pkg_100.py`：6 模型/数据/地图/brand/模板/文档/许可清单校验，区分真实/占位 | verify_b6_pkg_001、verify_b6_placeholder_smoke、verify_b6_zip_e2e（合成占位） | **通过** | 真实冻结 dist 资源断言见 RC 结果。 |
| BT-PKG-VERIFY-002 | 缺明确冻结尾解压端到端启动验证 | B6 | `verify_b6_zip_e2e.py` 干净解压+资源清单+冻结 exe 首启/建库/quick_check/关闭/重开；`verify_b6_placeholder_smoke.py` 占位合成包后端全链路 | verify_b6_placeholder_smoke、verify_b6_zip_e2e（合成占位；真实冻结包见 RC 结果） | **部分通过** | 真实冻结 exe 启动/真实模型 E2E 见 RC 结果；占位冒烟不等同真实模型验收。 占位冒烟 + 旧 RC zip 干净解压 E2E + 冻结 exe --recognize-worker 真实模型识别（comkin1 0.99997）通过；未覆盖冻结 exe 内 GUI 导入/美学全链路，且当前 final-accept-41 代码尚未重打包 RC。 |
| BT-CI-001 | 大量功能验证脚本未纳入 GitHub CI，提交成功不代表核心回归通过 | B6 | `.github/workflows/ci.yml` functional-checks（B6 精选+B1 无模型复核+lead 补入 13 个 B2/B3/B5 无 Qt 脚本）；`verify_b6_ci.py` 结构/引用检查 | verify_b6_ci；干净跟踪文件副本 29 个 CI 功能脚本实跑全 0；GitHub Actions run #35 全绿 | **通过** | GitHub Actions run #35（id 49921595834，提交 db1739a）static-checks/security-checks/functional-checks 全部 success，真实绿色记录；此前 #32/#33 失败根因（i18n/PySide6 间接依赖/secrets 被跳过）与 #34 暴露的 pypinyin/pillow_heif 依赖均已修复，check_secrets 独立 job 必跑。 |
| BT-LIC-001 | 默认地图免 Key 瓦片与随包省界数据授权风险 | B6 | `license_exceptions.json` 记录 2 条已拍板内部风险例外（非许可授予）+ NOTICE/PRIVACY/设置页如实披露 | verify_b6_lic_001_002、verify_b6_config_sec、verify_public_docs | **证据不足待验证** | 例外清单仅为内部已接受风险记录，不是许可授予；授权风险未消除。 例外清单 2 条 + NOTICE/PRIVACY/设置页披露 PASS；授权法律风险按拍板未消除、无外部法律证据。 |
| BT-LIC-002 | 许可证缺失采用失败继续构建，可能发布缺许可文本的包 | B6 | `make_release.py`/`runtime_manifest.py` 最终 dist 实际组件许可核对与公开构建严格阻断；`verify_release_licenses.py` 扩展用例 | verify_b6_lic_001_002、verify_release_licenses | **通过** | 真实 public 构建许可严格模式结果见 RC；法律意见未提供。 公开构建严格许可校验 + assert_pkg_100 --public 253/0 PASS；当前代码未重打包。 |
| BT-CONFIG-001 | 第三方凭据与普通设置同库明文保存 | B6 | 按拍板 5.13 维持现状：设置页地图/云同步卡说明本机图库保存/可逆混淆非加密/公开版不内置；NOTICE/PRIVACY 披露 | verify_b6_config_sec、verify_public_docs | **证据不足待验证** | 按拍板维持现状，未消除风险；残余风险已披露。 按拍板维持现值+披露+设置页截图；凭据仍可逆保存，残余风险未消除。 |
| BT-SEC-001 | Cloudflare Token 固定 XOR 混淆，不能提供实际保密 | B6 | 按拍板 5.13 不轮换不重构：NOTICE/PRIVACY 与设置页披露 CF Token XOR+Base64 非加密及残余风险 | verify_b6_config_sec、verify_public_docs | **证据不足待验证** | 按拍板不轮换/不重构，残余风险已披露。 按拍板不轮换/不重构+披露；XOR+Base64 非加密残余风险未消除。 |
| BT-LIFE-EXIT-001 | 第23轮《一、本轮发现的问题》BT-LIFE-001：关闭软件时没有停止或等待正在执行的照片导入线程（原记录 L7565；原文编号 BT-LIFE-001） | B4 | 统一停止顺序 scan→import→recognize→other，禁止退出中入队；超时对话框与 `.forced_exit.marker`（B1 原子写）；scan/Burst/temp_id 停止协作（lead `e3effc2`） | verify_b4_exit、verify_shell_state、verify_import_confirm、verify_culling | **部分通过** | Aesthetic/Burst/Sharpness 线程 SQLite 连接显式 close 未统一实现；真实 OS 崩溃/断电不宣称。 scan/import/recognize/other 停止顺序与强制退出恢复联合通过；逐文件扫描停止/Burst/temp_id 协作停止已接线；真实 OS 断电不宣称。 |
| BT-LIFE-STAT-001 | 第17轮《一、本轮发现的问题》BT-LIFE-001：生涯之最中的「拍摄最多物种」统计的是识别记录条数，而不是照片数量（原记录 L5508；原文编号 B… | B5 | `life_page.py` 拍摄最多改 `COUNT(DISTINCT v.photo_id)`，保留拒绝片不扣除口径 | verify_b5_ui_core、verify_b5_cross | **通过** |  |

### A3. 关键数据安全调用链复核结果

1. **`app/db.py`（迁移/外键/事务/连接）**
   - 每连接 `PRAGMA foreign_keys=ON`（主连接与线程本地连接均验证）；`_migrate` 内 DB-008 关联表按列/约束检查，备份+legacy 可重建；`quarantine.photo_id` 可空小迁移（先备份、行数核对、失败回滚）；`fill_species` 改 `ON CONFLICT(code) DO UPDATE`。
   - `add_manual_records/remove_manual_records` 单事务+回滚+同事务 `_mark_dirty_tx`；28 个 db 业务函数 + 4 个外部写入点逐调用点核对；本轮补上 `unify_burst_species` 改写后的同事务 dirty（原审计漏项），并为所有线程本地连接新增 `Library.close_thread_conn()`。
   - 真实旧库副本（760 照片/756 识别记录，旧 schema）通过 `startup_gate` 迁移，`quarantine` 已迁移为可空，行数保持 760/756/11171，quick_check ok、FK checkout 0；`fill_species` 重刷后 records 仍 756、FK=0。原始输出 `raw/old_library_migration_after_fixes.txt`、`raw/old_library_fill_species_fk.txt`。
2. **`app/core/db_safety.py`（备份/锁/原子操作）**
   - 秒级唯一命名、独立连接 Backup API、quick_check 验证、`.part` 无覆盖落定；protect 保留 ≤3 份、normal 保留 ≤7 份；`write_replace_atomic` P-3 F1 崩溃注入通过（0 failing cells，使用系统 Python 避免 venv 子进程句柄释放延迟）。
   - 本轮修复：`scan_startup_residues` 的 R-d 仅识别 `catalog.corrupt-*.db` 主存档，不再把 `.db-shm/.db-wal` 侧车误报为未知 recovery_id（此前在真实旧库副本恢复演练中触发虚假提示，已复测无提示）。
3. **`app/core/db_recovery.py`（启动门/恢复状态机）**
   - T0 标记优先→T3 protect→T4 quick_check→T5 锁→T5b 锁内重读/残留→T6–T9 recovery-mode 对账/dirty→T10 normal→T11 Library 迁移→T12 sidecar flush→T13 FK 报告→T14 删强制退出标记；C-B 14 状态机会话持久化；所有失败分支不静默迁移。
   - 本轮修复独立复核发现的结构性缺口：过去仅 `had_forced_exit` 才执行 T6–T9/T12，OS 崩溃/断电（无强制退出标记）遗留的未终态 `ops_journal` 与持久 dirty 会被正常路径越过；现改为发现任何未终态 journal（忽略 `_needs_attention`/corrupt 留证）或持久 dirty 也执行同一受限对账+flush（不伪造 forced 标记，不自动执行未经授权的 DB 改动）。`verify_final_acceptance_fixes.py` 实际构造无 forced 标记的 `import_copy` 残留：自动补登记、旧照片保留、日志收敛删除、dirty flush 写出 sidecar 并清空，二次启动幂等。真实旧库副本损坏后从备份恢复：760 照片/756 记录保留、quick_check ok、FK 0、recovery_reports 两份 JSON 写入，二次启动无残留提示（`raw/old_library_corrupt_recovery_after_fixes.txt`）。
   - 用户可见文案已接入 `t()`，内部控制台诊断保留稳定错误码（`[c_b_no_candidate]` 等）；启动门之前只读 peek `settings.lang` 使英文对话框可用；`check_i18n_static` 已 CLEAN。
4. **`app/core/db_reconcile.py` / `ops_journal.py`（文件路径协调与日志合约）**
   - 独立复核确认契约字段 `expected_hash/db_file_hash/photo_id=null+main_photo_id/delete_verified_source` 与真实入口闭环；importer（24 断言）、exporter rename/copy_export（24 断言）、RAW-001（10 断言）、writer（59 断言）、recovery（234 断言）实际通过。
   - 发现并修复的缺口：无 forced 标记残留 journal 不收敛（已修复+新测试）；其余恢复矩阵、needs_user 保留、越界路径 403 等按原测试通过。
5. **Sidecar（镜像/同步/恢复）**
   - SQLite 仍是唯一工作存储/查询源，`.birdtrace.json` 仅镜像导出与回填；DB-007 持久 `sidecar_dirty_json` 同事务写入、flush 成功才清、失败/离线保留；T8/T12 与 B4 强制退出联合验证通过；`TAG-001`/`SP-001`/`TL-001`/`META-001` 字段级回归通过。
6. **程序退出（后台线程/连接/窗口清理）**
   - `AppController` 统一状态机：scan→import→recognize→other 停止顺序、超时对话框/重试/强制退出原子标记（标记写失败不退出）、全部 worker 停止后 flush_sidecar→关库；`verify_b4_exit` 106 断言通过，含真实 MainWindow closeEvent、真实模态按钮、强制退出后 B1 startup_gate + B3 三个真实 journal 对账 + dirty flush + 人工记录保留。
   - 本轮修复：AestheticWorker/BurstWorker/SharpnessWorker/GroupRescueWorker 及 UI 侧导出/批量分享/年鉴 PDF/数据包/扫描/导入等使用线程本地 DB 连接的 QThread 均在结束时显式关连接；独立窗口在主窗退出/整窗重建前统一 `close_all(owner=...)`。
7. **跨批硬约束（§5.8）复核**
   - 1) DB-004 × FS-001/TAX-001：每连接 FK=ON + B2 两个专项 + 真实旧库副本迁移/fill_species/FK=0 联合验证通过；`main` 未合并，DB-004 正式发布门禁仍待整体签字。
   - 2) ops_journal 契约独立复审：P1/P2 问题已闭环并有测试；但独立审查报告原文未单独入库（仅任务表与契约文档记录），属证据链小缺口，建议随最终发布归档。
   - 3) 第五轮 importer 半成品未作为完成依据；本轮确认 `impl-41` 中 importer 已完整重写、主工作树三文件未动。
   - 4) B3 真实入口：importer copy/move、exporter rename/copy_export 均产生契约日志并有崩溃/恢复测试；`mode=ref` 无文件操作不写日志合理。
   - 5) DB-007 逐调用点：28 个 db 业务函数 + 4 个外部写入点（原报告 26 已过时），本轮补 `unify_burst_species` dirty；`sidecar_dirty` 与业务同事务 commit/rollback 验证通过。
   - 6) B4 × B1 × B3 联合：verify_b4_exit 真实执行通过。
   - 7) 破坏性测试隔离：本轮所有测试均在独立临时目录/库副本（`D:/tmp2/_final_regression_final_runs`、`_wa_run_*`、`_accept_*`）执行；真实图库只使用 `_b1_pre_backup/library_backup_20261216` 副本，未触碰真实库原件。

### A3.5 独立复核额外发现的缺口与本轮修复

1. **DB-007 审计计数与漏项**：原报告写 26 个 db 函数，实际 grep 为 28 个（含 B5 新增 `add_manual_records`/`remove_manual_records`）；`unify_burst_species` 改写 records/photos 后未标 sidecar dirty。→ 已在 `unify_burst_species` 内补齐同事务 `_mark_dirty_tx` 并新增 `verify_final_acceptance_fixes.py` 用例。
2. **无强制退出标记的崩溃不触发对账**：原 `startup_gate` 仅在 `had_forced_exit` 时跑 T6–T9/T12，OS 崩溃/断电（无标记）会越过残留 ops_journal/dirty。→ 已改为发现未终态 journal（忽略 `_needs_attention`/corrupt 留证）或持久 dirty 即执行受限对账+flush，不伪造 forced 标记；新增测试构造无标记残留 `import_copy`：自动登记、旧照片保留、日志收敛、dirty flush、二次启动幂等 PASS。
3. **后台线程 SQLite 连接未关闭**：Aesthetic/Burst/Sharpness/GroupRescue 及 UI 导出/批量分享/年鉴 PDF/数据包 worker 使用线程本地连接但无显式关闭；→ 新增 `Library.close_thread_conn()`，全部使用 `lib` 的 QThread 均在 finally 调用；其余 17 个 QThread 逐个审计无 lib DB 访问。
4. **i18n 归属与 CI 阻断**：98 处裸中文全部来自本轮 B1 新代码（`main.py` 18 / `db_recovery.py` 61 / `db_reconcile.py` 18 / `db_safety.py` 1），原报告称“既有基线”不准确；→ 已按用户可见/内部诊断区分整改（90 处 t()、7 处控制台诊断稳定错误码、1 处 JSON 契约数据字段有据豁免），`I18N_STATIC CLEAN`，CI static-checks 已绿。
5. **check_secrets 被前一静态检查跳过 + SQL 误报**：→ 新增独立 `security-checks` job，且 static/functional 步骤 `if: !cancelled()` 保证全跑；`check_secrets` 精确忽略 `WHERE/AND key='...'` SQL 列名比较，`SECRET_HITS=0`；CI 绿色。
6. **恢复存档侧车误报**：真实旧库副本损坏恢复后 `catalog.corrupt-*.db-shm/.db-wal` 被 R-d 误当未知存档产生虚假提示；→ 仅识别 `.db` 主存档，复测无虚假提示。
7. **CI 未装功能依赖 / share 测试间接 Qt**：run #34 暴露 `pypinyin`/`pillow_heif` 缺失，且 `verify_b2_share_001` 经 `share_dialog` 间接导入 PySide6；→ 抽出纯 Python `share_meta.py`，CI 安装 `pillow pillow-heif pypinyin blake3`；run #35 全绿。

### A4. 本轮 CI 修复与 GitHub Actions 最终结果

原始失败根因（run #32/#33）与本轮额外发现（run #34）及修复：

1. **PySide6 间接依赖**：`verify_b6_priv_001.py → static_site._map_svg → app/core/yearbook.py → PySide6`。修复：新增纯 Python `app/core/china_geo.py`，搬移 `_load_geo/map_box/proj_geo/province_rings/province_centers/region_province_name/ADCODE_TO_REGION`；`static_site.py` 直接 import `china_geo`；`yearbook.py` 保留 Qt `province_paths` 并重导出旧符号（兼容既有测试）；`distribution_map.py` 反向 import 同一映射。另 `verify_b2_share_001.py` 通过 `app.ui.share_dialog` 间接拉入 Qt：新增纯 Python `app/core/share_meta.py` 承载 `default_photographer`，`share_dialog.py` 重导出，测试指向纯 helper（仍断言 share_dialog 集成调用）。
2. **国际化静态检查 98 处**：`app/main.py` 18 处用户可见文案接 `t()`（启动保护阻断对话框、涉及文件、重新检查/重试回退/重试/退出、日常/保护备份、损坏提示、可用备份、确认恢复、schema 异常提示），并增加启动前只读语言 peek；`db_recovery.py` 54 处用户可见 outcome/notice 接 `t()`，7 处 `ui.notify` 控制台诊断改为稳定错误码英文诊断（不污染用户对话框文案）；`db_reconcile.py` 18 处接 `t()`；`db_safety.py:827` 为恢复报告 JSON 数据字段，保留中文并注明契约数据依据后单处 `# i18n:ok -- JSON data field`。未批量加豁免；`tools/check_i18n_static.py` 输出 `I18N_STATIC CLEAN`。
3. **check_secrets 被跳过与误报**：`.github/workflows/ci.yml` 新增独立 `security-checks` job（`check_secrets --tracked-only` 必跑，不受其他 job 失败影响）；static/functional 步骤加 `if: ${{ !cancelled() }}`，多脚本步骤用 `fail=0/|| fail=1` 累计确保每个脚本都执行。`tools/check_secrets.py` 精确排除 SQL `WHERE/AND key='...'` 列名比较误报；`SECRET_HITS=0 FILES=965`。
4. **functional 环境依赖**：run #34 暴露 CI 仅装 pillow/blake3，缺少应用模块的 `pypinyin`（拼音迁移）与 `pillow-heif`（exif 导入）；已把 `pillow pillow-heif pypinyin blake3` 加入 functional-checks 安装步骤（均为轻量 wheel，不引入 Qt/模型），不跳过任何测试。
5. CI 运行结果：**GitHub Actions run #35（run id 49921595834，提交 `db1739a`）已完成且全部成功：static-checks = success，security-checks = success，functional-checks = success**（https://github.com/passant2000/birdtrace-win/actions/runs/49921595834）。**最终验收提交 `4b29424` 的 CI run #36（run id 49932084063）同样 static-checks/security-checks/functional-checks 全部 success**（https://github.com/passant2000/birdtrace-win/actions/runs/49932084063）。
   - 相关提交：`0c5353f`（主要修复，run #34 部分通过后暴露缺失依赖）、`db1739a`（补依赖，run #35）、`4b29424`（最终报告+连接关闭优化，run #36 全绿）、`81a3c0f`（报告补录 run #36 结果，文档改动 CI run #37 三 job 全绿）。
   - 本分支最终提交 `1e2cc26` 的 CI run #38（run id 49932577135）三 job 全部 success；post-audit 整改分支的最新 run 见新报告。
   - 完整日志与失败步骤证据已核对（run #34 functional step 9 占位冒烟 failed：ModuleNotFoundError pypinyin；step 11 B2/B3/B5 failed：pypinyin/pillow_heif）。

### A5. 真实环境验证结果（与分类）

| 项目 | 类别 | 本轮实际结果 | 证据/限制 |
|---|---|---|---|
| 真实旧库数据库迁移/恢复 | 需要真实图库副本验证 | **已执行（副本）**：760 照片/756 记录旧库副本 `startup_gate` 迁移通过，行数保持、quick_check ok、FK=0、privacy schema由 NOT NULL 迁移可空；`quarantine` 旧表无数据但 schema 迁移；损坏副本从 normal 备份恢复成功，报告写入、二次启动无提示；`fill_species` 后记录保留、FK=0 | `raw/old_library_migration_test.txt`、`old_library_migration_after_fixes.txt`、`old_library_corrupt_recovery_test.txt`、`old_library_corrupt_recovery_after_fixes.txt`、`old_library_fill_species_fk.txt`。未在用户当前真实图库原件上操作；副本来自旧备份 |
| 5 万张图库新增备份功能耗时/空间 | 可自动化（合成 50k）/真实库需副本 | **合成 50k 实测**：首次启动含迁移+备份 5.03s（protect 40.7MB + pre-migration 43.3MB + normal 40.7MB = 124.6MB）；稳态 3 次启动 1.93/2.12/3.30s，备份目录保留 8 个 .db 共 344MB；P-8 基线 cold avg 0.785s/hot 0.942s、单备份 40MiB、quick_check 0.192s、steady 7 keep 280.2MiB/peak 320.2MiB、T3+T10 估 1.95s。**用户既有真实 5 万张图库功能实测保留（不否认）**；真实 5 万张库上“新增备份”的耗时/空间**仍需真库副本重测** | `raw/p8_backup_baseline_50k.txt`、`raw/build_50k_and_startup_gate.txt`、`raw/actual_50k_steady_state.txt`。P-8 为合成库；不把合成结果称作真实库实测 |
| OS 崩溃/异常终止/断电 | 需真机/硬件级验证 | F1 进程崩溃可测并已测：P-3 2000 次 create/replace 崩溃注入 0 failing（系统 Python）、marker_durability 316.5s PASS、marker_fail 44/44 PASS；本轮修复无 forced 标记残留 journal/dirty 对账并新测通过。**F2 操作系统崩溃 / F3 断电无法在本环境安全模拟 → 待验证** | `B6/raw/full_regression/rerun_*`、`raw/verify_final_acceptance_fixes.txt`。F1 结果不外推 F2/F3 |
| FAT32/exFAT/SMB 等文件系统 | 需真实卷环境 | 本机仅 C:/D: 两个 NTFS 固定卷（`Get-Volume` 实测）；无 FAT32/exFAT/SMB/移动卷。代码对非 NTFS 自动恢复拒绝路径已由 P-6 与单元测试覆盖，但真实非 NTFS 卷未测 → **待验证** | 卷清单与 P-6 raw；不以 NTFS 推断其他文件系统 |
| 第三方 XMP 元数据兼容性（真实照片样本） | 可做真实照片样本的第三方 XMP 元数据兼容性测试（不做 Lightroom 集成/插件/往返） | 合成 JPEG/第三方 XMP 风格 XML 59 断言通过 + verify_xmp/rating_writeback 通过；真实照片样本的第三方 XMP 元数据兼容性测试未执行 → **待验证** | `raw/verify_window_management.txt` 外链；`B6/raw/verify_b6_xmp_001.txt` 等原有证据 |
| Windows 冻结便携包真实模型推理 | 需 Windows 真实环境 | 对原 RC 公开构建（`2d003f1` 生成，1.2GB，`packaging/dist/birdtrace`）执行 `鸟迹BirdTrace.exe --recognize-worker --assets ... --cpu`：真实 ONNX 识别返回 `comkin1` conf=0.99997（`Alcedo atthis`），exit 0，7.46s；原 RC zip 干净解压首启/建库/quick_check/重开 ALL PASS。**当前 `final-accept-41` 代码(0c5353f/db1739a/4b29424)尚未重新打包 RC**，冻结 exe 内 GUI 导入→缩略图→真实识别→美学评分/备份恢复全链路未自动化 | `raw/frozen_exe_real_model_worker.txt`、`B6/raw_rc/verify_b6_zip_e2e_real_zip.txt` |
| Cloudflare 生产环境清理 | 需要外部生产环境/授权 | 未向真实 Cloudflare Pages 生产资源发出删除请求（破坏性外部操作，需明确授权）；本地 `verify_b6_priv_001` 覆盖清单/保护规则/清理分类/403 失败/状态持久化 ALL PASS；真实旧生产/预览 URL、删除 API 权限、CDN/浏览器缓存 → **待验证（需授权与真机）** | `raw/verify_b6_priv_001.txt`、SQLite 本地证据；原 B6 报告亦明示未真机 |
| 后台线程 SQLite 连接关闭 | 可自动化 | 17 个 QThread 类逐一审计：RecognizeWorker/GroupRescueWorker/AestheticWorker/BurstWorker/SharpnessWorker/PreviewThread/ImportThread/_RootsScanThread/UI _CardsWorker/_ExportWorker/_PdfWorker/_DataPackWorker 在 finally 关线程连接；其余线程不访问 lib DB（自有连接或纯网络/解码）；`Library.close_thread_conn()` 已加；新测试验证调用与线程名 | `raw/verify_final_acceptance_fixes.txt`（PASS）；A3 调用链审计 |

### A5.5 本轮最终全量回归（final-accept-41，2026-12-17）

> 注（2026-12-17 post-audit）：本节 151 个脚本为当时历史结果；当前仓库 verify 脚本数量/结果分类请以 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 与 `docs/post_audit_evidence/full_regression/` 为准（新增脚本亦已纳入）。

- 环境：解释器 `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Qt 真实 Windows 平台；回归未全局设 offscreen）；`verify_db_recovery_marker_durability`/`verify_db_recovery_marker_fail` 使用系统 `C:/Python314/python.exe`（与 B1 原始证据一致，避免 venv 子进程 TerminateProcess 句柄延迟）；每个脚本独立临时目录 `D:/tmp2/_final_regression_final_runs/<name>`。原始输出目录：`docs/impl_41/final_acceptance/raw/full_regression_final/`。
- **151 个 `tools/verify_*.py`（原 149 + 本轮新增 `verify_window_management.py`、`verify_final_acceptance_fixes.py`）实际执行结果**：
  - **PASS：142 个**（含本轮新增窗口专项 56 PASS、最终验收修复测试 17 PASS；`verify_import_enh`/`verify_culling_fix`/`verify_prefs_memory`/`verify_timeline_ctxmenu`/`verify_timeline_reorg` 5 个原先仅因 i18n 失败的业务脚本本轮全部 PASS；`verify_b5_ui_core`/`verify_dup_cull`/`verify_shell_state`/`verify_temp_id_page` 等窗口相关回归 PASS）。
  - **PASS_RERUN：1 个**：`verify_b6_zip_e2e.py`——批跑器误传位置参数导致 argparse error(exit 2)，按脚本契约以 `--placeholder-models --dist <合成占位包>` 补跑 **ALL PASS**（exit 0；`raw/verify_b6_zip_e2e_rerun.txt`）；真实冻结包 E2E 见 A5 旧 RC 证据。
  - **SKIPPED：3 个**：`verify_b5_ui_shots.py`、`verify_b6_ui_shots.py`（截图生成器；B5/B6 截图已生成并人工复核），`verify_tree_nav.py`（人工诊断脚本，依赖真实 `data/_lag_lib` 副本、`app.exec()` 非自动化验收）。
  - **环境/既有基线未通过：5 个**（均非本轮代码回归导致）：
    1. `verify_site_sync.py`：干净树无 gitignored `credentials_local.py`，2 条内置 CF 凭据断言失败；临时测试桩凭据重跑 **exit 0**（`raw/rerun_verify_site_sync_stub_creds.txt`，未复制真实 Key）。
    2. `verify_spot_poi.py`：干净树无 gitignored `credentials_map_local.py`，首条内置高德 Key 断言失败；临时测试桩凭据重跑 **exit 0**（`raw/rerun_verify_spot_poi_stub_creds.txt`）。
    3. `verify_timeline_cols.py`：既有基线仅 900px 窗宽 6px 横滚溢出（其余 5 档窗宽全过；不在 59 项台账，未改布局）。
    4. `verify_usb_scenario.py`：需 `G:/成片` U 盘现场环境，当前不存在，按脚本设计 exit 2（未执行）。
    5. `verify_migration.py`：全部业务断言 `ALL PASS`，但进程退出码 127（QtWebEngine 清理阶段环境问题；同一脚本历史重跑曾 EXIT_CODE=0，`raw/full_regression_final/verify_migration.txt` 与 `raw/rerun_verify_migration*.txt` 均保留）；记“业务断言通过、退出码异常待复核”，不冒充全绿。
- 全量回归期间新增/修改代码后已重新执行关键受影响测试与 `verify_final_acceptance_fixes`（17 PASS）；CI run #35 的 functional/static/security 三个 job 全绿（见 A4）。

### A6. 未解决 / 待验证问题（不冒充通过）

1. F2 OS 崩溃、F3 断电恢复（真实硬件/断电不可模拟）；F1 已测且无 forced 残留 journal 新缺口已修。
2. FAT32/exFAT/SMB/ReFS 真实卷；本机无相应卷。
3. 真实照片样本的第三方 XMP 元数据兼容性测试与真实相机大样批量写回性能（不做 Lightroom 集成/插件/往返）。
4. Cloudflare 生产环境旧部署清理、旧 URL/CDN/浏览器缓存验证（需授权与外部环境）。
5. 真实 5 万张用户图库副本上“新增备份功能”的耗时/空间复测（合成 50k 已测；用户既有真实 5 万张功能实测保留），以及真实旧图库副本上的 UI 手工恢复流程抽查。
6. 当前 `final-accept-41` 代码未重新打 Windows 冻结 RC 包；当前冻结包仅验证了旧 RC 的真实模型 worker 单张推理，未验证当前构建的完整 GUI 全链路（导入/缩略图/真实识别/美学/备份恢复）。
7. 既有窗口专项手工桌面项：物理键盘 Alt+Tab 按键序列、任务栏图标点击、多显示器/高 DPI 抽样（自动测试已覆盖 Win32 顶层资格、SwitchToThisWindow 前台切换、最小化恢复、最大化还原）。
8. 其他非阻塞遗留：极端多线程 dirty 并发压力；v8 F 双实例并发、v7 测试 4 完整场景、reconcile 全部成功分支矩阵未补跑；模态 B 类对话框内部 worker 线程未全部纳入统一退出清单；`ops_journal` 契约独立审查报告原文未归档；真实大库视觉验收。
9. `verify_timeline_cols` 既有 900px 6px 横滚溢出（不在 59 项台账，未修）；`verify_usb_scenario` 需现场 G:/ U 盘（环境限制）；`verify_tree_nav` 为人工诊断脚本不适用。

### A7. 原 59 项是否达到合并 main 门槛

**当前不允许合并 `main`。** 代码层整改质量与证据链真实，59 项中 39 项通过、17 项部分通过、3 项证据不足、0 项不通过；但按原方案严格门槛，真实库原件/损坏恢复 UI、真实照片样本第三方 XMP 兼容性、Cloudflare 生产、F2/F3、非 NTFS、当前构建冻结包 GUI 全链路、跨 50k 真实库备份重测等尚待补齐；且需独立复核与用户签字。合并 `main` 前至少需完成第三部分第 10 条门槛。

---

## 入口：B 部分 · 全软件独立窗口专项整改

### B1. 全软件窗口盘点（源码定义与原始行为）

扫描 `app/` 全部 Python 文件（含 `app/theme`、`app/main.py`，覆盖 QDialog/QMainWindow/QWidget/QFrame + Qt.Window、setModal、setWindowModality、exec/open/show、QMessageBox/QInputDialog/QFileDialog/QProgressDialog 调用链），共发现 **33 个自定义顶层窗口/对话框类**（31 个 QDialog + MainWindow + QFrame YearlyReportDialog；其中 `_DatePopup` 为 Qt.Popup 浮层）、若干 QWidget/Qt.Window 辅助窗体与浮层。完整自定义类清单：

| # | 窗口 | 定义位置（整改后源码） | 主要打开入口（现有源码） | 父子/owner | 整改前模态 | 分类 | 整改结论 |
|---|---|---|---|---|---|---|---|
| 1 | MainWindow | `app/ui/main_window.py:81` | `app/main.py` 创建/show | 无 | 主窗 | 主窗 | 保持；接入窗口注册表 close_all/rebuild 清理 |
| 2 | PhotoViewer | `app/ui/viewer.py:212` | `open_photo_viewer`（timeline `_open`、home/review/collections/species `_open`、life `_open_champ`/`_open`、map_page `_thumb_item`、dup `_open_viewer`、year_review、badge_evidence 共 11 入口） | `self.win` 逻辑，顶层 parent None | **setModal(True)+exec 阻塞主窗** | **A** | 已改非模态单实例；注册表托管；复用切照片；最小化恢复/最大化/关闭验收通过 |
| 3 | CullDialog | `app/ui/cull_dialog.py:38` | `open_cull_dialog`（select_bar `_open_cull`、import_page `_open_cull_ids` 兜底） | 逻辑 `win`；独立顶层 | **setModal(True)+exec** | **A** | 已改非模态单实例；入口接线；回归通过 |
| 4 | DupDialog | `app/ui/dup_dialog.py:785` | `open_dup_dialog`（main_window `_nav_click("dupcull")`、timeline/actions `_open_dups`） | 独立顶层 | exec 模态 | **A** | 已改非模态单实例；done 保存 prefs/停扫/发 library_changed 保留；verify_dup_cull/verify_culling 通过 |
| 5 | CompareDialog | `app/ui/compare_dialog.py:29` | `open_compare_dialog`（viewer `_compare_group`、burst_actions `_compare_group`） | 独立顶层 | exec 隐式模态 | **A** | 已改非模态单实例；关闭回调刷新查看器；窗口专项测试通过 |
| 6 | ReboxDialog | `app/ui/rebox_dialog.py:23` | viewer `_rebox`（单图框选重识别） | viewer 子级 | setModal(True)+exec | C（辅助工具） | 保持模态：单图即时画框-识别工具，依赖查看器当前照片状态，模态可防误操作；理由记录 |
| 7 | QuarantineDialog | `app/ui/quarantine_dialog.py:19` | dup_dialog 移入隔离区确认、timeline/select_bar 隔离区入口 | win | exec | B | 保持模态：含移动/恢复确认与未保存操作；不改为非模态 |
| 8 | AutoCullDialog | `app/ui/auto_cull_dialog.py:42` | cull_dialog 自动预选参数窗 | cull | setModal(True)+exec | B | 保持模态参数窗；done 停 SharpnessWorker |
| 9 | ExportDialog | `app/ui/export_dialog.py:76` | timeline/actions、cull_dialog、collections_page | win | setModal(True)+exec | B | 保持模态执行向导；保留 `_close_after` 取消收尾协议；worker 线程连接关闭修复 |
| 10 | BatchShareDialog | `app/ui/batch_share_dialog.py:138` | actions/select_bar/species/cull | win | setModal(True)+exec | B | 保持模态执行向导；worker 线程连接关闭修复 |
| 11 | ShareDialog | `app/ui/share_dialog.py:176` | viewer `_share` | win | setModal(True)+exec | B | 保持模态；署名 helper 拆至 `share_meta` 纯模块 |
| 12 | BirdReportDialog | `app/ui/birdreport_dialog.py:32` | timeline/actions `_open_birdreport` | win | exec | B | 保持模态（导出/上报向导） |
| 13 | ImportSummaryDialog | `app/ui/import_summary.py:23` | import_page `_maybe_show_summary` | win | exec | B | 保持模态；保留 activeModalWidget 防叠弹；IMP-004 明细已接 |
| 14 | DayCardDialog | `app/ui/day_card_dialog.py:67` | `open_day_card_dialog`（import_summary/timeline actions） | win | setModal(True)+exec | B | 保持模态（出卡保存选择） |
| 15 | HelpDialog | `app/ui/help_dialog.py:69` | main_window `show_help`（导航/F1/设置链接） | main_window | 非模态（旧 `_help_dlg` 复用） | **A** | 迁入统一注册表（保留关闭后隐藏实例复用旧语义，主窗退出统一关）；verify_shell_state/窗口专项通过 |
| 16 | MigrationMapDialog | `app/ui/migration_view.py:402` | species_page `_open_migration_map` | species_page→主窗 owner | 非模态（旧 `_mig_dlg`） | **A** | 迁入注册表，复用切鸟种；保留下载/解码线程 shutdown；回归通过 |
| 17 | DistributionMapDialog | `app/ui/distribution_map.py:148` | species_page `_open_distribution_map` | species_page→主窗 owner | exec 模态 | **A** | 已改非模态单实例；新增 `switch_species` 复用；窗口专项测试通过（WebEngine 真实打开） |
| 18 | SpotDetailDialog | `app/ui/map_page.py:492` | map_page `_open_detail`、life_page `_open_spot` | map/life→主窗 owner | exec 模态 | **A** | 已改非模态单实例；关闭 deleted 回调刷新；窗口专项测试通过 |
| 19 | SpotEditDialog | `app/ui/map_page.py:218` | map_page `_edit_spot/_new_spot/...` | map_page | exec | B | 保持模态（表单确认/删除确认） |
| 20 | MapPickDialog | `app/ui/map_page.py:347` | map_page SpotEditDialog、spot_dialog | 调用者 | exec+MinMax | B | 保持模态地图选点；done/closeEvent 取消 POI 搜索保留 |
| 21 | SpotPickDialog | `app/ui/spot_dialog.py:308` | viewer `_pick_spot` | viewer | exec | B | 保持模态选择器 |
| 22 | BatchSpotDialog | `app/ui/spot_dialog.py:497` | import_page 批量挂鸟点 | import_page | exec | B | 保持模态选择/确认 |
| 23 | SpeciesPickDialog | `app/ui/species_pick.py:19` | viewer/ burst/ batch_share/ export/ species/ select_bar | 调用者 | exec | B | 保持模态选择器 |
| 24 | TagPickDialog | `app/ui/tag_pick_dialog.py:19` | viewer `_edit_tags` | win | exec | B | 保持模态编辑（暂存到保存落库） |
| 25 | CopyrightDialog | `app/ui/copyright_dialog.py:28` | viewer `_edit_copyright` | win | exec | B | 保持模态；窗口专项测试验证 exec 应用级模态仍生效 |
| 26 | BadgeEvidenceDialog | `app/ui/badge_evidence.py:16` | life_page `_no_place_badge_clicked` 等 | win | exec | B | 保持模态证据列表；打开 PhotoViewer 改走非模态 helper |
| 27 | TempIdDialog | `app/ui/temp_id_dialog.py:26` | import_page `_open_temp_id` 兜底（无 switch_to 时） | win | 非模态旧 `_tempid` | **A** | 迁入注册表单例（主路径仍是侧栏 TempIdPage）；verify_temp_id_page 通过 |
| 28 | DbDiagnosticsDialog | `app/ui/settings_page.py:382` | settings_page `_show_db_diagnostics` | settings_page | exec | B | 保持模态工具窗口 |
| 29 | _UpdateResultDialog | `app/ui/about_page.py:102` | about_page 检查更新 | about_page | exec | B | 保持模态结果提示 |
| 30 | _Options | `app/ui/yearbook_pdf.py:23` | yearbook_page `_export_pdf` | win | exec | B | 保持模态选项（PDF 导出） |
| 31 | _DatePopup | `app/theme/widgets.py:556` | ThemedDateEdit `_open_popup` | 日期控件 | Qt.Popup 非模态 | C | 保持现状（WA_DeleteOnClose+引用管理已有） |
| 32 | YearlyReportDialog | `app/ui/report_dialog.py:80` QFrame | `open_yearly_report`（yearbook_page `_export_poster`） | 主窗 owner | 非模态但仅局部变量、无注册/清理 | **A** | 修复：注册表实名单例持有、复用、关闭清理；窗口专项通过 |
| 33 | NotifyPopup | `app/ui/notify_popup.py:53` QWidget | 静态 `NotifyPopup.show` 通知 | 无 | Qt.Tool 浮层 | C | 既有 `_alive` 注册表/上限/自动清理保留（作为注册表设计参考） |

另有 `app/ui/timeline/filters.py:481` 更多筛选 `QDialog(Qt.Popup)` 浮层（C，懒建复用）与地图页鸟点浮卡（页内 QWidget，非顶层窗口）。标准对话框完整调用位置（整改后当前源码）：

#### QMessageBox（133 处）

| 文件 | 调用行号 |
|---|---|
| `app/controller.py` | 401 |
| `app/main.py` | 155, 191, 232, 248, 377 |
| `app/ui/batch_share_dialog.py` | 627, 637, 712, 714 |
| `app/ui/birdreport_dialog.py` | 141, 151, 178, 182, 193, 224 |
| `app/ui/burst_actions.py` | 66, 82, 85, 122, 133, 226, 275, 278 |
| `app/ui/collection_pdf.py` | 219 |
| `app/ui/collections_page.py` | 333, 562, 570, 573, 588, 607, 614 |
| `app/ui/dup_dialog.py` | 1733, 1737, 1777 |
| `app/ui/export_dialog.py` | 496, 498, 525 |
| `app/ui/import_page.py` | 494, 518, 522, 545, 559, 576, 585, 1017 |
| `app/ui/life_page.py` | 1621, 1634, 1647, 1685 |
| `app/ui/main_window.py` | 667, 710, 752, 771 |
| `app/ui/map_page.py` | 290, 898, 1298 |
| `app/ui/quarantine_dialog.py` | 155, 158, 169, 192 |
| `app/ui/review_page.py` | 380, 392 |
| `app/ui/settings_page.py` | 419, 422, 1292, 1314, 1412, 1462, 1535, 1546, 1561, 1612, 1616, 1621, 1631, 1647, 1652, 1726, 1729, 1751, 1775, 1781, 1790, 1795 |
| `app/ui/species_page.py` | 955, 1006, 1060, 1084, 1118, 1132, 1451, 1467 |
| `app/ui/spot_dialog.py` | 895 |
| `app/ui/tag_pick_dialog.py` | 176 |
| `app/ui/timeline/actions.py` | 125, 141, 156, 164, 169, 251, 254, 256, 281, 330, 336, 353 |
| `app/ui/timeline/select_bar.py` | 111, 530, 590, 599, 639, 684, 717, 728, 751, 761, 850, 873, 888, 895, 1150, 1184, 1207, 1217, 1222, 1240 |
| `app/ui/viewer.py` | 960, 984, 1027 |
| `app/ui/yearbook_pdf.py` | 179, 183, 186 |

#### QInputDialog（9 处）

| 文件 | 调用行号 |
|---|---|
| `app/main.py` | 238 |
| `app/ui/batch_share_dialog.py` | 506 |
| `app/ui/collections_page.py` | 629 |
| `app/ui/import_page.py` | 640 |
| `app/ui/map_page.py` | 1176 |
| `app/ui/share_dialog.py` | 668 |
| `app/ui/spot_dialog.py` | 409, 923 |
| `app/ui/timeline/select_bar.py` | 100 |

#### QFileDialog（23 处）

| 文件 | 调用行号 |
|---|---|
| `app/ui/batch_share_dialog.py` | 437 |
| `app/ui/birdreport_dialog.py` | 154, 198 |
| `app/ui/collection_pdf.py` | 58 |
| `app/ui/collections_page.py` | 528, 551 |
| `app/ui/day_card_dialog.py` | 449 |
| `app/ui/export_dialog.py` | 346 |
| `app/ui/import_page.py` | 462, 805, 812, 939 |
| `app/ui/life_page.py` | 1626, 1654 |
| `app/ui/report_dialog.py` | 285 |
| `app/ui/settings_page.py` | 411, 1718 |
| `app/ui/share_dialog.py` | 1110 |
| `app/ui/temp_id_dialog.py` | 116 |
| `app/ui/temp_id_page.py` | 937 |
| `app/ui/timeline/actions.py` | 108 |
| `app/ui/timeline/select_bar.py` | 866 |
| `app/ui/yearbook_pdf.py` | 158 |

#### QProgressDialog（9 处）

| 文件 | 调用行号 |
|---|---|
| `app/ui/burst_actions.py` | 101 |
| `app/ui/settings_page.py` | 1573 |
| `app/ui/timeline/actions.py` | 117, 237, 312 |
| `app/ui/timeline/select_bar.py` | 555, 609, 1231 |
| `app/ui/yearbook_pdf.py` | 166 |

说明：`QMessageBox` 133 处、`QInputDialog` 9 处、`QFileDialog` 24 处、`QProgressDialog` 9 处均保持其原有短暂提示/选择/确认/窗口级进度语义（B/C 类），不做机械非模态化。

### B2. A/B/C 分类决定与理由

- **A 类独立工作窗口（非模态 + 单例复用 + 注册表托管）**：PhotoViewer、CompareDialog、CullDialog、DupDialog、SpotDetailDialog、DistributionMapDialog、HelpDialog、MigrationMapDialog、YearlyReportDialog、TempIdDialog（旧兜底）共 10 个。理由：长时浏览/选片/对比/工具/浏览地图/年鉴/帮助，允许用户在主窗口与其他窗口间并行操作、独立最小化/恢复/最大化/关闭；单例避免重复打开堆积与引用失控。
- **B 类短暂交互/执行向导（保持模态，不进入注册表）**：确认/删除/恢复/覆盖/选择/参数/保存结果/导出向导等（上表 B 行，以及所有 QMessageBox/QInputDialog/QFileDialog）。理由：需要用户先完成当前决定或避免并发修改同一照片/图库状态；模态范围保持原应用级/窗口级语义，未做放宽；`ExportDialog/BatchShareDialog` 保留执行中关闭取消收尾协议，`MapPickDialog` 保留 POI 搜索取消双钩子。
- **C 类辅助浮层/工具（保持现状并纳入清理认知）**：NotifyPopup、_DatePopup、timeline 筛选浮层、地图页浮点卡、QProgressDialog（WindowModal）以及 ReboxDialog（单图框选重识别辅助工具，保持模态）。理由：生命周期与父控件/应用退出关联；已有或由注册表/主窗清理覆盖。

- **逐窗口分类理由补充（覆盖全部非 A 类窗口）**：
  - 文件/数据确认与恢复类：`QuarantineDialog`（移入隔离区/恢复/移除确认，需模态防误触）、`SpotEditDialog`（鸟点表单/删除确认）、`MapPickDialog`（地图选点表单确认）、`_Options`（PDF 导出选项确认）→ 保持模态 B。
  - 选择器/编辑类：`SpotPickDialog`、`BatchSpotDialog`、`SpeciesPickDialog`、`TagPickDialog`、`CopyrightDialog` → 需要用户完成选择/编辑后才能继续原操作，保持模态 B。
  - 参数与结果/执行向导类：`AutoCullDialog`（预选参数）、`ExportDialog`/`BatchShareDialog`（执行中可取消，关闭需走收尾协议）、`ShareDialog`（样式/导出操作）、`BirdReportDialog`（导出/上报选择）、`ImportSummaryDialog`/`DayCardDialog`（结果展示与后续动作）、`DbDiagnosticsDialog`（诊断查看/导出）、`_UpdateResultDialog`（更新结果提示）→ 保持模态 B。
  - 辅助工具/浮层类：`ReboxDialog`（单图框选重识别工具，依赖查看器当前照片，保持模态 C）、`NotifyPopup`（通知，非阻塞自动消失）、`_DatePopup`（日期弹层）、timeline 更多筛选面板（Qt.Popup 浮层）、QProgressDialog（9 处 WindowModal 进度）、地图页鸟点浮卡（页内浮层）→ 保持现状 C。

### B3. 统一窗口实例与生命周期管理方案

- 新增 `app/ui/window_registry.py`：
  - 全局 `WindowRegistry`：`open(key, factory, owner, category, on_reuse, delete_on_close, on_close)`、`register/open_or_register`、`present`、`close_all(owner/category)`、`has/get/active_windows/snapshot/unregister`；强引用持有窗口，`destroyed` + Close 事件过滤器双通道注销；单例 key 复用并将已最小化窗口 `showNormal()` 后 `raise_()/activateWindow()`。
  - A 类窗口打开前脱离主窗 parent（`setParent(None)`）并设置 `Qt.Window | WindowTitleHint | Minimize/Maximize/Close`、`Qt.NonModal`，保证 Windows 任务栏独立按钮与 Alt+Tab 顶层资格；`WA_DeleteOnClose` 默认开启，关闭即从 C++/注册表清理。
  - `HelpDialog` 保留旧行为（关闭后隐藏实例可再次 `show_help()` 复用，不删除）但纳入注册表 owner 统一退出清理；其余 A 类单例复用；PhotoViewer 复用时可切换当前照片/导航列表，Compare/Cull/SpotDetail/DistributionMap/YearlyReport 打开时若已存在则置顶（DistributionMap 可切鸟种）。
- 主窗口生命周期接线：`MainWindow.closeEvent` 在进入退出状态机前 `close_all(owner=self)`（早于 flush/关库，避免孤儿窗口访问已关闭 DB）；`SettingsPage._rebuild_window` 在旧窗 `deleteLater` 前 `close_all(owner=old)`；`Open` 的窗口全部以主窗/页面所属主窗为 owner。
- PhotoViewer 具体整改：`app/ui/viewer.py` 去掉 `self.setModal(True)`，改 `setModal(False)+setWindowModality(Qt.NonModal)`；新增 `open_photo_viewer(lib,win,photo_id,ids,owner,on_closed,viewer_cls)` 单例 helper、`PhotoViewer.open_photo()` 复用切图；11 处入口全部替换为 helper（保留测试替身 fallback `exec()` 兼容）；`timeline/home/review/collections/species` 的 `exec 后 refresh` 改为 `finished` 回调刷新；视频 `rejected→_video_stop` 保留，关闭窗口自动停播。
- 修改文件：新增 `app/ui/window_registry.py`；修改 `app/ui/viewer.py`、`compare_dialog.py`、`cull_dialog.py`、`dup_dialog.py`、`map_page.py`、`distribution_map.py`、`report_dialog.py`、`yearbook_page.py`、`main_window.py`、`settings_page.py`、`species_page.py`、`import_page.py`、`life_page.py`、`home_page.py`、`review_page.py`、`collections_page.py`、`timeline/__init__.py`、`timeline/select_bar.py`、`timeline/actions.py`、`burst_actions.py`、`badge_evidence.py`、`year_review_page.py`；新增 `tools/verify_window_management.py`。
- 其中同时修复的关联问题：线程 SQLite 连接关闭（见 A3/ A5）；`share_meta.py`/`china_geo.py` 纯模块化（见 A4）；i18n（见 A4）。

### B4. 窗口专项测试与 Windows GUI 验收

- 新增 `tools/verify_window_management.py`：在 **真实 Windows Qt 平台**（`platformName()="windows"`，未设 `QT_QPA_PLATFORM=offscreen`）独立临时图库 + 真实 MainWindow 上执行，**56 项 PASS / 0 FAIL**（`docs/impl_41/final_acceptance/raw/verify_window_management.txt`）：
  - 独立工作窗口打开后主窗口仍可切换页面并激活；PhotoViewer `isModal=False`、无 activeModalWidget、脱离 parent、具备最小化/最大化/关闭按钮、Win32 `GetParent/GetWindow(GW_OWNER)=0`、可见且非 ToolWindow；
  - Windows OS 级前台切换（`SwitchToThisWindow`）可在主窗与 PhotoViewer 间往返（与任务栏/Alt+Tab 同一顶层窗口切换路径）；
  - PhotoViewer 最小化→重复打开恢复并切到新照片（复用同实例、index=1、激活）；最大化/还原；局部引用释放后注册表仍持有（无 GC 丢失）；关闭后注销并从 topLevelWidgets 消失，重开新实例；
  - CompareDialog/CullDialog/YearlyReportDialog/HelpDialog/SpotDetailDialog/DistributionMapDialog 非模态独立显示、单例复用/切鸟种、关闭注销；PhotoViewer/Compare/Cull 并行打开，关闭一个不影响其他；
  - B 类 `CopyrightDialog.exec()` 在真实嵌套事件循环中保持 `activeModalWidget` 且 `isModal=True`，不进入 A 类注册表；
  - 连续 5 次打开/关闭 PhotoViewer 无注册表/顶层窗口残留；主窗口 `close()` 后注册表 owner 窗口清空、独立窗口均不可见。
- 既有回归实际通过（真实平台）：`verify_b5_ui_core`（111 checks 0 failed）、`verify_b5_cross`（24 checks 0 failed）、`verify_offline`、`verify_viewer`、`verify_distribution_map`、`verify_shell_state`、`verify_import_enh`、`verify_dex_features`、`verify_marks_value`、`verify_burst_ops`、`verify_cull_mode`、`verify_culling`、`verify_dup_cull`、`verify_temp_id_page` 等（`_wa_*.log` / 全量回归 final raw）。
- 真实窗口截图：`docs/impl_41/final_acceptance/raw/window_modeless_photo_viewer.png` 已人工查看——主窗口（首页）与非模态 PhotoViewer 并排显示，两者内容/布局/按钮清晰无裁切，PhotoViewer 有独立标题栏/最小化/最大化/关闭按钮，主窗口可继续操作；与 B5/B6 既有 100%/150% 浅深截图一致。
- 未验证的窗口人工项：物理键盘 Alt+Tab 组合键与任务栏图标点击的桌面人工操作、多显示器/高 DPI 组合未实际枚举；已用 Win32 顶层资格 + OS 前台切换 + 现有 100%/150% 截图证据替代自动验证。

### B5. 窗口专项统计

- 窗口盘点：33 个自定义顶层/对话框类 + 标准对话框调用点（QMessageBox 133 / QInputDialog 9 / QFileDialog 24 / QProgressDialog 9）+ 3 个 QWidget/Qt.Popup 辅助窗体全部登记分类。
- **A 类独立工作窗口整改：10/10 完成**（PhotoViewer/Compare/Cull/Dup/SpotDetail/DistributionMap/Help/MigrationMap/YearlyReport/TempId）。
- **窗口专项整改检查项 14 项（W11 已按 post-audit 更正拆分）：通过 13 项；遗留 1 项**：
  - W1 全量窗口盘点（33 自定义窗口类 + 标准对话框调用点）— 通过
  - W2 A/B/C 分类与逐窗决定/理由 — 通过
  - W3 统一窗口注册表/单例/注销/cleanup — 通过
  - W4 PhotoViewer 非模态化与生命周期 — 通过
  - W5 CompareDialog 非模态化 — 通过
  - W6 CullDialog 非模态化 — 通过
  - W7 DupDialog 非模态化（既有回归） — 通过
  - W8 SpotDetailDialog 非模态化 — 通过
  - W9 DistributionMapDialog 非模态化 — 通过
  - W10 YearlyReportDialog / HelpDialog / MigrationMapDialog / TempIdDialog 注册表纳管 — 通过
  - W11a 主窗正常关闭统一清理（verify_window_management + verify_b4_exit） — 通过
  - W11b 语言/主题切换整窗重建（原报告未调用 `_rebuild_window()`；post-audit P1-16 补齐统一后台任务关闭状态机并真实测试通过，见新报告） — 通过
  - W12 Windows 真实 GUI 自动化验收（verify_window_management + 回归） — 通过
  - W13 物理 Alt+Tab 键盘/任务栏点击与多显示器 DPI 人工桌面抽查 — **遗留 1 项**（非阻塞；已自动验证 Win32 顶层资格、SwitchToThisWindow 同路径前台切换与最小化/最大化/还原）

---

## 第三部分 · 整体质量结论（按任务书要求逐项给出）

1. **原 59 项整改验收通过数量：39 项**（`BT-DB-002/004`、`BT-AI-001`、`BT-CULL-001`、`BT-FS-001`、`BT-TAX-001`、`BT-SHARE-001`、`BT-TAG-001`、`BT-IMP-002/003`、`BT-FS-002/004/005`、`BT-RAW-001`、`BT-DB-007`、`BT-ASYNC-001`、`BT-REV-001`、`BT-SP-001/002`、`BT-LIFE-STAT-001`、`BT-VIEW-001`、`BT-CMP-001/002`、`BT-TL-001`、`BT-SELECT-001`、`BT-MAP-002/003`、`BT-PRIV-002`、`BT-TAG-002`、`BT-BURST-001`、`BT-MED-001/002`、`BT-META-001`、`BT-DB-005`、`BT-PACK-001/002`、`BT-PKG-VERIFY-001`、`BT-LIC-002`、`BT-CI-001`）。
2. **部分通过数量：17 项**（`BT-DB-001/003/008`、`BT-MAP-001`、`BT-IMP-001/004`、`BT-FS-003`、`BT-EXP-001/002`、`BT-QUEUE-001`、`BT-DB-006`、`BT-LIFE-EXIT-001`、`BT-CULL-002`、`BT-PRIV-001`、`BT-XMP-001`、`BT-PKG-001`、`BT-PKG-VERIFY-002`）。
3. **不通过数量：0 项**（独立复核未发现虚假实现、伪造测试或未修复的原始风险；A3.5 记录的 7 个缺口已在本轮修复并补测）。
4. **证据不足待验证数量：3 项**（`BT-LIC-001` 授权法律风险、`BT-CONFIG-001` 凭据明文/可逆保存残余风险、`BT-SEC-001` Token XOR 混淆残余风险——均按原拍板维持现状+披露，代码层无法证明“风险消除”）。
5. **窗口专项整改通过数量：13 / 14 项检查项通过（W11 拆分后）；A 类独立窗口 10/10 通过；`verify_window_management` 真实 Windows GUI 56 项断言全 PASS；`verify_post_audit_windows.py` 补测整窗重建/注册表/复用/年鉴线程全 PASS。**
6. **窗口专项遗留数量：1 项**（物理 Alt+Tab 键盘/任务栏点击+多显示器/DPI 人工桌面抽样；非阻塞，已用 OS 顶层资格+前台切换自动验证替代路径）。
7. **未完成的真实环境验证项目：** 见 A6/A5——F2 OS 崩溃/F3 断电；FAT32/exFAT/SMB/ReFS 真实卷；真实照片样本第三方 XMP 元数据兼容性测试（不做 Lightroom 集成/插件/往返）；Cloudflare 生产旧部署清理与 CDN/浏览器缓存；真实 5 万张用户图库副本上的新增备份耗时/空间复测（用户既有真实 5 万张功能实测保留）；真实人工 GUI 点击全链路（post-audit 已按当前源码重建公开便携包并完成干净部署/真实模型/美学/退出 E2E，见新报告第 8 节；冻结 GUI 的人工点击导入/设置/导出流程仍待验）；窗口人工桌面项（物理 Alt+Tab/任务栏点击/多显示器 DPI）。
8. **当前是否允许合并 `main`：否。** 原 59 项仍有 17 项部分通过（多数因真实环境未验）、3 项证据不足；真实库原件/外部生产/真机冻结包等门禁未完成；且需独立复核确认与用户签字。
9. **当前是否允许发布 RC：否。** post-audit 已按当前源码重建公开 RC（见 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 第 8 节：公开便携包/zip 构建成功，干净部署 E2E 与真实模型/美学/优雅退出验证通过），但仍存在 P0-01 真实 OS 文件 symlink 子场景未实测、产品决策待确认（P1-22/P2-03/P2-04/P2-02/P1-13 语义）、真实图库原件/真实 5 万张副本/F2/F3/非 NTFS/Cloudflare 生产等未验证项以及独立最终验收未完成；按任务书“P0 全部通过”门槛，**仍不允许合并 main/发布 RC**。
10. **尚需满足的具体门槛：**
    - 在独立真实图库副本上完成：启动迁移/损坏恢复（先备份、非破坏）、导入/导出/重命名/清理、Sidecar 回填/离线，并保存 raw 输出；确认恢复报告/人工项 UI。
    - 完成真实 5 万张图库副本的新增备份耗时/空间/恢复可靠性复测（保留用户既有真实 5 万张功能实测事实）。
    - 真机验证 F2/F3 断电/OS 崩溃策略边界（或正式接受 F1-only 保证并披露）；在具备对应卷的环境执行 FAT32/exFAT/SMB 测试（或明确不支持策略并披露）。
    - 使用真实照片样本完成第三方 XMP 元数据兼容性测试（保留第三方字段且鸟迹字段正确；产品范围不含 Lightroom 集成/插件/往返）；Cloudflare 生产旧部署清理/缓存验证需用户明确授权后执行并留存响应证据。
    - 用当前代码重建 Windows 公共便携包/zip，执行干净解压首启→导入→缩略图→真实模型识别/美学评分→备份/恢复→升级→关闭 E2E；重新跑 `assert_pkg_100 --public`。（post-audit 已按当前源码重建公开便携包/zip，完成干净部署/真实模型/美学/退出/备份恢复/zip 解压 E2E 与 `assert_pkg_100 --public` 253/0，见新报告第 8 节；升级 E2E 与人工 GUI 点击流程仍待验）
    - 归档 `ops_journal` 契约独立审查报告原文；补齐非阻塞遗留（极端并发 dirty、v8 F、v7 测试 4、完整 reconcile 成功矩阵、B 类模态对话框内部 worker 退出覆盖）；完成真实 Windows 人工桌面抽查（Alt+Tab/任务栏/多显示器）并签字。
    - 以本报告 59 项逐项验收结论与独立复核签认为准，任何未验证项不得改写为通过。

---

## 附录：本轮新增/更新证据与命令索引

- 独立复核分析：三份只读独立复核（59 项源码/证据、窗口全量盘点、i18n/CI 依赖）→ 结论已纳入本报告。
- 本轮新增 raw 目录：`docs/impl_41/final_acceptance/raw/`（真实旧库副本迁移/损坏恢复/fill_species、50k 合成库实际启动备份/P-8、冻结 exe 真实模型 worker、窗口专项、最终验收修复测试、全量回归最终结果 `full_regression_final/`）。
- 窗口专项命令：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_window_management.py` → `WINDOW_MANAGEMENT RESULT: PASS`，56 PASS / 0 FAIL（真实 Windows Qt 平台）。
- 新修复验证命令：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_final_acceptance_fixes.py` → 17 PASS / 0 FAIL。
- CI 工作流关键改动：独立 `security-checks` job（secrets 必跑）；`static-checks`/`functional-checks` 步骤 `if: ${{ !cancelled() }}` + 多脚本失败累计；functional 安装 `pillow pillow-heif pypinyin blake3`；`verify_b6_priv_001` 等无需 Qt。
- 本地静态检查：`compileall` 0；`check_undef_names.py` `UNDEF_CANDIDATES=0 FILES=117`；`check_dead_code.py` `DEAD_BLOCKS=0 FILES=338`；`check_i18n_static.py` `I18N_STATIC CLEAN`；`check_secrets.py --tracked-only` `SECRET_HITS=0 FILES=965`。
