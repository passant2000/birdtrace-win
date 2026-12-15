# -*- coding: utf-8 -*-
"""数据包与检查更新(WP-G3, 2026-12-13): 名录/地区/图鉴数据不发整包也能更新。

链路(下载/落盘写法照 app/core/migration.py):
    远端 <base>/datapack-manifest.json + birdtrace-data-<版本>.zip
    → 设置页「检查更新」→ 下载 → stage_pack 暂存到 <图库>/data_update/pending/
    → 下次启动 apply_pending() 备份后替换程序目录 assets/data/ 同名文件
内置清单 assets/data/data_manifest.json 由 tools/build_datapack.py
--write-builtin 生成、打包时随包分发(版本对照与「恢复内置」的基线)。

安全线(15.2/15.3): 只收白名单内的数据文件(species_catalog.json/labels.json
与识别模型一一对应、站点模板属程序, 任何时候不得进包); 含 .. /绝对路径/
盘符/符号链接的 zip 条目直接拒绝; 替换前程序目录写测试, 任何一步失败回滚,
连续 FAIL_LIMIT 次放弃并把 pending/ 留档。不改任何数据读取代码——
安装=替换同名文件, 下次启动生效。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from ..i18n import t
from ..paths import assets_dir
from ..version import VERSION

# 更新服务地址(数据包更新走本仓库 GitHub Releases 的专用
# data-latest 标签, 与软件版本发布解耦——软件发新版不影响数据包
# 更新检查; 设置键 data_update_url 留空时用它。data-latest 还没
# 发布清单前「检查更新」会提示当前没有可更新的数据包(HTTP 404),
# 属正常)
DEFAULT_DATA_URL = (
    "https://github.com/passant2000/birdtrace-win/releases/download/"
    "data-latest/"
)
REMOTE_MANIFEST = "datapack-manifest.json"   # 远端清单(比内置多 url/sha256/size)
BUILTIN_MANIFEST = "data_manifest.json"      # 内置清单(程序目录 assets/data/ 下)
PACK_FORMAT = "birdtrace-data"
USER_AGENT = f"BirdTrace-Win/{VERSION}"

# 可以进包的数据文件(15.2 白名单, 含 IUCN 等级码与版本元数据); 白名单之外一律忽略并计数
WHITELIST = (
    "sp_regions.json",
    "regions.json",
    "country_zh.json",
    "cn_name_overrides.json",
    "iucn_status.json",
    "iucn_meta.json",
    "bird_culture.sqlite",
    "details_v2.btd",
    "details_index_v2.bin",
    "geo_prior.sqlite",
)

FAIL_LIMIT = 3      # apply_pending 连续失败次数上限, 超过放弃并把 pending/ 留档
CHUNK = 256 * 1024


class DataPackError(Exception):
    """reason: offline/http/sha/size/format/corrupt/path/empty/busy/no_backup/
    cancelled; detail 是一句给人看的说明(t() 双语, 界面直接 str(e) 展示)。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason


def _ua_get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _quiet_unlink(p: Path):
    try:
        p.unlink()
    except OSError:
        pass


