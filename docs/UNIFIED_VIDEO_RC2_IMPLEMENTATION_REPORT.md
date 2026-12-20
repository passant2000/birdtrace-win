# 视频分享集成 + RC2 全量整改 · 统一实施与验收报告

- 日期：2026-12-20
- 分支：`fix/rc1-feedback`
- 基线：`52c94a3`（RC2 实施前）

---

## A. 分支和集成信息

| 项 | 值 |
|---|---|
| RC2 原始分支 | `fix/rc1-feedback`（RC2 14 项提交 `de0db18`+`64b7a30`） |
| 视频分享原始分支 | `feat/share-video`（5 个功能提交，HEAD 曾为 `18d0c51`） |
| 共同祖先 | `022f3d6` |
| 集成方式 | RC2 整改先行提交，再 `git cherry-pick f2dcc67 9753f9c 96978b2 1f4208b 18d0c51`（5 提交，`db.py`/`NOTICE.md` 由 git auto-merge，无冲突） |
| 最终分支 | `fix/rc1-feedback` |
| 功能实施节点 | `be8c210`（代码交付 + 原始验收报告，此后仅文档修正，功能代码不再变更） |
| 当前分支 HEAD | 最新文档修正提交（本报告冻结后以远端 `git log` 顶为准；`be8c210` 为稳定的功能代码锚点） |
| 提交序列 | `52c94a3` → RC2 14 项(`de0db18`,`64b7a30`) → RC2 整改(`8e3355e`) → 视频分享 5 提交(`63b7d4a`..`7ee171e`) → 测试桩修复(`602b6c8`) → 验收报告(`be8c210`) → 文档修正(`6161cdc`、`39733ed`) |

**冲突解决**：视频分享与 RC2 的 `db.py`/`NOTICE.md` 改动落在不同区域，git 自动合并成功；已核验双方函数/段落均完整保留（`review_pending_sql`/`share_video_materials` vs `pick_diverse`/`last_usable_risks`/`pending_auto_rating` 等；NOTICE 的 FFmpeg/Cloudflare/CUB-200 三段）。

---

## B. 视频分享功能

| 项 | 结果 |
|---|---|
| 移植的功能 | 素材查询（`share_video_materials`）、合成/编码核心（`app/core/share_video.py`）、无头 worker（`app/share_video_worker.py`）、分享视频对话框（`app/ui/share_video_dialog.py`）、批量分享卡入口（`batch_share_dialog.py`）、i18n 注册、依赖 PySide6>=6.8 + FFmpeg 许可 |
| 修改文件 | `app/db.py`、`app/core/share_video.py`、`app/share_video_worker.py`、`app/main.py`、`app/ui/share_video_dialog.py`、`app/ui/batch_share_dialog.py`、`requirements.txt`、`NOTICE.md`、`tools/verify_i18n.py`、`tools/verify_share_video_{compose,data,dialog}.py` |
| 第三版视觉 | 保留（v3 已由维护者确认定稿） |
| 功能测试 | `verify_share_video_compose`/`data`/`dialog` 均 ALL PASS（合并后复跑） |

---

## C. RC2 14 项整改

- RC2 14 项本体已在前序提交 `de0db18`/`64b7a30` 完成（第 1–14 项，全量回归 181 脚本全绿）。
- 本次 `8e3355e` 收口 GPT 终审发现的整改项，见下节 D。

---

## D. GPT 终审问题逐项矩阵

### 自动评星 A–M（13 项，全部确认为真实问题并修复）

| 编号 | 问题 | 结论 | 关键修改 |
|---|---|---|---|
| A | 状态误报 | 已修复 | `auto_rating_finished` 传完整结果 dict，区分 complete/partial/incomplete/model_unavailable/failed |
| B | TOPIQ 缺失仍写正式评分 | 已修复 | 缺失/NaN/Inf 指标不进入排序池、不按 0 算百分位、不写 auto_rating |
| C | 部分成功重试改配额 | 已修复 | 批次按完整候选集合统一计算，指标不完整暂不冻结 |
| D | 关键点检测线程累积 | 已修复 | 改有界守护线程池，超时/停止不累积线程 |
| E | 停止响应延迟 | 已修复 | 有界在途调度 + 停止打断，实测 0.03s < 1.0s |
| F | 模型资产完整性 | 已修复 | 检查 ONNX + .data，区分 missing_model / model_error |
| G | 并发首次加载 | 已修复 | `_load()` 加双重检查锁，8 线程实测 Session 仅 1 次 |
| H | 输出异常校验 | 已修复 | NaN/Inf/越界/结构非法按失败处理 |
| I | 无鸟终态混淆 | 已修复 | `classify_recognition_state` 区分 identified/no_bird/not_recognized/failed/incomplete，仅 rec_fail>=3 写 -1 |
| J | 重置后旧评分残留 | 已修复 | `reset_recognition` 等清空 auto_rating 派生字段，人工 rating 保留 |
| K | 测试数据构造 | 已修复 | 显式区分 no_bird/rec_fail/未识别/结果不完整 |
| L | 并发导入批次生命周期 | 已修复 | 按 batch_id 管理 `_pending_batches`，多批不串批 |
| M | 真实验收 | 已修复 | 真实模型加载/推理验收，检查 .data/TOPIQ，不用 Fake |

