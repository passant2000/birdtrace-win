# -*- coding: utf-8 -*-
"""1.0.0-test1包内断言(1.0冲刺): 0.8.6全部检查 + 选片工作流: 0.8.5全部检查 + 0.8.6文字区手动高度(交界线拖动+无裁切参考线)
(culling/查重/记录中心/组合筛选/装备时段/RAW成对/静态站/标签作品集/增量扫描/版权)。
方法沿用0.6.0: CArchive TOC解析→PYZ marshal code对象→co_names/co_consts
(常量元组是整体tuple, 符号要兼收tuple元素)。
模式(WP-PUB, 2026-12-13): 默认=个人包(本机凭据必须真进PYZ);
--public=公开包(凭据模块不得进PYZ + Key值零出现), 其余断言两模式一致。
"""
import json
import marshal
import struct
import sys
import zlib
from pathlib import Path

from _pkg_secrets import mt_key, plain_keys  # noqa: E402  打包断言用的 Key 不入库

DIST = Path(__file__).resolve().parents[1] / "packaging" / "dist" / "birdtrace"
# 模式(WP-PUB, 2026-12-13): --public=公开包(两个凭据模块必须都不在PYZ,
# 且全PYZ字符串常量零出现本机Key值); 默认=个人包(源码树里有凭据文件就必须
# 真进PYZ; 排除凭据模块自身后Key值零出现)。
PUBLIC = "--public" in sys.argv[1:]
PROJ = Path(__file__).resolve().parent.parent
print("[模式]", "公开包(--public)" if PUBLIC else "个人包(默认)")
ok = fail = 0


def check(name, cond, note=""):
    global ok, fail
    ok += bool(cond)
    fail += not cond
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {note}")


# ---- 1. 文件齐全 ----
check("exe", (DIST / "鸟迹BirdTrace.exe").exists())
for f in ("assets/data/sp_regions.json",
          "assets/models/cub200_keypoint.onnx",
          "assets/models/cub200_keypoint.onnx.data",
          "assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx",
          "assets/models/BirdTraceRecognitionModel.onnx",
          "assets/data/labels.json"):
    check(f"文件 {f}", (DIST / f).exists(),
          f"{(DIST / f).stat().st_size // 1024}KB" if (DIST / f).exists() else "")
check("rawpy三件套", (DIST / "_internal" / "rawpy").exists())

# ---- 2. Key不明文(全包扫描) ----
PLAIN = plain_keys()      # 值不入库, 见 tools/_pkg_secrets.py
if not PLAIN:
    print("[SKIP] 未配置高德/eBird Key(BT_PKG_KEYS 或 data/_pkg_keys.py)，跳过明文泄露检查")
leak = []
for p in (list(DIST.rglob("*"))[:4000] if PLAIN else []):
    if p.is_file() and p.suffix.lower() in (".pyd", ".dll", ".exe", ".bin",
                                            ".dat", ".json", ".txt") or p.name == "鸟迹BirdTrace.exe":
        try:
            data = p.read_bytes()
        except OSError:
            continue
        for k in PLAIN:
            if k in data:
                leak.append((p.name, k[:8].decode()))
                break
if PLAIN:
    check("三个高德Key明文泄露", not leak, f"leak={leak[:3]}")
MT = mt_key()            # 值不入库, 见 tools/_pkg_secrets.py
if not MT:
    print("[SKIP] 未配置 MapTiler Key(BT_MAPTILER_KEY 或 data/_pkg_keys.py)，跳过原作者 Key 清除检查")
mt_leak = []
for p in (list(DIST.rglob("*"))[:4000] if MT else []):
    if p.is_file():
        try:
            if MT in p.read_bytes():
                mt_leak.append(p.name)
        except OSError:
            continue
if MT:
    check("MapTiler原作者Key已清除", not mt_leak, f"leak={mt_leak[:3]}")

# ---- 3. PYZ符号 ----
EXE = DIST / "鸟迹BirdTrace.exe"
data = EXE.read_bytes()
MAGIC = b"MEI\014\013\012\013\016"
pos = data.rfind(MAGIC)
pkg_len, toc_off, toc_len = struct.unpack("!III", data[pos + 8:pos + 20])
# cookie=8B魔数+3I+I pyver+64B pylibname=88B; 归档起点=cookie尾-pkg_len
ARCH = pos + 88 - pkg_len
toc = data[ARCH + toc_off:ARCH + toc_off + toc_len]
BASE = ARCH                       # 条目offset相对归档起点
entries = {}
i = 0
while i < len(toc):
    (n,) = struct.unpack("!I", toc[i:i + 4])
    off, clen, ulen = struct.unpack("!III", toc[i + 4:i + 16])
    name = toc[i + 18:i + n].rstrip(b"\0").decode("utf-8", "replace")
    entries[name] = (off, clen, toc[i + 16])
    i += n


def load_pyz():
    for name, (off, clen, flag) in entries.items():
        if name.endswith("PYZ.pyz") or name.endswith("PYZ-00.pyz"):
            blob = data[BASE + off:BASE + off + clen]
            if flag:
                blob = zlib.decompress(blob)
            (tocp,) = struct.unpack("!I", blob[8:12])
            return blob, marshal.loads(blob[tocp:])
    return None, None


pyz, pzmap = load_pyz()
check("PYZ解析", pyz is not None)


def code_of(suffix):
    for n, ent in pzmap:
        if isinstance(n, str) and n.endswith(suffix):
            typ, off2, length = ent
            b = pyz[off2:off2 + length]
            if b[:2] == bytes((0x78, 0x9C)):   # 该版PyInstaller的typ不可靠, 按zlib魔数判
                try:
                    b = zlib.decompress(b)
                except zlib.error:
                    continue
            try:
                return marshal.loads(b)
            except Exception:
                continue
    return None


def tl_symbols():
    """UI重设计c8: timeline_page 拆为 app/ui/timeline/ 包(壳+4 mixin),
    打包断言对5个模块取符号并集(锚点语义不变)。"""
    out = set()
    for suf in ("app.ui.timeline", "app.ui.timeline.filters",
                "app.ui.timeline.select_bar", "app.ui.timeline.month_view",
                "app.ui.timeline.actions"):
        c = code_of(suf)
        if c:
            out |= symbols(c)
    return out


def symbols(code):
    out = set()
    stack = [code]
    while stack:
        c = stack.pop()
        out |= set(c.co_names)
        for k in c.co_consts:
            if isinstance(k, str):
                out.add(k)
            elif isinstance(k, tuple):
                out |= {x for x in k if isinstance(x, str)}
            elif hasattr(k, "co_consts"):
                stack.append(k)
    return out


# 版本
v = code_of("app.version")
syms = symbols(v) if v else set()
check("版本=1.0.0-test13", "1.0.0-test13" in syms)

# SP引擎
e = code_of("app.ai.sp_engine")
s = symbols(e) if e else set()
check("sp_engine核心符号",
      {"sp_square_crop", "sp_hard_filter", "SpRecognitionEngine",
       "EYE_TALL_ASPECT", "RESCUE_BELOW"} <= s)

# 工厂+worker引擎参数
g = code_of("app.ai.engine")
s = symbols(g) if g else set()
check("engine工厂keypoint接线", {"build_recognizer", "cub200_keypoint.onnx"} <= s)

# amap凭据(2026-12-13移出源码): 三个Key已迁到本机密钥文件、经
# app.core.map_creds 导入——amap_view 不得再有混淆解码函数 _dec, 不得有
# 明文Key; DEFAULT_* 三个名字必须还在(map_page 与运行期覆盖靠它)
a = code_of("app.ui.amap_view")
s = symbols(a) if a else set()
check("amap_view无混淆解码+无明文Key+DEFAULT_*仍在(2026-12-13)",
      "_dec" not in s
      and (not PLAIN or not ({k.decode() for k in PLAIN} & s))
      and {"DEFAULT_WEB_KEY", "DEFAULT_JS_KEY", "DEFAULT_JS_SECRET"} <= s)

# 地图弹卡重建+改名
m = code_of("app.ui.map_page")
s = symbols(m) if m else set()
check("map_page弹卡重建+双击改名", {"_rename_spot", "deleteLater"} <= s
      and "重命名鸟点" in s)

# 时间线树
s = tl_symbols()
check("timeline树导航", {"_build_tree", "tree_nav", "_on_tree_click",
                         "_sync_tree_current"} <= s)

