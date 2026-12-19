# -*- coding: utf-8 -*-
"""高德 JS API 交互地图: QWebEngineView + QWebChannel 桥。

- 地图渲染交给高德官方JS(内置浏览器控件, GCJ-02坐标系), 不再自绘瓦片;
- 鸟点/GPS坐标为WGS84真值: 传给地图前正向纠偏, 地图取点/取中心逆变换;
- JS API Key与安全密钥: 设置页 map_js_key / map_js_secret, 留空用本机
  凭据文件 credentials_map_local.py 里的值, 开源版(fresh clone)为空需自填;
- 页面HTML写到 <库>/amap.html, Key变更后由 ensure_keys() 重新生成加载。
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from PySide6.QtCore import (QFile, QIODevice, QObject, Qt, QUrl, Signal, Slot)
from PySide6.QtCore import QTimer
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QStackedWidget, QVBoxLayout, QWidget

from ..core.gcj02 import gcj02_to_wgs84, wgs84_to_gcj02

# 地图凭据(高德 Web 服务 Key / JS API Key / 安全密钥)定义在 core/map_creds.py
# (轻量、不依赖Qt——本文件顶部 import QtWebEngine 很重, 设置页判断「是否内置」
# 走 map_creds, 不经这里)。DEFAULT_* 三个名字在此保留: map_page 懒导入、
# tools/verify_spot_poi 运行期覆盖 DEFAULT_WEB_KEY 都靠它们。
from ..core.map_creds import AMAP_WEB_KEY as DEFAULT_WEB_KEY, AMAP_JS_KEY as DEFAULT_JS_KEY, AMAP_JS_SECRET as DEFAULT_JS_SECRET

# MapLibre版页面(本地maplibre-gl.js + 高德免Key栅格瓦片style, 桥接口与高德版同构)
_HTML_MAPLIBRE = """<!--# i18n:ok: 页面内嵌中文占位文案, 浏览器渲染按数据豁免-->
<!doctype html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="maplibre-gl.css">
<style>
  html,body{margin:0;padding:0;width:100%;height:100%;overflow:hidden;
    font-family:"Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;}
  #container{width:100%;height:100%;}
  :root{--bt-fs-11:__BT_FPX11__px;--bt-fs-14:__BT_FPX14__px;}
  .pin{text-align:center;line-height:1;cursor:pointer;}
  .pin img,.pin .noimg{width:42px;height:42px;border-radius:21px;
    border:3px solid #fff;box-shadow:0 1px 5px rgba(0,0,0,.35);object-fit:cover;}
  .pin .noimg{display:inline-block;background:#007AFF;color:#fff;
    font-size:22px;line-height:42px;}
  .pin .nm{display:inline-block;margin-top:3px;padding:1px 7px;border-radius:8px;
    background:rgba(255,255,255,.93);color:#1C1C1E;font-size:var(--bt-fs-11);font-weight:600;
    max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
    box-shadow:0 1px 3px rgba(0,0,0,.25);}
  .clu{width:44px;height:44px;border-radius:22px;background:rgba(255,149,0,.93);
    border:3px solid #fff;color:#fff;font-weight:700;font-size:var(--bt-fs-14);
    line-height:44px;text-align:center;box-shadow:0 1px 5px rgba(0,0,0,.35);
    cursor:pointer;}
__EXTRA_CSS__
</style>
<script src="maplibre-gl.js"></script>
<script>__QWEBCHANNEL__</script>
</head>
<body class="__BODYCLASS__"><div id="container"></div>
<script>
var map=null, bridge=null, pickMode=false, markerObjs=[], allSpots=[];
new QWebChannel(qt.webChannelTransport, function(ch){
  bridge=ch.objects.bmap;
  map=new maplibregl.Map({container:'container', center:[105,35], zoom:3,
    style: __STYLE__,
    attributionControl:false});
  function report(){
    var c=map.getCenter();
    bridge.mapMoved(c.lat, c.lng, map.getZoom());
  }
  map.on('moveend',report);
  map.on('click',function(e){
    if(pickMode) bridge.picked(e.lngLat.lat, e.lngLat.lng);
  });
  // 创建即上报(不等'load'——它要等全部初始瓦片, 网络慢会拖死ready)
  report();
  bridge.mapReady();
  layoutMarkers();
  map.on('moveend',layoutMarkers);
  map.on('styledata',function(){ if(map.isStyleLoaded()){ layoutMarkers(); } });
});
function pinDiv(d){
  var div=document.createElement('div'); div.className='pin';
  if(d.thumb){
    var img=document.createElement('img');
    img.src=String(d.thumb);
    div.appendChild(img);
  }else{
    var noimg=document.createElement('span'); noimg.className='noimg';
    noimg.textContent='\\ud83d\\udc26';
    div.appendChild(noimg);
  }
  var nm=document.createElement('div'); nm.className='nm';
  nm.textContent=(d.name==null?'':String(d.name));
  div.appendChild(nm);
  div.addEventListener('click',function(ev){
    ev.stopPropagation();
    bridge.markerClicked(JSON.stringify(d));
  });
  return div;
}
function layoutMarkers(){
  if(!map||!map.isStyleLoaded()&&!map.loaded()){ setTimeout(layoutMarkers,300); return; }
  markerObjs.forEach(function(m){ m.remove(); });
  markerObjs=[];
  var groups=[];
  allSpots.forEach(function(d){
    var p=map.project([d.glng,d.glat]);
    var g=null;
    for(var i=0;i<groups.length;i++){
      var q=map.project([groups[i].spots[0].glng,groups[i].spots[0].glat]);
      if(Math.hypot(p.x-q.x,p.y-q.y)<56){ g=groups[i]; break; }
    }
    if(g){ g.spots.push(d); }
    else{ groups.push({spots:[d], x:p.x, y:p.y}); }
  });
  groups.forEach(function(g){
    if(g.spots.length===1){
      var m=new maplibregl.Marker({element:pinDiv(g.spots[0]), anchor:'bottom'})
        .setLngLat([g.spots[0].glng,g.spots[0].glat]).addTo(map);
      markerObjs.push(m);
    }else{
      var div=document.createElement('div'); div.className='clu';
      div.textContent=g.spots.length;
      var lat=0,lng=0;
      g.spots.forEach(function(s){ lat+=s.glat; lng+=s.glng; });
      lat/=g.spots.length; lng/=g.spots.length;
      div.addEventListener('click',function(ev){
        ev.stopPropagation();
        map.flyTo({center:[lng,lat], zoom:Math.min(19,map.getZoom()+2)});
      });
      var m=new maplibregl.Marker({element:div, anchor:'center'})
        .setLngLat([lng,lat]).addTo(map);
      markerObjs.push(m);
    }
  });
}
function apiSetSpots(spots, fit){
  allSpots=spots||[];
  if(map&&map.loaded()){ layoutMarkers(); }
  if(fit){ apiFit(spots); }
}
function apiFit(spots){
  if(!spots||!spots.length||!map){ return; }
  if(spots.length===1){
    map.jumpTo({center:[spots[0].glng,spots[0].glat], zoom:14}); return;
  }
  var b=new maplibregl.LngLatBounds();
  spots.forEach(function(s){ b.extend([s.glng,s.glat]); });
  map.fitBounds(b,{padding:70,maxZoom:16});
}
function apiFocus(lat,lng,z){ if(map){ map.flyTo({center:[lng,lat],zoom:z}); } }
function apiSetPick(on){ pickMode=on;
  var c=map.getContainer(); c.style.cursor=on?'crosshair':'';
}
</script></body></html>
"""


_HTML = """<!--# i18n:ok: 页面内嵌中文占位文案, 浏览器渲染按数据豁免-->
<!doctype html>
<html><head><meta charset="utf-8">
<style>
  html,body{margin:0;padding:0;width:100%;height:100%;overflow:hidden;
    font-family:"Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;}
  #container{width:100%;height:100%;}
  :root{--bt-fs-11:__BT_FPX11__px;--bt-fs-14:__BT_FPX14__px;}
  .pin{text-align:center;line-height:1;}
  .pin img,.pin .noimg{width:42px;height:42px;border-radius:21px;
    border:3px solid #fff;box-shadow:0 1px 5px rgba(0,0,0,.35);object-fit:cover;}
  .pin .noimg{display:inline-block;background:#007AFF;color:#fff;
    font-size:22px;line-height:42px;}
  .pin .nm{display:inline-block;margin-top:3px;padding:1px 7px;border-radius:8px;
    background:rgba(255,255,255,.93);color:#1C1C1E;font-size:var(--bt-fs-11);font-weight:600;
    max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
    box-shadow:0 1px 3px rgba(0,0,0,.25);}
  .clu{width:44px;height:44px;border-radius:22px;background:rgba(255,149,0,.93);
    border:3px solid #fff;color:#fff;font-weight:700;font-size:var(--bt-fs-14);
    line-height:44px;text-align:center;box-shadow:0 1px 5px rgba(0,0,0,.35);}
__EXTRA_CSS__
</style>
<script>window._AMapSecurityConfig={securityJsCode:"__SECRET__"};</script>
<script src="https://webapi.amap.com/maps?v=2.0&key=__KEY__&plugin=AMap.MarkerCluster"></script>
<script>__QWEBCHANNEL__</script>
</head>
<body class="__BODYCLASS__"><div id="container"></div>
<script>
var map=null, cluster=null, bridge=null, pickMode=false;
new QWebChannel(qt.webChannelTransport, function(ch){
  bridge=ch.objects.bmap;
  map=new AMap.Map('container',{zoom:4,center:[105,35],viewMode:'2D',zooms:[3,19]});
  __MAPSTYLE_JS__
  function report(){
    var c=map.getCenter();
    bridge.mapMoved(c.getLat(), c.getLng(), map.getZoom());
  }
  map.on('moveend',report);
  map.on('zoomend',report);
  map.on('complete',report);
  map.on('click',function(e){
    if(pickMode) bridge.picked(e.lnglat.getLat(), e.lnglat.getLng());
  });
  // JS世界就绪即通知Python(瓦片后台渐进加载, 不等complete)
  bridge.mapReady();
  report();
});
function pinDiv(d){
  var div=document.createElement('div'); div.className='pin';
  if(d.thumb){
    var img=document.createElement('img');
    img.src=String(d.thumb);
    div.appendChild(img);
  }else{
    var noimg=document.createElement('span'); noimg.className='noimg';
    noimg.textContent='\\ud83d\\udc26';
    div.appendChild(noimg);
  }
  var nm=document.createElement('div'); nm.className='nm';
  nm.textContent=(d.name==null?'':String(d.name));
  div.appendChild(nm);
  return div;
}
function apiSetSpots(spots, fit){
  if(cluster){ cluster.setMap(null); cluster=null; }
  var pts=spots.map(function(d){
    return {lnglat:[d.glng,d.glat], id:d.id, name:d.name, thumb:d.thumb};
  });
  cluster=new AMap.MarkerCluster(map,pts,{
    gridsize:70,
    renderMarker:function(ctx){
      var d=Array.isArray(ctx.data)?ctx.data[0]:ctx.data;
      ctx.marker.setContent(pinDiv(d));
      ctx.marker.setAnchor('bottom-center');
      ctx.marker.on('click',function(){
        bridge.markerClicked(JSON.stringify(d));
      });
    },
    renderClusterMarker:function(ctx){
      var div=document.createElement('div'); div.className='clu';
      div.textContent=ctx.count;
      ctx.marker.setContent(div); ctx.marker.setAnchor('center');
      ctx.marker.on('click',function(){
        if(ctx.bounds){ map.setBounds(ctx.bounds); } else { map.zoomIn(); }
      });
    }
  });
  if(fit){ apiFit(spots); }
}
function apiFit(spots){
  if(!spots||!spots.length){ return; }
  if(spots.length===1){
    map.setZoomAndCenter(14,[spots[0].glng,spots[0].glat]); return;
  }
  var a=Infinity,b=-Infinity,c=Infinity,d=-Infinity;
  spots.forEach(function(s){
    a=Math.min(a,s.glng); b=Math.max(b,s.glng);
    c=Math.min(c,s.glat); d=Math.max(d,s.glat);
  });
  map.setBounds(new AMap.Bounds([a,c],[b,d]));
  if(map.getZoom()>16){ map.setZoom(16); }
}
function apiFocus(lat,lng,z){ map.setZoomAndCenter(z,[lng,lat]); }
function apiSetPick(on){ pickMode=on;
  map.getContainer().style.cursor=on?'crosshair':'';
}
</script></body></html>
"""


def _qwebchannel_js() -> str:
    """Qt资源里的qwebchannel.js原样内联, 避免file页外链qrc的不确定性。"""
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if f.open(QIODevice.ReadOnly):
        s = bytes(f.readAll()).decode("utf-8")
        f.close()
        return s
    return "console.error('qwebchannel.js missing');"


class _Bridge(QObject):
    """JS→Python 通道。

    QWebChannel里signal在JS侧是connect()对象(只能订阅不能调用),
    JS回调Python必须走@Slot方法; 这里收到后转成Qt信号给AmapView。
    坐标均为GCJ-02, 由AmapView转成WGS84再对外发信号。
    """
    ready = Signal()
    moved = Signal(float, float, float)   # lat, lon, zoom (GCJ)
    pickedAt = Signal(float, float)       # lat, lon (GCJ)
    markerHit = Signal(str)               # spot JSON

    @Slot()
    def mapReady(self):
        self.ready.emit()

    @Slot(float, float, float)
    def mapMoved(self, lat: float, lon: float, z: float):
        self.moved.emit(lat, lon, z)

    @Slot(float, float)
    def picked(self, lat: float, lon: float):
        self.pickedAt.emit(lat, lon)

    @Slot(str)
    def markerClicked(self, s: str):
        self.markerHit.emit(s)


class AmapView(QWidget):
    """高德交互地图控件。对外信号/接口一律使用WGS84。"""
    mapReady = Signal()
    center_moved = Signal(float, float, float)   # WGS84 lat, lon, zoom
    picked_wgs84 = Signal(float, float)
    spot_clicked = Signal(dict)

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self._ready = False
        self._pending_js: list[str] = []
        self._last_payload: tuple[str, bool] | None = None
        self._key = ""
        self._secret = ""
        self._engine = "maplibre_free"
        self._center_state = (35.0, 105.0, 4.0)   # WGS84 lat, lon, zoom
        self._center_reported = False   # JS侧已上报过真实中心(视角记忆兜底用)

        self._bridge = _Bridge(self)
        self._bridge.ready.connect(self._on_ready)
        self._bridge.moved.connect(self._on_moved)
        self._bridge.pickedAt.connect(self._on_picked)
        self._bridge.markerHit.connect(self._on_marker)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget(self)
        lay.addWidget(self.stack)

        from ..i18n import t
        self.placeholder = QLabel(t("地图加载中…（需要联网访问高德服务）",
                                    "Loading map… (requires access to Amap services)"))
        self.placeholder.setAlignment(Qt.AlignCenter)
        from .. import theme
        # 加载占位的配色随主题(旧版写死浅色底, 深色主题下一块亮灰)
        theme.set_inline_style(self.placeholder,
            f"color:{theme.LABEL_2};font-size:{theme.fpx(15)}px;"
            f"background:{theme.VIEWER_BG};")
        self.web = QWebEngineView(self)
        st = self.web.settings()
        st.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        # file://页面引用本地maplibre-gl.js需要显式允许(Qt6部分版本默认关)
        st.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        self._channel = QWebChannel(self)
        self._channel.registerObject("bmap", self._bridge)
        self.web.page().setWebChannel(self._channel)
        self.web.loadFinished.connect(self._on_load_finished)
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.web)

        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._load_timeout)
        self._fitted_visible = False
        theme.on_font_tier_changed(self._on_font_tier_changed)
        self.load_map()

    def showEvent(self, e):
        super().showEvent(e)
        # 首次真正可见时容器才有尺寸; 此前fit会在0x0容器上算出错误缩放,
        # 重发一次带fit的点位把视野校正回来(仅一次)。有存值视角(WP-Q1)时
        # 改为按存值定位——不能让这次fit把记忆的视野冲掉
        if not self._fitted_visible and self._last_payload:
            self._fitted_visible = True
            if self._load_saved_view() is not None:
                self._apply_saved_view()
            else:
                payload, _ = self._last_payload
                self.js(f"apiSetSpots({payload},true)")

    # ---- 页面装载 ----
    # 引擎枚举: maplibre_free(默认, 高德栅格瓦片零Key) / amap(高德官方JS,
    # 用户Key)。旧值 maplibre/maptiler(已移除的MapTiler引擎, 政治合规)
    # 兼容映射为 maplibre_free
    def _effective_conf(self) -> tuple[str, str, str]:
        """(engine, key, secret) —— 引擎与Key的生效配置(缺省=本机凭据文件里的值, 开源版为空)。"""
        engine = self.lib.get_setting("map_engine", "maplibre_free")
        if engine not in ("maplibre_free", "amap"):
            engine = "maplibre_free"
        if engine == "maplibre_free":
            return engine, "", ""      # 高德瓦片不需要Key
        # 自填优先, 缺省=本机凭据文件 credentials_map_local.py 里的值(开源版无此文件→为空)
        key = self.lib.get_setting("map_js_key", "") or DEFAULT_JS_KEY
        secret = self.lib.get_setting("map_js_secret", "") or DEFAULT_JS_SECRET
        return engine, key, secret

    # MapLibre style: 高德栅格瓦片(免Key, GCJ-02坐标系, 中文标注, 国内快)
    _AMAP_TILES_STYLE = (  # i18n:ok
        '{version:8,'  # i18n:ok
        ' sources:{amap:{type:"raster",tileSize:256,minzoom:3,maxzoom:18,'
        '  tiles:["https://webst01.is.autonavi.com/appmaptile?style=7&x={x}&y={y}&z={z}",'
        '         "https://webst02.is.autonavi.com/appmaptile?style=7&x={x}&y={y}&z={z}",'
        '         "https://webst03.is.autonavi.com/appmaptile?style=7&x={x}&y={y}&z={z}",'
        '         "https://webst04.is.autonavi.com/appmaptile?style=7&x={x}&y={y}&z={z}"],'
        '  attribution:"高德地图"}},'  # i18n:ok
        ' layers:[{id:"amap",type:"raster",source:"amap"}]}'
    )

    def load_map(self):
        from ..i18n import t
        self._engine, self._key, self._secret = self._effective_conf()
        if self._engine == "amap" and not self._key:
            # 高德官方引擎不再内置Key: 未配置时不加载, 给出指引
            self._ready = False
            self._load_timer.stop()
            self.placeholder.setText(
                t("未配置高德JS Key：请在设置页填写自己的Key后重开地图页\n"
                  "（默认的「免Key高德底图」引擎无需任何Key）",
                  "Amap JS key not configured: set your own key in Settings, "
                  "then reopen this page.\n(The default keyless engine needs no key.)"))
            self.stack.setCurrentWidget(self.placeholder)
            return
        qc = _qwebchannel_js()
        # 深色主题(2026-11-30审视: 此前深色下地图仍是一大块浅色底图):
        #  · 高德官方JS引擎 → 官方 dark 样式;
        #  · 免Key栅格瓦片引擎没有深色瓦片(style=8 实测是灰色素描风不是夜色),
        #    对地图画布做色彩反转; 标记气泡是画布外的DOM, 不受滤镜影响。
        from .. import theme
        dark = theme.current_mode() == "dark"
        body_cls = "dark" if dark else ""
        extra_css = ("body.dark .pin .nm{background:rgba(44,44,46,.95);"
                     "color:#F2F2F7;}"
                     "body.dark .pin img,body.dark .pin .noimg"
                     "{border-color:#2C2C2E;}")
        if self._engine == "maplibre_free":
            from ..paths import assets_dir
            map_js = (assets_dir() / "map" / "maplibre-gl.js").as_uri()
            map_css = (assets_dir() / "map" / "maplibre-gl.css").as_uri()
            style_js = self._AMAP_TILES_STYLE  # i18n:ok
            canvas_css = ("  .maplibregl-canvas{filter:invert(100%) "
                          "hue-rotate(180deg) brightness(85%) contrast(90%) "
                          "saturate(55%);}") if dark else ""
            html = (_HTML_MAPLIBRE.replace("__STYLE__", style_js)
                    .replace("__EXTRA_CSS__", extra_css + canvas_css)
                    .replace("__BODYCLASS__", body_cls)
                    .replace("__QWEBCHANNEL__", qc)
                    .replace("href=\"maplibre-gl.css\"", f"href=\"{map_css}\"")
                    .replace("src=\"maplibre-gl.js\"", f"src=\"{map_js}\""))
            html_path = self.lib.root / "maplibre.html"
            label = t("开源地图（免Key高德底图）", "Open map (keyless Amap tiles)")
            self.placeholder.setText(
                t(f"地图加载中…（{label}，需联网）",
                  f"Loading map… ({label}, internet required)"))
        else:
            html = (_HTML.replace("__SECRET__", self._secret)
                    .replace("__KEY__", self._key)
                    .replace("__EXTRA_CSS__", extra_css)
                    .replace("__BODYCLASS__", body_cls)
                    .replace("__MAPSTYLE_JS__",
                             "map.setMapStyle('amap://styles/dark');"
                             if dark else "")
                    .replace("__QWEBCHANNEL__", qc))
            html_path = self.lib.root / "amap.html"
            self.placeholder.setText(
                t("地图加载中…（需要联网访问高德服务）",
                  "Loading map… (requires access to Amap services)"))
        html = theme.resolve_inline_fonts(html)
        html_path.write_text(html, encoding="utf-8")
        self._ready = False
        self._pending_js = []
        self.stack.setCurrentWidget(self.placeholder)
        self._load_timer.start(15000)
        self.web.load(QUrl.fromLocalFile(str(html_path)))

    def ensure_keys(self) -> bool:
        """设置里的引擎/Key变更后重载页面; 返回是否发生了重载。"""
        if self._effective_conf() != (self._engine, self._key, self._secret):
            self.load_map()
            return True
        return False

    def _on_load_finished(self, ok: bool):
        if not ok:
            from ..i18n import t
            self._load_timer.stop()
            self.placeholder.setText(
                t("地图页面加载失败：请检查网络后重进地图页",
                  "Map page failed to load: check your network and reopen"))

    def _load_timeout(self):
        if not self._ready:
            from ..i18n import t
            self.placeholder.setText(
                t("地图加载超时：请检查网络（高德JS/瓦片需直连）。\n"
                  "搜索、鸟点列表等功能不受影响。",
                  "Map loading timed out: check your network (Amap JS/tiles "
                  "need direct access).\nSearch and the spot list still work."))

    def _on_ready(self):
        self._ready = True
        self._load_timer.stop()
        self.stack.setCurrentWidget(self.web)
        pending, self._pending_js = self._pending_js, []
        for code in pending:
            self.web.page().runJavaScript(code)
        self.mapReady.emit()
        # 视角记忆(WP-Q1): 有存值按存值定位(排在pending的fit之后=覆盖之);
        # 没有存值才走本次自动适配, 等适配动画结束后存一次初始视角
        if self._load_saved_view() is not None:
            self._apply_saved_view()
        else:
            QTimer.singleShot(1800, self.save_view_state)

    def js(self, code: str):
        if self._ready:
            self.web.page().runJavaScript(code)
        else:
            self._pending_js.append(code)

    def _on_font_tier_changed(self, tier=None):
        from .. import theme
        self.js(theme.html_font_vars_js((11, 14), tier))

    # ---- 对外接口(WGS84) ----
    @property
    def _is_gcj(self) -> bool:
        """当前引擎底图是否GCJ-02坐标系(高德瓦片/高德JS)。"""
        return self._engine in ("amap", "maplibre_free")

    def _to_map(self, lat: float, lon: float) -> tuple[float, float]:
        """WGS84 → 引擎世界坐标(两个引擎都是高德系=GCJ02纠偏)。"""
        return wgs84_to_gcj02(lat, lon)

    def _from_map(self, lat: float, lon: float) -> tuple[float, float]:
        return gcj02_to_wgs84(lat, lon)

    def set_spots(self, spots: list[dict], fit: bool = False):
        """spots: [{id,name,lat,lon,thumb(dataURL|None)}], 坐标WGS84。"""
        pts = []
        for d in spots:
            g_lat, g_lon = self._to_map(d["lat"], d["lon"])
            pts.append({"id": d["id"], "name": d["name"],
                        "glng": round(g_lon, 7), "glat": round(g_lat, 7),
                        "thumb": d.get("thumb")})
        payload = json.dumps(pts, ensure_ascii=False)
        self._last_payload = (payload, fit)
        self.js(f"apiSetSpots({payload},{str(fit).lower()})")

    def focus_wgs84(self, lat: float, lon: float, z: int):
        g_lat, g_lon = self._to_map(lat, lon)
        self.js(f"apiFocus({g_lat:.7f},{g_lon:.7f},{z})")

    def fit_wgs84(self, pts: list[tuple[float, float]]):
        if not pts:
            return
        if len(pts) == 1:
            self.focus_wgs84(pts[0][0], pts[0][1], 14)
            return
        marks = [{"glng": self._to_map(a, b)[1], "glat": self._to_map(a, b)[0]}
                 for a, b in pts]
        self.js("apiFit(" + json.dumps(marks) + ")")

    def set_pick(self, on: bool):
        self.js(f"apiSetPick({str(bool(on)).lower()})")

    # ---- 视角记忆(WP-Q1): 每引擎一个键 map_view_<engine>, 存WGS84中心+缩放 ----
    def _load_saved_view(self):
        """上次视角(WGS84 lat, lon, zoom); 没存过/坏数据返回None。"""
        raw = self.lib.get_setting(f"map_view_{self._engine}", "")
        if not raw:
            return None
        try:
            d = json.loads(raw)
            return (float(d["lat"]), float(d["lon"]), float(d["z"]))
        except (ValueError, TypeError, KeyError):
            return None

    def _apply_saved_view(self):
        """建图后按存值定位(有存值时替代本次自动适配)。"""
        v = self._load_saved_view()
        if v is not None:
            self.focus_wgs84(v[0], v[1], v[2])

    def save_view_state(self):
        """存当前中心/缩放(页面隐藏/主窗口关闭时调用)。
        先用moveend上报过的_center_state同步落一版(关窗竞态兜底), 再用
        runJavaScript取JS侧实时值覆盖; 页面没建好(占位中)没有视角可存。"""
        if not self._ready:
            return
        if self._center_reported:
            w_lat, w_lon, w_z = self._center_state
            self._write_view_setting(w_lat, w_lon, w_z)
        if self._engine == "maplibre_free":
            code = ("JSON.stringify({lat:map.getCenter().lat,"
                    "lon:map.getCenter().lng,z:map.getZoom()})")
        else:
            code = ("JSON.stringify({lat:map.getCenter().getLat(),"
                    "lon:map.getCenter().getLng(),z:map.getZoom()})")

        def _cb(v):
            try:
                d = json.loads(v) if isinstance(v, str) else None
                if d:
                    self._write_view_setting(float(d["lat"]),
                                             float(d["lon"]), float(d["z"]))
            except (ValueError, TypeError, RuntimeError):
                pass      # 关窗竞态/页面已拆: 留用同步落的那版
        self.web.page().runJavaScript(code, 0, _cb)

    def _write_view_setting(self, m_lat: float, m_lon: float, z: float):
        """引擎坐标(两引擎均GCJ-02)→WGS84后写 map_view_<引擎>(JSON)。"""
        try:
            w_lat, w_lon = self._from_map(m_lat, m_lon)
            self.lib.set_setting(
                f"map_view_{self._engine}",
                json.dumps({"lat": round(w_lat, 6), "lon": round(w_lon, 6),
                            "z": round(float(z), 2)}))
        except (TypeError, ValueError):
            pass

    def clear_saved_view(self):
        """清除本引擎的视角记忆(地图页「回到全部鸟点」= 回归自动适配)。"""
        self.lib.set_setting(f"map_view_{self._engine}", "")

    # ---- JS回调 ----
    def _on_moved(self, lat: float, lon: float, z: float):
        w_lat, w_lon = self._from_map(lat, lon)
        self._center_state = (w_lat, w_lon, z)
        self._center_reported = True
        self.center_moved.emit(w_lat, w_lon, z)

    def _on_picked(self, lat: float, lon: float):
        w_lat, w_lon = self._from_map(lat, lon)
        self.picked_wgs84.emit(w_lat, w_lon)

    def _on_marker(self, s: str):
        try:
            self.spot_clicked.emit(json.loads(s))
        except (ValueError, TypeError):
            pass


def thumb_data_url(lib, cover_photo_id: int | None) -> str | None:
    """鸟点封面照 → webp dataURL(给JS marker用), 失败返回None。"""
    if not cover_photo_id:
        return None
    row = lib.conn.execute(
        "SELECT path, file_hash FROM photos WHERE id=?",
        (cover_photo_id,)).fetchone()
    if not row:
        return None
    from ..media import ensure_thumbnail
    tp = ensure_thumbnail(lib.root, row["path"], row["file_hash"], 96)
    if not tp:
        return None
    b64 = base64.b64encode(Path(tp).read_bytes()).decode()
    return f"data:image/webp;base64,{b64}"
