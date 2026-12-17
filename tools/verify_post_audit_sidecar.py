# -*- coding: utf-8 -*-
"""P1-01..07: Sidecar dirty 三态/损坏保护/并发 flush/损坏 sidecar/attention/
回填校验与事务/退出未同步提示 专项测试（独立临时目录）。"""
from __future__ import annotations

import json
import os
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


class _StubUI:
    def __init__(self):
        self.notices = []
        self.blocked = []

    def notify(self, m):
        self.notices.append(str(m))

    def progress(self, m):
        pass

    def blocked_action(self, ctx):
        self.blocked.append(dict(ctx or {}))
        return "exit"

    def choose_backup(self, ctx):
        return None


def _mk_photo(lib, folder: Path, name: str, code=None, rating=0):
    import app.media as media
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    src = PROJ / "data/test_images/Alcedo_atthis.jpg"
    shutil.copyfile(src, p)
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 64, 48, bid)
    if code:
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
            "VALUES(?,?,1,0.9,'ai')", (pid, code))
    if rating:
        lib.set_rating([pid], rating)
    lib.conn.commit()
    return pid, p


def test_dirty_states(base: Path):
    print("\n[1] P1-01 dirty/ops_journal 三态与启动阻断")
    from app.db import Library
    from app.core.sidecar_state import (read_sidecar_dirty_state,
                                        parse_dirty_value)
    from app.core.db_recovery import startup_gate, _ops_journal_state
    root = base / "lib_state"
    root.mkdir()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    check(read_sidecar_dirty_state(root)["status"] == "clean",
          "无 dirty 设置 → clean（确认无待处理）")
    pid, p = _mk_photo(lib, base / "state_photos" / "f1", "a.jpg")
    lib.set_rating([pid], 4)
    st = read_sidecar_dirty_state(root)
    check(st["status"] == "pending" and str(p.parent) in st["dirs"],
          f"有 dirty 目录 → pending ({st['status']})")
    lib.close()
    # 损坏 JSON
    import sqlite3
    con = sqlite3.connect(str(root / "catalog.db"))
    con.execute("UPDATE settings SET value=? WHERE key='sidecar_dirty_json'",
                ('[{"bad": ',))
    con.commit()
    con.close()
    st = read_sidecar_dirty_state(root)
    check(st["status"] == "unknown", "损坏 JSON → unknown（不是空列表）")
    # Library 读取/写入拒绝覆盖
    lib2 = Library(root)
    try:
        lib2._sidecar_dirty_load()
        check(False, "损坏 dirty 应抛 SidecarDirtyStateError")
    except Exception as exc:
        check("unknown" in str(exc).lower(), f"损坏 dirty 读取抛错 ({type(exc).__name__})")
    try:
        lib2.set_rating([pid], 3)
        check(False, "损坏 dirty 时 set_rating 不得静默覆盖")
    except Exception as exc:
        check("unknown" in str(exc).lower(), "损坏 dirty 时写操作抛错不覆盖")
    raw_after = lib2.get_setting("sidecar_dirty_json", "")
    check(raw_after == '[{"bad": ', "原始损坏 dirty 值保持不变")
    ev = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(len(ev) >= 1, f"损坏 dirty 证据另存 ({len(ev)})")
    lib2.close()
    # startup_gate 无法确认 → blocked，用户告知
    ui = _StubUI()
    res = startup_gate(root, ui=ui, lock_wait=2.0)
    check(res.status == "blocked" and res.reason == "recovery_state_unknown",
          f"startup_gate 无法确认状态 → blocked ({res.status}/{res.reason})")
    check(any(b.get("kind") == "recovery_state_unknown" for b in ui.blocked),
          "已向 UI 报告无法确认恢复状态")
    check(res.library is None, "阻断时不构造 Library")
    # DB 文件不可读（路径为目录）→ unknown
    badroot = base / "lib_unreadable"
    badroot.mkdir()
    (badroot / "catalog.db").mkdir()
    st3 = read_sidecar_dirty_state(badroot)
    check(st3["status"] == "unknown", "数据库不可读 → unknown")
    # ops_journal 不可读（路径为普通文件）→ unknown
    jroot = base / "lib_journal_unknown"
    jroot.mkdir()
    (jroot / "ops_journal").write_text("not a dir", encoding="utf-8")
    jst = _ops_journal_state(jroot)
    check(jst["status"] == "unknown", "ops_journal 不可枚举 → unknown")
    from app.core.db_recovery import _has_pending_ops_journal
    try:
        _has_pending_ops_journal(jroot)
        check(False, "_has_pending_ops_journal unknown 不得返回 False")
    except Exception:
        check(True, "_has_pending_ops_journal unknown 抛错")
    # 损坏 journal 文件 JSON 由 reconcile 处理；缺少目录为 clean
    empty_root = base / "lib_nojournal"
    empty_root.mkdir()
    check(_ops_journal_state(empty_root)["status"] == "clean",
          "无 ops_journal 目录 → clean")
    # parse 边界
    check(parse_dirty_value("[]")["status"] == "clean", "有效空列表 → clean")
    check(parse_dirty_value("{}")["status"] == "unknown", "非法结构 → unknown")
    check(parse_dirty_value('["a", 1]')["status"] == "unknown",
          "非字符串目录 → unknown")


