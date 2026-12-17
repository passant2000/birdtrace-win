# BirdTrace Post-Audit 最终交叉核对问题集中整改报告

- 审查基准：2026-12-17 ChatGPT 独立源码交叉核对报告（任务书 A1–A10、B1–B3、C1–C7、D1–D5、第五组文案 + 追加 A11）
- 历史基线：`origin/main` `bd17f1712313f56204c8abc752c7033f7a8744b6`；post-audit 整改分支原 HEAD `e59810503375dffdcfbff7773abc452e177c01dd`（代码/证据提交 `70cd166`）
- 本次独立整改分支：`post-audit-crosscheck-remediation`（从 `e598105` 新建；未合并 `main`，未正式发布）
- 整改日期：2026-12-17
- 配套产品决策报告：`docs/CROSSCHECK_PRODUCT_DECISIONS.md`
- 原始证据目录：`docs/post_audit_crosscheck_evidence/raw/`
- 说明：本报告逐项区分 **已修复并验证 / 已修复但验证不完整 / 尚未修复 / 风险待验证 / 等待用户决策**；不自行宣布“全部验收通过”。

## 1. 开始前仓库状态核对

- 当前默认/主分支远端：`origin/main` `bd17f17`（本地 `main` 为历史 `c85a783`，未改动）；本次核对时 `main` 与 `post-audit-remediation` 的 merge-base 为 `bd17f17`；`post-audit-remediation` 上 41 轮整改 + post-audit 整改（20 个提交）均在独立分支，尚未进入 `main`。
- 开始前工作区：`D:/tmp2/_impl_41` 干净（`git status --short` 无输出）；无未提交用户修改。
- 本次新建分支：`post-audit-crosscheck-remediation`（基于 `e598105`），保留原有全部分支/提交/证据，未重写历史。
- 保护主工作树 `D:/tmp2/birdtrace-win`（分支 `b1-db-safety`）未被触碰；其第五轮三个未提交文件 sha256 仍为 `c032d8f7...`/`f1e35f0e...`/`ed492ab3...`。

## 2. 逐项核实与整改总表

> “源码核实”均为在本分支上重新读取源码/调用链确认，不是沿用历史结论。除 D2–D5 为产品决策/分析项外，其余问题均已先确认在当前源码中真实存在后修复。

