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
import tempfile
import time
from pathlib import Path

XMP_NS_HDR = b"http://ns.adobe.com/xap/1.0/\x00"
# xmp:Rating 所在命名空间(星级写回 WP-R 2026-12-13; 读端 app.exif 同口径)
XMP_NS_XAP = "http://ns.adobe.com/xap/1.0/"


def build_xmp(keywords: list[str], date_created: str,
              rights: str | None = None, rating: int = 0) -> bytes:
    """构造最小可读的 XMP RDF(Adobe 常规字段, Lightroom 兼容)。
    rating 1~5 时写入 xmp:Rating(星级写回 WP-R): 鸟种写回整段重建包时
    带上库里当前星级, 不把用户/外部软件写的星级冲掉。"""
    def _esc(s: str) -> str:
        return (s or "").replace("&", "&amp;").replace("<", "&lt;") \
            .replace(">", "&gt;")
    kws = "".join(
        f"<rdf:li>{_esc(k)}</rdf:li>" for k in (keywords or []) if k)
    parts = [
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>',
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">',
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">',
        '<rdf:Description rdf:about=""',
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"',
        ' xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"',
        f' xmlns:xmp="{XMP_NS_XAP}">',
        f'<dc:subject><rdf:Bag>{kws}</rdf:Bag></dc:subject>',
    ]
    if 1 <= int(rating or 0) <= 5:
        parts.append(f'<xmp:Rating>{int(rating)}</xmp:Rating>')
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
    """解析 JPEG 段: yield (marker, start, end含长度)。SOS 后是熵数据。"""
    if data[:2] != b"\xff\xd8":
        return
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return
        marker = data[i + 1]
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:   # SOS: 后面是压缩数据, 停
            yield (marker, i, len(data))
            return
        seg_len = (data[i + 2] << 8) | data[i + 3]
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
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:   # SOS: 元数据段已全部在头部, 没有就是没有
            return None
        seg_len = (data[i + 2] << 8) | data[i + 3]
        end = i + 2 + seg_len
        if end > len(data):
            if len(data) < limit:   # 整文件已在内存: 长度字段越界=损坏,
                return None         # read_xmp 扫同一段也找不到 XMP
            return read_xmp(path)   # 文件更长: 段跨过头部边界, 退回整读
        if marker == 0xE1 and data[i + 4:i + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            # 与 read_xmp 同口径: 去掉 29 字节命名空间头, 只返回文本
            return data[i + 4 + len(XMP_NS_HDR):end].decode("utf-8", "replace")
        i = end
    # 头部耗尽仍未见 SOS/XMP: 整文件≤limit 时已看全, 与 read_xmp 同答;
    # len==limit 且文件更长时头部之后可能还有段 → 退回整文件读
    if len(data) == limit:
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
    if data[:2] != b"\xff\xd8" or len(xmp_bytes) > 65500:
        return False
    new_seg = b"\xff\xe1" + ((len(xmp_bytes) + len(XMP_NS_HDR) + 2)
                             .to_bytes(2, "big")) + XMP_NS_HDR + xmp_bytes
    # 是否已有 XMP 段(2026-12-13 星级写回改造时发现并修复): 已有时只能
    # 走整段替换, 绝不能再触发下面"插在 APP0/EXIF 之后"的新建路径——
    # 否则 EXIF APP1 在前、XMP APP1 在后的常规文件(camera/Lightroom)
    # 会被写成两份一模一样的 XMP 段。
    has_xmp = any(marker == 0xE1
                  and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR
                  for marker, s, _e in _segments(data))
    out = bytearray(data[:2])
    inserted = False
    for marker, s, e in _segments(data):
        seg_len = e - s
        if marker == 0xDA:
            if not inserted:
                out += new_seg
                inserted = True
            out += data[s:]
            break
        if marker == 0xE1 and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            out += new_seg          # 替换已有 XMP 段
            inserted = True
            continue
        out += data[s:e]
        # 插入位置: APP0(JFIF) 与 EXIF(APP1) 之后、其余段之前
        if marker in (0xE0, 0xE1) and not inserted and not has_xmp:
            nxt = out[-1]
            # 只有当下一段不再是同优先级头段时, 立即插入
            if marker == 0xE0 and data[e:e + 2] == b"\xff\xe1":
                continue            # 后面还有 EXIF, 等它写完再插
            out += new_seg
            inserted = True
    if not inserted:
        # 全是无头段(罕见): 插在 SOI 之后
        return False
    tmp: Path | None = None
    try:
        def _make_tmp() -> Path:
            fd, name = tempfile.mkstemp(dir=str(fp.parent),
                                        prefix=fp.name + ".",
                                        suffix=".birdtrace-xmp-tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(bytes(out))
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


# ---------- 星级写回(WP-R 2026-12-13, 与 app.exif.read_rating 读端互逆) ----------
# 只改既有 XMP 包里的 xmp:Rating 一项, 其余字节原样保留; 没有 XMP 段
# 就造一个只含星级的最小包。落盘复用 write_xmp 的原子写/瞬时占用重试
# /失败清临时文件/原件不动纪律。

def _xap_prefixes(xmp: str) -> list[str]:
    """XMP 包里映射到 xap/1.0 命名空间的前缀(标准 xmp: 兜底排最前,
    与 app.exif._xmp_prefixes 同口径)——Rating 字段的实际前缀随文件走。"""
    out = ["xmp"]
    for m in re.finditer(r'xmlns:([\w.-]+)\s*=\s*"([^"]*)"', xmp):
        if m.group(2) == XMP_NS_XAP and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _patch_rating_xmp(xmp: str, rating: int) -> str | None:
    """只改 XMP 包文本里的 xmp:Rating 项, 其余字符原样返回。

    形式随文件走: 已有元素形式 <xmp:Rating>N</xmp:Rating>(含 open 标签
    带属性/自闭合写法)就地改值或移除, 已有属性形式 xmp:Rating="N" 就地
    改值或移除; 同包两种形式并存(极少数双写文件)时全部一起改/删, 不留
    互相矛盾的旧值; rating==0 只做移除; 两种都没有且 rating>0 时以元素
    形式插在第一个 </rdf:Description> 前(包内未声明 xmp 命名空间时补
    声明); 包里认不出 rdf:Description(残缺XMP)→None, 调用方拒写原件
    不动。自定义前缀(如 foo: 映射到 xap/1.0)与读端同口径照认。"""
    alt = "|".join(re.escape(p) for p in _xap_prefixes(xmp))
    n = {"c": 0}   # 命中的 Rating 项个数(sub 逐个处理, 不重不漏)

    def _repl_elem(m):
        n["c"] += 1
        return (f"<{m.group(1)}:Rating{m.group(2) or ''}>{rating}"
                f"</{m.group(1)}:Rating>")

    def _rm(m):
        n["c"] += 1
        return ""

    # 元素形式(普通 <xmp:Rating>4</xmp:Rating>, open 标签可带属性)
    out = re.sub(r"<(%s):Rating(\s[^>]*)?>([^<]*)</\1:Rating\s*>" % alt,
                 _rm if rating <= 0 else _repl_elem, xmp)
    # 自闭合写法 <xmp:Rating/>: rating>0 时补成元素形式, =0 时移除
    out = re.sub(r"<(%s):Rating(\s[^>]*)?/>" % alt,
                 _rm if rating <= 0 else _repl_elem, out)
    # 属性形式 xmp:Rating="4"(连前导一个空白一起处理, 移除时不留双空隙)
    def _repl_attr(m):
        n["c"] += 1
        return f' {m.group(1)}:Rating="{rating}"'

    out = re.sub(r"\s(%s):Rating\s*=\s*(\"[^\"]*\"|'[^']*')" % alt,
                 _rm if rating <= 0 else _repl_attr, out)
    if n["c"]:
        return out
    if rating <= 0:
        return xmp            # 本来就没有星级: 无事可做
    close = out.find("</rdf:Description>")
    if close < 0:
        return None
    ps = _xap_prefixes(xmp)
    pf = next((p for p in ps[1:]
               if f'xmlns:{p}="{XMP_NS_XAP}"' in xmp), None)
    if pf is None:
        pf = "xmp"
        if 'xmlns:xmp="' not in xmp:
            # 命名空间未声明: 补进插入目标 <rdf:Description> 的开标签,
            # 保证插完仍是合法 XML(仍然只动 XMP 包内字节)
            dm = re.search(r"<rdf:Description\b[^>]*>", out[:close])
            if not dm:
                return None
            out = (out[:dm.end() - 1] + f' xmlns:xmp="{XMP_NS_XAP}"'
                   + out[dm.end() - 1:])
            close = out.find("</rdf:Description>")
    return out[:close] + f"<{pf}:Rating>{rating}</{pf}:Rating>" + out[close:]


def write_rating(path: str | Path, rating: int) -> bool:
    """把星级写进 JPEG 的 XMP xmp:Rating(WP-R 星级写回; Lightroom/
    资源管理器可见), 0=移除星级。失败返回 False, 原件逐字节不动。

    · 只处理已存在的 .jpg/.jpeg, 非JPEG/路径不存在/星级越界→False;
    · 已有 XMP 段→只改包内 xmp:Rating(_patch_rating_xmp), 经 write_xmp
      原位替换该段: 像素与其余段逐字节不变, 两种书写形式都认, 形式随
      文件原有的那种走;
    · 没有 XMP 段→build_xmp 造只含星级的最小包写入(走 write_xmp 落盘);
    · 无变化(已是目标星级/移除本就不存在的项)→True 且不动文件,
      避免无谓的重写(保持 mtime 不变)。"""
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
    cur = None
    for marker, s, e in _segments(data):
        if marker == 0xE1 and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            cur = data[s + 4 + len(XMP_NS_HDR):e].decode("utf-8", "replace")
            break
    if cur is None:
        return write_xmp(fp, build_xmp([], "", None, rating))
    new = _patch_rating_xmp(cur, rating)
    if new is None:
        return False
    if new == cur:
        return True
    return write_xmp(fp, new.encode("utf-8"))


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
