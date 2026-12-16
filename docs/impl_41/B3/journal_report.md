# B3 操作日志整改实施报告（IMP-001 / IMP-002 / IMP-004 / EXP-001 / EXP-002 / RAW-001）

- 日期：2026-12-16
- 分支/工作树：`task-b3-journal`（`D:/tmp2/_task_b3_journal`，基线 `f28c759`，已含 B1/B2 与 B3 非日志修改 IMP-003/FS-002/003/004/005/QUEUE-001/DB-007）
- 范围：仅本子智能体负责问题与第五轮 `ops_journal` 新增字段/辅助函数独立审查闭环：
  `BT-IMP-001`、`BT-IMP-002`、`BT-IMP-004`、`BT-EXP-001`、`BT-EXP-002`、`BT-RAW-001`。
- 约束：未修改 `D:/tmp2/birdtrace-win` 主工作树、未合并/推送、未操作真实图库；未改 `export_dialog.py`/`import_page.py` 等非独占 app/UI 文件；所有测试使用独立临时目录/合成库。
- 状态：**已实施并通过本批专项与所列回归；存在未验证/遗留事项（见 §5），在独立复核确认前不宣称问题最终关闭。**

## 1. 独立审查意见闭环与逐项修改

### 1.1 第五轮审查 P1/P2 落实项

| 审查项 | 落实代码 | 说明 |
|---|---|---|
| 【P1】importer 旧补丁绑定缺口 | `app/core/importer.py` `_journal_import_file` / `_abort_import_journal` / `_finish_import_journal`；测试 `verify_b3_journal_importer.py` I7/I7b/I8* | `_journal_import_file` 内部 `try/except` 自持 `_abort_import_journal` 再抛出，不再依赖 `jop = _journal_import_file(...)` 右侧抛异常后外部拿到 op；复制/改名失败在 helper 内清理身份证明的自有 tmp 并收敛 aborted/rolled_back、删除终态日志；外部占用/归属不明保留日志与 tmp 并置 needs_user。 |
| 【P2】`db_file_hash` 校验不足 | `app/core/ops_journal.py` `valid_db_hash` / `entry_db_hash` / `validate_entry`；`db_reconcile.py` `_dbhash`；测试 writer W4b、recovery R15、importer I8a/I8c | 非空且 trim 后 40 或 64 hex（兼容 `media.file_hash` SHA1 40hex 与 sha256 64hex），空/空白/垃圾/其它长度/非字符串拒绝；`entry_db_hash` 返回 trim 后值；`expected_hash` 仍严格 64hex sha256；恢复端 DB row hash 比较/INSERT/relink 使用 `db_file_hash`，缺失回退 `expected_hash`；冲突/非法 journal 进 needs_user 保留现场。 |
| 【P2】rename_batch `photo_id=null` DB 残行 | `app/core/db_reconcile.py` `_reconcile_entry` + `_paired_rename_db_check`；`ops_journal.py` `validate_entry`；测试 recovery R16a–e、R17b | `photo_id=null` 成对附属文件在 dst 身份/hash 验证后（以及 src/tmp 改名动作前）检查 `photo_by_path(src)`/`photo_by_path(dst)`：任一仍有 photos 行 → needs_user（不静默 done、不改名留脏行）；两者都无行才 done；带 `main_photo_id` 时按旧值条件同步主行 `raw_path`；主行缺失 → needs_user。`photo_id` 字段缺失非法，`null` 仅用于成对附属文件。 |
| 【P2】契约文档同步 | `docs/b1/B1-B3-ops-journal-contract-2026-12-16.md` §1.3/§2.2/§2.5/§3.1/§3.2/§3.3/§3.4/§4.3/§6/§7 | 增加 `db_file_hash`、`main_photo_id`、`photo_id=null` 成对规则；补 `delete_verified_source` helper；按实际写端顺序更新 copy/move(DB 后删源)/copy_export/rename_batch 时序，并写明跨盘 move 两处崩溃窗口及恢复动作。 |
| 【P2】importer 行尾 | `app/core/importer.py`（CRLF，800 行 = 800 CRLF）；`app/core/exporter.py` 保持原 CRLF；`ops_journal.py`/`db_reconcile.py`/测试/文档 LF | 避免全文件行尾 diff；`git diff` 仅显示实质修改。 |
| 【P2】测试缺口 | 更新 `tools/verify_ops_journal_writer.py`（W4b/W6/W7，59 断言）、`tools/verify_ops_journal_recovery.py`（R15–R17，234 断言）；新增 `tools/verify_b3_journal_importer.py`（24）、`verify_b3_journal_exporter.py`（24）、`verify_b3_journal_raw_001.py`（10） | 覆盖 db_file_hash 校验/回退/trim/冲突、delete_verified_source 成功/目标失配/源失配/OSError/崩溃窗口、photo_id=null 三态与 DB 残行回归、真实 importer/exporter/rename/copy_export 集成与崩溃恢复。 |

