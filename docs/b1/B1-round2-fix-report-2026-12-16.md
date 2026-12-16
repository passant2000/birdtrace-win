# B1 第二轮整改报告（源码审查阻断项修复）

- 日期：2026-12-16
- 依据：`docs/执行规格-41轮审查整改-2026-12-15.md` V12 + ChatGPT 对 B1 第一轮 commit `c6174fd` 的源码审查意见
- 范围：**只修复 B1 阻断项**；不开始 B2–B6；不合并 `main`；不操作真实图库；不在真实图库副本上执行迁移；全部测试使用独立临时目录和合成数据库
- 第一轮 B1 commit：`c6174fd`（分支 `b1-db-safety`）；本轮独立 commit 见文末
- 原始输出：`docs/b1/raw/*.txt`（含退出码）

## 1. 整改项与验证对照

### 1.1 P0：对账未收敛仍允许进入普通启动

**修复**
- `app/core/db_reconcile.py`：`reconcile_ops_journal()` 返回显式收敛结果
  `{ok, converged, processed, needs_user, errors, message}`：
  - 仅「无日志」或「每条 entry 均为 `done|aborted|rolled_back`」且无任何错误时
    `converged=True, ok=True`；任何 `needs_user`、未完成 entry、异常均置
    `converged=False, ok=False` 并追加 `errors` / `message`。
  - 日志 JSON 损坏 / 结构非法（非对象或 `entries` 非列表）→ 改名
    `.corrupt-<ts>.json` 留证（不删）+ `needs_user` + 未收敛。
  - 未知操作类型（`KNOWN_OPS = import_move/import_copy/rename_batch/copy_export/relink`
    白名单外）→ `needs_user` + 未收敛；不改日志、不动任何文件。
  - `entry` 对账：`import_move` 目标 hash 不匹配、`rename_batch` 目标冲突
    （src 与 dst 同时存在，内容相同也不自行判断保留哪份）、`relink` 状态无法
    判定（DB 当前 path 既非 old 也非 new）、受限 INSERT 失败（batch 不存在等）
    等 → entry 置 `needs_user` + 未收敛；不动文件、不写 DB。
  - 仍有未完成 entry、日志写回失败（不删日志、保留现场）、日志删除失败、
    `RecoveryDB` 打开失败/最小列集缺失 → 未收敛。
  - `pending`（已推进事实）多轮推进（≤8 轮）直到无进展，再判未完成。
- `app/core/db_recovery.py`：`startup_gate()` 在 T6–T9 后显式检查完整收敛
  `rinfo.get("converged") is True and rinfo.get("ok") is True and not needs_user`；
  未收敛在 **T10 之前** 进入 T10'（`blocked_action(kind="t10_restricted")`）：
  返回 `StartupResult("blocked", reason="recovery_not_converged")`；
  **不执行 T10 普通备份、不构造 Library/不迁移、不清 `.forced_exit.marker`、
  保留 T3 protect 备份**。

**验证**：`tools/verify_db_reconcile_convergence.py`（7 场景，80 断言 PASS，exit 0）
- 场景：S1 日志 JSON 损坏；S2 未知操作类型；S3 `import_move` 目标 Hash 不匹配；
  S4 `rename_batch` 目标冲突（src+dst 并存）；S5 `relink` 状态无法判定；
  S6 restricted INSERT 失败（batch 999 不存在）；S7 日志写回失败（mock ENOSPC）。
- 每个场景共同断言：`startup_gate` 返回 `blocked/recovery_not_converged`；
  Library factory 未被调用；无 normal 备份（仅 T3 protect，且 protect 备份保留）；
  `.forced_exit.marker` 保留；无 `.db_recovery.json`；原 DB 身份/大小/sha 不变；
  schema 不变（无迁移 DDL）；非系统文件快照不变/未删除；`blocked_action` 类型
  `t10_restricted`。
- 场景专项断言：S1 损坏日志改名留证；S2 日志字节不变 + `_needs_attention.json`
  记录 `unknown_kind`；S3 src/dst 不变且无新 photo；S4 src/dst 与 DB path 不变；
  S5 DB path 与新文件不变；S6 无新行 + dst 不变 + attention；S7 日志保留且字节
  不变、无遗留 tmp。

