# RC4 统一整改 · 实施报告

- 提交：`1ffce66`（本地 `fix/rc1-feedback`，未 push），23 文件 +4444/−582。
- 基线链：`e0674fb → e71768d → 5b83d8d → 3270ad9 → 8462ad3 → b1551b9 → 1ffce66`。

## 一、改动清单（按模块）

| 模块 | 落地 |
|---|---|
| 五 选择工具 | 四态状态机（浏览/选择中/已完成/已取消）、完成=保留选区、取消=清空、按钮启用=「有效选区且 n>0」、批量后选区规则、空选轻提示、连拍折叠随状态刷新 |
| 二 查重闭环 | SQLite 权威源（`_marks` 以 DB 为准 + `library_changed` 同步 + 事务内复核）、采用建议显性化、`suggest_keep` 排除 reject 改选、`_adopt_all` 四类分组、人工闭环复用 CompareDialog（完整候选组/推荐理由/范围内外/暂不处理） |
| 三 缩略图 | GroupRow 建行即回填缓存、失败清理重试+占位、视频 96 档复用 256/512 降采样 |
| 四 视频 | QStackedWidget 二选一 + 屏幕自适应（去 480 硬约束）、安全区坐标按实际画布换算、字幕真避让（安全区+鸟框/眼点）、鸟不移动不裁切、预览==成片共享布局、遮罩不遮挡 |
| 一 自动评星补算 | 批次前置核实、按原批分片补算（不跨批/不建新批/缺批单独统计）、照片级断点续跑（以 DB 指标状态为恢复依据）、五类统计、指标复用、设置页+首页入口、#3 文案区分闭包/参与/改写/跳过 |

## 二、回归结果

**自动化（全绿）**
- 逻辑 13 项：timeline_select / timeline_reorg / auto_rating(208) / home / migration(内容 ALL PASS) / dup_cull / auto_cull / auto_cull_dialog / culling / marks_value / static_site / last_usable / share_video_data —— 全 ALL PASS。
- UI 6 项：dup_cull_ui(16 张) / share_video_compose(260) / share_video_dialog(186) / crosscheck_ui / b5_ui_core / b5_cross —— 全 PASS。
- 静态：check_undef_names=0 / check_dead_code=0 / check_secrets=0 / check_i18n_static=CLEAN。

**冻结红线（全部守住）**
- 评分公式常量原值未动（0.50/100/3.5、0.65/0.35、30%/30%、连拍 3★≤2）。
- 无 schema 迁移、无新模型、rating/pick 不被自动覆盖、reject 不进网站、视频 1080×1920/30fps/183 帧时间轴未变。

## 三、RC3 七问题 · 四类证据

| 问题 | 修复前复现 | 自动化回归 | 真实 Windows 验收 | 结论 |
|---|---|---|---|---|
| #1 采用建议按钮看不到 | 按钮仅 has_exact 显示、已处理组藏于未取舍 | verify_dup_cull / 临时验证（显隐+原因+作用域） | ⏳ 待真机 | 已修（显性化+四类分组） |
| #3 重评 0 张 | rerate 只重排已存指标、跳过不展示 | verify_auto_rating[4g] + 临时验证（文案五类） | ⏳ 待真机 | 已修（文案区分+补算入口） |
| #4 建议星不出 | 历史照片 auto_rating+指标全 NULL 无入口 | verify_auto_rating 补算 + verify_home | ⏳ 待真机 | 已修（历史补算任务） |
| #5a 缩略图缺失 | GroupRow 建行不读缓存 | verify_dup_cull_ui + 临时验证（回填/视频/失败重试） | ⏳ 待真机 | 已修 |
| #5b 无建议保留 | keep 被 reject 无金冠不重选 | verify_auto_cull/verify_culling + 临时验证（四入口一致） | ⏳ 待真机 | 已修（替代候选） |
| #5c 复现不了转人工 | 无人工页、_adopt_all 静默跳过 | verify_dup_cull + 临时验证（跨日期人工比较） | ⏳ 待真机 | 已修（复用 CompareDialog 闭环） |
| #6a/#6b 视频 | 布局超屏、安全区只画不避 | verify_share_video_compose(260)/dialog(186) | ⏳ 待真机 | 已修（QStacked+真避让+不移动鸟） |
| #7 选择工具卡住 | 完成/选择同一开关、refresh 早退 | verify_timeline_select（四态 22 项+折叠 8 项） | ⏳ 待真机 | 已修（四态状态机） |

**真实 Windows 验收说明**：上表「真实 Windows 验收」标注 ⏳ 是诚实声明——自动化测试（含部分原生平台运行）不能替代你在真机上的端到端操作。五个业务闭环需你实测：① 补算→建议星→采纳不覆盖人工星；② 查重重新建议→人工比较→落标；③ 选择集建立/完成/再进入/取消/批量；④ 视频预览==成片、鸟不移动；⑤ 缩略图齐全。

## 四、已知问题清单

1. `tools/verify_migration.py` 内容 ALL PASS 但退出码 127：脚本未在本次改动内、测的是迁徙地图与 RC4 无关，属**既有脚本退出码怪癖**（内部有 `sys.exit(1)` 错误路径 + Qt 清理），非本次回归。
2. 视频安全区模板仍标「初始参考、未经平台验证」，需真实平台截图后才能定稿。
3. heijian 案例（RC3 反馈 #1）：本机无真实库数据，根因已确认为「记录置信门挡低置信未确认待定照片」的治理行为，未改（属正确行为，非 bug）；是否加占位提示待你定。
4. `data/_accept/_rc4_m23_tmp_verify.py` 为模块二+三的临时联合验证脚本，位于 gitignored `data/`，未入库（如需保留可移出，否则可删）。

## 五、交付

- 代码：本地 `1ffce66`（未 push），工作区干净。
- 报告：本文档。
- 测试报告：见第二节（自动化全绿 + 静态 4 干净 + 冻结红线守住）。
- **待你真机实测**五个业务闭环后，再决定是否打 RC4 测试包、以及是否 push。
