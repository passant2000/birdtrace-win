# B5 状态、统计与显示层实施报告

- 日期：2026-12-16
- 分支/基线：`task-b5`（基线 `f28c759`，含 B1/B2/B3 非日志修改）
- 范围：BT-CULL-002、BT-REV-001、BT-SP-001、BT-SP-002、BT-LIFE-STAT-001、BT-VIEW-001、BT-CMP-001、BT-CMP-002、BT-TL-001、BT-SELECT-001、BT-MAP-003、BT-PRIV-002、BT-TAG-002、BT-BURST-001、BT-MED-001、BT-MED-002、BT-META-001（17 项；BT-MAP-002 归 B4，本批未改 `app/ui/map_page.py`，也未改 `app/db.py::update_spot`）。
- 约束：未修改主工作树 `D:/tmp2/birdtrace-win`；未合并/推送；测试使用独立临时目录/合成库，未操作真实图库；保留 B2 的 SHARE-001/AI-001/FS-001/TAX-001/MAP-001/TAG-001 与 B3 的 DB-007 persistent dirty/FS-003 等既有行为。
- 状态：**17 项已实施，B5 专项与跨模块联合测试通过，所选受影响回归通过；未验证/遗留事项见 §5，待独立复核前不宣称问题全部最终关闭。**

## 1. 逐项修改记录

