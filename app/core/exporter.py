# -*- coding: utf-8 -*-
"""导出向导核心(0.8-④): 范围筛选 + 复制/原地重命名 两种执行计划。

原则(用户定):
  · 导出本质 = 复制 + 重命名; 「原地重命名」= 只改名不复制不移动,
    库里 path 同步按 file_hash 更新(缩略图/识别记录/时间线不受影响)。
  · 重名安全编号绝不覆盖; RAW+JPG 同名对(如 DSC05868.ARW/.jpg)成对处理;
  · 鸟种名等里的非法字符(\\ / : * ? " < > |)清洗;
  · 与标注随文件夹走兼容: sidecar 按 file_hash 键, 改名不影响(改名后
    标脏目录由调用方 flush, 新旧目录各得一份)。
"""
from __future__ import annotations

import os
import re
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
    return [dict(r) for r in lib.conn.execute(sql, args).fetchall()]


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
        targets: list[tuple[Path, Path, int | None]] = []   # (src, dst, photo_id)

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
            targets.append((src, base / new.name, r["photo_id"]))
        else:
            taken.add(os.path.normcase(str(src)))   # 原名保留: 占位防撞
        if extra_pairs:
            pair = sibling_pair(src)
            if pair is not None and all(t[0] != pair for t in targets):
                # 成对文件与照片同号: 共用新stem, 各保留自己的后缀
                # (模板含filename段时主文件保留原名, pair名=主stem, 仍成对)
                targets.append((pair, base / (new.stem + pair.suffix), None))
        for s, d, pid in targets:
            if s == d:
                taken.add(os.path.normcase(str(s)))
                continue
            ops.append({"src": str(s), "dst": str(d), "pair": pid is None,
                        "photo_id": pid})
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


def _legacy_execute_plan(ops: list[dict], action: str = "copy") -> dict:
    """无库上下文（旧 API/单元测试）时的兼容执行路径（行为与接入前一致）。"""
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
        import shutil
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


def _copy_file_to_fd(src, fd):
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


