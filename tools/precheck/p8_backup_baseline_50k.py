# -*- coding: utf-8 -*-
"""P-8  50,000-photo library backup baseline  (V12 A-class P-8, §3.1 item 8).

Builds a SYNTHETIC 50,000-photo library in its own work directory using the
test13 base schema (app/db.py SCHEMA) plus the columns _migrate adds to a
normal library, then measures with an independent script (no BirdTrace import):
  1  catalog.db size
  2  -wal / -shm size before backup (with uncheckpointed WAL data present)
  3  Connection.backup time: cold (fresh process) x3 and hot (in-process) x3
  4  backup file size
  5  PRAGMA quick_check time on the backup
  6  retained-backup capacity: ONLY keep-*.db (steady = 7 files) and peak
     (7 kept + actual in-progress .part = 8 files); cold-*.db / hot-*.db are
     measurement files and are NOT counted (fixed after 12th review)
  7  estimated startup latency increment (T3 protect + T10 normal = 2 x backup+verify)

It is synthetic data only; no real library, source file or config is touched.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Checker, default_workdir, env_banner, volume_info  # noqa: E402

N_PHOTOS = 50000

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  path TEXT NOT NULL UNIQUE,
  file_hash TEXT NOT NULL,
  size INTEGER, mtime REAL,
  width INTEGER, height INTEGER,
  added_at TEXT DEFAULT (datetime('now','localtime')),
  batch_id INTEGER, rating INTEGER DEFAULT 0, rec_fail INTEGER DEFAULT 0,
  aesthetic REAL, sharpness REAL, cand_json TEXT, phash TEXT, group_id TEXT,
  missing INTEGER DEFAULT 0, pick TEXT DEFAULT '', pick_note TEXT DEFAULT '',
  group_lock INTEGER DEFAULT 0, cp_json TEXT, raw_path TEXT, raw_hash TEXT,
  is_video INTEGER DEFAULT 0, duration REAL, spot_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_photos_hash ON photos(file_hash);
CREATE INDEX IF NOT EXISTS idx_photos_batch ON photos(batch_id);
CREATE TABLE IF NOT EXISTS exif(
  photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  dt_original TEXT, make TEXT, model TEXT, lens TEXT,
  iso INTEGER, exposure TEXT, fnum REAL, focal_len REAL,
  gps_lat REAL, gps_lon REAL, orientation INTEGER, artist TEXT
);
CREATE TABLE IF NOT EXISTS species(
  code TEXT PRIMARY KEY, cn TEXT, en TEXT, sci TEXT,
  order_cn TEXT, family_cn TEXT, genus TEXT,
  iucn TEXT, in_classifier INTEGER DEFAULT 0,
  cn_pinyin TEXT, cn_initials TEXT
);
CREATE TABLE IF NOT EXISTS records(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  species_code TEXT NOT NULL REFERENCES species(code),
  rank INTEGER, confidence REAL, source TEXT, box_json TEXT, top5_json TEXT,
  reviewed INTEGER DEFAULT 0, confirmed_code TEXT, eye_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_records_photo ON records(photo_id);
CREATE INDEX IF NOT EXISTS idx_records_species ON records(species_code);
CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mode TEXT, dest TEXT, region_id TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime')), count INTEGER
);
CREATE TABLE IF NOT EXISTS spots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  short_name TEXT DEFAULT '', city TEXT DEFAULT '',
  lat REAL, lon REAL, note TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tags(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, color TEXT);
CREATE TABLE IF NOT EXISTS photo_tags(
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY(photo_id, tag_id)
);
CREATE TABLE IF NOT EXISTS collections(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS collection_photos(
  collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  PRIMARY KEY(collection_id, photo_id)
);
"""

BACKUP_CHILD = (
    "import json, sqlite3, sys, time\n"
    "src_path, dst_path = sys.argv[1], sys.argv[2]\n"
    "t0 = time.perf_counter()\n"
    "src = sqlite3.connect(src_path, timeout=30.0)\n"
    "dst = sqlite3.connect(dst_path)\n"
    "src.backup(dst)\n"
    "dst.close(); src.close()\n"
    "print(json.dumps({'sec': time.perf_counter() - t0}))\n"
)