| 编号 | 修改内容 | 修改文件/函数 | 验证 |
|---|---|---|---|
| BT-CULL-002 | 评分前先 `ImageOps.exif_transpose` 再转 RGB/resize；仅评分入口，不改查看器方向策略与模型口径 | `app/ai/aesthetic.py` `AestheticScorer.score_file` | `verify_b5_media_exif` CULL-002（旋转图/带 Orientation 图评分一致、无 Orientation 不变、坏图 None）；`verify_rating_writeback`/`verify_file_rating` 回归 |
| BT-REV-001 | 新增数据库批量原子方法：校验全部 ID/鸟种/无既有记录→单事务插入+清 cand_json+同事务 `_mark_dirty_tx`→异常整批回滚；新增 `remove_manual_records` 单步撤销（仅 manual）；UI 显示成功/失败明细并保留单步撤销（整批一步） | `app/db.py` `add_manual_records`、`remove_manual_records`；`app/ui/species_page.py` `_batch_annotate`、`_undo_last_annotate` | `verify_b5_db_stats`（成功/重复/未知代码/空批/第5张触发器失败回滚/dirty 同事务回滚/Sidecar 覆盖/撤销）；`verify_b5_ui_core`（UI 成功/失败明细、数据库错误明细、单步撤销）；`verify_batch_ops`、`verify_b3_db_007` |
| BT-SP-001 | 鸟种页 `_data_sig` 纳入 `COUNT(DISTINCT eff_code)` 与 `confirmed_code` 变化摘要（仅扫描确认行）；改判/确认/清空确认后签名变化，无变化仍跳过重建 | `app/ui/species_page.py` `_data_sig` | `verify_b5_ui_core` SP-001（改判/清理签名变化、列表由 2 种刷新为 1 种、无变化跳过）；`verify_b5_cross` |
| BT-SP-002 | `lifers` 排序 `first_at ASC, s.code ASC`；代表首见照片子查询 `taken_at, photo_id, record_id`；`species_overview` 排序与封面子查询同确定性 tie-breaker | `app/db.py` `lifers`、`species_overview` | `verify_b5_db_stats` SP-002（多次查询/重启一致、同时间编号按 code、代表照片/封面稳定、评星优先不变）；`verify_b5_cross` |
| BT-LIFE-STAT-001 | 生涯之最「拍摄最多」由 `COUNT(*)` 改为 `COUNT(DISTINCT v.photo_id)`；拒绝片不从统计扣除口径保持；附加确定 tie-breaker | `app/ui/life_page.py` `_life_best` | `verify_b5_ui_core`（同照片同种多记录计 1、拒绝片仍计、旧 COUNT(*)=4 vs 新=3）；`verify_b5_cross` |
| BT-VIEW-001 | 查看器候选下拉框始终包含当前 `eff_code`：不在 top5 时追加并选中当前种（带 ✓），top5 为空兜底也用 `eff_code`；打开不改库，用户主动切换才写确认 | `app/ui/viewer.py` `_render_records` | `verify_b5_ui_core` VIEW-001（确认种不在 top5/在 top5/空 top5、主动选择写库、打开不改库）；`verify_rating_writeback` |
| BT-CMP-001 | 打星/改选片后按当前模式重算 `_recommend`，更新 ranked/rec_state；保持 A 格游标与 B 格当前照片（仍在推荐内则跟随新排名，否则钳制） | `app/ui/compare_dialog.py` `_refresh_ranking`、`_rate`、`_pick` | `verify_b5_ui_core` CMP-001（5★升第一/拒绝末位/保持 B 格/宽松 top3 稳定）；`verify_marks_value`、`verify_culling` |
| BT-CMP-002 | 对比模式每格加载前判定路径状态（离线/缺失）并检查解码结果；离线/缺失/损坏显示明确占位文案（与 MED-001 共用 helper），清空旧图、不崩溃、可继续评分/选片 | `app/ui/compare_dialog.py` `_show_side`、`_render`；`app/ui/viewer.py` `media_problem_text`、`unreadable_image_text` | `verify_b5_ui_core` CMP-002（离线/缺失/损坏占位、切回正常恢复、损坏帧可打星）；`verify_b5_cross` |
| BT-TL-001 | 时间线 `_data_sig` 增加 `photo_tags`/`collection_photos`（计数+求和校验和）以及 tags/collections 计数；另纳入确认/生效种摘要（与 SP-001 同源，确保改判后时间线主鸟种/胶囊失效） | `app/ui/timeline/__init__.py` `_data_sig` | `verify_b5_ui_core` TL-001（标签/作品集增删签名变化、筛选刷新、无变化稳定、耗时 0.06ms）；`verify_b5_cross`；`verify_timeline_*` 回归 |
| BT-SELECT-001 | 刷新与批量操作前按 photos 表清理失效选择 ID；跨筛选隐藏但有效的选择保留并提示「隐藏项 N 张」；批量操作前再过滤失效 ID，提示隐藏项范围；过片/分享/打标/移除等均走有效 ID | `app/ui/timeline/__init__.py` `refresh`；`app/ui/timeline/select_bar.py` `_prune_selected/_valid_selected_ids/_hidden_selected_count/_batch_scope_note`、`_sync_sel_ui`、`_build_sel_bar` 及各批量入口 | `verify_b5_ui_core` SELECT-001（移除后清失效、计数正确、失效 ID 不进批量、隐藏保留提示、隐藏参与过片、清筛选提示消失）；`verify_timeline_select`；`verify_batch_ops` |
| BT-MAP-003 | GPS 校验：DMS 三元组/有限值/分秒 [0,60)/度非负；纬度 [-90,90]、经度 [-180,180]；Ref 仅 N/S、E/W（合法大小写/bytes 兼容，缺失默认正向）；非法返回 `(None,None)` 且不影响其他 EXIF | `app/exif.py` `_gps_dms_to_deg`、`_gps_ref`、`_gps_to_degrees` | `verify_b5_media_exif` MAP-003（边界/越界/分秒=60/负分/错误 Ref/NaN/Inf/分母0/缺失；真实 JPEG read_exif 合法保持与越界忽略）；`verify_rating_writeback` |
| BT-PRIV-002 | 分享卡默认地点仅到城市/地区级，不含精确鸟点；新增「显示精确鸟点」开关（默认关，有鸟点才可用），开启/关闭自动追加/去除鸟点同时保留用户手改；`photo_detail` 带出 `spot_city`；SHARE-001 署名逻辑保持不变 | `app/ui/share_dialog.py` `_default_place`、`_place_spot_name`、`_on_place_spot_toggled`、`_on_place_text_changed`；`app/db.py` `photo_detail` | `verify_b5_ui_core` PRIV-002（默认城市级、手动开启/关闭、手改保留、无城市无鸟点边界、SHARE-001 回归）；`verify_share_dialog`、`verify_share_exif`、`verify_b2_share_001` |
| BT-TAG-002 | 新建标签/作品集改为对话框暂存，仅保存时统一创建并关联；取消/取消勾选不落库；重名勾选已有/暂存项；保存失败清理本次新建作品集并保留对话框；`photo_tags_set`/`collection_set_photos` 异常回滚 | `app/ui/tag_pick_dialog.py` 全类；`app/db.py` `photo_tags_set`、`collection_set_photos` | `verify_b5_ui_core` TAG-002（暂存/取消不落库/重名/保存关联/取消勾选/失败清理）；`verify_culling`、`verify_collections` |
| BT-BURST-001 | 手动合并相邻帧按 EXIF 拍摄时间过滤：仅并入与当前组时间链相邻（≤2s 链式）、同鸟种、未锁定、同日期的帧；跨日期/远时间/无时间过滤并提示；不改自动分组/人工锁语义 | `app/ui/burst_actions.py` `_merge_adjacent` | `verify_b5_ui_core` BURST-001（≤2s 链并入、远时间/异种/锁定/无 EXIF/跨日期不并入、确认数量 2、提示）；`verify_burst`、`verify_burst_ops` |
| BT-MED-001 | 查看器原图存在但无法解码时清空旧图并显示明确解码失败说明（含路径/可能原因），与离线/缺失提示区分；切换照片清除占位、导航/缩放保持可用 | `app/ui/viewer.py` `ZoomableView.set_image`（返回 bool）、`_load`、`unreadable_image_text` | `verify_b5_ui_core` MED-001（正常/损坏/缺失/离线切换、占位显隐、导航、库数据不受影响）；`verify_b5_cross`；`verify_offline` |
| BT-MED-002 | 缩略图缓存校验可解码；`cached_thumbnail` 不返回损坏缓存；损坏目标/更大缓存跳过并清理（仅自有缓存，不删原图）；缓存不可用回退原图重建；原子替换；新增 `ensure_thumbnail_status` 明确状态；`ensure_thumbnail` 保持兼容 | `app/media.py` `_is_decodable`、`cached_thumbnail`、`_cached_usable`、`_cached_candidates`、`ensure_thumbnail_status`、`ensure_thumbnail` | `verify_b5_media_exif` MED-002（目标损坏自愈、更大缓存损坏回退原图、全部缓存损坏、原图损坏/缺失状态、写失败状态、不删原图、无 tmp 残留）；`verify_b5_cross`、`verify_video`、`verify_grid_virtual` |
| BT-META-001 | `_rating_from_sources` 区分 XMP Rating 缺失与显式值：显式 1~5 取值，0/-1/拒绝旗标/乱码/越界返回 0 不再回落 EXIF/Percent；仅字段缺失/空白才按原优先级回落 EXIF→Percent；扩展 `verify_file_rating` 冲突用例 | `app/exif.py` `_rating_from_sources`；`tools/verify_file_rating.py` | `verify_file_rating`（新增冲突矩阵全部通过）、`verify_b5_meta_001_wic`（Windows WIC SimpleRating 与 BirdTrace 一致）、`verify_b5_media_exif`、`verify_rating_writeback` |