def _copy_stat_metadata(src, dst):
    import shutil
    try:
        shutil.copystat(str(src), str(dst))
    except OSError:
        try:
            st = os.stat(str(src))
            os.utime(str(dst), ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass


def _db_hash_for_entry(lib, src, photo_id):
    """日志 db_file_hash：优先取 photos 行现有 file_hash（现有应用为 media.file_hash）。"""
    if lib is not None and photo_id:
        try:
            r = lib.conn.execute(
                "SELECT file_hash FROM photos WHERE id=?", (int(photo_id),)).fetchone()
            if r is not None and r["file_hash"]:
                return r["file_hash"]
        except Exception:
            pass
    try:
        from ..media import file_hash
        return file_hash(src)
    except Exception:
        return None


def _entry_by_idx(jop, idx):
    for e in jop.get("entries", []):
        if e.get("idx") == idx:
            return e
    return None


def _journal_ctx(op, root, op_id, idx):
    d = dict(op)
    d["_journal"] = {"root": str(root), "op_id": op_id, "idx": idx}
    d["_journal_mode"] = True
    return d


def _export_abort_entry(root, jop, idx, dst, part):
    """copy_export 单条失败：仅清理身份已证明的自有 part；目标占用/身份不明→needs_user。"""
    try:
        e = _entry_by_idx(jop, idx)
        if e is None:
            return
        h, _err = J.entry_hash(e)
        dst = Path(e.get("dst") or dst)
        if dst.exists():
            owned = False
            ident = e.get("final_identity") or e.get("part_identity") or e.get("tmp_identity")
            if ident and J.identity_rec_ok(ident) and S.identity_matches(dst, ident):
                try:
                    owned = J.hash_eq(S.sha256_file(dst), h)
                except OSError:
                    owned = False
            if not owned:
                J.set_entry_state(root, jop, idx, "needs_user")
                J.set_op_state(root, jop, "needs_user")
            return
        part_p = Path(e.get("part") or part)
        if part_p.exists():
            ident = e.get("part_identity") or e.get("tmp_identity")
            if not J.identity_rec_ok(ident) or not S.identity_matches(part_p, ident):
                J.set_entry_state(root, jop, idx, "needs_user")
                J.set_op_state(root, jop, "needs_user")
                return
            try:
                os.remove(str(part_p))
            except OSError:
                J.set_entry_state(root, jop, idx, "needs_user")
                J.set_op_state(root, jop, "needs_user")
                return
        J.set_entry_state(root, jop, idx, "aborted")
    except Exception:
        pass


def _finalize_journal_soft(root, jop):
    try:
        if all(e.get("state") in J.TERMINAL_ENTRY_STATES
               for e in jop.get("entries", [])):
            J.finish_operation(root, jop)
            J.delete_completed_journal(root, jop["op_id"])
    except Exception:
        pass


def _execute_copy_journaled(ops, root, lib):
    if not ops:
        return {"done": [], "failed": []}
    failed = []
    op_id = J.new_op_id("copy_export")
    work = []
    for op in ops:
        try:
            src = Path(op["src"])
            dst = Path(op["dst"])
            h = S.sha256_file(src)
        except Exception as e:
            failed.append({"op": op, "error": str(e)})
            continue
        idx = len(work)
        part = dst.with_name(".%s.%s.%d.btpart" % (dst.name, op_id, idx))
        work.append({"op": op, "idx": idx, "h": h, "src": src,
                     "dst": dst, "part": part})
    if not work:
        return {"done": [], "failed": failed}
    entries = [{"idx": w["idx"], "state": "planned", "src": str(w["src"]),
                "dst": str(w["dst"]), "part": str(w["part"]),
                "expected_hash": w["h"]} for w in work]
    try:
        jop = J.create_operation(root, "copy_export", entries, op_id=op_id)
        J.start_operation(root, jop)
    except Exception as e:
        for w in work:
            failed.append({"op": w["op"], "error": "journal: %s" % e})
        return {"done": [], "failed": failed}
    done = []
    for w in work:
        op = w["op"]
        idx = w["idx"]
        src, dst, part = w["src"], w["dst"], w["part"]
        try:
            J.record_src_identity(root, jop, idx)
            os.makedirs(str(dst.parent), exist_ok=True)
            fd, pi = J.create_temp_and_record(
                root, jop, idx, part, "part_identity", path_field="part")
            try:
                _copy_file_to_fd(src, fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _copy_stat_metadata(src, part)
            J.verify_copy_complete(root, jop, idx, part,
                                   identity_field="part_identity",
                                   state="part_ready")
            J.rename_file_verified(root, jop, idx, part, dst,
                                   expected_identity=pi, state="dst_ready")
            J.set_entry_state(root, jop, idx, "done")
            done.append(op)
        except Exception as e:
            failed.append({"op": op, "error": str(e)})
            _export_abort_entry(root, jop, idx, dst, part)
    _finalize_journal_soft(root, jop)
    return {"done": done, "failed": failed}


def _rename_plan_fail(op, error, *, stage="file", phase="",
                      file_renamed=False, needs_recovery=False):
    return {"op": op, "error": str(error), "stage": stage, "phase": phase,
            "file_renamed": bool(file_renamed),
            "needs_recovery": bool(needs_recovery),
            "photo_id": op.get("photo_id")}


def _execute_rename_journaled(ops, root, lib, should_stop=None):
    """按完整重命名计划执行两阶段协调（单 journal，不按批次切分）。

    顺序：预检并采集全部身份 → 创建并持久化全计划 journal（src_identity 等）
    → 全计划阶段一 src→tmp → 全计划阶段二 tmp→dst → 返回文件阶段结果。
    DB 更新与 journal 终态由 apply_rename_to_db_detailed() 完成。
    """
    if not ops:
        return {"done": [], "failed": [], "cancelled": False}
    two = _conflict_needs_two_phase(ops)
    failed = []
    op_id = J.new_op_id("rename_batch")
    work = []
    for op in ops:
        try:
            src = Path(op["src"])
            dst = Path(op["dst"])
            if not src.is_file():
                raise FileNotFoundError("source missing: %s" % src)
            h = S.sha256_file(src)
            ident = J.require_identity(src)
            ident2 = J.require_identity(src)
            if not S.identity_equal(ident, ident2):
                raise J.IdentityError(
                    "source identity changed during rename preflight: %s" % src)
            dbh = _db_hash_for_entry(lib, src, op.get("photo_id"))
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
        return {"done": [], "failed": failed, "cancelled": False}
    if should_stop is not None and should_stop():
        return {"done": [], "failed": failed, "cancelled": True}
    # 持久化完整计划信息与全部必要身份（在任何阶段一 rename 之前一次性落盘）
    entries = []
    for w in work:
        e = {"idx": w["idx"], "state": "verified",
             "src": str(w["src"]), "dst": str(w["dst"]),
             "expected_hash": w["h"], "src_identity": w["ident"]}
        if w["dbh"]:
            e["db_file_hash"] = w["dbh"]
        if w["op"].get("photo_id"):
            e["photo_id"] = int(w["op"]["photo_id"])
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
        return {"done": [], "failed": failed, "cancelled": False}
    if should_stop is not None and should_stop():
        # 文件操作尚未开始：允许取消；日志已创建但无文件变更，清理该计划日志
        try:
            J.set_op_state(root, jop, "aborted")
            J.delete_completed_journal(root, jop["op_id"])
        except Exception:
            pass
        return {"done": [], "failed": failed, "cancelled": True}
    done = []
    done_ws = []
    if not two:
        for w in work:
            op = w["op"]
            idx = w["idx"]
            src, dst = w["src"], w["dst"]
            try:
                ent = _entry_by_idx(jop, idx)
                if src == dst:
                    J.set_entry_state(root, jop, idx, "done")
                else:
                    J.rename_file_verified(
                        root, jop, idx, src, dst,
                        expected_identity=ent.get("src_identity"),
                        state="dst_renamed")
                done.append(_journal_ctx(op, root, op_id, idx))
                done_ws.append(w)
            except Exception as e:
                failed.append(_rename_plan_fail(op, e, phase="direct"))
    else:
        tmps = []
        # 阶段一：完整计划 src -> tmp；失败不覆盖、不删除，保留现场与日志
        for w in work:
            op = w["op"]
            idx = w["idx"]
            src, dst, tmp = w["src"], w["dst"], w["tmp"]
            try:
                ent = _entry_by_idx(jop, idx)
                si = ent.get("src_identity")
                if not J.identity_rec_ok(si):
                    raise J.IdentityError("src_identity missing/invalid")
                if src == dst:
                    J.set_entry_state(root, jop, idx, "done")
                    done.append(_journal_ctx(op, root, op_id, idx))
                    done_ws.append(w)
                    continue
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
        # 阶段二：仅对阶段一已成功的 tmp 落定；目标存在不覆盖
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
                failed.append(_rename_plan_fail(
                    op, e, phase="phase2", needs_recovery=True))
    try:
        states = [e.get("state") for e in jop.get("entries", [])]
        if states and all(st in ("dst_renamed", "done") for st in states):
            J.set_op_state(root, jop, "files_done")
    except Exception as e:
        # 日志状态持久化失败不得当作完成；文件已改名条目交恢复流程处理
        if done:
            for w in done_ws:
                failed.append(_rename_plan_fail(
                    w["op"], "journal state update failed: %s" % e,
                    stage="journal", phase="files_done",
                    file_renamed=True, needs_recovery=True))
            done = []
    return {"done": done, "failed": failed, "cancelled": False}


def execute_plan(ops: list[dict], action: str = "copy", lib=None,
                 root=None, should_stop=None) -> dict:
    """执行计划。action: "copy"(复制导出, 原图不动) | "rename"(原地批量改名)。

    传入 lib 或 root 时：按 ops_journal v2 契约记录 planned/身份/复制校验/
    无覆盖落定/最终身份/完成状态（真实业务入口由 export_dialog 传入 lib；
    rename 的文件状态保留到 apply_rename_to_db 完成 DB 更新后才清日志）。
    未传 lib/root 时保留旧兼容路径（不写日志，供旧测试/直接调用兼容）。
    返回 {"done": [...op], "failed": [{"op", "error"}]}。
    """
    root_path = Path(root) if root is not None else (
        Path(lib.root) if lib is not None else None)
    if root_path is None:
        return _legacy_execute_plan(ops, action)
    if action == "rename":
        return _execute_rename_journaled(ops, root_path, lib,
                                         should_stop=should_stop)
    return _execute_copy_journaled(ops, root_path, lib)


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

    严格区分：文件阶段 done（由 execute_plan 返回）→ DB 实际更新数量 →
    日志 entry/op 终态确认与清理。任何 DB 缺行/hash 不匹配/旧路径不匹配/
    事务失败/日志加载保存终态删除失败都进入 failed，不静默跳过，不伪装成功。

    journal_mode=True：journal 模式，每条 op 必须带完整有效的 `_journal`
    上下文（root/op_id/idx 且 journal/entry 存在），缺失或无效一律 context
    fail-closed，不更新 DB、不报告成功；False：旧无 journal 兼容模式。
    None（默认）自动判定：只要任一 op 带 `_journal`/`_journal_mode`，或该库
    仍有 rename_batch 日志，即按 journal 模式处理，否则保持旧兼容路径。
    """
    groups = {}

    def _get_journal(root, op_id):
        key = (str(root), op_id)
        if key not in groups:
            jop = J.load_operation(root, op_id)
            byidx = {e.get("idx"): e for e in jop.get("entries", [])}
            groups[key] = (Path(root), jop, byidx)
        return groups[key]

    if journal_mode is None:
        journal_mode = (
            any(isinstance(op, dict)
                and ("_journal" in op or op.get("_journal_mode") is True)
                for op in done)
            or _has_active_rename_journal(lib))
    items = []
    failed = []
    for op in done:
        ctx = op.get("_journal") if journal_mode else None
        it = {"op": op, "ent": None, "root": None, "jop": None,
              "op_id": None, "ctx": ctx, "ctx_error": "", "failed": False,
              "photo_id": op.get("photo_id")}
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

    # 校验并可更新项（有 photo_id）
    valid_updates = []
    for it in items:
        if it["failed"]:
            continue
        op = it["op"]
        pid = op.get("photo_id")
        if not pid:
            continue
        try:
            row = lib.conn.execute(
                "SELECT file_hash FROM photos WHERE id=?", (pid,)).fetchone()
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
        if it["ent"] is not None:
            dbh = J.entry_db_hash(it["ent"])
            if dbh and not J.hash_eq(row["file_hash"], dbh):
                failed.append(_rename_db_fail(
                    op, "db file_hash mismatch (photo_id=%s)" % pid,
                    stage="db"))
                it["failed"] = True
                continue
        valid_updates.append(it)

    n = 0
    if valid_updates:
        try:
            for pos, it in enumerate(valid_updates):
                op = it["op"]
                pid = op["photo_id"]
                tmp = "%s.__bt_db_%d_%d" % (op["dst"], len(valid_updates), pos)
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
                    "UPDATE photos SET path=?, missing=0, size=("
                    "  SELECT size FROM photos WHERE id=?) WHERE id=? AND path=?",
                    (op["dst"], pid, pid, it["_tmp"]))
                if cur.rowcount != 1:
                    raise RuntimeError(
                        "rename DB final update failed (photo_id=%s)" % pid)
            lib.conn.commit()
            n = len(valid_updates)
        except Exception as e:
            try:
                lib.conn.rollback()
            except Exception:
                pass
            for it in valid_updates:
                failed.append(_rename_db_fail(
                    it["op"], e, stage="db"))
                it["failed"] = True
            valid_updates = []
            n = 0

    # 文件阶段成功且 DB/上下文已满足的条目，才允许进入 journal 结算
    intended = []
    for it in items:
        if it["failed"]:
            continue
        if it["photo_id"]:
            if any(it is u for u in valid_updates):
                intended.append(it)
        else:
            # 成对无 photo_id 条目：无 DB 行；若带 journal 上下文必须已成功加载
            if it["ctx"] and it["ent"] is None:
                continue
            intended.append(it)

    # 标记 entry=done 并按 journal 组持久化；任何保存/终态/删除失败都不吞掉
    changed_groups = {}
    for it in intended:
        if not it["ctx"]:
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

    if n:
        db_done_ops = [it["op"] for it in valid_updates]
        try:
            old_dirs = {os.path.dirname(o["src"]) for o in db_done_ops
                        if o.get("photo_id")}
            new_dirs = {os.path.dirname(o["dst"]) for o in db_done_ops
                        if o.get("photo_id")}
            lib._sidecar_touch(paths=list(old_dirs | new_dirs))
        except Exception:
            pass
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
            if it["ctx"] and id(it["op"]) in done_op_ids),
        "journal_groups_completed": len(completed_groups),
        "failed": failed,
        "pending_recovery": pending,
    }


def apply_rename_to_db(lib, done: list[dict]) -> int:
    """兼容包装：保留返回整数语义；详细结果见 apply_rename_to_db_detailed()。"""
    return apply_rename_to_db_detailed(lib, done)["db_updated"]
