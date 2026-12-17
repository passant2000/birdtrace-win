> **2026-12-17 Post-audit 更正**：XMP 测试统一表述为“第三方 XMP 元数据兼容性测试”；产品范围不含 Lightroom 插件、集成、API、双向同步或所谓“Lightroom 往返流程”。本报告中历史提到的 Lightroom 仅作为第三方 XMP 命名空间/字段示例，原历史待验证项已改列为真实照片样本的第三方 XMP 元数据兼容性测试；最新验收状态以 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 为准。

# B6 子代理整改报告（隐私、发布与专项工程，13 项）

- 日期：2026-12-16
- 工作树/分支：`D:/tmp2/_task_b6`（分支 `task-b6`，基线 `f28c759`，含 B1/B2/B3 非日志修改）
- 依据：`docs/执行规格-41轮审查整改-2026-12-15.md`（V12 §3.4/§3.5/§3.6/§3.8/§3.11/§3.12/§十二）、
  `docs/执行规格-41轮整体整改-总问题台账与整改方案-2026-12-16.md`（B6 台账 13 项、§5.7/§5.8、§六 B6）
- 约束遵守：只在独立 worktree/分支工作；未修改主工作树 `D:/tmp2/birdtrace-win` 任何文件；
  未操作其他 worktree；未合并/推送/发布版本；未操作真实图库/真实 Cloudflare 生产资源；
  未修改 `app/db.py`、`ops_journal.py`、`db_reconcile.py`、`db_recovery.py`、`db_safety.py`、
  `importer.py`、`exporter.py`、`controller.py`、`main_window.py` 等禁止文件。
- 状态说明：本报告只陈述本批实现与**实际执行**的测试结果；未做真实 Cloudflare 真机、完整冻结包、
  真实模型、真实旧图库副本、真实照片样本的第三方 XMP 元数据兼容性测试。**不把上述未验证项写成已通过，也不把各问题
  写成"已解决"（仍需 lead 复核/集成/验收）。**
- 测试环境备注：worktree 预置了 `assets/data` 与 `assets/models` 联接；为运行 `verify_static_site`
  的图标断言，测试时从主工作树只读复制 `assets/brand/{logo.png,logo.ico}` 到本 worktree 的被忽略
  资产目录（未提交、未改主工作树）。`app/core/credentials_local.py` 在本 worktree 不存在（被忽略）。

## 1. 逐项修改与验证

> 每项均实际运行了业务入口/源码路径验证；命令与退出码见 §3 与 `raw/`。

### 1.1 BT-PRIV-001 静态站重建清旧图 / 唯一引用集 / 旧部署清理

- 修改文件：`app/core/static_site.py`、`app/core/site_sync.py`（+ `app/ui/settings_page.py` 同步说明行）
- 实现：
  1. `static_site.build_site` 改为「独立临时目录完整构建 → 唯一引用集校验 → 整体替换旧目录」：
     新 `_build_site_into` 在 `dest.parent/.<name>.build-*` 构建；`_validate_site_tree` 断言
     实际文件集合 == {gallery 引用的 256/640/1280/1920 档图片 + 页面 + 固定外壳 + 实际生成图标}，
     逐项检查无缺/无多余、文本内具体 `images/*.webp` 引用均存在、gallery 引用均落在实际 256 集合；
     缺少任一照片的 1920 档即失败（不发布破图站点）。
  2. `_swap_site_dir` 失败恢复旧目录；`_recover_interrupted_swap` 在两次 rename 间中断后自动恢复
     旧站并清理残留 `.old-*`；构建/校验失败旧站点逐字节不变、临时目录清理。
  3. `site_sync.referenced_site_files/build_manifest`：站点目录（含 `gallery.json`）的同步清单只取
     gallery 引用集（256/1920 必在，640/1280 存在才收）+ 固定外壳文件；目录遗留文件不进 manifest；
     引用图片缺失或 gallery.json 损坏直接拒绝同步；无 gallery.json 的普通目录保留遍历兼容。
  4. `site_sync.plan_deployment_cleanup` / `cleanup_old_deployments` / `list_all_deployments` /
     `cleanup_summary_text`：
     - 保留本次新建部署；保留生产部署最新两版（当前 + 直接前一版回滚点）；
     - 字段缺失/环境未知/缺 branch+commit 元数据 → 不删除，记录归属不明；
     - 带活动别名的 preview 不静默强删（记保留）；同一非生产分支最新部署记保留；
     - 其余 preview 才删除；列出部署跟随 `result_info.total_pages` 分页直到取完（`raw=True` envelope）；
     - 删除权限/接口失败记为独立 `failed`（不推翻已成功部署），状态 `partial`；结果分
       「已删除 N / 保留（生产/回滚/受保护/归属不明）M / 删除失败 K」并明确“删除部署不等于清除
       CDN/浏览器缓存”；新建部署响应缺分类字段时跳过清理并报告残余（旧测试 mock 也因此不受影响）。
  5. `deploy_folder` 新增可选 `state_dir`：持久化 `site_sync_state.json`（最近部署 id/url/aliases、
     资产 rel→hash 清单、cleanup 结果、被撤下/变更的旧资产文件名列表 `removed_assets`）。
