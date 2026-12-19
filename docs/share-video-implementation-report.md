# BirdTrace「一键生成分享视频」实施交付报告

- **规格依据**：《产品规格 V1.0（交叉审核定稿）》+《实施任务书 V1.0》
- **实施分支**：`feat/share-video`，代码基线 `022f3d6`（= origin/main，独立功能分支，与 RC2 完全隔离）
- **工作树**：`D:\tmp2\_share_video`
- **状态**：实施完成、验收通过。**验收文档（截图/报告/演示视频）已推送**；功能代码**未提交、未推送**（待维护者审查后另行决定合并节奏）

---

## 一、改动文件清单（6 改 + 6 新）

**修改**：
- `app/db.py`：新增 `review_pending_sql()`（待复核判定 SQL 片段，与 `review_queue` 原内联一致）、`species_displayable_sql()`、`share_video_materials()`（素材查询，不漏无 rank=1 照片）、`share_video_top_species()`（主要鸟种统计）；`review_queue()` 改为复用共享判定（语义逐字不变）。
- `app/ui/batch_share_dialog.py`：明确选中照片模式（`_photo_ids` 非空）新增「生成分享视频」按钮。
- `app/main.py`：新增 `--share-video-worker` 无界面入口（沿用 `--recognize-worker` 先例）。
- `requirements.txt`：`PySide6>=6.6` → `>=6.8`。
- `NOTICE.md`：补 FFmpeg 9.0.1 条目（LGPL-2.1-or-later，随 PySide6/Qt Multimedia 动态链接分发，非独立引入）。
- `tools/verify_i18n.py`：登记 ShareVideoDialog 构造检查。

**新增**：
- `app/core/share_video.py`：帧时间轴、Pillow EXIF 转正读图、9:16 合成（cover 模糊背景 + contain 前景 + 中心 2% 缩放 + 0.35s 交叉淡化 + 片头片尾）、`ShareVideoEncoder`（QThread + worker 内 QVideoFrameInput/QMediaRecorder 编码，H.264 MP4，支持取消/背压/超时兜底）。
- `app/ui/share_video_dialog.py`：`ShareVideoDialog`（素材检查/跳过统计 → 进度/取消 → QMediaPlayer 预览 → 保存/重名 `_2`/`_3`/目录记忆 → 异常提示，全部文字 `t()` 双语）。
- `app/share_video_worker.py`：`--share-video-worker` 的 `run_worker`（QGuiApplication+offscreen，命令行编码）。
- `tools/verify_share_video_data.py` / `verify_share_video_compose.py` / `verify_share_video_dialog.py`：三个独立验证脚本。

## 二、验证结果

| 验证 | 结果 |
|---|---|
| `verify_share_video_data.py`（素材/鸟种判定/主要鸟种） | ALL PASS |
| `verify_share_video_compose.py`（时间轴/EXIF/合成/缩放/转场/片头片尾/编码/取消，104 项） | ALL PASS |
| `verify_share_video_dialog.py`（入口/素材统计/生成/预览/保存/取消/异常/英文 i18n） | ALL PASS |
| 静态四件套（undef_names/dead_code/i18n_static/secrets） | 全 CLEAN（0/0/CLEAN/0） |
| `verify_public_docs.py` | ALL PASS |

## 三、真实窗口截图（浅/深主题）