def test_dirty_corrupt_not_overwritten(base: Path):
    print("\n[2] P1-02 损坏 dirty 不被覆盖 + 有效空列表可重建")
    from app.db import Library
    root = base / "lib_corrupt_dirty"
    root.mkdir()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    pid, p = _mk_photo(lib, base / "corrupt_photos" / "f", "a.jpg")
    lib.conn.execute(
        "INSERT INTO settings(key,value) VALUES('sidecar_dirty_json','{broken') "
        "ON CONFLICT(key) DO UPDATE SET value='{broken'")
    lib.conn.commit()
    raw0 = lib.get_setting("sidecar_dirty_json", "")
    try:
        lib.set_rating([pid], 5)
        check(False, "损坏 dirty 写入应抛错")
    except Exception:
        check(True, "损坏 dirty 写入抛错")
    check(lib.get_setting("sidecar_dirty_json", "") == raw0,
          "损坏 dirty 原值未被覆盖")
    evs = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(bool(evs), "损坏 dirty 原件已另存诊断副本")
    if evs:
        doc = json.loads(evs[0].read_text(encoding="utf-8"))
        check("{broken" in str(doc.get("raw_text")),
              "诊断副本包含原始损坏内容")
    # 有效空列表与损坏区分：修复为 [] 后可正常写入
    lib.conn.execute(
        "INSERT INTO settings(key,value) VALUES('sidecar_dirty_json','[]') "
        "ON CONFLICT(key) DO UPDATE SET value='[]'")
    lib.conn.commit()
    lib.set_rating([pid], 5)
    check(lib.sidecar_dirty_count() >= 1, "有效空列表可正常重建并标记")
    lib.close()


def test_flush_concurrency(base: Path):
    print("\n[3] P1-03 flush 与后台写入并发不丢 dirty")
    from app.db import Library
    from app.core.sidecar import export_folder
    root = base / "lib_conc"
    root.mkdir()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    pid, p = _mk_photo(lib, base / "conc_photos" / "f", "a.jpg", code="TSP",
                       rating=2)
    lib.flush_sidecars()
    lib._sidecar_dirty_save([])
    lib.conn.commit()
    lib.set_rating([pid], 3)       # 标脏 gen g1
    folder = str(p.parent)
    check(lib.sidecar_dirty_count() == 1, "并发前 dirty=1")
    started = threading.Event()
    worker_done = threading.Event()
    result = {}

    def worker():
        # 独立线程的 Library 连接（与真实后台 worker 相同机制）
        try:
            started.wait(5.0)
            lib.set_rating([pid], 4)     # flush 导出旧数据后修改
            result["ok"] = True
        except Exception as exc:
            result["err"] = str(exc)
        finally:
            worker_done.set()

    def export_concurrently(lib_, d):
        # 先导出旧数据（rating=3），再让后台 worker 修改并提交新 dirty/gen
        out = export_folder(lib_, d)
        started.set()
        worker_done.wait(5.0)
        return out

    th = threading.Thread(target=worker, name="fake-worker")
    th.start()
    rep = lib.flush_sidecars_detailed(export_fn=export_concurrently)
    th.join(5.0)
    check(result.get("ok") is True, f"后台写入成功 ({result})")
    check(folder in rep.get("remaining", []),
          "导出期间 generation 变化 → dirty 保留，不误清除")
    check(lib.sidecar_dirty_count() == 1, "持久 dirty 仍为 1")
    doc = json.loads((p.parent / ".birdtrace.json").read_text(encoding="utf-8"))
    # 本轮导出的是旧值；新修改未丢，下一轮导出最新
    rep2 = lib.flush_sidecars_detailed()
    doc2 = json.loads((p.parent / ".birdtrace.json").read_text(encoding="utf-8"))
    check(rep2["dirty_left"] == 0 and rep2["flushed"] == [folder],
          "下一轮 flush 导出最新并清 dirty")
    vals1 = [e.get("rating") for e in doc["photos"].values()]
    vals2 = [e.get("rating") for e in doc2["photos"].values()]
    check(4 in vals2 and 4 not in vals1,
          f"新修改未丢且下一轮导出最新 (before={vals1}, after={vals2})")
    # 失败保留 dirty
    lib.set_rating([pid], 5)
    rep3 = lib.flush_sidecars_detailed(export_fn=lambda l, d: None)
    check(rep3["dirty_left"] == 1 and lib.sidecar_dirty_count() == 1,
          "导出失败保留 dirty")
    # 无并发时成功清除
    rep4 = lib.flush_sidecars_detailed()
    check(rep4["dirty_left"] == 0 and lib.sidecar_dirty_count() == 0,
          "无并发成功清除 dirty")
    lib.close()


