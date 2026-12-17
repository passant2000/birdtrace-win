# B1 / B3 操作日志契约（ops_journal v2）

- 日期：2026-12-16
- 适用范围：B1 恢复模式对账读取端（`app/core/db_reconcile.py`）与 B3 运行时操作日志写入端（`app/core/ops_journal.py` 契约 helper，后续 B3 接入四类文件操作）。
- 依据：V12 `docs/执行规格-41轮审查整改-2026-12-15.md` §3.2.1 B-1 / §3.2.2 / §3.2.3-M / §3.8 + B1 第一～三轮整改。

## 1. 实际代码审查结果（改动前）

> 以下为对当前仓库源码的实际检查结果（非仅依据设计文档）。

### 1.1 B1 恢复读取端（改动前）

- 文件/函数：`app/core/db_reconcile.py` → `reconcile_ops_journal()` / `_validate_journal_op()` / `_validate_entry()` / `_reconcile_entry()` / `_file_owned()`。
- 实际接受的日志字段：
  - 日志级：`op_id`、`kind`、`state`（可选）、`entries`（list）、`meta`（可选）。**不接受** `op_type`、`created_at`、`updated_at`。
  - entry 级：`idx`、`state`、`src`、`dst`/`path`、`tmp`、`part`、`final`、`photo_id`、`batch_id`、`size`、`mtime`、`width`、`height`、`hash`/`file_hash`、`old_path`/`new_path`（relink）、`src_identity`、`tmp_identity`、`part_identity`、`final_identity`、`dst_identity`。**不接受** `expected_hash` 字段名。
  - `entry_hash` 只识别 `hash`/`file_hash`；`copy_export` 的目标字段为 `final`/`dst`，`part`/`tmp`。
- 实际行为（改动前）：
  - `_file_owned()` 已要求“文件存在 + sha256 == 日志 hash + 记录身份匹配（`S.identity_matches`）”，无身份/不匹配 → `needs_user`。
  - `import_move`/`import_copy` 的 `dst 不存在且 tmp+src 存在` 分支只做“删除 tmp 回滚”（需 hash + `tmp_identity`），**不会**在复制完成后把 tmp 落定为 dst（与 V12 §3.2.3 的“tmp hash 匹配 → 完成无覆盖落定 + DB”不一致）。
  - `rename_batch` 的 `dst 存在` 分支**只校验 dst hash**，未验证 dst 的真实文件身份（无法防止用户放入同内容不同文件对象的同名文件）。
  - 状态允许集合：`planned/verified/tmp_renamed/dst_ready/src_deleted/db_updated/tmp_renamed/dst_renamed/files_done/db_done/done/aborted/rolled_back/needs_user`（无 `running/tmp_created/tmp_ready/part_created/part_ready/completed`）。
  - JSON 解析失败 → 改名 `.corrupt-<ts>.json` 留证；结构/语义非法 → 保留日志字节不改写、needs_user；entry 需要人工 → 不改写不删日志；`converged/ok/needs_user` 判定与 `startup_gate` 阻断在第三轮已落地。

### 1.2 B3 运行时写入端（实际现状）

- **当前仓库不存在 ops_journal 写入代码**（`grep ops_journal app/` 只命中 `db_safety.py` 路径常量、`db_recovery.py` 启动调用、`db_reconcile.py` 读取端；V12 也注明 ops_journal 在 test13 中不存在，由 B3 新建）。
- 实际执行文件操作的现有代码（均未写日志/未记录身份/无崩溃恢复状态）：
  - `app/core/importer.py` → `import_files(lib, files, mode, dest_root, ...)`：
    1. 先计算源 hash（`file_hash(f)`，用于去重）；
    2. `mode in ("copy","move") and dest_root`：`_copy_dest()` 选目标名（仅存在性循环编号）；
    3. `mode=="move"` → `shutil.move(str(f), str(target))`；`mode=="copy"` → `shutil.copy2(f, target)`；`ref` 不改文件；
    4. 读取目标 stat/exif，`lib.add_photo(str(target), fh, fsize, fmtime, w, h, batch_id)` 写库；
    5. 异常按单张 `failed += 1`；无日志、无文件身份、无临时文件、无阶段状态、无恢复入口。
  - `app/core/exporter.py` → `plan_ops()` / `execute_plan(ops, action)`：
    1. `plan_ops()` 仅生成内存 `ops: [{src, dst, pair, photo_id}]`（无 hash/identity/op_id）；
    2. `action=="rename"`：若 `_conflict_needs_two_phase()` 为真 → 第一段 `os.rename(src, tmp)`（`tmp = <stem>.__bt<pid>_<i><suffix>`），第二段 `os.rename(tmp, dst)`；否则 `os.rename(src, dst)`；
    3. `action=="copy"`：`os.makedirs(parent)` + `shutil.copy2(src, dst)`；
    4. 返回内存 `done/failed`；之后 `apply_rename_to_db(lib, done)` 按 `photo_id` 单独 `UPDATE photos SET path...` 并 commit；
    5. 无文件身份（`current_identity` 未使用）、无 ops_journal、无 fsync/无覆盖原语、崩溃无对账状态。
  - 其它现有文件操作（`app/db.py` `quarantine_move()` / `quarantine_restore()` 的 `shutil.move`、`app/core/data_pack.py` 的 `os.replace` 等）同样没有 ops_journal/身份记录；不属于四类契约操作，本轮未改。
