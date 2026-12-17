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
import tempfile
import time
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
DEPLOY_PAGE_SIZE = 100                   # 列出部署分页大小
DEPLOY_MAX_PAGES = 500                   # 分页硬上限（防异常服务端死循环）

# 静态站固定外壳文件：同步清单 = gallery.json 引用到的图片 + 实际存在的
# 固定外壳；目录里其它遗留文件（旧图/旧页面/临时文件）绝不进 manifest。
SITE_SHELL_FILES = (
    "index.html", "gallery.html", "species.html", "timeline.html",
    "regions.html", "life.html", "year.html", "collection.html",
    "about.html", "404.html", "style.css", "app.js", "gallery.js",
    "gallery.json", "manifest.webmanifest", "sw.js", "robots.txt",
    "sitemap.xml", "_redirects", "favicon-32.png", "favicon-180.png",
    "icon-192.png", "icon-512.png", ".birdtrace-site.json",
)
IMAGE_TIERS = ("256", "640", "1280", "1920")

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
         raw_body=None, content_type: str = "", timeout: int = 120,
         raw: bool = False):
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
    return js if raw else js.get("result")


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
    """遍历文件夹 -> [{rel, path, size, hash}]，rel 用正斜杠。
    （通用文件遍历；站点同步清单请走 referenced_site_files/build_manifest，
    不会把旧构建遗留文件带入 manifest。）"""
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


def _gallery_hashes(g: dict) -> set[str]:
    out: set[str] = set()
    for sp in g.get("species") or []:
        out |= {p.get("h") for p in sp.get("photos") or []}
    for key in ("months", "days", "regions", "tags", "collections"):
        for it in g.get(key) or []:
            out |= {p.get("h") for p in it.get("photos") or []}
            cov = it.get("cover")
            if isinstance(cov, str):
                out.add(cov)
    for it in g.get("featured") or []:
        if isinstance(it, dict):
            out.add(it.get("h"))
    for y in g.get("years") or []:
        out |= {b.get("h") for b in y.get("best18") or []}
    hero = (g.get("meta") or {}).get("hero")
    if isinstance(hero, dict):
        out.add(hero.get("h"))
    out |= set((g.get("photos_by_h") or {}).keys())
    out.discard(None)
    return {str(h) for h in out if h}


def referenced_site_files(folder: Path) -> set[str] | None:
    """唯一引用集清单：gallery.json 引用到的图片档位 + 固定外壳文件。
    目录无 gallery.json 时返回 None（非静态站目录，调用方退回通用遍历）。"""
    folder = Path(folder)
    gpath = folder / "gallery.json"
    if not gpath.is_file():
        return None
    try:
        g = json.loads(gpath.read_text(encoding="utf-8"))
        if not isinstance(g, dict):
            raise ValueError("gallery.json is not an object")
    except Exception as exc:
        raise SyncError(t("站点 gallery.json 损坏，请重新生成静态站后再同步",
                          "The site's gallery.json is corrupted; regenerate "
                          "the site and sync again")) from exc
    hashes = _gallery_hashes(g)
    refs: set[str] = set()
    for h in sorted(hashes):
        # 站点每张上站照片必有 256 与 1920；缺任何一个说明站点不完整
        for tier in ("256", "1920"):
            p = folder / "images" / f"{h}.{tier}.webp"
            if not p.is_file():
                raise SyncError(t(
                    f"站点不完整：缺少 images/{h}.{tier}.webp，请重新生成静态站",
                    f"Site is incomplete: missing images/{h}.{tier}.webp — "
                    "regenerate the site before syncing"))
            refs.add(f"images/{h}.{tier}.webp")
        for tier in ("640", "1280"):
            rel = f"images/{h}.{tier}.webp"
            if (folder / rel).is_file():
                refs.add(rel)
    for name in SITE_SHELL_FILES:
        if (folder / name).is_file():
            refs.add(name)
    return refs


