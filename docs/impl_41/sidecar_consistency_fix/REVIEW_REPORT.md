# Sidecar 持久化一致性整改 —— 主代理复核报告

- 基准提交：`522df24dec7e86799a25462aaff927a8daa8ec2a`（`post-audit-crosscheck-r1r2-fix`）
- 整改分支：`review/sidecar-consistency-fix`
- 提交分类（业务代码与文档提交分开）：
  - 业务代码提交：`9fa6341`（A1–A4）、`b098bab`（B1/B2）、**`639d368`（A4 ref 模式照片登记+待办单事务闭环返修，业务代码最终提交）**
  - 文档/证据提交：`452cd3a`（验证日志）、`12def80`（复核报告+CI 元数据）、`d7b2669`（复核报告补返修章节）、及本次纯文档修订（修订提交 SHA 见最终交付回复）
- 复核人：主代理（DeepSeek v4-pro）；复核日期：2026-12-18
- 结论：**六项整改全部按规格落地，并经独立复核反馈的 A4 ref 模式缺口定点返修（639d368）后闭环；逐项对过 diff，独立复跑关键测试与两轮 CI 与实施报告一致。本批整改关闭，交回独立复核，不自行宣布 1.0 RC 整体验收通过。**

## 一、逐项复核结论

| 项 | 改动核对 | 复核结果 |
|---|---|---|
| A1 重命名 dirty fail-closed | `exporter.py`：内层 `except: pass` 改为 `raise RuntimeError("sidecar dirty mark failed")`，落外层 rollback+failed(journal 保留) | 通过；`verify_round5_rename_fix` 76/0、新专项 A1 场景 PASS |
| A2 重命名恢复 sidecar `file` 字段 | 先证实现象为真（sidecar 条目含 `file` 文件名），`reconcile_ops_journal` 在 `all_done` 结清前把 src/dst 目录写入移交点 | 通过；新专项 A2 验证 flush 后 `file`=新名、重复幂等 |
| A3 relink 恢复 dirty | 同样走移交点登记新旧目录；**RecoveryDB 未动**，`verify_db_reconcile_audit` 仍 16/0、4 条写 SQL 断言保持 | 通过 |
| A4 导入回填持久待办 | `sidecar_import_pending` settings JSON 待办；`db.py` 四个方法均为 BEGIN IMMEDIATE 读改写/去重/失败保留；`importer.py` 在删日志前持久化且失败不结清 journal；`apply_for_imports(items=None)` 消费待办、先提交后移除（64 条/批）；startup_gate T11 后 `consume_sidecar_handoff`+`process_pending_imports` | 通过；新专项 A4(a–e) 含 2000 条规模全 PASS；关键既有回归（sidecar/import_enh/import_confirm/crosscheck/post_audit_sidecar/r1r2）全绿 |
| B1 导出刷新失败提示 | `export_dialog.py` 改用 `flush_sidecars_detailed()` 并检查 errors/remaining，失败时区分提示、不自动开目录、不清 dirty | 通过；`verify_sidecar_export_ui` 6/6 PASS |
| B2 扫描豁免收窄 | `check_secrets.py` 前缀收窄为 `(?:settings\.)?`；`credentials.key`/其它表 `.key` 必命中 | 通过；原 10 项 + 新正反例全 PASS，脚本自身零命中 |

## 二、主代理独立复跑（不采信实施报告）

- `tools/verify_sidecar_consistency_crash.py` → 32/0 PASS（含 SCALE_METRICS：2000 条入队 0.018s、消费 1.68s、移除 32 批）
- `tools/verify_sidecar_export_ui.py` → PASS
- `tools/verify_round5_rename_fix.py` → 76/0 PASS
- `tools/verify_db_reconcile_audit.py` → 16/0 PASS（4 条写 SQL 断言保持）
- `tools/verify_check_secrets_sql_exempt.py` → PASS
- `tools/verify_ops_journal_recovery.py` → 232/2（**恰好** R14b 已知基线两项，与 A@80579cb 基线复现一致）

## 三、CI

