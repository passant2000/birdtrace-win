<!-- 提交前逐项自查；确有不适用的项，在说明里写明原因。 -->

- [ ] 新增或更新了对应验证脚本（`tools/verify_*.py`），并在本机通过（退出码 0）
- [ ] 新增/改动的界面文字都走了 `t("中文", "English")`（数据/日志/QSS 行尾加 `# i18n:ok`；新页面已在 `tools/verify_i18n.py` 登记）
- [ ] 三个静态检查无新增命中：`check_undef_names.py` / `check_dead_code.py` / `check_i18n_static.py`
- [ ] 没有提交密钥、个人数据、真实图库路径（`tools/check_secrets.py` 0 命中）
- [ ] 未改动识别管线冻结文件（`app/ai/**`、`app/core/worker.py`、`app/core/aesthetic_worker.py`）
- [ ] 如涉及数据库、Sidecar 或照片文件操作：已在说明里写清影响、验证和恢复方式

### 说明

改了什么、为什么（关联 issue 编号）；验证方式与关键输出。