- 已执行测试：`tools/verify_b6_priv_001.py` → exit 0（ALL PASS），覆盖本地输出集合/撤下照片旧图清除/
  旧站遗留文件清除/构建中断旧站不变/swap 失败恢复/中断恢复/site_sync 清单与缺文件拒同步/普通目录兼容/
  部署保护分类+分页/deploy_folder 清理+状态持久化+撤下资产+403 删除失败+无法分类跳过。
- **未验证（需真机/lead）**：Cloudflare 真实旧生产 URL/旧预览 URL/CDN 缓存/浏览器缓存行为、删除 API
  真机响应与真实 Token 权限、旧部署别名解绑/force 参数；`app/ui/timeline/actions.py` 尚未传
  `state_dir=lib.root` 也未展示 `cleanup_summary_text`（该文件不在 B6 独占可改清单）——见 §4 集成项。

### 1.2 BT-XMP-001 XMP 合并写回与完整文件级保护

- 修改文件：`app/core/xmp_write.py`
- 实现：
  1. 不再整段替换：`write_xmp_detailed` 解析既有 XMP DOM（命名空间感知），只更新鸟迹管理字段
     `dc:subject / photoshop:DateCreated / dc:rights / xmp:Rating / MicrosoftPhoto:Rating`；
     保留现有第三方/未知命名空间字段与结构（含历史第三方 XMP 风格夹具）、保留第三方关键词去重合并。
     为在多次改种时只移除旧鸟迹关键词、不误删第三方关键词，新增私有命名空间字段
     `birdtrace:BirdKeywords`（`https://birdtrace.app/ns/1.0/`）记录鸟迹托管关键词；
     无标记旧鸟迹整段包按保守启发式识别其关键词并迁移；第三方关键词 li 属性/xml:lang 保留。
  2. 边界判定（命中即中止，原文件逐字节不变）：非 JPEG、段表非法、扩展 XMP APP1、多个标准 XMP APP1、
     既有 XMP 解析失败/非 `x:xmpmeta`/`rdf:RDF`、合并后 APP1 payload > 65533 字节、合并步骤异常。
  3. 完整输出用保填充字节的段重建（仅替换目标 XMP 段或按 APP0/EXIF 后插入，其余段/SOS 熵数据/
     填充字节逐字节不变）；写同目录唯一临时文件并 flush+fsync；读回临时文件全量验证：
     SOI/EOI/段长合法、去掉新 XMP 段后与原文件去掉旧段逐字节一致、仅 1 个标准 XMP 且无扩展 XMP、
     XMP 语义（管理字段==期望值；前后 DOM 对比非管理字段/属性/命名空间不变，仅允许管理字段变化）、
     Pillow 完整打开并 `load()` 解码成功。
  4. 验证通过后写前备份原始 XMP 包到 `backup_dir`（`maybe_write_for_photo` 传 `<库>/xmp_backup/`，
     默认 `<照片目录>/.birdtrace_xmp_backup/`；独占创建+fsync+无覆盖 rename，按原文件 hash 保留最近 20 份）；
     备份失败也中止；备份+验证都通过后才 `os.replace`（沿用 Windows 瞬时占用退避重试）。
     无整段替换兜底；失败返回结构化 `reason/detail`（`write_xmp_detailed`），布尔兼容包装
     `write_xmp`/`maybe_write_for_photo` 行为保持，新增 `maybe_write_for_photo_detail`。
  5. 按拍板 5.10：仅显式开关 `xmp_writeback=="1"` 时写；版权设置变更不自动重写（脚本断言开关关不写）。
- 已执行测试：
  - 新增 `tools/verify_b6_xmp_001.py` → exit 0（59 项 PASS）：无 XMP 新增、已有鸟迹更新、
    第三方/未知命名空间字段完整保留（含历史第三方 XMP 风格夹具）、多 APP1(EXIF+APP2+未知 APP1)、扩展 XMP 中止、
    多 XMP 中止、损坏/非预期 XMP 中止、超长中止、验证/备份/替换失败中止、幂等、非 JPEG 跳过、
    备份原包字节一致、显式开关/5.10。
  - 回归 `tools/verify_xmp.py` → exit 0（ALL PASS，含最坏 Windows 瞬时占用重试/临时文件清理故障注入）。
  - 回归 `tools/verify_rating_writeback.py` → exit 0（ALL PASS，星级写回/EXIF/真实 JPEG/WIC 等未被破坏）。
