# B4 生命周期与并发 整改报告

- 分支：`task-b4`（基线 `f28c759`；仅在本 worktree `D:/tmp2/_task_b4` 工作）
- 范围：`BT-DB-006` + `BT-LIFE-EXIT-001`（统一退出停止）、`BT-ASYNC-001`（POI 代际保护）、`BT-MAP-002`（编辑鸟点清空坐标，B5 单文件所有权代做）
- 原始输出：`docs/impl_41/B4/raw/`；实际命令与退出码见 `docs/impl_41/B4/raw/commands.txt`

## 一、逐项修改

### 1) BT-DB-006 + BT-LIFE-EXIT-001：统一退出停止流程

按 V12 §3.9 实现「拦截关闭 → 禁止新任务/清队列 → 通知全部 worker 停止 → 按序等待（扫描→导入→识别→其他，单线程默认 5s、总上限 15s，可配置）→ 全部停止后 flush Sidecar → 关闭连接 → 放行退出」；超时保持可控（不 flush/不关库/不退出），弹窗列出剩余 worker 与已等待时长，可继续等待/重试等待/强制退出。

**app/controller.py**
- 新增 `write_forced_exit_marker(root, workers, extra=None)` / `force_exit_with_marker(...)`：独立原子标记 `<库>/.forced_exit.marker`，复用 B1 `app.core.db_safety.write_replace_atomic`（同目录独占临时文件 → 写 + fsync → `os.replace`），JSON 含时间戳、`time`、`pid`、`workers`、`library`；全程不碰 SQLite；写失败返回 `(False, err)` 不退出；成功后才调用 `os._exit(1)`；不执行 flush/关库。
- `_RootsScanThread`：新增协作停止标志 `stop()/is_stop_requested()`；每目录边界检查停止；线程结束时关闭本线程 SQLite 本地连接（仅非主线程）。
- `AppController` 退出状态机：
  - 禁用新任务：`start_recognition/start_aesthetic_backfill/start_burst_regroup/queue_video_thumb_retry/wake_video_queue/_auto_scan_roots/_video_tick/_flush_sidecars_tick` 及完成回调在退出中直接返回/停表；退出开始停 `_sc_timer`/`_vid_timer`、清空 `_vid_retry` 队列。
  - 统一收集 worker：常用目录扫描线程、导入线程/导入预览线程、识别 `RecognizeWorker`、美学 `AestheticWorker`、连拍 `BurstWorker`、`auto_cull_dialog._LIVE` 中的清晰度 `SharpnessWorker`、临时识别页后台（`_decode_all`/`_proc`，调用既有 `on_app_closing`）。阶段顺序固定 `0 扫描 → 1 导入 → 2 识别 → 3 其他`。
  - 非阻塞轮询等待（50ms QTimer，保持 UI 响应），状态栏 `shutdown_progress` 显示「正在停止后台任务：<剩余项列表>」；`shutdown_timeout` 信号携带剩余项与已等待秒；`continue_waiting()/retry_waiting()` 支持再等一轮/重新发停止请求；全部停止后 `_finish_shutdown()` 才调用 `flush_sidecars()` 并关闭主线程 SQLite 连接（随后重置主线程线程本地连接以兼容非进程退出场景），记录 `last_shutdown_report` 与 `shutdown_trace`。
  - 保留旧 `stop_bg_workers()`（同步/兜底，不弹窗，严格遵守「未全停不 flush/不关库」）与 `handle_app_quit()`。
  - `force_exit(workers)`：未停时强制退出入口，标记写失败返回 `(False, err)` 且不调用 flush/close。

