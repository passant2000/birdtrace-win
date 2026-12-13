# 参与贡献

欢迎给鸟迹提交代码。动手前先读一遍本文的约定——它们都来自这个仓库
踩过的坑，照着做能省掉大量返工。立项与验收规格见 `docs/` 下的执行规格文档。

## 开发环境

- Windows 10/11，**Python 3.14**（与发布一致；CI 静态检查用 3.13 也能过）。
- Git Bash / PowerShell 均可。所有命令一律**在仓库根目录**执行。
- 统一用虚拟环境里的解释器，且**先设编码**，否则中文输出会乱：

  ```bash
  export PYTHONIOENCODING=utf-8
  python -m venv .venv
  .venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
  ```

- 仓库里**不含模型与大部分数据文件**（`assets/` 大部分被 gitignore，见
  README「从源码构建」）。多数 `verify_*.py` 需要配好 `assets/` 的开发机
  才能跑；三个静态检查与 `check_secrets.py` 纯标准库，任何机器都能跑。

## 验证脚本（改动必须带验证）

每个功能/修复配一个 `tools/verify_<名字>.py`，写法照
`tools/verify_culling_fix.py`。硬性写法：

1. **自包含**：临时库与合成照片一律放 `data/_<名字>/`（`data/` 已
   gitignore，不入仓库），脚本结束时整个删除；
2. **合成图片**：用 Pillow 现画，绝不依赖任何真实照片；
3. **真实窗口平台**：不要设 `QT_QPA_PLATFORM`，按真实桌面窗口跑
   （过程中会短暂弹窗），也不跑识别模型；
4. **绝不碰开发者的真实图库**（`文档\BirdTraceWin`）——一切读写都在
   `data/_<名字>/` 临时库里；
5. 断言用 `check(cond, msg)` 打印 `✓`/`✗`，收尾统计，**有失败退出码非 0**
   （`sys.exit(1)`）；全过打印 `ALL PASS`。

回归批跑用各人本机的 `data/_run_verify.py`（不入 git）：
`python data/_run_verify.py <日志> ALL` 或指定脚本名。

## 静态检查（提交前四件套，均为纯标准库、只读）

```bash
.venv/Scripts/python.exe -X utf8 tools/check_undef_names.py    # 未定义名字，基线 0
.venv/Scripts/python.exe -X utf8 tools/check_dead_code.py      # 死代码，基线 0
.venv/Scripts/python.exe -X utf8 tools/check_i18n_static.py    # 裸中文，须 CLEAN
.venv/Scripts/python.exe -X utf8 tools/check_secrets.py        # 明文密钥，基线 0
```

任何**新增命中**都不允许进仓库（历史基线见各脚本文件头 docstring）。
`check_undef_names.py` 抓的是"槽函数漏导入 → 按钮点了没反应"这类运行期
极难定位的问题；`check_dead_code.py` 抓"断言写在 return 之后 → 验证脚本
看似全绿实际什么都没验"——本仓库真踩过，请认真跑。

## 国际化规则

- **所有界面文字一律内联双语**：`t("中文", "English")`（来自 `app.i18n`；
  页面里已有 `self.t` 的沿用）。带数量用 `tn(中, 英单, 英复, n)`，
  物种名用 `sname(cn, en)`。没有 key 表，中英对照在调用处一目了然。
- **模块级常量**（如表格列名、文案字典）存 `(中, 英)` 元组，在显示处
  `t(*pair)` 展开——不要在 import 时就调 `t()`（语言切换靠整窗重建，
  提前求值会固化一种语言）。
- 数据比对值、日志行、QSS 样式串等**合法的非界面中文**，行尾加
  `# i18n:ok` 豁免；新增对话框/页面要在 `tools/verify_i18n.py` 登记，
  并跑 `check_i18n_static.py` 到 CLEAN。

## 识别管线冻结（红线）

`app/ai/**`、`app/core/worker.py`、`app/core/aesthetic_worker.py`
是**冻结区**：模型输入输出、预处理、阈值等都是实验定过的精度敏感参数
（对照实验与结论在 `data/` 的诊断记录与各文件头注释里），随手"优化"会
直接掉准确率。新功能一律**只调现成接口**，不进冻结文件改实现。
确实要动，先开 Issue 说明动机与实验方案。

## 密钥红线

仓库任何文件里不得出现明文密钥（高德 Key、Cloudflare 令牌、eBird Key、
GitHub 令牌等）；个人凭据放构建机本地的 `app/core/credentials_local.py`
（已 gitignore）。详见 [SECURITY.md](SECURITY.md)；提交前跑
`tools/check_secrets.py`。

## 提交约定

中文、一行，写清**做了什么 + 为什么**（可对照 `git log` 现有提交）：

```
XMP 写回遇 Windows 瞬时占用不再静默失败：临时文件改唯一名并对瞬时 PermissionError 做有上限退避重试
```

改动大的提交在行内用分号/冒号分段列举要点即可，不强制 body；
提交前确保对应 verify 脚本通过、四件套无新增命中。

## 反馈问题

功能建议与缺陷报告走 [GitHub Issues](https://github.com/passant2000/birdtrace-win/issues)，
请用现成的 Issue 模板——尤其注意**不要粘贴密钥或真实照片路径**。