| 编号 | 原审查结论 | 当前源码核实结果 | 是否仍存在 | 修改文件/函数 | 实际修改内容 | 对应测试 | 测试结果 | 遗留风险 |
|---|---|---|---|---|---|---|---|---|
| A1 | XMP 写回后 strong_hash 未即时刷新 | `refresh_photo_file_identity()` 只查/更新 `file_hash,size,mtime`，未读/写 `strong_hash` | 是→已修复 | `app/media.py`：新增 `file_identity()`；`app/db.py`：`refresh_photo_file_identity()` | 新增单次快照 `file_identity` 同时计算快速指纹+完整 SHA-256 并校验读取前后 stat 不变；XMP/rating 写回后更新 `file_hash,strong_hash,size,mtime` 为同一文件快照；`changed` 包含 strong 变化 | `tools/verify_crosscheck_data.py::test_a1_identity_xmp_sidecar` | PASS（含真实导入→XMP 写回→Sidecar 导出/回填、仅中间字节变化的强哈希刷新） | 真实相机大样/海量文件性能未重复测；同次快照已避免新旧错配 |
| A2 | 身份刷新失败没有可靠入队 | `stat`/hash 失败直接返回 `queued=False`，DB 更新失败才入队；`_mark_dirty_tx` 失败路径也未覆盖 | 是→已修复 | `app/db.py`：`refresh_photo_file_identity()`、`_queue_identity_refresh()`、`_write_identity_pending()` | 文件读取/stat/hash 失败、DB UPDATE/commit/_mark_dirty_tx 失败统一回滚并写待刷新队列（保留 error/时间）；队列损坏时不覆盖原件并另存证据；返回 `queue_error` | `verify_crosscheck_data.py::test_a2_a3_identity_queue` | PASS（文件缺失、DB 触发器失败、dirty 状态损坏三类故障均入队并可重启恢复） | 真实磁盘满/断电依赖文件系统；队列文件损坏时无法追加新任务，但明确返回失败+证据不静默丢 |
| A3 | 身份刷新队列坏条目被静默丢弃 | `process_pending_file_identities()` 对非 dict/缺字段 `continue`，重写队列时直接丢弃；整队列损坏不写证据 | 是→已修复 | `app/db.py`：`_identity_queue_item_valid()`、`_queue_identity_refresh()`、`_clear_identity_pending_for()`、`process_pending_file_identities()` | 逐条 schema 校验；有效条目独立处理；无效条目保留原对象在队列 + 另存 `recovery_reports/diag_corrupt_*` 诊断；成功/已删除照片才移除任务；缺文件有效任务保留 last_error；整队列损坏保留原文件+诊断并返回失败 | `test_a2_a3_identity_queue` | PASS（混合 null/字符串/数字/缺字段/已删除/缺文件条目；第二次启动仍识别坏条目不冒充成功） | 无效条目的清除目前需人工处理队列/诊断文件，尚未提供 GUI 清除按钮 |
| A4 | 隔离操作 DB 已提交后仍可能回滚文件 | `quarantine_move/restore` 的 `except` 在 DB commit 后的日志写/cleanup 失败时仍调用 `_rollback_entry_files()` | 是→已修复 | `app/core/quarantine_ops.py`：`quarantine_move()`、`quarantine_restore()` | 增加 `committed` 标志：DB 提交后任何异常不再反向回滚文件，只记录 `db_committed`/保留日志/返回明确失败交由重启恢复；提交前失败仍按原规则回滚；同进程注入“DB 已提交但后续日志写失败”与 cleanup 失败 | `verify_crosscheck_data.py::test_a4_a5_quarantine`；`tools/verify_post_audit_quarantine.py` | PASS（move/restore 提交后日志失败、cleanup 失败均保持 DB=文件位置，重启恢复完成；原跨卷/中断/并发测试全 PASS） | 未做真实断电/断电文件系统损坏注入 |
| A5 | 隔离区恢复日志缺少逐项结构校验 | `_recover_locked()` 只检查顶层 dict/entries list；entry 非 dict 会调用 `.get` 崩溃；未知 kind 走默认 move 分支；损坏 JSON 改名跳过 | 是→已修复 | `app/core/quarantine_ops.py`：新增 `_SHA_RE/_valid_abs_path/_validate_journal_op`，重写 `_recover_locked()` | 校验 format/op_id/文件名匹配/kind/state/entries idx/photo_id/qid/files role/src/dst 绝对路径/sha256/size/mode/file state/tmp；未知 kind 不落入 move；损坏/非法日志原件逐字节保留不跳过不改名；历史 `.corrupt-` 文件也持续报未解决；返回错误进入人工处理 | `test_a4_a5_quarantine` | PASS（16 种非法/损坏日志全部报错、原件保留、文件未移动；合法测试仍 PASS） | 非法隔离日志的人工修复需手工编辑/移除并确认；无自动修复 |
| A6 | 隔离区恢复失败必须进入启动门禁 | `Library.__init__` 只把 `_quarantine_recovery`/`_identity_recovery` 存属性，`startup_gate` 不检查 | 是→已修复 | `app/core/db_recovery.py`：新增 `_library_recovery_problems()`/`_handle_library_recovery_block()`；`startup_gate()` 新库与旧库 `_build_library` 后均检查 | 隔离区/身份恢复失败或未知 → 调用 `ui.blocked_action` 展示明确原因并返回 `status=blocked, reason=recovery_incomplete`；`main.py` 原路径对非 ready 打印并退出 1；关闭已构造 Library；成功时才放行 | `verify_crosscheck_data.py::test_a6_a7_startup_gate`；`verify_db_startup_gate.py` | PASS（隔离区非法日志、损坏身份队列均 blocked 且给出用户可见说明；原 startup gate 测试 PASS） | 真实桌面模态框人工点击流程仍属 GUI 人工验收；依赖 block UI 接口 |
| A7 | 损坏 ops journal 后续启动可能不再触发门禁 | `_ops_journal_state`/`reconcile_ops_journal` 忽略 `.corrupt-*`；根 `_needs_attention.json` 不参与启动判断 | 是→已修复 | `app/core/db_recovery.py`：新增 `_resolved_corrupt_keys()`/`attention_state()`/`resolve_attention()`；`startup_gate()` T5 后新增持续门禁 | 每次启动检查根 `_needs_attention.json` 与 ops_journal `.corrupt-*`（含按 sha256 匹配审计）；损坏/不可读 attention → `attention_state_unknown` blocked；未解决项 → `attention_pending` blocked；`resolve_attention(root,note)` 先写 `recovery_reports/attention_resolved_*.json` 审计成功后才清 attention 列表，`.corrupt-*` 原件保留 | `test_a6_a7_startup_gate`；`verify_db_reconcile_convergence.py`、`verify_db_reconcile_journal_integrity.py` | PASS（跨两次启动持续 blocked；仅删 attention 仍被 .corrupt 阻断；写审计后放行；损坏 attention 文件 blocked+证据；原 reconcile 测试 PASS） | 审计解除目前是 API（尚无启动阻断界面的一键处理按钮），需人工处理后调用/后续加 UI |
| A8 | 数据包 apply_state 恢复日志逐项校验 | `_recover_interrupted_apply` 仅字段级 try，不校验路径/备份逃逸/哈希/状态枚举/entry 类型；损坏 state 被改名后下次可继续启动 | 是→已修复 | `app/core/data_pack.py`：新增 `_safe_under/_validate_apply_state/_normalize_apply_state`；重写 `_recover_interrupted_apply` 入口校验 | 校验 format/state 枚举/ts 安全字符/backup 位于 `<图库>/data_backup` 内/entries 每项 path 白名单与重复/布尔 existed/old/new sha256 格式；非法状态保留原 apply_state.json 不动并 `blocked=True`；反复启动均 fail closed；备份缺失走 rollback_failed 阻断 | `verify_crosscheck_data.py::test_a8_a9_data_pack`；`verify_post_audit_data_pack.py` | PASS（entry_null/path_escape/sha_bad/state_unknown/backup_escape/format_bad 均 blocked+文件零修改+state 保留+二次启动仍阻断；backup_missing blocked；原 data_pack 测试 PASS） | 极端真实磁盘损坏仍依赖 OS/备份；人工恢复需手工修复/移除 state |
| A9 | 数据包 committed 状态日志写入失败仍继续成功收尾 | `apply_pending` 捕获 committed 写入异常后仅记 diagnostics，仍写 settings/清 pending/删 state | 是→已修复 | `app/core/data_pack.py`：新增 `_verify_apply_state_persisted()`；`apply_pending()` 调整 committed 写入/回读校验进入替换 try 回滚路径 | 全部替换后先在事务失败回滚保护范围内写 committed 并回读精确校验；写失败或校验失败抛错进入整体回滚（旧文件恢复、不更新 applied、不清 pending、不删待安装清单）；只有 committed 确认落盘后才执行成功收尾 | `test_a8_a9_data_pack`；`verify_post_audit_data_pack.py` | PASS（写入异常/no-op 未落盘均回滚；子进程 committed 落盘前中断后磁盘 state=replacing，下次恢复回滚；原 committed 中断/正常路径测试 PASS） | 断电时刻在原子写前后的物理持久性依赖 OS/文件系统缓存（写入已 fsync+replace+回读） |
| A10 | 公开凭据扫描必须失败关闭 | `_strings_from_py` 解析失败返回 []；`local_sensitive_values` 吞异常；`_scan_values` 跳过读取失败；目录遍历异常静默 | 是→已修复 | `packaging/credential_gate.py`：`_safe_exc`、`_strings_from_py`、`local_sensitive_values`、`_list_dist_files`、`_scan_values`、`verify_public_dist` | 来源存在但读/AST/加载失败抛 CredentialGateError；dist 遍历用 os.walk onerror，符号链接/非普通文件/stat/read 失败全部记为 problems；扫描不完整即失败；错误只输出文件/异常类型，不泄露密钥文本；`enforce` 仍中止构建 | `verify_crosscheck_data.py::test_a10_credential_gate`；`verify_post_audit_io_packaging.py` | PASS（产物读失败/AST失败/凭据helper异常/walk错误均 ok=False 且无密钥文本；原门禁测试 PASS） | 构建机本地无实际凭据文件（扫描0值）为环境事实；模块排除与 assert_pkg_100 仍验证；真实构建将在后节重建验证 |
| A11 | Sidecar 回填未知鸟种可能清空原有非人工标注 | `apply_entry()` 在 species 校验之前就 `DELETE FROM records WHERE photo_id`；全未知 code 被跳过导致原记录丢失 | 是→已修复（追加项） | `app/core/sidecar.py`：新增 `_filter_recognized_records()`；重写 `apply_entry()` records 分支；`apply_for_imports()` 记录 unsupported 失败 | 先解析/按 rank 去重/按当前 species 库筛选；只有至少一条可识别记录才删除并替换原非人工标注；全未知则保留原记录，返回 `records_status="unrecognized", unsupported=True, unrecognized=True, unrecognized_codes, records_skipped, diagnostic`；混合只应用已知并标 partial；人工记录/手工来源继续 human_kept 保护；SAVEPOINT 原文保留 | `verify_crosscheck_data.py::test_a11_sidecar_unknown_species` | PASS（全未知保留原记录+明确诊断；混合只应用已知；人工记录保护；插入触发器异常导致旧记录/rating/aesthetic 整条回滚） | `apply_for_imports` 对全未知条目记 failed（不再静默）；无效条目字段类型仍走既有 validate_entry |
| B1 | 正式关闭中不得继续重建主窗口 | `_rebuild_window()` 对 `shutdown_in_progress` 直接 `break` 后继续构造 `MainWindow` | 是→已修复 | `app/ui/settings_page.py`：`_rebuild_window()` | `shutdown_in_progress` 立即恢复旧窗 enabled、状态提示“正在关闭，已中止窗口重建”并 return False；不再进入 MainWindow 构造 | `tools/verify_crosscheck_ui.py::test_b1_b2` | PASS（关闭中返回 False、不询问超时、不调用 MainWindow） | 关闭中重建入口由 `stop_for_rebuild` 状态机决定；真实进程退出路径原测试仍 PASS |
| B2 | 重建期间禁止新任务且取消可恢复 | `stop_for_rebuild` 只 `_shutting_down` 判断，未建立 rebuilding 状态；等待期间新任务可能启动；取消后未恢复状态 | 是→已修复 | `app/controller.py`：新增 `_rebuilding/_rebuild_prev_timers/_tasks_blocked/tasks_blocked/is_rebuilding/_enter_rebuild_state/cancel_rebuild`；重构 `stop_for_rebuild`；各任务入口改 `_tasks_blocked()`；`_auto_scan_roots` 重建时延后；`_flush_sidecars_tick` 全捕获；`app/ui/settings_page.py` `_host_tasks_blocked` 校验并禁用旧窗/失败回退；`app/ui/import_page.py` `_shutdown_blocks_tasks` 支持 rebuilding | 重建开始即进入独立 rebuilding 状态（不设 `_shutting_down`），停 sc/vid timer，统一停止清单；等待超时/取消保留旧窗；取消 `cancel_rebuild()` 解除状态并恢复 timer；允许重入等待；错误/取消恢复旧窗启用；设置页/导入页新任务入口拒绝 | `test_b1_b2`；`verify_post_audit_windows.py`；`verify_window_management.py`；`verify_prefs_memory.py` | PASS（事件循环中触发识别/自动扫描/视频唤醒/导入入口均被拒绝、timer 停止；取消恢复计时器与新任务入口；原窗口重建测试 PASS） | 其它未纳入 controller 清单的独立对话框后台线程（导出/关于页检查等）不由本状态机管理；如需全 UI 统一需后续扩展 |
| B3 | 导入目录扫描不得静默漏子目录 | `scan_sources()` 的 `os.walk` 无 onerror、scandir/stat 异常吞掉、返回纯 list 无完整性信息 | 是→已修复 | `app/core/importer.py`：新增 `ScanResult(list)`（errors/complete）；重写 `scan_sources()`；`app/ui/import_page.py` `_set_sources()` 显示不完整提示 | `os.walk(onerror=...)`、symlink 检查、scandir/stat 异常逐项记录 path/stage/error；保留已成功扫描结果；返回 `.complete=False`；导入页来源标签/状态/工具提示明确显示不完整数量与首个失败路径 | `verify_crosscheck_data.py::test_b3_scan_sources_errors`；`verify_crosscheck_ui.py::test_b3_import_label` | PASS（walk/scandir 注入错误仍保留成功文件并报告；导入页显示“扫描不完整”） | `ScanResult` 继承 list 保持旧调用兼容；无法读取目录仍可能漏文件但已明示 |
| C1 | 自动预选必须原子提交 | `_apply()` 依次对 keep/pending/reject 调 `set_pick()` 各自 commit；失败部分成功；MarkUndo push 与提交不一致 | 是→已修复 | `app/db.py`：新增 `set_pick_groups_atomic()`；`app/ui/auto_cull_dialog.py`：`_apply()`；`app/core/mark_undo.py`：`discard_last()` | 三组在同一 `BEGIN IMMEDIATE` 事务更新、一次标 dirty/commit，任一组异常整体 rollback；失败返回错误提示且不关闭对话框、丢弃刚 push 的撤销步；成功才记 prefs/计划并保留一步撤销 | `verify_crosscheck_ui.py::test_c1_auto_cull` | PASS（触发器使 reject 组失败时 keep/pending 一并回滚、无撤销步；成功三组提交并可一步撤销还原） | 极端并发下 SQLite 锁冲突会整批失败并提示，不会部分落库 |
| C2 | 查重批量操作必须原子提交 | `_adopt_all` 逐张 `_mark_drop` 各自提交；`_undo_all` 逐张 `set_pick`；失败会部分成功且撤销栈含虚假步骤 | 是→已修复 | `app/ui/dup_dialog.py`：`_mark_drop/_restore_pid/_commit_group/_adopt_group/_adopt_all/_undo_all`；`app/db.py`：新增 `batch_transaction()` 事务保持；`set_species_batch()` 事务；`app/ui/timeline/select_bar.py` 批量标记/打星入口 catch+discard；`mark_undo.discard_last()` | “全部采用建议/单组采用建议”: 单次 push 撤销步后在同一 `BEGIN IMMEDIATE` 事务内逐张调用 `set_pick`（兼容对 `set_pick` 的故障注入），任一异常整体 rollback、丢弃撤销步并显示失败；`_undo_all` 同样事务内逐张 `set_pick` 恢复原 pick/note（无 `batch_transaction` 才回退 `restore_mark_snapshot`），失败丢弃刚 push 步；单张/本组失败可回滚并提示；`set_species_batch` 也包事务回滚；时间线批量入口失败明确通知且不留撤销步 | `verify_crosscheck_ui.py::test_c2_dup`；`verify_dup_cull.py`；`verify_culling.py` | PASS（触发器使全部/单组/撤销全部中途失败时无部分修改、状态明确失败、无虚假撤销步；成功与撤销还原正确；原查重/选片回归 PASS） | 批量“移除记录”仍逐张执行（本项聚焦批量标记；原行为未改，如需原子移除可另立项） |
| C3 | 分享卡不得覆盖用户已有文件 | `_CardsWorker` 只用进程内 `_used` 判重，不检查目标目录已有文件；直接 `pm.save(dst)` | 是→已修复 | `app/ui/batch_share_dialog.py`：`_CardsWorker._pick_name()`、`_place_no_replace()`、`run()` | 分配名字同时检查 `_used` 与磁盘 `lexists`；保存到同目录唯一 `.name.uuid.part.png`；用硬链接/独占创建落位，遇竞态 `FileExistsError` 自动重新取不冲突名字；已有文件不覆盖 | `verify_crosscheck_ui.py::test_c3_c4_batch_share`；`verify_batch_share.py` | PASS（预置同名 PNG 保留原字节，新卡自动用 `_2` 等名字；无 `.part` 残留；原 batch_share 回归 PASS） | 极端并发下硬链接失败已回退独占创建；跨不同文件系统行为使用同目录临时文件避免 |
| C4 | 分享卡保存失败不得误报成功 | `pm.save()` 返回值被忽略；失败仍加入 exported；直接写目标可能留下半成品 | 是→已修复 | `app/ui/batch_share_dialog.py`：`_CardsWorker.run()` | `QPixmap.save()` 返回 False 或临时文件缺失/空 → 抛错视为失败，清理本次临时文件；已成功张保留；`done` 携带错误文本，UI 报告部分成功数量与保留目录 | `test_c3_c4_batch_share`；`verify_batch_share.py` | PASS（第二张 save=False 时仅第一张保留、错误文本明确、无临时/半成品残留） | 渲染异常仍按原 P3 收尾并保留已完成张；不含磁盘满物理测试 |
| C5 | MarkUndo 缓存生命周期弱引用失效 | `_CACHE` 存实例且实例 `self._lib=lib` 强引用，弱引用永不释放；Library.close 不清理 | 是→已修复 | `app/core/mark_undo.py`：实例改 `_lib_ref=weakref.ref(lib)`、`forget_library()`、`_require_lib()`、closed 失败返回、`discard_last()`；`app/db.py`：`Library.__init__` `_closed` 标记、`close()` 调用 `forget_library()` | 缓存仅存 lib 弱引用 + 实例弱引用 lib；被 GC 后弱引用回调清缓存；关闭图库清缓存并置 `_closed`；旧实例 `undo()` 返回 `{ok:False,error:"library_closed"}`，`get()`/push 拒绝 closed；重开同路径得到新实例不串撤销栈 | `verify_crosscheck_data.py::test_c5_mark_undo_lifecycle`；`verify_notify_undo.py` | PASS（weakref+gc 证明 Library 可回收；重开同路径新实例；close 后缓存清理/旧实例明确失败；原撤销测试 PASS） | 直接 `lib.conn.close()` 不经过 Library.close 时依赖 SQLite 连接报错与 `_require_lib`；建议调用 Library.close |
| C6 | 单张 XMP 写回失败必须可见 | `_after_file_write` 对非 external_modified 失败不记录；`set_rating` 无结果；查看器/对比无失败提示 | 是→已修复 | `app/core/rating_sync.py`：`_load/_save/record/clear/writeback_failure()`、`_after_file_write()`、`set_rating()` 返回结构化结果、`write_back_batch` 记录失败；`app/core/xmp_write.py`：`maybe_write_for_photo_detail()` 记录 write/db_refresh 失败；`app/ui/viewer.py`：`wb_lab` + `_refresh_writeback_status()`；`app/ui/compare_dialog.py`：`_rate()` 保存结果、`_render()` 显示失败提示（去重同照片） | 失败原因/详情/DB 星级/路径持久化到 setting `xmp_writeback_failures` + `lib.xmp_writeback_failures`；外部修改仍记 `xmp_conflicts`；DB 星级绝不反向回滚；写回/刷新成功清失败状态；查看器/对比弹窗显示“库内星级已保存、文件可能旧值”；`write_back_batch` 保留原精确计数 | `verify_crosscheck_ui.py::test_c6_rating_failure_ui`；`verify_rating_writeback.py`；`verify_post_audit_xmp.py` | PASS（失败后 DB=5、状态/原因持久化；查看器/对比可见；成功后清除；原 rating_writeback/xmp 测试 PASS） | UI 失败提示为被动显示；无“重试写回”单张按钮（批量工具已有）；真实非 JPEG/磁盘满物理场景另列 |
| C7 | Sidecar 版本兼容策略 | `format` 仅检查前缀，任意 major 当 /1 读取，导出直接写 `/1`，不保留未知顶层字段 | 是→已修复 | `app/core/sidecar.py`：新增 `SUPPORTED_MAJOR/_KNOWN_ENTRY_KEYS/SidecarFormatError/parse_sidecar_format`，修改 `read_sidecar_detailed/export_folder`；`app/db.py`：`flush_sidecars_detailed` 错误说明 | 明确解析 major/minor；非 `/1` major 返回 `status="unsupported_version"`+major，导出返回 None 不覆盖原件，`apply_for_imports` 记明确 failed；major=1 导出保留未知顶层字段与同照片条目未知字段，同时本库管理的已知字段（file/content_sha256/records/no_bird/rating/aesthetic/spot/pick/pick_note/tags/cp）以当前库值为准，已清空的 tags 等不得从旧 Sidecar 回填；保留原 format 字符串不降级 | `verify_crosscheck_data.py::test_c7_sidecar_version`；`verify_b2_tag_001.py`；`verify_post_audit_sidecar.py`；`verify_sidecar.py` | PASS（/2 读取 unsupported、导出原件逐字节不变、回填失败；/1 未知字段保留且已清空 tags 不回填；原 tag/侧车/导入测试 PASS） | 未知 major 元数据完全拒绝而非局部读取，避免误解语义；未来若发布 /2 需实现显式迁移/兼容层；CI run 45 曾暴露“已知但已清空字段被当未知字段保留”回归，已由 `3efdbeb` 修复并由 CI run 46 验证 |
| D1 | 静态站恢复清理 TOCTOU | `_recover_interrupted_swap` 初次筛选后直接 `rmtree(stale)`/`rename(managed[-1],dest)`，检查与删除/移动间无身份复核 | 是→已修复（风险复现注入） | `app/core/static_site.py`：新增 `_cleanup_target_valid()`、`_cleanup_stale_managed()`；重写 `_recover_interrupted_swap()` | 清理前复核 identity/非 reparse/托管标记；先改名到唯一 `.cleanup-*` 临时名，再复核身份/标记后 rmtree；身份不符尝试恢复原名并保留；恢复改名同样复核父目录/候选身份/目标不存在，竞态替换则尝试还原候选 | `verify_crosscheck_data.py::test_d1_static_recovery_race` | PASS（清理改名与恢复改名两处竞态注入均被二次身份复核阻断，用户目录/托管旧目录均保留；当前站点不变） | 极端恶意并发 rmtree 窗口仍由 OS 文件锁/身份复核缩小；未将其描述成曾发生数据损坏 |
| D2 | 静态站统计范围核实 | 存在器材/时段/省份鸟种/年度/作品集卡片/署名等与统一公开过滤不一致 | 核实存在，不改行为 | 无代码变更 | 已完成准确来源与影响分析（见 `docs/CROSSCHECK_PRODUCT_DECISIONS.md` D2） | 文档分析 + `verify_static_site.py` | 分析完成；原 static_site 测试 PASS | 等待产品决策；隐私/口径一致性风险待拍板 |
| D3 | 生涯清单置信门核实 | `lifers()` 无 rank/置信/SITE/文件存在过滤；静态站生涯页行全库、仅缩略图/链接门禁；既有测试锁定 | 核实存在，不改行为 | 无代码变更 | 已明确当前实现、各使用点和可选规则影响（D3 文档） | 文档分析 + 既有 `verify_static_site.py`/`verify_count_logic.py`/`verify_b5_db_stats.py`/`verify_life.py` 预期 | 分析完成；不擅自改变当前规则 | 等待产品决策 |
| D4 | 年鉴鸟点隐私核实 | `yearbook.build_doc` 使用 `year_geo` 精确 `lat/lon/name`；地图/最多产鸟点/`first_site` 在预览与 PDF 同源输出；静态站仅省市 | 核实存在，不改行为 | 无代码变更 | 已列明全部导出字段、代码落点、A/B/C 方案（D4 文档） | 文档分析 + 既有 `verify_yearbook_v2.py` 预期 | 分析完成；默认隐私策略未改 | 等待产品负责人决定；分享暴露风险已披露 |
| D5 | 同图库多实例并发安全 | 无全生命周期单实例锁；仅启动短 `LibraryLock`、导入/导出临界区、隔离区专用锁；静态站/XMP/Sidecar flush/数据包 apply/备份轮转等无跨进程互斥 | 核实存在，不改行为 | 无代码变更 | 扩展审计表与方案 A/B 影响分析（D5 文档，继承 post-audit 决策） | 文档分析 + `verify_db_startup_gate.py`/隔离区并发测试 | 分析完成；未擅自加锁 | 等待产品决策；多实例并发风险待验证 |
| 文案 | 清理不符合 BirdTrace 定位的旧文案 | 产品 UI/说明/打包更新记录/poster 生成脚本中仍有 Lightroom 提法（测试夹具/历史审查材料按原样保留） | 是→已修复 | `app/ui/settings_page.py`、`app/ui/import_page.py`、`app/ui/timeline/actions.py`、`app/ui/timeline/select_bar.py`、`app/core/importer.py`、`app/core/xmp_write.py`、`app/core/rating_sync.py`、`app/exif.py`、`packaging/更新记录.txt`、`packaging/发布说明-1.0.0-test13-公开版.md`、`tools/make_intro_poster.py`、`tools/make_intro_poster_060.py` | 统一为“支持 XMP 的第三方软件”“外部照片编辑软件”“XMP-aware third-party software”等中性表述；删除“Lightroom 式/式导入/可见”等品牌暗示；无新增集成承诺；测试夹具里的第三方 Lightroom 命名空间字段保留用于真实兼容性测试 | 静态扫描 `rg Lightroom`（产品代码/发布说明 0 命中，测试夹具/历史证据除外）；`verify_i18n.py` 等 | PASS（产品代码/打包说明无旧定位文案；静态检查通过） | 历史文档/原始审查记录/测试夹具按任务书“保留历史”原则未改写 |

