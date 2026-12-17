# -*- coding: utf-8 -*-
"""标注撤销栈(TL2, 2026-12-13): 时间线多选与过片模式里改的星级/标记
可逐步撤销(Ctrl+Z / 「撤销」按钮)。一个图库一个实例(MarkUndo.get(lib)
按图库缓存, 缓存挂在模块里, 不改主窗口); 调用方在真正改库**之前**调用
push_*——旧值(星级+标记+备注, 按照片id)入栈, 最多 20 步, 超了丢最旧的;
undo() 用 lib.set_rating / lib.set_pick 还原并返回
{"kind": "rating"|"pick", "n": 张数, "label": 短词, "ids": [...]}。
星级还原统一走 rating_sync.set_rating(开关打开时顺带把星级写回文件)。
只覆盖时间线多选与过片模式两处; 查看器单张不打扰。

C5: 缓存/实例只持有 Library 的弱引用（不使 weakref 失效）；Library.close()
调用 forget_library 清理缓存并把 _closed 置真；已关闭图库的撤销实例不可继续
正确使用（undo 返回明确失败，push 抛 library_closed）。
"""
from __future__ import annotations

import weakref
from collections import deque

from ..i18n import t, tn

MAX_STEPS = 20     # 撤销步数上限, 超了丢最旧的

# 按图库缓存: 键=库目录, 值=(库的弱引用, 实例)。
# 实例自身也只持有弱引用，因此缓存不会间接强引用 Library。
_CACHE: dict[str, tuple] = {}


def _lib_key(lib) -> str:
    return str(getattr(lib, "root", "") or id(lib))


def forget_library(lib) -> None:
    """C5: Library.close() 时清理该图库的撤销缓存并清空撤销栈。"""
    try:
        key = _lib_key(lib)
        hit = _CACHE.get(key)
        if hit is not None and (hit[0]() is lib or hit[0]() is None):
            # 不 clear 旧实例栈：旧实例后续 undo 会因 library_closed 明确失败，
            # 而不是伪装成“空栈/无操作”。
            _CACHE.pop(key, None)
        for k, (ref, inst) in list(_CACHE.items()):
            try:
                if ref() is lib:
                    _CACHE.pop(k, None)
            except Exception:
                pass
    except Exception:
        pass


