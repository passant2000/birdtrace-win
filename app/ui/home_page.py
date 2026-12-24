# -*- coding: utf-8 -*-
"""首页(UI重设计c7, Phase 2): 默认启动页。P2-1 聚焦「照片 + 下一步」:
下一步卡(有照片→主按钮「打开时间线」，没照片→主按钮「导入照片」) ·
最近导入 · 待办 · 每日一鸟 · 三步上手(first-run) · 导览(一次性折叠提示)。
删掉了与侧栏/时间线工具重复的「快速开始」胶囊墙与首页档案统计(统计已在
观鸟生涯/作品集页)。导览关闭后写库 seen_tour=1 不再显示。

2026-11-30 UI审视后的调整:
- 图标: emoji → 系统图标字体的单色图标(theme/icons), 没有该字体回落 emoji;
- 导览卡: 11条两栏长文改成"图标胶囊条 + 一条说明行"——悬停哪条就看哪条的
  说明, 点击直达; 原文案里「查重…」「记录中心…」还写着"时间线顶部",
  实际早收进了「工具」菜单, 一并改正; 「版权三态」「RAW/DNG」也给了去处;
- 每日一鸟: 库里没有这个鸟种的照片时, 原来放一只通用小鸟 emoji, 现在放
  鸟名首字的字卡; 故事标题与摘要相同时不再重复两遍;
- 最近导入: 缩略图改整图可见+圆角(原来硬裁 4:3 直角, 鸟头可能被切);
- 档案速览: 曾改成"名称+数字"的统计瓦片, P2-1 起移入观鸟生涯/作品集页
  (观鸟生涯总览已有生涯鸟种/照片总数/鸟点数, 作品集页有作品集数)。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import theme
from ..db import mark_tier_sql
from ..i18n import t, sname, tn
from ..media import cached_thumbnail, ensure_thumbnail
from ..theme import icons
from ..theme.widgets import FlowLayout, RoundedThumb

# 1.0 新功能导览(UI重设计): (图标名, 无图标字体时的emoji回落,
# 名称(中,英对), 说明(中,英对), 点击动作)
# 双语规范第3条: 模块级常量存元组, 显示时 t(*pair) 求值——不存已翻译串
# P2-2: 以前 key="timeline" 的条目只是切到时间线(假入口); 现在能直达的走
# 具体动作(birdreport/site/select/filters), 其余保持页面 key。
TOUR_ITEMS = [
    ("star", "⭐", ("打星与选片", "Rating & culling"),
     ("成片入库后：给照片打 ★ 星级，标「保留 / 待定 / 拒绝」三种选片状态；"
      "标「拒绝」的片不会删，可移入隔离区暂存、随时恢复。"
      "入口：时间线 → 选择",
      "After your finished photos are in the library: star them and mark "
      "them Keep / Pending / Reject. Rejected shots are never deleted — "
      "park them in the quarantine and restore anytime. Timeline → Select"), "timeline"),
    ("refresh", "🔄", ("增量重识别", "Incremental re-identify"),
     ("直达时间线选择模式：点「更多」→「重新识别…」可选只跑未识别/待复核，"
      "人工确认永不覆盖",
      "Opens the timeline in select mode: More → Re-identify can run only "
      "on unidentified/pending photos; manual verdicts are never "
      "overwritten"), "select"),
    ("layers", "🧩", ("查重取舍", "Dedup & cull"),
     ("画面相近的照片一组一组并排比较：点照片标「不要」（=拒绝，文件不动），"
      "回车保留其余并跳下一组。点击直达，或用左侧「工具」组 / 时间线 工具 ▸",
      "Similar photos side by side, group by group: click to mark Drop "
      "(= Reject, files untouched), Enter keeps the rest. Click here, or "
      "use the sidebar “Tools” group / Timeline → Tools ▸"), "dupcull"),
    ("sparkles", "✨", ("临时识别", "Quick ID"),
     ("识别不在照片库里的照片：拖进来、选图或粘贴截图，一次多张。"
      "结果只留在页面里，不导入。入口：左侧「工具」组",
      "Identify photos that are not in the library — drop, choose or "
      "paste several at once. Results stay on the page; nothing is "
      "imported. Sidebar “Tools” group"), "tempid"),
    ("upload", "📤", ("记录中心导出", "Bird report export"),
     ("点击直达：导出 birdreport.cn 上报 CSV + 每鸟种最美照归集",
      "Opens directly: exports CSV rows for birdreport.cn plus one best "
      "photo per species"), "birdreport"),
    ("filter", "🧰", ("组合筛选", "Combined filters"),
     ("去时间线操作：在时间线第二行叠加星级×选片×标签×作品集×鸟点×识别"
      "把握过滤视图",
      "Go to the timeline: stack rating×pick×tag×collection×spot×"
      "confidence view filters in its second row"), "filters"),
    ("tag", "🏷️", ("标签 & 作品集", "Tags & collections"),
     ("多选「标记…」打标签、「加入作品集…」；档案组「作品集」页可浏览/导出",
      "Select mode: Mark for tags, Add to collection; browse them on the "
      "Collections page"), "collections"),
    ("chart", "📈", ("观鸟生涯", "Birding life"),
     ("新种收录流/足迹地图/徽章/装备榜都在「观鸟生涯」页（原成就页并入）",
      "Life list stream, footprint map, badges and gear live on the "
      "Birding life page (former Achievements)"), "life"),
    ("globe", "🌐", ("静态站", "Static site"),
     ("点击直接选择输出目录，一键生成可部署的个人图库站",
      "Pick an output folder and build a deployable gallery site in one "
      "step"), "site"),
    ("shield", "©️", ("版权三态", "Copyright tri-state"),
     ("设置页设库级默认；查看器右栏「版权…」按照片覆盖/置空",
      "Set library defaults in Settings; the viewer's Copyright… "
      "overrides per photo"), "settings"),
    ("layers", "🗄️", ("RAW/DNG 成对", "RAW/DNG pairs"),
     ("导入时同名 RAW/DNG 自动挂在 JPG 附属，识别只跑一次",
      "Same-name RAW/DNG files attach to the JPG on import; recognition "
      "runs once"), "import"),
    ("sync", "📡", ("增量扫描", "Incremental scan"),
     ("导入页登记常用目录 → 「扫描增量」只导新照片/发现移动改名",
      "Register folders on the Import page → Scan for new/renamed files"),
     "import"),
]


class _MonogramTile(QWidget):
    """无照片时的"每日一鸟"占位: 浅底圆角瓦片 + 鸟名首字(衬线)。
    旧版这里放一只通用的小鸟 emoji——和当日鸟种对不上, 还很抢戏。"""

    def __init__(self, ch: str, size: int = 84, parent=None):
        super().__init__(parent)
        self._ch = ch[:1] or "·"
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.FILL))
        p.drawRoundedRect(r, 12, 12)
        f = QFont()
        f.setFamilies(["Georgia", "Noto Serif SC", "SimSun"])
        f.setPixelSize(int(self.height() * 0.52))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.OLIVE))
        p.drawText(r, Qt.Alignment(Qt.AlignmentFlag.AlignCenter), self._ch)
        p.end()


class _QuickChip(QPushButton):
    """快捷入口/导览条目的胶囊按钮(P2-2)。

    图标 + 文字恰好撑满 sizeHint 时，QPushButton 在多倍缩放/字体取整下
    会把末尾字符省略；这里让 sizeHint 多留 6px 横向余量，保证文案完整
    显示（FlowLayout 按 sizeHint 排版，不再挤压文本）。"""

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return QSize(s.width() + 6, s.height())


def _chip(text: str, icon_name: str = "", emoji: str = "") -> QPushButton:
    """小胶囊按钮(快捷入口/导览条目), 可带图标; 没有图标字体时文字前留 emoji。"""
    if icon_name and icons.available():
        b = _QuickChip(text)
        icons.set_icon(b, icon_name, theme.LABEL_2, 15)
    else:
        b = _QuickChip(f"{emoji} {text}" if emoji else text)
    b.setObjectName("Chip")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    # P2-2: 完整文案进 tooltip，极端窄宽/长语言下也能看到全文
    b.setToolTip(text)
    return b


def daily_bird_card(lib, win) -> QFrame | None:
    """每日一鸟横幅(自 timeline_page._daily_bird_banner 搬家): 文化库
    确定性轮换, 点击跳转物种详情。

    P2-4 设计意图核实: 这是**照片优先**的卡片——当日鸟种在库里有照片时，
    左侧放该鸟种代表照（档位最高、不含拒绝片）；只有库里确实没有这个
    鸟种的照片时，才用 `_MonogramTile`（鸟名首字衬线字牌）作有意设计的
    文化卡片兜底（替代此前对不上号的通用小鸟 emoji），不是用字牌代替
    照片。截图里出现「大」字牌是因为示例库恰好没有当日鸟种的照片。"""
    try:
        from ..core.culture import get_culture
        pool = get_culture().daily_pool()
    except Exception:
        return None
    if not pool:
        return None
    import datetime
    doy = datetime.date.today().timetuple().tm_yday
    code = pool[doy % len(pool)]
    sp = lib.species_info(code)
    if not sp:
        return None
    stories = get_culture().stories_for(code)
    story = stories[0] if stories else None

    card = QFrame()
    card.setObjectName("Card")
    card.setCursor(Qt.CursorShape.PointingHandCursor)
    h = QHBoxLayout(card)
    h.setContentsMargins(14, 12, 14, 12)
    h.setSpacing(14)
    # 代表照: 档位最高(5★→…→1★>未评星保留>未评星), 同档美学分高在前,
    # 再按拍摄时间新在前; 拒绝片不当代表照(2026-12-14, 原来=最早一张)
    cov_row = lib.conn.execute(
        "SELECT p.path, p.file_hash FROM photos p WHERE p.id=("
        "  SELECT v2.photo_id FROM v_records v2"
        "  JOIN photos p2 ON p2.id=v2.photo_id"
        "  WHERE v2.eff_code=? AND IFNULL(p2.pick,'')<>'reject'"
        f"  ORDER BY {mark_tier_sql('p2')} DESC,"
        "  IFNULL(p2.aesthetic, -1) DESC, v2.taken_at DESC LIMIT 1)",
        (code,)).fetchone()
    cover: QWidget
    if cov_row:
        cover = RoundedThumb(84, cover=False, radius=12)     # 整图可见
        tp = ensure_thumbnail(lib.root, cov_row["path"], cov_row["file_hash"], 180)
        if tp:
            pm = QPixmap(str(tp))
            if not pm.isNull():
                cover.set_pixmap(pm)
    else:
        cover = _MonogramTile(sname(sp["cn"], sp["en"])[:1], 84)
    h.addWidget(cover, 0, Qt.AlignmentFlag.AlignVCenter)

    info = QVBoxLayout()
    info.setSpacing(2)
    tag = QLabel(t("每日一鸟 · 文化故事", "Bird of the day · Culture story"))
    tag.setStyleSheet(f"color:{theme.OLIVE};font-size:12px;font-weight:700;"
                      "background:transparent;")
    info.addWidget(tag)
    name = QLabel(sname(sp["cn"], sp["en"]))
    name.setStyleSheet(f"font-size:17px;font-weight:800;color:{theme.LABEL};"
                       "background:transparent;")
    info.addWidget(name)
    if story:
        title = story["title"] or ""
        snippet = (story["summary"] or story["body"] or "")[:76]
        # 摘要就是标题开头时不重复两遍
        if snippet and title and snippet.startswith(title[:min(len(title), 12)]):
            snippet = ""
        line = QLabel(title + ("　" + snippet if snippet else ""))
        line.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                           "background:transparent;")
        line.setWordWrap(True)
        info.addWidget(line)
    else:
        sci = QLabel(sp["sci"])
        sci.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                          "background:transparent;")
        info.addWidget(sci)
    h.addLayout(info, 1)

    go = QLabel(t("查看 ›", "View ›"))
    go.setStyleSheet(f"color:{theme.BLUE};font-size:14px;font-weight:600;"
                     "background:transparent;")
    h.addWidget(go, 0, Qt.AlignmentFlag.AlignVCenter)
    card.mousePressEvent = lambda e: win.open_species(code)
    return card


class HomePage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._new_in_roots = None   # 常用目录新照片数(WP-T调用set_new_in_roots才有)
        self._build_ui()

    # ---------- UI ----------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        from ..theme.widgets import PageHeader
        head = QHBoxLayout()
        self.title = PageHeader(t("首页", "Home"))
        head.addWidget(self.title, 1)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 16, 24)
        self.content_lay.setSpacing(14)
        self.scroll.setWidget(self.content)
        lay.addWidget(self.scroll, 1)

    def on_page_hidden(self):
        pass

    # ---------- 数据 ----------
    def refresh(self):
        while self.content_lay.count():
            it = self.content_lay.takeAt(0)
            w = it.widget() if it else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._next_step_card()   # P2-1: 照片 + 下一步(有照片→打开时间线)
        self._recent_card()      # P2-1: 最近导入 + 待办优先于每日一鸟
        self._todo_card()        # 待办(WP-Q2)
        self._daily_card()       # 每日一鸟(文化卡)
        self._steps_card()       # 三步上手(WP-Q3), 三步全完成就不出现
        self._tour_card()        # 一次性导览提示(P2-1/P2-2)
        self.content_lay.addStretch(1)

    def set_new_in_roots(self, n: int):
        """常用目录新照片数(WP-T 自动扫描后调用): 存值并重排待办卡;
        没有调用过就一直不显示这一行。"""
        self._new_in_roots = max(0, int(n))
        self.refresh()

    # ---------- 下一步卡(P2-1: 照片 + 下一步) ----------
    def _next_step_card(self):
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("homeSection", "next")
        h = QHBoxLayout(card)
        h.setContentsMargins(18, 14, 18, 16)
        h.setSpacing(14)
        n_photos = self.lib.photo_count()
        if n_photos:
            cov_row = self.lib.conn.execute(
                "SELECT path, file_hash FROM photos ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if cov_row and cov_row["path"]:
                cover = RoundedThumb(QSize(120, 90), cover=False, radius=10)
                tp = cached_thumbnail(self.lib.root, cov_row["file_hash"], 192) \
                    or ensure_thumbnail(self.lib.root, cov_row["path"],
                                        cov_row["file_hash"], 192)
                if tp:
                    pm = QPixmap(str(tp))
                    if not pm.isNull():
                        cover.set_pixmap(pm)
                h.addWidget(cover, 0, Qt.AlignmentFlag.AlignVCenter)
        tx = QVBoxLayout()
        tx.setSpacing(4)
        title = QLabel(t("下一步", "Next step"))
        title.setObjectName("CardTitle")
        tx.addWidget(title)
        if n_photos:
            sub = QLabel(tn(
                f"库里有 {n_photos} 张照片：打开时间线继续浏览、打星和选片。",
                f"{n_photos} photo in your library — open the timeline to "
                "browse, rate and cull.",
                f"{n_photos} photos in your library — open the timeline to "
                "browse, rate and cull.", n_photos))
            primary_txt = t("打开时间线", "Open timeline")
            primary_ic = "clock"
            primary_fn = lambda: self.win.switch_to("timeline")
        else:
            sub = QLabel(t(
                "还没有照片：先导入第一批照片，之后从这里打开时间线。",
                "No photos yet — import your first batch, then open the "
                "timeline from here."))
            primary_txt = t("导入照片", "Import photos")
            primary_ic = "download"
            primary_fn = lambda: self.win.switch_to("import")
        sub.setWordWrap(True)
        sub.setObjectName("Hint")
        tx.addWidget(sub)
        h.addLayout(tx, 1)

        btns = QVBoxLayout()
        btns.setSpacing(8)
        primary = QPushButton(primary_txt)
        primary.setObjectName("Primary")
        primary.setCursor(Qt.CursorShape.PointingHandCursor)
        primary.setToolTip(primary_txt)
        icons.set_icon(primary, primary_ic, "#FFFFFF", 16)
        primary.clicked.connect(lambda _=False, f=primary_fn: f())
        btns.addWidget(primary)
        btns.addStretch(1)
        h.addLayout(btns)
        self.content_lay.addWidget(card)

    # ---------- 新功能导览(一次性折叠提示) ----------
    def _tour_card(self):
        if self.lib.get_setting("seen_tour", "") == "1":
            return
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("homeSection", "tour")
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)
        head = QHBoxLayout()
        hl = QLabel(icons.markup("sparkles", "🎉", theme.ORANGE, 17) + " "
                    + t("1.0 新功能导览", "What's new in 1.0"))
        hl.setTextFormat(Qt.TextFormat.RichText)
        hl.setObjectName("CardTitle")
        head.addWidget(hl)
        head.addStretch(1)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(10)
        toggle = QPushButton(t("展开导览", "Show tour"))
        toggle.setObjectName("Link")
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        head.addWidget(toggle)
        close = QPushButton(t("知道了，不再显示", "Got it"))
        close.setObjectName("Link")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(lambda: (
            self.lib.set_setting("seen_tour", "1"),
            card.setVisible(False)))
        head.addWidget(close)
        v.addLayout(head)
        # 条目=图标胶囊(点击直达), 说明只在下面这一行按悬停显示——原来11条
        # 两栏长文铺在首屏, 像一张更新日志; P2-1 起默认折叠成一次性提示,
        # 展开才显示胶囊(控件先建好, 测试/后续操作可直接点击)。
        detail = QLabel()
        detail.setWordWrap(True)
        detail.setStyleSheet(f"font-size:13px;color:{theme.LABEL_2};"
                             "background:transparent;")
        detail.setTextFormat(Qt.TextFormat.RichText)
        chips = FlowLayout(spacing=8, compact_hint=True)
        first_desc = None
        for icon_name, emoji, name_pair, desc_pair, action in TOUR_ITEMS:
            name = t(*name_pair)
            desc = t(*desc_pair)
            if first_desc is None:
                first_desc = (name, desc)
            item = _chip(name, icon_name, emoji)
            item.setToolTip(f"{name} — {desc}")

            def _enter(e, _n=name, _d=desc):
                detail.setText(f"<b style='color:{theme.LABEL}'>{_n}</b>　"
                               f"<span style='color:{theme.LABEL_2}'>{_d}</span>")
            def _leave(e):
                self._tour_reset(detail)
            item.enterEvent = _enter
            item.leaveEvent = _leave
            item.clicked.connect(lambda _=False, a=action:
                                 self._tour_click(a))
            chips.addWidget(item)
        chips.invalidate()
        bv.addLayout(chips)
        self._tour_first = first_desc
        self._tour_reset(detail)
        bv.addWidget(detail)
        body.setVisible(False)
        v.addWidget(body)

        def _flip():
            vis = not body.isVisible()
            body.setVisible(vis)
            toggle.setText(t("收起导览", "Hide tour") if vis
                           else t("展开导览", "Show tour"))
        toggle.clicked.connect(_flip)
        self.content_lay.addWidget(card)

    def _tour_click(self, action: str):
        """导览条目直达(P2-2): 能直达的具体处理器, 否则切到对应页面。"""
        if action == "birdreport":
            self._timeline_tool("_open_birdreport")
        elif action == "site":
            self._timeline_tool("_open_site")
        elif action == "select":
            self._timeline_select()
        elif action == "filters":
            self._timeline_filters()
        elif hasattr(self.win, "_nav_click"):
            self.win._nav_click(action)
        else:
            self.win.switch_to(action)

    def _timeline_page(self):
        pages = getattr(self.win, "pages", None)
        if pages is None or not hasattr(pages, "get"):
            return None
        return pages.get("timeline")

    def _timeline_tool(self, method: str):
        self.win.switch_to("timeline")
        tl = self._timeline_page()
        fn = getattr(tl, method, None) if tl is not None else None
        if callable(fn):
            fn()

    def _timeline_select(self):
        self.win.switch_to("timeline")
        tl = self._timeline_page()
        if tl is None or getattr(tl, "_select_mode", False):
            return
        enter = getattr(tl, "_enter_select", None)
        if callable(enter):
            enter()
        else:
            toggle = getattr(tl, "_toggle_select", None)
            if callable(toggle):
                toggle()

    def _timeline_filters(self):
        self.win.switch_to("timeline")
        tl = self._timeline_page()
        if tl is None:
            return
        for attr in ("rating_filter", "pick_filter"):
            combo = getattr(tl, attr, None)
            if combo is not None and hasattr(combo, "setFocus"):
                combo.setFocus()
                break

    def _tour_reset(self, detail: QLabel):
        name, desc = getattr(self, "_tour_first", None) or ("", "")
        detail.setText(f"<b style='color:{theme.LABEL}'>{name}</b>　"
                       f"<span style='color:{theme.LABEL_2}'>{desc}</span>")

    # ---------- 三步上手(WP-Q3): 首启引导, 三步全完成或点了不再显示就不出现 ----------
    def _steps_card(self):
        if self.lib.get_setting("seen_steps", "") == "1":
            return
        n_photos = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos").fetchone()["c"]
        n_review = self.lib.review_pending_counts()["photos"]
        done = (
            n_photos > 0,                                  # ① 导入第一批照片
            n_photos > 0 and n_review == 0,                # ② 处理待复核
            self.lib.get_setting("share_card_exported", "") == "1",
        )                                                  # ③ 第一张分享卡(WP-P写)
        if all(done):
            return
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("homeSection", "steps")
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)
        head = QHBoxLayout()
        hl = QLabel(icons.markup("sparkles", "🎉", theme.ORANGE, 17) + " "
                    + t("三步上手", "Get started in three steps"))
        hl.setTextFormat(Qt.TextFormat.RichText)
        hl.setObjectName("CardTitle")
        head.addWidget(hl)
        head.addStretch(1)
        dismiss = QPushButton(t("不再显示", "Don't show again"))
        dismiss.setObjectName("Link")
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.clicked.connect(lambda: (
            self.lib.set_setting("seen_steps", "1"),
            card.setVisible(False)))
        head.addWidget(dismiss)
        v.addLayout(head)
        steps = (
            (t("导入第一批照片", "Import your first photos"),
             t("去导入", "Import"), lambda: self.win.switch_to("import")),
            (t("处理待复核", "Clear the pending review"),
             t("去待复核", "Review"), lambda: self.win.switch_to("review")),
            (t("生成第一张分享卡", "Make your first share card"),
             t("去时间线", "Timeline"), lambda: self.win.switch_to("timeline")),
        )
        for i, ((label, btn_txt, fn), ok) in enumerate(zip(steps, done), 1):
            row = QHBoxLayout()
            row.setSpacing(10)
            mark = QLabel("✓" if ok else str(i))
            # K3(V07): 未完成步骤的序号是要读的数字→LABEL_2(已完成保持橄榄色,
            # OLIVE 作文字的对比度归 B14 处理)
            mark.setStyleSheet(
                f"font-size:17px;font-weight:800;color:{theme.OLIVE if ok else theme.LABEL_2};"
                "min-width:22px;background:transparent;")
            mark.setAlignment(Qt.AlignCenter)
            row.addWidget(mark)
            lab = QLabel(label)
            lab.setStyleSheet(f"font-size:14px;color:{theme.LABEL};"
                              "background:transparent;")
            row.addWidget(lab)
            row.addStretch(1)
            go = QPushButton(btn_txt)
            go.setCursor(Qt.CursorShape.PointingHandCursor)
            go.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(go)
            host = QWidget()
            host.setLayout(row)
            v.addWidget(host)
        self.content_lay.addWidget(card)

    # ---------- 待办(WP-Q2): 数字行=可点跳转, 0的行不显示, 全0整卡不显示 ----------
    def _todo_card(self):
        n_review = self.lib.review_pending_counts()["photos"]
        n_adopt = self.lib.adoptable_auto_rating_count()
        try:
            n_backfill = self.lib.auto_rating_backfill_pending_count()
        except Exception:
            n_backfill = 0
        n_pending = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE pick='pending'").fetchone()["c"]
        n_uncull = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE (rating IS NULL OR rating=0) "
            "AND (pick IS NULL OR pick='')").fetchone()["c"]
        n_new = getattr(self, "_new_in_roots", None)
        rows = []
        if n_review:
            rows.append((n_review, t("待复核", "Pending review"),
                         lambda: self.win.switch_to("review")))
        if n_adopt:
            rows.append((n_adopt, t("待采纳建议", "Suggested stars to adopt"),
                         self._go_adoptable))
        if n_backfill:
            rows.append((n_backfill,
                         t("待补算建议星", "Suggested stars to backfill"),
                         self._go_backfill))
        if n_pending:
            rows.append((n_pending, t("待定", "Pending"), self._go_pending))
        if n_uncull:
            rows.append((n_uncull, t("还没过片", "Not culled yet"),
                         self._go_uncull))
        if n_new:
            rows.append((int(n_new),
                         t("常用目录有新照片", "New photos in watched folders"),
                         lambda: self.win.switch_to("import")))
        if not rows:
            return
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("homeSection", "todo")
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)
        hl = QLabel(t("待办", "To-do"))
        hl.setObjectName("CardTitle")
        v.addWidget(hl)
        for n, label, fn in rows:
            row = QHBoxLayout()
            row.setSpacing(10)
            num = QLabel(str(n))
            num.setStyleSheet(f"font-size:20px;font-weight:800;"
                              f"color:{theme.BLUE};min-width:44px;"
                              "background:transparent;")
            row.addWidget(num)
            lab = QLabel(label)
            lab.setStyleSheet(f"font-size:14px;color:{theme.LABEL};"
                              "background:transparent;")
            row.addWidget(lab)
            row.addStretch(1)
            go = QPushButton(t("查看 ›", "View ›"))
            go.setObjectName("Link")     # 与「查看全部 ›」同款
            go.setCursor(Qt.CursorShape.PointingHandCursor)
            go.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(go)
            host = QWidget()
            host.setLayout(row)
            v.addWidget(host)
        self.content_lay.addWidget(card)

    def _go_adoptable(self):
        """看待采纳建议星照片: 时间线「有建议星未采纳」筛选。"""
        fn = getattr(self.win, "show_timeline_filtered", None)
        if callable(fn):
            fn(suggest=True)
        else:
            self.win.switch_to("timeline")

    def _go_backfill(self):
        """待补算建议星: 切到设置页并弹涉及数量确认(确认后后台补算)."""
        self.win.switch_to("settings")
        sp = self.win.pages.get("settings") if hasattr(
            self.win, "pages") else None
        fn = getattr(sp, "prompt_auto_rating_backfill", None)
        if callable(fn):
            fn()

    def _go_pending(self):
        """看待定照片: 主窗口有筛选跳转接口就用之(WP-Q2)。"""
        fn = getattr(self.win, "show_timeline_filtered", None)
        if callable(fn):
            fn(pick="pending")
        else:
            self.win.switch_to("timeline")

    def _go_uncull(self):
        """看还没过片(未评星且未标)的照片。"""
        fn = getattr(self.win, "show_timeline_filtered", None)
        if callable(fn):
            fn(rating="none", pick="none")
        else:
            self.win.switch_to("timeline")

    # ---------- 每日一鸟 ----------
    def _daily_card(self):
        card = daily_bird_card(self.lib, self.win)
        if card is not None:
            card.setProperty("homeSection", "daily")
            self.content_lay.addWidget(card)

    # ---------- 最近导入 ----------
    def _recent_card(self):
        row = self.lib.conn.execute(
            "SELECT id, created_at FROM batches ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return
        # P1-7: 先取整批(显示顺序=最新在前、id 降序)再截前 8 张做缩略图,
        # 点开/「查看全部」都带完整批次, 不再用循环里逐张 append 的半截 ids
        # (旧实现第一张点开只有 1/1、后面的回看不了更新的照片)。
        batch_rows = self.lib.conn.execute(
            "SELECT p.id, p.path FROM photos p WHERE p.batch_id=? "
            "ORDER BY p.id DESC", (row["id"],)).fetchall()
        if not batch_rows:
            return
        phs = batch_rows[:8]
        batch_ids = [ph["id"] for ph in batch_rows]
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("homeSection", "recent")
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)
        head = QHBoxLayout()
        hl = QLabel(t("最近导入", "Recent imports"))
        hl.setObjectName("CardTitle")
        head.addWidget(hl)
        head.addStretch(1)
        cnt = len(batch_ids)
        when = (row["created_at"] or "")[:16]
        info = QLabel(t(f"{cnt} 张 · {when}", f"{cnt} photos · {when}"))
        info.setObjectName("Hint")
        head.addWidget(info)
        seeall = QPushButton(t("查看全部 ›", "See all ›"))
        seeall.setObjectName("Link")     # 与别处的"查看 ›"同款(原是灰色实心钮)
        seeall.setCursor(Qt.CursorShape.PointingHandCursor)
        # P1-7: 「查看全部」用整批 ID 打开查看器(从最新一张起), 不再只跳
        # 时间线丢掉批次上下文(时间线无批次筛选能力, 查看器可直接翻完整批)。
        seeall.clicked.connect(
            lambda _=False, p_id=batch_ids[0], i2=list(batch_ids):
            self._open(p_id, i2))
        head.addWidget(seeall)
        v.addLayout(head)
        # 缩略图行可换行(窄窗口下 8 张排不下时折到第二行, 不再撑出横向滚动条)
        thumbs = FlowLayout(spacing=8, compact_hint=True)
        for ph in phs:
            # 整图可见+圆角(与照片网格同规则); 原来硬裁 4:3 直角
            box = RoundedThumb(QSize(96, 72), cover=False, radius=8)
            box.setCursor(Qt.CursorShape.PointingHandCursor)
            r = self.lib.conn.execute(
                "SELECT file_hash FROM photos WHERE id=?", (ph["id"],)).fetchone()
            if r and ph["path"]:
                tp = cached_thumbnail(self.lib.root, r["file_hash"], 192) \
                    or ensure_thumbnail(self.lib.root, ph["path"],
                                        r["file_hash"], 192)
                if tp:
                    pm = QPixmap(str(tp))
                    if not pm.isNull():
                        box.set_pixmap(pm)
            box.mousePressEvent = lambda e, p_id=ph["id"], i2=list(batch_ids): \
                self._open(p_id, i2)
            thumbs.addWidget(box)
        thumbs.invalidate()
        v.addLayout(thumbs)
        self.content_lay.addWidget(card)

    def _open(self, photo_id: int, ids: list[int]):
        from .viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, photo_id, ids,
                          owner=self.win, on_closed=self.refresh)

    # ---------- 快速入口 ----------
    # P2-1: 原「快速开始」胶囊墙(时间线/查重/导出/记录中心/静态站)与侧栏、
    # 时间线「工具 ▾」完全重复, 已删除; 主按钮「打开时间线/导入照片」并入
    # 顶部「下一步」卡, 待复核等计数在「待办」卡与侧栏。
    # 档案统计移入观鸟生涯总览/作品集页(原档案速览卡已删除)。