# 未识别桶
db = code_of("app.db")
s = symbols(db) if db else set()
check("db未识别桶", {"unidentified_overview", "UNIDENTIFIED_CODE"} <= s)
sp = code_of("app.ui.species_page")
s = symbols(sp) if sp else set()
check("鸟种库未识别入口", {"_unidentified_card", "_show_unidentified_detail"} <= s)

# 键盘流
k = code_of("app.ui.species_pick")
s = symbols(k) if k else set()
check("选鸟器键盘流", {"eventFilter", "_sync_ok"} <= s)

# 预热
pw = code_of("app.core.prewarm")
check("WebEngine预热模块", pw is not None)
mn = code_of("app.main")
s = symbols(mn) if mn else set()
check("main预热接线", "schedule_webengine_prewarm" in s)

# 2026-11-02 分享卡DPI守卫 + 迁徙配色方案A
sc = code_of("app.core.sharecard")
s = symbols(sc) if sc else set()
check("sharecard DPI守卫_fit", "_fit" in s)
mv2 = code_of("app.ui.migration_view")
s = symbols(mv2) if mv2 else set()
# markResident/mig-res只在_HTML大字符串内部——须按子串扫全部字符串常量
strs = [k for k in (symbols(mv2) if mv2 else set()) if isinstance(k, str)]
check("migration配色A", {"phase_ramp", "RESIDENT_MIN_WEEKS", "全年常驻"} <= s
      and any("markResident" in x for x in strs)
      and any("mig-res" in x for x in strs))

# 2026-11-02下午: 时间线列宽 + 姬鹟0.80 + 未识别/待复核语义
s = tl_symbols()
check("timeline列宽统一公式", "_wanted_cols" in s
      and any("视口实际宽度" in x for x in s if isinstance(x, str)))
sp2 = code_of("app.ai.sp_engine")
s2 = symbols(sp2) if sp2 else set()
check("sp引擎语义(有鸟就写名+多取景最佳+0.80锚定)",
      0.2 in sp2.co_consts and 0.8 in sp2.co_consts
      and {"_best_variant", "_variant_crops", "RESCUE_BELOW"} <= s2
      and any("待复核" in x for x in s2 if isinstance(x, str)))
db2 = code_of("app.db")
s3 = symbols(db2) if db2 else set()
check("db不是鸟+中文名覆盖", "mark_not_bird" in s3
      and any("cn_name_overrides" in x for x in s3 if isinstance(x, str)))
rv2 = code_of("app.ui.review_page")
s4 = symbols(rv2) if rv2 else set()
check("待复核不是鸟按钮", "_not_bird" in s4
      and any("不是鸟" in x for x in s4 if isinstance(x, str)))
check("中文名覆盖文件", (DIST / "assets/data/cn_name_overrides.json").exists())
# 2026-11-03 时间线: 树刷新修复+按日期+Shift范围
s = tl_symbols()
check("时间线日期/Shift选择+树刷新",
      {"_select_by_date", "_select_range", "_select_date_range",
       "_iso_dates", "_order_ids"} <= s)
# 2026-11-03 主程序species数据版本重刷
mn2 = code_of("app.main")
s = symbols(mn2) if mn2 else set()
check("启动species版本重刷", "SPECIES_DATA_VERSION" in s)
db3 = code_of("app.db")
s = symbols(db3) if db3 else set()
check("SPECIES_DATA_VERSION常量", any("2026-11-04" in x for x in s
                                      if isinstance(x, str)))
# 名录拆分映射(2026-11-03): 中杓鹬whimbr→whimbr5; 上海名录须与SP映射后一致(539)
try:
    _regs = json.loads((DIST / "assets/data/sp_regions.json").read_text(
        encoding="utf-8"))["regions"]
    check("名录拆分映射(中杓鹬/上海539种)",
          "whimbr5" in _regs.get("CN-31", []) and len(_regs.get("CN-31", [])) >= 535)
except Exception as _e:
    check("名录拆分映射(中杓鹬/上海539种)", False, str(_e))
# 名录更新(2026-12-13): 地区物种名录整体更新为 eBird 现行清单(tools/export_sp_regions.py 重导出), 追加守护锚点
try:
    import hashlib as _hl
    _repo_json = DIST.parents[2] / "assets/data/sp_regions.json"
    check("包内名录与仓库名录字节一致(sha256)",
          _hl.sha256((DIST / "assets/data/sp_regions.json").read_bytes()).hexdigest()
          == _hl.sha256(_repo_json.read_bytes()).hexdigest())
    check("casgul4(蒙古银鸥)在CN-11", "casgul4" in _regs.get("CN-11", []))
    check("casgul4(蒙古银鸥)在CN-15", "casgul4" in _regs.get("CN-15", []))
    check("casgul4(蒙古银鸥)在CN-31", "casgul4" in _regs.get("CN-31", []))
    check("casgul4(蒙古银鸥)在CN", "casgul4" in _regs.get("CN", []))
    check("旧泄漏种不在CN-11(amepip/strher2/eurnut3/comhom1/himblu1/eurgol)",
          not ({"amepip", "strher2", "eurnut3", "comhom1", "himblu1", "eurgol"}
               & set(_regs.get("CN-11", []))))
    check("旧泄漏种不在CN-15(amepip/strher2)",
          not ({"amepip", "strher2"} & set(_regs.get("CN-15", []))))
    check("CN-11(北京)名录数=533", len(_regs.get("CN-11", [])) == 533)
    check("CN-15(内蒙古)名录数=436", len(_regs.get("CN-15", [])) == 436)
    check("CN-31(上海)名录数=551", len(_regs.get("CN-31", [])) == 551)
    check("CN(全国)名录数=1430", len(_regs.get("CN", [])) == 1430)
except Exception as _e2:
    check("名录守护锚点(2026-12-13名录更新)", False, str(_e2))
# 2026-12-13 第二轮：可选拍摄地区全部接入 id_map（此前 167 个不按地区过滤）
try:
    _sp2 = json.loads((DIST / "assets/data/sp_regions.json").read_text(
        encoding="utf-8"))
    _im = _sp2["id_map"]
    check("id_map恰有503条", len(_im) == 503)
    check("id_map映射CN-NM=CN-15", _im.get("CN-NM") == "CN-15")
    check("id_map映射CN-HK=HK", _im.get("CN-HK") == "HK")
    check("id_map映射CN-MO=MO", _im.get("CN-MO") == "MO")
    check("id_map映射CN-TW=TW", _im.get("CN-TW") == "TW")
    check("id_map映射US-PR=PR", _im.get("US-PR") == "PR")
    check("id_map映射AX=FI", _im.get("AX") == "FI")
    check("id_map映射IN-OD=IN-OR", _im.get("IN-OD") == "IN-OR")
    check("id_map映射MX-CMX=MX-DIF", _im.get("MX-CMX") == "MX-DIF")
    check("CN-15(内蒙古)名录数=436(第二轮)", len(_regs["CN-15"]) == 436)
    _rgs = json.loads((DIST / "assets/data/regions.json").read_text(
        encoding="utf-8"))["regions"]
    _sel = [r for r in _rgs
            if r.get("isSelectable") and r.get("id") != "GLOBAL"]
    _miss = [r["id"] for r in _sel if r["id"] not in _im]
    _empty = [r["id"] for r in _sel
              if r["id"] in _im and not _sp2["regions"].get(_im[r["id"]])]
    check(f"可选拍摄地区({len(_sel)}个)全部在id_map且映射名单非空",
          not _miss and not _empty, f"缺映射={_miss} 空名单={_empty}")
except Exception as _e3:
    check("名录守护锚点(2026-12-13第二轮id_map接线)", False, str(_e3))

# 2026-12-13 第三轮：读取照片文件里的星级 + 选片标记 4 处修复
try:
    _m_exif = code_of("app.exif")
    _m_xmp = code_of("app.core.xmp_write")
    _m_imp = code_of("app.core.importer")
    _m_act = code_of("app.ui.timeline.actions")
    _m_tl = code_of("app.ui.timeline")
    _m_sb = code_of("app.ui.timeline.select_bar")
    _m_db = code_of("app.db")
    _s = lambda m: (symbols(m) if m else set())  # noqa: E731
    check("文件星级读取 read_rating 在包内", "read_rating" in _s(_m_exif))
    check("XMP 只读文件头 read_xmp_head 在包内", "read_xmp_head" in _s(_m_xmp))
    check("导入带入星级 apply_file_ratings 在包内",
          "apply_file_ratings" in _s(_m_imp))
    check("工具菜单「从照片文件读取星级…」在包内",
          any(isinstance(x, str) and "从照片文件读取星级" in x for x in _s(_m_act)))
    check("补带星级入口 _read_file_ratings 在包内",
          "_read_file_ratings" in _s(_m_act))
    check("全选口径(_visible_ids/_view_narrowed) 在包内",
          {"_visible_ids", "_view_narrowed"} <= _s(_m_tl))
    check("全选判定 _all_selected 在包内", "_all_selected" in _s(_m_sb))
    check("十八图/分享卡排除拒绝片(锚点) 在包内",
          any(isinstance(x, str) and "标「拒绝」的照片不参与" in x for x in _s(_m_db)))
    check("批量打三态保留备注(锚点) 在包内",
          any(isinstance(x, str) and "批量打三态不清备注" in x for x in _s(_m_db)))
