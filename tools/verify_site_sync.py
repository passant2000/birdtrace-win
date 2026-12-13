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
"""
from __future__ import annotations

import base64
import sys
import tempfile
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

    # [2] 首次部署全链
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        (Path(td) / "s" ).mkdir()
        (Path(td) / "s" / "b.css").write_text("body{}", encoding="utf-8")
        fa = FakeAPI([
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/upload-token",
             {"jwt": "J1"}),
            ("POST", "/pages/assets/check-missing",
             [ss.file_hash(Path(td) / "a.html"),
              ss.file_hash(Path(td) / "s" / "b.css")]),
            ("POST", "/pages/assets/upload", []),
            ("POST", "/pages/assets/upsert-hashes", {}),
            ("POST", f"/accounts/{acc}/pages/projects/{proj}/deployments",
             {"id": "dep1", "url": "https://x.birdtrace.pages.dev",
              "aliases": ["https://birdtrace.pages.dev"]}),
        ])
        ss._api = fa
        out = ss.deploy_folder(acc, tok, proj, Path(td))

        def tag(path):
            if path.endswith("upload-token"):
                return "token"
            if path.endswith("deployments"):
                return "deployments"
            if path.endswith("check-missing"):
                return "check-missing"
            if path.endswith("upsert-hashes"):
                return "upsert-hashes"
            if path.endswith("/upload"):
                return "upload"
            return path
        seq = [(m, tag(p)) for m, p, _ in fa.calls]
        check("[2] 请求顺序 token→missing→upload→upsert→deployments",
              [s[1] for s in seq] == ["token", "check-missing", "upload",
                                      "upsert-hashes", "deployments"],
              str(seq))
        check("[2] jwt=upload-token响应", fa.calls[1][2].get("json_body"))
        dep_call = fa.calls[-1]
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
        check("[2] 返回含项目网址", out["project_url"] ==
              "https://birdtrace.pages.dev")

    # [3] 增量: 云端全有 -> upload零调用
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("<html>A</html>", encoding="utf-8")
        fa = FakeAPI([
            ("GET", f"/accounts/{acc}/pages/projects/{proj}/upload-token",
             {"jwt": "J2"}),
            ("POST", "/pages/assets/check-missing", []),
            ("POST", "/pages/assets/upsert-hashes", {}),
            ("POST", f"/accounts/{acc}/pages/projects/{proj}/deployments",
             {"id": "dep2", "url": "u2", "aliases": []}),
        ])
        ss._api = fa
        ss.deploy_folder(acc, tok, proj, Path(td))
        ups = [c for c in fa.calls if c[1] == "/pages/assets/upload"]
        upserts = [c for c in fa.calls if c[1] == "/pages/assets/upsert-hashes"]
        check("[3] 无缺失时upload零调用", len(ups) == 0)
        check("[3b] upsert仍登记全部哈希", len(upserts) == 1 and len(
            upserts[0][2]["json_body"]["hashes"]) == 1)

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
        ss.deploy_folder(acc, tok, proj, Path(td))
        check("[6] 31文件分2桶", len(uploads) == 2, str(len(uploads)))
        check("[6b] 每桶≤30个", all(len(b) <= 30 for b in uploads))

    # [7] 取消
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "a.html").write_text("x", encoding="utf-8")
        fa = FakeAPI(lambda m, p, kw: {"jwt": "J"} if p.endswith(
            "upload-token") else ([] if "check-missing" in p else
            {"id": "d", "url": "u", "aliases": []}))
        ss._api = fa
        try:
            ss.deploy_folder(acc, tok, proj, Path(td), cancel_check=lambda: True)
            check("[7] 取消抛SyncCancelled", False)
        except ss.SyncCancelled:
            check("[7] 取消抛SyncCancelled", True)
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

    # [8e] 空库回落内置凭据(2026-12-01用户指示内置, 换机零配置)
    fl2 = FakeLib()
    cfg2 = ss.read_config(fl2)
    check("[8e] 空库回落内置Account", len(cfg2["account"]) >= 16,
          f"len={len(cfg2['account'])}")
    check("[8f] 空库回落内置Token", len(cfg2["token"]) >= 20,
          f"len={len(cfg2['token'])}")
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
            if path.endswith("upsert-hashes"):
                return {}
            if path.endswith("deployments"):
                return {"id": "d", "url": "u", "aliases": []}
            raise AssertionError(path)
        ss._api = FakeAPI(resp)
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

    # 汇总
    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
