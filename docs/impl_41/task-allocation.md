# 41 轮整改多智能体任务分配表（2026-12-16）

- 主智能体：项目负责人 / 整合者（任务拆分、依赖门禁、代码复核、合并、统一测试、最终报告）
- 基线：`impl-41` @ `f28c759`（含 B1 第 1–4 轮、B2 全部、B3 非日志部分：IMP-003/FS-002/003/004/005/QUEUE-001/DB-007）
- 严格禁止：任何子智能体不得修改 `D:/tmp2/birdtrace-win` 主工作树（尤其第五轮 3 个未提交文件 `app/core/ops_journal.py`、`app/core/db_reconcile.py`、`app/core/importer.py`）；不得 `reset`/`checkout`/`stash` 主工作树；不得操作真实图库；破坏性测试只用独立临时目录或图库副本。
- 统一依据：`docs/执行规格-41轮审查整改-2026-12-15.md`（V12）、`docs/执行规格-41轮整体整改-总问题台账与整改方案-2026-12-16.md`（d902f90）、59 项台账 + §5.7 分层测试 + §5.8 跨批硬约束 + §5.9 FS-003。
- 统一模型：子智能体使用 `general-purpose-ds`（ds Flash），各自在独立 worktree/分支工作；完成后提交到各自分支，不合并主分支；主智能体在 B3→B4→B5→B6 门禁下逐支合并并复核。

## 子智能体分工与文件所有权（一文件/模块单一主责）

| 子智能体 | 分支 / worktree | 负责问题编号 | 独占文件/模块 | 必须产出的测试/报告 | 依赖/门禁 |
|---|---|---|---|---|---|
| A（数据库/日志/导入导出安全） | `task-b3-journal` / `D:/tmp2/_task_b3_journal` | B3 剩余：`BT-IMP-001`、`BT-IMP-002`、`BT-IMP-004`、`BT-EXP-001`、`BT-EXP-002`、`BT-RAW-001`（并落实独立审查对第五轮 `ops_journal` 的意见） | `app/core/ops_journal.py`、`app/core/db_reconcile.py`、`app/core/importer.py`、`app/core/exporter.py`、`docs/b1/B1-B3-ops-journal-contract-2026-12-16.md`、`tools/verify_ops_journal_writer.py`、`tools/verify_ops_journal_recovery.py`、新建 `tools/verify_b3_journal_*.py`、`docs/impl_41/B3/`（不修改其他 app 文件） | 契约独立复审意见逐条落实（P1 abort 绑定、db_file_hash 校验、pid=null DB 检查、CRLF、契约文档更新）；writer/recovery 更新测试；真实 importer copy/move、exporter rename_batch/copy_export、RAW/JPG 配对崩溃注入与恢复测试；实际命令/退出码/raw 输出；`docs/impl_41/B3/journal_report.md` | 前置 B1（ops_journal 第四轮契约）+ B3 非日志 `f28c759`；必须遵守 V12 §3.2/§3.2.3-M/§3.3/§3.7/§3.10、§5.8-2~4、§5.9；不覆盖第五轮原文件，仅以审查后的修复版实现；不得把 importer 半成品当完成 |
| B（生命周期与并发） | `task-b4` / `D:/tmp2/_task_b4` | B4：`BT-DB-006`、`BT-LIFE-EXIT-001`、`BT-ASYNC-001`；并因单文件所有权代做 B5 `BT-MAP-002`（`app/ui/map_page.py` 只能一个负责人） | `app/controller.py`、`app/core/worker.py`、`app/ui/import_page.py`、`app/ui/main_window.py`、`app/ui/map_page.py`、新建 `tools/verify_b4_*.py`、`docs/impl_41/B4/` | 退出顺序/各 worker 超时/强制退出后 B1 恢复 + B3 文件日志/DB-007 dirty 联合验证；POI 请求代际保护；MAP-002 清空坐标测试；实际命令/退出码/raw；`docs/impl_41/B4/report.md`（含 MAP-002 交叉说明） | 前置 B1/B3 恢复契约；分支基于 `f28c759`；不得修改 `app/db.py`/`app/core/ops_journal.py`/`db_reconcile.py`/`importer.py`/`exporter.py`；与 B3/B5/B6 集成按 B3→B4→B5→B6 顺序，不自行合并 |
| C（业务功能、状态与统计） | `task-b5` / `D:/tmp2/_task_b5` | B5 除 `BT-MAP-002` 外 17 项：`BT-CULL-002`、`BT-REV-001`、`BT-SP-001`、`BT-SP-002`、`BT-LIFE-STAT-001`、`BT-VIEW-001`、`BT-CMP-001`、`BT-CMP-002`、`BT-TL-001`、`BT-SELECT-001`、`BT-MAP-003`、`BT-PRIV-002`、`BT-TAG-002`、`BT-BURST-001`、`BT-MED-001`、`BT-MED-002`、`BT-META-001` | `app/ai/aesthetic.py`、`app/ui/species_page.py`、`app/ui/life_page.py`、`app/ui/viewer.py`、`app/ui/compare_dialog.py`、`app/ui/timeline/__init__.py`、`app/ui/timeline/filters.py`、`app/ui/timeline/select_bar.py`、`app/db.py`、`app/exif.py`、`app/ui/share_dialog.py`、`app/ui/tag_pick_dialog.py`、`app/ui/burst_actions.py`、`app/media.py`、新建 `tools/verify_b5_*.py`、`docs/impl_41/B5/` | 17 项各自 verify/扩展 + 受影响模块回归 + 直接依赖回归 + 跨模块联合（SP-002×LIFE-STAT、MED-001×MED-002×CMP-002、SP-001×TL-001）；界面截图（真窗口 100%/150%、浅深、横竖）；实际命令/退出码/raw；`docs/impl_41/B5/report.md` | 前置 B2/B3 的 db/Sidecar/媒体行为（分支已含 `f28c759`）；不得修改 `app/ui/map_page.py`（MAP-002 归 B 子智能体，由主智能体在 B5 验收时核对）；不得修改 B3 journal 独占文件；按 B3→B4→B5 门禁集成 |
| D（隐私、发布与专项工程） | `task-b6` / `D:/tmp2/_task_b6` | B6：`BT-PRIV-001`、`BT-XMP-001`、`BT-DB-005`（B6 部分）、`BT-PACK-001`、`BT-PACK-002`、`BT-PKG-001`、`BT-PKG-VERIFY-001`、`BT-PKG-VERIFY-002`、`BT-CI-001`、`BT-LIC-001`、`BT-LIC-002`、`BT-CONFIG-001`、`BT-SEC-001` | `app/core/static_site.py`、`app/core/site_sync.py`、`app/core/xmp_write.py`、`app/core/data_pack.py`、`app/main.py`、`app/ui/settings_page.py`、`packaging/*`、`tools/assert_pkg_100.py`、`tools/verify_zip_release.py`、`tools/verify_release_licenses.py`、`.github/workflows/ci.yml`、`NOTICE.md`、新建 `tools/verify_b6_*.py`、`docs/impl_41/B6/` | XMP 10 场景矩阵与原文件逐字节不变；PRIV-001 本地+CF 真机验证计划/未确认项；PACK 快照/事务恢复；PKG 缺模型/资源断言/干净环境解压端到端；CI 只纳入就绪脚本；LIC/CONFIG/SEC 按拍板保持现状+例外清单/说明行；实际命令/退出码/raw；`docs/impl_41/B6/report.md` | 前置 B1 恢复底座（DB-005）、B2/B3/B4/B5 全量完成后的完整回归/冻结包验收；分支实现可先行，最终 B6 验收与完整 113 回归/发布候选验收等主智能体在全部合并后执行；不得修改 `app/db.py`/`app/core/db_reconcile.py` 等非独占文件；不发布、不合并 main |

