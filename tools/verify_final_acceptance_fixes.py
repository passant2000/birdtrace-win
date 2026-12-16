# -*- coding: utf-8 -*-
"""本轮最终验收期新增修复验证（真实执行、独立临时目录）。

覆盖：
1. 无强制退出标记时，startup_gate 仍发现未终态 ops_journal 并收敛 + flush dirty；
2. R-d 残留扫描不把 catalog.corrupt-*.db-shm/.db-wal 侧车误判为独立存档；
3. unify_burst_species 改写后同事务标记 sidecar dirty；
4. AestheticWorker/BurstWorker/SharpnessWorker 线程结束关闭线程本地连接。
"""
from __future__ import annotations

import shutil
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


class _UI:
    def __init__(self):
        self.notices = []
        self.blocked = []

    def notify(self, m):
        self.notices.append(str(m))

    def progress(self, m):
        pass

    def blocked_action(self, ctx):
        self.blocked.append(ctx)
        return "exit"

    def choose_backup(self, ctx):
        return None


def test_startup_without_forced_marker(base: Path):
    print("\n[1] 无 forced 标记的残留 journal/dirty 自动对账")
    from app.db import Library
    from app.core import db_safety as S
    from app.core import ops_journal as J
    from app.core.db_recovery import startup_gate
    import app.media as media

    root = base / "lib_nonforced"
    root.mkdir(parents=True)
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','Test','Test')")
    lib.conn.commit()
    batch = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    lib.conn.commit()
    # 已有照片 + 持久 dirty（模拟进程崩溃前未 flush）
    src_img = PROJ / "data/test_images/Alcedo_atthis.jpg"
    p_old = root / "old.jpg"
    shutil.copyfile(src_img, p_old)
    lib.conn.commit()
    pid_old = lib.add_photo(str(p_old), media.file_hash(p_old),
                            p_old.stat().st_size, p_old.stat().st_mtime,
                            64, 48, batch)
    lib.conn.commit()
    lib._mark_dirty_tx(photo_ids=[pid_old], commit=True)
    # 未终态 import_copy 日志（dst_ready，DB 未登记；无 forced 标记）
    src_imp = base / "imports" / "imp_src.jpg"
    dst_imp = root / "imp_dst.jpg"
    src_imp.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src_img, src_imp)
    shutil.copyfile(src_imp, dst_imp)
    h_imp = S.sha256_file(dst_imp)
    J.create_operation(root, "import_copy", [{
        "idx": 0, "src": str(src_imp), "dst": str(dst_imp),
        "expected_hash": h_imp, "size": dst_imp.stat().st_size,
        "mtime": dst_imp.stat().st_mtime, "width": 64, "height": 48,
        "batch_id": batch, "state": "dst_ready",
        "final_identity": S.current_identity(dst_imp),
    }], state="running")
    lib.close()  # 不 flush / 不写 forced 标记
    check(not (root / ".forced_exit.marker").exists(),
          "夹具没有 .forced_exit.marker")

    ui = _UI()
    res = startup_gate(root, ui=ui, lock_wait=5.0)
    check(res.status == "ready", f"无 forced 标记仍正常启动 ({res.status}/{res.reason})")
    check(not ui.blocked, f"未停滞在人工处理 ({ui.blocked})")
    check(not (root / ".forced_exit.marker").exists(),
          "对账成功不伪造 forced 标记")
    journals = [p.name for p in (root / "ops_journal").glob("*.json")]
    check(journals == [], f"未终态 journal 已收敛/删除 ({journals})")
    n_photos = res.library.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
    row = res.library.conn.execute(
        "SELECT id FROM photos WHERE path=?", (str(dst_imp),)).fetchone()
    check(n_photos == 2 and row is not None,
          f"import_copy dst 已补登记、旧照片保留 (n={n_photos})")
    dirty_left = res.library._sidecar_dirty_load()
    check(dirty_left == [], f"持久 dirty 已 flush 并清空 ({dirty_left})")
    check((root / ".birdtrace.json").is_file(),
          "T12 已写出 sidecar 镜像")
    # 再次启动幂等
    res.library.close()
    res2 = startup_gate(root, ui=_UI(), lock_wait=5.0)
    check(res2.status == "ready", "二次启动仍 ready")
    if res2.library is not None:
        res2.library.close()


