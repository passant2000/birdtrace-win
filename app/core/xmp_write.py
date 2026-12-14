# -*- coding: utf-8 -*-
"""⑪ XMP 鸟种写回(可选, 默认关; 2026-11-19 用户拍板开发):
把人工确认的鸟种关键词+拍摄日期+版权块写入 JPEG 的 APP1/XMP 段
(dc:subject / photoshop:DateCreated / dc:rights), 供 Lightroom 等
外部软件读取。纯 stdlib 实现——不引第三方依赖(⑪红线)。

安全纪律(原图绝不动原则的⑪调和):
· 设置 xmp_writeback="1" 才写; 设置页首次启用弹"请先在副本上验证"提示
· 只处理 JPEG(SOI+APP1 结构); PNG/HEIC/RAW/视频一律跳过
· 原子写: 全量读→内存改段→<临时文件>→os.replace; 任一步失败原件不动
· 已有 XMP 段=整段替换; 没有=插在 APP0/EXIF 之后
· XMP 段上限 64KB, 超长截断(关键词列表极少超)
· 2026-12-12: Windows 实测杀毒/索引类程序短暂占用刚写出的文件, 令
  os.replace 报 PermissionError(拒绝访问)而间歇失败(400 次挂 9 次)——
  临时文件改用每次唯一的名字, 并对瞬时性占用做有上限退避重试, 详见 write_xmp
"""
from __future__ import annotations

import os
import re
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

XMP_NS_HDR = b"http://ns.adobe.com/xap/1.0/\x00"
# xmp:Rating 所在命名空间(星级写回 WP-R 2026-12-13; 读端 app.exif 同口径)
XMP_NS_XAP = "http://ns.adobe.com/xap/1.0/"
# Windows 资源管理器(WIC) XMP 分级命名空间, 与 EXIF 0x4746/0x4749 配套
XMP_NS_MS_PHOTO = "http://ns.microsoft.com/photo/1.0/"
XMP_NS_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
EXIF_HDR = b"Exif\x00\x00"
_EXIF_TAG_RATING = 0x4746
_EXIF_TAG_RATING_PCT = 0x4749
_RATING_PERCENT = {1: 1, 2: 25, 3: 50, 4: 75, 5: 99}


def build_xmp(keywords: list[str], date_created: str,
              rights: str | None = None, rating: int = 0) -> bytes:
    """构造最小可读的 XMP RDF(Adobe 常规字段, Lightroom/资源管理器兼容)。
    rating 1~5 时同时写入 xmp:Rating 与 MicrosoftPhoto:Rating(星级写回
    WP-R): 鸟种写回整段重建包时带上库里当前星级, 不把用户/外部软件写的
    星级冲掉。"""
    def _esc(s: str) -> str:
        return (s or "").replace("&", "&amp;").replace("<", "&lt;") \
            .replace(">", "&gt;")
    kws = "".join(
        f"<rdf:li>{_esc(k)}</rdf:li>" for k in (keywords or []) if k)
    r = int(rating or 0)
    parts = [
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>',
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">',
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">',
        '<rdf:Description rdf:about=""',
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"',
        ' xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"',
        f' xmlns:xmp="{XMP_NS_XAP}"',
    ]
    if 1 <= r <= 5:
        parts.append(f' xmlns:MicrosoftPhoto="{XMP_NS_MS_PHOTO}"')
    parts.append('>')
    parts.append(f'<dc:subject><rdf:Bag>{kws}</rdf:Bag></dc:subject>')
    if 1 <= r <= 5:
        parts.append(f'<xmp:Rating>{r}</xmp:Rating>')
        parts.append(
            f'<MicrosoftPhoto:Rating>{_RATING_PERCENT[r]}'
            '</MicrosoftPhoto:Rating>')
    if date_created:
        parts.append(f'<photoshop:DateCreated>{_esc(date_created)}'
                     '</photoshop:DateCreated>')
    if rights:
        parts.append(f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">'
                     f'{_esc(rights)}</rdf:li></rdf:Alt></dc:rights>')
    parts.append('</rdf:Description></rdf:RDF></x:xmpmeta>')
    parts.append('<?xpacket end="w"?>')
    return "".join(parts).encode("utf-8")