**app/core/worker.py**
- `RecognizeWorker`：
  - `stop()` 置协作停止事件，启动收尾线程按 §3.9 子进程策略：关 stdin → 宽限 3.0s → `terminate()` → 等 2.0s → `kill()`；`child_exit_code` 记录退出码并在 `finished_all` 汇总中带 `stopped`/`child_exit_code`。
  - 停止派发新任务；停止时在飞结果若已返回仍完成当前照片落库；子进程被终止导致无结果的在飞任务保持 pending，**不**调用 `bump_rec_fail`、不改人工标注。
  - 正常完成路径与崩溃路径原有逻辑保留；线程结束关闭本线程 SQLite 连接（仅非主线程）。
- `GroupRescueWorker`：`stop()` 关闭 stdin；循环中停止检查；finally 按同一宽限/terminate/kill 策略收尾并记录 `child_exit_code`。

**app/ui/import_page.py**
- `PreviewThread` / `ImportThread`：补 `finally` 关闭本线程 SQLite 本地连接（仅非主线程）；`PreviewThread.run` 首段循环增加停止检查；`ImportThread` 增加 `stop()`/`is_stop_requested()` 别名。
- `ImportPage`：新增 `_shutdown_blocks_tasks()`（读 controller 退出状态）阻止退出中启动新导入/预览/扫描；`request_stop_background()` 辅助入口。

**app/ui/main_window.py**
- `closeEvent` 改为统一退出入口：首次关闭先保存几何/筛选/地图视角等状态，然后 `begin_shutdown()`；有 worker 时 `e.ignore()` 异步等待，无 worker 时同步 flush/关库后直接放行；退出中重复关闭忽略。
- 新增 `_on_shutdown_progress`（状态栏显示进度）、`_build_timeout_box`/`_ask_timeout_action`/`_confirm_force_exit`/`_show_marker_write_failed`（超时对话框：继续等待/重试等待/强制退出，列剩余 worker 与已等待秒；强制退出需二次确认并说明风险与下次启动自动对账；标记写失败弹明确提示并回到等待对话框，不退出）、`_on_shutdown_timeout`（失败重试循环/继续等待）、`_on_shutdown_finished`。
- `aboutToQuit` 改接 `_on_about_to_quit` → controller `handle_app_quit()`（正常关闭完成后为空操作；程序性 quit 时尽力同步收尾）。
- 临时识别页 `on_app_closing` 移交统一退出流程的 worker 收尾项，不再在 closeEvent 提前单独执行。

**启动恢复接口说明（app/main.py 无需改动）**
- 现有 `app/main.py` 已通过 B1 `app.core.db_recovery.startup_gate` 走 T0–T14：T1 读取 `.forced_exit.marker`（`had_forced_exit`）→ T5 取锁 → T6–T9 `reconcile_ops_journal` → T10 normal 备份 → T11 Library（迁移）→ T12 `flush_sidecar_dirty` → T14 删除 marker；取锁失败/未收敛保留 marker、不迁移。B4 的 marker 写入与该接口一致，无需改 `main.py`。

### 2) BT-ASYNC-001：高德 POI 请求代际保护

**app/ui/map_page.py**
- `PoiSearcher`：
  - 新增 `_generation`（只增不减）、`_active_token`、`_reply_tokens`；`search()`、`_do_search()`、`cancel()` 均递增代际；`search("")` 立即发空结果并作废旧在飞请求；`cancel()` 停防抖且作废所有在飞响应（不发信号）。
  - 每个实际请求通过 `reply.setProperty("bt_poi_gen", token)`（并有 id 映射兜底）绑定唯一 token；`_on_reply` 解析前/解析后两次校验当前 token，旧请求的成功/网络错误/超时全部丢弃，不 emit `results`/`failed`。
  - 抽出 `_parse_amap_meta(obj, err) -> (pois, error)` 纯解析；`_parse_amap` 保留兼容入口。
  - 宿主 QDialog 的 `finished` 信号自动 `cancel()`。
