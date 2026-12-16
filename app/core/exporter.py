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


def _rename_tmp_path(src: Path, op_id: str, idx: int) -> Path:
    return src.with_name(".%s.btrename-%s-%d.tmp" % (src.name, op_id, idx))


def _mark_entry_needs_user(root, op, idx):
    try:
        J.set_entry_state(root, op, idx, "needs_user")
    except Exception:
        pass
    try:
        J.set_op_state(root, op, "needs_user")
    except Exception:
        pass


def _rollback_tmp_to_src(root, op, idx, tmp, src, expected_identity):
    """两阶段失败回滚：仅当 tmp 身份 == expected_identity 且 src 不存在时
    把 tmp 无覆盖改回 src；成功则 entry aborted 并返回 True。"""
    try:
        if src.exists() or not tmp.exists():
            return False
        ident = J.require_identity(tmp)
        if not S.identity_equal(ident, expected_identity):
            return False
        os.rename(str(tmp), str(src))
        S.restore_created_time(src, (expected_identity or {}).get("created_ns"))
        if not S.identity_matches(src, expected_identity):
            return False
        J.set_entry_state(root, op, idx, "aborted")
        return True
    except Exception:
        return False


def _rename_with_journal(ops, root, lib=None):
    """rename_batch 写入端：建日志 → 逐条复验源身份/哈希 → 改名（必要时
    两阶段）→ 新路径身份/哈希核验写 final_identity → op files_done。
    返回 {"done": [...携带 _journal 元信息], "failed": [...]} 文件名阶段结果；
    调用方随后 apply_rename_to_db 完成 DB path/raw_path 更新并收尾日志。
    """
    done: list[dict] = []
    failed: list[dict] = []
    # ---------- 预检：src==dst 直接完成；源缺失/不可读/被外部修改 → failed ----------
    valid: list[tuple[int, dict, Path, Path, str, str | None]] = []
    for op in ops:
        src = Path(op["src"])
        dst = Path(op["dst"])
        if os.path.normcase(str(src)) == os.path.normcase(str(dst)):
            done.append(op)
            continue
        try:
            h = S.sha256_file(src)
            src.stat()
        except OSError as exc:
            failed.append({"op": op, "error": str(exc)})
            continue
        pid = op.get("photo_id")
        dbh = None
        if pid:
            row = _db_row(root, pid)
            if row is None:
                failed.append({"op": op, "error": "photo_id %s not in DB" % pid})
                continue
            rh = row.get("file_hash")
            if J.valid_db_hash(rh):
                dbh = rh.strip()
            try:
                from ..media import file_hash as media_hash
                mh = media_hash(src)
            except Exception:
                mh = None
            if rh and mh and not J.hash_eq(rh, mh) and not J.hash_eq(rh, h):
                failed.append({"op": op, "error":
                               "source content differs from DB file_hash (externally modified)"})
                continue
        mid = op.get("main_photo_id")
        if pid is None and mid is not None:
            if _db_row(root, mid) is None:
                failed.append({"op": op, "error":
                               "main_photo_id %s not in DB" % mid})
                continue
        valid.append((len(valid), op, src, dst, h, dbh))
    if not valid:
        return {"done": done, "failed": failed}

    two = _conflict_needs_two_phase([v[1] for v in valid])
    op_id = J.new_op_id("rename_batch")
    entries = []
    for idx, op, src, dst, h, dbh in valid:
        e = {"idx": idx, "state": "planned", "src": str(src),
             "dst": str(dst), "expected_hash": h,
             "photo_id": op.get("photo_id")}
        if dbh:
            e["db_file_hash"] = dbh
        if op.get("main_photo_id") is not None:
            e["main_photo_id"] = int(op["main_photo_id"])
        if two:
            e["tmp"] = str(_rename_tmp_path(src, op_id, idx))
        entries.append(e)
    try:
        jop = J.create_operation(root, "rename_batch", entries, op_id=op_id)
        J.start_operation(root, jop)
    except Exception as exc:
        for _, op, *_ in valid:
            failed.append({"op": op, "error": "journal create failed: %s" % exc})
        return {"done": done, "failed": failed}

    # ---------- 锁内复验源身份 + 持久化 src_identity ----------
    usable = []
    for idx, op, src, dst, h, dbh in valid:
        try:
            J.record_src_identity(root, jop, idx)
            usable.append((idx, op, src, dst))
        except Exception as exc:
            # 源缺失/被修改/读取失败：不改名；已落盘的日志置 needs_user 保留现场
            _mark_entry_needs_user(root, jop, idx)
            failed.append({"op": op, "error": str(exc)})

    def _entry(idx):
        return jop["entries"][idx]

    # ---------- 执行改名 ----------
    if two:
        # 第一阶段: src -> tmp（无覆盖），读取 tmp 身份==src_identity 后记 tmp_identity
        moved = []
        for idx, op, src, dst in usable:
            e = _entry(idx)
            tmp = Path(e["tmp"])
            try:
                if tmp.exists():
                    raise FileExistsError("rename tmp exists (no overwrite): %s" % tmp)
                os.rename(str(src), str(tmp))
                si = e.get("src_identity")
                S.restore_created_time(tmp, (si or {}).get("created_ns"))
                ident = J.require_identity(tmp)
                if not J.identity_rec_ok(si) or not S.identity_equal(ident, si):
                    raise J.IdentityError("tmp identity != src_identity")
                J.record_file_identity(root, jop, idx, tmp, "tmp_identity",
                                       expected_identity=si)
                J.set_entry_state(root, jop, idx, "tmp_renamed")
                moved.append((idx, op, src, dst, tmp))
            except Exception as exc:
                if os.path.exists(str(tmp)) and not os.path.exists(str(src)):
                    # 已改名到 tmp：能证明身份则回滚到 src，否则保留 needs_user
                    if not _rollback_tmp_to_src(
                            root, jop, idx, tmp, src, e.get("src_identity")):
                        _mark_entry_needs_user(root, jop, idx)
                elif isinstance(exc, FileExistsError):
                    _mark_entry_needs_user(root, jop, idx)
                # 未动文件（权限/目录等）→ 安全中止该条
                if _entry(idx).get("state") not in (
                        "needs_user", "aborted", "tmp_renamed"):
                    try:
                        J.set_entry_state(root, jop, idx, "aborted")
                    except Exception:
                        pass
                failed.append({"op": op, "error": str(exc)})
        # 第二阶段: tmp -> dst（无覆盖 + 新路径身份/哈希核验）
        for idx, op, src, dst, tmp in moved:
            e = _entry(idx)
            if e.get("state") != "tmp_renamed":
                continue
            try:
                J.rename_file_verified(
                    root, jop, idx, tmp, dst,
                    expected_identity=e.get("tmp_identity"),
                    state="dst_renamed")
                d = dict(op)
                d["_journal"] = {"root": str(root), "op_id": op_id, "idx": idx}
                done.append(d)
            except Exception as exc:
                e_now = _entry(idx)
                if os.path.exists(str(dst)) and not os.path.exists(str(tmp)):
                    # rename succeeded but final verify/save failed → 保留日志待恢复
                    _mark_entry_needs_user(root, jop, idx)
                elif os.path.exists(str(tmp)) and not os.path.exists(str(dst)):
                    # 目标目录不存在/权限等：能回滚则回滚，否则保留
                    if not _rollback_tmp_to_src(
                            root, jop, idx, tmp, src, e_now.get("tmp_identity")):
                        _mark_entry_needs_user(root, jop, idx)
                else:
                    _mark_entry_needs_user(root, jop, idx)
                failed.append({"op": op, "error": str(exc)})
    else:
        for idx, op, src, dst in usable:
            e = _entry(idx)
            if e.get("state") != "verified":
                continue
            if os.path.exists(str(dst)):
                # 目标被占用：无覆盖失败，日志保留
                try:
                    J.set_entry_state(root, jop, idx, "needs_user")
                    J.set_op_state(root, jop, "needs_user")
                except Exception:
                    pass
                failed.append({"op": op, "error":
                               "destination exists (no overwrite): %s" % dst})
                continue
            try:
                J.rename_file_verified(
                    root, jop, idx, src, dst,
                    expected_identity=e.get("src_identity"),
                    state="dst_renamed")
                d = dict(op)
                d["_journal"] = {"root": str(root), "op_id": op_id, "idx": idx}
                done.append(d)
            except Exception as exc:
                if os.path.exists(str(src)) and not os.path.exists(str(dst)):
                    # 未改名的失败（父目录不存在/权限等）→ 安全中止该条
                    try:
                        J.set_entry_state(root, jop, idx, "aborted")
                    except Exception:
                        pass
                else:
                    _mark_entry_needs_user(root, jop, idx)
                failed.append({"op": op, "error": str(exc)})

    # ---------- 文件阶段收尾 ----------
    try:
        states = [e.get("state") for e in jop["entries"]]
        if states and all(s == "dst_renamed" for s in states):
            J.set_op_state(root, jop, "files_done")
        elif any(s == "needs_user" for s in states):
            pass          # 任一 entry needs_user → 整份日志保留现场
        elif any(s == "dst_renamed" for s in states):
            J.set_op_state(root, jop, "files_done")
        elif states and all(s in ("aborted", "rolled_back") for s in states):
            J.finish_operation(root, jop)
            J.delete_completed_journal(root, op_id)
    except Exception:
        pass
    return {"done": done, "failed": failed}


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
                 lib=None, root=None) -> dict:
    """执行计划。action: "copy"(复制, 原图不动) | "rename"(原地改名)。

    rename 且存在冲突(换名/目标已存在/计划内互撞)→两段式临时名, 保证
    不覆盖不丢失; copy 模式计划期已编号让位, 执行期冲突按失败计。
    返回 {"done": [...op], "failed": [{"op", "error"}]}。
    真实入口（select_range→plan_ops 产生的 op 带 _lib_root，或显式传
    lib/root）走 ops_journal（rename_batch/copy_export）；手工构造的无根
    op 保留旧行为兼容既有脚本/测试。调用方负责之后按 photo_id 更新库里
    path(只对done且photo_id非空)。"""
    root_path = _resolve_root(ops, lib=lib, root=root)
    if root_path is not None:
        if action == "rename":
            lock = S.LibraryLock(root_path)
            try:
                with lock:
                    return _rename_with_journal(ops, root_path, lib=lib)
            except S.SafetyError as exc:
                return {"done": [], "failed": [{"op": op, "error": str(exc)}
                                               for op in ops]}
        lock = S.LibraryLock(root_path)
        try:
            with lock:
                return _copy_export_with_journal(ops, root_path)
        except S.SafetyError as exc:
            return {"done": [], "failed": [{"op": op, "error": str(exc)}
                                           for op in ops]}
    return _execute_legacy(ops, action)


