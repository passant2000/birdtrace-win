# B1 实施前置测试报告（A 类：P-1～P-6、P-8）

- 日期：2026-12-16
- 依据：`docs/执行规格-41轮审查整改-2026-12-15.md`（v12 §九 A 类实施前置测试；§3.1 第 8、9 条；§3.8.6）
- 执行范围：**只执行 A 类前置测试 P-1～P-6、P-8**。
- 边界：**未修改 BirdTrace 业务源码，未执行数据库迁移，未操作任何真实图库数据**；测试只在自己的临时工作目录（`D:\tmp2\_b1_precheck_run\<test>_raw`，仓库外）读写。
- 结论：**7 项全部 PASS**（P-3 通过 → 不触发 §3.8.6-G 版本化方案切换）。
- 第十二轮复审修正（2026-12-16）：**P-8 保留空间统计口径修正并重跑**（旧代码把 cold-*/hot-* 测量文件计入保留容量，见 §3 P-8「修正记录」）；**P-1～P-6 未重跑，其结果未改动**。
- 未执行项（不得当作已通过）：P-7（属 B3 前置，不在本轮范围）；P-1/P-6 的 FAT32/exFAT/可移动/SMB 分支（本机无此类卷）；P-3 的 F2 操作系统崩溃与 F3 断电（本环境不可测，**结果不得外推**）；全部 B 类实施后验收测试；B1 源码实施未开始。

## 1. 测试环境（7 项测试共用）

| 项 | 值 |
|---|---|
| 操作系统 | Windows 11，版本 10.0.26200.8655（`platform.platform()` = `Windows-11-10.0.26200-SP0`） |
| Python | 3.14.6（tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10）[MSC v.1944 64 bit (AMD64)] |
| SQLite | 3.50.4（Python 内置 `sqlite3`） |
| 测试文件系统 | NTFS（D: 与 C:，`DRIVE_FIXED`；D: 卷序列号 0xCC2478A5） |
| 测试工作目录 | `D:\tmp2\_b1_precheck_run\<test>_raw`（仓库外临时目录，测试自行清理；不含真实图库） |
| 不具备的卷 | FAT32 / exFAT / 可移动 / SMB（相关分支标注 NOT EXECUTED，不以 NTFS 推断） |
| 测试日期（UTC） | 2026-12-16T02:43Z ～ 02:49Z（P-3 全量 271.2 s） |

## 2. 总览

| 编号 | 测试 | 脚本（`tools/precheck/`） | 判定 | 原始输出 |
|---|---|---|---|---|
| P-1 | NTFS 无覆盖落定（`os.rename`） | `p1_ntfs_no_overwrite.py` | **PASS**（5/5 断言） | `raw/p1_ntfs_no_overwrite.txt` |
| P-2 | 恢复标记临时文件写入原语 | `p2_marker_tmp_write.py` | **PASS**（6/6 断言） | `raw/p2_marker_tmp_write.txt` |
| P-3 | 首次创建 `os.rename` / 更新 `os.replace` 进程崩溃注入（F1） | `p3_atomic_replace_crash.py` | **PASS**（20 格 × 100 次，0 失败） | `raw/p3_atomic_replace_crash.txt` |
| P-4 | 文件身份与 SHA-256 / WAL 只读 SHM | `p4_identity_sha256.py` | **PASS**（10/10 断言） | `raw/p4_identity_sha256.txt` |
| P-5 | 字节锁原语（`.birdtrace.lock`） | `p5_byte_lock.py` | **PASS**（3/3 断言） | `raw/p5_byte_lock.txt` |
| P-6 | 卷文件系统类型探测 | `p6_fs_type_probe.py` | **PASS**（5/5 断言） | `raw/p6_fs_type_probe.txt` |
| P-8 | 5 万张库备份基线（合成库） | `p8_backup_baseline_50k.py` | **PASS**（5/5 断言；含 6a/6b/6c 保留容量断言；第十二轮复审后重跑） | `raw/p8_backup_baseline_50k.txt` |

**复跑**：见 `tools/precheck/README.md`，例如 `python tools/precheck/p3_atomic_replace_crash.py --workdir D:/tmp/p3 --iterations 100`。各脚本输出逐条 `[PASS]/[FAIL]`、`SUMMARY`、`RESULT` 与退出码（0 通过 / 1 失败 / 2 环境不符）。

## 3. 各测试详细

### P-1  NTFS 无覆盖落定（os.rename）

