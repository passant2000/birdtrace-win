# -*- coding: utf-8 -*-
"""鸟名多音字拼音验证: 单源词典覆盖 / 分享卡口径一致 / 老库自动升级 / 静态站链路。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_pinyin.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond: bool, msg: str):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# (中文名, 期望带声调逐字列表, 期望无声调全拼, 期望首字母)
CASES: list[tuple[str, list[str], str, str]] = [
    ("长耳鸮", ["cháng", "ěr", "xiāo"], "changerxiao", "cex"),
    ("长尾鸭", ["cháng", "wěi", "yā"], "changweiya", "cwy"),
    ("黑翅长脚鹬", ["hēi", "chì", "cháng", "jiǎo", "yù"], "heichichangjiaoyu", "hccjy"),
    ("黄嘴酋长鹂", ["huáng", "zuǐ", "qiú", "zhǎng", "lí"], "huangzuiqiuzhangli", "hzqzl"),
    ("藏马鸡", ["zàng", "mǎ", "jī"], "zangmaji", "zmj"),
    ("青藏白腰雨燕", ["qīng", "zàng", "bái", "yāo", "yǔ", "yàn"], "qingzangbaiyaoyuyan", "qzbyyy"),
    ("西藏毛腿沙鸡", ["xī", "zàng", "máo", "tuǐ", "shā", "jī"], "xizangmaotuishaji", "xzmtsj"),
    ("绿林莺", ["lǜ", "lín", "yīng"], "lvlinying", "lly"),
    ("黑喉绿林莺", ["hēi", "hóu", "lǜ", "lín", "yīng"], "heihoulvlinying", "hhlly"),
    ("绿林戴胜", ["lǜ", "lín", "dài", "shèng"], "lvlindaisheng", "llds"),
    ("南无须小霸鹟", ["nán", "wú", "xū", "xiǎo", "bà", "wēng"], "nanwuxuxiaobaweng", "nwxxbw"),
    ("强嘴䴕雀", ["qiáng", "zuǐ", "liè", "què"], "qiangzuilieque", "qzlq"),
    ("蒙古沙鸻", ["měng", "gǔ", "shā", "héng"], "menggushaheng", "mgsh"),
    ("乌干达柳莺", ["wū", "gān", "dá", "liǔ", "yīng"], "wugandaliuying", "wgdly"),
    ("尼泊尔鹪鹛", ["ní", "bó", "ěr", "jiāo", "méi"], "niboerjiaomei", "nbejm"),
    ("洪都拉斯蜂鸟", ["hóng", "dū", "lā", "sī", "fēng", "niǎo"], "hongdulasifengniao", "hdlsfn"),
    ("民都洛鹰鸮", ["mín", "dū", "luò", "yīng", "xiāo"], "minduluoyingxiao", "mdlyx"),
    ("秘魯草地鷚", ["bì", "lǔ", "cǎo", "dì", "liù"], "bilucaodiliu", "blcdl"),
    ("查查波亚蚁鸫", ["chá", "chá", "bō", "yà", "yǐ", "dōng"], "chachaboyayidong", "ccbyyd"),
    ("斗蓬鹛", ["dǒu", "péng", "méi"], "doupengmei", "dpm"),
    ("斗篷兀鹫", ["dǒu", "péng", "wù", "jiù"], "doupengwujiu", "dpwj"),
    ("黄翼斑斗鹎", ["huáng", "yì", "bān", "dòu", "bēi"], "huangyibandoubei", "hybdb"),
    ("佛得角鹱", ["fó", "dé", "jiǎo", "hù"], "fodejiaohu", "fdjh"),
    ("蓝胸佛法僧", ["lán", "xiōng", "fó", "fǎ", "sēng"], "lanxiongfofaseng", "lxffs"),
    ("加勒比崖燕", ["jiā", "lè", "bǐ", "yá", "yàn"], "jialebiyayan", "jlbyy"),
    ("圣赫勒拿杜鹃", ["shèng", "hè", "lè", "ná", "dù", "juān"], "shenghelenadujuan", "shlndj"),
    ("塞内加尔鸦鹃", ["sài", "nèi", "jiā", "ěr", "yā", "juān"], "saineijiaeryajuan", "snjeyj"),
    ("塞舌尔绣眼鸟", ["sài", "shé", "ěr", "xiù", "yǎn", "niǎo"], "saisheerxiuyanniao", "ssexyn"),
    ("塞席尔寿带", ["sài", "xí", "ěr", "shòu", "dài"], "saixiershoudai", "sxesd"),
    ("塞浦路斯林莺", ["sài", "pǔ", "lù", "sī", "lín", "yīng"], "saipulusilinying", "splsly"),
    ("塞普路斯莺", ["sài", "pǔ", "lù", "sī", "yīng"], "saipulusiying", "splsy"),
    ("埃塞长耳鸮", ["āi", "sài", "cháng", "ěr", "xiāo"], "aisaichangerxiao", "ascex"),
]


def main() -> int:
    from app.core.pinyin import (PINYIN_VERSION, bird_pinyin_initials,
                                 bird_pinyin_normal, bird_pinyin_tone)
    from app.db import Library
    from app.ui.share_dialog import pinyin_spaced

    print("\n[1] 重点鸟名多音字拼音 & share_dialog.pinyin_spaced 一致性")
    check(bird_pinyin_tone("") == []
          and bird_pinyin_normal("") == ""
          and bird_pinyin_initials("") == ""
          and pinyin_spaced("") == [],
          "空串返回空列表/空串")

    for cn, exp_tone, exp_norm, exp_ini in CASES:
        got_tone = bird_pinyin_tone(cn)
        got_norm = bird_pinyin_normal(cn)
        got_ini = bird_pinyin_initials(cn)
        got_share = pinyin_spaced(cn)
        ok = (got_tone == exp_tone and got_norm == exp_norm
              and got_ini == exp_ini and got_share == exp_tone)
        check(ok, f"{cn}: tone={got_tone} norm={got_norm} ini={got_ini}")

    print("\n[2] 老库自动升级 (_migrate -> _refresh_species_pinyin_if_stale)")
    tmp_dir = Path(tempfile.mkdtemp(prefix="birdtrace_pinyin_"))
    try:
        lib = Library(tmp_dir)
        lib.fill_species()
        row_owl = lib.conn.execute(
            "SELECT code, cn_pinyin, cn_initials FROM species WHERE cn=?",
            ("长耳鸮",)).fetchone()
        check(row_owl is not None
              and row_owl["cn_pinyin"] == "changerxiao"
              and row_owl["cn_initials"] == "cex"
              and lib.get_setting("pinyin_version") == PINYIN_VERSION,
              f"fill_species 直接写入正确拼音与版本: {dict(row_owl) if row_owl else None}")

        # 模拟老库: 把长耳鸮和黄嘴酋长鹂改回旧值/脏值, 并删除 pinyin_version
        lib.conn.execute(
            "UPDATE species SET cn_pinyin='zhangerxiao', cn_initials='zex' "
            "WHERE cn=?", ("长耳鸮",))
        lib.conn.execute(
            "UPDATE species SET cn_pinyin='old_cacique', cn_initials='oc' "
            "WHERE cn=?", ("黄嘴酋长鹂",))
        lib.conn.execute(
            "DELETE FROM settings WHERE key='pinyin_version'")
        lib.conn.commit()
        lib.conn.close()

        # 重新打开老库, 触发 _migrate() 自动升级
        lib2 = Library(tmp_dir)
        try:
            row_owl2 = lib2.conn.execute(
                "SELECT code, cn_pinyin, cn_initials FROM species WHERE cn=?",
                ("长耳鸮",)).fetchone()
            row_cac2 = lib2.conn.execute(
                "SELECT code, cn_pinyin, cn_initials FROM species WHERE cn=?",
                ("黄嘴酋长鹂",)).fetchone()
            ver2 = lib2.get_setting("pinyin_version")
            check(row_owl2 is not None
                  and row_owl2["cn_pinyin"] == "changerxiao"
                  and row_owl2["cn_initials"] == "cex",
                  f"老库重开后长耳鸮自动刷新: {dict(row_owl2) if row_owl2 else None}")
            check(row_cac2 is not None
                  and row_cac2["cn_pinyin"] == "huangzuiqiuzhangli"
                  and row_cac2["cn_initials"] == "hzqzl",
                  f"老库重开后黄嘴酋长鹂保持 zhǎng: {dict(row_cac2) if row_cac2 else None}")
            check(ver2 == PINYIN_VERSION,
                  f"settings.pinyin_version 已升级为 {ver2!r}")

            print("\n[3] 静态站 site_data() 链路断言")
            lib2.conn.execute(
                "INSERT INTO batches(mode,dest,region_id,count) "
                "VALUES('copy',?,'CN-BJ',1)", (str(tmp_dir / "src"),))
            bid = lib2.conn.execute(
                "SELECT id FROM batches LIMIT 1").fetchone()["id"]
            pid = lib2.add_photo(
                str(tmp_dir / "owl.jpg"), "deadbeef01234567",
                12345, 1700000000.0, 1600, 1200, bid)
            lib2.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, "2026-05-20 08:30:00"))
            lib2.conn.execute(
                "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
                "VALUES(?,?,1,0.95,'detect')", (pid, row_owl2["code"]))
            lib2.conn.commit()

            sd = lib2.site_data()
            sps = sd.get("species") or []
            check(len(sps) == 1
                  and sps[0]["cn"] == "长耳鸮"
                  and sps[0]["py"] == "changerxiao"
                  and sps[0]["ini"] == "cex",
                  f"site_data() species[0] 拼音正确: {sps[0] if sps else None}")
        finally:
            lib2.conn.close()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
