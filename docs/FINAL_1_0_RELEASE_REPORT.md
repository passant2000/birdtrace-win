# BirdTrace Windows 1.0 最终收尾与 RC 准备报告

- 日期：2026-12-17
- 唯一开发主线：`post-audit-crosscheck-r1r2-fix`（远端 `origin/post-audit-crosscheck-r1r2-fix`）
- 代码基线：`80579cb34fdc0a5f75206ecf631e547616fabdb7`（A 分支，历史整改与交叉核对成果的原始基线）
- 最终集成代码提交：`3b33b3887a7af6a56ef0354304e4a5579923a45c`（`release/1.0-final`，基于 A 基线）
- 回滚备份：本地分支 `backup/pre-1.0-final-80579cb` 指向 `80579cb`；所有修改仅在新提交中，可回退
- 未合并 `main`（`origin/main` 保持 `bd17f17`），未创建正式 Release，未上传/发布任何 zip 或安装包，未触碰用户真实照片库

## 1. 结论摘要（对应 7 个问题）

1. **此前必要整改是否全部完成？** A 基线已完成的历史整改（41 轮、post-audit、交叉核对 A1–A11/B1–B3/C1–C7/D1、R1/R2）保持完整，未重复返工。需要产品负责人拍板的事项（`docs/PRODUCT_DECISIONS_1_0.md` 的 10 项：D2/P2-03、D3、D4/P2-04、D5/P1-22、P1-13、P2-02、NA-03、BT-BURST-DESIGN-001、BT-CONFIG-DESIGN-001、BT-MAP-DESIGN-001）仍未擅自改变产品行为，属待确认项，不计作本次集成缺陷。第五轮中确实必要的修复已全部合入并通过专项测试。
2. **第五轮中 A 没有但确实必要的修复是否已进入最终代码？** 是：凭据扫描 `key` 列豁免窄化、全计划批量重命名与两阶段恢复、`apply_rename_to_db_detailed` 结构化结算与 UI 失败分类、日志上下文缺失 fail-closed、重命名后 DB/journal 一致性、以及对应专项测试均已进入代码；A 原有的 RAW `raw_path`、`main_photo_id`、`_lib_root`、`LibraryLock`、外部修改预检、旧整数 API、字段校验严格性和线程连接清理等能力全部保留。
3. **最终唯一开发主线和提交是什么？** 唯一开发主线为 `post-audit-crosscheck-r1r2-fix`，代码集成为 `3b33b3887a7af6a56ef0354304e4a5579923a45c`；代码提交之后的最终证据/清单提交见第 5 节（不重写历史、不反向合并 B 历史）。B 分支（`0e54239`）因与 A 无共同祖先，未做直接 merge，只逐项移植必要修复。
4. **CI 和专项测试是否全部通过？** 代码提交 `3b33b38` 的 GitHub Actions CI 三 job（static-checks / functional-checks / security-checks）全部成功：run `50071482197`（https://github.com/passant2000/birdtrace-win/actions/runs/50071482197）。专项：第五轮重命名 76/76 PASS、UI 14/14 PASS、凭据扫描 10/10 PASS；A 原 B3 导出 24/24 PASS、RAW-001 10/10 PASS、导入日志 24/24 PASS（跨卷在当前机器真实 C:→D:）、导出回归 ALL PASS、prefs_memory 修复测试后 ALL PASS、静态检查/i18n/凭据扫描全 PASS。完整功能回归结果与基线环境项见第 4 节。
5. **Windows 便携版是否可以正常打包和启动？** 可以。公开构建（含凭据门禁）成功，`assert_pkg_100 --public` 253 PASS/0 FAIL；冻结便携包首启/建库/重开、真实模型识别/美学与关闭验证、zip 干净解压启动全部通过（见第 4.4 节）。
6. **阻塞 1.0 正式发布的问题有哪些？** 没有发现本次整合引入的代码/安全/打包阻塞；正式发布仍需负责人确认：本轮未创建正式 Release/未发布；产品决策项（D2–D5 及前轮决策清单）等待负责人拍板；独立验收与真机/真实环境项（真实 GUI 人工点击、真实相机样本/真实用户图库副本、真实带本地凭据构建机扫描、F2 断电等）按既有边界未在本轮冒充通过。历史环境基线失败项（见 4.3）不属于回归阻塞，已如实记录。
7. **后续是否只需进入独立验收与负责人发布确认？** 是。代码、测试、CI、RC 便携包与证据已就绪；后续只需独立验收复核本整合补丁与证据，并由负责人明确确认是否发布（以及是否将当前 `1.0.0` RC 产物发布为正式 1.0）。在确认前不合并 `main`、不创建正式 Release、不上传 zip。