- 文件身份取得时机（现状）：B3 四类操作路径**没有任何身份获取**；`db_safety.current_identity()` 仅在 B1 恢复/备份/状态机使用。
- 日志状态持久化顺序（现状）：不存在。
- 原子写入机制（现状）：`app/core/db_safety.py` 的 `write_new_atomic(target,data)`（唯一 tmp + `O_CREAT|O_EXCL` + fstat 身份 + write+fsync + 无覆盖 `os.rename`）与 `write_replace_atomic(target,data)`（唯一 tmp + `os.replace` 替换自有日志文件）可用于日志持久化；本轮新 `app/core/ops_journal.py` 已复用二者。崩溃后只会留下完整旧版或完整新版，不会出现半截 JSON；失败只清理身份一致的自有 tmp。

### 1.3 本轮落实的代码改动

- 新增 `app/core/ops_journal.py`：统一字段/状态常量、`validate_journal_op()`/`validate_entry()`、`entry_hash()`、`file_owned()`，以及 B3 写入 helper：
  `create_operation` / `start_operation` / `load_operation` / `save_operation` / `set_op_state` / `set_entry_state` / `record_src_identity` / `exclusive_create_temp` / `create_temp_and_record` / `record_file_identity` / `verify_copy_complete` / `verify_and_record_final` / `rename_file_verified` / `finish_operation` / `delete_completed_journal`。
- `app/core/db_reconcile.py`：读取端改用 `ops_journal` 的统一校验/别名/状态集合；补全四类操作的崩溃恢复分支（import tmp 完整校验后落定、dst/final 身份验证、rename 落定后新路径身份验证、copy_export part/final 分别核验、`needs_user` 状态整份日志阻断）；旧字段别名与终态日志兼容。
- 未改动 importer/exporter/db.py 的既有运行时文件操作行为（B3 全量接入属 B3 批次；本轮交付契约 + 写入 helper + B1 读取兼容，不修改无关模块）。

## 2. 统一日志契约（ops_journal v2）

### 2.1 日志级字段（顶层 JSON）

| 字段 | 类型 | 必需性 | 说明 |
|---|---|---|---|
| `contract_version` | int ≥1 | 新日志必需（`2`）；旧日志缺失容忍 | 契约版本 |
| `op_id` | str（`[A-Za-z0-9._-]{1,128}`） | 必需 | 唯一操作 ID；文件名 `<库>/ops_journal/<op_id>.json` |
| `op_type` | str：`import_move`/`import_copy`/`copy_export`/`rename_batch`/`relink` | 必需（新日志）；旧日志兼容 `kind`，两者同时存在必须相同 | 操作类型 |
| `state` | str，操作级状态（见 2.3） | 新日志必需；旧日志可缺省 | 操作整体状态 |
| `created_at` | ISO-8601 UTC 字符串（`YYYY-MM-DDTHH:MM:SSZ`） | 新日志必需；首次创建后不可变；旧日志缺失容忍 | 创建时间 |
| `updated_at` | 同上字符串 | 新日志必需；每次原子持久化更新；旧日志缺失容忍 | 最近更新时间 |
| `entries` | list | 必需 | 至少一条 entry（新写入；旧日志空/非法按规则处理） |
| `meta` | object 或 null | 可选 | 附加信息（不得取代上述字段） |

### 2.2 entry 级字段