### 1.2 逐项问题修改

| 编号 | 修改文件/函数 | 为什么这样改 | 关键验证 |
|---|---|---|---|
| BT-IMP-001 | `app/core/importer.py`：`_journal_import_file`、`_abort_import_journal`、`_finish_import_journal`、`import_files`；`app/core/ops_journal.py` `delete_verified_source`；`db_reconcile.py` `db_file_hash`/`photo_id=null` 相关 | 导入 copy/move 走 ops_journal 契约：源身份/整文件 sha256 复验 → tmp 独占创建并落盘身份 → 复制+fsync → tmp hash/身份复核 → 无覆盖 rename 落定并读新路径 `final_identity` → DB 写入 → （跨盘 move）`delete_verified_source` 校验 dst+src 后删源 → 日志终态清理。DB 写入前失败回滚自有文件/日志（copy 删除自有副本、同卷 move 移回源）；目标被外部占用绝不覆盖/删除 → needs_user 保留日志与现场；跨盘 move 调整为 **DB 成功后删源**，消除“源已删而 DB 失败”孤儿风险，两处崩溃窗口由恢复端收敛（见契约 §3.2）。 | `verify_b3_journal_importer.py` I1–I8d 全 PASS；`verify_ops_journal_*` 全 PASS |
| BT-IMP-002 | `app/core/importer.py` `import_files`（`_import_metadata`、已入库后处理分段 try/except、末尾 batch count 回填） | `add_photo` 成功即计入 `added`/`new_ids`/`imported` 并标记 dirty；后续 `is_video` 标记/add_exif/鸟点/缩略图异常只进 `warnings`（含路径/阶段/类型/原因），不再计入 `failed`；`batches.count` 在 `_merge_pairs` 之后按 `SELECT COUNT(*) FROM photos WHERE batch_id=?` 实际行数回填，确保与数据库 batch 行数一致（包括成对 RAW 合并删除独立行场景）。 | `verify_b3_journal_importer.py` I9（added=1/failed=0/warnings exif+spot+thumbnail/批次计数=1）、I11（成对导入 added=2/pairs=1/batch count=1） |
| BT-IMP-004 | `app/core/importer.py` `import_files`（`_StageError`/`_failure`/`_warning`/`_short_reason`） | 新增 stats 字段：`failures=[{path, stage, error, reason[, target]}]`（未入库失败：prepare/read/file/db/lock 阶段）、`warnings=[{path, stage, error, reason}]`（已入库后处理/收尾提示）；保持既有 `batch_id/added/skipped_dup/failed/spots_created/new_ids/cancelled/pure_raw_skipped/sidecar/file_rated/pairs` 字段兼容；不向用户暴露 traceback，保留简短原因。**未改 `app/ui/import_page.py`（非独占文件）**：新字段为可选展示结构，交主智能体决定 UI 如何展示（当前旧 UI 仍只显示计数）。 | `verify_b3_journal_importer.py` I6/I7/I7b/I10（缺失文件/目标目录不可写/复制失败/DB 失败明细 path/stage/error/reason） |
| BT-EXP-001 | `app/core/exporter.py`：`select_range`/`plan_ops`（携带 `_lib_root`、成对 `main_photo_id`）、`execute_plan(..., lib=None, root=None)`、`_rename_with_journal`、`apply_rename_to_db`；`db_reconcile.py` `_reconcile_entry` 改名恢复、`_plan_rename_cycle`、`_src_is_batch_dst`、RecoveryDB `_update_paths_batch` | 真实 `select_range→plan_ops` 产生的 op 自带库根，`execute_plan` 自动写 `rename_batch` 日志（保持现有 API 与调用方不变；`export_dialog.py` 未改；`verify_prefs_memory.py` 的 monkeypatch 签名亦兼容）。写端逐条复验源身份/整文件 sha256，并核对 DB 行 `file_hash`（外部修改拒绝改名）；两阶段预生成并持久化 tmp 路径，src→tmp 后核身份==src_identity 记 tmp_identity；tmp→dst 无覆盖落定后读新路径身份/hash；目标占用无覆盖失败 → needs_user 保留 tmp/日志；DB 更新带旧值条件（`WHERE id AND path=src`），换名/环在单事务内先临时 path 再最终 path 避免 UNIQUE 冲突；恢复端支持 tmp/改名列、换名环与 `_src_is_batch_dst` 批次路径判定，保持 RecoveryDB 公开最小方法与授权 SQL 字面量不变（复用原 UPDATE path 语句常量）。 | `verify_b3_journal_exporter.py` E1–E7、E9/E10 等；`verify_export.py` ALL PASS；`verify_db_reconcile_audit.py` 16 PASS |
| BT-EXP-002 | `app/core/exporter.py` `_copy_export_with_journal`、`execute_plan`（copy 分支）、`_copy_file_to_fd`/`_copy_metadata`；恢复端 `db_reconcile.py` copy_export 分支（沿用并验证） | copy_export 写 part（同目录 `.<final>.btpart-<op_id>-<idx>`，`O_CREAT|O_EXCL` 独占创建，已存在即失败不覆盖）→ 落盘 `part_identity` → 复制+`os.fsync`+元数据 → 复核 part hash+身份 → 无覆盖 rename 落定 final → 核验 final 身份/hash；失败/中断不留最终半成品；最终名冲突保留外部文件与现场 needs_user；复制失败清理自有 part/日志；恢复端对 part/final 按 hash+身份核验收敛或 needs_user。 | `verify_b3_journal_exporter.py` E8、E9、E10、E11、E12、E13、E14 |
| BT-RAW-001 | `app/core/exporter.py` `plan_ops`（成对 op `photo_id=null`、`main_photo_id=主照片id`）、`apply_rename_to_db`（同事务按完成旧 raw→新 raw 映射/`main_photo_id` 带旧值条件更新 `raw_path`，`raw_hash` 内容不变、历史无关 raw_path 不覆盖）；`db_reconcile.py` `_paired_rename_db_check`（恢复端 `update_raw_path` 旧值条件） | 成对 JPG/RAW 原地重命名时，主照片行 `path` 与 `raw_path` 同步到新路径；恢复端按日志 `main_photo_id` 与旧值条件更新；保留历史无关 raw_path；成对 RAW 独立行不存在，`photo_id=null` 分支检查 DB 残行防脏行。 | `verify_b3_journal_raw_001.py` R1–R4 全 PASS；`verify_b3_imp_003.py` PASS |