- **未验证**：真实照片样本的第三方 XMP 元数据兼容性测试（不含 Lightroom 集成/插件/往返）；海量真实照片批量写回性能；XMP 包内含特殊 XMP
  扩展结构（如 rdf:parseType/嵌套数组等）的非典型真实样本（仅合成样本）；批量界面「成功 N / 跳过 M
  （原因）」文案需在 `app/ui/timeline/select_bar.py` 接入 `maybe_write_for_photo_detail`
  （该文件不在 B6 独占可改清单）——见 §4。

### 1.3 BT-DB-005（仅 B6 部分）

- 修改文件：`app/ui/settings_page.py`、`app/main.py`（提示 B1 notices/可选模型）
- 实现（只展示/导出 B1 产物，不重写恢复逻辑）：
  1. 设置页「照片库」卡片新增「数据库完整性」：按钮后台线程执行只读完整 `PRAGMA integrity_check`
     （不修改数据库），结果按 `ok / warning / error` 分级展示（通过/警告/严重，并附外键孤立记录计数）；
     缺失数据库/损坏文件明确显示严重错误。
  2. `load_needs_attention` 统一读取 `_needs_attention.json`（对账/迁移后外键）、
     `_needs_attention_schema.json`（DB-008 结构人工处理）与 `.db_recovery.json` 恢复标记，设置页显示
     「需人工处理项 N 项」入口。
  3. `load_recovery_reports` 读取 B1 `<库>/recovery_reports/*.json`（区分 `*-baseline.json`）；
     `DbDiagnosticsDialog` 明细界面展示完整性/外键检查/恢复报告（result、finished_at、recovery_id、
     backup、quick_check、fk_baseline/fk_after、added/missing）/需人工处理项；
     `export_diagnostics_report` 导出 JSON 诊断报告（原子写，含文件系统/自动恢复放行/非 NTFS 指引）。
  4. `non_ntfs_guidance` 给出非 NTFS 时人工处理指引文案并在设置页/诊断报告展示。
  5. `main.py` 在主窗口建好后把 B1 `startup_gate.notices` 显示为用户通知（不丢弃启动提示）。
- 已执行测试：`tools/verify_b6_db_005.py` → exit 0（ALL PASS）：正常库通过/损坏库严重/分级函数/
  只读不改库/外键孤立只报告/三来源统一/报告明细/文本/导出/非 NTFS 指引/设置页真窗口控件+后台点击
  完整性检查+分级切换+明细框+说明行；并独立复核 B1 G/H/K/M/N：
  - G `verify_db_recovery_crash.py`（229 passed, 0 failed）
  - H `verify_db_recovery_partial_archive.py`（34 passed, 0 failed）
  - K `verify_db_recovery_fk_history.py`（17 passed, 0 failed）
  - M `verify_db_recovery_tmp_ownership.py`（21 passed, 0 failed；首次并行运行时曾因并发干扰
    出现一次 M5b 失败，后续单独及连续两次串行重跑均 21/21 通过，raw 为串行最终结果）
  - N `verify_db_recovery_baseline_rebuild.py`（49 passed, 0 failed）
- 真窗口截图：`tools/verify_b6_ui_shots.py` 生成 100%/150% × 浅/深 共 12 张，位于
  `docs/impl_41/B6/raw/shots/`（settings_library / settings_creds / diagnostics）。
- **未验证**：真实旧图库副本启动/恢复演练、真实损坏库人工恢复流程演练、非 NTFS 真实卷。

### 1.4 BT-PACK-001 / BT-PACK-002 出厂快照 + 事务化恢复

- 修改文件：`app/core/data_pack.py`、`app/ui/settings_page.py`（恢复按钮文案）
- 实现：
  1. `factory_snapshot` 校验 `assets/data/data_manifest.json`（版本 + 逐文件 sha256 + 大小；
     缺失/损坏/越界路径/重复/非法 sha → `snapshot_missing`/`snapshot_corrupt`）。
  2. `restore_builtin` 按出厂快照恢复**全部**与出厂不一致的管理文件，不再依赖最近一次备份：
     预检从当前目录/历史备份中寻找与出厂 sha 一致的副本（优先任意一份匹配 sha 的备份），找不到则
     `snapshot_source_missing` 且不改任何文件；快照外多余的管理文件列入移除计划；
     保留无备份时 `no_backup` 兼容语义。
  3. 恢复前把当前受影响文件备份到 `<库>/data_backup/restore-<ts>/`（含 `_restore_meta.json`）；
     逐文件同目录临时文件 + flush/fsync + 读回 sha 校验 + `os.replace`；任一步失败回滚所有已应用动作
     （恢复原内容、删除本次新建文件），回滚失败报 `restore_rollback_failed`；重复恢复幂等
     （`restored=0` 不新建备份）；成功后清 `data_version_applied`。