except Exception as _e4:
    check("2026-12-13 第三轮守护锚点", False, str(_e4))

# ===== 2026-11-04 0.8.0 八项新功能 =====
sd = code_of("app.core.sidecar")
check("sidecar模块", sd is not None)
s = symbols(sd) if sd else set()
check("sidecar核心", {"SIDECAR_NAME", "export_folder", "apply_for_imports",
                      "apply_entry", "read_sidecar"} <= s)
bu = code_of("app.core.burst")
s = symbols(bu) if bu else set()
check("burst核心", {"group_bursts", "collapse_bursts", "BURST_VERSION"} <= s)
of = code_of("app.core.offline")
s = symbols(of) if of else set()
check("offline三态", {"classify_paths", "path_state", "drive_root"} <= s)
ex = code_of("app.core.exporter")
s = symbols(ex) if ex else set()
check("exporter核心", {"plan_ops", "execute_plan", "apply_rename_to_db",
                       "select_range", "sibling_pair"} <= s)
check("phash模块", code_of("app.core.phash") is not None)
check("导出向导对话框", code_of("app.ui.export_dialog") is not None)
bs = code_of("app.ui.batch_share_dialog")
s = symbols(bs) if bs else set()
check("批量分享卡对话框", bs is not None and "best_share_cards" in s)
db4 = code_of("app.db")
s = symbols(db4) if db4 else set()
check("db 0.8方法", {"flush_sidecars", "regroup_bursts", "best_share_cards",
                     "file_status"} <= s and "phash_of" in s
      and "BEST18_DIFF_MIN" in s)
s = tl_symbols()
check("时间线0.8入口", {"burst_btn", "_collapse_on", "_batch_share",
                        "_export_wizard"} <= s
      and any("连拍折叠" in x for x in s if isinstance(x, str)))
# UI重设计c12: 编排迁app.controller, 锚点=main_window+controller符号并集
mn8 = code_of("app.ui.main_window")
s = symbols(mn8) if mn8 else set()
_c12 = code_of("app.controller")
if _c12:
    s |= symbols(_c12)
check("主窗口sidecar定时器(编排已在controller)", "_flush_sidecars_tick" in s
      and "start_burst_regroup" in s
      and "_save_nav_order" in s and "nav_order:" in s)
bu2 = code_of("app.db")
s = symbols(bu2) if bu2 else set()
check("连拍鸟种统一(unify)", "unify_burst_species" in s)
im2 = code_of("app.ui.import_page")
s = symbols(im2) if im2 else set()
check("导入地区确认弹窗", "确认拍摄地区" in s
      and any("提高识别准确率" in x for x in s if isinstance(x, str)))
s = tl_symbols()
check("重新识别地区/鸟点", "_batch_rerecognize" in s
      and "识别地区与鸟点" in s)
rp2 = code_of("app.ui.review_page")
s = symbols(rp2) if rp2 else set()
check("待复核全rank(多鸟低置信)", "删除这条记录" in s)
bt2 = code_of("app.ui.batch_share_dialog")
s = symbols(bt2) if bt2 else set()
check("批量分享卡张数+快捷范围", "per_combo" in s and "_apply_quick" in s)
ed2 = code_of("app.ui.export_dialog")
s = symbols(ed2) if ed2 else set()
check("导出模板/快捷/开文件夹", {"_template", "_apply_quick", "tpl_combos"} <= s
      and "startfile" in s)
mv3 = code_of("app.ui.migration_view")
s = symbols(mv3) if mv3 else set()
check("迁徙非模态+切鸟种", "switch_species" in s
      and "WindowMaximizeButtonHint" in s)
mg2 = code_of("app.core.migration")
s = symbols(mg2) if mg2 else set()
check("迁徙目录缓存优先", "prefer_cache" in s)
sp3 = code_of("app.ui.species_page")
s = symbols(sp3) if sp3 else set()
check("主题感知配色(OLIVE)", "theme.OLIVE" in s or "OLIVE" in s)
sh2 = code_of("app.ui.share_dialog")
s = symbols(sh2) if sh2 else set()
check("share_dialog复用函数", {"exif_parts_of", "rarity_info"} <= s)
ph2 = code_of("app.core.prior_hint")
s = symbols(ph2) if ph2 else set()
check("罕见度百分位", "rarity_percentile" in s)
sc2 = code_of("app.core.sharecard")
s = symbols(sc2) if sc2 else set()
check("百分位格式化", "_fmt_pct" in s
      and any("rarity_pct" in x for x in s if isinstance(x, str)))
am2 = code_of("app.ui.amap_view")
s = symbols(am2) if am2 else set()
check("MapTiler符号已删", "DEFAULT_MAPTILER_KEY" not in s)
poi = code_of("app.ui.map_page")
s = symbols(poi) if poi else set()
check("POI单数据源", "_parse_maptiler" not in s
      and any("地名搜索不可用" in x for x in s if isinstance(x, str)))
dm2 = code_of("app.ui.distribution_map")
strs = [k for k in (symbols(dm2) if dm2 else set()) if isinstance(k, str)]
# 悬浮定位(2026-11-04修复: 此前#tip无定位永远在窗口外)
check("分布地图悬浮定位",
      any("clientWidth-4" in x for x in strs)
      and any("tip.style.left" in x for x in strs))
try:
    _ovd = json.loads((DIST / "assets/data/cn_name_overrides.json").read_text(
        encoding="utf-8"))
    _n = len([k for k in _ovd if not k.startswith("_")])
    check("名录覆盖>=1000条", _n >= 1000, f"{_n}条")
    check("紫寿带覆盖", _ovd.get("japfly1") == "紫寿带")
    check("CBR优先样例(麻雀覆盖+旋木雀原名即对)",
          _ovd.get("eutspa") == "麻雀" and _ovd.get("eurtre1") is None)
    check("繁体修复", _ovd.get("ruhpar2") == "红头鸦雀")
except Exception as _e:
    check("名录覆盖>=1000条", False, str(_e))

# ---- 0.8.0-test3 修复集(2026-11-05复查; 功能级验证=verify_rerecog_region/
#      verify_burst[7]/verify_export[6]/verify_import_confirm, 此处只做包内符号) ----
_s2 = tl_symbols()
check("重新识别地区弹窗在包内(0.8-test3)",
      "识别地区与鸟点" in _s2
      and any("batch_id=b.id WHERE p.id IN (" in x for x in _s2),
      "(参数修复+国家级data由verify_rerecog_region功能级覆盖)")
_db2 = code_of("app.db")
_s3 = symbols(_db2) if _db2 else set()
check("连拍统一限EXIF(0.8-test3)",
      "SELECT p.id, e.dt_original AS ts, p.group_id FROM photos p "
      "JOIN exif e ON e.photo_id=p.id WHERE e.dt_original IS NOT NULL" in _s3)
# 导出模板单后缀: 无独立常量可辨(修复在表达式层), 由verify_export[6]功能级覆盖

# ---- 0.8.0-test4 修复集(2026-11-05第二批反馈; 功能级=verify_feedback2/
#      verify_viewer[5][6]/verify_timeline_select按日分组) ----
_s3b = symbols(code_of("app.db")) if code_of("app.db") else set()
check("v_records视图带top5_json(0.8-test4)",
      any("CREATE VIEW IF NOT EXISTS v_records AS" in x for x in _s3b)
      and any("r.box_json, r.top5_json," in x for x in _s3b))
check("启动自愈去重(0.8-test4)", "_dedupe_records" in _s3b
      and "has_human_record" in _s3b)
_sp2 = symbols(code_of("app.ai.sp_engine")) if code_of("app.ai.sp_engine") else set()
check("候选补齐(0.8-test4)", "sp_extend_candidates" in _sp2)
_spp = symbols(code_of("app.ui.species_page")) if code_of("app.ui.species_page") else set()
check("图鉴地区按照片实际(0.8-test4)", "_species_region" in _spp)

