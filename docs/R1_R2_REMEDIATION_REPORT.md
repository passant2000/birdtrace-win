# BirdTrace R1/R2 补充整改报告

- 任务：独立源码复核发现的两项补充整改（R1 隔离区日志路径归属；R2 Sidecar partial/failed 导入反馈）
- 基准提交：`b5aa46f6326f970d3c1e874bd4bc11dc8811b636`（`post-audit-crosscheck-remediation`）
- 整改分支：`post-audit-crosscheck-r1r2-fix`（从上述 HEAD 新建；未改写历史、未合并 `main`、未正式发布、未操作真实图库）
- 代码/测试/证据提交：`ff1e9028f97e19fe0514340f8cf32693b55185e5`；本报告与 CI 元数据的 docs-only 更新提交为当前最终 HEAD，SHA 见最终交付回复与 `git rev-parse HEAD`
- 相关交付：`docs/PRODUCT_DECISIONS_1_0.md`（完整产品决策清单）；`docs/r1r2_evidence/raw/`（原始测试/静态检查/CI 证据）
- 说明：本报告不自行宣布“全部验收通过”；D2–D5 产品决策未实施，等待 ChatGPT 独立复核与用户决定。

## 1. R1：A5 隔离区恢复日志缺少路径归属校验

### 1.1 原问题核实（修改前代码依据）
- `app/core/quarantine_ops.py::_validate_journal_op()` 修改前只做结构与 `_valid_abs_path()` 绝对路径检查（如 `src`/`dst`/`tmp` 为绝对路径、`src != dst`、sha256/size/mode/state 合法等），**没有**对照数据库 `photos.path/raw_path`、`quarantine` 记录或本次 `op_id` 隔离目录验证路径归属。
- 修改前 `_recover_locked()` 对通过结构校验的日志逐条调用 `_recover_move_entry()`/`_recover_restore_entry()`，后续路径直接进入：
  - `_file_rollback()`：当 `src` 与 `dst` 同时存在且 `dst` 哈希匹配时直接 `os.remove(dst)`；
  - `_cleanup_tmp(paths)`：只要文件名以 `.` 开头且含 `.qpart-` 就 `unlink()`；
  - `_cleanup_qparts_for(f)`：只根据日志 `dst` 的父目录与 `dst.name` 前缀 glob 并 `unlink()`；
  - `_cleanup_committed_entry()`：按日志 `src/dst` 校验并清理源文件；
  - `_rollback_entry_files()` 逐文件调用上述回滚逻辑。
- 因此一个 JSON 结构合法但 `dst` 指向图库外同内容文件的日志，可能使恢复流程删除或移动图库外用户文件；`_cleanup_tmp`/`_cleanup_qparts_for` 也可能清理日志指定的任意外部目录。

### 1.2 修改后代码依据（当前实现）
修改文件：`app/core/quarantine_ops.py`（仅此文件涉及 R1 产品逻辑）。

