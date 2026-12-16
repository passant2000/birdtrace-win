# B3 非日志部分实施报告（IMP-003 / FS-002/003/004/005 / QUEUE-001 / DB-007）

- 日期：2026-12-16
- 分支/commit：`impl-41` @ `f28c759`（本报告随后在 lead 分支落档）
- 范围：`BT-IMP-003`、`BT-FS-002`、`BT-FS-003`、`BT-FS-004`、`BT-FS-005`、`BT-QUEUE-001`、`BT-DB-007`。
- 其余 B3 问题（`BT-IMP-001/002/004`、`BT-EXP-001/002`、`BT-RAW-001`）由独立子智能体 `task-b3-journal` 实施，见其 `journal_report.md`；本报告不包含这些项，也不将其标记为解决。

## 1. 逐项修改

| 编号 | 修改内容 | 修改文件/函数 | 关键验证 |
|---|---|---|---|
| BT-IMP-003 | `_merge_pairs` 改为只处理本批新导入照片及其所在目录候选：仅当至少一方属于本批才配对（历史 JPG+RAW 不被无关导入触发合并）；保留新 JPG 与库内已有 RAW 配对、新 RAW 与库内已有 JPG 配对；幂等 | `app/core/importer.py` `_merge_pairs(lib, batch_id=None)`、`import_files` 传 `batch_id` | `tools/verify_b3_imp_003.py` |
| BT-FS-002 | `relink_one` 重链后 `_mark_dirty_tx(paths=[old,new])`+提交、`invalidate_file_status()`；`relink_photos` 重链后同时标旧/新目录并失效缓存 | `app/db.py` `relink_one`、`relink_photos` | `tools/verify_b3_fs_002_004.py` |
| BT-FS-003 | `relink_photos` 增加 `confirm_mismatch` 回调：Hash 相同允许重链更新路径；Hash 不同明确回调提示，仅用户明确确认后更新 path+Hash；拒绝/无回调保留原记录/旧 Hash/不覆盖不删除；恢复期规则仍由 V12 §3.2.3-M/9-b 管（本实现不用于 recovery-mode） | `app/db.py` `relink_photos`；`app/ui/timeline/select_bar.py` `_relink` 加 `QMessageBox` 明确确认回调 | `tools/verify_b3_fs_003.py`、`tools/verify_offline.py` |
| BT-FS-004 | `relink_photos` 按角色候选：成品照片 `SUPPORTED_EXTS`、视频 `VIDEO_EXTS`、已挂附属 RAW 随主文件同步更新 `raw_path/raw_hash`；历史孤立纯 RAW 不在重链范围 | `app/db.py` `relink_photos` | `tools/verify_b3_fs_002_004.py` |
| BT-FS-005 | 增量扫描补视频与同名配对 RAW 候选（`kind`: photo/video/raw_pair）；孤立纯 RAW 永不入扫描候选（拍板 6.3）；`scan_sources`/`import_files` 对纯 RAW 过滤并记 `pure_raw_skipped` | `app/core/scan.py` `scan_increment`；`app/core/importer.py` `_paired_raw_ok`、`scan_sources`、`import_files` | `tools/verify_b3_fs_005.py`、`verify_culling.py` |
| BT-QUEUE-001 | 视频时长已成功但首帧缩略图失败后记录失败状态；新增显式重试入口 `queue_video_thumb_retry()`（只把时长已存在且 256/512 缩略图缺失的视频重新入队），设置页「照片库」卡新增「重试缺失的视频缩略图」按钮；普通队列仍只处理 duration IS NULL，不会无限自动重试 | `app/controller.py` `_video_tick`/`queue_video_thumb_retry`；`app/ui/settings_page.py` 按钮/`_retry_video_thumbs` | `tools/verify_b3_queue_001.py` |
| BT-DB-007 | Sidecar dirty 从内存集合改为持久 `settings.sidecar_dirty_json`（JSON 路径列表）；新增 `_mark_dirty_tx` 在业务事务内写 dirty（同 commit/rollback）；全部 db.py 调用点迁移到同事务标记；外部 exporter/importer/timeline actions 迁移；`flush_sidecars` 成功才从持久集合清除，失败保留；兼容壳 `_sidecar_touch` 仍可用 | `app/db.py` `_sidecar_dirty_load/_save`、`_dirty_dirs_for`、`_mark_dirty_tx`、`flush_sidecars`、`sidecar_dirty_count` 及 26 个调用函数；`app/core/exporter.py`、`app/core/importer.py`、`app/ui/timeline/actions.py` | `tools/verify_b3_db_007.py`、`verify_sidecar.py` |

