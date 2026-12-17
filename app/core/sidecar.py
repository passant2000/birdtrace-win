# -*- coding: utf-8 -*-
"""标注随文件夹走(0.8-①): 每个被管理文件夹维护一份 `.birdtrace.json`。

对标 BirdyBank `.birdybank.json`。内容按 file_hash 键(改名/搬家不影响):
鸟种记录(含确认码/框/来源)、无鸟标记、评分(rating)、美学分、鸟点(名+坐标)。
  · 写出: 标注变更时标记该文件夹脏, 主窗口定时(3s)与退出时 flush;
          写入合并既有文件里本库不认识的条目(另一台机器导入得更多的照片)。
  · 读回: 导入时按 hash 回填——**已有编辑优先, 旧记录不覆盖**:
          本地已有人工确认/手工记录的照片不动鸟种; 评分/美学/鸟点/无鸟
          只在本地为空时补。
  · 与"引用导入不动原文件"兼容: 目录里只多一个隐藏 json。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from ..i18n import t

SIDECAR_NAME = ".birdtrace.json"
FORMAT = "birdtrace-sidecar/1"
SUPPORTED_MAJOR = 1
HUMAN_SOURCES = ("manual", "rebox")
# 本程序管理的条目字段：这些字段以本库 build_entries 当前值为准（包括被清空
# 的 tags/pick/spot/cp 等），不得从旧 sidecar 回填；其余未知字段才保留。
_KNOWN_ENTRY_KEYS = {
    "file", "content_sha256", "records", "no_bird", "rating",
    "aesthetic", "spot", "pick", "pick_note", "tags", "cp",
}


class SidecarFormatError(ValueError):
    """C7: sidecar format/version 解析失败。"""


def parse_sidecar_format(fmt) -> dict:
    """明确解析 birdtrace-sidecar/<major>[.<minor>]；非法抛 SidecarFormatError。"""
    if not isinstance(fmt, str) or not fmt.startswith("birdtrace-sidecar/"):
        raise SidecarFormatError("bad or missing format")
    ver = fmt[len("birdtrace-sidecar/"):]
    if not re.fullmatch(r"\d+(?:\.\d+)?", ver):
        raise SidecarFormatError("invalid format version: %r" % ver)
    parts = ver.split(".")
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0
    return {"format": fmt, "major": major, "minor": minor,
            "supported": major == SUPPORTED_MAJOR}


def sidecar_path(folder: str | Path) -> Path:
    return Path(folder) / SIDECAR_NAME


def read_sidecar_detailed(folder: str | Path) -> dict:
    """P1-04: 三态读取 sidecar。

    返回 {status, photos, raw_bytes, error}：
      - missing: 文件不存在（可新建）；
      - empty: 文件存在且为空白（有效空文件）；
      - ok: 合法 JSON 且 format/photos 结构合法；
      - corrupt: JSON 解析失败 / 顶层格式错误 / photos 结构错误；
      - unreadable: 权限或 I/O 读取失败。
    corrupt/unreadable 绝不转换为空 dict 供导出覆盖。
    """
    p = sidecar_path(folder)
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return {"status": "missing", "photos": {}, "raw_bytes": None,
                "error": ""}
    except OSError as exc:
        return {"status": "unreadable", "photos": {}, "raw_bytes": None,
                "error": str(exc)}
    if not raw.strip():
        return {"status": "empty", "photos": {}, "raw_bytes": raw,
                "error": ""}
    try:
        text = raw.decode("utf-8")
        obj = json.loads(text)
    except (UnicodeDecodeError, ValueError) as exc:
        return {"status": "corrupt", "photos": {}, "raw_bytes": raw,
                "error": str(exc)}
    if not isinstance(obj, dict):
        return {"status": "corrupt", "photos": {}, "raw_bytes": raw,
                "error": "root is not an object"}
    fmt = obj.get("format")
    try:
        parsed = parse_sidecar_format(fmt)
    except SidecarFormatError as exc:
        return {"status": "corrupt", "photos": {}, "raw_bytes": raw,
                "error": str(exc)}
    if not parsed["supported"]:
        return {"status": "unsupported_version", "photos": {},
                "raw_bytes": raw,
                "error": "unsupported sidecar major version %d (%s)"
                         % (parsed["major"], parsed["format"]),
                "format": parsed["format"], "major": parsed["major"],
                "doc": obj}
    photos = obj.get("photos")
    if not isinstance(photos, dict):
        return {"status": "corrupt", "photos": {}, "raw_bytes": raw,
                "error": "photos is not an object"}
    for k, v in photos.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            return {"status": "corrupt", "photos": {}, "raw_bytes": raw,
                    "error": "photos contains invalid entry"}
    return {"status": "ok", "photos": photos, "raw_bytes": raw, "error": "",
            "format": parsed["format"], "major": parsed["major"],
            "minor": parsed["minor"], "doc": obj}


def read_sidecar(folder: str | Path) -> dict:
    """读文件夹的 sidecar → {hash: entry}; 无文件/坏文件 → {}（兼容入口）。

    需要区分损坏/不可读时使用 read_sidecar_detailed；导出路径必须使用
    detailed，损坏文件不得被当作空 Sidecar 覆盖。
    """
    st = read_sidecar_detailed(folder)
    if st["status"] in ("ok", "empty"):
        return dict(st["photos"])
    return {}


def _preserve_corrupt_sidecar(lib, folder: str | Path, state: dict) -> None:
    """把损坏/不可读的 .birdtrace.json 诊断副本另存到图库恢复目录；原文件不动。"""
    try:
        from .diagnostic_store import preserve_corrupt_evidence
        root = getattr(lib, "root", None)
        if root is None:
            return
        src = sidecar_path(folder)
        preserve_corrupt_evidence(
            root, src, state.get("raw_bytes"), state.get("error") or "corrupt")
    except Exception:
        pass


class SidecarEntryValidationError(ValueError):
    """Sidecar 照片条目字段/类型校验失败（写库前整体拒绝）。"""


def validate_entry(entry: dict) -> None:
    """P1-06: 在写数据库前完整校验照片条目字段和类型。"""
    errs: list[str] = []
    if not isinstance(entry, dict):
        raise SidecarEntryValidationError("entry is not an object")
    records = entry.get("records")
    if records is not None and not isinstance(records, list):
        errs.append("records: expected list")
    else:
        for i, r in enumerate(records or []):
            if not isinstance(r, dict):
                errs.append("records[%d]: expected object" % i)
                continue
            for k in ("code", "confirmed", "source"):
                v = r.get(k)
                if v is not None and not isinstance(v, str):
                    errs.append("records[%d].%s: expected string" % (i, k))
            rk = r.get("rank")
            if rk is not None and (isinstance(rk, bool)
                                   or not isinstance(rk, (int, float))
                                   or (isinstance(rk, float) and not rk.is_integer())):
                errs.append("records[%d].rank: expected integer" % i)
            conf = r.get("confidence")
            if conf is not None and (isinstance(conf, bool)
                                     or not isinstance(conf, (int, float))):
                errs.append("records[%d].confidence: expected number" % i)
            rev = r.get("reviewed")
            if rev is not None and (isinstance(rev, bool)
                                    or not isinstance(rev, int)):
                errs.append("records[%d].reviewed: expected integer" % i)
            box = r.get("box")
            if box is not None and not isinstance(box, (dict, list)):
                errs.append("records[%d].box: expected object/list/null" % i)
            top5 = r.get("top5")
            if top5 is not None and not isinstance(top5, (list, dict)):
                errs.append("records[%d].top5: expected list/object/null" % i)
            eye = r.get("eye")
            if eye is not None and not isinstance(eye, (list, dict)):
                errs.append("records[%d].eye: expected list/object/null" % i)
    nb = entry.get("no_bird")
    if nb is not None and not isinstance(nb, bool):
        errs.append("no_bird: expected boolean")
    rating = entry.get("rating")
    if rating is not None and (isinstance(rating, bool)
                               or not isinstance(rating, int)
                               or not (0 <= rating <= 5)):
        errs.append("rating: expected integer 0..5")
    aesthetic = entry.get("aesthetic")
    if aesthetic is not None and (isinstance(aesthetic, bool)
                                  or not isinstance(aesthetic, (int, float))):
        errs.append("aesthetic: expected number/null")
    spot = entry.get("spot")
    if spot is not None:
        if not isinstance(spot, dict):
            errs.append("spot: expected object/null")
        else:
            if "name" in spot and spot["name"] is not None \
                    and not isinstance(spot["name"], str):
                errs.append("spot.name: expected string")
            for k in ("lat", "lon"):
                if spot.get(k) is not None and (
                        isinstance(spot.get(k), bool)
                        or not isinstance(spot.get(k), (int, float))):
                    errs.append("spot.%s: expected number/null" % k)
            for k in ("note", "city"):
                if spot.get(k) is not None and not isinstance(spot.get(k), str):
                    errs.append("spot.%s: expected string/null" % k)
    for k in ("pick", "pick_note"):
        if entry.get(k) is not None and not isinstance(entry.get(k), str):
            errs.append("%s: expected string" % k)
    tags = entry.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or not all(
                isinstance(x, str) for x in tags):
            errs.append("tags: expected list of strings")
    cp = entry.get("cp")
    if cp is not None and not isinstance(cp, (str, dict, list)):
        errs.append("cp: expected string/object/list/null")
    if errs:
        raise SidecarEntryValidationError("; ".join(errs[:20]))


def _hide(path: Path):
    """Windows 设隐藏属性(点开头在 Windows 不算隐藏); 失败忽略。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs != -1 and not (attrs & 0x2):
            ctypes.windll.kernel32.SetFileAttributesW(str(path), attrs | 0x2)
    except Exception:
        pass


