# RC3 反馈 · 统一整改实施方案（RC4）

- 状态：**实施方案，待审查，未施工**。审查通过后一次性施工、统一回归、交付完整测试版。
- 基线：`fix/rc1-feedback`，HEAD `5b83d8d`（rc.3）。
- 原则：不破坏 V1 已冻结的评分公式/权重/配额、人工决策优先级（rating/pick 不被自动覆盖）、网站公开资格（reject 永不纳入）、数据库架构（**本轮无 schema 迁移**）；不引入新模型；视频分辨率/帧率/时间轴不变。
- 根因标注：`[证实]` = 代码已核实（附 file:line）；`[待定]` = 需产品拍板的设计选择，不是代码事实。

---

## 模块一：自动评星补算（#3 + #4）——最高优先

### 根因
- `[证实]` 自动评星只在「导入批」触发：`controller.py:414-447` `_recognition_done` → `_maybe_start_auto_rating`，批次来源是导入页内存 `_pending_batches`（`import_page.py:177-217`），应用重启后为空 → 历史批次永不补算。
- `[证实]` 历史照片 `auto_rating` 与四项指标（`eye_vis/beak_vis/head_sharpness/crop_aesthetic`）全是 NULL：迁移只加列不回填（`db.py:25-34, 477-492`）。
- `[证实]` `rerate_auto_rating()` 只读**已存指标**、不读图不推理，缺指标即跳过（`db.py:4567-4662`）。
- `[证实]` 可采纳谓词 `auto_rating IN (1,2,3) AND IFNULL(rating,0)=0`（`db.py:36-39`）→ 历史照片永远不满足 → 首页待办整行不显示（`home_page.py:438-453`）。
- `[证实]` 底层 `run_auto_rating_batch()` 能读图跑关键点+美学模型补算任意 batch（`auto_rating_worker.py:605-616, 341-523`），只是**无入口调用**。

### 设计方案
1. **新增「历史建议星补算」后台任务**（参照已有美学分回填 `start_aesthetic_backfill`，`controller.py:687-704`）：枚举 `auto_rating IS NULL AND 非视频` 的照片，按 `batch_id` 分片，逐批调 `AutoRatingWorker`/`run_auto_rating_batch` 补算指标与建议星。
2. **入口**：设置页「为历史照片补算建议星」+ 首页待办联动。执行前展示涉及照片数，用户确认后后台跑。
3. **进度 / 取消 / 断点续跑**：用 settings 记录已完成的 batch，中断后可续。
4. **统计口径分离**（不能把「无改写」当「没算」）：已重新计算数 / 缺指标跳过数 / 指标补算成功数 / 自动星级变化数 / 保留人工评分数——`rerate_auto_rating` 与补算任务都返回并展示这五类。
5. **人工评分保护**：补算只写 `auto_rating/auto_reason` + 四项指标，绝不写 `rating/pick`。
6. **补算池粒度**：`[待定]` 推荐按 batch 重跑（与既有快照语义一致、配额不变）；不做跨批闭包（跨批闭包只由用户显式「选择集重评」触发）。

### 文件 / 函数
- `app/db.py`：新增 `pending_auto_rating_all()`（枚举待补算照片）、补算进度读写（settings）。
- `app/controller.py`：新增 `start_auto_rating_backfill()` 与进度/取消调度（参照 `start_aesthetic_backfill`）。
- `app/core/auto_rating_worker.py`：复用 `run_auto_rating_batch`，不加新推理逻辑。
- `app/ui/settings_page.py`、`app/ui/home_page.py`：入口 + 涉及数量确认。

### 影响
不改评分公式/模型；新增后台任务。性能成本=补算逐张跑关键点(ONNX)+美学(TOPIQ)，CPU 密集，必须进度+取消+断点续跑。

### 自动化回归
- `tools/verify_auto_rating.py` 扩展：补算路径、断点续跑、五类统计、`rating/pick` 不被覆盖。
- 新增「历史照片补算后 → 首页待办出现建议星」端到端用例。

### 真实 Windows 验收
导入历史照片（或拿老库）→ 触发补算 → 看进度/取消/断点续跑 → 补算后首页「待采纳建议」出现且数量正确 → 采纳建议只写人工星、不覆盖已有人工星。

---

## 模块二：查重闭环（#1 + #5b + #5c）

### 根因
- `[证实]` #1 采用建议按钮：`has_exact` 才显示（`dup_dialog.py:2603-2613`）；「全部采用建议」对 `_is_decided`（组内任一 pick 非空）的组静默跳过（`2391-2393`）；已处理 exact 组藏于默认「未取舍」视图（`1698-1703`）。
- `[证实]` #5b 建议保留被 reject：`sugg_keep = pid==keep and not is_drop`（`1949-1956`），keep 被 reject → 金冠消失 + `keep_ok=False` 压掉其余「建议不要」，且不自动改选替代者。
- `[证实]` #5c 转人工：**代码无独立人工确认页**（只有 2.5s `status_lab` + `QMessageBox`）；转人工触发=组内 ≥2 张范围内候选 + 建议保留在范围外（`auto_cull.py:131-168`）；已标 keep/reject 的组被 `_adopt_all` 静默跳过、不提示。
- `[证实]` `_marks` 陈旧：`_build_groups` 用 `setdefault` 不覆盖已存在 pid（`dup_dialog.py:1586`），用户在查看器改 pick 后重扫仍用旧值。

