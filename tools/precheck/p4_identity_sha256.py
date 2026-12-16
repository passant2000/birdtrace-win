# -*- coding: utf-8 -*-
"""P-4  File identity and SHA-256 primitives  (V12 A-class P-4).

Checks the primitives T4b / T5b depend on:
  A. file identity = volume serial + file index (st_dev / st_ino on Windows):
     readable, stable across an in-directory rename, distinct for another file
  B. SHA-256 over a 1 GiB file, chunked, with progress callbacks; result matches
  C. opening a WAL database read-only (mode=ro) changes the -shm file while
     the main DB (D) and the WAL (W) stay byte-identical

Only writes inside its own work directory (1 GiB temp file is deleted at end).
No BirdTrace source/library touched.
"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, default_workdir, env_banner, sha256_file  # noqa: E402

GIB = 1024 * 1024 * 1024


def main():
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    if workdir:
        os.makedirs(workdir, exist_ok=True)
    else:
        workdir = default_workdir('p4')
    vol = env_banner('P-4', 'file identity + SHA-256 + WAL read-only SHM effect', workdir)
    c = Checker('P-4')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-4 requires NTFS'
              % vol.get('filesystem'))
        print('P-4 RESULT: FAIL (environment)')
        return 2

    # ================= A. file identity =================
    a_path = os.path.join(workdir, 'identity_a.bin')
    b_path = os.path.join(workdir, 'identity_b.bin')
    c_path = os.path.join(workdir, 'identity_c.bin')
    for p in (a_path, b_path, c_path):
        if os.path.exists(p):
            os.remove(p)
    with open(a_path, 'wb') as f:
        f.write(b'identity-sample')
    st1 = os.stat(a_path)
    id1 = (st1.st_dev, st1.st_ino)
    os.rename(a_path, b_path)
    st2 = os.stat(b_path)
    id2 = (st2.st_dev, st2.st_ino)
    with open(c_path, 'wb') as f:
        f.write(b'identity-sample-2')
    st3 = os.stat(c_path)
    id3 = (st3.st_dev, st3.st_ino)
    print('identity A: st_dev=%d (0x%X) st_ino=%d (0x%X)'
          % (id1[0], id1[0] & 0xFFFFFFFFFFFFFFFF, id1[1], id1[1]))
    print('identity B (after rename): st_dev=%d st_ino=%d' % (id2[0], id2[1]))
    print('identity C (another file): st_dev=%d st_ino=%d' % (id3[0], id3[1]))
    c.check('A1 identity readable (st_dev != 0 and st_ino != 0)',
            id1[0] != 0 and id1[1] != 0,
            'st_dev=0x%X st_ino=0x%X' % (id1[0] & 0xFFFFFFFFFFFFFFFF, id1[1]))
    c.check('A2 identity unchanged across same-dir rename', id1 == id2)
    c.check('A3 different file has a different file index', id1[1] != id3[1],
            'A.ino=0x%X C.ino=0x%X' % (id1[1], id3[1]))
    for p in (b_path, c_path):
        if os.path.exists(p):
            os.remove(p)

    # ================= B. SHA-256 over 1 GiB with progress =================
    free = shutil.disk_usage(workdir).free
    big = os.path.join(workdir, 'p4_1gib.bin')
    if os.path.exists(big):
        os.remove(big)
    ok_space = free > int(1.5 * GIB)
    c.check('B0 free space for 1 GiB temp file (>1.5 GiB)', ok_space,
            'free=%d bytes' % free)
    if ok_space:
        block = (bytes(range(256)) * 4096)  # 1 MiB deterministic block
        t0 = time.perf_counter()
        with open(big, 'wb') as f:
            for _ in range(1024):          # 1024 MiB = 1 GiB
                f.write(block)
            f.flush()
            os.fsync(f.fileno())
        write_s = time.perf_counter() - t0
        size = os.path.getsize(big)
        progress = []
        h = hashlib.sha256()
        t0 = time.perf_counter()
        with open(big, 'rb') as f:
            n = 0
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
                n += len(chunk)
                if n % (128 * 1024 * 1024) == 0:
                    progress.append(n // (1024 * 1024))
                    print('  progress: %d MiB  (%.2fs)' % (n // (1024 * 1024),
                                                           time.perf_counter() - t0))
        hash_s = time.perf_counter() - t0
        got = h.hexdigest()
        exp = hashlib.sha256()
        for _ in range(1024):
            exp.update(block)
        exp_hex = exp.hexdigest()
        c.check('B1 1 GiB file created', size == GIB, 'size=%d write=%.2fs' % (size, write_s))
        c.check('B2 SHA-256 over 1 GiB matches expected', got == exp_hex,
                'sha256=%s elapsed=%.2fs (%.0f MiB/s)'
                % (got, hash_s, 1024.0 / hash_s if hash_s > 0 else 0))
        c.check('B3 progress callbacks delivered (>=8)', len(progress) >= 8,
                'callbacks at MiB: %s' % progress)
        os.remove(big)
    else:
        print('B1-B3 skipped: not enough disk space')

    # ================= C. WAL read-only open: SHM changes, D/W unchanged =====
    sqldir = os.path.join(workdir, 'sqltest')
    if os.path.exists(sqldir):
        shutil.rmtree(sqldir, ignore_errors=True)
    os.makedirs(sqldir)
    lib = os.path.join(sqldir, 'lib.db')
    maker = (
        "import os, sqlite3, sys\n"
        "db = sys.argv[1]\n"
        "c = sqlite3.connect(db)\n"
        "c.execute('PRAGMA journal_mode=WAL')\n"
        "c.execute('PRAGMA wal_autocheckpoint=0')\n"
        "c.execute('CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)')\n"
        "c.executemany('INSERT INTO t(v) VALUES(?)', [('x' * 200,) for _ in range(2000)])\n"
        "c.commit()\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, '-c', maker, lib], check=True)
    D = lib
    W = lib + '-wal'
    S = lib + '-shm'
    exist_before = (os.path.exists(D), os.path.exists(W), os.path.exists(S))
    print('after crash-like exit: D=%s W=%s S=%s sizes=%s'
          % (exist_before, os.path.getsize(D),
             os.path.getsize(W) if os.path.exists(W) else -1,
             os.path.getsize(S) if os.path.exists(S) else -1))
    d_sha0 = sha256_file(D)
    w_sha0 = sha256_file(W) if os.path.exists(W) else None
    s_stat0 = (os.stat(S).st_size, os.stat(S).st_mtime_ns) if os.path.exists(S) else None
    uri = 'file:' + lib.replace('\\', '/') + '?mode=ro'
    ro = sqlite3.connect(uri, uri=True)
    qc = ro.execute('PRAGMA quick_check').fetchall()
    cnt = ro.execute('SELECT count(*) FROM t').fetchone()
    ro.close()
    print('read-only open: quick_check=%s count=%s' % (qc, cnt))
    d_sha1 = sha256_file(D)
    w_sha1 = sha256_file(W) if os.path.exists(W) else None
    s_stat1 = (os.stat(S).st_size, os.stat(S).st_mtime_ns) if os.path.exists(S) else None
    print('S before (size, mtime_ns)=%s  after=%s' % (s_stat0, s_stat1))
    c.check('C1 D (main db) unchanged by read-only open', d_sha0 == d_sha1,
            'sha=%s' % d_sha0[:16])
    c.check('C2 W (-wal) unchanged by read-only open', w_sha0 == w_sha1,
            'sha=%s' % (w_sha0 or '')[:16])
    c.check('C3 S (-shm) changed (size or mtime_ns) by read-only open',
            s_stat0 is not None and s_stat1 is not None and s_stat0 != s_stat1,
            'before=%s after=%s' % (s_stat0, s_stat1))
    shutil.rmtree(sqldir, ignore_errors=True)
    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
