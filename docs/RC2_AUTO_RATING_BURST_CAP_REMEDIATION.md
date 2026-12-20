# 自动评星「连拍上限」可靠性整改方案

- 状态：**已核实，暂不实施**；并入 RC2 修复批次一并处理。
- 基准：分支 `fix/rc1-feedback`，HEAD `1f409c8`（功能锚点 `be8c210`），工作区 `D:/tmp2/_rc1_fix`。
- 性质：只修可靠性，不升级评分系统；不换模型、不改评分公式、不动识别管线。

## 1. 结论摘要

BirdTrace 自动评星（SuperPicky V2 移植）的「连拍组 3★ 上限 2 张」（`burst_capped`，`DEFAULT_BURST_CAP3=2`）**核心逻辑正确、主链路已接通，并非整体失效**；BirdTrace 也不存在 SuperPicky 的「RAW 路径键不匹配」问题——全程以 `photo_id` 关联，不按文件路径建映射。

但存在两处**已复现**的边界缺陷 + 一处防护缺口，根因同源：**自动评星在「连拍分组（regroup）＋鸟种统一（unify）」完成之前就取数**，并自带一段自己重算分组的本地兜底。

| 定级 | 项 | 处置 |
|---|---|---|
| 确定存在（已复现） | 混合 gid：本地兜底 gid（批内作用域）与 DB gid（全库作用域）不一致，同一连拍拆成两个 `burst_id`，各自可留 2 张 3★ | 修 |
| 可复现风险（已复现） | 跨鸟种时序：评星读到 unify 前的旧 `species_code`，异种单帧走 n=1 逃逸上限 | 修 |
| 理论可能但不可达 | `group_lock` 被本地兜底忽略（「批不完整→重试」链无入口）；代码缺口确定 | 一并防护 |
| 没有问题 | 影响范围：只写 `auto_rating` 建议列，不碰 `rating/pick/group_id/group_lock/文件` | 不改 |
| 暂不处理 | 静默吞异常（可观测性）；跨批上限语义（产品决策） | 另议 |

## 2. 代码事实

### 2.1 调用链（逐跳）

1. 导入写照片：`app/core/importer.py:516` → `app/db.py:1073-1083` `add_photo()`（INSERT 不含 `group_id`，新行 NULL）。
2. RAW 配对：`importer.py:923-993` 同名 RAW 行删除，只挂 `raw_path` 到 JPG 主行（`raw_path` 不参与分组/评星）。
3. 识别落库完成：`app/core/worker.py:324` → `app/controller.py:397` `_recognition_done`。
4. 收尾：`controller.py:442-444` 置 `_regroup_pending=True`、`_regroup_unify=True` 并 `start_aesthetic_backfill()`；`controller.py:447` 立即 `_maybe_start_auto_rating()`（**与分组流程并发，这是根因**）。
5. 分组：`start_aesthetic_backfill()`（`controller.py:690-711`）→ 无美学可补时直接 `start_burst_regroup()`（702-703），否则 `_aes_done`（719-733）→ `start_burst_regroup(force=True)`（733）。`start_burst_regroup`（736-755）建 `BurstWorker(unify=_regroup_unify)`。
6. BurstWorker（`app/core/aesthetic_worker.py:91-117`）：`regroup_bursts()` → `unify_burst_species()` → `regroup_bursts()`。
7. 评星取数：`app/core/auto_rating_worker.py:615` `pending_auto_rating(bid)`（`app/db.py:4275-4301`，选 `p.group_id`、`COALESCE(e.dt_original,p.added_at)`、`v.eff_code`）。
8. 本地兜底：`auto_rating_worker.py:662-686`——批内任一行无 `group_id` 时用 `group_bursts()` 补本批空缺；`except Exception: pass` 在 685-686。
9. 指标：`auto_rating_worker.py:688-700` → `compute_row_metrics()`；`burst_id = row.get("group_id") or None` 在 499 行。
10. 封顶：`app/core/auto_rating.py:336-349`——`burst_id is not None 且 rating==3` 按组只留前 `burst_cap3=2` 张，其余降 2★/`burst_capped`。
11. 写库：`auto_rating_worker.py:595-602` → `app/db.py:4303-4313` `set_auto_rating_result()`（只写 `eye_vis/beak_vis/head_sharpness/crop_aesthetic/auto_rating/auto_reason`）。

