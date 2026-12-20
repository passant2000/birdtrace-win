# BirdTrace 选片·评星·分享体验整合升级 — 第一阶段代码核查报告

- 状态：**只读核查完成，未修改任何代码/数据库，未提交/推送**。本报告是第二阶段「统一规格」的代码事实依据。
- 基线：工作区 `D:/tmp2/_rc1_fix`，分支 `fix/rc1-feedback`，HEAD `cd566cc`，工作区干净（`app/`、`tools/` 相对功能节点 `be8c210` 无变更）。
- 核查方式：3 个只读子代理并行（C 选片/查重域 · D+E 复核入口+网站展示 · F 视频+视觉），全部结论附 `文件:行号` 证据。
- 关联：[RATING_KEEP_WORKFLOW_BASELINE.md](RATING_KEEP_WORKFLOW_BASELINE.md)（冻结基线）、[NATVIU_INTEGRATION_RESEARCH.md](NATVIU_INTEGRATION_RESEARCH.md)（结合研究）。

---

## 1. 结论总览（五类归类）

| 编号 | 核查点 | 归类 |
|---|---|---|
| C1 | 日期范围查重（入口/参数/SQL） | ③ 能力不足 |
| C1 | 查重性能（similar O(N²)、UI 线程扫描、无缓存/分页、懒算 phash 写库） | ② 确认缺陷 |
| C2 | 已标定照片再次评定 / 重跑自动预选防覆盖 | ① 已正确 |
| D1 | 待复核计数口径（页=全 rank，计数=rank=1） | ② 确认缺陷 |
| D2 | 待采纳建议星无全局入口/计数/筛选 | ③ 能力不足 |
| D3 | DupDialog 保留已 reject 时误把其余标 reject；CompareDialog 推荐含 reject | ② 确认缺陷 |
| D4 | 统一待处理聚合入口 | ⑤ 暂不实施 |
| D5 | 时间线「待复核(<50%)」筛选口径错误 | ② 确认缺陷 |
| E1 | 站点鸟种封面/公开照片候选规则 | ① 已正确 |
| E2 | pending 回退逻辑 / 代表照离线后不回退 | ③ 能力不足（边界） |
| E3 | 站点 reject 始终排除 | ① 已正确 |
| E4 | heijian 案例根因 | ④ 需真实数据 |
| E5 | 站点置信门未复用 review_pending_sql | ② 确认缺陷 |
| F1.1 | 视频生成/9:16/排版/成片预览 | ① 已正确 |
| F1.2 | 平台 UI 遮挡安全区 | ③ 能力不足 |
| F1.3 | 导出前平台叠加预览 | ③ 能力不足 |
| F1.4 | 主体定位保护（视频） | ③ 能力不足 |
| F2.1 | 左侧栏字体「单薄」 | ④ 需视觉确认 |
| F2.2 | 左侧栏字重历史（无加粗变细） | ① 已正确 |
| — | 自动评星「选择集重评」 | ③/⑤ 未实现（基线已列待改动） |

---

## 2. 确认缺陷（②）——需要修复

### D1/D5-a 待复核「计数/筛选」口径不一致
- 现象：待复核页 `review_queue()` 用全 rank 谓词 `review_pending_sql`（`db.py:254-262`、`3104-3113`），但侧栏角标、首页待办/快速/三步、导入小结、识别通知、状态条**全部只查 `rank=1`**（`main_window.py:577-581`、`home_page.py:378-381,442-445,594-597`、`import_summary.py:438-445`、`controller.py:490-500,1447-1454`）。
- 触发：多鸟照片存在 `rank>1` 的低置信/整图兜底待复核记录，而 `rank=1` 已确认 → 待复核页有卡片，但所有数量提示显示 0。
- 方向：把「待复核」收敛为单一数据源（基于 `review_pending_sql()` 的 helper），并明确「按记录/按照片」口径（文案「张」需 `COUNT(DISTINCT photo_id)`）。