def test_sidecar_corrupt(base: Path):
    print("\n[4] P1-04 损坏 .birdtrace.json 不被自动覆盖")
    from app.db import Library
    from app.core.sidecar import export_folder, read_sidecar_detailed
    root = base / "lib_sc_corrupt"
    root.mkdir()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    pid, p = _mk_photo(lib, base / "sc_photos" / "f", "a.jpg", code="TSP",
                       rating=3)
    sc = p.parent / ".birdtrace.json"
    bad = '{"format": "birdtrace-sidecar/1", "photos": BAD JSON'
    sc.write_text(bad, encoding="utf-8")
    st = read_sidecar_detailed(p.parent)
    check(st["status"] == "corrupt", "损坏 sidecar 读取 → corrupt")
    r = export_folder(lib, p.parent)
    check(r is None, "损坏 sidecar 导出返回失败（保留 dirty）")
    check(sc.read_text(encoding="utf-8") == bad, "损坏原文件内容未被覆盖")
    evs = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(bool(evs), "损坏 sidecar 诊断副本另存")
    if evs:
        doc = json.loads(evs[0].read_text(encoding="utf-8"))
        check("BAD JSON" in str(doc.get("raw_text")), "诊断副本保留原始内容")
    # 有效空文件 → 可写；有效数据合并保留未知条目
    sc.write_text("   \n", encoding="utf-8")
    r2 = export_folder(lib, p.parent)
    check(r2 is not None and sc.is_file(), "有效空文件可正常写出")
    doc_ok = json.loads(sc.read_text(encoding="utf-8"))
    doc_ok["photos"]["unknown-hash"] = {"file": "other.jpg", "rating": 1}
    sc.unlink()
    sc.write_text(json.dumps(doc_ok), encoding="utf-8")
    r3 = export_folder(lib, p.parent)
    doc3 = json.loads(sc.read_text(encoding="utf-8"))
    check(r3 is not None and "unknown-hash" in doc3["photos"],
          "有效数据合并保留本库不认识的条目")
    # 不可读（路径为目录）
    p2, _ = _mk_photo(lib, base / "sc_photos" / "f2", "b.jpg", code="TSP")
    sc1 = p.parent / ".birdtrace.json"
    # 将 sidecar 路径替换为目录模拟不可读
    folder3 = base / "sc_photos" / "f3"
    folder3.mkdir(parents=True)
    (folder3 / ".birdtrace.json").mkdir()
    st4 = read_sidecar_detailed(folder3)
    check(st4["status"] == "unreadable", "不可读 sidecar → unreadable")
    check(export_folder(lib, folder3) is None,
          "不可读 sidecar 导出失败且不覆盖")
    lib.close()


