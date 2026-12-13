# -*- coding: utf-8 -*-
"""WP-U 大图库性能复测(2026-12-13, 只测不改): 5000/20000/50000 张合成库
实测时间线, 给「网格只渲染可见范围」的决策拿数字。

沿 tools/verify_perf.py 的合成库写法放大: 很小的合成 JPEG(内容互不相同→
file_hash 不撞车), 拍摄日期分布在 3 年里、每天几张到几十张, 约三成照片成
2 秒内连拍(直接写 photos.group_id, 口径同 core.burst 的 "g<最小id>");
照片行与 EXIF 行 executemany 直接入库, 不跑识别与美学(识别结果留空),
鸟点/鸟种留空; 星级随机打给约 40% 照片——给「星级筛选」切换一个真实子集。

每个规模在独立子进程里跑(内存基线互不污染), 连测 3 次、每次测前先清
缩略图磁盘缓存(=真冷启动), 取中位数:
  · Library.timeline() 耗时;
  · 时间线页 show()+refresh 到界面空闲的墙钟(processEvents 泵到稳定);
  · 进程内存增量(psutil 缺失时用 ctypes 调 GetProcessMemoryInfo);
  · 滚到最底再滚回顶部到空闲;
  · 星级筛选切到 ★3+ 到空闲;
  · 再 refresh() 一次(数据没变, 应命中数据签名跳过);
  · 后台原图扫描完成(WP-V2 新增, 字段 scan_done_s): 首刷「到空闲」时
    真扫描还在页面自有线程池里跑, 量完空闲后等 page._scan_pool 排空
    (waitForDone 阻塞等待不持 GIL, 不会饿死扫描线程)再泵一次到空闲,
    记 首刷起→扫描完成+事件收尾 的墙钟。只新增字段, 现有字段口径不动。
另测一组预生成缩略图(96 档 + 256 档)后的同组指标(单次)。预生成两档的
原因: month_view._thumb 请求 max(256, 网格档位), 默认档 132 → 实际请求
256, 只预生成 96 时间线根本用不到。

达标线: 2 万张首刷 ≤ 3 秒; 5 万张首刷 ≤ 8 秒; 5 万张进程内存增量 ≤ 1.5 GB。

注意: 「到空闲」的数值 = 操作开始 → 最后一次成块事件处理结束的墙钟;
连续 0.5s 没有成块事件才判定为空闲(确认窗用于判定, 不计入数值), 快操作
(如签名跳过)不会被垫上 0.5s 底数。机器忙时数字会偏慢——请在没有其他
测试运行时执行本脚本, 拿数字做决策前务必在空闲机器复跑。
另: TimelinePage 构造时会恢复上次的筛选值(WP-Q1「筛选记忆」, 并行 WP
同期加入), 本脚本每轮测量前把六维下拉挡信号归零——保证首刷量的是全量
视图、星级切换是真实的 全部→★3+。

用法:
  .venv/Scripts/python.exe -X utf8 tools/perf_scale_audit.py
  (子进程模式, 只测单个规模: ... tools/perf_scale_audit.py --run-size 20000)

临时库: data/_perf_scale/lib_<张数>/。正常结束整个删除; 中途中断会保留,
再次运行按「照片数+文件数」校验后复用或重建(可续跑)。"""
from __future__ import annotations

import argparse
import ctypes
import gc
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

DATA = PROJ / "data/_perf_scale"
SIZES = (5000, 20000, 50000)
REPEATS = 3
WIN_W, WIN_H = 1400, 900

REMINDER = ("提醒: 本脚本测的是墙钟时间, 请在没有其他测试运行时执行"
            "(其他负载会让数字偏慢); 本轮结果只作参考, 决策前请在空闲机器复跑。")


