# B1 第五轮 R1 / R2 / C1 整改报告（2026-12-17）

## 1. 范围与分支

- 审查基准：`review/b1-db-safety-round5` = `6000fdc3cfa41bebb54c196d50e5a6f8bdaaea65`
- 基准父提交：`430c192337c7961bd8ba1ad316e6db27b2d3eda9`
- 整改分支：`review/b1-db-safety-round5-fix`（未合并 main，未正式发布，未操作真实照片库）
- 提交一（R1/R2 + 本轮新增 3 处 i18n + 专项测试）：
  - 完整 SHA：`95464c119d0be08e25208275ba819ba8ad97cdf5`
  - 父提交：`6000fdc3cfa41bebb54c196d50e5a6f8bdaaea65`
- 提交二（清理父提交已有 98 处历史裸中文 + 归属清单 + 回归原始证据 + 本报告；含使 CI 静态门禁通过的最小既有误报修复）：
  - 完整 SHA：由最终交付说明给出（本文件随提交二提交）

## 2. 提交一文件变更清单（`95464c119d0be08e25208275ba819ba8ad97cdf5`）

| 文件 | 变更 |
|---|---|
| `app/core/exporter.py` | R1：重命名改为完整计划单 journal 协调（全计划预检→预持久化 src_identity 与计划→全计划阶段一 src→tmp→全计划阶段二 tmp→dst→返回文件阶段结果）；保留复制导出的 200 文件分批与无 lib/root 兼容路径；保留 hash/身份/无覆盖/失败不猜约束；取消仅在重命名文件阶段开始前允许。R2：新增 `apply_rename_to_db_detailed()`，保留整数 `apply_rename_to_db()` 兼容包装；严格区分文件改名成功 / DB 实际更新 / journal 终态并返回失败或待恢复明细。 |
| `app/core/db_reconcile.py` | R1：B1 恢复按「阶段一未解决不进入阶段二」顺序执行（阶段一 tmp 身份归属校验/补做；阶段二全部文件落定后再统一批量更新 DB；无法证明身份/归属 fail-closed needs_user 并保留文件与日志）。C1：修复 `6000fdc` 本轮新增 3 处裸中文（`entry 需人工处理…` 两处 `#%s`、一处 `%s`），`t()` 双语化。 |
| `app/ui/export_dialog.py` | R1/R2：`_ExportWorker` 重命名整计划单次调用；新增结构化 `summary(dict)` 信号与 `file_ops_started` 信号，保留四参数 `done` 兼容；进入文件阶段后忽略普通取消、取消按钮禁用并更新文案；`ExportDialog` 分别显示完整成功/文件失败/DB 待恢复/日志待恢复及原因；任何失败或待恢复不显示普通全部成功、不自动打开文件夹。 |
| `tools/verify_round5_rename_fix.py` | 新增 R1/R2 核心故障注入与 B1 恢复专项测试（64 断言/检查项）。 |
| `tools/verify_round5_export_ui.py` | 新增真实 Qt 平台 Worker/ExportDialog 专项测试（14 检查项，含 UI-2D 文件操作失败场景）。 |

## 3. 提交二文件变更清单（随本报告提交）

| 文件 | 变更 |
|---|---|
| `app/core/db_reconcile.py` | 18 处父提交历史裸中文 `t(zh,en)` 双语化（逻辑不变）。 |
| `app/core/db_recovery.py` | 61 处父提交历史裸中文 `t(zh,en)` 双语化（逻辑不变）。 |
| `app/core/db_safety.py` | 1 处父提交历史裸中文 `t(zh,en)` 双语化（逻辑不变）。 |
| `app/main.py` | 18 处父提交历史裸中文 `t(zh,en)` 双语化（逻辑不变）。 |
| `tools/check_secrets.py` | 最小既有误报修复：忽略 SQL `WHERE/AND key='...'` 列名比较（与上游 `0c5353f` 同改法），使 `check_secrets --tracked-only` 可通过 CI 静态门禁；未放宽任何密钥模式。 |
| `docs/b1/B1-round5-i18n-98-list-2026-12-17.md` | 98 处历史 + 3 处本轮新增的逐项归属、中英文对照与处理方式清单。 |
| `docs/b1/round5-fix-evidence/raw/*` | 专项/回归/静态检查原始输出、C1 基数与归属原始输出、重跑说明。 |
| `docs/b1/B1-round5-fix-report-2026-12-17.md` | 本报告。 |