- 已执行测试：`tools/verify_b6_pack_001_002.py` → exit 0（ALL PASS）：快照缺失/损坏/越界/非法 sha；
  经真实 `stage_pack`+`apply_pending` 3 次增量（不同文件 + 同文件多次覆盖）后恢复逐文件 sha 与出厂一致、
  非管理/非白名单不动、多余管理文件移除并备份、恢复前备份现状、幂等、来源缺失报错不改文件、
  中途失败回滚（新建文件删除/已替换回滚/无 tmp 残留/恢复前备份保留）。
- 回归：`tools/verify_data_pack.py` → exit 0（ALL PASS，现有数据包下载/暂存/应用/回滚/放弃留档/启动冒烟）。
- **未验证**：真实冻结包内 `data_manifest.json` 出厂快照与完整数据文件恢复（worktree 缺少部分大体积
  数据文件，未做真实包内演练）。

### 1.5 BT-PKG-001 缺模型 GUI 可读错误

- 修改文件：`app/main.py`
- 实现：新增 `missing_model_assets`（识别主模型 + 至少一个检测模型候选，保留 FP32/YOLO11m 旧包回退）、
  `missing_optional_models`（美学/眼点缺失仅降级提示不阻断）、`missing_model_dialog_text`（中英双语、
  列出缺失资产/资产目录/修复方法）、`show_missing_model_dialog`（Qt QMessageBox Critical；Qt 不可用时
  Windows 原生 `MessageBoxW` 兜底，不静默）、`handle_missing_models`（0=齐全；2=已弹框缺模型）。
  `main()` 在创建主 QApplication/启动门之前调用并 `sys.exit(2)`；不再裸 `sys.exit(文本)`。
  可选模型缺失在窗口显示后通过通知提示降级。`packaging/birdtrace.spec` 兼容检查（console=False、
  公开版凭据排除保留；无新增运行时依赖）。
- 已执行测试：`tools/verify_b6_pkg_001.py` → exit 0（含缺主模型/检测模型缺失、FP32 回退、可选模型降级、
  对话框标题/正文中英双语/缺失清单/修复方法、Qt QMessageBox 构造拦截 exec 验证、源码顺序、spec 编译）。
- **未验证**：真实冻结 exe 删/改模型资产后的可见对话框真机截图（需 lead 打包环境）；英文系统语言下
  实际字体换行效果（正文为显式中英双语）。

### 1.6 BT-PKG-VERIFY-001 完整运行时资源清单断言

- 修改文件：`packaging/runtime_resources.json`（新）、`packaging/runtime_manifest.py`（新）、
  `tools/assert_pkg_100.py`
- 实现：运行时资源清单覆盖 6 个模型（带真实模型最小大小阈值）、16 个数据/帮助文件、3 个地图资源、
  brand logo、15 个站点模板、2 个说明文档、2 个根许可文件、licenses 规则（必需文本/依赖目录数/
  rawpy LICENSE.LibRaw / numpy LICENSE.txt）；`check_runtime_resources` 区分真实/占位模型模式
  （真实模式要求尺寸达标且不得有 `_placeholder_models.json`；占位模式要求标记存在并明确标注
  `model_mode=placeholder`），缺文件/多文件/缺许可/许可目录不足/缺关键 glob 均失败。
  `assert_pkg_100.py` 新增：
  - `运行时资源清单完整(PKG-VERIFY-001)`
  - `模型模式区分(占位/真实)` + `--placeholder-models` 开关
  - `最终dist许可组件核对(LIC-002)`（调用 `runtime_manifest.verify_dist_license_components`）
- 已执行测试：`tools/verify_b6_pkg_001.py` → exit 0（假 dist 占位通过/真实拒绝占位、真实尺寸达标通过、
  缺文件/多文件/缺许可 glob 失败、COPY_FILES 全覆盖、assert_pkg_100 接线）。未运行真实 `assert_pkg_100`
  （无完整冻结 dist；见 §2）。

### 1.7 BT-PKG-VERIFY-002 干净环境解压端到端启动验证

- 新增文件：`tools/verify_b6_zip_e2e.py`（真实发布 zip/dist 干净解压 + 资源清单 + 冻结 exe 首启/建库/
  quick_check/关闭/重开验证，缺 exe 时明确 `[SKIP-EXE]`）、`tools/verify_b6_placeholder_smoke.py`
  （CI 友好占位模型冒烟：合成占位包 → zip → 干净解压 → 资源清单占位模式 → 子进程完整后端链路：
  首启建库→导入合成 JPEG→缩略图→占位识别 stub→备份→关闭→重开/升级→e2e CLI 检查；占位识别明确标
  stub 不加载 ONNX）。
