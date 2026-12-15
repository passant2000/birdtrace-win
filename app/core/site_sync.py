# -*- coding: utf-8 -*-
"""静态站一键同步到 Cloudflare Pages（1.0 后功能，用户定案"同步到云端"）。

流程 = wrangler pages deploy 直传同款（wrangler 3.100.0 api/pages/deploy.ts 核实）：
  1. GET  /accounts/{acc}/pages/projects/{proj}/upload-token        -> {jwt}
  2. POST /pages/assets/check-missing {hashes}                      -> 缺失哈希列表
  3. POST /pages/assets/upload  [{key,value(b64),metadata,base64}]  分桶补传
  4. POST /pages/assets/upsert-hashes {hashes}                      登记全部哈希
  5. POST /accounts/{acc}/pages/projects/{proj}/deployments
       multipart(manifest=JSON)，不带 branch = 生产部署
项目不存在时自动创建（production_branch=main）。

哈希 = blake3( base64(文件内容) + 扩展名(无点) ) 的 hex 前 32 字符
（wrangler pages/hash.ts 同款，"blake3(base64+ext)" 不是对原始字节）。
增量 = Cloudflare 按 hash 判断缺失，已上传过的内容不再传。

设置存储（settings 表）：
  cf_account_id  明文（非机密）
  cf_pages_token 混淆存储（异或+base64，防明文 grep；非对抗逆向）
  cf_pages_project 项目名，默认 birdtrace，决定网址 <名>.pages.dev
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import uuid
from pathlib import Path

from ..i18n import t

API_BASE = "https://api.cloudflare.com/client/v4"
# 硬上限（Cloudflare Pages 官方限制，超限提前报错省得上传一半失败）
MAX_FILES = 20000
MAX_FILE_BYTES = 25 * 1024 * 1024        # 单文件 25MiB
UPLOAD_BUCKET_FILES = 30                 # 单次 upload 请求文件数上限
UPLOAD_BUCKET_BYTES = 24 * 1024 * 1024   # 单次 upload 请求 base64 总量上限
CHECK_CHUNK = 1000                       # check-missing 单次哈希数

_MASK = b"BirdTraceWin-CF-2026"


class SyncError(RuntimeError):
    """同步失败（信息可直接展示给用户）。"""
    def __init__(self, msg: str, status: int = 0, cf_code: int = 0):
        super().__init__(msg)
        self.status = status
        self.cf_code = cf_code


# ---- 设置存取 ----

def obfuscate(s: str) -> str:
    data = s.encode("utf-8")
    out = bytes(a ^ _MASK[i % len(_MASK)] for i, a in enumerate(data))
    return base64.b64encode(out).decode("ascii")


def deobfuscate(s: str) -> str:
    if not s:
        return ""
    try:
        raw = base64.b64decode(s)
        return bytes(a ^ _MASK[i % len(_MASK)]
                     for i, a in enumerate(raw)).decode("utf-8")
    except Exception:
        return ""


# 2026-12-02: 内置凭据改为**本地密钥文件**模式——credentials_local.py 已入
# .gitignore, 只存在构建机; 个人版打包时被 PyInstaller 打进 exe(成品行为
# 与旧"混淆常量写死源码"完全一致), git 仓库永远看不到凭据。fresh clone
# (开源版)无此文件 → 默认值为空, 同步/搜索需在设置页自填, 构建照常成功。
# 换 Key: 改 credentials_local.py 重打包, 或运行期设置页粘贴覆盖(存库)。
try:
    from .credentials_local import CF_ACCOUNT as DEFAULT_CF_ACCOUNT
    from .credentials_local import CF_TOKEN as DEFAULT_CF_TOKEN
except ImportError:          # 开源版/fresh clone: 无本地凭据文件
    DEFAULT_CF_ACCOUNT = ""
    DEFAULT_CF_TOKEN = ""


def read_config(lib) -> dict:
    """(account_id, token, project) —— 自填优先, 留空用内置值。"""
    acc = ((lib.get_setting("cf_account_id", "") or "").strip()
           or DEFAULT_CF_ACCOUNT)
    token = (deobfuscate(lib.get_setting("cf_pages_token", "")).strip()
             or DEFAULT_CF_TOKEN)
    project = (lib.get_setting("cf_pages_project", "") or "").strip() or "birdtrace"
    return {"account": acc, "token": token, "project": project}


def save_token(lib, token: str):
    lib.set_setting("cf_pages_token", obfuscate((token or "").strip()))


def save_account(lib, account: str):
    lib.set_setting("cf_account_id", (account or "").strip())


def save_project(lib, project: str):
    project = (project or "").strip() or "birdtrace"
    if not valid_project_name(project):
        raise SyncError(t(
            "项目名只能是小写字母、数字和短横线（1~32个字符）",
            "Project name may only contain lowercase letters, digits and "
            "hyphens (1-32 chars)"))
    lib.set_setting("cf_pages_project", project)


def valid_project_name(name: str) -> bool:
    return 1 <= len(name) <= 32 and all(
        c.islower() or c.isdigit() or c == "-" for c in name)


# ---- HTTP 基座 ----

def _api(method: str, path: str, token: str, *, json_body=None,
         raw_body=None, content_type: str = "", timeout: int = 120):
    """调用 Cloudflare API，成功返回 result；失败抛 SyncError。

    网络: 先走系统默认(urllib自动取环境/注册表代理)，失败后绕过代理
    直连重试一次—— Clash 半死不活时 api.cloudflare.com 本身可直连。
    """
    import urllib.error
    import urllib.request
    data = None
    headers = {"Authorization": f"Bearer {token}"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif raw_body is not None:
        data = raw_body
        if content_type:
            headers["Content-Type"] = content_type
    req = urllib.request.Request(API_BASE + path, data=data, method=method,
                                 headers=headers)
    status, body = None, None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    except (urllib.error.URLError, OSError):
        # 系统代理失败 → 绕过代理直连重试一次
        try:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=timeout) as r:
                status, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise SyncError(t(
                "网络请求失败：请检查网络/代理后重试"
                "（需能访问 api.cloudflare.com）",
                "Network request failed: check your network/proxy "
                "(api.cloudflare.com must be reachable)")) from e
    try:
        js = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        js = None
    ok = status < 400 and isinstance(js, dict) and js.get("success") is True
    if not ok:
        msg = _error_text(status, js)
        cf_code = 0
        if isinstance(js, dict) and js.get("errors"):
            try:
                cf_code = int(js["errors"][0].get("code", 0))
            except (TypeError, ValueError):
                cf_code = 0
        raise SyncError(msg, status=status, cf_code=cf_code)
    return js.get("result")


def _error_text(status: int, js) -> str:
    if isinstance(js, dict) and js.get("errors"):
        parts = []
        for e in js["errors"][:2]:
            parts.append(f"{e.get('message', '')} (code {e.get('code')})")
        return "; ".join(p for p in parts if p.strip("(code 0)")) or str(js)
    if status == 401:
        return t("Token 无效或已过期", "Token invalid or expired")
    if status == 403:
        return t("Token 权限不足（需要 Cloudflare Pages - Edit 权限）",
                 "Token lacks permission (Cloudflare Pages - Edit required)")
    return f"HTTP {status}"


# ---- 哈希与清单（wrangler hash.ts 同款）----

def file_hash(path: Path) -> str:
    """blake3( base64(内容) + 扩展名无点 ) 前 32 位 hex。"""
    import blake3
    data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    ext = Path(path).suffix.lstrip(".")
    return blake3.blake3((data + ext).encode("utf-8")).hexdigest()[:32]


def content_type_for(name: str) -> str:
    # .webmanifest 显式映射(WP-WEB): 部分平台/旧版 Python 的 mimetypes
    # 认不出该后缀会落成 octet-stream, 浏览器会因此忽略整个 manifest。
    if str(name).lower().endswith(".webmanifest"):
        return "application/manifest+json"
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def scan_folder(folder: Path) -> list[dict]:
    """遍历文件夹 -> [{rel, path, size, hash}]，rel 用正斜杠。"""
    folder = Path(folder)
    files = []
    for root, _dirs, names in os.walk(folder):
        for n in names:
            p = Path(root) / n
            rel = p.relative_to(folder).as_posix()
            files.append({"rel": rel, "path": str(p),
                          "size": p.stat().st_size})
    files.sort(key=lambda f: f["rel"])
    return files


def build_manifest(folder: Path, progress=None) -> tuple[dict, list[dict]]:
    """返回 (manifest{"/rel": hash}, files)。"""
    files = scan_folder(folder)
    if len(files) > MAX_FILES:
        raise SyncError(t(
            f"文件数超过 Cloudflare Pages 上限（{MAX_FILES} 个）：本站 {len(files)} 个",
            f"Site has {len(files)} files, above the Cloudflare Pages limit "
            f"({MAX_FILES})"))
    # 收口与长远 WP-M M4 预检: 将到上限的 95% 就先停下（此刻还没上传任何
    # 内容），并说明哪类文件太多、建议怎么办——不要传到一半才失败。
    if len(files) > MAX_FILES * 95 // 100:
        kinds: dict[str, int] = {}
        for f in files:
            ext = Path(f["rel"]).suffix.lower().lstrip(".") or "other"
            kinds[ext] = kinds.get(ext, 0) + 1
        top_ext = max(kinds, key=lambda k: kinds[k])
        kind_name = {"webp": t("图片(webp)", "images(webp)"),
                     "html": t("页面(html)", "pages(html)")}.get(
            top_ext, t(f"{top_ext} 文件", f"{top_ext} files"))
        raise SyncError(t(
            f"本站文件数 {len(files)} 个，已到 Cloudflare Pages 单次部署上限"
            f"（{MAX_FILES} 个）的 95%，为免传到一半失败先停下了（尚未上传）。"
            f"最多的是{kind_name}（{kinds[top_ext]} 个）；建议缩小导出范围"
            "或减少照片后重新生成，再同步。",
            f"Site has {len(files)} files, at 95% of the Cloudflare Pages "
            f"per-deploy limit ({MAX_FILES}) — stopped before uploading "
            f"anything. The largest group is {kind_name} "
            f"({kinds[top_ext]}); narrow the export scope or reduce photos, "
            "regenerate, then sync again."))
    big = [f for f in files if f["size"] > MAX_FILE_BYTES]
    if big:
        raise SyncError(t(
            f"单个文件超过 Cloudflare Pages 的 25MB 限制：{big[0]['rel']}",
            f"File exceeds the 25MB Cloudflare Pages limit: {big[0]['rel']}"))
    total = len(files)
    manifest = {}
    for i, f in enumerate(files):
        f["hash"] = file_hash(f["path"])
        f["contentType"] = content_type_for(f["rel"])
        manifest["/" + f["rel"]] = f["hash"]
        if progress and (i % 200 == 0 or i + 1 == total):
            progress("hash", i + 1, total, f["rel"])
    return manifest, files


# ---- 项目 ----

def get_project(acc: str, token: str, project: str):
    """项目存在返回 dict；不存在返回 None；其他错误抛 SyncError。"""
    try:
        return _api("GET", f"/accounts/{acc}/pages/projects/{project}", token)
    except SyncError as e:
        if e.status == 404:
            return None
        raise


def ensure_project(acc: str, token: str, project: str) -> dict:
    """项目不存在则创建（production_branch=main），返回项目 dict。"""
    p = get_project(acc, token, project)
    if p is not None:
        return p
    return _api("POST", f"/accounts/{acc}/pages/projects", token,
                json_body={"name": project, "production_branch": "main"})


def verify_token(acc: str, token: str) -> str:
    """校验 token；返回状态说明（不区分用户级/账户级 token）。"""
    import urllib.error
    try:
        r = _api("GET", "/user/tokens/verify", token)
        return (r or {}).get("status") or "active"
    except SyncError as e:
        if e.status in (400, 403):
            # 账户级 token 走账户校验端点
            r = _api("GET", f"/accounts/{acc}/tokens/verify", token)
            return (r or {}).get("status") or "active"
        raise


def connection_status(lib) -> tuple[bool, str]:
    """设置页「检查连接」：token + 项目状态一句话。"""
    cfg = read_config(lib)
    if not cfg["account"] or not cfg["token"]:
        return False, t("尚未填写 Account ID / Token",
                        "Account ID / Token not set yet")
    if not valid_project_name(cfg["project"]):
        return False, t("项目名不合法", "Invalid project name")
    try:
        st = verify_token(cfg["account"], cfg["token"])
        p = get_project(cfg["account"], cfg["token"], cfg["project"])
    except SyncError as e:
        return False, str(e)
    if p is None:
        return True, t(
            f"Token 有效（{st}）；项目「{cfg['project']}」还不存在，"
            "首次同步会自动创建",
            f"Token valid ({st}); project \"{cfg['project']}\" does not "
            "exist yet and will be created on first sync")
    return True, t(
        f"Token 有效（{st}）；项目「{cfg['project']}」已存在",
        f"Token valid ({st}); project \"{cfg['project']}\" exists")


# ---- 部署 ----

class SyncCancelled(Exception):
    """用户取消（部署尚未创建，无副作用）。"""


def deploy_folder(acc: str, token: str, project: str, folder: Path,
                  progress=None, cancel_check=None) -> dict:
    """上传文件夹并创建生产部署。返回 {id,url,aliases,project_url}。

    progress(stage, done, total, detail): stage ∈ hash/missing/upload/final
    cancel_check(): 由 UI 提供，返回 True 则抛 SyncCancelled（此时部署尚未
    创建，无副作用）。
    """
    def _tick(stage, done, total, detail=""):
        if cancel_check is not None and cancel_check():
            raise SyncCancelled()
        if progress:
            progress(stage, done, total, detail)

    _tick("hash", 0, 1)
    manifest, files = build_manifest(folder, progress=_tick)
    _tick("missing", 0, 1, t("查询云端已有内容…", "Querying existing assets…"))

    def _jwt() -> str:
        r = _api("GET",
                 f"/accounts/{acc}/pages/projects/{project}/upload-token",
                 token, timeout=60)
        return (r or {}).get("jwt", "")

    jwt = _jwt()

    def _authed(fn):
        """jwt 过期自动换新重试一次。"""
        try:
            return fn(jwt)
        except SyncError as e:
            if e.status == 401:
                new = _jwt()
                return fn(new)
            raise

    # 1) 哪些内容云端还没有
    missing = []
    for i in range(0, len(files), CHECK_CHUNK):
        chunk = files[i:i + CHECK_CHUNK]
        r = _authed(lambda j: _api(
            "POST", "/pages/assets/check-missing", j,
            json_body={"hashes": [f["hash"] for f in chunk]}, timeout=120))
        missing.extend(r or [])
    missing_set = set(missing)

    # 2) 分桶补传（大文件优先，桶=30个文件且≤24MB base64）
    todo = sorted((f for f in files if f["hash"] in missing_set),
                  key=lambda f: -f["size"])
    buckets = []
    cur, cur_bytes = [], 0
    for f in todo:
        b64_len = (f["size"] + 2) // 3 * 4
        if cur and (len(cur) >= UPLOAD_BUCKET_FILES
                    or cur_bytes + b64_len > UPLOAD_BUCKET_BYTES):
            buckets.append(cur)
            cur, cur_bytes = [], 0
        cur.append(f)
        cur_bytes += b64_len
    if cur:
        buckets.append(cur)

    uploaded = 0
    for bi, bucket in enumerate(buckets):
        def _do(j):
            payload = [{
                "key": f["hash"],
                "value": base64.b64encode(
                    Path(f["path"]).read_bytes()).decode("ascii"),
                "metadata": {"contentType": f["contentType"]},
                "base64": True,
            } for f in bucket]
            return _api("POST", "/pages/assets/upload", j,
                        json_body=payload, timeout=600)
        _authed(_do)
        uploaded += len(bucket)
        _tick("upload", uploaded, len(todo),
              t(f"补传新内容 {uploaded}/{len(todo)}（已有内容跳过）",
                f"Uploading new assets {uploaded}/{len(todo)} "
                "(existing skipped)"))

    # 3) 登记全部哈希
    if files:
        _authed(lambda j: _api(
            "POST", "/pages/assets/upsert-hashes", j,
            json_body={"hashes": [f["hash"] for f in files]}, timeout=300))

    # 4) 创建生产部署（multipart: manifest；不带 branch = 生产分支）
    _tick("final", 0, 1, t("创建部署…", "Creating deployment…"))
    boundary = "----BirdTraceForm" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"manifest\"\r\n\r\n"
        f"{json.dumps(manifest, separators=(',', ':'))}\r\n"
        f"--{boundary}--\r\n").encode("utf-8")
    dep = _api("POST",
               f"/accounts/{acc}/pages/projects/{project}/deployments",
               token, raw_body=body,
               content_type=f"multipart/form-data; boundary={boundary}",
               timeout=300) or {}
    return {
        "id": dep.get("id", ""),
        "url": dep.get("url", ""),
        "aliases": dep.get("aliases", []),
        "project_url": f"https://{project}.pages.dev",
    }
