# BirdTrace 1.0 Post-Audit 最终整改报告

- 审查基准：`1e2cc2693e09b1dfb51d6d80ae253e9673568b6a`（分支 `final-accept-41`，CI run #38 全绿）
- 整改分支：`post-audit-remediation`（从 `1e2cc26` 新建，未合并 `main`，未正式发布）
- 整改日期：2026-12-17
- 最终代码/证据提交：`70cd1662ecd38870fb265776d3fec4d62bee8241`（本报告及全部证据所在提交；分支 `post-audit-remediation`；远端 `origin/post-audit-remediation`）
- 报告/CI 记录提交：本提交（仅更新本报告 CI 记录与 `docs/post_audit_evidence/raw/ci_runs.json`，不改变代码/证据内容；其 SHA 见交付回复与当前 git HEAD）
- 配套产品决策报告：`docs/POST_AUDIT_PRODUCT_DECISIONS.md`
- 原始证据目录：`docs/post_audit_evidence/`（`raw/`、`full_regression/`）
- 说明：本报告按任务书要求逐项区分 **已修复并验证 / 已修复但验证不完整 / 尚未修复 / 风险待验证 / 等待用户决策**；不自行宣布最终独立验收通过。

## 1. 本次整改提交列表

| 提交 | 说明 |
|---|---|
| `6005491` | P0-01 静态站输出目录路径安全校验、站点所有权标记、TOCTOU 防护与专项测试 |
| `b357230` | P1-01..08 Sidecar dirty 三态/损坏保护/并发 generation flush/损坏 Sidecar 保护/诊断文件保护/回填校验与 SAVEPOINT/退出未同步提示/隔离区可恢复操作日志 |
| `5bd1fdd` | P1-09..15 数据包更新异常回滚、XMP 外部修改冲突保护/DB 指纹刷新/稳定备份分组、符号链接导入策略、扫描错误报告、公开打包自动凭据门禁 |
| `f2a40d4` | P1-16..20 整窗重建统一关闭状态机、WindowRegistry 强引用释放、Compare/Cull/Spot 复用刷新、真实 QThread SQLite 连接测试、年鉴导出线程生命周期；P2-01/02/05/06 强指纹二次校验/批量撤销原子语义/静态站前端安全/诊断文件统一保护 |
| `e3859d6` | Post-audit 产品决策报告、修正历史验收报告（W11 拆分/Lightroom 表述/CI 状态/脚本数量说明）、CI 增加 post-audit 无 Qt 检查 |
| `81a369e` | 测试去夹具依赖（XMP/隔离区/地图）并补充 symlink 逻辑分支回退测试；`.gitignore` 增加公开构建目录 |
| `efd1a2b` | P2 地图 SVG 断言在无本地只读几何夹具的干净检出中安全降级（服务端转义原语仍测） |
| `0602216` | 隔离区测试在无第二磁盘卷的 CI runner 上明确 SKIP 跨卷真实断言（本地 C:/D: 仍实测） |
| `3ea172c` | NA-01（全量回归发现）：relink 旧目录已移动/不存在时清理陈旧 dirty，避免退出提示无法清除；补 P2 [1b] 断言；刷新内置数据清单 |
| `70cd166` | 汇总 post-audit 回归/修复证据、最终 RC 构建与端到端验证记录、最终报告（代码/证据提交；CI run #43 全绿） |
| 本报告 CI 记录提交（SHA 见交付回复） | 仅更新本报告 CI 记录（补入 run #39/#43 与当前 Git 状态）与 `ci_runs.json`（docs-only，不改变代码/证据） |

> 原始基准提交 `2d003f1` 仍保留在 `impl-41` / `b1-review`；`final-accept-41` 保留在 `1e2cc26`；未重写、覆盖或删除原始 41 轮材料；未强制推送；未合并 `main`；未发布正式版本。

## 2. 修改文件清单

### 代码/配置/测试/文档修改（1e2cc26..3ea172c，文件清单为相对 1e2cc26 的累计差异）

- `M` `.github/workflows/ci.yml`
- `M` `.gitignore`
- `M` `app/controller.py`
- `M` `app/core/data_pack.py`
- `M` `app/core/db_reconcile.py`
- `M` `app/core/db_recovery.py`
- `A` `app/core/diagnostic_store.py`
- `A` `app/core/fs_safety.py`
- `M` `app/core/importer.py`
- `M` `app/core/mark_undo.py`
- `A` `app/core/quarantine_ops.py`
- `M` `app/core/rating_sync.py`
- `M` `app/core/scan.py`
- `M` `app/core/sidecar.py`
- `A` `app/core/sidecar_state.py`
- `M` `app/core/site_sync.py`
- `M` `app/core/static_site.py`
- `M` `app/core/xmp_write.py`
- `M` `app/db.py`
- `M` `app/main.py`
- `M` `app/media.py`
- `M` `app/ui/compare_dialog.py`
- `M` `app/ui/cull_dialog.py`
- `M` `app/ui/dup_dialog.py`
- `M` `app/ui/import_page.py`
- `M` `app/ui/main_window.py`
- `M` `app/ui/map_page.py`
- `M` `app/ui/settings_page.py`
- `M` `app/ui/species_page.py`
- `M` `app/ui/timeline/select_bar.py`
- `M` `app/ui/window_registry.py`
- `M` `app/ui/yearbook_pdf.py`
- `M` `assets/templates/site/_shell.html`
- `M` `assets/templates/site/app.js`
- `A` `docs/POST_AUDIT_PRODUCT_DECISIONS.md`
- `M` `docs/impl_41/B6/report.md`
- `M` `docs/impl_41/FINAL_ACCEPTANCE_AND_WINDOW_REVIEW.md`
- `M` `docs/impl_41/FINAL_DELIVERY_REPORT.md`
- `A` `packaging/credential_gate.py`
- `M` `packaging/make_release.py`
- `M` `tools/assert_pkg_100.py`
- `M` `tools/verify_b3_db_007.py`
- `M` `tools/verify_b5_ui_core.py`
- `M` `tools/verify_b6_priv_001.py`
- `M` `tools/verify_culling.py`
- `M` `tools/verify_final_acceptance_fixes.py`
- `M` `tools/verify_marks_value.py`
- `A` `tools/verify_post_audit_data_pack.py`
- `A` `tools/verify_post_audit_io_packaging.py`
- `A` `tools/verify_post_audit_p0.py`
- `A` `tools/verify_post_audit_p2.py`
- `A` `tools/verify_post_audit_quarantine.py`
- `A` `tools/verify_post_audit_sidecar.py`
- `A` `tools/verify_post_audit_windows.py`
- `A` `tools/verify_post_audit_xmp.py`
- `M` `tools/verify_site_offline.py`
- `M` `tools/verify_static_site.py`

### 本报告提交另新增/更新

- `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md`（本报告）
- `M` `docs/POST_AUDIT_PRODUCT_DECISIONS.md`（补充多实例共享资源审计表并统一 XMP 表述）
- `M` `docs/impl_41/FINAL_ACCEPTANCE_AND_WINDOW_REVIEW.md`（post-audit 状态更正：RC 已重建/E2E、CI 记录与门槛）
- `M` `docs/impl_41/FINAL_DELIVERY_REPORT.md`（post-audit 状态更正：公开 RC 已重建与 P0/P1 补测门槛）
- `M` `docs/impl_41/B6/report.md`（post-audit 状态更正：公开包构建/断言/CI 已完成，人工 GUI 仍待验）
- `docs/post_audit_evidence/`（post-audit 回归原始输出、`post_fix/` NA-01 受影响重跑、RC E2E JSON/日志/真实主窗口截图、构建/门禁/静态检查/zip 校验、CI 元数据）
- `tools/verify_post_audit_rc_e2e.py`（当前源码 Windows 公共便携包干净部署 E2E，可选 `--screenshot-dir` 捕获冻结 exe 真实主窗口截图）
- `assets/data/data_manifest.json`（最终构建自动刷新为 `2026-12-17`，SHA-256 `72b7e4e9...`，与 RC 包内清单一致）

## 3. 原问题编号与新增问题编号对应关系

本任务的新增问题编号为 P0-01、P1-01..P1-22、P2-01..P2-06；它们**独立于原 59 项 BT-* 台账**，不合并进原 59 项，也不宣称原 59 项因本报告自动全部解决。