# ---------------- 进程内存(psutil 缺失时走 ctypes) ----------------
class _PMCEx(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX(含尾部的 PrivateUsage 私有提交)。
    字段顺序必须与 SDK 一致: PeakWorkingSetSize 在 WorkingSetSize 之前。"""
    _fields_ = [("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def proc_mem_mb():
    """(工作集MB, 私有提交MB)。psutil 有则用, 否则 ctypes GetProcessMemoryInfo。
    64 位下伪句柄(-1)必须走 c_void_p/argtypes 声明, 否则调用失败。"""
    try:
        import psutil
        mi = psutil.Process().memory_info()
        return mi.rss / 1048576.0, mi.vms / 1048576.0
    except Exception:
        pass
    pmc = _PMCEx()
    pmc.cb = ctypes.sizeof(_PMCEx)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    fn = getattr(k32, "K32GetProcessMemoryInfo", None)
    if fn is None:                       # 老系统: psapi.dll
        fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = (ctypes.c_void_p, ctypes.POINTER(_PMCEx), ctypes.c_ulong)
    fn.restype = ctypes.c_int
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    if not ok:
        return float("nan"), float("nan")
    return pmc.WorkingSetSize / 1048576.0, pmc.PrivateUsage / 1048576.0


# ---------------- 事件泵: show/refresh 后 processEvents 到稳定 ----------------
def pump_until_idle(app, max_s=720.0, quiet_s=0.5):
    """泵 processEvents 直到界面稳定: 连续 quiet_s 秒没有处理任何成块事件
    (单次 processEvents 耗时/耗 CPU > 1.5ms 视为成块)即视为空闲。
    返回 (到最后一次成块工作结束的秒数, 是否触到 max_s 上限)——确认窗只
    用于判定、不计入数值, 快操作(签名跳过)不会被垫上 quiet_s 底数。
    触到上限(True)=计时被截断, 结果只作下限。"""
    t0 = time.perf_counter()
    last_work = t0
    last_beat = t0
    while True:
        now = time.perf_counter()
        if now - last_beat >= 30.0:
            print(f"    …仍在等界面空闲(已 {now - t0:.0f}s)", flush=True)
            last_beat = now
        if now - t0 >= max_s:
            print(f"    ! 等待空闲超过 {max_s:.0f}s 上限, 按空闲处理"
                  "(该次计时只作下限)", flush=True)
            return last_work - t0, True
        c0 = time.process_time()
        app.processEvents()
        if (time.process_time() - c0) > 0.0015 or \
                (time.perf_counter() - now) > 0.0015:
            last_work = time.perf_counter()
            continue
        time.sleep(0.005)
        if time.perf_counter() - last_work >= quiet_s:
            return last_work - t0, False


# ---------------- 合成库 ----------------
def day_plan(n: int, rnd: random.Random):
    """n 张摊到 3 年(2024-01-01~2026-12-13): 每天几张到几十张。"""
    import datetime
    d0 = datetime.date(2024, 1, 1)
    d1 = datetime.date(2026, 12, 13)
    days = [d0 + datetime.timedelta(days=i)
            for i in range((d1 - d0).days + 1)]
    w = [rnd.uniform(0.25, 1.75) for _ in days]
    s = sum(w)
    floor_one = 1 if n >= len(days) else 0
    counts = [max(floor_one, round(n * x / s)) for x in w]
    diff = n - sum(counts)
    i = 0
    while diff and i < 10 * len(days):     # 舍入余数摊回去(保证总数=n)
        k = i % len(counts)
        if diff > 0:
            counts[k] += 1
            diff -= 1
        elif counts[k] > floor_one:
            counts[k] -= 1
            diff += 1
        i += 1
    return list(zip(days, counts))


def synth_jpeg(path: Path, pid: int):
    """内容互不相同的小合成 JPEG(800×600): 底色/椭圆/斜线随 pid 变化→
    文件字节与 file_hash 互不相同(指纹不撞车)。确定性, 无随机。"""
    from PIL import Image, ImageDraw
    base = ((pid * 29 + 40) % 216, (pid * 53 + 20) % 216, (pid * 97 + 60) % 216)
    im = Image.new("RGB", (800, 600), base)
    d = ImageDraw.Draw(im)
    x = (pid * 131) % 560
    y = (pid * 197) % 400
    d.ellipse((x, y, x + 160 + pid % 120, y + 120 + pid % 90),
              fill=((pid * 71) % 256, (pid * 113) % 256, (pid * 151) % 256))
    d.line((pid % 800, 0, (pid * 3 + 137) % 800, 600),
           fill=(255 - base[0], 255 - base[1], 255 - base[2]), width=3)
    d.rectangle((0, 560, 800, 600), fill=(30, 34, 40))
    im.save(path, "JPEG", quality=80)


def _photo_layout(n: int, rnd: random.Random):
    """→ [(pid, taken_at"YYYY-MM-DD HH:MM:SS", 连拍序号|None)]。
    约三成照片按 2~8 张一组、组内 0.5s/张(整组 ≤2s)排成连拍。"""
    import datetime
    rows = []
    pid = 0
    for day, cnt in day_plan(n, rnd):
        quota = round(cnt * 0.3)
        if 1 <= quota < 2 and cnt >= 4:
            quota = 2                  # 一天 4~6 张也至少凑一小撮连拍
        items = []                     # (当天秒偏移, 组号|None)
        left = quota
        gno = 0
        while left >= 2:               # 连拍组: 2~8 张, 2 秒内
            g = min(rnd.randint(2, 8), left)
            base = rnd.uniform(5 * 3600, 19 * 3600 - 8)
            for j in range(g):
                items.append((base + j * 0.5, gno))
            gno += 1
            left -= g
        for _ in range(left):          # 凑不成组的零头当单张
            items.append((rnd.uniform(5 * 3600, 19 * 3600), None))
        for _ in range(cnt - len(items)):
            items.append((rnd.uniform(5 * 3600, 19 * 3600), None))
        rnd.shuffle(items)
        for off, bkey in items:
            pid += 1
            hh = int(off // 3600)
            mm = int(off % 3600 // 60)
            ss = int(off % 60)
            ts = f"{day.isoformat()} {hh:02d}:{mm:02d}:{ss:02d}"
            rows.append((pid, ts, bkey))
    return rows


def build_library(lib_dir: Path, n: int) -> float:
    """造合成库: JPEG 文件 + photos/exif 直接入库(无识别/无美学)。
    返回耗时秒。照片行 group_id 口径同 core.burst: "g<组内最小id>"。"""
    import app.media as media
    from app.db import Library
    lib = Library(lib_dir)
    t0 = time.perf_counter()
    rnd = random.Random(42)
    src = lib_dir / "src"
    src.mkdir(parents=True, exist_ok=True)
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES('copy',?,'CN',1)",
        (str(src),))
    bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    rows = _photo_layout(n, rnd)
    gid_of = {}
    gmin: dict[int, int] = {}
    for pid, _ts, bkey in rows:
        if bkey is not None:
            prev = gmin.get(bkey)
            gmin[bkey] = pid if prev is None else min(prev, pid)
    for pid, _ts, bkey in rows:
        if bkey is not None:
            gid_of[pid] = f"g{gmin[bkey]}"
    ph_rows, ex_rows = [], []
    for pid, ts, _bkey in rows:
        p = src / f"{pid >> 8:03x}" / f"p{pid:06d}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        synth_jpeg(p, pid)
        st = p.stat()
        fh = media.file_hash(p)        # 产品同款指纹(大小+首尾256KB SHA1)
        rating = rnd.choices((0, 1, 2, 3, 4, 5), weights=(60, 5, 8, 10, 9, 8))[0]
        ph_rows.append((pid, str(p), fh, st.st_size, st.st_mtime,
                        800, 600, bid, rating, gid_of.get(pid)))
        ex_rows.append((pid, ts))
        if pid % 5000 == 0:
            print(f"  造库 {pid}/{n} …", flush=True)
    lib.conn.executemany(
        "INSERT INTO photos(id,path,file_hash,size,mtime,width,height,"
        "batch_id,rating,group_id) VALUES(?,?,?,?,?,?,?,?,?,?)", ph_rows)
    lib.conn.executemany(
        "INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
        ex_rows)
    lib.conn.commit()
    dt = time.perf_counter() - t0
    lib.conn.close()
    return dt


def ensure_library(lib_dir: Path, n: int):
    """合成库就绪: 已有且照片数/文件数都对 → 复用(续跑); 否则重建。
    返回 (Library, 造库耗时秒|0, 是否复用)。"""
    from app.db import Library
    if (lib_dir / "catalog.db").exists():
        lib = Library(lib_dir)
        try:
            have = lib.photo_count()
        except Exception:
            have = -1
        n_files = sum(1 for _ in (lib_dir / "src").rglob("*.jpg")) \
            if (lib_dir / "src").exists() else 0
        if have == n and n_files == n:
            print(f"复用现有合成库 {lib_dir.name}({n} 张, 续跑)", flush=True)
            return lib, 0.0, True
        lib.conn.close()
        print(f"现有库不完整(照片 {have}, 文件 {n_files}), 重建…", flush=True)
        shutil.rmtree(lib_dir, ignore_errors=True)
    lib_dir.mkdir(parents=True, exist_ok=True)
    gen_s = build_library(lib_dir, n)
    print(f"  合成库就绪: {n} 张, 造库 {gen_s:.1f}s", flush=True)
    return Library(lib_dir), gen_s, False


def wipe_thumbnails(lib_dir: Path):
    """清缩略图磁盘缓存(冷启动口径)。"""
    t = lib_dir / "thumbnails"
    if t.exists():
        shutil.rmtree(t)
    t.mkdir(parents=True)


def pregen_thumbnails(lib) -> int:
    """预生成缩略图: 256 档(时间线实际请求尺寸)先做, 96 档随后——96 可由
    已缓存的 256 降采样, 不必再解码原图(顺序反了会多解码一倍)。"""
    import app.media as media
    rows = lib.conn.execute(
        "SELECT id, path, file_hash FROM photos ORDER BY id").fetchall()
    for k, r in enumerate(rows, 1):
        media.ensure_thumbnail(lib.root, r["path"], r["file_hash"], 256)
        media.ensure_thumbnail(lib.root, r["path"], r["file_hash"], 96)
        if k % 5000 == 0:
            print(f"  预生成缩略图 {k}/{len(rows)} …", flush=True)
    return len(rows)


# ---------------- 单轮测量 ----------------
def _reset_filters(page):
    """六维筛选下拉挡信号归零(WP-Q1筛选记忆, 2026-12-13并行WP加入:
    TimelinePage.__init__ 末尾 _restore_tl_filters 会恢复上次的筛选值,
    不归零的话第2/3次冷启动首刷只渲染上次筛出的子集, 口径全错)。
    挡信号=不触发 refresh; 测量口径要求每次首刷都是全量视图。"""
    for cmb in (page.rating_filter, page.pick_filter, page.tag_filter,
                page.col_filter, page.spot_filter, page.conf_filter):
        cmb.blockSignals(True)
        cmb.setCurrentIndex(0)
        cmb.blockSignals(False)


def measure_once(app, lib, n: int) -> dict:
    """一轮完整生命周期: 冷页面构建→首刷空闲→内存→滚动→星级筛选→签名跳过。"""
    from app.ui.timeline import TimelinePage
    gc.collect()
    for _ in range(3):
        app.processEvents()
    time.sleep(0.3)
    app.processEvents()
    rss0, priv0 = proc_mem_mb()

    t0 = time.perf_counter()
    lib.timeline()
    timeline_ms = (time.perf_counter() - t0) * 1000

    page = TimelinePage(lib, None)
    _reset_filters(page)
    page.resize(WIN_W, WIN_H)
    capped = False
    t0 = time.perf_counter()
    page.show()
    page.refresh(force=True)
    t_sync = time.perf_counter()
    busy, cap = pump_until_idle(app, max_s=720)
    capped |= cap
    first_s = (t_sync - t0) + busy          # 同步刷新耗时 + 事件收尾耗时
    rss1, priv1 = proc_mem_mb()

    # WP-V2 后台原图扫描: 「到空闲」时真扫描多半还没结束, 在这里补等
    # 扫描池排空 + 再泵到空闲(回传/回写/自动重画落地), 记录首刷起→
    # 原图可用性最终落定的墙钟。放在内存快照之后: 不挪动上面各指标的
    # 取样时刻, 只新增 scan_done_s 一个字段。
    scan_done_s = None
    scan_pool = getattr(page, "_scan_pool", None)
    if scan_pool is not None:
        scan_pool.waitForDone(120000)
        _busy2, _cap2 = pump_until_idle(app, max_s=60)
        capped |= _cap2
        scan_done_s = time.perf_counter() - t0

    scroll_s = 0.0
    bar = page.scroll.verticalScrollBar()
    for val in (bar.maximum(), 0):          # 滚到底 → 回顶
        t0 = time.perf_counter()
        bar.setValue(val)
        busy, cap = pump_until_idle(app, max_s=180)
        capped |= cap
        scroll_s += busy

    t0 = time.perf_counter()
    page.rating_filter.setCurrentIndex(3)   # 评分: 全部 → ★3+(触发 force 刷新)
    t_sync = time.perf_counter()
    busy, cap = pump_until_idle(app, max_s=720)
    capped |= cap
    filter_s = (t_sync - t0) + busy

    t0 = time.perf_counter()
    page.refresh()                          # 数据没变 → 应命中签名跳过
    t_sync = time.perf_counter()
    busy, cap = pump_until_idle(app, max_s=30)
    capped |= cap
    skip_ms = ((t_sync - t0) + busy) * 1000

    page._thumb_cache.clear()
    page.hide()
    page.deleteLater()
    for _ in range(5):
        app.processEvents()
    gc.collect()
    return {"timeline_ms": timeline_ms, "first_s": first_s,
            "mem_before_mb": rss0, "mem_after_mb": rss1,
            "mem_delta_mb": rss1 - rss0, "priv_delta_mb": priv1 - priv0,
            "scroll_s": scroll_s, "filter_s": filter_s,
            "skip_ms": skip_ms, "scan_done_s": scan_done_s,
            "capped": bool(capped)}


# ---------------- 子进程模式: 单规模 ----------------
def run_size(n: int, keep: bool) -> int:
    print(REMINDER, flush=True)
    lib_dir = DATA / f"lib_{n}"
    DATA.mkdir(parents=True, exist_ok=True)
    lib, gen_s, reused = ensure_library(lib_dir, n)
    # 干净基线(建库后、Qt/主题加载前): 「净内存增量」的分母——每轮的
    # mem_after 减它, 不受上一轮页面释放后工作集残留的影响(RSS 不立即
    # 回落会让轮间增量失真, 首轮/净增量才是真实占用)。
    base_rss, _base_priv = proc_mem_mb()

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    app.setApplicationName("鸟迹 BirdTrace")  # i18n:ok
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    cold = []
    for k in range(1, REPEATS + 1):
        print(f"--- 规模{n} 冷启动 {k}/{REPEATS} (清缩略图缓存) ---", flush=True)
        wipe_thumbnails(lib_dir)
        m = measure_once(app, lib, n)
        m["mem_clean_delta_mb"] = m["mem_after_mb"] - base_rss
        cold.append(m)
        print(f"    timeline() {m['timeline_ms']:.0f}ms | 首刷到空闲 "
              f"{m['first_s']:.2f}s | 内存增量 +{m['mem_delta_mb']:.0f}MB"
              f"(净 +{m['mem_clean_delta_mb']:.0f})"
              f"{'(截断)' if m['capped'] else ''} | 滚到底+回顶 {m['scroll_s']:.2f}s"
              f" | 星级筛选切换 {m['filter_s']:.2f}s | 签名跳过 "
              f"{m['skip_ms']:.0f}ms | 后台扫描完成 {m['scan_done_s']:.2f}s",
              flush=True)

    print(f"--- 规模{n} 预生成缩略图(96+256)后复测 ---", flush=True)
    t0 = time.perf_counter()
    n_th = pregen_thumbnails(lib)
    pregen_s = time.perf_counter() - t0
    print(f"  预生成 {n_th} 张 ×2档 用时 {pregen_s:.1f}s", flush=True)
    pre = measure_once(app, lib, n)
    pre["mem_clean_delta_mb"] = pre["mem_after_mb"] - base_rss
    print(f"    timeline() {pre['timeline_ms']:.0f}ms | 首刷到空闲 "
          f"{pre['first_s']:.2f}s | 内存增量 +{pre['mem_delta_mb']:.0f}MB"
          f"(净 +{pre['mem_clean_delta_mb']:.0f})"
          f" | 滚到底+回顶 {pre['scroll_s']:.2f}s | 星级筛选切换 "
          f"{pre['filter_s']:.2f}s | 签名跳过 {pre['skip_ms']:.0f}ms | "
          f"后台扫描完成 {pre['scan_done_s']:.2f}s", flush=True)

    res = {"size": n, "gen_s": gen_s, "lib_reused": reused,
           "mem_clean_base_mb": base_rss,
           "cold": cold, "pregen": pre, "pregen_gen_s": pregen_s}
    (DATA / f"result_{n}.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    lib.conn.close()
    if not keep:
        shutil.rmtree(lib_dir, ignore_errors=True)
        try:
            (DATA / f"result_{n}.json").unlink()
            if not any(DATA.iterdir()):
                DATA.rmdir()
        except OSError:
            pass
    return 0


# ---------------- 汇总打印 ----------------
def _med(vals):
    return sorted(vals)[len(vals) // 2]


def _fmt_s(vals):
    return f"{_med(vals):5.2f}s ({min(vals):.2f}~{max(vals):.2f})"


def _fmt_ms(vals):
    return f"{_med(vals):6.0f}ms ({min(vals):.0f}~{max(vals):.0f})"


def _fmt_mb(vals):
    return f"+{_med(vals):.0f} ({min(vals):.0f}~{max(vals):.0f})"


def print_report(results: dict) -> bool:
    """打印结果表 + 逐条达标结论。返回「已评估的达标线是否全过」。"""
    print("\n" + "=" * 88)
    print("WP-U 大图库性能复测结果(每格: 中位 (最小~最大); 冷启动×3, "
          "每次测前清缩略图缓存)")
    print("!! 本轮若有其他测试并行, 数字可能偏慢, 只作参考 !!")
    print("=" * 88)
    head = (f"{'规模':>6}  {'timeline()':>24}  {'首刷到空闲':>22}  "
            f"{'内存增量MB':>20}  {'滚动到底+回顶':>20}  {'星级筛选切换':>20}  "
            f"{'refresh签名跳过':>24}")
    print(head)
    for n in sorted(results):
        r = results[n]
        cold = r["cold"]
        capped = any(m["capped"] for m in cold)
        print(f"{n:>6}  {_fmt_ms([m['timeline_ms'] for m in cold])}  "
              f"{_fmt_s([m['first_s'] for m in cold])}  "
              f"{_fmt_mb([m['mem_delta_mb'] for m in cold])}  "
              f"{_fmt_s([m['scroll_s'] for m in cold])}  "
              f"{_fmt_s([m['filter_s'] for m in cold])}  "
              f"{_fmt_ms([m['skip_ms'] for m in cold])}"
              + ("  [等待空闲触发上限, 只作下限]" if capped else ""))
    if any("pregen" in r for r in results.values()):
        print("-- 预生成缩略图(96+256)后, 单次 --")
        for n in sorted(results):
            r = results[n]
            if "pregen" not in r:
                continue
            m = r["pregen"]
            print(f"{n:>6}  {m['timeline_ms']:>20.0f}ms  "
                  f"{m['first_s']:>18.2f}s  {m['mem_delta_mb']:>16.0f}  "
                  f"{m['scroll_s']:>18.2f}s  {m['filter_s']:>18.2f}s  "
                  f"{m['skip_ms']:>20.0f}ms")
    # WP-V2 新增指标: 「首刷到空闲」时后台原图扫描往往还在跑, 这里单独
    # 给出扫描最终落定(池排空+事件收尾)的中位墙钟——原图可用性的真实
    # 确认时刻, 现有各列口径不受影响。
    for n in sorted(results):
        vals = [m.get("scan_done_s") for m in results[n].get("cold") or []
                if m.get("scan_done_s") is not None]
        if vals:
            print(f"后台原图扫描完成 规模{n}: {_fmt_s(vals)} "
                  "(首刷起→扫描池排空+事件收尾, 冷启动中位)")
    print()
    ok = True
    checked = 0
    v20 = results.get(20000, {}).get("cold")
    if v20:
        checked += 1
        f = _med([m["first_s"] for m in v20])
        good = f <= 3.0
        ok &= good
        print(f"达标线① 2万张首刷 ≤ 3 秒     → 中位 {f:.2f}s → "
              f"{'✓ 达标' if good else '✗ 不达标'}")
    v50 = results.get(50000, {}).get("cold")
    if v50:
        f = _med([m["first_s"] for m in v50])
        good = f <= 8.0
        ok &= good
        checked += 1
        print(f"达标线② 5万张首刷 ≤ 8 秒     → 中位 {f:.2f}s → "
              f"{'✓ 达标' if good else '✗ 不达标'}")
        mem = _med([m["mem_delta_mb"] for m in v50])
        clean = [m.get("mem_clean_delta_mb") for m in v50]
        if all(v is not None for v in clean):
            mem = _med(clean)   # 净增量(相对进程起点): 不受轮间工作集残留影响
        good = mem <= 1536
        ok &= good
        checked += 1
        tag = "净增量" if all(v is not None for v in clean) else "增量"
        print(f"达标线③ 5万张内存{tag} ≤ 1.5 GB → 中位 +{mem:.0f}MB → "
              f"{'✓ 达标' if good else '✗ 不达标'}")
    print()
    return checked > 0 and bool(ok)


# ---------------- 父进程模式: 全部规模 ----------------
def run_all(sizes) -> int:
    print(REMINDER, flush=True)
    print(f"规模: {', '.join(map(str, sizes))}; 每规模冷启动×{REPEATS}取中位"
          f"(另有预生成缩略图单次); 结果表在最后统一打印。", flush=True)
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)   # 总则: 真实窗口平台, 不设 offscreen
    env["PYTHONIOENCODING"] = "utf-8"
    env["PERF_SCALE_KEEP"] = "1"       # 子进程保留数据, 由父进程统一清理
    results = {}
    failed = []
    try:
        for n in sizes:
            print(f"\n===== 规模 {n} 张(独立子进程) =====", flush=True)
            cmd = [sys.executable, "-X", "utf8",
                   str(Path(__file__).resolve()), "--run-size", str(n)]
            proc = subprocess.run(cmd, cwd=str(PROJ), env=env)
            fp = DATA / f"result_{n}.json"
            if proc.returncode == 0 and fp.exists():
                results[n] = json.loads(fp.read_text(encoding="utf-8"))
            else:
                failed.append(n)
                print(f"  ! 规模 {n} 未完成(exit={proc.returncode})",
                      flush=True)
    except KeyboardInterrupt:
        print("\n被中断; 已生成的临时库保留在 data/_perf_scale/, "
              "可直接重跑续测。", flush=True)
        return 1
    all_ok = False
    if results:
        all_ok = print_report(results)
        if failed:
            print(f"未完成的规模: {', '.join(map(str, failed))}", flush=True)
    shutil.rmtree(DATA, ignore_errors=True)
    gone = not DATA.exists()
    print(f"临时库清理: {'data/_perf_scale 已删除' if gone else
                     '!! data/_perf_scale 删除失败, 请手动删除'}", flush=True)
    if failed:
        return 1
    print("测量全部完成" + ("; 已评估的达标线全部达标"
                           if all_ok else "(存在不达标项或规模不全, 结论见上)")
          + "。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="WP-U 大图库性能复测(只测不改)")
    ap.add_argument("--run-size", type=int, default=None,
                    help="子进程模式: 只测单个规模(一般不用手动调)")
    args = ap.parse_args()
    if args.run_size:
        return run_size(args.run_size,
                        keep=os.environ.get("PERF_SCALE_KEEP") == "1")
    return run_all(SIZES)


if __name__ == "__main__":
    sys.exit(main())