- **测试目的**：验证 V12 §3.1 第 9 条 / §3.2.1 A-2 依赖的落定原语：NTFS 上 `os.rename(tmp, dst)` 在目标已存在时必须失败且原目标逐字节不变、tmp 仍在；目标不存在时正常落定；写 tmp 中途进程被杀不会留下内容不完整的正式目标文件（`catalog.db` / 恢复标记落定的前提）。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p1_ntfs_no_overwrite.py`

**原始执行输出**（`docs/prechecks/raw/p1_ntfs_no_overwrite.txt` 全文）：

```text
========================================================================
TEST P-1: NTFS no-overwrite landing (os.rename)
time_utc   : 2026-12-16T02:43:44Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p1_ntfs_no_overwrite_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
[PASS] 1 target-exists -> os.rename fails (20 iters) -- last exception: FileExistsError: [WinError 183] 当文件已存在时，无法创建该文件。: 'D:/tmp2/_b1_precheck_run/p1_ntfs_no_overwrite_raw\\landing.tmp' -> 'D:/tmp2/_b1_precheck_run/p1_ntfs_no_overwrite_raw\\landing.dst'
[PASS] 2 original target bytes unchanged after failed rename
[PASS] 3 tmp still exists with unchanged content after failed rename
[PASS] 4 target-absent -> rename succeeds, dst==A, tmp gone -- dst sha256=fea1c569dc4cb098
[PASS] 5 interruption mid-write: no incomplete dst (20 iters) -- dst absent=20, dst present(full)=0, partial_dst=0
info: after final interruption tmp exists=True size=2097152 (partial tmp allowed)
NOTE: FAT32 / exFAT / SMB variants: NOT EXECUTED on this machine (no such volume available); NTFS result must not be extrapolated.
------------------------------------------------------------------------
P-1 SUMMARY: 5 assertions, 5 passed, 0 failed
P-1 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 5/5 断言通过。①目标已存在：20 次全部抛 `FileExistsError [WinError 183]`；②原目标字节不变；③tmp 仍在且内容不变；④目标不存在：落定成功、`dst` == A 的 65569 字节（sha256 前缀 `fea1c569dc4cb098`）、tmp 消失；⑤中断注入 20 次：`dst` 20 次均不存在，0 次出现半截 `dst`（残留半截 tmp 2 MiB，允许）。
- **失败时的具体错误和影响（本次未发生）**：若①失败（目标存在却落定成功）→ §3.2.1 A-2「无覆盖」不变量不成立，B1 所有依赖 `os.rename` 的落定（恢复标记、基线文件、备份 `.part` → 正式名）都可能覆盖已有文件，B1 不能按现设计实施；若②/③失败 → 失败时原目标或 tmp 内容被改动，数据受损；若⑤失败（出现半截 `dst`）→ 恢复落定可能留下不完整文件，导致 `catalog.db` / 标记损坏。本次全部未发生。
- **备注**：**FAT32 / exFAT / SMB 分支：未执行**——本机只有 C:/、D: 两个 NTFS 卷（E: 是光驱），没有相应卷可测；按规格不得用 NTFS 结果推断，这些文件系统需在具备对应卷的环境中补测（或 B1 实施时按 §3.2.1 A-2-(f) 探测并拒绝不支持的文件系统）。

### P-2  恢复标记临时文件写入原语

- **测试目的**：验证 V12 §3.8.4-A 的恢复标记写原语：同目录 tmp（独占创建）→ write → flush → `os.fsync` → close → `os.rename(tmp, dst)`；并验证在只读目录 / 磁盘满（ENOSPC）/ write 抛错 / flush 抛错 / fsync 抛错时，流程**不会调用 rename、不会出现半截正式名**。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p2_marker_tmp_write.py`

**原始执行输出**（`docs/prechecks/raw/p2_marker_tmp_write.txt` 全文）：

```text
========================================================================
TEST P-2: marker temp-file write primitives
time_utc   : 2026-12-16T02:43:47Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p2_marker_tmp_write_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
[PASS] A real write/flush/fsync/rename lands complete file -- dst_bytes=3328 rename_calls=1
[PASS] B read-only directory -> PermissionError, rename not called, dst absent -- PermissionError: [Errno 13] Permission denied: 'D:/tmp2/_b1_precheck_run/p2_marker_tmp_write_raw\\ro_dir\\marker.tmp'
[PASS] C disk full (ENOSPC on write) -> failure, rename not called, no final name -- raised=OSError: [Errno 28] No space left on device; dst_exists=False; tmp_exists=True
[PASS] D write error (EIO on write) -> failure, rename not called, no final name -- raised=OSError: [Errno 5] Input/output error; dst_exists=False; tmp_exists=True
[PASS] E flush error (EIO on flush) -> failure, rename not called, no final name -- raised=OSError: [Errno 5] Input/output error; dst_exists=False; tmp_exists=True
[PASS] F fsync error (EIO on os.fsync) -> failure, rename not called, no final name -- raised=OSError: [Errno 5] Input/output error; dst_exists=False; tmp_exists=True
------------------------------------------------------------------------
P-2 SUMMARY: 6 assertions, 6 passed, 0 failed
P-2 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 6/6 断言通过。A 真实流程：3328 字节完整落定、`rename` 恰好调用 1 次；B 只读目录（`icacls` 对私有临时目录 deny `*S-1-1-0:(WD,AD)`，真实权限错误）：`PermissionError [Errno 13]`，rename 未调用、dst 不存在；C ENOSPC（mock 写入抛 `OSError(28)`）、D write EIO、E flush EIO、F `os.fsync` EIO：均抛错、rename 未调用、dst 不存在（tmp 可能残留为空/半截，符合预期）。
- **失败时的具体错误和影响（本次未发生）**：若失败路径仍调用 rename 或留下半截正式名 → 可能产生残缺的 `.db_recovery.json`，下次启动 T0 读到损坏/半截标记会误判恢复状态；若 fsync 失败被吞掉 → 写入持久性假设失效（F2/F3 更不可靠）。本次全部未发生。
- **备注**：只读目录用真实 ACL 拒绝（`icacls`，测试后用 `/remove:d` 恢复并删除私有目录）；磁盘满按规格允许的「mock 写入抛 ENOSPC」方式注入。