## 2. 跨模块联合验证

`tools/verify_b5_cross.py`（真窗口平台）全部通过（24 checks）：

- **SP-002 × LIFE-STAT-001**：同首见时间多物种 lifers/species_overview 排序稳定且一致；生涯之最 DISTINCT photo 计数正确、旧 COUNT(*) 不会多计。
- **SP-001 × TL-001**：一次人工改判同时使鸟种页与时间线签名失效，两页刷新后展示生效种 KB；标签关系变化只使时间线签名失效、不误触发鸟种页重建。
- **MED-001 × MED-002 × CMP-002**：损坏缩略图缓存自愈；受损原图缩略图返回 `source_unreadable` 且不改原图；查看器与对比对话框同口径显示解码失败占位；缺失/离线对比占位；正常图恢复显示。

## 3. 测试执行记录（实际命令、退出码、原始输出）

统一解释器：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6，真实窗口平台，未设全局 `QT_QPA_PLATFORM=offscreen`）。所有原始输出（含 COMMAND/PASS/FAIL/SUMMARY/RESULT/EXIT_CODE）在 `docs/impl_41/B5/raw/`。

### 3.1 B5 专项 / 跨模块 / 静态

| 脚本 | 命令（省略解释器前缀） | 退出码 | 结果 | raw |
|---|---|---:|---|---|
| `verify_b5_media_exif.py` | `-X utf8 tools/verify_b5_media_exif.py D:/tmp2/_b5_verify_run/final/media_exif` | 0 | PASS（覆盖 CULL-002/MAP-003/META-001/MED-002） | `raw/verify_b5_media_exif.txt` |
| `verify_b5_db_stats.py` | `-X utf8 tools/verify_b5_db_stats.py D:/tmp2/_b5_verify_run/final/db_stats` | 0 | PASS（REV-001 DB 事务/回滚/dirty/撤销 + SP-002） | `raw/verify_b5_db_stats.txt` |
| `verify_b5_ui_core.py` | `-X utf8 tools/verify_b5_ui_core.py D:/tmp2/_b5_verify_run/final/ui_core` | 0 | PASS（111 checks：REV-001 UI/SP-001/VIEW-001/CMP-001/002/TL-001/SELECT-001/PRIV-002/TAG-002/BURST-001/MED-001/LIFE-STAT-001） | `raw/verify_b5_ui_core.txt` |
| `verify_b5_cross.py` | `-X utf8 tools/verify_b5_cross.py D:/tmp2/_b5_verify_run/final/cross` | 0 | PASS（24 checks：三组联合） | `raw/verify_b5_cross.txt` |
| `verify_b5_meta_001_wic.py` | `-X utf8 tools/verify_b5_meta_001_wic.py D:/tmp2/_b5_verify_run/final/wic` | 0 | PASS（Windows WIC 实测 6 组冲突样本） | `raw/verify_b5_meta_001_wic.txt` |
| `verify_b5_ui_shots.py` | `-X utf8 tools/verify_b5_ui_shots.py --out docs/impl_41/B5/shots --before-root D:/tmp2/_b5_before_src` | 0 | 8 个 worker 全部 captured/failed=0，共 132 张 | `raw/verify_b5_ui_shots.txt` |
| `check_undef_names.py` | `tools/check_undef_names.py` | 0 | `UNDEF_CANDIDATES=0 FILES=114` | `raw/check_undef_names.txt` |
| `check_dead_code.py` | `tools/check_dead_code.py` | 0 | `DEAD_BLOCKS=0 FILES=315` | `raw/check_dead_code.txt` |
| `check_i18n_static.py` | `tools/check_i18n_static.py` | 1 | **预存在**：98 处均在 B1/B3 基线文件（`db_recovery.py`/`db_reconcile.py`/`db_safety.py`/`main.py`）；B5 修改文件 0 条；基线副本同样为 98 处 | `raw/check_i18n_static.txt` |