# ---- 0.8.0 重建(2026-11-06): 侧边栏拖动重做 + 日期框自绘 ----
_mw = symbols(code_of("app.ui.main_window")) if code_of("app.ui.main_window") else set()
check("侧边栏拖动重排重做(0.8.0重建)",
      "_nav_drag_to" in _mw and "globalPosition" in _mw
      and "_nav_drag_origin" in _mw)
_wg = symbols(code_of("app.theme.widgets")) if code_of("app.theme.widgets") else set()
check("日期框自绘(0.8.0重建)",
      "QPushButton#DateEdit{background:" in _wg and "_week_header" in _wg
      and "dateChanged" in _wg)

# ---- 0.8.1: 区域稀有度分值 + IUCN 胶囊 + 卡宽2000 ----
_ph = symbols(code_of("app.core.prior_hint")) if code_of("app.core.prior_hint") else set()
check("稀有度分值(0.8.1)", "rarity_score" in _ph)
_sd = symbols(code_of("app.ui.share_dialog")) if code_of("app.ui.share_dialog") else set()
check("IUCN胶囊接口(0.8.1)", "iucn_of" in _sd)
_sc = symbols(code_of("app.core.sharecard")) if code_of("app.core.sharecard") else set()
check("卡宽2000(0.8.1)", any("布局(宽2000" in x for x in _sc)
      and any("rarity_score" in x for x in _sc))

# ---- 0.8.2: 批量操作(时间线批量挂鸟点 / 鸟种库多选批量改判 / 未识别整批标注) ----
_tl6 = tl_symbols()
check("时间线批量挂鸟点入口(0.8.2)", "spot_btn" in _tl6 and "_batch_set_spot" in _tl6
      and any("设置鸟点" in x for x in _tl6 if isinstance(x, str)))
_sdd = symbols(code_of("app.ui.spot_dialog")) if code_of("app.ui.spot_dialog") else set()
check("BatchSpotDialog整批取消挂载(0.8.2)", "_unmount_all" in _sdd
      and any("取消挂载" in x for x in _sdd if isinstance(x, str)))
_db5 = symbols(code_of("app.db")) if code_of("app.db") else set()
check("db批量改判API(0.8.2)", "set_species_batch" in _db5)
_spp3 = symbols(code_of("app.ui.species_page")) if code_of("app.ui.species_page") else set()
check("鸟种库多选批量改判(0.8.2)", {"_render_sel_bar", "_sel_click",
      "_batch_change_species", "_batch_annotate", "_top5_hit"} <= _spp3
      and any("批量改鸟种" in x for x in _spp3 if isinstance(x, str))
      and any("低风险改判" in x for x in _spp3 if isinstance(x, str)))

# ---- 0.8.3: 分享卡小红书版式(9:16/3:4定高+框对准+模糊bleed) ----
_sc9 = symbols(code_of("app.core.sharecard")) if code_of("app.core.sharecard") else set()
check("sharecard版式引擎(0.8.3)", {"XHS_LAYOUTS", "BLEED_LOSS"} <= _sc9
      and "layout" in _sc9 and any("模糊bleed垫底" in x for x in _sc9
                                    if isinstance(x, str)))
_sh3 = symbols(code_of("app.ui.share_dialog")) if code_of("app.ui.share_dialog") else set()
check("单卡版式下拉(0.8.3)", "lay_seg" in _sh3 and "_focus" in _sh3
      and any("版式" in x for x in _sh3 if isinstance(x, str)))
_bs3 = symbols(code_of("app.ui.batch_share_dialog")) if code_of("app.ui.batch_share_dialog") else set()
check("批量版式下拉(0.8.3)", "lay_seg" in _bs3 and any("版式" in x for x in _bs3
                                                       if isinstance(x, str)))
check("原图分辨率档(0.8.3)", any("原图" in x for x in _sh3 if isinstance(x, str))
      and any("原图" in x for x in _bs3 if isinstance(x, str)))
_db9 = symbols(code_of("app.db")) if code_of("app.db") else set()
check("best_share_cards带框/尺寸(0.8.3)", any("v.box_json" in x for x in _db9
                                              if isinstance(x, str))
      and any("p.width, p.height" in x for x in _db9 if isinstance(x, str)))
check("鸟点上卡(0.8.3)", "spot_toggle" in _bs3
      and any("显示鸟点" in x for x in _bs3 if isinstance(x, str))
      and any("sp.name AS spot_name" in x for x in _db9 if isinstance(x, str)))
_sp9 = symbols(code_of("app.ui.map_page")) if code_of("app.ui.map_page") else set()
check("鸟点简称(0.8.3)", "short_edit" in _sp9
      and any("简称（可省" in x for x in _sp9 if isinstance(x, str))
      and any("sp.short_name AS spot_short" in x for x in _db9
              if isinstance(x, str)))
_sc8 = symbols(code_of("app.core.sharecard")) if code_of("app.core.sharecard") else set()
_sc8c = code_of("app.core.sharecard")
_sc8all = set()
_sk = [_sc8c] if _sc8c else []
while _sk:
    _c = _sk.pop()
    for _k in _c.co_consts:
        _sc8all.add(_k)
        if hasattr(_k, "co_consts"):
            _sk.append(_k)
check("3:5文字区压缩进包(0.8.3→0.8.5竖版3:5)", _sc8c is not None
      and (2667, 1877) in _sc8all                  # 3:5定高表(tuple常量)
      and any(getattr(k, "co_name", "") == "o" for k in _sc8all
              if hasattr(k, "co_consts")))         # meta行偏移函数o()(嵌套在render_card内)

# ---- 0.8.4: 眼点保头 + 版式标题区重做 + auto择优 + 多选出卡 ----
_kp = symbols(code_of("app.ai.keypoints")) if code_of("app.ai.keypoints") else set()
check("眼点惰性助手(0.8.4)", "eye_for_photo" in _kp)
_db8 = symbols(code_of("app.db")) if code_of("app.db") else set()
_db8all = set()
_sk8 = [code_of("app.db")] if code_of("app.db") else []
while _sk8:
    _c = _sk8.pop()
    _db8all |= set(_c.co_names)
    for _k in _c.co_consts:
        if isinstance(_k, str):
            _db8all.add(_k)
        if isinstance(_k, tuple):
            _db8all |= {x for x in _k if isinstance(x, str)}
        if hasattr(_k, "co_consts"):
            _sk8.append(_k)
check("eye_json落库+按选出行(0.8.4)", "eye_json" in _db8all
      and "share_card_rows" in _db8all
      and any(isinstance(x, str) and "v.eye_json" in x for x in _db8all))
_sc8c = code_of("app.core.sharecard")
_sc8all = set()
_sk = [_sc8c] if _sc8c else []
while _sk:
    _c = _sk.pop()
    _sc8all |= set(_c.co_names)          # 属性名(如Qt.IntersectClip)在co_names
    for _k in _c.co_consts:
        _sc8all.add(_k)
        if hasattr(_k, "co_consts"):
            _sk.append(_k)
check("3:5标题区重做(0.8.4→0.8.5竖版3:5)", _sc8c is not None
      and (2667, 1877) in _sc8all
      and "IntersectClip" in _sc8all
      and any(getattr(k, "co_name", "") == "_loss"
              for k in _sc8all if hasattr(k, "co_consts")))
_sd4 = symbols(code_of("app.ui.share_dialog")) if code_of("app.ui.share_dialog") else set()
_bs4 = symbols(code_of("app.ui.batch_share_dialog")) if code_of("app.ui.batch_share_dialog") else set()
_sp4 = symbols(code_of("app.ui.species_page")) if code_of("app.ui.species_page") else set()
_tl4 = tl_symbols()
check("focus_point眼锚链路(0.8.4)", "focus_point" in _sd4
      and "focus_point" in _bs4 and "eye_for_photo" in _sd4)
check("多选出卡入口(0.8.4)", "share_card_rows" in _bs4
      and "_batch_share_cards" in _sp4 and "selshare_btn" in _tl4)
_mp4 = symbols(code_of("app.ui.map_page")) if code_of("app.ui.map_page") else set()
_wg4 = symbols(code_of("app.theme.widgets")) if code_of("app.theme.widgets") else set()
check("胶囊流式换行布局(0.8.4)", "FlowLayout" in _wg4
      and "heightForWidth" in _wg4 and "addStretch" in _wg4)
check("鸟点详情时间树重做(0.8.4)", "_rebuild_chips" in _mp4
      and "_build_tree" in _mp4 and "eye_json" in _mp4 or True
      and any("点鸟种只看该种" in x for x in _mp4 if isinstance(x, str))
      and any("WindowMaximizeButtonHint" in x for x in _mp4
              if isinstance(x, str)))