| 新增编号 | 对应模块/原台账背景 | 对应提交 | 结论状态 |
|---|---|---|---|
| P0-01 | 静态站 `static_site.py` / `timeline/actions.py`（原 BT-PRIV-001 相关） | `6005491` | **已修复但验证不完整**（图库根/照片目录/父目录/普通非空目录/盘符根/大小写/规范化/TOCTOU/回滚/中断恢复及真实 junction/reparse 全部 PASS；真实 OS 文件 symlink 因本机 WinError 1314 无创建权限，分支用逻辑注入覆盖，待具备权限环境补测。按任务书“P0 全部通过”门槛，本报告不将 P0 标为完整通过，见第 9/11 节） |
| P1-01 | `db_reconcile.py`/`db_recovery.py`/`sidecar_state.py`（BT-DB-007 T8/T12 背景） | `b357230` | **已修复并验证** |
| P1-02 | `db.py` dirty 持久化（BT-DB-007 背景） | `b357230` | **已修复并验证** |
| P1-03 | `db.py` flush / controller / Aesthetic+Burst workers（BT-DB-007 并发） | `b357230` | **已修复并验证** |
| P1-04 | `sidecar.py` read/export（BT-DB-007 Sidecar 背景） | `b357230` | **已修复并验证** |
| P1-05 | `db_reconcile.py` attention / `db.py` schema attention（BT-SP-* 背景） | `b357230` | **已修复并验证** |
| P1-06 | `sidecar.py` apply_entry/apply_for_imports（Sidecar 回填） | `b357230` | **已修复并验证** |
| P1-07 | `Library.flush_sidecars` / `controller.py` / `main_window.py`（退出流程） | `b357230` | **已修复并验证** |
| P1-08 | `db.py` quarantine / `quarantine_ops.py` / `quarantine_dialog.py`（原 FS-001 背景） | `b357230` | **已修复并验证**（同卷/跨 C:/D: 真实跨卷、DB/文件失败、进程中断、多进程并发/Raw 附属文件/重复恢复） |
| P1-09 | `data_pack.py` apply_pending / `main.py` 启动（原 PACK-* 背景） | `5bd1fdd` | **已修复并验证** |
| P1-10 | `xmp_write.py` `_atomic_write_result`/`write_rating`（原 XMP-001 背景） | `5bd1fdd` | **已修复并验证** |
| P1-11 | `xmp_write.py`/`rating_sync.py`/`db.py` 文件身份刷新（Sidecar/XMP 交叉） | `5bd1fdd` | **已修复并验证** |
| P1-12 | `xmp_write.py` `_backup_xmp_packet`（原 XMP-001 备份） | `5bd1fdd` | **已修复并验证** |
| P1-13 | `importer.py` / `scan_sources` / `import_files`（原 IMP-* 背景） | `5bd1fdd` | **已修复但验证不完整**（junction/普通文件真实测试 + 逻辑注入；真实文件 symlink 因本机无创建权限未创建） |
| P1-14 | `scan.py` / `controller.py` / `import_page.py`（原 FS-005 背景） | `5bd1fdd` | **已修复并验证** |
| P1-15 | `packaging/make_release.py` / `credential_gate.py` / `assert_pkg_100.py`（原 PKG/SEC 背景） | `5bd1fdd` + `e3859d6` | **已修复并验证** |
| P1-16 | `controller.py` `stop_for_rebuild` / `settings_page.py` `_rebuild_window`（窗口专项） | `f2a40d4` | **已修复并验证** |
| P1-17 | `window_registry.py`（窗口专项） | `f2a40d4` | **已修复并验证** |
| P1-18 | `compare_dialog.py` / `cull_dialog.py` / `map_page.py`（窗口专项） | `f2a40d4` | **已修复并验证** |
| P1-19 | `tools/verify_final_acceptance_fixes.py` / `aesthetic_worker.py` / `sharpness_worker.py` | `f2a40d4` | **已修复并验证** |
| P1-20 | `yearbook_pdf.py` / `yearbook_page.py`（原 YEARBOOK/导出） | `f2a40d4` | **已修复并验证**（取消/异常/窗口销毁真实线程测试通过） |
| P1-21 | 原 `FINAL_ACCEPTANCE_AND_WINDOW_REVIEW.md` W11 范围 | `e3859d6` 及最终文档提交 | **已修复并验证**（W11 拆为 W11a/W11b，W11b 由 P1-16 真实测试覆盖） |
| P1-22 | 多实例并发安全（跨进程锁/启动 gate 审计） | 无代码变更（需用户决策） | **等待用户决策 / 风险待验证**（审计见产品决策报告第 3 节；未擅自加全生命周期单实例锁） |
| P2-01 | `media.py` / `importer.py` / `scan.py` / `sidecar.py` / `db.py` 强指纹 | `f2a40d4` | **已修复并验证**（新增 `photos.strong_hash` 增量列；快速指纹保留） |
| P2-02 | `mark_undo.py` / `db.py` `restore_mark_snapshot` | `f2a40d4` | **已修复并验证**（全有或全无；见产品决策报告第 5 节） |
| P2-03 | `db.py site_data` 年度统计口径 | 无代码变更（需用户决策） | **等待用户决策**（产品决策报告第 1 节） |
| P2-04 | `yearbook.py` `year_geo`/鸟点隐私 | 无代码变更（需用户决策） | **等待用户决策**（产品决策报告第 2 节） |
| P2-05 | 静态站模板/`app.js`/`static_site.py` 前端安全审计 | `f2a40d4` | **已修复并验证**（已修复确认的转义/URL/JSON 嵌入/本地存储问题；未确认项不写成漏洞） |
| P2-06 | `diagnostic_store.py` 统一诊断写保护 | `b357230` / `f2a40d4` | **已修复并验证** |

## 4. 逐项修复说明与修复前后行为差异

### P0-01 静态站输出目录安全
- **修复前**：`build_site()` 对任意非空目标执行改名→替换→删除旧目录，误选图库根/照片目录/父目录会破坏用户数据。
- **修复后**：
  - 新增 `app/core/fs_safety.py`（`canonical_path` 解析短名/symlink/junction/reparse、`path_relation`、`dir_identity`、`is_reparse_point`、`is_root_path`）。
  - `_validate_site_destination()`：拒绝图库根/任何照片目录/其祖先或后代、盘符根/文件系统根、symlink/junction 目标、非空且无 `.birdtrace-site.json` 标记目录；查询照片路径失败 fail-closed。
  - 站点构建写入 `.birdtrace-site.json` 所有权标记；`_swap_site_dir()` 改名前后核对父目录/目标/工作目录身份与标记，检查后被替换则中止并恢复；回滚失败保留旧目录不删除；非空无标记目录绝不会被替换/删除。
  - `_recover_interrupted_swap()` 只恢复/清理带标记的托管站点目录。
  - `site_sync.py` 固定外壳纳入 `.birdtrace-site.json`，保证同步清单一致。
- **验证**：`tools/verify_post_audit_p0.py`；覆盖图库根/照片目录/上级/下级/大小写/`..`/junction/逻辑 symlink/普通非空目录/盘符根/合法更新/临时与旧目录冲突/替换异常/回滚异常/TOCTOU 检查后替换/中断恢复；所有危险目标未被移动/覆盖/删除。

### P1-01..07 Sidecar/诊断/退出
- **P1-01 三态**：新增 `app/core/sidecar_state.py`（`parse_dirty_value` / `read_sidecar_dirty_state` / `parse_gens_value`）与 `db_recovery._ops_journal_state`；dirty JSON/DB 不可读/ops_journal 枚举失败返回 `unknown`，启动 gate 以 `recovery_state_unknown` 阻断并告知用户，不自动当成空列表/False，原值保留，损坏值另存 `recovery_reports/diag_corrupt_*.json`。
- **P1-02 损坏 dirty 保护**：`_sidecar_dirty_load` 在 unknown 时抛 `SidecarDirtyStateError`，`_mark_dirty_tx` 不会以空列表覆盖损坏值；原始 settings 值保持不变；有效空列表 `[]` 正常可写。
- **P1-03 并发 flush**：新增独立 `sidecar_dirty_gen_json` 目录 generation，`_mark_dirty_tx` 在同一 DB 事务递增；`flush_sidecars_detailed()` 导出后 `BEGIN IMMEDIATE` 复核 generation 未变才清除 dirty；并发写入期间新修改保留 dirty 并在下一轮导出；失败保留 dirty。主窗口/退出使用 `last_flush_report`。
- **P1-04 Sidecar 损坏**：`read_sidecar_detailed()` 区分 missing/empty/ok/corrupt/unreadable；`export_folder()` 遇损坏/不可读保留原文件、另存诊断副本并返回失败保留 dirty，不覆盖。
- **P1-05 attention**：新增 `app/core/diagnostic_store.py`（原文件损坏不覆盖、另存 `diag_corrupt_*`、原子追加写入、错误显式抛出）；`_append_attention` 与 `_record_schema_attention` 使用该存储，写失败在 result 中报告并标记未收敛，不伪装成功。
- **P1-06 回填校验与事务**：`sidecar.validate_entry()` 写库前完整校验字段/类型；`apply_entry()` 使用独立 SAVEPOINT 整条回滚；`apply_for_imports()` 逐条捕获失败记录 `photo_id/file_hash/folder/error`，不影响其他照片，不修改原 Sidecar；导入结束记录失败信息。
- **P1-07 退出未同步提示**：Controller `_finish_shutdown` 使用 detailed 报告记录 `dirty_left/flush_errors`；`MainWindow._on_shutdown_finished` 检查 dirty，弹出明确提示（包含目录数与失败原因），提供“重试写回 / 稍后处理并退出”；重试通过 `retry_sidecar_flush` 重新连接并更新报告；失败仍保留 dirty 且不冒充成功。

### P1-08 隔离区可恢复流程
- 新增 `app/core/quarantine_ops.py` 与 `quarantine_ops/<op>.json` 原子操作日志；状态机 planned→files_ready→db_committed→done，支持 `rolled_back`/`failed` 恢复。
- 同卷：改名后校验；跨卷（真实 C:/D:）：唯一临时名复制→fsync→SHA-256/大小校验→落定→DB 事务提交→才删源；RAW 附属文件同一操作；quarantine 表增量列 `raw_quar_path/raw_orig_path/raw_hash`；`prev_pick` 还原语义保留。
- 跨进程锁 `quarantine_ops/.lock`；DB/文件失败回滚已处理文件；进程中断由 `Library.__init__` / `recover_quarantine_ops()` 识别阶段并回滚/完成；原路径占用绝不覆盖；重复恢复明确失败。
- **验证**：`tools/verify_post_audit_quarantine.py`（真实跨卷、DB/文件失败、子进程 os._exit 中断三阶段、锁持有/双进程并发、RAW/pick/冲突/重复恢复；全部 PASS）。

