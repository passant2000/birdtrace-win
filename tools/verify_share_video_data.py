# -*- coding: utf-8 -*-
"""分享视频阶段1(数据层)验证: app/db.py 新增素材查询/鸟种可展示判定/主要鸟种统计。

只读验证:
  · 只 import 仓库代码, 不修改仓库文件;
  · 在系统临时目录新建测试库(结束删除), 不碰任何真实照片库;
  · 造数据覆盖: 无rank=1记录/只有非主鸟记录/视频/RAW/排序/鸟种判定
    (已确认/高置信非whole/低置信/whole推断/边界0.5/复核过/NULL 边界)/
    主要鸟种统计(按张数降序/同数首次出现/前3/待复核排除)。

用法: <venv>/Scripts/python.exe -X utf8 -B tools/verify_share_video_data.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
if str(PROJ) not in sys.path:
    sys.path.insert(0, str(PROJ))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


SPECIES = [
    ("SP1", "测试鸟甲", "Testus alpha", "Testus alphaensis"),
    ("SP2", "测试鸟乙", "Testus beta", "Testus betaensis"),
    ("SP3", "测试鸟丙", "Testus gamma", "Testus gammaensis"),
    ("SP4", "测试鸟丁", "Testus delta", "Testus deltaensis"),
    ("SP5", "测试鸟戊", "Testus epsilon", "Testus epsilonensis"),
]

# 按插入顺序(决定 photo_id 1..24)。字段:
# (name, suffix, is_video, exif_dt, added_at_override, raw_path,
#  rank, code, conf, source, reviewed, confirmed)
PHOTOS = [
    # ---- 1..5 应被排除: 视频/RAW ----
    ("ex_video.mp4", ".mp4", 1, "2026-06-01 10:00:00", None, None,
     1, "SP1", 0.9, "detect", 0, None),
    ("ex_videoflag.jpg", ".jpg", 1, "2026-06-01 09:00:00", None, None,
     1, "SP1", 0.9, "detect", 0, None),
    ("ex_videoext.mp4", ".mp4", 0, "2026-06-01 08:00:00", None, None,
     1, "SP2", 0.9, "detect", 0, None),
    ("ex_raw.CR3", ".CR3", 0, "2026-06-01 07:00:00", None, None,
     1, "SP2", 0.9, "detect", 0, None),
    ("ex_raw2.ARW", ".ARW", 0, "2026-06-01 06:00:00", None, None,
     1, "SP3", 0.9, "detect", 0, None),
    # ---- 6..24 应返回 ----
    # 6: 完全无识别记录
    ("no_record.jpg", ".jpg", 0, "2026-05-01 08:00:00", None, None,
     None, None, None, None, None, None),
    # 7: 只有非主鸟(rank=2)记录
    ("only_secondary.jpg", ".jpg", 0, "2026-05-01 09:00:00", None, None,
     2, "SP4", 0.9, "detect", 0, None),
    # 8: 已确认 (低置信但 confirmed_code 非空, reviewed=1) → 可展示
    ("confirmed.jpg", ".jpg", 0, "2026-05-10 10:00:00", None, None,
     1, "SP2", 0.3, "detect", 1, "SP2"),
    # 9: 高置信非whole → 可展示
    ("high.jpg", ".jpg", 0, "2026-05-10 09:00:00", None, None,
     1, "SP1", 0.8, "detect", 0, None),
    # 10: 高置信非whole → 可展示 (排序 tie 组)
    ("tie_jpg.jpg", ".jpg", 0, "2026-05-10 09:00:00", None, None,
     1, "SP3", 0.9, "detect", 0, None),
    # 11: 高置信非whole → 可展示 (排序 tie 组)
    ("tie2.jpg", ".jpg", 0, "2026-05-10 09:00:00", None, None,
     1, "SP4", 0.9, "detect", 0, None),
    # 12: 低置信未确认 → 待复核, 不可展示
    ("low.jpg", ".jpg", 0, "2026-05-10 08:00:00", None, None,
     1, "SP3", 0.3, "detect", 0, None),
    # 13: whole 整图推断(高置信) → 待复核, 不可展示
    ("whole.jpg", ".jpg", 0, "2026-05-09 10:00:00", None, None,
     1, "SP4", 0.95, "whole", 0, None),
    # 14: 置信=0.5 边界(非 <0.5) → 非待复核, 可展示
    ("conf05.jpg", ".jpg", 0, "2026-05-09 09:00:00", None, None,
     1, "SP3", 0.5, "detect", 0, None),
    # 15: 已复核(reviewed=1, confirmed_code=NULL, 低置信) → 非待复核, 可展示
    ("reviewed_low.jpg", ".jpg", 0, "2026-05-09 08:00:00", None, None,
     1, "SP1", 0.2, "detect", 1, None),
    # 16: confirmed_code 非空但 reviewed=0 → 非待复核(confirmed_code IS NULL 不成立)
    ("confirmed_unreviewed.jpg", ".jpg", 0, "2026-05-08 10:00:00", None,
     None, 1, "SP2", 0.2, "detect", 0, "SP2"),
    # 17: confidence NULL + source='whole' → 待复核(OR 另一支为真)
    ("nullconf_whole.jpg", ".jpg", 0, "2026-05-08 09:00:00", None, None,
     1, "SP5", None, "whole", 0, None),
    # 18: confidence NULL + source='detect' → 谓词求值 NULL, 不在 review_queue
    ("nullconf_detect.jpg", ".jpg", 0, "2026-05-08 08:00:00", None, None,
     1, "SP5", None, "detect", 0, None),
    # 19: reviewed NULL + 低置信 → 谓词 NULL, 不在 review_queue
    ("nullreviewed_low.jpg", ".jpg", 0, "2026-05-07 10:00:00", None, None,
     1, "SP3", 0.2, "detect", None, None),
    # 20: JPG 已挂同名 RAW 附属(raw_path) → 主文件仍是图片, 应返回
    ("paired.jpg", ".jpg", 0, "2026-05-07 09:00:00", None,
     "X:/fake/paired.CR3", 1, "SP1", 0.9, "detect", 0, None),
    # 21..23: 主要鸟种计数用
    ("sp1_more.jpg", ".jpg", 0, "2026-05-06 10:00:00", None, None,
     1, "SP1", 0.9, "detect", 0, None),
    ("sp2_more1.jpg", ".jpg", 0, "2026-05-06 09:00:00", None, None,
     1, "SP2", 0.9, "detect", 0, None),
    ("sp2_more2.jpg", ".jpg", 0, "2026-05-05 10:00:00", None, None,
     1, "SP2", 0.9, "detect", 0, None),
    # 24: 无 exif → taken_at 回落 photos.added_at (与 id 9/10/11 同时间戳)
    ("fallback_added.jpg", ".jpg", 0, None, "2026-05-10 09:00:00", None,
     1, "SP3", 0.9, "detect", 0, None),
]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="bt_share_video_data_"))
    lib = None
    try:
        from app.db import Library, review_pending_sql, species_displayable_sql
        lib = Library(tmp / "lib")
        for code, cn, en, sci in SPECIES:
            lib.conn.execute(
                "INSERT INTO species(code,cn,en,sci) VALUES(?,?,?,?)",
                (code, cn, en, sci))
        lib.conn.commit()

        pid_by_name: dict[str, int] = {}
        name_by_pid: dict[int, str] = {}
        rid_by_name: dict[str, int] = {}
        for idx, spec in enumerate(PHOTOS, 1):
            (name, suffix, is_video, exif_dt, added_at, raw_path,
             rank, code, conf, source, reviewed, confirmed) = spec
            path = str(tmp / "photos" / name)
            pid = lib.add_photo(path, f"{idx:064x}", 1000 + idx,
                                1700000000.0 + idx, 4000, 3000, None)
            pid_by_name[name] = pid
            name_by_pid[pid] = name
            if is_video:
                lib.conn.execute(
                    "UPDATE photos SET is_video=1 WHERE id=?", (pid,))
            if raw_path:
                lib.conn.execute(
                    "UPDATE photos SET raw_path=? WHERE id=?", (raw_path, pid))
            if added_at:
                lib.conn.execute(
                    "UPDATE photos SET added_at=? WHERE id=?", (added_at, pid))
            if exif_dt:
                lib.conn.execute(
                    "INSERT OR REPLACE INTO exif(photo_id,dt_original) "
                    "VALUES(?,?)", (pid, exif_dt))
            if rank is not None:
                cur = lib.conn.execute(
                    "INSERT INTO records(photo_id,species_code,rank,"
                    "confidence,source,reviewed,confirmed_code) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (pid, code, rank, conf, source, reviewed, confirmed))
                if rank == 1:
                    rid_by_name[name] = cur.lastrowid
        # 已有 box_json/eye_json 透传用例(只读): 主鸟记录带框/眼点;
        # rank=2 记录也写框, 验证不会被误当主鸟素材字段返回。
        box_val = "[10, 20, 300, 400]"
        eye_val = "[0.25, 0.35]"
        lib.conn.execute(
            "UPDATE records SET box_json=?, eye_json=? WHERE id=?",
            (box_val, eye_val, rid_by_name["confirmed.jpg"]))
        lib.conn.execute(
            "UPDATE records SET box_json=?, eye_json=? "
            "WHERE photo_id=? AND rank=2",
            ("[1, 2, 3, 4]", "[0.5, 0.5]",
             pid_by_name["only_secondary.jpg"]))
        lib.conn.commit()
        check(lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
              == len(PHOTOS), f"测试库建好: {len(PHOTOS)} 张照片")
        check(lib.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
              == len(SPECIES), f"测试库建好: {len(SPECIES)} 个鸟种")

        all_ids = [pid_by_name[n] for n in
                   [s[0] for s in PHOTOS]]
        shuffled = list(reversed(all_ids))       # 乱序输入, 验证输出排序不依赖输入序
        materials = lib.share_video_materials(shuffled)
        by_pid = {m["photo_id"]: m for m in materials}
        got_ids = [m["photo_id"] for m in materials]

        excluded_names = ["ex_video.mp4", "ex_videoflag.jpg",
                          "ex_videoext.mp4", "ex_raw.CR3", "ex_raw2.ARW"]
        expected_names = [s[0] for s in PHOTOS
                          if s[0] not in excluded_names]
        # 期望返回顺序: taken_at 倒序, 同 taken_at 按 photo_id 升序
        expected_order_names = [
            "confirmed.jpg", "high.jpg", "tie_jpg.jpg", "tie2.jpg",
            "fallback_added.jpg", "low.jpg", "whole.jpg", "conf05.jpg",
            "reviewed_low.jpg", "confirmed_unreviewed.jpg",
            "nullconf_whole.jpg", "nullconf_detect.jpg",
            "nullreviewed_low.jpg", "paired.jpg", "sp1_more.jpg",
            "sp2_more1.jpg", "sp2_more2.jpg", "only_secondary.jpg",
            "no_record.jpg",
        ]
        check(sorted(expected_order_names) == sorted(expected_names),
              "期望顺序覆盖全部应返回照片")
        expected_ids = [pid_by_name[n] for n in expected_order_names]

        # ---------- [1] 不漏无rank=1记录/只有非主鸟记录的照片 ----------
        print("\n[1] 素材查询不漏照片")
        p_no = pid_by_name["no_record.jpg"]
        p_sec = pid_by_name["only_secondary.jpg"]
        check(p_no in by_pid, "无识别记录的照片被返回")
        check(p_sec in by_pid, "只有非主鸟(rank=2)记录的照片被返回")
        check(by_pid[p_no]["eff_code"] == ""
              and by_pid[p_no]["species_displayable"] is False,
              "无记录照片: eff_code='' 且 species_displayable=False")
        check(by_pid[p_sec]["eff_code"] == ""
              and by_pid[p_sec]["species_displayable"] is False,
              "只有非主鸟记录: eff_code='' 且 species_displayable=False")
        sub = lib.share_video_materials(
            [pid_by_name["no_record.jpg"], pid_by_name["only_secondary.jpg"],
             pid_by_name["confirmed.jpg"]])
        check([m["photo_id"] for m in sub] == [
            pid_by_name["confirmed.jpg"],
            pid_by_name["only_secondary.jpg"],
            pid_by_name["no_record.jpg"]],
            "子集查询按 taken_at 倒序返回无记录/非主鸟记录照片")
        check(lib.share_video_materials([]) == [], "空输入返回 []")
        dup = lib.share_video_materials(
            [pid_by_name["high.jpg"], pid_by_name["high.jpg"],
             pid_by_name["confirmed.jpg"]])
        check([m["photo_id"] for m in dup] == [
            pid_by_name["confirmed.jpg"], pid_by_name["high.jpg"]],
            "重复 photo_id 输入去重且不重复返回")

        # ---------- [2] 排除视频与 RAW ----------
        print("\n[2] 排除视频与 RAW")
        for nm in excluded_names:
            check(pid_by_name[nm] not in by_pid,
                  f"排除 {nm} (id={pid_by_name[nm]})")
        check(pid_by_name["ex_video.mp4"] not in by_pid,
              "is_video=1 的 .mp4 被排除")
        check(pid_by_name["ex_videoflag.jpg"] not in by_pid,
              "is_video=1 的 .jpg 按视频排除")
        check(pid_by_name["ex_videoext.mp4"] not in by_pid,
              "is_video=0 但 .mp4 扩展名按视频排除")
        check(pid_by_name["paired.jpg"] in by_pid,
              "挂了 raw_path 的 JPG 主文件保留(排除的是 RAW 文件本身)")
        check(len(materials) == len(expected_ids),
              f"素材总数 {len(materials)} == 期望 {len(expected_ids)}")

        # ---------- [3] 排序 = taken_at 倒序 + photo_id 升序 ----------
        print("\n[3] 素材排序")
        check(got_ids == expected_ids,
              "返回顺序 == taken_at 倒序 + photo_id 升序 (乱序输入)")
        taken = [m["taken_at"] for m in materials]
        check(all(taken[i] >= taken[i + 1] for i in range(len(taken) - 1)),
              "taken_at 非递增")
        tie_ok = True
        for i in range(len(materials) - 1):
            if materials[i]["taken_at"] == materials[i + 1]["taken_at"]:
                if materials[i]["photo_id"] >= materials[i + 1]["photo_id"]:
                    tie_ok = False
        check(tie_ok, "taken_at 相同者 photo_id 升序")
        tie_ids = [m["photo_id"] for m in materials
                   if m["taken_at"] == "2026-05-10 09:00:00"]
        check(tie_ids == [pid_by_name["high.jpg"], pid_by_name["tie_jpg.jpg"],
                          pid_by_name["tie2.jpg"],
                          pid_by_name["fallback_added.jpg"]],
              "tie 组 (exif 09:00 与 added_at 回落 09:00) 按 photo_id 升序")
        check(by_pid[pid_by_name["fallback_added.jpg"]]["taken_at"]
              == "2026-05-10 09:00:00",
              "无 exif 时 taken_at 回落 photos.added_at")

        # ---------- [4] 鸟种判定与 review_queue 一致 ----------
        print("\n[4] 鸟种可展示判定(严格复用 review_queue 口径)")
        legacy_rows = lib.conn.execute(
            "SELECT v.record_id, v.photo_id, v.path, v.confidence, v.source, "
            "  s.code, s.cn, s.en, v.taken_at "
            "FROM v_records v JOIN species s ON s.code=v.eff_code "
            "WHERE v.reviewed=0 AND v.confirmed_code IS NULL "
            "  AND (v.confidence < 0.5 OR v.source='whole') "
            "ORDER BY v.confidence ASC").fetchall()
        legacy = [dict(r) for r in legacy_rows]
        queue = lib.review_queue()
        check([r["record_id"] for r in queue]
              == [r["record_id"] for r in legacy],
              "review_queue 结果与原内联 SQL 完全一致(提取共享片段未改行为)")
        check(review_pending_sql("v") == (
            "v.reviewed=0 AND v.confirmed_code IS NULL "
            "AND (v.confidence < 0.5 OR v.source='whole')"),
            "共享待复核谓词文本与原内联 SQL 一致")
        queue_ids = {r["record_id"] for r in queue}
        expected_pending = {rid_by_name["low.jpg"], rid_by_name["whole.jpg"],
                            rid_by_name["nullconf_whole.jpg"]}
        check(queue_ids == expected_pending,
              "待复核队列 == {低置信, whole推断, confidence NULL+whole}")
        check(rid_by_name["nullconf_detect.jpg"] not in queue_ids,
              "confidence NULL + detect 求值 NULL, 不在待复核队列")
        check(rid_by_name["nullreviewed_low.jpg"] not in queue_ids,
              "reviewed NULL 求值 NULL, 不在待复核队列")
        check(lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?",
            (pid_by_name["only_secondary.jpg"],)).fetchone()[0] == 1
              and by_pid[p_sec]["species_displayable"] is False,
              "仅 rank=2 记录不构成主鸟可展示")

        # 每张有 rank=1 记录的素材: displayable == 该记录不在 review_queue
        pid_to_rid = {pid_by_name[n]: rid for n, rid in rid_by_name.items()}
        consistent = True
        for m in materials:
            rid = pid_to_rid.get(m["photo_id"])
            want = False if rid is None else (rid not in queue_ids)
            if m["species_displayable"] is not want:
                consistent = False
        check(consistent,
              "全部素材 species_displayable == (rank1记录不在 review_queue)")

        cases = [
            ("confirmed.jpg", True, "已确认(低置信+confirmed_code) → 可展示"),
            ("high.jpg", True, "高置信非whole → 可展示"),
            ("low.jpg", False, "低置信未确认 → 待复核不可展示"),
            ("whole.jpg", False, "whole 整图推断 → 待复核不可展示"),
            ("conf05.jpg", True, "置信=0.5 边界 → 非待复核可展示"),
            ("reviewed_low.jpg", True,
             "reviewed=1(已复核, 低置信, 未改种) → 非待复核可展示"),
            ("confirmed_unreviewed.jpg", True, "confirmed_code 非空 → 可展示"),
            ("nullconf_whole.jpg", False,
             "confidence NULL + source='whole' → 待复核不可展示"),
            ("nullconf_detect.jpg", True,
             "confidence NULL + detect → 不在 review_queue → 可展示"),
            ("nullreviewed_low.jpg", True,
             "reviewed NULL → 不在 review_queue → 可展示"),
            ("no_record.jpg", False, "无记录 → 不可展示鸟种"),
            ("only_secondary.jpg", False, "仅非主鸟记录 → 不可展示鸟种"),
        ]
        for nm, want, desc in cases:
            m = by_pid[pid_by_name[nm]]
            check(m["species_displayable"] is want,
                  f"{desc} (got={m['species_displayable']})")

        m8 = by_pid[pid_by_name["confirmed.jpg"]]
        check((m8["eff_code"], m8["cn"], m8["en"], m8["sci"]) == (
            "SP2", "测试鸟乙", "Testus beta", "Testus betaensis"),
            "素材行带 eff_code/中文名/英文名/学名")
        req_keys = {"photo_id", "path", "taken_at", "eff_code",
                    "cn", "en", "sci", "species_displayable",
                    "box_json", "eye_json",
                    "spot_id", "spot_name", "spot_short", "province"}
        check(all(req_keys <= set(m) for m in materials),
              "素材行字段齐全(含只读 box_json/eye_json 与鸟点/省份字段)")
        check(all(isinstance(m["species_displayable"], bool)
                  for m in materials),
              "species_displayable 为 bool")
        check(all(isinstance(m["photo_id"], int)
                  and isinstance(m["path"], str)
                  and isinstance(m["taken_at"], str)
                  and isinstance(m["box_json"], str)
                  and isinstance(m["eye_json"], str)
                  and isinstance(m["spot_name"], str)
                  and isinstance(m["spot_short"], str)
                  and isinstance(m["province"], str)
                  and (m["spot_id"] is None or isinstance(m["spot_id"], int))
                  for m in materials),
              "photo_id=int, path/taken_at/box_json/eye_json/鸟点/省份=str, "
              "spot_id=int|None")
        check(m8["box_json"] == box_val and m8["eye_json"] == eye_val,
              f"素材行只读透传主鸟 box_json/eye_json "
              f"(got={m8['box_json']!r}, {m8['eye_json']!r})")
        check(by_pid[p_no]["box_json"] == "" and by_pid[p_no]["eye_json"] == "",
              "无记录照片 box_json/eye_json 为空串")
        check(by_pid[p_sec]["box_json"] == ""
              and by_pid[p_sec]["eye_json"] == "",
              "只有 rank=2 记录时不用次鸟框/眼点填充主鸟字段")
        row_ro = lib.conn.execute(
            "SELECT box_json, eye_json FROM records WHERE id=?",
            (rid_by_name["confirmed.jpg"],)).fetchone()
        check(row_ro["box_json"] == box_val
              and row_ro["eye_json"] == eye_val
              and lib.conn.execute(
                  "SELECT eye_json FROM records WHERE id=?",
                  (rid_by_name["high.jpg"],)).fetchone()["eye_json"] is None,
              "素材查询只读: box/eye 原文不变且未触发眼点推理写库")

        # ---------- [4b] 鸟点/省份字段(spots/batches 只读 JOIN) ----------
        print("\n[4b] 鸟点/省份字段(spots/batches 只读 JOIN + 缓存)")
        cur = lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) VALUES(?,?,?,?)",
            ("import", "", "CN-SH", 2))
        sh_batch = cur.lastrowid
        cur = lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) VALUES(?,?,?,?)",
            ("import", "", "GLOBAL", 1))
        global_batch = cur.lastrowid
        cur = lib.conn.execute(
            "INSERT INTO spots(name,short_name,city) VALUES(?,?,?)",
            ("南汇魔术林湿地", "南汇魔术林", "上海"))
        spot_full = cur.lastrowid
        cur = lib.conn.execute(
            "INSERT INTO spots(name,short_name,city) VALUES(?,?,?)",
            ("无名鸟点", "", ""))
        spot_noname = cur.lastrowid
        lib.conn.execute(
            "UPDATE photos SET spot_id=?, batch_id=? WHERE id=?",
            (spot_full, sh_batch, pid_by_name["confirmed.jpg"]))
        lib.conn.execute(
            "UPDATE photos SET spot_id=?, batch_id=? WHERE id=?",
            (spot_noname, sh_batch, pid_by_name["high.jpg"]))
        lib.conn.execute(
            "UPDATE photos SET spot_id=?, batch_id=? WHERE id=?",
            (spot_full, global_batch, pid_by_name["no_record.jpg"]))
        lib.conn.commit()

        mats_spot = {m["photo_id"]: m for m in lib.share_video_materials(
            [pid_by_name["confirmed.jpg"], pid_by_name["high.jpg"],
             pid_by_name["no_record.jpg"], pid_by_name["tie_jpg.jpg"]])}
        m_full = mats_spot[pid_by_name["confirmed.jpg"]]
        check(m_full["spot_id"] == spot_full
              and m_full["spot_name"] == "南汇魔术林湿地"
              and m_full["spot_short"] == "南汇魔术林"
              and m_full["province"] == "中国·上海",
              f"鸟点+省份 JOIN: spot_id={m_full['spot_id']}, "
              f"spot_name={m_full['spot_name']!r}, "
              f"spot_short={m_full['spot_short']!r}, "
              f"province={m_full['province']!r}")
        m_noname = mats_spot[pid_by_name["high.jpg"]]
        check(m_noname["spot_id"] == spot_noname
              and m_noname["spot_name"] == "无名鸟点"
              and m_noname["spot_short"] == ""
              and m_noname["province"] == "中国·上海",
              "无简称鸟点: spot_short='' 保留 spot_name, 省份照常显示")
        m_global = mats_spot[pid_by_name["no_record.jpg"]]
        check(m_global["spot_id"] == spot_full
              and m_global["spot_name"] == "南汇魔术林湿地"
              and m_global["province"] == "",
              "region_id=GLOBAL: province='' (不返回「全球」)")
        m_plain = mats_spot[pid_by_name["tie_jpg.jpg"]]
        check(m_plain["spot_id"] is None and m_plain["spot_name"] == ""
              and m_plain["spot_short"] == "" and m_plain["province"] == "",
              "未挂鸟点/无批次: spot_id=None, 其余鸟点/省份字段为空串")

        # region_display 结果做 dict 缓存: 同一 region_id 多行只查一次
        import app.core.regions as _regions
        orig_region_display = _regions.region_display
        rd_calls: list[str] = []

        def _counting_region_display(rid):
            rd_calls.append(str(rid))
            return orig_region_display(rid)

        _regions.region_display = _counting_region_display
        try:
            mats_cache = lib.share_video_materials(
                [pid_by_name["confirmed.jpg"], pid_by_name["high.jpg"],
                 pid_by_name["no_record.jpg"]])
        finally:
            _regions.region_display = orig_region_display
        cache_by_pid = {m["photo_id"]: m for m in mats_cache}
        check(rd_calls == ["CN-SH"]
              and cache_by_pid[pid_by_name["confirmed.jpg"]]["province"]
              == "中国·上海"
              and cache_by_pid[pid_by_name["high.jpg"]]["province"]
              == "中国·上海"
              and cache_by_pid[pid_by_name["no_record.jpg"]]["province"] == "",
              f"region_display dict 缓存: 同一 region 多行仅调用一次 "
              f"(calls={rd_calls})")

        # ---------- [5] 主要鸟种统计 ----------
        print("\n[5] 主要鸟种统计")
        top = lib.share_video_top_species(materials)
        check([t["code"] for t in top] == ["SP2", "SP1", "SP3"],
              f"top3 鸟种按张数降序、同数(均4张)按首次出现 "
              f"(got={[t['code'] for t in top]})")
        check([t["count"] for t in top] == [4, 4, 4],
              f"top3 张数 == [4,4,4] (got={[t['count'] for t in top]})")
        check(all(t["code"] not in ("SP4", "SP5") for t in top),
              "第4名及以后(SP4/SP5 各1张)不进 top3")
        check(top[0]["cn"] == "测试鸟乙" and top[0]["en"] == "Testus beta"
              and top[0]["sci"] == "Testus betaensis",
              "主要鸟种条目带 cn/en/sci")
        # 待复核不参与: low.jpg(SP3) 若被计入, SP3 会变 5 张压过 SP2/SP1
        sp3_from_materials = sum(
            1 for m in materials
            if m["species_displayable"] and m["eff_code"] == "SP3")
        check(sp3_from_materials == 4,
              "待复核的 SP3(low.jpg) 未计入 SP3 照片数")

        def mk(code, disp):
            return {"photo_id": 0, "path": "", "taken_at": "",
                    "eff_code": code, "cn": code, "en": code, "sci": code,
                    "species_displayable": disp}

        crafted = [
            mk("B", True), mk("A", True), mk("C", False), mk("D", True),
            mk("A", True), mk("B", True), mk("E", True), mk("A", False),
        ]
        ctop = lib.share_video_top_species(crafted)
        check([(t["code"], t["count"]) for t in ctop]
              == [("B", 2), ("A", 2), ("D", 1)],
              "手工素材表: 降序/同数(2张)按首次出现(B先于A)/前3/待复核排除")
        check([t["code"] for t in lib.share_video_top_species(crafted, limit=2)]
              == ["B", "A"], "limit=2 生效")
        check(lib.share_video_top_species(crafted, limit=0) == [],
              "limit=0 返回 []")
        check(lib.share_video_top_species([]) == [], "空素材列表返回 []")
        check(lib.share_video_top_species(
            [mk("A", False), mk("A", False)]) == [],
            "全部待复核时无主要鸟种")

        # ---------- 现有函数未被破坏(只读冒烟) ----------
        print("\n[6] 现有函数冒烟(只读)")
        rows = lib.share_card_rows([pid_by_name["confirmed.jpg"],
                                    pid_by_name["no_record.jpg"]])
        check(len(rows) == 1 and rows[0]["eff_code"] == "SP2",
              "share_card_rows 行为不变(rank=1 行, 无记录照片不出行)")
        check(species_displayable_sql("v") == (
            "(CASE WHEN v.reviewed=0 AND v.confirmed_code IS NULL "
            "AND (v.confidence < 0.5 OR v.source='whole') THEN 0 ELSE 1 END)"),
            "species_displayable_sql 基于共享待复核谓词")
    finally:
        if lib is not None:
            try:
                lib.close()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
        check(not tmp.exists(), f"临时测试库已删除: {tmp}")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
