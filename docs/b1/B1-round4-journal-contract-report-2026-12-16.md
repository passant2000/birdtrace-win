# B1 第四轮整改报告（明确并落实 B1 / B3 操作日志契约）

- 日期：2026-12-16
- 依据：V12 `docs/执行规格-41轮审查整改-2026-12-15.md` + B1 第一～三轮整改 + ChatGPT 对第二轮 `b1-review` 的复审
- 范围：只解决 B1 恢复读取端与 B3 操作日志写入端的契约闭环；不开始 B2–B6；不合并 main；不操作真实图库；所有测试使用独立临时目录和合成数据库
- 契约文档：`docs/b1/B1-B3-ops-journal-contract-2026-12-16.md`（字段定义、身份规则、持久化顺序、旧日志兼容、四类操作崩溃恢复矩阵）
- 第三轮 commit：`af71889fa2de00b8fcad904f64295dfc60f4a89e`；本轮 commit SHA 见最终交付说明
- 原始输出：`docs/b1/raw/*.txt`（含 `EXIT_CODE=`）

## 1. 实际代码审查结论（改动前，详见契约文档 §1）

- **B1 恢复读取端**（`app/core/db_reconcile.py`）：
  - 实际接受字段：日志级 `op_id`、`kind`、`state`、`entries`、`meta`；entry 级 `idx`、`state`、`src`、`dst`/`path`、`tmp`、`part`、`final`、`photo_id`、`batch_id`、`size`、`mtime`、`width`、`height`、`hash`/`file_hash`、`src_identity`、`tmp_identity`、`part_identity`、`final_identity`、`dst_identity`、`old_path`/`new_path`。
  - 不识别 `op_type`、`expected_hash`、`created_at`、`updated_at`。
  - `_file_owned()` 已要求 hash + 记录身份匹配；`import_move`/`import_copy` 的 tmp 分支只做回滚删除（未实现复制完成落定）；`rename_batch` 的 `dst 存在` 分支只校验 hash、未验证 dst 文件身份；旧日志缺身份时需要文件动作会进入 needs_user。
- **B3 运行时写入端**：**当前仓库不存在 ops_journal 写入实现**。实际文件操作位于：
  - `app/core/importer.py:import_files()`：`shutil.move` / `shutil.copy2`（copy/move 模式），之后 `lib.add_photo()` 写库；无日志、无身份记录、无阶段状态。
  - `app/core/exporter.py:plan_ops()/execute_plan()`：`os.rename`（含两阶段 `tmp` 名）或 `shutil.copy2`；之后 `apply_rename_to_db()` 单独更新 DB；无日志、无身份、无 fsync/无覆盖原语、崩溃无恢复状态。
  - `app/db.py:quarantine_move()/quarantine_restore()`：`shutil.move` + DB 更新；同样无日志/身份。
- **原子写入机制**：`app/core/db_safety.py` 已有 `write_new_atomic`（唯一 tmp + `O_CREAT|O_EXCL` + fstat 身份 + fsync + 无覆盖 rename）与 `write_replace_atomic`（唯一 tmp + fsync + `os.replace` 自有文件），本轮 `ops_journal` 直接复用，保证日志崩溃后只有完整旧版或完整新版。
- **结论**：B3 四类操作尚未产生任何 `ops_journal` 日志/身份字段，B1 读取端也无 `op_type`/`expected_hash` 等统一字段与复制完成落定/目标身份校验；本轮在不改现有 importer/exporter 行为的前提下，建立统一契约、提供 B3 写入 helper 模块并让 B1 读取端按契约兼容与验证。

## 2. 本轮代码改动