### P-3  首次创建 os.rename / 状态更新 os.replace 的进程崩溃注入（F1）

- **测试目的**：验证 V12 §3.8.4-A、§3.8.6 的恢复标记写入在**进程崩溃模型 F1** 下的实际磁盘状态：首次创建（`os.rename(tmp, M)`，M 不存在）与状态更新（`os.replace(tmp, M)`，M 已存在）共 10 个崩溃时点：0=创建 tmp 前、1=`f.write()` 返回后（Python 缓冲区未 flush）、2=`flush()` 后 `os.fsync()` 前、3=`os.fsync()` 后 rename/replace 前、4=rename/replace 返回后；每个时点用 2 种杀法（子进程自己 `os._exit(3)` 与父进程 `TerminateProcess`）各 100 次。判定：`M` 只能是「旧完整 / 新完整 / 首次创建前不存在」，**不得出现 partial / invalid**。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p3_atomic_replace_crash.py`

**原始执行输出**（`docs/prechecks/raw/p3_atomic_replace_crash.txt` 全文）：

```text
========================================================================
TEST P-3: atomic replace / first-time rename under process crash (F1)
time_utc   : 2026-12-16T02:44:19Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p3_atomic_replace_crash_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
iterations per (op, stage, mechanism): 100
old sha256=821fcb5997b2b72f new sha256=2e61dfee18765303
NOTE: F1 = process crash only (os._exit / TerminateProcess). F2 OS crash and F3 power loss are NOT tested; do not extrapolate.
------------------------------------------------------------------------
[PASS] op=create  stage=0 mech=exit n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=0 11.2s
[PASS] op=create  stage=0 mech=term n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=0 10.9s
[PASS] op=create  stage=1 mech=exit n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 11.2s
[PASS] op=create  stage=1 mech=term n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 11.5s
[PASS] op=create  stage=2 mech=exit n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 11.3s
[PASS] op=create  stage=2 mech=term n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 11.1s
[PASS] op=create  stage=3 mech=exit n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 16.7s
[PASS] op=create  stage=3 mech=term n=100 abs=100 old=0 new=0 invalid=0 (expect absent) tmp_left=100 16.6s
[PASS] op=create  stage=4 mech=exit n=100 abs=0 old=0 new=100 invalid=0 (expect new) tmp_left=0 17.1s
[PASS] op=create  stage=4 mech=term n=100 abs=0 old=0 new=100 invalid=0 (expect new) tmp_left=0 17.7s
[PASS] op=replace stage=0 mech=exit n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=0 11.3s
[PASS] op=replace stage=0 mech=term n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=0 11.3s
[PASS] op=replace stage=1 mech=exit n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 11.3s
[PASS] op=replace stage=1 mech=term n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 11.0s
[PASS] op=replace stage=2 mech=exit n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 11.2s
[PASS] op=replace stage=2 mech=term n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 11.2s
[PASS] op=replace stage=3 mech=exit n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 17.0s
[PASS] op=replace stage=3 mech=term n=100 abs=0 old=100 new=0 invalid=0 (expect old) tmp_left=100 17.5s
[PASS] op=replace stage=4 mech=exit n=100 abs=0 old=0 new=100 invalid=0 (expect new) tmp_left=0 16.9s
[PASS] op=replace stage=4 mech=term n=100 abs=0 old=0 new=100 invalid=0 (expect new) tmp_left=0 17.1s
------------------------------------------------------------------------
elapsed: 271.2s
P-3 RESULT: PASS (0 failing cells)
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 20 个格子（2 操作 × 5 时点 × 2 杀法），每格 n=100 全部符合预期：create 的 stage 0–3：`absent=100`；stage 4：`new=100`；replace 的 stage 0–3：`old=100`；stage 4：`new=100`；全部 2000 次中 `invalid=0`、无一次不符预期状态；总耗时 271.2s。stage 1–3 崩溃后残留半截 tmp（`tmp_left=100/100`），这是预期且允许的（下次启动按 §3.8.4-F 处理）；stage 4 无 tmp 残留（已改名）。
- **失败时的具体错误和影响（本次未发生）**：按 V12 §3.8.6-F 触发条件 T-a：若进程崩溃注入下 `M` 出现哪怕一次缺失（replace 时）或半截（invalid）→ 单文件标记方案的原子性前提不成立，**必须切换版本化恢复标记方案**（§3.8.6-G），先提交设计调整并等待复审。本次未出现，故不触发切换。
- **备注**：**本测试只证明 F1 进程崩溃模型**（`os._exit` / `TerminateProcess`）：F2 操作系统崩溃与 F3 断电**未测试、未验证**，结果不得外推为系统崩溃或断电保证（V12 §3.8.6-A/D）。另注：Windows 上打开中的文件无法 rename（`PermissionError [WinError 32]`），脚本按真实流程在 `fsync` 后先 `close()` 再 rename/replace。