### 1.2 P1：启动保护备份必须使用只读源

**修复**（`app/core/db_safety.py`）
- 源连接改为只读 URI：`sqlite3.connect("file:<abs>?mode=ro", uri=True, timeout=30)`，
  不使用可写源连接；保留 SQLite Backup API 复制。
- `.part` 每次随机 token **独占创建**（`O_CREAT|O_EXCL|O_WRONLY|O_BINARY`），已有
  `.part` 不删、不用。
- 关闭后 `quick_check` 验证；`os.rename` **无覆盖落定**：已有目标绝不覆盖，
  并发占用/目标已存在时换下一个唯一名重试（≤100 次）。
- 失败时仅按身份核验清理本次创建的 `.part`；归属不明的 `.part` 一律不删。

**验证**：`tools/verify_db_startup_backup.py`（18 断言 PASS，exit 0）
- A：子进程 WAL + `wal_autocheckpoint=0` 写入后 `os._exit` 留 `-wal/-shm` →
  connect spy 证明源连接仅一次、参数为 `mode=ro` + `uri=True`；DB/WAL
  身份+大小+sha 前后一致；SHM 仅存在性前后一致；备份 `quick_check` ok 且包含
  WAL 中已提交数据（`wal_probe=1`, `photos=2`）。
- B：固定时间戳下目标文件已存在 → 原文件字节不变，新备份落下一个唯一名（`-3.db`）。
- C：归属不明 `.part`（带随机 token 名与旧式 `.part`）→ 字节不变未被删除，
  成功落定后无自有 `.part` 残留。
- D：`os.rename` 首次模拟并发占用（目标突然出现，`FileExistsError`）→ 并发者
  文件保留、换唯一名重试落定（`-2.db`）、`quick_check` ok、无自有 `.part` 残留。

### 1.3 P1：收紧 RecoveryDB 权限

**修复**（`app/core/db_reconcile.py`）
- 删除未使用且越权的 `RecoveryDB.set_setting()`（原实现会写 `settings`：
  UPDATE/INSERT）；全库无调用点。
- 保留授权的最小权限集合：`photo_by_path/photo_by_id/photo_by_hash/
  batch_exists/get_setting` 只读（最小列集）；`update_path/update_missing/
  update_raw_path` 均带旧值条件 WHERE；`insert_photo` 仅 `photos` 固定最小列
  （不含 `id`）、非 `INSERT OR REPLACE`、先检查 batch 存在与 path 不存在；
  `ro` 连接为 `mode=ro` URI。

**验证**：`tools/verify_db_reconcile_audit.py`（16 断言 PASS，exit 0）
- 类/实例均无 `set_setting`；公开方法恰为授权的 10 个最小集合。
- 运行期 SQLite trace：无 `DELETE`/`REPLACE`/`INSERT OR REPLACE`/DDL/settings 写；
  表引用仅在 `photos/batches/settings/sqlite_master`；SELECT 仅 photos 最小列
  （无 `SELECT *`）；6 条 UPDATE 均为 3 种带旧值条件形状（stale 旧值 0 行）；
  1 条 INSERT 为固定 7 列（无 id）；`ro` 连接写尝试报 `readonly`。
- 源码 AST SQL 字面量静态扫描：写 SQL 恰为 4 条授权语句，无越权语句；只引用
  白名单表。

### 1.4 P1：原子写入临时文件所有权

**修复**（`app/core/db_safety.py`、`app/core/db_recovery.py`）
- 新增 `TempFileConflict`；`_exclusive_create_tmp()` 独占创建
  （`O_CREAT|O_EXCL|O_WRONLY|O_BINARY`）并 `fstat` 记录身份；给定 `tmp_path`
  已存在 → `TempFileConflict`（不删/不覆盖/不重用）。
- 默认临时文件名为 `.<random>.tmp`；写入失败/落定失败仅由 `_discard_own_tmp`
  在身份仍一致时清理自有 tmp；`_atomic_write` 落定用无覆盖 `os.rename`
  （`write_new_atomic`）或 `os.replace`（`write_replace_atomic`，仅替换本程序
  已验证自有 tmp）。
- 崩溃残留 tmp 不按路径自动清理（由 T0 残留扫描列出）。
- 恢复标记/Baseline/报告写入全部改用唯一 tmp（移除固定路径 tmp 及按路径清理）；
  `completed` 不再删除 marker tmp。