## 执行波次与门禁

1. **当前波次（并行开发、串行集成）**：A/B/C/D 四个子智能体在各自 worktree 独立实施并提交分支；主智能体并行完成 B1 复跑报告整理、任务表落档，并复核 A/B/C/D 产出。
2. **集成顺序**：B3（A）→ 联合验证 B3 与 B1/B2（含 DB-004×FS-001/TAX-001、ops_journal 契约独立审查意见闭环）→ B4（B）→ 联合验证退出×B1 恢复×B3 日志 → B5（C）→ B6（D）。每一批未通过验证/报告不完整不得标记为已解决。
3. **最终门禁**：主智能体合并全部批次后执行 §5.7 规定的 B6 完整回归集（约 113 个 verify + 新增专项 + 静态/凭据扫描），并另行做 Windows 便携包/真实环境/端到端验收；未执行项如实记录。所有子智能体结论必须由主智能体复核代码、命令、退出码与 raw 输出后才算通过。
4. **第五轮保护**：`D:/tmp2/_b1_round5_protected_20261216/` 为原始保护快照；主工作树 `D:/tmp2/birdtrace-win` 的 3 个未提交文件不得由任何子智能体触碰；`ops_journal` 新增字段/辅助函数的采纳以独立审查报告（已由独立审查子智能体完成）的“必须修”清单闭环为前提。

## 执行结果（2026-12-16 lead 复核）

- 子智能体 A/B/C/D 均按分支完成并保留原提交：`task-b3-journal` @ `509c2f0`、`task-b4` @ `92cf212`、`task-b5` @ `4889bf1`、`task-b6` @ `d8de340`；主智能体按 B3→B4→B5→B6 门禁合并到 `impl-41`（`a831e0f`、`e783a1c`、`2431c38`、`1662a1b`），并在 `e3effc2` 完成跨批接线（B4 扫描/Burst/temp_id 停止、B6 清理摘要/XMP 原因展示/PRIVACY 同步、B3 IMP-004 UI、B5 MarkUndo 统一）及 lead 专项复跑。
- 全量 149 个 `tools/verify_*.py` 实际执行两次（首轮 + 重跑），逐脚本命令/退出码/原始输出见 `docs/impl_41/B6/raw/full_regression/`；结果统计、既有基线/环境失败、未验证项见 `docs/impl_41/FINAL_DELIVERY_REPORT.md`。
- 发布候选公开便携包构建/断言/真实 dist E2E 结果见 `docs/impl_41/B6/raw_rc/` 与最终报告 §D4/§F。
- 主工作树 `D:/tmp2/birdtrace-win` 第五轮三个未提交文件 sha256 与保护快照一致，未被触碰；`main` 未合并、未推送、未发布。
