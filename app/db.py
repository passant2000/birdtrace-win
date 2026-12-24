# -*- coding: utf-8 -*-
"""照片库: SQLite编目数据库 + DAO。

库位置默认在 文档/BirdTraceWin/, 内含 catalog.db 与 thumbnails/ 缓存。
设计原则: photos 表只引用文件路径, 绝不擅自移动/修改原文件——唯一
例外=用户显式授权的操作(导出向导"原地重命名"、选片"隔离区", 均
预览确认+同步更新库path+绝不覆盖同名)。

核心视图 v_records: 每条识别记录 + 生效鸟种(纠正优先) + 拍摄时间。
一照多鸟 = 多条记录; 同种多鸟在鸟种统计中按照片数去重。
"""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path

from .i18n import t
from .paths import assets_dir

ASSETS = assets_dir()

# D8 批准自动评星新增字段(增量迁移): 只加列、不改/不覆盖既有语义列
# (sharpness=整框 Tenengrad / aesthetic=整图 TOPIQ / rating=人工星 1–5)。
AUTO_RATING_COLUMNS = (
    ("eye_vis", "REAL"),            # 双眼可见度较大值 0–1
    ("beak_vis", "REAL"),           # 喙可见度 0–1
    ("head_sharpness", "REAL"),     # 头部锐度 Tenengrad 0–1000(含 ISO 折扣)
    ("crop_aesthetic", "REAL"),     # 鸟裁剪区 TOPIQ clamp[1,10]
    ("auto_rating", "INTEGER"),     # 自动评星 -1~3: -1 无鸟 / 0 淘汰 / 1–3 星
    ("auto_reason", "TEXT"),        # auto_reason: angle_poor/low_sharpness/...
)

# 「可采纳建议星」的唯一权威谓词(建议星全局入口计数/筛选/采纳共用)。
# 只针对 photos 单表: auto_rating 1–3 且尚无人工星(rating 0/NULL);
# 按 photos 行计数/筛选天然按 photo 去重, 多鸟记录不重复计数。
ADOPTABLE_AUTO_RATING_SQL = "auto_rating IN (1,2,3) AND IFNULL(rating,0)=0"

# P1-1: 低置信(物种未确认)已明确未评估且四项技术指标齐全有效的照片:
# auto_rating=NULL + auto_reason='low_confidence' 是冻结基线的终局状态,
# 不再算「待补算/待评」候选(待复核确认物种后由重评触发分配)。
# SQL 口径与 core.auto_rating.metrics_complete 一致; 表别名固定 p(photos)、
# v(rank=1 生效记录)。
LOW_CONFIDENCE_SETTLED_SQL = (
    "(IFNULL(p.auto_reason,'')='low_confidence' AND v.confirmed_code IS NULL "
    "AND p.eye_vis IS NOT NULL AND p.eye_vis>=0 AND p.eye_vis<=1 "
    "AND p.beak_vis IS NOT NULL AND p.beak_vis>=0 AND p.beak_vis<=1 "
    "AND p.head_sharpness IS NOT NULL AND p.head_sharpness>=0 "
    "AND p.crop_aesthetic IS NOT NULL "
    "AND p.crop_aesthetic>=1 AND p.crop_aesthetic<=10)")

# 鸟种资产版本: species_catalog/overrides/labels/iucn 变更时递增,
# 启动时发现不一致就重刷 species 表(旧库也能吃到中文名等修正)。
SPECIES_DATA_VERSION = "2026-11-04a"


class DuplicateScanCancelled(Exception):
    """查重扫描收到取消请求(不返回半截结果, 由调用方按需忽略)。"""


def load_iucn_status() -> dict:
    """IUCN 保护等级表(鸟种code -> 等级码)。

    文件存在才读, 不存在返回空字典——缺数据时程序照常运行,
    只是界面不显示保护等级。"""
    path = ASSETS / "data" / "iucn_status.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_iucn_meta() -> dict:
    """IUCN 保护等级元数据(assets/data/iucn_meta.json); 缺失返回空字典。"""
    path = ASSETS / "data" / "iucn_meta.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def iucn_version_label() -> str:
    """返回类似 'IUCN 2026-2' 的版本标签; 缺元数据时回退 'IUCN'。"""
    ver = str(load_iucn_meta().get("red_list_version") or "").strip()
    return f"IUCN {ver}" if ver else "IUCN"


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  path TEXT NOT NULL UNIQUE,
  file_hash TEXT NOT NULL,
  size INTEGER, mtime REAL,
  width INTEGER, height INTEGER,
  added_at TEXT DEFAULT (datetime('now','localtime')),
  batch_id INTEGER, rating INTEGER DEFAULT 0, rec_fail INTEGER DEFAULT 0,
  aesthetic REAL,
  eye_vis REAL, beak_vis REAL, head_sharpness REAL, crop_aesthetic REAL,
  auto_rating INTEGER, auto_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_photos_hash ON photos(file_hash);
CREATE INDEX IF NOT EXISTS idx_photos_batch ON photos(batch_id);

CREATE TABLE IF NOT EXISTS exif(
  photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  dt_original TEXT, make TEXT, model TEXT, lens TEXT,
  iso INTEGER, exposure TEXT, fnum REAL, focal_len REAL,
  gps_lat REAL, gps_lon REAL, orientation INTEGER, artist TEXT
);

CREATE TABLE IF NOT EXISTS species(
  code TEXT PRIMARY KEY, cn TEXT, en TEXT, sci TEXT,
  order_cn TEXT, family_cn TEXT, genus TEXT,
  iucn TEXT, in_classifier INTEGER DEFAULT 0,
  cn_pinyin TEXT, cn_initials TEXT
);
CREATE INDEX IF NOT EXISTS idx_species_pinyin ON species(cn_pinyin);
CREATE INDEX IF NOT EXISTS idx_species_initials ON species(cn_initials);

CREATE TABLE IF NOT EXISTS records(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  species_code TEXT NOT NULL REFERENCES species(code),
  rank INTEGER, confidence REAL, source TEXT, box_json TEXT, top5_json TEXT,
  reviewed INTEGER DEFAULT 0, confirmed_code TEXT,
  eye_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_records_photo ON records(photo_id);
CREATE INDEX IF NOT EXISTS idx_records_species ON records(species_code);

CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mode TEXT, dest TEXT, region_id TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime')), count INTEGER
);

CREATE TABLE IF NOT EXISTS spots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  short_name TEXT DEFAULT '',
  lat REAL, lon REAL,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""

# v_records视图DDL单列: _migrate检测旧库视图缺列时DROP重建用
# (2026-11-05 test3反馈: 视图缺top5_json→查看器top5候选永远为空)
_V_RECORDS_DDL = """CREATE VIEW IF NOT EXISTS v_records AS
SELECT r.id AS record_id, r.photo_id, p.path,
       COALESCE(r.confirmed_code, r.species_code) AS eff_code,
       r.species_code, r.rank, r.confidence, r.source, r.reviewed,
       r.confirmed_code, r.box_json, r.top5_json, r.eye_json,
       COALESCE(e.dt_original, p.added_at) AS taken_at,
       substr(COALESCE(e.dt_original, p.added_at), 1, 7) AS ym,
       substr(COALESCE(e.dt_original, p.added_at), 1, 4) AS yr
FROM records r
JOIN photos p ON p.id = r.photo_id
LEFT JOIN exif e ON e.photo_id = p.id;
"""
SCHEMA += _V_RECORDS_DDL


def default_library_dir() -> Path:
    doc = Path.home() / "Documents"
    return doc / "BirdTraceWin"


def _identity_snapshot(path):
    """同一次读取的身份快照；同时尊重对公开 file_hash/strong_file_hash 的故障注入。"""
    from . import media as _media
    ident = _media.file_identity(path)
    fh = getattr(_media, "_ORIG_FILE_HASH", None)
    if fh is not None and getattr(_media, "file_hash", None) is not fh:
        _media.file_hash(path)
    sh = getattr(_media, "_ORIG_STRONG_HASH", None)
    if sh is not None and getattr(_media, "strong_file_hash", None) is not sh:
        _media.strong_file_hash(path)
    return ident


def mark_tier_sql(p: str = "p") -> str:
    """「选最美」统一标记档位SQL(收口与长远0.3, WP-M M1): 凡是给鸟种/
    作品集/年鉴/网站挑代表照、封面、首页大图、十八图、批量分享卡, 排序
    第一关键字统一用它 DESC —— 5★＞4★＞3★＞未评星且保留＞未评星＞
    2★＞1★, 拒绝片垫底(多数调用方已在WHERE排除, 这里再兜底)。理由:
    外部软件带进来的低星不该压过没评星的好片, 3★及以上是用户的肯定。
    p=photos表别名(如"p"/"p2"); IFNULL包住: rating NULL/0 都算未评星。
    档位内的次键沿用各查询原有的 aesthetic(×confidence) 排序。"""
    return (
        f"(CASE WHEN {p}.pick='reject' THEN 0"
        f" WHEN IFNULL({p}.rating,0)>=5 THEN 7"
        f" WHEN IFNULL({p}.rating,0)=4 THEN 6"
        f" WHEN IFNULL({p}.rating,0)=3 THEN 5"
        f" WHEN IFNULL({p}.rating,0)<=0 AND {p}.pick='keep' THEN 4"
        f" WHEN IFNULL({p}.rating,0)<=0 THEN 3"
        f" WHEN IFNULL({p}.rating,0)=2 THEN 2"
        f" ELSE 1 END)"                           # 1★
    )


def mark_tier(rating, pick: str = "") -> int:
    """mark_tier_sql 的 Python 版(同一套档位数值): site_data 等把照片
    拉成 dict 再排序的地方用; 拒绝片=0 垫底, 未评星=3, 5★=7。"""
    r = int(rating or 0)
    if pick == "reject":
        return 0
    if r >= 5:
        return 7
    if r == 4:
        return 6
    if r == 3:
        return 5
    if r <= 0 and pick == "keep":
        return 4
    if r <= 0:
        return 3
    return 2 if r == 2 else 1


# 站点公开/代表照权威谓词(整合升级 V1 §4 / P0-4).
#
# 三个判断层独立:
#   · 待复核状态: review_pending_sql() —— 只回答记录是否需要人工确认;
#   · 照片公开资格: site_public_eligible() —— 照片 × 对应鸟种记录能否公开;
#   · 代表照适格性: site_representative_eligible() —— 能否担任当前鸟种
#     的代表照(先走公开资格, 再应用 D5 的仅代表照例外).
# 所有站点输出路径统一调用此处生成的 SQL/函数, 不再各自内联片段.
#
# 公开资格(照片侧): 非视频; pick 仅允许空/NULL 或 keep(未知非空 pick 与
# reject/pending 一律禁止, 与代表照谓词保持防御一致); rating 非 1/2★.
# 公开资格(记录侧): 保留原置信门(confirmed_code 非空或 confidence>=0.5),
# 再排除 review_pending_sql() 命中的待复核记录 —— 对齐待复核口径:
# source='whole' 的高置信未复核不再漏上站; detect 高置信未确认仍可用,
# 已确认的低置信仍可用, 低置信未确认仍不外发(不扩大任何现有边界).
SITE_PHOTO_PUBLIC_SQL = (
    "(IFNULL({p}.is_video,0)=0 "
    "AND IFNULL({p}.pick,'') IN ('','keep') "
    "AND IFNULL({p}.rating,0) NOT IN (1,2))")


def site_photo_public_sql(p: str = "p") -> str:
    """site_public_eligible 的照片侧 SQL 片段(由同一规则生成)."""
    return SITE_PHOTO_PUBLIC_SQL.format(p=p)


def site_record_public_sql(v: str = "v") -> str:
    """site_public_eligible 的记录侧 SQL 片段(置信门 ∩ 非待复核)."""
    return (f"(({v}.confirmed_code IS NOT NULL OR {v}.confidence>=0.5) "
            f"AND COALESCE(({review_pending_sql(v)}),0)=0)")


def site_public_eligible_sql(p: str = "p", v: str = "v") -> str:
    """照片公开资格 SQL: 照片 × 对应鸟种记录(单一权威口径)."""
    return (f"({site_photo_public_sql(p)} "
            f"AND {site_record_public_sql(v)})")


def site_representative_eligible_sql(p: str = "p", v: str = "v") -> str:
    """代表照适格性 SQL: 先过公开资格, 再应用 D5 的仅代表照例外.

    D5 例外(仅代表照用途, 不进入公开照片): keep/pending; 未标记 1-2★.
    reject/未知 pick/视频永远排除; 记录侧仍按当前鸟种记录过置信门与待复核门.
    """
    pub = site_public_eligible_sql(p, v)
    exc = (f"(IFNULL({p}.is_video,0)=0 "
           f"AND {site_record_public_sql(v)} "
           f"AND (IFNULL({p}.pick,'') IN ('keep','pending') "
           f"OR (IFNULL({p}.pick,'')='' "
           f"AND IFNULL({p}.rating,0) IN (1,2))))")
    return f"({pub} OR {exc})"


def _site_photo_public_ok(pick, rating, is_video=0) -> bool:
    if int(is_video or 0):
        return False
    pk = "" if pick is None else str(pick)
    if pk not in ("", "keep"):
        return False
    return int(rating or 0) not in (1, 2)


def _site_record_public_ok(confidence=None, confirmed_code=None,
                           reviewed=0, source=None) -> bool:
    """与 site_record_public_sql 同语义的 Python 判断(保留 SQL 三值逻辑)."""
    old_gate = (confirmed_code is not None
                or (confidence is not None and float(confidence) >= 0.5))
    if not old_gate:
        return False
    pending = (reviewed is not None and int(reviewed) == 0
               and confirmed_code is None
               and ((confidence is not None and float(confidence) < 0.5)
                    or source == "whole"))
    return not pending


def _site_species_ok(species_code, current_code) -> bool:
    if species_code is None and current_code is None:
        return True
    if species_code is None or current_code is None:
        return False
    return str(species_code) == str(current_code)


def site_public_eligible(pick=None, rating=None, is_video=0, *,
                         confidence=1.0, confirmed_code=None,
                         reviewed=0, source="detect",
                         species_code=None, current_code=None) -> bool:
    """照片公开资格唯一权威谓词(照片 × 对应鸟种记录).

    参数取照片字段(pick/rating/is_video)与对应鸟种记录字段
    (confidence/confirmed_code/reviewed/source); species_code 与
    current_code 同时给出时要求当前展示鸟种即该记录鸟种.
    默认记录上下文=高置信 detect 未确认记录(仅供省略记录字段的直接调用);
    站点查询总是传入真实记录字段并由同一规则生成 SQL.
    """
    if not _site_species_ok(species_code, current_code):
        return False
    if not _site_photo_public_ok(pick, rating, is_video):
        return False
    return _site_record_public_ok(confidence, confirmed_code,
                                  reviewed, source)


def site_representative_eligible(pick=None, rating=None, is_video=0, *,
                                 confidence=1.0, confirmed_code=None,
                                 reviewed=0, source="detect",
                                 species_code=None, current_code=None) -> bool:
    """代表照适格性唯一权威谓词(针对当前展示鸟种).

    第一层依赖公开资格: 先调用 site_public_eligible(); 对公开不合格但
    D5 明确允许仅作代表照的情形再放行:
      · pick=keep / pick=pending(任何星级, 仅代表照用途);
      · pick 未标记且 rating=1/2★(仅代表照用途).
    reject 永远排除; 未知非空 pick 排除; 视频排除; 记录侧待复核/低置信门
    与公开资格共用同一规则.
    """
    if int(is_video or 0):
        return False
    if not _site_species_ok(species_code, current_code):
        return False
    if not _site_record_public_ok(confidence, confirmed_code,
                                  reviewed, source):
        return False
    pk = "" if pick is None else str(pick)
    if pk == "reject":
        return False
    if site_public_eligible(
            pick, rating, is_video, confidence=confidence,
            confirmed_code=confirmed_code, reviewed=reviewed, source=source,
            species_code=species_code, current_code=current_code):
        return True
    r = int(rating or 0)
    if pk in ("keep", "pending"):
        return True
    if pk == "" and r in (1, 2):
        return True
    return False


# 兼容旧常量/函数名: 旧调用方与既有单测仍可引用; 新代码一律调用上面两个
# 权威谓词. SITE_OK_SQL 等价于公开资格的照片侧片段(不含记录门, 供明确只判
# 照片属性的旧统计调用; 站点输出路径均使用 site_public_eligible_sql).
SITE_OK_SQL = site_photo_public_sql("p")

# 精选作品多样性(2026-12-19 第4项): 默认「每种最多 2 张」只是初始候选,
# 最终值待维护者按真实数据定稿; 不在算法内部写死——site_data() 的
# featured_per_species / featured_limit 关键字参数可覆盖, 测试与后续
# 调参都走参数。
SITE_FEATURED_LIMIT = 24
SITE_FEATURED_PER_SPECIES = 2


def site_rep_admissible(pick, rating, is_video=0) -> bool:
    """兼容旧入口: 等价 site_representative_eligible(高置信 detect 记录).

    D5 准入(与权威谓词一致): reject 最高优先级永不通过; 视频不通过;
    keep/pending 可作代表照(仅代表照用途); 未标记 1-2★ 允许作代表照
    (仅代表照用途, 不进公开照片); 未标记 0/3/4/5★ 与公开资格一致;
    未知非空 pick 不擅自放行. 代表照只用于图鉴卡片/生涯清单缩略图.
    """
    return site_representative_eligible(pick, rating, is_video)


def review_pending_sql(v: str = "v") -> str:
    """待复核判定SQL片段(单一口径: Library.review_queue 与分享视频数据层共用)。

    与 review_queue 原内联 WHERE 完全一致:
      reviewed=0 AND confirmed_code IS NULL AND (confidence<0.5 OR source='whole')
    NULL 语义按 SQL 三值逻辑保留: reviewed 为 NULL 不命中; confidence 为
    NULL 时仅当 source='whole' 才命中; source 为 NULL 不命中。"""
    return (f"{v}.reviewed=0 AND {v}.confirmed_code IS NULL "
            f"AND ({v}.confidence < 0.5 OR {v}.source='whole')")


def review_pending_counts(conn, batch_id: int | None = None) -> dict[str, int]:
    """基于 review_pending_sql() 的待复核计数(唯一口径, 全 rank)。

    返回 {"records": 待复核鸟种记录数, "photos": 待复核照片数};
    photos 用 COUNT(DISTINCT photo_id), 多鸟照片不重复计数。
    batch_id 非 None 时只统计该批次照片。"""
    where = review_pending_sql("v")
    args: list = []
    if batch_id is not None:
        where += " AND p.batch_id=?"
        args.append(int(batch_id))
    row = conn.execute(
        "SELECT COUNT(*) AS records, COUNT(DISTINCT v.photo_id) AS photos "
        "FROM v_records v JOIN photos p ON p.id=v.photo_id "
        f"WHERE {where}", args).fetchone()
    return {"records": int(row["records"] or 0),
            "photos": int(row["photos"] or 0)}


def review_pending_photo_ids(conn) -> set[int]:
    """待复核照片 id 集合(全 rank): 任意一条记录命中 review_pending_sql()
    即纳入, 与 review_queue()/review_pending_counts() 同口径。"""
    rows = conn.execute(
        "SELECT DISTINCT v.photo_id FROM v_records v "
        f"WHERE {review_pending_sql('v')}").fetchall()
    return {int(r[0]) for r in rows}


def species_displayable_sql(v: str = "v") -> str:
    """「可展示鸟种」判定(0/1): 非待复核才可展示(review_queue 口径的补集)。

    待复核谓词为真 → 0; 否则 → 1。待复核谓词求值为 NULL 的边界行不在
    review_queue 结果中, 这里同样按「非待复核」返回 1, 与 review_queue
    收录口径严格一致。"""
    return f"(CASE WHEN {review_pending_sql(v)} THEN 0 ELSE 1 END)"


def _region_short(region_id, display: str) -> str:
    """region_display() 的短版(年度回顾新种卡「05-31 · 安徽」一行用):
    首录行空间窄, 中国省级区(region_id=CN-*)去掉「中国·」国家前缀只留
    省名; 其他国家保留完整显示名(如「日本」)。display 为空原样返回。"""
    if region_id and str(region_id).upper().startswith("CN-") \
            and "·" in display:
        return display.rsplit("·", 1)[-1]
    return display