**验证**：`tools/verify_atomic_write.py`（15 断言 PASS，exit 0）
- A/B：`write_new_atomic`/`write_replace_atomic` 给定 tmp 已存在 → `TempFileConflict`，
  外来 tmp 字节不变，目标不创建/不变。
- C：new 成功；目标已存在 → `FileExistsError`，目标不变，自有 tmp 清理。
- D：replace 成功；无 tmp 残留。
- E：写入半截失败 → 抛错、自有 tmp 清理、目标不存在；重试成功。
- F：默认唯一 tmp 路径被占 → `TempFileConflict`，外来文件不变。
- G：路径被替换为他人文件（身份不同）→ `_discard_own_tmp` 不删除；身份一致的自有
  tmp 会被清理。
- H：子进程 `os._exit(9)` 留半截 tmp → 后续 `write_new_atomic`/`write_replace_atomic`
  均不删它；复用该 tmp 路径 → `TempFileConflict` 且残留学节不变。

### 1.5 P1：DB-008 异常表结构处理

**修复**（`app/db.py`、`app/main.py`）
- `_assoc_specs()/_assoc_status()`：对 `tags/photo_tags/collections/collection_photos`
  逐表判定 `missing|ok|addable|rebuild|manual`。
- **所有修改先备份**：`_backup_before_migration()` 用 Backup API 复制到唯一
  `.part` → `quick_check` → 无覆盖 rename 到
  `<库>/backups/catalog-pre-migration-<ts>-<pid>.db`；无变更不备份。
- 缺表 → 按标准 DDL 补建；缺可补列 → `ALTER TABLE ADD COLUMN` 增量补列；若表已有
  数据且默认值为非常量表达式（SQLite 限制 `datetime('now','localtime')`）→
  按标准结构重建（旧表改名 `__legacy_<ts>` 留证不删，旧行拷回，新列取默认值）。
- 异常主键/异常约束但关键列齐全 → 重建：改名时
  `PRAGMA foreign_keys=OFF` + `legacy_alter_table=ON`（避免把其他表对该表的
  `REFERENCES` 改写成 legacy 名），旧表改名 `__legacy_<ts>` 留证不删；建标准表；
  逐行拷回旧数据（FK 开启时冲突/孤儿行触发 `IntegrityError` → 跳过并登记 attention，
  冲突行仍留在 legacy，不删除）；新表数据可被应用正常访问。
- 缺关键列（无法无损重建）→ 不改原表、不建空新表、不删数据；写
  `lib.schema_attention` 与 `<库>/_needs_attention_schema.json`，`main.py` 启动后
  弹窗告知进入人工处理状态（原表数据未删除）。
- 幂等：结构正常时不修改、不备份。

**验证**：`tools/verify_db_migration_db008.py`（34 断言 PASS，exit 0）
- S1 全部缺表：备份先于迁移（备份中无 4 表）、quick_check ok、4 标准表建立、
  标准 PK/FK、无 attention、重开幂等。
- S2 部分缺表：备份含既有 `tags` 数据且无 `photo_tags`；重建 `photo_tags` 后原
  `tags` 数据保留可访问。
- S3 缺可补列（有数据）：备份为迁移前结构（无 created_at）；补列/重建后旧数据
  保留、默认值生效、旧表以 legacy 保留（数据不删）、无 attention、重开幂等。
- S4 缺关键列（`tags` 只有 `name`）：原表 DDL 与数据原样未动；未创建空的新表；
  `schema_attention` 与 `_needs_attention_schema.json` 显式登记；相关修改（补建
  `photo_tags`）先备份且备份保留旧 tags 数据。
- S5 异常主键（`collections` 无 PK）：备份为迁移前 DDL+2 行；legacy 表保留 2 行；
  新表标准 PK；旧数据拷回且经 Library 可访问；无 attention；重开幂等。
- S6 异常约束（`photo_tags` 无 FK）+ 孤儿行：备份为迁移前 DDL+3 行；
  legacy 保留全部 3 行（含孤儿冲突行）；新表标准 PK + 双 CASCADE FK；有效 2 行
  拷回并可 app join 访问；冲突行被跳过并登记 attention（含 legacy 表名）。