### P-4  文件身份（卷序列号 + file index）与 SHA-256 / WAL 只读 SHM

- **测试目的**：验证 V12 T4b / T5b / §3.8.4-F 依赖的原语：文件身份（`st_dev` + `st_ino` = 卷序列号 + file index）可读、同目录改名后不变、不同文件不同；能对 1 GiB 文件分块计算 SHA-256 并给出进度；以 `mode=ro` 只读打开 WAL 库时主库 D 与 `-wal` W 的 sha256 不变、`-shm` 会变化。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p4_identity_sha256.py`

**原始执行输出**（`docs/prechecks/raw/p4_identity_sha256.txt` 全文）：

```text
========================================================================
TEST P-4: file identity + SHA-256 + WAL read-only SHM effect
time_utc   : 2026-12-16T02:43:53Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p4_identity_sha256_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
identity A: st_dev=11730791436791347365 (0xA2CC24A8CC2478A5) st_ino=27303072741226016 (0x61000000047620)
identity B (after rename): st_dev=11730791436791347365 st_ino=27303072741226016
identity C (another file): st_dev=11730791436791347365 st_ino=25051272927540769
[PASS] A1 identity readable (st_dev != 0 and st_ino != 0) -- st_dev=0xA2CC24A8CC2478A5 st_ino=0x61000000047620
[PASS] A2 identity unchanged across same-dir rename
[PASS] A3 different file has a different file index -- A.ino=0x61000000047620 C.ino=0x59000000047621
[PASS] B0 free space for 1 GiB temp file (>1.5 GiB) -- free=81396449280 bytes
  progress: 128 MiB  (0.17s)
  progress: 256 MiB  (0.34s)
  progress: 384 MiB  (0.49s)
  progress: 512 MiB  (0.68s)
  progress: 640 MiB  (0.86s)
  progress: 768 MiB  (1.02s)
  progress: 896 MiB  (1.17s)
  progress: 1024 MiB  (1.31s)
[PASS] B1 1 GiB file created -- size=1073741824 write=8.60s
[PASS] B2 SHA-256 over 1 GiB matches expected -- sha256=2c06ade942ee3f17a048dd1064b2fab046a4bb95386d8bb41b68dc6711ac2af3 elapsed=1.31s (782 MiB/s)
[PASS] B3 progress callbacks delivered (>=8) -- callbacks at MiB: [128, 256, 384, 512, 640, 768, 896, 1024]
after crash-like exit: D=(True, True, True) W=4096 S=453232 sizes=32768
read-only open: quick_check=[('ok',)] count=(2000,)
S before (size, mtime_ns)=(32768, 1797389044395748600)  after=(32768, 1797389044551775300)
[PASS] C1 D (main db) unchanged by read-only open -- sha=5c9dec1886cc01f5
[PASS] C2 W (-wal) unchanged by read-only open -- sha=2abe301500811cfa
[PASS] C3 S (-shm) changed (size or mtime_ns) by read-only open -- before=(32768, 1797389044395748600) after=(32768, 1797389044551775300)
------------------------------------------------------------------------
P-4 SUMMARY: 10 assertions, 10 passed, 0 failed
P-4 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 10/10 断言通过。A：st_dev=0xA2CC24A8CC2478A5、st_ino=0x61000000047620，改名后相同，另一文件 st_ino 不同（0x59000000047621）；B：1 GiB 文件写入 8.60s，SHA-256 1.31s（782 MiB/s），哈希与期望一致，8 次进度回调（每 128 MiB）；C：模拟崩溃退出后 D/W/S 都在（D 4096 B、W 453232 B、S 32768 B），只读打开后 `quick_check=ok`、`SELECT count(*)=2000`，D sha256 与 W sha256 不变，S 的 size 不变但 `mtime_ns` 变化（1797389044395748600 → 1797389044551775300）。
- **失败时的具体错误和影响（本次未发生）**：若 A 失败（身份不可读/改名后变化）→ §3.8.4-F 的 `T` 归属判定（身份 == `M.tmp_identity`）无法成立，B1 恢复状态机被阻塞；若 B 失败（哈希太慢/无进度）→ 大文件哈希无进度反馈、界面假死或无法使用；若 C 失败（D 或 W 变化）→「只读打开不改原库」的前提被打破，T4b/T5b 的只读检查假设不成立。本次全部未发生。
- **备注**：1 GiB 临时文件测试后已删除；SQLite 测试库是测试目录内的合成小库。

