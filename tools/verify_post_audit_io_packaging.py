# -*- coding: utf-8 -*-
"""P1-13/14/15: 符号链接/junction 导入策略、增量扫描错误报告、公开打包凭据门禁。"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "packaging"))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def make_jpg(p: Path, data: bytes | None = None):
    p.parent.mkdir(parents=True, exist_ok=True)
    if data is None:
        data = p.read_bytes() if p.exists() else (b"\xff\xd8" + b"x" * 60 + b"\xff\xd9")
    p.write_bytes(data)
    return p


def mk_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       capture_output=True)
    return r.returncode == 0 and link.exists()


def test_symlink_policy(base: Path):
    print("\n[1] P1-13 符号链接/junction 导入策略")
    from app.db import Library
    from app.core import importer
    from app.core.importer import scan_sources, import_files
    root = base / "lib_sym"
    lib = Library(root)
    src = base / "src_sym"
    src.mkdir(parents=True)
    regular = make_jpg(src / "regular.jpg", b"\xff\xd8regularjpeg" + b"r" * 100 + b"\xff\xd9")
    # junction 指向库外目录，不得被遍历/静默导入
    outside = base / "outside_target"
    outside.mkdir()
    make_jpg(outside / "outside.jpg", b"\xff\xd8outsider" + b"o" * 100 + b"\xff\xd9")
    junc = src / "link_to_outside"
    made_j = mk_junction(junc, outside)
    check(made_j, "创建 junction 夹具")
    scanned = scan_sources([src])
    names = {p.name for p in scanned}
    check("regular.jpg" in names, "普通文件可被扫描")
    check("outside.jpg" not in names, "junction 链接目标目录不被遍历导入")
    # 真实 symlink 文件（本机无权限时如实 SKIP 并做逻辑注入测试）
    real_sym = False
    link_file = src / "bird_link.jpg"
    try:
        os.symlink(str(outside / "outside.jpg"), str(link_file))
        real_sym = True
    except OSError as exc:
        print("SKIP 真实文件 symlink 创建受限（Windows 权限）：%s" % exc)
    if real_sym:
        # move/ref 拒绝；copy 复制目标内容
        before_target = (outside / "outside.jpg").read_bytes()
        st = import_files(lib, [link_file], mode="move")
        check(st["added"] == 0 and st["failed"] == 1
              and st["failures"][0]["stage"] == "symlink",
              "move 模式明确拒绝符号链接并解释原因")
        check(link_file.is_symlink() and (outside / "outside.jpg").read_bytes() == before_target,
              "拒绝移动时链接与目标文件均未被改动")
        st2 = import_files(lib, [link_file], mode="ref")
        check(st2["added"] == 0 and st2["failed"] == 1,
              "ref 模式明确拒绝符号链接")
        st3 = import_files(lib, [link_file], mode="copy",
                           dest_root=base / "copy_dest")
        check(st3["added"] == 1 and len(st3["symlink_dereferenced"]) == 1,
              f"copy 模式显式按目标任务内容复制 ({st3.get('symlink_dereferenced')})")
        rec = lib.conn.execute(
            "SELECT path FROM photos WHERE id=?",
            (st3["new_ids"][0],)).fetchone()
        check(Path(rec["path"]).read_bytes() == before_target
              and link_file.is_symlink(),
              "复制的是链接目标内容，链接本身保持不变")
    else:
        # 本机无法创建 symlink：用逻辑注入验证同一策略分支，不冒充真实 symlink
        orig_is_link = importer._is_link_path
        fake_link = src / "fake_link.jpg"
        make_jpg(fake_link, b"\xff\xd8fake" + b"f" * 100 + b"\xff\xd9")
        target_bytes = fake_link.read_bytes()
        importer._is_link_path = lambda p: (os.path.normcase(os.path.abspath(str(p)))
                                            == os.path.normcase(os.path.abspath(str(fake_link))))
        try:
            st = import_files(lib, [fake_link], mode="move")
            check(st["added"] == 0 and st["failed"] == 1
                  and st["failures"][0]["stage"] == "symlink",
                  "move 模式拒绝链接路径（逻辑注入，真实 symlink 受环境限制未测）")
            check(fake_link.is_file() and fake_link.read_bytes() == target_bytes,
                  "拒绝移动时不改变文件对象")
            st2 = import_files(lib, [fake_link], mode="ref")
            check(st2["added"] == 0 and st2["failed"] == 1,
                  "ref 模式拒绝链接路径")
            st3 = import_files(lib, [fake_link], mode="copy",
                               dest_root=base / "copy_dest_logical")
            check(st3["added"] == 1 and len(st3["symlink_dereferenced"]) == 1,
                  "copy 模式按目标文件内容复制并记录策略")
            rec = lib.conn.execute(
                "SELECT path FROM photos WHERE id=?", (st3["new_ids"][0],)).fetchone()
            check(Path(rec["path"]).read_bytes() == target_bytes,
                  "复制目标内容一致")
        finally:
            importer._is_link_path = orig_is_link
    lib.close()


def test_scan_errors(base: Path):
    print("\n[2] P1-14 增量扫描错误/读取失败报告")
    from app.db import Library
    from app.core import scan as scan_mod
    from app.core.scan import scan_increment
    root = base / "lib_scan"
    lib = Library(root)
    sdir = base / "scan_dir"
    sdir.mkdir(parents=True)
    a = make_jpg(sdir / "a.jpg", b"\xff\xd8aaaa" + b"a" * 80 + b"\xff\xd9")
    b = make_jpg(sdir / "b.jpg", b"\xff\xd8bbbb" + b"b" * 80 + b"\xff\xd9")
    n_before = lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
    orig_hash = scan_mod._content_hash

    def flaky_hash(p):
        if Path(p).name == "a.jpg":
            raise PermissionError("injected permission denied")
        return orig_hash(p)

    scan_mod._content_hash = flaky_hash
    try:
        res = scan_increment(lib, sdir)
    finally:
        scan_mod._content_hash = orig_hash
    check(res.get("partial") is True and res.get("ok") is False,
          "单文件 hash 失败 → 标记不完整/partial")
    check(any(Path(x["path"]).name == "a.jpg" and x["stage"] == "hash"
              for x in res.get("failed_files") or []),
          "失败文件记录路径与原因")
    check(any(Path(x["path"]).name == "b.jpg" for x in res.get("new") or []),
          "单文件失败不中断其余文件扫描")
    check(any("不完整" in str(res.get("error")) or "incomplete" in str(res.get("error")).lower()
              for _ in [0]), f"错误信息明确非零新增的失败 ({res.get('error')})")
    # 目录遍历错误（os.walk onerror）→ 部分失败并保留可读文件候选
    orig_walk = scan_mod.os.walk

    def flaky_walk(path, topdown=True, onerror=None, followlinks=False):
        if onerror:
            exc = PermissionError(13, "injected dir denied")
            exc.filename = str(Path(path) / "forbidden_dir")
            onerror(exc)
        yield str(sdir), [], ["a.jpg", "b.jpg"]

    scan_mod.os.walk = flaky_walk
    try:
        res2 = scan_increment(lib, sdir)
    finally:
        scan_mod.os.walk = orig_walk
    check(res2.get("partial") is True and res2.get("ok") is False,
          "目录不可达 → partial/ok=False")
    check(any("forbidden_dir" in str(x.get("path"))
              for x in res2.get("errors") or []),
          "遍历错误记录目录路径")
    check(len(res2.get("new") or []) >= 1,
          "目录部分失败时已读取文件候选保留（不静默显示为零新增）")
    # 文件消失/stat失败
    orig_hash2 = scan_mod._content_hash

    def vanished_hash(p):
        if Path(p).name == "a.jpg":
            raise FileNotFoundError("injected vanished")
        return orig_hash2(p)

    scan_mod._content_hash = vanished_hash
    try:
        res3 = scan_increment(lib, sdir)
    finally:
        scan_mod._content_hash = orig_hash2
    check(res3.get("partial") and any(
        "vanished" in str(x.get("error"))
        for x in res3.get("failed_files") or []),
        "文件消失/读取失败被记录且不崩溃")
    check(lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == n_before,
          "扫描失败不自动修改/删除图库记录")
    # 正常扫描仍 ok
    res4 = scan_increment(lib, sdir)
    check(res4.get("ok") is True and not res4.get("partial"),
          "正常目录扫描 ok=True 且无 partial")
    lib.close()


def test_packaging_gate(base: Path):
    print("\n[3] P1-15 公开打包自动凭据门禁与产物隔离")
    import make_release as mr
    from credential_gate import (CredentialGateError,
                                 enforce_public_credential_gate,
                                 verify_public_dist)
    lay_p = mr.resolve_build_layout([])
    lay_pub = mr.resolve_build_layout(["--public"])
    check(not lay_p["public"] and lay_p["dist"].name == "birdtrace"
          and "dist" in lay_p["dist"].parts and "dist-public" not in lay_p["dist"].parts,
          "个人包产物目录=packaging/dist/birdtrace")
    check(lay_pub["public"] and "dist-public" in lay_pub["dist"].parts,
          "公开包产物目录=packaging/dist-public/birdtrace（目录隔离）")
    check(lay_p["dist"] != lay_pub["dist"], "个人/公开产物目录不同")
    try:
        mr.resolve_build_layout(["--pubilc"])
        check(False, "未知参数应失败")
    except SystemExit:
        check(True, "未知构建参数立即失败（防拼错打成个人包）")
    env_pub = mr.build_env(True)
    env_per = mr.build_env(False)
    check(env_pub.get("BT_PUBLIC_BUILD") == "1", "公开构建设置 BT_PUBLIC_BUILD=1")
    check("BT_PUBLIC_BUILD" not in env_per, "个人构建显式移除 BT_PUBLIC_BUILD")
    spec_txt = (PROJ / "packaging" / "birdtrace.spec").read_text(encoding="utf-8")
    check("app.core.credentials_local" in spec_txt
          and "app.core.credentials_map_local" in spec_txt
          and "BT_PUBLIC_BUILD" in spec_txt,
          "spec 在公开构建排除两个凭据模块")
    rel_src = (PROJ / "packaging" / "make_release.py").read_text(encoding="utf-8")
    check("enforce_public_credential_gate" in rel_src
          and "CredentialGateError" in rel_src
          and rel_src.find("enforce_public_credential_gate")
          < rel_src.find("RELEASE READY"),
          "make_release 公开构建在 RELEASE READY 前自动执行凭据门禁，失败即中止")
    # 合成公开包目录：干净 → 通过
    dist = base / "dist-public-fake" / "birdtrace"
    (dist / "assets" / "data").mkdir(parents=True)
    (dist / "app" / "core").mkdir(parents=True)
    (dist / "assets" / "data" / "regions.json").write_text("{}", encoding="utf-8")
    (dist / "app" / "core" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    secret = b"SECRET_AMAP_TEST_1234567890"
    res_clean = verify_public_dist(dist, values=[secret], run_assert_pkg=False)
    check(res_clean["ok"], "干净公开包通过凭据扫描")
    # 注入禁止的凭据文件
    (dist / "app" / "core" / "credentials_local.py").write_text(
        "CF_TOKEN='SECRET_AMAP_TEST_1234567890'\n", encoding="utf-8")
    res_bad = verify_public_dist(dist, values=[secret], run_assert_pkg=False)
    check(not res_bad["ok"]
          and any("credentials_local.py" in x for x in res_bad["problems"])
          and any("sensitive value" in x for x in res_bad["problems"]),
          "检测到凭据模块/Key 值泄露 → 扫描失败")
    try:
        enforce_public_credential_gate(dist, values=[secret], run_assert_pkg=False)
        check(False, "门禁失败应抛错中止构建")
    except CredentialGateError:
        check(True, "门禁失败抛 CredentialGateError 中止构建")
    (dist / "app" / "core" / "credentials_local.py").unlink()
    (dist / "app" / "core" / "credentials_map_local.pyc").write_bytes(b"x")
    res_bad2 = verify_public_dist(dist, values=[], run_assert_pkg=False)
    check(not res_bad2["ok"], "检测到 credentials_map_local.pyc 也失败")
    (dist / "app" / "core" / "credentials_map_local.pyc").unlink()
    # 值扫描命中普通文件
    (dist / "assets" / "data" / "leak.json").write_text(
        '{"k": "' + secret.decode() + '"}', encoding="utf-8")
    res_bad3 = verify_public_dist(dist, values=[secret], run_assert_pkg=False)
    check(not res_bad3["ok"], "普通文件中的本机凭据值被扫描检出")
    # assert_pkg_100 公开/个人路径隔离
    ap = (PROJ / "tools" / "assert_pkg_100.py").read_text(encoding="utf-8")
    check('"dist-public" if PUBLIC else "dist"' in ap,
          "assert_pkg_100 按 --public 检查隔离后的公开包目录")


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_p1_io_pkg_"))
    try:
        test_symlink_policy(base)
        test_scan_errors(base)
        test_packaging_gate(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nP1_IO_PACKAGING RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
