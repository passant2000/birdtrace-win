# B1 数据安全底座实施与复核报告

- 日期：2026-12-16
- 批次：B1（`BT-DB-001`、`BT-DB-002`、`BT-DB-003`、`BT-DB-004`、`BT-DB-008`；`BT-DB-005` 的启动/C-B 恢复底座）
- 实施来源：既有 `b1-db-safety` 分支第 1–4 轮（`c6174fd`、`5df3ba2`、`af71889`、`430c192`；公开评审镜像 `b1-review` 对应 `1d55170`、`fe24631`、`a579a96`、`e783ec5`），已合入 `impl-41` 基线 `f28c759` 的祖先 `d902f90`。
- 基线工作树：`D:/tmp2/_b1_verify`（从 `b1-review` `d902f90` 干净检出，用于本次复核；未触碰第五轮主工作树）。
- 状态：**实现已存在；本次在干净基线重跑 B1 20 个专项脚本全部 exit 0；但真实图库副本端到端、真实旧库迁移、GUI 真窗口截图等仍未验证，故不标记为最终解决，待独立复核/补测。**

## 1. 已实现范围（代码证据）

- 新增：`app/core/db_safety.py`、`app/core/db_recovery.py`、`app/core/db_reconcile.py`、`app/core/ops_journal.py`。
- 修改：`app/db.py`（每连接 `PRAGMA foreign_keys=ON`、`maybe_backup` 秒级唯一命名/验证、`_migrate_assoc_tables` DB-008）、`app/main.py`（`startup_gate` 接入）、`app/ui/settings_page.py`（手动备份失败提示）。
- 对应关系：
  - `BT-DB-001`：T0 优先恢复标记 → T3 protect 备份 → T4 quick_check → T5 锁 → 对账/dirty → T10 normal 备份 → T11 才 SCHEMA/迁移/去重；C-B 14 状态持久化恢复；仅 NTFS 自动恢复；外键基线先落盘可重建。
  - `BT-DB-002`：备份文件名精确到秒，无覆盖落定。
  - `BT-DB-003`：手动备份失败设置页 `QMessageBox.warning`（自动失败不打扰）。
  - `BT-DB-004`：每个线程连接启用 `foreign_keys=ON`；启动 `foreign_key_check` 只报告、恢复时仅与备份基线比对。
  - `BT-DB-008`：`_migrate_assoc_tables` 按列/类型/NOT NULL/PK/UNIQUE/FK/默认值检查，缺表补建/缺列增量/异常表备份+legacy 重建/关键列缺失人工态；幂等。
  - `BT-DB-005`：B1 交付启动 quick_check、C-B 状态机与恢复报告数据；B6 手动完整 `integrity_check` 入口/报告界面/独立复核未做（部分实施）。

## 2. 本次复核实际执行（干净 B1 基线）

- 解释器：`C:\Python314\python.exe`（3.14.6；B1 专项脚本不依赖 Qt）。
- 执行方式：每个脚本使用独立临时工作目录 `D:/tmp2/_b1_verify_run/<script>`；实际命令与退出码已写入 raw 文件尾部。
- 结果：**20/20 脚本 `EXIT_CODE=0`，全部 RESULT PASS**（原始输出在 `docs/impl_41/B1/raw/*.txt`）：

| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_db_recovery_crash.py` | PASS | 0 | `raw/verify_db_recovery_crash.txt` |
| `verify_db_recovery_partial_archive.py` | PASS | 0 | `raw/verify_db_recovery_partial_archive.txt` |
| `verify_db_recovery_marker_fail.py` | PASS | 0 | `raw/verify_db_recovery_marker_fail.txt` |
| `verify_db_recovery_fk_history.py` | PASS | 0 | `raw/verify_db_recovery_fk_history.txt` |
| `verify_db_recovery_marker_durability.py` | PASS | 0 | `raw/verify_db_recovery_marker_durability.txt` |
| `verify_db_recovery_tmp_ownership.py` | PASS | 0 | `raw/verify_db_recovery_tmp_ownership.txt` |
| `verify_db_recovery_baseline_rebuild.py` | PASS | 0 | `raw/verify_db_recovery_baseline_rebuild.txt` |
| `verify_db_startup_gate.py` | PASS | 0 | `raw/verify_db_startup_gate.txt` |
| `verify_db_b1_misc.py` | PASS | 0 | `raw/verify_db_b1_misc.txt` |
| `verify_db_reconcile_convergence.py` | PASS | 0 | `raw/verify_db_reconcile_convergence.txt` |
| `verify_db_startup_backup.py` | PASS | 0 | `raw/verify_db_startup_backup.txt` |
| `verify_db_reconcile_audit.py` | PASS | 0 | `raw/verify_db_reconcile_audit.txt` |
| `verify_atomic_write.py` | PASS | 0 | `raw/verify_atomic_write.txt` |
| `verify_db_migration_db008.py` | PASS | 0 | `raw/verify_db_migration_db008.txt` |
| `verify_db_reconcile_file_safety.py` | PASS | 0 | `raw/verify_db_reconcile_file_safety.txt` |
| `verify_db_reconcile_journal_integrity.py` | PASS | 0 | `raw/verify_db_reconcile_journal_integrity.txt` |
| `verify_db_migration_db008_schema.py` | PASS | 0 | `raw/verify_db_migration_db008_schema.txt` |
| `verify_db_migration_backup_ownership.py` | PASS | 0 | `raw/verify_db_migration_backup_ownership.txt` |
| `verify_ops_journal_writer.py` | PASS | 0 | `raw/verify_ops_journal_writer.txt` |
| `verify_ops_journal_recovery.py` | PASS | 0 | `raw/verify_ops_journal_recovery.txt` |

- A 类前置测试 `P-1`～`P-6`、`P-8` 的通过记录在 `docs/prechecks/`（`public-main` `006d167`/`bd17f17`），本轮未重新执行；`P-7` 属 B3 前置需 B3 执行。
- 4 个既有回归（`verify_relink`/`verify_sidecar`/`verify_collections`/`verify_file_rating`）在 B1 第 4 轮 raw 已有记录；本轮未在干净 B1 基线重跑（后续 B2/B3 改动后已重跑部分，见对应报告）。

## 3. 未验证 / 不标记解决的事项

1. 真实 `Library` 端到端启动与真实图库副本迁移（本轮严格禁止操作真实图库；所有脚本用临时/合成目录）。
2. 真实旧库结构的 DB-008 迁移（仅合成夹具）。
3. GUI 真窗口截图验收（`_QtStartupUI` 对话框、设置页手动备份失败提示、DB-008 schema_attention 警告）。
4. v8 测试 F 真实双实例并发、v7 测试 4 完整场景；reconcile 成功分支全格。
5. F2 操作系统崩溃 / F3 断电未验证；FAT32/exFAT/SMB/ReFS 未验证。
6. 5 万张真实规模备份耗时/空间复测（沿用 P-8 合成基线）。
7. `P-7`（B3 前置）尚未执行。
8. `BT-DB-005` 的 B6 手动 `integrity_check` 入口/报告界面/独立复核未开始。
9. B1 第 1–4 轮实现仍待独立复核确认；本报告仅记录本次复核实际跑通 20 个专项脚本，不将历史测试记录冒充本次验收，也不将未验证项写成通过。

## 4. lead 整合期补充（2026-12-16）

- B3 前置 `P-7` 已在集成分支实跑通过：`tools/precheck/p7_lastrowid.py` → PASS，原始输出 `docs/impl_41/B3/raw_lead/p7_lastrowid.txt`。
- B1 20 个专项脚本在合并 B2–B6 后的全量回归中再次实际执行：`verify_db_recovery_marker_durability` 延长超时后 PASS（316.5s）；`verify_db_recovery_marker_fail` 在与 RC 构建并发的高负载下 I(7) P-3 崩溃注入出现 6 个失败格，随后在无并发负载下重跑结果见 `docs/impl_41/FINAL_DELIVERY_REPORT.md` 与 `docs/impl_41/B6/raw/full_regression/rerun_*`。
- 本报告 §3 所列真实图库副本、F2/F3、非 NTFS、真实 5 万张等未验证项仍保持未验证，不据此把 B1 标记为最终验收通过。
