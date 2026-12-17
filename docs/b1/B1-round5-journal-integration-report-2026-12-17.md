# B1 第五轮整改报告：将 ops_journal v2 真正接入四类文件操作

- 日期：2026-12-17
- 依据：V12 执行规格 + B1 第一～四轮整改 + ChatGPT 对第四轮 `b1-review` 的复审
- 范围：只解决四类真实文件操作（import_copy / import_move / copy_export / rename_batch）与 ops_journal v2 的接入闭环；不开始 B2–B6；不合并 main；不操作真实图库；不改变现有数据库架构/产品正常路径行为；不增加 PhotoSpecies/Sighting 表
- 契约文档：`docs/b1/B1-B3-ops-journal-contract-2026-12-16.md`
- 第四轮 commit：`e783ec5ab2c5c6e5b78e7d01ad6d86257adce19a`（b1-review）/ `430c192337c7961bd8ba1ad316e6db27b2d3eda9`（b1-db-safety）；本轮 commit 见最终交付说明
- 原始输出：`docs/b1/raw/*.txt`（含 `EXIT_CODE=`）

## 1. 实施前实际代码审查结果

### 1.1 `app/core/importer.py` — `import_files()`

- 签名：`import_files(lib, files, mode="ref", dest_root=None, region_id=None, spot_id=None, auto_spot=True, progress_cb=None, should_stop=None)`。
- 入口/调用点：
  - `app/ui/import_page.py` → `ImportThread.run()` → `import_files(self.lib, self.files, self.mode, self.dest, ...)`；`request_stop()` 置 `_stop` → `should_stop` 回调；`ImportPage._launch_import` 启动线程。
  - 测试/工具：`tools/verify_sidecar.py`、`verify_file_rating.py`、`verify_relink.py`、`verify_file_rating.py`、`verify_import_enh.py`、`make_sample_library.py` 等。
- 文件操作路径（改造前）：
  1. 插入 `batches` 行并 commit（`batch_id`）。
  2. `todo` 路径去重：`lib.photo_by_path(str(f))`。
  3. 每 400 张为一块：`file_hash(f)`（`app/media.py` 的大小+首尾 256KB SHA-1，用于去重）→ `lib.existing_hashes(...)`。
  4. 逐张：`should_stop()` 检查（取消点，在每张开始前）→ 若 `fh in known` 则 `skipped_dup`；否则：
     - `target = f`；
     - `mode in ("copy","move") and dest_root`：
       `ex = read_exif(str(f))` → `target = _copy_dest(dest_root, f, ex.get("dt_original"))`（生成 `<dest>/<YYYY>/<MM>/<name>`，存在则 `(i)` 编号让位）→ `mode=="move"`：`shutil.move(str(f), str(target))`；`mode=="copy"`：`shutil.copy2(f, target)`；
     - `target.stat()` 取 size/mtime；`fh = fh or file_hash(target)`；`read_exif(target)` 取 EXIF/GPS/rating；`Image.open` 取宽高（非视频）；
     - `lib.add_photo(target, fh, fsize, fmtime, w, h, batch_id)`（**内部 commit**）；
     - 视频：`UPDATE photos SET is_video=1`；`lib.add_exif(pid, ex)`（**内部 commit**）；
     - 鸟点：`spot_id` 或 GPS `auto_assign_spot()`；缩略图 `ensure_thumbnail()`；
     - `imported.append((pid, fh, str(f.parent)))`、`fr_by_pid`、`known.add(fh)`、`stats["added"]`、`stats["new_ids"]`；
     - 整张 `except Exception` → `stats["failed"] += 1`（不区分文件/DB 阶段，无补偿、无日志、无身份记录）。
  5. 循环后：`UPDATE batches SET count=...` commit；`sidecar.apply_for_imports(lib, imported)`；`apply_file_ratings(lib, ...)`；逐张 `lib._sidecar_touch(photo_ids=[pid])`；`_merge_pairs(lib)`（RAW/JPG 同 stem 配对：JPG 写 raw_path/raw_hash，删除 RAW 的 photos 行及关联 records/exif/tags/collections）。
- 结论（改造前）：`copy/move` 直接 `shutil.move/copy2`——没有 ops_journal、没有文件身份、没有独占 tmp、没有 hash 复验、没有无覆盖落定校验；`import_move` 跨盘使用 `shutil.move`（失败/崩溃无法恢复）；失败/崩溃可能留下半截目标且无日志可识别。

### 1.2 `app/core/exporter.py` — `execute_plan()` / `apply_rename_to_db()`