| 字段 | 类型 | 必需性/阶段 | 说明 |
|---|---|---|---|
| `idx` | 非负 int（非 bool，同日志内唯一） | 必需 | entry 序号 |
| `state` | str（见 2.3） | 必需 | entry 状态 |
| `src` | 非空路径 str | import_move/import_copy/rename_batch 必需；copy_export 由写入端记录（读取端容忍缺省）；relink 用旧 `old_path`/`new_path` | 源文件路径 |
| `dst` | 非空路径 str | import_move/import_copy/rename_batch/copy_export 必需（copy_export 旧别名 `final`；import/rename 旧别名 `path`） | 最终目标路径 |
| `tmp` | 路径 str 或 null | import_move/import_copy 可选（无 tmp 的同卷直接改名可为 null/缺省）；rename_batch 两阶段时必需；copy_export 旧别名同 `part` | 操作创建的临时文件路径 |
| `part` | 路径 str 或 null | copy_export 必需（一旦创建 part；旧别名 `tmp`） | 导出半成品临时路径 |
| `expected_hash` | 64 位 hex sha256 str | 非终态 entry 必需（新日志统一名；旧别名 `hash`/`file_hash`，同时存在必须一致） | 预期内容 hash（源文件/复制内容/改名不变；完整 SHA-256） |
| `db_file_hash` | 非空 str | 可选（B3 运行时接入写入；旧日志/单元测试缺省时回退 `expected_hash`） | 写入/匹配 `photos.file_hash` 的现有应用文件指纹（如 `media.file_hash` 的 40 位 SHA-1）；B1 恢复用它比对 DB 行与受限 INSERT，不改变现有数据库字段语义 |
| `src_identity` | `{volume_serial:int, file_index:int[, created_ns:int]}` 或 null | `planned` 阶段可为 null/缺省；`verified` 起必需（新写入契约）；旧日志缺失不伪造 | 锁内复验源文件后记录的真实身份 |
| `tmp_identity` | 同上身份对象或 null | 仅在本次操作**独占创建 tmp 后**记录；tmp 存在时执行删除/改名/落定前必需；copy_export 旧别名兼容 `tmp_identity` | tmp 文件对象身份 |
| `part_identity` | 同上身份对象或 null | 仅在本次操作**独占创建 part 后**记录；copy_export part 存在时必需 | part 文件对象身份 |
| `final_identity` | 同上身份对象或 null | 仅在重命名/落定完成并**读取新路径真实身份且与预期对象一致后**记录；copy_export final 归属/rename_batch dst 归属/import dst 归属可依据；旧别名 `dst_identity` | 最终落定文件对象身份 |
| `size`/`mtime`/`width`/`height` | 数值（size/width/height 非负 int，mtime 数值） | 可选（受限 INSERT 时使用；缺失取 dst 实测 size/mtime） | 照片元信息 |
| `photo_id` | 正整数或 null | relink 必需；rename_batch 照片行必需（同名成对 RAW/JPG 附属文件 entry 可缺省/null，无 DB 行）；import 可选 | 关联照片 |
| `batch_id` | 正整数 | import_move/import_copy 必需 | 导入 batch（受限 INSERT 条件） |
| `old_path`/`new_path` | 非空路径 str | relink 必需（兼容旧格式） | relink 路径 |
| `actual_photo_id` | 正整数 | 仅恢复/写入 DB 后由 `INSERT lastrowid` 产生 | 受限 INSERT 实际 id 回写 |
| `created_at`/`updated_at`（entry 级） | 非空字符串 | 可选（若存在必须合法） | entry 级时间戳（写入端可写） |

#### 各操作字段使用矩阵

| 操作 | 必需路径/hash | 必需身份（执行动作前） | 阶段产生的身份 | 建议 canonical entry 状态 |
|---|---|---|---|---|
| `import_copy` | `src,dst,tmp?,expected_hash,batch_id` | 落定/注册前需 `src_identity` + `tmp_identity`（有 tmp 时）；dst 已存在时需 `final_identity`/`dst_identity`/`tmp_identity`/`src_identity` 之一匹配 | `src_identity`（verified）→ `tmp_identity`（独占创建后）→ `final_identity`（rename 后） | `planned → verified → tmp_created → tmp_ready → dst_ready → done` |
| `import_move` | 同上 | 同上；补删 src 前需 `src_identity` 与当前 src 匹配 | 同上 | `planned → verified → (tmp_created → tmp_ready) → dst_ready → src_deleted → db_done → done` |
| `copy_export` | `src?,dst,part,expected_hash` | part 落定/清理前需 `part_identity`/`tmp_identity` 且 hash 匹配；final 存在时需 `final_identity`/`dst_identity`/`part_identity` 且 hash 匹配 | `src_identity`（writer 记录）→ `part_identity`（独占创建后）→ `final_identity`（rename 后，实际读取 dst） | `planned → verified → part_created → part_ready → dst_ready → done` |
| `rename_batch` | `src,dst,expected_hash[,photo_id,tmp]`（`photo_id` 对成对附属文件可缺省/null） | src→tmp 或 src→dst 前需 `src_identity`；tmp→dst 前需 `tmp_identity`（或崩溃后以当前 tmp 身份==`src_identity` 验证）；dst 存在时需 dst 真实身份==`final_identity`/`dst_identity`/`tmp_identity`/`src_identity` 之一 | `src_identity` → `tmp_identity`（两阶段）→ `final_identity`（dst 实际 stat） | `planned → verified → tmp_renamed? → dst_renamed → files_done → db_done → done` |

### 2.3 状态集合

- 操作级 `state`：`planned` → `running` → `completed`（成功全部 entry done）；安全中止 `aborted` / `rolled_back`；人工介入 `needs_user`。
- entry 级 canonical：`planned`、`running`、`verified`、`tmp_created`、`tmp_ready`、`part_created`、`part_ready`、`dst_ready`、`src_deleted`、`tmp_renamed`、`dst_renamed`、`files_done`、`db_done`、`db_updated`、`done`、`completed`、`aborted`、`rolled_back`、`needs_user`。
- 历史兼容：接受 V12 旧状态名（`verified`/`dst_ready`/`src_deleted`/`tmp_renamed`/`dst_renamed`/`files_done`/`db_done`/`db_updated`/`done` 等）；未知状态值 → 日志语义非法（needs_user，保留现场）。
- 终态 entry（`done`/`aborted`/`rolled_back`）：B1 不执行文件/DB 动作，不要求身份字段（旧日志兼容清理）。

