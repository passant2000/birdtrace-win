# -*- coding: utf-8 -*-
"""P-5  Byte-lock primitive (.birdtrace.lock)  (V12 A-class P-5).

Verifies the msvcrt 1-byte lock primitive the startup lock depends on:
  1. a second process trying to lock the same byte fails
  2. if the holder process is killed, the OS releases the lock (next lock succeeds)
  3. a leftover empty lock file does not prevent locking

The lock file is a private file inside the work directory (not a real library).
"""
import ctypes
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, default_workdir, env_banner  # noqa: E402

PROCESS_TERMINATE = 0x0001


def holder_child(lock_path, sig_path):
    import msvcrt
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    os.lseek(fd, 0, 0)
    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    with open(sig_path, 'wb') as s:
        s.write(b'held')
    while True:
        time.sleep(0.1)


def try_lock(fd):
    import msvcrt
    os.lseek(fd, 0, 0)
    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)


def unlock(fd):
    import msvcrt
    os.lseek(fd, 0, 0)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == '--holder':
        holder_child(sys.argv[2], sys.argv[3])
        return 0
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    if workdir:
        os.makedirs(workdir, exist_ok=True)
    else:
        workdir = default_workdir('p5')
    vol = env_banner('P-5', 'byte-lock primitive (.birdtrace.lock via msvcrt)', workdir)
    c = Checker('P-5')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-5 requires NTFS'
              % vol.get('filesystem'))
        print('P-5 RESULT: FAIL (environment)')
        return 2

    lock = os.path.join(workdir, '.birdtrace.lock')
    sig = os.path.join(workdir, 'holder.sig')
    for p in (lock, sig):
        if os.path.exists(p):
            os.remove(p)

    # 1. second process fails while holder is alive
    proc = subprocess.Popen([sys.executable, os.path.abspath(__file__),
                             '--holder', lock, sig])
    deadline = time.perf_counter() + 15
    while not os.path.exists(sig) and time.perf_counter() < deadline:
        time.sleep(0.005)
    held = os.path.exists(sig)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR)
    exc = None
    try:
        try_lock(fd)
    except OSError as e:
        exc = e
    c.check('1 second process fails to lock while holder alive',
            held and exc is not None,
            'holder_started=%s second_lock_exception=%s'
            % (held, ('%s errno=%s winerror=%s' % (type(exc).__name__, getattr(exc, 'errno', None),
                                                  getattr(exc, 'winerror', None))) if exc else None))
    os.close(fd)

    # 2. kill holder -> OS releases the lock automatically
    k = ctypes.windll.kernel32
    h = k.OpenProcess(PROCESS_TERMINATE, False, proc.pid)
    if h:
        k.TerminateProcess(h, 1)
        k.CloseHandle(h)
    proc.wait()
    time.sleep(0.2)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR)
    ok2 = True
    err2 = None
    try:
        try_lock(fd)
    except OSError as e:
        ok2 = False
        err2 = e
    c.check('2 lock auto-released after holder process is killed',
            ok2, 'exception=%s' % (err2 if err2 else None))
    # release before next test
    try:
        unlock(fd)
    except OSError:
        pass
    os.close(fd)
    if os.path.exists(sig):
        os.remove(sig)

    # 3. residual lock file (exists, unlocked) does not block a new lock
    exists = os.path.exists(lock)
    size = os.path.getsize(lock) if exists else -1
    fd = os.open(lock, os.O_CREAT | os.O_RDWR)
    ok3 = True
    err3 = None
    try:
        try_lock(fd)
    except OSError as e:
        ok3 = False
        err3 = e
    c.check('3 residual lock file does not block a new lock',
            exists and ok3, 'file_exists=%s size=%d exception=%s' % (exists, size, err3))
    try:
        unlock(fd)
    except OSError:
        pass
    os.close(fd)

    for p in (lock,):
        if os.path.exists(p):
            os.remove(p)
    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