补充实现细节：
- `app/core/ops_journal.py`：新增 `valid_db_hash`/`entry_db_hash`/`delete_verified_source`；`validate_entry` 校验 `db_file_hash`、`main_photo_id`、rename_batch `photo_id` 必填或 `null`；其余契约/helper 与第四轮兼容。
- `app/core/db_reconcile.py`：新增 `_dbhash`/`_paired_rename_db_check`/`_src_is_batch_dst`/`_plan_rename_cycle`/RecoveryDB `_update_paths_batch`；`_reconcile_entry` 增加可选 `entries` 批次上下文；SQL 字面量保持审计授权 4 条（复用 `_SQL_UPDATE_PATH` 常量）。
- 未改任何非独占 app/UI 文件；`exporter.execute_plan` 兼容旧的无根手工 op（保留旧执行路径，仅用于既有脚本/手工调用；真实 `select_range→plan_ops` 或显式传 `lib/root` 均产生 ops_journal）。

## 2. 测试执行记录（实际命令、退出码、原始输出）

运行环境：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6），工作目录 `D:/tmp2/_task_b3_journal`；破坏性测试使用 `D:/tmp2/_b3_verify_run/final/<script>` 独立临时目录（跨盘 move 用例另用系统临时目录 `C:\...\Temp\bt_b3_crossvol_*` 创建源文件，测试结束清理）；未触碰真实图库。原始输出统一保存 `docs/impl_41/B3/raw/`（含 `COMMAND:`、逐条 PASS/FAIL、`SUMMARY`、`RESULT`、`EXIT_CODE=`）。

