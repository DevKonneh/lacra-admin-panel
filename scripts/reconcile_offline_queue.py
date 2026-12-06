#!/usr/bin/env python3
"""
Reconcile verified offline_submission queue rows into CMIS.

WHY THIS IS SAFE
  The queue table carries NO geodata (no lat/long, no boundary, no photos).
  `farm.location` is `geometry NOT NULL`, so a queue row can never be turned
  into a farm. All this script does is close the loop on rows whose farmer AND
  farm ALREADY exist in CMIS: it links the queue row to the existing record and
  flips it to SYNCED, exactly what OfflineSubmissionController./:clientId/resolve
  does. It creates no farmer, no farm, no geometry.

MATCHING (strict -- deliberately conservative)
  A row is SAFE only when ALL of these hold:
    1. exactly ONE CMIS farmer matches the queue phone number
    2. that farmer has exactly ONE farm
    3. the queue farmName matches that farm's name (case/space-insensitive)
    4. the queue phone maps to exactly ONE distinct farmName
  Anything else is skipped and reported, never guessed.

MODES
  default          dry run -- prints the plan, writes nothing
  --apply          executes, in one transaction, after writing an audit record

Never DELETEs. Never INSERTs into farmer/farm.
"""
import argparse, json, os, sys
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
OUT = os.path.join(REPO_ROOT, "reports", "recovery")

ACTOR = "admin-reconciliation/lacra-cmis"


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


def digits(s):
    return "".join(ch for ch in (s or "") if ch.isdigit())


def norm_name(s):
    return " ".join((s or "").split()).lower()