10 张截图在 `D:\tmp2\_share_video_evidence\screenshots\`（batch_share_selected / share_video_check / check_skipped / encoding / preview 各 light+dark）。自动化断言 32 项全过（按钮存在/可见/文本/位置）。**待维护者肉眼确认**（主代理当前模型不支持图片输入，无法亲看）。

## 四、真实照片性能（20 张 1920 webp，13+ 档）

- 980 帧、总耗时 32.9s（30fps 节拍 32.7s）；内存峰值 WorkingSet 634MB / Commit 717MB；输出 35.8MB；回读 32666ms vs 期望 32667ms（误差 0ms）；H.264/1080×1920/30fps/无音轨。
- UI 不阻塞：主线程 16ms 探针 median 16ms、p95 26.7ms。
- 转场整帧边界底图重复 prepare 的优化见下一节「四·一」。

## 四·一 性能优化（转场整帧边界底图重复 prepare）

**问题**：`plan_frame` 在转场起始时刻恰落整帧（`dt==0`）时返回 `kind="photo"` 而非 `transition`，导致 `render_frame` 提前释放上一张底图，下一帧转场又重新 prepare。20 张实测底图 prepare/读图各 29 次（应 20 次），重复准备额外耗时约 2.1s。

**修复**：去掉转场起点的 `alpha > 1e-12` 阈值，让 `dt ∈ [0, transition)` 都返回 `transition`（alpha=0 时画面等同纯上一张）。改动仅 `app/core/share_video.py` 的 `plan_frame` 一处。

**优化前后数据**（真实照片 20 张 1920 webp，修复后重跑 4 次一致）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 底图 prepare 次数 | 29 | **20** |
| 读图 read 次数 | 29 | **20** |
| 重复准备额外耗时 | 1.526s | **0.000s** |
| 重复读图额外耗时 | 0.570s | **0.000s** |
| 重复准备照片序号 | [2,4,6,8,10,12,14,16,18] | [] |

**说明**：墙钟总耗时几乎不变（32.885s → 32.877s），因为 30fps 实时节拍下墙钟下限就是片长 32.667s，删掉的重复工作量转成了节拍空闲裕量（CPU 实际少干活）；确定性收益是 prepare/read 次数 29→20、重复额外耗时归零。

**验证**：`verify_share_video_compose.py` 103 项全过（转场断言保持：alpha 单调、无黑帧跳变）；alpha=0 的转场帧与纯上一张逐像素一致；`check_i18n_static` CLEAN、`check_undef_names` 0。

## 五、编码探针 + 冻结包验证

- 线程探针（`spike_thread_encode.py`）：独立 QThread 内编码可行、取消干净（0.136s），定案 QThread + worker 架构。
- 冻结包构建：`make_release.py --public` 成功（约 2 分钟），`assert_pkg_100 --public` PASS=253 FAIL=0，QtMultimedia/FFmpeg DLL（11 文件）全部随包。
- `verify_b6_zip_e2e` ALL PASS；`verify_post_audit_rc_e2e` 21/21 PASS（含冻结 exe 真实模型识别 3/3、美学、XMP、Sidecar、备份恢复、优雅退出）。
- **冻结 exe 实际编码**（`--share-video-worker`）：3 张真实 webp → 330 帧，回读 11.00s（= 1.5+3×2.8−2×0.35+1.8 精确），H.264/1080×1920/30fps/无音轨，QMediaPlayer duration 10999ms、audio 0、video 1；坏路径退出码 1 + 明确错误 + 无残留。

## 六、依赖与许可

- 依赖变化：仅 `PySide6>=6.6` → `>=6.8`（QVideoFrameInput 是 Qt 6.8 引入），**零新增第三方依赖**、零新增二进制（复用 QtMultimedia 自带 FFmpeg 后端）。
- NOTICE：补 FFmpeg 9.0.1（LGPL-2.1-or-later，随 PySide6 分发，非独立引入）。

## 七、最终便携包

- `D:\tmp2\_share_video_evidence\frozen\BirdTrace-1.0.0-portable-win64.zip`（759,955,819 字节）
- SHA-256：`6e0ad0ac5f00c5523eb45cba619acfc408612a57c85d6798480292793326c997`

## 八、Git 信息

- **代码基线**：`022f3d6`（= origin/main）。
- **文档分支 HEAD**：`7a6c77c`（已推送 `origin/feat/share-video`），含 3 个文档提交：
  - `832e0c3` 验收截图（`docs/share-video-screenshots/`，10 张浅深主题）
  - `7874336` 实施报告（`docs/share-video-implementation-report.md`）
  - `7a6c77c` 演示视频（`docs/share-video-demo/demo10_share_video.mp4`）
- **功能代码未提交、未推送**：12 个文件的代码改动（6 改 + 6 新，见第一节）仍在本工作树工作区，供维护者审查完整 diff 后另行决定提交。
- RC2（fix/rc1-feedback）、main 均未动。

## 九、未验证项 / 剩余风险（如实列出）

1. 真实窗口截图需维护者肉眼确认（主代理看不到图；`QVideoWidget` 原生视频表面不被 `grab()` 捕获，预览截图视频窗格为空）。
2. 冻结包 GUI 里点「生成分享视频」按钮的端到端未做（需 computer-use）；当前由「源码 GUI 验证 + 冻结编码验证 + 冻结 GUI 启动验证」三者组合覆盖，未合一。
3. 20 张真实样片全部无 EXIF Orientation 标签（转正 no-op）；EXIF 方向正确性由合成验证的带方向测试图覆盖。
4. 其他 Windows 10/11 版本、显卡的 H264 Encoder MFT 兼容性未在真机矩阵验证（仅本机实测）。
5. `--share-video-worker` 是测试用无界面入口（沿用 `--recognize-worker` 先例，供冻结包编码验收）。维护者已决定：**暂时保留、不作为正式用户功能、不急着删除**；代码审查时重点检查参数入口隔离、异常退出、资源释放、与 GUI 启动流程的关系。
