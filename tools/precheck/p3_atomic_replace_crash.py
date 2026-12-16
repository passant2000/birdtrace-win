# -*- coding: utf-8 -*-
"""P-3  Atomic replace / first-time rename under process crash  (V12 A-class P-3).

Fault model: F1 = process crash ONLY (self os._exit and external TerminateProcess).
NOT tested here: F2 OS crash, F3 power loss. F1 results must NOT be extrapolated
to F2/F3 (V12 §3.8.6).

Operations verified on NTFS:
  * create  : first creation of the recovery marker M via os.rename(tmp, M)
              (fail-if-exists semantics: M must not exist)
  * replace : state update of an existing M via os.replace(tmp, M)

Crash stages (each >= N iterations, N default 100):
  0  before tmp is created
  1  after f.write(new) returned, Python buffer NOT flushed
  2  after flush(), before os.fsync()
  3  after os.fsync(), before rename/replace
  4  after rename/replace returned

Expected on-disk M after the crash:
  create  : stages 0-3 -> absent ; stage 4 -> new (complete)
  replace : stages 0-3 -> old    ; stage 4 -> new (complete)
Any other content ("invalid": partial / truncated / garbage) is a FAIL.

Only writes inside its own work directory. No BirdTrace source/library touched.
"""
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import time

PAD = 'x' * 240
OLD = (json.dumps({'recovery_id': '11111111-2222-3333-4444-555555555555',
                   'stage': 'planned', 'seq': 1, 'note': 'old-complete-state',
                   'pad': PAD}, sort_keys=True) + '\n').encode('utf-8')
NEW = (json.dumps({'recovery_id': '11111111-2222-3333-4444-555555555555',
                   'stage': 'archiving_db', 'seq': 2, 'note': 'new-complete-state',
                   'pad': PAD}, sort_keys=True) + '\n').encode('utf-8')

PROCESS_TERMINATE = 0x0001


def paths(wd):
    return (os.path.join(wd, 'M.json'), os.path.join(wd, 'M.tmp'),
            os.path.join(wd, 'sig'))


def child(op, stage, mech, wd):
    """Child process: perform the marker write and crash/stop at *stage*."""
    m, tmp, sig = paths(wd)

    def stop():
        if mech == 'exit':
            os._exit(3)
        with open(sig, 'wb') as s:
            s.write(b'1')
        while True:
            time.sleep(0.05)

    if stage == 0:
        stop()
    f = open(tmp, 'xb')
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
    if stage == 4:
        if op == 'create':
            os.rename(tmp, m)
        else:
            os.replace(tmp, m)
        stop()
    stop()  # unreachable for 1-3 (stop() does not return); safety net


def classify(m_path):
    if not os.path.exists(m_path):
        return 'absent'
    try:
        b = open(m_path, 'rb').read()
    except OSError:
        return 'invalid'
    if b == OLD:
        return 'old'
    if b == NEW:
        return 'new'
    return 'invalid'


def kill_proc(proc):
    """TerminateProcess on a live child (returns True if handle opened)."""
    k = ctypes.windll.kernel32
    h = k.OpenProcess(PROCESS_TERMINATE, False, proc.pid)
    if not h:
        return False
    try:
        k.TerminateProcess(h, 1)
    finally:
        k.CloseHandle(h)
    return True


def remove_quiet(p):
    try:
        if os.path.exists(p):
            os.remove(p)
    except OSError:
        pass


def main():
    if len(sys.argv) >= 6 and sys.argv[1] == '--child':
        child(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
        return 0

    workdir = None
    n_iter = 100
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == '--workdir' and i + 1 < len(args):
            workdir = args[i + 1]
        if a == '--iterations' and i + 1 < len(args):
            n_iter = int(args[i + 1])
    if not workdir:
        workdir = os.path.join(os.environ.get('BT_PRECHECK_WORKDIR') or os.getcwd(),
                               'bt_precheck_p3')
    os.makedirs(workdir, exist_ok=True)

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from _common import env_banner  # noqa: E402
    vol = env_banner('P-3', 'atomic replace / first-time rename under process crash (F1)', workdir)
    print('iterations per (op, stage, mechanism): %d' % n_iter)
    print('old sha256=%s new sha256=%s'
          % (hashlib.sha256(OLD).hexdigest()[:16], hashlib.sha256(NEW).hexdigest()[:16]))
    print('NOTE: F1 = process crash only (os._exit / TerminateProcess). '
          'F2 OS crash and F3 power loss are NOT tested; do not extrapolate.')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-3 requires NTFS'
              % vol.get('filesystem'))
        print('P-3 RESULT: FAIL (environment)')
        return 2

    m, tmp, sig = paths(workdir)
    script = os.path.abspath(__file__)
    failures = []
    t_start = time.perf_counter()
    print('-' * 72)
    for op in ('create', 'replace'):
        for stage in range(5):
            exp = 'absent' if (op == 'create' and stage < 4) else (
                'new' if stage == 4 else 'old')
            for mech in ('exit', 'term'):
                counts = {'absent': 0, 'old': 0, 'new': 0, 'invalid': 0}
                bad = 0
                tmp_left = 0
                t0 = time.perf_counter()
                for i in range(n_iter):
                    remove_quiet(m)
                    remove_quiet(tmp)
                    remove_quiet(sig)
                    if op == 'replace':
                        with open(m, 'wb') as f:
                            f.write(OLD)
                    proc = subprocess.Popen(
                        [sys.executable, script, '--child', op, str(stage), mech, workdir],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if mech == 'exit':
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
                        if not kill_proc(proc):
                            # child may have already exited; that's a problem for term mode
                            if proc.poll() is None:
                                proc.kill()
                        proc.wait()
                        if not saw:
                            bad += 1
                    st = classify(m)
                    counts[st] += 1
                    if st != exp:
                        bad += 1
                        if bad <= 3:
                            sz = os.path.getsize(m) if os.path.exists(m) else -1
                            print('  !! unexpected: op=%s stage=%d mech=%s iter=%d state=%s size=%d'
                                  % (op, stage, mech, i, st, sz))
                    if os.path.exists(tmp):
                        tmp_left += 1
                dt = time.perf_counter() - t0
                ok = (counts[exp] == n_iter and counts['invalid'] == 0 and bad == 0)
                print('[%s] op=%-7s stage=%d mech=%-4s n=%d abs=%d old=%d new=%d invalid=%d '
                      '(expect %s) tmp_left=%d %.1fs'
                      % ('PASS' if ok else 'FAIL', op, stage, mech, n_iter,
                         counts['absent'], counts['old'], counts['new'],
                         counts['invalid'], exp, tmp_left, dt))
                if not ok:
                    failures.append((op, stage, mech, dict(counts), exp, bad))

    remove_quiet(m); remove_quiet(tmp); remove_quiet(sig)
    print('-' * 72)
    print('elapsed: %.1fs' % (time.perf_counter() - t_start))
    print('P-3 RESULT: %s (%d failing cells)'
          % ('PASS' if not failures else 'FAIL', len(failures)))
    return 0 if not failures else 1


if __name__ == '__main__':
    sys.exit(main())