def build_library(db_path):
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    con.execute('PRAGMA synchronous=NORMAL')
    rnd = __import__('random').Random(20261216)

    species = []
    for i in range(250):
        code = 'sp%04d' % i
        cnt = '鸟种%03d' % i
        species.append((code, cnt, 'species-%d' % i, 'Sci %d' % i,
                        '目%d' % (i % 30), '科%d' % (i % 60), '属%d' % (i % 120),
                        'LC', 1, 'niaozhong%03d' % i, 'NZ%03d' % i))
    con.executemany('INSERT INTO species VALUES(?,?,?,?,?,?,?,?,?,?,?)', species)

    batches = [('copy', 'D:/Photos', 'CN-BJ', '2023-01-01 08:00:00', 500)
               for _ in range(100)]
    con.executemany('INSERT INTO batches(mode,dest,region_id,created_at,count) VALUES(?,?,?,?,?)', batches)
    spots = [('公园%d' % i, '公园%d' % i, '城市%d' % (i % 8), 39.9 + i * 0.001,
              116.4 + i * 0.001, '', '2023-01-01 08:00:00') for i in range(30)]
    con.executemany('INSERT INTO spots(name,short_name,city,lat,lon,note,created_at) VALUES(?,?,?,?,?,?,?)', spots)
    con.executemany('INSERT INTO settings VALUES(?,?)',
                    [('schema_version', '13'), ('ui_theme', 'light'), ('default_region', 'CN'),
                     ('last_import_dir', 'D:/Photos'), ('site_title', 'BirdTrace synthetic')])
    con.executemany('INSERT INTO tags(name,color) VALUES(?,?)',
                    [('标签%d' % i, '#%02x%02x%02x' % (i * 7 % 256, i * 13 % 256, i * 29 % 256)) for i in range(20)])
    con.executemany('INSERT INTO collections(name,created_at) VALUES(?,?)',
                    [('作品集%d' % i, '2024-01-01 10:00:00') for i in range(10)])

    top5_pool = []
    for i in range(250):
        top5_pool.append(json.dumps([
            {'code': 'sp%04d' % ((i + k) % 250), 'confidence': round(0.99 - 0.15 * k, 2)}
            for k in range(5)], ensure_ascii=False))
    year = 2023
    photos = []
    for i in range(N_PHOTOS):
        p = 'D:/Photos/%d/%02d/IMG_%06d.CR3' % (year + i // 25000, (i // 100) % 12 + 1, i)
        h = '%064x' % ((i * 2654435761) & ((1 << 256) - 1))
        raw_path = p[:-4] + '.CR3' if i % 10 == 0 else None
        photos.append((p, h, 18000000 + (i * 7919) % 30000000,
                       1700000000.0 + i * 173.0, 6000, 4000,
                       '20%02d-%02d-%02d 08:00:00' % (24 + i // 26000, (i // 2100) % 12 + 1, (i // 70) % 28 + 1),
                       i // 500 + 1, rnd.choice([0, 0, 0, 0, 1, 2, 3, 4, 5]),
                       0, round(3 + rnd.random() * 4, 2), round(rnd.random() * 100, 1),
                       None, '%016x' % ((i * 2862933555777941757) & ((1 << 64) - 1)),
                       'g%05d' % (i // 4), 1 if i % 997 == 0 else 0,
                       rnd.choice(['', '', '', 'keep', 'reject']), '', 0, None,
                       raw_path, h if raw_path else None, 0, None, (i % 30) + 1))
    con.executemany(
        'INSERT INTO photos(path,file_hash,size,mtime,width,height,added_at,batch_id,rating,rec_fail,'
        'aesthetic,sharpness,cand_json,phash,group_id,missing,pick,pick_note,group_lock,cp_json,'
        'raw_path,raw_hash,is_video,duration,spot_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        photos)

    exif = []
    for i in range(N_PHOTOS):
        exif.append((i + 1, '2023-%02d-%02d 08:00:00' % ((i % 12) + 1, (i % 28) + 1),
                     'Canon', rnd.choice(['R5', 'R6', 'R7']), rnd.choice(['100-500', 'RF 800']),
                     rnd.choice([100, 200, 400, 800, 1600, 3200]),
                     rnd.choice(['1/1000', '1/500', '1/250']), rnd.choice([5.6, 7.1, 8.0]),
                     500.0, 39.9 + (i % 30) * 0.001, 116.4 + (i % 30) * 0.001, 1, ''))
    con.executemany('INSERT INTO exif VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', exif)

    records = []
    for i in range(N_PHOTOS):
        sc = 'sp%04d' % (i % 250)
        records.append((i + 1, sc, 1, round(0.6 + (i % 40) / 100.0, 2), 'ai',
                        json.dumps({'x': 0.1 + (i % 5) / 10.0, 'y': 0.2, 'w': 0.3, 'h': 0.4}),
                        top5_pool[i % 250], 1 if i % 7 == 0 else 0,
                        sc if i % 7 == 0 else None,
                        json.dumps({'eye': 0.5, 'eye_visible': True}) if i % 3 == 0 else None))
        if i % 11 == 0:
            records.append((i + 1, 'sp%04d' % ((i + 7) % 250), 2, 0.31, 'ai',
                            json.dumps({'x': 0.5, 'y': 0.5, 'w': 0.2, 'h': 0.2}),
                            top5_pool[(i + 7) % 250], 0, None, None))
    con.executemany('INSERT INTO records(photo_id,species_code,rank,confidence,source,box_json,'
                    'top5_json,reviewed,confirmed_code,eye_json) VALUES(?,?,?,?,?,?,?,?,?,?)', records)

    con.executemany('INSERT INTO photo_tags(photo_id,tag_id) VALUES(?,?)',
                    [((i * 37) % N_PHOTOS + 1, i % 20 + 1) for i in range(5000)])
    con.executemany('INSERT INTO collection_photos(collection_id,photo_id) VALUES(?,?)',
                    [(i % 10 + 1, (i * 13) % N_PHOTOS + 1) for i in range(1500)])
    con.commit()
    con.execute('PRAGMA optimize')
    con.commit()
    con.close()


def quick_check_time(path):
    t0 = time.perf_counter()
    con = sqlite3.connect(path)
    r = con.execute('PRAGMA quick_check').fetchall()
    con.close()
    return time.perf_counter() - t0, r


def main():
    workdir = None
    for i, a in enumerate(sys.argv):
        if a == '--workdir' and i + 1 < len(sys.argv):
            workdir = sys.argv[i + 1]
    if workdir:
        os.makedirs(workdir, exist_ok=True)
    else:
        workdir = default_workdir('p8')
    vol = env_banner('P-8', '50,000-photo synthetic library backup baseline', workdir)
    c = Checker('P-8')
    if (vol.get('filesystem') or '').upper() != 'NTFS':
        print('ENVIRONMENT ERROR: workdir volume is %r, P-8 requires NTFS'
              % vol.get('filesystem'))
        print('P-8 RESULT: FAIL (environment)')
        return 2
    print('synthetic library: %d photos; schema = test13 app/db.py SCHEMA + _migrate columns; '
          'sqlite %s' % (N_PHOTOS, sqlite3.sqlite_version))

    libdir = os.path.join(workdir, 'lib')
    bakdir = os.path.join(workdir, 'backups')
    for d in (libdir, bakdir):
        if os.path.exists(d):
            shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    db = os.path.join(libdir, 'catalog.db')

    t0 = time.perf_counter()
    build_library(db)
    print('build synthetic library: %.1fs' % (time.perf_counter() - t0))
    con = sqlite3.connect(db)
    for t in ('photos', 'exif', 'records', 'batches', 'species', 'photo_tags'):
        n = con.execute('SELECT count(*) FROM %s' % t).fetchone()[0]
        print('  rows %-14s %d' % (t, n))
    print('  journal_mode=%s' % con.execute('PRAGMA journal_mode').fetchone()[0])
    con.close()
    # clean state (WAL checkpointed & removed on close)
    print('after clean close: files=%s' % sorted(os.listdir(libdir)))
    db_size = os.path.getsize(db)
    print('1 catalog.db size = %d bytes (%.1f MiB)' % (db_size, db_size / 1048576.0))

    # ---- put uncheckpointed WAL data back (simulates backup-before state) ----
    writer = sqlite3.connect(db)
    writer.execute('PRAGMA wal_autocheckpoint=0')
    writer.execute('PRAGMA synchronous=NORMAL')
    writer.execute('INSERT INTO batches(mode,dest,region_id,created_at,count) VALUES(?,?,?,?,?)',
                   ('copy', 'D:/Photos/2026', 'CN-BJ', '2026-12-16 08:00:00', 2000))
    # 2000-photo pending batch left uncheckpointed in the WAL (simulates a crash
    # right after an import: backup-before state contains uncheckpointed data)
    pending_p = [('D:/Photos/2026/pending_IMG_%05d.JPG' % i,
                  '%064x' % ((i * 40503 + 7) & ((1 << 256) - 1)), 8000000 + i,
                  1760000000.0 + i, 6000, 4000, '2026-12-16 08:00:00', 101, 0, 0)
                 for i in range(2000)]
    writer.executemany('INSERT INTO photos(path,file_hash,size,mtime,width,height,added_at,batch_id,rating,rec_fail) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)', pending_p)
    maxid = writer.execute('SELECT MAX(id) FROM photos').fetchone()[0]
    start = maxid - 2000 + 1
    top5_pending = [json.dumps([{'code': 'sp%04d' % ((i + k) % 250), 'confidence': round(0.99 - 0.15 * k, 2)} for k in range(5)]) for i in range(250)]
    pending_r = [((start + i), 'sp%04d' % (i % 250), 1, 0.9, 'ai',
                  json.dumps({'x': 0.2, 'y': 0.2, 'w': 0.3, 'h': 0.3}),
                  top5_pending[i % 250], 0, None, None) for i in range(2000)]
    writer.executemany('INSERT INTO records(photo_id,species_code,rank,confidence,source,box_json,top5_json,'
                       'reviewed,confirmed_code,eye_json) VALUES(?,?,?,?,?,?,?,?,?,?)', pending_r)
    writer.executemany('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                       [('last_open', '2026-12-16'), ('wal_note', 'uncheckpointed-2000-photo-batch')])
    writer.commit()
    wal = db + '-wal'
    shm = db + '-shm'
    time.sleep(0.05)
    wal_size = os.path.getsize(wal) if os.path.exists(wal) else 0
    shm_size = os.path.getsize(shm) if os.path.exists(shm) else 0
    print('2 with uncheckpointed WAL: -wal=%d bytes(%.2f MiB) -shm=%d bytes'
          % (wal_size, wal_size / 1048576.0, shm_size))

    # ---- 3 cold: fresh child process per backup (3x) ----
    cold = []
    for k in range(3):
        dst = os.path.join(bakdir, 'cold-%d.db' % k)
        r = subprocess.run([sys.executable, '-c', BACKUP_CHILD, db, dst],
                           capture_output=True, text=True, check=True)
        sec = json.loads(r.stdout.strip().splitlines()[-1])['sec']
        cold.append(sec)
        print('3 cold backup #%d: %.3fs -> %d bytes' % (k + 1, sec, os.path.getsize(dst)))
    # ---- hot: same process, one source connection, 3 backups ----
    hot = []
    src = sqlite3.connect(db, timeout=30.0)
    for k in range(3):
        dst = os.path.join(bakdir, 'hot-%d.db' % k)
        t0 = time.perf_counter()
        dcon = sqlite3.connect(dst)
        src.backup(dcon)
        dcon.close()
        hot.append(time.perf_counter() - t0)
        print('3 hot  backup #%d: %.3fs -> %d bytes' % (k + 1, hot[-1], os.path.getsize(dst)))
    src.close()
    writer.close()

    # ---- 4/5 backup size and quick_check ----
    sample = os.path.join(bakdir, 'hot-0.db')
    bsize = os.path.getsize(sample)
    qc_sec, qc = quick_check_time(sample)
    print('4 backup file size = %d bytes (%.1f MiB)' % (bsize, bsize / 1048576.0))
    print('5 backup quick_check: %.3fs result=%s' % (qc_sec, qc))
    c.check('5 backup quick_check == ok', qc == [('ok',)], str(qc))

    # ---- 6 retained backups: steady (keep-*.db only) vs peak (7 keep + 1 .part) ----
    # cold-*.db and hot-*.db are measurement files: they must NOT be counted in
    # retained-backup capacity. Only keep-*.db count as the 7 retained backups.
    for k in range(7):
        dst = os.path.join(bakdir, 'keep-%d.db' % k)
        shutil.copyfile(sample, dst)
    keep_files = sorted(f for f in os.listdir(bakdir)
                        if f.startswith('keep-') and f.endswith('.db'))
    steady_count = len(keep_files)
    steady = sum(os.path.getsize(os.path.join(bakdir, f)) for f in keep_files)
    part_name = 'catalog-protect-new.db.part'
    part = os.path.join(bakdir, part_name)
    shutil.copyfile(sample, part)
    peak_files = sorted(f for f in os.listdir(bakdir)
                        if (f.startswith('keep-') and f.endswith('.db')) or f == part_name)
    peak_count = len(peak_files)
    peak = sum(os.path.getsize(os.path.join(bakdir, f)) for f in peak_files)
    measure_files = sorted(f for f in os.listdir(bakdir)
                           if f.startswith(('cold-', 'hot-')) and f.endswith('.db'))
    print('6 retained backups: steady keep-*.db files=%d size=%d bytes (%.1f MiB); '
          'peak keep + actual .part files=%d size=%d bytes (%.1f MiB); '
          'measurement files NOT counted: cold-*/hot-* = %d'
          % (steady_count, steady, steady / 1048576.0,
             peak_count, peak, peak / 1048576.0, len(measure_files)))
    c.check('6a steady retained backups = exactly 7 files, all keep-*.db',
            steady_count == 7 and len(keep_files) == 7,
            'files=%s' % keep_files)
    c.check('6b peak = 7 kept + actual .part = exactly 8 files',
            peak_count == 8 and os.path.exists(part),
            'files=%s' % peak_files)
    c.check('6c measurement files (cold-*/hot-*) excluded: steady == 7*bsize, peak == 8*bsize',
            len(measure_files) == 6 and steady == 7 * bsize and peak == 8 * bsize,
            'measure_files=%d steady=%d (7*bsize=%d) peak=%d (8*bsize=%d)'
            % (len(measure_files), steady, 7 * bsize, peak, 8 * bsize))

    # ---- 7 startup latency increment estimate (T3 protect + T10 normal) ----
    avg_cold = sum(cold) / len(cold)
    avg_hot = sum(hot) / len(hot)
    one = avg_cold + qc_sec
    est = 2 * one
    print('7 latency: cold backup avg=%.3fs, hot avg=%.3fs, verify=%.3fs; '
          '1x(backup+verify)=%.3fs; T3+T10 estimate=%.3fs'
          % (avg_cold, avg_hot, qc_sec, one, est))
    if est > 10:
        print('   -> >10s line: must submit measured report + options for review (do not cancel backup)')
    elif est > 2:
        print('   -> >2s line: startup should show a "backing up database" status')
    else:
        print('   -> below 2s line on this synthetic library')

    c.check('1-6 measurements recorded', db_size > 0 and bsize > 0 and wal_size > 0,
            'db=%.1fMiB wal=%.2fMiB backup=%.1fMiB'
            % (db_size / 1048576.0, wal_size / 1048576.0, bsize / 1048576.0))
    print('NOTE: synthetic 50k library, local NTFS; real-library numbers must be re-measured '
          '(P-8 is a baseline, B1 acceptance re-runs it).')
    shutil.rmtree(libdir, ignore_errors=True)
    shutil.rmtree(bakdir, ignore_errors=True)
    return c.finish()


if __name__ == '__main__':
    sys.exit(main())