### 1.6 既有回归：verify_relink.py 夹具

- 修改 `tools/verify_relink.py`：合成库 `Library(BASE/"lib")` 后调用
  `lib.fill_species()`（与真实启动 `main.py` 识别前一致），满足 DB-004 之后线程
  连接强制外键；**未删除/未弱化任何外键约束**。
- 复跑：exit 0；`data/relink_result.txt` → `VERDICT: ALL PASS`
  （导入 6 张 / 缺失检测 6 / 重链 6 / 链接后文件存在 / 重链后识别 records=5 无鸟=1）。
- 原始输出：`docs/b1/raw/regression_verify_relink.txt`。
- 其他 B1 相关既有回归：`verify_sidecar`、`verify_collections`、
  `verify_file_rating` 均 ALL PASS、exit 0（`docs/b1/raw/regression_verify_*.txt`）。

### 1.7 复跑中额外发现并修复：NTFS 文件系统隧道导致 T→D 后 created_ns 不等

- 现象：第二轮全量复跑时 `verify_db_recovery_tmp_ownership.py` 的 M5b 失败
  （`D identity == T identity? False`）；单独复现可见 D 与 T 的
  `volume_serial`/`file_index` 相同（同一文件），但 D 的 `created_ns` 等于旧 D
  （被存档前）的创建时刻，而不是 T 的创建时刻。
- 原因：Windows NTFS **文件系统隧道（file system tunneling）** 会在同一路径
  15s 内被重新创建/改名落定时，把该路径旧文件的创建时刻沿用给新文件；恢复流程
  `T → catalog.db`（`os.rename`）落定后即发生（已用独立最小脚本与 PowerShell
  `CreationTimeUtc` 验证）。此前的 `identity_equal` 要求记录的 `created_ns`
  必须一致，因此 M5b 断言失败（并非重复复制，`file_index` 未变）。
- 修复：`app/core/db_safety.py` 新增 `restore_created_time()`（Windows
  `SetFileTime` 恢复文件创建时刻，仅用于把 OS 隧道改掉的创建时刻写回记录值）；
  `app/core/db_recovery.py` 在 `T → D` 落定后按 `M.tmp_identity.created_ns`
  恢复 D 的创建时刻，并在回退 `存档 → 原名` 后按 `M.original.file_identity.created_ns`
  恢复；不改变 `identity_equal` 的严格比较（卷序列号 + file_index + created_ns
  仍全部必须一致，未降低任何断言）。
- 验证：`verify_db_recovery_tmp_ownership.py` M5b PASS，21/0 exit 0；全量 14 个
  B1 脚本重新跑完后结果见 §2.1（全部以最终代码为准）。

## 2. 全部测试结果（系统 Python 3.14.6 / .venv PySide6 6.12.0）

### 2.1 B1 专项验证（14 个脚本，全部系统 Python / 独立临时目录 / 合成库）

