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
        self.writes = []

    def get_setting(self, k, d=""):
        return self.store.get(k, d)

    def set_setting(self, k, v):
        self.writes.append((k, v))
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
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from app import i18n
    from app.ui.settings_page import SettingsPage
    from app.ui.timeline.actions import site_sync_done_text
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

    print("[3] 回填现值且构造不写库")
    lib2 = FakeLib()
    lib2.store.update({
        "site_title": "我的鸟站",
        "site_url": "https://my.example.com",
        "site_bio": "第一行\n第二行",
    })
    before_store = dict(lib2.store)
    sp2 = SettingsPage(lib2, None)
    check(sp2.site_title_edit.text() == "我的鸟站", "站名回填正确")
    check(sp2.site_url_edit.text() == "https://my.example.com", "网址回填正确")
    check(sp2.site_bio_edit.toPlainText() == "第一行\n第二行", "简介多行回填正确")
    site_writes = [k for k, _ in lib2.writes if k.startswith("site_")]
    check(site_writes == []
          and {k: lib2.store.get(k) for k in before_store} == before_store,
          "构造回填过程不触发站点设置写库")

    print("[4] 不改文本触发 editingFinished 不丢值")
    sp2.site_title_edit.editingFinished.emit()
    sp2.site_url_edit.editingFinished.emit()
    check(lib2.store["site_title"] == "我的鸟站"
          and lib2.store["site_url"] == "https://my.example.com",
          "未修改时触发 editingFinished 保持原值")

    print("[5] 三个输入框左缘对齐")
    sp2.resize(960, 1200)
    sp2.show()
    app.processEvents()
    p_card = sp2.site_title_edit.parentWidget()
    check(p_card is sp2.site_bio_edit.parentWidget()
          and p_card is sp2.site_url_edit.parentWidget(),
          "三个输入框在同一父卡片内")
    xs = [w.mapTo(p_card, QPoint(0, 0)).x() for w in (
        sp2.site_title_edit, sp2.site_bio_edit, sp2.site_url_edit)]
    check(xs[0] == xs[1] == xs[2] and xs[0] > 0,
          f"三个输入框 x 坐标完全相等 ({xs})")
    sp2.close()

    print("[6] 同步完成框文案(site_sync_done_text)")
    old_lang = i18n.lang()
    try:
        i18n.set_lang("zh")
        out = {"project_url": "https://x", "url": ""}
        body_exc = site_sync_done_text(
            {"species": 3, "thumb": 7, "excluded_species": 3}, out)
        check("3 个低置信" in body_exc, "中文 excluded=3 含低置信提示")
        body_zero = site_sync_done_text(
            {"species": 3, "thumb": 7, "excluded_species": 0}, out)
        check("低置信" not in body_zero, "中文 excluded=0 不含低置信")
        body_none = site_sync_done_text({"species": 3, "thumb": 7}, out)
        check("低置信" not in body_none, "中文无 excluded 键不含低置信")

        i18n.set_lang("en")
        body_en = site_sync_done_text(
            {"species": 3, "thumb": 7, "excluded_species": 3}, out)
        check("3 low-confidence species" in body_en and "Deployed 3 species" in body_en,
              "英文 excluded=3 含英文提示与部署统计")
        body_en0 = site_sync_done_text(
            {"species": 3, "thumb": 7, "excluded_species": 0}, out)
        check("low-confidence" not in body_en0, "英文 excluded=0 不含低置信")
    finally:
        i18n.set_lang(old_lang or "zh")

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
