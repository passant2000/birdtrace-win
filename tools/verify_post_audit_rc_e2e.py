# -*- coding: utf-8 -*-
"""Post-audit 当前源码 Windows 公共便携包端到端验证。

覆盖：公开包凭据静态门禁、干净目录部署、首启建库、重开、照片导入、
缩略图、XMP 写入/读回、Sidecar 导出与跨库回填、数据库备份与备份恢复、
真实模型推理（冻结 exe）、美学评分（冻结 exe）、优雅退出/后台任务收尾、
无强制退出标记、再次启动。

用法：
  python -X utf8 tools/verify_post_audit_rc_e2e.py \
      --dist packaging/dist-public/birdtrace --json-out docs/post_audit_evidence/rc_e2e.json \
      --screenshot-dir docs/post_audit_evidence/raw
（--screenshot-dir 可选，用于捕获冻结 exe 真实主窗口截图证据）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))
sys.path.insert(0, str(PROJ / "packaging"))

FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def quick_check_db(db: Path) -> bool:
    try:
        con = sqlite3.connect(f"file:{str(db).replace(chr(92), '/')}?mode=ro",
                              uri=True, timeout=10)
        try:
            rows = [r[0] for r in con.execute("PRAGMA quick_check").fetchall()]
        finally:
            con.close()
        return rows == ["ok"]
    except Exception:
        return False


def _post_wm_close_to_pid(pid: int) -> int:
    """向指定进程的主窗口投递 WM_CLOSE（真正礼貌关闭，不依赖 taskkill 行为）。"""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    sent = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                     wintypes.LPARAM)

    def _cb(hwnd, lparam):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value != pid:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        title = buf.value or ""
        if not title or title.startswith(("_q_", "MSCTFIME", "Default IME")):
            return True
        if "鸟迹" in title or "BirdTrace" in title:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
            sent.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return len(sent)


def _find_main_window(pid: int, timeout: float = 15.0):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                     wintypes.LPARAM)

    def _once():
        found = []

        def _cb(hwnd, lparam):
            p = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value != pid:
                return True
            if not user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            title = buf.value or ""
            if not title or title.startswith(("_q_", "MSCTFIME", "Default IME")):
                return True
            if "鸟迹" in title or "BirdTrace" in title:
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                found.append((area, hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return max(found)[1] if found else None

    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        hwnd = _once()
        if hwnd:
            return hwnd
        time.sleep(0.25)
    return None


def capture_main_window_screenshot(pid: int, out_path: Path,
                                    timeout: float = 15.0) -> bool:
    """把冻结 exe 的真实顶层窗口截图为 PNG（留在干净部署临时目录之外）。"""
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    hwnd = _find_main_window(pid, timeout=timeout)
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    try:
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.6)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 50 or h < 50:
        return False
    try:
        img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                             all_screens=True)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path)
        return out_path.is_file() and out_path.stat().st_size > 1000
    except Exception:
        return False


def close_process_gracefully(proc, timeout: float = 30.0) -> dict:
    """等待主窗口出现后投递 WM_CLOSE 并等待正常退出；超时才 terminate/kill。"""
    deadline = time.monotonic() + float(timeout)
    sent = 0
    close_deadline = None
    while time.monotonic() < deadline and proc.poll() is None:
        if sent == 0:
            try:
                sent = _post_wm_close_to_pid(int(proc.pid))
            except Exception:
                sent = 0
            if sent > 0:
                close_deadline = time.monotonic() + 25.0
        try:
            proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            pass
        if sent > 0 and close_deadline is not None                 and time.monotonic() > close_deadline:
            break
    if proc.poll() is None:
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    return {"wm_close_sent": sent, "rc": proc.poll(),
            "graceful": sent > 0 and proc.poll() == 0}


def launch_frozen(exe: Path, pkg: Path, lib_dir: Path, *,
                  extra_args=(), timeout=90.0,
                  screenshot_out: Path | None = None) -> dict:
    lib_dir.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["PYTHONIOENCODING"] = "utf-8"
    args = [str(exe), "--library", str(lib_dir)] + list(extra_args)
    proc = subprocess.Popen(args, cwd=str(pkg), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    db = lib_dir / "catalog.db"
    t0 = time.time()
    while time.time() - t0 < timeout:
        rc = proc.poll()
        if rc is not None:
            break
        if db.is_file() and db.stat().st_size > 0:
            break
        time.sleep(0.25)
    time.sleep(0.8)
    shot_ok = None
    if screenshot_out is not None:
        shot_ok = capture_main_window_screenshot(proc.pid, screenshot_out,
                                                 timeout=15.0)
    cl = close_process_gracefully(proc, timeout=20.0)
    out = proc.stdout.read() if proc.stdout else ""
    res = {"pid": proc.pid, "rc": proc.poll(), "graceful": cl["graceful"],
           "wm_close_sent": cl["wm_close_sent"],
           "db_created": db.is_file(),
           "quick_check_ok": quick_check_db(db) if db.is_file() else False,
           "stdout_tail": out[-1000:]}
    if screenshot_out is not None:
        res["screenshot"] = str(screenshot_out)
        res["screenshot_ok"] = bool(shot_ok)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist",
                    default=str(PROJ / "packaging" / "dist-public" / "birdtrace"))
    ap.add_argument("--json-out", default="")
    ap.add_argument("--screenshot-dir", default="")
    ap.add_argument("--timeout", type=float, default=90.0)
    args = ap.parse_args(argv)
    src_dist = Path(args.dist)
    result = {"dist": str(src_dist), "tests": []}
    shot_dir = Path(args.screenshot_dir) if args.screenshot_dir else None
    if shot_dir is not None:
        shot_dir.mkdir(parents=True, exist_ok=True)

    def rec(name, ok, detail=""):
        result["tests"].append({"name": name, "ok": bool(ok),
                                "detail": str(detail)[:500]})
        check(ok, name + ((" :: " + str(detail)[:160]) if detail else ""))

    work = Path(tempfile.mkdtemp(prefix="bt_post_audit_rc_e2e_"))
    try:
        rec("dist exists", src_dist.is_dir(), src_dist)
        if not src_dist.is_dir():
            raise SystemExit(1)
        pkg = work / "clean_deploy" / src_dist.name
        shutil.copytree(src_dist, pkg)
        exe = pkg / "鸟迹BirdTrace.exe"
        rec("frozen exe exists", exe.is_file(), exe)

        # 1) 公开包凭据门禁（静态扫描；完整 PYZ 断言由 assert_pkg_100 --public 单独运行）
        try:
            from credential_gate import verify_public_dist
            gate = verify_public_dist(pkg, proj=PROJ, run_assert_pkg=False)
            rec("public package credential static scan", gate["ok"],
                "; ".join(gate.get("problems") or []))
        except Exception as exc:
            rec("public package credential static scan", False, exc)

        # 2) 首次启动 / 建库 / 优雅退出 / 再次启动
        lib_dir = work / "lib"
        shot1 = (shot_dir / "rc_first_launch.png") if shot_dir else None
        r1 = launch_frozen(exe, pkg, lib_dir, timeout=args.timeout,
                           screenshot_out=shot1)
        result["first_launch"] = r1
        rec("1. frozen exe first launch", r1["graceful"] is True
            and r1["rc"] == 0 and "Traceback" not in r1["stdout_tail"],
            f"graceful={r1['graceful']} rc={r1['rc']}")
        if shot_dir is not None:
            rec("main window screenshot captured (first launch)",
                r1.get("screenshot_ok") is True, str(shot1))
        rec("2. first launch creates library", r1["db_created"] and r1["quick_check_ok"],
            f"quick_check={r1['quick_check_ok']}")
        rec("graceful exit leaves no forced marker",
            not (lib_dir / ".forced_exit.marker").exists(),
            str(list(lib_dir.glob('.*marker*'))))
        r1b = launch_frozen(exe, pkg, lib_dir, timeout=args.timeout)
        result["second_launch"] = r1b
        rec("3. frozen exe relaunch on existing library",
            r1b["db_created"] and r1b["quick_check_ok"]
            and r1b["graceful"] is True and r1b["rc"] == 0
            and not (lib_dir / ".forced_exit.marker").exists(),
            f"graceful={r1b['graceful']} rc={r1b['rc']}")

        # 3) 导入 / 缩略图 / XMP / Sidecar / 备份 / 恢复（使用当前源码对同一干净库执行；
        #    冻结包由同一提交构建、其后步骤由冻结 exe 真实模型/美学执行）
        from app.db import Library
        from app.core.importer import import_files
        from app.core import rating_sync
        from app.core.sidecar import read_sidecar_detailed
        from app.core.xmp_write import read_xmp
        import app.media as media
        from PIL import Image

        src_imgs = work / "src_images"
        src_imgs.mkdir()
        picks = ["Alcedo_atthis.jpg", "Anas_platyrhynchos.jpg",
                 "Ardea_cinerea.jpg"]
        for nm in picks:
            shutil.copy2(PROJ / "data" / "test_images" / nm, src_imgs / nm)
        lib = Library(lib_dir)
        lib.fill_species()
        imp_dir = lib_dir / "photos_import"
        st = import_files(lib, sorted(src_imgs.glob("*.jpg")), mode="copy",
                          dest_root=imp_dir, region_id="CN")
        rec("4. photo import into library", st["added"] == len(picks)
            and st["failed"] == 0, f"added={st['added']} failed={st['failed']}")
        # 缩略图
        rows = lib.conn.execute(
            "SELECT id, path, file_hash FROM photos ORDER BY id").fetchall()
        thumb_ok = True
        for r in rows:
            tp = media.ensure_thumbnail(lib.root, r["path"], r["file_hash"], 256)
            if not tp or not Path(tp).is_file():
                thumb_ok = False
                continue
            try:
                with Image.open(tp) as im:
                    im.load()
                    if im.width <= 0:
                        thumb_ok = False
            except Exception:
                thumb_ok = False
        rec("5. thumbnail generation & decode", thumb_ok, f"{len(rows)} photos")
        # XMP 元数据兼容性（写入/读回/Pillow 完整解码/DB 指纹刷新）
        first = rows[0]
        lib.set_setting("rating_writeback", "1")
        lib.set_setting("xmp_writeback", "1")
        rating_sync.set_rating(lib, [first["id"]], 4)
        xmp_txt = read_xmp(first["path"]) or ""
        row_after = lib.conn.execute(
            "SELECT file_hash, size FROM photos WHERE id=?",
            (first["id"],)).fetchone()
        with Image.open(first["path"]) as im:
            im.load()
            img_ok = im.width > 0
        rec("11. third-party XMP metadata compatibility write/read",
            ("xmp:Rating" in xmp_txt or "Rating" in xmp_txt)
            and img_ok,
            f"xmp len={len(xmp_txt)}")
        rec("XMP write refreshes DB fingerprint (strong-hash workflow)",
            row_after["file_hash"] == media.file_hash(first["path"]),
            f"{row_after['file_hash'][:10]}")
        # Sidecar 导出与跨库回填
        lib._mark_dirty_tx(photo_ids=[r["id"] for r in rows], commit=True)
        lib.flush_sidecars()
        sc_state = read_sidecar_detailed(Path(first["path"]).parent)
        rec("10a. Sidecar export in photo folder",
            sc_state["status"] == "ok"
            and row_after["file_hash"] in sc_state["photos"],
            f"status={sc_state['status']} keys={len(sc_state['photos'])}")
        lib2_dir = work / "lib2"
        lib2 = Library(lib2_dir)
        lib2.fill_species()
        fsrc = Path(first["path"]).parent
        f2 = work / "sidecar_copy"
        shutil.copytree(fsrc, f2)
        st2 = import_files(lib2, [f2 / Path(first["path"]).name], mode="ref",
                           region_id="CN")
        r2row = lib2.conn.execute(
            "SELECT rating FROM photos WHERE id=?",
            (st2["new_ids"][0],)).fetchone() if st2.get("new_ids") else None
        rec("10b. Sidecar backfill into fresh library",
            st2["added"] == 1 and r2row is not None and int(r2row["rating"]) == 4,
            f"added={st2['added']} rating={r2row['rating'] if r2row else None}")
        lib2.close()
        # 备份
        from app.core import db_safety as S
        bdir = lib.root / "backups"
        bp = S.make_startup_safety_backup(lib.db_path, bdir, kind="normal")
        rec("8. database backup created & quick_check",
            bp.is_file() and quick_check_db(bp), bp.name)
        # 备份恢复：在库副本上模拟损坏后用 startup_gate 真实恢复流程
        lib.close()
        lib_restore = work / "lib_restore"
        shutil.copytree(lib_dir, lib_restore)
        # 清理副本中的 WAL 并损坏 catalog.db
        for suf in ("-wal", "-shm"):
            p = lib_restore / ("catalog.db" + suf)
            if p.exists():
                p.unlink()
        (lib_restore / "catalog.db").write_bytes(b"CORRUPT-DB-" * 200)
        # 确保备份候选在副本 backups 中
        shutil.copy2(bp, lib_restore / "backups" / bp.name)
        from _db_recovery_testkit import StubUI
        from app.core import db_recovery as R

        def _choose(ctx):
            for c in ctx.get("candidates") or []:
                if Path(c["path"]).name == bp.name:
                    return c["path"]
            return (ctx.get("candidates") or [{}])[0].get("path")

        try:
            gate_res = R.startup_gate(
                lib_restore, ui=StubUI(on_choose=_choose, on_block=lambda c: "exit"),
                lock_wait=5.0)
            restored_ok = (gate_res.status == "ready"
                           and gate_res.library is not None
                           and quick_check_db(lib_restore / "catalog.db")
                           and gate_res.library.conn.execute(
                               "SELECT COUNT(*) FROM photos").fetchone()[0] == len(picks))
            if gate_res.library is not None:
                gate_res.library.close()
            rec("9. backup restore through startup_gate on clean copy",
                restored_ok,
                f"status={gate_res.status}/{gate_res.reason}")
        except Exception as exc:
            rec("9. backup restore through startup_gate on clean copy", False, exc)

        # 4) 冻结 exe 真实模型推理 + 美学评分
        proc_t0 = time.time()
        # 删除可能由源 Library reopen 产生的 forced marker（应不存在）
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "PYTHONHOME")}
        env["PYTHONIOENCODING"] = "utf-8"
        # 先关闭数据库连接由独立进程打开
        proc = subprocess.Popen(
            [str(exe), "--library", str(lib_dir), "--no-gpu"],
            cwd=str(pkg), env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace")
        done = False
        n_rec = n_ae = n_ph = n_un = 0
        while time.time() - proc_t0 < 480:
            if proc.poll() is not None:
                break
            try:
                con = sqlite3.connect(
                    f"file:{str(lib_dir / 'catalog.db').replace(chr(92), '/')}"
                    "?mode=ro", uri=True, timeout=5)
                try:
                    n_ph = con.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
                    n_rec = con.execute(
                        "SELECT COUNT(DISTINCT photo_id) FROM records").fetchone()[0]
                    n_ae = con.execute(
                        "SELECT COUNT(*) FROM photos WHERE aesthetic IS NOT NULL"
                    ).fetchone()[0]
                    n_un = con.execute(
                        "SELECT COUNT(*) FROM photos WHERE rec_fail>=3 AND NOT "
                        "EXISTS(SELECT 1 FROM records r WHERE r.photo_id=photos.id)"
                    ).fetchone()[0]
                finally:
                    con.close()
                if n_ph == len(picks) and n_rec + n_un == n_ph and n_rec >= 1 \
                        and n_ae >= n_rec:
                    done = True
                    break
            except sqlite3.Error:
                pass
            time.sleep(2.0)
        rec("6/7. frozen exe real model recognition + aesthetic scoring",
            done and proc.poll() is None,
            f"photos={n_ph} rec={n_rec} un={n_un} aesthetic={n_ae} "
            f"elapsed={time.time() - proc_t0:.0f}s")
        # 验证真实模型输出字段
        con = sqlite3.connect(str(lib_dir / "catalog.db"))
        con.row_factory = sqlite3.Row
        top5_rows = con.execute(
            "SELECT photo_id, species_code, confidence, top5_json FROM records "
            "WHERE rank=1").fetchall()
        real_outputs = [(r["species_code"], float(r["confidence"] or 0),
                         len(json.loads(r["top5_json"] or "[]"))) for r in top5_rows]
        rec("recognition records carry real top5 & confidence",
            bool(real_outputs) and all(t5 >= 1 and c > 0 for _, c, t5 in real_outputs),
            real_outputs[:4])
        if shot_dir is not None:
            shot2 = shot_dir / "rc_recognition_window.png"
            shot2_ok = capture_main_window_screenshot(proc.pid, shot2,
                                                      timeout=10.0)
            result["recognition_screenshot"] = {
                "path": str(shot2), "ok": bool(shot2_ok)}
            rec("main window screenshot captured (recognition)",
                shot2_ok is True, str(shot2))
        # 优雅退出（WM_CLOSE -> 统一退出状态机 -> flush/关库）
        cl2 = close_process_gracefully(proc, timeout=25.0)
        out = proc.stdout.read() if proc.stdout else ""
        result["recognition_stdout"] = out[-1500:]
        result["recognition_close"] = cl2
        time.sleep(1.0)
        # 退出应 flush 识别后的 Sidecar（记录至少一条真实记录）
        sc_after = read_sidecar_detailed(Path(first["path"]).parent)
        sidecar_has_rec = (sc_after["status"] == "ok" and any(
            (e or {}).get("records") for e in sc_after["photos"].values()))
        rec("12. graceful exit & background worker shutdown",
            cl2.get("graceful") is True and proc.poll() == 0
            and "Traceback" not in out
            and not (lib_dir / ".forced_exit.marker").exists()
            and sidecar_has_rec,
            f"close={cl2} forced={(lib_dir / '.forced_exit.marker').exists()} "
            f"sidecar_rec={sidecar_has_rec}")
        # 退出后再启动
        r3 = launch_frozen(exe, pkg, lib_dir, timeout=args.timeout)
        result["relaunch_after_recognition"] = r3
        rec("12b. relaunch after exit keeps DB intact",
            r3["db_created"] and r3["quick_check_ok"]
            and r3["graceful"] is True and r3["rc"] == 0
            and not (lib_dir / ".forced_exit.marker").exists(),
            f"graceful={r3['graceful']} rc={r3['rc']}")
        # 13 后台任务退出：确认没有残留识别 worker 进程
        time.sleep(1.0)
        tr = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "
             "'recognize-worker' -and $_.ExecutablePath -match 'birdtrace' } | "
             "Select-Object -ExpandProperty ProcessId"],
            capture_output=True, text=True, timeout=30)
        leftovers = [x for x in tr.stdout.split() if x.strip().isdigit()]
        rec("13. no leftover recognize-worker processes",
            not leftovers, leftovers)
        con.close()
        rec("14. public package contains no personal credential modules",
            not any((pkg / "app" / "core" / n).exists()
                    for n in ("credentials_local.py", "credentials_map_local.py")))
        # 汇总
        result["ok"] = not FAILED["v"]
        result["elapsed"] = round(time.time() - proc_t0, 2)
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(
                json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print("\nPOST_AUDIT_RC_E2E RESULT:", "FAILED" if FAILED["v"] else "PASS")
        return 1 if FAILED["v"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
