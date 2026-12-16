# -*- coding: utf-8 -*-
"""BT-FS-005 / 拍板 6.3 验证：增量扫描覆盖视频与同名配对 RAW，孤立纯 RAW 永不纳入；
导入扫描/导入入口也不再把纯 RAW 自动入库。"""
import hashlib, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library
from app.core.scan import scan_increment
from app.core.importer import scan_sources, import_files

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_fs5_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    root = base / "scan"; root.mkdir(parents=True)
    (root / "a.jpg").write_bytes(b"ajpg")
    (root / "a.dng").write_bytes(b"araw")
    (root / "orphan.arw").write_bytes(b"orphanraw")
    (root / "v.mp4").write_bytes(b"video")
    lib = Library(base / "lib")
    # 库内已有同名 JPG 的 RAW 配对候选
    ex = base / "other"; ex.mkdir()
    old_j = ex / "existing.jpg"; old_j.write_bytes(b"exjpg")
    lib.add_photo(str(old_j), hashlib.sha256(b"exjpg").hexdigest(), 5,
                  old_j.stat().st_mtime, 10, 10, 0)
    (ex / "existing.dng").write_bytes(b"exraw")
    res = scan_increment(lib, root)
    paths = {Path(e["path"]).name: e for e in res["new"]}
    check("a.jpg" in paths and "a.dng" in paths and "v.mp4" in paths,
          "扫描新候选含成品图、同名配对 RAW、视频")
    check("orphan.arw" not in paths, "孤立纯 RAW 永不进入扫描候选")
    check(paths.get("a.dng", {}).get("kind") == "raw_pair"
          and paths.get("v.mp4", {}).get("kind") == "video",
          "新候选带角色标记 raw_pair/video")
    res2 = scan_increment(lib, ex)
    names2 = {Path(e["path"]).name for e in res2["new"]}
    check("existing.dng" in names2, "与库内已有 JPG 同名的 RAW 进入配对候选")
    # scan_sources 排除孤立纯 RAW
    srcs = scan_sources([root])
    names3 = {p.name for p in srcs}
    check("orphan.arw" not in names3 and "a.dng" in names3 and "v.mp4" in names3,
          "scan_sources 排除孤立纯 RAW，保留配对 RAW/视频")
    # import_files 直接传纯 RAW 也不入库，进入 pure_raw_skipped
    stats = import_files(lib, [root / "orphan.arw"], mode="ref")
    check(stats["added"] == 0 and len(stats["pure_raw_skipped"]) == 1,
          "import_files 跳过纯 RAW 并记入 pure_raw_skipped")
    lib.conn.close()
    print("FS_005 SUMMARY: %d failed" % len(FAILED))
    print("FS_005 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