- 新增路径安全与语义校验辅助：
  - `_reparse_in_path(path)`：沿路径现存祖先逐级检查 `is_reparse_point`（symlink/junction/reparse point），检查失败按不通过处理；
  - `_is_legal_move_dst(root, op_id, dst)`：校验 `dst` 规范化/realpath 后位于 `<root>/隔离区/<op_id>/` 或 `<root>/Quarantine/<op_id>/` 的**直接子文件**，且不能越出 canonical 图库根；同时接受中文/英文两种历史隔离目录名（语言切换不误伤旧日志）；
  - `_validate_move_semantics(lib, op, entry)`：
    - 校验所有文件 `src`/`dst` 为合法文件名、路径无 reparse、`dst` 属于本次 `op_id` 目录；
    - 查询 `photos WHERE id=?`：未提交状态（`photos.path == 日志 main src`）要求日志 `src` 与 DB `photos.path` 一致、RAW `src` 与 DB `raw_path` 一致且无本 op 的 `quarantine` 记录；
    - 已提交状态（`photos.path == 日志 main dst`）要求存在 `quarantine` 记录，`op_no == op_id`、`photo_id` 一致，`quar_path == dst`、`orig_path == src`，RAW 的 `quar_path/orig_path` 与 DB `raw_path` 一致；
    - 两者都不匹配或混合状态不一致即返回明确语义错误（fail closed）；
  - `_validate_restore_semantics(lib, op, entry)`：
    - 按 `entry.qid` 查 `quarantine` 记录，qid 必须存在、`photo_id` 必须一致；
    - main `src` 必须等于 `quarantine.quar_path`，`dst` 必须等于 `quarantine.orig_path`；
    - RAW 存在时必须分别等于 `raw_quar_path`/`raw_orig_path`，qrow RAW 字段成对完整；journal RAW 与 qrow RAW 必须一致；
    - 同时校验 `photos.path` 处于 `src`/`dst` 一致状态及 DB `raw_path` 与 journal 一致；
  - `_validate_tmp_value(tmp, dst)`：`tmp` 必须位于已验证 `dst` 的同目录，且文件名严格匹配 `"." + dst.name + ".qpart-" + <4..32位十六进制>`，路径含 reparse 直接拒绝；
  - `_validate_journal_op(jp, op, lib=None)`：结构校验后传入 `lib` 时执行上述 DB/目标目录语义校验，并在 op 内检查跨 entry 的路径/目标目录归属；`lib=None` 时也执行不依赖 DB 的链接/临时文件/隔离目标目录校验。
- 恢复流程 fail closed：
  - `_recover_locked(lib)` 改为**两阶段**：先读取并校验全部 journal，再处理。任一 journal JSON 损坏或结构/语义校验失败时 `out["ok"]=False`，记录明确的 journal 名与原因，**直接返回**：不处理任何合法 journal、不移动/删除/清理任何文件、保留全部 journal 原件（含损坏/非法原件）和原文件，启动门禁会阻断并提供诊断（复用 A6）。
  - 校验通过的 entry 在内存中附加 `_allowed_dirs`（经 `_strip_private` 从落盘日志剥离），作为受信任清理上下文。
- 清理/回滚助手硬化（避免仅凭日志路径操作）：
  - `_file_rollback(f, allowed_dirs=None)`：无 `allowed_dirs` 直接返回错误不操作；要求 `dst.parent` 属于 allowed dirs、`src/dst` 无 reparse、`tmp` 合法；仅在此前提下执行原哈希校验/rename/remove；
  - `_rollback_entry_files(entry)`：无 `_allowed_dirs` 时返回 fail-closed 错误；
  - `_cleanup_tmp(paths, allowed_dirs=None, dst_path=None)`：无验证上下文不清任何文件；仅删除 allowed dir 内、`dst` 同名前缀`.qpart` 合法命名的非链接文件；
  - `_cleanup_qparts_for(f, allowed_dirs=None)`：无 allowed dirs 直接返回；仅在验证过的 `dst.parent` 内枚举并删除匹配 `_valid_qpart_name` 的非链接文件，不再仅凭 `dst` 清理任意目录；
  - `_cleanup_committed_entry(entry)`：必须带经过验证的 `_allowed_dirs`（来自正常操作内存 entry 或恢复前语义校验）；路径越界/含链接/临时路径非法时抛错 fail closed，不清理；
  - 正常 `quarantine_move()`/`quarantine_restore()` 的 in-memory entry 同样设置 `_allowed_dirs`，保证现有正常回滚路径可用。
- 中英文界面切换：`_validate_move_semantics`/`_is_legal_move_dst` 固定允许 `隔离区` 与 `Quarantine` 两个历史目录名；isolation 判定不依赖当前 `t()` 语言；restore 校验只依赖 DB 中的 `quarantine.quar_path/orig_path`，不受当前语言影响。