## 3. A11 专项（追加整改项）

- **原审查/追加发现**：`app/core/sidecar.py::apply_entry()` 在确认 Sidecar 中存在当前物种库可识别的记录之前，就先执行 `DELETE FROM records WHERE photo_id=?`；当 Sidecar 来自更新版本物种库、条目中 code 全部未知时，后续循环跳过插入，原有非人工标注被清空且没有任何错误结果。
- **修改前代码依据**（改前 `app/core/sidecar.py` 原 lines 421-459）：
  - `if recs and not _has_human_edit(lib, photo_id):`
  - 立即 `if n_local: lib.conn.execute("DELETE FROM records WHERE photo_id=?", ...)`
  - 随后查询 `valid` 并循环 `if code not in valid and conf not in valid: continue`；全未知时 `done["records"]` 保持 False、原记录已删除且返回仍像普通未应用。
- **修改后代码依据**（当前 `app/core/sidecar.py`）：
  - 新增 `_filter_recognized_records(conn, recs)`：先收集 code/confirmed 并分批查 `species` 表，过滤排序（按 rank）去重，返回 `recognized`、`skipped`、`unrecognized_codes`；不修改数据库。
  - `apply_entry()` 在 `_has_human_edit` 检查后先调用筛选；`recognized` 为空时**不执行 DELETE**，仅在 `done` 返回 `records=False, unsupported=True, unrecognized=True, records_status="unrecognized", unrecognized_codes=[...], records_skipped=N, diagnostic="..."`；只有存在有效记录才删除并插入，混合时 `records_status="partial"`、`unrecognized=True`、`records_skipped=N`、`unrecognized_codes=[...]` 并附 `diagnostic`；人工记录分支 `records_status="human_kept"` 保持不覆盖；原 `SAVEPOINT`/`ROLLBACK TO`/`RELEASE` 异常回滚完整保留。
  - `apply_for_imports()` 对 `unsupported` 的结果将 `photo_id/file_hash/folder/error="unrecognized sidecar species codes: ..."` 记入 `failed`，不静默当作成功；对应测试验证导入回填全未知时 `failed` 含 unrecognized 且原标注保留。