### 2.4 文件身份记录规则

1. 身份格式固定为 `db_safety.current_identity()` 返回的 `{volume_serial, file_index[, created_ns]}`（卷序列号 + file index；能读取时含创建时刻），必须对应真实文件对象的 `stat`/`fstat` 结果。
2. **临时文件（tmp/part）**：必须由本次操作 `O_CREAT|O_EXCL|O_WRONLY|O_BINARY` 独占创建（路径已存在即失败，绝不覆盖）；创建后对同一 `fd` 执行 `fstat` 取身份（`exclusive_create_temp()`），再持久化 `tmp_identity`/`part_identity`（`create_temp_and_record()` 保证先落盘身份再返回 fd 写内容）；不允许仅凭路径存在或旧路径身份记录身份。
3. **源文件**：取锁后复验身份 + size + 完整 hash（`record_src_identity()`；hash 不匹配/身份读不到 → 抛 `IdentityError`，不记录旧/伪造身份），验证通过才持久化 `src_identity` 并把 entry 置 `verified`。
4. **复制完成**：重新计算实际复制出的 tmp/part 内容 hash 必须 == `expected_hash`，且再次 `identity_matches(path, tmp_identity/part_identity)`（防止中途被替换）；不通过 → `verify_copy_complete()` 抛 `IdentityError`，不推进状态。
5. **重命名/落定后**：必须从**新路径**重新 `stat` 读取身份（`require_identity(dst)`），并与预期文件对象身份（`tmp_identity`/`part_identity`/`src_identity`）逐项比较；一致才把**新路径读到的身份**写入 `final_identity`（`verify_and_record_final()`；`expected_identity` 必填）。不得直接把旧路径身份照抄成新文件身份，不得仅凭目标路径存在认定成功。
6. **身份无法读取/字段缺失/身份不匹配**：写入端不得伪造或继续依赖；恢复端一律 `needs_user`，不删除/不覆盖/不改名/不写 DB；保留日志与全部文件现场。

### 2.5 日志持久化顺序（核心原则）

> **先完成文件对象身份确认，再持久化对应身份字段；身份字段可靠落盘后，才允许恢复流程依赖它执行破坏性清理/移动动作。**

统一写入顺序（所有操作）：
1. 预计算 `expected_hash`（读取源文件，不改文件）→ `create_operation()` 独占创建 `<op_id>.json`（`write_new_atomic`：唯一 tmp + fsync + 无覆盖 rename；`state=planned`，`created_at/updated_at`）。
2. `start_operation()` → `state=running`（原子 replace 更新）。
3. 锁内复验源：`record_src_identity()` → 持久化 `src_identity` + `state=verified`（原子更新）。
4. 需要 tmp/part 时：`exclusive_create_temp()`（O_EXCL）→ fstat 身份 → `create_temp_and_record()`/`record_file_identity()` 持久化 `tmp_identity`/`part_identity`（身份先于后续复制完成/破坏性依赖落盘）→ 写入/复制数据 → flush+fsync → 关闭。
5. 复制完成：`verify_copy_complete()` 校验 hash + 身份 → 持久化 `state=tmp_ready`/`part_ready`。
6. 落定：`os.rename(tmp/part, dst)` 无覆盖（目标存在即失败，不删除对方；`rename_file_verified()` 先核源身份）→ `restore_created_time()`（对抗 NTFS tunneling 对新路径创建时刻的改写）→ 新路径 `stat` 身份核验 + hash 核验 → `verify_and_record_final()` 持久化 `final_identity` + `state=dst_ready`/`dst_renamed`。
7. DB 写入/收尾（import 受限 INSERT 或正常 DB 写入、rename_batch `UPDATE photos.path` 旧值条件、relink 等）→ 持久化 `actual_photo_id`/entry `done`。
8. 全部 entry 终态 → `finish_operation()` 持久化 `op.state=completed/aborted/rolled_back`；`delete_completed_journal()` 仅允许删除所有 entry 终态且 op 终态的日志。
- 任何一次日志写入失败：`save_operation()` 抛 `JournalError`，旧日志保持完整（不会出现半截/矛盾日志）；写入端不得在身份字段未可靠落盘时继续依赖该身份做清理/移动。
- 崩溃发生在任一步：日志只会是旧完整版本或新完整版本；恢复端按 §4 矩阵依据“磁盘事实 + 已持久化身份字段”判定继续/回滚/needs_user。

## 3. 四类操作正常执行时序（写入端 + 状态/字段变化）

