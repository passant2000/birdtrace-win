# B2 人工数据保护实施报告

- 日期：2026-12-16
- 分支/基线：`impl-41`（从 `b1-review` `d902f90` 切出；包含 B1 第 1–4 轮与已批准方案文档）
- 批次：B2（`BT-AI-001`、`BT-CULL-001`、`BT-FS-001`、`BT-TAX-001`、`BT-SHARE-001`、`BT-MAP-001`、`BT-TAG-001`）
- 约束：未修改 SQLite/Sidecar 架构红线、未触碰识别管线、未操作用户真实图库；测试使用独立临时目录（`D:/tmp2/_b2_verify_run/...`）。
- 状态：**已实施，本地专项与受影响模块回归通过；待独立复核与剩余未验证项确认前，不宣称问题已最终关闭。**

## 1. 逐项修改记录

| 编号 | 修改内容 | 修改文件/函数 | 关键验证 |
|---|---|---|---|
| BT-AI-001 | 人工痕迹判定补 `source IN ('manual','rebox')`；增量 `reset_recognition(scope='pending')` 保留画框/manual 记录，普通 AI 记录仍可重置 | `app/db.py` `_has_human_edit` | `tools/verify_b2_ai_001.py` |
| BT-CULL-001 | 自动预选无鸟记录按 `rec_fail` 精确四态：`3→reject/nobird`、`1/2→pending/fail`、`0→pending/unrecognized`；有鸟记录仍走原门档/配额/同姿态簇；UI 不再把 `rec_fail` 布尔化 | `app/core/auto_cull.py` `plan_auto_cull`；`app/ui/auto_cull_dialog.py` `_cands` | `tools/verify_b2_cull_001.py`、`tools/verify_auto_cull.py` |
| BT-FS-001 | 新库 `quarantine.photo_id` 可空；旧库 `NOT NULL` 时执行一次小迁移（先 `_backup_before_migration`、旧表改名暂存、标准新表、逐行拷回、行数核对、失败回滚、成功后删除旧表、保留备份）；`remove_photo` 前将关联 quarantine 历史行 `photo_id` 置 NULL；`quarantine_restore` 对 `photo_id IS NULL` 安全拒绝 | `app/db.py` `_migrate`、`_migrate_quarantine_photo_id_nullable`、`remove_photo`、`quarantine_restore` | `tools/verify_b2_fs_001.py` |
| BT-TAX-001 | `fill_species` 由 `INSERT OR REPLACE` 改为 `INSERT ... ON CONFLICT(code) DO UPDATE SET ...`，不删除被 records 外键引用的 species 行 | `app/db.py` `fill_species` | `tools/verify_b2_tax_001.py` |
| BT-SHARE-001 | 分享卡默认署名统一为 `default_photographer()`：照片级覆盖 > 库级默认 > EXIF Artist；照片级 `creator` 显式清空（None/空）不回退 Artist/库默认；UI 手改仍最高优先 | `app/ui/share_dialog.py` `default_photographer`、`_build_info` | `tools/verify_b2_share_001.py`、`verify_share_dialog.py`、`verify_share_exif.py` |
| BT-MAP-001 | 两套地图引擎 `pinDiv` 均改为 DOM `createElement`/`textContent`，鸟点名称不再拼 `innerHTML`；缩略图用 `img.src`，无缩略图用 textContent 占位 | `app/ui/amap_view.py` `_HTML_MAPLIBRE` / `_HTML` 中 `pinDiv` | `tools/verify_b2_map_001.py`（Node DOM stub 行为测试） |
| BT-TAG-001 | `tag_delete` 删除前收集关联照片路径，删除并 commit 后 `_sidecar_touch(paths=...)`；Sidecar flush 后旧标签不再出现，避免他机回填复活 | `app/db.py` `tag_delete` | `tools/verify_b2_tag_001.py`、`verify_sidecar.py` |

## 2. 测试执行记录（实际命令、退出码、原始输出）