### 3.2 受影响/直接依赖回归（按 §5.7 分层选跑，不跑完整 113）

| 脚本 | 退出码 | 结果/备注 | raw |
|---|---:|---|---|
| `verify_file_rating.py`（已扩展 META-001 冲突用例） | 0 | ALL PASS | `raw/verify_file_rating.txt` |
| `verify_rating_writeback.py` | 0 | ALL PASS（含 WIC 分级） | `raw/verify_rating_writeback.txt` |
| `verify_auto_cull.py` | 0 | ALL PASS（含 9 张真窗口截图） | `raw/verify_auto_cull.txt` |
| `verify_share_dialog.py` | 0 | ALL PASS（PRIV-002 新增开关后重跑） | `raw/verify_share_dialog.txt` |
| `verify_share_exif.py` | 0 | ALL PASS | `raw/verify_share_exif.txt` |
| `verify_b2_share_001.py` | 0 | PASS | `raw/verify_b2_share_001.txt` |
| `verify_b2_ai_001.py` | 0 | PASS | `raw/verify_b2_ai_001.txt` |
| `verify_b2_fs_001.py` | 0 | PASS | `raw/verify_b2_fs_001.txt` |
| `verify_b2_tax_001.py` | 0 | PASS | `raw/verify_b2_tax_001.txt` |
| `verify_b2_tag_001.py` | 0 | PASS | `raw/verify_b2_tag_001.txt` |
| `verify_b3_db_007.py` | 0 | PASS（`_mark_dirty_tx` 审计通过） | `raw/verify_b3_db_007.txt` |
| `verify_sidecar.py` | 0 | ALL PASS | `raw/verify_sidecar.txt` |
| `verify_collections.py` | 0 | ALL PASS | `raw/verify_collections.txt` |
| `verify_culling.py` | 0 | ALL PASS（含对比/标签/分享/批量） | `raw/verify_culling.txt` |
| `verify_marks_value.py` | 0 | ALL PASS（107 断言，含组内对比排序） | `raw/verify_marks_value.txt` |
| `verify_batch_ops.py` | 0 | ALL GREEN（含未识别批量标注） | `raw/verify_batch_ops.txt` |
| `verify_offline.py` | 0 | ALL PASS | `raw/verify_offline.txt` |
| `verify_video.py` | 0 | ALL PASS（cached_thumbnail 路径） | `raw/verify_video.txt` |
| `verify_burst.py` | 0 | ALL PASS | `raw/verify_burst.txt` |
| `verify_burst_ops.py` | 0 | ALL PASS | `raw/verify_burst_ops.txt` |
| `verify_timeline_select.py` | 0 | ALL PASS | `raw/verify_timeline_select.txt` |
| `verify_timeline_chips.py` | 0 | ALL PASS | `raw/verify_timeline_chips.txt` |
| `verify_timeline_wall.py` | 0 | ALL PASS | `raw/verify_timeline_wall.txt` |
| `verify_grid_virtual.py` | 0 | ALL PASS（首次运行偶发文件恢复扫描时序失败，复跑全过，见 §5） | `raw/verify_grid_virtual.txt` |
| `verify_timeline_reorg.py` | 1 | 功能断言 45/45 通过；唯一失败为子进程 `check_i18n_static` 预存在 98 条（非 B5 文件） | `raw/verify_timeline_reorg.txt` |
| `verify_timeline_ctxmenu.py` | 1 | 功能断言 31/31 通过；唯一失败同上 i18n 静态检查 | `raw/verify_timeline_ctxmenu.txt` |
| `verify_culling_fix.py` | 1 | 功能断言 28/28 通过；唯一失败同上 i18n 静态检查 | `raw/verify_culling_fix.txt` |
| `verify_timeline_cols.py` | 1 | 预存在/环境：窗宽 900 行横滚 max=47（基线 `f28c759` 副本复跑同输出同样失败） | `raw/verify_timeline_cols.txt` |

