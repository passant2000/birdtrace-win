# tools/precheck — B1 实施前置测试（A 类）

V12 执行规格 §九 A 类的实施前置测试脚本（`P-1`～`P-6`、`P-8`）。它们只验证操作系统 /
SQLite 的基础原语，**不依赖、不修改 BirdTrace 业务源码**，只在各自的临时工作目录
（`--workdir`，默认系统临时目录）里读写，**不打开任何真实图库或数据库**。

| 编号 | 脚本 | 内容 |
|---|---|---|
| P-1 | `p1_ntfs_no_overwrite.py` | NTFS 上 `os.rename(tmp,dst)` 无覆盖落定：目标存在必失败、原目标不变、tmp 仍在、目标不存在正常落定、写中途中断不留半截 dst |
| P-2 | `p2_marker_tmp_write.py` | 恢复标记写原语：tmp → write → flush → fsync → rename；只读目录 / ENOSPC / write 错 / flush 错 / fsync 错 → 不改名、无半截正式名 |
| P-3 | `p3_atomic_replace_crash.py` | 恢复标记首次创建（`os.rename`）与状态更新（`os.replace`）在**进程崩溃模型 F1** 下：10 个时点 × 2 种杀法（`os._exit` / `TerminateProcess`）各 ≥100 次，`M` 只有「旧完整 / 新完整 / 首次创建前不存在」 |
| P-4 | `p4_identity_sha256.py` | 文件身份（卷序列号 + file index）可读、改名后不变；1 GiB SHA-256 带进度；只读打开 WAL 库 → D/W 不变、SHM 变化 |
| P-5 | `p5_byte_lock.py` | `.birdtrace.lock` 字节锁：第二进程失败；持有进程被杀后自动释放；残留锁文件不影响 |
| P-6 | `p6_fs_type_probe.py` | 卷文件系统类型探测（NTFS + DRIVE_FIXED 放行；不存在的卷 → 不抛异常、不支持） |
| P-8 | `p8_backup_baseline_50k.py` | 合成 5 万张图库（test13 SCHEMA + `_migrate` 常见列）的备份基线：db/WAL 大小、`Connection.backup` 冷/热耗时、备份大小、`quick_check` 耗时、7 份占用与峰值、启动延迟估算 |

## 复跑

```bash
# 在仓库根目录（Windows / NTFS 本地盘；建议用 --workdir 指定独立目录）
python tools/precheck/p1_ntfs_no_overwrite.py --workdir D:/tmp/bt_precheck/p1
python tools/precheck/p2_marker_tmp_write.py  --workdir D:/tmp/bt_precheck/p2
python tools/precheck/p3_atomic_replace_crash.py --workdir D:/tmp/bt_precheck/p3 --iterations 100
python tools/precheck/p4_identity_sha256.py   --workdir D:/tmp/bt_precheck/p4
python tools/precheck/p5_byte_lock.py         --workdir D:/tmp/bt_precheck/p5
python tools/precheck/p6_fs_type_probe.py     --workdir D:/tmp/bt_precheck/p6
python tools/precheck/p8_backup_baseline_50k.py --workdir D:/tmp/bt_precheck/p8
```

每个脚本输出逐条 `[PASS]/[FAIL]` 断言、`SUMMARY` 与 `RESULT: PASS/FAIL`，退出码 0 / 1 / 2（环境不符）。
测试结果与原始输出见 `docs/prechecks/B1-precheck-report-2026-12-16.md` 与 `docs/prechecks/raw/`。

## 边界

- P-3 只证明 **F1 进程崩溃模型**；**不证明** F2 操作系统崩溃或 F3 断电持久性，结论不得外推（V12 §3.8.6）。
- P-1 / P-6 的 FAT32 / exFAT / 可移动 / SMB 分支需要对应卷；执行机器没有这些卷时脚本会标 `NOT EXECUTED`，不得用 NTFS 结果推断。
- 这些是实施前的原语测试；B 类实施后验收测试（G/H/I/J/K/L/M/N 等）不在这里，尚未执行。
