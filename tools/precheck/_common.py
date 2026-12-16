# -*- coding: utf-8 -*-
"""Shared helpers for B1 pre-implementation tests (tools/precheck).

These scripts only exercise operating-system / SQLite primitives in their own
temporary working directory. They do not import or modify BirdTrace business
source, do not open any real library, and do not run migrations.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import sys
import time

DRIVE_TYPE_NAMES = {
    0: 'DRIVE_UNKNOWN',
    1: 'DRIVE_NO_ROOT_DIR',
    2: 'DRIVE_REMOVABLE',
    3: 'DRIVE_FIXED',
    4: 'DRIVE_REMOTE',
    5: 'DRIVE_CDROM',
    6: 'DRIVE_RAMDISK',
}


def volume_info(path):
    """Probe the volume that hosts *path* with Win32 APIs (read-only)."""
    k = ctypes.windll.kernel32
    p = os.path.abspath(path)
    drive, _ = os.path.splitdrive(p)
    root = (drive + '\\') if drive else None
    info = {
        'path': p,
        'root': root,
        'drive_type': None,
        'drive_type_name': None,
        'filesystem': None,
        'volume_serial': None,
        'supported_for_auto_recovery': False,
    }
    if not root:
        return info
    dt = k.GetDriveTypeW(root)
    info['drive_type'] = dt
    info['drive_type_name'] = DRIVE_TYPE_NAMES.get(dt, 'DRIVE_OTHER')
    if dt in (0, 1):
        return info
    fs = ctypes.create_unicode_buffer(64)
    serial = ctypes.c_uint32(0)
    ok = k.GetVolumeInformationW(
        ctypes.c_wchar_p(root), None, 0, ctypes.byref(serial), None, None, fs, 64)
    if ok:
        info['filesystem'] = fs.value
        info['volume_serial'] = int(serial.value)
    info['supported_for_auto_recovery'] = (
        dt == 3 and (info['filesystem'] or '').upper() == 'NTFS')
    return info


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def env_banner(test_id, name, workdir):
    """Print the environment block every pre-test must record."""
    v = volume_info(workdir)
    wv = sys.getwindowsversion()
    lines = [
        '=' * 72,
        'TEST %s: %s' % (test_id, name),
        'time_utc   : %s' % time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'python     : %s' % sys.version.replace('\n', ' '),
        'platform   : %s' % platform.platform(),
        'windows    : %d.%d build %d (%s)' % (
            wv.major, wv.minor, wv.build, platform.win32_ver()[0] or ''),
        'workdir    : %s' % v['path'],
        'volume     : root=%s drive_type=%s filesystem=%s serial=0x%08X' % (
            v['root'], v['drive_type_name'], v['filesystem'],
            v['volume_serial'] or 0),
        '=' * 72,
    ]
    print('\n'.join(lines))
    return v


class Checker:
    """Collects PASS/FAIL assertions and prints each line as it is evaluated."""

    def __init__(self, test_id):
        self.test_id = test_id
        self.items = []

    def check(self, name, cond, detail=''):
        ok = bool(cond)
        self.items.append((name, ok, detail))
        print('[%s] %s%s' % ('PASS' if ok else 'FAIL', name,
                             (' -- ' + detail) if detail else ''))
        return ok

    def finish(self):
        bad = [i for i in self.items if not i[1]]
        print('-' * 72)
        print('%s SUMMARY: %d assertions, %d passed, %d failed'
              % (self.test_id, len(self.items), len(self.items) - len(bad), len(bad)))
        for name, ok, detail in bad:
            print('  FAILED: %s %s' % (name, detail))
        print('%s RESULT: %s' % (self.test_id, 'PASS' if not bad else 'FAIL'))
        return 0 if not bad else 1


def default_workdir(name):
    import tempfile
    base = os.environ.get('BT_PRECHECK_WORKDIR') or tempfile.gettempdir()
    wd = os.path.join(base, 'bt_precheck_' + name)
    os.makedirs(wd, exist_ok=True)
    return wd
