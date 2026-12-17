# Post-audit 全量回归分类（基于 raw 输出与上一轮基线）

- 脚本总数：159
- 原始状态计数：{"PASS": 150, "SKIPPED": 3, "FAIL": 6}
- 分类计数：{"PASS": 150, "SKIPPED": 3, "PASS_RERUN": 1, "BASELINE_ENV_EXIT": 1, "BASELINE_ENV_CREDENTIALS": 2, "BASELINE_UI_OVERFLOW": 1, "ENV_SKIP": 1}

| 脚本 | 原始状态 | 退出码 | 用时(s) | 分类 | 说明 |
|---|---|---|---|---|---|
| verify_b5_ui_shots.py | SKIPPED | None | 0 | SKIPPED | SCREENSHOT_GENERATOR (screenshots generated separately) |
| verify_b6_ui_shots.py | SKIPPED | None | 0 | SKIPPED | SCREENSHOT_GENERATOR (screenshots generated separately) |
| verify_b6_zip_e2e.py | FAIL | 1 | 42.22 | PASS_RERUN | 历史旧 packaging/dist 资源清单不完整导致对旧 dist 运行失败；当前公开 RC dist 重跑与 release zip 干净解压均 ALL PASS（docs/post_audit_evidence/raw/verify_b6_zip_e2e_rerun.txt、verify_b6_zip_e2e_release_zip.txt） |
| verify_migration.py | FAIL | 3221226505 | 109.14 | BASELINE_ENV_EXIT | 业务断言 ALL PASS；进程 teardown 退出码 3221226505，与上一轮基线 docs/impl_41/final_acceptance/raw/full_regression_final/verify_migration.txt 相同（rc=3221226505）；保留 raw，不冒充 exit0 |
| verify_site_sync.py | FAIL | 1 | 1.29 | BASELINE_ENV_CREDENTIALS | 干净树无 gitignored 本地凭据模块/凭据桩，[8e]/[8f] 空库回落内置 CF 凭据断言失败；与上一轮基线相同 |
| verify_spot_poi.py | FAIL | 1 | 5.82 | BASELINE_ENV_CREDENTIALS | 干净树无内置高德 Key 本地凭据（credentials_map_local.py 未入库），默认源断言失败；与上一轮基线相同 |
| verify_timeline_cols.py | FAIL | 1 | 9.17 | BASELINE_UI_OVERFLOW | 既有 900px 窗宽 6px 溢出基线（轨道宽 47px > 视口 446px），不在 59 项；与上一轮基线相同 |
| verify_tree_nav.py | SKIPPED | None | 0 | SKIPPED | MANUAL_DIAGNOSTIC (requires real data/_lag_lib copy; manual app.exec) |
| verify_usb_scenario.py | FAIL | 2 | 0.2 | ENV_SKIP | 需 G:/ U 盘现场，本机不存在 G:/成片，退出码 2；与上一轮基线相同 |

> PASS 行略（完整列表见 summary.json / summary.md）。
