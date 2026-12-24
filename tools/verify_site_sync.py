# -*- coding: utf-8 -*-
"""verify_site_sync: 同步到云端(Cloudflare Pages)离线断言。

mock site_sync._api 覆盖五种场景:
  [1] 哈希算法与 wrangler hash.ts 同款(base64+ext, 前32hex)
  [2] 首次部署全链: upload-token/check-missing/upload/upsert/deployments
      请求顺序与载荷(manifest键以/开头, upload值解base64==原文件, contentType)
  [3] 增量部署: check-missing返回空 -> upload 零调用
  [4] 项目不存在 -> 自动创建(production_branch=main)
  [5] 401 -> SyncError; 403 -> 权限提示; 网络错误 -> 可读文案
  [6] 桶切分: 31个文件分2桶, 大文件独立成桶
  [7] 取消: cancel_check=True -> SyncCancelled 且 deployments 未被调用
  [8] 设置存取: token 混淆落库不明文, read_config 还原, 项目名默认/校验
  [9] 分片check-missing: >1000哈希分批请求合并
  [10] WP-WEB(16.2): .webmanifest -> application/manifest+json;
       sw.js 与 manifest.webmanifest 进上传文件集

2026-12-19 RC1 整改(部署确认/自动建项目/真实网址):
  [11] 项目不存在 → 先 POST 创建 → 再 token/check-missing/upload/
       upsert-hashes/deployments → 轮询部署详情直到 success
       (断言调用顺序、确认 success 后才写 state)
  [12] 项目已存在 → 不再创建
  [13] 创建接口失败 → SyncError(项目创建失败), 不上传不部署
  [14] 轮询先 pending 再 success → 成功
  [15] 轮询 failure → SyncError, 不写成功状态、不清理旧部署
  [16] 轮询一直 pending → 超时抛「部署结果未知」(轮询间隔/上限常量调小)
  [17] project_url 四种来源各一例: aliases/subdomain/deployment_url/
       fallback, 断言 project_url 与 url_source
  [18] 轮询期间 cancel_check=True → SyncCancelled（带「部署已提交」消息）
  [19] 首轮详情即 finalize/success → 立即成功（阶段顺序表）
  [20] 早期阶段失败 build/failure → 立即抛「云端部署失败」
  [21] 未知阶段名 xyz/success → 不当终态，继续等到 deploy/success
  [22] 轮询 GET 前两次 500、第三次 success → 容错后成功
  [23] 轮询一直 500 → 超时抛「部署结果未知」，文案含失败次数
  [24] 分页上限 25（2026-12-19 真实接口实测，DEPLOY_PAGE_SIZE=25）：
       >25 条部署按 25/页多页清理成功；假列表接口按真实约束拒绝
       per_page>25 / page<1（400/8000024），越界页 200+空数组
  [25] 同步成功后自动写 site_url：接口 aliases/subdomain/自定义域名写入；
       fallback(项目名拼接)不写；部署失败/接口失败不改写；已有自定义域名
       site_url 保留不被覆盖；旧 *.pages.dev 地址会被真实网址更新
  [28] force=True 强制全量重传：跳过 check-missing，全部文件上传并 upsert；
       默认 force=False 仍走 check-missing 增量（无缺失则零上传）
注: [2] 首次部署全链的调用顺序断言已按新行为更新——部署前先 GET 项目
信息(ensure_project)、部署后新增轮询部署详情; 原按调用索引(fa.calls[1])
的定位改为按调用类型定位。
"""
from __future__ import annotations

