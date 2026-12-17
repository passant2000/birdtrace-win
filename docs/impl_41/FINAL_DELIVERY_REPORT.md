# 41 轮源码审查整体整改 — 最终交付报告（lead 整合版）

- 日期：2026-12-16
- 依据：已批准方案 `docs/执行规格-41轮整体整改-总问题台账与整改方案-2026-12-16.md`（`d902f90`，578 行）与 V12 `docs/执行规格-41轮审查整改-2026-12-15.md`
- 集成分支：`impl-41`（未合并 `main`，未推送远端，未发布任何版本/生产资源）
- 主工作树 `D:/tmp2/birdtrace-win`（`b1-db-safety`）**未改动**：第五轮三个未提交文件 + 两份规格文档保持原状；三文件 sha256 与保护快照 `D:/tmp2/_b1_round5_protected_20261216/sha256_before.txt`逐字节一致（见 §E）。


> **2026-12-17 Post-audit 更正声明**：本报告是 2026-12-16 的历史交付记录，部分状态已过时；最新验收结论、逐项证据与门槛以 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 和 `docs/POST_AUDIT_PRODUCT_DECISIONS.md` 为准。更正要点：
> 1. Git/CI：`impl-41` 已推送到 `origin/impl-41`；基准提交 `1e2cc26` 的 GitHub Actions run #38 已真实全绿（static/security/functional 三 job success），后续 `post-audit-remediation` 分支的 CI 运行见新报告；"CI 未触发/失败"仅适用于历史早期 run #32/#33。
> 2. 脚本数量：历史报告 149 个 `tools/verify_*.py` 的统计保留为历史证据；当前仓库已有更多 verify 脚本，最新数量、执行/跳过/失败分类及原始输出见新报告与 `docs/post_audit_evidence/`；不得将 CI 绿色扩大解释为所有脚本都在 CI 中运行。
> 3. XMP：产品范围**不包含 Lightroom 插件、集成、API、双向同步或所谓“Lightroom 往返流程”**；历史报告中出现的 Lightroom 仅指 JPEG 中第三方 XMP 命名空间/字段示例。XMP 测试统一表述为 **“第三方 XMP 元数据兼容性测试”**。
> 4. 当前仍不允许合并 `main`、不允许发布 RC：post-audit 已按当前源码重建公开便携包/zip 并完成干净部署/真实模型/美学/退出/备份恢复/zip 解压 E2E，但仍有 P0-01/P1-13 真实 OS 文件 symlink 子场景待具备权限环境补测、产品决策待用户确认、真实图库原件/真实 5 万张副本/F2/F3/非 NTFS/Cloudflare 生产/真实照片样本第三方 XMP 等门槛与实际独立验收未完成（见 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md`）。

## A. 总体结论与完成计数

- **总问题台账 59 项**：全部完成代码整改，并有对应本批专项测试 + 受影响模块/直接依赖回归 + 关键跨批次联合验证（逐项见 §B）。
- **已解决计数仍记为 0**：按方案严格验收口径，真实图库副本、真实 Cloudflare 生产资源、GitHub Actions 实跑、第三方 XMP 元数据兼容性（不含 Lightroom 集成/插件/往返）、OS 崩溃/断电、非 NTFS、真实 5 万张规模、真实冻结 exe 内模型推理等未全部验证前，**不将任何一项标成“最终已解决/验收关闭”**；§B 状态列统一为“已实现·本地测试通过·待最终验收”。
- **交付形态**：B1–B6 六批全部落地并合并到 `impl-41`；批次报告、原始输出、截图与全量回归记录已入库（`docs/impl_41/`）。
- **测试**：全套 `tools/verify_*.py` 共 149 个（含 B1–B6 新增脚本）实际执行：2 个截图生成器按用途跳过、147 个自动化脚本全部实际执行；全量基线首轮 123 PASS / 20 FAIL / 4 TIMEOUT；经补齐只读夹具、修复测试等待竞态、延长超时重跑后，**139/147 通过**，其余 **8 项**均为既有基线/环境/人工诊断限制（见 §C/§D，逐条列出真实原因，不冒充通过）。
- **发布候选（RC）**：已成功构建公开便携包（`packaging/make_release.py --public` exit 0，1.2GB，含真实模型与 IUCN 数据、不含凭据模块）；`assert_pkg_100.py --public` 253 PASS / 0 FAIL；真实 dist 首次启动/建库/quick_check/关闭/重开 E2E ALL PASS；干净解压 zip E2E 见 §F。**真实冻结 exe 内的识别/美学模型推理、Cloudflare 真机、真实图库副本仍未验**（见 §C/§F）。

## B. 59 项逐项对照表

> 原始证据定位见批准方案附录 A 与各批报告：B1 `docs/impl_41/B1/report.md`、B2 `report.md`、B3 `nonjournal_report.md`/`journal_report.md`、B4 `report.md`、B5 `report.md`、B6 `report.md`。原始输出在各批 `raw/`、`raw_lead/` 与 `docs/impl_41/B6/raw/full_regression/`、`docs/impl_41/B6/raw_rc/`。

| 编号 | 问题摘要 | 批次 | 实现改动（关键文件/函数） | 专项/联合验证实际结果 | 最终状态与未验证项 |
|---|---|---|---|---|---|
| BT-DB-001 | 启动迁移/去重发生在自动备份之前，异常时无迁移前恢复点 | B1 | `db_safety.py`/`db_recovery.py`/`db_reconcile.py`+`main.py`：启动 T0–T14、C-B 14 状态恢复、NTFS 自动恢复、对账/dirty/备份全序 | verify_db_startup_gate、verify_db_recovery_crash/partial_archive/marker_fail/fk_history/marker_durability/tmp_ownership/baseline_rebuild、verify_db_reconcile_*、verify_b4_exit 联合 | 已实现·本地测试通过·待最终验收（未标记已解决）。真实旧库/真实图库副本、F2/F3 断电崩溃、非 NTFS 未验。 |
| BT-DB-002 | 备份文件名只有分钟精度，同分钟多次备份覆盖 | B1 | `app/db.py` `maybe_backup`：备份名精确到秒、独占无覆盖落定 | verify_db_b1_misc、verify_db_startup_backup | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-DB-003 | 手动备份失败无明确提示，用户误以为成功 | B1 | `settings_page.py`：手动备份失败弹 `QMessageBox.warning` | verify_db_b1_misc（失败提示）；真窗口截图未单独产出 | 已实现·本地测试通过·待最终验收（未标记已解决）。失败提示 UI 真窗口截图未单独产出。 |
| BT-DB-004 | Thread-local 连接未逐连接启用 `foreign_keys=ON` | B1 | `app/db.py` 每连接 `PRAGMA foreign_keys=ON`；启动 `foreign_key_check` 只报告并与恢复基线比对 | verify_db_startup_gate、verify_b2_fs_001、verify_b2_tax_001 联合；全量回归 DB 类脚本 | 已实现·本地测试通过·待最终验收（未标记已解决）。发布门禁联合验证已做；真实图库启用仍需最终复核（§5.8-1）。 |
| BT-DB-008 | tags/collections 关联表迁移检查不完整，部分旧库迁移状态永久遗留 | B1 | `app/db.py` `_migrate_assoc_tables`：按表/列/约束增量修复、备份+legacy 重建、幂等 | verify_db_migration_db008、verify_db_migration_db008_schema、verify_db_migration_backup_ownership | 已实现·本地测试通过·待最终验收（未标记已解决）。真实旧库结构 DB-008 迁移未在真实副本演练（仅合成夹具）。 |
| BT-AI-001 | 增量重识别可能删除用户画框/manual 记录 | B2 | `db.py` `_has_human_edit` 补 `manual/rebox`；`reset_recognition` 保留人工/rebox，普通 AI 记录可重置 | verify_b2_ai_001；verify_rebox（fixture 补齐后通过） | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-CULL-001 | 自动预选混淆识别失败、无鸟、尚未识别 | B2 | `auto_cull.py` 按 `rec_fail` 四态（3=reject/nobird，1/2=pending/fail，0=pending/unrecognized）；UI 传整数 | verify_b2_cull_001、verify_auto_cull | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-FS-001 | 隔离恢复后的历史记录阻塞「从鸟迹移除」（外键） | B2 | `db.py` `quarantine.photo_id` 可空小迁移（备份/行数核对/回滚）+ `remove_photo` 置 NULL + `quarantine_restore` 安全拒绝 | verify_b2_fs_001 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-TAX-001 | 鸟种名录刷新用 `INSERT OR REPLACE` 触发外键失败，已有图库启动失败 | B2 | `db.py` `fill_species` 改 `ON CONFLICT(code) DO UPDATE`，不删被 records 引用的 species | verify_b2_tax_001 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-SHARE-001 | 分享卡署名优先级与统一版权数据源规则相反 | B2 | `share_dialog.py` `default_photographer`：照片级 > 库级 > EXIF Artist；显式清空不回退 | verify_b2_share_001、verify_share_dialog、verify_share_exif | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-MAP-001 | 地图 Marker 用 `innerHTML` 插入鸟点名称，存在持久化脚本注入 | B2 | `amap_view.py` 两引擎 `pinDiv` 改 DOM `createElement/textContent`，不再拼 innerHTML | verify_b2_map_001（Node DOM stub 行为） | 已实现·本地测试通过·待最终验收（未标记已解决）。真实 QtWebEngine/高德联网渲染与真实 XSS 页面未验（Node DOM stub 行为测试）。 |
| BT-TAG-001 | 删除标签未标记关联照片 Sidecar，旧标签可在他机回填重现 | B2 | `db.py` `tag_delete` 删除后同事务 `_mark_dirty_tx(paths=关联照片)` 标脏并落 sidecar | verify_b2_tag_001、verify_sidecar | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-IMP-001 | 移动/复制文件后入库失败留孤儿文件，无恢复路径 | B3 | `ops_journal.py`+`importer.py`：copy/move 接入原子日志、独占 tmp+身份+fsync+hash+无覆盖 rename、受限 INSERT、崩溃/取消恢复 | verify_b3_journal_importer、verify_ops_journal_writer/recovery、verify_db_reconcile_*、verify_b4_exit 联合 | 已实现·本地测试通过·待最终验收（未标记已解决）。真实图库副本端到端与断电场景未验；应用层崩溃/强制退出恢复已验证。 |
| BT-IMP-002 | 照片已入库但后续步骤失败仍报告整体失败，统计/批次计数失真 | B3 | `importer.py`：`added` 按 DB 插入计，后处理失败记 `warnings`，已入库不再误报整体失败 | verify_b3_journal_importer I9、verify_import_confirm、verify_import_enh（功能通过；全局 i18n 静态基线退出1） | 已实现·本地测试通过·待最终验收（未标记已解决）。真实大规模导入性能/失败恢复未验。 |
| BT-IMP-003 | RAW/JPG 配对函数扫描全库，与“只处理本批”注释不一致，可能改历史记录 | B3 | `importer.py` `_merge_pairs(lib,batch_id)` 仅处理本批/同目录配对，保留新 JPG↔RAW 且幂等 | verify_b3_imp_003 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-IMP-004 | 导入失败只计数，用户无法定位哪张/哪阶段/何原因 | B3 | `importer.py` 返回 `failures/warnings[{path,stage,error,reason}]` + `pure_raw_skipped`；`import_page.py`/`import_summary.py` 展示明细 | verify_b3_journal_importer I10、verify_import_confirm、verify_import_enh（功能通过） | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-FS-002 | 单张重链接未同步标记 Sidecar/失效文件状态缓存 | B3 | `db.py` `relink_one/relink_photos`：重链后同事务标脏+`invalidate_file_status()` 刷新 sidecar | verify_b3_fs_002_004、verify_relink | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-FS-003 | 按同名兼容重链接后未更新 DB `file_hash`，身份与内容不一致 | B3 | `db.py` `relink_photos(confirm_mismatch)`：同 hash 重链；不同 hash 显式确认才更新 path+hash，拒绝保留旧记录；恢复期不 UPDATE hash（needs_user）；UI 确认框 | verify_b3_fs_003、verify_offline、B1 recovery 系列 | 已实现·本地测试通过·待最终验收（未标记已解决）。真实损坏照片手工 UI 确认未截图；回调与恢复期规则测试通过。 |
| BT-FS-004 | 重链接扩展名白名单未覆盖 MPO/RAW/视频等受支持类型 | B3 | `db.py` `relink_photos` 按角色白名单匹配成品/视频/附属 RAW，孤立纯 RAW 跳过 | verify_b3_fs_002_004 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-FS-005 | 增量扫描未覆盖 RAW 与视频，扫描结果与实际导入范围不一致 | B3 | `scan.py` `scan_increment` 覆盖视频与同名配对 RAW，排除孤立纯 RAW（拍板 6.3） | verify_b3_fs_005、verify_culling | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-RAW-001 | 原地重命名 RAW/JPG 配对文件后未同步 DB `raw_path` | B3 | 成对 RAW `photo_id=null`+`main_photo_id`；重命名/恢复同步 `raw_path` 与 hash（ops_journal/importer/exporter/db_reconcile） | verify_b3_journal_raw_001、verify_b3_journal_exporter/importer | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-EXP-001 | 原地批量重命名两阶段失败时 tmp 文件不恢复，可能遗留临时文件/冲突 | B3 | `exporter.py` rename 两阶段原子日志、独占临时名/无覆盖落定/回滚与恢复；`apply_rename_to_db` 条件更新+raw_path 同步 | verify_b3_journal_exporter、verify_export | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-EXP-002 | 复制导出直接写最终目标，中断/磁盘不足留不完整目标文件 | B3 | `exporter.py` copy_export 先写 part（身份/fsync/hash 校验）再落定 final，日志可恢复 | verify_b3_journal_exporter | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-QUEUE-001 | 视频时长成功但首帧缩略图失败后无重新入队入口 | B3 | `controller.py` `queue_video_thumb_retry/_video_tick` + `settings_page.py`「重试缺失视频缩略图」，不无限自动重试 | verify_b3_queue_001、verify_video | 已实现·本地测试通过·待最终验收（未标记已解决）。真实坏视频解码失败样本/设置页按钮真窗口截图未验。 |
| BT-DB-007 | Sidecar dirty 仅存内存，异常退出丢待写目录 | B3 | `db.py` `settings.sidecar_dirty_json` 持久 dirty+`_mark_dirty_tx` 业务同事务；26 个 db 调用点+exporter/importer/timeline actions 迁移；flush 成功才清 | verify_b3_db_007、verify_sidecar、verify_b4_exit 联合 | 已实现·本地测试通过·待最终验收（未标记已解决）。多线程极端并发压力未测；单连接事务/回滚语义通过。 |
| BT-DB-006 | 应用退出未停止/等待识别线程 | B4 | `controller.py` 统一退出状态机+`worker.py` RecognizeWorker stop/kill 策略；`main_window.py` closeEvent 超时/重试/强制退出标记 | verify_b4_exit（真实 MainWindow closeEvent+强制退出恢复联合） | 已实现·本地测试通过·待最终验收（未标记已解决）。全量模态对话框线程注册表未覆盖。 |
| BT-ASYNC-001 | 高德 POI 搜索无请求代际保护，旧响应可覆盖新结果 | B4 | `map_page.py` `PoiSearcher` 请求代际令牌，旧成功/错误/超时响应丢弃；页面关闭/重搜索失效 | verify_b4_async_001 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-CULL-002 | 美学评分未先应用 EXIF Orientation，旋转图评分失真 | B5 | `aesthetic.py` `score_file` 评分前 `ImageOps.exif_transpose` 再 RGB/resize | verify_b5_media_exif、verify_rating_writeback、verify_file_rating | 已实现·本地测试通过·待最终验收（未标记已解决）。真实旋转 RAW/大批量评分性能未验。 |
| BT-REV-001 | 未识别照片批量人工标注非原子，中途失败留部分写入 | B5 | `db.py` `add_manual_records/remove_manual_records` 单事务+回滚+同事务 dirty；`species_page.py` 批量标注/撤销统一进 `MarkUndo`（lead `e3effc2`） | verify_b5_db_stats、verify_b5_ui_core、verify_marks_value、verify_notify_undo、verify_b3_db_007 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-SP-001 | 鸟种页数据签名遗漏人工确认后的生效鸟种，改判后列表不刷新 | B5 | `species_page.py` `_data_sig` 纳入生效种/confirmed_code 变化摘要 | verify_b5_ui_core、verify_b5_cross | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-SP-002 | 生涯编号在多个鸟种首见时间相同时缺稳定次级排序 | B5 | `db.py` `lifers`/`species_overview` 加 `taken_at/photo_id/record_id/code` 确定性 tie-breaker | verify_b5_db_stats、verify_b5_cross | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-VIEW-001 | 人工确认鸟种不在 AI top5 时查看器下拉框可能显示错误当前鸟种 | B5 | `viewer.py` 候选下拉始终包含当前 `eff_code`（不在 top5 时追加选中），打开不改库 | verify_b5_ui_core、verify_rating_writeback、verify_viewer | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-CMP-001 | 对比模式打星/改选片后不重新计算推荐排序 | B5 | `compare_dialog.py` 打星/选片后重算推荐排序并保持两格当前照片/游标 | verify_b5_ui_core、verify_marks_value、verify_culling | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-CMP-002 | 对比模式未处理离线/丢失/无法解码照片，可能白屏 | B5 | `compare_dialog.py`/`viewer.py` 离线/丢失/无法解码占位说明，清空旧图、可继续操作 | verify_b5_ui_core、verify_b5_cross、verify_offline | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-TL-001 | 时间线数据签名遗漏标签/作品集关系，变化后刷新被跳过 | B5 | `timeline/__init__.py` `_data_sig` 纳入标签/作品集关系与确认种摘要 | verify_b5_ui_core、verify_b5_cross、verify_timeline_* 回归 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-SELECT-001 | 时间线多选集合残留被其他页面移除照片的失效 ID | B5 | `timeline/__init__.py`/`select_bar.py` 刷新与批量前清理失效 ID；跨筛选隐藏保留并提示「隐藏项 N 张」 | verify_b5_ui_core、verify_timeline_select、verify_batch_ops | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-MAP-002 | 编辑鸟点时无法清空已有经纬度（None 同时表示未修改与清空） | B4 | `db.py` `update_spot(clear_lat/clear_lon/clear_coords)` 显式 SQL NULL；`map_page.py` 清空坐标入口/标记同步 | verify_b4_map_002、verify_spot_segments、verify_sidecar | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-MAP-003 | EXIF GPS 解析未校验经纬度及度分秒范围 | B5 | `exif.py` GPS DMS/Ref/范围校验（纬度±90、经度±180、分秒[0,60)），非法回 (None,None) | verify_b5_media_exif、verify_rating_writeback | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-PRIV-002 | 分享卡默认地点含精确鸟点名称，可能暴露敏感鸟点 | B5 | `share_dialog.py` 默认地点城市/地区级 + 「显示精确鸟点」开关（默认关）；`db.photo_detail` 带 `spot_city` | verify_b5_ui_core、verify_share_dialog、verify_share_exif、verify_b2_share_001 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-TAG-002 | 标签/作品集对话框点击取消前已落库，留下空项目 | B5 | `tag_pick_dialog.py` 标签/作品集暂存到保存时统一落库；db `photo_tags_set`/`collection_set_photos` 异常回滚 | verify_b5_ui_core、verify_culling、verify_collections | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-BURST-001 | 手动合并相邻帧无时间过滤，可跨日期合并同鸟种照片 | B5 | `burst_actions.py` 手动合并相邻帧按 EXIF 时间链（≤2s）、同种/未锁定/同日期过滤并提示 | verify_b5_ui_core、verify_burst、verify_burst_ops | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-MED-001 | 原图存在但无法解码时查看器无明确提示，视口空白 | B5 | `viewer.py` 解码结果判定、清旧图并显示含路径/原因类别的明确占位；`media_problem_text` | verify_b5_ui_core、verify_b5_cross、verify_offline | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-MED-002 | 缩略图缓存损坏不保证自愈，长期空图 | B5 | `media.py` 缩略图可解码校验/损坏缓存自愈/原子替换/`ensure_thumbnail_status`，不删原图 | verify_b5_media_exif、verify_b5_cross、verify_video、verify_grid_virtual | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-META-001 | XMP 明确无星/拒绝旗标仍回退旧 EXIF 星级 | B5 | `exif.py` `_rating_from_sources` 区分 XMP Rating 缺失与显式 0/拒绝旗标，显式值不回落 EXIF/Percent | verify_file_rating、verify_b5_media_exif、verify_rating_writeback | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-PRIV-001 | 静态站重建不清理旧图片，已撤下照片可能继续公开 | B6 | `static_site.py`/`site_sync.py`：独立临时目录完整构建→唯一引用集校验→原子替换/失败恢复；同步清单仅引用集；旧部署保护清理+state_dir+清理摘要（lead 接线） | verify_b6_priv_001、verify_static_site、verify_site_sync（临时桩凭据通过；真机 Cloudflare 未验） | 已实现·本地测试通过·待最终验收（未标记已解决）。真实 Cloudflare Pages 旧生产/预览 URL、删除 API 权限与 CDN/浏览器缓存未真机验证。 |
| BT-XMP-001 | 写回 XMP 整体替换，丢失第三方元数据 | B6 | `xmp_write.py` DOM 命名空间合并只改管理字段、保留第三方字段；完整文件验证+备份+原子替换/失败保全；`maybe_write_for_photo_detail`（lead 接线批量原因） | verify_b6_xmp_001（59 断言）、verify_xmp、verify_rating_writeback | 已实现·本地测试通过·待最终验收（未标记已解决）。真实照片样本的第三方 XMP 元数据兼容性测试与海量真实照片写回性能未验（产品范围不含 Lightroom 集成/插件/往返）。 |
| BT-DB-005 | 缺完整性检查与用户恢复流程 | B6 | `settings_page.py`/`main.py`：只读完整 integrity_check 分级、需人工项统一读取、recovery_reports 明细、诊断 JSON 导出、非 NTFS 指引、启动 notices；B1 底座 | verify_b6_db_005（含 B1 G/H/K/M/N 复核）、verify_db_startup_gate、verify_db_recovery_* | 已实现·本地测试通过·待最终验收（未标记已解决）。真实旧图库副本损坏/恢复演练未做（不碰真实图库约束）。 |
| BT-PACK-001 | 多次增量数据包后「恢复内置数据」只能恢复最近一次涉及文件，无法回完整出厂状态 | B6 | `data_pack.py` 出厂快照校验（manifest/逐文件 sha/大小）+ `restore_builtin` 按出厂快照恢复全部不一致管理文件 | verify_b6_pack_001_002、verify_data_pack | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-PACK-002 | 恢复内置数据不是事务操作，中途失败留半恢复状态 | B6 | `data_pack.py` 恢复前备份现状、逐文件 tmp+fsync+sha+replace，失败全量回滚，幂等，来源缺失不改文件 | verify_b6_pack_001_002（失败回滚/幂等/来源缺失） | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-PKG-001 | 缺模型资产时 GUI 便携版可能无可见提示直接退出 | B6 | `main.py` `missing_model_assets/missing_optional_models`+Qt QMessageBox/原生 MessageBoxW 双语文案；缺主/检测模型 exit 2，可选缺失降级提示 | verify_b6_pkg_001 | 已实现·本地测试通过·待最终验收（未标记已解决）。 |
| BT-PKG-VERIFY-001 | 包内断言未覆盖全部运行时资源，不能单独证明便携包完整 | B6 | `runtime_resources.json`+`runtime_manifest.py`+`assert_pkg_100.py`：6 模型/数据/地图/brand/模板/文档/许可清单校验，区分真实/占位 | verify_b6_pkg_001、verify_b6_placeholder_smoke、verify_b6_zip_e2e（合成占位） | 已实现·本地测试通过·待最终验收（未标记已解决）。真实冻结 dist 资源断言见 RC 结果。 |
| BT-PKG-VERIFY-002 | 缺明确冻结尾解压端到端启动验证 | B6 | `verify_b6_zip_e2e.py` 干净解压+资源清单+冻结 exe 首启/建库/quick_check/关闭/重开；`verify_b6_placeholder_smoke.py` 占位合成包后端全链路 | verify_b6_placeholder_smoke、verify_b6_zip_e2e（合成占位；真实冻结包见 RC 结果） | 已实现·本地测试通过·待最终验收（未标记已解决）。真实冻结 exe 启动/真实模型 E2E 见 RC 结果；占位冒烟不等同真实模型验收。 |
| BT-CI-001 | 大量功能验证脚本未纳入 GitHub CI，提交成功不代表核心回归通过 | B6 | `.github/workflows/ci.yml` functional-checks（B6 精选+B1 无模型复核+lead 补入 13 个 B2/B3/B5 无 Qt 脚本）；`verify_b6_ci.py` 结构/引用检查 | verify_b6_ci；干净跟踪文件副本 29 个 CI 功能脚本实跑全 0（GitHub Actions 未实际触发） | 已实现·本地测试通过·待最终验收（未标记已解决）。GitHub Actions 实跑未触发（未推送/未合并）；PyYAML 解析器校验缺环境；仓库基线 i18n/secrets 失败未修。 |
| BT-LIC-001 | 默认地图免 Key 瓦片与随包省界数据授权风险 | B6 | `license_exceptions.json` 记录 2 条已拍板内部风险例外（非许可授予）+ NOTICE/PRIVACY/设置页如实披露 | verify_b6_lic_001_002、verify_b6_config_sec、verify_public_docs | 已实现·本地测试通过·待最终验收（未标记已解决）。例外清单仅为内部已接受风险记录，不是许可授予；授权风险未消除。 |
| BT-LIC-002 | 许可证缺失采用失败继续构建，可能发布缺许可文本的包 | B6 | `make_release.py`/`runtime_manifest.py` 最终 dist 实际组件许可核对与公开构建严格阻断；`verify_release_licenses.py` 扩展用例 | verify_b6_lic_001_002、verify_release_licenses | 已实现·本地测试通过·待最终验收（未标记已解决）。真实 public 构建许可严格模式结果见 RC；法律意见未提供。 |
| BT-CONFIG-001 | 第三方凭据与普通设置同库明文保存 | B6 | 按拍板 5.13 维持现状：设置页地图/云同步卡说明本机图库保存/可逆混淆非加密/公开版不内置；NOTICE/PRIVACY 披露 | verify_b6_config_sec、verify_public_docs | 已实现·本地测试通过·待最终验收（未标记已解决）。按拍板维持现状，未消除风险；残余风险已披露。 |
| BT-SEC-001 | Cloudflare Token 固定 XOR 混淆，不能提供实际保密 | B6 | 按拍板 5.13 不轮换不重构：NOTICE/PRIVACY 与设置页披露 CF Token XOR+Base64 非加密及残余风险 | verify_b6_config_sec、verify_public_docs | 已实现·本地测试通过·待最终验收（未标记已解决）。按拍板不轮换/不重构，残余风险已披露。 |
| BT-LIFE-EXIT-001 | 第23轮《一、本轮发现的问题》BT-LIFE-001：关闭软件时没有停止或等待正在执行的照片导入线程（原记录 L7565；原文编号 BT-LIFE-001） | B4 | 统一停止顺序 scan→import→recognize→other，禁止退出中入队；超时对话框与 `.forced_exit.marker`（B1 原子写）；scan/Burst/temp_id 停止协作（lead `e3effc2`） | verify_b4_exit、verify_shell_state、verify_import_confirm、verify_culling | 已实现·本地测试通过·待最终验收（未标记已解决）。Aesthetic/Burst/Sharpness 线程 SQLite 连接显式 close 未统一实现；真实 OS 崩溃/断电不宣称。 |
| BT-LIFE-STAT-001 | 第17轮《一、本轮发现的问题》BT-LIFE-001：生涯之最中的「拍摄最多物种」统计的是识别记录条数，而不是照片数量（原记录 L5508；原文编号 BT-LIFE-001） | B5 | `life_page.py` 拍摄最多改 `COUNT(DISTINCT v.photo_id)`，保留拒绝片不扣除口径 | verify_b5_ui_core、verify_b5_cross | 已实现·本地测试通过·待最终验收（未标记已解决）。 |

## C. 未解决 / 未验证 / 遗留事项（不当作通过）

### C1. 未修复的既有基线/环境失败（8 项，均有原始输出）

1. `verify_culling_fix.py`、`verify_import_enh.py`、`verify_prefs_memory.py`、`verify_timeline_ctxmenu.py`、`verify_timeline_reorg.py`：**业务断言全部通过**，脚本末尾调用全局 `tools/check_i18n_static.py` 因仓库既有 98 处裸中文字符串（全在 B1 既有 `db_recovery.py`/`db_reconcile.py`/`db_safety.py`/`main.py` 文案，非本轮新增/改动）返回 1，导致脚本 exit 1。未修改这些 B1 受保护/既有文案，也未改测试断言；属既有 i18n 基线。`check_secrets.py --tracked-only` 同样有 3 处既有命中，未处理。
2. `verify_timeline_cols.py`：仅“窗宽 900”列区域 6px 横滚溢出（既有基线，其余 1100/1300/1500/1700/1920/2400 全过）；未在 41 轮台账内，未改 UI 布局。
3. `verify_tree_nav.py`：实为人工诊断脚本（`sys.exit(app.exec())`，注释“用完可删”，依赖 `data/_lag_lib` 真实库副本，空库/无夹具时回调异常后不退出而超时）；非可自动化的验收脚本，记录为**未执行/不适用**，不计通过。
4. `verify_usb_scenario.py`：需要 U 盘 `G:/成片` 现场环境（当前不存在，退出码 2）；记录为环境限制未执行，不计通过。
5. `verify_site_sync.py` / `verify_spot_poi.py`：干净跟踪文件树无 gitignored 本机凭据文件，分别有 2 条/首条“内置凭据”断言失败；运行期临时创建 gitignored **测试桩凭据**（非真实 Key，运行后删除）重跑均 exit 0（原始输出 `rerun_verify_site_sync_stub_creds.txt`、`rerun_verify_spot_poi_stub_creds.txt`）。原干净树失败如实保留；`assert_pkg_100 --public` 的本机 Key 明文泄露检查因无本机 Key 数据而 SKIP。

### C2. 功能/真机残余未验证（按领域）

- **真实图库副本/旧库迁移**：用户真实图库未触碰；旧库 `DB-008`/`FS-001` 迁移仅在合成夹具验证。真实旧图库副本启动/迁移/损坏恢复演练、真实 5 万张备份耗时/空间未做。
- **文件系统/崩溃**：`F2 OS 崩溃`、`F3 断电`、FAT32/exFAT/SMB/ReFS、Windows 真断电/句柄竞争未验；F1 进程崩溃注入已测（`marker_durability` 316.5s PASS；`marker_fail` 用系统 Python 重跑 44/44 PASS、301.8s，见 D2 解释器差异说明）。
- **Cloudflare 真机**：真实旧生产/预览 URL、旧部署删除 API 权限、CDN/浏览器缓存残余、自定义域名均未在真实 Cloudflare 资源验证；`BT-PRIV-001` 仅本地合成/桩验证。
- **第三方 XMP 元数据兼容性测试（真实照片样本另列待验证）**：合成 JPEG/第三方 XMP 矩阵 59 断言通过，未做真实照片样本的第三方 XMP 元数据兼容性测试与海量真实照片性能（不含 Lightroom 集成/插件/往返）。
- **B4 退出遗留**：Aesthetic/Burst/Sharpness 线程本地 SQLite 连接显式 `close()` 未统一实现；导出/批量分享/年鉴/数据包/更新检查等模态对话框线程未纳入全量退出注册表（由模态对话框自身管理/主窗口关闭超时兜底）；`verify_b4_exit` 已覆盖真实 MainWindow 关闭、扫描/导入/识别线程、强制退出标记与 B1/B3 联合恢复。
- **UI 截图**：B5 132 张（after 72 张全看 + 12 组 before/after 对比）与 B6 12 张已真图复核（`docs/impl_41/visual_review.md`），无可见裁字/错位；B4 未单独出截图（真平台自动化运行与真实模态按钮点击已执行）；`BT-DB-003`/`BT-QUEUE-001`/`BT-FS-003` 等个别对话框/按钮未单独出图；均为合成夹具，非真实用户大库视觉验收。
- **真实冻结 exe**：`make_release --public` 成功、`assert_pkg_100 --public` 253/0、dist 启动/建库/quick_check/重开通过；**真实冻结 exe 内导入→真实模型识别/美学评分全链路未自动化验证**（真实模型仅在源码环境由 `verify_concurrent_recog`/`verify_aesthetic`/`verify_auto_cull`/`verify_rerecog_region` 等脚本跑过，占位冒烟不等同真实模型验收）。
- **CI**：未推送/未触发 GitHub Actions；本机无 PyYAML，`ci.yml` 仅做结构与引用检查；29 个功能脚本在仅含跟踪文件的干净副本中全部 exit 0（`verify_b6_ci` 结构检查 0）。`check_i18n_static`/`check_secrets` 既有失败在 CI 中仍会出现（基线问题）。
- **非功能**：多线程极端并发 dirty 压测、真实旋转 RAW 批量评分性能、真实坏视频首帧失败样本未验。
- **授权风险**：`BT-LIC-001` 例外清单只是内部已接受风险记录、不是许可授予；高德免 Key 瓦片与省界数据授权风险未消除；`BT-CONFIG-001`/`BT-SEC-001` 按拍板维持现状，XOR+Base64 非加密，已披露。
- **B1 旧声明**：`P-7` 已在 B3/lead 实跑 PASS（`docs/impl_41/B3/raw_lead/p7_lastrowid.txt`）；`P-1~P-6/P-8` 沿用既有 `docs/prechecks/` 记录，本轮未重跑（B1 报告已注明）；v8 测试 F 真实双实例并发、v7 测试 4 完整场景、reconcile 全部成功矩阵未补齐。

## D. 完整测试报告（实际命令、退出码、原始输出）

### D1. 执行环境

- 解释器：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6，Qt Windows 真实平台；回归进程未全局设 `QT_QPA_PLATFORM=offscreen`；个别旧脚本 `verify_perf` 自身内部设 offscreen，已如实记录）。
- 工作目录：`D:/tmp2/_impl_41`；每个脚本独立临时目录 `D:/tmp2/_final_regression_runs/<name>`（隔离，不触碰真实图库）。
- 因集成 worktree 未带被忽略夹具，按需从主工作树**只读复制**了测试夹具（`data/test_images` 已有；补齐 `data/raw_probe_extract.jpg`、`frozen_060_src/普通翠鸟中文.jpg`、`model_experiments/BirdTraceRecognitionModel_fixA.onnx`、`avilist/`、`iucn_official/`、`migration_probe/barswa_surface_tiles.sqlite`、`mig_barswa_manifest.json`、`test_raw/`、`sample_photos/`、`demo_lib/`、`_ebird_cache/`）；并在 worktree 建立被忽略的 `.venv` junction 供硬编码 `.venv/Scripts/python.exe` 的旧脚本使用。主工作树未写入。凭据测试仅在运行期临时创建 gitignored 桩文件并立即删除，未复制真实 Key。
- 原始输出：149 个脚本的逐份输出、`summary.json`、`summary.md` 在 `docs/impl_41/B6/raw/full_regression/`；所有重跑输出为 `rerun_*.txt`；RC 输出在 `docs/impl_41/B6/raw_rc/`；集成期专项复跑在 B1–B6 `raw_lead/`。

### D2. 全量回归统计（149 个 verify 脚本）

- 首轮全量执行（2026-12-16 21:35–22:33）：**149 脚本；PASS 123；FAIL 20；TIMEOUT 4；SKIP_GENERATOR 2（`verify_b5_ui_shots.py`、`verify_b6_ui_shots.py` 为截图生成器，截图已由批次生成并人工复核）**。
- 重跑结果（逐项原始输出见 `rerun_*.txt`）：
  - 通过（测试夹具/环境/测试竞态修复后，13 项）：`verify_concurrent_recog`（修复测试等待循环+线程收尾，保留全部断言后通过）、`verify_det_recall`、`verify_dml_fix`、`verify_iucn_status`、`verify_migration`、`verify_rebox`、`verify_temp_id`、`verify_viewer`、`verify_temp_id_page`、`verify_import_confirm`（首次因 PreviewThread 收尾竞态崩溃，重跑 exit 0；未改业务断言）、`verify_sp_regions`（`--sp-src D:/tmp2/study/SuperPicky`）、`verify_site_sync`（临时桩凭据）、`verify_spot_poi`（临时桩凭据）。
  - 超时重跑：`verify_db_recovery_marker_durability` PASS（316.5s）；`verify_db_recovery_marker_fail` 使用与 B1 原始证据一致的系统 Python `C:/Python314/python.exe` 重跑 PASS（44/44，301.8s；P-3 296.4s 0 failing，输出 `rerun_verify_db_recovery_marker_fail_syspy.txt`）。说明：用 venv Python 时 P-3 的 `term` 模式出现 6–7 个失败格，经诊断是 venv Python 子进程在 TerminateProcess 后短暂占用 `M.tmp`，下一轮 `open(tmp,"xb")` 报 `FileExistsError`；系统 Python 下 P-3 单测与全量均通过，属解释器/测试夹具环境差异，未改产品代码或 P3 脚本；`verify_perf` 延长超时后 PASS（426.1s；输出见 `rerun_verify_perf.txt`）；`verify_tree_nav` 为人工诊断脚本不适用。
  - 既有基线失败（5 项 i18n + timeline_cols + usb）见 §C1。
- 静态扫描：`check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=114 SKIPPED_STAR_IMPORT=0` EXIT 0；`check_dead_code.py` → `DEAD_BLOCKS=0 FILES=333` EXIT 0；`check_i18n_static.py` → 98 处既有 B1 文案 EXIT 1（基线）；`check_secrets.py --tracked-only` → 3 处既有命中 EXIT 1（基线）；`compileall -q app tools packaging` EXIT 0。
- CI 自检：`verify_b6_ci.py` exit 0；仅跟踪文件 + 本次修改的干净副本中 29 个 CI 功能脚本全部 exit 0（未触发 GitHub Actions）。

### D3. 批次专项与跨批次联合验证（全部实际执行，原始输出见各批 `raw*`）

- **B1**（20/20 exit 0，干净基线重跑）：`verify_db_startup_gate`、`verify_db_startup_backup`、`verify_db_recovery_crash`、`partial_archive`、`marker_fail`、`fk_history`、`marker_durability`、`tmp_ownership`、`baseline_rebuild`、`verify_db_reconcile_convergence/audit/file_safety/journal_integrity`、`verify_db_b1_misc`、`verify_atomic_write`、`verify_db_migration_db008/_schema/_backup_ownership`、`verify_ops_journal_writer/recovery`（B1 报告；本轮全量亦重跑）。
- **B2**（7 项专项 exit 0）：`verify_b2_ai_001`、`verify_b2_cull_001`、`verify_b2_fs_001`、`verify_b2_tax_001`、`verify_b2_share_001`、`verify_b2_map_001`、`verify_b2_tag_001`；联合 `FS-001`/`TAX-001`×`DB-004` 外键已测；回归 `verify_auto_cull`/`verify_share_dialog`/`verify_share_exif`/`verify_sidecar`。
- **B3**（13 项专项/联合 exit 0）：`verify_b3_journal_importer`（24）、`verify_b3_journal_exporter`（24）、`verify_b3_journal_raw_001`（10）、`verify_ops_journal_writer`（59 断言）、`verify_ops_journal_recovery`（234）、P-7、`verify_db_reconcile_*`、`verify_b3_db_007`、`verify_b3_fs_002_004`、`verify_b3_fs_003`、`verify_b3_fs_005`、`verify_b3_imp_003`、`verify_b3_queue_001`；回归 `verify_export`/`verify_relink`/`verify_sidecar`/`verify_culling`/`verify_offline`/`verify_video`/`verify_import_confirm`；`verify_import_enh` 功能全过仅 i18n 基线 exit1。
- **B4**（3 项专项 exit 0）：`verify_b4_exit`（含真实 MainWindow 关闭、真实模态按钮、强制退出→B1 startup_gate+ops_journal+dirty 联合）、`verify_b4_async_001`、`verify_b4_map_002`；回归 `verify_video`/`verify_culling`/`verify_sidecar`/`verify_b3_db_007`/`verify_spot_segments`/`verify_shell_state`/`verify_import_confirm`（重跑）。
- **B5**（专项/跨模块 exit 0）：`verify_b5_ui_core`、`verify_b5_cross`、`verify_b5_db_stats`、`verify_b5_media_exif`、`verify_b5_meta_001_wic`、`verify_marks_value`、`verify_notify_undo`；回归 `verify_file_rating`/`verify_rating_writeback`/`verify_burst`/`verify_burst_ops`/`verify_batch_ops`/`verify_timeline_select`/`verify_share*`/`verify_offline`/`verify_viewer`（重跑）/`verify_grid_virtual`。
- **B6**（专项 exit 0）：`verify_b6_priv_001`、`verify_b6_xmp_001`（59 断言）、`verify_b6_db_005`、`verify_b6_pack_001_002`、`verify_b6_pkg_001`、`verify_b6_lic_001_002`、`verify_b6_config_sec`、`verify_b6_ci`、`verify_b6_placeholder_smoke`、`verify_b6_zip_e2e`（占位/合成）；回归 `verify_xmp`/`verify_data_pack`/`verify_rating_writeback`/`verify_release_licenses`/`verify_static_site`/`verify_public_docs`。
- **集成期交叉项复跑**（`e3effc2` 后）：`verify_b4_exit`（修复扫描签名兼容后 exit 0）、`verify_b4_async_001`、`verify_b4_map_002`、`verify_b3_db_007`、`verify_b3_imp_003`、`verify_b3_journal_importer`、`verify_b5_ui_core`/`cross`/`db_stats`/`media_exif`、`verify_marks_value`、`verify_notify_undo`、`verify_b6_priv_001`/`xmp_001`/`ci`/`config_sec`/`db_005`、`verify_xmp`、`verify_public_docs`、静态扫描均 exit 0（详见 `raw_lead/`）。

### D4. 发布候选（RC）真实环境验收

- `packaging/make_release.py --public`：EXIT_CODE=0（`docs/impl_41/B6/raw_rc/make_release_public.txt`）；`packaging/dist/birdtrace` 1.2GB；`RELEASE READY`。
- `tools/assert_pkg_100.py --public`：**253 PASS / 0 FAIL**，EXIT_CODE=0（`assert_pkg_100_public.txt`）；含真实/占位模型模式 real、运行时资源清单、LGPL/GPL/依赖许可、`licenses/_components.json` LIC-002 missing=[]、公开包不含凭据模块、无混淆凭据残留；明文 Key 零出现检查因无本机 Key 数据 SKIP。
- `tools/verify_b6_zip_e2e.py --dist packaging/dist/birdtrace`（真实模型模式）：**ALL PASS**，EXIT_CODE=0（`verify_b6_zip_e2e_real_dist.txt`）——资源清单完整、真实模型大小达标、首次启动未提前退出、建库、quick_check、重开 quick_check 通过。
- 干净 zip 解压 E2E：**ALL PASS**，EXIT_CODE=0（`verify_b6_zip_e2e_real_zip.txt`）：725MB zip 干净解压、真实模型模式资源清单、真实模型大小达标、首次启动/建库/quick_check/关闭/重开全部通过
- 未验证（RC）：冻结 exe 内真实模型识别/评分、导入全链路、地图资源真实渲染、备份/恢复 UI、升级真实旧数据目录未自动化；真实模型推理仅在源码环境验证。

## E. Git 状态与保护确认

- `impl-41` 当前提交链：`d902f90`（批准方案/B1）→`a94d6e3`（B2）→`f28c759`（B3 非日志）→`92a2618`（任务/ B1 报告）→`8cd6c7e`（B3 非日志报告）→`a831e0f`（merge B3 journal `509c2f0`）→`e783a1c`（merge B4 `92cf212`）→`2431c38`（merge B5 `4889bf1`）→`1662a1b`（merge B6 `d8de340`）→`e3effc2`（lead 跨批集成/docs/raw）→`final` 文档/CI/测试/全量回归与 RC 证据提交（commit 哈希见交付回复）。
- 各批原始子分支保留：`task-b3-journal`、`task-b4`、`task-b5`、`task-b6`；`b1-review` @ `d902f90` 未改；`main` @ `c85a783` **未合并**。
- `D:/tmp2/birdtrace-win` 主工作树：未执行任何修改/重置/覆盖；`app/core/{ops_journal,db_reconcile,importer}.py` 当前 sha256 与保护快照完全一致：
  - `ed492ab3...` / `c032d8f7...` / `f1e35f0e...`（与 `sha256_before.txt` 逐项匹配）；主工作树仍保留 3 个修改文件 + 2 份未跟踪规格文档。
- `impl-41` 工作树中仍有本地测试产生的被忽略夹具副本与 `.venv` junction（不进入 git），测试临时库均在 `D:/tmp2/_final_regression_runs`。

## F. 发布判断与建议

- **代码整改结论：有条件接受**。B1–B6 59 项全部实现，专项/联合/全量回归与公开 RC 构建、包断言、真实 dist 启动 E2E 均完成到上述证据范围；但仍有 §C 列出的真实图库副本、真实 Cloudflare、真实照片样本第三方 XMP 兼容性、真实冻结 exe 内模型推理、GitHub Actions 实跑、断电/非 NTFS、5 万规模、既有 i18n/secrets 基线门禁等未验证/未处理项。
- **不建议直接对外正式发布或合并 main**：需先（1）在独立真实图库副本上完成迁移/恢复/导入/导出演练（先备份、非破坏）；（2）处理既有 `check_i18n_static`/`check_secrets` 基线；（3）完成 Cloudflare 真机旧部署清理验证与备份/升级 E2E；（4）补充真实冻结 exe 内模型推理/导入全链路与第三方 XMP 元数据兼容性（不含 Lightroom 集成/插件/往返）验证；（5）由独立复核确认后按方案规则决定合并发布。
- **发布产物**：本地 `packaging/dist/birdtrace` 为公开包候选构建（未上传、未打 tag、未发布）；如用户确认后可另行确认 zip/发布动作。
