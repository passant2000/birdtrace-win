# -*- coding: utf-8 -*-
"""P0-01 静态站输出目录破坏性风险专项安全测试。

全部在独立临时目录运行；证明危险目标未被移动/覆盖/删除。
覆盖：图库根/照片目录/上级目录/大小写/符号链接/junction/路径别名/
盘符根/非空普通目录/合法站点更新/临时与旧目录冲突/替换异常/回滚异常/
检查后目标被替换/中断恢复。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import stat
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


def snap(root: Path, *, ignore_thumbnails: bool = False) -> dict:
    root = Path(root)
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if ignore_thumbnails and rel.split("/", 1)[0] == "thumbnails":
            continue
        if p.is_file():
            out[rel] = ("f", hashlib.sha256(p.read_bytes()).hexdigest())
        else:
            out[rel] = ("d",)
    return out


def load_b6_helpers():
    path = PROJ / "tools" / "verify_b6_priv_001.py"
    spec = importlib.util.spec_from_file_location("_v_b6_priv", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def expect_reject(ss, fn, label):
    try:
        fn()
    except ss.SitePathSafetyError as exc:
        check(True, "%s -> 拒绝（%s）" % (label, str(exc)[:80]))
        return True
    except Exception as exc:
        check(False, "%s -> 非预期异常 %r" % (label, exc))
        return False
    check(False, "%s -> 未拒绝" % label)
    return False


def make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       capture_output=True)
    return r.returncode == 0 and link.exists()


def main() -> int:
    helpers = load_b6_helpers()
    from app.core import static_site as ss
    from app.core.fs_safety import canonical_path

    td = Path(tempfile.mkdtemp(prefix="bt_p0_site_"))
    try:
        # 夹具：图库根 td/lib，照片目录 td/album/photos（测试照片目录上级 td/album）
        libdir = td / "lib"
        album = td / "album"
        photodir = album / "photos"
        photodir.mkdir(parents=True)
        libdir.mkdir(parents=True)
        img = helpers.make_img(photodir / "a.jpg", (120, 30, 30))
        # 另一张在 td/photos 用于上级目录测试
        photos2 = td / "photos"
        photos2.mkdir()
        img2 = helpers.make_img(photos2 / "b.jpg", (30, 120, 30))
        h1 = helpers.photo_hash("a")
        h2 = helpers.photo_hash("b")
        lib = helpers.FakeSitelib(libdir)
        lib.photo_paths = {h1: str(img), h2: str(img2)}
        lib.data = helpers.make_data([
            {"h": h1, "d": "2026-05-20", "cn": "测试鸟", "en": "Test Bird"},
            {"h": h2, "d": "2026-05-21", "cn": "测试鸟", "en": "Test Bird"},
        ])

        # ---------- 危险目标：逐项拒绝且现场不变 ----------
        print("\n[1] 图库根/照片目录/上级目录/普通目录/根目录拒绝")
        lib_snap = snap(libdir)
        album_snap = snap(album)
        photos2_snap = snap(photos2)
        expect_reject(ss, lambda: ss.build_site(lib, libdir),
                      "目标=图库根目录")
        check(snap(libdir) == lib_snap, "图库根目录未被改动")
        expect_reject(ss, lambda: ss.build_site(lib, photodir),
                      "目标=照片目录")
        check(snap(album) == album_snap, "照片目录未被改动")
        expect_reject(ss, lambda: ss.build_site(lib, td),
                      "目标=图库/照片目录父目录")
        check(snap(libdir) == lib_snap and snap(album) == album_snap
              and snap(photos2) == photos2_snap,
              "父目录及其内图库/照片目录未被改动")
        expect_reject(ss, lambda: ss.build_site(lib, album),
                      "目标=照片目录的上级目录")
        check(snap(album) == album_snap, "照片目录上级未被改动")
        # 目标位于图库内部（后代）
        nested = libdir / "site-nested"
        expect_reject(ss, lambda: ss.build_site(lib, nested),
                      "目标位于图库内部")
        check(not nested.exists(), "未在图库内部创建站点")
        # 非空普通用户目录
        userdir = td / "mydocs"
        userdir.mkdir()
        (userdir / "thesis.docx").write_text("important", encoding="utf-8")
        sub = userdir / "sub"
        sub.mkdir()
        (sub / "keep.txt").write_text("keep", encoding="utf-8")
        us = snap(userdir)
        expect_reject(ss, lambda: ss.build_site(lib, userdir),
                      "目标=非空普通用户目录")
        check(snap(userdir) == us, "用户目录未被移动/覆盖/删除")
        # 盘符根/文件系统根
        rootp = Path(td.anchor)
        expect_reject(ss, lambda: ss.build_site(lib, rootp),
                      "目标=驱动器根 %s" % rootp)
        # 空目录但位于危险关系内？空子目录在照片目录内仍拒绝
        empty_in_photo = photodir / "empty_sub"
        empty_in_photo.mkdir()
        expect_reject(ss, lambda: ss.build_site(lib, empty_in_photo),
                      "目标=照片目录内的空子目录")
        empty_in_photo.rmdir()

        # ---------- 大小写与路径别名 ----------
        print("\n[2] 大小写/路径别名/符号链接/junction")
        lower_alias = Path(str(libdir).upper())
        if os.name == "nt":
            expect_reject(ss, lambda: ss.build_site(lib, lower_alias),
                          "目标=图库根不同大小写")
        dotdot_alias = td / "album" / "photos" / ".." / ".." / "lib"
        expect_reject(ss, lambda: ss.build_site(lib, dotdot_alias),
                      "目标=含 .. 的路径别名指向图库")
        if os.name == "nt":
            junc = td / "alias_junction"
            made = make_junction(junc, libdir)
            check(made, "创建 junction 别名夹具")
            if made:
                expect_reject(ss, lambda: ss.build_site(lib, junc),
                              "目标=junction 指向图库根")
                expect_reject(ss, lambda: ss.build_site(lib, junc / "subsite"),
                              "目标=junction 内路径")
                check(snap(libdir) == lib_snap, "junction 目标图库未被改动")
            # 父目录经 junction 别名指向 td（含图库）
            jpar = td / "alias_parent"
            made2 = make_junction(jpar, td)
            check(made2, "创建上级 junction 别名夹具")
            if made2:
                expect_reject(ss, lambda: ss.build_site(lib, jpar / "lib"),
                              "目标=经 junction 上级别名到图库根")
        # symlink（无权限则尝试 junction 已覆盖 reparse；如实记录）
        sym_ok = False
        try:
            slink = td / "alias_symlink"
            os.symlink(str(libdir), str(slink), target_is_directory=True)
            sym_ok = True
            expect_reject(ss, lambda: ss.build_site(lib, slink),
                          "目标=symlink 指向图库根")
            check(snap(libdir) == lib_snap, "symlink 目标图库未被改动")
            sfile = td / "alias_symlink_photo"
            os.symlink(str(photodir), str(sfile), target_is_directory=True)
            expect_reject(ss, lambda: ss.build_site(lib, sfile),
                          "目标=symlink 指向照片目录")
        except OSError as exc:
            print("SKIP 真实 symlink 创建受权限限制：%s（本机 junction/reparse 已测；"
                  "以下为 symlink 分支逻辑注入验证，non-OS symlink）" % exc)
            # 逻辑注入：以普通目录占位并让 is_reparse_point 把它当 symlink，
            # 验证“目标为 symlink”分支确实拒绝且不触碰目录（不冒充真实 symlink）。
            fake_link = td / "logical_symlink_to_lib"
            fake_link.mkdir()
            sentinel = fake_link / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            orig_reparse = ss.is_reparse_point
            ss.is_reparse_point = lambda p_: (str(Path(p_)) == str(fake_link)
                                             or orig_reparse(p_))
            try:
                expect_reject(ss, lambda: ss.build_site(lib, fake_link),
                              "目标=逻辑注入 symlink（非 OS 真实 symlink）")
            finally:
                ss.is_reparse_point = orig_reparse
            check(sentinel.is_file() and sentinel.read_text(encoding="utf-8") == "keep",
                  "逻辑 symlink 目标目录未被改动")
        # 叶子 symlink 指向普通用户目录也必须拒绝（不能借链接替换/删除）
        if sym_ok:
            userdir2 = td / "user_real"
            userdir2.mkdir()
            (userdir2 / "keep.txt").write_text("keep", encoding="utf-8")
            link2 = td / "user_link"
            os.symlink(str(userdir2), str(link2), target_is_directory=True)
            us2 = snap(userdir2)
            expect_reject(ss, lambda: ss.build_site(lib, link2),
                          "目标=symlink 指向普通用户目录")
            check(snap(userdir2) == us2, "symlink 目标用户目录未被改动")

        # ---------- 合法空目录构建 + 站点更新 ----------
        print("\n[3] 合法空目录构建、站点标记、更新与旧目录清理")
        site = td / "site"
        site.mkdir()
        ret = ss.build_site(lib, site)
        check(ret["species"] == 1 and (site / "index.html").is_file(),
              "空目录构建成功")
        check((site / ss.SITE_MARKER_NAME).is_file(),
              "站点含所有权标记")
        check(not list(td.glob(".site.build-*"))
              and not list(td.glob(".site.old-*")),
              "正常构建后无临时/旧目录残留")
        old_idx = (site / "gallery.json").read_text(encoding="utf-8")
        ret2 = ss.build_site(lib, site)
        check((site / "index.html").is_file()
              and (site / ss.SITE_MARKER_NAME).is_file(),
              "已托管站点可整体更新")
        check(not list(td.glob(".site.old-*")), "更新后旧站点被清理")
        # 非空但无标记目录（即使含站点同名文件）拒绝
        fake_site = td / "fake_site"
        fake_site.mkdir()
        (fake_site / "index.html").write_text("mine", encoding="utf-8")
        fs_snap = snap(fake_site)
        expect_reject(ss, lambda: ss.build_site(lib, fake_site),
                      "非空含 index.html 但无站点标记")
        check(snap(fake_site) == fs_snap, "无标记目录内容未被改动")

        # ---------- 临时/旧目录路径冲突与异常回滚 ----------
        print("\n[4] 临时/旧目录冲突、替换异常、回滚异常")
        # 直接调用 _swap_site_dir：work=dest、父目录不同、无标记均拒绝
        w_bad = td / "w_bad"
        w_bad.mkdir()
        expect_reject(ss, lambda: ss._swap_site_dir(site, site),
                      "work 与 dest 相同")
        expect_reject(ss, lambda: ss._swap_site_dir(w_bad, site),
                      "work 无站点标记")
        other_parent = td / "otherparent"
        other_parent.mkdir()
        w_other = other_parent / "w"
        shutil.copytree(site, w_other)
        expect_reject(ss, lambda: ss._swap_site_dir(w_other, site),
                      "work 父目录与 dest 不同")
        # 未托管旧目录同名模式不得被恢复逻辑删除
        unmanaged_stale = td / ".site.old-manual"
        unmanaged_stale.mkdir()
        (unmanaged_stale / "user.txt").write_text("keep", encoding="utf-8")
        st_snap = snap(unmanaged_stale)
        ss._recover_interrupted_swap(site)
        check(snap(unmanaged_stale) == st_snap,
              "未带标记的 .old-* 目录不被自动删除")
        # 打造一个合法 work 做替换异常测试
        work = td / ".site.build-test"
        work.mkdir()
        shutil.copytree(site, work, dirs_exist_ok=True)
        (work / "new_marker.txt").write_text("new", encoding="utf-8")
        # work 含标记 + 合法站点；dest 当前合法站点
        site_snap = snap(site)
        orig_rename = os.rename
        calls = {"n": 0}

        def fail_second(a, b):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("injected swap failure")
            return orig_rename(a, b)

        os.rename = fail_second
        try:
            try:
                ss._swap_site_dir(work, site)
                check(False, "替换第二步失败应抛错")
            except OSError:
                check(True, "替换第二步失败抛错")
        finally:
            os.rename = orig_rename
        check(snap(site) == site_snap, "替换异常后旧站点恢复逐文件一致")
        check(not list(td.glob(".site.old-*")) or
              all(p.name == ".site.old-manual" for p in td.glob(".site.old-*")),
              "替换异常后不残留真实 old 目录")
        check(work.is_dir() and (work / ss.SITE_MARKER_NAME).is_file(),
              "替换异常后 work 保留供重试/清理")
        # 回滚本身失败：第二次和第三次 rename 均失败
        calls["n"] = 0

        def fail_swap_and_rollback(a, b):
            calls["n"] += 1
            if calls["n"] in (2, 3):
                raise OSError("injected failure %d" % calls["n"])
            return orig_rename(a, b)

        os.rename = fail_swap_and_rollback
        try:
            try:
                ss._swap_site_dir(work, site)
                check(False, "替换+回滚双失败应抛错")
            except ss.SitePathSafetyError as exc:
                check("回滚失败" in str(exc) or "rollback" in str(exc).lower(),
                      "双失败抛 SitePathSafetyError")
        finally:
            os.rename = orig_rename
        olds = [p for p in td.glob(".site.old-*")
                if p.name != ".site.old-manual" and p.is_dir()]
        check(len(olds) == 1, "双失败后保留唯一 old 目录")
        if olds:
            check(snap(olds[0]) == site_snap,
                  "双失败后旧站点内容完整保留在 old 目录（未删除）")
            check(not site.exists() or not (site / "new_marker.txt").exists(),
                  "新站点未替换成功")
            # 恢复夹具
            if not site.exists():
                orig_rename(olds[0], site)
        check(snap(site) == site_snap, "测试夹具恢复旧站点")
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        # old 目录名冲突：uuid 固定为一个已存在目录
        work2 = td / ".site.build-test2"
        shutil.copytree(site, work2)
        collision = td / ".site.old-fixedcol"
        collision.mkdir()
        (collision / "sentinel.txt").write_text("do not overwrite", encoding="utf-8")
        col_snap = snap(collision)
        orig_uuid = ss.uuid.uuid4
        class _FakeU:
            hex = "fixedcollision"
        ss.uuid.uuid4 = lambda: _FakeU()
        try:
            expect_reject(ss, lambda: ss._swap_site_dir(work2, site),
                          "old 目录名冲突")
        finally:
            ss.uuid.uuid4 = orig_uuid
        check(snap(collision) == col_snap and snap(site) == site_snap,
              "old 目录冲突不覆盖且旧站点不变")
        shutil.rmtree(work2, ignore_errors=True)

        # ---------- 检查通过后目标被替换（TOCTOU） ----------
        print("\n[5] 检查后目标被替换的竞态场景")
        # 场景 A：build_site 校验并构建期间，目标被换成另一个带标记的目录
        race_site = td / "race_site"
        shutil.copytree(site, race_site)
        attacker = td / "attacker_dir"
        attacker.mkdir()
        shutil.copyfile(race_site / ss.SITE_MARKER_NAME,
                        attacker / ss.SITE_MARKER_NAME)
        (attacker / "sentinel.txt").write_text("attacker", encoding="utf-8")
        att_snap = snap(attacker)
        orig_build_into = ss._build_site_into

        def build_then_swap_dest(lib_, dest_):
            r = orig_build_into(lib_, dest_)
            # 模拟检查后：把目标目录替换为另一个带 marker 的目录
            tmp_move = td / "race_orig_moved"
            if race_site.exists():
                os.rename(race_site, tmp_move)
            os.rename(attacker, race_site)
            return r

        ss._build_site_into = build_then_swap_dest
        try:
            try:
                ss.build_site(lib, race_site)
                check(False, "目标在检查后被替换应中止")
            except ss.SitePathSafetyError:
                check(True, "目标在检查后被替换 -> 中止")
        finally:
            ss._build_site_into = orig_build_into
        check(snap(race_site) == att_snap,
              "检查后出现的替代目录未被覆盖/删除")
        # 场景 B：_swap_site_dir 内部检查后、rename 前被换走
        race2 = td / "race_site2"
        shutil.copytree(site, race2)
        orig_race_snap = snap(race2)
        attacker2 = td / "attacker_dir2"
        attacker2.mkdir()
        shutil.copyfile(race2 / ss.SITE_MARKER_NAME,
                        attacker2 / ss.SITE_MARKER_NAME)
        (attacker2 / "sentinel.txt").write_text("attacker2", encoding="utf-8")
        att2_snap = snap(attacker2)
        work3 = td / ".race_site2.build-r"
        shutil.copytree(site, work3)
        saved_orig = td / "saved_original"
        calls["n"] = 0

        def swap_on_first_rename(a, b):
            calls["n"] += 1
            if calls["n"] == 1:
                # 在执行 dest->old 前把 dest 换成 attacker2，原 dest 保存
                os.rename.__wrapped__(race2, saved_orig)
                os.rename.__wrapped__(attacker2, race2)
            return os.rename.__wrapped__(a, b)

        real_rename = os.rename
        os.rename = swap_on_first_rename
        swap_on_first_rename.__wrapped__ = real_rename
        try:
            try:
                ss._swap_site_dir(work3, race2)
                check(False, "检查后 rename 前目标被换应中止")
            except ss.SitePathSafetyError:
                check(True, "检查后 rename 前目标被换 -> 检测并中止")
        finally:
            os.rename = real_rename
        check(snap(race2) == att2_snap,
              "被换入的目录已恢复且内容未删除")
        check(not saved_orig.exists() or snap(saved_orig) == orig_race_snap,
              "原站点目录未被破坏")
        if saved_orig.exists():
            shutil.rmtree(saved_orig, ignore_errors=True)
        if work3.exists():
            shutil.rmtree(work3, ignore_errors=True)

        # ---------- 中断恢复仅恢复托管站点 ----------
        print("\n[6] 中断恢复只处理托管站点")
        rec_site = td / "rec_site"
        shutil.copytree(site, rec_site)
        rec_snap = snap(rec_site)
        os.rename(rec_site, td / ".rec_site.old-crash")
        ss._recover_interrupted_swap(rec_site)
        check(rec_site.is_dir() and snap(rec_site) == rec_snap,
              "中断恢复还原带标记旧站点")
        # dest 存在（托管）+ 未托管 stale 不删除
        unmanaged2 = td / "rec_site" / ".unrelated"
        unmanaged2_td = td / ".rec_site.old-userdata"
        unmanaged2_td.mkdir()
        (unmanaged2_td / "x.txt").write_text("user", encoding="utf-8")
        us3 = snap(unmanaged2_td)
        ss._recover_interrupted_swap(rec_site)
        check(snap(unmanaged2_td) == us3, "恢复流程不删除无标记旧目录")

        # ---------- 危险目录全程未被移动/删除（总复核） ----------
        print("\n[7] 总复核")
        check(snap(libdir, ignore_thumbnails=True) == lib_snap,
              "图库根目录用户文件全程一致（仅正常构建生成缩略图缓存）")
        check(snap(album) == album_snap, "照片目录全程一致")
        check(snap(photos2) == photos2_snap, "另一照片目录全程一致")
        check(snap(userdir) == us, "非空用户目录全程一致")
        check((img).is_file() and (img2).is_file(), "源照片仍在")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("\nP0_SITE_SAFETY RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
