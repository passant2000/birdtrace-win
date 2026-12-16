# -*- coding: utf-8 -*-
"""清晰度计算后台线程(过片自动预选, 2026-12-15): 给传入 id 里还没算
清晰度的照片补 photos.sharpness。

照 AestheticWorker 的模式(QThread + 分批 commit + 进度/完成信号),
CPU 推理在本线程执行(onnxruntime 释放 GIL); 解码+检测再用
ThreadPoolExecutor(4) 并行提速——PIL 解码各自独立, InferenceSession.run
线程安全可共享同一检测器; 结果写库照 AestheticWorker 在本线程走
lib.conn(thread-local 连接, set_sharpness 内 commit)。

模型缺失/不可用时 detector=None → 全部走整框 Tenengrad 回退, 并在
finished_all 的 missing_model 里如实标记(不弹窗, 让界面显示说明)。
单张失败(坏图/怪尺寸)只跳过这一张, 不影响其它照片。
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..db import Library
from .sharpness import photo_sharpness

MAX_WORKERS = 4          # 解码+检测并行度(onnxruntime.run 释放 GIL)
COMMIT_EVERY = 20        # 每 20 张提交一次, 中断也保住已算的
PROGRESS_EVERY = 5       # 进度信号节流


class SharpnessWorker(QThread):
    progress = Signal(int, int)        # done, total
    finished_all = Signal(dict)        # {"done","ok","failed","missing_model"}

    def __init__(self, lib: Library, ids: list[int], assets_dir: Path,
                 parent=None):
        super().__init__(parent)
        self.lib = lib
        self.ids = [int(i) for i in (ids or [])]
        self.assets = Path(assets_dir)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            self._run_pipeline()
        finally:
            self.lib.close_thread_conn()

    def _run_pipeline(self):
        try:
            self._run_impl()
        except Exception as e:          # 兜底: 任何异常也要发完成信号,
            self.lib.conn.commit()      # 界面不能卡在「计算中」
            self.finished_all.emit({"done": 0, "ok": 0, "failed": 0,
                                    "missing_model": False,
                                    "error": str(e)})

    def _run_impl(self):
        from ..ai.keypoints import KEYPOINT_MODEL, KeyPointDetector
        from ..exif import load_rgb
        model = self.assets / "models" / KEYPOINT_MODEL
        missing_model = not model.exists()
        detector = None
        if not missing_model:
            detector = KeyPointDetector(model, use_gpu=False)
            if not detector.available():
                detector = None
                missing_model = True
        rows = self.lib.pending_sharpness(self.ids)
        # 只处理框可解析的(无 rank=1 框的本来就算不了头部, 整框回退也
        # 没有裁剪依据——留给门档判「no_sharp」待定)
        items = []
        for r in rows:
            try:
                box = json.loads(r["box_json"]) if r["box_json"] else None
                if box and len(box) >= 4:
                    items.append((int(r["id"]), str(r["path"]),
                                  float(r["iso"]) if r["iso"] is not None else None,
                                  [float(v) for v in box[:4]]))
            except (TypeError, ValueError):
                continue
        total = len(items)
        if not total:
            self.finished_all.emit({"done": 0, "ok": 0, "failed": 0,
                                    "missing_model": missing_model})
            return

        def one(item):
            """解码+计算(线程池里跑); 失败返回 None(只跳过这一张)。"""
            pid, path, iso, box = item
            try:
                img = load_rgb(path)
            except Exception:
                return pid, None
            try:
                return pid, photo_sharpness(img, box, iso=iso,
                                            detector=detector)
            except Exception:
                return pid, None

        # 预热模型(懒加载只在首个 detect 里发生; 提前做掉避免多线程
        # 同时 _load 各建一个 session)
        if detector is not None:
            import numpy as np
            try:
                detector.detect(np.zeros((32, 32, 3), dtype=np.uint8))
            except Exception:
                pass

        done = ok = failed = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            # 分片提交(切片内保持顺序): stop 后不再排新片, 已提交的
            # 小片跑完即收(比一次性 map 全量提交更快停下来)
            pos = 0
            while pos < total and not self._stop:
                batch = items[pos:pos + MAX_WORKERS * 16]
                pos += len(batch)
                for pid, score in pool.map(one, batch):
                    if score is not None:
                        self.lib.set_sharpness(pid, float(score))
                        ok += 1
                        if ok % COMMIT_EVERY == 0:
                            self.lib.conn.commit()
                    else:
                        failed += 1
                    done += 1
                    if done % PROGRESS_EVERY == 0 or done == total:
                        self.progress.emit(done, total)
        self.lib.conn.commit()      # 停止/结束时也提交, 保住已算的
        self.finished_all.emit({"done": done, "ok": ok, "failed": failed,
                                "missing_model": missing_model})