### 2.1 本批新增/更新专项

| 脚本 | 命令（工作目录本 worktree） | 退出码 | 结果 | 原始输出 |
|---|---|---|---|---|
| `verify_ops_journal_writer.py` | `.venv/Scripts/python.exe -X utf8 tools/verify_ops_journal_writer.py D:/tmp2/_b3_verify_run/final/verify_ops_journal_writer` | 0 | PASS 59/0 | `docs/impl_41/B3/raw/verify_ops_journal_writer.txt` |
| `verify_ops_journal_recovery.py` | `.venv/Scripts/python.exe -X utf8 tools/verify_ops_journal_recovery.py D:/tmp2/_b3_verify_run/final/verify_ops_journal_recovery` | 0 | PASS 234/0 | `docs/impl_41/B3/raw/verify_ops_journal_recovery.txt` |
| `verify_b3_journal_importer.py` | `.venv/Scripts/python.exe -X utf8 tools/verify_b3_journal_importer.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_importer` | 0 | PASS 24/0 | `docs/impl_41/B3/raw/verify_b3_journal_importer.txt` |
| `verify_b3_journal_exporter.py` | `.venv/Scripts/python.exe -X utf8 tools/verify_b3_journal_exporter.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_exporter` | 0 | PASS 24/0 | `docs/impl_41/B3/raw/verify_b3_journal_exporter.txt` |
| `verify_b3_journal_raw_001.py` | `.venv/Scripts/python.exe -X utf8 tools/verify_b3_journal_raw_001.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_raw_001` | 0 | PASS 10/0 | `docs/impl_41/B3/raw/verify_b3_journal_raw_001.txt` |

### 2.2 受影响模块/直接依赖回归

| 脚本 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|
| `verify_db_reconcile_audit.py` | 0 | PASS 16/0 | `docs/impl_41/B3/raw/verify_db_reconcile_audit.txt` |
| `verify_db_reconcile_convergence.py` | 0 | PASS 80/0 | `docs/impl_41/B3/raw/verify_db_reconcile_convergence.txt` |
| `verify_db_reconcile_file_safety.py` | 0 | PASS 145/0 | `docs/impl_41/B3/raw/verify_db_reconcile_file_safety.txt` |
| `verify_db_reconcile_journal_integrity.py` | 0 | PASS 196/0 | `docs/impl_41/B3/raw/verify_db_reconcile_journal_integrity.txt` |
| `verify_db_startup_gate.py` | 0 | PASS 22/0 | `docs/impl_41/B3/raw/verify_db_startup_gate.txt` |
| `verify_export.py` | 0 | ALL PASS | `docs/impl_41/B3/raw/verify_export.txt` |
| `verify_relink.py` | 0 | VERDICT: ALL PASS（结果见 `data/relink_result.txt`，已附 raw） | `docs/impl_41/B3/raw/verify_relink.txt` |
| `verify_sidecar.py` | 0 | ALL PASS | `docs/impl_41/B3/raw/verify_sidecar.txt` |
| `verify_file_rating.py` | 0 | ALL PASS | `docs/impl_41/B3/raw/verify_file_rating.txt` |
| `verify_offline.py` | 0 | ALL PASS | `docs/impl_41/B3/raw/verify_offline.txt` |
| `verify_culling.py` | 0 | ALL PASS | `docs/impl_41/B3/raw/verify_culling.txt` |
| `verify_b3_db_007.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_db_007.txt` |
| `verify_b3_fs_002_004.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_fs_002_004.txt` |
| `verify_b3_fs_003.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_fs_003.txt` |
| `verify_b3_fs_005.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_fs_005.txt` |
| `verify_b3_imp_003.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_imp_003.txt` |
| `verify_b3_queue_001.py` | 0 | PASS 0 failed | `docs/impl_41/B3/raw/verify_b3_queue_001.txt` |

### 2.3 静态扫描

