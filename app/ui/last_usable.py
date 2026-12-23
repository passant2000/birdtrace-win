# -*- coding: utf-8 -*-
"""「最后一张可用照片」防误标/误删保护(2026-12-19 整改)的界面共用确认。

口径在 Library.last_usable_risks() / set_pick_checked() /
remove_photos_checked() / protect_last_usable_rejects():
· 可用照片 = pick != 'reject'(keep/pending/未标记 均算可用);
· 鸟种 = 照片 rank=1 的 eff_code; 可用照片数按不同 photo_id 去重;
· 只有「标为不要(reject)」或「删除」会触发(pending/keep 不触发; 撤销
  还原不触发); 先把风险查询出来弹确认, 用户确认后在落标/删除事务内
  重新校验, 状态已变(出现未确认的风险)则中止。
"""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ..i18n import sname, t


def risk_names(risks) -> str:
    """风险鸟种显示名(中文/英文按当前语言, 缺名回退 code)。"""
    parts = []
    for r in risks or []:
        nm = sname(r.get("cn"), r.get("en")) or str(r.get("code") or "")
        if nm:
            parts.append(nm)
    return t("、", ", ").join(parts)


def warning_text(risks) -> str:
    """统一的「最后一张可用照片」提醒文案。"""
    names = risk_names(risks)
    return t(
        f"这是 {names} 在库里的最后一张可用照片，标为不要（reject）或"
        "删除后该鸟种将没有可用照片，确定吗？",
        f"This is the last usable photo of {names} in the library. "
        "Marking it reject or deleting it will leave no usable photo for "
        "this species. Continue?")


def confirm_last_usable(parent, lib, photo_ids, *, target: str = "reject"
                        ) -> tuple[bool, set[str]]:
    """先查询风险; 有风险则弹确认框。

    返回 (proceed, confirmed_codes): proceed=False 表示用户取消, 调用方
    不得落标/删除; confirmed_codes 是用户已确认的风险鸟种 code 集合,
    传给 set_pick_checked / remove_photos_checked 做事务内复核。无风险
    时不弹框, 返回 (True, set())。
    """
    try:
        risks = lib.last_usable_risks(photo_ids, target)
    except Exception:
        risks = []
    if not risks:
        return True, set()
    r = QMessageBox.question(
        parent, t("最后一张可用照片", "Last usable photo"),
        warning_text(risks), QMessageBox.Yes | QMessageBox.No,
        defaultButton=QMessageBox.No)
    if r != QMessageBox.Yes:
        return False, set()
    return True, {str(x["code"]) for x in risks}


def blocked_text(blocked) -> str:
    """事务内复核发现未确认风险时的中止提示。"""
    names = risk_names(blocked)
    return t(
        f"操作已中止：{names} 在库里将没有可用照片（状态已变化），"
        "请重新确认。",
        f"Aborted: {names} would be left with no usable photo "
        "(state changed). Please confirm again.")


def show_blocked(parent, blocked) -> None:
    """告知用户事务内复核未通过(不写库; 非模态, 不阻塞)。"""
    try:
        from .notify_popup import NotifyPopup
        NotifyPopup.show(parent, blocked_text(blocked), ms=5000)
    except Exception:
        pass