- **对应测试**（`tools/verify_crosscheck_data.py::test_a11_sidecar_unknown_species`）：
  1. 多个未知 species code（FUTURE_A/FUTURE_B）：原有 `OLD1/detect` 记录保持不变；返回 unsupported/unrecognized + 诊断；其他字段（rating）可安全回填；`apply_for_imports` 同场景明确列入 failed 且原记录不变。
  2. 已知+未知混合（UNKNOWN_X + KNOWN2 + UNKNOWN_Y confirmed=KNOWN1）：只入库 KNOWN2 与 KNOWN1（原 OLD1 被替换为仅可识别记录），返回 partial、`records_skipped=1`、`unrecognized_codes` 与诊断文本。
  3. 人工确认/手工记录（manual + confirmed_code）：保持原记录不变（`human_kept`）。
  4. 插入记录触发器注入异常：`apply_entry` 抛异常，SAVEPOINT 回滚恢复原 OLD1 记录，同条 rating/aesthetic 修改一并回滚。
- **实际执行结果**：PASS（上述 4 组断言全部通过；132 条 PASS / 0 FAIL；见 `docs/post_audit_crosscheck_evidence/raw/verify_crosscheck_data.txt`）。

## 4. 测试证据

### 4.1 新增专项测试
- `tools/verify_crosscheck_data.py`（无 Qt/无模型，已加入 `.github/workflows/ci.yml` 功能 job）：A1/A2/A3/A11/C5/C7/B3/D1/A4/A5/A6/A7/A8/A9/A10；包含故障注入（SQLite 触发器、写入异常/no-op/子进程中断、队列坏条目、目录遍历 onerror/scandir 注入、恢复清理竞态 rename 注入、凭据来源 AST/加载/遍历异常等）。
- `tools/verify_crosscheck_ui.py`（真实 Qt 平台，本地执行）：B1/B2/B3-UI/C1/C2/C3/C4/C6；覆盖 Qt 事件循环中触发新任务被拒绝、timers 停止/恢复、撤销栈一致性、文件不覆盖、QPixmap.save=False、查看器/对比失败提示。
- 原有专项回归：post-audit data_pack/xmp/sidecar/quarantine/io_packaging/p2 等 + 相关历史回归。