1. **新增 `app/core/ops_journal.py`（统一契约 + B3 写入 helper）**
   - 字段/状态常量：`CONTRACT_VERSION=2`、`OP_TYPES`、`OP_STATES`、`ENTRY_STATES`、`HASH_FIELDS`、`IDENTITY_FIELDS`。
   - 校验/别名/归属：`resolve_op_type()`（`op_type`/旧 `kind`）、`entry_hash()`（`expected_hash`/旧 `hash`/`file_hash`）、`validate_entry()`、`validate_journal_op()`、`file_owned()`（hash + 身份匹配；终态 entry 最小兼容校验）。
   - 写入 helper：`create_operation()`（`write_new_atomic` 独占创建）、`start_operation()`（planned→running）、`save_operation()`（`write_replace_atomic` 原子更新）、`set_op_state()`、`set_entry_state()`、`record_src_identity()`（锁内复验 hash 后写 `src_identity`）、`exclusive_create_temp()`（O_EXCL 独占创建）、`create_temp_and_record()`（创建→fstat 身份→持久化后返回 fd）、`record_file_identity()`（tmp/part 强制 `expected_identity`；禁止直接写 `final_identity`）、`verify_copy_complete()`（hash+身份复核→`tmp_ready`/`part_ready`）、`verify_and_record_final()`（新路径真实 stat 身份必须==预期对象+hash，才写 `final_identity`）、`rename_file_verified()`（无覆盖 rename + 新路径验证 + 持久化）、`finish_operation()`、`delete_completed_journal()`（仅终态可删）。
2. **更新 `app/core/db_reconcile.py`**
   - 改用 `ops_journal` 统一校验与别名/状态集合（支持 `op_type`、`expected_hash`、`created_at`/`updated_at`、`dst`/`final`/`part` 别名；旧日志 `kind`/`hash`/`path`/`final` 继续兼容）。
   - `import_move`/`import_copy`：增加复制完成（tmp 哈希+`tmp_identity` 匹配、src 哈希+`src_identity` 匹配）后自动无覆盖落定 tmp→dst、验证 dst 身份==`tmp_identity` 并写 `final_identity`；`dst` 已存在时必须证明 dst 文件身份（`final_identity`/`dst_identity`/`tmp_identity`/`src_identity` 之一 + hash），不再仅凭 hash/路径认领；`import_move` 删除 src 必须 hash + `src_identity` 匹配且区分跨盘复制/同卷 `samefile`；无法证明一律 needs_user。
   - `rename_batch`：`dst` 已存在必须通过文件身份验证（否则 needs_user，不因路径存在认定改名成功）；tmp 分支支持 `tmp_identity` 或崩溃在 `src→tmp` 后未写 `tmp_identity` 时以当前 tmp 真实身份==`src_identity` 验证；src/tmp→dst 落定后验证新路径身份与 hash 并写 `final_identity`。
   - `copy_export`：part/final 分别核验 hash + 身份（`part_identity`/`tmp_identity`、`final_identity`/`dst_identity`/`part_identity`）；part 复制完成自动无覆盖落定并验证 final 身份；final 已存在时仅当 final 与 part 都被证明属于本操作且 hash 匹配才清理 part；hash 不符/身份未知/外部 part/final 一律 needs_user 不删不动。
   - `needs_user` 状态（op 或任一 entry）阻止整份日志任何自动动作；旧终态 entry（`done`/`aborted`/`rolled_back`）最小兼容清理；其余行为保持第三轮（非法日志保留字节、entry needs_user 不改写/不删日志、blob 收敛判定与 `startup_gate` 阻断）。
3. **更新测试夹具**：`tools/verify_db_startup_gate.py` S5 rename_batch 旧夹具补充 `final_identity`（模拟新契约日志；断言不变）。
4. **新增验证脚本**：
   - `tools/verify_ops_journal_writer.py`：写入端契约/时序/身份/原子中断（32 断言）。
   - `tools/verify_ops_journal_recovery.py`：B1 读取端四类操作崩溃恢复矩阵 + 旧日志兼容（159 断言）。