- 已执行测试：`tools/verify_b6_placeholder_smoke.py` → exit 0（ALL PASS），验证路径穿越 zip 被拒、
  占位资源清单通过/真实模式拒绝、解压后子进程全链路步骤全过、e2e CLI 对合成包明确 SKIP-EXE。
- **未验证（必须由 lead 在验收机执行并单独报告）**：真实冻结 exe zip 解压后首次启动/建库/导入/缩略图/
  **真实模型识别与美学评分**/地图资源/备份恢复/升级/关闭全链路；占位模型结果不代表真实模型验收通过。

### 1.8 BT-CI-001 精选 verify 脚本与占位冒烟纳入 CI

- 修改文件：`.github/workflows/ci.yml`；新增 `tools/verify_b6_ci.py`
- 实现：新增 `functional-checks` job（windows-latest、Python 3.13、安装轻量 pillow/blake3）：
  运行 B6 精选脚本（priv/xmp/pack/pkg/lic/config_sec/placeholder/ci）、B1 独立复核无模型脚本
  （partial_archive/fk_history/tmp_ownership/baseline_rebuild/atomic_write/ops_journal_writer）、
  zip_release/public_docs；保留原有 compileall/check_undef_names/check_dead_code/check_i18n_static/
  check_secrets。注释明确：本分支只有现有 B1-B3 与 B6 脚本，**B4/B5 合并后使用人核对精选清单**；
  真实模型/冻结包/真机验收单独执行；所有引用脚本经 `verify_b6_ci.py` 检查均存在。
- 已执行测试：
  - `tools/verify_b6_ci.py` → exit 0（结构/引用存在性/必需步骤检查；本机无 PyYAML，未做解析器级
    YAML 校验，已如实标注）。
  - 清理模拟：把 git 跟踪文件 + 本批新文件复制到全新临时目录（无 assets/models、无 data/、无内置凭据），
    串行运行 CI 列出的 16 个脚本全部 exit 0（`raw/ci_clean_env_simulation.txt`）。
- **未验证/遗留**：GitHub Actions 实际运行（无远端触发，不合并/不推送）；YAML 解析器级校验（环境
  无 PyYAML/js-yaml，仅做结构与引用检查）；仓库基线已有 `check_i18n_static`（98 处，全部在
  `db_reconcile.py`/`db_recovery.py`/`db_safety.py`/`main.py` 既有 B1 文案，非本批新增）与
  `check_secrets`（3 处既有命中）失败，未修改非 B6 独占文件，需对应批次/lead 处理。

### 1.9 BT-LIC-001 / BT-LIC-002 许可例外清单与公开构建严格模式

- 新增/修改：`packaging/license_exceptions.json`（新）、`packaging/runtime_manifest.py`（新，含
  exceptions validator / `verify_dist_license_components`）、`packaging/make_release.py`、
  `tools/verify_release_licenses.py`、`NOTICE.md`
- 实现：
  1. LIC-001（拍板 5.1 维持现状）：内部例外清单仅 2 条已拍板资源（`amap:keyless-tiles`、
     `assets/map/china_provinces.json`），note 精确为 `internal accepted-risk record; NOT a license
     grant`；每条含 resource/reason/decided_by/decided_at/scope；精确匹配、拒绝通配符；不换地图/省界、
     不改用户可见行为、不宣称授权风险消除；NOTICE 原高德/DataV 披露保持并补充内部例外说明。
  2. LIC-002：`collect_dependency_licenses` 增加包目录许可回退（修复 onnxruntime-directml wheel 把
     MIT LICENSE 放在 `onnxruntime/LICENSE` 而不在 dist-info 导致此前漏收的问题）；新增
     `enforce_build_license_policy`：对最终 dist 实际组件清单（requirements.txt + PyInstaller 每项需
     `<name>-<version>/` 许可目录含文件或精确 `pip:<名>` 例外；运行时服务/数据例外资源需在例外清单）
     核对，缺许可且不在例外 → **public=True 抛 SystemExit 并列出缺项**；个人/开发构建仅告警继续；
     把组件版本/许可文件数/例外/缺项写入 `licenses/_components.json`。`make_release.main` 在打包末
     调用严格策略（在 prune 前）；`verify_release_licenses.py` 扩展 fake dist/缺许可/缺例外/精确例外/
     通配符拒绝/真实收集严格核对等断言。
- 已执行测试：
  - `tools/verify_b6_lic_001_002.py` → exit 0（例外清单/公开构建失败与开发容错/组件版本记录/NOTICE
    披露/接线）。
  - `tools/verify_release_licenses.py` → exit 0（原断言 + 新增 [6]-[8]，真实 venv 收集 10 个依赖
    含 onnxruntime-directml 许可，严格核对通过）。
- **未验证/遗留**：未实际运行 `make_release.py --public` 构建真实 dist（需完整资产/模型且不改发布
  产物）；未做法律意见判断；例外清单不构成许可，授权风险仍存在（按拍板披露）。