## 4. R1 验证结果（原始输出：`docs/b1/round5-fix-evidence/raw/verify_round5_rename_fix.txt`）

命令：`python -X utf8 tools/verify_round5_rename_fix.py <隔离临时目录>`
结果：**`R5_FIX SUMMARY: 64 passed, 0 failed` / `R5_FIX RESULT: PASS`**（EXIT_CODE=0）

覆盖项与对应测试标签：

- 201+ 文件跨批次循环改名：`R1-cycle205`（205 个 JPG 循环 + `f000.ARW` 成对 RAW/JPG 无 `photo_id` 条目，共 206 ops，单 journal，全部落定/DB/配对/日志清理一致；6 通过）、`R1-cycle`（2 通过）。
- 目标被另一批次的源占用：`R1-target-later-source`（202 个文件循环，5 通过）。
- 阶段一部分失败（已移到 tmp 后身份记录失败）：`R1-phase1-fail`（7 通过，日志保留、tmp 保留、内容/身份不变，DB 不报告成功，B1 恢复完成且重复恢复幂等）。
- 阶段一 rename 前失败（不覆盖、源保留）：`R1-phase1-pre-fail`（5 通过）。
- 阶段二部分失败：`R1-phase2-fail`（8 文件循环 + RAW 配对，6 通过；tmp 保留，B1 恢复后文件/RAW 配对/DB 一致）。
- 真实进程中断（`os._exit(77)`）后 B1 恢复：`R1-crash-phase1`（6 通过，阶段一 3 条 tmp_identity 落盘后中断）、`R1-crash-phase2`（6 通过，阶段二 2 条落定后中断），均恢复完整且重复恢复幂等。
- 无 `photo_id` 与 RAW/JPG 配对兼容：`R1-cycle205`、`R1-phase2-fail` 等场景内含配对条目；`R2-journal-*` 中亦含配对条目。

## 5. R2 验证结果（核心原始输出见上；UI 原始输出：`docs/b1/round5-fix-evidence/raw/verify_round5_export_ui.txt`）

### 5.1 结构化结果与 DB/journal 失败不伪装成功（核心测试）

- DB 缺行：`R2-missing-row`（2 通过：明确 `stage=db` 失败、path 不变、journal 保留、不全成功）。
- DB 文件 hash 不匹配：`R2-hash-mismatch`（1 通过）。
- 旧 path 不匹配：`R2-oldpath-mismatch`（1 通过：事务回滚、`db_updated=0`、不覆盖旧值、日志保留）。
- DB 事务失败（SQLite trigger 注入最终 UPDATE 失败）：`R2-tx-rollback`（4 通过：全批 rollback `db_updated=0`、journal 保留；B1 恢复后 DB 指向新名、重复恢复幂等）。
- 文件成功/DB 成功/journal 保存失败分别报告：
  - `R2-journal-save`（3 通过：DB 已提交但 detailed 不报告完整成功，journal 保留，B1 恢复幂等）；
  - `R2-journal-finish`（3 通过）；
  - `R2-journal-delete`（3 通过）。
- journal 上下文缺失 fail-closed、旧整数 API/无 journal 兼容：
  - `R2-context-missing`（3 通过：不更新 DB、不报告成功、原 journal 保留）；
  - `R2-legacy-int-api`（1 通过）。
- 重复恢复幂等：各 B1 恢复场景均断言第二次 `reconcile_ops_journal` `processed=0` / `converged=True`。

### 5.2 真实 Qt 平台 Worker/UI 验证（非 offscreen）

命令：`python -X utf8 tools/verify_round5_export_ui.py`（真实 Qt 平台）
结果：**14 项全部 PASS / `R5_UI RESULT: PASS`**（EXIT_CODE=0）

