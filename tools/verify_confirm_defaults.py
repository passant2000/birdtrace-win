# -*- coding: utf-8 -*-
"""P0-1/P0-2 确认框默认按钮与缺失确认静态核查（UI 设计方向规格 10.1 / 附录 C）。

逐项断言（AST 读源码，不启动界面）：
  [A] 17 项默认按钮不安全 → 现均为 defaultButton=QMessageBox.No，
      其中「重新自动评星（缺指标分支）」自建框默认按钮为「取消」；
  [B] 3 项缺确认 + 1 项部分缺确认 → 均已补确认框且默认 No
      （统一走 app/ui/confirm.py 的 ask_yes_no，默认 default_no=True），
      且确认位于真正执行动作之前；
  [C] 21 项已正确设为 No → 保持 defaultButton=No 未被改动；
  [D] 全库 QMessageBox.question 无安全默认按钮的只剩白名单 C/D 类
      （select_bar「原文件不在这台电脑上」误用 question 无动作）；
  [E] 统一助手 ask_yes_no/confirm_irreversible 存在且默认 No。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_confirm_defaults.py
退出码: 0=ALL PASS; 1=有失败
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FAILED = {"v": False, "n": 0}
_TREES: dict[str, ast.AST] = {}
_SRCS: dict[str, str] = {}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def load(rel: str):
    if rel not in _TREES:
        src = (PROJ / rel).read_text(encoding="utf-8")
        _SRCS[rel] = src
        _TREES[rel] = ast.parse(src)
    return _TREES[rel], _SRCS[rel]


def call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


def owner_of(tree, node) -> str:
    """最近的类 + 最近函数组成的限定名，如 SelectBarMixin._batch_rerecognize。"""
    cls = fn = None
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.lineno <= node.lineno <= n.end_lineno:
            if cls is None or n.lineno > cls.lineno:
                cls = n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.lineno <= node.lineno <= n.end_lineno:
            if fn is None or n.lineno > fn.lineno:
                fn = n
    name = fn.name if fn else "<module>"
    if cls is not None:
        return f"{cls.name}.{name}"
    return name


def _is_no_expr(node) -> bool:
    """QMessageBox.No / QMessageBox.StandardButton.No。"""
    if isinstance(node, ast.Attribute) and node.attr == "No":
        return True
    return False


def default_safe(call: ast.Call) -> bool:
    """question/warning 调用是否把默认按钮设为 No（关键字或第 5 位置参数）。"""
    for kw in call.keywords:
        if kw.arg == "defaultButton":
            return _is_no_expr(kw.value)
    if call_name(call) == "question" and len(call.args) >= 5:
        return _is_no_expr(call.args[4])
    return False


def ask_yes_no_safe(call: ast.Call) -> bool:
    """ask_yes_no 调用未显式传 default_no=False（助手默认 True → No）。"""
    for kw in call.keywords:
        if kw.arg == "default_no":
            return isinstance(kw.value, ast.Constant) and kw.value.value is True
    return True


def all_calls(rel: str) -> list[dict]:
    tree, src = load(rel)
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            cn = call_name(n)
            if cn in ("question", "warning", "ask_yes_no"):
                out.append({
                    "node": n,
                    "kind": cn,
                    "owner": owner_of(tree, n),
                    "line": n.lineno,
                    "src": ast.get_source_segment(src, n) or "",
                })
    return out


# ---------- [A] 17 项默认按钮不安全 → 改后必须为 No / 取消 ----------
# (文件, 限定拥有者, 调用类型, 标题锚点, 说明)
SITES_17 = [
    ("app/ui/species_page.py", "SpeciesPage._batch_change_species",
     "question", "批量改鸟种", "1 鸟种页批量改鸟种"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_change_species",
     "question", "批量改鸟种", "2 时间线批量改鸟种"),
    ("app/ui/species_page.py", "SpeciesPage._batch_annotate",
     "question", "批量标注鸟种", "3 批量标注鸟种"),
    ("app/ui/dup_dialog.py", "DupDialog._adopt_all",
     "question", "全部采用建议", "4 查重「全部采用建议」"),
    ("app/ui/burst_actions.py", "_merge_adjacent",
     "question", "合并相邻帧", "5 合并相邻帧并锁定"),
    ("app/ui/review_page.py", "ReviewPage._not_bird",
     "question", "移到「未识别」", "6 待复核「移到未识别」"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._confirm_mismatch",
     "question", "文件内容不一致", "7 同名文件不一致时更新路径/哈希"),
    # 8 自建框（缺指标分支）单独核查，见 check_custom_cancel_box
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_rerate_auto_rating",
     "question", "重新自动评星", "9 重新自动评星（普通分支）"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_rerecognize",
     "question", "部分原文件缺失", "10 部分原文件缺失仍继续重新识别"),
    ("app/ui/import_page.py", "ImportPage._start_import",
     "question", "确认拍摄地区", "11 确认拍摄地区后开始导入"),
    ("app/ui/import_page.py", "ImportPage._scan_run",
     "question", "新增文件", "12 扫描增量导入新增照片并立即识别"),
    ("app/ui/import_page.py", "ImportPage._scan_run",
     "question", "疑似移动/改名", "13 扫描增量按内容重链疑似记录"),
    ("app/ui/settings_page.py", "SettingsPage.prompt_auto_rating_backfill",
     "question", "为历史照片补算建议星", "14 为历史照片补算建议星"),
    ("app/ui/timeline/actions.py", "ActionsMixin._sync_site_cloud",
     "question", "同步到云端", "15 同步到云端"),
    ("app/ui/timeline/actions.py", "ActionsMixin.on_fin",
     "question", "从照片文件读取星级", "16 从照片文件读取星级并写入数据库"),
    ("app/ui/settings_page.py", "SettingsPage._data_check_done",
     "question", "有新版本数据包", "17 有新版本数据包时更新"),
]

# ---------- [B] 3 项缺确认 + 1 项部分缺确认 → 补确认（默认 No） ----------
SITES_NEW = [
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_write_xmp",
     "ask_yes_no", "写回 XMP", "maybe_write_for_photo_detail",
     "补确认 1 写回 XMP"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_identify_videos",
     "ask_yes_no", "识别视频帧", "extract_frames", "补确认 2 识别视频帧"),
    ("app/ui/burst_actions.py", "change_group_species",
     "ask_yes_no", "整组改鸟种", "set_species_batch", "补确认 3 整组改鸟种"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_writeback_ratings",
     "ask_yes_no", "把星级写回照片", "write_back_batch",
     "补确认 4 星级写回照片（有选区分支）"),
]

# ---------- [C] 21 项已正确设为 No（保持不动） ----------
SITES_21 = [
    ("app/ui/dup_dialog.py", "DupDialog._remove_dropped",
     "question", "从鸟迹移除", "1 从鸟迹移除（查重）"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_remove_ids",
     "question", "从鸟迹移除", "2 从鸟迹移除（时间线）"),
    ("app/ui/viewer.py", "PhotoViewer._remove_photo",
     "question", "从鸟迹移除", "3 从鸟迹移除（查看器）"),
    ("app/ui/collections_page.py", "CollectionsPage._delete_collection",
     "question", "删除作品集", "4 删除作品集"),
    ("app/ui/map_page.py", "SpotEditDialog._delete",
     "question", "删除鸟点", "5 删除鸟点（编辑）"),
    ("app/ui/map_page.py", "SpotDetailDialog._delete",
     "question", "删除鸟点", "6 删除鸟点（详情）"),
    ("app/ui/map_page.py", "MapPage._delete_spot_quick",
     "question", "删除鸟点", "7 删除鸟点（地图弹卡）"),
    ("app/ui/quarantine_dialog.py", "QuarantineDialog._do_move",
     "question", "移入隔离区", "8 移入隔离区"),
    ("app/ui/review_page.py", "ReviewPage._not_bird",
     "question", "删除这条记录", "9 删除这条记录（待复核）"),
    ("app/ui/viewer.py", "PhotoViewer._delete_record",
     "question", "删除识别记录", "10 删除识别记录（查看器）"),
    ("app/ui/last_usable.py", "confirm_last_usable",
     "question", "最后一张可用照片", "11 最后一张可用照片保护"),
    ("app/ui/export_dialog.py", "ExportDialog._run",
     "question", "原地重命名", "12 原地重命名硬盘文件"),
    ("app/ui/spot_dialog.py", "BatchSpotDialog._unmount_all",
     "question", "取消挂载", "13 取消挂载全部"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_writeback_ratings",
     "question", "把星级写回照片", "14 无选区时星级写回全库"),
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_rerecognize",
     "question", "批量重新识别", "15 批量重新识别"),
    ("app/ui/burst_actions.py", "reidentify_group",
     "question", "整组重新识别", "16 整组重新识别"),
    ("app/main.py", "_QtStartupUI.choose_backup",
     "question", "确认恢复", "17 从备份恢复数据库"),
    ("app/ui/settings_page.py", "SettingsPage._restore_builtin",
     "question", "恢复内置数据", "18 恢复内置数据"),
    ("app/ui/settings_page.py", "SettingsPage._toggle_xmp",
     "warning", "开启 XMP 写回", "19 开启 XMP 写回"),
    ("app/ui/settings_page.py", "SettingsPage._toggle_rating_wb",
     "warning", "开启星级写回", "20 开启星级写回"),
    ("app/ui/settings_page.py", "SettingsPage._clear_migration",
     "question", "清除迁徙缓存", "21 清除迁徙缓存"),
]

# C/D 类白名单：确无动作的误用 question（规格附录 C 点名，保持原样）
WHITELIST_CD = [
    ("app/ui/timeline/select_bar.py", "SelectBarMixin._batch_rerecognize",
     "question", "原文件不在这台电脑上"),
]


def match_calls(rel: str, owner: str, kind: str, anchor: str) -> list[dict]:
    return [c for c in all_calls(rel)
            if c["owner"] == owner and c["kind"] == kind
            and anchor in c["src"]]


def check_sites(title: str, sites: list[tuple]):
    print(f"\n[{title}]")
    for rel, owner, kind, anchor, label in sites:
        hits = match_calls(rel, owner, kind, anchor)
        if not check(bool(hits), f"{label}：找到 {rel} {owner} "
                                f"{kind}「{anchor}」"):
            continue
        ok = all(default_safe(c["node"]) for c in hits)
        line = hits[0]["line"]
        check(ok, f"{label}：默认按钮 = No (line {line})")


def check_custom_cancel_box():
    """[A-8] 重新自动评星缺指标分支的自建框：默认按钮 = 取消。"""
    print("\n[A-8 自建框默认按钮]")
    rel = "app/ui/timeline/select_bar.py"
    tree, src = load(rel)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef)
               and n.name == "_batch_rerate_auto_rating"), None)
    if not check(fn is not None, "找到 _batch_rerate_auto_rating"):
        return
    set_defs = [n for n in ast.walk(fn)
                if isinstance(n, ast.Call)
                and call_name(n) == "setDefaultButton"]
    if not check(len(set_defs) == 1,
                 f"自建框只有 1 处 setDefaultButton (got {len(set_defs)})"):
        return
    arg = set_defs[0].args[0] if set_defs[0].args else None
    if not check(isinstance(arg, ast.Name), "默认按钮参数是按钮变量"):
        return
    var_name = arg.id
    btn_call = None
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            for tgt in n.targets:
                if isinstance(tgt, ast.Name) and tgt.id == var_name:
                    btn_call = n.value
    if not check(isinstance(btn_call, ast.Call)
                 and call_name(btn_call) == "addButton",
                 f"{var_name} 由 box.addButton 创建"):
        return
    seg = ast.get_source_segment(src, btn_call) or ""
    check("取消" in seg and "Cancel" in seg and "RejectRole" in seg,
          f"{var_name} 是「取消」按钮 (RejectRole)")
    # 原「继续重算/去补算」不再作为默认按钮
    check("btn_go" not in (ast.get_source_segment(src, set_defs[0]) or "")
          and "btn_backfill" not in
          (ast.get_source_segment(src, set_defs[0]) or ""),
          "默认按钮不是「继续重算/去补算」")


def check_new_confirmations():
    print("\n[B 3 项缺确认 + 1 项部分缺确认]")
    for rel, owner, kind, anchor, action, label in SITES_NEW:
        hits = match_calls(rel, owner, kind, anchor)
        if not check(bool(hits), f"{label}：存在确认框 {kind}「{anchor}」"):
            continue
        check(all(ask_yes_no_safe(c["node"]) for c in hits),
              f"{label}：默认 No (default_no 未传 False)")
        ask_line = hits[0]["line"]
        act_name = action
        tree, _ = load(rel)
        fn_name = owner.split(".")[-1]
        # 在最近函数（含嵌套）里找动作调用行
        fn = None
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and n.name == fn_name:
                if fn is None or n.lineno > fn.lineno:
                    fn = n
        act_lines = []
        if fn is not None:
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and call_name(n) == act_name:
                    act_lines.append(n.lineno)
        check(bool(act_lines) and ask_line < min(act_lines),
              f"{label}：确认框在动作 {act_name} 之前 "
              f"(confirm={ask_line}, action={min(act_lines) if act_lines else '-'})")
    # 有选区分支专属：确认必须在 if valid_sel: 内
    tree, _ = load("app/ui/timeline/select_bar.py")
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef)
               and n.name == "_batch_writeback_ratings"), None)
    if check(fn is not None, "找到 _batch_writeback_ratings"):
        valid_if = next((st for st in fn.body
                         if isinstance(st, ast.If)
                         and isinstance(st.test, ast.Name)
                         and st.test.id == "valid_sel"), None)
        n_ask = 0
        if valid_if is not None:
            for n in ast.walk(valid_if):
                if isinstance(n, ast.Call) and call_name(n) == "ask_yes_no" \
                        and "把星级写回照片" in (ast.get_source_segment(
                            _SRCS["app/ui/timeline/select_bar.py"], n) or ""):
                    n_ask += 1
        check(n_ask == 1, f"有选区分支 if valid_sel: 内有且仅有 1 处补确认 (got {n_ask})")


def check_unchecked_questions():
    """[D] 全库 question 无安全默认按钮的只剩 C/D 白名单。"""
    print("\n[D 全库 QMessageBox.question 安全默认扫描]")
    allowed = set()
    for rel, owner, kind, anchor in WHITELIST_CD:
        allowed.add((rel, owner, anchor))
    bad = []
    seen_allowed = set()
    for path in sorted((PROJ / "app").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(PROJ).as_posix()
        if rel == "app/ui/confirm.py":
            continue   # 助手自身在 [E] 单独核查（默认按钮由 default_no 决定）
        try:
            tree, src = load(rel)
        except SyntaxError as e:
            bad.append((rel, 0, f"<语法错误> {e}"))
            continue
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and call_name(n) == "question"):
                continue
            if default_safe(n):
                continue
            owner = owner_of(tree, n)
            seg = ast.get_source_segment(src, n) or ""
            key = next((k for k in allowed if k[0] == rel and k[1] == owner
                        and k[2] in seg), None)
            if key:
                seen_allowed.add(key)
            else:
                bad.append((rel, n.lineno, " ".join(seg.split())[:70]))
    check(not bad, f"无安全默认按钮的 question 归零（白名单外 {len(bad)} 处）")
    for rel, ln, seg in bad:
        print(f"      - {rel}:{ln} {seg}")
    for key in sorted(allowed):
        check(key in seen_allowed, f"白名单 C/D 仍在（未被误改）: {key[0]} {key[1]}「{key[2]}」")


def check_helper():
    print("\n[E 统一确认助手 app/ui/confirm.py]")
    rel = "app/ui/confirm.py"
    if not check((PROJ / rel).is_file(), f"{rel} 存在"):
        return
    tree, src = load(rel)
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    fn = fns.get("ask_yes_no")
    if not check(fn is not None, "定义 ask_yes_no(parent, title, text, default_no=True)"):
        return
    kwonly = {a.arg: d for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults)}
    check("default_no" in kwonly and isinstance(kwonly["default_no"], ast.Constant)
          and kwonly["default_no"].value is True,
          "ask_yes_no 的 default_no 默认值 = True")
    q_calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
               and call_name(n) == "question"]
    check(len(q_calls) == 1 and any(
        kw.arg == "defaultButton" for kw in q_calls[0].keywords),
        "ask_yes_no 通过 defaultButton 设置默认按钮")
    check("QMessageBox.No if default_no" in src,
          "default_no=True 时默认按钮为 QMessageBox.No")
    cf = fns.get("confirm_irreversible")
    check(cf is not None and "ask_yes_no" in (ast.get_source_segment(src, cf) or ""),
          "confirm_irreversible 复用 ask_yes_no（默认 No）")


def main() -> int:
    print("== P0-1/P0-2 确认框默认按钮与缺失确认静态核查 ==")
    check_sites("A 17 项默认按钮改安全（16 项 question）", SITES_17)
    check_custom_cancel_box()
    check_new_confirmations()
    check_sites("C 21 项已正确设为 No（保持不动）", SITES_21)
    check_unchecked_questions()
    check_helper()
    print(f"\n共 {FAILED['n']} 项断言，{'ALL PASS' if not FAILED['v'] else 'FAILED'}")
    return 0 if not FAILED["v"] else 1


if __name__ == "__main__":
    sys.exit(main())