- `MapPickDialog`：`done()`/`closeEvent()` 取消搜索。
- `MapPage`：`on_page_hidden()` 与 `closeEvent()` 取消在飞搜索；`_do_search()` 空输入清空结果并作废旧请求；输入坐标定位时取消在飞 POI 搜索并清空结果列表；`_on_search_failed` 独立槽。
- 覆盖场景：旧响应早于/晚于新响应到达、旧错误/超时晚到、连续快速输入防抖、清空输入、显式 cancel、页面离开/关闭、坐标搜索打断 POI 搜索。

### 3) BT-MAP-002：编辑鸟点可显式清空经纬度

**app/db.py（仅修改 `Library.update_spot` 一个函数）**
- 新增关键字参数 `clear_lat: bool = False, clear_lon: bool = False, clear_coords: bool = False`；`clear_coords=True` 等价同时清空。
- 兼容语义：`lat/lon=None` 仍表示「未提供=保留原值」；`clear_*` 显式写 SQL NULL；`name/note/short_name/city` 语义不变；维护 `_mark_dirty_tx(spot_id=...)` 与同事务提交不变。

**app/ui/map_page.py `SpotEditDialog._save`**
- 坐标输入框为空 → 传 `clear_lat/clear_lon`、`clear_coords`（空串视为显式清空；非空非数字文本按旧行为保留原值，不静默清空）；其它字段参数保持兼容。
- 清空/更新后经既有 `_mark_dirty_tx` 持久脏标记 → `flush_sidecars()` 同步 sidecar（spot lat/lon/name）；`MapPage.refresh()` 不再把无坐标鸟点作为 marker 发给地图；删除鸟点仍只解挂照片、不删照片行/文件（`delete_spot` 未改动）。

## 二、测试与证据

所有测试使用独立临时库/临时目录；新测试为真实 Qt 平台（`platformName()=windows`，未设置 `QT_QPA_PLATFORM`）。原始输出在 `docs/impl_41/B4/raw/`。

| 测试 | 退出码 | 结果 |
|---|---|---|
| `tools/verify_b4_exit.py` | 0 | PASS（0 failed）；覆盖 A 控制器顺序/超时/继续/重试/标记原子与失败不退出/子进程 exit(1)、B 真实线程（扫描/导入/识别子进程正常停止与强制终止/退出码/不记失败）、C 真实 MainWindow closeEvent（同步关闭、异步进度、真实模态超时对话框按钮点击、标记写失败回退等待、继续等待后 flush→close）、D 强制退出→B1 `startup_gate` + B3 dirty + ops_journal 联合对账收敛 |
| `tools/verify_b4_async_001.py` | 0 | PASS（0 failed）；PoiSearcher 代际、旧成功/错误/超时丢弃、连续输入、清空/cancel、真实 `MapPage`/`MapPickDialog` 业务入口（stub AmapView + 本地 stub 回复，无真实网络）；subprocess 连续 8 次退出码稳定 0 |
| `tools/verify_b4_map_002.py` | 0 | PASS（0 failed）；`SpotEditDialog` 清空→DB NULL、只改名保留坐标、更新坐标、显式清空 API/兼容、sidecar 同步、假 AmapView 的 MapPage.refresh marker 列表、删除鸟点不删照片/文件/sidecar 清 spot/人工标注保留 |
| `tools/verify_video.py` | 0 | ALL PASS（含 [9] 控制器 `_video_tick`） |
| `tools/verify_culling.py` | 0 | ALL PASS |
| `tools/verify_sidecar.py` | 0 | ALL PASS（含 update_spot 标脏/改名同步） |
| `tools/verify_b3_db_007.py` | 0 | PASS（逐调用点审计仍包含 `update_spot`） |
| `tools/verify_spot_segments.py` | 0 | ALL PASS |
| `tools/verify_shell_state.py` | 0 | ALL PASS（真实 MainWindow 多次打开/关闭/复用） |
| `tools/verify_import_enh.py` | 1 | 功能断言全部通过；仅因脚本最后调用全局 `check_i18n_static.py` 退出码=1 判 FAILED（98 处既有裸中文全在 `app/main.py` 等，B4 修改文件命中 0） |
| `tools/verify_spot_poi.py` | 1 | 环境限制：fresh worktree 无 gitignored `app/core/credentials_map_local.py` → 内置 `AMAP_WEB_KEY` 为空，首条“默认源=内置高德Key”断言失败；其余断言全过（含 UI 路径建点/地图选点） |
| `verify_spot_poi.py`（运行期注入 `AMAP_WEB_KEY='test_builtin_key'`，不改仓库） | 0 | ALL PASS（见 raw/verify_spot_poi_stub_key.txt） |
| `tools/check_undef_names.py` | 0 | UNDEF_CANDIDATES=0 |
| `tools/check_dead_code.py` | 0 | DEAD_BLOCKS=0 |
| `tools/check_i18n_static.py` | 1 | 98 处既有待处理；B4 修改 6 文件命中数=0（已 grep 计数验证） |