- `plan_ops(rows, dest_root, hierarchy, naming, extra_pairs, template)`：纯内存生成 `{"ops": [{"src","dst","pair","photo_id"}]}`，跳过离线；`_unique()` 计划期编号让位（盘上已存在/本轮已占用）；`sibling_pair()` 自动把同 stem RAW/JPG 加入 op（pair 的 `photo_id=None`）。
- `execute_plan(ops, action="copy")`（改造前签名无 lib/root）：
  - `action == "rename"` 且 `_conflict_needs_two_phase(ops)`：
    第一阶段逐 op `os.rename(src, tmp)`（`tmp = <stem>.__bt<pid>_<i><suffix>`），失败入 `failed`；
    第二阶段逐 tmp `os.rename(tmp, dst)`，失败入 `failed`（带 tmp 源）；
  - 否则逐 op：`rename` → `os.rename(src,dst)`；`copy` → `os.makedirs(parent)` + `shutil.copy2(src,dst)`；异常入 `failed`；
  - 无日志、无 hash/身份记录、无 fsync/无覆盖显式校验（依赖 Windows os.rename 目标存在失败）。
- 上层入口：
  - `app/ui/export_dialog.py` `_ExportWorker.run()`：每 200 个 op 一批 → `exporter.execute_plan(chunk, action=self.action)`；`action=="rename"` 时紧接 `exporter.apply_rename_to_db(self.lib, res["done"])`；`cancel()` 在批间检查 `_cancel`（已完成保留）；异常捕获回 done 文本；`_run()` 生成 plan 并启动 worker。
  - `tools/verify_export.py` 直接调用 `plan_ops` / `execute_plan` / `apply_rename_to_db`。
- `apply_rename_to_db(lib, done)`（改造前）：
  - 逐 done op：仅当 `photo_id` 非空 → `SELECT file_hash FROM photos WHERE id=?`；`UPDATE photos SET path=?, missing=0, size=(SELECT size...) WHERE id=?`（**无 path 旧值条件**）；commit；`_sidecar_touch(old/new dirs)`；`lib.invalidate_file_status()`。
  - 无日志对接、无 DB 失败→日志保留逻辑、无换名唯一约束处理。
- 结论（改造前）：导出复制/批量改名没有任何 ops_journal/身份记录；两阶段改名崩溃只留 tmp 文件无日志可恢复；DB path 更新无旧值条件且不是逐条与文件 entry 对应。

### 1.3 `app/core/ops_journal.py` helper 调用方式（第四轮已有）

- 写入 helper：`create_operation`（`S.write_new_atomic` 独占创建并写 `contract_version/op_id/op_type/state/created_at/updated_at/entries`）、`start_operation`（planned→running）、`save_operation`（`S.write_replace_atomic` 原子更新，失败抛 `JournalError`）、`set_entry_state/set_op_state`、`record_src_identity`（锁内核 hash 后写 `src_identity/state=verified`）、`exclusive_create_temp`（`O_CREAT|O_EXCL|O_WRONLY|O_BINARY`）→ `create_temp_and_record`（fstat 身份落盘后才返回 fd）、`record_file_identity`（tmp/part 必须给独占创建 `expected_identity`）、`copy_file_to_fd` 语义（执行模块内实现）、`verify_copy_complete`（hash+身份复核→tmp_ready/part_ready）、`verify_and_record_final`（新路径真实 stat == expected_identity + hash 才写 `final_identity`）、`rename_file_verified`（无覆盖 rename + `restore_created_time` + 新路径核验持久化）、`delete_verified_source`（目标身份/hash + 源 hash/src_identity 都证明才删源，持久化 `src_deleted`）、`finish_operation`/`delete_completed_journal`（仅全部 entry 终态且 op 终态才删日志）。
- 读取 helper：B1 `db_reconcile.reconcile_ops_journal()` 使用同一 `ops_journal` 校验/别名/状态/`file_owned()`。

### 1.4 四类操作与数据库/事务对应关系（接入设计）

