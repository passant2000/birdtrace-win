# -*- coding: utf-8 -*-
"""0.8-⑦ 年度十八图去重验证(每鸟种一张优先)。

合成图库验证:
  [1] 鸟种≥18: 十八图全为不同鸟种(全局美学Top18)。
  [2] 鸟种<18: 第2张补位——与该种第1张同构图(汉距0)不补; 构图不同且
      高于已选中位数才补; ≤中位数停补。
  [2b] 连拍组门(2026-12-14用户: 连拍都给了五星会重复): 与该种已选照片
      同一连拍组(group_id相同)的帧不补——同组拷贝(汉距0)不补, 同组但
      构图不同(汉距≥12, 汉距门拦不住)也由组门拦下; 无异组备选时该种
      少出一张, 绝不出近重复。
  [3] 返回按美学降序; 每种≤2张不变。

用法: .venv/Scripts/python.exe tools/verify_best18.py  (离线, 合成图)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data/best18_check"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_img(path: Path, kind: str):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240))
    d = ImageDraw.Draw(im)
    if kind == "stripes":     # 竖条纹(16px)
        for x in range(0, 320, 32):
            d.rectangle([x, 0, x + 15, 239], fill=(220, 220, 220))
    elif kind == "checker":   # 棋盘(行间相位交替, 与条纹汉距大)
        for y in range(0, 240, 20):
            for x in range(0, 320, 20):
                c = 255 if (x // 20 + y // 20) % 2 else 30
                d.rectangle([x, y, x + 19, y + 19], fill=(c, c, c))
    elif kind == "hgrad":     # 水平渐变(dHash近全0, 与条纹汉距≈32)
        for x in range(320):
            d.line([(x, 0), (x, 240)], fill=(x * 255 // 320,) * 3)
    im.save(path, "JPEG")


def main():
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    if (PROJ / "data/best18_check2").exists():
        shutil.rmtree(PROJ / "data/best18_check2")
    if (PROJ / "data/best18_check3").exists():
        shutil.rmtree(PROJ / "data/best18_check3")
    LIB_DIR.mkdir(parents=True)

    from app.db import Library
    lib = Library(LIB_DIR)
    lib.fill_species()

    def add(code: str, kind: str, aest: float, name: str) -> int:
        p = LIB_DIR / f"{name}.jpg"
        make_img(p, kind)
        import app.media as media
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, 0)
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        lib.set_aesthetic(pid, aest)
        return pid

    # 挑18个真实鸟种码
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 25").fetchall()]
    assert len(codes) >= 20

    print("\n[1] 鸟种≥18: 全局美学Top18且各种一张")
    for i, c in enumerate(codes[:20]):
        add(c, "hgrad", 0.50 + (20 - i) * 0.01, f"a{i:02d}")
    best = lib.best_of_year("2026")
    check(len(best) == 18, f"选满18张 (实际{len(best)})")
    check(len({b['eff_code'] for b in best}) == 18, "18张=18个不同鸟种")
    s = [b["aesthetic"] for b in best]
    check(s == sorted(s, reverse=True), "按评分降序")

    print("\n[2] 鸟种<18: 第2张补位条件")
    # 独立库: 4种。每种的美学Top=其"第1张"; 第2张候选按构图/中位数检验。
    lib2 = Library(PROJ / "data/best18_check2")
    lib2.fill_species()
    L2 = PROJ / "data/best18_check2"
    a1 = add_(lib2, L2, codes[0], "stripes", 0.95, "A1")     # 种A的Top
    add_same_content(lib2, L2, a1, codes[0], 0.93, "A2")   # 同构图高分
    b1 = add_(lib2, L2, codes[1], "stripes", 0.88, "B1")     # 种B的Top
    b2 = add_(lib2, L2, codes[1], "checker", 0.86, "B2")     # 异构图
    c1 = add_(lib2, L2, codes[2], "stripes", 0.76, "C1")     # 种C的Top
    add_(lib2, L2, codes[2], "checker", 0.74, "C2")        # 异构图低分
    d1 = add_(lib2, L2, codes[3], "stripes", 0.66, "D1")     # 种D的Top
    add_(lib2, L2, codes[3], "hgrad", 0.50, "D2")          # 异构图更低
    best2 = lib2.best_of_year("2026")
    ids = [b["photo_id"] for b in best2]
    # pass1: A1 .95, B1 .88, C1 .76, D1 .66 (median .82)
    # → A2 .93 同构图跳过 → B2 .86 > .82 且异构图补入
    #   (picked median→.86) → C2 .74 ≤ .86 停
    check(len(best2) == 5, f"补位后共5张 (实际{len(best2)}: {ids})")
    check(all(i in ids for i in (a1, b1, c1, d1)), "各种Top(第1张)全在")
    check(b2 in ids, "B2(异构图0.86>中位0.82)补入")
    check(sum(1 for i in ids
              if lib2.conn.execute(
                  "SELECT eff_code FROM v_records WHERE photo_id=?",
                  (i,)).fetchone()["eff_code"] == codes[0]) == 1,
          "A2同构图高分未补入(去重生效)")
    check(sum(1 for i in ids
              if lib2.conn.execute(
                  "SELECT eff_code FROM v_records WHERE photo_id=?",
                  (i,)).fetchone()["eff_code"] == codes[2]) == 1,
          "C2(0.74≤中位0.86)未补入")
    s2 = [b["aesthetic"] for b in best2]
    check(s2 == sorted(s2, reverse=True), "返回按评分降序")
    per: dict[str, int] = {}
    for b in best2:
        per[b["eff_code"]] = per.get(b["eff_code"], 0) + 1
    check(max(per.values()) <= 2, "每种≤2张")

    print("\n[2b] 连拍组门: 与该种已选照片同组(group_id相同)的帧不补")
    # 独立库: 两个鸟种, 各自的候选帧挂同一连拍组(gE/gF), 全部5★:
    #  种E: 榜首两张=同组拷贝(E2榜首, E1同内容→汉距0), E3异组异构图
    #  种F: F1(条纹)与F2(棋盘)同组但构图不同(汉距≥12)——汉距门放行,
    #       只有组门能拦; 验证"同组帧绝不出第二张"
    lib3 = Library(PROJ / "data/best18_check3")
    lib3.fill_species()
    L3 = PROJ / "data/best18_check3"
    f1 = add_(lib3, L3, codes[5], "stripes", 0.96, "F1")   # 种F榜首
    lib3.conn.execute(
        "UPDATE photos SET rating=5, group_id='gF' WHERE id=?", (f1,))
    e2 = add_(lib3, L3, codes[4], "stripes", 0.95, "E2")   # 种E榜首
    lib3.conn.execute(
        "UPDATE photos SET rating=5, group_id='gE' WHERE id=?", (e2,))
    e1 = add_same_content(lib3, L3, e2, codes[4], 0.94, "E1")  # 同组拷贝
    lib3.conn.execute(
        "UPDATE photos SET rating=5, group_id='gE' WHERE id=?", (e1,))
    e3 = add_(lib3, L3, codes[4], "checker", 0.93, "E3")   # 异组异构图
    lib3.conn.execute("UPDATE photos SET rating=5 WHERE id=?", (e3,))
    f2 = add_(lib3, L3, codes[5], "checker", 0.92, "F2")   # 同组异构图
    lib3.conn.execute(
        "UPDATE photos SET rating=5, group_id='gF' WHERE id=?", (f2,))
    lib3.conn.commit()
    from app.core.phash import hamming as _ham
    check(_ham(lib3.phash_of(e1), lib3.phash_of(e2)) == 0,
          "夹具: E1与E2同内容(汉距0)")
    d_f = _ham(lib3.phash_of(f2), lib3.phash_of(f1))
    check(d_f is not None and d_f >= 12,
          f"夹具: F2与F1构图不同(汉距{d_f}≥12, 汉距门拦不住)")
    best3 = lib3.best_of_year("2026")
    ids3 = [b["photo_id"] for b in best3]
    # pass1: F1(.96,种F) E2(.95,种E) → median .955
    # 第二遍: E1(.94, 5★豁免中位门)与E2同组→组门跳过(汉距0同样过不了);
    #         E3(.93, 5★)异组且与E2汉距≥12 → 补入; F2(.92, 5★)与F1同组
    #         →组门跳过(旧口径汉距≥12会补出近重复的连拍帧)
    check(e1 not in ids3, "E1(同组拷贝, 汉距0)不补入")
    check(e3 in ids3, "E3(组外异构图)正常补入")
    check(f2 not in ids3,
          "F2(同组但汉距≥12)被组门拦下——连拍帧不再以『构图不同』混入")
    check(ids3 == [f1, e2, e3], f"顺序=美学降序 ({ids3})")
    n_e = sum(1 for b in best3 if b["eff_code"] == codes[4])
    n_f = sum(1 for b in best3 if b["eff_code"] == codes[5])
    check(n_e == 2, f"种E=榜首+异组异构图两张 ({n_e})")
    check(n_f == 1 and f1 in ids3,
          "种F无异组备选 → 只出同组最前一张(宁少出不出近重复)")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def add_(lib, libdir: Path, code: str, kind: str, aest: float, name: str) -> int:
    p = libdir / f"{name}.jpg"
    make_img(p, kind)
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, 0)
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    lib.set_aesthetic(pid, aest)
    return pid


def add_same_content(lib, libdir: Path, src_pid: int, code: str,
                     aest: float, name: str) -> int:
    """与src同文件内容(拷贝)→同file_hash、同构图(汉距0), 不同path。"""
    src = Path(lib.conn.execute("SELECT path FROM photos WHERE id=?",
                                (src_pid,)).fetchone()["path"])
    p = libdir / f"{name}.jpg"
    shutil.copyfile(src, p)
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, 0)
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    lib.set_aesthetic(pid, aest)
    return pid


if __name__ == "__main__":
    main()