def builtin_manifest(assets_data=None) -> dict:
    """读内置清单; 文件缺失/损坏 → {"data_version": "未知", "files": []}。"""
    base = Path(assets_data) if assets_data else assets_dir() / "data"
    try:
        data = json.loads((base / BUILTIN_MANIFEST).read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("format") == PACK_FORMAT:
            return data
    except Exception:
        pass
    return {"data_version": "未知", "files": []}  # i18n:ok


def fetch_remote_manifest(base_url: str, timeout: float = 15.0) -> dict:
    """拉远端清单(User-Agent: BirdTrace-Win/<版本>)。默认超时 15 秒
    (GitHub Releases 下载地址带 302 跳转, 得留够余量)。

    超时/连不上/HTTP 错(404=清单尚未发布)/JSON 损坏/format 不对 →
    DataPackError(中文原因)。"""
    url = base_url.rstrip("/") + "/" + REMOTE_MANIFEST
    try:
        resp = _ua_get(url, timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise DataPackError("http", t(
                "当前没有可更新的数据包（远端清单未发布，HTTP 404）",
                "No data pack update is published yet (HTTP 404)")) from e
        raise DataPackError("http", t(
            f"更新服务返回 HTTP {e.code}",
            f"Update service returned HTTP {e.code}")) from e
    except Exception as e:
        raise DataPackError("offline", t(
            f"连不上更新服务（{url}），请检查网络或稍后再试",
            f"Cannot reach the update service ({url}). Check your network "
            "or try again later")) from e
    with resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise DataPackError("http", t(
                f"更新服务返回异常（HTTP {status}），请稍后再试",
                f"Update service returned an error (HTTP {status}). "
                "Try again later"))
        raw = resp.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise DataPackError("corrupt", t(
            "更新服务返回的清单损坏，请稍后再试",
            "The manifest from the update service is corrupted. "
            "Try again later")) from e
    if not isinstance(data, dict) or data.get("format") != PACK_FORMAT:
        raise DataPackError("format", t(
            "更新服务返回的清单格式不对，请稍后再试",
            "The manifest from the update service has an unexpected format. "
            "Try again later"))
    return data


def has_update(remote: dict, builtin: dict, applied_version: str = "") -> bool:
    """远端 data_version 与内置不同、且尚未应用过 → True。

    applied_version=设置 data_version_applied(已应用的远端包版本, 空=从未
    装过数据包); 远端与内置同版、或远端版本已应用过, 都不算有更新。"""
    rv = (remote.get("data_version") or "").strip()
    if not rv or rv == (builtin.get("data_version") or "").strip():
        return False
    return rv != (applied_version or "").strip()


def download_pack(url: str, dest, progress_cb=None, cancel_cb=None,
                  sha256: str = "", size: int = -1):
    """流式下载到 <dest>.part, 完成后核对 sha256 与 size(不符删掉抛错),
    原子落盘。progress_cb(已收字节, 总字节); cancel_cb()→True 时中止并删
    .part。sha256/size 取远端清单里 zip 的对应字段(缺省跳过该项校验)。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        resp = _ua_get(url, 30.0)
    except Exception as e:
        raise DataPackError("offline", t(
            f"连不上更新服务（{url}），请检查网络或稍后再试",
            f"Cannot reach the update service ({url}). Check your network "
            "or try again later")) from e
    h = hashlib.sha256()
    cur = 0
    total = size if size and size > 0 else 0
    try:
        with resp, open(part, "wb") as f:
            head = int(resp.headers.get("Content-Length") or 0)
            if head > 0:
                total = head
            while True:
                if cancel_cb is not None and cancel_cb():
                    raise DataPackError("cancelled", t(
                        "已取消下载", "Download cancelled"))
                b = resp.read(CHUNK)
                if not b:
                    break
                f.write(b)
                h.update(b)
                cur += len(b)
                if progress_cb is not None:
                    progress_cb(cur, total)
    except DataPackError:
        _quiet_unlink(part)
        raise
    except Exception as e:
        _quiet_unlink(part)
        raise DataPackError("offline", t(
            f"下载中断（{e}），请检查网络后重试",
            f"Download interrupted ({e}). Check your network and try again")
            ) from e
    if sha256 and h.hexdigest().lower() != sha256.lower():
        _quiet_unlink(part)
        raise DataPackError("sha", t(
            "数据包校验失败（SHA256 不符），已删除，请重试",
            "Data pack failed verification (SHA256 mismatch) and was "
            "deleted. Please try again"))
    if size is not None and size >= 0 and cur != size:
        _quiet_unlink(part)
        raise DataPackError("size", t(
            "数据包不完整（字节数不符），已删除，请重试",
            "Data pack is incomplete (size mismatch) and was deleted. "
            "Please try again"))
    part.replace(dest)
    return dest


def _entry_unsafe(name: str, info) -> bool:
    """zip 条目是否非法: 含 .. /绝对路径/盘符/符号链接。"""
    if name.startswith(("/", "\\")):
        return True
    parts = name.replace("\\", "/").split("/")
    if any(p == ".." for p in parts):
        return True
    if len(parts[0]) >= 2 and parts[0][1] == ":":
        return True
    if (info.external_attr >> 16) & 0o170000 == 0o120000:   # S_IFLNK
        return True
    return False


def stage_pack(zip_path, staging_dir, manifest) -> dict:
    """解压数据包到 <staging_dir>/pending/(即 <图库>/data_update/pending/)。

    只接受白名单内且在清单里的文件(逐个核对 sha256 与 size); 白名单外/
    清单外的条目一律忽略并计数; 含 .. /绝对路径/盘符/符号链接的条目整体
    拒绝(不出部分包); zip 目录条目跳过。返回 {"accepted": n, "ignored": m}。
    accepted=0 时不写 pending/manifest.json(无可安装内容, apply 会跳过)。"""
    staging = Path(staging_dir)
    pending = staging / "pending"
    if pending.exists():
        shutil.rmtree(pending)
    pending.mkdir(parents=True)
    listed = {f.get("path"): f for f in (manifest.get("files") or [])}
    accepted = 0
    ignored = 0
    try:
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                if name.endswith("/"):
                    continue                    # 目录条目跳过
                if _entry_unsafe(info.filename, info):
                    raise DataPackError("path", t(
                        f"数据包里有非法路径条目（{info.filename}），已拒绝",
                        f"Unsafe path entry in the data pack "
                        f"({info.filename}); rejected"))
                fname = name.rsplit("/", 1)[-1]
                want = listed.get(fname)
                if fname not in WHITELIST or want is None:
                    ignored += 1                # 白名单外/清单外: 忽略并计数
                    continue
                data = z.read(info)
                if sha256_hex(data) != (want.get("sha256") or ""):
                    raise DataPackError("sha", t(
                        f"文件校验失败（{fname}），数据包已损坏",
                        f"File failed verification ({fname}); the data pack "
                        "is corrupted"))
                if want.get("size") is not None and len(data) != want["size"]:
                    raise DataPackError("size", t(
                        f"文件大小不符（{fname}），数据包已损坏",
                        f"File size mismatch ({fname}); the data pack is "
                        "corrupted"))
                (pending / fname).write_bytes(data)
                accepted += 1
    except DataPackError:
        shutil.rmtree(pending, ignore_errors=True)
        raise
    except zipfile.BadZipFile as e:
        shutil.rmtree(pending, ignore_errors=True)
        raise DataPackError("corrupt", t(
            "数据包损坏（不是有效的 zip），请重试",
            "The data pack is corrupted (not a valid zip). Please try again")
            ) from e
    if accepted:
        (pending / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
    else:
        shutil.rmtree(pending, ignore_errors=True)   # 全被忽略: 不留半截暂存
    return {"accepted": accepted, "ignored": ignored}


def _setting(library, key, value=None, default=""):
    """读/写一条设置。library 可以是 app.db.Library 实例(用现成接口),
    也可以是库目录 Path(直接开 settings 表, 供脱离 app.db 的测试/工具用);
    value=None 表示读。"""
    if hasattr(library, "get_setting") and hasattr(library, "set_setting"):
        if value is None:
            return library.get_setting(key, default)
        library.set_setting(key, value)
        return None
    con = sqlite3.connect(str(Path(library) / "catalog.db"))
    try:
        if value is None:
            row = con.execute(
                "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default
        con.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        con.commit()
    finally:
        con.close()
    return None


def _lib_root(library) -> Path:
    return Path(library.root) if hasattr(library, "root") else Path(library)


def has_backup(library) -> bool:
    """是否有可用备份(设置页「恢复内置数据」按钮的启用条件)。"""
    backups = _lib_root(library) / "data_backup"
    return backups.is_dir() and any(d.is_dir() for d in backups.iterdir())


def apply_pending(assets_data, library, log=print) -> dict:
    """启动早期调用: 把 pending/ 里的数据包备份后替换进程序目录。

    - 程序目录写测试不过 → 写设置 data_update_error, 原样保留 pending/
    - 逐个「临时文件 + os.replace」; 任何一步失败 → 用备份回滚已替换的,
      保留 pending/ 下次再试(文件被占用时提示先关闭其他鸟迹窗口);
      连续失败 FAIL_LIMIT 次后放弃, pending/ 改名 pending.failed-<时间戳>
    - 成功 → 写设置 data_version_applied / data_update_notice=1, 删 pending/
    返回 {"applied": bool, "reason": str, ...}; 调用方(主程序)在 applied
    为真时置空 species_data_version 让鸟种表重刷。"""
    assets_data = Path(assets_data)
    update_dir = _lib_root(library) / "data_update"
    pending = update_dir / "pending"
    mpath = pending / "manifest.json"
    out = {"applied": False, "reason": ""}
    if not mpath.exists():
        out["reason"] = "no_pending"
        return out
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as e:
        raise DataPackError("corrupt", t(
            "待安装的更新清单损坏，请重新检查更新",
            "The pending update manifest is corrupted. Please check for "
            "updates again")) from e
    files = [f for f in (manifest.get("files") or [])
             if f.get("path") in WHITELIST]
    if not files:
        out["reason"] = "empty"
        return out
    ver = str(manifest.get("data_version") or "unknown")

    # 程序目录可写测试(绿色版解压在只读位置/无权限时不替换, 原样保留)
    probe = assets_data / f".write_test_{int(time.time())}"
    try:
        probe.write_text("t", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        msg = t("程序目录不可写，无法安装数据更新。请把鸟迹解压到可写的"
                "文件夹（例如 D:\\BirdTrace）后再更新数据",
                "The app folder is not writable; the data update cannot be "
                "installed. Extract BirdTrace to a writable folder "
                "(e.g. D:\\BirdTrace) and try updating again")
        _setting(library, "data_update_error", msg)
        out["reason"] = "assets_readonly"
        out["detail"] = str(e)
        log(msg + " (data pack)")
        return out

    # 备份目录名: 旧数据版本(已应用的>内置清单的), 都没有就用时间戳;
    # 备份放 <图库>/data_backup/(与 data_update/ 平级, 恢复内置也从这取)
    old_ver = (_setting(library, "data_version_applied", default="")
               or str(builtin_manifest(assets_data).get("data_version") or ""))
    ts = time.strftime("%Y%m%d-%H%M%S")
    bname = re.sub(r'[\\/:*?"<>|]', "_", old_ver) or ts
    bak_root = _lib_root(library) / "data_backup"
    backup = bak_root / bname
    if backup.exists():                     # 同名备份已存在: 追加时间戳区分
        sfx = f"{bname}-{ts}"
        while (bak_root / sfx).exists():    # 同一秒内又失败: 续尾巴再区分
            sfx += "_x"
        backup = bak_root / sfx
    backup.mkdir(parents=True)
    n_bak = 0
    for f in files:
        dst = assets_data / f["path"]
        if dst.exists():
            shutil.copy2(dst, backup / f["path"])
            n_bak += 1
    log(f"data pack: backup {n_bak} file(s) -> {backup.name}")

    # 逐个替换(临时文件放同目录, 同盘 os.replace 才原子); sha 再核对一遍
    # (暂存时已验, 这里防 pending 在两次启动之间被改动)
    replaced: list[str] = []
    try:
        for f in files:
            fname = f["path"]
            data = (pending / fname).read_bytes()
            if sha256_hex(data) != (f.get("sha256") or ""):
                raise DataPackError("sha", t(
                    f"待安装文件校验失败（{fname}），已回滚",
                    f"Pending file failed verification ({fname}); changes "
                    "were rolled back"))
            dst = assets_data / fname
            tmp = dst.with_name(dst.name + f".new_{ts}")
            tmp.write_bytes(data)
            try:
                os.replace(tmp, dst)
            except OSError as e:
                _quiet_unlink(tmp)
                raise DataPackError("busy", t(
                    f"替换 {fname} 失败，请先关闭其他鸟迹窗口后重启重试",
                    f"Failed to replace {fname}. Close other BirdTrace "
                    "windows, then restart and try again")
                    ) from e
            replaced.append(fname)
    except DataPackError as e:
        # 回滚已替换的(备份里有就复制回去, 原本没有的删掉), 保留 pending/
        for fname in replaced:
            dst = assets_data / fname
            bfile = backup / fname
            if bfile.exists():
                rb = dst.with_name(dst.name + f".rbak_{ts}")
                shutil.copy2(bfile, rb)
                os.replace(rb, dst)
            else:
                _quiet_unlink(dst)
        fails = int(_setting(library, "data_update_fails", default="0") or 0) + 1
        if fails >= FAIL_LIMIT:
            _setting(library, "data_update_fails", "0")
            done = update_dir / f"pending.failed-{ts}"
            shutil.move(str(pending), str(done))
            out["reason"] = "gave_up"
            out["detail"] = str(e)
            log(f"data pack: gave up after {FAIL_LIMIT} failures, kept at "
                f"{done.name}")
        else:
            _setting(library, "data_update_fails", str(fails))
            out["reason"] = "replace_failed"
            out["detail"] = str(e)
            _setting(library, "data_update_error", t(
                f"{e}；下次启动会自动重试",
                f"{e}; will retry automatically on the next startup"))
            log(f"data pack: apply failed, rolled back ({e})")
        return out

    _setting(library, "data_version_applied", ver)
    _setting(library, "data_update_notice", "1")
    _setting(library, "data_update_error", "")
    _setting(library, "data_update_fails", "0")
    # 应用后的清单留一份(设置页显示当前版本/生成日期用)
    shutil.copy2(mpath, update_dir / "applied.json")
    shutil.rmtree(pending, ignore_errors=True)
    out.update(applied=True, reason="", data_version=ver, n=len(replaced))
    log(f"data pack: applied {ver} ({len(replaced)} file(s))")
    return out


def restore_builtin(assets_data, library, log=print) -> dict:
    """从最近一次备份恢复程序目录数据文件(设置页「恢复内置数据」用)。"""
    assets_data = Path(assets_data)
    backups = _lib_root(library) / "data_backup"
    dirs = [d for d in backups.iterdir() if d.is_dir()] if backups.is_dir() else []
    if not dirs:
        raise DataPackError("no_backup", t(
            "没有可用的备份，无法恢复内置数据",
            "No backup available; cannot restore built-in data"))
    src = max(dirs, key=lambda d: d.stat().st_mtime)   # 最近一次备份
    ts = time.strftime("%Y%m%d-%H%M%S")
    n = 0
    for f in sorted(src.iterdir()):
        if f.name not in WHITELIST or not f.is_file():
            continue
        dst = assets_data / f.name
        tmp = dst.with_name(dst.name + f".rbak_{ts}")
        shutil.copy2(f, tmp)
        os.replace(tmp, dst)
        n += 1
    if hasattr(library, "set_setting"):
        library.set_setting("data_version_applied", "")   # 回到内置基线
    log(f"data pack: restored {n} file(s) from backup {src.name}")
    return {"restored": n, "from": src}
