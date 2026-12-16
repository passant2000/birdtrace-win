# -*- coding: utf-8 -*-
"""BT-AI-001 验证：增量重识别（reset_recognition pending）保留 manual/rebox 记录。
用法: python tools/verify_b2_ai_001.py [workdir]
"""
import os, shutil, sys, tempfile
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
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b2_ai_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    try:
        lib = Library(base / "lib")
        lib.conn.execute("INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','测试鸟','Test bird')")
        lib.conn.commit()
        def add():
            img = base / ("p%d.jpg" % len(list(base.glob("p*.jpg"))))
            img.write_bytes(b"fakejpg")
            return lib.add_photo(str(img), os.urandom(32).hex(), img.stat().st_size,
                                 img.stat().st_mtime, 100, 100, 0)

        # rebox-only：人工画框记录，未 reviewed/confirmed
        pa = add()
        lib.add_records(pa, [{"species_code": "TSP1", "confidence": 0.9,
                              "source": "rebox"}])
        check(lib._has_human_edit(pa), "rebox 记录被判为人工痕迹")
        r = lib.reset_recognition([pa], scope="pending")
        check(r == [], "reset pending 跳过 rebox-only 照片")
        n = lib.conn.execute("SELECT COUNT(*) FROM records WHERE photo_id=?", (pa,)).fetchone()[0]
        check(n == 1, "rebox-only 记录保留")

        # manual 记录
        pb = add()
        lib.add_records(pb, [{"species_code": "TSP1", "confidence": 1.0,
                              "source": "manual"}])
        check(lib._has_human_edit(pb), "manual 记录被判为人工痕迹")
        r = lib.reset_recognition([pb], scope="pending")
        check(r == [], "reset pending 跳过 manual 照片")
        n = lib.conn.execute("SELECT COUNT(*) FROM records WHERE photo_id=?", (pb,)).fetchone()[0]
        check(n == 1, "manual 记录保留")

        # 普通 AI 记录仍可重置
        pc = add()
        lib.add_records(pc, [{"species_code": "TSP1", "confidence": 0.8,
                              "source": "detect"}])
        r = lib.reset_recognition([pc], scope="pending")
        check(r == [pc], "普通 detect 记录仍可增量重置")
        n = lib.conn.execute("SELECT COUNT(*) FROM records WHERE photo_id=?", (pc,)).fetchone()[0]
        check(n == 0, "普通 detect 记录已清除")
        lib.conn.close()
    finally:
        pass
    print("AI_001 SUMMARY: %d failed" % len(FAILED))
    print("AI_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