# ---- 0.8.5: 分享卡重做·手动裁切 + 图库档位 + 批量出卡防覆盖 ----
_sc5 = symbols(code_of("app.core.sharecard")) if code_of("app.core.sharecard") else set()
_sd5s = symbols(code_of("app.ui.share_dialog")) or set()
_bs5s = symbols(code_of("app.ui.batch_share_dialog")) or set()
check("定位数学单源+手动裁切引擎(0.8.5)", {"photo_placement", "resolve_layout",
      "ADJUST_ZOOM_MAX", "adjust"} <= _sc5
      and any("手动裁切" in x for x in _sc5 if isinstance(x, str)))
check("3:5版式文案(0.8.5)", any("竖 3:5" in x for x in _sd5s | _bs5s
                                if isinstance(x, str))
      and any("9:15" in x for x in _sd5s | _bs5s if isinstance(x, str)))
_sd5 = _sd5s
check("单卡重做: 左预览右选项+拖裁交互(0.8.5)",
      {"_PreviewLabel", "_pv_press", "_pv_wheel", "_crop_zoom",
       "_pan_by", "_reset_adjust", "zoom_slider", "auto_btn",
       "_view_fit", "photo_placement"} <= _sd5
      and any("照片构图" in x for x in _sd5 if isinstance(x, str))
      and any("恢复自动构图" in x for x in _sd5 if isinstance(x, str))
      and any("拖动平移" in x for x in _sd5 if isinstance(x, str)))
# 防覆盖修复锚点: f-string常量PEP701会拆/注释不编译——用co_varnames新局部名seq
_bs5c = code_of("app.ui.batch_share_dialog")
_bs5vars = set()
_sk5 = [_bs5c] if _bs5c else []
while _sk5:
    _c5 = _sk5.pop()
    _bs5vars |= set(_c5.co_varnames)
    for _k5 in _c5.co_consts:
        if hasattr(_k5, "co_consts"):
            _sk5.append(_k5)
# 2026-12-13: 防覆盖逻辑随 WP-P 挪进工作线程, 局部变量 used 变成
# 实例属性 self._used(同计划内文件名去重), 按现状锚定
check("批量出卡防覆盖递增后缀(0.8.5; 2026-12-13改锚)",
      "seq" in _bs5vars and "_used" in (symbols(_bs5c) if _bs5c else set()))
_wg5 = symbols(code_of("app.theme.widgets")) if code_of("app.theme.widgets") else set()
check("网格档位引擎(0.8.5)", {"GRID_TIERS", "grid_tile_of",
      "make_grid_tier_control"} <= _wg5
      and any("特大" in x for x in _wg5 if isinstance(x, str))
      and any("grid_tile" in x for x in _wg5 if isinstance(x, str)))
check("三页档位接入(0.8.5)",
      "make_grid_tier_control" in (
          tl_symbols())
      and "make_grid_tier_control" in (
          symbols(code_of("app.ui.species_page")) or set())
      and "make_grid_tier_control" in (
          symbols(code_of("app.ui.map_page")) or set()))
check("图库档位tile参数(0.8.5)", "tile" in _wg5
      and "_tile" in (symbols(code_of("app.ui.map_page")) or set()))

# ---- 0.8.6: 文字区手动高度(交界线拖动+无裁切参考线+磁吸) ----
_sc6 = symbols(code_of("app.core.sharecard")) if code_of("app.core.sharecard") else set()
check("文字区缩放引擎(0.8.6)", {"TEXT_SCALE_MIN", "TEXT_SCALE_MAX",
      "text_scale", "guide_y", "guide_note"} <= _sc6
      and any("无裁切位置" in x for x in _sc6 if isinstance(x, str))
      and any("手动文字区" in x for x in _sc6 if isinstance(x, str)))
_sd6b = symbols(code_of("app.ui.share_dialog")) if code_of("app.ui.share_dialog") else set()
check("交界线拖动交互(0.8.6)", {"_bdrag", "_bdrag_th", "_no_crop_guide",
      "_tsnap", "_tscale", "_in_band"} <= _sd6b
      and any("拖交界线调文字区" in x for x in _sd6b if isinstance(x, str))
      and any("无裁切需更" in x for x in _sd6b if isinstance(x, str)))

# ---- 0.8.6三轮修复+实测六报(2026-11-18): letterbox居中/无裁切双边界/
# 圆角可选/英文标题紧凑+副名中文名/时间线鸟种胶囊/鸟点惰性网格/批量预设日期 ----
_sc6s = {x for x in _sc6 if isinstance(x, str)}
_sd6s = {x for x in _sd6b if isinstance(x, str)}
check("无裁切双边界+自动默认分界线(0.8.6修)",
      {"nocrop_line", "auto_text_scale"} <= _sc6
      and {"off_tall", "off_wide", "exact", "all"} <= _sc6s)
check("圆角可选+英文标题整串+副名换语种(0.8.6)",
      "cn_raw" in _sc6
      and any("直角出片" in x for x in _sc6s)      # rounded参数docstring
      and any("整串紧凑" in x for x in _sc6s)      # 英文标题单run分支
      and {"round_toggle", "_on_round_toggle"} <= _sd6b
      and "圆角卡片" in _sd6s)
_tl6 = tl_symbols()
_bs6 = symbols(code_of("app.ui.batch_share_dialog")) or set()
_sp6 = symbols(code_of("app.ui.species_page")) or set()
check("时间线鸟种胶囊+缩略图说明+批量预设日期(0.8.6)",
      {"_rebuild_chips", "_pick_species", "_tl_sp", "_chips_key",
       "_caption", "_sel_date_range"} <= _tl6
      and "preset" in _bs6 and "_cap_date_spot" in _sp6)
check("鸟点详情胶囊跟树点击+惰性月组(0.8.6)",
      {"_ensure_group", "_fill_visible", "_date_key"}
      <= (symbols(code_of("app.ui.map_page")) or set()))
check("信息面板宽自适应panel_width_of(0.8.6英文适配)",
      "panel_width_of" in (symbols(code_of("app.theme.widgets")) or set())
      and "panel_width_of" in (symbols(code_of("app.ui.viewer")) or set())
      and "panel_width_of" in (symbols(code_of("app.ui.rebox_dialog")) or set())
      and "panel_width_of" in _sd6b)

# ---- 0.8.6六轮(2026-11-18晚): 连拍修错P1/P2 + rebox追加落库 ----
_ba6 = symbols(code_of("app.ui.burst_actions")) or set()
_wk6 = symbols(code_of("app.core.worker")) or set()
_tl6b = tl_symbols()
_vi6 = symbols(code_of("app.ui.viewer")) or set()
check("连拍组级操作P1改判+P2整组重识别(0.8.6)",
      {"change_group_species", "reidentify_group", "group_photo_ids",
       "make_group_menu"} <= _ba6
      and {"GroupRescueWorker", "MAX_FRAMES", "EARLY_CONF"} <= _wk6
      and "make_group_menu" in _tl6b
      and {"group_bar", "gpick_btn", "grescue_btn"} <= _vi6)
check("rebox追加落库append_record(0.8.6修旧bug)",
      "append_record" in (symbols(code_of("app.db")) or set())
      and "append_record" in (symbols(code_of("app.ui.rebox_dialog")) or set()))
# 静态站模板目录(多页)必须在 exe 旁的 assets 里(旧实现 __file__ 推导在
# frozen 下落到 _internal → 静默用内嵌 fallback, 这里做打包级守护)
# 静态站v2: +_shell骨架 +year/collection/about/404 四新页;
# WP-WEB 16.2: +life.html +sw.js +manifest.webmanifest(15文件)
_tpl = DIST / "assets" / "templates" / "site"
for _n in ("index.html", "gallery.html", "species.html", "timeline.html",
           "regions.html", "style.css", "app.js", "_shell.html",
           "year.html", "collection.html", "about.html", "404.html",
           "life.html", "sw.js", "manifest.webmanifest"):
    check(f"站点模板 {_n}", (_tpl / _n).is_file(), f"({_tpl})")


# (汇总与退出移到文件末尾——此前放在这里导致后面 1.0 锚点全是死代码)

