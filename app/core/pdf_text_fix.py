# -*- coding: utf-8 -*-
"""年鉴 PDF 字符映射修正(PD-6, 2026-12-23)。

QPdfWriter 为每份嵌入字体建立「字形→字符」反查表(ToUnicode CMap); 某些
字体(Noto Serif SC / DengXian 等)把部首字符与对应汉字映射到**同一个字形**,
反查时部首码位(更小)胜出——标题「年度足迹」复制出来是「年度⾜迹」, 全文
搜索「年度足迹」命中 0 处(D3)。

修法(J3, 不换字体): 导出后、原子改名前(文件还是 .part 临时名), 对**未压缩**
的 CMap 流做**等长原地替换**——目标码位落在部首区(U+2E80–U+2FDF)的条目改
成对应汉字:
  1. 优先取本文档实际画过的字里、在该字体中与该部首字形索引相同的那个
     (QRawFont 比较, 唯一才采用);
  2. 取不到再用内置对照表(康熙部首经 NFKC 兼容分解; 部首补充区只收录
     与规范汉字字形等同的常用项)。
只影响「复制 / 搜索 / 读屏」得到的字符, 不改任何字形与版面。

失败保护: 只处理「以 CMap 头开始、含 begincmap、未压缩(字典里没有
/Filter)」的流; 替换必须等长(4 位十六进制换 4 位); 流带压缩、长度会变、
结构不符预期(多码位条目 / 非退化 bfrange 区间)时**整体跳过**, 文件原样
落盘。等长原地替换不移动任何字节, 交叉引用偏移不受影响。
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

_RAD_LO, _RAD_HI = 0x2E80, 0x2FDF       # 部首区: CJK 部首补充 + 康熙部首

# 部首补充区常用项(NFKC 不覆盖、且字形与规范汉字等同的, 规格列举的 8 个)
_BUILTIN = {
    0x2EE9: "黄", 0x2EE6: "鸟",  # i18n:ok 对照表
    0x2EE2: "马", 0x2ED4: "门",  # i18n:ok 对照表
    0x2ECB: "车", 0x2EDB: "风",  # i18n:ok 对照表
    0x2EDC: "飞", 0x2EDA: "页",  # i18n:ok 对照表
}

# 年鉴实际会用的字体族(Pg.font 两条回退链 + 常见系统衬线, BaseFont 匹配用)
_FAMILIES = ("Noto Serif SC", "SimSun", "SimHei", "Microsoft YaHei",
             "DengXian", "Georgia", "Segoe UI", "Noto Sans SC", "KaiTi",
             "FangSong", "STSong", "STZhongsong")

_H4 = r"<([0-9A-Fa-f]{4})>"
# beginbfrange 数组形式: <lo> <hi> [<c1> <c2> …]
_BFARR = re.compile(_H4 + r"\s*" + _H4 + r"\s*\[([^\]]*)\]")
# 非数组形式: <lo> <hi> <start>(只处理退化的 lo==hi, 其余整流跳过)
_BFRNG = re.compile(_H4 + r"\s*" + _H4 + r"\s*" + _H4)
# beginbfchar 形式: <glyph> <unicode>
_BFCHR = re.compile(_H4 + r"\s*" + _H4)
# Type0 字体字典: /BaseFont /名 … /ToUnicode N 0 R(QPdfWriter 布局实测)
_T0FONT = re.compile(rb"/BaseFont\s*/([^\s/>\]]+).{0,400}?"
                     rb"/ToUnicode\s+(\d+)\s+0\s+R", re.S)
# 流对象: 「N 0 obj <<无嵌套字典>> stream␤」(QPdfWriter 输出即此形态)
_STREAM = re.compile(rb"(\d+) 0 obj\s*(<<[^<>]*>>)\s*stream\r?\n")


def _builtin_char(cp: int) -> str:
    """内置对照表: 康熙部首 NFKC 兼容分解 + 部首补充区常用项。"""
    if cp in _BUILTIN:
        return _BUILTIN[cp]
    if 0x2F00 <= cp <= 0x2FDF:          # 康熙部首区: 兼容分解→汉字
        n = unicodedata.normalize("NFKC", chr(cp))
        if len(n) == 1 and n != chr(cp) and 0x3400 <= ord(n) <= 0x9FFF:
            return n
    return ""


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _family_of(basefont: str) -> tuple[str, bool]:
    """/BaseFont(如 NotoSerifSC-0-700) → (字体族, 是否粗体)。"""
    m = re.search(r"-(\d+)$", basefont)
    bold = bool(m and int(m.group(1)) >= 600)
    key = _norm(basefont)
    for fam in _FAMILIES:
        if _norm(fam) in key:
            return fam, bold
    return "", bold                     # 不认识的字体: 表为空 → 走内置表


def _builtin_candidates() -> set[int]:
    """需要查表的部首码位: 康熙部首全表 + 补充区常用项。"""
    return set(_BUILTIN) | set(range(0x2F00, 0x2FD6))


def _glyph_tables(basefont: str, drawn_chars, cache: dict):
    """该字体的 部首码位→替换汉字 表(按 basefont 缓存):
    优先取 drawn_chars(本文档实际画过的字)里与该部首**字形索引相同**的
    唯一汉字(QRawFont), 取不到用内置对照表。字体族识别不了或 Qt 字形
    接口不可用时返回 {}(全部走内置表)。"""
    fam, bold = _family_of(basefont)
    key = (fam, bold)
    if key in cache:
        return cache[key]
    out: dict[int, str] = {}
    cache[key] = out
    if not fam:
        return out
    try:
        from PySide6.QtGui import QFont, QRawFont
        fo = QFont(fam)
        fo.setFamilies([fam])
        fo.setPixelSize(32)
        fo.setBold(bold)
        rf = QRawFont.fromFont(fo)
        if not rf.isValid():
            return out
        gi = rf.glyphIndexesForString
        glyph_of: dict[str, int] = {}

        def g(ch: str) -> int:
            v = glyph_of.get(ch)
            if v is None:
                v = gi(ch)[0] if ch else 0
                glyph_of[ch] = v
            return v

        for cp in sorted(_builtin_candidates()):
            rg = g(chr(cp))
            if not rg:
                continue                # 该字体里没有这个部首字形
            same = {c for c in drawn_chars
                    if c and not (_RAD_LO <= ord(c) <= _RAD_HI)
                    and g(c) == rg}
            if len(same) == 1:
                out[cp] = next(iter(same))   # 文档画过的字, 唯一才采用
            else:
                out[cp] = _builtin_char(cp)  # 取不到 → 内置对照表
    except Exception:                   # 无 Qt 环境/线程受限等: 走内置表
        out.clear()
    return out


def _scan_streams(data: bytes):
    """扫描经典结构 PDF 里的流对象, 返回 (对象号, 字典字节, 体起, 体止)。"""
    out = []
    for m in _STREAM.finditer(data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        out.append((int(m.group(1)), m.group(2), start, end))
    return out


def _is_cmap_stream(dct: bytes, body: bytes) -> bool:
    """规格三前提: 以 CMap 头开始、含 begincmap、未压缩(无 /Filter)。"""
    if b"/Filter" in dct:
        return False
    head = body.lstrip()[:64]
    if not (head.startswith(b"/CIDInit") or head.startswith(b"%!PS")):
        return False
    return b"begincmap" in body


def _radical_targets(body: bytes):
    """(流体内偏移, 部首目标码位)列表; 结构不符预期(多码位条目 / 非退化
    bfrange 区间)时返回 None(整流跳过)。latin1 解码 1 字节=1 字符,
    字符偏移即字节偏移。数组形式与 bfchar 段先遮蔽, 再在剩余文本里识别
    非数组 bfrange——数组内部的连续 hex 对不是区间条目。"""
    s = body.decode("latin1")
    mask = list(s)
    out: list[tuple[int, int]] = []

    def _cover(a: int, b: int):
        for i in range(a, b):
            mask[i] = "\x00"

    # 1) bfrange 数组形式: <lo> <hi> [<c>…]
    for m in _BFARR.finditer(s):
        _cover(m.start(), m.end())
        base = m.start(3)
        for am in re.finditer(_H4, m.group(3)):
            cp = int(am.group(1), 16)
            if _RAD_LO <= cp <= _RAD_HI:
                out.append((base + am.start(1), cp))
    # 2) beginbfchar … endbfchar 段: <glyph> <unicode>(可多码位)
    for bm in re.finditer(r"beginbfchar(.*?)endbfchar", s, re.S):
        _cover(bm.start(), bm.end())
        for em in _BFCHR.finditer(bm.group(1)):
            tgt = em.group(2)
            if len(tgt) == 4:
                cp = int(tgt, 16)
                if _RAD_LO <= cp <= _RAD_HI:
                    out.append((bm.start(1) + em.start(2), cp))
    # 3) 剩余文本里的非数组 bfrange: <lo> <hi> <start>
    masked = "".join(mask)
    for m in _BFRNG.finditer(masked):
        lo, hi, st = (int(m.group(i), 16) for i in (1, 2, 3))
        if lo != hi:
            return None                 # 区间映射: 会变义, 整流跳过
        if _RAD_LO <= st <= _RAD_HI:
            out.append((m.start(3), st))
    return out


def _fix_cmap_radicals(path, drawn_chars) -> bool:
    """把 PDF 内未压缩 CMap 流里部首区的目标码位等长替换成对应汉字。
    返回是否发生了替换; 任何前置条件不满足都整体跳过并原样返回。
    drawn_chars: 文档实际画过的字符集合(YearbookDoc.drawn_chars)。"""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError:
        return False
    tu_font: dict[int, str] = {}        # ToUnicode 对象号 → BaseFont
    for bm in _T0FONT.finditer(data):
        try:
            tu_font[int(bm.group(2))] = bm.group(1).decode("latin1")
        except UnicodeDecodeError:
            continue
    tables: dict = {}                   # basefont → 部首码位→汉字 表
    writes: list[tuple[int, bytes]] = []
    changed = False
    for objnum, dct, start, end in _scan_streams(data):
        body = data[start:end]
        if not _is_cmap_stream(dct, body):
            continue
        targets = _radical_targets(body)
        if not targets:                 # None(结构不符)或空(没有部首目标)
            continue
        table = _glyph_tables(tu_font.get(objnum, ""), drawn_chars, tables)
        buf = bytearray(body)
        hit = False
        for off, cp in targets:
            new = table.get(cp) or _builtin_char(cp)
            if not new or ord(new) > 0xFFFF:
                continue                # 查不到/超 BMP: 该条不动
            enc = f"{ord(new):04X}".encode("ascii")
            old = body[off:off + 4]
            try:
                same = len(old) == 4 and int(old, 16) == cp
            except ValueError:
                same = False
            if not same:
                continue
            buf[off:off + 4] = enc      # 等长原地替换
            hit = True
        if hit and len(buf) == len(body):
            writes.append((start, bytes(buf)))
            changed = True
    if not writes:
        return changed
    try:
        with open(p, "r+b") as f:       # 等长原地写: xref 偏移不受影响
            for start, buf in writes:
                f.seek(start)
                f.write(buf)
    except OSError:
        return False                    # 写失败: .part 临时名上发生, 目标
    return changed                      # 文件不受影响; 整体按未修正处理


fix_cmap_radicals = _fix_cmap_radicals   # 公开别名(测试/工具用)
