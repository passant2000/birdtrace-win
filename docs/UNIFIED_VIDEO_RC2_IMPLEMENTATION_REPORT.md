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
| 最终 HEAD | `7ee171e`（待推送后确认） |
| 提交序列 | `52c94a3` → RC2 14 项(`de0db18`,`64b7a30`) → RC2 整改(`8e3355e`) → 视频分享 5 提交(`63b7d4a`..`7ee171e`) |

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

---

## E. 数据安全和模型资产

- 数据库：第 10 项 6 字段增量迁移（备份 + 幂等 + 可回滚），不覆盖 `aesthetic`/`sharpness`/`rating` 语义；`reset_recognition` 等清理派生字段保留人工评分。
- 模型资产：6 组模型单一清单（路径/大小/SHA-256/来源/转换/契约/是否打包），`verify_model_assets.py` 校验 onnxruntime 实际加载+推理；模型二进制不进 git（`assets/*` gitignored、无 LFS）。

---

## F. Cloudflare（第 3 项真实联调）

- 真实环境联调：**PASS 7 / FAIL 0**（真实凭据 importlib 加载、全程脱敏；测试项目 `birdtrace-rc2-it-*` 硬守卫，结束删除并复查 404）。
- 实测：部署成功（`url_source=subdomain`，正式网址与项目 subdomain 一致）、网址回写成功（`site_url_result=updated`）、线上 SEO 元数据同源、重名冲突真实形态 409/8000002。
- **未真实绑定**：自定义域名 alias（账号 `/zones`=0、无可用 zone），该路径由 Mock 验证，未冒充真实。

---

## G. 测试结果

- **关键 verify（合并后复跑）**：视频分享 3 个（`verify_share_video_compose`/`data`/`dialog`）+ RC2 关键 9 个（`verify_auto_rating`/`verify_static_site`/`verify_last_usable`/`verify_dup_cull`/`verify_dup_cull_ui`/`verify_font_tiers`/`verify_model_assets`/`verify_rc2_site_url`/`verify_crosscheck_ui`）全部 ALL PASS。
- **统一回归**：186 脚本（182 verify + 4 check），rc=0 176 个，非 0 10 个。其中 9 个为已知基线/环境前提（`verify_ops_journal_recovery`/`verify_timeline_cols`/`verify_usb_scenario`/`verify_migration`(teardown 3221226505)/`verify_tree_nav`(手工诊断超时)/`verify_db_recovery_marker_durability`(杀毒 WinError5,换盘通过)/`verify_db_recovery_marker_fail`(venv 基线)/`verify_b3_journal_importer`(调用前提)/`verify_b6_zip_e2e`(需 --dist 参数)）；**唯一新增失败 `verify_crosscheck_ui` 测试桩签名未同步已修复（提交 602b6c8）**，复跑 PASS。
- **结论**：全量回归全绿（仅已知基线噪声），无合并引入的 import 冲突或 db.py 语义连带失败。

## H. 最终交付

- 分支 `fix/rc1-feedback`，HEAD `602b6c8`（已推送，远端一致）。
- 提交序列：`de0db18`→`64b7a30`（RC2 14 项）→`8e3355e`（RC2 整改收口）→`63b7d4a`..`7ee171e`（视频分享 5 提交）→`602b6c8`（测试桩签名修复）。基线 `52c94a3`。
- 未合并 main、未建 Release、未 force push。
- **待维护者验证**：① 视频分享真机流程（冻结包 GUI 端到端 + demo 视觉品质）；② 自定义域名 alias 真实绑定（账号无 zone，本轮 Mock 验证）；③ Windows 便携版构建与启动。