### 3.1 import_copy
1. `planned`：`op_type=import_copy`，entry `src,dst,tmp,expected_hash,batch_id,state=planned`；无身份字段。
2. `running`：`start_operation`。
3. `verified`：`record_src_identity` 写入 `src_identity`（并核 hash）。
4. `tmp` 独占创建：`create_temp_and_record(..., field="tmp_identity", path_field="tmp")` → 写入 `tmp` 路径 + `tmp_identity`（state 仍 verified；可置 `tmp_created`）。
5. 复制内容到 tmp，flush/fsync，关闭；`verify_copy_complete(...)` → 校验 hash+身份 → `state=tmp_ready`。
6. `rename_file_verified(tmp → dst, expected_identity=tmp_identity, state="dst_ready")`：无覆盖 rename → 读取 dst 身份必须 == tmp_identity → 写 `final_identity` + `state=dst_ready`。
7. DB 补登记/写入（`photos` INSERT）→ 回写 `actual_photo_id` → `state=done`；全部 entry done → `finish_operation`（completed）→ 删日志；`src` 永不动。

### 3.2 import_move
1. `planned`：entry `src,dst,tmp?,expected_hash,batch_id,state=planned`（同卷直接改名可无 tmp/`tmp=null`；跨盘用 tmp）。
2. `verified`：`src_identity` 持久化。
3. 同卷：`rename_file_verified(src → dst, expected_identity=src_identity, state="dst_ready")`；读取 dst 身份==src_identity 并写 `final_identity`。
   跨盘：独占创建 tmp→`tmp_identity`→复制→`verify_copy_complete`→`tmp_ready`→`rename_file_verified(tmp→dst, expected_identity=tmp_identity)`→`final_identity`/`dst_ready`。
4. DB 登记/写入。
5. 删除 src：仅当 dst 已校验（hash+身份）且当前 src hash==expected_hash 且当前 src 身份==`src_identity` 才允许 `os.remove(src)`（`_safe_remove_src`）；否则不删。
6. `state=done`；全部 done → completed → 删日志。

### 3.3 copy_export
1. `planned`：entry `src?,dst,part,expected_hash,state=planned`（`src` 供写入端验证源；`dst` 为最终导出名，旧别名 `final`；`part` 为半成品名）。
2. `verified`：写入端记录 `src_identity`（核源 hash）。
3. 独占创建 part → `part_identity` 持久化（`create_temp_and_record`）→ 复制/写出数据→fsync→关闭→`verify_copy_complete`（hash+身份）→ `state=part_ready`。
4. `rename_file_verified(part → dst, expected_identity=part_identity, state="dst_ready")`：读取 dst 身份==part_identity、hash 匹配、写 `final_identity`；不覆盖已有 dst。
5. `state=done`；全部 done → completed → 删日志。不改 DB、不动 src。

### 3.4 rename_batch
1. `planned`：每个 entry `src,dst,expected_hash,photo_id[,tmp]`、state planned。
2. `verified`：逐条 `record_src_identity` 记录 `src_identity`（hash 不匹配即不记录/不动作）。
3. 冲突两阶段（可选）：`os.rename(src, tmp)` 无覆盖 → 读取 tmp 真实身份并核验 == `src_identity` → `record_file_identity(tmp, "tmp_identity", expected_identity=src_identity, path_field="tmp")` → `state=tmp_renamed`；然后 `rename_file_verified(tmp → dst, expected_identity=tmp_identity, state="dst_renamed")`。
   无冲突直接：`rename_file_verified(src → dst, expected_identity=src_identity, state="dst_renamed")`。
4. 全部文件名落定 → `files_done`；DB 更新 `UPDATE photos SET path=dst WHERE id=? AND path=src`（含 raw_path 同步）→ `db_done`/`done`。
5. 全部 done → completed → 删日志。

## 4. 四类操作崩溃恢复矩阵（B1 读取端当前实现）

图例：`nu` = needs_user（保留全部文件与日志、不改写日志、不删日志、startup_gate blocked/recovery_not_converged）；`自动` = 仅当下列身份条件全部满足才允许自动动作。

### 4.1 import_move / import_copy

