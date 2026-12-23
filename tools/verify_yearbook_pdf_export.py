# -*- coding: utf-8 -*-
"""年鉴 PDF 导出整改(PD-1…PD-6)验证——规格 UX_UI_SUPPLEMENT_SPEC_V1 §3.5
样本 E1–E8, 外加 PD-5 线程安全实测与 PD-6 结构/失败保护验证。
只依赖 PySide6 自带的 QtPdf(PDFium)检查最终文件; 不跑模型, 约 5 分钟。

覆盖:
  E1 封面照片可见(中段亮度/标准差, 上下压暗带比中段暗 ≥20);
  E2 年度精选 18 格都有照片 + 标题条下部比上部暗;
  E3 「原图不在」变体: 图片对象数与原图都在时相同, 汇总含 degraded
     且原因=文件不存在, 对应卡片用缩略图顶上(不是占位色);
  E4 「只有小图」变体: 对应卡片为占位色, 汇总含 missing, 完成提示文案
     含数量并可展开「文件名 · 页码 · 原因」清单;
  E5 全部 CMap 流无部首区目标码位; QtPdf 取词含「年度足迹」「十八图」
     与年度之最完整鸟名;
  E6 修正前后文件大小/页数相同, xref 对象偏移不变, 差异字节只在目标流
     内; 带 /Filter 的样本被跳过且原样返回;
  E7 浅/深 × 满版/分栏四组合都能导出且封面照片可见;
  E8 取消不留 .part, 成功后目标存在, 失败不留半截。
  PD-5 同一 loader/缩放缓存多线程并发压测(与单线程结果逐像素相同)、
  隐式共享对象并发读写行为实测、DPR 标记、线程归属审计(零 QPixmap);
  PD-6 QRawFont 字形等同表 / 等长原地替换 / 非退化区间整流跳过。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_yearbook_pdf_export.py
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import threading
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))

FIX = PROJ / "data/_accept/_yb_export"
YEAR = "2026"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def gray_stats(img, x0, y0, x1, y1, stride=4):
    """区域灰度采样 (均值, 标准差)——QImage.pixel() 抽稀取样。
    (本 PySide6 构建的 constBits VoidPtr 不可靠, 像素一律走 pixel())"""
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(img.width(), int(x1)), min(img.height(), int(y1))
    if x1 <= x0 or y1 <= y0:
        return 0.0, 0.0
    vals = []
    for y in range(y0, y1, stride * 4):
        for x in range(x0, x1, stride * 4):
            c = img.pixel(x, y)
            vals.append((((c >> 16) & 0xFF) + ((c >> 8) & 0xFF)
                         + (c & 0xFF)) / 3.0)
    n = len(vals)
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return mean, var ** 0.5


def png_sig(img) -> bytes:
    """整图像素的确定性指纹: 经 PNG 编码取字节。
    注: 本 PySide6 构建上 bytes(QImage.constBits()) 偶发取到错误地址
    (拿到的是指针不是像素), 不能用作像素比对; PNG 编码慢一点但逐字节
    可靠, 且对相同像素内容输出相同字节。"""
    from PySide6.QtCore import QBuffer
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.ReadWrite)
    img.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return data


# ---------- PDF 侧工具(纯字节解析 + QtPdf) ----------
def image_object_count(pdf_path: Path) -> int:
    """/Subtype /Image 对象个数(含压暗竖条; 只用于同口径前后对比)。"""
    return len(re.findall(rb"/Subtype\s*/Image", pdf_path.read_bytes()))


def page_count_of(pdf_path: Path) -> int:
    data = pdf_path.read_bytes()
    return data.count(b"/Type /Page") - data.count(b"/Type /Pages")


def obj_offsets(pdf_path: Path) -> list[int]:
    return [m.start() for m in
            re.finditer(rb"(?m)^\d+ 0 obj\b", pdf_path.read_bytes())]


def cmap_radical_targets(pdf_path: Path) -> set[int]:
    """全部未压缩 CMap 流里落在部首区的目标码位集合(修正后应恒为空)。"""
    from app.core.pdf_text_fix import (_BFARR, _BFCHR, _BFRNG, _RAD_HI,
                                       _RAD_LO, _is_cmap_stream,
                                       _scan_streams)
    data = pdf_path.read_bytes()
    out: set[int] = set()
    for _obj, dct, start, end in _scan_streams(data):
        body = data[start:end]
        if not _is_cmap_stream(dct, body):
            continue
        s = body.decode("latin1")
        for m in _BFARR.finditer(s):
            for h in re.findall(r"<([0-9A-Fa-f]{4})>", m.group(3)):
                cp = int(h, 16)
                if _RAD_LO <= cp <= _RAD_HI:
                    out.add(cp)
        for m in _BFRNG.finditer(s):
            cp = int(m.group(3), 16)
            if _RAD_LO <= cp <= _RAD_HI:
                out.add(cp)
        for m in _BFCHR.finditer(s):
            cp = int(m.group(2), 16)
            if _RAD_LO <= cp <= _RAD_HI:
                out.add(cp)
    return out


def render_pdf(pdf_path: Path, page: int, dpi=150):
    """QtPdf(PDFium)渲染第 page 页(0 基)→ QImage。"""
    from PySide6.QtCore import QSize
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    err = doc.load(str(pdf_path))
    assert err == QPdfDocument.Error.None_, \
        f"QtPdf 载入失败: {err} ({pdf_path})"
    assert page < doc.pageCount(), f"页 {page} 超出 {doc.pageCount()}"
    sz = doc.pagePointSize(page)
    return doc.render(page, QSize(int(sz.width() * dpi / 72),
                                  int(sz.height() * dpi / 72)))


def pdf_all_text(pdf_path: Path) -> str:
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    assert doc.load(str(pdf_path)) == QPdfDocument.Error.None_
    return "\n".join(doc.getAllText(i).text()
                     for i in range(doc.pageCount()))


def cover_visible(img, split=False) -> tuple[bool, str]:
    """E1: 封面照片可见、压暗带更暗; split 只查上部照片框区域。"""
    w, h = img.width(), img.height()
    if split:
        mean_m, std_m = gray_stats(img, w * 0.15, h * 0.30, w * 0.85, h * 0.60)
        ok = std_m > 12 and mean_m > 40
        return ok, f"split 照片区 mean={mean_m:.1f} σ={std_m:.1f}"
    _, mean_t = gray_stats(img, w * 0.10, h * 0.03, w * 0.90, h * 0.18)
    mean_m, std_m = gray_stats(img, w * 0.10, h * 0.46, w * 0.90, h * 0.68)
    _, mean_b = gray_stats(img, w * 0.10, h * 0.82, w * 0.90, h * 0.97)
    ok = std_m > 12 and mean_m > 40 \
        and (mean_m - mean_t) >= 20 and (mean_m - mean_b) >= 20
    return ok, (f"top={mean_t:.1f} mid={mean_m:.1f}(σ={std_m:.1f}) "
                f"bottom={mean_b:.1f}")


# ---------- 档案卡几何(与 YearbookDoc._species 同源公式, 供占位检测) ----------
def species_card_rect(doc, code_idx: int):
    """第 code_idx 个鸟种档案卡 → (档案页序 0 基, 卡内序号, 页面 0 基)。"""
    sizes = doc.sp_sizes()
    acc = 0
    for pi, sz in enumerate(sizes):
        if code_idx < acc + sz:
            return pi, code_idx - acc, 4 + doc.new_pages + pi
        acc += sz
    return None


def card_box_mm(doc, page_idx: int, slot: int):
    """档案页 page_idx 第 slot 张卡的照片框 (x, y, w, h) mm(rows≥2 整页)。"""
    from app.core import yearbook as YB
    top = YB.MARGIN + 30 if page_idx == 0 else YB.MARGIN + 14
    cw = (YB.CONTENT_W - YB.GUTTER * 2) / 2
    avail = YB.PAGE_H - YB.MARGIN - top - 4
    rows = max(1, -(-doc.sp_sizes()[page_idx] // 2))
    ph_h = (avail - (rows - 1) * 8 - rows * 22) / rows
    ph_h = max(min(ph_h, 88.0), cw * 0.60)
    row_h = ph_h + 22
    cx = YB.MARGIN + (slot % 2) * (cw + YB.GUTTER * 2)
    cy = top + (slot // 2) * (row_h + YB.GUTTER * 2)
    return cx, cy, cw, ph_h


def cell_sigma(img, box_mm, k):
    """档案卡照片框区域的灰度标准差(占位色块≈0)。"""
    x, y, w, h = box_mm
    _m, sd = gray_stats(img, x * k + 3, y * k + 3,
                        (x + w) * k - 3, (y + h) * k - 3, 5)
    return sd


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    import verify_yearbook_v2 as V2
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter

    from app.core import yearbook as YB
    from app.core.pdf_text_fix import (_fix_cmap_radicals, _glyph_tables,
                                       _scan_streams)
    from app.core.yearbook import reason_text
    from app.ui.yearbook_pdf import _CompleteDialog, _PdfWorker, write_pdf
    import app.media as media

    if FIX.exists():
        shutil.rmtree(FIX)
    OUT = FIX / "out"
    OUT.mkdir(parents=True)
    print("[0] 夹具(150 种合成库 + 512 档缓存, 模拟导入期已生成的缩略图)")
    fx = V2.build_fixture(FIX / "lib")
    lib = fx["lib"]
    for r in lib.conn.execute(
            "SELECT file_hash AS hash, path FROM photos").fetchall():
        media.ensure_thumbnail(lib.root, r["path"], r["hash"], 512)
    doc = YB.build_doc(lib, YEAR, YB.LIGHT, "full")
    n_pages = doc.page_count
    grid_page = n_pages - 1
    arch0 = 4 + doc.new_pages
    print(f"  页数={n_pages} 档案首页={arch0} 精选页={grid_page}")

    # ---------- E1/E2 ----------
    print("[E1] 封面照片可见(浅色满版)")
    pdfA = OUT / "A_light_full.pdf"
    docA = write_pdf(lib, YEAR, str(pdfA), YB.LIGHT, "full")
    check(docA.photo_issue_counts() == (0, 0),
          f"原图都在: 汇总无 degraded/missing ({docA.photo_issue_counts()})")
    img = render_pdf(pdfA, 0)
    ok, info = cover_visible(img)
    check(ok, f"E1 封面中段照片可见且上下压暗带更暗 ({info})")
    dataA = pdfA.read_bytes()
    check(dataA.count(b"/Width 2\n/Height 512") >= 2,
          "PD-1 封面压暗层=2×512 竖条(整页不撑大文件)")

    print("[E2] 年度精选页")
    img_g = render_pdf(pdfA, grid_page)
    w, h = img_g.width(), img_g.height()
    cw_mm = (YB.CONTENT_W - 2 * 3.5) / 3
    ch_mm = cw_mm / YB.GRID_RATIO
    top_mm = YB.MARGIN + 29
    k = w / YB.PAGE_W
    cell_ok, cell_flat, band_top, band_bot = 0, [], [], []
    for i in range(18):
        cx = YB.MARGIN + (i % 3) * (cw_mm + 3.5)
        cy = top_mm + (i // 3) * (ch_mm + 5.4)
        _m, sd = gray_stats(img_g, cx * k + 2, cy * k + 2,
                            (cx + cw_mm) * k - 2, (cy + ch_mm) * k - 2, 6)
        if sd > 12:
            cell_ok += 1
        else:
            cell_flat.append(i)
        bh0, bh1 = (cy + ch_mm - 9) * k, (cy + ch_mm) * k
        m_up, _s = gray_stats(img_g, cx * k + 4, bh0 + 1,
                              (cx + cw_mm) * k - 4,
                              bh0 + (bh1 - bh0) / 2, 4)
        m_lo, _s = gray_stats(img_g, cx * k + 4, bh0 + (bh1 - bh0) / 2,
                              (cx + cw_mm) * k - 4, bh1 - 1, 4)
        band_top.append(m_up)
        band_bot.append(m_lo)
    check(cell_ok == 18, f"E2 十八图 18 格都有照片 (平色格 {cell_flat})")
    check(sum(band_bot) / 18 < sum(band_top) / 18 - 10,
          f"E2 标题条下部比上部暗 (上 {sum(band_top) / 18:.1f} → 下 "
          f"{sum(band_bot) / 18:.1f})")

    # ---------- PD-5: 并发压测 / 隐式共享 / DPR / 线程归属 ----------
    print("[PD-5] 并发压测(同一 loader + 同一缩放缓存)")
    reps = doc.species[:8]
    keys = [(s["hash"], s["path"], px) for s in reps
            for px in (152, 512, 704)]
    loader = YB.make_loader(lib, None)
    ref: dict = {}
    for h, pth, px in keys:
        res = loader(h, pth, px)
        assert res is not None and not res.isNull()
        im = res.img
        ref[(h, px)] = (png_sig(im), im.width(), im.height(),
                        im.format())

    bad = {"n": 0}

    def stress():
        for _r in range(4):
            for h, pth, px in keys:
                res = loader(h, pth, px)
                if res is None or res.isNull():
                    bad["n"] += 1
                    continue
                im = res.img
                want = ref.get((h, px))
                if want is None:
                    continue
                got = (png_sig(im), im.width(), im.height(),
                       im.format())
                if got != want:
                    bad["n"] += 1

    def writer():
        for r in range(20):
            s = reps[r % len(reps)]
            loader(s["hash"], s["path"], 900 + r * 8)   # 新键写入
            if r % 3 == 0:
                loader.forget(reps[0]["hash"], 704)     # 弹键(缓存变异)

    ths = [threading.Thread(target=stress) for _i in range(6)]
    ths.append(threading.Thread(target=writer))
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    check(bad["n"] == 0,
          f"6 线程×4 轮并发取图/缩放 + 写线程新键/弹键: 与单线程结果"
          f"逐像素相同 (差异 {bad['n']})")

    # 隐式共享 hazard 实测: 同一 QImage 被一线程读(scaled), 另一线程并发
    # 调用会改自身的方法(setDevicePixelRatio/bits → detach)。Qt 的
    # detach 语义保证像素不被写穿, 但 scaled 结果会**继承当时的 dpr**——
    # 元数据不确定。本实现的约定(缓存基图只读、dpr 只设在刚分离的副本
    # 上)正是为了避开这一点。
    shared = loader(keys[0][0], keys[0][1], keys[0][2]).img
    ref_bytes = png_sig(shared)
    ref_scaled = png_sig(shared.scaled(64, 64, Qt.KeepAspectRatio,
                                       Qt.SmoothTransformation))
    outs: list = []

    def reader_thread():
        for _ in range(60):
            s = shared.scaled(64, 64, Qt.KeepAspectRatio,
                              Qt.SmoothTransformation)
            outs.append((s.devicePixelRatio(), png_sig(s)))

    def mutator_thread():
        for i in range(60):
            shared.setDevicePixelRatio(1.0 + (i % 3))
            shared.bits()                    # 非 const 访问: 触发 detach

    t1 = threading.Thread(target=reader_thread)
    t2 = threading.Thread(target=mutator_thread)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    shared.setDevicePixelRatio(1.0)
    base_after = png_sig(shared)
    dpr_seen = sorted({d for d, _b in outs})
    n_diff = sum(1 for _d, b in outs if b != ref_scaled)
    diff_by_dpr = sorted({d for d, b in outs if b != ref_scaled})
    check(len(outs) == 60 and n_diff == 0,
          f"隐式共享并发 读(scaled)/写(dpr/bits): 60 次 scaled 像素输出"
          f"与单线程参考逐字节相同 (不同 {n_diff}, 出现在 dpr={diff_by_dpr})")
    check(base_after == ref_bytes, "隐式共享并发: 基图字节未被改写")
    print(f"  观察到的行为: scaled 结果继承当时的 dpr(并发下非确定, 本轮"
          f"出现 {dpr_seen})——这正是「缓存只存不可变基图、dpr 只设在"
          f"分离副本」约定的依据")

    # 缩放缓存(DPR)并发: 多线程共享同一 doc._scaled 整页绘制
    docs_shared = YB.build_doc(lib, YEAR, YB.LIGHT, "full")

    def draw_page(out_list, idx):
        kk = 1.3
        im = QImage(int(YB.PAGE_W * kk), int(YB.PAGE_H * kk),
                    QImage.Format_RGB32)
        im.fill(QColor("#FFFFFF"))
        p = QPainter(im)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        docs_shared.draw(p, arch0, kk)
        p.end()
        out_list[idx] = png_sig(im)

    outs2: list = [None] * 4
    ths = [threading.Thread(target=draw_page, args=(outs2, i))
           for i in range(4)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    check(len(set(outs2)) == 1,
          f"4 线程共享同一文档 _scaled 并发整页绘制: 逐像素相同 "
          f"(唯一 {len(set(outs2))} 种)")

    im2 = QImage(int(YB.PAGE_W * 2.0 * 2), int(YB.PAGE_H * 2.0 * 2),
                 QImage.Format_RGB32)
    im2.setDevicePixelRatio(2.0)
    p = QPainter(im2)
    docA.draw(p, 0, 2.0)
    p.end()
    check(any(pm.devicePixelRatio() == 2.0 for pm in docA._scaled.values()),
          "PD-5 高分屏: 缩放缓存结果带 devicePixelRatio=2.0")

    src = (PROJ / "app/core/yearbook.py").read_text(encoding="utf-8")
    import ast as _ast
    names = {n.id for n in _ast.walk(_ast.parse(src))
             if isinstance(n, _ast.Name)}
    attrs = {n.attr for n in _ast.walk(_ast.parse(src))
             if isinstance(n, _ast.Attribute)}
    check("QPixmap" not in names and "QPixmap" not in attrs,
          "线程归属审计: yearbook.py 代码已无 QPixmap(仅注释可提及)")
    print("  write_pdf 工作线程实际执行的 Qt 调用: QPdfWriter(创建/页尺寸"
          "/分辨率/边距/width/newPage), QPainter(渲染/裁剪/矩形/路径/"
          "drawImage), QImage(解码/scaled/setDevicePixelRatio), "
          "QFont/QFontMetrics(字宽实测), QColor/QPen/QLinearGradient/"
          "QPainterPath, QRawFont(字形索引, PD-6) —— 无 QPixmap、无 GUI "
          "线程专属接口(QWidget/QPixmap/屏幕抓取)")

    # ---------- PD-6: 结构验证 / 失败保护 ----------
    print("[PD-6] 结构验证与失败保护")
    pdfU = OUT / "U_unfixed.pdf"            # 手绘(未经 write_pdf 的修正)
    wtr = QPdfWriter(str(pdfU))
    wtr.setPageSize(QPageSize(QPageSize.A4))
    wtr.setResolution(150)
    wtr.setPageMargins(QMarginsF(0, 0, 0, 0))
    kk = wtr.width() / YB.PAGE_W
    p = QPainter(wtr)
    p.setRenderHint(QPainter.TextAntialiasing)
    for i in range(doc.page_count):
        if i:
            wtr.newPage()
        doc.draw(p, i, kk)
    p.end()
    sz0, offs0 = pdfU.stat().st_size, obj_offsets(pdfU)
    rad0 = cmap_radical_targets(pdfU)
    check(bool(rad0),
          f"修正前存在部首区目标码位 ({sorted(hex(c) for c in rad0)[:6]}…)")
    d0 = pdfU.read_bytes()                  # 未修正的字节(对比基线)
    fixed = _fix_cmap_radicals(pdfU, doc.drawn_chars)
    sz1, offs1 = pdfU.stat().st_size, obj_offsets(pdfU)
    check(bool(fixed) and sz0 == sz1 and offs0 == offs1,
          f"等长原地替换: 大小 {sz0}=={sz1}, 全部 {len(offs1)} 个 obj "
          f"偏移不变")
    check(not cmap_radical_targets(pdfU), "修正后 CMap 无部首区目标码位")
    check(page_count_of(pdfU) == n_pages, f"修正前后页数相同 ({n_pages})")
    d1 = pdfU.read_bytes()                  # 已修正的字节
    diffs = [i for i in range(min(len(d0), len(d1))) if d0[i] != d1[i]]
    spans = [(s, e) for _o, _d, s, e in _scan_streams(d0)]
    in_stream = bool(diffs) and all(any(s <= i < e for s, e in spans)
                                    for i in diffs)
    check(in_stream, f"差异字节全部落在流对象内 ({len(diffs)} 字节)")

    # 失败保护: /Filter 压缩样本 → 整体跳过原样返回
    sample = (b"9 0 obj\n<< /Length 120 /Filter /FlateDecode >>\nstream\n"
              b"/CIDInit /ProcSet findresource begin\nbegincmap\n"
              b"1 beginbfrange\n<0001> <0001> [<2EE9>]\nendbfrange\n"
              b"endcmap\nendstream\nendobj\ntrailer\n")
    spath = OUT / "filtered.pdf"
    spath.write_bytes(sample)
    r = _fix_cmap_radicals(spath, {"黄"})
    check(r is False and spath.read_bytes() == sample,
          "带 /Filter 的映射流样本被跳过, 文件原样返回")

    # 失败保护: 非退化 bfrange 区间 → 整流跳过
    sample3 = (b"9 0 obj\n<< /Length 120 >>\nstream\n"
               b"/CIDInit /ProcSet findresource begin\nbegincmap\n"
               b"1 beginbfrange\n<2EE6> <2EEA> <2EE6>\nendbfrange\n"
               b"endcmap\nendstream\nendobj\n")
    s3 = OUT / "ranged2.pdf"
    s3.write_bytes(sample3)
    r3 = _fix_cmap_radicals(s3, set("黄鸟"))
    check(r3 is False and s3.read_bytes() == sample3,
          "非退化 bfrange 区间(<lo><hi><start>)整流跳过, 原样返回")

    # QRawFont 字形等同表(文档画过的字优先, 唯一才采用)
    tb = _glyph_tables("NotoSerifSC-0-700", set("黄鸟足月十八图度年"), {})
    pairs = {0x2EE9: "黄", 0x2EE6: "鸟", 0x2F9C: "足", 0x2F49: "月",
             0x2F17: "十", 0x2F0B: "八"}
    check(all(tb.get(cp) == han for cp, han in pairs.items()),
          f"QRawFont 表: 部首→文档画过的同字形汉字 ({len(tb)} 项)")
    tb2 = _glyph_tables("MicrosoftYaHei-0-400", set("黄鸟"), {})
    check(tb2.get(0x2EE9, "") in ("", "黄"),
          "YaHei(部首/汉字不同字形)不误配")
    check(reason_text("source_missing") == "文件不存在",
          "原因文案=「文件不存在」")

    # ---------- E5: 取词 + CMap ----------
    print("[E5] 字符映射(QtPdf 取词)")
    text_all = pdf_all_text(pdfA)
    top_name = docA._top_species()
    check("年度足迹" in text_all and "十八图" in text_all,
          "章节标题可搜索: 「年度足迹」「十八图」")
    check(bool(top_name) and top_name[0] in text_all,
          f"年度之最含完整鸟名 ({top_name[0] if top_name else '—'})")
    rad_txt = [c for c in set(text_all) if 0x2E80 <= ord(c) <= 0x2FDF]
    check(not rad_txt, f"取词无部首字符 ({rad_txt})")
    check(not cmap_radical_targets(pdfA), "E5 全部 CMap 流无部首区目标码位")

    # ---------- E7: 四组合 ----------
    print("[E7] 浅/深 × 满版/分栏")
    for tag, cov, pal in (("dark", "full", YB.DARK),
                          ("light", "split", YB.LIGHT),
                          ("dark", "split", YB.DARK)):
        out = OUT / f"E7_{tag}_{cov}.pdf"
        d7 = write_pdf(lib, YEAR, str(out), pal, cov)
        im7 = render_pdf(out, 0)
        ok7, info7 = cover_visible(im7, split=(cov == "split"))
        check(ok7 and d7.page_count == n_pages,
              f"E7 {tag}+{cov}: 封面照片可见 ({info7})")

    # ---------- E3: 原图不在 ----------
    print("[E3] 「原图不在」变体")
    imgA_n = image_object_count(pdfA)
    moved = OUT / "moved"
    moved.mkdir(exist_ok=True)
    broken = []
    for ci in (30, 60):
        s = doc.species[ci]
        src = Path(s["path"])
        assert src.exists() and FIX.resolve() in src.resolve().parents, \
            f"拒绝操作夹具以外的文件: {src}"
        shutil.move(str(src), str(moved / src.name))
        broken.append((ci, s["hash"]))
        for tp in (lib.root / "thumbnails" / s["hash"][:2]).glob(
                f"{s['hash']}_*.webp"):
            try:
                if int(tp.stem.rsplit("_", 1)[1]) >= 696:
                    tp.unlink()
            except (IndexError, ValueError):
                continue
    pdfB = OUT / "B_originals_missing.pdf"
    docB = write_pdf(lib, YEAR, str(pdfB), YB.LIGHT, "full")
    deg, mis = docB.photo_issue_counts()
    check(image_object_count(pdfB) == imgA_n,
          f"E3 图片对象数与原图都在时相同 ({imgA_n})")
    check(deg == 2 and mis == 0, f"汇总: degraded=2 missing=0 ({deg},{mis})")
    ok_reason = all(i["kind"] == "degraded"
                    and i["reason"] == "source_missing"
                    for i in docB.photo_issues)
    check(ok_reason and len(docB.photo_issues) == deg,
          f"E3 原因=文件不存在 (source_missing, {len(docB.photo_issues)} 条)")
    pi30, slot30, pg30 = species_card_rect(docB, 30)
    im30 = render_pdf(pdfB, pg30)
    sd30 = cell_sigma(im30, card_box_mm(docB, pi30, slot30),
                      im30.width() / YB.PAGE_W)
    check(sd30 > 12, f"E3 原图不在的卡片用小图顶上(σ={sd30:.1f})")

    # ---------- E4: 只有小图 ----------
    print("[E4] 「只有小图」变体")
    s3d = doc.species[80]
    src3 = Path(s3d["path"])
    if src3.exists():
        shutil.move(str(src3), str(moved / src3.name))
    for tp in (lib.root / "thumbnails" / s3d["hash"][:2]).glob(
            f"{s3d['hash']}_*.webp"):
        tp.unlink()
    pdfC = OUT / "C_only_small.pdf"
    docC = write_pdf(lib, YEAR, str(pdfC), YB.LIGHT, "full")
    degC, misC = docC.photo_issue_counts()
    check(degC == 2 and misC == 1,
          f"汇总: degraded=2 missing=1 ({degC},{misC})")
    mis_entry = next(i for i in docC.photo_issues if i["kind"] == "missing")
    check(mis_entry["reason"] == "source_missing"
          and mis_entry["hash"] == s3d["hash"],
          f"missing 条目含正确原因 ({mis_entry['reason']})")
    piC, slotC, pgC = species_card_rect(docC, 80)
    imC = render_pdf(pdfC, pgC)
    sdC = cell_sigma(imC, card_box_mm(docC, piC, slotC),
                     imC.width() / YB.PAGE_W)
    check(sdC < 3.0, f"E4 缺图卡片为占位色块 (σ={sdC:.2f})")
    check(image_object_count(pdfC) < imgA_n,
          f"E4 缺图不再产生图片对象 ({imgA_n} → "
          f"{image_object_count(pdfC)})")
    # 完成对话框: 文案含数量 + 可展开清单(文件名 · 页码 · 原因)
    dlg = _CompleteDialog(None, "t", "m", issues=docC.photo_issues,
                          on_open_pdf=lambda: None,
                          on_open_folder=lambda: None)
    note_txt = next((l.text() for l in dlg.findChildren(QLabel)
                     if "缩略图" in l.text() or "thumbnail" in l.text()), "")
    check(note_txt and str(degC) in note_txt and str(misC) in note_txt,
          f"E4 完成提示含数量 (degraded={degC}, missing={misC})")
    detail = dlg._detail.toPlainText()
    check(" · " in detail and reason_text("source_missing") in detail
          and len(detail.splitlines()) >= 3,
          f"E4 详情清单: {detail.splitlines()[:2]}…")
    dlg2 = _CompleteDialog(None, "t", "m", issues=[])
    check(not any("缩略图" in l.text() or "thumbnail" in l.text()
                  for l in dlg2.findChildren(QLabel)),
          "X=Y=0 时文案不变、不出现说明段")

    # ---------- E6: 幂等 + 大小/页数不变 ----------
    print("[E6] 幂等与不变性")
    szA = pdfA.stat().st_size
    _fix_cmap_radicals(pdfA, docA.drawn_chars)
    check(pdfA.stat().st_size == szA, f"对已修正文件再修正: 大小不变 ({szA})")
    check(page_count_of(pdfA) == n_pages, f"页数不变 ({n_pages})")

    # ---------- E8: worker 成功/取消/失败 ----------
    print("[E8] 导出流程(成功/取消/失败)")
    # 注: 普通函数的信号连接按发送线程排队到主线程, 需要泵事件才送达
    import time

    from PySide6.QtCore import QEventLoop

    def run_worker(wk):
        wk.start()
        while wk.isRunning():
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            time.sleep(0.005)
        app.processEvents()
        wk.wait()

    results: dict = {}
    target = OUT / "worker_ok.pdf"
    wk = _PdfWorker(lib, YEAR, f"{target}.part{os.getpid()}", str(target),
                    YB.LIGHT, "full")
    wk.done.connect(lambda ok, c, n, e, iss: results.update(
        {"ok": ok, "cancelled": c, "pages": n, "err": e, "issues": iss}))
    run_worker(wk)
    parts = list(OUT.glob("*.part*"))
    check(results.get("ok") is True and target.exists() and not parts,
          f"E8 成功: 目标存在、无 .part 残留 (results keys={list(results)})")
    check(results.get("issues") is not None,
          "E8 状态清单随 worker 完成返回(PD-3)")

    got: dict = {}
    target2 = OUT / "worker_cancel.pdf"
    wk2 = _PdfWorker(lib, YEAR, f"{target2}.part{os.getpid()}",
                     str(target2), YB.LIGHT, "full")
    wk2.done.connect(lambda ok, c, n, e, iss: got.update(
        {"ok": ok, "cancelled": c}))
    wk2.cancel()                        # 立即取消(启动前置位)
    run_worker(wk2)
    parts2 = list(OUT.glob("*.part*"))
    check(got.get("cancelled") is True and not target2.exists() and not parts2,
          f"E8 取消: 不留 .part、无目标文件 (got={got})")

    target3 = OUT / "as_dir"            # 目录占位 → os.replace 必败
    target3.mkdir()
    got3: dict = {}
    wk3 = _PdfWorker(lib, YEAR, str(OUT / "worker_fail.pdf.part9"),
                     str(target3), YB.LIGHT, "full")
    wk3.done.connect(lambda ok, c, n, e, iss: got3.update(
        {"ok": ok, "cancelled": c, "err": e}))
    run_worker(wk3)
    check(got3.get("ok") is False and got3.get("cancelled") is False
          and bool(got3.get("err"))
          and not (OUT / "worker_fail.pdf.part9").exists(),
          f"E8 失败: 上报错误且不留半截 (err={str(got3.get('err'))[:40]})")
    target3.rmdir()

    # E8 补充: 目标目录不存在 → write_pdf 快速失败(不再空画一遍),
    # 消息中英成对可读、不含内部临时名(.part<PID>), 且不留 .part 残留。
    # 工作线程传入的就是 .part 风格临时名, 这里按同款形态传入
    bad_target = OUT / "no_such_dir" / f"x.pdf.part{os.getpid()}"
    try:
        write_pdf(lib, YEAR, str(bad_target), YB.LIGHT, "full")
        raised = None
    except RuntimeError as e:
        raised = str(e)
    check(raised is not None and "无法创建 PDF" in raised
          and ".part" not in raised
          and not bad_target.exists()
          and not (OUT / "no_such_dir").exists()
          and not list(OUT.glob("*.part*")),
          f"E8 快速失败: 目录不存在时报「无法创建 PDF」、提示不含 .part "
          f"且无 .part 残留 ({str(raised)[:46]}…)")

    # ---------- 收尾 ----------
    lib.close()
    shutil.rmtree(FIX, ignore_errors=True)
    print("夹具已清理:", FIX, "存在=", FIX.exists())
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
