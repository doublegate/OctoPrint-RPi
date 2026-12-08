"""Task 5: SQLite PrintHistory (500 & 5000 rows) & FilamentStore (50 rows) Benchmarks + EXPLAIN QUERY PLAN."""

import json
import os
import shutil
import sqlite3
import statistics
import sys
import threading
import time
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")
sys.path.insert(0, str(WT))
sys.path.insert(0, str(SCRATCH_VP4))

from bench_helpers import populate_filaments, populate_history_db
from web.service.filament import FilamentStore
from web.service.history import PrintHistory


def percentile(vals, pct):
    s = sorted(vals)
    k = (len(s) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def summarize(samples_ms):
    return {
        "n": len(samples_ms),
        "min_ms": round(min(samples_ms), 4),
        "median_ms": round(statistics.median(samples_ms), 4),
        "mean_ms": round(statistics.mean(samples_ms), 4),
        "p95_ms": round(percentile(samples_ms, 95), 4),
        "max_ms": round(max(samples_ms), 4),
    }


def time_op(fn, iters=100, warmup=5):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(iters):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return summarize(samples)


def explain_all_queries(history_db_path: Path, filament_db_path: Path):
    """Run EXPLAIN QUERY PLAN on every SQL query used in history.py and filament.py."""
    h_conn = sqlite3.connect(str(history_db_path))
    f_conn = sqlite3.connect(str(filament_db_path))

    history_queries = [
        ("get_history(printer_index=None, limit=50)",
         "SELECT id, filename, printer_index, status, started_at, finished_at, duration_sec, progress, failure_reason, task_id, archive_relpath, archive_size, preview_url FROM print_history ORDER BY id DESC LIMIT 50 OFFSET 0", ()),
        ("get_history(printer_index=0, limit=50) [DEFAULT API]",
         "SELECT id, filename, printer_index, status, started_at, finished_at, duration_sec, progress, failure_reason, task_id, archive_relpath, archive_size, preview_url FROM print_history WHERE printer_index=? OR printer_index IS NULL ORDER BY CASE WHEN printer_index IS NULL THEN 1 ELSE 0 END, id DESC LIMIT 50 OFFSET 0", (0,)),
        ("get_count(printer_index=None)",
         "SELECT COUNT(*) FROM print_history", ()),
        ("get_count(printer_index=0) [DEFAULT API]",
         "SELECT COUNT(*) FROM print_history WHERE printer_index=? OR printer_index IS NULL", (0,)),
        ("get_entry(id)",
         "SELECT id, filename, printer_index, status, started_at, finished_at, duration_sec, progress, failure_reason, task_id, archive_relpath, archive_size, preview_url FROM print_history WHERE id=?", (250,)),
        ("_select_existing_task_row(printer_index=0)",
         "SELECT id, status, archive_relpath, archive_size, preview_url, printer_index FROM print_history WHERE task_id=? AND (printer_index=? OR printer_index IS NULL) ORDER BY CASE WHEN printer_index IS NULL THEN 1 ELSE 0 END, id DESC LIMIT 1", ("task-000100", 0)),
        ("_batch_archive_fallbacks(10 task_ids)",
         "SELECT task_id, archive_relpath, archive_size, printer_index FROM print_history WHERE task_id IN (?,?,?,?,?,?,?,?,?,?) AND archive_relpath IS NOT NULL AND archive_relpath != '' ORDER BY CASE WHEN printer_index IS NULL THEN 1 ELSE 0 END, id DESC",
         tuple(f"task-{i:06d}" for i in range(10))),
        ("_prune: DELETE by started_at cutoff",
         "DELETE FROM print_history WHERE started_at < ? AND status != 'started'", ("2026-01-01T00:00:00",)),
        ("_prune: DELETE excess max_entries (NOT IN subquery)",
         "DELETE FROM print_history WHERE status != 'started' AND id NOT IN (SELECT id FROM print_history ORDER BY id DESC LIMIT ?)", (500,)),
        ("_delete_unreferenced_archives: SELECT DISTINCT archive_relpath",
         "SELECT DISTINCT archive_relpath FROM print_history WHERE archive_relpath IS NOT NULL AND archive_relpath != ''", ()),
        ("record_start: find orphan started rows (printer_index=0)",
         "SELECT id, started_at FROM print_history WHERE status='started' AND printer_index=?", (0,)),
        ("record_start: find orphan started rows (printer_index=None)",
         "SELECT id, started_at FROM print_history WHERE status='started'", ()),
        ("_find_active: by task_id + printer_index",
         "SELECT * FROM print_history WHERE status='started' AND task_id=? AND printer_index=? ORDER BY id DESC LIMIT 1", ("task-000100", 0)),
        ("_find_active: by filename + printer_index",
         "SELECT * FROM print_history WHERE status='started' AND filename=? AND printer_index=? ORDER BY id DESC LIMIT 1", ("bench_part_0100.gcode", 0)),
        ("_find_active: fallback any active (printer_index=None)",
         "SELECT * FROM print_history WHERE status='started' ORDER BY id DESC LIMIT 1", ()),
        ("has_active_entry(printer_index=0)",
         "SELECT 1 FROM print_history WHERE status='started' AND printer_index=? LIMIT 1", (0,)),
        ("clear(printer_index=0)",
         "DELETE FROM print_history WHERE printer_index=? OR printer_index IS NULL", (0,)),
    ]

    filament_queries = [
        ("FilamentStore.list_all", "SELECT * FROM filaments ORDER BY id ASC", ()),
        ("FilamentStore.get(id)", "SELECT * FROM filaments WHERE id = ?", (10,)),
        ("FilamentStore.delete(id)", "DELETE FROM filaments WHERE id = ?", (9999,)),
    ]

    plans = {"history": [], "filament": []}
    for label, sql, params in history_queries:
        rows = h_conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
        plans["history"].append({
            "query": label,
            "plan": [r[3] for r in rows],
        })
    for label, sql, params in filament_queries:
        rows = f_conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
        plans["filament"].append({
            "query": label,
            "plan": [r[3] for r in rows],
        })

    # Inspect indexes & pragmas
    pragmas = {}
    for name, conn in [("history", h_conn), ("filament", f_conn)]:
        p = {}
        for pr in ("journal_mode", "synchronous", "page_size", "cache_size", "wal_autocheckpoint", "auto_vacuum", "busy_timeout", "user_version", "foreign_keys"):
            p[pr] = conn.execute(f"PRAGMA {pr}").fetchone()[0]
        p["indexes"] = [
            {"name": r[1], "unique": r[2], "cols": [c[2] for c in conn.execute(f"PRAGMA index_info({r[1]})").fetchall()]}
            for r in conn.execute("PRAGMA index_list(print_history)" if name == "history" else "PRAGMA index_list(filaments)").fetchall()
        ]
        pragmas[name] = p

    h_conn.close()
    f_conn.close()
    return plans, pragmas


def bench_history_scale(num_rows: int):
    base_dir = SCRATCH_VP4 / f"sqlite_bench_{num_rows}"
    if base_dir.exists():
        shutil.rmtree(base_dir)
    base_dir.mkdir(parents=True)
    db_path = base_dir / "history.db"

    # Use high max_entries during read benchmarks so record_start/prune don't immediately wipe rows
    hist = PrintHistory(db_path=str(db_path), retention_days=90, max_entries=num_rows + 1000, printer_index=0)
    populate_history_db(hist, num_rows=num_rows, with_archives=50, printer_count=2)

    # Check DB and WAL file sizes after initial load
    wal_path = Path(str(db_path) + "-wal")
    sizes_after_load = {
        "db_kib": round(db_path.stat().st_size / 1024, 1),
        "wal_kib": round(wal_path.stat().st_size / 1024, 1) if wal_path.exists() else 0.0,
    }

    res = {"num_rows": num_rows, "sizes_after_load": sizes_after_load, "ops": {}}

    # Read benchmarks
    res["ops"]["list_entries_limit50_all"] = time_op(lambda: hist.list_entries(limit=50), iters=200)
    res["ops"]["get_history_limit50_printer0"] = time_op(lambda: hist.get_history(limit=50, printer_index=0), iters=200)
    res["ops"]["get_history_limit500_all"] = time_op(lambda: hist.get_history(limit=500, printer_index=None), iters=60)
    res["ops"]["get_count_printer0"] = time_op(lambda: hist.get_count(printer_index=0), iters=300)
    res["ops"]["get_count_all"] = time_op(lambda: hist.get_count(printer_index=None), iters=300)
    res["ops"]["get_entry_by_id"] = time_op(lambda: hist.get_entry(num_rows // 2), iters=300)

    # Isolate filesystem realpath/exists overhead inside _decorate_entry by testing rows WITHOUT archive_relpath
    res["ops"]["get_history_offset100_limit50_no_archives"] = time_op(
        lambda: hist.get_history(limit=50, offset=100, printer_index=0), iters=200
    )

    # Write benchmarks: record_start + record_finish (50 cycles)
    # Note: record_start spawns a background 'history-prune' thread on EVERY call!
    # Measure synchronous part AND wait briefly or disable auto-prune thread for clean write timing,
    # AND separately measure _prune() directly!
    orig_thread = threading.Thread
    spawned_threads = []

    def tracking_thread(*args, **kwargs):
        t = orig_thread(*args, **kwargs)
        spawned_threads.append(t)
        return t

    start_samples = []
    finish_samples = []
    wal_before_writes = wal_path.stat().st_size if wal_path.exists() else 0
    for i in range(50):
        tid = f"bench-write-{num_rows}-{i}"
        t0 = time.perf_counter()
        row_id = hist.record_start(f"write_test_{i}.gcode", task_id=tid)
        start_samples.append((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        hist.record_finish(filename=f"write_test_{i}.gcode", progress=100, task_id=tid)
        finish_samples.append((time.perf_counter() - t0) * 1000)

    # Wait briefly for background history-prune threads to settle
    time.sleep(0.3)
    wal_after_writes = wal_path.stat().st_size if wal_path.exists() else 0

    res["ops"]["record_start_50x"] = summarize(start_samples)
    res["ops"]["record_finish_50x"] = summarize(finish_samples)
    res["wal_growth_after_50_start_finish_kib"] = round((wal_after_writes - wal_before_writes) / 1024, 1)

    # Measure _prune() explicitly (no-op prune + prune that trims 50 excess rows)
    hist._max_entries = num_rows + 500
    res["ops"]["prune_noop"] = time_op(lambda: hist._prune(), iters=50, warmup=2)

    # Prune trimming 50 rows
    hist._max_entries = num_rows
    t0 = time.perf_counter()
    hist._prune()
    res["ops"]["prune_trim_50_rows_ms"] = round((time.perf_counter() - t0) * 1000, 4)

    # Check actual runtime PRAGMAs on the live PrintHistory connection
    with hist._connect() as conn:
        res["live_pragmas"] = {
            pr: conn.execute(f"PRAGMA {pr}").fetchone()[0]
            for pr in ("journal_mode", "synchronous", "page_size", "cache_size", "wal_autocheckpoint", "busy_timeout", "user_version", "foreign_keys")
        }

    hist.close()
    return res, db_path


def bench_filaments():
    base_dir = SCRATCH_VP4 / "sqlite_bench_filaments"
    if base_dir.exists():
        shutil.rmtree(base_dir)
    base_dir.mkdir(parents=True)
    db_path = base_dir / "filament.db"

    store = FilamentStore(db_path=str(db_path))
    populate_filaments(store, total=50)

    res = {"num_profiles": 50, "ops": {}}
    res["ops"]["list_all_50"] = time_op(lambda: store.list_all(), iters=300)
    res["ops"]["get_by_id"] = time_op(lambda: store.get(25), iters=300)

    create_samples = []
    delete_samples = []
    for i in range(50):
        t0 = time.perf_counter()
        created = store.create({
            "name": f"Temp Bench {i}",
            "brand": "Bench",
            "material": "PLA",
            "nozzle_temp_other_layer": 215,
            "bed_temp_other_layer": 60,
        })
        create_samples.append((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        store.delete(created["id"])
        delete_samples.append((time.perf_counter() - t0) * 1000)

    res["ops"]["create_50x"] = summarize(create_samples)
    res["ops"]["delete_50x"] = summarize(delete_samples)
    with store._connect() as conn:
        res["live_pragmas"] = {
            pr: conn.execute(f"PRAGMA {pr}").fetchone()[0]
            for pr in ("journal_mode", "synchronous", "page_size", "cache_size", "wal_autocheckpoint", "busy_timeout", "user_version", "foreign_keys")
        }
    store.close()
    return res, db_path


def main():
    print("Benchmarking PrintHistory (500 rows)...", flush=True)
    h500, h500_db = bench_history_scale(500)
    print("Benchmarking PrintHistory (5000 rows)...", flush=True)
    h5000, h5000_db = bench_history_scale(5000)
    print("Benchmarking FilamentStore (50 profiles)...", flush=True)
    f50, f50_db = bench_filaments()
    print("Running EXPLAIN QUERY PLAN on all queries...", flush=True)
    plans, pragmas = explain_all_queries(h5000_db, f50_db)

    results = {
        "history_500": h500,
        "history_5000": h5000,
        "filament_50": f50,
        "explain_query_plans": plans,
        "disk_pragmas_and_indexes": pragmas,
    }
    out_path = SCRATCH_VP4 / "sqlite_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"Saved {out_path}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