| 崩溃/磁盘事实 | 日志状态/字段 | 恢复动作 | 身份验证条件 | 自动清理/移动允许？ | needs_user 条件 |
|---|---|---|---|---|---|
| 日志刚创建，src 在，tmp/dst 不存在 | planned/verified（无 identity 也可） | 关闭操作（文件未动） | 无文件动作 | 仅删日志（无文件操作） | 旧日志状态矛盾/未知状态 |
| src 被外部修改（hash != expected_hash） | 任意 | 不动作，nu | 不通过 | 否 | 是（原路径新文件/被修改） |
| tmp 不存在/被用户占用但日志有 tmp 路径？ | — | 不动作 | — | 否 | 处理 dst 占用/未知状态 |
| tmp 存在，日志无 `tmp_identity`（旧日志或身份写入前崩溃） | 无 tmp_identity | nu，保留 tmp/src/dst | 无法证明 tmp 归属 | 否（绝不删除/改名未知 tmp） | **是** |
| tmp 存在，`tmp_identity` 与当前 tmp 不匹配（同内容不同文件对象/被替换） | tmp_identity 旧对象 | nu，保留 tmp/src | 身份不匹配 | 否 | **是** |
| tmp 存在，hash != expected_hash（复制未完成/被改写） | tmp_identity 可能匹配 | nu，保留 tmp/src | hash 不匹配 | 否（第三轮 P0 要求 hash 不符不删） | **是** |
| tmp 存在，hash == expected_hash 且身份匹配，src 在且 hash/`src_identity` 匹配，dst 不存在 | 任意（含 tmp_created/tmp_ready/verified；身份已落盘） | **自动落定 tmp→dst（无覆盖）→ 读取 dst 身份==tmp_identity + hash → 写 final_identity/dst_ready → DB 登记**（import_move 随后校验并删 src） | tmp: hash + tmp_identity；src: hash + src_identity；dst 不存在；rename 后 dst 身份==tmp_identity | 允许移动自己的已验证 tmp 到不存在 dst；允许删已验证 src（import_move） | src 缺/身份不匹配/哈希不符；dst 已存在（外部占用） |
| dst 已存在，hash 匹配但无任何身份字段（旧日志） | 无 final/dst/tmp/src_identity | nu，保留 dst/src | 无法证明 dst 是本操作文件 | 否 | **是**（不凭路径/内容认领） |
| dst 已存在，hash 不匹配 | 任意 | nu，不动 dst/tmp/src | hash 不匹配 | 否 | **是**（目标被其他文件占用） |
| dst 已存在，hash 匹配且身份==`final_identity`/`dst_identity`/`tmp_identity`/`src_identity` 之一 | 已记录匹配身份 | 若 DB 无记录：受限 INSERT（batch 存在/path 不存在/hash 匹配）；若 DB 有记录：收尾；import_move 当前 src hash/身份匹配时删 src | dst: hash + 身份；src 删除: hash + src_identity（无临时文件时要求 dst 身份==src_identity 且 samefile） | 允许补登记 DB；允许按身份删 src | batch 缺失/path 冲突/DB row hash 不一致/src 身份不明 |
| tmp 与 src 同时存在但 tmp 无法证明（外部/缺失身份/哈希不符） | 同上 | nu | — | 否 | **是**（不能凭路径删除 tmp） |
| import_move 跨盘：src 与 dst 同时存在、dst 身份==tmp_identity/final_identity、src hash+src_identity 匹配 | tmp_ready/dst_ready | 补 DB 登记 → 校验并删 src | dst: tmp/final identity + hash；src: src_identity + hash | 允许删已验证 src；不删 dst | src hash 相同但 `src_identity` 缺失/不匹配；dst 身份不符 |
| import_move 同卷直接改名后崩溃：src 不存在、dst 身份==src_identity、hash 匹配 | verified + src_identity | 补 DB 登记 → done | dst 真实身份==src_identity + hash | 允许 DB 写入/删日志 | src 与 dst 同时存在且不同身份（冲突）；dst 身份不符 |
| 旧日志（`kind`/`hash`/`path` 等别名）缺身份字段且需要文件动作 | 旧字段 | nu，不跳过、不提取路径归属、不改写/不删日志 | — | 否 | **是** |
| entry 已 done/aborted/rolled_back | 可不含 hash/身份 | 跳过，不动作；全部终态→清理日志 | 无 | 仅删终态日志 | 非终态字段非法/未知状态 |

### 4.2 copy_export

| 崩溃/磁盘事实 | 日志状态/字段 | 恢复动作 | 身份验证条件 | 自动清理允许？ | needs_user 条件 |
|---|---|---|---|---|---|
| part 不存在、dst 不存在 | 任意 | 关闭操作（未导出） | 无 | 仅删日志 | 无 |
| part 存在，无 `part_identity`（身份写入前崩溃/旧日志） | 无身份 | nu，保留 part | 无法证明 part 归属 | 否 | **是** |
| part 存在，hash != expected_hash（复制未完成/被改写） | part_identity 可能匹配 | nu，保留 part（不再“坏 part 自动删”） | hash 不匹配 | 否 | **是** |
| part 存在，身份 != 当前 part（被替换） | part_identity 旧对象 | nu，保留 part | 身份不匹配 | 否 | **是** |
| part 存在，hash+身份均匹配，dst 不存在 | part_created/part_ready 等 | **自动无覆盖 rename part→dst → 读取 dst 身份==part_identity + hash → 写 final_identity → done** | part: hash + part_identity；rename 后 dst 身份==part_identity | 允许移动自己的已验证 part | dst 并发出现/rename 失败/identity 不一致 |
| dst 已存在，无任何身份字段（旧日志） | 无 final/part identity | nu，保留 dst/part | 无法证明 dst 是本操作文件 | 否 | **是** |
| dst 已存在，hash != expected_hash（外部其他文件） | 任意 | nu，不删 dst、不删 part | hash 不匹配 | 否 | **是** |
| dst 已存在，hash 匹配但 `final_identity`/`dst_identity`/`part_identity` 与当前 dst 不匹配 | 身份不匹配 | nu，不删 dst/part | 身份不匹配（同内容不同文件对象也不认） | 否 | **是** |
| dst 已存在，hash+身份匹配（`final_identity`/`dst_identity`/`part_identity`），part 不存在 | 匹配 | 已导出完成 → done | dst: hash + 身份 | 允许删日志 | 无 |
| dst 已存在且验证通过，part 同时存在 | 匹配 | 仅当 part 也 hash+`part_identity`/`tmp_identity` 匹配时清理自有 part；否则 nu | dst + part 双验证 | **仅**双验证通过才删 own part | part 外部/身份不明/hash 不符/`part_identity` 缺失 → **是** |