def build_manifest(folder: Path, progress=None) -> tuple[dict, list[dict]]:
    """返回 (manifest{"/rel": hash}, files)。

    站点目录（含 gallery.json）的 manifest 只含唯一引用集（gallery 引用
    图片 + 固定外壳），目录里遗留的旧文件不会进入 manifest；普通目录
    （无 gallery.json，测试/兼容场景）仍按 scan_folder 遍历。"""
    folder = Path(folder)
    refs = referenced_site_files(folder)
    if refs is not None:
        files = []
        for rel in sorted(refs):
            p = folder / rel
            if not p.is_file():
                raise SyncError(t(f"站点文件缺失：{rel}",
                                  f"Site file missing: {rel}"))
            files.append({"rel": rel, "path": str(p),
                          "size": p.stat().st_size})
    else:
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


# ---- 部署后清理旧部署（BT-PRIV-001 / V12 §3.5）----

def _state_root(state_dir) -> Path | None:
    if state_dir is None:
        return None
    if hasattr(state_dir, "root") and not isinstance(state_dir, (str, os.PathLike)):
        return Path(state_dir.root)
    return Path(state_dir)


def load_sync_state(state_dir) -> dict:
    root = _state_root(state_dir)
    if root is None:
        return {}
    try:
        data = json.loads((root / "site_sync_state.json").read_text(
            encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_sync_state(state_dir, state: dict) -> Path:
    root = _state_root(state_dir)
    if root is None:
        raise ValueError("state_dir required")
    root.mkdir(parents=True, exist_ok=True)
    dst = root / "site_sync_state.json"
    fd, name = tempfile.mkstemp(dir=str(root), prefix=".site_sync_state-",
                                suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(state, ensure_ascii=False, indent=1)
                    .encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dst)
        tmp = None
    except BaseException:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return dst


def _dep_env(d: dict) -> str:
    return str(d.get("environment") or "").strip().lower()


def _dep_branch(d: dict) -> str:
    trig = d.get("deployment_trigger")
    if not isinstance(trig, dict):
        return ""
    meta = trig.get("metadata")
    if not isinstance(meta, dict):
        return ""
    return str(meta.get("branch") or "").strip()


def _dep_commit(d: dict) -> str:
    trig = d.get("deployment_trigger")
    if not isinstance(trig, dict):
        return ""
    meta = trig.get("metadata")
    if not isinstance(meta, dict):
        return ""
    return str(meta.get("commit_hash") or meta.get("commit") or "").strip()


def _dep_aliases(d: dict) -> list[str]:
    out = []
    for a in d.get("aliases") or []:
        if isinstance(a, str) and a.strip():
            out.append(a.strip())
    return out


def _dep_created_key(d: dict) -> str:
    return str(d.get("created_on") or d.get("created_at") or "")


def _entry_of(d: dict, reason: str = "", detail: str = "") -> dict:
    out = {
        "id": str(d.get("id") or ""),
        "url": str(d.get("url") or ""),
        "environment": _dep_env(d),
        "branch": _dep_branch(d),
        "aliases": _dep_aliases(d),
    }
    if reason:
        out["reason"] = reason
    if detail:
        out["detail"] = detail
    return out


def plan_deployment_cleanup(deployments: list, current_id: str,
                            project_url: str = "") -> dict:
    """纯函数：分类旧部署并给出删除计划（遵守 V12 §3.5 保护条件）。

    - 永远保留本次新建部署；
    - 保留生产部署最新两版（当前 + 直接前一版回滚点）；
    - 归属不明（字段缺失/环境未知/缺 branch 或 commit 元数据）→ 不删；
    - 带活动别名的非生产部署 → 不静默强删，记保留；
    - 同一非生产分支的最新部署 → 记保留（不绕过 CF 保护）；
    - 其余 preview 部署 → 待删。
    """
    deps = [d for d in (deployments or []) if isinstance(d, dict)]
    kept: list[dict] = []
    unknown: list[dict] = []
    delete: list[dict] = []
    kept_ids: set[str] = set()

    if current_id:
        kept_ids.add(current_id)

    # 生产部署：按 created_on 降序（缺失时保持 API 顺序）保留最新两版
    prod = [d for d in deps if _dep_env(d) == "production"]
    if prod and all(_dep_created_key(d) for d in prod):
        prod_sorted = sorted(prod, key=_dep_created_key, reverse=True)
    else:
        prod_sorted = list(prod)
    prod_kept: set[str] = set()
    for d in prod_sorted[:2]:
        did = str(d.get("id") or "")
        if did:
            prod_kept.add(did)
            kept_ids.add(did)

    # 先整理 preview 列表与每分支最新
    previews: list[tuple[dict, str]] = []
    for d in deps:
        did = str(d.get("id") or "")
        if not did:
            unknown.append({**_entry_of(d), "reason": "missing_id"})
            continue
        if did in kept_ids:
            if did == current_id:
                kept.append(_entry_of(d, "current_deployment"))
            elif did in prod_kept:
                kept.append(_entry_of(d, "production_rollback"))
            continue
        env = _dep_env(d)
        if env == "production":
            # 已有两版保留；其余更旧的生产部署？安全起见也不自动删
            unknown.append({**_entry_of(d), "reason": "extra_production"})
            continue
        if env != "preview":
            unknown.append({**_entry_of(d), "reason": "unclassified_environment",
                            "detail": str(d.get("environment") or "")})
            continue
        branch = _dep_branch(d)
        commit = _dep_commit(d)
        if not branch or not commit:
            unknown.append({**_entry_of(d), "reason": "missing_trigger_metadata"})
            continue
        previews.append((d, branch))

    latest_by_branch: dict[str, str] = {}
    if previews and all(_dep_created_key(d) for d, _b in previews):
        ordered = sorted(previews, key=lambda x: _dep_created_key(x[0]),
                         reverse=True)
    else:
        ordered = previews          # 字段缺失时保持 API 顺序（新→旧）
    for d, branch in ordered:
        latest_by_branch.setdefault(branch, str(d.get("id")))

    for d, branch in previews:
        did = str(d.get("id"))
        aliases = _dep_aliases(d)
        if aliases:
            kept.append(_entry_of(d, "active_alias"))
        elif latest_by_branch.get(branch) == did:
            kept.append(_entry_of(d, "latest_branch_preview"))
        else:
            delete.append(_entry_of(d))
    return {"delete": delete, "kept": kept, "unknown": unknown,
            "prod_kept_ids": sorted(prod_kept)}


def list_deployments_page(acc: str, token: str, project: str, page: int,
                          per_page: int = DEPLOY_PAGE_SIZE):
    """读取一页部署列表；返回 (items, total_pages|None)。"""
    path = (f"/accounts/{acc}/pages/projects/{project}/deployments"
            f"?page={page}&per_page={per_page}")
    js = _api("GET", path, token, timeout=60, raw=True)
    items: list = []
    total_pages = None
    if isinstance(js, list):
        items = js
    elif isinstance(js, dict):
        res = js.get("result")
        if isinstance(res, list):
            items = res
        elif isinstance(res, dict):
            for key in ("deployments", "items", "results"):
                if isinstance(res.get(key), list):
                    items = res[key]
                    break
        info = js.get("result_info")
        if isinstance(info, dict):
            tp = info.get("total_pages")
            if isinstance(tp, int) and tp > 0:
                total_pages = tp
    return [x for x in items if isinstance(x, dict)], total_pages


def list_all_deployments(acc: str, token: str, project: str,
                         per_page: int = DEPLOY_PAGE_SIZE,
                         max_pages: int = DEPLOY_MAX_PAGES) -> tuple[list, int]:
    """跟随分页直到取完；返回 (all_items, page_count)。"""
    all_items: list = []
    page = 1
    pages = 0
    while page <= max_pages:
        items, total_pages = list_deployments_page(acc, token, project, page,
                                                   per_page)
        pages += 1
        all_items.extend(items)
        if total_pages is not None:
            if page >= total_pages:
                break
        elif len(items) < per_page or not items:
            break
        page += 1
    return all_items, pages


def cleanup_old_deployments(acc: str, token: str, project: str,
                            current_dep: dict, *,
                            list_fn=None, delete_fn=None) -> dict:
    """列出并清理旧部署；返回分类结果（删除/保留/失败/归属不明）。"""
    current_id = str((current_dep or {}).get("id") or "")
    if not (isinstance(current_dep, dict)
            and (_dep_env(current_dep) or current_dep.get("deployment_trigger")
                 or current_dep.get("created_on"))):
        return {
            "status": "skipped", "reason": "new_deployment_unclassified",
            "deleted": [], "kept": [], "failed": [], "unknown": [],
            "deleted_count": 0, "kept_count": 0, "failed_count": 0,
            "unknown_count": 0, "page_count": 0,
            "note": "new deployment response lacks environment/trigger fields; "
                    "old deployments were not touched",
        }
    try:
        if list_fn is not None:
            deps = list_fn()
            pages = 1
        else:
            deps, pages = list_all_deployments(acc, token, project)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error", "reason": "list_failed", "error": str(exc),
            "deleted": [], "kept": [], "failed": [], "unknown": [],
            "deleted_count": 0, "kept_count": 0, "failed_count": 0,
            "unknown_count": 0, "page_count": 0,
        }
    plan = plan_deployment_cleanup(deps, current_id,
                                   f"https://{project}.pages.dev")
    def _default_delete(did: str):
        return _api("DELETE",
                    f"/accounts/{acc}/pages/projects/{project}/deployments/"
                    f"{did}", token, timeout=120)
    deleter = delete_fn or _default_delete
    deleted: list = []
    failed: list = []
    for dep in plan["delete"]:
        did = dep["id"]
        try:
            deleter(did)
            deleted.append(dep)
        except SyncError as exc:
            failed.append({**dep, "reason": str(exc), "status": exc.status,
                           "cf_code": exc.cf_code})
        except Exception as exc:  # noqa: BLE001
            failed.append({**dep, "reason": str(exc), "status": 0,
                           "cf_code": 0})
    # 清理失败/保留项里可能仍可访问的预览 URL，供 UI/报告列出残余
    residual = [x.get("url") for x in (plan["kept"] + plan["unknown"] + failed)
                if x.get("url")]
    status = "partial" if failed else "done"
    out = {
        "status": status,
        "deleted": deleted,
        "kept": plan["kept"],
        "failed": failed,
        "unknown": plan["unknown"],
        "deleted_count": len(deleted),
        "kept_count": len(plan["kept"]),
        "failed_count": len(failed),
        "unknown_count": len(plan["unknown"]),
        "page_count": pages,
        "residual_preview_urls": residual,
        "cached_note": "deleting deployments does NOT purge CDN/browser caches",
    }
    if failed:
        out["reason"] = "some deletions failed"
    return out


def cleanup_summary_text(out: dict) -> str:
    """同步结果的三类清理摘要（纯函数，供 UI/测试复用）。"""
    res = (out or {}).get("cleanup") or {}
    st = res.get("status")
    if st == "skipped":
        return t(
            "旧部署清理未执行（无法确认本次部署类型），历史预览部署仍可能存在。\n"
            "删除部署不等于清除 CDN/浏览器缓存。",
            "Old deployment cleanup was skipped (could not classify the new "
            "deployment); older preview deployments may remain.\n"
            "Deleting deployments does not purge CDN/browser caches.")
    if st == "error":
        return t(
            f"旧部署清理失败：{res.get('error', '')}\n"
            "删除部署不等于清除 CDN/浏览器缓存。",
            f"Old deployment cleanup failed: {res.get('error', '')}\n"
            "Deleting deployments does not purge CDN/browser caches.")
    d = int(res.get("deleted_count", 0))
    k = int(res.get("kept_count", 0)) + int(res.get("unknown_count", 0))
    f = int(res.get("failed_count", 0))
    return t(
        f"已删除部署 {d} 个；保留（生产/回滚/受保护/归属不明）{k} 个；"
        f"删除失败 {f} 个。\n"
        "保留/失败项仍可能通过预览 URL 访问。删除部署不等于清除 "
        "CDN/浏览器缓存，旧内容可能短期内仍被缓存访问。",
        f"Deleted {d} deployment(s); kept (production/rollback/protected/"
        f"unclassified) {k}; delete failed {f}.\n"
        "Kept/failed deployments may still be reachable via preview URLs. "
        "Deleting deployments does not purge CDN/browser caches; old "
        "content may remain cached for a short time.")


class SyncCancelled(Exception):
    """用户取消（部署尚未创建，无副作用）。"""


def deploy_folder(acc: str, token: str, project: str, folder: Path,
                  progress=None, cancel_check=None, *, cleanup: bool = True,
                  state_dir=None) -> dict:
    """上传文件夹并创建生产部署。

    返回 {id,url,aliases,project_url,cleanup,removed_assets}。
    部署创建成功后按 V12 §3.5 保护条件尝试清理旧部署（默认开启；
    新建部署响应缺少分类字段时跳过并如实报告，不删除任何旧部署）。
    state_dir 提供时持久化最近部署/资产清单，并记录被撤下/变更的旧资产。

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
    project_url = f"https://{project}.pages.dev"
    current_files = {f["rel"]: f["hash"] for f in files}
    previous_state = load_sync_state(state_dir) if state_dir is not None else {}
    prev_files = previous_state.get("files")
    removed_assets: list[str] = []
    if isinstance(prev_files, dict):
        for rel, h in prev_files.items():
            if current_files.get(rel) != h:
                removed_assets.append(str(rel))
        removed_assets.sort()

    # 5) 部署后清理旧部署（遵守保护条件；失败不推翻本次已成功部署）
    if not cleanup:
        cleanup_res = {
            "status": "skipped", "reason": "disabled",
            "deleted": [], "kept": [], "failed": [], "unknown": [],
            "deleted_count": 0, "kept_count": 0, "failed_count": 0,
            "unknown_count": 0, "page_count": 0,
        }
    else:
        try:
            cleanup_res = cleanup_old_deployments(acc, token, project, dep)
        except Exception as exc:  # noqa: BLE001
            cleanup_res = {
                "status": "error", "reason": "cleanup_exception",
                "error": str(exc), "deleted": [], "kept": [], "failed": [],
                "unknown": [], "deleted_count": 0, "kept_count": 0,
                "failed_count": 0, "unknown_count": 0, "page_count": 0,
            }
    out = {
        "id": dep.get("id", ""),
        "url": dep.get("url", ""),
        "aliases": dep.get("aliases", []),
        "project_url": project_url,
        "cleanup": cleanup_res,
        "removed_assets": removed_assets,
    }
    state_error = ""
    if state_dir is not None:
        try:
            save_sync_state(state_dir, {
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "project_url": project_url,
                "last_deployment": {
                    "id": dep.get("id", ""),
                    "url": dep.get("url", ""),
                    "aliases": dep.get("aliases", []),
                    "environment": _dep_env(dep),
                    "created_on": dep.get("created_on")
                    or dep.get("created_at") or "",
                },
                "files": current_files,
                "removed_assets": removed_assets,
                "cleanup": cleanup_res,
                "summary": cleanup_summary_text(out),
            })
        except Exception as exc:  # noqa: BLE001
            state_error = str(exc)
    if state_error:
        out["state_error"] = state_error
    return out