- UI-1（6 项）：rename 对完整计划只调用一次 `execute_plan`（201 ops 不拆 200 批）；四参 `done` 信号兼容；结构化 summary 计数正确；磁盘/DB 一致且无日志残留；文件阶段开始前取消成功（cancelled=True、文件未动、无日志）；文件阶段开始后取消被忽略、计划完成。
- UI-2A（3 项）：真实 `ExportDialog` 文件操作中进度条可见/范围正确、取消按钮禁用；完成后进度收起、取消按钮恢复；全部成功才自动打开文件夹。
- UI-2B（2 项）：DB 缺行时 UI 警告标题「重命名未完成」，显示「DB 待恢复 1」及原因「photo row missing」，不打开文件夹；summary/磁盘/DB/journal 四方一致（部分成功 1、DB 待恢复 1）。
- UI-2C（1 项）：DB 已提交但 journal 保存失败→显示「日志待恢复 1」及原因，不打开文件夹，summary 不全成功且 journal 保留。
- UI-2D（2 项）：文件操作失败（阶段二目标被外部文件占用）→显示「文件操作失败 1 个」及「destination exists」原因，不打开文件夹；summary/磁盘/DB/journal 四方一致（`file_done=1`、`file_failed=1`、`pending_recovery=1`、journal 状态 `done/tmp_renamed` 保留，外部目标未动）。

## 6. C1 清理与归属（98 / 3 处）

- 父提交 `430c192` 已有裸中文 **98 处**：`app/core/db_recovery.py` 61、`app/core/db_reconcile.py` 18、`app/main.py` 18、`app/core/db_safety.py` 1（原始输出：`c1_parent_430c192_i18n.txt`，末尾 `I18N_STATIC 98 处待处理`）。
- 基准提交 `6000fdc` 全树 **101 处** = 父提交已有 98 + 本轮 `6000fdc` 新增 **3 处**（全部在 `app/core/db_reconcile.py` 650/679/697：`entry 需人工处理（%s #%s）：%s` ×2、`entry 需人工处理（%s）：%s` ×1；原始输出：`c1_round5_6000fdc_i18n.txt` 末尾 `I18N_STATIC 101 处待处理`）。
- 提交一 `95464c1`：修复新增 3 处为 `t(zh,en)`；此时树内仍为父提交历史 98 处（原始输出：`c1_commit1_95464c1_i18n.txt`，末尾 `I18N_STATIC 98 处待处理`）。
- 提交二：清理 98 处历史裸中文为 `t(zh,en)` 双语（保留原中文分支，默认中文文案不变；未批量使用 `# i18n:ok`）；逐项清单见 `docs/b1/B1-round5-i18n-98-list-2026-12-17.md`（98 行历史表 + 3 行新增表，含中文/English/处理方式）。
- 最终本地检查：`I18N_STATIC CLEAN`（EXIT_CODE=0）；`check_secrets --tracked-only` `SECRET_HITS=0`、全仓 `SECRET_HITS=0`（原始输出：`static_checks_final.txt`）；`verify_i18n.py` 通过（`ALL PASS`）。
- 说明：`tools/check_secrets.py` 对 SQL `WHERE key='sidecar_dirty_json'` 的 2 处误报是父提交已有问题；提交二采用上游 `0c5353f` 相同的最小 SQL 列名判定修复，使 CI 静态门禁可通过，未关闭/弱化 i18n 或 secrets 门禁。

## 7. 相关回归结果

原始输出均在 `docs/b1/round5-fix-evidence/raw/`；首轮汇总见 `summary.json`（保留首轮原始失败记录），重跑/环境差异说明见 `summary_reruns.json`。

