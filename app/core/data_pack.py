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
import tempfile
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


# ================================================================ 出厂快照与事务恢复
# BT-PACK-001/002 / V12 §3.11：内置清单 assets/data/data_manifest.json 即
# 出厂基准（版本 + 逐文件 sha256）。恢复内置数据 = 校验快照 → 预检所有
# 受影响文件都能从备份目录找到与出厂 sha256 一致的副本（或当前已是出厂
# 内容）→ 备份当前状态 → 逐文件临时文件+校验+os.replace → 任一步失败回滚
# 全部已应用动作。不再只依赖"最近一次备份"。

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def factory_snapshot(assets_data) -> dict:
    """读取并校验出厂快照清单；缺失/损坏/条目非法 → DataPackError。"""
    base = Path(assets_data)
    mpath = base / BUILTIN_MANIFEST
    if not mpath.is_file():
        raise DataPackError("snapshot_missing", t(
            "内置数据快照清单缺失（assets/data/data_manifest.json），无法恢复内置数据",
            "The built-in data snapshot manifest is missing "
            "(assets/data/data_manifest.json); cannot restore built-in data"))
    try:
        doc = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DataPackError("snapshot_corrupt", t(
            "内置数据快照清单损坏，无法恢复内置数据",
            "The built-in data snapshot manifest is corrupted; cannot "
            "restore built-in data")) from exc
    if not isinstance(doc, dict) or doc.get("format") != PACK_FORMAT:
        raise DataPackError("snapshot_corrupt", t(
            "内置数据快照清单格式不对，无法恢复内置数据",
            "The built-in data snapshot manifest has an unexpected format; "
            "cannot restore built-in data"))
    ver = str(doc.get("data_version") or "").strip()
    raw_files = doc.get("files")
    if not ver or not isinstance(raw_files, list) or not raw_files:
        raise DataPackError("snapshot_corrupt", t(
            "内置数据快照清单缺少版本号或文件列表",
            "The built-in data snapshot manifest lacks version or files"))
    files = []
    seen = set()
    for ent in raw_files:
        if not isinstance(ent, dict):
            raise DataPackError("snapshot_corrupt", "bad manifest entry")
        path = ent.get("path")
        sha = str(ent.get("sha256") or "").strip().lower()
        size = ent.get("size")
        if not isinstance(path, str) or path not in WHITELIST:
            raise DataPackError("snapshot_corrupt", t(
                f"快照清单包含数据包管理范围之外的文件：{path!r}",
                f"Snapshot manifest lists a file outside the managed data "
                f"scope: {path!r}"))
        if path in seen:
            raise DataPackError("snapshot_corrupt", t(
                f"快照清单文件重复：{path}", f"Duplicate snapshot entry: {path}"))
        seen.add(path)
        if not _SHA_RE.match(sha):
            raise DataPackError("snapshot_corrupt", t(
                f"快照清单 sha256 非法：{path}",
                f"Invalid sha256 in snapshot manifest: {path}"))
        if size is not None and (not isinstance(size, int) or size < 0):
            raise DataPackError("snapshot_corrupt", t(
                f"快照清单文件大小非法：{path}",
                f"Invalid size in snapshot manifest: {path}"))
        files.append({"path": path, "sha256": sha, "size": size})
    return {"data_version": ver, "built_at": doc.get("built_at") or "",
            "files": files}


def _backup_dirs_oldest_first(root: Path) -> list[Path]:
    backups = root / "data_backup"
    if not backups.is_dir():
        return []
    dirs = [d for d in backups.iterdir() if d.is_dir()]
    return sorted(dirs, key=lambda d: (d.stat().st_mtime_ns, d.name))


def _find_factory_source(root: Path, rel: str, expected_sha: str,
                         dirs: list[Path]) -> Path | None:
    for d in dirs:
        cand = d / rel
        try:
            if cand.is_file() and sha256_hex(cand.read_bytes()) == expected_sha:
                return cand
        except OSError:
            continue
    return None