### 1.10 BT-CONFIG-001 / BT-SEC-001（拍板 5.13 维持现状 + 说明/披露）

- 修改文件：`app/ui/settings_page.py`、`NOTICE.md`
- 实现：设置页地图卡片与云同步卡片新增说明行（高德 Key/CF 凭据保存在本机图库数据库、明文或可逆
  简单混淆**不是加密**、公开版不内置凭据、个人包可能内置构建机凭据、删除部署不等于清除 CDN/浏览器
  缓存、默认地图/省界授权风险见 NOTICE）；NOTICE 新增「本地凭据、隐私与授权残余风险」章节如实披露
  公开版/个人包差异、XOR+Base64 非加密、不轮换/不重构、授权风险未消除。未轮换任何 Key、未重构凭据
  存储、未改用户可见行为、未把混淆称为加密。
- 已执行测试：`tools/verify_b6_config_sec.py` → exit 0（源码/UI 说明行文案、NOTICE 披露、
  site_sync 未宣称加密、开源树默认凭据为空、spec 公开版排除 + 真窗口说明行可见）。
- **未验证/遗留**：真实公开包 PYZ/全包明文密钥扫描（未构建真实公开包；`assert_pkg_100 --public` 仍
  需 lead 在完整构建环境执行）；`docs/PRIVACY.md` 不在 B6 独占可改文件清单内未修改（残余风险已写入
  随包 NOTICE.md 与设置页，建议 lead 同步到 PRIVACY.md）。

## 2. 未执行 / 未验证 / 遗留事项（不得当作已通过）

1. **Cloudflare 真机**：真实旧生产/预览 URL、旧部署删除 API 权限与结果、CDN 边缘缓存、浏览器/搜索
   引擎缓存、自定义域名等均未在真实 Cloudflare Pages 项目验证；按 V12 §3.5 分步验证需真机完成。
2. **完整冻结包**：本 worktree 缺少部分大体积数据/模型外的打包前置文件且未运行 PyInstaller 发布；
   未生成 `packaging/dist`，未运行真实 `assert_pkg_100 --public`、未做真实 zip 干净解压 exe 启动、
   未做真实模型识别/美学评分验收（占位模型冒烟已在合成包/后端链路通过，但不代表真实模型通过）。
   （post-audit 更正：已按当前源码完成公开便携包构建、`assert_pkg_100 --public` 253/0、真实 zip 干净解压、冻结 exe 真实模型推理/美学/退出 E2E，见 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 第 8 节；人工 GUI 点击流程仍待验）
3. **真实旧图库/数据库恢复演练**：DB-005 的 UI/导出/只读完整检查在合成库验证；未在真实旧图库副本
   上做启动/损坏/恢复演练（合规约束下不碰真实图库）。
4. **真实照片样本的第三方 XMP 元数据兼容性**：XMP 合并写回用合成 JPEG/第三方 XMP 风格 XML 验证；未做真实照片样本的第三方 XMP 元数据兼容性、真实大图批量与性能验证。
5. **XMP 批量界面原因展示 / 静态站同步 UI 清理摘要与状态持久化**：相关 UI 入口在非 B6 独占文件
   （`select_bar.py` / `timeline/actions.py`），本批已提供结构化 API 与摘要函数，尚未接线（§4）。
6. **CI**：未在 GitHub Actions 实跑（不能推送）；本机无 PyYAML，YAML 仅做结构与引用检查；仓库基线
   `check_i18n_static`/`check_secrets` 既有失败未由本批修复（非 B6 独占文件）。
   （post-audit 更正：基准提交 `1e2cc26` 的 CI run #38 与 post-audit 分支的 CI 运行/结果见 `docs/FINAL_POST_AUDIT_REMEDIATION_REPORT.md` 第 7 节。）
7. **回归中两项环境性失败**（不是本批引入，如实记录）：
   - `verify_site_sync.py`：仅 `[8e]/[8f]` 两个“空库回落内置 CF 凭据”断言失败，因本 worktree 无
     `credentials_local.py`（未从主树复制真实凭据）；其余全部通过（含本批 cleanup 跳过逻辑）。
   - `verify_static_site.py`：仅 `[10c] 非空 rarity_region 全部覆盖 regions_zh/regions_en` 断言失败
     （fixture/环境数据未产生非空 rarity_region；与 B6 修改无关）；其余含 build_site 原子重建/
     重复构建清理/档位/隐私/PWA/连拍去重等断言全部通过（品牌图标需测试时只读复制 assets/brand 后）。
8. **真实图库/真实 Cloudflare 生产资源未触碰**；未合并/未推送/未发布。

## 3. 实际执行命令、退出码与原始输出

统一解释器：`D:/tmp2/birdtrace-win/.venv/Scripts/python.exe`；raw 均在 `docs/impl_41/B6/raw/`
（每个文件头含完整命令、末尾含 `EXIT_CODE=`）。