### 查重（2 项）

| 编号 | 问题 | 结论 |
|---|---|---|
| 5.1 | 组状态改变后列表未重建 | 已修复：`_after_change(rebuild=True)` 重建列表 + 从头部回绕查找下一未取舍组 |
| 5.2 | 新增照片提示语义错误 | 已修复：按重扫前后成员 PID 集合差判新增，初次部分标记显示中性文案 |

### 第 14 项 delete 口径

- 已修复：`delete` 判断「删后该鸟种照片总数归零」，`reject` 才判断「可用照片归零」；新增 `_all_photo_ids_for_species`。

### 模型资产闭环 / 凭据 / 许可（8.1/8.2/8.3/8.4）

- 8.1/8.2：新增 `export_keypoint_onnx.py`、`export_yolo_models.py`、`model_assets.json`、`verify_model_assets.py`、`MODEL_ASSETS.md`；修正 README「APK 可提取全部模型」的不准确描述。
- 8.3：`verify_site_sync`[8e]/[8f] 改 SKIP（公开检出无凭据不再 FAIL）；`.gitignore` 精确锚定；`check_secrets` 加 git check-ignore 守卫；历史扫描公开线 0 命中（本地遗留分支含旧凭据，已标记勿推送）。
- 8.4：NOTICE 新增 CUB-200 关键点模型小节（来源/权重/许可/不确定/限制），不声称已获完整许可。

**代码位置与测试证据汇总**（逐项，含处理结论）：
- 自动评星 A–M：`app/core/auto_rating.py`、`app/core/auto_rating_worker.py`、`app/ai/keypoints.py`、`app/ai/aesthetic.py`、`app/controller.py`、`app/ui/import_summary.py`、`app/ui/import_page.py`、`app/db.py`；测试 `tools/verify_auto_rating.py`（186 checks，含真实模型推理）ALL PASS。
- 查重 5.1/5.2：`app/ui/dup_dialog.py`；测试 `tools/verify_dup_cull.py`（163 断言）ALL PASS。
- 第 14 项 delete 口径：`app/db.py`（`last_usable_risks` / `_all_photo_ids_for_species`）；测试 `tools/verify_last_usable.py`（48 断言）ALL PASS。
- 第 4 项精选作品：`app/db.py`（`site_data()` 的 `feat_hs` 改用 `pick_diverse`）；测试 `tools/verify_static_site.py` ALL PASS。
- 第 13 项字号：`app/theme/theme.py`、`app/ui/main_window.py`、33 个 `app/ui` 内联文件；测试 `tools/verify_font_tiers.py`（固定字号 + DPI 100/125/150/200%）ALL PASS。
- 第 3 项同步网址：`app/core/static_site.py`、`app/core/site_sync.py`、`app/ui/sync_task.py`、`app/ui/settings_page.py`、`app/ui/timeline/actions.py`；测试 `tools/verify_rc2_site_url.py`/`verify_site_sync.py`/`verify_site_settings.py`/`verify_sync_bg.py` ALL PASS + 真实 Cloudflare 联调（见 F 节）。
- 模型资产/凭据/许可（8.1–8.4）：`tools/extract_assets.py`、`tools/export_keypoint_onnx.py`、`tools/export_yolo_models.py`、`tools/model_assets.json`、`tools/verify_model_assets.py`、`NOTICE.md`、`tools/verify_site_sync.py`、`tools/verify_spot_poi.py`、`tools/check_secrets.py`；测试 `verify_model_assets.py`/`verify_site_sync.py`/`verify_spot_poi.py` ALL PASS、`check_secrets` 0 命中。

---

## E. 数据安全和模型资产