### 3.3 环境缺少夹具导致未能执行到断言的脚本（如实列出，不计通过）

| 脚本 | 退出码 | 原因 | raw |
|---|---:|---|---|
| `verify_life.py` | 1 | 缺 `assets/data/geo_prior.sqlite`，在罕见度之王 `get_hint()` 处失败；此前生涯页 UI 断言均通过 | `raw/verify_life.txt` |
| `verify_multibird.py` | 1 | 同上缺 `geo_prior.sqlite` | `raw/verify_multibird.txt` |
| `verify_species_map_fix.py` | 1 | 同上缺 `geo_prior.sqlite`（缩略图相关行为另由 `verify_b5_media_exif`/`verify_b5_cross`/`verify_video` 覆盖） | `raw/verify_species_map_fix.txt` |
| `verify_aesthetic.py` | 1 | 第 [1] 段评分器样本通过；第 [2] 段 `RecognitionPipeline` 因缺 `geo_prior.sqlite` 失败 | `raw/verify_aesthetic.txt` |
| `verify_viewer.py` | 1 | 缺 `data/demo_lib` 夹具（基线工作树未预置）；查看器行为由 `verify_b5_ui_core`/`verify_b5_cross` 详细覆盖 | `raw/verify_viewer.txt` |

## 4. 真窗口截图