| 命令（均在 `D:/tmp2/_task_b6` 执行） | 退出码 | 结果 | raw |
|---|---|---|---|
| `python -X utf8 tools/verify_b6_xmp_001.py` | 0 | ALL PASS（59 PASS） | `verify_b6_xmp_001.txt` |
| `python -X utf8 tools/verify_b6_priv_001.py` | 0 | ALL PASS | `verify_b6_priv_001.txt` |
| `python -X utf8 tools/verify_b6_db_005.py` | 0 | ALL PASS（含 B1 G/H/K/M/N 复核） | `verify_b6_db_005.txt` |
| `python -X utf8 tools/verify_b6_pack_001_002.py` | 0 | ALL PASS | `verify_b6_pack_001_002.txt` |
| `python -X utf8 tools/verify_b6_pkg_001.py` | 0 | ALL PASS | `verify_b6_pkg_001.txt` |
| `python -X utf8 tools/verify_b6_lic_001_002.py` | 0 | ALL PASS | `verify_b6_lic_001_002.txt` |
| `python -X utf8 tools/verify_b6_config_sec.py` | 0 | ALL PASS | `verify_b6_config_sec.txt` |
| `python -X utf8 tools/verify_b6_placeholder_smoke.py` | 0 | ALL PASS（占位/后端链路） | `verify_b6_placeholder_smoke.txt` |
| `python -X utf8 tools/verify_b6_ci.py` | 0 | ALL PASS（结构/引用检查） | `verify_b6_ci.txt` |
| `python -X utf8 tools/verify_b6_ui_shots.py` | 0 | 12 张截图 100/150×浅/深 | `verify_b6_ui_shots.txt`、`shots/` |
| `python -X utf8 tools/verify_release_licenses.py` | 0 | ALL PASS（26 PASS） | `verify_release_licenses.txt` |
| `python -X utf8 tools/verify_xmp.py` | 0 | ALL PASS | `verify_xmp.txt` |
| `python -X utf8 tools/verify_data_pack.py` | 0 | ALL PASS | `verify_data_pack.txt` |
| `python -X utf8 tools/verify_rating_writeback.py` | 0 | ALL PASS | `verify_rating_writeback.txt` |
| `python -X utf8 tools/verify_app_update.py` | 0 | ALL PASS | `verify_app_update.txt` |
| `python -X utf8 tools/verify_zip_release.py` | 0 | ALL PASS | `verify_zip_release.txt` |
| `python -X utf8 tools/verify_public_docs.py` | 0 | ALL PASS | `verify_public_docs.txt` |
| `python -X utf8 tools/verify_site_sync.py` | 1 | 2 项环境凭据断言失败（§2.7） | `verify_site_sync.txt` |
| `python -X utf8 tools/verify_static_site.py` | 1 | 1 项既有环境数据断言失败（§2.7） | `verify_static_site.txt` |
| `python -X utf8 tools/check_undef_names.py` | 0 | `UNDEF_CANDIDATES=0 FILES=114` | `check_undef_names.txt` |
| `python -X utf8 tools/check_dead_code.py` | 0 | `DEAD_BLOCKS=0 FILES=318` | `check_dead_code.txt` |
| `python -X utf8 tools/check_i18n_static.py` | 1 | 98 处既有 B1 文案（非本批） | `check_i18n_static.txt` |
| `python -X utf8 tools/check_secrets.py --tracked-only` | 1 | 3 处既有命中（非本批） | `check_secrets.txt` |
| `python -X utf8 -m compileall -q app tools packaging` | 0 | OK | `compileall.txt` |
| B1 独立复核：G/H/K/M/N 脚本（见 raw 文件名） | 0 | 229/34/17/21/49 passed | `b6_recheck_verify_db_recovery_*.txt` |
| 干净跟踪文件+新文件副本串行跑 CI 16 个脚本 | 0 | FAILS=0 | `ci_clean_env_simulation.txt` |

静态扫描说明：`check_i18n_static` 命中仅在 `app/core/db_reconcile.py`、`app/core/db_recovery.py`、
`app/core/db_safety.py`、`app/main.py` 既有 B1 对话/异常文本；本批新增/修改文件的用户可见文案已入
`t()` 或按项目约定标注。`check_secrets` 3 处命中为既有 `db_reconcile.py:720`、执行规格文档、既有
B1 测试脚本，本批文件未新增命中。

## 4. 需 lead 集成/后续事项

1. **静态站同步 UI 接线**（`app/ui/timeline/actions.py`，非 B6 独占）：`deploy_folder` 传入
   `state_dir=self.lib.root`；用 `site_sync.cleanup_summary_text(out)` 在完成弹窗中展示
   「已删除 N / 保留 M / 失败 K + 缓存残余」并在设置页/关于页显示最近部署 id/url（state 文件已实现）。
