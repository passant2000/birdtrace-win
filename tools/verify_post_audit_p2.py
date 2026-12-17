# -*- coding: utf-8 -*-
"""P2 技术项验证：P2-01 快速指纹强校验、P2-02 批量撤销原子性、
P2-05 静态站前端安全、P2-06 诊断文件统一保护。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def load_b6():
    path = PROJ / "tools" / "verify_b6_priv_001.py"
    spec = importlib.util.spec_from_file_location("_v_b6_priv_p2", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_collision_pair(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    size = 700 * 1024
    head = b"H" * 262144
    tail = b"T" * 262144
    mid_len = size - len(head) - len(tail)
    a = folder / "a.jpg"
    b = folder / "b.jpg"
    a.write_bytes(head + b"A" * mid_len + tail)
    b.write_bytes(head + b"B" * mid_len + tail)
    return a, b


def test_p2_01_fingerprint(base: Path):
    print("\n[1] P2-01 快速指纹局限与二次强校验")
    import app.media as media
    from app.db import Library
    from app.core.importer import import_files, scan_sources
    from app.core.scan import scan_increment
    from app.core.sidecar import build_entries, export_folder, apply_for_imports, read_sidecar_detailed
    a, b = make_collision_pair(base / "collision")
    check(media.file_hash(a) == media.file_hash(b),
          "构造首尾/大小相同但中间内容不同的文件：快速指纹相同")
    check(media.strong_file_hash(a) != media.strong_file_hash(b),
          "完整 SHA-256 二次强校验能区分")
    check(media.files_same_content(a, b) is False, "files_same_content 判定不同")
    check("不是完整文件内容哈希" in (media.file_hash.__doc__ or "")
          or "not" in (media.file_hash.__doc__ or "").lower(),
          "file_hash 文档明确说明非完整内容哈希")
    # 导入两个快速指纹碰撞但内容不同的文件：都入库且身份不同
    root = base / "lib_fp"
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    st = import_files(lib, [a, b], mode="ref")
    check(st["added"] == 2 and not st["failed"],
          f"快速指纹碰撞文件不被误判重复：两个都导入 ({st['added']}/{st['failed']})")
    rows = lib.conn.execute(
        "SELECT id, path, file_hash, strong_hash FROM photos ORDER BY id").fetchall()
    check(rows[0]["file_hash"] == media.file_hash(a)
          and rows[1]["file_hash"] != media.file_hash(b)
          and rows[1]["file_hash"] != rows[0]["file_hash"],
          "碰撞文件获得不同存储键（避免 Sidecar 身份冲突）")
    check(rows[0]["strong_hash"] == media.strong_file_hash(a)
          and rows[1]["strong_hash"] == media.strong_file_hash(b),
          "导入时记录完整内容 SHA-256")
    # scan_increment: 库内已有 A，扫描 B（快速指纹相同但强哈希不同）→ 新文件而不是 moved/dup
    sdir = base / "scan_fp"
    sdir.mkdir(parents=True)
    shutil.copy2(b, sdir / "b.jpg")
    res = scan_increment(lib, sdir)
    names_new = {Path(x["path"]).name for x in res.get("new") or []}
    names_moved = {Path(x["path"]).name for x in res.get("moved") or []}
    check("b.jpg" in names_new and "b.jpg" not in names_moved,
          f"扫描强校验：碰撞文件归为 new 而非误判移动/重复 (new={names_new}, moved={names_moved})")
    # 重要重链：候选 B 与 A 快速指纹同但强哈希不同 → relink_one 拒绝
    lib.conn.execute(
        "UPDATE photos SET path=?, missing=1 WHERE id=?",
        (str(base / "missing" / "a.jpg"), rows[0]["id"]))
    lib.conn.commit()
    qh = media.file_hash(a)
    ok_bad = lib.relink_one(rows[0]["id"], str(b), qh)
    check(ok_bad == 0, "relink 二次强校验失败：不把不同内容文件重链到旧记录")
    rowa = lib.conn.execute("SELECT path, missing FROM photos WHERE id=?",
                            (rows[0]["id"],)).fetchone()
    check(rowa["path"] == str(base / "missing" / "a.jpg") and rowa["missing"] == 1,
          "拒绝后路径/missing 未改变")
    acopy = base / "moved_a.jpg"
    shutil.copy2(a, acopy)
    ok_good = lib.relink_one(rows[0]["id"], str(acopy), qh)
    check(ok_good == 1, "同内容文件可通过强校验重链")
    # 跨机器 Sidecar 回填：强哈希不一致时拒绝回填
    lib2 = Library(base / "lib_fp2")
    lib2.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib2.conn.commit()
    wrong = base / "lib_fp2_src"
    wrong.mkdir()
    shutil.copy2(a, wrong / "a.jpg")
    lib2.add_photo(str(wrong / "a.jpg"), qh, a.stat().st_size,
                   a.stat().st_mtime, 10, 10, 0,
                   strong_hash=media.strong_file_hash(a))
    lib2.conn.commit()
    # 构造 sidecar：key=快速指纹、内容强哈希指向另一文件(模拟碰撞/篡改)
    sc = {"format": "birdtrace-sidecar/1",
          "photos": {qh: {"file": "a.jpg", "rating": 5,
                          "content_sha256": media.strong_file_hash(b),
                          "records": []}}}
    (wrong / ".birdtrace.json").write_text(json.dumps(sc), encoding="utf-8")
    # 回填到 b 文件的新库（快速指纹相同、强哈希不同）
    lib3 = Library(base / "lib_fp3")
    lib3.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib3.conn.commit()
    p3 = base / "lib_fp3_src"
    p3.mkdir()
    shutil.copy2(b, p3 / "a.jpg")
    sc2 = {"format": "birdtrace-sidecar/1",
           "photos": {qh: {"file": "a.jpg", "rating": 5,
                           "content_sha256": media.strong_file_hash(a),
                           "records": []}}}
    (p3 / ".birdtrace.json").write_text(json.dumps(sc2), encoding="utf-8")
    pid3 = lib3.add_photo(str(p3 / "a.jpg"), qh, b.stat().st_size,
                          b.stat().st_mtime, 10, 10, 0,
                          strong_hash=media.strong_file_hash(b))
    lib3.conn.commit()
    r3 = apply_for_imports(lib3, [(pid3, qh, str(p3))])
    check(r3.get("failed") and "content_sha256" in str(r3["failed"][0]["error"]),
          f"跨机器 Sidecar 回填强校验不一致被拒绝 ({r3.get('failed')})")
    check(lib3.conn.execute("SELECT rating FROM photos WHERE id=?",
                            (pid3,)).fetchone()["rating"] == 0,
          "强校验失败时不回填 rating/记录")
    lib.close()
    lib2.close()
    lib3.close()


def test_relink_dirty(base: Path):
    """NA-01: 重链到已移动目录后不得留下不存在的旧目录 dirty（否则退出误报且无法清除）。"""
    print("\n[1b] 重链 dirty：旧目录不存在不标脏 / 旧目录仍存在仍双向标脏")
    from app.db import Library
    import app.media as media
    work = base / "relink_move"
    src = work / "orig"
    src.mkdir(parents=True)
    f = src / "x.jpg"
    f.write_bytes(b"\xff\xd8" + b"R" * 300 + b"\xff\xd9")
    lib = Library(base / "lib_relink_dirty")
    pid = lib.add_photo(str(f), media.file_hash(f), f.stat().st_size,
                        f.stat().st_mtime, 10, 10, 0)
    lib.conn.commit()
    # 模拟导入时 importer 已把旧目录标为 dirty（verify_relink 的真实路径）
    lib._mark_dirty_tx(photo_ids=[pid], commit=True)
    moved = work / "moved"
    shutil.move(str(src), str(moved))
    n = lib.relink_photos(moved)
    dirty = set(lib._sidecar_dirty_load())
    check(n == 1 and str(src) not in dirty and str(moved) in dirty,
          f"旧目录已移动不存在：relink_photos 不标旧目录 dirty，只标新目录 ({dirty})")
    rep = lib.flush_sidecars_detailed()
    check(rep.get("dirty_left") == 0 and not rep.get("errors"),
          f"重链后 flush 清除新目录 dirty，无旧目录不存在残留 ({rep})")
    # 旧目录仍存在（单个文件被移走/重链）：保持双向标脏，兼容 BT-FS-002
    src2 = work / "old_exists"
    dst2 = work / "new_exists"
    src2.mkdir()
    dst2.mkdir()
    f2 = src2 / "y.jpg"
    f2.write_bytes(b"\xff\xd8" + b"S" * 300 + b"\xff\xd9")
    pid2 = lib.add_photo(str(f2), media.file_hash(f2), f2.stat().st_size,
                         f2.stat().st_mtime, 10, 10, 0)
    lib.conn.commit()
    f2.unlink()
    g2 = dst2 / "y.jpg"
    g2.write_bytes(b"\xff\xd8" + b"S" * 300 + b"\xff\xd9")
    ok = lib.relink_one(pid2, str(g2), media.file_hash(g2))
    dirty2 = set(lib._sidecar_dirty_load())
    check(ok == 1 and str(src2) in dirty2 and str(dst2) in dirty2,
          f"旧目录仍存在：relink_one 继续双向标脏 ({dirty2})")
    lib.close()


def test_p2_02_undo(base: Path):
    print("\n[2] P2-02 批量撤销全有或全无 + 故障注入")
    from app.db import Library
    from app.core.mark_undo import MarkUndo
    import app.media as media
    root = base / "lib_undo"
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    pids = []
    for i in range(2):
        p = base / "undo_photos" / f"{i}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\xff\xd8" + bytes([65 + i]) * 200 + b"\xff\xd9")
        pids.append(lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                                  p.stat().st_mtime, 10, 10, bid))
    lib.conn.commit()
    lib.set_rating([pids[0]], 2)
    lib.set_rating([pids[1]], 5)
    lib.conn.execute("UPDATE photos SET pick='keep', pick_note='old0' WHERE id=?",
                     (pids[0],))
    lib.conn.execute("UPDATE photos SET pick='pending', pick_note='old1' WHERE id=?",
                     (pids[1],))
    lib.conn.commit()
    mu = MarkUndo.get(lib)
    # 星级批量撤销中途失败 → 整批回滚（第1张也不能变）
    mu.push_rating(pids, 4)
    lib.set_rating(pids, 4)
    lib.conn.execute(
        "CREATE TRIGGER fail_undo_rating BEFORE UPDATE OF rating ON photos "
        "WHEN OLD.id=%d BEGIN SELECT RAISE(ABORT, 'injected undo rating fail'); END"
        % pids[1])
    lib.conn.commit()
    res = mu.undo()
    check(res and res.get("ok") is False and res.get("failed")
          and len(res["failed"]) == 2,
          f"批量撤销中途失败返回逐条失败明细 ({res})")
    vals = [lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                             (p,)).fetchone()[0] for p in pids]
    check(vals == [4, 4], f"失败时整批回滚：第1张也未部分撤销 ({vals})")
    check(mu.can_undo(), "失败后步骤放回撤销栈可重试")
    lib.conn.execute("DROP TRIGGER fail_undo_rating")
    lib.conn.commit()
    res2 = mu.undo()
    vals2 = [lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                              (p,)).fetchone()[0] for p in pids]
    check(res2.get("ok") is True and vals2 == [2, 5],
          f"移除故障后重试成功还原旧星级 ({vals2})")
    # 标记批量撤销中途失败 → 整批回滚
    mu.push_pick(pids, "reject")
    lib.set_pick(pids, "reject")
    lib.conn.execute(
        "CREATE TRIGGER fail_undo_pick BEFORE UPDATE OF pick ON photos "
        "WHEN OLD.id=%d BEGIN SELECT RAISE(ABORT, 'injected undo pick fail'); END"
        % pids[1])
    lib.conn.commit()
    rp = mu.undo()
    check(rp and rp.get("ok") is False, "标记批量撤销失败返回 ok=False")
    rows = [lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                             (p,)).fetchone() for p in pids]
    check(all((r["pick"] or "") == "reject" for r in rows),
          "标记撤销失败时第1张也保持原样（无部分撤销）")
    lib.conn.execute("DROP TRIGGER fail_undo_pick")
    lib.conn.commit()
    rp2 = mu.undo()
    rows2 = [lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                              (p,)).fetchone() for p in pids]
    check(rp2.get("ok") and [(r["pick"], r["pick_note"]) for r in rows2]
          == [("keep", "old0"), ("pending", "old1")],
          "移除故障后标记+备注整批还原")
    lib.close()


def test_p2_05_frontend(base: Path):
    print("\n[3] P2-05 静态站前端安全审计与恶意字段测试")
    helpers = load_b6()
    from app.core import static_site as ss
    td = base / "p2_site"
    td.mkdir(parents=True)
    src = td / "src"
    src.mkdir()
    img = helpers.make_img(src / "a.jpg", (120, 30, 30))
    h1 = helpers.photo_hash("a")
    lib = helpers.FakeSitelib(td / "lib")
    lib.photo_paths = {h1: str(img)}
    mal_html = '"><img src=x onerror=alert(1)>'
    mal_js = "</script><script>alert(2)</script>"
    lib.data = helpers.make_data([{
        "h": h1, "d": "2026-05-20", "cn": mal_html + "翠鸟",
        "en": mal_js + "Kingfisher", "sci": "<svg onload=alert(3)>"}])
    lib.data["meta"]["site_title"] = "</title><script>alert(4)</script>"
    lib.data["meta"]["creator"] = mal_html
    lib.data["about"] = {
        "bio": "hello " + mal_html,
        "gear": {},
        "copyright": {"creator": mal_html},
    }
    lib.store["site_url"] = "javascript:alert(5)"
    # 恶意作品集 id/名称进入数据/链接
    lib.data["collections"] = [{
        "id": 'c1"><script>alert(6)</script>',
        "name": mal_html + "集",
        "cover": h1,
        "photos": [{"h": h1, "d": "2026-05-20", "cn": "测试鸟",
                    "en": "Test Bird", "code": "testus1"}],
        "first": "2026-05-20", "last": "2026-05-20",
    }]
    lib.data["tags"] = [{
        "name": mal_html + "tag",
        "photos": [{"h": h1, "d": "2026-05-20", "cn": "测试鸟",
                    "en": "Test Bird", "code": "testus1"}],
    }]
    dest = td / "out"
    dest.mkdir()
    ret = ss.build_site(lib, dest)
    # 1) 所有页面不得出现来自字段的原始标签/脚本
    bad_raw = [mal_html, mal_js, "<svg onload=alert(3)>",
               "<script>alert(4)</script>", "<script>alert(6)</script>"]
    leaks = []
    for p in dest.glob("*.html"):
        txt = p.read_text(encoding="utf-8")
        for pat in bad_raw:
            if pat in txt:
                leaks.append((p.name, pat[:24]))
    check(not leaks, f"恶意字段在 HTML 页面中均被转义（无原始标签注入） ({leaks})")
    idx = (dest / "index.html").read_text(encoding="utf-8")
    check("&lt;img" in idx and "&lt;script&gt;" in idx,
          "HTML 转义输出包含转义后的恶意字段")
    check("javascript:" not in (dest / "index.html").read_text(encoding="utf-8"),
          "非法 site_url 协议被拒绝并回落 https")
    # 2) gallery.js 安全嵌入 JSON：不含原始 </script> 且仍可解析
    gjs = (dest / "gallery.js").read_text(encoding="utf-8")
    check("</script" not in gjs.lower(), "gallery.js 不含原始 </script")
    check("\\u003c" in gjs, "gallery.js 中 < 使用 JS 安全转义")
    # 解析 window.G JSON（去掉赋值前后缀）
    g_line = gjs.split("window.G=", 1)[1].split(";\n", 1)[0]
    g_obj = json.loads(g_line)
    check("<" in g_obj["species"][0]["cn"]
          and "</script" in g_obj["species"][0]["en"],
          "JS 转义后解析值仍保留原始文本（功能不丢失）")
    # 3) sitemap 中集合 id 已编码
    sm = (dest / "sitemap.xml").read_text(encoding="utf-8")
    check("<script>" not in sm and "%3Cscript%3E" in sm,
          "sitemap 集合 id 已 URL 编码")
    # 4) 地图 SVG 恶意地区名转义（china_provinces.json 为本地只读夹具、不入库；
    #    CI 干净检出无几何数据时，仍验证服务端 HTML 转义原语并如实标注 SKIP）
    esc_html = ss._e(mal_html)
    check(mal_html not in esc_html and "&lt;img" in esc_html,
          "服务端 HTML 转义原语拒绝原始标签注入")
    if (PROJ / "assets/map/china_provinces.json").is_file():
        svg = ss._map_svg([{"region": "CN-AH", "name": mal_html, "n": 1}], None)
        check(mal_html not in svg and "&lt;img" in svg,
              "地图 SVG 地区名/数量已转义")
    else:
        print("SKIP 地图几何夹具 assets/map/china_provinces.json 不在当前检出，"
              "跳过地图 SVG 元素级断言（服务端转义原语已测）")
    # 5) 前端模板安全点
    appjs = (PROJ / "assets/templates/site/app.js").read_text(encoding="utf-8")
    shell = (PROJ / "assets/templates/site/_shell.html").read_text(encoding="utf-8")
    check("encodeURIComponent(String(h" in appjs
          and "encodeURIComponent(String(c.id" in appjs
          and "encodeURIComponent(String(code" in appjs,
          "app.js 图片/集合/鸟种 URL 上下文使用显式编码")
    check('if(t==="dark"||t==="light")' in shell,
          "内联主题脚本仅接受 dark/light（防 localStorage 属性注入）")
    check("esc(Number(y.photos)" in appjs and "esc(vnum)" in appjs,
          "年度统计/柱状图数值输出使用转义")
    # 6) 语法检查（Node）
    node_bin = shutil.which("node")
    for js in (PROJ / "assets/templates/site/app.js", dest / "app.js",
               dest / "gallery.js"):
        if not node_bin:
            print("SKIP node 不可用，跳过 JS 语法检查: %s" % Path(js).name)
            break
        r = subprocess.run([node_bin, "--check", str(js)],
                           capture_output=True, text=True)
        check(r.returncode == 0, f"node --check {Path(js).name} 通过")
    # 7) 正常字段构建仍成功且无 XSS 回归
    check(ret.get("species") == 1 and (dest / "gallery.html").is_file(),
          "恶意字段夹具构建成功")


def test_p2_06_diag(base: Path):
    print("\n[4] P2-06 诊断文件统一安全写入")
    from app.core.diagnostic_store import (DiagnosticStoreError,
                                           append_json_list,
                                           read_json_list)
    root = base / "p2_diag"
    root.mkdir()
    p = root / "_needs_attention.json"
    check(read_json_list(p)["status"] == "missing", "缺失诊断文件 → missing")
    append_json_list(root, p, {"a": 1})
    append_json_list(root, p, {"a": 2})
    check(read_json_list(p)["status"] == "ok"
          and len(read_json_list(p)["items"]) == 2,
          "合法列表原子追加并保留旧记录")
    bad = "{BAD"
    p.write_text(bad, encoding="utf-8")
    try:
        append_json_list(root, p, {"a": 3})
        check(False, "损坏诊断文件不得被静默覆盖")
    except DiagnosticStoreError:
        check(True, "损坏诊断文件写入抛错")
    check(p.read_text(encoding="utf-8") == bad, "损坏原件保持原样")
    evs = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(bool(evs), "损坏原件另存独立诊断证据")


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_p2_"))
    try:
        test_p2_01_fingerprint(base)
        test_relink_dirty(base)
        test_p2_02_undo(base)
        test_p2_05_frontend(base)
        test_p2_06_diag(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nP2_RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
