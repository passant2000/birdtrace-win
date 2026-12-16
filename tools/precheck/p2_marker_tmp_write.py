# -*- coding: utf-8 -*-
"""P-2  Marker temp-file write primitives  (V12 A-class P-2).

Verifies the planned ".db_recovery.json" write primitive in a library-like dir:
  tmp(exclusive create) -> write -> flush -> os.fsync -> close -> os.rename(tmp, dst)

Real behaviour is exercised once; then failure injections must prove that a
failure never leads to a rename and never leaves a half-written final name:
  - read-only directory (real, via icacls deny on a private temp dir)
  - out of disk space (ENOSPC injected on write)
  - write error (EIO injected on write)
  - flush error (EIO injected on flush)
  - fsync error (EIO injected on os.fsync)

Only writes inside its own work directory. No BirdTrace source/library touched.
"""
import errno
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, default_workdir, env_banner  # noqa: E402

DATA = b'{"recovery_id":"p2-test","stage":"planned","seq":1}\n' * 64


class SpyRename:
    def __init__(self, impl):
        self.impl = impl
        self.calls = []

    def __call__(self, src, dst):
        self.calls.append((src, dst))
        return self.impl(src, dst)


class FaultFile:
    """Wraps a real file object and raises at write() or flush()."""

    def __init__(self, inner, fail_at, err):
        self._inner = inner
        self._fail_at = fail_at
        self._err = err

    def write(self, data):
        if self._fail_at == 'write':
            raise self._err
        return self._inner.write(data)

    def flush(self):
        if self._fail_at == 'flush':
            raise self._err
        return self._inner.flush()

    def fileno(self):
        return self._inner.fileno()

    def close(self):
        return self._inner.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def flow(tmp, dst, data, opener=open, fsync=os.fsync, rename=os.rename):
    """The planned marker write: tmp -> write -> flush -> fsync -> close -> rename."""
    f = opener(tmp, 'xb')
    with f:
        f.write(data)
        f.flush()
        fsync(f.fileno())
    rename(tmp, dst)


def main():
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    if workdir:
        os.makedirs(workdir, exist_ok=True)
    else:
        workdir = default_workdir('p2')
    vol = env_banner('P-2', 'marker temp-file write primitives', workdir)
    c = Checker('P-2')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-2 requires NTFS'
              % vol.get('filesystem'))
        print('P-2 RESULT: FAIL (environment)')
        return 2

    tmp = os.path.join(workdir, 'marker.tmp')
    dst = os.path.join(workdir, 'marker.json')

    def cleanup(dst_=dst, tmp_=tmp):
        for p in (dst_, tmp_):
            if os.path.exists(p):
                os.remove(p)

    # ---- A. real behaviour ----
    cleanup()
    spy = SpyRename(os.rename)
    flow(tmp, dst, DATA, rename=spy)
    c.check('A real write/flush/fsync/rename lands complete file',
            os.path.exists(dst) and not os.path.exists(tmp)
            and open(dst, 'rb').read() == DATA and len(spy.calls) == 1,
            'dst_bytes=%d rename_calls=%d' % (os.path.getsize(dst) if os.path.exists(dst) else -1, len(spy.calls)))
    cleanup()

    # ---- B. read-only directory (real ACL deny on a private dir) ----
    ro = os.path.join(workdir, 'ro_dir')
    if os.path.exists(ro):
        subprocess.run(['icacls', ro, '/remove:d', '*S-1-1-0'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(ro, ignore_errors=True)
    os.makedirs(ro)
    r = subprocess.run(['icacls', ro, '/deny', '*S-1-1-0:(WD,AD)'],
                       capture_output=True)
    ok_b = False
    detail_b = ''
    try:
        if r.returncode != 0:
            detail_b = 'icacls setup failed rc=%d' % r.returncode
        else:
            rt = os.path.join(ro, 'marker.tmp')
            rd = os.path.join(ro, 'marker.json')
            spy = SpyRename(os.rename)
            try:
                flow(rt, rd, DATA, rename=spy)
                detail_b = 'no exception (unexpected)'
            except OSError as e:
                ok_b = (len(spy.calls) == 0 and not os.path.exists(rd))
                detail_b = '%s: %s' % (type(e).__name__, e)
    finally:
        subprocess.run(['icacls', ro, '/remove:d', '*S-1-1-0'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(ro, ignore_errors=True)
    c.check('B read-only directory -> PermissionError, rename not called, dst absent',
            ok_b, detail_b)

    # ---- C-F. injected failures via the same flow (no rename, no partial dst) ----
    real_open = open

    def faulty_opener(fail_at, err):
        def _opener(path, mode, *a, **k):
            return FaultFile(real_open(path, mode, *a, **k), fail_at, err)
        return _opener

    scenarios = [
        ('C disk full (ENOSPC on write)',
         lambda: dict(opener=faulty_opener('write', OSError(errno.ENOSPC, 'No space left on device')))),
        ('D write error (EIO on write)',
         lambda: dict(opener=faulty_opener('write', OSError(errno.EIO, 'Input/output error')))),
        ('E flush error (EIO on flush)',
         lambda: dict(opener=faulty_opener('flush', OSError(errno.EIO, 'Input/output error')))),
        ('F fsync error (EIO on os.fsync)',
         lambda: dict(fsync=lambda fd: (_ for _ in ()).throw(OSError(errno.EIO, 'Input/output error')))),
    ]
    for name, mk in scenarios:
        cleanup()
        spy = SpyRename(os.rename)
        raised = None
        try:
            flow(tmp, dst, DATA, rename=spy, **mk())
        except OSError as e:
            raised = e
        ok = (raised is not None and len(spy.calls) == 0 and not os.path.exists(dst))
        c.check('%s -> failure, rename not called, no final name' % name, ok,
                'raised=%s; dst_exists=%s; tmp_exists=%s'
                % (('%s: %s' % (type(raised).__name__, raised)) if raised else None,
                   os.path.exists(dst), os.path.exists(tmp)))
        cleanup()

    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