### P-5  字节锁原语（.birdtrace.lock via msvcrt）

- **测试目的**：验证 V12 §3.2.1 B-3 / §3.8 开机取锁依赖的字节锁原语：持有进程锁定第 0 字节时，第二进程（本脚本父进程）尝试 `msvcrt.locking(fd, LK_NBLCK, 1)` 必须失败；持有进程被 `TerminateProcess` 杀死后锁由操作系统自动释放；空的残留锁文件不影响后续加锁。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p5_byte_lock.py`

**原始执行输出**（`docs/prechecks/raw/p5_byte_lock.txt` 全文）：

```text
========================================================================
TEST P-5: byte-lock primitive (.birdtrace.lock via msvcrt)
time_utc   : 2026-12-16T02:43:48Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p5_byte_lock_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
[PASS] 1 second process fails to lock while holder alive -- holder_started=True second_lock_exception=PermissionError errno=13 winerror=None
[PASS] 2 lock auto-released after holder process is killed -- exception=None
[PASS] 3 residual lock file does not block a new lock -- file_exists=True size=0 exception=None
------------------------------------------------------------------------
P-5 SUMMARY: 3 assertions, 3 passed, 0 failed
P-5 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 3/3 断言通过。1：持有进程已起（sig 出现），父进程第二次加锁抛 `PermissionError errno=13`；2：杀掉持有进程后父进程加锁成功（无异常）；3：锁文件仍在（0 字节），再开句柄加锁成功，说明残留文件不构成互斥。
- **失败时的具体错误和影响（本次未发生）**：若 1 失败（第二进程能同时加锁）→ 跨进程互斥失效，两个实例同时写库/文件有损坏风险；若 2 失败（进程被杀后锁不释放）→ 崩溃后永远无法再启动（假死锁）；若 3 失败（残留文件挡住加锁）→ 恰好是规格禁止的「用文件存在性冒充互斥」的错误实现后果。本次全部未发生。
- **备注**：锁文件是测试目录内的私有文件；不是任何真实图库的锁。

### P-6  卷文件系统类型探测