| 脚本 | 结果 | 原始文件 / 备注 |
|---|---|---|
| `verify_round5_rename_fix.py` | PASS（64/0） | `verify_round5_rename_fix.txt` |
| `verify_round5_export_ui.py` | PASS（14 项） | `verify_round5_export_ui.txt`（提交一更新 UI-2D 后复跑） |
| `verify_export_business_journal.py` | PASS（X1–X10，22/0） | `verify_export_business_journal.txt` |
| `verify_import_business_journal.py` | PASS | `verify_import_business_journal.txt` |
| `verify_export.py` | PASS（ALL PASS） | `verify_export.txt` |
| `verify_ops_journal_recovery.py` | PASS | `verify_ops_journal_recovery.txt` |
| `verify_ops_journal_writer.py` | PASS | `verify_ops_journal_writer.txt` |
| `verify_db_reconcile_convergence.py` | PASS | `verify_db_reconcile_convergence.txt` |
| `verify_db_reconcile_journal_integrity.py` | PASS | `verify_db_reconcile_journal_integrity.txt` |
| `verify_db_reconcile_audit.py` | PASS | `verify_db_reconcile_audit.txt` |
| `verify_db_reconcile_file_safety.py` | PASS | `verify_db_reconcile_file_safety.txt` |
| `verify_db_startup_gate.py` | PASS | `verify_db_startup_gate.txt` |
| `verify_db_recovery_partial_archive.py` | PASS | `verify_db_recovery_partial_archive.txt` |
| `verify_db_recovery_fk_history.py` | PASS | `verify_db_recovery_fk_history.txt` |
| `verify_db_recovery_tmp_ownership.py` | PASS | `verify_db_recovery_tmp_ownership.txt` |
| `verify_db_recovery_baseline_rebuild.py` | PASS | `verify_db_recovery_baseline_rebuild.txt` |
| `verify_db_recovery_marker_durability.py` | PASS | `verify_db_recovery_marker_durability.txt` |
| `verify_db_recovery_marker_fail.py` | 首轮 FAIL（环境，非代码）；系统 Python 复跑 PASS（44/0） | 首轮：`verify_db_recovery_marker_fail.txt`（venv launcher 下 P-3 6 failing cells）；复跑：`verify_db_recovery_marker_fail_system_python.txt`（系统 Python `C:/Python314/python.exe`，P-3 PASS 0 failing cells） |
| `verify_db_startup_backup.py` | PASS | `verify_db_startup_backup.txt` |
| `verify_atomic_write.py` | PASS | `verify_atomic_write.txt` |
| `verify_db_b1_misc.py` | PASS | `verify_db_b1_misc.txt` |
| `verify_db_migration_backup_ownership.py` | PASS | `verify_db_migration_backup_ownership.txt` |
| `verify_db_migration_db008.py` | PASS | `verify_db_migration_db008.txt` |
| `verify_db_migration_db008_schema.py` | PASS | `verify_db_migration_db008_schema.txt` |
| `verify_import_enh.py` | PASS（ALL PASS，含 i18n 内嵌检查） | `verify_import_enh.txt` |
| `verify_i18n.py` | 首轮 FAIL（缺少 gitignored 测试夹具）；补夹具后 PASS（ALL PASS） | 首轮：`verify_i18n_first_missing_fixture_fail.txt`（缺 `data/test_images/Anas_platyrhynchos.jpg`）；复跑：`verify_i18n.txt`（从开发仓库只读复制 ignored 的 `data/test_images`、`assets/models` 两个模型、`assets/map`，未写入追踪文件） |

静态检查（`static_checks_final.txt`）：`compileall` EXIT 0；`check_undef_names` `UNDEF_CANDIDATES=0`；`check_dead_code` `DEAD_BLOCKS=0`；`check_i18n_static` `I18N_STATIC CLEAN`；`check_secrets --tracked-only` `SECRET_HITS=0 FILES=394`；全仓 `SECRET_HITS=0 FILES=428`。

## 8. GitHub Actions CI

推送独立整改分支后由 GitHub Actions 给出；最终结果与运行链接见交付回复（本报告随提交二提交，不预写运行结果）。

## 9. 未覆盖的真实环境风险与边界

- 全部测试在隔离临时目录/临时库运行，未操作用户真实库，也未在真实照片库上执行 200+ 文件改名；进程中断由 `os._exit` 子进程模拟与故障注入覆盖，未验证断电/操作系统崩溃级场景。
- 未在真实网络盘/同步盘/杀毒软件占用/被其他程序锁文件的 Windows 环境下验证重命名失败后的现场恢复；现有逻辑保留文件与 journal、由 B1 fail-closed/人工处理，但真实环境需后续真机构建验证。
- UI 验证为真实 Qt 平台自动化（非 offscreen），未提供人工截图/多缩放/浅深主题逐项目视验收。
- `verify_db_recovery_marker_fail.py` 的 P-3 崩溃注入受环境限制须使用系统 Python（本报告已保留首轮 venv 失败与系统 Python 复跑通过两份原始输出）。
- 本次仅实施 R1/R2/C1 整改，未合并 main、未创建正式 Release、未做独立审查验收结论；后续以独立复核为准。