| 脚本 | 覆盖 | 结果 | 原始输出 |
|---|---|---|---|
| `verify_db_recovery_crash.py` | G（G1–G20 + G9a） | PASS 229/0，exit 0 | `docs/b1/raw/verify_db_recovery_crash.txt` |
| `verify_db_recovery_partial_archive.py` | H（部分存档 3 组） | PASS 34/0，exit 0 | `docs/b1/raw/verify_db_recovery_partial_archive.txt` |
| `verify_db_recovery_marker_fail.py` | I（(1)–(7)，含 P-3 复跑） | PASS 44/0，exit 0 | `docs/b1/raw/verify_db_recovery_marker_fail.txt` |
| `verify_db_recovery_fk_history.py` | K（历史孤立外键 + SQL 审计） | PASS 17/0，exit 0 | `docs/b1/raw/verify_db_recovery_fk_history.txt` |
| `verify_db_recovery_marker_durability.py` | L（L-1 F1 16 格×100） | PASS（16 格 0 失败），exit 0 | `docs/b1/raw/verify_db_recovery_marker_durability.txt` |
| `verify_db_recovery_tmp_ownership.py` | M（T 所有权 M1–M10） | PASS 21/0，exit 0 | `docs/b1/raw/verify_db_recovery_tmp_ownership.txt` |
| `verify_db_recovery_baseline_rebuild.py` | N（N1–N9） | PASS 49/0，exit 0 | `docs/b1/raw/verify_db_recovery_baseline_rebuild.txt` |
| `verify_db_startup_gate.py` | 启动门/锁/C-B/reconcile 幂等 | PASS 22/0，exit 0 | `docs/b1/raw/verify_db_startup_gate.txt` |
| `verify_db_b1_misc.py` | DB-004/002/003 + DB-008 烟测 | PASS 11/0，exit 0 | `docs/b1/raw/verify_db_b1_misc.txt` |
| `verify_db_reconcile_convergence.py` | **新**：P0 7 场景收敛阻断 | PASS 80/0，exit 0 | `docs/b1/raw/verify_db_reconcile_convergence.txt` |
| `verify_db_startup_backup.py` | **新**：只读源备份/不覆盖/不删 .part | PASS 18/0，exit 0 | `docs/b1/raw/verify_db_startup_backup.txt` |
| `verify_db_reconcile_audit.py` | **新**：RecoveryDB 权限 SQL 审计 | PASS 16/0，exit 0 | `docs/b1/raw/verify_db_reconcile_audit.txt` |
| `verify_atomic_write.py` | **新**：原子写 tmp 所有权 | PASS 15/0，exit 0 | `docs/b1/raw/verify_atomic_write.txt` |
| `verify_db_migration_db008.py` | **新**：DB-008 6 场景异常结构 | PASS 34/0，exit 0 | `docs/b1/raw/verify_db_migration_db008.txt` |

### 2.2 既有回归（.venv/Scripts/python.exe，真实平台，不设 QT_QPA_PLATFORM=offscreen）

| 脚本 | 结果 | 原始输出 |
|---|---|---|
| `verify_relink.py`（夹具已修） | `VERDICT: ALL PASS`，exit 0 | `docs/b1/raw/regression_verify_relink.txt` |
| `verify_sidecar.py` | ALL PASS，exit 0 | `docs/b1/raw/regression_verify_sidecar.txt` |
| `verify_collections.py` | ALL PASS，exit 0 | `docs/b1/raw/regression_verify_collections.txt` |
| `verify_file_rating.py` | ALL PASS，exit 0 | `docs/b1/raw/regression_verify_file_rating.txt` |

### 2.3 静态扫描

- `tools/check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=115 SKIPPED_STAR_IMPORT=0`
- `tools/check_dead_code.py` → `DEAD_BLOCKS=0 FILES=285`

## 3. 数据库迁移说明（DB-008）及前后检查

- B1 **未改动基础 SCHEMA**：`SCHEMA`、`records`、`v_records` 结构不变；未新增
  PhotoSpecies/Sighting；未删字段/表；识别管线未触碰。
- DB-008 的关联表结构修复（`tags/photo_tags/collections/collection_photos`）现在具备
  真实增量迁移行为（上一轮为不完整实现）：
  1. 任何修改前先备份整库到 `backups/catalog-pre-migration-*.db` 并 `quick_check`；
  2. 缺表补建；缺可补列增量添加（受 SQLite 默认表达式限制时按标准结构重建）；
  3. 异常主键/异常约束重建时旧表改名 `*__legacy_<ts>` 保留（不删除历史），旧数据
     拷回新表，冲突行留在 legacy 并登记 attention；
  4. 缺关键列不自动改表/不建空表/不删数据，仅登记 attention 并弹窗进入人工处理；
  5. 幂等；无结构异常时不修改不备份。
- **真实图库未执行任何迁移或 SQL 写**：本轮全部测试使用临时目录合成库；未在真实
  图库或备份副本上运行 `Library`/`_migrate`/`_migrate_assoc_tables`。
- 回滚方案：如 DB-008 实际遇到迁移问题，可从对应
  `backups/catalog-pre-migration-*.db` 恢复整库；旧表仍以 legacy 保留；代码回滚
  为回退本轮 commit（保留第一轮 `c6174fd`）。
- 迁移前后检查：`verify_db_migration_db008.py` 对每个修改场景检查备份为迁移前状态、
  备份 quick_check、迁移后数据行数与内容保留、legacy 保留、幂等重开无新备份。

## 4. 未执行 / 未验证 / 环境受限（不当作已通过）

