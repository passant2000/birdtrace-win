# B1 第三轮整改报告（恢复对账文件删除边界与迁移安全复审）

- 日期：2026-12-16
- 依据：`docs/执行规格-41轮审查整改-2026-12-15.md` V12 + B1 第一/第二轮整改 + ChatGPT 对 `b1-review` 的第二轮源码复审
- 范围：**只处理 B1**；不开始 B2–B6；不合并 `main`；不操作真实图库；不在真实图库副本上执行迁移；全部测试使用独立临时目录与合成数据库；未放宽任何安全约束
- 第一轮 B1 commit：`c6174fd`；第二轮 commit：`5df3ba2`；本轮 commit 见文末
- 原始输出：`docs/b1/raw/*.txt`（含 `EXIT_CODE=`）

## 1. P0：恢复对账文件删除/覆盖/移动边界

### 1.1 import_move / import_copy（tmp 回滚删除）

**问题**：dst 不存在、src 与 tmp 同时存在时，旧代码直接 `os.remove(tmp)`，未核对 tmp 与日志 hash、也未证明 tmp 属于当前操作；仅凭路径删除可能误删用户后来放入的同路径文件。

**修复**（`app/core/db_reconcile.py`）
- 新增 `_file_owned(path, entry, identity_keys, expected_hash)`：文件归属必须同时满足
  1. 文件存在；
  2. `sha256(file)` == 日志记录 hash（`hash`/`file_hash`，由日志校验保证为 64 位 hex）；
  3. entry 中至少记录了一个对应身份字段（import/rename tmp 用 `tmp_identity`，src 用 `src_identity`，copy_export 用 `part_identity`/`final_identity`），身份为 `{volume_serial, file_index[, created_ns]}` 且 `S.identity_matches(path, identity)` 为真。
  路径/文件名本身不构成归属证明；身份缺失、结构非法、身份不一致、hash 不符、文件不可读一律返回 `(False, reason)`。
- import_move / import_copy 的 `dst 不存在且 tmp 存在且 src 存在` 回滚分支：
  - 先核 src 仍与记录 hash 一致、`src_identity`（若记录）仍匹配；不一致 → `nu`（tmp 也不删）；
  - 对 tmp 调用 `_file_owned(..., ("tmp_identity",), h)`；并在 `os.remove` 前再次 `S.identity_matches`；任一不满足 → `nu`，保留 tmp、src、日志与全部现场；
  - 仅当 hash + 身份完全证明属于本次操作时才删除自有 tmp 回滚。
- import_move 删除 src（`_safe_remove_src`，两处调用：DB 已登记收尾 / 受限 INSERT 后补删）：
  - 旧代码仅在 hash 匹配时 `os.remove(src)`；现在必须先通过 `_file_owned(src, e, ("src_identity",), h)`（hash + `src_identity`），否则返回 `nu` 不删除；src hash 不符（外部新同名文件）保持旧语义不删、不触碰。
  - INSERT 前也预先核验待删 src 的身份证明，避免写入 DB 后再进入 `nu`。
- 新增/隐藏的所有失败路径在 reconcile 中标记 entry `needs_user`、写 `_needs_attention.json`，并且 **不改写、不删除日志文件**（保持现场字节不变），skip 同一日志剩余 entry，返回 `converged=False/ok=False`。

### 1.2 copy_export（part / final 分别核验）

**修复**（`app/core/db_reconcile.py` copy_export 分支完全重写）
- `final` 存在时：
  - 必须先通过 `_file_owned(final, e, ("final_identity", "part_identity"), h)`（hash + 记录身份；其中 `part_identity` 覆盖「part→final rename 保留同一文件身份」的情形）；
  - `final` 身份不明 / hash 不符 / 被外部同名文件替换 → `nu`，**不动 part、不动 final**；
  - `final` 校验通过且 `part` 同时存在时，part 也必须通过 `_file_owned(part, e, ("part_identity", "tmp_identity"), h)`；外部 part、hash 不符、身份不明 → `nu`，**不删 part**；只有 final 与 part 都被证明属于本操作且 hash 一致才清理自有残留 part。