### 2.2 `group_id` 的来源与语义

- 语义是「连拍组」（`app/db.py:340`、`app/core/burst.py:1-10`），不是查重/场景组。
- 唯一自动写源：`app/db.py:5442-5468` `regroup_bursts()`（**全库**、`WHERE group_lock=0`），用 `COALESCE(dt_original,added_at)` + rank-1 `COALESCE(confirmed_code,species_code)` + dHash，规则见 `burst.py:57-102` `group_bursts()`：按鸟种分流、时间链 Δt≤2s、dHash 汉距≤10、≥2 张才成组、`group_id="g<组内最小 photo_id>"`、单张 NULL。
- 人工写源：拆组 `db.py:2237-2248`（`group_id=NULL, group_lock=1`）、合组 `db.py:2250-2262`（`gid + group_lock=1`）。
- `unify_burst_species()`（`db.py:5475-5560`）：**只处理 `e.dt_original IS NOT NULL` 的照片**（5487-5493，写库侧数据安全护栏——无 EXIF 的 added_at 是导入时刻、整批同秒，纯时间链会误并不相干照片破坏鸟种）；按纯时间链成组、以组内置信最高且 ≥0.5 的 rank-1 帧为胜出帧统一鸟种，人工确认帧（`reviewed=1/confirmed_code`）绝不改写。

### 2.3 五项风险定级（详见核实报告）

1. **混合 gid（确定存在，已复现）**：本地兜底 gid=`g<批内 min id>`（`auto_rating_worker.py:668-684`）与 DB gid=`g<全库 min id>` 不一致，且兜底只补 NULL 行、已有 gid 行保留原值 → 同一连拍出现两个 `burst_id`，`burst_capped` 当成两组，各留 2 张 3★。
2. **跨鸟种时序（可复现风险，已复现）**：`_recognition_done` 里评星与 `AestheticWorker→BurstWorker` 并发；`run_auto_rating_batch` 一开始就 `pending_auto_rating`，拿到 unify 前的 `v.eff_code`。`group_bursts` 按 `code` 分流，异种单帧不写 gid → `burst_id=None` → n=1 小样本规则仍给 3★。另有非时序补充：unify 只对 `dt_original` 照片做，无 EXIF 的错识别连拍即使 unify 完成也不统一，持续漏限。
3. **group_lock 被本地兜底忽略（理论可能但不可达）**：`pending_auto_rating` 未选 `group_lock`（`db.py:4284-4292`），本地兜底不判 `group_lock`。但自动评星唯一入口是 `controller.py:447`，无任何重试/重评调用点（「稍后重试」仅是文案）；评星启动即 `_mark_auto_rating_started`。唯一窄例外：多批并发时后批排队、用户趁排队期间拆组。
4. **静默吞异常（A 类，暂缓）**：`auto_rating_worker.py:685-686` `except Exception: pass`，分组失败无任何可观测信号。
5. **跨批上限语义（C 类，暂不修）**：`pending_auto_rating` 按 `batch_id`，本地兜底/封顶只对当前批；「批内上限 vs 全库上限」是产品决策，不属缺陷。

### 2.4 影响范围（没有问题）

`set_auto_rating_result()` 只写 D8 新增列；`adopt_auto_rating()`（`db.py:4338+`）只在显式点击时对 `auto_rating IN (1,2,3)` 且 `rating=0` 的写 `rating=auto_rating`。临时库端到端实测：跑完评星后 `rating/pick/group_id/group_lock` 原值不变。上述偏差**只落在 `auto_rating` 建议列和内存分组上**，不污染人工星级/分组/照片数据。

## 3. 最小修复方案（2 处，无 DB 迁移）