| 操作 | 业务入口 | 文件动作 | DB 动作 | 日志与 DB 顺序 |
|---|---|---|---|---|
| import_copy | `importer.import_files(mode="copy", dest_root=...)` | 独占 tmp → 复制 → fsync → 校验 → 无覆盖落定 dst | 现有逐张 `add_photo`(+exif/spot/thumb) | 日志 planned/身份/tmp/final/落定 → DB 写入 → entry done/finish/删日志 |
| import_move | `importer.import_files(mode="move", dest_root=...)` | 同卷：验证源→无覆盖 rename→验证 dst；跨盘：tmp 复制/校验/落定→验证→删源 | 同上 | 同上；跨盘删源在 dst 落定且身份/hash 双验证之后、DB 前；DB 后 finalize |
| copy_export | `exporter.execute_plan(action="copy", lib=...)`（`_ExportWorker` 传 lib） | 独占 part → 复制 → fsync → 校验 → 无覆盖落定 dst → 校验 final 身份 | 无（导出不改库） | 日志全流程；完成后 entry done/finish/删日志 |
| rename_batch | `exporter.execute_plan(action="rename", lib=...)` + `apply_rename_to_db(lib, done)` | 直接 rename 或两阶段 src→tmp→dst；每次改名验证新路径身份 | `apply_rename_to_db` 逐条 `UPDATE photos SET path... WHERE id=? AND path=?`（同事务两阶段临时 path 支持换名） | 文件改名→entry dst_renamed/final_identity→`apply_rename_to_db` 成功才 entry done；全终态后删日志；DB 失败保留日志由 B1 恢复 |
| 失败/取消 | 业务入口内部 | 失败只清身份已证明自有 tmp/part；无法证明→needs_user 保留日志与文件；取消在每张/每批开始前 | 已 commit 的 DB 行不回滚（沿用现有逐张提交语义）；未执行的 entry 不写日志或日志保留现场 | 任何日志持久化失败不继续依赖该日志的文件操作 |

## 2. 四类操作接入后的正常时序与状态矩阵

### 2.1 import_copy
1. `create_operation(root,"import_copy",[entry],op_id)` → `<库>/ops_journal/<op_id>.json`（`planned`，字段：`src,dst,tmp,expected_hash(64 sha256),db_file_hash(media.file_hash 40),batch_id,size,mtime,width,height`；无身份字段）。
2. `start_operation` → `state=running`。
3. `_journal_import_file` 计算/复验 → `record_src_identity`（校验 `expected_hash` 完整 hash + fstat 身份）→ 持久化 `src_identity`，entry `verified`。
4. `create_temp_and_record(..., "tmp_identity", path_field="tmp")`：独占创建同目录 temp → fstat 身份 → **先持久化 `tmp_identity`** → 返回 fd。
5. 写源内容到 fd → `os.fsync` → close → `shutil.copystat`（mtime/atime 等元数据）→ `verify_copy_complete`（重新计算 hash == expected_hash 且 `identity_matches(tmp,tmp_identity)`）→ entry `tmp_ready`。
6. `rename_file_verified(tmp→dst, expected_identity=tmp_identity, state="dst_ready")`：检查目标不存在（无覆盖）→ `os.rename` → `restore_created_time`（NTFS tunneling 校正）→ **读取 dst 真实身份并要求 == tmp_identity** → 再校验 dst hash → 写 `final_identity`、entry `dst_ready`。
7. 现有导入后处理（`target.stat()`/`read_exif`/`add_photo`/`add_exif`/spot/thumbnail）→ 成功 append/stats → `_finish_import_journal`：entry `done` → `finish_operation`（op `completed`）→ `delete_completed_journal`。
- 历史/失败处理：若第 4/5 步异常（写/拷贝中断、hash 不符、身份不符）：`_abort_import_journal` 只清理身份仍一致的 own tmp，entry `aborted`/op 终止并删日志；若 tmp 身份不明/目标被外部占用 → entry/op `needs_user`，保留 tmp/日志；若 dst 已落定但 DB/后续异常 → 保留 `dst_ready`/`final_identity` 日志，B1 启动恢复据日志核验目标并受限 INSERT 补登记（`db_file_hash` 作 photos.file_hash）。

### 2.2 import_move
- 同卷（`_same_volume` 为真）：
  1. planned/running/verified（记录 `src_identity`，不创建 tmp，日志不含 tmp/tmp_identity）。
  2. `rename_file_verified(src→dst, expected_identity=src_identity, state="dst_ready")`：目标不存在→rename→新路径真实身份==src_identity+hash→`final_identity`。
  3. DB 后处理（`add_photo` 等）→ entry `done`/finish/删日志。
- 跨盘（`_same_volume` 为假）：
  1. planned/running/verified（`src_identity`）。
  2. 独占 tmp → `tmp_identity` 落盘 → 复制/fsync/copystat → `verify_copy_complete`（tmp_ready）→ `rename_file_verified(tmp→dst)`（final_identity/dst_ready）。
  3. `delete_verified_source(src,dst)`：要求 dst 身份==`final_identity` 且 hash 匹配、src hash+身份==`src_identity` 才 `os.remove(src)`，持久化 `src_deleted`。
  4. DB → done → finish/删日志。
- 崩溃/失败：复制完成 tmp_ready 后崩溃 → 日志 tmp+tmp_identity+src_identity；B1 恢复落定/补 DB/按身份删源；删除源前源被替换（hash/身份不符）→ 不删源；目标被占用 → needs_user 保留 tmp/目标/日志；运行中异常按 `_abort_import_journal` 规则清理自有 tmp 或留证。

