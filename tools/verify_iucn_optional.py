# -*- coding: utf-8 -*-
"""IUCN 可选资产验证(WP-OSS-1, 2026-12-14, 无界面):

公开构建不带 assets/data/iucn_status.json(IUCN 条款要求再分发须事先
书面许可), 程序必须缺该文件照常运行, 只是界面不显示保护等级:
  [1] db.load_iucn_status(): 文件不存在返回空字典; 存在时原样读出
  [2] share_dialog.iucn_of(): 空等级/LC(无危)/无数据返回 None, 受威胁码原样返回
  [3] 临时库缺 IUCN 文件: fill_species() 照常建完图鉴, species.iucn 全空
  [4] 临时库带只含两三条的假 IUCN 文件: 对应鸟种读到等级, 其余为空

全程用临时目录当照片库与 assets 目录(真实 catalog/labels 只读复制),
不碰真实照片库。用法: .venv/Scripts/python.exe -X utf8 tools/verify_iucn_optional.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

import app.db as db

OK = {"n": 0}
FAILED = {"v": False}


def check(cond, msg):
    print(f"[{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    OK["n"] += bool(cond)
    FAILED["v"] |= not cond


class _FakeLib:
    """iucn_of 只用 lib.species_info(code)["iucn"], 一个最小假库即可。"""

    def __init__(self, iucn):
        self._v = iucn

    def species_info(self, code):
        return {"iucn": self._v}


def make_fake_assets(td: Path, iucn_map: dict | None) -> Path:
    """临时 assets 目录: 真实 catalog/labels 复制件(+可选假 IUCN 文件)。"""
    assets = td / "assets"
    (assets / "data").mkdir(parents=True)
    shutil.copy2(PROJ / "assets" / "data" / "species_catalog.json",
                 assets / "data" / "species_catalog.json")
    shutil.copy2(PROJ / "assets" / "data" / "labels.json",
                 assets / "data" / "labels.json")
    if iucn_map is not None:
        (assets / "data" / "iucn_status.json").write_text(
            json.dumps(iucn_map, ensure_ascii=False), encoding="utf-8")
    return assets


def fill_in_tmp(assets: Path, td: Path) -> "db.Library":
    """临时照片库 + 把 db.ASSETS 指到临时 assets, 跑 fill_species()。"""
    lib = db.Library(td / "lib")
    saved = db.ASSETS
    db.ASSETS = assets
    try:
        lib.fill_species()
    finally:
        db.ASSETS = saved
    return lib


def close(lib: "db.Library"):
    try:
        lib.conn.close()
        lib._local.conn = None
    except Exception:
        pass


def main() -> int:
    # ---- [1] load_iucn_status ----
    print("[1] load_iucn_status")
    with tempfile.TemporaryDirectory(prefix="bt_iucn_empty_") as td:
        saved = db.ASSETS
        db.ASSETS = Path(td)          # 空 assets 目录
        try:
            check(db.load_iucn_status() == {},
                  "assets 下没有 iucn_status.json → 返回空字典")
        finally:
            db.ASSETS = saved
    with tempfile.TemporaryDirectory(prefix="bt_iucn_small_") as td:
        saved = db.ASSETS
        db.ASSETS = Path(td)
        try:
            (Path(td) / "data").mkdir()
            (Path(td) / "data" / "iucn_status.json").write_text(
                json.dumps({"abcfoo1": "EN", "abcbar1": "VU"}),
                encoding="utf-8")
            check(db.load_iucn_status() == {"abcfoo1": "EN", "abcbar1": "VU"},
                  "有 iucn_status.json → 原样读出等级表")
        finally:
            db.ASSETS = saved

    # ---- [2] share_dialog.iucn_of ----
    print("[2] share_dialog.iucn_of")
    from app.ui.share_dialog import iucn_of
    check(iucn_of(_FakeLib(""), "warwhe1") is None,
          "空等级 → None")
    check(iucn_of(_FakeLib("LC"), "warwhe1") is None,
          "LC(无危) → None(无危不显示)")
    check(iucn_of(_FakeLib(None), "warwhe1") is None,
          "无数据(NULL) → None")
    check(iucn_of(_FakeLib("XX"), "warwhe1") is None,
          "非受威胁码 → None")
    check(iucn_of(_FakeLib("EN"), "warwhe1") == "EN",
          "受威胁码 EN → 原样返回")
    check(iucn_of(_FakeLib("EN"), None) is None,
          "code=None → None")

    # ---- [3] 缺 IUCN 文件: fill_species 照常建完图鉴, iucn 全空 ----
    print("[3] fill_species 缺 IUCN 文件(临时库)")
    catalog = json.loads((PROJ / "assets" / "data" / "species_catalog.json")
                         .read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="bt_iucn_nofile_") as td:
        tdp = Path(td)
        lib = fill_in_tmp(make_fake_assets(tdp, None), tdp)
        try:
            n = lib.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
            empty = lib.conn.execute(
                "SELECT COUNT(*) FROM species WHERE iucn IS NULL OR iucn=''"
            ).fetchone()[0]
            check(n == len(catalog),
                  f"图鉴建完: species {n} 种 == catalog {len(catalog)} 种")
            check(empty == n, "species.iucn 列全空")
        finally:
            close(lib)

    # ---- [4] 带假 IUCN 文件(只含两三条): 对应鸟种读到等级 ----
    print("[4] fill_species 带假 IUCN 文件(临时库)")
    codes = [s["code"] for s in catalog[:3]]
    iucn_map = {codes[0]: "EN", codes[1]: "VU", codes[2]: "LC"}
    with tempfile.TemporaryDirectory(prefix="bt_iucn_fake_") as td:
        tdp = Path(td)
        lib = fill_in_tmp(make_fake_assets(tdp, iucn_map), tdp)
        try:
            n = lib.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
            filled = lib.conn.execute(
                "SELECT COUNT(*) FROM species WHERE iucn<>''").fetchone()[0]
            check(n == len(catalog), f"图鉴建完: species {n} 种")
            check(filled == len(iucn_map),
                  f"恰好 {len(iucn_map)} 个鸟种读到等级")
            rows = lib.conn.execute(
                "SELECT code, iucn FROM species WHERE iucn<>''").fetchall()
            got = {r["code"]: r["iucn"] for r in rows}
            check(got == iucn_map,
                  "等级与假文件一致(EN/VU/LC); LC 也按文件内容落库(显示层"
                  "由 iucn_of 过滤无危)")
        finally:
            close(lib)

    # ---- [5] load_iucn_meta & iucn_version_label ----
    print("[5] load_iucn_meta & iucn_version_label")
    with tempfile.TemporaryDirectory(prefix="bt_iucn_meta_empty_") as td:
        saved = db.ASSETS
        db.ASSETS = Path(td)
        try:
            check(db.load_iucn_meta() == {},
                  "缺 iucn_meta.json → load_iucn_meta() 返回空字典")
            check(db.iucn_version_label() == "IUCN",
                  "缺 iucn_meta.json → iucn_version_label() 返回 'IUCN'")
        finally:
            db.ASSETS = saved
    with tempfile.TemporaryDirectory(prefix="bt_iucn_meta_ok_") as td:
        saved = db.ASSETS
        db.ASSETS = Path(td)
        try:
            (Path(td) / "data").mkdir()
            (Path(td) / "data" / "iucn_meta.json").write_text(
                json.dumps({"red_list_version": "2026-2", "source": "IUCN Red List"}),
                encoding="utf-8")
            meta = db.load_iucn_meta()
            check(meta.get("red_list_version") == "2026-2",
                  "有 iucn_meta.json → load_iucn_meta() 读出版本号")
            check(db.iucn_version_label() == "IUCN 2026-2",
                  "有 iucn_meta.json → iucn_version_label() 返回 'IUCN 2026-2'")
        finally:
            db.ASSETS = saved

    print()
    print(f"===== PASS={OK['n']} =====")
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