### 设计方案
1. **采用建议入口显性化**：当前组为 similar / 已处理 / 无 exact 时，在组头/底部给出明确原因文案（不再只隐藏/置灰）；明确「全部采用建议」作用域（当前筛选 vs 全库）。
2. **替代候选统一**：`suggest_keep` 排除 reject 后重选（或明确转人工），并在 `_adopt_group` / `_adopt_all` / `_key_d` / `plan_auto_cull` 四个入口**统一**语义（现在四者不一致）。
3. **人工处理闭环**：`[待定]` 推荐**复用现有查重比较界面（CompareDialog / 组内对比）**，不新建独立页面——把 manual 组（keep 在范围外 / keep 已 reject / 范围外上下文）集中列出 + 显示原因 + 可直接进入组内对比做决定。
4. **修静默跳过**：`_adopt_all` 对已标组区分「已人工处理」vs「需转人工」并提示，不再无声跳过。
5. **`_marks` 与库同步**：重扫时用最新 `r["pick"]` 刷新（`setdefault` 改覆盖），并监听 `library_changed`。

### 文件 / 函数
- `app/ui/dup_dialog.py`、`app/core/dup_rules.py`、`app/core/auto_cull.py`、`app/ui/compare_dialog.py`。

### 影响
查重窗口与自动预选共用 `dup_rules`；改 `suggest_keep` 影响两处，需同步回归。

### 自动化回归
- `verify_dup_cull.py` / `verify_auto_cull.py` / `verify_culling.py` 扩展：采用建议显隐+原因、建议保留被 reject 改选/转人工一致、`_adopt_all` 不静默跳过、manual 组可进入比较。

### 真实 Windows 验收
查重窗口：exact 组标掉建议保留→采用建议不误标其余且提示；日期范围下跨日期组能进入人工比较并做决定；`_marks` 在查看器改标后重扫立即生效。

---

## 模块三：缩略图（#5a）

### 根因
- `[证实]` `GroupRow.__init__` 不读缓存，`_thumbs_scaled=[None]*3`（`dup_dialog.py:513-514`）；`refresh_thumbs()` 只在 `_row_ready` 新图到达时触发（`529-543, 2127-2129`）。
- `[证实]` 缓存命中时 `_request_row_thumb` 直接 return（`2102-2110`）→ 重扫/切筛选后旧图在缓存、新行却空白且不再发请求。
- `[证实]` 失败不清理 `_req_row/_req_tile`（`2113-2115`）；视频无 96 档（`media.py:200-211` 先判视频后缀返回，早于 256/512 降采样）。

### 设计方案
1. `GroupRow` 创建/重建后立即从 `_row_thumbs` 回填（对缓存命中的行调 `refresh_thumbs()`）。
2. 失败/空图时清理在途标记，允许重试（或记录失败态避免无限重试，但可手动刷新）。
3. 视频 96 档：`ensure_thumbnail_status` 先尝试从 256/512 缓存降采样，再判视频。

### 文件 / 函数
- `app/ui/dup_dialog.py`、`app/media.py`。

### 影响
纯缩略图加载修复，不影响查重逻辑。

### 自动化回归
- `verify_dup_cull_ui.py` 扩展：重扫/切筛选/重开后缩略图回填、视频行有缩略图。

### 真实 Windows 验收
重扫、切「未取舍/已处理」、切日期范围、重开窗口后，左侧组缩略图齐全；视频行有图。

---

## 模块四：视频（#6a + #6b）——最高优先

### 根因
- `[证实]` #6a 布局：单条不可滚动 `QVBoxLayout`（`share_video_dialog.py:420-423`）；「导出前预览」与「成片预览」两张卡各 `min=max 480px`（`438-439, 483-484`）；生成后 `_enter_preview` 只显示成片卡、**不隐藏导出前卡**（`1239-1242`）；`adjustSize()` 无屏幕上限。
- `[证实]` #6b 安全区：`SafeZoneTemplate` 只被 `draw_platform_overlay`（`share_video.py:1633-1744`）画预览层；`FrameComposer.__init__` 无模板参数（`1092-1106`），成片合成完全不用安全区；`subject_protected_rects` 只避鸟框/眼点（`638-697`），字幕候选不避安全区（`712-738`）；字幕默认位置就在底部/左下遮挡区内（`1198-1208`）。

