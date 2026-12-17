# -*- coding: utf-8 -*-
"""导出向导核心(0.8-④): 范围筛选 + 复制/原地重命名 两种执行计划。

原则(用户定):
  · 导出本质 = 复制 + 重命名; 「原地重命名」= 只改名不复制不移动,
    库里 path 同步按 file_hash 更新(缩略图/识别记录/时间线不受影响)。
  · 重名安全编号绝不覆盖; RAW+JPG 同名对(如 DSC05868.ARW/.jpg)成对处理;
  · 鸟种名等里的非法字符(\\ / : * ? " < > |)清洗;
  · 与标注随文件夹走兼容: sidecar 按 file_hash 键, 改名不影响(改名后
    标脏目录由调用方 flush, 新旧目录各得一份)。
  · B3 EXP-001/EXP-002/RAW-001: 真实落盘路径接入 ops_journal
    (rename_batch / copy_export)，无覆盖落定 + 身份/哈希校验 + 崩溃恢复。
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import uuid
from pathlib import Path

from ..i18n import t
from . import db_safety as S
from . import ops_journal as J

RAW_EXTS = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".orf", ".rw2",
            ".dng", ".pef", ".srw", ".kdc", ".dcr"}
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif",
            ".tiff", ".bmp", ".avif"}
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_component(s: str, fallback: str | None = None) -> str:
    """路径段安全化: 非法字符→下划线, 去首尾空格点; 空回退。"""
    out = ILLEGAL.sub("_", (s or "").strip()).strip(". ")
    return out or (fallback or t("未命名", "Unnamed"))


def fmt_stem(template: str, date: str, name: str, seq: int) -> str:
    """'2026-05-01_鸲姬鹟_0001' 风格; seq 从1起, 4位补零。"""
    return f"{date}_{safe_component(name)}_{seq:04d}"


def select_range(lib, date_from: str | None = None,
                 date_to: str | None = None, code: str | None = None,
                 spot_id: int | None = None, rated_only: bool = False,
                 pick_filter: str | None = None,
                 collection_id: int | None = None
                 ) -> list[dict]:
    """导出范围 → [{photo_id, path, eff_code, name(cn), en, taken_at}] 按时间升序。
    collection_id(UI重设计c4): 限定作品集范围(只读筛选)。"""
    sql = (
        "SELECT DISTINCT v.photo_id, p.path, v.eff_code, "
        "  COALESCE(s.cn, s.en, v.eff_code) AS name, s.en AS en_name, "
        "  COALESCE(e.dt_original, p.added_at) AS taken_at, p.rating, "
        "  p.spot_id, sp.name AS spot_name, v.confidence "
        "FROM v_records v "
        "JOIN photos p ON p.id=v.photo_id "
        "LEFT JOIN species s ON s.code=v.eff_code "
        "LEFT JOIN exif e ON e.photo_id=p.id "
        "LEFT JOIN spots sp ON sp.id=p.spot_id "
        "WHERE v.rank=1")
    args: list = []
    if date_from:
        sql += " AND substr(COALESCE(e.dt_original, p.added_at),1,10) >= ?"
        args.append(date_from)
    if date_to:
        sql += " AND substr(COALESCE(e.dt_original, p.added_at),1,10) <= ?"
        args.append(date_to)
    if code:
        sql += " AND v.eff_code=?"
        args.append(code)
    if spot_id is not None:
        sql += " AND p.spot_id=?"
        args.append(spot_id)
    if collection_id is not None:
        sql += (" AND p.id IN (SELECT photo_id FROM collection_photos "
                "WHERE collection_id=?)")
        args.append(collection_id)
    if rated_only:
        sql += " AND p.rating >= 1"
    # 选片三态筛选(1.0冲刺⑨): '!reject'=排除拒绝(默认导出场景常用),
    # 其余=仅该态。未标记照片在排除拒绝时不受影响。
    if pick_filter == "!reject":
        sql += " AND (p.pick IS NULL OR p.pick <> 'reject')"
    elif pick_filter in ("keep", "pending", "reject"):
        sql += " AND p.pick = ?"
        args.append(pick_filter)
    sql += " ORDER BY taken_at, v.photo_id"
    rows = [dict(r) for r in lib.conn.execute(sql, args).fetchall()]
    # 内部元信息：供 plan_ops→execute_plan 在真实入口下定位库根写 ops_journal
    # (不改调用方 API；外部只读字段不受影响)
    root = getattr(lib, "root", None)
    if root:
        for r in rows:
            r["_lib_root"] = str(root)
    return rows


def sibling_pair(path: Path) -> Path | None:
    """同名成对文件: 照片是图片→找同stem的RAW; 照片是RAW→找同stem的JPG。"""
    ext = path.suffix.lower()
    stems = [path.with_suffix(e) for e in (".jpg", ".jpeg")] \
        if ext in RAW_EXTS else \
        [path.with_suffix(e) for e in RAW_EXTS]
    for cand in stems:
        try:
            if cand.exists() and cand != path:
                return cand
        except OSError:
            continue
    return None


def _unique(dst: Path, taken: set[str]) -> Path:
    """重名安全编号: 'name (2).ext' 起; taken=本轮已占用(含被改走前的旧名)。"""
    cand = dst
    i = 1
    while os.path.normcase(str(cand)) in taken or cand.exists():
        cand = dst.with_name(f"{dst.stem} ({i}){dst.suffix}")
        i += 1
    taken.add(os.path.normcase(str(cand)))
    return cand


def plan_ops(rows: list[dict], dest_root: Path | None = None,
             hierarchy: str = "time_species", naming: str = "original",
             extra_pairs: bool = True,
             template: list[str] | None = None) -> dict:
    """生成执行计划(不落盘)。

    dest_root None = 原地重命名(只改名)。
    hierarchy: time_species(年/月→鸟种) | species_time(鸟种→年月) | flat
    naming:    original(原名) | date_name(日期_鸟种_序号)

    返回 {"ops": [{"src", "dst", "pair": bool, "photo_id": int|None}],
          "skipped_offline": [路径], "errors": [str]}。
    pair=True / photo_id=None 的成对附属文件额外带 main_photo_id（主照片行 id，
    供 RAW-001 同步 raw_path）；内部 _lib_root 供真实入口写 ops_journal。
    """
    ops: list[dict] = []
    skipped: list[str] = []
    errors: list[str] = []
    taken: set[str] = set()
    seen_stems: set[str] = set()      # date_name 模式下 (date|code) → 已用序号
    seq_by_key: dict[str, int] = {}
    for r in rows:
        src = Path(r["path"])
        if not src.exists():
            skipped.append(r["path"])
            continue
        date = (r.get("taken_at") or "")[:10]
        name = r.get("name") or r.get("en_name") or r.get("eff_code") or "photo"
        targets: list[tuple[Path, Path, int | None, int | None]] = []
        # (src, dst, photo_id, main_photo_id)

        def dst_for(f: Path) -> Path:
            if template:
                # CameraRaw式组合模板: 段∈ filename/date/name/seq/spot,
                # 用"_"连接; 序号按 段组合键(日期|鸟种|鸟点) 递增
                seq_key = f"{date}|{r.get('eff_code') or ''}|{r.get('spot_name') or ''}"
                seq = 0
                parts_out = []
                for seg in template:
                    if seg == "filename":
                        # 只放stem: 扩展名由末尾统一追加一次——段内先加一次
                        # 会产生 DSC0001.arw.arw 双后缀(0.8.0-test2复查)
                        parts_out.append(safe_component(f.stem, "photo"))
                    elif seg == "date":
                        parts_out.append(date)
                    elif seg == "name":
                        parts_out.append(safe_component(name, "photo"))
                    elif seg == "spot":
                        sn = r.get("spot_name")
                        if sn:
                            parts_out.append(safe_component(sn, "spot"))
                    elif seg == "confidence":
                        # 置信度段(1.0冲刺⑫①): rank1原始置信整数百分比,
                        # 无识别时占位0(段保留便于成批一致)
                        conf = r.get("confidence")
                        try:
                            pct = int(round(float(conf) * 100)) if conf \
                                is not None else 0
                        except (TypeError, ValueError):
                            pct = 0
                        parts_out.append(f"c{pct:02d}")
                    elif seg == "seq":
                        if not seq:
                            seq_by_key[seq_key] = seq_by_key.get(seq_key, 0) + 1
                            seq = seq_by_key[seq_key]
                        parts_out.append(f"{seq:04d}")
                stem = "_".join(parts_out) or f.stem   # f.name会双后缀
                return Path(stem + f.suffix.lower())
            if naming == "date_name":
                key = f"{date}|{r.get('eff_code') or ''}"
                seq_by_key[key] = seq_by_key.get(key, 0) + 1
                stem = fmt_stem("", date, name, seq_by_key[key])
                return Path(stem + f.suffix.lower())
            return Path(f.name)

        if dest_root is None:                      # 原地重命名
            base = src.parent
        else:
            ym = date[:7].replace("-", "-")
            year, month = (ym.split("-") + [""])[:2]
            sp = safe_component(r.get("name"),
                                t("未识别", "Unidentified"))
            if hierarchy == "flat":
                parts = []
            elif hierarchy == "species_time":
                parts = [sp, f"{year}-{month}" if month
                         else t("未知时间", "Unknown date")]
            else:                                  # time_species
                parts = ([year] if year else []) + \
                        ([t(f"{int(month)}月", str(int(month))) if month
                          else t("未知时间", "Unknown date")]) + [sp]
            base = dest_root.joinpath(*parts) if parts else dest_root
        new = dst_for(src)
        if new != Path(src.name) or dest_root is not None:
            targets.append((src, base / new.name, r["photo_id"], None))
        else:
            taken.add(os.path.normcase(str(src)))   # 原名保留: 占位防撞
        if extra_pairs:
            pair = sibling_pair(src)
            if pair is not None and all(t[0] != pair for t in targets):
                # 成对文件与照片同号: 共用新stem, 各保留自己的后缀
                # (模板含filename段时主文件保留原名, pair名=主stem, 仍成对)
                targets.append((pair, base / (new.stem + pair.suffix),
                                None, r["photo_id"]))
        for s, d, pid, main_pid in targets:
            if s == d:
                taken.add(os.path.normcase(str(s)))
                continue
            op = {"src": str(s), "dst": str(d), "pair": pid is None,
                  "photo_id": pid}
            if main_pid is not None:
                op["main_photo_id"] = main_pid
            if r.get("_lib_root"):
                op["_lib_root"] = r["_lib_root"]
            ops.append(op)
    # 重名编号(统一在本计划内分配; 盘上已存在的目标同样让位编号——
    # 复制模式绝不覆盖既有文件)
    used = set(taken)
    for op in ops:
        d = Path(op["dst"])
        if os.path.normcase(str(d)) in used or d.exists():
            d = _unique(d, used)
            op["dst"] = str(d)
        else:
            used.add(os.path.normcase(str(d)))
    return {"ops": ops, "skipped_offline": skipped, "errors": errors}


def _conflict_needs_two_phase(ops: list[dict]) -> bool:
    """目标名与盘上现存文件冲突, 或与本计划内其他op的源名/目标名互撞
    (A↔B换名等) → 全部走 临时名两段式。"""
    srcs = {os.path.normcase(o["src"]) for o in ops}
    dsts = [os.path.normcase(o["dst"]) for o in ops]
    if len(dsts) != len(set(dsts)):
        return True
    for o in ops:
        d = os.path.normcase(o["dst"])
        if d == os.path.normcase(o["src"]):
            continue
        if os.path.exists(o["dst"]) or d in srcs:
            return True
    return False


# ================================================================ journal helpers
def _resolve_root(ops, lib=None, root=None) -> Path | None:
    if root is not None:
        return Path(root)
    if lib is not None and getattr(lib, "root", None):
        return Path(lib.root)
    roots = []
    for o in ops or []:
        r = o.get("_lib_root") if isinstance(o, dict) else None
        if r and r not in roots:
            roots.append(r)
    return Path(roots[0]) if len(roots) == 1 else None


def _copy_file_to_fd(src, fd):
    """复制源字节到已独占创建的 part/tmp fd，并 fsync。"""
    with open(str(src), "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            mv = memoryview(chunk)
            while mv:
                n = os.write(fd, mv)
                mv = mv[n:]
    os.fsync(fd)


def _copy_metadata(src, dst):
    try:
        shutil.copystat(str(src), str(dst))
    except OSError:
        try:
            st = os.stat(str(src))
            os.utime(str(dst), ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass


def _db_row(root: Path, pid):
    """只读查询 DB 照片行（rename 写入端校验/记录 db_file_hash 用）。"""
    if not pid or root is None:
        return None
    db = Path(root) / "catalog.db"
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect("file:%s?mode=ro"
                              % str(db).replace("\\", "/"), uri=True,
                              timeout=10.0)
    except sqlite3.Error:
        return None
    try:
        con.row_factory = sqlite3.Row
        r = con.execute(
            "SELECT id, path, file_hash, raw_path FROM photos WHERE id=?",
            (int(pid),)).fetchone()
        return dict(r) if r else None
    except sqlite3.Error:
        return None
    finally:
        try:
            con.close()
        except Exception:
            pass


def _mark_entry_needs_user(root, op, idx):
    try:
        J.set_entry_state(root, op, idx, "needs_user")
    except Exception:
        pass
    try:
        J.set_op_state(root, op, "needs_user")
    except Exception:
        pass


def _journal_ctx(op, root, op_id, idx):
    d = dict(op)
    d["_journal"] = {"root": str(root), "op_id": op_id, "idx": idx}
    d["_journal_mode"] = True
    return d


def _entry_by_idx(jop, idx):
    for e in jop.get("entries", []):
        if e.get("idx") == idx:
            return e
    return None


def _rename_plan_fail(op, error, *, stage="file", phase="",
                      file_renamed=False, needs_recovery=False):
    return {"op": op, "error": str(error), "stage": stage, "phase": phase,
            "file_renamed": bool(file_renamed),
            "needs_recovery": bool(needs_recovery),
            "photo_id": op.get("photo_id")}


def _execute_rename_journaled(ops, root, lib, should_stop=None):
    """按完整重命名计划执行两阶段协调（单 journal，不按批次切分）。

    预检并采集全部身份/数据库指纹 → 创建并持久化全计划 journal（src_identity
    等先落盘）→ 全计划阶段一 src→tmp → 全计划阶段二 tmp→dst → 返回文件阶段
    结果；DB 更新与日志终态由 apply_rename_to_db_detailed() 完成。
    """
    if not ops:
        return {"done": [], "failed": [], "cancelled": False}
    two = _conflict_needs_two_phase(ops)
    failed = []
    op_id = J.new_op_id("rename_batch")
    done_prefix = []
    work = []
    for op in ops:
        try:
            src = Path(op["src"])
            dst = Path(op["dst"])
            if os.path.normcase(str(src)) == os.path.normcase(str(dst)):
                d = dict(op)
                d["_journal_noop"] = True
                done_prefix.append(d)
                continue
            if not src.is_file():
                raise FileNotFoundError("source missing: %s" % src)
            h = S.sha256_file(src)
            ident = J.require_identity(src)
            ident2 = J.require_identity(src)
            if not S.identity_equal(ident, ident2):
                raise J.IdentityError(
                    "source identity changed during rename preflight: %s" % src)
            pid = op.get("photo_id")
            dbh = None
            if pid:
                row = _db_row(root, pid)
                if row is None:
                    raise RuntimeError("photo_id %s not in DB" % pid)
                rh = row.get("file_hash")
                if J.valid_db_hash(rh):
                    dbh = rh.strip()
                try:
                    from ..media import file_hash as media_hash
                    mh = media_hash(src)
                except Exception:
                    mh = None
                if rh and mh and not J.hash_eq(rh, mh) and not J.hash_eq(rh, h):
                    raise RuntimeError(
                        "source content differs from DB file_hash "
                        "(externally modified)")
            mid = op.get("main_photo_id")
            if pid is None and mid is not None:
                if _db_row(root, mid) is None:
                    raise RuntimeError("main_photo_id %s not in DB" % mid)
        except Exception as e:
            failed.append(_rename_plan_fail(op, e, phase="prepare"))
            continue
        idx = len(work)
        tmp = None
        if two and src != dst:
            tmp = src.with_name(
                f"{src.stem}.__bt{os.getpid()}_{idx}{src.suffix}")
        work.append({"op": op, "idx": idx, "h": h, "dbh": dbh,
                     "src": src, "dst": dst, "tmp": tmp, "ident": ident})
    if not work:
        return {"done": done_prefix, "failed": failed, "cancelled": False}
    if should_stop is not None and should_stop():
        return {"done": done_prefix, "failed": failed, "cancelled": True}
    entries = []
    for w in work:
        op = w["op"]
        e = {"idx": w["idx"], "state": "verified",
             "src": str(w["src"]), "dst": str(w["dst"]),
             "expected_hash": w["h"], "src_identity": w["ident"],
             "photo_id": (int(op["photo_id"])
                          if op.get("photo_id") else None)}
        if w["dbh"]:
            e["db_file_hash"] = w["dbh"]
        if op.get("main_photo_id") is not None:
            e["main_photo_id"] = int(op["main_photo_id"])
        if w["tmp"] is not None:
            e["tmp"] = str(w["tmp"])
        entries.append(e)
    try:
        jop = J.create_operation(root, "rename_batch", entries, op_id=op_id)
        J.start_operation(root, jop)
    except Exception as e:
        for w in work:
            failed.append(_rename_plan_fail(
                w["op"], "journal: %s" % e, phase="journal"))
        return {"done": done_prefix, "failed": failed, "cancelled": False}
    if should_stop is not None and should_stop():
        try:
            J.set_op_state(root, jop, "aborted")
            J.delete_completed_journal(root, jop["op_id"])
        except Exception:
            pass
        return {"done": done_prefix, "failed": failed, "cancelled": True}
    done = []
    done_ws = []
    planned_srcs = set()
    for o in ops:
        if isinstance(o, dict) and o.get("src"):
            planned_srcs.add(os.path.normcase(os.path.abspath(str(o["src"]))))
    if not two:
        for w in work:
            op = w["op"]
            idx = w["idx"]
            src, dst = w["src"], w["dst"]
            try:
                ent = _entry_by_idx(jop, idx)
                J.rename_file_verified(
                    root, jop, idx, src, dst,
                    expected_identity=ent.get("src_identity"),
                    state="dst_renamed")
                done.append(_journal_ctx(op, root, op_id, idx))
                done_ws.append(w)
            except Exception as e:
                if os.path.exists(str(dst)) and os.path.normcase(
                        os.path.abspath(str(dst))) not in planned_srcs:
                    _mark_entry_needs_user(root, jop, idx)
                failed.append(_rename_plan_fail(op, e, phase="direct"))
    else:
        tmps = []
        for w in work:
            op = w["op"]
            idx = w["idx"]
            src, dst, tmp = w["src"], w["dst"], w["tmp"]
            try:
                ent = _entry_by_idx(jop, idx)
                si = ent.get("src_identity")
                if not J.identity_rec_ok(si):
                    raise J.IdentityError("src_identity missing/invalid")
                if tmp.exists():
                    raise J.JournalError("temp rename target exists (collision)")
                current = J.require_identity(src)
                if not S.identity_equal(current, si):
                    raise J.IdentityError(
                        "src identity != src_identity before phase1 rename")
                try:
                    os.rename(str(src), str(tmp))
                except FileExistsError as ex:
                    raise J.JournalError(
                        "temp rename target exists (collision)") from ex
                S.restore_created_time(tmp, (si or {}).get("created_ns"))
                actual = J.require_identity(tmp)
                if not S.identity_equal(actual, si):
                    raise J.IdentityError(
                        "tmp identity != src_identity after rename")
                if not J.hash_eq(S.sha256_file(tmp), w["h"]):
                    raise J.IdentityError("tmp hash mismatch after rename")
                J.record_file_identity(
                    root, jop, idx, tmp, "tmp_identity",
                    expected_identity=si, path_field="tmp")
                J.set_entry_state(root, jop, idx, "tmp_renamed")
                tmps.append(w)
            except Exception as e:
                moved = not src.exists()
                failed.append(_rename_plan_fail(
                    op, e, phase="phase1", needs_recovery=bool(moved)))
        for w in tmps:
            op = w["op"]
            idx = w["idx"]
            dst, tmp = w["dst"], w["tmp"]
            try:
                ent = _entry_by_idx(jop, idx)
                pident = ent.get("tmp_identity") or ent.get("src_identity")
                J.rename_file_verified(
                    root, jop, idx, tmp, dst,
                    expected_identity=pident, state="dst_renamed")
                done.append(_journal_ctx(op, root, op_id, idx))
                done_ws.append(w)
            except Exception as e:
                # 阶段二失败（目标被占用/身份校验失败等）：不覆盖、不删 tmp，
                # entry 保持 tmp_renamed + journal 保留，交 B1 恢复/人工处理
                # （第五轮统一语义：恢复阶段按 hash/身份核验后再决定 needs_user）。
                failed.append(_rename_plan_fail(
                    op, e, phase="phase2", needs_recovery=True))
    try:
        states = [e.get("state") for e in jop.get("entries", [])]
        if states and all(st in ("dst_renamed", "done") for st in states):
            J.set_op_state(root, jop, "files_done")
    except Exception as e:
        if done:
            for w in done_ws:
                failed.append(_rename_plan_fail(
                    w["op"], "journal state update failed: %s" % e,
                    stage="journal", phase="files_done",
                    file_renamed=True, needs_recovery=True))
            done = []
    return {"done": done_prefix + done, "failed": failed, "cancelled": False}


def _copy_export_with_journal(ops, root):
    """copy_export 写入端：每个成功导出走 part 独占创建 → 身份/fsync/hash
    校验 → 无覆盖落定 final → 校验 final 身份/hash；不写 DB、不动 src。"""
    done: list[dict] = []
    failed: list[dict] = []
    valid = []
    for op in ops:
        src = Path(op["src"])
        dst = Path(op["dst"])
        try:
            h = S.sha256_file(src)
            src.stat()
        except OSError as exc:
            failed.append({"op": op, "error": str(exc)})
            continue
        valid.append((len(valid), op, src, dst, h))
    if not valid:
        return {"done": done, "failed": failed}
    op_id = J.new_op_id("copy_export")
    entries = []
    for idx, op, src, dst, h in valid:
        part = dst.with_name(".%s.btpart-%s-%d" % (dst.name, op_id, idx))
        entries.append({
            "idx": idx, "state": "planned", "src": str(src),
            "dst": str(dst), "part": str(part), "expected_hash": h})
    try:
        jop = J.create_operation(root, "copy_export", entries, op_id=op_id)
        J.start_operation(root, jop)
    except Exception as exc:
        for _, op, *_ in valid:
            failed.append({"op": op, "error": "journal create failed: %s" % exc})
        return {"done": done, "failed": failed}

    for idx, op, src, dst, h in valid:
        e = jop["entries"][idx]
        part = Path(e["part"])
        try:
            J.record_src_identity(root, jop, idx)
            fd, pi = J.create_temp_and_record(
                root, jop, idx, part, "part_identity", path_field="part")
            try:
                _copy_file_to_fd(src, fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _copy_metadata(src, part)
            J.verify_copy_complete(root, jop, idx, part,
                                   identity_field="part_identity",
                                   state="part_ready")
            J.rename_file_verified(root, jop, idx, part, dst,
                                   expected_identity=pi, state="dst_ready")
            J.set_entry_state(root, jop, idx, "done")
            done.append(dict(op))
        except Exception as exc:
            e_now = e
            # 清理自有 part（身份证明）；final 已落定/目标被外部占用/归属不明
            # 一律保留现场并 needs_user（不删除外部文件）
            if os.path.exists(str(dst)):
                # final 存在：若是本操作已落定对象则保留日志待恢复/收尾；
                # 若为外部占用，needs_user 且不删 part/dst
                owned = False
                ident = (e_now.get("final_identity") or e_now.get("part_identity"))
                if ident and J.identity_rec_ok(ident) \
                        and S.identity_matches(dst, ident):
                    try:
                        owned = J.hash_eq(S.sha256_file(dst), h)
                    except OSError:
                        owned = False
                if not owned:
                    _mark_entry_needs_user(root, jop, idx)
                else:
                    _mark_entry_needs_user(root, jop, idx)
                failed.append({"op": op, "error": str(exc)})
                continue
            if os.path.exists(str(part)):
                ident = e_now.get("part_identity")
                if J.identity_rec_ok(ident) and S.identity_matches(part, ident):
                    try:
                        os.remove(str(part))
                    except OSError:
                        _mark_entry_needs_user(root, jop, idx)
                        failed.append({"op": op, "error": str(exc)})
                        continue
                else:
                    _mark_entry_needs_user(root, jop, idx)
                    failed.append({"op": op, "error": str(exc)})
                    continue
            # 无残留：该条安全中止
            try:
                J.set_entry_state(root, jop, idx, "aborted")
            except Exception:
                pass
            failed.append({"op": op, "error": str(exc)})

    # 收尾日志
    try:
        states = [e.get("state") for e in jop["entries"]]
        if all(s == "done" for s in states):
            J.finish_operation(root, jop)
            J.delete_completed_journal(root, op_id)
        elif any(s == "needs_user" for s in states):
            pass
        elif all(s in ("done", "aborted", "rolled_back") for s in states):
            # 有成功也有安全中止：成功文件已完整落定；日志终态清理
            J.finish_operation(root, jop)
            J.delete_completed_journal(root, op_id)
    except Exception:
        pass
    return {"done": done, "failed": failed}


def _execute_legacy(ops, action):
    two = action == "rename" and _conflict_needs_two_phase(ops)
    done: list[dict] = []
    failed: list[dict] = []
    tmps: list[tuple[str, str]] = []
    if two:
        for i, op in enumerate(ops):
            src = Path(op["src"])
            if src == Path(op["dst"]):
                done.append(op)
                continue
            tmp = src.with_name(f"{src.stem}.__bt{os.getpid()}_{i}{src.suffix}")
            try:
                os.rename(src, tmp)
                tmps.append((str(tmp), op["dst"]))
            except OSError as e:
                failed.append({"op": op, "error": str(e)})
        for tmp_s, dst_s in tmps:
            try:
                os.rename(tmp_s, dst_s)
                done.append(next(o for o in ops if o["dst"] == dst_s))
            except OSError as e:
                failed.append({"op": {"src": tmp_s, "dst": dst_s},
                               "error": str(e)})
    else:
        for op in ops:
            try:
                if action == "rename":
                    os.rename(op["src"], op["dst"])
                else:
                    os.makedirs(Path(op["dst"]).parent, exist_ok=True)
                    shutil.copy2(op["src"], op["dst"])
                done.append(op)
            except OSError as e:
                failed.append({"op": op, "error": str(e)})
    return {"done": done, "failed": failed}


def execute_plan(ops: list[dict], action: str = "copy", *,
                 lib=None, root=None, should_stop=None) -> dict:
    """执行计划。action: "copy"(复制, 原图不动) | "rename"(原地改名)。

    rename 完整计划一次协调：单 journal、全计划预检与身份持久化、必要时两阶段
    临时名，不覆盖不丢失；copy 模式计划期已编号让位，执行期冲突按失败计。
    真实入口（select_range 行带 _lib_root，或显式传 lib/root）走 ops_journal；
    手工构造的无根 op 保留旧行为兼容既有脚本/测试。调用方负责之后按
    photo_id 更新库里 path/raw_path（详见 apply_rename_to_db_detailed）。
    """
    root_path = _resolve_root(ops, lib=lib, root=root)
    if root_path is not None:
        lock = S.LibraryLock(root_path)
        try:
            with lock:
                if action == "rename":
                    return _execute_rename_journaled(
                        ops, root_path, lib, should_stop=should_stop)
                return _copy_export_with_journal(ops, root_path)
        except S.SafetyError as exc:
            return {"done": [], "failed": [{"op": op, "error": str(exc)}
                                           for op in ops]}
    return _execute_legacy(ops, action)


def _rename_db_fail(op, error, *, stage, needs_recovery=True,
                    file_renamed=True):
    return {"op": op, "error": str(error), "stage": stage,
            "phase": "db" if stage == "db" else stage,
            "file_renamed": bool(file_renamed),
            "needs_recovery": bool(needs_recovery),
            "photo_id": op.get("photo_id")}


def _has_active_rename_journal(lib) -> bool:
    """库根目录是否仍有 rename_batch 日志文件（用于 auto 模式判定）。"""
    root = getattr(lib, "root", None)
    if not root:
        return False
    try:
        d = Path(root) / "ops_journal"
        if not d.is_dir():
            return False
        return any(p.is_file() and p.name.startswith("rename-batch-")
                   and p.suffix == ".json" for p in d.iterdir())
    except OSError:
        return False


def apply_rename_to_db_detailed(lib, done: list[dict], *,
                                journal_mode: bool | None = None) -> dict:
    """原地重命名后的 DB/journal 结算，返回结构化结果。

    严格区分：文件阶段 done → DB 实际更新数量 → 日志 entry/op 终态确认与清理。
    DB 缺行/hash 不匹配/旧路径不匹配/事务失败/日志保存终态删除失败均进入
    failed，不静默跳过、不伪装成功；旧无 journal 兼容路径保留整数包装。
    """
    groups = {}

    def _get_journal(root, op_id):
        key = (str(root), op_id)
        if key not in groups:
            jop = J.load_operation(root, op_id)
            byidx = {e.get("idx"): e for e in jop.get("entries", [])}
            groups[key] = (Path(root), jop, byidx)
        return groups[key]

    def _norm(p):
        return os.path.normcase(os.path.abspath(str(p)))

    if journal_mode is None:
        journal_mode = (
            any(isinstance(op, dict)
                and ("_journal" in op or op.get("_journal_mode") is True
                     or op.get("_journal_noop") is True)
                for op in done)
            or _has_active_rename_journal(lib))
    items = []
    failed = []
    for op in done:
        ctx = op.get("_journal") if journal_mode else None
        it = {"op": op, "ent": None, "root": None, "jop": None,
              "op_id": None, "ctx": ctx, "ctx_error": "", "failed": False,
              "photo_id": op.get("photo_id"),
              "noop": bool(op.get("_journal_noop")),
              "raw_update": None, "raw_sync": None, "already_ok": False}
        if it["noop"]:
            items.append(it)
            continue
        if journal_mode:
            try:
                if not isinstance(ctx, dict):
                    raise RuntimeError("journal context missing")
                root_v, op_id, idx = (ctx.get("root"), ctx.get("op_id"),
                                      ctx.get("idx"))
                missing = []
                if not (isinstance(root_v, (str, os.PathLike))
                        and str(root_v).strip()):
                    missing.append("root")
                if not (isinstance(op_id, str) and op_id.strip()):
                    missing.append("op_id")
                if not isinstance(idx, int) or isinstance(idx, bool):
                    missing.append("idx")
                if missing:
                    raise RuntimeError(
                        "journal context incomplete: missing/invalid %s"
                        % ",".join(missing))
                root, jop, byidx = _get_journal(str(root_v), op_id)
                ent = byidx.get(idx)
                if ent is None:
                    raise RuntimeError("journal entry missing for idx %r"
                                       % (idx,))
                it.update(root=root, jop=jop, ent=ent, op_id=op_id)
            except Exception as e:
                it["ctx_error"] = str(e)
            if it["ctx_error"]:
                failed.append(_rename_db_fail(
                    op, "journal context: %s" % it["ctx_error"],
                    stage="context", needs_recovery=True))
                it["failed"] = True
        items.append(it)

    rename_map = {}
    for it in items:
        if it["failed"] or it["noop"]:
            continue
        op = it["op"]
        try:
            rename_map[_norm(op["src"])] = op["dst"]
        except Exception:
            pass

    valid_updates = []
    already_items = []
    pair_items = []
    noop_ok = 0
    for it in items:
        if it["failed"]:
            continue
        op = it["op"]
        if it["noop"]:
            pid = op.get("photo_id")
            if pid:
                try:
                    row = lib.conn.execute(
                        "SELECT id, path FROM photos WHERE id=?",
                        (pid,)).fetchone()
                except Exception as e:
                    failed.append(_rename_db_fail(
                        op, "photo lookup failed: %s" % e, stage="db"))
                    it["failed"] = True
                    continue
                if not row:
                    failed.append(_rename_db_fail(
                        op, "photo row missing in DB (photo_id=%s)" % pid,
                        stage="db"))
                    it["failed"] = True
                    continue
                noop_ok += 1
            continue
        pid = op.get("photo_id")
        if pid:
            try:
                row = lib.conn.execute(
                    "SELECT id, path, file_hash, raw_path FROM photos "
                    "WHERE id=?", (pid,)).fetchone()
            except Exception as e:
                failed.append(_rename_db_fail(
                    op, "photo lookup failed: %s" % e, stage="db"))
                it["failed"] = True
                continue
            if not row:
                failed.append(_rename_db_fail(
                    op, "photo row missing in DB (photo_id=%s)" % pid,
                    stage="db"))
                it["failed"] = True
                continue
            rowd = dict(row)
            if it["ent"] is not None:
                dbh = J.entry_db_hash(it["ent"])
                if dbh and not J.hash_eq(rowd.get("file_hash"), dbh):
                    failed.append(_rename_db_fail(
                        op, "db file_hash mismatch (photo_id=%s)" % pid,
                        stage="db"))
                    it["failed"] = True
                    continue
            if _norm(rowd.get("path")) == _norm(op["dst"]):
                it["already_ok"] = True
            elif _norm(rowd.get("path")) == _norm(op["src"]):
                pass
            else:
                it["oldpath_mismatch"] = True
            rp = rowd.get("raw_path")
            if rp:
                mapped = rename_map.get(_norm(rp))
                if mapped and _norm(mapped) != _norm(rp):
                    it["raw_sync"] = {"old": rp, "new": mapped}
            it["row"] = rowd
            if it["already_ok"]:
                already_items.append(it)
            else:
                valid_updates.append(it)
        else:
            mid = op.get("main_photo_id")
            if mid is not None:
                try:
                    row = lib.conn.execute(
                        "SELECT id, path, raw_path FROM photos WHERE id=?",
                        (mid,)).fetchone()
                except Exception as e:
                    failed.append(_rename_db_fail(
                        op, "main photo lookup failed: %s" % e, stage="db"))
                    it["failed"] = True
                    continue
                if not row:
                    failed.append(_rename_db_fail(
                        op, "main photo row missing in DB (photo_id=%s)" % mid,
                        stage="db"))
                    it["failed"] = True
                    continue
                rp = row["raw_path"]
                if rp and _norm(rp) == _norm(op["src"]):
                    it["raw_update"] = {"pid": int(mid), "old": rp,
                                        "new": op["dst"]}
            pair_items.append(it)

    n = noop_ok
    tx_items = list(valid_updates) + list(already_items) + [
        it for it in pair_items if it.get("raw_update")]
    if tx_items:
        try:
            for pos, it in enumerate(valid_updates):
                op = it["op"]
                pid = op["photo_id"]
                tmp = "%s.__bt_db_%d_%d" % (op["dst"],
                                             len(valid_updates), pos)
                cur = lib.conn.execute(
                    "UPDATE photos SET path=? WHERE id=? AND path=?",
                    (tmp, pid, op["src"]))
                if cur.rowcount != 1:
                    raise RuntimeError(
                        "rename DB old-value mismatch (photo_id=%s)" % pid)
                it["_tmp"] = tmp
            for it in valid_updates:
                op = it["op"]
                pid = op["photo_id"]
                cur = lib.conn.execute(
                    "UPDATE photos SET path=?, missing=0 "
                    "WHERE id=? AND path=?",
                    (op["dst"], pid, it["_tmp"]))
                if cur.rowcount != 1:
                    raise RuntimeError(
                        "rename DB final update failed (photo_id=%s)" % pid)
            for it in valid_updates + already_items:
                rs = it.get("raw_sync")
                if not rs:
                    continue
                pid = it["op"]["photo_id"]
                cur = lib.conn.execute(
                    "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
                    (rs["new"], pid, rs["old"]))
                if cur.rowcount != 1:
                    raise RuntimeError(
                        "rename raw_path old-value mismatch (photo_id=%s)"
                        % pid)
            for it in pair_items:
                ru = it.get("raw_update")
                if not ru:
                    continue
                cur = lib.conn.execute(
                    "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
                    (ru["new"], ru["pid"], ru["old"]))
                if cur.rowcount != 1:
                    row = lib.conn.execute(
                        "SELECT raw_path FROM photos WHERE id=?",
                        (ru["pid"],)).fetchone()
                    if row and row["raw_path"] and _norm(
                            row["raw_path"]) == _norm(ru["new"]):
                        continue
                    raise RuntimeError(
                        "rename raw_path old-value mismatch (photo_id=%s)"
                        % ru["pid"])
            touched = set()
            for it in valid_updates:
                op = it["op"]
                touched.add(op["src"])
                touched.add(op["dst"])
            for it in already_items:
                op = it["op"]
                touched.add(op["src"])
                touched.add(op["dst"])
            for it in pair_items:
                if not it["failed"]:
                    op = it["op"]
                    touched.add(op["src"])
                    touched.add(op["dst"])
            try:
                lib._mark_dirty_tx(paths=sorted(touched))
            except Exception as e:
                # A1: dirty 登记失败必须回滚整个重命名 DB 事务并保留 journal，
                # 由外层兜底记入 failed（needs_recovery），不得静默 commit。
                raise RuntimeError(
                    "sidecar dirty mark failed: %s" % e) from e
            lib.conn.commit()
            n += len(valid_updates) + len(already_items)
        except Exception as e:
            try:
                lib.conn.rollback()
            except Exception:
                pass
            for it in tx_items:
                if not it["failed"]:
                    failed.append(_rename_db_fail(
                        it["op"], e, stage="db"))
                    it["failed"] = True
            valid_updates = []
            already_items = []
            n = noop_ok

    intended = []
    for it in items:
        if it["failed"]:
            continue
        if it["noop"]:
            intended.append(it)
            continue
        if it["photo_id"]:
            if any(it is u for u in valid_updates) or any(
                    it is u for u in already_items):
                intended.append(it)
        else:
            if it["ctx"] and it["ent"] is None:
                continue
            intended.append(it)

    changed_groups = {}
    for it in intended:
        if it["noop"] or not it["ctx"]:
            continue
        it["ent"]["state"] = "done"
        it["ent"]["updated_at"] = J.now_iso()
        key = (str(it["root"]), it["op_id"])
        changed_groups.setdefault(key, []).append(it)

    journal_failed_items = set()
    completed_groups = set()
    for key, its in list(changed_groups.items()):
        root, jop, _ = groups[key]
        try:
            J.save_operation(root, jop)
        except Exception as e:
            err = "journal save failed: %s" % e
            for it in its:
                failed.append(_rename_db_fail(
                    it["op"], err, stage="journal"))
                it["failed"] = True
                journal_failed_items.add(id(it))
            continue
        all_terminal = all(
            e.get("state") in J.TERMINAL_ENTRY_STATES
            for e in jop.get("entries", []))
        if all_terminal:
            try:
                J.finish_operation(root, jop)
            except Exception as e:
                err = "journal finish failed: %s" % e
                for it in its:
                    failed.append(_rename_db_fail(
                        it["op"], err, stage="journal"))
                    it["failed"] = True
                    journal_failed_items.add(id(it))
                continue
            try:
                J.delete_completed_journal(root, jop["op_id"])
                completed_groups.add(key)
            except Exception as e:
                err = "journal delete failed: %s" % e
                for it in its:
                    failed.append(_rename_db_fail(
                        it["op"], err, stage="journal"))
                    it["failed"] = True
                    journal_failed_items.add(id(it))
                continue

    done_out = []
    for it in intended:
        if it["failed"] or id(it) in journal_failed_items:
            continue
        done_out.append(it["op"])

    if n > noop_ok:
        try:
            lib.invalidate_file_status()
        except Exception:
            pass

    expected_db = sum(1 for op in done if op.get("photo_id"))
    pending = [f for f in failed if f.get("needs_recovery")]
    done_op_ids = {id(op) for op in done_out}
    return {
        "ok": (not failed and n == expected_db
               and len(done_out) == len(done)),
        "done": done_out,
        "file_done": len(done),
        "expected_db_updates": expected_db,
        "db_updated": n,
        "journal_entries_done": sum(
            1 for it in intended
            if it["ctx"] and not it["noop"] and id(it["op"]) in done_op_ids),
        "journal_groups_completed": len(completed_groups),
        "failed": failed,
        "pending_recovery": pending,
    }


def apply_rename_to_db(lib, done: list[dict]) -> int:
    """兼容包装：保留返回整数语义；详细结果见 apply_rename_to_db_detailed()。"""
    return apply_rename_to_db_detailed(lib, done)["db_updated"]
