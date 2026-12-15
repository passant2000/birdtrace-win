# -*- coding: utf-8 -*-
"""非鸟误识别标定工具(只读诊断, 不改任何程序行为)。

对给定文件夹里的照片逐张跑**现成的**识别引擎(sp_engine), 把决定"写名 /
非鸟 / 名录落空"的关键信号打印并写成 CSV, 用于标定一个「非鸟筛查」门槛。

关键点:
· 不改 `app/ai/**` 任何文件; 只在**本脚本进程内**给 `_classify_box` 套
  一层记录器, 拿到每次分类的全类最大概率 gprob(非鸟门的判据本身)、
  名录内 top1 概率、候选分布。程序正常运行时没有这层记录器。
· 不建库、不写库、不碰真实图库; 只读照片文件。
· 用途: 用户把「非鸟被写成鸟」和「真鸟被判未识别」两组样片放进两个
  文件夹, 各跑一次, 比较两组的 gprob / 分布平坦度, 再决定门槛改不改、
  改到多少(改动需用户拍板, 因为动的是冻结的识别管线)。

用法:
  .venv/Scripts/python.exe -X utf8 tools/nonbird_calibrate.py \
      --dir <照片文件夹> --out data/_nonbird_eval/nonbird.csv
  可选: --region CN-BJ (默认 GLOBAL=不做地区过滤) --gpu --limit 200
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="照片文件夹(只读)")
    ap.add_argument("--out", default="data/_nonbird_eval/result.csv")
    ap.add_argument("--region", default="GLOBAL", help="识别地区 id, 默认 GLOBAL")
    ap.add_argument("--regions", default="",
                    help="按文件指定地区的 JSON: {\"文件名\": \"CN-SH\", ...}; "
                         "给了它则每张用各自的地区过滤(与软件里一致)")
    ap.add_argument("--gpu", action="store_true", help="用 GPU(默认 CPU, 更稳)")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 张(0=全部)")
    ap.add_argument("--conf", type=float, default=0.25, help="检测阈值, 默认 0.25")
    a = ap.parse_args()

    src = Path(a.dir)
    if not src.is_dir():
        print(f"不是文件夹: {src}")
        return 2
    files = sorted(p for p in src.iterdir()
                   if p.is_file() and p.suffix.lower() in EXTS)
    if a.limit:
        files = files[:a.limit]
    if not files:
        print(f"文件夹里没有照片(支持 {', '.join(EXTS)}): {src}")
        return 2

    from app.ai.engine import build_recognizer
    from app.ai.pipeline import load_rgb
    from app.i18n import t  # noqa: F401  (与程序同环境)
    assets = PROJ / "assets"
    print(f"载入识别引擎(CPU={not a.gpu})…")
    eng = build_recognizer(assets, "sp", use_gpu=a.gpu, conf=a.conf)
    region_map: dict = {}
    if a.regions:
        import json
        region_map = json.loads(Path(a.regions).read_text(encoding="utf-8"))

    cap: list = []          # 当前这次 classify 里 _probs 返回的数组(按调用顺序)
    rows: list[dict] = []

    orig_probs = eng._probs

    def _probs_hook(crop):
        p = orig_probs(crop)
        cap.append(p)
        return p

    orig_cb = eng._classify_box

    def _cb_hook(img, box, tiers_, topk, min_conf=None):
        cap.clear()
        fname = getattr(_cb_hook, "cur", "")
        rec, why = orig_cb(img, box, tiers_, topk, min_conf=min_conf)
        attempt = getattr(_cb_hook, "attempt", 0)
        _cb_hook.attempt = attempt + 1
        probs = cap[0] if cap else None
        if probs is None:
            gprob = None
            cand = []
        else:
            gprob = float(probs.max())
            picked = eng._hard_filter(probs, tiers_, 5) or []
            cand = [{"code": p["code"], "cn": p.get("cn") or p.get("en") or "",
                     "prob": float(p["prob"])} for p in picked]
        t1 = cand[0] if cand else {}
        t2 = cand[1] if len(cand) > 1 else {}
        rows.append({
            "file": fname, "attempt": attempt,
            "box": ",".join(str(int(v)) for v in box),
            "gprob": "" if gprob is None else round(gprob, 5),
            "why": why,
            "top1_code": t1.get("code", ""),
            "top1_name": t1.get("cn", ""),
            "top1_prob": round(t1.get("prob", 0.0), 5) if t1 else "",
            "top2_code": t2.get("code", ""),
            "top2_prob": round(t2.get("prob", 0.0), 5) if t2 else "",
            "margin": (round(t1.get("prob", 0.0) - t2.get("prob", 0.0), 5)
                       if t1 and t2 else ""),
            "wrote_name": 1 if rec else 0,
        })
        return rec, why

    eng._probs = _probs_hook
    eng._classify_box = _cb_hook

    out = Path(a.out)
    if not out.is_absolute():
        out = PROJ / out
    out.parent.mkdir(parents=True, exist_ok=True)
    finals = []
    try:
        for i, f in enumerate(files, 1):
            rid = region_map.get(f.name) or a.region
            rid = None if rid in ("", "GLOBAL") else rid
            _cb_hook.cur = f.name
            _cb_hook.attempt = 0
            img = load_rgb(str(f))
            recs = eng.recognize(img, rid, 1)
            verdict = recs[0]["species_code"] if recs else "(未识别)"
            conf = round(recs[0]["confidence"], 4) if recs else ""
            finals.append({"file": f.name, "region": rid or "GLOBAL",
                           "verdict": verdict, "confidence": conf})
            print(f"[{i}/{len(files)}] {f.name} [{rid or 'GLOBAL'}]: "
                  f"{verdict} {conf}", flush=True)
    finally:
        eng._probs = orig_probs
        eng._classify_box = orig_cb

    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    fin = out.with_name(out.stem + "_verdicts.csv")
    with open(fin, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "region", "verdict", "confidence"])
        w.writeheader()
        w.writerows(finals)

    # 摘要: 每张照片第一次尝试的 gprob 分布 + 最终去向计数
    first = {}
    for r in rows:
        first.setdefault(r["file"], r)
    named = sum(1 for r in first.values() if r["wrote_name"])
    nonbird = sum(1 for r in first.values() if r["why"] == "nonbird")
    lowconf = sum(1 for r in first.values() if r["why"] == "lowconf")
    gs = [r["gprob"] for r in first.values() if r["gprob"] != ""]
    print("\n===== 摘要 =====")
    print(f"照片 {len(files)} 张: 写名 {named} / 非鸟门 {nonbird} / "
          f"名录落空 {lowconf} / 无检测 {len(files) - len(first)}")
    if gs:
        gs.sort()
        print(f"首次尝试 gprob: 最小 {gs[0]:.4f}  中位 "
              f"{gs[len(gs) // 2]:.4f}  最大 {gs[-1]:.4f}")
    print(f"明细: {out}")
    print(f"逐张结论: {fin}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