### 4.3 rename_batch

| 崩溃/磁盘事实 | 日志状态/字段 | 恢复动作 | 身份验证条件 | 自动清理/改名允许？ | needs_user 条件 |
|---|---|---|---|---|---|
| src 存在，tmp/dst 不存在 | planned/verified | 若 src hash+`src_identity` 匹配：可继续 rename（无覆盖）→ dst 身份==src_identity + hash → final_identity/dst_renamed；否则 nu | src hash + src_identity | 允许移动已验证 src 到不存在 dst | src hash 不符/无 src_identity/身份不符；dst 冲突 |
| src 不存在，tmp 存在，dst 不存在，无 tmp/src 身份 | 无身份 | nu，保留 tmp | 无法证明 tmp 归属 | 否 | **是** |
| tmp 存在，`tmp_identity` 匹配（或崩溃在 tmp_identity 落盘前但当前 tmp 身份 == `src_identity`）且 hash 匹配 | verified/tmp_renamed | 无覆盖 rename tmp→dst → 读取 dst 身份==预期身份 + hash → 写 final_identity/dst_renamed → DB 更新 | tmp hash + tmp_identity（或 src_identity 验证新路径同一对象） | 允许移动已验证 tmp | src 与 tmp 同时存在；身份/hash 不符；dst 占用 |
| src 被外部修改（hash != expected_hash） | 任意 | nu，不改名 | hash 不匹配 | 否 | **是** |
| dst 已存在，无身份字段（旧日志/无记录） | 无 identity | nu，保留 dst/src | 无法证明 dst 是本操作文件 | 否 | **是**（不能仅凭目标路径存在认定改名成功） |
| dst 已存在，hash 匹配但身份与 `final_identity`/`dst_identity`/`tmp_identity`/`src_identity` 均不匹配（用户同内容其他文件） | 身份不匹配 | nu，保留 dst；DB path 不变 | 身份不匹配 | 否 | **是** |
| dst 已存在，hash != expected_hash | 任意 | nu，保留 dst/src | hash 不匹配 | 否 | **是** |
| dst 已存在，hash+身份匹配（final/dst/tmp/src_identity），src/tmp 不存在 | dst_renamed/files_done | 按 DB path：若 path==src 且 hash 匹配 → 带旧值条件 `UPDATE path=dst`（RAW raw_path 同步）；若 path==dst → done；否则 nu | dst: hash + 身份；DB row: id + path 旧值 + hash | 允许 DB 更新；不改动文件 | DB photo_id 缺失/path 既非 src 也非 dst/旧值条件失败 |
| src 与 dst 同时存在（内容相同/不同） | 任意 | nu，两边都不删不改 | — | 否 | **是**（不替用户决定保留哪份） |
| 旧日志（`kind`/`hash`）缺身份字段且 dst 存在或需要改名 | 旧字段 | nu，保留全部文件/日志，不跳过处理 | 无 | 否 | **是** |
| entry 已 done/aborted/rolled_back | 可缺字段 | 跳过；终态清理日志 | 无 | 仅删终态日志 | 非终态非法字段 |

### 4.4 通用 needs_user / 失败规则

- 任一 entry 需要人工：entry 置 `needs_user`（仅内存，不写回日志）、写 `_needs_attention.json`、停止该日志其余 entry、不写回/不删除日志、`converged=False/ok=False`、`startup_gate` blocked/recovery_not_converged（不 T10 正常备份、不 T11 Library/迁移、保留 forced marker 与 T3 protect 备份）。
- op 级或任一 entry 预置 `state="needs_user"`：整份日志不处理任何 entry、不写回/不删除、blocked（`needs_user_state`）。
- 恢复动作失败（身份核验后 rename 失败/删除失败/DB 旧值条件失败）→ 保留现场，不把失败当成功。

## 5. 旧日志兼容规则

1. 旧字段别名（读取端继续接受）：
   - `kind` ↔ `op_type`（同时存在必须一致；不一致 → 结构非法 needs_user）；
   - `hash` / `file_hash` ↔ `expected_hash`（同时存在必须一致）；
   - `path`（import/rename）与 `final`（copy_export）↔ `dst`；
   - `tmp`（copy_export）↔ `part`；relink 的 `old_path`/`new_path` 保持旧格式；
   - 缺失 `created_at`/`updated_at`/`contract_version` 容忍（不因为旧格式无时间戳跳过未完成操作）。