### 4.2 执行命令与结果
- **新增专项数据测试（无 Qt/无模型）**：命令 `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_crosscheck_data.py` → **132 PASS / 0 FAIL**，`CROSSCHECK_DATA RESULT: PASS`，exit 0；原始输出 `docs/post_audit_crosscheck_evidence/raw/verify_crosscheck_data.txt`。覆盖 A1–A11、B3、C5、C7、D1，含故障注入：SQLite 触发器/DB 写失败、身份队列坏条目、目录遍历 `onerror`/`scandir` 注入、静态站恢复清理/恢复改名竞态注入、`data_pack` committed 写失败/未落盘/子进程中断、凭据来源 AST/读取/遍历失败、Sidecar 未知/混合鸟种与 SAVEPOINT 异常回滚等。该脚本已加入 `.github/workflows/ci.yml` 功能 job。
- **新增专项 UI 测试（真实 Qt 平台，本地运行，非 offscreen）**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_crosscheck_ui.py <临时目录>` → **28 PASS / 0 FAIL**，`CROSSCHECK_UI RESULT: PASS`，exit 0，8.71s；原始输出 `raw/verify_crosscheck_ui.txt`。覆盖 B1/B2/B3-UI/C1/C2/C3/C4/C6（事件循环内新任务被拒绝、timer 停止/恢复、撤销栈、批量失败不部分成功、用户文件不覆盖、`QPixmap.save()=False`、查看器/对比失败提示）。该脚本依赖 PySide6，CI 未安装 Qt，故未纳入无 Qt CI job；不表述为官方 CI 全量覆盖或真实 GUI 人工验收。
- **相关回归（最后兼容性/故障注入改动后整批重跑 25 个脚本）**：**25/25 PASS**；汇总 `raw/final_rerun_summary.json`，逐脚本原始输出同目录 `verify_*.txt`（含 `verify_post_audit_xmp/quarantine/data_pack/sidecar/io_packaging/p2`、`verify_sidecar`、`verify_culling`、`verify_relink`、`verify_import_enh`、`verify_import_confirm`、`verify_auto_cull`、`verify_dup_cull`、`verify_batch_share`、`verify_rating_writeback`、`verify_notify_undo`、`verify_window_management`、`verify_post_audit_windows`、`verify_final_acceptance_fixes` 等）；另有早期相关回归批 36/36 PASS（`raw/regression_summary.json`）。这两批是“相关回归”，不描述为全量回归通过。
- **本地复现 CI 无 Qt 功能 job 全部 36 个脚本**：35 个首轮 PASS；`verify_b6_pack_001_002.py` 首轮在临时目录恢复阶段遇 `os.replace` 的 `[WinError 5]`（临时文件被系统扫描器短暂占用），单独复跑 **ALL PASS**，且 CI run 46 该步骤 PASS；首轮失败日志保留在 `raw/ci_functional/verify_b6_pack_001_002.first_run_failed.txt`，复跑输出在 `raw/ci_functional/verify_b6_pack_001_002.txt`，汇总在 `raw/ci_functional/summary.json`（含 `first_run_note`）。其余 35 个脚本原始输出均在 `raw/ci_functional/`。
- **历史侧车标签回归**：CI run 45 在 `390dfc5` 上因 C7 保留未知字段时误将本库已清空的 `tags` 从旧 Sidecar 回填，导致 `verify_b2_tag_001.py` 失败（2 FAIL）；修复提交 `3efdbeb` 后该脚本 PASS（`raw/ci_functional/verify_b2_tag_001.txt`），并新增 C7 断言验证已清空 `tags` 不回填（`verify_crosscheck_data.txt`）。
- **静态检查**：`COMPILEALL_OK`；`UNDEF_CANDIDATES=0 FILES=121 SKIPPED_STAR_IMPORT=0`（rc=0）；`DEAD_BLOCKS=0 FILES=353`（rc=0）；`I18N_STATIC CLEAN`（rc=0）；`SECRET_HITS=0 FILES=1438`（rc=0）；原始输出 `raw/static_checks.txt`。
- **文案扫描**：产品代码/打包说明/poster 脚本无 `Lightroom` 产品定位文案；测试夹具与历史审查材料按任务书保留（详见第 7 节）。

### 4.3 Windows 便携包构建与干净启动
- **构建源码**：`3efdbeb7212c40408da2280a20aa6be5e2ca7c52`（`post-audit-crosscheck-remediation`）；构建时工作树另含 `make_release.py` 自动刷新的 `assets/data/data_manifest.json`（`data_version=2026-12-17`，`built_at=2026-12-17T14:46:25`，SHA-256 `69d9dc7e6724967fbe86beb26fb0328803533bf5b9cc97bade8b0bc2c68a97ac`，随本报告/证据提交入库）。
- **构建命令与结果**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 packaging/make_release.py --public` → `BUILD_RC=0`；构建日志 `raw/build_public.log`，包含 `公开包凭据门禁通过：扫描 0 个本机凭据值，assert_pkg_100 --public 通过`、`RELEASE READY`。
- **公开包目录**：`packaging/dist-public/birdtrace/`（296 个文件，1,219,032,342 字节）；exe `鸟迹BirdTrace.exe` SHA-256 `595732e0c87606daa727d24c226b4c6ced12917b2efdfcb495c9eb5b68529e26`；清单 SHA-256 `69d9dc7e6724967fbe86beb26fb0328803533bf5b9cc97bade8b0bc2c68a97ac`。
- **公开包断言复跑**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/assert_pkg_100.py --public` → `PASS=253 FAIL=0`，exit 0；`raw/assert_pkg_100_public.txt`。这是静态/结构断言，不等于全部功能验收。
- **冻结包干净部署 E2E**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_post_audit_rc_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_crosscheck_evidence/raw/rc_e2e.json --screenshot-dir docs/post_audit_crosscheck_evidence/raw` → **PASS，exit 0，23/23 检查通过，elapsed 17.08s**；控制台 `raw/rc_e2e_console.txt`，JSON `raw/rc_e2e.json`。验证内容包括：复制 dist 到全新临时目录干净部署、冻结 exe 首启/建库/重开、导入 3 张本机未入库真实测试图片、缩略图、第三方 XMP 写入读回、DB 指纹刷新、Sidecar 导出与跨库回填、数据库备份与 startup_gate 恢复、冻结 exe 真实 ONNX 识别与美学评分、优雅退出/无残留 worker/再次启动。识别结果：`comkin1 0.999972651`、`mallar3 0.850979204`、`graher1 0.993665426`（top5=5），`aesthetic=3`；关闭结果 `{'wm_close_sent': 2, 'rc': 0, 'graceful': True}`。捕获的 2 张真实主窗口截图已实际打开查看：`raw/rc_first_launch.png`、`raw/rc_recognition_window.png`。测试后临时目录清理，未触碰真实用户图库；导入/缩略图/XMP/Sidecar/备份恢复通过同提交源码 API 对同一干净库执行，未逐项点击冻结 GUI，真实 GUI 人工点击流程仍属人工验收范围。
- **冻结包 dist E2E**：`tools/verify_b6_zip_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_crosscheck_evidence/raw/verify_b6_zip_e2e_rerun.json` → **ALL PASS，exit 0**；`raw/verify_b6_zip_e2e_rerun.txt`、`raw/verify_b6_zip_e2e_rerun.json`（资源清单完整、真实模型大小达标、冻结 exe 首启/建库/关闭/重开 quick_check 通过）。
- **发布 zip 生成与干净解压 E2E**：`tools/zip_release.py --src packaging/dist-public/birdtrace --out releases/BirdTrace-1.0.0-post-audit-crosscheck-rc-public-portable-win64.zip --prefix BirdTrace-1.0.0-post-audit-crosscheck-rc-public --force` → exit 0；zip 297 条目、**759,861,522 字节**、SHA-256 `9a1a2c29c83c6c52d9af5d02a30a40a45a15200a6fb951ece47b122c43ccfabb`（`raw/zip_release.txt`）。`tools/verify_b6_zip_e2e.py --zip releases/BirdTrace-1.0.0-post-audit-crosscheck-rc-public-portable-win64.zip --json-out .../raw/verify_b6_zip_e2e_release_zip.json` → **ALL PASS，exit 0**（`raw/verify_b6_zip_e2e_release_zip.txt`、`.json`）。校验值汇总 `raw/rc_checksums.txt`。
- **说明**：以上 E2E 为当前 Windows 11 构建机上的冻结包自动启动/建库/模型推理/退出链路与同源码 API 业务验证，不是真实用户图库/真实相机样本/真实全量 GUI 人工点击验收；不将其描述为“全部验收通过”。