### 1.3 R1 新增故障注入测试（逐字节核对受保护外部文件）
测试位置：`tools/verify_r1r2_data.py`（无 Qt/无模型，已加入 `.github/workflows/ci.yml` 功能 job）：
- `test_r1_dst_outside`：结构完全合法的 move 日志，`dst` 指向图库外同内容文件 `q.jpg`；断言拒绝、日志/原文件/外部同内容文件逐字节不变且未被移动/删除（覆盖原 `_file_rollback` 删外部文件的攻击路径）。
- `test_r1_src_dst_db_mismatch`：move 日志 main `src` 与 DB `photos.path` 不一致、RAW `src` 与 DB `raw_path` 不一致、`dst` 属于其他 `op_id` 目录、已提交状态 `quarantine.orig_path` 与日志 `src` 不一致；均断言明确拒绝且所有受保护文件/日志逐字节不变。
- `test_r1_restore_mismatch`：restore 日志 qid 不存在、photo_id 与 qrow 不一致、`quar_path` 与 `src` 不一致、`orig_path` 与 `dst` 不一致；断言全部拒绝、所有同内容外部文件/隔离文件/日志逐字节不变、DB `restored_at`/`photos.path` 不变。
- `test_r1_tmp_and_qparts`：图库外符合 `.qpart` 命名的用户文件作为 `tmp`（结构合法日志）被拒绝且文件字节不变；直接调用 `_cleanup_tmp`/`_cleanup_qparts_for` 无上下文不删除；`dst` 指向图库外目录且目录内存在符合 `_cleanup_qparts_for` 命名的用户文件时恢复拒绝、文件字节不变。
- `test_r1_language_switch`：中文创建隔离日志→切换英文恢复，以及英文创建→切换中文恢复（含 main+RAW 文件移动后的真实回滚路径）；断言恢复成功、原文件内容逐字节一致、隔离目标消失、日志清理。
- `test_r1_escape_and_reparse`：包含 `..` 的规范化越界 `dst`、`隔离区/...` 下的 junction 指向库外目录；断言拒绝且外部同内容文件逐字节保留（真实 junction 创建本机可用）。
- `test_r1_mixed_journals_fail_closed`：同库同时存在一份合法回滚日志与一份非法外指日志；断言整体阻断（`processed=0`），合法日志也不回滚/不移动任何文件，日志原件全部保留。

**R1 实际结果**：`verify_r1r2_data.py` 全部 R1 断言 PASS（详见第 3 节原始输出）。

## 2. R2：Sidecar 部分回填及失败结果没有传达到导入界面

### 2.1 原问题核实（修改前代码依据）
- `app/core/sidecar.py::apply_for_imports()` 返回 `{"restored","spots","folders","failed"}`；
  - `apply_entry()` 已能返回 `records_status="partial"`、`unrecognized_codes`、`records_skipped`、`diagnostic`，但 `apply_for_imports()` 只在 `done["records"]` 为真时 `restored += 1`，**没有把 partial 诊断放入返回值**；
  - 全未知记录返回 `unsupported` 时会进 `failed`，但失败项字段较少；未知 major 的 Sidecar 也会进 `failed`，但导入页未展示。
- `app/core/importer.py` 仅 `stats["sidecar"] = apply_for_imports(lib, imported)`，没有保证 `partial` 字段存在；异常回退字典也只有 `restored/spots/folders`。
- `app/ui/import_page.py::_import_done()` 只统计 `stats["failed"]/failures/warnings/pure_raw_skipped` 等，**完全没有读取 `stats["sidecar"]`**；没有 Sidecar 失败/部分回填数量显示，也没有查看未识别代码/原因的入口；未知 major 用户看不到“不支持版本”。

### 2.2 修改后代码依据（当前实现）
修改文件：`app/core/sidecar.py`、`app/core/importer.py`、`app/ui/import_page.py`。