- 目录：`docs/impl_41/B5/shots/`，共 **132 张**。
- 矩阵：`after`（当前工作树）与 `before`（`f28c759` 基线 app 副本，`D:/tmp2/_b5_before_src`）× 主题 `light`/`dark` × 缩放 `1.0`/`1.5`（4 × 2 = 8 个独立子进程；`QT_SCALE_FACTOR` 在 QApplication 前生效；不设 offscreen）。
- 场景与改前/改后要点：
  - `species_sp001_*`：改判后改前仍 2 种（旧签名吞刷新）→ 改后刷新为 1 种。
  - `viewer_view001_*`（竖图）：改前下拉错显 AI 第一候选 VA → 改后选中并显示人工确认 VF（追加项带 ✓）。
  - `viewer_med001_*`（横图）：改前损坏原图空白视口 → 改后显示「原图文件存在但无法解码」说明。
  - `compare_cmp001_*`：宽松模式打拒绝后改前推荐仍停留旧帧 → 改后重排（B 格更新）。
  - `compare_cmp002_land_*` / `compare_cmp002_port_*`（横/竖图）：改前损坏帧空白 → 改后占位说明，正常帧不受影响。
  - `timeline_tl001_*`：改前标签新增关联后非 force 刷新仍 2 张 → 改后签名失效刷新为 3 张。
  - `timeline_select001_*`：改前失效选择仍计 3 张且无隐藏提示 → 改后清理为 2 张并显示「隐藏项 1 张」。
  - `share_priv_land_*` / `share_priv_port_*`（横/竖图）：改前地点默认含 `CN-31·奥森`（精确鸟点）→ 改后 `上海市`，并显示默认关闭的「显示精确鸟点」开关；`after_*_spot_on_*` 为手动开启后状态。
  - `tag_dialog_*`：改前取消后重开残留「蓝喉蜂虎 (0)」「华东专题 (0)」空项 → 改后无残留。
  - `life_stats_*`：改前 `鸟LA×4、鸟LC×2`（COUNT(*)）→ 改后 `鸟LA×3、鸟LC×1`（DISTINCT photo）。
  - `media_thumb_heal_*`（横/竖图混合）：改前损坏缩略图缓存显示空图 → 改后自愈显示正常缩略图。
  - `burst_confirm_1_*`：改前确认框 4 张候选 → 改后过滤为 2 张（≤2s 同种链）。
  - `rev_batch_modal_*`：改前仅确认框；改后成功/失败明细弹窗（`after_..._2` 为失败明细）。
- 全部截图文件清单：