### D5-b 时间线「待复核(<50%)」筛选口径错误
- 现象：标签语义是待复核，实现仅 `main_conf < 0.5` 且仅 rank=1（`timeline/filters.py:373-390`、`db.py:2657`），不查 `reviewed/confirmed_code/source='whole'`。
- 触发：已确认的低置信照片仍被筛出；`source='whole'` 高置信待复核漏掉；多鸟 rank>1 待复核不参与。
- 方向：改用 `review_pending_sql` 或等价 helper。

### E5 站点公开/代表照用「置信门」而非待复核谓词
- 现象：站点主查询/代表照查询用 `confirmed_code IS NOT NULL OR confidence>=0.5`（`db.py:4487-4488`、`4663-4664`），未复用 `review_pending_sql`。
- 触发：`source='whole'` 且 `confidence>=0.5` 的未复核历史记录会通过站点门对外输出（对应 `docs/PROJECT_GOVERNANCE.md:105-115` 已登记的差距）。
- 方向：与 `review_pending_sql` 对齐（同时保持「高置信未复核可用、低置信未确认不外发」边界），与 Issue #1 统一规划。

### D3-a DupDialog「采用建议」未处理「保留已被 reject」
- 现象：`_key_d`（`dup_dialog.py:2182-2193`）与 `auto_cull.py:145-147` 都在「建议保留已被标 reject」时改选/转人工，但 `_adopt_group`（`dup_dialog.py:1896-1925`）没有同样保护，`tile.sugg_drop`（`1541-1544`）仍把其余显示为「建议不要」。
- 触发：exact 组 `[A 最早导入且 pick=reject, B pick='']` → 采用建议会把 B 标 reject（可撤销、受最后可用保护，但语义与查重/自动预选跨窗口不一致）。
- 方向：在 `dup_rules`/`dup_dialog` 层统一「建议保留不可为 reject、keep 被 reject → manual/改选」。

### D3-b CompareDialog 推荐未排除 reject
- 现象：`_recommend`（`compare_dialog.py:168-185`）只按 `mark_tier` 排序，reject 档位 0 只排最后、不排除；2 帧组/loose 模式可能把 reject 放进「推荐」侧。
- 方向：推荐候选集排除 `pick='reject'`（A 侧仍可查看），与查重/自动预选一致。

### C1 查重性能（O(N²) + UI 线程同步扫描）
- 现象：`find_duplicates` 的 similar 用全量双循环 `if m1 != m2: continue`（`db.py:4433-4443`），实际 O(N²)，与 docstring「O(月内²)」不符；`dup_dialog._scan` 在 UI 线程同步全库扫描（`dup_dialog.py:1115-1127`），无进度/取消/分页/结果缓存；扫描中懒算并写 `phash`（`db.py:5221-5244`）。
- 方向：similar 按 `ts[:7]` 分桶兑现 O(Σ月内²)；扫描移后台线程 + 进度/取消/缓存；phash 预取后台化。严重度按真实库规模实测定优先级。

### 低优先（口径/文案，可顺带修）
- `site_rep_admissible` docstring（`db.py:228-230`）与实现（`245-250`）不一致（未标记 1–2★ 实际放行，测试也期望放行）。
- `SITE_OK_SQL` 对未知非空 pick 放行（`db.py:212-214`），而 `site_rep_admissible` 对未知 pick 返回 False（`251`）。
- 自动预选 tooltip 仍写旧「批内配额」文案（`cull_dialog.py:149-154`），与当前重复组规则不符。

---

## 3. 能力不足（③）——需要新增/调整

