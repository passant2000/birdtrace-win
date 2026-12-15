# -*- coding: utf-8 -*-
"""软件版本更新检查(GitHub Releases): 纯标准库, 不依赖 Qt。

分层:
· parse_version / is_prerelease_version / is_newer / select_latest_release
  = 纯函数, 不碰网络, verify_app_update.py 直接全量断言;
· check_app_update = 唯一的网络入口, 把 HTTP/超时/坏数据统一折算成
  AppUpdateError(kind), 界面层只按 kind 给可读文案。

版本号规则: 主.次.修订[-预发布标签[编号]] —— 1.0.0 / 1.0.0-test10 /
1.0.0-rc.1 / v1.2.3-beta-2。可比较六元组 (major, minor, patch,
正式版=1/预发布=0, 标签序, 编号) 保证
0.8.6 < 1.0.0-test9 < 1.0.0-test10 < 1.0.0-test12 < 1.0.0-rc1 <
1.0.0 < 1.0.1-test1 < 1.0.1。仓库里 data-latest / data-YYYY-MM-DD
这类数据发布 tag 解析不出版本号, 一律跳过。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from ..i18n import t
from ..version import VERSION

RELEASES_API = ("https://api.github.com/repos/passant2000/birdtrace-win"
                "/releases?per_page=20")
RELEASES_PAGE = "https://github.com/passant2000/birdtrace-win/releases"
USER_AGENT = f"BirdTrace-Win/{VERSION}"

# 主.次.修订[-预发布标签[编号]]; 标签与编号之间允许 - 或 . 连写
_VER_RE = re.compile(
    r"^(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z]+)[\.-]?(\d+)?)?$")
# 预发布标签的排序位: alpha < beta < test < rc < 正式版; 未知标签按0
_PRE_RANK = {"alpha": 1, "beta": 2, "test": 3, "rc": 4}


class AppUpdateError(RuntimeError):
    """更新检查失败。kind: offline | rate_limit | http | corrupt。"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def parse_version(ver: str) -> tuple[int, int, int, int, int, int] | None:
    """版本字符串 → 可比较六元组; 非软件版本号(如 data-latest)→ None。"""
    if not isinstance(ver, str):
        return None
    s = ver.strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    m = _VER_RE.match(s)
    if not m:
        return None
    major, minor, patch, pre, pre_num = m.groups()
    pre_rank = _PRE_RANK.get(pre.lower(), 0) if pre else 0
    return (int(major), int(minor), int(patch),
            0 if pre else 1, pre_rank, int(pre_num) if pre_num else 0)


def is_prerelease_version(ver: str) -> bool:
    """是否预发布版本(alpha/beta/test/rc/未知标签)。解析不了按正式版。"""
    p = parse_version(ver)
    return p is not None and p[3] == 0


def is_newer(remote_ver: str, current_ver: str = VERSION) -> bool:
    """远端是否严格比当前新(任一边解析不了 → False)。"""
    a, b = parse_version(remote_ver), parse_version(current_ver)
    return a is not None and b is not None and a > b


def _empty_result(current_ver: str) -> dict:
    """无可更新版本的统一空结果(新仓库还没有发布时也优雅降级)。"""
    return {"current": current_ver, "latest": "", "has_update": False,
            "prerelease": False, "name": "", "notes": "",
            "html_url": RELEASES_PAGE, "published_at": "",
            "asset_name": "", "asset_url": "", "asset_size": 0}


def _zip_asset(item: dict) -> dict | None:
    """发布条目里的便携包 .zip 资产(逐个找, 没有则 None)。"""
    for a in item.get("assets") or []:
        if isinstance(a, dict) \
                and str(a.get("name") or "").lower().endswith(".zip"):
            return a
    return None