<!-- SHOTS_LIST -->
```text
  after_burst_confirm_1_dark_1.0.png
  after_burst_confirm_1_dark_1.5.png
  after_burst_confirm_1_light_1.0.png
  after_burst_confirm_1_light_1.5.png
  after_compare_cmp001_dark_1.0.png
  after_compare_cmp001_dark_1.5.png
  after_compare_cmp001_light_1.0.png
  after_compare_cmp001_light_1.5.png
  after_compare_cmp002_land_dark_1.0.png
  after_compare_cmp002_land_dark_1.5.png
  after_compare_cmp002_land_light_1.0.png
  after_compare_cmp002_land_light_1.5.png
  after_compare_cmp002_port_dark_1.0.png
  after_compare_cmp002_port_dark_1.5.png
  after_compare_cmp002_port_light_1.0.png
  after_compare_cmp002_port_light_1.5.png
  after_life_stats_dark_1.0.png
  after_life_stats_dark_1.5.png
  after_life_stats_light_1.0.png
  after_life_stats_light_1.5.png
  after_media_thumb_heal_dark_1.0.png
  after_media_thumb_heal_dark_1.5.png
  after_media_thumb_heal_light_1.0.png
  after_media_thumb_heal_light_1.5.png
  after_rev_batch_modal_1_dark_1.0.png
  after_rev_batch_modal_1_dark_1.5.png
  after_rev_batch_modal_1_light_1.0.png
  after_rev_batch_modal_1_light_1.5.png
  after_rev_batch_modal_2_dark_1.0.png
  after_rev_batch_modal_2_dark_1.5.png
  after_rev_batch_modal_2_light_1.0.png
  after_rev_batch_modal_2_light_1.5.png
  after_share_priv_land_dark_1.0.png
  after_share_priv_land_dark_1.5.png
  after_share_priv_land_light_1.0.png
  after_share_priv_land_light_1.5.png
  after_share_priv_land_spot_on_dark_1.0.png
  after_share_priv_land_spot_on_dark_1.5.png
  after_share_priv_land_spot_on_light_1.0.png
  after_share_priv_land_spot_on_light_1.5.png
  after_share_priv_port_dark_1.0.png
  after_share_priv_port_dark_1.5.png
  after_share_priv_port_light_1.0.png
  after_share_priv_port_light_1.5.png
  after_share_priv_port_spot_on_dark_1.0.png
  after_share_priv_port_spot_on_dark_1.5.png
  after_share_priv_port_spot_on_light_1.0.png
  after_share_priv_port_spot_on_light_1.5.png
  after_species_sp001_dark_1.0.png
  after_species_sp001_dark_1.5.png
  after_species_sp001_light_1.0.png
  after_species_sp001_light_1.5.png
  after_tag_dialog_dark_1.0.png
  after_tag_dialog_dark_1.5.png
  after_tag_dialog_light_1.0.png
  after_tag_dialog_light_1.5.png
  after_timeline_select001_dark_1.0.png
  after_timeline_select001_dark_1.5.png
  after_timeline_select001_light_1.0.png
  after_timeline_select001_light_1.5.png
  after_timeline_tl001_dark_1.0.png
  after_timeline_tl001_dark_1.5.png
  after_timeline_tl001_light_1.0.png
  after_timeline_tl001_light_1.5.png
  after_viewer_med001_dark_1.0.png
  after_viewer_med001_dark_1.5.png
  after_viewer_med001_light_1.0.png
  after_viewer_med001_light_1.5.png
  after_viewer_view001_dark_1.0.png
  after_viewer_view001_dark_1.5.png
  after_viewer_view001_light_1.0.png
  after_viewer_view001_light_1.5.png
  before_burst_confirm_1_dark_1.0.png
  before_burst_confirm_1_dark_1.5.png
  before_burst_confirm_1_light_1.0.png
  before_burst_confirm_1_light_1.5.png
  before_compare_cmp001_dark_1.0.png
  before_compare_cmp001_dark_1.5.png
  before_compare_cmp001_light_1.0.png
  before_compare_cmp001_light_1.5.png
  before_compare_cmp002_land_dark_1.0.png
  before_compare_cmp002_land_dark_1.5.png
  before_compare_cmp002_land_light_1.0.png
  before_compare_cmp002_land_light_1.5.png
  before_compare_cmp002_port_dark_1.0.png
  before_compare_cmp002_port_dark_1.5.png
  before_compare_cmp002_port_light_1.0.png
  before_compare_cmp002_port_light_1.5.png
  before_life_stats_dark_1.0.png
  before_life_stats_dark_1.5.png
  before_life_stats_light_1.0.png
  before_life_stats_light_1.5.png
  before_media_thumb_heal_dark_1.0.png
  before_media_thumb_heal_dark_1.5.png
  before_media_thumb_heal_light_1.0.png
  before_media_thumb_heal_light_1.5.png
  before_rev_batch_modal_1_dark_1.0.png
  before_rev_batch_modal_1_dark_1.5.png
  before_rev_batch_modal_1_light_1.0.png
  before_rev_batch_modal_1_light_1.5.png
  before_share_priv_land_dark_1.0.png
  before_share_priv_land_dark_1.5.png
  before_share_priv_land_light_1.0.png
  before_share_priv_land_light_1.5.png
  before_share_priv_port_dark_1.0.png
  before_share_priv_port_dark_1.5.png
  before_share_priv_port_light_1.0.png
  before_share_priv_port_light_1.5.png
  before_species_sp001_dark_1.0.png
  before_species_sp001_dark_1.5.png
  before_species_sp001_light_1.0.png
  before_species_sp001_light_1.5.png
  before_tag_dialog_dark_1.0.png
  before_tag_dialog_dark_1.5.png
  before_tag_dialog_light_1.0.png
  before_tag_dialog_light_1.5.png
  before_timeline_select001_dark_1.0.png
  before_timeline_select001_dark_1.5.png
  before_timeline_select001_light_1.0.png
  before_timeline_select001_light_1.5.png
  before_timeline_tl001_dark_1.0.png
  before_timeline_tl001_dark_1.5.png
  before_timeline_tl001_light_1.0.png
  before_timeline_tl001_light_1.5.png
  before_viewer_med001_dark_1.0.png
  before_viewer_med001_dark_1.5.png
  before_viewer_med001_light_1.0.png
  before_viewer_med001_light_1.5.png
  before_viewer_view001_dark_1.0.png
  before_viewer_view001_dark_1.5.png
  before_viewer_view001_light_1.0.png
  before_viewer_view001_light_1.5.png
```