### 2.3 copy_export
1. `execute_plan(action="copy", lib/root)`：预计算每 op `expected_hash`（SHA-256）、生成 part 路径 `<dst目录>/.<dst名>.<op_id>.<idx>.btpart` → `create_operation("copy_export", entries)`（planned）/`start_operation(running)`。
2. 每条 entry：`record_src_identity`（源 hash+身份）→ 创建目标父目录 → `create_temp_and_record(part,"part_identity", path_field="part")`（独占创建 + 身份先落盘）→ 复制/fsync/copystat → `verify_copy_complete`（part hash+身份 → part_ready）→ `rename_file_verified(part→dst, expected_identity=part_identity, state="dst_ready")`（无覆盖 + dst 真实身份==part_identity + hash → final_identity）→ entry `done`。
3. 全部 entry 终态 → `finish_operation(completed)` → 删日志；`done` 列表返回原 op；无 DB 操作、src 不动。
- 失败：进入 `_export_abort_entry`：目标不存在且 part 身份已证明 → 删 own part、entry `aborted`；目标被外部占用或 part 身份不明 → entry/op `needs_user` 保留 part/目标/日志；复制中异常不会留下 final 或半截正式名（part 独占创建、失败清理）。

### 2.4 rename_batch
1. `execute_plan(action="rename", lib/root)`：每 op 预计算 `expected_hash`（SHA-256）、`db_file_hash`（photos 行现有 file_hash）、两阶段时 `tmp` 路径；`create_operation("rename_batch", entries)`（planned，每文件一条，成对 RAW 无 photo_id）→ `start_operation(running)`。
2. 无冲突直接改名：每条 `record_src_identity` → `rename_file_verified(src→dst, expected_identity=src_identity, state="dst_renamed")`（目标存在即失败不覆盖；新路径身份校验+hash→final_identity）→ 加入 `done` 并附 `_journal{root,op_id,idx}`；全部文件完成 op state `files_done`。
3. 两阶段（换名/目标存在/计划内互撞）：phase1 每条 `record_src_identity` → `os.rename(src,tmp)`（目标存在即失败）→ `restore_created_time` + 新路径 tmp 真实身份==src_identity+hash 校验 → `record_file_identity(tmp,"tmp_identity",expected_identity=src_identity,path_field="tmp")` → entry `tmp_renamed`；phase2 每条 `rename_file_verified(tmp→dst, expected_identity=tmp_identity, state="dst_renamed")`。
4. `apply_rename_to_db(lib, done)`：对带 `_journal` 的 done op：查 photos 行并校验 `db_file_hash`；**同事务两阶段临时 path**（先 `path=temp WHERE id=? AND path=src` 再 `path=dst WHERE id=? AND path=temp`，保留旧值条件且支持 A↔B 换名不撞 UNIQUE）；`photo_id=None` 的成对附属文件（文件身份已校验）直接标 entry done；commit 成功后持久化 entry `done`；同一日志全部 entry 终态→`finish_operation`→删日志；任一行旧值不匹配→rollback 返回 0、不标 done、日志保留。
5. 崩溃/失败：两阶段 phase1 后崩溃 → 日志 entries `tmp_renamed`+`tmp_identity`；B1 恢复继续 tmp→dst 并按批同事务更新 DB（支持换名）；文件改名后、DB 前崩溃 → 日志 `dst_renamed`+`final_identity`，B1 恢复核验目标身份后更新 DB；目标被外部占用/源被替换 → needs_user/保留现场；未完成 entry 不会标 done。

### 2.5 崩溃/中断恢复对应（业务入口注入测试）