- `app/core/sidecar.py`：
  - 新增 `_partial_result(pid, fh, src_dir, done)`：每条 partial 结果保留 `photo_id`、`file_hash`、`folder`、`unrecognized_codes`、`records_skipped`、`diagnostic`；
  - 新增 `_failed_records_result(pid, fh, src_dir, done)`：全未知进入 `failed`，同样保留 `photo_id/file_hash/folder/error/unrecognized_codes/records_skipped/diagnostic`，不当作成功；
  - `apply_for_imports()` 返回值新增 `"partial": []`；当 `done["records"]` 为真且 `records_status=="partial"` 或 `unrecognized` 时追加 partial；全未知继续追加 failed；`unsupported_version`/`corrupt`/`unreadable` 继续明确进入 failed；普通完整回填 failed/partial 均为空；不修改 Sidecar 原文件，不改变 SQLite 唯一工作存储与 Sidecar 镜像/恢复架构。
- `app/core/importer.py`：
  - Sidecar 回填结果保证包含 `failed`/`partial` 字段（`setdefault`）并原样放入 `stats["sidecar"]`；异常回退字典同样包含 `failed: []`/`partial: []`；不因 Sidecar 部分失败回滚已成功完成的照片导入（原 `stats["failed"]` 只统计未入库照片失败，保持 0）。
- `app/ui/import_page.py`：
  - `_import_done(stats)` 读取 `stats["sidecar"]["failed"]`/`["partial"]`：
    - 状态栏新增 `Sidecar 回填失败 N`（若有未知 major 项则追加 `（其中不支持版本 M）`）与 `Sidecar 部分回填 N`（双语 t() 文案）；
    - 新增底部按钮 `sidecar_btn`（“查看 Sidecar 回填详情…” / “View Sidecar restore details…”），有 failed/partial 时显示，完整回填时隐藏；保存 `_last_sidecar_issues`；
    - `_sidecar_details_text(stats=None)` 生成逐张详情：失败项列出照片 id/hash、错误原因、未识别鸟种代码/跳过数/diagnostic；未知 major 明确显示“Sidecar 不支持版本”；部分回填列出跳过数量、未识别代码与原因；
    - `_show_sidecar_details()` 通过 `QMessageBox.information` 展示详情（查看入口）；`_is_unsupported_sidecar_issue` 识别 `unsupported_version`/`unsupported sidecar major`/“不支持版本”错误。
  - 普通完整回填不显示错误提示与详情按钮；Sidecar 部分/完全失败不影响已入库照片（`stats["added"]` 正确，`stats["failed"]==0`）。

### 2.3 R2 新增测试
核心/导入统计测试（`tools/verify_r1r2_data.py::test_r2_sidecar_import_stats`，真实 `import_files` + 临时库/合成 JPEG/Sidecar）：
- 全未知 species code：`stats["added"]==1`、`stats["failed"]==0`，`stats["sidecar"]["failed"]` 1 条含 `photo_id`、`unrecognized_codes`、`records_skipped`、`diagnostic`、`error`；`partial` 为空；Sidecar 文件逐字节保留；rating 等其他安全字段仍回填。
- 已知+未知混合：`stats["sidecar"]["partial"]` 1 条含全部字段，DB records 只入库可识别 `KNOWN2`，未识别代码被跳过，`failed` 为空。
- 未知 major：`stats["sidecar"]["failed"]` 1 条错误含 `unsupported_version` 与 `unsupported sidecar major`；原 Sidecar 文件逐字节保留；照片成功入库。
- 普通完整回填：`restored==1`，`failed`/`partial` 为空，DB 记录与星级正确。
- 多张混合：4 张照片（完整成功、混合 partial、全未知 failed、未知 major failed）一次导入；`added==4`、`failed==0`、`skipped_dup==0`；Sidecar `restored==2`、`partial==1`、`failed==2`；未知 major 原文件保留。