## 5. 未验证 / 遗留事项 / 集成点

1. **完整 113 个 verify 全量回归**按 §5.7 留给 B6/lead；本批仅跑 B5 专项 + 受影响/直接依赖回归 + 指定联合测试。
2. **BT-REV-001 的撤销栈统一**：单步撤销行为已实现并通过测试（整批一步，重复撤销返回失败），但复用的 `app/core/mark_undo.py` 不在 B5 独占可改文件列表、未修改；当前实现位于 `SpeciesPage` + `db.remove_manual_records`。若 lead 要求所有撤销统一进 `MarkUndo` 栈，需要在合并期扩展 `app/core/mark_undo.py`（建议增加 annotate 步骤类型并接 `_undo_last_annotate`）。**此项为集成遗留，不宣称已统一进 MarkUndo。**
3. **真实图库副本迁移/大规模性能**：所有测试使用合成库/临时目录；未在真实图库副本运行，也未做 5 万张规模下 `cached_thumbnail` 逐张完整解码校验的耗时基线（功能正确性已断言）。按 §5.8-7 留待后续独立副本验证。
4. **环境夹具缺失**：`assets/data/geo_prior.sqlite` 与 `data/demo_lib` 不在当前 worktree 预置夹具中，导致 `verify_life`/`verify_multibird`/`verify_species_map_fix`/`verify_aesthetic`（第 2 段）/`verify_viewer` 未能完整执行；相关功能由 B5 专项与联合脚本覆盖，但这些既有脚本未跑完的部分不计通过。
5. **预存在静态/布局失败**：`check_i18n_static` 98 处均在 B1/B3 基线文件（B5 修改文件 0 条；基线副本复现 98 处）；`verify_timeline_cols` 900px 横滚失败在基线副本同样复现；`verify_timeline_reorg`/`verify_timeline_ctxmenu`/`verify_culling_fix` 功能断言全过、仅因子进程调用 `check_i18n_static` 返回 1。未修改这些禁止/范围外文件。
6. **`verify_grid_virtual` 首次偶发**：首次运行在「文件恢复」扫描时序上失败（丢失集未清空），立即复跑 ALL PASS；疑似依赖后台扫描时序的既有测试偶发，未改动该测试或扫描逻辑；留待 B6 全量轮关注。
7. **BT-MAP-003 真实相机样本**：边界/NaN/Inf/错误 Ref/越界已在函数与合成 JPEG `read_exif` 链路验证；未收集真实异常相机样片。Windows 文件分级补证已用 WIC `System.SimpleRating` 6 组冲突样本实测，未逐张人工目检资源管理器 UI。
8. **BT-BURST-001 与未拍板 BURST-DESIGN-001 边界**：只按台账增加手动合并的时间/同种/不跨日期过滤；自动分组与人工锁语义未改；未改变连拍折叠封面/分组算法。
9. **截图改前基线**：`before` 截图使用 `git archive f28c759 app` + 复制 `assets` 的基线副本生成（未操作任何其他 worktree/主工作树）；`before` 为 15 captures/组合，`after` 为 18 captures/组合（多出分享卡开关开启态与失败明细弹窗）。

## 6. lead 合并期集成更新（2026-12-16）

- `BT-REV-001` 撤销栈统一：lead 在 `impl-41` 提交 `e3effc2` 已扩展 `app/core/mark_undo.py`（`push_annotate` / `last_kind` / `undo` 的 annotate 分支走 `remove_manual_records`），并在 `app/ui/species_page.py` 的 `_batch_annotate` 入栈、`_undo_last_annotate` 改用 `MarkUndo.undo()`。§5 第 2 条集成遗留已处理；回归 `verify_b5_ui_core`、`verify_marks_value`、`verify_notify_undo` 在合并后重跑均 exit 0。
- 其余 §5 未验证项保持原状（未在真实图库副本/5 万张规模实测等）。