| 场景 | 业务入口注入 | 实际结果 |
|---|---|---|
| 导入复制成功 | `verify_import_business_journal.py` I2 | PASS：日志 5 个 import_copy 完整身份/planned→running→verified→tmp_ready→dst_ready→done→completed；无残留 |
| 导入复制中断 | I3 `_copy_file_to_fd` 部分写后抛 OSError | PASS：failed=1，源不变，无目标，partial tmp 清理，日志清理 |
| 导入移动成功（同卷） | I4 | PASS：源删除、目标同字节、DB 路径/哈希正确、日志清理、无 tmp_identity（直接改名） |
| 导入移动复制完成后崩溃 | I5 SystemExit（跨盘分支 tmp_ready）→ B1 startup_gate | PASS：B1 落定 tmp→dst、受限 INSERT（db_file_hash=40hex/width/height/batch）、src 删除、日志清除、ready；重复恢复幂等 |
| 源文件被外部替换 | I6 在 create 前替换源 | PASS：failed=1，不复制不删源，无目标/DB/日志 |
| 目标文件被外部占用 | I7 在落定前创建外部目标 | PASS：failed=1，外部目标原样；日志 entry/op needs_user 保留 tmp；B1 阻止自动恢复 |
| 导出复制成功 | `verify_export_business_journal.py` X1（含命名/冲突编号/成对） | PASS：4 文件复制、冲突 p.jpg 保留新落 p (1).jpg+p.arw、日志完整清理 |
| 导出复制中断 | X2 `_copy_file_to_fd` 部分写失败 | PASS：failed=1，无 final，own part 清理，无日志 |
| 导出复制 part 完成后崩溃 | X3 SystemExit → B1 startup_gate | PASS：part_ready 日志；B1 落定 final、清日志、ready；重复恢复幂等 |
| 批量改名成功 | X6 `execute_plan(rename)+apply_rename_to_db`（含 pair） | PASS：4 文件（3 照片+1 成对 RAW）改名，日志 entry 逐个身份验证，DB 3 行更新，pair 无 photo_id 处理，日志清理 |
| 两阶段改名中途崩溃 | X7 swap，phase1 完成 phase2 SystemExit → B1 startup_gate | PASS：tmp_identity 已落盘；B1 完成 A↔B 文件交换+同事务 DB path 交换+清日志+ready |
| DB 更新失败 / 旧值不匹配 | X8 DB path 外部变更后 apply | PASS：n=0、不覆盖已变更 DB 记录、entry 保持 dst_renamed 未 done、日志保留 |
| DB 更新未执行崩溃 | X9 rename 文件完成后未 apply → B1 startup_gate | PASS：B1 按日志 identity 更新 DB path+hash，清日志，ready，重复恢复幂等 |
| 日志写入失败 | I8a/I8b（create/身份更新）、X5（export create） | PASS：不执行依赖日志的文件操作，无目标/半截 tmp，失败计数正确 |
| 用户取消操作 | I9 import `should_stop` 第 3 张前取消；X10 `_ExportWorker` 批间 cancel | PASS：已完成保留、未开始不执行、无日志残留 |
| needs_user 阻止后续自动处理 | I7/X4 真实业务产生 needs_user 日志 → startup_gate | PASS：blocked/recovery_not_converged，不 T10/T11，目标/日志/forced marker 保留 |
| 回归特性 | I1/I2/I6/X1/X6 | PASS：ref 模式无日志无改动；路径/哈希去重；EXIF 时间、文件星级、sidecar rating 优先、鸟点、RAW/JPG 成对合并；导出命名/冲突编号/成对文件保持不变 |

## 3. 代码改动清单

- `app/core/importer.py`
  - 新增 `_same_volume`、`_copy_file_to_fd`、`_copy_stat_metadata`、`_journal_import_file`、`_abort_import_journal`、`_finish_import_journal`。
  - `import_files()` 的 copy/move 分支接入 ops_journal：每文件一条 operation/entry；不再用 `shutil.move/copy2`；ref 模式/去重/EXIF/spot/thumbnail/sidecar/rating/pairs 流程保持原顺序与原语义。
- `app/core/exporter.py`
  - 新增 `_legacy_execute_plan`（无 lib/root 兼容）、`_copy_file_to_fd`、`_copy_stat_metadata`、`_db_hash_for_entry`、`_journal_ctx`、`_export_abort_entry`、`_finalize_journal_soft`、`_execute_copy_journaled`、`_execute_rename_journaled`；`execute_plan(..., lib=None, root=None)` 按库上下文走日志化流程；`apply_rename_to_db` 接入 `_journal` 上下文、同事务两阶段 path（临时 path→目标 path）旧值条件更新、entry done/终态清理、失败 rollback。
- `app/ui/export_dialog.py`
  - `_ExportWorker.run()` 调用 `exporter.execute_plan(chunk, action=self.action, lib=self.lib)`（真实业务入口传入库上下文）。
- `app/core/ops_journal.py`
  - 新增 `entry_db_hash()`、`delete_verified_source()`；`rename_batch` 允许成对附属 entry 无 `photo_id`；`record_file_identity` 强制 tmp/part 的独占创建 expected_identity；`verify_and_record_final` 必填 expected_identity；支持 `db_file_hash` 可选字段。
- `app/core/db_reconcile.py`
  - `db_file_hash` 兼容（DB 行 hash 比对与受限 INSERT 使用 `db_file_hash`，缺省回退 expected_hash）；
  - `rename_batch` dst 存在分支支持两阶段/换名场景（有 `tmp` 字段时不把旧 src 路径被另一 entry 落定当成冲突；`photo_id=None` 成对附属文件身份验证后 done）；
  - 新增 `_rename_dst_prepare`、`_batch_update_paths`、`_reconcile_renames`：rename_batch 文件阶段逐条、DB path 更新同事务两阶段（临时 path→dst，旧值条件）支持 A↔B 换名，失败 rollback 不标 done；
  - 受限 SQL 改为集中常量（静态审计仍仅 4 条授权写语句）。
