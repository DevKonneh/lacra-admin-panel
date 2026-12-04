#!/usr/bin/env python3
"""
Read-only verification for the offline_submission recovery effort.

Answers three questions that must be settled BEFORE anyone is asked to
re-enter a record or before a queue entry is resolved:

  1. Does the confirmed duplicate (Laywon Quapourlee) exist in CMIS as BOTH a
     farmer AND the intended farm? A farmer without the intended farm is not a
     recoverable duplicate - the farm still needs to be captured.
  2. What does constraint UQ_2ef203cd... actually constrain? Which columns?
  3. For the 6 unresolved "duplicate" errors, does the real constraint could
     ever have fired, i.e. is the message even truthful?

Never writes. Output goes to reports/recovery/ (gitignored: PII).
"""
import json, os, sys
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


def show(title):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def q(cur, sql, params=None):
    cur.execute(sql, params or ())
    return cur.fetchall()


def main():
    os.makedirs(OUT, exist_ok=True)
    conn = connect()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    report = {}

    # ---------------------------------------------------------------
    # 1. The confirmed duplicate: farmer LACRA-14D5ECC4 + intended farm
    # ---------------------------------------------------------------
    show("1. CONFIRMED DUPLICATE - Laywon Quapourlee / LACRA-14D5ECC4")

    cur.execute(
        '''
        SELECT id, "farmerId", "firstName", "lastName", "phoneNumber",
               "nationalId", "identityStatus", "region", "district",
               "community", "enumeratorName", "createdAt"
        FROM farmer
        WHERE "farmerId" = %s
        ''',
        ("LACRA-14D5ECC4",),
    )
    farmer = cur.fetchone()
    if not farmer:
        print("  FARMER NOT FOUND for farmerId LACRA-14D5ECC4")
        report["farmer"] = None
    else:
        report["farmer"] = {k: (str(v) if v is not None else None) for k, v in farmer.items()}
        print(f"  farmer.id          : {farmer['id']}")
        print(f"  farmer.farmerId    : {farmer['farmerId']}")
        print(f"  name               : {farmer['firstName']} {farmer['lastName']}")
        print(f"  phone              : {farmer['phoneNumber']}")
        print(f"  nationalId         : {farmer['nationalId']}")
        print(f"  identityStatus     : {farmer['identityStatus']}")
        print(f"  region/district    : {farmer['region']} / {farmer['district']}")
        print(f"  community          : {farmer['community']}")
        print(f"  enumeratorName     : {farmer['enumeratorName']}")
        print(f"  createdAt          : {farmer['createdAt']}")

        # Farms belonging to this farmer. NOTE: farm name column is farm.name,
        # not "farmName" (that column only exists on offline_submission).
        cur.execute(
            '''
            SELECT id, name, "cropType", "totalAreaHa", "manualSizeInput",
                   "manualSizeUnit", "calculatedAreaHa",
                   "geometryStatus", "overlapsExistingFarm",
                   "boundaryReviewFlag", "ownershipType", "createdAt",
                   (location IS NOT NULL) AS has_geometry
            FROM farm
            WHERE "farmerId" = %s
            ORDER BY "createdAt"
            ''',
            (farmer["id"],),
        )
        farms = cur.fetchall()
        report["farms"] = [
            {k: (str(v) if v is not None else None) for k, v in f.items()} for f in farms
        ]
        print(f"\n  FARMS ON THIS FARMER: {len(farms)}")
        for f in farms:
            print(f"    - {f['name']!r} | crop={f['cropType']} | "
                  f"total={f['totalAreaHa']} | calc={f['calculatedAreaHa']} | "
                  f"geom={f['geometryStatus']} | has_geom={f['has_geometry']} | "
                  f"overlap={f['overlapsExistingFarm']} | review={f['boundaryReviewFlag']}")

        # The queue entry says the intended farm is "Quapourlee cocoa farm", Cocoa.
        wanted = "quapourlee cocoa farm"
        match = [f for f in farms if (f["name"] or "").strip().lower() == wanted]
        if match:
            m = match[0]
            print(f"\n  INTENDED FARM PRESENT: yes -> id={m['id']}")
            print(f"    name={m['name']!r} crop={m['cropType']} geom={m['geometryStatus']}")
            report["intended_farm_present"] = True
            report["intended_farm"] = {k: (str(v) if v is not None else None) for k, v in m.items()}
        else:
            print(f"\n  INTENDED FARM PRESENT: NO (no farm named {wanted!r})")
            report["intended_farm_present"] = False
            near = [f["name"] for f in farms]
            print(f"    farms actually present: {near}")

        # Qualifying rule set - is this farmer+farm actually countable in CMIS?
        cur.execute(
            '''
            SELECT COUNT(*) AS qualifying
            FROM farm f
            JOIN farmer fa ON fa.id = f."farmerId"
            WHERE fa."farmerId" = %s
              AND COALESCE(fa."isActive", true) = true
              AND fa.consent = true
              AND f."geometryStatus" = 'Valid'
              AND f."cropType" IS NOT NULL AND btrim(f."cropType") <> ''
              AND f."calculatedAreaHa" >= 0.05
              AND f."totalAreaHa" IS NOT NULL
              AND COALESCE(f."overlapsExistingFarm", false) = false
              AND COALESCE(f."boundaryReviewFlag", false) = false
            ''',
            ("LACRA-14D5ECC4",),
        )
        qual = cur.fetchone()["qualifying"]
        print(f"\n  QUALIFYING FARMS for this farmer (counted in CMIS): {qual}")
        report["qualifying_farms"] = qual

    # ---------------------------------------------------------------
    # 2. What does UQ_2ef203cd12f4dba51f7c5... actually constrain?
    # ---------------------------------------------------------------
    show("2. THE DUPLICATE CONSTRAINT - UQ_2ef203cd12f4dba51f7c5...")

    cur.callproc  # noqa - keep linters quiet
    cur.execute(
        '''
        SELECT c.conname,
               c.contype,
               pg_get_constraintdef(c.oid) AS definition,
               n.nspname AS schema,
               t.relname AS "table"
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE c.conname LIKE 'UQ_2ef203cd%%'
        ''',
    )
    cons = cur.fetchall()
    if cons:
        for c in cons:
            print(f"  name       : {c['conname']}")
            print(f"  table      : {c['schema']}.{c['table']}")
            print(f"  type       : {c['contype']} (u = unique constraint)")
            print(f"  definition : {c['definition']}")
        report["constraint"] = [
            {k: (str(v) if v is not None else None) for k, v in c.items()} for c in cons
        ]
    else:
        print("  NOT FOUND by that prefix. Dumping every unique constraint on")
        print("  tables whose name relates to farmer/farm:")
        cur.execute(
            '''
            SELECT c.conname, t.relname AS "table",
                   pg_get_constraintdef(c.oid) AS definition
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE c.contype = 'u'
              AND (t.relname ILIKE '%%farmer%%' OR t.relname ILIKE '%%farm%%')
            ORDER BY t.relname, c.conname
            ''',
        )
        for c in cur.fetchall():
            print(f"  {c['table']}.{c['conname']}: {c['definition']}")
        report["constraint"] = None

    # ---------------------------------------------------------------
    # 3. Are the 6 unresolved "duplicate" errors even possible?
    # ---------------------------------------------------------------
    show("3. THE 6 UNVERIFIED DUPLICATE ERRORS")

    cur.execute(
        '''
        SELECT "clientId", "inspectorName", "displayName", "phoneNumber",
               "region", "district", "farmName", "cropType",
               "retryCount", "lastError", "capturedAt", status
        FROM offline_submission
        WHERE "lastError" ILIKE '%%already exists%%'
           OR "lastError" ILIKE '%%duplicate key%%'
           OR "lastError" ILIKE '%%unique constraint%%'
        ORDER BY "retryCount" DESC
        ''',
    )
    dups = cur.fetchall()
    print(f"  rows with a duplicate-ish error: {len(dups)}\n")

    checked = []
    for d in dups:
        name = (d["displayName"] or "").strip()
        phone = (d["phoneNumber"] or "").strip()
        farmerid_hit = None

        # Try to locate the farmer by the phone number carried in the queue row.
        if phone:
            norm = "".join(ch for ch in phone if ch.isdigit())
            cur.execute(
                '''
                SELECT "farmerId", "firstName", "lastName", "phoneNumber", "createdAt"
                FROM farmer
                WHERE regexp_replace(COALESCE("phoneNumber", ''), '[^0-9]', '', 'g') = %s
                   OR regexp_replace(COALESCE("phoneNumber", ''), '[^0-9]', '', 'g')
                      LIKE %s
                ORDER BY "createdAt" DESC
                LIMIT 3
                ''',
                (norm, "%" + norm[-9:]),
            )
            rows = cur.fetchall()
        else:
            rows = []

        if rows:
            farmerid_hit = [dict(r) for r in rows]

        note = "FOUND by phone" if rows else "NOT FOUND by phone"
        print(f"  {name!r:34} phone={phone or '(none)':16} retries={d['retryCount']:<3} -> {note}")
        if rows:
            for r in rows:
                print(f"      -> {r['farmerId']} {r['firstName']} {r['lastName']} ({r['createdAt']})")
        checked.append({
            "clientId": d["clientId"],
            "displayName": name,
            "phoneNumber": phone,
            "region": d["region"],
            "district": d["district"],
            "farmName": d["farmName"],
            "cropType": d["cropType"],
            "retryCount": d["retryCount"],
            "lastError": d["lastError"],
            "status": d["status"],
            "capturedAt": str(d["capturedAt"]),
            "farmer_found_by_phone": bool(rows),
            "farmer_matches": [
                {k: (str(v) if v is not None else None) for k, v in r.items()} for r in rows
            ],
        })

    report["duplicate_errors"] = checked

    path = os.path.join(OUT, "duplicate_verification.json")
    with open(path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\nWROTE {path}")

    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