UI 测试（`tools/verify_r1r2_ui.py`，真实 Qt 平台、本地运行、非 offscreen；实际创建 `ImportPage` 与临时 `Library` 并调用 `_import_done`）：
- 全未知：状态含“Sidecar 回填失败 1”，显示详情按钮；详情含 `FUTURE_A/FUTURE_B`、原因文本；捕获 `QMessageBox.information` 验证点击查看入口展示代码/原因；照片导入 `added=1, failed=0`。
- 已知+未知混合：状态含“Sidecar 部分回填 1”，不误报完全失败；详情含 `UNKNOWN_X` 与“跳过 1”及原因；`partial=1`。
- 未知 major：状态含“Sidecar 回填失败 1（其中不支持版本 1）”；详情明确“Sidecar 不支持版本”与 `birdtrace-sidecar/2`；原 Sidecar 文件逐字节保留；照片导入成功。
- 正常完整回填：无 Sidecar 失败/部分提示；详情按钮隐藏；详情为“没有 Sidecar 回填问题”；`failed/partial` 为空。
- 多张混合：状态显示新增 4、不出现整批“失败 4/失败 0”误报；显示 `Sidecar 回填失败 2（其中不支持版本 1）` 与 `Sidecar 部分回填 1`；详情覆盖失败/部分/不支持版本；sidecar 按钮显示；未知 major 原文件保留。

**R2 实际结果**：`verify_r1r2_data.py` 与 `verify_r1r2_ui.py` 全部上述断言 PASS（原始输出见第 3 节）。

## 3. 测试证据与结果

### 3.1 R1/R2 新增专项数据测试
- 命令：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_r1r2_data.py <临时目录>`（无 Qt/无模型，已加入 `.github/workflows/ci.yml` 功能 job）
- 结果：**50 PASS / 0 FAIL**，`R1R2_DATA RESULT: PASS`，exit 0，ELAPSED 2.73s
- 原始输出：`docs/r1r2_evidence/raw/verify_r1r2_data.txt`
- 实际验证内容：
  - `test_r1_dst_outside`：图库外同内容 `dst` 被拒绝，原文件/外部同内容文件/日志逐字节保留；
  - `test_r1_src_dst_db_mismatch`：main src≠DB、RAW src≠DB raw_path、dst 属于其他 op_id、已提交 quarantine.orig_path 不匹配，全部拒绝且文件不变；
  - `test_r1_restore_mismatch`：restore 的 qid、photo_id、quar_path、orig_path 分别不匹配，全部拒绝且 DB（restored_at/photos.path）与所有文件/日志逐字节不变；
  - `test_r1_tmp_and_qparts`：图库外 `.qpart` 用户 tmp 被拒绝；`_cleanup_tmp`/`_cleanup_qparts_for` 无验证上下文不删除；dst 指向图库外目录且含 `.qpart` 命名用户文件时文件不变；
  - `test_r1_language_switch`：中文日志→英文恢复、英文日志→中文恢复（含 main+RAW 真实回滚），均恢复成功且原文件逐字节一致、日志清理；
  - `test_r1_escape_and_reparse`：`..` 规范化越界与真实 junction 指向库外目录被拒绝，外部同内容文件逐字节保留；
  - `test_r1_mixed_journals_fail_closed`：同目录同时存在合法与非法日志时整体阻断（processed=0），合法日志也不处理、文件/日志原件全保留；
  - `test_r2_sidecar_import_stats`：全未知/已知+未知混合/未知 major/普通完整回填/多张混合五种真实导入，验证 Sidecar `failed/partial` 字段、未识别代码/跳过数/diagnostic、Sidecar 原文件逐字节保留、照片导入 `added` 正确且 `failed==0`、正常回填无错误/partial。

### 3.2 R1/R2 新增专项 UI 测试（真实 Qt 平台，本地执行，非 offscreen）
- 命令：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_r1r2_ui.py <临时目录>`
- 结果：**24 PASS / 0 FAIL**，`R1R2_UI RESULT: PASS`，exit 0，ELAPSED 2.20s
- 原始输出：`docs/r1r2_evidence/raw/verify_r1r2_ui.txt`
- 实际验证内容：真实创建 `ImportPage`（临时 `Library`、假主窗口）执行真实 `import_files` 后调用 `_import_done`：
  - 全未知：状态含“Sidecar 回填失败 1”，显示“查看 Sidecar 回填详情…”按钮；详情含 `FUTURE_A/FUTURE_B` 与原因；捕获 `QMessageBox.information` 验证点击入口展示未识别代码与原因；`added=1, failed=0`；
  - 已知+未知混合：状态含“Sidecar 部分回填 1”且不报完全失败；详情含 `UNKNOWN_X`、“跳过 1”与原因；`partial=1`；
  - 未知 major：状态含“Sidecar 回填失败 1（其中不支持版本 1）”；详情明确“Sidecar 不支持版本”和 `birdtrace-sidecar/2`；Sidecar 原文件逐字节保留；照片导入成功；
  - 普通完整回填：状态无 Sidecar 失败/部分提示，详情按钮隐藏，详情为“没有 Sidecar 回填问题”，failed/partial 为空；
  - 多张混合：状态显示“新增 4”且无整批失败误报，显示“Sidecar 回填失败 2（其中不支持版本 1）”“Sidecar 部分回填 1”，详情覆盖失败/部分/不支持版本，按钮显示，未知 major 原文件保留。