- `tools/verify_import_business_journal.py`（新增，真实 `import_files` 业务入口）
- `tools/verify_export_business_journal.py`（新增，真实 `execute_plan/apply_rename_to_db` + `_ExportWorker` 业务入口）
- `docs/b1/B1-B3-ops-journal-contract-2026-12-16.md`（补充 `db_file_hash`、`photo_id` 可空、第五轮接入状态）
- 本报告 `docs/b1/B1-round5-journal-integration-report-2026-12-17.md`

## 4. B1 恢复端兼容性说明

1. **`expected_hash` vs `photos.file_hash`**：现有 BirdTrace 的 `photos.file_hash` 是 `media.file_hash()`（size+首尾 SHA-1，40 hex），而 ops_journal v2 `expected_hash` 是完整 SHA-256（64 hex）。运行时接入在新增可选字段 `db_file_hash` 写入现有 `media.file_hash`；B1 恢复：
   - 内容/身份验证仍用 `expected_hash`（完整 SHA-256）+ 真实文件身份（不降低安全检查）；
   - DB 行匹配（`row_path.file_hash`）与受限 INSERT 写入使用 `db_file_hash`（缺省回退 `expected_hash`，兼容旧契约/单测）；不改变 `photos` 表结构或现有 `file_hash` 语义。
2. **旧日志**：B1 仍兼容 `kind`/`hash`/`file_hash`/`path`/`final` 等别名；缺身份字段的未完成旧日志进入 needs_user；终态旧日志最小兼容清理；`db_file_hash` 缺省回退原行为，既有 B1 全部脚本与测试通过。
3. **rename_batch 成对文件**：plan 中 RAW 附属 entry 没有 `photo_id`；日志允许 `photo_id` 缺省/null；B1 恢复对 `photo_id=None` 的 entry 在目标文件身份/哈希验证通过后直接 `done`（无需也不臆造 DB 行）。
4. **两阶段换名恢复**：B1 `_reconcile_renames` 对 dst 已存在的 entry 先做身份/hash 准备，再把整批 DB path 更新放入同一事务两阶段（临时 path → 目标 path，带旧值条件），解决 A↔B 换名的 `photos.path UNIQUE` 冲突；只有全部成功才 commit 并标记 entry done；失败 rollback 并保留日志。
5. **DB 更新未完成/崩溃**：`execute_plan(rename)` 成功后文件已改名、DB 尚未更新期间日志保持 `dst_renamed`+`final_identity`；B1 `startup_gate`（forced marker 存在）按日志核验目标身份后更新 DB path，清日志；重复恢复幂等。
6. **ops_journal 读取 SQL 审计**：新增两阶段 path 更新复用同一授权 SQL 常量（`UPDATE photos SET path=?, missing=? WHERE id=? AND path=?`、`UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?`），静态/运行期审计仍只有既有 4 条授权写语句。

## 5. 测试结果（区分执行状态）

### 5.1 实际执行并通过

> 最终代码全量重跑；系统 Python 3.14.6（B1/contract 脚本）与 `.venv/Scripts/python.exe`（业务入口脚本，含 PIL/PySide6），独立临时目录，原始输出 `docs/b1/raw/<script>.txt`（均含 `EXIT_CODE=0`）。

**本轮新增业务入口测试**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `tools/verify_import_business_journal.py` | PASS 29/0 | 0 | `docs/b1/raw/verify_import_business_journal.txt` |
| `tools/verify_export_business_journal.py` | PASS 22/0 | 0 | `docs/b1/raw/verify_export_business_journal.txt` |