| # | 文件 | 改动 |
|---|---|---|
| 1 | `app/controller.py` | `_recognition_done` 删掉 `_maybe_start_auto_rating()`（447 行）；改在 `_burst_done()`（757-766 行，regroup→unify→regroup 全部完成后）调用 `_maybe_start_auto_rating()` |
| 2 | `app/core/auto_rating_worker.py` | 删除本地兜底整段（662-686 行），评星直接用 `pending_auto_rating()` 已返回的 `p.group_id`；同步删掉段内注释与 `from .burst import group_bursts` 惰性导入 |

无需 DB 迁移（`photos.group_id` 列已存在，TEXT）。

## 4. 设计五问

1. **分组键唯一且一致？** 删兜底后 `group_id` 只剩唯一写源 `regroup_bursts()`（全库、`group_lock=0`）+ 人工拆/合组；评星只读，不再造 gid。
2. **跨鸟种统一完成后再评星？** `BurstWorker` 内部本就是 `regroup→unify→regroup`；评星挪到 `_burst_done` 后，读到的即统一后的 `species_code` 与最终 `group_id`。
3. **无 EXIF 时间？** 分组本身用 `COALESCE(dt_original,added_at)` + dHash 护栏，无 EXIF 照常正确入组；**物种统一仍只对 `dt_original` 做（数据安全护栏，不改）**。残余见第 7 节。
4. **保护人工锁定分组？** 删兜底后评星路径无任何 `group_id` 写入；`regroup_bursts` 只处理 `group_lock=0`，拆/合组置 `group_lock=1` 不被碰。
5. **不重复评星、不动已冻结批次？** 完全复用 `_mark_auto_rating_started` + `pending_auto_rating`（`auto_rating IS NULL`）+ 单 worker 队列；不新增重评/重试入口。`_burst_done` 里重复调 `_maybe_start_auto_rating` 幂等（内部 `_auto_rating_queue` + `isRunning` 守卫，530-563 行）。

## 5. 实施边界

- **允许**：修混合 gid；修跨鸟种时序；保护 `group_lock`；补对应自动化验证。
- **禁止**：改评分公式/权重/阈值；改 `rating`/`pick` 语义；引入 BioCLIP 等新模型；把批内上限改为全库上限；全库重新分组或覆盖人工分组；重构过片预选。

## 6. 验收清单

1. 已有 DB gid + NULL 行混合的连拍 → 最多 2 张 3★（回归混合 gid）。
2. 连拍内存在错误鸟种帧 → unify 完成后最多 2 张 3★（回归跨鸟种时序）。
3. 无 EXIF 照片 → 仍正确入组（dHash 护栏不误并），`group_id` 非空且正确。
4. 同一画面确有不同鸟种 → 不被错误合并（分组按 species 拆，cap 各自算）。
5. `group_lock=1` 的人工拆组 → 不被兜底重新合并。
6. 普通图片 + RAW/JPG 配对两条路径均正常。
7. 人工 `rating`/`pick`/`group_id`/`group_lock` 不被意外修改。
8. 原有自动评星测试 + 相关回归全绿。

## 7. 待定 / 边界

1. **无 EXIF 残余漏限**：时序修好后，无 EXIF 且被误识别、又恰好满足 3★ 阈值的单帧仍会逃逸 cap（unify 对无 EXIF 不做，属数据安全护栏）。建议接受为已知限制；若需另修，再单列更小的护栏方案，不在本次范围内。
2. **并发波次边界**：并发识别时 `start_burst_regroup` 若因已有 worker 在跑而提前返回（`controller.py:740-741`），需核对「本轮 regroup 已覆盖本批」——实现时由子代理确认幂等触发，必要时 `_burst_done` 里若 `_regroup_pending` 仍 True 则再触发一轮后再评星。

## 8. 来源

- 核实报告（group_id/burst_id 全链路 + 四项边界风险定级）：本会话已完成的两轮只读/隔离构造核实，未改任何生产代码或数据。
- 关联研究：Natviu Studio（`AldreyTC/natviu-studio`，GPL-3.0）与 SuperPicky 的自动评星对比研究——本项修复不吸收 Natviu 的评分公式/姿态模型，仅回归 BirdTrace 自身连拍上限的可靠性。