联合验证（verify_b4_exit D）细节：子进程真实创建 Library、人工标注/评分/鸟点 + 持久 dirty（未 flush sidecar），并留下 3 个进行中 ops_journal（`import_copy` dst_ready、`copy_export` part_ready、`rename_batch` verified）后调用 `force_exit_with_marker` 真实 `os._exit(1)`；父进程用真实 B1 `startup_gate` + 真实 `Library` 启动：
- `.forced_exit.marker` 被 T1 识别，T14 删除；无恢复标记残留；`ops_journal` 全部收敛删除，无 `_needs_attention`；
- `import_copy` src 未删、dst 保留且受限 INSERT 补登记（file_hash=日志 sha256）；`copy_export` part→final 落定且 part 清理；`rename_batch` src→dst 改名且 DB path 同步；
- 人工照片记录/评分/文件保留、人工确认记录保留；T12 把持久 dirty flush 成 sidecar（含人工标注、评分、鸟点新名称/坐标），dirty 清零。

## 三、未满足/未验证/需 lead 集成事项

以下不属于本子智能体独占文件集，未擅自修改，需 lead 集成/复核后 B4 的退出项才可宣称逐条完全满足：

1. **扫描线程「当前文件结束后停止」需 `app/core/scan.py` 配合**（拍板 5.9）：当前 `_RootsScanThread` 只在目录边界检查停止；`scan_increment(lib, root)` 无 `should_stop` 回调，单个大目录扫描期间不能按文件中断（超时可受控并进入超时对话框）。建议 lead 最小改动：
   - `scan_increment(lib, root, should_stop=None)`；在文件枚举/配对/主循环每个文件处理前检查 `if should_stop and should_stop(): break`（返回已收集结果）；
   - `controller._RootsScanThread.run` 调用 `scan_increment(self.lib, r, should_stop=self._stop_event.is_set)`（需与 scan.py 同时落地，当前未传 kw 以保持兼容）。
