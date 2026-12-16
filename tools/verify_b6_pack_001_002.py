# -*- coding: utf-8 -*-
"""BT-PACK-001/002 验证：出厂快照 + 多次增量后完整恢复 + 事务化/回滚。

全部在独立临时目录（临时程序数据副本 + 临时图库）运行，不碰真实 assets/data。
覆盖：
  [1] 出厂快照校验：缺失/损坏/越界路径/非法 sha → 报错
  [2] 经真实 stage_pack+apply_pending 连续 3 次增量更新（不同文件/多次覆盖同一
      文件）→ restore_builtin 逐文件 sha256 与出厂快照一致；非管理文件不动；
      恢复前备份当前状态到 data_backup/restore-*；多余管理文件被移除并备份
  [3] 幂等：再次恢复 restored=0、不产生新备份、文件不变
  [4] 快照来源缺失：找不到与出厂校验值一致的副本 → 报错且不改任何文件
  [5] 中途失败回滚：已写文件回滚、新建文件删除、无半恢复、无 tmp 残留
退出码 0=ALL PASS，1=有失败。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeLib:
    def __init__(self, root: Path):
        self.root = root
        self.store = {}

    def get_setting(self, k, default=""):
        return self.store.get(k, default)

    def set_setting(self, k, v):
        self.store[k] = v


def make_zip(path: Path, entries: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


def manifest_for(ver: str, entries: dict) -> dict:
    return {
        "format": "birdtrace-data", "data_version": ver,
        "built_at": "2026-12-16T10:00:00", "notes": "",
        "files": [{"path": k, "sha256": sha(v), "size": len(v)}
                  for k, v in entries.items()],
    }


def snapshot_dir(p: Path) -> dict:
    return {f.name: sha(f.read_bytes()) for f in p.iterdir() if f.is_file()}


def main() -> int:
    from app.core import data_pack as dp
    td = Path(tempfile.mkdtemp(prefix="bt_b6_pack_"))
    try:
        # ---------- [1] 快照校验 ----------
        print("[1] 出厂快照校验")
        bad = td / "bad_snap"
        bad.mkdir()
        try:
            dp.factory_snapshot(bad)
            check(False, "缺失清单应报错")
        except dp.DataPackError as e:
            check(e.reason == "snapshot_missing",
                  f"缺失清单 → snapshot_missing({e.reason})")
        (bad / dp.BUILTIN_MANIFEST).write_text("{broken", encoding="utf-8")
        try:
            dp.factory_snapshot(bad)
            check(False, "损坏 JSON 应报错")
        except dp.DataPackError as e:
            check(e.reason == "snapshot_corrupt",
                  f"损坏 JSON → snapshot_corrupt({e.reason})")
        for doc, label in (
            ({"format": "other", "data_version": "x", "files": []},
             "format 不对"),
            ({"format": dp.PACK_FORMAT, "data_version": "x",
              "files": [{"path": "../evil.json", "sha256": "0" * 64,
                         "size": 1}]}, "越界路径"),
            ({"format": dp.PACK_FORMAT, "data_version": "x",
              "files": [{"path": "regions.json", "sha256": "zz",
                         "size": 1}]}, "非法 sha256"),
        ):
            (bad / dp.BUILTIN_MANIFEST).write_text(
                json.dumps(doc), encoding="utf-8")
            try:
                dp.factory_snapshot(bad)
                check(False, f"{label}应报错")
            except dp.DataPackError as e:
                check(e.reason == "snapshot_corrupt",
                      f"{label} → snapshot_corrupt({e.reason})")

        # ---------- [2] 多次增量后完整恢复 ----------
        print("[2] 多次增量更新 → 恢复出厂快照（真实 apply_pending 链路）")
        appdata = td / "appcopy" / "assets" / "data"
        appdata.mkdir(parents=True)
        factory = {
            "cn_name_overrides.json": b'{"v": 0, "a": 1}',
            "regions.json": b'{"regions": ["factory"]}',
            "country_zh.json": b'{"CN": "factory"}',
            "iucn_status.json": b'{"code": "LC"}',
        }
        for k, v in factory.items():
            (appdata / k).write_bytes(v)
        snap = {
            "format": dp.PACK_FORMAT, "data_version": "factory-2026-01",
            "built_at": "2026-01-01T00:00:00", "notes": "",
            "files": [{"path": k, "sha256": sha(v), "size": len(v)}
                      for k, v in factory.items()],
        }
        (appdata / dp.BUILTIN_MANIFEST).write_text(
            json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        (appdata / "labels.json").write_bytes(b'{"0": "keep-me"}')  # 非管理
        (appdata / "help_guide.txt").write_bytes(b"help keep")     # 非白名单
        lib = FakeLib(td / "lib")
        lib.root.mkdir()

        def do_update(ver, changes):
            entries = {k: v for k, v in changes.items()}
            zpath = make_zip(td / "packs" / f"pack-{ver}.zip", entries)
            m = manifest_for(ver, entries)
            res = dp.stage_pack(zpath, lib.root / "data_update", m)
            check(res.get("accepted") == len(entries),
                  f"暂存 {ver} accepted={res.get('accepted')}")
            out = dp.apply_pending(appdata, lib, log=lambda *a: None)
            check(out.get("applied"), f"应用 {ver} 成功 ({out.get('reason')})")

        # V1 改 A；V2 改 B；V3 再改 A + C（不同文件、同文件多次覆盖）
        do_update("v1", {"cn_name_overrides.json": b'{"v": 1, "a": 2}'})
        do_update("v2", {"regions.json": b'{"regions": ["v2"]}'})
        do_update("v3", {
            "cn_name_overrides.json": b'{"v": 3, "a": 9}',
            "country_zh.json": b'{"CN": "v3"}',
        })
        # 额外管理文件（不在出厂快照中）应由恢复移除并备份
        (appdata / "bird_culture.sqlite").write_bytes(b"extra-managed")
        pre_restore = {
            "cn_name_overrides.json": (appdata / "cn_name_overrides.json").read_bytes(),
            "regions.json": (appdata / "regions.json").read_bytes(),
            "country_zh.json": (appdata / "country_zh.json").read_bytes(),
            "bird_culture.sqlite": (appdata / "bird_culture.sqlite").read_bytes(),
        }
        check(lib.get_setting("data_version_applied") == "v3",
              "增量更新后 data_version_applied=v3")
        n_backups_before = len([d for d in (lib.root / "data_backup").iterdir()
                                if d.is_dir()])
        out = dp.restore_builtin(appdata, lib, log=lambda *a: None)
        check(out.get("restored") == 3,
              f"恢复 3 个与出厂不一致/缺失文件（实际 {out.get('restored')}）")
        check(out.get("removed") == ["bird_culture.sqlite"],
              f"多余管理文件被移除({out.get('removed')})")
        for k, v in factory.items():
            check((appdata / k).read_bytes() == v
                  and sha((appdata / k).read_bytes()) == sha(v),
                  f"恢复后 {k} 逐字节==出厂快照")
        check((appdata / "labels.json").read_bytes() == b'{"0": "keep-me"}'
              and (appdata / "help_guide.txt").read_bytes() == b"help keep",
              "非管理/非白名单文件未被动")
        check(not (appdata / "bird_culture.sqlite").exists(),
              "快照外的管理文件已移除")
        check(lib.get_setting("data_version_applied") == "",
              "恢复后 data_version_applied 清空")
        # 恢复前备份现状
        rb = out.get("backup")
        check(bool(rb) and Path(rb).is_dir()
              and str(Path(rb).parent) == str(lib.root / "data_backup"),
              f"恢复前备份当前状态到 data_backup/restore-*({rb})")
        for k, v in pre_restore.items():
            bp = Path(rb) / k
            check(bp.is_file() and bp.read_bytes() == v,
                  f"恢复前备份含修改前内容：{k}")
        check(len([d for d in (lib.root / "data_backup").iterdir()
                   if d.is_dir()]) == n_backups_before + 1,
              "新增一个 restore 备份目录，原增量备份保留")
        # 无临时文件残留
        leftovers = [p.name for p in appdata.iterdir()
                     if p.name.endswith(".tmp")]
        check(not leftovers, f"无恢复临时文件残留({leftovers})")

        # ---------- [3] 幂等 ----------
        print("[3] 重复恢复幂等")
        snap_before = snapshot_dir(appdata)
        n_dirs = len([d for d in (lib.root / "data_backup").iterdir()
                      if d.is_dir()])
        out2 = dp.restore_builtin(appdata, lib, log=lambda *a: None)
        check(out2.get("restored") == 0 and out2.get("backup") is None,
              f"重复恢复 restored=0 不新建备份({out2})")
        check(snapshot_dir(appdata) == snap_before, "重复恢复文件不变")
        check(len([d for d in (lib.root / "data_backup").iterdir()
                   if d.is_dir()]) == n_dirs, "重复恢复不新增备份目录")

        # ---------- [4] 快照来源缺失 ----------
        print("[4] 快照来源缺失 → 报错且不修改")
        lib4 = FakeLib(td / "lib4")
        lib4.root.mkdir()
        app4 = td / "app4" / "data"
        app4.mkdir(parents=True)
        for k, v in factory.items():
            (app4 / k).write_bytes(v)
        (app4 / dp.BUILTIN_MANIFEST).write_text(
            json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        # 人为改为未知内容，且没有任何与出厂 sha 一致的备份副本
        (app4 / "regions.json").write_bytes(b'{"regions": ["unknown"]}')
        (lib4.root / "data_backup" / "vX").mkdir(parents=True)
        before4 = snapshot_dir(app4)
        try:
            dp.restore_builtin(app4, lib4, log=lambda *a: None)
            check(False, "缺来源应报错")
        except dp.DataPackError as e:
            check(e.reason == "snapshot_source_missing",
                  f"找不到出厂副本 → snapshot_source_missing({e.reason})")
        check(snapshot_dir(app4) == before4, "报错时文件未被修改")
        check(not any(d.name.startswith("restore-")
                      for d in (lib4.root / "data_backup").iterdir()),
              "预检失败不创建 restore 备份目录")

        # ---------- [5] 中途失败回滚 ----------
        print("[5] 中途失败回滚（无半恢复）")
        lib5 = FakeLib(td / "lib5")
        lib5.root.mkdir()
        app5 = td / "app5" / "data"
        app5.mkdir(parents=True)
        for k, v in factory.items():
            (app5 / k).write_bytes(v)
        (app5 / dp.BUILTIN_MANIFEST).write_text(
            json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        # 备份目录含全部出厂副本
        bdir = lib5.root / "data_backup" / "factory-2026-01"
        bdir.mkdir(parents=True)
        for k, v in factory.items():
            (bdir / k).write_bytes(v)
        # 现状：A 缺失（恢复时需新建）、B/C 被改成未知内容
        (app5 / "cn_name_overrides.json").unlink()
        (app5 / "regions.json").write_bytes(b'{"regions": ["mod"]}')
        (app5 / "country_zh.json").write_bytes(b'{"CN": "mod"}')
        (app5 / "iucn_status.json").write_bytes(b'{"code": "mod"}')
        before5 = snapshot_dir(app5)
        orig_replace = os.replace
        state = {"failed_once": False}

        def flaky_replace(src, dst):
            # 第二个写入文件（按恢复计划 sorted 顺序：cn_name_overrides -> country_zh）
            if (not state["failed_once"]
                    and Path(dst).name == "country_zh.json"):
                state["failed_once"] = True
                raise OSError(5, "injected replace failure")
            return orig_replace(src, dst)
        os.replace = flaky_replace
        try:
            try:
                dp.restore_builtin(app5, lib5, log=lambda *a: None)
                check(False, "中途失败应抛错")
            except dp.DataPackError as e:
                check(e.reason == "restore_failed",
                      f"中途失败 → restore_failed({e.reason})")
        finally:
            os.replace = orig_replace
        check(snapshot_dir(app5) == before5,
              "回滚后逐文件与恢复前一致（新建的 A 被删、已改的保持原样）")
        check(not (app5 / "cn_name_overrides.json").exists(),
              "回滚删除了本次新建的出厂文件")
        check((app5 / "regions.json").read_bytes()
              == b'{"regions": ["mod"]}', "已替换文件已回滚到恢复前内容")
        leftovers5 = [p.name for p in app5.iterdir()
                      if ".restore-" in p.name]
        check(not leftovers5, f"回滚后无临时文件残留({leftovers5})")
        restore_dirs = [d for d in (lib5.root / "data_backup").iterdir()
                        if d.name.startswith("restore-")]
        check(bool(restore_dirs), "失败场景恢复前备份仍保留（供人工核对）")

    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
