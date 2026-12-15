# -*- coding: utf-8 -*-
"""地图凭据来源与「是否内置」判断的轻量入口(WP-KEYS, 2026-12-13)。

来历: 2026-12-13 地图凭据迁移——高德 Web 服务 Key / JS API Key / 安全密钥
走**本机密钥文件**, credentials_map_local.py 已入 .gitignore, 只存在构建机;
个人版打包时被 PyInstaller 打进 exe(换机零配置), git 仓库永远看不到 Key。
fresh clone(开源版)无此文件 → 三个值均为空串, 高德 JS 引擎与地名搜索
需在设置页自填。换 Key: 改 credentials_map_local.py 后重新打包, 或运行期
设置页粘贴覆盖(存库)。

本模块**不依赖 Qt**: app/ui/amap_view.py 顶部 import QtWebEngineWidgets
(约 190MB DLL), 而设置页随主窗口一起构造, 判断「是否内置」若经 amap_view
就会破坏「首开地图页才加载 WebEngine」的懒加载——所以这里单独放凭据名,
amap_view 再把三个名字以 DEFAULT_* 别名引入, 对外名字不变(map_page 懒
导入、tools/verify_spot_poi 运行期覆盖 DEFAULT_WEB_KEY 都不受影响)。
"""
from __future__ import annotations

try:
    from .credentials_map_local import AMAP_WEB_KEY, AMAP_JS_KEY, AMAP_JS_SECRET
except ImportError:          # 开源版/fresh clone: 无本机凭据文件
    AMAP_WEB_KEY = AMAP_JS_KEY = AMAP_JS_SECRET = ""
