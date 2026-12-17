# -*- coding: utf-8 -*-
"""BT-DB-007 验证：Sidecar dirty 持久化、同事务随业务提交/回滚、重启保留、
flush 成功才清、写失败保留；并审计 db.py 调用点已迁移到 _mark_dirty_tx。"""
import ast, json, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

EXPECTED_DB_FUNCS = {
    'add_records', 'mark_no_bird', 'mark_not_bird', 'reset_recognition',
    'tag_delete', 'photo_tags_set', 'set_photo_copyright', 'set_confirmed',
    'set_species_batch', 'set_rating', 'set_pick', 'quarantine_move',
    'quarantine_restore', 'set_main_record', 'append_record', 'remove_record',
    'update_record_box', 'replace_record', 'add_manual_record', 'update_spot',
    'delete_spot', 'set_photo_spot', 'set_photos_spot', 'relink_photos',
    'set_aesthetic', 'relink_one',
}

def audit_source():
    src = (PROJ / "app" / "db.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    found_tx = set()
    found_touch_calls = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                    if sub.func.attr == "_mark_dirty_tx":
                        found_tx.add(node.name)
                    elif sub.func.attr == "_sidecar_touch":
                        found_touch_calls.append(node.name)
    # P1-08: quarantine_move/restore 已迁移到 app/core/quarantine_ops.py 的
    # 事务提交函数（_commit_move_db/_commit_restore_db），静态审计需跟踪委派模块。
    missing = set(EXPECTED_DB_FUNCS) - found_tx
    delegated = {"quarantine_move", "quarantine_restore"}
    qops = (PROJ / "app" / "core" / "quarantine_ops.py")
    if qops.is_file():
        qsrc = qops.read_text(encoding="utf-8")
        qtree = ast.parse(qsrc)
        qfound = set()
        for node in ast.walk(qtree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "_mark_dirty_tx"):
                        qfound.add(node.name)
        if {"_commit_move_db", "_commit_restore_db"} <= qfound and                 all(("from .core.quarantine_ops import" in src
                     or "core.quarantine_ops" in src) for _ in [0]):
            # 确认 db.py 两个入口确为委派
            if "def quarantine_move" in src and "def quarantine_restore" in src:
                missing -= delegated
    check(not missing, "db.py 全部调用点函数已调用 _mark_dirty_tx (missing=%s)" % sorted(missing))
    # 兼容壳自身除外，不应再有函数调用旧 _sidecar_touch
    check(not [n for n in found_touch_calls if n != "_sidecar_touch"],
          "db.py 无内部旧 _sidecar_touch 调用 (got %s)" % found_touch_calls)
    for rel in ("app/core/exporter.py", "app/core/importer.py", "app/ui/timeline/actions.py"):
        t = (PROJ / rel).read_text(encoding="utf-8")
        check("_sidecar_touch(" not in t and "_mark_dirty_tx(" in t,
              "%s 使用持久 dirty 事务标记" % rel)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_db7_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    folder = base / "photos"; folder.mkdir(parents=True)
    img = folder / "a.jpg"; img.write_bytes(b"fakeimg")
    lib = Library(base / "lib")
    pid = lib.add_photo(str(img), "ef" * 32, img.stat().st_size,
                        img.stat().st_mtime, 10, 10, 0)
    lib.conn.execute("INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP7','测试','Test')")
    lib.conn.commit()

    # set_rating 写入持久脏集合
    lib.set_rating([pid], 3)
    raw = lib.get_setting("sidecar_dirty_json", "")
    dirs = json.loads(raw) if raw else []
    check(str(folder) in dirs, "set_rating 后 dirty 持久化到 settings.sidecar_dirty_json")
    # 重启后仍 dirty
    lib.close()
    lib2 = Library(base / "lib")
    check(lib2.sidecar_dirty_count() >= 1, "重启后 dirty 仍保留")
    n = lib2.flush_sidecars()
    check(n == 1 and lib2.sidecar_dirty_count() == 0, "flush 成功后清 dirty")
    check((folder / ".birdtrace.json").is_file(), "flush 写出 sidecar 文件")

    # 写失败保留 dirty（目录不存在导出失败）
    missing = base / "missing_dir"
    lib2._mark_dirty_tx(paths=[str(missing / "x.jpg")], commit=True)
    d1 = lib2.sidecar_dirty_count()
    n2 = lib2.flush_sidecars()
    check(n2 == 0 and lib2.sidecar_dirty_count() == d1 and d1 >= 1,
          "Sidecar 写失败保留 dirty（不丢标记）")
    # 清理失败项便于后续
    lib2._sidecar_dirty_save([str(folder)]); lib2.conn.commit()

    # 业务事务回滚 → dirty 标记同回滚
    before = set(lib2._sidecar_dirty_load())
    lib2.conn.commit()
    lib2.conn.execute("BEGIN")
    lib2._mark_dirty_tx(paths=[str(base / "rollback_dir" / "r.jpg")], commit=False)
    lib2.conn.rollback()
    after = set(lib2._sidecar_dirty_load())
    check(after == before, "业务事务回滚时 dirty 标记同回滚")

    # 代表性调用点：全部应写入持久集合（不依赖内存集合）
    ops = [
        ("set_pick", lambda: lib2.set_pick([pid], "keep")),
        ("set_confirmed", lambda: lib2.set_confirmed(
            lib2.conn.execute("INSERT INTO records(photo_id,species_code,rank,confidence,source) "
                              "VALUES(?, 'TSP7', 1, 0.9, 'detect')", (pid,)).lastrowid, "TSP7")),
        ("photo_tags_set", lambda: lib2.photo_tags_set(pid, ["标签X"])),
        ("set_photo_copyright", lambda: lib2.set_photo_copyright(pid, {"creator": "C"})),
        ("set_photo_spot", lambda: (lib2.create_spot("点X", 30.0, 120.0),
                                    lib2.set_photo_spot(pid, 1))),
        ("add_manual_record", lambda: lib2.add_manual_record(pid, "TSP7")),
    ]
    for name, fn in ops:
        lib2._sidecar_dirty_save([]); lib2.conn.commit()
        fn()
        check(lib2.sidecar_dirty_count() >= 1, "%s 后持久 dirty 生效" % name)
    audit_source()
    lib2.conn.close()
    print("DB_007 SUMMARY: %d failed" % len(FAILED))
    print("DB_007 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
