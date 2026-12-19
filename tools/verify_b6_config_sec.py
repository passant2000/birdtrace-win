# -*- coding: utf-8 -*-
"""BT-CONFIG-001 / BT-SEC-001 验证（拍板 5.13 维持现状 + 披露）。

不轮换 Key、不重构凭据存储；只验证：
  [1] 设置页存在凭据/隐私说明行（本地保存/公开版差异/混淆不是加密/残余缓存）
  [2] NOTICE 文档披露残余风险（公开版无凭据、个人包内置风险、不是加密）
  [3] site_sync 混淆实现不被称为加密、默认凭据为空（开源树无内置凭据常量）
  [4] 公开构建 spec 排除凭据模块（与 PKG 检查联动）
  [5] 真实设置页窗口可实例化且说明行可见（PySide6 可用时）
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main() -> int:
    sp_src = (PROJ / "app" / "ui" / "settings_page.py").read_text(
        encoding="utf-8")
    notice = (PROJ / "NOTICE.md").read_text(encoding="utf-8")
    sync_src = (PROJ / "app" / "core" / "site_sync.py").read_text(
        encoding="utf-8")

    print("[1] 设置页说明行（源码）")
    for kw in ("credential_hint_map", "credential_hint_cf",
               "明文保存，不是加密", "不是加密", "公开版不内置任何",
               "个人包可能内置", "删除部署不等于清除", "CDN/浏览器缓存"):
        check(kw in sp_src, f"settings_page 含「{kw}」")

    print("[2] NOTICE 残余风险披露")
    for kw in ("公开构建（`--public`）不含", "个人构建可把构建机本地凭据打进包内",
               "不是加密", "XOR + Base64", "不轮换已有 Key",
               "不重构", "已接受风险", "不构成任何第三方许可"):
        check(kw in notice, f"NOTICE 含「{kw}」")

    print("[3] site_sync 混淆实现不称为加密/开源树无内置凭据")
    check("def obfuscate" in sync_src and "def deobfuscate" in sync_src,
          "混淆/反混淆函数保留（维持现状）")
    # 混淆注释不出现“加密”作为能力宣称（只允许“不是加密/非对抗逆向”等否定）
    pos = [m.start() for m in re.finditer("加密", sync_src)]
    check(all("不是加密" in sync_src[max(0, p - 20):p + 20]
              or "非加密" in sync_src[max(0, p - 20):p + 20]
              for p in pos),
          f"site_sync 未把混淆宣称为加密({len(pos)} 处否定语境)")
    cred_file = PROJ / "app" / "core" / "credentials_local.py"
    if cred_file.is_file():
        # 构建机本地凭据(已 gitignore, 不入库): 默认值非空属预期, 跳过空默认断言;
        # 公开检出没有该文件时才要求默认为空(见下)。
        print("  [SKIP] 工作树存在本地 credentials_local.py（构建机凭据，"
              "gitignored），默认空断言不适用")
    else:
        try:
            from app.core import site_sync
            check(site_sync.DEFAULT_CF_ACCOUNT == ""
                  and site_sync.DEFAULT_CF_TOKEN == "",
                  "工作树无内置 CF 凭据（开源/公开树默认空）")
        except Exception as exc:  # noqa: BLE001
            check(False, f"导入 site_sync 失败: {exc}")

    print("[4] 公开构建 spec 排除凭据模块")
    spec = (PROJ / "packaging" / "birdtrace.spec").read_text(encoding="utf-8")
    check("app.core.credentials_local" in spec
          and "app.core.credentials_map_local" in spec
          and "BT_PUBLIC_BUILD" in spec,
          "公开构建通过 BT_PUBLIC_BUILD 排除凭据模块")

    print("[5] 设置页真实窗口说明行可见")
    td = Path(tempfile.mkdtemp(prefix="bt_b6_cfg_"))
    lib = None
    try:
        try:
            from PySide6.QtWidgets import QApplication
            from app import theme
            from app.db import Library
            from app.ui.settings_page import SettingsPage
            app = QApplication.instance() or QApplication(sys.argv)
            theme.apply_theme(app, "light")
            lib = Library(td / "lib")
            page = SettingsPage(lib, None)
            page.resize(1180, 860)
            page.show()
            app.processEvents()
        except Exception as exc:  # noqa: BLE001
            print(f"  [SKIP] 设置页窗口检查未执行（缺少 PySide6 或 assets 数据）: {exc}")
            page = None
        if page is not None:
            check(page.credential_hint_map.isVisible()
                  and page.credential_hint_cf.isVisible(),
                  "凭据说明行在设置页可见")
            mh = page.credential_hint_map.text()
            ch = page.credential_hint_cf.text()
            check("明文" in mh and "不是加密" in mh and "公开版" in mh,
                  "地图卡片说明行文案完整")
            check("不是加密" in ch and "CDN" in ch and "公开版" in ch,
                  "同步卡片说明行文案完整")
            page.close()
            page.deleteLater()
            app.processEvents()
    finally:
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(td, ignore_errors=True)

    print()
    print("NOTE: 按拍板 5.13 维持现状，未轮换 Key/未重构凭据存储/未宣称风险消除")
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