- `final` 不存在、`part` 存在时：
  - part 必须通过 `_file_owned(part, e, ("part_identity", "tmp_identity"), h)`；
  - hash 不符（即使文件仍存在）、身份缺失/不匹配 → `nu`，保留 part、不落定 final；
  - 验证通过才 `os.rename(part, final)`（无覆盖；若 final 并发出现 → `FileExistsError` → `nu`，不删 part）。
- `final` 与 `part` 都不存在 → 保持 `done (nothing to do)`；不触碰任何文件。

### 1.3 全面审计：B1 恢复代码中所有改变文件内容/路径的操作

搜索范围：`app/core/db_reconcile.py`、`app/core/db_recovery.py`、`app/core/db_safety.py`、`app/db.py`（B1 相关恢复/迁移路径）中的 `os.remove` / `Path.unlink` / `os.replace` / `os.rename` / `shutil.move` / `shutil.copy` / `os.open` 写入。

| # | 文件:位置 | 操作对象 | 如何证明归属 | 如何防止误删用户文件 | 无法确认时 |
|---|---|---|---|---|---|
| 1 | `db_reconcile.py` `_reconcile_entry` import_move/copy tmp 回滚 | 日志 entry 的 `tmp` | `_file_owned`：hash + `tmp_identity`，删除前再核 `identity_matches`；同时核 src hash/`src_identity` | 仅删除自有已证明 tmp；src/tmp 任一异常保留现场 | `nu`（needs_user），不删除，不改写日志 |
| 2 | `db_reconcile.py` `_safe_remove_src`（import_move 两处） | 日志 entry 的 `src` | `_file_owned(src, ..., ("src_identity",), h)`（hash + 身份） | 无身份/身份不符/hash 不符不删；外部新同名文件保持不删 | `nu` / `pending` 重试；不盲删 |
| 3 | `db_reconcile.py` rename_batch tmp→dst / src→dst | entry 的 `tmp` / `src` | tmp 需 `tmp_identity`，src 需 `src_identity`；均叠加 hash；tmp 与 src 并存直接 `nu` | `os.rename` 无覆盖（dst 已存在即失败 → `nu`）；身份不明不改名 | `nu`，保留原文件 |
| 4 | `db_reconcile.py` copy_export part→final / part 清理 | entry 的 `part` / `final` | final：`final_identity`/`part_identity` + hash；part：`part_identity`/`tmp_identity` + hash | final 已存在不覆盖；part 外部/身份不明/hash 不符不删；并发 final 出现安全失败 | `nu`，不删不改名 |
| 5 | `db_reconcile.py` 损坏 JSON 日志改名 `.corrupt-*` | `ops_journal/<op>.json`（本程序日志目录） | 仅处理 `ops_journal/*.json` 中 JSON 解析失败的日志；`os.rename` 无覆盖，失败则保持原名 | 不触碰用户照片/文件；不删除日志；仅改名留证 | 改名失败保持原名 + `needs_user` |
| 6 | `db_reconcile.py` 全 done 删日志 | `ops_journal/<op>.json` | 仅当 JSON/结构/语义校验通过且所有 entry 为 done/aborted/rolled_back 且无 entry needs_user（failed 时不写回/不删除） | 结构/语义非法或任一 `needs_user` 日志字节原样保留 | 保留日志 + `journal_invalid`/needs_user |
| 7 | `db_recovery.py` T 独占创建/删除/改名 | `catalog.restoring-<rid>.tmp` | `os.open(O_CREAT|O_EXCL|O_WRONLY|O_BINARY)` + `fstat` 身份写入 `M.tmp_identity`；G10/G13/G12/回滚均 `identity_matches` 后才删/改名（M/G 测试覆盖） | 身份缺失/读不到/不匹配 → needs_user 不删不改名；G9a 不猜归属；completed 不按路径删残留 tmp | `needs_user`，T 保留 |
| 8 | `db_recovery.py` 存档 D/W/S→`catalog.corrupt-<rid>.*` | 图库原件 | 恢复状态机在持锁内；`archiving_*` 先持久化再改名；目标存档名含 recovery_id；四态/存在性检查 | 不覆盖已有文件；部分存档仅移动已存在件，其余留原件；回退按四态判定 | `needs_user`/`rollback_failed`，保留现场 |
| 9 | `db_recovery.py` 回退改名 `archive→original` / `D→restore-failed-*` / `T→restore-failed-*` | 存档/新库/T | 四态判定 + `record_matches`（含身份+sha）+ `identity_matches`（T）；改名目标不存在检查 | 不覆盖原路径已有其他文件；身份不明的 T 不改名（`tmp_unverified`） | `rollback_failed`/`needs_user` |
| 10 | `db_recovery.py` 标记/报告/强制退出标记写删 | `.db_recovery.json`、`forced` | `write_new_atomic`/`write_replace_atomic`（独占 tmp + 身份）；completed 才删 marker；T14 仅 `recovery_ok` 后删 forced；marker 删失败不进普通流程 | 均为本程序库管理文件；不按路径删未知 tmp | blocked + 保留标记 |
| 11 | `db_safety.py` 原子写 tmp / `.part` / 落定 | 传递的 target（marker/baseline/report/journal/backup） | `O_EXCL` 独占创建 + fstat 身份 `identity_matches`；`_discard_own_tmp` 仅身份一致才删 | 路径已存在 → `TempFileConflict`；无覆盖 `os.rename`；`os.replace` 仅用于自有已验证 tmp（A-5）；`_land_backup_noverwrite` 落定前再核身份 | 抛错/blocked，保留未知文件 |
| 12 | `db_safety.py` prune 备份 | `backups/` 下备份文件 | 严格正则：normal `^catalog-\d{8}-\d{6}(?:-\d+)?\.db$`；protect `^catalog-protect-\d{8}-\d{6}-\d+(?:-\d+)?\.db$` | 不匹配命名（pre-migration 备份、外来文件、用户文件等）一律不删 | 不删 |
| 13 | `db.py` `_backup_before_migration` | `backups/catalog-pre-migration-*.part` / 正式备份 | `O_CREAT|O_EXCL` 独占创建（`.part`），记录 fstat 身份；复制/quick_check 前后核身份；`_land_backup_noverwrite` 核身份无覆盖落定；失败只 `_discard_own_tmp` 身份一致才删 | 不打开/覆盖已有 `.part`/正式备份；不按路径盲删；身份变化保留外来文件 | 抛错中止迁移，原表未改，外来文件保留 |
| 14 | `db.py` `_rebuild_assoc_table` | 异常关联表改名 `*__legacy_<ts>` | 仅 DB-008 结构修复：先整库备份；旧表保留 legacy 不删；FK-safe 改名（`foreign_keys=OFF` + `legacy_alter_table=ON`）防止子表 REFERENCES 被改写；旧行拷回新表，冲突行留 legacy + attention | 不删除历史表/行；额外未知列不重建（manual 原表不动） | manual/attention，原表不动 |
| 15 | `db.py` 既有非 B1 代码 | 隔离区 `shutil.move`、标签清理 `tp.unlink` 等 | 非 B1 恢复/对账路径（运行期用户显式操作/旧功能），本轮未改动；B1 恢复代码不调用 | 不在本轮修改范围 | — |

