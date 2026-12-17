# -*- coding: utf-8 -*-
"""⑪ XMP 鸟种写回(可选, 默认关; 2026-11-19 用户拍板开发):
把人工确认的鸟种关键词+拍摄日期+版权块写入 JPEG 的 APP1/XMP 段
(dc:subject / photoshop:DateCreated / dc:rights), 供支持 XMP 的第三方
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

import copy
import hashlib
import io
import json
import os
import re
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

XMP_NS_HDR = b"http://ns.adobe.com/xap/1.0/\x00"
XMP_NS_EXT_HDR = b"http://ns.adobe.com/xmp/extension/\x00"
XMP_NS_DC = "http://purl.org/dc/elements/1.1/"
XMP_NS_PHOTOSHOP = "http://ns.adobe.com/photoshop/1.0/"
XMP_NS_META = "adobe:ns:meta/"
XMP_NS_BT = "https://birdtrace.app/ns/1.0/"
XMP_APP1_MAX_PAYLOAD = 65533
XMP_MAX_PACKET_BYTES = XMP_APP1_MAX_PAYLOAD - len(XMP_NS_HDR)
XMP_BACKUP_KEEP = 20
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
    """构造最小可读的 XMP RDF(Adobe 常规字段, 第三方 XMP 软件/资源管理器兼容)。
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


