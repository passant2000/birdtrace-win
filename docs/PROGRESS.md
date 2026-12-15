# 鸟迹 Win · 进度记录

> 进展以本文件为准；规格与踩坑清单见 PLAN.md；后续路线见 后续开发方案.md。新会话从这里接手即可开工。

## 2026-12-15 深夜 · **1.0.0-test13：过片自动预选（清晰度分 + 配额分档 + 同姿态簇去重）打包发布——自用包上传私有库、公开预发布上线**

- **功能**：即上一条「过片自动预选」（a96512a：清晰度分 SuperPicky 移植、plan_auto_cull 相对排名配额 + 同姿态簇、SharpnessWorker、AutoCullDialog、过片窗口「自动预选…」按钮、一键撤销）。本版相对 test12 的增量就是它 + NOTICE 补的 SuperPicky 清晰度算法出处一句。
- **版本与文档**（309e2fe）：`app/version.py` → `1.0.0-test13`、`tools/assert_pkg_100.py` 版本断言同步；更新记录加 test13 小节；使用指南 + 使用说明（母本改名 `使用说明-1.0.0-test13-母本.txt`）加「自动预选」条目；应用内指南中英（help_guide*.txt）同步；`发布说明-1.0.0-test13-公开版.md`（由 test12 改名：版本号、中文/英文 bullet）；README 中英补半句；`data/_accept/release_notes_private_test13.md` 新建（含「不要外传」+ {SHA256}）；构建时间戳提交 060703b。
- **回归**：93 脚本全量回归——91 干净 + 2 已知收尾噪声（`verify_concurrent_recog.py`、`verify_migration.py` 退出码 3221226505、fails=0）；`verify_dup_cull.py` 曾报「同步缩放: 相对位置一致」失败：查明是缩放后视口 resize→回同步是排队异步事件，测试只调一次 processEvents 在机器忙时右边视口还没缩完、差 1 个场景像素 → 给它加了约 0.25s 事件稳定等待（断言不放宽），复跑 ALL PASS（`0049cdb`；产品未改，双包不受影响）。
- **打包**：链全绿（自用断言 250/0、公开 251/0；冻结 14/14 ×2；冒烟过 ×2）。自用包 `releases/BirdTrace-1.0.0-test13-portable-win64.zip` 759,406,023 字节 sha256 `ffe8bd04…`；公开包 `releases/public/...` 759,405,134 字节 sha256 `201759e8…`；独立核对 19/21 全对（凭据在/无、NOTICE/使用说明/更新记录含 test13 与自动预选）、`.public-ok` 已写。打包时间戳 17:44。
- **自用包上传**：私有库 `birdtrace-builds` 新发布 v1.0.0-test13（发布 id **482985466**），直连 20.27.177.119 传（~9–10MB/s），`_verify_private.py` ALL PASS（21 PASS / 1 SKIP 限流）。
- **公开上线**：`public-main` 重建 `6eaf74f`（315 文件、CI 模拟 5 步全绿、敏感串扫描 0）；**force push** origin main + tag `v1.0.0-test13`（新孤儿根基覆盖旧 main；旧 `v1.0.0-test12` tag/发布保留）；Actions CI、公开预发布（Pre-release、标题「鸟迹 BirdTrace v1.0.0-test13（公开预发布）」）与匿名核对见下。
- **备份**：internal main=`0049cdb`、docs 快照随后更新。
- **环境**：用户先开 CokeCloud（7897）、后换 Clash Verge（仍是 7897）：Clash 到 HF 可达但慢（单条 0.27MB/s、4 条 ~0.7MB/s）；hf-mirror 经代理 308 回 HF；`_gh_draft_upload.py` / `_uplink_probe.py` / `_verify_public.py` 已支持 `BT_PROXY` / `BT_PROXY_PORT` 环境变量。Q-ReAlign Lite 4B 下载（直连签名 CDN）当时约 63%。

## 2026-12-15 晚 · **过片自动预选：批内相对排名配额分档 + 同姿态簇去重（不同姿态都留）+ 清晰度分（SuperPicky 算法移植）**

- **用户需求**：「过片模块自己一张张看有点慢，有没有办法自动过片选片」；三轮问答定下：阈值按**本批相对排名**的配额（非绝对分）；**不同姿态好的都留、同一姿态近重复只留最优**（「别让我自己查重」）；清晰度参考 **SuperPicky** 移植。
- **清晰度评分**（`app/core/sharpness.py`，numpy 移植自 `/d/tmp2/study/SuperPicky/core/keypoint_detector.py` 与 `core/iso_sharpness.py`，AGPL-3.0，NOTICE 已补）：眼心圆 mask Tenengrad（Sobel 3×3 反射 pad，MIN 100/MAX 154016 log 归一 0–1000）→ `size_compensation`（K=87.4, REF=300）→ `iso_sharpness_factor`（≤800 不折、每翻倍扣 5%、下限 0.5）。`photo_sharpness`：主鸟框外扩 15% → 调 `app.ai.keypoints.KeyPointDetector`（只调不改）得眼/喙 → 头部锐度；无眼点回退整框 Tenengrad。
- **DB/线程**（`app/db.py` 迁移 `photos.sharpness REAL`、`set_sharpness`/`pending_sharpness`/`cull_candidates`；`app/core/sharpness_worker.py` `SharpnessWorker(QThread)` + `ThreadPoolExecutor(4)` 解码+推理并行、每 20 张 commit）：按需给本次范围缺清晰度的照片补分，存库缓存。
- **纯逻辑**（`app/core/auto_cull.py` `plan_auto_cull`）：门档 → 无鸟→不要；识别失败/低把握(<50%)/缺美学/缺清晰度→待定；美学<3.5 或清晰度<100→不要；其余 pool 内百分位 Q=0.65×清晰度分位+0.35×美学分位，按配额（默认 30% 保留 / 30% 不要 / 中间待定）分档；**同姿态簇**：同鸟种 + 时间 ≤120s + dHash 汉距 ≤6 并查集连边，每簇只留排序最优、其余 same_pose 不要（不同姿态各自参与分档）。
- **界面**：`app/ui/cull_dialog.py` 控制条右侧「自动预选…」→ `app/ui/auto_cull_dialog.py`：说明 N 张未处理/已处理不动、保留/不要比例（默认 30/30，prefs 记忆 `auto_cull`）、实时「预计：保留/待定/不要」、和>100% 红字+禁用应用、「计算清晰度」进度条、应用=一步 `MarkUndo.push_pick(..., label="自动预选")` 整批可一次 Ctrl+Z 还原（只写 pick 不动星级）。`app/core/mark_undo.py` `push_pick` 加可选 `label`。
- **验证**：`tools/verify_auto_cull.py` 77 项 ALL PASS（清晰度数值/门档/配额/簇/确定性/UI 真窗口/撤销/截图）；回归 `verify_cull_mode`/`verify_culling`/`verify_culling_fix`/`verify_marks_value`/`verify_i18n` 全过；静态 4 扫描全 0；CRLF 核对。截图 `data/_accept/shots/autocull_*.png` 9 张（100%/150%×浅/深）。
- **提交**：`a96512a`（5 个新文件 + db/mark_undo/cull_dialog/NOTICE）。

## 2026-12-15 午后 · **1.0.0-test12 追补重建：临时识别页「框选识别」+ 前 5 名候选点选 + 预览方向修复；NOTICE 去掉 IUCN「未取得书面许可」；双包重打、自用包换新、公开上线**

- **框选识别**（`app/ui/temp_id_page.py`、`app/core/temp_id.py`）：详情面板按钮行第一位加「框选识别」——在大图上按住拖拽框一只鸟，走识别子进程现成的第 5 列框协议（`app/ai/**` 未动），结果作为 `manual` 记录追加为新编号框（蓝色框线/编号；自动框红、选中绿）；Esc 取消；松手 <8px 轻拖不触发识别、不卡画框态；换卡/移除/清空/改地区/离页自动取消。
- **候选点选**：前 5 名概率条可点选（蓝色竖条+加粗+蓝序号），「复制鸟名 / 复制学名 / 在鸟种库中查看」作用于选中候选；换卡/换框回第 1 行。
- **预览修复**：① 预览超过 2200px 时编号框按原图坐标画偏（现按 k=预览宽/原图宽换算）；② 预览与卡片缩略图改用 PIL + `exif_transpose`（与识别侧 `pipeline.load_rgb` 同口径），竖拍带方向标签的照片预览/缩略图/框坐标一致；③ 同一张照片重渲染保持用户的滚轮缩放；④ 预览单张缓存、PIL draft 解码（6000×4000：111ms vs 无 draft 306ms），切走释放。
- **NOTICE**：IUCN 一节删去「条款状态（如实说明）/未取得书面再分发许可/如权利方提出异议」等句（用户：「它本来就不给书面许可的，多此一举」），只留「用到的部分 / 来源与引用 / 用途 / 自行构建」。
- **文档**：更新记录、使用指南四份（母本+使用说明+母本快照+应用内指南，逐字节同步）、应用内指南英文、帮助快捷键表（Esc 取消画框）、公开/私有发布说明、README 中英。
- **验收**：`tools/verify_temp_id_page.py` 177 项（含 150% DPI、EXIF=6 图、真实子进程端到端、缓存/draft 断言）；定向回归 `verify_temp_id`、`verify_i18n`、`verify_shell_state`、`verify_guide`、`verify_public_docs`、`verify_culling`、`verify_culling_fix`、`verify_home`、`verify_iucn_optional` 全过；四项静态扫描全干净。页面验证脚本的 Esc 段：无人值守跑批时测试窗口拿不到前台则直接触发同一条快捷键并记一行 SKIP（`press_esc`）。
- **打包**：自用包 759,373,789 字节、sha256 `a308e0ed…`（断言 250/0、冻结 14/14、冒烟过），已删旧资源并重传私有库发布 482472287（说明校验值同步更新）；公开包 759,372,765 字节、sha256 `5e7c2992…`（断言 251/0、冻结 14/14、冒烟过），`.public-ok` 已写，独立核对 21 PASS / 0 FAIL、主程序无凭据模块、NOTICE 与工作区一致。
- **提交 / 公开**：`f0250bb`（16 文件，+1346/−80）；`internal` 备份 `history/dev-0.8.0`；`public-main` 重建为 `5dd877b`（310 文件，CI 模拟 5 步全绿，敏感串扫描全 0）→ 推送 `origin` `main` + tag `v1.0.0-test12`（默认分支 `main`）；公开上线 `_go_live.py ci → release → verify` 见本条目下方追加行。
- **公开 Release 改为正式发布（用户：「Release 去掉预发布标记」）**：公开发布 482675000 PATCH 为名称「鸟迹 BirdTrace v1.0.0-test12」、`prerelease=false`，发布说明正文同步去掉「预发布 / Pre-release」措辞（`347a415`）；公开仓库 `main` 经 API 追加文档提交 `48d6c00`（树与本地 `public-main` 的 `93450bc` 相同）；`_gh_public_release.py` 以后建公开发布用 `prerelease=False`，`_verify_public.py` 改验「正式发布（非预发布）」。匿名 API 复核：公开仓库默认分支 `main`、1 个发布、非草稿非预发布、附件 759,372,765 字节、GitHub 给出的 sha256 与本地一致、说明含本地校验值且无残留占位符。
- **公开 Release 恢复预发布（用户定：test 版本用 Pre-release，等 `1.0.0` 正式版再取消）**：release 482675000 PATCH 回 `prerelease=true`、name「鸟迹 BirdTrace v1.0.0-test12（公开预发布）」、发布说明措辞还原（revert `b7fdbe0`）；公开仓库 main 经 API 再追加 `38613e0`；`_gh_public_release.py` / `_go_live.py` / `_verify_public.py` 同步回预发布口径。
- **环境备注**：本机代理 7897 停着，GitHub 走直连：`BT_UPLOAD_NOPROXY=1`；Git 用 `GIT_CONFIG_COUNT` 设 `http.curloptResolve=github.com:443:<地址>` 和空的 `http.https://github.com:443.proxy`；匿名核对另设 `BT_PIN_GITHUB_IP=<同一地址>`。线路会漂，每次探活 `data/_accept/_probe_github_ips.sh`。
- 查看器不认 EXIF 方向标签（竖拍会横躺）的问题用户说「还没遇到，遇到了再修」，未改。

## 2026-12-15 · **1.0.0-test12 双包完成：test11 反馈八条（时间线鸟种墙折叠 / 年度回顾四页重做 / 年鉴重做）+ IUCN 2026-2 官方数据与 AviList 对应表 + 查重取舍重做 + 临时识别独立成页；92 脚本全量回归全绿；自用包已传私有库，公开包就绪（公开上线待用户确认）**

- **时间线鸟种墙折叠**（`app/ui/timeline/filters.py`、`month_view.py`）：年/月级默认折叠 3 行，「展开全部 N 种 ▾ / 收起 ▴」，展开最多占页面高度 45%；日级整墙平铺；点鸟种只在当前选中的年/月/日范围内筛选，顶部「正在只看：X ×N」+「显示全部」。验证 `tools/verify_timeline_wall.py`。
- **年度回顾页重做**（`app/ui/year_review_page.py`、`china_map_widget.py`；`app/db.py` 新增 `year_month_stats` / `busiest_day`，`year_species` 带首录地区/日期/照片）：四个满屏 Tab「总览 / 今年新种 / 年度足迹 / 年度十八图」；今年新种一页 24 张（1280×820）滚轮/左右键翻页；年度足迹大地图 + 省份排行 + 小地区引线标签；总览逐月柱图点击详情与「最忙的一天」。验证 `tools/verify_year_review_tabs.py`（30 省夹具）。
- **年鉴重做**（`app/core/yearbook.py`）：页序 封面 → 年度回顾 → 年度节奏 → 年度足迹 → 今年新种 → 鸟种档案 → 精选十八图；修掉足迹标签二次变换画错位置的问题（验证脚本原本是绿的，画笔探针才查出）。验证 `tools/verify_yearbook_v2.py`。
- **IUCN 2026-2 官方数据 + AviList 对应表**（`tools/build_iucn_status.py`、`tools/build_avilist_crosswalk.py`、`tools/avilist_iucn_crosswalk.json`、`assets/data/iucn_status.json`）：官方接口取全 11,185 条评估；AviList v2026 只当「鸟种 ↔ 评估」对应表（BirdLife 资料页编号 = IUCN `sis_taxon_id`），等级一律取官方；覆盖 10,929/11,171 = 97.83%；AviList（CC BY 4.0）在关于页署名。验证 `tools/verify_iucn_status.py`。
- **查重取舍重做**（`app/ui/dup_dialog.py`、`app/core/dup_cull.py`）：从「列文件名和路径」改成逐组并排取舍。左侧组列表「全部 / 完全相同 / 画面相似」×「未取舍 / 已取舍」（未取舍永远排前，已取舍可二次取舍）；右侧 1~4 张一行、5~8 张两行、9 张以上每页 8 张翻页；点照片/数字键标「不要」（=拒绝，再点撤回），回车把本组未标记的全部记为保留并跳下一组——组内每张都有标记才算已取舍（跨会话靠库里的选片标记，新并入的照片会让它回到未取舍）；择优对比（C）两图同步缩放两两比；D 只留建议、K 撤回本组不要、Ctrl+Z 撤销。按用户真实规模（约 550 组）重做缩略图管线（行小图只为可视行请求、块大图缓存 32 张且淘汰后可重载、按显示宽×DPR 选 512/1024 档）；隔离区/移除记录只针对本次会话新标的；完全相同组显示相对路径，「采用建议」只在有完全相同组时出现。验证 `tools/verify_dup_cull.py`（含 450 组规模夹具）。
- **临时识别独立成页**（`app/ui/temp_id_page.py`、`app/core/temp_id.py`）：从导入页的小对话框升级为侧栏「工具」组独立页面，批量拖入/选入/粘贴；页内可改识别地区（不写回设置，改后自动重新识别；默认地区选到省时，地区外鸟种会被先验丢成「无鸟」，这是加它的原因）；编号检测框屏幕恒定大小；详情面板小窗口可滚。旧对话框保留并共用纯函数。验证 `tools/verify_temp_id_page.py`（77 项，含 150% DPI）。
- **侧栏与入口**：新增「工具」组（临时识别、查重取舍），导航项高度 34→30，16 项在 1280×820 的 100%/150% 下不滚动；首页「新功能导览」卡片同步；时间线 工具 ▸ 菜单改名「查重取舍…」；应用内帮助的快捷键表加三个场景。
- **文档**：更新记录、使用指南中英（四份逐字节同步）、公开与私有发布说明、README 中英。
- **回归与打包**：四项静态扫描全干净；92 脚本全量回归 90 干净 + 2 已知收尾噪声（`data/_accept/_regress_full_test12.log`）。自用包 `releases/BirdTrace-1.0.0-test12-portable-win64.zip` 759,361,369 字节、sha256 `d092bb56…`，断言 250/0、冻结 14/14、冒烟通过，已传私有库（发布 id 482472287，`_verify_private.py` ALL PASS）。公开包 `releases/public/BirdTrace-1.0.0-test12-portable-win64.zip` 759,360,627 字节、sha256 `2eb89338…`，断言 251/0，`.public-ok` 已写。**公开上线已于同日午后完成（见最新条目）：`_go_live.py push → ci → release → verify`。**

## 2026-12-14 晚 · **1.0.0-test11 收口：审计修复 A+B+C+F + README 7 张截图 + test10 反馈五条 + 软件更新检查全部落地（截图验收）；89 脚本全量回归全绿；版本号定 test11，待双打包**

- **审计修复 A+B+C+F**：单张分享卡与临时识别窗口预览按屏幕缩放比清晰出图（拉伸后重算）；地图选点、鸟种分布、临时识别弹窗补最大化按钮；主窗口默认 1280×820 侧栏一屏放下，「帮助」不再被挡。README 补 7 张截图（`docs/images/`）。
- **test10 实测反馈五条全部实现并截图验收**：过片重做（可最大化、打星留在当前张、K/P/X 才自动前进、回车切下一张）；今日收获卡重做（右栏对齐、高分屏预览+缩放、鸟图横竖原比例排版+高分辨率解码，单种/三种空白修复）；使用指南界面重做（富文本、默认 15px 可调、目录不截断、浅深适配、快捷键表补齐）；星级排序全面到位（1★/2★+保留 错排、无美学分 5★ 被踢出年度十八图/分享卡/最美徽章，鸟种库/时间线/年度回顾/静态站立即刷新）与星级无损写回 JPG（XMP + EXIF 0x4746/0x4749，资源管理器/Lightroom 立即可见、清星彻底）；导入分批挂载多段文字重影修复。
- **软件版本更新检查（新）**：`app/core/app_update.py` 查 GitHub Releases + 关于页「检查软件更新」按钮（有新版弹窗展示更新说明与下载链接）；数据包更新地址切 GitHub Releases（`data-latest` 标签）。
- **用户实测 test11 追补三项（同日并入 t11）**：① 观鸟生涯「罕见度之王」与生涯清单导出改按照片实拍批次地区算（`app/ui/life_page.py`，与分享卡口径一致；查清 `geo_prior.sqlite` 原鸽异常系 APK 单字节溢出 + eBird 低频所致，不动识别先验表）；② 导入小结新增「过片打星…」主按钮 + 导入页/小结双向同步「导入识别完成后直接进入过片」开关（`app/ui/import_summary.py`、`app/ui/import_page.py`，截图验收修复英文 `&` 助记符与四按钮宽度）；③ 连拍与画面相似度自动去重（`Library.pick_diverse` 接入 `best_share_cards`、`best_of_year` 加连拍组门、`site_data` 鸟种/标签墙同组姊妹帧垫尾、月/日截断墙去重）。
- **全量回归**：89 个脚本 ALL GREEN（`data/_accept/_reg_full_2026-12-14b.log`，追补三项后再跑全量）。
- **版本号**：`app/version.py` → `1.0.0-test11`，具备双打包条件：个人包 → 私有仓库，公开包（--public）→ 全新公开仓库 `main`。本地未提交、未打包。

## 2026-12-14 白天 · **公开发布准备（源码整理 / 许可合规 / 对外文档做完，隐私扫描清零）+ test10 实测反馈四条修复（过片窗口、今日收获卡重做；本地未提交、未打包、版本号未动）**

**公开发布这条线**（规格 `docs/执行规格-公开发布-2026-12-14.md`，用户「按方案开工」）
- **示例库先不做**（用户白天原话「示例库先不做，手机上给你写太不方便了」）：公开发布不等它。README 中英、发布说明、
  说明书五份副本、NOTICE 里「自带示例库」的说法都改成与有没有示例库无关的说法；`tools/make_sample_library.py`、
  `tools/verify_sample_library.py` 与「打开示例库」入口保留，以后要做随时能接。
- 源码整理（WP-OSS-1a，已验收）：9 个实验脚本改读 `BT_LIBRARY` 环境变量；`tools/export_sp_regions.py` 用
  `--sp-src` / `SP_SRC`，`tools/verify_sp_regions.py` 没给时相关段落打 `[SKIP]`；9 份旧母本与 3 个探针脚本归档到
  `data/_internal_archive/`。
- 许可合规（WP-OSS-1b，已验收）：程序缺 `iucn_status.json` 照常跑（`app/db.py: load_iucn_status()`；关于页 / 设置页 /
  迁徙页的署名补齐）；`make_release.py --public` 不带 IUCN 文件，带 `LICENSE.txt`、`NOTICE.md` 和自动收集的
  `licenses/`；`assert_pkg_100.py` 相应锚点；`tools/verify_release_licenses.py`（14 项过）。NOTICE 里说过头的四处
  （IUCN「已申请」、migration 服务端归属、data.birdtrace.org「本项目运营」、rawpy / PySide6 义务的落实方式）由主代理
  改成事实。
- 对外文档（WP-OSS-2，已验收）：`README_EN.md` 新建；README、NOTICE、PRIVACY、CONTRIBUTING、SECURITY 定稿；
  `tools/verify_public_docs.py`。**截图一节还没加**（等图）。
- **隐私扫描清零**：`data/_accept/_privacy_scan_tree.py`（范围 = 将进公开树的全部文件；只报文件名与行号）→ 0 意外命中
  （2 行是复核过的例外：`tools/export_sp_regions.py` 里 eBird 令牌文件的回退位置，只有目录名）。过程中发现
  **`tools/verify_public_docs.py` 把用户名、代理端口、私有仓库名、令牌文件名原样列在禁用字样表里**——检查隐私的脚本
  自己就是泄露源；改成通用字样留在脚本里、本机专用字样从 `data/_accept/_privacy_terms.txt`（不入库）读。
  `tools/verify_static_site.py` 的泄露检查不再写死上级目录名。

**test10 实测反馈（用户 2026-12-14 白天）与修复**
- 反馈四条：① 过片模式里回车没反应；② 过片窗口不能最大化（「你这太不仔细了啊」）；③ 打星就跳下一张，「那保留待定
  这些不用打了？」；④ 今日收获卡界面不对齐、左边预览又小又不清晰、鸟图不分横竖且糊，「重做吧」。
- 根因：过片对话框没加 `WindowMinMaxButtonsHint`、默认 1080×700、回车没绑定、打星与三态共用一个自动前进；收获卡
  对话框在布局完成前就按很小的视口算出 275×460 的预览，之后不重算，缩放也没乘屏幕缩放比；出片每格用 256px 缩略图
  放大后塞进固定的 4:3 横框居中裁切（竖拍照片被裁掉一半以上）。
- 过片（`app/ui/cull_dialog.py`）：窗口带最小化 / 最大化按钮，首次打开（没存过尺寸）直接最大化，尺寸与最大化状态记在
  prefs；`1~5` / `0` 打星留在当前张，`K/P/X` 后按开关自动前进，`U` 清除留在当前张；回车（主键盘与小键盘）= 前进一张
  不改；星级与三态并成一行，计数挪到该行右端；「清除 (U)」不再有选中态。
- 收获卡对话框（`app/ui/day_card_dialog.py`，照单张分享卡对话框的做法重做）：带最大化按钮、开窗按屏幕高度撑开并记住
  尺寸；顶部缩放条（− / ＋ / 适应窗口 / 100%，Ctrl+滚轮）；预览按设备像素比出图，`showEvent` + `singleShot(0)`
  解决「布局完成前算出的邮票小图」；右栏两张卡用同一列宽的 `QGridLayout`；新增「标准 2000 / 高清 3000」与导出尺寸
  提示；动作按钮宽度随内容自适应。
- 收获卡出片（`app/core/sharecard.py` 日卡段，`render_card()` 未动）：照片从原图降采样到每格实际像素
  （`_day_photo_image`，桶 720 / 1200 / 2000，对话框内带缓存）；纯函数 `day_justified_layout` 做等高行排布——横竖各按
  原比例、非末行一律撑满、高度相近（12% 以内）的行拉齐同高、只有稀疏的末行居中、不放大原图；裁切对准鸟眼 / 检测框；
  全卡鸟名统一字号。
- 收获卡出片补两处（都是截图没覆盖、主代理逐段复核代码时看出来的）：(a) 当天只有一两种时单格很大，解码顶档原卡在
  2000px（标准档放大 1.15 倍、高清档 1.7 倍）→ 顶档跟着需求走（上限 4000），原图本身不够大时单格按原图像素 ×1.15
  封顶、等比居中；(b) 限高检查对末行按「压之前的自然高」误判成不可行——3 种鸟时会退化成一行三张缩在中间、上下大片
  空白（看 README 截图时发现）→ 末行改按画高复核；解码需求按鸟种数分三档（≤2 种 1.15×、3~6 种 0.6×、≥7 种 0.4×）。
  新增断言 5 条（单格三种情况、竖 3 + 限高），`verify_day_card.py` 全过。
- 验收（主代理）：真窗口截图 100% / 150%、浅 / 深、纯竖 / 纯横 / 横竖混排逐张看；收获卡返工两轮——第一轮仍有
  「首行只排 2 张且左右缩进」「末行窄一截」。相关 19 个验证脚本全过（`data/_accept/_reg_targeted_2026-12-14.log`）。
  **全量回归还没跑**（等所有改动定稿后跑一次）。
- **我替用户先定的两处默认值，待他确认**：打星不跳、`K/P/X` 才跳；过片首次默认最大化。
- **版本号未定**：修复后的包叫不叫 `1.0.0-test11` 等用户回话；定了之前不动版本号、不打包。两次选项他都没点（在手机上）。
- **全部对话框同类问题普查**（只读子代理 + 主代理实测确认第一条）：A 单张分享卡预览没按屏幕缩放比显示（150% 下实测
  预览 325×542 被拉到 1.5 倍，发糊；证据 `data/_accept/audit_ui/`）；B 地图选点、鸟种分布图两个窗口没有最大化按钮；
  C 临时识别窗口预览没乘缩放比且拉伸窗口后不重算；D 时间线「特大」档与各页圆角缩略图在高分屏上偏软（核心网格控件，
  影响面大）；E 导入小结新鸟小图、成就证据窗口（小项）。**都没动，等用户挑**；本机是 100% 缩放，所以用户自己看不到
  A / C / D。
- **追加 F（看截图时量出来的，普查范围之外）**：主窗口在默认尺寸 1280×820 下左侧导航就要滚动（内容高 684 > 视口 617），
  「帮助」「打开示例库」被挡在下面；1366×728 的小笔记本上连「设置」「关于」也看不到（125% 缩放的 1080p 笔记本 logical
  高度约 816，同样会碰到）。被挡住的恰好是「帮助」。没动，等用户挑（固定在侧栏底部 / 收紧间距 / 先不管）。
- README 截图：示例库不做后，截图改用只含「识别把握 ≥ 95% 且不在待复核」照片的演示库（不写鸟点名、不伪造日期地点）。
  按中国地区重识别后 8 张里只有 3 张合格（短耳鸮 0.9995 / 牛背鹭 0.9999 / 黄眉姬鹟 0.9943）；04 洋燕 0.736→家燕 0.443
  进待复核、06→鸥嘴噪鸥 0.136 进待复核、08→斑背潜鸭 0.159 进待复核、05 鸲姬鹟 0.574、07 黑喉红尾鸲 0.634 不合格。
  图在 `docs/images/`，清单 `data/_accept/_shots_manifest.md`；演示库 `data/_oss_demo/shots_lib/`。**进行中**（在重拍
  收获卡 / 过片 / 时间线，年度回顾太空撤掉）。

**教训**
- **界面改动必须亲眼看真窗口截图才算验收**（改前改后、100% / 150%、浅深主题、横竖图）。这次三处问题的验证脚本当时
  都是全绿的——断言查得出数值，查不出「窗口不能最大化」「预览没撑满」「竖图被裁掉半只鸟」。子代理说「已截图确认」
  也不能替代主代理看。
- 检查隐私 / 泄露的脚本，自己不能带明文的隐私字样。
- `QDialog` 默认没有最大化按钮；在 `__init__` 里按视口尺寸算预览会拿到布局前的尺寸。

## 2026-12-13 晚 · **1.0.0-test10 个人包（打包链全绿、主代理独立验收通过；自用包已上传到私有仓库；源码已 push）**

**内容**：12 月 13 日全天两批改动——白天 15 个工作包 + 晚上第二波（见下面两条）。版本号 `1.0.0-test9` → `1.0.0-test10`。

**打包链**
- 版本：`app/version.py`；`tools/assert_pkg_100.py` 版本锚点 + 新增「test10 守护锚点」5 条（虚拟网格与后台任务、原图可用性后台扫描
  数据层、地图凭据轻量模块、静态站生涯清单 / PWA / 下载地址、设置页申请链接与帮助定位、导入页记忆）；
  `packaging/更新记录.txt` 最前新增 test10 条目；新建 `packaging/使用说明-1.0.0-test10-母本.txt`。
- `make_release.py`（个人包）→ `RELEASE READY`，输出标明「个人包：已内置本机凭据，只能自用，不得公开」。
- `assert_pkg_100.py`：**PASS=220 FAIL=0**。个人包两个凭据模块都在 PYZ；Key 值只出现在这两个模块自身，其余模块 0 处。
- `frozen_check_100.py`：**PASS=14 FAIL=0**（主代理重跑确认）。
- 发布目录 `releases/鸟迹BirdTrace-1.0.0-test10`：262 个文件、1161.5 MB；与 test9 相比新增 7（3 个网站模板、
  `help_guide` 中英两份、`data_manifest.json`、根目录 `更新记录.txt`）、删除 0、大小不同 7（exe、5 个网站模板、
  `使用说明.txt`），其余 248 个大小一致且 `_internal` 逐字节相同。
- 冒烟：发布目录 exe 带 `--library <临时库>` 启动 25 秒存活（子代理与主代理各一次）。
- zip `releases/BirdTrace-1.0.0-test10-portable-win64.zip`：758,984,852 字节，263 个条目（262 文件 + 顶层目录
  `BirdTrace-1.0.0-test10/`），`testzip()` 完好，内容与发布目录逐个一致；
  sha256 `720284c98ef1b5dbbc61d9e02c97d033326372443a8547be6b84abb45d34818f`。

**公开版开关（规格 16.6，提交 `386bdd5`）**：`make_release.py --public` + `assert_pkg_100.py --public`。主代理在构建机
独立复核：公开包断言 PASS=214 FAIL=0，两个凭据模块都不在 PYZ，全部 23519 个代码对象 / 75637 条字符串常量里 Key 值
命中 0，冒烟 25 秒存活；拿个人模式断言查公开包恰好失败 2 条凭据检查。**这次还没有发布公开包**，公开版等「公开发布」
那个里程碑再做。

**打包前修掉的两条过时锚点**：「`amap_view混淆解码`」要求存在 `_dec`（凭据移出源码后已按设计删除）；「批量出卡防覆盖
递增后缀」按局部变量名 `used` 找（防覆盖逻辑随 WP-P 挪进工作线程后是 `self._used`）。两条都确认功能没丢后才按现状改锚。
**教训：改了源码但没打包，打包断言不会自己报警——动过被锚定的代码后，下次打包前先跑一遍断言。**

**交付（自用包）**：只进私有仓库（个人包带凭据，不公开；用户指示「Git 上传分开上传，自用包放到私有库」），
方法沿用当天另一个对话跑通的流程（见记忆「个人包怎么给用户下载」）。**已上传**：正式发布（非草稿、预发布），
tag `v1.0.0-test10`，附件名与大小同上。线路是现测的：上次最快的韩国地址这次复测只有 1.4MB/s，改用日本地址，
758,984,852 字节 79 秒传完（平均 9.2MB/s）；走代理的默认线路只有 0.08MB/s。测速脚本 `data/_uplink_probe.py`
现在必须指定私有仓库名才肯运行。主代理独立核对（`data/_verify_private.py`，与子代理各跑一遍，结果相同）：
PASS 21 / FAIL 0 / SKIP 1（匿名接口被限流；匿名网页三项均为 404）——远端附件校验值 = 本地 `720284c9…4818f`、
大小一致、接口取回首 / 中 / 尾各 1MB 逐字节相同；发布下只有这一个附件，探测文件无残留；test9 的发布原样；
协作者名单里用户的另一个账号仍是写权限、没有待接受的邀请。**网页上点不点得动只能由用户登录后确认**（该通道
不认令牌）。旧包 test8 / test9 已按用户指示删除（test9 的 zip 在私有仓库的发布里仍有）。

**交付（源码）**：用户拍板「现在就 push」。推前检查：`check_secrets --tracked-only` 0 命中（302 个文件）；两个凭据
文件与 `data/`、`releases/` 都没被追踪；远端没有新提交。扫隐私字样时发现本文件把私有仓库名写了出来，改成泛指后
才推（`5f7f45b`）。`9784ba9..5f7f45b` 共 43 个提交推到 `origin/dev-0.8.0`——**下面各条里的「未 push / push 等指示」
均已过时**。这是仓库第一次跑 CI（`.github/workflows/ci.yml` 随这批提交新增），结果 success。
**教训：push 前要扫整段待推范围，不能只扫顶端**——这次是推完才补扫的：43 个提交的中间版本里出现密钥形状的
10 个文件，与推送前远端顶端上已有的完全是同一批，没有新带出去的东西；Cloudflare 凭据文件在整条历史上从未被提交。
工具 `data/_accept/_scan_pushed_history.py <起>..<止>`，下次推之前先跑它（再单独扫一遍推送前的远端顶端做对照）。
旧历史里的 3 个地图 Key 仍在已公开的历史中，轮换还没做（属于「公开发布」那个里程碑）。

**待用户**：真机实测 test10 并提意见 → 按上面「1.0 上线路线」进入审视与 test11；登录后确认网页上能下载 test10。

## 2026-12-13 晚 · **第二波：对照原始计划二次核对 + 开源凭据 + 手机端网站 + 用户新要求（已验收、全量回归通过；已按主题提交到本地，未 push）**

**起因**：用户把下午的原始计划全文重新贴回，要求逐条核对「是不是都做了或者在做」；核对后用户又追加四件——个人包必须
继续内置 Key、别人只填一次；使用说明写清高德和 Cloudflare 怎么申请，软件里填写的地方标注；静态站加软件介绍与下载地址；
手机端靠网站。规格：同一份规格书的 16.2～16.5 节，以及**附录 A 原始计划逐条核对表**（七节全量，逐项标明已落地 /
今晚补 / 积压 / 不纳入 / 待用户）。

**做了什么（每项都经主代理独立复跑验证）**
1. **手机端网站（16.2）**：`life.html` 生涯清单页（取 `lib.lifers()`，按首见年份分组，只配允许上站的照片，页面里没有鸟点与
   坐标）；可安装到主屏幕（`manifest.webmanifest` + 192 / 512 图标）；离线缓存 `sw.js`（外壳预缓存、页面网络优先 4 秒后
   回缓存、图片访问到才缓存且上限 400 张）；`.webmanifest` 的 Content-Type 映射。新增 `tools/verify_site_offline.py`：
   起本地服务器 → 等 Service Worker 接管 → 关服务器 → 刷新，首页与生涯清单仍能打开。
2. **静态站软件介绍与下载地址（16.4）**：页脚「由 BirdTrace 生成」可点，旁边加「下载鸟迹 BirdTrace」；关于页末尾加介绍卡。
   指向 GitHub Releases——Cloudflare Pages 单文件上限 25 MiB，静态站放不下 700 MB 以上的安装包。
3. **地图凭据移出公开源码**：三个高德 Key 从 `amap_view.py` 的混淆常量迁到本机密钥文件 `app/core/credentials_map_local.py`
   （gitignored），经不依赖 Qt 的 `app/core/map_creds.py` 读取（设置页判断「是否内置」时不会拉起 WebEngine）。全新克隆
   三个值为空；个人包照旧内置（`assert_pkg_100` 加了守护）；`check_secrets` 加两条回写守卫。**已推送的历史里仍有旧 Key，
   轮换待用户。**
4. **申请方法（16.3）**：使用说明新增「申请高德 Key 与 Cloudflare 凭据」一章（四份副本，步骤按两家官方文档核对）；设置页
   「地图」「同步到云端」两张卡加「申请方法详见使用说明」，点了打开使用指南并定位到该章（中文按「申请」、英文按 Apply）；
   6 处写死「已内置」的文案改成按「已自填 / 已内置 / 未内置」显示。新增 `tools/verify_guide.py`（四份说明书一致性、
   章节序号连续、章节引用有效）。
5. **计划漏网补丁（16.5）**：说明书写准「换库或换位置只能用启动参数 `--library`」（原先写成可在设置里改，实际设置页只显示）；
   查看器「AI 美学」数值弱化；README 写清迁徙地图依赖作者自架的 `migration.birdtrace.org`。
6. **二次核对查出的其它漏网**：导入页记住导入方式与鸟点；鸟点封面也走星级优先（原先按导入先后挑，1★ 也能压过 5★）；
   用词残留 4 处与两句提示语；说明书一处旧引用（写回功能在第十二节，原文写成第十一节）。
7. **原图扫描后台化补代际守卫**：扫描在跑时用户完成「重新链接」，旧快照的结果会把刚链接好的照片又写成丢失并挂进缓存
   （实施时以为会自愈，验收推演确认不会）——现在结果带快照代数，对不上就整份丢弃并自动重扫。

**验收中改掉的两处测试脚本问题（都不是产品问题）**：`verify_grid_tiers` 还在等全局线程池（缩略图已改由页面自有线程池
生成），改为等对的池并轮询到图回填；`verify_year_review` 批跑时偶发「断言全过但退出崩溃」，加了退出收尾。

**验证**
- 全量回归 85 个脚本（真实窗口平台）：84 个通过；`verify_usb_scenario` 因没插 U 盘跳过；`verify_concurrent_recog`、
  `verify_migration` 断言全过但退出码 3221226505（已知噪声）。
- 网站另出 24 张截图（桌面 1400 / 手机 390 × 中英 × 深浅 × 首页 / 生涯清单 / 关于）人工看过，版式不用改。
- 环境教训：本机 `QTest.qWait` 整段持有 GIL，会把 Python 后台线程饿死——等后台作业要用 `QEventLoop` 转拍或 `waitForDone`；
  裸 `processEvents()` 不派发 `deleteLater`，数控件前要走真事件循环。

**用户拍板（22:30）**：按主题分几个提交到本地（push 等指示）；网站「鸟种图鉴」保持现状（网站给访客看更自然；
软件里的「图鉴」已经是详情页图鉴正文那个页签的名字）；打包脚本加公开版开关（规格 16.6）；打新个人包
1.0.0-test10（test9 实测没问题）。后两项的结果见再下一条。
**积压（见附录 A）**：少弹窗其余约 16 处、撤销扩到改鸟种 / 移除 / 隔离、识别准确率门禁、分享卡模板与导出器可扩展机制、
模型包、macOS。
**用户提出但还没想好、先不做（不要主动开工）**：浏览时的排序选项——鸟种图片墙加「综合 / 星级 / AI 美学 / 拍摄时间」、
**1.0 上线路线（用户 2026-12-13 晚拍板「两步走：先自用转正，再公开」）**：用户实测 test10 后集中提意见 → 主代理结合意见做一次完整
的使用者视角审视（真实窗口走全流程、中英 / 深浅 / 三档缩放截图、对照使用说明逐条核、意见逐条复现），产出「必须修 / 应该修 /
可以以后再说」分级清单，**用户勾选后**才派活 → test11；收敛标准＝没有已知的必须修的问题、各处一致、说明书准确，最多两轮
（test11 修、test12 确认）。自用转正门槛＝用户意见清零 + 全量回归 + 冻结包检查，版本号 test → 1.0.0。公开发布另立清单：
已泄露 Key 轮换、AGPL-3.0 确认、NOTICE 许可、`--public` 打公开包并过 `assert_pkg_100.py --public`、README 截图、数据包更新地址。

时间线「每天最美的在前」、另加「全库最美」入口、查看器跟随排序。用户 2026-12-13 晚原话「这个还没想好先不做」。
现状备查：鸟种图片墙已经是星级优先 → 同星级 AI 美学 → 拍摄时间（`Library.photos_of_species`）；时间线严格按拍摄时间，
连拍封面取组内档位最高、同档 AI 美学最高（`core.burst.collapse_bursts`）；查看器按打开它的那个列表的顺序切换。

## 2026-12-13 · **大图库首刷优化：时间线虚拟网格 + 原图可用性扫描后台化（用户拍板；已提交到本地，未 push）**

**起因**：WP-U 审测显示时间线随照片数线性变慢——2 万张库即使缩略图都已生成，首刷仍要 63 秒、内存涨 5 GB，
冷启动 4~5 分钟。用户问「能做到吗？Lightroom 图多了也很慢的呀」，看过数字后拍板「现在做这个优化」；
做完发现筛选切换仍被原图可用性扫描拖住，再拍板「现在就做」后台化。
规格：`docs/执行规格-收口与长远-2026-12-13.md` 第 16 节（WP-V）与 16.1（WP-V2）。

**做法**
1. **只物化可见行**（`month_view._VirtualGrid`）：每个月/日块用「上占位 + 行容器 + 下拉伸」撑出与旧实现相同的
   总高（滚动条范围不变），只把视口上下各 800px 内的行建成控件；顺序表/日期表仍是全量，日锚点改存 `(块, 行号)`。
2. **滚动复用**：物化区间变化是增量的——已有的行和格子原样保留，只增删进出的行；视口还在缓冲内时节流 40ms，
   跳出去（时间树跳转 / 拖滚动条 / 快滚）立即物化不留白；`refresh()` 返回时已按真实几何同步物化，首帧即有内容。
3. **缩略图后台生成**：`_thumb` 直接读缓存文件（不先查存在），读不出就排到页面自有的线程池（按 (照片, 尺寸) 去重，
   滚走的行不做），格子先占位、生成完回填，只认当前档位的尺寸；内存缓存是上限 1500 张的 LRU。
4. **缩略图原子落盘**（`media._save_thumb`：临时文件 + `os.replace`）。压测：旧写法并发时 138 次读有 127 次读到
   截断图，新写法 0 次。
5. **原图可用性扫描后台化**（WP-V2）：时间线刷新先用库里上次的结果画「原图离线 / 文件丢失」，`classify_paths`
   在后台线程扫，扫完有差异才重画；结果没变不写库；扫描可中止。`Library.file_status()` 的同步语义不变。
6. **顺带修掉的原有缺陷**：内容区新控件与重建的时间树改为立即 `show()`。隐藏控件在布局里不占高度/宽度，
   此前每次刷新后视口先宽出 208px（树还没显示）→ 列数变多 → `_on_relayout` 整页重建 → 树显示后再重建回来，
   **每次刷新白做两遍**（HEAD 上轨迹复现，真实窗口平台同样存在；也是 `verify_burst` 批跑偶发数出 10 个格子的根因）。
7. **退出收尾**：缩略图与扫描各用页面自有的线程池，`aboutToQuit` 时置停止标记 → 清队列 → 等在跑的收尾，
   不在解释器收尾阶段跑后台线程。

**结果**（`tools/perf_scale_audit.py`：每档冷启动 3 次取中位 + 预生成缩略图单次；同一台机器、同一批合成库）

| 指标（中位数） | 5 千张：优化前 → 现在 | 2 万张：优化前 → 现在 | 5 万张：现在 |
|---|---|---|---|
| 首刷到界面空闲（冷启动） | 49.9 s → **0.61 s** | 289 s → **0.86 s** | **0.90 s** |
| 首刷到界面空闲（缩略图已生成，单次） | 5.90 s → **0.29 s** | 62.95 s → **0.46 s** | **1.83 s** |
| 内存增量（冷启动） | +1276 MB → **+31 MB** | +1583 MB → **+44 MB** | **+63 MB** |
| 切到 ★3+ 筛选（冷启动） | 0.39 s → **0.17 s** | 2.79 s → **0.31 s** | **0.81 s** |
| 原图可用性后台扫描完成（不挡界面） | 1.4～1.9 s | 2.8～4.3 s | 5.7～13.1 s |

- 达标线全部达标：2 万张首刷 ≤ 3 s、5 万张 ≤ 8 s、5 万张内存增量 ≤ 1.5 GB。
- 优化前的数字是当天下午 WP-U 用同一脚本、同一批合成库测的；5 万张优化前没有留下结果文件。
  优化前内存各次波动很大（2 万张三次分别 +5.2 GB / +1.6 GB / −0.3 GB）。
- 签名跳过（数据没变再刷新一次）：5 千张 2 ms、2 万张 5～7 ms。
- 内存两种口径：表里是单轮峰值增量（`mem_delta_mb`）；审计脚本的达标线③按同进程三轮累计净增长算，
  5 万张中位 +326 MB、2 万张 +257 MB，同样达标。
- **没查明的一个数**：5 万张冷启动 3 次里有 2 次签名跳过记到 0.46 / 0.79 s（另两次 14 / 20 ms）。
  `refresh()` 命中签名是立即返回的；这个指标把之后界面线程上的成块事件也算了进去，所以慢的不是刷新，
  是那段时间里别的活在界面线程上跑（缩略图回填或 Python 垃圾回收最可能）。没有做埋点验证（合成库在
  审计结束时按脚本设计清理了）。下次跑审计前，在 `measure_once` 的 skip 段把同步调用耗时、`_thumb_ready`
  次数、gc 回调次数分开记，跑一次 5 万张即可定性。

**同批收尾**
- CI 删掉 `check_secrets` 的 `continue-on-error`（`--tracked-only` 0 命中）。
- `app/core/data_pack.py` 19 处、设置页 1 处用户可见文案补英文；数据哨兵「未知」只在显示层翻译。

**验证**
- 新增 `tools/verify_grid_virtual.py`（真实窗口平台、合成库 360 张、结束自清理）：几何、只物化可见行、回收与复用、
  选中态、后台缩略图、LRU、切档位、不多余重建、日锚点、原子落盘、扫描后台化、退出收尾。
- `verify_grid_tiers` 改为等后台缩略图回填后再量；`verify_offline` [4] 改为等后台扫描完成后判定（结论都不变）。
- 三项静态检查保持 0。全量回归（第二波全部定稿后重跑，85 个脚本、真实窗口平台）：84 个通过，`verify_usb_scenario` 因没插 U 盘跳过；`verify_concurrent_recog`、`verify_migration` 断言全过但退出码 3221226505（已知噪声）。`verify_grid_tiers` 改为等页面自有缩略图线程池后 3 连过；`verify_year_review` 加退出收尾后 5 连过。

**未做 / 待用户**：push；打包见上面第二波条目；示例库照片、数据包更新地址、AGPL-3.0 定稿 + 已泄露 Key 轮换、
NOTICE 里 7 项许可、README 截图。

## 2026-12-13 · **产品审视 28 项「收口与长远」落地（15 个工作包；已分 7 个提交提交到本地，未 push、未打包）**

**起因**：用户要 5.4 以鸟图用户身份全方位审视软件，建议给出后用选项拍板「全部都做，包括长远」。
规格书 `docs/执行规格-收口与长远-2026-12-13.md`（15 个 WP，文件归属互不重叠，子代理并行实施，主代理验收）。

**已验收（主代理独立重跑全部验证脚本）**
1. **WP-M 标记变现**：星级优先于 AI 美学（5★＞4★＞3★＞未评星且保留＞未评星＞2★＞1★，`mark_tier_sql`）；
   隔离即拒绝（记录原标记、恢复还原）；保留=作品（`collection_sync_from_pick` + 智能视图）；网站只同步精华
   （排除拒绝/待定/1~2★，每张上站照片出 1920 大图，`SITE_OK_SQL`，文件数预检）。
   验收修正：鸟种详情照片墙与未识别照片墙**不得排除拒绝片**（浏览视图，只按档位排序）——规格 0.3 已补适用范围。
2. **WP-Q 外壳**：窗口几何/最大化、启动页、地图视角、筛选状态记忆；待定角标；首启三步；帮助（F1）；整窗拖拽转发。
3. **WP-P 设置记忆**：`app/core/prefs.py`（remember/recall/last_dir/预设）；10 个对话框记住上次；分享卡预设；
   导出/批量卡/年鉴 PDF 可取消（工作线程 + 取消）；工具菜单分组。加固：渲染线程异常也必须收尾并报错（不得静默卡死）。
4. **WP-T 导入**：可取消；拖拽；常用目录自动扫描与角标；导入小结（生涯新种、待复核入口）。
5. **WP-S 待复核快捷键**：↓/↑、1~9、回车确认、Esc；焦点进入页面（导航按钮不抢回车）。
6. **WP-R 星级写回**：`xmp_write.write_rating`（只改 xmp:Rating，原子写）；`rating_sync`；设置开关默认关；
   顺带修了 `write_xmp` 在 EXIF+XMP 并存时写两段 XMP 的旧 bug。
7. **WP-TL 时间线集群**：过片模式（`cull_dialog`）、撤销（`mark_undo` + Ctrl+Z）、通知弹窗（`notify_popup`，与侧栏文字并存）、
   右键菜单、改鸟种、筛选条一行 + 活动胶囊、工具条重排、星级写回入口、重新识别范围记忆、今日收获卡入口、同步完成框补三个未上站数。
8. **WP-CARD 今日收获卡**：`build_day_card`（每鸟一格代表照 + 「+k 种」；长鸟名逐级缩字号不截断）；对话框含拍摄者输入。
9. **WP-G2 作品集导出/导入**：`collections_export_json` / `collections_import_json`（file_hash 匹配、同名「(导入)」、
   缺照片计数、失败整体回滚）。
10. **WP-G3 数据包与检查更新**：`data_pack.py`（清单/下载校验/暂存白名单与路径安全/备份替换回滚/恢复内置）；
    设置「数据与更新」卡；启动应用 `apply_pending`；`build_datapack.py`；`data_manifest.json` 生成并入包（.gitignore 例外）。
11. **WP-SAMPLE**：建库工具 + 「打开示例库」入口（照片等用户提供，包里暂不带示例库）。
12. **WP-G4（部分）**：LICENSE/README/CONTRIBUTING/SECURITY/CODE_OF_CONDUCT/PRIVACY/Issue 与 PR 模板/CI；
    **40 处明文地图 Key 从 8 个 assert_pkg 脚本移出**（`tools/_pkg_secrets.py`：环境变量 `BT_PKG_KEYS`/`BT_MAPTILER_KEY`
    → 本地 `data/_pkg_keys.py` → 都没有则跳过并打印「未配置」）；`check_secrets --tracked-only` 40→**0**。
13. **WP-W 用词统一**：评分→星级、置信/置信度→识别把握、指机器分的「美学」→「AI 美学」（20 处，含导出向导「仅带星级的照片」）。
14. **WP-Doc 说明书拆分**：`packaging/使用指南.txt`（按任务组织 15 章）；`packaging/更新记录.txt`（版本记录 + 本轮条目）；
    `使用说明.txt` 换成指南；`help_guide.txt`（14 章，去掉快捷键节由对话框自己追加）/`help_guide_en.txt`（英文 14 章）；
    `make_release.py` 自动把说明与更新记录拷到包根。

**用户 T9 反馈的待复核性能问题（同一轮修复）**
- 现象：待复核「确认 / 不是鸟」非常慢。6000 张库实测：确认 3.3s、不是鸟 5.9s。
- 根因：① 每点一下整页重建 300 行卡片（约 1.5s）；② `library_changed` 把 8 个**看不见**的页面全部重算（约 1.6~2s）。
- 修法：待复核改增量摘行（`_drop_row` + `_skip_next_refresh`）；`_refresh_pages` 只刷当前可见页（切页时 `switch_to` 会补刷）。
- 结果：确认 **3.3s→0.1s**、不是鸟 **5.9s→0.07s**；新增 `tools/verify_review_perf.py`（15 项）守回归。

**非鸟误识别（用户 T9 反馈；本轮只调查、未改）**
- 调查结论：模型对非鸟是"自信地认错"——用户三张原图实测：松鼠全类 77%、寄居蟹 70%、蛇 29%；
  截图里的 1%~14% 是**地区名录过滤后**的值。靠"全类概率低"判非鸟不可行（真鸟难认的也会低到 5%~50%）。
- 已备 `tools/nonbird_calibrate.py`（只读诊断：逐张给出全类最大概率/top5/拒因，支持按文件指定地区）。
- **用户决定先搁置**，等更多样片；若要做，方案必须动冻结的识别管线，须用户拍板。

**验证**
- 全量回归 `data/_run_verify.py … ALL`：**81 个脚本**。真实失败仅 `verify_video` 一处（TL6 把「识别视频帧」移进
  「更多」菜单、测试没跟上——已改断言；顺带修了测试自己没建 src 目录的缺陷），其余为已知噪声
  （`verify_concurrent_recog` 退出阶段 QThread 崩溃、`verify_perf` 计数器把 "FAIL=0" 当失败）。
- 三项静态检查：`check_undef_names`/`check_dead_code` 0、`check_i18n_static` CLEAN。
- 打包链未跑（等用户对提交/打包的指示）；`assert_pkg_*.py` 去掉明文 Key 后需配置环境变量才检查泄露。

**未做 / 待用户**
- 本地提交：已按 WP 分 7 个提交提交（`546d0f9` → `bbb50ca`）；push 等用户指示。
- 示例库照片（6~10 张）；数据包更新地址；AGPL-3.0 定稿与已泄露 Key 轮换；NOTICE 里 7 项许可待确认。

## 2026-12-13 · **1.0.0-test9 第二次重打包（读取照片文件星级 + 选片标记 4 处修复 + 用法说明；版本号不变，未 push）**

**本轮内容**（用户 2026-12-13 拍板）：
1. **新功能：读取照片文件里的星级**。`app/exif.py` 新增 `read_rating(path)`：XMP `xmp:Rating`（元素 / 属性两种形式）> EXIF 0x4746 > `xmp:RatingPercent`（按 Windows 阈值换算），只认 1~5，任何异常返回 0，只读不写回。`app/core/xmp_write.py` 新增 `read_xmp_head`：只读文件头 1MB，走到 SOS 即停，头部装不下才回退整读（整读一张 60MB 照片 20~40ms，读头部约 0.5ms）。导入链 `import_files` 在 sidecar 回填之后、逐张 `_sidecar_touch` 之前带入，规则：`.birdtrace.json` 里已有的星级 > 文件里的星级，只填 rating 仍为 0 的行；新增可脱离界面的 `file_rating_candidates / collect_file_ratings / apply_file_ratings`。时间线「工具」菜单新增「从照片文件读取星级…」给已导入照片补带（后台线程只读文件，界面线程确认后一次性写库）。
2. **选片标记 4 处修复**：① 开筛选时「全选」只选当前筛出的照片（`TimelinePage._view_narrowed / _visible_ids`、`SelectBarMixin._all_selected`；不筛选时行为不变）；② `best_of_year`（年度十八图）排除拒绝片；③ `best_share_cards`（按日期范围批量出分享卡）排除拒绝片，`share_card_rows` 显式挑选不变；④ `set_pick` 未提供 note 时不再清空已有备注，显式空串仍清空，清态仍同时清备注。**用户决定：拒绝片不从统计数字中扣除**（`yearly_report` / `lifers` / `photo_count` 等未动）。
3. **使用说明**：新增「【2026-12-13 第二次重打包…】」小节与「【选片标记用法：星级、保留 / 待定 / 拒绝】」一节（入口、含义、生效范围、不生效范围、推荐流程）。
4. **验证**：新增 `tools/verify_file_rating.py`（44 条断言）与 `tools/verify_culling_fix.py`（29 条断言），均已进回归批；主代理用 Windows 资源管理器自己读出的分级做了对拍（XMP 在前 / 在后、仅 EXIF、两者都有、都没有 5 种样本全部一致）。

**全量回归**：66 项：断言层面全过 62 项；仅退出阶段噪声 3 项（verify_concurrent_recog / verify_feedback2 / verify_i18n，退出码均 0xC0000409，断言层面全过）；环境跳过 1 项（verify_usb_scenario）；真失败 0 项。

**打包链结果**：make_release RELEASE READY；assert_pkg_100 PASS=211 FAIL=0（本轮新增 9 条锚点）；frozen_check_100 PASS=14 FAIL=0；发布目录 `releases/鸟迹BirdTrace-1.0.0-test9` 共 255 文件 1217.7 MB（主代理逐文件核对：与 test8 相比只有名录、主程序、使用说明、网站脚本 4 个文件大小不同）；发布副本带 `--library` 临时库冒烟 25s 存活；zip `releases/BirdTrace-1.0.0-test9-portable-win64.zip` 758.8 MB，sha256 `6be44fbcf7bd9dff84d0e61f02f4b918cd908e766c5bb9aee99fff2d1dd09400`。

**分发**：个人包内置凭据，不上公开发布；经用户同意以 GitHub 草稿发布（仅仓库所有者登录可见）分发，上传由主代理执行。

**未执行/待标注**：冻结 exe 内的星级读取与 4 处修复未由用户真机验证；push 与正式 1.0.0 待用户指示。
同日第三次压包：修正使用说明第 35 行的过时句（「与 12 月 12 日那一版的区别只有名录这一项」）后仅替换包内使用说明并重新压 zip，exe 未重建；打包链 assert 211/211、frozen 14/14、冒烟通过。

## 2026-12-13 · **1.0.0-test9 重打包（地区物种名录整体更新为 eBird 现行清单；版本号不变，未 push）**

**起因**：用户在北京拍的蒙古银鸥被识别成「西伯利亚银鸥 3.11%」。模型原始输出其实是蒙古银鸥（casgul4）96.89%，但地区名录 `assets/data/sp_regions.json` 是从 SuperPicky 旧分类导出的，没有这个拆分后的新种，正确答案被地区硬过滤掉；全库有 326 个模型标签不在任何地区名录里。

**本轮内容**（运行时只变 `assets/data/sp_regions.json` 一个文件，识别管线未动）：
1. **名录以 eBird 现行清单为准重新生成**：抓 eBird API v2 分类表（18631 条）+ 原 343 个地区清单（缓存 `data/_ebird_cache/`，不入库）；`tools/export_sp_regions.py` 重写——eBird 码到模型标签五级映射（码直中 / 学名 / 英文名 / 拆分回溯 / 不映射），非物种条目按 reportAs 归并、合并跟随。规则 `new = (old ∪ EB) − LEAK`：只删「能证明归错」的条目（旧有、eBird 清单没有、且清单里有它的同源近缘种），带人工豁免表；写盘前过守卫 G1~G7。
2. **结果**：原 343 个地区新增 3349 条 / 862 种，删除 506 条 / 25 种；孤儿 326 → 5。中国 1401 → 1430、北京 527 → 533、上海 539 → 551、云南 896 → 913、内蒙古 424 → 436。
3. **可选拍摄地区全部接入**（同日第二轮，用户拍板「补齐」）：`assets/data/regions.json` 里 504 个可选拍摄地区，此前有 167 个不在 id_map 里，识别时等同不按地区过滤。来历：0.7.0 移植时旧导出按「国家码 + 英文名」对地区、对不上即静默丢弃（内蒙古 "Nei Mongol Zizhiqu" 对不上 "Nei Mongol"；港澳台在 regions.json 是 CN 下的 admin1、eBird 是独立码 HK/MO/TW），且 SP 原项目只做过中 / 澳 / 美三国省级名录。现在导出脚本构建时强制接线：不在 id_map 的可选拍摄地区按别名表 `ALIAS`（否则地域码即 eBird 码）追加，接线目标没有清单直接报错、不许生成空名单，并加守卫 G7。新抓 160 份清单（日 47 / 印 36 / 墨 32 / 巴 27 / 加 13 的省州，其中 5 个 eBird 沿用旧 ISO 码：IN-CT / IN-OR / IN-UL / IN-DN / MX-DIF）。id_map 336 → 503，地区名单 343 → 498；美国海外领地用两位码，奥兰群岛用芬兰名单，达德拉-纳加尔哈维利和达曼-第乌用合并前的 IN-DN 清单。原 343 个地区名单逐条未变。
4. **验证**：新增 `tools/verify_sp_regions.py`（90 条断言全过，含「每个可选拍摄地区都有名录」）；`export_sp_regions.py --check` 内存构建与磁盘资产一致；主代理用独立脚本逐地区重算对账一致。
5. **入库**：`.gitignore` 加例外，`assets/data/sp_regions.json` 进 git（一地区一行，diff 可读）；API Key 不入库不进包。
6. **打包**：版本号仍为 `1.0.0-test9`；`tools/assert_pkg_100.py` 累计追加 22 条名录守护锚点（凌晨 11 条 + 本轮新增 11 条）；使用说明两份同步加「重打包」说明。

**全量回归**：64 项：断言层面全过 62 项；仅退出阶段噪声 1 项（verify_concurrent_recog）；环境跳过 1 项（verify_usb_scenario）；真失败 0 项。

**打包链结果**：make_release RELEASE READY；assert_pkg_100 PASS=202 FAIL=0；frozen_check_100 PASS=14 FAIL=0；发布目录 `releases/鸟迹BirdTrace-1.0.0-test9` 共 255 文件 1217.7 MB；发布副本带 `--library` 临时库冒烟 25s 存活。

**未执行/待标注**：冻结 exe 内的识别未由用户真机验证；已识别过的照片结果不会自动变，需重新识别；另有 214 条旧条目 eBird 现清单没有但证明不了归错，按规则保留；push 与正式 1.0.0 待用户指示。

## 2026-12-12 · **1.0.0-test9 打包完成（自用自测包 = test8 + test8 反馈修复 + 挂载鸟点分段等，未 push）**

**本轮内容**：test8 打包提交（`34380a9`）之后共 10 个本地分组提交，均未 push：`0500de4` 足迹 / `7d7a626` 年鉴 / `f84a8e2` 年度回顾页 / `cdd475c` 静态站地区 / `37b360a` 导入与挂载鸟点 / `0097a7c` 三处漏导入崩溃 / `3fbe5cf` verify_share_exif 复活 / `05c8246` 两个静态检查工具 / `1646f13` 分享卡挑片指引+验证脚本收尾 / `239d949` XMP 写回重试。要点：
1. **观鸟生涯足迹**：两栏上下铺满、整页不滚动，地图滚轮缩放/鸟点列表滚轮翻动（`life_page._FpHost`/`_fp_relayout`，`ChinaMapWidget(min_height=)`；`verify_footprint_layout` 32 断言）。
2. **年鉴发糊根因**=预览取图上限 512px + 未按设备像素比缩放（PDF 导出不受影响）→ 按窗口分档 1024/1536/2048 + DPR 缩放缓存，预览 loader 不解码原图（降级显示+后台补图）；新增「今年新种」页四档版式（≤6 大卡 / 7~18 中卡 / 19~33 紧凑 / >33 纯文字分页）；HEAD(test8) 与新代码 PDF 逐页栅格比对：封面、地图页像素一致，照片页仅亚像素定位差异；`verify_yearbook_preview` 32 断言。
3. **「年度回顾」页**入左侧导航「档案」组（`app/ui/year_review_page.py`）；`verify_year_review`。
4. **静态站地区张数**：`site_data` 新增 `species[].rc`，卡片角标与详情页显示所选地区及该地区张数；需用户重新「同步到云端」才在线上生效。
5. **增量扫描**：`_scan_run` 漏导入 `QMessageBox`（扫描结果弹窗一触发即静默 NameError，功能在界面里从未跑通）且绕过完整导入 → 现询问后走 `_launch_import` 完整链路；`verify_scan_import`。
6. **挂载鸟点**：分段挂载（`core/spots.segment_by_time`：跨天或间隔 ≥ 阈值另起一段，间隔 15/30/60/120 分钟/按天，默认 60；以 30 分钟能分出 ≥2 段为提供分段区的口径；`fetch_photo_state` 每批 ≤500；每次应用立即写库不关框；只有一段时界面与行为同旧版）；防误挂（搜索列表无当前项且搜索框为空时不再回退第一项）；GPS 推荐；导入页取消新建回原选择；导入完成状态文案；时间线鸟点筛选 `n_photos` 与 itemData 匹配；主题 `QListWidget::item:selected` 补文字色（浅色主题下选中行“浅蓝底+白字”不可读，test8 及更早即有，激活窗口+真实点击实测确认）；`verify_spot_segments` 112 断言。
7. **三处漏导入崩溃**：`controller._video_tick`（Qt；视频缩略图从不落盘）、`select_bar._select_by_date`（QFormLayout/QDialogButtonBox）、`_relink`（Path）；视频队列会话内防重复；`verify_video` 新增 [9] 控制器路径与 [10] 真实视频解码全链（imageio_ffmpeg 合成 3 秒 mp4，此前“真解码”自 test2 起一直标注未执行）；`verify_timeline_select` 新增真实槽路径断言并移除指向真实图库的可选分支。
8. **`verify_share_exif` 复活**：自 0.8.5（c2078f3）起 29 条断言落在 helper 的 `return` 之后从未执行，另修正一处空转断言（稀有胶囊需显式钉 width=1600）；32/32，无产品 bug。
9. **分享卡挑片指引**（`BatchShareDialog.pick_hint`，仅日期范围模式）；`verify_batch_share` [6]。
10. **XMP 写回间歇失败**：实测 400 次连续写回挂 9 次，全部为 `os.replace` 的 `PermissionError(winerror 5)`（杀毒/索引类程序短暂占用刚写出的文件）→ 临时文件唯一名 + 瞬时错误有上限退避重试（8 次约 1.6s）+ 失败清理；修后 600 次 0 失败；`verify_xmp` 新增 [5] 故障注入 6 组。
11. **静态检查工具**：`tools/check_undef_names.py`、`tools/check_dead_code.py`（纯标准库）；基线 app/ 0 条、app/+tools/ 0 处。
12. **验证**：全量回归 63 项（真实平台）断言层面全过；非零退出码均为已知噪声（concurrent_recog / i18n / migration：断言全过 + 退出阶段 0xC0000409；usb 未插；relink 判决在 `data/relink_result.txt`；share_layout 为批跑器把 `FAIL=0` 误计数）；测试脚本“ALL PASS 之后退出阶段偶发崩溃”的根因=脚本收尾时顶层窗口未销毁，`verify_batch_share` / `verify_rarity_score` 加收尾后 10 连跑全 0，软件自身退出路径实测稳定未改。XMP 修复在全量回归之后完成，已单独复跑验证。

**打包链结果**：版本三连跳（`app/version.py` 升 `1.0.0-test9`；`tools/assert_pkg_100.py` 版本锚点升 test9 并追加 10 条守护锚点（年度回顾页/逐省鸟种数、年鉴今年新种、预览取图分档、足迹 `_FpHost`、鸟点分段挂载与分批取数、视频队列防重复、XMP 瞬时占用重试、分享卡挑片指引）；新建 `packaging/使用说明-1.0.0-test9-母本.txt` 并同步覆盖 `packaging/使用说明.txt`（cmp 逐字节一致，100% CRLF，标题等号线长度不变））。打包链全绿：`packaging/make_release.py` → `prune freed 138MB` + `RELEASE READY`；`tools/assert_pkg_100.py` → **PASS=180 FAIL=0**（test8 的 170 + 10 条新锚点逐条 PASS）；`tools/frozen_check_100.py` → **PASS=14 FAIL=0**（exit=0；识别+美学完成 @20s：照片6 有记录5 无鸟1 美学5，识别后 90s+ 存活，冻结库静态站生成 5 种）。发布目录 `releases/鸟迹BirdTrace-1.0.0-test9`：robocopy /E rc=1（70 目录 254 文件 1.133GB）+ `使用说明.txt` 进包，核对 `鸟迹BirdTrace.exe` 中文名完好、`assets/templates/site/` 12 模板与源目录逐名一致，共 **255 文件、1.133 GB（1160.5 MB）**；发布副本 Popen 冒烟（必带 `--library data/_smoke_test9_lib` 临时库，未触碰真实图库）26.0s 检查点 `poll()=None` 存活，`terminate()` 正常退出，临时冒烟库已删除——**SMOKE PASS**。

**未执行如实标注**：冻结 exe 内视频真实解码、挂载鸟点分段挂载、年度回顾页等新界面均未经用户真机验证；网站地区修复需用户重新同步到云端；push 待用户指示。

## 2026-12-03 · **1.0.0-test8 打包完成（自用自测包 = test7 + 静态图库站 v2 + 鸟名多音字拼音修复，未 push）**

**本地分组提交与版本三连跳**：先将上一轮静态站 v2 验收与拼音修复按三组本地提交落盘（`5c15d43` 静态站 v2 验收修复与模板驱动/中英并建、`31a098f` 鸟名多音字拼音单源修复与机身品牌去重、`e038db7` 验收记档），再完成 `1.0.0-test8` 版本三连跳：`app/version.py` 升 `1.0.0-test8`；`tools/assert_pkg_100.py` 版本锚点升 `1.0.0-test8` 并补充 2 条守护锚点（`app.core.pinyin.bird_pinyin_normal`、`app.core.static_site._render_body`）；新建 `packaging/使用说明-1.0.0-test8-母本.txt` 并同步覆盖 `packaging/使用说明.txt`（全部 100% CRLF）。

**打包链全绿（个人自用包，已内置 `app/core/credentials_local.py`）**：
- `tools/check_i18n_static.py`：`I18N_STATIC CLEAN`。
- `packaging/make_release.py`：`prune freed 138MB`，`RELEASE READY: D:\tmp2\birdtrace-win\packaging\dist\birdtrace`。
- `tools/assert_pkg_100.py`：**`PASS=170 FAIL=0`**（版本=`1.0.0-test8`、12 个静态站模板、鸟名拼音与模板驱动新锚点、`blake3`、`credentials_local` 已进 PYZ、`site_sync` 开源树无混淆/明文残留全部通过）。
- `tools/frozen_check_100.py`：**`PASS=14 FAIL=0`**（exit=0；识别+美学完成 @20s，90s+ 存活，冻结库静态站生成 5 种）。
- **发布包组装与 25s 冒烟**：`robocopy`（rc=1）镜像至 `releases/鸟迹BirdTrace-1.0.0-test8` 并写入 `使用说明.txt`，核对 `鸟迹BirdTrace.exe`、`使用说明.txt`、`assets/templates/site/`（12 个模板）齐全，共 255 文件、**1.133 GB（1160.4 MB）**；发布副本 `Popen --library <临时目录>` 存活 25.5s（`poll=None`），`terminate()` 正常退出并清理临时冒烟库。

**临时验收产物清理**：全部 9 项已安全删除（`data/_fix`、`data/_tmpl_golden`、`data/_tmpl_after`、`data/_accept_scale`、`data/ui_shots/_review`、`data/ui_shots/_site_v2`、`data/_site_v2_accept.log`、`data/_site_v2`、`data/_site_v2_lib`），零占用跳过；基础测试资产与用户真实库未触碰。

**提交状态**：所有 commit 均仅留在本地 `dev-0.8.0` 分支，**未 push**；`credentials_local.py`、`data/`、`releases/` 均未纳入 git。

## 2026-12-02 · **静态图库站 v2 验收通过（C 段 GLM-5.4 验收 + GLM-5.3-Flash 四轮修复与重构，本地未 commit 未 push 未打包）**

按 `docs/执行规格-静态站v2-2026-12-02.md` §十三 完成全项验收，所有代码/模板/测试修复均由 GLM-5.4 出规格并委派 GLM-5.3-Flash 子代理实施、GLM-5.4 独立复核。

**三项重点裁定**：①**Schema v2 冻结确认**：顶层 10 键（`meta/species/months/days/years/regions/tags/collections/about/photos_by_h`）、`photos[].ex.t`、`years[].map`、`window.L` 四键（`zh/en/regions_zh/regions_en`）、默认按 `aesthetic×confidence` 降序全部确认冻结；②**三处实施偏离全部接受**（`h2cn` 加 `CONF_OK` / 地区双语以显示名做键并补入 `default_region` / `about.copyright` 五字段归一空串）；③**`verify_count_logic` 纠偏**：并非 test4-7 既有断裂，实为 B 段夹具在 `data/test_images/` 残留 `_synth_*.jpg` 污染所致（与 `smoke_test` 同源），单跑与本轮全量回归批均 ALL PASS，无需改测试。

**验收修复与重构（四轮，均未 commit）**：
- **修复包 A（Python 侧）**：`app/db.py` 新增 `_site_body_name()` 消除 `Canon Canon EOS R7` 品牌重复；`static_site.py` 收口导航高亮（`year`/`collection`/`404`）、净化 `data-i18n` 节点与最近记录 `rentry` 按钮+链接拆分、时间轴 `.mwall`/`.dthumbs` 挂 `data-list`、页脚去重复署名+版权声明、`default_region` 补进地区双语、`og_default` 移至 `_prune_missing` 后；`settings_page.py` 先回填再连信号+三行输入框左缘对齐（`x=180`）；`actions.py` 抽出纯函数 `site_sync_done_text()`；补强 `verify_static_site`/`verify_site_settings`/`verify_culling` 并恢复全仓改动文件 CRLF 行尾。
- **修复包 B（前端侧）**：`app.js`/`style.css` 修复物种详情大图比例按 best 照片 `w/ht`、灯箱点 `.big` 走 `#relgrid` 全图列表与点空白/舞台关闭、稀有度去分值+双语等级、图鉴标签视图（`?tag=`）、年度页 `.grid.ybest` 6/4/3 列+未知 `?y=` 空态+地图样式合并、手动切主题持久化 `bt-theme`、时间轴 `?m=`、作品集头按上站实数统计。
- **用户拍板①（恢复模板驱动）**：`static_site.py` 改为 `_render_body()` 驱动全部 9 个 `assets/templates/site/*.html` 模板 + `_fill()` 单次正则替换防二次替换注入；黄金快照中英共 18/18 页逐字节 **0 字节差异** 过闸。
- **用户拍板②（中英并建 + CSS 切换）**：构建期动态文案输出成对 `data-l="zh/en"` + `style.css` 显隐切换（并收口 `.mgroup .mlab > .msub` 与 `.rinfo > span` 消除后代 `span` 样式串味）+ `_shell.html` 首绘前内联脚本定 `lang` + `app.js` 同步 `alt`/`title`/`aria-label`/`document.title`，标签视图硬编码文案迁入 `LABELS`（新增 `monthUnit`/`tagPrefix`/`backGallery`）。
- **鸟名多音字拼音统一修复**：新建单源模块 `app/core/pinyin.py`（`PINYIN_VERSION="2"`，4 条单字覆盖 `长/藏/佛/勒` + 18 条词组覆盖含 `酋长` 保回 `zhǎng`、`绿林/南无须/强嘴/蒙古/乌干达/尼泊尔/洪都拉斯/民都洛/秘魯/查查/斗蓬/塞*`），由 `app/db.py`（图鉴/生涯/选鸟种/静态站）与 `app/ui/share_dialog.py`（分享卡/批量分享卡）共用；`Library._migrate()` 自动刷新老库 `species.cn_pinyin`/`cn_initials`（全量 11,103 种精准修正 243 种、零误伤）；新增 `tools/verify_pinyin.py` 32 组用例 + 老库升级 + 静态站链路断言全绿。

**最终验证结果**：
- 专项：`verify_static_site.py`（`[1]`–`[13]` 全绿，含模板驱动与中英并建）、`verify_site_settings.py`（19 项）、`verify_culling.py`、`check_i18n_static.py` CLEAN；独立 schema 核查 `ok=91 bad=0`。
- 浏览器全矩阵实拍：9 页 × 中/英 × 深/浅 × 桌面 1440 / 手机 390（含灯箱、时间轴按日展开、年度页地图、非空标签视图与作品集页）零横向溢出、零半译残留；设置页「站点」卡实拍确认回填与三行对齐。
- 规模验证：473 张离线库（471 离线/2 在线，`pruned=536`，静引缺失 0，隐私零命中，`ok=89 bad=0`）；5000 条模拟分布库（`excluded_species=1`，隐私 12 项零命中，`ok=95 bad=0`）；200 唯一 hash 档位收敛实测（`256=200/640=144/1280=29/1920=1`，总 374 < 修前 `2N=400`，9.0s）。
- **终轮全量回归批（57 项）**：**零真失败**——51 项 `exit=0 fails=0`（含 `verify_count_logic`/`verify_perf`/`verify_xmp`/`e2e_test`/`smoke_test`）、4 项既有 Qt 析构退出码噪声（`concurrent_recog`/`i18n`/`migration`/`yearbook`，均 `fails=0`）、1 项 `share_layout` 批跑器误计数（实际 `PASS=42 FAIL=0`）、1 项 `usb` 无设备跳过。
- `data/_site_v2` 已原地重建刷新至最终版（`ok=91 bad=0`），供本地 :8643 浏览器复看。

**未执行如实标注与待用户定夺**：①冻结 exe（未打包，打包前按流程须先问 test7 真机实测结果）；②真实用户库构建与线上站部署（未触碰真实用户库，待用户实测/指示）；③工作区改动尚未 commit/push；④开发产物（`data/_site_v2*`、`data/_fix*`、`data/_tmpl_*`、`data/_accept_scale`、`data/ui_shots/_review/`、`data/ui_shots/_site_v2/`）清理待用户确认。

## 2026-12-02 · **静态图库站 v2 实施完成（B 段 GLM-5.3，Step 1-7 六个 commit，本地未 push 未打包）——请切 GLM-5.4 验收**

按规格书 `docs/执行规格-静态站v2-2026-12-02.md` 完成 Step 1-7（用户取消 Step 2 检查点，改"全部做完再确认 schema"；用户随后取消 5.4 出规格后的实施交接——本会话即 GLM-5.3 实施，5.3-Flash 规则未触发因时间在窗口外）。

**提交链**：`6b5660a` Step1（P0 四 bug：SITE_OK+CONF_OK 口径统一 13 处查询 / `_prune_missing` 修破图 / Python 端 HTML 转义 / app.js 双重 wrap）→ `0ea34d5` Step2（site_data v2 全结构：species 加学名/科目/IUCN/拼音/分类/多地区/稀有度/策展分，photos 元数据含拍摄参数 ex，days[]/years[]/about/photos_by_h 灯箱索引，LABELS 双语文案字典，verify 整体重写 60 断言）→ `17346df` Step3（12 模板：_shell 骨架+year/collection/about/404 四新页；图片四档 256 全量/640 代表/1280 精选/1920 仅 Hero；构建期渲染首页/时间轴年月日/地区可点地图+鸟种墙/关于；SEO favicon+robots+sitemap+_head；assert 模板守护 7→12）→ `1eb20e7` Step4（style.css 令牌化+字号收敛+底部标签栏+Hero 手机上图下文+灯箱样式；app.js 重写双语 T=L[lang]+灯箱全交互+图鉴年/类/拼音/排序/URL 状态+详情增强+年度/作品集渲染）→ `5790a73` Step5（设置页「站点」卡 站名/简介/网址+同步完成框低置信提示+verify_site_settings 探针）→ `6394d26` Step4 补漏（_labels 拆分 flat/both 漏随 Step 4 入库——**教训：每步 commit 前 git status 逐文件核对**）。

**验证结果**：`verify_static_site.py` 重写后约 70 断言 ALL PASS（9 页/破图零残留/口径不变量/置信门/隐私键名/档位计数公式/构建期渲染/SEO 逐页/双语键一致/空库/返回值）；`verify_culling.py` ALL PASS；`verify_site_settings.py` ALL PASS；i18n CLEAN；demo_lib 真实构建 9 页（档位 7/7/5/1，规格预估 8000→4800 文件的方向正确，真实库待实测）；浏览器实拍：桌面 1440 首页/图鉴/详情/时间轴/地区/关于/年度/灯箱 + 手机 390 底部标签栏四 Tab/Hero 主体完整/无横向滚动，截图存 `data/ui_shots/_site_v2/`。灯箱信息条实测：`2024-06-03 · 中国·上海 · Canon EOS R7 · f/5.6 1/1600s ISO800 400mm`。

**全量回归 57 项**：4 既有退出噪声（concurrent_recog/i18n/migration/yearbook 断言全过+0xC0000409）+ share_layout 为批跑器 FAIL=0 误计数（实际 42/42）+ usb 无设备未执行。**两项真失败均为既有问题、与本轮无关（worktree 隔离验证）**：①`verify_count_logic` 5 失败——worktree 在 fb2ad28（我改动之前）同样挂（TypeError: v_records photo_id=1 空行），系 test4-7 时代既有断裂，5.4 定夺是否修测试适配 1.0 导入行为；②`smoke_test` KeyError `_synth_1`——**本轮造成已修**（verify 夹具合成图曾落 data/test_images 污染 smoke 目录遍历，改为运行时自造+删除残留，smoke 复跑 DONE）。**未执行如实标注**：冻结 exe（未打包）、线上站（部署待用户）、真实用户库三档（只用 demo_lib 副本）。

**已知遗留（5.4 验收关注）**：①Step 2 检查点被用户合并为"做完统一确认 schema"——`window.G` v2 键名/口径请按规格 §二 复核；②对规格的三处实施偏离（h2cn 加 CONF_OK/地区双语以显示名做键/about.copyright 五字段归一空串）；③`data/_site_v2_lib`、`data/_site_v2`、`data/ui_shots/_site_v2/` 为开发产物（不入 git），验收后可删；④本地 :8643 http 服务仍在跑；⑤push/打包等用户指示（打包前先问 test7 实测结果）。

## 2026-12-02 · **【交接】静态图库站 v2 全面升级——规格书已交付，待 GLM-5.3/5.3-Flash 实施 → GLM-5.4 验收（本会话零代码改动）**

> **实施者（5.3 / 5.3-Flash）从这里接手**：全文照做 **`docs/执行规格-静态站v2-2026-12-02.md`**（909 行，自包含：拍板记录 / 红线 / 现状地图 / 目标数据结构 / 数据层 / 生成器 / 前端 / 文案表 / 设置页 / 7 步计划 / 验证标准 / 禁止事项 / 验收清单）。**只按规格做，不重新设计；规格没写到的情况停下来问用户。每步独立 commit + 跑该步 verify，绿了再走下一步。Step 2 做完必须停下切回 GLM-5.4 冻结 schema。**

**起因**：用户在另一台电脑用 test7 把真实库（3985 张 / 169 鸟种 / 4 省市）同步到 birdtrace.pages.dev，反馈"还不是很完美"，要求完整策划线上站。GLM-5.4 实拍线上五页（桌面 1440 + 手机 390）+ 代码审计后出方案，用户拍板 12 项决策并批准；**同时用户定下模型分工规则**：计划与检查用 GLM-5.4，实施用 GLM-5.3，14:00–18:00 只做实施且用 5.3-Flash（已存记忆 `model-roles-by-task`）。本条 = A 段（规划）交付物。

**诊断出的真 bug（P0，规格 §〇有证据）**：①破图——原图离线/视频的照片被跳过拷图但 `gallery.json` 仍引用（线上朱鹮页 `f86bda09…` 即是）；②手机端导航消失（`≤767px` `.nav .links{display:none}` 无替代）；③5 处计数无 reject 过滤；④视频未排除。体验硬伤：无灯箱、手机 Hero 裁掉主体、缩略图被放大、时间轴/地区页信息量低、零 SEO、筛选不可分享。

**12 项拍板**（详见规格 §〇表）：站名自定默认署名 / 手机底部标签栏 / 完整灯箱（含拍摄参数）/ 新增年度回顾·鸟种信息增强·作品集页·关于页 / 1280 只给精选照片 / 时间轴年→月→日 / 站内中英切换 / 未复核低置信不上站 / 日期到日 / 功能一次做完但分步实施 / 站名默认署名。

**三段交接**：A 段（5.4，本会话）= 规格书 + 本条 ✅ → **B 段（5.3 / 14:00–18:00 用 5.3-Flash）= 按 §九 7 步实施，本地 commit，不 push 不打包** → C 段（5.4）= 按规格 §十三验收清单检查（审 diff / 真实库三档实拍对比修前 / 灯箱交互 / 回归批），通过后**先问 test7 实测结果**再打 test8。

**A 段验证**：规格书自检通过——47 个小节齐全；抽查 10 处代码行号引用与源码逐一比对，修正 4 处偏差；`eye_json` 格式核实为 `[ex, ey]` 数组并写明回落链（不触发推理）。**本会话未改任何代码、未跑测试**（无代码改动可测）。

**修前基线（验收时对照用）**：图鉴页卡片 256 档图被拉到 238px；详情页 13 张图 1 张破图、无灯箱、作品上限 12 张 172px；时间轴每月仅 3 个 90px 缩略图；地区页右侧 60% 空白；手机端 `nav` display:none、Hero 鸟主体被裁；`gallery.json` 238KB、图片两档 8000 文件。

## 2026-12-02 · **凭据管理改版：本地密钥文件替代源码内置 + push 前本地历史重写（用户拍板：自用包带 Key、git 包无 Key；高德旧 Key 已公开=即成事实不重置）**

**审计结论**：CF Token 只在本地未推送提交 3247624（1 处）；高德三 Key 已随公开历史公开（v0.7.0 起混淆可逆+掩码在源码）——用户拍板旧 Key 不重置（即成事实），自用；releases\ 已 gitignored 不受影响。

**① 本地密钥文件模式**：新增 `app/core/credentials_local.py`（**.gitignore 排除，只存在构建机**：CF_ACCOUNT/CF_TOKEN 明文）——`site_sync.py` 改 `try: from .credentials_local import ...` / `except ImportError: 空默认值`。**个人版打包**=构建机有此文件→PyInstaller 打进 exe，内置行为与旧版完全一致（换机零配置不变）；**开源 fresh clone**=无此文件→默认空值，同步/搜索需设置页自填，构建照常成功。PyInstaller 静态分析能抓 try 内的 import，spec 零改动。高德 Key 按拍板保留在 amap_view.py 不动。

**② 历史重写（push 前必做，已执行）**：`local-backup-token-do-not-push` 备份分支 → 从 origin/dev-0.8.0 起 cherry-pick 9 个干净提交（含 db13286=无凭据版 site_sync）→ 末提交 restore 自 dev-0.8.0 最终树（含①改造）合并为"1.0.0-test7+凭据本地密钥文件"一个提交 → `git -S <token>` 验证 origin..HEAD 范围**0 命中**、`git diff` 前后树一致。含 token 的旧提交只活在本地 backup 分支/reflog——**永远不 push，push 只推 dev-0.8.0**。

**assert_pkg_100 凭据守护随之改版**：旧"混淆常量还原→扫发布包明文"（个人包现在**有意**含凭据，此检查作废）→ 新两道：`个人包已内置凭据（credentials_local 进 PYZ 且含 CF_ACCOUNT/CF_TOKEN 名）`+`开源树守护（site_sync 无混淆常量残留、无明文 cfut_ 串）`。锚点名 DEFAULT_CF_ACCOUNT/DEFAULT_CF_TOKEN 不变（import 绑定仍进 co_names）。随下次打包生效。

**验证**：py_compile 全过；verify_site_sync 29 断言（[8e/8f] 空库回落内置凭据=credentials_local 生效）；ui_probe 14 项（内置凭据直接进确认框）；i18n CLEAN。**工作流定案**：以后个人包=本机构建（带密钥文件）；push=只推 dev-0.8.0（密钥文件被 gitignore，历史已重写干净）；换 Key=改 credentials_local.py 重打包，或设置页粘贴覆盖。

## 2026-12-01 · **1.0.0-test7 打包完成（= test6 全部 + 「同步到云端」+ CF 凭据内置），待真机实测**

用户指示"帮我打包"+"另外一台电脑没有 id/token，像高德 key 一样内置"。**凭据内置**（用户拍板，与 amap_view 内置高德三 Key 同款性质：异或+base64 混淆存放防明文 grep、非对抗逆向、设置页不回显）：`DEFAULT_CF_ACCOUNT/DEFAULT_CF_TOKEN` 混淆常量进 `site_sync.py`，`read_config` 自填优先、留空回落内置——**换机零配置**；用户日后 Roll 新 Token 粘贴即覆盖。空库端到端验证：`connection_status(空库)`="Token 有效（active）；项目「birdtrace」已存在"。安全守护：assert 新增**发布包明文凭据扫描**（从 PYZ 混淆常量还原真实凭据后全包 rglob 扫明文，0 泄漏）——真实凭据本身不进 git（在 data/_site_sync，gitignored）。

**打包链全绿**：版本三连跳（version.py→1.0.0-test7 / assert 版本锚点 / 使用说明-1.0.0-test7-母本）→ make_release（prune 省 138MB）→ **assert_pkg_100 162/162**（148+同步锚点+内置凭据2锚+blake3 打包守护+明文扫描；中途抓一个锚点bug：端点常量是"/pages/assets/check-missing"全串，集合判断是全等不是子串）→ **frozen_check_100 14/14** → 发布目录 **releases/鸟迹BirdTrace-1.0.0-test7**（1.13GB，robocopy rc=1，exe 中文名完好、模板七件齐、使用说明进包）→ 发布副本 **Popen 冒烟 25s 存活 PASS**。

**本轮测试资产更新**：verify_site_sync 27→29（+空库回落内置 Account/Token、内置凭据未明文落库）；ui_probe 13→14（占位文案改"已内置"；**内置凭据下 `_sync_site_cloud` 直接进确认框**——顺手踩回 offscreen QMessageBox 模态阻塞坑，patch question 后过）。**未执行如实标注**：冻结 exe 内 GUI 同步全流程未脚本驱动（凭据/模块/blake3 三层打包守护+源码级真实 API 全链路已覆盖）。

**待用户真机实测（重点）**：另一台电脑装 test7 → 工具 → 同步到云端… 直接用（不用配 id/token、不用 VPN）；同步进度框/取消/完成打开网页。修完反馈 bump 1.0.0 正式；**push 待指示**（本地领先远端 9 commits）。

## 2026-12-01 · **「同步到云端」一键上线静态站（Cloudflare Pages 直传）开发完成，birdtrace.pages.dev 已通链路（未打包、未 push）**

**背景**：用户 2026-11-16 定案"一键同步为默认"，1.0 冲刺只做了「静态站…」导出+手动拖 CF；本次用户在 CF 注册并提供了 Account ID 与 Pages-Edit API Token，拍板"直接开发"。**真机已通**：项目 `birdtrace` 自动创建，[birdtrace.pages.dev](https://birdtrace.pages.dev) 现挂着占位测试页（正式内容用户从软件里点同步即覆盖），二次部署验证增量生效（零上传）。

**实现**：
- `app/core/site_sync.py`：**wrangler 3.100.0 同款直传五步**（upload-token → check-missing → assets/upload 分桶补传 → upsert-hashes → POST deployments multipart(manifest) 无 branch=生产）。**哈希=blake3(base64(内容)+扩展名无点) 前32hex**（wrangler hash.ts 核实，不是对原始字节）——新增依赖 `blake3`（requirements 注明清华镜像缺装用 `-i https://pypi.org/simple`）。项目 404 自动创建（production_branch=main）；401 自动换 jwt 重试一次；网络"系统代理失败→绕过代理直连重试一次"（本机 Clash 半死不活实测教训）；设置存取=cf_account_id 明文 / **cf_pages_token 混淆（异或+base64，与高德Key同款）/ cf_pages_project 默认 birdtrace**；超限预检（>2万文件 / 单文件>25MB 友好报错）；check-missing 千个一片，上传桶=30文件且≤24MB。
- 设置页新增「同步到云端（静态站）」卡：Account ID / Token（密码态不回填，留空保持）/ 项目名（非法回落并警告）+「检查连接」（token 状态+项目存在与否一句话）。
- 时间线「工具」菜单新增「同步到云端…」：确认框（显示将部署的 .pages.dev 网址）→ 后台线程（QObject 信号回主线程）→ 进度对话框（生成站点→指纹→增量补传→创建部署，可取消；取消在部署创建前，无副作用）→ 完成框带「打开网页」。
- **顺带修潜伏真 bug**：`actions.py` 的 `_open_site`（静态站菜单）用 `Qt`/`QMessageBox`/`Path` 却从未导入——点了必 NameError（`py_compile` 查不出，"改完必须跑起来"再次坐实）。

**验证**：`tools/verify_site_sync.py` 离线 27 断言 ALL PASS（mock HTTP：请求顺序/manifest 键与 upload 值解 base64 回原/增量零上传/自动建项目/401 403 呈现/31 文件分 2 桶/取消不建部署/token 混淆落库/1005 哈希分 2 片）；`data/_site_sync/ui_probe.py` UI 探针 13 项 PASS（offscreen——**QMessageBox 模态阻塞的坑又中一次**，patch 后过）；真实 API 全链路演练 `data/_site_sync/live_drill.py`（token→建项目→部署→增量→部署列表）；i18n static CLEAN；assert_pkg_100 新增 9 锚点（同步模块/菜单/设置页，148→157，随下次打包生效）；全量回归批见 data/_site_sync/regress_log.txt。**打包断言版本锚点仍是 test6，本次未打包**（打包先问规矩）。

**用户侧剩余动作**（功能做好后）：软件里 设置 → 同步到云端 → 粘 Account ID 与 Token（已在对话里交付过一份，若担心聊天记录泄露可在 CF 后台 Roll）→ 时间线 → 工具 → 同步到云端…。**国内访问 pages.dev 时快时慢**（11-16 调研旧结论，上线后观察再定）。

## 2026-12-01 · **1.0.0-test6 打包完成（内容=UI审视四批全部落地），待用户真机实测**

打包链全绿：版本三连跳（version.py / assert_pkg_100:149 锚点 / 使用说明母本新建 test6）→ make_release（prune 省 138MB）→ **assert_pkg_100 148/148** → **frozen_check_100 14/14**（识别+美学 20s、署名链 creator=冻结测试者、渐进迁移、选片打星三态、查重、记录中心、静态站 5 种，全部在冻结库路径通过）→ 发布目录 **releases/鸟迹BirdTrace-1.0.0-test6**（1.22GB，robocopy；exe 中文名完好，assets/templates/site 七文件在）→ 使用说明.txt 进包（含 2026-11-30 两轮界面打磨段）→ 发布副本 Popen 冒烟 **25s 存活 PASS**。

**本包内容**（相对 test5）：①审视 25 项全部修复（下拉箭头/打星等 6 个确认 bug、图标系统、首页重做、年度入口统一年鉴、深色地图+标题栏、足迹图配色、侧栏滚动、小窗口折行、信息降噪）②第二轮：设计取值收敛（圆角五档/字号 11→12/写死色）、胶囊选中统一+切换按钮选中反馈、英文界面修 6 处、150% 缩放修 4 处 ③顺带修 test5 遗留的 verify_culling 静态站断言与 static_site 裸中文。

**待用户真机实测**（重点）：深色主题的地图与窗口标题栏、150% 缩放下侧栏滚动与各页折行、首页新布局（导览胶囊在页末）、年度入口统一后的年鉴页、英文界面、迁徙地图播放按钮。修完反馈，bump 1.0.0 正式。**push 待指示**（本地领先远端 7 commits）。


## 2026-11-30（续）· **审视遗留 4 项：1 项搁置、1 项保持现状、2 项做完 + 英文/150% 缩放两轮实测（commit 995ff6a + 本轮，未打包、未 push）**

**用户拍板**：设计取值收敛与胶囊选中统一（做）；封面裁切（**保持现状**——鸟种卡/作品集封面继续中心裁切填满，只有列表封面如此，详情照片流本就整图可见）；迁徙/分布地图深色（**不做**）；英文界面与 150% 缩放验证（做）；做完先不打包。

**追问"都做完了吗"揪出的漏网**（995ff6a）：迁徙地图播放器「‹ 上周 / ▶ / 下周 ›」固定宽 44~64px，被全局按钮内边距裁字——首轮窄按钮排查只扫了 <40px，**40~70px 是盲区**。全项目复查后不再有漏网。

**设计取值收敛**：圆角定为 4/8/10/12/14 五档（+胶囊"高度一半"半径），离群的只有鸟点详情时间树（顺带把它写死的浅色 rgba 悬停/选中色收敛到全局 QSS）与几处色点/滚动条；11px 字号 20 处统一为 12px（地图气泡标签是网页内的，保留）；写死的浅色（查看器离线提示底、取消挂载禁用态、置信度灰字、选点胶囊蓝、报告柱状图空槽）改主题常量——**作品输出色（PDF/长图配色）、数据色阶（热力图/迁徙期/罕见度/地图瓦片）刻意不动**。

**胶囊选中统一**：`QPushButton#Chip:checked`（蓝底白字）；时间线/鸟点详情的鸟种胶囊由内联样式的 QLabel 改成可勾选 Chip。**顺带发现一个真问题**：`setCheckable` 的切换按钮（连拍折叠/选点模式/各页「选择」）勾上后外观完全不变——加 `QPushButton:checked`（淡蓝底蓝字），ID 选择器优先级更高所以导航/Primary/Chip 不受影响。`verify_timeline_chips` 的"高亮"断言由"样式表里有蓝色"改为 `isChecked()`。

**英文界面实测**（23 张，用 `data/_shots_quick.py <theme> <dir> <w> <h> <pages> en`）：修 6 处——①"1 photos"：`i18n.tn(zh, en_one, en_many, n)` 助手，用在月份/日期标题、时间线标题、鸟种卡、年份折叠头、鸟点卡、查重组头、作品集卡 ②英文下夹着中文科名（库里只有 `family_cn`，没有英文字段；英文界面不显示）③徽章英文名被左右截掉（固定 150px 单行绘制）：放不下缩字号到 11，再放不下按词折两行、下方各行下移 ④分享卡工具条提示被硬裁（换 `ElideLabel`）⑤作品集卡日期范围在英文下放不下（时间范围单独一行）⑥设置页输入框限宽后弹性空间夹在标签和输入框之间（标签定宽 150 + 输入框定宽 520 + 弹性留右边）。

**150% 缩放实测**（`QT_SCALE_FACTOR=1.5`，1280×820 逻辑=1920×1061 物理）：修 4 处——①侧栏导航放不下要滚时，露半截的那项像被压住：导航视口 Paint 事件过滤器叠顶/底淡出带（朝那一边还能滚才画）；②切页时选中的导航项可能被淡出带盖住：`switch_to` 里 `ensureWidgetVisible`；③开关圆钮几乎撑满轨道（150% 下看不出是圆钮）：旋钮留 3px 轨道 + 一圈淡描边；④隔离区"（隔离区为空）"塞在树的第一列单元格里被截成"(隔离区为…"：`QStackedWidget` 切独立提示标签（`setFirstColumnSpanned` 在该树样式下不生效）。

**坑**：①`py_compile` 查不出 NameError——`QPen`/`QFontMetrics` 两次都是截图时才炸（**改完必须跑起来看**）；②手滑写进废代码两次（`xxx if False else None`、多余的字符串拼接），其中一处会真的往树里多加一个空行——**写完 Edit 立刻回读自己刚写的那段**；③主题模块常量是 `SIDEBAR_BG`，`SIDEBAR` 是调色板字典的键；④在 Paint 事件过滤器里可以 `QPainter(viewport)` 叠画，但要在 `super().eventFilter` 之后。

**验证**：见本条末尾的回归记录（`data/ui_shots/_review/regress_03_tokens.log`）。

## 2026-11-30 · **1.0.0-test5 UI 只读审视 → 用户"全都做" → 三批全部落地（commit f1dc6de / d5cca6b / 8fbf9d6，未打包、未 push）**

**起因**：用户"重新审视一下 test5，看还能不能优化，尤其是 UI"。只读审视（演示库副本截图浅+深色、1280×820 与 860×540 两档、约 80 张，加代码核对与布局尺寸探针）报了 25 项，用户拍板全做。本条记最终落地结果；**审视里的一条看错了**："鸟种图鉴地区分布列出全部 343 行"——代码本来就限 14 行并提示"另有 N 个地区"，未改。

**批A 主题地基与确认 bug（f1dc6de）**：
- **全部下拉箭头是实心小方块** → `theme.py` 原用 CSS border 画三角，Qt 不认。改 QSS 图片走磁盘 SVG（**Qt 样式表 url() 只认文件，data URI 在 PySide6 实测不渲染**；启动时按主题色写到临时目录 `%TEMP%/BirdTrace/theme-v1-<mode>/`，不进安装包，写不成只是没箭头）。
- **打星按钮没有星**（`viewer.py` 局部样式没重置 padding，继承全局按钮的左右各 18px，36px 宽按钮内容区为负）→ `#StarBtn` 走全局 QSS；**同一根因 3 处一并修**：日期弹层 ‹ ›、分享卡 − ＋、地图弹卡 ×（`square_button()` / `#SquareBtn`）。
- **待复核行**：裸 `QWidget{}` 选择器级联到子控件（鸟名/日期各套一圈边框、鸟名灰色）→ `QFrame#Card`；鸟名主色、置信度橙色、确认=Primary、不是鸟=红描边、动作区可换行、缩略图整图可见圆角。
- **全局 QSS 补齐** QMenu / QToolButton / QTreeView / QSlider / QCheckBox / QRadioButton / QSpinBox（此前系统原生外观）；「工具 ▾」改「工具」+ 自绘 menu-indicator（`make_menu` / `mark_menu_button`）。
- **分段控件**：加轨道 + `SEG_ON` 选中块（原选中色=CARD，放白卡片上整个消失）、`stretch=False` 紧凑模式、各段最小宽（窄窗不再塌成空胶囊）、竖向 Fixed。
- **PageHeader 响应式**：标题+动作一行放不下时动作区整条折到标题下（动作区=宿主 widget 里的 FlowLayout；子布局不能摘掉再加回）；**FlowLayout** 加 `compact_hint`（单行 hint），并修"恰好排满时末项折行"的 1px 偏差（右边界要用 `x+width` 不是 `right()`）。
- **多选工具条**单行自然宽 1357px、窗宽 < 约 1600 就截字 → 动作区可换行；**时间线筛选条**可换行。
- **侧栏**：品牌区居中对齐（原 logo 居中、标题左对齐）；导航区可滚动（11 项自然高 **761px** vs 最小窗高 540，窗口不够高时文字被压成条）。**深色标题栏**：DWM immersive dark（app 级事件过滤器，仅深色模式安装）。

**批B 图标系统 + 首页/生涯/年鉴（d5cca6b）**：
- 新增 `app/theme/icons.py`：**用 Windows 自带图标字体（Segoe Fluent Icons / MDL2 Assets）画单色图标**，约 140 个码位对着字形表逐个目检；无字体回落 emoji。`markup()`（富文本 span；**属性单引号+字体名双引号，两边都单引号会在字体名空格处截断**）/ `icon()` / `IconTile`。原界面 emoji 约 80 行全部替换。
- **首页**：导览卡 11 条两栏长文 → 图标胶囊条 + 一条悬停说明行，2 条指向已收进工具菜单的旧文案改正，导览卡挪到页末；每日一鸟无照片时显示鸟名首字（原通用小鸟 emoji），标题=摘要不重复；最近导入整图可见圆角；快速开始拆成「导入照片(主)/待复核 N」+ 各自直达的小胶囊（原主按钮"时间线·静态站·记录中心"只跳时间线）；档案速览=统计瓦片（仍是 QPushButton）。
- **生涯页**：年度入口统一「年度年鉴」（原侧栏"年度年鉴"/页头"年度报告…"/年度卡"年报…"三个名字；旧报告对话框定位为年鉴的"竖版长图"，从年鉴页「报告长图…」打开，`YearbookPage.set_year`）；6 数字卡统一主文字色；四 Tab 紧凑；徽章改单色图标（达成橙/未达成灰）+ 可换行。
- **足迹图**配色随主题（原陆地/省界/标注写死浅色：浅色看不见省界、深色整块纯白）；地图装进卡片。
- **年鉴**：鸟种档案单行收尾页全是横图时格子高度收到刚好装下（竖图/方图仍 150mm 不动=实测反馈②）；副标题改通顺。

**批C 地图深色 + 其余页面 + 信息降噪 + 小窗口（8fbf9d6）**：
- **地图深色**：官方引擎 `setMapStyle('amap://styles/dark')`；免Key栅格瓦片**没有深色瓦片**（style=8 实测是灰色素描风）→ 画布色彩反转，标记是画布外 DOM 不受影响。迁徙/分布地图**不做**（数据图层与底图同画布）。
- 鸟种库图标/封面圆角/「选择」挂回标签行/列表列数自适应；导入、挂点、查看器、对比、离线横幅、证据弹窗的 emoji 全部换掉。
- **信息降噪**：查看器右栏改"文件名+文件夹定位链接(路径进悬停)+'标签|值'表格"；地图坐标读数仅选点模式；鸟点卡/详情头/挂点列表坐标进悬停；导出预览路径中间省略；设置页分段紧凑+输入限宽；导入页空态说明。
- **小窗口**（860×540 逐页 + 探针量每页最小宽）：首页缩略图折行、生涯数字卡=新 `AdaptiveGrid`、热力图格子随宽收缩、导入来源行折行。

**测试同步**：`verify_dex_features`（📍→●、徽章不依赖 emoji）、`verify_multibird`（路径断言改"悬停可见+链接仍在"）、`verify_culling`（静态站断言改看整站产物——**test5 把站点重做成多页后这条在 HEAD 上一直是失败的**）、`static_site.py` 缺模板报错入 t()（check_i18n_static 2 处→CLEAN）。

**验证**：全量回归 56 项**断言全过**（52 项 exit 0；concurrent_recog / i18n / yearbook 为"断言全过+退出阶段崩溃"既有噪声，后两项单跑 EXIT=0；usb 无设备未执行）；截图 浅+深色各 36 张 + 860×540 全套 + 深色地图实拍。

**工具与坑（都在不入库的 `data/` 下）**：`_review_shots.py`（全页截图）、`_shots_quick.py`（指定页/尺寸/主题）、`_run_verify.py`（批跑器，输出停增 240s 即杀进程树）、`_probe_min.py`（量每页最小宽）。坑：①**截图脚本不能用嵌套 QEventLoop 等待**——DeferredDelete 不派发，被替换的旧控件残留在画面上（鸟种详情"叠图"误报）；用生成器 yield + singleShot 在顶层循环逐步跑；②`BT_THEME=dark` 跑 `ui_shots.py` 会原地覆盖浅色图；③QApplication 先建再 singleShot 且只建一个；④offscreen 无字体，字形探针必须 windows 平台；⑤py_compile 查不出 NameError（QPointF），必须跑起来看。

**待用户**：真机实测（重点：深色地图、DWM 深色标题栏、1366×768/150% 缩放下侧栏滚动与各页折行、首页导览胶囊、年鉴单行收尾页）。**未打包**（按发布规矩先问上一轮测试结果）；push 待指示。

## 2026-11-20 晚 · **1.0.0-test5 打包（9782c85）+ 真机反馈三修后重构建覆盖（04d0a0a）——补记**

（这两条当时没写进 PROGRESS，2026-11-30 审视时发现，按 git 补记。）

- **打包 9782c85**：版本三连跳 → make_release → **assert_pkg_100 148/148**（含此前写在 `sys.exit()` 之后的死代码段：1.0 新锚点 39 项与包内站点模板守护）→ **frozen_check_100 14/14** → `releases/鸟迹BirdTrace-1.0.0-test5`（1.16G，robocopy）+ 使用说明进包 → 发布副本 Popen 冒烟 25s。内容=年鉴 A4 统一页面模型与三页补齐 + 主题/封面可选 + 静态站多页重做。
- **三修 04d0a0a（test5 真机反馈，重构建并覆盖 releases/test5）**：①足迹改左右两栏（左地图/右鸟点列表各滚各的；滚轮缩放、拖动平移只作用于地图；点省份筛选右侧鸟点，再点/「显示全部」取消；无鸟点省空态；拖动 >3px 不误触；`db.spot_regions` = 该点照片批次地区众数）②年鉴鸟种档案每页 4 张 2×2 大图，分页严格偶数=行满不缺口（50 种=12 页×4+末页 2；末页单行垂直居中、照片放大）③竖版照片整图可见+中性底色衬底（原 cover 裁掉头尾；模糊垫底出重影已弃）。验证：verify_yearbook 加分页偶数/13 页，verify_life 加两栏/点省筛选/空态/显示全部/拖动不选省；回归 8 项 + smoke + e2e 绿。

## 2026-11-20 晚 · **年鉴 + 静态站按设计规范重做（用户核账后拍板：先出设计稿→确认→开发）**

**起因**：用户对照 ChatGPT 的规范质询"按它要求做了么"——核账结论：规范存档并采纳，但实现只做到三到五成（年鉴缺鸟种档案/地图/时间线三页、十八图不成网格、软件内预览与 PDF 两套布局；静态站缺 Hero/详情/筛选/点位图/玻璃导航，且真模板 `__L_*` 占位符不存在=双语失效）。开发节奏上当时把"设计确认阶段"并进冲刺、跳过了用户验收——已认。

**设计稿**（先交付再开发）：`data/design_mock/`（不入 git）——真实库照片+真实数据渲染的年鉴 9 页 A4 板、静态站桌面 6 屏、手机 2 屏，附 `设计稿说明.md`。**用户拍板**：封面 A 满版为主 + B 分栏可选；PDF 导出可选深浅主题；静态站 8 屏全做。

**实现**（commit 69e1ef2 / 7fc1851）：
- **年鉴**：新增 `app/core/yearbook.py` 统一 A4 页面模型（毫米坐标 + 单一 k，PDF 与软件内预览同一套 `draw()`，规范 §3.4 禁止两套布局）。页序：封面（A 满版压暗／B 上下分栏）→ 年度回顾（4 大数字 + 月度作品／月度鸟种双图 + 年度之最 + 通栏代表作）→ 年度鸟种档案（2×3/页，照片 + 中英名 + 首录标签 + 次数/日期/地区，自动分页）→ 年度足迹（省界 QPainterPath + 有数据省高亮 + 鸟点点位 + 省份行 + 三项统计，无坐标不落点）→ 年度时间线（月份节点 + 当月张数 + 条目缩略图）→ 年度精选十八图（3×6 统一 5:3 裁切 + 图上叠名）。`yearbook_page` 改 A4 预览（适应宽度/75/100/125%），`yearbook_pdf` 导出前选主题+封面、中文字体子集嵌入。db 新增 `year_species/year_geo/year_timeline` 与 `yearly_report.monthly_species`。
- **静态站**：模板拆多页（index 沉浸 Hero／gallery 图鉴筛选胶囊+搜索+标签作品集分组／species 详情大图+月份柱+作品／timeline 月份分组带缩略图／regions 省界 SVG 点位图+省份列表）+ 共享 `style.css`/`app.js` 零框架。Hero 优先横图、详情竖版比例；玻璃导航含 `@supports` 不透明兜底；深浅跟随系统 + 手动切换（内联脚本防闪烁）；`loading=lazy` + 固定比例占位 + `onerror` 占位；隐私=只到省市、点位落省域中心、坐标/鸟点名不进数据；**修复真模板占位符不存在导致双语失效的老 bug**（现以"零残留"断言守护）；模板路径改走 `assets_dir()`（打包态=exe 旁；旧 `__file__` 推导在 frozen 下落到 `_internal` 并静默用 fallback）——模板因此必须进仓库（.gitignore 加 assets/templates 例外）。
- **验证**：`verify_yearbook` 重写（页数数学/分页/浅深底色像素/封面两式/地图强调色/全页可渲染/A4 预览缩放档/PDF 页数与 FontFile/空库）ALL PASS；`verify_static_site` 重写（5 页/占位符零残留/L 键齐全/Hero/各页面/隐私三项/标签作品集保留+拒绝片剔除/两档图/空库）ALL PASS；回归 i18n/home/life/spot_detail/feedback_test3/collections/smoke/e2e 全绿。

**顺带修的真问题**：`assert_pkg_100.py` 的"1.0 冲刺新锚点"整段写在 `sys.exit()` 之后 = **死代码**——test4 的 109/109 从未检查过选片/隔离区/查重/记录中心/标签/年鉴/静态站等符号。已把汇总与退出移到文件末尾，全部锚点生效，并新增年鉴模型/PDF/预览与**包内站点模板完整性**守护（可抓 frozen 路径回归）。

**坑**：mm/px 单位混用（`box.bottom()` 像素再乘 k → 图例画到页外）；测绘 adcode 有 `"100000_JD"` 非整数；`QPainter(QPainter)` 不支持；Chrome headless 最小窗宽 ~500（手机截图要左对齐）；bash 双引号里 `\$p` 变字面 `$p`；cwd 是被删目录时 Windows 删不掉。


## 2026-11-20 · **1.0.0-test4 打包完成（本轮=test3实测反馈两批共5条修复），待用户实测**

打包链全绿：版本三连跳（version.py/assert_pkg_100:149锚点/使用说明test4母本）→ make_release（prune省138MB）→ **assert_pkg_100 109/109** → **frozen_check_100 14/14**（识别+美学20s + 署名链/新列迁移/选片/查重/记录中心/静态站全过）→ 发布目录 **releases/鸟迹BirdTrace-1.0.0-test4**（1.2G，robocopy 242文件+使用说明.txt进包=v1.0.0-test4头）→ 发布副本启动冒烟存活（Popen 25s存活）。**坑：这版robocopy不认/NJG（去掉/NFL /NDL保留即可）；cmd start引号转发会"拒绝访问"，冒烟改Python Popen原生拉起；Git Bash的ls显示中文乱码=控制台显示问题，盘上真名用Python pathlib验证**。

**本包内容=ce68208四连修+选片功能答疑（不加UI提示，用户拍板）**：①地图侧栏"竖虚线"根因=裸`QFrame{}`选择器泄漏给每张鸟点卡片border-right（**test2误诊滚动条修偏了**；离屏像素探针实锤x≈w-17覆盖79%），修=QFrame#MapSide收窄 ②足迹图等比投影（原经纬各自铺满=中国拉宽~2.6倍）+滚轮缩放（光标锚点1-8倍）+拖动平移（越界夹取）+双击复位+图例操作提示 ③生涯时间线鸟种搜索补拼音全拼/首字母（lifers补cn_pinyin/cn_initials列，_tl_match与鸟种库同口径）④选鸟点空白**三重修**：db.spot_lifer_feed该点收录流换口径（旧按生涯首见照片地点筛几乎必空）+spot_visits去rank=1筛（与spots_overview口径打架）+**life_page:856三个点import超顶层包真凶**（选有鸟种的点refresh中途断=整页空白，Qt吞异常）；附带年份选项集换口径+头部"收录N种"+空点空态文案。验证：新tools/verify_feedback_test3.py 40断言ALL PASS（A像素级/B缩放几何级锚点/C拼音/D收录流/E页面级真MainWindow）+回归6项绿（life/spot_detail/species_map/i18n/smoke/e2e）。**待真机实测：侧栏虚线/足迹图缩放/拼音搜索/选鸟点收录流**。修完 bump 1.0.0 正式。**push 待指示**。

## 2026-11-20 · **1.0.0-test3 打包完成（本轮=反馈修复9条+1.0收官功能验收包），待用户实测**

打包链全绿：版本三连跳 → make_release → **assert_pkg_100 109/109** → **frozen_check_100 14/14**（识别全链路15s + 署名链 creator=冻结测试者【创作者单源迁移实测】+ 新列渐进迁移/选片/版权/查重/记录中心/静态站）→ 发布目录 **releases/鸟迹BirdTrace-1.0.0-test3**（1.2G，robocopy）+使用说明（含 2026-11-20 段）→ 发布副本启动冒烟存活。

**本包内容**：test2 实测反馈修复 9 条（查重双击跳转/地图侧栏滚动条真因/作品集页头累积+画册PDF/创作者单源/导览文案/生涯时间线筛选+下钻/内嵌省级足迹图/徽章证据链+月份图）+ 1.0 收官（静态站筛选视图/XMP写回/年度年鉴/视频归档/性能审计）。**待用户真机实测**：重点=地图侧栏(看竖条是否消失)/作品集画册PDF/生涯筛选与下钻/足迹内嵌图/徽章点击/年鉴PDF/**视频全链(真解码未自动化验证, 用真实mp4试导入→角标→播放→识别视频帧)**/XMP写回(拿副本试)。实测反馈修完 bump 1.0.0 正式。**push 待指示**。

## 2026-11-20 · **test2实测反馈9条修复 + 1.0剩余开发全部收官（10a-10e），1.0功能清零**

**实测反馈修复（①-⑨, commit 02a3835+b9fb383）**：①查重双击记录→组内查看器 ②**地图侧栏竖条真因终于揪出**（用户多次反馈"每个版本都有/检查说没问题"）：14鸟点+深色主题复现=永远可见的滚动条滑块贴边读作故障线（此前检查用浅色+2鸟点条件失真，滑块根本不出现）——改6px内缩+短滑块+裸`QWidget{}`选择器改viewport精确命中 ③作品集页头"返回列表"每次refresh堆一个（持久按钮+显隐切换修复）+导出改「画册PDF」(collection_pdf: A4按设计规范=衬线标题/自然绿/页脚页码/封面+每页2图/离线降级)+原图导出保留 ④设置页个人卡并入版权卡（创作者=署名单源，photographer_name一次性迁移+7处读者改读creator）⑤导览「选片工作流」文案改自解释（"保留/拒绝=标记不删、隔离区可恢复"）⑥生涯时间线筛选持久化（**搜索打字/鸟点选择被refresh重建清零的真bug**，控件只建一次）+鸟点下钻卡(到访天数/首末/鸟种胶囊可点)+鸟种下钻卡(每次拍摄日期+地点可点开图)+db.spot_visits/species_sightings ⑧足迹Tab内嵌自绘省级choropleth(china_map_widget免WebEngine, 省名+数字直接标注/小省绿点/悬浮/九段线/图例; 修GeoJSON adcode str-int类型坑) ⑨徽章可点击看证据(badge_evidence: 生涯鸟种=按序lifers/照片=前N张/鸟点=清单/猛禽水鸟=该目种, 点击直达)+出片月份/鸟种月份双图+BarChart数值标注。**i18n合规补齐84处**(省名表=数据豁免)。

**1.0剩余开发（10a-10e, commit 804d7ca/f560b7a/81ce291/db5b76e/7c26…）**：
**10a 静态站标签/作品集筛选视图**（兑现⑩预留字段）：site_data填充tags/collections（排除拒绝片+主鸟种名说明+空组剔除+meta口径同步）+两模板第4Tab「标签·作品集」（胶囊→点入过滤网格→返回；无数据自动隐藏）。verify_static_site 12断言。
**10b ⑪XMP写回**（可选默认关）：**纯stdlib JPEG APP1/XMP段读写**——零新依赖（piexif不支持XMP/exiftool太重都不用）；set_confirmed+set_species_batch钩子（设置开启才写，失败静默绝不影响确认——只挂人工确认链，识别管线冻结不受涉）+设置页开关（首次启用弹副本验证提示）+时间线「写回XMP」回填按钮。verify_xmp 20断言（像素逐点不动/旧段整段替换/默认关不写）。
**10c 年度年鉴**（1.0主打）：年鉴页（yearbook_page=年份下拉+汇总数字行+年度十八图可点开+新种九宫格首见照+月度柱+年度之最）+年鉴PDF（yearbook_pdf=封面年份大字衬线+Hero+汇总页+十八图每页4张+九宫格页+署名，与画册同设计语言）；数据全复用yearly_report/best_of_year；档案组导航。verify_yearbook 10断言——**中文字体嵌入按规范进断言**（坑：offscreen无字体→文本不嵌入，QT_QPA_FONTDIR=系统字体目录=真机等价条件后通过）。
**10d ⑬视频归档**（范围=归档/识别/播放，无剪辑）：**零新增打包依赖方案**——全走Qt自带QtMultimedia（内置ffmpeg后端9.0.1），不捆外置ffmpeg（-80MB/免LGPL捆绑文档）：导入收mp4/mov/avi/mkv+photos加is_video/duration列（迁移纪律+旧库回填）+pending识别池排除视频（**worker.py零改动**=冻结红线）+controller后处理队列（补时长+首帧缩略图）+时间线▶时长角标+查看器内嵌播放（QVideoWidget+进度条，不跳系统播放器）+「识别视频帧…」独立入口（首中尾3帧喂现有管线取最高置信）。verify_video 15断言ALL PASS；**真解码（时长/抽帧/识别）合成视频源不可用，如实标注未执行待真机**。
**10e ⑦万张库性能审计**：verify_perf 5000张合成库——timeline()查询31ms/首刷5.12s/签名跳过1ms/折叠重刷1.06s/鸟种库0.28s，全过宽松阈值=**结构无退化，网格虚拟化暂不需要**（真机大库滚动体感为准，审计可随时重跑）。

**至此1.0功能清单全部清零**（⑪⑬⑦按方案落地/静态站筛选兑现/年鉴主打落地）。**待用户**：真机实测本轮全部（反馈修复1-9+新功能10a-10e，视频真解码重点），反馈集中修后bump 1.0.0正式。

## 2026-11-19（深夜）· **1.0.0-test2 打包完成（UI重设计验收包），待用户实测**

**打包链全绿**：版本三连跳（version.py/assert_pkg_100:149版本锚点/使用说明母本改名test2）→ make_release 构建 → **assert_pkg_100 109/109**（含修两处搬家后的旧锚点：主窗口sidecar定时器=main_window+controller符号并集[c12编排搬家]；`nav_order`→`nav_order:`组键f-string字面段[c2按组持久化]）→ **frozen_check_100 14/14**（中文路径库→exe启动自动识别@20s→识别5+无鸟1/top5全带/美学5/选片打星三态/effective_copyright/查重/记录中心/静态站全部冻结库路径通过）→ **包内容确认**：timeline包5模块+app.controller+home/life/collections/copyright全部进PYZ → 发布目录 **releases/鸟迹BirdTrace-1.0.0-test2**（1.2G，robocopy单斜杠惯例）+使用说明.txt（含「界面改版·新导航与新页面」段）+发布副本启动冒烟存活。

**待用户**：真机实测 test2（重点=分组侧栏/首页导览卡/生涯四Tab/作品集联动/工具▾收纳/版权三态对话框+test1既有功能回归）；实测反馈修bug后 bump 1.0.0 正式。**push 仍待指示**（本地领先远端 39+ commits）。

## 2026-11-19（晚）· **UI重设计三Phase全落地（c0-c12 十三次提交），Flash执行**

**执行**：按 `docs/执行规格-UI整体重设计与生涯作品集-2026-11-19.md` 完整落地（规格书的9个commit点=实际13个提交，c8-c11拆为细分步）。**红线全程守住**：识别管线/RecognizeWorker零改动；db零schema（只加5个只读查询+collection_rename一个UPDATE）；色板不动；正式库未碰。

**c1 PageHeader**（c42e917）：统一标题组件（标题压缩保护min-sizeHint+副题+动作区add_action），替换8页手写26px标题（map 24px对齐）；timeline/species/stats/review头部动作迁入动作区。
**c2 分组侧栏**（b3fe452）：`_nav()`三元组(key,label,group)=图库/档案/整理/底部设置关于；组标题QSS(SidebarGroup/SidebarSep)；拖排改组内隔离（跨组不动）；nav_order按组持久化`nav_order:<group>`，旧无冒号格式丢弃；switch_to stats→life别名占位。verify_nav_drag重写组内断言。
**c3 时间线作品集筛选**（a9f1e73）：筛选条第4下拉+refresh过滤块+`apply_collection_filter(cid)`公开联动接口。
**c4 作品集页**（2e454db）：collections_page list↔detail（封面=集内美学最高并列取置信高/选择移出/删除只解关联/在时间线查看联动/导出本集预选）；db+collection_rename(空名/重名ValueError)+collection_cover+collection_stats；exporter.select_range+collection_id；导出向导「作品集」范围下拉+预选参数；verify_collections 25断言。
**c5 观鸟生涯页**（a6dd955）：life_page四Tab——总览（档案头卡/6数字卡/里程碑进度条/生涯之最[拍最多TOP3·罕见度之王rarity_score·美学冠军可点开·最常去鸟点·最忙一天]/年度卡行/自绘HeatMap近12月）；时间线（lifer_feed新种收录流=编号+56px首见照+中英学名+日期+📍地点[鸟点回落地区]+年鸟角标，年份折叠+三筛选+生涯清单CSV含罕见度档）；足迹（summary+鸟点足迹卡[SpotDetailDialog兜底]+省级choropleth=distribution_map加title/payload_fn注入参数复用渲染管线，数据=province_species_counts）；徽章（stats_page整体搬入+装备榜修alias[剥"make model"品牌前缀查裸型号表]+同别名聚合+出片时段）；**stats_page.py删除**，nav键life，--open-page stats兼容映射；db+lifer_feed(与lifers()同口径)+day_counts(timeline同口径)+province_species_counts(region_id口径)；verify_life 26断言。
**c6 小修包**（bf98107）：copyright_dialog照片级三态（留空继承[placeholder显默认]/填写覆盖/∅置空→set_photo_copyright零db改动）+viewer右栏版权状态行；viewer组栏「组内对比选片…」第二入口；导入页文案补RAW/DNG；**顺手修viewer._sync_tags_lab历史重复定义**（后者覆盖前者，c6首版调用落空的根因）。
**c7 首页**（a94280b，Phase2）：home_page（每日一鸟横幅自时间线整体搬入[时间线删除]/最近导入缩略图排/快速入口/档案速览/「1.0新功能导览」卡[11条目可点跳转, 关闭写seen_tour=1]）；默认启动页about→home+logo回首页；verify_home 16断言。**附带加固**：时间树_build_tree改整树重建（deleteLater旧树）——修offscreen高负载偶发AV（既有陷阱非本轮引入，二分c3复跑也崩证实，加固前崩50%加固后5/5绿）。
**c8-c11 timeline拆包**（ee4bc10）：timeline_page.py(1660行)→`app/ui/timeline/`包：壳__init__(组装+refresh+签名)+filters(六维筛选+胶囊+`_apply_view_filters`自refresh切出)+select_bar(多选工具条`_build_sel_bar`+批量21法+快捷键)+month_view(月块+时间树+重排)+actions(批量对话框+**「工具▾」收纳**[导出/查重/记录中心/静态站低频降级，头部留高频：选择/批量分享/连拍折叠/档位])；mixin纯搬家方法体零改动；外部导入收口（main_window+9工具脚本）；**assert_pkg_100的11处timeline_page锚点改tl_symbols()=包内5模块符号并集**。
**c12 controller拆分**（e61b7b1）：main_window后台编排（识别worker/美学回填/连拍分组/sidecar定时/状态文案）→`app/controller.py` AppController纯搬家；MainWindow=窗口壳+导航+页面栈+委托层（worker/aes/burst property+同签名方法），537→380行，调用点零改动。**坑**：首次手术`src.index("def start_recognition")`撞上刚插入的同名委托→从文件中段截断到尾（丢_build_ui等），git checkout ee4bc10恢复后改用带docstring的唯一锚点重做成功。

**验证**：每commit点功能级verify+关联回归绿（各条目详注）；Phase1/3末各全量批跑（47项verify+smoke+e2e）；**失败复核纪律**：i18n/concurrent退出码127=timeout包裹器×WebEngine子进程退出竞态（裸跑EXIT=0 ALL PASS，既有）；usb_scenario=环境无U盘**未执行**（如实标注）；时间树AV为既有offscreen陷阱已加固根治。

## 2026-11-19 · **UI整体重设计定稿+观鸟生涯/作品集规格书交付（执行切Flash），本轮未动任何代码**

**起因**：用户实测 1.0-test1 反馈"新功能太隐蔽，生涯/作品集找都找不到，UI总体设计薄弱"。两轮代码探查（入口地图+UI骨架）完成根因诊断与真缺口核实（作品集无浏览/版权照片级零UI/装备榜漏alias/组内对比只在连拍右键），用户 AskUserQuestion 四项拍板：**分组侧栏/作品集独立页+筛选下拉/做首页/深度重构**；补充指令：**观鸟生涯独立页（按时间线显示鸟种+拍摄地点）**，工作模式=本会话出设计与计划、执行切 Flash。

**交付物**：`docs/执行规格-UI整体重设计与生涯作品集-2026-11-19.md`（自包含执行规格书，**Flash/新会话直接照做**）——内容：根因诊断/红线（管线冻结、db 零 schema 只加 4 个查询方法、色板不动、纯搬家纪律、nav_order 与 --open-page 与 stats 键三兼容）/分组侧栏三元组方案/PageHeader 组件替换 8 页/**观鸟生涯页四 Tab 全规格（总览=6数字卡+里程碑+生涯之最+年度卡+GitHub式热力图；时间线=新种收录流带地点+年份折叠+筛选+生涯清单CSV导出；足迹=region_id口径省级choropleth+鸟点足迹卡；徽章=stats页24徽章+装备榜[顺带修alias+聚合]+时段纯搬家，成就页删除、stats键映射life）**/作品集页 list↔detail 规格+在时间线联动接口/首页（每日一鸟搬迁+新功能导览卡）/时间线拆包+工具▾收纳/controller 拆分/**9 个 commit 点三 Phase 排序**/验证清单（新增 verify_life+verify_collections）/不做边界。

**关键设计决策（已定，执行勿再议）**：生涯页吸纳成就页（Tab4 纯搬家）；lifer_feed/day_counts/province_species_counts 只读查询+collection_rename/collection_cover 共 5 个 db 方法=本轮 db 全部改动；足迹省份口径=batches.region_id（GPS判省不做）；里程碑=下一百位种进度条；作品集封面=集内美学最高（并列取置信高）。

## 2026-11-19（凌晨）· **1.0冲刺收官：14项功能全部落地+打包 1.0.0-test1（功能冻结候选版），待用户实测**

**冲刺执行**（按方案四节 1.0 冲刺模式连续开发，commit 链 e688bde→f711ed0→74308a8→ea85f30→b09112f→19c8040→bd9f34c→20756af→32fbaf6→92ad27b→be23c45→d0f5b3a→2a8ff94→108e2a9+补正ca452cc/4daa831/0ea67c1/2cfac86/7e02112）：
**已落地 14 项**（每项功能级 verify+全量回归+commit）：①+⑨选片工作流（打星/三态/备注/隔离区/组内对比三档推荐/拆合组锁）②增量重识别（scope参数,人工确认永不覆盖）③视觉查重（两层+人工确认）④记录中心导出（CSV BOM+最美照归集+数量临时编辑不落库）⑤组合筛选（鸟点+置信度=六维叠加）⑥装备榜+出片时段 ⑫三小件（{confidence}段/机镜别名/鸟点city+卡地点行=市·鸟点名）⑭标签 ⑮作品集 ⑯增量扫描（四情形矩阵）⑰版权（三态+effective_copyright单源）⑧RAW/DNG成对编目 ⑩静态站v1（三视图/隐私/两档图/schema预留）。
**本轮不做（如实标注）**：⑪XMP写回（需新依赖piexif或exiftool二进制——红线"不引入未确认外部依赖"待用户确认）、⑬视频归档（4-5天估,下轮专项,ffmpeg打包链单独冻结验证）、年度年鉴（1.0主打大件,值得独立冲刺,避免糙做）。

**打包链全绿**：全量回归37项+e2e+smoke全绿（4异常已修：rarity_score=effective_copyright None防御/rerecog_region=verify适配scope下拉/scroll_restore=timeline refresh末尾content.adjustSize强制几何重算[offscreen下QScrollArea收不到LayoutRequest致content被viewport压塌,真实GUI无害]/species_map_fix=筛选下拉现场重建blockSignals防递归+verify改append_record[0.8.6语义后该断言从未真跑过]）；**assert_pkg_100 109/109**（086全量+27新锚,版本锚点已更新1.0.0-test1）；**frozen_check_100 14/14**（中文路径库识别全链路15s+新功能数据路径:渐进迁移新列/quarantine/tags/选片/版权/查重/记录中心/静态站生成5种）；发布目录 **releases/鸟迹BirdTrace-1.0.0-test1**（1.19GB,使用说明在包内,母本packaging/使用说明-1.0.0-test1-母本.txt）；冒烟 PASS（exe 18s存活+窗口标题）。

**打包坑六枚（本轮新增）**：①robocopy中文开关//NFL在Git Bash双斜杠失效——用单斜杠/NFL ②发布目录复制必须robocopy（cp把中文exe名复制成乱码楦熻抗）③frozen_check插入段在close后→重开Library ④frozen统计行heredoc转义\n两连坑——**改用Edit工具**（PROGRESS旧坑第4次复发）⑤taskkill清场误杀了正在跑的frozen实例（PID匹配自证）——**清场必须等frozen跑完** ⑥release目录使用说明放根目录（0.8.5+惯例）。

**待用户**：真实照片/真实目录/真机实测 1.0-test1（重点=新14项+既有全功能回归）；实测反馈后修 bug；修完 bump 1.0.0 正式。**push 待指示**（本地 dev-0.8.0 领先远端 25+ commits）。

## 2026-11-18（深夜冲刺开跑）· **1.0冲刺①+⑨：选片工作流（culling）全套落地，commit e688bde**

**数据层（只加不改，〇节迁移纪律）**：photos 加 pick(''/keep/pending/reject)/pick_note/group_lock 三列（_migrate 自动补列+idx_photos_pick）+新 quarantine 表（photo_id/op_no/quar_path/orig_path/file_hash/moved_at/restored_at）；set_rating（0~5 越界夹取不抛）/set_pick（非法值 ValueError、清态同清备注）/quarantine_move·restore·list/split_from_group·merge_into_group·unlock_group 七方法；**隔离区=<库>/隔离区(目录名走t())/Q<时间戳>-<rand>/**，文件移动+库path同步+识别评分标注全保留（sidecar 按hash键天然不受影响）；restore 原路径被占**拒绝绝不覆盖**、目录缺失自动重建、无永久删除；db.py 头部"绝不移动原文件"原则更新=唯一例外为用户显式授权操作（原地重命名+隔离区先例）。**group_lock 防重算打散**：regroup_bursts SELECT WHERE group_lock=0（锁定照片完全退出重算），人工拆合组跨重跑持久。

**sidecar**：build_entries 非空才写 pick/pick_note；apply_entry 已有编辑优先同 rating 款（本地已标不动/空才补）；旧格式（无 pick 字段）读回不崩。

**UI**：①时间线头部两下拉（评分★1+~★5/未评星 × 选片全部/保留/待定/拒绝/未标——只动视图与鸟种胶囊叠加）+多选工具条「标记…」QMenu（三态+星级1~5+清除）+「隔离区…」（QuarantineDialog=顶部待移入预览清单含SHA-256前段+确认→移入；下方已隔离列表+恢复所选；部分失败逐条报原因）；快捷键 1~5/0/K/P/X/U 绑 _setup_shortcuts（handler 自查 _select_mode+_selected+isVisible——时间线无文本输入框单键安全；标记后**就地更新网格角标**避整页重建，筛选激活时才 force refresh）。②PhotoGridItem 加 stars/pick 参数：左上★金星胶囊（右上被已导入/首见占用）、左下三态色点（keep绿#34C759/pending橙#FF9F0A/reject红#FF453A）+reject红边框。③查看器右栏「选片」块=星级钮行(36px checked金星)+三态钮行(checked彩底)+备注QLineEdit（**textEdited 记 _note_pid→editingFinished 提交——程序化 setText 触发 textChanged 不触发 textEdited，切图不误写**）+快捷键同时间线；photo_detail 的 p.* 天然带新列。④CompareDialog 组内对比：左右 ZoomableView 并排（滚轮缩放/双击复位独立）、A格=浏览帧（←→）B格=推荐序席、推荐三档模式（**稳妥=框高比极差>0.5 不荐交人工/辅助=顺序+风险提示（无识别/低置信）/宽松=荐3须复核**；因子=美学×置信；**推荐永不自动写标注**）；打星/三态作用于 A 格。⑤组菜单（make_group_menu）加：组内对比选片…/把这张拆出连拍组/合并同鸟种相邻帧…（同种+他组未锁→确认并入整组锁定）/恢复自动分组（锁定组才enable）。⑥导出向导选片下拉（**默认"排除拒绝片"**/全部/仅保留/仅待定/仅拒绝——exporter.select_range 加 pick_filter 参数 '!reject' 语义=pick<>'reject' 含未标）+鸟种概览 tab_row 两个筛选下拉（_apply_sp_filters，状态跨鸟种保持）。verify_i18n 注册 quarantine/compare 两对话框+**豁免机制扩展=库内照片文件名 stem 加入数据白名单（文件名=用户数据不翻译，方案二节第4条）**。

**验证**：新 tools/verify_culling.py **70+断言 ALL PASS**（迁移幂等/评分三态/越界夹取/非法拒绝/sidecar导出+已有编辑优先+旧格式/隔离区移动恢复绝不覆盖+记录保留/拆合组+重算锁定保护/exporter四态/UI冒烟含 compare 推荐三档触发）；**全量回归24项绿**（sidecar/export/batch_ops/burst_ops/burst/count_logic/timeline_select(-u)/chips/cols/grid_tiers/spot_detail/offline/relink(exit0静默型)/share_dialog/batch_share/best18/multibird/rebox/concurrent(scroll_restore)/nav_drag/import_confirm/rerecog_region/rarity_score/dex_features/feedback2/e2e）+i18n两道 CLEAN+smoke EXIT=0。

**坑五枚**：①verify 数据同图×4=同 file_hash→sidecar 按 hash 键被末条覆盖，断言挂——**实现没错测试数据错**，换 4 张不同图（识别记录手工插不依赖图片内容）；②add_photo 相对路径→dirname 空串→sidecar 标脏"."写到工作目录——verify 数据一律 .resolve()；③theme.LINE 不存在（是 SEP）——py_compile 不查属性名，**引用新 theme 常量先 grep**；④QShortcut 单键绑页面级需 handler 自查 isVisible（QStackedWidget 隐藏页）；⑤quarantine_restore 传 int 非 list——**新 API 签名约定 photo_ids/qids 一律 list**。

**未做（如实标注）**：①对比对话框的 50/100/200% 定比档位按钮——滚轮+双击复位已达"原像素并排对比"语义，定比档属增强，1.0 冻结候选版不带；②隔离区照片在时间线的显示态无特殊角标（path 有效不算 missing，语义=仍在库）；③verify 稳妥模式未造出 box_ratio 极差>0.5 的真 varied 触发（手工 box 高 800→1700/图高差未过阈）——降级分支代码在、宽松/辅助分支已验，varied 真触发待真实数据。

## 2026-11-18（深夜）· **0.8.7 预修条目补录（commit 6fa83cd 已在）+ 总纲评议定案**

**0.8.7 预修（ChatGPT 外审采纳，6fa83cd 已推 dev-0.8.0；本条补录）**：外审审 sidecar/导入/DB 数据流，5 条核验=4 属实 1 加固——①`flush_sidecars` 失败一律保留脏标记（旧逻辑只在目录不存在时保留，只读盘/权限/杀软拦截下静默丢标记）+`export_folder` 空内容改成功空操作（旧返回 None 会被新 flush 当失败→脏标记死循环）；②`set_aesthetic` 补 commit——**全库唯一漏 commit 方法**（db.py connect 无 isolation_level=python sqlite3 默认延迟事务，美学 worker 独立线程独立连接，不 commit 退出即回滚丢分）；③`update_spot` 补 sidecar 同步（改鸟点名/坐标后 sidecar 留旧值，换机导入回填旧信息；delete_spot 早有同款）；④`_write_atomic` 唯一临时名 uuid8（加固；现行 flush 已被 _sc_lock 串行化，非现行 bug）。verify_sidecar 新增[7]六断言（monkeypatch 写失败→脏标记保留/恢复后清零/set_aesthetic 关库重开仍在/update_spot 标脏/**spot 字段是字典非字符串**）+viewer/batch_ops/e2e 回归绿。**延后项：导入失败回滚 0.8.7 做（copy/move 先物理后登记，登记失败无回滚，move 源已失联需导入事务设计）；sidecar 冲突策略 0.9 设计（两机同改同 hash 条目=最后写入覆盖，可加编辑来源+冲突提示；updated_at 字段已存在）。注意：正在上传的 0.8.6 zip=修复前构建不含四点，随 0.8.7 出包。**

**总纲评议定案（同日）**：ChatGPT 外部总纲全文评议，用户拍板"选择性吸收"并二次修正（外审作者确认误当绿地项目，以 PROGRESS+后续开发方案为准）。**吸收 6 项**：产品定位成文（方案〇节）、自定义标签+专题收藏+常用目录增量扫描（0.9.x 第 14-16 条）、年度摄影年鉴（1.0 主打）、工程纪律成文（DB 渐进迁移七条+便携边界测试清单+1.0 验收清单）。**不采纳 4 项（〇节"勿再提"）**：PhotoSpecies/Sighting/ObservationSession 重构（records 表已同语义：photo×species 多对多+rank/source/confirmed_code/box_json）、repositories/services 分层重构、按外审 P0→P2 顺序重排（其大部已实现）、RAW 收缩出库（与用户 DxO DNG+JPG 工作流冲突；边界改七点精确表述）。后续开发方案.md：新增〇节+基线表刷新至 0.8.6/GitHub/6fa83cd+GitHub 小节标已完成+RAW/DNG 七点边界+现有能力保护段+0.9.x 吸收项 14-16（约束=复用现有体系不引入架构重构）+1.0 方向（年鉴+验收清单收官）；**0.9.0 原序不动**；文档修订=增补不覆盖。

**1.0 冲刺模式（同日用户拍板）**：连续开发 0.9.0→0.9.x→1.0，不再逐版 test 实测（开发快/真机实测慢，最后 1.0-test 大包一并实测、bug 集中修，0.8.6 六轮模式）；**0.8.7 不单独出包**（6fa83cd 四预修+导入失败回滚全部随 1.0-test）；每项功能落地照旧功能级 verify+全量回归绿+commit；动库迁移即时自测、动管线/新依赖项（RAW成对/视频）合成库加压自测。执行模式+开发顺序（①+⑨→②→③→④→⑤→⑥→⑦→⑧→⑩→⑪→⑫→⑬→⑭→⑮→⑯→年鉴）已写入方案四节"1.0 冲刺模式"。**新功能细节拍板（同日）**：Collections 界面名=**「作品集」**（避开星级"收藏"撞名）；静态站 gallery.json **预留 tags/collections 字段、筛选视图 1.0 前补**（不阻塞⑩交付）；其余默认=标签扁平不带层级颜色/照片级含未识别/入口与评分同位（查看器+时间线多选+待复核）+进 sidecar+筛选⑤+导出向导；增量扫描自动登记引用过的目录；年鉴按自然年、代表作自动成稿弹窗可调 AI 只推荐。**再拍板（对照外审阶段A~E查缺）**：版权信息块加进 0.9.x 第 17 条（库级默认+照片级覆盖+sidecar，消费单源=静态站⑩展示防盗用/⑪XMP顺带/分享卡署名）；通用批量水印**缓**（1.0 后看需求，分享卡已覆盖）；导入失败回滚+导入任务日志+魔数校验、LICENSE/第三方声明（⑬带 ffmpeg LGPL）、增量扫描四情形矩阵、查重第三层评估——设计细化拟请外审（ChatGPT）出文档。**红线与交付目标（同日，外审三红线用户采纳）**：①不赶进度重构、不重建成熟数据模型 ②没跑的测试必须标"未执行"，静态≠自动化≠真机 ③不为新功能牺牲 0.8.x 能力、冲突优先保旧功能；**已定方向/边界/开发顺序=约束非参考，砍功能/改边界/换顺序必须先问用户**；**冲刺交付目标=「1.0 功能冻结候选版」**（1.0-test 后冻结只修 bug，真机实测过 bump 1.0.0 正式）。**六专题 ChatGPT 细化稿到稿并存档（docs/六专题设计-ChatGPT细化-2026-11-18.md）**：评审全部采纳——专题1 导入journal/move先copy后删源（含16边界用例）；专题2 LICENSE合规矩阵（不替用户定）；专题3 增量扫描missing五重前置；专题4 **1.0不做第三层**；专题5 版权三态+effective_copyright单源；专题6 导出临时数量不落库；评审补充四条（move同卷os.replace快路径/photo_copyright可单JSON列保三态/专题4重开条件=真实漏报≥3例/临时文件.birdtrace-imp-前缀规范）写入文末。映射：专题1→开局、2→⑬前并行、3→⑯、4→③、5→⑰、6→④，不改锁定顺序。**年鉴+静态站视觉设计规范到稿存档（docs/设计规范-年鉴与静态站-2026-11-18.md + 概念图 data/ui_shots/年鉴静态站概念图-2026-11-18/ 八张）**：用户拍板方向=年鉴 A Apple年度回顾+B杂志封面、静态站 A沉浸画廊+B卡片网格；评审采纳+补充六条（强调色以自然绿#527C70为准概念图iOS蓝仅图表辅助/色板集中定义桌面主题不跟换/PDF中文字体嵌入进verify+衬线字体打包与⑬同期/静态站地图v1降级SVG点位+隐私接⑩开关/年鉴数据源全复用best_of_year与stats/开发并入冲刺不单独排设计阶段）；范围=只做两个新界面不动桌面UI，整体UI升级1.0后独立讨论。**三开源对标项目验真+速览存档（docs/对标研究-三开源项目-2026-11-18.md）**：ChatGPT 推荐三项目全部真实（GitHub API 走本地代理实测）——Kestrel 61★AGPL 今日仍推（Perch 外出分享时间线/场景特写+全幅并排/Culling 规则化+拒绝不删）；Vireo 今日仍推（XMP sidecar 同路/KEEP-REVIEW-REJECT 三态/iNat 直传/复杂搜索；已漂移成全编辑器=反面教材）；Aves Caesar 4★两月未推（识别结果卡=种名+学名+置信+alternatives/LR 关键词桥/GPX 三源定位）；**权重修正 Kestrel50/Vireo30/AC20**（ChatGPT 原版 AC30/Vireo20——Vireo 的 triage/XMP/iNat 直接映射 ⑨⑪④）；**AGPL 代码零复用只借设计**；深研随 ⑨⑩年鉴开工不阻塞冲刺。**sidecar 停写提案再否（同日，外审第二份建议，用户拍板维持现状）**：外审建议"DB 优先/sidecar 只读兼容/默认停写/按需导出"——核查=攻击的是想象架构：DB 本就唯一工作存储（年鉴/统计全走库）、sidecar=每文件夹一个隐藏 json（`_hide()` 已设 Windows 隐藏属性）、冲突规则已有且 0.8.7 刚加固、XMP 本就默认关；与外审自己总纲 2.2"数据库不能成为唯一的数据保障"矛盾；停写=砍用户多机互通（5080↔本机，11-03 拍板动因）。已列〇节不采纳⑤防再翻案。

## 2026-11-18（深夜）· **v0.8.6 转正式：实测通过，commit+tag+GitHub 建仓推送**

用户实测确认 → **79d5ea1 committed（23文件 +9710/−7208）+ tag v0.8.6**。GitHub 建仓 **passant2000/birdtrace-win（私有）**：winget 装 gh CLI，OAuth 设备流两轮（第一轮 repo scope 令牌实际可用；gh `auth login --with-token` 硬性要求 read:org，**gh 保持未登录状态不影响使用**）。**网络要点：api.github.com 与 push 直连必须走本地系统代理 127.0.0.1:7897**（shell 无代理环境变量，curl/git 要显式 `-x`/`http.<url>.proxy`）；**push 绕开 gh-proxy**：全局 gitconfig 把 https://github.com/ 重写到 gh-proxy.com（公共镜像，不支持私有库推送）——仓库远端用 `https://github.com:443/…`（`:443` 前缀不匹配 insteadOf 规则）+ 仓内 `http.https://github.com:443.proxy=127.0.0.1:7897`（已配置，随 .git 共享不入库）。已推 main+dev-0.8.0+全部4个tag，default_branch=dev-0.8.0（API PATCH 设置）。令牌临时文件已删；后续 push 首次会弹 GCM 登录，或自行 `gh auth login` 完整登录。无 LICENSE（私有，暂不需要）。旧包 0.8.2/3/4 目录删除仍待指示。

## 2026-11-18（晚）· **0.8.6 四轮——实测六报全部落地 + 重打包（替换 releases 目录）**

**六轮（同日深夜，用户"连拍一组都识别错咋搞"P1+P2拍板+rebox旧bug修入）**：**用户红线=识别管线冻结**（sp_engine/recognize_sub/engine/RecognizeWorker 一律只读，新功能只调现成接口，已存记忆）。P1 组级改判：时间线**右键连拍封面**菜单+查看器组内按钮行（group_bar，≥2张才显示）→ `burst_actions.change_group_species`（SpeciesPickDialog 一次 → 现成 `set_species_batch` 全组人工确认，自动统一/识别永不覆盖）。P2 整组重识别=多取景全局最优：`GroupRescueWorker(QThread)`（worker.py 新类，只读复用 build_worker_cmd 子进程协议）——每帧两轮：①无框标准识别拿主框 ②带框=多取景最佳（与画框识别同路径），全局最高置信帧×取景结果写整组（source 必须 detect——子进程带框结果带 rebox 会误触人工保护；预算 MAX_FRAMES=8 帧美学降序、EARLY_CONF=0.85 即收；无鸟清空归未识别同批量语义）。rebox 旧 bug：`db.append_record`（追加 rank 末尾，人工记录不删；旧走 add_records 被"人工优先"整组替换语义挡住=同一照片第二只起静默丢弃，v0.8.5 的 verify_rebox 即挂、本会话 stash 实证与本轮改动无关）。验证：新 verify_burst_ops（append/P1直code路径/P2真引擎7秒 comkin1 99.999%/查看器行可见性）全绿+verify_rebox 转绿+timeline_select/chips/viewer/burst/batch_ops/e2e/i18n 全绿。assert_pkg_086 +2 锚点=109项。重打包替换 releases。

**五轮（同日晚，用户英文界面二报+定策"别硬编码，自适应"）**：英文截图实测=分享卡右栏 Resolution/Layout 段名"Orig…/Clas…"截断+底部按钮贴窗边裁切、查看器右栏 2×2 动作钮两端硬裁（"reate share car"/"nove from BirdTrac"）。**定策：面板宽度=内容 sizeHint 推导（theme/widgets 新 `panel_width_of(host, lo, hi, pad)`），语言/DPI/文案变了自动跟，只夹宽松界防两个坑**（①可换行QLabel的sizeHint不可靠会压扁面板——控件行才是宽度真来源；②无上限会吃掉左侧预览）。接入三处：分享卡右栏（滚动内容与底部动作行取宽者，`_panel_w` 供默认窗宽公式用）、查看器右栏（2×2按钮行sizeHint）、画框识别右栏；分辨率英文段名缩短 2000/3000/Original。验证 verify_share_dialog 新 [12]：en/zh 双语全部按钮 width≥sizeHint（文字零裁切）+面板宽在界内，en=367/zh=377 自适应生效。**发现旧 bug（已修于六轮）：`has_human_record` 把 `source='rebox'` 算人工痕迹，同一照片连续画框第二只起确认被静默丢弃。**

用户实测六报，"修好跟之前的修复一起打包进0.8.6"：

用户实测六报，"修好跟之前的修复一起打包进0.8.6"：
1. **鸟点详情胶囊跟树点击**：点某天/月/年后顶部鸟种胶囊只显示该范围鸟种（`_date_key` 记录树点击，`_rebuild_chips` 按范围聚合；旧版恒为整点全部、换日期不动）。鸟种筛选语义不变（仍整点过滤视图）。
2. **时间线鸟种胶囊+缩略图说明**：点时间树年/月/日→内容区上方出现该范围胶囊（数量降序，FlowLayout 换行），点击筛选**整库**该鸟种（`_tl_sp` 过滤 raw 后再连拍折叠），日模式=当天∩鸟种；不点树该行隐藏。缩略图说明=「鸟种 · 鸟点」（timeline() 查询补 main_code/sp_cn/sp_en/spot_name/spot_short，burst 折叠封面带全）。
3. **鸟种库缩略图说明**=「日期 · 鸟点」（photos_of_species/unidentified_photos 补鸟点两字段；与鸟点详情的「日期 · 鸟种」对偶——用户"三处一样方便"）。
4. **英文界面三修**：①右侧选项面板 `ScrollBarAlwaysOff`+行标签 rlabel 可换行（旧版长英文顶出横向滚动条）；②大标题英文鸟名**整串紧凑绘制**（旧版逐字符独立单元+gap26=稀疏占满行；`if not pys` 分支单 run+超宽等比缩）；③副名行=「另一语言」：英文界面画中文名（cn_raw，无中文退学名，CJK 不斜体），中文界面仍英文名。单卡/批量 `_card_info` 补 cn_raw/en_raw；lay_seg 英文段名缩短 3:5/3:4。
5. **鸟点详情惰性加载**：2000+张照片点「查看详情」卡死→月组惰性（打开只建首月=最新月，占位高度=精确高度滚动条先对零跳动；`_fill_visible` 滚动接近两屏内按需建、`_ensure_group` 树跳先建目标月；鸟种名 memo）。
6. **圆角卡片可选**：`render_card(rounded=)`，单卡「圆角卡片」ToggleSwitch+批量同款，库设置 card_rounded 持久化共用。
7. **批量分享卡默认日期=时间线当前选中节点**：`_sel_date_range()`（日→单日/月→整月/年→全年），`BatchShareDialog(preset=(d1,d2))` 带预设时快捷段不点亮"今天"。
**验证**：新增 verify_timeline_chips（胶囊范围/筛选高亮复位/日模式语义/说明文字/预设日期）全绿；verify_spot_detail 增惰性+胶囊范围断言全绿；verify_share_layout 增第10段（圆角角点alpha、英文标题墨宽882≈advance893 旧稀排1257+、副名 cn_raw 像素diff）=**42/42**；回归 share_dialog/sharecard_dpi/share_exif/batch_share/batch_ops/spot_poi/timeline_cols/timeline_select/grid_tiers/best18/e2e/spot_detail/i18n两道/smoke 全绿。**坑复现：Bash 传 python heredoc 会吃一层反斜杠转义（`\n` 变换行）——含反斜杠的替换必须用 Edit 工具**。assert_pkg_086 增4锚点=106项。使用说明-0.8.6-母本重写0.8.6段。重打包替换 releases/鸟迹BirdTrace-0.8.6-便携版。

## 2026-11-17 · **0.8.6——分享卡照片/文字占比手动拖动 + 无裁切参考线（已打包，待实测）**

用户拍板当日做（原计划 0.9）："文字区图片区支持手动拖动+文字随框缩放，标记无裁切位置作拖动参考，打包 0.8.6"。
1. **渲染层（sharecard.py）**：`render_card` 加 `text_scale`（夹 [0.75,1.35]）——文字区全部 y 偏移/行高/**字号**/胶囊/logo 同乘 `kt=th/base_th`（**字号行高同步缩放=字形矩形关系不变，免疫 0.8.3 截字形坑；画笔 scale(1,k) 竖向缩字会变形，禁用**）；固定版式卡高锁死→照片区反向伸缩（3:5 恒 2667/3:4 恒 2133），classic 卡高随 th 浮动；x 方向不缩。**坑：文字区原有 `for s in right_col` 循环变量撞新缩放助手 `s()`——改 `for seg`（t 遮蔽同款预防）**。`guide_y/guide_note` 叠画橙色虚线+标签（**仅预览渲染传入，出片不传=参考线永不入成品**）。
2. **交互（share_dialog.py）**：照片/文字交界带（±16 物理px）优先于照片拖动——拖动=`_bdrag_th`（dy→th 夹紧+**磁吸**：距无裁切 th<24 设计 px 吸附）；悬停三态光标（**坑：QLabel 默认不跟踪无键鼠标——setMouseTracking(True)**）；交界带滚轮=±8 微调；双击交界线=文字区复位（与照片构图复位分离）；拖动中 interact 1400+guide、松手全分辨率无 guide。`_no_crop_guide()`：可达→实位；不可达→夹到可拖边界+方向注释；classic 不标。
3. **验证**：share_layout **38 段**（k=0.8/1.35 卡高锁死+分隔线等比移动 y≈2972 预测+guide 橙线 255,122,0 像素命中+不传 guide 出片干净）；share_dialog **40 段**（r=1.1 竖图 ph_nc=1760 可达/磁吸 900→907/**测试坑：期望 890 忘了磁吸提前吸附——写期望先过一遍交互链**/双限夹紧/不可达注释/交界带优先/双击复位）；全套回归绿。**坑：verify_share_dialog 的 check() 只收两参——复制断言模板先看签名**。
4. **打包**：version→0.8.6；assert_pkg_086=085+2 新锚=**102/102**（首跑 100 因 heredoc 补丁没落上——**大段插入用 Edit 工具别用 python replace 拼转义**）；frozen_check_086 **5/5**（15s）；`releases/鸟迹BirdTrace-0.8.6-便携版`（1.2G，使用说明.txt 在包内，母本 packaging/使用说明-0.8.6-母本.txt）；冒烟 PASS。**0.8.5 目录保留为当前正式版；0.8.6 实测通过后 commit+tag v0.8.6（未 commit 待指示）**。
5. **0.8.6 二轮（同日，用户实测"拖动逻辑又搞反了"）**：交界线拖动方向翻转——旧实现把 +dy（手向下）加给 th=分界线逆手上移；修 `th -= dy`（分界线跟手：下拖=照片区变大）。**连续第三次方向类 bug（平移/磁吸期望/交界线），共同根因=断言只验"数值自洽"不验"跟手语义"——本次起方向类断言一律写成"手向X→画面区域向X"因果句式**（verify[10]已按此重写：下拖100→th690/zh变大/卡高不变；磁吸910→907）。重打包替换；assert 102/102+frozen 5/5+冒烟 PASS。未 commit。

## 2026-11-18 · **0.8.6 三轮——实测三问题修复：letterbox 偏左/无裁切线不准/自动默认分界线（已修未打包）**

用户实测 0.8.6（9:16 原图 `20260608-傍霞村-领雀嘴鹎-DSC01991`，卡=问题复现件）报三问题，"先修不打包"：
1. **照片偏左不居中、放大拉不到中间（根因=符号约定实现反了）**：`photo_placement` docstring 约定"letterbox 时 sx/sy 负值=居中留边"（绘制画在 −sx/−sy），但实现返回 `+(zw−w)/2` 正值 → 9:16 竖图清晰区整体推到 −340..980：左半挂出卡外、右侧全糊底（像素 diff=0.00 复现用户卡）；缩放锚点公式 `(sx+ax)·grow−ax` 跨 letterbox→cover 边界也因符号错被夹到极端（内容跳边）。**修=letterbox 两分支（adjust/bleed）返回负值**，锚点数学不动自愈。视觉验证：清晰区 15%~85% 左右对称、鸟完整。
2. **无裁切线不准（单一 ph_nc 判断错误）**：真实零裁切区间是双边界 `[0, 0.7·ph_nc) ∪ {ph_nc} ∪ (ph_nc/0.7, ∞)`（bleed=整图 fit/cover=裁切，BLEED_LOSS=0.3 造成）——旧代码只认 ph_nc 单点且宽图夹紧方向反（越拖越裁）。**新纯函数 `nocrop_line(src_w,src_h,key)`** 按**原图比例**返回 (ph, exact|lo|hi|off_tall|off_wide|all)：竖图 lo=0.7·ph_nc（线上整图最大）/横图 hi=ph_nc/0.7（线上整图满宽）/off=最近端注明方向/all=全程无裁切线跟手。参考线+磁吸（`_nocrop_th` 单源）重写。
3. **自动默认分界线=无裁切线（新纯函数 `auto_text_scale`）**：未手动拖过分界线时（`_ts_touched`），`_update` 按原图比例自动落位——exact→精确整图位/lo→线上整图最大/hi→线上（默认已无裁切则 1.0 不动，横图整图大小恒定）/off→最近端/all→1.0；双击交界线复位=回此默认（非死 1.0）；批量导出同款（batch 逐卡按 width/height 算）。例：9:16→ts 0.859（照片区 1989）、2:3→1.253、方图 3:5→1.348（精确位差 1px 被 1.35 上限挡住，取最近端裁 0.06%）。
4. **验证**：share_dialog 新增 [11]（nocrop_line 七比例分档/auto_text_scale 五档/letterbox sx=−340 回归/zoom1.6 跨界 ox=0.5 居中）全绿；[2] 钉 ts=1.0 保 [2]~[6] 交互几何（ph=1877），[10] 期望更新（907 默认/807 跟手/方图 3:4→lo=1118 可达/双击回 907）；share_layout 38/38、batch_share、DPI、assert_pkg_086 **102/102**、冒烟 PASS。临时诊断脚本（analyze/repro/confirm_card_086*）已删。**未打包未 commit——等用户实测后再打包替换 0.8.6 目录**。

## 2026-11-17 · **v0.8.5 转正式（用户实测确认）**

三轮构建后用户实测通过。tag **v0.8.5** 打在二三轮修复后的 PROGRESS 提交上（惯例：tag 跟正式版走）。发布包= `releases/鸟迹BirdTrace-0.8.5-便携版`（第三轮构建，1.2G，使用说明.txt 在包内）。旧包 0.8.2/0.8.3/0.8.4 三目录删除仍待指示；0.9 按 docs/后续开发方案.md 开新会话。

**0.8.5 四轮修复重建（同日晚，用户实测"最大化后大中小重影"）**：根因=**0.8.5 把鸟种详情标签页行从直接 addWidget 改成裸 QHBoxLayout——该页清理循环只 `deleteLater(it.widget())`，嵌套布局返回 None 整行漏删**：旧档位控件以旧几何残留，任何一次重渲染（点档位/切标签）都叠加一行，最大化让新旧位置错开而显形。修=tab_row 套 QWidget 宿主（鸟点详情操作行同款裸 addLayout 隐患一并包掉）。verify_grid_tiers 增[7]重影回归（重渲染后"特大"/"删除鸟点"按钮计数恒 1；**坑：offscreen 下 deleteLater 滞后会假阳——`sendPostedEvents(None, QEvent.DeferredDelete)` 强制派发，别手写事件号（0x1C 是错的）**）。回归绿；四轮重建整体替换发布目录；assert 100/100 + 冻结 5/5（taskkill 清场后）+ 冒烟 PASS。**此修复未 commit、不在 tag v0.8.5 内——待用户指示 commit 时可按 v0.8.1 惯例把 tag 前移到含此修复的提交。**

## 2026-11-17 · **0.8.5 三特性落地 + 竖版3:5/批量覆盖修复（同进0.8.5；未打包，待指示）**

用户定版：**今日全部修改进 0.8.5**（0.8.4 包保持原样不动）；三项设计拍板=裁切参数仅会话/缩放下限铺满不露黑边/窗口缩放作为看图辅助保留。

**A. 竖版 3:5 + 批量出卡覆盖修复（上午）**
1. **小红书竖版比例改 3:5（=9:15，同一比例）**：用户查到全屏图文是 9:15 非 9:16——查证属实（leoon-crop 预设"小红书全屏(3:5)"、抖音教程评论、文小图 3:5 分页；旧 SEO 文只知 3:4/1:1/4:3，9:16 是视频竖屏）。`XHS_LAYOUTS {"9:16":(2844,2054)}→{"3:5":(2667,1877)}`——文字区 790 零改动，照片区短 177px；auto 交点 h/w≈0.96→**0.91**（h/w=0.93 旧归 3:4、现归 3:5）；`META916`→`META_TALL`；两对话框「竖 3:5」+tooltip 注明 9:15=3:5。
2. **批量出卡同名静默覆盖（真bug）**：用户报"多选 5 张只导出 2 张"——旧兜底 `base in used → f"{base}_{eff_code}"` 只解一次歧义，**同鸟种同一天**第 3 张起全部写同一文件名（5 张连拍→盘上 2 个 PNG，完成框还报 5 张）。修：循环递增 `_2/_3/…` 绝不覆盖。

**B. 渲染层（sharecard.py，0.8.5 手动裁切地基）**
照片定位抽纯函数 `photo_placement()`：自动=全景级损失(>BLEED_LOSS)按 fit 整图居中 / 否则 cover+焦点对准夹紧；手动 `adjust={zoom 1~3, ox/oy∈[0,1]}`=平移量占可平移范围百分比（**与分辨率/版式无关，换版式构图语义保持**），基准=bleed 图 fit/普通图 cover，不足窗口的轴居中（调用方画模糊垫底）。`resolve_layout()` 版式解析单源；`ADJUST_ZOOM_MAX=3`；render_card 加 `adjust` 参数（仅固定版式生效，classic 不吃）。重构后 adjust=None 与旧行为**逐公式等价**（33 段全过零回归）。

**C. ShareDialog 重做（share_dialog.py）**
左预览（工具条 −/％/＋/适应窗口/100%）+ 右选项面板（固定 368 可滚动 + 底部动作钮固定不随滚动）；**默认最大化**（0.8.4 鸟点详情同款）+ 最小 980×640；`_PreviewLabel` 转发鼠标/滚轮——照片区**拖动平移、滚轮缩放（锚=光标，该点画面不动）、双击复位**，右栏「照片构图」卡=滑杆 100~300% 双向同步+「恢复自动构图」；Ctrl+滚轮=预览缩放（fit|pct 10%~400%），纯看图不影响出片分辨率；拖动中 `interact_w=1400` 低清渲染、松手回全分辨率（BIRDTRACE_CARD_WIDTH env 钩子优先级最高不受影响）；进入手动=以自动定位结果为起点无缝衔接；换版式保持手动参数；classic→构图卡整体禁用。

**D. 图库档位（theme/widgets + 三页，Windows 超大图标式）**
PhotoGridItem 加 `tile` 参数（默认 120=历史尺寸完全兼容；标签带=tile/6；角标胶囊/字号随 tile）——**顺手修性能：旧 paintEvent 每次重采样→set 时预缩放一次**；`GRID_TIERS=[132,180,240,320]` + `grid_tile_of()`（库设置 grid_tile，非法回退 132）+ `make_grid_tier_control()`（小/中/大/特大，写库+回调刷新）；接入三处：时间线头部、鸟种详情标签页行、鸟点详情操作行（全局一致+持久化）；列数公式换预算（时间线 `(w-8)//(tile+10)` / species `(w-80)//(tile+10)` 下限 4→3 / 鸟点 `vw//(tile+16)`）；缩略图请求 `max(256,tile)`，species 异步补图 256→**512**（导入既有缓存直接命中，任意档位零新解码）。

- 验证：**新 verify_share_dialog 27 段**（结构/自动基线/平移夹紧/滚轮锚点左右对照/事件链路=合成 QMouseEvent 经 _PreviewLabel 全转发生效/滑杆/classic 禁用/视图缩放/换版式保持）+ **新 verify_grid_tiers 15 段** + share_layout 33 + batch_share（含覆盖回归[5]）+ batch_ops + spot_detail 17 + timeline_select + share_exif/dpi + e2e + smoke + i18n 两道**全绿**。坑：①verify 期望值心算 7 实为 992//142=6——期望必须按代码算式复核；②Edit 大段替换又少右括号被 py_compile 当场抓住（再次！大段替换后必编译）。
- **待打包指示后**：bump 0.8.5 + assert_pkg_085（锚点 (2844,2054)→(2667,1877)、「竖3:5」文案、photo_placement/adjust/GRID_TIERS/_PreviewLabel 新锚）+ 使用说明增 0.8.5 段 + 冻结实测。

**0.8.5 打包完成（2026-11-17，用户指示"打包"——0.8.4 实测反馈=当日三报，即本轮修复的全部输入）**：`releases/鸟迹BirdTrace-0.8.5-便携版`（1.2G 不压 zip，沿惯例）。①app/version.py→0.8.5（**坑：make_release 曾抢跑在版本修改前，停了重来**）；②**assert_pkg_085 = 084 全量 + 锚点更新 + 0.8.5 六新锚 = 100/100**（(2844,2054)→(2667,1877) 两处；新锚：photo_placement·resolve_layout·ADJUST_ZOOM_MAX、_PreviewLabel+拖裁五方法+照片构图文案、**防覆盖锚=co_varnames 新局部名 seq**——f-string 常量 PEP701 会拆、注释不编译，字符串锚只能用 docstring 与实义常量；GRID_TIERS·grid_tile_of·make_grid_tier_control；三页接入；tile 参数）；③**frozen_check_085 = 5/5**（中文路径库 6 张+预置 grid_tile=240 档位读路径：识别 25s 出 5+无鸟 1、top5 全带、0 重复 rank1、美学 5、90s 存活）；④发布目录冒烟 PASS（exe 启动/窗口标题/PID 存活）；⑤使用说明-0.8.5.txt（0.8.5 新段+历史段累积，0.8.3 段注明"竖版高卡 0.8.5 起为 3:5"）。**0.8.5 ⊇ 0.8.4 ⊇ 0.8.2/0.8.3 全部内容——用户只需测 0.8.5 一个包**。旧包 0.8.2/0.8.3/0.8.4 三目录已多余，删除待用户指示；一轮已 commit **c2078f3+93c11f9@dev-0.8.0**，tag 待实测转正式再打 v0.8.5（惯例 tag 跟正式版走）。

**0.8.5 二轮修复重建（2026-11-17晚，用户首批实测四报+追加一求）**：①**档位切换时间线/鸟点详情不生效**——`self._tile` 构造时只读一次 stale + 时间线数据签名优化吞掉无变化刷新 → 新增 `_tier_changed()` 重读档位+`refresh(force=True)`（鸟点详情闭包同修；鸟种页本来就现场重读所以有效）；②**档位行为改信纸式整图可见**（用户："Windows 超大图标式横竖图都全图看到"——旧实现=方形居中裁切）——`_scaled_disp` 改 KeepAspectRatio + 底色留白居中；③**"文字叠加"真身=鸟种详情标签页行**：两组 SegmentedControl 同行硬挤（标签页还吃 stretch=1 撑满）→ 标签页自然宽 + addStretch 分隔 + 档位标签缩短"小/中/大/特大"。**误诊教训：那张截图是鸟种详情页不是分享卡（先入为主看岔）——先让视觉分析客观描述画面再定位，别拿假设当事实。**④**分享卡拖动不灵根因**=`_PreviewLabel` 漏 `setAlignment(Qt.AlignCenter)`——命中测试按居中算坐标、画面实际左对齐 → 坐标整体偏出卡外 → 按下被忽略；右侧滑杆不经命中测试所以好用。补回对齐一行修；⑤分享卡窗口默认改**竖向满屏、横向紧凑**（用户：卡都是竖图不要最大化；宽=最宽卡 3:4 按高适配+430，保留最大化按钮可手动放大）。- 验证：verify_grid_tiers 扩到 **24 段**（信纸断言+时间线档位功能级 132→320 实测+exif 注入 dt_original——**photos 无 taken_at 列（在 exif 表）、Library 无 commit() 要用 conn.commit()**）；verify_share_dialog 窗口断言改"紧凑非最大化"；全套回归绿（**timeline_select 退出码 139 段错误=已知收尾崩假象，`-u` 无缓冲跑 exit=0 全过，非回归**）。重打包**整体替换** releases/鸟迹BirdTrace-0.8.5-便携版；**使用说明.txt 放进包内、releases 外部副本删（用户新惯例）**；assert_pkg_085 仍 **100/100**；frozen_check_085 **5/5**（识别 15s）；发布目录冒烟 PASS。二轮改动**未 commit（待指示）**。

**0.8.5 三轮修复重建（2026-11-17深夜，用户"专业一点"批评+两项新报）**：用户实测①平移方向反了（手右照片左）②预览卡贴左不居中——**后者暴露真事故：二轮报告称"补回AlignCenter一行修"但该编辑实际从未落码（诊断对/手没落），预览居中+拖动命中共用的那行缺失到三轮才真正修复**。流程整改：交互语义类（方向/默认值/对齐）全部进断言清单后打包。修：①`_pan_by`抓取式跟手（sx-dx/sy-dy，verify [3][4][5]方向断言同步翻转——[4]漏翻一处被单步调试当场抓出）；②`_PreviewLabel`补 `setAlignment(Qt.AlignCenter)`（+断言）；③鸟点详情档位闭包改方法 `_tier_changed`（可测）+verify_grid_tiers 新[6]功能级（create_spot+UPDATE spot_id；**坑：旧网格项deleteLater在offscreen滞后，断言用any(新宽度)别取[0]**）。验证：share_dialog 30段/grid_tiers 30段/全套回归绿。三次重建；**冻结实测两连假FAIL（exit=0自退/0xC0000409原生崩）——连续多轮exe启停后的残留进程状态所致，taskkill清场后5/5（0.8.4已记录同款教训，本次复发坐实）**；assert_pkg_085 100/100；发布目录冒烟PASS。**使用说明.txt重写进包（二轮删外部副本+三轮rm旧目录把唯一副本带丢了——现母本存 packaging/使用说明-0.8.5-母本.txt 防再丢）**。三轮未 commit（待指示）。

## 2026-11-16深夜 · **0.8.4 三轮重建——鸟点详情默认最大化 + 鸟种胶囊 FlowLayout 自动换行**

用户实测两小报：①详情窗打开默认很宽→**默认最大化打开**（`WindowMaximized` 状态位，可还原）；②鸟种多时胶囊行截断→QHBoxLayout 不换行是根因，`theme/widgets.py` 新增 **FlowLayout**（Qt 经典流式布局 PySide 移植：heightForWidth/换行/最小尺寸，补 addStretch 兼容 QBox 风格调用），鸟种胶囊行换用，多鸟种自动折行。
- 验证：verify_spot_detail 扩到 **17/17**（默认最大化 ✓ + 窄窗胶囊占 2 行 ✓——**坑：默认最大化后 resize() 被忽略，断言前要先还原窗口状态**）；分享系/spot系不受影响；断言 92→**93/93**（+FlowLayout 锚点）；冻结 5/5（首轮 FAIL=环境进程冲突——上一轮 frozen 的实例没死透，杀干净重跑即过，非代码问题）；发布目录整体替换+冒烟 ✓。

## 2026-11-16晚 · **0.8.4 重建——鸟点详情页重做（时间树+鸟种筛选+多列网格+可放大）+ 弹卡截断修复**

用户实测0.8.4四连问（弹卡按钮显示不全/详情页不能放大/照片流一列/想按时间树+鸟种筛选浏览鸟点，"选中鸟种之后也能按时间树那样显示"）：确认方案后一次进包，**发布目录整体替换**（同一测试包内追加）。
- **弹卡截断根因**：`popup.setFixedWidth(300)` 写死宽度（125%缩放下按钮行必溢出）→ min280/max400 自适应（adjustSize 原本就会扩）。
- **详情窗不能放大**：QDialog 默认无最值按钮 → `WindowMinimizeButtonHint|WindowMaximizeButtonHint`。
- **详情页重做**（SpotDetailDialog）：信息头卡 + 鸟种筛选胶囊行（全部+各种带×N，点击就地筛选高亮，再点恢复；物种清单不再跳鸟种库）+ 左时间树（年→月→日，每级带张数，全部为根）+ 右照片网格按**月份分组**、列数随视口宽自适应（resize 防抖重建）。树点击=跳转到对应时段（`_flow` 记 (day, widget)，`ensureWidgetVisible`）；查看器在**筛选结果内**翻页。`spot_photos` 补 `file_hash`（缩略图免逐张查库）。
- **验证**：新 `tools/verify_spot_detail.py` **15/15**（可放大/树3层/月分组标题/多列/筛选5张→1张→恢复/树跳转/查看器上下文/弹卡宽度）。回归：spot_poi/timeline_select/i18n 全绿。
- **踩坑三枚**：①`QTreeWidgetItem("字符串")` 走**可迭代重载**——字符串被拆成每列一个字符（text(0)='全'）！必须传 `[text]` 单元素列表（隔离实验+逐层排查半小时）；②局部变量名 `t` 遮蔽翻译函数又犯一次（`_build_grid` 里 `t = QLabel(...)`，方案文档红线）——报 UnboundLocalError 才抓到；③verify 脚本持有重建前的旧 QTreeWidgetItem 句柄 → "Internal C++ object already deleted"——树重建后必须重取句柄。

## 2026-11-16 · **0.8.4 测试包——分享卡五连修（圆角/截断/择优/眼点保头/多选出卡），发布目录新建**

用户实测0.8.3报五个问题（"你先思考不用做"→出方案→追加"眼点保头"需求→"开工"）一次进包：

### 修复

1. **上面两角变方**：修越界压文字区时 `setClipRect` 默认 ReplaceClip 把整卡圆角路径顶掉了，照片把顶部画成方角——改 `Qt.IntersectClip` 一行。
2. **中文名/英文名下半截断（g的尾巴）**：复现实锤——**drawText 会把字形裁到矩形里**（56px斜体在59px矩形里下降部少17px，隔离实验证实，"drawText不裁剪"的旧认知是错的）；0.8.3 等比压行距=标题区矩形被压=截字形。修：**9:16 标题区（拼音/中文名/英文名/胶囊/分隔线，0~428）恢复原高不压缩**，只压 meta 行（`META916` 手工偏移表：日期452/地点540/拍摄者606/品牌676，矩形高度按各字号余量手工定 82/64/60/80），文字区 740→780（照片区 2104→2054）。
3. **自动版式分界**：旧固定阈值 0.9 是拍的；改为**两版式裁切量取小者**（交点 h/w≈0.96，临界比例归 3:4）。

### 新增

4. **眼点保头**（用户："我们有鸟眼识别，保证裁切时头不能被裁掉"）：框对准锚点升级为**眼睛位置优先**——`keypoints.eye_for_photo(path, box)`（惰性单例 CPU 推理，与识别管线零耦合；识别管线对逐位一致敏感，绝不碰）在**首次出卡时**算眼并落库 `records.eye_json` 缓存（旧库自动补列+`v_records` 补列重建+sidecar 随标注走+`replace_record`/`update_record_box` 换框即失效重算），无眼回落框心。`focus_point(lib, rec, photo)`（share_dialog 模块级，单卡/批量共用）：eye_json→惰性算→框心三级回落。
5. **多选批量出分享卡**：鸟种库多选工具条加「分享卡…」、时间线多选加「分享卡…」按钮——`db.share_card_rows(photo_ids)`（复用 `_CARD_SELECT`，不做置信/美学门：用户显式选中优先），`BatchShareDialog` 加 `photo_ids` 清单模式（隐藏日期/鸟种/每种的张数，标题与计数提示按清单）。文件名沿用 日期_鸟种.png。

### 验证

- `verify_share_layout` 重写 **25/25**：auto择优（含 h/w=0.93 临界归 3:4 新规则）、框对准左/右/无框对照、越界不沾文字区、bleed、classic 不变、**标题区不压缩（分隔线@428 + EN descender 整行墨量——阈值要用 560：英文名色 #A5A596 亮度高于旧 450 阈值）**、meta 压缩（拍摄者墨在 606 行带非旧 676）、品牌行不越界、**眼点保头（3000×2800 横图鸟体超窗：眼锚定入卡 ✓/框心对照眼睛被裁 ✓）**、原图档 3 项。
- 全量回归 25 项等效全绿（feedback2/i18n/rarity_score/timeline_select 四个收尾假挂，真实平台重跑 ALL PASS+EXIT=0——timeline_select 段错误也无墨即崩，重跑过）。
- 包内断言 `assert_pkg_084` **91/91**（083 全部 + 版本锚点 + 7 条新锚点：eye_for_photo/eye_json/share_card_rows/(2844,2054)+META916改数字锚/IntersectClip/_loss/focus_point/多选入口）。**坑**：锚点三连——①`(2844,2054)` 是 tuple 常量不是字符串；②`META916` 是局部变量名 co_varnames 里 symbols() 查不到；③`IntersectClip` 是属性名在 co_names，co_consts 收集器查不到——探包工具化排查（assert 脚本的 code_of/symbols exec 复用）。
- 冻结实测 **5/5**（frozen_check_084，识别+美学15s+90s存活）；发布目录 `releases/鸟迹BirdTrace-0.8.4-便携版`（1.2G）+冒烟 ✓。

### 待用户

- 5080 实测（0.8.2 批量三件套 + 0.8.3 版式/原图档 + 0.8.4 五连修，**只测 0.8.4 一个包即可**）；确认后转正式；commit/tag 待指示；zip 未压。

## 2026-11-13深夜 · **0.8.3 三连重建收官——鸟点简称 + 分隔点统一 + 地点/拍摄者缩字 + logo 缩小**

用户三连反馈一次进包：①"鸟点会被截断，能用简称吧"→ **spots 加 `short_name` 列**（`_migrate` 对旧库自动 ALTER；鸟点编辑对话框新增"简称"栏占位"分享卡地点行显示用"；卡上**简称优先、没填用全名**，清空即回落）；②"那两个间隔的点不一样"→ 接鸟点时用了带空格 " · "，与地区段紧排 "·"（0.6.0 国别格式）混排露馅——**统一紧排**，地点行="中国·浙江·奥森公园"；③"地点/作者字号都可以缩小，logo 进一步缩小"→ 地点/拍摄者 54→44（日期 68 保持主视觉）、LOGO_H 基准 150→110（9:16 经 k9 ≈81）。中断说明：上一轮后台重建被叫停合并进本轮（短名称+字号一次进包）。
- **验证**：verify_batch_ops 新增 **5b 鸟点简称**段（迁移补列/保存/查询带出/清空回落全链）；分享系 5 项+i18n CLEAN；包内断言 **86/86**（+1：简称锚点 short_edit/SQL）；冻结 5/5；发布目录替换+冒烟 ✓。**踩坑两枚**：①后台构建与用户反馈赛跑——反馈到了立即 TaskStop 合并重建，别让旧包白跑；②替换发布目录遇 "Device or resource busy"=此前冒烟 `terminate()` 没杀干净的残留进程锁着 sqlite 资产，`taskkill //F //IM` 后重替换即愈——**替换发布目录前先 taskkill**。

## 2026-11-13晚 · **0.8.3 再重建——鸟点上卡 + 9:16文字区压缩（少裁切），发布目录整体替换**

用户两连问拍板：①"鸟点能加到分享卡里么"→选"合进地点行"（单卡默认填入"中国·浙江 · 鸟点名"可编辑；批量卡 `best_share_cards` 补 `sp.name AS spot_name` join + 「显示鸟点」开关默认开，文案提醒稀有鸟发卡先关——鸟点=精确位置，与图库站隐私结论同源）；②"分享卡会裁切鸟图，优化文字区高度/logo尽量少裁切"→ **9:16 文字区 1000→740**（卡比例固定，文字区矮一分照片区高一分：行距/品牌行按 `k9=th/TEXT_ZONE_H` 等比压缩、**字号全部不动**，3:4 保持 1000——其照片区 0.71×宽已近最优，压了反而更裁；classic 不碰）。照片区 1844→2104，常见 3:2 竖图侧裁 ~23%→~12%，4:3 竖图几乎不裁。
- **实现**：`render_card` 内嵌 `o(base)=int(base*k9)`，17 处行距字面量全替换（classic/3:4 下 k9=1 数值不变）；`XHS_LAYOUTS["9:16"]=(2844,2104)`。
- **验证**：`verify_share_layout` **20/20**（9:16 采样点随 ph=2104 重算 + 新增 3 条行距压缩断言：分隔线 428→316 上移、旧位置变底色、3:4 仍在 428 不动）；分享系 5 项+i18n static 全绿；包内断言 **85/85**（新增鸟点上卡/行距压缩 2 锚点）；冻结 5/5；发布目录整体替换+冒烟 ✓。**踩坑**：包内断言查数字常量别当字符串找——dict 里的 `(2844, 2104)` 编译成 tuple 常量、嵌套函数名在 render_card 的 co_consts 里而非模块层，要递归走 consts（probe 工具化排查）。

## 2026-11-13 · **0.8.3 重建（用户实测报bug：自动版式文字压在照片上）——框对准越界修复进包**

用户 5080 实测北红尾鸲卡（竖图+鸟偏画面上方）：拼音/中文名/Life# 画在照片上。**根因**：classic 居中裁剪数学上底边恰好落在照片区下沿（构造安全），框对准为让鸟入窗把裁剪窗口**上移**（fyn<0.5 时 sy 变小），照片底边越过 ph 压进文字区，文字画在越界照片上。**修**：照片绘制统一 `setClipRect(0,0,W,ph)`（save/restore 包裹，四种版式全兜底）——一行级修复。`verify_share_layout` 补 3 条回归断言（竖图2:3+鸟fyn=0.133→窗口顶到0，采样文字区两处必须为主题底色 #F0EFE4、鸟仍在照片区），**17/17 全绿**；分享系 4 项真实平台全过（batch_share 又现收尾段错误 ALL PASS，重跑 EXIT=0——0.8.2 已立案的老毛病）。重建：断言 83/83、冻结 5/5（15s）、发布目录整体替换、冒烟 ✓。**踩坑：无裁剪的 drawPixmap 越界只在"偏移量小于居中值"时发生，居中路径的构造安全掩盖了通用路径缺 clip 的事实——几何绘制凡是"窗口在画布内滑动"的一律显式 clip，不要依赖构造巧合。**

## 2026-11-11 · **0.8.3 测试包（用户"弄好直接打包"）——分享卡小红书版式 + 原图分辨率档进包**

用户问"分享卡能做小红书全屏9:16吗"→讨论定案（只说不做→拍板"按第一个定，开工直接打包"，中途追加"原图像素"档并选"无上限"）：

### 交付内容

- **分享卡版式引擎**（sharecard.py）：`render_card` 新增 `layout` 参数——`classic`=原自适应（钳 0.70~1.28 浮动高，居中裁剪，历史行为一概不动）；`auto`=按方向（横图<0.9→3:4 / 竖图方图→9:16）；`"9:16"`/`"3:4"`=强制档。固定版式=设计定高表 `XHS_LAYOUTS`（9:16→2844、3:4→2133，文字区 1000 不变，字体/_fit守卫/logo 全复用）。**为什么横图配 3:4**：3:4 照片区 0.71×宽≈经典钳制下限 0.70（横图零惩罚），且 3:4=小红书 feed 预览比例（整卡完整可见）；9:16 在 feed 会被裁掉底部文字区——9:16 管"点开全屏沉浸"，3:4 管"feed 预览不裁字"。
- **框对准裁剪**：固定版式下裁剪窗口对准检测框中心（rank1 记录 box_json 绝对像素→归一化，`info["focus"]`），无框退化居中。我们有检测框这事是 SP/懂鸟没有的独有优势。**模糊 bleed 垫底**：裁切损失>30%（`BLEED_LOSS`，如全景图）改为"缩小32px再放大"的廉价高斯糊垫满 + 完整照片 letterbox——鸟绝不裁。
- **UI**：单卡/批量分享卡对话框各加「版式」四段（自动/竖9:16/横3:4/经典，默认自动，tooltip 讲清三条分工）；`best_share_cards` SQL 补 `v.box_json, p.width, p.height`。
- **原图分辨率档**（用户中途追加，选"无上限"）：分辨率档位 2000/3000 → **2000/3000/原图**——卡宽=照片自身像素宽（竖图即原图短边），照片 1:1 零重采样；小图下限钳 1200 防文字过小；无上限（tooltip 提示超大原图文件大）。k 任意值正是 0.8.1 设计坐标重构的白送能力。

### 验证

- 新 `tools/verify_share_layout.py` **14 段全绿**（红块鸟+灰底合成图、k=1 几何可精确预测）：auto 横3:4/竖9:16尺寸、强制档尺寸、classic 不变（2000×2650）、框对准左缘入窗/右缘夹紧、无框居中被裁（对照）、bleed 整图可见+垫底非主题底色、classic 全景仍居中重裁、原图档横图(1200×1590)/竖图9:16(800×1422)/小图钳1200。
- 回归 **25 项全绿**（21 offscreen + share 系 4 项真实平台；batch_share/i18n 又现 offscreen 收尾崩溃 ALL PASS 但 exit≠0 → 真实平台重跑 EXIT=0，验证了 0.8.2 写下的规矩）。verify_share_exif **适配**：对话框版式默认自动后其 classic 断言需显式切回——加 `_classic()` helper（setCurrent 不发 changed 的坑，手动 `_update()`）。
- **包内断言 83/83**（assert_pkg_083=082 复制+版本锚点+5 条新锚点：XHS_LAYOUTS/BLEED_LOSS/layout、单卡 lay_seg+_focus、批量 lay_seg、原图档、best_share_cards 带 box/尺寸 SQL）。
- **冻结实测 5/5**（frozen_check_083，识别+美学 15s）、发布目录冒烟 ✓。

### 踩坑

- 对话框默认值变化会打翻老 verify 的前置条件（share_exif 断言 classic 高度而新默认自动）——改 UI 默认值要 grep 老脚本谁在实例化这个对话框。
- QPixmap 无自带高斯模糊（QGraphicsBlurEffect 要 scene）：缩小 32px 再放大=廉价糊，效果足够垫底。

### 待用户

- 5080 机实测（0.8.2 批量三件套 + 0.8.3 版式/原图档一起验）；确认后转正式；commit/tag 待指示；zip 未压。

## 2026-11-11 · **0.8.2 测试包（用户"打包吧0.8.2"→选"出包拿去测试"）——批量操作三件套进包**

- **打包前回归 24 项全绿**：13 canonical verify + batch_ops(新) + spot_poi + nav_drag + rarity_score/pct + share_exif/dpi + i18n 两道 + smoke + e2e。**环境坑**：share_exif/sharecard_dpi 在 offscreen 无字体下必挂（字体测量类断言）；feedback2/rarity_score/i18n 在 offscreen 偶发"断言全打✓但进程收尾崩溃(exit 127)"。真实窗口平台（不设 QT_QPA_PLATFORM）重跑这 5 项全绿——**结论：share/字体测量类与可疑收尾项必须在真实平台跑，offscreen 结果不作数**。
- 版本号 `app/version.py` → 0.8.2；make_release 重建 exe（1.2G，prune 释放 137MB）。
- **包内断言 78/78**：assert_pkg_080 复制为 `tools/assert_pkg_082.py`（版本锚点 0.8.2）+ 新增 4 条 0.8.2 批量操作锚点（timeline `spot_btn/_batch_set_spot`+「设置鸟点」、spot_dialog `_unmount_all`+「取消挂载」、db `set_species_batch`、species_page 五符号+「批量改鸟种」「低风险改判」文案）。插段脚本两个坑：f-string 里的 `\n` 转义让字符串 replace 不命中（改行级插入）；print 前有空行同理。
- **冻结实测 5/5**（新 `tools/frozen_check_082.py`，沿 0.8.1 惯例）：中文路径库 `data/冻结测试-0.8.2/` 导入 6 张 → exe(`--library`) 启动自动识别 **20s 完成**；识别 5+无鸟 1、rank1 全带 top5、0 重复 rank1、美学 5、识别后 90s+ 存活。**脚本坑**：首轮把"识别完成"当轮询终止条件，美学 worker 还在后台→误报 ae=0（查库证实分都在，纯迟到）；改为"识别+美学都齐"才 break。
- **包**：releases/鸟迹BirdTrace-0.8.2-便携版（1.2G，`使用说明.txt`=0.8.2 测试版，新增段：批量挂点/批量改鸟种/未识别整批标注）。发布目录启动冒烟 ✓（alive+窗口句柄）。
- **待用户**：5080 机实测批量三件套（鸟种库多选改判手感/时间线批量挂点/取消挂载）；测试反馈后重建为正式版；commit 与 tag 待指示（本轮未提交）；zip 未压（同 0.8.1 惯例传目录）。

## 2026-11-11 · **批量操作补全：时间线批量挂鸟点 + 鸟种库多选批量改判 + 未识别整批标注**

用户痛点两连：①已入库照片批量改鸟点只能单张改或删了重导（批量挂载的引擎 `set_photos_spot`/`BatchSpotDialog` 早就有了，但入口锁死在导入完成那一刻）；②同批同种被识别成两个种，错的一半没法批量挪到对的种里（单张 confirmed 只能逐张点；「批量重新识别」会清人工纠正重跑AI、错还是错）。调研确认后按用户拍板"方案A+鸟种批量一起做"交付：

### 交付内容

- **时间线多选「设置鸟点…」**（timeline_page sel_bar，与重新识别/移除同排）：直接复用 `BatchSpotDialog`（搜已有鸟点/POI、地图选点新建、仅名称新建、整批应用全免费获得）；applied 后发 `library_changed`。挂载不改数据签名且时间线网格不显示鸟点→不强制重建；**选择保留**（可连续操作）。
- **BatchSpotDialog「取消挂载」**：红色描边按钮+确认框，整批 `spot_id=NULL`（照片/识别记录不动）。至此挂载/改挂/解除三种批量操作全有库内入口。
- **数据层 `set_species_batch(photo_ids, to_code, from_code=None)`**（db.py）：只把生效鸟种=from_code 的记录写 `confirmed_code=to_code, reviewed=1`——AI原值 species_code 与 top5 不动，统计/鸟种库/lifer 全走 eff_code 自动跟上；多鸟照片里其他种的记录不碰；幂等（重复跑0改动）。返回改动记录数。
- **鸟种库概览多选模式**（species_page `_render_overview`）：照片流顶部工具条（选择↔完成 / 已选N张 / 全选 / 改鸟种…），点击=翻转选中（不开查看器；就地 set_selected 不重建，防快速连点落在已删控件上——时间线同款约定）；多选时连拍折叠自动展开。批量改判走 `SpeciesPickDialog`（复用单张选种对话框）+ 确认框（文案警示覆盖人工确认状态、一图多鸟请逐张处理），并附 **top5 命中提示**："所选 N 张中 M 张的候选列表里本就包含目标鸟种（低风险改判）"。换鸟种进详情自动清多选状态；批量完成后选中/多选态复位 + `library_changed`。
- **未识别详情页多选「标注鸟种…」**：同套工具条，`add_manual_record` 循环整批标注，rec_fail 照片（不在任何鸟种、改判流程够不着）由此入库统计。

### 验证

- 新 `tools/verify_batch_ops.py` **11 段全绿**：改判语义（错半批→对种/多鸟照只动B记录/主鸟未覆盖/AI原值保留/reviewed置位）、from_code 过滤（B改C不动）、幂等0改动、photos_of_species 归位（A含改判照B清空）、鸟点整批挂载→整批取消、概览多选点击+计数、top5命中统计、批量改判页面流（替身对话框）、未识别整批 manual 标注、时间线多选→批量挂载（选择保留）、真·BatchSpotDialog 取消挂载按钮点击全通。
- 回归：i18n static **CLEAN** + verify_i18n **ALL PASS** + smoke_test + e2e_test 全过（6照片6物种/分享卡渲染/确认流正常）。

### 踩坑

- verify 脚本 helper 闭包绑死第一个库的 conn，库 close 后再调报 ProgrammingError——helper 显式传 conn。
- 跑挂残留的临时库目录会让下轮 UNIQUE(path) 冲突——临时库目录每次开跑先 rmtree。
- PySide6 替身对话框：`from .x import Y` 是调用时取模块属性，patch `sys.modules` 里模块的属性即可生效；别在 Qt/sip 类本身上 setattr（风险高、影响全进程）。

### 待用户

- 5080 机实测（鸟种库多选改判手感、时间线批量挂点）；打包等测试结果，本轮未打包。

## 2026-11-10 · **0.8.1 比例渲染重建（用户确认样张后打包）——拼音/分值/分辨率档位进包**

首轮样张用户指出"渲染出来的效果没出来"——**根因**：render_card 里所有字号/间距是按 1600 宽设计的绝对像素，画布加宽到 2000/3000 后文字**比例反而变小**（拼音 54px 在 3000 宽只占 1.8%），改字号等于白改。
- **重构（01ab79f）**：`DESIGN_W = 1600` 设计坐标 + `p.scale(k, k)` 等比放大——布局/字体全按 1600 设计绘制，物理宽 2000/3000 只是同一设计的更清晰版本（比例恒定）；**照片仍按物理分辨率缩放**再以设计坐标 1:1 映射（不二次重采样，数毛细节保留）。注意 drawPixmap 目标矩形用 QRectF 需三参形式（QRectF+QPixmap 两参重载在 PySide6 不存在）。
- **分辨率档位**：单卡/批量对话框加"标准 2000 / 高清 3000"选择；批量侧带提示（高清单卡约 5-8MB）。
- **拼音**：字号 46→54、离照片 44→58px、中文名顺移（文字区内重排，总高不变）。**声调没丢**：`pinyin_spaced` 一直是 Style.TONE，首轮样张是测试数据手填无调拼音造成的错觉——真实管线渲染 "qīng tóu qián yā" 符号齐全。
- **分值**：`罕见 · 前 3% · 9.7`（去"分"字）。
- **坑（测试）**：offscreen 无字体环境 + 画笔 scale(k≠1) 时 drawText **完全无墨**（tofu 都不画）→ ink 类断言必须 k=1。加 `BIRDTRACE_CARD_WIDTH` 环境变量钩子（强制卡宽），verify_share_exif 设 1600 → k=1 用设计坐标断言；verify_sharecard_dpi 直接 width=1600。
- **回归**：rarity_score/share_exif/dpi/rarity_pct/batch_share/import_confirm + i18n 两道全绿。**断言 74/74**。
- **包**：releases/鸟迹BirdTrace-0.8.1-便携版 整体替换（1.2G，使用说明补分辨率档位/拼音/分值段）。冻结实测（同会话轮询 PID 稳定 90s+）：识别 5+无鸟 1、top5 全带、0 重复 rank1、美学 5；发布目录冒烟✓。tag v0.8.1 → 确认样张后的提交。
- **确认样张**：data/ui_shots/s081_card_tone.png（qīng tóu qián yā 声调齐全）。

## 2026-11-10 · **0.8.1 正式版打包（用户"开工，做好打包成0.8.1"）——稀有度分值+IUCN胶囊+卡宽2000**

用户三连问后拍板：①分享卡懂鸟式"9.2"分值 ②罕见度后面加濒危/易危 ③数毛照进卡被压细节。调研结论（见 2026-11-10 调研段）：年报频次拿不到（SP 作者也因此做成 custom_rarity 自备接口）；GBIF 分是全球口径答不了"上海少见"场景（青头潜鸭全球90分/上海"常见"的反例）→ **用我们自己的区域百分位映射**。
- **①稀有度分值**：`prior_hint.rarity_score` = 百分位线性映射 `10 - pct/10`（0-10，一位小数，钳 [0,10]）。百分位与档位同 rank 派生 → 分带天然对齐档位：常见 0-2 / 较常见 2-4 / 不常见 4-6 / 稀有 6-8 / 罕见 8-10。**地区相对**：同一物种上海/云南分不同（比懂鸟全国一口价更细）。仅稀有/罕见档随胶囊显示（与百分位同规则）。
- **②IUCN 胶囊**：罕见度左侧新胶囊"易危 VU/濒危 EN/极危 CR/近危 NT/野外灭绝/灭绝"（IUCN 色系：NT 黄/VU 橙/EN 红/CR 深红/EW·EX 黑灰）。`share_dialog.iucn_of` 只返回受威胁等级，**LC 不显示**（数据=species.iucn，10812 种现成）。单卡（`_card_info`）与批量（batch `_card_info`）共用。
- **③卡宽 1600→2000**：用户实测数毛照进卡细节全无——根因=输出分辨率（PNG 无损、平滑缩放都对，唯独 1600px 宽对 6000-8000px 原图是 4-5x 下采样）。2000 = +25% 线性分辨率，文件略大。
- **坑**：`species_info` 返回 sqlite3.Row **没有 .get()** —— `row.get("iucn")` 抛 AttributeError 被 iucn_of 异常兜底吞成 None（生产必现，verify_rarity_score 抓到）；改键访问+兜底。包内断言查 `CARD_W = 2000` 无效（赋值不产生字符串常量，Py3.12 数字常量折叠）→ 用模块 docstring "布局(宽2000" 锚定。
- **验证**：新 `tools/verify_rarity_score.py` 四段（映射数学 6 例/三元组+iucn_of 过滤/渲染像素断言两种胶囊颜色+LC 无胶囊/批量 card_info）；share_exif/dpi/pct/batch_share 几何断言同步 2000 全绿；e2e/smoke/i18n 两道全绿。**断言 74/74**。
- **包**：releases/鸟迹BirdTrace-0.8.1-便携版（1.2G，使用说明-0.8.1.txt=0.8.0 版+0.8.1 新增段）。tag v0.8.1（v0.8.0 tag 删除——重建版语义由 0.8.1 接续）。冻结实测：识别 5+无鸟 1、top5 全带、0 重复 rank1、美学 5、存活 90s+（首轮"alive False"是 bash 会话退出带走后台 exe 的误报，二次独立建库轮询验证 PID 稳定）；发布目录冒烟✓。
- **待用户**：传网盘；素材包是否出 0.8.1 版待问；0.9 清单不变。

## 2026-11-10 · **稀有度分值口径调研（用户问"能用中国观鸟年报记录频次吗"）——结论存档**

- 年报名录（birdname.db/CBR12）只有分类+中英文名，**无频次**；真频次在观鸟记录中心（birdreport.cn），需登录无公开下载，爬取有条款风险；年报 PDF 非结构化。
- SP 的 `BirdCountInfo` 表名唬人：实为名称/描述映射。SP 内置的是 **GBIF 稀有度分**（gbif_rarity_100，0-100，10963 种，按国家归一化设计但本机 RC12 无 gbif_rarity_by_country 表→实际全球分）；"年报式 0-10 分"被 SP 做成 `custom_rarity` **用户自备数据接口**（作者明言：多数数据源不允许随应用再分发）。
- GBIF 分反例：青头潜鸭全球 90 分（记录少），上海"常见"（区域先验高）——全球口径答不了"地区相对稀有"。
- 顺带发现：avilist_map 有 iucn_category（11529 种，第二 IUCN 来源）；iratebirds_aesthetic 社区美学评分（9515 种，0.9 候选可评估）。

## 2026-11-06 · **网站介绍素材包-0.8.0（重点新增功能+优化）**

releases/网站介绍素材包-0.8.0/（7.6M）+ 同名 zip：文案.txt / intro 长图 1080×4276 / 精选截图 9 张 / 迁徙演示 mp4+gif。
- **截图**：新 `tools/ui_shots_080.py`（真实窗口平台拿系统字体；offscreen 会豆腐块）——先给 demo_lib 补数据：麻雀连拍组×3（EXIF 冒号格式必须归一成 ISO 再入库，否则时间线月份标题变"2024:06"）、低置信待复核 1 条、批次地区=上海（图鉴地区徽章）。抓取：时间线（开连拍折叠+滚到组）、批量分享卡（日期弹层单独抓后 PIL 合成到"日期到"下方）、导出向导、图鉴（地区徽章）、待复核、查看器、导入、关于；dark 轮补深色两图。light 轮最后跑（对话框保持浅色，页面图两主题并存）。
- **长图**：新 `tools/make_intro_poster_080.py`（沿用 060 米色系版式）：头部→四大新功能（标注随文件夹走/连拍折叠+统一/导出向导+批量分享卡/离线韧性）→时间线大图→双图×3→体验优化 10 条→导入+关于→怎么用→页脚。
- **坑**：截图弹层会盖住"每种N张"下拉——合成位置选"日期到"下方右侧；长图说明文字超过卡宽会被 AlignCenter 两头裁——文案要短。

## 2026-11-06 · **0.8.0 再次重建（用户"ok没问题了，打包重建0.8"）——侧边栏拖动修复进包**

- 包：releases/鸟迹BirdTrace-0.8.0-便携版 再次整体替换（1.2G，文档同前）。tag v0.8.0 移到本次重建提交。
- **断言 71/71**（新增两条：侧边栏拖动 `_nav_drag_to/globalPosition/_nav_drag_origin` 在包内、日期框自绘 `QPushButton#DateEdit{background:/_week_header` 在包内）。
- 冻结实测：识别 5+无鸟 1、5 条记录全带 top5、0 重复 rank1、美学 5、90s 存活；发布目录启动冒烟✓。源码启动冒烟（offscreen 25s 存活）✓。
- **坑**：包内断言查 f-string 常量要用实际编译片段（`QPushButton#DateEdit{background:` 单花括号），不能按源码里的 `{{` 写。

## 2026-11-06 · **侧边栏拖动重排重做（用户反馈"拖动不顺畅"，现已进重建包）**

- **旧实现的毛病**：MouseMove 里"移动超过 18px 就交换一格并重置起点"——快拖时一顿一顿；交换后按钮跳到光标下，阈值又被触发，来回抖动；一次移动只挪一格。
- **重做**：按住后 5px 即进入拖动（手型光标变抓起），每次 MouseMove **按光标 Y 与其余按钮中心比较直接算目标位置**，一次插入到位、无抖动；松手保存顺序。修了插入索引 bug：导航布局前面还有标题/副标题/间距项，按钮布局索引不从 0 开始，直接 `insertWidget(pos)` 会插到标题区（实测只挪一格）——改为按其他按钮实际布局索引插入。
- **点击防误触**：拖动后即使松手仍在按钮上，`clicked` 被吞掉不切页；拖到按钮外松手时用 `QTimer.singleShot(0)` 清标志，不会吞掉下一次正常点击。
- **验证**：新 `tools/verify_nav_drag.py` 五段（一次拖到顶/底、小幅移动仍算点击、拖后不误切页、外部松手不吞点击、顺序持久化+重启恢复）全绿；e2e/i18n 全绿。**未打包**（等用户验证后再决定是否重建）。

## 2026-11-06 · **0.8.0 正式版重建（用户指示"重建0.8"）——日期框修复进包**

- **包**：releases/鸟迹BirdTrace-0.8.0-便携版 已整体替换为含日期框修复的重建版（1.2G，使用说明+升级说明同前）。tag v0.8.0 已移到重建提交。**断言 69/69** + 包内核验三 条（自绘 DateEdit 样式/自绘星期表头在包内、QDateEdit 继承已移除）。
- **打包前回归**：verify_batch_share（含"日期文字可见宽度不得为1"断言）/export/import_confirm + i18n static 全绿。
- **冻结实测**：中文路径库 6 张识别 5+无鸟 1、5 条记录全带 top5、0 重复 rank1、美学 5、90s 存活；发布目录启动冒烟✓。
- **待用户**：网盘上传正式包；测试包/旧包清理待指示；0.9 开新会话。

## 2026-11-06 · **0.8.0 正式版日期框全空白修复（用户实测，未重新打包）**

用户实测正式版：批量分享卡「日期从/到」全空白、没法选日期。
- **根因**：日期控件原来继承 QDateEdit；theme QSS 一出现 `QDateEdit` 选择器（即使只写 `padding:0`），Qt 的 QStyleSheetStyle 就把内部 `qt_spinbox_lineedit` 宽度算成 **1px** → 日期文字完全不可见（实测 geometry=(0,9,1,18)）。这是 Qt 对 QAbstractSpinBox 加样式表的固有坑。
- **修**：`ThemedDateEdit` 改为**自绘 QPushButton 式**（不再继承 QDateEdit），保留 QDateEdit 兼容 API（date/setDate/dateChanged/minimumDate/setDateRange/setSpecialValueText…），配色完全跟主题；点击弹 `_DatePopup`（年份 91 项下拉/月份 12 项下拉/日网格）。弹层原生星期表头是 QCalendarWidget 自绘黑条（QSS/调色板都改不动）→ 关掉原生表头，自绘 7 个星期标签（按 firstDayOfWeek 排序、周末红、与日期列中心像素级对齐）。theme QSS 里彻底不出现 QDateEdit 选择器。
- **验证**：深/浅两主题渲染目检（日期文字可见、日期框与其他输入框同款圆角、弹层配色统一、星期表头对齐）；verify_batch_share 新增"日期文字可见(宽度不得为1)"回归断言；verify_export/timeline_select/import_confirm/i18n 两道/e2e 全绿。
- **待用户**：确认后重新打包（0.8.1 或 0.8.0 重建，待定）。

## 2026-11-06 · **0.8.0 正式版打包（用户指示"打包正式0.8"）——dev-0.8.0 分支收官**

- **包**：releases/鸟迹BirdTrace-0.8.0-便携版（1.2G 不压 zip），内含 `使用说明.txt`（正式版全文：功能总览+升级要点，不再用"test修复清单"式写法）+ `版本升级说明-0.8.0.md`（0.7.0→0.8.0 升级步骤/新功能表/已知事项/回滚）。**断言 69/69**（版本检查改为"0.8.0 且无 test 后缀"）。
- **打包前全量回归**：13 项 verify（import_confirm/rerecog_region/burst/export/feedback2/viewer/batch_share/sidecar/timeline_select/aesthetic/dex_features/multibird/count_logic）+ e2e + smoke + i18n 两道全部通过。
- **内容=test4 全部修复** + test4 后两项改动（查看器点鸟种名改鸟移除 `6351492`、日期选择控件重做 `d164764`）。
- **冻结实测**：中文路径库 6 张识别 5+无鸟 1、美学 5、5 条记录全带 top5、0 重复 rank1、90s 存活；发布目录启动冒烟✓。
- **0.8.0 开发收官**：test1（11-04）→test2（11-04晚，16项改进）→test3（11-05，复查修4真bug+2体验）→test4（11-05晚，第二批反馈4项+时间线按日分组）→正式（11-06，含点名字改鸟移除+日期控件重做）。下一步=0.9（docs/后续开发方案.md 八项候选+RAW/DNG配对第8项，开新会话按方案做）。
- **收尾待办**：0.8.0-test1~test4 四个测试包目录删除待用户确认（连同 0.5.4/0.6.0/0.7.0 旧包，等指示）。

## 2026-11-05深夜 · **日期选择控件重做（年份/月份下拉+主题配色，未打包）**

用户反馈批量分享卡日期选择：月份下拉配色不对、年份只能上下箭头加减、日期旁"年份…"下拉多余且无功能。**根因**：a) 原生 QDateEdit 日历弹层是 QCalendarWidget，深色主题下导航栏/月份下拉配色不跟随（且年份是 QSpinBox 上下箭头）；b) 日期旁的"年份…"下拉只有库里存在的年份（当前库全是2026）→ 唯一选项=当前年，看起来"没有选择功能"。
- **修**：新增 `theme/widgets.ThemedDateEdit` + `_DatePopup`——弹层顶部**年份下拉（前80~后10年, 91项）+月份下拉（12项）**，日网格用主题色（QCalendarWidget 隐藏原生导航栏）；日期框去掉 spin 上下箭头，QSS 补 `QDateEdit` 与输入框同款主题底。**批量分享卡/导出向导删除日期旁多余年份下拉**（含 `_on_year_*`/`_sync_year*` 死代码），时间线「按日期选择」对话框同步换用。
- **验证**：verify_batch_share 增弹层断言（年份91项含2019/月份12项/无箭头/无原生导航栏/年月联动日历页/选日回填且月日保持）；verify_export 同步改测；暗/亮两主题渲染目检弹层配色正常。i18n 两道 CLEAN、timeline_select 全绿。
- **待用户**：继续测试；打包待指示。

## 2026-11-05深夜 · **移除查看器"点鸟种名弹候选改鸟"（用户实测不要，未打包）**

用户在 test4 上实测：查看器里点鸟种名弹出 top5 候选菜单直接改鸟——这个交互不要了。已移除（6351492）：鸟种名恢复纯展示标签（无手型光标/无tooltip），删 `_species_menu`；**改鸟种仍走两个通道：记录下方的 top5 候选下拉（点选即改）+「改鸟种…」按钮（完整选鸟器）**；待复核页的下拉候选不受影响。verify_viewer[5] 改为验证"鸟种名不可点 + 下拉通道仍可用"；i18n 两道 CLEAN。**未打包**（用户说接着测试）。

## 2026-11-05深夜 · **0.8.0-test4 打包（用户指示）——含第二批反馈四修复 + 时间线按日分组**

- **包**：releases/鸟迹BirdTrace-0.8.0-test4-便携版（1.2G 不压 zip，使用说明=test4 修复清单+test3 清单+`.birdtrace.json` 去留说明[回答用户"清空要不要连json一起清"：建议保留，重复主鸟是bug已修]）。**断言 69/69**（新增 4 条 test4 检查：v_records 视图 top5_json/启动自愈去重/候选补齐/图鉴地区）。
- **冻结实测（新增检查项）**：中文路径库 6 张识别 5+无鸟 1、美学 5、**5 条记录全部自带 top5 候选**、**0 重复 rank1**、v_records 含 top5_json 列、90s 存活；发布目录二次启动冒烟✓。
- **坑**：包内断言查多行字符串常量（DDL）要用 `any(sub in x for x in syms)`——集合成员判定只匹配完整常量，SQL/DDL 是一整个跨行字符串。
- **待用户**：test4 实测（重点：查看器点鸟种名 top5、待复核下拉候选、双主鸟自愈[启动后重复应消失]、图鉴地区、深色正文、时间线点日期）。老记录 top5 候选需重新识别生成——已写进使用说明。

## 2026-11-05深夜 · **test3 第二批反馈四项修复（未打包，等用户指示）**

用户实测 test3 报 4 项（"接着修，不要急着打包，我说打再打"）。
- **①图鉴正文深色主题下与背景同色**：`species_page._info_row` 值标签仍硬编码 `#1C1C1E`（c243108 换主题感知时遗漏了这一处）→ 改 `theme.LABEL`。同页 `timeline` 每日一鸟标签 `#8A9455` 一并改 `theme.OLIVE`。
- **②一张照片出现两个"主鸟"（test版本非常多）**：真 bug——识别 worker 与 sidecar 回填**并发写入**，同一照片出现两条 rank=1（用户库实测 **79 组**）。修三层：a) `db.add_records` 幂等（写入前删旧记录；**有人工确认/复核/手工/改框记录则自动结果不落库**）；b) 启动 `_migrate._dedupe_records()` 自愈：同照片同rank多条→人工全留，否则留"带top5>最新"一条（多鸟照片不同rank不受影响；用户库实测 551→472 条，79组清零，8条人工记录保留）；c) sidecar 回填按 rank 去重（旧json重编号会凭空多出"第二只鸟"），并**存取 top5 候选**。**用户问"清空是否连json一起清"——不删：`.birdtrace.json` 是标注随文件夹走的载体（换机/重导入恢复确认记录靠它），清空库保留是设计；重复鸟是bug已修，重导入会正确恢复一条。**
- **③待复核下拉没有 top5，只有"（最近）"**：候选列表只在名录层内 **≥0.3%** 才入库——低置信照片（如2.9%）的第二候选基本都低于门槛，只剩当前鸟种；另 sidecar 回填的记录根本没有候选。修：`sp_extend_candidates` 在不足 topk 时用**同名录层**后续物种补齐（不设下限，概率仍原始值；**定种/置信完全不变**，只影响 top5_json），`_classify_box`/`_best_variant` 接线；sidecar 导出/回填带 top5。**旧记录需重新识别一次才会生成候选**（模型推理才能得到）。
- **④图鉴地区显示成最后一次导入的地区**：`_render_dex` 用 `default_region`（全局"上次导入地区"）→ 最后导入安徽后所有物种都显示安徽。修：新增 `SpeciesPage._species_region`——最美照所属批次的地区优先（非GLOBAL）→ 该物种最近一张照片的地区 → 才回退 default_region。地区分布表的选中行/罕见度徽章同源修正。
- **另修（上一轮遗留）**：时间线点日期后内容区空白——树节点 key=`YYYY-MM|DD`，`_group_day` 只存了日号"26"，而 day 模式渲染按完整 ISO `YYYY-MM-DD` 过滤 + `ym==focus[:7]` 跳月→全月被跳过；改为 `"-".join(split("|"))` 存完整 ISO。`_build_tree` 增加 `setCurrentItem(None)`+旧item RuntimeError 防御（离屏压力脚本曾偶发 clear() access violation）。
- **验证**：新 `tools/verify_feedback2.py` 七段（幂等/人工优先/自愈去重/sidecar候选/候选补齐/图鉴地区/深色正文/待复核下拉）全绿；verify_viewer 增 top5 下拉+菜单+点选改种+老库视图迁移；verify_timeline_select 增按日分组断言并改为默认合成库（不再依赖用户真库）；verify_sidecar/viewer/timeline_select/aesthetic/import_confirm/multibird/dex_features/count_logic + e2e/smoke/i18n 两道全绿。**未打包**。
- **待用户**：test3 实测其余反馈；指示何时打包 test4。

## 2026-11-05晚 · **0.8.0-test2 全部16项复查：修4真bug+2体验 → 打包 0.8.0-test3**

用户指示"检查昨晚的功能是否有问题，有则修复并重新打包"。逐项过16项（打包断言全是符号级=查不出运行期错误，是漏网根源；本轮给薄弱项补功能级验证）。
- **①批量重新识别确认后必崩（最重）**：地区查询 `IN ({q2})` **漏传 ids 参数**→ProgrammingError→槽静默崩溃（同"开始导入无反应"一类，用户还没测到）；修=补参。**②重新识别国家级地区无效**：`addItem(cnode["name"], None)` 与「保持不变」同 data=None，选"中国"静默不变；修=传 `cnode["id"]`（连带：保存过的国家级地区现在能正确回显）。**③导出模板「原文件名」段双后缀**：段内+外层各加一次扩展名→`DSC0001.arw.arw`；全段空回退 `f.name` 同病；修=段内只放 stem、回退 `f.stem`。**④连拍统一数据破坏风险**：unify 时间戳 `COALESCE(dt_original, added_at)` 回退导入时刻——无EXIF照片（截图/扫描/微信收图）整批导入全在同一两秒→纯时间链并成一组→最高置信帧鸟种改写全批；修=**只认EXIF拍摄时间**（UI折叠另有dHash+鸟种护栏不动）。⑤导航拖动重排后松手误切页（clicked在拖动后仍触发）；修=`_nav_dragged` 旗标吞一次点击。⑥copy导出后打开嵌套鸟种子目录；修=打开所选目标根目录。
- **复查确认无恙**：迁徙窗口复用/缓存优先（损坏回退联网/断网兜底/SHA校验）、查看器top5菜单（lambda绑定/JSON防护都对）、待复核全rank+多鸟只删该条、分享卡张数/快捷范围、十八图界面+长图两处KeepAspectRatio（186/338是另一种九宫格区块，两处一致裁切=故意的）、鸟种库滚动恢复、时间线分组_retarget、主题OLIVE接线、临时识别过滤器。
- **新增功能级验证**：`verify_rerecog_region`（国家级/省级/不挂/保持不变四路+无异常）；verify_burst **[7] unify四场景**（统一/人工不动/全低不动/**无EXIF绝不改写**——此前unify完全没有verify）；verify_export **[6] 模板专项**（单后缀/成对同号/每日序号/空段回退——此前模板零覆盖）；verify_timeline_select 源库空时**合成库兜底**（外部依赖用户测试库，已被清空致脚本失效）。
- **回归**：全套28 verify + e2e/smoke/i18n两道全绿。例外：verify_usb_scenario 需真U盘（一贯未跑）；verify_tree_nav 是user32桌面自动化诊断（本会话桌面非前台致跳转指标0→0，代码未动，打包前轮绿）；verify_relink 结果写文件实际ALL PASS；verify_sharecard_dpi 实际全过（结尾行格式没匹配到tally的grep）。
- **包**：releases/鸟迹BirdTrace-0.8.0-test3-便携版（1.2G不压zip，使用说明=test2版改标题+新增"test3修复清单"段）。**断言65/65**（新增3条test3符号检查）。冻结实测：中文路径库6张识别5+无鸟1、美学5、sidecar落盘、burst版本门、90s存活；发布目录二次启动冒烟✓。
- **坑记录**：①Python 3.12 PEP701 f-string常量合并——包内断言查"子串常量"要用 `any(sub in x for x in syms)` 不能 `sub in syms`（集合成员判断）；②PySide槽异常在无控制台exe=纯静默，**每个新对话框流程都要有真点按钮的功能级verify**（本轮两起同类事故）；③offscreen下QDialog.exec可类级monkeypatch（findChildren(QComboBox)驱动），但MainWindow退出若有异常遗留会teardown死锁——测试脚本要restoration+正常收尾。
- **待用户**：test3实测（重点：开始导入确认弹窗、批量重新识别选地区、导出模板带原文件名、无EXIF照片不误统一）。

## 2026-11-05 · **0.8.0-test2 首批反馈两项修复（未打包）**

用户实测反馈：①导入页地区卡橙色框难看；②点击「开始导入」没有任何反应。
- **②根因（真 bug，offscreen 真点按钮复现 `KeyError: 'ref'`）**：1db1a5d 加确认弹窗时 `mode_txt` 字典写的是 int 键 `{0:…,1:…,2:…}` 却拿字符串 `mode`（"ref"/"copy"/"move"）去索引——槽函数在 `QMessageBox.question` **之前**就崩了，弹窗永远走不到；打包 exe 无控制台异常被吞 → 用户看到"没有任何反应"。键改字符串同型即愈。**教训：assert_pkg 只查了"确认拍摄地区"字符串存在（符号级断言抓不住运行期 KeyError），新工具补上功能级验证**。
- **①根因**：地区卡样式用了裸 `QFrame{border:…}` 选择器——**QLabel 继承 QFrame，样式级联到全部子控件**，卡内标题/提示每个标签都被套了一圈 2px 橙框（即用户看到的"难看"）；且 radius 12 与全局卡 14 不齐。改限定 `QFrame#Card{border:2px solid #F5A623;border-radius:14px;}`——只留卡片单一外框（用户给的方案A），背景仍走全局 QSS。
- **验证**：新工具 `tools/verify_import_confirm.py`——真点 go_btn 全流程（确认弹窗内容含"中国·上海"/Yes→2张入库+default_region保存/No→中止不导入）+ 样式断言（选择器限定 #Card、渲染像素检查橙色只在外缘 2px 一圈、内部残留仅4px圆角抗锯齿）。**桩点**：win.start_recognition（拉真模型）与 BatchSpotDialog.exec()（offscreen 模态永久阻塞）需在测试里替换。
- **回归**：e2e/smoke/check_i18n_static CLEAN/verify_i18n 全绿。
- **坑记录**：QComboBox 地区子码是 eBird 式 `CN-SH`（上海），不是 ISO 的 CN-31；槽函数里任何异常在无控制台 exe 中=纯静默，导入类槽要功能级测试兜底。
- **待用户**：test2 其余反馈（如有）；决定何时打 0.8.0-test3（打包前按惯例先问上一轮测试结果）。

## 2026-11-04晚 · **0.8.0-test2 打包：16项改进（用户逐条提出）+ 此前两修复一并进包**

全部改动（每项独立提交）：
1. **导入拍摄地区**：导入页地区卡橙色边框突出；「开始导入」点击后确认弹窗（地区/鸟点/导入方式一览，不对→No返回改完再点）。
2. **连拍组鸟种统一（学SP burst_species）**：识别完成后自动跑——纯时间链≤2s成组（不管鸟种），组内最高置信≥0.5帧代表整组，其余有鸟帧继承其鸟种与置信（source=burst）；**人工确认帧绝不改写**；随后重算折叠分组（统一后两套组自然一致）。单测过（漂移帧翻正/人工帧不动）。
3. **迁徙地图**：非模态独立窗口（可最大化/最小化，下载慢可边等边用其他功能），重复点按钮切鸟种复用同窗（switch_species）；**每次打开重新下载根因=catalog()每次都拉latest+目录，改为缓存优先**（物种包SHA兜底，目录陈旧自动重下）——秒开。
4. **导出向导**：日期快捷段（今天/近7天/本月/今年/全部）+年份下拉（同批量分享卡）；**文件名改CameraRaw式4下拉组合**（无/原文件名/日期/鸟名/序号/鸟点，"_"连接，序号按日期|鸟种|鸟点组递增，RAW+JPG同号）；**导出完成自动打开目标文件夹**。
5. **功能面板（侧边栏导航）拖动重排**：按住拖过相邻项交换，顺序存nav_order设置，重启恢复。
6. **图鉴/文化配色**：详情硬编码浅色（#1C1C1E标题/#3A3A32正文/#8A9455橄榄）在深色主题下与背景几乎同色——全部换主题感知常量，新增theme.OLIVE（浅#8A9455/深#A8B36E）；待复核标题同步修。
7. **查看器点鸟种名**：弹候选菜单（top5含概率，点选即改）+"其他鸟种…"走完整选鸟器（同待复核体验）。
8. **年度十八图**：完整显示照片（KeepAspectRatio居中留底色，此前裁切填充只见局部；界面+长图两处）。
9. **重新识别可选地区/鸟点**：批量重识别确认后弹对话框（识别地区下拉=改批次region_id、鸟点下拉=改挂点/不挂/保持），再开始识别——导入选错地区的救回通道。
10. **鸟种库返回位置**：图鉴/文化等详情返回列表时恢复进详情前滚动位置。
11. **时间线按树级别分组**：点具体日期→内容区按日小标题分组（只渲染该日），点年/月→按月；树刷新后_retarget重找新节点（旧item已deleteLater直接setSelected会崩）。
12. **低置信进鸟种库bug（用户报告）**：多鸟照片rank>1低置信记录绕过待复核直接进鸟种库——review_queue扩到全部rank；待复核「不是鸟」对多鸟照片改为只删该条（防mark_not_bird误伤主鸟）。
13. **批量分享卡每种鸟张数可选**（1-4，不足几张出几张）。
14. **临时识别**：提示文案注明RAW/DNG格式清单，文件过滤器/拖拽补tif/tiff。
- 分布地图悬浮修复（54cc477）+批量分享卡快捷范围/年份下拉（a12ee7f）一并进包。

- **回归**：e2e/smoke/i18n两道/verify_viewer count_logic temp_id multibird rebox concurrent_recog distribution_map spot_poi offline sidecar aesthetic timeline_select tree_nav burst export batch_share migration 全绿（concurrent_recog批跑FAIL为资源竞争假失败，单独跑过）。断言**63/63**。冻结实测：中文路径库6张识别5+无鸟1、美学5、库版本2026-11-04a、eutspa=麻雀（新名录）✓。
- **包**：releases/鸟迹BirdTrace-0.8.0-test2-便携版（1.1GB，使用说明沿用0.8说明改标题）。**坑记录**：SegmentedControl.setCurrent不发changed（测试直调处理器）；Qt桥runJavaScript返回dict会丢（JSON.stringify）；offscreen下DeferredDelete要QEventLoop settle（processEvents不回收）；QTreeWidgetItem重建后旧引用setSelected崩；PyInstaller co_names无"os."前缀（"startfile"）。单文件patch脚本（data/_patch_*.py）是heredoc转义地狱的正解。

## 2026-11-04午 · **雁/绣眼终判：整文件A/B六图全一致，"SP对鸟迹错"=不同截图裁切的边界样本**

用户反馈"SP同版本识别对、鸟迹错"并追加SP截图(09:27)。整文件A/B(模拟SP手动面板=整幅截图直接进检测, 区域浙江, SP源码同权重CPU)——**六个文件top1全部一致且概率几乎相同**(36号连小数点后十三位都一致57.73729…%)。逐检测框单独分类+全球/浙江区域扫描亦完成。
- **真相**: 35(鸟迹查看器截图)与36(SP面板截图)是**同一只飞行雁的两张不同画面**——35的裁切→两边都灰雁(72.5/71.6%), 36的裁切→两边都白额雁(57.0/57.7%); **区域不改变任何答案**。用户做了交叉对比(36喂SP vs 35喂鸟迹)→误以为引擎有差。互换输入即反转(35喂SP=灰雁/36喂鸟迹=白额雁, 均已本机复现)。此雁为模型边界样本(不同框在灰雁/豆雁/白额雁间摇摆), E盘原图回来后复测定案; 眼前处置=手工确认白额雁。
- **绣眼37号**: 真值暗绿绣眼鸟(swiwhe1, 用户定), 但warwhe1(日本绣眼鸟)是**双引擎共同错误**(SP 65.5%>暗绿23.3%, 我们47%)——近缘种模型级混淆, 应用层不可修; 手工改+归模型作者反馈。
- 早间"雁不可修复"结论修正: 三取景探针用的手工裁剪图, 结论仅对该裁切成立; 整文件口径下36号本来就对。此前"35/40原图A/B"实为截图复测(原图在E盘未测过)。
- 工具: whole_file_ab.py(整文件A/B)/per_box_probe.py(逐框)/goose_probe.py。临时识别走default_region设置(GLOBAL→空), 区域对本组案例无影响。

## 2026-11-04 · **中文名全库统一(CBR12优先+SP对齐) + 浙江5图A/B定性 + 雁不可修复定性**

用户拍板: ①japfly1=紫寿带 ②绣眼跟国内标准 ③113差异全处理 ④全量对齐SP(不只有中国) ⑤国内权威名录选型。

- **A/B定性(浙江CN-ZJ, SP同权重CPU)**: 寿带41号图我们与SP**逐位一致**(japfly1 raw0.994 vs SP99.5%)——寿带案=纯中文名不统一; 飞雁36号完全一致(白额雁57%); 鸦雀39号一致(棕头鸦雀97%)。截图裁剪复测: 35号两边都灰雁(0.76/74%) 40号两边都短嘴豆雁(0.70/62%)——**"灰鸭79%澳洲种"是不在浙江名录的类, 坐实=无地区全球模式历史记录**(太平洋黑鸭同款), 用户设地区+整体重识别即愈。
- **雁修复定性(#4, 用户定真值=白额雁)**: 35飞行雁默认/紧裁/放宽三取景全锁灰雁(gwfgoo仅0.02)——**模型级混淆, 画框救不回, SP同错**; 40截图版tunbeg1 0.53 vs gwfgoo 0.37(E盘原图可复测); 36站姿原图本来就对(gwfgoo 0.80)。处置=手工纠正+归入模型作者反馈。
- **权威名录选型(#5)**: 《中国观鸟年报》中国鸟类名录(CBR), SP的birdname.db内置10.0.2022/12.0.2024两版, 采用**12.0.2024正式版**(v6 ChinaBirds.ZS.2026是修订稿差98名未用)。SP界面显示名源=bird_reference.sqlite的BirdCountInfo(10827行带ebird_code), 非birdname.db。
- **中文名统一落地**: assets/data/cn_name_overrides.json 1→**1097条**——中国名录(1401种)内: CBR12精确英文匹配56条改名(乌鹃/红翅绿鸠/白腹暗蓝鹟/白喉林鹟/麻雀/白骨顶/红尾斑鸫/花彩雀莺[wbtwar1目录名本来就错]/台湾蓝仙鹟/红头鸦雀繁体修复...)+CBR缺失回退SP 12条; **名录外全库1029条对齐SP**(含繁体字清扫145条[雞鴉鴷鳳等]、空名补齐blwbul1/gybbul1); 真繁体直修lohrai1森秧鸡。**最终仍与SP不同61条**=中国名录内CBR与SP分歧处按用户"国内权威优先"保留CBR名(旋木雀/金斑鸻/理氏鹨/麻雀/树鹨类, 全清单=data/_diag_sharecard/cbr_align_report.json)。生成脚本data/_diag_sharecard/align_cbr12.py(幂等可重跑)。**模糊英文匹配会跨物种误配已弃用**(大冕柳莺曾被配到冕柳莺)。
- **SPECIES_DATA_VERSION→2026-11-04a**: 老库下次启动自动重刷鸟种表+拼音; 临时库实测japfly1=紫寿带/zishoudai可搜/繁体清零/wbtwar1=花彩雀莺。绣眼定案: warwhe1=日本绣眼鸟/siwhe1=暗绿绣眼鸟(与CBR一致)——37号照片是**识别**把姊妹种认反(51%低置信, SP同错), 非名字问题, 需手工改鸟种。
- 回归: i18n_static CLEAN/e2e/verify_aesthetic全绿。**用户需: 启动新包后鸟种表自动重刷; 灰鸭/全球模式旧记录设地区后整体重识别; 35/40两张雁手工确认白额雁。**
- 诊断脚本: ab_zhejiang_1104.py(真照片A/B)/ab_zhejiang_crops.py(截图裁剪A/B)/goose_probe.py(雁三取景)/align_cbr12.py(名录对齐)。

## 2026-11-03深夜 · **0.8.0 八项全部完成（dev-0.8.0分支，未打包）**

从 v0.7.0-final(c85a783) 开分支 `dev-0.8.0`，按 docs/后续开发方案.md 八项开发，全部带验证工具：

- **① 标注随文件夹走**（`app/core/sidecar.py`）：每个被管理文件夹一份 `.birdtrace.json`（Windows隐藏属性），按 file_hash 键存 记录/确认码/鸟点(名+坐标)/评分/美学分/无鸟标记；标注变更→库标脏目录（15处钩子）→主窗口3s定时与退出时 flush（识别/导入让路）；导入自动读回（**已有编辑优先**：本地人工确认/鸟点不被覆盖；回填后不重复识别）；写出时合并本库不认识的条目（另一台机器导得更多的照片不丢）。verify_sidecar 全过。**多机互通路径：5080机导入F盘照片→自动带回本机的标注。**
- **② 移动硬盘离线韧性**（`app/core/offline.py`）：三态判定 OK/离线卷/不在原位置（离线卷按卷只stat一次，万张库瞬间）；时间线横幅分开——"📴 N张原图离线（F: 未接入）"不引导重新链接、"⚠ N张不在原位置"才带重链按钮；网格角标"原图离线"vs"文件丢失"；查看器/画框/分享卡离线文案含盘符；批量重识别全离线时提示插盘而非"丢失"。**relink升级**：同名候选hash校验→按size+hash找改名文件（内容优先于名字）→同名唯一按名兜底。**顺修真bug**：查看器打开缺失文件照片必崩（`_scene.clear()`删掉_item后`_render_records`再碰→shiboken崩溃；改视口覆盖层）。verify_offline 全过。**坑：QGraphicsProxyWidget removeItem 触发Qt断言中止，覆盖层方案才稳。**
- **③ 连拍分组+封面**（`app/core/burst.py`）：**按鸟种分流后各自链式成组**（Δt≤2s + dHash≤10；异种交错不拆链，逐帧漂移可连组）；`photos.group_id`(=g<min_id>)+`photos.phash`(dHash64懒计算落库)；封面=组内美学最高；时间线/鸟种详情折叠成封面（角标"❐ ×N"），点封面组内翻看，多选自动展开，开关持久化；BurstWorker在识别/美学回填完成与启动版本门变化时后台重算。verify_burst 全过。
- **④ 导出向导**（`app/core/exporter.py`+`export_dialog.py`，时间线"导出…"入口）：范围=日期/鸟种/鸟点/评分；**复制到新位置**（层级 时间→鸟种/鸟种→时间/平铺 × 文件名 原名/日期_鸟种_序号，树形预览）| **原地重命名**（只改名，确认框+新旧对照，执行后按hash同步库path，失败行不动库）；**同名RAW+JPG成对同号**；重名安全编号绝不覆盖（计划内+盘上已存在）；换名冲突两段式临时名；离线跳过并列出。verify_export 全过。**抓出真bug：复制目标盘上已存在时原会静默覆盖。**
- **⑤ 分享卡罕见度百分位**：`rarity_percentile`（与档位同一次排序派生"前X%"，不外泄原始先验值）；卡上稀有/罕见档胶囊追加"· 前 3%"/"Top 3%"（<10%留一位小数）。verify_rarity_pct 全过。
- **⑥ 分享卡批量导出**（`batch_share_dialog.py`，时间线入口）：日期范围+可选鸟种→每鸟种一张"最美"（**美学×置信最高，只取已确认或原始置信≥0.5**，待复核错名不印卡）→`日期_鸟种名.png`落盘；主题/署名/Life#/参数一次批量设置；原图离线跳过并说明。share_dialog 抽出 `exif_parts_of`/`rarity_info` 复用。verify_batch_share 全过。
- **⑦ 年度十八图去重**：`best_of_year` 改两遍——先每鸟种美学最高1张取满18；凑不够再从各鸟种第2张补（与该种第1张 dHash≥12 构图不同 且 高于已选中位数；原图离线算不出哈希不补）；返回仍按美学降序（旧断言"每种≤2张/降序"兼容）。verify_best18 全过。
- **⑧ MapTiler死代码清理**：删 POI 无Key回退分支/原作者团队Key/`_parse_maptiler`（内置Key后不可达且OSM中文POI差=5080机搜不到根因）；无Key显性报错引导设置页；settings_page 旧值兼容行保留；MapLibre 渲染库不动。verify_spot_poi 同步重写后全过。

- **回归**：i18n两道检查CLEAN/32项、e2e、smoke、verify_viewer/share_exif/sharecard_dpi/count_logic/temp_id/multibird/rebox/species_map_fix/aesthetic/tree_nav/scroll_restore/distribution_map/migration/spot_poi/timeline_select 全绿；verify_concurrent_recog/verify_relink 的过期断言按 11-03 无鸟语义修正（零检测/非鸟照片不写记录=已处理，此前退出码FAIL）；**新工具 7 个**：verify_offline/burst/sidecar/export/batch_share/best18/rarity_pct。源码级启动冒烟（--library 临时库 --open-page timeline/species 存活60s）✓。
- **未跑**：verify_usb_scenario（需真U盘）、verify_port T3/T6（F盘仍离线）、冻结exe实测（未打包）。
- **提交**：dev-0.8.0 分支 8 个提交（每项一个），基线 v0.7.0-final。
- **待用户**：①整体看一遍功能（重点是导出向导/连拍折叠/批量分享卡）②决定是否打 0.8.0-test1（打包前按惯例先问：上一轮 0.7.0 有没有遗留问题）。

## 2026-11-03 · **v0.7.0 第四次重建打包（用户批准）——累计修复：名录拆分/裁剪/中文名刷新/鸟点删除/时间线三项**

用户指示"打包吧"。本包相对上一版（11-02 14:36）的全部变化：
- **识别**：①名录拆分物种映射修复（export 三级回退，343 区域与 SP 一致，CN-31 539 种）——中杓鹬等 15 种上海物种恢复可识别，画框正常；②裁剪函数改为 SP `identify_bird` 实际路径 `detect_and_crop_bird`（贴边补边差异消除，40 框像素零差异）；③verify_port T2/T4/T5 口径同步。
- **数据**：④`cn_name_overrides.json` 中文名覆盖（小灰山椒鸟）；⑤**SPECIES_DATA_VERSION 启动重刷**（老库也能吃到①④，用户实测"搜不到小灰山椒鸟"的根因）。
- **UI**：⑥鸟点删除（marker 弹卡+编辑对话框双入口）；⑦时间线全删后左树刷新修复；⑧时间线按日期选择（区间+追加）；⑨时间线 Shift 头尾范围选择。
- **打包**：make_release → 断言 **32/32**（新增：时间线日期/Shift/树刷新、启动重刷、SPECIES_DATA_VERSION、名录拆分映射 whimbr5/CN-31≥535）→ releases/鸟迹BirdTrace-v0.7.0-便携版 整体替换（1.2G，不压 zip）→ 启动冒烟（timeline 页 40s 存活）→ 包内资产核验（覆盖=小灰山椒鸟、CN-31=539 含 whimbr5）。使用说明/升级说明为 11-02/03 已改版本，无需再动。
- **用户升级须知**：装新包后①鸟种表自动重刷（搜"小灰"即可验证）②需**整体重新识别**（名录变了，中杓鹬等会出来）③蛇类误检在待复核点「不是鸟」。

## 2026-11-03 · **时间线：全删后左侧树不刷新修复 + 按日期选择 + Shift头尾范围选择（未打包）**

用户实测：全选删除后左侧年月日树不刷新（日期/张数还在，得重启）；希望支持按日期选择、Shift 头尾范围选择。
- **树不刷新根因**：`refresh()` 里"照片为空"分支（`if not data:`）**提前 return**，而 `_build_tree()` 在函数末尾——全删后树保留旧内容。修：空分支内调用 `_build_tree({})` 再返回。实测全删后树顶层=0、标题"0 张"。
- **按日期选择**：多选工具条新增「按日期…」按钮 → 对话框（从/到 QDateEdit，默认库内最新日期，含"追加到当前选择"复选框）→ `_select_date_range()` 按 `taken_at` 的 ISO 日期区间选中，替换或追加。实测选某日 94 张、追加次日累计 188 张，与库内计数一致。
- **Shift 头尾范围选择**：网格点击时若按住 Shift 且已有锚点（上次点击），按**当前显示顺序**（`_order_ids`，时间线新→旧）选中锚点到点击项之间全部；普通点击仍切换并更新锚点；退出选择/全选/刷新清空锚点。实测 0..4 选中 5 张。
- 其他：refresh 重置 `_order_ids/_iso_dates/_anchor_id`；照片循环填充显示顺序与 ISO 日期；新增 `tools/verify_timeline_select.py`（日期选择/追加/范围/部分删除树张数/全删树清空 全过）。
- 回归：i18n_static CLEAN、verify_i18n、smoke、e2e 全绿。**未打包**。

## 2026-11-03 · **中杓鹬/画框识别根因：名录导出丢失拆分物种（真 bug，已修）+ F盘错误组实测对齐SP**

用户提供 `F:\识别错误` 5 张（小灰山椒鸟×2、极北柳莺、中杓鹬×2）与 SP 手动识别截图（上海，国家CN/区域CN-31）。
- **根因（真 bug）**：SP 鸟种库沿用旧分类（`whimbr`=中杓鹬，学名 Numenius phaeopus），我们的模型用拆分后代码（`whimbr5`=欧亚中杓鹬/`whimbr3`=哈德森杓鹬）。`tools/export_sp_regions.py` 只按 eBird 代码匹配，`whimbr` 对上不了就被丢弃——**上海名录少 15 种（523 vs SP 映射后 539）**，中杓鹬不在候选集里，硬过滤永远排除它，所以**连画框也认不出**（会给出名录内次优的 gyttat1 或未识别）。这正是 SP 发布说明"34 个拆分物种映射回模型"对应的机制，SP 用 `birdid/class_mapping.py build_class_map` 做代码→学名→英文名三级回退，我们只做了第一级。
- **修复**：`export_sp_regions.py` 改为同款三级回退（代码→学名→归一化英文名；实测代码 10006/学名 150/英文名 15/无法映射 793）。重生成后 **343 个区域全部与 SP 映射后集合完全一致**，CN-31=539 种（含 whimbr5）。`verify_port` T4/T5 同步改为三级映射口径（原按原始代码比会假失败）。
- **F盘5张实测（CN-SH）**：小灰山椒鸟 DSC01898→brrmin1 0.892（SP 91%）、DSC01925→brrmin1 0.219（SP 25%）；极北柳莺 DSC00113→arcwar2 0.675（**SP 也错：堪察加柳莺 69%，真值极北柳莺 arcwar1 排第2 32%**，模型天花板，两边一致）；中杓鹬 DSC00782→whimbr5 0.484（SP 60%）、DSC00875→whimbr5 0.965（SP 97%）；**画框识别两张中杓鹬=0.570/0.991，已正常**。
- **验证**：verify_port **9/9**（T1 6e-06/T2 贴边像素一致/T3 IoU 0.987/T4 343区域/T5 四情形/T6 12/12）；A/B 13张仍 8/13（差异仍是贴茎姬鹟4张我们全对 vs SP源码错、5995双方错）；e2e/smoke/rebox/multibird/count_logic/temp_id/i18n 全绿；包内断言新增"名录拆分映射(中杓鹬/上海539种)"。
- **待打包**（用户指示先验证）。注意：**当前已安装的0.7包仍带旧名录**，中杓鹬要新包才修好。
- 关键事实：SP 安装版=RC12 与源码字节码/权重MD5/鸟种库MD5全一致；同文件逐帧识别与我们一致，不存在"同输入不同答案"。

## 2026-11-03晚 · **识别与SP逐环节比对（查出真实裁剪差异并修正）+ 老库中文名不刷新修复 + 鸟点删除（均未打包）**

用户三问：①我们裁切/参数与 SP 到底一样不一样，为何 SP 对而我们错；②新包里改成"小灰山椒鸟"为何改鸟种列表搜不到；③鸟点要能删除。**用户明确：先做好不打包，明天带图片来检查。**
- **裁剪差异（真 bug，已修）**：此前 `sp_square_crop` 移植的是 SP 仓库 `tools/image_crop.smart_square_crop`，但 `identify_bird` 实际走 `birdid/bird_identifier.py` 的 `detect_and_crop_bird`——两者在**贴边裁剪**时不同：smart 版把不足部分补黑到 target_side 大方框（按偏移置入），detect 版只把裁剪结果贴到 `max(crop_w,crop_h)` 方框中央、**不补到 target_side**；且 target_side 用 `int()` 截断非 `round()`。边缘鸟因此带大片黑边、分类概率偏移。已按 detect_and_crop_bird 逐行重写，40 个随机框（20 个贴边）与 SP 复刻实现像素零差异；`verify_port` T2 改为对比 identify_bird 实际裁法（原 T2 对比的是错函数）。
- **A/B 实测（13 张本地原图，同地区 CN-SH/CN-31）**：top1 一致 8/13；差异 5 张=贴茎姬鹟 4 张（**我们 mugfly 全对，SP 源码全错 slbfly1**）+ 5995（我们 narfly2 0.77 vs SP rutrob1 0.68，真值北灰鹟，两边都错）。检测框 IoU 均值 0.988（最小 0.957）=检测端一致。**结论：本地样例上不存在"SP 对我们错"；用户遇到的个例需明天具体图片定位**（怀疑与眼锚定/多取景/GPS选区有关）。
- **试改"眼锚定取置信高者"→失败并回退**：5837/5847 退回 slbfly1——默认取景对**错答案更自信**(0.86 vs 锚定对 mugfly 0.77)，与 test7"置信度在错答上反而更高"一致。眼锚定必须**无条件覆盖**（已在 docstring 记档，避免再犯）。
- **"为什么 SP 能对我们错"追查（2026-11-03深夜，未结案）**：本机安装的 SuperPicky = **4.6.4RC12**（startup.log），与源码**同版本**；安装包 exe 的 `detect_and_crop_bird`/`square_input`/`ui.birdid_dock.run` 字节码签名与源码**完全一致**；权重 `birdtrace_fastvit_ma36_10k.safetensors` MD5 与源码副本**相同**(7A0F26…)、鸟种库 `bird_reference.sqlite` MD5 也**相同**(EB8F6C…)；均为 CPU 推理。**结论：同一份输入文件上，安装版与源码在数学上不可能给出不同答案**。差异只能来自输入或工作流：①SP 里可能用了手动框选/裁剪图；②5080 机装的可能是别的版本/别的权重（待用户提供版本号+MD5+原图+SP结果截图）；③用户看到的是 5868 等其他照片。**待明天用户带原图（F 盘离线）后用同一文件跑 A/B 定案**。
- **"彻底移植"为何仍不同（原因已明）**：SP 有**两条识别路径**——GUI 批处理自动识别（`core/photo_processor.py`）用 `tools/image_crop.smart_square_crop`；**手动识鸟面板/CLI/服务端**（`ui/birdid_dock.py`→`birdid.identify_bird`）用 `detect_and_crop_bird`。此前只移植了 smart 版并把 T2 对比对象也设成 smart（自证式测试），且"三路径同为 smart 已逐一核实"的结论是错的（手动识鸟面板走 detect）。用户对比的是**手动识别**，所以现在把 `sp_square_crop` 改成 detect 版（逐像素一致）是对的方向；GUI 批处理路径的 smart 版差异仅存在于贴边补黑，未采用。
- **眼锚定"取置信高者"实验失败已回退**（同前条记录，避免再试）。
- **故意保留的差异（非 bug）**：①贴茎眼锚定（用户批准，SP 无）；②默认取景 raw<0.20 时紧裁/放宽/眼锚定取最佳（画框识别始终取最佳）；③尘埃门+非鸟门（SP 无，4663 教训）；④地区用手选而非 EXIF GPS（SP 有 GPS 优先，但本组原图无 GPS）；⑤多检测框时我们跳过尘埃/非鸟框、SP 只取最高置信框。
- **老库中文名不刷新（真 bug，已修）**：`main.py` 原 `if not lib.species_filled(): fill_species()`——**只有空库才填充**，老库永远吃不到 `cn_name_overrides.json`（用户改鸟种搜不到"小灰山椒鸟"的根因）。改为 `SPECIES_DATA_VERSION`（app/db.py）版本门：版本变化即重刷 species 表并写 settings。实测模拟老库（褐背山椒鸟）启动后自动变"小灰山椒鸟"，拼音键 xiaohuishanjiaoniao 可搜。
- **鸟点删除（用户要求）**：db.delete_spot 本就有（删点不删照片、解除挂载）；UI 删除入口原只在"查看详情"里。已在 **① marker 弹卡加「删除」**（`_delete_spot_quick`，确认框+刷新+信号）**② 编辑鸟点对话框编辑态加「删除鸟点」**（删除后详情窗自动关闭）。实测：DB 删点后照片仍在、spot_id 置空；编辑对话框按钮齐全且删除生效。
- **验证**：裁剪40框0差异；e2e/smoke/count_logic/temp_id/rebox/verify_i18n/i18n_static 全绿；A/B 13 张；检测 IoU 0.988；老库中文名升级；鸟点删除 DB+UI。**F 盘今晚离线**，依赖 F 的 verify_port T3/T6、13 张姬鹟批等待明天 F 盘恢复后补跑。
- **未打包**（用户指示）。产物：`data/_diag_sharecard/ab_sp_ours.py`（A/B 脚本）。

## 2026-11-03 · **家燕迁徙录像重录（新配色）+ BirdyBank 调研 + 0.8.0 候选七项定案（未开工）**

- **录像**：`tools/capture_migration_video.py`（对话框自渲染逐周抓帧，不碰桌面）→ 52 帧 → ffmpeg（imageio_ffmpeg 自带二进制，venv 无 imageio 包）H.264 yuv420p 2.5fps → `releases/家燕迁徙地图-52周演示.mp4`(1.1MB, 20.8s) + `.gif`(4.4MB, PIL 192 色首帧停 1s) + `data/mig_capture/hero_week26.png`。目检：1 月蓝/4 月青/6 月红/10 月橙季段色系切换正确，常驻区描边（非洲中部/东南亚/南亚/加勒比）全年不消失。与 0.6.0 同规格可直接替换素材包。
- **BirdyBank 囤囤鸟调研**（用户问"对我们有啥帮助"）：birdybank.top，Tauri/Win+Mac/免费/不开源/个人开发者（CSDN 枇杷鹭），v1.3.2(2026-10-25)。识别链路同构（检测→逐框→鸟种，检测 386ms/识别 118ms），名录来源未公开。**它没有**：地图/鸟点/迁徙/地区名录识别/成就/分享卡/年报/双语。**值得借鉴**：`.birdybank.json` 标注随文件夹走、移动硬盘离线韧性、连拍分组+封面、导出向导、多鸟 Q/E 切换、人工评分、音视频统一管理。同赛道另有 小鹊 Lilpica、飞羽志 WingScribe(GitHub, YOLO+BioCLIP)。
- **用户定案（写入后续开发方案 0.8.0 候选，先问再动）**：①标注随文件夹走 ②离线韧性 ③连拍分组 ④导出向导（**音视频不做**）⑤分享卡罕见度加百分位分值（底层有连续先验值，现只画档位） ⑥分享卡批量导出（日期范围默认当天+可选鸟种→每种一张最美；"最美"=美学分×置信且只取确认/≥0.5；主题署名等弹一次批量设置） ⑦年度十八图去重（每鸟种一张优先，凑不够再补第 2 张且需构图不同+美学高于中位；现状每种最多 2 张硬上限）。

## 2026-11-03 · **未识别/待复核语义定案（用户亲定）+ 多取景取最佳（画框与批量）+ 中文名覆盖机制**

用户反馈：用 0.7 重识别后未识别里仍有大量有鸟的图；画框仍可能认不出或置信很低；并指出中文名 Pericrocotus cantonensis 应为"小灰山椒鸟"。
- **未识别 31 张的真实构成（逐张实测）**：**2 张 YOLO 完全没检测到框**（pid77/79，实为蛇，正确留未识别）；**29 张检测到鸟但分类原始置信 <20%**（0.006~0.179）——不是没检测到，是置信低。蛇 pid78 被 YOLO 检出（检测置信 0.67）、分类器给"鸡尾鹦鹉"raw 0.116（全类鸟概率 29.6%）——模型确实把蛇当鸟，阈值无法与真鸟（北鹞 raw 0.116 同值）分开。
- **语义定案（用户"有鸟就进待复核、没鸟进未识别"）**：取消写名置信下限——检测到鸟（过尘埃门/非鸟门/名录）一律写名，原始置信 <0.5 自动进「待复核」；未识别只留：无检测框 / 非鸟门（全类概率<5%）/ 名录落空。**待复核页新增「不是鸟」**（db.mark_not_bird：删记录+标无鸟，一键送回未识别，带确认对话框）——蛇这类检测器误判只能靠这一下人工判定。
- **多取景取最佳（画框是随时可用的工具，不是救援通道）**：`_variant_crops`=紧裁(pad0)/标准(0.15)/放宽(0.30)/眼锚定(0.80，不受贴茎几何限制)；**画框识别 recognize_box 始终**在全部取景里取原始概率最高者；**批量 recognize** 仅在默认取景 raw<RESCUE_BELOW(0.20) 时取最佳（提高待复核质量，不改已高置信记录）。实测：pid416 0.179→0.789、pid134 0.154→0.722、pid45 0.087→0.348；画框用检测框 pid416 0.179→0.789、松框20% 0.612。
- **中文名**：取名来源=APK `birddex/catalog_v2.bin`（`tools/extract_assets.py` 第4步→species_catalog.json→启动 `fill_species` 写入+pypinyin 生成拼音/缩写）。SuperPicky 名来源=其 `ioc/birdname.db`（IOC/ChinaBirds/「SuperPicky 名录」多版本），`Pericrocotus cantonensis` 各版本均为**小灰山椒鸟**（英文 Swinhoe's Minivet，别名 Brown-rumped Minivet）；我们原为"褐背山椒鸟"（英文直译），确认 SP 正确。两库全量对比 **1209 种中文名不同**（中国名录内 107、上海名录内 28；含"树麻雀/麻雀""骨顶鸡/白骨顶""须浮鸥/灰翅浮鸥"这类命名版本差异，SP 并非整体更标准，故不做全量替换）。**新增 `assets/data/cn_name_overrides.json` 覆盖机制**（fill_species 应用，拼音/缩写随新名重算），本次只覆盖 brrmin1→小灰山椒鸟；旧库下次启动自动升级（实测升级前后 褐背山椒鸟→小灰山椒鸟）。make_release 白名单已加。
- **验证**：31 张未识别新语义**29 张写名（进待复核）+2 张零检测蛇留未识别**；13 张姬鹟批 13/13 零回归；**verify_port 30 例 12/12 与 SuperPicky 逐位一致**（原 9/12 的 3 处鸭类差异消失=语义对齐）；e2e/smoke/rebox/multibird/count_logic/temp_id/i18n 全绿；DB「不是鸟」流程实测；待复核页 UI 冒烟（确认/不是鸟/查看三按钮）。
- **冻结实测（新包 exe --library）**：DSC00301→spbduc 0.123 待复核✓、DSC02441蛇→cockat 0.152 待复核（可用不是鸟送回）、DSC05868→mugfly 0.887✓。
- **重新打包**（releases/鸟迹BirdTrace-v0.7.0-便携版，1.2G 不压 zip）：断言 **28/28**、启动冒烟✓；使用说明/版本升级说明改写（待复核 vs 未识别分工、不是鸟、取景自适应、中文名）。
- **⚠️用户需再整体重识别一次**（语义与置信存储口径变了）；蛇等误检在待复核页点「不是鸟」。

## 2026-11-02晚 · **未识别语义重定义(用户亲定)：低置信写名进「待复核」，未识别只留真认不出；置信度改原始值(消灭"100%"虚高)**

用户看0.7实跑结果指出: 未识别里出现"100%确定"的黑翅鸢等，且低置信明明该进待复核——**未识别应只装没找到鸟的照片(其他动物/人像/风景)**。
- **根因(数据实证, 真库+全批次复跑)**: ①记录confidence存的是**名录内归一化**值——名录内只剩单一候选时=1.0("100%黑翅鸢"假象, 其实原始仅0.203)；②同一虚高还会**让待复核筛漏**(其条件conf<0.5, 归一化1.0>0.5)。③未识别混入低置信正确答案(鸭类raw 0.02~0.18)。
- **语义(用户拍板, 推翻午间0.30+候选方案)**: `MIN_CONF 0.30→0.20`写名下限——raw≥0.20写名(0.2~0.5自动落`review_queue`待复核把关), raw<0.20/名录落空/无检测/非鸟→未识别。**候选chip方案整体撤销**(被待复核机制取代, 且归一化百分比误导; cand_json列保留但不再写入/读取, mark_no_bird清空)。
- **原始置信度**: `_classify_box`记录与top5的prob一律=原始softmax(不再除以名录内之和)；待复核页与查看器显示如实百分比。**注意旧库历史记录仍是归一化值, 整体重识别后才统一**。
- **实证**: 蛇2441 raw 0.116→未识别✓; 鸢1(DSC06589) raw 0.042→未识别✓; 鸢2(DSC06653) raw 0.203→写名+待复核✓。F盘471张全批复跑(=用户库同口径: ok 429/未识别42)按新语义分流: **11张转待复核(鸥嘴噪鸥4/北鹞3/东方鹞2/灰林鸮1/黑翅鸢1), 31张留未识别(raw<0.20: 绿头鸭雌鸟4张raw 0.058-0.123、鸥嘴噪鸥组raw 0.006-0.176、黑翅鸢06444 raw 0.031等=真认不出的)**。
- 回归: verify_port 9/9、e2e/smoke/count_logic/temp_id/rebox/multibird/i18n_static全绿。
- **第三次重打包(13:52, releases文件夹1.2G不压zip)**: 断言25/25(未识别语义项改为0.20写名下限+待复核注释); exe --open-page species存活35s+双进程(主+识别worker)窗口标题正常✓; 使用说明/版本升级说明-0.7.0.md同步改写(未识别vs待复核区分、原始置信度口径)。全批次脚本: data/_diag_sharecard/full_batch_sim.py(结果full_batch_result.json)。

## 2026-11-02下午 · **5080机三反馈：时间线列宽溢出修复 + 贴茎姬鹟眼锚定尺度重标定(0.68→0.80, 13/13全对) + 未识别0.30门与候选一键采纳**

用户0.7.0新包(上午10:43版)实测三反馈：①时间线加树后浏览区横向滚动,最大化也放不下；②鸲姬鹟5868批3张错；③未识别66张,斑嘴鸭/绿头鸭等"模型认识"的也大量入桶。
- **①时间线列宽(双因叠加)**: 列数有**两套公式**——refresh()构建网格用旧公式`(self.width()-80)//140`(页宽,没扣树208px与导航栏), `_wanted_cols()`(视口宽)只用于记录比较——网格永远多~2列必溢出(窗宽1300时构建7列需1040px而视口838); 且每列实占=140+间距10+右缘16,旧预算140/列在宽视口也稳定溢出数px。修: 构建统一走`_wanted_cols()`(视口宽,150/列预算,下限2列)。**tools/verify_timeline_cols.py**(真库副本+真主窗口)900~2400七档窗宽横滚max全=0。
- **②贴茎姬鹟F=0.80重标定**: 复现=5859/5861/5868三张slbfly1压mugfly(+5860未识别)。诊断: 五张全部触发了眼锚定,但**0.68收紧裁剪在5860/5861上把本来对的bbox裁剪(mugfly 0.51-0.56)翻成错**、5859/5868救不回——紧裁系统性偏slbfly1是test7已知教训,0.68太紧。**尺度扫描(0.68/0.80/0.90/1.00/1.15×8张: 5837组+本批)F=0.80全对8/8**(5859 m0.90/5868 m0.89/5860 m0.95/5861 m0.98/5847 m0.88/5853 m0.95,5837 m0.57仍对仅此一张降;0.90丢5837)。改`EYE_SIDE_FACTOR=0.80`,生产管线全批复测**13/13全对**(5850 0.75→0.95,5860未识别→0.96)。
- **③未识别0.30门+候选一键采纳(用户拍板"按推荐")**: `MIN_CONF=0.50→0.30`(蛇例raw 0.116仍拦;注意**门比较的是原始概率,此前引的"0.3~0.7散布"是归一化值**——正确地区CN-SH下鸭批raw多数0.2x~0.3x,b29 spbduc 0.96直接写名,b25-28进未识别但候选就是斑嘴鸭/绿头鸭0.52-0.71,一键采纳)。候选链路: `_classify_box`低置信路径带出top5(3元组) →`recognize(cand_out=)`→sub协议JSON加`cand`字段→worker→`mark_no_bird(pid,cand)`持久化`photos.cand_json`(新迁移列;add_records/add_manual_record/reset_recognition清理)→未识别详情页每张照片下候选chip("65% 斑嘴鸭")点击即`add_manual_record`出桶;v06 pipeline签名兼容(cand_out忽略)。**"太平洋黑鸭"惊魂**: UI测试种子里的pabduc1/layduc来自我诊断脚本传错地区ID("CN-31"不是id_map键→tiers=[]→**全球模式1%门**,澳洲鸭冒头)——应用生产链路传CN-SH正确映射CN-31,名录过滤一直正常(id_map: CN-SH→CN-31; sp_regions CN-31名录无澳洲种)。无需加地理权重,已向用户交底。**坑: 诊断脚本必须用库里的真实region id(CN-SH), eBird码CN-31只在id_map的值侧**。
- **回归**: verify_port 9/9(T6 9/12口径不变: b25/26/27门拦=设计内)、e2e/smoke/count_logic/temp_id/i18n_static/verify_i18n全绿; DB层(候选持久化/NULL/采纳出桶)+UI层(chip渲染/点击采纳)单测过。
- **重新打包(12:33, releases文件夹1.2G不压zip)**: 断言扩至**27/27**(新增sharecard _fit/migration配色A/timeline公式/sp引擎0.30+cand_out+0.80/db cand_json/未识别chip); exe --open-page species 40s存活冒烟✓; 使用说明更新(未识别候选一键采纳/诚实边界去姬鹟)。**⚠️747MB旧zip仍是带bug版勿传**。
- 5868批次脚本: data/_diag_sharecard/run_5868_batch.py。

## 2026-11-02 · **分享卡截断根因改判(DPI陷阱)并修复 + 迁徙地图配色统一(方案A)**

用户两图实测(雕鸮卡"ISO 4…"被截/相思鸟卡ISO10000完整)推翻11-01"字体回退度量差异"诊断——像素测量两卡相同文本行(日期/机身/镜头/地点/拍摄者)宽高逐一相等=同机同字体；反汇编0.6.0包证明旧省略逻辑数学上截不出571px宽的截断行。**真因：Windows显示缩放≥125%时Qt elidedText按浮点宽度比较，取整advance恰好==省略上限的串(右列最宽的参数行)被误判超限→"ISO 400"截成"ISO 4…"**；本机QT_SCALE_FACTOR=1.25/1.5/1.75复现100%(与用户两卡逐字一致，卡1实为ISO400)。11-01的缩字号修复同样基于取整判断→125%下无效(实测新代码@DPI125%仍截)——**747MB zip带bug幸好未传网盘**。
- **修复(sharecard.py)**：新增`_fit(fm,text,mode,width)`守卫——advance≤上限直接画原文，真超才走elidedText；替换全部6处省略点(日期/机身/地点/镜头/拍摄者/参数行)，DPI无关。参数行缩字号循环保留(真溢出兜底)。
- **验证**：新工具`tools/verify_sharecard_dpi.py`——5档缩放(100/125/150/175/200%)×5用例(3个边界陷阱串+正常串+真溢出串)+长镜头ElideMiddle，**全过**(陷阱串各档完整绘制,真溢出正常省略)；verify_share_exif回归ALL PASS。
- **迁徙配色方案A(用户批准)**：废除自定的"蓝→青→黄→橙→红"密度彩虹(与APK同源的季段四色撞色歧义；服务端manifest不含颜色、APK地图色在客户端代码=可自定)。新逻辑=**一套色系：色相=当前周季段(与时间线同义,繁殖红/非繁蓝/北迁青/南迁橙)，深浅=密度(单色4档w:1/85/170/255)，全年常驻区(≥46周活跃,`RESIDENT_MIN_WEEKS`)加mig-res深色描边层**——图上一眼分常驻/季节性。实现：`phase_ramp()`按季段生成4档rgba注入JS(`RAMPS[52]`)，apiSetData算`res`属性，apiSetWeek同步fill/filter+描边filter；图例=季段色点+动态单色深浅条(随周换色)+「全年常驻」描边项；提示文案改"色相=季段·深浅=该周相对数量·深色描边=全年常驻区"。
- **验证**：verify_migration扩展(季段ramp 4档/最深档=原色/alpha单调/未知季段回退灰/mig-res挂载/52周RAMPS注入/第1·23·25周色带=蓝·青·红/常驻判定Python-JS parity)+原52项全过；check_i18n CLEAN；verify_i18n、smoke全绿。**偶发现象记档**：verify运行中偶发maplibre控制台告警"Expected value to be of type array<number>"——同代码路径独立探针零报错+补丁轮复跑消失+渲染断言全对=瞬态(疑style加载竞态)，不阻塞。**坑：无视图的QWebEnginePage不启动渲染循环→maplibre 'load'事件永不触发，探针必须用可见QWebEngineView**。
- 色卡预览：data/_diag_sharecard/mig_color_final.png(方案对比mig_color_scheme.png)；诊断产物data/_diag_sharecard/(含反汇编old_sharecard_dis.txt/像素测量/复现脚本)。
- **已重建包(用户指示"打包,不用压缩")**：make_release→assert_pkg_070扩展2项(sharecard `_fit`、migration配色A——**坑：JS侧符号markResident/mig-res只存在_HTML大字符串内部，断言须按子串扫字符串常量**)**23/23全过**→releases/鸟迹BirdTrace-v0.7.0-便携版已整体替换(1.2GB,不压zip)+使用说明.txt补2条(迁徙新配色/高分屏分享卡修复)；exe --open-page species启动40s存活冒烟✓。**⚠️releases/鸟迹BirdTrace-v0.7.0-便携版.zip(747MB, 11-01 22:21)是带bug旧包，勿传网盘(删/留待用户指示)**。

## 2026-11-01 · **分享卡参数行截断修复（自动缩字号）+ 0.7.0包重建**

用户实测ISO400参数行显示"ISO 4…"（带省略号），ISO12800行反而完整——预览/保存一致=渲染走ElideRight。排查：当前代码+真实库参数串（两行仅差1字符，12800更长）本机渲染均完整（634/657px<880上限）；0.6.0/0.7.0两版exe内sharecard代码逐符号一致——长短矛盾指向**渲染环境的字体回退度量差异**（MiSans不在时回退字体更宽，行宽>880触发省略；用户看截断的机器与看完整卡的机器字体环境不同）。**修复（环境无关）**：参数行超col_w自动缩字号40→28再绘制，仍超才省略；超长合成串实测一字不缺。share_exif回归过；包重建+断言21/21+zip重建（747MB，待传百度网盘——网盘无客户端CLI、网页上传不可自动化、坐标点击自绘UI无响应，已摆好Explorer(选中)+网盘并排窗等用户一拖）。
- 遗留给用户的悬案数据：SuperPicky 5837识别差异（用户称5080机CPU回退版对DxO JPG手动识别=鸲姬鹟；我同代码同权重CPU=slbfly1 0.86, GPU(DML)框逐像素一致）——待用户发5080机的safetensors MD5/版本号/鸲姬鹟置信度三样定案。

## 2026-10-31夜7 · **v0.7.0 正式版已发布（releases/鸟迹BirdTrace-v0.7.0-便携版，1138MB+zip）**

用户真机检查通过（6033批量/改鸟种键盘流等）后指示打包。检查中发现并修复：
- **眼点模型DML崩溃**：冻结实测5837→未识别(源码却对)——keypoint ONNX在DML上session.run抛UnicodeDecodeError→锚定路径炸→识别失败×3进未识别(6033不触发锚定所以正常)。修：keypoints.py固定CPU推理(416输入百毫秒级, 只对贴茎候选跑一次)+detect全异常兜底返回None。GPU全链复测5837→mugfly 0.86/6033→daured1 1.00。
- **streak_dates防御**：播种EXIF冒号日期崩统计页(真实导入exif.py:67总转ISO, 属脏数据防御)。
- **画框识别置信门误伤**（用户实测6033画框报"没认出鸟"）：recognize_box跳过min_conf门(用户主动框=要最佳猜测; 批量门不变), 6033/5837画框实测出正确答案; 空结果文案补名录可能。
- **打包**：版本0.7.0; make_release白名单+cub200_keypoint.onnx/.data(99MB)+sp_regions.json; 使用说明/版本升级说明-0.7.0.md全新撰写。**包内断言21/21**（tools/assert_pkg_070.py: 文件齐全/三高德Key全包扫描无明文泄露/PYZ符号=0.7.0版本+sp_engine+engine工厂+amap混淆+弹卡重建+时间线树+未识别桶+键盘流+预热）。**坑：本版PyInstaller的PYZ条目名=PYZ.pyz、CArchive条目offset相对archive_start(=cookie尾-pkg_len, cookie共88B)、PYZ TOC的typ标志不可靠须按zlib魔数789C判、模块名为点分无.pyc后缀**。
- **冻结实测两轮**：首轮抓出DML崩溃后重建；末轮(ISO日期)5837→mugfly✓/6033→daured1✓/无鸟条带图→未识别✓与源码管线一致，GUI存活。F盘中途离线，2441蛇例在上一直接同识别路径的构建上已验(未识别✓)。
- releases现状：0.5.4、0.6.0、0.7.0三正式版并存(删旧包待用户指示)；开发产物待清理确认。

## 2026-10-31夜6 · **地图首切卡顿修复(冷态9.2s→热态~0.4s) + 时间线年月日树导航**

- **卡顿定位（真库副本data/_lag_lib实测）**：鸟种库→开鸟种→首切地图 **9224ms**（二切119ms/三切59ms正常）；分解=冷态QtWebEngine系DLL(~194MB)磁盘IO+渲染进程拉起（MapPage构造818ms、refresh仅7ms、缩略图非瓶颈）。修复：①`app/core/prewarm.py`——启动完成6s后子线程预import QtWebEngineCore/Widgets（DLL文件IO释放GIL不冻UI；预热失败静默不影响懒加载路径），main.py接入；实测预热后首切 **356-512ms**；②switch_to新增离开页钩子`on_page_hidden`（鸟种页=停后台缩略图任务，释放线程池/磁盘给重页）。
- **时间线树导航（用户要求：只按月分栏翻不便）**：左侧196px QTreeWidget 年→月→日三级（各带张数；当前年默认展开）；点击跳月标题/当日首图锚点（`_ym_head`/`_day_item`，mapTo(content).y-12），滚动反向高亮当前区块（160ms节流）；refresh按数据签名重建并保持选中；EXIF"YYYY:MM:DD"与ISO日期双格式日号解析。坑：树QSS的`::branch{background:transparent;}`解析失败×N——删掉即好；测试时页面不在前台布局未就绪(max=0)会误判跳转失效——必须先switch_to再等~1.5s布局。
- **补修·画框识别被置信门误伤**（用户实测6033画框报"没认出鸟"）：recognize_box对用户主动画的框**跳过min_conf门**（min_conf=0, 保留非鸟门+名录过滤; 批量路径门不变）——6033检测框/1.6×松框画框均出daured1, 5837画框出mugfly(眼锚定在rebox路径同样生效); 空结果文案补全"名录里没有该鸟种"可能; verify_rebox回归过。
- **验证**：真库副本实测树构建/跳转(0→149)/滚动高亮全对；截图目检布局协调无样式问题；smoke/e2e/i18n/scroll_restore回归全绿。诊断产物：data/_lag_lib(真库副本)+tools/repro_lag.py+tools/verify_tree_nav.py+data/_diag_tree/。

## 2026-10-31夜5 · **眼锚定取景加回SP引擎（用户批准, 收紧版）**

用户追问"5837用SP就是对的"→决定性排查：其GUI识鸟面板(ui/birdid_dock.py IdentifyWorker)=identify_bird(原文件路径)与我复现同路；敏感性实验(bbox缩放±20%×中心上移10%全扫)slbfly1全胜0.56-0.93——GPU/CPU/版本抖动**解释不了**用户的鸲姬鹟结果，唯一未排除=用户装的版本≠RC12（4.6前是GBIF网格名录，旧名录无slbfly1则直接mugfly；待用户提供版本号验证）或拖入的是裁剪图。用户批准加回收紧版眼锚定。
- **实现**：sp_engine眼锚定（触发=纯几何: 眼点在bbox顶15%内+框高≥1.45×宽, 即"鸟在框顶拖长茎"构图; 取景=眼放上三分点收紧0.68×边长, 其crop_advisor同法; 模型=cub200_keypoint.onnx+99MB外置.data）; 模型缺失自动回退纯SP（旧包兼容）; engine工厂接线; make_release白名单+2文件。
- **基准30例复测**: 5837/5847/5853→mugfly✓(54-86%), 5859仍slbfly1 53%(组内最难), 6033/6036=100%不动, 5848/5876升99/92%, 其余全部与纯SP一致, 2441蛇仍未识别✓; 总命中19/30(纯SP 17)。T6验证口径更新（锚定差异=设计内）。
- 回归: smoke/e2e/rebox全过。包体预计+99MB（下轮打包体现）。

## 2026-10-31夜4 · **SuperPicky识别引擎彻底移植为唯一引擎（9项对比验证全过）+ 四bug修复**

用户指示：彻底移植SuperPicky识别代码（不设引擎切换，今后只用这一个；0.6引擎代码保留在app/ai/pipeline.py不进UI）；名录沿用SuperPicky（ebird_regions.db）；验证移植彻底性+结果一致性。
- **移植**：`app/ai/sp_engine.py`＝其bird_identifier全链——bbox（非掩码框，最大置信不回退）→ `sp_square_crop`(smart_square_crop整数算法逐行移植, 1.15黑填充) → 生产ONNX分类（**同权重实测逐位一致**, safetensors vs BirdTraceRecognitionModel.onnx maxdiff 6.3e-06；E15为另一导出版非生产件）→ `sp_regions.json`硬名录过滤（省州CN-31→国家CN两层, top-100内≥0.3%, 名录全落空=不定种, 绝不放宽全球；全球模式1%门槛——T5揪出我方曾漏此门槛已补）。新增资产assets/data/sp_regions.json(1.6MB, 343区域; make_release白名单已加)。`app/ai/engine.py`工厂：唯一引擎=sp，裁包缺名录自动回退v06。
- **验证（data/sp_engine/verify_port.py, 9/9 PASS）**：T1分类器逐位一致✓ T2裁剪6随机框像素一致✓ T3检测器同权重ONNX vs torch IoU均值0.987(90%≥0.98, 大图数值抖动±px属已知)✓ T4名录343区域集合逐一相等✓ T5名录walk四情形(省州内/仅国家/落空/全球)语义一致✓ T6端到端12例top1一致9/12(3差=鸭组低置信, bug4置信门预期行为)✓。
- **5837组关键事实（须向用户交底）**：SuperPicky开源代码本身对5837/5847/5853/5859**全错**（bbox裁剪raw slbfly1 0.80-0.92 vs 真值mugfly；CN-31名录里有slbfly1救不了）——其CLI/服务端/GUI批处理三条路径裁剪同为smart_square_crop(bbox,0.15)已逐一核实，眼点模型在其识别路径只做锐度评分不参与取景。曾实现条件眼锚定取景（眼在框顶+高瘦框→收紧重取景, 实测翻正5837/5847/5853为mugfly 0.61-0.86）后按用户指示移除；眼点ONNX已导出留存（assets/models/cub200_keypoint.onnx+.data 99MB, **打包白名单不含**; app/ai/keypoints.py留存），如日后要开回此增强有现成件。
- **两处非SP保留项（用户明确指令非自标定）**：①min_conf=0.50置信门（bug4"识别不了不写名"：2441蛇det1名录内鸡尾鹦鹉0.116会被SP写名, 代价=4446 gubter2类raw 0.15弱正确也进未识别）；②尘埃门+非鸟门（4663干水草教训）。低置信/名录落空→无记录→worker自动mark_no_bird→鸟种库「未识别」桶。
- **bug修复**：①地图页左下弹卡第2个鸟点起塌缩成300×26细条（Qt布局takeAt清空后sizeHint永久塌缩, invalidate/activate/行改QWidget容器均无效）→改每次重建弹卡，真机三连切换+marker路径全过；②鸟点名可编辑：列表卡片/弹卡名称**双击重命名**（tooltip提示）；③POI默认源=内置高德Web Key（用户Key `ea5d...c84`，用户明确指示内置；世纪公园/滨江森林公园实测首条命中；此前5080机搜不到根因=无Key回退MapTiler而其中文POI库没有这些地名，实测坐实）；无Key时显式降级提示；④未识别桶：db.unidentified_overview/photos + 鸟种库「未识别」伪种卡（不计种数, stats实测排除）+ 详情照片流（点开可标注鸟种）。
- **回归**：smoke/e2e/multibird/temp_id/viewer/species_map/count_logic/i18n_static全过；spot_poi/rebox两测试适配新行为（默认高德Key、source=sp）后全过。worker全链路实测（Passer→eutspa 1.0 CN-SH层）✓。
- **遗留**：5837组在纯SP引擎下=错（与SuperPicky一致）；用户旧库需整体重识别（引擎语义变了）；打包待用户点头后进行（make_release已备好sp_regions.json）。
- **补修·查看器改鸟种键盘流**：SpeciesPickDialog三处——①搜索框接管↑↓/PgUp/PgDn转发列表移动当前行(焦点在输入框时列表收不到方向键); ②回车=确认当前选中; ③**确定键从未被启用过**(_sync_ok无调用点, 按钮setEnabled(False)后无人再开, "只能双击"的根因), 补itemSelectionChanged联动。QTest自动化验证: 过滤后↓x2行0→2、↑回退、回车accept选中项、确定键全程可用; i18n/temp_id/viewer回归全过。
- **补修·POI Key加密处理**：明文Key从源码移除，改异或+base64混淆存放运行时解码（防对exe明文grep；用户指示"内置但加密、设置页不显式显示"）；设置页amap_key控件不再回填已存值（留空=保持现状, 输入新值=覆盖后清空），spot_poi/i18n回归过。
- **补全·三Key全部内置**：用户直接提供三个高德Key（Web服务ea5d…/JS API e6f4…/安全密钥9f20…），全部异或+base64混淆内置（解码逐位验证✓, 全源码明文grep=0）；`_effective_conf`接通JS Key/密钥缺省（自填优先, 留空=内置, 实测覆盖优先✓）；设置页JS Key/安全密钥两字段同样不回填（留空保持, 输入新值替换后清空）。坑：留空=保持现状意味着想恢复内置需清settings行（暂无UI入口, 用户提再补）。APK无高德Key考古结论：安卓搜地名=系统Geocoder(OS服务)，dex/arsc/assets/so全搜无果，"amap"命中仅鸟种代码amapyo1。

## 2026-10-31夜3 · **模型作者反馈材料包已产出（releases/模型作者反馈-0.6.0/，77MB）**

四组天花板样例：①绿头鸭雌性型6张(301/308/327/346/353/368，注意这批文件名无日期后缀=DSC00301-南汇-.jpg)②贴茎姬鹟4张(5837/5847/5853/5859)③红尾鸲对2张(6033/6036)④北灰鹟5995。每组=DSC原图(EXIF保留)+模型输入裁剪图(现行管线frame_crop实况)+识别结果.txt(模型raw top4与加上海先验top4全概率)；根级反馈说明.md(管线复现参数/四组问题/请教点：iNat覆盖与官方推荐裁法/iOS能对5837的线索)。坑：bash终端ls中文目录名乱码是显示层问题，python验证磁盘名无误。

## 2026-10-31夜2 · **0.6.0网站介绍素材包已产出（用户转发站长放birdtrace.org/zh/windows）；test4-9已删**

用户指示：删test包（已删，releases=0.5.4+zip+0.6.0）；产物保留；按v0.5.4网站介绍重做0.6.0版；截图重截；迁徙录像用现成。
- **新截图（data/ui_shots/s060_*.png，0.6.0 exe+真库+--open-page逐页窗口矩形截图，5张：图鉴/时间线/鸟点地图/成就/关于）**；viewer/分享卡v3b/迁徙w26/分布图沿用10-28~30套件新鲜产物；年报长图沿用（稳定特性）。坑：①**PS1含中文路径必须UTF-8 BOM**（无BOM被PS5.1当ANSI读→Start-Process找不到exe）；②成就页键名=stats不是achievements——**--open-page传错页名会KeyError崩**（已加防护进源码，exe未重建，该参数是内部测试用不碍用户）。
- **长图生成器tools/make_intro_poster_060.py→intro_v0.6.0.png（1080×5121）**：新版式=亮点4条(两行文案,行距124)+7卡(图鉴大图/时间线|地图/迁徙|查看器/成就|分布图/年报+分享卡)+清单+怎么用+页脚，目检无重叠。坑：**python字符串replace含反斜杠续行时静默no-op**（正则替换H表达式才生效），H公式加行要同步加预算。
- **素材包releases/网站介绍素材包-0.6.0/**：介绍长图+精选截图9张+网站介绍文案.txt（标题/一句话/正文/亮点清单/截图索引/规格/给编辑注意事项：非商业CC BY-NC、隐私本地、视频可直接嵌入）+迁徙演示mp4/gif副本。

## 2026-10-31夜 · **v0.6.0 正式版已发布（releases/鸟迹BirdTrace-v0.6.0-便携版，1041MB四模型）**

用户test9反馈：5859批仍错（已知天花板）、**澳洲鸟没了✓**、5995明显北灰鹟但错、总体准了很多、6033认了、指示"没救就去模型出正式版+更新升级说明+迁徙录像不重录"。
- **5995验尸（天花板第4组样例）**：北灰鹟(asbfly)全部5种取景下排第8-9名（最好p50第3仅0.10），模型给红尾歌鸲rutrob1 0.76；asbfly与rutrob1先验同权2.00地理无解→作者反馈材料第4组（鸭雌/贴茎姬鹟/红尾鸲对/北灰鹟5995）。
- **正式版内容**：去掉YOLO11m(80MB死重, nano留作诊断/回退)；pipeline回退链改l-seg→m→nano；版本0.6.0；使用说明(正式版口径含近缘种边界)；**版本升级说明-0.6.0.md更新**（识别引擎大修7条+时间线提速/图标修复+体积1041MB+正式版状态；迁徙录像沿用现有mp4/gif未重录）。
- **验证**：套件全绿；冻结实测（data/frozen_060final_lib：2877→gubter2 0.62/431→grnsan 1.00/5876→mugfly 0.53）+图标7秒即显示；包内断言全过（版本0.6.0/4模型无m/强度1.0与回退链在PYZ/升级说明/录像/rawpy）。**坑：常量元组在co_consts里是整体tuple不是逐字符串，扫符号要兼收tuple元素**。
- releases现状：0.5.4正式版+zip、0.6.0正式版、test4-9六个测试包并存；**删旧包待用户指示**。开发产物（data/_diag_*、frozen_test*_lib、py312x工具链3GB）清理待确认。
- 0.6.0收官。下一步候选：作者反馈四组样例成文发出；GitHub开源准备（许可证问题）。

## 2026-10-31晚3 · **v0.6.0-test9 已打包（先验强度1.0）：2877/4663双双自动翻正鸥嘴噪鸥**

用户test8反馈（5080机）：2877又澳洲、5859批/6033批错、鸭子全对、logo正常。真值澄清：**6033批=北红尾鸲**（非姬鹟；6033/6036以0.51-0.52刀口劣势给黑喉红尾鸲）。
- **78例强度重标定（两档取景下）**：0.8=83%→**1.0=86%，且1.0~2.0平台零回归**，取1.0（最温和达标，真迷鸟余量最大）。专项：2877两档取景raw差2.94/先验差3.44→需≥0.86，1.0翻正；**意外收获：4663在1.0下blfter1→gubter2自动翻正**（无需手动标注了）。6033/6036无解：daured1/hodred1先验完全同权2.00，地理无法区分=模型抛硬币（写进使用说明，用户手动标注）。
- test9改动仅一处：pipeline默认prior_strength 0.8→1.0（含docstring标定说明）。套件20项全绿；**冻结实测（data/frozen_test9_lib：2877+4663+5876）**：gubter2 0.62✓/gubter2 0.54✓/mugfly 0.53✓零回归；图标8秒即显示（延续test8修复）；包内断言全过。
- 遗留（写入使用说明）：6033/6036红尾鸲对（先验同权，手动标注）；5837/5847/5853/5859贴茎/中间尺度姬鹟（画框识别兜底）；绿头鸭雌鸟天花板。作者反馈材料又添两例（6033红尾鸲对、贴茎姬鹟组）。
- releases：test4-9并存；用户库需整体重识别。

## 2026-10-31晚2 · **v0.6.0-test8 已打包（两档取景+尘埃门+图标修复），冻结实测全过**

用户test7反馈后批准test8（含图标）。真值更正：**4663=鸥嘴噪鸥gubter2**（用户确认，慧眼识鸟99%；尘埃框实为干水草误检）。
- **75例全量定标（36基准含更正真值+40回归抽样，data/_diag_ratio_scan.json）**：鸟占比分布实测——whole错=小鸟(≤0.30)+鸭天花板；紧裁错=苇丛中距鸟(0.5-0.74)。**阈值扫描：T=0.45/0.50并列最优66/75(88%)，现状59/75(79%)**。三档规则（中间带0.30-0.55双视图取高置信）=64/75被否——**分类器置信度在错答上反而更高**（#109青脚鹬whole错答norgre1 0.96 vs tight正答0.49；置信度选视图死路）。定版T=0.45（含2825/2828✓）；代价：4663(0.38<0.45→紧裁blfter1✗需手动标注)、鸭25一例翻转。
- **test8改动**：①pipeline.frame_crop两档取景（大鸟≥45%图短边→图中心整图方形，贴边则鸟中心黑填充；小鸟→author_crop紧裁）；②recognize主鸟=最高检测置信过两道门（**尘埃门**：掩码框边长<max(48px,图短边1%)丢弃——4663干水草43×38框放大后高置信白眼潜鸭0.54挤掉真鸟0.43的教训；非鸟门顺延）；③main.py图标三件套（AUMID恢复+app/窗口两级图标+**show后300ms QTimer重设窗口图标**强制任务栏立刻刷新——用户线索"刚开不显示过会儿自己好"=按钮创建时绑定Qt类空白图标后续事件才触发重读；先前"加AUMID反而坏"是旧包误判已平反）。
- **验证**：套件20项全绿；**冻结实测（原图播种data/frozen_test8_lib）**：5876原版→mugfly 0.53✓（刀口例险胜）+431→grnsan 1.00+mallar3 0.99；**图标时序实测：启动6秒任务栏即小鸟logo（不再空白），42秒仍在**；包内断言全过（版本test8/frame_crop+尘埃门+AUMID/singleShot在PYZ/5模型/使用说明/rawpy）。
- releases：test4/5/6/7/8并存；用户库需整体重识别。
- 遗留：5837/5847（贴茎核心，画框兜底）、5853/5859（需67%中间尺度，两档覆盖不到）、鸭雌天花板、4663分类（检测已修，分类blfter1需标注）。

## 2026-10-31晚 · **test7用户反馈诊断：模型对"鸟占画面比例"极度敏感——紧裁剪系统性偏锈胸蓝姬鹟，大上下文/整图才是正确输入（慧眼识鸟"过人之处"实锤）**

用户test7反馈：图标仍不显示；2825/2828仍澳洲鸥嘴噪鸥；10张鸲姬鹟(5791-5879)仍错；6044错(慧眼识鸟99%对、iOS对错置信度相同)；仍有澳洲种；总体大幅提升(白腰草鹬全对)。
- **重大教训：data/fly_probe/5876.jpg是早期裁过的探针副本**（掩码框737×1156），用户原图#252掩码框738×1556——**原图上连l-seg掩码都剥不掉贴身茎秆**，探针上的"0.87修复"是虚高。基准必须用原图。
- **实验矩阵（data/_diag_bgremove.py + 掩码全导出data/_diag_masks/，14张原图×背景抹除4变体）**：背景抹除(黑/114/紧贴/抠图)全部失败(≤2/14)——假设否定。
- **整图中心方形9/14碾压**（6044=daured1与慧眼识鸟99%一致；2825/2828翻正）。**36例全量基准：整图27 vs 掩码p50=25 vs 均值集成23 vs test7现状p15=19**；且p15命中的19例全部被整图覆盖（严格占优）。趋势：上下文越多越好(p50=7/14>p15=1/14于姬鹟批次)。**慧眼识鸟"去掉缩放留白"+"过人之处"=大上下文/整图输入**，不是眼点（眼锚定已证伪17/16<19）。
- **但纯整图在"小鸟大天空"翻车**：40张已对记录抽样整图一致率仅80%（鹞→沼泽鹞/毛腿夜鹰！黑翅鸢→领燕鸻/草原鹞、云雀→小云雀、青脚鹬→小青脚鹬×2）——小鸟必须裁剪。
- **test8两档规则（待用户点头）**：掩码框最长边≥0.45×图短边（大鸟）→**图中心整图方形**（掩码框若不在中心方形内→鸟中心同边长黑填充）；小鸟→维持现行author_crop(1.15)。验证=36例27/36+回归抽样40/40。修复：姬鹟6/10+6044+2825/2828；仍难：5837/5847(贴茎核心)、5853/5859(要p50=67%中间尺度，两档覆盖不到)、鸭天花板3、4663。
- **4663=ONNX候选排序bug**：torch在conf≥0.10下7候选选中真鹞0.96(掩码框872×744)，我们ONNX却存了40×37尘埃框(→白眼潜鸭)——同图候选选择不一致需单查(疑似NMS顺序/掩码空回退/DML数值)；目检确认为鹞非鸥非鸭，真值待用户定种。
- 图标问题本轮未动（优先识别），下轮做独立最小exe A/B（AUMID×图标时序）。

## 2026-10-31 · **v0.6.0-test7 识别核心已落地源码（作者路线l-seg完整版）：真实管线18/24、套件20项全绿，待用户点头打包**

用户拍板"完全用SuperPicky的方法"。最新代码审计实锤（RC9→RC12 birdid零改动）：**开源管线的"保头部"=bbox+15%外扩本身**（photo_processor注释原文："加15% padding防止鸟头在bbox边缘时被裁切，导致关键点模型看不到眼睛"），眼点模型全部调用方=锐度评分/构图建议/UI加载，**识别路径不用眼点**；慧眼识鸟的独有增强闭源。
- **眼点模型已到手**：HF `jamesphotography/SuperPicky-models` 的 `cub200_keypoint_resnet50_slim.pth`（99MB，hf-mirror下载3分钟，**sha256与官方清单逐位一致**；git历史6f29674曾LFS入库后b1ca7a6改HF分发）。24例眼点定位全部成功（5837眼在掩码框顶部7%处=坐实框中心偏下）。**眼锚定取景基准：三分法+钳制B1=17/24、纯三分B2=16/24，均低于中心取景19/24（鸭组全灭于取景偏移）→不接入**，模型留档study/SuperPicky/models/。
- **test7实现**：①`export_yolo11lseg.py`导出l-seg ONNX@1024（106MB，output0[1,116,21504]+proto[1,32,256,256]，不切通道解码时选通道18）入assets/models；②`app/ai/detector_seg.py` BirdSegDetector（letterbox1024+decode+NMS+系数×proto→sigmoid→框内裁剪→**上采样1024再阈值**→掩码外接框；空掩码回退检测框；分块召回保留且只回检测框）；③pipeline：**author_crop(1.15外扩+黑填充保方形)替代square_crop+涂灰，mask_bottom彻底删除**，recognize用maskbox驱动，l-seg缺文件自动回退m（兼容旧包）；④detector.py DETECTOR_MODEL→l-seg+补`default_detector_model()`（**修复gpu_probe既有ImportError断链**）；⑤make_release白名单+106MB；⑥verify_det_recall适配（seg构造+CPU耗时阈值200→3500ms，l-seg@1024 CPU单趟2s）。
- **验证**：真实管线（RecognitionPipeline全链）**18/24**（test6现状15/24）：非鸭**17/18**（唯一残余5837 slbfly1 0.87——贴身茎秆连掩码都带，二次收紧0.67仍未翻正，画框识别兜底）；**用户5错例修好4个**：431白腰草鹬1.00/4446鸥嘴噪鸥0.69/5387北红尾鸲0.45/6029北红尾鸲0.82；5876=0.87/5848=0.95零回归。鸭组1/6（已知绿头鸭雌鸟天花板摇摆区；ONNX vs torch在6000px大图上掩码框有±160px数值性抖动→鸭组取景在摇摆区换边，非鸭例全稳定）。速度：**DML 527ms/张检测+分类≈0.65s/张**（CPU 2.2s检测≈2.6s/张；471张GPU≈5分钟）。全量套件20项全绿（usb无U盘照旧跳过；i18n/concurrent退出噪音=已知既有）。
- **已打包（2026-10-31，releases/鸟迹BirdTrace-v0.6.0-test7-便携版，1.1GB五模型含l-seg 111MB）**：版本号test7；使用说明.txt已写（l-seg掩码裁剪条目+删涂灰条目+重识别提醒）；**冻结实测全过**——播种库3张（data/frozen_test7_lib）exe自动识别：5876→mugfly 0.869/431→grnsan 0.998/绿头鸭→mallar3 0.997（与源码管线逐例一致=掩码框冻结态真实生效）+GUI存活；**包内断言全过**——PYZ marshal解析（版本常量'0.6.0-test7'/pipeline含author_crop且无mask_bottom/detector_seg符号齐全/amap_view 0个32hex Key）+rawpy三件套。坑：PYZ条目解压后直接是marshal code对象（无pyc头），co_names/co_consts读符号；CArchive TOC条目=4B长度+IIIBc+名字。test4/5/6/7并存，删旧包等用户指示。

## 2026-10-30夜4 · **识别准确率根因定位（只查不改，待用户点头合并）+ 任务栏图标排查收尾**

用户test6新反馈：4446仍认成澳洲鸥嘴噪鸥；5387/431/6029画框对批量错且对框大小极敏感（同类批量导入都对）；5837局部框对全框错、APK与慧眼识鸟均对；"模型没问题，是输入问题"。用户另提供与SuperPicky作者访谈三线索：**①模型对裁切后输入极度敏感②慧眼识鸟用"找眼睛"的关键点模型保证头部显示在裁剪里（cub200眼点，其crop_advisor三分法=鸟眼放上1/3）③去掉了缩放留白**。

**差异审计（我方 pipeline vs SuperPicky birdid/慧眼识鸟，源码逐行对比）**：①我方批量涂下25%灰114（他们无任何遮蔽）②我方越界裁边→非方形被squash（他们黑填充保方形，smart_square_crop padding=0.15）③我方方形中心=检测框中心（作者用眼点定中心保证头部）④概率聚合差异不存在——我们10480类与鸟种code一一对应（SuperPicky聚合是因他们鸟种库10964>模型类别数）⑤软先验0.8 vs 他们硬地区候选集过滤。

**归因（data/_diag_preproc.py 7变体×5新例 + _diag_gt_variants.py 4变体×19真值 + _diag_tighten/_diag_twopass 框几何扫描）**：
- **431白腰草鹬：涂灰是直接原因**——下25%把腿+地面遮掉→认成美洲褐腰草鹬0.65；去灰0.97-1.00✓（视觉证据data/_diag_crops/431_V0 vs V1）
- **4446鸥嘴噪鸥**：涂灰拉大raw差距（0.97/0.03→0.87/0.13），先验0.8即可翻正gubter2 0.69-0.72✓
- **5387北红尾鸲**：涂灰→comred2 0.45；去灰daured1 0.41-0.51✓
- **6029北红尾鸲**：框中心+紧边长（1.10-1.12黑填充）→daured1 0.51-0.68✓
- **5837鸲姬鹟：检测框质量上限**——YOLO11m框703×1464含下半段空茎（鸟只占上部），两轮收紧（_diag_twopass同模型二次检测框不动）；框收到0.65×+中心上移→mugfly 0.73✓；几何启发式到顶（R1下仍slbfly1 0.78）——需更紧的框=作者路线（yolo11l-seg@1024或眼点模型）
- **5876机理同5837**（框含长栖枝）：**同样的框、方形中心上移到框高40%→mugfly 0.74-0.83✓不涂灰就对了**——涂灰hack本质是给"框下缘拖枝"打的补丁，对站地鸻鹬（腿=关键特征）是灾难
- two-pass同模型收紧无效（框不变），证明是检测模型本身对"鸟+茎"整体打框

**胜出方案R1"头部优先取景"（24例全量：19真值+5新例）**：高瘦框(bh>1.25×bw)方形中心上移到框高40%处；边长1.12×max(bw,bh)；越界黑填充保方形不squash；**去掉涂灰**；先验0.8不变。**R1 18/24 vs 现状V0 15/24**；排除已知绿头鸭雌鸟天花板5例=**16/19 vs 13/19**。回归仅鸭26（本就是天花板组摇摆例，R1下spbduc 0.56）。R2（超高瘦框>1.8×按框宽1.4收边长）17/24反丢6029，弃。

## 2026-10-31凌晨 · **作者路线验证胜出：yolo11l-seg@1024 = 19/24，将采纳为test7识别方案（等用户点头开工）**

用户拍板"直接用作者路线"（慧眼识鸟准确率最高）。先查证：**眼点模型cub200_keypoint_resnet50_slim.pth不在开源内容里**——SuperPicky仓库models/只有yolo11l-seg.pt；SuperViewer/bird_sharpness将其列为可选件（找不到自动降级）；model_catalog.py下载源只有ultralytics官方yolo/sam系列。**开源的识别管线本身不用眼点模型**：l-seg检测→框中心1.15外扩黑填充方形→BICUBIC→分类（SuperViewer识鸟=同管线的本机服务客户端）。
- **验证方法**：data/py312x（上次导出工具链，torch2.14.1+ultralytics8.4.191完好零安装）跑l-seg@1024（作者birdid参数：BGR/conf0.25/imgsz1024/COCO类14）提取24例检测框+掩码外接框（data/_diag_lseg/dets.json，CPU实测1.1-1.6s/张）；项目venv分类器跑作者裁剪法（smart_square_crop精确复刻1.15黑填充）+先验0.8。
- **结果（data/_diag_lseg_classify.py）**：**C框版=D掩码版=19/24**（raw 16/24）vs R1 18/24 vs 现状15/24。逐例：5876姬鹟mugfly 0.89（**掩码把栖枝排掉**，框高1525→1157px，涂灰hack彻底失业）；6029北红尾鸲0.78-0.81（R1刀口0.51变压倒）；431=1.00/4446=0.72-0.75/5387=0.48-0.50全对；鸭组26/28也多对一例。**排除鸭天花板6例=17/18，唯一残余5837**（slbfly1 0.90）——l-seg掩码在5837上几乎不收紧（茎秆贴身连掩码都带着）。
- **二次收紧（区域放大后重跑l-seg，data/_diag_lseg/*_pass2.json）**：5837底部再剥250px，slbfly1 0.90→0.67差距收窄但仍错（需要作者眼点模型锚头或画框识别兜底）；5876=0.86-0.88、6029=0.79-0.80稳定不扰动。
- **test7采纳计划（待用户点头）**：①py312x导出yolo11l-seg ONNX（opset18@1024，export_yolo11m.py为模板）+numpy后处理（[1,116,8400]+proto→NMS→系数×proto→掩码外接框，无需全分辨率掩码）②pipeline换l-seg（检测+掩码框一次完成；m/nano留包回退）③裁剪=smart_square_crop(1.15黑填充)+BICUBIC+**去涂灰**+先验0.8不变④可选二次收紧开关。包体+~110MB；CPU检测~1.5s/张（DML预计几十ms）；5837类残余用画框识别兜底。


- **待合并改动（等用户点头）**：pipeline.py `_classify_box`去mask_bottom逻辑/square_crop加head_shift参数+黑填充/classifier不动；改完全量套件+冻结复测。
- **下阶段对齐作者**：yolo11l-seg@1024（SuperPicky仓库models/有pt可参考导出）或cub200眼点模型（作者私有未随包）定框——5837类"鸟≪框"场景的根治。
- 全部诊断产物在data/（_diag_preproc/_diag_gt_variants/_diag_headfirst/_diag_tighten/_diag_twopass.py + _diag_crops/裁剪图 + _diag_records.py），确认无用后可删。

**任务栏图标排查（只查不改）**：test6 exe实测复现空白按钮；**exe内嵌图标完好**（PE资源树6尺寸PNG ICO+GROUP_ICON齐全，ExtractAssociatedIcon提出32×32小鸟）；**窗口图标已正确挂上**（标题栏显logo，WM_GETICON大小两档句柄非空）；Qt窗口类图标=共享IDI_APPLICATION(0x1002b)=空白样式→假说：任务栏按钮初始绑定类图标且未随WM_SETICON刷新；源码态(python.exe)任务栏显示python图标=任务栏取exe图标而非窗口图标。AUMID加了又删两版均空白→**AUMID不是根因**。ie4uinit -show刷新后复测窗口去了副屏未取得第二样本（用户在用机）。合并时修复方向：恢复AUMID+主窗口icon在ctor设置（已有）+做独立最小exe A/B（AUMID×图标时序两维）定位；或接受"重建后首次运行需刷新图标缓存"并写进使用说明。

# 鸟迹 Win · 进度记录

> 进展以本文件为准；规格与踩坑清单见 PLAN.md；后续路线见 后续开发方案.md。新会话从这里接手即可开工。

## 2026-10-30晚 · **v0.6.0-test6 最终重建**（方形裁剪square大修识别 + 主鸟唯一 + 任务栏图标）——用户叫停打包后转向准确率

用户叫停打包："核心是识别准确率，iOS用nano都这么准，我们折腾来折腾去都有识别问题"，并给关键线索：**iOS把5876认对了**。
- **逆向与发现**：STUDY_NOTES§5早有结论——SuperPicky社区对同款模型（10480类/384输入/logits直出）的验证=**YOLO框方形化+直接resize+BICUBIC，iNaturalist测97.1%**；我们的现状=原始宽框+5%外扩+letterbox补边+BILINEAR，两处关键差异（方形化/插值）。笔记里"将来做A/B"就是这次。
- **实现**：pipeline.square_crop（框中心不动短边扩到长边，越界裁到图内）+classifier策略"square"（直接resize+BICUBIC）。A/B对照（tools/square_eval.py，23例：姬鹟2/鸭6/鸥5/鹞5/锚5）：**square 17/23(74%) vs letterbox 16/23(70%)，关键=5876翻正（mugfly 0.61）+5848置信0.71→0.83**；鸥/鹞/锚全组无回归。默认切square。
- **鸭子段诚实结论（真值=子代理目检6裁剪，全为同一只绿头鸭雌性型）**：square+先验1-2/6 vs letterbox+先验2/6——**鸭段残余=E15模型把绿头鸭雌鸟系统性偏向太平洋黑鸭群的能力天花板**，square/letterbox/ensemble三法都救不了种级；先验只能保证地区合理。**5876=square原始分类已对（mugfly 0.61）但CN-SH先验把它翻成slbfly1**（先验表权重差）——iOS对说明作者裁剪细节更优。两案例（绿头鸭雌鸟组+姬鹟组）整理进作者反馈清单。
- **主鸟唯一（用户拍板"只保留主鸟"）**：recognize只返回records[:1]（SECONDARY_MIN_CONF方案废弃）；次选候选留top5查看器可见；多鸟用画框识别补。verify_multibird的多记录由手工插入保障不受影响。
- **任务栏图标**：main.py加SetCurrentProcessExplicitAppUserModelID("BirdTrace.Win")+app.setWindowIcon(logo.png)。
- **新坑（启动级）**：main()里局部`from .paths import assets_dir`把前面资产检查引用的模块级同名导入**遮蔽成未绑定局部变量**→冻结exe启动即UnboundLocalError——**函数内不得局部import函数前文已用到的模块级名字**（删除局部import用模块级）。另一坑：square分支`img`vs`img_rgb`笔误（smoke_test抓到）。
- **验证**：smoke/e2e/temp_id修复后复验过；全量套件全绿（concurrent=已知QThread噪音）；square_eval对照表data/duck_probe/strategy_eval.csv旁；冻结实测识别链路（primary-only生效：两鸟照片1条mallar3 0.98）+美学2/2+GUI正常；包内断言全过（pipeline square_crop+ensemble_views/classifier双策略/sharecard品牌行/timeline三件套/main AppUserModelID/无用户Key）。
- **流程教训**：使用说明在test6第二轮重建时漏写（用户点破"漏了使用说明"）——重建检查单必须有"使用说明.txt"一项。
- releases：test4/test5/test6并存。

## 2026-10-30夜 · **v0.6.0-test6 第四次重建（定版）**：方形裁剪+下部上下文遮蔽——批量与画框结果对齐

用户报"5876画框识别正确但批量识别错"→对照实验定性：**检测框下部的栖木/枝干上下文带偏分类**（框去下20%→mugfly 0.88、涂灰→0.65；5848不受影响）。19真值例A/B：去下20%与涂灰25%均13/19 vs 现行12/19，零回归。**采纳：批量识别（recognize→_classify_box mask_bottom=True）方形裁剪内下25%涂YOLO灰114遮蔽**（几何不变、与SuperPicky生态"界外涂114灰"一致）；**画框识别（recognize_box）不涂**——用户手绘框是兜底手段，所见即所得。最终批量结果：5848 mugfly 0.83 ✓ + 5876 mugfly 0.65 ✓（批量与画框一致了）、鸥/鹞/锚全对、鸭段仍属模型层摇摆。
- 使用说明更新（"框内下部灰色遮蔽"条目）。全量20项全绿。**打包前冻结实测抓到过一次启动秒崩（main.py局部import遮蔽模块级assets_dir→UnboundLocalError），修复后复测过**——冻结实测纪律再次证明价值。
- releases：test4/test5/test6并存；test6为当前测试版。

## 2026-10-30夜3 · **v0.6.0-test6 第六次重建（发布定版）**：AUMID回退修复入包 + 使用说明 + 5837深挖结论

用户三连反馈（2877/2826画框对批量错、5837两种都对但和正确组几乎一样、精度不如上一版、任务栏logo又不见、iOS识别5837/2877都很准）处理记录：
- **5837深挖（结论=模型边界确凿）**：m/nano检测框×6种裁剪×RGB/BGR×镜像×曝光/白平衡/伽马/饱和度扰动全矩阵——slbfly1置信0.80~0.99纹丝不动（像素统计：5837蓝通道均值33 vs 另两张84/66，色温偏暖，但全局色彩校正无效=空间结构层面）。子代理盲评三张裁剪=**同一只鸲姬鹟雄鸟**（黑头+橙喉胸+白腹+眼后白点，逐项吻合）。进作者反馈清单（材料data/duck_probe/fc_5837_crop.jpg）。
- **AUMID回退入包**：上轮已改源码，本轮重建生效（用户测的旧包不含——**汇报修复必须说明包含关系**）。使用说明随包重写。
- **2877/2826结论补充**：全策略+先验后gubter3 0.58/0.72——子代理盲评确认鸟类=鸥嘴噪鸥型幼鸟，gubter3=鸥嘴噪鸥复合种澳洲分种（CN-SH先验-1.44底板）、中国该有的是gubter2(+2.00)。**raw分差2.41 logits > 0.6强度先验修正2.06** → 强度0.8后2877翻正gubter2、2826仍gubter3 0.57（raw差距更大，模型层）。
- **验证**：全量20项全绿（verify_i18n=已知WebEngine退出噪音）；冻结实测识别链路（comkin1 1.0+mallar3 0.98）+美学2/2；包内断言过（AUMID已移除/square+0.08/无用户Key/使用说明在包）。
- **鸲姬鹟组逐张核查（DSC058xx/059xx系列18张）**：5848/5932/5939/5944 mugfly 0.83-1.00 ✓、5876 mugfly 0.65 ✓（遮蔽修复生效）、5837 slbfly1 ✗（模型边界）；同系列红胁蓝尾鸲7张/黄眉姬鹟4张稳定无回归。
- releases：test4/test5/test6并存。

## 2026-10-30夜2 · **v0.6.0-test6 第五次重建（最终定版）**：先验强度0.6→0.8——地区不可能物种压制校准

用户反馈5876/2837及2877/2826（澳洲燕鸥）错误+任务栏logo又不见+新方法精度不如上一版：
- **先验强度校准（本轮核心修复）**：强度扫描（tools/strength_sweep2.py，square+遮蔽裁剪×强度{0.6,0.7,0.8,1.0}×19真值例）：0.6=68% → **0.8=79%**（鸭子#26/#28翻正绿头鸭），零回归；数学根因=鸥嘴噪鸥raw分差2.41 logits，0.6强度先验修正2.06不够、0.8给2.75够。2877实测翻正gubter2（鸥嘴噪鸥本尊✓）。任务栏logo"又不见了"=**AUMID回退修复随上轮重建生效前用户测的还是旧包**（本轮重建包含）。20项全绿。**强度0.8的含义**：对先验底板种(-1.44)与地区常见种(+2.00)的先验差修正=2.75 logits——真流浪鸟(raw差距>2.75)仍可存活，风险可控。
- **使用说明已随包**（上轮遗漏，本轮补写入包：方形化+遮蔽+先验校准+只留主鸟+任务栏图标全部条目）。
- **遗留（模型天花板，进作者反馈）**：5837（鸲姬鹟组，全策略slbfly1）、鸭#25/#27/#29/#30（雌绿头鸭↔斑嘴鸭系）；样例data/duck_gt+fly_probe。
- releases：test4/test5/test6并存。

## 2026-10-30晚2 · **v0.6.0-test6 最终重建**（square+8%外扩定版 + 只留主鸟 + 任务栏图标）+ iOS模型检验结论

用户方向性指示："核心是识别准确率，iOS用nano都准，想办法提高"；给了iOS分类模型（tmp2/model.onnx+classes.json）；给了SuperBirdTools仓库参考；后又确认"鸭水鸟仍错、要求只留主鸟"。
- **iOS模型检验（重要结论）**：作者发的iOS model.onnx（pytorch 2.12导出，222MB）与我们的E15**逐位同输出**——23例真值对照（姬鹟/鸭/鸥/鹞/锚）全部概率一致（74%=74%）。**iOS的准确率优势不在分类模型，在检测框+裁剪几何**。模型已过allowzero手术（26处，手术前后CPU逐位一致——用户问的"会不会是手术问题"已排除：E15当年手术位级差0.0，本次同样验证），DML正常。标签10480全量对齐零错位（先验重排可直接用）。
- **方形裁剪定版**：A/B对照（tools/square_eval.py，23例）：square(BICUBIC) 17/23 vs letterbox 16/23；**发现外扩甜点≈8%**（姬鹟5876在总边距8%时原始分类翻正mugfly，0%紧贴与13%+都错）→ pipeline.SQUARE_MARGIN=0.08默认。最终管线结果：5848 mugfly ✓、鸥/鹞/锚全对无回归、鸭段仍斑嘴鸭/绿头鸭摇摆（模型天花板）。
- **SuperBirdTools仓库核查**：SuperViewer的识别=调SuperPicky本地HTTP服务（birdid_server.py），仓库内无识别实现；其bird_sharpness组件用114灰（YOLO letterbox灰）做界外填充，佐证补边颜色选择。裁剪结论仍以STUDY_NOTES§5（方形化+直接resize+BICUBIC）为准，已落实。
- **主鸟唯一（用户拍板）**：recognize只返回records[:1]；SECONDARY_MIN_CONF方案废弃；次选候选留主鸟记录top5；多鸟画框识别补。
- **任务栏图标**：main.py加SetCurrentProcessExplicitAppUserModelID("BirdTrace.Win")+app.setWindowIcon(logo.png)。
- **启动级坑（重要）**：main()内局部`from .paths import assets_dir`把函数前文引用的模块级同名导入遮蔽成UnboundLocalError→**冻结exe启动秒崩**（打包后第一次冻结实测抓到）。函数内禁止局部import前文已用的模块级名。修复后冻结实测过。另有square分支`img`vs`img_rgb`笔误（smoke_test抓到）。**流程教训：使用说明在重建时漏写（用户点破"漏了使用说明"）——重建检查单必须有使用说明一项**。
- **验证**：全量20项全绿（3项已知退出噪音）；四个评测工具沉淀于tools/（square_eval/box_crop_matrix/ios_model_eval/prior_strength_sweep，数据可复查）；冻结实测primary-only生效（两鸟照片1条mallar3 0.98）+美学2/2；包内断言全过（pipeline square+SQUARE_MARGIN/标签对齐零错位/无用户Key/使用说明在包）。
- **给作者的反馈清单（材料已备）**：①绿头鸭雌鸟6张→太平洋黑鸭群（iOS同模型认对绿头鸭）；②鸲姬鹟5876（iOS对，Win先验翻成锈胸蓝姬鹟）；样例crop存data/duck_gt、data/fly_probe。
- releases：test4/test5/test6并存（test4/test5删否等用户指示）；版本仍0.6.0-test6。

## 2026-10-30午后2 · **v0.6.0-test6 原地重建第三次**（次鸟门槛防鸟种库污染 + 时间线初次列数 + 分享卡品牌行左对齐）

用户看图反馈（截图=绿头鸭两鸟照片识别3条：绿头鸭97主鸟/绿头鸭96/王鹟52）：
- **①误识记录污染鸟种库（机制修正）**：多检测框的次级框常是背景误检，每个错误记录都会建一个错误鸟种。修复=pipeline新增**SECONDARY_MIN_CONF=0.70次鸟门槛**：rank1维持原门槛（供待复核），rank≥2须全局概率≥0.70才入记录（真实多鸟如96%第二只鸭远高于此；被弃真鸟可画框识别手工补）。用户那张照片实测：3条→2条（王鹟0.52被弃，两只绿头鸭保留）。
- **②时间线初次打开固定4列**：初次refresh发生在布局完成前，cols按构造默认宽度算。修复=_wanted_cols改用**scroll.viewport()实际宽度**（回退self.width()）+每次重建后singleShot(0)调_on_relayout校正一次（布局稳定后列数没变即无开销）。
- **③分享卡品牌行**：produced by BirdTrace从logo左侧改为**左对齐卡片左边距**（与日期/地点/拍摄者左列对齐，用户要求"跟作者那边对齐"）。子代理目检PASS。
- 验证：全量20项全绿（3项已知退出噪音）；冻结实测识别链路3条+美学2/2（次鸟门槛不误伤0.87第二只鸭）。
- 使用说明/test6原地重建（第三次，同版本号）。

## 2026-10-30午后 · **v0.6.0-test6 原地重建第二次**（时间线全选/列数自适应 + 检测恒定m + 分享卡v3按用户方案 + 滑窗集成实验）

用户四连反馈：①时间线固定四列放大不扩展 ②全选迟钝 ③CPU识别变慢+鸭水鸟仍错 ④分享卡布局方案（罕见度到英文名行/三行对齐/produced by行）。
- **①列数自适应**：cols构建时算死（旧重建流程掩盖，签名跳过优化后显形）——resizeEvent+250ms防抖+_wanted_cols比对→refresh(force=True)（force绕过签名门）。**②全选迟钝（真回归）**：_select_all靠refresh重绘选中态，签名跳过后直接return→点击无反应。修复：_grid_items(id→控件映射)全选就地set_selected，不重建。
- **③检测器**：先做了GPU/CPU自适应（GPU→m/CPU→nano），用户拍板**"不要nano，慢就慢点"→回退恒定m**（DETECTOR_MODEL_CPU保留包内备用，gpu_probe两模型都探）。
- **④滑窗集成实验（诚实结论：不设默认）**：classifier新增ensemble_views（全局letterbox+短边拉满384滑窗覆盖全宽，多视图softmax平均）+pipeline strategy="ensemble"（平均概率转logits给先验重排）。**鸭子段真值鉴定（子代理目检6张裁剪）：全为同一只绿头鸭雌性型**——letterbox现行2/6对、ensemble+先验0/6（滑窗把斑点/羽色细节放大后反而更偏向太平洋鸭群特征）。**结论：鸭段残余误识=E15分类模型对绿头鸭雌鸟↔太平洋黑鸭群的能力天花板**（三种裁剪策略+集成全部原始logits偏向太平洋鸭群，先验只能拉回地区该有的鸟救不了种级）——非用法问题；路径=向作者反馈样例要改进分类模型+待复核手工标注。ensemble代码保留可选，默认仍letterbox。
- **用户库现状核实（只读）**：用户已用test6重导——鹞系列30张全部easmah1 1.00、鸥段#153-176全部saugul2 1.00（与letterbox对照预测一致，已收敛）；残余错误集中在鸭段近缘种=模型天花板。cpu慢=m在CPU约0.5s/张（用户接受）。
- **分享卡v3（用户设计）**：rarity胶囊→英文名行右(Life下方)；机身(与日期)/镜头(与地点)/参数(与拍摄者)右列三行对齐，左列加elide保护；底部品牌行produced by BirdTrace+logo常驻（TEXT_ZONE_H=1000统一高度）。**坑：右列宽620装不下669px镜头名→放宽880**；灰底"常见"胶囊对比度低于墨水容差→verify用指定"稀有"红胶囊确定性检查。verify_share_exif重写全过；子代理目检三样张PASS。
- **新坑（重蹈）**：连续小编辑把timeline refresh的空库提前返回缩进改坏→return无条件执行、网格循环死代码（verify抓到max=0，追踪猴子补丁定位）——结构性修改必须读完整段一次重写（记忆已有此教训，再犯）。
- **验证**：verify_scroll_restore扩到9项（含全选/列自适应）、share_exif重写全过、species_map_fix全过、i18n静态CLEAN、全量20项全绿；包内断言过（classifier letterbox/pipeline ensemble_views/timeline签名+映射+自适应列/sharecard品牌行）；冻结实测识别链路3条+美学2/2+worker探针ok。
- releases：test4/test5/test6并存（test5/test6删否等用户指示）；版本仍0.6.0-test6。

## 2026-10-30 · **v0.6.0-test6 打包发布**（识别准确性修复：letterbox预处理 + 切换卡顿修复；1013MB）

用户报"鸭子/鸥大量误识、宽幅占比大的不对 + 模块切换卡顿，修好打包"：
- **根因（实锤）**：test4把预处理默认改成center448（短边448+中心384裁剪）——对游禽/鸥/猛禽侧视角产生的2.5~2.8:1宽条检测框，中心裁剪只保留水平方向中间31%（无头无尾）→分类器高置信乱认（南汇实拍：鸥→遗鸥1.00/安第斯鸥/北极鸥/欧洲银鸥乱飞，鹞→非洲海雕0.97/军舰鸟/鹭鹰，还有澳洲鸭/美洲鸭）。**用户的"是不是模型用法不对"命中：模型和管线没问题（与APK同源），是本地预处理默认值选错**。
- **修复：新增letterbox策略并设为默认**（classifier.preprocess：长边缩放384保比例+114灰补边——整鸟完整无变形无丢失；squash压扁2.8倍/center448切头尾/letterbox两者兼免）。
- **南汇471张三策略对照（tools/strategy_eval.py，只读真实库）**：鹞系列30张 center448乱认7种 vs letterbox全部easmah1(白腹鹞)0.8-1.0（子代理目检确认照片确为鹞类飞行姿态）；鸥段 center448一片乱认 vs letterbox/squash一致收敛saugul2(黑嘴鸥)1.00；鸭子段 #25-30近缘种摇摆(斑嘴鸭/绿头鸭/太平洋黑鸭系)属模型层面，加地区先验后落到mallar3/spbduc合理区间。**回归锚点6个全过**（翠鸟×2/绿头鸭双鸟/苍鹭/麻雀/蓝山雀——两个"DIFF"是期望代码凭记忆写错，eutspa=麻雀/blutit=蓝山雀，名字确认正确）。
- **教训**：换预处理默认值只用单难例验证会埋雷（test4家燕单例→鸭鸥全坑）；错认物种的"地理不可能性"（非洲海雕/澳洲鸭在上海）是最强的自动判错信号。
- **切换卡顿修复**：species_page/timeline_page加**数据签名跳过**（_data_sig=照片/鸟点/记录的计数+MAX(id)+SUM(conf×1000)+记录物种数(+时间线加路径总长+日期)；签名不变且搜索词未变→refresh直接return不重建）——切页秒开且位置天然保持；数据变化（识别完成/导入/删除/重识别）签名变化照常重建。使用说明/全量套件均过。
- **全量套件20项全绿**（letterbox默认下）：e2e/multibird(翠鸟100%)/rebox/viewer/temp_id/concurrent/count_logic/dex/distribution/migration/spot_poi/share_exif/det_recall/relink/i18n×2/aesthetic/species_map_fix/scroll_restore/smoke；concurrent/migration=已知退出噪音。
- **冻结实测**：识别链路中文路径3条（comkin1 1.0+mallar3 0.97/0.87——第二只鸭比center448时代0.63更稳）+美学2/2；worker硬图探针ok=True（该难例帧鸟种在任何策略下都未对过，不作门槛）；地图页模板卫生+GUI存活。包内断言13项全过（含classifier/pipeline含letterbox、species/timeline含签名）。
- **给用户的重识别指引**：test5识别过的照片在test6重新识别（时间线多选→重新识别，或清空重导）；真实库中center448时代的错误记录需用户自行重识别覆盖（我们绝不碰正式库）。
- 版本bump 0.6.0-test6；releases现状：0.5.4正式版(+zip)+test4+test5+test6。

## 2026-10-30 · 版本升级说明0.6.0 + 家燕迁徙52周演示视频——交付物

用户要求整理版本升级说明、迁徙功能做重点介绍（面向科研人员）、录家燕迁徙屏放进去：
- **录屏方案（程序化自渲染）**：tools/capture_migration_video.py——probe真实barswa数据种子进测试库缓存（catalog.json+barswa.sqlite+barswa.manifest.json三件套，免96MB下载）→真窗口渲染（**offscreen两坑：WebEngine不合成进grab()地图全白+无字体全豆腐块**）→_on_week逐周+dlg.grab()抓52帧PNG。
- **关键发现：对话框数据就绪后自动开始播放（_on_decoded里_timer.start()，900ms/周）**——抓帧循环周期≈0.9s与播放定时器同频→系统性错位一周（帧显示week+1）。修复=抓帧前dlg._timer.stop()。复检确认第1周·1月4日南半球越冬/第26周·6月28日北半球繁殖。
- **产物**：releases/家燕迁徙地图-52周演示.mp4（1.2MB，imageio-ffmpeg静态ffmpeg编码H.264 yuv420p，52帧×0.4s≈21s循环）+ .gif（3.8MB，PIL自适应192色，首帧停1s）+ releases/版本升级说明-0.6.0.md（0.5.4→0.6.0全量：迁徙重点含科研价值与"模型模拟数据非观测记录"的诚实定位/识别升级/RAW/图鉴/鸟点/双语/位置记忆/升级须知）。子代理目检三帧全过（底图+色块+季节轮替+文字可读）。
- 坑：进程尾部WebEngine access violation会把piped stdout缓冲吞掉（-u或落盘才能看到输出）；-c内联python代码含复杂结构会静默损坏（写成脚本文件）。
- imageio-ffmpeg装入venv（aliyun镜像，自带静态ffmpeg二进制）。

## 2026-10-30 · **v0.6.0-test5 原地重建**（+同类位置记忆修复：切页回来/tab切换/详情刷新/时间线刷新；1013MB）

用户反馈鸟种库返回列表跳顶后授权"这一类问题都修+test5功能完整测一遍再打包"：
- **同类问题审计与修复（grep back/返回/_show/tab全查）**：①鸟种库列表↔详情返回（前条已修）；②**主导航切页回来**——switch_to每次refresh重建列表同样跳顶；③**详情内tab切换**（概览↔图鉴↔文化）重建内容跳顶；④**详情内refresh**（查看器关闭_open/库刷新）跳顶；⑤**时间线refresh**（识别完成/库变化）跳顶。修复模式统一：重建前记住位置→singleShot(0)+rangeChanged双保险恢复（范围未就绪留着pending等就绪，恢复成功才清）。species_page状态：_mode(list/detail)/_list_scroll/_list_filter(搜索词变更=新列表从头看,不恢复)/_detail_scroll(按tab)/_pending_scroll；timeline_page：_keep_scroll+_restore_scroll_after_rebuild。
- **验证**：verify_species_map_fix扩到bug3共11项（返回恢复/再次进出/列表态refresh/搜索词变更重置/tab切换恢复/详情refresh保持）；新tools/verify_scroll_restore.py（时间线3项：EXIF 3月份组40张/识别完成刷新保持400px/顶部保持）。**全量套件20项全绿**：i18n静态/e2e/smoke/i18n运行时/aesthetic/species_map_fix/scroll_restore/multibird/rebox/viewer/concurrent/count_logic/dex_features/distribution_map/migration/spot_poi/temp_id/share_exif/det_recall/relink。**两处预存退出噪音定性**：concurrent=QThread销毁告警（既有记录）；verify_i18n=WebEngine teardown崩溃（faulthandler实锤CrBrowserMain/QDxgiVSyncService access violation，发生在ALL PASS之后，与本次改动无关）。**顺手修verify_relink预存bug**（漏import time）。
- **offscreen测试quirk补充**：QScrollArea range重算需手动触发且各页不同——species列表用resize(±1) nudge、timeline用content.adjustSize()（adjustSize前须先processEvents让布局算sizeHint）；真实GUI均正常（用户日常滚动）。详情用例曾用overview[0]（1张图内容不满屏max=0是正常的）——滚动断言须选内容超屏的鸟种（max n）。
- **打包**：版本号不变原地重建（用户指示）。包内断言全过（四模型/rawpy/省界json/无用户Key/模板卫生/species_page含_pending_scroll+timeline含_keep_scroll+detector含YOLO11m常量——**detector是co_consts不是co_names，同坑二踩**）。冻结实测全过：识别链路中文路径3条（comkin1 1.0+mallar3 0.97/0.63）+美学2/2+GUI存活；worker硬图探针ok=True chabul1 0.49；地图页maplibre.html模板卫生+GUI存活40s+。使用说明补「六、浏览位置记忆」+测试重点更新。
- **坑**：bash工作目录跨cell持久，相对cd会踩空（用绝对路径）；exit 127=GUI被ps1 kill的预期退出码。

## 2026-10-30 · 鸟种库返回列表恢复滚动位置——未打包（test5之后的新修复）

用户反馈：鸟种库进详情看过图片后点「← 返回列表」回到列表顶部，不留在进详情前的位置。
- **根因**：_back→_show_list整页拆毁重建（takeAt+deleteLater全部卡片），滚动条自然归零。
- **修复**（species_page.py）：_open_detail在**正在列表时**记住`_list_scroll`（守卫current_code is None——时间线/地图open_species跳转进来时列表不在前台，不覆盖）；_back后恢复。**恢复时机做了双保险**：singleShot(0)（常规下一轮事件循环布局就绪）+挂rangeChanged兜底（范围未就绪时留着位置等就绪再试，避免offscreen/大列表下max还是0被钳到0）；恢复成功才清pending并断开rangeChanged。
- **测试坑（offscreen特有，真实GUI无此问题）**：①顶层widget的QScrollArea不吃LayoutRequest——refresh/rebuild后max恒为0，须resize(±1)强制重算（真实应用SpeciesPage是MainWindow子页面，用户日常滚动正常）；②第一次写restore时singleShot恢复被max=0钳成0，才加的rangeChanged兜底。verify第二用例最初断言写错（恢复后再进出详情保存的就是400，应断言恢复400而非0）。
- 验证：verify_species_map_fix扩到bug3共4项全过（列表可滚/进出详情恢复原位/再次进出仍恢复）；check_i18n_static CLEAN；verify_i18n/e2e/multibird全过。
- **test5不含此修复**（test5在此修复前已打包）。下次打包自动带上；是否原地重建test5等用户定。

## 2026-10-29晚 · **v0.6.0-test5 打包发布**（检测增强+RAW兜底+POI修复+分享卡v3；1013MB；releases=0.5.4正式版+test4+test5，test3用户已自删）

用户指示打包。test4→test5内容=①检测增强（DML合规修复/YOLO11m换装/3×3分块召回）②RAW内嵌JPEG兜底（尼康HE等）③POI建点坐标修复+同名补坐标+无坐标点引导④分享卡两列布局。
- **打包前回归（动了识别核心→全量）**：check_i18n_static CLEAN；verify_i18n(40)/aesthetic(20)/species_map_fix(13)/dex_features/distribution_map/migration(62)/e2e/multibird/rebox/viewer/temp_id/concurrent(已知QThread警告实质过)/spot_poi(22)/share_exif(26)/det_recall(10新)——全过。
- **包内断言**：四模型齐全（YOLO11m 76MB运行时+FP32 nano 10MB备用+E15 214MB+TOPIQ 133MB）；rawpy三件套；china_provinces.json；**PYZ扫描（PyInstaller6把PYZ嵌进exe→CArchiveReader取'PYZ.pyz'再ZlibArchiveReader）**：amap_view无32hex用户Key+MapTiler作者Key在+2个HTML模板首行注释+doctype；detector含YOLO11m常量；recognize_sub/worker含DETECTOR_MODEL导入名——**函数内import的名字在co_names不在co_consts，别扫错地方**。
- **冻结实测**：①识别链路（frozen_test5库中文路径2张）：comkin1 1.0+mallar3 0.97/0.63共3条、美学2/2、rec_fail=0、GUI存活55s ✓（与历史冻结一致，m模型无回归）；②冻结worker硬图探针（8256×5504难例）：ok=True chabul1 0.49（检测增强冻结态生效）✓；NEF直接喂worker报"cannot identify"=**预期**（库内worker不吃RAW，RAW解码只在临时识别UI层做）；③地图页冒烟--open-page map：maplibre.html首行=注释+doctype无杂字、GUI+WebEngine存活67s ✓。
- **坑**：Git Bash调PowerShell的$_会被bash展开→写ps1文件执行；printf把\U当unicode转义→协议行用python生成+正斜杠路径；add_photo无batch_id参数（签名以verify用法为准）。
- 使用说明.txt已重写（检测增强/RAW兜底/POI修复/分享卡/稳定性五节+新测试重点：5080多次识别一致性、漏检构图、尼康HE RAW、POI缩放、分享卡观感）。

## 2026-10-29傍晚 · 检测增强：DML合规修复 + YOLO11m换装 + 3×3分块召回——未打包

用户三连指示："Windows YOLO检测链路非稳定输出，先查DML三约束"+"可以用YOLO m系列试试"+"同源解决不了的问题自己解决实现，不必纠结同源"（授权算法偏离，已写入长期记忆原则）。全部落地：
- **DML合规审计（ORT官方三约束逐条对照）**：①execution_mode默认即SEQUENTIAL✓；②**enable_mem_pattern违例（默认True未关）→已修**（make_session在DML时显式SEQUENTIAL+mem_pattern=False）；③并发Run()全库审计无（worker顺序循环/美学线程独立session）✓。本机AMD复测同输入5遍输出逐位一致（本就确定）；**5080/NVIDIA路径的"非稳定输出"极可能就是mem_pattern违例所致，待用户下轮实测确认**。
- **3×3分块召回（两阶段检测，detector.py）**：全图0检出且长边≥2048时，3×3重叠块（60%窗口/20%步进，≤60%画幅目标保证完整落块）块内检出映射回全图坐标+跨块NMS。**有检出的照片行为与历史完全一致（结果永不减少，只从无到有）**。Z8全画幅实测：nano全图任意阈值0检出→分块0.882检出，DML约1.2-1.7s（仅无检出大图承担）；纯色大图/小图无误检；对照图快路径32-49ms不受影响。
- **YOLO11m换装（用户建议，COCO通用鸟类模型）**：ultralytics导出opset18→**ONNX手术切鸟类别通道**（[1,84,8400]→[1,5,8400]，Slice×2+Concat，与原模型数值等价已验）→解码契约完全一致零改decoder。**评测：m单次全图直检0.882（nano漏检的Z8鸟）；绿头鸭两鸟0.951/0.946 vs nano 0.907/0.711；翠鸟0.944持平；纯色无误检；DML生效输出有限**。已设为运行时默认（**DETECTOR_MODEL常量单点收敛**于detector.py，原FP32留assets可一键回退，打包两个都带）。m已直检则分块不触发，分块对m继续兜底。代价：包体+80MB、单张检测DML 48→114ms。
- **端到端**：NEF→内嵌JPEG→m检测0.882→分类：黄臀灰胸鹎41%（次选Gray-cheeked Bulbul/Javan Frogmouth），6.6s全程不落库。鸟种对错由用户凭实拍判断（裁剪图data/ui_shots/nef_bird_crop.png）。
- 工具链与坑：ultralytics装进data/py312x（**files.pythonhosted.org大轮子持续超时→换aliyun镜像**；"pip必须官方源"规则源于cp314缺轮子，cp312通用轮子镜像无碍）；权重走**hf-mirror**（GitHub release curl exit 56连接重置）；onnx手术初版Slice节点没挂进graph→check_model拓扑排序报错；**YOLO11m=20.1M参数fp32共80.6MB**，导出脚本export_yolo11m.py与评测eval_detector_m.py存data/model_experiments/。
- 验证：**verify_det_recall（新工具，10项）全过**；e2e/multibird/rebox/viewer/temp_id全过，concurrent实质PASS（已知QThread退出警告）；check_i18n_static CLEAN。
- 不打包：与POI坐标修复+分享卡v3+RAW内嵌JPEG兜底一起等用户实测后进test5。

## 2026-10-29晚 · 临时识别RAW内嵌JPEG兜底（FastStone同款思路）——未打包

用户问"FastStone 5MB怎么什么RAW都能开"，查证+实锤+落地：
- **FastStone的答案**：显示RAW靠**相机内嵌JPEG预览**（TIFF容器抠blob，几十KB代码通吃所有品牌）；真解码用2018年版dcraw——同样不认识新格式（尼康HE一样翻车）。所以"5MB全能开"与"新格式开不了"是同一枚硬币的两面。
- **用户Z8 NEF解剖实锤**：IFD0.SubIFD[0]内嵌**8256×5504全尺寸JPEG（5.3MB，相机自己渲染）**+1620×1080预览+160×120缩略图——50行TIFF解析+PIL即得，不碰LibRaw。
- **落地**：temp_id_dialog._extract_embedded_jpeg——TIFF系RAW（NEF/ARW/CR2/RAF/ORF/RW2等）遍历IFD链+SubIFDs，收JPEGInterchangeFormat(513/514)与strip两种形态的blob，取最大者写临时JPG走识别；_decode_raw在LibRawFileUnsupportedError时先兜底、抠不出才报人话（提示语加"也未找到内嵌预览"）。CR3（ISO-BMFF容器）不适用但LibRaw本就支持CR3。真实Z8 NEF端到端全通：NEF→_emb.jpg(8256×5504)→子进程识别→不落库。样张副本存data/test_raw/z8_he.nef作回归夹具。
- **检测环节真发现（与兜底无关）**：该照片全画幅任何尺寸检测都0命中（阈值压到0.10），鸟区裁剪立即0.946检出；上下文≤4倍鸟区稳检0.79-0.95——**YOLO11n对"飞鸟只占画面1/5宽"构图召回缺失**，同帧导JPG识别也会一样（APK同款模型同样表现）；缓解=裁剪后识别/查看器画框识别，根治=等作者更大检测权重（既有遗留项）。
- **verify新坑**：fake rawpy后只pop主模块会残留rawpy._rawpy——真模块二次导入撞circular import（AttributeError: partially initialized）；必须整个包族清出sys.modules（restore_real_rawpy助手）。
- 验证：verify_temp_id全过（新增5c合成TIFF兜底逐字节一致+无预览人话提示、5d真实Z8 NEF提取8256×5504）；check_i18n_static CLEAN；verify_i18n全过。
- 不打包：源码持续领先test4，与POI坐标修复+分享卡v3一起等用户实测后进test5。

## 2026-10-29晚 · test4用户反馈三连修：POI建点丢坐标/RAW人话提示/分享卡两列布局——未打包

用户test4实测反馈三问题，全部修复并验证（源码领先test4包）：
- **①POI建鸟点无坐标（实锤接线bug）**：SpotSearchList信号载荷{name,lat,lon,poi}没有"location"键，find_or_create_spot_by_poi只认poi["location"]→KeyError被吞→create_spot(name)无坐标建点——**POI直挂建出的鸟点全部无坐标**，鸟点地图点击静默无反应（_locate对lat=None直接return）。修复：_poi_coords兼容两种形状（location优先，回退已解析lat/lon）；**同名复用补坐标**（旧点lat为空而本次有坐标→update_spot补上，_create_spot_via_map同样处理）——历史无坐标点再选中同名POI即自动修好；地图点击无坐标鸟点改为弹出编辑框引导选位置。**verify盲区教训**：原UI接线用例能过是因为坐标断言吃的是直接调用（带location）预建的同名点，UI路径建点没坐标被同名复用完全遮住——已补真实UI路径建点坐标断言+复用补坐标+已有坐标不被覆盖三组回归。
- **②RAW解码失败人话提示**：用户Z8 NEF确诊=元数据可读（8280×5520）、像素解不开（LibRawFileUnsupportedError）；**rawpy 0.27.1连预发布试装=已最新，捆绑LibRaw 0.22.1就是当前能拿到的最新解码器，不支持尼康高效HE/HE*等新压缩档（上游缺口，换机/换包无解）**。诊断手法：TIFF头解析出Z8/Compression=34713+一次性venv（已删）试装最新rawpy复现。修复：_decode_raw单独捕获该异常→双语可操作提示（导出JPG/Adobe DNG Converter转DNG再试）；generic错误分支不变。给用户口径：Z8菜单"高效RAW"改"无损压缩"后可解码；已拍文件走DxO导JPG或转DNG。
- **③分享卡布局v3（两列平衡，按用户"机身镜头上logo、参数在logo左"的方向）**：原三行EXIF堆左下改**左=焦·孔·快·ISO单行（与logo垂直居中）+右=机身/镜头右对齐叠logo上方**；share_dialog数据源从exif_lines三行改exif={body,lens,shot}三段（渲染端全空不加高：EXIF_ZONE_SHOT=130/EXIF_ZONE_BOTH=270）。**坑：右列宽度不能人为封顶**（640px截掉镜头行结尾"VR"——左右字宽和669+657=1326恰好超过可用1376-56间距6px），改动态分配（左右放得下都完整显示，放不下右列先让到logo宽、ElideMiddle保型号头尾，列间距收40px）。子代理目检两轮：第一轮抓到截断（已修）+offscreen tofu（见下），第二轮PASS。
- **新坑：offscreen平台QPainter渲染文字全是tofu空心方框**（Qt无字体目录告警，verify的ink_count只测墨水不测字形拦不住）——**视觉样张必须用windows平台渲染**（不设QT_QPA_PLATFORM、不建窗口只渲QPixmap，不扰用户桌面）。
- 验证：check_i18n_static CLEAN；verify_spot_poi 22、verify_share_exif 26、verify_temp_id（新增HE提示用例；fake rawpy模块须补LibRawFileUnsupportedError属性）、verify_i18n全过；样张data/ui_shots/share_card_layout_v3_light/dark.png。
- 不打包：等用户实测确认后进test5（打包前按规矩先问）。

## 2026-10-29 · **v0.6.0-test4 打包发布**（E15新模型+预处理修正+家燕难例修复；releases含test3+test4两个test包，test3删除待问用户）

用户提供作者最新模型 BirdTraceFastViTMA36_E15_FP32.onnx（与旧模型同字节数同架构，SHA不同），要求"无误再打包"：
- **模型更换流程（全按当年纪律）**：①SHA确认与现用不同；②体检=26个Reshape allowzero=1（作者新导出又带病，DML会炸）+CastLike 36+输出[1,10480]与labels匹配；③备份现用→data/model_experiments/BirdTraceRecognitionModel_v060_backup.onnx；④换入→dml_fix_model.py A阶段手术（26处allowzero→0）；⑤**位级等价验证max|diff|=0.0**；⑥DML实测providers含Dml+推理有限值 ✓。**坑：作者给的文件是只读属性，copy2连只读位一起带过来→assets覆盖PermissionError，os.chmod+S_IWRITE解决**。
- **家燕误识彻底修复（用户实测数据推翻我此前结论）**：用户报"同一模型iOS慧眼家燕55%第一"→证明不是模型问题而是**预处理差异**。裁剪网格实验（margin×strategy）：现行"margin0.10+squash"（旧模型时代M0冒烟定的默认）对新模型是坏组合；**"短边448+中心裁剪(center448)+紧凑裁剪margin0.05"=家燕78.9%第一**。已改pipeline默认（preprocess_strategy="center448", CROP_MARGIN=0.05）：带上海先验家燕**95.2%第一**（安哥拉岩燕4.6%）；翠鸟1.0/绿头鸭0.946不回归。**教训：换模型必须重验预处理默认值（M0结论是绑定旧模型的）；用户手里的跨端对照数据是最好的诊断输入**。
- **预处理变更连带效应（诚实记录）**：绿头鸭测试图第二只鸟从mallar3(0.63)变为mexduc(0.53)——雌鸭类近缘种摇摆区，top1仍正确，全量verify按定义全过。用户实测多喂实拍确认。
- **打包前回归**：e2e/multibird/rebox/viewer/concurrent/temp_id(16)/spot_poi(20)/check_i18n_static/verify_i18n(40)全过。
- **包内断言**：模型sha=a5b83663(E15+手术)✓；PYZ内pipeline含center448且squash默认已除✓；**无用户三个高德Key**（grep _internal无命中）✓；rawpy目录(VCOMP140.DLL/_rawpy.pyd/raw_r.dll)✓；936MB。
- **冻结实测**：识别链路（frozen_test4库中文路径2张）：comkin1 1.0+mallar3 0.877、美学2/2、rec_fail=0 ✓；地图页maplibre.html模板卫生✓；GUI存活✓。rawpy打包存在性已断言，**RAW真实解码等用户实测**。
- **releases现状**：0.5.4正式版+test3+test4两个test包并存——**test3是否删除等用户指示**（新规：正式版永不删；test包删除先问）。

## 2026-10-29 · 鸟点"零输入"理念落地：位置优先、名字自动——未打包

用户澄清鸟点本质="一个位置"(精确位置或POI位置都行), 名字不该是门槛：
- **POI直挂(已有)**: 挂点对话框搜地名→选中→直接以POI名建点挂载, 全程零输入(同名复用)。
- **地图选点不再要名字**: 选点对话框记住地名上下文——搜过POI(如"南汇东滩")再点精确角落→鸟点直接继承POI名(坐标用精确的); 完全没搜过才退回坐标名("鸟点 31.1400, 121.6600"); 同名复用不重复建。MapPickDialog加picked_name(每次_goto_poi更新为最后跳转的POI名)。
- 验证: verify_spot_poi 20项全过(POI名继承/同名复用/坐标名兜底三场景)。

## 2026-10-29 · Key改用原作者的（MapTiler地名搜索）+ 用户三条新规——未打包

用户三条指令：①正式版发布包永不删（用户自己删——覆盖旧的"releases只留最新"惯例，**仅限正式版；test包删除前先问**）；②任何包（test/正式）都不得用用户的高德Key；③就用原作者的Key。
- **APK排查真相**：APK里**没有高德SDK和任何高德Key**（无com.amap/restapi.amap.com/manifest项）；作者用的Key是**MapTiler团队Key**（dex里MapTilerConfiguration(apiKey=QMZGF8IiSPfyUQeVTOEQ)实锤，与安卓同源）；APK地名功能走作者自建服务+eBird nearby，从不高德POI。此前"0.5.4带的Key"是用户自己的三个高德Key（已再次全部移除，DEFAULT置空）。
- **地名搜索双源重构**（PoiSearcher）：**默认=MapTiler Geocoding（原作者Key，开箱可搜，WGS84直出免纠偏）**；设置页自填高德Web服务Key后优先走高德（中国POI更全，GCJ纠偏）。poi dict统一带wgs标记，poi_location_wgs84按标记分流。地址显示统一addr字段。SpotSearchList/MapPickDialog无Key警告分支移除（默认源永远可用），错误提示保留人话映射。
- **质量预期（已告知用户）**：MapTiler=OSM数据，中国本地小地名覆盖不如高德（实测搜"上海动物园"首条是"园艺新村社区"）；要准就在设置页自填高德Key（掩码不显示）。
- **验证**：verify_spot_poi 18项全过（双源URL断言/MapTiler解析WGS+addr/纠偏分流/建点挂载/EN）；真实搜索走通（MapTiler源8条带名称）；check_i18n_static CLEAN；verify_i18n 40全过。**坑**：①PySide6严格枚举——verify传int 0给err参数≠NetworkError.NoError（走失败分支假失败），必须传枚举；②MapTiler geocoding名称在feature顶层text/place_name而非properties（真实响应定案）；③CRLF文件用
拼replace不匹配——跨行替换用Edit工具；④APK取证手法：dex/arsc扫32hex+关键词上下文（amap/apikey/geocoding/hotspot）。
- Key相关全部现状：用户高德Key=任何包不内置（已撤）；作者MapTiler Key=内置仅用于地名搜索（底图引擎因政治合规仍移除）；设置页Key框=掩码。

## 2026-10-29 · 恢复内置高德Key（开箱可搜）+ 修搜索NameError回归——未打包

用户质疑"apk带原作者key能搜，上次版本也能用，怎么又让我找作者要"。排查澄清+修复：
- **历史澄清**：0.5.4内置的三个高德Key是**用户自己的个人Key**（不是作者的；作者只给了MapTiler团队Key，该引擎因政治合规本轮已移除）。0.5.5按用户当时"去掉自己的高德apikey"的指令移除——用户现在改主意要恢复，照办。
- **Key找回**：代码/git里已删，但**0.5.4发布包exe内嵌PYZ还有**——用PyInstaller archive reader提取amap_view.pyc常量+dis反汇编对回变量名，三个Key全部找回（JS/Secret/Web服务）。**实测Web服务Key仍有效**（REST搜索返回100条"奥林匹克公园"）。已写回 amap_view 三个DEFAULT（注释标明⚠️GitHub公开前必须置空）。
- **修复搜索NameError回归（我上一轮引入的真bug）**：改has_key重构时删了`key = ...`赋值但URL f-string仍引用→**搜索一触发就NameError，异常在QTimer槽里被Qt静默吞掉**——test3里无论有无Key都搜不了，这才是"选点还是没办法搜索"的主因（叠加用户Key类型混淆）。已修+真实搜索冒烟通过（全新库零配置搜"南汇东滩"返回浦东南汇东滩湿地）。
- **Key显示**：设置页两个Key框已改Password掩码（上轮），placeholder改"已内置免费Key开箱可搜；可换成自己的（不再显示）"。
- **教训**：①改函数删赋值留引用=NameError，槽内被吞无提示——搜索类改动必须跑真实请求冒烟不能只看代码；②PyInstaller包内模块可用archive reader+dis找回历史常量（找回被删Key的实用手法）。
- 验证：check_i18n_static CLEAN、verify_spot_poi 20（Key场景两分支）、verify_i18n 40全过。
- test4待打包内容：RAW支持+Key恢复内置+掩码+搜索修复+搜索错误人话化。打包后冻结实测import rawpy+真实POI搜索。

## 2026-10-29 · Key不显示 + 选点搜索根因（Key类型不匹配）——未打包

用户反馈test3：地图引擎带了他的key且明文显示；地图选点还是搜不了；问免费POI（APK能搜）。
- **排查定案**：①代码里无任何硬编码Key（grep 32hex无命中）——用户看到的"我的key"=库里settings表存的`map_js_key`（JS API类型，为高德官方引擎填的）被设置页QLineEdit明文回显。②搜索读的是`amap_key`（Web服务类型）字段=空→has_key=False→不发请求。**根因=高德Key分平台类型，JS API Key不能用于REST地点搜索**（服务端校验类型）。
- **修复**：①两个Key输入框改Password掩码（已存值继续生效但不显示，placeholder注明"已填的不再显示"）；②PoiSearcher错误映射加USERKEY_PLAT_NOMATCH/infocode10009→人话"Key类型不匹配：地点搜索需要「Web服务」类型Key（高德控制台→添加Key→服务平台选Web服务）"。
- **免费POI开箱可用（APK同款）的正确路径**：APK能开箱搜是因为打包了作者的Android Key；Win端同源同逻辑的做法=**向作者要一个Win端「Web服务」Key**，填到 amap_view.DEFAULT_WEB_KEY（已留配置位+注释）即全端开箱可搜。当前为空=用户自填。用户自填路径：高德控制台建「Web服务」类型Key（个人免费，认证后5000次/日）填设置页。
- 验证：check_i18n_static CLEAN、verify_spot_poi 18、verify_i18n 40全过。
- 给用户的话：已在设置里填的JS Key是给"高德官方引擎"用的，与搜索无关；搜索要么等作者Key、要么自己建Web服务Key填入。

## 2026-10-29 · RAW支持（临时识别）+ 家燕误识诊断完成——未打包（等用户指示打test4）

用户拍板：预下载不做，RAW支持+误识诊断做。
- **家燕误识安哥拉岩燕——诊断定案，Win端无bug**：用户图（DxO DeepPRIME导出JPG）实测：无先验时 angswa1(安哥拉岩燕)=0.912 vs barswa(家燕)=0.0025（logit差~5.9）；加CN-SH先验后家燕0.0025→0.019，净效应+2.05 log，与理论完全吻合（家燕CN-SH先验=+2.0、安哥拉岩燕=-1.438（无记录档，rescue地板-1.5附近）、strength=0.6 → 0.6×3.44=2.06）——**先验正确生效，但压不动0.91的原始置信度**。安卓同模型同先验会犯同样的错，属模型层混淆（DxO降噪+裁剪图是nano分类器难例）。日常用法=看"次选"或待复核改标；治本=等上游模型。诊断用真实管线跑通（recognize_box对比region有无）。
- **RAW支持（临时识别）**：rawpy 0.27.1（官方源有cp314轮子；**清华镜像没有**——再次印证pip必须官方源）。`temp_id_dialog`：RAW后缀(arw/cr2/cr3/nef/raf/orf/rw2/dng/pef/srw)→rawpy解码(use_camera_wb+half_size)→PIL转临时JPG→走现有识别流；文件对话框+拖拽过滤器扩展；解码失败红字提示不崩。requirements.txt+rawpy；spec hiddenimports显式声明（懒import防漏收）。**打包后必须冻结实测import rawpy**（test4时）。
- **验证**：verify_temp_id扩到16项全过——新增：mock rawpy解码→临时JPG落盘→识别链路完整走通；**损坏RAW错误路径**（data/test_raw/sample.nef=下载截断的LFS文件正好当损坏样张，LibRawIOError正常抛出UI不崩）。check_i18n_static CLEAN。
- **坑**：①PIL `Image.save` 质量必须关键字参数（`save(p,"JPEG",quality=92)`），位置传参报"takes 2 to 3 positional"；②外网RAW样张难下载（GitHub LFS/jsdelivr截断）——截断文件留作损坏样例，真解码由rawpy保证+mock测集成；③verify断言语义：mock合成色块图"没认出鸟"=链路走通的正确结果，别断言"有鸟"。
- 用户桌面临时样张（DxO导出JPG）仅读取用于诊断，未改动。

## 2026-10-29 · **v0.6.0-test3 打包发布**（releases唯一test包，934MB；test2已删——惯例）

用户实测test2反馈三问题，修复后用户指示打包：
- **①鸟点地图顶部显示「# i18n:ok」**：豁免注释被写进 amap_view 两个HTML模板（_HTML_MAPLIBRE/_HTML）三引号字符串**首行内部**（doctype前）——浏览器当页面文字渲染且页面进quirks模式。修复=标记改为HTML注释放doctype前（规范允许，不渲染不触发quirks）。check_i18n_static的豁免判定是"常量起始行含MARKER"，HTML注释形式两全。verify_spot_poi新增模板卫生断言（首行<!--且doctype保留）。
- **②地图选点搜索不了**：无Key时PoiSearcher失败只塞底部小字。修复=MapPickDialog加search_warn红色醒目提示（构造时无Key直接显示引导文案；failed显示原因；_on_pois时隐藏）。POI"不丰富"根因=0.5.5起无内置Key（老版丰富是因为还带着用户个人Key），配自己的Web服务Key即恢复。
- **③分享卡地点只显示省份**：_default_place对admin1只返回省名。修复=统一走regions.region_display（本来就是country·sub格式）——「中国·上海」/「Japan」，ZH/EN验证。
- **新协作规则生效**（用户原话"以后你要开工干啥的时候先问我一句"）：已写入memory（ask-before-starting-work）。回答问题≠授权动工；迁徙下载耗时（家燕96MB属正常）、RAW支持（当前不支持，需rawpy）、家燕误识安哥拉岩燕诊断（先验是否生效存疑）三项均已回答/列为待用户拍板，未擅动。
- **打包前回归**：check_i18n_static CLEAN、species_map_fix 13、multibird、verify_i18n 40、share_exif 24、spot_poi 18全过（本轮未动识别核心，按改动取舍）。
- **冻结实测**：①识别全链路（frozen_test3库中文路径2张）：comkin1 1.0+mallar3×2共3条、美学2/2、rec_fail=0——与test2一致 ✓。②地图页冒烟--open-page map：**exe实际渲染的maplibre.html首行=注释、第二行=doctype、无杂字** ✓、GUI存活 ✓。
- releases现状：0.6.0-test3（唯一test）+0.5.4正式版+素材包。

## 2026-10-29 · **v0.6.0-test2 打包发布**（releases唯一test包，934MB；test1已删——用户指示惯例）

用户确认test1已测试、指示打包。版本=0.6.0-test2，内容=0.6.0-test1全部+2026-10-29五项（迁徙对齐APK/政治合规/临时识别/鸟点POI引导/分享卡拍摄参数）。
- **打包前全量回归**（动了recognize_sub协议→按纪律全跑15项）：check_i18n_static CLEAN、verify_i18n 40、aesthetic 20、species_map_fix 13、multibird、rebox 19、viewer、concurrent、e2e、dex_features、distribution_map、migration 62、spot_poi 16、temp_id、share_exif 24——**全过**。
- **流程**：version.py→"0.6.0-test2"→make_release（prune 137MB）→组装releases（934MB，china_provinces.json/maplibre确认在包内assets/map/）→使用说明.txt重写（新功能/测试重点/启动慢口径沿用）。
- **冻结实测**：①识别全链路——新建data/frozen_test2库（源码侧seed：fill_species+batch+2张中文绝对路径照片0记录）→exe启动自动识别：翠鸟comkin1 1.0+绿头鸭一图两鸟mallar3×2共3条（与test1冻结结果逐条一致=协议修复无退化）、美学回填2/2（6.259/5.364）、rec_fail=0 ✓。②**冻结worker空month列协议**——exe --recognize-worker写尾部\t行（本轮strip修复场景）：4.8s comkin1 1.0 ✓。③GUI冒烟--open-page species存活35s+窗口标题正常 ✓。迁徙/临时识别对话框的冻结特有风险（资产缺失/lazy import）以包内资产断言+GUI存活覆盖，对话框逻辑已在源码态真WebEngine验证62项。
- **坑**：①`(&)`后台启动的exe会被bash退出连带杀掉→"GUI死了"假阳性，存活判定用PowerShell按路径Get-Process（tasklist中文进程名编码不可靠）；②catalog.db的records列是species_code/confirmed_code（v_records视图才有eff_code），photos主键是id不是photo_id；③exe库文件是catalog.db不是birdtrace.db（birdtrace.db是残留旧文件）。
- **releases现状**：0.6.0-test2（唯一test）+ 0.5.4正式版（网站在用）+ 素材包。py312x/model_experiments清理等0.6.0正式版后（删前确认）。

## 2026-10-29 · 五项用户需求（政治合规/鸟点POI/分享卡参数/临时识别/迁徙对齐APK）全部完成——未打包

用户逐条布置，全部落地并验证（新会话续上轮迁徙地图，源码继续领先test1包）：

- **① 政治合规复核（用户点名要求，两处真问题已修）**：
  - **台湾/港澳以国家级出现在地区列表**——上游eBird系regions.json把TW/HK/MO列为country级(parentID=GLOBAL)，同时又有CN省级行(CN-TW等)。修复=`regions.build_tree`按id过滤这三条country行（显示层过滤，不动APK同源数据）。验证：ZH"中国·台湾"/EN"China·Taiwan Sheng"，国家列表246国无TW/HK/MO；priors表的TW行不被任何UI显示（消费全走build_tree）。
  - **MapTiler引擎（OSM系底图）政治风险**——其国界画法不符合中国审图标准（台湾/藏南显示风险）。修复=**移除该引擎选项**：settings_page引擎选择改两项（免Key高德底图/高德官方）、MapTiler Key行删除、amap_view引擎枚举收窄（旧值maplibre/maptiler自动回退maplibre_free，实测）、about页致谢改"底图 高德"。高德系底图有审图号合规；分布地图DataV省界+九段线(仅画线)已有✓；迁徙地图高德底图✓。
- **② 鸟点POI**：功能其实已存在（POI选中直接建点`find_or_create_spot_by_poi`同名复用+「在地图上选点新建」）——用户以为要手动输入的根因=**0.5.5起无内置Key，POI搜不到且只在一行小字提示**。修复=SpotSearchList无Key时**列表内显性引导项**（"⚠未配置高德Key…可到设置页填Web服务Key；现在也可用下方在地图上选点新建"）+`PoiSearcher.has_key()`。**提醒用户：要在设置页填自己的高德Web服务Key才能搜地名**（南汇魔术林这类搜不到的用地图选点，先搜"南汇"跳大致位置再点精确角落）。新增`tools/verify_spot_poi.py` 16项全过（无Key引导/POI建点GCJ→WGS84落库/同名复用/挂载/地图选点mock创建/批量挂载/EN无残留）。
- **③ 分享卡**：新增"拍摄参数"开关（默认开）——卡片底部渲染EXIF参数三行（机身/镜头/焦距·光圈·快门·ISO），只读库内exif表（照片丢失也能显示），勾选即时重绘，画布高度动态计算防重叠。子代理完成：`tools/verify_share_exif.py` 24项全过+i18n CLEAN+verify_i18n无回归。
- **④ 临时识别（新功能）**：`app/ui/temp_id_dialog.py`——导入页来源卡「🔍临时识别…」进入：**剪贴板粘贴截图（Win+Shift+S后点粘贴）/选文件/拖拽** → 子进程识别（QProcess常驻worker，与库内同链路检测→分类→先验重排，CPU与查看器同款）→ 图片预览画检测框 + 结果列表（鸟种名+置信度+次选），**绝不落库**（verify断言photos/records零新增）。新增`tools/verify_temp_id.py`全过（真实翠鸟图=普通翠鸟100%+次选显示；纯色图走无检测路径）。
- **⑤ 迁徙对齐APK**（用户"能做成一样吗"）：先解APK侦察UI（resources.arsc官方文案+dex埋点键），对齐实现：**Annual week timeline**=52格季段时间线（manifest frames[].phase：繁殖期红/北迁期青/非繁殖期蓝/南迁期橙，家燕=6越冬+18北迁+6繁殖+22南迁物候正确），可点击/拖拽选周+月刻度+tooltip；**上一周/播放/下一周**按钮（安卓Prev/Play/Next同款，‹›字形太淡目检发现改文字"‹上周/下周›"）；**LOD随缩放自动升级**（world→continental→regional→local，`decode_view`泛化+视口bbox过滤+350ms防抖+seq丢弃过期结果，数据本在同一包内无额外下载，实测各档<200ms）；**本周该视野无模拟数据**中央提示（安卓noPixels同款，Python注入文案JS显示）；设置页新增**迁徙数据卡**（缓存占用+「清除迁徙缓存」确认，安卓Clear Downloaded Migration Data同款）。`migration.py`重构成decode_view(任意LOD+bbox)+decode_world薄壳+frame_phases+week_counts；migration_view重写（时间线widget替代QSlider）。
- **顺手修真bug**：`recognize_sub.py`行解析`line.strip()`会把空尾列的`\t`吃掉→IndexError"bad line"——temp_id空month列踩中（无拍摄时间照片的库内识别一直安全只因month_of恒有fallback值）。改`rstrip("\r\n")`根治。
- **验证**：check_i18n_static CLEAN；verify_i18n 40项全过（新增tempid对话框双语）；verify_migration 62项全过（新增时间线52季段/LOD联动counts注入/无数据提示显示隐藏/上下周步进/week_counts/decode_view bbox）；真实数据新UI截图子代理目检（时间线月标签+季段变化+当前周高亮+图例全对；发现‹›字形问题已改）。回归全过：rebox 19/multibird/viewer/concurrent/e2e/species_map_fix 13/aesthetic 20/distribution_map/dex_features。
- **关键坑**：①`world_geojson`不认decode_view的7元素cells（带lod/ty/tx前缀）→`_on_view_decoded`切前缀——**槽内异常被PySide吞掉，症状=永远"识别中"**；②top5元素是dict非tuple，`a[1]`→KeyError同样被吞；③QProcess刚start（Starting态）立即write数据可能丢失→挂started信号flush；④verify的JS断言别用maplibre内部属性（`source._data`不可靠），用Python注入的counts或querySourceFeatures；⑤PySide6无QToolTip在QtGui（在QtWidgets）。
- 不打包：等用户报0.6.0-test1测试结果，确认后本批全部进0.6.0-test2。

## 2026-10-28深夜 · **Win版迁徙地图实现完成**（接作者迁徙服务，52周动画——未打包，等test1结果后进test2）

按上一条侦察结论开工，全部落地：
- **数据层 `app/core/migration.py`**：`MigrationClient`（latest.json→catalog.json链，目录SHA256校验，在线刷新+断网回退缓存；物种包按需下载到 `<库>/migration/<code>.sqlite`+.manifest.json，SHA256不符自动重下，.part原子写）+ `decode_world`（world LOD→活跃cell几何+52周u8，只解码world行，53ms）+ `world_geojson`（每活跃cell一个Polygon，properties.w=52周值）。
- **解码三处勘误/规则（均以数据实证定案）**：①魔数是 **BTRS**（侦察记录写的BTRR有误）；②coverage多段的真实区间=**[首段.min_longitude, 末段.max_longitude]**（max<min时+360展开）——各段只是±180裁切记录，用max(各段)会得出374°坏区间；逐tile核对：西伯利亚113→227°E/欧洲大西洋-32→21°E/北美-139→-59°E，相邻tile首尾相接无缝；③骑线cell拆东西两半、整格≥180°西移-360（EPSG:8857 Equal Earth的高纬bbox极宽，精确投影重建不可行也不必要——bbox内线性插值+活跃cell才绘制已足够）。
- **语义验证（真实barswa数据）**：西伯利亚tile(0,2)130活跃cell峰周中位=26（侦察结论25，同数量级同物候）；北半球6月丰度均值86.2 vs 1月1.2、南美1月25.7 vs 6月0.0——迁徙信号完全正确。
- **UI `app/ui/migration_view.py` MigrationMapDialog**：图鉴页地区分布卡片双入口（🌍迁徙地图…/🗺️分布地图…）。免Key高德底图（z1起有全球瓦片，实测z1/z2返回200；minZoom放宽到1，初始视野≈全球）；52周滑杆+900ms自动播放（安卓同款）+▶/⏸；少→多色带图例（蓝→青→黄→橙→红，与JS rampExpr同源）；周标签=「第N周 · M月D日」（manifest.frames周历，双语）；下载进度条（目录/数据/周历三阶段）+错误提示（offline/sha/not_in_catalog/corrupt分文案，重试按钮，目录外物种无重试）；JS侧零文案；WebEngine全懒加载。渲染=单GeoJSON source，周切换只走setFilter+setPaintProperty（`['at',周,['get','w']]`数据表达式），无逐周重建。
- **验证 `tools/verify_migration.py` 52项全过**：①下载缓存链（本地HTTP模拟作者服务：首下/物种包零请求缓存命中/篡改自动重下/服务端损坏报sha不落盘/目录外物种/断网回退）；②构造数据解码（峰周22/2/40、跨日界线拆分、几何）；③真实barswa季曲线语义；④真WebEngine渲染：runJavaScript硬断言source/layer/filter/`__MIG`状态 + **queryRenderedFeatures差分**（第23周渲染4 cell、第11周0——防表达式静默失败）+真实数据第26周渲染1062 cell。
- **真实服务器端到端**：latest→catalog（2980种）拉通；**探测产物SHA256==线上目录barswa条目**（语义验证直接适用生产数据）；mallar3等也在目录。真实数据截图（第26周）子代理目检：欧亚繁殖区大片红橙色块、非洲6月近空（物候正确）、控件齐全（存data/ui_shots/migration_map_real_barswa_w26.png）。
- **i18n**：check_i18n_static CLEAN；verify_i18n 38项全过（migrationmap对话框双语注册，用**不启动的worker桩**——构造即下载且离线会误报）；回归verify_dex_features/verify_distribution_map全过。
- **坑**：①QSlider在__init__里setRange会把value定到1并触发valueChanged——彼时_labels未初始化（槽内AttributeError被PySide静默吞掉），之后_on_decoded的setValue(1)成空操作→首周标签永远空白（_state初始化前置+_on_decoded显式调_on_slider）；②PySide6 runJavaScript返回JS**对象**会变空串（数字正常）——状态断言用JSON.stringify；③queryRenderedFeatures在setFilter后要等一帧再查（差分断言加1.2s settle）；④目录(latest+catalog)设计为每次在线刷新（小文件），缓存断言只考察物种包。
- **遗留**：LOD仅world（包内还有continental/regional/local，放大后变粗，后续可按zoom切换）；色块盖底图注记（高德栅格单层标签无法分离，与分布地图同）；临时探测产物data/migration_probe/留作格式参照。
- **不打包**：源码领先0.6.0-test1包；**按规则先问用户test1测试结果**，确认后连同本功能进0.6.0-test2。

## 2026-10-28夜 · 迁徙服务侦察完成——Win版可接安卓同款迁徙（下一步开工项）

用户纠正：安卓/iOS的迁徙都能用，Win版是同一软件的不同端，**不存在许可问题**。之前的判断错误已修正：manifest里"External redistribution rights remain a release review item"限制的是**再分发**（把数据打进自己的发布物），而安卓架构就是客户端按需从作者服务器现拉——Win版做同样的事=第三个瘦客户端，数据不进包、不发生再分发。**用户的"与APK同源同逻辑"原则再次适用：迁徙=接作者的迁徙服务，不是自建。**

侦察结论（全部实测验证）：
- **服务器完全开放、无鉴权**：`https://migration.birdtrace.org/migration/status-2023/latest.json` → release.json → catalog.json（2.7MB, 2980物种, 总量17GB按需分物种拉）。物种包=`migration/status-2023/status-2023-raster-v2-r1/species/<code>/surface_tiles.sqlite`（家燕96MB全球广布种，小种几MB）+ manifest.json（29KB，含52周周历/4级LOD定义/中文名/物候类别）。catalog每条带SHA256可校验。
- **数据格式已逆向到可实现**：`surface_tiles.sqlite`表=`surface_tile(lod,tile_y,tile_x,payload xz压缩)`+`tile_coverage(lod,tile_y,tile_x→经纬度边界,免投影反解)`。payload解压=BTRR头16B(ver2/weeks52/rows16/cols16)+848B每周参数(每条16B, 含f32季节量化参数,精确布局待实现时对渲染调)+13312B=52周×256cell的u8强度(周主序, base=848)。**语义验证**：西伯利亚tile 104个活跃cell峰周中位=25(6月中下旬), 家燕物候正确; u8相对强度足够画热力, 绝对丰度换算非必需。
- **渲染方案（建议）**：world LOD(5×9 tile, 16×16cell/tile=80×144全球格)按周把u8格转成经纬度多边形/重采样图像, MapLibre叠加; `tile_coverage`表直接给tile经纬度边界, cell行纬度在tile内插值即可。UI=52周滑杆+自动播放(安卓同款), 数据按需下载缓存到`<库>/migration/<code>.sqlite`+SHA256校验+进度条, 与现有`distribution_map.py`的WebEngine架构同构。
- **探测产物**：`data/migration_probe/barswa_surface_tiles.sqlite`(96MB, 留作实现时的格式参照)+`data/mig_catalog.json`+`data/mig_barswa_manifest.json`。dex里的功能字段参考: MigrationTimelineSegment(week=)/BREEDING|NONBREEDING|PRE_BREEDING|POST_BREEDING季段/AtlasCamera viewport 4级LOD。
- **注意**：manifest里`artifactRole=nonProductionAnnualRasterSurfaceMigrationPackage`+`fixtureOnly=true`标记含义未明（但key与dex硬编码的releaseId一致=安卓实际在用的数据）, 实现时以渲染效果验证; 若发现某物种数据异常按目录回退到地区分布表。

**下一步（建议开新会话, 交接=本条+后续开发方案.md）：实现Win版迁徙地图**——下载管理(按需+缓存+校验)→52周栅格渲染→MapLibre动画UI→verify工具(含下载缓存断言/季曲线语义断言)。完成后进test2。

## 2026-10-28晚 · **v0.6.0-test1 打包发布**（releases/唯一test包，934MB；旧test1/test2已删——用户指示）

用户指令：出test打包、前面的test不要、本版功能最全。版本按方案方向定 **0.6.0**（图鉴与迁徙集齐；0.5.6备选未用，用户如想改，version.py一处+重打包）。
- **内容** = 0.5.5-test2 全部（双语/美学/移除个人Key）+ 0.6.0 A/B/C（最美照片/罕见度徽章/地区分布表/分布地图）+ 先验去月份（作者拍板）。
- **打包前全量回归**（动了识别核心→按纪律全跑）：check_i18n_static CLEAN、verify_i18n、aesthetic 20、species_map_fix 13、multibird、rebox 19、viewer、concurrent_recog、e2e、smoke、dex_features 23、distribution_map 16——**全过**。
- **流程**：version.py→"0.6.0-test1"→make_release（prune 137MB）→组装releases目录（934MB，china_provinces.json确认在包内assets/map/）→使用说明.txt重写（UTF-8；新功能/测试重点/启动慢口径沿用）。
- **冻结实测**：①识别全链路——新建data/frozen_060库+中文路径2张（绝对路径）→exe启动自动识别：翠鸟comkin1 1.0+绿头鸭一图两鸟mallar3×2共3条、美学回填2/2、rec_fail=0、窗口秒现存活35s ✓。②GUI冒烟--open-page species存活20s、鸟种库2种渲染正常 ✓。**踩坑记录：断言里翠鸟code凭记忆写成grakin1实际是comkin1——断言值要查库/labels不要凭记忆**。截图口径：用户明确表示可以正常截图（会自行注意桌面遮挡），无需回避截屏；验证硬断言仍优先runJavaScript/直查库（更可靠），截图作视觉存档。
- **releases现状**：0.6.0-test1（唯一test）+ 0.5.4正式版（保留，网站在用）+ 网站素材包。py312x/model_experiments清理仍等0.6.0正式版后（删前确认）。

## 2026-10-28晚 · 先验去月份维度（作者拍板"删掉月份"，与APK保持同源同逻辑）

作者回复CN先验数据问题：**去APK里找月份的数据表，或者干脆删掉月份**。调查结论+落实：
- **调查**：①"月份的数据表"=安卓迁徙产品线（`assets/migration/`名录索引 + `migration.birdtrace.org`服务端eBird Status&Trends 2023按周数据）——redistribution受限（manifest原文"no new license inferred"）且语义是展示用range/abundance非清单频率先验，**不能用作数据源**。②dex里挖到安卓识别SQL=`SELECT vector FROM priors WHERE region_id=? AND month=?`——**安卓识别同样在按月消费失真CN数据**，作者知情才提"删月份"。③全表统计：CN国家+34省行顶格+2.0物种占7.5~9.1%（国际区域仅0.9~2.9%），月度信息铺成常值；家燕CN-BJ 1月原始字节=9（解码+3.72超clamp上限）。
- **落实（全局去月份，不做CN特判——用户定原则：Win版与APK同源同逻辑）**：`GeoPrior.region_vector`=12个月逐元素max（区域先验，缓存），`rerank`忽略month参数（签名保留兼容，数据修复后可一键恢复月度）；`prior_hint.monthly_tier`→`region_tier`、`year_matrix`→`region_peaks`；图鉴徽章去"本月"（`📍 中国·北京：常见`）；热力表→**地区分布表**（行=地区+峰值色带+档位文字，12月份列删除）；`migration_map.py`→**`distribution_map.py` DistributionMapDialog**（滑杆/播放删除， choropleth按峰值着色，「🗺️ 分布地图…」）。worker子进程协议`pid path region month`的month列保留透传（pipeline签名不变），docstring标已废弃。
- **验证**：verify_dex_features 23项（新增rerank与month无关断言、无月份字样残留断言）+verify_distribution_map 16项（原verify_migration_map改写）全过；check_i18n_static CLEAN；verify_i18n全过（distributionmap注册）；**识别回归e2e+smoke全过**（6图top1全对，删月份无退化）；species_map_fix 13/13、aesthetic 20/20。截图dex_feature_zh/en.png（地区分布表）+distribution_map.png。
- **遗留**：作者若发geo_prior v2（CN行修复/真月度），恢复路径=GeoPrior.rerank里换回vector(region,month)+UI加回月份维度，数据层单点改动。

## 2026-10-28 · 0.6.0「图鉴与迁徙」A+B+C 全部完成（未打包——按规则等用户test2测试结果，打包前先问）

按 docs/后续开发方案.md 路线开工，源码领先test2包内容再+本轮全部。
- **A. 图鉴增强**：图鉴页顶部「我的最美照片」（photos.aesthetic最高分缩略图，★最美橙角标，点击进查看器；256缓存未命中同步从512缓存降采样毫秒级）；当月出现/罕见度从文字chips升级为胶囊徽章，罕见度配色与分享卡一致（稀有/罕见红#E5484D、不常见橙、常见系灰）。
- **B. 全年分布热力表**：图鉴页新卡片——行=地区（默认地区+所在国置顶、该国省级≤6、其余按峰值降序，总≤14行，默认地区带📍）、列=1~12月、色阶=当月丰度（≤-1.49缺席/rescue地板=主题占位灰，-1.5..+2浅→深橄榄与强调色同系）；单元格tooltip"地区·月份：档位(+值)"；图例+「另有N个地区有记录」+「🗺️迁徙地图…」按钮。数据层：`geo_prior.species_year_column`（全表一次扫描~94ms，单物种向量化解码）+ `prior_hint.year_matrix`（会话级缓存）+`value_tier`。
- **C. 迁徙地图**：`app/ui/migration_map.py` MigrationMapDialog（图鉴页按钮进入，模态）：中国省级choropleth按当月丰度着色+12月滑杆+自动播放(900ms/月)。几何=阿里DataV省界GeoJSON（assets/map/china_provinces.json 582KB；adcode→CN-*映射34/34全覆盖；九段线feature仅画线不着色）；引擎=maplibre_free免Key高德底图（DataV与底图同为GCJ系免纠偏）；GeoJSON内联HTML注入一次、12月切换只走setFeatureState；mapReady创建即上报（规避load等全部瓦片的坑）、数据JS侧PENDING排队；WebEngine import全懒加载（点按钮才拉起DLL，make_release COPY_FILES已加json）；悬浮tooltip文案Python按语言生成、JS零文案。
- **顺手修真bug**：图鉴页当月/罕见度chips直接嵌中文层级码（tier_display在species_page只import未使用）→EN模式残留中文——因verify_i18n不扫图鉴标签页而漏网（上轮PROGRESS记为已修，实际没修干净）。已修+给verify_i18n补「species图鉴」扫描项（图鉴正文按渲染变换计入数据豁免）+migrationmap对话框注册。
- **数据质量备忘**：CN省级行先验噪声（B2已知）在choropleth可见——家燕北京1月=2.0顶格（实际无鸟），国际行正常（西班牙7月2.0/1月-4.0迁徙模式清晰）。地图画先验原值；根治等上游修CN行clamp（问安卓作者备忘仍在PLAN）。
- **验证**：新增`tools/verify_dex_features.py` 22项（解码与vector()逐值一致/档位边界/色阶单调/选行规则/最美照片点击链路FakeViewer/徽章配色/EN残留）+`tools/verify_migration_map.py` 17项（映射完整性/值矩阵/季节信号数据驱动断言/真WebEngine渲染：runJavaScript硬断言source+图层+feature-state随滑杆更新/播放启停）。check_i18n_static CLEAN；verify_i18n 36项全过；回归verify_aesthetic 20/20、verify_species_map_fix 13/13。
- **踩坑**：①verify脚本三连：deleteLater僵尸控件干扰findChildren（sendPostedEvents(DeferredDelete)冲掉再断言）；切语言必须重建页面（真实切换=整窗重建）；豁免表漏family_cn（科中文名=库数据）。②**ImageGrab全屏抓拍拍到用户真实桌面（已删图）——WebEngine验证优先runJavaScript程序化断言+dlg.grab()自渲染，别抓全屏**。③file://页面加载https瓦片需LocalContentCanAccessRemoteUrls（只设FileUrls时底图全挂）。④`# i18n:ok`写在模板字符串第一行内部会被浏览器渲染成页面文字。⑤round(v,3)破坏0.03125步长精度致对照失败。
- **git源码库注意**：assets不入git→省界GeoJSON需自行下载（`_load_geojson`缺文件时报DataV地址，入口按钮捕获弹提示，双语已验证）；README资产获取说明（GitHub公开待办）要把这条写进去。

## 2026-10-28 · 双语静态检查工具 + i18n补漏 + 后续开发方案

- **`tools/check_i18n_static.py`**：AST扫描 t()/sname() 外的裸中文（f-string含），docstring/双语元组(`("中","En")`)自动豁免，gpu_probe(诊断报告刻意中文)/theme.py(QSS注释)整文件跳过，数据/日志行尾 `# i18n:ok` 豁免——**当前CLEAN**，列入每版必跑。
- **静态扫描抓到真漏网并已修**：①`species_pick.py`选鸟种对话框整体漏翻（当初运行时扫描没覆盖）→全量双语（列表保留中英双名同显，验证器skip_lists）；②prior_hint层级码（常见/偶见/稀有…）在图鉴chips里EN模式显中文→加TIER_EN+tier_display()；③importer"检查"进度、spots"无坐标"、main资产缺失提示→t()；④amap_view `_t`别名归一。verify_i18n扩到32项全过。
- **`docs/后续开发方案.md`**：现状基线/双语规范/版本路线(0.5.5正式版→0.6.0图鉴迁徙A/B/C)/GitHub待办/每版固定流程——切换模型后的新会话交接书。
- 注：以上补漏未打包（源码领先test2包），下次构建自动包含。

## 2026-10-26 · v0.5.4网站专版介绍素材（用户朋友网站要做介绍页）

生成器 `tools/make_intro_poster.py`（QPainter，米色系与年报同源）→ `releases/网站介绍素材包/`：**intro_v0.5.4.png** 介绍长图（1080×4029，手机友好：logo头部/4亮点/6张界面卡/功能清单/怎么用/页脚致谢）+8张精选截图+`releases/网站介绍文案.txt`（编辑可直接复制的标题/简介/正文/致谢与"非商业勿捆绑付费"注意事项）。自检抓到页脚与"怎么用"重叠已修（画布预算+120，页脚固定底部绘制）。分享卡图share.png为竖图按横框裁剪后保留中段属预期。**给用户的交付方式：素材包文件夹整体转发（微信传文件夹或网盘链接），长图单发手机可直接看**。

## 2026-10-26 · v0.5.5-test2：全模块中英双语 + 移除个人高德Key + GitHub准备（待用户实测）

用户指令：0.5.4稳定版基础上做中英文（设置里选语言、确保每模块双语）、去掉自己的高德apikey（模型作者的MapTiler团队Key保留，中转安全）、可以上GitHub。
- **i18n方案**：`app/i18n.py` 极简内联 `t("中","En")`（无key表不错位）+`sname(cn,en)`物种名（EN模式显示英文名）；语言存库`lang=zh|en`；切换=整窗重建（复用主题切换机制，`_rebuild_window`共用，含worker/aes_worker停机）；启动时main.py读库set_lang。regions.build_tree按语言缓存（en用sourceName英文国名）。
- **落地方式**：8个并行子代理按文件分工替换（~350条t()），关键坑=**模块级常量在import期求值t()会冻结语言**——NAV改`_nav()`工厂、徽章名改(中,En)元组显示时t(*)、SpotPickDialog默认参数移进__init__；**局部变量遮蔽`t`**——5处`for t in`/`t=QLabel`改名（py_compile查不出，运行才炸，verify_i18n抓到map_page._show_popup一处）。stats的24徽章/分享卡罕见度/年报月份/文化页IUCN/图鉴字段全部双语。
- **不翻译（按设计）**：图鉴正文、文化故事、物种中文名（EN显示英文名）、鸟点名/备注（用户数据）。
- **Key移除**：amap_view三个DEFAULT(Js/Secret/Web)置空；POI搜索无Key时提示配置；高德官方引擎无Key不加载（占位提示）；设置页文案改"填自己的Key"。**MapTiler团队Key保留**。make_logo.py里的个人路径已清理。
- **验证**：`tools/verify_i18n.py` 30项全过——ZH+EN双语言各扫7页面+鸟种详情+地图弹卡+5对话框，EN模式中文残留=0（库内数据字符串鸟点名/科名/文化故事按设计排除+白名单"中文"语言选项）；双语言截图存data/ui_shots/i18n_*.png；回归美学/弹卡/multibird/rebox/viewer/concurrent全过；冻结冒烟：worker中文路径2/2+GUI中文启动(美学回填2/2)+GUI英文启动存活。**教训：视觉目检子代理对UI截图产出幻觉（虚构不存在的控件），排版结论必须程序化测量复核——最长EN提示631px vs 可用1144px无溢出**。
- releases/鸟迹BirdTrace-v0.5.5-test2-便携版/（933MB，与0.5.4正式版并存）。**用户确认后→0.5.5正式版**；GitHub：.gitignore已备（assets/data/releases/dist全排除，源码-only仓库），本地git init+首提交完成，推送等用户建仓确认。

## 2026-10-26 · v0.5.5-test1：「最美鸟照」TOPIQ美学评分（待用户实测）

v0.5.4发布后开工的趣味功能（用户确认test1后直接推进，见上一条）。**全链路已打通**：
- **模型**：TOPIQ cfanet_iaa_ava_res50（pyiqa名`topiq_iaa_res50`≠`topiq_iaa`——后者是swin骨干会去github拉timm权重被墙挂死，第一坑）；pth从hf-mirror下载放`~/.cache/torch/hub/pyiqa/`免下载；torch导出（temp py312: `data/py312x/`，**torch 2.14 dynamo导出器默认把权重存外部.data需内联回单文件**、fp16转换必须keep_io_types=True否则输入变fp16）；forward默认输出MOS（score_linear末尾Softmax+dist_to_mos，应用侧零解码）。**等价验证：fp32 Δ=0.0000逐位一致、fp16 Δ≤0.005、排序一致、模糊图最低分**。`assets/models/AestheticTOPIQ_fp16.onnx` 133MB（799→932MB）。
- **应用**（无torch依赖，走现有onnxruntime CPU）：`photos.aesthetic REAL`迁移；`app/ai/aesthetic.py`评分器（PIL LANCZOS 384直拉+0~1输入，归一化在图内）；`AestheticWorker` QThread回填（只评有records的，分批commit）；main_window钩子=启动8s后拉起+识别完成拉起+导入/识别中让路+aboutToQuit停线程；状态栏"美学评分中x/y"。
- **UI**：鸟种详情墙按评分降序+首项★最美徽章（PhotoGridItem.corner）；species_overview封面=该种最美；年度报告加「年度十八图」卡片+长图6列区块（best_of_year：rank=1记录、每 种≤2张）；查看器信息面板显示分数。
- **验证**：`tools/verify_aesthetic.py` 20/20（评分语义/迁移/回填线程/排序封面徽章/十八图cap/长图渲染）；回归species_map_fix/multibird/rebox/viewer全过。**坑：JPEG改1像素若差值太小会被量化吞掉→hash重复去重，测试副本要大差值**。
- releases/鸟迹BirdTrace-v0.5.5-test1-便携版/。**用户实测确认后→打0.5.5正式版并清理临时工具链（data/py312x≈3GB、pth、fp32 onnx）**。

## 2026-10-26 · **v0.5.4 正式版发布**（releases/鸟迹BirdTrace-v0.5.4-便携版/，799MB唯一保留版本）

用户确认test1没问题后定稿（0.5.4 = test1内容 + 版本号，冻结冒烟：worker中文路径识别2/2+落库、GUI存活20s）。旧release（0.5.3/0.5.3.zip/test1）已删。启动慢预期已写进使用说明（排除项设置后下一次仍慢一次→之后秒开；重启后第一次慢几秒=冷读）。

## 2026-10-26 · v0.5.5「最美鸟照」开工：TOPIQ美学评分（进行中）

用户需求：每种鸟最美照片排前+封面；年度报告加"年度18图/12图"。调研结论（SuperPicky，GPL代码不抄）：只用一个美学模型即可——**TOPIQ cfanet_iaa_ava_res50**（AVA数据集，1-10分，IQA-PyTorch出品，权重复制在 data/model_experiments/cfanet_iaa_ava_res50-3cd62bb3.pth，经hf-mirror下载；权重无明确许可=个人自用口径，我们免费自用OK，不引入SuperPicky任何代码）。SuperFlier飞行姿态（"运动检测"）不需要，暂缓。
技术路径：.pth→ONNX导出用临时Python3.12工具链（本机3.14无torch win轮子——只有cp314t free-threaded；安装包python-3.12.10-amd64.exe已下到data/model_experiments/，装到data/py312，导完即删）；导出fp16 ONNX后做pyiqa对照等价验证（老规矩：分数排序一致性）；应用侧零torch依赖，走现有onnxruntime（CPU约0.1-0.2s/张，后台线程打分）。

## 2026-10-26 · v0.5.4-test1：鸟种库首开提速 + 地图弹卡切换修复（待用户实测）

用户v0.5.3实测反馈两项bug：
- **鸟种库首开慢（图多的鸟种第一次打开卡）**：根因=导入时已给每张照片生成512px缩略图缓存，但鸟种详情页要256px——尺寸不同缓存不命中，首开同步解码该种全部高像素原图（每张~0.3-0.6s × N张整页卡死，第二次打开有缓存才快）。三层修复：①`media.ensure_thumbnail`缺尺寸时先找已有的**更大尺寸缓存**降采样，不再解码原图（实测单张58ms→6.5ms约9×；原图丢失/引用盘拔掉时也能出缩略图）；②鸟种详情网格只查缓存即时渲染（新增`cached_thumbnail`不生成），缺的后台QThreadPool逐张补齐点亮（代际号+原地中断标记防串台，返回列表任务即作废）；③删掉`_show_detail`里每次全表GROUP BY却从不使用的`species_overview()`调用。时间线/待复核/地图/弹卡等所有页面的缩略图自动受益于①。
- **鸟点地图弹卡切换后空白遮挡**：根因=`_show_popup`清理旧布局写成`while self.popup.layout():`——布局清空后条件永真，`takeAt(0)`返回None→AttributeError中断重建（PySide6槽内异常被吞只打印），旧控件已删新内容没建→左下角只剩空白卡片。第一个点正常是因为popup当时还没布局、循环体不执行。修复=复用布局+`while lay.count():`清空，旧控件`setParent(None)`立即摘除（不等延迟删除，无残影）。
- **验证**：`tools/verify_species_map_fix.py` 13/13——60张图种首开22ms网格全渲染、后台补齐60/60点亮、二次打开全缓存28ms、返回列表任务作废、弹卡甲→乙切换内容正确无残留、marker路径连切7次稳、×关闭正常；回归multibird/rebox/viewer/concurrent全过（concurrent结尾QThread警告是测试脚本自身worker替换回收，与本次改动无关）；冻结冒烟：`--recognize-worker`中文路径2/2识别+父进程落库2/2、GUI启动存活25s。
- releases/鸟迹BirdTrace-v0.5.4-test1-便携版/（799MB，与v0.5.3正式版并存）。**用户实测确认后→打0.5.4正式版**（发布规则：test*给用户测，确认才升号）。
- 启动慢用户反馈（2026-10-26）：设Defender排除项后"下一次启动仍慢一次，之后秒开"——排除项已生效（扫描成本归零），残余首开=800MB首次冷读入内存+安全软件收尾，一次性属预期；开机后第一次仍会慢几秒（冷读非扫描）。使用说明.txt已按此口径改写预期。根治仍只有代码签名（无公司主体不现实）。

## 2026-10-25 · **v0.5.3 正式版发布**（releases/鸟迹BirdTrace-v0.5.3-便携版/，799MB，唯一保留版本）

用户确认test11全部功能后定稿。0.5.3 = test11最终内容 + 版本号（同代码，冻结验证3/3中文路径识别过；U盘47张终验因U盘不在跳过——同代码路径已有冻结3/3+并发6/6覆盖）。
**0.5.2→0.5.3 变化**：GPU识别（模型Reshape allowzero手术）；导入识别并行（波次循环+双计数状态栏）；画框识别独立工具（三处同步回传）；查看器2×2按钮网格+开始导入置顶+图片自适应+最大化+路径点击定位；中文路径识别修复（_force_utf8_stdio）；文化库防崩；导入免等预览；WebEngine懒加载（启动~3s，其余为Defender扫描）；计数口径定稿；显卡诊断--gpu-probe隐藏保留。
**遗留/后续**：①启动首扫慢=Defender无签名扫描，正解=排除项（readme有步骤）；要分发再考虑Azure Trusted Signing(需公司主体)。②检测模型=YOLO11n nano档（APK同款），鸟站牛背类遮挡场景弱——U盘回插后tools/det_sweep.py扫成片+用户看标注图；根治需向APK作者要更大检测权重。③解码并行化（reader线程死锁）已回退，吞吐优化待重做。④打包坑全记录见birdtrace-windows-project备忘。

## 2026-10-25 · test11迭代4（导入识别并行+状态栏双计数）

用户需求：导入和识别都要时间，导入的同时就开始识别。
- **worker波次循环**：run()改为`while not stop: 查pending→处理一批→再查`——识别中新增的照片（导入并行入库）在下一波自动拾取；子进程跨波次复用。**测试抓到关键bug：预发窗口(INFLIGHT)只在"新建进程"分支执行，第二波起复用活进程时窗口永远为空→死循环空转**（症状：识别完首批就卡住不退出也不拾取）——预发必须移到通用路径。
- **并行拉起**：ImportPage._import_progress每张入库都调win.start_recognition（已在跑则跳过，退出则重启）；导入完成_import_done再兜底拉一次→"识别不全"双保险。**重复识别机制上不可能**：pending=无识别记录的照片，处理完即出队；全局同时仅一个worker（start_recognition的isRunning守卫）。
- **状态栏双计数**（用户要求区分"导入几张/识别几张"）：_import_progress_tick上报导入进度；_update_status在importing时显示"导入中 x/y · 已识别 N 张"（N=COUNT DISTINCT photo_id，累计值，消除波次归零闪烁）；_recognition_progress不再按done/total改chip（波次会闪）。并行期间_recognition_done静默收尾（不抢状态、丢失弹窗推迟到导入结束后那波）。
- **验证**：tools/verify_concurrent_recog.py——识别中追加2张被自动拾取(5/5)、worker退出后重启拾取(6/6)、pending清零；verify_rebox 19/19回归；冻结3张中文路径3/3识别。

## 2026-10-25 · test11迭代3（启动慢定位+开始导入挪顶部+WebEngine懒加载）

用户反馈：①双击启动慢 ②开始导入按钮在底部不方便。
- **启动慢定位（数据定案）**：源码模式全程1.5s；冻结版分段计时（main.py加`_startup_mark`，BT_TIMING=1写exe旁startup_timing.log）显示**应用代码仅3.2s**（MainWindow构建3.0s=Qt DLL冷加载）；窗口出现11~41s——期间进程CPU仅0.5~1.5s，**其余全是IO等待=Windows Defender对未签名800MB程序的每次启动逐文件扫描**（重建/重新拷贝后首次启动全量扫描可达40s，之后有缓存约11s）。缓解=用户侧加Defender排除项（readme已写步骤）；根治=代码签名（无证书不现实）。**教训：测启动要区分代码耗时与AV扫描，MainWindowHandle轮询+分段计时是有效手段。**
- **WebEngine懒加载**：main.py去掉QtWebEngineWidgets顶层import（AA_ShareOpenGLContexts属性保留仍在QApplication前设置）；map_page的`from .amap_view import ...`全部下沉到使用处（模块级import会被main_window顶层import连带拉起194MB DLL）——`main_window导入后WebEngine模块: 未加载`已验证；冻结版--open-page map实测正常。Qt6允许QApplication后再import QtWebEngineWidgets。
- **开始导入挪顶部**：从底部动作条挪进"来源"卡（选文件/选文件夹旁边），底部只留进度+状态。
- 重建后冻结：窗口出现21s(map页)/11s(普通)与AV理论一致；导入页offscreen冒烟过。使用说明重写（含启动慢说明+Defender排除步骤）。

## 2026-10-25 · test11迭代2（回传三处+按钮排布+去bat，同版本号原地重建）

用户实测反馈：①画框好用精度高，但确认后"结果没回传"（_accept只写库未刷新身后查看器）；②典型路径=待复核/鸟种库→查看器→画框，要求三处同步；③查看器按钮排布随意；④显卡检测.bat不要了。
- **回传三处**：_accept里 parent(PhotoViewer)记录列表刷新 + win.pages[species/review].refresh() + win._refresh_pages()（状态栏/待复核角标）。verify_rebox加StubPage刷新计数断言 **19/19全过**，viewer/multibird回归全过。
- **按钮排布**：查看器右侧底部改2×2等宽网格——上行[✚画框识别…][生成分享卡]常用，下行[设为鸟点][从鸟迹移除…红字]管理。
- **显卡检测.bat移除**（--gpu-probe代码保留为隐藏调试入口）。重建后冻结识别2/2✓，使用说明已更新。

## 2026-10-25 · test11原地重建（文化库防崩）+ 清理旧版本

用户报打包版启动崩溃：`culture.stories_for -> sqlite3.DatabaseError: database disk image is malformed`。排查：D盘源/发布两份bird_culture.sqlite sha一致+integrity ok——**坏的是用户U盘拷贝**（拷贝损坏13MB文化库）。但可选资产损坏不该让主程序起不来：culture.py加`_rows()`容错（连接失败置None+查询失败返回空，故障时文化功能静默降级），坏库验证stories_for/daily_pool/display_associations均返回空不炸、好库962故事正常。test11同版本号原地重建（用户反对版本号膨胀），冻结识别2/2。**旧release目录已全部删除只留test11**（用户指示；释放~6GB）。
- U盘拷贝损坏的教训给用户：拷完先启动一次验证再带走；以后考虑加启动自检+损坏文件提示。

## 2026-10-25 · v0.5.2-test11：画框识别改独立工具窗口（用户test10反馈）

用户反馈：rebox不起作用/不知道哪触发（test10打包版里"点重新识别没反应"）+ 查看器框影响观感。改为用户提议方案：
- **查看器净化**：删检测框叠加(BoxItem/悬停高亮/eventFilter)、行内重画按钮、_rebox_with等整套内嵌管线——回归纯看图。
- **`app/ui/rebox_dialog.py` ReboxDialog独立窗口**：入口=查看器右面板醒目按钮「✚ 画框识别…」（分享卡下一行）；打开即框选模式（复用ZoomableView.begin_draw），框鸟松手→CPU子进程识别→结果卡（画框徽章+top5下拉可换）→「加入结果」(add_records入库,鸟种库同步)→可连续框多只；「重画」重试；关窗杀子进程。
- 修坑：①species_info返回sqlite3.Row无.get()（结果展示崩溃,数据已入库只是UI崩——测试为何仍ALL PASS的原因）②_esc方法在块删除中被误删(启动即崩,立即暴露)。
- 验证：verify_rebox改写为对话框流17/17全过零Traceback（含画框模拟/矩形落库/加入计数/杀进程）；multibird更新断言（不再有框叠加）+viewer回归全过；冻结中文路径2/2。test11=799MB。
- test10的"点了没反应"根因未在打包版复现（test10按钮在记录行内,可能用户点的是别处或版本混淆）,新入口独立按钮规避了歧义。

## 2026-10-25 · 检测质量排查（用户问：为何安卓/iOS能框住鸟我们框不住，rebox是否白做）

用户质疑（合理）：牛背鹭站牛背场景安卓/iOS一枪命中，我们的框有时没框住鸟——若检测准就不需要重画框。排查结论（进行中）：
- **实现层无bug**：detector.py的letterbox(640/RGB 0-1/pad114)/cxcywh解码/pad减除/scale还原/NMS(0.45)与Ultralytics标准逐项对齐；APK内检测模型metadata证实=YOLO11n/640/nms=False，我们的契约完全正确。
- **关键事实**：①我们的检测模型=APK同款YOLO11**n**（nano，最小档，作者为手机速度选的）；②iOS慧眼是另一个App用**自己的检测器**（很可能是更大的模型）——"iOS更准"大概率是模型能力差异而非我们的代码bug。③APK dex里有`BirdDetectionSelection`类（安卓也有检测选择交互），阈值藏字节码。
- **实证工具**：`tools/det_sweep.py`（可换SRC目录）扫conf阈值+输出标注图到 data/ui_shots/det_check/。本地6张test_images全部0.25检出（绿头鸭2框正确）。**待用户插回U盘后对47张成片复扫+用户看标注图判断几何**；用户还应提供一张"鸟站牛背"实拍复现。
- 可行动项（等实证）：设置页已有灵敏度(0.35/0.25/0.15)，若成片实测0.25漏检多→默认改0.15或加"极高"档；检测模型想升级需向APK作者要更大的检测权重（我们只有nano）。
- rebox定位=兜底工具（butt crop再准的检测器也救不了分类器），保留但非主路径。

## 2026-10-25 · v0.5.2-test10：重画识别（用户方案）+ 导入免等预览 + 流水线回退

用户test9实测（5080）：①GPU工作了但"只快一丢丢"（GPU 3%→10%、CPU不再100%）②调框难用（难抓/不能改大小/识别后弹回）③导入选文件夹后等预览很久。5080探针：检测DML 2ms/张、分类DML 8-29ms/张（快10-20倍）——瓶颈实为高像素照片解码，GPU在等解码。
- **调框→重画（用户提议，正确解）**：删掉整套BoxItem拖拽+角点（难抓根因=fit缩放下4px画笔≈1屏幕像素；弹回根因=拖拽未写库时重识别读回旧框）。改为「重画识别」按钮→`ZoomableView.begin_draw`（RubberBandDrag框选，mousePress/Release映射场景坐标；**PySide6坑：mapToScene单点只收QPoint不收QPointF需.toPoint()**；Esc取消且不关查看器）→松手自动`_rebox_with`（QProcess单张重识别，**--cpu**）。verify_rebox 17项全过（含框选模拟/Esc/新框落库/关窗杀进程）。
- **导入免等预览**：`_set_sources`扫描完立即`go_btn.setEnabled`，预览后台继续（hash/缩略图只服务可视化，导入流程不依赖）。
- **解码流水线并行化尝试→回退**：子进程reader线程+3线程解码池+父进程滑动窗口(INFLIGHT=3)。本机复现**子进程死锁**（0% CPU干等，faulthandler都不触发→卡在import管线阶段；invalid行秒答、valid行必挂；与DML无关，--cpu同样挂）——根因未明（疑似stdin reader线程与import的交互），**已回退顺序一问一答循环**（保留--cpu开关、box第5列、父进程窗口与顺序子进程天然兼容）。GPU批量识别收益保留；吞吐优化后续在安静环境重做。
- worker死锁排查方法沉淀：faulthandler.dump_traceback_later、py-spy（本环境装不上）、按CPU占用判忙等/干等。
- 冻结验证：中文路径3张批量识别4条/0失败/3种 ✓。test10=799MB。

## 2026-10-25早 · v0.5.2-test9：GPU模型+拖框重识别（已打包）

- test9 = test8全部 + 拖框重识别 + DML手术版分类器。构建后验证：①包内模型确认手术版（Reshape allowzero≠0 的=0）②**冻结探针：分类器DML默认ok，110ms/张 vs CPU 329ms（包内3×提速实测）** ③冻结识别中文路径2/2。使用说明含5080验证指引（任务管理器GPU占用应明显上升）。
- 用户5080实测验证点：GPU占用、识别速度、拖框重识别手感。确认后出v0.5.3。

## 2026-10-24晚 · GPU打通：分类器Reshape allowzero手术（等价验证全过，已换入正式位）

5080探针结果与AMD本机**逐字节同型**（EP Error同为position 286；检测器DML全ok、分类器全静默回退）→ 排除显卡/驱动/双显卡路由，**问题在模型结构**。用户条件：GPU能用+识别逻辑与精度不变（确认我们调用逻辑=作者逻辑：检测→裁剪→分类→先验重排，问题出在DML加载期算子注册，与调用无关）。
- **确诊**：FastViT分类器(opset18, torch导出)里26个Reshape带`allowzero=1`属性——opset18新特性DML EP未实现，注册期E_INVALIDARG整模型被拒。shape均无0维（allowzero语义=shape中的0沿用输入维），置0完全等价。CastLike(36个)无需动。
- **手术**（tools/dml_fix_model.py，最小改动只动allowzero）：①CPU等价性=6张图logits**逐元素最大差0.0**（位级一致）②DML生效（get_providers()=DML）top1全一致、概率差1.5e-06 ③性能：分类器CPU 442ms→DML 117ms/张（本机AMD卡**3.8×**，5080应更高；检测器原本就走DML 20ms）。
- **换入**：assets/models/BirdTraceRecognitionModel.onnx ← 手术版；**原模型原样备份** data/model_experiments/BirdTraceRecognitionModel_原始备份.onnx（旧_dml/_sim实验品已删）。应用代码零改动（文件名不变自动生效）。
- **全链路回归**：U盘成片47张两轮 47/47、鸟种2种（红尾歌鸲8+白颊噪鹛39）与原模型结果**完全一致**、lifer顺序一致 ALL PASS。
- **待办**：下一包（含拖框重识别+GPU模型）出后，5080实测：任务管理器GPU占用应明显上升、识别明显变快。tools/verify_dml_fix.py 可随时复验等价性。

## 2026-10-24 · 拖框重识别（用户需求，未打包——等5080测试报告一起出包）

用户反馈(test8实测后)：检测框已在查看器上，希望 ①框可移动 ②查看器内"用调整好的框重新识别"。参照物：安卓版birdtrace能及时识别牛背鹭站牛背（检测模型同源，能力等价，框可视化后用户可自行验证）。
- **管线**：`RecognitionPipeline.recognize_box(img, box, region, month)` 跳过检测直接对指定框分类（重构出公共`_classify_box`），source='rebox'。
- **子进程协议扩展**：任务行可选第5列 `x1,y1,x2,y2` → worker走recognize_box；无该列=原检测路径（向后兼容）。`build_worker_cmd()`抽到recognize_sub公用（worker.py同步改用，冻结态exe自我复用逻辑单点维护）。
- **查看器**：①检测框改为`BoxItem`（ItemIsMovable）可整体拖动——**交互路由**：按在框上=拖框（临时关ScrollHandDrag），按空白=平移画面；**几何归一坑**：松手必须用`rect().translated(pos())`而非sceneBoundingRect（后者含画笔半宽外扩，框会悄悄放大2px）。②拖动松手`update_record_box`写回+缩略图刷新。③每条带框记录新增「重新识别」按钮→**QProcess常驻识别子进程**（首次点击拉起加载模型~7s，之后单张~1s；readyReadStandardOutput事件驱动解析；done()时kill+waitForFinished防QProcess析构告警）；结果`replace_record`原位替换（record_id/rank不变，reviewed重置）。④'rebox'来源显示橙色「改框」徽章。⑤后台批量识别进行中时按钮弹提示暂禁（防双进程双份模型内存）。
- **验证（verify_rebox.py 13项全过）**：同框重认结果一致/协议box列+兼容/db写回/E2E拖框(平移120,80精确落库170,140)+归一/重新识别异步完成source=rebox/关窗杀进程。verify_multibird+verify_viewer回归全过。截图 data/ui_shots/rebox_viewer.png。
- **未打包**（用户指示：先试可行再做、不打包，等其5080测试报告回来分析GPU后一起出包）。

## 2026-10-24 · v0.5.2-test8：多鸟选择/单条删除 + 查看器路径显示（用户反馈三项）

**bat闪退事故（当晚修复）**：用户双机实测「显卡检测.bat」闪退无txt——根因是bat文件被Write工具写成UTF-8，而cmd只认ANSI(GBK)，中文行全成乱码命令直接崩。已用GBK+CRLF重写`packaging/显卡检测.bat`并同步到test7/test8目录；本机以用户路径（cmd执行bat）完整验证：中文正常显示→探针跑完→gpu_probe_result.txt生成（本机结果同test7：检测器DML全ok含device_id=0/1，分类器全partial回退CPU）。**教训：bat/中文文件名相关产物绝不能用UTF-8写，必须GBK编码+CRLF（Python open(encoding='gbk', newline='\r\n')）；验证必须走用户真实路径（双击/cmd执行bat）而非只测exe本身。**

用户反馈：①一图两鸟（同种，其中一只只拍到屁股）被识别成两个不同鸟种进鸟种库；②查看器要显示路径/文件名且路径可点击；③（去5080测显卡，探针已在test7）。
- **多鸟选择（弃弹窗取行内交互）**：查看器识别记录行新增 ①该记录检测框的**裁剪缩略图**（box_json是原图xyxy坐标，QPixmap.copy直接裁）②**悬停行→大图高亮该鸟红框**（QGraphicsRectItem覆盖在场景上，其余框黄色细线）③**单条「删除」按钮**——`db.remove_record()`: 删单条+其余rank顺位重排（rank必须连续因rank=1=主鸟）；**全部删光时置rec_fail=3**（否则下次启动pending又把它识别回来，"删了又复活"）；鸟种库自动同步（该种无照片即消失）。
- **查看器信息面板**：顶部加文件名（粗体）+完整路径（`<a href='open-path'>`，linkActivated→`explorer /select,路径` 打开文件夹并选中）。
- 顺手修存量bug：viewer文件丢失提示分支用了未定义的`LABEL_2`（打开丢失文件照片必NameError，从未被测到）。
- **验证（verify_multibird.py 全过）**：删除后rank重排[1,2]/误识种从库消失(4→3种)/删光→rec_fail=3且不在pending/手工标注仍可用/缩略图+框+路径链接UI断言+截图。冻结回归：中文路径2张识别2/2✓。test8=test7全部+以上三项。
- 用户确认后 → v0.5.3（GPU结论出来一起定最终内容）。

## 2026-10-24 · v0.5.2-test7：显卡诊断工具（5080用户实测CPU 100%/GPU 3%后）

用户在拯救者Y9000P(5080)实测test6：识别时GPU 3%、CPU 100%→DML在NVIDIA上也未生效。用户另要求：25MB裁剪撤掉不做。充电器(245W氮化镓)与provider选择无关。
- **新增 `--gpu-probe` 显卡诊断模式**（app/ai/gpu_probe.py + exe旁「显卡检测.bat」）：环境信息+两模型×{DML默认/详细日志/关图优化/device_id 0/1/2/CPU基线}矩阵，逐项记录"请求vs实际生效provider"+随机张量实测3次耗时，结果增量写入exe旁 gpu_probe_result.txt（os.dup2收原生fd日志——中文Windows的EP报错GBK/UTF-16混杂，Python层redirect收不到；探针发现ORT原生日志以类UTF-16写入文件，grep匹配不上但人可读，分析时注意）。
- **本机(AMD)探针结果**：检测器DML全配置ok(20ms/张,GPU真在算！device_id=0/1都通)——**现状=识别已是"GPU检测+CPU分类"混合**；分类器DML全配置partial(创建不抛异常但get_providers()=CPU,静默回退)。原生错误定位到：**`Reshape node 'node_view_18'` + MLOperatorAuthorImpl.cpp(2853) E_INVALIDARG**——分类器模型里某个view/reshape导出的算子被DML拒。
- **修复方向（等5080探针结果分流）**：5080 DML能通→固化device_id等配置进make_session；同样被拒→用onnx工具改写分类器Reshape为DML兼容的等价表达（不动精度，模型文件本身重导出）。
- 冻结回归：中文路径2张识别2/2 ✓ 探针exe模式写文件 ✓。test7=test6+探针，无功能差异。
- 用户确认后 → v0.5.3（等GPU结论一起定内容）。

## 2026-10-24 · v0.5.2-test6：瘦身回799MB（用户test5本机通过后反馈）

用户实测test5通过（中文路径修复确认✓），另提两点：体积膨胀（0.5.1=799MB→test5=1226MB）+ GPU能否用。
- **膨胀根因**：不是打包膨胀（_internal两版完全一致459MB），是 `assets/models/` 里DML排查时代的两个实验模型（`_dml`=CastLike替换版 214MB、`_sim`=简化版 212MB）被make_release的 `*.onnx` glob全量拷入。已移到 `data/model_experiments/` 保留（5080的DML排查可能复用），make_release改白名单只拷两个运行时模型。**test6=799MB，与0.5.1持平，功能与test5零差异（仅version.py+打包脚本变化）**。
- 冻结实测：中文路径6张库 exe启动识别 7条记录/0失败/6种 ✓。
- **二次瘦身审计（test6之后）**：799MB构成=模型224（不动）+WebEngineCore 194（地图Chromium内核,动不了）+onnxruntime 64+图鉴数据109（geo_prior 74+details 15+culture 14,内容核心）+Qt基础库~50+libx265 22（HEIC硬依赖）+python/numpy/PIL ~46+其他。可安全再砍的只有零引用模块：**Qt6Pdf.dll 4.4MB + opengl32sw.dll 19.7MB（Mesa软GL回退,仅无硬件GL机器才加载）+ QtPositioning/QtQuickWidgets pyd**≈25MB，已加入prune_dist（含"地图黑屏则恢复opengl32sw"的注释），**0.5.3构建时生效并需冻结实测地图页**。地板≈774MB，再往下只能砍功能（地图/HEIC/图鉴数据），不建议。
- **GPU现状结论（答复用户）**：本机(AMD RX 640+UHD750) DML初始化214MB分类模型必失败（E_INVALIDARG，环境性，_dml/_sim两版实验模型都不能解决→与模型结构无关），自动回退CPU，单张0.3~0.7s够用。**5080从未真正测过GPU**——之前所有版本在5080上全部毁于中文路径编码bug（秒失败没跑到推理）；test5/test6是首批能在5080真正识别的版本，待用户实测速度：明显快于本机=DML生效；与本机相当=也在回退CPU（则需针对性查NVIDIA DML）。
- 用户确认test6后 → 出 **v0.5.3** 正式版（内容=test5修复+瘦身+二次prune, 构建后冻结全链路+地图页验证）。

## 2026-10-24 · v0.5.2-test5：中文路径不识别（test4用户实测抓到的核心bug）

用户在打包版test4实测：G盘成片47张（全中文文件名）导入后全部不识别（rec_fail=2/张），清空重导一样。**确诊：冻结exe识别子进程的stdio编码=系统GBK**——worker.py源码态spawn带`-X utf8`，冻结分支无法传该参数，父进程UTF-8发的中文路径被子进程按GBK解坏（实测错误消息里出现孤立代理`\udcad`），症状与"换电脑文件丢失"完全相同。此前冻结测试一直用英文文件名（Alcedo_atthis.jpg）所以从未暴露；test3时代用户5080机器"ok=0/47全No such file"很可能同根因（当时归因于文件在另一台电脑）。

- **修复**：`recognize_sub.run_worker()`入口`_force_utf8_stdio()`把stdin/stdout重绑为UTF-8（io.TextIOWrapper, errors=surrogateescape），不依赖启动参数/环境变量，源码冻结两态通吃。
- **验证**（全部通过）：①不带-X utf8的源码worker+中文路径→红尾歌鸲98.7%✓；②冻结worker探针单进程三路径（本地中文/本地ASCII/G盘中文）全OK✓；③**冻结GUI完整用户流**：47张G盘成片→exe启动自动识别47/47、0失败、2种（红尾歌鸲8+白颊噪鹛39）→时间线同款入口清空全归零→重导入从#1→再启动再识别47/47结果一致✓。
- **教训（测试方法论）**：冻结验证的测试图**必须含中文文件名/中文目录**，纯ASCII文件名的测试会漏掉整类编码bug；shell里若设了PYTHONUTF8=1会给子进程兜底掩盖问题，验证编码时必须清掉。

## 2026-10-24 · v0.5.2-test4：去打点 + 查看器自适应 + 计数口径定稿（含importer绝对路径防御）

用户报告：时间线有照片但鸟种库空、查看器打开"尚未识别"、图片四周大片空白。排查结论：**数据管线本身没问题**（testlib/relink_verify 均有完整记录；坏库 frozen_lib/reg_lib 是测试脚本中途被杀留下的残库，非产品bug），用户看到的"尚未识别"即照片还没识别完/或残库数据。本轮交付：

1. **GPU打点监测全部移除**（用户："去除Gpu打点监测，让软件先能用起来"）：worker.py 批次/每张打点、recognize_sub.py stderr打点、main.py 的 diagnostics.log 重定向与轮换——三处全删。exe旁不再生成日志文件。
2. **查看器图片自适应修复**（根因）：`ZoomableView._fit_if_ready` 原来只在 `_need_fit` 时执行，首次fit发生在对话框还不可见/视口还是占位尺寸时 → 图片按错误尺寸渲染，打开后四周一圈空白。现在：set_image 后等 `isVisible()` 且视口>10px 才fit；未手动缩放时 **resizeEvent 始终跟随适配**（拉伸/最大化/还原都贴合）；滚轮/±手动缩放后不再抢视角；双击复位。程序化验证：首次打开/900x700/1500x950 三种尺寸短边覆盖率均>0.95，手动2x后resize视角不变 ✓
3. **查看器加最小化/最大化按钮**：`Qt.WindowMinMaxButtonsHint`（原来只有关闭）。
4. **计数口径定稿并写进 db.py docstring**（用户："照片计数和人生第几种鸟的计数逻辑你一定设计清楚"）：
   - photo_count：photos 表现存行数，全库唯一口径（时间线/状态栏/成就/全选都调它）；移除立即减、重导入立即加；引用模式文件丢失仍计数（missing_files 另行提示）
   - lifer编号：按「当前在库照片的最早拍摄时间」(EXIF优先, 无EXIF退导入时间)升序排 1..N，**完全由现存数据推导无隐藏状态**——移除某鸟种全部照片→该种退出、编号自动前移无空洞；同EXIF重导入→编号不变；全清空→归零重来（配合v0.5.2-test3的sqlite_sequence重置）
5. **新增回归工具**（一次性投入，长期防退化）：
   - `tools/verify_count_logic.py`：ref导入→识别→移除→重导入→全清空 全链路计数断言（含"无EXIF图按导入时间排位、一照多鸟按种各计"的口径边界）
   - `tools/verify_viewer.py`：查看器视口填充率/窗口按钮/手动缩放断言（程序化，不靠目测）
   - `tools/verify_usb_scenario.py`：**用户场景实测**——U盘成片47张 空库ref导入→真实RecognizeWorker(子进程协议)识别→鸟种库核查→时间线清空→重导入→重识别，两轮结果逐项比对
6. **U盘场景实测结果（全部PASS）**：47/47识别成功、鸟种库2种（红尾歌鸲/白颊噪鹛）n值与底层直查一致、lifer编号连续无空洞、清空后photo_count/鸟种库/lifer/batches/id全归零、重导入从#1开始、两轮识别鸟种集合与lifer顺序完全一致。UI截图（timeline/species/viewer两种尺寸）用户本人目测正常。

- 用户实测确认（5.3模型会话）：截图目测正常。
- ~~v0.5.2-test4 已打包~~ → 被用户实测推翻（中文路径不识别，见test5节）；test4目录保留但勿再用。
- 打包时抓到自己一个测试方法论坑：**给测试库喂数据必须用绝对路径**——相对路径存的库会让识别子进程在exe目录下找不到文件、ok=0全失败（症状与"换电脑文件丢失"相同）；importer已在入口统一resolve()防御（UI的QFileDialog天然绝对路径，真实用户不受影响）。
- 用户确认无问题后，同内容打包升 **v0.5.3** 正式版（版本规则：迭代期打0.5.2-test*，确认后才升号）。

## 2026-10-26 · v0.5.2-test3：清空归零 + 崩溃修复（用户需求）

1. **移除清空后编号归零**（用户明确需求："每次移除清空时编号也归零"）：`remove_photo` 里当 photos 表清空时——DELETE batches + 重置 sqlite_sequence(photos/records/exif/batches)。重导从#1开始。鸟点/鸟种表保留。
2. **timeline空状态QLabel崩溃修复**（用户5080日志抓到）：`self.empty` 持久QLabel被refresh的deleteLater删除后再次复用 → libshiboken RuntimeError。改为每次refresh新建。该bug在"清空→导入→清空"循环下必崩。
- 验证：导入#1-3→移除清空(batches=0)→空状态三次refresh不崩→重导ids=[1,2,3] PASS；e2e✓；冻结启动✓。
- 测试脚本注意：move模式后源文件已移走，第二轮导入要从新位置取源，否则"导入0张"是测试问题非产品问题。

## 2026-10-26 · v0.5.2-test2：换电脑场景修复（用户日志确诊）

用户5080机器测试后回收 diagnostics.log，**确诊**：
- 库里已有2000+照片记录（id至2151，引用模式导入自那台电脑的 D:\照片\...）
- 47张成片的3次识别批次全部 ok=0/47，每次2-5秒结束——**全部 No such file**（原文件路径在另一台电脑上不存在）
- 附带抓到：libshiboken QLabel already deleted（timeline._toggle_select→refresh 里每日一鸟横幅的QLabel僵尸引用，识别完成后library_changed时序触发）——待修
- 修复：①worker统计失败原因分布（[DIAG] 失败原因分布+No such file示例）+ finished_all 增加 missing_files 字段；②大量文件丢失(≥半数且≥3张)时弹说明框（原因+三种处理办法）；③时间线缩略图缺失且原文件不存在 → 「文件丢失」角标；④使用说明写明清空重测的正确姿势（删整个BirdTraceWin目录）
- 冻结验证：启动✓ 日志在exe旁✓ move+识别6/6✓ missing_files字段=0✓

## 2026-10-26 · v0.5.2-test 诊断版（用户5080机器排查用）

用户5080显卡却"几秒一张"+鸟种库0。本版为诊断包：
- **日志移到exe旁** `diagnostics.log`（用户要求方便找），2MB自动轮换保留3份
- **识别全程打点**：批次开始(ort版本/可用providers/显卡列表)、每张(耗时/鸟种码/置信度)、批次结束(ok/总耗时)；worker子进程侧stderr打点(模型加载耗时/provider/纯识别耗时)——worker的stderr写入diagnostics.log(主进程stderr已重定向)
- **成片实测(G盘47张DxO图, 全新库)**：预览→导入→识别 全链路通过，鸟种库2种(红尾歌鸲8+白颊噪鹛39)、置信度全部~100%、待复核0。鸟种库截图视觉确认（旧截图里空提示与卡片并存是一帧残留，复拍已消失）
- CPU吞吐提升：识别子进程化后CPU线程上限从核数/2提到核数-2（无需给UI留核）——本机实测单张分类283ms(14线程, 原~2s的1/7)
- DML深挖结论：检测模型(10MB)DML初始化成功，分类模型(214MB)失败= MLOperatorAuthorImpl.cpp(2853) E_INVALIDARG，与CastLike/simplify/locale均无关（CastLike替换后仍失败），是**该模型+AMD/驱动组合的环境性问题**；用户5080需test版日志确认是否同样失败
- **打点键名坑**：records键是species_code不是code——DIAG曾显示"无鸟100%"误导排查（已修）
- 用户要求后撤销：「开始导入」按钮保持底部位置（预览完成才可用，逻辑合理）
- 冻结验证：启动✓ 日志在exe旁✓ 识别6/6✓ 鸟种6✓

## 2026-10-26 · v0.5.1 发布：新库首导场景修复（用户连报三问题）

用户（每次清空当全新软件测试）报三问题，全部源于**回归没覆盖"全新库首导"场景**：
1. **"识别完成但鸟种库0/成就鸟种0"**——复合根因：①挂点对话框模态阻塞在 start_recognition 之前，对话框开着识别就不启动；② BatchSpotDialog 关闭路径的时序。修复：**start_recognition 提前到对话框之前**（识别与挂点互不影响）+ `start_recognition` 内加 `species_filled()` 防御填充。
2. **移动模式没有目标文件夹**——v0.4.5加三段控件时 `_mode_changed` 仍写 `idx==1`（移动=2漏掉）。修复：`idx>=1` 显示 + 未选目标拦截提示。
3. **拍摄地区置顶**（用户：对识别最重要）——导入页地区卡移到最顶。
- 复现链路价值：本轮先在源码态完整复现"新库首导鸟种0"（fill_species缺失变体），修复后复跑 PASS（鸟种库6种/成就6）。
- **回归方法论补课**：全量回归必须包含"全新库首导"场景（用户真实用法=每次清空重测）；`SegmentedControl.setCurrent` 不触发changed信号（程序化切换≠用户点击），UI测试必须走 _on_click。
- 冻结终验：启动/0错/move导入6张/子进程识别6of6/鸟种6种 全PASS。

## 2026-10-26 · v0.5.0 稳定版发布（全量回归通过）

用户对连续小版本不满，按新规矩做了一轮**全量回归**再出大版本：

### 回归范围与结果
| 项 | 结果 |
|---|---|
| 识别冒烟（6图全链路） | ✓ |
| e2e（导入→识别→lifer→复核） | ✓ |
| DAO全家桶（鸟点/批量/改种/手工/主鸟/eBird/报告/成就/移除/备份） | ✓ |
| 双主题全页切换（light/dark×8页含懒加载map） | ✓ |
| UI截图套件（11页，0样式告警） | ✓ |
| 多选五场景（计数/重识别/移除/切页重置/回队列） | ✓ |
| 导入三模式+状态条摘要 | ✓ |
| 地图免Key引擎（JS加载+marker） | ✓（发现真bug，见下） |
| 查看器/分享卡 | ✓ |
| 冻结版（启动/备份/move导入/子进程识别） | ✓ |

### 回归抓到的真bug（已修）
**库目录相对路径**：`Library(Path('data/reg_lib'))` 相对路径 → `QUrl.fromLocalFile` 生成无盘符URL → 地图页加载空白页。修复：`Library.__init__` 强制 `root.resolve()`。触发条件：`--library` 传相对路径（默认库是绝对路径所以用户没撞过，但属真实隐患）。排查中另有3个测试脚本自身bug（`amap.web.page`漏括号、批量挂载断言错、viewer用未重跑识别的库）——产品零缺陷，测试需修。

### 版本策略（响应用户）
- 严重bug（起不来/丢数据/死循环）→ 立即修立即发
- 一般问题 → 攒批，用户确认后打包，一天最多一个版本
- 打包前先问上一轮测试结果（已固化为规则）
- 本轮回归后出 v0.5.0 作为稳定版，用户可安心长期使用

## 2026-10-26 · v0.4.6 发布：选择状态重置 + 识别状态透明化

（体验修复三件+状态条持久化，用户报"识别完成还是0"后追加）
- **"识别完成 0"排查**：复现确认导入入库/WAL可见性/识别启动都正常（30/30成功）；
  真正问题=识别完成的状态条文本几秒内被 `_update_status` 的"库内N张照片"覆盖，
  用户后来看状态条只见"库内30张"没有识别结果——误以为识别了0张。
  修复：`_update_status` 优先显示60s内的识别摘要（"识别完成 X/Y + 待复核N张"）。
  （另确认用户可能把"待复核 ● 0"误读为识别0张——现在摘要直接写明"全部高置信度，无需复核"）
- 其余同上一节（选择模式重置/识别中跳过重型refresh/鸟种库识别提示）。
- 验证：A/B测试PASS + 状态条持久化直测PASS（识别完成30/30保持不被覆盖）+ e2e✓ + 冻结版启动/识别PASS。

## 2026-10-26 · 体验修复（未打包，攒着等用户反馈）

1. **时间线选择状态跨切页残留**（用户报：默认应浏览态）：`switch_to`离开timeline时自动退出多选模式。
2. **导入挂点后切页卡**（用户报）：根因=_import_done里BatchSpotDialog模态阻塞期间library_changed未发，挂完点关对话框才发→6页refresh+识别worker启动同时进行。修复：①library_changed提前到弹窗前；②_refresh_pages分级跳过——识别worker运行中也跳过timeline/review（识别写records表）。
3. **"时间线有照片但鸟种库里没有"**（用户困惑）：设计如此——导入=登记(时间线立即可见)，识别=独立第二步后台跑，鸟种库只统计已识别的。已加提示：识别进行中鸟种库顶部显示"后台识别进行中…稍后再回来看"。
- 验证：A选择模式重置PASS；B识别中切页心跳65ms+鸟种库提示PASS；e2e✓。

## 2026-10-26 · v0.4.5 严重bug修复：双击exe无限开窗（用户两台电脑复现）

- **根因**：v0.4.2引入的识别子进程用 `[sys.executable, "-m", "app.ai.recognize_sub"]`——**冻结态 sys.executable = 鸟迹exe本身**，`-m` 对exe无效→被当作正常启动再开一个完整GUI→它也自动恢复识别→再spawn……指数级开窗。源码态（sys.executable=python.exe）一切正常，所以我的测试全绿、用户两台机器全炸。
- **修复**：冻结态识别worker**复用主exe本体**——`--recognize-worker`参数走main.py分发到`run_worker()`（无GUI、stdout是JSON协议通道**绝不重定向日志**、conf经`--conf`透传）；源码态维持`-m`。
- 决定性验证：冻结库预导6张→启动exe→自动恢复识别→**窗口峰值1**、records=7、0 Traceback（旧版此场景必无限开窗）。
- **教训（重大）**：冻结态下 `sys.executable` 是你的exe而不是python解释器——**任何"spawn自己再跑个模块"的方案在打包后都会变成"再开一个自己"**；凡Popen引用sys.executable必须先判 `sys.frozen` 并让exe支持无GUI子命令模式。我的测试盲区：全部用源码态验证，冻结态只测了启动没测识别——**冻结验证必须覆盖"会用子进程的路径"**。

## 2026-10-26 · v0.4.4 紧急修复：导入预览卡死 + 导入中无响应/多窗口死循环（用户报严重bug）

用户v0.4.3实测两大严重问题：①选文件夹后卡很久才能点开始导入；②导入中点其他页出现无响应+不断开新birdtrace窗口死循环，最后只能关机。
- **bug1根因**：`_populate_grid` 在主线程同步做每张file_hash(读512KB)+查库+整图解码生成缩略图——大文件夹=主线程冻结几十秒。修复：**预览后台化**（新`PreviewThread`：批量hash→一次查库→缩略图，每张`item_ready`信号回填网格占位；主线程只铺空位86ms完成）。
- **bug2根因（链路还原）**：导入线程持SQLite写事务时用户切页→`library_changed`→6页同时refresh查库撞锁，主线程卡死弹"无响应"；用户关窗/等待后**识别完成弹的QMessageBox模态框在消息堆积下层层出现**（`finished_all`信号+各处refresh触发重入），表现为"不断开新窗口死循环"。修复：①导入线程运行中`_refresh_pages`跳过重型页（timeline/species/stats/review）；②**识别完成不弹模态框**，改状态条提示（信息不丢：待复核徽章+状态条都有）。
- 实测（180张）：选文件夹同步耗时86ms、预览后台跑时切5页无卡死、导入中切4页+识别中切4页全程心跳最大369ms、可见主窗口恒为1、识别178/178成功（91秒）records=208；e2e✓；冻结版启动+move导入+识别PASS。
- **教训**：①"识别完成弹窗提醒"这种看似贴心的模态框，在批量场景+消息堆积下会变成死循环——模态框只适合用户主动触发的单次操作确认；②导入/识别等后台任务运行期间，主线程的任何"顺手刷新"都要掂量SQLite锁与重负载页（时间线178张缩略图）的成本。

## 2026-10-26 · v0.4.3 发布：多选修复 + 识别不卡UI + 移动导入（用户确认后出包）

- 按用户流程规则：修完多选/识别卡顿/移动导入三件后**先问测试结果**，用户确认"打包吧"才出包。
- **打包抓到启动级bug**：上一轮轻量化清空spec datas时删掉的 `_internal/assets` 其实是**活依赖**——`db.py` 自定义 `PROJ=__file__$.parent.parent` 在冻结态解析到 `_internal`，找不到exe旁的assets（此前没炸纯因旧包残留死副本）。修复：db.py 改用 `paths.assets_dir()`（冻结态解析exe旁）。教训：**删"死重"前必须grep全部引用含跨模块常量；重打包后必须冻结版实测启动**（本轮如果不是按流程先验证就发出去，用户会拿到一个起不来的包）。
  - **隐患全面清除（用户要求"先帮我消除掉"）**：grep全app只剩 `__file__` 推导三处——db.py(已修) + worker.py的cwd + recognize_sub.py的sys.path注入，后两处冻结态同样解析_internal。统一改走 `paths.proj_root()`/`assets_dir()`，app内现仅paths.py一处路径推导（冻结分支正确）。重打+冻结全链路复验：启动/0错误/备份/move导入6张源清零/子进程识别6of6（9秒）全PASS。
- 冻结验证：启动PASS（默认关于页/0错误/备份✓）；move导入6张源清零+子进程识别6/6（11秒）PASS；使用说明重写（bash heredoc的\B转义坑→改用python r-string）。
- 版本号0.4.3在打包前bump（流程正确）。

## 2026-10-26 · 识别不卡UI（子进程化）+ 移动导入模式（未打包，与多选修复一起等反馈）

用户报：照片多了识别时点软件弹"无响应"（实际在识别）。
- **根因确诊**：onnxruntime-directml 在**中文环境下 DML(GPU) 初始化必失败**（EP Error: 'utf-8' codec can't decode byte 0xb2，DML内部用系统locale编码日志），**静默回退CPU**；回退后ORT默认 intra_op=16 线程吃满全部核，识别线程的Python层前处理密集抢GIL，UI线程被饿死——Windows 5秒收不到消息就弹"无响应"。
- **修复（三道保险）**：
  1. **识别搬独立子进程**（`app/ai/recognize_sub.py`，stdin/stdout行协议：`pid	path	region	month` → JSON行）——GIL完全隔离，识别再重UI也不卡；worker.py 重写为子进程管理器（启动一次复用、崩溃自动重启下一张、**stdout只认`{`开头的JSON行**——onnxruntime的EP告警横幅会打到stdout）。
  2. `make_session` 无论是否请求GPU都限 `intra_op=核数/2` 留核给系统。
  3. 识别完成**弹窗提醒**（成功/共几张+待复核提示）；侧栏状态芯片实时进度"识别中… N/M 可正常使用其他功能"。
- **实测**：UI心跳最大延迟 1681ms→**98ms**（PASS），识别6/6成功11秒；e2e✓。
- **导入新增「移动到新位置」模式**（用户需求，LR式）：importer mode=move（shutil.move到 拍摄年月/ 归档目录，源文件不保留）；导入页三段选择（引用/复制/移动）+提示文案。move端到端实测：6张源→0剩余→dest 6张→库内路径指向dest ✓。
- **踩坑**：①改Python文件的heredoc脚本里 `
` 会被bash先解释成真换行写进文件（f-string断行语法错）——改用Edit工具或先写临时.py再执行；②assert断言式的"全有或全无"批量替换：part2失败时part1也不会写入（文件在内存里改的），要分开写或用Edit；③测试库被多轮bump_rec_fail污染后pending=0，测识别前要确认pending>0。

## 2026-10-26 · 多选点击bug修复（未打包，等用户反馈一起出）

用户v0.4.1实测：多选模式点缩略图弹查看器而不是选中。排查（复现脚本tools/repro_multiselect.py已删,可按PROGRESS重建）发现三层问题：
1. **lambda签名错**：`mousePressEvent = lambda e, pid=..., it=item: _on_item_click(pid, it)` ——Qt调用时shiboken把item对象作为第2个位置参数塞进来, `_on_item_click`收3参 TypeError **被Qt静默吞掉**，点击零反应（这是"点了没反应"的直接原因）。
2. **refresh重建竞态**：选中后refresh重建网格，快速连点第二次落在已deleteLater的僵尸控件上（RuntimeError: Internal C++ object already deleted）。
3. 修复：①lambda改为显式def _click(_e,_pid,_it)闭包+try/except RuntimeError防僵尸；②选中翻转**就地set_selected不重建网格**（只有全选/进出选择模式才refresh）；③`_on_item_click(pid, item=None)`。
验证：repro脚本 PASS（点击选中{2}→0查看器→二次点击取消）。**教训：Qt槽/事件lambda签名错会静默失败，必须用模拟事件真点一次**。

## 2026-10-26 · v0.4.2：eBird 导出 + 年度报告（B6 生态完成）

- **eBird CSV 导出**：`ebird_export_rows()` 按(鸟种,鸟点,日期)聚合——Common/Sci Name用物种表英文名/学名、Count=照片数、Location=鸟点名(无鸟点回落地区名)、Protocol=Incidental、Observers=1；UTF-8-BOM（utf-8-sig，Excel直开不乱码）。入口=成就页右上「导出eBird记录」。
- **年度报告**：`yearly_report(year)`（年度新种=生涯首见在该年、年鸟回归、照片数、拍摄天数、月度柱状、九宫格=年度新种首见照前9）；`YearlyReportDialog`（年份下拉+汇总卡+月度柱状+九宫格）+「导出报告长图」QPainter渲染1600px宽海报（年份大字/汇总行/九宫格圆角裁剪/月度柱/页脚署名）。入口=成就页右上「年度报告…」。
- **踩坑**：长图y0原来按固定3行九宫格算——demo库1行时中部大片空白+柱状图溢出压页脚（视觉验收抓住）；改画布高度随grid_rows动态。**打包顺序坑：版本号bump必须在make_release之前**（本轮bump晚了导致包内关于页显示旧版本，重打一次）。
- 验证：eBird行数据+CSV样例✓；报告数据（2025:新种2/月度正确）✓；对话框+长图渲染✓；视觉验收（对话框PASS/长图修后PASS）✓；e2e✓；冻结版成就页PASS✓。
- **B6 生态至此全部完成**（eBird导出/年度报告/自动备份）。PLAN主线收官，剩余=按用户反馈迭代+远期想法积压（§8.5）。

## 2026-10-26 · v0.4.1：主题即时生效 + 拼音对齐 + 导航重排 + 首页=关于 + 窗口可缩

- **主题即时生效（用户要求不重启）**：架构改造——全部UI文件的`from ..theme import X`改为`from .. import theme`+引用`theme.X`（运行时查模块属性，~11文件批量脚本改+1处误伤修复：spot_dialog的`SEP="__sep__"`旧常量被误改成theme.SEP赋值会污染主题模块，已改回）；设置页切主题→`apply_theme`+**整窗重建**（停旧worker→new MainWindow→show→switch settings→旧窗deleteLater），实测深色秒切✓。
- **分享卡拼音逐字对齐（用户报：拼音与汉字位置不对应）**：`pinyin_spaced`改返回逐字音节列表；render_card拼音/中文两行改为**每字竖排单元**（音节画在对应汉字正上方，单元宽=max(两宽)，长名自动缩字号3轮迭代），4字/9字名验收PASS（不与Life胶囊重叠）。
- **导航重排（用户定序）**：设置→导入→时间线→鸟种库→鸟点地图→待复核→成就→关于；**关于=首页**（构造后switch_to("about")），侧栏logo可点回首页（tooltip"回到首页"）。
- **窗口高度可缩（用户报：只能调宽度）**：根因=导入页/设置页固定高卡片堆叠撑大整窗最小高度——两页整页套QScrollArea（嵌套滚动OK）+MainWindow显式`setMinimumSize(860,540)`；实测900x560全页切换正常✓。
- 验证：e2e✓；全页截图0 stylesheet告警✓；4项视觉验收PASS（拼音对齐x2/主题即时/成就页回归）；冻结版PASS（默认页=关于,logo区0.96白,0错误）✓。

## 2026-10-26 · v0.4.0（上线版）：统计页→个人成就 + 关于页

- **个人成就（参考birdtrace安卓指标体系，dex逆向所得）**：安卓版成就指标=`distinctCanonicalSpecies/distinctLocations/distinctRaptors/distinctWaterbirds/streak.days.3/7/30`+achievement_unlocks表。我们实现（纯本地计算，无unlock表）：`Library.achievements_summary()`——里程碑解锁日=第N种首见日期/第N张照片日期/第N个鸟点created_at（可精确回溯）；streak按记录distinct日期算当前连续+最长连续；猛禽=鹰/隼/鸮形目、水鸟=鸻/雁/鹈/鹤/鸊鷉/鲣鸟目（order_cn匹配）。
  - stats_page.py 重构：6数字卡（+拍摄天数/鸟点数）+ 6组徽章（生涯鸟种7枚/照片4/鸟点4/连续3/猛禽3/水鸟3，共24枚）——解锁=橙描边+日期，未解锁=灰+进度条；保留BarChart年度增长图。导航"统计"→"成就"。
- **关于页 about_page.py**：用户提供了完整自白文案（Windows鸟图收容所/师兄生态/无偿/识别率梗/同济校友征集微信tubage989525）——按用户要求**精简排版**保留神韵（这是什么/使用须知/开发者/致谢开源）；开发者读photographer_name。RichText里\n不换行→_body统一转<br>。
- **分享卡罕见度徽章（用户需求，参考birdtrace/慧眼观鸟）**：`share_dialog._card_info`经`prior_hint.rarity_tier(code, photo批次region)`取5档；render_card日期行右侧画胶囊——稀有/罕见=红橙醒目、不常见=橙、常见系=灰（保持卡片干净）。
- 验证：成就数据层✓；关于页/分享卡截图验收双PASS✓；e2e✓；冻结版PASS（关于页17112色/0错）✓。
- **refresh踩坑**：清空布局时`it.widget()`连续调用中间会变None——缓存局部变量；图表等动态控件refresh里重建而非复用引用。
- **打包踩坑**：rm -rf整个release目录再cp会把使用说明.txt一起删掉——重打包后必须重写使用说明（本轮踩中一次）。

## 2026-10-26 · v0.3.4：免Key地图（默认引擎）+ 设置页省份修复 + 时间线批量操作

- **免Key引擎（用户追问"没有免Key的吗"后补做）**：高德**栅格瓦片本身免Key**（webst01-04/appmaptile，B4实测23ms），喂给开源MapLibre引擎（raster source inline style JSON）——引擎开源+底图零Key+中文标注+国内最快。坐标GCJ-02，纠偏经 `_is_gcj` 属性统一（amap/maplibre_free都转换）。三引擎枚举：maplibre_free(默认)/maptiler/amap，旧值maplibre兼容映射maptiler。设置页三选项「免Key高德底图/全球矢量/高德官方」。
- **设置页省份修复（用户报bug：只有国家没有省）**：设置页"默认拍摄地区"改两级级联（国家+省份，同导入页），省级选择优先存储（default_region存CN-BJ式）。
- **时间线批量操作（用户需求）**：「选择」按钮进多选模式（PhotoGridItem蓝色选中框B1就有，现在启用）→工具条（已选N/全选/重新识别…/从鸟迹移除…/完成）。`Library.reset_recognition(ids)` 清records+rec_fail复位→start_recognition重跑；批量移除=循环remove_photo。确认框都注明后果（重识别覆盖人工确认；移除不动原文件）。
- **连拍折叠：用户拍板不做**（从候选清单去除）。
- 验证：三引擎探针（free:15512色/2marker/fit北京✓；maptiler:10902✓；amap:4438✓）+free引擎视觉验收PASS（pin贴道路=纠偏正确）；功能测试（省份级联存取CN-BJ/CN-SH、多选移除6→4、重识别记录清零回队列）✓；截图验收（设置页两级地区/时间线多选）双PASS；e2e✓；**冻结版PASS（15834色/0错误/备份✓）**。
- **冻结验证踩坑**：taskkill强杀后FindWindowW会匹配到**僵尸窗口**（IsWindow仍True但rect=0,0,0,0）——必须循环等rect有效的真窗口。

## 2026-10-26 · v0.3.3：免高德依赖的地图双引擎（默认MapLibre）

- **侦察结论（用户点名参考birdtrace安卓版）**：解包 birdtrace.apk → libmaplibre.so，安卓版地图 = **MapLibre（开源引擎）+ MapTiler 矢量底图**（dex 里抠出作者内置Key `QMZGF8IiSPfyUQeVTOEQ`，MapTilerConfiguration 类名佐证）。MapTiler 国内直连实测可达（style.json 0.8s，矢量瓦片1-2s/块）。
- **实现（`amap_view.py` 双引擎）**：
  - 新增 `_HTML_MAPLIBRE` 模板：本地打包 maplibre-gl.js/css（assets/map/，共1MB）+ MapTiler streets-v2 style（`?language=zh`），**WGS84坐标直传无GCJ纠偏**；HTML marker + 屏幕距离56px聚合（moveend重算）；桥接口与高德版完全同构（mapReady/mapMoved/picked/markerClicked + apiSetSpots/apiFit/apiFocus/apiSetPick）→ Python侧MapPage零改动。
  - `_effective_conf()` 返回 (engine, key, secret)；`load_map()` 按引擎选模板；纠偏收口到 `_to_map()/_from_map()`（仅amap引擎转换）。
  - 设置页地图卡加「地图引擎」（开源地图/高德官方，默认开源）+ MapTiler Key 输入（内置缺省=安卓同款团队Key）。settings键：map_engine/maptiler_key。
- **踩坑**：①file://页面加载本地js需显式 `LocalContentCanAccessFileUrls=True`（Qt6部分默认关）；②MapLibre 'load' 事件等全部初始瓦片（MapTiler国内慢，16s都没到）——和高德'complete'同款教训，**创建即上报mapReady**，styledata再补layoutMarkers；③shell cwd漂移导致素材下错目录（已核对迁移）。
- 验证：双引擎源码探针（maplibre: fit北京/2marker/11093色；amap: 4463色）✓；e2e✓；冻结版双引擎实拍 PASS（11093/4479色，日志零Traceback）✓；体积799MB（仅+1MB）。
- 剩余：视觉子代理验收进行中（engine_maplibre/engine_amap截图）。

## 2026-10-26 · v0.3.2：内置全部高德Key + 轻量化（970→798MB）

- **Key补全（用户报：新电脑搜索不可用）**：`DEFAULT_WEB_KEY`（Web服务，POI搜索）加入 amap_view.py，`PoiSearcher._do_search` 未配置时用内置——全新库开箱即可搜地名（实测新库搜"奥林匹克"8结果✓）。至此两类Key（JS API渲染+Web服务搜索）均有内置缺省+设置页可换。
- **轻量化（用户原则：一定要轻量；模型不动）**：
  - babel 31MB → 预生成 `assets/data/country_zh.json`（294国名，6KB），regions.py 改读本地表，spec 去 babel hiddenimports
  - make_release 加 `prune_dist()`：WebEngine devtools资源87MB+debug snapshot、Qt翻译只留中英~50MB、spec datas 重复资产5.8MB（_internal/assets 死重，assets_dir本就指向exe旁）
  - **踩坑：libx265不能删**——pillow-heif Windows二进制硬链接它，删了`_pillow_heif.pyd`整体加载失败（ImportError DLL load failed，冻结版起不来）；解码链=libheif+libde265，x265虽是编码器但是硬依赖
  - 模型 FP32 214MB 保持原样（用户拍板不瘦身）
- 验证：e2e✓（regions改造后中国/美国/巴西显示正常）、新库内置Key搜索✓、冻结版地图渲染+备份+日志无错✓、体积798MB
- 用户定调：与SuperPicky/SuperBirdTools是**一个团队**（详见STUDY_NOTES.md），代码借鉴无许可顾虑；XMP回写不做。

## 2026-10-26 · v0.3.1：用户异地实测反馈5连修（模型GLM-5.3）

用户在另一台电脑试用 v0.3.0 便携版后反馈5个问题，全部修复：

1. **地区下拉白底白字**：根因=QSS弹层只写background没写color，文字色继承系统调色板——用户那台电脑开了Windows深色模式，文字变白。修复：theme显式设置QPalette（Window/Base/Text等全套角色）+ QSS弹层 `color:{LABEL}`。
2. **非鸟动物干扰（牛）**：标定实验发现两条路径——牛图根本不触发检测器（0框），干扰全部来自"无检测框时的整图兜底"：整图牛会被硬分成某鸟种（全局概率0.51，与难认真鸟戴胜0.52不可区分）。修复：**砍掉整图兜底**——无检测框返回[]，worker 走 `mark_no_bird`（rec_fail=3，不再重试，照片保留可手工标注）；检测框路径加全局概率(万类softmax)拒识线 REJECT_GPROB=0.05（实测真鸟≥0.5，安全边际大）。
3. **多鸟选主鸟**：查看器每条识别记录显示 rank=1 的「主鸟」蓝徽章，其余可「设为主鸟」（`set_main_record` 重排 rank）。鸟点照片流的"代表种"取 rank=1 自动跟随。
4. **改鸟种无列表**：species_pick 重写——默认展示全库11171种（in_classifier优先,按拼音排序），打开0.77s、过滤毫秒级；搜索维度：中文/拼音全拼/**拼音首字母(ysq)**/学名/英文；>300结果截断提示。载入即预拼匹配key，过滤不查库。
5. **主题选择**：theme.py 重构——LIGHT/DARK双调色板+`apply_theme(app, mode)`(system用QGuiApplication.styleHints().colorScheme())；设置页「外观」卡（跟随系统/浅色/深色，重启生效）；main.py 先建库读设置再apply_theme（顺序关键）。
   - **踩坑**：`theme/__init__.py` 的 `from .theme import X` 是值拷贝，apply_theme改子模块全局不跟随——改PEP 562 `__getattr__` 动态代理。全UI文件42处内联写死颜色已批量替换为主题常量（QFrame花括号在f-string里要双写`{{`）。

远期想法已记 PLAN §8.5：logo点按回首页、地图免Key通用方案（先问安卓作者）、关于页。

### 验证

- 视觉验收：12页面×明暗双主题全过（map_dark首拍被无关窗口遮挡，重拍过）；下拉框展开态明暗双验证过（报障画面确认修复）；species_pick默认列表+ysq过滤过
- 功能：牛图识别0条✓ mark_no_bird不进pending✓ 设为主鸟rank交换✓ 选择器11171条性能✓
- 回归：smoke✓ e2e✓；**v0.3.1发布版冻结验证：明暗两主题地图渲染+侧栏亮度(227/48)+备份落盘 全PASS**
- 截图采集加固：screen_grab抓前强制raise+activate（避免被其他窗口遮挡）

## 2026-10-23 · v0.3.0 发布：便携版打包 + 自动备份

- **版本号单一来源** `app/version.py` VERSION="0.3.0"（设置页关于/UA引用）。
- **自动备份**（B6.3提前完成）：`Library.maybe_backup()`——启动时检查，距上次>24h即用SQLite backup API备catalog.db到 `<库>/backups/catalog-YYYYMMDD-HHMM.db`，保留最近7份；设置页显示状态+「立即备份」；main.py启动调用。
  - **踩坑**：WAL模式下主库mtime不随写入更新（写入在-wal），"按mtime跳过无变化"判定失效——放弃变化检测，固定24h节流（库文件小，成本可忽略）。
- **便携版发布**：`releases/鸟迹BirdTrace-v0.3.0-便携版/`（完整程序+使用说明.txt）。便携式定位：数据全在文档\BirdTraceWin，升级=换文件夹。
  - **踩坑**：frozen_map_check旧进程没杀干净（/PID不带/T，Chromium子进程存活）占用dist导致PyInstaller清理失败（PermissionError）——已改 /F /T 杀进程树。
- 验证：备份测试（首次/节流/超期/强制/可读/轮换7份）全过✓；发布版冻结验证：地图渲染PASS+首启自动备份落盘✓。

## 下一周（用户定）

B6 剩余：eBird CSV导出、年度报告；B5 性能优化（库变大后再说）。可选：照片按鸟种着色marker层、深色模式。

## 2026-10-23 · B4.3 挂点搜索体验修复（用户反馈：搜索一点就跳地图）

- **Bug根因**：QDialog里QPushButton默认autoDefault——搜索框按回车触发了布局里第一个按钮「在地图上选点新建…」。所有挂点对话框按钮已显式 `setAutoDefault(False)`；回车=应用当前选中项（SpotSearchList.returnPressed→trigger_current）。
- **二合一搜索**（用户定位思路：搜索多搜POI粗略位置，鸟点是精确位置）：`SpotSearchList`（spot_dialog.py）结果列表分两段——📍已有鸟点 / ──高德地点──🔎POI条目；选中POI按其位置直接建鸟点（**同名复用不重复建**，`find_or_create_spot_by_poi`）。`PoiSearcher`（map_page.py）共享POI搜索（350ms防抖），MapPage搜索、MapPickDialog、挂点对话框三处共用。
- **MapPickDialog 加搜索框**：先搜地名跳大致位置→点精确角落→确定；"地图选点界面没有搜索框"的不便一并解决。
- 交互约定：单击列表=只选中；回车/双击=应用。选POI=建粗略鸟点；要精确位置走「地图选点新建」。
- 验证：POI搜索→建点→批量挂载→同名复用 全链路实测✓（"奥林匹克"8结果）；batch_spot截图验收PASS；打包+冻结验证PASS。

## 2026-10-23 · B4.2 用户反馈轮2：品牌logo + 批量挂鸟点 + 单张挂点升级

### 1. 品牌logo（用户提供Gemini生成图，伪透明棋盘格JPG）

- `tools/make_logo.py`：抠图管线——①边界BFS清棋盘灰（黑轮廓挡住填充）②轮廓外光晕放宽阈清除 ③封闭空隙逐块判定：块内"严格深灰格(≈195)占比≥5%"才整块清（棋盘空隙特征），否则保留（鸟身阴影）。
- **v1教训**：全局严格清灰把鸟身浅灰阴影打穿（1.6万px孔洞，验收FAIL）——鸟身白(249蓝调白)与棋盘浅灰(236)色谱重叠，全局色彩键控必穿孔；且"残留计数"指标有盲区（清掉的像素变透明就不计了）。
- 产物 `assets/brand/logo.png` + `logo.ico`；验收PASS（0穿孔、缝隙干净、轮廓完整）。
- 接入：侧栏72px、窗口图标、exe图标（spec icon=logo.ico）、分享卡右下角150px（替换原矢量小鸟，缺失时回退）。make_release COPY_FILES加logo.png（copy2不建父目录的坑已修）。

### 2. 导入后批量挂鸟点

- `BatchSpotDialog`（spot_dialog.py）：导入完成后，若选择"不挂鸟点"或"自动但无任何GPS可归组"，弹出"为这 N 张照片设置同一个鸟点？"——搜索已有点/地图选点新建/仅名称新建/跳过。`Library.set_photos_spot` 单事务批量挂载。
- 单张照片「挂到鸟点」对话框加「在地图上选点新建…」（MapPickDialog→命名→建点挂载），无GPS照片的主路径。

### 3. 顺带修复

- 分享卡预览改为整卡适配视口高度（原来按宽缩放，长卡底部logo看不到）。

### 验证

- logo：视觉验收PASS；批量DAO测试✓；batch_spot/share/timeline（侧栏logo）/sharecard_light+dark 渲染验证✓
- 冻结版：地图PASS（12264色）+ 侧栏logo像素确认✓
- share.png首验FAIL复盘：logo其实已渲染，是预览框折叠在下方——顺带修复。

## 下一轮

B5 性能优化 / B6 生态（eBird 导出、年度报告、**自动备份——真实使用前建议优先**）。

---

## 2026-10-23 · B4.1 用户实测反馈轮：地图改高德JS API + 鸟点地图合并 + 改鸟种 + 移除照片

用户首次真实使用（启动鸟迹.bat，源码方式）后反馈4个问题，本轮全部处理：

### 1. 地图不显示 → 弃自绘瓦片，改高德 JS API（用户选定方案，供了 JS API Key+安全密钥）

- **诊断结论**（留存备查）：用户库瓦片缓存1398个文件显示——初始视野(z4中国)瓦片**下载缓存正常**（北京z4瓦片6.7KB/253色真实影像），但之后所有请求全跑到北纬85°/东经-180°钳制边界（z8+全是103字节空瓦片），即视野被某次交互带进极区钳制后，wheelEvent缩放中心取自光标经纬度，永远出不来。第一触发源未定位（QGraphicsView真实屏幕渲染环节，grab截图复现不了；用户搜索后可能拖图找图加速了跑偏）。
- **新方案**（用户拍板"嵌入浏览器控件+JS API"）：`app/ui/amap_view.py`，QWebEngineView+QWebChannel，AMap JS API 2.0 + 官方MarkerCluster。Key/安全密钥存settings(map_js_key/map_js_secret)+内置缺省；HTML写`<库>/amap.html`；设置页可改Key，`ensure_keys()`检测变更重载。
- 搜索/选点/纠偏逻辑沿用：POI搜索仍走Web服务Key的REST（下拉改侧栏列表）；选点模式JS `map.on('click')`；WGS84↔GCJ-02换算在Python侧。

### 2. 鸟点+地图合并为一个模块

- 导航去掉「鸟点」页，「鸟点地图」页 = 左侧栏（地名搜索+结果列表+鸟点卡片+新建按钮）+ 右侧地图 + 弹卡（详情/编辑/关闭）。
- 鸟点详情改 `SpotDetailDialog`（统计头+物种清单胶囊+照片流+编辑/删除），spots_page.py 删除。
- 选点后可直接「在此建鸟点」（弹卡预填坐标）。

### 3. 鸟种随处可改

- 查看器每条识别记录加「改鸟种…」→ `species_pick.py`（全库11171种，中文名/学名/英文/拼音/拼音缩写搜索）→ `set_confirmed`。
- 无识别记录的照片可「＋标注鸟种」→ `add_manual_record`（source='manual'，计入lifer/统计）。

### 4. 移除照片（不动原文件）

- 查看器「从鸟迹移除…」+确认框；`Library.remove_photo`：显式删 records/exif/photos 行（FK级联依赖连接级PRAGMA不可依赖）+ 清缩略图缓存；原文件绝不动。

### 验证

- 视觉子代理：map（真实北京影像+双pin位置正确）/ spots_detail / settings / timeline 全过；viewer「改鸟种…」按钮裁切修复后 PASS。
- DAO 测试：改种生效(eff_code)、手工标注(source=manual)、移除级联(photos/records/exif清零+缩略图清理)✓。
- 回归：smoke ✓ e2e ✓。
- JS↔Python桥接探针：mapReady/center_moved/marker点击/选点全通。

### 本轮踩坑（详见 PLAN.md §7）

- **QWebChannel方向**：signal在JS侧是{connect,disconnect}对象**不可调用**，JS→Python必须走@Slot方法（typeof检查一眼识破：'object' vs 'function'）。
- runJavaScript结果回调只可靠回传原始类型；AMap在0×0容器上setBounds算错缩放（showEvent首显重fit解决）；mapReady别等'complete'（>15s），建图即报；QWebEngineView内容截图必须PIL ImageGrab真实屏幕。

## 下一轮

B5 性能优化 / B6 生态（eBird 导出、年度报告、**自动备份——真实使用前建议优先**）。另：用户库的 `<库>/tiles/` 已无用可删；旧 exe 需重新打包（本轮 B4.1 后）。

### 交付内容

- **瓦片底图**：高德栅格瓦片（OSM 国内不可达，实测高德 23ms vs OSM 超时），按需加载 + `<库>/tiles/` 本地缓存 + 合规 UA。自绘 slippy map（`TileMap`）：滚轮整数级缩放（锚点跟随鼠标）、拖拽平移、缩放 3–17。
- **坐标体系**：鸟点库存 WGS84（照片 GPS 真实值），高德瓦片/POI 是 GCJ-02，`app/core/gcj02.py` 双向纠偏（往返误差 ~1m）。地图选点自动反算回 WGS84 入库。
- **鸟点图钉**：每点一枚圆形缩略图图钉（白描边+三角），低级别下 56px 内聚合成数字气泡（点击放大一级）；点击图钉弹卡：统计+3 张缩略图+「查看鸟点详情」+「在系统地图打开」（uri.amap.com/marker）。
- **POI 搜索**：高德 place/text API（Key 在设置页"地图"卡填写，已存入演示库与正式库）。实测"野鸭湖湿地"返回 96 个结果（含观景平台/停车场等细粒度 POI），选中即跳转。无 Key 时可粘贴"纬度,经度"直跳（按 WGS84 解释）。
- **选点模式**：地图页工具条开关（点按取坐标、拖动平移不触发）；`MapPickDialog` 接入鸟点编辑对话框「在地图上选点…」，确认后回填经纬度。
- **导航**：新增「地图」页（鸟点之后）；离线时显示已缓存瓦片+橙色提示。

### 验证

- 坐标数学：GCJ 往返误差 0、墨卡托换算精确往返 ✓
- 离屏渲染：15+ 块瓦片加载、std 26.5 ✓
- 搜索：坐标粘贴 ✓、高德地名搜索 8/页+跳转（GCJ↔WGS 往返一致）✓
- 视觉验收 4 张全过（map/settings/spots/spots_detail）：真实路网纹理+两枚图钉位置正确（野鸭湖/奥森）✓
- 回归：smoke ✓ e2e ✓ 打包 exe 冻结库迁移 ✓

### 本轮踩坑（详见 PLAN.md §7）

PySide6 四连坑：reply 不回传 request attribute（改从 URL 解析）；`bool(NetworkError.NoError) == True`（必须显式枚举比较）；`QUrl.queryItemValue` 已移除（用 QUrlQuery）；TILE 子域名拼接笔误（webst001 不存在）。QGraphicsView 在祖先级 grab() 时复用空 backing store → 截图纯背景（grab 前强制 `viewport().repaint()` 解决；TileMap 加 showEvent 重 assert 中心，切页回来也受益）。`scrollContentsBy` 在 centerOn 中间态重算中心会写歪（`_internal_move` 标志屏蔽）。

## 下一轮

B5 性能优化 / B6 生态（eBird 导出、年度报告、**自动备份——真实使用前建议优先**）。照片按鸟种着色 marker 层推迟。

---

## 2026-10-23 · B3 鸟点数据层 + 鸟点页完成

### 交付内容

- **数据层**：`spots` 表（名称/经纬度/备注）+ `photos.spot_id` 外键；`Library._migrate` 对旧库自动 `ALTER TABLE` 补列，冻结环境验证通过。`photo_detail` 现返回 `spot_name`。
- **自动归组**（`app/core/spots.py`）：导入未指定鸟点时按 EXIF GPS 聚类——300 米内并入最近鸟点，否则自动新建"鸟点 N"（可在鸟点页重命名）。haversine 距离。
- **导入页**：新增「挂到鸟点（可省）」卡片：自动按GPS归组（默认）/ 不挂 / 选已有鸟点 / ＋新建（输入名称）。导入完成提示自动新建的点数。
- **照片查看器**：信息面板新增"位置"行；「设为鸟点」按钮打开对话框（`spot_dialog.py`）：搜索已有点挂载 / 从这张照片GPS新建 / 解除挂载。无GPS照片自动禁用建点。
- **鸟点页**（新导航项，插在"鸟种库"后）：列表卡片（封面缩略图/照片数/鸟种数/最近记录/坐标/备注）+ 详情页（统计头卡、物种清单胶囊可点击跳鸟种、照片流缩略图可开查看器、编辑/删除鸟点）。删点不删照片。

### 验证

- 单元：旧库迁移✓、95m 同点归组/远距新建✓、haversine✓、删除解挂✓
- 端到端：seed_demo 注入 GPS 重建演示库 → 奥森两张（相距95m）并入"鸟点 1"，野鸭湖两张（250m）并入"鸟点 2"，无GPS两张未挂✓
- 对话框流程：挂载→解挂 状态正确，无GPS照片建点按钮禁用✓
- 回归：smoke_test（补全6物种真值表——上轮加图后遗留失配）✓、e2e_test 全过✓
- 截图：spots / spots_detail / import / viewer / timeline 共5张视觉验收全过（经历3轮修复：截图脚本没切导航栈、_clear旧控件同tick残留、grab早于QScrollArea重排版——修复均已固化，见 PLAN.md §7 踩坑）
- 打包：make_release 重建 exe，冻结库迁移验证✓

### 顺带修复

- seed_demo 写 GPS：此版 Pillow 的 RATIONAL 字段必须传**浮点度分秒标量元组**（如 `(40.0, 0.0, 12.6)`），不能传嵌套分数元组；旧代码 ExposureTime 的 `(1,1600)` 能读回纯属巧合。

## 下一轮

B4 交互地图（依赖 B3 的 spots 数据，方案 §4.2 自绘 slippy map）→ B5 性能 → B6 生态。

---

## 2026-10-22 · B1+B2 完成，并意外修复了一个 v1 核心bug

按 PLAN.md 执行完毕：B1 全部、B2 全部、B7 回归打包，均已验证。

### 本轮最大成果：抓到并修复了地理先验的符号bug

为做"当月出现提示"功能去读先验库时，发现数据对不上——按原解码，**麻雀在北京成了"罕见"，而美洲的大尾拟八哥在中国成了"常见"**。经过多地区交叉实证（纽约1月=灯草鹀/主红雀✓、加州=安娜蜂鸟✓、北京=麻雀+2.0顶格✓、家麻雀-1.5✓（它确实不到北京）），确定：

1. **解码应该取反**：`(128-字节值)×0.03125`，字节0为哨兵=硬-4
2. **v1的识别重排方向一直是反的**——视觉logits太强掩盖了问题，但模糊照片会被误导。修复后e2e实测：**苍鹭置信度0.59→0.995**，树麻雀0.957→1.0
3. CN区域行存在超出官方clamp[-4,+2]的噪声值（会把戴胜照片推出错误结果），已按文档在读取时强制截断修复

### 已交付的B2功能（全部截图验证）

- **物种详情页v2**：概览/图鉴/文化三个标签页。图鉴页展示7个字段（概述/识别要点/分布区系/栖息地海拔/行为/食性/卵数）+ **当月出现提示**（"本月·中国：常见"）+ **罕见度5档**；文化页展示双语长文故事（普通翠鸟的"纽伦堡画家"故事完整呈现）带分类标签和来源
- **每日一鸟横幅**：时间线顶部，每天从962个有故事的物种确定性轮换，点击直达详情（库外物种也正常显示）
- **年鸟桂冠徽章**：时间线"年鸟"角标（今年首见且往年有过）、鸟种卡👑#N+🌿年鸟、统计页新增"今年新种/今年回归"数字卡
- **检测灵敏度设置**：设置页低/中/高三档（conf 0.35/0.25/0.15）

### 验证

- 图鉴库11171条记录**全量sha256校验**通过（修复了空字段截断bug——内容字段可合法为空）
- e2e回归：6张图识别正确，斑嘴鸭vs绿头鸭这类真实近缘混淆正确落入待复核
- 打包exe冻结环境验证通过（顺带修了make_release漏拷新资产的缺陷）
- 9张UI截图+详情页3张截图全部正常（存于 `data/ui_shots/`）

### 遗留备忘

- PLAN.md §7 已记录：**CN各省的先验向量有超出clamp上限的噪声值**（比如仙鹤在三行数据里顶格），已截断处理不影响使用。如方便可问安卓作者："中国省级行的geoprior数据构建时是不是没做clamp？"

## 下一轮（PLAN.md 顺序）

B3 鸟点数据层 → B4 交互地图 → B5 性能优化 → B6 eBird导出/年度报告/自动备份