- **测试目的**：验证 V12 §3.8.6-D2 的依赖：能读取卷的文件系统类型与驱动器类型，对本地磁盘 NTFS 放行；读不到/不存在的卷不抛异常、返回 `filesystem=None` 且 `supported_for_auto_recovery=False`（按不支持处理）。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p6_fs_type_probe.py`

**原始执行输出**（`docs/prechecks/raw/p6_fs_type_probe.txt` 全文）：

```text
========================================================================
TEST P-6: volume filesystem type probe
time_utc   : 2026-12-16T02:43:49Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_b1_precheck_run\p6_fs_type_probe_raw
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
probe(workdir) = {'path': 'D:\\tmp2\\_b1_precheck_run\\p6_fs_type_probe_raw', 'root': 'D:\\', 'drive_type': 3, 'drive_type_name': 'DRIVE_FIXED', 'filesystem': 'NTFS', 'volume_serial': 3424942245, 'supported_for_auto_recovery': True}
[PASS] 1 workdir volume -> NTFS + DRIVE_FIXED + supported -- root=D:\ fs=NTFS type=DRIVE_FIXED supported=True
probe(C:/) = {'path': 'C:\\', 'root': 'C:\\', 'drive_type': 3, 'drive_type_name': 'DRIVE_FIXED', 'filesystem': 'NTFS', 'volume_serial': 1981840752, 'supported_for_auto_recovery': True}
[PASS] 2 volume C:/ -> filesystem=NTFS drive_type=DRIVE_FIXED supported=True
probe(D:/) = {'path': 'D:\\', 'root': 'D:\\', 'drive_type': 3, 'drive_type_name': 'DRIVE_FIXED', 'filesystem': 'NTFS', 'volume_serial': 3424942245, 'supported_for_auto_recovery': True}
[PASS] 2 volume D:/ -> filesystem=NTFS drive_type=DRIVE_FIXED supported=True
probe(Q:/nonexistent_bt_path) = {'path': 'Q:\\nonexistent_bt_path', 'root': 'Q:\\', 'drive_type': 1, 'drive_type_name': 'DRIVE_NO_ROOT_DIR', 'filesystem': None, 'volume_serial': None, 'supported_for_auto_recovery': False}
[PASS] 3 unreadable/nonexistent volume -> no exception, filesystem None, supported=False -- drive_type=DRIVE_NO_ROOT_DIR fs=None supported=False
[PASS] 4 deep path resolves to the same root -- root=D:\ fs=NTFS
NOTE: FAT32 / exFAT / removable / SMB volumes: NOT EXECUTED on this machine (no such volume); not inferred from NTFS.
------------------------------------------------------------------------
P-6 SUMMARY: 5 assertions, 5 passed, 0 failed
P-6 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 5/5 断言通过。workdir（D:）→ NTFS / DRIVE_FIXED / serial 0xCC2478A5 / supported=True；C: → NTFS / DRIVE_FIXED / serial 0x761C0E70 / supported=True；D: 同上；`Q:/nonexistent_bt_path` → DRIVE_NO_ROOT_DIR、filesystem=None、supported=False、无异常；深路径正确解析到 `D:\`。
- **失败时的具体错误和影响（本次未发生）**：若探测失败/抛异常 → 按规格以保守方式视为「不支持」，自动恢复被禁用（不会造成数据损坏，但用户失去自动恢复能力）；若对非 NTFS/网络卷误判为支持 → 自动恢复在不保证元数据原子的文件系统上执行，可能破坏数据。本次全部未发生。
- **备注**：**FAT32 / exFAT / 可移动 / SMB 卷：未执行**（本机无此类卷，未从 NTFS 推断）；网络盘检测（`GetDriveTypeW == DRIVE_REMOTE`）未在真实 SMB 共享上测。

### P-8  5 万张图库备份基线（合成库，独立脚本）

- **测试目的**：按 V12 §3.1 第 8 条为 B1 备份时机提供独立基线（不 import BirdTrace）：用 test13 `app/db.py` 的 SCHEMA + `_migrate` 常见列合成 50,000 张照片的图库，测：① `catalog.db` 大小；② 带未 checkpoint 数据时 `-wal`/`-shm` 大小；③ `Connection.backup` 耗时（冷 3 次 / 热 3 次）；④ 备份文件大小；⑤ 备份 `PRAGMA quick_check` 耗时；⑥ 7 份保留备份稳态占用与峰值（**只计 `keep-*.db`；峰值 = 7 份 `keep-*.db` + 实际临时 `.part`**）；⑦ 启动延迟增量估算（T3 protect + T10 normal）。
- **测试环境**：同 §1（workdir 所在卷：D: NTFS DRIVE_FIXED 0xCC2478A5）。
- **测试脚本**：`tools/precheck/p8_backup_baseline_50k.py`（**第十二轮复审后已修正保留空间统计并重跑；见本节「修正记录」**）

**原始执行输出**（`docs/prechecks/raw/p8_backup_baseline_50k.txt` 全文；**第十二轮复审修正后的重跑输出**）：

```text
========================================================================
TEST P-8: 50,000-photo synthetic library backup baseline
time_utc   : 2026-12-16T02:57:48Z
python     : 3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]
platform   : Windows-11-10.0.26200-SP0
windows    : 10.0 build 26200 (11)
workdir    : D:\tmp2\_pre_p8\p8
volume     : root=D:\ drive_type=DRIVE_FIXED filesystem=NTFS serial=0xCC2478A5
========================================================================
synthetic library: 50000 photos; schema = test13 app/db.py SCHEMA + _migrate columns; sqlite 3.50.4
build synthetic library: 3.7s
  rows photos         50000
  rows exif           50000
  rows records        54546
  rows batches        100
  rows species        250
  rows photo_tags     5000
  journal_mode=wal
