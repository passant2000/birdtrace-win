# -*- coding: utf-8 -*-
"""B5 数据层验证：BT-REV-001（批量标注原子事务/回滚/dirty/单步撤销）+
BT-SP-002（lifer/封面同时间确定性 tie-breaker）。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_b5_db_stats.py [base_dir]
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED: list[str] = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED.append(msg)


def seed_species(lib, codes):
    for code in codes:
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, f"鸟{code}", f"Bird {code}"))
    lib.conn.commit()


def add_photo(lib, d: Path, name: str, recs=None, rec_fail=0,
              code_hash=None):
    p = d / name
    p.write_bytes(b"fakejpg-" + name.encode())
    fh = code_hash or (name.encode().hex() + "0")[:40].ljust(40, "0")
    pid = lib.add_photo(str(p), fh, p.stat().st_size, p.stat().st_mtime,
                        320, 240, 0)
    if rec_fail:
        lib.conn.execute("UPDATE photos SET rec_fail=? WHERE id=?",
                         (rec_fail, pid))
    if recs:
        lib.add_records(pid, recs)
    lib.conn.commit()
    return pid, p


def test_rev_001(base: Path):
    print("[BT-REV-001] 批量人工标注原子事务/回滚/dirty/撤销", flush=True)
    from app.db import Library
    root = base / "rev_lib"
    lib = Library(root)
    seed_species(lib, ["TSTA", "TSTB"])
    folder = base / "rev_photos"
    folder.mkdir()
    pids, paths = [], []
    for i in range(10):
        pid, p = add_photo(lib, folder, f"u{i}.jpg", rec_fail=3,
                           code_hash=f"{i:02d}" + "a" * 38)
        pids.append(pid)
        paths.append(str(p))
    # 记录初始状态：10 张未识别，无记录
    n0 = lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    check(n0 == 0, "初始无识别记录")
    lib.flush_sidecars()
    lib._sidecar_dirty_save([])
    lib.conn.commit()

    # 1) 成功批量标注 10 张：单事务 + 统一 dirty + 一次提交
    res = lib.add_manual_records(pids, "TSTA")
    check(res["ok"] == pids and not res["failed"] and len(res["record_ids"]) == 10,
          f"10 张全部成功并返回 record_ids ({len(res['ok'])}/{len(res['record_ids'])})")
    rows = lib.conn.execute(
        "SELECT photo_id, species_code, confirmed_code, source, reviewed, "
        "rank, confidence FROM records ORDER BY photo_id").fetchall()
    check(len(rows) == 10 and all(
        r["species_code"] == "TSTA" and r["confirmed_code"] == "TSTA"
        and r["source"] == "manual" and r["reviewed"] == 1
        and r["rank"] == 1 and r["confidence"] == 1.0 for r in rows),
        "记录字段完整(manual/confirmed/source/reviewed/rank/conf)")
    cands = lib.conn.execute(
        "SELECT COUNT(*) FROM photos WHERE id IN (%s) AND cand_json IS NULL"
        % ",".join("?" * len(pids)), pids).fetchone()[0]
    check(cands == 10, "成功路径同步清 cand_json")
    dirty = json.loads(lib.get_setting("sidecar_dirty_json", "[]") or "[]")
    check(str(folder.resolve()) in [str(Path(d).resolve()) for d in dirty],
          f"成功后统一标 dirty ({dirty})")
    # Sidecar 覆盖全部照片
    flushed = lib.flush_sidecars()
    sc_path = folder / ".birdtrace.json"
    check(flushed >= 1 and sc_path.is_file(), "dirty flush 写出 sidecar")
    doc = json.loads(sc_path.read_text(encoding="utf-8"))
    marked = [e for e in doc.get("photos", {}).values()
              if any(r.get("source") == "manual"
                     and (r.get("confirmed") or r.get("code")) == "TSTA"
                     for r in e.get("records") or [])]
    check(len(marked) == 10, f"sidecar 覆盖全部 10 张 ({len(marked)})")

    # 2) 重复执行同一批：不产生重复标注（全量校验失败）
    res2 = lib.add_manual_records(pids, "TSTA")
    cnt = lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    check(not res2["ok"] and cnt == 10
          and all(f["reason"] == "already_has_records" for f in res2["failed"]),
          f"重复批量不重复标注 (count={cnt}, reasons={[f['reason'] for f in res2['failed'][:2]]})")

    # 3) 校验失败（含第 N 个无效 ID）→全批拒绝无部分写入
    lib._sidecar_dirty_save([])
    lib.conn.commit()
    new_ids = []
    for i in range(5):
        pid, _ = add_photo(lib, folder, f"v{i}.jpg", rec_fail=3,
                           code_hash=f"{20+i:02d}" + "b" * 38)
        new_ids.append(pid)
    bad_batch = new_ids + [999999]
    res3 = lib.add_manual_records(bad_batch, "TSTB")
    cnt_after = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id IN (%s)"
        % ",".join("?" * len(new_ids)), new_ids).fetchone()[0]
    dirty3 = lib.get_setting("sidecar_dirty_json", "[]") or "[]"
    check(not res3["ok"] and cnt_after == 0,
          f"含不存在 ID 的批次无部分记录 ({cnt_after})")
    check(any(f["reason"] == "photo_not_found" for f in res3["failed"]),
          "失败明细指出 photo_not_found")
    check(dirty3 in ("", "[]"), f"失败不落 dirty ({dirty3})")
    # 未知鸟种代码 / 空代码 / 空批次
    check(not lib.add_manual_records(new_ids, "NOPE")["ok"],
          "未知鸟种代码整批拒绝")
    check(not lib.add_manual_records(new_ids, "")["ok"], "空代码整批拒绝")
    check(not lib.add_manual_records([], "TSTB")["ok"], "空批次拒绝")
    # 确认未改照片/记录
    left = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id IN (%s)"
        % ",".join("?" * len(new_ids)), new_ids).fetchone()[0]
    check(left == 0, "校验失败后仍无记录")

    # 4) 模拟第 5 张数据库插入失败（触发器 RAISE(ABORT)）→整批回滚
    lib.conn.execute(
        "UPDATE photos SET cand_json='[\"sentinel\"]' WHERE id IN (%s)"
        % ",".join("?" * len(new_ids)), new_ids)
    lib.conn.execute(
        "CREATE TRIGGER b5_fail_rec BEFORE INSERT ON records "
        "WHEN NEW.photo_id = %d BEGIN SELECT RAISE(ABORT, 'simulated'); END"
        % new_ids[4])
    lib.conn.commit()
    lib._sidecar_dirty_save([])
    lib.conn.commit()
    res4 = lib.add_manual_records(new_ids, "TSTB")
    lib.conn.execute("DROP TRIGGER b5_fail_rec")
    lib.conn.commit()
    cnt4 = lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    check(not res4["ok"] and cnt4 == 10,
          f"第5张插入失败整批回滚（无部分记录，仍为原10条） ({cnt4})")
    check(any("db_error" in (f.get("reason") or "") or f["reason"] in
              ("batch_rolled_back", "batch_not_attempted")
              for f in res4["failed"]),
          "失败明细含数据库错误/回滚信息")
    dirty4 = lib.get_setting("sidecar_dirty_json", "[]") or "[]"
    check(dirty4 in ("", "[]"), f"回滚时 dirty 不残留 ({dirty4})")
    cand_after = lib.conn.execute(
        "SELECT COUNT(*) FROM photos WHERE id IN (%s) "
        "AND cand_json='[\"sentinel\"]'"
        % ",".join("?" * len(new_ids)), new_ids).fetchone()[0]
    check(cand_after == len(new_ids), "回滚后照片 cand_json 保持原值未被修改")
    # 回滚后再次正常标注应成功
    res5 = lib.add_manual_records(new_ids, "TSTB")
    check(res5["ok"] == new_ids and not res5["failed"],
          "失败回滚后重试同批成功")

    # 5) dirty 同事务回滚：在 _mark_dirty_tx 写入后抛错 → 整批回滚且 dirty 回滚
    f_ids = []
    for i in range(3):
        pid, _ = add_photo(lib, folder, f"d{i}.jpg", rec_fail=3,
                           code_hash=f"{40+i:02d}" + "c" * 38)
        f_ids.append(pid)
    lib._sidecar_dirty_save([])
    lib.conn.commit()
    orig_md = lib._mark_dirty_tx

    def md_then_boom(*a, **kw):
        orig_md(*a, **kw)
        raise RuntimeError("after dirty mark")

    lib._mark_dirty_tx = md_then_boom
    try:
        res6 = lib.add_manual_records(f_ids, "TSTA")
    finally:
        lib._mark_dirty_tx = orig_md
    cnt6 = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id IN (%s)"
        % ",".join("?" * len(f_ids)), f_ids).fetchone()[0]
    dirty6 = lib.get_setting("sidecar_dirty_json", "[]") or "[]"
    check(not res6["ok"] and cnt6 == 0 and dirty6 in ("", "[]"),
          f"dirty 与业务写入同事务回滚 ({cnt6}, dirty={dirty6})")

    # 6) 单步撤销：删除本次新增 manual 记录，恢复未识别，dirty 标记；非 manual 拒绝
    res_ok = lib.add_manual_records(f_ids, "TSTA")
    check(res_ok["ok"] == f_ids, "撤销前再次批量标注成功")
    lib.flush_sidecars()
    lib._sidecar_dirty_save([])
    lib.conn.commit()
    undo = lib.remove_manual_records(res_ok["record_ids"])
    cnt7 = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id IN (%s)"
        % ",".join("?" * len(f_ids)), f_ids).fetchone()[0]
    fail7 = lib.conn.execute(
        "SELECT rec_fail FROM photos WHERE id=?", (f_ids[0],)).fetchone()[0]
    dirty7 = json.loads(lib.get_setting("sidecar_dirty_json", "[]") or "[]")
    check(undo.get("ok") and cnt7 == 0, "单步撤销删除整批新记录")
    check(fail7 == 3, "撤销后照片回到未识别状态(rec_fail=3)")
    check(str(folder.resolve()) in [str(Path(d).resolve()) for d in dirty7],
          "撤销同样标 dirty 同步 sidecar")
    # 单步：再撤销返回失败（不重复动作）
    check(not lib.remove_manual_records(res_ok["record_ids"]).get("ok"),
          "同一步不可重复撤销")
    # 非 manual 记录不可被撤销删除
    auto_pid, _ = add_photo(lib, folder, "auto.jpg",
                            recs=[{"species_code": "TSTA", "confidence": 0.9,
                                   "source": "detect"}],
                            code_hash="55" + "d" * 38)
    rid_auto = lib.conn.execute(
        "SELECT id FROM records WHERE photo_id=?", (auto_pid,)).fetchone()[0]
    r_auto = lib.remove_manual_records([rid_auto])
    check(not r_auto.get("ok") and r_auto.get("reason") == "not_manual"
          and lib.conn.execute("SELECT COUNT(*) FROM records WHERE id=?",
                               (rid_auto,)).fetchone()[0] == 1,
          "非 manual 记录拒绝撤销删除")
    lib.conn.close()


def test_sp_002(base: Path):
    print("[BT-SP-002] 生涯编号/代表照片同时间确定性", flush=True)
    from app.db import Library
    root = base / "sp_lib"
    lib = Library(root)
    seed_species(lib, ["SPA", "SPB", "SPC", "SPD"])
    d = base / "sp_photos"
    d.mkdir()
    # 插入顺序故意倒序；三个鸟种首见时间完全相同
    p_c, _ = add_photo(lib, d, "c.jpg", code_hash="61" + "a" * 38)
    p_b, _ = add_photo(lib, d, "b.jpg", code_hash="62" + "a" * 38)
    p_a1, _ = add_photo(lib, d, "a1.jpg", code_hash="63" + "a" * 38)
    p_a2, _ = add_photo(lib, d, "a2.jpg", code_hash="64" + "a" * 38)
    p_d, _ = add_photo(lib, d, "d.jpg", code_hash="65" + "a" * 38)
    same_ts = "2026-05-01 10:00:00"
    for pid in (p_c, p_b, p_a1, p_a2):
        lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                         (pid, same_ts))
    lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                     (p_d, "2026-05-02 10:00:00"))
    lib.conn.commit()
    lib.add_records(p_c, [{"species_code": "SPC", "confidence": 0.8}])
    lib.add_records(p_b, [{"species_code": "SPB", "confidence": 0.8}])
    # A 的两条记录顺序/图片 ID 不同，均同首见时间
    lib.add_records(p_a2, [{"species_code": "SPA", "confidence": 0.8}])
    lib.add_records(p_a1, [{"species_code": "SPA", "confidence": 0.8}])
    lib.add_records(p_d, [{"species_code": "SPD", "confidence": 0.9}])
    lib.conn.commit()

    results = []
    for _ in range(8):
        results.append([(li["code"], li["lifer_no"], li["photo_id"],
                         li["first_at"]) for li in lib.lifers()])
    first = results[0]
    check(all(r == first for r in results[1:]),
          "lifers 多次查询顺序完全一致")
    check([x[0] for x in first] == ["SPA", "SPB", "SPC", "SPD"],
          f"同首见时间按 code 升序确定性排序 ({[x[0] for x in first]})")
    check([x[1] for x in first] == [1, 2, 3, 4],
          "lifer_no 连续 1..N")
    a_row = next(x for x in first if x[0] == "SPA")
    check(a_row[2] == min(p_a1, p_a2),
          f"同鸟种同时间代表照片取 photo_id 较小者 ({a_row[2]} vs {p_a1}/{p_a2})")

    # 重新打开库后仍一致
    lib.conn.close()
    lib2 = Library(root)
    first2 = [(li["code"], li["lifer_no"], li["photo_id"], li["first_at"])
              for li in lib2.lifers()]
    check(first2 == first, "重启库后 lifers 顺序/代表照片一致")

    # species_overview 排布 + 封面代表照片确定性
    ovs = []
    for _ in range(8):
        ovs.append([(o["code"], o["cover_photo_id"], o["first_at"])
                    for o in lib2.species_overview()])
    ov0 = ovs[0]
    check(all(o == ov0 for o in ovs[1:]), "species_overview 多次查询顺序一致")
    check([x[0] for x in ov0] == ["SPA", "SPB", "SPC", "SPD"],
          f"species_overview 同首见时间按 code 升序 ({[x[0] for x in ov0]})")
    ov_a = next(x for x in ov0 if x[0] == "SPA")
    check(ov_a[1] == min(p_a1, p_a2),
          f"鸟种封面同档同时间取 photo_id 较小者 ({ov_a[1]})")
    # 改档位/评星后封面按原规则变化，仍确定
    lib2.set_rating([p_a2], 5)
    ov_a2 = next(o for o in lib2.species_overview() if o["code"] == "SPA")
    check(ov_a2["cover_photo_id"] == p_a2,
          "评星档位仍优先于 photo_id 次键(人工优先不变)")
    lib2.conn.close()


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        tempfile.mkdtemp(prefix="bt_b5_db_stats_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    test_rev_001(base)
    test_sp_002(base)
    print("B5_DB_STATS SUMMARY: %d failed" % len(FAILED))
    print("B5_DB_STATS RESULT:", "PASS" if not FAILED else "FAIL")
    if FAILED:
        for f in FAILED:
            print("  - " + f)
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