def _write_atomic(path: Path, text: str):
    # 唯一临时名(0.8.7加固): 固定".tmp"在并发写同目录时会互相覆盖
    import uuid
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    # 隐藏文件 os.replace 在 Windows 上可能报 PermissionError: 先去隐藏再替换
    if os.name == "nt" and path.exists():
        try:
            import ctypes
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            if attrs != -1 and attrs & 0x2:
                ctypes.windll.kernel32.SetFileAttributesW(str(path), attrs & ~0x2)
        except Exception:
            pass
    os.replace(tmp, path)
    _hide(path)


def build_entries(lib, folder: str) -> dict[str, dict]:
    """本库中位于 folder 的照片 → {hash: entry}。"""
    rows = lib.conn.execute(
        "SELECT p.id, p.path, p.file_hash, p.strong_hash, "
        "  p.rating, p.rec_fail, p.aesthetic, "
        "  p.pick, p.pick_note, p.cp_json, "
        "  p.spot_id, s.name AS spot_name, s.lat AS spot_lat, s.lon AS spot_lon, "
        "  s.note AS spot_note, s.city AS spot_city "
        "FROM photos p LEFT JOIN spots s ON s.id=p.spot_id").fetchall()
    key = os.path.normcase(os.path.normpath(folder))
    out: dict[str, dict] = {}
    for r in rows:
        if os.path.normcase(os.path.normpath(os.path.dirname(r["path"]))) != key:
            continue
        recs = lib.conn.execute(
            "SELECT r.species_code, r.confirmed_code, r.rank, r.confidence, "
            "  r.source, r.box_json, r.top5_json, r.reviewed, r.eye_json, "
            "  COALESCE(sp.cn, sp.en) AS name "
            "FROM records r LEFT JOIN species sp "
            "  ON sp.code=COALESCE(r.confirmed_code, r.species_code) "
            "WHERE r.photo_id=? ORDER BY r.rank", (r["id"],)).fetchall()
        records = []
        for rec in recs:
            try:
                box = json.loads(rec["box_json"]) if rec["box_json"] else None
            except ValueError:
                box = None
            try:
                top5 = json.loads(rec["top5_json"]) if rec["top5_json"] else None
            except ValueError:
                top5 = None
            try:
                eye = json.loads(rec["eye_json"]) if rec["eye_json"] else None
            except ValueError:
                eye = None
            records.append({
                "code": rec["species_code"], "confirmed": rec["confirmed_code"],
                "name": rec["name"], "rank": rec["rank"],
                "confidence": rec["confidence"], "source": rec["source"],
                "reviewed": int(rec["reviewed"] or 0), "box": box,
                "top5": top5, "eye": eye})
        entry = {
            "file": os.path.basename(r["path"]),
            "content_sha256": (r["strong_hash"] if "strong_hash" in r.keys() else None),
            "records": records,
            "no_bird": bool(not records and (r["rec_fail"] or 0) >= 3),
            "rating": int(r["rating"] or 0),
            "aesthetic": r["aesthetic"],
            "spot": ({"name": r["spot_name"], "lat": r["spot_lat"],
                      "lon": r["spot_lon"], "note": r["spot_note"] or "",
                      "city": r["spot_city"] or ""}
                     if r["spot_id"] else None),
        }
        # 选片三态(1.0冲刺⑨): 非空才写, 旧版本读到未知字段会保留不清
        if r["pick"]:
            entry["pick"] = r["pick"]
            if r["pick_note"]:
                entry["pick_note"] = r["pick_note"]
        # 自定义标签(1.0冲刺⑭): 随文件夹走(多机互通); 作品集是库内
        # 策展语义不进sidecar(两机同改冲突面大, 1.0不跨机)
        tags = [t2["name"] for t2 in lib.conn.execute(
            "SELECT t.name FROM tags t JOIN photo_tags pt ON pt.tag_id=t.id "
            "WHERE pt.photo_id=? ORDER BY t.name", (r["id"],)).fetchall()]
        if tags:
            entry["tags"] = tags
        # 照片级版权覆盖(1.0冲刺⑰): 覆盖/清空三态原样随文件夹走
        cp = r["cp_json"] if "cp_json" in r.keys() else None
        if cp:
            entry["cp"] = cp
        out[r["file_hash"]] = entry
    return out