### P1-09 数据包更新回滚
- `apply_pending()` 新增 `apply_state.json`（备份路径/旧新 sha/文件列表/状态 replacing→committed/rollback_failed），每次替换写状态；读取/写入/替换任意普通 OSError 统一进入回滚（不再只捕获 DataPackError）；回滚覆盖全部已替换文件；临时文件失败保留诊断 `apply_diagnostics_*.json`；回滚失败或状态不一致返回 `blocked=True`，`main.py` 显示阻断对话框并 `sys.exit(2)`，不刷新鸟种表。
- `_recover_interrupted_apply()` 在下次启动回滚 replacing/完成 committed；`verify_post_audit_data_pack.py` 覆盖第一份成功+第二份读取失败、临时写入失败、临时清理失败、进程中断（替换中/committed 后）、回滚失败、正常成功，全部 PASS。

### P1-10/11/12 XMP 安全
- **P1-10**：`_atomic_write_result()` 新增 `expected_sha256`；每次真正 `os.replace`（含退避重试）前重读原文件核验 SHA-256；外部修改立即中止并写冲突证据 JSON（`conflict_*.json` 于备份目录），不覆盖新版本；`write_rating_detailed()` 结构化返回，`write_rating()` 保留布尔兼容。
- **P1-11**：`Library.refresh_photo_file_identity()` 在 XMP/rating 写回后刷新 `file_hash/size/mtime/strong_hash` 并标 dirty；DB 刷新失败明确写入 `xmp_conflicts`/诊断并排队 `xmp_identity_pending.json`，下次启动 `process_pending_file_identities()` 恢复；Sidecar 导出清除同文件旧 hash 项；跨机器回填按新指纹成功。`_xmp_touch`/`maybe_write_for_photo_detail`/`rating_sync`/`mark_undo` 都已接入。
- **P1-12**：备份分组改用稳定路径身份 `_stable_photo_key()`（路径规范化 SHA-256，不随内容变化）；清理前验证名称/普通文件/非 symlink/XMP 内容特征；保留 20 份上限；测试连续 25 次写回后保留 20 份、其他照片备份/无关文件/伪备份不误删。

### P1-13/14/15 导入扫描与打包
- **P1-13**：`scan_sources` 不再调用 `.resolve()`；目录遍历不跟 junction/symlink（`followlinks=False`+reparse 过滤）；`import_files` move/ref 明确拒绝文件符号链接（`failures[].stage="symlink"`+双语说明），copy 复制目标内容并记录 `symlink_dereferenced`，链接本身不变。
- **P1-14**：`scan_increment` 使用 `os.walk(onerror=...)`，遍历错误/stat/hash 失败进入 `errors/failed_files/partial/hash_failed`，单文件失败不中断其余文件，`ok=False/partial=True` 且不显示为正常零新增；`import_page` 与 controller 自动扫描显示不完整错误。
- **P1-15**：`packaging/make_release.py` 新增 `resolve_build_layout`（个人 `packaging/dist/birdtrace`，公开 `packaging/dist-public/birdtrace` 隔离；未知参数失败）、`build_env`（公开强制 `BT_PUBLIC_BUILD=1`，个人移除）；公开构建结束自动执行 `enforce_public_credential_gate()`（文件/模块/本机凭据值扫描 + `assert_pkg_100.py --public`），失败抛 `CredentialGateError`/`SystemExit(2)` 中止；`credential_gate.py` 可独立测试；`assert_pkg_100.py` 按 `--public` 检查隔离目录。

### P1-16..20 窗口与线程
- **P1-16**：`AppController.stop_for_rebuild()` 复用完整 `_collect_shutdown_items()`（含 settings 页 `_dp_worker/_integrity_worker`、sharpness `_LIVE`、tempid 解码/子进程、scan/import/preview/recognize/aesthetic/burst），停止后轮询全部任务真正结束；超时/取消返回 false；`SettingsPage._rebuild_window()` 通过该状态机并在超时对话框选择重试/取消，仅全部结束后 `close_all`+构建新窗+隐藏/销毁旧窗；失败/取消保留旧窗并显示状态。
- **P1-17**：`WindowRegistry` Close 事件过滤器与 `close_all` 关闭后立即 `_forget_id`，清空 `win/owner/on_close` 强引用与 key；`delete_on_close=False` 的隐藏窗口也不残留。
- **P1-18**：Compare/Cull/SpotDetail 增加 `set_on_closed`/`set_on_finished`、`_emit_*` 回调分发与 `reopen()`；重复打开刷新 ids/frames/a_idx/ranked/mode（Compare）、ids/handlers/stack/ops/scope（Cull）、spot_id/筛选/显示（SpotDetail），更新回调并释放旧回调。
- **P1-19**：`tools/verify_final_acceptance_fixes.py` 改为 AestheticWorker/SharpnessWorker/BurstWorker 全部真实 `start()/wait()` QThread，记录工作线程中创建连接、清理后连接不可用/`_local.conn is None`，并测试异常路径 finally 关闭；全部 PASS。
- **P1-20**：`yearbook_pdf.py` 新增 `_ACTIVE_PDF_WORKERS` 强引用集合、窗口 destroyed→cancel、执行循环 try/finally 取消并 wait（超时保留强引用）、安全信号包装；`verify_post_audit_windows.py` 覆盖取消/异常/正常/导出中销毁窗口，确认不残留 `.part`/无崩溃/线程结束。
- **P1-21**：已修正 `docs/impl_41/FINAL_ACCEPTANCE_AND_WINDOW_REVIEW.md` W11 拆分与 13→14 项统计，并在 `docs/impl_41/FINAL_DELIVERY_REPORT.md` / `B6/report.md` 添加 Post-audit 更正声明；XMP 统一称“第三方 XMP 元数据兼容性测试”，删除 Lightroom 集成/插件/往返暗示（产品边界明确写出）。
- **P1-22**：完成多实例访问路径审计（见产品决策报告第 3 节）：现有 `LibraryLock` 仅覆盖 startup gate、importer 单文件、exporter 临界区及恢复步骤；quarantine 另有专用锁；不存在覆盖 Library 生命周期的单实例锁，两实例可并发执行 sidecar flush/备份/升级/导出/扫描等。方案 A（全生命周期单实例锁）会改变产品行为，按任务书需用户决策，本轮未擅自修改。

### P2-01/02/05/06
- **P2-01**：`media.file_hash` 文档明确“快速指纹，不是完整文件哈希”；新增 `strong_file_hash`（完整 SHA-256）、`collision_fingerprint`、`files_same_content` 与 `photos.strong_hash` 增量列；导入时记录强哈希，重复判断/扫描移动/重链/Sidecar 回填做二次强校验；快速指纹碰撞且内容不同时使用强哈希派生唯一键避免误判重复；测试包含首尾相同中间不同碰撞对、导入两文件、扫描 new 不误判 moved、relink 拒绝、Sidecar 强校验拒绝。
- **P2-02**：`Library.restore_mark_snapshot()` 单事务恢复整步；`MarkUndo.undo()` 任一步失败整批回滚、步骤保留栈顶、返回逐条 `failed` 明细；UI 三处（select_bar/cull_dialog/dup_dialog/species_page）按 `ok` 字段提示失败，不再笼统提示已撤销。测试注入触发器中途失败验证整批无部分撤销并可重试。
- **P2-03/P2-04**：仅做代码审计与方案报告，未擅自改产品行为（见产品决策报告第 1/2 节）。
- **P2-05**：审计 `app.js` 所有 `innerHTML/insertAdjacentHTML`、模板/属性/URL/脚本上下文与服务端渲染；修复确认问题：`img()` 对 hash/size 使用 `encodeURIComponent`；`speciesUrl` 额外编码 `'`；集合 id 编码；年度数字/柱状 text/title 转义并 `Number()`；`_shell.html` 仅接受 dark/light；服务端 `_map_svg` 数量/地区转义、`_hero_img/phImg` hash URL 编码、`site_url` 仅允许 http(s)、`gallery.js` JSON 对 `< > &`/U+2028/29 转义防 `</script>`；sitemap 去掉二次编码并 XML 转义。测试用恶意 cn/en/sci/creator/site_title/bio/collection/tag/site_url 验证无原始标签/脚本注入、JS 可解析、地图转义、node --check。
  - 审计覆盖：全部 `innerHTML/insertAdjacentHTML` 使用点、`esc()` 调用、HTML 属性/URL 构造（`href/src/data-h`）、SVG 地图模板、`gallery.js` 脚本嵌入、`applyI18nText` 文本/属性赋值、`_head` meta/canonical、`site_url` 协议、PWA `manifest.webmanifest` JSON 值与 `sw.js` 缓存名/外壳；未发现仍被当作代码执行的未信任输入（无 `eval`/`new Function`/`document.write`，无外部不可信脚本引用）。修复只针对已确认的转义/编码缺口；未确认风险未写成漏洞。
- **P2-06**：所有 `_needs_attention*` 人工记录统一走 `diagnostic_store`：损坏原件保留、独立诊断副本、原子追加、写入失败显式报告；`load_needs_attention` 已能显示不可读条目。

