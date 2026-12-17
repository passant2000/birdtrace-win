# -*- coding: utf-8 -*-
"""文件系统路径安全辅助（P0-01 / P1-08 等共用）。

只做本机路径规范化、同路径判断、reparse point 识别与不重叠判定；
不做破坏性操作。所有路径比较在 Windows 上按大小写不敏感处理，并先经
realpath 展开符号链接/junction/8.3 短名别名。
"""
from __future__ import annotations

import os
from pathlib import Path

_SCHEME_PREFIXES = ("\\\\?\\", "\\\\.\\")


def _strip_win_prefix(text: str) -> str:
    if os.name == "nt":
        if text.startswith("\\\\?\\UNC\\"):
            return "\\\\" + text[8:]
        for pref in _SCHEME_PREFIXES:
            if text.startswith(pref):
                return text[len(pref):]
    return text


def canonical_path(path: str | os.PathLike) -> Path:
    """绝对化 + realpath（解析 symlink/junction/短名），保留实际盘符大小写。

    对不存在的尾部先解析最长存在祖先，再拼回尾部，保证同一目录下
    存在与不存在路径使用一致的短名/长名与盘符写法。
    """
    s = os.path.expandvars(os.path.expanduser(str(path)))
    try:
        p = Path(os.path.abspath(s))
    except (OSError, ValueError):
        p = Path(s)
        if not p.is_absolute():
            p = Path.cwd() / p
    cur = p
    tail = []
    while not os.path.lexists(str(cur)) and cur != cur.parent:
        tail.append(cur.name)
        cur = cur.parent
    try:
        real_cur = os.path.realpath(str(cur))
    except OSError:
        real_cur = str(cur)
    real_cur = _strip_win_prefix(real_cur)
    try:
        real_p = Path(real_cur)
        for name in reversed(tail):
            real_p = real_p / name
        return real_p
    except (OSError, ValueError):
        return Path(str(p))


def norm_key(path: str | os.PathLike) -> str:
    p = canonical_path(path)
    return os.path.normcase(os.path.normpath(str(p)))


def is_root_path(path: str | os.PathLike) -> bool:
    try:
        p = canonical_path(path)
    except Exception:
        return True
    if p.parent == p:
        return True
    s = os.path.normcase(str(p))
    drive, tail = os.path.splitdrive(s)
    if tail.strip("\\/") == "":
        return True
    return False


def is_reparse_point(path: str | os.PathLike) -> bool:
    """symlink/junction/其他 reparse point（覆盖悬空链接）。"""
    p = Path(path)
    try:
        if p.is_symlink():
            return True
        if hasattr(p, "is_junction"):
            try:
                if p.is_junction():
                    return True
            except OSError:
                pass
        st = os.lstat(p)
        if os.name == "nt":
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & 0x400:      # FILE_ATTRIBUTE_REPARSE_POINT
                return True
    except OSError:
        return False
    return False


def path_relation(a: str | os.PathLike, b: str | os.PathLike) -> str:
    """返回 same / ancestor / descendant / disjoint。

    ancestor: a 是 b 的上级（a 包含 b）；descendant: a 在 b 内。
    以 canonical_path + normcase 后的路径分量为准。
    """
    ka = norm_key(a)
    kb = norm_key(b)
    if ka == kb:
        return "same"
    try:
        common = os.path.commonpath([ka, kb])
    except ValueError:          # 不同盘符/UNC 根
        return "disjoint"
    if common == kb:
        return "descendant"
    if common == ka:
        return "ancestor"
    return "disjoint"


def dir_identity(path: str | os.PathLike) -> tuple:
    """目录/文件的文件系统身份快照（用于检测检查后被替换的 TOCTOU）。"""
    p = Path(path)
    st = os.stat(p, follow_symlinks=False)
    dev = getattr(st, "st_dev", 0)
    ino = getattr(st, "st_ino", 0)
    if ino:
        return (int(dev), int(ino), int(st.st_mode))
    # 极端平台无 inode：退化为规范路径 + 创建时间/大小
    return (norm_key(p), int(getattr(st, "st_size", 0)),
            int(getattr(st, "st_mtime_ns", 0)))


class InterProcessFileLock:
    """跨进程文件锁（msvcrt/fcntl），进程退出由 OS 自动释放。

    锁文件残留不影响下次获取；不与数据文件混合。
    """

    def __init__(self, path: str | os.PathLike, wait: float = 10.0,
                 poll: float = 0.05):
        self.path = Path(path)
        self.wait = float(wait)
        self.poll = float(poll)
        self._fh = None

    def acquire(self) -> bool:
        import time
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"0")
                fh.flush()
            deadline = time.monotonic() + self.wait
            while True:
                try:
                    fh.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._fh = fh
                    return True
                except OSError:
                    if time.monotonic() >= deadline:
                        try:
                            fh.close()
                        except Exception:
                            pass
                        return False
                    time.sleep(self.poll)
        except Exception:
            try:
                fh.close()
            except Exception:
                pass
            raise

    def release(self):
        fh = self._fh
        self._fh = None
        if fh is None:
            return
        try:
            fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            fh.close()
        except Exception:
            pass

    def __enter__(self):
        if not self.acquire():
            raise TimeoutError("file lock busy: %s" % self.path)
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False
