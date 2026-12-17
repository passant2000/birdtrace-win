# -*- coding: utf-8 -*-
"""常用目录增量扫描(1.0冲刺⑯, 简化版"文件夹监控"): 手动触发, 分层
识别(路径→大小→mtime→必要时SHA-256), 复用 file_hash 免重复哈希。

四情形矩阵(六专题专题3, 全部只出候选清单绝不自动写库/移动/删除):
· new     = 路径不在库 → 算hash: hash已存在=疑似移动/改名(relink候选);
            hash全新=新文件(导入候选, 走既有importer)
· changed = 路径在库但size/mtime变了 → 重算hash: 不同=内容变化候选
            (提示不覆盖); 相同=仅元数据变化(忽略, 不误判新照片)
· gone    = 不在本模块职责内(由 file_status 的 missing/离线机制管;
            扫描根不可访问时不误标missing)
· moved   = new里hash命中库内missing照片 → relink候选(复用现有relink)
误报护栏: 盘符变化按路径比对待新(产生relink候选正是预期); 根不可
访问/枚举出错→整个根跳过并记error, 绝不据此判missing。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..i18n import t


def scan_roots_get(lib) -> list[str]:
    try:
        obj = json.loads(lib.get_setting("scan_roots", "[]") or "[]")
        return [str(s) for s in obj if isinstance(s, str)] \
            if isinstance(obj, list) else []
    except ValueError:
        return []


def scan_roots_set(lib, roots: list[str]):
    lib.set_setting("scan_roots", json.dumps(list(roots), ensure_ascii=False))


def scan_increment(lib, root: str | Path, should_stop=None) -> dict:
    """扫描一个目录 → 候选清单(不写库)。分层判定省SHA-256:
    同路径+同size+同mtime=跳过(连hash都不算)。
    should_stop: 可选无参回调；退出/取消时在文件边界协作停止（已处理文件结果保留）。"""
    rootp = Path(root)
    res = {"root": str(rootp), "ok": False, "error": "",
           "new": [], "moved": [], "changed": [], "meta_only": 0,
           "unchanged": 0, "skipped_hash": 0, "cancelled": False,
           "partial": False, "errors": [], "failed_files": [],
           "hash_failed": 0}
    if not rootp.is_dir():
        res["error"] = t("目录不存在", "Folder not found")
        return res
    from ..exif import SUPPORTED_EXTS
    from .exporter import RAW_EXTS
    from .video import VIDEO_EXTS
    img_exts = {".jpg", ".jpeg"}
    # 库内现状: path→(id,size,mtime) 与 hash→[ids](含missing)
    by_path = {}
    by_hash: dict[str, list] = {}
    for r in lib.conn.execute(
            "SELECT id, path, size, mtime, file_hash, missing, strong_hash FROM photos"):
        by_path[os.path.normcase(os.path.normpath(
            os.path.abspath(r["path"])))] = r
        by_hash.setdefault(r["file_hash"], []).append(r)
    it = []
    walk_errors = []

    def _onerror(exc):
        fn = getattr(exc, "filename", None) or str(rootp)
        walk_errors.append({"path": str(fn),
                            "error": "%s: %s" % (type(exc).__name__, exc)})

    try:
        from .fs_safety import is_reparse_point
        for dp, dns, fns in os.walk(str(rootp), topdown=True,
                                    onerror=_onerror, followlinks=False):
            if should_stop is not None and should_stop():
                res["cancelled"] = True
                break
            dns[:] = [d for d in dns
                      if not is_reparse_point(Path(dp) / d)]
            for nm in sorted(fns):
                if should_stop is not None and should_stop():
                    res["cancelled"] = True
                    break
                it.append(Path(dp) / nm)
            if res["cancelled"]:
                break
    except OSError as e:
        walk_errors.append({"path": str(rootp), "error": str(e)})
    if walk_errors:
        res["errors"].extend(walk_errors)
        res["partial"] = True
        res["ok"] = False
        res["error"] = t(
            f"目录遍历不完整（{len(walk_errors)} 项错误，可能结果不完整）",
            f"Directory traversal incomplete ({len(walk_errors)} error(s); results may be partial)")
    else:
        res["ok"] = True
    if res["cancelled"]:
        return res
    # 拍板 6.3/FS-005: RAW 只有在同目录存在同名 JPG/JPEG（盘上或库内）
    # 时才作为配对候选；孤立纯 RAW 永不进入扫描候选。
    paired_keys: set[tuple[str, str]] = set()
    for f in it:
        try:
            if f.is_file() and f.suffix.lower() in img_exts:
                paired_keys.add((os.path.normcase(os.path.normpath(
                    os.path.abspath(str(f.parent)))), f.stem.lower()))
        except OSError:
            continue
    for r in by_path.values():
        p = Path(r["path"])
        if p.suffix.lower() in img_exts:
            paired_keys.add((os.path.normcase(os.path.normpath(
                os.path.abspath(str(p.parent)))), p.stem.lower()))
    for f in it:
        if should_stop is not None and should_stop():
            res["cancelled"] = True
            break
        try:
            isf = f.is_file()
        except OSError as exc:
            res["failed_files"].append({
                "path": str(f), "stage": "stat",
                "error": "%s: %s" % (type(exc).__name__, exc)})
            res["partial"] = True
            continue
        if not isf:
            continue
        ext = f.suffix.lower()
        if ext in VIDEO_EXTS:
            kind = "video"
        elif ext in RAW_EXTS:
            key = (os.path.normcase(os.path.normpath(
                os.path.abspath(str(f.parent)))), f.stem.lower())
            if key not in paired_keys:
                continue
            kind = "raw_pair"
        elif ext in SUPPORTED_EXTS:
            kind = "photo"
        else:
            continue
        key = os.path.normcase(os.path.normpath(os.path.abspath(str(f))))
        try:
            st = f.stat()
        except OSError as exc:
            res["failed_files"].append({
                "path": str(f), "stage": "stat",
                "error": "%s: %s" % (type(exc).__name__, exc)})
            res["partial"] = True
            continue
        r = by_path.get(key)
        if r is None:
            # new: 算hash定性质(移动改名 vs 全新)
            try:
                h = _content_hash(f)
            except Exception as exc:
                res["hash_failed"] += 1
                res["failed_files"].append({
                    "path": str(f), "stage": "hash",
                    "error": "%s: %s" % (type(exc).__name__, exc)})
                res["partial"] = True
                continue
            res["skipped_hash"] += 0
            mates = by_hash.get(h) or []
            strong_ok = None
            if mates:
                try:
                    from .. import media as _media
                    strong_ok = _media.strong_file_hash(f)
                    verified = []
                    unverified = []
                    for m in mates:
                        sh = m["strong_hash"]
                        if not sh:
                            mp = Path(m["path"])
                            if mp.is_file():
                                try:
                                    sh = _media.strong_file_hash(mp)
                                except OSError:
                                    sh = None
                        if sh:
                            if sh == strong_ok:
                                verified.append(m)
                        else:
                            unverified.append(m)
                        # 若有 strong_hash 且不等 → 该 mate 不是同一内容
                    if verified:
                        mates = verified
                    else:
                        # 无可比对强哈希的旧记录：保持历史兼容（标记未强验证）
                        mates = unverified
                except OSError:
                    strong_ok = None
            gone_mates = [m for m in mates if m["missing"]]
            entry = {"path": str(f), "size": st.st_size,
                     "mtime": st.st_mtime, "hash": h, "kind": kind,
                     "strong_verified": strong_ok is not None}
            if gone_mates:
                entry["relink_photo_ids"] = [m["id"] for m in gone_mates]
                res["moved"].append(entry)
            elif mates:
                entry["dup_of_ids"] = [m["id"] for m in mates]
                res["moved"].append(entry)   # 同hash副本=路径变化语义
            else:
                if strong_ok is not None:
                    from .. import media as _media
                    entry["collision_key"] = _media.collision_fingerprint(strong_ok)
                    entry["hash"] = entry["collision_key"]
                res["new"].append(entry)
        else:
            same_meta = (r["size"] == st.st_size and
                         abs((r["mtime"] or 0) - st.st_mtime) < 1.0)
            if same_meta:
                res["unchanged"] += 1
                continue
            try:
                h = _content_hash(f)
            except Exception as exc:
                res["hash_failed"] += 1
                res["failed_files"].append({
                    "path": str(f), "stage": "hash",
                    "error": "%s: %s" % (type(exc).__name__, exc)})
                res["partial"] = True
                continue
            if h == r["file_hash"]:
                res["meta_only"] += 1   # 仅元数据变化: 不误判新照片
            else:
                res["changed"].append({"path": str(f), "size": st.st_size,
                                       "mtime": st.st_mtime, "hash": h,
                                       "photo_id": r["id"]})
    if res["partial"] or res["errors"] or res["failed_files"]:
        res["partial"] = True
        res["ok"] = False
        if not res["error"]:
            res["error"] = t(
                f"扫描不完整：{len(res['errors']) + len(res['failed_files'])} 项错误/失败（结果不完整）",
                f"Scan incomplete: {len(res['errors']) + len(res['failed_files'])} error/failure item(s); results may be partial")
    res["errors"].extend(res["failed_files"])
    return res


def _content_hash(p: Path) -> str:
    """与库内 file_hash 同源(media.file_hash), 命中判定才可能成立。"""
    from ..media import file_hash
    return file_hash(p)