def test_residue_sidecars(base: Path):
    print("\n[2] 恢复存档侧车文件不误报 R-d")
    from app.core import db_safety as S
    root = base / "lib_residue"
    root.mkdir(parents=True)
    (root / "catalog.db").write_bytes(b"x")
    u = "11111111-2222-3333-4444-555555555555"
    for suf in (".db", ".db-shm", ".db-wal"):
        (root / f"catalog.corrupt-{u}{suf}").write_bytes(b"x")
    (root / "recovery_reports").mkdir()
    (root / "recovery_reports" / f"{u}.json").write_text("{}", encoding="utf-8")
    res = S.scan_startup_residues(root)
    check(not res.get("blocking_reason"), "有报告时不阻塞")
    check(not res.get("notices"), f"侧车不产生未报告提示 ({res.get('notices')})")
    # 删报告后只应报一次主存档 UUID，不含 .db-shm/.db-wal
    (root / "recovery_reports" / f"{u}.json").unlink()
    res2 = S.scan_startup_residues(root)
    txt = " ".join(res2.get("notices") or [])
    check(u in txt and ".db-shm" not in txt and ".db-wal" not in txt
          and txt.count(u) == 1,
          f"未知存档仅报主 UUID 一次 ({txt})")


def test_unify_burst_dirty(base: Path):
    print("\n[3] unify_burst_species 同事务标 sidecar dirty")
    from app.db import Library
    root = base / "lib_burst"
    root.mkdir(parents=True)
    lib = Library(root)
    for code in ("TSP1", "TSP2"):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, code, code))
    batch = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    lib.conn.commit()
    p1, p2 = root / "b1.jpg", root / "b2.jpg"
    p1.write_bytes(b"a")
    p2.write_bytes(b"b")
    pid1 = lib.add_photo(str(p1), "h1" * 20, 1, 1.0, 64, 48, batch)
    pid2 = lib.add_photo(str(p2), "h2" * 20, 1, 2.0, 64, 48, batch)
    lib.conn.commit()
    # 清掉 add_photo 留下 dirty，验证仅由 unify 新标记
    lib.conn.execute("DELETE FROM settings WHERE key='sidecar_dirty_json'")
    lib.conn.commit()
    lib.conn.execute(
        "INSERT INTO exif(photo_id,dt_original) VALUES(?,?)",
        (pid1, "2026-12-01 08:00:00"))
    lib.conn.execute(
        "INSERT INTO exif(photo_id,dt_original) VALUES(?,?)",
        (pid2, "2026-12-01 08:00:01"))
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.9,'ai')", (pid1, "TSP1"))
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.6,'ai')", (pid2, "TSP2"))
    lib.conn.commit()
    res = lib.unify_burst_species()
    check(res.get("changed") == 1, f"连拍统一改写 1 帧 ({res})")
    dirty = lib._sidecar_dirty_load()
    check(len(dirty) >= 1 and str(root) in dirty,
          f"unify 改写后已标 dirty ({dirty})")
    lib.close()


def test_worker_conn_close(base: Path):
    print("\n[4] 工作线程关闭线程本地 SQLite 连接")
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    from app.db import Library
    from app.core.aesthetic_worker import AestheticWorker, BurstWorker
    from app.core.sharpness_worker import SharpnessWorker
    root = base / "lib_workers"
    root.mkdir(parents=True)
    lib = Library(root)
    called = []
    orig = lib.close_thread_conn

    def wrapped():
        called.append((threading.current_thread().name,
                       threading.current_thread() is threading.main_thread()))
        orig()

    lib.close_thread_conn = wrapped
    # AestheticWorker: 资产目录无模型 → 走 early return，仍必须 finally close
    w = AestheticWorker(lib, base / "no_assets")
    w.run()
    check(any(name == "MainThread" for name, _ in called),
          "AestheticWorker 结束调用 close_thread_conn")
    called.clear()
    sw = SharpnessWorker(lib, [], base / "no_assets")
    sw.run()
    check(any(name == "MainThread" for name, _ in called),
          "SharpnessWorker 结束调用 close_thread_conn")
    called.clear()
    bw = BurstWorker(lib, unify=False)
    bw.start()
    ok = bw.wait(10000)
    app.processEvents()
    check(ok and any(not is_main for _, is_main in called),
          f"BurstWorker 在工作线程调用 close_thread_conn ({called})")
    lib.close()


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_accept_fixes_"))
    try:
        test_startup_without_forced_marker(base)
        test_residue_sidecars(base)
        test_unify_burst_dirty(base)
        test_worker_conn_close(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nACCEPT_FIXES SUMMARY:", "FAILED" if FAILED["v"] else "PASS")
    print("EXIT_CODE=", 1 if FAILED["v"] else 0)
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