### 1.4 新增测试：`tools/verify_db_reconcile_file_safety.py`

15 个场景、145 断言（全部 PASS，exit 0）：
- 外部文件被替换/改写的 9 类 needs_user 场景：
  S1 import_move tmp 外部替换为不同内容；S2 import_copy tmp 外部替换；
  S3 import_move tmp 同身份但内容被改（hash 不符但文件仍存在）；
  S4 import_move tmp 同内容但身份不同；S5 import_move tmp 缺 `tmp_identity`；
  S6 copy_export part 外部替换；S7 final 已存在且 part 是外部文件；
  S8 copy_export part hash 不符但文件仍存在；S9 copy_export part 无身份记录；
  S10 copy_export final 身份未知且 part 存在；S11 import_move 删 src 缺 `src_identity`；
  S12 rename_batch tmp 缺 `tmp_identity`；S13 rename_batch src 缺 `src_identity`。
- 每个失败场景均断言：`startup_gate` 返回 `blocked/recovery_not_converged`；Library factory 未被调用（不进 T11/不迁移）；无 T10 normal 备份且 T3 protect 保留；`.forced_exit.marker` 保留且无 `.db_recovery.json`；原始 DB 身份/大小/sha 不变；schema 不变（无迁移 DDL）；无关根目录文件快照不变；外部文件内容+身份+目录列表快照不变；合法日志字节原样保留（不删除/不改写/不改名）；`_needs_attention.json` 记录 needs_user；`blocked_action` kind `t10_restricted`。
- 场景专项断言：外部 tmp/part/final/src 的内容与身份均保持不变；外部同名文件未被改名/删除（copy_export part/final、rename_batch dst 未创建等）。
- 正向对照：S14 import_copy 自有 tmp（hash+`tmp_identity` 均匹配）可删自有 tmp 回滚并正常收敛（ready）；S15 copy_export 自有 part（hash+`part_identity` 均匹配）可无覆盖落定 final 并正常收敛（ready）。