2. 缺少身份字段的旧日志：
   - **绝不伪造身份、绝不根据路径存在与否推断文件归属**；
   - 需要删除/移动/落定/认定目标成功的未完成旧日志一律 `needs_user`，保留日志字节、全部相关文件、不跳过（不静默忽略）；
   - 仅无任何文件副作用（planned 且 src 在、tmp/dst 不存在）的旧日志可按无副作用关闭；文件未动。
3. 已完成/已回滚/已明确终止的历史日志：
   - entry `state ∈ {done, aborted, rolled_back}` 仅要求 `dict/idx/state`（旧字段缺失不阻断），恢复端不执行文件/DB 动作；若全部 entry 终态则写回/删除日志（终态历史清理）；
   - 混合日志中存在终态 entry 与 unfinished 旧日志 entry：终态跳过，未完成缺身份 entry → needs_user。
4. `needs_user` 状态（op/entry）优先于一切自动动作，不自动恢复继续。

## 6. 实现位置与测试对应

| 契约内容 | 代码位置 | 测试 |
|---|---|---|
| 契约校验/别名/状态/归属证明 | `app/core/ops_journal.py`（`validate_journal_op`, `validate_entry`, `entry_hash`, `file_owned`） | `tools/verify_ops_journal_writer.py` W4；`verify_db_reconcile_journal_integrity.py` |
| 写入 helper/身份/原子持久化 | `app/core/ops_journal.py`（`create_operation`, `start_operation`, `record_src_identity`, `exclusive_create_temp`, `create_temp_and_record`, `record_file_identity`, `verify_copy_complete`, `verify_and_record_final`, `rename_file_verified`, `finish_operation`, `delete_completed_journal`） | `tools/verify_ops_journal_writer.py` W1/W2/W3/W5 |
| B1 读取端四类操作恢复/兼容 | `app/core/db_reconcile.py`（`_reconcile_entry`, `reconcile_ops_journal`） | `tools/verify_ops_journal_recovery.py` R1–R14b；`verify_db_reconcile_file_safety.py`；`verify_db_reconcile_convergence.py`；`verify_db_startup_gate.py` |

## 6.1 第五轮实际接入状态（2026-12-17）

- `app/core/importer.py` 的 `import_files()`（mode copy / move + dest_root）已真实接入：
  - copy → `import_copy` 日志：planned → running → verified(src_identity) →
    独占 tmp + tmp_identity → 复制到 tmp → 校验 hash+身份(tmp_ready) →
    无覆盖落定 dst + 新路径身份校验(final_identity/dst_ready) → DB → done →
    completed → 删除日志；
  - move 同卷 → 直接无覆盖 rename（src_identity → dst 新路径身份 final_identity）→ DB；
  - move 跨盘 → tmp 复制/校验/落定（tmp_identity/final_identity）→
    `delete_verified_source`（同时确认目标身份/hash + 源 hash/src_identity
    仍匹配才删源）→ DB；不再使用 `shutil.move` 作为安全恢复方案。
  - 失败清理只删身份已证明的自有 tmp；目标被外部占用标 needs_user 保留现场；
    运行中崩溃（SystemExit/进程终止）日志保留由 B1 恢复。
- `app/core/exporter.py` 的 `execute_plan(ops, action, lib=..., root=...)` +
  `apply_rename_to_db(lib, done)` 已真实接入（`app/ui/export_dialog.py`
  `_ExportWorker` 传入 `lib`）：
  - copy → `copy_export` 日志（每 entry 独立 part + part_identity + final_identity），
    完成后清理；失败只清自有 part/标 needs_user；崩溃由 B1 恢复；
  - rename → `rename_batch` 日志（每文件 entry；成对文件无 photo_id；
    两阶段 tmp_identity；每次改名验证新路径身份；DB 更新在
    `apply_rename_to_db` 用同一事务两阶段临时 path 更新避免 UNIQUE
    冲突，带旧值条件，成功后才标 entry done，全部终态后清日志）；
  - 无 lib/root 的旧 API 调用保留兼容旧路径（不写日志，供旧单测/直接调用）。
- 详细时序/状态矩阵、测试与 B1 兼容说明见
  `docs/b1/B1-round5-journal-integration-report-2026-12-17.md`。

## 7. 尚未解决 / 后续 B3 事项

1. **其它非四类文件操作**：`app/db.py` 隔离区 `shutil.move`、`data_pack.py` 等尚未接入 ops_journal（本轮范围仅四类：import_copy/import_move/copy_export/rename_batch）。
2. 旧日志兼容只覆盖读取端能安全处理的范围；无法证明身份/归属的未完成旧日志按契约进入 `needs_user`（不会自动清理）。
3. B1 读取端 `relink` 仍保持旧字段（`old_path/new_path`）；四类操作之外的其它文件操作（隔离区/数据包等）不在本轮契约。
4. 未执行项见第四轮测试报告（真实库/GUI/全量回归等）。