after clean close: files=['catalog.db']
1 catalog.db size = 40693760 bytes (38.8 MiB)
2 with uncheckpointed WAL: -wal=2290752 bytes(2.18 MiB) -shm=32768 bytes
3 cold backup #1: 0.821s -> 41975808 bytes
3 cold backup #2: 0.827s -> 41975808 bytes
3 cold backup #3: 0.664s -> 41975808 bytes
3 hot  backup #1: 0.714s -> 41975808 bytes
3 hot  backup #2: 0.723s -> 41975808 bytes
3 hot  backup #3: 0.718s -> 41975808 bytes
4 backup file size = 41975808 bytes (40.0 MiB)
5 backup quick_check: 0.148s result=[('ok',)]
[PASS] 5 backup quick_check == ok -- [('ok',)]
6 retained backups: steady keep-*.db files=7 size=293830656 bytes (280.2 MiB); peak keep + actual .part files=8 size=335806464 bytes (320.2 MiB); measurement files NOT counted: cold-*/hot-* = 6
[PASS] 6a steady retained backups = exactly 7 files, all keep-*.db -- files=['keep-0.db', 'keep-1.db', 'keep-2.db', 'keep-3.db', 'keep-4.db', 'keep-5.db', 'keep-6.db']
[PASS] 6b peak = 7 kept + actual .part = exactly 8 files -- files=['catalog-protect-new.db.part', 'keep-0.db', 'keep-1.db', 'keep-2.db', 'keep-3.db', 'keep-4.db', 'keep-5.db', 'keep-6.db']
[PASS] 6c measurement files (cold-*/hot-*) excluded: steady == 7*bsize, peak == 8*bsize -- measure_files=6 steady=293830656 (7*bsize=293830656) peak=335806464 (8*bsize=335806464)
7 latency: cold backup avg=0.770s, hot avg=0.718s, verify=0.148s; 1x(backup+verify)=0.919s; T3+T10 estimate=1.838s
   -> below 2s line on this synthetic library
