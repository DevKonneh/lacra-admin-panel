#!/usr/bin/env python3
"""
Back up and classify the stuck offline_submission queue.

READ-ONLY against the queue table: it never UPDATEs or DELETEs a row.
Writes a JSON backup and a markdown report into reports/ (gitignored: PII).
"""
import json, os, sys
from datetime import date
import psycopg2
import psycopg2.extras

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
OUT = os.path.join(REPO_ROOT, "reports", "recovery")


def load_env(path):
    env = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def connect():
    e = load_env(ENV)
    return psycopg2.connect(
        host=e["DB_HOST"], port=e.get("DB_PORT", "5432"), dbname=e["DB_NAME"],
        user=e["DB_USER"], password=e["DB_PASSWORD"],
        sslmode="require", connect_timeout=25,
    )


def classify(err, status):
    """Bucket an error string. Ordered: most actionable first."""
    s = (err or "").lower()
    if not s:
        return "no_error_recorded"
    if "too large" in s or "photos/documents" in s:
        return "oversized_media"
    if "already exists" in s or "duplicate key" in s or "unique constraint" in s:
        return "duplicate_record"
    if "can't reach" in s or "cannot reach" in s or "network" in s or "socket" in s or "timeout" in s:
        return "network_unreachable"
    return "other"


def main():
    os.makedirs(OUT, exist_ok=True)
    conn = connect()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute('SELECT * FROM offline_submission ORDER BY "capturedAt"')
    rows = cur.fetchall()

    # --- backup: byte-for-byte JSON of every row, all columns ---
    backup = os.path.join(OUT, f"offline_queue_backup_{date.today()}.json")
    with open(backup, "w") as f:
        json.dump([{k: (str(v) if v is not None else None) for k, v in r.items()} for r in rows],
                  f, indent=2)
    print(f"BACKUP_WRITTEN {backup} rows={len(rows)}")

    # --- classification ---
    buckets = {}
    for r in rows:
        b = classify(r.get("lastError"), r.get("status"))
        buckets.setdefault(b, []).append(r)
    print("\nCLASSIFICATION")
    for k in sorted(buckets, key=lambda x: -len(buckets[x])):
        print(f"  {k:<22} {len(buckets[k])}")

    # --- is the real payload in this table at all? ---
    cols = set(rows[0].keys()) if rows else set()
    blob_cols = {c for c in cols if any(t in c.lower() for t in ("photo", "document", "geometry", "location", "image", "file"))}
    print(f"\nPAYLOAD COLUMNS (geometry/photo/document) present: {sorted(blob_cols) or 'NONE'}")
    print(f"ALL COLUMNS: {sorted(cols)}")

    conn.close()
    return buckets, rows


if __name__ == "__main__":
    main()