def select_latest_release(releases: list[dict],
                          current_ver: str = VERSION,
                          include_prerelease: bool | None = None) -> dict:
    """从 releases JSON 里挑最新软件版本(纯函数)。

    · 跳过: 非dict / draft / tag_name 解析不出版本号的(data-latest 等);
    · include_prerelease 缺省跟随当前版本: 测试版用户看得到预发布更新
      (1.0.0-test10 → 1.0.0-test12 与 1.0.0 均可见), 正式版用户只看正式版
      (1.0.0 → 1.0.1, 忽略 1.0.1-test1), 除非显式传 True/False;
    · 取版本号最高的候选, 并抽出 .zip 资产(文件名/直链/字节数)。
    """
    if include_prerelease is None:
        include_prerelease = is_prerelease_version(current_ver)
    best: tuple | None = None            # (parsed, tag, item)
    for item in releases or []:
        if not isinstance(item, dict) or item.get("draft") is True:
            continue
        tag = item.get("tag_name")
        parsed = parse_version(tag) if isinstance(tag, str) else None
        if parsed is None:
            continue
        if not include_prerelease and (
                item.get("prerelease") or is_prerelease_version(tag)):
            continue
        if best is None or parsed > best[0]:
            best = (parsed, tag, item)
    if best is None:
        return _empty_result(current_ver)
    _p, tag, item = best
    latest = tag.strip()
    if latest[:1] in ("v", "V"):
        latest = latest[1:]
    asset = _zip_asset(item)
    try:
        asset_size = int(asset.get("size") or 0) if asset else 0
    except (TypeError, ValueError):
        asset_size = 0
    return {
        "current": current_ver,
        "latest": latest,
        "has_update": bool(latest and is_newer(latest, current_ver)),
        "prerelease": bool(item.get("prerelease")
                           or is_prerelease_version(tag)),
        "name": str(item.get("name") or ""),
        "notes": str(item.get("body") or ""),
        "html_url": str(item.get("html_url") or RELEASES_PAGE),
        "published_at": str(item.get("published_at") or ""),
        "asset_name": str(asset.get("name") or "") if asset else "",
        "asset_url": str(asset.get("browser_download_url") or "")
                     if asset else "",
        "asset_size": asset_size,
    }


def check_app_update(current_ver: str = VERSION,
                     include_prerelease: bool | None = None,
                     timeout: float = 15.0,
                     api_url: str = RELEASES_API, opener=None) -> dict:
    """拉 releases 列表并挑最新版本; 网络层异常统一抛 AppUpdateError。

    opener: None=urllib.request.urlopen; 也可传 OpenerDirector 或任何
    open(req, timeout=...) 形状的可调用对象(测试注入本地服务用)。
    404(仓库还没有任何发布)不报错, 返回空结果。
    """
    req = urllib.request.Request(
        api_url,
        headers={"User-Agent": USER_AGENT,
                 "Accept": "application/vnd.github+json"})
    open_fn = getattr(opener, "open", opener) if opener is not None \
        else urllib.request.urlopen
    try:
        resp = open_fn(req, timeout=timeout)
        with resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise AppUpdateError("rate_limit", t(
                "GitHub 接口访问过于频繁，请稍后再试或直接打开发布页查看",
                "GitHub API rate limit reached; please try again later or "
                "open the Releases page")) from None
        if e.code == 404:
            return _empty_result(current_ver)
        raise AppUpdateError("http", t(
            f"检查更新失败（HTTP {e.code}）",
            f"Update check failed (HTTP {e.code})")) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise AppUpdateError("offline", t(
            "连不上 GitHub（请检查网络或代理设置）",
            "Cannot reach GitHub (check your network or proxy settings)")) \
            from e
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        raise AppUpdateError("corrupt", t(
            "更新数据无法解析（GitHub 返回的不是有效的发布列表）",
            "Update data could not be parsed (not a valid release list "
            "from GitHub)")) from None
    if not isinstance(data, list):
        raise AppUpdateError("corrupt", t(
            "更新数据格式不对（GitHub 返回的不是发布列表）",
            "Unexpected update data (not a release list from GitHub)"))
    return select_latest_release(data, current_ver, include_prerelease)