class _XmpAbort(Exception):
    """结构化中止原因（写入前/验证/备份阶段；调用方转成 reason/detail）。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


def _write_conflict_record(conflict_dir: Path, fp: Path,
                           expected_sha: str, current_sha: str,
                           current_bytes: bytes) -> str:
    """P1-10: 保留外部修改冲突证据（不改原文件）。失败返回空串。"""
    try:
        conflict_dir = Path(conflict_dir)
        conflict_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        name = "conflict_%s_%s.json" % (
            hashlib.sha256(str(fp).encode("utf-8")).hexdigest()[:12], ts)
        target = conflict_dir / name
        k = 1
        while target.exists():
            k += 1
            target = conflict_dir / name.replace(".json", "_%d.json" % k)
        doc = {
            "path": str(fp),
            "detected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "expected_sha256": expected_sha,
            "current_sha256": current_sha,
            "current_size": len(current_bytes),
            "reason": "external_modified_during_replace_retry",
            "note": "BirdTrace aborted XMP write and preserved current file",
        }
        data = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
        from .db_safety import write_new_atomic
        try:
            return str(write_new_atomic(target, data))
        except Exception:
            tmp = target.with_name("." + target.name + ".tmp")
            with open(str(tmp), "xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(str(tmp), str(target))
            return str(target)
    except Exception:
        return ""


def _atomic_write_result(fp: Path, content: bytes, pre_replace=None, *,
                         expected_sha256: str | None = None,
                         conflict_dir: str | Path | None = None) -> dict:
    """同卷唯一临时文件 + flush/fsync + 替换前校验/备份 + os.replace。

    P1-10: 给定 expected_sha256 时，每次真正执行 os.replace（含重试）前
    都重新读取原文件核验内容指纹；发现外部软件已修改立即中止并保留冲突
    证据，绝不覆盖新版本；有限次退避重试不绕过冲突检测。
    """
    tmp: Path | None = None
    try:
        def _make_tmp() -> Path:
            fd, name = tempfile.mkstemp(dir=str(fp.parent),
                                        prefix=fp.name + ".",
                                        suffix=".birdtrace-xmp-tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(content)
                    f.flush()
                    os.fsync(f.fileno())
            except BaseException:
                try:
                    os.close(fd)
                except OSError:
                    pass
                _remove_quietly(Path(name))
                raise
            return Path(name)
        tmp = _retry_transient(_make_tmp)
        info = {}
        if pre_replace is not None:
            try:
                info = pre_replace(tmp) or {}
            except _XmpAbort as exc:
                _remove_quietly(tmp)
                return {"ok": False, "reason": exc.reason,
                        "detail": exc.detail,
                        "conflict_path": getattr(exc, "conflict_path", "")}
        last: OSError | None = None
        for attempt in range(len(_RETRY_DELAYS) + 1):
            if expected_sha256 is not None:
                try:
                    cur_bytes = fp.read_bytes()
                except OSError as exc:
                    _remove_quietly(tmp)
                    return {"ok": False, "reason": "external_modified",
                            "detail": "cannot re-verify original file before "
                                      "replace: %s" % exc,
                            "conflict_path": ""}
                cur_sha = hashlib.sha256(cur_bytes).hexdigest()
                if cur_sha != expected_sha256:
                    cdir = Path(conflict_dir) if conflict_dir is not None \
                        else fp.parent / ".birdtrace_xmp_backup"
                    cpath = _write_conflict_record(
                        cdir, fp, expected_sha256, cur_sha, cur_bytes)
                    _remove_quietly(tmp)
                    return {
                        "ok": False, "reason": "external_modified",
                        "detail": "file changed externally before replace "
                                  "(expected %s, current %s); new version kept%s"
                                  % (expected_sha256[:16], cur_sha[:16],
                                     "; conflict evidence: " + cpath if cpath else ""),
                        "conflict_path": cpath,
                        "expected_sha256": expected_sha256,
                        "current_sha256": cur_sha,
                    }
            try:
                os.replace(tmp, fp)
                tmp = None
                break
            except OSError as exc:
                if not _is_transient(exc):
                    raise
                last = exc
                if attempt < len(_RETRY_DELAYS):
                    time.sleep(_RETRY_DELAYS[attempt])
        else:
            raise last if last is not None else OSError("replace failed")
    except OSError as exc:
        _remove_quietly(tmp)
        return {"ok": False, "reason": "replace_failed",
                "detail": str(exc)}
    out = {"ok": True, "reason": "", "detail": ""}
    out.update(info or {})
    return out


def _atomic_write(fp: Path, content: bytes) -> bool:
    """兼容旧调用：无替换前校验的原子落盘。"""
    return bool(_atomic_write_result(fp, content)["ok"])


# ================================================================ XMP 合并写回
# BT-XMP-001 / V12 §3.4：不整段替换；只在既有 XMP 包里改鸟迹管理字段，
# 完整临时文件全量验证后再原子替换；无法可靠合并/验证/备份即中止，
# 原文件逐字节不变。

_RDF_MANAGED = {
    (XMP_NS_DC, "subject"),
    (XMP_NS_DC, "rights"),
    (XMP_NS_PHOTOSHOP, "DateCreated"),
    (XMP_NS_XAP, "Rating"),
    (XMP_NS_MS_PHOTO, "Rating"),
    (XMP_NS_BT, "BirdKeywords"),
}


def _q(ns: str, local: str) -> str:
    return "{%s}%s" % (ns, local)


def _split_tag(tag):
    if not isinstance(tag, str):
        return None, None
    if tag.startswith("{"):
        ns, _, local = tag[1:].partition("}")
        return ns, local
    return "", tag


def _xml_parser():
    try:
        return ET.XMLParser(target=ET.TreeBuilder(
            insert_comments=True, insert_pis=True))
    except Exception:
        return ET.XMLParser()


def _parse_xml_bytes(data: bytes, what: str):
    try:
        return ET.fromstring(data, parser=_xml_parser())
    except ET.ParseError as exc:
        raise _XmpAbort(what, "XML parse error: %s" % exc) from exc


def _root_span(text: str) -> tuple[int, int]:
    """返回 XMP 文本中根元素 <x:xmpmeta> 或 <rdf:RDF> 的 [start, end)。"""
    m = re.search(r"<(?![?!])(?:[A-Za-z_][\w.-]*:)?(?:xmpmeta|RDF)"
                  r"(?=[\s/>])", text)
    if not m:
        raise _XmpAbort("xmp_structure",
                        "XMP root is neither x:xmpmeta nor rdf:RDF")
    qname = text[m.start() + 1:m.start() + 1 + 80]
    qname = re.split(r"[\s/>]", qname, 1)[0]
    close = re.search(r"</" + re.escape(qname) + r"\s*>", text[m.start():])
    if not close:
        raise _XmpAbort("xmp_structure", "missing closing root tag")
    end = m.start() + close.end()
    return m.start(), end


def _register_ns_from_text(extra_texts: tuple[str, ...] = ()):
    """把原 XMP 里出现的 namespace 前缀注册回 ElementTree，尽量保持前缀。"""
    mapping: dict[str, str] = {}
    for text in extra_texts:
        if not text:
            continue
        for pf, uri in _xmlns_map(text).items():
            if not uri or pf in ("xml", "xmlns"):
                continue
            mapping.setdefault(uri, pf)
    # 本模块需要的标准/私有前缀兜底
    defaults = {
        XMP_NS_META: "x",
        XMP_NS_RDF: "rdf",
        XMP_NS_DC: "dc",
        XMP_NS_PHOTOSHOP: "photoshop",
        XMP_NS_XAP: "xmp",
        XMP_NS_MS_PHOTO: "MicrosoftPhoto",
        XMP_NS_BT: "birdtrace",
    }
    for uri, pf in defaults.items():
        mapping.setdefault(uri, pf)
    used_pf = set(mapping.values())
    for uri, pf in list(mapping.items()):
        if pf in used_pf and sum(1 for v in mapping.values() if v == pf) > 1:
            # 同一前缀映射多个 URI：后面的换一个唯一前缀，保证合法 XML
            k = 1
            while ("%s%d" % (pf, k)) in used_pf:
                k += 1
            new_pf = "%s%d" % (pf, k)
            mapping[uri] = new_pf
            used_pf.add(new_pf)
    for uri, pf in mapping.items():
        try:
            ET.register_namespace(pf, uri)
        except Exception:
            pass


def _rdf_elem_of(root):
    rns, rlocal = _split_tag(root.tag)
    if (rns, rlocal) == (XMP_NS_RDF, "RDF"):
        return root
    if (rns, rlocal) == (XMP_NS_META, "xmpmeta"):
        for ch in list(root):
            if isinstance(ch.tag, str) and _split_tag(ch.tag) == (
                    XMP_NS_RDF, "RDF"):
                return ch
    raise _XmpAbort("xmp_structure", "root is not x:xmpmeta/rdf:RDF")


def _descriptions_of(root):
    rdf = _rdf_elem_of(root)
    descs = [ch for ch in list(rdf) if isinstance(ch.tag, str)
             and _split_tag(ch.tag) == (XMP_NS_RDF, "Description")]
    if not descs:
        raise _XmpAbort("xmp_structure", "no rdf:Description")
    return descs


def _all_li_texts(elem) -> list[str]:
    out = []
    for node in elem.iter():
        if not isinstance(node.tag, str):
            continue
        if _split_tag(node.tag) == (XMP_NS_RDF, "li"):
            out.append((node.text or ""))
    return out


def _find_children(parent, ns, local):
    return [ch for ch in list(parent) if isinstance(ch.tag, str)
            and _split_tag(ch.tag) == (ns, local)]


def _extract_xmp_fields(root, *, strict_structure: bool = True) -> dict:
    """从 XMP DOM 提取鸟迹管理字段（用于读取 incoming/既有包）。"""
    descs = _descriptions_of(root)
    out = {
        "keywords": [],
        "keyword_els": [],
        "subject_container": None,
        "date": None,
        "rights": None,
        "rating": None,
        "ms_rating": None,
        "marked_keywords": [],
        "has_marker": False,
    }
    for desc in descs:
        for attr, val in list(desc.attrib.items()):
            ans, aloc = _split_tag(attr)
            if (ans, aloc) in _RDF_MANAGED:
                if (ans, aloc) == (XMP_NS_DC, "subject"):
                    out["keywords"].append(val)
                elif (ans, aloc) == (XMP_NS_PHOTOSHOP, "DateCreated"):
                    out["date"] = val
                elif (ans, aloc) == (XMP_NS_DC, "rights"):
                    out["rights"] = val
                elif (ans, aloc) == (XMP_NS_XAP, "Rating"):
                    try:
                        out["rating"] = int(val)
                    except (TypeError, ValueError):
                        pass
                elif (ans, aloc) == (XMP_NS_MS_PHOTO, "Rating"):
                    try:
                        out["ms_rating"] = int(val)
                    except (TypeError, ValueError):
                        pass
        for ch in list(desc):
            if not isinstance(ch.tag, str):
                continue
            ns, local = _split_tag(ch.tag)
            if (ns, local) not in _RDF_MANAGED:
                continue
            if (ns, local) == (XMP_NS_DC, "subject"):
                cont = next((x for x in list(ch) if isinstance(x.tag, str)),
                            None)
                if cont is not None and out["subject_container"] is None:
                    out["subject_container"] = _split_tag(cont.tag)
                out["keyword_els"].extend(
                    li for li in ch.iter() if isinstance(li.tag, str)
                    and _split_tag(li.tag) == (XMP_NS_RDF, "li"))
                out["keywords"].extend(_all_li_texts(ch))
            elif (ns, local) == (XMP_NS_PHOTOSHOP, "DateCreated"):
                out["date"] = ch.text or ""
            elif (ns, local) == (XMP_NS_DC, "rights"):
                lis = _find_children(ch, XMP_NS_RDF, "li")
                # 优先 xml:lang="x-default"
                chosen = None
                for li in ch.iter():
                    if not isinstance(li.tag, str):
                        continue
                    if _split_tag(li.tag) == (XMP_NS_RDF, "li"):
                        if li.attrib.get(
                                "{http://www.w3.org/XML/1998/namespace}lang"
                        ) == "x-default":
                            chosen = li
                            break
                if chosen is None and lis:
                    chosen = lis[0]
                if chosen is None:
                    for li in ch.iter():
                        if isinstance(li.tag, str) and _split_tag(
                                li.tag) == (XMP_NS_RDF, "li"):
                            chosen = li
                            break
                out["rights"] = (chosen.text or "") if chosen is not None else ""
            elif (ns, local) == (XMP_NS_XAP, "Rating"):
                try:
                    out["rating"] = int((ch.text or "").strip())
                except (TypeError, ValueError):
                    pass
            elif (ns, local) == (XMP_NS_MS_PHOTO, "Rating"):
                try:
                    out["ms_rating"] = int((ch.text or "").strip())
                except (TypeError, ValueError):
                    pass
            elif (ns, local) == (XMP_NS_BT, "BirdKeywords"):
                out["has_marker"] = True
                out["marked_keywords"] = _all_li_texts(ch)
    if strict_structure:
        # 受管字段若出现在非顶层 Description 的嵌套位置，无法安全合并 → 中止
        for desc in descs:
            for ch in desc.iter():
                if not isinstance(ch.tag, str) or ch is desc:
                    continue
                if _split_tag(ch.tag) in _RDF_MANAGED:
                    # 直接子元素已处理；嵌套的受管元素视为结构异常
                    parent_is_desc = ch in list(desc)
                    if not parent_is_desc:
                        raise _XmpAbort(
                            "xmp_structure",
                            "managed field nested outside rdf:Description")
    return out


def _is_legacy_birdtrace_only(root) -> bool:
    """无标记时识别旧版整段重建包（仅含鸟迹管理字段），避免旧鸟名残留。"""
    rns, rlocal = _split_tag(root.tag)
    try:
        rdf = _rdf_elem_of(root)
    except _XmpAbort:
        return False
    managed_count = 0
    for ch in list(root):
        if ch is rdf:
            continue
        if not isinstance(ch.tag, str):
            return False
        return False
    for ch in list(rdf):
        if isinstance(ch.tag, str) and _split_tag(ch.tag) == (
                XMP_NS_RDF, "Description"):
            continue
        return False
    for desc in _descriptions_of(root):
        for attr in desc.attrib:
            ans, aloc = _split_tag(attr)
            if (ans, aloc) == (XMP_NS_RDF, "about"):
                continue
            if (ans, aloc) in _RDF_MANAGED:
                managed_count += 1
                continue
            return False
        for ch in list(desc):
            if not isinstance(ch.tag, str):
                return False
            if _split_tag(ch.tag) in _RDF_MANAGED:
                managed_count += 1
                continue
            return False
    return managed_count > 0


def _serialize_root(root, orig_text: str) -> str:
    try:
        start, end = _root_span(orig_text)
    except _XmpAbort:
        start, end = 0, len(orig_text)
    prefix_text, suffix_text = orig_text[:start], orig_text[end:]
    _register_ns_from_text((orig_text,))
    return prefix_text + ET.tostring(root, encoding="unicode") + suffix_text


def _remove_managed_from_descriptions(descs):
    for desc in descs:
        for attr in list(desc.attrib.keys()):
            if _split_tag(attr) in _RDF_MANAGED:
                del desc.attrib[attr]
        for ch in list(desc):
            if isinstance(ch.tag, str) and _split_tag(ch.tag) in _RDF_MANAGED:
                desc.remove(ch)


def _make_li(text: str):
    el = ET.Element(_q(XMP_NS_RDF, "li"))
    el.text = text
    return el


def _add_managed_elements(desc, *, keywords, keyword_els, container,
                          date, rights, rating, ms_rating,
                          marked_keywords):
    if keywords or keyword_els:
        subj = ET.SubElement(desc, _q(XMP_NS_DC, "subject"))
        cont_ns, cont_local = container if container and container in (
            (XMP_NS_RDF, "Bag"), (XMP_NS_RDF, "Seq"), (XMP_NS_RDF, "Alt")
        ) else (XMP_NS_RDF, "Bag")
        bag = ET.SubElement(subj, _q(cont_ns, cont_local))
        for old_li in keyword_els:
            bag.append(old_li)
        for kw in keywords:
            bag.append(_make_li(kw))
    if rating is not None and 1 <= rating <= 5:
        r = ET.SubElement(desc, _q(XMP_NS_XAP, "Rating"))
        r.text = str(rating)
        mr = ET.SubElement(desc, _q(XMP_NS_MS_PHOTO, "Rating"))
        mr.text = str(ms_rating if ms_rating is not None
                      else _RATING_PERCENT[rating])
    if date:
        d = ET.SubElement(desc, _q(XMP_NS_PHOTOSHOP, "DateCreated"))
        d.text = date
    if rights:
        rt = ET.SubElement(desc, _q(XMP_NS_DC, "rights"))
        alt = ET.SubElement(rt, _q(XMP_NS_RDF, "Alt"))
        li = ET.SubElement(alt, _q(XMP_NS_RDF, "li"))
        li.set("{http://www.w3.org/XML/1998/namespace}lang", "x-default")
        li.text = rights
    if marked_keywords:
        bk = ET.SubElement(desc, _q(XMP_NS_BT, "BirdKeywords"))
        bag = ET.SubElement(bk, _q(XMP_NS_RDF, "Bag"))
        for kw in marked_keywords:
            bag.append(_make_li(kw))


def _parse_incoming_xmp(xmp_bytes: bytes) -> dict:
    root = _parse_xml_bytes(xmp_bytes, "merge_failed")
    if not isinstance(root.tag, str) or _split_tag(root.tag) not in (
            (XMP_NS_META, "xmpmeta"), (XMP_NS_RDF, "RDF")):
        raise _XmpAbort("merge_failed", "incoming XMP root unexpected")
    fields = _extract_xmp_fields(root)
    return {"root": root, "fields": fields}


def _merge_xmp(existing_text: str, incoming: dict) -> tuple[str, dict]:
    try:
        orig_root = ET.fromstring(existing_text.encode("utf-8"),
                                  parser=_xml_parser())
    except ET.ParseError as exc:
        raise _XmpAbort("xmp_corrupt",
                        "existing XMP parse error: %s" % exc) from exc
    _rdf_elem_of(orig_root)     # 结构校验
    descs = _descriptions_of(orig_root)
    old = _extract_xmp_fields(orig_root)
    inc = incoming["fields"]
    legacy = (not old["has_marker"]) and _is_legacy_birdtrace_only(orig_root)
    old_managed = set(old["marked_keywords"]) if old["has_marker"] else (
        set(old["keywords"]) if legacy else set())
    if old["has_marker"]:
        # 标记存在但标记为空仍按已管理处理（避免旧种残留）
        pass
    # 既有第三方关键词（保留其 li 元素，丢了 li 属性之外的容器也统一重建）
    third_texts: list[str] = []
    third_els = []
    seen = set()
    for li in old["keyword_els"]:
        txt = li.text or ""
        if txt in old_managed:
            continue
        if txt in seen:
            continue
        seen.add(txt)
        third_texts.append(txt)
        third_els.append(copy.deepcopy(li))
    # 一些 XMP 可能把关键词放属性里（极少见）
    for txt in old["keywords"]:
        if txt in old_managed or txt in seen or not txt:
            continue
        seen.add(txt)
        third_texts.append(txt)
        third_els.append(_make_li(txt))
    # 期望的鸟迹关键词（去空、去重）
    want_kw: list[str] = []
    for kw in inc["keywords"]:
        kw = (kw or "").strip()
        if kw and kw not in want_kw:
            want_kw.append(kw)
    merged_kw = list(third_texts)
    for kw in want_kw:
        if kw not in merged_kw:
            merged_kw.append(kw)
    # 新 li 只放新增关键词（第三方 li 已在 third_els）
    new_kw_els = [kw for kw in merged_kw if kw not in third_texts]
    # 清理旧受管字段并写回
    _remove_managed_from_descriptions(descs)
    target = descs[0]
    date = (inc["date"] or "").strip()
    rights = (inc["rights"] or "").strip()
    rating = inc["rating"] if inc["rating"] in (1, 2, 3, 4, 5) else None
    ms_rating = inc["ms_rating"] if rating is not None else None
    _add_managed_elements(
        target,
        keywords=new_kw_els,
        keyword_els=third_els,
        container=old["subject_container"],
        date=date,
        rights=rights,
        rating=rating,
        ms_rating=ms_rating,
        marked_keywords=want_kw,
    )
    merged_text = _serialize_root(orig_root, existing_text)
    expected = {
        "keywords": merged_kw,
        "date": date,
        "rights": rights,
        "rating": rating,
        "ms_rating": (ms_rating if rating is not None else None),
        "marked_keywords": want_kw,
    }
    return merged_text, expected


def _new_xmp_with_marker(incoming: dict, incoming_text: str) -> tuple[str, dict]:
    """无既有 XMP：从 incoming 包派生并加管理标记（不改 incoming 内容）。"""
    root = ET.fromstring(incoming_text.encode("utf-8"),
                         parser=_xml_parser())
    descs = _descriptions_of(root)
    inc = incoming["fields"]
    want_kw = []
    for kw in inc["keywords"]:
        kw = (kw or "").strip()
        if kw and kw not in want_kw:
            want_kw.append(kw)
    date = (inc["date"] or "").strip()
    rights = (inc["rights"] or "").strip()
    rating = inc["rating"] if inc["rating"] in (1, 2, 3, 4, 5) else None
    ms_rating = inc["ms_rating"] if rating is not None else None
    # incoming 已含受管字段；把标记加到第一个 Description（保留 incoming 原生结构）
    if want_kw:
        bk = ET.SubElement(descs[0], _q(XMP_NS_BT, "BirdKeywords"))
        bag = ET.SubElement(bk, _q(XMP_NS_RDF, "Bag"))
        for kw in want_kw:
            bag.append(_make_li(kw))
    merged_text = _serialize_root(root, incoming_text)
    expected = {
        "keywords": want_kw,
        "date": date,
        "rights": rights,
        "rating": rating,
        "ms_rating": (ms_rating if rating is not None else None),
        "marked_keywords": want_kw,
    }
    return merged_text, expected


def _canon_dom(node):
    """DOM 语义规范化：忽略受管字段/属性、格式空白与命名空间前缀差异。"""
    tag = node.tag
    if tag is ET.Comment:
        return ("#comment", node.text or "")
    if tag is ET.ProcessingInstruction:
        return ("#pi", node.text or "")
    if not isinstance(tag, str):
        return ("#other", str(tag))
    if _split_tag(tag) in _RDF_MANAGED:
        return None
    attrs = tuple(sorted(
        (k, v) for k, v in node.attrib.items()
        if _split_tag(k) not in _RDF_MANAGED
    ))
    children = []
    for ch in list(node):
        c = _canon_dom(ch)
        if c is not None:
            children.append(c)
    text = node.text or ""
    if children and not text.strip():
        text = ""
    return (tag, attrs, text, tuple(children))


def _verify_dom_preserved(orig_root, new_root):
    if _canon_dom(orig_root) != _canon_dom(new_root):
        raise _XmpAbort("validate_failed",
                        "non-managed XMP fields changed")
    a = _extract_xmp_fields(orig_root)
    b = _extract_xmp_fields(new_root)
    # 确认原非管理字段的命名空间仍逐项出现（canonical 已覆盖）


def _verify_managed_values(root, expected: dict):
    f = _extract_xmp_fields(root)
    if f["keywords"] != expected["keywords"]:
        raise _XmpAbort("validate_failed", "managed keywords mismatch")
    if (f["date"] or "") != (expected["date"] or ""):
        raise _XmpAbort("validate_failed", "managed date mismatch")
    if (f["rights"] or "") != (expected["rights"] or ""):
        raise _XmpAbort("validate_failed", "managed rights mismatch")
    want_rating = expected["rating"]
    if want_rating is None:
        if f["rating"] is not None or f["ms_rating"] is not None:
            raise _XmpAbort("validate_failed", "managed rating not removed")
    else:
        if f["rating"] != want_rating:
            raise _XmpAbort("validate_failed", "managed rating mismatch")
        if f["ms_rating"] != expected["ms_rating"]:
            raise _XmpAbort("validate_failed",
                            "managed MicrosoftPhoto rating mismatch")
    if f["marked_keywords"] != expected["marked_keywords"]:
        raise _XmpAbort("validate_failed", "managed marker mismatch")


def _jpeg_tokens(data: bytes):
    """严格 JPEG 段表解析：返回 (tokens, error)。

    token: marker/start/end/payload；start 指向标记起始 0xFF（跳过 0xFF
    填充字节后的那个 0xFF）；SOS 的 end 为文件末尾（含熵数据与 EOI）。"""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None, "not_jpeg"
    tokens = []
    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            return None, "bad_marker at %d" % i
        j = i
        while j + 1 < n and data[j + 1] == 0xFF:
            j += 1
        if j + 1 >= n:
            return None, "truncated marker"
        marker = data[j + 1]
        if marker == 0x00:
            return None, "invalid stuffing before SOS"
        s = j
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            if marker == 0xD9:
                if j + 2 != n:
                    return None, "trailing bytes after EOI"
                tokens.append({"marker": marker, "start": s, "end": j + 2,
                               "payload": b""})
                i = n
                break
            tokens.append({"marker": marker, "start": s, "end": j + 2,
                           "payload": b""})
            i = j + 2
            continue
        if s + 4 > n:
            return None, "truncated segment header"
        seg_len = (data[s + 2] << 8) | data[s + 3]
        if seg_len < 2:
            return None, "bad segment length"
        seg_end = s + 2 + seg_len
        if seg_end > n:
            return None, "segment length out of bounds"
        if marker == 0xDA:
            eoi = data.find(b"\xff\xd9", seg_end)
            if eoi == -1 or eoi + 2 != n:
                return None, "missing/odd EOI"
            tokens.append({"marker": marker, "start": s, "end": n,
                           "payload": data[s + 4:seg_end]})
            i = n
            break
        tokens.append({"marker": marker, "start": s, "end": seg_end,
                       "payload": data[s + 4:seg_end]})
        i = seg_end
    if not tokens or tokens[-1]["marker"] != 0xDA:
        return None, "missing SOS"
    if not data.endswith(b"\xff\xd9"):
        return None, "missing EOI"
    return tokens, ""


def _is_exif_token(tok) -> bool:
    return tok["marker"] == 0xE1 and tok["payload"].startswith(EXIF_HDR)


def _is_xmp_token(tok) -> bool:
    return tok["marker"] == 0xE1 and tok["payload"].startswith(XMP_NS_HDR)


def _is_ext_xmp_token(tok) -> bool:
    return tok["marker"] == 0xE1 and tok["payload"].startswith(XMP_NS_EXT_HDR)


def _insert_pos_for_xmp(tokens) -> int:
    """插在新 XMP 前的位置：跳过前导 APP0 与 EXIF APP1 段之后。"""
    pos = 2
    for tok in tokens:
        if tok["marker"] == 0xE0 or _is_exif_token(tok):
            pos = tok["end"]
            continue
        break
    return pos


def _stable_photo_key(fp: Path) -> str:
    """P1-12: 稳定照片身份（路径规范化哈希），不随 JPEG 内容变化。"""
    try:
        real = os.path.normcase(os.path.realpath(str(fp)))
    except OSError:
        real = os.path.normcase(os.path.abspath(str(fp)))
    return "p" + hashlib.sha256(real.encode("utf-8")).hexdigest()[:20]


def _backup_belongs_to_key(path: Path, key: str) -> bool:
    """清理前验证备份归属：文件名前缀 + 普通文件 + 非符号链接 + XMP 内容特征。"""
    try:
        if not path.is_file() or path.is_symlink():
            return False
        if not path.name.startswith(str(key) + "_") or path.suffix != ".xmp":
            return False
        head = path.read_bytes()[:4096]
        return (b"xpacket" in head or b"xmpmeta" in head
                or b"rdf:RDF" in head or b"<?xml" in head)
    except OSError:
        return False


def _backup_xmp_packet(backup_dir: Path, file_hash: str,
                       packet: bytes) -> Path:
    """写前备份原始 XMP 包；file_hash 参数现在是稳定照片 key（P1-12）。

    保留最近 XMP_BACKUP_KEEP 份；清理前验证备份归属（名称/普通文件/内容）。"""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    base = f"{file_hash}_{ts}"
    dst = backup_dir / (base + ".xmp")
    k = 1
    while dst.exists():
        k += 1
        dst = backup_dir / (f"{base}_{k}.xmp")
    tmp = None
    try:
        for attempt in range(10):
            name = backup_dir / (
                f".xmpbak-{os.getpid()}-{time.time_ns()}-{attempt}.tmp")
            try:
                fd = os.open(str(name),
                             os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             getattr(os, "O_BINARY", 0))
                break
            except FileExistsError:
                continue
        else:
            raise OSError("cannot create unique backup temp file")
        tmp = Path(name)
        try:
            view = memoryview(packet)
            while view:
                n = os.write(fd, view)
                if n <= 0:
                    raise OSError("short write")
                view = view[n:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(tmp, dst)
        tmp = None
    except OSError as exc:
        _remove_quietly(tmp)
        raise _XmpAbort("backup_failed", str(exc)) from exc
    # 只清理属于同一照片 key 且验证通过的备份
    try:
        mine = sorted(backup_dir.glob(f"{file_hash}_*.xmp"),
                      key=lambda p: (p.stat().st_mtime_ns, p.name))
        mine = [x for x in mine if _backup_belongs_to_key(x, file_hash)]
        for old in mine[:-XMP_BACKUP_KEEP] if len(mine) > XMP_BACKUP_KEEP \
                else []:
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:
        pass
    return dst


def _validate_written(tmp: Path, orig: bytes, *, token_idx: int | None,
                      ins_pos: int, new_seg_len: int, merged_text: str,
                      orig_root, expected: dict):
    """对临时文件做全量验证（读回磁盘）。失败抛 _XmpAbort。"""
    try:
        out = tmp.read_bytes()
    except OSError as exc:
        raise _XmpAbort("validate_failed", "read tmp: %s" % exc) from exc
    toks, err = _jpeg_tokens(out)
    if toks is None:
        raise _XmpAbort("validate_failed", "output JPEG structure: %s" % err)
    # 非目标字节逐字节不变：去掉新 XMP 段后的完整字节流 == 原文件去掉旧段
    out_wo = out[:ins_pos] + out[ins_pos + new_seg_len:]
    if token_idx is None:
        orig_wo = orig
    else:
        otoks, _ = _jpeg_tokens(orig)
        ot = otoks[token_idx]
        orig_wo = orig[:ot["start"]] + orig[ot["end"]:]
    if out_wo != orig_wo:
        raise _XmpAbort("validate_failed",
                        "non-target JPEG bytes changed")
    # 输出必须恰有 1 个标准 XMP，无扩展 XMP；位置/内容正确
    xt = [t for t in toks if _is_xmp_token(t)]
    if len(xt) != 1:
        raise _XmpAbort("validate_failed", "output XMP count != 1")
    if any(_is_ext_xmp_token(t) for t in toks):
        raise _XmpAbort("validate_failed", "output has extended XMP")
    new_text = xt[0]["payload"][len(XMP_NS_HDR):].decode("utf-8")
    if new_text != merged_text:
        raise _XmpAbort("validate_failed", "XMP segment content mismatch")
    # XMP 语义验证
    try:
        new_root = ET.fromstring(new_text.encode("utf-8"),
                                 parser=_xml_parser())
    except ET.ParseError as exc:
        raise _XmpAbort("validate_failed", "new XMP XML: %s" % exc) from exc
    _verify_managed_values(new_root, expected)
    _verify_dom_preserved(orig_root, new_root)
    # 解码验证（Pillow 完整打开并解码）
    try:
        from PIL import Image
        with Image.open(io.BytesIO(out)) as im:
            im.load()
            if im.format != "JPEG":
                raise _XmpAbort("validate_failed", "Pillow format != JPEG")
    except _XmpAbort:
        raise
    except Exception as exc:
        raise _XmpAbort("validate_failed",
                        "Pillow decode failed: %s" % exc) from exc


def write_xmp_detailed(path: str | Path, xmp_bytes: bytes, *,
                       backup_dir: str | Path | None = None) -> dict:
    """BT-XMP-001 合并写回（结构化结果）。

    返回 {"ok", "reason", "detail", "backup_path", "merged_keywords"}；
    ok=False 时原文件逐字节不变。reason 取值：not_jpeg/bad_jpeg/
    extended_xmp/multiple_xmp/xmp_corrupt/xmp_structure/merge_failed/
    xmp_too_large/validate_failed/backup_failed/replace_failed/read_failed。
    """
    fp = Path(path)
    try:
        orig = fp.read_bytes()
    except OSError as exc:
        return {"ok": False, "reason": "read_failed", "detail": str(exc)}
    if orig[:2] != b"\xff\xd8":
        return {"ok": False, "reason": "not_jpeg", "detail": "not SOI"}
    toks, err = _jpeg_tokens(orig)
    if toks is None:
        return {"ok": False, "reason": "bad_jpeg", "detail": err}
    xmp_ids = [i for i, t in enumerate(toks) if _is_xmp_token(t)]
    if any(_is_ext_xmp_token(t) for t in toks):
        return {"ok": False, "reason": "extended_xmp",
                "detail": "extended XMP APP1 present"}
    if len(xmp_ids) > 1:
        return {"ok": False, "reason": "multiple_xmp",
                "detail": "%d standard XMP APP1 segments" % len(xmp_ids)}
    orig_token = toks[xmp_ids[0]] if xmp_ids else None
    orig_packet = b""
    orig_text = None
    if orig_token is not None:
        orig_packet = orig_token["payload"][len(XMP_NS_HDR):]
        try:
            orig_text = orig_packet.decode("utf-8")
        except UnicodeDecodeError as exc:
            return {"ok": False, "reason": "xmp_corrupt",
                    "detail": "XMP UTF-8 error: %s" % exc}
    try:
        incoming = _parse_incoming_xmp(xmp_bytes)
        if orig_text is not None:
            merged_text, expected = _merge_xmp(orig_text, incoming)
            orig_root = ET.fromstring(orig_text.encode("utf-8"),
                                      parser=_xml_parser())
        else:
            try:
                in_text = xmp_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _XmpAbort("merge_failed",
                                "incoming UTF-8 error: %s" % exc) from exc
            merged_text, expected = _new_xmp_with_marker(incoming, in_text)
            orig_root = incoming["root"]
    except _XmpAbort as exc:
        return {"ok": False, "reason": exc.reason, "detail": exc.detail}
    payload = XMP_NS_HDR + merged_text.encode("utf-8")
    if len(payload) > XMP_APP1_MAX_PAYLOAD:
        return {"ok": False, "reason": "xmp_too_large",
                "detail": "XMP APP1 payload %d > %d"
                % (len(payload), XMP_APP1_MAX_PAYLOAD)}
    new_seg = _make_app1(payload)
    if orig_token is not None:
        ins_pos = orig_token["start"]
        out = orig[:ins_pos] + new_seg + orig[orig_token["end"]:]
        token_idx = xmp_ids[0]
    else:
        ins_pos = _insert_pos_for_xmp(toks)
        out = orig[:ins_pos] + new_seg + orig[ins_pos:]
        token_idx = None
    bdir = Path(backup_dir) if backup_dir is not None else (
        fp.parent / ".birdtrace_xmp_backup")

    orig_sha = hashlib.sha256(orig).hexdigest()
    photo_key = _stable_photo_key(fp)

    def _pre(tmp: Path):
        _validate_written(tmp, orig, token_idx=token_idx, ins_pos=ins_pos,
                          new_seg_len=len(new_seg), merged_text=merged_text,
                          orig_root=orig_root, expected=expected)
        bpath = None
        if orig_packet:
            bpath = str(_backup_xmp_packet(bdir, photo_key, orig_packet))
        return {"backup_path": bpath, "merged_keywords": expected["keywords"]}

    res = _atomic_write_result(fp, out, _pre,
                               expected_sha256=orig_sha, conflict_dir=bdir)
    res.setdefault("backup_path", None)
    res.setdefault("merged_keywords", expected["keywords"] if res.get("ok")
                   else [])
    return res


def write_xmp(path: str | Path, xmp_bytes: bytes, *,
              backup_dir: str | Path | None = None) -> bool:
    """把 XMP 合并写进 JPEG APP1 段（保留第三方字段）。失败返回 False,
    原件逐字节不变。详细原因见 write_xmp_detailed。"""
    return bool(write_xmp_detailed(path, xmp_bytes, backup_dir=backup_dir)["ok"])


# ---------- 星级写回(WP-R 2026-12-13, 与 app.exif.read_rating 读端互逆) ----------
# 同时写回 XMP(xmp:Rating + MicrosoftPhoto:Rating) 与 EXIF IFD0(0x4746 + 0x4749),
# 兼顾支持 XMP 的第三方软件 / Windows 资源管理器(WIC) / app.exif 读取; 全程只动 APP1 段,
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


def write_rating_detailed(path: str | Path, rating: int) -> dict:
    """P1-10/11: 写回星级（结构化结果，含外部修改冲突检测）。"""
    if rating not in (0, 1, 2, 3, 4, 5):
        return {"ok": False, "reason": "bad_rating", "detail": "",
                "changed": False}
    fp = Path(path)
    if not fp.is_file() or fp.suffix.lower() not in (".jpg", ".jpeg"):
        return {"ok": False, "reason": "not_jpeg", "detail": "",
                "changed": False}
    try:
        data = fp.read_bytes()
    except OSError as exc:
        return {"ok": False, "reason": "read_failed", "detail": str(exc),
                "changed": False}
    if data[:2] != b"\xff\xd8":
        return {"ok": False, "reason": "not_jpeg", "detail": "not SOI",
                "changed": False}
    cur_exif: bytes | None = None
    cur_xmp: str | None = None
    for marker, st, en in _segments(data):
        if cur_exif is None and _is_exif_seg(data, marker, st):
            cur_exif = data[st + 4:en]
        elif cur_xmp is None and _is_xmp_seg(data, marker, st):
            cur_xmp = data[st + 4 + len(XMP_NS_HDR):en].decode("utf-8", "replace")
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
            return {"ok": False, "reason": "xmp_corrupt", "detail": "",
                    "changed": False}
        if new_xmp != cur_xmp:
            enc = new_xmp.encode("utf-8")
            if len(enc) > 65500:
                return {"ok": False, "reason": "xmp_too_large", "detail": "",
                        "changed": False}
            xmp_action = enc
    if exif_action is None and xmp_action is None:
        return {"ok": True, "reason": "unchanged", "detail": "",
                "changed": False}
    out = _rebuild_jpeg(data, exif_action=exif_action, xmp_action=xmp_action)
    if out is None:
        return {"ok": False, "reason": "build_failed", "detail": "",
                "changed": False}
    orig_sha = hashlib.sha256(data).hexdigest()
    res = _atomic_write_result(
        fp, out, expected_sha256=orig_sha,
        conflict_dir=fp.parent / ".birdtrace_xmp_backup")
    res["changed"] = bool(res.get("ok"))
    return res


def write_rating(path: str | Path, rating: int) -> bool:
    """把星级同时写进 JPEG 的 XMP 与 EXIF IFD0；失败/外部冲突返回 False。

    结构化结果/冲突详情见 write_rating_detailed。"""
    return bool(write_rating_detailed(path, rating)["ok"])


def maybe_write_for_photo_detail(lib, photo_id: int) -> dict:
    """按设置执行的照片级写回入口(结构化结果；人工确认/改判钩子调用):
    xmp_writeback 关闭→跳过; 非JPEG/无生效鸟种→跳过;
    写关键词=[中文名,英文名,学名], 日期, 版权声明(⑰单源), 当前星级;
    合并写回保留第三方字段; 原始 XMP 包备份到 <库>/xmp_backup/。"""
    if lib.get_setting("xmp_writeback", "0") != "1":
        return {"ok": False, "reason": "disabled", "detail": ""}
    r = lib.conn.execute(
        "SELECT p.path, p.rating, v.eff_code, "
        "COALESCE(e.dt_original, p.added_at) ts "
        "FROM photos p LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
        "LEFT JOIN exif e ON e.photo_id=p.id WHERE p.id=?",
        (photo_id,)).fetchone()
    if not r or not r["path"] or not r["eff_code"]:
        return {"ok": False, "reason": "no_species", "detail": ""}
    path = Path(r["path"])
    if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg"):
        return {"ok": False, "reason": "not_jpeg", "detail": ""}
    sp = lib.species_info(r["eff_code"])
    kws = []
    if sp:   # species_info 返回 sqlite3.Row
        sp = dict(sp)
        kws = [x for x in (sp.get("cn"), sp.get("en"), sp.get("sci")) if x]
    cp = lib.effective_copyright(photo_id)
    rights = cp.get("copyright_notice") or None
    res = write_xmp_detailed(
        path,
        build_xmp(kws, (r["ts"] or "")[:19].replace(" ", "T")[:10],
                  rights, rating=r["rating"] or 0),
        backup_dir=Path(lib.root) / "xmp_backup")
    if res.get("ok"):
        res["file_updated"] = True
        refresh = getattr(lib, "refresh_photo_file_identity", None)
        if callable(refresh):
            try:
                rr = refresh(photo_id) or {}
                res["db_refresh_ok"] = bool(rr.get("ok"))
                res["db_refresh_error"] = rr.get("error") or ""
                res["new_file_hash"] = rr.get("new_hash") or ""
            except Exception as exc:
                rr = {"ok": False, "error": str(exc)}
                res["db_refresh_ok"] = False
                res["db_refresh_error"] = str(exc)
            try:
                from . import rating_sync as _rs
                if not res.get("db_refresh_ok"):
                    _rs.record_writeback_failure(
                        lib, photo_id, "db_refresh_failed",
                        res.get("db_refresh_error") or "", str(path))
                else:
                    _rs.clear_writeback_failure(lib, photo_id)
            except Exception:
                pass
    else:
        try:
            from . import rating_sync as _rs
            _rs.record_writeback_failure(
                lib, photo_id, res.get("reason") or "write_failed",
                res.get("detail") or "", str(path))
        except Exception:
            pass
    return res


def maybe_write_for_photo(lib, photo_id: int) -> bool:
    """按设置执行的照片级写回入口(布尔兼容包装)。"""
    return bool(maybe_write_for_photo_detail(lib, photo_id)["ok"])
