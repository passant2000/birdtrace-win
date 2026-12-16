# -*- coding: utf-8 -*-
"""BT-SHARE-001 验证：分享卡默认署名优先级（照片级>库级>EXIF Artist；明确清空不回退）。"""
import json, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b2_share_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    lib = Library(base / "lib")
    img = base / "a.jpg"
    img.write_bytes(b"fakejpg")
    pid = lib.add_photo(str(img), "cd" * 32, img.stat().st_size,
                        img.stat().st_mtime, 10, 10, 0)
    lib.conn.execute(
        "INSERT OR REPLACE INTO exif(photo_id, artist) VALUES(?,?)",
        (pid, "EXIF Artist"))
    lib.conn.commit()
    from app.core.share_meta import default_photographer
    src = (PROJ / "app" / "ui" / "share_dialog.py").read_text(encoding="utf-8")
    check("default_photographer(" in src and "_build_info" in src,
          "ShareDialog._build_info 调用统一署名函数")
    photo = lib.photo_detail(pid)[0]
    check(default_photographer(lib, pid, photo) == "EXIF Artist",
          "无覆盖/无库默认 → 回落 EXIF Artist")
    lib.set_setting("copyright_defaults", json.dumps({"creator": "库默认"}, ensure_ascii=False))
    photo = lib.photo_detail(pid)[0]
    check(default_photographer(lib, pid, photo) == "库默认",
          "库级默认优先于 EXIF Artist")
    lib.set_photo_copyright(pid, {"creator": "照片覆盖"})
    photo = lib.photo_detail(pid)[0]
    check(default_photographer(lib, pid, photo) == "照片覆盖",
          "照片级覆盖优先于库级默认")
    lib.set_photo_copyright(pid, {"creator": None})
    photo = lib.photo_detail(pid)[0]
    check(default_photographer(lib, pid, photo) == "",
          "照片级明确清空不回退 EXIF Artist/库默认")
    # 无 photo 参数时从 DB 读取同样正确
    check(default_photographer(lib, pid) == "",
          "无 photo 参数时同样识别明确清空")
    lib.set_photo_copyright(pid, {})
    photo = lib.photo_detail(pid)[0]
    check(default_photographer(lib, pid, photo) == "库默认",
          "清空覆盖后回落到库级默认")
    lib.conn.close()
    print("SHARE_001 SUMMARY: %d failed" % len(FAILED))
    print("SHARE_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
