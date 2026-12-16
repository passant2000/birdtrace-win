# -*- coding: utf-8 -*-
"""P-6  Volume filesystem type probe  (V12 A-class P-6).

Verifies that the volume filesystem type can be read (Win32 API) and that the
"cannot read -> treat as unsupported" rule can be applied without crashing:
  - real path on the work volume -> NTFS + DRIVE_FIXED + supported=True
  - C:/ and D:/ volumes
  - nonexistent drive root -> DRIVE_NO_ROOT_DIR/DRIVE_UNKNOWN, filesystem None,
    supported=False (no exception)
  - relative/deep paths resolve to their drive root

Not executed on this machine: FAT32 / exFAT / removable / SMB volumes
(no such volume is available); NTFS-only result must not be extrapolated.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, env_banner, volume_info  # noqa: E402


def main():
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    if not workdir:
        workdir = os.getcwd()
    env_banner('P-6', 'volume filesystem type probe', workdir)
    c = Checker('P-6')

    info_wd = volume_info(workdir)
    print('probe(workdir) =', info_wd)
    c.check('1 workdir volume -> NTFS + DRIVE_FIXED + supported',
            info_wd['filesystem'] == 'NTFS' and info_wd['drive_type'] == 3
            and info_wd['supported_for_auto_recovery'] is True,
            'root=%s fs=%s type=%s supported=%s'
            % (info_wd['root'], info_wd['filesystem'], info_wd['drive_type_name'],
               info_wd['supported_for_auto_recovery']))

    for root in ('C:/', 'D:/'):
        info = volume_info(root)
        print('probe(%s) = %s' % (root, info))
        c.check('2 volume %s -> filesystem=%s drive_type=%s supported=%s'
                % (root, info['filesystem'], info['drive_type_name'],
                   info['supported_for_auto_recovery']),
                info['filesystem'] is not None and info['drive_type'] is not None)

    # nonexistent drive root: must NOT raise and must be unsupported
    bad = 'Q:/nonexistent_bt_path'
    try:
        info_bad = volume_info(bad)
        no_exc = True
    except Exception as e:  # pragma: no cover
        info_bad = {}
        no_exc = False
        print('EXCEPTION probing %s: %s: %s' % (bad, type(e).__name__, e))
    print('probe(%s) = %s' % (bad, info_bad))
    c.check('3 unreadable/nonexistent volume -> no exception, filesystem None, supported=False',
            no_exc and info_bad.get('filesystem') is None
            and info_bad.get('supported_for_auto_recovery') is False,
            'drive_type=%s fs=%s supported=%s'
            % (info_bad.get('drive_type_name'), info_bad.get('filesystem'),
               info_bad.get('supported_for_auto_recovery')))

    deep = os.path.join(workdir, 'a', 'b', 'c')
    info_deep = volume_info(deep)
    c.check('4 deep path resolves to the same root',
            info_deep['root'] == info_wd['root']
            and info_deep['filesystem'] == info_wd['filesystem'],
            'root=%s fs=%s' % (info_deep['root'], info_deep['filesystem']))

    print('NOTE: FAT32 / exFAT / removable / SMB volumes: NOT EXECUTED on this machine '
          '(no such volume); not inferred from NTFS.')
    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
