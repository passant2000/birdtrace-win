# -*- coding: utf-8 -*-
"""第四轮验证：B3 操作日志写入端契约（ops_journal v2 写入 helper）。

覆盖：
- 四类操作正常写入时序与完整身份字段（op_type/expected_hash/created_at/
  updated_at/src_identity/tmp_identity/part_identity/final_identity）
- 身份字段必须在独占创建/真实 stat 之后记录；不得伪造/照抄旧路径身份
- 复制完成校验（hash + 身份）；重命名后读取新路径身份核验且无覆盖
- 日志写入中断（create/update 写入或替换失败）→ 无半截/矛盾日志、无 tmp 残留
- 未终态不得删除日志；终态删除规则
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import ops_journal as J  # noqa: E402


def case_root(base, name):
    return mkroot(os.path.join(base, name), "r")


def write_file(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return S.sha256_file(path)


def jdir_files(root):
    d = Path(root) / "ops_journal"
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def no_tmp_residue(root):
    return not any(n.endswith(".tmp") for n in jdir_files(root))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_ops_journal_writer")
    os.makedirs(base, exist_ok=True)
    c = Checker("OPS_JOURNAL_WRITER")

    # ================= W1: 四类操作完整写入流程 =================
    # ---- import_copy ----
    root = case_root(base, "w1_import_copy")
    src = root / "in" / "src.jpg"
    dst = root / "lib" / "dst.jpg"
    tmp = root / "lib" / ".dst.tmp"
    h = write_file(src, b"IMPORT-COPY-PAYLOAD")
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1,
    }])
    c.check("W1 import_copy: create writes planned log with op_type/expected_hash/timestamps",
            op["op_type"] == "import_copy" and op["state"] == "planned"
            and isinstance(op.get("created_at"), str) and op.get("created_at")
            and isinstance(op.get("updated_at"), str) and op.get("updated_at")
            and op["entries"][0]["expected_hash"] == h
            and J.journal_path(root, op["op_id"]).is_file())
    c.check("W1 import_copy: no identity fields fabricated before acquisition",
            all(k not in op["entries"][0] for k in
                ("src_identity", "tmp_identity", "part_identity", "final_identity")))
    created_at = op["created_at"]
    J.record_src_identity(root, op, 0)
    c.check("W1 import_copy: src_identity persisted from real file + state verified",
            op["entries"][0]["state"] == "verified"
            and S.identity_equal(op["entries"][0]["src_identity"], S.current_identity(src)))
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, b"IMPORT-COPY-PAYLOAD")
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    c.check("W1 import_copy: tmp_identity from exclusive create; state tmp_ready; "
            "created_at immutable, updated_at present",
            op["entries"][0]["state"] == "tmp_ready"
            and S.identity_equal(op["entries"][0]["tmp_identity"], ti)
            and op["created_at"] == created_at and op["updated_at"])
    J.rename_file_verified(root, op, 0, tmp, dst, expected_identity=ti,
                           state="dst_ready")
    c.check("W1 import_copy: rename verified new path identity==tmp identity; "
            "final_identity read from dst; hash ok",
            op["entries"][0]["state"] == "dst_ready"
            and not tmp.exists() and dst.exists()
            and S.identity_equal(op["entries"][0]["final_identity"], ti)
            and S.identity_equal(J.require_identity(dst), ti)
            and S.sha256_file(dst) == h)
    J.set_entry_state(root, op, 0, "done")
    c.check("W1 import_copy: entry done but op state still planned",
            op["state"] == "planned")
    refused = None
    try:
        J.delete_completed_journal(root, op["op_id"])
    except J.JournalError as e:
        refused = e
    c.check("W1 import_copy: delete refused before op terminal state",
            refused is not None and J.journal_path(root, op["op_id"]).exists())
    J.finish_operation(root, op)
    c.check("W1 import_copy: finish sets completed",
            op["state"] == "completed" and J.load_operation(root, op["op_id"])["state"] == "completed")
    J.delete_completed_journal(root, op["op_id"])
    c.check("W1 import_copy: terminal journal deleted; no tmp residue",
            not J.journal_path(root, op["op_id"]).exists() and no_tmp_residue(root))

    # ---- import_move (two-phase tmp) ----
    root = case_root(base, "w1_import_move")
    src = root / "in" / "m.jpg"
    dst = root / "lib" / "m.jpg"
    tmp = root / "lib" / ".m.tmp"
    h = write_file(src, b"IMPORT-MOVE-PAYLOAD")
    op = J.create_operation(root, "import_move", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1,
    }])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, b"IMPORT-MOVE-PAYLOAD")
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    J.rename_file_verified(root, op, 0, tmp, dst, expected_identity=ti,
                           state="dst_ready")
    c.check("W1 import_move: full two-phase writer flow persists all identities",
            all(jaw in op["entries"][0] for jaw in
                ("src_identity", "tmp_identity", "final_identity"))
            and op["entries"][0]["expected_hash"] == h
            and S.identity_equal(op["entries"][0]["final_identity"], ti))

    # ---- copy_export ----
    root = case_root(base, "w1_copy_export")
    src = root / "lib" / "photo.jpg"
    dst = root / "out" / "export.jpg"
    part = root / "out" / ".export.btpart"
    h = write_file(src, b"EXPORT-PAYLOAD")
    op = J.create_operation(root, "copy_export", [{
        "src": str(src), "dst": str(dst), "part": str(part),
        "expected_hash": h,
    }])
    J.record_src_identity(root, op, 0)
    fd, pi = J.exclusive_create_temp(part)
    os.write(fd, b"EXPORT-PAYLOAD")
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, part, "part_identity",
                           expected_identity=pi, path_field="part")
    J.verify_copy_complete(root, op, 0, part, identity_field="part_identity",
                           state="part_ready")
    J.rename_file_verified(root, op, 0, part, dst, expected_identity=pi,
                           state="dst_ready")
    c.check("W1 copy_export: part/final identities persisted; final identity from dst stat",
            op["entries"][0]["state"] == "dst_ready"
            and "part_identity" in op["entries"][0]
            and "final_identity" in op["entries"][0]
            and S.identity_equal(op["entries"][0]["part_identity"], pi)
            and S.identity_equal(op["entries"][0]["final_identity"], pi)
            and not part.exists() and dst.exists() and S.sha256_file(dst) == h)

    # ---- rename_batch (direct src->dst) ----
    root = case_root(base, "w1_rename_batch")
    src = root / "lib" / "old.jpg"
    dst = root / "lib" / "new.jpg"
    h = write_file(src, b"RENAME-PAYLOAD")
    op = J.create_operation(root, "rename_batch", [{
        "src": str(src), "dst": str(dst), "photo_id": 1, "expected_hash": h,
    }])
    J.record_src_identity(root, op, 0)
    si = op["entries"][0]["src_identity"]
    J.rename_file_verified(root, op, 0, src, dst, expected_identity=si,
                           state="dst_renamed")
    c.check("W1 rename_batch: src_identity recorded; rename verifies new path; "
            "final_identity from dst",
            op["entries"][0]["state"] == "dst_renamed"
            and S.identity_equal(op["entries"][0]["final_identity"], si)
            and S.identity_equal(J.require_identity(dst), si)
            and not src.exists() and dst.exists())
    loaded = json.loads(J.journal_path(root, op["op_id"]).read_text(encoding="utf-8"))
    c.check("W1 rename_batch: persisted JSON has op_type/expected_hash/identities",
            loaded.get("op_type") == "rename_batch"
            and "expected_hash" in loaded["entries"][0]
            and "src_identity" in loaded["entries"][0]
            and "final_identity" in loaded["entries"][0]
            and "kind" not in loaded)

    # ================= W2: 身份/契约校验失败不得伪造或覆盖 =================
    root = case_root(base, "w2_identity_rules")
    src = root / "src.jpg"
    other = root / "other.jpg"
    tmp = root / "tmp.part"
    dst = root / "dst.jpg"
    h = write_file(src, b"IDENTITY-SRC")
    write_file(other, b"IDENTITY-SRC")
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1,
    }])
    jpath = J.journal_path(root, op["op_id"])
    before_bytes = jpath.read_bytes()
    # src hash mismatch -> refuse record
    src.write_bytes(b"CHANGED-SRC")
    err = None
    try:
        J.record_src_identity(root, op, 0)
    except J.IdentityError as e:
        err = e
    c.check("W2 src hash mismatch -> IdentityError; journal unchanged; no fake identity",
            err is not None and not op["entries"][0].get("src_identity")
            and jpath.read_bytes() == before_bytes)
    write_file(src, b"IDENTITY-SRC")
    J.record_src_identity(root, op, 0)
    # exclusive create collision
    tmp.write_bytes(b"EXISTING-UNKNOWN")
    err = None
    try:
        J.exclusive_create_temp(tmp)
    except J.JournalError as e:
        err = e
    c.check("W2 exclusive_create_temp existing path -> JournalError, unknown file untouched",
            err is not None and tmp.read_bytes() == b"EXISTING-UNKNOWN")
    tmp.unlink()
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, b"IDENTITY-SRC")
    os.fsync(fd)
    os.close(fd)
    # expected identity mismatch -> refuse recording
    err = None
    try:
        J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                               expected_identity=S.current_identity(other))
    except J.IdentityError as e:
        err = e
    c.check("W2 record_file_identity expected identity mismatch -> IdentityError; no write",
            err is not None and not op["entries"][0].get("tmp_identity"))
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    # verify_copy_complete wrong hash
    tmp.write_bytes(b"WRONG-CONTENT")
    err = None
    try:
        J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                               state="tmp_ready")
    except J.IdentityError as e:
        err = e
    c.check("W2 verify_copy_complete wrong hash -> IdentityError; state unchanged",
            err is not None and op["entries"][0]["state"] != "tmp_ready")
    # restore content for identity; then simulate final path replaced by same-hash other file
    tmp.write_bytes(b"IDENTITY-SRC")
    # rename_file_verified: destination exists -> refuse no overwrite
    dst.write_bytes(b"EXISTING-DST")
    err = None
    try:
        J.rename_file_verified(root, op, 0, tmp, dst, expected_identity=ti,
                               state="dst_ready")
    except J.JournalError as e:
        err = e
    c.check("W2 rename_file_verified destination exists -> JournalError; both files untouched",
            err is not None and dst.read_bytes() == b"EXISTING-DST"
            and tmp.exists() and tmp.read_bytes() == b"IDENTITY-SRC")
    dst.unlink()
    # verify_and_record_final with wrong expected identity -> no final_identity written
    J.rename_file_verified(root, op, 0, tmp, dst, expected_identity=ti,
                           state="dst_ready")
    wrong_id = S.current_identity(other)
    err = None
    try:
        J.verify_and_record_final(root, op, 0, dst, expected_identity=wrong_id,
                                  state="done")
    except J.IdentityError as e:
        err = e
    c.check("W2 verify_and_record_final wrong object -> IdentityError; state/identity not overwritten",
            err is not None and op["entries"][0]["state"] == "dst_ready"
            and S.identity_equal(op["entries"][0]["final_identity"], ti))

    # ================= W3: 日志写入中断（create/update）=================
    root = case_root(base, "w3_write_interrupt")
    src = root / "src.jpg"
    h = write_file(src, b"WRITE-INTERRUPT")
    orig_write_all = S._write_all_fsync
    orig_rename = os.rename

    def half_fail(fd, data):
        os.write(fd, b"HALF")
        raise OSError(5, "simulated log write interruption")

    S._write_all_fsync = half_fail
    err = None
    try:
        try:
            J.create_operation(root, "import_copy", [{
                "src": str(src), "dst": str(root / "d.jpg"),
                "tmp": str(root / "t.tmp"), "expected_hash": h, "batch_id": 1,
            }])
        except J.JournalError as e:
            err = e
    finally:
        S._write_all_fsync = orig_write_all
    c.check("W3 create interrupted -> JournalError; no journal file/partial tmp left",
            err is not None and jdir_files(root) == [], jdir_files(root))
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(root / "d.jpg"),
        "tmp": str(root / "t.tmp"), "expected_hash": h, "batch_id": 1,
    }])
    jpath = J.journal_path(root, op["op_id"])
    old_bytes = jpath.read_bytes()
    S._write_all_fsync = half_fail
    err = None
    try:
        try:
            J.record_src_identity(root, op, 0)
        except J.JournalError as e:
            err = e
    finally:
        S._write_all_fsync = orig_write_all
    c.check("W3 update interrupted during write -> JournalError; old journal intact; no tmp residue",
            err is not None and jpath.read_bytes() == old_bytes and no_tmp_residue(root),
            jdir_files(root))

    orig_replace = os.replace

    def fail_replace(a, b):
        raise OSError(5, "simulated replace interruption")

    os.replace = fail_replace
    err = None
    try:
        try:
            J.record_src_identity(root, op, 0)
        except J.JournalError as e:
            err = e
    finally:
        os.replace = orig_replace
    c.check("W3 update interrupted at replace -> JournalError; old journal intact; no tmp residue",
            err is not None and jpath.read_bytes() == old_bytes and no_tmp_residue(root),
            jdir_files(root))
    # recovery after interruption succeeds
    J.record_src_identity(root, op, 0)
    c.check("W3 retry after interruption succeeds; journal valid JSON",
            J.load_operation(root, op["op_id"])["entries"][0]["state"] == "verified")

    # ================= W4: 日志字段契约非法时写入端拒绝 =================
    root = case_root(base, "w4_contract_validation")
    src = root / "src.jpg"
    h = write_file(src, b"VALIDATE")
    bad_cases = [
        ("missing expected_hash", {"src": str(src), "dst": str(root / "d.jpg"),
                                   "batch_id": 1}),
        ("bad hash format", {"src": str(src), "dst": str(root / "d.jpg"),
                             "expected_hash": "xyz", "batch_id": 1}),
        ("missing batch_id", {"src": str(src), "dst": str(root / "d.jpg"),
                              "expected_hash": h}),
        ("identity field wrong type", {"src": str(src), "dst": str(root / "d.jpg"),
                                       "expected_hash": h, "batch_id": 1,
                                       "tmp_identity": "not-dict"}),
    ]
    for label, entry in bad_cases:
        err = None
        try:
            J.create_operation(root, "import_copy", [entry])
        except J.JournalError as e:
            err = e
        c.check("W4 writer rejects invalid contract (%s)" % label, err is not None)
    c.check("W4 invalid writes left no journal files", jdir_files(root) == [])

    # ================= W5: planned→running 状态与独占创建即记身份 =================
    root = case_root(base, "w5_state_and_temp_helper")
    src = root / "src.jpg"
    tmp = root / "tmp.file"
    h = write_file(src, b"W5-STATE-HELPER")
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(root / "dst.jpg"), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.start_operation(root, op)
    c.check("W5: planned -> running persisted",
            op["state"] == "running"
            and J.load_operation(root, op["op_id"])["state"] == "running")
    J.record_src_identity(root, op, 0)
    fd, ident = J.create_temp_and_record(root, op, 0, tmp, "tmp_identity",
                                         path_field="tmp")
    os.write(fd, b"W5-STATE-HELPER")
    os.fsync(fd)
    os.close(fd)
    c.check("W5: exclusive create -> fstat identity persisted before content copy",
            S.identity_equal(op["entries"][0]["tmp_identity"], ident)
            and op["entries"][0]["tmp"] == str(tmp)
            and S.identity_matches(tmp, ident))
    err = None
    try:
        J.record_file_identity(root, op, 0, tmp, "tmp_identity")
    except J.IdentityError as e:
        err = e
    c.check("W5: record tmp_identity without exclusive-creation expected_identity refused",
            err is not None)
    err = None
    try:
        J.verify_and_record_final(root, op, 0, tmp, expected_identity=None)
    except J.IdentityError as e:
        err = e
    c.check("W5: verify_and_record_final without expected_identity refused",
            err is not None)
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")

    # ================= W4b: db_file_hash 校验/回退/trim/冲突 =================
    root = case_root(base, "w4b_db_file_hash")
    src = root / "src.jpg"
    h = write_file(src, b"DB-HASH-SOURCE")
    db40 = "a" * 40
    db64 = "b" * 64
    for label, bad in [
            ("empty string", ""),
            ("whitespace", "   "),
            ("garbage", "xyz" * 13),
            ("non-hex 40", "g" * 40),
            ("39 chars", "a" * 39),
            ("41 chars", "a" * 41),
            ("63 chars", "a" * 63),
            ("65 chars", "a" * 65),
            ("non-string", 123)]:
        err = None
        try:
            J.create_operation(root, "import_copy", [{
                "src": str(src), "dst": str(root / "d.jpg"),
                "expected_hash": h, "batch_id": 1, "db_file_hash": bad}])
        except J.JournalError as e:
            err = e
        c.check("W4b writer rejects invalid db_file_hash (%s)" % label,
                err is not None)
    c.check("W4b invalid db_file_hash writes left no journal files",
            jdir_files(root) == [])
    op40 = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(root / "d40.jpg"),
        "expected_hash": h, "batch_id": 1,
        "db_file_hash": "  " + db40 + "  "}])
    c.check("W4b db_file_hash 40hex accepted; entry_db_hash returns trimmed value",
            op40["entries"][0]["db_file_hash"] == "  " + db40 + "  "
            and J.entry_db_hash(op40["entries"][0]) == db40)
    J.set_entry_state(root, op40, 0, "done")
    J.finish_operation(root, op40)
    J.delete_completed_journal(root, op40["op_id"])
    op64 = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(root / "d64.jpg"),
        "expected_hash": h, "batch_id": 1, "db_file_hash": db64}])
    c.check("W4b db_file_hash 64hex accepted",
            J.entry_db_hash(op64["entries"][0]) == db64)
    J.set_entry_state(root, op64, 0, "done")
    J.finish_operation(root, op64)
    J.delete_completed_journal(root, op64["op_id"])
    opfb = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(root / "dfb.jpg"),
        "expected_hash": h, "batch_id": 1}])
    c.check("W4b missing db_file_hash falls back to expected_hash",
            J.entry_db_hash(opfb["entries"][0]) == h)
    c.check("W4b valid db_file_hash entries did not disturb other files",
            sorted(jdir_files(root)) == [opfb["op_id"] + ".json"])

    # ================= W6: delete_verified_source =================
    def mk_move_op(name, payload=b"DEL-SRC-PAYLOAD"):
        r = case_root(base, name)
        src = r / "in" / "m.jpg"
        dst = r / "lib" / "m.jpg"
        h = write_file(src, payload)
        op = J.create_operation(r, "import_move", [{
            "src": str(src), "dst": str(dst), "expected_hash": h,
            "batch_id": 1}])
        J.start_operation(r, op)
        J.record_src_identity(r, op, 0)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(payload)
        op["entries"][0]["final_identity"] = S.current_identity(dst)
        op["entries"][0]["state"] = "dst_ready"
        J.save_operation(r, op)
        return r, op, src, dst

    r, op, src, dst = mk_move_op("w6_success")
    J.delete_verified_source(r, op, 0, src, dst)
    loaded = J.load_operation(r, op["op_id"])
    c.check("W6 delete_verified_source success: src removed, state src_deleted persisted",
            not src.exists() and dst.exists()
            and loaded["entries"][0]["state"] == "src_deleted")

    r, op, src, dst = mk_move_op("w6_dst_hash_mismatch")
    dst.write_bytes(b"TAMPERED-DST-CONTENT")
    err = None
    try:
        J.delete_verified_source(r, op, 0, src, dst)
    except J.IdentityError as e:
        err = e
    c.check("W6 delete_verified_source target hash mismatch -> IdentityError; src kept",
            err is not None and src.exists() and src.read_bytes() == b"DEL-SRC-PAYLOAD")

    r, op, src, dst = mk_move_op("w6_dst_identity_mismatch")
    other = r / "other.jpg"
    write_file(other, b"DEL-SRC-PAYLOAD")
    op["entries"][0]["final_identity"] = S.current_identity(other)
    J.save_operation(r, op)
    err = None
    try:
        J.delete_verified_source(r, op, 0, src, dst)
    except J.IdentityError as e:
        err = e
    c.check("W6 delete_verified_source target identity mismatch -> IdentityError; src kept",
            err is not None and src.exists() and dst.exists())

    r, op, src, dst = mk_move_op("w6_src_hash_mismatch")
    src.write_bytes(b"CHANGED-SRC")
    err = None
    try:
        J.delete_verified_source(r, op, 0, src, dst)
    except J.IdentityError as e:
        err = e
    c.check("W6 delete_verified_source source hash mismatch -> IdentityError; src kept",
            err is not None and src.exists() and src.read_bytes() == b"CHANGED-SRC")

    r, op, src, dst = mk_move_op("w6_src_identity_mismatch")
    os.remove(str(src))
    write_file(src, b"DEL-SRC-PAYLOAD")      # same content, different object
    err = None
    try:
        J.delete_verified_source(r, op, 0, src, dst)
    except J.IdentityError as e:
        err = e
    c.check("W6 delete_verified_source source identity mismatch -> IdentityError; src kept",
            err is not None and src.exists())

    r, op, src, dst = mk_move_op("w6_oserror")
    orig_remove = os.remove

    def fail_remove(p):
        if os.path.normcase(str(p)) == os.path.normcase(str(src)):
            raise OSError(13, "simulated delete failure")
        return orig_remove(p)

    os.remove = fail_remove
    err = None
    try:
        try:
            J.delete_verified_source(r, op, 0, src, dst)
        except J.JournalError as e:
            err = e
    finally:
        os.remove = orig_remove
    c.check("W6 delete_verified_source os.remove OSError -> JournalError; src kept; journal unchanged",
            err is not None and src.exists()
            and J.load_operation(r, op["op_id"])["entries"][0]["state"] == "dst_ready")

    # 崩溃窗口：src 已删除但日志状态写入失败 → 旧日志仍为 dst_ready（恢复端收敛）
    r, op, src, dst = mk_move_op("w6_crash_after_remove")
    orig_save = J.save_operation

    def fail_save(*a, **k):
        raise J.JournalError("simulated journal save failure")

    J.save_operation = fail_save
    err = None
    try:
        try:
            J.delete_verified_source(r, op, 0, src, dst)
        except J.JournalError as e:
            err = e
    finally:
        J.save_operation = orig_save
    loaded = J.load_operation(r, op["op_id"])
    c.check("W6 delete crash window: src deleted, old journal state dst_ready kept for recovery",
            err is not None and not src.exists() and dst.exists()
            and loaded["entries"][0]["state"] == "dst_ready")

    # ================= W7: rename_batch photo_id=null/main_photo_id 契约 =================
    root = case_root(base, "w7_rename_pair_contract")
    src = root / "raw.arw"
    h = write_file(src, b"RAW-PAIR")
    pair_entry = {"src": str(src), "dst": str(root / "new.arw"),
                  "expected_hash": h, "photo_id": None, "main_photo_id": 7}
    op = J.create_operation(root, "rename_batch", [pair_entry])
    c.check("W7 rename_batch paired file photo_id=null + main_photo_id accepted",
            op["entries"][0]["photo_id"] is None
            and op["entries"][0]["main_photo_id"] == 7)
    J.set_entry_state(root, op, 0, "done")
    J.finish_operation(root, op)
    J.delete_completed_journal(root, op["op_id"])
    for label, bad in [
            ("missing photo_id", {"src": str(src), "dst": str(root / "n1.arw"),
                                  "expected_hash": h}),
            ("photo_id=0", {"src": str(src), "dst": str(root / "n2.arw"),
                            "expected_hash": h, "photo_id": 0}),
            ("main_photo_id=0", {"src": str(src), "dst": str(root / "n3.arw"),
                                 "expected_hash": h, "photo_id": None,
                                 "main_photo_id": 0}),
            ("main_photo_id str", {"src": str(src), "dst": str(root / "n4.arw"),
                                   "expected_hash": h, "photo_id": None,
                                   "main_photo_id": "7"})]:
        err = None
        try:
            J.create_operation(root, "rename_batch", [bad])
        except J.JournalError as e:
            err = e
        c.check("W7 writer rejects invalid rename_batch entry (%s)" % label,
                err is not None)
    c.check("W7 invalid rename entries left no journal files", jdir_files(root) == [])

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