### 3.3 相关历史回归、静态检查与 CI
- 相关历史回归批（26 个脚本，真实平台）：首轮 25 PASS；`verify_import_enh.py` 首轮失败仅因其内置 `check_i18n_static.py` 发现新增检测字面量“不支持版本”缺少 `# i18n:ok` 标记（业务断言全部通过），补标记后最终定向重跑全 PASS；首轮失败输出保留 `docs/r1r2_evidence/raw/verify_import_enh.first_run_failed.txt`，最终输出覆盖 `raw/verify_import_enh.txt`，汇总 `raw/regression_summary.json`（含 `first_run_note`）。
- 最终定向重跑（最后代码状态，11/11 PASS）：`verify_r1r2_data.py`、`verify_r1r2_ui.py`、`verify_crosscheck_data.py`、`verify_crosscheck_ui.py`、`verify_post_audit_quarantine.py`、`verify_post_audit_sidecar.py`、`verify_import_enh.py`、`verify_import_confirm.py`、`verify_sidecar.py`、`verify_b2_tag_001.py`、`verify_db_startup_gate.py`；原始输出见 `docs/r1r2_evidence/raw/*.txt`，汇总 `raw/final_targeted_summary.json`。其余相关批脚本（`verify_post_audit_xmp.py`、`verify_post_audit_io_packaging.py`、`verify_offline.py`、`verify_culling.py`、`verify_dup_cull.py`、`verify_batch_share.py`、`verify_rating_writeback.py`、`verify_notify_undo.py`、`verify_window_management.py`、`verify_post_audit_windows.py`、`verify_db_reconcile_convergence.py`、`verify_db_reconcile_journal_integrity.py`、`verify_db_reconcile_audit.py`、`verify_db_reconcile_file_safety.py`、`verify_i18n.py`）均在 `raw/` 有原始输出且 PASS；不称全量回归通过。
- 静态检查（`raw/static_checks.txt`）：`COMPILEALL_OK`；`UNDEF_CANDIDATES=0 FILES=121 SKIPPED_STAR_IMPORT=0`（rc=0）；`DEAD_BLOCKS=0 FILES=355`（rc=0）；`I18N_STATIC CLEAN`（rc=0）；`SECRET_HITS=0 FILES=1471`（rc=0）。
- CI 自检：`verify_b6_ci.py`（含新 CI 步骤/脚本引用）、`verify_public_docs.py`、`verify_zip_release.py` 均 `ALL PASS`。
- CI 远端运行（代码/测试/证据提交 `ff1e9028f97e19fe0514340f8cf32693b55185e5`，分支 `post-audit-crosscheck-r1r2-fix`）：
  - **CI run 49（run id `50002405552`）**：`completed success`；`static-checks`（`154131622754`）、`functional-checks`（`154131622914`，含新增 `R1/R2 补充整改专项回归（无 Qt/无模型）` 步骤）、`security-checks`（`154131623219`）三个 job 全部 success；链接：https://github.com/passant2000/birdtrace-win/actions/runs/50002405552 ；元数据 `docs/r1r2_evidence/raw/ci_runs.json`。
  - 最终 docs-only 提交（本报告/产品决策清单/`ci_runs.json` 更新）的 CI 结果见最终交付回复与 `git rev-parse HEAD`。