2. **Cloudflare 真机验收**：按 V12 §3.5 步骤 1–5 执行旧部署删除、旧 URL/预览 URL 验证（带/不带
   cache-buster）、CDN 响应头记录与残余项披露；如 Token 缺 Pages Write 权限需按失败结果向用户报告。
3. **XMP 批量写回原因展示**（`app/ui/timeline/select_bar.py`，非 B6 独占）：改用
   `maybe_write_for_photo_detail` 显示「成功 N / 跳过 M（原因）」。
4. **打包/发布验收**：在完整资产环境运行 `packaging/make_release.py --public`（验证严格许可阻断与
   `licenses/_components.json`）、`tools/assert_pkg_100.py --public`（含新增资源清单/许可断言）、
   `tools/verify_b6_zip_e2e.py --zip <发布zip>`（真实冻结 exe 首启/建库/quick_check/重开）与真实模型
   识别/评分验收并单独报告；真实模型验收不得用占位冒烟结论替代。
5. **CI 收口**：B4/B5 合并后由 lead 核对/补充 `ci.yml` 精选脚本清单并处理仓库基线已有的
   `check_i18n_static`/`check_secrets` 失败；建议在 CI 用 PyYAML 或 actionlint 做 YAML 解析校验。
6. **文档同步**：`docs/PRIVACY.md` 不在 B6 独占可改文件清单内未改；建议 lead 把 NOTICE 新增的
   「本地凭据、隐私与授权残余风险」同步到 PRIVACY.md（设置页说明行已加，真窗口截图已留存）。
7. **DB-005 真实演练**：在独立真实旧图库副本上按 V12 §3.8/§十二复核手动 `integrity_check`/报告导出/
   恢复流程（B6 仅展示与独立复核，不重写 B1 恢复）。
8. **LIC-001 风险声明**：例外清单仅是内部已接受风险记录，**不是许可授予**；授权风险未消除，发布说明
   与 NOTICE 需继续如实披露。

## 5. 修改/新增文件清单

- 修改（均在 B6 独占可改范围）：
  `app/core/static_site.py`、`app/core/site_sync.py`、`app/core/xmp_write.py`、
  `app/core/data_pack.py`、`app/main.py`、`app/ui/settings_page.py`、
  `packaging/make_release.py`、`tools/assert_pkg_100.py`、`tools/verify_release_licenses.py`、
  `.github/workflows/ci.yml`、`NOTICE.md`
- 新增：
  `packaging/license_exceptions.json`、`packaging/runtime_manifest.py`、`packaging/runtime_resources.json`、
  `tools/verify_b6_ci.py`、`tools/verify_b6_config_sec.py`、`tools/verify_b6_db_005.py`、
  `tools/verify_b6_lic_001_002.py`、`tools/verify_b6_pack_001_002.py`、`tools/verify_b6_pkg_001.py`、
  `tools/verify_b6_placeholder_smoke.py`、`tools/verify_b6_priv_001.py`、`tools/verify_b6_ui_shots.py`、
  `tools/verify_b6_xmp_001.py`、`tools/verify_b6_zip_e2e.py`、`docs/impl_41/B6/report.md`、
  `docs/impl_41/B6/raw/*`（含 12 张截图）
- 未修改禁用文件；未修改主工作树；未合并/推送/发布。

## 6. lead 合并期集成更新（2026-12-16）

- §4-1 静态站同步 UI 接线：`app/ui/timeline/actions.py` 已在 `deploy_folder` 传 `state_dir=self.lib.root`，并在 `site_sync_done_text` 追加 `cleanup_summary_text(out)` 清理摘要（含缓存残余说明）。
- §4-3 XMP 批量写回原因显示：`app/ui/timeline/select_bar.py` 的 `_batch_write_xmp` 改用 `maybe_write_for_photo_detail`，完成框按「成功 / 跳过(非JPEG等) / 失败 + 原因计数」展示。
- §4-6 文档同步：`docs/PRIVACY.md` 已追加与 NOTICE 一致的「本地凭据、隐私与授权残余风险」章节。
- §4-5 CI 收口：`.github/workflows/ci.yml` 已补入 13 个 B2/B3/B5 无 Qt 精选脚本（B4/界面类仍由验收机执行），`tools/verify_b6_ci.py` 同步校验；在仅含跟踪文件的干净副本中实跑 29 个 CI 功能脚本全部 exit 0（见 `raw/full_regression/` 与 lead 报告）。仓库基线 `check_i18n_static`/`check_secrets` 失败仍属既有问题，未在本批修改。
- §4-2 Cloudflare 真机、§4-4 打包/发布验收、§4-7 真实旧图库演练、§4-8 风险声明仍未完成/待验收；见 lead 最终报告。