| 命令 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|
| `.venv/Scripts/python.exe tools/check_undef_names.py` | 0 | `UNDEF_CANDIDATES=0 FILES=114 SKIPPED_STAR_IMPORT=0` | `docs/impl_41/B3/raw/check_undef_names.txt` |
| `.venv/Scripts/python.exe tools/check_dead_code.py` | 0 | `DEAD_BLOCKS=0 FILES=312` | `docs/impl_41/B3/raw/check_dead_code.txt` |

### 2.4 实际执行但失败（如实记录）

- `tools/verify_import_enh.py`：退出码 **1**，原始输出 `docs/impl_41/B3/raw/verify_import_enh.txt`。其全部导入功能/UI 断言（取消、重复执行、批次计数、new_ids、导入小结等）均为 ✓；唯一失败为脚本内嵌的 `tools/check_i18n_static.py` 静态检查（报告 98 处裸中文，主要来自既有 `app/core/db_recovery.py`、`app/core/db_safety.py`、`app/main.py` 与既有 `db_reconcile.py` 提示文本；本次未改这些 UI/i18n 文案，且新增 `importer.py`/`exporter.py`/`ops_journal.py` 不在其告警列表中）。该失败属于既有 i18n 静态门禁问题，非本批导入语义回归；未修改测试制造通过。

## 3. 契约同步变化摘要

- `db_file_hash`：entry 可选字段，语义=`photos.file_hash`（`media.file_hash` 指纹/历史 sha256），trim 后 40 或 64 hex；缺失回退 `expected_hash`；非法 journal → needs_user；`expected_hash` 仍为整文件 sha256 64hex。
- `photo_id=null` / `main_photo_id`：write/read 契约明确 rename_batch 成对附属文件（配对 RAW 等）无 photos 行；`main_photo_id` 指向主 JPG 行用于 `raw_path` 同步；恢复端检查 `photo_by_path(src/dst)` 残行并 needs_user。
- 写入顺序：§2.5/§3.1/§3.2/§3.3/§3.4 按实际实现更新；import_move 跨盘明确 **tmp→dst 落定 → DB 写入 → delete_verified_source 删源**，写明窗口 A（落定后 DB 前崩溃）与窗口 B（DB 后删源前崩溃）及恢复动作。
- 换名/环（A↔B）DB 更新：写端 `apply_rename_to_db` 单事务临时 path→最终 path；恢复端 `_plan_rename_cycle`/`_src_is_batch_dst`/`_update_paths_batch` 支持批量/环更新；RecoveryDB 公开方法与静态 SQL 授权集不变。
- `delete_verified_source` helper 与 W6/R 测试对应关系写入 §6/§7。

## 4. 交付文件清单

代码/文档：
- `app/core/ops_journal.py`（LF）
- `app/core/db_reconcile.py`（LF）
- `app/core/importer.py`（CRLF，保留原 repo 行尾）
- `app/core/exporter.py`（CRLF，保留原 repo 行尾）
- `docs/b1/B1-B3-ops-journal-contract-2026-12-16.md`
- `tools/verify_ops_journal_writer.py`、`tools/verify_ops_journal_recovery.py`
- 新增：`tools/verify_b3_journal_importer.py`、`tools/verify_b3_journal_exporter.py`、`tools/verify_b3_journal_raw_001.py`
- 新增：`docs/impl_41/B3/journal_report.md`、`docs/impl_41/B3/raw/*.txt`（本次实际运行输出）

## 5. 未执行 / 未验证 / 遗留事项（不当作已通过）