### 4.4 CI
- **代码修复提交 CI**：`3efdbeb7212c40408da2280a20aa6be5e2ca7c52`（分支 `post-audit-crosscheck-remediation`）触发的 **CI run 46（run id `49994473395`）**：`completed success`；三个 job 全部成功——`static-checks`（`154105706337`）、`functional-checks`（`154105706745`）、`security-checks`（`154105706782`）；链接：https://github.com/passant2000/birdtrace-win/actions/runs/49994473395 ；元数据 `raw/ci_runs.json`（含各 step 结果）。
- **前一次失败与修复记录**：CI run 45（run id `49993600460`，提交 `390dfc568da9df5b999ead7b8b49b63ad627e9d6`）功能 job 在 `verify_b2_tag_001.py` 失败（`FAIL flush 后 sidecar 不再含旧标签`、`FAIL 其他库读取 sidecar 不再回填旧标签`）；原因与修复见第 2 节 C7 和 4.2 节，失败摘录保留在 `raw/ci45_tag_failure_excerpt.txt`，`raw/ci_runs.json` 的 `prior_failed_run` 有记录；修复提交 `3efdbeb` 后 run 46 全绿。
- **报告/证据提交 CI**：`c9adc49d5cc3ffbb76539cb191a837fdd30ee570`（`docs(crosscheck): final remediation report, full evidence and refreshed manifest`）触发的 **CI run 47（run id `49995864037`）**：`completed success`；`static-checks`、`functional-checks`、`security-checks` 三个 job 全部 success；链接：https://github.com/passant2000/birdtrace-win/actions/runs/49995864037 ；元数据 `raw/ci_runs.json` 的 `evidence_commit_run`。本报告最后一段 CI 元数据更新为 docs-only 提交，最终 HEAD SHA 见最终交付回复与 `git rev-parse HEAD`。

