# -*- coding: utf-8 -*-
"""P-1  NTFS no-overwrite landing test  (V12 §3.1 item 9, A-class P-1).

Verifies the landing primitive `os.rename(tmp, dst)` on NTFS:
  1. target exists  -> rename MUST fail (FileExistsError / OSError)
  2. original target bytes unchanged after the failed rename
  3. tmp still exists with unchanged content
  4. target absent  -> rename succeeds; dst == tmp content; tmp gone
  5. interruption mid-write of tmp leaves NO incomplete final target
     (dst absent, or complete if it had been landed)

Only writes inside its own work directory. Read-only pre-test: no BirdTrace
source, library or database is touched.
"""
import hashlib
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, default_workdir, env_banner, sha256_file  # noqa: E402

PAYLOAD_A = (b'A' * 65536) + b'END-A'
PAYLOAD_B = (b'B' * 65536) + b'END-B'


def child_interrupt(tmp, dst, half_bytes):
    """Write half of tmp, flush it, then terminate abruptly (os._exit)."""
    with open(tmp, 'wb') as f:
        f.write(b'Z' * half_bytes)
        f.flush()
        f.write(b'Y' * 1024)   # left in the Python buffer, never flushed
        os._exit(9)


def main():
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    # child mode: --child-interrupt <tmp> <dst> <half_bytes>
    if len(sys.argv) >= 5 and sys.argv[1] == '--child-interrupt':
        child_interrupt(sys.argv[2], sys.argv[3], int(sys.argv[4]))
        return 0

    if workdir:
        os.makedirs(workdir, exist_ok=True)
    else:
        workdir = default_workdir('p1')
    vol = env_banner('P-1', 'NTFS no-overwrite landing (os.rename)', workdir)
    c = Checker('P-1')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-1 requires NTFS'
              % vol.get('filesystem'))
        print('P-1 RESULT: FAIL (environment)')
        return 2

    tmp = os.path.join(workdir, 'landing.tmp')
    dst = os.path.join(workdir, 'landing.dst')

    def cleanup():
        for p in (tmp, dst, dst + '.tmp'):
            if os.path.exists(p):
                os.remove(p)

    iterations = 20
    # ---- 1-3: target exists -> rename must fail, nothing changes ----
    ok1 = ok2 = ok3 = True
    exc_seen = ''
    for i in range(iterations):
        cleanup()
        with open(tmp, 'wb') as f:
            f.write(PAYLOAD_A)
        with open(dst, 'wb') as f:
            f.write(PAYLOAD_B)
        try:
            os.rename(tmp, dst)
            ok1 = False
            exc_seen = 'NO EXCEPTION (rename succeeded; target overwritten?)'
            break
        except FileExistsError as e:
            exc_seen = '%s: %s' % (type(e).__name__, e)
        except OSError as e:
            exc_seen = '%s: %s' % (type(e).__name__, e)
        if open(dst, 'rb').read() != PAYLOAD_B:
            ok2 = False
        if not os.path.exists(tmp) or open(tmp, 'rb').read() != PAYLOAD_A:
            ok3 = False
    c.check('1 target-exists -> os.rename fails (%d iters)' % iterations, ok1,
            'last exception: %s' % exc_seen)
    c.check('2 original target bytes unchanged after failed rename', ok2)
    c.check('3 tmp still exists with unchanged content after failed rename', ok3)

    # ---- 4: target absent -> rename succeeds ----
    cleanup()
    with open(tmp, 'wb') as f:
        f.write(PAYLOAD_A)
    try:
        os.rename(tmp, dst)
        ok4 = (os.path.exists(dst) and not os.path.exists(tmp)
               and open(dst, 'rb').read() == PAYLOAD_A)
        detail4 = 'dst sha256=%s' % hashlib.sha256(PAYLOAD_A).hexdigest()[:16]
    except Exception as e:  # pragma: no cover
        ok4 = False
        detail4 = '%s: %s' % (type(e).__name__, e)
    c.check('4 target-absent -> rename succeeds, dst==A, tmp gone', ok4, detail4)

    # ---- 5: interruption mid-write never leaves an incomplete dst ----
    full = 4 * 1024 * 1024
    itmp = os.path.join(workdir, 'interrupt.tmp')
    idst = os.path.join(workdir, 'interrupt.dst')
    ok5 = True
    landed = 0
    absent = 0
    partial_dst = 0
    for i in range(iterations):
        for p in (itmp, idst):
            if os.path.exists(p):
                os.remove(p)
        r = subprocess.run([sys.executable, os.path.abspath(__file__),
                            '--child-interrupt', itmp, idst, str(full // 2)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode != 9:
            ok5 = False
        if not os.path.exists(idst):
            absent += 1
        else:
            landed += 1
            if os.path.getsize(idst) != full:
                partial_dst += 1
                ok5 = False
    c.check('5 interruption mid-write: no incomplete dst (%d iters)' % iterations,
            ok5 and partial_dst == 0,
            'dst absent=%d, dst present(full)=%d, partial_dst=%d'
            % (absent, landed, partial_dst))
    tmp_left = os.path.getsize(itmp) if os.path.exists(itmp) else -1
    print('info: after final interruption tmp exists=%s size=%d (partial tmp allowed)'
          % (os.path.exists(itmp), tmp_left))

    # ---- other filesystems: FAT32 / exFAT / SMB are NOT inferred ----
    print('NOTE: FAT32 / exFAT / SMB variants: NOT EXECUTED on this machine '
          '(no such volume available); NTFS result must not be extrapolated.')
    cleanup()
    for p in (itmp, idst):
        if os.path.exists(p):
            os.remove(p)
    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