## 2. P1：对账日志结构完整性

**修复**（`app/core/db_reconcile.py`）
- 新增 `_validate_journal_op()` / `_validate_entry()`，在**任何文件/DB 动作之前**校验：
  1. 日志根必须是 dict；`op_id` 必须为非空字符串；`kind` 必须为字符串；
  2. `entries` 必须是 list（null/缺失/对象/字符串等 → 非法）；
  3. 每个 entry 必须是 dict（null/字符串/数字 → 非法）；
  4. 必要字段按 kind 做类型与内容检查：
     - 公共：`idx` 非负 int（非 bool）、唯一不重复；`state` 必须为允许状态集合；`hash`/`file_hash` 必须 64 位 hex 且二者同时存在时不得冲突；`size`/`width`/`height` 非负 int；`mtime` 数字；`photo_id` 正整数；身份字段（`src_identity`/`tmp_identity`/`part_identity`/`final_identity`/`dst_identity`）只能为 null 或结构合法的 `{volume_serial:int, file_index:int[, created_ns:int]}`；
     - import_move/import_copy：`src`/`dst`(或 `path`) 非空且不同、`tmp` null 或非空字符串、`batch_id` 正整数；
     - rename_batch：`src`/`dst` 非空且不同、`tmp` null 或非空字符串、`photo_id` 正整数；
     - copy_export：`part`(或 `tmp`)/`final`(或 `dst`) 非空且不同；
     - relink：`photo_id` 正整数、`old_path`/`new_path` 非空且不同。
  5. 未知与非法值不会进入 `_reconcile_entry`，不会产生未捕获异常。
- 非法处理：
  - JSON 解析失败：沿用既有行为改名 `.corrupt-<ts>.json` 留证 + `journal_corrupt`；
  - JSON 合法但结构/语义非法（含根非对象、entries null、entry 非 dict/缺字段/类型错/语义非法）：**不改名、不改写、不删除日志**（逐字节保留现场），记录 `journal_invalid` needs_user，**不再处理该日志中的任何 entry**；
  - 任一 entry 进入 needs_user：标记该 entry、停止该日志剩余 entry 处理，**不写回日志、不删除日志**（保留现场），返回 `converged=False/ok=False`；
  - `startup_gate` 显式检查 `converged+ok+无 needs_user` → 返回 `blocked/recovery_not_converged`（不进 T10/T11、不清 forced marker）。

**验证**：`tools/verify_db_reconcile_journal_integrity.py`：25 场景、196 断言全部 PASS（exit 0）
- 场景：entries null；entries 含 null/字符串/数字；entries 为 dict；entry 缺 hash/dst/batch_id/photo_id/idx；字段类型错（idx 字符串、hash 整数、src 数字、batch_id 字符串、state 列表、tmp_identity 字符串）；语义非法（未知 state、重复 idx、hash 格式非法、src==dst、batch_id<=0、op_id 缺失、根为数组、tmp_identity 结构非法）；混合「合法 entry + null entry」（验证第一条 entry 不被处理、tmp 不被删除）。
- 每场景断言：`startup_gate blocked/recovery_not_converged`；factory 未调用；无 normal 备份且 protect 保留；forced marker 保留无恢复标记；DB 身份/sha/schema 不变；无关文件与 media 内容+身份快照不变；日志文件字节逐字节不变（无改名/无 tmp）；attention 记录 `journal_invalid`；`blocked_action kind=t10_restricted`。J25 额外断言合法第一条 entry 的 tmp/src 未动、无 DB 写入、日志原样。

