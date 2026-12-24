# -*- coding: utf-8 -*-
"""verify_rc2_site_url: RC2 第 3 项「网站同步网址」首次部署/SEO/回写断言。

用真实 build_site + 临时图库夹具，mock 掉 Cloudflare 接口层
(prepare_project / deploy_folder)，验证 run_sync_pipeline 的流程编排：
  [A] 首次部署(site_url 留空): 先用项目 subdomain 预解析正式网址建站，
      再部署；最终 HTML canonical/og:url/robots/sitemap 全指向该网址
      (不含占位 your-site.example / 旧 birdtrace.pages.dev)，并回写 site_url。
  [B] 部署接口返回自定义域名 alias: 首次用 pages.dev 构建 → 接口确认
      https://gallery.example.com → 自动重建+重部署一次 → 最终站内 SEO
      元数据全部指向自定义域名，site_url 写自定义域名。
  [C] 已有自定义 site_url: 构建即用该域名，部署返回 pages.dev 也不重建，
      site_url 保留不覆盖。
  [D] 接口只给 fallback(项目名拼接): 不重建、不写 site_url；完成文案
      明确「正式网址：未确认」而非把 fallback 当正式网址。
  [E] prepare_project 返回带随机后缀的实际项目名: 用实际项目名部署、
      构建地址/回写 site_url 都按实际名，并写回 cf_pages_project 设置。
Mock 断言与真实 Cloudflare 联调(test 证据目录里的 real 脚本)分开。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def make_lib(root: Path):
    from app.db import Library
    import app.media as media
    from PIL import Image
    lib = Library(root)
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',?)", (str(root / "src"), 6))
    bid = lib.conn.execute(
        "SELECT id FROM batches LIMIT 1").fetchone()["id"]
    codes = [lib.conn.execute(
        "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
        (kw,)).fetchone()["code"]
        for kw in ("%kingfisher%", "%mallard%")]
    for i in range(6):
        p = root / f"p{i:02d}.jpg"
        Image.new("RGB", (64, 48),
                  ((i * 41) % 256, 80 + (i * 7) % 120,
                   30 + (i * 5) % 100)).save(p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 64, 48, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{(i % 28) + 1:02d} 0{1 + i % 8}:00:00"))
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')",
            (pid, codes[i % len(codes)]))
        lib.conn.execute("UPDATE photos SET aesthetic=6.5 WHERE id=?",
                         (pid,))
    lib.conn.commit()
    return lib


def snapshot_site(folder: Path) -> dict:
    folder = Path(folder)
    out = {}
    for rel in ("index.html", "about.html", "robots.txt", "sitemap.xml"):
        p = folder / rel
        if p.is_file():
            out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def seo_ok(snap: dict, url: str) -> tuple[bool, str]:
    """检查最终站内 canonical/og:url/robots/sitemap 均指向 url 且无占位。"""
    idx = snap.get("index.html", "")
    robots = snap.get("robots.txt", "")
    sitemap = snap.get("sitemap.xml", "")
    htmls = [v for k, v in snap.items() if k.endswith(".html")]
    joined = "\n".join(htmls)
    problems = []
    if f'<link rel="canonical" href="{url}/index.html">' not in idx:
        problems.append("canonical")
    if f'<meta property="og:url" content="{url}/index.html">' not in idx:
        problems.append("og:url")
    if 'property="og:image"' in idx:
        if f'<meta property="og:image" content="{url}/images/' not in idx:
            problems.append("og:image")
    if f"Sitemap: {url}/sitemap.xml" not in robots:
        problems.append("robots")
    if f"<loc>{url}/index.html</loc>" not in sitemap:
        problems.append("sitemap")
    for bad in ("your-site.example", "birdtrace.pages.dev"):
        if bad in joined or bad in robots or bad in sitemap:
            problems.append(f"stale:{bad}")
    return (not problems), ",".join(problems)


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from app.core import site_sync as ss
    from app.ui import sync_task
    from app.ui.timeline.actions import site_sync_done_text
    from app import i18n
    i18n.set_lang("zh")

    old_prepare = ss.prepare_project
    old_deploy = ss.deploy_folder
    old_build = None
    from app.core import static_site as st_mod
    old_build = st_mod.build_site
    made_libs = []
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lib = make_lib(root / "lib")
            made_libs.append(lib)

            class Ctx:
                def __init__(self):
                    self.build_urls = []
                    self.deploy_inputs = []
                    self.deploy_order = []
                    self.deploy_forces = []

            def install(prepare_ret, deploy_results):
                ctx = Ctx()
                order = []

                def prepare(acc, token, requested):
                    order.append(("prepare", requested))
                    return prepare_ret

                def deploy(acc, token, project, folder, progress=None,
                           cancel_check=None, *, cleanup=True, state_dir=None,
                           force=False):
                    snap = snapshot_site(folder)
                    ctx.deploy_inputs.append(snap)
                    ctx.deploy_order.append(project)
                    ctx.deploy_forces.append(force)
                    order.append(("deploy", project))
                    idx = len(ctx.deploy_inputs) - 1
                    out = dict(deploy_results[min(idx, len(deploy_results) - 1)])
                    return out

                def build(*a, **kw):
                    ctx.build_urls.append(kw.get("site_url"))
                    return old_build(*a, **kw)

                ss.prepare_project = prepare
                ss.deploy_folder = deploy
                st_mod.build_site = build
                ctx.order = order
                return ctx

            # ---- A: 首次部署用项目 subdomain 生成站内 SEO ----
            print("[A] 首次部署(site_url 留空): 预解析 subdomain 建站 + 回写")
            ctx = install(("myproj-ab12",
                           {"name": "myproj-ab12",
                            "subdomain": "myproj-ab12.pages.dev"}),
                          [{"id": "dA", "url": "https://dep.myproj-ab12.pages.dev",
                            "aliases": [],
                            "project_url": "https://myproj-ab12.pages.dev",
                            "url_source": "subdomain", "cleanup": None}])
            res, out = sync_task.run_sync_pipeline(lib, {
                "account": "acc", "token": "tok", "project": "myproj"})
            okA, whyA = seo_ok(ctx.deploy_inputs[-1],
                               "https://myproj-ab12.pages.dev")
            check("[A1] 首次部署构建地址=项目 subdomain(非占位)",
                  ctx.build_urls == ["https://myproj-ab12.pages.dev"],
                  str(ctx.build_urls))
            check("[A2] 上传前生成的 HTML/SEO 已指向正式网址",
                  okA, whyA)
            check("[A3] 部署一次且按实际后缀项目名",
                  len(ctx.deploy_inputs) == 1
                  and ctx.deploy_order == ["myproj-ab12"]
                  and out.get("deploy_count") == 1,
                  f"{ctx.deploy_order} / {out.get('deploy_count')}")
            check("[A3b] 默认 force=False(仍走增量)",
                  ctx.deploy_forces == [False], str(ctx.deploy_forces))
            check("[A4] 部署后回写 site_url + 实际项目名写回设置",
                  lib.get_setting("site_url")
                  == "https://myproj-ab12.pages.dev"
                  and lib.get_setting("cf_pages_project") == "myproj-ab12"
                  and out.get("site_url_result") == "updated",
                  f'{lib.get_setting("site_url")}/{out.get("site_url_result")}')
            txtA = site_sync_done_text(res, out)
            check("[A5] 完成文案: 正式网址已确认 + 回写成功",
                  "正式网址：https://myproj-ab12.pages.dev（已确认：" in txtA
                  and "网站地址回写：成功" in txtA, txtA[:140])

            # ---- B: 部署接口返回自定义域名 alias → 重建+重部署 ----
            print("[B] 部署确认自定义域名 alias: 重建+重部署使 SEO 同源")
            lib2 = make_lib(root / "lib2")
            made_libs.append(lib2)
            ctxB = install(("myproj",
                            {"name": "myproj",
                             "subdomain": "myproj.pages.dev"}),
                           [{"id": "dB1", "url": "https://dep1.myproj.pages.dev",
                             "aliases": ["https://gallery.example.com"],
                             "project_url": "https://gallery.example.com",
                             "url_source": "aliases", "cleanup": None},
                            {"id": "dB2", "url": "https://dep2.myproj.pages.dev",
                             "aliases": ["https://gallery.example.com"],
                             "project_url": "https://gallery.example.com",
                             "url_source": "aliases", "cleanup": None}])
            resB, outB = sync_task.run_sync_pipeline(lib2, {
                "account": "acc", "token": "tok", "project": "myproj"})
            okB1, whyB1 = seo_ok(ctxB.deploy_inputs[0],
                                 "https://myproj.pages.dev")
            okB2, whyB2 = seo_ok(ctxB.deploy_inputs[1],
                                 "https://gallery.example.com")
            first_not_custom = ("gallery.example.com"
                                not in ctxB.deploy_inputs[0].get(
                                    "index.html", ""))
            check("[B1] 第一次构建用 subdomain，第二次用接口确认的 alias 重建",
                  ctxB.build_urls == ["https://myproj.pages.dev",
                                      "https://gallery.example.com"]
                  and len(ctxB.deploy_inputs) == 2,
                  str(ctxB.build_urls))
            check("[B2] 首次用 pages.dev、最终部署站点 SEO 全指向自定义域名",
                  okB1 and okB2 and first_not_custom,
                  f"first={whyB1} second={whyB2}")
            check("[B3] site_url 回写自定义域名 + deploy_count=2",
                  lib2.get_setting("site_url") == "https://gallery.example.com"
                  and outB.get("deploy_count") == 2
                  and outB.get("site_url_result") == "updated",
                  f'{lib2.get_setting("site_url")}/{outB.get("deploy_count")}')
            txtB = site_sync_done_text(resB, outB)
            check("[B4] 完成文案确认 aliases + 回写成功",
                  "正式网址：https://gallery.example.com（已确认：接口返回的部署别名）"
                  in txtB and "网站地址回写：成功" in txtB, txtB[:160])

            # ---- C: 已有自定义 site_url 保留 ----
            print("[C] 已有自定义 site_url: 不重建、不覆盖")
            lib3 = make_lib(root / "lib3")
            made_libs.append(lib3)
            lib3.set_setting("site_url", "https://birds.example.com")
            ctxC = install(("myproj",
                            {"name": "myproj",
                             "subdomain": "myproj.pages.dev"}),
                           [{"id": "dC", "url": "u",
                             "aliases": ["https://myproj.pages.dev"],
                             "project_url": "https://myproj.pages.dev",
                             "url_source": "aliases", "cleanup": None}])
            resC, outC = sync_task.run_sync_pipeline(lib3, {
                "account": "acc", "token": "tok", "project": "myproj"})
            okC, whyC = seo_ok(ctxC.deploy_inputs[-1],
                               "https://birds.example.com")
            check("[C1] 构建直接用已有自定义域名且不重建",
                  ctxC.build_urls == ["https://birds.example.com"]
                  and len(ctxC.deploy_inputs) == 1 and okC, whyC)
            check("[C2] site_url 保留不覆盖",
                  lib3.get_setting("site_url") == "https://birds.example.com"
                  and outC.get("site_url_result") == "preserved_custom_domain",
                  f'{lib3.get_setting("site_url")}/{outC.get("site_url_result")}')

            # ---- D: fallback 未确认 ----
            print("[D] fallback: 不写 site_url、不误称正式网址")
            lib4 = make_lib(root / "lib4")
            made_libs.append(lib4)
            ctxD = install(("myproj", {"name": "myproj"}),
                           [{"id": "dD", "url": "",
                             "aliases": [],
                             "project_url": "https://myproj.pages.dev",
                             "url_source": "fallback", "cleanup": None}])
            resD, outD = sync_task.run_sync_pipeline(lib4, {
                "account": "acc", "token": "tok", "project": "myproj"})
            snapD = ctxD.deploy_inputs[-1]
            txtD = site_sync_done_text(resD, outD)
            check("[D1] 无真实网址时只构建一次、site_url 不写入",
                  len(ctxD.deploy_inputs) == 1
                  and not lib4.get_setting("site_url")
                  and outD.get("site_url_result") == "skipped_no_real_url",
                  f'{lib4.get_setting("site_url")}/{outD.get("site_url_result")}')
            check("[D2] 完成文案标「正式网址：未确认」且不把 fallback 当正式网址",
                  "正式网址：未确认" in txtD
                  and "正式网址：https://myproj.pages.dev" not in txtD
                  and "网站地址回写：未写入" in txtD,
                  txtD[:180])
            check("[D3] 未确认时构建含中性占位(不指向维护者站)",
                  "your-site.example" in snapD.get("index.html", "")
                  and "birdtrace.pages.dev" not in snapD.get("index.html", ""))

            # ---- E: prepare_project 后缀项目名 ----
            print("[E] 项目重名后缀: 全流程按实际项目名")
            lib5 = make_lib(root / "lib5")
            made_libs.append(lib5)
            ctxE = install(("proj-ab12",
                            {"name": "proj-ab12",
                             "subdomain": "proj-ab12.pages.dev"}),
                           [{"id": "dE", "url": "u",
                             "aliases": [],
                             "project_url": "https://proj-ab12.pages.dev",
                             "url_source": "subdomain", "cleanup": None}])
            resE, outE = sync_task.run_sync_pipeline(lib5, {
                "account": "acc", "token": "tok", "project": "proj"})
            check("[E1] 部署用实际项目名、设置写回实际项目名",
                  ctxE.deploy_order == ["proj-ab12"]
                  and lib5.get_setting("cf_pages_project") == "proj-ab12"
                  and outE.get("project") == "proj-ab12"
                  and outE.get("requested_project") == "proj",
                  f'{ctxE.deploy_order}/{lib5.get_setting("cf_pages_project")}')
            okE, whyE = seo_ok(ctxE.deploy_inputs[-1],
                               "https://proj-ab12.pages.dev")
            check("[E2] 构建 SEO 地址按实际子域", okE, whyE)

            # ---- F: force=True 透传到 deploy_folder ----
            print("[F] force=True 透传到 deploy_folder(强制全量重传)")
            lib6 = make_lib(root / "lib6")
            made_libs.append(lib6)
            ctxF = install(("projf",
                            {"name": "projf",
                             "subdomain": "projf.pages.dev"}),
                           [{"id": "dF", "url": "u",
                             "aliases": [],
                             "project_url": "https://projf.pages.dev",
                             "url_source": "subdomain", "cleanup": None}])
            resF, outF = sync_task.run_sync_pipeline(lib6, {
                "account": "acc", "token": "tok", "project": "projf"},
                force=True)
            check("[F1] force=True 传给 deploy_folder",
                  ctxF.deploy_forces == [True], str(ctxF.deploy_forces))
            check("[F2] 部署/回写流程照常完成",
                  outF.get("deploy_count") == 1
                  and outF.get("site_url_result") == "updated"
                  and lib6.get_setting("site_url")
                  == "https://projf.pages.dev",
                  f'{outF.get("deploy_count")}/{outF.get("site_url_result")}')

            for _l in made_libs:
                try:
                    _l.close()
                except Exception:
                    pass
    finally:
        for _l in made_libs:
            try:
                _l.close()
            except Exception:
                pass
        ss.prepare_project = old_prepare
        ss.deploy_folder = old_deploy
        st_mod.build_site = old_build

    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