def apply_rename_to_db(lib, done: list[dict]) -> int:
    """原地重命名后按旧值条件更新 photos.path（含 RAW-001 raw_path 同步），
    并在同一事务/日志流程中收尾对应 rename_batch 日志。

    批量换名（A↔B 等 dst 与其它行旧 path 冲突）在单事务内先改到临时 path
    再落定最终 path，避免 photos.path UNIQUE 冲突；任一步失败整体回滚不
    提交半截（文件已改名，日志保留供恢复端重放）。
    """
    root = Path(lib.root)  # noqa: F841 (保留 root 供日志组使用)
    n = 0
    touched: set[str] = set()
    rename_map: dict[str, str] = {}
    for o in done:
        try:
            rename_map[os.path.normcase(os.path.abspath(o["src"]))] = o["dst"]
        except Exception:
            pass

    def _norm(p):
        return os.path.normcase(os.path.abspath(str(p)))

    def _raw_sync_for_row(pid, row, op):
        rp = row.get("raw_path") if row is not None else None
        if not rp:
            return
        new_rp = rename_map.get(_norm(rp))
        if new_rp and new_rp != rp:
            lib.conn.execute(
                "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
                (new_rp, pid, rp))
            touched.add(op["src"])
            touched.add(op["dst"])

    updates = []       # (op, pid, row, new_dst)
    already_ok = []    # (op, pid, row)
    for op in done:
        pid = op.get("photo_id")
        if pid:
            row = lib.conn.execute(
                "SELECT path, file_hash, raw_path FROM photos WHERE id=?",
                (pid,)).fetchone()
            if not row:
                continue
            row = dict(row)
            new_dst = op["dst"]
            if row["path"] == new_dst:
                already_ok.append((op, pid, row))
            elif _norm(row["path"]) == _norm(op["src"]):
                updates.append((op, pid, row, new_dst))
    old_norms = {_norm(up[2]["path"]) for up in updates}
    collision = any(
        _norm(up[3]) in old_norms and _norm(up[3]) != _norm(up[2]["path"])
        for up in updates)
    if collision:
        token = uuid.uuid4().hex[:12]
        temps = []
        try:
            for op, pid, row, new_dst in updates:
                tmp = row["path"] + ".__bt_rename_" + token
                cur = lib.conn.execute(
                    "UPDATE photos SET path=? WHERE id=? AND path=?",
                    (tmp, pid, row["path"]))
                if cur.rowcount != 1:
                    lib.conn.rollback()
                    return 0
                temps.append((op, pid, row, new_dst, tmp))
            for op, pid, row, new_dst, tmp in temps:
                cur = lib.conn.execute(
                    "UPDATE photos SET path=?, missing=0 WHERE id=? AND path=?",
                    (new_dst, pid, tmp))
                if cur.rowcount != 1:
                    lib.conn.rollback()
                    return 0
                n += 1
                touched.add(op["src"])
                touched.add(op["dst"])
                _raw_sync_for_row(pid, row, op)
        except Exception:
            try:
                lib.conn.rollback()
            except Exception:
                pass
            return 0
    else:
        for op, pid, row, new_dst in updates:
            cur = lib.conn.execute(
                "UPDATE photos SET path=?, missing=0 WHERE id=? AND path=?",
                (new_dst, pid, row["path"]))
            if not cur.rowcount:
                continue
            n += 1
            touched.add(op["src"])
            touched.add(op["dst"])
            _raw_sync_for_row(pid, row, op)
    for op, pid, row in already_ok:
        n += 1
        touched.add(op["src"])
        touched.add(op["dst"])
        _raw_sync_for_row(pid, row, op)

    ok_ops: list[dict] = []
    for op in done:
        pid = op.get("photo_id")
        if pid:
            if any(o is op for o, _p, _r, _d in updates) or                     any(o is op for o, _p, _r in already_ok):
                ok_ops.append(op)
        else:
            mid = op.get("main_photo_id")
            if mid:
                r = lib.conn.execute(
                    "SELECT raw_path FROM photos WHERE id=?", (mid,)).fetchone()
                if r is None:
                    continue
                rp = r["raw_path"]
                if rp and _norm(rp) == _norm(op["src"]):
                    lib.conn.execute(
                        "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
                        (op["dst"], mid, rp))
                    touched.add(op["src"])
                    touched.add(op["dst"])
            ok_ops.append(op)
    if touched:
        try:
            lib._mark_dirty_tx(paths=sorted(touched))
        except Exception:
            pass
    lib.conn.commit()
    if n:
        lib.invalidate_file_status()

    # ---------- 收尾对应日志（仅对本批成功的 op；失败/未成功的 entry 保留） ----------
    groups: dict[tuple[str, str], set[int]] = {}
    for op in ok_ops:
        meta = op.get("_journal")
        if not isinstance(meta, dict):
            continue
        root_s = meta.get("root")
        op_id = meta.get("op_id")
        idx = meta.get("idx")
        if root_s and op_id and idx is not None:
            groups.setdefault((root_s, op_id), set()).add(idx)
    for (root_s, op_id), idxs in groups.items():
        try:
            jop = J.load_operation(root_s, op_id)
            for e in jop.get("entries", []):
                if e.get("idx") in idxs:
                    e["state"] = "done"
            if J.all_entries_terminal(jop):
                J.finish_operation(root_s, jop)
                J.delete_completed_journal(root_s, op_id)
            else:
                J.save_operation(root_s, jop)
        except Exception:
            pass
    return n
