# -*- coding: utf-8 -*-
"""鸟名专用拼音模块(单源封装 pypinyin 多音字覆盖词典)。

默认 pypinyin 词典会把部分常见鸟名读成非鸟名读音(如"长耳鸮"的"长"
读 zhǎng、"绿林莺"的"绿"读 lù 等)。本模块集中维护单字与词组覆盖表,
供数据库拼音搜索列(app/db.py)与分享卡拼音注音(app/ui/share_dialog.py)
共用, 保证全项目口径一致。
"""
from __future__ import annotations

import threading

PINYIN_VERSION = "2"

_SINGLE_OVERRIDES: dict[int, str] = {
    ord("长"): "cháng",   # i18n:ok  长尾/长耳/长嘴/长脚等 171 种(酋长鹂由词组保回 zhǎng)
    ord("藏"): "zàng",    # i18n:ok  藏马鸡/藏雪鸡/青藏* 等 13 种全为西藏/藏区名
    ord("佛"): "fó",      # i18n:ok  佛法僧/佛得角/佛罗里达等 19 种
    ord("勒"): "lè",      # i18n:ok  加勒比/圣赫勒拿/弗洛勒斯/巴勒斯坦等 11 种
}

_PHRASE_OVERRIDES: dict[str, list[list[str]]] = {
    "酋长": [["qiú"], ["zhǎng"]],                     # i18n:ok  10 种酋长鹂读 zhǎng
    "绿林": [["lǜ"], ["lín"]],                        # i18n:ok  绿林莺/绿林戴胜(非绿林好汉)
    "南无须": [["nán"], ["wú"], ["xū"]],              # i18n:ok  南无须小霸鹟(非南无阿弥陀佛)
    "强嘴": [["qiáng"], ["zuǐ"]],                     # i18n:ok  强嘴䴕雀(非倔强强嘴)
    "蒙古": [["měng"], ["gǔ"]],                       # i18n:ok  蒙古沙鸻/蒙古银鸥/蒙古百灵等
    "乌干达": [["wū"], ["gān"], ["dá"]],              # i18n:ok  乌干达柳莺等
    "尼泊尔": [["ní"], ["bó"], ["ěr"]],               # i18n:ok  尼泊尔鹪鹛
    "洪都拉斯": [["hóng"], ["dū"], ["lā"], ["sī"]],   # i18n:ok  洪都拉斯蜂鸟
    "民都洛": [["mín"], ["dū"], ["luò"]],             # i18n:ok  民都洛鹰鸮/鹃鵙
    "秘魯": [["bì"], ["lǔ"]],                         # i18n:ok  繁体秘魯草地鷚补漏
    "查查": [["chá"], ["chá"]],                       # i18n:ok  查查波亚蚁鸫
    "斗蓬": [["dǒu"], ["péng"]],                      # i18n:ok  斗蓬鹛(异写斗篷)
    "塞内加尔": [["sài"], ["nèi"], ["jiā"], ["ěr"]],  # i18n:ok
    "塞舌尔": [["sài"], ["shé"], ["ěr"]],             # i18n:ok
    "塞席尔": [["sài"], ["xí"], ["ěr"]],              # i18n:ok
    "塞浦路斯": [["sài"], ["pǔ"], ["lù"], ["sī"]],    # i18n:ok
    "塞普路斯": [["sài"], ["pǔ"], ["lù"], ["sī"]],    # i18n:ok
    "埃塞": [["āi"], ["sài"]],                        # i18n:ok
}

_LOCK = threading.Lock()
_LOADED = False


def _ensure_loaded() -> None:
    """惰性加载鸟名多音字覆盖词典(仅首次执行, 线程与重复调用安全)。"""
    global _LOADED
    if _LOADED:
        return
    with _LOCK:
        if _LOADED:
            return
        from pypinyin import load_phrases_dict, load_single_dict
        load_single_dict(_SINGLE_OVERRIDES)
        load_phrases_dict(_PHRASE_OVERRIDES)
        _LOADED = True


def bird_pinyin_tone(cn: str) -> list[str]:
    """逐字音节列表(带声调), 与汉字一一对应; 长度异常时回退整串。"""
    if not cn:
        return []
    _ensure_loaded()
    from pypinyin import Style, lazy_pinyin
    pys = lazy_pinyin(cn, style=Style.TONE)
    return pys if len(pys) == len(cn) else ["".join(pys)]


def bird_pinyin_normal(cn: str) -> str:
    """无声调全拼小写串(供数据库 cn_pinyin 与静态站检索)。"""
    if not cn:
        return ""
    _ensure_loaded()
    from pypinyin import Style, lazy_pinyin
    return "".join(lazy_pinyin(cn, style=Style.NORMAL)).lower()


def bird_pinyin_initials(cn: str) -> str:
    """声母首字母小写串(供数据库 cn_initials 缩写检索)。"""
    if not cn:
        return ""
    _ensure_loaded()
    from pypinyin import Style, lazy_pinyin
    return "".join(lazy_pinyin(cn, style=Style.FIRST_LETTER)).lower()