def export_folder(lib, folder: str | Path) -> Path | None:
    """写出/更新 folder 的 sidecar(合并既有文件中本库不认识的条目)。
    文件夹不可写/盘离线/写入失败 → None(调用方保留脏标记)。
    P1-04: 既有 sidecar 损坏/不可读时保留原件并另存诊断副本，返回 None，
    绝不把它当空 Sidecar 覆盖。"""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    state = read_sidecar_detailed(folder)
    if state["status"] in ("corrupt", "unreadable"):
        _preserve_corrupt_sidecar(lib, folder, state)
        return None
    if state["status"] == "unsupported_version":
        # C7: 未知 major 版本不得按旧格式重写/降级；原件完整保留。
        return None
    mine = build_entries(lib, str(folder))
    existing = state["photos"] if state["status"] in ("ok", "empty") else {}
    # C7: 保留已有 sidecar 条目里的未知字段（不丢弃第三方/新版本字段）
    for h, entry in list(mine.items()):
        old = existing.get(h)
        if isinstance(old, dict):
            comb = {k: v for k, v in old.items()
                    if k not in entry and k not in _KNOWN_ENTRY_KEYS}
            comb.update(entry)
            mine[h] = comb
    # P1-11: 同一文件名若因 XMP/元数据写回导致 hash 变化，移除旧的同文件 hash 项，
    # 避免 Sidecar 同时保留新旧身份造成回填歧义。
    mine_files = {str((e or {}).get("file") or "") for e in mine.values()}
    mine_files.discard("")
    merged = {h: e for h, e in existing.items()
              if h not in mine
              and str((e or {}).get("file") or "") not in mine_files}
    merged.update(mine)
    if not merged:
        return folder
    from ..version import VERSION
    old_doc = state.get("doc") if isinstance(state.get("doc"), dict) else {}
    doc = dict(old_doc)
    fmt_out = FORMAT
    if state["status"] == "ok" and isinstance(state.get("format"), str):
        fmt_out = state["format"]
    doc.update({"format": fmt_out, "app": f"BirdTrace {VERSION}",
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "photos": merged})
    try:
        _write_atomic(sidecar_path(folder),
                      json.dumps(doc, ensure_ascii=False, indent=1))
    except OSError:
        return None
    return sidecar_path(folder)