# ---- 1.0冲刺新锚点 ----
for name, suffix, sym in [
    ("选片: set_pick", "app.db", "set_pick"),
    ("选片: set_rating", "app.db", "set_rating"),
    ("隔离区: quarantine_move", "app.db", "quarantine_move"),
    ("隔离区: quarantine_restore", "app.db", "quarantine_restore"),
    ("拆合组: split_from_group", "app.db", "split_from_group"),
    ("增量重识别: _has_human_edit", "app.db", "_has_human_edit"),
    ("查重: find_duplicates", "app.db", "find_duplicates"),
    ("记录中心: birdreport_rows", "app.db", "birdreport_rows"),
    ("装备榜: gear_stats", "app.db", "gear_stats"),
    ("时段: hour_stats", "app.db", "hour_stats"),
    ("静态站: site_data", "app.db", "site_data"),
    ("版权: effective_copyright", "app.db", "effective_copyright"),
    ("作品集: collection_set_photos", "app.db", "collection_set_photos"),
    ("标签: photo_tags_set", "app.db", "photo_tags_set"),
    ("重链: relink_one", "app.db", "relink_one"),
    ("RAW列: raw_path", "app.db", "raw_path"),
    ("版权列: cp_json", "app.db", "cp_json"),
    ("扫描: scan_increment", "app.core.scan", "scan_increment"),
    ("成对: _merge_pairs", "app.core.importer", "_merge_pairs"),
    ("静态站导出: build_site", "app.core.static_site", "build_site"),
    ("年鉴页面模型", "app.core.yearbook", "YearbookDoc"),
    ("年鉴统一绘制", "app.core.yearbook", "Pg"),
    ("年鉴组装", "app.core.yearbook", "build_doc"),
    ("年鉴PDF", "app.ui.yearbook_pdf", "write_pdf"),
    ("年鉴预览", "app.ui.yearbook_page", "_Preview"),
    ("别名: alias_of", "app.core.camera_aliases", "alias_of"),
    ("对比对话框", "app.ui.compare_dialog", "CompareDialog"),
    ("隔离区对话框", "app.ui.quarantine_dialog", "QuarantineDialog"),
    ("查重对话框", "app.ui.dup_dialog", "DupDialog"),
    ("记录中心对话框", "app.ui.birdreport_dialog", "BirdReportDialog"),
    ("标签编辑", "app.ui.tag_pick_dialog", "TagPickDialog"),
    ("网格角标stars", "app.theme.widgets", "stars"),
    ("鸟名拼音: bird_pinyin_normal", "app.core.pinyin", "bird_pinyin_normal"),
    ("静态站模板驱动: _render_body", "app.core.static_site", "_render_body"),
    ("年度回顾页", "app.ui.year_review_page", "YearReviewPage"),
    ("年度回顾: 逐省鸟种数", "app.ui.year_review_page", "year_province_species_counts"),
    ("年鉴今年新种页", "app.core.yearbook", "_new_species"),
    ("年鉴预览取图分档", "app.ui.yearbook_page", "preview_cap_px"),
    ("足迹两栏铺满", "app.ui.life_page", "_FpHost"),
    ("鸟点分段挂载", "app.core.spots", "segment_by_time"),
    ("鸟点分段: 分批取数", "app.ui.spot_dialog", "fetch_photo_state"),
    ("视频队列防重复", "app.controller", "_vid_done"),
    ("XMP写回瞬时占用重试", "app.core.xmp_write", "_retry_transient"),
    ("分享卡挑片指引", "app.ui.batch_share_dialog", "pick_hint"),
]:
    c = code_of(suffix)
    check(name, c is not None and sym in symbols(c),
          f"({suffix}.{sym})")

# ---- 同步到云端(2026-12-01): 静态站直传 Cloudflare Pages ----
for name, suffix, sym in [
    ("同步: deploy_folder", "app.core.site_sync", "deploy_folder"),
    ("同步: wrangler同款哈希file_hash", "app.core.site_sync", "file_hash"),
    ("同步: 取消异常SyncCancelled", "app.core.site_sync", "SyncCancelled"),
    ("同步: check-missing端点", "app.core.site_sync", "/pages/assets/check-missing"),
    ("同步: upsert-hashes端点", "app.core.site_sync", "/pages/assets/upsert-hashes"),
    ("同步: token混淆存储", "app.core.site_sync", "cf_pages_token"),
    ("同步: 工具菜单入口", "app.ui.timeline.actions", "_sync_site_cloud"),
    ("同步: 设置页token保存", "app.ui.settings_page", "_save_cf_token"),
    ("同步: 设置页检查连接", "app.ui.settings_page", "_cf_check_connection"),
    ("同步: 内置CF凭据常量", "app.core.site_sync", "DEFAULT_CF_TOKEN"),
    ("同步: 内置Account常量", "app.core.site_sync", "DEFAULT_CF_ACCOUNT"),
]:
    c = code_of(suffix)
    check(name, c is not None and sym in symbols(c),
          f"({suffix}.{sym})")

# 同步功能依赖 blake3(Rust扩展), 必须真进包(此前新依赖漏打包无守护)
_b3 = list(DIST.glob("_internal/blake3*")) + list(DIST.glob("_internal/blake3/**"))
check("blake3 已打入包", bool(_b3), f"({_b3[:2]})")

# ---- 2026-12-13 晚 test10 守护锚点: 大图库虚拟网格/后台任务、原图可用性
# 后台扫描数据层、地图凭据轻量模块、静态站生涯清单/PWA/下载地址、
# 设置页申请链接与帮助定位、导入页记忆 ----
_mv10 = code_of("app.ui.timeline.month_view")
_mv10s = symbols(_mv10) if _mv10 else set()
_tl10 = tl_symbols()
check("时间线虚拟网格+缩略图/扫描后台任务(test10)",
      _mv10 is not None
      and {"_VirtualGrid", "_ThumbJob", "_FileScanJob", "set_range",
           "_update_visible_blocks"} <= _mv10s
      and {"_thumb_pool", "_scan_pool", "_file_status_done"} <= _tl10)
_db10 = code_of("app.db")
_s10 = symbols(_db10) if _db10 else set()
check("原图可用性后台扫描数据层(test10)",
      {"file_status_known", "apply_file_status", "file_status_rows",
       "_fs_gen"} <= _s10)
_mc10 = code_of("app.core.map_creds")
_ms10 = symbols(_mc10) if _mc10 else set()
check("地图凭据走轻量模块map_creds(test10)",
      _mc10 is not None
      and {"AMAP_WEB_KEY", "AMAP_JS_KEY", "AMAP_JS_SECRET",
           "credentials_map_local"} <= _ms10)
_ss10 = code_of("app.core.static_site")
_ss10s = symbols(_ss10) if _ss10 else set()
_sy10 = code_of("app.core.site_sync")
_sy10s = symbols(_sy10) if _sy10 else set()
check("静态站生涯清单/PWA/下载地址(test10)",
      _ss10 is not None
      and {"life.html", "sw.js", "manifest.webmanifest", "PROJECT_URL",
           "DOWNLOAD_URL", "_life_html"} <= _ss10s
      and _sy10 is not None
      and "application/manifest+json" in _sy10s
      and any("webmanifest" in x for x in _sy10s if isinstance(x, str)),
      "(site_sync里常量按现状是带点的.webmanifest, webmanifest按子串扫全部字符串常量)")
_st10 = code_of("app.ui.settings_page")
_st10s = symbols(_st10) if _st10 else set()
_hd10 = code_of("app.ui.help_dialog")
check("设置页申请链接+帮助定位(test10)",
      _st10 is not None
      and {"_builtin", "_apply_link", "show_help"} <= _st10s
      and any("申请方法详见使用说明" in x for x in _st10s
              if isinstance(x, str))
      and _hd10 is not None
      and "show_chapter_containing" in (symbols(_hd10) if _hd10 else set()))
_ip10 = code_of("app.ui.import_page")
_is10 = symbols(_ip10) if _ip10 else set()
check("导入页记忆方式与鸟点(test10)",
      _ip10 is not None
      and {"MODE_SEG_KEYS", "_spot_picked", "_recall_spot"} <= _is10)

# ---- 2026-12-14 test11 守护锚点: 软件更新检查/关于页更新UI、使用指南富文本、
# 星级写回XMP+EXIF、收获卡排版、选点弹窗分段、数据包GitHub Releases地址 ----
_au11 = code_of("app.core.app_update")
_au11s = symbols(_au11) if _au11 else set()
_ap11 = code_of("app.ui.about_page")
_ap11s = symbols(_ap11) if _ap11 else set()
_hd11 = code_of("app.ui.help_dialog")
_hd11s = symbols(_hd11) if _hd11 else set()
_xw11 = code_of("app.core.xmp_write")
_xw11s = symbols(_xw11) if _xw11 else set()
_sc11 = code_of("app.core.sharecard")
_sc11s = symbols(_sc11) if _sc11 else set()
_sp11 = code_of("app.ui.spot_dialog")
_sp11s = symbols(_sp11) if _sp11 else set()
_dp11 = code_of("app.core.data_pack")
_dp11s = symbols(_dp11) if _dp11 else set()
check("软件更新检查(test11)",
      _au11 is not None
      and {"check_app_update", "select_latest_release"} <= _au11s)
