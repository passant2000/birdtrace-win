# -*- coding: utf-8 -*-
"""BT-PRIV-001 验证：静态站原子重建 + 唯一引用集清单 + 旧部署清理保护。

本地部分（可自动验证）：
  [1] build_site 独立临时目录构建后整体替换；输出文件集合 == 唯一引用集清单
  [2] 撤下照片重建：旧图/旧文件清除、用户原图不动、无残留 build/old 目录
  [3] 构建中断：旧站点逐字节不变、临时目录清理；swap 失败恢复旧站；
      两次 rename 间中断自动恢复
  [4] site_sync 清单只来自 gallery.json 引用集 + 固定外壳（遗留文件不进
      manifest）；引用缺失/gallery.json 损坏拒同步；普通目录兼容
  [5] 旧部署分类保护（当前/生产回滚/活动别名/最新分支/归属不明）+ 分页
      （假列表接口按 2026-12-19 真实约束收紧：per_page 上限 25、page>=1、
       result_info 五键、越界页空数组；含 ">25 会被拒" 反向用例）
  [6] deploy_folder 部署后清理（删除/失败/跳过）+ 状态持久化/撤下资产列表
Cloudflare 真实旧 URL/旧部署/CDN/浏览器缓存行为未验证（需真机，见报告）。
全部临时目录运行；不联网、不碰真实图库/真实 Cloudflare。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def photo_hash(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None


class _FakeConn:
    def __init__(self, owner):
        self.owner = owner

    def execute(self, sql, params=()):
        if "SELECT path, file_hash FROM photos" in sql:
            return _Rows([{"path": p, "file_hash": h}
                          for h, p in self.owner.photo_paths.items()])
        if "SUM(CASE" in sql:
            return _Rows([{"rej": 0, "pend": 0, "low": 0}])
        raise AssertionError("unexpected sql: " + sql)


def make_data(photos: list[dict]) -> dict:
    """photos: [{h, d, cn, en, sci}] -> site_data 所需最小结构。"""
    if not photos:
        return {
            "meta": {"photos": 0, "species": 0, "spots": 0, "years": 0,
                     "provinces": 0, "hero": None, "creator": "Tester",
                     "site_title": "Test Site", "tagline": "",
                     "excluded_species": 0},
            "species": [], "months": [], "days": [], "regions": [],
            "tags": [], "collections": [], "years": [], "featured": [],
            "about": {}, "photos_by_h": {},
        }
    first = photos[0]
    sp_photos = [{"h": p["h"], "d": p["d"], "r": 4, "k": 1, "w": 64,
                  "ht": 48, "ex": 1} for p in photos]
    species = [{
        "code": "testus1", "cn": first.get("cn", "测试鸟"),
        "en": first.get("en", "Test Bird"),
        "sci": first.get("sci", "Testus avis"),
        "family": "Testidae", "order": "Passeriformes", "iucn": "LC",
        "py": "ceshiniao", "ini": "csn", "cat": "other",
        "count": len(photos), "first": first["d"], "last": first["d"],
        "regions": [], "rarity_tier": None, "rarity_score": None,
        "rarity_region": None, "months": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        "best": first["h"], "curated": 0, "photos": sp_photos,
    }]
    ym = first["d"][:7]
    months = [{"ym": ym, "n": len(photos), "ns": 1,
               "photos": [{"h": p["h"], "d": p["d"],
                           "cn": p.get("cn", "测试鸟"),
                           "en": p.get("en", "Test Bird")}
                          for p in photos]}]
    pbh = {}
    for i, p in enumerate(photos):
        pbh[p["h"]] = {"h": p["h"], "cn": p.get("cn", "测试鸟"),
                       "en": p.get("en", "Test Bird"),
                       "code": "testus1", "d": p["d"],
                       "big": 1 if i == 0 else 0}
    return {
        "meta": {"photos": len(photos), "species": 1, "spots": 0,
                 "years": 1, "provinces": 0,
                 "hero": {"h": first["h"], "fx": 0.5, "fy": 0.5,
                          "cn": first.get("cn", "测试鸟"),
                          "en": first.get("en", "Test Bird"),
                          "date": first["d"]},
                 "creator": "Tester", "site_title": "Test Site",
                 "tagline": "", "excluded_species": 0},
        "species": species, "months": months, "days": [], "regions": [],
        "tags": [], "collections": [], "years": [], "featured": [],
        "about": {}, "photos_by_h": pbh,
    }


class FakeSitelib:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = {}
        self.photo_paths: dict[str, str] = {}
        self.data: dict = make_data([])
        self.conn = _FakeConn(self)

    def get_setting(self, k, default=""):
        return self.store.get(k, default)

    def set_setting(self, k, v):
        self.store[k] = v

    def site_data(self):
        return json.loads(json.dumps(self.data))

    def lifers(self):
        return []


def tree_snapshot(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def make_img(path: Path, color):
    from PIL import Image
    Image.new("RGB", (96, 64), color).save(path, "JPEG", quality=82)
    return path


def reject_list_options(page: int, per_page: int, sync_mod):
    """假部署列表接口按 2026-12-19 真实接口实测约束拒绝非法参数：
    per_page 上限 25、page>=1，越界一律 400 / cf 8000024 / 消息原文一致
    （cf_list_probe.py 取证；故意硬编码 25 而不引用 sync.DEPLOY_PAGE_SIZE，
    防止以后有人把常量调大后假接口照样全绿）。"""
    if per_page > 25 or page < 1:
        raise sync_mod.SyncError(
            "Invalid list options provided. Review the `page` or "
            "`per_page` parameter.", status=400, cf_code=8000024)


def real_list_envelope(items: list, page: int, per_page: int) -> dict:
    """按 2026-12-19 实测的真实语义组部署列表信封：result_info 五键
    page/per_page/count/total_count/total_pages；越界页 200 + 空数组
    （total_pages 保持按 total_count 计算，与实测 page=99 行为一致）。"""
    start = (page - 1) * per_page
    chunk = items[start:start + per_page]
    return {"result": chunk,
            "result_info": {"page": page, "per_page": per_page,
                            "count": len(chunk), "total_count": len(items),
                            "total_pages": max(1, -(-len(items) // per_page))}}


def main() -> int:
    from app.core import static_site as ss
    from app.core import site_sync as sync

    td = Path(tempfile.mkdtemp(prefix="bt_b6_priv_"))
    try:
        # ---------- [1] 原子重建 + 唯一引用集 ----------
        print("[1] build_site 原子重建 + 唯一引用集清单")
        src = td / "src"
        src.mkdir()
        img1 = make_img(src / "a.jpg", (120, 30, 30))
        img2 = make_img(src / "b.jpg", (30, 120, 30))
        h1, h2 = photo_hash("a"), photo_hash("b")
        lib = FakeSitelib(td / "lib")
        lib.photo_paths = {h1: str(img1), h2: str(img2)}
        lib.data = make_data([
            {"h": h1, "d": "2026-05-20", "cn": "测试鸟", "en": "Test Bird"},
            {"h": h2, "d": "2026-06-01", "cn": "测试鸟", "en": "Test Bird"},
        ])
        dest = td / "site"
        ret = ss.build_site(lib, dest)
        actual = {p.relative_to(dest).as_posix()
                  for p in dest.rglob("*") if p.is_file()}
        check(ret.get("manifest_files") and set(ret["manifest_files"]) == actual,
              f"输出文件集合 == 唯一引用集清单({len(actual)} 文件)")
        check(ret.get("manifest_count") == len(actual), "manifest_count 一致")
        check((dest / "gallery.json").is_file()
              and (dest / "images" / f"{h1}.256.webp").is_file()
              and (dest / "images" / f"{h2}.1920.webp").is_file(),
              "gallery.json 与 256/1920 档图片生成")
        check(not list(td.glob(".site.build-*"))
              and not list(td.glob(".site.old-*")),
              "构建后无临时/旧目录残留")
        src_before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in (img1, img2)}
        check(all(hashlib.sha256(p.read_bytes()).hexdigest()
                  == src_before[p.name] for p in (img1, img2)),
              "用户原图未被修改")
        # 模拟旧站遗留文件
        (dest / "stale_old.jpg").write_bytes(b"stale")
        (dest / "images" / "deadbeef.256.webp").write_bytes(b"stale-img")

        # ---------- [2] 撤下照片重建清除旧图 ----------
        print("[2] 撤下照片重建 → 旧图/旧遗留文件清除")
        lib.photo_paths = {h1: str(img1)}
        lib.data = make_data([
            {"h": h1, "d": "2026-05-20", "cn": "测试鸟", "en": "Test Bird"},
        ])
        ret2 = ss.build_site(lib, dest)
        actual2 = {p.relative_to(dest).as_posix()
                   for p in dest.rglob("*") if p.is_file()}
        check(set(ret2["manifest_files"]) == actual2, "重建后文件集合==清单")
        check(not list(dest.rglob(f"{h2}.*")), "撤下照片所有档位旧图已清除")
        check(not (dest / "stale_old.jpg").exists()
              and not (dest / "images" / "deadbeef.256.webp").exists(),
              "旧站遗留文件不会残留")
        g2 = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))
        check(h2 not in g2.get("photos_by_h", {}), "数据中不再引用撤下照片")

        # ---------- [3] 构建中断/swap 失败/中断恢复 ----------
        print("[3] 构建中断保留旧站；swap 失败恢复；中断恢复")
        old_snap = tree_snapshot(dest)
        orig_render = ss._render_body

        def _boom(*a, **kw):
            raise RuntimeError("injected render failure")
        ss._render_body = _boom
        try:
            try:
                ss.build_site(lib, dest)
                check(False, "构建中断应抛错")
            except RuntimeError:
                check(True, "构建中断抛出异常")
        finally:
            ss._render_body = orig_render
        check(tree_snapshot(dest) == old_snap, "构建中断后旧站点逐文件不变")
        check(not list(td.glob(".site.build-*")), "中断后临时构建目录已清理")
        # swap 失败恢复旧站
        work_fail = td / ".inject_work"
        work_fail.mkdir()
        (work_fail / "new.txt").write_text("new", encoding="utf-8")
        (work_fail / ss.SITE_MARKER_NAME).write_text(
            json.dumps(ss._site_marker_doc()), encoding="utf-8")
        orig_rename = os.rename
        calls = {"n": 0}

        def flaky_rename(a, b):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("injected rename failure")
            return orig_rename(a, b)
        os.rename = flaky_rename
        try:
            try:
                ss._swap_site_dir(work_fail, dest)
                check(False, "swap 失败应抛错")
            except OSError:
                check(True, "swap 第二次 rename 失败抛错")
        finally:
            os.rename = orig_rename
        check(tree_snapshot(dest) == old_snap, "swap 失败后旧站点恢复")
        check(work_fail.is_dir(), "swap 失败时新构建目录仍保留供重试/清理")
        shutil.rmtree(work_fail, ignore_errors=True)
        # 中断恢复：dest 缺失而旧目录存在
        old_name = td / f".{dest.name}.old-deadbeef"
        os.rename(dest, old_name)
        ss._recover_interrupted_swap(dest)
        check(dest.is_dir() and tree_snapshot(dest) == old_snap,
              "两次 rename 间中断 → 自动恢复旧站点")
        check(not old_name.exists(), "恢复后清理旧目录")

        # ---------- [4] site_sync 引用集清单 ----------
        print("[4] site_sync 唯一引用集清单（忽略遗留文件/缺文件拒同步）")
        (dest / "images" / "leftover.256.webp").write_bytes(b"leftover")
        (dest / "legacy.html").write_text("legacy", encoding="utf-8")
        mf, files = sync.build_manifest(dest)
        rels = {f["rel"] for f in files}
        check("leftover.256.webp" not in {r.split("/")[-1] for r in rels}
              and "legacy.html" not in rels,
              "目录遗留文件不进入同步 manifest")
        check(set(mf) == {"/" + r for r in rels}, "manifest 键与文件列表一致")
        check(f"/images/{h1}.256.webp" in mf
              and f"/images/{h1}.1920.webp" in mf
              and "/index.html" in mf and "/style.css" in mf,
              "gallery 引用图片 + 固定外壳在 manifest 中")
        # 引用图片缺失 → 拒同步
        missing_img = dest / "images" / f"{h1}.1920.webp"
        saved = missing_img.read_bytes()
        missing_img.unlink()
        try:
            sync.build_manifest(dest)
            check(False, "引用图片缺失应拒同步")
        except sync.SyncError as e:
            check("缺少" in str(e) or "incomplete" in str(e),
                  f"引用图片缺失 → SyncError({str(e)[:40]})")
        missing_img.write_bytes(saved)
        # gallery.json 损坏 → 拒同步
        gpath = dest / "gallery.json"
        gsaved = gpath.read_bytes()
        gpath.write_text("{broken", encoding="utf-8")
        try:
            sync.build_manifest(dest)
            check(False, "gallery.json 损坏应拒同步")
        except sync.SyncError:
            check(True, "gallery.json 损坏 → SyncError")
        gpath.write_bytes(gsaved)
        # 普通目录（无 gallery.json）兼容 scan_folder
        plain = td / "plain"
        plain.mkdir()
        (plain / "x.html").write_text("x", encoding="utf-8")
        (plain / "y.txt").write_text("y", encoding="utf-8")
        mf_plain, files_plain = sync.build_manifest(plain)
        check(set(f["rel"] for f in files_plain) == {"x.html", "y.txt"}
              and set(mf_plain) == {"/x.html", "/y.txt"},
              "无 gallery.json 的普通目录保持遍历兼容")

        # ---------- [5] 旧部署分类保护 + 分页 ----------
        print("[5] 旧部署分类保护 + 分页")
        deps = [
            {"id": "new", "environment": "production", "url": "u-new",
             "created_on": "2026-12-16T10:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "main", "commit_hash": "c0"}}},
            {"id": "prodprev", "environment": "production", "url": "u-prev",
             "created_on": "2026-12-15T10:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "main", "commit_hash": "c1"}}},
            {"id": "prodold", "environment": "production", "url": "u-old",
             "created_on": "2026-12-14T10:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "main", "commit_hash": "c2"}}},
            {"id": "prev-latest", "environment": "preview",
             "url": "u-pl", "created_on": "2026-12-16T09:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat-a", "commit_hash": "c3"}}},
            {"id": "prev-old", "environment": "preview",
             "url": "u-po", "created_on": "2026-12-15T09:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat-a", "commit_hash": "c4"}}},
            {"id": "prev-aliased", "environment": "preview",
             "url": "u-pa", "aliases": ["https://feat-b.birdtrace.pages.dev"],
             "created_on": "2026-12-14T09:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat-b", "commit_hash": "c5"}}},
            {"id": "prev-aliased-old", "environment": "preview",
             "url": "u-pao", "aliases": ["https://x.birdtrace.pages.dev"],
             "created_on": "2026-12-13T09:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat-b", "commit_hash": "c6"}}},
            {"id": "prev-nodeploymeta", "environment": "preview",
             "url": "u-pn", "created_on": "2026-12-12T09:00:00Z"},
            {"id": "prev-weirdenv", "environment": "staging",
             "url": "u-pw", "created_on": "2026-12-11T09:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat-a", "commit_hash": "c7"}}},
            {"environment": "preview", "url": "u-noid"},
        ]
        plan = sync.plan_deployment_cleanup(deps, "new", "https://birdtrace.pages.dev")
        del_ids = {x["id"] for x in plan["delete"]}
        kept_by_id = {x["id"]: x["reason"] for x in plan["kept"]}
        unk_by_id = {x["id"]: x["reason"] for x in plan["unknown"]}
        check(del_ids == {"prev-old"},
              f"仅删除较旧且无别名的 preview 部署({sorted(del_ids)})")
        check("new" in kept_by_id and "prodprev" in kept_by_id,
              "当前生产部署 + 上一版回滚点保留")
        check("prodold" not in del_ids and unk_by_id.get(
            "prodold") == "extra_production",
              "更旧生产部署不自动删")
        check(kept_by_id.get("prev-latest") == "latest_branch_preview",
              "最新分支预览部署保留")
        check(kept_by_id.get("prev-aliased") == "active_alias"
              and kept_by_id.get("prev-aliased-old") == "active_alias",
              "带活动别名的预览部署不静默强删")
        check(unk_by_id.get("prev-nodeploymeta") == "missing_trigger_metadata"
              and unk_by_id.get("prev-weirdenv") == "unclassified_environment"
              and any(x["reason"] == "missing_id"
                      for x in plan["unknown"]),
              "归属不明部署不删除并记录原因")

        # 分页（假接口按真实约束收紧：per_page>25 / page<1 → 400/8000024；
        # result_info 五键按真实语义计算；越界页 200+空数组）
        calls = []
        all_deps = [
            {"id": "d1", "environment": "production"},
            {"id": "d2", "environment": "preview"},
            {"id": "d3", "environment": "preview"},
        ]

        def fake_api(method, path, token, **kw):
            calls.append((method, path, kw))
            m = re.search(r"/deployments\?page=(\d+)&per_page=(\d+)$", path)
            if method == "GET" and m:
                page, per_page = int(m.group(1)), int(m.group(2))
                reject_list_options(page, per_page, sync)
                return real_list_envelope(all_deps, page, per_page)
            raise AssertionError(path)
        orig_api = sync._api
        sync._api = fake_api
        try:
            all_items, pages = sync.list_all_deployments("acc", "tok", "proj",
                                                         per_page=2)
        finally:
            sync._api = orig_api
        check(pages == 2 and [x["id"] for x in all_items] == ["d1", "d2", "d3"],
              f"分页跟随 total_pages 取完({pages}, {[x['id'] for x in all_items]})")
        check(len(calls) == 2 and "page=1" in calls[0][1]
              and "page=2" in calls[1][1] and calls[0][2].get("raw") is True,
              "分页请求带 page/per_page 且读取 raw envelope")
        req_pp = [int(re.search(r"per_page=(\d+)", p).group(1))
                  for _m, p, _k in calls]
        check(bool(req_pp) and max(req_pp) <= 25,
              f"应用发出的列表请求 per_page≤25(实测 {req_pp})")
        # 反向用例：>25 会被假接口按真实约束拒绝（证明假接口真的在拒）
        sync._api = fake_api
        try:
            try:
                sync.list_deployments_page("acc", "tok", "proj", 1,
                                           per_page=26)
                check(False, "per_page=26 应被假接口拒绝")
            except sync.SyncError as e:
                check(e.status == 400 and e.cf_code == 8000024,
                      f"per_page=26 → 400/8000024(实测 {e.status}/"
                      f"{e.cf_code})")
            try:
                sync.list_deployments_page("acc", "tok", "proj", 0,
                                           per_page=10)
                check(False, "page=0 应被假接口拒绝")
            except sync.SyncError as e:
                check(e.status == 400 and e.cf_code == 8000024,
                      f"page=0 → 400/8000024(实测 {e.status}/{e.cf_code})")
        finally:
            sync._api = orig_api

        # ---------- [6] deploy_folder 清理 + 状态持久化 + 失败分类 ----------
        print("[6] deploy_folder 清理/状态持久化/删除失败分类")
        # RC1 整改: deploy_folder 现在会先 ensure_project(GET 项目) 并在
        # POST deployments 后轮询 GET deployments/{id}; 假接口同步补齐,
        # 断言语义不变。轮询常量调小避免真等。
        @contextmanager
        def fast_poll(interval=0.01, timeout=10.0):
            old = (sync.DEPLOY_POLL_INTERVAL_S, sync.DEPLOY_POLL_TIMEOUT_S)
            sync.DEPLOY_POLL_INTERVAL_S = interval
            sync.DEPLOY_POLL_TIMEOUT_S = timeout
            try:
                yield
            finally:
                sync.DEPLOY_POLL_INTERVAL_S, sync.DEPLOY_POLL_TIMEOUT_S = old

        acc, tok, proj = "acc1", "tok1", "birdtrace"
        site = td / "sync_site"
        (site / "images").mkdir(parents=True)
        (site / "index.html").write_text("<html>a</html>", encoding="utf-8")
        (site / "images" / "x.256.webp").write_bytes(b"img-a")
        api_calls = []
        dep_list = [
            {"id": "dep-new", "environment": "production",
             "url": "https://new.birdtrace.pages.dev",
             "created_on": "2026-12-16T12:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "main", "commit_hash": "cc0"}}},
            {"id": "dep-prod-prev", "environment": "production",
             "url": "https://prev.birdtrace.pages.dev",
             "created_on": "2026-12-15T12:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "main", "commit_hash": "cc1"}}},
            {"id": "dep-prev-old", "environment": "preview",
             "url": "https://oldpreview.birdtrace.pages.dev",
             "created_on": "2026-12-10T12:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat", "commit_hash": "cc2"}}},
            {"id": "dep-prev-latest", "environment": "preview",
             "url": "https://latestpreview.birdtrace.pages.dev",
             "created_on": "2026-12-14T12:00:00Z",
             "deployment_trigger": {"metadata": {
                 "branch": "feat", "commit_hash": "cc3"}}},
        ]

        # 真实形状（2026-12-19 实测）：stages 数组用真实阶段名
        # queued/initialize/clone_repo/build/deploy；直传生产部署
        # aliases 为 null
        REAL_STAGES = [{"name": "queued", "status": "active"},
                       {"name": "initialize", "status": "idle"},
                       {"name": "clone_repo", "status": "idle"},
                       {"name": "build", "status": "idle"},
                       {"name": "deploy", "status": "success"}]

        def fake_api2(method, path, token, **kw):
            api_calls.append((method, path, kw))
            if method == "GET" and path.endswith("upload-token"):
                return {"jwt": "J"}
            if method == "GET" and path.endswith(f"/pages/projects/{proj}"):
                return {"name": proj, "subdomain": f"{proj}.pages.dev"}
            if method == "GET" and path.endswith("/deployments/dep-new"):
                return {"id": "dep-new",
                        "latest_stage": {"name": "deploy",
                                         "status": "success"},
                        "stages": [dict(s) for s in REAL_STAGES]}
            if method == "POST" and path == "/pages/assets/check-missing":
                return []
            if method == "POST" and path == "/pages/assets/upload":
                return []
            if method == "POST" and path == "/pages/assets/upsert-hashes":
                return {}
            if method == "POST" and path.endswith("/deployments"):
                return {"id": "dep-new", "environment": "production",
                        "url": "https://new.birdtrace.pages.dev",
                        "aliases": None,
                        "created_on": "2026-12-16T12:00:00Z",
                        "stages": [dict(s) for s in REAL_STAGES],
                        "deployment_trigger": {"metadata": {
                            "branch": "main", "commit_hash": "cc0"}}}
            if method == "GET" and "/deployments?" in path:
                m = re.search(r"page=(\d+)&per_page=(\d+)", path)
                page, per_page = int(m.group(1)), int(m.group(2))
                reject_list_options(page, per_page, sync)
                return real_list_envelope(dep_list, page, per_page)
            if method == "DELETE":
                return {}
            raise AssertionError(f"{method} {path}")
        sync._api = fake_api2
        state_dir = td / "state"
        try:
            with fast_poll():
                out = sync.deploy_folder(acc, tok, proj, site,
                                         state_dir=state_dir)
        finally:
            sync._api = orig_api
        cl = out.get("cleanup") or {}
        check(cl.get("status") == "done"
              and cl.get("deleted_count") == 1
              and [d["id"] for d in cl["deleted"]] == ["dep-prev-old"],
              f"清理结果：删除安全旧预览部署({cl.get('deleted_count')} / "
              f"{[d['id'] for d in cl.get('deleted')]})")
        deletes = [(m, p) for m, p, _ in api_calls if m == "DELETE"]
        check(len(deletes) == 1 and deletes[0][1].endswith(
            "/deployments/dep-prev-old"), "只调用目标旧部署 DELETE")
        list_calls = [p for m, p, _ in api_calls if "/deployments?" in p]
        check(bool(list_calls) and all(
            int(re.search(r"per_page=(\d+)", p).group(1)) <= 25
            for p in list_calls),
            f"清理列表请求 per_page≤25({list_calls})")
        check(any(x["id"] == "dep-prev-latest"
                  for x in cl.get("kept", []))
              and any(x["id"] == "dep-prod-prev"
                      for x in cl.get("kept", [])),
              "保留最新分支/生产回滚部署并回报")
        summary = sync.cleanup_summary_text(out)
        check("已删除部署 1 个" in summary
              and "保留" in summary and "CDN" in summary
              and "不等于" in summary,
              "结果摘要分三类报告并说明缓存残余")
        st = json.loads((state_dir / "site_sync_state.json")
                        .read_text(encoding="utf-8"))
        check(st.get("last_deployment", {}).get("id") == "dep-new"
              and st.get("last_deployment", {}).get("url")
              and st.get("files", {}).get("index.html")
              and st.get("cleanup", {}).get("status") == "done",
              "持久化最近部署 id/url 与资产清单")
        # 第二次部署：撤下/变更资产记录
        (site / "images" / "x.256.webp").unlink()
        (site / "images" / "new.256.webp").write_bytes(b"img-b")
        sync._api = fake_api2
        try:
            with fast_poll():
                out2 = sync.deploy_folder(acc, tok, proj, site,
                                          state_dir=state_dir)
        finally:
            sync._api = orig_api
        check("images/x.256.webp" in (out2.get("removed_assets") or []),
              f"记录被撤下的旧资产文件名({out2.get('removed_assets')})")

        # 删除失败（权限）→ 记为 failed，不推翻部署，状态 partial
        def fake_api_fail(method, path, token, **kw):
            if method == "GET" and "/deployments?" in path:
                m = re.search(r"page=(\d+)&per_page=(\d+)", path)
                page, per_page = int(m.group(1)), int(m.group(2))
                reject_list_options(page, per_page, sync)
                return real_list_envelope(dep_list, page, per_page)
            if method == "DELETE":
                raise sync.SyncError("Token 权限不足", status=403, cf_code=10000)
            return fake_api2(method, path, token, **kw)
        sync._api = fake_api_fail
        try:
            with fast_poll():
                out3 = sync.deploy_folder(acc, tok, proj, site)
        finally:
            sync._api = orig_api
        cl3 = out3["cleanup"]
        check(cl3.get("status") == "partial" and cl3.get("failed_count") == 1
              and cl3["failed"][0].get("status") == 403
              and "权限" in cl3["failed"][0].get("reason", ""),
              f"删除失败按独立结果记录({cl3.get('status')}, "
              f"{cl3.get('failed_count')})")
        s3 = sync.cleanup_summary_text(out3)
        check("删除失败 1 个" in s3, "删除失败在摘要中单列")

        # 新建部署响应缺少分类字段 → 跳过清理且不发任何列表请求
        # （ensure_project 的项目 GET 与轮询详情 GET 属新行为，正常放行）
        n_calls = {"n": 0}

        def fake_api_min(method, path, token, **kw):
            n_calls["n"] += 1
            if method == "GET" and path.endswith("upload-token"):
                return {"jwt": "J"}
            if method == "GET" and path.endswith(f"/pages/projects/{proj}"):
                return {"name": proj}
            if method == "GET" and path.endswith("/deployments/min1"):
                return {"id": "min1",
                        "latest_stage": {"name": "deploy",
                                         "status": "success"}}
            if method == "POST" and path == "/pages/assets/check-missing":
                return []
            if method == "POST" and path == "/pages/assets/upsert-hashes":
                return {}
            if method == "POST" and path.endswith("/deployments"):
                return {"id": "min1", "url": "u", "aliases": []}
            raise AssertionError("cleanup should be skipped: " + path)
        sync._api = fake_api_min
        try:
            with fast_poll():
                out4 = sync.deploy_folder(acc, tok, proj, site)
        finally:
            sync._api = orig_api
        check(out4["cleanup"].get("status") == "skipped"
              and out4["cleanup"].get("reason")
              == "new_deployment_unclassified"
              and "旧部署清理未执行" in sync.cleanup_summary_text(out4),
              "新建部署无法分类 → 跳过清理并如实报告残余")

        print()
        print("NOTE: Cloudflare 真实旧 URL/旧部署/CDN/浏览器缓存行为未在本地验证")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
