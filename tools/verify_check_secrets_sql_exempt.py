# -*- coding: utf-8 -*-
"""Round-5 follow-up regression: check_secrets SQL key-column exemption scope.

Verifies that only SQL `WHERE/AND [table.]key='...'` column comparisons are
exempted, while secret/token/password/api_key/access_key SQL predicates and
ordinary Python credential assignments still hit. All test values are
fictional and are assembled at runtime so this script itself stays clean.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILED = False


def load_scanner():
    path = ROOT / "tools" / "check_secrets.py"
    spec = importlib.util.spec_from_file_location("_bt_check_secrets", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    global FAILED
    mod = load_scanner()
    generic = next(name for name, _pat, _idx in mod.PATTERNS
                   if "key/secret/token" in name)
    val = "FICVAL_" + "Ab12Cd34Ef56Gh78"
    base = Path(tempfile.mkdtemp(prefix="bt_check_secrets_sql_"))

    def scan(label: str, line: str):
        p = base / (label + ".txt")
        p.write_text(line + "\n", encoding="utf-8")
        return mod.scan_file(p)

    def check(label: str, cond: bool, detail=""):
        global FAILED
        print(("PASS " if cond else "FAIL ") + label
              + ((" -- " + str(detail)) if (detail and not cond) else ""))
        if not cond:
            FAILED = True

    try:
        line = "SELECT value FROM settings WHERE key='" + val + "'"
        hits = scan("where_key", line)
        check("SQL WHERE key='...' suppressed (no generic hit)",
              not any(n == generic for _no, n in hits), hits)

        line = "SELECT value FROM settings WHERE k=1 AND key='" + val + "'"
        hits = scan("and_key", line)
        check("SQL AND key='...' suppressed (no generic hit)",
              not any(n == generic for _no, n in hits), hits)

        line = "SELECT value FROM settings WHERE settings.key='" + val + "'"
        hits = scan("where_qualified_key", line)
        check("SQL WHERE settings.key='...' suppressed",
              not any(n == generic for _no, n in hits), hits)

        line = "SELECT value FROM settings WHERE KEY='" + val + "'"
        hits = scan("where_upper_key", line)
        check("SQL WHERE KEY='...' suppressed (case-insensitive key column)",
              not any(n == generic for _no, n in hits), hits)

        line = "SELECT value FROM settings WHERE k=1 AND KEY='" + val + "'"
        hits = scan("and_upper_key", line)
        check("SQL AND KEY='...' suppressed (case-insensitive)",
              not any(n == generic for _no, n in hits), hits)

        for label, line in [
            ("where_secret",
             "SELECT * FROM x WHERE secret='" + val + "'"),
            ("and_token",
             "SELECT * FROM x WHERE k=1 AND token='" + val + "'"),
            ("and_password",
             "SELECT * FROM x WHERE k=1 AND password='" + val + "'"),
            ("where_api_key",
             "SELECT * FROM x WHERE api_key='" + val + "'"),
            ("and_access_key",
             "SELECT * FROM x WHERE k=1 AND access_key='" + val + "'"),
        ]:
            hits = scan(label, line)
            check("SQL %s='...' still hits generic pattern" % label,
                  any(n == generic for _no, n in hits), hits)

        line = 'api_key = "' + val + '"'
        hits = scan("py_config", line)
        check("ordinary Python config assignment still hits",
              any(n == generic for _no, n in hits), hits)

        # B2: 表前缀只允许 settings；其它表的 .key 比较必须命中通用模式
        for label, line in [
            ("where_credentials_key",
             "SELECT * FROM credentials WHERE credentials.key='" + val + "'"),
            ("and_credentials_key",
             "SELECT * FROM accounts WHERE name='x' AND credentials.key='" + val + "'"),
            ("where_other_table_key",
             "SELECT * FROM tokens WHERE endpoint.key='" + val + "'"),
        ]:
            hits = scan(label, line)
            check("SQL %s='...' NOT exempted (generic hit)" % label,
                  any(n == generic for _no, n in hits), hits)

        self_hits = mod.scan_file(Path(__file__))
        check("this verification script itself stays clean", not self_hits,
              self_hits)
    finally:
        shutil.rmtree(base, ignore_errors=True)

    print("CHECK_SECRETS_SQL_RESULT:", "FAILED" if FAILED else "PASS")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
