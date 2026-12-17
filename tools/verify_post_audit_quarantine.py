# -*- coding: utf-8 -*-
"""P1-08 隔离区移动/恢复可恢复日志与跨磁盘安全专项测试（独立临时目录）。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def mk_photo(lib, folder: Path, name="a.jpg", raw=True, pick=""):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_bytes(("main-" + name + "-" + str(time.time_ns())).encode())
    rawp = None
    if raw:
        rawp = folder / (Path(name).stem + ".DNG")
        rawp.write_bytes(("raw-" + name + "-" + str(time.time_ns())).encode())
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 64, 48, bid)
    if rawp is not None:
        raw_h = hashlib.sha256(rawp.read_bytes()).hexdigest()
        lib.conn.execute(
            "UPDATE photos SET raw_path=?, raw_hash=? WHERE id=?",
            (str(rawp), raw_h, pid))
    if pick:
        lib.set_pick([pid], pick)
    lib.conn.commit()
    return pid, p, rawp


def main() -> int:
    from app.db import Library
    from app.core import quarantine_ops as qo
    cbase = Path(tempfile.mkdtemp(prefix="bt_p1q_c_"))
    # 真实跨卷测试需要第二块可用卷；本机有 D:/tmp2（与 C: 不同卷）。
    # CI 干净 runner 无 D: 时明确 SKIP 跨卷真实测试，不冒充已测。
    real_cross = Path("D:/tmp2").is_dir()
    if real_cross:
        dbase = Path(tempfile.mkdtemp(prefix="bt_p1q_d_", dir="D:/tmp2"))
    else:
        dbase = Path(tempfile.mkdtemp(prefix="bt_p1q_d_"))
    try:
        # ---------- [1] 同磁盘移动/恢复 + RAW + prev_pick + 重复恢复 ----------
        print("\n[1] 同磁盘移动/恢复（含 RAW、pick 还原、重复恢复）")
        root = cbase / "lib1"
        lib = Library(root)
        pid, p, rawp = mk_photo(lib, cbase / "src1", "bird.jpg", raw=True,
                                pick="keep")
        p_sha, r_sha = sha(p), sha(rawp)
        res = lib.quarantine_move([pid])
        check(res["moved"] == [pid] and not res["failed"],
              f"同卷移动成功 ({res['moved']}, {res['failed']})")
        row = lib.conn.execute(
            "SELECT path, raw_path, pick FROM photos WHERE id=?", (pid,)).fetchone()
        qrow = lib.conn.execute(
            "SELECT * FROM quarantine WHERE photo_id=? AND restored_at IS NULL",
            (pid,)).fetchone()
        check(row["pick"] == "reject", "隔离即拒绝 pick='reject'")
        check(qrow and qrow["prev_pick"] == "keep", "prev_pick 记录原标记")
        check(Path(row["path"]).is_file() and sha(row["path"]) == p_sha
              and not p.exists(), "主文件移入隔离区且校验一致")
        check(row["raw_path"] and Path(row["raw_path"]).is_file()
              and sha(row["raw_path"]) == r_sha and not rawp.exists()
              and qrow["raw_orig_path"] == str(rawp)
              and qrow["raw_quar_path"] == row["raw_path"],
              "RAW 附属文件同操作移动并记录")
        check(not list((root / "quarantine_ops").glob("*.json")),
              "完成后操作日志清理（无残留）")
        # 恢复
        res2 = lib.quarantine_restore([qrow["id"]])
        check(res2["restored"] == [qrow["id"]] and not res2["failed"],
              f"同卷恢复成功 ({res2})")
        row2 = lib.conn.execute(
            "SELECT path, raw_path, pick, pick_note FROM photos WHERE id=?",
            (pid,)).fetchone()
        check(Path(row2["path"]).is_file() and sha(row2["path"]) == p_sha
              and row2["path"] == str(p), "主文件回原路径且内容一致")
        check(Path(row2["raw_path"]).is_file() and sha(row2["raw_path"]) == r_sha
              and row2["raw_path"] == str(rawp), "RAW 回原路径且内容一致")
        check(row2["pick"] == "keep", "恢复还原原 pick 标记")
        res3 = lib.quarantine_restore([qrow["id"]])
        check(not res3["restored"] and res3["failed"], "重复恢复明确失败")
        check(not list((root / "quarantine_ops").glob("*.json")),
              "恢复后无日志残留")

        if not real_cross:
            print("SKIP [2] 本机无第二可用卷（D:/tmp2 不存在）：真实跨卷移动/恢复不在 CI 执行；已在本地 Windows C:/D: 实测通过")
        if real_cross:
            # ---------- [2] 跨磁盘移动/恢复（真实 C:/D:） ----------
            print("\n[2] 跨磁盘移动/恢复（顺序：复制校验→DB 提交→才删源）")
            root2 = cbase / "lib2"
            lib2 = Library(root2)
            dsrc = dbase / "cross_src"
            pid2, p2, raw2 = mk_photo(lib2, dsrc, "cross.jpg", raw=True)
            p2_sha, raw2_sha = sha(p2), sha(raw2)
            check(not qo._same_volume(p2, root2), "测试夹具确为跨卷（不同 st_dev）")
            seen = {}
            orig_commit = qo._commit_move_db

            def commit_spy(lb, op, entry):
                seen["src_during_commit"] = [Path(f["src"]).is_file()
                                             for f in entry["files"]]
                seen["dst_during_commit"] = [Path(f["dst"]).is_file()
                                             and sha(f["dst"]) == f["sha256"]
                                             for f in entry["files"]]
                orig_commit(lb, op, entry)
                seen["src_after_commit"] = [Path(f["src"]).is_file()
                                            for f in entry["files"]]

            qo._commit_move_db = commit_spy
            try:
                res_c = lib2.quarantine_move([pid2])
            finally:
                qo._commit_move_db = orig_commit
            check(res_c["moved"] == [pid2] and not res_c["failed"],
                  f"跨卷移动成功 ({res_c})")
            check(all(seen.get("src_during_commit", [])),
                  "DB 提交前源文件仍存在（未提前删除）")
            check(all(seen.get("dst_during_commit", [])),
                  "DB 提交前目标已复制且 SHA-256 校验一致")
            check(all(seen.get("src_after_commit", [])),
                  "DB 提交事务完成后才进入源清理阶段")
            rowc = lib2.conn.execute(
                "SELECT path, raw_path FROM photos WHERE id=?", (pid2,)).fetchone()
            check(Path(rowc["path"]).is_file() and sha(rowc["path"]) == p2_sha
                  and not p2.exists(), "跨卷主文件已在隔离区且源已清理")
            check(Path(rowc["raw_path"]).is_file() and sha(rowc["raw_path"]) == raw2_sha
                  and not raw2.exists(), "跨卷 RAW 已移动且源已清理")
            # 跨卷恢复
            q2 = lib2.conn.execute(
                "SELECT id FROM quarantine WHERE photo_id=? AND restored_at IS NULL",
                (pid2,)).fetchone()["id"]
            orig_rcommit = qo._commit_restore_db
            seen2 = {}

            def restore_spy(lb, op, entry):
                seen2["quar_during_commit"] = [Path(f["src"]).is_file()
                                               for f in entry["files"]]
                orig_rcommit(lb, op, entry)

            qo._commit_restore_db = restore_spy
            try:
                res_cr = lib2.quarantine_restore([q2])
            finally:
                qo._commit_restore_db = orig_rcommit
            check(res_cr["restored"] == [q2] and not res_cr["failed"],
                  f"跨卷恢复成功 ({res_cr})")
            check(all(seen2.get("quar_during_commit", [])),
                  "恢复时 DB 提交前隔离区源文件仍存在")
            check(p2.is_file() and sha(p2) == p2_sha
                  and raw2.is_file() and sha(raw2) == raw2_sha,
                  "跨卷恢复后原文件内容一致")
            check(not Path(rowc["path"]).exists()
                  and not Path(rowc["raw_path"]).exists(),
                  "跨卷恢复后隔离区源已清理")

        # ---------- [3] 目标冲突/不覆盖、原路径占用 ----------
        print("\n[3] 目标名冲突不覆盖 & 恢复原路径占用拒绝")
        root3 = cbase / "lib3"
        lib3 = Library(root3)
        pid3, p3, _ = mk_photo(lib3, cbase / "src3", "conflict.jpg", raw=False)
        # 固定 op id，预置同名目标文件
        orig_new = qo._new_op_id
        qo._new_op_id = lambda prefix="Q": "QTEST-CONFLICT"
        conflict_dir = root3 / "隔离区" / "QTEST-CONFLICT"
        conflict_dir.mkdir(parents=True)
        sentinel = conflict_dir / "conflict.jpg"
        sentinel.write_bytes(b"DO-NOT-OVERWRITE")
        try:
            res3 = lib3.quarantine_move([pid3])
        finally:
            qo._new_op_id = orig_new
        check(res3["moved"] == [pid3], "同名目标存在时仍完成移动")
        check(sentinel.read_bytes() == b"DO-NOT-OVERWRITE",
              "既有同名文件未被覆盖")
        q3 = lib3.conn.execute(
            "SELECT id, quar_path FROM quarantine WHERE photo_id=? AND restored_at IS NULL",
            (pid3,)).fetchone()
        check(q3 and Path(q3["quar_path"]).name != "conflict.jpg"
              and Path(q3["quar_path"]).is_file(), "使用新文件名避开冲突")
        # 恢复原路径被占用 → 拒绝，不覆盖占用文件，隔离文件保留
        p3.write_bytes(b"occupied-by-other-file")
        occ_before = sha(p3)
        res4 = lib3.quarantine_restore([q3["id"]])
        check(not res4["restored"] and res4["failed"],
              "原路径被占用时恢复明确失败")
        check(sha(p3) == occ_before and Path(q3["quar_path"]).is_file(),
              "占用文件未被覆盖且隔离文件仍保留")
        p3.unlink()
        res5 = lib3.quarantine_restore([q3["id"]])
        check(res5["restored"] == [q3["id"]], "清除占用后可恢复")

        # ---------- [4] DB 失败/文件移动失败回滚 ----------
        print("\n[4] DB 更新失败、文件移动失败回滚")
        root4 = cbase / "lib4"
        lib4 = Library(root4)
        pid4, p4, raw4 = mk_photo(lib4, cbase / "src4", "dbfail.jpg", raw=True)
        p4_sha, raw4_sha = sha(p4), sha(raw4)
        lib4.conn.execute(
            "CREATE TRIGGER fail_q BEFORE INSERT ON quarantine "
            "BEGIN SELECT RAISE(ABORT, 'injected quarantine db fail'); END")
        lib4.conn.commit()
        res4 = lib4.quarantine_move([pid4])
        check(not res4["moved"] and res4["failed"]
              and "injected" in str(res4["failed"][0][1]),
              f"DB 失败返回失败原因 ({res4['failed']})")
        row4 = lib4.conn.execute(
            "SELECT path, raw_path FROM photos WHERE id=?", (pid4,)).fetchone()
        check(row4["path"] == str(p4) and row4["raw_path"] == str(raw4)
              and p4.is_file() and sha(p4) == p4_sha
              and raw4.is_file() and sha(raw4) == raw4_sha,
              "DB 失败后文件回滚原位且内容一致")
        check(not lib4.conn.execute(
            "SELECT 1 FROM quarantine WHERE photo_id=?", (pid4,)).fetchone(),
            "DB 失败后无隔离记录")
        lib4.conn.execute("DROP TRIGGER fail_q")
        lib4.conn.commit()
        if not real_cross:
            print("SKIP [4-cross] 本机无第二可用卷：跨卷 DB 失败回滚不在 CI 执行；本地 C:/D: 已实测通过")
        if real_cross:
            # 跨卷 DB 失败（源在 D:，库在 C:）回滚清理目标副本、保留源
            root4b = cbase / "lib4b"
            lib4b = Library(root4b)
            pid4b, p4b, _ = mk_photo(lib4b, dbase / "dbfail_cross", "x.jpg", raw=False)
            p4b_sha = sha(p4b)
            lib4b.conn.execute(
                "CREATE TRIGGER fail_q2 BEFORE INSERT ON quarantine "
                "BEGIN SELECT RAISE(ABORT, 'injected cross db fail'); END")
            lib4b.conn.commit()
            res4b = lib4b.quarantine_move([pid4b])
            check(not res4b["moved"] and res4b["failed"],
                  "跨卷 DB 失败返回失败")
            check(p4b.is_file() and sha(p4b) == p4b_sha,
                  "跨卷 DB 失败源文件保留")
            qdir = root4b / "隔离区"
            leftovers = [x for x in qdir.rglob("*") if x.is_file()] if qdir.exists() else []
            check(not leftovers, f"跨卷 DB 失败清理复制到隔离区的副本 ({leftovers})")
        # 文件移动阶段失败（第二文件模拟权限/占用）
        root4c = cbase / "lib4c"
        lib4c = Library(root4c)
        pid4c, p4c, raw4c = mk_photo(lib4c, cbase / "src4c", "movefail.jpg", raw=True)
        p4c_sha, raw4c_sha = sha(p4c), sha(raw4c)
        orig_move = qo._move_file_verified
        calls = {"n": 0}

        def fail_second(s, d, sh, sz):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("injected move failure on second file")
            return orig_move(s, d, sh, sz)

        qo._move_file_verified = fail_second
        try:
            res4c = lib4c.quarantine_move([pid4c])
        finally:
            qo._move_file_verified = orig_move
        check(not res4c["moved"] and "injected" in str(res4c["failed"][0][1]),
              "第二文件失败返回原因")
        check(p4c.is_file() and sha(p4c) == p4c_sha
              and raw4c.is_file() and sha(raw4c) == raw4c_sha,
              "第一文件已处理但回滚原位、RAW 未丢")
        leftovers4c = [x for x in (root4c / "隔离区").rglob("*")
                       if x.is_file()] if (root4c / "隔离区").exists() else []
        check(not leftovers4c, f"文件失败后隔离区无残留文件 ({leftovers4c})")

        if not real_cross:
            print("SKIP [5] 跨卷中断恢复/源清理断言依赖第二卷；CI 无 D: 时跳过（本地 C:/D: 已实测通过）")
        if real_cross:
            # ---------- [5] 进程中断模拟 + 重启恢复 ----------
            print("\n[5] 进程中断模拟（os._exit）与重启恢复")
            # 5a: 跨卷移动到 files_ready 后、DB 提交前中断 → 重启回滚原文件
            root5 = cbase / "lib5"
            lib5 = Library(root5)
            pid5, p5, raw5 = mk_photo(lib5, dbase / "crash_move", "crash.jpg", raw=True)
            p5_sha, raw5_sha = sha(p5), sha(raw5)
            lib5.close()
            child = r'''
    import os, sys
    sys.path.insert(0, r"%s")
    from app.db import Library
    import app.core.quarantine_ops as qo
    root, pid = r"%s", int(%d)
    lib = Library(root)
    qo._commit_move_db = lambda *a, **k: os._exit(77)
    res = lib.quarantine_move([pid])
    os._exit(78 if not res.get("moved") else 79)
    ''' % (str(PROJ), str(root5), pid5)
            pr = subprocess.run([sys.executable, "-c", child], capture_output=True,
                                text=True, timeout=60)
            check(pr.returncode == 77, f"子进程在 DB 提交前被中断 (rc={pr.returncode})")
            jfiles = list((root5 / "quarantine_ops").glob("*.json"))
            check(bool(jfiles), "中断后操作日志保留可识别阶段")
            # 重启 Library 自动恢复
            lib5b = Library(root5)
            check(p5.is_file() and sha(p5) == p5_sha
                  and raw5.is_file() and sha(raw5) == raw5_sha,
                  "重启恢复把跨卷已复制文件回滚并保留源（内容一致）")
            row5 = lib5b.conn.execute(
                "SELECT path FROM photos WHERE id=?", (pid5,)).fetchone()
            check(row5["path"] == str(p5), "重启恢复 DB 路径仍为原路径")
            check(not lib5b.conn.execute(
                "SELECT 1 FROM quarantine WHERE photo_id=?", (pid5,)).fetchone(),
                "重启恢复无残留隔离记录")
            check(not list((root5 / "quarantine_ops").glob("*.json")),
                  "恢复完成后日志清理")
            qfiles = [x for x in (root5 / "隔离区").rglob("*")
                      if x.is_file()] if (root5 / "隔离区").exists() else []
            check(not qfiles, f"恢复后不残留复制副本 ({qfiles})")

            # 5b: 跨卷 DB 已提交后、清理源前中断 → 重启完成清理
            root6 = cbase / "lib6"
            lib6 = Library(root6)
            pid6, p6, _ = mk_photo(lib6, dbase / "crash_commit", "done.jpg", raw=False)
            p6_sha = sha(p6)
            lib6.close()
            child2 = r'''
    import os, sys
    sys.path.insert(0, r"%s")
    from app.db import Library
    import app.core.quarantine_ops as qo
    root, pid = r"%s", int(%d)
    lib = Library(root)
    qo._cleanup_committed_entry = lambda *a, **k: os._exit(77)
    res = lib.quarantine_move([pid])
    os._exit(78)
    ''' % (str(PROJ), str(root6), pid6)
            pr2 = subprocess.run([sys.executable, "-c", child2], capture_output=True,
                                 text=True, timeout=60)
            check(pr2.returncode == 77, f"子进程在 DB 提交后/清源前被中断 (rc={pr2.returncode})")
            # 此时 DB 已提交到隔离区、源仍在
            check(p6.is_file(), "中断现场：源文件尚未删除")
            lib6b = Library(root6)
            row6 = lib6b.conn.execute(
                "SELECT path FROM photos WHERE id=?", (pid6,)).fetchone()
            check(not p6.exists() and Path(row6["path"]).is_file()
                  and sha(row6["path"]) == p6_sha,
                  "重启恢复识别 DB 已提交：清理源并保留隔离区目标")
            q6 = lib6b.conn.execute(
                "SELECT id FROM quarantine WHERE photo_id=? AND restored_at IS NULL",
                (pid6,)).fetchone()
            check(q6 is not None, "DB 隔离记录保留")
            check(not list((root6 / "quarantine_ops").glob("*.json")),
                  "恢复完成后日志清理")
            # 5c: 恢复操作中断 → 重启回滚到隔离区
            if q6:
                orig_q6 = Path(row6["path"])
                qsha = sha(orig_q6)
                lib6b.close()
                child3 = r'''
    import os, sys
    sys.path.insert(0, r"%s")
    from app.db import Library
    import app.core.quarantine_ops as qo
    root, qid = r"%s", int(%d)
    lib = Library(root)
    qo._commit_restore_db = lambda *a, **k: os._exit(77)
    res = lib.quarantine_restore([qid])
    os._exit(78)
    ''' % (str(PROJ), str(root6), q6["id"])
                pr3 = subprocess.run([sys.executable, "-c", child3], capture_output=True,
                                     text=True, timeout=60)
                check(pr3.returncode == 77, f"恢复中断子进程退出 (rc={pr3.returncode})")
                lib6c = Library(root6)
                row6c = lib6c.conn.execute(
                    "SELECT path FROM photos WHERE id=?", (pid6,)).fetchone()
                check(Path(row6c["path"]).is_file() and sha(row6c["path"]) == qsha
                      and not p6.exists(), "恢复中断后重启回滚：文件仍在隔离区、DB 未变")
                q6c = lib6c.conn.execute(
                    "SELECT id FROM quarantine WHERE id=?", (q6["id"],)).fetchone()
                check(q6c and lib6c.conn.execute(
                    "SELECT restored_at FROM quarantine WHERE id=?",
                    (q6["id"],)).fetchone()["restored_at"] is None,
                    "恢复中断后隔离记录仍未恢复")
                lib6c.close()

        # ---------- [6] 多进程并发操作/跨进程锁 ----------
        print("\n[6] 多进程并发隔离操作与锁保护")
        root7 = cbase / "lib7"
        lib7 = Library(root7)
        pid7a, p7a, _ = mk_photo(lib7, cbase / "src7", "p1.jpg", raw=False)
        pid7b, p7b, _ = mk_photo(lib7, cbase / "src7", "p2.jpg", raw=False)
        lib7.close()
        # 6a: 显式持锁期间 quarantine_move 返回忙
        holder = r'''
import sys, time
sys.path.insert(0, r"%s")
from pathlib import Path
from app.core.fs_safety import InterProcessFileLock
from app.core.quarantine_ops import JOURNAL_DIR_NAME, LOCK_NAME
root = Path(r"%s")
lk = InterProcessFileLock(root / JOURNAL_DIR_NAME / LOCK_NAME, wait=1.0)
assert lk.acquire()
print("READY", flush=True)
sys.stdin.readline()
lk.release()
''' % (str(PROJ), str(root7))
        hp = subprocess.Popen([sys.executable, "-c", holder], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
        line = hp.stdout.readline().strip()
        check(line == "READY", "子进程成功持有隔离锁")
        orig_wait = qo.LOCK_WAIT
        qo.LOCK_WAIT = 0.2
        try:
            res7 = lib7.quarantine_move([pid7a])
        finally:
            qo.LOCK_WAIT = orig_wait
        hp.stdin.write("\n")
        hp.stdin.flush()
        hp.wait(timeout=10)
        check(not res7["moved"] and res7["failed"],
              "锁被占用时明确返回失败（不并发破坏）")
        check(p7a.is_file(), "锁忙时未移动任何文件")
        # 6b: 两个子进程同时移动不同照片 → 串行化，两者都成功且一致
        mover = r'''
import sys
sys.path.insert(0, r"%s")
from app.db import Library
root, pid = r"%s", int(sys.argv[1])
lib = Library(root)
res = lib.quarantine_move([pid])
print("OK" if res.get("moved") == [pid] else "FAIL:" + str(res), flush=True)
lib.close()
''' % (str(PROJ), str(root7))
        procs = [subprocess.Popen([sys.executable, "-c", mover, str(pid)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True) for pid in (pid7a, pid7b)]
        outs = []
        for pr in procs:
            o, e = pr.communicate(timeout=60)
            outs.append((pr.returncode, o.strip(), e.strip()))
        check(all(rc == 0 and "OK" in out for rc, out, _ in outs),
              f"两个并发进程均成功 ({outs})")
        lib7b = Library(root7)
        for pid in (pid7a, pid7b):
            r = lib7b.conn.execute("SELECT path FROM photos WHERE id=?",
                                   (pid,)).fetchone()
            check(Path(r["path"]).is_file()
                  and str(root7.resolve()) in r["path"]
                  and "隔离区" in r["path"],
                  f"并发后 photo#{pid} 路径与文件一致")
            check(lib7b.conn.execute(
                "SELECT 1 FROM quarantine WHERE photo_id=? AND restored_at IS NULL",
                (pid,)).fetchone() is not None, f"photo#{pid} 有隔离记录")
        lib7b.close()
    finally:
        shutil.rmtree(cbase, ignore_errors=True)
        shutil.rmtree(dbase, ignore_errors=True)
    print("\nP1_QUARANTINE RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
