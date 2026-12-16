# -*- coding: utf-8 -*-
"""子进程崩溃注入 helper（N2/N3/N4 用）：在 C-B 恢复的基线文件写入处 os._exit。

用法: python _db_recovery_child_crash.py <root> <mode>
  baseline_tmp_mid           写基线 tmp 一半后 os._exit
  baseline_before_rename     基线 tmp 写完/fsync 后、os.rename 前 os._exit
  after_baseline_before_marker  基线文件落定后、写 planned 标记前 os._exit
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from _db_recovery_testkit import StubUI, S, R  # noqa: E402


def main():
    root, mode = sys.argv[1], sys.argv[2]

    if mode in ("baseline_tmp_mid", "baseline_before_rename"):
        orig = S.write_new_atomic

        def patched(target, data, tmp_path=None):
            if "baseline.json" in str(target):
                tp = str(tmp_path) if tmp_path else (str(target) + ".crashtmp")
                with open(tp, "wb") as f:
                    if mode == "baseline_tmp_mid":
                        f.write(data[: max(1, len(data) // 2)])
                    else:
                        f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os._exit(17)
            return orig(target, data, tmp_path=tmp_path)

        S.write_new_atomic = patched
    elif mode == "after_baseline_before_marker":
        def patched_marker(root_, M):
            os._exit(17)
        R.write_marker_new = patched_marker
    else:
        raise SystemExit("unknown mode " + mode)

    ui = StubUI(on_choose=lambda ctx: ctx["candidates"][0]["path"])
    R._cb_flow(root, ui=ui)
    os._exit(0)


if __name__ == "__main__":
    main()