| 项 | 状态 | 说明 |
|---|---|---|
| 全量既有 verify 脚本（约 100+ 个） | **未执行** | 本轮只执行 B1 相关的 4 个既有回归（relink/sidecar/collections/file_rating）；其余未跑 |
| 真实 Library 端到端启动 | **未验证** | `verify_db_startup_gate.py` 用 FakeLib 代替 T11 后真实 Library；未在真实库或副本上做 `_migrate`/sidecar `export_folder` 全链 |
| 真实图库副本上的 DB-008 迁移 | **未执行** | 按任务要求未在真实图库副本上执行迁移；仅在合成旧库夹具验证 |
| GUI 对话框真窗口截图验收 | **未验证** | `_QtStartupUI` 的 C-B 候选/blocked_action 对话框、settings 备份失败提示、main.py 新增 DB-008 schema_attention 警告均未截图验收 |
| v8 测试 F（两实例并发启动与备份） | **未执行** | 仅在新 `verify_db_startup_backup.py` D 模拟落定瞬间并发目标占用；未做真实双实例并发 |
| v7 测试 4（对账中途再次退出） | **部分覆盖** | 状态机崩溃续跑（G/H/I/L）与 reconcile 幂等（S8）覆盖同类机制；未按完整脚本场景单独执行 |
| reconcile 矩阵全部格子 | **部分覆盖** | 成功路径（rename_batch/relink）与失败/未收敛 7 场景已测；import_move/import_copy/copy_export 成功路径、os.link 中间态、跨盘 tmp 等未逐格验证 |
| P-1～P-6、P-8 前置测试 | **未重新执行** | 作为前轮原语基线引用；本轮仅 I(7) 复跑 P-3 原语（100 次/时点） |
| F2 操作系统崩溃 / F3 断电 | **未验证** | 本环境不可测；P-3/L-1 只证明 F1 进程崩溃，不外推 |
| FAT32 / exFAT / SMB / ReFS | **未执行** | 本机只有 NTFS 卷；非 NTFS 不放行自动恢复 |
| 5 万张真实规模性能复测 | **未执行** | 沿用上一轮合成基线 |
| 随机残留 tmp 的 T0 自动扫描列表验收 | **未做专项测试** | 行为已实现（不按路径删，仅列出，R-c），但未单独建脚本断言残留扫描输出 |

## 5. 尚未解决的 P0 / P1 问题

- **P0：无**（第二轮 5 项整改均实现并有独立脚本验证；14 个 B1 脚本 + 4 个既有回归全部 exit 0）。
- **P1 / 需复审确认**：
  1. 真实 Library 集成、真实库副本全链启动与 DB-008 迁移未端到端验证（授权范围限制）。
  2. 新增/既有启动对话框与 DB-008 警告弹窗未做真窗口截图验收（界面验收规则）。
  3. SHM 只比存在性（P-4 实测只读打开 WAL 库会改 SHM），D/W 严格比对；口径需复审确认。
  4. T3 protect 备份在取锁前创建（V12 时序），全目录快照会在 `backups/` 看到新增
     protect 文件；测试按 V12 口径断言。
  5. reconcile 矩阵格子未全覆盖；v8 F 双实例并发未执行；全量既有 verify 脚本未跑。
  6. DB-008 在真实旧库结构上的样本多样性有限（合成 6 场景）；未在真实库副本上试跑。

## 6. 复跑命令

```bash
# 系统 Python 3.14.6（无需 PySide6）— 按顺序可复跑全部 14 个 B1 脚本
python tools/verify_db_recovery_crash.py
python tools/verify_db_recovery_partial_archive.py
python tools/verify_db_recovery_marker_fail.py          # 含 P-3 约 4 分钟
python tools/verify_db_recovery_fk_history.py
python tools/verify_db_recovery_marker_durability.py    # 约 4 分钟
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
.venv/Scripts/python.exe tools/verify_relink.py         # 结果看 data/relink_result.txt
.venv/Scripts/python.exe tools/verify_sidecar.py
.venv/Scripts/python.exe tools/verify_collections.py
.venv/Scripts/python.exe tools/verify_file_rating.py

# 静态扫描
python tools/check_undef_names.py
python tools/check_dead_code.py
```

（每个脚本可选第一参数为临时工作目录；不要在真实图库目录下运行。）