## 3. P1：DB-008 标准结构校验

**修复**（`app/db.py` `_assoc_specs()` / `_assoc_status()`）
- `_assoc_specs()` 为 4 张关联表声明完整标准结构：列名与顺序、字段类型（INTEGER/TEXT）、NOT NULL（0/1）、PK 列及顺序、UNIQUE 约束列集合、外键 `(from, table, to, on_delete, on_update)`、默认值（`datetime('now','localtime')` / `0` / 无）及可补列。
- `_assoc_status()` 核对：列名（含额外未知列检测）、每列类型、NOT NULL、PK 成员与顺序、UNIQUE 约束（`PRAGMA index_list` origin 'u'，忽略 PK 索引）、外键引用表/引用列/ON DELETE/ON UPDATE、默认值；不再只查 PK/FK。
- 状态划分：
  - 缺关键列或存在标准结构之外的额外列（无法安全映射/无损保留）→ `manual`（原表不动，不建空表，登记 `schema_attention` + `_needs_attention_schema.json`）；
  - 类型/NOT NULL/PK 顺序/UNIQUE/FK/ON DELETE/默认值任一异常但关键列齐全 → `rebuild`（先整库备份 → 旧表 legacy 留证 → 标准结构新表 → 逐行拷回；冲突行留 legacy + attention；新表数据可访问）；
  - 仅缺可补列 → `addable`（有数据遇 SQLite 非常量默认限制 → 标准结构重建保数据）；
  - 全部符合 → `ok`；不会把异常表误判为 `ok`。
- 所有修改沿用第二轮「先备份再修改、幂等、无异常无备份」；manual 不触发修改/备份。

**验证**：`tools/verify_db_migration_db008_schema.py`：7 场景、24 断言全部 PASS（exit 0）
- S1 `tags.name` 缺 UNIQUE → 备份（备份无 UNIQUE）→ rebuild → 新表 UNIQUE/type/NOT NULL/PK 标准、legacy 保留 2 行、数据可访问、无 attention、重开幂等；
- S2 `tags.name` 缺 NOT NULL（含 NULL 行）→ 备份（notnull=0）→ rebuild → 新表 NOT NULL+UNIQUE；非空行拷回可访问；NULL 冲突行保留在 legacy 并记录 attention；
- S3 `photo_tags` 缺少必要 NOT NULL → 备份（notnull=0）→ rebuild → 新表 NOT NULL/PK/FK CASCADE 标准、有效行可访问、legacy 保留；
- S4 `collections.created_at` 类型异常（INTEGER 默认 0）→ 备份（type INTEGER）→ rebuild → 新表 TEXT + datetime 默认、数据保留可访问、legacy 保留；
- S5 `photo_tags` 外键 ON DELETE 错（NO ACTION）→ 备份（备份 FK NO ACTION）→ rebuild → 新表双 CASCADE、数据保留可访问、legacy 保留；
- S6 `tags` 额外未知列（含用户数据）→ 无自动修改/无备份，原表 schema+数据原样不动，登记 manual attention + 文件，未误判 ok；
- S7 `tags` 缺 UNIQUE 且有重复 name → 备份（3 行）→ rebuild：新表 2 行、冲突 1 行留 legacy（3 行）+ attention。

## 4. P1：DB-008 备份临时文件所有权