**B1 / 契约全部专用验证（22 个，含新增 2 个）**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_ops_journal_writer.py` | PASS 32/0 | 0 | `docs/b1/raw/verify_ops_journal_writer.txt` |
| `verify_ops_journal_recovery.py` | PASS 159/0 | 0 | `docs/b1/raw/verify_ops_journal_recovery.txt` |
| `verify_import_business_journal.py` | PASS 29/0 | 0 | `docs/b1/raw/verify_import_business_journal.txt` |
| `verify_export_business_journal.py` | PASS 22/0 | 0 | `docs/b1/raw/verify_export_business_journal.txt` |
| `verify_db_reconcile_file_safety.py` | PASS 145/0 | 0 | `docs/b1/raw/verify_db_reconcile_file_safety.txt` |
| `verify_db_reconcile_journal_integrity.py` | PASS 196/0 | 0 | `docs/b1/raw/verify_db_reconcile_journal_integrity.txt` |
| `verify_db_migration_db008_schema.py` | PASS 24/0 | 0 | `docs/b1/raw/verify_db_migration_db008_schema.txt` |
| `verify_db_migration_backup_ownership.py` | PASS 13/0 | 0 | `docs/b1/raw/verify_db_migration_backup_ownership.txt` |
| `verify_db_startup_gate.py` | PASS 22/0 | 0 | `docs/b1/raw/verify_db_startup_gate.txt` |
| `verify_db_b1_misc.py` | PASS 11/0 | 0 | `docs/b1/raw/verify_db_b1_misc.txt` |
| `verify_db_reconcile_convergence.py` | PASS 80/0 | 0 | `docs/b1/raw/verify_db_reconcile_convergence.txt` |
| `verify_db_startup_backup.py` | PASS 18/0 | 0 | `docs/b1/raw/verify_db_startup_backup.txt` |
| `verify_db_reconcile_audit.py` | PASS 16/0 | 0 | `docs/b1/raw/verify_db_reconcile_audit.txt` |
| `verify_atomic_write.py` | PASS 15/0 | 0 | `docs/b1/raw/verify_atomic_write.txt` |
| `verify_db_migration_db008.py` | PASS 34/0 | 0 | `docs/b1/raw/verify_db_migration_db008.txt` |
| `verify_db_recovery_crash.py` | PASS 229/0 | 0 | `docs/b1/raw/verify_db_recovery_crash.txt` |
| `verify_db_recovery_partial_archive.py` | PASS 34/0 | 0 | `docs/b1/raw/verify_db_recovery_partial_archive.txt` |
| `verify_db_recovery_marker_fail.py` | PASS 44/0（含 P-3） | 0 | `docs/b1/raw/verify_db_recovery_marker_fail.txt` |
| `verify_db_recovery_fk_history.py` | PASS 17/0 | 0 | `docs/b1/raw/verify_db_recovery_fk_history.txt` |
| `verify_db_recovery_marker_durability.py` | PASS 16 格 0 失败 | 0 | `docs/b1/raw/verify_db_recovery_marker_durability.txt` |
| `verify_db_recovery_tmp_ownership.py` | PASS 21/0 | 0 | `docs/b1/raw/verify_db_recovery_tmp_ownership.txt` |
| `verify_db_recovery_baseline_rebuild.py` | PASS 49/0 | 0 | `docs/b1/raw/verify_db_recovery_baseline_rebuild.txt` |

**4 个既有回归（`.venv/Scripts/python.exe`，真实平台）**
| 脚本 | 结果 | 退出码 | 原始输出 |
|---|---|---|---|
| `verify_relink.py` | `VERDICT: ALL PASS` | 0 | `docs/b1/raw/regression_verify_relink.txt` |
| `verify_sidecar.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_sidecar.txt` |
| `verify_collections.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_collections.txt` |
| `verify_file_rating.py` | ALL PASS | 0 | `docs/b1/raw/regression_verify_file_rating.txt` |

**额外既有导出/导入/视频回归（实际执行）**
- `verify_export.py`：ALL PASS，exit 0（复制/重命名/两阶段换名/重名编号/成对/失败不动库/ExportDialog；`docs/b1/raw/extra_verify_export.txt`）
- `verify_video.py`：ALL PASS，exit 0（`docs/b1/raw/extra_verify_video.txt`）
- `verify_import_enh.py`：**FAIL（exit 1）**——功能检查均通过，仅其末尾调用的 `tools/check_i18n_static.py` 报 101 处裸中文（`app/core/db_recovery.py` / `app/core/db_safety.py` / `app/main.py` 等 B1 既有恢复提示未包 `t()`/未标 `# i18n:ok`；与本次 import/exporter 接入无关，属 B1 前序批次已存在的 i18n 静态债）；原始输出 `docs/b1/raw/extra_verify_import_enh.txt`。

**静态扫描（实际执行）**
- `tools/check_undef_names.py` → `UNDEF_CANDIDATES=0 FILES=116 SKIPPED_STAR_IMPORT=0`
- `tools/check_dead_code.py` → `DEAD_BLOCKS=0 FILES=294`

### 5.2 实际执行但失败

- **22 个 B1/契约/业务入口脚本 + 4 个要求回归：全部通过（raw 均 exit 0）**。
- **额外执行的 `verify_import_enh.py`：失败（exit 1）**：功能断言（取消/摘要/过片打星/导入页）全部 ✓，失败点为附带 `tools/check_i18n_static.py` 对 B1 既有恢复提示裸中文的静态检查（101 处，见 `extra_verify_import_enh.txt`），非本轮四类接入引起，未在本轮顺手修改无关模块/UI 文案。
- 环境说明：首次在 C: `%TEMP%` 新目录跑 `verify_db_recovery_marker_fail.py`/`verify_db_recovery_marker_durability.py` 时，TerminateProcess 阶段 4 子进程 `os.replace` 偶发 `PermissionError [WinError 5]`（同一预检/持久化测试脚本不 import app 业务代码）；换全新独立 D: 临时目录重跑通过（marker_fail 44/0 含 P-3 0 failing cells、durability 16 格 0 失败），raw 为通过结果，测试脚本未改动。