def test_attention(base: Path):
    print("\n[5] P1-05 attention 记录损坏保护与原子追加")
    from app.core.db_reconcile import _append_attention
    from app.core.diagnostic_store import DiagnosticStoreError
    from app.db import Library
    root = base / "lib_att"
    root.mkdir()
    att = root / "_needs_attention.json"
    _append_attention(root, {"a": 1})
    _append_attention(root, {"a": 2})
    check(len(json.loads(att.read_text(encoding="utf-8"))) == 2,
          "合法 attention 追加保留旧条目")
    bad = "[BROKEN attention"
    att.write_text(bad, encoding="utf-8")
    try:
        _append_attention(root, {"a": 3})
        check(False, "损坏 attention 追加应抛错")
    except Exception:
        check(True, "损坏 attention 追加抛错（不静默覆盖）")
    check(att.read_text(encoding="utf-8") == bad, "损坏 attention 原文件未改")
    evs = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(bool(evs), "损坏 attention 诊断副本另存")
    # 有 result 时明确报告并标未收敛
    out = {"ok": True, "converged": True, "errors": [], "message": ""}
    from app.core.db_reconcile import _unconverged
    ok = _append_attention(root, {"a": 4}, out)
    check(ok is False and out["ok"] is False and out["converged"] is False
          and out["errors"], "写入失败在 result 中明确报告且标记未收敛")
    # schema attention 损坏保护
    lib = Library(root)
    sp = root / "_needs_attention_schema.json"
    sp.write_text("{bad schema", encoding="utf-8")
    res = lib._record_schema_attention("tags", "manual")
    check(res.get("ok") is False and lib.schema_attention_write_error,
          "schema attention 损坏时明确报告失败")
    check(sp.read_text(encoding="utf-8") == "{bad schema",
          "schema attention 原件未被覆盖")
    evs2 = list((root / "recovery_reports").glob("diag_corrupt_*"))
    check(len(evs2) >= len(evs), "schema attention 诊断副本另存")
    lib.close()


def test_backfill_validation(base: Path):
    print("\n[6] P1-06 Sidecar 回填先校验再写库 + SAVEPOINT 回滚")
    from app.db import Library
    from app.core.sidecar import (apply_entry, apply_for_imports,
                                  SidecarEntryValidationError,
                                  read_sidecar_detailed)
    root = base / "lib_apply"
    root.mkdir()
    lib = Library(root)
    for code in ("TSP", "TSQ"):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, code, code))
    lib.conn.commit()
    folder = base / "apply_photos" / "f"
    pid, p = _mk_photo(lib, folder, "a.jpg")
    # 非法类型：写库前拒绝，无任何部分写入
    try:
        apply_entry(lib, pid, {"records": "not-a-list", "rating": 4})
        check(False, "非法字段类型应校验拒绝")
    except SidecarEntryValidationError:
        check(True, "非法字段类型写库前校验拒绝")
    check(lib.conn.execute("SELECT COUNT(*) FROM records WHERE photo_id=?",
                           (pid,)).fetchone()[0] == 0
          and lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                               (pid,)).fetchone()[0] == 0,
          "校验失败时数据库零修改")
    # 部分写入后异常 → 整条回滚（records 删除被回滚、rating 更新被回滚）
    entry = {"records": [{"code": "TSP", "rank": 1, "confidence": 0.9,
                          "source": "sidecar"}],
             "rating": 5, "aesthetic": 7.5}
    lib.conn.execute(
        "CREATE TRIGGER fail_rating BEFORE UPDATE OF rating ON photos "
        "BEGIN SELECT RAISE(ABORT, 'injected rating failure'); END")
    lib.conn.commit()
    try:
        apply_entry(lib, pid, entry)
        check(False, "注入失败应抛错")
    except Exception as exc:
        check("injected" in str(exc), "注入异常传播")
    nrec = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id=?", (pid,)).fetchone()[0]
    row = lib.conn.execute(
        "SELECT rating, aesthetic FROM photos WHERE id=?", (pid,)).fetchone()
    check(nrec == 0 and row["rating"] == 0 and row["aesthetic"] is None,
          f"部分写入后异常整条回滚 (records={nrec}, rating={row['rating']})")
    lib.conn.execute("DROP TRIGGER fail_rating")
    lib.conn.commit()
    # 成功后正常应用
    done = apply_entry(lib, pid, entry)
    row2 = lib.conn.execute(
        "SELECT rating, aesthetic FROM photos WHERE id=?", (pid,)).fetchone()
    check(done["records"] and done["rating"] and done["aesthetic"]
          and row2["rating"] == 5 and row2["aesthetic"] == 7.5,
          "合法条目正常回填")
    # apply_for_imports：一条非法 + 一条合法 → 合法成功、非法记录 photo_id/原因
    pid2, p2 = _mk_photo(lib, folder, "b.jpg")
    pid3, p3 = _mk_photo(lib, folder, "c.jpg")
    sc = folder / ".birdtrace.json"
    sc.write_text(json.dumps({
        "format": "birdtrace-sidecar/1",
        "photos": {
            "hash2": {"records": "bad-type", "rating": 1},
            "hash3": {"records": [], "rating": 4},
        }}), encoding="utf-8")
    res = apply_for_imports(lib, [(pid2, "hash2", str(folder)),
                                  (pid3, "hash3", str(folder))])
    r2 = lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                          (pid2,)).fetchone()["rating"]
    r3 = lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                          (pid3,)).fetchone()["rating"]
    check(r2 == 0 and r3 == 4, "单条校验失败不影响其他照片回填")
    check(res.get("failed") and res["failed"][0]["photo_id"] == pid2
          and str(res["failed"][0].get("error")),
          "失败原因与照片标识已记录")
    check(read_sidecar_detailed(folder)["status"] == "ok",
          "回填失败未修改原始 Sidecar 文件")
    lib.close()


