# 完整功能回归汇总（首轮并行 + 失败项单独复跑 + 基线环境项）

- 脚本总数：167（含 2 个截图生成器、1 个手工诊断脚本、2 个需参数已单独执行的打包 E2E）
- 状态计数：BASELINE_A7_ATTENTION=1, BASELINE_ENV_CREDENTIALS=2, BASELINE_ENV_EXIT=1, BASELINE_UI_OVERFLOW=1, ENV_SKIP=1, PASS=147, PASS_RERUN=7, PASS_SEPARATE=2, PASS_SYSTEM_PYTHON_RERUN=2, SKIPPED_GENERATOR=2, SKIPPED_MANUAL=1

| 脚本 | 首轮 rc | 状态 | 说明 | 证据 |
|---|---|---|---|---|
| verify_perf | 124 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (458.8s)，见 rerun/verify_perf.txt | rerun/verify_perf.txt |
| verify_distribution_map | 1 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (61.1s)，见 rerun/verify_distribution_map.txt | rerun/verify_distribution_map.txt |
| verify_auto_cull | 0 | PASS |  | full_regression/verify_auto_cull.txt |
| verify_spot_segments | 0 | PASS |  | full_regression/verify_spot_segments.txt |
| verify_db_recovery_crash | 0 | PASS |  | full_regression/verify_db_recovery_crash.txt |
| verify_static_site | 0 | PASS |  | full_regression/verify_static_site.txt |
| verify_marks_value | 0 | PASS |  | full_regression/verify_marks_value.txt |
| verify_day_card | 0 | PASS |  | full_regression/verify_day_card.txt |
| verify_temp_id | 0 | PASS |  | full_regression/verify_temp_id.txt |
| verify_dml_fix | 0 | PASS |  | full_regression/verify_dml_fix.txt |
| verify_b6_db_005 | 0 | PASS |  | full_regression/verify_b6_db_005.txt |
| verify_check_secrets_sql_exempt | 0 | PASS |  | full_regression/verify_check_secrets_sql_exempt.txt |
| verify_r1r2_ui | 0 | PASS |  | full_regression/verify_r1r2_ui.txt |
| verify_yearbook | 0 | PASS |  | full_regression/verify_yearbook.txt |
| verify_scroll_restore | 0 | PASS |  | full_regression/verify_scroll_restore.txt |
| verify_batch_share | 0 | PASS |  | full_regression/verify_batch_share.txt |
| verify_culling_fix | 0 | PASS |  | full_regression/verify_culling_fix.txt |
| verify_timeline_reorg | 0 | PASS |  | full_regression/verify_timeline_reorg.txt |
| verify_b4_async_001 | 0 | PASS |  | full_regression/verify_b4_async_001.txt |
| verify_xmp | 0 | PASS |  | full_regression/verify_xmp.txt |
| verify_app_update | 0 | PASS |  | full_regression/verify_app_update.txt |
| verify_window_management | 0 | PASS |  | full_regression/verify_window_management.txt |
| verify_sharecard_dpi | 0 | PASS |  | full_regression/verify_sharecard_dpi.txt |
| verify_spot_detail | 0 | PASS |  | full_regression/verify_spot_detail.txt |
| verify_db_reconcile_convergence | 0 | PASS |  | full_regression/verify_db_reconcile_convergence.txt |
| verify_rarity_score | 0 | PASS |  | full_regression/verify_rarity_score.txt |
| verify_db_recovery_partial_archive | 0 | PASS |  | full_regression/verify_db_recovery_partial_archive.txt |
| verify_share_layout | 0 | PASS |  | full_regression/verify_share_layout.txt |
| verify_db_startup_backup | 0 | PASS |  | full_regression/verify_db_startup_backup.txt |
| verify_b2_fs_001 | 0 | PASS |  | full_regression/verify_b2_fs_001.txt |
| verify_b3_queue_001 | 0 | PASS |  | full_regression/verify_b3_queue_001.txt |
| verify_b3_fs_003 | 0 | PASS |  | full_regression/verify_b3_fs_003.txt |
| verify_b2_ai_001 | 0 | PASS |  | full_regression/verify_b2_ai_001.txt |
| verify_post_audit_p0 | 0 | PASS |  | full_regression/verify_post_audit_p0.txt |
| verify_post_audit_data_pack | 0 | PASS |  | full_regression/verify_post_audit_data_pack.txt |
| verify_release_licenses | 0 | PASS |  | full_regression/verify_release_licenses.txt |
| verify_rarity_pct | 0 | PASS |  | full_regression/verify_rarity_pct.txt |
| verify_public_docs | 0 | PASS |  | full_regression/verify_public_docs.txt |
| verify_b6_ci | 0 | PASS |  | full_regression/verify_b6_ci.txt |
| verify_db_recovery_marker_fail | 1 | PASS_SYSTEM_PYTHON_RERUN | 系统 Python 复跑 I RESULT: PASS（44 passed 0 failed）；见 targeted/marker_fail_system_python.txt | targeted/verify_db_recovery_marker_fail_system_python.txt |
| verify_dup_cull | 4294967295 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (143.1s)，见 rerun/verify_dup_cull.txt | rerun/verify_dup_cull.txt |
| verify_b5_ui_core | 0 | PASS |  | full_regression/verify_b5_ui_core.txt |
| verify_ops_journal_recovery | 1 | BASELINE_A7_ATTENTION | A@80579cb 基线复跑同样 232 passed/2 failed（R14b 第二次恢复因 A7 attention 门禁返回 attention_pending 而非测试期望 recovery_not_converged）；非本次整合回归，原始日志 baseline_A80579cb_verify_ops_journal_recovery.txt | full_regression/baseline_A80579cb_verify_ops_journal_recovery.txt |
| verify_b3_journal_exporter | 0 | PASS |  | full_regression/verify_b3_journal_exporter.txt |
| verify_aesthetic | 0 | PASS |  | full_regression/verify_aesthetic.txt |
| verify_i18n | 0 | PASS |  | full_regression/verify_i18n.txt |
| verify_sidecar | 0 | PASS |  | full_regression/verify_sidecar.txt |
| verify_db_reconcile_journal_integrity | 0 | PASS |  | full_regression/verify_db_reconcile_journal_integrity.txt |
| verify_import_enh | 0 | PASS |  | full_regression/verify_import_enh.txt |
| verify_culling | 0 | PASS |  | full_regression/verify_culling.txt |
| verify_timeline_select | 0 | PASS |  | full_regression/verify_timeline_select.txt |
| verify_timeline_wall | 0 | PASS |  | full_regression/verify_timeline_wall.txt |
| verify_r1r2_data | 0 | PASS |  | full_regression/verify_r1r2_data.txt |
| verify_count_logic | 0 | PASS |  | full_regression/verify_count_logic.txt |
| verify_review_perf | 0 | PASS |  | full_regression/verify_review_perf.txt |
| verify_rating_writeback | 0 | PASS |  | full_regression/verify_rating_writeback.txt |
| verify_multibird | 0 | PASS |  | full_regression/verify_multibird.txt |
| verify_b5_cross | 0 | PASS |  | full_regression/verify_b5_cross.txt |
| verify_db_recovery_baseline_rebuild | 0 | PASS |  | full_regression/verify_db_recovery_baseline_rebuild.txt |
| verify_db_b1_misc | 0 | PASS |  | full_regression/verify_db_b1_misc.txt |
| verify_share_exif | 0 | PASS |  | full_regression/verify_share_exif.txt |
| verify_nav_drag | 0 | PASS |  | full_regression/verify_nav_drag.txt |
| verify_post_audit_windows | 0 | PASS |  | full_regression/verify_post_audit_windows.txt |
| verify_cull_mode | 0 | PASS |  | full_regression/verify_cull_mode.txt |
| verify_review_keys | 0 | PASS |  | full_regression/verify_review_keys.txt |
| verify_rerecog_region | 0 | PASS |  | full_regression/verify_rerecog_region.txt |
| verify_timeline_chips | 0 | PASS |  | full_regression/verify_timeline_chips.txt |
| verify_db_recovery_fk_history | 0 | PASS |  | full_regression/verify_db_recovery_fk_history.txt |
| verify_post_audit_quarantine | 0 | PASS |  | full_regression/verify_post_audit_quarantine.txt |
| verify_pinyin | 0 | PASS |  | full_regression/verify_pinyin.txt |
| verify_b4_map_002 | 0 | PASS |  | full_regression/verify_b4_map_002.txt |
| verify_b6_placeholder_smoke | 0 | PASS |  | full_regression/verify_b6_placeholder_smoke.txt |
| verify_scan_import | 0 | PASS |  | full_regression/verify_scan_import.txt |
| verify_b3_fs_005 | 0 | PASS |  | full_regression/verify_b3_fs_005.txt |
| verify_atomic_write | 0 | PASS |  | full_regression/verify_atomic_write.txt |
| verify_site_sync | 1 | BASELINE_ENV_CREDENTIALS | 干净检出无 gitignored 本地 CF 凭据模块，[8e]/[8f] 空库回落内置凭据断言失败；与上一轮基线相同 | full_regression/verify_site_sync.txt |
| verify_iucn_status | 0 | PASS |  | full_regression/verify_iucn_status.txt |
| verify_b2_map_001 | 0 | PASS |  | full_regression/verify_b2_map_001.txt |
| verify_guide | 0 | PASS |  | full_regression/verify_guide.txt |
| verify_b6_lic_001_002 | 0 | PASS |  | full_regression/verify_b6_lic_001_002.txt |
| verify_db_recovery_marker_durability | 1 | PASS_SYSTEM_PYTHON_RERUN | 系统 Python 复跑 L RESULT: PASS（16 cells 0 failed）；见 targeted/marker_durability_system_python.txt | targeted/verify_db_recovery_marker_durability_system_python.txt |
| verify_yearbook_v2 | 0 | PASS |  | full_regression/verify_yearbook_v2.txt |
| verify_temp_id_page | 0 | PASS |  | full_regression/verify_temp_id_page.txt |
| verify_site_offline | 0 | PASS |  | full_regression/verify_site_offline.txt |
| verify_data_pack | 0 | PASS |  | full_regression/verify_data_pack.txt |
| verify_year_review_tabs | 0 | PASS |  | full_regression/verify_year_review_tabs.txt |
| verify_db_startup_gate | 0 | PASS |  | full_regression/verify_db_startup_gate.txt |
| verify_export | 0 | PASS |  | full_regression/verify_export.txt |
| verify_concurrent_recog | 0 | PASS |  | full_regression/verify_concurrent_recog.txt |
| verify_sample_library | 0 | PASS |  | full_regression/verify_sample_library.txt |
| verify_burst_ops | 0 | PASS |  | full_regression/verify_burst_ops.txt |
| verify_det_recall | 0 | PASS |  | full_regression/verify_det_recall.txt |
| verify_batch_ops | 0 | PASS |  | full_regression/verify_batch_ops.txt |
| verify_crosscheck_ui | 0 | PASS |  | full_regression/verify_crosscheck_ui.txt |
| verify_round5_rename_fix | 0 | PASS |  | full_regression/verify_round5_rename_fix.txt |
| verify_dex_features | 0 | PASS |  | full_regression/verify_dex_features.txt |
| verify_b3_journal_raw_001 | 0 | PASS |  | full_regression/verify_b3_journal_raw_001.txt |
| verify_db_migration_backup_ownership | 0 | PASS |  | full_regression/verify_db_migration_backup_ownership.txt |
| verify_collections | 0 | PASS |  | full_regression/verify_collections.txt |
| verify_burst | 0 | PASS |  | full_regression/verify_burst.txt |
| verify_feedback_test3 | 0 | PASS |  | full_regression/verify_feedback_test3.txt |
| verify_b5_db_stats | 0 | PASS |  | full_regression/verify_b5_db_stats.txt |
| verify_life | 0 | PASS |  | full_regression/verify_life.txt |
| verify_share_dialog | 0 | PASS |  | full_regression/verify_share_dialog.txt |
| verify_b4_exit | 0 | PASS |  | full_regression/verify_b4_exit.txt |
| verify_home | 0 | PASS |  | full_regression/verify_home.txt |
| verify_footprint_layout | 0 | PASS |  | full_regression/verify_footprint_layout.txt |
| verify_spot_poi | 1 | BASELINE_ENV_CREDENTIALS | 干净检出无内置高德 Key 本地凭据（credentials_map_local.py 未入库），默认源断言失败；与上一轮基线相同 | full_regression/verify_spot_poi.txt |
| verify_b3_db_007 | 0 | PASS |  | full_regression/verify_b3_db_007.txt |
| verify_b5_media_exif | 0 | PASS |  | full_regression/verify_b5_media_exif.txt |
| verify_b3_fs_002_004 | 0 | PASS |  | full_regression/verify_b3_fs_002_004.txt |
| verify_b2_tag_001 | 0 | PASS |  | full_regression/verify_b2_tag_001.txt |
| verify_post_audit_xmp | 0 | PASS |  | full_regression/verify_post_audit_xmp.txt |
| verify_sp_regions | 0 | PASS |  | full_regression/verify_sp_regions.txt |
| verify_post_audit_p2 | 1 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (3.4s)，见 rerun/verify_post_audit_p2.txt | rerun/verify_post_audit_p2.txt |
| verify_zip_release | 0 | PASS |  | full_regression/verify_zip_release.txt |
| verify_post_audit_io_packaging | 0 | PASS |  | full_regression/verify_post_audit_io_packaging.txt |
| verify_b6_priv_001 | 0 | PASS |  | full_regression/verify_b6_priv_001.txt |
| verify_b6_xmp_001 | 0 | PASS |  | full_regression/verify_b6_xmp_001.txt |
| verify_b5_meta_001_wic | 0 | PASS |  | full_regression/verify_b5_meta_001_wic.txt |
| verify_usb_scenario | 2 | ENV_SKIP | 需要 G:/ 成片 U 盘现场，本机不存在 G:/成片，按既有基线退出码 2 | full_regression/verify_usb_scenario.txt |
| verify_prefs_memory | 1 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (177.1s)，见 rerun/verify_prefs_memory.txt | rerun/verify_prefs_memory.txt |
| verify_relink | 0 | PASS |  | full_regression/verify_relink.txt |
| verify_migration | 1 | BASELINE_ENV_EXIT | 业务断言 ALL PASS；进程 teardown 退出码 3221226505（历史基线环境问题），见 rerun/verify_migration.txt | rerun/verify_migration.txt |
| verify_grid_virtual | 0 | PASS |  | full_regression/verify_grid_virtual.txt |
| verify_species_map_fix | 0 | PASS |  | full_regression/verify_species_map_fix.txt |
| verify_rebox | 0 | PASS |  | full_regression/verify_rebox.txt |
| verify_b3_journal_importer | 127 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (37.9s)，见 rerun/verify_b3_journal_importer.txt | rerun/verify_b3_journal_importer.txt |
| verify_shell_state | 0 | PASS |  | full_regression/verify_shell_state.txt |
| verify_db_migration_db008 | 0 | PASS |  | full_regression/verify_db_migration_db008.txt |
| verify_db_migration_db008_schema | 0 | PASS |  | full_regression/verify_db_migration_db008_schema.txt |
| verify_file_rating | 0 | PASS |  | full_regression/verify_file_rating.txt |
| verify_best18 | 0 | PASS |  | full_regression/verify_best18.txt |
| verify_year_review | 0 | PASS |  | full_regression/verify_year_review.txt |
| verify_crosscheck_data | 0 | PASS |  | full_regression/verify_crosscheck_data.txt |
| verify_round5_export_ui | 1 | PASS_RERUN | 并行首轮失败；单独复跑 rc=0 (26.4s)，见 rerun/verify_round5_export_ui.txt | rerun/verify_round5_export_ui.txt |
| verify_notify_undo | 0 | PASS |  | full_regression/verify_notify_undo.txt |
| verify_db_reconcile_file_safety | 0 | PASS |  | full_regression/verify_db_reconcile_file_safety.txt |
| verify_video | 0 | PASS |  | full_regression/verify_video.txt |
| verify_db_recovery_tmp_ownership | 0 | PASS |  | full_regression/verify_db_recovery_tmp_ownership.txt |
| verify_timeline_ctxmenu | 0 | PASS |  | full_regression/verify_timeline_ctxmenu.txt |
| verify_offline | 0 | PASS |  | full_regression/verify_offline.txt |
| verify_timeline_cols | 1 | BASELINE_UI_OVERFLOW | 既有 900px 窗宽 6px 水平溢出基线（与上一轮基线相同，不在历史 59 项范围） | full_regression/verify_timeline_cols.txt |
| verify_yearbook_preview | 0 | PASS |  | full_regression/verify_yearbook_preview.txt |
| verify_collections_io | 0 | PASS |  | full_regression/verify_collections_io.txt |
| verify_viewer | 0 | PASS |  | full_regression/verify_viewer.txt |
| verify_import_confirm | 0 | PASS |  | full_regression/verify_import_confirm.txt |
| verify_feedback2 | 0 | PASS |  | full_regression/verify_feedback2.txt |
| verify_grid_tiers | 0 | PASS |  | full_regression/verify_grid_tiers.txt |
| verify_b2_tax_001 | 0 | PASS |  | full_regression/verify_b2_tax_001.txt |
| verify_ops_journal_writer | 0 | PASS |  | full_regression/verify_ops_journal_writer.txt |
| verify_post_audit_sidecar | 0 | PASS |  | full_regression/verify_post_audit_sidecar.txt |
| verify_iucn_optional | 0 | PASS |  | full_regression/verify_iucn_optional.txt |
| verify_b3_imp_003 | 0 | PASS |  | full_regression/verify_b3_imp_003.txt |
| verify_b2_share_001 | 0 | PASS |  | full_regression/verify_b2_share_001.txt |
| verify_final_acceptance_fixes | 0 | PASS |  | full_regression/verify_final_acceptance_fixes.txt |
| verify_db_reconcile_audit | 0 | PASS |  | full_regression/verify_db_reconcile_audit.txt |
| verify_b6_config_sec | 0 | PASS |  | full_regression/verify_b6_config_sec.txt |
| verify_b6_pkg_001 | 0 | PASS |  | full_regression/verify_b6_pkg_001.txt |
| verify_site_settings | 0 | PASS |  | full_regression/verify_site_settings.txt |
| verify_b6_pack_001_002 | 0 | PASS |  | full_regression/verify_b6_pack_001_002.txt |
| verify_b2_cull_001 | 0 | PASS |  | full_regression/verify_b2_cull_001.txt |
| verify_b6_zip_e2e | - | PASS_SEPARATE | 需 --zip/--dist 参数；已单独运行干净解压 E2E：ALL PASS（raw/verify_b6_zip_e2e_release_zip.txt） | raw/verify_b6_zip_e2e_release_zip.txt |
| verify_post_audit_rc_e2e | - | PASS_SEPARATE | 需 --dist/--json-out 参数；已单独运行干净部署/真实模型 E2E：23/23 PASS（raw/rc_e2e_console.txt） | raw/rc_e2e_console.txt |
| verify_b5_ui_shots | - | SKIPPED_GENERATOR | 截图生成器，非断言测试 |  |
| verify_b6_ui_shots | - | SKIPPED_GENERATOR | 截图生成器，非断言测试 |  |
| verify_tree_nav | - | SKIPPED_MANUAL | 需要真实 data/_lag_lib 副本并手动交互（既有手工诊断脚本） |  |