### 5.3 尚未执行

- 真实图库 / 真实图库副本上的任何操作或迁移（本轮严格禁止）
- 全量约 100+ 既有 verify 脚本（本轮执行 4 个要求的回归 + 额外 verify_export；其余未跑）
- 真实 GUI 对话框/窗口截图验收（导入页/导出对话框真实点击）
- 真实双物理卷 C:/D: 跨盘 import_move I/O 测试（本轮通过强制 `_same_volume=False` 走同一跨盘代码分支；未用真实第二个卷做端到端）
- 真实大规模（5 万张）导入/导出性能与日志开销复测
- F2/F3 持久化故障模型、非 NTFS 文件系统
- 导出/导入在真实外部程序并发篡改文件下的竞争窗口复测
- 其它非四类文件操作（隔离区/数据包等）接入 ops_journal

### 5.4 仅静态审查（未运行测试）

- 现有业务文件操作改造前审查：`importer.import_files()`、`exporter.plan_ops()/execute_plan()/apply_rename_to_db()`、`export_dialog._ExportWorker`、`import_page.ImportThread`（调用顺序/异常取消/DB/Sidecar 顺序）——静态审查并据此设计接入。
- B1 恢复端对新日志字段/状态/两阶段换名 DB 事务的代码一致性静态核对（由 B1 专项脚本覆盖动态行为）。

## 6. 失败与未覆盖项目清单

1. **未执行**：见 §5.3（真实图库/副本、全量 100+ 回归、GUI 截图、真实双卷 I/O、5 万张性能、F2/F3、非 NTFS、外部并发竞争窗口）。
2. **范围外**：隔离区/数据包等非四类文件操作尚未接入 ops_journal。
3. **兼容性**：无 lib/root 直接调用 `exporter.execute_plan` 的旧 API 路径不写日志（保留旧行为兼容旧单测/工具）；应用内真实调用（`export_dialog._ExportWorker` 传 `lib`）全部走日志化路径。
4. **已知限制**：日志写入/DB/文件系统三者无法原子提交；通过身份+hash+状态持久化+崩溃恢复矩阵保证可判定，不宣称绝对无竞争窗口。
5. **未解决问题**：
   - 真实库端到端与性能复测未做；
   - 导入页/导出对话框新增的 journal 失败提示（目前产品失败统计/日志保留，无专门 UI 提示）未做界面验收；
   - 现有 `verify_export.py` 等旧测试直接调用无 lib/root 的兼容路径，不等于业务入口日志化测试；本轮已新增两个业务入口日志化测试脚本覆盖真实 lib 入口。

## 7. 复跑方式

```bash
# 系统 Python（B1/契约）
python tools/verify_ops_journal_writer.py
python tools/verify_ops_journal_recovery.py
python tools/verify_db_reconcile_file_safety.py
python tools/verify_db_reconcile_journal_integrity.py
python tools/verify_db_migration_db008_schema.py
python tools/verify_db_migration_backup_ownership.py
python tools/verify_db_startup_gate.py
python tools/verify_db_b1_misc.py
python tools/verify_db_reconcile_convergence.py
python tools/verify_db_startup_backup.py
python tools/verify_db_reconcile_audit.py
python tools/verify_atomic_write.py
python tools/verify_db_migration_db008.py
python tools/verify_db_recovery_crash.py
python tools/verify_db_recovery_partial_archive.py
python tools/verify_db_recovery_marker_fail.py
python tools/verify_db_recovery_fk_history.py
python tools/verify_db_recovery_marker_durability.py
python tools/verify_db_recovery_tmp_ownership.py
python tools/verify_db_recovery_baseline_rebuild.py

# 业务入口（.venv，含 PIL/PySide6）
.venv/Scripts/python.exe tools/verify_import_business_journal.py
.venv/Scripts/python.exe tools/verify_export_business_journal.py
.venv/Scripts/python.exe tools/verify_relink.py   # 结果看 data/relink_result.txt
.venv/Scripts/python.exe tools/verify_sidecar.py
.venv/Scripts/python.exe tools/verify_collections.py
.venv/Scripts/python.exe tools/verify_file_rating.py

# 静态扫描
python tools/check_undef_names.py
python tools/check_dead_code.py
```