| 项 | 证据 |
|---|---|
| 日期范围查重（`find_duplicates` 无日期参数，始终全库） | `db.py:4386`、`dup_dialog.py:811-832` |
| 平台 UI 遮挡安全区（视频无安全区/避让/构图判定） | 全仓无平台叠加逻辑，仅字幕 86px 回落 `share_video.py:786,794` |
| 导出前平台叠加预览（仅生成后裸 MP4 预览） | `share_video_dialog.py:351-387,840-879` |
| 视频主体定位保护（未用 `box_json/eye_json`/关键点） | `share_video_materials` 不返回构图字段 `db.py:5661-5693` |
| 待采纳建议星无全局入口/计数/筛选（仅查看器/过片/导入小结） | `viewer.py:842-890`、`cull_dialog.py:410-463`、`import_summary.py:371-409` |
| D5 代表照「离线后不回退」（公开照片全离线时清空 best，不回退 pending/低星） | `db.py:4643-4644`、`static_site.py:1026-1030` |
| 自动评星「选择集重评」（仅基线文档，代码未实现） | `RATING_KEEP_WORKFLOW_BASELINE.md:33-37`、`db.py:4275-4301` 冻结 |

---

## 4. 已正确（①）——无需改（含 A/B/C 基线核对）

- **A/B/C 基线四项全部与 HEAD 一致**：自动评星公式/权重/硬门槛/配额（`auto_rating.py`）；连拍分组 2s 硬断链（`burst.py:85-101`）；pick 防覆盖 `is_auto_writable`（`auto_cull.py:66-69`）；代表帧 `suggest_key`（`dup_rules.py:17-28`）。
- **C2 已标定照片可再次评定**（切「已处理」可回看再改），**重跑自动预选不覆盖已确认处置**（候选筛选 + UI 锁定 + 事务内应用前复核 + 原子落库）。
- **F1.1 视频生成/9:16/排版/成片预览**符合冻结规格（1080x1920/30fps/H.264、contain+镜像模糊底、2% 缩放、0.35s 转场、片头/字幕/片尾、成片预览）。
- **F2.2 左侧栏字重历史无「加粗变细」**：`NavItem` 常规态从未设 font-weight（默认 400），仅字号 14→分档→固定 15 变化。
- **E1 站点候选规则、E3 reject 始终排除**：`SITE_OK_SQL` + rank=1 置信门，reject 在所有公开照片/代表照/封面/精选/生涯缩略图/年度照片墙链路均排除。
- **D3 窗口单实例复用、分组/建议共用**（`dup_rules` 被查重与自动预选共用）。
- **D2 采纳建议不覆盖人工星**（`adoptable_auto_rating_ids` 只选 `auto_rating IN (1,2,3) 且 rating=0`）。

---

## 5. 需真实数据 / 视觉实验（④）

- **heijian 根因**：仅凭「2 reject + 1 pending」不能唯一判定。需只读查 3 张照片的 `pick/rating/is_video/file_hash`、`records.rank/confidence/confirmed_code/reviewed/source`、文件是否仍在磁盘，并确认用户看到「无照片」的是**图鉴卡片/生涯清单**还是**鸟种详情页**。三个可能分支：A）pending 低置信未确认 → 置信门挡下，全站占位；B）pending 高置信/已确认 → 卡片+生涯有 256 缩略图，但详情页按设计不扩散（`app.js:642-644`）；C）公开照片构建时离线 → 无回退。
- **左侧栏字体「单薄」**：代码无缺陷、无加粗历史；是否观感问题需真机截图（100%/150%、浅/深）确认，与系统字体回退相关。
- **视频视觉**：2% 缩放裁约 1% 边缘、竖图字幕回落与底部重叠——几何可推导，是否影响观感需视觉确认。
- **平台安全区具体比例/遮挡**：需真实平台（小红书）界面截图实测，不能凭空写死比例。

---

## 6. 暂不实施（⑤）

- **统一待处理/决策点聚合面板**：`NATVIU_INTEGRATION_RESEARCH.md:40-42` 明确为可吸收方向，且要求先做 #2/#3 分组信号实验、不能先做无可靠数据支撑的待处理数字面板。
- **静态站统计口径统一（D2/P2-03、D3 生涯置信门）**：`POST_AUDIT_PRODUCT_DECISIONS.md`、`PRODUCT_DECISIONS_1_0.md` 仍待维护者拍板，当前年度/省份/器材/时段/生涯统计保持全库口径，不擅自改。
- **扩大 pending/低星为公开作品候选、或让代表照进物种详情大图**：涉及公开面/隐私与 D5 边界，需产品/隐私决策；无论如何 reject 永不纳入。
- **自动评星选择集重评**：已在冻结基线列为待改动，代码未实现。
- **D5 置信门口径深度重构**：关联 Issue #1（治理），与 E5 一起统一规划。

