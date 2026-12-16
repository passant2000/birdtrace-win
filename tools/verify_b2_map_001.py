# -*- coding: utf-8 -*-
"""BT-MAP-001 验证：两套地图引擎的 pinDiv 用 DOM textContent，不把鸟点名拼进 HTML。
使用 Node.js 对实际模板里的 pinDiv JS 做 DOM stub 行为测试。"""
import json, subprocess, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.ui import amap_view

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def extract_fn(html):
    start = html.index("function pinDiv(d){")
    i = html.index("{", start)
    depth = 0
    for j in range(i, len(html)):
        if html[j] == "{":
            depth += 1
        elif html[j] == "}":
            depth -= 1
            if depth == 0:
                return html[start:j + 1]
    raise RuntimeError("pinDiv not closed")

HARNESS = r'''
function makeEl(tag){ return {
  tagName: tag, children: [], className: '', _text: '', src: '',
  appendChild(c){ this.children.push(c); },
  addEventListener(){},
  set textContent(v){ this._text = String(v); },
  get textContent(){ return this._text; },
  set innerHTML(v){ throw new Error('innerHTML used'); },
  get innerHTML(){ throw new Error('innerHTML read'); }
};}
global.document = { createElement: makeEl };
__FN__
const bad = '<img src=x onerror=alert(1)>';
const r1 = pinDiv({name: bad, thumb: ''});
const nm1 = r1.children.find(c => c.className === 'nm');
const r2 = pinDiv({name: '安全鸟点', thumb: 'http://example/a.png'});
const nm2 = r2.children.find(c => c.className === 'nm');
const img2 = r2.children.find(c => c.tagName === 'img');
console.log(JSON.stringify({
  name1: nm1 ? nm1.textContent : null,
  hasImg1: r1.children.some(c => c.tagName === 'img'),
  hasNoimg1: r1.children.some(c => c.className === 'noimg'),
  name2: nm2 ? nm2.textContent : null,
  img2src: img2 ? img2.src : null
}));
'''

def test_template(name, html):
    fn = extract_fn(html)
    check("innerHTML" not in fn, "%s pinDiv 不含 innerHTML" % name)
    js = HARNESS.replace("__FN__", fn)
    with tempfile.TemporaryDirectory(prefix="bt_b2_map_") as td:
        p = Path(td) / "t.js"
        p.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", str(p)], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            check(False, "%s Node 执行失败: %s" % (name, (r.stderr or r.stdout)[-300:]))
            return
        out = json.loads(r.stdout.strip().splitlines()[-1])
    check(out["name1"] == "<img src=x onerror=alert(1)>", "%s 恶意名称按文本保留" % name)
    check(not out["hasImg1"], "%s 恶意名称未生成 img 元素" % name)
    check(out["hasNoimg1"], "%s 无缩略图显示占位" % name)
    check(out["name2"] == "安全鸟点", "%s 正常名称 textContent 正确" % name)
    check(out["img2src"] == "http://example/a.png", "%s 缩略图 src 正确" % name)

def main():
    test_template("MapLibre", amap_view._HTML_MAPLIBRE)
    test_template("AMap", amap_view._HTML)
    print("MAP_001 SUMMARY: %d failed" % len(FAILED))
    print("MAP_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