2. **`BurstWorker` 无协作停止 API**：`app/core/aesthetic_worker.py` 的 `BurstWorker.run` 未检查停止标志、无 `stop()`；controller 已用 `getattr(stop)` 兼容并在无 API 时记录 `no_stop_api`，只能等其自然结束/超时对话框兜底。建议 lead 在 BurstWorker 加 `_stop` 事件/在 `regroup_bursts`、`unify_burst_species` 循环检查（或可中断版本），controller 无需再改。
3. **临时识别页解码线程无协作停止标志**：`app/ui/temp_id_page.py` `_RawDecodeThread` 无 stop 检查；现有 `on_app_closing()` 只 `wait(1500)` + 杀 QProcess；若解码超过 1.5s 仍会留在超时列表，需 lead 加停止标志或缩短任务粒度（`temp_id_page.py` 非本批独占文件）。
4. **线程本地 SQLite 连接显式关闭**：`RecognizeWorker`/`ImportThread`/`PreviewThread`/`_RootsScanThread` 已在线程结束时关闭本线程连接；`AestheticWorker`/`BurstWorker`/`SharpnessWorker`（未在本批可改文件内）依赖线程结束后 `threading.local` 清理释放连接。如需逐连接严格显式关闭，建议 lead 在 `app/db.py` 加统一的 `close_thread_conn()` 并在各 worker `finally` 调用（注意 `db.py` 仅授权改 `update_spot`，本批未碰其他函数）。主连接已在 flush 后由 `_close_library_connections()` 关闭。
5. **未纳入统一 worker 列表的模态对话框线程**：导出/批量分享/年鉴 PDF/设置数据包/关于页检查更新等 QThread 由各自模态对话框管理（主窗口模态期间通常无法关闭主窗口）；`SharpnessWorker` 已通过 `auto_cull_dialog._LIVE` 纳入。若要求退出全量覆盖所有对话框线程，需 lead 在统一注册表/各对话框补挂接。
6. **未执行/未验证**：完整 113 个 verify 全量回归（按任务书由 B6/lead）；冻结包/真实模型/真实旧库/50k 规模；真实操作系统崩溃与断电（§3.8.6 残留，不宣称）；真窗口截图验收（本批为真实平台自动化运行、模态对话框真实按钮点击，但未产出截图）；`_RootsScanThread` 目录内逐文件中断（见 1）；`BurstWorker` 进行中强制停止（见 2）。
7. **环境限制（非 B4 回归）**：`verify_spot_poi.py` 首条断言与 `verify_import_enh.py` 的全局 i18n 静态检查失败均为 fresh worktree 既有环境/基线问题（缺 gitignored 地图 Key 文件、`app/main.py` 等 98 处既有裸中文），与 B4 修改文件无关；已分别用运行期注入 Key 验证全通过、以及 grep 证明修改文件 i18n 命中为 0。

## 四、结论

- 本批代码范围内实现了 V12 §3.9 的统一退出状态机、超时可重试/强制退出独立原子标记（写失败不退出）、下次启动交由既有 B1 `startup_gate` T0–T14 + B3 ops_journal/dirty 对账收敛；POI 代际保护与 BT-MAP-002 坐标显式清空已实现并通过本批专项与相关回归；人工标注/照片文件在强制退出对账测试中未丢失/未误删。
- 由于第 1–3 项需跨文件集成（尤其扫描线程逐文件停止、BurstWorker 停止 API）以及全量/真机验收未由本批执行，**不将 B4 记为最终验收通过**；请 lead 集成并复核后再统一验收。

## 五、lead 合并期集成更新（2026-12-16）

- §三-1 扫描线程逐文件停止：lead 已在 `app/core/scan.py` 为 `scan_increment(lib, root, should_stop=None)` 增加枚举/配对/主循环文件边界检查并返回 `cancelled`；`app/controller.py` 传入 `should_stop=self._stop_event.is_set` 并兼容旧两参 monkeypatch（签名探测）。提交 `e3effc2`；`verify_b4_exit` 重跑 exit 0。
- §三-2 `BurstWorker` 协作停止：`app/core/aesthetic_worker.py` 已加 `stop()/is_stop_requested()` 并在 `regroup_bursts`/`unify_burst_species` 步骤间检查与 `stopped` 汇总；`verify_b4_exit`/`verify_b4_async_001`/`verify_b4_map_002` 合并后均 exit 0。
- §三-3 临时识别解码线程停止：`app/ui/temp_id_page.py` `_RawDecodeThread` 已加 `stop()/is_stop_requested()` 并在解码前后检查，`on_app_closing` 先 stop 再 wait；B4 专项无回归（temp_id 相关回归见全量回归记录）。
- §三-4 线程本地 SQLite 显式关闭与 §三-5 模态对话框 worker 全量注册表仍未做，保持未验证/遗留；§三-6 全量回归与冻结包验收见 lead 报告。