def _has_human_edit(lib, photo_id: int) -> bool:
    row = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id=? AND "
        "(confirmed_code IS NOT NULL OR source IN (?,?))",
        (photo_id, *HUMAN_SOURCES)).fetchone()
    return bool(row and row[0])


def _resolve_spot(lib, spot: dict) -> int | None:
    name = (spot or {}).get("name")
    if not name:
        return None
    row = lib.conn.execute("SELECT id FROM spots WHERE name=?", (name,)).fetchone()
    if row:
        return row["id"]
    lat, lon = spot.get("lat"), spot.get("lon")
    if lat is not None and lon is not None:
        near, _d = lib.nearest_spot(float(lat), float(lon), max_m=50.0)
        if near:
            return near["id"]
    return lib.create_spot(name, lat, lon, spot.get("note") or "",
                           city=spot.get("city") or "")


def _filter_recognized_records(conn, recs: list) -> dict:
    """A11: 先筛选当前物种库可识别的记录，再交给写库逻辑。

    返回 recognized=[(record, use_code, use_conf, original_rank)]（按 rank 排序
    且同 rank 去重），skipped=未识别条目数，unrecognized_codes=无法识别的
    code/confirmed 列表。不修改数据库。
    """
    codes = set()
    for r in recs or []:
        if not isinstance(r, dict):
            continue
        for key in ("code", "confirmed"):
            c = r.get(key)
            if isinstance(c, str) and c:
                codes.add(c)
    valid: set[str] = set()
    code_list = sorted(codes)
    for i in range(0, len(code_list), 400):
        chunk = code_list[i:i + 400]
        q = ",".join("?" * len(chunk))
        for row in conn.execute(
                f"SELECT code FROM species WHERE code IN ({q})", chunk):
            try:
                valid.add(row["code"])
            except Exception:
                valid.add(row[0])
    candidates = []
    skipped = 0
    unrecognized: list[str] = []
    for r in recs or []:
        if not isinstance(r, dict):
            skipped += 1
            continue
        code = r.get("code")
        conf = r.get("confirmed")
        use_code = None
        use_conf = None
        if isinstance(code, str) and code in valid:
            use_code = code
            use_conf = conf if isinstance(conf, str) and conf in valid else None
        elif isinstance(conf, str) and conf in valid:
            use_code = conf
            use_conf = conf
        else:
            skipped += 1
            for c in (code, conf):
                if isinstance(c, str) and c and c not in valid \
                        and c not in unrecognized:
                    unrecognized.append(c)
            continue
        rk = r.get("rank")
        if isinstance(rk, bool) or not isinstance(rk, (int, float)):
            rk = None
        candidates.append((r, use_code, use_conf, rk))

    def _rank_key(item):
        rk = item[3]
        return float(rk) if rk is not None and rk != 0 else 99.0

    candidates.sort(key=_rank_key)
    seen_ranks: set = set()
    recognized = []
    for r, use_code, use_conf, rk in candidates:
        ri = int(rk or 0)
        if ri in seen_ranks:
            continue
        seen_ranks.add(ri)
        recognized.append((r, use_code, use_conf, ri))
    return {"recognized": recognized, "skipped": skipped,
            "unrecognized_codes": unrecognized}


