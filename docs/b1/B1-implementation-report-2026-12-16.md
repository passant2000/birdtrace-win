# B1 实施报告（数据安全底座）

- 日期：2026-12-16
- 依据：`docs/执行规格-41轮审查整改-2026-12-15.md` V12（唯一实施依据）
- 阶段：B1 源码实施（第二阶段第一步之后的 B1）。**未开始 B2–B6；未合并 main。**
- 基线：`dev-0.8.0` HEAD `d3a64c8ded237af18c281e04e312d5821ebdff81`（1.0.0-test13）
- 实施分支：`b1-db-safety`（从 `dev-0.8.0` 切出；同时保留 `backup-pre-b1` @ d3a64c8）
- **第二轮整改（2026-12-16）**：源码审查阻断项（P0 对账收敛、只读源备份、RecoveryDB
  权限、原子写 tmp 归属、DB-008 异常表）修复记录、更新后的测试结果与未验证项见
  `docs/b1/B1-round2-fix-report-2026-12-16.md`；其中 §4 DB-008 迁移行为与 §5/§7
  的 verify_relink 结论以第二轮报告为准。

## 1. 实施前保护记录

| 项 | 结果 |
|---|---|
| 起始分支 / HEAD | `dev-0.8.0` / `d3a64c8ded237af18c281e04e312d5821ebdff81`（工作树干净，仅未追踪规格书） |
| 独立实施分支 | `b1-db-safety`（不直接在 main 上试验） |
| 源码备份 | `D:\tmp2\_b1_pre_backup\src_before\`（`app/main.py`、`app/db.py`、`app/ui/settings_page.py` 修改前副本）+ 分支 `backup-pre-b1` @ d3a64c8 |
| 真实图库备份 | `C:\Users\zhaohp2116\Documents\BirdTraceWin` 整目录复制到 `D:\tmp2\_b1_pre_backup\library_backup_20261216`（336 MB，含 catalog.db/-wal/-shm、backups/、thumbnails/ 等）；**原件全程未改** |
| 真实图库结构记录 | 对**备份副本**只读检查（`D:\tmp2\_b1_pre_backup\db_record_before.txt`）：catalog.db 2,723,840 B；SQLite 3.50.4；quick_check ok；journal_mode=wal；schema_version 44；外键异常 0 行；索引 17 个 / 触发器 0；表 14（含视图 v_records）；行数：photos 760、exif 760、records 756、species 11171、batches 7、settings 15、spots 6、tags 1、photo_tags 1、collections 0、collection_photos 0、quarantine 0 |
| 迁移前检查 | B1 基础 SCHEMA 不变；DB-008 含关联表条件性增量迁移（见 §4 与第二轮报告）；**未在真实图库或备份副本上执行 `_migrate`/任何 SQL 写** |

## 2. B1 实现清单（对应任务书 §一 的 10 项）

| 任务书项 | 实现位置 | 说明 |
|---|---|---|
| 1 数据库启动顺序与安全保护 | `app/core/db_recovery.py` `startup_gate()`（T0–T14）；`app/main.py` 接入（QApplication 后、Library 前） | 先恢复标记 → protect 备份 → quick_check → C-B 流程 → 取锁 → 锁内重读 → 对账/dirty → normal 备份 → Library(首次 DDL) → Sidecar flush → fk 报告 → 删 forced_exit 标记 |
| 2 原始保护备份与正常安全备份 | `app/core/db_safety.py` `make_startup_safety_backup()`（kind=protect/normal）、`prune_normal_backups`、`prune_protect_backups`；`app/db.py` `maybe_backup()`（改：秒级命名 + 复用同一验证逻辑 + 不覆盖） | 独立连接 + Backup API + `.part` + quick_check 验证 + `os.replace` 落定；normal 保留 7、protect 最多 3（仅成功启动后清理） |
| 3 数据库损坏检测及 C-B 恢复流程 | `app/core/db_recovery.py` `_classify_db_readonly()`（C-0 三态 ok/corrupt/unknown）、`_cb_flow()`（T4b 锁外 → 对话框 → T5 锁 → T5b 二次检查 → 基线+planned → 状态机）；`startup_gate` 流程 C（C-A/C-B/C-C） | C-A 原库健康不恢复；C-B 用户确认后锁内恢复；C-C 无法判定不恢复、不允许绕过；仅 NTFS 本地盘自动放行 |
| 4 `.db_recovery.json` 持久化恢复状态机 | `app/core/db_recovery.py`：`read_marker/write_marker_new/persist_update`、`_advance()`（14 状态 + G1–G20 + G9a）、`_rollback()`（四态判定）、`_drive()`（needs_user/rollback_failed 的重新检查/重试回退） | 独立于 catalog.db；先记后做；`copying_backup` 两个持久化里程碑（tmp_identity null → 已记）；`completed` 删标记；残留 R-a/R-b/R-c/R-d（`db_safety.scan_startup_residues`） |
| 5 `.birdtrace.lock` 跨进程互斥及锁内二次检查 | `app/core/db_safety.py` `LibraryLock`（msvcrt 第 0 字节，等待 ≤10s）；`_cb_flow` T5b 重读文件组+候选比对、`startup_gate` T5 后锁内重读 M 与残留 | 取锁失败不写库/不动文件/不删标记；T0 快照过时竞态用「取锁后锁内重读 M」解决 |
| 6 WAL/SHM 文件组的安全存档与恢复 | `_advance` 的 `archiving_db → archiving_wal → archiving_shm → archived`、`_rollback` 三件回退、`shm_absent` 特例；`archive_paths()`/`restore_failed_paths()` | 成套存档 `catalog.corrupt-<rid>.db/-wal/-shm`；WAL 含数据不猜；SHM 只比存在性；回退改名不删除 |
| 7 恢复模式下受限数据库访问与操作对账 | `app/core/db_reconcile.py`：`RecoveryDB`（最小列集只读 + 带旧值条件 UPDATE + 受限 INSERT 仅 photos，不写 id/不 INSERT OR REPLACE/不 DELETE/不 SCHEMA）+ `reconcile_ops_journal()`（按 §3.2.3-M 矩阵）；`read_sidecar_dirty/flush_sidecar_dirty`（T8 保留、T12 flush）；`compare_post_migration_fk`（T13 复比） | 旧库缺最小列集 → `RestrictedLayerUnavailable` → 停受限状态 T10'（不迁移）；日志损坏 → 改名留证 + needs_user |
| 8 恢复临时文件 T 独占创建与身份核验 | `app/core/db_recovery.py` `_advance` 的 `copying_backup`/`backup_tmp_ready`；`db_safety.current_identity/identity_matches/_identity_from_stat` | `os.open(..., O_CREAT|O_EXCL|O_WRONLY|O_BINARY)`；`os.fstat` 取卷序列号+file index(可读时含 created_ns) 写 `M.tmp_identity`；删/改名/落定前核身份；缺失/读不到/不匹配 → needs_user；G9a 不猜归属；A1/A2 子时点 |
| 9 外键基线文件的持久化、验证和重建 | `app/core/db_safety.py`：`fk_rows/fk_summary/write_baseline_file/read_baseline_file_check/rebuild_baseline_from_backup/check_or_rebuild_baseline/write_recovery_report` | 基线**先于** `planned` 落定（tmp+flush+fsync+校验+无覆盖 rename）；缺失/损坏/不一致 → 从 `B` 重算并逐项比对 `M.fk_baseline`，一致才 `os.replace` 重建，否则 needs_user（`baseline_unverifiable`）；历史孤立记录保留、不因外键结果回滚；报告写失败不删任何数据/现场 |
| 10 B1 自动化验证脚本 | `tools/verify_db_recovery_crash.py`(G) / `partial_archive.py`(H) / `marker_fail.py`(I) / `fk_history.py`(K) / `marker_durability.py`(L) / `tmp_ownership.py`(M) / `baseline_rebuild.py`(N) / `verify_db_startup_gate.py` / `verify_db_b1_misc.py` + `_db_recovery_testkit.py`、`_db_recovery_child_crash.py` | 每项独立脚本、逐条 PASS/FAIL、退出码 0/1 |

### 改动/新增文件

修改（3 个业务文件，diff 已保持原 CRLF 行尾）：
- `app/db.py`：`conn` 每连接 `PRAGMA foreign_keys=ON`（DB-004）；`maybe_backup()` 秒级命名 + 复用 `make_startup_safety_backup` 验证逻辑（DB-002/003）；`_migrate` 改调 `_migrate_assoc_tables()`（DB-008：tags/photo_tags、collections/collection_photos 各自分别检查、缺表补建、缺列补列、异常结构改名留证重建、幂等）
- `app/main.py`：`_QtStartupUI`（StartupUI 的 Qt 对话框适配：blocked_action 重试/退出、choose_backup 候选选择确认）；Library 构造前调用 `startup_gate(root, ui=_QtStartupUI())`，blocked 则 `sys.exit(1)`
- `app/ui/settings_page.py`：`_backup_now` 失败时 `QMessageBox.warning`（DB-003）

新增：
- `app/core/db_safety.py`（原语：卷/身份/SHA-256/原子落定/锁/启动备份/外键基线与报告/残留扫描）
- `app/core/db_recovery.py`（状态机、C-B 流程、启动门 T0–T14）
- `app/core/db_reconcile.py`（recovery-mode 受限层、ops_journal 对账、sidecar dirty、T13 复比）
- `tools/_db_recovery_testkit.py`、`tools/_db_recovery_child_crash.py`
- 9 个 verify 脚本（见 §5）
- `tools/precheck/p3_atomic_replace_crash.py`、`tools/precheck/_common.py`（从 public-main 的既有前置测试原样带入，供 I(7) 复跑，sha 一致）
- `docs/b1/raw/*.txt`（9 份原始执行输出）
- `docs/b1/B1-implementation-report-2026-12-16.md`（本报告）

## 3. 关键机制与 V12 条款对应

- §3.1：`make_startup_safety_backup`（T3/T10，独立连接、Backup API、`.part`、quick_check、`os.replace`）；流程 C 三态；protect 3 份/normal 7 份；`maybe_backup` 保留为 24h 滚动备份；`t3/t10` 均在锁外/锁内按 V12 时序（T3 取锁前只读源；T10 锁内、对账后、T11 前）。
- §3.8.1 T 表：`startup_gate` 按 T0→T14 实现（含 T4b/T5b、T5' 取锁失败态、T11' 新库流程、T10' 受限态）。
- §3.8.2 最小权限：`RecoveryDB` 只读最小列集 `photos(id,path,file_hash,size,mtime,width,height,batch_id,raw_path,missing)`、`batches`、`settings`；U 全部带旧值条件；I 仅 photos 最小列、不写 id、不用 `INSERT OR REPLACE`、不 DELETE/SCHEMA；不构造 Library、不调 `_migrate`/`export_folder` 于 T11 前（T12 才 flush）。
- §3.8.4-A/B：14 状态、`seq` 每次 +1、先记后做、`copying_backup` #1/#2、`completed` 删标记（重试 ≤5，失败 blocked 不进普通流程）。
- §3.8.4-C/D：T0 先读标记 + 残留扫描 R-a/R-b/R-c/R-d；状态机 `_advance` 实现 G1–G20 + G9a 全部判定；滚动记录 `results`/`rollback_steps`。
- §3.8.4-E：回滚四态判定；D/W/S 存档回原名；新库/半截 tmp 改名 `catalog.restore-failed-*` 留证；`tmp_unverified` → needs_user；回退失败 `rollback_failed` 保留全部现场。
- §3.8.4-F：T 独占创建、`fstat` 身份、`tmp_identity` 进 M、身份唯一依据、G10/G13/G12/回退先核身份、G9a 不猜归属。
- §3.8.5：`quick_check` 是结构门槛；`foreign_key_check` 只与备份基线比对并报告；基线文件先于 planned；规则 2a 重建（从 B 重算，逐项一致才 os.replace）；报告规则 5（写失败不删数据/现场，重试 ≤3，completed 后 G17 补写）；规则 10 派生文件非单点依赖。
- §3.8.6：F1 进程崩溃模型下写入四阶段（Python 缓冲区 → flush → fsync → rename/replace），P-3/L-1 实测；F2/F3 未验证、不外推；D1 残留检测、D2 仅 NTFS 放行；F/G 版本化切换条件与细则**未触发**（P-3 通过，单文件方案继续）。

## 4. 数据库迁移说明及前后检查结果

- **B1 未改动基础 SCHEMA**：`SCHEMA`、`records`、`v_records` 结构不变；未新增
  PhotoSpecies/Sighting；未删字段/表；识别管线未触碰。
- **DB-008（第二轮整改后）**：`_migrate` 调用 `_migrate_assoc_tables()` 对
  `tags`/`photo_tags`、`collections`/`collection_photos` 逐表检查并做**条件性增量
  修复**：
  1. 任何修改前先整库备份到 `<库>/backups/catalog-pre-migration-*.db`（Backup API
     → `.part` → quick_check → 无覆盖 rename）；
  2. 缺表 → 按标准 DDL 补建；缺可补列 → `ALTER TABLE ADD COLUMN`（若有数据且默认值
     为非常量表达式触发 SQLite 限制 → 按标准结构重建，旧表 legacy 留证、旧行拷回、
     新列取默认值）；
  3. 异常主键/异常约束但关键列齐全 → 旧表改名 `*__legacy_<ts>` 留证（不删除旧表
     数据；改名时 `foreign_keys=OFF` + `legacy_alter_table=ON` 以免改写子表
     REFERENCES），按标准 DDL 建新表并逐行拷回；冲突/孤儿行跳过并留 legacy +
     登记 `schema_attention` / `_needs_attention_schema.json`，新表数据仍可访问；
  4. 缺关键列（无法无损重建）→ 不改原表、不建空表、不删数据，仅登记人工处理状态
     （`main.py` 启动后弹窗告知）；
  5. 无异常无修改不备份；幂等。
- **真实图库未执行任何迁移或 SQL 写**：真实图库只做了整目录复制备份与对副本的
  只读检查（结果见 §1）。所有测试（含 DB-008）全部在临时目录合成库上进行，无
  故障注入/破坏性验证触及真实图库或副本。
- 迁移前后检查：`verify_db_migration_db008.py`（34 断言 PASS，exit 0）逐场景验证
  备份为迁移前状态且 quick_check ok、旧数据保留/可访问、legacy 保留（冲突行不删）、
  manual 状态原表未动、幂等重开无新备份。
- 回滚方案：DB-008 实际遇到迁移问题时可从对应
  `backups/catalog-pre-migration-*.db` 整库恢复；旧表仍在 legacy 保留；代码回滚为
  回退对应 commit（第一轮 `c6174fd` 保留）。

## 5. 自动化验证结果

所有脚本用系统 Python 3.14.6（Windows 11 10.0.26200.8655，NTFS 本地盘 D:）运行；原始输出在 `docs/b1/raw/`。**退出码 0 = PASS。**

| 脚本 | 对应 | 结果 | 原始输出 |
|---|---|---|---|
| `tools/verify_db_recovery_crash.py` | **G**（G1–G20 + G9a） | PASS — 229 断言，0 失败 | `docs/b1/raw/verify_db_recovery_crash.txt` |
| `tools/verify_db_recovery_partial_archive.py` | **H**（部分存档 3 组 + G3 布局） | PASS — 34 断言，0 失败 | `docs/b1/raw/verify_db_recovery_partial_archive.txt` |
| `tools/verify_db_recovery_marker_fail.py` | **I**（(1)–(5) 标记前置失败 + (6) 状态更新失败 + (7) P-3 复跑） | PASS — 44 断言，0 失败 | `docs/b1/raw/verify_db_recovery_marker_fail.txt` |
| `tools/verify_db_recovery_fk_history.py` | **K**（历史孤立外键 + 变异钩子 + 候选 + SQL 审计） | PASS — 17 断言，0 失败 | `docs/b1/raw/verify_db_recovery_fk_history.txt` |
| `tools/verify_db_recovery_marker_durability.py` | **L**（L-1 F1 16 格 ×100；L-2/L-3 未验证行） | PASS — 16 格 0 失败（254.5s） | `docs/b1/raw/verify_db_recovery_marker_durability.txt` |
| `tools/verify_db_recovery_tmp_ownership.py` | **M**（M1–M10） | PASS — 21 断言，0 失败 | `docs/b1/raw/verify_db_recovery_tmp_ownership.txt` |
| `tools/verify_db_recovery_baseline_rebuild.py` | **N**（N1–N9） | PASS — 49 断言，0 失败 | `docs/b1/raw/verify_db_recovery_baseline_rebuild.txt` |
| `tools/verify_db_startup_gate.py` | 启动门：v6 三态/等待、v7 1–3/5、v8 A 的 B1 部分、reconcile 幂等 | PASS — 22 断言，0 失败 | `docs/b1/raw/verify_db_startup_gate.txt` |
| `tools/verify_db_b1_misc.py` | DB-004、DB-002、DB-003、DB-008（第二轮起为 11 断言烟测） | PASS — 11 断言，0 失败 | `docs/b1/raw/verify_db_b1_misc.txt` |

第二轮更新：全部验证已重跑，结果见 `docs/b1/B1-round2-fix-report-2026-12-16.md` §2
（G/H/I/K/L/M/N/startup_gate/misc 结果见该报告；新增 5 个验证脚本：convergence /
startup_backup / reconcile_audit / atomic_write / migration_db008，全部 exit 0）。
`verify_db_b1_misc.py` 现为 11 断言（DB-008 异常结构专项移至 `verify_db_migration_db008.py`）。
静态扫描（第二轮复跑）：`check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=115`；
`check_dead_code.py` → `DEAD_BLOCKS=0 FILES=285`。既有回归（.venv python，真实平台）：
`verify_sidecar.py`、`verify_collections.py`、`verify_file_rating.py` 均 ALL PASS；
`verify_relink.py` 夹具已按第二轮要求补 `lib.fill_species()` 后复跑 **VERDICT: ALL PASS**
（未删除/未弱化外键约束）。

### G（C-B 逐阶段崩溃注入）要点

- 20 个注入点 G1–G20 + G9a：构造该点真实磁盘布局（原件/存档/备份/tmp/基线/报告）+ 对应 `M`，子进程 `os._exit` 模拟崩溃后调用 `recover_on_startup` 断言。
- 主路径 G1–G17（含 G7b shm_absent、G13b D+T 并存、G9a 用户移走 T 后 retry）：最终 `completed`，`D` sha == 备份 sha、`quick_check` ok、标记删除、恢复报告写入、基线保留、存档保留、备份未被改。
- 回退 G18–G20：`rolled_back`，原件 D/W/S 逐字节恢复、存档消失、`catalog.restore-failed-<rid>.db` 留证、标记删除（G19 中途态续跑）。
- 非崩溃两行：`needs_user` / `rollback_failed` 无自动动作、原件与标记不动。
- G9a：needs_user 原因 `tmp_identity_unrecorded`、T 字节不变；用户移走 T 后重试完成。

### H（部分存档）要点

三组布局：(a) 只存档 DB（G3/G4）、(b) DB+WAL 已存档（G6/G7）、(c) 三件已存档未复制（G8）；外加 G3 布局。断言：不判新库（最终 D == 备份而非空库）、原件内容按存档保留一个不丢、无覆盖、`catalog.restoring-*` 不残留、`-wal/-shm` 存档存在未被当孤立文件删除、最终 `completed`。

### I（标记写入失败 / 持久化边界）要点

- (1)–(5) 在 `_cb_flow` 的 T5b 基线文件写入点注入：只读目录（真实 icacls ACL）、ENOSPC、write 半截 + EIO、fsync EIO、os.rename EIO。全部：流程 blocked、错误提示（`cb_baseline_write_failed`，message 非空）、无 `planned` 标记、无正式基线文件、D/W 不变（SHM 仅比对存在性，注：只读 quick_check 会改 SHM — P-4 实测行为）、无 `catalog.corrupt-*`/`restoring-*`、备份不变、失败 tmp 被清理；下次启动 T0 读不到标记 → 回普通流程（`no_marker`）。
- (6) 恢复中途状态更新失败（os.replace 首次抛 ENOSPC）：立即停止（blocked/marker_write_failed）——不前进、不回滚；现场停在失败点；再次启动：archived 情形继续完成；`T→D` 已落定未持久化（时机 B）情形按 G13 补记 → completed 且不重复复制。
- (7) 复跑 `tools/precheck/p3_atomic_replace_crash.py`（100 次/时点，同 P-3 原语）：PASS；输出声明「F1 = 进程崩溃模型，仅此；F2/F3 未测试」。**只证明 F1，不外推。**

### K（历史外键孤立记录）要点

- 旧库 L：5 行正常 + 2 条 `records.photo_id` 孤立 + 1 条 `records.species_code` 孤立（外键 OFF 连接写入）；备份 B 为其副本；截断+盖写破坏 L → 分类 corrupt。
- 经 `startup_gate` 走 T3 失败 → 流程 C → C-B 对话框（候选 B 可选、kind normal、`fk_count=3`）→ 选择 → 恢复完成（ready）。
- 断言：恢复完成非 rollback；`quick_check` ok；`fk_after == fk_baseline`（3 行集合相等）且孤立记录仍在（photo 2 + species 1）；全部表内容与备份 B 逐表相等（无删除/覆盖）；报告含 `fk_baseline`/`fk_after`/`added=[]`/`missing=[]`/备份 sha/说明；SQL 审计无 DELETE/INSERT OR REPLACE/DROP/ALTER。
- 区分能力钩子（monkeypatch `fk_rows`）：新库结果比基线多一行 → `needs_user fk_differs_from_baseline`（resume validating），无 report、无 rollback 留证、D/存档/表内容不变，`fk_diff.added` 记录 1 条；少一行 → 同样被识别（`missing` 1 条）。
- 损坏备份文件不在候选中（列入 invalid）。

### L（持久化故障模型）要点

- L-1（可执行）：阶段①②③④ × create/replace × os._exit/TerminateProcess × 100 = 16 格 1600 次；全部符合预期（create ①②③ absent、④ new；replace ①②③ old、④ new；invalid=0）。
- 固定结果表：**F1 进程被强制终止 = 已验证；F2 操作系统崩溃 = 未验证（本环境不执行）；F3 断电 = 未验证（无断电注入设备）**；每个注入点标注阶段；`os._exit` 结果只记 F1 行；F1 不外推 F2/F3。

### M（T 所有权）要点

- M1 独占创建遇已存在 → `FileExistsError`、原文件字节不变；状态机层面 T 已存在（identity 未记）→ needs_user 且 T 不动。
- M2 半截 T（身份核验通过）→ 重建并完成；旧 T 身份 ≠ 新 D 身份（证明删除重建）。
- M3 外部文件替换 T（身份不匹配）→ needs_user `tmp_identity_mismatch`，外部文件字节不变、不动；用户移走 + retry → completed。
- M4 T 身份读不到 → needs_user、T 不删；M5 身份已持久化后崩溃（未完成/完成未记两个时点）→ 均继续完成（M5b 无重拷贝，D 身份 == 旧 T 身份）。
- M6 创建成功身份未持久化（G9a）→ needs_user、T 不动；移走后 retry 完成。
- M7 落定前身份不符（G12）→ needs_user，不 rename，T 完整；M8 落定后多余 T：身份匹配 → 删 T 完成；不匹配 → needs_user、T 不删。
- M10 回退中 T：身份匹配 → 改名 `catalog.restore-failed-*.tmp` 留证、rolled_back；不匹配 → 不改名、needs_user `tmp_identity_unverified`、marker 保留。
- M9 共同断言：所有 needs_user 情境快照比对（除 marker/lock 外无文件被删/改/覆盖）。

### N（基线文件持久化与重建）要点

- N1 正常生成：基线先于 planned 落定（顺序 spy：写 marker 时基线已在、无 corrupt/restoring 文件）；基线 rows 摘要 == 报告 fk_baseline；D == 备份；历史孤立保留。
- N2/N3/N4 子进程真实 `os._exit` 崩溃注入（基线 tmp 写一半 / 写完后改名前 / 基线落定后标记前）：无 planned 标记、无 DB 文件操作、无正式半截基线（N4 孤儿基线保留不删且重跑不采用不覆盖）；重跑 T5b 正常完成。
- N5/N6 基线损坏/丢失 → 从 B 重算、与 M.fk_baseline 逐项一致 → `os.replace` 重建 → completed；N7 重建结果与 M SHA 不一致（tamper M.fk_baseline）→ needs_user `baseline_unverifiable`，从未写 validated/completed（阶段 spy），无报告、现场完整；N8 B 缺失/B 被改 → 同样 needs_user、不 validated/completed；N9④ 报告写失败（mock）：blocked/report_write_failed，尝试 3 次，marker 停 validated、D/存档/基线保留、无报告；修复后重试 completed。

## 6. 未执行 / 未验证 / 环境受限（不当作已通过）

> 第二轮更新后的完整清单见 `docs/b1/B1-round2-fix-report-2026-12-16.md` §4；
> 下表保留第一轮记录，其中 verify_relink 夹具与 DB-008 行为已由第二轮修复/更新。

| 项 | 状态 | 说明 |
|---|---|---|
| v8 测试 F（两个实例并发启动与备份） | **未执行** | 需要并发实例 + 文件操作下 Backup API 行为记录；本轮未实现/未跑，未验证 |
| v7 测试 4（对账中途再次异常退出） | **部分覆盖** | 状态机各阶段的崩溃续跑（G/H/I/L）与 reconcile 幂等（S8）覆盖了同类机制；未单独按 v7 测试 4 的完整脚本场景执行 |
| v7 测试 1/2/3/5、v6 三态/等待/回滚、v8 A 的 B1 部分 | 已由 `verify_db_startup_gate.py`（S1–S7）、`verify_db_b1_misc.py`、G/H/K/M 覆盖（FakeLib 代替 T11 的 Library） | 以 FakeLib 代理 T11 后的 Library 构造，**未在真实 Library（含 `_migrate`）上端到端跑启动**；真实库副本未用来执行启动（避免改动真实图库） |
| 真实 GUI 交互/界面验收 | **未验证** | `_QtStartupUI` 的 Qt 对话框（C-B 候选选择/blocked_action）、settings 备份失败提示只做了语法/import 检查，**未截图验收**（界面验收须看真窗口截图）；v7 测试 1 的「写入口禁用」UI 自动化断言未做 |
| 与真实库规模/真实数据的 5 万张复测 | **未执行**（仅沿用上一轮合成基线 P-8） | 本轮未重新跑 P-8，也未在真实 5 万张库上复测 |
| P-1～P-6、P-8 前置测试 | **未重新执行** | 作为上一轮原语基线引用；仅 I(7) 内部复跑了 P-3 原语（同一脚本全量 100 次/时点） |
| F2 操作系统崩溃 / F3 断电 | **未验证** | 本环境不可测（V12 §3.8.6-A），P-3/L-1 结果只属 F1，不外推 |
| FAT32 / exFAT / SMB / ReFS | **未执行** | 本机只有 C:/D: NTFS 卷；按 §3.8.6-D2 非 NTFS 不放行自动恢复（P-6 已测探测） |
| reconcile 全部矩阵格 | **部分覆盖** | `db_reconcile.py` 实现了 §3.2.3-M 各类操作路径；脚本验证覆盖 rename_batch（S5，含 DB update）、relink（S8）、restricted layer 缺失最小列集（S6）；import_move/import_copy/copy_export、`os.link` 中间态、跨盘 tmp 等分支**未逐格脚本验证** |
| B2–B6 | **未实施** | 本轮授权仅 B1 |
| 真实图库迁移 | **未执行（B1 无迁移）** | 见 §4 |

## 7. 尚未解决的 P0 / P1 问题

> 第二轮更新后的 P0/P1 清单见 `docs/b1/B1-round2-fix-report-2026-12-16.md` §5；
> 下方保留第一轮记录。

- **P0：无**（9 个验证脚本全部 PASS，退出码 0）。
- **P1/需复审确认的遗留与风险**：
  1. **真实 Library 集成未端到端验证**：T11 之后在真实 `Library` 上的整链（`_migrate`、真实 sidecar `export_folder`、data_pack 等）未在真实库副本上跑过；`verify_db_startup_gate.py` 用 FakeLib 替代。需要复审确认是否允许在**副本**上做一次真实 Library 启动冒烟。
  2. **GUI 交互未截图验收**：`_QtStartupUI` 的对话框文案/按钮/布局未按「界面验收看真窗口」规则核对（本轮无 UI 改动要求，但新增了启动对话框）。
  3. **SHM 只比存在性的口径**：P-4 实测只读打开 WAL 库会改 SHM（size/mtime/sha），因此 I(1)–(5) 对 SHM 只比对存在性、D/W 严格比对（与 §3.8.1 T4b ② 一致）；若复审要求「`-shm` 逐字节不变」则该断言与 SQLite 行为冲突，需要复审确认口径。
  4. **T3 在取锁前创建 protect 备份**：V12 时序 T3 先于 T5 取锁；因此 v7 测试 1「文件系统无新增/删除/改名」若按严格全目录快照，会在 `backups/` 看到 protect 备份新增（属 V12 允许的 T3 行为）。测试脚本 S4 按 V12 口径断言 D 不变/marker 保留。
  5. **reconcile 覆盖不全**（见 §6）：import_move/import_copy/copy_export、os.link 中间态等矩阵分支代码已写但未逐格验证；B3 会带来自有测试（v8 B/C/D/E、J）时再补齐。
  6. **v8 F 并发备份未执行**（见 §6）。
  7. `db_reconcile.py` 的 journal 损坏分支、`needs_attention.json` 写入等只做了轻量路径处理，未专项脚本验证。
  8. **既有 `tools/verify_relink.py` 在 DB-004 之后失败**（见 §5 末）：合成库未 `fill_species()`，线程连接现在强制外键；未改该测试，请复审确认是否按「测试夹具补 species」处理。
  9. **全量 102 个既有 verify 脚本未全部运行**（只抽查了 4 个：sidecar/collections/file_rating/relink）；按 V12 §九「修复批次完成后」的全量回归口径留待后续批次。

## 8. 复跑方式

```bash
# 系统 Python 3.14.6（无需 PySide6）
python tools/verify_db_recovery_crash.py              D:/tmp/bt_b1/g
python tools/verify_db_recovery_partial_archive.py    D:/tmp/bt_b1/h
python tools/verify_db_recovery_marker_fail.py        D:/tmp/bt_b1/i   # 含 I(7) P-3 全量约 5 分钟
python tools/verify_db_recovery_fk_history.py         D:/tmp/bt_b1/k
python tools/verify_db_recovery_marker_durability.py  D:/tmp/bt_b1/l   # 约 4 分钟
python tools/verify_db_recovery_tmp_ownership.py      D:/tmp/bt_b1/m
python tools/verify_db_recovery_baseline_rebuild.py   D:/tmp/bt_b1/n
python tools/verify_db_startup_gate.py                D:/tmp/bt_b1/sg
python tools/verify_db_b1_misc.py                     D:/tmp/bt_b1/misc
```

（每个脚本第一参数为临时工作目录；不要在真实图库目录下运行。）
