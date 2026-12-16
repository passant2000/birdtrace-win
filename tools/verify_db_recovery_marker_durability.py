# -*- coding: utf-8 -*-
"""L: 恢复标记持久化故障模型（V12 §九 测试 L；§3.8.6）。

输出固定结果表：每个故障模型单独一行，结论只能写「已验证」或「未验证」。
L-1 进程被强制终止（本环境可执行）：4 个写入阶段 × create/replace ×
    os._exit / TerminateProcess × 100 次 → 只记为「进程崩溃模型（F1）」。
L-2 操作系统崩溃：本环境不执行 → 未验证。
L-3 断电：本环境无法执行 → 未验证。
L-4 记录规则：结果表带「阶段」列；os._exit 结果只记 F1；L-2/L-3 保留行不删。
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PAD = "x" * 200
OLD = (json.dumps({"recovery_id": "22222222-3333-4444-5555-666666666666",
                   "stage": "planned", "seq": 1, "pad": PAD}, sort_keys=True) + "\n").encode()
NEW = (json.dumps({"recovery_id": "22222222-3333-4444-5555-666666666666",
                   "stage": "archiving_db", "seq": 2, "pad": PAD}, sort_keys=True) + "\n").encode()
PROCESS_TERMINATE = 0x0001

STAGES = {
    1: "① Python 文件对象缓冲区（write 返回，未 flush）",
    2: "② flush() 之后、os.fsync() 之前",
    3: "③ os.fsync() 之后、os.rename/os.replace 之前",
    4: "④ os.rename/os.replace 返回之后",
}


def child(op, stage, mech, wd):
    m = os.path.join(wd, "M.json")
    tmp = os.path.join(wd, "M.tmp")
    sig = os.path.join(wd, "sig")

    def stop():
        if mech == "exit":
            os._exit(3)
        with open(sig, "wb") as s:
            s.write(b"1")
        while True:
            time.sleep(0.05)

    f = open(tmp, "wb")
    f.write(NEW)
    if stage == 1:
        stop()
    f.flush()
    if stage == 2:
        stop()
    os.fsync(f.fileno())
    if stage == 3:
        stop()
    f.close()
    if op == "create":
        os.rename(tmp, m)
    else:
        os.replace(tmp, m)
    stop()


def kill_proc(proc):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(PROCESS_TERMINATE, False, proc.pid)
    if not h:
        return False
    try:
        k.TerminateProcess(h, 1)
    finally:
        k.CloseHandle(h)
    return True


def classify(m_path):
    if not os.path.exists(m_path):
        return "absent"
    try:
        b = open(m_path, "rb").read()
    except OSError:
        return "invalid"
    if b == OLD:
        return "old"
    if b == NEW:
        return "new"
    return "invalid"


def main():
    if len(sys.argv) >= 6 and sys.argv[1] == "--child":
        child(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
        return 0

    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_l")
    wd = os.path.join(base, "l1_work")
    if os.path.isdir(wd):
        import shutil
        shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    n_iter = 100
    m = os.path.join(wd, "M.json")
    tmp = os.path.join(wd, "M.tmp")
    sig = os.path.join(wd, "sig")
    script = os.path.abspath(__file__)

    def rm(p):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

    failures = []
    rows = []
    t_start = time.perf_counter()
    for op in ("create", "replace"):
        for stage in (1, 2, 3, 4):
            exp = ("new" if stage == 4 else ("absent" if op == "create" else "old"))
            for mech in ("exit", "term"):
                counts = {"absent": 0, "old": 0, "new": 0, "invalid": 0}
                bad = 0
                for i in range(n_iter):
                    rm(m); rm(tmp); rm(sig)
                    if op == "replace":
                        with open(m, "wb") as f:
                            f.write(OLD)
                    proc = subprocess.Popen(
                        [sys.executable, script, "--child", op, str(stage), mech, wd],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if mech == "exit":
                        proc.wait()
                    else:
                        deadline = time.perf_counter() + 20.0
                        saw = False
                        while time.perf_counter() < deadline:
                            if os.path.exists(sig):
                                saw = True
                                break
                            if proc.poll() is not None:
                                break
                            time.sleep(0.002)
                        if not kill_proc(proc) and proc.poll() is None:
                            proc.kill()
                        proc.wait()
                        if not saw:
                            bad += 1
                    st = classify(m)
                    counts[st] += 1
                    if st != exp:
                        bad += 1
                ok = counts[exp] == n_iter and counts["invalid"] == 0 and bad == 0
                rows.append((op, stage, mech, exp, counts, ok))
                if not ok:
                    failures.append((op, stage, mech, counts, exp))

    # ---------------- 输出固定结果表（L-4 记录规则）----------------
    print("=" * 78)
    print("TEST L: 恢复标记持久化故障模型（V12 §3.8.6）")
    print("time_utc: %s" % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    print("python  : %s" % sys.version.split()[0])
    print("=" * 78)
    print("L-1 进程被强制终止（F1 进程崩溃模型）— 每格 n=%d" % n_iter)
    print("%-8s %-4s %-5s %-6s | %s" % ("op", "stage", "mech", "expect", "M state distribution"))
    print("-" * 78)
    for op, stage, mech, exp, counts, ok in rows:
        print("%-8s %-5d %-5s %-6s | absent=%d old=%d new=%d invalid=%d  [%s]"
              % (op, stage, mech, exp, counts["absent"], counts["old"],
                 counts["new"], counts["invalid"], "PASS" if ok else "FAIL"))
    print("-" * 78)
    print("L-1 阶段标注（注入点所处写入阶段）:")
    for k in sorted(STAGES):
        print("  stage %d = %s" % (k, STAGES[k]))
    print("")
    print("固定结果表（每个故障模型单独一行，结论只能写 已验证/未验证）:")
    print("| 故障模型 | 注入时点(阶段) | 样本数 | M 状态分布 | 结论 | 证据 |")
    print("|---|---|---|---|---|---|")
    l1_all_ok = not failures
    l1_dist = {}
    for op, stage, mech, exp, counts, ok in rows:
        k = "%s/stage%d/%s" % (op, stage, mech)
        l1_dist[k] = "ok" if ok else "FAIL"
    print("| F1 进程被强制终止 | 阶段① ② ③ ④ × create/replace × os._exit/TerminateProcess | %d | 全部为 完整旧状态/完整新状态/首次创建前不存在；invalid=0 | %s | tools/verify_db_recovery_marker_durability.py 输出 |"
          % (len(rows) * n_iter, "已验证" if l1_all_ok else "未验证(FAIL)"))
    print("| F2 操作系统崩溃 | — | 0 | — | 未验证 | 本环境不执行（需管理员 bugcheck 工具 + 真重启） |")
    print("| F3 断电 | — | 0 | — | 未验证 | 本环境无法执行（无断电注入设备） |")
    print("")
    print("L-4 记录规则: os._exit/TerminateProcess 结果只记在「F1 进程被强制终止」一行；"
          "F2/F3 保留行并写「未验证」；F1 的通过不外推为 F2/F3 的保证。")
    print("=" * 78)
    print("elapsed: %.1fs" % (time.perf_counter() - t_start))
    ok = c_ok = (len(failures) == 0)
    print("L SUMMARY: %d cells, %d failed" % (len(rows), len(failures)))
    print("L RESULT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
