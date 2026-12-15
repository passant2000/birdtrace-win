# -*- coding: utf-8 -*-
"""数据包与检查更新验证(WP-G3, 2026-12-13)。

覆盖规格 15.5: 内置清单/has_update; 检查更新四种结果(无更新/有更新/
连不上/清单损坏, 用线程里的 http.server 模拟远端); 下载校验失败被拒
(.part 删除)+可取消; 暂存白名单外忽略/路径穿越拒绝/目录条目跳过;
应用备份→替换→中途失败回滚→只读目录不替换→连续失败3次放弃留档;
应用后 fill_species 用新的中文名覆盖重刷(断言数据库里变了); 恢复内置;
build_datapack 两种模式各跑一遍; 设置页「数据与更新」卡六个控件;
启动冒烟(子进程真窗启动, 10秒仍存活再结束)。

自包含: 一切临时数据放 data/_data_pack_test/ (远端服务目录/程序目录
副本/若干临时图库), 结束整个删除; 全程不碰真实安装目录, 不改仓库
assets/data/ 的任何内容。用法: python tools/verify_data_pack.py
(真实窗口平台, 合成数据, 不跑模型不联网——远端是本机回环端口)。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

TEST = PROJ / "data" / "_data_pack_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def w_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def make_zip(zip_path: Path, entries: dict, dir_entries=(), symlink=()):
    """entries={归档名: 字节}; dir_entries=目录条目名; symlink=符号链接条目名。"""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in dir_entries:
            zi = zipfile.ZipInfo(name)
            zi.external_attr = (0o40755 << 16) | 0x10   # 目录
            z.writestr(zi, b"")
        for name in symlink:
            zi = zipfile.ZipInfo(name)
            zi.create_system = 3                        # Unix
            zi.external_attr = (0o120777 << 16)         # S_IFLNK
            z.writestr(zi, b"target.json")
        for name, data in entries.items():
            z.writestr(name, data)
    return zip_path


class _RemoteServer(threading.Thread):
    """线程里的 http.server: 把 TEST/remote 当站点根, 模拟更新服务。"""

    def __init__(self, root: Path):
        super().__init__(daemon=True)
        self.root = root
        self.httpd = None
        self.port = 0

    def start(self):
        import functools
        import http.server
        root = str(self.root)
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=root)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        super().start()
        return self

    def run(self):
        self.httpd.serve_forever()

    def stop(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()

    def base_url(self):
        return f"http://127.0.0.1:{self.port}/"


def settle_before_exit():
    """收尾(照 verify_culling_fix): 防退出阶段偶发崩溃——等线程池排空→
    关顶层窗口→processEvents。"""
    import gc
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if TEST.exists():
        shutil.rmtree(TEST)
    TEST.mkdir(parents=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(TEST, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def run(app):
    from app.core import data_pack

    appdata = TEST / "appcopy" / "assets" / "data"   # 临时「程序目录副本」
    remote = TEST / "remote"

    # 程序目录副本: 只复制几个小数据文件(species_catalog/labels 供
    # fill_species 用, 后两者不在白名单、永远不该被数据包碰到)
    small = ("cn_name_overrides.json", "country_zh.json", "iucn_status.json",
             "regions.json", "species_catalog.json", "labels.json")
    orig = {}
    for name in small:
        data = (PROJ / "assets" / "data" / name).read_bytes()
        orig[name] = data
        w_bytes(appdata / name, data)

    # 内置清单(版本 2026-11-01, 指向副本里现存的白名单文件)
    builtin_ver = "2026-11-01"
    manifest0 = {
        "format": data_pack.PACK_FORMAT,
        "data_version": builtin_ver,
        "built_at": "2026-11-01T08:00:00",
        "notes": "测试内置基线",
        "files": [{"path": n, "sha256": sha256_hex(orig[n]),
                   "size": len(orig[n])}
                  for n in ("cn_name_overrides.json", "country_zh.json",
                            "iucn_status.json", "regions.json")],
    }
    w_bytes(appdata / data_pack.BUILTIN_MANIFEST,
            json.dumps(manifest0, ensure_ascii=False).encode("utf-8"))

    # 远端数据包: 改一个鸟种的中文名(cn_name_overrides.json)
    overrides = json.loads(orig["cn_name_overrides.json"].decode("utf-8"))
    catalog = json.loads(orig["species_catalog.json"].decode("utf-8"))
    code0 = catalog[0]["code"]
    new_cn = "数据包新中名"
    overrides2 = dict(overrides)
    overrides2[code0] = new_cn
    ov2_bytes = json.dumps(overrides2, ensure_ascii=False,
                           indent=1).encode("utf-8")
    pack_ver = "2026-12-20"
    zip_path = make_zip(TEST / "src" / f"birdtrace-data-{pack_ver}.zip",
                        {"cn_name_overrides.json": ov2_bytes})
    zip_raw = zip_path.read_bytes()
    rmanifest = {
        "format": data_pack.PACK_FORMAT,
        "data_version": pack_ver,
        "built_at": "2026-12-20T08:00:00",
        "notes": "测试包",
        "url": "",
        "sha256": sha256_hex(zip_raw),
        "size": len(zip_raw),
        "files": [{"path": "cn_name_overrides.json",
                   "sha256": sha256_hex(ov2_bytes), "size": len(ov2_bytes)}],
    }

    libs = []

    def make_lib(name):
        from app.db import Library
        lib = Library(TEST / name)
        libs.append(lib)
        return lib

    # ---------- [1] 内置清单与 has_update ----------
    print("[1] 内置清单/has_update")
    m = data_pack.builtin_manifest(appdata)
    check(m["data_version"] == builtin_ver and len(m["files"]) == 4,
          f"内置清单读取正常(版本{m['data_version']}, {len(m['files'])}文件)")
    miss = data_pack.builtin_manifest(TEST / "no_such_dir")
    check(miss == {"data_version": "未知", "files": []},
          "清单缺失 → 未知/空(规格兜底)")
    check(not data_pack.has_update({"data_version": builtin_ver}, m, ""),
          "远端版本==内置 → 无更新")
    check(bool(data_pack.has_update({"data_version": pack_ver}, m, "")),
          "远端版本不同且未应用 → 有更新")
    check(not data_pack.has_update({"data_version": pack_ver}, m, pack_ver),
          "远端版本已应用(data_version_applied) → 无更新")
    check(bool(data_pack.has_update({"data_version": pack_ver},
                                    {"data_version": "未知"}, "")),
          "内置清单缺失(未知)而远端有版本 → 有更新")

    # ---------- [2] 检查更新四种结果(本机回环远端) ----------
    print("[2] 检查更新: 无更新/有更新/连不上/清单损坏")
    server = _RemoteServer(remote).start()
    w_bytes(remote / data_pack.REMOTE_MANIFEST,
            json.dumps(rmanifest, ensure_ascii=False).encode("utf-8"))
    got = data_pack.fetch_remote_manifest(server.base_url())
    check(got.get("data_version") == pack_ver and got.get("format")
          == data_pack.PACK_FORMAT, "远端清单拉取正常(含User-Agent请求)")
    # 无更新: 远端版本换成内置版本
    w_bytes(remote / data_pack.REMOTE_MANIFEST,
            json.dumps({**rmanifest, "data_version": builtin_ver},
                       ensure_ascii=False).encode("utf-8"))
    got2 = data_pack.fetch_remote_manifest(server.base_url())
    check(not data_pack.has_update(got2, m, ""), "结果①无更新")
    # 有更新: 换回新版本
    w_bytes(remote / data_pack.REMOTE_MANIFEST,
            json.dumps(rmanifest, ensure_ascii=False).encode("utf-8"))
    got3 = data_pack.fetch_remote_manifest(server.base_url())
    check(data_pack.has_update(got3, m, ""), "结果②有更新")
    # 连不上: 一个没人监听的端口
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dead_port = s.getsockname()[1]
    s.close()
    try:
        data_pack.fetch_remote_manifest(f"http://127.0.0.1:{dead_port}/",
                                        timeout=2.0)
        check(False, "结果③连不上应抛 DataPackError")
    except data_pack.DataPackError as e:
        check("连不上" in str(e), f"结果③连不上 → 人话提示({e})")
    except Exception as e:   # noqa: BLE001
        check(False, f"结果③连不上抛了非 DataPackError: {type(e).__name__}")
    # 清单损坏: JSON 坏 / format 不对
    w_bytes(remote / data_pack.REMOTE_MANIFEST, b"{not json at all")
    try:
        data_pack.fetch_remote_manifest(server.base_url())
        check(False, "结果④a清单损坏应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "corrupt", f"结果④a JSON损坏 → corrupt({e})")
    w_bytes(remote / data_pack.REMOTE_MANIFEST,
            json.dumps({"format": "other", "data_version": "x"}).encode())
    try:
        data_pack.fetch_remote_manifest(server.base_url())
        check(False, "结果④b format不对应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "format", f"结果④b format不对 → format({e})")
    # 恢复正确清单, 并把 zip 也放到站点根(下载用)
    w_bytes(remote / data_pack.REMOTE_MANIFEST,
            json.dumps(rmanifest, ensure_ascii=False).encode("utf-8"))
    w_bytes(remote / f"birdtrace-data-{pack_ver}.zip", zip_raw)

    # 后台worker(QThread)走一遍检查: 信号回到GUI线程
    lib_w = make_lib("lib_worker")
    lib_w.set_setting("data_update_url", server.base_url())
    from app.ui.settings_page import _DataPackWorker
    w = _DataPackWorker(lib_w, appdata)
    w.mode = "check"
    box = {"kind": None, "payload": None}

    def _on_done(kind, payload):
        box["kind"], box["payload"] = kind, payload

    w.finished_work.connect(_on_done)
    w.start()
    t0 = time.time()
    while (box["kind"] is None or w.isRunning()) and time.time() - t0 < 8:
        app.processEvents()
        time.sleep(0.02)
    check(box["kind"] == "check" and (box["payload"] or {}).get(
        "data_version") == pack_ver,
        f"后台worker检查成功回信号(kind={box['kind']})")
    w.wait(3000)

    # ---------- [3] 下载: 校验失败被拒 / 可取消 / 正常落地 ----------
    print("[3] 下载与校验")
    dest = TEST / "dl" / "pack.zip"
    bad = dict(rmanifest, url=server.base_url()
               + f"birdtrace-data-{pack_ver}.zip", sha256="0" * 64)
    try:
        data_pack.download_pack(bad["url"], dest, sha256=bad["sha256"],
                                size=bad["size"])
        check(False, "SHA不符应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "sha" and not dest.exists()
              and not dest.with_name(dest.name + ".part").exists(),
              f"SHA不符 → 拒绝且.part已删({e.reason})")
    try:
        data_pack.download_pack(bad["url"], dest, sha256=rmanifest["sha256"],
                                size=bad["size"] + 5)
        check(False, "字节数不符应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "size" and not dest.exists(),
              "字节数不符 → 拒绝且不留半截文件")
    try:
        data_pack.download_pack(bad["url"], dest, cancel_cb=lambda: True)
        check(False, "取消应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "cancelled" and not dest.exists(),
              "取消 → cancelled且.part已删")
    prog = {"n": 0}

    def _prog(cur, total):
        prog["n"] += 1

    data_pack.download_pack(bad["url"], dest, progress_cb=_prog,
                            sha256=rmanifest["sha256"],
                            size=rmanifest["size"])
    check(dest.exists() and dest.read_bytes() == zip_raw,
          "正常下载落地且字节一致")
    check(prog["n"] > 0, f"进度回调有被调用({prog['n']}次)")

    # ---------- [4] 暂存: 白名单外忽略 / 路径穿越拒绝 / 目录条目跳过 ----------
    print("[4] 暂存 stage_pack")
    stage_root = TEST / "lib_stage" / "data_update"
    labels_b = orig["labels.json"]
    zip1 = make_zip(TEST / "src" / "pack1.zip", {
        "cn_name_overrides.json": ov2_bytes,      # 白名单内, 清单里有
        "labels.json": labels_b,                  # 白名单外 → 忽略
        "evil.txt": b"nope",                      # 白名单外 → 忽略
    }, dir_entries=("folder/",))                  # 目录条目 → 跳过
    m1 = dict(rmanifest, files=[rmanifest["files"][0]])
    res = data_pack.stage_pack(zip1, stage_root, m1)
    pending = stage_root / "pending"
    check(res == {"accepted": 1, "ignored": 2},
          f"接受1个/忽略2个白名单外({res})")
    check((pending / "cn_name_overrides.json").read_bytes() == ov2_bytes
          and (pending / "manifest.json").exists()
          and not (pending / "labels.json").exists(),
          "白名单文件落盘+清单写出, labels.json 没进 pending")
    # 路径穿越/绝对路径/盘符/符号链接 → 整体拒绝, 不留半截 pending
    for evil, tag in (({"../evil.json": b"x"}, "含.."),
                      ({"a/../../evil.json": b"x"}, "中间含.."),
                      ({"C:/evil.json": b"x"}, "盘符"),
                      ({"/abs/evil.json": b"x"}, "绝对路径")):
        zipx = make_zip(TEST / "src" / "evil.zip", evil)
        try:
            data_pack.stage_pack(zipx, stage_root, m1)
            check(False, f"{tag}条目应拒绝")
        except data_pack.DataPackError as e:
            check(e.reason == "path" and not pending.exists(),
                  f"{tag}条目 → 拒绝且清掉pending({e.reason})")
    zipsym = make_zip(TEST / "src" / "sym.zip", {"cn_name_overrides.json":
                                                 ov2_bytes},
                      symlink=("link/evil.json",))
    try:
        data_pack.stage_pack(zipsym, stage_root, m1)
        check(False, "符号链接条目应拒绝")
    except data_pack.DataPackError as e:
        check(e.reason == "path", f"符号链接条目 → 拒绝({e.reason})")
    # 全是白名单外 → accepted=0, 不写清单不留 pending
    zip0 = make_zip(TEST / "src" / "pack0.zip",
                    {"labels.json": labels_b, "species_catalog.json":
                     orig["species_catalog.json"]})
    res0 = data_pack.stage_pack(zip0, stage_root, m1)
    check(res0 == {"accepted": 0, "ignored": 2}
          and not (stage_root / "pending").exists(),
          f"全白名单外 → accepted=0 不留半截暂存({res0})")

    # ---------- [5] 应用: 备份 → 替换 ----------
    print("[5] 应用 apply_pending: 备份/替换/设置")
    lib_a = make_lib("lib_apply")
    res = data_pack.stage_pack(zip_path, lib_a.root / "data_update", rmanifest)
    check(res["accepted"] == 1, "正式包暂存进 lib_apply")
    before = (appdata / "cn_name_overrides.json").read_bytes()
    out = data_pack.apply_pending(appdata, lib_a, log=lambda *_: None)
    check(out.get("applied") and out.get("data_version") == pack_ver,
          f"应用成功(out={out})")
    check((appdata / "cn_name_overrides.json").read_bytes() == ov2_bytes,
          "程序目录文件已被替换成包里的新内容")
    bak = lib_a.root / "data_backup" / builtin_ver / "cn_name_overrides.json"
    check(bak.exists() and bak.read_bytes() == before,
          f"旧文件先备份到 data_backup/{builtin_ver}/ 且字节=原文件")
    check(not (lib_a.root / "data_update" / "pending").exists()
          and (lib_a.root / "data_update" / "applied.json").exists(),
          "pending/ 已清, applied.json 已留档")
    check(lib_a.get_setting("data_version_applied", "") == pack_ver
          and lib_a.get_setting("data_update_notice", "") == "1",
          "设置 data_version_applied / data_update_notice=1 已写")

    # ---------- [6] 应用后 fill_species 用新中文名重刷 ----------
    print("[6] fill_species 新中文名覆盖重刷")
    import app.db as app_db
    old_assets = app_db.ASSETS
    app_db.ASSETS = appdata.parent                 # appcopy/assets
    try:
        lib_s = make_lib("lib_species")
        lib_s.fill_species()
        cn_before = lib_s.species_info(code0)["cn"]
        check(cn_before == new_cn and cn_before != "二次改名乙",
              f"重刷前库里是[5]应用过的名字({cn_before})")
        # 再做一个新包: 把同一种的中文名改成另一个(验证覆盖重刷的是
        # 「数据包里的新名」, 不是启动残留)
        ov3 = json.dumps(dict(overrides, **{code0: "二次改名乙"}),
                         ensure_ascii=False, indent=1).encode("utf-8")
        zip3 = make_zip(TEST / "src" / f"birdtrace-data-{pack_ver}-b.zip",
                        {"cn_name_overrides.json": ov3})
        m3 = dict(rmanifest, files=[{"path": "cn_name_overrides.json",
                                     "sha256": sha256_hex(ov3),
                                     "size": len(ov3)}])
        data_pack.stage_pack(zip3, lib_s.root / "data_update", m3)
        out = data_pack.apply_pending(appdata, lib_s, log=lambda *_: None)
        check(out.get("applied"), "第二个包应用成功")
        lib_s.set_setting("species_data_version", "")   # 主程序同款动作
        lib_s.fill_species()
        cn_after = lib_s.species_info(code0)["cn"]
        check(cn_after == "二次改名乙",
              f"fill_species 用数据包的中文名覆盖重刷({cn_before} → {cn_after})")
    finally:
        app_db.ASSETS = old_assets

    # ---------- [7] 恢复内置 ----------
    print("[7] 恢复内置 restore_builtin")
    out = data_pack.restore_builtin(appdata, lib_a, log=lambda *_: None)
    check(out.get("restored", 0) >= 1
          and (appdata / "cn_name_overrides.json").read_bytes() == before,
          f"从最近备份恢复({out.get('restored')}个文件), 内容回到内置")
    check(lib_a.get_setting("data_version_applied", "") == "",
          "恢复后 data_version_applied 已清(回到内置基线)")
    try:
        data_pack.restore_builtin(appdata, make_lib("lib_nobak"))
        check(False, "无备份应抛错")
    except data_pack.DataPackError as e:
        check(e.reason == "no_backup", f"无备份 → no_backup({e})")

    # ---------- [8] 只读目录不替换 / 中途失败回滚 / 连续3次放弃留档 ----------
    print("[8] 只读目录/中途失败回滚/连续失败放弃")
    notdir = TEST / "not_a_dir"
    notdir.write_text("file, not a directory")
    lib_r = make_lib("lib_ro")
    data_pack.stage_pack(zip_path, lib_r.root / "data_update", rmanifest)
    out = data_pack.apply_pending(notdir, lib_r, log=lambda *_: None)
    err = lib_r.get_setting("data_update_error", "")
    check(out.get("reason") == "assets_readonly" and "不可写" in err,
          f"程序目录不可写 → 不替换并写 data_update_error({out['reason']})")
    check((lib_r.root / "data_update" / "pending" / "manifest.json").exists(),
          "只读失败时 pending/ 原样保留(下次再试)")
    # 目标文件被占用(G3-4: 另开一个鸟迹窗口的场景) → busy 提示, 不替换
    lib_k = make_lib("lib_busy")
    data_pack.stage_pack(zip_path, lib_k.root / "data_update", rmanifest)
    h = open(appdata / "cn_name_overrides.json", "rb")   # 占住目标文件
    try:
        out = data_pack.apply_pending(appdata, lib_k, log=lambda *_: None)
    finally:
        h.close()
    err = lib_k.get_setting("data_update_error", "")
    check(not out.get("applied") and "请先关闭其他鸟迹窗口" in err,
          f"目标文件被占用 → 提示先关闭其他鸟迹窗口({out.get('reason')})")
    out = data_pack.apply_pending(appdata, lib_k, log=lambda *_: None)
    check(out.get("applied"), "释放占用后重试 → 应用成功")
    data_pack.restore_builtin(appdata, lib_k, log=lambda *_: None)
    check((appdata / "cn_name_overrides.json").read_bytes() == before,
          "busy场景后已还原程序目录, 不影响后续断言")
    # 中途失败回滚: 两文件包, 第二个在暂存后被改动(sha对不上)
    rb_ov = json.dumps(dict(overrides, **{code0: "回滚后不应出现"}),
                       ensure_ascii=False).encode("utf-8")
    zip2 = make_zip(TEST / "src" / "pack2.zip", {
        "regions.json": orig["regions.json"],
        "cn_name_overrides.json": rb_ov,
    })
    m2 = dict(rmanifest, files=[
        {"path": "regions.json", "sha256": sha256_hex(orig["regions.json"]),
         "size": len(orig["regions.json"])},
        {"path": "cn_name_overrides.json", "sha256": sha256_hex(rb_ov),
         "size": len(rb_ov)}])
    lib_b = make_lib("lib_rollback")
    data_pack.stage_pack(zip2, lib_b.root / "data_update", m2)
    # 篡改 pending 里的第二个文件: 应用时 sha 再核对会失败
    w_bytes(lib_b.root / "data_update" / "pending" / "cn_name_overrides.json",
            b"tampered")
    out = data_pack.apply_pending(appdata, lib_b, log=lambda *_: None)
    check(not out.get("applied") and out.get("reason") == "replace_failed",
          f"中途失败(out.reason={out.get('reason')})")
    check((appdata / "regions.json").read_bytes() == orig["regions.json"]
          and (appdata / "cn_name_overrides.json").read_bytes() == before,
          "已替换的 regions.json 已回滚, 另一文件未被碰")
    check((lib_b.root / "data_update" / "pending" / "manifest.json").exists(),
          "失败后 pending/ 保留")
    check(lib_b.get_setting("data_update_fails", "0") == "1",
          f"失败计数=1(得{lib_b.get_setting('data_update_fails', '0')})")
    # 再连续两次失败 → 第3次放弃并留档
    out2 = data_pack.apply_pending(appdata, lib_b, log=lambda *_: None)
    out3 = data_pack.apply_pending(appdata, lib_b, log=lambda *_: None)
    ud = lib_b.root / "data_update"
    archived = [d.name for d in ud.iterdir()
                if d.name.startswith("pending.failed-")]
    check(out2.get("reason") == "replace_failed" and out3.get("reason")
          == "gave_up" and len(archived) == 1,
          f"第3次连续失败 → 放弃并改名留档({archived})")
    check(lib_b.get_setting("data_update_fails", "-1") == "0",
          "放弃后失败计数归零")
    check((appdata / "cn_name_overrides.json").read_bytes() == before,
          "放弃留档不动程序目录文件")

    # ---------- [9] build_datapack 两种模式 ----------
    print("[9] build_datapack: --write-builtin / --pack")
    out1 = TEST / "out1"
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(PROJ / "tools" / "build_datapack.py"),
         "--write-builtin", "--src", str(appdata), "--out", str(out1)],
        capture_output=True, cwd=str(PROJ))
    txt = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    m1f = out1 / data_pack.BUILTIN_MANIFEST
    ok1 = r.returncode == 0 and m1f.exists()
    check(ok1, f"--write-builtin 退出码0且清单落盘(rc={r.returncode})"
               + ("" if ok1 else f" 输出尾部: {txt[-400:]}"))
    if ok1:
        mm = json.loads(m1f.read_text(encoding="utf-8"))
        paths = {f["path"] for f in mm["files"]}
        want = {"cn_name_overrides.json", "country_zh.json",
                "iucn_status.json", "regions.json"}
        check(mm["format"] == data_pack.PACK_FORMAT and paths == want,
              f"内置清单只扫白名单且跳过缺失文件({sorted(paths)})")
        allmatch = all(sha256_hex((appdata / f["path"]).read_bytes())
                       == f["sha256"] and (appdata / f["path"]).stat().st_size
                       == f["size"] for f in mm["files"])
        check(allmatch, "内置清单的 sha256/size 与实际文件一致")
    # --pack: 基线里是旧 overrides, 源目录里改过 → 只打有变化的那个文件
    packsrc = TEST / "packsrc"
    w_bytes(packsrc / "cn_name_overrides.json", ov2_bytes)
    w_bytes(packsrc / data_pack.BUILTIN_MANIFEST,
            json.dumps({"format": data_pack.PACK_FORMAT,
                        "data_version": builtin_ver,
                        "files": [{"path": "cn_name_overrides.json",
                                   "sha256": sha256_hex(orig[
                                       "cn_name_overrides.json"]),
                                   "size": len(orig["cn_name_overrides.json"])
                                   }]},
                       ensure_ascii=False).encode("utf-8"))
    out2d = TEST / "out2"
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(PROJ / "tools" / "build_datapack.py"),
         "--pack", pack_ver, "--notes", "测试包", "--url",
         f"http://127.0.0.1:9/{pack_ver}/", "--src", str(packsrc),
         "--out", str(out2d)],
        capture_output=True, cwd=str(PROJ))
    txt = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace")
    zp = out2d / f"birdtrace-data-{pack_ver}.zip"
    mp = out2d / data_pack.REMOTE_MANIFEST
    ok2 = r.returncode == 0 and zp.exists() and mp.exists()
    check(ok2, f"--pack 退出码0且 zip/清单 落盘(rc={r.returncode})"
               + ("" if ok2 else f" 输出尾部: {txt[-400:]}"))
    if ok2:
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
        rm = json.loads(mp.read_text(encoding="utf-8"))
        zraw = zp.read_bytes()
        check(names == ["cn_name_overrides.json"],
              f"只打相对基线有变化的文件({names})")
        check(rm.get("url") and rm.get("sha256") == sha256_hex(zraw)
              and rm.get("size") == len(zraw),
              "远端清单比内置多 url/sha256/size 三个字段且指向zip本身")
        check(rm["files"][0]["sha256"] == sha256_hex(ov2_bytes),
              "清单里的文件 sha 是打包内容的新 sha")
    # 无变化 → 空包(只清单)
    out3d = TEST / "out3"
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(PROJ / "tools" / "build_datapack.py"),
         "--pack", "2026-12-21", "--src", str(appdata), "--out", str(out3d)],
        capture_output=True, cwd=str(PROJ))
    mp3 = out3d / data_pack.REMOTE_MANIFEST
    ok3 = r.returncode == 0 and mp3.exists()
    check(ok3, f"--pack 无变化也出清单(rc={r.returncode})")
    if ok3:
        rm3 = json.loads(mp3.read_text(encoding="utf-8"))
        check(rm3["files"] == [], "基线一致 → 空包(files=[])")

    # ---------- [10] 设置页「数据与更新」卡: 六个控件 ----------
    print("[10] 设置页「数据与更新」卡")
    lib_p = make_lib("lib_page")
    lib_p.set_setting("data_update_url", server.base_url())

    class _Win:
        assets = appdata.parent          # appcopy/assets
        worker = None

    from app.ui.settings_page import SettingsPage
    page = SettingsPage(lib_p, _Win())
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    six = {
        "版本显示": getattr(page, "data_ver_label", None),
        "检查更新按钮": getattr(page, "data_check_btn", None),
        "自动检查开关": getattr(page, "data_auto_toggle", None),
        "恢复内置按钮": getattr(page, "data_restore_btn", None),
        "更新地址输入框": getattr(page, "data_url_edit", None),
        "说明文案": getattr(page, "data_hint", None),
    }
    for name, wdg in six.items():
        check(wdg is not None, f"控件在: {name}")
    check(page.data_auto_toggle._checked is False,
          "「自动检查更新」默认关")
    check(builtin_ver in page.data_ver_label.text(),
          f"版本显示取内置清单({page.data_ver_label.text()})")
    check(not page.data_restore_btn.isEnabled(),
          "无备份时「恢复内置数据」置灰")
    check(page.data_url_edit.text() == server.base_url(),
          "更新地址输入框回填已存的设置值")
    check(data_pack.DEFAULT_DATA_URL in page.data_url_edit.placeholderText(),
          "占位文案展示内置地址(DEFAULT_DATA_URL)")
    page.hide()

    # ---------- [10b] 「已是最新」弹窗: 哨兵值只翻显示层 ----------
    # 内置清单缺失时 data_version 是哨兵「未知」(数据值, 不动); 英文界面
    # 弹的「已是最新」也须显示 Unknown 而非中文哨兵——同
    # _refresh_data_version 的处理(仅显示层翻译, 见 settings_page)。
    from app import i18n
    from PySide6.QtWidgets import QMessageBox

    class _WinNoAssets:
        assets = TEST / "no_assets"    # 无清单目录 → 内置版本即哨兵「未知」
        worker = None

    page_m = SettingsPage(lib_p, _WinNoAssets())
    recorded = {}
    _real_info = QMessageBox.information

    def _rec_info(_parent, _title, text, *a, **k):
        recorded["text"] = text
        return QMessageBox.StandardButton.Ok

    QMessageBox.information = staticmethod(_rec_info)
    old_lang = i18n.lang()
    try:
        i18n.set_lang("en")
        # 与内置同版本的清单(内置缺清单→版本即哨兵) → 无更新 → 弹「已是最新」
        page_m._data_check_done("ok", {"data_version": "未知"})
    finally:
        QMessageBox.information = _real_info
        i18n.set_lang(old_lang or "zh")
    got_text = recorded.get("text", "")
    check("未知" not in got_text and "Unknown" in got_text,
          f"英文模式哨兵显示 Unknown 不冒中文({got_text})")

    # ---------- [11] 启动冒烟: 子进程真窗 10 秒 ----------
    print("[11] 启动冒烟(子进程 -m app.main)")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "app.main",
         "--library", str(TEST / "smoke_lib")],
        cwd=str(PROJ), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    early = None
    t0 = time.time()
    while time.time() - t0 < 10:
        rc = proc.poll()
        if rc is not None:
            early = rc
            break
        time.sleep(0.5)
    check(early is None,
          "启动10秒进程仍存活(未崩溃退出)"
          + (f"; 提前退出 rc={early}" if early is not None else ""))
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
    check(True, "冒烟进程已结束(terminate)")

    # ---------- 收尾: 关库/停服务(临时目录统一在 main() 里删) ----------
    for lib in libs:
        try:
            lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            lib.conn.close()
        except Exception:
            pass
    server.stop()


if __name__ == "__main__":
    main()