- 数据库迁移验收证据（`tools/verify_auto_rating.py` 的 `[6]` 迁移段，已实际执行）：
  - **已执行并通过**：迁移前整库备份（`catalog-pre-migration-*.db`）、备份 `PRAGMA quick_check`=ok、迁移后 6 新字段类型符合 D8、夹具 photos 行既有语义列（rating/aesthetic/sharpness）完好且新列 NULL、备份还原旧库回滚验证、重开幂等（备份数不变）。
  - **未专门逐表核对**：`photos`/`records`/`exif` 三表迁移前后**逐表行数**核对未单独执行（迁移仅 `ALTER photos` 加列，理论上不触碰 `records`/`exif`，但无逐表行数断言——如实标注，未推定通过）。
- 模型资产：6 组模型单一清单（路径/大小/SHA-256/来源/转换/契约/是否打包），`verify_model_assets.py` 校验 onnxruntime 实际加载+推理；模型二进制不进 git（`assets/*` gitignored、无 LFS）。

---

## F. Cloudflare（第 3 项真实联调）

- 真实环境联调：**PASS 7 / FAIL 0**（真实凭据 importlib 加载、全程脱敏；测试项目 `birdtrace-rc2-it-*` 硬守卫，结束删除并复查 404）。
- 实测：部署成功（`url_source=subdomain`，正式网址与项目 subdomain 一致）、网址回写成功（`site_url_result=updated`）、线上 SEO 元数据同源、重名冲突真实形态 409/8000002。
- **未真实绑定**：自定义域名 alias（账号 `/zones`=0、无可用 zone），该路径由 Mock 验证，未冒充真实。

---

## G. 测试结果

- **关键 verify（合并后复跑）**：视频分享 3 个（`verify_share_video_compose`/`data`/`dialog`）+ RC2 关键 9 个（`verify_auto_rating`/`verify_static_site`/`verify_last_usable`/`verify_dup_cull`/`verify_dup_cull_ui`/`verify_font_tiers`/`verify_model_assets`/`verify_rc2_site_url`/`verify_crosscheck_ui`）全部 ALL PASS。
- **统一回归（首次执行）**：186 脚本（182 verify + 4 check），rc=0 176 个，非 0 10 个。其中 9 个为已知基线/环境前提（`verify_ops_journal_recovery`/`verify_timeline_cols`/`verify_usb_scenario`/`verify_migration`(teardown 3221226505)/`verify_tree_nav`(手工诊断超时)/`verify_db_recovery_marker_durability`(杀毒 WinError5,换盘通过)/`verify_db_recovery_marker_fail`(venv 基线)/`verify_b3_journal_importer`(调用前提)/`verify_b6_zip_e2e`(需 --dist 参数)）；**另有 1 个新增失败 `verify_crosscheck_ui`**（查重整改给 `_after_change()` 加了 `rebuild` 等关键字参数，测试桩 `DStub._after_change()` 未同步签名 → TypeError）。
- **统一回归（修复后）**：`verify_crosscheck_ui` 测试桩签名同步后复跑 **PASS**（提交 `602b6c8`），该新增失败已消除。最终 **177 个脚本 rc=0**（176 + 修复的 1 个），**剩余 9 个非 0 全部为已知基线/环境前提**，无遗留新增失败。
- **结论**：新增失败项 `verify_crosscheck_ui` 单项复跑已通过；按「首次执行结果 + 该项修复结果」统计为 **177 项通过、9 项已知基线/环境前提非零**。**本轮未重新执行全部 186 项**。无合并引入的 import 冲突或 db.py 语义连带失败。

## H. 最终交付

- 分支 `fix/rc1-feedback`，当前 HEAD = 最新文档修正提交（本报告冻结后以远端 `git log` 顶为准；功能代码节点固定为 `be8c210`）。
- 提交序列：`de0db18`→`64b7a30`（RC2 14 项）→`8e3355e`（RC2 整改收口）→`63b7d4a`..`7ee171e`（视频分享 5 提交）→`602b6c8`（测试桩签名修复）→`be8c210`（验收报告，功能实施节点）→`6161cdc`、`39733ed`（文档修正）。基线 `52c94a3`。
- 未合并 main、未建 Release、未 force push。
- **待维护者验证**：① 视频分享真机流程（冻结包 GUI 端到端 + demo 视觉品质）；② 自定义域名 alias 真实绑定（账号无 zone，本轮 Mock 验证）；③ Windows 便携版构建与启动。
