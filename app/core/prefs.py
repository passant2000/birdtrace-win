# -*- coding: utf-8 -*-
"""对话框设置记忆(WP-P, 2026-12-13): 选项接着上次、目录接着上次、样式预设。

全部走库设置表(lib.get_setting/set_setting, 设置在图库数据库里), 键约定:
· dlg:<dialog>      对话框的选项类设置(JSON 整存; remember 与已存值合并)
· lastdir:<purpose> 上次目录(文件/目录选择框起始目录; path 是文件取其目录)
· card_presets      分享卡样式预设(单卡/批量共用; 内置项打 builtin 标)

用法(本 WP 各对话框已接; 导入页/重新识别等后续 WP 沿用同一接口):
    from ..core import prefs
    prefs.remember(lib, "import_page", {"mode": 1})   # 只记选项类, 范围类不记
    vals = prefs.recall(lib, "import_page")           # 没有返回 {}
    start = prefs.last_dir(lib, "import_dir", Path.home() / "Pictures")
    ...  # 文件/目录选择框以 start 为起始目录, 选完:
    prefs.set_last_dir(lib, "import_dir", picked_path)
"""
from __future__ import annotations

import json
from pathlib import Path

DLG_PREFIX = "dlg:"
DIR_PREFIX = "lastdir:"
PRESETS_KEY = "card_presets"

# 内置分享卡预设(两套, 用户拍板 2026-12-13): 版式索引=("自动","竖 3:5",
# "横 3:4","经典"); 分辨率索引=(标准2000/高清3000/原图); spot=批量卡显示鸟点。
# 名称是数据(进库后走 t() 显示), 行尾按数据码豁免静态检查。
BUILTIN_CARD_PRESETS = [
    {"name": "小红书竖卡", "name_en": "XHS portrait card",   # i18n:ok 预设名数据
     "theme": 0, "layout": 1, "res": 0, "lifer": True, "exif": True,
     "rounded": True, "spot": False, "builtin": True},
    {"name": "微信群横卡", "name_en": "WeChat group card",   # i18n:ok 预设名数据
     "theme": 0, "layout": 2, "res": 0, "lifer": True, "exif": True,
     "rounded": True, "spot": True, "builtin": True},
]


def remember(lib, dialog: str, values: dict) -> None:
    """与已存值合并后整存 JSON(键 dlg:<dialog>)。"""
    if lib is None or not values:
        return
    cur = recall(lib, dialog)
    cur.update(values)
    try:
        lib.set_setting(DLG_PREFIX + dialog,
                        json.dumps(cur, ensure_ascii=False))
    except Exception:
        pass                    # 设置表异常不拦界面(与 get_setting 同待遇)


def recall(lib, dialog: str) -> dict:
    """取某对话框的已存选项; 没有返回 {}。"""
    if lib is None:
        return {}
    raw = lib.get_setting(DLG_PREFIX + dialog, "")
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def last_dir(lib, purpose: str, fallback) -> Path:
    """上次目录; 不存在(盘没插/已删)则返回 fallback。"""
    fb = Path(fallback) if fallback is not None else Path.home()
    if lib is None:
        return fb
    raw = lib.get_setting(DIR_PREFIX + purpose, "")
    if raw:
        try:
            d = Path(raw)
            if d.is_dir():
                return d
        except OSError:
            pass                # 盘没插/已删: 落回默认
    return fb


def set_last_dir(lib, purpose: str, path) -> None:
    """记下上次目录(键 lastdir:<purpose>); path 是文件时取其所在目录。"""
    if lib is None or not path:
        return
    try:
        p = Path(str(path))
        d = p if p.is_dir() else p.parent
        if str(d):
            lib.set_setting(DIR_PREFIX + purpose, str(d))
    except OSError:
        pass


def clamp_idx(v, default: int, n: int) -> int:
    """记忆值→段位索引(非 int/越界回默认)。n=该控件的可选段数。"""
    return v if isinstance(v, int) and 0 <= v < n else default


def preset_label(p: dict) -> str:
    """预设显示名: 内置项双语走 t(), 用户存的用原名(可能中英任意)。"""
    if p.get("builtin"):
        from ..i18n import t
        return t(p["name"], p.get("name_en") or p["name"])
    return p["name"]


def card_presets_get(lib) -> list[dict]:
    """分享卡预设全列表: 设置里没存过(或存坏了)→内置两套。"""
    if lib is not None:
        raw = lib.get_setting(PRESETS_KEY, "")
        if raw:
            try:
                v = json.loads(raw)
                if isinstance(v, list):
                    out = [dict(p) for p in v
                           if isinstance(p, dict) and p.get("name")]
                    if out:
                        return out
            except Exception:
                pass
    return [dict(p) for p in BUILTIN_CARD_PRESETS]


def card_presets_save(lib, presets: list[dict]) -> None:
    """整存预设列表(含内置项——一旦存过, 库里的为准)。"""
    if lib is None:
        return
    lib.set_setting(PRESETS_KEY, json.dumps(presets, ensure_ascii=False))


def card_preset_upsert(lib, preset: dict) -> None:
    """存当前样式为预设: 同名覆盖(内置同名转为用户项, 之后可删), 其余不动。"""
    p = dict(preset)
    p["builtin"] = False
    presets = card_presets_get(lib)
    name = p.get("name")
    for i, old in enumerate(presets):
        if old.get("name") == name:
            presets[i] = p
            break
    else:
        presets.append(p)
    card_presets_save(lib, presets)


def card_preset_delete(lib, name: str) -> bool:
    """删除预设; 只许删用户存的(builtin 项不动)。删了返回 True。"""
    presets = card_presets_get(lib)
    target = next((p for p in presets if p.get("name") == name), None)
    if target is None or target.get("builtin"):
        return False
    card_presets_save(lib, [p for p in presets
                            if p.get("name") != name])
    return True