**修复**（`app/db.py` `_backup_before_migration()`、`app/core/db_safety.py`）
- `.part` 通过 `db_safety._exclusive_make_part()` 使用 `O_CREAT|O_EXCL|O_WRONLY|O_BINARY` 独占创建（随机 token，碰撞时追加序号换名重试；绝不打开/覆盖/删除已存在 `.part`）；`fstat` 记录身份。
- 绝不对可能已存在的临时路径直接 `sqlite3.connect`：只有 O_EXCL 成功且 `identity_matches(part, ident)` 才连接写备份。
- Backup API 写入后核身份 → `PRAGMA quick_check` → 再核身份 → `_land_backup_noverwrite()`（落定前后核身份；`os.rename` 无覆盖；目标已存在/并发占用时换唯一名重试，最多 100 次，绝不覆盖已有正式备份）。
- 失败只通过 `_discard_own_tmp(part, ident)` 在身份仍一致时清理自有 `.part`；身份不符/被替换 → 不删除外来文件（不按路径盲删）。
- 顺带对 `db_safety`：`_exclusive_make_part` 增加碰撞序号重试与错误处理；`_land_backup_noverwrite` 落定前/重试中核身份；`prune_normal_backups`/`prune_protect_backups` 改用严格备份命名正则（不删除 pre-migration 备份或外来文件）。

**验证**：`tools/verify_db_migration_backup_ownership.py`：6 场景、13 断言全部 PASS（exit 0）
- S1 固定 uuid 制造同名外来 `.part` 碰撞（模拟崩溃残留）：外来文件字节不变未被删/覆盖；备份改用 `-1` 唯一 `.part` 成功落定且 quick_check ok；仅外来 `.part` 残留；
- S2 正式备份名已存在：已有文件字节不变；新备份落下一个唯一名（`-2.db`）且 quick_check ok；无自有 `.part` 残留；
- S3 落定瞬间并发出现同名目标（`os.rename` 首次注入 racer 创建目标并抛 `FileExistsError`）：racer 文件保留；换唯一名重试成功；quick_check ok；无自有 `.part` 残留；
- S4 备份过程异常（`sqlite3.connect` 打开 .part 前抛 OSError）：失败抛出；自有 `.part` 已清理；无正式备份；
- S5 身份变化（quick_check 前 `.part` 被替换为外来内容后异常）：外来替换文件保留未被删（身份不一致不清理）；无正式备份；
- S6 quick_check 不通过：抛错（quick_check failed）；自有 `.part` 清理；不落定正式备份。

## 5. 验证结果

### 5.1 新增专项验证（4 个脚本，系统 Python 3.14.6，独立临时目录 + 合成库）

| 脚本 | 场景 | 结果 | 原始输出 |
|---|---|---|---|
| `tools/verify_db_reconcile_file_safety.py` | P0 文件删除/改名边界（15 场景） | PASS 145/0，exit 0 | `docs/b1/raw/verify_db_reconcile_file_safety.txt` |
| `tools/verify_db_reconcile_journal_integrity.py` | P1 日志结构/语义完整性（25 场景） | PASS 196/0，exit 0 | `docs/b1/raw/verify_db_reconcile_journal_integrity.txt` |
| `tools/verify_db_migration_db008_schema.py` | P1 DB-008 标准结构校验（7 场景） | PASS 24/0，exit 0 | `docs/b1/raw/verify_db_migration_db008_schema.txt` |
| `tools/verify_db_migration_backup_ownership.py` | P1 DB-008 备份 `.part` 所有权（6 场景） | PASS 13/0，exit 0 | `docs/b1/raw/verify_db_migration_backup_ownership.txt` |

（计数以最终重跑 raw 输出为准，见下节。）

### 5.2 14 个既有 B1 专项验证重跑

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

### 5.3 环境说明（P-3 复跑 / durability 重跑）

首次在 C: 的 `%TEMP%\bt_verify_db_recovery_*` 目录运行 `verify_db_recovery_marker_fail.py` 与
`verify_db_recovery_marker_durability.py` 时，在 TerminateProcess 阶段 4 的
`os.replace` 上偶发 `PermissionError [WinError 5]`（子进程注入点失败；这两个测试的
用户态子进程不 import app 代码，且同一脚本在全新目录上重复数百次通过）。随后用
全新独立临时目录（`D:/tmp2/_b1_fix3/marker_base`、`D:/tmp2/_b1_fix3/dur_base`）
重跑：P-3 `0 failing cells`、durability 16 格 0 失败、exit 0（上表与 raw 为通过
结果；预检测试脚本本身未改动）。