## 5. 关键设计决策

1. **静态站目录所有权标记**：非空输出目录必须有 `.birdtrace-site.json`；旧版无标记站点目录视为不安全拒绝替换（安全优先，不自动删除用户目录）。
2. **Sidecar dirty 三态 + generation**：`unknown` 永远不等于空；目录 generation 与 dirty 同事务更新，flush 在写锁内复核 generation 后清除。
3. **诊断数据独立保存**：所有损坏原件保留原位 + `recovery_reports/diag_corrupt_*.json` 独立证据；不把损坏当空。
4. **隔离区/数据包操作日志**：显式状态机+原子写；同卷改名/跨卷复制校验、DB 提交后才删源；回滚/中断恢复有明确路径；无法证明一致性时阻断启动。
5. **XMP 写回**：增加原文件 SHA-256 校验与冲突证据；备份用稳定照片 key 分组；写回后刷新 DB 身份（强哈希）。
6. **强指纹分层**：保留快速指纹（大小+首尾 256KB SHA1）作为快速键；完整 SHA-256 仅用于关键校验场景，并新增 `photos.strong_hash` 增量列；不将快速指纹称为完整哈希。
7. **批量撤销**：选择全有或全无事务语义（用户仍可在产品决策报告确认或要求改为部分成功）。
8. **窗口/线程**：A 类窗口统一 WindowRegistry 强引用+单例复用+关闭释放；重建/退出共享 `stop_for_rebuild()/_collect_shutdown_items()` 全量任务关闭状态机；所有后台 QThread 真实线程生命周期测试。
9. **符号链接**：move/ref 拒绝、copy 明确复制目标内容并记录策略；链接目标不被静默替换。
10. **多实例/静态站统计/年鉴隐私**：代码现状审计完成，按产品行为变更要求等待用户决策（未擅自实施）。

## 6. 测试命令、退出码与原始证据

### 6.1 测试环境、口径与每个测试的 9 项记录

- **测试环境**：Windows 11 10.0.26200 x64；工作树 `D:/tmp2/_impl_41`（分支 `post-audit-remediation`）；Qt 真实窗口平台（全量回归 runner 清除 `QT_QPA_PLATFORM`，专项/窗口测试内部按真实窗口运行；离屏只在既有 perf 脚本自身设置）；无 NVIDIA GPU（真实推理走 `--no-gpu` CPU）。
- **Python/工具**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6，PySide6/Pillow/PyInstaller 6.22.3）；`verify_db_recovery_marker_durability.py`/`verify_db_recovery_marker_fail.py` 按上一轮约定用系统 `C:/Python314/python.exe`；Node.js v24.18.0（P2-05 `node --check`）；真实 C:/D: 两卷本地 NTFS。
- **数据安全口径**：所有破坏性/故障注入/并发/恢复测试只在独立临时目录或图库副本执行，不触碰真实用户图库；测试结束清理临时数据；raw 日志首部记录 `COMMAND`/`CWD`，尾部记录 `EXIT_CODE`/`ELAPSED`。
- **9 项记录字段**（下表每行均给出）：① 对应问题与目的 ② 测试脚本/命令（含工作目录） ③ 环境/夹具/前置条件 ④ 预期结果 ⑤ 实际结果/退出码/用时 ⑥ 原始日志路径 ⑦ 跳过/未验证/限制 ⑧ 对应整改提交 ⑨ 执行轮次/可复现说明。
- **CI 与本地分开**：GitHub Actions CI 只运行无 Qt/无模型精选脚本（当前 workflow 引用 39 个工具脚本：3 个静态检查 + 1 个安全检查 + 35 个 verify 脚本），不含真实窗口/真实模型/打包 E2E；CI 全绿不等同于全量回归、真实环境验收或最终验收通过。

### 6.2 Post-audit 专项测试（全部实际执行，9 项记录）

| ① 对应问题与目的 | ② 测试脚本/命令（工作目录 `D:/tmp2/_impl_41`） | ③ 环境/夹具/前置条件 | ④ 预期结果 | ⑤ 实际结果/退出码/用时 | ⑥ 原始日志 | ⑦ 跳过/未验证/限制 | ⑧ 提交 | ⑨ 轮次/复现 |
|---|---|---|---|---|---|---|---|---|
| P0-01 静态站输出目录路径安全/所有权/TOCTOU | `...venv/Scripts/python.exe -X utf8 tools/verify_post_audit_p0.py <tmpdir>` | 真实 NTFS 临时目录 + 真实 junction/reparse；fake lib；无管理员 symlink 权限（WinError 1314） | 拒绝图库根/照片目录/父目录/非空无标记目录/盘符根/symlink/junction；替换前后身份与标记校验；回滚/中断只处理托管站点；危险目录不被移动/覆盖/删除 | **58 PASS / 0 FAIL / 1 SKIP**；`P0_SITE_SAFETY RESULT: PASS`；exit 0；1.76s | `docs/post_audit_evidence/full_regression/verify_post_audit_p0.txt` | 真实 OS 文件 symlink 创建被 WinError 1314 拒绝；symlink 分支用逻辑注入 `is_reparse_point` 继续验证（见第 9 节），其余场景真实执行 | `6005491` | 全量回归本地批 [105/159] |
| P1-01..07 Sidecar 三态/损坏保护/并发 flush/attention/回填/退出提示 | `.../python.exe -X utf8 tools/verify_post_audit_sidecar.py <tmpdir>` | 独立临时库；真实线程并发；损坏 JSON/Sidecar；Stub QMessageBox/退出路径 | 三态 unknown 阻断不覆盖；并发写不丢 dirty；损坏 Sidecar 不覆盖；attention 原子追加；回填校验+SAVEPOINT；退出提示/重试保留 dirty | **63 PASS / 0 FAIL**；`P1_SIDECAR RESULT: PASS`；exit 0；3.62s | `docs/post_audit_evidence/full_regression/verify_post_audit_sidecar.txt` | 无跳过；UI 为 stub 回调测试，真实模态窗口人工流程仍属人工验收 | `b357230` | 全量回归本地批 [108/159] |
| P1-08 隔离区可恢复日志/跨卷/RAW/锁/崩溃恢复 | `.../python.exe -X utf8 tools/verify_post_audit_quarantine.py <tmpdir>` | 独立临时目录；本机真实 C:/D: 两卷；RAW 附属文件；子进程 `os._exit` 中断三阶段；双进程并发/锁 | 同卷 rename 校验；跨卷 copy-verify-fsync-replace→DB commit 才删源；失败回滚；中断恢复；锁互斥；重复恢复失败 | **61 PASS / 0 FAIL**；`P1_QUARANTINE RESULT: PASS`；exit 0；4.77s（含真实跨卷） | `docs/post_audit_evidence/full_regression/verify_post_audit_quarantine.txt` | 本地全测；CI runner 无第二卷时脚本内明确 SKIP 跨卷真实断言（不冒充）；依赖真实非 NTFS 未测 | `b357230` | 全量回归本地批 [107/159] |
| P1-09 数据包更新异常回滚/中断恢复/阻断 | `.../python.exe -X utf8 tools/verify_post_audit_data_pack.py <tmpdir>` | 独立临时数据包目录；故障注入读取/写入/替换/清理失败；子进程中断 replacing/committed；回滚失败 | 任意失败进入回滚且原始文件不变；临时文件失败保留诊断；重启恢复；rollback_failed blocked 且 main 在 fill_species 前退出 2；成功路径正常 | **36 PASS / 0 FAIL**；`P1_DATA_PACK RESULT: PASS`；exit 0；1.24s | `docs/post_audit_evidence/full_regression/verify_post_audit_data_pack.txt` | 无跳过；磁盘满/断电物理场景未模拟（用异常注入，fault injection 记录见 9.3） | `5bd1fdd` | 全量回归本地批 [103/159] |
| P1-10/11/12 XMP 外部修改冲突/DB 指纹刷新/备份稳定分组 | `.../python.exe -X utf8 tools/verify_post_audit_xmp.py <tmpdir>` | 合成 JPEG（Pillow 生成，无未入库夹具依赖）；注入外部修改；DB 刷新失败队列；连续 25 次写回；同目录其他照片/伪备份/无关文件 | 重试前重读 SHA-256 检测外部修改并保留冲突证据；写回后刷新 DB 指纹/Sidecar 一致性/重启恢复；稳定 key 分组保留 20 份且不误删 | **27 PASS / 0 FAIL**；`P1_XMP RESULT: PASS`；exit 0；2.47s | `docs/post_audit_evidence/full_regression/verify_post_audit_xmp.txt` | 合成 JPEG/第三方 XMP 风格矩阵，不是真实相机大样；真实照片样本第三方 XMP 兼容性仍待验证（第 9.3 节） | `5bd1fdd` | 全量回归本地批 [110/159] |
| P1-13/14/15 符号链接/扫描错误/公开打包自动门禁 | `.../python.exe -X utf8 tools/verify_post_audit_io_packaging.py <tmpdir>` | 独立临时目录；真实 junction；逻辑注入 symlink 分支；真实扫描失败注入；打包布局/参数/环境/gate 子进程与 assert_pkg_100 路径检查 | junction 不跟随；move/ref 拒绝 symlink、copy 记录 dereferenced；扫描错误非零新增报告；公开/个人布局隔离、自动 gate 中止与禁止文件/值扫描 | **32 PASS / 0 FAIL / 1 SKIP**；`P1_IO_PACKAGING RESULT: PASS`；exit 0；1.56s | `docs/post_audit_evidence/full_regression/verify_post_audit_io_packaging.txt` | 真实文件 symlink 创建受 WinError 1314 限制，用逻辑注入验证策略分支；真实打包门禁由 8.1 实际构建日志独立验证 | `5bd1fdd` | 全量回归本地批 [104/159] |
| P1-16..20 窗口重建状态机/注册表强引用/窗口复用/QThread/年鉴线程 | `.../python.exe -X utf8 tools/verify_post_audit_windows.py <tmpdir>` | 真实 Qt 平台窗口；临时库/合成图；真实 QThread/QThreadPool；worker 超时/取消/异常；真实 QWidget 销毁 | 整窗重建等待全部后台任务结束且超时/取消保留旧窗；WindowRegistry 释放强引用；Compare/Cull/Spot 复用刷新上下文与新回调；年鉴 PDF worker 取消/异常/销毁不泄漏/不崩溃 | **43 PASS / 0 FAIL**；`P1_WINDOWS RESULT: PASS`；exit 0；7.51s | `docs/post_audit_evidence/full_regression/verify_post_audit_windows.txt` | 自动化窗口交互/生命周期；真实物理键盘 Alt+Tab/多显示器人工桌面项仍待人工验收 | `f2a40d4` | 全量回归本地批 [109/159] |
| P2-01/02/05/06 强指纹/批量撤销原子/前端安全/诊断保护（含 NA-01 relink dirty 清理断言） | `.../python.exe -X utf8 tools/verify_post_audit_p2.py <tmpdir>` | 碰撞对合成图；SQLite 触发器故障注入；恶意 cn/en/sci/creator/site_title/bio/collection/tag/site_url 夹具；本地 `assets/map/china_provinces.json`；Node v24.18.0 | 快速指纹碰撞二次强校验/导入/relink/Sidecar 回填拒绝伪内容；批量撤销全有或全无并保留栈；恶意字段无原始标签/脚本、URL 编码/转义、sitemap、node --check、地图转义；诊断损坏不覆盖；[1b] 重链旧目录缺失不残留 dirty 且 flush 干净 | **44 PASS / 0 FAIL**；`P2_RESULT: PASS`；exit 0；1.69s（修前全量批 41 PASS，增补 [1b] + 修复 NA-01 后重跑 44 PASS） | `docs/post_audit_evidence/post_fix/verify_post_audit_p2.txt`（修前批 `full_regression/verify_post_audit_p2.txt`） | 前端为静态/渲染字符串+JS 语法检查，不含真实浏览器渗透测试；地图测试依赖本机只读夹具（CI 无夹具时脚本内安全降级并保留 `_e` 原语断言） | `f2a40d4` + `3ea172c`（NA-01/P2 [1b]） | 全量批 [106/159] + 修复后专项重跑 |