## 5. 产品决策清单（未混入已修复问题）

详见 `docs/CROSSCHECK_PRODUCT_DECISIONS.md`：
- **D2**：静态站器材/拍摄时段/省份鸟种/年度/作品集卡片/署名统计是否统一为公开照片口径（推荐统一 A，未改）。
- **D3**：生涯清单是否应用置信/公开门（当前无门；既有测试锁定，未改）。
- **D4**：年鉴精确鸟点/鸟点名称默认隐私策略（推荐默认省级+主动选择精确鸟点 B，未改）。
- **D5/P1-22**：同图库全生命周期单实例锁（推荐 A，未实施）；现有锁范围/风险表已扩展。
- 另：`docs/POST_AUDIT_PRODUCT_DECISIONS.md` 原有 P2-03 静态站统计、P2-04 年鉴隐私、P1-13 符号链接、P2-02 撤销语义、NA-03 旧站点标记兼容等待用户确认项保持有效；本轮 D2–D5 分析与其一致并补充新代码依据。

## 6. 未解决问题与遗留风险

1. **产品决策待用户确认**：D2/D3/D4/D5（及前轮 P1-22/P2-03/P2-04/P1-13/P2-02/NA-03）；本轮按任务书未擅自改变产品行为。
2. **人工/真实环境项未验证**：真实 GUI 人工点击验收、真实图库原件/副本恢复演练、真实 5 万张图库副本备份复测、F2 OS 崩溃/F3 断电、非 NTFS（FAT32/exFAT/SMB/ReFS）、Cloudflare 生产清理（需授权）、真实照片样本第三方 XMP 兼容性、物理键盘/任务栏/多显示器/DPI 人工桌面项。
3. **恢复阻断后的处置入口**：A6/A7/A8 对损坏恢复状态按 fail-closed 阻断启动；当前提供 `db_recovery.resolve_attention(root, note)` API + 审计文件/诊断证据，尚无启动阻断界面的图形化“记录处理审计并解除”按钮；隔离区非法日志/身份队列坏条目/损坏 apply_state 需人工修复或移走（原件均保留）后再启动。建议后续加图形化恢复向导。
4. **A10 本地凭据扫描**：构建机当前无本地凭据文件/环境变量（扫描 0 个本机值），门禁的模块排除/assert_pkg_100 与失败关闭逻辑已验证；真实带凭据构建机上的值扫描未在本机验证（不打印密钥；只做失败关闭代码/测试验证）。
5. **B2 任务范围**：controller 清单内后台任务、设置页数据更新/完整性线程、导入预览/导入/扫描、timer 均已受 rebuilding 状态约束；未纳入 controller 独立清单的对话框自建线程（导出向导/关于页检查等）不在本轮统一状态机覆盖内，列为后续可扩展项。
6. **C2 批量移除**：本轮聚焦批量标记/星级/采用建议/撤销全部原子性；`remove_photo` 批量移除逐张执行语义未改。
7. **测试平台**：`verify_crosscheck_ui.py` 使用真实 Qt 平台本地运行，CI 未安装 PySide6/Qt，故未纳入无 Qt CI（CI 只跑 `verify_crosscheck_data.py`）；不把这些测试表述为官方 CI 全量覆盖或真实 GUI 人工验收。

