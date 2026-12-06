#!/usr/bin/env python3
"""
Option D: export the offline_submission rows that could NOT be reconciled, so a
field supervisor can chase each one with the inspector who owns the handset.

READ-ONLY against the database. Writes CSV + a supervisor briefing into
reports/recovery/ (gitignored: it carries farmer names and phone numbers).

Each row is given a plain-language diagnosis so nobody has to guess why it is
still stuck, and a concrete next action.
"""
import argparse, csv, os, sys
from datetime import datetime, timezone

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


def digits(s):
    return "".join(ch for ch in (s or "") if ch.isdigit())


def norm(s):
    return " ".join((s or "").split()).lower()


def diagnose(rows, farmers, farms_by_farmer):
    """Return (reason, action) for a group of queue rows on one phone."""
    names = {(norm(r["farmName"]), norm(r["cropType"])) for r in rows}

    if len(names) > 1:
        return ("TWO OR MORE DIFFERENT FARMS on this phone in the queue: "
                + ", ".join(f"{n} ({c or 'no crop'})" for n, c in sorted(names)),
                "Only some of these farms are in CMIS. Re-capture the missing "
                "farm(s) on the handset with full boundary + photos.")

    if not farmers:
        return ("NO FARMER WITH THIS PHONE EXISTS IN CMIS",
                "This registration never reached CMIS. Re-capture the farmer "
                "and farm on the handset (boundary + ID + photos), or enter "
                "them in the admin portal.")

    qname, qcrop = next(iter(names))

    if len(farmers) > 1:
        return (f"{len(farmers)} CMIS FARMERS SHARE THIS PHONE: "
                + ", ".join(f["farmerId"] for f in farmers),
                "Check for a duplicate farmer registration in CMIS before "
                "recapturing. Merge/close the duplicate, then re-capture.")

    fa = farmers[0]
    farms = farms_by_farmer[fa["id"]]
    same_name = [f for f in farms if norm(f["name"]) == qname]

    if not same_name:
        return (f"FARMER IS IN CMIS ({fa['farmerId']}) BUT THE QUEUED FARM IS NOT. "
                f"CMIS has: {[f['name'] for f in farms]}",
                "The farmer synced but this farm did not. Re-capture THIS farm "
                "on the handset, or add it in the admin portal against the "
                "existing farmer.")

    f = same_name[0]
    if qcrop and norm(f["cropType"]) and qcrop != norm(f["cropType"]):
        return (f"CROP MISMATCH: queue says {qcrop!r}, CMIS has {f['cropType']!r}",
                "Possible second farm on the same holding. Confirm with the "
                "inspector, then re-capture the missing crop's farm.")

    return ("UNCLASSIFIED", "Review manually.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    conn = connect()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute(
        """
        SELECT id, "clientId", "inspectorId", "inspectorName", "displayName",
               "phoneNumber", community, district, region, "farmName",
               "cropType", "retryCount", "lastError", "capturedAt",
               "appVersionName", "appVersionCode", status::text AS status
        FROM offline_submission
        WHERE status::text <> 'SYNCED'
        ORDER BY "inspectorName", "phoneNumber", "capturedAt"
        """
    )
    queue = cur.fetchall()
    if not queue:
        print("Nothing unsynced. Nothing to export.")
        return 0

    by_phone = {}
    for r in queue:
        by_phone.setdefault(digits(r["phoneNumber"]), []).append(r)

    out_rows = []
    for phone, rows in by_phone.items():
        tail = phone[-9:] if len(phone) >= 9 else phone
        cur.execute(
            """
            SELECT id, "farmerId", "firstName", "lastName"
            FROM farmer
            WHERE regexp_replace(COALESCE("phoneNumber",''), '[^0-9]', '', 'g') LIKE %s
            ORDER BY "createdAt"
            """,
            ("%" + tail,),
        )
        farmers = cur.fetchall()

        farms_by_farmer = {}
        for fa in farmers:
            cur.execute('SELECT id, name, "cropType" FROM farm WHERE "farmerId" = %s',
                        (fa["id"],))
            farms_by_farmer[fa["id"]] = cur.fetchall()

        reason, action = diagnose(rows, farmers, farms_by_farmer)

        for r in rows:
            out_rows.append({
                "inspector": r["inspectorName"] or "",
                "farmer_name": r["displayName"] or "",
                "phone": r["phoneNumber"] or "",
                "farm_name": r["farmName"] or "",
                "crop": r["cropType"] or "",
                "county_region": r["region"] or "",
                "district": r["district"] or "",
                "community": r["community"] or "",
                "captured_at": r["capturedAt"],
                "queue_status": r["status"],
                "retries": r["retryCount"],
                "last_error": (r["lastError"] or "").replace("\n", " ")[:200],
                "app_version": f'{r["appVersionName"] or "?"}+{r["appVersionCode"] or "?"}',
                "client_id": r["clientId"],
                "diagnosis": reason,
                "next_action": action,
            })

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    csv_path = args.out or os.path.join(OUT, f"supervisor_queue_{stamp}.csv")
    cols = list(out_rows[0].keys())
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out_rows)

    # ---- supervisor briefing (plain text, grouped by inspector) ----
    brief_path = os.path.join(OUT, f"supervisor_brief_{stamp}.txt")
    by_insp = {}
    for row in out_rows:
        by_insp.setdefault(row["inspector"] or "(unknown)", []).append(row)

    with open(brief_path, "w") as f:
        f.write("LACRA CMIS - OFFLINE SUBMISSIONS THAT DID NOT REACH CMIS\n")
        f.write(f"Generated {stamp}\n")
        f.write(f"{len(out_rows)} queue entries / {len(by_insp)} inspectors\n\n")
        f.write("WHAT THIS IS\n")
        f.write("  These registrations were captured on handsets but never became\n")
        f.write("  CMIS records. They exist ONLY on the phones. They are NOT safe to\n")
        f.write("  delete: do not uninstall or wipe the app on these handsets until\n")
        f.write("  each item below is confirmed in CMIS.\n\n")
        f.write("-" * 74 + "\n")
        for insp, rows in sorted(by_insp.items()):
            f.write(f"\nINSPECTOR: {insp}   ({len(rows)} item(s))\n")
            seen = set()
            for r in rows:
                key = (r["phone"], r["farm_name"])
                if key in seen:
                    continue
                seen.add(key)
                n = len([x for x in rows if (x["phone"], x["farm_name"]) == key])
                f.write(f"\n  * {r['farmer_name']}   {r['phone']}\n")
                f.write(f"    farm      : {r['farm_name']}  ({r['crop'] or 'crop unknown'})\n")
                f.write(f"    location  : {r['community']}, {r['district']}, {r['county_region']}\n")
                f.write(f"    captured  : {r['captured_at']}   queue={r['queue_status']} retries={r['retries']}\n")
                f.write(f"    copies    : {n} on the handset\n")
                f.write(f"    WHY STUCK : {r['diagnosis']}\n")
                f.write(f"    DO THIS   : {r['next_action']}\n")

    print(f"WROTE {csv_path} ({len(out_rows)} rows)")
    print(f"WROTE {brief_path} ({len(by_insp)} inspectors)")
    print(f"\nremaining unsynced: {len(queue)}")
    cur.close()
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