## 2. 本次整合范围与逐项来源

从 B 第五轮（`95464c1`/`9fc4ea6`/`0e54239`，在 A 的镜像基线 `430c192` 之上）筛选真正必要的修复，逐项移植到 A 当前实现：

| 项 | B 来源 | A 最终落地 | 测试证据 |
|---|---|---|---|
| 凭据扫描窄化 | `9fc4ea6` 初始修复 + `0e54239` 窄化修正：仅 `WHERE/AND [表.]key` 列比较豁免且 `m.group(1).lower()=="key"`，`secret/token/password/api_key/access_key` 仍报 | `tools/check_secrets.py` 同步窄化；`tools/verify_check_secrets_sql_exempt.py` 新增并纳入 CI | 专项 10/10 PASS；`check_secrets --tracked-only` 0 命中 |
| 批量重命名全计划协调 | `95464c1` 全计划单 journal、预检/身份落盘、阶段一全计划 src→tmp、阶段二 tmp→dst、失败保留现场 | `app/core/exporter.py::_execute_rename_journaled` 移植并适配 A：保留 `_lib_root` 回退、`_db_row`/外部修改预检、`main_photo_id`/`raw_path` 校验、条目 `photo_id` 必填字段、`LibraryLock`；两阶段目标被外部占用统一保留 `tmp_renamed`+journal 交恢复/人工，不覆盖 | 第五轮专项 76/76 PASS；A `verify_b3_journal_exporter` 24/24 PASS（E3 断言按第五轮语义更新，恢复仍 fail-closed needs_user）；A RAW-001 10/10 PASS |
| DB 与操作日志详细结算 | `95464c1` `apply_rename_to_db_detailed` + `0e54239` `journal_mode` 双向兼容/缺失上下文 fail-closed | A `apply_rename_to_db_detailed` 保留旧整数包装、RAW `raw_path` 同步（含成对 RAW rename_map/主行 raw_path）、单事务全量回滚、journal 保存/终态/删除失败显式报告；上下文 `root/op_id/idx` 缺失或 journal/entry 不存在一律 `stage=context` fail-closed，不更新 DB | `verify_round5_rename_fix` 76/76（含 DB 缺行/hash/旧路径/事务回滚/日志 save/finish/delete/上下文缺失/fail-closed/legacy 整数 API）；A E7/RAW-001 PASS |
| UI 结构化结果与失败提示 | `95464c1`/`0e54239` 导出 worker 单次全计划 rename、`summary`/`file_ops_started` 信号、文件/DB/日志失败分类、未完整成功不打开文件夹 | `app/ui/export_dialog.py` 移植 B 最终实现，并保留 A 原 `finally: self.lib.close_thread_conn()`；copy 仍 200 批；取消在文件阶段开始后忽略 rename | `verify_round5_export_ui` 14/14 PASS（真实 Qt，含真实 ExportDialog）；A `verify_prefs_memory` 适配 monkeypatch 签名后 ALL PASS |
| B1 两阶段重命名恢复 | `95464c1` `_rename_dst_prepare`/`_batch_update_paths`/`_reconcile_rename_phase1`/`_reconcile_renames`/`_rename_reconcile_nu` 与路由 | `app/core/db_reconcile.py` 完整移植，保留 A `_paired_rename_db_check`/`main_photo_id`/`raw_path` 同步、`_append_attention(root,item,out)`、`RecoveryDB` SQL 白名单（`_SQL_UPDATE_RAW` 单一常量，满足审计 4 条语句约束） | `verify_round5_rename_fix` 76/76（cycle205/目标后置源/phase1 失败与预失败/phase2 失败/子进程崩溃）；`verify_b3_journal_exporter` E3/E5/E6、`verify_b3_journal_raw_001` R1–R4、`verify_db_reconcile_*`、`verify_ops_journal_writer` PASS |
| 对应专项测试 | `verify_round5_rename_fix.py`/`verify_round5_export_ui.py`/`verify_check_secrets_sql_exempt.py` | 全部纳入 A tools；两个无 Qt 专项加入 CI functional-checks | CI run `50071482197` functional-checks 成功 |

