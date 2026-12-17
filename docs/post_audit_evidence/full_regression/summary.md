# Post-audit 全量回归摘要

- 时间：2026-12-17 12:47:10
- 脚本数：159；PASS 150；FAIL 6；TIMEOUT 0；ERROR 0；SKIPPED 3

| 脚本 | 结果 | 退出码 | 用时(s) | 末行摘要 |
|---|---|---|---|---|
| verify_aesthetic.py | PASS | 0 | 31.24 | ALL PASS |
| verify_app_update.py | PASS | 0 | 8.14 | ALL PASS |
| verify_atomic_write.py | PASS | 0 | 1.57 | ATOMIC_WRITE RESULT: PASS |
| verify_auto_cull.py | PASS | 0 | 41.39 | ALL PASS |
| verify_b2_ai_001.py | PASS | 0 | 2.25 | AI_001 RESULT: PASS |
| verify_b2_cull_001.py | PASS | 0 | 0.16 | CULL_001 RESULT: PASS |
| verify_b2_fs_001.py | PASS | 0 | 3.3 | FS_001 RESULT: PASS |
| verify_b2_map_001.py | PASS | 0 | 0.65 | MAP_001 RESULT: PASS |
| verify_b2_share_001.py | PASS | 0 | 2.46 | SHARE_001 RESULT: PASS |
| verify_b2_tag_001.py | PASS | 0 | 2.72 | TAG_001 RESULT: PASS |
| verify_b2_tax_001.py | PASS | 0 | 5.47 | TAX_001 RESULT: PASS |
| verify_b3_db_007.py | PASS | 0 | 5.07 | DB_007 RESULT: PASS |
| verify_b3_fs_002_004.py | PASS | 0 | 4.4 | FS_002_004 RESULT: PASS |
| verify_b3_fs_003.py | PASS | 0 | 2.39 | FS_003 RESULT: PASS |
| verify_b3_fs_005.py | PASS | 0 | 2.19 | FS_005 RESULT: PASS |
| verify_b3_imp_003.py | PASS | 0 | 2.58 | IMP_003 RESULT: PASS |
| verify_b3_journal_exporter.py | PASS | 0 | 36.91 | B3_JOURNAL_EXPORTER RESULT: PASS |
| verify_b3_journal_importer.py | PASS | 0 | 43.0 | B3_JOURNAL_IMPORTER RESULT: PASS |
| verify_b3_journal_raw_001.py | PASS | 0 | 13.35 | B3_JOURNAL_RAW_001 RESULT: PASS |
| verify_b3_queue_001.py | PASS | 0 | 2.51 | QUEUE_001 RESULT: PASS |
| verify_b4_async_001.py | PASS | 0 | 10.57 | ASYNC_001 RESULT: PASS |
| verify_b4_exit.py | PASS | 0 | 7.23 | EXIT RESULT: PASS |
| verify_b4_map_002.py | PASS | 0 | 2.82 | MAP_002 RESULT: PASS |
| verify_b5_cross.py | PASS | 0 | 11.57 | B5_CROSS RESULT: PASS |
| verify_b5_db_stats.py | PASS | 0 | 8.53 | B5_DB_STATS RESULT: PASS |
| verify_b5_media_exif.py | PASS | 0 | 4.72 | B5_MEDIA_EXIF RESULT: PASS |
| verify_b5_meta_001_wic.py | PASS | 0 | 0.43 | B5_META_WIC RESULT: PASS |
| verify_b5_ui_core.py | PASS | 0 | 63.25 | B5_UI_CORE RESULT: PASS |
| verify_b5_ui_shots.py | SKIPPED | None | 0 | SCREENSHOT_GENERATOR (screenshots generated separately) |
| verify_b6_ci.py | PASS | 0 | 0.21 | ALL PASS |
| verify_b6_config_sec.py | PASS | 0 | 1.52 | ALL PASS |
| verify_b6_db_005.py | PASS | 0 | 15.42 | ALL PASS |
| verify_b6_lic_001_002.py | PASS | 0 | 0.22 | ALL PASS |
| verify_b6_pack_001_002.py | PASS | 0 | 0.47 | ALL PASS |
| verify_b6_pkg_001.py | PASS | 0 | 0.85 | ALL PASS |
| verify_b6_placeholder_smoke.py | PASS | 0 | 2.48 | ALL PASS |
| verify_b6_priv_001.py | PASS | 0 | 0.81 | ALL PASS |
| verify_b6_ui_shots.py | SKIPPED | None | 0 | SCREENSHOT_GENERATOR (screenshots generated separately) |
| verify_b6_xmp_001.py | PASS | 0 | 0.73 | ALL PASS |
| verify_b6_zip_e2e.py | FAIL | 1 | 42.22 | FAILED |
| verify_batch_ops.py | PASS | 0 | 15.29 | BATCH_OPS ALL GREEN |
| verify_batch_share.py | PASS | 0 | 12.96 | ALL PASS |
| verify_best18.py | PASS | 0 | 15.94 | ALL PASS |
| verify_burst.py | PASS | 0 | 11.28 | ALL PASS |
| verify_burst_ops.py | PASS | 0 | 16.16 | ALL PASS |
| verify_collections.py | PASS | 0 | 11.58 | ALL PASS |
| verify_collections_io.py | PASS | 0 | 7.61 | ALL PASS |
| verify_concurrent_recog.py | PASS | 0 | 20.84 | ALL PASS |
| verify_count_logic.py | PASS | 0 | 14.26 | ALL PASS |
| verify_cull_mode.py | PASS | 0 | 7.01 | ALL PASS |
| verify_culling.py | PASS | 0 | 16.1 | ALL PASS |
| verify_culling_fix.py | PASS | 0 | 12.01 | ALL PASS |
| verify_data_pack.py | PASS | 0 | 37.31 | ALL PASS |
| verify_day_card.py | PASS | 0 | 19.75 | ALL PASS |
| verify_db_b1_misc.py | PASS | 0 | 9.36 | MISC RESULT: PASS |
| verify_db_migration_backup_ownership.py | PASS | 0 | 12.54 | BACKUP_OWNERSHIP RESULT: PASS |
| verify_db_migration_db008.py | PASS | 0 | 22.28 | MIGRATION_DB008 RESULT: PASS |
| verify_db_migration_db008_schema.py | PASS | 0 | 19.96 | DB008_SCHEMA RESULT: PASS |
| verify_db_reconcile_audit.py | PASS | 0 | 1.66 | RECONCILE_AUDIT RESULT: PASS |
| verify_db_reconcile_convergence.py | PASS | 0 | 5.99 | CONVERGENCE RESULT: PASS |
| verify_db_reconcile_file_safety.py | PASS | 0 | 13.53 | FILE_SAFETY RESULT: PASS |
| verify_db_reconcile_journal_integrity.py | PASS | 0 | 20.21 | JOURNAL_INTEGRITY RESULT: PASS |
| verify_db_recovery_baseline_rebuild.py | PASS | 0 | 10.82 | N RESULT: PASS |
| verify_db_recovery_crash.py | PASS | 0 | 29.58 | G RESULT: PASS |
| verify_db_recovery_fk_history.py | PASS | 0 | 5.1 | K RESULT: PASS |
| verify_db_recovery_marker_durability.py | PASS | 0 | 244.36 | L RESULT: PASS |
| verify_db_recovery_marker_fail.py | PASS | 0 | 294.11 | I RESULT: PASS |
| verify_db_recovery_partial_archive.py | PASS | 0 | 5.13 | H RESULT: PASS |
| verify_db_recovery_tmp_ownership.py | PASS | 0 | 11.67 | M RESULT: PASS |
| verify_db_startup_backup.py | PASS | 0 | 3.31 | STARTUP_BACKUP RESULT: PASS |
| verify_db_startup_gate.py | PASS | 0 | 29.03 | STARTUP RESULT: PASS |
| verify_det_recall.py | PASS | 0 | 15.57 | ALL PASS |
| verify_dex_features.py | PASS | 0 | 13.6 | ALL PASS |
| verify_distribution_map.py | PASS | 0 | 54.76 | ALL PASS |
| verify_dml_fix.py | PASS | 0 | 16.01 | ALL PASS |
| verify_dup_cull.py | PASS | 0 | 125.79 | ALL PASS |
| verify_export.py | PASS | 0 | 22.63 | ALL PASS |
| verify_feedback2.py | PASS | 0 | 6.37 | ALL PASS |
| verify_feedback_test3.py | PASS | 0 | 10.31 | FEEDBACK_TEST3 ALL PASS |
| verify_file_rating.py | PASS | 0 | 18.22 | ALL PASS |
| verify_final_acceptance_fixes.py | PASS | 0 | 2.22 | EXIT_CODE= 0 |
| verify_footprint_layout.py | PASS | 0 | 6.15 | ALL PASS |
| verify_grid_tiers.py | PASS | 0 | 5.65 | ALL PASS |
| verify_grid_virtual.py | PASS | 0 | 55.3 | ALL PASS |
| verify_guide.py | PASS | 0 | 0.23 | ALL PASS |
| verify_home.py | PASS | 0 | 6.47 | ALL PASS |
| verify_i18n.py | PASS | 0 | 28.33 | Release of profile requested but WebEnginePage still not deleted. Expect troubles ! |
| verify_import_confirm.py | PASS | 0 | 6.65 | ALL PASS |
| verify_import_enh.py | PASS | 0 | 18.66 | ALL PASS |
| verify_iucn_optional.py | PASS | 0 | 3.08 | ALL PASS |
| verify_iucn_status.py | PASS | 0 | 1.16 | ALL PASS |
| verify_life.py | PASS | 0 | 7.98 | ALL PASS |
| verify_marks_value.py | PASS | 0 | 21.78 | ALL PASS |
| verify_migration.py | FAIL | 3221226505 | 109.14 | ALL PASS |
| verify_multibird.py | PASS | 0 | 12.33 | ALL PASS |
| verify_nav_drag.py | PASS | 0 | 7.92 | ALL PASS |
| verify_notify_undo.py | PASS | 0 | 13.61 | ALL PASS |
| verify_offline.py | PASS | 0 | 10.46 | ALL PASS |
| verify_ops_journal_recovery.py | PASS | 0 | 42.66 | OPS_JOURNAL_RECOVERY RESULT: PASS |
| verify_ops_journal_writer.py | PASS | 0 | 4.53 | OPS_JOURNAL_WRITER RESULT: PASS |
| verify_perf.py | PASS | 0 | 447.86 | ALL PASS |
| verify_pinyin.py | PASS | 0 | 4.26 | ALL PASS |
| verify_post_audit_data_pack.py | PASS | 0 | 1.24 | P1_DATA_PACK RESULT: PASS |
| verify_post_audit_io_packaging.py | PASS | 0 | 1.56 | P1_IO_PACKAGING RESULT: PASS |
| verify_post_audit_p0.py | PASS | 0 | 1.76 | P0_SITE_SAFETY RESULT: PASS |
| verify_post_audit_p2.py | PASS | 0 | 2.12 | P2_RESULT: PASS |
| verify_post_audit_quarantine.py | PASS | 0 | 4.77 | P1_QUARANTINE RESULT: PASS |
| verify_post_audit_sidecar.py | PASS | 0 | 3.62 | P1_SIDECAR RESULT: PASS |
| verify_post_audit_windows.py | PASS | 0 | 7.51 | P1_WINDOWS RESULT: PASS |
| verify_post_audit_xmp.py | PASS | 0 | 2.47 | P1_XMP RESULT: PASS |
| verify_prefs_memory.py | PASS | 0 | 172.84 | ALL PASS |
| verify_public_docs.py | PASS | 0 | 0.3 | ALL PASS |
| verify_rarity_pct.py | PASS | 0 | 0.73 | ALL PASS |
| verify_rarity_score.py | PASS | 0 | 5.85 | ALL PASS |
| verify_rating_writeback.py | PASS | 0 | 13.12 | ALL PASS |
| verify_rebox.py | PASS | 0 | 35.5 | ALL PASS |
| verify_release_licenses.py | PASS | 0 | 1.03 | ALL PASS |
| verify_relink.py | PASS | 0 | 165.51 | species filled: 11171 |
| verify_rerecog_region.py | PASS | 0 | 6.18 | ALL PASS |
| verify_review_keys.py | PASS | 0 | 6.57 | ALL PASS |
| verify_review_perf.py | PASS | 0 | 13.6 | ALL PASS |
| verify_sample_library.py | PASS | 0 | 19.15 | ALL PASS |
| verify_scan_import.py | PASS | 0 | 2.39 | ALL PASS |
| verify_scroll_restore.py | PASS | 0 | 13.54 | ALL PASS |
| verify_share_dialog.py | PASS | 0 | 7.91 | ALL PASS |
| verify_share_exif.py | PASS | 0 | 8.24 | ALL PASS |
| verify_share_layout.py | PASS | 0 | 5.03 | ===== SHARE_LAYOUT: PASS=42 FAIL=0 ===== |
| verify_sharecard_dpi.py | PASS | 0 | 7.18 | ===== 结论: 全过 PASS ===== |
| verify_shell_state.py | PASS | 0 | 26.83 | ALL PASS |
| verify_sidecar.py | PASS | 0 | 22.5 | ALL PASS |
| verify_site_offline.py | PASS | 0 | 44.1 | Release of profile requested but WebEnginePage still not deleted. Expect troubles ! |
| verify_site_settings.py | PASS | 0 | 0.69 | ALL PASS |
| verify_site_sync.py | FAIL | 1 | 1.29 | FAIL 2: ['[8e] 空库回落内置Account', '[8f] 空库回落内置Token'] |
| verify_sp_regions.py | PASS | 0 | 2.37 | ALL PASS |
| verify_species_map_fix.py | PASS | 0 | 39.08 | ALL PASS |
| verify_spot_detail.py | PASS | 0 | 6.51 | SPOT_DETAIL ALL GREEN |
| verify_spot_poi.py | FAIL | 1 | 5.82 | FAILED |
| verify_spot_segments.py | PASS | 0 | 35.49 | ALL PASS |
| verify_static_site.py | PASS | 0 | 25.93 | ALL PASS |
| verify_temp_id.py | PASS | 0 | 16.38 | ALL PASS |
| verify_temp_id_page.py | PASS | 0 | 93.68 | ALL PASS |
| verify_timeline_chips.py | PASS | 0 | 5.74 | ALL PASS |
| verify_timeline_cols.py | FAIL | 1 | 9.17 | FAILED |
| verify_timeline_ctxmenu.py | PASS | 0 | 11.51 | ALL PASS |
| verify_timeline_reorg.py | PASS | 0 | 11.52 | ALL PASS |
| verify_timeline_select.py | PASS | 0 | 15.43 | ALL PASS |
| verify_timeline_wall.py | PASS | 0 | 15.29 | ALL PASS |
| verify_tree_nav.py | SKIPPED | None | 0 | MANUAL_DIAGNOSTIC (requires real data/_lag_lib copy; manual app.exec) |
| verify_usb_scenario.py | FAIL | 2 | 0.2 | U盘不在(G:/成片不存在), 退出 |
| verify_video.py | PASS | 0 | 12.78 | ALL PASS |
| verify_viewer.py | PASS | 0 | 6.69 | ALL PASS |
| verify_window_management.py | PASS | 0 | 7.84 | EXIT_CODE= 0 |
| verify_xmp.py | PASS | 0 | 9.23 | ALL PASS |
| verify_year_review.py | PASS | 0 | 15.35 | ALL PASS |
| verify_year_review_tabs.py | PASS | 0 | 32.53 | ALL PASS |
| verify_yearbook.py | PASS | 0 | 13.98 | ALL PASS |
| verify_yearbook_preview.py | PASS | 0 | 7.98 | ALL PASS |
| verify_yearbook_v2.py | PASS | 0 | 136.39 | ALL PASS |
| verify_zip_release.py | PASS | 0 | 1.58 | ALL PASS |