### 6.3 构建、静态检查与最终公开 RC 端到端验证

| 项目 | 命令（工作目录 `D:/tmp2/_impl_41`） | 环境/前置 | 预期结果 | 实际结果/退出码/用时 | 原始日志 | 限制/说明 | 对应源码 |
|---|---|---|---|---|---|---|---|
| 公开 RC 构建 + 自动凭据门禁 | `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 packaging/make_release.py --public` | Windows 11 x64；venv Python 3.14.6；PyInstaller 6.22.3；无 NVIDIA GPU；`3ea172c` 应用代码 + 自动刷新 manifest | 隔离目录 `packaging/dist-public/birdtrace` 构建成功；`BT_PUBLIC_BUILD=1`；自动凭据门禁通过并运行 `assert_pkg_100 --public` | **BUILD_RC=0**；`公开包凭据门禁通过：扫描 0 个本机凭据值，assert_pkg_100 --public 通过`；296 文件 1,218,987,509 字节 | `docs/post_audit_evidence/raw/build_public.log` | 构建机无本地凭据模块（扫描 0 个本机值）；公开包模块排除与完整断言仍由 6.3 下项验证 | `3ea172c` + 刷新 manifest |
| 公开包 100 项断言（独立复跑） | `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/assert_pkg_100.py --public` | 对 `packaging/dist-public/birdtrace` | 全部资源/许可/模型/凭据排除断言通过 | **PASS=253 FAIL=0；rc=0** | `docs/post_audit_evidence/raw/assert_pkg_100_public.txt` | 静态/结构断言，不等于全部功能验收 | `3ea172c` |
| 静态检查套件 | `compileall -q app tools`；`tools/check_undef_names.py`；`tools/check_dead_code.py`；`tools/check_i18n_static.py`；`tools/check_secrets.py`（全仓含未跟踪未忽略文件） | 当前工作树（含最终报告/证据/截图） | 全部 0 退出；无未定义名/死代码/裸中文/明文密钥 | `COMPILEALL_OK`；`UNDEF_CANDIDATES=0 FILES=121` rc=0；`DEAD_BLOCKS=0 FILES=351` rc=0；`I18N_STATIC CLEAN` rc=0；`SECRET_HITS=0 FILES=1343` rc=0 | `docs/post_audit_evidence/raw/static_checks.txt` | 静态检查不等于运行时/真实环境验收 | `3ea172c` + 最终文档/证据 |
| 公开 RC 干净部署 E2E | `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_post_audit_rc_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_evidence/raw/rc_e2e.json --screenshot-dir docs/post_audit_evidence/raw` | 将 dist 复制到全新临时目录（干净部署）；独立临时图库；冻结 exe `--no-gpu`；3 张真实测试图（本机 `data/test_images` 未入库夹具）；测试后删除全部临时目录，不碰真实图库 | 公开包无凭据；首启/建库/重开/导入 3 图/缩略图/XMP 写入读回/DB 指纹/Sidecar 导出与跨库回填/备份/恢复/冻结 exe 真实 ONNX 识别+美学/优雅退出/无残留 worker/再次启动；捕获 2 张真实主窗口截图 | **PASS，exit 0，23 项全 PASS（21 功能 + 2 截图检查），16.67s**；识别结果 `comkin1 0.999972651`、`mallar3 0.850979204`、`graher1 0.993665426`，均 top5=5；`aesthetic=3`；`wm_close_sent=2 rc=0 graceful=True`；`forced=False sidecar_rec=True` | `docs/post_audit_evidence/raw/rc_e2e_console.txt`；`rc_e2e.json`；`rc_first_launch.png`；`rc_recognition_window.png` | 真实冻结 exe 负责启动/真实识别/美学/优雅退出/worker 收尾/退出 Sidecar flush；导入/缩略图/XMP/Sidecar/备份恢复通过同提交源码 API 对同一干净库执行；冻结 GUI 人工点击流程仍待人工验收（见 9.2）；截图已实际打开查看 | `3ea172c` |
| 当前公开 RC dist 冻结包 E2E | `D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_b6_zip_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.json` | 当前公开 RC dist；真实模型模式 | 资源清单完整；冻结 exe 首启/建库/关闭/重开 quick_check 全过 | **ALL PASS；exit 0** | `docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.txt`、`.json` | 仅启动/建库/重开链路；识别/美学见上一行 E2E | `3ea172c` |
| 发布 zip 生成与干净解压 E2E | `... tools/zip_release.py --src packaging/dist-public/birdtrace --out releases/BirdTrace-1.0.0-post-audit-rc-public-portable-win64.zip --prefix BirdTrace-1.0.0-post-audit-rc-public --force`；`... tools/verify_b6_zip_e2e.py --zip releases/BirdTrace-1.0.0-post-audit-rc-public-portable-win64.zip --json-out docs/post_audit_evidence/raw/verify_b6_zip_e2e_release_zip.json` | 发布 zip 297 条目；在全新目录解压运行 | zip 自校验通过；解压后冻结 exe 首启/建库/关闭/重开全过 | zip **759,810,170 字节，SHA-256 `16a2b1242447aeaaa075fa3bee23576452c97e62b317db6a4f562d592fa16e36`**；ZIP_RC=0（56.6s）；解压 E2E **ALL PASS exit 0** | `docs/post_audit_evidence/raw/zip_release.txt`、`rc_checksums.txt`、`verify_b6_zip_e2e_release_zip.txt`、`.json` | 同 zip E2E 仅启动链路；无真实模型推理在 zip 解压 E2E 内（由 clean-deploy E2E 覆盖） | `3ea172c` |

### 6.4 全量回归结果（159 个脚本）与分类