def _unique_dir(parent: Path, base: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    p = parent / base
    if not p.exists():
        p.mkdir(parents=True)
        return p
    k = 2
    while True:
        p = parent / f"{base}_{k}"
        if not p.exists():
            p.mkdir(parents=True)
            return p
        k += 1


def _write_restore_temp(dst: Path, data: bytes, expected_sha: str,
                        prefix_sfx: str) -> Path:
    """在目标同目录写完整临时文件 + fsync + 读回校验 sha256；返回 tmp。"""
    fd, name = tempfile.mkstemp(dir=str(dst.parent),
                                prefix=f".{dst.name}.restore-{prefix_sfx}-",
                                suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if sha256_hex(tmp.read_bytes()) != expected_sha:
            raise DataPackError("snapshot_verify", t(
                f"恢复临时文件校验失败（{dst.name}），已回滚",
                f"Restore temp file verification failed ({dst.name}); "
                "rolled back"))
        return tmp
    except BaseException:
        _quiet_unlink(tmp)
        raise


def _apply_restore_plan(plan: list[dict], pre_backup: Path,
                        ts: str) -> None:
    """事务性执行恢复计划：逐文件临时替换/删除；失败回滚所有已做动作。"""
    applied: list[dict] = []
    try:
        for idx, item in enumerate(plan):
            dst = Path(item["dst"])
            if item["action"] == "write":
                data = Path(item["source"]).read_bytes()
                if sha256_hex(data) != item["expected_sha256"]:
                    raise DataPackError("snapshot_verify", t(
                        f"恢复来源校验失败（{item['path']}），已回滚",
                        f"Restore source verification failed "
                        f"({item['path']}); rolled back"))
                tmp = _write_restore_temp(dst, data, item["expected_sha256"],
                                          f"{ts}-{idx}")
                try:
                    os.replace(tmp, dst)
                except BaseException:
                    _quiet_unlink(tmp)
                    raise
                applied.append(item)
            elif item["action"] == "remove":
                try:
                    dst.unlink()
                except FileNotFoundError:
                    pass
                applied.append(item)
            else:
                raise DataPackError("snapshot_corrupt",
                                    f"unknown action {item.get('action')}")
    except Exception as exc:
        rollback_errors = []
        for item in reversed(applied):
            dst = Path(item["dst"])
            try:
                if item["existed"]:
                    bfile = pre_backup / item["path"]
                    data = bfile.read_bytes()
                    tmp = _write_restore_temp(dst, data,
                                              sha256_hex(data),
                                              f"{ts}-rb-{item['path']}")
                    try:
                        os.replace(tmp, dst)
                    except BaseException:
                        _quiet_unlink(tmp)
                        raise
                else:
                    _quiet_unlink(dst)
            except Exception as rb_exc:  # noqa: BLE001
                rollback_errors.append(f"{item['path']}: {rb_exc}")
        if rollback_errors:
            raise DataPackError("restore_rollback_failed", t(
                "恢复内置数据失败且回滚未完成：" + "; ".join(rollback_errors),
                "Restore failed and rollback was incomplete: "
                + "; ".join(rollback_errors))) from exc
        if isinstance(exc, DataPackError):
            raise
        raise DataPackError("restore_failed", t(
            f"恢复内置数据失败，已回滚到恢复前状态（{exc}）",
            f"Restoring built-in data failed and was rolled back ({exc})")
            ) from exc


def _unlink_temp_file(p):
    """可注入的临时文件删除点（测试可模拟清理失败）。"""
    os.unlink(str(p))


def _cleanup_apply_temps(paths, diagnostics):
    for p in paths:
        if not p:
            continue
        pp = Path(p)
        if not os.path.lexists(str(pp)):
            continue
        try:
            _unlink_temp_file(pp)
        except OSError as exc:
            diagnostics.append({"kind": "temp_cleanup_failed",
                                "path": str(pp), "error": str(exc)})


def _scan_apply_temps(dst: Path, ts: str) -> list[Path]:
    out = []
    try:
        parent = dst.parent
        if not parent.is_dir():
            return out
        for pat in (".%s.new_%s*" % (dst.name, ts),
                    ".%s.rbak_%s*" % (dst.name, ts)):
            out.extend(parent.glob(pat))
    except OSError:
        pass
    return out


def _write_apply_diagnostics(update_dir: Path, ts: str, diagnostics: list) -> Path | None:
    if not diagnostics:
        return None
    try:
        update_dir.mkdir(parents=True, exist_ok=True)
        p = update_dir / ("apply_diagnostics_%s.json" % ts)
        data = json.dumps({"ts": ts, "issues": diagnostics},
                          ensure_ascii=False, indent=1).encode("utf-8")
        write_new_atomic = None
        from .db_safety import write_replace_atomic
        write_replace_atomic(p, data)
        return p
    except Exception:
        return None


def _apply_state_path(update_dir: Path) -> Path:
    return update_dir / "apply_state.json"


def _write_apply_state(update_dir: Path, state: dict):
    from .db_safety import write_replace_atomic
    update_dir.mkdir(parents=True, exist_ok=True)
    data = json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8")
    write_replace_atomic(_apply_state_path(update_dir), data)


def _remove_apply_state(update_dir: Path):
    try:
        _apply_state_path(update_dir).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _write_fsync_temp(dst: Path, data: bytes, tmp: Path):
    if os.path.lexists(str(tmp)):
        raise FileExistsError("temp exists: %s" % tmp)
    with open(str(tmp), "xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _rollback_pack_files(assets_data: Path, backup: Path, entries: list[dict],
                         ts: str, diagnostics: list) -> list[str]:
    """按备份回滚已替换/已改动的受管文件；返回回滚错误列表。"""
    errors = []
    for e in reversed(entries):
        fname = e["path"]
        dst = assets_data / fname
        temps = _scan_apply_temps(dst, ts)
        try:
            if e.get("existed"):
                bfile = backup / fname
                if not bfile.is_file():
                    errors.append("%s: backup missing" % fname)
                    continue
                data = bfile.read_bytes()
                old_sha = e.get("old_sha256")
                if old_sha and sha256_hex(data) != old_sha:
                    errors.append("%s: backup hash mismatch" % fname)
                    continue
                tmp = dst.with_name(".%s.rbak_%s_%s" % (
                    dst.name, ts, os.urandom(3).hex()))
                temps.append(tmp)
                _write_fsync_temp(dst, data, tmp)
                os.replace(tmp, dst)
                if sha256_hex(dst.read_bytes()) != sha256_hex(data):
                    errors.append("%s: rollback verification failed" % fname)
            else:
                if os.path.lexists(str(dst)):
                    if dst.is_dir():
                        errors.append("%s: rollback target is directory" % fname)
                    else:
                        dst.unlink()
        except Exception as exc:
            errors.append("%s: %s" % (fname, exc))
        finally:
            _cleanup_apply_temps(temps, diagnostics)
    return errors


_APPLY_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_APPLY_TS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_APPLY_STATES = ("replacing", "committed", "rollback_failed")


def _safe_under(path_str, root: Path) -> bool:
    """A8: path 必须在 root 内（解析现存祖先链接，防路径逃逸）。"""
    try:
        if not isinstance(path_str, str) or not path_str.strip() \
                or "\x00" in path_str or not os.path.isabs(path_str):
            return False
        from .fs_safety import canonical_path, norm_key
        p = norm_key(canonical_path(Path(path_str)))
        r = norm_key(canonical_path(Path(root)))
        return p.startswith(r + os.sep)
    except Exception:
        return False


def _validate_apply_state(state, assets_data: Path, update_dir: Path,
                          library=None) -> str:
    """A8: 逐项校验 apply_state.json 的结构/路径/哈希/状态枚举。"""
    if not isinstance(state, dict):
        return "state root is not an object"
    if state.get("format") != "birdtrace-data-apply/1":
        return "invalid format: %r" % (state.get("format"),)
    st = state.get("state")
    if st not in _APPLY_STATES:
        return "invalid state enum: %r" % (st,)
    ts = state.get("ts")
    if not isinstance(ts, str) or not _APPLY_TS_RE.match(ts) \
            or ts in (".", ".."):
        return "invalid ts"
    bak = state.get("backup")
    if not isinstance(bak, str) or not bak.strip():
        return "backup path missing/invalid type"
    root = _lib_root(library) if library is not None else Path(update_dir).parent
    allowed_backup = Path(root) / "data_backup"
    if not _safe_under(bak, allowed_backup):
        return "backup path escapes allowed data_backup directory"
    dv = state.get("data_version")
    if dv is not None and not isinstance(dv, str):
        return "data_version must be string"
    if "rollback_errors" in state and state.get("rollback_errors") is not None:
        re_ = state.get("rollback_errors")
        if not isinstance(re_, list) or not all(isinstance(x, str) for x in re_):
            return "rollback_errors must be list of strings"
    entries = state.get("files")
    if not isinstance(entries, list) or not entries:
        return "files must be a non-empty list"
    seen = set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            return "files[%d] is not an object" % i
        p = e.get("path")
        if not isinstance(p, str) or p not in WHITELIST or p in seen:
            return "files[%d].path invalid/duplicate/out of whitelist" % i
        seen.add(p)
        existed = e.get("existed")
        if not isinstance(existed, bool):
            return "files[%d].existed must be bool" % i
        old = e.get("old_sha256")
        if existed:
            if not isinstance(old, str) or not _APPLY_SHA_RE.match(old):
                return "files[%d].old_sha256 invalid" % i
        else:
            if old is not None:
                return "files[%d].old_sha256 must be null when not existed" % i
        new = e.get("new_sha256")
        if not isinstance(new, str) or not _APPLY_SHA_RE.match(new):
            return "files[%d].new_sha256 invalid" % i
    return ""


def _normalize_apply_state(state: dict, assets_data: Path, update_dir: Path,
                           library=None) -> dict:
    """校验通过后的规范化状态（返回供恢复逻辑使用）。"""
    return {
        "format": "birdtrace-data-apply/1",
        "state": state["state"],
        "ts": state["ts"],
        "backup": state["backup"],
        "data_version": state.get("data_version") or "unknown",
        "files": [{
            "path": e["path"], "existed": e["existed"],
            "old_sha256": e.get("old_sha256"),
            "new_sha256": e["new_sha256"],
        } for e in state["files"]],
        "rollback_errors": list(state.get("rollback_errors") or []),
    }


def _verify_apply_state_persisted(update_dir: Path, expected: dict):
    """A9: 回读确认状态文件确实持久化为期望内容。"""
    sp = _apply_state_path(update_dir)
    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError("apply state not readable after write: %s" % exc)
    if not isinstance(data, dict) or data != expected:
        raise RuntimeError("apply state persistence verification failed")


def _recover_interrupted_apply(assets_data: Path, update_dir: Path,
                               library=None) -> dict:
    """启动时恢复上次中断的 apply_pending（journal + 备份）。"""
    sp = _apply_state_path(update_dir)
    if not sp.is_file():
        return {"ok": True, "recovered": False}
    try:
        state = json.loads(sp.read_text(encoding="utf-8"))
    except Exception as exc:
        # A8: 不重命名/不删除损坏状态原件，持续 fail closed
        return {"ok": False, "blocked": True, "reason": "apply_state_corrupt",
                "detail": "apply state corrupt (%s); original preserved at %s"
                          % (exc, sp)}
    verr = _validate_apply_state(state, assets_data, update_dir, library)
    if verr:
        return {"ok": False, "blocked": True, "reason": "apply_state_corrupt",
                "detail": "apply state invalid (%s); original preserved at %s"
                          % (verr, sp)}
    state = _normalize_apply_state(state, assets_data, update_dir, library)
    st = state["state"]
    ts = state["ts"]
    backup = Path(state["backup"])
    entries = state["files"]
    diagnostics: list = []
    if st == "rollback_failed":
        return {"ok": False, "blocked": True, "reason": "rollback_failed",
                "detail": "previous data pack rollback failed; manual recovery required",
                "rollback_errors": state.get("rollback_errors") or []}
    if st == "committed":
        # 文件已全部换新：验证新文件一致性；成功则完成收尾（设置/pending/日志）
        bad = []
        for e in entries:
            dst = assets_data / e["path"]
            try:
                if not dst.is_file() or sha256_hex(dst.read_bytes()) != e.get("new_sha256"):
                    bad.append(e["path"])
            except OSError as exc:
                bad.append("%s (%s)" % (e["path"], exc))
            diagnostics.extend({"kind": "temp_cleanup_failed",
                                "path": str(p), "error": "leftover"}
                               for p in _scan_apply_temps(dst, ts))
        if bad:
            return {"ok": False, "blocked": True,
                    "reason": "apply_state_inconsistent",
                    "detail": "committed data pack files missing/changed: %s" % bad}
        ver = str(state.get("data_version") or "unknown")
        try:
            _setting(library, "data_version_applied", ver)
            _setting(library, "data_update_notice", "1")
            _setting(library, "data_update_error", "")
            _setting(library, "data_update_fails", "0")
        except Exception as exc:
            diagnostics.append({"kind": "setting_write_failed", "error": str(exc)})
        mpath = update_dir / "pending" / "manifest.json"
        try:
            if mpath.is_file():
                (update_dir / "applied.json").write_bytes(mpath.read_bytes())
        except OSError as exc:
            diagnostics.append({"kind": "applied_copy_failed", "error": str(exc)})
        try:
            shutil.rmtree(update_dir / "pending", ignore_errors=True)
        except OSError:
            pass
        _write_apply_diagnostics(update_dir, ts, diagnostics)
        _remove_apply_state(update_dir)
        return {"ok": True, "recovered": True, "completed_apply": True,
                "data_version": ver, "n": len(entries)}
    # replacing（或未知非终态）：回滚到备份的恢复前状态
    if not backup.is_dir():
        return {"ok": False, "blocked": True, "reason": "rollback_failed",
                "detail": "apply backup missing: %s" % backup}
    errs = _rollback_pack_files(assets_data, backup, entries, ts, diagnostics)
    diag_path = _write_apply_diagnostics(update_dir, ts, diagnostics)
    if errs:
        state["state"] = "rollback_failed"
        state["rollback_errors"] = errs
        try:
            _write_apply_state(update_dir, state)
        except Exception:
            pass
        return {"ok": False, "blocked": True, "reason": "rollback_failed",
                "detail": "interrupted data pack rollback failed: %s" % "; ".join(errs),
                "rollback_errors": errs,
                "diagnostics": str(diag_path) if diag_path else ""}
    _remove_apply_state(update_dir)
    return {"ok": True, "recovered": True, "rolled_back": True,
            "diagnostics": str(diag_path) if diag_path else ""}


def apply_pending(assets_data, library, log=print) -> dict:
    """启动早期调用: 把 pending/ 里的数据包备份后替换进程序目录。

    P1-09:
    - 替换前写 apply_state.json（含备份位置/旧新 sha/文件列表）；
    - 每一步替换/临时文件读写/替换异常（含普通 OSError）统一进入回滚；
    - 回滚覆盖所有已替换文件；回滚失败/状态不一致 → blocked=True，
      调用方必须进入阻断/受限状态，不得继续刷新鸟种表；
    - 进程中断由 _recover_interrupted_apply 在下次启动恢复（回滚或完成）；
    - 临时文件清理失败保留诊断文件，不丢数据。
    返回 {"applied": bool, "reason": str, ...}。
    """
    assets_data = Path(assets_data)
    update_dir = _lib_root(library) / "data_update"
    pending = update_dir / "pending"
    mpath = pending / "manifest.json"
    out = {"applied": False, "reason": ""}

    rec = _recover_interrupted_apply(assets_data, update_dir, library)
    if rec.get("blocked"):
        out["reason"] = rec.get("reason") or "rollback_failed"
        out["blocked"] = True
        out["detail"] = rec.get("detail") or ""
        out["rollback_errors"] = rec.get("rollback_errors") or []
        try:
            _setting(library, "data_update_error", str(out["detail"]))
        except Exception:
            pass
        log("data pack: blocked (%s)" % out["detail"])
        return out
    if rec.get("completed_apply"):
        out.update(applied=True, reason="", data_version=rec.get("data_version"),
                   n=int(rec.get("n") or 0), recovered=True)
        log("data pack: recovered committed apply %s" % rec.get("data_version"))
        return out
    if rec.get("recovered"):
        log("data pack: recovered interrupted apply (rolled back)")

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
    journal_entries: list[dict] = []
    diagnostics: list = []
    try:
        for f in files:
            fname = f["path"]
            dst = assets_data / fname
            existed = dst.is_file()
            old_sha = None
            if existed:
                old_data = dst.read_bytes()
                old_sha = sha256_hex(old_data)
                bfile = backup / fname
                bfile.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, bfile)
                if sha256_hex(bfile.read_bytes()) != old_sha:
                    raise DataPackError("backup", t(
                        f"备份文件校验失败（{fname}），已中止更新",
                        f"Backup verification failed ({fname}); update aborted"))
                n_bak += 1
            journal_entries.append({
                "path": fname, "existed": existed, "old_sha256": old_sha,
                "new_sha256": str(f.get("sha256") or "")})
    except Exception as exc:
        err = exc if isinstance(exc, DataPackError) else DataPackError(
            "backup", str(exc))
        out["reason"] = "replace_failed"
        out["detail"] = str(err)
        out["blocked"] = True
        _setting(library, "data_update_error",
                 t(f"数据更新备份失败：{err}；未修改任何程序数据文件",
                   f"Data update backup failed: {err}; no app data file was changed"))
        log(f"data pack: backup failed ({err})")
        return out
    log(f"data pack: backup {n_bak} file(s) -> {backup.name}")

    state = {"format": "birdtrace-data-apply/1", "state": "replacing",
             "ts": ts, "backup": str(backup), "data_version": ver,
             "files": journal_entries}
    try:
        _write_apply_state(update_dir, state)
    except Exception as exc:
        out["reason"] = "replace_failed"
        out["blocked"] = True
        out["detail"] = "cannot write apply journal: %s" % exc
        _setting(library, "data_update_error", str(exc))
        return out

    replaced: list[str] = []
    try:
        for f, ent in zip(files, journal_entries):
            fname = f["path"]
            dst = assets_data / fname
            try:
                data = (pending / fname).read_bytes()
            except OSError as e:
                raise DataPackError("io", t(
                    f"读取待安装文件失败（{fname}）：{e}，已回滚",
                    f"Failed to read pending file ({fname}): {e}; rolled back")) from e
            expected = f.get("sha256") or ""
            if sha256_hex(data) != expected:
                raise DataPackError("sha", t(
                    f"待安装文件校验失败（{fname}），已回滚",
                    f"Pending file failed verification ({fname}); changes "
                    "were rolled back"))
            if ent["new_sha256"] != expected:
                ent["new_sha256"] = expected
            tmp = dst.with_name(".%s.new_%s_%s" % (
                dst.name, ts, os.urandom(3).hex()))
            try:
                _write_fsync_temp(dst, data, tmp)
            except Exception as e:
                _cleanup_apply_temps([tmp], diagnostics)
                raise DataPackError("io", t(
                    f"写入临时文件失败（{fname}）：{e}，已回滚",
                    f"Failed to write temp file ({fname}): {e}; rolled back")) from e
            try:
                os.replace(str(tmp), str(dst))
            except OSError as e:
                _cleanup_apply_temps([tmp], diagnostics)
                if isinstance(e, PermissionError) or getattr(e, "winerror", 0) in (5, 32, 33):
                    raise DataPackError("busy", t(
                        f"替换 {fname} 失败，请先关闭其他鸟迹窗口后重启重试",
                        f"Failed to replace {fname}. Close other BirdTrace "
                        "windows, then restart and try again")) from e
                raise DataPackError("io", t(
                    f"替换 {fname} 失败：{e}，已回滚",
                    f"Failed to replace {fname}: {e}; rolled back")) from e
            replaced.append(fname)
            try:
                _write_apply_state(update_dir, state)
            except Exception as e:
                raise DataPackError("io", t(
                    f"写入更新状态失败：{e}，已回滚",
                    f"Failed to write apply state: {e}; rolled back")) from e
        # A9: 全部文件替换完成后，committed 必须先持久化并确认写入结果；
        # 失败则进入回滚，不得继续更新已应用版本/清理 pending。
        state["state"] = "committed"
        try:
            _write_apply_state(update_dir, state)
        except Exception as e:
            raise DataPackError("io", t(
                f"写入 committed 状态失败：{e}，已回滚",
                f"Failed to persist committed state: {e}; rolled back")) from e
        try:
            _verify_apply_state_persisted(update_dir, state)
        except Exception as e:
            raise DataPackError("io", t(
                f"committed 状态回读校验失败：{e}，已回滚",
                f"Committed state verification failed: {e}; rolled back")) from e
    except Exception as exc:
        e = exc if isinstance(exc, DataPackError) else DataPackError("io", str(exc))
        # 只回滚本次实际替换过的条目（含已写临时文件清理）
        rb_entries = [ent for ent in journal_entries if ent["path"] in replaced]
        rollback_errors = _rollback_pack_files(
            assets_data, backup, rb_entries, ts, diagnostics) if rb_entries else []
        # 清理所有未落定临时文件（失败保留诊断）
        for ent in journal_entries:
            _cleanup_apply_temps(_scan_apply_temps(assets_data / ent["path"], ts),
                                 diagnostics)
        diag_path = _write_apply_diagnostics(update_dir, ts, diagnostics)
        if rollback_errors:
            state["state"] = "rollback_failed"
            state["rollback_errors"] = rollback_errors
            try:
                _write_apply_state(update_dir, state)
            except Exception:
                pass
            detail = t(
                f"数据包替换失败且回滚未完成：{e}；回滚错误：{'; '.join(rollback_errors)}",
                f"Data pack replacement failed and rollback was incomplete: {e}; "
                f"rollback errors: {'; '.join(rollback_errors)}")
            try:
                _setting(library, "data_update_error", detail)
            except Exception:
                pass
            out.update(applied=False, reason="rollback_failed", blocked=True,
                       detail=detail, rollback_errors=rollback_errors,
                       diagnostics=str(diag_path) if diag_path else "")
            log(f"data pack: rollback failed ({detail})")
            return out
        # 回滚成功：清理状态日志，按原逻辑累计失败/放弃留档
        _remove_apply_state(update_dir)
        fails = int(_setting(library, "data_update_fails", default="0") or 0) + 1
        if fails >= FAIL_LIMIT:
            _setting(library, "data_update_fails", "0")
            done = update_dir / f"pending.failed-{ts}"
            try:
                shutil.move(str(pending), str(done))
            except OSError:
                done = pending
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
        if diagnostics:
            out["diagnostics"] = str(diag_path) if diag_path else ""
        return out

    # 全部文件已替换并确认 committed 已持久化（见上）：允许成功收尾
    try:
        _setting(library, "data_version_applied", ver)
        _setting(library, "data_update_notice", "1")
        _setting(library, "data_update_error", "")
        _setting(library, "data_update_fails", "0")
    except Exception as exc:
        diagnostics.append({"kind": "setting_write_failed", "error": str(exc)})
    try:
        shutil.copy2(mpath, update_dir / "applied.json")
    except OSError as exc:
        diagnostics.append({"kind": "applied_copy_failed", "error": str(exc)})
    try:
        shutil.rmtree(pending, ignore_errors=True)
    except OSError:
        pass
    _write_apply_diagnostics(update_dir, ts, diagnostics)
    _remove_apply_state(update_dir)
    out.update(applied=True, reason="", data_version=ver, n=len(replaced))
    if diagnostics:
        out["diagnostics"] = str(_write_apply_diagnostics(update_dir, ts, diagnostics) or "")
    log(f"data pack: applied {ver} ({len(replaced)} file(s))")
    return out


def restore_builtin(assets_data, library, log=print) -> dict:
    """按出厂快照恢复程序目录数据文件（BT-PACK-001/002，设置页用）。

    - 出厂基准 = assets/data/data_manifest.json（版本 + 逐文件 sha256）；
      缺失/损坏 → snapshot_missing/snapshot_corrupt；
    - 恢复前预检：所有与出厂不一致的受管文件都能在当前目录或历史备份
      （任意一份 sha256 与出厂一致的副本）中找到；找不到 → 不改任何文件，
      抛 snapshot_source_missing；
    - 恢复前把当前受影响文件备份到 <库>/data_backup/restore-<ts>/；
    - 逐文件写同目录临时文件 + fsync + 读回校验 sha256 + os.replace；任一步
      失败回滚全部已应用动作（恢复前逐文件一致）；重复恢复幂等；
    - 成功后清 data_version_applied（回到内置基线）。"""
    assets_data = Path(assets_data)
    root = _lib_root(library)
    snap = factory_snapshot(assets_data)             # 校验出厂快照完整性
    want = {f["path"]: f for f in snap["files"]}
    backups_dir = root / "data_backup"
    dirs = _backup_dirs_oldest_first(root)
    if not dirs:
        raise DataPackError("no_backup", t(
            "没有可用的备份，无法恢复内置数据",
            "No backup available; cannot restore built-in data"))
    ts = time.strftime("%Y%m%d-%H%M%S")

    plan: list[dict] = []
    unchanged: list[str] = []
    missing_sources: list[str] = []
    for rel in sorted(want):
        ent = want[rel]
        dst = assets_data / rel
        cur_sha = None
        cur_exists = dst.is_file()
        if cur_exists:
            try:
                cur_sha = sha256_hex(dst.read_bytes())
            except OSError as exc:
                missing_sources.append(f"{rel} (read failed: {exc})")
                continue
        if cur_exists and cur_sha == ent["sha256"]:
            unchanged.append(rel)
            continue
        src = _find_factory_source(root, rel, ent["sha256"], dirs)
        if src is None:
            missing_sources.append(rel)
            continue
        plan.append({"action": "write", "path": rel, "dst": dst,
                     "source": src, "expected_sha256": ent["sha256"],
                     "existed": cur_exists})
    # 数据包管理范围内但不在出厂快照里的多余文件：恢复到出厂集合时移除
    if assets_data.is_dir():
        for p in sorted(assets_data.iterdir()):
            if p.name in WHITELIST and p.name not in want and p.is_file():
                plan.append({"action": "remove", "path": p.name, "dst": p,
                             "source": None, "expected_sha256": "",
                             "existed": True})
    if missing_sources:
        raise DataPackError("snapshot_source_missing", t(
            "出厂快照中以下文件在当前目录/历史备份里找不到与出厂校验值一致的"
            "副本，未做任何修改：" + ", ".join(missing_sources[:10]),
            "No copy matching the factory checksum was found in the current "
            "folder or backup history for: " + ", ".join(missing_sources[:10])
            + " — nothing was changed"))
    if not plan:
        if hasattr(library, "set_setting"):
            library.set_setting("data_version_applied", "")
        log("data pack: already at built-in snapshot; nothing to restore")
        return {"restored": 0, "from": "builtin_snapshot",
                "data_version": snap["data_version"], "backup": None,
                "unchanged": len(unchanged), "removed": []}

    # 恢复前备份现状（只备份会被改动/删除的现有文件）
    pre_backup = _unique_dir(backups_dir, f"restore-{ts}")
    try:
        for item in plan:
            if item["existed"]:
                shutil.copy2(item["dst"], pre_backup / item["path"])
        (pre_backup / "_restore_meta.json").write_text(json.dumps({
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "target_data_version": snap["data_version"],
            "actions": [{"action": it["action"], "path": it["path"]}
                        for it in plan],
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        shutil.rmtree(pre_backup, ignore_errors=True)
        raise DataPackError("backup_failed", t(
            f"恢复前备份当前数据失败，未做任何修改（{exc}）",
            f"Could not back up current data before restoring; nothing was "
            f"changed ({exc})")) from exc

    _apply_restore_plan(plan, pre_backup, ts)

    if hasattr(library, "set_setting"):
        library.set_setting("data_version_applied", "")   # 回到内置基线
    n_written = sum(1 for it in plan if it["action"] == "write")
    removed = [it["path"] for it in plan if it["action"] == "remove"]
    log(f"data pack: restored {n_written} file(s) to built-in snapshot "
        f"{snap['data_version']}; backup={pre_backup.name}")
    return {"restored": n_written, "from": "builtin_snapshot",
            "data_version": snap["data_version"], "backup": pre_backup,
            "unchanged": len(unchanged), "removed": removed}