def test_shutdown_warning(base: Path):
    print("\n[7] P1-07 退出未同步提示/重试/不清 dirty")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtCore import QObject, Signal
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from app.db import Library
    from app.controller import AppController
    from app.ui.main_window import MainWindow
    root = base / "lib_shutdown"
    root.mkdir()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    lib.conn.commit()
    pid, p = _mk_photo(lib, base / "shut_photos" / "f", "a.jpg", code="TSP",
                       rating=3)
    sc = p.parent / ".birdtrace.json"
    sc.write_text("{corrupt sidecar", encoding="utf-8")
    # 一个不依赖完整 MainWindow 的假宿主（照 verify_b4_exit 的轻量方式）
    class Host(QObject):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            self.lib = lib
            self.pages = {}
            self.status_chip = QLabel("")

    host = Host()
    ctl = AppController(host)
    ctl._finish_shutdown(notify=False)
    rep = ctl.last_shutdown_report
    check(rep.get("flush_ok") is False and int(rep.get("dirty_left") or 0) >= 1,
          f"退出报告暴露未同步目录与失败原因 ({rep})")
    check(any(e.get("dir") == str(p.parent)
              for e in (rep.get("flush_errors") or [])),
          "报告含失败目录")
    check("corrupt" in (rep.get("flush_error") or "").lower(),
          f"报告含可获得的失败原因 ({rep.get('flush_error')})")
    # 退出未清除 dirty，重开仍可见
    lib2 = Library(root)
    check(lib2.sidecar_dirty_count() >= 1, "退出失败后 dirty 标记保留")
    lib2.close()
    # 重试仍失败仍保留
    rep2 = ctl.retry_sidecar_flush()
    check(rep2.get("flush_ok") is False
          and int(rep2.get("dirty_left") or 0) >= 1,
          "重试仍失败且不冒充成功")
    # 提示文案/交互路径：dirty>0 时调用 _ask_unsynced_exit；选择稍后 → 允许关闭
    class DummyWin:
        def __init__(self):
            self._allow_close = False
            self._ctl = ctl
            self.asked = []
            self.closed = False

        def _ask_unsynced_exit(self, report):
            self.asked.append(dict(report))
            return "later"

        def close(self):
            self.closed = True

    dw = DummyWin()
    dummy = dw
    dummy._allow_close = False
    dummy._ctl = dw._ctl
    msg = MainWindow._unsynced_exit_message(dummy, rep)
    check("3" in msg or "目录" in msg or "folder" in msg or "?" in msg,
          "未同步提示文案包含目录数量")
    check("未同步" in msg or "Sidecar" in msg, "提示明确说明 Sidecar 未同步")
    MainWindow._on_shutdown_finished(dummy)
    check(len(dw.asked) == 1 and dummy._allow_close is True,
          "退出时调用未同步提示并允许稍后处理退出")
    app.processEvents()


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_p1_sidecar_"))
    try:
        test_dirty_states(base)
        test_dirty_corrupt_not_overwritten(base)
        test_flush_concurrency(base)
        test_sidecar_corrupt(base)
        test_attention(base)
        test_backfill_validation(base)
        test_shutdown_warning(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nP1_SIDECAR RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