## 7. 第五组文案清理说明

- 保留测试夹具中真实第三方 `Lightroom Classic` 名称/命名空间 URI（用于验证第三方 XMP 字段保留），以及历史审查/原始证据文本不改写。
- 清理的产品定位文案见第 2 节文案行；无新增任何软件集成/插件/往返承诺。

## 8. Git 提交与发布状态
- **独立整改分支**：`post-audit-crosscheck-remediation`，从 `post-audit-remediation` 原 HEAD `e59810503375dffdcfbff7773abc452e177c01dd` 新建；未改历史、未合并 `main`、未正式发布。
- **本次提交**：
  - `390dfc568da9df5b999ead7b8b49b63ad627e9d6`：A1–A11/B1–B3/C1–C7/D1 + 文案中性化 + 专项测试/决策分析（31 文件，+4418/-403 初始批次；对应 CI run 45 记录）。
  - `3efdbeb7212c40408da2280a20aa6be5e2ca7c52`：修复 C7 保留未知字段时误回填已清空已知字段（tags）的回归；补强 A11 导入回填未知鸟种测试与 partial 诊断；对应 **CI run 46 全绿**。
  - `c9adc49d5cc3ffbb76539cb191a837fdd30ee570`：最终报告、完整证据与构建自动刷新的 `assets/data/data_manifest.json`（93 文件，+6611/-1；仅文档/证据/manifest，不修改代码行为）；对应 **CI run 47 全绿**。
  - 最后一段 CI 元数据 docs-only 提交（更新本报告 CI 记录与 `ci_runs.json`）：紧随 `c9adc49` 的最终 HEAD，其 SHA 见交付回复与 `git log -1`。
- **远端/保护状态**：`origin/main` 仍为 `bd17f1712313f56204c8abc752c7033f7a8744b6`（未改动）；`origin/post-audit-remediation` 仍为 `e59810503375dffdcfbff7773abc452e177c01dd`；保护主工作树 `D:/tmp2/birdtrace-win`（分支 `b1-db-safety`，HEAD `430c192337c7961bd8ba1ad316e6db27b2d3eda9`）三个未提交文件 SHA-256 仍为 `c032d8f7...`（`app/core/db_reconcile.py`）、`f1e35f0e...`（`app/core/importer.py`）、`ed492ab3...`（`app/core/ops_journal.py`）；未触碰真实图库。
- **约束遵守说明**：SQLite 仍是唯一工作存储/查询源；`.birdtrace.json` 仍是镜像/同步/恢复机制；未新增 `PhotoSpecies`/`Sighting` 表或数据库迁移（本轮无 schema 变更）；未改动识别管线/模型/接口；人工确认优先、非 RAW 管理、无外部编辑器集成/插件、无全生命周期单实例锁、未改静态站置信门与年鉴隐私策略；未操作真实图库；未通过放宽断言/跳过测试/吞异常使 CI 变绿。
- **发布状态**：**当前不允许合并 `main`、不允许正式发布**；公开 RC 仅作为本次整改验证产物保存在本地 `releases/BirdTrace-1.0.0-post-audit-crosscheck-rc-public-portable-win64.zip`（未上传正式 release），需等待独立源码复核与产品决策。

## 9. 结论与状态边界

- 本报告不自行宣布“全部验收通过”；最终由 ChatGPT/独立复核基于实际提交进行验收。以下状态按任务书分类列出：
- **已修复并验证**：A1–A11、B1–B3、C1–C7、D1（代码修复 + 新增专项/故障注入测试 + 相关回归测试通过；CI run 46 三个 job 全绿；Windows 公开 RC 构建与干净部署/zip E2E 结果见第 4.3/4.4 节）。
- **已修复但验证不完整**：
  - A6/A7/A8：恢复阻断的 `ui.blocked_action` 接口与启动门禁由自动化覆盖，但真实桌面阻断对话框的人工点击/人工恢复操作流程仍属人工验收范围；
  - A10：失败关闭代码与故障注入（AST/读取/遍历/加载失败、产物读失败）已验证，本机无本地凭据文件（扫描 0 个值）且本机公开构建自动门禁通过，但“真实带本地凭据文件的构建机上的值扫描”未在本机复验（避免伪造凭据文件/不打印密钥）；
  - B2：controller 任务清单、设置页数据更新/完整性、导入页预览/导入/扫描与 timer 已受 rebuilding 状态约束，独立对话框自建后台线程未纳入统一状态机；
  - C3/C4：覆盖预置同名文件保留、无临时残留、`QPixmap.save()=False` 注入与 `exported` 失败报告，但无真实磁盘满等物理故障注入；
  - 其余项的真实 GUI 人工点击、真实相机样片、真实非 NTFS/断电/跨卷环境见第 6 节。
- **尚未修复**：本轮清单内代码缺陷无未修复项；D2–D5 按任务书属产品决策/分析项，未擅自改变行为。
- **风险待验证**：见第 6 节第 1–7 项（真实图库/真实相机样本/真实 GUI 人工操作/F2 崩溃/F3 断电/非 NTFS/物理键盘等）。
- **等待用户决策**：D2、D3、D4、D5 及前轮产品决策项（P1-22、P2-03、P2-04、P1-13、P2-02、NA-03）。
- **当前不允许合并 `main`、不允许正式发布**；需独立复核与产品决策完成。