def apply_entry(lib, photo_id: int, entry: dict) -> dict:
    """把 sidecar 条目回填到本地照片(已有编辑优先)。返回各字段是否应用。

    P1-06: 写库前完整校验字段/类型；整条回填放在独立 SAVEPOINT 中，
    任一异常回滚该照片的全部 Sidecar 修改（不影响照片导入与其他照片），
    成功后才提交本条的修改。
    A11: 先筛选物种库可识别记录；没有任何可识别记录时保留原有非人工标注，
    返回 unsupported/unrecognized 明确结果与诊断信息，绝不清空原标注。
    """
    validate_entry(entry)
    done = {"records": False, "no_bird": False, "rating": False,
            "aesthetic": False, "spot": False, "pick": False, "tags": False,
            "records_status": "none", "unsupported": False,
            "unrecognized": False, "unrecognized_codes": [],
            "records_skipped": 0}
    import uuid as _uuid
    conn = lib.conn
    sp = "sidecar_apply_%s" % _uuid.uuid4().hex[:12]
    conn.execute("SAVEPOINT %s" % sp)
    try:
        p = lib.conn.execute(
            "SELECT rating, rec_fail, aesthetic, spot_id, pick, cp_json "
            "FROM photos WHERE id=?", (photo_id,)).fetchone()
        if not p:
            conn.execute("RELEASE %s" % sp)
            return done
        n_local = lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?", (photo_id,)).fetchone()[0]
        recs = entry.get("records") or []
        if recs and not _has_human_edit(lib, photo_id):
            filt = _filter_recognized_records(conn, recs)
            recognized = filt["recognized"]
            skipped = filt["skipped"]
            unrec = filt["unrecognized_codes"]
            done["records_skipped"] = skipped
            done["unrecognized_codes"] = list(unrec)
            if not recognized:
                # A11: 没有任何可安全应用的新记录 → 不清空原标注，明确返回
                done["records_status"] = "unrecognized"
                done["unrecognized"] = True
                done["unsupported"] = True
                done["diagnostic"] = (
                    "sidecar records have no species code recognized by the "
                    "current species library: %s"
                    % (", ".join(unrec) if unrec else "(none)"))
            else:
                if n_local:
                    lib.conn.execute(
                        "DELETE FROM records WHERE photo_id=?", (photo_id,))
                for i, (r, use_code, use_conf, _rk) in enumerate(recognized, 1):
                    lib.conn.execute(
                        "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
                        "box_json,top5_json,reviewed,confirmed_code,eye_json) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (photo_id, use_code, i, float(r.get("confidence") or 0),
                         r.get("source") or "sidecar", json.dumps(r.get("box")),
                         json.dumps(r.get("top5")) if r.get("top5") else None,
                         int(r.get("reviewed") or 0),
                         use_conf,
                         json.dumps(r.get("eye")) if r.get("eye") else None))
                done["records"] = True
                done["records_status"] = "partial" if skipped else "applied"
                done["unrecognized"] = bool(skipped)
                done["unsupported"] = False
                if skipped:
                    done["diagnostic"] = (
                        "some sidecar records were skipped: %d record(s), "
                        "unrecognized species codes: %s"
                        % (skipped, ", ".join(unrec) if unrec else "(none)"))
                lib.conn.execute("UPDATE photos SET rec_fail=0, cand_json=NULL "
                                 "WHERE id=?", (photo_id,))
        elif recs:
            # 人工确认/手工记录优先：保留现有标注，不因 Sidecar 覆盖
            done["records_status"] = "human_kept"
            filt = _filter_recognized_records(conn, recs)
            done["unrecognized_codes"] = list(filt["unrecognized_codes"])
            done["records_skipped"] = filt["skipped"]
        elif entry.get("no_bird") and not n_local and (p["rec_fail"] or 0) < 3:
            lib.conn.execute("UPDATE photos SET rec_fail=3 WHERE id=?", (photo_id,))
            done["no_bird"] = True
        if entry.get("rating") and not (p["rating"] or 0):
            lib.conn.execute("UPDATE photos SET rating=? WHERE id=?",
                             (int(entry["rating"]), photo_id))
            done["rating"] = True
        # 选片三态(1.0冲刺⑨): 已有编辑优先——本地已标记不动, 空才补
        # (与rating同款; note只在pick应用时随行)
        if entry.get("pick") and not (p["pick"] or ""):
            lib.conn.execute(
                "UPDATE photos SET pick=?, pick_note=? WHERE id=?",
                (entry["pick"], entry.get("pick_note") or "", photo_id))
            done["pick"] = True
        # 标签(1.0冲刺⑭): 本地无标签时才回填(已有编辑优先——本地已打标
        # 的照片不吃机器B的标签集)
        if entry.get("tags") and not lib.conn.execute(
                "SELECT 1 FROM photo_tags WHERE photo_id=? LIMIT 1",
                (photo_id,)).fetchone():
            for name in entry["tags"]:
                tid = lib.tag_create(str(name))
                lib.conn.execute(
                    "INSERT OR IGNORE INTO photo_tags(photo_id, tag_id) "
                    "VALUES(?,?)", (photo_id, tid))
            done["tags"] = True
        # 照片级版权覆盖(1.0冲刺⑰): 本地未设置过才回填(已有编辑优先)
        if entry.get("cp") and not (p["cp_json"] if "cp_json" in p.keys()
                                   else None):
            lib.conn.execute("UPDATE photos SET cp_json=? WHERE id=?",
                             (entry["cp"], photo_id))
            done["cp"] = True
        if entry.get("aesthetic") is not None and p["aesthetic"] is None:
            lib.conn.execute("UPDATE photos SET aesthetic=? WHERE id=?",
                             (float(entry["aesthetic"]), photo_id))
            done["aesthetic"] = True
        if entry.get("spot") and p["spot_id"] is None:
            sid = _resolve_spot(lib, entry["spot"])
            if sid:
                lib.conn.execute("UPDATE photos SET spot_id=? WHERE id=?",
                                 (sid, photo_id))
                done["spot"] = True
    except BaseException:
        try:
            conn.execute("ROLLBACK TO %s" % sp)
            conn.execute("RELEASE %s" % sp)
        except Exception:
            pass
        raise
    # 成功路径必须 RELEASE + commit（A4：待办移除前要求本条 DB 已提交）。
    # 注意：内部 create_spot/tag_create 等兼容 helper 可能自行 commit 使
    # SAVEPOINT 已不存在，此时忽略 RELEASE 失败并仍提交/确认落库。
    try:
        conn.execute("RELEASE %s" % sp)
    except Exception:
        pass
    conn.commit()
    return done