class MarkUndo:
    def __init__(self, lib):
        self._lib_ref = weakref.ref(lib)
        self._steps: deque = deque(maxlen=MAX_STEPS)
        self.last_failure = None

    def _require_lib(self):
        lib = self._lib_ref()
        if lib is None or getattr(lib, "_closed", False):
            raise RuntimeError("library_closed")
        return lib

    @classmethod
    def get(cls, lib) -> "MarkUndo":
        if getattr(lib, "_closed", False):
            forget_library(lib)
            raise RuntimeError("library_closed")
        key = _lib_key(lib)
        hit = _CACHE.get(key)
        if hit is not None:
            ref, inst = hit
            if ref() is lib and inst._lib_ref() is lib:
                return inst
            _CACHE.pop(key, None)      # 旧库对象已销毁/被替换: 重建
        inst = cls(lib)

        def _cleanup(ref, key=key):
            h = _CACHE.get(key)
            if h is not None and h[0] is ref:
                _CACHE.pop(key, None)

        _CACHE[key] = (weakref.ref(lib, _cleanup), inst)
        return inst

    # ---------- 入栈(调用方在改库之前调用) ----------
    def _snapshot(self, ids: list[int]) -> dict[int, dict]:
        """改动前的旧值: 星级+标记+备注, 按照片id。"""
        lib = self._require_lib()
        out: dict[int, dict] = {}
        q = ",".join("?" * len(ids))
        for r in lib.conn.execute(
                f"SELECT id, rating, pick, pick_note FROM photos "
                f"WHERE id IN ({q})", list(ids)):
            out[r["id"]] = {"rating": int(r["rating"] or 0),
                            "pick": r["pick"] or "",
                            "note": r["pick_note"] or ""}
        return out

    def push_rating(self, ids: list[int], new: int) -> None:
        """打星级之前调用(0=清星)。"""
        ids = [int(i) for i in (ids or [])]
        if not ids:
            return
        old = self._snapshot(ids)
        self._steps.append({"kind": "rating", "ids": ids,
                            "new_rating": max(0, min(5, int(new))),
                            "old": old})

    def push_pick(self, ids: list[int], new_pick: str,
                  new_note: str | None = None,
                  label: str | None = None) -> None:
        """打标记之前调用(new_note 只是记在步子里备查, 还原靠旧值快照;
        label 覆盖撤销时的短词——批量自动预选整批只入栈一步, 撤销时
        显示「自动预选」而不是按 new_pick 推出的「清除标记」)。"""
        ids = [int(i) for i in (ids or [])]
        if not ids:
            return
        old = self._snapshot(ids)
        self._steps.append({"kind": "pick", "ids": ids,
                            "new_pick": str(new_pick),
                            "new_note": new_note,
                            "label": label,
                            "old": old})

    def push_annotate(self, record_ids, photo_ids=None, label=None) -> None:
        """BT-REV-001: 批量人工标注成功后入栈（整批一步）；撤销走
        Library.remove_manual_records 仅删除 manual 记录。"""
        self._require_lib()
        rids = [int(i) for i in (record_ids or [])]
        if not rids:
            return
        self._steps.append({"kind": "annotate", "record_ids": rids,
                            "photo_ids": [int(i) for i in (photo_ids or [])],
                            "label": label})

    def last_kind(self) -> str | None:
        return self._steps[-1]["kind"] if self._steps else None

    def discard_last(self, kind: str | None = None,
                     ids: list[int] | None = None) -> bool:
        """C1/C2: 数据库改动未成功提交时撤销刚 push 的撤销步。"""
        if not self._steps:
            return False
        step = self._steps[-1]
        if kind is not None and step.get("kind") != kind:
            return False
        if ids is not None and list(step.get("ids") or []) != [int(i) for i in ids]:
            return False
        self._steps.pop()
        return True

    # ---------- 撤销 ----------
    def can_undo(self) -> bool:
        return bool(self._steps)

    def clear(self) -> None:
        self._steps.clear()

    def undo(self) -> dict | None:
        """撤销最近一步并返回 {"kind", "n", "label", "ids"}; 没有可撤销
        的返回 None。label 是给弹窗用的短词(「4 星」「清除星级」/
        「保留」「待定」「拒绝」「清除标记」)。只还原本步动过的那一类
        (星级或标记连备注)——期间用户在别处改的另一类值不被误回滚。"""
        if not self._steps:
            return None
        step = self._steps[-1]
        try:
            lib = self._require_lib()
        except RuntimeError:
            fail_label = t("撤销失败", "Undo failed")
            ids = list(step.get("ids") or step.get("photo_ids") or [])
            fail = {"ok": False, "kind": step.get("kind"), "n": 0,
                    "label": fail_label, "ids": ids, "restored": 0,
                    "error": "library_closed",
                    "failed": [{"photo_id": pid, "error": "library_closed"}
                               for pid in ids]}
            self.last_failure = fail
            return fail
        self._steps.pop()
        kind = step["kind"]
        if kind == "annotate":
            res = lib.remove_manual_records(step.get("record_ids"))
            if not res.get("ok"):
                self._steps.append(step)
                reason = res.get("reason") or "db_error"
                fail = {"ok": False, "kind": "annotate", "n": 0,
                        "label": t("撤销失败", "Undo failed"),
                        "ids": list(step.get("photo_ids") or []),
                        "error": reason, "restored": 0,
                        "failed": [{"record_id": rid, "error": reason}
                                   for rid in (step.get("record_ids") or [])]}
                self.last_failure = fail
                return fail
            pids = list(step.get("photo_ids") or [])
            return {"ok": True, "kind": "annotate", "n": len(pids),
                    "label": step.get("label") or t("批量标注", "Batch annotate"),
                    "ids": pids, "restored": len(pids),
                    "record_ids": list(step.get("record_ids") or [])}
        ids = step["ids"]
        old = step["old"]
        # 同旧值归成一组, 一条 UPDATE 搞定一组(批量还原与打标同型)
        groups: dict[tuple, list[int]] = {}
        for pid in ids:
            o = old.get(pid)
            if o is None:
                continue        # 入栈后照片已从库里移除: 跳过这张
            if kind == "rating":
                groups.setdefault((o["rating"],), []).append(pid)
            else:
                groups.setdefault((o["pick"], o["note"]), []).append(pid)
        if kind == "rating":
            new = step["new_rating"]
            label = (t("清除星级", "Clear rating") if new == 0
                     else tn(f"{new} 星", f"{new} star", f"{new} stars", new))
        else:
            new = step["new_pick"]
            label = (step.get("label")          # 显式短词(自动预选等)优先
                     or {"keep": t("保留", "Keep"),
                         "pending": t("待定", "Pending"),
                         "reject": t("拒绝", "Reject")}.get(
                             new, t("清除标记", "Clear marks")))
        # P2-02: 整步在单事务内恢复，全有或全无；失败则把步骤放回栈顶，
        # 返回逐条失败明细（不会出现部分撤销却提示笼统失败/成功）。
        fail_label = t("撤销失败", "Undo failed")
        if hasattr(lib, "restore_mark_snapshot"):
            res = lib.restore_mark_snapshot(ids, old, kind)
        else:
            res = {"ok": True, "restored_ids": ids}
            try:
                if kind == "rating":
                    for (rating,), pids in groups.items():
                        lib.set_rating(pids, rating)
                else:
                    for (pick, note), pids in groups.items():
                        lib.set_pick(pids, pick, note)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
        if not res.get("ok"):
            self._steps.append(step)
            err = res.get("error") or "db_error"
            fail = {"ok": False, "kind": kind, "n": 0, "label": fail_label,
                    "ids": ids, "restored": 0, "error": err,
                    "failed": [{"photo_id": pid, "error": err} for pid in ids]}
            self.last_failure = fail
            return fail
        restored_ids = list(res.get("restored_ids") or [])
        file_failures = []
        if kind == "rating" and restored_ids:
            try:
                if lib.get_setting("rating_writeback", "0") == "1":
                    from .rating_sync import _photo_path, _after_file_write
                    from .xmp_write import write_rating_detailed
                    for pid in restored_ids:
                        p = _photo_path(lib, pid)
                        if p is None:
                            continue
                        o = old.get(pid) or {}
                        rr = write_rating_detailed(p, int(o.get("rating") or 0))
                        _after_file_write(lib, pid, rr)
                        if not rr.get("ok"):
                            file_failures.append({
                                "photo_id": pid,
                                "reason": rr.get("reason"),
                                "detail": rr.get("detail")})
            except Exception as exc:
                file_failures.append({"photo_id": None, "reason": "file_sync",
                                      "detail": str(exc)})
        return {"ok": True, "kind": kind, "n": len(ids), "label": label,
                "ids": ids, "restored": len(restored_ids),
                "restored_ids": restored_ids,
                "file_write_failures": file_failures}