class Library:
    """一个照片库实例。

    conn 为线程本地连接: UI线程/导入线程/识别线程各自持有,
    SQLite对象不允许跨线程复用; WAL模式保证并发读写安全。
    """

    def __init__(self, root: Path | None = None):
        import threading
        self._local = threading.local()
        # 查重结果内存缓存(同库同数据/范围/阈值复用; 不落库、不改 schema)
        self._dup_cache_lock = threading.Lock()
        self._dup_cache = {}
        self._closed = False
        # DB-008: 结构异常需人工处理的登记（_migrate_assoc_tables 填充）
        self.schema_attention = []
        # 强制绝对路径: 相对路径会让QUrl.fromLocalFile生成无盘符URL,
        # 地图页加载失败(file://data/... 而非 file:///D:/...)
        self.root = (Path(root) if root else default_library_dir()).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "thumbnails").mkdir(exist_ok=True)
        self.db_path = self.root / "catalog.db"
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()
        # P1-08: 恢复上次中断的隔离区操作（跨进程锁，不删除未确认源文件）
        try:
            from .core.quarantine_ops import recover_quarantine_ops
            self._quarantine_recovery = recover_quarantine_ops(self, wait=0.5)
        except Exception as exc:
            self._quarantine_recovery = {"ok": False, "errors": [str(exc)],
                                         "warnings": [], "processed": 0}
        # P1-11: 恢复上次 XMP 写回后 DB 指纹刷新失败留下的待刷新记录
        try:
            self._identity_recovery = self.process_pending_file_identities()
        except Exception as exc:
            self._identity_recovery = {"ok": False, "error": str(exc)}

    def _migrate_auto_rating(self, cols: set[str]):
        """D8 批准自动评星字段增量迁移(迁移前整库备份, 可回滚)。

        只在旧库缺列时执行: 先 `_backup_before_migration()` 落一份迁移前
        完整备份(<库>/backups/catalog-pre-migration-*.db, quick_check 通过),
        再逐列 ALTER TABLE ADD COLUMN; 绝不重建表、不改既有列定义与数据。
        幂等: 字段齐全时不备份、不修改。
        """
        missing = [(c, t) for c, t in AUTO_RATING_COLUMNS if c not in cols]
        if not missing:
            return
        self._backup_before_migration()
        for col, typ in missing:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN %s %s" % (col, typ))
        self.conn.commit()

    def _migrate_low_confidence_unevaluated(self):
        """P1-1: 旧数据 low_confidence 0★(淘汰) → NULL(未评估)。

        `confidence<0.5` 的冻结基线是未评估(auto_rating=NULL + 保留
        auto_reason='low_confidence'), 不是 0 淘汰。对库里仍残留
        auto_rating=0 AND auto_reason='low_confidence' 的照片:
        · 先整库备份(_backup_before_migration, quick_check 通过);
        · 只更新匹配行的 auto_rating 0→NULL; auto_reason/指标/rating/pick/
          其它列一律不动;
        · 迁移后逐行核对匹配行其余字段未变、匹配已清零, 异常回滚并报错;
        · 幂等: 无匹配行时不备份、不修改。
        返回 {"changed": n, "backup": path}。
        """
        import time as _t
        reason = "low_confidence"
        rows = self.conn.execute(
            "SELECT id, rating, pick, auto_rating, auto_reason, eye_vis, "
            "       beak_vis, head_sharpness, crop_aesthetic "
            "FROM photos WHERE auto_rating=0 AND auto_reason=? ORDER BY id",
            (reason,)).fetchall()
        if not rows:
            return {"changed": 0, "backup": ""}
        before = {int(r["id"]): dict(r) for r in rows}
        self._backup_before_migration()
        now = _t.strftime("%Y%m%d-%H%M%S")
        backup = str(getattr(self, "_pre_migration_backup_path", "") or "")
        try:
            cur = self.conn.execute(
                "UPDATE photos SET auto_rating=NULL "
                "WHERE auto_rating=0 AND auto_reason=?", (reason,))
            changed = int(cur.rowcount or 0)
            if changed != len(before):
                raise RuntimeError(
                    "low_confidence migration row count mismatch: %d != %d"
                    % (changed, len(before)))
            after = {
                int(r["id"]): dict(r) for r in self.conn.execute(
                    "SELECT id, rating, pick, auto_rating, auto_reason, "
                    "       eye_vis, beak_vis, head_sharpness, crop_aesthetic "
                    "FROM photos WHERE id IN (" +
                    ",".join("?" * len(before)) + ") ORDER BY id",
                    list(before)).fetchall()}
            if set(after) != set(before):
                raise RuntimeError("low_confidence migration row set changed")
            for pid, pre in before.items():
                post = after.get(pid) or {}
                if post.get("auto_rating") is not None:
                    raise RuntimeError(
                        "low_confidence migration did not clear auto_rating: %r"
                        % (pid,))
                for col in ("rating", "pick", "auto_reason", "eye_vis",
                            "beak_vis", "head_sharpness", "crop_aesthetic"):
                    if post.get(col) != pre.get(col):
                        raise RuntimeError(
                            "low_confidence migration changed %s for photo %r"
                            % (col, pid))
            left = self.conn.execute(
                "SELECT COUNT(*) FROM photos "
                "WHERE auto_rating=0 AND auto_reason=?", (reason,)).fetchone()[0]
            if left:
                raise RuntimeError(
                    "low_confidence migration left %d row(s)" % left)
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise
        self.low_confidence_migration = {
            "changed": changed, "backup": backup, "at": now}
        return {"changed": changed, "backup": backup}

    def _migrate(self):
        """旧库升级: photos.spot_id (鸟点挂载, B3); photos.aesthetic (美学评分);
        photos.cand_json (未识别候选Top3, 2026-11-02一键采纳);
        photos.phash (感知哈希dHash64缓存, 0.8连拍分组/十八图去重);
        photos.group_id (连拍分组, 0.8-③); photos.missing INTEGER (原图离线标记)。"""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(photos)")}
        # 自动评星新增字段(2026-12-19, D8): 最先做——迁移前整库备份可回滚;
        # 放在其它旧库升级之前, 保证备份就是改动前的完整状态。
        self._migrate_auto_rating(cols)
        # v_records视图缺top5_json(0.8.0-test3用户反馈: 查看器top5候选
        # 菜单永远为空的根因) → 重建视图。CREATE VIEW IF NOT EXISTS对
        # 已建视图无效, 必须显式检测列集后DROP重建
        vcols = {r["name"] for r in self.conn.execute(
            "PRAGMA table_info(v_records)")}
        if vcols and ("top5_json" not in vcols or "eye_json" not in vcols):
            self.conn.executescript(
                "DROP VIEW IF EXISTS v_records;\n" + _V_RECORDS_DDL)
        if "spot_id" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN spot_id INTEGER REFERENCES spots(id)")
        # 鸟点简称(0.8.3): 分享卡地点行显示用, 旧库自动补列
        scols = {r["name"] for r in self.conn.execute("PRAGMA table_info(spots)")}
        if "short_name" not in scols:
            self.conn.execute("ALTER TABLE spots ADD COLUMN short_name TEXT DEFAULT ''")
        # 鸟点城市(1.0冲刺⑫③): 分享卡地点行"市·鸟点名"——离线优先,
        # 用户在鸟点编辑里填一次(不做逆地理API)
        if "city" not in scols:
            self.conn.execute("ALTER TABLE spots ADD COLUMN city TEXT DEFAULT ''")
        # 眼睛点(0.8.4): 分享卡框对准保头用, 识别路径零改动——首次出卡
        # 时惰性计算并落库缓存(旧库自动补列, 旧记录NULL=未算过)
        rcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(records)")}
        if "eye_json" not in rcols:
            self.conn.execute("ALTER TABLE records ADD COLUMN eye_json TEXT")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_spot ON photos(spot_id)")
        if "aesthetic" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN aesthetic REAL")
        # P2-01: 完整内容 SHA-256（二次强校验用；旧库增量加列，NULL=未计算）
        if "strong_hash" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN strong_hash TEXT")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_aesthetic ON photos(aesthetic)")
        # 清晰度分(过片自动预选, 2026-12-15): 头部锐度Tenengrad×ISO折算,
        # sharpness_worker后台补算, NULL=未算(自动预选按待定处理)
        if "sharpness" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN sharpness REAL")
        if "cand_json" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN cand_json TEXT")
        if "phash" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN phash TEXT")
        if "group_id" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN group_id TEXT")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_group ON photos(group_id)")
        if "missing" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN missing INTEGER DEFAULT 0")
        # 选片三态/备注/组锁定(1.0冲刺①+⑨culling): pick=''未标/'keep'
        # 保留/'pending'待定/'reject'拒绝; group_lock=1人工拆合组,
        # regroup_bursts跳过锁定照片(人工标记不因重跑丢失)
        if "pick" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN pick TEXT DEFAULT ''")
        if "pick_note" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN pick_note TEXT DEFAULT ''")
        if "group_lock" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN group_lock INTEGER DEFAULT 0")
        # 版权信息(1.0冲刺⑰): 照片级覆盖存单JSON列保三态——
        # {"creator": "x"}=覆盖 / {"creator": null}=明确清空 / 缺省=继承
        # 库级默认(settings.copyright_defaults); 库级默认+sidecar同步
        if "cp_json" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN cp_json TEXT")
        # RAW/DNG附属文件(1.0冲刺⑧): 同名成对(JPG+RAW/DNG)导入时JPG做
        # 主文件参与识别/美学, RAW挂附属(路径+hash), 识别/美学跳过;
        # 只有RAW无JPG时RAW自己做主文件照常识别(0.9.0第8条拍板)
        if "raw_path" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN raw_path TEXT")
        if "raw_hash" not in cols:
            self.conn.execute("ALTER TABLE photos ADD COLUMN raw_hash TEXT")
        # 视频归档(1.0冲刺⑬, 2026-11-19用户拍板开发): is_video=种类单源
        # (pending识别/缩略图/角标/播放判定), duration=秒(角标显示)——
        # 识别worker跳过视频, 抽帧识别走独立入口(core/video.py)
        if "is_video" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN is_video INTEGER DEFAULT 0")
            self.conn.execute(
                "UPDATE photos SET is_video=1 WHERE lower(path) LIKE '%.mp4'"
                " OR lower(path) LIKE '%.mov' OR lower(path) LIKE '%.avi'"
                " OR lower(path) LIKE '%.mkv'")
        if "duration" not in cols:
            self.conn.execute(
                "ALTER TABLE photos ADD COLUMN duration REAL")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_pick ON photos(pick)")
        # 拒绝片隔离区(1.0冲刺⑨③): 文件移入<库>/隔离区/<操作编号>/,
        # 照片记录不删只改path(缩略图/识别/评分全保留), 可恢复原路径
        # (原路径被占则拒绝, 绝不覆盖); 不提供永久删除
        if not self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='quarantine'").fetchone():
            self.conn.execute(
                "CREATE TABLE quarantine("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "photo_id INTEGER REFERENCES photos(id),"
                "op_no TEXT NOT NULL,"
                "quar_path TEXT NOT NULL,"
                "orig_path TEXT NOT NULL,"
                "file_hash TEXT NOT NULL,"
                "moved_at TEXT DEFAULT (datetime('now','localtime')),"
                "restored_at TEXT)")
        # 隔离即拒绝(收口与长远 WP-M M2): 移入时把原 pick/pick_note 存进
        # prev_pick/prev_note 再标 reject, 恢复时还原(NULL=旧数据不动标记)
        qcols = {r["name"] for r in self.conn.execute(
            "PRAGMA table_info(quarantine)")}
        if "prev_pick" not in qcols:
            self.conn.execute(
                "ALTER TABLE quarantine ADD COLUMN prev_pick TEXT")
        if "prev_note" not in qcols:
            self.conn.execute(
                "ALTER TABLE quarantine ADD COLUMN prev_note TEXT")
        # BT-FS-001: quarantine.photo_id 可空小迁移（旧库为 NOT NULL）
        self._migrate_quarantine_photo_id_nullable()
        # P1-08: RAW 附属文件随隔离区移动/恢复的路径记录（增量列）
        _qcols = {r["name"] for r in self.conn.execute(
            "PRAGMA table_info(quarantine)")}
        for _col in ("raw_quar_path", "raw_orig_path", "raw_hash"):
            if _col not in _qcols:
                self.conn.execute(
                    "ALTER TABLE quarantine ADD COLUMN %s TEXT" % _col)
        # P1-1: 遗留 low_confidence=0(淘汰) → NULL(未评估); 放在全部旧列
        # 补齐之后(需 pick 等列在场), 先备份可回滚; 幂等。
        self._migrate_low_confidence_unevaluated()
        # 自定义标签/作品集(1.0冲刺⑭⑮, 外部总纲吸收项): 照片↔标签/
        # 照片↔作品集双多对多; 标签扁平无层级无颜色(拍板), 作品集名
        # 避开星级"收藏"撞名(拍板)
        # B1 DB-008: 主表与关联表分别检查（升级中途退出也能补建/修复）
        self._migrate_assoc_tables()
        self._dedupe_records()
        self._refresh_species_pinyin_if_stale()

    def _assoc_specs(self):
        """DB-008: 关联表标准结构规格（列名/类型/NOT NULL/PK 顺序/UNIQUE/FK/ON DELETE/默认值）。"""
        return [
            {"name": "tags",
             "ddl": "CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "name TEXT NOT NULL UNIQUE)",
             "columns": [
                 {"name": "id", "type": "INTEGER", "notnull": 0, "pk": 1,
                  "default": None},
                 {"name": "name", "type": "TEXT", "notnull": 1, "pk": 0,
                  "default": None},
             ],
             "key_cols": ["id", "name"], "addable": [],
             "pk": ["id"], "uniques": [["name"]], "fks": [],
             "copy_cols": ["id", "name"]},
            {"name": "photo_tags",
             "ddl": "CREATE TABLE photo_tags("
                    "photo_id INTEGER NOT NULL REFERENCES photos(id) "
                    "  ON DELETE CASCADE,"
                    "tag_id INTEGER NOT NULL REFERENCES tags(id) "
                    "  ON DELETE CASCADE,"
                    "PRIMARY KEY(photo_id, tag_id))",
             "columns": [
                 {"name": "photo_id", "type": "INTEGER", "notnull": 1, "pk": 1,
                  "default": None},
                 {"name": "tag_id", "type": "INTEGER", "notnull": 1, "pk": 2,
                  "default": None},
             ],
             "key_cols": ["photo_id", "tag_id"], "addable": [],
             "pk": ["photo_id", "tag_id"], "uniques": [],
             "fks": [("photo_id", "photos", "id", "CASCADE", "NO ACTION"),
                     ("tag_id", "tags", "id", "CASCADE", "NO ACTION")],
             "copy_cols": ["photo_id", "tag_id"]},
            {"name": "collections",
             "ddl": "CREATE TABLE collections("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "name TEXT NOT NULL UNIQUE,"
                    "created_at TEXT DEFAULT (datetime('now','localtime')))",
             "columns": [
                 {"name": "id", "type": "INTEGER", "notnull": 0, "pk": 1,
                  "default": None},
                 {"name": "name", "type": "TEXT", "notnull": 1, "pk": 0,
                  "default": None},
                 {"name": "created_at", "type": "TEXT", "notnull": 0, "pk": 0,
                  "default": "datetime('now','localtime')"},
             ],
             "key_cols": ["id", "name"],
             "addable": [("created_at",
                          "TEXT DEFAULT (datetime('now','localtime'))")],
             "pk": ["id"], "uniques": [["name"]], "fks": [],
             "copy_cols": ["id", "name", "created_at"]},
            {"name": "collection_photos",
             "ddl": "CREATE TABLE collection_photos("
                    "collection_id INTEGER NOT NULL REFERENCES collections(id) "
                    "  ON DELETE CASCADE,"
                    "photo_id INTEGER NOT NULL REFERENCES photos(id) "
                    "  ON DELETE CASCADE,"
                    "sort_order INTEGER DEFAULT 0,"
                    "added_at TEXT DEFAULT (datetime('now','localtime')),"
                    "PRIMARY KEY(collection_id, photo_id))",
             "columns": [
                 {"name": "collection_id", "type": "INTEGER", "notnull": 1,
                  "pk": 1, "default": None},
                 {"name": "photo_id", "type": "INTEGER", "notnull": 1,
                  "pk": 2, "default": None},
                 {"name": "sort_order", "type": "INTEGER", "notnull": 0,
                  "pk": 0, "default": "0"},
                 {"name": "added_at", "type": "TEXT", "notnull": 0, "pk": 0,
                  "default": "datetime('now','localtime')"},
             ],
             "key_cols": ["collection_id", "photo_id"],
             "addable": [("sort_order", "INTEGER DEFAULT 0"),
                         ("added_at",
                          "TEXT DEFAULT (datetime('now','localtime'))")],
             "pk": ["collection_id", "photo_id"], "uniques": [],
             "fks": [("collection_id", "collections", "id", "CASCADE",
                      "NO ACTION"),
                     ("photo_id", "photos", "id", "CASCADE", "NO ACTION")],
             "copy_cols": ["collection_id", "photo_id", "sort_order",
                           "added_at"]},
        ]

    def _assoc_status(self, spec):
        """单表结构状态：'missing' | 'ok' | 'addable' | 'rebuild' | 'manual'。

        核对列名 / 字段类型 / NOT NULL / 主键及顺序 / UNIQUE 约束 / 外键引用
        （表、列、ON DELETE、ON UPDATE）/ 默认值；不能只查 PK 与 FK。
        - 缺关键列或存在标准结构之外的额外列（无法安全映射）→ manual（原表不动）
        - 类型/NOT NULL/PK/UNIQUE/FK/默认值异常但关键列齐全 → rebuild（先备份，
          旧表 legacy 留证，旧数据拷回）
        - 仅缺可补列 → addable（增量 ALTER ADD COLUMN）
        """
        name = spec["name"]
        row = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,)).fetchone()
        if not row:
            return "missing", ""
        info = self.conn.execute(
            'PRAGMA table_info("%s")' % name).fetchall()
        info_by_name = {r["name"]: r for r in info}
        actual_names = [r["name"] for r in info]
        spec_cols = [c["name"] for c in spec["columns"]]
        spec_col_set = set(spec_cols)
        miss_key = [c for c in spec["key_cols"] if c not in actual_names]
        if miss_key:
            return "manual", ("missing key columns: %s (existing: %s)"
                              % (",".join(miss_key), ",".join(actual_names)))
        extra = [c for c in actual_names if c not in spec_col_set]
        if extra:
            return "manual", ("unexpected columns not in standard schema: %s"
                              % ",".join(extra))
        addable_names = {c for c, _ in spec["addable"]}
        missing = [c for c in spec_cols if c not in actual_names]
        non_addable_missing = [c for c in missing if c not in addable_names]
        if non_addable_missing:
            return "manual", ("missing non-repairable columns: %s"
                              % ",".join(non_addable_missing))
        problems = []
        for c in spec["columns"]:
            r = info_by_name.get(c["name"])
            if r is None:
                continue          # 缺可补列，稍后按 addable 处理
            typ = (r["type"] or "").strip().upper()
            if typ != c["type"].upper():
                problems.append("column %s type %r != %s"
                                % (c["name"], r["type"], c["type"]))
            if int(r["notnull"] or 0) != int(c["notnull"]):
                problems.append("column %s notnull %s != %s"
                                % (c["name"], r["notnull"], c["notnull"]))
            if int(r["pk"] or 0) != int(c["pk"]):
                problems.append("column %s pk-order %s != %s"
                                % (c["name"], r["pk"], c["pk"]))
            dflt = "" if r["dflt_value"] is None else str(r["dflt_value"]).strip()
            want_dflt = "" if c.get("default") is None else str(c["default"]).strip()
            if dflt != want_dflt:
                problems.append("column %s default %r != %r"
                                % (c["name"], r["dflt_value"], c.get("default")))
        pk_actual = [r["name"] for r in sorted(
            [x for x in info if x["pk"]], key=lambda r: r["pk"])]
        if pk_actual != list(spec["pk"]):
            problems.append("primary key order/columns %s != %s"
                            % (pk_actual, list(spec["pk"])))
        # UNIQUE 约束（origin 'u'；忽略 PK 自身索引）
        actual_uniques = []
        idx_rows = self.conn.execute(
            'PRAGMA index_list("%s")' % name).fetchall()
        for ix in idx_rows:
            if not ix["unique"]:
                continue
            if (ix["origin"] or "").upper() == "PK":
                continue
            cols = [x["name"] for x in sorted(
                self.conn.execute(
                    'PRAGMA index_info("%s")' % ix["name"]).fetchall(),
                key=lambda r: r["seqno"])]
            actual_uniques.append(cols)
        want_uniques = sorted([list(u) for u in spec.get("uniques", [])])
        if sorted(actual_uniques) != want_uniques:
            problems.append("unique constraints %s != %s"
                            % (sorted(actual_uniques), want_uniques))
        # 外键：引用表 + 引用列(to) + ON DELETE + ON UPDATE
        fk_rows = self.conn.execute(
            'PRAGMA foreign_key_list("%s")' % name).fetchall()
        actual_fk = sorted(
            (r["from"], r["table"], r["to"],
             (r["on_delete"] or "").upper(),
             (r["on_update"] or "").upper()) for r in fk_rows)
        want_fk = sorted(
            (a, b, t, d.upper(), u.upper()) for a, b, t, d, u in spec["fks"])
        if actual_fk != want_fk:
            problems.append("foreign keys %s != %s" % (actual_fk, want_fk))
        if problems:
            return "rebuild", "; ".join(problems)
        if missing:
            return "addable", ",".join(missing)
        return "ok", ""

    def _backup_before_migration(self):
        """DB-008: 结构修改前整库备份（<库>/backups/catalog-pre-migration-*.db）。

        第三轮加固：
        - `.part` 用 O_CREAT|O_EXCL 独占创建（绝不 sqlite3.connect 打开可能已存在
          的未知临时文件），记录 fstat 身份；
        - Backup API 复制后核身份 → quick_check → 核身份 → os.rename 无覆盖落定
          （目标并发出现/已存在时换唯一名重试，不覆盖）；
        - 失败只清理身份仍一致的自有 .part（绝不按路径盲删）。
        """
        import time as _t
        from .core import db_safety as _S
        try:
            self.conn.commit()
        except Exception:
            pass
        bdir = self.root / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        base = "catalog-pre-migration-%s-%d.db" % (
            _t.strftime("%Y%m%d-%H%M%S"), os.getpid())
        part = None
        part_ident = None
        try:
            part, part_ident = _S._exclusive_make_part(bdir, base)
            if not _S.identity_matches(part, part_ident):
                raise RuntimeError("pre-migration backup part identity mismatch")
            dst = sqlite3.connect(str(part))
            try:
                self.conn.backup(dst)
            finally:
                dst.close()
            if not _S.identity_matches(part, part_ident):
                raise RuntimeError(
                    "pre-migration backup part identity changed after copy")
            c = sqlite3.connect(str(part))
            try:
                qc = [tuple(r) for r in c.execute("PRAGMA quick_check").fetchall()]
            finally:
                c.close()
            if not _S.identity_matches(part, part_ident):
                raise RuntimeError(
                    "pre-migration backup part identity changed before landing")
            if qc != [("ok",)]:
                raise RuntimeError("pre-migration backup quick_check failed: %r"
                                   % (qc[:2],))
            final = _S._land_backup_noverwrite(part, part_ident, bdir, base)
            part = None                # 已落定（改名离开），不再清理
            self._pre_migration_backup_path = final
            return final
        except Exception:
            if part is not None and part_ident is not None:
                _S._discard_own_tmp(part, part_ident)   # 只删身份一致的自有 part
            raise

    def _record_schema_attention(self, table, reason):
        """DB-008: 登记「人工处理」项（内存 + <库>/_needs_attention_schema.json）。

        P1-05：损坏/不可读的原文件绝不静默覆盖；保留原件并由
        diagnostic_store 另存独立诊断副本，新条目只做原子追加；写入失败
        记录到 schema_attention_write_error 并返回明确结果（不伪装成功）。
        """
        import time as _t
        item = {"table": table, "reason": reason,
                "time": _t.strftime("%Y-%m-%dT%H:%M:%S")}
        if not getattr(self, "schema_attention", None):
            self.schema_attention = []
        self.schema_attention.append(item)
        p = self.root / "_needs_attention_schema.json"
        try:
            from .core.diagnostic_store import append_json_list
            saved = append_json_list(self.root, p, item,
                                     source_name="_needs_attention_schema.json")
            self.schema_attention_write_error = ""
            return {"ok": True, "path": str(saved)}
        except Exception as exc:
            self.schema_attention_write_error = str(exc)
            return {"ok": False, "error": str(exc)}

    def _rebuild_assoc_table(self, spec):
        """DB-008: 异常主键/外键约束的重建（先备份；旧表改名 legacy 留证不删；
        新表按标准结构；旧数据逐行拷回新表，仍可被应用访问；冲突行留在 legacy 并登记）。"""
        import time as _t
        name = spec["name"]
        legacy = "%s__legacy_%s" % (name, _t.strftime("%Y%m%d%H%M%S"))
        n = 1
        while self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (legacy,)).fetchone():
            n += 1
            legacy = "%s__legacy_%s_%d" % (
                name, _t.strftime("%Y%m%d%H%M%S"), n)
        old_cols = [r["name"] for r in self.conn.execute(
            'PRAGMA table_info("%s")' % name)]
        copy_cols = [c for c in spec["copy_cols"] if c in old_cols]
        # foreign_keys 只有在事务外切换才生效（前面若有 ALTER/UPDATE 先提交）
        try:
            self.conn.commit()
        except Exception:
            pass
        prev_la = self.conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
        prev_fk = self.conn.execute("PRAGMA foreign_keys").fetchone()[0]
        # 改名必须 legacy_alter_table=ON + foreign_keys=OFF：不把其他表对该表
        # 的 REFERENCES 改写成 legacy 名（否则子表下次打开会被判异常再重建）
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self.conn.execute("PRAGMA legacy_alter_table=ON")
        try:
            self.conn.execute('ALTER TABLE "%s" RENAME TO "%s"'
                              % (name, legacy))
        finally:
            try:
                self.conn.execute("PRAGMA legacy_alter_table=%d"
                                  % (1 if prev_la else 0))
                self.conn.execute("PRAGMA foreign_keys=%d"
                                  % (1 if prev_fk else 0))
            except Exception:
                pass
        try:
            self.conn.execute(spec["ddl"])
            copied = 0
            skipped = 0
            if copy_cols:
                collist = ",".join('"%s"' % c for c in copy_cols)
                ph = ",".join("?" * len(copy_cols))
                rows = self.conn.execute(
                    'SELECT %s FROM "%s"' % (collist, legacy)).fetchall()
                for r in rows:
                    try:
                        self.conn.execute(
                            'INSERT INTO "%s"(%s) VALUES(%s)'
                            % (name, collist, ph), tuple(r))
                        copied += 1
                    except sqlite3.IntegrityError:
                        skipped += 1
            if skipped:
                self._record_schema_attention(
                    name,
                    "rebuilt: copied %d rows; %d row(s) conflict with constraints"
                    " and remain only in legacy table %s (data not deleted)"
                    % (copied, skipped, legacy))
        finally:
            try:
                self.conn.execute("PRAGMA legacy_alter_table=%d"
                                  % (1 if prev_la else 0))
                self.conn.execute("PRAGMA foreign_keys=%d"
                                  % (1 if prev_fk else 0))
            except Exception:
                pass

    def _migrate_quarantine_photo_id_nullable(self):
        """BT-FS-001: 旧库 quarantine.photo_id NOT NULL → 可空（保留隔离历史，
        remove_photo 前置 NULL 不再触发外键错误）。先备份；旧表改名 legacy
        留证（不删数据）；按标准结构建新表并逐行拷回；核对行数；失败回滚。
        幂等：已是可空则不动。"""
        info = self.conn.execute("PRAGMA table_info(quarantine)").fetchall()
        pid_col = next((r for r in info if r["name"] == "photo_id"), None)
        if pid_col is None or int(pid_col["notnull"] or 0) == 0:
            return
        import time as _t
        self._backup_before_migration()
        legacy = "quarantine__legacy_%s" % _t.strftime("%Y%m%d%H%M%S")
        n = 1
        while self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (legacy,)).fetchone():
            n += 1
            legacy = "quarantine__legacy_%s_%d" % (
                _t.strftime("%Y%m%d%H%M%S"), n)
        old_cols = [r["name"] for r in info]
        try:
            self.conn.commit()
        except Exception:
            pass
        prev_fk = self.conn.execute("PRAGMA foreign_keys").fetchone()[0]
        self.conn.execute("PRAGMA foreign_keys=OFF")
        try:
            self.conn.execute(
                'ALTER TABLE quarantine RENAME TO "%s"' % legacy)
            self.conn.execute(
                "CREATE TABLE quarantine("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "photo_id INTEGER REFERENCES photos(id),"
                "op_no TEXT NOT NULL,"
                "quar_path TEXT NOT NULL,"
                "orig_path TEXT NOT NULL,"
                "file_hash TEXT NOT NULL,"
                "moved_at TEXT DEFAULT (datetime('now','localtime')),"
                "restored_at TEXT,"
                "prev_pick TEXT,"
                "prev_note TEXT)")
            known = {"id", "photo_id", "op_no", "quar_path", "orig_path",
                     "file_hash", "moved_at", "restored_at", "prev_pick",
                     "prev_note"}
            copy_cols = [c for c in old_cols if c in known]
            collist = ",".join('"%s"' % c for c in copy_cols)
            self.conn.execute(
                "INSERT INTO quarantine(%s) SELECT %s FROM \"%s\""
                % (collist, collist, legacy))
            old_n = self.conn.execute(
                'SELECT COUNT(*) FROM "%s"' % legacy).fetchone()[0]
            new_n = self.conn.execute(
                "SELECT COUNT(*) FROM quarantine").fetchone()[0]
            if old_n != new_n:
                raise RuntimeError(
                    "quarantine migration row count mismatch: %d != %d"
                    % (old_n, new_n))
            # 数据已完整复制到新表；旧表不再保留（其 FK 仍指向 photos，
            # 保留会导致 remove_photo 触发外键错误）；备份文件已留存。
            self.conn.execute('DROP TABLE "%s"' % legacy)
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass
            try:
                self.conn.execute("DROP TABLE IF EXISTS quarantine")
                self.conn.execute(
                    'ALTER TABLE "%s" RENAME TO quarantine' % legacy)
                self.conn.commit()
            except Exception:
                pass
            raise
        finally:
            try:
                self.conn.execute("PRAGMA foreign_keys=%d"
                                  % (1 if prev_fk else 0))
            except Exception:
                pass

    def _migrate_assoc_tables(self):
        """DB-008: tags/photo_tags、collections/collection_photos 各自分别检查。

        P1 整改（第二轮）：
        - 缺表 → 补建；
        - 缺可补列（created_at / sort_order / added_at）→ ALTER TABLE ADD COLUMN（保留数据）；
        - 主键/外键约束异常但关键列齐全 → 先整库备份，旧表改名 `__legacy__` 留证（不删），
          建标准表并把旧数据逐行拷回（应用仍可访问原数据）；冲突行留 legacy 并登记人工处理；
        - 缺关键列（无法无损重建）→ 不改该表、不建空表、不删数据，登记人工处理状态
          （schema_attention + _needs_attention_schema.json），既有数据原样保留；
        - 幂等：无异常无修改、无备份。
        """
        specs = self._assoc_specs()
        plans = [(spec,) + self._assoc_status(spec) for spec in specs]
        changes = [p for p in plans if p[1] in ("missing", "addable", "rebuild")]
        if changes:
            self._backup_before_migration()     # 所有修改必须先备份
        for spec, st, detail in plans:
            if st == "missing":
                self.conn.execute(spec["ddl"])
            elif st == "addable":
                for col, coldef in spec["addable"]:
                    cols = [r["name"] for r in self.conn.execute(
                        'PRAGMA table_info("%s")' % spec["name"])]
                    if col not in cols:
                        try:
                            self.conn.execute(
                                'ALTER TABLE "%s" ADD COLUMN %s %s'
                                % (spec["name"], col, coldef))
                        except sqlite3.OperationalError as e:
                            # SQLite 对有数据的表不允许 ADD COLUMN 带非常量默认
                            # 表达式（datetime('now','localtime')）→ 按标准结构
                            # 重建：旧表 legacy 留证不删、旧行拷回、新列取默认值
                            if "non-constant default" not in str(e).lower():
                                raise
                            self._rebuild_assoc_table(spec)
                            break
            elif st == "rebuild":
                self._rebuild_assoc_table(spec)
            elif st == "manual":
                self._record_schema_attention(spec["name"], detail)
        if changes:
            self.conn.commit()

    def _dedupe_records(self):
        """自愈: 同一照片同一rank多条记录(0.8.0-test3识别与sidecar回填
        并发写入的历史脏数据)——每条照片每rank只留一条, 优先级:
        人工(确认/复核/手工/改框) > 带候选(top5) > 最新。多鸟照片的
        rank1/rank2不同rank, 不受影响。"""
        dup = self.conn.execute(
            "SELECT photo_id, rank, COUNT(*) n FROM records "
            "GROUP BY photo_id, rank HAVING n>1").fetchall()
        if not dup:
            return
        removed = 0
        for d in dup:
            rows = self.conn.execute(
                "SELECT id, confirmed_code, reviewed, source, top5_json "
                "FROM records WHERE photo_id=? AND rank=? ORDER BY id",
                (d["photo_id"], d["rank"])).fetchall()

            def score(r):
                if r["confirmed_code"] or r["reviewed"] or \
                        r["source"] in ("manual", "rebox"):
                    return 3
                if r["top5_json"] and r["top5_json"] not in ("", "[]"):
                    return 1
                return 0

            # 人工多条都保留(用户可能真的标了两只); 无人工时只留最优一条
            humans = [r for r in rows if score(r) == 3]
            if humans:
                keep_ids = {r["id"] for r in humans}
            else:
                best = max(rows, key=lambda r: (score(r), r["id"]))
                keep_ids = {best["id"]}
            for r in rows:
                if r["id"] not in keep_ids:
                    self.conn.execute("DELETE FROM records WHERE id=?",
                                      (r["id"],))
                    removed += 1
        if removed:
            self.conn.commit()

    def _refresh_species_pinyin_if_stale(self):
        """鸟名多音字词典升级时刷新已有老库的 species 拼音搜索列。"""
        from .core.pinyin import (PINYIN_VERSION, bird_pinyin_initials,
                                  bird_pinyin_normal)
        if self.get_setting("pinyin_version", "") == PINYIN_VERSION:
            return
        rows = self.conn.execute(
            "SELECT code, cn FROM species WHERE cn IS NOT NULL AND cn<>''"
        ).fetchall()
        if not rows:
            return
        updates = [(bird_pinyin_normal(r["cn"]), bird_pinyin_initials(r["cn"]),
                    r["code"]) for r in rows]
        self.conn.executemany(
            "UPDATE species SET cn_pinyin=?, cn_initials=? WHERE code=?",
            updates)
        self.set_setting("pinyin_version", PINYIN_VERSION)
        self.conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=30000")
            # B1 DB-004: 每个连接都要启用外键（SCHEMA 里的 PRAGMA 只对首个连接生效）
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    # ---------- settings ----------
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.conn.commit()

    # ---------- species 目录 ----------
    def species_filled(self) -> bool:
        n = self.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
        return n > 0
    def fill_species(self):
        """从资产填充图鉴(11171种) + 拼音搜索字段 + IUCN。
        cn_name_overrides.json(可选)覆盖个别中文名——默认名取自APK
        catalog_v2.bin, 与国内标准名录不一致的在此修正(2026-11-02:
        brrmin1 褐背山椒鸟→小灰山椒鸟, 与SuperPicky/IOC一致)。"""
        from .core.pinyin import (PINYIN_VERSION, bird_pinyin_initials,
                                  bird_pinyin_normal)
        catalog = json.loads((ASSETS / "data" / "species_catalog.json").read_text(encoding="utf-8"))
        labels = json.loads((ASSETS / "data" / "labels.json").read_text(encoding="utf-8"))
        classifier_codes = {l["code"] for l in labels}
        iucn = load_iucn_status()
        overrides_path = ASSETS / "data" / "cn_name_overrides.json"
        overrides = {}
        if overrides_path.exists():
            try:
                overrides = {k: v for k, v in json.loads(
                    overrides_path.read_text(encoding="utf-8")).items()
                    if not k.startswith("_")}
            except ValueError:
                overrides = {}
        rows = []
        for s in catalog:
            cn = overrides.get(s["code"]) or s["cn"] or s["en"]
            rows.append((
                s["code"], cn, s["en"], s["sci"],
                s["order"][1] or "", s["family"][1] or "", s["genus"][0] or "",
                iucn.get(s["code"], ""), 1 if s["code"] in classifier_codes else 0,
                bird_pinyin_normal(cn), bird_pinyin_initials(cn),
            ))
        # BT-TAX-001: 不得 INSERT OR REPLACE（会删除被 records 外键引用的
        # species 行导致启动失败）——改为 ON CONFLICT(code) DO UPDATE。
        self.conn.executemany(
            "INSERT INTO species(code,cn,en,sci,order_cn,family_cn,genus,"
            "iucn,in_classifier,cn_pinyin,cn_initials) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET "
            "cn=excluded.cn, en=excluded.en, sci=excluded.sci, "
            "order_cn=excluded.order_cn, family_cn=excluded.family_cn, "
            "genus=excluded.genus, iucn=excluded.iucn, "
            "in_classifier=excluded.in_classifier, "
            "cn_pinyin=excluded.cn_pinyin, cn_initials=excluded.cn_initials",
            rows)
        self.set_setting("pinyin_version", PINYIN_VERSION)
        print(f"species filled: {len(rows)}")

    def species_info(self, code: str):
        return self.conn.execute("SELECT * FROM species WHERE code=?", (code,)).fetchone()

    # ---------- photos ----------
    def photo_by_path(self, path: str):
        return self.conn.execute("SELECT * FROM photos WHERE path=?", (path,)).fetchone()

    def existing_hashes(self, hashes: list[str]) -> set[str]:
        if not hashes:
            return set()
        q = ("SELECT file_hash FROM photos WHERE file_hash IN (%s)"
             % ",".join("?" * len(hashes)))
        return {r["file_hash"] for r in self.conn.execute(q, hashes)}

    def add_photo(self, path: str, file_hash: str, size: int, mtime: float,
                  width: int, height: int, batch_id: int,
                  strong_hash: str | None = None, *,
                  commit: bool = True) -> int:
        cur = self.conn.execute(
            "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id,"
            "strong_hash) VALUES(?,?,?,?,?,?,?,?)",
            (path, file_hash, size, mtime, width, height, batch_id,
             strong_hash))
        if commit:
            self.conn.commit()
        return cur.lastrowid

    def photo_count(self) -> int:
        """库内当前照片总数。

        计数规则(引用模式同样适用, 全库唯一口径):
        · 只数 photos 表现存行 —— 「从鸟迹移除」立即减1, 重新导入立即加1;
          原文件丢失(引用模式换电脑)仍计数, 由missing_files另行提示。
        · 时间线总数/状态栏"库内N张"/成就页照片里程碑/时间线全选
          全部取本函数, 不存在第二套口径。
        """
        return self.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]

    def region_for_photo(self, photo_id: int) -> str | None:
        row = self.conn.execute(
            "SELECT b.region_id FROM photos p JOIN batches b ON b.id=p.batch_id "
            "WHERE p.id=?", (photo_id,)).fetchone()
        return row["region_id"] if row else None

    def all_photos(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT p.id, p.path, e.dt_original FROM photos p "
            "LEFT JOIN exif e ON e.photo_id=p.id ORDER BY p.id").fetchall()
        return [dict(r) for r in rows]

    # ---------- exif ----------
    def add_exif(self, photo_id: int, ex: dict):
        self.conn.execute(
            "INSERT OR REPLACE INTO exif(photo_id,dt_original,make,model,lens,iso,"
            "exposure,fnum,focal_len,gps_lat,gps_lon,orientation,artist) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (photo_id, ex.get("dt_original"), ex.get("make"), ex.get("model"),
             ex.get("lens"), ex.get("iso"), ex.get("exposure"), ex.get("fnum"),
             ex.get("focal_len"), ex.get("gps_lat"), ex.get("gps_lon"),
             ex.get("orientation"), ex.get("artist")))
        self.conn.commit()

    # ---------- records ----------
    def has_human_record(self, photo_id: int) -> bool:
        """该照片是否有人工痕迹(确认/复核/手工标注/改框)。

        自动识别结果一律不得覆盖人工结果(2026-11-05: sidecar回填与
        识别并发时, 两套rank=1同时存在→查看器显示两个"主鸟")。"""
        row = self.conn.execute(
            "SELECT 1 FROM records WHERE photo_id=? AND "
            "(confirmed_code IS NOT NULL OR reviewed=1 "
            " OR source IN ('manual','rebox')) LIMIT 1",
            (photo_id,)).fetchone()
        return row is not None

    def add_records(self, photo_id: int, recs: list[dict]):
        # 幂等: 同一照片的自动识别结果整体替换(此前直接INSERT, 识别与
        # sidecar回填并发时产生重复rank——查看器两个"主鸟", 0.8.0-test3)
        if recs and self.has_human_record(photo_id):
            return                      # 人工结果优先, 自动结果不落库
        self.conn.execute("DELETE FROM records WHERE photo_id=?", (photo_id,))
        for i, r in enumerate(recs, 1):
            top5 = [{"code": t["code"], "prob": t["prob"]} for t in r.get("top5", [])]
            self.conn.execute(
                "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
                "box_json,top5_json,eye_json) VALUES(?,?,?,?,?,?,?,?)",
                (photo_id, r["species_code"], i, r.get("confidence", 0),
                 r.get("source", "detect"), json.dumps(r.get("box")),
                 json.dumps(top5, ensure_ascii=False),
                 json.dumps(r.get("eye")) if r.get("eye") else None))
        if recs:
            self.conn.execute("UPDATE photos SET cand_json=NULL WHERE id=?",
                              (photo_id,))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def pending_photo_ids(self) -> list[int]:
        rows = self.conn.execute(
            "SELECT p.id FROM photos p "
            "LEFT JOIN records r ON r.photo_id=p.id "
            "WHERE r.id IS NULL AND p.rec_fail < 3 "
            "AND IFNULL(p.is_video,0)=0 ORDER BY p.id").fetchall()
        return [r["id"] for r in rows]

    def bump_rec_fail(self, photo_id: int):
        self.conn.execute("UPDATE photos SET rec_fail=rec_fail+1 WHERE id=?",
                          (photo_id,))
        self.conn.commit()

    def mark_no_bird(self, photo_id: int):
        """识别完成但没写出鸟种(raw<写名下限/名录落空/无检测/非鸟):
        不再自动重试, 照片保留在时间线, 可在查看器手工标注。
        cand_json清空(0.2~0.5的低置信已改为写名进待复核, 2026-11-02傍晚,
        旧库残留的候选不再展示)。"""
        self.conn.execute(
            "UPDATE photos SET rec_fail=3, cand_json=NULL, "
            "eye_vis=NULL, beak_vis=NULL, head_sharpness=NULL, "
            "crop_aesthetic=NULL, auto_rating=NULL, auto_reason=NULL "
            "WHERE id=?", (photo_id,))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def mark_not_bird(self, photo_id: int):
        """待复核「不是鸟」: 撤回该照片的识别记录并标为无鸟(未识别)。
        用于检测器把蛇/其他动物误检成鸟的情况(2026-11-02用户语义:
        没鸟的进未识别)。照片仍在时间线, 可随时重新识别/手工标注。"""
        self.conn.execute("DELETE FROM records WHERE photo_id=?", (photo_id,))
        self.conn.execute(
            "UPDATE photos SET rec_fail=3, cand_json=NULL, "
            "eye_vis=NULL, beak_vis=NULL, head_sharpness=NULL, "
            "crop_aesthetic=NULL, auto_rating=NULL, auto_reason=NULL "
            "WHERE id=?", (photo_id,))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def reset_recognition(self, photo_ids: list[int], scope: str = "all"):
        """批量重新识别前清记录。scope='all'=全量(人工确认一并清除,
        旧行为); scope='pending'=增量(1.0冲刺②)——只处理**无人工痕迹**
        的照片(未识别/待复核/低置信都在其中), 人工确认过的照片完全不
        动(识别永不覆盖人工结果)。返回实际重置的photo_id列表。"""
        ids = list(photo_ids)
        if scope == "pending":
            ids = [pid for pid in ids if not self._has_human_edit(pid)]
        for pid in ids:
            self.conn.execute("DELETE FROM records WHERE photo_id=?", (pid,))
            # 识别状态与评星状态一致: 旧评星/指标随识别重置清空(待评队列
            # 只看 auto_rating IS NULL), 否则旧无鸟/旧星级阻止重评;
            # 人工星 rating / aesthetic / sharpness 一律不动。
            self.conn.execute(
                "UPDATE photos SET rec_fail=0, cand_json=NULL, "
                "eye_vis=NULL, beak_vis=NULL, head_sharpness=NULL, "
                "crop_aesthetic=NULL, auto_rating=NULL, auto_reason=NULL "
                "WHERE id=?", (pid,))
        if ids:
            self._mark_dirty_tx(photo_ids=ids)
            self.conn.commit()
        return ids

    def _has_human_edit(self, photo_id: int) -> bool:
        """照片识别记录里是否有人工痕迹(reviewed=1、confirmed_code 或
        source='manual'/'rebox')。与 core.sidecar._has_human_edit 同语义
        (库侧单源)；BT-AI-001: 增量重识别不得删除画框/manual 记录。"""
        row = self.conn.execute(
            "SELECT 1 FROM records WHERE photo_id=? AND (reviewed=1 OR "
            "confirmed_code IS NOT NULL OR source IN ('manual','rebox')) "
            "LIMIT 1", (photo_id,)).fetchone()
        return bool(row)

    # ---------- 标签/作品集(1.0冲刺⑭⑮) ----------

    def tags_list(self) -> list[dict]:
        """全部标签+使用计数(名称升序; 用户数据名不翻译)。"""
        rows = self.conn.execute(
            "SELECT t.id, t.name, COUNT(pt.photo_id) AS n FROM tags t "
            "LEFT JOIN photo_tags pt ON pt.tag_id=t.id "
            "GROUP BY t.id ORDER BY t.name").fetchall()
        return [dict(r) for r in rows]

    def tag_create(self, name: str, commit: bool = True) -> int:
        """建标签(同名幂等, 返回tag_id)。commit=False 供同事务调用方使用。"""
        name = (name or "").strip()
        if not name:
            raise ValueError("empty tag name")
        self.conn.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (name,))
        if commit:
            self.conn.commit()
        return self.conn.execute(
            "SELECT id FROM tags WHERE name=?", (name,)).fetchone()["id"]

    def tag_delete(self, tag_id: int):
        """删标签(关联随ON DELETE CASCADE; 主连接才可靠, 显式双删)。
        BT-TAG-001: 删除前收集关联照片路径，提交后标 Sidecar 脏，
        避免已写出的 .birdtrace.json 残留旧标签并在其他电脑回填复活。"""
        paths = [r["path"] for r in self.conn.execute(
            "SELECT p.path FROM photos p JOIN photo_tags pt ON pt.photo_id=p.id "
            "WHERE pt.tag_id=?", (tag_id,)).fetchall()]
        self.conn.execute("DELETE FROM photo_tags WHERE tag_id=?", (tag_id,))
        self.conn.execute("DELETE FROM tags WHERE id=?", (tag_id,))
        if paths:
            self._mark_dirty_tx(paths=paths)
        self.conn.commit()

    def tags_of(self, photo_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT t.name FROM tags t JOIN photo_tags pt ON pt.tag_id=t.id "
            "WHERE pt.photo_id=? ORDER BY t.name", (photo_id,)).fetchall()
        return [r["name"] for r in rows]

    def photo_tags_set(self, photo_id: int, names: list[str]):
        """整批设置照片标签(差量同步; 标签名不存在则顺手建)。"""
        want = [n.strip() for n in (names or []) if n.strip()]
        have = {r["tag_id"]: r["name"] for r in self.conn.execute(
            "SELECT t.id AS tag_id, t.name FROM tags t "
            "JOIN photo_tags pt ON pt.tag_id=t.id WHERE pt.photo_id=?",
            (photo_id,)).fetchall()}
        try:
            for name in want:
                tid = self.tag_create(name, commit=False)
                if tid not in have:
                    self.conn.execute(
                        "INSERT OR IGNORE INTO photo_tags(photo_id, tag_id) "
                        "VALUES(?,?)", (photo_id, tid))
            want_names = set(want)
            for tid, name in have.items():
                if name not in want_names:
                    self.conn.execute(
                        "DELETE FROM photo_tags WHERE photo_id=? AND tag_id=?",
                        (photo_id, tid))
            self._mark_dirty_tx(photo_ids=[photo_id])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def collections_list(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT c.id, c.name, c.created_at, "
            "  COUNT(cp.photo_id) AS n FROM collections c "
            "LEFT JOIN collection_photos cp ON cp.collection_id=c.id "
            "GROUP BY c.id ORDER BY c.created_at DESC, c.id DESC").fetchall()
        return [dict(r) for r in rows]

    def collection_create(self, name: str) -> int:
        name = (name or "").strip()
        if not name:
            raise ValueError("empty collection name")
        self.conn.execute(
            "INSERT OR IGNORE INTO collections(name) VALUES(?)", (name,))
        self.conn.commit()
        return self.conn.execute(
            "SELECT id FROM collections WHERE name=?", (name,)).fetchone()["id"]

    def collection_delete(self, collection_id: int):
        """删作品集(成员关系随删, 照片记录不受影响)。"""
        self.conn.execute(
            "DELETE FROM collection_photos WHERE collection_id=?",
            (collection_id,))
        self.conn.execute("DELETE FROM collections WHERE id=?",
                          (collection_id,))
        self.conn.commit()

    def collection_rename(self, collection_id: int, name: str):
        """重命名作品集(UI重设计c4; 空名/重名 ValueError)。"""
        name = (name or "").strip()
        if not name:
            raise ValueError("empty collection name")
        dup = self.conn.execute(
            "SELECT id FROM collections WHERE name=? AND id<>?",
            (name, collection_id)).fetchone()
        if dup:
            raise ValueError("duplicate collection name")
        self.conn.execute("UPDATE collections SET name=? WHERE id=?",
                          (name, collection_id))
        self.conn.commit()

    def collection_cover(self, collection_id: int) -> int | None:
        """集内封面照片id(UI重设计c4): 标记档位最高, 同档 aesthetic 最高
        (并列取主记录置信高), 空集 None。缩略图管线由调用方走
        media.ensure_thumbnail。"""
        row = self.conn.execute(
            "SELECT cp.photo_id FROM collection_photos cp "
            "LEFT JOIN photos p ON p.id=cp.photo_id "
            "LEFT JOIN v_records v ON v.photo_id=cp.photo_id AND v.rank=1 "
            "WHERE cp.collection_id=? "
            f"ORDER BY {mark_tier_sql('p')} DESC, "
            "IFNULL(p.aesthetic, -1) DESC, IFNULL(v.confidence, 0) DESC, "
            "cp.sort_order, cp.photo_id LIMIT 1",
            (collection_id,)).fetchone()
        return row["photo_id"] if row else None

    def collection_stats(self, collection_id: int) -> dict:
        """集内概览(UI重设计c4): 张数/鸟种数/首末拍摄日期(卡片展示用)。"""
        pids = self.collection_photos_of(collection_id)
        n_sp = n = 0
        d1 = d2 = None
        if pids:
            ph = ",".join("?" * len(pids))
            row = self.conn.execute(
                f"SELECT COUNT(DISTINCT v.eff_code) c FROM v_records v "
                f"WHERE v.photo_id IN ({ph})", pids).fetchone()
            n_sp = row["c"]
            n = len(pids)
            row = self.conn.execute(
                f"SELECT MIN(e.dt_original) a, MAX(e.dt_original) b "
                f"FROM exif e WHERE e.photo_id IN ({ph})", pids).fetchone()
            d1, d2 = row["a"], row["b"]
        return {"n": n, "species": n_sp, "first": d1, "last": d2}

    def collection_photos_of(self, collection_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT photo_id FROM collection_photos WHERE collection_id=? "
            "ORDER BY sort_order, photo_id", (collection_id,)).fetchall()
        return [r["photo_id"] for r in rows]

    def collections_of(self, photo_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT c.id, c.name FROM collections c "
            "JOIN collection_photos cp ON cp.collection_id=c.id "
            "WHERE cp.photo_id=? ORDER BY c.name", (photo_id,)).fetchall()
        return [dict(r) for r in rows]

    def collection_set_photos(self, collection_id: int, photo_ids: list[int]):
        """整批重设作品集成员(差量同步; 追加的sort_order=当前max+序)。"""
        have = {r["photo_id"] for r in self.conn.execute(
            "SELECT photo_id FROM collection_photos WHERE collection_id=?",
            (collection_id,)).fetchall()}
        nxt = self.conn.execute(
            "SELECT IFNULL(MAX(sort_order),0)+1 FROM collection_photos "
            "WHERE collection_id=?", (collection_id,)).fetchone()[0]
        want = list(dict.fromkeys(photo_ids or []))
        try:
            for pid in want:
                if pid not in have:
                    self.conn.execute(
                        "INSERT OR IGNORE INTO collection_photos(collection_id,"
                        "photo_id,sort_order) VALUES(?,?,?)",
                        (collection_id, pid, nxt))
                    nxt += 1
            want_set = set(want)
            for pid in have:
                if pid not in want_set:
                    self.conn.execute(
                        "DELETE FROM collection_photos WHERE collection_id=? "
                        "AND photo_id=?", (collection_id, pid))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def collection_sync_from_pick(self, collection_id: int,
                                  pick: str = "keep") -> dict:
        """作品集与标记同步(收口与长远 WP-M M3「保留就是作品」): 把成员
        整体替换成当前所有打了给定三态(pick, 默认 keep)的照片——删掉不在
        其中的成员关系、补上缺的, 只动成员关系不动照片与标注。
        返回 {"added": 新增, "removed": 移出, "total": 现有张数}。"""
        if pick not in ("keep", "pending", "reject"):
            raise ValueError(f"bad pick: {pick!r}")
        want = [r["id"] for r in self.conn.execute(
            "SELECT id FROM photos WHERE pick=? ORDER BY id", (pick,))]
        before = set(self.collection_photos_of(collection_id))
        self.collection_set_photos(collection_id, want)
        after = set(self.collection_photos_of(collection_id))
        return {"added": len(after - before), "removed": len(before - after),
                "total": len(after)}

    # ---------- 作品集清单导出/导入(收口与长远 WP-G2, 第10节) ----------

    COLL_IO_FORMAT = "birdtrace-collections"
    COLL_IO_VERSION = 1

    def collections_export_json(self, collection_ids=None) -> dict:
        """作品集→可交换清单: 成员按库内顺序用 file_hash 表示,
        exported_at=本地时间 ISO 串。collection_ids=None 导出全部
        (collections_list 现有顺序); 没有任何集时导出空清单(合法)。"""
        from datetime import datetime
        cols = []
        if collection_ids is None:
            cols = self.collections_list()
        else:
            for cid in collection_ids:
                row = self.conn.execute(
                    "SELECT id, name FROM collections WHERE id=?",
                    (cid,)).fetchone()
                if row:
                    cols.append(dict(row))
        out = []
        for c in cols:
            hashes = [r["file_hash"] for r in self.conn.execute(
                "SELECT p.file_hash FROM collection_photos cp "
                "JOIN photos p ON p.id=cp.photo_id WHERE cp.collection_id=? "
                "ORDER BY cp.sort_order, cp.photo_id", (c["id"],))]
            out.append({"name": c["name"], "members": hashes})
        return {"format": self.COLL_IO_FORMAT,
                "version": self.COLL_IO_VERSION,
                "exported_at": datetime.now().isoformat(timespec="seconds"),
                "collections": out}

    def collections_import_json(self, data: dict) -> dict:
        """清单→作品集: data 是已解析的 dict; format/version/结构不对抛
        ValueError(文案=「不是鸟迹的作品集清单文件」)。成员按 file_hash
        匹配(库里同指纹多条取 id 最小), 本库没有的计入 missing 不建成员。
        中途出错整体回滚不留半截。返回 {"collections": 新建集数,
        "linked": 成功建立的成员关系数(全部集合计), "missing": 缺照片数}。"""
        err = t("不是鸟迹的作品集清单文件",
                "This is not a BirdTrace collections manifest")
        if not isinstance(data, dict) \
                or data.get("format") != self.COLL_IO_FORMAT \
                or data.get("version") != self.COLL_IO_VERSION \
                or not isinstance(data.get("collections"), list):
            raise ValueError(err)
        colls = []
        for c in data["collections"]:
            if not isinstance(c, dict) \
                    or not isinstance(c.get("name"), str) \
                    or not isinstance(c.get("members"), list) \
                    or not all(isinstance(h, str) for h in c["members"]) \
                    or not c["name"].strip():
                raise ValueError(err)
            colls.append((c["name"].strip(), c["members"]))
        linked = missing = 0
        try:
            for name, members in colls:
                cid = self._collection_create_import(name)
                for i, h in enumerate(members):
                    row = self.conn.execute(
                        "SELECT id FROM photos WHERE file_hash=? "
                        "ORDER BY id LIMIT 1", (h,)).fetchone()
                    if row is None:
                        missing += 1
                        continue
                    cur = self.conn.execute(
                        "INSERT OR IGNORE INTO collection_photos("
                        "collection_id,photo_id,sort_order) VALUES(?,?,?)",
                        (cid, row["id"], i + 1))
                    if cur.rowcount > 0:
                        linked += 1
            self.conn.commit()
        except Exception:
            self.conn.rollback()      # 不留半截作品集
            raise
        return {"collections": len(colls), "linked": linked,
                "missing": missing}

    def _collection_create_import(self, name: str) -> int:
        """导入用建集(不提交, 由 collections_import_json 统一提交):
        同名已存在依次改叫「名 (导入)」「名 (导入 2)」「名 (导入 3)」…"""
        sfx = t("导入", "imported")
        k = 1
        while True:
            cand = name if k == 1 else \
                (f"{name} ({sfx})" if k == 2 else f"{name} ({sfx} {k - 1})")
            if not self.conn.execute(
                    "SELECT 1 FROM collections WHERE name=?",
                    (cand,)).fetchone():
                self.conn.execute(
                    "INSERT INTO collections(name) VALUES(?)", (cand,))
                return self.conn.execute(
                    "SELECT id FROM collections WHERE name=?",
                    (cand,)).fetchone()["id"]
            k += 1

    # ---------- 版权信息(1.0冲刺⑰, 三态单源) ----------

    CP_FIELDS = ("creator", "copyright_owner", "copyright_notice",
                 "credit_line", "rights_usage_terms")

    def copyright_defaults_set(self, **kw):
        """库级默认版权(设置页表单; 存settings.copyright_defaults JSON)。"""
        cur = json.loads(self.get_setting("copyright_defaults", "{}") or "{}")
        for k, v in kw.items():
            if k in self.CP_FIELDS:
                cur[k] = (v or "").strip()
        self.set_setting("copyright_defaults", json.dumps(cur, ensure_ascii=False))

    def copyright_defaults_get(self) -> dict:
        try:
            obj = json.loads(self.get_setting("copyright_defaults", "{}")
                             or "{}")
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}

    def set_photo_copyright(self, photo_id: int, overrides: dict):
        """照片级版权覆盖(三态): 字段值=覆盖, None=明确清空(不继承
        库级默认), 不出现的字段=继承。只存JSON不碰原图EXIF(写回只走
        ⑪的显式开关)。"""
        self.conn.execute("UPDATE photos SET cp_json=? WHERE id=?",
                          (json.dumps(overrides or {}, ensure_ascii=False),
                           photo_id))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def effective_copyright(self, photo_id: int) -> dict:
        """统一有效版权(单源): 照片级覆盖>照片级清空>库级默认。
        静态站展示/XMP写回/分享卡署名都必须调本接口, 不得各自实现
        字段合并。EXIF Artist不作数据源(只在分享卡默认值链尾回落)。"""
        base = self.copyright_defaults_get()
        row = self.conn.execute("SELECT cp_json FROM photos WHERE id=?",
                                (photo_id,)).fetchone() if photo_id else None
        if row and row["cp_json"]:
            try:
                over = json.loads(row["cp_json"])
            except ValueError:
                over = {}
            if isinstance(over, dict):
                for k in self.CP_FIELDS:
                    if k in over:
                        base[k] = over[k] if over[k] is not None else ""
        return {k: base.get(k, "") for k in self.CP_FIELDS}

    def set_confirmed(self, record_id: int, code: str | None):
        """人工确认/纠正: 写confirmed_code并标记已复核。"""
        self.conn.execute(
            "UPDATE records SET confirmed_code=?, reviewed=1 WHERE id=?",
            (code, record_id))
        self._mark_dirty_tx(record_id=record_id)
        self.conn.commit()
        self._xmp_touch(record_id=record_id)   # ⑪可选写回(设置默认关)

    # ---------- P1-11: XMP 写回后文件指纹刷新与失败恢复 ----------
    def _identity_pending_path(self):
        return self.root / "xmp_identity_pending.json"

    def _write_identity_pending(self, items):
        from .core.db_safety import write_replace_atomic
        data = json.dumps(list(items), ensure_ascii=False, indent=1).encode("utf-8")
        write_replace_atomic(self._identity_pending_path(), data)

    def _identity_queue_item_valid(self, it) -> str:
        """A3: 校验一个待刷新队列条目的字段/类型；返回错误描述（空串=有效）。"""
        if not isinstance(it, dict):
            return "entry is not an object"
        pid = it.get("photo_id")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return "photo_id must be a positive integer"
        path = it.get("path")
        if not isinstance(path, str) or not path.strip():
            return "path must be a non-empty string"
        for key in ("new_hash", "strong_hash", "error", "queued_at", "last_error"):
            v = it.get(key)
            if v is not None and not isinstance(v, str):
                return "%s must be a string or null" % key
        sz = it.get("size")
        if sz is not None and (isinstance(sz, bool) or not isinstance(sz, int)
                               or sz < 0):
            return "size must be a non-negative integer or null"
        mt = it.get("mtime")
        if mt is not None and (isinstance(mt, bool)
                               or not isinstance(mt, (int, float))):
            return "mtime must be a number or null"
        return ""

    def _queue_identity_refresh(self, photo_id, path, new_hash, size, mtime,
                                error: str, strong_hash=None) -> bool:
        try:
            import time
            from .core.diagnostic_store import (preserve_corrupt_evidence,
                                                 read_json_list)
            p = self._identity_pending_path()
            st = read_json_list(p)
            if st["status"] in ("corrupt", "unreadable"):
                # 损坏队列绝不覆盖；保留原件 + 独立诊断证据
                ev = ""
                if st["status"] == "corrupt":
                    try:
                        ev = str(preserve_corrupt_evidence(
                            self.root, p, st.get("raw_bytes"),
                            st.get("error") or "corrupt"))
                    except Exception:
                        ev = ""
                self._last_identity_queue_error = (
                    "identity pending file %s%s" % (
                        st["status"], " (evidence: %s)" % ev if ev else ""))
                return False
            items = list(st["items"]) if st["status"] == "ok" else []
            items = [x for x in items if not (
                isinstance(x, dict) and not isinstance(x.get("photo_id"), bool)
                and x.get("photo_id") == photo_id)]
            item = {"photo_id": int(photo_id), "path": str(path),
                    "new_hash": new_hash, "strong_hash": strong_hash,
                    "size": (int(size) if size is not None else None),
                    "mtime": (float(mtime) if mtime is not None else None),
                    "error": str(error),
                    "queued_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            items.append(item)
            self._write_identity_pending(items)
            self._last_identity_queue_error = ""
            return True
        except Exception as exc:
            self._last_identity_queue_error = str(exc)
            return False

    def _clear_identity_pending_for(self, photo_id: int) -> dict:
        """成功刷新后清除同一照片的队列项；损坏队列不覆盖只报告。"""
        try:
            from .core.diagnostic_store import (preserve_corrupt_evidence,
                                                 read_json_list)
            p = self._identity_pending_path()
            st = read_json_list(p)
            if st["status"] == "missing":
                return {"ok": True, "cleared": False}
            if st["status"] in ("corrupt", "unreadable"):
                if st["status"] == "corrupt":
                    try:
                        preserve_corrupt_evidence(
                            self.root, p, st.get("raw_bytes"),
                            st.get("error") or "corrupt")
                    except Exception:
                        pass
                return {"ok": False, "cleared": False,
                        "error": "identity pending file %s" % st["status"]}
            items = list(st["items"]) if st["status"] == "ok" else []
            rem = [x for x in items if not (
                isinstance(x, dict) and not isinstance(x.get("photo_id"), bool)
                and x.get("photo_id") == int(photo_id))]
            if len(rem) == len(items):
                return {"ok": True, "cleared": False}
            if rem:
                self._write_identity_pending(rem)
            else:
                p.unlink(missing_ok=True)
            return {"ok": True, "cleared": True}
        except Exception as exc:
            return {"ok": False, "cleared": False, "error": str(exc)}

    def _write_identity_error_diag(self, photo_id, path, error, new_hash,
                                   old_hash) -> str:
        try:
            from .core.diagnostic_store import preserve_corrupt_evidence
            doc = {"photo_id": photo_id, "path": str(path),
                   "error": str(error), "old_hash": old_hash,
                   "new_hash": new_hash,
                   "stage": "xmp_db_identity_refresh"}
            p = preserve_corrupt_evidence(
                self.root, Path(str(path) + "#identity"),
                json.dumps(doc, ensure_ascii=False).encode("utf-8"),
                "xmp_identity_refresh_failed")
            return str(p)
        except Exception:
            return ""

    def refresh_photo_file_identity(self, photo_id: int) -> dict:
        """XMP 写回成功后完整刷新 photos.file_hash/strong_hash/size/mtime（A1）。

        同一内容快照计算快速指纹+完整 SHA-256；任何读取/stat/hash/DB 更新失败
        都回滚并可靠进入待刷新队列 + 诊断，不把失败伪装成成功；成功后才清除
        该照片队列任务。
        """
        row = self.conn.execute(
            "SELECT path, file_hash, strong_hash, size, mtime FROM photos WHERE id=?",
            (photo_id,)).fetchone()
        if not row:
            return {"ok": False, "error": "photo_not_found", "queued": False}
        p = Path(row["path"])
        old_hash = str(row["file_hash"] or "")
        old_strong = str(row["strong_hash"] or "")
        old_size = int(row["size"] or 0)
        old_mtime = float(row["mtime"] or 0.0)
        try:
            ident = _identity_snapshot(p)
        except Exception as exc:
            # A2: stat/read/hash 任一步失败也必须入队，不得直接丢弃刷新任务
            queued = self._queue_identity_refresh(
                int(photo_id), row["path"], None, None, None, str(exc))
            diag = self._write_identity_error_diag(
                int(photo_id), row["path"], str(exc), "", old_hash)
            return {"ok": False, "changed": None, "old_hash": old_hash,
                    "error": "identity snapshot failed: %s" % exc,
                    "queued": queued, "diagnostics": diag,
                    "queue_error": getattr(self, "_last_identity_queue_error", "")}
        new_hash = ident["file_hash"]
        new_strong = ident["strong_hash"]
        new_size = int(ident["size"])
        new_mtime = float(ident["mtime"])
        changed = (new_hash != old_hash or new_strong != old_strong
                   or old_size != new_size
                   or abs(old_mtime - new_mtime) > 1e-6)
        if not changed:
            cleared = self._clear_identity_pending_for(int(photo_id))
            return {"ok": True, "changed": False, "old_hash": old_hash,
                    "new_hash": new_hash, "strong_hash": new_strong,
                    "size": new_size, "mtime": new_mtime, "queued": False,
                    "pending_cleared": cleared.get("ok", False)}
        try:
            cur = self.conn.execute(
                "UPDATE photos SET file_hash=?, strong_hash=?, size=?, mtime=? "
                "WHERE id=? AND path=?",
                (new_hash, new_strong, new_size, new_mtime,
                 int(photo_id), row["path"]))
            if cur.rowcount != 1:
                raise RuntimeError("photo row changed when refreshing hash")
            self._mark_dirty_tx(photo_ids=[photo_id])
            self.conn.commit()
            cleared = self._clear_identity_pending_for(int(photo_id))
            return {"ok": True, "changed": True, "old_hash": old_hash,
                    "new_hash": new_hash, "strong_hash": new_strong,
                    "size": new_size, "mtime": new_mtime, "queued": False,
                    "pending_cleared": cleared.get("ok", False),
                    "pending_clear_error": cleared.get("error") or ""}
        except Exception as exc:
            try:
                if self.conn.in_transaction:
                    self.conn.rollback()
            except Exception:
                pass
            queued = self._queue_identity_refresh(
                int(photo_id), row["path"], new_hash, new_size,
                new_mtime, str(exc), strong_hash=new_strong)
            diag = self._write_identity_error_diag(
                int(photo_id), row["path"], str(exc), new_hash, old_hash)
            return {"ok": False, "changed": True, "old_hash": old_hash,
                    "new_hash": new_hash, "strong_hash": new_strong,
                    "error": str(exc), "queued": queued,
                    "queue_error": getattr(self, "_last_identity_queue_error", ""),
                    "diagnostics": diag}

    def process_pending_file_identities(self) -> dict:
        """启动恢复：重试 XMP 写回后失败的文件指纹刷新队列（A1-A3）。

        完整刷新 strong_hash/file_hash/size/mtime；无效条目保留原始证据+
        诊断且不丢弃，有效条目不受坏条目影响；只有照片已删除或刷新成功才
        移除任务。损坏队列文件保留原样并报告。
        """
        p = self._identity_pending_path()
        if not p.is_file():
            return {"ok": True, "updated": [], "remaining": 0, "invalid": 0}
        from .core.diagnostic_store import (preserve_corrupt_evidence,
                                             read_json_list)
        st = read_json_list(p)
        if st["status"] in ("corrupt", "unreadable"):
            diag = ""
            if st["status"] == "corrupt":
                try:
                    diag = str(preserve_corrupt_evidence(
                        self.root, p, st.get("raw_bytes"),
                        st.get("error") or "corrupt"))
                except Exception:
                    pass
            return {"ok": False, "updated": [], "remaining": None,
                    "invalid": 0,
                    "error": "identity pending file %s: %s"
                             % (st["status"], st.get("error") or ""),
                    "diagnostics": diag}
        items = list(st["items"]) if st["status"] == "ok" else []
        updated, remaining, errors, invalid_items = [], [], [], []
        invalid_count = 0
        for idx, it in enumerate(items):
            verr = self._identity_queue_item_valid(it)
            if verr:
                invalid_count += 1
                invalid_items.append({"index": idx, "entry": it,
                                      "error": verr})
                remaining.append(it)     # A3: 保留原始坏条目，不静默丢弃
                errors.append("entry #%d invalid: %s" % (idx, verr))
                continue
            pid = int(it["photo_id"])
            try:
                row = self.conn.execute(
                    "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
                if not row:
                    continue        # 已确认照片删除：允许移除该任务
                fp = Path(row["path"])
                if not fp.is_file():
                    raise FileNotFoundError("photo file missing: %s" % fp)
                ident = _identity_snapshot(fp)
                cur = self.conn.execute(
                    "UPDATE photos SET file_hash=?, strong_hash=?, size=?, "
                    "mtime=? WHERE id=?",
                    (ident["file_hash"], ident["strong_hash"],
                     int(ident["size"]), float(ident["mtime"]), pid))
                if cur.rowcount != 1:
                    raise RuntimeError("photo row missing while updating")
                self._mark_dirty_tx(photo_ids=[pid])
                self.conn.commit()
                updated.append(pid)
            except Exception as exc:
                try:
                    if self.conn.in_transaction:
                        self.conn.rollback()
                except Exception:
                    pass
                it2 = dict(it)
                it2["last_error"] = str(exc)
                remaining.append(it2)
                errors.append("photo %d: %s" % (pid, exc))
        diag_invalid = ""
        if invalid_items:
            try:
                diag_invalid = str(preserve_corrupt_evidence(
                    self.root, str(p) + "#invalid",
                    json.dumps(invalid_items, ensure_ascii=False,
                               default=str).encode("utf-8"),
                    "invalid identity pending entries"))
            except Exception:
                diag_invalid = ""
        write_err = ""
        try:
            if remaining:
                self._write_identity_pending(remaining)
            else:
                p.unlink(missing_ok=True)
        except Exception as exc:
            write_err = "failed to rewrite pending queue: %s" % exc
            errors.append(write_err)
        ok = (not remaining) and (not errors)
        return {"ok": ok, "updated": updated, "remaining": len(remaining),
                "invalid": invalid_count, "errors": errors,
                "diagnostics": diag_invalid}

    def _xmp_touch(self, record_id: int):
        """⑪XMP写回钩子: 设置开启且为JPEG时, 人工确认后把生效鸟种/
        日期/版权写进原图XMP(原子写, 失败静默——绝不影响确认本身)。"""
        try:
            if self.get_setting("xmp_writeback", "0") != "1":
                return
            r = self.conn.execute(
                "SELECT photo_id FROM records WHERE id=?",
                (record_id,)).fetchone()
            if r:
                from .core.xmp_write import maybe_write_for_photo
                maybe_write_for_photo(self, r["photo_id"])
        except Exception:
            pass

    def set_species_batch(self, photo_ids: list[int], to_code: str,
                          from_code: str | None = None) -> int:
        """批量改判鸟种(鸟种库多选): 所选照片里生效鸟种=from_code的记录
        写confirmed_code=to_code并标已复核; from_code=None时不限来源种。
        只动人工确认值, AI原值(species_code)与top5不动, 统计走eff_code
        自动跟上。多鸟照片里其他种的记录不受影响。返回改动记录数。"""
        n = 0
        try:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
            for pid in photo_ids:
                rows = self.conn.execute(
                    "SELECT id, species_code, confirmed_code FROM records "
                    "WHERE photo_id=?", (pid,)).fetchall()
                for r in rows:
                    eff = r["confirmed_code"] or r["species_code"]
                    if eff == to_code:
                        continue
                    if from_code is not None and eff != from_code:
                        continue
                    self.conn.execute(
                        "UPDATE records SET confirmed_code=?, reviewed=1 "
                        "WHERE id=?", (to_code, r["id"]))
                    n += 1
            self._mark_dirty_tx(photo_ids=list(photo_ids))
            self.conn.commit()
        except Exception:
            try:
                if self.conn.in_transaction:
                    self.conn.rollback()
            except Exception:
                pass
            raise
        if n and self.get_setting("xmp_writeback", "0") == "1":
            for pid in photo_ids:   # ⑪批量改判同样写回(失败静默)
                try:
                    from .core.xmp_write import maybe_write_for_photo
                    maybe_write_for_photo(self, pid)
                except Exception:
                    pass
        return n

    # ---------- 选片工作流(1.0冲刺①+⑨culling, 2026-11-18) ----------

    def set_rating(self, photo_ids, rating: int) -> int:
        """人工星级(0=清星, 1~5)。与AI美学分(aesthetic列)互不干扰:
        重识别/美学重算永不覆盖人工评分。sidecar随标注走(已有编辑优先)。"""
        rating = max(0, min(5, int(rating)))
        ids = list(photo_ids)
        if not ids:
            return 0
        q = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"UPDATE photos SET rating=? WHERE id IN ({q})", [rating] + ids)
        self._mark_dirty_tx(photo_ids=ids)
        if not getattr(self, "_hold_commit", False):
            self.conn.commit()
        return cur.rowcount

    def set_pick(self, photo_ids, pick: str, note: str | None = None) -> int:
        """选片三态: 'keep'保留/'pending'待定/'reject'拒绝/''清除;
        note=备注(只记库不碰文件)。pick非空且note未提供(None)→只改
        三态保留原备注(批量打三态不清备注, 2026-12-13); note显式给出
        (含空串=清空备注)才改写; pick=''且note未提供(None)时清态并清备注，
        pick=''且显式给note时清态并写回该备注（供撤销还原）。"""
        if pick not in ("", "keep", "pending", "reject"):
            raise ValueError(f"bad pick: {pick!r}")
        ids = list(photo_ids)
        if not ids:
            return 0
        q = ",".join("?" * len(ids))
        if pick:
            if note is None:   # 未提供备注: 批量打三态不清已有备注
                cur = self.conn.execute(
                    f"UPDATE photos SET pick=? WHERE id IN ({q})",
                    [pick] + ids)
            else:              # 显式给出(空串=清空备注)
                cur = self.conn.execute(
                    f"UPDATE photos SET pick=?, pick_note=? WHERE id IN ({q})",
                    [pick, note] + ids)
        else:
            if note is None:
                cur = self.conn.execute(
                    f"UPDATE photos SET pick='', pick_note='' WHERE id IN ({q})",
                    ids)
            else:
                cur = self.conn.execute(
                    f"UPDATE photos SET pick='', pick_note=? WHERE id IN ({q})",
                    [note] + ids)
        self._mark_dirty_tx(photo_ids=ids)
        if not getattr(self, "_hold_commit", False):
            self.conn.commit()
        return cur.rowcount

    def batch_transaction(self):
        """C1/C2: 将多次 set_pick/set_rating 合并为单事务（可被异常整批回滚）。

        用法 `with lib.batch_transaction(): ...`；内部 set_pick/set_rating
        跳过各自 commit，退出时统一 commit；异常 rollback 后重新抛出。
        """
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            if getattr(self, "_hold_commit", False):
                yield
                return
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
            self._hold_commit = True
            try:
                yield
            except BaseException:
                try:
                    if self.conn.in_transaction:
                        self.conn.rollback()
                finally:
                    self._hold_commit = False
                raise
            else:
                try:
                    self.conn.commit()
                except BaseException:
                    try:
                        if self.conn.in_transaction:
                            self.conn.rollback()
                    finally:
                        self._hold_commit = False
                    raise
                self._hold_commit = False
        return _cm()

    def set_pick_groups_atomic(self, groups: dict[str, list[int]]) -> dict:
        """C1: 多组 pick（keep/pending/reject）同一事务提交，任一步失败整体回滚。

        返回各组实际 UPDATE 行数；不修改备注（与 set_pick(note=None) 语义一致）。
        调用方须在成功后更新撤销/界面状态，失败时不得显示部分成功。
        """
        valid = ("keep", "pending", "reject")
        unknown = [k for k in (groups or {}) if k not in valid]
        if unknown:
            raise ValueError("bad pick tier(s): %r" % unknown)
        plan: dict[str, list[int]] = {}
        all_ids: list[int] = []
        for tier in valid:
            ids = []
            for i in (groups or {}).get(tier) or []:
                ii = int(i)
                if ii not in ids:
                    ids.append(ii)
            if ids:
                plan[tier] = ids
                all_ids.extend(ids)
        if not all_ids:
            return {k: 0 for k in valid}
        counts = {}
        with self.batch_transaction():
            for tier, ids in plan.items():
                counts[tier] = self.set_pick(ids, tier)
        return {k: int(counts.get(k, 0)) for k in valid}

    # ---------- 「最后一张可用照片」保护(2026-12-19 整改) ----------
    # 口径: 可用照片 = pick != 'reject'(keep/pending/未标记 均算可用);
    # 鸟种按 v_records.rank=1 的 eff_code; 照片数按不同 photo_id 去重,
    # 不数 records 行(一张照片可能有多条识别记录)。一张照片关联多鸟种时
    # 按每种分别判断。写入/删除前先在事务内复核, 避免查询与落库之间状态
    # 已变(状态变了则中止, 需重新确认)。
    def _photo_rank1_species_rows(self, photo_ids) -> list[dict]:
        """photo_ids 的 rank=1 生效鸟种(去重; 带 cn/en 供界面显示)。"""
        ids = sorted({int(p) for p in (photo_ids or [])})
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        return [dict(r) for r in self.conn.execute(
            f"SELECT DISTINCT v.eff_code AS code, "
            f"       COALESCE(s.cn, '') AS cn, COALESCE(s.en, '') AS en "
            f"FROM v_records v LEFT JOIN species s ON s.code = v.eff_code "
            f"WHERE v.rank=1 AND v.photo_id IN ({q}) "
            f"ORDER BY v.eff_code", ids).fetchall()]

    def _usable_photo_ids_for_species(self, codes) -> dict[str, set]:
        """各鸟种当前可用照片(pick != 'reject')的不同 photo_id 集合。"""
        cs = sorted({str(c) for c in (codes or []) if c})
        out: dict[str, set] = {c: set() for c in cs}
        if not cs:
            return out
        q = ",".join("?" * len(cs))
        rows = self.conn.execute(
            f"SELECT DISTINCT v.eff_code AS code, v.photo_id AS pid "
            f"FROM v_records v JOIN photos p ON p.id = v.photo_id "
            f"WHERE v.rank=1 AND v.eff_code IN ({q}) "
            f"  AND IFNULL(p.pick, '') <> 'reject'", cs).fetchall()
        for r in rows:
            out.setdefault(r["code"], set()).add(int(r["pid"]))
        return out

    def _all_photo_ids_for_species(self, codes) -> dict[str, set]:
        """各鸟种当前全部照片(不论 pick, reject 也算)的不同 photo_id 集合。"""
        cs = sorted({str(c) for c in (codes or []) if c})
        out: dict[str, set] = {c: set() for c in cs}
        if not cs:
            return out
        q = ",".join("?" * len(cs))
        rows = self.conn.execute(
            f"SELECT DISTINCT v.eff_code AS code, v.photo_id AS pid "
            f"FROM v_records v JOIN photos p ON p.id = v.photo_id "
            f"WHERE v.rank=1 AND v.eff_code IN ({q})", cs).fetchall()
        for r in rows:
            out.setdefault(r["code"], set()).add(int(r["pid"]))
        return out

    def last_usable_risks(self, photo_ids, target: str = "reject") -> list[dict]:
        """对 photo_ids 全部标为不要(reject) 或全部删除后, 哪些鸟种会
        触发「最后一张」保护。

        返回 [{"code","cn","en"}...]; 无风险返回 []。两种操作口径不同:
        · target='reject'(打标): 可用照片口径(pick != 'reject')——当前
          至少有一张可用照片、且其全部可用照片都在 photo_ids 里(标记后
          可用数从 >0 变成 0)才报风险; 该种此前已无可用照片(全 reject)
          则不报;
        · target='delete'(删除): 照片总数口径——删后该鸟种「一张照片都
          不剩」(全部现存照片, 不论 pick, reject 也算, 都在 photo_ids
          里)才报风险; 删后仍有其它照片(哪怕只是 reject 照片)则不报。"""
        if target not in ("reject", "delete"):
            raise ValueError(f"bad target: {target!r}")
        ids = {int(p) for p in (photo_ids or [])}
        if not ids:
            return []
        species = self._photo_rank1_species_rows(ids)
        if not species:
            return []
        codes = [r["code"] for r in species]
        if target == "delete":
            allp = self._all_photo_ids_for_species(codes)
            return [r for r in species
                    if not ((allp.get(r["code"]) or set()) - ids)]
        usable = self._usable_photo_ids_for_species(codes)
        return [r for r in species
                if (usable.get(r["code"]) or set())
                and (usable.get(r["code"]) or set()) <= ids]

    def set_pick_checked(self, photo_ids, pick: str, *,
                         confirmed_risks=(), note: str | None = None) -> dict:
        """带「最后一张可用照片」保护的 set_pick: 仅 pick=='reject' 触发。

        先在一个写事务(BEGIN IMMEDIATE)里重新计算 last_usable_risks; 若
        存在 confirmed_risks 未包含的鸟种(状态在确认后变了/出现了未确认
        的风险)则整批不写并返回 {"ok": False, "blocked": [...]}; 否则
        写入并提交。非 reject 的 pick 直接走 set_pick, 不触发保护。"""
        if pick not in ("", "keep", "pending", "reject"):
            raise ValueError(f"bad pick: {pick!r}")
        ids = [int(p) for p in (photo_ids or [])]
        if not ids:
            return {"ok": True, "updated": 0, "risks": [], "blocked": [],
                    "cancelled": False}
        if pick != "reject":
            n = self.set_pick(ids, pick, note)
            return {"ok": True, "updated": int(n), "risks": [],
                    "blocked": [], "cancelled": False}
        confirmed = {str(c) for c in (confirmed_risks or [])}
        risks: list[dict] = []
        blocked: list[dict] = []
        updated = 0
        with self.batch_transaction():
            risks = self.last_usable_risks(ids, "reject")
            blocked = [r for r in risks if r["code"] not in confirmed]
            if not blocked:
                updated = int(self.set_pick(ids, pick, note))
        if blocked:
            return {"ok": False, "updated": 0, "risks": risks,
                    "blocked": blocked, "cancelled": False}
        return {"ok": True, "updated": updated, "risks": risks,
                "blocked": [], "cancelled": False}

    def protect_last_usable_rejects(self, photo_ids) -> dict:
        """批量 reject 的集合效应保护(自动预选等批量入口用)。

        在拟标 reject 的 photo_ids 里挑出必须跳过的照片, 保证每个受影响
        鸟种最终至少保留一张可用照片。只评估 reject(pending/keep 不减少
        可用照片数, 不因本规则跳过); 同一鸟种多张同批 reject 时整体判断
        跳过其一; 一张照片关联多鸟种时按每种分别判断(跳过覆盖最多风险
        鸟种的那张)。返回 {"reject": [可标不要的 id], "skipped": [被保护
        跳过的 id], "risks": [会归零的鸟种行]}。"""
        ids = sorted({int(p) for p in (photo_ids or [])})
        if not ids:
            return {"reject": [], "skipped": [], "risks": []}
        species = self._photo_rank1_species_rows(ids)
        if not species:
            return {"reject": ids, "skipped": [], "risks": []}
        usable = self._usable_photo_ids_for_species(
            [r["code"] for r in species])
        id_set = set(ids)
        risk = {}
        for r in species:
            u = usable.get(r["code"]) or set()
            if u and u <= id_set:
                risk[r["code"]] = r
        if not risk:
            return {"reject": ids, "skipped": [], "risks": []}
        # photo -> 这张照片的可用性同时支撑哪些风险鸟种
        photo_covers: dict[int, set] = {}
        for code in risk:
            for p in (usable.get(code) or set()):
                photo_covers.setdefault(p, set()).add(code)
        uncovered = set(risk)
        skipped: list[int] = []
        while uncovered:
            best_p = None
            best_cov = None
            for p in sorted(photo_covers):
                cov = photo_covers[p] & uncovered
                if not cov:
                    continue
                if best_cov is None or len(cov) > len(best_cov):
                    best_p, best_cov = p, cov
            if best_p is None:
                break
            skipped.append(best_p)
            uncovered -= best_cov
        skip_set = set(skipped)
        return {"reject": [p for p in ids if p not in skip_set],
                "skipped": sorted(skipped),
                "risks": [risk[c] for c in sorted(risk)]}

    def quarantine_move(self, photo_ids: list[int]) -> dict:
        """拒绝片隔离(⑨③): 可恢复操作日志 + 跨卷复制校验/DB 确认后清源。

        P1-08：每次移动写 quarantine_ops/<op>.json；同卷先改名后校验，跨卷
        复制到临时名→校验→落定→DB 事务提交→才删除源文件；任何失败回滚
        已处理文件；RAW 附属文件纳入同一操作；跨进程锁保护；崩溃由
        recover_quarantine_ops() 恢复。
        """
        from .core.quarantine_ops import quarantine_move as _move
        return _move(self, list(photo_ids))

    def quarantine_restore(self, qids: list[int]) -> dict:
        """从隔离区恢复到原路径（可恢复日志/跨卷校验/不覆盖原路径）。

        P1-08：与 quarantine_move 相同状态机；RAW 附属文件一并恢复；原路径
        存在文件绝不覆盖。
        """
        from .core.quarantine_ops import quarantine_restore as _restore
        return _restore(self, list(qids))

    def quarantine_list(self) -> list[dict]:
        """隔离区未恢复条目(管理对话框: 缩略图/原路径/哈希/时间)。"""
        rows = self.conn.execute(
            "SELECT q.id, q.photo_id, q.op_no, q.quar_path, q.orig_path, "
            "q.file_hash, q.moved_at FROM quarantine q "
            "WHERE q.restored_at IS NULL ORDER BY q.id").fetchall()
        return [dict(r) for r in rows]

    def split_from_group(self, photo_ids: list[int]) -> int:
        """人工拆组(⑨④): 所选照片脱离连拍组(group_id=NULL)并锁定;
        regroup_bursts跳过锁定照片, 组内其余成员照常自动分组。"""
        ids = [i for i in photo_ids if i]
        if not ids:
            return 0
        q = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"UPDATE photos SET group_id=NULL, group_lock=1 WHERE id IN ({q})",
            ids)
        self.conn.commit()
        return cur.rowcount

    def merge_into_group(self, photo_ids: list[int]) -> int:
        """人工合组(⑨④): 所选照片(可跨组/含单张)并成一组, 组号沿用
        'g<组内最小photo_id>'惯例, 整组锁定防重算打散。"""
        ids = [i for i in photo_ids if i]
        if len(ids) < 2:
            return 0
        gid = f"g{min(ids)}"
        q = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"UPDATE photos SET group_id=?, group_lock=1 WHERE id IN ({q})",
            [gid] + ids)
        self.conn.commit()
        return cur.rowcount

    def unlock_group(self, photo_ids: list[int]) -> int:
        """解除人工锁定, 回到自动分组(下次regroup_bursts自然归位)。"""
        ids = [i for i in photo_ids if i]
        if not ids:
            return 0
        q = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"UPDATE photos SET group_lock=0 WHERE id IN ({q})", ids)
        self.conn.commit()
        return cur.rowcount

    def set_main_record(self, photo_id: int, record_id: int):
        """把某条识别记录设为该照片的rank=1(主鸟), 其余顺延。"""
        rows = self.conn.execute(
            "SELECT id FROM records WHERE photo_id=? ORDER BY rank", (photo_id,)).fetchall()
        ids = [r["id"] for r in rows if r["id"] != record_id]
        for i, rid in enumerate([record_id] + ids, 1):
            self.conn.execute("UPDATE records SET rank=? WHERE id=?", (i, rid))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def append_record(self, photo_id: int, rec: dict):
        """追加一条人工记录(0.8.6修: 画框识别确认走这里)。

        旧_accept走add_records: 整组替换语义被"人工优先"挡住——同一照片
        第二只起确认被静默丢弃(与"可连续框多只"矛盾, v0.8.5起verify_rebox
        即挂)。现追加rank=末尾一行, 既有记录(含人工)一律不动;
        主鸟判定/统计走eff_code自动跟上, 想换主鸟用set_main_record。
        rec字段同add_records(species_code/confidence/source/box/top5/eye)。"""
        nxt = self.conn.execute(
            "SELECT IFNULL(MAX(rank),0)+1 FROM records WHERE photo_id=?",
            (photo_id,)).fetchone()[0]
        top5 = [{"code": c["code"], "prob": c["prob"]}
                for c in rec.get("top5", [])]
        self.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
            "box_json,top5_json,eye_json) VALUES(?,?,?,?,?,?,?,?)",
            (photo_id, rec["species_code"], nxt, rec.get("confidence", 0),
             rec.get("source", "rebox"), json.dumps(rec.get("box")),
             json.dumps(top5, ensure_ascii=False),
             json.dumps(rec.get("eye")) if rec.get("eye") else None))
        self.conn.execute(
            "UPDATE photos SET cand_json=NULL WHERE id=?", (photo_id,))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def remove_record(self, record_id: int) -> None:
        """删除单条识别记录(多鸟照片清掉误识的次要鸟, 如同种鸟只拍到屁股
        被认成别的种), 其余记录顺位重排保持rank连续。
        全部删光时置rec_fail=3: 视同无鸟, 不再被自动重识别
        (否则下次启动pending又把它识别回来), 仍可手工标注。"""
        row = self.conn.execute(
            "SELECT photo_id FROM records WHERE id=?", (record_id,)).fetchone()
        if not row:
            return
        pid = row["photo_id"]
        self.conn.execute("DELETE FROM records WHERE id=?", (record_id,))
        rest = self.conn.execute(
            "SELECT id FROM records WHERE photo_id=? ORDER BY rank",
            (pid,)).fetchall()
        if rest:
            for i, r in enumerate(rest, 1):
                self.conn.execute("UPDATE records SET rank=? WHERE id=?",
                                  (i, r["id"]))
        else:
            self.conn.execute(
                "UPDATE photos SET rec_fail=3, eye_vis=NULL, beak_vis=NULL, "
                "head_sharpness=NULL, crop_aesthetic=NULL, auto_rating=NULL, "
                "auto_reason=NULL WHERE id=?", (pid,))
        self._mark_dirty_tx(photo_ids=[pid])
        self.conn.commit()

    def update_record_box(self, record_id: int, box: list[float]) -> None:
        """用户在查看器里拖动检测框后写回(仅几何, 不动识别结果)。
        框变了眼点缓存即失效, 置空待下次出卡重算(0.8.4保头)。"""
        self.conn.execute(
            "UPDATE records SET box_json=?, eye_json=NULL WHERE id=?",
            (json.dumps([round(float(v), 1) for v in box]), record_id))
        self._mark_dirty_tx(record_id=record_id)
        self.conn.commit()

    def replace_record(self, record_id: int, rec: dict) -> None:
        """"用此框重新识别"落库: 原位替换鸟种/置信度/top5/框, 保持record_id
        与rank不变(UI刷新简单); 人工确认状态一并重置(等新结果复核)。"""
        top5 = [{"code": t["code"], "prob": t["prob"]}
                for t in (rec.get("top5") or [])]
        self.conn.execute(
            "UPDATE records SET species_code=?, confidence=?, source=?, "
            "box_json=?, top5_json=?, reviewed=0, confirmed_code=NULL, "
            "eye_json=NULL WHERE id=?",
            (rec["species_code"], rec.get("confidence", 0),
             rec.get("source", "rebox"),
             json.dumps(rec.get("box")), json.dumps(top5, ensure_ascii=False),
             record_id))
        row = self.conn.execute(
            "SELECT photo_id FROM records WHERE id=?", (record_id,)).fetchone()
        if row:
            self.conn.execute(
                "UPDATE photos SET eye_vis=NULL, beak_vis=NULL, "
                "head_sharpness=NULL, crop_aesthetic=NULL, auto_rating=NULL, "
                "auto_reason=NULL WHERE id=?", (row["photo_id"],))
        self._mark_dirty_tx(record_id=record_id)
        self.conn.commit()

    def add_manual_record(self, photo_id: int, code: str) -> int:
        """无识别记录的照片手工标注鸟种(计入全部统计)。"""
        cur = self.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
            "reviewed,confirmed_code) VALUES(?,?,1,1.0,'manual',1,?)",
            (photo_id, code, code))
        self.conn.execute(
            "UPDATE photos SET cand_json=NULL, eye_vis=NULL, beak_vis=NULL, "
            "head_sharpness=NULL, crop_aesthetic=NULL, auto_rating=NULL, "
            "auto_reason=NULL WHERE id=?", (photo_id,))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()
        return cur.lastrowid

    def add_manual_records(self, photo_ids, code: str) -> dict:
        """BT-REV-001: 批量人工标注(原子操作)。

        先验证全部照片 ID/鸟种代码/无既有记录 → 单事务批量插入记录并清
        cand_json → 同事务 `_mark_dirty_tx` 标记全部相关目录 → 统一提交；
        任一校验失败或插入异常则整批回滚（无部分写入、dirty 不落库）。
        返回 {"ok": [ids], "failed": [{"photo_id", "reason"}],
              "record_ids": [ids], "error": str?}；UI 据此展示成功/失败明细。
        """
        failed: list[dict] = []
        ids: list[int] = []
        seen: set[int] = set()
        raw_ids = list(photo_ids or [])
        for raw in raw_ids:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                failed.append({"photo_id": raw, "reason": "invalid_photo_id"})
                continue
            if pid in seen:
                continue
            seen.add(pid)
            ids.append(pid)
        code_s = code.strip() if isinstance(code, str) else ""
        if not ids and not failed:
            return {"ok": [], "failed": [{"photo_id": None,
                                           "reason": "empty_batch"}],
                    "record_ids": []}
        if not code_s:
            return {"ok": [], "failed": failed + [
                {"photo_id": pid, "reason": "invalid_code"} for pid in ids],
                "record_ids": []}
        sp = self.conn.execute(
            "SELECT 1 FROM species WHERE code=?", (code_s,)).fetchone()
        if not sp:
            return {"ok": [], "failed": failed + [
                {"photo_id": pid, "reason": "unknown_code"} for pid in ids],
                "record_ids": []}
        if failed:
            return {"ok": [], "failed": failed + [
                {"photo_id": pid, "reason": "batch_not_attempted"}
                for pid in ids], "record_ids": []}
        q = ",".join("?" * len(ids))
        existing = {r["id"] for r in self.conn.execute(
            f"SELECT id FROM photos WHERE id IN ({q})", ids)}
        rec_counts = {r["photo_id"]: r["c"] for r in self.conn.execute(
            f"SELECT photo_id, COUNT(*) AS c FROM records "
            f"WHERE photo_id IN ({q}) GROUP BY photo_id", ids)}
        for pid in ids:
            if pid not in existing:
                failed.append({"photo_id": pid, "reason": "photo_not_found"})
            elif rec_counts.get(pid, 0):
                failed.append({"photo_id": pid, "reason": "already_has_records"})
        if failed:
            return {"ok": [], "failed": failed, "record_ids": []}
        record_ids: list[int] = []
        cur_pid = None
        try:
            for pid in ids:
                cur_pid = pid
                cur = self.conn.execute(
                    "INSERT INTO records(photo_id,species_code,rank,confidence,"
                    "source,reviewed,confirmed_code) "
                    "VALUES(?,?,1,1.0,'manual',1,?)",
                    (pid, code_s, code_s))
                record_ids.append(cur.lastrowid)
                self.conn.execute(
                    "UPDATE photos SET cand_json=NULL, eye_vis=NULL, "
                    "beak_vis=NULL, head_sharpness=NULL, crop_aesthetic=NULL, "
                    "auto_rating=NULL, auto_reason=NULL WHERE id=?", (pid,))
            self._mark_dirty_tx(photo_ids=ids)
            self.conn.commit()
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            reason = f"db_error: {e}"
            return {"ok": [], "failed": [
                {"photo_id": pid,
                 "reason": reason if pid == cur_pid else "batch_rolled_back"}
                for pid in ids], "record_ids": [], "error": str(e)}
        return {"ok": ids, "failed": [], "record_ids": record_ids}

    def remove_manual_records(self, record_ids) -> dict:
        """BT-REV-001 单步撤销：原子删除指定人工标注记录（仅 source='manual'）。

        用于批量人工标注的单步撤销（整批一步）。删除后照片若无剩余记录
        置 rec_fail=3（回到未识别，与 remove_record 语义一致），并同事务
        标记 Sidecar dirty。任一记录不存在/非人工则不改任何数据。
        """
        ids: list[int] = []
        for raw in record_ids or []:
            try:
                rid = int(raw)
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_record_id",
                        "removed": []}
            if rid not in ids:
                ids.append(rid)
        if not ids:
            return {"ok": False, "reason": "empty", "removed": []}
        q = ",".join("?" * len(ids))
        rows = self.conn.execute(
            f"SELECT id, photo_id, source FROM records WHERE id IN ({q})",
            ids).fetchall()
        if len(rows) != len(ids):
            return {"ok": False, "reason": "missing_records", "removed": []}
        if any((r["source"] or "") != "manual" for r in rows):
            return {"ok": False, "reason": "not_manual", "removed": []}
        photo_ids = sorted({r["photo_id"] for r in rows})
        try:
            for rid in ids:
                self.conn.execute(
                    "DELETE FROM records WHERE id=? AND source='manual'",
                    (rid,))
            for pid in photo_ids:
                rest = self.conn.execute(
                    "SELECT id FROM records WHERE photo_id=? ORDER BY rank",
                    (pid,)).fetchall()
                if rest:
                    for i, r in enumerate(rest, 1):
                        self.conn.execute(
                            "UPDATE records SET rank=? WHERE id=?",
                            (i, r["id"]))
                else:
                    self.conn.execute(
                        "UPDATE photos SET rec_fail=3, eye_vis=NULL, "
                        "beak_vis=NULL, head_sharpness=NULL, "
                        "crop_aesthetic=NULL, auto_rating=NULL, "
                        "auto_reason=NULL WHERE id=?", (pid,))
            self._mark_dirty_tx(photo_ids=photo_ids)
            self.conn.commit()
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            return {"ok": False, "reason": f"db_error: {e}",
                    "removed": []}
        return {"ok": True, "removed": ids, "photo_ids": photo_ids}

    def _delete_photo_rows(self, photo_id: int):
        """删一张照片的库内行(不 commit); 返回 file_hash, 不存在返回 None。"""
        row = self.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (photo_id,)).fetchone()
        if not row:
            return None
        fhash = row["file_hash"]
        # BT-FS-001: 保留 quarantine 历史行，先解除与将删照片的外键关联
        self.conn.execute(
            "UPDATE quarantine SET photo_id=NULL WHERE photo_id=?", (photo_id,))
        # 外键级联依赖PRAGMA(连接级), 显式删干净
        self.conn.execute("DELETE FROM records WHERE photo_id=?", (photo_id,))
        self.conn.execute("DELETE FROM exif WHERE photo_id=?", (photo_id,))
        self.conn.execute("DELETE FROM photo_tags WHERE photo_id=?", (photo_id,))
        self.conn.execute("DELETE FROM collection_photos WHERE photo_id=?",
                          (photo_id,))
        self.conn.execute("DELETE FROM photos WHERE id=?", (photo_id,))
        return fhash

    def _cleanup_removed_photos(self, fhashes):
        """删除提交后的收尾: 清缩略图缓存; 全部移除后编号归零。"""
        for fhash in fhashes:
            if not fhash:
                continue
            d = self.root / "thumbnails" / fhash[:2]
            if d.exists():
                for tp in d.glob(f"{fhash}_*.webp"):
                    try:
                        tp.unlink()
                    except OSError:
                        pass
        # 用户清空重测习惯: 全部移除后把编号归零(photos/records/exif/batches),
        # 让下一次导入从#1开始, 并清掉批次历史(鸟点/物种表保留)
        if self.conn.execute("SELECT COUNT(*) c FROM photos").fetchone()["c"] == 0:
            self.conn.execute("DELETE FROM batches")
            self.conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN "
                "('photos','records','exif','batches')")
            self.conn.commit()

    def remove_photo(self, photo_id: int):
        """从鸟迹移除照片: 删数据库行与缩略图缓存, 原始文件绝不动。

        不带保护的底层入口(供导入/清理/历史脚本与既有调用方使用); 用户
        界面上的删除入口统一走 last_usable_risks 查询 + 确认 +
        remove_photos_checked 事务内复核删除。"""
        fhash = self._delete_photo_rows(photo_id)
        if fhash is None:
            return
        self.conn.commit()
        self._cleanup_removed_photos([fhash])

    def remove_photos_checked(self, photo_ids, *,
                              confirmed_risks=()) -> dict:
        """带「最后一张可用照片」保护的事务式删除。

        在一个写事务(BEGIN IMMEDIATE)里复核 last_usable_risks(ids); 若
        有 confirmed_risks 未包含的鸟种则不删并返回 blocked; 通过后原子
        删除全部照片记录, 提交后再清缩略图缓存与空库编号。返回
        {"ok": bool, "removed": [id], "risks": [...], "blocked": [...]}。"""
        ids: list[int] = []
        for p in (photo_ids or []):
            ip = int(p)
            if ip not in ids:
                ids.append(ip)
        if not ids:
            return {"ok": True, "removed": [], "risks": [], "blocked": []}
        confirmed = {str(c) for c in (confirmed_risks or [])}
        risks: list[dict] = []
        blocked: list[dict] = []
        fhashes: list[str] = []
        removed: list[int] = []
        try:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
            risks = self.last_usable_risks(ids, "delete")
            blocked = [r for r in risks if r["code"] not in confirmed]
            if blocked:
                self.conn.rollback()
                return {"ok": False, "removed": [], "risks": risks,
                        "blocked": blocked}
            for pid in ids:
                fh = self._delete_photo_rows(pid)
                if fh is not None:
                    fhashes.append(fh)
                    removed.append(pid)
            self.conn.commit()
        except Exception as exc:
            try:
                if self.conn.in_transaction:
                    self.conn.rollback()
            except Exception:
                pass
            return {"ok": False, "removed": [], "risks": risks,
                    "blocked": [], "error": str(exc)}
        self._cleanup_removed_photos(fhashes)
        return {"ok": True, "removed": removed, "risks": risks,
                "blocked": []}

    def photo_detail(self, photo_id: int):
        """照片 + exif + 地区 + 鸟点 + 识别记录(带鸟种名)。"""
        photo = self.conn.execute(
            "SELECT p.*, e.dt_original, e.make, e.model, e.lens, e.iso, e.exposure, "
            "e.fnum, e.focal_len, e.gps_lat, e.gps_lon, e.artist, "
            "b.region_id AS region_id, sp.name AS spot_name, "
            "sp.short_name AS spot_short, sp.city AS spot_city "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "LEFT JOIN batches b ON b.id=p.batch_id "
            "LEFT JOIN spots sp ON sp.id=p.spot_id WHERE p.id=?",
            (photo_id,)).fetchone()
        if not photo:
            return None, []
        recs = self.conn.execute(
            "SELECT v.*, s.cn, s.en, s.sci, s.iucn, s.family_cn FROM v_records v "
            "JOIN species s ON s.code=v.eff_code "
            "WHERE v.photo_id=? ORDER BY v.rank", (photo_id,)).fetchall()
        return dict(photo), [dict(r) for r in recs]

    def timeline(self) -> dict[str, list[dict]]:
        """时间线: 全部照片按拍摄年月分组(未识别照片也显示)。
        带 group_id/aesthetic 供连拍折叠(core.burst.collapse_bursts);
        0.8.6带 main_code/sp_cn/sp_en(缩略图鸟种说明+鸟种胶囊)与
        spot_name/spot_short(缩略图鸟点说明)。"""
        rows = self.conn.execute(
            "SELECT p.id, p.path, p.group_id, p.aesthetic, "
            "  COALESCE(e.dt_original, p.added_at) AS taken_at, "
            "  v0.eff_code AS main_code, sc.cn AS sp_cn, sc.en AS sp_en, "
            "  v0.confidence AS main_conf, "
            "  st.name AS spot_name, st.short_name AS spot_short, "
            "  p.rating, p.pick, p.auto_rating, "
            "  IFNULL(p.is_video,0) AS is_video, "
            "  p.duration "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "  LEFT JOIN (SELECT photo_id, eff_code, confidence FROM v_records "
            "             WHERE rank=1 GROUP BY photo_id) v0 "
            "    ON v0.photo_id=p.id "
            "  LEFT JOIN species sc ON sc.code=v0.eff_code "
            "  LEFT JOIN spots st ON st.id=p.spot_id "
            "ORDER BY taken_at DESC").fetchall()
        out: dict[str, list] = {}
        for r in rows:
            ym = (r["taken_at"] or "")[:7] or t("未知时间", "Unknown date")
            out.setdefault(ym, []).append(
                {"id": r["id"], "path": r["path"], "taken_at": r["taken_at"],
                 "group_id": r["group_id"], "aesthetic": r["aesthetic"],
                 "main_code": r["main_code"], "sp_cn": r["sp_cn"],
                 "sp_en": r["sp_en"], "spot_name": r["spot_name"],
                 "spot_short": r["spot_short"],
                 "main_conf": r["main_conf"],
                 "rating": int(r["rating"] or 0),
                 "is_video": int(r["is_video"] or 0),
                 "duration": r["duration"],
                 "pick": r["pick"] or "",
                 "auto_rating": r["auto_rating"]})
        return out

    # ---------- 鸟种库 / 成就 ----------
    def species_overview(self, search: str = "") -> list[dict]:
        like = f"%{search.lower()}%"
        where = ("WHERE (s.cn LIKE ? OR s.en LIKE ? OR s.sci LIKE ? "
                 "OR s.cn_pinyin LIKE ? OR s.cn_initials LIKE ?)") if search else ""
        args = [like] * 5 if search else []
        rows = self.conn.execute(
            f"SELECT s.code, s.cn, s.en, s.sci, s.family_cn, s.iucn, s.in_classifier, "
            f"  COUNT(DISTINCT v.photo_id) AS n, "
            f"  MIN(v.taken_at) AS first_at, "
            f"  (SELECT v2.photo_id FROM v_records v2 "
            f"   JOIN photos p2 ON p2.id=v2.photo_id "
            f"   WHERE v2.eff_code=s.code "
            f"   ORDER BY {mark_tier_sql('p2')} DESC, p2.aesthetic DESC, "
            f"   v2.taken_at ASC, v2.photo_id ASC, v2.record_id ASC LIMIT 1) "
            f"   AS cover_photo_id "
            f"FROM v_records v JOIN species s ON s.code=v.eff_code "
            f"{where} GROUP BY s.code "
            f"ORDER BY first_at ASC, s.code ASC", args).fetchall()
        return [dict(r) for r in rows]

    UNIDENTIFIED_CODE = "__unid__"   # 鸟种库「未识别」伪种code(不进species表)

    def unidentified_overview(self) -> dict:
        """未识别桶概览(2026-10-31 bug4): 识别完成但没写出鸟种的照片
        (无records且rec_fail>=3, 区别于待识别)。鸟种库展示、不计入鸟种数。"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM photos p WHERE p.rec_fail>=3 AND NOT EXISTS"
            "(SELECT 1 FROM records r WHERE r.photo_id=p.id)").fetchone()
        cover = self.conn.execute(
            "SELECT p.id AS cover_photo_id FROM photos p WHERE p.rec_fail>=3 "
            "AND NOT EXISTS(SELECT 1 FROM records r WHERE r.photo_id=p.id) "
            f"ORDER BY {mark_tier_sql('p')} DESC, p.aesthetic DESC, "
            "p.added_at ASC LIMIT 1").fetchone()
        return {"n": row["n"] if row else 0,
                "cover_photo_id": cover["cover_photo_id"] if cover else None}

    def unidentified_photos(self) -> list[dict]:
        """未识别桶照片流(最美优先), 供「未识别」伪种详情页。
        语义(2026-11-02傍晚): 只装没写出鸟种的照片——raw<写名下限/
        名录落空/无检测/非鸟; 低置信(0.2~0.5)已改为写名进待复核。
        拒绝片仍显示、按标记档位排到最后(WP-M M1; 照片墙是浏览视图,
        选片=拒绝还要能看, 不做WHERE排除)。"""
        rows = self.conn.execute(
            "SELECT p.id AS photo_id, p.path, p.added_at AS taken_at, "
            "p.aesthetic, st.name AS spot_name, st.short_name AS spot_short "
            "FROM photos p LEFT JOIN spots st ON st.id=p.spot_id "
            "WHERE p.rec_fail>=3 AND NOT EXISTS"
            "(SELECT 1 FROM records r WHERE r.photo_id=p.id) "
            f"ORDER BY {mark_tier_sql('p')} DESC, p.aesthetic DESC, "
            "p.added_at DESC").fetchall()
        return [dict(r) for r in rows]

    def photos_of_species(self, code: str) -> list[dict]:
        """该鸟种照片, 最美优先(标记档位最高在前, 同档美学评分降序,
        无评分排后按拍摄时间; 拒绝片仍显示、按标记档位排到最后——照片墙
        是浏览视图, 页面选片筛选还要能列出拒绝片, 不做WHERE排除, WP-M M1)。
        0.8.6带 spot_name/spot_short(鸟种库缩略图鸟点说明)。"""
        rows = self.conn.execute(
            "SELECT v.photo_id, v.path, v.taken_at, p.aesthetic, p.group_id, "
            "  MAX(confidence) AS confidence, "
            "  MAX(reviewed) AS reviewed, MAX(confirmed_code) AS confirmed_code, "
            "  st.name AS spot_name, st.short_name AS spot_short, "
            "  p.rating AS rating, p.pick AS pick "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "  LEFT JOIN spots st ON st.id=p.spot_id "
            "WHERE v.eff_code=? GROUP BY v.photo_id "
            f"ORDER BY {mark_tier_sql('p')} DESC, p.aesthetic DESC, "
            "v.taken_at DESC", (code,)).fetchall()
        return [dict(r) for r in rows]

    def lifers(self) -> list[dict]:
        """个人首见清单(按首见时间排序, 带lifer_no)与代表照片。

        lifer编号规则(引用模式移除/重导入均成立):
        · 第几种鸟 = 把鸟种按「当前在库照片的最早拍摄时间」升序排, 序号即
          1,2,3…; 拍摄时间取EXIF原始时间, 没有EXIF退回导入时间。
        · 完全由库内现存记录推导, 无隐藏状态 —— 移除某鸟种全部照片,
          该种退出清单、后面的编号自动前移(始终连续无空洞); 重新导入
          同一鸟种, 按其(新)最早拍摄时间重新排位, 同EXIF重导入编号不变。
        · 全部清空 = 归零重来(remove_photo清空时同步清batches与自增id),
          与用户"清空当全新软件"的习惯一致; 不存在删了照片还占号的幽灵lifer。
        """
        rows = self.conn.execute(
            "SELECT s.code, s.cn, s.en, s.sci, s.cn_pinyin, s.cn_initials, "
            "  MIN(v.taken_at) AS first_at, "
            "  (SELECT v2.photo_id FROM v_records v2 WHERE v2.eff_code=s.code "
            "   ORDER BY v2.taken_at ASC, v2.photo_id ASC, v2.record_id ASC "
            "   LIMIT 1) AS photo_id "
            "FROM v_records v JOIN species s ON s.code=v.eff_code "
            "GROUP BY s.code "
            "ORDER BY first_at ASC, s.code ASC").fetchall()
        return [{**dict(r), "lifer_no": i + 1} for i, r in enumerate(rows)]

    def lifer_no_for_species(self, code: str) -> int | None:
        for item in self.lifers():
            if item["code"] == code:
                return item["lifer_no"]
        return None

    def lifer_photo_ids(self) -> set[int]:
        return {li["photo_id"] for li in self.lifers() if li["photo_id"]}

    # ---------- 生涯档案(UI重设计c5, 只读查询) ----------
    def lifer_feed(self) -> list[dict]:
        """生涯新种流(生涯页Tab2): lifers()同口径(编号/首见时间/首见照片)
        + 首见照片的地点(spot_name, 无鸟点回落batch地区显示名)与年鸟标记
        (首见在今年且生涯首见往年有过——与year_summary同一判定)。
        返回按首见时间升序, no=lifer_no(1..N连续)。"""
        import datetime
        rows = self.lifers()
        if not rows:
            return []
        year = datetime.date.today().strftime("%Y")
        # 地点批量查(首见照片可能不存在=库外物种, 地点留空)
        out = []
        pid_map = {li["photo_id"]: li for li in rows if li["photo_id"]}
        spots: dict[int, dict] = {}
        if pid_map:
            ph = ",".join("?" * len(pid_map))
            for r in self.conn.execute(
                    f"SELECT p.id, sp.name AS spot_name, b.region_id "
                    f"FROM photos p LEFT JOIN spots sp ON sp.id=p.spot_id "
                    f"LEFT JOIN batches b ON b.id=p.batch_id "
                    f"WHERE p.id IN ({ph})", list(pid_map)).fetchall():
                spots[r["id"]] = dict(r)
        from .core import regions
        for li in rows:
            d = dict(li)
            d["no"] = li["lifer_no"]
            sp = spots.get(li["photo_id"]) if li["photo_id"] else None
            d["spot_name"] = (sp or {}).get("spot_name") or ""
            rid = (sp or {}).get("region_id")
            d["region_id"] = rid or ""
            d["region"] = regions.region_display(rid) if rid else ""
            d["year_bird"] = (li["first_at"] or "")[:4] == year
            out.append(d)
        return out

    def day_counts(self, year: str | None = None) -> dict[str, int]:
        """日期(YYYY-MM-DD)→照片数(生涯页热力图)。日期口径=exif.dt_original
        回落photos.added_at, 与timeline()分组同口径。year给定时只统计该年。"""
        sql = ("SELECT substr(COALESCE(e.dt_original, p.added_at),1,10) d, "
               "COUNT(*) c FROM photos p LEFT JOIN exif e ON e.photo_id=p.id ")
        args: list = []
        if year:
            sql += "WHERE substr(COALESCE(e.dt_original, p.added_at),1,4)=? "
            args.append(str(year))
        sql += "GROUP BY d"
        return {r["d"]: r["c"] for r in self.conn.execute(sql, args).fetchall()
                if r["d"]}

    def spot_lifer_feed(self, spot_id: int) -> list[dict]:
        """鸟点收录流(生涯页时间线选鸟点, test3反馈"点选鸟点啥也不显示"):
        该点拍到的**每种**鸟 + 在**该点**的首见时间/首见照片——不是生涯
        首见(首见照片在别处的种在此照样列出, 旧实现按生涯首见照片地点筛
        →几乎永远空)。口径与lifers()一致(eff_code全记录不筛rank),
        no=全局lifer_no(查不到给点内序号), 字段形状对齐lifer_feed。
        返回按该点首见时间升序。只读查询。"""
        rows = self.conn.execute(
            "SELECT s.code, s.cn, s.en, s.sci, s.cn_pinyin, s.cn_initials, "
            "  MIN(v.taken_at) AS first_at "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "JOIN species s ON s.code=v.eff_code "
            "WHERE p.spot_id=? GROUP BY s.code ORDER BY first_at ASC",
            (spot_id,)).fetchall()
        if not rows:
            return []
        lifer_no = {li["code"]: li["lifer_no"] for li in self.lifers()}
        sp = self.conn.execute(
            "SELECT name FROM spots WHERE id=?", (spot_id,)).fetchone()
        spot_name = sp["name"] if sp else ""
        out = []
        for i, r in enumerate(rows):
            d = dict(r)
            pid = self.conn.execute(
                "SELECT v.photo_id FROM v_records v JOIN photos p "
                "ON p.id=v.photo_id WHERE p.spot_id=? AND v.eff_code=? "
                "ORDER BY v.taken_at ASC, v.photo_id ASC LIMIT 1",
                (spot_id, d["code"])).fetchone()
            d["photo_id"] = pid["photo_id"] if pid else None
            d["no"] = lifer_no.get(d["code"], i + 1)
            d["spot_name"] = spot_name
            d["region"] = ""
            d["year_bird"] = False
            out.append(d)
        return out

    def spot_visits(self, spot_id: int) -> dict:
        """鸟点到访概览(生涯页时间线下钻, 实测反馈6): 到访天数/首末日期/
        鸟种清单(按张数降序, 带中英名)。只读查询。鸟种口径=eff_code全部
        记录不筛rank(test3修: 原筛rank=1与spots_overview口径打架——地图
        侧栏说1种、这里说没有, 鸟点下钻卡凭空消失), 张数按照片去重。"""
        row = self.conn.execute(
            "SELECT COUNT(DISTINCT substr(COALESCE(e.dt_original, "
            "p.added_at),1,10)) days, MIN(COALESCE(e.dt_original, "
            "p.added_at)) first_at, MAX(COALESCE(e.dt_original, "
            "p.added_at)) last_at FROM photos p LEFT JOIN exif e "
            "ON e.photo_id=p.id WHERE p.spot_id=?",
            (spot_id,)).fetchone()
        species = self.conn.execute(
            "SELECT v.eff_code code, s.cn, s.en, COUNT(DISTINCT v.photo_id) n "
            "FROM photos p JOIN v_records v ON v.photo_id=p.id "
            "JOIN species s ON s.code=v.eff_code WHERE p.spot_id=? "
            "GROUP BY v.eff_code ORDER BY n DESC, s.cn",
            (spot_id,)).fetchall()
        return {"days": row["days"], "first_at": (row["first_at"] or "")[:10],
                "last_at": (row["last_at"] or "")[:10],
                "species": [dict(r) for r in species]}

    def species_sightings(self, code: str) -> list[dict]:
        """鸟种拍摄明细(生涯页时间线下钻, 实测反馈6): 每次拍摄=日期+
        鸟点+当日首张photo_id(点开看大图), 按日期升序。只读查询。"""
        rows = self.conn.execute(
            "SELECT substr(COALESCE(e.dt_original, p.added_at),1,10) d, "
            "  sp.name AS spot_name, MIN(v.photo_id) pid "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "LEFT JOIN exif e ON e.photo_id=p.id "
            "LEFT JOIN spots sp ON sp.id=p.spot_id "
            "WHERE v.eff_code=? GROUP BY d ORDER BY d", (code,)).fetchall()
        return [dict(r) for r in rows]

    def province_species_counts(self) -> list[tuple[str, int]]:
        """省级行(region_id)→收录鸟种数(生涯页足迹choropleth)。
        口径=photos→batches.region_id(导入时选的地区, 中国行即省级);
        生效鸟种=v_records.rank=1 DISTINCT。非CN前缀行原样返回由UI过滤。"""
        rows = self.conn.execute(
            "SELECT b.region_id rid, COUNT(DISTINCT v.eff_code) c "
            "FROM photos p JOIN batches b ON b.id=p.batch_id "
            "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            "WHERE b.region_id IS NOT NULL GROUP BY rid ORDER BY c DESC")
        return [(r["rid"], r["c"]) for r in rows]

    # ---------- 年鸟（今年首见且生涯首见不在今年） ----------
    def year_summary(self, year: str) -> dict:
        """{new: 生涯新种数(首见在今年), yearbird: 年鸟回归数}"""
        rows = self.conn.execute(
            """SELECT eff_code,
                      MIN(CASE WHEN substr(taken_at,1,4)=? THEN taken_at END)
                        AS first_this_year,
                      MIN(taken_at) AS career_first
               FROM v_records GROUP BY eff_code""",
            (year,)).fetchall()
        new = yearbird = 0
        for r in rows:
            if not r["first_this_year"]:
                continue
            if (r["career_first"] or "")[:4] == year:
                new += 1
            else:
                yearbird += 1
        return {"new": new, "yearbird": yearbird}

    def year_bird_codes(self, year: str) -> list[str]:
        """年鸟物种代码列表。"""
        rows = self.conn.execute(
            """SELECT eff_code,
                      MIN(taken_at) AS first_this_year,
                      (SELECT MIN(v2.taken_at) FROM v_records v2
                        WHERE v2.eff_code = v.eff_code) AS career_first
               FROM v_records v WHERE substr(v.taken_at,1,4)=?
               GROUP BY eff_code""",
            (year,)).fetchall()
        return [r["eff_code"] for r in rows
                if r["first_this_year"] and (r["career_first"] or "")[:4] != year]

    def year_bird_photo_ids(self, year: str) -> set[int]:
        """年鸟对应的"今年首张"照片id集合(时间线角标用)。"""
        codes = set(self.year_bird_codes(year))
        if not codes:
            return set()
        best: dict[str, tuple[int, str]] = {}
        for r in self.conn.execute(
                "SELECT photo_id, eff_code, taken_at FROM v_records "
                "WHERE substr(taken_at,1,4)=?", (year,)):
            if r["eff_code"] in codes:
                cur = best.get(r["eff_code"])
                if cur is None or r["taken_at"] < cur[1]:
                    best[r["eff_code"]] = (r["photo_id"], r["taken_at"])
        return {v[0] for v in best.values()}

    # ---------- 鸟点 ----------
    def spots_overview(self) -> list[dict]:
        """鸟点列表: 照片数/鸟种数/最近记录/封面照。"""
        rows = self.conn.execute(
            "SELECT sp.*, COUNT(DISTINCT p.id) AS n_photos, "
            "  COUNT(DISTINCT v.eff_code) AS n_species, "
            "  MAX(v.taken_at) AS last_at, "
            # 封面照「选最美」同款口径(WP-M M1, 2026-12-13修: 此前按
            # p2.id 挑导入最先的, 1★ 也压过 5★): 档位第一关键字+美学,
            # 拒绝片在 WHERE 排除——全被拒/无照片时子查询无行,
            # cover_photo_id=NULL(消费方 thumb_data_url 对 None 返回占位)。
            "  (SELECT p2.id FROM photos p2 WHERE p2.spot_id=sp.id "
            "   AND IFNULL(p2.pick,'')<>'reject' "
            f"   ORDER BY {mark_tier_sql('p2')} DESC, "
            "   IFNULL(p2.aesthetic,0) DESC, p2.id LIMIT 1) "
            "   AS cover_photo_id "
            "FROM spots sp "
            "LEFT JOIN photos p ON p.spot_id=sp.id "
            "LEFT JOIN v_records v ON v.photo_id=p.id "
            "GROUP BY sp.id ORDER BY last_at DESC NULLS LAST, sp.id DESC").fetchall()
        return [dict(r) for r in rows]

    def spot_regions(self) -> dict[int, str]:
        """鸟点 → 主地区(该点照片所属批次 region_id 的众数)。只读查询。
        生涯页足迹「点省份只看该省鸟点」用。"""
        rows = self.conn.execute(
            "SELECT p.spot_id sid, b.region_id rid, COUNT(*) n "
            "FROM photos p JOIN batches b ON b.id=p.batch_id "
            "WHERE p.spot_id IS NOT NULL AND b.region_id IS NOT NULL "
            "GROUP BY p.spot_id, b.region_id ORDER BY n DESC").fetchall()
        out: dict[int, str] = {}
        for r in rows:
            out.setdefault(r["sid"], r["rid"])
        return out

    def spot_info(self, spot_id: int):
        r = self.conn.execute("SELECT * FROM spots WHERE id=?", (spot_id,)).fetchone()
        return dict(r) if r else None

    def create_spot(self, name: str, lat: float | None = None,
                    lon: float | None = None, note: str = "",
                    short_name: str = "", city: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO spots(name,lat,lon,note,short_name,city) "
            "VALUES(?,?,?,?,?,?)", (name, lat, lon, note, short_name, city))
        self.conn.commit()
        return cur.lastrowid

    def update_spot(self, spot_id: int, name: str | None = None,
                    note: str | None = None, lat: float | None = None,
                    lon: float | None = None, short_name: str | None = None,
                    city: str | None = None, *,
                    clear_lat: bool = False, clear_lon: bool = False,
                    clear_coords: bool = False):
        """更新鸟点字段；坐标区分「未提供=保留」与「显式清空=NULL」。

        - 默认 lat/lon=None 表示未提供，保留原值（兼容旧调用方）。
        - clear_lat=True / clear_lon=True 显式把对应坐标写成 SQL NULL。
        - clear_coords=True 等价于同时 clear_lat + clear_lon。
        - name/note/short_name/city 语义不变（None=保留；空串=清空）。
        """
        cur = self.spot_info(spot_id)
        if not cur:
            return
        if clear_coords:
            clear_lat = clear_lon = True
        new_lat = None if clear_lat else (
            lat if lat is not None else cur["lat"])
        new_lon = None if clear_lon else (
            lon if lon is not None else cur["lon"])
        self.conn.execute(
            "UPDATE spots SET name=?, note=?, lat=?, lon=?, short_name=?, "
            "city=? WHERE id=?",
            (name if name is not None else cur["name"],
             note if note is not None else cur["note"],
             new_lat,
             new_lon,
             (short_name if short_name is not None
              else (cur["short_name"] if "short_name" in cur.keys() else "")),
             (city if city is not None
              else (cur["city"] if "city" in cur.keys() else "")),
             spot_id))
        # 0.8.7修(外审采纳): 鸟点名称/坐标/备注写进每张照片的sidecar,
        # 改点后必须让相关目录变脏, 否则换电脑导入会回填旧信息
        # BT-DB-007: dirty 标记与业务更新同一事务提交
        self._mark_dirty_tx(spot_id=spot_id)
        self.conn.commit()

    def delete_spot(self, spot_id: int):
        """删点不删照片, 挂载自动解除。"""
        self._mark_dirty_tx(spot_id=spot_id)
        self.conn.execute("UPDATE photos SET spot_id=NULL WHERE spot_id=?",
                          (spot_id,))
        self.conn.execute("DELETE FROM spots WHERE id=?", (spot_id,))
        self.conn.commit()

    def set_photo_spot(self, photo_id: int, spot_id: int | None):
        self.conn.execute("UPDATE photos SET spot_id=? WHERE id=?",
                          (spot_id, photo_id))
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def set_photos_spot(self, photo_ids: list[int], spot_id: int | None):
        """批量挂载(单事务)。"""
        self.conn.executemany(
            "UPDATE photos SET spot_id=? WHERE id=?",
            [(spot_id, pid) for pid in photo_ids])
        self._mark_dirty_tx(photo_ids=list(photo_ids))
        self.conn.commit()

    def spot_photos(self, spot_id: int) -> list[dict]:
        """鸟点内照片(含已识别种数与代表种名), 按拍摄时间倒序。"""
        rows = self.conn.execute(
            "SELECT p.id, p.path, p.file_hash, "
            "  COALESCE(e.dt_original, p.added_at) AS taken_at, "
            "  (SELECT v.eff_code FROM v_records v WHERE v.photo_id=p.id AND v.rank=1 "
            "   ORDER BY v.confidence DESC LIMIT 1) AS main_code, "
            "  (SELECT COUNT(DISTINCT v2.eff_code) FROM v_records v2 "
            "   WHERE v2.photo_id=p.id) AS n_species "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE p.spot_id=? ORDER BY taken_at DESC", (spot_id,)).fetchall()
        return [dict(r) for r in rows]

    def spot_species(self, spot_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT v.eff_code AS code, s.cn, s.en, s.sci, "
            "  COUNT(DISTINCT v.photo_id) AS n, MAX(v.taken_at) AS last_at "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "JOIN species s ON s.code=v.eff_code "
            "WHERE p.spot_id=? GROUP BY v.eff_code "
            "ORDER BY n DESC, last_at DESC", (spot_id,)).fetchall()
        return [dict(r) for r in rows]

    def nearest_spot(self, lat: float, lon: float, max_m: float = 300.0):
        """300m内最近的鸟点, 返回(鸟点dict或None, 距离m)。"""
        from .core.spots import haversine_m
        best, best_d = None, max_m
        for r in self.conn.execute(
                "SELECT * FROM spots WHERE lat IS NOT NULL AND lon IS NOT NULL"):
            d = haversine_m(lat, lon, r["lat"], r["lon"])
            if d <= best_d:
                best, best_d = dict(r), d
        return best, (best_d if best else None)

    def review_pending_counts(self, batch_id: int | None = None) -> dict[str, int]:
        """待复核计数(全 rank): records=记录数, photos=照片数(按张去重)。"""
        return review_pending_counts(self.conn, batch_id=batch_id)

    def review_pending_photo_ids(self) -> set[int]:
        """待复核照片 id 集合(全 rank, 与 review_queue 同谓词)。"""
        return review_pending_photo_ids(self.conn)

    def review_queue(self) -> list[dict]:
        """待复核: 低置信或整图兜底的未确认记录(全部rank, 2026-11-04用户:
        多鸟照片的第二只低置信鸟此前直接进鸟种库绕过待复核)。"""
        rows = self.conn.execute(
            "SELECT v.record_id, v.photo_id, v.path, v.confidence, v.source, "
            "  s.code, s.cn, s.en, v.taken_at "
            "FROM v_records v JOIN species s ON s.code=v.eff_code "
            f"WHERE {review_pending_sql('v')} "
            "ORDER BY v.confidence ASC").fetchall()
        return [dict(r) for r in rows]

    def stats_summary(self) -> dict:
        lifer_list = self.lifers()
        yearly: dict[str, int] = {}
        cumulative = 0
        by_year_new: dict[str, int] = {}
        for li in lifer_list:
            y = (li["first_at"] or "")[:4]
            by_year_new[y] = by_year_new.get(y, 0) + 1
        series = []
        for y in sorted(by_year_new):
            cumulative += by_year_new[y]
            series.append({"year": y, "new": by_year_new[y], "total": cumulative})
        return {"photos": self.photo_count(), "species": len(lifer_list),
                "series": series}

    # ---------- 个人成就 ----------
    RAPTOR_ORDERS = ("鹰形目", "隼形目", "鸮形目")  # i18n:ok
    WATERBIRD_ORDERS = ("鸻形目", "雁形目", "鹈形目", "鹤形目", "鸊鷉目", "鲣鸟目")  # i18n:ok

    def shooting_days(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(DISTINCT substr(taken_at,1,10)) FROM v_records"
        ).fetchone()[0]

    def streak_days(self) -> tuple[int, int]:
        """(当前连续, 最长连续) 观鸟天数(按记录日期)。"""
        rows = [r[0] for r in self.conn.execute(
            "SELECT DISTINCT substr(taken_at,1,10) d FROM v_records "
            "WHERE taken_at IS NOT NULL ORDER BY d")]
        if not rows:
            return 0, 0
        from datetime import date, timedelta
        # 防御: 非ISO日期(EXIF冒号未规范化/脏数据)跳过, 不让统计页崩
        days = []
        for d in rows:
            try:
                days.append(date.fromisoformat(d))
            except ValueError:
                continue
        if not days:
            return 0, 0
        longest = cur = 1
        for a, b in zip(days, days[1:]):
            cur = cur + 1 if (b - a).days == 1 else 1
            longest = max(longest, cur)
        today = date.today()
        current = 0
        for d in reversed(days):
            if (today - d).days <= 1:
                current += 1
                today = d
            else:
                break
        return current, longest

    def group_species_count(self, orders: tuple[str, ...]) -> int:
        """目(order_cn)属于给定集合的已收录鸟种数。"""
        q = (f"SELECT COUNT(DISTINCT v.eff_code) FROM v_records v "
             f"JOIN species s ON s.code=v.eff_code "
             f"WHERE s.order_cn IN ({','.join('?' * len(orders))})")
        return self.conn.execute(q, orders).fetchone()[0]

    def achievements_summary(self) -> dict:
        """成就页数据: 各里程碑的当前值/解锁日期(达成时的首见日期)。"""
        lifers = self.lifers()
        n_species = len(lifers)
        n_photos = self.photo_count()
        n_spots = self.conn.execute(
            "SELECT COUNT(*) FROM spots WHERE lat IS NOT NULL").fetchone()[0]
        cur_streak, max_streak = self.streak_days()

        def species_unlock(n: int) -> str | None:
            # 第n种的解锁日 = lifer列表(按首见升序)第n项的first_at
            return (lifers[n - 1]["first_at"] or "")[:10] if n_species >= n else None

        def photos_unlock(n: int) -> str | None:
            if n_photos < n:
                return None
            r = self.conn.execute(
                "SELECT COALESCE((SELECT dt_original FROM exif e "
                " WHERE e.photo_id=p.id), p.added_at) t FROM photos p "
                "ORDER BY t LIMIT 1 OFFSET ?", (n - 1,)).fetchone()
            return (r[0] or "")[:10] if r else None

        def spots_unlock(n: int) -> str | None:
            if n_spots < n:
                return None
            r = self.conn.execute(
                "SELECT substr(created_at,1,10) FROM spots "
                "WHERE lat IS NOT NULL ORDER BY id LIMIT 1 OFFSET ?",
                (n - 1,)).fetchone()
            return r[0] if r else None

        return {
            "photos": n_photos, "species": n_species,
            "spots": n_spots, "shooting_days": self.shooting_days(),
            "cur_streak": cur_streak, "max_streak": max_streak,
            "raptors": self.group_species_count(self.RAPTOR_ORDERS),  # i18n:ok
            "waterbirds": self.group_species_count(self.WATERBIRD_ORDERS),  # i18n:ok
            "species_unlock": species_unlock,
            "photos_unlock": photos_unlock,
            "spots_unlock": spots_unlock,
        }

    # ---------- 原图可用性 / 重新链接(换电脑/文件移动后) ----------
    def file_status(self, max_age: float = 3.0) -> dict:
        """全库原图可用性一次扫描(0.8-②):
        {"ok": n, "offline": {卷根: [ids]}, "missing": [ids], "n_offline": n}。

        同一刷新周期多页共享(缓存max_age秒); 结果写回 photos.missing
        (0可用/1离线卷/2不在原位置)供轻量查询。离线卷按卷只stat一次。
        同步语义不变(WP-V2): 缓存新鲜返回同一对象, 否则当场扫完才返回;
        时间线的后台扫描走 rows/apply 两块复用, 不经过这里。"""
        fs = self.file_status_cached(max_age)
        if fs is not None:
            return fs
        # 同步真扫描也是一次「更新的库状态」(WP-V2代际守卫): 推进代数,
        # 让比它更早快照的在飞后台扫描回传时整份丢弃——apply_file_status
        # 本身不加(后台回传与同步扫描共用它), 代数只在状态推进处加。
        self._fs_gen = getattr(self, "_fs_gen", 0) + 1
        from .core.offline import classify_paths
        return self.apply_file_status(classify_paths(self.file_status_rows()))

    def file_status_cached(self, max_age: float = 3.0) -> dict | None:
        """只读缓存: 新鲜就返回上次扫描结果, 过期返回 None(不扫描)。"""
        import time
        cached = getattr(self, "_fs_cache", None)
        if cached and time.monotonic() - cached[0] < max_age:
            return cached[1]
        return None

    def file_status_rows(self) -> list[tuple[int, str]]:
        """扫描输入快照: [(photo_id, path)]。一条SQL, 界面线程调也很快;
        后台作业拿到的只是普通元组, 全程不碰数据库。"""
        return [(r["id"], r["path"])
                for r in self.conn.execute(
                    "SELECT id, path FROM photos").fetchall()]

    def file_status_known(self) -> dict:
        """不碰磁盘: 按上次扫描回写的 photos.missing(0/1/2)拼出与
        file_status() 同结构的结果(WP-V2 时间线先用它画, 扫描挪后台)。"""
        from .core.offline import drive_root
        offline: dict[str, list[int]] = {}
        missing: list[int] = []
        ok = 0
        for r in self.conn.execute(
                "SELECT id, missing, path FROM photos").fetchall():
            if r["missing"] == 1:
                root = drive_root(r["path"])
                if root:
                    offline.setdefault(root, []).append(r["id"])
                else:      # 记着离线却算不出卷根: 只能按不在原位置处理
                    missing.append(r["id"])
            elif r["missing"] == 2:
                missing.append(r["id"])
            else:
                ok += 1
        return {"ok": ok, "offline": offline, "missing": missing,
                "n_offline": sum(len(v) for v in offline.values())}

    def apply_file_status(self, cls: dict) -> dict:
        """把一次 classify_paths 的结果整理成同结构结果、回写
        photos.missing、记缓存并返回(WP-V2: 同步扫描与后台扫描回传共用)。

        结果没变就不写库(此前每次扫描都白写一遍): 先和 file_status_known()
        比按卷根分组的离线集合与丢失集合, 相同只刷新缓存时间。只能在
        界面线程调用(它写 SQLite)。"""
        import time
        res = {"ok": len(cls["ok"]), "offline": cls["offline"],
               "missing": cls["missing"],
               "n_offline": sum(len(v) for v in cls["offline"].values())}
        known = self.file_status_known()
        same = (known["ok"] == res["ok"]
                and set(known["missing"]) == set(res["missing"])
                and {k: set(v) for k, v in known["offline"].items()}
                == {k: set(v) for k, v in res["offline"].items()})
        if not same:
            try:
                self.conn.execute("UPDATE photos SET missing=0 WHERE missing<>0")
                for ids in cls["offline"].values():
                    self.conn.executemany(
                        "UPDATE photos SET missing=1 WHERE id=?",
                        [(i,) for i in ids])
                self.conn.executemany("UPDATE photos SET missing=2 WHERE id=?",
                                      [(i,) for i in cls["missing"]])
                self.conn.commit()
            except sqlite3.Error:
                pass
        self._fs_cache = (time.monotonic(), res)
        return res

    def invalidate_file_status(self):
        # WP-V2代际守卫: 清缓存同时推进代数——在飞的旧快照(如 relink 把
        # 路径改好之前取的)回传时对不上号, 整份丢弃并重扫, 不会把刚
        # 重新链接好的照片又写回 missing=2 挂到下一次刷新。
        self._fs_cache = None
        self._fs_gen = getattr(self, "_fs_gen", 0) + 1

    # ---------- 标注随文件夹走(0.8-①): 脏目录标记 + flush ----------
    def _sidecar_dirty_load_state(self) -> dict:
        """P1-01: dirty 三态（pending/clean/unknown）；unknown 时保留诊断证据。"""
        from .core.sidecar_state import (parse_dirty_value,
                                         preserve_dirty_state_evidence)
        try:
            raw = self.get_setting("sidecar_dirty_json", "")
        except Exception as exc:
            return {"status": "unknown", "dirs": [],
                    "error": "read failed: %s" % exc, "raw": None,
                    "evidence": ""}
        st = parse_dirty_value(raw)
        if st["status"] == "unknown":
            st["evidence"] = preserve_dirty_state_evidence(
                self.root, raw, st["error"])
        else:
            st["evidence"] = ""
        return st

    def _sidecar_dirty_load(self) -> list[str]:
        """BT-DB-007: 持久化 dirty 目录集合（settings.sidecar_dirty_json）。

        P1-01：无法确认（损坏/不可读）时绝不静默返回空列表，抛
        SidecarDirtyStateError；损坏原值另存诊断证据且原值保持不变。
        """
        from .core.sidecar_state import SidecarDirtyStateError
        st = self._sidecar_dirty_load_state()
        if st["status"] == "unknown":
            raise SidecarDirtyStateError(
                "sidecar dirty state unknown: %s%s" % (
                    st.get("error") or "unknown",
                    " (evidence: %s)" % st["evidence"]
                    if st.get("evidence") else ""))
        return list(st["dirs"])

    def _sidecar_dirty_gens_load(self) -> dict:
        """P1-03: 每目录 generation 映射（独立 setting，兼容旧 dirty 列表）。"""
        from .core.sidecar_state import (SidecarDirtyStateError,
                                         parse_gens_value)
        import time as _t
        raw = self.get_setting("sidecar_dirty_gen_json", "")
        st = parse_gens_value(raw)
        if st["error"]:
            try:
                from .core.diagnostic_store import preserve_corrupt_evidence
                preserve_corrupt_evidence(
                    self.root, self.root / "catalog.db#sidecar_dirty_gen_json",
                    str(raw).encode("utf-8"), st["error"])
            except Exception:
                pass
            raise SidecarDirtyStateError(
                "sidecar dirty generation state unknown: %s" % st["error"])
        return dict(st["gens"])

    def _sidecar_dirty_gens_save(self, gens):
        """在当前事务内写 generation 映射（不 commit）。"""
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES('sidecar_dirty_gen_json',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(dict(sorted(gens.items())), ensure_ascii=False),))

    def _sidecar_dirty_save(self, dirs, gens=None):
        """写入持久 dirty 列表（不 commit，随调用方事务提交/回滚）。"""
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES('sidecar_dirty_json',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(sorted(set(dirs)), ensure_ascii=False),))
        if gens is not None:
            self._sidecar_dirty_gens_save(gens)

    # ---------- A4: 导入 Sidecar 回填持久待办（settings.sidecar_import_pending） ----------
    def _sidecar_import_pending_load_state(self) -> dict:
        """三态读取导入 Sidecar 待办；unknown 保留诊断证据，不按空列表覆盖。"""
        from .core.sidecar_state import (parse_import_pending_value,
                                         preserve_pending_state_evidence)
        try:
            raw = self.get_setting("sidecar_import_pending", "")
        except Exception as exc:
            return {"status": "unknown", "items": [],
                    "error": "read failed: %s" % exc, "raw": None,
                    "evidence": ""}
        st = parse_import_pending_value(raw)
        if st["status"] == "unknown":
            st["evidence"] = preserve_pending_state_evidence(
                self.root, raw, st["error"])
        else:
            st["evidence"] = ""
        return st

    def _sidecar_import_pending_load(self) -> list[dict]:
        from .core.sidecar_state import SidecarPendingStateError
        st = self._sidecar_import_pending_load_state()
        if st["status"] == "unknown":
            raise SidecarPendingStateError(
                "sidecar import pending state unknown: %s%s" % (
                    st.get("error") or "unknown",
                    " (evidence: %s)" % st["evidence"]
                    if st.get("evidence") else ""))
        return [dict(x) for x in st["items"]]

    def _sidecar_import_pending_save(self, items, *, commit=False):
        """原子写入待办清单（JSON 列表，写入当前事务；commit=True 时提交）。"""
        data = json.dumps(list(items), ensure_ascii=False,
                          separators=(",", ":"))
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES('sidecar_import_pending',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (data,))
        if commit:
            self.conn.commit()

    def _sidecar_import_pending_add(self, entries, *, commit=True) -> int:
        """追加待办条目（BEGIN IMMEDIATE 读改写，按 photo_id/hash/folder 去重）。

        返回实际新增条数；同一事务内完成读取/合并/写入，崩溃回滚保留旧值。
        """
        from .core.sidecar_state import import_pending_key
        normalized = []
        for e in entries or []:
            if not isinstance(e, dict):
                raise ValueError("pending entry must be object")
            pid = e.get("photo_id")
            fh = e.get("file_hash")
            sf = e.get("source_folder")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
                raise ValueError("invalid pending photo_id: %r" % (pid,))
            if not isinstance(fh, str) or not fh.strip():
                raise ValueError("invalid pending file_hash")
            if not isinstance(sf, str) or not sf.strip():
                raise ValueError("invalid pending source_folder")
            normalized.append({"photo_id": int(pid), "file_hash": fh,
                               "source_folder": sf})
        if not normalized:
            return 0
        conn = self.conn
        started = False
        try:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
                started = True
            cur_items = self._sidecar_import_pending_load()
            existing = {import_pending_key(x["photo_id"], x["file_hash"],
                                           x["source_folder"])
                        for x in cur_items}
            added = 0
            for it in normalized:
                k = import_pending_key(it["photo_id"], it["file_hash"],
                                       it["source_folder"])
                if k in existing:
                    continue
                cur_items.append(it)
                existing.add(k)
                added += 1
            if added:
                self._sidecar_import_pending_save(cur_items)
            if commit:
                conn.commit()
            return added
        except Exception:
            try:
                if started or conn.in_transaction:
                    conn.rollback()
            except Exception:
                pass
            raise

    def _sidecar_import_pending_remove(self, entries, *, commit=True) -> int:
        """原子移除已完成待办条目（只移除显式匹配键，保留并发新增条目）。"""
        from .core.sidecar_state import import_pending_key
        remove_keys = set()
        for e in entries or []:
            try:
                remove_keys.add(import_pending_key(
                    e["photo_id"], e["file_hash"], e["source_folder"]))
            except Exception:
                continue
        if not remove_keys:
            return 0
        conn = self.conn
        started = False
        try:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
                started = True
            cur_items = self._sidecar_import_pending_load()
            kept = []
            for x in cur_items:
                try:
                    k = import_pending_key(x["photo_id"], x["file_hash"],
                                           x["source_folder"])
                except Exception:
                    k = None
                if k in remove_keys:
                    continue
                kept.append(x)
            removed = len(cur_items) - len(kept)
            if removed:
                self._sidecar_import_pending_save(kept)
            if commit:
                conn.commit()
            return removed
        except Exception:
            try:
                if started or conn.in_transaction:
                    conn.rollback()
            except Exception:
                pass
            raise

    def _sidecar_import_pending_mark_failed(self, entries, *, commit=True) -> int:
        """为失败待办累积 attempts/last_error（保留条目，不静默丢弃）。"""
        from .core.sidecar_state import import_pending_key
        marks = {}
        for e in entries or []:
            try:
                k = import_pending_key(e["photo_id"], e["file_hash"],
                                       e["source_folder"])
            except Exception:
                continue
            marks[k] = str(e.get("error") or e.get("last_error") or "failed")
        if not marks:
            return 0
        conn = self.conn
        started = False
        try:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
                started = True
            cur_items = self._sidecar_import_pending_load()
            changed = 0
            out = []
            for x in cur_items:
                try:
                    k = import_pending_key(x["photo_id"], x["file_hash"],
                                           x["source_folder"])
                except Exception:
                    out.append(x)
                    continue
                if k in marks:
                    y = dict(x)
                    y["attempts"] = int(y.get("attempts") or 0) + 1
                    y["last_error"] = marks[k]
                    out.append(y)
                    changed += 1
                else:
                    out.append(x)
            if changed:
                self._sidecar_import_pending_save(out)
            if commit:
                conn.commit()
            return changed
        except Exception:
            try:
                if started or conn.in_transaction:
                    conn.rollback()
            except Exception:
                pass
            raise

    def _dirty_dirs_for(self, photo_ids=None, record_id=None, spot_id=None,
                        paths=None) -> list[str]:
        import os
        ps = [p for p in (paths or []) if p]
        ids = list(photo_ids or [])
        if record_id is not None:
            r = self.conn.execute("SELECT photo_id FROM records WHERE id=?",
                                  (record_id,)).fetchone()
            if r:
                ids.append(r["photo_id"])
        if spot_id is not None:
            ids += [r["id"] for r in self.conn.execute(
                "SELECT id FROM photos WHERE spot_id=?", (spot_id,))]
        if ids:
            q = ",".join("?" * len(ids))
            ps += [r["path"] for r in self.conn.execute(
                f"SELECT path FROM photos WHERE id IN ({q})", ids)]
        return [os.path.dirname(p) for p in ps if p]

    def _mark_dirty_tx(self, dirs=None, *, photo_ids=None, record_id=None,
                       spot_id=None, paths=None, commit: bool = False):
        """BT-DB-007: 在当前数据库事务内标记 Sidecar dirty（同事务提交/回滚）。
        P1-03: 同时为每个目录递增 generation（独立 setting，同一事务），
        flush 只有在 generation 未变时才允许清除 dirty，避免并发写入丢失。
        P1-02: dirty 状态损坏时抛错并保留原值/诊断证据，绝不按空列表重建覆盖。"""
        ds = list(dirs or [])
        if any(x is not None for x in (photo_ids, record_id, spot_id, paths)):
            ds += self._dirty_dirs_for(photo_ids=photo_ids, record_id=record_id,
                                       spot_id=spot_id, paths=paths)
        if not ds:
            return self.sidecar_dirty_count()
        old_dirs = set(self._sidecar_dirty_load())
        old_gens = self._sidecar_dirty_gens_load()
        new = old_dirs | set(ds)
        import time as _t
        max_gen = max(old_gens.values(), default=0)
        stamp = max(int(_t.time_ns()), max_gen + 1)
        new_gens = dict(old_gens)
        for d in sorted(set(ds)):
            new_gens[d] = max(stamp, old_gens.get(d, -1) + 1)
        if new != old_dirs or new_gens != old_gens:
            self._sidecar_dirty_save(new, new_gens)
        if commit:
            self.conn.commit()
        return len(new)

    def _drop_unreferenced_missing_dirty_tx(self, old_dirs):
        """NA-01: 重链后清理已不存在且无任何照片引用的旧目录 dirty。

        仅删除同时满足“目录已不存在”且“photos.path/raw_path 不再引用该目录”
        的 dirty 条目；不触碰仍存在目录、驱动离线目录或其他照片仍在引用的目录。
        """
        cand = {d for d in (old_dirs or []) if d}
        if not cand:
            return
        try:
            missing = {d for d in cand if not Path(d).is_dir()}
        except OSError:
            return
        if not missing:
            return
        dirty = set(self._sidecar_dirty_load())
        if not (dirty & missing):
            return
        refs = set()
        for r in self.conn.execute("SELECT path, raw_path FROM photos"):
            for col in ("path", "raw_path"):
                p = r[col]
                if p:
                    refs.add(os.path.normcase(os.path.normpath(
                        os.path.dirname(p))))
        gens = self._sidecar_dirty_gens_load()
        new_dirty = set()
        new_gens = dict(gens)
        changed = False
        for d in dirty:
            nd = os.path.normcase(os.path.normpath(d))
            if d in missing and nd not in refs:
                new_gens.pop(d, None)
                changed = True
                continue
            new_dirty.add(d)
        if changed or new_gens != gens:
            self._sidecar_dirty_save(new_dirty, new_gens)

    def _sidecar_touch(self, photo_ids=None, record_id=None, spot_id=None,
                       paths=None):
        """兼容壳：解析受影响目录并持久标记 dirty。内部调用点已改为同事务
        `_mark_dirty_tx`；保留此入口给外部/测试调用。"""
        return self._mark_dirty_tx(photo_ids=photo_ids, record_id=record_id,
                                   spot_id=spot_id, paths=paths, commit=True)

    def flush_sidecars_detailed(self, export_fn=None) -> dict:
        """P1-03: 带 generation 校验的 flush，返回 {flushed, remaining, errors, dirty_left}。

        仅当导出期间目录 generation 未变化（且仍处于 dirty）才清除标记；
        清除使用 BEGIN IMMEDIATE 事务，避免与并发写入者竞态；任何清除异常
        回滚并保留 dirty 标记。
        """
        from .core.sidecar_state import (SidecarDirtyStateError,
                                         parse_dirty_value,
                                         parse_gens_value)
        st = self._sidecar_dirty_load_state()
        if st["status"] == "unknown":
            raise SidecarDirtyStateError(
                "sidecar dirty state unknown: %s" % (st.get("error") or ""))
        dirs = list(st["dirs"])
        if not dirs:
            return {"flushed": [], "remaining": [], "errors": [],
                    "dirty_left": 0}
        gens = self._sidecar_dirty_gens_load()
        snap = {d: gens.get(d, 0) for d in dirs}
        if export_fn is None:
            from .core.sidecar import export_folder as export_fn
        done: list[str] = []
        errors: list[dict] = []
        for d in dirs:
            try:
                ok = export_fn(self, d) is not None
                why = "" if ok else "export failed"
                if not ok:
                    try:
                        from .core.sidecar import read_sidecar_detailed
                        if not Path(d).is_dir():
                            why = "folder missing or unavailable"
                        else:
                            stt = read_sidecar_detailed(d)
                            if stt["status"] in ("corrupt", "unreadable"):
                                why = "sidecar %s: %s" % (
                                    stt["status"], stt.get("error") or "")
                            elif stt["status"] == "unsupported_version":
                                why = "sidecar unsupported version: %s" % (
                                    stt.get("error") or "")
                            else:
                                why = "export failed (unwritable or disk error)"
                    except Exception:
                        pass
            except Exception as exc:
                ok = False
                why = "export failed: %s" % exc
            if ok:
                done.append(d)
            else:
                errors.append({"dir": d, "error": why})
        remaining = list(dirs)
        clear_errors = []
        if done:
            try:
                if self.conn.in_transaction:
                    self.conn.commit()
                self.conn.execute("BEGIN IMMEDIATE")
                row = self.conn.execute(
                    "SELECT value FROM settings WHERE key='sidecar_dirty_json'"
                ).fetchone()
                cur_st = parse_dirty_value(row["value"] if row else "")
                rowg = self.conn.execute(
                    "SELECT value FROM settings WHERE key='sidecar_dirty_gen_json'"
                ).fetchone()
                gst = parse_gens_value(rowg["value"] if rowg else "")
                if cur_st["status"] == "unknown" or gst["error"]:
                    self.conn.rollback()
                    raise SidecarDirtyStateError(
                        "dirty state changed to unknown during flush")
                cur_dirs = list(cur_st["dirs"])
                cur_gens = dict(gst["gens"])
                remaining = list(cur_dirs)
                for d in done:
                    if d in remaining and cur_gens.get(d, 0) == snap.get(d, 0):
                        remaining.remove(d)
                self.conn.execute(
                    "INSERT INTO settings(key,value) VALUES('sidecar_dirty_json',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (json.dumps(sorted(set(remaining)), ensure_ascii=False),))
                self.conn.commit()
            except SidecarDirtyStateError:
                try:
                    if self.conn.in_transaction:
                        self.conn.rollback()
                except Exception:
                    pass
                raise
            except Exception as exc:
                try:
                    if self.conn.in_transaction:
                        self.conn.rollback()
                except Exception:
                    pass
                clear_errors = [{"dir": d, "error": "clear dirty failed: %s" % exc}
                                for d in done]
                remaining = list(dirs)
        errors.extend(clear_errors)
        return {"flushed": done, "remaining": remaining, "errors": errors,
                "dirty_left": len(remaining)}

    def flush_sidecars(self) -> int:
        """把持久 dirty 目录的 sidecar 写出；成功且 generation 未变才清除。
        目录不可达、写入失败或并发新修改一律保留 dirty（下次重试）。
        详细结果保存到 last_flush_report 供退出提示/重试使用。"""
        rep = self.flush_sidecars_detailed()
        self.last_flush_report = rep
        return len(rep.get("flushed") or [])

    def sidecar_dirty_count(self) -> int:
        return len(self._sidecar_dirty_load())

    def missing_photo_ids(self) -> list[int]:
        """当前不可读的照片id(离线卷+不在原位置)。"""
        st = self.file_status(max_age=0)
        out = list(st["missing"])
        for ids in st["offline"].values():
            out.extend(ids)
        return sorted(out)

    def relink_photos(self, new_dir: Path, confirm_mismatch=None) -> int:
        """原文件移动/换电脑后: 在新目录(含子目录)重新匹配。

        匹配顺序: ①同名候选里 file_hash 相同者; ②按 size 预筛再比 hash
        (改过名的文件也能找回, 内容优先于名字); ③同名唯一但内容不同时,
        正常期必须通过 confirm_mismatch 明确确认才更新 path 和 hash；
        无回调/用户拒绝/无法确认时保留原记录，不覆盖不删除不改旧 Hash。
        按角色限制候选：成品照片/视频/已挂附属 RAW；孤立纯 RAW 不在重链范围。
        只处理当前路径不可读的照片; 返回重新链接成功数。"""
        import os
        from .media import file_hash as _fh
        from .exif import SUPPORTED_EXTS
        from .core.exporter import RAW_EXTS
        from .core.video import VIDEO_EXTS
        new_dir = Path(new_dir)
        if not new_dir.is_dir():
            return 0
        all_exts = set(SUPPORTED_EXTS) | set(VIDEO_EXTS) | set(RAW_EXTS)
        by_name: dict[str, list[Path]] = {}
        by_size: dict[int, list[Path]] = {}
        for f in new_dir.rglob("*"):
            try:
                if f.is_file() and f.suffix.lower() in all_exts:
                    by_name.setdefault(f.name.lower(), []).append(f)
                    by_size.setdefault(f.stat().st_size, []).append(f)
            except OSError:
                continue
        hash_cache: dict[Path, str] = {}

        def h(p: Path) -> str:
            v = hash_cache.get(p)
            if v is None:
                try:
                    v = _fh(p)
                except OSError:
                    v = ""
                hash_cache[p] = v
            return v

        relinked = 0
        taken: set[Path] = set()
        touched_dirs: list[str] = []
        missing_old_dirs: list[str] = []
        rows = self.conn.execute(
            "SELECT id, path, file_hash, size, is_video, raw_path FROM photos"
        ).fetchall()
        for r in rows:
            if os.path.exists(r["path"]):
                continue
            old_path = r["path"]
            rext = Path(old_path).suffix.lower()
            # BT-FS-004 / 6.3 角色白名单
            if rext in RAW_EXTS:
                continue                    # 历史孤立纯 RAW 不重链
            is_vid = bool(r["is_video"]) or rext in VIDEO_EXTS
            allowed = VIDEO_EXTS if is_vid else SUPPORTED_EXTS
            name = os.path.basename(old_path).lower()
            cands = [c for c in by_name.get(name, [])
                     if c not in taken and c.suffix.lower() in allowed]
            target = next((c for c in cands if h(c) == r["file_hash"]), None)
            if target is None and r["size"]:
                target = next(
                    (c for c in by_size.get(r["size"], [])
                     if c not in taken and c.suffix.lower() in allowed
                     and h(c) == r["file_hash"]), None)
            upd_hash = r["file_hash"]
            if target is None and len(cands) == 1:
                cand = cands[0]
                nh = h(cand)
                if nh == r["file_hash"] and nh:
                    target = cand
                else:
                    # BT-FS-003: 同名但 Hash 不同 → 明确提示，仅用户确认后更新
                    confirmed = False
                    if confirm_mismatch is not None:
                        try:
                            confirmed = bool(confirm_mismatch(
                                old_path, str(cand), r["file_hash"], nh))
                        except Exception:
                            confirmed = False
                    if confirmed and nh:
                        target = cand
                        upd_hash = nh
                    else:
                        continue        # 保留原记录/旧 Hash，不覆盖不删除
            if not target:
                continue
            taken.add(target)
            try:
                st = target.stat()
            except OSError:
                continue
            self.conn.execute(
                "UPDATE photos SET path=?, file_hash=?, size=?, mtime=?, "
                "missing=0 WHERE id=?",
                (str(target), upd_hash, st.st_size, st.st_mtime, r["id"]))
            # 附属 RAW 同步重链（仅已挂 raw_path 的记录）
            if r["raw_path"]:
                for ext in RAW_EXTS:
                    rc = target.with_suffix(ext)
                    try:
                        if rc.is_file() and rc != target:
                            rh = h(rc)
                            self.conn.execute(
                                "UPDATE photos SET raw_path=?, raw_hash=? "
                                "WHERE id=?", (str(rc), rh, r["id"]))
                            touched_dirs.append(str(rc.parent))
                            break
                    except OSError:
                        continue
            # NA-01: 旧目录已被移动/不存在时不再把它标为 dirty（否则退出/启动会
            # 永久提示 folder missing 且重试无法清除）；旧目录仍存在时维持双向标脏。
            dirty_paths = [str(target)]
            old_dir = str(Path(old_path).parent)
            try:
                if Path(old_path).parent.is_dir():
                    dirty_paths.insert(0, old_path)
                else:
                    missing_old_dirs.append(old_dir)
            except OSError:
                missing_old_dirs.append(old_dir)
            self._mark_dirty_tx(paths=dirty_paths)
            touched_dirs.append(old_dir)
            touched_dirs.append(str(target.parent))
            relinked += 1
        if missing_old_dirs:
            self._drop_unreferenced_missing_dirty_tx(missing_old_dirs)
        self.conn.commit()
        if relinked:
            self.invalidate_file_status()
        return relinked

    # ---------- eBird 导出 ----------
    def ebird_export_rows(self) -> list[dict]:
        """按 (鸟点, 日期) 聚合每鸟种一行, eBird CSV 兼容。

        Common/Scientific Name 用物种表英文名/学名; Count=照片数;
        Location=鸟点名(无鸟点用拍摄地区名); Date/Time 取EXIF;
        Protocol=Incidental(照片库逐条记录最贴切)。
        """
        from .core.regions import region_display
        rows = self.conn.execute(
            """SELECT v.eff_code, s.en, s.sci,
                      sp.name AS spot_name,
                      substr(v.taken_at,1,10) AS date,
                      substr(v.taken_at,12,5) AS time,
                      b.region_id AS region_id,
                      COUNT(DISTINCT v.photo_id) AS n
               FROM v_records v
               JOIN species s ON s.code=v.eff_code
               JOIN photos p ON p.id=v.photo_id
               LEFT JOIN spots sp ON sp.id=p.spot_id
               LEFT JOIN batches b ON b.id=p.batch_id
               WHERE v.taken_at IS NOT NULL AND v.taken_at != ''
               GROUP BY v.eff_code, p.spot_id, date, region_id
               ORDER BY date, spot_name, s.en""").fetchall()
        out = []
        for r in rows:
            loc = r["spot_name"]
            if not loc:
                loc = region_display(r["region_id"]) if r["region_id"] else ""
            out.append({
                "Common Name": r["en"] or r["sci"] or "",
                "Scientific Name": r["sci"] or "",
                "Count": r["n"],
                "Location": loc,
                "Date": r["date"],
                "Time": r["time"] or "",
                "Protocol": "Incidental",
                "Number of Observers": 1,
            })
        return out

    # ---------- 年度报告 ----------
    def available_years(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT substr(taken_at,1,4) y FROM v_records "
            "WHERE taken_at IS NOT NULL AND taken_at != '' ORDER BY y DESC"
        ).fetchall()
        ys = [r["y"] for r in rows if r["y"]]
        if not ys:
            import datetime
            ys = [datetime.date.today().strftime("%Y")]
        return ys

    def yearly_report(self, year: str) -> dict:
        """年度报告数据: 汇总/月度照片数/年度新种九宫格。"""
        lifers = self.lifers()
        year_first: list[dict] = []       # 生涯首见在该年的物种
        for li in lifers:
            if (li["first_at"] or "")[:4] == year:
                year_first.append(li)
        ys = self.year_summary(year)
        monthly = [0] * 12
        for r in self.conn.execute(
                "SELECT substr(taken_at,6,2) m, COUNT(DISTINCT photo_id) n "
                "FROM v_records WHERE substr(taken_at,1,4)=? GROUP BY m",
                (year,)):
            try:
                monthly[int(r["m"]) - 1] = r["n"]
            except (ValueError, IndexError):
                pass
        monthly_species = [0] * 12
        for r in self.conn.execute(
                "SELECT substr(taken_at,6,2) m, COUNT(DISTINCT eff_code) n "
                "FROM v_records WHERE substr(taken_at,1,4)=? GROUP BY m",
                (year,)):
            try:
                monthly_species[int(r["m"]) - 1] = r["n"]
            except (ValueError, IndexError):
                pass
        photos_year = self.conn.execute(
            "SELECT COUNT(DISTINCT photo_id) FROM v_records "
            "WHERE substr(taken_at,1,4)=?", (year,)).fetchone()[0]
        days = self.conn.execute(
            "SELECT COUNT(DISTINCT substr(taken_at,1,10)) FROM v_records "
            "WHERE substr(taken_at,1,4)=?", (year,)).fetchone()[0]
        busiest = max(range(12), key=lambda i: monthly[i]) + 1 if any(monthly) else None
        # 年度新种九宫格(首见照)
        grid = []
        for li in year_first[:9]:
            row = self.conn.execute(
                "SELECT path, file_hash FROM photos WHERE id=?",
                (li["photo_id"],)).fetchone() if li.get("photo_id") else None
            grid.append({"cn": li["cn"], "en": li["en"],
                         "path": row["path"] if row else None,
                         "hash": row["file_hash"] if row else "",
                         "date": (li["first_at"] or "")[:10]})
        return {"new": len(year_first), "yearbird": ys["yearbird"],
                "photos": photos_year, "days": days,
                "monthly": monthly, "monthly_species": monthly_species,
                "busiest": busiest, "grid": grid,
                "total_species": len(lifers),
                "best18": self.best_of_year(year)}

    # ---------- 年鉴增补(设计规范§3.2: 鸟种档案/地图/时间线三页) ----------
    def year_species(self, year: str) -> list[dict]:
        """年度鸟种档案: 每种=代表照+中英名+次数+首录标记+首末日期+地区,
        按该年首见升序(与设计稿一致)。代表照=标记档位最高, 同档美学×置信
        最高且非拒绝片(WP-M M1); 地区取代表照所在批次(无批次区域留空,
        不虚构)。只读查询。

        首录一组字段(2026-12-14 用户反馈: 此前「首录」行把最早照片的日期
        和代表照的地区拼在一起, "首录 20260531 中国北京"其实是十月北京的
        代表照地区): first_region/first_region_short/first_site/
        first_taken_at/first_photo_id 一律取**该年该种最早一张**的照片
        (同刻并列取 photo_id 最小), region 仍=代表照地区(含义不变)。"""
        from .core import regions as _regions
        rows = self.conn.execute(
            "SELECT v.eff_code AS code, COALESCE(s.cn, s.en, v.eff_code) cn, "
            "  s.en AS en, COUNT(DISTINCT v.photo_id) AS n, "
            "  MIN(v.taken_at) AS first, MAX(v.taken_at) AS last "
            "FROM v_records v LEFT JOIN species s ON s.code=v.eff_code "
            "WHERE substr(v.taken_at,1,4)=? GROUP BY v.eff_code "
            "ORDER BY first, v.eff_code", (year,)).fetchall()
        if not rows:
            return []
        cand: dict[str, dict] = {}
        for r in self.conn.execute(
                "SELECT v.eff_code code, p.path, p.file_hash h, b.region_id rid, "
                "  COALESCE(p.aesthetic,0)*COALESCE(v.confidence,0) score, "
                f"  {mark_tier_sql('p')} tier "
                "FROM v_records v JOIN photos p ON p.id=v.photo_id "
                "LEFT JOIN batches b ON b.id=p.batch_id "
                "WHERE substr(v.taken_at,1,4)=? "
                "  AND (p.pick IS NULL OR p.pick<>'reject')", (year,)):
            cur = cand.get(r["code"])
            if cur is None or (r["tier"], r["score"]) > (cur["tier"],
                                                         cur["score"]):
                cand[r["code"]] = dict(r)
        # 首录照: 内层子查询先求每种该年 MIN(taken_at)(一次扫年内记录),
        # 外层对同刻并列取 MIN(photo_id); SQLite 规定单 MIN 聚合时其余
        # 裸列取自该最小行 —— rid/spot 即最早那张照片的批次区域/鸟点。
        first: dict[str, dict] = {}
        for r in self.conn.execute(
                "SELECT v.eff_code code, MIN(v.photo_id) fpid, "
                "  v.taken_at fat, b.region_id frid, sp.name fspot "
                "FROM v_records v "
                "JOIN (SELECT eff_code c2, MIN(taken_at) t2 FROM v_records "
                "      WHERE substr(taken_at,1,4)=? GROUP BY eff_code) m "
                "  ON m.c2=v.eff_code AND m.t2=v.taken_at "
                "LEFT JOIN photos p ON p.id=v.photo_id "
                "LEFT JOIN batches b ON b.id=p.batch_id "
                "LEFT JOIN spots sp ON sp.id=p.spot_id "
                "WHERE substr(v.taken_at,1,4)=? "
                "GROUP BY v.eff_code", (year, year)):
            first[r["code"]] = dict(r)
        lifer_year = {li["code"]: (li["first_at"] or "")[:4]
                      for li in self.lifers()}
        out = []
        for r in rows:
            d = dict(r)
            c = cand.get(d["code"]) or {}
            d["path"] = c.get("path")
            d["hash"] = c.get("h") or ""
            rid = c.get("rid")
            d["region"] = _regions.region_display(rid) if rid else ""
            d["first_record"] = lifer_year.get(d["code"]) == year
            f = first.get(d["code"]) or {}
            frid = f.get("frid")
            fd = _regions.region_display(frid) if frid else ""
            d["first_region"] = fd
            d["first_region_short"] = _region_short(frid, fd)
            d["first_site"] = f.get("fspot") or ""
            d["first_taken_at"] = f.get("fat") or ""
            d["first_photo_id"] = f.get("fpid")
            out.append(d)
        return out

    def year_geo(self, year: str) -> dict:
        """年度地理分布(年鉴地图页): 省级地区计数(按批次 region_id) +
        有坐标的鸟点计数。无坐标鸟点不出现(不虚构位置)。只读查询。

        province/spot 行各带 species=该年该省级地区/鸟点的不同鸟种数
        (n 仍=照片数)——年度回顾省份排行「N 种 · M 张」同源取数。"""
        from .core import regions as _regions
        provs = []
        for r in self.conn.execute(
                "SELECT b.region_id rid, COUNT(DISTINCT v.photo_id) n, "
                "  COUNT(DISTINCT v.eff_code) species "
                "FROM v_records v JOIN photos p ON p.id=v.photo_id "
                "JOIN batches b ON b.id=p.batch_id "
                "WHERE substr(v.taken_at,1,4)=? AND b.region_id IS NOT NULL "
                "GROUP BY b.region_id ORDER BY n DESC", (year,)):
            provs.append({"rid": r["rid"],
                          "name": _regions.region_display(r["rid"]),
                          "n": r["n"], "species": r["species"]})
        spots = [dict(r) for r in self.conn.execute(
            "SELECT sp.id, sp.name, sp.lat, sp.lon, "
            "  COUNT(DISTINCT v.photo_id) n, "
            "  COUNT(DISTINCT v.eff_code) species "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "JOIN spots sp ON sp.id=p.spot_id "
            "WHERE substr(v.taken_at,1,4)=? "
            "  AND sp.lat IS NOT NULL AND sp.lon IS NOT NULL "
            "GROUP BY sp.id ORDER BY n DESC", (year,))]
        return {"provinces": provs, "spots": spots}

    def year_month_stats(self, year: str) -> list[dict]:
        """年度逐月小结(年度回顾「月度节奏」点击详情用, 2026-12-14):
        恒 12 条(1~12月), 每条 ym="YYYY-MM"、photos=当月照片数、
        species=当月鸟种数(与 yearly_report 月度柱同口径)、
        new=生涯首见落在当月的鸟种 code 列表(lifers() 同口径)、
        best=当月最佳照(最多3张): rank=1 主鸟、非拒绝片, 按标记档位
        DESC+美学 DESC 取前若干候选后经 pick_diverse 去重(连拍/同构图
        不重复出现, 每鸟种至多1张), 再取前3。只读查询。"""
        out = [{"ym": f"{year}-{m:02d}", "photos": 0, "species": 0,
                "new": [], "best": []} for m in range(1, 13)]
        for r in self.conn.execute(
                "SELECT substr(taken_at,6,2) m, "
                "  COUNT(DISTINCT photo_id) np, COUNT(DISTINCT eff_code) ns "
                "FROM v_records WHERE substr(taken_at,1,4)=? GROUP BY m",
                (year,)):
            try:
                i = int(r["m"]) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < 12:
                out[i]["photos"] = r["np"]
                out[i]["species"] = r["ns"]
        for li in self.lifers():
            fa = li["first_at"] or ""
            if fa[:4] != year:
                continue
            try:
                i = int(fa[5:7]) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < 12:
                out[i]["new"].append(li["code"])
        for m in range(1, 13):
            rows = self.conn.execute(
                "SELECT v.photo_id, v.eff_code, p.file_hash hash, p.path, "
                "  p.aesthetic, IFNULL(p.rating,0) rating, "
                "  COALESCE(s.cn, s.en, v.eff_code) cn, s.en en, "
                f"  {mark_tier_sql('p')} tier "
                "FROM v_records v JOIN photos p ON p.id=v.photo_id "
                "LEFT JOIN species s ON s.code=v.eff_code "
                "WHERE substr(v.taken_at,1,4)=? AND substr(v.taken_at,6,2)=? "
                "  AND v.rank=1 AND (p.pick IS NULL OR p.pick<>'reject') "
                f"ORDER BY {mark_tier_sql('p')} DESC, p.aesthetic DESC, "
                "v.photo_id LIMIT 8", (year, f"{m:02d}")).fetchall()
            if not rows:
                continue
            # pick_diverse 需要 photo_id/eff_code 两键; 每鸟种1张去连拍,
            # 保持「档位 DESC, 美学 DESC」顺序取前3
            got = self.pick_diverse(rows, per_species=1)[:3]
            out[m - 1]["best"] = [
                {"photo_id": r["photo_id"], "hash": r["hash"] or "",
                 "path": r["path"], "code": r["eff_code"], "cn": r["cn"],
                 "en": r["en"], "rating": r["rating"],
                 "aesthetic": r["aesthetic"]} for r in got]
        return out

    def busiest_day(self, year: str) -> dict | None:
        """该年真正最忙的「一天」(年度回顾总览卡用; yearly_report 里的
        busiest 是最忙的「月」, 口径不同不互替)。同张数并列取日期较早
        的一天。无记录返回 None。只读查询。"""
        r = self.conn.execute(
            "SELECT substr(taken_at,1,10) d, COUNT(DISTINCT photo_id) n "
            "FROM v_records WHERE substr(taken_at,1,4)=? "
            "GROUP BY d ORDER BY n DESC, d ASC LIMIT 1", (year,)).fetchone()
        if not r or not r["n"]:
            return None
        return {"date": r["d"], "n": r["n"]}

    def year_timeline(self, year: str, per_month: int = 3) -> list[dict]:
        """年度时间线(年鉴时间线页): 每月按当月张数取前 N 种, 每种带
        代表照; 月=该月照片数(与月度柱同口径)。只读查询。"""
        month_n = {r["ym"]: r["n"] for r in self.conn.execute(
            "SELECT substr(v.taken_at,1,7) ym, COUNT(DISTINCT v.photo_id) n "
            "FROM v_records v WHERE substr(v.taken_at,1,4)=? GROUP BY ym",
            (year,))}
        rows = self.conn.execute(
            "SELECT substr(v.taken_at,1,7) ym, v.eff_code code, "
            "  COALESCE(s.cn, s.en, v.eff_code) cn, s.en AS en, "
            "  COUNT(DISTINCT v.photo_id) n, MIN(v.taken_at) first "
            "FROM v_records v LEFT JOIN species s ON s.code=v.eff_code "
            "WHERE substr(v.taken_at,1,4)=? "
            "GROUP BY ym, v.eff_code "
            "ORDER BY ym, n DESC, first", (year,)).fetchall()
        bym: dict[str, list] = {}
        for r in rows:
            bym.setdefault(r["ym"], []).append(dict(r))
        out = []
        for ym in sorted(bym):
            items = bym[ym][:per_month]
            for it in items:
                ph = self.conn.execute(
                    "SELECT p.path, p.file_hash h FROM v_records v "
                    "JOIN photos p ON p.id=v.photo_id "
                    "WHERE v.eff_code=? AND substr(v.taken_at,1,7)=? "
                    "  AND (p.pick IS NULL OR p.pick<>'reject') "
                    f"ORDER BY {mark_tier_sql('p')} DESC, "
                    "COALESCE(p.aesthetic,0)*"
                    "COALESCE(v.confidence,0) DESC LIMIT 1",
                    (it["code"], ym)).fetchone()
                it["path"] = ph["path"] if ph else None
                it["hash"] = ph["h"] if ph else ""
            out.append({"ym": ym, "n": month_n.get(ym, 0), "items": items})
        return out

    # ---------- 美学评分 ----------
    def set_aesthetic(self, photo_id: int, score: float):
        self.conn.execute("UPDATE photos SET aesthetic=? WHERE id=?",
                          (score, photo_id))
        # 0.8.7修(外审采纳): 连接是延迟事务模式, 此前不commit=美学worker
        # 线程(独立连接)上挂未提交事务, 无后续提交则退出时回滚丢分
        self._mark_dirty_tx(photo_ids=[photo_id])
        self.conn.commit()

    def pending_aesthetic(self) -> list[dict]:
        """有识别记录但还没打美学分的照片(按id升序, 后台逐张补)。"""
        rows = self.conn.execute(
            "SELECT p.id, p.path FROM photos p "
            "WHERE p.aesthetic IS NULL "
            "  AND p.id IN (SELECT DISTINCT photo_id FROM records) "
            "ORDER BY p.id").fetchall()
        return [dict(r) for r in rows]

    def set_sharpness(self, photo_id: int, score: float):
        """写清晰度分并提交(照 set_aesthetic: worker 线程连接的延迟
        事务不提交会在退出时回滚丢分)。"""
        self.conn.execute("UPDATE photos SET sharpness=? WHERE id=?",
                          (score, photo_id))
        self.conn.commit()

    def pending_sharpness(self, ids: list[int]) -> list[dict]:
        """待算清晰度的照片(过片自动预选用): 传入 id 里 sharpness IS NULL、
        未标原图离线、有 rank=1 识别记录且框可用的(视频/无框跳过)。"""
        out: list[dict] = []
        ids = list(ids)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT p.id, p.path, e.iso AS iso, v.box_json AS box_json "
                "FROM photos p "
                "LEFT JOIN exif e ON e.photo_id=p.id "
                "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                "  AND v.record_id=(SELECT MIN(v2.record_id) FROM v_records v2 "
                "                   WHERE v2.photo_id=p.id AND v2.rank=1) "
                "WHERE p.sharpness IS NULL "
                "  AND (p.missing IS NULL OR p.missing=0) "
                "  AND p.id IN (" + q + ") "
                "ORDER BY p.id", list(chunk)).fetchall()
            out.extend(dict(r) for r in rows)
        return out

    # ---------- 自动评星(D8 新增字段: auto_rating/eye_vis/beak_vis/head_sharpness/crop_aesthetic/auto_reason) ----------
    def _auto_rating_rows_query(self, where: list[str], args: list,
                                with_batch_exists: bool = False
                                ) -> list[dict]:
        """自动评星行查询共用(SELECT/FROM/JOIN/WHERE/ORDER)."""
        extra_join = ""
        extra_col = ""
        if with_batch_exists:
            extra_join = "LEFT JOIN batches b ON b.id=p.batch_id "
            extra_col = ("       CASE WHEN b.id IS NULL THEN 0 ELSE 1 END "
                         "AS batch_exists, ")
        rows = self.conn.execute(
            "SELECT p.id, p.path, p.batch_id, p.rating, p.pick, "
            "       p.group_id, p.auto_rating, p.auto_reason, p.missing, "
            "       p.is_video, p.aesthetic, p.sharpness, p.rec_fail, "
            "       p.eye_vis, p.beak_vis, p.head_sharpness, "
            "       p.crop_aesthetic, "
            "       (SELECT COUNT(*) FROM records rr "
            "        WHERE rr.photo_id=p.id) AS n_records, "
            "       e.iso AS iso, "
            "       COALESCE(e.dt_original, p.added_at) AS taken_at, "
            + extra_col +
            "       v.eff_code AS species_code, v.confidence AS confidence, "
            "       v.box_json AS box_json, "
            "       v.confirmed_code AS confirmed_code "
            "FROM photos p "
            "LEFT JOIN exif e ON e.photo_id=p.id "
            + extra_join +
            "LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            "  AND v.record_id=(SELECT MIN(v2.record_id) FROM v_records v2 "
            "                   WHERE v2.photo_id=p.id AND v2.rank=1) "
            "WHERE " + " AND ".join(where) + " "
            "ORDER BY p.id", args).fetchall()
        return [dict(r) for r in rows]

    def _pending_auto_rating_rows(self, batch_id: int | None = None,
                                  with_batch_exists: bool = False
                                  ) -> list[dict]:
        """待自动评星候选照片(内部共用): auto_rating IS NULL 且非视频。

        带 rank=1 主鸟记录(record_id 最小)的生效鸟种/置信度/框、ISO、连拍组,
        以及四项指标与人工评分/标记列(补算统计只读不写)。
        with_batch_exists=True 时附带 batch_exists(1=batches 表存在该批,
        0=batch_id 为空或批次记录已缺失), 供补算分片时识别无法恢复的批次。
        P1-1: 已明确未评估的低置信照片(指标齐全、物种未确认)不再列入待评候选。
        """
        where = ["p.auto_rating IS NULL", "IFNULL(p.is_video,0)=0",
                 "NOT " + LOW_CONFIDENCE_SETTLED_SQL]
        args: list = []
        if batch_id is not None:
            where.insert(0, "p.batch_id=?")
            args.append(int(batch_id))
        return self._auto_rating_rows_query(
            where, args, with_batch_exists=with_batch_exists)

    def auto_rating_rows_by_ids(self, photo_ids) -> list[dict]:
        """按 id 取自动评星所需行字段(不限 auto_rating 状态; 按 500 分批)。"""
        ids = sorted({int(x) for x in (photo_ids or [])})
        out: list[dict] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            out.extend(self._auto_rating_rows_query(
                [f"p.id IN ({q})"], list(chunk)))
        return out

    def pending_auto_rating(self, batch_id: int) -> list[dict]:
        """导入批内待自动评星的照片(worker 用): auto_rating IS NULL 的行。

        包括新导入尚未评分, 以及此前 detection_failed 的未评分照片(可重试);
        已有 auto_rating 的旧照片不会重算——导入批内定星后快照冻结。
        P1-1: 已明确未评估(low_confidence)且指标齐全、物种未确认的照片不算待评。
        带 rank=1 主鸟记录(record_id 最小)的生效鸟种/置信度/框、ISO、连拍组。
        视频不参与自动评星(与识别/评星口径一致)。
        """
        return self._pending_auto_rating_rows(batch_id=int(batch_id))

    def pending_auto_rating_all(self) -> list[dict]:
        """全库历史照片待自动评星候选: auto_rating IS NULL 且非视频
        (排除已未评估、指标齐全且未确认物种的低置信照片)。

        补算按原有导入批次分片: 每行带 batch_id 与 batch_exists(0=原批次
        缺失/无法恢复, 由调用方单独统计、不擅自归批)。只读查询。
        """
        return self._pending_auto_rating_rows(batch_id=None,
                                              with_batch_exists=True)

    def auto_rating_backfill_summary(self) -> dict:
        """历史建议星补算规模摘要(只读, 入口确认/待办计数共用)。

        返回:
          total          全部待补算候选(auto_rating IS NULL 且非视频;
                         已未评估的低置信除外——指标齐全时不再重复补算)
          restorable     有有效导入批次、可按原批分片补算的数量
          batch_missing  原批次缺失/为空/批次记录不存在, 无法归批补算的数量
          batches        可补算批次个数(distinct batch_id)
          metrics_ready  四项指标齐全有效、可直接复用不重跑模型的数量
          needs_metrics  其余需补算指标/重试的数量
          manual_rated   候选中有现存人工评分的数量(补算绝不覆盖)
        """
        from .core.auto_rating import metrics_complete
        rows = self._pending_auto_rating_rows(with_batch_exists=True)
        total = len(rows)
        batch_missing = 0
        batches: set[int] = set()
        ready = 0
        manual = 0
        for r in rows:
            if not r.get("batch_exists") or r.get("batch_id") is None:
                batch_missing += 1
                continue
            batches.add(int(r["batch_id"]))
            if metrics_complete(r["eye_vis"], r["beak_vis"],
                                r["head_sharpness"], r["crop_aesthetic"]):
                ready += 1
            if int(r["rating"] or 0) != 0:
                manual += 1
        restorable = total - batch_missing
        return {
            "total": total,
            "restorable": restorable,
            "batch_missing": batch_missing,
            "batches": len(batches),
            "metrics_ready": ready,
            "needs_metrics": restorable - ready,
            "manual_rated": manual,
        }

    def auto_rating_backfill_pending_count(self) -> int:
        """首页待办用: 可补算(有有效原导入批次)的历史照片数。"""
        r = self.conn.execute(
            "SELECT COUNT(*) AS c FROM photos p "
            "LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            "  AND v.record_id=(SELECT MIN(v2.record_id) FROM v_records v2 "
            "                   WHERE v2.photo_id=p.id AND v2.rank=1) "
            "WHERE p.auto_rating IS NULL AND IFNULL(p.is_video,0)=0 "
            "  AND p.batch_id IS NOT NULL "
            "  AND EXISTS (SELECT 1 FROM batches b WHERE b.id=p.batch_id) "
            "  AND NOT " + LOW_CONFIDENCE_SETTLED_SQL).fetchone()
        return int(r["c"] or 0) if r else 0

    # 补算进度/断点(仅 settings 键值, 不新增表/字段)。记录仅辅助恢复与展示;
    # 是否已处理/指标是否有效始终以 photos 表 DB 状态为准。
    AUTO_RATING_BACKFILL_STATE_KEY = "auto_rating_backfill_state"

    def get_auto_rating_backfill_state(self) -> dict:
        raw = self.get_setting(self.AUTO_RATING_BACKFILL_STATE_KEY, "")
        if not raw:
            return {}
        try:
            obj = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return obj if isinstance(obj, dict) else {}

    def set_auto_rating_backfill_state(self, state: dict):
        self.set_setting(
            self.AUTO_RATING_BACKFILL_STATE_KEY,
            json.dumps(state or {}, ensure_ascii=False, sort_keys=True))

    def set_auto_rating_result(self, photo_id: int, *, eye_vis=None,
                               beak_vis=None, head_sharpness=None,
                               crop_aesthetic=None, auto_rating=None,
                               auto_reason=None, commit: bool = True):
        """写单张自动评星结果(只写 D8 新增列, 绝不碰 rating/aesthetic/sharpness)。

        commit=False 供批内原子收尾: 多条结果同一事务提交, 避免半批落盘。
        """
        self.conn.execute(
            "UPDATE photos SET eye_vis=?, beak_vis=?, head_sharpness=?, "
            "crop_aesthetic=?, auto_rating=?, auto_reason=? WHERE id=?",
            (eye_vis, beak_vis, head_sharpness, crop_aesthetic,
             auto_rating, auto_reason, int(photo_id)))
        if commit:
            self.conn.commit()

    def set_auto_rating_metrics(self, photo_id: int, *, eye_vis=None,
                                beak_vis=None, head_sharpness=None,
                                crop_aesthetic=None, commit: bool = True):
        """只写四项指标列(照片级断点: 已算指标先落库, 不写 auto_rating/
        auto_reason, 绝不碰 rating/pick/aesthetic/sharpness)。"""
        self.conn.execute(
            "UPDATE photos SET eye_vis=?, beak_vis=?, head_sharpness=?, "
            "crop_aesthetic=? WHERE id=?",
            (eye_vis, beak_vis, head_sharpness, crop_aesthetic,
             int(photo_id)))
        if commit:
            self.conn.commit()

    # ---------- 建议星/选择集重评(模块二) ----------
    def _rank1_species_map(self, photo_ids) -> dict[int, dict]:
        """photo_id → {group_id, species_code}(rank=1 生效鸟种取 record_id 最小
        的一条, 与 pending_auto_rating 口径一致)。分批 500 避免 SQLite 变量上限。"""
        out: dict[int, dict] = {}
        ids = [int(x) for x in photo_ids]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT p.id, p.group_id, v.eff_code AS species_code "
                "FROM photos p "
                "LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                "  AND v.record_id=(SELECT MIN(v2.record_id) FROM v_records v2 "
                "                   WHERE v2.photo_id=p.id AND v2.rank=1) "
                f"WHERE p.id IN ({q})", chunk).fetchall()
            for r in rows:
                out[int(r["id"])] = {
                    "group_id": r["group_id"],
                    "species_code": r["species_code"]}
        return out

    def auto_rating_closure(self, photo_ids) -> dict:
        """选择集重评的完整关联闭包(以物种池 + 连拍组为关系边, BFS 到收敛)。

        - 物种池: rank=1 生效鸟种(eff_code)相同的全部照片;
        - 连拍组: photos.group_id 相同(非空)的全部照片;
        - 从选择集出发持续扩展直到没有新的照片/池/组, 不只停在第一层。
        返回 {"photo_ids": [...], "species": [...], "groups": [...]}(均排序)。
        """
        starts: list[int] = []
        seen_in: set[int] = set()
        for raw in photo_ids or []:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                continue
            if pid not in seen_in:
                seen_in.add(pid)
                starts.append(pid)
        if not starts:
            return {"photo_ids": [], "species": [], "groups": []}
        info = self._rank1_species_map(starts)
        visited = set(info)
        frontier = set(info)
        species_seen: set[str] = set()
        groups_seen: set = set()
        while frontier:
            finfo = self._rank1_species_map(frontier)
            new_species = {
                d["species_code"] for d in finfo.values()
                if d.get("species_code")} - species_seen
            new_groups = {
                d["group_id"] for d in finfo.values()
                if d.get("group_id") not in (None, "")} - groups_seen
            species_seen |= new_species
            groups_seen |= new_groups
            candidates: set[int] = set()
            if new_species:
                codes = list(new_species)
                for i in range(0, len(codes), 500):
                    ch = codes[i:i + 500]
                    q = ",".join("?" * len(ch))
                    rows = self.conn.execute(
                        "SELECT DISTINCT v.photo_id FROM v_records v "
                        "WHERE v.rank=1 AND v.eff_code IN (" + q + ") "
                        "  AND v.record_id=(SELECT MIN(v2.record_id) "
                        "      FROM v_records v2 WHERE v2.photo_id=v.photo_id "
                        "      AND v2.rank=1)", ch).fetchall()
                    candidates |= {int(r["photo_id"]) for r in rows}
            if new_groups:
                gids = list(new_groups)
                for i in range(0, len(gids), 500):
                    ch = gids[i:i + 500]
                    q = ",".join("?" * len(ch))
                    rows = self.conn.execute(
                        f"SELECT id FROM photos WHERE group_id IN ({q})",
                        ch).fetchall()
                    candidates |= {int(r["id"]) for r in rows}
            nxt = candidates - visited
            visited |= nxt
            frontier = nxt
        return {"photo_ids": sorted(visited),
                "species": sorted(species_seen),
                "groups": sorted(groups_seen, key=lambda g: str(g))}

    def rerate_auto_rating(self, photo_ids, *, dry_run: bool = False) -> dict:
        """选择集重评: 对完整关联闭包内全部照片按已存指标重算建议星。

        只用 photos 已存的 head_sharpness/crop_aesthetic/eye_vis/beak_vis/
        group_id 与 rank=1 生效鸟种/置信度调用 assign_ratings 全池重算,
        只写 auto_rating/auto_reason(绝不写 rating/pick, 也不改指标列)。
        · 已人工确认物种(confirmed_code 非空)的低置信不再因置信度判未评估,
          与同池照片一起参与分配; 未确认低置信保持 NULL/low_confidence;
        · 无可靠物种(无 rank=1 eff_code): 不参与配额星级分配, 保持原状/NULL;
        · 缺指标(上述任一指标为空/非法): 保持原状/NULL, 不硬造;
        · 视频不参与(与导入自动评星口径一致)。
        返回 closure 三键 + closure_total(闭包总数)/processed(参与重算张数)/
        updated(改写张数; dry_run 时为预计改写数)/skipped(未参与重算张数)/
        skipped_reasons(按原因细分: video/no_species/missing_metrics)。
        dry_run=True 只计算不写库(确认框展示参与/跳过/预计改写数用)。
        """
        import math
        from .core.auto_rating import (PhotoMetricsV2, STATE_VISIBLE,
                                       assign_ratings)
        closure = self.auto_rating_closure(photo_ids)
        cids = closure["photo_ids"]
        skipped_reasons = {"video": 0, "no_species": 0, "missing_metrics": 0}

        def _skip(reason: str):
            out["skipped"] += 1
            skipped_reasons[reason] += 1

        out = {"photo_ids": cids, "species": closure["species"],
               "groups": closure["groups"], "closure_total": len(cids),
               "processed": 0, "updated": 0, "skipped": 0,
               "skipped_reasons": skipped_reasons, "dry_run": bool(dry_run)}
        if not cids:
            return out
        rows: list[dict] = []
        for i in range(0, len(cids), 500):
            chunk = cids[i:i + 500]
            q = ",".join("?" * len(chunk))
            got = self.conn.execute(
                "SELECT p.id, p.path, p.group_id, p.is_video, "
                "  p.eye_vis, p.beak_vis, p.head_sharpness, p.crop_aesthetic, "
                "  p.auto_rating, p.auto_reason, "
                "  v.eff_code AS species_code, v.confidence AS confidence, "
                "  v.confirmed_code AS confirmed_code "
                "FROM photos p "
                "LEFT JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                "  AND v.record_id=(SELECT MIN(v2.record_id) FROM v_records v2 "
                "                   WHERE v2.photo_id=p.id AND v2.rank=1) "
                f"WHERE p.id IN ({q}) ORDER BY p.id", chunk).fetchall()
            rows.extend(dict(r) for r in got)
        metrics_list = []
        row_map: dict[int, dict] = {}
        for r in rows:
            pid = int(r["id"])
            if int(r.get("is_video") or 0):
                _skip("video")
                continue
            sp = r.get("species_code")
            if not sp:
                # 未确认物种(无 rank=1 生效鸟种): 不参与配额分配, 保持 NULL
                _skip("no_species")
                continue
            vals = (r.get("head_sharpness"), r.get("crop_aesthetic"),
                    r.get("eye_vis"), r.get("beak_vis"))
            if any(v is None for v in vals):
                # 缺指标: 保持原状/NULL, 不硬造
                _skip("missing_metrics")
                continue
            conf = r.get("confidence")
            try:
                conf_f = float(conf) if conf is not None else 0.0
                hs = float(r["head_sharpness"])
                ca = float(r["crop_aesthetic"])
                ev = float(r["eye_vis"])
                bv = float(r["beak_vis"])
            except (TypeError, ValueError):
                _skip("missing_metrics")
                continue
            if not all(math.isfinite(x) for x in (conf_f, hs, ca, ev, bv)):
                _skip("missing_metrics")
                continue
            path = str(r.get("path") or "").replace("\\", "/")
            metrics_list.append(PhotoMetricsV2(
                key=pid, filename=path.rsplit("/", 1)[-1] if path else "",
                detected=True, confidence=conf_f,
                norm_sharpness=hs, topiq=ca, best_eye=ev, beak_vis=bv,
                burst_id=(r.get("group_id") or None), species=sp,
                detection_ok=True, keypoint_state=STATE_VISIBLE,
                species_confirmed=bool(r.get("confirmed_code"))))
            row_map[pid] = r
        assignment = assign_ratings(metrics_list) if metrics_list else {}
        out["processed"] = len(assignment)
        changed = 0
        for pid, res in assignment.items():
            r = row_map.get(pid)
            if r is None:
                continue
            new_ar = int(res.rating) if res.rating is not None else None
            new_reason = res.reason_key or None
            if (r.get("auto_rating") == new_ar
                    and r.get("auto_reason") == new_reason):
                continue
            changed += 1
            if not dry_run:
                self.conn.execute(
                    "UPDATE photos SET auto_rating=?, auto_reason=? WHERE id=?",
                    (new_ar, new_reason, int(pid)))
        if changed and not dry_run:
            self.conn.commit()
        out["updated"] = changed
        return out

    def auto_rating_state(self, photo_id: int) -> dict | None:
        """读单张当前建议星/人工星状态(采纳时再校验用, 以库内当前值为准)。"""
        r = self.conn.execute(
            "SELECT id, auto_rating, auto_reason, rating FROM photos "
            "WHERE id=?", (int(photo_id),)).fetchone()
        return dict(r) if r else None

    def adoptable_auto_rating_count(self) -> int:
        """全局可采纳建议星的照片数(按 photo 去重; 与筛选/采纳同一权威谓词)。"""
        r = self.conn.execute(
            "SELECT COUNT(DISTINCT id) FROM photos WHERE "
            + ADOPTABLE_AUTO_RATING_SQL).fetchone()
        return int(r[0] or 0) if r else 0

    def adoptable_auto_rating_ids(self, photo_ids=None, batch_id=None) -> list[int]:
        """可一键采纳建议星的照片 id: auto_rating 1–3 且尚无人工星(rating 0/NULL)。

        -1(无鸟)/0(淘汰)/NULL(未评分) 不在内; 已有人工星的不覆盖。
        """
        conds = [ADOPTABLE_AUTO_RATING_SQL]
        args: list = []
        if photo_ids is not None:
            if isinstance(photo_ids, (int, str)):
                photo_ids = [photo_ids]
            ids = [int(i) for i in photo_ids]
            if not ids:
                return []
            conds.append("id IN (%s)" % ",".join("?" * len(ids)))
            args.extend(ids)
        if batch_id is not None:
            conds.append("batch_id=?")
            args.append(int(batch_id))
        rows = self.conn.execute(
            "SELECT id FROM photos WHERE " + " AND ".join(conds) +
            " ORDER BY id", args).fetchall()
        return [int(r["id"]) for r in rows]

    def adopt_auto_rating(self, photo_ids=None, batch_id=None) -> int:
        """一键采纳建议星: auto_rating 1–3 → 写 rating(人工星列); -1/0 不写。

        只填尚无人工星(rating 0/NULL)的照片, 不覆盖已有人工星; auto_rating
        保持原值便于复查。与 set_rating 一样标 Sidecar dirty(随标注走)。
        """
        ids = self.adoptable_auto_rating_ids(photo_ids=photo_ids,
                                             batch_id=batch_id)
        if not ids:
            return 0
        q = ",".join("?" * len(ids))
        # 更新语句内再校验一次采纳条件(操作时再校验: 不依赖列表加载时快照,
        # 防其它窗口/实例在选中与写入之间改了 rating 后被覆盖)
        cur = self.conn.execute(
            f"UPDATE photos SET rating=auto_rating WHERE id IN ({q}) "
            f"AND {ADOPTABLE_AUTO_RATING_SQL}", ids)
        self._mark_dirty_tx(photo_ids=ids)
        if not getattr(self, "_hold_commit", False):
            self.conn.commit()
        return int(cur.rowcount or 0)

    def cull_candidates(self, ids: list[int]) -> list[dict]:
        """过片自动预选的行数据(只查传入 id, 分批 500): 基本列 + rank=1
        识别记录的鸟种/把握/框(rank=1 历史脏数据多行时取 record_id 最小
        的一条)。is_video/missing 由调用方过滤(这里一并查出便于判断)。"""
        out: list[dict] = []
        ids = list(ids)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT p.id, p.path, p.rating, p.pick, p.is_video, "
                "       p.missing, p.rec_fail, p.aesthetic, p.sharpness, "
                "       p.phash, "
                "       COALESCE(e.dt_original, p.added_at) AS taken_at, "
                "       e.dt_original AS dt_original, "
                "       e.iso AS iso, "
                "       v.eff_code AS species_code, "
                "       v.confidence AS confidence, "
                "       v.box_json AS box_json "
                "FROM photos p "
                "LEFT JOIN exif e ON e.photo_id=p.id "
                "LEFT JOIN (SELECT photo_id, MIN(record_id) rid "
                "           FROM v_records WHERE rank=1 "
                "           AND photo_id IN (" + q + ") "
                "           GROUP BY photo_id) m ON m.photo_id=p.id "
                "LEFT JOIN v_records v ON v.record_id=m.rid "
                "WHERE p.id IN (" + q + ") ORDER BY p.id",
                list(chunk) + list(chunk)).fetchall()
            out.extend(dict(r) for r in rows)
        return out

    @staticmethod
    def _clone_dup_result(result: dict) -> dict:
        """查重结果深复制(缓存返回给调用方后不被外部修改影响)。"""
        out = {
            "exact": [list(g) for g in (result.get("exact") or [])],
            "similar": [list(g) for g in (result.get("similar") or [])],
            "scanned": int(result.get("scanned") or 0),
        }
        sc = result.get("scope")
        if isinstance(sc, dict):
            sc2 = dict(sc)
            if "op_ids" in sc2:
                sc2["op_ids"] = list(sc2.get("op_ids") or [])
            if "missing_ids" in sc2:
                sc2["missing_ids"] = list(sc2.get("missing_ids") or [])
            out["scope"] = sc2
        return out

    @staticmethod
    def _dup_similar_groups(buckets: dict, exact_hashes: set,
                            threshold: int, op_set: set | None,
                            report=None, check_cancel=None) -> list[list[int]]:
        """similar 层: 仅在 ts[:7] 同月桶内两两比较(兑现 O(Σ月内²));
        同月比较规则与旧全量双循环完全一致(同 file_hash 族已进 exact
        层的对跳过 / phash 相同跳过 / 汉距≤阈值合并 / 并查集取最小 id)。
        op_set 非 None 时只返回至少含一张操作范围照片的组(判断上下文
        仍用整桶, 组保留全部成员)。返回组按首 id 排序(与旧实现一致)。"""
        total_pairs = sum(len(v) * (len(v) - 1) // 2
                          for v in buckets.values())
        if report is not None:
            try:
                report(0, max(total_pairs, 1), "similar")
            except Exception:
                pass
        parent: dict[int, int] = {}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)

        done = 0
        last_report = 0
        for bucket_items in buckets.values():
            nb = len(bucket_items)
            if nb < 2:
                continue
            parsed = []
            for pid, ph, fh in bucket_items:
                try:
                    hv = int(ph, 16)
                except (TypeError, ValueError):
                    hv = None
                parsed.append((pid, hv, fh))
            for i in range(nb - 1):
                if check_cancel is not None and (i & 7) == 0:
                    check_cancel()
                id1, hv1, h1 = parsed[i]
                parent.setdefault(id1, id1)
                for j in range(i + 1, nb):
                    done += 1
                    if check_cancel is not None and (done & 0x3FFF) == 0:
                        check_cancel()
                    id2, hv2, h2 = parsed[j]
                    if h1 == h2:
                        continue
                    if h1 in exact_hashes and h2 in exact_hashes:
                        continue   # 同hash族已进exact层
                    parent.setdefault(id2, id2)
                    if hv1 is None or hv2 is None:
                        continue
                    if (hv1 ^ hv2).bit_count() <= threshold:
                        union(id1, id2)
                    if report is not None and done - last_report >= 4096:
                        last_report = done
                        try:
                            report(done, max(total_pairs, 1), "similar")
                        except Exception:
                            pass
        if report is not None and total_pairs:
            try:
                report(max(done, total_pairs), max(total_pairs, 1), "similar")
            except Exception:
                pass
        groups: dict[int, list[int]] = {}
        for pid in parent:
            groups.setdefault(find(pid), []).append(pid)
        out = []
        for g in groups.values():
            if len(g) < 2:
                continue
            if op_set is not None and not any(p in op_set for p in g):
                continue
            out.append(sorted(g))
        out.sort(key=lambda g: g[0])
        return out

    def find_duplicates(self, similar_threshold: int = 8,
                        date_from: str | None = None,
                        date_to: str | None = None,
                        progress=None, cancel=None) -> dict:
        """视觉查重(1.0冲刺③, 六专题专题4结论=两层+人工确认, 不做第三层):
        · exact = 同 file_hash 组(全库跨月, 完全相同文件, 含重复导入);
        · similar = 同月内 dHash 汉距≤threshold 且 hash 不同的照片对
          (不同裁切/重新导出的同画面)。只做候选, 移除必须人工确认。
        月内按 ts[:7] 分桶两两比对 O(Σ月内²), 跨月不比较。

        可选日期范围(YYYY-MM-DD, 两端均包含; 依据现有拍摄时间字段
        COALESCE(e.dt_original, p.added_at), 不新增/不改用导入时间,
        不擅自做时区转换):
        · 操作范围 op_ids = 拍摄日期落在范围内的照片; 无拍摄时间(EXIF
          dt_original 空, 不用导入时间 added_at 顶替)的照片不纳入操作范围,
          数量/ID 放 scope.missing_time/missing_ids;
        · 判断上下文 = exact 保持全局跨月; similar 仍只同月, 但用操作范围
          所在月份的完整上下文(含日期范围外同月照片);
        · 返回组包含上下文成员(供比较/推荐), 但只有 op_ids 可被修改;
          只返回与操作范围有交集的组(范围外组不出现);
        · 返回额外含 "scope": {enabled, date_from, date_to, op_ids,
          op_count, missing_time, missing_ids, context_count}。

        progress(done, total, stage) 可选进度回调; cancel 可为返回 bool 的
        callable 或带 is_set() 的对象, 置位后抛 DuplicateScanCancelled。
        同库同数据/范围/阈值命中 Library 内存缓存; 缺失 phash 的懒计算在
        调用线程内完成并批量落库(界面调用方须放到后台线程)。"""
        date_from = (date_from or "").strip() or None
        date_to = (date_to or "").strip() or None
        range_on = bool(date_from or date_to)
        th = int(similar_threshold)
        cancel_event = cancel

        def _is_cancelled() -> bool:
            if cancel_event is None:
                return False
            try:
                fn = getattr(cancel_event, "is_set", None)
                if callable(fn):
                    return bool(fn())
                return bool(cancel_event())
            except Exception:
                return False

        def _check_cancel():
            if _is_cancelled():
                raise DuplicateScanCancelled()

        def _report(done, total, stage=""):
            if progress is None:
                return
            try:
                progress(int(done), int(total), stage)
            except TypeError:
                try:
                    progress(int(done), int(total))
                except Exception:
                    pass
            except Exception:
                pass

        _check_cancel()
        rows = self.conn.execute(
            "SELECT p.id, p.path, p.phash, "
            "COALESCE(e.dt_original, p.added_at) AS ts, p.file_hash, "
            "e.dt_original AS dt_orig "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "ORDER BY ts").fetchall()
        n = len(rows)
        sig = tuple((int(r["id"]), r["file_hash"] or "",
                     r["phash"] or "", r["ts"] or "",
                     r["dt_orig"] or "") for r in rows)
        rkey = (date_from or "", date_to or "")
        lock = getattr(self, "_dup_cache_lock", None)
        cache = getattr(self, "_dup_cache", None)
        if lock is None or cache is None:
            import threading
            lock = self._dup_cache_lock = threading.Lock()
            cache = self._dup_cache = {}
        with lock:
            entry = cache.get(rkey)
            if entry is not None and entry.get("sig") == sig:
                cached = (entry.get("results") or {}).get(th)
                if cached is not None:
                    _report(1, 1, "cached")
                    _check_cancel()
                    return self._clone_dup_result(cached)
            else:
                entry = None

        if entry is not None:
            # 同数据同日期范围、换阈值: 复用已算好的 phash/分桶/精确组
            base = entry["base"]
        else:
            _report(0, max(n, 1), "load")
            meta = []      # [id, path, file_hash, ts, phash(回填), dt_orig]
            op_ids: list[int] = []
            missing_ids: list[int] = []
            for r in rows:
                pid = int(r["id"])
                ts = r["ts"] or ""
                fh = r["file_hash"] or ""
                dt_orig = r["dt_orig"] or ""
                meta.append([pid, r["path"] or "", fh, ts, r["phash"] or "",
                             dt_orig])
                if range_on:
                    # 无拍摄时间(EXIF dt_original 空)不拿导入时间 added_at
                    # 顶替: 不入日期范围操作集, 单独计数提示。
                    if not dt_orig.strip() or not ts.strip():
                        missing_ids.append(pid)
                        continue
                    d = ts[:10]
                    if date_from and d < date_from:
                        continue
                    if date_to and d > date_to:
                        continue
                    op_ids.append(pid)
                else:
                    op_ids.append(pid)
            op_set = set(op_ids)
            _check_cancel()
            # 完全相同组: 保持旧查询顺序(GROUP BY file_hash + ids ORDER BY id)
            ex_rows = self.conn.execute(
                "SELECT file_hash FROM photos GROUP BY file_hash "
                "HAVING COUNT(*)>1").fetchall()
            exact_hashes = {r["file_hash"] for r in ex_rows}
            exact = []
            for r in ex_rows:
                ids = [int(x["id"]) for x in self.conn.execute(
                    "SELECT id FROM photos WHERE file_hash=? ORDER BY id",
                    (r["file_hash"],))]
                if range_on and not any(i in op_set for i in ids):
                    continue
                exact.append(ids)
            # 判断上下文: similar 只算操作范围所在月份(含范围外同月照片);
            # 未指定日期范围时就是全库所有月份(含 "" 桶, 与旧行为一致)。
            if range_on:
                months = {m[3][:7] for m in meta if m[0] in op_set}
                # 上下文只取有拍摄时间且同月的照片(无拍摄时间照片不用
                # 导入时间 added_at 顶替 month 归属)
                rel_idx = [i for i, m in enumerate(meta)
                           if m[5].strip() and m[3][:7] in months]
            else:
                rel_idx = list(range(len(meta)))
            # 懒算缺失 phash(有缩略图才可得; 拿不到的跳过不计), 批量提交
            pending_commit = 0
            for k, idx in enumerate(rel_idx):
                _check_cancel()
                m = meta[idx]
                if not m[4]:
                    val = self._phash_for_photo_row(
                        m[0], m[1], m[2], commit=False)
                    if val:
                        m[4] = val
                        pending_commit += 1
                        if pending_commit >= 50:
                            self.conn.commit()
                            pending_commit = 0
                if k and (k % 200) == 0:
                    _report(k, max(len(rel_idx), 1), "phash")
            if pending_commit:
                self.conn.commit()
            # phash 算完后更新签名(与下次查询读到的库内容一致 → 可命中缓存)
            sig = tuple((m[0], m[2], m[4], m[3], m[5]) for m in meta)
            buckets: dict[str, list] = {}
            for idx in rel_idx:
                m = meta[idx]
                if m[4]:
                    buckets.setdefault(m[3][:7], []).append(
                        (m[0], m[4], m[2]))
            scope = {
                "enabled": range_on,
                "date_from": date_from or "",
                "date_to": date_to or "",
                "op_ids": sorted(op_ids),
                "op_count": len(op_ids),
                "missing_time": len(missing_ids),
                "missing_ids": sorted(missing_ids),
                "context_count": n - len(op_ids),
            }
            base = {
                "sig": sig,
                "scanned": n,
                "exact": exact,
                "exact_hashes": exact_hashes,
                "buckets": buckets,
                "scope": scope,
                "op_set": op_set,
            }
        similar = self._dup_similar_groups(
            base["buckets"], base["exact_hashes"], th,
            base["op_set"] if range_on else None,
            report=_report, check_cancel=_check_cancel)
        sc = dict(base["scope"])
        sc["op_ids"] = list(sc.get("op_ids") or [])
        sc["missing_ids"] = list(sc.get("missing_ids") or [])
        result = {"exact": [list(g) for g in base["exact"]],
                  "similar": similar, "scanned": base["scanned"],
                  "scope": sc}
        with lock:
            if entry is not None and entry.get("sig") == sig:
                entry.setdefault("results", {})[th] = result
                cache[rkey] = entry
            else:
                cache[rkey] = {"sig": sig, "base": base,
                               "results": {th: result}}
            while len(cache) > 8:
                old_key = next(iter(cache))
                if old_key == rkey:
                    break
                cache.pop(old_key, None)
        return self._clone_dup_result(result)

    def site_rep_fallback_candidates(self, codes) -> dict[str, list[dict]]:
        """离线代表照回退候选(仅当前公开资格范围, 不含 pending/低星/reject).

        在当前展示鸟种的 records 关系上评估 site_public_eligible(照片 ×
        该鸟种自己的记录): 多鸟照片只看当前鸟种记录, 不被其它鸟种记录
        污染; 也不把候选扩展到其它鸟种. 返回 {code: [候选行...]} 按标记
        档位/质量序降序去重, 每行带谓词所需字段供静态站复核. 供静态站
        构建时代表照离线回退使用.
        """
        codes = sorted({str(c) for c in (codes or []) if c})
        out: dict[str, list[dict]] = {c: [] for c in codes}
        if not codes:
            return out
        seen: dict[str, dict[str, dict]] = {c: {} for c in codes}
        for i in range(0, len(codes), 500):
            chunk = codes[i:i + 500]
            qm = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT v.eff_code code, p.file_hash h, p.rating r, "
                "  p.pick pk, p.aesthetic ae, v.confidence cf, "
                "  v.confirmed_code, v.reviewed, v.source, "
                "  IFNULL(p.is_video,0) is_video "
                "FROM photos p "
                "JOIN v_records v ON v.photo_id=p.id "
                f"WHERE v.eff_code IN ({qm}) AND p.file_hash IS NOT NULL "
                f"  AND {site_public_eligible_sql('p', 'v')} "
                "ORDER BY p.id", chunk).fetchall()
            for r in rows:
                code, h = r["code"], r["h"]
                if not site_public_eligible(
                        r["pk"], r["r"], r["is_video"],
                        confidence=r["cf"],
                        confirmed_code=r["confirmed_code"],
                        reviewed=r["reviewed"], source=r["source"],
                        species_code=code, current_code=code):
                    continue
                key = (mark_tier(r["r"], r["pk"]),
                       (r["ae"] if r["ae"] is not None else -1.0)
                       * (r["cf"] if r["cf"] is not None else 1.0))
                prev = seen[code].get(h)
                if prev is None or key > prev["_sort"]:
                    seen[code][h] = {
                        "_sort": key, "h": h, "pick": r["pk"],
                        "rating": r["r"] or 0, "is_video": r["is_video"],
                        "confidence": r["cf"],
                        "confirmed_code": r["confirmed_code"],
                        "reviewed": r["reviewed"], "source": r["source"],
                        "species_code": code}
        for c in codes:
            out[c] = [
                {k: v for k, v in row.items() if k != "_sort"}
                for _h, row in sorted(
                    seen[c].items(),
                    key=lambda kv: (-kv[1]["_sort"][0],
                                    -kv[1]["_sort"][1], kv[0]))]
        return out

    def site_data(self, max_species_per_page: int = 100000, *,
                  featured_limit: int = SITE_FEATURED_LIMIT,
                  featured_per_species: int = SITE_FEATURED_PER_SPECIES) -> dict:
        """静态图库站数据(静态站v2):
        按鸟种聚合+时间轴(年月日)+地区+标签/作品集+年度+关于+灯箱索引。
        口径: 公开照片=site_public_eligible(照片×对应鸟种记录: 非视频、
        pick 空/keep、非1-2★低星; 记录保留原置信门并排除待复核); 只有
        低置信记录/无公开照片的鸟种也进图鉴(species), 公开照片字段 count=0,
        代表照按 site_representative_eligible / D5 准入规则另选(best, 仅用于
        图鉴卡片与生涯清单缩略图; 不进 featured/首页精华墙), 无合格照则
        best="" 用占位图。低置信独占种仍计 meta.excluded_species = 只有
        低置信/待复核记录而不上站的鸟种数。
        收口与长远 WP-M M4: 站点只同步精华——待定(pick='pending')与
        低星(rating 1★/2★)照片不进公开照片, 没评星没标记的照常上站; 上站
        照片每张都出1920大图。
        featured=精选作品(收口与长远 WP-M M3 + 2026-12-19 第4项多样性):
        站点口径内星级4+或保留的照片, 先按质量序(-mark_tier,-score), 再走
        pick_diverse() 做每鸟种限量(featured_per_species 默认 2) + group_id
        连拍去重 + dHash 相似构图去重 + 候选不足补位; 不足 featured_limit
        时从剩余候选按原质量序补位; 绝不为均衡降档。
        隐私: 只出省市(region); 鸟点名/坐标/本地路径/原图/pick_note/
        EXIF artist 绝不进数据(查询不SELECT这些列)。"""
        from .core import regions as _regions
        # ---- 上站照片元数据(一条大查询; 隐私列不SELECT) ----
        pm: dict[str, dict] = {}                 # h -> 内部元数据
        code_photos: dict[str, list[str]] = {}   # code -> [h](按photo id序)
        for r in self.conn.execute(
                "SELECT p.id pid, p.file_hash h, p.width w, p.height ht, "
                "  p.rating r, p.pick pk, p.aesthetic ae, v.confidence cf, "
                "  p.group_id gid, "
                "  v.eff_code code, COALESCE(s.cn, s.en, v.eff_code) cn, "
                "  s.en en, b.region_id rid, "
                "  substr(COALESCE(e.dt_original, p.added_at),1,10) d, "
                "  e.make mk, e.model md, e.lens ln, e.fnum f, "
                "  e.exposure tv, e.iso iso, e.focal_len fl "
                "FROM photos p "
                "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                "LEFT JOIN species s ON s.code=v.eff_code "
                "LEFT JOIN batches b ON b.id=p.batch_id "
                "LEFT JOIN exif e ON e.photo_id=p.id "
                f"WHERE {site_public_eligible_sql('p', 'v')} "
                "AND p.file_hash IS NOT NULL "
                "ORDER BY p.id").fetchall():
            h = r["h"]
            if h in pm:                # 同hash理论唯一, 防御重复
                continue
            from .core.camera_aliases import alias_of
            body = _site_body_name(r["mk"], r["md"])
            lens = (alias_of(r["ln"]) or None) if (r["ln"] or "").strip() else None
            ex = None
            if any(x is not None for x in
                   (body, lens, r["f"], r["fl"], r["iso"], r["tv"])):
                ex = {"body": body, "lens": lens, "f": r["f"],
                      "fl": r["fl"], "iso": r["iso"], "t": r["tv"]}
            pm[h] = {"h": h, "d": r["d"] or "", "r": r["r"] or 0,
                     "k": 1 if r["pk"] == "keep" else 0,
                     "w": r["w"], "ht": r["ht"], "ex": ex,
                     "_score": ((r["ae"] if r["ae"] is not None else -1.0)
                                * (r["cf"] or 1.0)),
                     "_tier": mark_tier(r["r"], r["pk"]),
                     "_ae": r["ae"], "_rid": r["rid"],
                     "_gid": r["gid"] or "",
                     "_pid": int(r["pid"]),
                     "_code": r["code"], "_cn": r["cn"] or "",
                     "_en": r["en"] or ""}
            code_photos.setdefault(r["code"], []).append(h)

        def _export(h: str) -> dict:
            """species[].photos 元素(规格§二: {h,d,r,k,w,ht,ex})。"""
            m = pm[h]
            return {"h": h, "d": m["d"], "r": m["r"], "k": m["k"],
                    "w": m["w"], "ht": m["ht"], "ex": m["ex"]}

        def _burst_order(seq: list, h_of, drop: bool) -> list:
            """同一连拍组(非空group_id)只留排序最前一员(2026-12-14用户:
            连拍全给了五星, 各种墙里一串几乎一样的帧)。
            drop=True: 姊妹帧直接丢弃——只用于截断墙的候选表, 被跳过的
            照片仍可从鸟种页照片墙看到, 统计数(n)不变;
            drop=False: 姊妹帧挪到列表末尾垫后——用于全量清单(鸟种墙/
            标签), 每张仍可达、长度不变。seq 已是排好的展示序。"""
            front: list = []
            tail: list = []
            seen: set[str] = set()
            for x in seq:
                g = pm[h_of(x)]["_gid"]
                if g and g in seen:
                    if not drop:
                        tail.append(x)
                    continue
                if g:
                    seen.add(g)
                front.append(x)
            return front + tail

        # ---- 鸟种分类字典(一条查询, 避免逐种小查询) ----
        sp_info: dict[str, dict] = {r["code"]: dict(r) for r in
                                    self.conn.execute(
                                        "SELECT code, cn, en, sci, order_cn, "
                                        "family_cn, iucn, cn_pinyin, "
                                        "cn_initials FROM species").fetchall()}
        # ---- 稀有度(地区相对; try包住: geo_prior缺失不阻断建站) ----
        rid_set = (self.get_setting("default_region") or "GLOBAL").strip()
        rarity_hint = None
        if rid_set and rid_set != "GLOBAL":
            try:
                from .core import prior_hint
                rarity_hint = prior_hint.get_hint()
            except Exception:
                rarity_hint = None
        rarity_region = (_regions.region_display(rid_set)
                         if rid_set and rid_set != "GLOBAL" else "")

        # ---- 鸟种聚合(全部从 pm 派生: first/last/月柱/best/策展分) ----
        species = []
        for code, hs in code_photos.items():
            info = sp_info.get(code) or {}
            best_cand = [pm[h] for h in hs]
            best_m = max(best_cand,
                         key=lambda m: (m["_tier"], m["_score"]))
            months = [0] * 12
            for h in hs:
                d = pm[h]["d"]
                try:
                    months[int(d[5:7]) - 1] += 1
                except (ValueError, IndexError):
                    pass
            regs: dict[str, int] = {}
            for h in hs:
                rid = pm[h]["_rid"]
                if rid:
                    regs[rid] = regs.get(rid, 0) + 1
            region_names = [_regions.region_display(rid)
                            for rid, _n in sorted(regs.items(),
                                                  key=lambda kv: -kv[1])]
            order_cn = info.get("order_cn") or ""
            cat = ("raptor" if order_cn in self.RAPTOR_ORDERS else
                   "waterbird" if order_cn in self.WATERBIRD_ORDERS
                   else "other")
            rt = rs = None
            if rarity_hint is not None:
                try:
                    rt = rarity_hint.rarity_tier(code, rid_set)
                    rs = rarity_hint.rarity_score(code, rid_set)
                except Exception:
                    rt = rs = None
            # 照片墙(2026-12-14用户: 连拍全给五星 → 墙头一串几乎一样):
            # 同一连拍组只在墙头保留排序最前一张, 其余姊妹帧垫到墙尾。
            # photos 是鸟种页唯一全量清单(app.js 灯箱/作品数都靠它, 站点
            # 生成器剔除离线片后也按它重算 count), 不能丢片——长度保持
            # len(hs), 与 count(总张数)一致, 只是姊妹帧排到后面。
            wall_hs = _burst_order(
                sorted(hs, key=lambda h: (-pm[h]["_tier"],
                                          -pm[h]["_score"], h)),
                lambda h: h, drop=False)
            sp = {
                "code": code,
                "cn": pm[hs[0]]["_cn"], "en": pm[hs[0]]["_en"],
                "sci": info.get("sci") or "",
                "family": info.get("family_cn") or "",
                "order": order_cn, "iucn": info.get("iucn") or "",
                "py": info.get("cn_pinyin") or "",
                "ini": info.get("cn_initials") or "",
                "cat": cat,
                "count": len(hs),
                "first": min((pm[h]["d"] for h in hs if pm[h]["d"]),
                             default=""),
                "last": max((pm[h]["d"] for h in hs if pm[h]["d"]),
                            default=""),
                "regions": region_names,
                "rc": {_regions.region_display(rid): n
                       for rid, n in regs.items()},
                "rarity_tier": rt, "rarity_score": rs,
                "rarity_region": rarity_region if rt else "",
                "months": months,
                "best": best_m["h"],
                "curated": sum(1 for h in hs
                               if pm[h]["r"] >= 4 or pm[h]["k"] == 1),
                "photos": [_export(h) for h in wall_hs],
            }
            species.append(sp)
        # ---- 图鉴补全(2026-12-19 第5项 D2③+D5): 有记录但无公开照片的
        # 鸟种也进 species(与 lifers() 同口径: v_records 有记录 distinct
        # 鸟种)。代表照准入走 site_representative_eligible(D5: reject 最高
        # 优先级; keep/pending/1-2★ 仅限代表照用途; 未标记 1-2★ 允许仅
        # 代表照; 未标记按公开资格); 代表照只用于图鉴卡片缩略图+生涯清单
        # 缩略图, 不进首页精选/精华墙。
        # 整种无符合准入的照片 → best=""(前端/构建期渲染占位图)。 ----
        rec_rows = self.conn.execute(
            "SELECT v.eff_code code, MIN(v.taken_at) first_at, "
            "  MAX(v.taken_at) last_at "
            "FROM v_records v JOIN species s ON s.code=v.eff_code "
            "GROUP BY v.eff_code ORDER BY v.eff_code").fetchall()
        missing_codes = [r["code"] for r in rec_rows
                         if r["code"] not in code_photos]
        rep_meta: dict[str, dict] = {}
        best_rep: dict[str, str] = {}
        if missing_codes:
            from .core.camera_aliases import alias_of
            for _i in range(0, len(missing_codes), 500):
                chunk = missing_codes[_i:_i + 500]
                qm = ",".join("?" * len(chunk))
                for r in self.conn.execute(
                        "SELECT p.id pid, p.file_hash h, p.width w, "
                        "  p.height ht, p.rating r, p.pick pk, "
                        "  p.aesthetic ae, v.confidence cf, "
                        "  v.confirmed_code, v.reviewed, v.source, "
                        "  v.eff_code code, "
                        "  COALESCE(s.cn, s.en, v.eff_code) cn, s.en en, "
                        "  b.region_id rid, "
                        "  substr(COALESCE(e.dt_original, p.added_at),1,10) d, "
                        "  e.make mk, e.model md, e.lens ln, e.fnum f, "
                        "  e.exposure tv, e.iso iso, e.focal_len fl "
                        "FROM photos p "
                        # 多鸟照片: 代表照按「当前展示鸟种自己的记录」判断,
                        # 不限定 rank=1, 也不让同名照片的其它鸟种记录参与
                        "JOIN v_records v ON v.photo_id=p.id "
                        "JOIN species s ON s.code=v.eff_code "
                        "LEFT JOIN batches b ON b.id=p.batch_id "
                        "LEFT JOIN exif e ON e.photo_id=p.id "
                        f"WHERE v.eff_code IN ({qm}) "
                        "  AND p.file_hash IS NOT NULL "
                        f"  AND {site_representative_eligible_sql('p', 'v')} "
                        "ORDER BY p.id", chunk).fetchall():
                    # D5 逐张判断(与 SQL 同谓词, Python 侧再判一次防漂移)
                    if not site_representative_eligible(
                            r["pk"], r["r"], 0,
                            confidence=r["cf"],
                            confirmed_code=r["confirmed_code"],
                            reviewed=r["reviewed"], source=r["source"],
                            species_code=r["code"],
                            current_code=r["code"]):
                        continue
                    h = r["h"]
                    key = (r["code"], h)
                    if key in rep_meta:
                        continue
                    body = _site_body_name(r["mk"], r["md"])
                    lens = (alias_of(r["ln"]) or None) \
                        if (r["ln"] or "").strip() else None
                    ex = None
                    if any(x is not None for x in
                           (body, lens, r["f"], r["fl"], r["iso"], r["tv"])):
                        ex = {"body": body, "lens": lens, "f": r["f"],
                              "fl": r["fl"], "iso": r["iso"], "t": r["tv"]}
                    m = {"h": h, "d": r["d"] or "", "r": r["r"] or 0,
                         "k": 1 if r["pk"] == "keep" else 0,
                         "w": r["w"], "ht": r["ht"], "ex": ex,
                         "_score": ((r["ae"] if r["ae"] is not None else -1.0)
                                    * (r["cf"] or 1.0)),
                         "_tier": mark_tier(r["r"], r["pk"]),
                         "_ae": r["ae"], "_rid": r["rid"],
                         "_code": r["code"], "_cn": r["cn"] or "",
                         "_en": r["en"] or ""}
                    rep_meta[key] = m
                    cur = rep_meta.get(
                        (r["code"], best_rep.get(r["code"], "")))
                    if cur is None or (m["_tier"], m["_score"]) > (
                            cur["_tier"], cur["_score"]):
                        best_rep[r["code"]] = h
        rec_by_code = {r["code"]: dict(r) for r in rec_rows}
        for code in missing_codes:
            info = sp_info.get(code) or {}
            order_cn = info.get("order_cn") or ""
            cat = ("raptor" if order_cn in self.RAPTOR_ORDERS else
                   "waterbird" if order_cn in self.WATERBIRD_ORDERS
                   else "other")
            rt = rs = None
            if rarity_hint is not None:
                try:
                    rt = rarity_hint.rarity_tier(code, rid_set)
                    rs = rarity_hint.rarity_score(code, rid_set)
                except Exception:
                    rt = rs = None
            rec = rec_by_code.get(code) or {}
            sp = {
                "code": code,
                "cn": info.get("cn") or info.get("en") or code,
                "en": info.get("en") or "",
                "sci": info.get("sci") or "",
                "family": info.get("family_cn") or "",
                "order": order_cn, "iucn": info.get("iucn") or "",
                "py": info.get("cn_pinyin") or "",
                "ini": info.get("cn_initials") or "",
                "cat": cat,
                "count": 0,
                "first": (rec.get("first_at") or "")[:10],
                "last": (rec.get("last_at") or "")[:10],
                "regions": [], "rc": {},
                "rarity_tier": rt, "rarity_score": rs,
                "rarity_region": rarity_region if rt else "",
                "months": [0] * 12,
                "best": best_rep.get(code, ""),
                "curated": 0,
                "photos": [],
            }
            species.append(sp)

        def _species_rank(s: dict):
            h = s.get("best") or ""
            m = pm.get(h) or rep_meta.get((s.get("code") or "", h))
            if m:
                return (-m["_tier"], -m["_score"])
            return (1, 0)

        species.sort(key=_species_rank)
        code_best = {s["code"]: s["best"] for s in species}
        code_cn = {s["code"]: s["cn"] for s in species}
        code_en = {s["code"]: s.get("en") or "" for s in species}

        # ---- 精选作品(WP-M M3「保留就是作品」+ 2026-12-19 第4项 + RC2 第4项):
        # 站点口径内(非视频/非拒绝/有指纹, pm 已过门)且 星级4+ 或 保留
        # 的照片。先按现有质量序 (-mark_tier, -score) 排好, 构造含
        # photo_id/eff_code 的候选行交给 pick_diverse(): 同鸟种限量
        # (featured_per_species 默认 2) + group_id 连拍去重 + dHash 汉明
        # 距离相似构图去重 + 候选不足补位(与年度十八图/分享卡同源)。
        # pick_diverse 返回同种连续、不保全局质量序; 这里按原候选表过滤
        # 回全局质量序再截 featured_limit; 不足 featured_limit 时仍沿原
        # 质量序补位(绝不为了鸟种均衡把低档位照片提前塞进来)。元素走
        # _export(与 species.photos 同一套写法, h 指纹进灯箱)。 ----
        feat_hs = [h for h, m in pm.items() if m["r"] >= 4 or m["k"] == 1]
        feat_hs.sort(key=lambda h: (-pm[h]["_tier"], -pm[h]["_score"]))
        feat_limit = max(0, int(featured_limit))
        feat_cap = int(featured_per_species or 0)
        feat_picked: list[str] = []
        if feat_limit > 0 and feat_hs:
            feat_rows = [{"photo_id": pm[h]["_pid"],
                          "eff_code": pm[h]["_code"], "h": h}
                         for h in feat_hs]
            # featured_per_species<=0 旧语义=不限量: 给 pick_diverse 一个
            # >= 候选数的上限(仍保留连拍/dHash 去重)
            feat_per = feat_cap if feat_cap > 0 else max(1, len(feat_rows))
            got = self.pick_diverse(feat_rows, per_species=feat_per)
            got_hs = {r["h"] for r in got}
            feat_picked = [h for h in feat_hs
                           if h in got_hs][:feat_limit]
            if len(feat_picked) < feat_limit:
                chosen = set(feat_picked)
                for h in feat_hs:
                    if len(feat_picked) >= feat_limit:
                        break
                    if h in chosen:
                        continue
                    feat_picked.append(h)
                    chosen.add(h)
        featured = [_export(h) for h in feat_picked]

        # ---- 时间轴: 月(墙≤12按score) + 日(≤4) ----
        by_ym: dict[str, list[str]] = {}
        by_day: dict[str, list[str]] = {}
        for h, m in pm.items():
            if m["d"]:
                by_ym.setdefault(m["d"][:7], []).append(h)
                by_day.setdefault(m["d"], []).append(h)
        months = []
        for ym in sorted(by_ym):
            hs = sorted(by_ym[ym],
                        key=lambda h: (-pm[h]["_tier"], -pm[h]["_score"]))
            # 月墙≤12(2026-12-14用户: 十二张连拍姊妹帧不再霸一整面墙):
            # 候选表先按组去重再截12; n 仍是该月全量张数, 被跳过的姊妹帧
            # 在鸟种页照片墙照样可达
            cand = _burst_order(hs, lambda h: h, drop=True)
            wall = [{"h": h, "cn": pm[h]["_cn"], "en": pm[h]["_en"],
                     "code": pm[h]["_code"], "d": pm[h]["d"]}
                    for h in cand[:12]]
            # 月度全鸟种名单(第6项): 当月全部鸟种去重, 供时间轴月份级
            # 直接展示(不受月墙12格截断影响)
            m_sp_count: dict[str, int] = {}
            for h in hs:
                c = pm[h]["_code"]
                m_sp_count[c] = m_sp_count.get(c, 0) + 1
            m_sp_list = [{"code": c, "cn": code_cn.get(c, c),
                          "en": code_en.get(c, "")}
                         for c, _n in sorted(m_sp_count.items(),
                                             key=lambda kv: (-kv[1], kv[0]))]
            months.append({"ym": ym, "n": len(hs),
                           "ns": len(m_sp_count),
                           "sp": m_sp_list,
                           "photos": wall})
        days = []
        for d in sorted(by_day):
            hs = sorted(by_day[d],
                        key=lambda h: (-pm[h]["_tier"], -pm[h]["_score"]))
            sp_count: dict[str, int] = {}
            for h in hs:
                sp_count[pm[h]["_code"]] = sp_count.get(pm[h]["_code"], 0) + 1
            sp_list = [{"code": c, "cn": code_cn.get(c, c),
                        "en": code_en.get(c, "")}
                       for c, _n in sorted(sp_count.items(),
                                           key=lambda kv: (-kv[1], kv[0]))]
            cand_d = _burst_order(hs, lambda h: h, drop=True)
            days.append({"d": d, "n": len(hs), "sp": sp_list,
                         "photos": [{"h": h, "cn": pm[h]["_cn"],
                                     "code": pm[h]["_code"]}
                                    for h in cand_d[:4]]})

        # ---- 年度(yearly_report口径=全部记录, 页面文案用「记录」) ----
        years_site = [r["y"] for r in self.conn.execute(
            "SELECT DISTINCT substr(COALESCE(e.dt_original, p.added_at),1,4) y "
            "FROM photos p "
            "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            "LEFT JOIN exif e ON e.photo_id=p.id "
            f"WHERE {site_public_eligible_sql('p', 'v')} "
            "AND y IS NOT NULL AND y<>'' ORDER BY y DESC").fetchall()]
        # available_years 空库 fallback 会返回"今年"——过滤掉无记录的
        # 年份, 保证空库 years==[](规格§十.1[8])
        avail = [y for y in self.available_years()
                 if self.conn.execute(
                     "SELECT 1 FROM v_records "
                     "WHERE substr(taken_at,1,4)=? LIMIT 1", (y,)).fetchone()]
        yrs = sorted({*years_site, *avail}, reverse=True)
        years_out = []
        for y in yrs:
            rep = self.yearly_report(y)
            ys_rows = self.year_species(y)
            best18 = []
            for b in (rep.get("best18") or []):
                h = b.get("hash") or ""
                # pm 是 site_public_eligible_sql 筛出的公开候选闭集:
                # 拒绝/待定/低星/视频/待复核/低置信/离线均不在其中
                if h not in pm:
                    continue
                best18.append({"h": h,
                               "cn": b.get("name") or "",
                               "en": (sp_info.get(b.get("eff_code")
                                                  or "") or {}).get("en")
                               or "",
                               "code": b.get("eff_code") or "",
                               "d": (b.get("taken_at") or "")[:10]})
            lifers = [{"code": x["code"], "cn": x["cn"],
                       "en": x.get("en") or "",
                       "d": (x.get("first") or "")[:10],
                       "first_record": bool(x.get("first_record"))}
                      for x in ys_rows]
            provs = [{"region": p["rid"], "name": p["name"], "n": p["n"]}
                     for p in (self.year_geo(y).get("provinces") or [])]
            years_out.append({
                "y": y, "photos": rep.get("photos") or 0,
                "species": len(ys_rows), "new": rep.get("new") or 0,
                "days": rep.get("days") or 0,
                "monthly": rep.get("monthly") or [0] * 12,
                "monthly_species": rep.get("monthly_species") or [0] * 12,
                "best18": best18, "lifers": lifers, "provinces": provs})

        # ---- 地区(site_public_eligible 公开口径; ns=鸟种数; 前8鸟种代表照墙) ----
        region_rows = self.conn.execute(
            "SELECT b.region_id AS region, COUNT(*) AS n FROM photos p "
            "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            "JOIN batches b ON b.id=p.batch_id "
            f"WHERE {site_public_eligible_sql('p', 'v')} "
            "GROUP BY b.region_id ORDER BY n DESC").fetchall()
        rid_sp: dict[str, dict[str, int]] = {}
        for m in pm.values():
            if m["_rid"]:
                d = rid_sp.setdefault(m["_rid"], {})
                d[m["_code"]] = d.get(m["_code"], 0) + 1
        psc = dict(self.province_species_counts())
        regions = []
        for r in region_rows:
            rid = r["region"]
            top = sorted((rid_sp.get(rid) or {}).items(),
                         key=lambda kv: -kv[1])[:8]
            wall = [{"h": code_best[c], "cn": code_cn.get(c, c), "code": c}
                    for c, _n in top if code_best.get(c)]
            regions.append({"region": rid,
                            "name": _regions.region_display(rid),
                            "n": r["n"], "ns": psc.get(rid, 0),
                            "photos": wall})

        # ---- 标签/作品集(空组不进数据) ----
        h2cn = {h: m["_cn"] for h, m in pm.items()}
        h2code = {h: m["_code"] for h, m in pm.items()}

        def _grp_photos(member_pids: list[int]) -> list[dict]:
            out, seen = [], set()
            for pid in member_pids:
                r = self.conn.execute(
                    "SELECT p.file_hash h FROM photos p "
                    "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                    f"WHERE p.id=? AND {site_public_eligible_sql('p', 'v')}",
                    (pid,)).fetchone()
                if r and r["h"] in h2cn and r["h"] not in seen:
                    seen.add(r["h"])
                    out.append({"h": r["h"], "cn": h2cn[r["h"]],
                                "code": h2code.get(r["h"], "")})
            return out

        tags = []
        for r in self.conn.execute(
                "SELECT t.id, t.name FROM tags t ORDER BY t.name"):
            rows = self.conn.execute(
                "SELECT p.id FROM photo_tags pt JOIN photos p "
                "ON p.id=pt.photo_id "
                "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                f"WHERE pt.tag_id=? AND {site_public_eligible_sql('p', 'v')} "
                "ORDER BY p.id",
                (r["id"],)).fetchall()
            photos = _grp_photos([x["id"] for x in rows])
            photos.sort(key=lambda x: (-pm[x["h"]]["_tier"],
                                       -pm[x["h"]]["_score"], x["h"]))
            # 连拍姊妹帧垫后(2026-12-14): 标签清单无截断, 与鸟种墙同一
            # 处理——同组只留最前一张在前, 其余挪到列表末尾, 长度不变
            # (标签胶囊张数直接用 photos 长度)
            photos = _burst_order(photos, lambda x: x["h"], drop=False)
            if photos:
                tags.append({"name": r["name"], "n": len(photos),
                             "photos": photos})
        collections = []
        for r in self.conn.execute(
                "SELECT id, name FROM collections ORDER BY name"):
            stats = self.collection_stats(r["id"])
            photos = _grp_photos(self.collection_photos_of(r["id"]))
            if not photos:
                continue
            cover = ""
            cov_pid = self.collection_cover(r["id"])
            if cov_pid:
                cr = self.conn.execute(
                    "SELECT p.file_hash h FROM photos p "
                    "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
                    f"WHERE p.id=? AND {site_public_eligible_sql('p', 'v')}",
                    (cov_pid,)).fetchone()
                if cr and cr["h"] in pm:
                    cover = cr["h"]
            collections.append({
                "id": r["id"], "name": r["name"], "n": stats.get("n", 0),
                "species": stats.get("species", 0),
                "first": (stats.get("first") or "")[:10],
                "last": (stats.get("last") or "")[:10],
                "cover": cover, "photos": photos})

        # ---- Hero(焦点回落链: eye_json→box中心→None; 不触发推理) ----
        hero_row = self.conn.execute(
                "SELECT p.file_hash h, COALESCE(s.cn, s.en, '') cn, "
                "  s.en AS en, substr(COALESCE(e.dt_original, p.added_at),1,10)"
                "  d, p.width w, p.height ht, v.eye_json, v.box_json "
                "FROM v_records v JOIN photos p ON p.id=v.photo_id "
                "LEFT JOIN species s ON s.code=v.eff_code "
                "LEFT JOIN exif e ON e.photo_id=p.id "
                "WHERE v.rank=1 "
                f"AND {site_public_eligible_sql('p', 'v')} "
                "AND (p.aesthetic IS NOT NULL OR IFNULL(p.rating,0)>0 "
                "     OR IFNULL(p.pick,'')='keep') "
                "AND p.width IS NOT NULL "
                f"ORDER BY {mark_tier_sql('p')} DESC, "
                "  (p.width > p.height) DESC, "
                "  IFNULL(p.aesthetic, -1) DESC LIMIT 1").fetchone()
        fx = fy = None
        hero = None
        if hero_row and hero_row["h"]:
            try:
                v = json.loads(hero_row["eye_json"]) \
                    if hero_row["eye_json"] else None
                if v:
                    fx, fy = float(v[0]), float(v[1])
            except Exception:
                fx = fy = None
            if fx is None and hero_row["box_json"] \
                    and hero_row["w"] and hero_row["ht"]:
                try:
                    b = json.loads(hero_row["box_json"])
                    fx = (b[0] + b[2]) / 2 / hero_row["w"]
                    fy = (b[1] + b[3]) / 2 / hero_row["ht"]
                except Exception:
                    fx = fy = None
            hero = {"h": hero_row["h"], "cn": hero_row["cn"] or "",
                    "en": hero_row["en"] or "",
                    "date": hero_row["d"] or "",
                    "w": hero_row["w"], "h_px": hero_row["ht"],
                    "fx": fx, "fy": fy}

        n_site = len(pm)
        n_spots = self.conn.execute(
            "SELECT COUNT(DISTINCT p.spot_id) FROM photos p "
            "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
            f"WHERE p.spot_id IS NOT NULL AND "
            f"{site_public_eligible_sql('p', 'v')}"
        ).fetchone()[0]
        # 低置信鸟种数(全部记录都不过置信门的鸟种, 整种不上站)
        site_codes = set(code_photos)
        q_marks = ",".join("?" * len(site_codes)) if site_codes else "?"
        excluded_species = self.conn.execute(
            "SELECT COUNT(DISTINCT v.eff_code) FROM v_records v "
            "JOIN photos p ON p.id=v.photo_id "
            "WHERE v.rank=1 "
            f"AND NOT ({site_record_public_sql('v')}) "
            f"AND {site_photo_public_sql('p')} "
            f"AND v.eff_code NOT IN ({q_marks})",
            tuple(site_codes) or ("",)).fetchone()[0]

        # ---- 关于页(器材过别名; 版权走单源) ----
        from .core.camera_aliases import alias_of as _alias
        body_counts: dict[str, int] = {}
        for r in self.conn.execute(
                "SELECT e.make, e.model, COUNT(*) AS n FROM exif e "
                "JOIN photos p ON p.id=e.photo_id "
                "WHERE TRIM(COALESCE(e.make,''))<>'' "
                "   OR TRIM(COALESCE(e.model,''))<>'' "
                "GROUP BY e.make, e.model ORDER BY n DESC").fetchall():
            nm = _site_body_name(r["make"], r["model"])
            if nm:
                body_counts[nm] = body_counts.get(nm, 0) + r["n"]
        gear = {
            "body": [{"name": nm, "n": c} for nm, c in sorted(
                body_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]],
            "lens": [{"name": _alias(n) or n, "n": c}
                     for n, c in self.gear_stats()["lens"]],
        }
        cp_def = self.copyright_defaults_get() or {}
        about = {
            "bio": self.get_setting("site_bio", ""),
            "gear": gear,
            "hours": [x["total"] for x in self.hour_stats()],
            "copyright": {k: cp_def.get(k) or "" for k in self.CP_FIELDS},
        }

        # ---- 灯箱索引 + 1280档清单(big=1: 精选照片, 生成器Step3按此出档) ----
        big = {h for h, m in pm.items() if m["r"] >= 4 or m["k"] == 1}
        big |= set(code_best.values())
        big |= {b["h"] for y in years_out for b in y["best18"] if b["h"]}
        if hero:
            big.add(hero["h"])
        photos_by_h = {}
        for h, m in pm.items():
            photos_by_h[h] = {
                "cn": m["_cn"], "en": m["_en"], "code": m["_code"],
                "d": m["d"],
                "region": (_regions.region_display(m["_rid"])
                           if m["_rid"] else ""),
                "r": m["r"], "ex": m["ex"],
                "big": 1 if h in big else 0}

        creator = self.effective_copyright(
            self.conn.execute(
                "SELECT id FROM photos ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]).get("creator", "") if self.photo_count() else ""
        site_title = (self.get_setting("site_title", "") or "").strip() \
            or creator
        bio = self.get_setting("site_bio", "")
        tagline = (bio.splitlines() or [""])[0].strip()[:60]
        meta = {"photos": n_site, "species": len(species),
                "spots": n_spots,
                "years": len(years_site), "year_list": years_site,
                "provinces": len(regions),
                "excluded_species": excluded_species,
                "hero": hero, "creator": creator,
                "site_title": site_title, "tagline": tagline}
        return {"meta": meta, "species": species, "months": months,
                "days": days, "years": years_out, "regions": regions,
                "tags": tags, "collections": collections, "about": about,
                "featured": featured, "photos_by_h": photos_by_h}

    def gear_stats(self) -> dict:
        """装备榜(1.0冲刺⑥): 机身/镜头出片数(数据全在exif表)。
        返回 {"body": [(名称, 数)..desc], "lens": [...]}。"""
        out = {}
        for key, col in (("body", "make||' '||model"), ("lens", "lens")):
            rows = self.conn.execute(
                f"SELECT {col} AS name, COUNT(*) AS n FROM exif e "
                "JOIN photos p ON p.id=e.photo_id "
                "WHERE TRIM(COALESCE(" + col + ",''))<>'' "
                "GROUP BY name ORDER BY n DESC LIMIT 8").fetchall()
            out[key] = [(r["name"], r["n"]) for r in rows]
        return out

    def hour_stats(self) -> list[dict]:
        """出片时段分布(1.0冲刺⑥): 按EXIF拍摄小时计数(0~23)。"""
        rows = self.conn.execute(
            "SELECT CAST(substr(COALESCE(e.dt_original, p.added_at),12,2) "
            "AS INTEGER) AS hr, COUNT(*) AS n FROM exif e "
            "JOIN photos p ON p.id=e.photo_id GROUP BY hr").fetchall()
        counts = {r["hr"]: r["n"] for r in rows if r["hr"] is not None}
        return [{"year": f"{h:02d}", "new": counts.get(h, 0),
                 "total": counts.get(h, 0)} for h in range(24)]

    def relink_one(self, photo_id: int | None, new_path: str,
                   expect_hash: str) -> int:
        """单条按内容重链(1.0冲刺⑯): 校验hash一致才改path并清missing,
        防错配; photo_id为None或记录不存在返回0。绝不移动文件。"""
        if photo_id is None:
            return 0
        r = self.conn.execute(
            "SELECT path, file_hash, strong_hash FROM photos WHERE id=?",
            (photo_id,)).fetchone()
        if not r or r["file_hash"] != expect_hash:
            return 0
        # P2-01: 重要重链做完整内容 SHA-256 二次校验（有记录/可读时）
        try:
            from . import media as _media
            new_strong = _media.strong_file_hash(new_path)
            old_strong = r["strong_hash"]
            if not old_strong:
                op = Path(r["path"])
                if op.is_file():
                    old_strong = _media.strong_file_hash(op)
            if old_strong and new_strong != old_strong:
                return 0
            self.conn.execute(
                "UPDATE photos SET path=?, missing=0, strong_hash=? WHERE id=?",
                (new_path, new_strong, photo_id))
        except OSError:
            self.conn.execute(
                "UPDATE photos SET path=?, missing=0 WHERE id=?",
                (new_path, photo_id))
        old_path = r["path"]
        # BT-FS-002: 重链后同步 Sidecar 脏标记（与业务更新同事务提交）。
        # NA-01: 旧目录已不存在时只标新目录，避免残留无法 flush 的 dirty；
        # 旧目录仍存在时继续双向标脏以更新旧目录 sidecar。
        dirty_paths = [new_path]
        old_dir = str(Path(old_path).parent)
        old_dir_missing = False
        try:
            if Path(old_path).parent.is_dir():
                dirty_paths.insert(0, old_path)
            else:
                old_dir_missing = True
        except OSError:
            old_dir_missing = True
        self._mark_dirty_tx(paths=dirty_paths)
        if old_dir_missing:
            self._drop_unreferenced_missing_dirty_tx([old_dir])
        self.conn.commit()
        self.invalidate_file_status()
        return 1

    def restore_mark_snapshot(self, ids: list[int], old: dict,
                              kind: str) -> dict:
        """P2-02: 批量撤销星级/标记快照（单事务全有或全无）。

        任一 UPDATE 或 dirty 标记失败 → 整批回滚，不出现部分撤销；
        返回 {"ok", "restored_ids", "error"}。"""
        ids = [int(i) for i in (ids or [])]
        old = old or {}
        restored = []
        try:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
            for pid in ids:
                o = old.get(pid)
                if o is None:
                    continue
                if kind == "rating":
                    cur = self.conn.execute(
                        "UPDATE photos SET rating=? WHERE id=?",
                        (int(o.get("rating") or 0), pid))
                else:
                    cur = self.conn.execute(
                        "UPDATE photos SET pick=?, pick_note=? WHERE id=?",
                        (str(o.get("pick") or ""), str(o.get("note") or ""), pid))
                if cur.rowcount == 1:
                    restored.append(pid)
            if restored:
                self._mark_dirty_tx(photo_ids=restored)
            self.conn.commit()
            return {"ok": True, "restored_ids": restored}
        except Exception as exc:
            try:
                if self.conn.in_transaction:
                    self.conn.rollback()
            except Exception:
                pass
            return {"ok": False, "restored_ids": [], "error": str(exc)}

    def birdreport_rows(self, date_from: str | None = None,
                        date_to: str | None = None) -> list[dict]:
        """观鸟记录中心导出行(1.0冲刺④, 六专题专题6定案=数量临时编辑
        不落库): rank1生效种按「日期+鸟种+鸟点」聚合——一次出行一鸟种
        一行(记录语义)。坐标取鸟点, 无鸟点留空不伪造GPS。"""
        sql = (
            "SELECT substr(COALESCE(e.dt_original, p.added_at),1,10) AS date, "
            "  v.eff_code AS code, "
            "  COALESCE(s.cn, s.en, v.eff_code) AS cn, s.en AS en, "
            "  s.sci AS sci, sp.name AS spot_name, sp.lat AS lat, "
            "  sp.lon AS lon, COUNT(DISTINCT v.photo_id) AS photos "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "LEFT JOIN exif e ON e.photo_id=p.id "
            "LEFT JOIN species s ON s.code=v.eff_code "
            "LEFT JOIN spots sp ON sp.id=p.spot_id "
            "WHERE v.rank=1")
        args: list = []
        if date_from:
            sql += " AND substr(COALESCE(e.dt_original, p.added_at),1,10) >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND substr(COALESCE(e.dt_original, p.added_at),1,10) <= ?"
            args.append(date_to)
        sql += (" GROUP BY date, v.eff_code, p.spot_id "
                "ORDER BY date DESC, cn")
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _phash_for_photo_row(self, photo_id: int, path: str, file_hash: str,
                             *, commit: bool = True) -> str | None:
        """已取到 path/file_hash 的行做 phash 懒计算(缩略图→dHash→落库);
        语义同 phash_of, 供查重后台线程批量计算(commit=False 时由调用方
        批量提交, 避免每张一次 commit)。"""
        from .media import ensure_thumbnail
        from .core.phash import dhash_file
        tp = ensure_thumbnail(self.root, path, file_hash, 96)
        if tp is None:
            return None
        val = dhash_file(tp)
        if val:
            self.conn.execute("UPDATE photos SET phash=? WHERE id=?",
                              (val, int(photo_id)))
            if commit:
                self.conn.commit()
        return val

    def phash_of(self, photo_id: int) -> str | None:
        """照片感知哈希(dHash 64bit, 16位hex); 缩略图计算+落库缓存。

        连拍分组/年度十八图去重共用。优先用已缓存缩略图, 原图离线
        也能算(0.8-②); 连缩略图都没有(原图离线且从未打开过)返回None。
        """
        row = self.conn.execute(
            "SELECT path, file_hash AS fh, phash FROM photos WHERE id=?",
            (photo_id,)).fetchone()
        if row is None:
            return None
        if row["phash"]:
            return row["phash"]
        return self._phash_for_photo_row(
            photo_id, row["path"], row["fh"], commit=True)

    def pick_diverse(self, rows: list, per_species: int = 1, *,
                     dedup: bool = True, fallback: bool = True) -> list:
        """从已按「档位 DESC, 美学 DESC, …」排好序的候选里, 每鸟种挑最多
        per_species 张, 并自动避开「几乎一样」的照片(2026-12-14, 用户:
        连拍都给了五星会重复):
          · 同一连拍组(photos.group_id 相同且非空)最多 1 张 —— 组内排在
            最前的那张(星级→美学)当选;
          · 与同鸟种已选照片 dHash 汉明距离 < PHASH_SAME_MIN
            (=BURST_SAME_MAX, 即同一构图/姿态)的跳过;
          · 排在候选前面的优先; 全部候选都因太像被跳过、而名额没满时,
            若 fallback=True 就按原顺序回补(宁可重复也不少出), 回补的
            放在该鸟种末尾。
        dedup=False 时退化为「取前 per_species 张」(旧行为)。
        rows 里每条需含 photo_id 与 eff_code; 返回 rows 的子集(保持传入
        顺序, 同鸟种连续)。"""
        per = max(1, int(per_species))
        items = [dict(r) for r in rows]
        if not dedup:                      # 旧行为: 每鸟种取排序最前 per 张
            out: list[dict] = []
            n: dict = {}
            for r in items:
                c = r.get("eff_code")
                if n.get(c, 0) >= per:
                    continue
                n[c] = n.get(c, 0) + 1
                out.append(r)
            return out
        from .core.phash import BURST_SAME_MAX, hamming
        # 连拍组+哈希批量预取(SQLite变量上限, 500一片); phash 只缓存
        # 非空值——NULL 不进 hcache, 留给 _phash 懒算(phash_of 只碰
        # 缩略图, 原图离线也能算), 连缩略图都没有时安全返回 None, 不碰
        # GUI, 名额比较照常放行(证明不了像就不当重复处理)
        grp: dict[int, str] = {}
        hcache: dict[int, str | None] = {}
        ids = list({int(r["photo_id"]) for r in items
                    if r.get("photo_id") is not None})
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            for r in self.conn.execute(
                    f"SELECT id, group_id, phash FROM photos "
                    f"WHERE id IN ({q})", chunk).fetchall():
                grp[int(r["id"])] = r["group_id"] or ""
                if r["phash"]:          # NULL 不缓存 → 懒算兜底可达
                    hcache[int(r["id"])] = r["phash"]

        def _phash(pid) -> str | None:
            k = int(pid)
            if k not in hcache:
                hcache[k] = self.phash_of(k)
            return hcache[k]

        # 第一遍: 按传入顺序走, 每鸟种最多 per 张; 同组/与已选太像的先进
        # 该种回补池(组内最前那张自然当选——它最先经过)
        keep: dict[str, list[dict]] = {}     # eff_code -> 当选(排名序)
        spare: dict[str, list[dict]] = {}    # eff_code -> 因太像被跳过的
        n = {}
        used_gid: set[str] = set()           # 已当选照片的连拍组
        picked_h: dict[str, list] = {}       # eff_code -> 已选照片的 dHash
        for r in items:
            c = r.get("eff_code")
            if n.get(c, 0) >= per:
                continue                     # 该种名额已满
            pid = r.get("photo_id")
            g = grp.get(int(pid), "") if pid is not None else ""
            if g and g in used_gid:
                spare.setdefault(c, []).append(r)
                continue
            h = _phash(pid) if pid is not None else None
            same = False
            if h:
                for h2 in picked_h.get(c, ()):
                    d = hamming(h, h2)
                    if d is not None and d < BURST_SAME_MAX:
                        same = True          # 同构图/姿态 → 视作重复
                        break
            if same:
                spare.setdefault(c, []).append(r)
                continue
            keep.setdefault(c, []).append(r)
            n[c] = n.get(c, 0) + 1
            if g:
                used_gid.add(g)
            picked_h.setdefault(c, []).append(h)
        # 第二遍: 按鸟种首次出现顺序拼输出(同鸟种连续); 名额没满且
        # fallback=True 时按原顺序回补被跳过的, 垫在该种末尾
        out = []
        seen: set = set()
        for r in items:
            c = r.get("eff_code")
            if c in seen:
                continue
            seen.add(c)
            got = keep.get(c, ())
            out.extend(got)
            if fallback and len(got) < per:
                out.extend(spare.get(c, ())[:per - len(got)])
        return out

    def best_of_year(self, year: str, want: int = 18) -> list[dict]:
        """年度最佳(Top-N), 0.8-⑦去重版(用户定):

        先按「标记档位 DESC, 美学分 DESC」(收口与长远 WP-M M1)**每鸟种一张**
        取满18; 凑不够(鸟种少)再从各鸟种第2张补, 第2张放宽条件 = 与该种第1张
        感知哈希距离≥BEST18_DIFF_MIN(不同构图/姿态, 原图离线算不出哈希则不补)
        且美学分高于已选图的中位数。
        返回顺序同上: 档位 DESC 在前, 同档美学 DESC(年鉴十八图的展示序)。
        只取rank=1(主鸟)记录; 有美学分、或已评星/保留(2026-12-14: 5★无
        美学分也曾被 aesthetic IS NOT NULL 整张排除)的照片参与; 标「拒绝」
        的照片不参与(与其它排除拒绝片的查询同口径)。
        """
        rows = self.conn.execute(
            "SELECT v.photo_id, v.eff_code, v.path, p.file_hash AS hash, "
            "  p.aesthetic, COALESCE(s.cn, s.en, v.eff_code) AS name, "
            f"  {mark_tier_sql('p')} AS tier, v.taken_at, "
            "  IFNULL(p.rating,0) AS rating "
            "FROM v_records v JOIN photos p ON p.id=v.photo_id "
            "LEFT JOIN species s ON s.code=v.eff_code "
            "WHERE v.yr=? AND v.rank=1 "
            "AND (p.aesthetic IS NOT NULL OR IFNULL(p.rating,0)>0 "
            "     OR IFNULL(p.pick,'')='keep') "
            "AND (p.pick IS NULL OR p.pick<>'reject') "
            f"ORDER BY {mark_tier_sql('p')} DESC, IFNULL(p.aesthetic, -1) DESC",
            (year,)).fetchall()
        # 第一遍: 每种最高档/分1张
        picked: list[dict] = []
        first: dict[str, dict] = {}
        rest: list[dict] = []
        for r in rows:
            c = r["eff_code"]
            if c in first:
                rest.append(dict(r))
                continue
            first[c] = dict(r)
            picked.append(first[c])
            if len(picked) >= want:
                return picked
        # 第二遍: 各鸟种第2张补位(构图不同+高于已选中位数); rest按
        # 档位在前(美学次之), 中位数门只看美学, 不再假设全局美学降序
        import statistics
        from .core.phash import BEST18_DIFF_MIN, hamming
        # 连拍组批量预取(SQLite变量上限, 500一片; 2026-12-14用户: 连拍
        # 全给五星时, 与该种已选照片同组的帧再像"构图不同"也不补——
        # 组门放在汉距门之前)
        gids: dict[int, str] = {}
        _ids = list({int(r["photo_id"]) for r in rows})
        for _i in range(0, len(_ids), 500):
            _chunk = _ids[_i:_i + 500]
            _q = ",".join("?" * len(_chunk))
            for _r in self.conn.execute(
                    f"SELECT id, group_id FROM photos WHERE id IN ({_q})",
                    _chunk).fetchall():
                gids[int(_r["id"])] = _r["group_id"] or ""
        n_per: dict[str, int] = {c: 1 for c in first}
        picked_g: dict[str, set] = {}
        for c, fr in first.items():
            g0 = gids.get(int(fr["photo_id"])) or ""
            if g0:
                picked_g[c] = {g0}
        while len(picked) < want and rest:
            # 中位数只看已选中有美学分的(2026-12-14: 无美学分的入选照
            # 不再把 median 弄炸); 3★+不受中位数门限制(美学分缺失或低于
            # 中位都不踢出), 其余照片没有美学分则无法比较, 一并跳过
            aes = [p["aesthetic"] for p in picked
                   if p["aesthetic"] is not None]
            med = statistics.median(aes) if aes else None
            chosen = None
            for r in rest:
                if (r["rating"] or 0) < 3 and (
                        med is None or r["aesthetic"] is None
                        or r["aesthetic"] <= med):
                    continue
                if n_per.get(r["eff_code"], 0) >= 2:
                    continue
                g = gids.get(int(r["photo_id"])) or ""
                if g and g in picked_g.get(r["eff_code"], ()):
                    continue     # 与该种已选照片同连拍组 → 跳过(组门)
                d = hamming(self.phash_of(r["photo_id"]),
                            self.phash_of(first[r["eff_code"]]["photo_id"]))
                if d is not None and d >= BEST18_DIFF_MIN:
                    chosen = r
                    break
            if chosen is None:
                break
            g2 = gids.get(int(chosen["photo_id"])) or ""
            if g2:
                picked_g.setdefault(chosen["eff_code"], set()).add(g2)
            n_per[chosen["eff_code"]] = n_per.get(chosen["eff_code"], 0) + 1
            picked.append(chosen)
            rest.remove(chosen)
        picked.sort(key=lambda p: (p["tier"],
                                   -1.0 if p["aesthetic"] is None
                                   else p["aesthetic"]), reverse=True)
        return picked

    # ---------- 连拍分组(0.8-③) ----------
    def regroup_bursts(self) -> dict:
        """全量重算连拍分组(规则见 core/burst), 只写有变化的行。

        返回 {"groups": 组数, "photos": 入组照片数, "changed": 改写行数}。
        可在后台线程调用(线程本地连接)。"""
        from .core.burst import BURST_VERSION, group_bursts
        rows = self.conn.execute(
            "SELECT p.id, COALESCE(e.dt_original, p.added_at) AS taken_at, "
            "  (SELECT COALESCE(r.confirmed_code, r.species_code) FROM records r "
            "   WHERE r.photo_id=p.id AND r.rank=1 LIMIT 1) AS code, "
            "  p.group_id "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE p.group_lock=0").fetchall()
        mapping = group_bursts(({"id": r["id"], "taken_at": r["taken_at"],
                                 "code": r["code"]} for r in rows),
                               self.phash_of)
        changed = 0
        for r in rows:
            new = mapping.get(r["id"])
            if new != r["group_id"]:
                self.conn.execute("UPDATE photos SET group_id=? WHERE id=?",
                                  (new, r["id"]))
                changed += 1
        self.conn.commit()
        self.set_setting("burst_version", BURST_VERSION)
        return {"groups": len(set(mapping.values())), "photos": len(mapping),
                "changed": changed}

    def bursts_stale(self) -> bool:
        """分组规则版本变了(或从未分过)→需要重算一次。"""
        from .core.burst import BURST_VERSION
        return self.get_setting("burst_version", "") != BURST_VERSION

    def unify_burst_species(self, gap_s: float = 2.0,
                            threshold: float = 0.5) -> dict:
        """连拍组鸟种统一(0.8-②学习SuperPicky burst_species, 用户2026-11-04):
        按**纯拍摄时间链**(≤gap_s, 不管鸟种——组先形成再统一)成组,
        组内置信最高且≥threshold的rank=1帧为胜出帧, 其余有鸟帧统一为
        胜出帧的鸟种与置信度; 组内无帧达标则整组不动。
        人工确认过的记录(reviewed=1/confirmed_code)绝不改写。
        在识别完成后由主窗口后台调用(与UI折叠分组是两套组: 本函数
        按时间, 折叠按时间+鸟种+哈希——统一后两者自然一致)。

        返回 {"groups": 检查组数, "changed": 改写帧数}。"""
        from .core.burst import parse_ts
        # 只认EXIF拍摄时间: 无EXIF照片(截图/扫描/微信收图)的added_at是
        # 导入时刻, 整批导入全在同一两秒内→纯时间链会把不相干照片并成
        # 一组改写鸟种(数据破坏)。UI折叠分组另有dHash护栏, 这里是写库侧。
        rows = self.conn.execute(
            "SELECT p.id, e.dt_original AS ts, p.group_id FROM photos p "
            "JOIN exif e ON e.photo_id=p.id "
            "WHERE e.dt_original IS NOT NULL").fetchall()
        items = []
        for r in rows:
            ts = parse_ts(r["ts"])
            if ts is not None:
                items.append((ts, r["id"]))
        items.sort()
        groups: list[list[int]] = []
        cur: list[int] = []
        last_ts = None
        for ts, pid in items:
            if cur and ts - last_ts <= gap_s:
                cur.append(pid)
            else:
                if len(cur) >= 2:
                    groups.append(cur)
                cur = [pid]
            last_ts = ts
        if len(cur) >= 2:
            groups.append(cur)
        changed = 0
        changed_ids: list[int] = []
        for members in groups:
            best = None   # (conf, pid, code, rec_id, top5)
            for pid in members:
                rec = self.conn.execute(
                    "SELECT id, species_code, confidence, top5_json, reviewed, "
                    "  confirmed_code FROM records "
                    "WHERE photo_id=? AND rank=1 "
                    "ORDER BY confidence DESC LIMIT 1", (pid,)).fetchone()
                if rec is None:
                    continue
                if rec["reviewed"] or rec["confirmed_code"]:
                    continue   # 人工确认帧: 优先级高于自动胜出, 不参与也不被改
                if rec["confidence"] is None or rec["confidence"] < threshold:
                    continue
                if best is None or rec["confidence"] > best[0]:
                    best = (rec["confidence"], pid, rec["species_code"],
                            rec["id"], rec["top5_json"])
            if best is None:
                continue
            w_conf, w_pid, w_code, _w_rid, w_top5 = best
            for pid in members:
                if pid == w_pid:
                    continue
                rec = self.conn.execute(
                    "SELECT id, species_code, confidence, reviewed, "
                    "  confirmed_code FROM records "
                    "WHERE photo_id=? AND rank=1 "
                    "ORDER BY confidence DESC LIMIT 1", (pid,)).fetchone()
                if rec is None or rec["reviewed"] or rec["confirmed_code"]:
                    continue   # 无鸟帧/人工帧不动
                if rec["species_code"] == w_code and                         (rec["confidence"] or 0) >= threshold:
                    continue
                self.conn.execute(
                    "UPDATE records SET species_code=?, confidence=?, "
                    "  top5_json=?, source='burst', reviewed=0 "
                    "WHERE id=?",
                    (w_code, w_conf, w_top5, rec["id"]))
                self.conn.execute(
                    "UPDATE photos SET cand_json=NULL WHERE id=?", (pid,))
                changed += 1
                changed_ids.append(pid)
        if changed:
            # BT-DB-007: 连拍统一改写 records/photos 后同事务标 dirty
            self._mark_dirty_tx(photo_ids=changed_ids)
            self.conn.commit()
        return {"groups": len(groups), "changed": changed}

    def group_members(self, group_id: str) -> list[int]:
        """组内照片id, 按拍摄时间升序。"""
        rows = self.conn.execute(
            "SELECT p.id FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE p.group_id=? ORDER BY COALESCE(e.dt_original, p.added_at), p.id",
            (group_id,)).fetchall()
        return [r["id"] for r in rows]

    # 分享卡候选行(单卡信息/批量导出共用): rank1记录 + 出卡所需全部字段
    _CARD_SELECT = (
        "SELECT v.record_id, v.photo_id, v.eff_code, v.path, "
        "  p.file_hash AS hash, "
        "  p.aesthetic, v.confidence, v.box_json, v.eye_json, "
        "  p.width, p.height, "
        "  COALESCE(s.cn, s.en, v.eff_code) AS cn, s.en AS en_name, "
        "  s.sci, v.taken_at, b.region_id AS region_id, "
        "  sp.name AS spot_name, sp.short_name AS spot_short, "
        "  sp.city AS spot_city, "
        "  e.dt_original, e.make, e.model, e.lens, e.iso, e.exposure, "
        "  e.fnum, e.focal_len, e.artist "
        "FROM v_records v JOIN photos p ON p.id=v.photo_id "
        "LEFT JOIN species s ON s.code=v.eff_code "
        "LEFT JOIN batches b ON b.id=p.batch_id "
        "LEFT JOIN spots sp ON sp.id=p.spot_id "
        "LEFT JOIN exif e ON e.photo_id=p.id ")

    def best_share_cards(self, date_from: str, date_to: str,
                         code: str | None = None,
                         per_species: int = 1) -> list[dict]:
        """批量分享卡候选(0.8-⑥): 日期区间内每鸟种 per_species 张"最美"
        (2026-11-04用户: 张数可选, 不足几张出几张)。

        "最美" = 标记档位最高, 同档 美学分 × 置信度 取最高(收口与长远
        WP-M M1); 只取 已确认(confirmed_code非空, 含手工标注, 其
        confidence=1.0) 或 原始置信≥0.5 的rank=1记录——待复核里的低置信
        错名不印进卡。有美学分、或已评星/保留(2026-12-14: 5★无美学分
        不再被排除)的照片参与; 标「拒绝」的照片不参与
        (2026-12-13; share_card_rows按用户显式所选出卡不受此限)。
        2026-12-14用户: 连拍全给五星时每鸟种会出到几乎一样的帧——
        选取走 Library.pick_diverse, 每鸟种 per 张内自动避开同一连拍组
        /几乎同构图(dHash 汉距<BURST_SAME_MAX)的照片; 名额没满时按原
        顺序回补(宁可重复也不少出)。
        """
        sql = self._CARD_SELECT + (
            "WHERE v.rank=1 "
            "  AND (p.aesthetic IS NOT NULL OR IFNULL(p.rating,0)>0 "
            "       OR IFNULL(p.pick,'')='keep') "
            "  AND (v.confirmed_code IS NOT NULL OR v.confidence >= 0.5) "
            "  AND (p.pick IS NULL OR p.pick<>'reject') "
            "  AND substr(v.taken_at,1,10) BETWEEN ? AND ? ")
        args: list = [date_from, date_to]
        if code:
            sql += "AND v.eff_code=? "
            args.append(code)
        sql += (f"ORDER BY {mark_tier_sql('p')} DESC, "
                "IFNULL(p.aesthetic, -1) DESC, v.confidence DESC")
        return self.pick_diverse(
            [dict(r) for r in self.conn.execute(sql, args).fetchall()],
            per_species)

    def share_card_rows(self, photo_ids: list[int]) -> list[dict]:
        """按所选照片出卡(0.8.4鸟种库/时间线多选入口): 每张一条rank=1行,
        行结构同 best_share_cards。不做置信/美学门——用户显式选中优先。"""
        ids = list(dict.fromkeys(photo_ids))
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        sql = (self._CARD_SELECT +
               f"WHERE v.rank=1 AND v.photo_id IN ({q}) "
               "ORDER BY v.taken_at DESC, v.photo_id")
        return [dict(r) for r in self.conn.execute(sql, ids).fetchall()]

    # ---------- 分享视频数据层(阶段1) ----------
    def share_video_materials(self, photo_ids: list[int]) -> list[dict]:
        """分享视频素材查询(只读): 输入 photo_id 列表, 返回可作视频素材的
        照片行。排除视频文件(photos.is_video=1 或视频扩展名)与 RAW 文件
        (RAW_EXTS 扩展名); 不要求存在 rank=1 鸟种记录——没有鸟种记录、
        只有非主鸟(rank!=1)记录的照片同样返回。

        排序: taken_at 倒序, photo_id 升序(taken_at 与 v_records 同口径:
        COALESCE(exif.dt_original, photos.added_at))。

        每行字段:
          photo_id: int
          path: str
          taken_at: str
          eff_code: str       主鸟(rank=1, 取 record_id 最小)生效鸟种; 无主鸟=""
          cn/en/sci: str      中文名(COALESCE(s.cn,s.en,eff_code))/英文名/学名
          species_displayable: bool  该照片是否可展示鸟种——有 rank=1 主鸟
            记录且该记录不在 review_queue 中(严格复用 review_pending_sql,
            边界见 species_displayable_sql); 无主鸟记录=False。
          box_json/eye_json: str  主鸟(rank=1, record_id 最小)记录已有的主体
            检测框/眼点缓存原文(只读透传, 不推理/不写库); 无记录或为空="".
            box_json=原图像素坐标[x1,y1,x2,y2](EXIF转正后);
            eye_json=整图归一化[x,y]。仅供视频排版/预览"尽量"避让主体,
            识别框不是眼睛定位，不能据此宣称已保护眼睛。
          spot_id: int|None   照片挂载的鸟点 id; 未挂鸟点=None
          spot_name/spot_short: str  鸟点名称/简称(spots 表只读 JOIN); 无=""
          province: str       批次所属地区显示名(app.core.regions.
            region_display(region_id)); region_id 为空或 GLOBAL 时=""。
            供视频字幕鸟点行(caption_spot_text)使用, 不触发任何写库。
        """
        ids = list(dict.fromkeys(photo_ids or []))
        if not ids:
            return []
        from .core.exporter import RAW_EXTS
        from .core.regions import region_display
        from .core.video import VIDEO_EXTS
        q = ",".join("?" * len(ids))
        rows = self.conn.execute(
            "SELECT p.id AS photo_id, p.path, "
            "  COALESCE(e.dt_original, p.added_at) AS taken_at, "
            "  IFNULL(p.is_video,0) AS is_video, "
            "  v.record_id, v.eff_code, "
            "  v.box_json AS box_json, v.eye_json AS eye_json, "
            "  COALESCE(s.cn, s.en, v.eff_code) AS cn, "
            "  s.en AS en, s.sci AS sci, "
            "  p.spot_id AS spot_id, "
            "  st.name AS spot_name, st.short_name AS spot_short, "
            "  b.region_id AS region_id, "
            "  (CASE WHEN v.record_id IS NULL THEN 0 ELSE "
            f"    {species_displayable_sql('v')} END) AS species_displayable "
            "FROM photos p "
            "LEFT JOIN exif e ON e.photo_id=p.id "
            "LEFT JOIN v_records v ON v.record_id = ("
            "  SELECT MIN(v2.record_id) FROM v_records v2 "
            "  WHERE v2.photo_id=p.id AND v2.rank=1) "
            "LEFT JOIN species s ON s.code=v.eff_code "
            "LEFT JOIN spots st ON st.id = p.spot_id "
            "LEFT JOIN batches b ON b.id = p.batch_id "
            f"WHERE p.id IN ({q}) "
            "ORDER BY COALESCE(e.dt_original, p.added_at) DESC, p.id ASC",
            ids).fetchall()
        region_cache: dict[str, str] = {}
        out: list[dict] = []
        for r in rows:
            suffix = Path(r["path"] or "").suffix.lower()
            if int(r["is_video"] or 0) or suffix in VIDEO_EXTS \
                    or suffix in RAW_EXTS:
                continue
            rid = r["region_id"] or ""
            if not rid or rid == "GLOBAL":
                province = ""
            else:
                if rid not in region_cache:
                    region_cache[rid] = region_display(rid)
                province = region_cache[rid]
            out.append({
                "photo_id": int(r["photo_id"]),
                "path": r["path"] or "",
                "taken_at": r["taken_at"] or "",
                "eff_code": r["eff_code"] or "",
                "cn": r["cn"] or "",
                "en": r["en"] or "",
                "sci": r["sci"] or "",
                "species_displayable": bool(r["species_displayable"]),
                "box_json": r["box_json"] or "",
                "eye_json": r["eye_json"] or "",
                "spot_id": (int(r["spot_id"])
                            if r["spot_id"] is not None else None),
                "spot_name": r["spot_name"] or "",
                "spot_short": r["spot_short"] or "",
                "province": province,
            })
        return out

    def share_video_top_species(self, materials: list[dict],
                                limit: int = 3) -> list[dict]:
        """分享视频主要鸟种: 对给定素材列表(share_video_materials 的返回),
        统计「可展示鸟种」(species_displayable=True 且有 eff_code)中出现
        照片数最多的前 limit(默认3)个鸟种。

        排序: 出现照片数降序; 数量相同按在 materials 中首次出现顺序。
        待复核鸟种(species_displayable=False)不参与统计。
        返回每项: {"code", "cn", "en", "sci", "count"(照片数)}。"""
        counts: dict[str, dict] = {}
        order: list[str] = []
        for m in materials or []:
            if not m.get("species_displayable"):
                continue
            code = m.get("eff_code") or ""
            if not code:
                continue
            if code not in counts:
                counts[code] = {
                    "code": code,
                    "cn": m.get("cn") or "",
                    "en": m.get("en") or "",
                    "sci": m.get("sci") or "",
                    "count": 0,
                }
                order.append(code)
            counts[code]["count"] += 1
        # 稳定排序: 数量同者保留首次出现顺序
        order.sort(key=lambda c: -counts[c]["count"])
        return [counts[c] for c in order[:max(0, int(limit))]]

    def close(self):
        try:
            self.conn.close()
        finally:
            self._closed = True
            try:
                from .core.mark_undo import forget_library
                forget_library(self)
            except Exception:
                pass

    def close_thread_conn(self):
        """关闭当前工作线程的 thread-local SQLite 连接（非主线程调用；幂等）。

        不通过 self.conn 属性访问：若本线程尚未建连接，不应为关闭而新建连接。
        """
        import threading
        if threading.current_thread() is threading.main_thread():
            return
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass
        finally:
            try:
                self._local.conn = None
            except Exception:
                pass

    # ---------- 自动备份 ----------
    def maybe_backup(self, keep: int = 7, min_interval_h: float = 24.0,
                     force: bool = False) -> Path | None:
        """距上次备份超过24h时, 备份catalog.db到 <库>/backups/。

        B1（DB-002/DB-003）: 备份名含秒（同秒多次自动避让不覆盖）；复用
        启动备份的同一验证逻辑（独立连接 + Backup API + quick_check 验证 +
        .part 原子落定）；失败返回 None（设置页手动备份据此弹明确提示）。
        """
        import time
        try:
            now = time.time()
            last_at = self.get_setting("last_backup_at", "")
            if not force and last_at and now - float(last_at) < min_interval_h * 3600:
                return None
            from .core.db_safety import (make_startup_safety_backup,
                                         prune_normal_backups)
            dst = make_startup_safety_backup(self.db_path, self.root / "backups",
                                             kind="normal")
            if keep != 7:
                prune_normal_backups(self.root / "backups", keep=keep)
            self.set_setting("last_backup_at", str(now))
            print(f"backup: {dst.name}")  # i18n:ok
            return dst
        except Exception as e:
            print(f"backup failed: {e}")
            return None

    def last_backup_info(self) -> str:
        """设置页展示用: 最近一次备份的说明。"""
        import time
        files = sorted((self.root / "backups").glob("catalog-*.db"))
        if not files:
            return t("从未备份", "Never backed up")
        ts = self.get_setting("last_backup_at", "")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts))) \
            if ts.replace(".", "").isdigit() else files[-1].stem
        return t(f"{when}（{len(files)} 份，位于库目录 backups/）",
                 f"{when} ({len(files)} backups, in library backups/)")


def _site_body_name(make: str | None, model: str | None) -> str | None:
    """站点机身显示名(与 share_dialog.exif_parts_of 口径一致):
    型号已以品牌开头就只用型号, 否则拼「品牌 型号」; 再过别名表,
    兼容「带品牌串」与「裸型号」两种键; 两者都空返回 None。"""
    from .core.camera_aliases import alias_of
    mk = (make or "").strip()
    md = (model or "").strip()
    if not mk and not md:
        return None
    if md and mk:
        mk_l = mk.lower()
        md_l = md.lower()
        mk_first = mk_l.split()[0]
        dup = (md_l.startswith(mk_l)
               or (len(mk_first) >= 2
                   and (md_l.startswith(mk_first + " ")
                        or md_l.startswith(mk_first + "-"))))
        body = md if dup else f"{mk} {md}"
    else:
        body = md or mk
    aliased = alias_of(body)
    if aliased != body:
        return aliased or None
    if md:
        md_aliased = alias_of(md)
        if md_aliased != md:
            return md_aliased or None
    return body or None