## 4. 完整产品决策清单

已单独交付 `docs/PRODUCT_DECISIONS_1_0.md`，汇总 D2/P2-03、D3、D4/P2-04、D5/P1-22、P1-13、P2-02、NA-03 与三个未拍板 DESIGN 项（BT-BURST-DESIGN-001、BT-CONFIG-DESIGN-001、BT-MAP-DESIGN-001）共 10 项；每项均包含当前源码行为及证据、对用户实际影响、至少两个方案的优缺点、推荐方案及理由、维持现状风险、对 1.0.0 发布影响、是否需要用户确认；推荐不作为用户决定，未实施任何未确认产品行为变更。

## 5. 尚未覆盖的真实环境风险

1. **真实用户图库/真实相机样本**：本任务未触碰真实用户图库；R1/R2 测试使用临时库、合成 JPEG 与既有测试夹具，不代表真实用户图库/真实相机大样验收。
2. **真实文件符号链接（非 junction）**：本机 Windows 账户仍可能无创建文件 symlink 权限（WinError 1314）；R1 真实 junction/reparse 已测，文件 symlink 逻辑由 `is_reparse_point`/`_reparse_in_path` 覆盖但真实 OS symlink 文件场景待具备权限环境补测。
3. **断电/OS 崩溃/非 NTFS**：R1 验证日志/路径归属 fail-closed 与进程内故障注入、子进程中断（既有 quarantine 测试）；未做真实断电/F2 OS 崩溃、FAT32/exFAT/SMB/ReFS、网络共享只读库等物理环境测试。
4. **真实隔离日志历史数据**：中英文目录切换已在合成库验证；真实旧版本库中若存在非标准/手工修改的隔离日志，按 fail-closed 阻断并保留原件，需要人工处理；真实旧库副本未执行本轮。
5. **R2 真实 GUI 人工交互/冻结包**：UI 测试为真实 Qt 平台本地自动化（实际 ImportPage + 临时库 + 假主窗口），不是完整 MainWindow 人工点击，也未重建/运行本轮 RC 冻结包；冻结包 GUI 导入后查看详情的人工流程仍待人工验收。
6. **Sidecar 版本/物种库版本矩阵**：未知 major/未知 code 用合成 `birdtrace-sidecar/2` 与 `FUTURE_A` 等模拟；真实未来版本 Sidecar/真实新版物种库未提供，未做真实版本兼容性验证。
7. **相关回归范围**：仅执行本次相关历史回归与静态检查/CI（见第 3 节），不描述为全量回归通过；既有基线环境项（如需要真实凭据桩/真实 U 盘/teardown exit 3221226505 等）未纳入本轮结论。
8. **产品决策未实施**：`docs/PRODUCT_DECISIONS_1_0.md` 中 10 项均为待用户/ChatGPT 决定分析，代码未改变相关行为；D5 单实例锁、D2/D3/D4 静态站/年鉴口径等风险仍按现状存在。

## 6. 状态边界

- 本分支停在独立分支 `post-audit-crosscheck-r1r2-fix`，等待 ChatGPT 再次独立源码复核；未合并 `main`、未创建正式 Release、未改写历史、未操作真实图库。
- R1/R2 代码修复与自动化测试已通过；未修改 D2–D5 产品行为，未擅自实施全生命周期单实例锁。
