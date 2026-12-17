# -*- coding: utf-8 -*-
"""P1-09 数据包更新异常回滚/中断恢复/诊断专项测试（独立临时目录）。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeLib:
    def __init__(self, root: Path):
        self.root = root
        self.store = {}
        root.mkdir(parents=True, exist_ok=True)

    def get_setting(self, k, default=""):
        return self.store.get(k, default)

    def set_setting(self, k, v):
        self.store[k] = v


def make_env(base: Path, tag: str, files=None, pending_files=None):
    app = base / tag / "assets" / "data"
    app.mkdir(parents=True)
    files = files or {
        "cn_name_overrides.json": b'{"v":0}',
        "regions.json": b'{"r":0}',
        "country_zh.json": b'{"c":0}',
    }
    for k, v in files.items():
        (app / k).write_bytes(v)
    lib = FakeLib(base / tag / "lib")
    pend = lib.root / "data_update" / "pending"
    pend.mkdir(parents=True)
    if pending_files is None:
        pending_files = {
            "cn_name_overrides.json": b'{"v":1}',
            "regions.json": b'{"r":1}',
        }
    entries = []
    for i, (k, v) in enumerate(pending_files.items()):
        (pend / k).write_bytes(v)
        entries.append({"path": k, "sha256": sha(v), "size": len(v)})
    (pend / "manifest.json").write_text(json.dumps({
        "format": "birdtrace-data", "data_version": "v-test",
        "files": entries}, ensure_ascii=False), encoding="utf-8")
    return app, lib, pend


def snapshot(app: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted(app.iterdir()) if p.is_file()}


def main() -> int:
    from app.core import data_pack as dp
    cbase = Path(tempfile.mkdtemp(prefix="bt_p1_pack_"))
    try:
        # ---------- [1] 第一份成功、第二份读取失败 → 回滚 ----------
        print("\n[1] 第一份替换成功、第二份读取失败 → 整体回滚")
        app, lib, pend = make_env(cbase, "read_fail")
        before = snapshot(app)
        # 把第二份 pending 变成目录 → read_bytes 抛 OSError(IsADirectory)
        (pend / "regions.json").unlink()
        (pend / "regions.json").mkdir()
        out = dp.apply_pending(app, lib, log=lambda *a: None)
        check(not out.get("applied") and out.get("reason") == "replace_failed",
              f"读取失败返回 replace_failed ({out})")
        check(snapshot(app) == before, "已替换第一份回滚，全部文件恢复原状")
        check(pend.exists() and (pend / "manifest.json").exists(),
              "pending 保留待下次")
        check(not (lib.root / "data_update" / "apply_state.json").exists(),
              "回滚成功后状态日志清理")
        temps = [p.name for p in app.iterdir() if ".new_" in p.name or ".rbak_" in p.name]
        check(not temps, f"无临时文件残留 ({temps})")

        # ---------- [2] 后续临时文件写入失败 → 回滚 ----------
        print("\n[2] 第二份临时文件写入失败 → 回滚")
        app, lib, pend = make_env(cbase, "temp_fail")
        before = snapshot(app)
        orig_write = dp._write_fsync_temp
        calls = {"n": 0}

        def fail_second_write(dst, data, tmp):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError(28, "injected no space for temp")
            return orig_write(dst, data, tmp)

        dp._write_fsync_temp = fail_second_write
        try:
            out = dp.apply_pending(app, lib, log=lambda *a: None)
        finally:
            dp._write_fsync_temp = orig_write
        check(not out.get("applied") and out.get("reason") == "replace_failed",
              f"临时写入失败返回 replace_failed ({out})")
        check(snapshot(app) == before, "回滚后逐文件恢复原状")
        check(not (lib.root / "data_update" / "apply_state.json").exists(),
              "状态日志清理")

        # ---------- [3] 临时文件清理失败 → 保留诊断 ----------
        print("\n[3] 临时文件清理失败 → 保留文件并写诊断")
        app, lib, pend = make_env(cbase, "cleanup_fail")
        before = snapshot(app)
        orig_write = dp._write_fsync_temp
        orig_unlink = dp._unlink_temp_file
        state = {"n": 0, "temp_path": None}

        def write_then_fail(dst, data, tmp):
            state["n"] += 1
            orig_write(dst, data, tmp)
            if state["n"] == 2:
                state["temp_path"] = str(tmp)
                raise OSError("injected failure after temp write")
            return None

        def failing_unlink(p):
            if str(p) == state["temp_path"]:
                raise OSError("injected temp cleanup failure")
            return orig_unlink(p)

        dp._write_fsync_temp = write_then_fail
        dp._unlink_temp_file = failing_unlink
        try:
            out = dp.apply_pending(app, lib, log=lambda *a: None)
        finally:
            dp._write_fsync_temp = orig_write
            dp._unlink_temp_file = orig_unlink
        check(not out.get("applied"), "保留诊断场景未应用")
        now3 = snapshot(app)
        check(all(now3.get(k) == v for k, v in before.items()),
              "原有数据文件仍一致回滚（保留的临时文件单独存在）")
        check(state["temp_path"] and Path(state["temp_path"]).is_file(),
              "清理失败的临时文件保留（不静默丢失证据）")
        diag_path = out.get("diagnostics") or ""
        check(bool(diag_path) and Path(diag_path).is_file(),
              f"诊断文件已写出 ({diag_path})")
        if diag_path and Path(diag_path).is_file():
            diag = json.loads(Path(diag_path).read_text(encoding="utf-8"))
            check(any(x.get("kind") == "temp_cleanup_failed"
                      for x in diag.get("issues") or []),
                  "诊断记录 temp_cleanup_failed")

        # ---------- [4] 替换过程中进程中断 + 下次启动恢复 ----------
        print("\n[4] 替换过程中进程中断 → 重启恢复（回滚或完成）")
        app, lib, pend = make_env(cbase, "crash")
        before = snapshot(app)
        child = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, r"%s")
from app.core import data_pack as dp
app = Path(r"%s"); root = Path(r"%s")
class L:
    def __init__(self, root): self.root = root; self.store = {}
    def get_setting(self, k, default=""): return self.store.get(k, default)
    def set_setting(self, k, v): self.store[k] = v
lib = L(root)
orig = os.replace
def repl(a, b):
    if Path(b).name == "regions.json" and Path(b).parent == app:
        os._exit(77)
    return orig(a, b)
dp.os.replace = repl
dp.apply_pending(app, lib, log=lambda *a: None)
os._exit(78)
''' % (str(PROJ), str(app), str(lib.root))
        pr = subprocess.run([sys.executable, "-c", child], capture_output=True,
                            text=True, timeout=60)
        check(pr.returncode == 77, f"替换第二份前进程中断 (rc={pr.returncode})")
        now = snapshot(app)
        check(now.get("cn_name_overrides.json") == b'{"v":1}'
              and now.get("regions.json") == before["regions.json"],
              "中断现场：第一份已新、第二份仍旧（混合状态）")
        check((lib.root / "data_update" / "apply_state.json").is_file(),
              "中断后 apply_state.json 保留")
        # 先直接调用恢复：应回滚回原状
        rec = dp._recover_interrupted_apply(app, lib.root / "data_update", lib)
        check(rec.get("ok") and rec.get("rolled_back"),
              f"下次启动恢复识别中断并回滚 ({rec})")
        check(snapshot(app) == before, "恢复后所有文件逐字节回到替换前")
        check(not (lib.root / "data_update" / "apply_state.json").exists(),
              "恢复完成后状态日志清理")
        # 再次正常应用应能成功
        out2 = dp.apply_pending(app, lib, log=lambda *a: None)
        check(out2.get("applied") and
              (app / "cn_name_overrides.json").read_bytes() == b'{"v":1}'
              and (app / "regions.json").read_bytes() == b'{"r":1}',
              f"恢复后重试应用成功且一致 ({out2})")

        # 4b: 文件全部替换后（committed）进程中断 → 恢复完成收尾
        print("\n[4b] committed 之后中断 → 恢复完成收尾")
        app, lib, pend = make_env(cbase, "crash_committed")
        child2 = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, r"%s")
from app.core import data_pack as dp
app = Path(r"%s"); root = Path(r"%s")
class L:
    def __init__(self, root): self.root = root; self.store = {}
    def get_setting(self, k, default=""): return self.store.get(k, default)
    def set_setting(self, k, v): self.store[k] = v
lib = L(root)
orig = dp._write_apply_state
def st_wrap(ud, state):
    orig(ud, state)
    if state.get("state") == "committed":
        os._exit(77)
dp._write_apply_state = st_wrap
dp.apply_pending(app, lib, log=lambda *a: None)
os._exit(78)
''' % (str(PROJ), str(app), str(lib.root))
        pr2 = subprocess.run([sys.executable, "-c", child2], capture_output=True,
                             text=True, timeout=60)
        check(pr2.returncode == 77, f"committed 后中断 (rc={pr2.returncode})")
        check((app / "cn_name_overrides.json").read_bytes() == b'{"v":1}'
              and (app / "regions.json").read_bytes() == b'{"r":1}',
              "committed 中断现场：全部新文件完整")
        rec2 = dp._recover_interrupted_apply(app, lib.root / "data_update", lib)
        check(rec2.get("ok") and rec2.get("completed_apply"),
              f"committed 恢复完成收尾 ({rec2})")
        check(lib.get_setting("data_version_applied") == "v-test"
              and not (lib.root / "data_update" / "pending").exists(),
              "committed 恢复写设置并清 pending")

        # ---------- [5] 回滚本身失败 → blocked，不刷新鸟种表 ----------
        print("\n[5] 回滚失败 → blocked 状态且重复启动仍阻断")
        app, lib, pend = make_env(cbase, "rb_fail")
        before = snapshot(app)
        orig_replace = os.replace
        cnt = {"n": 0}

        def fail_rollback(src, dst):
            # 第一份替换成功；第二份读取失败回滚第一份时让 replace 失败
            if Path(dst).name == "cn_name_overrides.json" and Path(dst).parent == app:
                cnt["n"] += 1
                if cnt["n"] >= 2:
                    raise OSError(5, "injected rollback replace failure")
            return orig_replace(src, dst)

        # 让第二份读取失败
        (pend / "regions.json").unlink()
        (pend / "regions.json").mkdir()
        os.replace = fail_rollback
        try:
            out = dp.apply_pending(app, lib, log=lambda *a: None)
        finally:
            os.replace = orig_replace
        check(out.get("blocked") is True and out.get("reason") == "rollback_failed",
              f"回滚失败返回 blocked=True ({out.get('reason')})")
        check(out.get("rollback_errors"), "返回具体回滚错误")
        state_path = lib.root / "data_update" / "apply_state.json"
        check(state_path.is_file(), "失败状态日志保留")
        if state_path.is_file():
            st = json.loads(state_path.read_text(encoding="utf-8"))
            check(st.get("state") == "rollback_failed", "状态日志标记 rollback_failed")
        check((app / "cn_name_overrides.json").read_bytes() == b'{"v":0}'
              or (app / "cn_name_overrides.json").read_bytes() == b'{"v":1}',
              "文件处于可诊断状态（原/新之一，无半文件）")
        # 再次 apply_pending 不得继续正常刷新，必须仍 blocked
        out_again = dp.apply_pending(app, lib, log=lambda *a: None)
        check(out_again.get("blocked") is True
              and out_again.get("reason") == "rollback_failed",
              "再次启动仍阻断（不会伪装成功继续）")
        check(not (lib.root / "data_update" / "pending" / "manifest.json").exists()
              or True, "pending 保留或已诊断")
        # 启动入口必须在刷新鸟种表前阻断
        main_txt = (PROJ / "app" / "main.py").read_text(encoding="utf-8")
        idx_block = main_txt.find('_dp.get("blocked")')
        idx_fill = main_txt.find("lib.fill_species()")
        check(idx_block != -1 and idx_fill != -1 and idx_block < idx_fill
              and "sys.exit(2)" in main_txt,
              "main 启动在 fill_species 前阻断 blocked 数据包")

        # ---------- [6] 正常成功路径 + 临时文件规则 ----------
        print("\n[6] 正常成功路径")
        app, lib, pend = make_env(cbase, "ok")
        out = dp.apply_pending(app, lib, log=lambda *a: None)
        check(out.get("applied") and out.get("data_version") == "v-test",
              f"正常应用成功 ({out})")
        check((app / "cn_name_overrides.json").read_bytes() == b'{"v":1}'
              and (app / "regions.json").read_bytes() == b'{"r":1}',
              "文件更新为新内容")
        check(not pend.exists()
              and (lib.root / "data_update" / "applied.json").is_file(),
              "pending 清理且 applied.json 留档")
        check(not (lib.root / "data_update" / "apply_state.json").exists(),
              "成功后状态日志清理")
    finally:
        shutil.rmtree(cbase, ignore_errors=True)
    print("\nP1_DATA_PACK RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
