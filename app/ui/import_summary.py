# -*- coding: utf-8 -*-
"""导入小结对话框(WP-T T4, 2026-12-13): 一批导入+识别收尾后告诉用户收获。

数字: 导入张数 / 识别出的鸟种数(批内主鸟记录rank=1涉及的鸟种) /
待复核张数(批内) / 没识别出鸟的张数(批内无任何识别记录的照片)。
生涯新种: 批内出现的鸟种中, 全库该鸟种的主鸟记录全部落在这批里的
——即这批带来了它的首见; 库里已有该种、这次补了张更早日期的照片时
首见日期提前但不算新种(规格验收 A/B/C/D 场景)。
其余小结查询 SQL 写在本文件; 待复核计数统一复用 db.review_pending_counts,
与导航/首页/状态栏同口径(全 rank, 照片数按张去重)。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ..i18n import sname, t
from ..media import cached_thumbnail, ensure_thumbnail
from .. import theme


class ImportSummaryDialog(QDialog):
    """数字卡 + 生涯新种列表(中文名/首见日期/缩略图); 按钮按需出现。"""

    def __init__(self, lib, batch_id: int, new_ids=None, win=None,
                 parent=None, stats: dict | None = None,
                 rating_result: dict | None = None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self.batch_id = batch_id
        self.stats = dict(stats or {})
        self.rating_result = (dict(rating_result)
                              if isinstance(rating_result, dict) else None)
        # WP-CARD: 「生成今日收获卡」用的这批照片 id(调用方没给就按批次兜底)
        self.new_ids = list(new_ids) if new_ids else []
        self.day_card_date = self._latest_day()
        self.setWindowTitle(t("导入小结", "Import summary"))
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.resize(520, 440)

        nums = self._numbers(batch_id)
        self.n_photos = nums["photos"]
        self.n_species = nums["species"]
        self.n_pending = nums["pending"]
        self.n_nobird = nums["nobird"]
        self.lifers = self._life_species(batch_id)
        self.cheer = None
        self.b_review = None
        self.b_cull = None
        self.adoptable_n = self._adoptable_count()
        self.auto_status, self.auto_hint_text = self._auto_rating_status()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)

        # 生涯新种非空时顶部加庆祝文案
        if self.lifers:
            self.cheer = QLabel(t(
                f"恭喜！这批照片带来了 {len(self.lifers)} 个生涯新种。",
                f"Congratulations — this batch added {len(self.lifers)} "
                "life species."))
            self.cheer.setWordWrap(True)
            self.cheer.setStyleSheet(f"font-size:14px;font-weight:700;"
                                     f"color:{theme.LABEL};background:transparent;")
            lay.addWidget(self.cheer)

        # 数字卡(2×2)
        card = QFrame()
        card.setObjectName("Card")
        g = QGridLayout(card)
        g.setContentsMargins(14, 10, 14, 10)
        g.setHorizontalSpacing(24)
        g.setVerticalSpacing(8)
        rows = [
            (t("导入张数", "Photos imported"), self.n_photos),
            (t("识别出鸟种", "Species identified"), self.n_species),
            (t("待复核", "Pending review"), self.n_pending),
            (t("没识别出鸟", "No bird detected"), self.n_nobird),
        ]
        for i, (lab, val) in enumerate(rows):
            l1 = QLabel(lab)
            l1.setStyleSheet(f"font-size:13px;color:{theme.LABEL_2};"
                             "background:transparent;")
            l2 = QLabel(str(val))
            l2.setStyleSheet(f"font-size:18px;font-weight:700;"
                             f"color:{theme.LABEL};background:transparent;")
            g.addWidget(l1, i // 2, (i % 2) * 2)
            g.addWidget(l2, i // 2, (i % 2) * 2 + 1)
        lay.addWidget(card)

        # 自动评星(SuperPicky V2, D8): 按批次完整结果区分完整成功/部分成功/
        # 未完成/模型不可用/失败, 模型缺失或部分失败绝不显示「全部成功」;
        # 不覆盖人工星 rating, 采纳只写 1–3★
        self.auto_hint = QLabel(self.auto_hint_text)
        self.auto_hint.setObjectName("Hint")
        self.auto_hint.setWordWrap(True)
        lay.addWidget(self.auto_hint)

        # 导入失败/警告/纯RAW跳过明细(IMP-004 / 拍板 6.3)；没有则不加控件
        issue_lines = []
        for it in (self.stats.get("failures") or [])[:8]:
            issue_lines.append(t(
                f"未入库：{it.get('path', '')}（{it.get('stage', '')}：{it.get('reason') or it.get('error', '')}）",
                f"Failed: {it.get('path', '')} ({it.get('stage', '')}: {it.get('reason') or it.get('error', '')})"))
        for it in (self.stats.get("warnings") or [])[:8]:
            issue_lines.append(t(
                f"已入库后处理警告：{it.get('path', '')}（{it.get('stage', '')}：{it.get('reason') or it.get('error', '')}）",
                f"Post-import warning: {it.get('path', '')} ({it.get('stage', '')}: {it.get('reason') or it.get('error', '')})"))
        for p in (self.stats.get("pure_raw_skipped") or [])[:8]:
            issue_lines.append(t(
                f"纯 RAW 未入库（请用临时识别或先导出 JPG）：{p}",
                f"Pure RAW not cataloged (use Temporary ID or export JPG first): {p}"))
        if issue_lines:
            total = (len(self.stats.get("failures") or [])
                     + len(self.stats.get("warnings") or [])
                     + len(self.stats.get("pure_raw_skipped") or []))
            if total > len(issue_lines):
                issue_lines.append(t(f"…另有 {total - len(issue_lines)} 条",
                                     f"...and {total - len(issue_lines)} more"))
            self.issue_label = QLabel("\n".join(issue_lines))
            self.issue_label.setObjectName("Hint")
            self.issue_label.setWordWrap(True)
            self.issue_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(self.issue_label)

        # 生涯新种
        lab = QLabel(t("生涯新种", "Life species"))
        lab.setStyleSheet(f"font-size:14px;font-weight:700;"
                          f"color:{theme.LABEL};background:transparent;")
        lay.addWidget(lab)
        self.lifer_scroll = None
        if self.lifers:
            # V03: 首见鸟种列表放进限高滚动区(最大 260px); 条数 ≤ 5 时
            # 行高总计 ≤ 260, 不出现滚动条
            host = QWidget()
            hv = QVBoxLayout(host)
            hv.setContentsMargins(0, 0, 0, 0)
            hv.setSpacing(0)
            row_hs = []
            for it in self.lifers:
                rw = self._lifer_row(it)
                hv.addWidget(rw)
                row_hs.append(max(1, rw.sizeHint().height()))
            content_h = sum(row_hs) or 1
            self.lifer_scroll = QScrollArea()
            self.lifer_scroll.setWidgetResizable(True)
            self.lifer_scroll.setFrameShape(QFrame.NoFrame)
            self.lifer_scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.lifer_scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.lifer_scroll.setWidget(host)
            self.lifer_scroll.setMaximumHeight(260)
            self.lifer_scroll.setFixedHeight(min(260, content_h))
            lay.addWidget(self.lifer_scroll)
        else:
            empty = QLabel(t("这次没有新的生涯鸟种",
                             "No new life species this time"))
            empty.setStyleSheet(f"font-size:13px;color:{theme.LABEL_2};"
                                "background:transparent;")
            lay.addWidget(empty)
        lay.addStretch(1)

        # 「导入识别完成后直接进入过片」勾选(写入设置, 导入页同名勾选
        # 与它双向同步; 勾上后本批识别收尾不再弹小结, 直接进过片)。
        # 英文文案不带「&」——QCheckBox 同样把裸&当助记符吞掉
        self.chk_auto_cull = QCheckBox(
            t("导入识别完成后直接进入过片",
              "Go straight to culling after import and ID"))
        self.chk_auto_cull.setChecked(
            self.lib.get_setting("auto_cull_after_import", "0") == "1")
        self.chk_auto_cull.toggled.connect(
            lambda on: self.lib.set_setting(
                "auto_cull_after_import", "1" if on else "0"))
        lay.addWidget(self.chk_auto_cull)

        # 按钮: 「生成今日收获卡」在最前(WP-CARD, 点了小结不关);
        # 「过片打星…」关小结直接对本批过片(本批没有照片时不出现);
        # 「去待复核」仅在本批有待复核时出现(有待复核时它保持主按钮,
        # 没有时主按钮让给「过片打星…」)
        btns = QHBoxLayout()
        self.b_adopt = QPushButton(t("一键采纳建议星级",
                                     "Adopt suggested stars"))
        self.b_adopt.setCursor(Qt.PointingHandCursor)
        self.b_adopt.setEnabled(self.adoptable_n > 0)
        if self.adoptable_n <= 0:
            self.b_adopt.setToolTip(t(
                "这一批没有可采纳的建议星（仅采纳 1–3★ 且尚未人工打星的照片）",
                "No suggested stars to adopt in this batch (only 1–3★ "
                "unrated photos are adopted)"))
        self.b_adopt.clicked.connect(self._adopt_auto_rating)
        btns.addWidget(self.b_adopt)
        btns.addStretch(1)
        self.b_daycard = QPushButton(t("生成今日收获卡",
                                       "Create day's haul card"))
        self.b_daycard.setCursor(Qt.PointingHandCursor)
        self.b_daycard.clicked.connect(self._open_day_card)
        btns.addWidget(self.b_daycard)
        if self._cull_ids():
            # 英文用「&&」转义: 裸&会被Qt当助记符吞掉(截图实测渲染成
            # "Cull rate…"), 两个&&才显示一个字面&
            self.b_cull = QPushButton(t("过片打星…", "Cull && rate…"))
            self.b_cull.setCursor(Qt.PointingHandCursor)
            if not self.n_pending:
                self.b_cull.setObjectName("Primary")
            self.b_cull.clicked.connect(self._open_cull)
            btns.addWidget(self.b_cull)
        if self.n_pending:
            self.b_review = QPushButton(t("去待复核", "Go to pending review"))
            self.b_review.setObjectName("Primary")
            self.b_review.setCursor(Qt.PointingHandCursor)
            self.b_review.clicked.connect(self._go_review)
            btns.addWidget(self.b_review)
        b_ok = QPushButton(t("完成", "Done"))
        b_ok.setCursor(Qt.PointingHandCursor)
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_ok)
        lay.addLayout(btns)
        # 尺寸跟着内容走: 520×440 只是起步值, 布局建完按 sizeHint 放大
        # (EN 四个按钮更宽, 固定 520 会把底排挤紧); 最小宽度兜底保证
        # 底排按钮在两种语言下都不截断
        hint = self.layout().sizeHint()
        new_h = max(440, hint.height() + 8)
        # V03: 总高夹上限 可用屏幕高 − 80(首见鸟种多时靠列表滚动)
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            avail_h = scr.availableGeometry().height()
            if avail_h > 0:
                new_h = min(new_h, max(200, avail_h - 80))
        self.resize(max(520, hint.width() + 8), new_h)
        self.setMinimumWidth(430)

    # ---------- 自动评星(建议星 / 一键采纳 / 批次状态) ----------
    def _batch_rating_counts(self) -> tuple[int, int]:
        """本批非视频照片总数 / 已写入建议星或明确未评估(低置信)的张数
        (DB 兜底口径; P1-1: 低置信 auto_rating=NULL 属完成态, 不算未完成)。"""
        try:
            if self.batch_id:
                row = self.lib.conn.execute(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN auto_rating IS NOT NULL "
                    "OR auto_reason='low_confidence' THEN 1 ELSE 0 END) "
                    "AS rated FROM photos WHERE batch_id=? "
                    "AND IFNULL(is_video,0)=0", (self.batch_id,)).fetchone()
            elif self.new_ids:
                marks = ",".join("?" * len(self.new_ids))
                row = self.lib.conn.execute(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN auto_rating IS NOT NULL "
                    "OR auto_reason='low_confidence' THEN 1 ELSE 0 END) "
                    f"AS rated FROM photos WHERE id IN ({marks}) "
                    "AND IFNULL(is_video,0)=0", list(self.new_ids)).fetchone()
            else:
                return 0, 0
            if not row:
                return 0, 0
            return int(row["total"] or 0), int(row["rated"] or 0)
        except Exception:
            return 0, 0

    @staticmethod
    def _rating_detail(res: dict) -> str:
        """把批次结果里的失败/未完成原因拼成短文案。"""
        if not isinstance(res, dict):
            return ""
        parts: list[str] = []
        if res.get("missing_model"):
            parts.append(t("关键点模型缺失或不完整",
                           "keypoint model missing/incomplete"))
        if res.get("model_error"):
            parts.append(t(f"关键点模型加载失败：{res['model_error']}",
                           f"keypoint model failed to load: "
                           f"{res['model_error']}"))
        if res.get("missing_aesthetic"):
            parts.append(t("美学模型缺失或不完整",
                           "aesthetic model missing/incomplete"))
        if res.get("aesthetic_error"):
            parts.append(t(f"美学模型加载失败：{res['aesthetic_error']}",
                           f"aesthetic model failed to load: "
                           f"{res['aesthetic_error']}"))
        for key, zh, en in (
                ("detection_failed", "关键点/图像推理失败",
                 "keypoint/image inference failure"),
                ("incomplete_metrics", "指标不完整",
                 "incomplete metrics"),
                ("not_recognized", "尚未完成识别",
                 "recognition not finished"),
                ("recognition_failed", "识别失败",
                 "recognition failed"),
                ("result_incomplete", "识别结果不完整",
                 "incomplete recognition result"),
                ("deferred", "等待批次指标补齐后再定星",
                 "awaiting complete batch metrics")):
            try:
                n = int(res.get(key) or 0)
            except (TypeError, ValueError):
                n = 0
            if n:
                parts.append(t(f"{zh} {n} 张", f"{en}: {n}"))
        if res.get("stopped"):
            parts.append(t("已停止", "stopped"))
        return "；".join(parts)

    def _auto_rating_status(self) -> tuple[str, str]:
        """返回 (状态码, 提示文案): complete/partial/incomplete/
        model_unavailable/failed/empty; 模型缺失或部分失败不报全部成功。"""
        res = self.rating_result
        total_db, rated_db = self._batch_rating_counts()
        complete_text = t(
            "已自动评定星级，请自行确认修改",
            "Star ratings were assigned automatically — please review and "
            "adjust")
        if res is not None:
            status = str(res.get("status") or "")
            err = str(res.get("error") or "")
            if status == "failed" or err:
                return "failed", t(
                    f"自动评星失败：{err or '未知错误'}（未写入正式星级）",
                    f"Auto-rating failed: {err or 'unknown error'} "
                    "(no formal ratings were written)")
            if status == "empty" and total_db == 0:
                return "empty", t(
                    "本批没有需要自动评星的照片",
                    "No photos in this batch need auto-rating")
            try:
                total_r = int(res.get("total") or 0)
            except (TypeError, ValueError):
                total_r = 0
            try:
                ok_run = int(res.get("ok") or 0)
            except (TypeError, ValueError):
                ok_run = 0
            # 正常路径以 DB 为准; 纯 UI/结果直传(DB 尚未写入)时回退结果计数
            total = total_db if total_db > 0 else total_r
            rated = rated_db if rated_db > 0 else ok_run
            detail = self._rating_detail(res)
            model_issue = bool(
                res.get("missing_model") or res.get("missing_aesthetic")
                or res.get("model_error") or res.get("aesthetic_error"))
            if status == "complete" and not model_issue and \
                    (total == 0 or rated >= total):
                return "complete", complete_text
            remaining = max(0, total - rated)
            if rated > 0 and remaining > 0:
                extra = t(f"（{detail}）", f" ({detail})") if detail else ""
                return "partial", t(
                    f"部分照片已自动评定星级：{rated}/{total} 张已写入"
                    f"建议星，{remaining} 张未完成{extra}；未完成的可稍后重试",
                    f"Some photos were auto-rated: {rated}/{total} "
                    f"done, {remaining} not completed{extra}; you can retry "
                    "later")
            if model_issue and rated == 0:
                why = detail or t("模型不可用", "model unavailable")
                return "model_unavailable", t(
                    f"自动评星未完成：模型不可用（{why}），未写入正式星级；"
                    "请检查模型文件后重试",
                    f"Auto-rating incomplete: model unavailable ({why}); no "
                    "formal ratings were written — check the model files and "
                    "retry")
            if rated > 0 and remaining == 0:
                if model_issue:
                    why = detail or t("模型不可用", "model unavailable")
                    return "partial", t(
                        f"已写入建议星 {rated}/{total} 张，但模型不可用"
                        f"（{why}），请检查模型文件",
                        f"Suggested stars were written for {rated}/"
                        f"{total} photos, but the model is unavailable "
                        f"({why}); check the model files")
                return "complete", complete_text
            if res.get("stopped"):
                extra = t(f"（{detail}）", f" ({detail})") if detail else ""
                return "incomplete", t(
                    f"自动评星已停止{extra}，暂未写入正式星级，可稍后重试",
                    f"Auto-rating stopped{extra}; no formal ratings were "
                    "written — you can retry later")
            why = detail or t("存在未完成照片", "some photos incomplete")
            return "incomplete", t(
                f"自动评星未完成（{why}）：暂未冻结最终评分，可稍后重试",
                f"Auto-rating incomplete ({why}); final ratings are not "
                "frozen yet — you can retry later")
        # 旧调用/未传批次结果: 按 DB 状态判断, 不无条件报全部成功
        if total_db == 0:
            return "empty", complete_text
        if rated_db >= total_db:
            return "complete", complete_text
        if rated_db > 0:
            return "partial", t(
                f"部分照片已自动评定星级：{rated_db}/{total_db} 张已完成，"
                f"{total_db - rated_db} 张未完成；可稍后重试",
                f"Some photos were auto-rated: {rated_db}/{total_db} done, "
                f"{total_db - rated_db} not completed; you can retry later")
        return "incomplete", t(
            "自动评星未完成：暂未写入正式星级，可稍后重试",
            "Auto-rating incomplete: no formal ratings were written yet — "
            "you can retry later")

    def _adoptable_count(self) -> int:
        try:
            if self.batch_id:
                return len(self.lib.adoptable_auto_rating_ids(
                    batch_id=self.batch_id))
            if self.new_ids:
                return len(self.lib.adoptable_auto_rating_ids(
                    photo_ids=self.new_ids))
            return 0
        except Exception:
            return 0

    def _recheck_before_adopt(self) -> bool:
        """操作时再校验: 采纳前一键前重查当前可采纳数(不依赖打开小结时快照)。"""
        self.adoptable_n = self._adoptable_count()
        self.b_adopt.setEnabled(self.adoptable_n > 0)
        return self.adoptable_n > 0

    def _adopt_auto_rating(self):
        """一键采纳本批建议星: auto_rating 1–3 → 写 rating, -1/0 不写;
        只填尚未人工打星的照片, 不覆盖人工星。点击时先重查可采纳状态。"""
        if not self._recheck_before_adopt():
            self.auto_hint.setText(t(
                "当前没有可采纳的建议星（可能已在其它窗口处理）",
                "No suggested stars left to adopt (may have been handled "
                "in another window)"))
            return
        try:
            if self.batch_id:
                n = self.lib.adopt_auto_rating(batch_id=self.batch_id)
            elif self.new_ids:
                n = self.lib.adopt_auto_rating(photo_ids=self.new_ids)
            else:
                n = 0
        except Exception as exc:
            self.auto_hint.setText(t(
                f"采纳建议星失败：{exc}（未修改任何照片）",
                f"Could not adopt suggested stars: {exc} (nothing changed)"))
            return
        self.adoptable_n = self._adoptable_count()
        self.b_adopt.setEnabled(self.adoptable_n > 0)
        if n:
            self.auto_hint.setText(t(
                f"已采纳 {n} 张建议星级，可继续手动修改",
                f"Adopted suggested stars for {n} photo(s); you can still "
                "adjust them manually"))
        if self.win is not None and hasattr(self.win, "library_changed"):
            try:
                self.win.library_changed.emit()
            except Exception:
                pass

    # ---------- 小结查询(SQL写在本文件, 不动 app/db.py) ----------
    def _latest_day(self) -> str | None:
        """这批照片里最晚的拍摄日(今日收获卡的日期): 优先按 new_ids,
        调用方没给(旧调用)退回整批; 都查不到给 None。"""
        q = self.lib.conn.execute
        if self.new_ids:
            marks = ",".join("?" * len(self.new_ids))
            r = q(f"SELECT MAX(substr(COALESCE(e.dt_original, p.added_at),"
                  f"1,10)) d FROM photos p LEFT JOIN exif e "
                  f"ON e.photo_id=p.id WHERE p.id IN ({marks})",
                  self.new_ids).fetchone()
        else:
            r = q("SELECT MAX(substr(COALESCE(e.dt_original, p.added_at),"
                  "1,10)) d FROM photos p LEFT JOIN exif e "
                  "ON e.photo_id=p.id WHERE p.batch_id=?",
                  (self.batch_id,)).fetchone()
        return r["d"] if r and r["d"] else None

    def _numbers(self, batch_id: int) -> dict:
        """导入张数/鸟种数/待复核张数/没识别出鸟的张数(都以这批为准)。"""
        q = self.lib.conn.execute
        photos = q("SELECT COUNT(*) FROM photos WHERE batch_id=?",
                   (batch_id,)).fetchone()[0]
        # 主鸟记录(rank=1)涉及的鸟种; 用 eff_code 让人工纠正后的鸟种算数
        species = q("SELECT COUNT(DISTINCT vr.eff_code) FROM v_records vr "
                    "JOIN photos p ON p.id=vr.photo_id "
                    "WHERE p.batch_id=? AND vr.rank=1",
                    (batch_id,)).fetchone()[0]
        # 待复核口径统一走 db.review_pending_counts(全 rank, 照片数),
        # 与导航角标/首页/状态栏同源; 限定本批
        pending = self.lib.review_pending_counts(batch_id=batch_id)["photos"]
        nobird = q("SELECT COUNT(*) FROM photos p WHERE p.batch_id=? AND "
                   "NOT EXISTS (SELECT 1 FROM records r WHERE r.photo_id=p.id)",
                   (batch_id,)).fetchone()[0]
        return {"photos": photos, "species": species,
                "pending": pending, "nobird": nobird}

    def _life_species(self, batch_id: int) -> list[dict]:
        """生涯新种: 批内(rank=1)鸟种里, 全库该种的主鸟记录全部落在这批
        的 → 这批带来了它的首见。按首见日期升序返回。"""
        q = self.lib.conn.execute
        codes = [r["code"] for r in q(
            "SELECT DISTINCT vr.eff_code code FROM v_records vr "
            "JOIN photos p ON p.id=vr.photo_id "
            "WHERE p.batch_id=? AND vr.rank=1", (batch_id,)).fetchall()]
        out = []
        for code in codes:
            r = q("SELECT s.cn cn, s.en en, MIN(vr.taken_at) first_seen, "
                  "SUM(CASE WHEN (p.batch_id IS NULL OR p.batch_id<>?) "
                  "THEN 1 ELSE 0 END) outside "
                  "FROM v_records vr JOIN photos p ON p.id=vr.photo_id "
                  "JOIN species s ON s.code=vr.eff_code "
                  "WHERE vr.eff_code=? AND vr.rank=1",
                  (batch_id, code)).fetchone()
            if not r or (r["outside"] or 0):
                continue   # 这批之外还有该种 → 不是本批首见
            ph = q("SELECT p.path path, p.file_hash h FROM v_records vr "
                   "JOIN photos p ON p.id=vr.photo_id "
                   "WHERE vr.eff_code=? AND vr.rank=1 "
                   "ORDER BY vr.taken_at LIMIT 1", (code,)).fetchone()
            out.append({"code": code, "cn": r["cn"], "en": r["en"],
                        "first_seen": r["first_seen"] or "",
                        "path": ph["path"] if ph else "",
                        "file_hash": ph["h"] if ph else ""})
        out.sort(key=lambda d: d["first_seen"])
        return out

    # ---------- 界面 ----------
    def _lifer_row(self, it: dict) -> QFrame:
        row = QFrame()
        h = QHBoxLayout(row)
        # V03: 上下各 2(缩略图 48 + 4 = 52px/行), 5 行合计 260 恰好不滚
        h.setContentsMargins(0, 2, 0, 2)
        h.setSpacing(10)
        pic = QLabel()
        pm = self._thumb_pixmap(it["path"], it["file_hash"])
        if not pm.isNull():
            pic.setPixmap(pm.scaled(48, 48, Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation))
        else:
            pic.setFixedWidth(48)
        h.addWidget(pic)
        name = QLabel(sname(it["cn"], it["en"]))
        name.setStyleSheet(f"font-size:13px;color:{theme.LABEL};"
                           "background:transparent;")
        h.addWidget(name, 1)
        seen = QLabel(t(f"首见 {it['first_seen'][:10]}",
                        f"First seen {it['first_seen'][:10]}"))
        seen.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                           "background:transparent;")
        h.addWidget(seen)
        return row

    def _thumb_pixmap(self, path: str, fhash: str) -> QPixmap:
        """首见照片缩略图(96档缓存, 缺了现做; 文件也读不到就给空)。"""
        tp = cached_thumbnail(self.lib.root, fhash, 96) if fhash else None
        if tp is None and path:
            tp = ensure_thumbnail(self.lib.root, path, fhash, 96)
        if tp is not None:
            pm = QPixmap(str(tp))
            if not pm.isNull():
                return pm
        return QPixmap(path) if path else QPixmap()

    def _go_review(self):
        self.accept()
        if self.win is not None and hasattr(self.win, "switch_to"):
            self.win.switch_to("review")

    # ---------- 过片打星(2026-12-14): 小结一键进过片 ----------
    def _cull_ids(self) -> list[int]:
        """过片范围: 本批新入库的照片; 调用方没给 new_ids(旧调用)就
        按批次兜底, 再没有就空(按钮不出现)。"""
        if self.new_ids:
            return list(self.new_ids)
        return [r["id"] for r in self.lib.conn.execute(
            "SELECT id FROM photos WHERE batch_id=? ORDER BY id",
            (self.batch_id,)).fetchall()]

    def _open_cull(self):
        """关小结并直接对本批过片: 优先走时间线现成的 _open_cull(自动
        接线分享/收藏/导出并刷新发信号); 没有主窗口/时间线时就地构造
        兜底, 结束后发 library_changed 让各页跟上。"""
        ids = self._cull_ids()
        self.accept()
        tl = getattr(self.win, "timeline", None) if self.win else None
        if tl is None and hasattr(self.win, "pages"):
            tl = self.win.pages.get("timeline")
        if tl is not None and hasattr(tl, "_open_cull"):
            tl._open_cull(ids)
            return
        from .cull_dialog import CullDialog
        dlg = CullDialog(self.lib, self.win, ids,
                         parent=self.win or self.parent())
        dlg.exec()
        if self.win is not None and hasattr(self.win, "library_changed"):
            self.win.library_changed.emit()

    def _open_day_card(self):
        """在本小结之上再开今日收获卡(WP-CARD); 日期=这批最晚拍摄日,
        小结不关(收获卡关掉后回到小结继续看)。"""
        from .day_card_dialog import open_day_card_dialog
        open_day_card_dialog(self.lib, self.win, date=self.day_card_date,
                             parent=self)