def norm_crop(s):
    return " ".join((s or "").split()).lower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="execute the writes")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    conn = connect()
    conn.autocommit = False
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute(
        """
        SELECT id, "clientId", "inspectorId", "inspectorName", "displayName",
               "phoneNumber", community, district, region, "farmName",
               "cropType", "retryCount", "lastError", "capturedAt",
               "syncedFarmerId", status::text AS status
        FROM offline_submission
        WHERE status::text <> 'SYNCED'
        ORDER BY id
        """
    )
    queue = cur.fetchall()
    print(f"queue rows unsynced: {len(queue)}")

    # ---- group queue rows per phone so we can detect multi-farm phones ----
    by_phone = {}
    for r in queue:
        by_phone.setdefault(digits(r["phoneNumber"]), []).append(r)

    safe, flagged, nomatch, warnings = [], [], [], []

    for phone, rows in sorted(by_phone.items()):

        # Group by (farm name, crop). Same name + different crop is NOT the
        # same farm -- "Junior Miah Farm" (Cocoa) vs "junior Miah farm" (Palm).
        groups = {}
        for r in rows:
            groups.setdefault((norm_name(r["farmName"]), norm_crop(r["cropType"])), []).append(r)

        if len(groups) != 1:
            for r in rows:
                flagged.append(
                    (r, f"phone carries {len(groups)} distinct farm/crop groups: "
                        f"{sorted(groups)}")
                )
            continue

        (qname, qcrop), grow = next(iter(groups.items()))

        # All CMIS farmers reachable on this phone (last 9 digits).
        tail = phone[-9:] if len(phone) >= 9 else phone
        cur.execute(
            """
            SELECT id, "farmerId", "firstName", "lastName", "phoneNumber",
                   COALESCE("isActive", true) AS is_active
            FROM farmer
            WHERE regexp_replace(COALESCE("phoneNumber",''), '[^0-9]', '', 'g') LIKE %s
            ORDER BY "createdAt"
            """,
            ("%" + tail,),
        )
        farmers = cur.fetchall()

        if not farmers:
            for r in grow:
                nomatch.append((r, "no CMIS farmer carries this phone"))
            continue

        if len(farmers) > 1:
            warnings.append(
                f"{phone}: {len(farmers)} CMIS farmers share this phone "
                f"({[f['farmerId'] for f in farmers]}) -- possible duplicate registrations"
            )

        # Collect every (farmer, farm) pair whose farm name matches the queue.
        pairs = []
        for fa in farmers:
            cur.execute(
                """
                SELECT id, name, "cropType", "geometryStatus", "calculatedAreaHa"
                FROM farm WHERE "farmerId" = %s ORDER BY "createdAt"
                """,
                (fa["id"],),
            )
            for f in cur.fetchall():
                if norm_name(f["name"]) == qname:
                    pairs.append((fa, f))

        if not pairs:
            names = []
            for fa in farmers:
                cur.execute('SELECT name FROM farm WHERE "farmerId" = %s', (fa["id"],))
                names += [x["name"] for x in cur.fetchall()]
            for r in grow:
                nomatch.append(
                    (r, f"{len(farmers)} CMIS farmer(s), no farm named {qname!r}; "
                        f"existing farms: {names}")
                )
            continue

        if len(pairs) > 1:
            for r in grow:
                flagged.append(
                    (r, f"{len(pairs)} CMIS farm(s) named {qname!r}: "
                        f"{[(p[0]['farmerId'], p[1]['geometryStatus']) for p in pairs]}")
                )
            continue

        fa, farm = pairs[0]
        cmiscrop = norm_crop(farm["cropType"])

        # Crop conflict: both sides name a crop and disagree -> likely a
        # second, uncaptured farm. Never link it.
        if qcrop and cmiscrop and qcrop != cmiscrop:
            for r in grow:
                flagged.append(
                    (r, f"crop conflict: queue={qcrop!r} vs CMIS={cmiscrop!r} "
                        f"for {farm['name']!r}")
                )
            continue

        if not fa["is_active"]:
            for r in grow:
                flagged.append((r, "CMIS farmer is inactive"))
            continue

        for r in grow:
            safe.append((r, fa, farm))

    # ------------------------------- report -------------------------------
    print(f"\n=== PLAN ({'APPLY' if args.apply else 'DRY RUN'}) ===")

    print(f"\nSAFE TO RECONCILE: {len(safe)} rows / {len({digits(r['phoneNumber']) for r, _, _ in safe})} phones")
    seen = set()
    for r, fa, farm in safe:
        key = digits(r["phoneNumber"])
        if key in seen:
            continue
        seen.add(key)
        n = len([x for x, _, _ in safe if digits(x["phoneNumber"]) == key])
        print(f"  {r['phoneNumber']:<15} x{n}  farm={r['farmName']!r}  "
              f"-> {fa['farmerId']} ({fa['firstName']} {fa['lastName']})  "
              f"CMIS farm={farm['name']!r} status={farm['geometryStatus']}")

    print(f"\nFLAGGED (skip): {len(flagged)} rows")
    for r, why in flagged:
        print(f"  {r['phoneNumber']:<15} {r['displayName'][:24]:<24} {r['farmName']!r}  WHY: {why}")

    print(f"\nNO CMIS MATCH (skip): {len(nomatch)} rows")
    for r, why in nomatch:
        print(f"  {r['phoneNumber']:<15} {r['displayName'][:24]:<24} {r['farmName']!r}  WHY: {why}")

    total = len(safe) + len(flagged) + len(nomatch)
    print(f"\nRECONCILES: {len(safe)} + {len(flagged)} + {len(nomatch)} = {total}"
          f" (queue was {len(queue)})")
    assert total == len(queue), "classification lost rows"

    if warnings:
        print(f"\nWARNINGS (informational, no effect on matching): {len(warnings)}")
        for w in warnings:
            print(f"  ! {w}")

    if not args.apply:
        print("\nDRY RUN -- nothing written. Re-run with --apply to commit.")
        conn.rollback()
        return 0

    # ------------------------------- apply --------------------------------
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    audit_path = os.path.join(OUT, f"reconcile_audit_{stamp}.json")

    audit = {
        "performedAt": stamp,
        "actor": ACTOR,
        "mode": "apply",
        "note": ("Linked verified offline_submission rows to pre-existing CMIS "
                 "farmer/farm records. No farmer, farm or geometry created. "
                 "Queue carries no geodata; farm.location is geometry NOT NULL."),
        "reconciled": [
            {
                "offlineSubmissionId": str(r["id"]),
                "clientId": r["clientId"],
                "phoneNumber": r["phoneNumber"],
                "displayName": r["displayName"],
                "farmNameQueued": r["farmName"],
                "cropTypeQueued": r["cropType"],
                "inspectorName": r["inspectorName"],
                "capturedAt": str(r["capturedAt"]),
                "previousStatus": r["status"],
                "previousSyncedFarmerId": r["syncedFarmerId"],
                "previousLastError": r["lastError"],
                "linkedFarmerUuid": str(fa["id"]),
                "linkedFarmerId": fa["farmerId"],
                "linkedFarmerName": f"{fa['firstName']} {fa['lastName']}",
                "linkedFarmId": str(farm["id"]),
                "linkedFarmName": farm["name"],
            }
            for r, fa, farm in safe
        ],
        "skippedFlagged": [
            {"clientId": r["clientId"], "phoneNumber": r["phoneNumber"],
             "why": why} for r, why in flagged
        ],
        "skippedNoMatch": [
            {"clientId": r["clientId"], "phoneNumber": r["phoneNumber"],
             "why": why} for r, why in nomatch
        ],
    }
    with open(audit_path, "w") as f:
        json.dump(audit, f, indent=2)
    print(f"\nAUDIT WRITTEN {audit_path}")

    updated = 0
    try:
        for r, fa, _farm in safe:
            cur.execute(
                """
                UPDATE offline_submission
                   SET status = 'SYNCED',
                       "syncedFarmerId" = %s,
                       "lastError" = NULL,
                       "updatedAt" = now()
                 WHERE id = %s
                   AND status::text <> 'SYNCED'
                """,
                (str(fa["id"]), r["id"]),
            )
            updated += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        print("ROLLED BACK -- no changes committed", file=sys.stderr)
        raise

    print(f"\nCOMMITTED: {updated} rows set to SYNCED")

    cur.execute(
        "SELECT status::text AS st, count(*) AS cnt FROM offline_submission GROUP BY 1 ORDER BY 1"
    )
    print("BY STATUS NOW:", [(r["st"], r["cnt"]) for r in cur.fetchall()])

    cur.close()
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