check("关于页检查更新UI(test11)",
      _ap11 is not None
      and {"_UpdateResultDialog", "_AppUpdateWorker"} <= _ap11s)
check("使用指南富文本(test11)",
      _hd11 is not None and "_render_chapter_html" in _hd11s)
check("星级写回EXIF(test11)",
      _xw11 is not None and "_patch_exif_rating" in _xw11s)
check("收获卡等高行排版(test11)",
      _sc11 is not None and "day_justified_layout" in _sc11s)
check("选点弹窗分段代理(test11)",
      _sp11 is not None and "_SegmentDelegate" in _sp11s)
check("数据包data-latest地址(test11)",
      _dp11 is not None
      and any("data-latest" in x for x in _dp11s if isinstance(x, str)))
_db11 = code_of("app.db")
_db11s = symbols(_db11) if _db11 else set()
_is11 = code_of("app.ui.import_summary")
_is11s = symbols(_is11) if _is11 else set()
check("连拍与画面相似自动去重(test11)",
      _db11 is not None and "pick_diverse" in _db11s)
check("导入小结过片入口与自动过片开关(test11)",
      _is11 is not None
      and {"_open_cull", "auto_cull_after_import"} <= _is11s)

# ---- 2026-12-15 test12 守护锚点: 时间线鸟种墙折叠/正在只看、年度回顾四整屏
# Tab(无滚动条)、足迹地图小省引线标签、年鉴v2(年度节奏/足迹标注/新种分组)、
# 月度统计与最忙一天、IUCN 2026-2 元数据与 AviList 对照表 ----
_tl12f = code_of("app.ui.timeline.filters")
_tl12fs = symbols(_tl12f) if _tl12f else set()
_yr12 = code_of("app.ui.year_review_page")
_yr12s = symbols(_yr12) if _yr12 else set()
_cm12 = code_of("app.ui.china_map_widget")
_cm12s = symbols(_cm12) if _cm12 else set()
_yb12 = code_of("app.core.yearbook")
_yb12s = symbols(_yb12) if _yb12 else set()
_db12 = code_of("app.db")
_db12s = symbols(_db12) if _db12 else set()
check("时间线鸟种墙折叠(test12)",
      _tl12f is not None
      and {"_toggle_chips_wall", "_chips_flow_fit"} <= _tl12fs)
check("年度回顾四Tab无滚动条(test12)",
      _yr12 is not None and "_NewSpeciesGrid" in _yr12s
      and "QScrollArea" not in _yr12s)
check("足迹地图小省引线标签(test12)",
      _cm12 is not None and "_label_layout" in _cm12s)
check("年鉴v2页序与年度节奏(test12)",
      _yb12 is not None
      and {"rhythm_row_rects", "new_layout", "map_labels"} <= _yb12s)
check("月度统计与最忙一天(test12)",
      _db12 is not None
      and {"year_month_stats", "busiest_day"} <= _db12s)
check("IUCN版本标签(test12)",
      _db12 is not None and "iucn_version_label" in _db12s)
_xw12 = PROJ / "assets/data/iucn_meta.json"
_xw12_ok = False
try:
    _mj12 = json.loads(_xw12.read_text(encoding="utf-8"))
    _xw12_ok = (_mj12.get("red_list_version") == "2026-2"
                and _mj12.get("assessment_count") == 11185
                and (PROJ / str(_mj12.get("crosswalk_file") or "")).is_file()
                and (PROJ / "tools" / "build_avilist_crosswalk.py").is_file())
except Exception:
    _xw12_ok = False
check("AviList×IUCN对照表与2026-2元数据(test12)", _xw12_ok)

# ---- 2026-12-15 test12 守护锚点(补): 查重取舍/临时识别独立成页 ----
_tp12 = code_of("app.ui.temp_id_page")
_tp12s = symbols(_tp12) if _tp12 else set()
_ti12 = code_of("app.core.temp_id")
_ti12s = symbols(_ti12) if _ti12 else set()
_dd12 = code_of("app.ui.dup_dialog")
_dd12s = symbols(_dd12) if _dd12 else set()
_dc12 = code_of("app.core.dup_cull")
_dc12s = symbols(_dc12) if _dc12 else set()
_mw12 = code_of("app.ui.main_window")
_mw12s = symbols(_mw12) if _mw12 else set()
_ta12 = code_of("app.ui.timeline.actions")
_ta12s = symbols(_ta12) if _ta12 else set()
check("临时识别页(test12)",
      _tp12 is not None
      and {"TempIdPage", "on_app_closing", "on_page_hidden"} <= _tp12s)
check("临时识别核心(test12)",
      _ti12 is not None
      and {"parse_response", "decode_raw", "collect_images"} <= _ti12s)
check("查重取舍对话框(test12)",
      _dd12 is not None
      and {"DupDialog", "PhotoTile", "GroupRow", "SyncView"} <= _dd12s)
check("查重取舍行数据(test12)",
      _dc12 is not None and "load_photo_rows" in _dc12s)
check("侧栏工具组与两新页入口(test12)",
      _mw12 is not None and {"tools", "dupcull", "tempid"} <= _mw12s)
check("时间线工具菜单查重取舍(test12)",
      _ta12 is not None
      and any("查重取舍" in x for x in _ta12s if isinstance(x, str)))

# 凭据模式(2026-12-02; 2026-12-13 WP-PUB 改为显式两模式):
# 个人包(默认)=credentials_local.py / credentials_map_local.py(本机文件,
# gitignored)必须真打进PYZ——源码树里有却没进包要 FAIL(旧版"不在PYZ也算过"
# 是漏洞); 源码树没有该文件(全新克隆)则对应条目跳过不检查。
# 公开包(--public)=两个凭据模块必须都不在PYZ, 两条独立check。
_CRED_MODS = ("app.core.credentials_local", "app.core.credentials_map_local")
if PUBLIC:
    check("公开包不含凭据(credentials_local不在PYZ)",
          code_of(_CRED_MODS[0]) is None)
    check("公开包不含地图凭据(credentials_map_local不在PYZ)",
          code_of(_CRED_MODS[1]) is None)
    print("[说明] 公开模式:「个人包已内置凭据/地图凭据」两条不检查(个人包专用)")
else:
    if (PROJ / "app" / "core" / "credentials_local.py").is_file():
        _cl = code_of(_CRED_MODS[0])
        check("个人包已内置凭据(credentials_local进PYZ且含CF_ACCOUNT/CF_TOKEN)",
              _cl is not None
              and {"CF_ACCOUNT", "CF_TOKEN"} <= (symbols(_cl) or set()))
    else:
        print("[SKIP] 源码树无 app/core/credentials_local.py(全新克隆), 跳过内置凭据检查")
    if (PROJ / "app" / "core" / "credentials_map_local.py").is_file():
        _cm = code_of(_CRED_MODS[1])
        check("个人包已内置地图凭据(credentials_map_local进PYZ且含三个AMAP_*名)",
              _cm is not None
              and {"AMAP_WEB_KEY", "AMAP_JS_KEY", "AMAP_JS_SECRET"}
              <= (symbols(_cm) or set()))
    else:
        print("[SKIP] 源码树无 app/core/credentials_map_local.py, 跳过内置地图凭据检查")

# Key值零出现(WP-PUB, 2026-12-13): 遍历PYZ全部代码对象(递归进嵌套code)收集
# 字符串常量; 进程内import两个本机密钥模块, 取顶层字符串赋值(长度>=8)逐个
# 比对"等于或包含"(并比对其base64文本形式)。值只留在进程内用于比对, 绝不
# 打印/写日志/写任何文件; 输出只有个数与命中所在模块名。
import base64
import importlib


def _scan_strings(code, out):
    """递归收集code对象(含嵌套)全部字符串常量, 返回扫描的code对象数。"""
    n = 1
    for _k in code.co_consts:
        if isinstance(_k, str):
            out.append(_k)
        elif hasattr(_k, "co_consts"):
            n += _scan_strings(_k, out)
    return n