### 5.4 4 个既有回归重跑（`.venv/Scripts/python.exe`，真实平台，未设 `QT_QPA_PLATFORM=offscreen`）

| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_relink.py` | `VERDICT: ALL PASS` | 0 | `docs/b1/raw/regression_verify_relink.txt` |
| `verify_sidecar.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_sidecar.txt` |
| `verify_collections.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_collections.txt` |
| `verify_file_rating.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_file_rating.txt` |

### 5.5 静态扫描

- `tools/check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=115 SKIPPED_STAR_IMPORT=0`
- `tools/check_dead_code.py` → `DEAD_BLOCKS=0 FILES=289`

## 6. 未执行 / 未验证（不当作 PASS）

| 项 | 状态 | 说明 |
|---|---|---|
| 全量既有 verify 脚本（约 100+ 个） | **未执行** | 本轮只重跑 4 个 B1 相关既有回归 |
| 真实 Library 端到端启动 / 真实图库副本迁移 | **未执行** | 按本轮严格限制：未操作真实图库、未在真实库副本上执行迁移；startup_gate 测试仍用 FakeLib 代理 T11 |
| GUI 对话框真窗口截图验收 | **未验证** | `_QtStartupUI`、settings 备份失败提示、DB-008 schema_attention 警告未截图验收 |
| v8 测试 F（双实例并发启动与备份） | **未执行** | 仅模拟落定瞬间并发目标占用 |
| v7 测试 4（对账中途再次退出） | **部分覆盖** | 状态机崩溃续跑 G/H/I/L 与 reconcile 幂等 S8 覆盖同类机制，未按完整脚本单独执行 |
| reconcile 矩阵全部格子 | **部分覆盖** | 成功路径 rename_batch/relink + 新增 file_safety 15 场景与正向 tmp/part 路径已测；import_move/import_copy/copy_export 的全部成功写 DB 分支、os.link 中间态、跨盘 tmp 等未逐格执行 |
| P-1～P-6、P-8 前置测试 | **未重新执行** | 仅引用前轮基线；I(7) 在 marker_fail 重跑中复跑 P-3 |
| F2 操作系统崩溃 / F3 断电 | **未验证** | 本环境不可测；仅 F1 进程崩溃 |
| FAT32 / exFAT / SMB / ReFS | **未执行** | 本机仅 NTFS 卷 |
| 5 万张真实规模性能复测 | **未执行** | 沿用前轮合成基线 |
| 真实旧库结构的 DB-008 迁移 | **未执行** | 仅在合成旧库夹具验证；真实库/副本未触碰 |
| B3 ops_journal 写入端 | **未实施（B3 范围）** | 本轮在读取端要求 entry 记录 `tmp_identity`/`part_identity`/`final_identity`/`src_identity` 才能自动清理/移动；B3 实施时必须按此写入，否则恢复一律 needs_user（安全默认） |

## 7. 尚未解决的 P0 / P1 问题

- **P0：无**（本轮 P0 整改实现并有 15 场景 145 断言专项验证；全部 B1 脚本与既有回归 exit 0）。
- **P1 / 需复审确认**：
  1. **B3 日志写入端契约**：恢复侧现在要求 tmp/part/final/src 身份字段作为归属证明；B3 尚未实施，真实运行期日志若未写这些字段会统一进 needs_user（不会误删，但无法自动收敛）。需复审确认该契约（`tmp_identity`/`part_identity`/`final_identity`/`src_identity` 的字段名与记录时机）。
  2. 真实 Library 集成、真实图库副本 DB-008 迁移未端到端验证（受授权范围限制）。
  3. GUI 对话框与 DB-008 警告未真窗口截图验收。
  4. SHM 仅比存在性口径；T3 protect 在取锁前创建；reconcile 矩阵部分成功路径未逐格覆盖；v8 F 并发未执行；全量约 100+ 既有 verify 未跑。
  5. DB-008 合成异常场景覆盖了 UNIQUE/NOT NULL/类型/FK ON DELETE/额外列/重复数据；未在真实旧库副本上验证。

## 8. 复跑方式

```bash
# 系统 Python 3.14.6（无需 PySide6）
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