[PASS] 1-6 measurements recorded -- db=38.8MiB wal=2.18MiB backup=40.0MiB
NOTE: synthetic 50k library, local NTFS; real-library numbers must be re-measured (P-8 is a baseline, B1 acceptance re-runs it).
------------------------------------------------------------------------
P-8 SUMMARY: 5 assertions, 5 passed, 0 failed
P-8 RESULT: PASS
EXIT_CODE=0
```

- **通过/失败判定**：**PASS** — 5/5 断言通过（含新增 6a/6b/6c），`quick_check` = ok。实测（合成库 + 一个 2000 张待入库批留在未 checkpoint 的 WAL 中）：catalog.db 40,693,760 B（38.8 MiB）；`-wal` 2,290,752 B（2.18 MiB）、`-shm` 32,768 B；冷备 0.821 / 0.827 / 0.664 s（均值 0.770 s），热备 0.714 / 0.723 / 0.718 s（均值 0.718 s）；备份文件 41,975,808 B（40.0 MiB）；备份 quick_check 0.148 s；**保留容量：稳态 7 个 `keep-*.db` = 293,830,656 B（280.2 MiB）；峰值 7 keep + 1 个实际 `.part` = 8 个文件 = 335,806,464 B（320.2 MiB）**；1×(备份+校验)=0.919 s，T3+T10 估算 1.838 s（**低于 2 s 线**，本次按合成库口径）。
- **失败时的具体错误和影响（本次未发生）**：这是基线测量不是正确性门槛；若在真实 5 万张库上备份+验证 > 2 s → 启动必须增加「正在备份数据库…」状态提示；> 10 s → 必须提交实测报告与可选策略给复审与负责人决定，**不得自行取消备份**（§3.1 第 8 条判定线）。若备份在 5 万张库上失败/超时 → B1 备份设计需要调整。
- **备注**：**合成库**（非真实图库）：50,000 photos / 50,000 exif / 54,546 records / 250 species / 5,000 photo_tags / 100 batches；SQLite 3.50.4；schema = test13 SCHEMA + `_migrate` 常见列。**真实图库数字须在 B1 验收时复测**（本项只是基线）。运行方差：本脚本另一次运行中冷备出现 1.425 s 的离群值（当时 T3+T10 估算 2.03 s 刚过 2 s），说明结果接近 2 s 线——B1 实现应按规格准备「正在备份数据库…」提示入口与真实库复测。

**修正记录（第十二轮复审：P-8 保留空间统计计算错误）**

- **复审意见**：P-8 的备份保留空间统计存在计算错误。
- **问题原因（修正前口径，错误）**：旧脚本第 6 步用 `sum(os.path.getsize(...) for f in os.listdir(bakdir))` 对 backups 目录内**全部文件**求和，把 `cold-0.db`～`cold-2.db`、`hot-0.db`～`hot-2.db` 共 6 个**测试测量文件**也算进了「7 份保留备份」。
  - 修正前（错误）：稳态 = 13 个文件（6 测量 + 7 `keep-*.db`）= 545,685,504 B（520.4 MiB）；峰值 = 14 个文件（再加 1 个 `.part`）= 587,661,312 B（560.4 MiB）。
  - 修正后（正确）：稳态**只统计 `keep-*.db`** = 7 个文件 = 293,830,656 B（280.2 MiB）；峰值 = 这 7 个 `keep-*.db` + 1 个实际存在的临时 `catalog-protect-new.db.part` = 8 个文件 = 335,806,464 B（320.2 MiB）；`cold-*.db` / `hot-*.db` 是测量文件，**不计入**保留容量。
- **脚本修正**：`tools/precheck/p8_backup_baseline_50k.py` 第 6 步改为只对 `keep-*.db` 求和（稳态）；峰值对 `keep-*.db` + 实际 `.part` 求和；新增断言 **6a**（稳态恰好 7 个文件且全部是 `keep-*.db`）、**6b**（峰值恰好 8 个文件 = 7 keep + 实际 `.part`）、**6c**（6 个 cold/hot 测量文件未计入，`steady == 7*bsize`、`peak == 8*bsize`）。
- **重跑**：2026-12-16T02:57:48Z 用修正后的脚本重新执行 P-8，原始输出已更新为本节所附的这次运行（`docs/prechecks/raw/p8_backup_baseline_50k.txt`）。
- **未改动**：**P-1～P-6 没有重跑，其结果、断言与原始输出未改动**（与上一版逐字相同）；未修改任何 BirdTrace 业务源码，未执行数据库迁移，未操作真实图库。其余测量项（db/WAL 大小、冷/热备份耗时、备份大小、quick_check、延迟估算）重跑数值与上次同量级（本次：冷备均值 0.770 s、热备均值 0.718 s、verify 0.148 s、T3+T10 估算 1.838 s），结论不变（低于 2 s 线）。

## 4. 与 V12 §3.8.6 的关系（P-3 结论的边界）

- P-3 验证的是 **F1 进程崩溃模型**：子进程在标记写入的 10 个时点被 `os._exit` 或外部 `TerminateProcess` 终止后，磁盘上的 M 只有「完整旧状态 / 完整新状态 / 首次创建前不存在」；2000 次注入中没有一次缺失（replace）或半截（invalid）。
- **这不证明 F2 操作系统崩溃，也不证明 F3 断电持久性。** F2 需要管理员权限的 bugcheck 工具并使机器真实重启，F3 需要硬件断电注入设备——本环境都无法执行，仍按 V12 §3.8.6 标为「未验证」，**不得从本次 F1 结果外推**。
- 按 §3.8.6-F：P-3 通过 → 单文件恢复标记方案的原子性前提成立（进程崩溃模型下），**不触发切换版本化方案**；切换触发条件 T-b（目标环境 `os.replace` 异常）／T-c（实施中无法区分）仍留待 B1 实施期验证；T-d 为可选。

## 5. 未执行 / 未覆盖清单（不得当作已通过）

| 项 | 状态 | 原因 |
|---|---|---|
| P-7 `lastrowid` 恒等 | 未执行 | 属 B3 前置（V12 §九 A 类表），不在本轮「P-1～P-6、P-8」授权范围 |
| P-1 的 FAT32 / exFAT / SMB 分支 | 未执行 | 执行机只有 C:、D: 两个 NTFS 卷（+E: 光驱），没有对应卷；不得用 NTFS 结果推断 |
| P-6 的 FAT32 / exFAT / 可移动 / SMB / ReFS 分支 | 未执行 | 同上；网络盘检测未在真实 SMB 共享上测 |
| F2 操作系统崩溃 / F3 断电 | 未验证 | 本环境无法执行（V12 §3.8.6-A）；以后仍在「未验证」栏 |
| 全部 B 类实施后验收测试（v6–v12 各专项：G/H/I/J/K/L/M/N 等） | 未执行 | 依赖尚未实现的 B1 功能；实现之后再做 |
| 真实图库的 5 万张备份实测 | 未执行 | 本机无真实图库；P-8 是合成库基线，B1 验收时须用真实库复测（§3.1 第 8 条） |
| B1 源码实施 | **未开始** | 等待 ChatGPT 第十二轮复审及进一步授权；本轮没有修改任何业务源码 |

## 6. 本轮提交的文件

- `tools/precheck/_common.py`（环境横幅、卷探测、sha256 等共用工具）
- `tools/precheck/p1_ntfs_no_overwrite.py`
- `tools/precheck/p2_marker_tmp_write.py`
- `tools/precheck/p3_atomic_replace_crash.py`
- `tools/precheck/p4_identity_sha256.py`
- `tools/precheck/p5_byte_lock.py`
- `tools/precheck/p6_fs_type_probe.py`
- `tools/precheck/p8_backup_baseline_50k.py`
- `tools/precheck/README.md`
- `docs/prechecks/B1-precheck-report-2026-12-16.md`（本报告）
- `docs/prechecks/raw/*.txt`（7 份原始执行输出）
- 另：`docs/执行规格-41轮审查整改-2026-12-15.md` 的 V12 对照表一处摘要「M1–M9」→「M1–M10」（不改变测试内容；单独提交 `f2692ad`）

**声明：本轮只做了 A 类前置测试并提交报告与脚本；没有修改业务源码，没有执行数据库迁移，没有操作真实图库数据；没有宣布 B1 完成，也没有跳过任何前置测试；暂停，等待 ChatGPT 第十二轮复审及进一步授权。**