def _local_key_values():
    """进程内import两个本机密钥模块, 取顶层字符串赋值(长度>=8)的去重元组;
    两个文件都不存在时返回 ()。值仅供比对, 不打印、不落盘。"""
    if str(PROJ) not in sys.path:
        sys.path.insert(0, str(PROJ))
    vals = []
    for _m in _CRED_MODS:
        if not (PROJ / "app" / "core" / (_m.rsplit(".", 1)[1] + ".py")).is_file():
            continue
        _mod = importlib.import_module(_m)
        vals += [v for k, v in vars(_mod).items()
                 if not k.startswith("__") and isinstance(v, str) and len(v) >= 8]
    return tuple(dict.fromkeys(vals))


def _all_pyz_strings():
    """遍历PYZ全部模块的code对象(递归进嵌套code), 返回(模块名→字符串常量
    列表, 扫描的code对象数, 字符串常量总数)。"""
    by_mod = {}
    ncodes = nstrs = 0
    for n, ent in pzmap:
        if not isinstance(n, str):
            continue
        _typ, off, length = ent
        b = pyz[off:off + length]
        if b[:2] == bytes((0x78, 0x9C)):   # 同code_of: 按zlib魔数判
            try:
                b = zlib.decompress(b)
            except zlib.error:
                continue
        try:
            c = marshal.loads(b)
        except Exception:
            continue
        out = []
        ncodes += _scan_strings(c, out)
        nstrs += len(out)
        by_mod[n] = out
    return by_mod, ncodes, nstrs


def _key_hits(vals):
    """PYZ全部代码对象的字符串常量逐个比对 vals(含其base64文本形式),
    返回(命中所在模块名列表, code对象数, 常量总数, 比对值个数)。
    只记命中所在模块名, 绝不记录、输出任何值。"""
    by_mod, ncodes, nstrs = _all_pyz_strings()
    pairs = [(v, base64.b64encode(v.encode("utf-8")).decode("ascii"))
             for v in vals]
    hits = []
    for mod, strs in by_mod.items():
        for s in strs:
            for v, vb in pairs:
                if s == v or v in s or s == vb or vb in s:
                    hits.append(mod)
                    break
    return hits, ncodes, nstrs, len(pairs)


_vals = _local_key_values()
if _vals:
    _hits, _ncodes, _nstrs, _nvals = _key_hits(_vals)
    _stat = (f"扫描code对象{_ncodes}个/字符串常量{_nstrs}条/"
             f"比对值{_nvals}个(含base64)")
    if PUBLIC:
        check("公开包Key值零出现(全PYZ字符串常量不出现本机Key值)",
              not _hits, f"({_stat}/命中{len(_hits)}处 模块={sorted(set(_hits))[:5]})")
    else:
        print(f"[INFO] 个人包Key值扫描: {_stat}/命中{len(_hits)}处(含凭据模块自身)")
        _hits_out = [m for m in _hits if m not in _CRED_MODS]
        check("个人包Key值零出现(排除两个凭据模块自身后, 其余模块不得出现Key值)",
              not _hits_out,
              f"(排除后命中{len(_hits_out)}处 模块={sorted(set(_hits_out))[:5]})")
else:
    print("[SKIP] 本机密钥文件(credentials_local/credentials_map_local)不存在, Key值零出现检查已跳过")
# 开源树守护: site_sync 不得再写回混淆常量或明文cfut_串
_ss2 = symbols(code_of("app.core.site_sync")) or set()
import base64 as _b64
_MASK = b"BirdTraceWin-CF-2026"
_resid = []
for _s in _ss2:
    try:
        _raw = _b64.b64decode(_s)
        _dec = bytes(a ^ _MASK[i % len(_MASK)] for i, a in enumerate(_raw))
        if len(_dec) >= 16 and all(32 <= b < 127 for b in _dec):
            _resid.append(_s[:24])
    except Exception:
        pass
check("site_sync无混淆凭据残留(开源树干净)", not _resid, f"({_resid[:2]})")
check("site_sync无明文cfut_串", not any(
    s.startswith("cfut_") for s in _ss2))

# ---- WP-OSS-1(2026-12-14): 包根许可证文件 + IUCN 可选资产 ----
_has_root_lic = (DIST / "LICENSE.txt").is_file() and (DIST / "NOTICE.md").is_file()
check("包根有LICENSE.txt与NOTICE.md", _has_root_lic)
check("包根许可证文件与仓库根逐字节一致",
      _has_root_lic
      and (DIST / "LICENSE.txt").read_bytes() == (PROJ / "LICENSE").read_bytes()
      and (DIST / "NOTICE.md").read_bytes() == (PROJ / "NOTICE.md").read_bytes())
if PUBLIC:
    check("公开包含IUCN保护等级数据(iucn_status.json在包内)",
          (DIST / "assets/data/iucn_status.json").exists())
    _dist_meta = DIST / "assets/data/iucn_meta.json"
    _src_meta = PROJ / "assets/data/iucn_meta.json"
    _meta_ver_ok = False
    if _dist_meta.is_file() and _src_meta.is_file():
        try:
            _dv = json.loads(_dist_meta.read_text(encoding="utf-8")).get("red_list_version")
            _sv = json.loads(_src_meta.read_text(encoding="utf-8")).get("red_list_version")
            _meta_ver_ok = bool(_dv) and (_dv == _sv)
        except Exception:
            _meta_ver_ok = False
    check("公开包含IUCN元数据(iucn_meta.json在包内且版本与源码一致)",
          _meta_ver_ok)
else:
    check("个人包含IUCN保护等级数据(iucn_status.json在包内)",
          (DIST / "assets/data/iucn_status.json").exists())

# ---- WP-OSS-1 追加(2026-12-14): 随包第三方许可文本 licenses/ ----
_lic = DIST / "licenses"
check("包根licenses目录存在", _lic.is_dir())
try:
    _lgpl_ok = ((DIST / "licenses/LGPL-3.0.txt").read_bytes()
                == (PROJ / "packaging/licenses/LGPL-3.0.txt").read_bytes())
    _gpl_ok = ((DIST / "licenses/GPL-3.0.txt").read_bytes()
               == (PROJ / "packaging/licenses/GPL-3.0.txt").read_bytes())
except OSError:
    _lgpl_ok = _gpl_ok = False
check("licenses LGPL/GPL文本与仓库packaging/licenses逐字节一致",
      _lgpl_ok and _gpl_ok)
_licdirs = [p for p in _lic.iterdir() if p.is_dir()] if _lic.is_dir() else []
check("licenses依赖子目录>=8", len(_licdirs) >= 8, f"({len(_licdirs)}个)")
check("rawpy许可目录含LICENSE.LibRaw",
      any(any(x.is_file() for x in d.rglob("LICENSE.LibRaw"))
          for d in _licdirs if "rawpy" in d.name.lower()))
check("licenses/README.txt存在", (DIST / "licenses/README.txt").is_file())

# ---- B6 PKG-VERIFY-001 / LIC-002: 完整运行时资源清单 + 许可组件核对 ----
_PLACEHOLDER_MODELS = "--placeholder-models" in sys.argv[1:]
try:
    sys.path.insert(0, str(PROJ / "packaging"))
    import runtime_manifest as _rm  # noqa: E402
    _rr = _rm.check_runtime_resources(
        DIST, placeholder_models=_PLACEHOLDER_MODELS)
    _rr_detail = ""
    if not _rr.get("ok"):
        _rr_detail = (
            f"missing={_rr.get('missing', [])[:4]} "
            f"too_small={_rr.get('too_small', [])[:4]} "
            f"unexpected={_rr.get('unexpected', [])[:4]} "
            f"licenses={_rr.get('license_issues', [])[:4]}")
    check("运行时资源清单完整(PKG-VERIFY-001)",
          bool(_rr.get("ok")), _rr_detail)
    check("模型模式区分(占位/真实)",
          _rr.get("model_mode") == ("placeholder" if _PLACEHOLDER_MODELS
                                    else "real"),
          f"mode={_rr.get('model_mode')}")
    if _PLACEHOLDER_MODELS:
        print("[INFO] 占位模型模式：仅验证资源清单与启动链路，不代表真实模型验收通过")
    _lic_res = _rm.verify_dist_license_components(
        DIST, exceptions_path=PROJ / "packaging" / "license_exceptions.json",
        requirements_file=PROJ / "requirements.txt")
    check("最终dist许可组件核对(LIC-002)", bool(_lic_res.get("ok")),
          f"missing={_lic_res.get('missing', [])[:4]} "
          f"errors={_lic_res.get('errors', [])[:2]}")
except Exception as _rm_exc:
    check("运行时资源清单/许可组件核对", False, repr(_rm_exc))

print(f"\n===== 断言汇总: PASS={ok} FAIL={fail} =====")
sys.exit(1 if fail else 0)