- 主整改轮 CI 对应提交：`452cd3a` run `50097593833`（https://github.com/passant2000/birdtrace-win/actions/runs/50097593833），三 job 全部 success；`452cd3a` 本身是验证证据文档提交，CI 检查的是包含此前 A1–A4/B1/B2 代码改动（`9fa6341`/`b098bab`）的提交树。
- 返修轮：业务代码返修提交 `639d368` run `50182684601`（https://github.com/passant2000/birdtrace-win/actions/runs/50182684601），三 job 全部 success（head_sha 已逐一核对）。
- 元数据：`raw/ci_metadata.json`（含两轮 run）。

## 四、已知限制与风险（如实记录，不冒充通过）

1. `verify_ops_journal_recovery.py` 保持历史基线 232/2（R14b attention_pending），未改测试/门禁。
2. 新专项的"崩溃"用 `SimCrash(BaseException)` 进程内模拟（与本仓 `verify_b3_journal_exporter.py` 同手法），**非真实进程 kill**；重启侧为真实磁盘状态 + 新 Library/startup_gate 重放。真实断电/杀进程未覆盖（延续既有边界）。
3. 失败待办会长期保留并在每次启动重试、累积 `attempts/last_error` 并产生提示；尚无"忽略/删除失败待办"的 UI 入口（按规格保留+标记，未扩展 UI）。
4. 导入期逐张入队每次重写完整待办 JSON（O(N×列表)），2000 条约 353KB；消费侧已按 64 条批量移除。超大单批（>1 万张）的入队总耗时未单独固化进测试。
5. 未跑 150+ 全量回归（按任务要求只跑受影响回归+静态检查+CI）；未合并 main、未打 tag、未建 Release。

## 五、独立复核反馈的定点返修（A4 ref 模式事务闭环）

独立复核确认 A1/A2/A3/B1/B2 与 A4 主体后，指出一个必须修的缺口：ref 模式（`importer.py` 中 `jop is None`，无 ops_journal 兜底）下，`add_photo` 独立提交、待办另开事务——待办写入异常或两步之间崩溃会留下"已入库但无回填待办"的孤立照片。主代理核实属实后定点返修：

- `app/db.py`：`Library.add_photo` 增加仅限关键字参数 `commit: bool = True`（默认值保持全部既有调用方兼容；app 代码唯一调用方即 importer）。
- `app/core/importer.py`：ref 路径改为单事务 `BEGIN IMMEDIATE → add_photo(commit=False) → _sidecar_import_pending_add(commit=False) → commit`；任何异常（含 BaseException）回滚后按 `_StageError("db")` 进 `stats["failed"]/failures`（不再只是 warning）；`imported/fr_by_pid/known` 只在提交成功后更新；copy/move 路径原 journal/`pending_ok` 机制分毫未动。
- 新测试 `tools/verify_ref_import_sidecar_txn.py`（真实 SQLite 磁盘库 + 重启新 Library 实例）：10/0 PASS，覆盖 (a) 正常同事务持久化 (b1) 待办写入异常无照片残留 (b2) 状态 unknown 无残留且保留原值+证据 (c) 插入与待办之间 SimCrash → 重启无孤立 (d) 待办持久化后崩溃 → 重启补回标注 (e) 幂等不重复、不覆盖人工编辑。
- 返修提交 `639d368181de3d489f1474b142f62905968d98de`；CI run `50182684601` 三 job 全绿（head_sha 核对一致）。

主代理独立复跑确认：`verify_ref_import_sidecar_txn` 10/0、`verify_sidecar_consistency_crash` 32/0（A1–A4 未回退）、`verify_b3_journal_importer`（D: 基目录）24/0（copy/move journal 未削弱）。

## 六、状态

- **业务代码最终提交：`639d368181de3d489f1474b142f62905968d98de`（A4 ref 模式事务闭环返修）**；其后仅有文档提交（`12def80`、`d7b2669`、及本次纯文档修订），最终分支 HEAD 为本次文档修订提交（SHA 见最终交付回复），此前文档 HEAD 为 `d7b26697f58c8f303bfb04f6e6b3457c95335e14`。
- 分支 `review/sidecar-consistency-fix` 已推送 origin（tracking 已设）；工作树干净。
- 未触碰 `D:/tmp2/birdtrace-win` 与任何真实照片库；未合并 main、未打 tag、未建 Release。
- 本批 Sidecar 持久化一致性整改（含 A4 ref 返修）至此**正式关闭**，交回独立复核；下一阶段为 BirdTrace 1.0 RC 整体验收，本批通过不代表 1.0 RC 已整体验收通过。