def _partial_result(pid, fh, src_dir, done) -> dict:
    codes = list(done.get("unrecognized_codes") or [])
    skipped = int(done.get("records_skipped") or 0)
    diag = done.get("diagnostic") or (
        "partially restored sidecar records; skipped %d record(s); "
        "unrecognized species codes: %s"
        % (skipped, ", ".join(codes) if codes else "(none)"))
    return {"photo_id": int(pid), "file_hash": fh, "folder": str(src_dir),
            "unrecognized_codes": codes, "records_skipped": skipped,
            "diagnostic": diag}


def _failed_records_result(pid, fh, src_dir, done) -> dict:
    codes = list(done.get("unrecognized_codes") or [])
    return {
        "photo_id": int(pid), "file_hash": fh, "folder": str(src_dir),
        "error": "unrecognized sidecar species codes: %s"
                 % (", ".join(codes) or "(none)"),
        "unrecognized_codes": codes,
        "records_skipped": int(done.get("records_skipped") or 0),
        "diagnostic": done.get("diagnostic") or "",
    }


def _apply_import_sidecar_item(lib, pid, fh, src_dir, cache, out):
    """回填单条导入照片的 Sidecar；更新 out 统计并返回 (outcome, error)。

    outcome: "applied"（已提交，含无记录但其他字段/无操作）|
             "noop"（源目录无 sidecar/无对应 hash，可视为完成）|
             "failed"（校验失败/写入异常/全未知记录，待办需保留）。
    """
    key = os.path.normcase(os.path.normpath(str(src_dir)))
    if key not in cache:
        st = read_sidecar_detailed(src_dir)
        cache[key] = st
        if st["status"] == "ok" and st["photos"]:
            out["folders"] += 1
    st = cache[key]
    if st["status"] != "ok":
        if st["status"] == "missing" and not os.path.isdir(str(src_dir)):
            err = "source folder missing or unavailable: %s" % src_dir
            out["failed"].append({"photo_id": int(pid), "file_hash": fh,
                                  "folder": str(src_dir), "error": err})
            return "failed", err
        if st["status"] in ("missing", "empty"):
            return "noop", ""
        err = "sidecar %s: %s" % (st["status"], st.get("error") or "")
        out["failed"].append({"photo_id": int(pid), "file_hash": fh,
                              "folder": str(src_dir), "error": err})
        return "failed", err
    entry = st["photos"].get(fh)
    if not entry:
        return "noop", ""
    # P2-01: 跨机器回填若有强哈希则核对当前文件完整内容，防止快速指纹碰撞
    exp_strong = entry.get("content_sha256") if isinstance(entry, dict) else None
    if exp_strong:
        try:
            rowp = lib.conn.execute(
                "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
            from .. import media as _media
            actual = _media.strong_file_hash(rowp["path"]) if rowp else ""
            if actual != exp_strong:
                err = "content_sha256 mismatch (strong verification failed)"
                out["failed"].append({
                    "photo_id": int(pid), "file_hash": fh,
                    "folder": str(src_dir), "error": err})
                return "failed", err
        except OSError as exc:
            err = "strong verification failed: %s" % exc
            out["failed"].append({
                "photo_id": int(pid), "file_hash": fh,
                "folder": str(src_dir), "error": err})
            return "failed", err
    try:
        done = apply_entry(lib, pid, entry)
    except Exception as exc:
        try:
            if lib.conn.in_transaction:
                lib.conn.rollback()
        except Exception:
            pass
        err = str(exc)
        out["failed"].append({
            "photo_id": int(pid), "file_hash": fh,
            "folder": str(src_dir), "error": err})
        return "failed", err
    outcome = "applied"
    err = ""
    if done["records"]:
        out["restored"] += 1
        if done.get("records_status") == "partial" \
                or done.get("unrecognized"):
            out["partial"].append(
                _partial_result(pid, fh, src_dir, done))
    elif done.get("unsupported"):
        res = _failed_records_result(pid, fh, src_dir, done)
        out["failed"].append(res)
        outcome = "failed"
        err = res.get("error") or "unrecognized sidecar species codes"
    if done["spot"]:
        out["spots"] += 1
    return outcome, err


def apply_for_imports(lib, items: list[tuple[int, str, str]] | None = None) -> dict:
    """导入后回填 Sidecar。

    - items 显式给出：[(photo_id, file_hash, 源文件夹)]（兼容旧调用/测试），
      逐条回填并返回统计。
    - items=None（A4 主链路）：消费持久待办 settings.sidecar_import_pending；
      每条先 apply_entry 提交 DB（已有编辑优先/SAVEPOINT 语义不变），成功且
      提交后才批量从待办移除并持久化；失败的保留待办并累积 attempts/
      last_error。返回 {"restored", "spots", "folders", "failed", "partial"}。
    单条校验/写入失败只回滚该条并记录 photo_id/原因，不中断其他照片。
    R2: 部分识别/全部未知/未知 major 都保留可诊断结果供导入界面展示。"""
    cache: dict[str, dict] = {}
    out = {"restored": 0, "spots": 0, "folders": 0, "failed": [],
           "partial": []}
    if items is not None:
        for pid, fh, src_dir in items:
            _apply_import_sidecar_item(lib, pid, fh, src_dir, cache, out)
        return out

    loader = getattr(lib, "_sidecar_import_pending_load", None)
    if not callable(loader):
        return out
    try:
        pending = loader()
    except Exception as exc:
        out["failed"].append({
            "photo_id": None, "file_hash": "", "folder": "",
            "error": "pending import sidecar state unknown: %s" % exc})
        return out
    if not pending:
        return out

    remover = getattr(lib, "_sidecar_import_pending_remove", None)
    marker = getattr(lib, "_sidecar_import_pending_mark_failed", None)
    done_batch: list[dict] = []
    failed_batch: list[dict] = []
    PENDING_BATCH = 64

    def _flush_done():
        nonlocal done_batch
        if not done_batch:
            return
        batch = done_batch
        done_batch = []
        if not callable(remover):
            out["failed"].append({
                "photo_id": None, "file_hash": "", "folder": "",
                "error": "pending removal unavailable"})
            return
        try:
            remover(batch, commit=True)
        except Exception as exc:
            # 不移除则待办仍保留；条目已提交，下次幂等重放不丢不重。
            out["failed"].append({
                "photo_id": None, "file_hash": "", "folder": "",
                "error": "pending removal failed: %s" % exc})

    for item in pending:
        try:
            pid = int(item["photo_id"])
            fh = str(item["file_hash"])
            src_dir = str(item["source_folder"])
        except Exception as exc:
            out["failed"].append({
                "photo_id": None, "file_hash": "", "folder": "",
                "error": "invalid pending import entry: %s" % exc})
            continue
        outcome, err = _apply_import_sidecar_item(
            lib, pid, fh, src_dir, cache, out)
        if outcome in ("applied", "noop"):
            done_batch.append({"photo_id": pid, "file_hash": fh,
                               "source_folder": src_dir})
            if len(done_batch) >= PENDING_BATCH:
                _flush_done()
        else:
            failed_batch.append({"photo_id": pid, "file_hash": fh,
                                 "source_folder": src_dir,
                                 "error": err or "failed"})
    _flush_done()
    if failed_batch and callable(marker):
        try:
            marker(failed_batch, commit=True)
        except Exception as exc:
            out["failed"].append({
                "photo_id": None, "file_hash": "", "folder": "",
                "error": "pending failure mark failed: %s" % exc})
    return out


def process_pending_imports(lib, notices=None) -> dict:
    """启动恢复入口（A4）：处理残留 sidecar_import_pending，幂等续做。

    状态未知（JSON 损坏/结构非法）时保留原值+诊断证据并提示，不静默清空；
    失败条目保留待办并累积 attempts/last_error，后续启动继续重试。
    """
    notices = notices if notices is not None else []
    state_fn = getattr(lib, "_sidecar_import_pending_load_state", None)
    if not callable(state_fn):
        return {"restored": 0, "spots": 0, "folders": 0, "failed": [],
                "partial": [], "skipped": True}
    try:
        st = state_fn()
    except Exception as exc:
        notices.append(t("无法确认导入 Sidecar 待办状态（保留原值）：%s",
                         "Cannot confirm pending import Sidecar state "
                         "(original value kept): %s") % exc)
        return {"restored": 0, "spots": 0, "folders": 0,
                "failed": [{"photo_id": None, "file_hash": "", "folder": "",
                            "error": "pending state unknown: %s" % exc}],
                "partial": []}
    if st.get("status") == "unknown":
        notices.append(t("导入 Sidecar 待办状态无法确认（已保留原值/诊断证据）：%s",
                         "Pending import Sidecar state cannot be confirmed "
                         "(original value and evidence preserved): %s")
                       % (st.get("error") or "unknown"))
        return {"restored": 0, "spots": 0, "folders": 0,
                "failed": [{"photo_id": None, "file_hash": "", "folder": "",
                            "error": "pending state unknown: %s"
                                     % (st.get("error") or "unknown")}],
                "partial": []}
    if st.get("status") == "clean":
        return {"restored": 0, "spots": 0, "folders": 0, "failed": [],
                "partial": []}
    res = apply_for_imports(lib)
    if res.get("failed"):
        notices.append(t("上次导入仍有 %d 条 Sidecar 标注未回填（待办已保留，稍后重试）",
                         "Sidecar annotations from the previous import still "
                         "have %d item(s) not restored (pending kept for retry)")
                       % len(res["failed"]))
    return res