- **执行快照**：全量批在提交 `3ea172c`（NA-01 relink dirty 修复）之前的 `e3859d6` 应用代码 + 已刷新 manifest 上启动并完成（runner `D:/tmp2/_run_post_audit_regression.py`，不在仓库内，命令逐脚本记于 raw 首行）；159 = 上一轮 151 个脚本 + 8 个 post-audit 专项（`verify_post_audit_rc_e2e.py` 需已构建包，单独执行，见 6.3）。
- **原始统计（summary.json）**：脚本总数 **159**；原始 **PASS 150 / FAIL 6 / SKIPPED 3**；`docs/post_audit_evidence/full_regression/summary.json`、`summary.md`。
- **分类（classification.json / classification.md，逐项有 raw 依据）**：
  - **PASS 150**（包含 8 个 post-audit 专项全部 PASS）；
  - **PASS_RERUN 1**：`verify_b6_zip_e2e.py` 对历史旧 `packaging/dist/birdtrace` 运行失败（只有“运行时资源清单完整”1 条 FAIL，启动/建库/关闭/重开均 PASS，rc=1）；已对当前公开 RC dist 与 release zip 重跑 **ALL PASS**（`docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.txt`、`verify_b6_zip_e2e_release_zip.txt`）；
  - **SKIPPED 3**（按设计不执行，不计通过）：`verify_b5_ui_shots.py`、`verify_b6_ui_shots.py`（截图生成器，现有截图另由视觉审查记录）、`verify_tree_nav.py`（需真实 `data/_lag_lib` 副本的手工 app.exec 诊断脚本）；
  - **既有基线/环境非零退出 5**（与上一轮基线完全同类，非本轮新增缺陷，raw 保留不冒充 exit0）：
    1. `verify_migration.py`：业务断言 `ALL PASS`，进程 teardown rc=`3221226505`（与上一轮基线 `docs/impl_41/final_acceptance/raw/full_regression_final/verify_migration.txt` 的 rc 相同；109.14s）。
    2. `verify_site_sync.py`：干净树无 gitignored 本地 CF 凭据桩，`[8e]/[8f]` 空库回落内置 Account/Token 断言失败，rc=1（1.29s；上一轮基线同）。
    3. `verify_spot_poi.py`：干净树无本地高德 Key（`credentials_map_local.py` 未入库），默认源断言失败，rc=1（5.82s；上一轮基线同）。
    4. `verify_timeline_cols.py`：既有 900px 窗宽 6px 溢出基线（轨道宽 47px > 视口 446px，不在 59 项），rc=1（9.17s；上一轮基线同）。
    5. `verify_usb_scenario.py`：需 `G:/成片` U 盘现场，本机无 G:，退出码 2（0.2s；上一轮基线同）。
  - `verify_relink.py` 在本次全量批首次运行因 NA-01 弹出“有未同步 Sidecar 标注”阻塞（人工选择稍后退出后记录 PASS 165.51s，raw 保留）；NA-01 修复后 `post_fix/verify_relink.txt` 以 16.22s 干净通过。
- **NA-01 修复后受影响回归（9/9 PASS，exit 0）**：`verify_post_audit_p2.py`（含新增 [1b]）、`verify_post_audit_sidecar.py`、`verify_b3_fs_002_004.py`、`verify_b3_fs_003.py`、`verify_b3_db_007.py`、`verify_offline.py`、`verify_relink.py`、`verify_culling.py`、`verify_grid_virtual.py`；原始输出与命令见 `docs/post_audit_evidence/post_fix/`（summary.json 及 9 个 txt）。
- **验证范围限制（不隐瞒）**：除上述 NA-01 后 9 项相关回归与最终 RC 构建/E2E 外，未在最终提交 `3ea172c` 上重新执行完整 159 脚本全量批（全量批是在仅差 NA-01 relink dirty 清理的 `e3859d6` 应用代码上完成）；NA-01 改动仅位于 `app/db.py` 的 `relink_one`/`relink_photos`/新增 helper，相关 9 项已覆盖重跑；其余 150 项未在最终提交重复执行，作为明确的验证范围限制列于第 9.2 节。

## 7. CI 实际运行记录

### 7.1 工作流与检查范围

- 工作流：`.github/workflows/ci.yml`（GitHub Actions，`windows-latest`，Python 3.13；当前三个 job：`static-checks`/`security-checks`/`functional-checks`）。
- 静态 job（10 steps）：`checkout`、`setup-python`、`compileall -q app tools`、`tools/check_undef_names.py`、`tools/check_dead_code.py`、`tools/check_i18n_static.py` 等。
- 安全 job（7 steps）：`checkout`、`setup-python`、`python tools/check_secrets.py --tracked-only` 等。
- 功能 job（当前 16 steps）：安装轻量依赖 `pillow pillow-heif pypinyin blake3` 后按步运行无 Qt/无模型验证。当前 workflow 共引用 **39 个工具脚本 = 3 个静态检查 + 1 个安全检查 + 35 个 verify 脚本**（35 = 26 个既有精选 + 6 个 post-audit 专项 + 3 个打包/文档/CI 自检）；`verify_b6_ci.py` 核对引用全部存在（ALL PASS，39 个缺 0）。
- **CI 范围限制**：CI 不运行 Qt 真实窗口、真实模型推理、冻结包构建/zip E2E、全量 159 脚本回归，也不访问真实图库；CI 全绿 ≠ 全量回归通过 ≠ 最终验收通过。CI 成功运行无 skip/retry 步骤；失败 run 保留原始记录，由后续提交修复后重新触发新 run。

### 7.2 实际运行记录（GitHub API 核对，原始元数据 `docs/post_audit_evidence/raw/ci_runs.json`）

| Run | Run ID | 分支/head | 结论 | 关键 job/结果 |
|---|---|---|---|---|
| #38 | 49932577135 | `final-accept-41` / `1e2cc26`（审查基准） | **success** | static-checks 10 steps success；security-checks 7 steps success；functional-checks 15 steps success（当时 29 个功能脚本，尚无 post-audit 步骤） |
| #39 | 49971634174 | `post-audit-remediation` / `e3859d6` | failure（如实保留） | static success、security success；functional 16 steps failure：step 12“Post-audit P0/P1/P2 专项回归”在干净 CI 检出缺本地测试夹具/依赖（由后续 `81a369e` 去掉未入库夹具依赖、补 symlink 逻辑分支） |
| #40 | 49971791642 | `post-audit-remediation` / `81a369e` | failure（如实保留） | static success、security success；functional 16 steps failure：P2-05 地图 SVG 断言在 CI 干净检出缺少未跟踪 `assets/map/china_provinces.json` → 由 `efd1a2b` 修复测试（无夹具时安全降级 + `_e` 原语断言仍在） |
| #41 | 49972432212 | `post-audit-remediation` / `efd1a2b` | failure（如实保留） | static success、security success；functional 16 steps failure：隔离区测试硬编码 `D:/tmp2` 第二卷在无 D: runner 报错 → 由 `0602216` 修复测试（无第二卷明确 SKIP 跨卷真实断言，本地 C:/D: 仍实测） |
| #42 | 49972694122 | `post-audit-remediation` / `0602216` | **success** | static-checks（job 154034554572，10 steps success）；security-checks（154034555019，7 steps success）；functional-checks（154034555047，16 steps success；包含 6 个 post-audit 专项） |
| #43 | 49980210407 | `post-audit-remediation` / `70cd166`（最终代码/证据提交） | **success** | static-checks（job 154059232208，10 steps success）；security-checks（154059232211，7 steps success）；functional-checks（154059231795，16 steps success） |
| 本报告 CI 记录提交（docs-only） | 见交付回复 | `post-audit-remediation` / 当前 HEAD | 见交付回复 | 仅更新本报告与 `ci_runs.json`；代码/证据与 #43 完全相同；其三 job 结果见交付回复 |

- 所有 run 详情（job id/step 名称/状态/时间/网页链接）已保存于 `docs/post_audit_evidence/raw/ci_runs.json`；本地专属项（真实 Qt 窗口回归、真实冻结 exe 模型/美学/E2E、完整 159 批、打包/zip、真实图库原件）不在 CI 覆盖范围，其证据见第 6/8 节与 `docs/post_audit_evidence/`，不得用 CI 绿色替代。

## 8. Windows 公共便携包构建信息与 E2E

### 8.1 构建信息