### 设计方案
1. **布局**：用 `QStackedWidget`（或页签）承载「导出前预览/成片预览」二选一，生成时切换；去掉 `min=max=480`，预览高度按屏幕可用高度自适应；底部操作行常驻不滚出。
2. **安全区真避让**：把 `SafeZoneTemplate` 转成 `forbidden_rects`（1080×1920 像素）接入 `FrameComposer`；字幕候选位置排除安全区；`subject_protected_rects` 增加对平台 UI 区的判定。
3. **预览 = 成片**：预览与最终合成用**同一套布局规则**（不能预览一套、成片另一套）。
4. **主体是否移动**：`[待定]` 优先做「字幕避开安全区」；「鸟主体也移出遮挡区」涉及 contain 裁切/平移，先评估成本，若不做需在文案明确「主体保护=避字幕/鸟框，不含平台 UI 区」。
5. 保持分辨率/帧率/时间轴不变；模板仍标「初始参考、未经平台验证」。

### 文件 / 函数
- `app/core/share_video.py`（`FrameComposer` 接入模板、字幕/主体避让）、`app/ui/share_video_dialog.py`（布局）。

### 影响
改字幕/合成会影响 `verify_share_video_compose.py` 的像素断言；需同步更新。

### 自动化回归
- `verify_share_video_compose.py` / `verify_share_video_dialog.py` 扩展：对话框几何不超屏、预览帧==成片帧、字幕块与安全区四区域无交集。

### 真实 Windows 验收
打开视频对话框不超屏、能播放、点得到按钮；导出前预览的遮挡层位置 == 最终成片布局；字幕/主体不在顶部/底部/左下/右侧遮挡区。

---

## 模块五：选择工具（#7）

### 根因
- `[证实]` 「完成」与「选择」是同一个 `_toggle_select`（`select_bar.py:118-126`），退出清空 `_selected`；但 `refresh()` 因数据签名未变**提前返回**（`timeline/__init__.py:327-338`）→ 网格高亮/计数/按钮态残留。
- `[证实]` 无「取消选择」；「重新自动评星」按钮启用 = `_sync_sel_ui` 的 `n>0`（`select_bar.py:243-244`），点进去 `_batch_rerate_auto_rating` 对空集静默 `return`（`361-362`）。

### 设计方案
1. **状态机分离**：普通浏览 / 正在选择 / 选择集已完成 / 已取消清空——「完成」「取消选择」「进入选择」是不同动作，明确各自语义。
2. **状态切换强制同步**：`_toggle_select`（及新拆分的动作）在进入/退出时都调 `_sync_sel_ui()` + 遍历网格 `set_selected` + `refresh(force=True)`（或把 `_select_mode` 纳入刷新签名）；同时修连拍折叠在模式切换后不刷新。
3. **按钮启用 = `_select_mode AND n>0`**；空选点击给轻提示，不再静默。
4. 明确「完成」是否保留选区（若保留，工具条在非选择态仍可用；若清空，必须同步清视觉与计数）。

### 文件 / 函数
- `app/ui/timeline/select_bar.py`、`app/ui/timeline/__init__.py`。

### 影响
只改时间线选择状态机；「重新自动评星」入口依赖它，须先修。

### 自动化回归
- `verify_timeline_select.py` 扩展状态机用例：进入→选 N→完成（网格无高亮、计数 0、按钮禁用）→再进入（禁用）→选→自动评星正常；取消选择；连拍折叠展开/折叠。

### 真实 Windows 验收
进入选择→选照片→完成→再进入→取消→再选→重新自动评星，全程无残留高亮、按钮态正确、无静默无反应。

---

## 实施顺序与依赖

| 顺序 | 模块 | 依赖 |
|---|---|---|
| 1 | 模块五（选择工具状态机） | 无；#3 重评入口依赖它 |
| 2 | 模块一（补算）+ #3 文案 | 依赖 1 |
| 3 | 模块二（查重闭环） | 无（与 1/2 可并行，改 dup_dialog/dup_rules） |
| 4 | 模块四（视频） | 无（改 share_video，独立） |
| 5 | 模块三（缩略图） | 无（改 dup_dialog/media，与 3 同文件注意排开） |

模块二与模块三都动 `dup_dialog.py`，合并给同一代理或串行，避免互相覆盖。

## 统一回归 + 验收标准

- **自动化**：扩展上述各 verify，跑全量回归（不因新增失败；静态检查 0）。
- **真实 Windows 操作**（不是 21 脚本全绿）：五个业务闭环端到端——① 历史照片补算→建议星可见→采纳不覆盖人工星；② 查重重新建议→人工比较→决定落标；③ 选择集建立/完成/再进入/取消/批量操作全通；④ 视频预览==成片、安全区真避让；⑤ 缩略图齐全。
- **冻结红线复核**：评分公式/权重/配额不变、rating/pick 不被自动覆盖、reject 不进网站、无 schema 迁移、无新模型、视频分辨率/帧率/时间轴不变。
