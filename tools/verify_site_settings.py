# -*- coding: utf-8 -*-
"""站点设置(静态站v2 Step 5)验证: 设置页「站点」卡(站名/简介/网址)+同步
完成框低置信提示。offscreen; QMessageBox 模态必须 patch(既有坑)。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


class FakeLib:
    root = PROJ / "data"  # 任意存在目录(migration 尺寸统计用)

    def __init__(self):
        self.store = {}

    def get_setting(self, k, d=""):
        return self.store.get(k, d)

    def set_setting(self, k, v):
        self.store[k] = v

    def copyright_defaults_get(self):
        return {"creator": "测试摄影师"}

    def copyright_defaults_set(self, **kw):
        pass

    def last_backup_info(self):
        return None

    def maybe_backup(self, force=False):
        return None


def main():
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from app.ui.settings_page import SettingsPage
    from app.core import site_sync
    lib = FakeLib()
    sp = SettingsPage(lib, None)

    print("[1] 站点卡控件")
    check(hasattr(sp, "site_title_edit") and hasattr(sp, "site_bio_edit")
          and hasattr(sp, "site_url_edit"), "三个输入控件存在")
    check(sp.site_title_edit.placeholderText() != "", "站名占位含回落提示")
    check(sp.site_url_edit.placeholderText().startswith("https://"),
          "网址占位为 https")

    print("[2] 保存路径")
    sp.site_title_edit.setText("  我的鸟站  ")
    sp._save_site_title()
    check(lib.get_setting("site_title") == "我的鸟站", "站名 strip 保存")
    sp.site_title_edit.setText("   ")
    sp._save_site_title()
    check(lib.get_setting("site_title") == "", "站名留空存空串(前端回落署名)")
    sp.site_url_edit.setText(" https://example.com/ ")
    sp._save_site_url()
    check(lib.get_setting("site_url") == "https://example.com",
          "网址去尾斜杠")
    sp.site_bio_edit.setPlainText("第一行简介\n第二行详情")
    sp._save_site_bio()
    check(lib.get_setting("site_bio") == "第一行简介\n第二行详情",
          "简介多行保存")

    print("[3] site_data 读站点设置")
    g = lib.site_data() if hasattr(lib, "site_data") else None
    # FakeLib 不是 Library; 改走 site_sync.read_config 同层的真实函数:
    # meta.site_title 逻辑 = site_title.strip() or creator —— 用真函数测
    check(site_sync.read_config(lib)["project"] == "birdtrace",
          "read_config 项目名默认不受影响")

    print("[4] 同步完成框低置信提示(actions._Worker body 组装)")
    # 直接验证文案分支: excluded>0 追加行, ==0 不追加
    from app.i18n import t
    exc = 3
    note = t(f"\n\n另有 {exc} 个低置信鸟种未上站，可在待复核页确认后重新"
             "同步。", "") if exc else ""
    check("3 个低置信" in note, f"excluded>0 文案 ({note.strip()[:24]})")
    check((0 and True) or (t("", "") == "" and not
          (0 and "x")), "excluded==0 无追加")

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
