# -*- coding: utf-8 -*-
"""标注撤销栈(TL2, 2026-12-13): 时间线多选与过片模式里改的星级/标记
可逐步撤销(Ctrl+Z / 「撤销」按钮)。一个图库一个实例(MarkUndo.get(lib)
按图库缓存, 缓存挂在模块里, 不改主窗口); 调用方在真正改库**之前**调用
push_*——旧值(星级+标记+备注, 按照片id)入栈, 最多 20 步, 超了丢最旧的;
undo() 用 lib.set_rating / lib.set_pick 还原并返回
{"kind": "rating"|"pick", "n": 张数, "label": 短词, "ids": [...]}。
星级还原统一走 rating_sync.set_rating(开关打开时顺带把星级写回文件)。
只覆盖时间线多选与过片模式两处; 查看器单张不打扰。
"""
from __future__ import annotations

import weakref
from collections import deque

from ..i18n import t, tn

MAX_STEPS = 20     # 撤销步数上限, 超了丢最旧的

# 按图库缓存: 键=库目录, 值=(库的弱引用, 实例)。库对象销毁后下次
# get() 重建(旧撤销栈随之作废), 不让已关闭的 Library 钉在内存里。
_CACHE: dict[str, tuple] = {}


def _lib_key(lib) -> str:
    return str(getattr(lib, "root", "") or id(lib))


class MarkUndo:
    def __init__(self, lib):
        self._lib = lib
        self._steps: deque = deque(maxlen=MAX_STEPS)

    @classmethod
    def get(cls, lib) -> "MarkUndo":
        key = _lib_key(lib)
        hit = _CACHE.get(key)
        if hit is not None:
            ref, inst = hit
            if ref() is lib:
                return inst
            del _CACHE[key]          # 旧库对象已销毁: 重建
        inst = cls(lib)
        _CACHE[key] = (weakref.ref(lib), inst)
        return inst

    # ---------- 入栈(调用方在改库之前调用) ----------
    def _snapshot(self, ids: list[int]) -> dict[int, dict]:
        """改动前的旧值: 星级+标记+备注, 按照片id。"""
        out: dict[int, dict] = {}
        q = ",".join("?" * len(ids))
        for r in self._lib.conn.execute(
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
        self._steps.append({"kind": "rating", "ids": ids,
                            "new_rating": max(0, min(5, int(new))),
                            "old": self._snapshot(ids)})

    def push_pick(self, ids: list[int], new_pick: str,
                  new_note: str | None = None,
                  label: str | None = None) -> None:
        """打标记之前调用(new_note 只是记在步子里备查, 还原靠旧值快照;
        label 覆盖撤销时的短词——批量自动预选整批只入栈一步, 撤销时
        显示「自动预选」而不是按 new_pick 推出的「清除标记」)。"""
        ids = [int(i) for i in (ids or [])]
        if not ids:
            return
        self._steps.append({"kind": "pick", "ids": ids,
                            "new_pick": str(new_pick),
                            "new_note": new_note,
                            "label": label,
                            "old": self._snapshot(ids)})

    def push_annotate(self, record_ids, photo_ids=None, label=None) -> None:
        """BT-REV-001: 批量人工标注成功后入栈（整批一步）；撤销走
        Library.remove_manual_records 仅删除 manual 记录。"""
        rids = [int(i) for i in (record_ids or [])]
        if not rids:
            return
        self._steps.append({"kind": "annotate", "record_ids": rids,
                            "photo_ids": [int(i) for i in (photo_ids or [])],
                            "label": label})

    def last_kind(self) -> str | None:
        return self._steps[-1]["kind"] if self._steps else None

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
        step = self._steps.pop()
        kind = step["kind"]
        if kind == "annotate":
            res = self._lib.remove_manual_records(step.get("record_ids"))
            if not res.get("ok"):
                self._steps.append(step)
                return None
            pids = list(step.get("photo_ids") or [])
            return {"kind": "annotate", "n": len(pids),
                    "label": step.get("label") or t("批量标注", "Batch annotate"),
                    "ids": pids,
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
            from .rating_sync import set_rating
            for (rating,), pids in groups.items():
                set_rating(self._lib, pids, rating)
            new = step["new_rating"]
            label = (t("清除星级", "Clear rating") if new == 0
                     else tn(f"{new} 星", f"{new} star", f"{new} stars", new))
        else:
            for (pick, note), pids in groups.items():
                self._lib.set_pick(pids, pick, note)
            new = step["new_pick"]
            label = (step.get("label")          # 显式短词(自动预选等)优先
                     or {"keep": t("保留", "Keep"),
                         "pending": t("待定", "Pending"),
                         "reject": t("拒绝", "Reject")}.get(
                             new, t("清除标记", "Clear marks")))
        return {"kind": kind, "n": len(ids), "label": label, "ids": ids}
