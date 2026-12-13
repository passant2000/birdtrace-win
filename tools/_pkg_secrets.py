# -*- coding: utf-8 -*-
"""打包断言用明文 Key 的读取入口(值本身绝不入库)。

`tools/assert_pkg_*.py` 要扫打包产物里有没有明文 Key 泄露, 需要真实的
Key 值作比对。这些值**不放进仓库**, 按下面的顺序取:

1) 环境变量:
   · BT_PKG_KEYS     高德/eBird 等 32 位 Key, 逗号分隔(顺序不限)
   · BT_MAPTILER_KEY MapTiler(原作者)Key
2) 本地文件 `data/_pkg_keys.py`(data/ 已 gitignore):
       PLAIN_KEYS = ["<32位Key>", "<32位Key>", "<32位Key>"]
       MT_KEY = "<MapTiler Key>"
3) 都没有 → 返回空, 调用方打印「未配置…跳过」, 相关断言不计入通过/失败。

背景: 仓库历史里曾提交过明文 Key(公开仓库), 现已从工作区移除; 旧 Key
应当在服务商后台轮换, 轮换后把新值放进上面任一处即可恢复这些检查。
"""
from __future__ import annotations

import os
from pathlib import Path

_LOCAL = Path(__file__).resolve().parent.parent / "data" / "_pkg_keys.py"


def _from_local() -> dict:
    if not _LOCAL.is_file():
        return {}
    try:
        ns: dict = {}
        exec(compile(_LOCAL.read_text(encoding="utf-8"), str(_LOCAL), "exec"),
             ns)
        return ns
    except Exception:
        return {}


def plain_keys() -> tuple[bytes, ...]:
    """高德/eBird 等 32 位 Key 的字节串元组; 未配置返回 ()。"""
    vals = [s.strip() for s in os.environ.get("BT_PKG_KEYS", "").split(",")]
    vals = [s for s in vals if s]
    if not vals:
        vals = [s for s in (_from_local().get("PLAIN_KEYS") or [])
                if isinstance(s, str) and s.strip()]
    return tuple(s.encode() for s in vals)


def mt_key() -> bytes:
    """MapTiler 原作者 Key 的字节串; 未配置返回 b""。"""
    v = os.environ.get("BT_MAPTILER_KEY", "").strip()
    if not v:
        v = _from_local().get("MT_KEY") or ""
    return v.encode() if isinstance(v, str) and v.strip() else b""