1. **真实应用端到端/真实图库**：未启动完整 `Library`/主窗口对真实图库副本执行导入/导出；未操作真实图库（按约束）。`verify_export.py` 的 ExportDialog UI 路径为脚本 offscreen 模式通过；未做真窗口截图。
2. **崩溃模型边界**：崩溃注入用 `BaseException` 模拟进程中断（不触发业务 except 清理），验证文件/日志中途态与 `reconcile_ops_journal` 收敛；未覆盖操作系统崩溃（F2）/断电（F3）、写缓存/目录项持久性极端情况；未做真实跨进程并发（双实例同时导入/改名）测试。
3. **文件系统边界**：仅在 Windows NTFS 临时目录实测；未验证 exFAT/FAT32/SMB/ReFS/网络盘拒绝与无覆盖语义。`os.rename` 无覆盖与 `os.fsync` 行为按现有平台假设。
4. **非四类操作**：`db.py` 隔离区移动/恢复、数据包等仍无 ops_journal（明确不在本轮契约）；真实 `relink_photos` 仍用旧 `old_path/new_path` 日志兼容；`import_files(mode="ref")` 无文件操作不写日志（仅 DB 记录与 dirty 标记）。
5. **UI 展示 IMP-004 明细**：按独占边界未修改 `app/ui/import_page.py`，新 `stats["failures"]`/`stats["warnings"]` 尚未接入导入完成界面/summary 对话框；需主智能体统一整合（或由后续 UI 任务消费新字段）。当前 `failed`/`added` 兼容字段已正确。
6. **运行期局部失败语义**：`import_move` 跨盘 DB 写入后 `delete_verified_source` 若因源被外部修改/权限失败，当前记入 warning 并保留日志供恢复对账（不删源、不改判 failed）；该运行期路径未做真实权限场景端到端测试（helper 本身在 W6 覆盖成功/失配/OSError/崩溃窗口）。copy_export 目标外部占用/part 冲突按契约保留 needs_user 日志与自有 part，需人工处理；下一次非强退启动不会自动对账（现有启动流程仅 `had_forced_exit` 执行 T6–T9，属既有 B1 设计，未改）。
7. **计划期换名**：`plan_ops` 现有重名让位策略不会生成 A↔B 换名计划（仍编号避让，保留旧行为）；两阶段换名写入/恢复通过带真实库根/照片 id 的 ops 调用真实 `execute_plan`/`apply_rename_to_db` 验证，未改 UI 计划生成策略。
8. **全量回归**：按 V12 §5.7 未运行全部约 113 个 `tools/verify_*.py`（留 B6 完整回归）；未做 5 万张性能/耗时复测；未做发布包/便携版验收。
9. **`verify_import_enh.py` 既有 i18n 静态门禁失败**：见 §2.4；未修改测试或其告警的既有文件。

## 6. 复跑方式

```bash
cd D:/tmp2/_task_b3_journal
PY=D:/tmp2/birdtrace-win/.venv/Scripts/python.exe
$PY tools/verify_ops_journal_writer.py D:/tmp2/_b3_verify_run/final/verify_ops_journal_writer
$PY tools/verify_ops_journal_recovery.py D:/tmp2/_b3_verify_run/final/verify_ops_journal_recovery
$PY tools/verify_b3_journal_importer.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_importer
$PY tools/verify_b3_journal_exporter.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_exporter
$PY tools/verify_b3_journal_raw_001.py D:/tmp2/_b3_verify_run/final/verify_b3_journal_raw_001
$PY tools/verify_db_reconcile_audit.py D:/tmp2/_b3_verify_run/final/verify_db_reconcile_audit
$PY tools/verify_db_reconcile_convergence.py D:/tmp2/_b3_verify_run/final/verify_db_reconcile_convergence
$PY tools/verify_db_reconcile_file_safety.py D:/tmp2/_b3_verify_run/final/verify_db_reconcile_file_safety
$PY tools/verify_db_reconcile_journal_integrity.py D:/tmp2/_b3_verify_run/final/verify_db_reconcile_journal_integrity
$PY tools/verify_db_startup_gate.py D:/tmp2/_b3_verify_run/final/verify_db_startup_gate
$PY tools/verify_export.py
$PY tools/verify_relink.py
$PY tools/check_undef_names.py
$PY tools/check_dead_code.py
```

## 6. lead 合并期集成更新（2026-12-16）

- §5-5 IMP-004 UI 明细已接入：`app/ui/import_page.py` 保存最近一次导入 `stats`，状态栏追加「未入库失败 / 已入库后处理警告 / 纯RAW未入库」计数；`app/ui/import_summary.py` 新增可选 `stats` 参数展示前 8 条失败/警告/纯 RAW 明细与剩余计数（无明细不新增控件）。提交 `e3effc2`；回归 `verify_b3_journal_importer`、`verify_import_confirm` 通过，`verify_import_enh` 功能断言通过、仅既有 i18n 静态检查退出 1。