5. 未改动 `app/core/importer.py` / `exporter.py` / `db.py` 的现有运行时文件操作行为（B3 全量接入属 B3 批次；本轮只建立契约/写入 helper 与 B1 读取闭环，避免改无关模块）。

## 3. 统一契约要点（完整版见契约文档）

- **日志级字段**：`contract_version`,`op_id`,`op_type`（旧别名 `kind`）`,`state`,`created_at`,`updated_at`,`entries`,`meta`。
- **entry 字段**：`idx`,`state`,`src`,`dst`（旧别名 `path`/`final`）`,`tmp`,`part`（旧别名 `tmp`）`,`expected_hash`（旧别名 `hash`/`file_hash`）`,`src_identity`,`tmp_identity`,`part_identity`,`final_identity`（旧别名 `dst_identity`）`,`size`,`mtime`,`width`,`height`,`photo_id`,`batch_id`,`actual_photo_id`；relink 保留 `old_path`/`new_path`。
- **身份规则**：
  - 身份为真实文件 `stat`/`fstat` 的 `{volume_serial, file_index[, created_ns]}`；
  - tmp/part 必须独占创建（`O_CREAT|O_EXCL`）并 fstat 后记录，且 `record_file_identity` 要求传入独占创建的 `expected_identity`；
  - 复制完成必须重新校验 hash + 身份（`verify_copy_complete`）；
  - 重命名/落定后必须从新路径读取真实身份并与预期对象比对，才写 `final_identity`（`verify_and_record_final` 必填 expected_identity；不得照抄旧路径身份）；
  - 身份无法读取/缺失/不匹配 → 写入端抛 `IdentityError` 不伪造；恢复端 needs_user 不动作。
- **持久化顺序**：`create_operation(planned, write_new_atomic 独占)` → `start_operation(running)` → 核验源写 `src_identity/verified` → 独占创建 tmp/part 写 `tmp_identity/part_identity` → 复制完成校验写 `tmp_ready/part_ready` → 无覆盖 rename + 新路径核验写 `final_identity/dst_ready|dst_renamed` → DB 写/收尾写 `done` → `finish_operation(completed)` → `delete_completed_journal`；任何更新用 `write_replace_atomic`；写入失败旧日志完整不变。
- **旧日志兼容**：接受旧字段别名；缺失时间戳/契约版本容忍；缺身份字段不伪造、不按路径推断归属、需文件动作一律 needs_user 且保留日志/文件/不跳过；终态 entry（done/aborted/rolled_back）不要求身份字段，全部终态可兼容清理；`needs_user` 状态（op/entry）阻止自动继续。

## 4. 四类操作与崩溃恢复矩阵

完整矩阵见 `docs/b1/B1-B3-ops-journal-contract-2026-12-16.md` §3–§4，测试对应：
- `import_copy`/`import_move`：复制完成（tmp hash+身份匹配）后落定；身份写入前崩溃 needs_user；复制未完成 hash 不符 needs_user；重命名完成后崩溃（dst 身份==tmp/src_identity）补 DB；跨盘/同卷删 src 的 src_identity 条件；目标被外部占用 needs_user。
- `copy_export`：part 复制完成落定并验证 final 身份；final 已存在必须 final+part 各自 hash+身份；part 外部/hash 不符/身份未知不删；final 外部/hash 不符 needs_user。
- `rename_batch`：tmp/src 需身份验证；dst 存在必须身份验证（不凭路径认定改名成功）；两阶段 tmp_identity 或崩溃在 src→tmp 后用当前 tmp 身份==src_identity 验证；冲突/占用 needs_user。
- 所有失败场景：原文件/外部文件/日志字节/备份保留、`startup_gate` blocked、不 T10/T11、不迁移、forced marker 保留。

### 4.1 测试要求（1–12）对应关系

| 测试要求 | 实际测试场景 | 脚本 / 位置 |
|---|---|---|
| 1. 新日志完整身份字段 | 四类操作正常写入流程（op_type/expected_hash/created_at/updated_at/src_identity/tmp_identity/part_identity/final_identity 持久化；无身份字段不伪造） | `verify_ops_journal_writer.py` W1/W5；`verify_ops_journal_recovery.py` R1–R8b |
| 2. 日志写入中断 | create/update 写入半截失败、update os.replace 失败 → 旧日志字节完整、无半截/矛盾日志、无 tmp 残留 | `verify_ops_journal_writer.py` W3 |
| 3. 身份字段写入前崩溃 | 新契约日志复制完成但 `tmp_identity` 未写入日志时崩溃 → needs_user、tmp/src 保留、blocked | `verify_ops_journal_recovery.py` R2b（旧日志缺身份另见 R12a–c） |
| 4. 身份字段写入后、状态更新前崩溃 | `tmp_identity` 已落盘但 state 仍为 verified：内容完整→落定收敛；内容半截/不符→needs_user 保留现场 | `verify_ops_journal_recovery.py` R1/R2；`verify_ops_journal_writer.py` W5（身份先落盘再写内容） |
| 5. 文件复制完成后崩溃 | import_copy/import_move tmp 完整（hash+身份）→自动落定+DB；copy_export part 完整→挂载 final；import_copy/import_move 在 tmp_ready 状态崩溃 | `verify_ops_journal_recovery.py` R1/R3/R5/R6 |
| 6. 文件重命名完成后崩溃 | import_move/import_copy tmp→dst、copy_export part→final、rename_batch src→dst / 两阶段 src→tmp→dst 在日志未更新时崩溃，按新路径真实身份验证后续跑 | `verify_ops_journal_recovery.py` R4/R5/R7/R8/R8b |
| 7. 旧日志缺少身份字段 | 旧 `kind`/`hash` 日志（import_copy tmp、rename_batch dst、copy_export final+part）缺身份 → needs_user 不删不猜；终态历史日志兼容清理；旧 relink 兼容；planned 无副作用关闭 | `verify_ops_journal_recovery.py` R12a–R12f |
| 8. 身份字段与实际文件不匹配 | import_copy tmp_identity 指向其他对象、copy_export part_identity 不符、rename_batch dst 同内容不同对象 | `verify_ops_journal_recovery.py` R10/R11/R9 |
| 9. 路径被其他文件占用 | import_copy dst 被其他内容占用；rename_batch dst 被同内容其他对象占用 → 不覆盖/不删除、needs_user | `verify_ops_journal_recovery.py` R9/R9b |
| 10. 重复恢复 | 成功恢复后再次 reconcile/startup 无操作且文件/DB 不变；失败后再次恢复仍 blocked 且现场/备份不变 | `verify_ops_journal_recovery.py` R14a/R14b；`verify_db_startup_gate.py` S8 |
| 11. needs_user 状态阻止自动恢复继续 | op 或任一 entry state=needs_user 的日志（含另一条本可恢复 entry）整份日志不处理、不落定、不改写/不删、blocked | `verify_ops_journal_recovery.py` R13a/R13b |
| 12. 恢复失败后原始文件和备份仍然保留 | 所有 blocked 场景断言原始 DB/外部文件内容+身份/日志字节/T3 protect/forced marker 不变；连续两次失败后 protect 备份记录与 quick_check 不变 | `verify_ops_journal_recovery.py` R14b 及 assert_blocked 共同断言；`verify_db_reconcile_*` |

## 5. 验证结果（区分执行状态）

### 5.1 实际执行并通过（本轮新增 + 全部 B1 专用脚本）

> 最终代码全量重跑，系统 Python 3.14.6，独立临时目录（`D:/tmp2/_b1_fix4/run_base/<script>`），原始输出 `docs/b1/raw/<script>.txt`（含 `EXIT_CODE=`）。

**本轮新增专项**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `tools/verify_ops_journal_writer.py` | PASS 32/0 | 0 | `docs/b1/raw/verify_ops_journal_writer.txt` |
| `tools/verify_ops_journal_recovery.py` | PASS 159/0 | 0 | `docs/b1/raw/verify_ops_journal_recovery.txt` |

**B1 全部既有专用验证（18 个，重跑）**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_db_recovery_crash.py` | PASS 229/0 | 0 | `docs/b1/raw/verify_db_recovery_crash.txt` |
| `verify_db_recovery_partial_archive.py` | PASS 34/0 | 0 | `docs/b1/raw/verify_db_recovery_partial_archive.txt` |
| `verify_db_recovery_marker_fail.py` | PASS 44/0（含 P-3 复跑） | 0 | `docs/b1/raw/verify_db_recovery_marker_fail.txt` |
| `verify_db_recovery_fk_history.py` | PASS 17/0 | 0 | `docs/b1/raw/verify_db_recovery_fk_history.txt` |
| `verify_db_recovery_marker_durability.py` | PASS 16 格 0 失败 | 0 | `docs/b1/raw/verify_db_recovery_marker_durability.txt` |
| `verify_db_recovery_tmp_ownership.py` | PASS 21/0 | 0 | `docs/b1/raw/verify_db_recovery_tmp_ownership.txt` |
| `verify_db_recovery_baseline_rebuild.py` | PASS 49/0 | 0 | `docs/b1/raw/verify_db_recovery_baseline_rebuild.txt` |
| `verify_db_startup_gate.py` | PASS 22/0 | 0 | `docs/b1/raw/verify_db_startup_gate.txt` |
| `verify_db_b1_misc.py` | PASS 11/0 | 0 | `docs/b1/raw/verify_db_b1_misc.txt` |
| `verify_db_reconcile_convergence.py` | PASS 80/0 | 0 | `docs/b1/raw/verify_db_reconcile_convergence.txt` |
| `verify_db_startup_backup.py` | PASS 18/0 | 0 | `docs/b1/raw/verify_db_startup_backup.txt` |
| `verify_db_reconcile_audit.py` | PASS 16/0 | 0 | `docs/b1/raw/verify_db_reconcile_audit.txt` |
| `verify_atomic_write.py` | PASS 15/0 | 0 | `docs/b1/raw/verify_atomic_write.txt` |
| `verify_db_migration_db008.py` | PASS 34/0 | 0 | `docs/b1/raw/verify_db_migration_db008.txt` |
| `verify_db_reconcile_file_safety.py` | PASS 145/0 | 0 | `docs/b1/raw/verify_db_reconcile_file_safety.txt` |
| `verify_db_reconcile_journal_integrity.py` | PASS 196/0 | 0 | `docs/b1/raw/verify_db_reconcile_journal_integrity.txt` |
| `verify_db_migration_db008_schema.py` | PASS 24/0 | 0 | `docs/b1/raw/verify_db_migration_db008_schema.txt` |
| `verify_db_migration_backup_ownership.py` | PASS 13/0 | 0 | `docs/b1/raw/verify_db_migration_backup_ownership.txt` |

