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

    def __init__(self, fail_keys=None):
        self.store = {}
        self.writes = []
        self.fail_keys = set(fail_keys or ())

    def get_setting(self, k, d=""):
        return self.store.get(k, d)

    def set_setting(self, k, v):
        if k in self.fail_keys:
            raise OSError(f"simulated write failure: {k}")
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
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication(sys.argv)
    from app import i18n
    from app.ui.settings_page import SettingsPage
    from app.ui.timeline.actions import site_sync_done_text
    lib = FakeLib()
    sp = SettingsPage(lib, None)
    # WP-KEYS: 设置页判断「是否内置」不得拉起地图模块——amap_view 顶部
    # import QtWebEngineWidgets(约190MB DLL), 会破坏「首开地图页才加载」
    # 的懒加载。本脚本到此没有任何路径导入过它们, _builtin 若误经
    # amap_view 取值, 这里立即变红(故放在最前、构造首个页面后即验)。
    check("app.ui.amap_view" not in sys.modules
          and "PySide6.QtWebEngineWidgets" not in sys.modules,
          "设置页构造不导入 amap_view / QtWebEngineWidgets")
    # B5(批次4): 默认地区为全球/无省级国家时子地区下拉隐藏
    check(sp.sub_combo.isHidden(), "B5: 默认 GLOBAL 时子地区下拉隐藏")
    _cn_i = sp.region_combo.findData("CN")
    sp.region_combo.setCurrentIndex(_cn_i)
    check(not sp.sub_combo.isHidden() and sp.sub_combo.isEnabled(),
          "B5: 选有省级的国家(CN)后子地区下拉显示且可用")
    sp.region_combo.setCurrentIndex(0)
    check(sp.sub_combo.isHidden() and not sp.sub_combo.isEnabled(),
          "B5: 切回 GLOBAL 后子地区下拉再次隐藏")

    print("[1] 站点卡控件")
    check(hasattr(sp, "site_title_edit") and hasattr(sp, "site_bio_edit")
          and hasattr(sp, "site_url_edit"), "三个输入控件存在")
    check(sp.site_title_edit.placeholderText() != "", "站名占位含回落提示")
    check(sp.site_url_edit.placeholderText().startswith("https://")
          and "birdtrace.pages.dev" not in sp.site_url_edit.placeholderText(),
          "网址占位为中性 https 示例(不再指向维护者站)")
    hints0 = "\n".join(w.text() for w in sp.findChildren(QLabel))
    check("建议改自己的项目名，被占会加随机后缀" in hints0
          and "birdtrace.pages.dev" not in hints0,
          "项目名提示改「被占会加随机后缀」且无维护者地址")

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
        check("3 个识别把握低的鸟种未上站" in body_exc,
              "中文 excluded=3 含识别把握低提示(2026-12-13 措辞统一)")
        body_zero = site_sync_done_text(
            {"species": 3, "thumb": 7, "excluded_species": 0}, out)
        check("识别把握低" not in body_zero,
              "中文 excluded=0 不含识别把握低提示")
        body_none = site_sync_done_text({"species": 3, "thumb": 7}, out)
        check("识别把握低" not in body_none, "中文无 excluded 键不含识别把握低")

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

    print("[7] WP-KEYS: 申请方法链接与占位文案(按是否内置)")
    from PySide6.QtWidgets import QLabel, QLineEdit
    from app.core import map_creds, site_sync
    apply_links = [w for w in sp.findChildren(QLabel)
                   if "申请方法详见使用说明" in w.text()]
    check(any(w.parentWidget() is sp.key_edit.parentWidget()
              for w in apply_links)
          and any(w.parentWidget() is sp.cf_acc_edit.parentWidget()
                  for w in apply_links),
          f"地图卡与云端卡各有「申请方法详见使用说明」链接(共{len(apply_links)}个)")
    try:          # win=None(测试桩): 点击链接不应抛异常
        for w in apply_links:
            w.linkActivated.emit("apply-guide")
    except Exception as e:   # noqa: BLE001
        check(False, f"win=None 时点申请链接不应报错: {e}")
    else:
        check(True, "win=None(测试桩)时点申请链接不报错")

    saved_keys = (map_creds.AMAP_WEB_KEY, map_creds.AMAP_JS_KEY,
                  map_creds.AMAP_JS_SECRET,
                  site_sync.DEFAULT_CF_ACCOUNT, site_sync.DEFAULT_CF_TOKEN)
    try:
        # 强制「未内置」(开源包状态): 替换 _builtin() 读的模块属性后重建
        (map_creds.AMAP_WEB_KEY, map_creds.AMAP_JS_KEY,
         map_creds.AMAP_JS_SECRET) = ("", "", "")
        site_sync.DEFAULT_CF_ACCOUNT = site_sync.DEFAULT_CF_TOKEN = ""
        sp_off = SettingsPage(lib, None)
        texts_off = "\n".join(
            [w.placeholderText() for w in sp_off.findChildren(QLineEdit)]
            + [w.text() for w in sp_off.findChildren(QLabel)])
        check("已内置" not in texts_off,
              "全部未内置: 占位/说明不再出现「已内置」")
        check("未内置" in texts_off, "全部未内置: 出现「未内置」提示")
        check("需要填写你自己的 Account ID / Token" in texts_off,
              "全部未内置: sync_hint 换成自填说明")
        check("申请方法详见使用说明" in texts_off,
              "全部未内置: 申请链接仍在")
    finally:
        (map_creds.AMAP_WEB_KEY, map_creds.AMAP_JS_KEY,
         map_creds.AMAP_JS_SECRET,
         site_sync.DEFAULT_CF_ACCOUNT, site_sync.DEFAULT_CF_TOKEN) = saved_keys

    try:
        # 用哑值模拟「内置」(不依赖本机有无密钥文件, 两分支都可复现)
        (map_creds.AMAP_WEB_KEY, map_creds.AMAP_JS_KEY,
         map_creds.AMAP_JS_SECRET, site_sync.DEFAULT_CF_ACCOUNT,
         site_sync.DEFAULT_CF_TOKEN) = ("k-web", "k-js", "k-sec",
                                        "k-acc", "k-tok")
        sp_on = SettingsPage(lib, None)
        check("已内置免费Key" in sp_on.key_edit.placeholderText()
              and "已内置（隐藏），开箱可用" in sp_on.jskey_edit.placeholderText()
              and "已内置（隐藏）；与高德JS Key成对使用"
              in sp_on.jssec_edit.placeholderText(),
              "恢复内置: 三个高德占位保持原文")
        check("已内置（隐藏）——留空保持" in sp_on.cf_acc_edit.placeholderText()
              and "已内置（隐藏），开箱可用" in sp_on.cf_tok_edit.placeholderText(),
              "恢复内置: Cloudflare 占位保持原文")
        labels_on = "\n".join(w.text() for w in sp_on.findChildren(QLabel))
        check("凭据已内置，换机零配置" in labels_on,
              "恢复内置: sync_hint 保持原文")
    finally:
        (map_creds.AMAP_WEB_KEY, map_creds.AMAP_JS_KEY,
         map_creds.AMAP_JS_SECRET,
         site_sync.DEFAULT_CF_ACCOUNT, site_sync.DEFAULT_CF_TOKEN) = saved_keys

    print("[8] 三格凭据保存反馈: 成功清空+占位 / 重开不回填")
    saved_ph = "已保存（不显示）——留空保持，输入新值替换"
    lib3 = FakeLib()
    sp3 = SettingsPage(lib3, None)
    sp3.jskey_edit.setText(" js-key-1 ")
    sp3.jssec_edit.setText(" js-sec-1 ")
    ok_js = sp3._save_js_key()
    check(ok_js is True and lib3.get_setting("map_js_key") == "js-key-1"
          and lib3.get_setting("map_js_secret") == "js-sec-1",
          "JS Key/安全密钥保存成功落库(strip)")
    check(sp3.jskey_edit.text() == "" and sp3.jssec_edit.text() == ""
          and sp3.jskey_edit.placeholderText() == saved_ph
          and sp3.jssec_edit.placeholderText() == saved_ph,
          "JS Key/安全密钥保存成功清空输入并改「已保存」占位")
    sp3.cf_acc_edit.setText(" acc-xyz ")
    ok_acc = sp3._save_cf_account()
    check(ok_acc is True and lib3.get_setting("cf_account_id") == "acc-xyz",
          "Account ID 保存成功落库(strip)")
    check(sp3.cf_acc_edit.text() == ""
          and sp3.cf_acc_edit.placeholderText() == saved_ph,
          "Account ID 保存成功清空输入并改「已保存」占位")
    sp3.cf_tok_edit.setText(" tok-xyz ")
    ok_tok = sp3._save_cf_token()
    check(ok_tok is True and sp3.cf_tok_edit.text() == ""
          and sp3.cf_tok_edit.placeholderText() == saved_ph
          and lib3.get_setting("cf_pages_token"),
          "API Token 保存成功清空输入并改「已保存」占位")

    sp3_re = SettingsPage(lib3, None)
    check(sp3_re.jskey_edit.text() == "" and sp3_re.jssec_edit.text() == ""
          and sp3_re.cf_acc_edit.text() == ""
          and sp3_re.cf_tok_edit.text() == ""
          and sp3_re.jskey_edit.placeholderText() == saved_ph
          and sp3_re.jssec_edit.placeholderText() == saved_ph
          and sp3_re.cf_acc_edit.placeholderText() == saved_ph
          and sp3_re.cf_tok_edit.placeholderText() == saved_ph,
          "重开设置页不回填密钥值且三格占位显示已保存")
    check(sp3_re.jskey_edit.echoMode() == QLineEdit.Password
          and sp3_re.jssec_edit.echoMode() == QLineEdit.Password
          and sp3_re.cf_tok_edit.echoMode() == QLineEdit.Password,
          "重开设置页密钥类保持 password 模式不回显")

    print("[9] 凭据保存失败: 保留输入、不显示成功")
    lib4 = FakeLib()
    sp4 = SettingsPage(lib4, None)
    ph_j4 = sp4.jskey_edit.placeholderText()
    ph_s4 = sp4.jssec_edit.placeholderText()
    ph_a4 = sp4.cf_acc_edit.placeholderText()
    ph_t4 = sp4.cf_tok_edit.placeholderText()
    lib4.fail_keys = {"map_js_key", "map_js_secret",
                      "cf_account_id", "cf_pages_token"}
    sp4.jskey_edit.setText("bad-key")
    sp4.jssec_edit.setText("bad-sec")
    ok4 = sp4._save_js_key()
    check(ok4 is False and "map_js_key" not in lib4.store
          and "map_js_secret" not in lib4.store
          and sp4.jskey_edit.text() == "bad-key"
          and sp4.jssec_edit.text() == "bad-sec"
          and sp4.jskey_edit.placeholderText() == ph_j4
          and sp4.jssec_edit.placeholderText() == ph_s4,
          "JS Key/安全密钥写库失败: 保留输入、占位不变(不显示已保存)")
    sp4.cf_acc_edit.setText("bad-acc")
    ok4a = sp4._save_cf_account()
    check(ok4a is False and "cf_account_id" not in lib4.store
          and sp4.cf_acc_edit.text() == "bad-acc"
          and sp4.cf_acc_edit.placeholderText() == ph_a4,
          "Account ID 写库失败: 保留输入、占位不变(不显示已保存)")
    sp4.cf_tok_edit.setText("bad-tok")
    ok4t = sp4._save_cf_token()
    check(ok4t is False and "cf_pages_token" not in lib4.store
          and sp4.cf_tok_edit.text() == "bad-tok"
          and sp4.cf_tok_edit.placeholderText() == ph_t4
          and "已保存" not in sp4.cf_tok_edit.placeholderText(),
          "API Token 写库失败: 保留输入、占位不变(不显示已保存)")

    # 两格同时填、第二格失败: 第一格回滚、两格输入都保留
    lib5 = FakeLib()
    lib5.store["map_js_secret"] = "old-sec"
    sp5 = SettingsPage(lib5, None)
    ph_j5 = sp5.jskey_edit.placeholderText()
    lib5.fail_keys = {"map_js_secret"}
    sp5.jskey_edit.setText("new-key")
    sp5.jssec_edit.setText("new-sec")
    ok5 = sp5._save_js_key()
    check(ok5 is False and lib5.store.get("map_js_key", "") == ""
          and lib5.store.get("map_js_secret") == "old-sec"
          and sp5.jskey_edit.text() == "new-key"
          and sp5.jssec_edit.text() == "new-sec"
          and sp5.jskey_edit.placeholderText() == ph_j5,
          "JS Key 部分写库失败: 回滚已写项并保留全部输入")

    # 留空保持已存 Account ID, 不清空
    lib6 = FakeLib()
    lib6.store["cf_account_id"] = "keep-acc"
    sp6 = SettingsPage(lib6, None)
    ph6 = sp6.cf_acc_edit.placeholderText()
    ok6 = sp6._save_cf_account()
    check(ok6 is True and lib6.store["cf_account_id"] == "keep-acc"
          and sp6.cf_acc_edit.placeholderText() == ph6
          and ph6 == saved_ph,
          "Account ID 留空保持已存值(不清空)")

    print("[10] 检查连接: 凭据/项目名保存失败时不用旧凭据检查")
    from PySide6.QtWidgets import QMessageBox
    from app.core import site_sync as ss_mod
    old_conn = ss_mod.connection_status
    old_save_proj = ss_mod.save_project
    old_warn = QMessageBox.warning
    warnings = []
    QMessageBox.warning = staticmethod(
        lambda parent, title, text, *a, **k: warnings.append(
            (str(title), str(text))) or QMessageBox.StandardButton.Ok)
    conn_calls = []
    ss_mod.connection_status = lambda lib_obj: (
        conn_calls.append(1), (True, "连接正常"))[1]
    try:
        # 10a: Account ID 写库失败 → 不检查连接, 状态提示保存失败
        lib10 = FakeLib()
        lib10.fail_keys = {"cf_account_id"}
        sp10 = SettingsPage(lib10, None)
        sp10.cf_acc_edit.setText("new-acc")
        sp10.cf_tok_edit.setText("new-tok")
        sp10._cf_check_connection()
        st10 = sp10.cf_status.text()
        check(st10.startswith("✗ ") and "保存失败" in st10
              and "未检查连接" in st10 and conn_calls == []
              and sp10.cf_acc_edit.text() == "new-acc",
              f"Account 保存失败: 不检查连接、保留输入 ({st10!r})")

        # 10b: Token 写库失败 → 同样不检查连接
        lib10b = FakeLib()
        lib10b.fail_keys = {"cf_pages_token"}
        sp10b = SettingsPage(lib10b, None)
        sp10b.cf_acc_edit.setText("new-acc")
        sp10b.cf_tok_edit.setText("new-tok")
        sp10b._cf_check_connection()
        st10b = sp10b.cf_status.text()
        check(st10b.startswith("✗ ") and "保存失败" in st10b
              and conn_calls == []
              and sp10b.cf_tok_edit.text() == "new-tok",
              f"Token 保存失败: 不检查连接、保留输入 ({st10b!r})")

        # 10c: 项目名写库异常 → 不检查连接, 状态显示项目名保存失败
        lib10c = FakeLib()
        lib10c.fail_keys = {"cf_pages_project"}
        sp10c = SettingsPage(lib10c, None)
        sp10c.cf_proj_edit.setText("my-proj")
        sp10c._cf_check_connection()
        st10c = sp10c.cf_status.text()
        check(st10c.startswith("✗ ") and "项目名保存失败" in st10c
              and conn_calls == [] and sp10c.cf_proj_edit.text() == "my-proj",
              f"项目名写库异常: 不检查连接、保留输入 ({st10c!r})")

        # 10d: 全部保存成功 → 正常检查连接
        lib10d = FakeLib()
        sp10d = SettingsPage(lib10d, None)
        sp10d.cf_acc_edit.setText("acc-ok")
        sp10d.cf_tok_edit.setText("tok-ok")
        sp10d.cf_proj_edit.setText("proj-ok")
        sp10d._cf_check_connection()
        st10d = sp10d.cf_status.text()
        check(st10d == "✓ 连接正常" and len(conn_calls) == 1
              and lib10d.get_setting("cf_account_id") == "acc-ok"
              and lib10d.get_setting("cf_pages_project") == "proj-ok",
              f"保存成功才检查连接 ({st10d!r}, calls={len(conn_calls)})")

        # 11a: _save_cf_project 写库异常(非 SyncError) → 捕获、保留输入、不误重置
        lib11 = FakeLib()
        lib11.store["cf_pages_project"] = "old-proj"
        lib11.fail_keys = {"cf_pages_project"}
        sp11 = SettingsPage(lib11, None)
        warnings.clear()
        sp11.cf_proj_edit.setText("new-proj")
        ok11 = sp11._save_cf_project()
        check(ok11 is False
              and sp11.cf_proj_edit.text() == "new-proj"
              and lib11.get_setting("cf_pages_project") == "old-proj"
              and any("项目名保存失败" in w[0] for w in warnings),
              f"写库异常: 返回 False/保留输入/提示保存失败 ({warnings})")

        # 11b: 非法项目名(SyncError) → 仍提示不合法并回填旧值
        lib11b = FakeLib()
        lib11b.store["cf_pages_project"] = "old-proj"
        sp11b = SettingsPage(lib11b, None)
        warnings.clear()
        sp11b.cf_proj_edit.setText("Bad_Name!")
        ok11b = sp11b._save_cf_project()
        check(ok11b is False
              and sp11b.cf_proj_edit.text() == "old-proj"
              and any("项目名不合法" in w[0] for w in warnings),
              f"非法项目名: 提示不合法并回填旧值 ({warnings})")
    finally:
        ss_mod.connection_status = old_conn
        ss_mod.save_project = old_save_proj
        QMessageBox.warning = old_warn

    print("[12] site_sync_done_text: url_source / site_url_result 分列")
    from app.ui.timeline.actions import site_sync_done_text
    old_lang = i18n.lang()
    try:
        i18n.set_lang("zh")
        base_res = {"species": 2, "thumb": 5}
        # 12a: 接口确认(subdomain) + 回写成功
        t12a = site_sync_done_text(base_res, {
            "project_url": "https://x.pages.dev",
            "url": "https://dep.x.pages.dev",
            "url_source": "subdomain", "site_url_result": "updated"})
        check("正式网址：https://x.pages.dev（已确认：" in t12a
              and "部署结果：成功" in t12a
              and "网站地址回写：成功（已写入「网站地址」设置）" in t12a,
              f"确认网址+回写成功 ({t12a[:120]!r})")
        # 12b: fallback 未确认 → 不显示「正式网址：<fallback>」; 注明未写入
        t12b = site_sync_done_text(base_res, {
            "project_url": "https://birdtrace.pages.dev",
            "url": "", "url_source": "fallback",
            "site_url_result": "skipped_no_real_url"})
        check("正式网址：未确认" in t12b
              and "正式网址：https://birdtrace.pages.dev" not in t12b
              and "参考地址：https://birdtrace.pages.dev" in t12b
              and "网站地址回写：未写入" in t12b,
              f"fallback 标未确认不误称正式网址 ({t12b[:160]!r})")
        # 12c: 缺少 url_source(旧调用/未知) → 也按未确认处理
        t12c = site_sync_done_text(base_res, {
            "project_url": "https://x.pages.dev", "url": ""})
        check("正式网址：未确认" in t12c
              and "正式网址：https://x.pages.dev" not in t12c
              and "网站地址回写：未执行" in t12c,
              f"缺 url_source 按未确认 ({t12c[:140]!r})")
        # 12d: 保留自定义域名 + 回写失败
        t12d = site_sync_done_text(base_res, {
            "project_url": "https://x.pages.dev",
            "url": "https://dep.x.pages.dev",
            "url_source": "aliases",
            "site_url_result": "preserved_custom_domain"})
        check("已确认：接口返回的部署别名" in t12d
              and "保留已设置的自定义网站地址" in t12d,
              f"保留自定义域名状态 ({t12d[:160]!r})")
        t12e = site_sync_done_text(base_res, {
            "project_url": "https://x.pages.dev", "url": "",
            "url_source": "deployment_url",
            "site_url_result": "error: disk full"})
        check("已确认：接口返回的部署地址" in t12e
              and "网站地址回写：失败：disk full" in t12e,
              f"回写失败如实显示 ({t12e[:160]!r})")
        # 12f: 英文同口径
        i18n.set_lang("en")
        t12f = site_sync_done_text(base_res, {
            "project_url": "https://birdtrace.pages.dev", "url": "",
            "url_source": "fallback", "site_url_result": "skipped_no_real_url"})
        check("Site URL: unconfirmed" in t12f
              and "Site URL: https://birdtrace.pages.dev" not in t12f
              and "Site URL writeback: not written" in t12f,
              f"英文未确认/未写入 ({t12f[:160]!r})")
        t12g = site_sync_done_text(base_res, {
            "project_url": "https://x.pages.dev", "url": "",
            "url_source": "subdomain", "site_url_result": "updated"})
        check("Site URL: https://x.pages.dev (confirmed:" in t12g
              and "Site URL writeback: succeeded" in t12g,
              f"英文确认+回写成功 ({t12g[:160]!r})")
    finally:
        i18n.set_lang(old_lang or "zh")

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
