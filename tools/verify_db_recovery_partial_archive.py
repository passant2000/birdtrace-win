# -*- coding: utf-8 -*-
"""H: DB/WAL/SHM 部分存档状态的恢复（V12 §九 测试 H；§3.8.4-D G3/G4/G6/G7/G8）。

三组「存档做了一半」布局：(a) 只存档 DB；(b) DB+WAL 已存档；(c) 三件已存档、备份未复制。
断言：不进入新库初始化；原始文件一个不丢；不覆盖任何文件；继续直到 completed；
      -wal/-shm 没有被当作「孤立文件」删除。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, S, R, StubUI, base_marker,  # noqa: E402
                                  make_backup, make_baseline, make_original_group,
                                  mkroot, new_rid, place_archives, run_recover)


def _setup(root):
    rid = new_rid("h")
    orig = make_original_group(root)
    bp, brec = make_backup(root)
    fk = make_baseline(root, rid, bp, brec)
    return rid, orig, bp, brec, fk


def _snap_contents(root):
    """目录下所有文件 (name, sha256) 快照（用于「不丢/不覆盖」比对）。"""
    root = root
    out = {}
    for p in root.rglob("*"):
        if p.is_file():
            rel = str(p.relative_to(root))
            if rel in (".db_recovery.json", ".birdtrace.lock"):
                continue
            out[rel] = S.sha256_file(p) if p.stat().st_size else "empty"
    return out


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_h")
    os.makedirs(base, exist_ok=True)
    c = Checker("H")

    cases = [
        ("a_only_db_archived__G3_G4", "archiving_db",
         lambda root, rid: os.rename(S.lib_paths(root)["db"],
                                    S.archive_paths(root, rid)["db"])),
        ("b_db_wal_archived__G6_G7", "archiving_shm",
         lambda root, rid: place_archives(root, rid, ("db", "wal"))),
        ("c_all_archived_no_copy__G8", "archived",
         lambda root, rid: place_archives(root, rid, ("db", "wal", "shm"))),
    ]
    for label, stage, build in cases:
        root = mkroot(base, "h_" + label)
        rid, orig, bp, brec, fk = _setup(root)
        build(root, rid)
        R.write_marker_new(root, base_marker(root, rid, orig, brec, stage,
                                             fk_baseline=fk))
        before = _snap_contents(root)
        # 原始文件的内容（原名或存档名）都必须仍在
        oc = run_recover(root, ui=StubUI())
        after = _snap_contents(root)
        P = S.lib_paths(root)
        A = S.archive_paths(root, rid)
        c.check("%s: outcome completed" % label,
                oc.status == "completed", "%s/%s" % (oc.status, oc.reason))
        c.check("%s: new library == backup (sha)" % label,
                S.sha256_file(P["db"]) == brec["sha256"])
        c.check("%s: quick_check ok" % label, R._quick_check(P["db"]) == "ok")
        c.check("%s: T0 marker honour (new db is backup, not empty new lib)" % label,
                os.path.getsize(P["db"]) == brec["size"])
        # 原始 DB/WAL/SHM 内容一个不丢（原名或存档名）
        for part in ("db", "wal", "shm"):
            want = orig[part]["sha256"]
            c.check("%s: original %s content preserved (archive)" % (label, part),
                    S.sha256_file(A[part]) == want)
        # 没被当作孤立文件删除：-wal/-shm 存档都在
        c.check("%s: -wal/-shm archived not deleted" % label,
                A["wal"].exists() and A["shm"].exists())
        # 不覆盖任何文件：原快照里的内容（除改名外）都还在
        before_files = set(before) | {"catalog.db", "catalog.db-wal", "catalog.db-shm"}
        # 逐内容检查：before 中每个非空 sha 都仍出现在 after 的某些文件里
        after_shas = {v for v in after.values() if v != "empty"}
        missing = [n for n, h in before.items()
                   if h not in ("empty",) and h not in after_shas
                   and n not in ("", )]
        c.check("%s: no original content lost (no overwrite/delete)" % label,
                not missing, "missing=%s" % missing[:3])
        c.check("%s: backup untouched" % label,
                S.sha256_file(bp) == brec["sha256"])
        c.check("%s: marker deleted after completion" % label,
                not P["marker"].exists())

    # 额外：G3 形态（DB 已存档、WAL 未存档）下 W 仍是原名，重启继续存档
    root = mkroot(base, "h_a2")
    rid, orig, bp, brec, fk = _setup(root)
    os.rename(S.lib_paths(root)["db"], S.archive_paths(root, rid)["db"])
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "archiving_db",
                                         fk_baseline=fk))
    oc = run_recover(root, ui=StubUI())
    P = S.lib_paths(root)
    c.check("G3 layout: completed and WAL/SHM both archived",
            oc.status == "completed"
            and S.archive_paths(root, rid)["wal"].exists()
            and S.archive_paths(root, rid)["shm"].exists())
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