### DB-007 逐调用点审计（实际核对 26 个 db 函数 + 3 个外部文件）

- `app/db.py` 已迁移为 `_mark_dirty_tx` 的函数（26）：`add_records`、`mark_no_bird`、`mark_not_bird`、`reset_recognition`、`tag_delete`、`photo_tags_set`、`set_photo_copyright`、`set_confirmed`、`set_species_batch`、`set_rating`、`set_pick`、`quarantine_move`、`quarantine_restore`、`set_main_record`、`append_record`、`remove_record`、`update_record_box`、`replace_record`、`add_manual_record`、`update_spot`、`delete_spot`、`set_photo_spot`、`set_photos_spot`、`relink_photos`、`set_aesthetic`、`relink_one`。
- 外部文件（3）：`app/core/exporter.py` `apply_rename_to_db`（同事务）、`app/core/importer.py` 导入批次与 `_merge_pairs`（同事务/提交前）、`app/ui/timeline/actions.py` 文件星级回写（同事务提交）。
- 兼容入口：`_sidecar_touch` 保留为显式 commit 兼容壳，db.py 内部不再调用它（AST 审计断言）。
- 注意：`quarantine_move`/`quarantine_restore` 沿用既有“按更新后路径标脏”；`delete_spot` 先标脏再清 spot 同事务提交。

## 2. 测试执行记录（实际命令、退出码、原始输出）

运行环境：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6）；工作目录 `D:/tmp2/_impl_41`；独立临时工作目录 `D:/tmp2/_b3_verify_run/<script>`；未设全局 `QT_QPA_PLATFORM=offscreen`。

| 命令 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|
| `.venv/Scripts/python.exe tools/verify_b3_imp_003.py <tmp>` | 0 | IMP_003 PASS (0 failed) | `raw/verify_b3_imp_003.txt` |
| `.venv/Scripts/python.exe tools/verify_b3_fs_003.py <tmp>` | 0 | FS_003 PASS (0 failed) | `raw/verify_b3_fs_003.txt` |
| `.venv/Scripts/python.exe tools/verify_b3_fs_002_004.py <tmp>` | 0 | FS_002_004 PASS (0 failed) | `raw/verify_b3_fs_002_004.txt` |
| `.venv/Scripts/python.exe tools/verify_b3_fs_005.py <tmp>` | 0 | FS_005 PASS (0 failed) | `raw/verify_b3_fs_005.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_b3_queue_001.py <tmp>` | 0 | QUEUE_001 PASS (0 failed) | `raw/verify_b3_queue_001.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_b3_db_007.py <tmp>` | 0 | DB_007 PASS (0 failed) | `raw/verify_b3_db_007.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_offline.py` | 0 | ALL PASS（含 FS-003 新规则） | `raw/verify_offline.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_culling.py` | 0 | ALL PASS（含拍板 6.3 纯 RAW） | `raw/verify_culling.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_relink.py` | 0 | 结果文件 PASS | `raw/verify_relink.txt` |
| `.venv/Scripts/python.exe -X utf8 tools/verify_sidecar.py` | 0 | ALL PASS（持久 dirty 兼容） | `raw/verify_sidecar.txt` |
| `python tools/check_undef_names.py` | 0 | `UNDEF_CANDIDATES=0 FILES=114` | 见提交/终端记录 |
| `python tools/check_dead_code.py` | 0 | `DEAD_BLOCKS=0 FILES=309` | 见提交/终端记录 |

## 3. 未验证 / 遗留事项（不当作通过）

1. `BT-DB-007` 多线程并发写 dirty 的极端竞态未做压力测试；当前锁/事务语义在单连接并发写测试中验证。
2. `BT-FS-003` 正常期 UI 确认对话框在真实损坏/同名不同内容照片上的手工操作未做真窗口截图；回调逻辑已测试。
3. `BT-QUEUE-001` 设置页新按钮真窗口截图未做；控制器重试逻辑已用 QApplication + monkeypatch probe/extract 验证；真实视频解码首帧失败未用真坏视频样本验证。
4. `BT-IMP-003`/`FS-005` 仅验证软逻辑/扫描/导入边界；真实库大批量性能未测。
5. 真实图库副本、真实旧库迁移、完整 113 回归与 Windows 便携包验收按 §5.7 留至 B6/发布候选，由主智能体统一执行。
