# -*- coding: utf-8 -*-
"""verify_site_build_cancel: build_site 进度回调与取消(RC1 整改, 纯逻辑)。

无界面: 不 import PySide6, 也不设置 QT_QPA_PLATFORM(契约如此)。
夹具: 临时库 + 12 张小图(PIL 生成, 3 个鸟种), 建库写法参照
verify_site_offline 的临时库夹具; 站点产物口径参照 verify_static_site。
用例:
  [a] progress(done,total,stage) 三阶段都出现; images 阶段 done 单调不减
      且最后一次 done==total(12 张); collect/render 各报起止
  [b1] dest 原不存在: images 阶段若干张之后取消 → SiteBuildCancelled,
       dest 仍不存在(半成品绝不落位), dest 旁无 ".{dest}.build-" 残留
  [b2] dest 已有旧站点: 取消后旧站点逐文件原样保留, 无任何残留
  [c]  不传新参数 → 与改动前行为一致(站点正常建成, 统计齐全)
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILS = []
N_PHOTOS = 12
SPECIES_LIKE = ("%kingfisher%", "%mallard%", "%gray heron%")


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def make_lib(root: Path):
    """临时库: 12 张小图分 3 个鸟种(夹具同 verify_site_offline)。"""
    from app.db import Library
    import app.media as media
    from PIL import Image
    lib = Library(root)
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',?)", (str(root / "src"), N_PHOTOS))
    bid = lib.conn.execute(
        "SELECT id FROM batches LIMIT 1").fetchone()["id"]
    codes = [lib.conn.execute(
        "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
        (kw,)).fetchone()["code"] for kw in SPECIES_LIKE]
    for i in range(N_PHOTOS):
        p = root / f"p{i:02d}.jpg"
        Image.new("RGB", (64, 48),
                  ((i * 37) % 256, 90 + (i * 5) % 120,
                   40 + (i * 3) % 100)).save(p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 64, 48, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{(i % 28) + 1:02d} 0{1 + i % 8}:00:00"))
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')",
            (pid, codes[i % len(codes)]))
    lib.conn.commit()
    return lib


def tree_snapshot(root: Path) -> dict:
    """目录快照: 相对路径 -> 内容 sha256(判定旧站点是否原样保留)。"""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def build_residue(dest: Path) -> list:
    """dest 旁边 build_site 的临时工作目录残留(.{dest}.build-*)。"""
    return sorted(dest.parent.glob(f".{dest.name}.build-*"))


def main():
    print("[env] 纯逻辑无界面: 未设置 QT_QPA_PLATFORM, 未 import PySide6")
    from app.core.static_site import (SITE_MARKER_NAME, SiteBuildCancelled,
                                      build_site)
    with tempfile.TemporaryDirectory() as td:
        D = Path(td) / "lib"
        D.mkdir()
        out_root = Path(td) / "out"
        out_root.mkdir()
        lib = make_lib(D)
        try:
            # ---- [a] 全程进度: 三阶段 + images 按张数 ----
            print("[a] progress 三阶段与 images 按张数")
            dest_a = out_root / "site_a"
            events: list[tuple[str, int, int]] = []
            res_a = build_site(
                lib, dest_a,
                progress=lambda d, t, s: events.append((s, d, t)))
            stages = {s for s, _d, _t in events}
            check("[a1] collect/images/render 三个 stage 都出现过",
                  {"collect", "images", "render"} <= stages,
                  str(sorted(stages)))
            imgs = [(d, t) for s, d, t in events if s == "images"]
            check("[a2] images done 单调不减",
                  all(imgs[i][0] <= imgs[i + 1][0]
                      for i in range(len(imgs) - 1)), str(imgs))
            check(f"[a3] images 最后一次 done==total=={N_PHOTOS}",
                  bool(imgs) and imgs[-1][0] == imgs[-1][1] == N_PHOTOS,
                  str(imgs[-3:]))
            col = [(d, t) for s, d, t in events if s == "collect"]
            check("[a4] collect 报起止(0 与 total)",
                  bool(col) and col[0][0] == 0
                  and col[-1][0] == col[-1][1], str(col))
            rnd = [(d, t) for s, d, t in events if s == "render"]
            check("[a5] render 报起止(0 与 total)",
                  bool(rnd) and rnd[0][0] == 0
                  and rnd[-1][0] == rnd[-1][1], str(rnd))
            check("[a6] 站点建成(index.html + 站点标记)",
                  (dest_a / "index.html").is_file()
                  and (dest_a / SITE_MARKER_NAME).is_file())

            # ---- [b1] dest 原不存在: 取消后仍不存在 ----
            print("[b1] dest 原不存在: images 中段取消")
            dest_b = out_root / "site_b"
            calls_b = {"n": 0}
            ev_b: list[tuple[str, int, int]] = []

            def cc_b():
                calls_b["n"] += 1          # 仅在 images 循环边界被调用
                return calls_b["n"] > 6    # 第 7 张的循环边界取消

            try:
                build_site(lib, dest_b,
                           progress=lambda d, t, s: ev_b.append((s, d, t)),
                           cancel_check=cc_b)
                check("[b1] 抛 SiteBuildCancelled", False)
            except SiteBuildCancelled:
                check("[b1] 抛 SiteBuildCancelled", True)
            check("[b1] 取消发生在 images 阶段中段(已报若干张)",
                  bool(ev_b) and ev_b[-1][0] == "images"
                  and 0 < ev_b[-1][1] < N_PHOTOS, str(ev_b[-3:]))
            check("[b1] dest 仍不存在(未被半成品替换)", not dest_b.exists())
            check("[b1] dest 旁无 .build- 临时目录残留",
                  build_residue(dest_b) == [],
                  str([p.name for p in build_residue(dest_b)]))

            # ---- [b2] dest 已有旧站点: 取消后原样保留 ----
            print("[b2] dest 已有旧站点: 取消后原样保留")
            dest_c = out_root / "site_c"
            build_site(lib, dest_c)
            snap = tree_snapshot(dest_c)
            calls_c = {"n": 0}

            def cc_c():
                calls_c["n"] += 1
                return calls_c["n"] > 3    # 第 4 张的循环边界取消

            try:
                build_site(lib, dest_c, cancel_check=cc_c)
                check("[b2] 重建取消抛 SiteBuildCancelled", False)
            except SiteBuildCancelled:
                check("[b2] 重建取消抛 SiteBuildCancelled", True)
            check("[b2] 旧站点逐文件哈希不变(原样保留)",
                  tree_snapshot(dest_c) == snap)
            check("[b2] dest 旁无 .build- 临时目录残留",
                  build_residue(dest_c) == [],
                  str([p.name for p in build_residue(dest_c)]))
            check("[b2] 无 .old- 备份残留(未走到目录替换)",
                  not list(dest_c.parent.glob(f".{dest_c.name}.old-*")))

            # ---- [c] 不传新参数: 行为与改动前一致 ----
            print("[c] 不传新参数")
            dest_d = out_root / "site_d"
            res_d = build_site(lib, dest_d)
            # dest 用规范化后的真实路径(临时目录可能是 8.3 短名, 按规范化比)
            check("[c1] 返回统计齐全(12 张/3 种, dest 指向输出目录)",
                  res_d.get("photos") == N_PHOTOS
                  and res_d.get("species") == 3
                  and Path(res_d.get("dest") or "").resolve()
                  == dest_d.resolve(), str(res_d)[:160])
            check("[c2] 站点文件齐(index/标记/gallery.json/sw.js)",
                  (dest_d / "index.html").is_file()
                  and (dest_d / SITE_MARKER_NAME).is_file()
                  and (dest_d / "gallery.json").is_file()
                  and (dest_d / "sw.js").is_file())
            check("[c3] images 档位落盘(256/1920 全量)",
                  (dest_d / "images").is_dir()
                  and len(list((dest_d / "images").glob("*.256.webp")))
                  == N_PHOTOS
                  and len(list((dest_d / "images").glob("*.1920.webp")))
                  == N_PHOTOS)
        finally:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass

    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
