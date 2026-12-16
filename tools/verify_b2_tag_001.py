# -*- coding: utf-8 -*-
"""BT-TAG-001 验证：删除标签后标记关联照片 Sidecar 脏并 flush 掉旧标签。"""
import json, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from PIL import Image
from app.db import Library
from app.core import sidecar
import app.media as media

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b2_tag_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    folder = base / "photos"; folder.mkdir()
    p = folder / "a.jpg"
    Image.new("RGB", (32, 24), (90, 120, 150)).save(p, "JPEG")
    lib = Library(base / "lib")
    fh = media.file_hash(p)
    pid = lib.add_photo(str(p), fh, p.stat().st_size, p.stat().st_mtime, 32, 24, 0)
    tid = lib.tag_create("旧标签")
    lib.photo_tags_set(pid, ["旧标签"])
    lib.flush_sidecars()
    sc = folder / ".birdtrace.json"
    check(sc.is_file(), "初始 sidecar 已写出")
    doc = json.loads(sc.read_text(encoding="utf-8"))
    check("旧标签" in (doc["photos"].get(fh, {}).get("tags") or []),
          "初始 sidecar 含旧标签")
    lib.tag_delete(tid)
    sc_dirty = lib.sidecar_dirty_count() if hasattr(lib, "sidecar_dirty_count") else len(getattr(lib, "_sc_dirty", set()))
    check(sc_dirty >= 1, "删除标签后关联目录被标脏 (dirty=%d)" % sc_dirty)
    lib.flush_sidecars()
    doc2 = json.loads(sc.read_text(encoding="utf-8"))
    tags2 = doc2["photos"].get(fh, {}).get("tags") or []
    check("旧标签" not in tags2, "flush 后 sidecar 不再含旧标签")
    check(sidecar.read_sidecar(folder).get(fh, {}).get("tags") in (None, []),
          "其他库读取 sidecar 不再回填旧标签")
    lib.conn.close()
    print("TAG_001 SUMMARY: %d failed" % len(FAILED))
    print("TAG_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
