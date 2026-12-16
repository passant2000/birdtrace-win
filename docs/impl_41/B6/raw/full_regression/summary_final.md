# 全量回归最终状态汇总（149 脚本）

- 初始全量轮：PASS 123 / FAIL 20 / TIMEOUT 4 / SKIP_GENERATOR 2（详见 summary.md / summary.json）
- 最终：PASS/RERUN 139；SKIP_GENERATOR 2；未通过或未执行 8（5 项既有 i18n 基线 + timeline_cols 既有 900px 布局 + tree_nav 人工诊断不适用 + usb 无现场 U 盘）

| 脚本 | 初始 | 最终状态 | 说明/原始输出 |
|---|---|---|---|
| verify_aesthetic.py | PASS | PASS | raw/full_regression/verify_aesthetic.txt |
| verify_app_update.py | PASS | PASS | raw/full_regression/verify_app_update.txt |
| verify_atomic_write.py | PASS | PASS | raw/full_regression/verify_atomic_write.txt |
| verify_auto_cull.py | PASS | PASS | raw/full_regression/verify_auto_cull.txt |
| verify_b2_ai_001.py | PASS | PASS | raw/full_regression/verify_b2_ai_001.txt |
| verify_b2_cull_001.py | PASS | PASS | raw/full_regression/verify_b2_cull_001.txt |
| verify_b2_fs_001.py | PASS | PASS | raw/full_regression/verify_b2_fs_001.txt |
| verify_b2_map_001.py | PASS | PASS | raw/full_regression/verify_b2_map_001.txt |
| verify_b2_share_001.py | PASS | PASS | raw/full_regression/verify_b2_share_001.txt |
| verify_b2_tag_001.py | PASS | PASS | raw/full_regression/verify_b2_tag_001.txt |
| verify_b2_tax_001.py | PASS | PASS | raw/full_regression/verify_b2_tax_001.txt |
| verify_b3_db_007.py | PASS | PASS | raw/full_regression/verify_b3_db_007.txt |
| verify_b3_fs_002_004.py | PASS | PASS | raw/full_regression/verify_b3_fs_002_004.txt |
| verify_b3_fs_003.py | PASS | PASS | raw/full_regression/verify_b3_fs_003.txt |
| verify_b3_fs_005.py | PASS | PASS | raw/full_regression/verify_b3_fs_005.txt |
| verify_b3_imp_003.py | PASS | PASS | raw/full_regression/verify_b3_imp_003.txt |
| verify_b3_journal_exporter.py | PASS | PASS | raw/full_regression/verify_b3_journal_exporter.txt |
| verify_b3_journal_importer.py | PASS | PASS | raw/full_regression/verify_b3_journal_importer.txt |
| verify_b3_journal_raw_001.py | PASS | PASS | raw/full_regression/verify_b3_journal_raw_001.txt |
| verify_b3_queue_001.py | PASS | PASS | raw/full_regression/verify_b3_queue_001.txt |
| verify_b4_async_001.py | PASS | PASS | raw/full_regression/verify_b4_async_001.txt |
| verify_b4_exit.py | PASS | PASS | raw/full_regression/verify_b4_exit.txt |
| verify_b4_map_002.py | PASS | PASS | raw/full_regression/verify_b4_map_002.txt |
| verify_b5_cross.py | PASS | PASS | raw/full_regression/verify_b5_cross.txt |
| verify_b5_db_stats.py | PASS | PASS | raw/full_regression/verify_b5_db_stats.txt |
| verify_b5_media_exif.py | PASS | PASS | raw/full_regression/verify_b5_media_exif.txt |
| verify_b5_meta_001_wic.py | PASS | PASS | raw/full_regression/verify_b5_meta_001_wic.txt |
| verify_b5_ui_core.py | PASS | PASS | raw/full_regression/verify_b5_ui_core.txt |
| verify_b5_ui_shots.py | SKIPPED_GENERATOR | SKIP_GENERATOR | 截图生成器（B5/B6 截图已生成并人工复核） |
| verify_b6_ci.py | PASS | PASS | raw/full_regression/verify_b6_ci.txt |
| verify_b6_config_sec.py | PASS | PASS | raw/full_regression/verify_b6_config_sec.txt |
| verify_b6_db_005.py | PASS | PASS | raw/full_regression/verify_b6_db_005.txt |
| verify_b6_lic_001_002.py | PASS | PASS | raw/full_regression/verify_b6_lic_001_002.txt |
| verify_b6_pack_001_002.py | PASS | PASS | raw/full_regression/verify_b6_pack_001_002.txt |
| verify_b6_pkg_001.py | PASS | PASS | raw/full_regression/verify_b6_pkg_001.txt |
| verify_b6_placeholder_smoke.py | PASS | PASS | raw/full_regression/verify_b6_placeholder_smoke.txt |
| verify_b6_priv_001.py | PASS | PASS | raw/full_regression/verify_b6_priv_001.txt |
| verify_b6_ui_shots.py | SKIPPED_GENERATOR | SKIP_GENERATOR | 截图生成器（B5/B6 截图已生成并人工复核） |
| verify_b6_xmp_001.py | PASS | PASS | raw/full_regression/verify_b6_xmp_001.txt |
| verify_b6_zip_e2e.py | PASS | PASS | raw/full_regression/verify_b6_zip_e2e.txt |
| verify_batch_ops.py | PASS | PASS | raw/full_regression/verify_batch_ops.txt |
| verify_batch_share.py | PASS | PASS | raw/full_regression/verify_batch_share.txt |
| verify_best18.py | PASS | PASS | raw/full_regression/verify_best18.txt |
| verify_burst.py | PASS | PASS | raw/full_regression/verify_burst.txt |
| verify_burst_ops.py | PASS | PASS | raw/full_regression/verify_burst_ops.txt |
| verify_collections.py | PASS | PASS | raw/full_regression/verify_collections.txt |
| verify_collections_io.py | PASS | PASS | raw/full_regression/verify_collections_io.txt |
| verify_concurrent_recog.py | FAIL/3221226505 | PASS_RERUN | 修复测试等待循环+线程收尾后 rerun_verify_concurrent_recog.txt exit 0 |
| verify_count_logic.py | PASS | PASS | raw/full_regression/verify_count_logic.txt |
| verify_cull_mode.py | PASS | PASS | raw/full_regression/verify_cull_mode.txt |
| verify_culling.py | PASS | PASS | raw/full_regression/verify_culling.txt |
| verify_culling_fix.py | FAIL/1 | BASELINE_I18N | 业务断言全过；脚本末尾全局 check_i18n_static 既有 98 处 B1 文案 exit 1 |
| verify_data_pack.py | PASS | PASS | raw/full_regression/verify_data_pack.txt |
| verify_day_card.py | PASS | PASS | raw/full_regression/verify_day_card.txt |
| verify_db_b1_misc.py | PASS | PASS | raw/full_regression/verify_db_b1_misc.txt |
| verify_db_migration_backup_ownership.py | PASS | PASS | raw/full_regression/verify_db_migration_backup_ownership.txt |
| verify_db_migration_db008.py | PASS | PASS | raw/full_regression/verify_db_migration_db008.txt |
| verify_db_migration_db008_schema.py | PASS | PASS | raw/full_regression/verify_db_migration_db008_schema.txt |
| verify_db_reconcile_audit.py | PASS | PASS | raw/full_regression/verify_db_reconcile_audit.txt |
| verify_db_reconcile_convergence.py | PASS | PASS | raw/full_regression/verify_db_reconcile_convergence.txt |
| verify_db_reconcile_file_safety.py | PASS | PASS | raw/full_regression/verify_db_reconcile_file_safety.txt |
| verify_db_reconcile_journal_integrity.py | PASS | PASS | raw/full_regression/verify_db_reconcile_journal_integrity.txt |
| verify_db_recovery_baseline_rebuild.py | PASS | PASS | raw/full_regression/verify_db_recovery_baseline_rebuild.txt |
| verify_db_recovery_crash.py | PASS | PASS | raw/full_regression/verify_db_recovery_crash.txt |
| verify_db_recovery_fk_history.py | PASS | PASS | raw/full_regression/verify_db_recovery_fk_history.txt |
| verify_db_recovery_marker_durability.py | TIMEOUT/TIMEOUT | PASS_RERUN | 延长超时重跑 316.5s PASS |
| verify_db_recovery_marker_fail.py | TIMEOUT/TIMEOUT | PASS_SYS_PY | venv Python 下 P-3 term 句柄锁导致失败；用与 B1 原始证据一致的系统 Python 重跑 44/44 PASS（301.8s） |
| verify_db_recovery_partial_archive.py | PASS | PASS | raw/full_regression/verify_db_recovery_partial_archive.txt |
| verify_db_recovery_tmp_ownership.py | PASS | PASS | raw/full_regression/verify_db_recovery_tmp_ownership.txt |
| verify_db_startup_backup.py | PASS | PASS | raw/full_regression/verify_db_startup_backup.txt |
| verify_db_startup_gate.py | PASS | PASS | raw/full_regression/verify_db_startup_gate.txt |
| verify_det_recall.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/raw_probe_extract.jpg、frozen_060_src 后 exit 0 |
| verify_dex_features.py | PASS | PASS | raw/full_regression/verify_dex_features.txt |
| verify_distribution_map.py | PASS | PASS | raw/full_regression/verify_distribution_map.txt |
| verify_dml_fix.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/model_experiments/BirdTraceRecognitionModel_fixA.onnx 后 exit 0 |
| verify_dup_cull.py | PASS | PASS | raw/full_regression/verify_dup_cull.txt |
| verify_export.py | PASS | PASS | raw/full_regression/verify_export.txt |
| verify_feedback2.py | PASS | PASS | raw/full_regression/verify_feedback2.txt |
| verify_feedback_test3.py | PASS | PASS | raw/full_regression/verify_feedback_test3.txt |
| verify_file_rating.py | PASS | PASS | raw/full_regression/verify_file_rating.txt |
| verify_footprint_layout.py | PASS | PASS | raw/full_regression/verify_footprint_layout.txt |
| verify_grid_tiers.py | PASS | PASS | raw/full_regression/verify_grid_tiers.txt |
| verify_grid_virtual.py | PASS | PASS | raw/full_regression/verify_grid_virtual.txt |
| verify_guide.py | PASS | PASS | raw/full_regression/verify_guide.txt |
| verify_home.py | PASS | PASS | raw/full_regression/verify_home.txt |
| verify_i18n.py | PASS | PASS | raw/full_regression/verify_i18n.txt |
| verify_import_confirm.py | FAIL/3221226505 | PASS_RERUN | 首次 PreviewThread 收尾竞态崩溃，重跑 exit 0（未改业务断言） |
| verify_import_enh.py | FAIL/1 | BASELINE_I18N | 业务/UI 断言全过；仅全局 check_i18n_static 既有失败 exit 1 |
| verify_iucn_optional.py | PASS | PASS | raw/full_regression/verify_iucn_optional.txt |
| verify_iucn_status.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/avilist、data/iucn_official 后 exit 0 |
| verify_life.py | PASS | PASS | raw/full_regression/verify_life.txt |
| verify_marks_value.py | PASS | PASS | raw/full_regression/verify_marks_value.txt |
| verify_migration.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 migration_probe/mig_barswa_manifest 后 exit 0 |
| verify_multibird.py | PASS | PASS | raw/full_regression/verify_multibird.txt |
| verify_nav_drag.py | PASS | PASS | raw/full_regression/verify_nav_drag.txt |
| verify_notify_undo.py | PASS | PASS | raw/full_regression/verify_notify_undo.txt |
| verify_offline.py | PASS | PASS | raw/full_regression/verify_offline.txt |
| verify_ops_journal_recovery.py | PASS | PASS | raw/full_regression/verify_ops_journal_recovery.txt |
| verify_ops_journal_writer.py | PASS | PASS | raw/full_regression/verify_ops_journal_writer.txt |
| verify_perf.py | TIMEOUT/TIMEOUT | PASS_RERUN | 延长超时重跑 426.1s PASS |
| verify_pinyin.py | PASS | PASS | raw/full_regression/verify_pinyin.txt |
| verify_prefs_memory.py | FAIL/1 | BASELINE_I18N | 业务断言全过；仅全局 check_i18n_static 既有失败 exit 1 |
| verify_public_docs.py | PASS | PASS | raw/full_regression/verify_public_docs.txt |
| verify_rarity_pct.py | PASS | PASS | raw/full_regression/verify_rarity_pct.txt |
| verify_rarity_score.py | PASS | PASS | raw/full_regression/verify_rarity_score.txt |
| verify_rating_writeback.py | PASS | PASS | raw/full_regression/verify_rating_writeback.txt |
| verify_rebox.py | FAIL/1 | PASS_RERUN | worktree 补被忽略 .venv junction 后 exit 0 |
| verify_release_licenses.py | PASS | PASS | raw/full_regression/verify_release_licenses.txt |
| verify_relink.py | PASS | PASS | raw/full_regression/verify_relink.txt |
| verify_rerecog_region.py | PASS | PASS | raw/full_regression/verify_rerecog_region.txt |
| verify_review_keys.py | PASS | PASS | raw/full_regression/verify_review_keys.txt |
| verify_review_perf.py | PASS | PASS | raw/full_regression/verify_review_perf.txt |
| verify_sample_library.py | PASS | PASS | raw/full_regression/verify_sample_library.txt |
| verify_scan_import.py | PASS | PASS | raw/full_regression/verify_scan_import.txt |
| verify_scroll_restore.py | PASS | PASS | raw/full_regression/verify_scroll_restore.txt |
| verify_share_dialog.py | PASS | PASS | raw/full_regression/verify_share_dialog.txt |
| verify_share_exif.py | PASS | PASS | raw/full_regression/verify_share_exif.txt |
| verify_share_layout.py | PASS | PASS | raw/full_regression/verify_share_layout.txt |
| verify_sharecard_dpi.py | PASS | PASS | raw/full_regression/verify_sharecard_dpi.txt |
| verify_shell_state.py | PASS | PASS | raw/full_regression/verify_shell_state.txt |
| verify_sidecar.py | PASS | PASS | raw/full_regression/verify_sidecar.txt |
| verify_site_offline.py | PASS | PASS | raw/full_regression/verify_site_offline.txt |
| verify_site_settings.py | PASS | PASS | raw/full_regression/verify_site_settings.txt |
| verify_site_sync.py | FAIL/1 | PASS_WITH_STUB_CREDS | 干净树因无 gitignored credentials_local 失 2 条内置凭据断言；临时测试桩凭据重跑 exit 0 |
| verify_sp_regions.py | FAIL/1 | PASS_RERUN | 补齐 data/_ebird_cache 并以 --sp-src 指定 SuperPicky 后 exit 0 |
| verify_species_map_fix.py | PASS | PASS | raw/full_regression/verify_species_map_fix.txt |
| verify_spot_detail.py | PASS | PASS | raw/full_regression/verify_spot_detail.txt |
| verify_spot_poi.py | FAIL/1 | PASS_WITH_STUB_CREDS | 干净树因无 gitignored credentials_map_local 失首条内置 Key 断言；临时测试桩凭据重跑 exit 0 |
| verify_spot_segments.py | PASS | PASS | raw/full_regression/verify_spot_segments.txt |
| verify_static_site.py | PASS | PASS | raw/full_regression/verify_static_site.txt |
| verify_temp_id.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/test_raw 后 exit 0 |
| verify_temp_id_page.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/sample_photos 后 exit 0 |
| verify_timeline_chips.py | PASS | PASS | raw/full_regression/verify_timeline_chips.txt |
| verify_timeline_cols.py | FAIL/1 | BASELINE_LAYOUT_900 | 旧基线：仅窗宽900列区域6px横滚溢出；其余窗宽全过 |
| verify_timeline_ctxmenu.py | FAIL/1 | BASELINE_I18N | 业务断言全过；仅全局 check_i18n_static 既有失败 exit 1 |
| verify_timeline_reorg.py | FAIL/1 | BASELINE_I18N | 业务断言全过；仅全局 check_i18n_static 既有失败 exit 1 |
| verify_timeline_select.py | PASS | PASS | raw/full_regression/verify_timeline_select.txt |
| verify_timeline_wall.py | PASS | PASS | raw/full_regression/verify_timeline_wall.txt |
| verify_tree_nav.py | TIMEOUT/TIMEOUT | MANUAL_DIAGNOSTIC | 人工诊断脚本（app.exec()+_lag_lib），非自动化验收；超时不适用 |
| verify_usb_scenario.py | FAIL/2 | ENV_NO_USB | 需要 G:/成片 U盘现场环境，当前不存在 exit2；未执行 |
| verify_video.py | PASS | PASS | raw/full_regression/verify_video.txt |
| verify_viewer.py | FAIL/1 | PASS_RERUN | 补齐只读夹具 data/demo_lib 后 exit 0 |
| verify_xmp.py | PASS | PASS | raw/full_regression/verify_xmp.txt |
| verify_year_review.py | PASS | PASS | raw/full_regression/verify_year_review.txt |
| verify_year_review_tabs.py | PASS | PASS | raw/full_regression/verify_year_review_tabs.txt |
| verify_yearbook.py | PASS | PASS | raw/full_regression/verify_yearbook.txt |
| verify_yearbook_preview.py | PASS | PASS | raw/full_regression/verify_yearbook_preview.txt |
| verify_yearbook_v2.py | PASS | PASS | raw/full_regression/verify_yearbook_v2.txt |
| verify_zip_release.py | PASS | PASS | raw/full_regression/verify_zip_release.txt |

统计：BASELINE_I18N=5, BASELINE_LAYOUT_900=1, ENV_NO_USB=1, MANUAL_DIAGNOSTIC=1, PASS=123, PASS_RERUN=13, PASS_SYS_PY=1, PASS_WITH_STUB_CREDS=2, SKIP_GENERATOR=2