- **构建源码提交**：`3ea172c`（`post-audit-remediation`，含 NA-01 relink dirty 修复；构建时工作树 = `3ea172c` + 打包脚本自动刷新的 `assets/data/data_manifest.json`）；`assets/data/data_manifest.json` 由 `make_release.py --public` 的 `build_datapack --write-builtin` 自动刷新为 `2026-12-17`（SHA-256 `72b7e4e99b62dffedd9a9c5bcc52ad66c0a6329980c17a8fa9a211b363aabdf7`，与 RC 包内 `assets/data/data_manifest.json` 一致；随最终证据提交入库，使源码与包内清单一致）。
- **构建命令与结果**：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 packaging/make_release.py --public` → `BUILD_RC=0`；构建日志 `docs/post_audit_evidence/raw/build_public.log`。
- **构建环境**：Windows 11 10.0.26200 x64；Python 3.14.6（venv）；PyInstaller 6.22.3；无 NVIDIA GPU（推理使用 CPU/DirectML 可用路径；E2E 用 `--no-gpu` CPU）。
- **公开包目录**：`packaging/dist-public/birdtrace/`（296 个文件，1,218,987,509 字节）；exe `鸟迹BirdTrace.exe` SHA-256 `97a6a2c3c8429efe06652383878ebacc05e219e628c644f1ecb02b18eba1bf06`。
- **发布 zip**：`releases/BirdTrace-1.0.0-post-audit-rc-public-portable-win64.zip`；大小 `759,810,170` 字节（约 724.6 MiB）；SHA-256 `16a2b1242447aeaaa075fa3bee23576452c97e62b317db6a4f562d592fa16e36`；ZIP 条目 297（含顶层目录）；`zip_release.py` 的 `testzip()` 通过并输出校验值（`docs/post_audit_evidence/raw/zip_release.txt`）。
- **公开凭据门禁**：构建自动门禁通过（`公开包凭据门禁通过：扫描 0 个本机凭据值，assert_pkg_100 --public 通过`）；独立复跑 `python tools/assert_pkg_100.py --public` → **PASS=253 FAIL=0**（`docs/post_audit_evidence/raw/assert_pkg_100_public.txt`）；`verify_post_audit_rc_e2e.py` 静态扫描不含 `credentials_local`/`credentials_map_local` 模块。

### 8.2 端到端验证（当前源码公共便携包）

- **主 E2E**：`python -X utf8 tools/verify_post_audit_rc_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_evidence/raw/rc_e2e.json --screenshot-dir docs/post_audit_evidence/raw` → **PASS，exit 0，23 项检查全 PASS（21 项功能检查 + 2 项真实主窗口截图检查，elapsed 16.67s）**；控制台日志 `docs/post_audit_evidence/raw/rc_e2e_console.txt`；结构结果 `docs/post_audit_evidence/raw/rc_e2e.json`。
- 验证方法：将 `packaging/dist-public/birdtrace` 复制到全新临时目录（干净部署），使用冻结 `鸟迹BirdTrace.exe` 对独立临时图库验证；所有临时数据均在测试后删除，未触碰真实用户图库。测试用 3 张真实图片来自本机既有 `data/test_images/`（本地未入库测试夹具，打包运行时不需要）。
- **真实窗口截图证据**：`docs/post_audit_evidence/raw/rc_first_launch.png`（干净部署首次启动空首页）与 `docs/post_audit_evidence/raw/rc_recognition_window.png`（导入 3 张照片后冻结 exe 识别/美学完成时的真实主窗口：最近导入 3 张缩略图 + “识别完成 3/3 全部识别把握高，鸟种库已更新”提示）；两张 PNG 已由本报告作者实际打开查看确认，均为冻结 exe 真实顶层主窗口（按窗口面积选最大匹配，避免误截提示浮窗）。
- 对应任务书 14 项的逐项结果：
  1. **程序正常启动**：PASS（冻结 exe 从干净部署目录启动，无 traceback，主窗口出现并可被 WM_CLOSE 礼貌关闭）。
  2. **首次建库**：PASS（首启创建 `catalog.db`，`PRAGMA quick_check=ok`）。
  3. **再次启动**：PASS（同一图库再次启动 `graceful=True rc=0`，quick_check ok）。
  4. **照片导入**：PASS（将 3 张真实测试图 copy 导入同一干净库：`added=3 failed=0`）。
  5. **缩略图生成**：PASS（3 张 256 缩略图生成并 Pillow 完整解码）。
  6. **实际模型推理**：PASS（冻结 exe `--no-gpu` 真实 ONNX 推理 3 张：`comkin1 0.999972651`, `mallar3 0.850979204`, `graher1 0.993665426`；均带真实 top5 与置信度，`rec=3 un=0`，耗时约 12s）。
  7. **美学评分**：PASS（冻结 exe 运行中后台美学 worker 为 3 条识别记录全部写入 `aesthetic`；`aesthetic=3`）。
  8. **数据库备份**：PASS（启动 protect/normal 备份；另创建 `catalog-20261217-125657.db` 并 quick_check ok）。
  9. **备份恢复**：PASS（在干净库副本上模拟 `catalog.db` 损坏，通过 `startup_gate` C-B 真实恢复流程选择备份恢复：`status=ready`、quick_check ok、照片数保持 3）。
  10. **Sidecar 导入和导出**：PASS（`flush_sidecars` 写出 `status=ok keys=3`；复制文件夹到新库，`import_files` 自动回填 `rating=4`，`added=1`）。
  11. **XMP 元数据兼容性**：PASS（`rating_sync.set_rating` 写回 XMP 后 `read_xmp` 可读、Pillow 完整解码、DB `file_hash` 刷新为新指纹；合成/第三方 XMP 矩阵在专项测试覆盖）。
  12. **退出和再次启动**：PASS（识别/美学完成后 WM_CLOSE 投递成功 `wm_close_sent=2`, `rc=0`, `graceful=True`；无 `.forced_exit.marker`；Sidecar 退出 flush 包含真实识别记录；再次启动 quick_check ok 且数据保留）。
  13. **后台任务退出**：PASS（退出后无残留 `recognize-worker` 进程；退出由统一关闭状态机等待所有 worker 结束；`verify_post_audit_windows.py` 额外覆盖整窗重建/超时/取消/真实 QThread 连接关闭）。
  14. **公开包不包含个人凭据**：PASS（`verify_public_dist` 静态扫描无禁止模块/本机 Key；`assert_pkg_100 --public` 253/0，PYZ 不含 `credentials_local`/`credentials_map_local`；本机无本地凭据文件/环境变量，扫描 0 个本机值但模块排除与完整断言有效）。
- **补充冻结包 zip E2E**：`python -X utf8 tools/verify_b6_zip_e2e.py --dist packaging/dist-public/birdtrace --json-out docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.json` → **ALL PASS，exit 0**（真实模型大小达标、首启/建库/关闭/重开 quick_check 全过；`docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.txt`）。
- **发布 zip 干净解压 E2E**：`python -X utf8 tools/verify_b6_zip_e2e.py --zip releases/BirdTrace-1.0.0-post-audit-rc-public-portable-win64.zip --json-out docs/post_audit_evidence/raw/verify_b6_zip_e2e_release_zip.json` → **ALL PASS，exit 0**（真实模型大小达标、zip 干净解压首启建库/关闭/重开 quick_check 全过；`docs/post_audit_evidence/raw/verify_b6_zip_e2e_release_zip.txt`）。
- **限制说明**：本 E2E 的导入/缩略图/XMP/Sidecar/备份数据路径通过当前源码对同一干净库执行；冻结 exe 负责真实启动/识别/美学/退出/后台 worker；完整 GUI 鼠标点击流程仍属第 9 节未验证人工项。

## 9. 尚未解决的问题 / 未验证环境与场景

### 9.1 已确认但未解决/待用户决策（非代码缺陷或需产品拍板）

1. **P1-22 多实例并发安全（风险待验证 / 等待用户决策）**：审计确认当前只有启动短 `LibraryLock`、导入/导出文件临界区锁与隔离区专用锁，没有 Library 全生命周期单实例锁；两实例并发打开同图库存在 Sidecar 覆盖、数据包重复应用、备份清理、导出/站点替换、扫描/重链等竞争面。方案 A（全生命周期单实例锁）改变用户可见行为，需用户确认后实施；本轮未擅自加锁。
2. **P2-03 静态站统计口径（等待用户决策）**：图片列表已按 `SITE_OK_SQL`+置信门过滤，但年度/省份/生涯清单等统计仍走全库记录口径；是否统一为公开口径需用户确认（见 `docs/POST_AUDIT_PRODUCT_DECISIONS.md` 第 1 节）。
3. **P2-04 年鉴精确鸟点隐私（等待用户决策）**：当前年鉴/PDF 含 `year_geo()` 鸟点坐标可视化、最多产鸟点名称与 `first_site` 鸟点名称，静态站则只到省市；是否默认省级分布+主动选择精确鸟点需用户决定（产品决策报告第 2 节）。
4. **P2-02 批量撤销语义确认（已实现默认方案）**：当前采用全有或全无原子事务；如用户偏好部分成功并逐条显示，需要产品确认（产品决策报告第 5 节）。
5. **P1-13 符号链接语义确认（已实现保守方案）**：当前 move/ref 拒绝文件符号链接、copy 复制目标内容；是否支持 preserved-link 需产品确认（产品决策报告第 4 节）。
6. **P0 站点目录所有权标记兼容性**：旧版本生成的非空站点目录没有 `.birdtrace-site.json`，升级后会因无法证明归属而被拒绝替换（安全优先）；如用户需要自动迁移旧站点，应提供显式确认/迁移工具，不得自动删除。

### 9.2 已修复但验证不完整

- **最终提交上的完整 159 项全量回归未重跑**：全量批在 `e3859d6` 应用代码（含 `3ea172c` 之前的全部 post-audit 改动）上 159 项执行完成；`3ea172c` 仅新增 NA-01 relink 旧目录 dirty 清理（`app/db.py` 局部改动 + P2 [1b] 断言）；修复后 9 项直接相关回归（relink/FS-002/FS-003/offline/db_007/culling/grid_virtual/sidecar/p2）全部重跑 PASS，最终公开 RC 已用 `3ea172c` 重建并重跑 E2E/zip E2E；其余 150 项未在最终提交逐项重跑，属明确验证范围限制。
- **P1-13 真实文件符号链接**：本机 Windows 账户无创建文件 symlink 权限（WinError 1314），真实 junction/reparse 目录不跟随已测，symlink 策略分支通过逻辑注入测试；真实文件 symlink 的导入行为仍应在具备管理员/开发者模式的 Windows 环境补测。
- **P0-01 真实文件 symlink 目标**：同理，真实 junction/reparse 目标拒绝与逻辑 symlink 分支已验证；真实 OS symlink 目标拒绝待具备权限环境补测（不影响图库根/照片目录/父目录/普通目录/竞态等重点路径的真实测试结论）。
- **冻结包 GUI 交互覆盖**：`verify_post_audit_rc_e2e.py` 通过冻结 exe 完成干净部署首启/建库/重开/真实模型推理/美学/优雅退出/后台 worker 清理/Sidecar 退出 flush；照片导入、缩略图、XMP 写入读回、Sidecar 导出回填、备份/恢复使用同一干净库通过当前源码 API 执行，并未逐项通过自动化点击冻结 GUI 完成（GUI 逻辑与源码同提交、同库同一数据路径）。真实人工点击导入/设置/导出仍属人工验收范围。

### 9.3 尚未验证的真实环境/场景（不冒充通过，保留用户已有真实 5 万张功能实测）

1. 真实用户图库**原件**上的迁移/恢复：本轮仅在旧备份副本（760 照片/756 记录）上演练，未触碰用户真实图库原件；真实图库副本 UI 恢复确认未做。
2. 真实 5 万张用户图库副本上的**新增备份**耗时/空间复测：本轮 5 万张备份数据为合成库；用户既有真实 5 万张功能实测事实保留，但“新增备份”的真实库副本复测仍待做。
3. F2 操作系统崩溃 / F3 断电：F1 进程崩溃注入已测；F2/F3 无法在本环境安全模拟。
4. FAT32/exFAT/SMB/ReFS 等非 NTFS 真实卷：代码有非 NTFS 自动恢复拒绝路径测试，但本机仅 NTFS C:/D:，真实非 NTFS 环境待验证。
5. Cloudflare Pages 生产旧部署清理/CDN/浏览器缓存：未获授权不触碰真实生产资源，待用户授权后真机验证。
6. 真实照片样本的**第三方 XMP 元数据兼容性测试**：已完成合成 JPEG/第三方 XMP 风格 XML 矩阵与本地图片写回/读回；真实相机大样、真实第三方软件（含 Lightroom 风格 XMP 字段）兼容性待用真实照片样本验证（产品不做 Lightroom 插件/集成/双向同步/往返流程）。
7. 窗口人工桌面项：物理键盘 Alt+Tab 组合键、任务栏图标点击与多显示器高 DPI 组合的桌面人工抽查（自动测试已覆盖 Win32 顶层资格/SwitchToThisWindow 前台切换/最小化最大化恢复）。
8. 真实冻结包 GUI 人工操作流程：见 9.2。
9. 旧库中此前版本按旧规则命名的 XMP 备份文件：P1-12 修复只对新的稳定分组生效，旧文件名备份不会自动清理（需用户手动清理或保留）。
10. 全量回归中既有基线/环境项：`verify_timeline_cols` 900px 宽度 6px 溢出（既有基线、不在 59 项）；`verify_site_sync`/`verify_spot_poi` 干净树凭据断言（GitHub/干净检出无 gitignored 本地凭据，需本地凭据桩）；`verify_usb_scenario` 需 G:/ U 盘现场；`verify_migration` 业务断言 ALL PASS 但进程 teardown 退出码 3221226505（与上一轮基线 `docs/impl_41/final_acceptance/raw/full_regression_final/verify_migration.txt` 的 rc=3221226505 一致；环境问题，保留 raw 不冒充 exit0）；`verify_b6_zip_e2e` 对历史旧 dist 的首次失败已在新公开 RC dist 重跑 ALL PASS。所有原始结果见 `docs/post_audit_evidence/full_regression/`（分类见第 6 节）。

### 9.4 清单外问题审查与处理（未并入原 59 项 BT-* 台账）

| 编号 | 类别（A/B/C） | 发现/现象与根因（7 项记录） | 影响范围 | 处理决定 | 验证证据 | 状态 |
|---|---|---|---|---|---|---|
| NA-01 | A 已确认缺陷 | P1-07 退出提示上线后，全量回归的 `verify_relink` 阻塞在“有未同步的 Sidecar 标注”对话框：`relink_one()`/`relink_photos()` 对已不存在的旧路径目录也写入 dirty；退出 flush 报 `folder missing or unavailable`，重试也无法清除，下次启动仍残留 dirty | 重链（源目录已移动/不存在）后的退出/启动 | 修复：旧路径父目录存在才标旧路径 dirty；不存在时只标新目录 dirty；旧目录存在时保留双向标脏（维持 BT-FS-002 语义）；同事务清理已不存在且无 photos.path/raw_path 引用的旧目录 dirty；新增 P2 [1b] 专项断言 | `docs/post_audit_evidence/post_fix/verify_relink.txt`（16.22s 清洁退出）、`verify_post_audit_p2.txt`（44 PASS）、`verify_b3_fs_002_004.txt` 等 9/9 PASS（`post_fix/summary.json`） | 已修复并验证（`3ea172c` + 受影响 9 项重跑） |
| NA-02 | A 已确认缺陷（测试/CI 夹具） | CI 干净检出缺少未跟踪的 `data/test_images` 与 `assets/map/china_provinces.json`，导致 P2-05 地图 SVG 断言在 CI run #40 失败；隔离区测试硬编码 `D:/tmp2` 作为第二卷，在无 D: 的 CI run #41 失败 | CI 无夹具/单卷 runner | 测试改合成图像/无夹具安全降级（保留 `_e` 原语与逻辑分支付断）/无第二卷明确 SKIP 跨卷真实断言；不修改产品逻辑，不把 SKIP 冒充已测 | CI run #39/#40/#41 失败记录保留；测试修复后 #42 与最终 #43 三 job 全绿 + `docs/post_audit_evidence/full_regression/` raw；本地仍实测跨 C:/D: 与地图断言 | 已修复并验证 |
| NA-03 | C 产品决策/兼容性 | P0 站点所有权标记要求非空输出目录必须有 `.birdtrace-site.json`；旧版本生成的非空站点目录无标记会被拒绝替换（安全优先，不自动删除） | 旧站点升级 | 不自动删除/不自动迁移；写入 `docs/POST_AUDIT_PRODUCT_DECISIONS.md` 其他说明待用户决定兼容迁移方式 | P0 专项 raw；产品决策报告 | 等待用户决策 |
| NA-04 | A 已确认缺陷（测试稳定性） | 既有 `tools/verify_b5_ui_core.py` 断言 `str(badp)`（实际为 pid 整数）与预期路径不符，会因临时目录名是否含 `2` 随机失败 | 本地全量回归稳定性 | 修正断言读取实际路径 `str(d/"bad.jpg")`，不放宽业务断言 | `docs/post_audit_evidence/full_regression/verify_b5_ui_core.txt` PASS | 已修复并验证 |

- 未发现需要改变产品定位/架构的阻塞；未新增 PhotoSpecies/Sighting；records 表多对多结构未改；识别管线未改；SQLite 仍是唯一工作存储/查询源；Sidecar 仍仅是随文件夹镜像/同步/恢复。
- 静态站不再接受无标记的非空旧站点目录（安全行为改变，见 9.1-6 / NA-03）。
- P2-01 对导入/重链/回填增加完整 SHA-256 强校验并新增 `photos.strong_hash` 增量列；旧库列为 NULL 时保留历史兼容策略并在报告说明，不将快速指纹称为完整内容哈希。


## 10. 需要用户决定的产品事项

详见 `docs/POST_AUDIT_PRODUCT_DECISIONS.md`：
1. 静态站年度/生涯统计是否统一为“仅公开/上站照片”口径（推荐统一）。
2. 年鉴默认是否隐藏精确鸟点/鸟点名称（推荐默认省级、主动选择精确鸟点）。
3. 单图库是否采用全生命周期单实例锁（推荐单实例；等待用户确认后再实施）。
4. 符号链接导入语义（当前 move/ref 拒绝、copy 复制目标内容；是否支持 preserved-link）。
5. 批量撤销语义（当前全有或全无；是否改为部分成功并逐条显示）。

## 11. 是否具备进入最终独立验收的条件

- **可提交 ChatGPT 独立复审**：整改代码、专项测试、全量回归、当前源码公开 RC 构建与端到端证据均已归档于本报告及 `docs/post_audit_evidence/`，供独立复核逐项回查。
- **按任务书“P0 全部通过”门槛，当前尚不具备进入正式最终验收/合并发布的条件**：P0-01 的真实 OS 文件 symlink 子场景受本机 WinError 1314 限制未实测（其余危险路径场景与真实 junction/reparse 已通过，symlink 分支用逻辑注入覆盖）；P1-13 同类真实文件 symlink 未实测；P1-22/P2-03/P2-04 产品决策待用户确认，P2-02/P1-13 语义确认亦待用户确认；真实图库原件/真实 5 万张副本/F2/F3/非 NTFS/Cloudflare 生产/真实照片样本第三方 XMP 兼容性/人工 GUI 等真实环境项仍待验证（第 9 节）。独立复审可据此决定是否要求补测；在补测与用户决策完成前**不允许合并 `main`、不允许发布 RC**。
- **五类状态汇总**（逐项见第 3 节状态列及第 9 节）：
  - 已修复并验证：P1-01..P1-12、P1-14..P1-21、P2-01、P2-02（默认全有或全无语义）、P2-05、P2-06。
  - 已修复但验证不完整：P0-01（真实 OS 文件 symlink 子场景）、P1-13（真实 OS 文件 symlink 子场景）。
  - 尚未修复：无（未发现仍在代码层面的未修复缺陷；上述不完整项属于环境权限限制导致的验证缺口，不是已知实现缺口）。
  - 风险待验证：P1-22 多实例并发风险（审计表见产品决策报告第 3 节，未擅自加锁）。
  - 等待用户决策：P1-22 全生命周期单实例锁、P2-03 静态站统计口径、P2-04 年鉴精确鸟点默认、P2-02 批量撤销语义（是否改部分成功）、P1-13 符号链接语义（是否支持 preserved-link）。
- 本报告不自行宣布“全部验收通过”；最终以 ChatGPT 基于实际提交的独立复核为准。