运行环境：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`（Python 3.14.6；真实平台，未设全局 `QT_QPA_PLATFORM=offscreen`）；工作目录 `D:/tmp2/_impl_41`。

### 2.1 B2 专项脚本

| 脚本 | 命令 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|---|
| `verify_b2_ai_001.py` | `.venv/Scripts/python.exe tools/verify_b2_ai_001.py D:/tmp2/_b2_verify_run/verify_b2_ai_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_ai_001.txt` |
| `verify_b2_cull_001.py` | `.venv/Scripts/python.exe tools/verify_b2_cull_001.py D:/tmp2/_b2_verify_run/verify_b2_cull_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_cull_001.txt` |
| `verify_b2_fs_001.py` | `.venv/Scripts/python.exe tools/verify_b2_fs_001.py D:/tmp2/_b2_verify_run/verify_b2_fs_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_fs_001.txt` |
| `verify_b2_tax_001.py` | `.venv/Scripts/python.exe tools/verify_b2_tax_001.py D:/tmp2/_b2_verify_run/verify_b2_tax_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_tax_001.txt` |
| `verify_b2_share_001.py` | `.venv/Scripts/python.exe tools/verify_b2_share_001.py D:/tmp2/_b2_verify_run/verify_b2_share_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_share_001.txt` |
| `verify_b2_tag_001.py` | `.venv/Scripts/python.exe tools/verify_b2_tag_001.py D:/tmp2/_b2_verify_run/verify_b2_tag_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_tag_001.txt` |
| `verify_b2_map_001.py` | `.venv/Scripts/python.exe tools/verify_b2_map_001.py D:/tmp2/_b2_verify_run/verify_b2_map_001` | 0 | PASS (0 failed) | `docs/impl_41/B2/raw/verify_b2_map_001.txt` |

（注：各脚本实际断言数见 raw 输出；`EXIT_CODE=0` 均记录于 raw 末尾。）

### 2.2 受影响模块/直接依赖回归（按 §5.7 分层）

| 脚本 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|
| `verify_sidecar.py` | 0 | ALL PASS | `docs/impl_41/B2/raw/verify_sidecar.txt` |
| `verify_collections.py` | 0 | ALL PASS | `docs/impl_41/B2/raw/verify_collections.txt` |
| `verify_culling.py` | 0 | ALL PASS | `docs/impl_41/B2/raw/verify_culling.txt` |
| `verify_auto_cull.py` | 0 | ALL PASS（含 9 张真实窗口截图 100%/150%×浅/深） | `docs/impl_41/B2/raw/verify_auto_cull.txt` |
| `verify_share_dialog.py` | 0 | ALL PASS | `docs/impl_41/B2/raw/verify_share_dialog.txt` |
| `verify_share_exif.py` | 0 | ALL PASS | `docs/impl_41/B2/raw/verify_share_exif.txt` |

### 2.3 静态扫描

| 命令 | 退出码 | 结果 | 原始输出 |
|---|---|---|---|
| `python tools/check_undef_names.py` | 0 | `UNDEF_CANDIDATES=0 FILES=114 SKIPPED_STAR_IMPORT=0` | `docs/impl_41/B2/raw/check_undef_names.txt` |
| `python tools/check_dead_code.py` | 0 | `DEAD_BLOCKS=0 FILES=303` | `docs/impl_41/B2/raw/check_dead_code.txt` |

### 2.4 跨模块联合验证

- `BT-FS-001` / `BT-TAX-001` 测试均通过 `Library.conn`（B1 `DB-004` 已对每连接启用 `PRAGMA foreign_keys=ON`）运行，并断言 `PRAGMA foreign_key_check` 无异常；旧实现下移除照片/二次 `fill_species` 会触发外键错误。属于 B1 `DB-004` × B2 `FS-001`/`TAX-001` 的联合验证证据。
- **发布门禁保持**：`DB-004` 在独立复核确认 B2 联合验收前，不进入正式发布或真实图库启用阶段（§5.8-1）。

## 3. 未执行 / 未验证 / 遗留事项（不当作已通过）

1. **真实旧库副本迁移**：`BT-FS-001` 迁移在合成旧 schema 上验证（含备份、行数、回滚逻辑、quick_check），未在真实图库副本上执行；按 §5.8-7 需在独立副本上另行验证。
2. **真实浏览器/QtWebEngine 渲染验收**：`BT-MAP-001` 用 Node DOM stub 对两套模板的真实 `pinDiv` JS 做行为测试（恶意名称按文本、未创建 img、innerHTML 被禁止）；未在真实 QtWebEngine/高德页面中做联网渲染测试。
3. **UI 新截图**：`BT-MAP-001` 无新地图页面截图；`BT-SHARE-001` 使用已有 `verify_share_dialog`/`verify_share_exif` 回归（ALL PASS），未单独生成署名场景截图；`BT-TAG-001` 未做标签对话框真窗口截图。
4. **`BT-TAX-001` 真实名录版本替换**：用二次 `fill_species` + records 引用验证 upsert 不报错/不删记录；未替换真实 `species_catalog.json` 的 code 字段做升级演练。
5. **`BT-AI-001` 真实识别线程重跑**：在 db 层 `reset_recognition` 验证 rebox/manual 保留与普通记录重置；未启动完整识别模型做增量重识别端到端（识别管线保持冻结）。
6. **`BT-TAG-001` 多机真实回填**：验证删除标签→dirty→flush→sidecar 无旧标签→sidecar 读取无旧标签；未在第二台真实机器/真实文件夹上执行导入回填。
7. 未运行完整 113 个 verify 全量回归（按 §5.7 留至 B6）；未做发布包验收。