---

## 7. 交叉审查结论（跨域一致性）

**核心主题：同一概念被多处复制了不同谓词。** 三个域的报告没有互相矛盾，但都指向同一根因——「待复核」「已处理/候选」「可展示」这几个状态在多个入口各自写了一份 SQL/判断，没有单一数据源：

| 概念 | 出现的不同定义 |
|---|---|
| 待复核 | 页=全 rank（`review_pending_sql`）；计数=rank=1；时间线筛选=仅 `main_conf<0.5`+rank=1；站点门=`confirmed 或 confidence>=0.5` |
| 已处理/候选 | 查重窗口=组内任一 pick 非空；自动预选=pick=='' 才可写、pending/keep 仍是候选 |
| 建议保留已 reject | `_key_d`/`auto_cull`=改选或转人工；`_adopt_group`=仍标 reject（不一致） |

**已兑现的基线（三处交叉验证一致，不是缺陷）**：① 自动任务不覆盖人工确认（自动预选只写 `pick==''`、采纳建议只写 `rating=0`）；② 三轴分离（`auto_rating` 是建议列，站点只看 `rating/pick`、不看 `auto_rating`）；③ reject 永不进入站点任何图片路径。

---

## 8. 模块依赖与数据库影响

- 改动集中区：`db.py`（谓词/查询）、`dup_dialog.py`/`dup_rules.py`/`auto_cull*.py`（建议/候选规则）、`home_page.py`/`main_window.py`/`controller.py`/`import_summary.py`/`timeline/filters.py`（计数/筛选）、`static_site.py`（代表照回退）、`share_video*.py`（安全区/预览/主体定位）。
- **数据库：本轮核查未发现需要 schema 迁移的项**。修复均为谓词统一/查询优化/逻辑对齐，不需要新增字段（pick 来源字段已明确不做）。若未来做「选择集重评」或「决策点聚合」，才需要单独评估是否加字段。

---

## 9. 统一实施建议（方向，非设计）

按依赖组织，交付作为一个完整升级批次：
1. **先修口径一致性（② D1/D5/E5/D3）**：统一「待复核」「可展示」「建议保留已 reject」的单一数据源——这是避免后续各模块规则打架的前提。
2. **再修性能（② C1）**：similar 分桶 + 扫描后台化 + 缓存。
3. **能力缺口（③）按产品优先级**：日期范围查重、建议星全局入口、D5 离线回退、视频安全区/预览/主体定位。
4. **视觉项（④）**：字体、视频观感、平台遮挡——真实截图/样本实测后再定。
5. **⑤ 保持不动**，尤其统一待处理面板要等 #2/#3 实验结论。

冻结基线不重开：不换评分公式、不改 4–5★ 人工语义、不合并星级与处置、不引新模型、reject 永不纳入展示。

---

## 10. 验收清单（自动化 + 视觉）

- **自动化**：复用并扩展 `tools/verify_auto_cull*.py`、`verify_dup_cull*.py`、`verify_culling.py`、`verify_home.py`、`verify_review_*.py`、`verify_static_site.py`、`verify_marks_value.py`、`verify_share_video_*.py`、`verify_font_tiers.py`。新增用例重点：多鸟 rank>1 待复核计数一致、低置信已确认 vs `source='whole'` 的筛选/站点门、exact 组「保留已 reject」不误标、CompareDialog 推荐排除 reject、日期范围下跨日期重复不漏检、D5 代表照离线回退。
- **视觉**：左侧栏字体 100%/150% 浅深色截图；视频 2%/竖图字幕观感；平台（小红书）遮挡模拟真机对照；站点 heijian 类鸟种在卡片/详情/生涯的真实渲染。