**4 个既有回归（`.venv/Scripts/python.exe`，真实平台，不设 `QT_QPA_PLATFORM=offscreen`）**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_relink.py` | `VERDICT: ALL PASS` | 0 | `docs/b1/raw/regression_verify_relink.txt` |
| `verify_sidecar.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_sidecar.txt` |
| `verify_collections.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_collections.txt` |
| `verify_file_rating.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_file_rating.txt` |

**静态扫描（实际执行）**
- `tools/check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=116 SKIPPED_STAR_IMPORT=0`
- `tools/check_dead_code.py` → `DEAD_BLOCKS=0 FILES=292`

### 5.2 实际执行但失败

- 最终代码全量重跑：**无失败**。（开发过程中发现测试脚本注入点问题已修正，最终 raw 全部 exit 0。）

### 5.3 尚未执行

- 真实 Library 端到端启动 / 真实图库副本上的迁移（本轮严格限制：未操作真实图库）
- 全量约 100+ 个既有 verify 脚本（本轮执行 4 个 B1 相关既有回归）
- GUI 对话框真窗口截图验收
- v8 测试 F（双实例并发启动与备份）、v7 测试 4 完整脚本场景
- reconcile 矩阵全部成功分支（import_move/import_copy/copy_export 全部 DB 写入成功分支、os.link 中间态、跨盘 tmp 全部组合）
- P-1～P-6、P-8 前置测试（本轮未重新执行；仅 marker_fail 内复跑 P-3）
- F2 操作系统崩溃 / F3 断电、FAT32/exFAT/SMB/ReFS、5 万张真实规模性能复测
- 真实旧库结构的 DB-008 迁移（仅合成夹具）
- B3 现有 importer/exporter/db.py 运行时文件操作的实际接入与运行测试（本轮未改这些模块）

### 5.4 仅静态审查（未运行测试）

- 实际代码审查：`app/core/importer.py:import_files()`、`app/core/exporter.py:plan_ops()/execute_plan()`、`app/db.py:quarantine_move()/quarantine_restore()` 的现有文件操作路径（字段、调用顺序、无日志/身份）——仅静态审查，未对这些既有操作做运行测试或行为改造。
- B1/B3 契约文档与四类操作崩溃恢复矩阵与实现代码的一致性静态核对。

## 6. 尚未解决的问题清单

1. **B3 运行时接入未实施**：`app/core/importer.py` / `exporter.py` / `db.py` 现有四类文件操作仍未改为调用 `ops_journal` helper；本轮只交付契约、写入 helper、B1 读取闭环与测试。B3 批必须按契约改造并补充运行验证，否则运行时不会产生日志（旧/无日志场景恢复不会自动动作）。
2. **旧日志**：缺身份字段的未完成旧日志按契约进入 needs_user（安全默认），不会自动清理；用户需人工处理；终态旧日志可兼容清理。
3. **relink 与其它非四类文件操作**未纳入新契约（relink 保留 `old_path`/`new_path` 旧字段兼容；隔离区/数据包等不在本轮）。
4. 真实 Library 集成、真实库副本迁移、GUI 截图、v8 F 并发、全量既有回归、F2/F3、非 NTFS、5 万张性能等未验证项见 §5.3。

## 7. 复跑方式

```bash
# 系统 Python 3.14.6（无需 PySide6）；每个脚本可传独立临时工作目录
python tools/verify_ops_journal_writer.py
python tools/verify_ops_journal_recovery.py
python tools/verify_db_reconcile_file_safety.py
python tools/verify_db_reconcile_journal_integrity.py
python tools/verify_db_migration_db008_schema.py
python tools/verify_db_migration_backup_ownership.py
python tools/verify_db_recovery_crash.py
python tools/verify_db_recovery_partial_archive.py
python tools/verify_db_recovery_marker_fail.py
python tools/verify_db_recovery_fk_history.py
python tools/verify_db_recovery_marker_durability.py
python tools/verify_db_recovery_tmp_ownership.py
python tools/verify_db_recovery_baseline_rebuild.py
python tools/verify_db_startup_gate.py
python tools/verify_db_b1_misc.py
python tools/verify_db_reconcile_convergence.py
python tools/verify_db_startup_backup.py
python tools/verify_db_reconcile_audit.py
python tools/verify_atomic_write.py
python tools/verify_db_migration_db008.py

# 既有回归（.venv/Scripts/python.exe，真实平台）
.venv/Scripts/python.exe tools/verify_relink.py   # 结果看 data/relink_result.txt
.venv/Scripts/python.exe tools/verify_sidecar.py
.venv/Scripts/python.exe tools/verify_collections.py
.venv/Scripts/python.exe tools/verify_file_rating.py

# 静态扫描
python tools/check_undef_names.py
python tools/check_dead_code.py
```