import base64
import json
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def main():
    from app.core import site_sync as ss

    # [1] 哈希算法对照 wrangler: blake3(base64(content)+ext)[:32hex]
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "pic.jpg"
        f.write_bytes(b"\xff\xd8fake-jpeg-bytes")
        want = ("22b3a95be7e8f4399426d8793c8b98"  # 占位, 下面直接用独立实现算
                )
        import blake3
        b64 = base64.b64encode(b"\xff\xd8fake-jpeg-bytes").decode()
        expect = blake3.blake3((b64 + "jpg").encode()).hexdigest()[:32]
        got = ss.file_hash(f)
        check("[1] file_hash=blake3(b64+ext)[:32]", got == expect,
              f"{got} != {expect}")
        check("[1b] 32位hex", len(got) == 32)
        # 换扩展名哈希应变化(wrangler把ext拼进输入)
        f2 = Path(td) / "pic.png"
        f2.write_bytes(b"\xff\xd8fake-jpeg-bytes")
        check("[1c] 扩展名参与哈希", ss.file_hash(f2) != got)

    # 通用mock基建
    class FakeAPI:
        def __init__(self, responses=None):
            self.calls = []          # (method, path, kwargs)
            self.responses = responses

        def __call__(self, method, path, token, **kw):
            self.calls.append((method, path, kw))
            if callable(self.responses):
                return self.responses(method, path, kw)
            for (m, p, r) in (self.responses or []):
                if m == method and path.startswith(p):
                    if isinstance(r, Exception):
                        raise r
                    return r
            raise AssertionError(f"mock 未配置: {method} {path}")

    acc, tok, proj = "acc123", "tok", "birdtrace"

    # 通用: 按路径后缀精确路由的假 API(新用例) / 轮询常量调小 / 调用打标
    class Router:
        """(method, 路径后缀) -> result; result 可为 dict/list/异常/回调。"""

        def __init__(self):
            self.calls = []          # (method, path, kwargs)
            self.routes = []

        def add(self, method, suffix, result):
            self.routes.append((method, suffix, result))

        def __call__(self, method, path, token, **kw):
            self.calls.append((method, path, kw))
            for m, suf, r in self.routes:
                if m == method and path.endswith(suf):
                    if isinstance(r, Exception):
                        raise r
                    if callable(r):
                        return r(method, path, kw)
                    return r
            raise AssertionError(f"mock 未配置: {method} {path}")

    @contextmanager
    def fast_poll(interval=0.01, timeout=10.0):
        old = (ss.DEPLOY_POLL_INTERVAL_S, ss.DEPLOY_POLL_TIMEOUT_S)
        ss.DEPLOY_POLL_INTERVAL_S, ss.DEPLOY_POLL_TIMEOUT_S = interval, timeout
        try:
            yield
        finally:
            ss.DEPLOY_POLL_INTERVAL_S, ss.DEPLOY_POLL_TIMEOUT_S = old

    def tag(path):
        if path.endswith("upload-token"):
            return "token"
        m = re.search(r"/deployments/([^/?]+)$", path)
        if m:
            return f"deploy-detail:{m.group(1)}"
        if path.endswith("/deployments"):
            return "deployments"
        if re.search(r"/pages/projects/[^/]+$", path):
            return "project"
        if path.endswith("/pages/projects"):
            return "create-project"
        if path.endswith("check-missing"):
            return "check-missing"
        if path.endswith("upsert-hashes"):
            return "upsert-hashes"
        if path.endswith("/upload"):
            return "upload"
        return path

    # [2] 首次部署全链(断言已按新行为更新: 部署前先查项目, 部署后轮询详情)
    print("  note: [2]「首次部署全链」断言已按新行为更新——原顺序断言没有建"
          "项目，现在部署前先 GET 项目信息（ensure_project），部署后新增"
          "轮询部署详情直到 success；原按调用索引 fa.calls[1] 的定位改为按"
          "调用类型定位。")
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        (Path(td) / "s" ).mkdir()
        (Path(td) / "s" / "b.css").write_text("body{}", encoding="utf-8")
        fa = FakeAPI([
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/upload-token",
             {"jwt": "J1"}),
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/deployments/dep1",
             {"id": "dep1",
              "latest_stage": {"name": "deploy", "status": "success"}}),
            ("GET", f"/accounts/{acc}/pages/projects/{proj}",
             {"name": proj, "subdomain": f"{proj}.pages.dev"}),
            ("POST", f"/accounts/{acc}/pages/projects/{proj}/deployments",
             {"id": "dep1", "url": "https://x.birdtrace.pages.dev",
              "aliases": ["https://birdtrace.pages.dev"]}),
            ("POST", "/pages/assets/check-missing",
             [ss.file_hash(Path(td) / "a.html"),
              ss.file_hash(Path(td) / "s" / "b.css")]),
            ("POST", "/pages/assets/upload", []),
            ("POST", "/pages/assets/upsert-hashes", {}),
        ])
        ss._api = fa
        with fast_poll():
            out = ss.deploy_folder(acc, tok, proj, Path(td))

        seq = [(m, tag(p)) for m, p, _ in fa.calls]
        check("[2] 请求顺序 project→token→missing→upload→upsert→"
              "deployments→轮询详情(新行为)",
              [s[1] for s in seq] == ["project", "token", "check-missing",
                                      "upload", "upsert-hashes",
                                      "deployments", "deploy-detail:dep1"],
              str(seq))
        cm = [c for c in fa.calls if tag(c[1]) == "check-missing"][0]
        check("[2] check-missing载荷含哈希列表",
              bool(cm[2].get("json_body", {}).get("hashes")))
        dep_call = [c for c in fa.calls if tag(c[1]) == "deployments"][0]
        body = dep_call[2].get("raw_body") or b""
        ctype = dep_call[2].get("content_type", "")
        check("[2] deployments=multipart", "multipart/form-data" in ctype
              and b"manifest" in body)
        check("[2] manifest含/a.html与/s/b.css",
              b'"/a.html"' in body and b'"/s/b.css"' in body)
        check("[2] 无branch=生产部署", b'"branch"' not in body)
        up = [c for c in fa.calls if c[1] == "/pages/assets/upload"]
        payload = up[0][2]["json_body"]
        item = [p for p in payload if p["key"] == ss.file_hash(
            Path(td) / "a.html")][0]
        check("[2] upload值解base64==原内容",
              base64.b64decode(item["value"]).decode() == "<html>A</html>")
        check("[2] contentType", item["metadata"]["contentType"]
              == "text/html" and item["base64"] is True)
        check("[2] 返回含项目网址(来自aliases)", out["project_url"] ==
              "https://birdtrace.pages.dev" and out["url_source"] == "aliases",
              str(out.get("project_url")))

    # [3] 增量: 云端全有 -> upload零调用
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        fa = FakeAPI([
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/upload-token",
             {"jwt": "J2"}),
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/deployments/dep2",
             {"id": "dep2",
              "latest_stage": {"name": "deploy", "status": "success"}}),
            ("GET", f"/accounts/{acc}/pages/projects/{proj}",
             {"name": proj}),
            ("POST", "/pages/assets/check-missing", []),
            ("POST", "/pages/assets/upsert-hashes", {}),
            ("POST", f"/accounts/{acc}/pages/projects/{proj}/deployments",
             {"id": "dep2", "url": "u2", "aliases": []}),
        ])
        ss._api = fa
        with fast_poll():
            out3 = ss.deploy_folder(acc, tok, proj, Path(td))
        ups = [c for c in fa.calls if c[1] == "/pages/assets/upload"]
        upserts = [c for c in fa.calls if c[1] == "/pages/assets/upsert-hashes"]
        check("[3] 无缺失时upload零调用", len(ups) == 0)
        check("[3b] upsert仍登记全部哈希", len(upserts) == 1 and len(
            upserts[0][2]["json_body"]["hashes"]) == 1)
        check("[3c] 无别名无子域且url不可拆 → 回退硬拼",
              out3["project_url"] == "https://birdtrace.pages.dev"
              and out3["url_source"] == "fallback",
              f'{out3.get("project_url")}/{out3.get("url_source")}')

    # [4] 项目不存在 -> 自动创建
    from app.core import site_sync as live  # ensure_project独立验证
    fa = FakeAPI([
        ("GET", f"/accounts/{acc}/pages/projects/{proj}",
         ss.SyncError("not found", status=404)),
        ("POST", "/accounts/", {"name": proj}),
    ])
    old = ss._api
    ss._api = fa
    p = ss.ensure_project(acc, tok, proj)
    ss._api = old
    check("[4] 404后POST创建", fa.calls[0][1].endswith(proj)
          and fa.calls[1][0] == "POST"
          and fa.calls[1][2]["json_body"]["production_branch"] == "main")
    check("[4b] 返回项目", p == {"name": proj})

    # [5] 错误呈现
    fa = FakeAPI(lambda m, p, kw: (_ for _ in ()).throw(
        ss.SyncError("Token 无效或已过期", status=401)))
    ss._api = fa
    try:
        ss.verify_token(acc, tok)
        check("[5] 401抛SyncError", False)
    except ss.SyncError as e:
        check("[5] 401抛SyncError", e.status == 401)
    fa = FakeAPI(lambda m, p, kw: (_ for _ in ()).throw(
        ss.SyncError("HTTP 403", status=403)))
    ss._api = fa
    try:
        ss.verify_token(acc, tok)
        check("[5b] 403走账户端点后仍失败则上抛", False)
    except ss.SyncError as e:
        check("[5b] 403走账户端点后仍失败则上抛", len(fa.calls) == 2
              and "/tokens/verify" in fa.calls[1][1])

    # [6] 桶切分
    with tempfile.TemporaryDirectory() as td:
        for i in range(31):
            (Path(td) / f"f{i:02d}.txt").write_text(f"file-{i}", "utf-8")
        uploads = []
        def resp(method, path, kw):
            if path == "/pages/assets/upload":
                uploads.append(kw["json_body"])
                return []
            if path == "/pages/assets/check-missing":
                return [c["hash"] for c in _all_files(td)]
            if path.endswith("upload-token"):
                return {"jwt": "J"}
            if method == "GET" and "/deployments/" in path:
                return {"id": "d",
                        "latest_stage": {"name": "deploy",
                                         "status": "success"}}
            if method == "GET" and path.endswith(f"/pages/projects/{proj}"):
                return {"name": proj}
            if path.endswith("upsert-hashes"):
                return {}
            if path.endswith("deployments"):
                return {"id": "d", "url": "u", "aliases": []}
            raise AssertionError(path)
        def _all_files(td):
            from app.core.site_sync import scan_folder, file_hash, \
                content_type_for
            out = []
            for f in scan_folder(Path(td)):
                f["hash"] = file_hash(f["path"])
                f["contentType"] = content_type_for(f["rel"])
                out.append(f)
            return out
        ss._api = FakeAPI(resp)
        with fast_poll():
            ss.deploy_folder(acc, tok, proj, Path(td))
        check("[6] 31文件分2桶", len(uploads) == 2, str(len(uploads)))
        check("[6b] 每桶≤30个", all(len(b) <= 30 for b in uploads))

    # [7] 取消（部署创建之前: 不带消息的 SyncCancelled）
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("x", encoding="utf-8")
        fa = FakeAPI(lambda m, p, kw: {"jwt": "J"} if p.endswith(
            "upload-token") else ([] if "check-missing" in p else
            {"id": "d", "url": "u", "aliases": []}))
        ss._api = fa
        try:
            ss.deploy_folder(acc, tok, proj, Path(td), cancel_check=lambda: True)
            check("[7] 取消抛SyncCancelled", False)
        except ss.SyncCancelled as e:
            check("[7] 取消抛SyncCancelled(部署创建前, 无消息)",
                  str(e) == "", f"str(e)={str(e)!r}")
        deps = [c for c in fa.calls if c[1].endswith("deployments")]
        check("[7b] 取消后未创建部署", len(deps) == 0)

    # [8] 设置存取(假lib)
    class FakeLib:
        def __init__(self):
            self.store = {}
        def get_setting(self, k, d=""):
            return self.store.get(k, d)
        def set_setting(self, k, v):
            self.store[k] = v
    fl = FakeLib()
    ss.save_account(fl, "acc-xyz")
    ss.save_token(fl, "secret-token-abc")
    ss.save_project(fl, "birdtrace")
    check("[8] token落库非明文",
          "secret-token-abc" not in (fl.store.get("cf_pages_token") or ""))
    cfg = ss.read_config(fl)
    check("[8b] read_config还原", cfg == {"account": "acc-xyz",
                                         "token": "secret-token-abc",  # secrets:ok
                                         "project": "birdtrace"}, str(cfg))
    ss.save_project(fl, "")
    check("[8c] 空项目名回落默认", ss.read_config(fl)["project"] == "birdtrace")
    try:
        ss.save_project(fl, "Bad_Name")
        check("[8d] 非法项目名拒绝", False)
    except ss.SyncError:
        check("[8d] 非法项目名拒绝", True)

    # [8e] 空库回落内置凭据(仅构建机配置了 app/core/credentials_local.py 时适用;
    # 该文件已 gitignore, 公开检出/CI 没有它 -> 默认为空, 明确标注「未配置」并 SKIP,
    # 不得为了测试通过把凭据写进源码)
    fl2 = FakeLib()
    cfg2 = ss.read_config(fl2)
    if ss.DEFAULT_CF_ACCOUNT:
        check("[8e] 空库回落内置Account", len(cfg2["account"]) >= 16,
              f"len={len(cfg2['account'])}")
    else:
        check("[8e] 未配置内置Account时回落空串", cfg2["account"] == "",
              f"got={'non-empty' if cfg2['account'] else 'empty'}")
        print("  [SKIP] [8e] 空库回落内置Account: 未配置本机凭据 "
              "(app/core/credentials_local.py 不存在或为空; 公开检出正常)")
    if ss.DEFAULT_CF_TOKEN:
        check("[8f] 空库回落内置Token", len(cfg2["token"]) >= 20,
              f"len={len(cfg2['token'])}")
    else:
        check("[8f] 未配置内置Token时回落空串", cfg2["token"] == "",
              f"got={'non-empty' if cfg2['token'] else 'empty'}")
        print("  [SKIP] [8f] 空库回落内置Token: 未配置本机凭据 "
              "(app/core/credentials_local.py 不存在或为空; 公开检出正常)")
    check("[8g] 内置凭据未明文落库", "cf_pages_token" not in fl2.store)

    # [9] check-missing分片
    with tempfile.TemporaryDirectory() as td:
        from app.core.site_sync import scan_folder, file_hash, content_type_for
        files = []
        for i in range(1005):
            p = Path(td) / f"g{i:04d}.txt"
            p.write_text(f"g-{i}", "utf-8")
        seen = []
        def resp(method, path, kw):
            if path == "/pages/assets/check-missing":
                seen.append(kw["json_body"]["hashes"])
                return []
            if path.endswith("upload-token"):
                return {"jwt": "J"}
            if method == "GET" and "/deployments/" in path:
                return {"id": "d",
                        "latest_stage": {"name": "deploy",
                                         "status": "success"}}
            if method == "GET" and path.endswith(f"/pages/projects/{proj}"):
                return {"name": proj}
            if path.endswith("upsert-hashes"):
                return {}
            if path.endswith("deployments"):
                return {"id": "d", "url": "u", "aliases": []}
            raise AssertionError(path)
        ss._api = FakeAPI(resp)
        with fast_poll():
            ss.deploy_folder(acc, tok, proj, Path(td))
        check("[9] 1005个哈希分2片", len(seen) == 2,
              str([len(s) for s in seen]))
        check("[9b] 分片并集=全部", sum(len(s) for s in seen) == 1005)

    # [10] WP-WEB(16.2): webmanifest MIME 映射 + 上传文件集含 sw/manifest
    check("[10] .webmanifest -> application/manifest+json",
          ss.content_type_for("manifest.webmanifest")
          == "application/manifest+json",
          ss.content_type_for("manifest.webmanifest"))
    check("[10b] 带目录的 .webmanifest 同样映射",
          ss.content_type_for("sub/dir/manifest.webmanifest")
          == "application/manifest+json",
          ss.content_type_for("sub/dir/manifest.webmanifest"))
    check("[10c] 其他类型映射不受影响(.html)",
          ss.content_type_for("index.html") == "text/html",
          ss.content_type_for("index.html"))
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "index.html").write_text("<html>i</html>",
                                             encoding="utf-8")
        (Path(td) / "manifest.webmanifest").write_text(
            '{"name": "x"}', encoding="utf-8")
        (Path(td) / "sw.js").write_text("// sw", encoding="utf-8")
        mf10, files10 = ss.build_manifest(Path(td))
        rels10 = {f["rel"]: f["contentType"] for f in files10}
        check("[10d] sw.js 与 manifest 进上传文件集",
              {"sw.js", "manifest.webmanifest"} <= set(rels10),
              str(sorted(rels10)))
        check("[10e] 上传集 manifest contentType",
              rels10.get("manifest.webmanifest")
              == "application/manifest+json",
              str(rels10.get("manifest.webmanifest")))
        check("[10f] sw.js contentType 为 JS",
              rels10.get("sw.js") in ("text/javascript",
                                      "application/javascript"),
              str(rels10.get("sw.js")))
        check("[10g] 清单键以/开头且齐",
              {"/index.html", "/sw.js", "/manifest.webmanifest"}
              <= set(mf10), str(sorted(mf10)))

    # [11] 项目不存在 → 先创建再部署（全链）+ 确认 success 后才写 state
    print("[11] 首次部署: 先 POST 创建项目再上传部署, 轮询到 success")
    with tempfile.TemporaryDirectory() as td, \
            tempfile.TemporaryDirectory() as sd:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        r = Router()
        r.add("GET", f"/pages/projects/{proj}",
              ss.SyncError("project not found", status=404))
        r.add("POST", "/pages/projects",
              {"name": proj, "subdomain": f"{proj}.pages.dev",
               "production_branch": "main"})
        r.add("GET", "/upload-token", {"jwt": "J1"})
        r.add("POST", "/check-missing", [ss.file_hash(Path(td) / "a.html")])
        r.add("POST", "/upload", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dep1", "url": "https://abc123.birdtrace.pages.dev",
               "aliases": ["https://birdtrace.pages.dev"]})
        r.add("GET", "/deployments/dep1",
              {"id": "dep1",
               "latest_stage": {"name": "deploy", "status": "success"}})
        ss._api = r
        state = Path(sd) / "st"
        state_seen_during_poll = []

        def prog11(stage, done, total, detail=""):
            if stage == "deploy":
                state_seen_during_poll.append(
                    (state / "site_sync_state.json").exists())

        with fast_poll():
            out11 = ss.deploy_folder(acc, tok, proj, Path(td),
                                     progress=prog11, state_dir=state)
        seq11 = [(m, tag(p)) for m, p, _ in r.calls]
        check("[11] 顺序 create→token→missing→upload→upsert→deployments→"
              "轮询",
              [s[1] for s in seq11] ==
              ["project", "create-project", "token", "check-missing",
               "upload", "upsert-hashes", "deployments",
               "deploy-detail:dep1"], str(seq11))
        create_call = [c for c in r.calls if tag(c[1]) == "create-project"][0]
        check("[11] 创建请求 production_branch=main 且带项目名",
              create_call[2]["json_body"].get("production_branch") == "main"
              and create_call[2]["json_body"].get("name") == proj,
              str(create_call[2]["json_body"]))
        check("[11] 先创建项目后才取 upload-token",
              seq11.index(("POST", "create-project"))
              < seq11.index(("GET", "token")))
        check("[11] 轮询到 success 才结束",
              [c for c in r.calls if tag(c[1]) == "deploy-detail:dep1"])
        check("[11] 轮询期间尚未写 state",
              bool(state_seen_during_poll)
              and not any(state_seen_during_poll))
        st11 = json.loads((state / "site_sync_state.json").read_text(
            encoding="utf-8"))
        check("[11] 成功后写了 state 且记录本次部署",
              st11.get("last_deployment", {}).get("id") == "dep1"
              and bool(st11.get("files")))
        check("[11] project_url 优先取 aliases",
              out11["project_url"] == "https://birdtrace.pages.dev"
              and out11["url_source"] == "aliases",
              f'{out11.get("project_url")}/{out11.get("url_source")}')

    # [12] 项目已存在 → 不创建
    print("[12] 项目已存在: 不再创建")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}",
              {"name": proj, "subdomain": f"{proj}.pages.dev"})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dX", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dX",
              {"id": "dX",
               "latest_stage": {"name": "deploy", "status": "success"}})
        ss._api = r
        with fast_poll():
            ss.deploy_folder(acc, tok, proj, Path(td))
        creates = [c for c in r.calls
                   if c[0] == "POST" and tag(c[1]) == "create-project"]
        check("[12] 无创建项目调用", len(creates) == 0,
              str([c[1] for c in creates]))
        check("[12] 首个调用是查项目", tag(r.calls[0][1]) == "project",
              r.calls[0][1])

    # [13] 创建接口失败 → SyncError，且不上传不部署
    print("[13] 项目创建失败: 抛 SyncError, 不上传不部署")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}",
              ss.SyncError("project not found", status=404))
        r.add("POST", "/pages/projects",
              ss.SyncError("name already taken", status=400))
        ss._api = r
        try:
            ss.deploy_folder(acc, tok, proj, Path(td))
            check("[13] 抛 SyncError(项目创建失败)", False)
        except ss.SyncError as e:
            check("[13] 抛 SyncError(项目创建失败)",
                  "项目创建失败" in str(e) and "未上传任何文件" in str(e)
                  and "name already taken" in str(e), str(e))
        tags13 = [tag(p) for m, p, _ in r.calls]
        check("[13] 未调用 upload-token/check-missing/upload/deployments",
              not ({"token", "check-missing", "upload", "deployments"}
                   & set(tags13)), str(tags13))

    # [14] 轮询先 pending 再 success → 成功
    print("[14] 轮询先 pending 再 success")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dQ", "url": "u", "aliases": []})
        polls = {"n": 0}

        def detail14(method, path, kw):
            polls["n"] += 1
            if polls["n"] == 1:
                return {"id": "dQ",
                        "latest_stage": {"name": "initialize",
                                         "status": "active"}}
            return {"id": "dQ",
                    "latest_stage": {"name": "deploy", "status": "success"}}

        r.add("GET", "/deployments/dQ", detail14)
        ss._api = r
        with fast_poll():
            out14 = ss.deploy_folder(acc, tok, proj, Path(td))
        check("[14] 轮询两次后成功", polls["n"] == 2, str(polls["n"]))
        check("[14] 返回部署 id", out14["id"] == "dQ")

    # [15] 轮询 failure → SyncError，不写成功状态、不清理旧部署
    print("[15] 轮询返回 failure")
    with tempfile.TemporaryDirectory() as td, \
            tempfile.TemporaryDirectory() as sd:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dF", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dF",
              {"id": "dF",
               "latest_stage": {"name": "deploy", "status": "failure"}})
        ss._api = r
        state15 = Path(sd) / "st"
        try:
            ss.deploy_folder(acc, tok, proj, Path(td), state_dir=state15)
            check("[15] 抛 SyncError(云端部署失败)", False)
        except ss.SyncError as e:
            check("[15] 抛 SyncError(云端部署失败)",
                  "云端部署失败" in str(e) and "failure" in str(e), str(e))
        tags15 = [tag(p) for m, p, _ in r.calls]
        check("[15] 未列出/未删除旧部署（清理未执行）",
              not any("deployments?page" in p for m, p, _ in r.calls)
              and not [c for c in r.calls if c[0] == "DELETE"],
              str(tags15))
        check("[15] 不写成功状态",
              not (state15 / "site_sync_state.json").exists())

    # [16] 轮询一直 pending → 超时抛「部署结果未知」
    print("[16] 轮询超时(常量调小)")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dT", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dT",
              {"id": "dT",
               "latest_stage": {"name": "initialize", "status": "active"}})
        ss._api = r
        try:
            with fast_poll(interval=0.01, timeout=0.05):
                ss.deploy_folder(acc, tok, proj, Path(td))
            check("[16] 超时抛「部署结果未知」", False)
        except ss.SyncError as e:
            check("[16] 超时抛「部署结果未知」",
                  "部署结果未知" in str(e) and "网站" in str(e), str(e))
        polls16 = [c for c in r.calls if tag(c[1]) == "deploy-detail:dT"]
        check("[16] 超时前多次轮询", len(polls16) >= 2, str(len(polls16)))
        check("[16] 轮询常量已还原",
              ss.DEPLOY_POLL_INTERVAL_S == 3.0
              and ss.DEPLOY_POLL_TIMEOUT_S == 300.0)

    # [17] project_url 四种来源各一例
    print("[17] 网址来源 aliases/subdomain/deployment_url/fallback")
    with tempfile.TemporaryDirectory() as td:
        def run17(dep_resp, proj_resp, dep_id):
            r = Router()
            r.add("GET", f"/pages/projects/{proj}", proj_resp)
            r.add("GET", "/upload-token", {"jwt": "J"})
            r.add("POST", "/check-missing", [])
            r.add("POST", "/upsert-hashes", {})
            r.add("POST", f"/pages/projects/{proj}/deployments", dep_resp)
            r.add("GET", f"/deployments/{dep_id}",
                  {"id": dep_id,
                   "latest_stage": {"name": "deploy", "status": "success"}})
            ss._api = r
            with fast_poll():
                return ss.deploy_folder(acc, tok, proj, Path(td))

        o = run17({"id": "d1", "url": "u1",
                   "aliases": ["birdtrace.pages.dev"]},
                  {"name": proj}, "d1")
        check("[17a] aliases(裸域名补https)",
              o["project_url"] == "https://birdtrace.pages.dev"
              and o["url_source"] == "aliases",
              f'{o["project_url"]}/{o["url_source"]}')
        o = run17({"id": "d2", "url": "u2", "aliases": []},
                  {"name": proj, "subdomain": "birdtrace-xyz.pages.dev"},
                  "d2")
        check("[17b] subdomain",
              o["project_url"] == "https://birdtrace-xyz.pages.dev"
              and o["url_source"] == "subdomain",
              f'{o["project_url"]}/{o["url_source"]}')
        o = run17({"id": "d3",
                   "url": "https://dep123.birdtrace.pages.dev",
                   "aliases": ["not a valid alias"]},
                  {"name": proj}, "d3")
        check("[17c] deployment_url 去掉部署段(非法 alias 忽略)",
              o["project_url"] == "https://birdtrace.pages.dev"
              and o["url_source"] == "deployment_url",
              f'{o["project_url"]}/{o["url_source"]}')
        o = run17({"id": "d4", "url": "u4", "aliases": []},
                  {"name": proj}, "d4")
        check("[17d] fallback",
              o["project_url"] == "https://birdtrace.pages.dev"
              and o["url_source"] == "fallback",
              f'{o["project_url"]}/{o["url_source"]}')
        o = run17({"id": "d5",
                   "url": "https://dep123.birdtrace.pages.dev",
                   "aliases": ["gallery.example.com"]},
                  {"name": proj, "subdomain": "birdtrace.pages.dev"}, "d5")
        check("[17e] 自定义域名 alias 优先于 *.pages.dev",
              o["project_url"] == "https://gallery.example.com"
              and o["url_source"] == "aliases",
              f'{o["project_url"]}/{o["url_source"]}')

    # [18] 轮询期间 cancel_check=True → SyncCancelled
    print("[18] 轮询期间取消")
    with tempfile.TemporaryDirectory() as td, \
            tempfile.TemporaryDirectory() as sd:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dC", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dC",
              {"id": "dC",
               "latest_stage": {"name": "initialize", "status": "active"}})
        ss._api = r

        def cc18():
            # 部署已创建（POST deployments 已发生）之后才取消 → 在轮询期生效
            return any(m == "POST" and tag(p) == "deployments"
                       for m, p, _ in r.calls)

        state18 = Path(sd) / "st"
        try:
            with fast_poll():
                ss.deploy_folder(acc, tok, proj, Path(td),
                                 cancel_check=cc18, state_dir=state18)
            check("[18] 轮询期取消抛 SyncCancelled(带消息)", False)
        except ss.SyncCancelled as e:
            check("[18] 轮询期取消抛 SyncCancelled(带消息)",
                  "部署已提交" in str(e) and "稍后打开网站确认" in str(e),
                  f"str(e)={str(e)!r}")
        check("[18] 已创建部署（取消发生在轮询期）",
              any(m == "POST" and tag(p) == "deployments"
                  for m, p, _ in r.calls))
        check("[18] 不写成功状态",
              not (state18 / "site_sync_state.json").exists())

    # [19] 首轮详情即 finalize/success → 立即成功（阶段顺序表防误等）
    print("[19] 首次轮询已是 finalize/success")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dFz", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dFz",
              {"id": "dFz",
               "latest_stage": {"name": "finalize", "status": "success"}})
        ss._api = r
        with fast_poll():
            out19 = ss.deploy_folder(acc, tok, proj, Path(td))
        polls19 = [c for c in r.calls if tag(c[1]) == "deploy-detail:dFz"]
        check("[19] 首次 GET 到 finalize/success 即成功（不再轮询）",
              out19["id"] == "dFz" and len(polls19) == 1,
              str(len(polls19)))
        r2 = Router()
        r2.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r2.add("GET", "/upload-token", {"jwt": "J"})
        r2.add("POST", "/check-missing", [])
        r2.add("POST", "/upsert-hashes", {})
        r2.add("POST", f"/pages/projects/{proj}/deployments",
               {"id": "dFz2", "url": "u", "aliases": [],
                "latest_stage": {"name": "finalize", "status": "success"}})
        ss._api = r2
        with fast_poll():
            out19b = ss.deploy_folder(acc, tok, proj, Path(td))
        check("[19b] 部署响应自带 finalize/success → 一次详情都不查",
              out19b["id"] == "dFz2"
              and not [c for c in r2.calls if "deployments/dFz2" in c[1]
                       and c[0] == "GET"])

    # [20] 早期阶段失败（build/failure，2026-12-19 实测真实阶段名）→
    #      立即抛错，不等超时
    print("  [20] build 阶段 failure")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dU", "url": "u", "aliases": []})
        r.add("GET", "/deployments/dU",
              {"id": "dU",
               "latest_stage": {"name": "build", "status": "failure"}})
        ss._api = r
        try:
            ss.deploy_folder(acc, tok, proj, Path(td))
            check("[20] 早期阶段失败立即抛 SyncError", False)
        except ss.SyncError as e:
            check("[20] 早期阶段失败立即抛 SyncError",
                  "云端部署失败" in str(e) and "build" in str(e)
                  and "failure" in str(e), str(e))
        polls20 = [c for c in r.calls if tag(c[1]) == "deploy-detail:dU"]
        check("[20] 只查一次详情（不白等到超时）", len(polls20) == 1,
              str(len(polls20)))

    # [21] 未知阶段名 xyz/success → 不当终态，继续等到 deploy/success
    print("[21] 未知阶段名 xyz/success 继续轮询")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dY", "url": "u", "aliases": []})
        polls21 = {"n": 0}

        def detail21(method, path, kw):
            polls21["n"] += 1
            if polls21["n"] == 1:
                return {"id": "dY",
                        "latest_stage": {"name": "xyz", "status": "success"}}
            return {"id": "dY",
                    "latest_stage": {"name": "deploy", "status": "success"}}

        r.add("GET", "/deployments/dY", detail21)
        ss._api = r
        with fast_poll():
            out21 = ss.deploy_folder(acc, tok, proj, Path(td))
        check("[21] 未知阶段 success 不算终态，继续到 deploy/success",
              out21["id"] == "dY" and polls21["n"] == 2, str(polls21["n"]))

    # [22] 轮询 GET 前两次 500、第三次 success → 容错后成功
    print("[22] 轮询单次查询失败容错（500×2 后 success）")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dR", "url": "u", "aliases": []})
        polls22 = {"n": 0}

        def detail22(method, path, kw):
            polls22["n"] += 1
            if polls22["n"] <= 2:
                raise ss.SyncError("HTTP 500", status=500)
            return {"id": "dR",
                    "latest_stage": {"name": "deploy", "status": "success"}}

        r.add("GET", "/deployments/dR", detail22)
        ss._api = r
        with fast_poll():
            out22 = ss.deploy_folder(acc, tok, proj, Path(td))
        check("[22] 两次 500 后拿到 success → 部署成功",
              out22["id"] == "dR" and polls22["n"] == 3, str(polls22["n"]))

    # [23] 轮询一直 500 → 超时抛「部署结果未知」，文案含失败次数
    print("[23] 轮询一直 500 → 超时")
    with tempfile.TemporaryDirectory() as td:
        r = Router()
        r.add("GET", f"/pages/projects/{proj}", {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        r.add("POST", "/check-missing", [])
        r.add("POST", "/upsert-hashes", {})
        r.add("POST", f"/pages/projects/{proj}/deployments",
              {"id": "dR2", "url": "u", "aliases": []})
        polls23 = {"n": 0}

        def detail23(method, path, kw):
            polls23["n"] += 1
            raise ss.SyncError("HTTP 500", status=500)

        r.add("GET", "/deployments/dR2", detail23)
        ss._api = r
        try:
            with fast_poll(interval=0.01, timeout=0.05):
                ss.deploy_folder(acc, tok, proj, Path(td))
            check("[23] 一直 500 → 超时抛「部署结果未知」", False)
        except ss.SyncError as e:
            m = re.search(r"期间有 (\d+) 次状态查询失败", str(e))
            check("[23] 一直 500 → 超时抛「部署结果未知」",
                  "部署结果未知" in str(e) and bool(m) and int(m.group(1)) >= 2,
                  f"str(e)={str(e)!r}")
        check("[23] 失败的轮询都在上限内发生", polls23["n"] >= 2,
              str(polls23["n"]))

    # [24] 分页上限 25（2026-12-19 真实接口实测，DEPLOY_PAGE_SIZE=25）：
    #      >25 条部署按 25/页多页清理成功；假列表接口按真实约束拒绝
    #      per_page>25 / page<1（400/8000024），越界页 200+空数组
    print("[24] 分页上限 25: 多页清理 + 假接口拒绝非法参数")
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        # 30 条部署 = 2 条生产(当前+回滚,保留) + 28 条同分支 preview
        # (最新 1 条保留,27 条待删)；按 25/页 → 恰 2 页
        deps24 = []
        for i in range(2):
            deps24.append({"id": f"prod{i}", "environment": "production",
                           "url": f"u-prod{i}",
                           "created_on": f"2026-12-18T00:00:{i + 10:02d}Z",
                           "deployment_trigger": {"metadata": {
                               "branch": "main", "commit_hash": f"c{i}"}}})
        for i in range(28):
            deps24.append({"id": f"prev{i:02d}", "environment": "preview",
                           "url": f"u-prev{i:02d}",
                           "created_on": f"2026-12-17T00:00:{i:02d}Z",
                           "deployment_trigger": {"metadata": {
                               "branch": "feat", "commit_hash": f"f{i}"}}})
        deps24.sort(key=lambda d: d["created_on"], reverse=True)  # 新→旧
        calls24: list = []

        def api24(method, path, token, **kw):
            calls24.append((method, path, kw))
            if method == "GET" and path.endswith("upload-token"):
                return {"jwt": "J"}
            if method == "GET" and path.endswith(f"/pages/projects/{proj}"):
                return {"name": proj, "subdomain": f"{proj}.pages.dev"}
            if method == "GET" and re.search(r"/deployments\?page=", path):
                m = re.search(r"page=(\d+)&per_page=(\d+)", path)
                page, per_page = int(m.group(1)), int(m.group(2))
                if per_page > 25 or page < 1:      # 真实约束(硬编码 25)
                    raise ss.SyncError(
                        "Invalid list options provided. Review the `page` "
                        "or `per_page` parameter.", status=400,
                        cf_code=8000024)
                start = (page - 1) * per_page
                chunk = deps24[start:start + per_page]
                env24 = {"success": True, "result": chunk,
                         "result_info": {"page": page, "per_page": per_page,
                                         "count": len(chunk),
                                         "total_count": len(deps24),
                                         "total_pages": max(
                                             1, -(-len(deps24) // per_page))}}
                return env24 if kw.get("raw") else env24["result"]
            if method == "GET" and path.endswith("/deployments/d-new"):
                return {"id": "d-new",
                        "latest_stage": {"name": "deploy",
                                         "status": "success"},
                        "stages": [{"name": "queued", "status": "success"},
                                   {"name": "initialize", "status": "success"},
                                   {"name": "clone_repo", "status": "success"},
                                   {"name": "build", "status": "success"},
                                   {"name": "deploy", "status": "success"}]}
            if method == "POST" and path == "/pages/assets/check-missing":
                return [ss.file_hash(Path(td) / "a.html")]
            if method == "POST" and path == "/pages/assets/upload":
                return []
            if method == "POST" and path == "/pages/assets/upsert-hashes":
                return {}
            if method == "POST" and path.endswith("/deployments"):
                return {"id": "d-new", "environment": "production",
                        "url": "https://abc123.d-new.pages.dev",
                        "aliases": None,
                        "created_on": "2026-12-19T00:00:00Z",
                        "deployment_trigger": {"metadata": {
                            "branch": "main", "commit_hash": "cnew"}}}
            if method == "DELETE":
                return {}
            raise AssertionError(f"{method} {path}")

        ss._api = api24
        with fast_poll():
            out24 = ss.deploy_folder(acc, tok, proj, Path(td))
        cl24 = out24.get("cleanup") or {}
        check("[24] 30 条部署按 25/页 2 页取完,清理 27 条旧预览部署",
              cl24.get("status") == "done" and cl24.get("deleted_count") == 27
              and cl24.get("kept_count") == 3 and cl24.get("page_count") == 2,
              f"(status={cl24.get('status')},deleted={cl24.get('deleted_count')},"
              f"kept={cl24.get('kept_count')},pages={cl24.get('page_count')})")
        list_paths = [p for m, p, _k in calls24
                      if m == "GET" and re.search(r"/deployments\?page=", p)]
        pps = [int(re.search(r"per_page=(\d+)", p).group(1))
               for p in list_paths]
        check("[24] 应用列表请求恰 2 页且 per_page≤25",
              len(list_paths) == 2 and pps == [25, 25],
              f"(实测 {pps})")
        for badq, tag24 in (("page=1&per_page=26", "per_page=26"),
                            ("page=1&per_page=100", "per_page=100"),
                            ("page=0&per_page=10", "page=0")):
            try:
                ss._api("GET", f"/accounts/{acc}/pages/projects/{proj}"
                        f"/deployments?{badq}", tok, timeout=60, raw=True)
                check(f"[24] 非法参数 {tag24} 被假接口拒绝", False)
            except ss.SyncError as e:
                check(f"[24] 非法参数 {tag24} 被假接口拒绝(400/8000024)",
                      e.status == 400 and e.cf_code == 8000024,
                      f"{e.status}/{e.cf_code}")
        js24 = ss._api("GET", f"/accounts/{acc}/pages/projects/{proj}"
                       f"/deployments?page=3&per_page=25", tok,
                       timeout=60, raw=True)
        check("[24] 越界页 200+空数组",
              js24.get("result") == []
              and js24.get("result_info", {}).get("count") == 0
              and js24.get("result_info", {}).get("total_pages") == 2,
              f"(result_info={js24.get('result_info')})")

    # [25] 同步成功后自动写 site_url
    print("[25] 同步成功自动写入网站地址(接口真实网址)")
    class SiteLib:
        def __init__(self, site_url=""):
            self.store = {}
            if site_url:
                self.store["site_url"] = site_url
            self.writes = []

        def get_setting(self, k, d=""):
            return self.store.get(k, d)

        def set_setting(self, k, v):
            self.writes.append((k, v))
            self.store[k] = v

    def run25(lib_obj, dep_resp=None, proj_resp=None, dep_id="d25",
              fail_step=None):
        r = Router()
        r.add("GET", f"/pages/projects/{proj}",
              proj_resp or {"name": proj})
        r.add("GET", "/upload-token", {"jwt": "J"})
        if fail_step == "api":
            r.add("POST", "/check-missing",
                  ss.SyncError("HTTP 500", status=500))
        else:
            r.add("POST", "/check-missing", [])
            r.add("POST", "/upsert-hashes", {})
            r.add("POST", f"/pages/projects/{proj}/deployments",
                  dep_resp or {"id": dep_id, "url": "u", "aliases": []})
            detail = {"id": dep_id,
                      "latest_stage": {"name": "deploy",
                                       "status": "failure"}}
            if fail_step != "deploy_fail":
                detail = {"id": dep_id,
                          "latest_stage": {"name": "deploy",
                                           "status": "success"}}
            r.add("GET", f"/deployments/{dep_id}", detail)
        ss._api = r
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.html").write_text("<html>A</html>",
                                             encoding="utf-8")
            try:
                with fast_poll():
                    out = ss.deploy_folder(
                        acc, tok, proj, Path(td), cleanup=False,
                        lib=lib_obj)
                return out, None
            except Exception as exc:  # noqa: BLE001
                return None, exc

    fl25a = SiteLib()
    out25a, err25a = run25(fl25a, dep_resp={
        "id": "d25", "url": "https://abc123.birdtrace.pages.dev",
        "aliases": ["https://birdtrace-real.pages.dev"]})
    check("[25a] 成功把接口 aliases 真实网址写入 site_url",
          err25a is None
          and fl25a.store.get("site_url")
          == "https://birdtrace-real.pages.dev"
          and out25a.get("site_url_result") == "updated"
          and fl25a.store.get("site_url") != "https://birdtrace.pages.dev",
          f"({fl25a.store.get('site_url')})")

    fl25b = SiteLib()
    out25b, err25b = run25(fl25b, dep_resp={
        "id": "d25", "url": "u", "aliases": []},
        proj_resp={"name": proj, "subdomain": "birdtrace-xyz.pages.dev"})
    check("[25b] 项目名被占加后缀: 写接口 subdomain 而非项目名拼接",
          err25b is None
          and fl25b.store.get("site_url") == "https://birdtrace-xyz.pages.dev"
          and out25b.get("url_source") == "subdomain",
          f"({fl25b.store.get('site_url')})")

    fl25c = SiteLib()
    out25c, err25c = run25(fl25c, dep_resp={
        "id": "d25", "url": "u", "aliases": []},
        proj_resp={"name": proj})
    check("[25c] fallback(项目名拼接)不写入 site_url",
          err25c is None and out25c.get("url_source") == "fallback"
          and "site_url" not in fl25c.store
          and out25c.get("site_url_result") == "skipped_no_real_url")

    fl25d = SiteLib("https://birds.example.com")
    out25d, err25d = run25(fl25d, dep_resp={
        "id": "d25", "url": "https://abc123.birdtrace.pages.dev",
        "aliases": ["https://birdtrace.pages.dev"]})
    check("[25d] 已有自定义域名 site_url 不被覆盖",
          err25d is None
          and fl25d.store.get("site_url") == "https://birds.example.com"
          and out25d.get("site_url_result") == "preserved_custom_domain")

    fl25e = SiteLib()
    out25e, err25e = run25(fl25e, dep_resp={
        "id": "d25", "url": "https://abc123.birdtrace.pages.dev",
        "aliases": ["gallery.example.com"]})
    check("[25e] 接口返回自定义域名 alias: 作为最终网址写入 site_url",
          err25e is None
          and out25e.get("project_url") == "https://gallery.example.com"
          and fl25e.store.get("site_url") == "https://gallery.example.com",
          f"({fl25e.store.get('site_url')})")

    fl25f = SiteLib("https://old-birdtrace.pages.dev")
    out25f, err25f = run25(fl25f, fail_step="deploy_fail")
    check("[25f] 部署失败: 不改写 site_url",
          out25f is None and isinstance(err25f, ss.SyncError)
          and fl25f.store.get("site_url")
          == "https://old-birdtrace.pages.dev",
          f"(err={err25f!r})")

    fl25g = SiteLib()
    out25g, err25g = run25(fl25g, fail_step="api")
    check("[25g] 接口失败: 不写入 site_url",
          out25g is None and isinstance(err25g, ss.SyncError)
          and "site_url" not in fl25g.store,
          f"(err={err25g!r})")

    fl25h = SiteLib("https://birdtrace.pages.dev")
    out25h, err25h = run25(fl25h, dep_resp={
        "id": "d25", "url": "https://abc123.birdtrace.pages.dev",
        "aliases": ["https://birdtrace-xyz.pages.dev"]})
    check("[25h] 旧 *.pages.dev 地址被接口真实网址更新",
          err25h is None
          and fl25h.store.get("site_url") == "https://birdtrace-xyz.pages.dev",
          f"({fl25h.store.get('site_url')})")

    # [26] ensure_project 项目名冲突: 有限次随机后缀重试
    print("[26] ensure_project 重名冲突: 随机后缀重试(有限次)")
    import types

    orig_suffix_fn = ss._suffixed_project_name
    orig_secrets = ss.secrets
    try:
        names26 = ["birdtrace-a1b1", "birdtrace-c2c2"]
        seq26 = iter(names26)
        ss._suffixed_project_name = lambda p: next(seq26)
        r26 = Router()
        r26.add("GET", f"/pages/projects/{proj}",
                ss.SyncError("not found", status=404))
        created26 = []

        def create26(method, path, kw):
            nm = (kw.get("json_body") or {}).get("name")
            created26.append(nm)
            if len(created26) == 1:
                raise ss.SyncError(
                    "A project with this name already exists", status=400,
                    cf_code=8000005)
            return {"name": nm, "subdomain": nm + ".pages.dev",
                    "production_branch": "main"}

        r26.add("POST", "/pages/projects", create26)
        ss._api = r26
        p26 = ss.ensure_project(acc, tok, proj)
        check("[26a] 冲突后自动加随机后缀创建成功",
              p26.get("name") == "birdtrace-a1b1"
              and created26 == [proj, "birdtrace-a1b1"],
              f'{p26.get("name")} / {created26}')
        check("[26a2] 后缀项目名合法且 ≤32 字符",
              ss.valid_project_name(p26["name"])
              and len(p26["name"]) <= 32
              and p26.get("subdomain") == "birdtrace-a1b1.pages.dev")

        # 冲突重试耗尽 → 有限次数后明确报错
        r26b = Router()
        r26b.add("GET", f"/pages/projects/{proj}",
                 ss.SyncError("not found", status=404))
        r26b.add("POST", "/pages/projects",
                 ss.SyncError("A project with this name already exists",
                              status=409))
        ss._api = r26b
        seq26b = iter(["birdtrace-0001", "birdtrace-0002", "birdtrace-0003",
                       "birdtrace-0004", "birdtrace-0005",
                       "birdtrace-0006", "birdtrace-0007"])
        ss._suffixed_project_name = lambda p: next(seq26b)
        try:
            ss.ensure_project(acc, tok, proj)
            check("[26b] 冲突重试耗尽应抛 SyncError", False)
        except ss.SyncError as e:
            posts26b = [c for c in r26b.calls if c[0] == "POST"]
            check("[26b] 冲突重试耗尽: 有限次数后报错",
                  "已被占用" in str(e)
                  and f"{ss.PROJECT_NAME_RETRIES}" in str(e)
                  and len(posts26b) == 1 + ss.PROJECT_NAME_RETRIES,
                  f"{str(e)[:80]} / posts={len(posts26b)}")

        # 非冲突错误不重试
        r26c = Router()
        r26c.add("GET", f"/pages/projects/{proj}",
                 ss.SyncError("not found", status=404))
        r26c.add("POST", "/pages/projects",
                 ss.SyncError("Token 无效或已过期", status=401))
        ss._api = r26c
        try:
            ss.ensure_project(acc, tok, proj)
            check("[26c] 非冲突错误应原样上抛", False)
        except ss.SyncError as e:
            check("[26c] 非冲突错误(401)不重试且原样上抛",
                  "Token 无效" in str(e)
                  and len([c for c in r26c.calls
                           if c[0] == "POST"]) == 1,
                  str(e))

        # 最长 32 字项目名加后缀仍合法
        ss._suffixed_project_name = orig_suffix_fn
        ss.secrets = types.SimpleNamespace(token_hex=lambda n: "ab12")
        cand26 = ss._suffixed_project_name("x" * 32)
        check("[26d] 32 字符项目名加后缀仍合法(≤32)",
              ss.valid_project_name(cand26) and len(cand26) <= 32
              and cand26.endswith("-ab12"), cand26)
    finally:
        ss._suffixed_project_name = orig_suffix_fn
        ss.secrets = orig_secrets

    # [27] deploy_folder 项目名冲突: 后续接口/网址/设置全按实际项目名
    print("[27] deploy_folder 项目名冲突: 全链按实际后缀项目名")
    orig_suffix_fn = ss._suffixed_project_name
    try:
        ss._suffixed_project_name = lambda p: "birdtrace-ab12"
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.html").write_text("<html>A</html>",
                                             encoding="utf-8")
            r27 = Router()
            r27.add("GET", f"/pages/projects/{proj}",
                    ss.SyncError("not found", status=404))
            post27 = []

            def create27(method, path, kw):
                nm = (kw.get("json_body") or {}).get("name")
                post27.append(nm)
                if nm == proj:
                    raise ss.SyncError(
                        "A project with this name already exists",
                        status=400)
                return {"name": nm, "subdomain": nm + ".pages.dev"}

            r27.add("POST", "/pages/projects", create27)
            r27.add("GET", "/upload-token", {"jwt": "J27"})
            r27.add("POST", "/check-missing", [])
            r27.add("POST", "/upsert-hashes", {})
            r27.add("POST", "/birdtrace-ab12/deployments",
                    {"id": "d27", "url": "u27", "aliases": []})
            r27.add("GET", "/deployments/d27",
                    {"id": "d27",
                     "latest_stage": {"name": "deploy",
                                      "status": "success"}})
            ss._api = r27
            lib27 = SiteLib()
            with fast_poll():
                out27 = ss.deploy_folder(acc, tok, proj, Path(td),
                                         cleanup=False, lib=lib27)
            paths27 = [p for _m, p, _kw in r27.calls]
            check("[27a] 冲突后缀后 upload/deploy 全用实际项目名",
                  post27 == [proj, "birdtrace-ab12"]
                  and all("/birdtrace-ab12/" in p
                          or p.endswith("/pages/projects")
                          or "/pages/assets/" in p
                          for p in paths27[1:]),
                  str(paths27))
            check("[27b] 返回实际项目名/subdomain 真实网址",
                  out27.get("project") == "birdtrace-ab12"
                  and out27.get("requested_project") == proj
                  and out27.get("project_url")
                  == "https://birdtrace-ab12.pages.dev"
                  and out27.get("url_source") == "subdomain",
                  f'{out27.get("project_url")}/{out27.get("url_source")}')
            check("[27c] 实际项目名写回设置并回写 site_url",
                  lib27.store.get("cf_pages_project") == "birdtrace-ab12"
                  and lib27.store.get("site_url")
                  == "https://birdtrace-ab12.pages.dev",
                  str(lib27.store))

        # 返回名既非请求名也非「请求名-」前缀 → 仍中止
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.html").write_text("<html>A</html>",
                                             encoding="utf-8")
            r27d = Router()
            r27d.add("GET", f"/pages/projects/{proj}",
                     ss.SyncError("not found", status=404))
            r27d.add("POST", "/pages/projects",
                     {"name": "totally-other"})
            ss._api = r27d
            try:
                ss.deploy_folder(acc, tok, proj, Path(td))
                check("[27d] 项目名异常不一致应中止", False)
            except ss.SyncError as e:
                check("[27d] 项目名异常不一致仍中止(未上传)",
                      "不一致" in str(e) and "未上传任何文件" in str(e),
                      str(e))
                check("[27d2] 未调用 upload-token",
                      not any("upload-token" in p
                              for _m, p, _kw in r27d.calls))

        # 长项目名(32 字符)加后缀截断后仍被认可
        long_name = "a" * 32
        long_cand = long_name[:27] + "-ab12"
        ss._suffixed_project_name = lambda p: long_cand
        r27e = Router()
        r27e.add("GET", f"/pages/projects/{long_name}",
                 ss.SyncError("not found", status=404))
        seen27e = []

        def create27e(m, pth, kw):
            nm = (kw.get("json_body") or {}).get("name")
            seen27e.append(nm)
            if nm == long_name:
                raise ss.SyncError(
                    "A project with this name already exists", status=409)
            return {"name": nm, "subdomain": nm + ".pages.dev"}

        r27e.add("POST", "/pages/projects", create27e)
        ss._api = r27e
        actual27e, info27e = ss.prepare_project(acc, tok, long_name)
        check("[27e] 32 字符项目名冲突后缀被 prepare_project 认可",
              actual27e == long_cand and len(actual27e) == 32
              and info27e.get("name") == long_cand
              and seen27e == [long_name, long_cand],
              f"{actual27e} / {seen27e}")
    finally:
        ss._suffixed_project_name = orig_suffix_fn

    # [28] force=True 强制全量重传：跳过 check-missing，全部文件上传
    print("[28] force=True 强制全量重传: 跳过 check-missing, 全部文件上传")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "a.html").write_text("<html>A</html>", encoding="utf-8")
        (root / "s").mkdir()
        (root / "s" / "b.css").write_text("body{}", encoding="utf-8")
        h_a = ss.file_hash(root / "a.html")
        h_b = ss.file_hash(root / "s" / "b.css")
        r28 = Router()
        r28.add("GET", f"/pages/projects/{proj}",
                {"name": proj, "subdomain": f"{proj}.pages.dev"})
        r28.add("GET", "/upload-token", {"jwt": "J28"})
        # 即使 check-missing 会返回空（云端全有），force 也不应调用它
        r28.add("POST", "/pages/assets/check-missing", [])
        r28.add("POST", "/pages/assets/upload", [])
        r28.add("POST", "/pages/assets/upsert-hashes", {})
        r28.add("POST", f"/pages/projects/{proj}/deployments",
                {"id": "dep28", "url": "u28", "aliases": []})
        r28.add("GET", "/deployments/dep28",
                {"id": "dep28",
                 "latest_stage": {"name": "deploy", "status": "success"}})
        orig_api28 = ss._api
        ss._api = r28
        try:
            with fast_poll():
                out28 = ss.deploy_folder(acc, tok, proj, root, force=True)
        finally:
            ss._api = orig_api28
        seq28 = [(m, tag(p)) for m, p, _kw in r28.calls]
        seq28_tags = [t for _m, t in seq28]
        check("[28] force=True 不调用 check-missing",
              "check-missing" not in seq28_tags, str(seq28_tags))
        ups28 = [kw["json_body"] for m, p, kw in r28.calls
                 if p == "/pages/assets/upload"]
        up_keys = sorted(it["key"] for payload in ups28 for it in payload)
        check("[28b] force=True 上传全部文件(2个)",
              len(ups28) == 1 and up_keys == sorted([h_a, h_b]),
              f"{len(ups28)} 批 / {up_keys}")
        upsert28 = [kw["json_body"]["hashes"] for m, p, kw in r28.calls
                    if p == "/pages/assets/upsert-hashes"]
        check("[28c] force=True 仍 upsert 全部哈希",
              len(upsert28) == 1
              and sorted(upsert28[0]) == sorted([h_a, h_b]),
              str(upsert28))
        check("[28d] 顺序 project→token→upload→upsert→deployments→轮询",
              seq28_tags == ["project", "token", "upload", "upsert-hashes",
                             "deployments", "deploy-detail:dep28"],
              str(seq28_tags))
        check("[28e] force=True 仍创建部署并返回结果",
              out28.get("id") == "dep28", str(out28.get("id")))

        # 对照: 同一目录默认 force=False 仍走 check-missing 增量查询
        r28b = Router()
        r28b.add("GET", f"/pages/projects/{proj}",
                 {"name": proj, "subdomain": f"{proj}.pages.dev"})
        r28b.add("GET", "/upload-token", {"jwt": "J28b"})
        r28b.add("POST", "/pages/assets/check-missing", [])
        r28b.add("POST", "/pages/assets/upsert-hashes", {})
        r28b.add("POST", f"/pages/projects/{proj}/deployments",
                 {"id": "dep28b", "url": "u28b", "aliases": []})
        r28b.add("GET", "/deployments/dep28b",
                 {"id": "dep28b",
                  "latest_stage": {"name": "deploy", "status": "success"}})
        ss._api = r28b
        try:
            with fast_poll():
                ss.deploy_folder(acc, tok, proj, root)
        finally:
            ss._api = orig_api28
        tags28b = [tag(p) for _m, p, _kw in r28b.calls]
        check("[28f] 默认 force=False 仍调用 check-missing 且无上传",
              "check-missing" in tags28b and "upload" not in tags28b,
              str(tags28b))

    # 汇总
    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