def _segments(data: bytes):
    """解析 JPEG 段: yield (marker, start, end含长度)。SOS 后是熵数据。
    按 JPEG 规范跳过标记前的 0xFF 填充字节, start 指向紧邻 marker 的 0xFF。"""
    if data[:2] != b"\xff\xd8":
        return
    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            return
        while i + 1 < n and data[i + 1] == 0xFF:
            i += 1
        if i + 1 >= n:
            return
        marker = data[i + 1]
        if marker == 0x00:
            return
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:   # SOS: 后面是压缩数据, 停
            yield (marker, i, n)
            return
        if i + 4 > n:
            return
        seg_len = (data[i + 2] << 8) | data[i + 3]
        if seg_len < 2 or i + 2 + seg_len > n:
            return
        yield (marker, i, i + 2 + seg_len)
        i += 2 + seg_len


def read_xmp(path: str | Path) -> str | None:
    """读 JPEG 内现有 XMP 文本(无=None)。非 JPEG 返回 None。"""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    for marker, _s, e in _segments(data):
        if marker != 0xE1:   # APP1
            continue
        seg = data[_s + 4:e]
        if seg.startswith(XMP_NS_HDR):
            return seg[len(XMP_NS_HDR):].decode("utf-8", "replace")
    return None


def read_xmp_head(path: str | Path, limit: int = 1 << 20) -> str | None:
    """只读文件头部(默认 1MB)找 APP1 XMP 段(2026-12-13, 供星级等只读
    元数据的场景): 元数据段全在 SOS 之前且通常紧跟 SOI——为读几百字节
    XMP 把几十 MB 的整张照片读进内存, 在机械盘/网络盘上又慢又白占内存。
    规则:
    · 头部里有完整的标准头 APP1 XMP 段 → 返回其文本;
    · 头部已走到 SOS(说明全部元数据段都在头部内)且没有 XMP → None,
      绝不再读剩余部分;
    · 头部装不下前面的段(段跨过 limit 边界, 如超大的 ICC 档案/17 个
      最大长度 APP2) → 退回 read_xmp(path) 整文件读, 结果一致。
    解析逻辑与 read_xmp/_segments 同源; read_xmp 本身未改(XMP 写回链路
    在用)。"""
    try:
        with open(path, "rb") as f:
            data = f.read(limit)
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            return None
        while i + 1 < n and data[i + 1] == 0xFF:
            i += 1
        if i + 1 >= n:
            break
        marker = data[i + 1]
        if marker == 0x00:
            return None
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:   # SOS: 元数据段已全部在头部, 没有就是没有
            return None
        if i + 4 > n:
            break
        seg_len = (data[i + 2] << 8) | data[i + 3]
        if seg_len < 2:
            return None
        end = i + 2 + seg_len
        if end > n:
            if n < limit:           # 整文件已在内存: 长度字段越界=损坏,
                return None         # read_xmp 扫同一段也找不到 XMP
            return read_xmp(path)   # 文件更长: 段跨过头部边界, 退回整读
        if marker == 0xE1 and data[i + 4:i + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            # 与 read_xmp 同口径: 去掉 29 字节命名空间头, 只返回文本
            return data[i + 4 + len(XMP_NS_HDR):end].decode("utf-8", "replace")
        i = end
    # 头部耗尽仍未见 SOS/XMP: 整文件≤limit 时已看全, 与 read_xmp 同答;
    # len==limit 且文件更长时头部之后可能还有段 → 退回整文件读
    if n == limit:
        return read_xmp(path)
    return None


# 瞬时性占用=杀毒/搜索索引/文档防护类程序短暂打开刚写出的文件做扫描:
# Windows 报 PermissionError, 对应 winerror 5(拒绝访问)/32(共享冲突)。
_TRANSIENT_WINERRORS = (5, 32)
# 8 次尝试, 7 次退避共约 1.62 秒——扫描器占用通常毫秒级, 1.6 秒足够宽裕。
_RETRY_DELAYS = (0.02, 0.04, 0.08, 0.16, 0.32, 0.5, 0.5)


def _is_transient(exc: OSError) -> bool:
    """只把 Windows 瞬时性 PermissionError(winerror 5/32)当可重试;
    其余 OSError(磁盘满/文件不存在等)一律立即失败, 不让人白等。"""
    return (isinstance(exc, PermissionError)
            and getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS)


def _retry_transient(op):
    """执行 op, 遇瞬时性 PermissionError 按退避表重试, 上限 8 次。"""
    last: OSError | None = None
    for attempt in range(len(_RETRY_DELAYS) + 1):
        try:
            return op()
        except OSError as exc:
            if not _is_transient(exc):
                raise
            last = exc
            if attempt < len(_RETRY_DELAYS):
                time.sleep(_RETRY_DELAYS[attempt])
    raise last


def _remove_quietly(tmp: Path | None) -> None:
    """最终失败后尽力删除临时文件(删除本身也可能被占用, 容忍重试两次)。"""
    if tmp is None:
        return
    for i in range(3):
        try:
            tmp.unlink(missing_ok=True)
            return
        except OSError:
            if i < 2:
                time.sleep(0.02)


def _is_exif_seg(data: bytes, marker: int, s: int) -> bool:
    return marker == 0xE1 and data[s + 4:s + 4 + len(EXIF_HDR)] == EXIF_HDR


def _is_xmp_seg(data: bytes, marker: int, s: int) -> bool:
    return marker == 0xE1 and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR


def _make_app1(payload: bytes) -> bytes:
    return b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload


def _rebuild_jpeg(data: bytes, exif_action: bytes | None = None,
                  xmp_action: bytes | None = None) -> bytes | None:
    """无损重建 JPEG 的 APP1(EXIF/XMP) 段, 其余段与 SOS..EOI 熵数据逐字节不变。

    exif_action:
      · None → 保留原 EXIF 段不动
      · b""  → 移除已有 EXIF APP1 段(仅当清星后 IFD0 为空且无 IFD1 时)
      · bytes(非空, 以 EXIF_HDR 开头) → 替换已有或新建在 SOI/APP0 之后
    xmp_action:
      · None → 保留原 XMP 段不动
      · bytes → 替换已有或新建在 APP0/EXIF 之后
    """
    if data[:2] != b"\xff\xd8":
        return None
    if exif_action and len(exif_action) > 65533:
        return None
    if xmp_action is not None and len(xmp_action) > 65500:
        return None
    segs = list(_segments(data))
    if not segs or segs[-1][0] != 0xDA:
        return None
    has_exif = any(_is_exif_seg(data, m, s) for m, s, _e in segs)
    has_xmp = any(_is_xmp_seg(data, m, s) for m, s, _e in segs)
    new_exif_seg = _make_app1(exif_action) if exif_action else b""
    new_xmp_seg = (_make_app1(XMP_NS_HDR + xmp_action)
                   if xmp_action is not None else b"")
    exif_done = (exif_action is None)
    xmp_done = (xmp_action is None)
    out = bytearray(data[:2])
    for marker, s, e in segs:
        is_exif = _is_exif_seg(data, marker, s)
        is_xmp = _is_xmp_seg(data, marker, s)
        # 新建 EXIF: 插在所有前导 APP0(JFIF) 之后
        if not exif_done and not has_exif and marker != 0xE0:
            out += new_exif_seg
            exif_done = True
        # 新建 XMP: 插在 APP0 与 EXIF 之后、其余段之前
        if not xmp_done and not has_xmp and marker != 0xE0 and not is_exif:
            out += new_xmp_seg
            xmp_done = True
        if marker == 0xDA:
            if not exif_done:
                out += new_exif_seg
                exif_done = True
            if not xmp_done:
                out += new_xmp_seg
                xmp_done = True
            out += data[s:]
            break
        if is_exif and not exif_done:
            out += new_exif_seg
            exif_done = True
            continue
        if is_xmp and not xmp_done:
            out += new_xmp_seg
            xmp_done = True
            continue
        out += data[s:e]
    if not exif_done or not xmp_done:
        return None
    return bytes(out)


def _atomic_write(fp: Path, content: bytes) -> bool:
    """同卷唯一临时文件 + 瞬时占用退避重试 + os.replace 原子落盘。
    任一步最终失败都尽力清理临时文件, 原件保持逐字节不变。"""
    tmp: Path | None = None
    try:
        def _make_tmp() -> Path:
            fd, name = tempfile.mkstemp(dir=str(fp.parent),
                                        prefix=fp.name + ".",
                                        suffix=".birdtrace-xmp-tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(content)
            except BaseException:
                try:                    # fdopen 本身失败时兜底, 防句柄泄漏
                    os.close(fd)
                except OSError:
                    pass
                # 2026-12-12 补漏: 文件已建出之后的任何失败(含重试前的
                # 失败)都要先删掉刚建的空/半截临时文件再抛——否则不可重试
                # 错误(磁盘满)或瞬时占用走重试时, 它会永远留在用户的照片
                # 文件夹里(旧固定名实现本会清理)。
                _remove_quietly(Path(name))
                raise
            return Path(name)
        tmp = _retry_transient(_make_tmp)
        _retry_transient(lambda: os.replace(tmp, fp))   # 同卷原子替换
    except OSError:
        _remove_quietly(tmp)
        return False
    return True


def write_xmp(path: str | Path, xmp_bytes: bytes) -> bool:
    """把 XMP 写进 JPEG APP1 段(替换已有/新建)。失败返回 False, 原件不动。

    2026-12-12 Windows 间歇失败修复: 杀毒/索引类程序会短暂打开刚写出的
    临时文件做扫描, 期间 os.replace 抛 PermissionError(5 拒绝访问), 实测
    400 次连续写回挂 9 次。对策: ①临时文件用 tempfile.mkstemp 取每次唯一
    的名字(同目录保证同卷原子替换), 避免上次失败残留的同名临时文件仍被
    扫描器占用导致再次写不进去; ②建/写临时文件与 os.replace 两步都对
    瞬时性 PermissionError(5/32)做有上限退避重试(共 8 次约 1.6 秒),
    其它 OSError 立即失败; ③最终失败时尽力删除临时文件, 原件保持逐字节
    不变。"""
    fp = Path(path)
    try:
        data = fp.read_bytes()
    except OSError:
        return False
    out = _rebuild_jpeg(data, xmp_action=xmp_bytes)
    if out is None:
        return False
    return _atomic_write(fp, out)


# ---------- 星级写回(WP-R 2026-12-13, 与 app.exif.read_rating 读端互逆) ----------
# 同时写回 XMP(xmp:Rating + MicrosoftPhoto:Rating) 与 EXIF IFD0(0x4746 + 0x4749),
# 兼顾 Lightroom / Windows 资源管理器(WIC) / app.exif 读取; 全程只动 APP1 段,
# 单次原子落盘, 像素与其余段逐字节不变。

_XMLNS_RE = re.compile(
    r'''(?<![\w.-])xmlns:([\w.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')'''
)


def _xmlns_map(text: str) -> dict[str, str]:
    """解析一段 XML 标签文本里的 xmlns:prefix='...'/"..." 声明。"""
    out: dict[str, str] = {}
    for m in _XMLNS_RE.finditer(text):
        uri = m.group(2) if m.group(2) is not None else m.group(3)
        out[m.group(1)] = uri
    return out


def _prefixes_for_ns(xmp: str, ns_uri: str,
                     defaults: tuple[str, ...]) -> list[str]:
    """XMP 包里映射到 ns_uri 的所有前缀(支持单/双引号声明) + 兜底前缀。"""
    out: list[str] = []
    for m in _XMLNS_RE.finditer(xmp):
        uri = m.group(2) if m.group(2) is not None else m.group(3)
        if uri == ns_uri and m.group(1) not in out:
            out.append(m.group(1))
    for d in defaults:
        if d not in out:
            out.append(d)
    return out


def _strip_rating_tags(xmp: str, prefixes: list[str]) -> str:
    """移除指定前缀集合下的所有 :Rating 元素、自闭合元素及标签内属性
    (不碰 xmp:RatingPercent, 不碰标签外正文/注释/PI)。"""
    alt = "|".join(re.escape(p) for p in prefixes)
    out = re.sub(
        r'''<(%s):Rating(?:\s+(?:[^>"']|"[^"]*"|'[^']*')*)?>[^<]*</\1:Rating\s*>'''
        % alt,
        "",
        xmp,
    )
    out = re.sub(
        r'''<(%s):Rating(?:\s+(?:[^>"']|"[^"]*"|'[^']*')*)?/>''' % alt,
        "",
        out,
    )
    attr_re = re.compile(
        r'''\s+(?:%s):Rating\s*=\s*(?:"[^"]*"|'[^']*')''' % alt
    )
    out = re.sub(
        r'''<(?![?!/])(?:[^>"']|"[^"]*"|'[^']*')+>''',
        lambda m: attr_re.sub("", m.group(0)),
        out,
    )
    return out


def _find_top_descriptions(xmp: str, rdf_pf: str = "rdf"
                           ) -> list[tuple[int, int, int | None, int | None]]:
    """找出顶层 <rdf:Description> 的起止位置(跳过注释与嵌套 Description):
    · 开闭形式: (open_start, open_end, close_start, close_end)
    · 自闭合形式: (open_start, open_end, None, None)"""
    esc = re.escape(rdf_pf)
    tok_re = re.compile(
        r'''<!--.*?-->'''
        r'''|<%s:Description(?=\s|/?>)(?:[^>"']|"[^"]*"|'[^']*')*>'''
        r'''|</%s:Description\s*>''' % (esc, esc),
        re.DOTALL,
    )
    result: list[tuple[int, int, int | None, int | None]] = []
    depth = 0
    top_open: tuple[int, int] | None = None
    for m in tok_re.finditer(xmp):
        tok = m.group(0)
        if tok.startswith("<!--"):
            continue
        if tok.startswith("</"):
            if depth > 0:
                depth -= 1
                if depth == 0 and top_open is not None:
                    result.append((top_open[0], top_open[1],
                                   m.start(), m.end()))
                    top_open = None
        elif tok.endswith("/>"):
            if depth == 0:
                result.append((m.start(), m.end(), None, None))
        else:
            if depth == 0:
                top_open = (m.start(), m.end())
            depth += 1
    return result


def _open_tag_before(xmp: str, tag_name: str, limit_pos: int) -> str:
    m = re.search(
        r'''<%s(?=\s|/?>)(?:[^>"']|"[^"]*"|'[^']*')*>''' % re.escape(tag_name),
        xmp[:limit_pos],
        re.DOTALL,
    )
    return m.group(0) if m else ""


def _validate_xmp_xml(xmp: str) -> bool:
    """用 ElementTree 校验内层 <x:xmpmeta> 或 <rdf:RDF> 为合法 XML。"""
    for open_pat, close_pat in (
        (r"<x:xmpmeta\b", r"</x:xmpmeta\s*>"),
        (r"<rdf:RDF\b", r"</rdf:RDF\s*>"),
    ):
        m1 = re.search(open_pat, xmp)
        if not m1:
            continue
        m2 = None
        for m2 in re.finditer(close_pat, xmp):
            pass
        if m2 and m2.start() > m1.start():
            try:
                ET.fromstring(xmp[m1.start():m2.end()])
                return True
            except ET.ParseError:
                return False
    return False


def _patch_rating_xmp(xmp: str, rating: int) -> str | None:
    """只改 XMP 包文本里的 xmp:Rating 与 MicrosoftPhoto:Rating, 其余保留。

    · 识别 xmp:/xap:/自定义 xap 前缀 及 MicrosoftPhoto: 下的元素、自闭合元素
      和单/双引号属性, 同时支持单/双引号 xmlns 声明;
    · rating==0: 全部移除(不碰 xmp:RatingPercent), 若本来无星级则原样返回;
    · rating 1~5: 先清掉所有旧星级, 再把 <xmp:Rating> 与
      <MicrosoftPhoto:Rating> 写入合法顶层 <rdf:Description>(若仅有自闭合
      <rdf:Description .../> 则干净展开; 若存在多个 Description 则精准匹配
      目标开标签补充缺失的 xmlns, 绝不破坏前置自闭合标签);
    · 写前用 ElementTree 校验内层 XML, 校验不过返回 None 拒写。"""
    xap_pfs = _prefixes_for_ns(xmp, XMP_NS_XAP, ("xmp", "xap"))
    ms_pfs = _prefixes_for_ns(xmp, XMP_NS_MS_PHOTO, ("MicrosoftPhoto",))
    all_pfs = list(dict.fromkeys(xap_pfs + ms_pfs))
    out = _strip_rating_tags(xmp, all_pfs)

    if rating <= 0:
        if out == xmp:
            return xmp
        return out if _validate_xmp_xml(out) else None

    if rating not in _RATING_PERCENT:
        return None

    rdf_pfs = _prefixes_for_ns(out, XMP_NS_RDF, ("rdf",))
    rdf_pf = rdf_pfs[0]
    descs = _find_top_descriptions(out, rdf_pf)
    if not descs and rdf_pf != "rdf":
        rdf_pf = "rdf"
        descs = _find_top_descriptions(out, rdf_pf)
    if not descs:
        return None

    # 优先选顶层开闭 <rdf:Description>(精准匹配其自身开标签);
    # 仅有自闭合 <rdf:Description .../> 时干净展开第一个
    target = next((d for d in descs if d[2] is not None), descs[0])
    os_, oe, cs, _ce = target
    open_tag = out[os_:oe]

    in_scope: dict[str, str] = {}
    for snippet in (_open_tag_before(out, "x:xmpmeta", os_),
                    _open_tag_before(out, f"{rdf_pf}:RDF", os_),
                    open_tag):
        in_scope.update(_xmlns_map(snippet))

    ns_to_add: list[tuple[str, str]] = []
    if in_scope.get("xmp") == XMP_NS_XAP:
        xmp_pf = "xmp"
    elif "xmp" not in in_scope:
        xmp_pf = "xmp"
        ns_to_add.append(("xmp", XMP_NS_XAP))
    else:
        xmp_pf = next((p for p, u in in_scope.items() if u == XMP_NS_XAP),
                      None)
        if xmp_pf is None:
            xmp_pf = "xmp1"
            ns_to_add.append((xmp_pf, XMP_NS_XAP))

    if in_scope.get("MicrosoftPhoto") == XMP_NS_MS_PHOTO:
        ms_pf = "MicrosoftPhoto"
    elif "MicrosoftPhoto" not in in_scope:
        ms_pf = "MicrosoftPhoto"
        ns_to_add.append(("MicrosoftPhoto", XMP_NS_MS_PHOTO))
    else:
        ms_pf = next((p for p, u in in_scope.items() if u == XMP_NS_MS_PHOTO),
                     None)
        if ms_pf is None:
            ms_pf = "msphoto"
            ns_to_add.append((ms_pf, XMP_NS_MS_PHOTO))

    add_ns = "".join(f' xmlns:{pf}="{uri}"' for pf, uri in ns_to_add)
    pct = _RATING_PERCENT[rating]
    elem_xml = (f"<{xmp_pf}:Rating>{rating}</{xmp_pf}:Rating>"
                f"<{ms_pf}:Rating>{pct}</{ms_pf}:Rating>")
    if cs is None:
        new_open = open_tag[:-2].rstrip() + add_ns + ">"
        result = (out[:os_] + new_open + elem_xml
                  + f"</{rdf_pf}:Description>" + out[oe:])
    else:
        new_open = (open_tag[:-1].rstrip() + add_ns + ">"
                    if add_ns else open_tag)
        result = out[:os_] + new_open + out[oe:cs] + elem_xml + out[cs:]

    if not _validate_xmp_xml(result):
        return None
    return result


def _build_minimal_exif_rating(rating: int) -> bytes:
    """构造最小合法小端 EXIF APP1 载荷(仅含 IFD0 的 0x4746 与 0x4749)。"""
    pct = _RATING_PERCENT[rating]
    hdr = b"II" + struct.pack("<HI", 42, 8)
    e1 = struct.pack("<HHIHH", _EXIF_TAG_RATING, 3, 1, rating, 0)
    e2 = struct.pack("<HHIHH", _EXIF_TAG_RATING_PCT, 3, 1, pct, 0)
    ifd = struct.pack("<H", 2) + e1 + e2 + struct.pack("<I", 0)
    return EXIF_HDR + hdr + ifd


def _patch_exif_rating(exif_payload: bytes, rating: int) -> bytes | None:
    """无损修补 EXIF APP1 内的 IFD0 0x4746(Rating) 与 0x4749(RatingPercent)。

    绝不移动已有字节以保住所有 TIFF 相对偏移(ExifIFD/GPS/MakerNote/缩略图):
    · Case A: 两标签均已存在且 rating>0 → 就地覆盖 4 字节内联 SHORT 值;
    · Case B1: IFD0 已位于 TIFF 末尾 → 原位重写 IFD0(反复改星不增长体积);
    · Case B2: IFD0 位于中前部 → 把按 tag 升序重建的 IFD0 追加到 TIFF 末尾
      (2 字节对齐)并仅改写 TIFF[4:8] 的 ifd0_offset;
    · rating==0 且移除后 IFD0 为空且无 IFD1 → 返回 b"" 提示整段移除;
    · EXIF 损坏或修补后超过 APP1 65533 字节上限 → 返回 None(回退纯 XMP)。"""
    if not exif_payload.startswith(EXIF_HDR):
        return None
    tiff = exif_payload[len(EXIF_HDR):]
    if len(tiff) < 8:
        return None
    bo = tiff[:2]
    if bo == b"II":
        endian = "<"
    elif bo == b"MM":
        endian = ">"
    else:
        return None
    magic, ifd0_off = struct.unpack(endian + "HI", tiff[2:8])
    if magic != 42 or ifd0_off < 8 or ifd0_off + 2 > len(tiff):
        return None
    count = struct.unpack(endian + "H", tiff[ifd0_off:ifd0_off + 2])[0]
    entries_end = ifd0_off + 2 + count * 12
    if entries_end > len(tiff):
        return None
    if entries_end + 4 <= len(tiff):
        next_ifd = struct.unpack(endian + "I",
                                 tiff[entries_end:entries_end + 4])[0]
        ifd0_end = entries_end + 4
    else:
        next_ifd = 0
        ifd0_end = entries_end

    entries: list[tuple[int, int, int, int, bytes]] = []
    pos = ifd0_off + 2
    for _ in range(count):
        tag, typ, cnt = struct.unpack(endian + "HHI", tiff[pos:pos + 8])
        entries.append((pos, tag, typ, cnt, tiff[pos + 8:pos + 12]))
        pos += 12

    rating_entries = [e for e in entries if e[1] == _EXIF_TAG_RATING]
    pct_entries = [e for e in entries if e[1] == _EXIF_TAG_RATING_PCT]

    if rating <= 0:
        if not rating_entries and not pct_entries:
            return exif_payload
        kept = [(tag, tiff[p:p + 12]) for p, tag, _t, _c, _v in entries
                if tag not in (_EXIF_TAG_RATING, _EXIF_TAG_RATING_PCT)]
        if not kept and next_ifd == 0:
            return b""
    else:
        if rating not in _RATING_PERCENT:
            return None
        pct = _RATING_PERCENT[rating]
        want_r = struct.pack(endian + "HH", rating, 0)
        want_p = struct.pack(endian + "HH", pct, 0)
        if (len(rating_entries) == 1 and len(pct_entries) == 1
                and rating_entries[0][2] == 3 and rating_entries[0][3] == 1
                and rating_entries[0][4] == want_r
                and pct_entries[0][2] == 3 and pct_entries[0][3] == 1
                and pct_entries[0][4] == want_p):
            return exif_payload
        if len(rating_entries) == 1 and len(pct_entries) == 1:
            buf = bytearray(tiff)
            rp = rating_entries[0][0]
            pp = pct_entries[0][0]
            buf[rp + 2:rp + 12] = struct.pack(endian + "HI", 3, 1) + want_r
            buf[pp + 2:pp + 12] = struct.pack(endian + "HI", 3, 1) + want_p
            return EXIF_HDR + bytes(buf)
        kept = [(tag, tiff[p:p + 12]) for p, tag, _t, _c, _v in entries
                if tag not in (_EXIF_TAG_RATING, _EXIF_TAG_RATING_PCT)]
        kept.append((_EXIF_TAG_RATING,
                     struct.pack(endian + "HHI", _EXIF_TAG_RATING, 3, 1)
                     + want_r))
        kept.append((_EXIF_TAG_RATING_PCT,
                     struct.pack(endian + "HHI", _EXIF_TAG_RATING_PCT, 3, 1)
                     + want_p))

    kept.sort(key=lambda item: item[0])
    new_ifd = (struct.pack(endian + "H", len(kept))
               + b"".join(raw for _tag, raw in kept)
               + struct.pack(endian + "I", next_ifd))

    if ifd0_end == len(tiff):
        new_tiff = tiff[:ifd0_off] + new_ifd
    else:
        buf = bytearray(tiff)
        if len(buf) & 1:
            buf.append(0)
        new_off = len(buf)
        buf += new_ifd
        buf[4:8] = struct.pack(endian + "I", new_off)
        new_tiff = bytes(buf)

    out = EXIF_HDR + new_tiff
    if len(out) > 65533:
        return None
    return out


def write_rating(path: str | Path, rating: int) -> bool:
    """把星级同时写进 JPEG 的 XMP(xmp:Rating + MicrosoftPhoto:Rating) 与
    EXIF IFD0(0x4746 + 0x4749), 0=移除星级。失败返回 False, 原件不动。

    · 只处理已存在的 .jpg/.jpeg, 非JPEG/路径不存在/星级越界→False;
    · EXIF 与 XMP 两处段更新合并为单次原子落盘, 像素与其余段逐字节不变;
    · 无变化(已是目标星级/无星级文件写0)→True 且不动文件(mtime 不变);
    · EXIF 段损坏或接近 64KB 上限时静默回退纯 XMP 写回, 不导致整体失败。"""
    if rating not in (0, 1, 2, 3, 4, 5):
        return False
    fp = Path(path)
    if not fp.is_file() or fp.suffix.lower() not in (".jpg", ".jpeg"):
        return False
    try:
        data = fp.read_bytes()
    except OSError:
        return False
    if data[:2] != b"\xff\xd8":
        return False

    cur_exif: bytes | None = None
    cur_xmp: str | None = None
    for marker, s, e in _segments(data):
        if cur_exif is None and _is_exif_seg(data, marker, s):
            cur_exif = data[s + 4:e]
        elif cur_xmp is None and _is_xmp_seg(data, marker, s):
            cur_xmp = data[s + 4 + len(XMP_NS_HDR):e].decode("utf-8", "replace")

    exif_action: bytes | None = None
    if cur_exif is None:
        if rating > 0:
            exif_action = _build_minimal_exif_rating(rating)
    else:
        patched_exif = _patch_exif_rating(cur_exif, rating)
        if patched_exif is not None and patched_exif != cur_exif:
            exif_action = patched_exif

    xmp_action: bytes | None = None
    if cur_xmp is None:
        if rating > 0:
            xmp_action = build_xmp([], "", None, rating)
    else:
        new_xmp = _patch_rating_xmp(cur_xmp, rating)
        if new_xmp is None:
            return False
        if new_xmp != cur_xmp:
            enc = new_xmp.encode("utf-8")
            if len(enc) > 65500:
                return False
            xmp_action = enc

    if exif_action is None and xmp_action is None:
        return True

    out = _rebuild_jpeg(data, exif_action=exif_action, xmp_action=xmp_action)
    if out is None:
        return False
    return _atomic_write(fp, out)


def maybe_write_for_photo(lib, photo_id: int) -> bool:
    """按设置执行的照片级写回入口(人工确认/改判钩子调用):
    xmp_writeback 关闭→False; 非JPEG/无生效鸟种→False;
    写关键词=[中文名,英文名,学名], 日期, 版权声明(⑰单源);
    2026-12-13(WP-R)起带库里当前星级——整段重建包不再冲掉原星级。"""
    if lib.get_setting("xmp_writeback", "0") != "1":
        return False
    r = lib.conn.execute(
        "SELECT p.path, p.rating, v.eff_code, "
        "COALESCE(e.dt_original, p.added_at) ts "
        "FROM photos p LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
        "LEFT JOIN exif e ON e.photo_id=p.id WHERE p.id=?",
        (photo_id,)).fetchone()
    if not r or not r["path"] or not r["eff_code"]:
        return False
    path = Path(r["path"])
    if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg"):
        return False
    sp = lib.species_info(r["eff_code"])
    kws = []
    if sp:   # species_info 返回 sqlite3.Row
        sp = dict(sp)
        kws = [x for x in (sp.get("cn"), sp.get("en"), sp.get("sci")) if x]
    cp = lib.effective_copyright(photo_id)
    rights = cp.get("copyright_notice") or None
    return write_xmp(path, build_xmp(kws, (r["ts"] or "")[:19].replace(
        " ", "T")[:10], rights, rating=r["rating"] or 0))