**未机械照搬的 B 内容**：B 的 `app/core/importer.py`/`ops_journal.py`/`export_dialog` 旧差异（A 已有 `509c2f0` 等价实现且通过 A 原 B3/RAW/导入专项）、B 的 98 条旧 i18n 清理与旧报告/证据（A 已是 `I18N_STATIC CLEAN`）。A 的 `verify_b3_journal_exporter.py` E3 仅更新为第五轮统一语义（目标被占用时保留 `tmp_renamed`+journal，由 B1 恢复核验后进入 needs_user），不削弱任何文件/DB 安全检查。

## 3. 历史整改与遗留事项状态

- **已完成并保留的 A 基线整改**：见既有报告 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md`、`docs/FINAL_CROSSCHECK_REMEDIATION_REPORT.md`、`docs/R1_R2_REMEDIATION_REPORT.md` 及对应证据目录；A 基线 CI run `50002603795` 三 job 全绿。本轮未重新开展全面源码审查，只在最终树上补跑静态/安全/完整回归与本次移植专项。
- **待负责人确认的产品决策（未擅自改变行为）**：`docs/PRODUCT_DECISIONS_1_0.md` 10 项：D2/P2-03（静态站统计口径）、D3（生涯清单置信门）、D4/P2-04（年鉴精确鸟点/隐私）、D5/P1-22（全生命周期单实例锁）、P1-13（符号链接导入语义）、P2-02（批量撤销语义）、NA-03（旧静态站目录标记兼容）、BT-BURST-DESIGN-001（拆组锁定与自动统一）、BT-CONFIG-DESIGN-001（程序目录/磁盘/用户迁移体验）、BT-MAP-DESIGN-001（地图联网失败提示与本地功能独立性）；另见 `docs/CROSSCHECK_PRODUCT_DECISIONS.md` 与 `docs/POST_AUDIT_PRODUCT_DECISIONS.md` 的详细分析与推荐。历史核对记录显示部分项为“维持现状、等待拍板”，本轮不引入未经确认的产品改动。
- **无法在本机验证/需人工验收**：真实用户照片库副本/真实相机样本、真实桌面 GUI 人工点击流程、F2 操作系统崩溃/F3 断电、非 NTFS 文件系统、U 盘现场、独立验收；构建机无本地凭据模块（扫描 0 个本机凭据值，门禁仍通过），真实带本地凭据构建机的值扫描未伪造测试。均如实保留为边界，不冒充已通过。

## 4. 最终验证证据

### 4.1 静态检查与凭据扫描
- `python -m compileall -q app tools`：PASS
- `check_undef_names.py`：`UNDEF_CANDIDATES=0`
- `check_dead_code.py`：`DEAD_BLOCKS=0`
- `check_i18n_static.py`：`I18N_STATIC CLEAN`
- `check_secrets.py --tracked-only`：`SECRET_HITS=0`（1477 文件）
- 原始输出见 `docs/final_1_0_evidence/raw/static_checks.txt`（本轮最终树生成）与 `docs/final_1_0_evidence/raw/assert_pkg_100_public.txt`

### 4.2 本次移植专项与相关回归
- 第五轮 R1/R2/C1 专项：`verify_round5_rename_fix.py` 76 passed/0 failed；`verify_round5_export_ui.py` 14/14 PASS（真实 Qt 平台，非 offscreen）；`verify_check_secrets_sql_exempt.py` 10/10 PASS。
- A 原 B3/RAW/导入：`verify_b3_journal_exporter.py` 24/24 PASS；`verify_b3_journal_raw_001.py` 10/10 PASS；`verify_b3_journal_importer.py` 24/24 PASS（库根置于 D: 使其与 C: 临时源真实跨卷）。
- `verify_export.py` ALL PASS；`verify_prefs_memory.py` 适配新 worker `lib=` 参数后 ALL PASS。
- `verify_db_reconcile_audit/convergence/file_safety/journal_integrity`、`verify_db_startup_gate`、`verify_ops_journal_writer`、`verify_db_recovery_*`、`verify_r1r2_data`、`verify_crosscheck_data`、`verify_post_audit_*` 等专项全部 PASS（原始输出见 `docs/final_1_0_evidence/targeted/`）。
- 已知基线项：`verify_ops_journal_recovery.py` 在 A 原基线 `80579cb` 上同样 232/2（R14b 第二次恢复因 A7 attention 门禁返回 `attention_pending` 而非测试期望的 `recovery_not_converged`；A @ `80579cb` 基线复跑确认相同 2 项失败，非本次整合回归，保留原始日志）。
- 另一基线环境项：`verify_db_recovery_marker_durability.py`/`verify_db_recovery_marker_fail.py` 按既有验收约定使用系统 Python 执行（venv 下子进程 TerminateProcess 句柄延迟会误报）；本轮最终证据使用系统 Python 复跑结果记录。

### 4.3 完整功能回归（最终树）
- 脚本范围：`tools/verify_*.py` 共 167 个。162 个纳入首轮（4 路并行）执行，随后对所有非已知基线失败项按顺序单独复跑；另 2 个打包 E2E 脚本需参数，已单独执行；2 个截图生成器与 1 个手工诊断脚本按既有分类不属自动断言。
- **结果：162 项中 147 项首轮 PASS；7 项并行首轮受临时文件锁/界面窗口争用失败，单独复跑全部 PASS**（`verify_perf` 458.8s、`verify_distribution_map` 61.1s、`verify_dup_cull` 143.1s、`verify_post_audit_p2` 3.4s、`verify_prefs_memory` 177.1s、`verify_round5_export_ui` 26.4s、`verify_b3_journal_importer` 37.9s）；**2 项恢复标记测试按既有约定用系统 Python 复跑 PASS**（marker_durability 16/16 cells、marker_fail 44/44）；`verify_round5_rename_fix` 首轮即 PASS 并在单独复跑 76/76 PASS。合计 156/162 自动项通过，另 2 个打包 E2E（`verify_b6_zip_e2e` 对 zip 与 dist、`verify_post_audit_rc_e2e` 23/23）全部 PASS。
- **6 项已知基线/环境项（非本次整合引入）：**
  1. `verify_ops_journal_recovery.py`：232 passed / 2 failed（R14b 第二次启动因 A7 attention 门禁返回 `attention_pending`，与测试期望的 `recovery_not_converged` 不一致）；已在未修改的 A 基线 `80579cb` 复跑，同为 232/2（日志 `full_regression/baseline_A80579cb_verify_ops_journal_recovery.txt`）。
  2. `verify_site_sync.py`：干净检出无 gitignored 本地 Cloudflare 凭据模块，[8e]/[8f] 空库回落内置凭据断言失败（既有基线环境项）。
  3. `verify_spot_poi.py`：干净检出无本地高德 Key（credentials_map_local.py 未入库），默认源断言失败（既有基线环境项）。
  4. `verify_timeline_cols.py`：既有 900px 窗宽 6px 水平溢出基线。
  5. `verify_usb_scenario.py`：需 G:/ U 盘现场，本机无 G:/成片，按既有基线跳过/退出码 2。
  6. `verify_migration.py`：单独复跑业务断言 `ALL PASS`，进程 teardown 退出码 `3221226505`（与历史基线相同的 QtWebEngine 清理环境问题，不冒充 exit0）。
- **原始证据**：首轮 161 份日志与汇总 `docs/final_1_0_evidence/full_regression/`（`initial_summary.json`、`final_summary.json`、`final_summary.md`）；失败项单独复跑 `docs/final_1_0_evidence/rerun/`；系统 Python 标记测试与本次移植专项 `docs/final_1_0_evidence/targeted/`。
- **说明**：四路并行首轮出现的失败已保留原始日志（未删除），区分“并行调度/临时文件锁/窗口争用”与真实缺陷；所有非基线项最终均有干净单独复跑 PASS 证据。

### 4.4 Windows 便携版 RC 打包与启动验证
- 构建版本：`app/version.py` = `1.0.0`；新增 RC 发布说明 `packaging/发布说明-1.0.0-rc-公开版.md`；更新记录 `packaging/更新记录.txt` 增加 1.0.0 正式候选收尾条目；`tools/assert_pkg_100.py` 版本断言同步为 `1.0.0`。
- 构建命令：`.venv/Scripts/python.exe -X utf8 packaging/make_release.py --public` → `BUILD_RC=0`（日志 `docs/final_1_0_evidence/raw/build_public.log`）；构建树包含自动刷新的 `assets/data/data_manifest.json`（`data_version=2026-12-17`，`built_at=2026-12-17T22:00:36`，SHA-256 `1ff29abd91ab720f86ccae2a87f37500edfd71ed596e4f182fa48fe5c8af464c`，与包内清单一致）。
- 公开包目录 `packaging/dist-public/birdtrace/`：296 个文件、1,219,062,242 字节；exe `鸟迹BirdTrace.exe` SHA-256 `31a5758acac9addd8d4a837fe37bc967e07e65d34195fa06852b0d049502e670`；`assert_pkg_100.py --public` → 253 PASS / 0 FAIL；凭据门禁通过，扫描 0 个本机凭据值。
- RC 便携 zip（仅保存在本地，未上传/未发布）：`releases/BirdTrace-1.0.0-rc-public-portable-win64.zip`，297 条目，759,877,837 字节，SHA-256 `317f4da81170914c2a85bf69e711a82c08e85087b64aaadd4eb29d89ce756687`；`tools/zip_release.py` 自校验 PASS。
- 干净解压 zip 启动 E2E：`tools/verify_b6_zip_e2e.py --zip ...` → ALL PASS（运行时资源清单/真实模型大小/冻结 exe 首启建库关闭重开 quick_check 全过）。
- 公开 dist 干净部署 E2E：`tools/verify_post_audit_rc_e2e.py --dist packaging/dist-public/birdtrace` → PASS 23/23（干净副本首启/重开、导入 3 张测试图、缩略图、XMP、Sidecar 导出/回填、备份恢复、冻结 exe 真实 ONNX 识别与美学评分、优雅退出无残留 worker、公开包无凭据模块）；识别结果 `comkin1 0.999972651`、`mallar3 0.850979204`、`graher1 0.993665426`（top5=5），`aesthetic=3`。截图已实际打开查看：`docs/final_1_0_evidence/raw/rc_first_launch.png`、`rc_recognition_window.png`。
- 许可证/文档：`LICENSE.txt`、`NOTICE.md`、`licenses/`（第三方依赖许可）、`使用说明.txt`、`更新记录.txt` 随包；公开构建许可严格模式通过（`missing=[] errors=[]`）。

### 4.5 CI 证据
- 代码提交 `3b33b3887a7af6a56ef0354304e4a5579923a45c`（分支 `post-audit-crosscheck-r1r2-fix`）CI run `50071482197`：completed success（https://github.com/passant2000/birdtrace-win/actions/runs/50071482197）；jobs：`static-checks`、`functional-checks`（含新加入的 `verify_round5_rename_fix.py`、`verify_check_secrets_sql_exempt.py`）、`security-checks` 全 success；原始 job/step 元数据见 `docs/final_1_0_evidence/raw/ci_jobs_code_3b33b38.json`。
- 最终证据/清单提交（文档+测试签名适配+manifest，不改变业务逻辑）另触发最终 CI，结果在最终交付说明中给出；代码提交 `3b33b38` 的 CI run `50071482197` 已全绿。

## 5. Git、发布与回滚状态
- 唯一开发主线：`post-audit-crosscheck-r1r2-fix`；远端基线原为 `80579cb`，已快进至最终集成提交。最终提交由两个提交组成：① 代码/测试/版本/发布说明集成提交 `3b33b3887a7af6a56ef0354304e4a5579923a45c`；② 本报告/证据/测试 monkeypatch 签名适配/自动刷新 manifest 的文档与证据提交（提交哈希见最终交付回复与 `git log`，不改变业务代码逻辑）。本地保留备份分支 `backup/pre-1.0-final-80579cb`（`80579cb`）用于回滚；工作树 `release/1.0-final` 与主线同提交。
- B 分支 `review/b1-db-safety-round5-fix`（`0e54239`）保留在独立历史中，不删除、不合并；待最终验收后可按负责人意见清理历史分支（建议保留 A 主线/备份/最终 RC 证据，B 历史分支与旧 worktree 在确认无用后清理）。
- `origin/main` 未改动；未创建正式 Release/tag；未上传任何 zip；无破坏性操作真实照片库。
- 回滚：如需回到整合前，可基于 `backup/pre-1.0-final-80579cb` 恢复工作树（或 revert 集成提交）；本地 RC zip 与 dist 均可丢弃重建，不影响源库。
