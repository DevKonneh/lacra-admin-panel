# LACRA Trace × CMIS — Phase 2: Empty-GeoJSON investigation, traceability proposals, and synthetic pilot specification

**Status:** read-only investigation. Nothing was executed against the live system in this phase.
No schema change, no row insert, no controller edit, no deployment.

**Test-data script:** deliberately **held**, per instruction. Section 4 specifies the fixture
that script must create; it does not create it.

**Companion document:** `docs/trace-integration-pilot.md` (Phase 1 audit, 14 gaps G1–G14,
25 Trace questions). This document supersedes nothing in it — it answers the follow-up
questions and adds the pilot fixture specification.

---

## 1. Why the 500 kg `FULL` transaction returned an empty GeoJSON

### 1.1 The exact code path that emits nothing

`src/services/GeoIdService.ts:239` — `normaliseGeometry()`:

```typescript
static normaliseGeometry(location: unknown): Record<string, unknown> | null {
    if (!location || typeof location !== 'object') return null;
    const loc = location as Record<string, unknown>;
    if (typeof loc.type === 'string' && loc.coordinates) return loc;
    if (loc.type === 'Feature' && loc.geometry) {
        return loc.geometry as Record<string, unknown>;
    }
    return null;
}
```

This returns `null` for **every** input that is not literally a geometry object carrying both
`type` and a truthy `coordinates`, or a `Feature` wrapping one. It is not a pass-through — it is
a whitelist. Anything that fails is indistinguishable, at the call site, from "this farm has no
geometry at all".

Three consumers inherit that `null` verbatim, so the JSON they emit is not `{}` but a
*key present with value `null`*, which every frontend renders as nothing:

| Site | Effect when `normaliseGeometry` fails |
|---|---|
| `FarmScanController.ts:115` (`scan`, `view=geo`) | `geojson: geometry` → `"geojson": null` |
| `FarmScanController.ts:330` (`whimoPayload`) | `geojson: geometry` → `"geojson": null` |
| `GeoIdService.ts:284` `buildFarmGeoJsonFeature` | returns `null` → `encodeGeoJsonQr` (line 361) never runs → `farmQrCode` stays as-was |
| `FarmScanController.ts:305` | `422` `"Farm has no valid geometry for WHIMO pre-fill"` |

`encodeGeoJsonQr` (line 361) has a three-tier fallback — full geometry → centroid-only → progressive
feature truncation — so a *large* polygon still produces a QR. Sizes are not the issue here: the
largest stored farm GeoJSON is 767 bytes over 31 vertices.

### 1.2 Why it cannot originate in CMIS farm storage

Checked directly against the live database, read-only:

```
geometry_columns:            farm.location  GEOMETRY  4326
                             plot.boundary  GEOMETRY  4326
farm rows:                   496
farm.location types:         ST_Polygon  496   (no Point, no GeometryCollection)
empty / null / 0-point /
  1-point / ST_IsValid=false:  (0, 0, 0, 0, 0)
geometrySource:              surveyed 403 | NULL 93
geometryStatus:              Valid 400 | Needs Review 96
```

Every one of the 496 farms holds a valid, non-degenerate polygon. There is no CMIS farm record
whose `location` is NULL, empty, or unparseable — so `normaliseGeometry()` cannot be returning
`null` for a farm read straight out of `farm.location` by id.

TypeORM also does the right thing on read: `SelectQueryBuilder.js:1645-1648` rewrites any
column declaring `spatialFeatureType` into `ST_AsGeoJSON(col)::json`, and `Farm.ts:52-56`
declares exactly that. So `farm.location` hydrates as a GeoJSON **object**, which is what
`normaliseGeometry` expects.

**Conclusion:** an empty GeoJSON on a 500 kg transaction is not caused by a bad CMIS farm
polygon. Something upstream of `normaliseGeometry` — or something outside CMIS — is handing it
a value that is not a geometry object.

### 1.3 The three ways a CMIS payload can still come back blank, ranked

**(a) The transaction is bound to a plot, not a farm — most likely.**
`plot.boundary` is `GEOMETRY 4326` but **NULL on all 483 rows** (0 non-null). There is no
`geoId` column on `Plot` at all. So a plot-keyed lookup has nothing to serialise and nothing to
mint a GeoID from. Any code path that resolves a source to a `Plot` and then asks for its
geometry returns empty *correctly* — the data genuinely is not there.
This is the leading hypothesis because it explains both symptoms at once: a transaction that is
otherwise complete (500 kg, marked `FULL`) but has no drawable source, plus a downstream step
that can fail on the missing geometry.

**(b) The geometry arrives as a string rather than an object.**
`normaliseGeometry`'s first guard is `typeof location !== 'object'`. A stringified geometry —
which is what you get from any route that bypasses TypeORM's `ST_AsGeoJSON` rewrite (a raw
query, an offline-queue payload replayed verbatim, a cached response, a JSONB round-trip) —
fails that guard immediately and returns `null`, even though the coordinates are perfectly good.
Note the contrast: `FarmController.create()` defends against this (`typeof location === "string"
? JSON.parse(location) : location`), but `normaliseGeometry()` does not.

**(c) A `Feature` whose `geometry` is null.**
`{type:'Feature', geometry: null}` → second guard fails on truthiness → `null`. Possible if a
Feature was constructed from a farm before its geometry was assigned.

**What discriminates them:** the raw JSON body of the failing Trace/admin response. If the
response contains `"geojson": null` the value reached the serialiser as nothing (a or c). If the
response contains a *string* of GeoJSON, it is (b). I cannot tell which from either repository.

### 1.4 One real GeoID gap, found while checking — and why it is not the 500 kg record

Exactly one farm in the register is missing both its GeoID and its QR code:

```
id          34be6fe3-fa83-4b73-b1f7-c34aa60f6542
name        Kreku farm
crop        Cocoa           area 2.3521 ha
geometry    ST_Polygon, 5 vertices, 149-byte GeoJSON
status      Valid / surveyed
created     2026-12-03 17:01:16
geoId       NULL            farmQrCode  NULL
plot        3613d536…  name "Kreku farm"  isActive true  commodity Cocoa  (estimatedAnnualProduction NULL)
```

This is the `mintGeoIdForFarm` swallow-path: `FarmController.ts:339` saves the farm, `:356`
mints, and `mintGeoIdForFarm` (`:66-81`) catches every error from the external FAO GeoID API
(`GeoIdService.mintGeoId`, `:115`) without failing the request. The farm is therefore saved and
valid but permanently un-addressable by GeoID. GeoID coverage by day is otherwise 100%:

```
2026-12-07   11 farms   0 missing
2026-12-06   26         0
2026-12-05   74         0
2026-12-04   72         0
2026-12-03   32         1   <-- Kreku farm
```

**This farm is not the 500 kg record** — its geometry is a valid 149-byte polygon, so it would
serialise fine. But it is a genuine defect worth recording: a farm that exists, is compliant and
is physically real, yet cannot be looked up by the identifier every external system uses
(`GET /farm-scan/geoid/:geoid` → 404 at `FarmScanController.ts:248`). One row today; the same
failure mode silently accumulates whenever the GeoID API is unavailable at registration time.

### 1.5 `FULL` is not a CMIS concept

Searched `FULL` as a token across the backend `src/`, the admin `src/`, and the mobile `lib/`.
Every hit is prose ("full profile", "full history", "fullPayload", "fullName", "full register").
The actual status enums are:

```
BatchStatus     COLLECTED | IN_TRANSIT | WAREHOUSE | PROCESSING | SHIPPED
ShipmentStatus  DRAFT | VALIDATED | ISSUED | SHIPPED
TransferType    PURCHASE | HANDOVER | RECEIVE
admin batches.ts:9  'COLLECTED'|'IN_TRANSIT'|'WAREHOUSE'|'PROCESSING'|'SHIPPED'
WhimoService:230    status: "pending"|"submitted"|"approved"|"rejected"
```

No `FULL` in any of them. So `FULL` is a **Trace-side or Trace-admin-side status**, applied to a
transaction quantity (most plausibly "fully allocated / fully claimed against its declared
volume"). It carries no meaning CMIS can act on until Trace tells us what the value set is and
when it is set.

### 1.6 The "processing error in the admin" — what text I need

The string "processing error" does not exist in the admin codebase, and there is no `/eudr` route
in `App.tsx`. So the message is not a CMIS UI string; it is either a Trace UI string or a
browser/network-level error surfaced generically.

Two concrete 500-capable paths do exist on the custody/geo route, either of which would look
exactly like this:

1. `TransferController.create` (line 17) — its catch (line 78) returns
   `"Error recording transfer"` with HTTP 500. Reached on any exception inside the handler.
2. `ShipmentController.getDdsData` (line 125) — catch at line 212 returns
   `"Error fetching DDS data"` 500. Inside, line 169 does
   `JSON.parse(farm.location)` when it thinks the value is a string; a value that is neither a
   string nor a geometry object throws, and the whole DDS fails.

There is also a silent-defect path worth flagging now, because it will look like "worked but
produced nothing" rather than a clean error. In `ShipmentController.validate()` (line 42):

```typescript
.where("ST_Intersects(forest.geom, ST_SetSRID(ST_GeomFromGeoJSON(:farmLoc), 4326))",
       { farmLoc: JSON.stringify(farm.location) })
…
} catch (err) {
    console.error(`Error checking risk for farm ${farm.id}`, err);
}
```

If `farm.location` is ever a *string*, `JSON.stringify` double-encodes it, `ST_GeomFromGeoJSON`
throws, and the catch treats the failed check as **no violation** — a geometry that could not be
tested silently counts as compliant. That is a fail-open. It is not what produced the empty
GeoJSON, but it is in the same blast radius and must not survive into the pilot.

**To close the investigation I need exactly one of:**
- the Trace/admin response body for the 500 kg transaction (or its transaction id), **or**
- a screenshot of the processing error, **or**
- the Trace-side schema for transaction source + geometry, once access exists.

Without one of those, the `FULL` semantics and the error's origin stay **Unverified**.

---

## 2. Deferred Trace verification checklist

Run these once Trace backend access exists. Each item states what to look at and what would
count as an answer. Nothing here has been executed.

### V1 — How the deployed system stores plot IDs and geometry

- Does Trace hold a first-class **plot** entity, or only a farm/polygon?
- Is a plot identified by a Trace-internal UUID, by a CMIS `Plot.id`, or by an FAO **GeoID**
  (content-addressed hash of the geometry)?
- Is geometry stored per plot, per farm, or per transaction?
- Is the geometry WKT, GeoJSON, a PostGIS geometry column, or an external resolver URI?
- **Acceptance:** a written statement of identifier + geometry storage, plus one real example
  showing all identifiers for a single plot. Answers whether CMIS should key on `Plot.id`
  (current assumption) or on a GeoID that a plot cannot yet mint — see §4.1.

### V2 — How accepted transfers link to their source transactions

- Given an accepted transfer, what field(s) point back to the originating transaction?
- Is the link one transaction → one transfer, or can one transfer aggregate several?
- Is the source farm/plot/commodity denormalised onto the transfer, or derived by join?
- What happens to the link when the source transaction is later corrected or voided?
- **Acceptance:** a real accepted transfer walked back to its transaction, and the field names
  used at each hop. Compare with CMIS `Transfer.sourceFarmId / sourcePlotId /
  sourcePlotCommodityId` — which exist in the schema but are **written by nothing**
  (`TransferController.create`, lines 46-57) and therefore NULL by construction.

### V3 — How merges and splits are handled

- Can two transactions/batches be merged? If so, is the result a new record with parent links,
  or an in-place mutation?
- Can one transaction be split across destinations? Is quantity conserved end to end?
- Is there a `parentId` / `derivedFrom` edge, and is the direction recorded?
- After a merge/split, can each output be traced back to **every** contributing plot?
- **Acceptance:** one merge and one split demonstrated, with the conservation rule stated
  (sum-in equals sum-out, and at what tolerance). CMIS has **no merge/split concept at all** —
  no `parentBatch`, no `derivedFrom`; `Batch` is a flat record. If Trace supports them, CMIS must
  at minimum not destroy the linkage when it imports.

### V4 — How available stock is calculated

- Is available stock a stored balance, a derived sum over events, or a materialised view?
- Is it per business, per commodity, per batch, per warehouse — or all four?
- Which event types are inflow and which are outflow, and is a "receive" counted once or twice?
- What happens to stock on correction, void, or merge/split?
- **Acceptance:** the exact formula, plus a worked example where two events describe one physical
  movement, showing whether it is counted once.
  **Prior warning:** CMIS gets this wrong today. `TransferController.getReconciliation`
  (lines 193-195) counts **both** `PURCHASE` and `RECEIVE` as inflow:

  ```typescript
  const sumReceived = transfers
      .filter(t => t.type === TransferType.RECEIVE || t.type === TransferType.PURCHASE)
      .reduce((sum, t) => sum + t.quantityKg, 0);
  ```

  A farmer→buyer purchase followed by the buyer's confirmation of receipt is one physical
  movement recorded as two `PURCHASE`/`RECEIVE` rows; the formula double-counts it. And there is
  no stock ledger of any kind in CMIS — a search for `stock`/`ledger`/`inventory` table names
  returns nothing, and `BatchStatus.WAREHOUSE` is a label with no quantity behind it.

---

## 3. Proposals

### 3.1 Preserving multiple source plots per batch

**The defect.** `Batch` (`Batch.ts:38-54`) carries three *scalar, nullable* source columns —
`farmId`, `plotId`, `plotCommodityId` — plus a many-to-many to `Farmer` via
`batch_farmers_farmer`. That structure can describe at most **one** source plot. A batch pooled
from three plots cannot state which plot contributed what, and a 500 kg batch sourced 300 kg from
plot A and 200 kg from plot B has nowhere to put those numbers. `BatchController.create`
(lines 15-55) accepts only `{farmersIds, weightKg, cropType}` and never sets the three columns, so
today the answer is "farmers only, no plots, no quantities".

**The proposal.** Add a `batch_plot_source` join table, mirroring the existing
`ShipmentPlotSource` entity that is already written for the paused EUDR work — same shape, same
reasoning, one level lower in the chain.

```
batch_plot_source
  id                     uuid pk
  batchId                uuid  FK → batch   ON DELETE CASCADE
  farmId                 uuid  FK → farm    ON DELETE RESTRICT
  plotId                 uuid  FK → plot    ON DELETE RESTRICT
  plotCommodityId        uuid  FK → plot_commodity  ON DELETE SET NULL  (nullable)
  commodityName          varchar(120)   NOT NULL
  allocatedKg            numeric(12,3)  NOT NULL   -- this plot's share of the batch
  declaredQuantity       numeric(12,3)  NOT NULL   -- as entered by the operator
  declaredUnit           varchar(16)    NOT NULL   -- 'kg' | 't' | 'bag'
  geometryHashAtLink     varchar        NOT NULL   -- plot.geometryHash when linked
  geometryVersionAtLink  integer        NOT NULL   -- plot.geometryVersion when linked
  linkedByUserId         uuid  FK → user ON DELETE SET NULL
  createdAt              timestamptz
  UNIQUE (batchId, plotId)
  INDEX  (batchId), INDEX (plotId)
```

Design points, and why each exists:

- **`allocatedKg` per plot, not just a link.** A bare many-to-many says "these plots are in this
  batch", which cannot be reconciled: it cannot answer whether 500 kg was claimed from plots
  whose recorded capacity is less than that. The quantity is the whole point of the table.
- **`UNIQUE (batchId, plotId)`.** Without it, the same plot can be added twice at half the
  quantity each and the totals still look consistent while double-counting the same land. This is
  the same reasoning already documented on `ShipmentPlotSource`.
- **Two quantities, `declaredQuantity` and `allocatedKg`.** The operator types a number and a
  unit; reconciliation must happen in one base unit and kg is what `batch.weightKg` and the DDS
  `volumeKg` already use. Keeping both means an audit can see a unit was mistyped while the maths
  stays sane. Keeping only the converted value hides the mistake; keeping only the typed value
  forces every reader to re-implement conversion.
- **`ON DELETE RESTRICT` on plot.** Deleting a plot that a batch was sourced from would destroy
  the evidence of where the produce came from. Detach first.
- **Geometry snapshot columns.** Carried per link so the evidence survives a later re-survey of
  the plot (see §3.3).
- **Keep `Batch.farmId/plotId/plotCommodityId`** as a *derived* pointer to the primary source
  when a batch has exactly one plot source, populated on write. Dropping them would break
  existing readers; leaving them authoritative would perpetuate the single-source limit.

**Invariant enforced on write:** `SUM(allocatedKg) = batch.weightKg` within a stated tolerance
(propose ±0.01 kg, matching the existing `getReconciliation` tolerance at line 200). A batch
without a full allocation is legitimate at creation (produce is weighed at the point of
collection) but must be *flagged*, not silently accepted, and must be complete before the batch
can enter a shipment draft.

### 3.2 Validating custody quantities

**Three distinct defects, one root cause: the ledger has no notion of *remaining*.**

1. *Per-row check, not cumulative.* `TransferController.create` lines 27-28:
   ```typescript
   if (quantityKg <= 0) return errorResponse(res, "Quantity must be positive", [], 400);
   if (quantityKg > batch.weightKg) return errorResponse(res, "Quantity exceeds batch weight", [], 400);
   ```
   Each row is compared to the batch total. A 500 kg batch accepts 500 kg + 500 kg + 500 kg in
   three transactions, because no row alone exceeds 500. The batch can be "FULL" many times over.

2. *Inflow double-counted.* `getReconciliation` (lines 193-195) sums `PURCHASE` + `RECEIVE` as
   inflow. `PURCHASE` (farmer→buyer) and `RECEIVE` (buyer confirms) describe one physical
   movement. Summing both makes the batch look twice as received as it was, and the variance
   (`batch.weightKg - sumReceived`) correspondingly wrong.

3. *No custodian balance.* `Transfer` records from/to business and a quantity, but nothing says
   what any business currently holds. `getAuditDashboard` (lines 142-176) sums every transfer's
   `quantityKg` regardless of direction into a single `totalQuantityKg` — a figure with no
   physical meaning.

**The proposal — normalize direction, then validate against remaining.**

*Step 1: one signed ledger, not three parallel sums.* Treat every transfer as a signed movement
of kg from one custodian to another. `PURCHASE` and `RECEIVE` are **one** movement seen from two
sides; `HANDOVER` is a movement between businesses. Derive, per batch, a single authoritative
quantity moved:

```
movedKg(batch)  = SUM(quantityKg) over the DISTINCT physical movements
                = SUM(HANDOVER rows) + SUM(one row per PURCHASE/RECEIVE pair)
```

In practice the clean encoding is: the `PURCHASE` row is the movement; the `RECEIVE` row is an
*acknowledgement* of it, carrying `confirmsTransferId` and **not** its own `quantityKg` counted
separately. Until that column exists, the conservative fix is to exclude `RECEIVE` from the
inflow sum and report acknowledgements separately — a strictly smaller change than adding the
column, and it removes the double-count immediately.

*Step 2: cumulative validation at write time.*

```
availableKg(batch) = batch.weightKg - movedKg(batch)      [outstanding, not yet accounted]
onHandKg(business, commodity) = inflows - outflows        [custodian balance]

REJECT if quantityKg > availableKg(batch) + tolerance
REJECT if quantityKg > onHandKg(fromBusiness, commodity) + tolerance   [when fromBusiness set]
REJECT if transferDate precedes the batch's latest recorded movement   [back-dating]
```

This makes over-allocation impossible rather than merely detectable, which matters because
`FULL` is a status someone else applies — and once Trace marks a transaction `FULL`, CMIS must
be able to assert that the quantity really was fully accounted for and not triple-counted.

*Step 3: reconciliation becomes a report, not a guard.* `getReconciliation` should return
`declaredKg`, `movedKg`, `acknowledgedKg`, `varianceKg`, and `overAllocated: boolean`, and the
guard should live in `create()` where the row is written — not derived after the fact on read.

*Step 4: make the validation honest about lost evidence.* When a batch's sources are plot-level
and the plot has no `boundary` (all 483 today), the quantity check can still run — it only needs
`allocatedKg`, not geometry. Do not let the missing geometry block the custody check; they are
independent. Conflating them is how a batch ends up "FULL" with nothing behind it.

### 3.3 Carrying verified evidence into a shipment draft

**The defect.** `Shipment` (`Shipment.ts:12-44`) holds only
`id, shipmentId, destinationCountry, vesselName, ddsNumber, status, batches[]`. Evidence is not
stored — it is recomputed at read time by walking live relations. `getDdsData` (lines 125-214)
re-derives geolocations from `batch.farmers → farmer.farms` on every call. Consequences:

- Re-surveying a plot after a DDS was issued silently changes what the DDS *would* say, with no
  record that it changed.
- The walk emits **every farm of every farmer**, not the farms that actually supplied the
  cocoa. A farmer with a cocoa plot and a separate oil-palm farm contributes both, and the palm
  farm's polygon enters the due-diligence file. This is the over-inclusion defect the pilot in
  §4 is built to expose.
- The DDS carries hardcoded `hsCode: "1801"` (line 199) and a fixed `riskCompliance` sentence
  (line 204) regardless of what was actually verified.

**The proposal: snapshot at draft creation, never at read.**

When a shipment is created (`ShipmentController.create`, line 18), freeze the evidence set and
store it. Do not recompute:

```
shipment_evidence_snapshot
  id                 uuid pk
  shipmentId         uuid FK → shipment ON DELETE CASCADE
  capturedAt         timestamptz NOT NULL
  capturedByUserId   uuid FK → user
  schemaVersion      integer NOT NULL           -- so old snapshots stay readable
  payload            jsonb   NOT NULL           -- the frozen evidence, see below
  payloadHash        varchar NOT NULL           -- sha256 of canonical JSON
  UNIQUE (shipmentId, capturedAt)
```

The `payload` contains, per contributing plot (drawn from `batch_plot_source` for the shipment's
batches, **not** from a farmer walk):

```
plotId, farmId, farmerId
commodityName, allocatedKg (summed across the shipment's batches)
plot.geometryHash, plot.geometryVersion   at capture time
farm.location (GeoJSON)                    at capture time
farm.totalAreaHa, farm.geometryStatus, farm.geometrySource  at capture time
eudrStatus + assessment status             at capture time  (the six-status ladder)
```

Why each:

- **Capture at draft, not at issue.** A draft is the moment a human asserts "these plots supplied
  this volume". Freezing there means the DDS is a record of a decision, not a projection of
  current state.
- **`payloadHash` + `schemaVersion`.** The hash makes tampering detectable without re-deriving
  anything; the version keeps old snapshots readable after the payload shape evolves.
- **Only plots with an `allocatedKg` link.** This is precisely what excludes the farmer's second
  farm. The inclusion rule becomes "did this plot contribute weight to this shipment", which is
  answerable, auditable, and impossible to satisfy accidentally.
- **The EUDR status is part of the evidence, not a live lookup.** A plot whose status was
  `compliant` when the DDS was issued must not become `high_risk` retroactively in a reissued
  document without a new snapshot and a new hash.
- **`reconcile()` before draft.** Refuse to freeze a snapshot whose
  `SUM(allocatedKg)` disagrees with the shipment's declared volume beyond tolerance — the
  snapshot is the last point at which the numbers can be caught.

`getDdsData` then reads the snapshot and never touches the live plot/farm tables. The hardcoded
`hsCode` and `riskCompliance` sentence must both become data: per-commodity HS codes, and a
compliance statement assembled from the captured statuses rather than asserted.

---

## 4. Synthetic pilot specification

**This section is a specification. No script was written and nothing was created.**

### 4.1 What the live data cannot provide

Three facts make a purely-detection pilot impossible and a synthetic fixture necessary:

```
businesses:                  1   (LOCAL_BUYER "Musa", PERMIT_ALLOWED)
EXPORTER businesses:         0
licences:                    0
batches / transfers / shipments: 0 / 0 / 0
farmers with more than 1 farm:   0
max plots on one farm:           1
farms with zero plots:          13
```

So: there is **no exporter**, **no licence**, **no batch**, and — critically — **no farmer with
two farms anywhere in the register**. The exclusion test the user asked for has no real subject.
It must be synthesised. (`BatchController.ts:21-27` also returns `403 "Active license required to
create batches."` with zero licences, so no batch can even be attempted today.)

### 4.2 Fixture

All rows created in the **test environment only**, every row tagged so it can be found and
removed without ambiguity. Suggested convention: every `name` / `licenseNumber` /
`registrationNumber` prefixed `PILOT-` and a single `pilot_run_id` recorded in the fixture's own
output so teardown is a filtered delete, not a guess.

**Fixture A — exporter business.** Satisfies the same-not-him test of a real exporter.

| Field | Value |
|---|---|
| `type` | `EXPORTER` |
| `name` | `PILOT-EXPORTER-001` |
| `registrationNumber` | `PILOT-REG-EXPORTER-001` (unique) |
| `eligibility` | `LICENSE_ALLOWED` — the exporter type is licence-bearing, not permit-bearing |
| `owner` | a dedicated `User` with role `EXPORTER`, so it does not collide with the 571 existing users |

Why `LICENSE_ALLOWED` and not `PERMIT_ALLOWED`: `BusinessEligibility` is what the business may
hold; the one existing business is `LOCAL_BUYER`/`PERMIT_ALLOWED`, and an exporter requiring a
licence is the whole point.

**Fixture B — the active exporter licence.** This is the gate that currently returns 403.

| Field | Value |
|---|---|
| `licenseNumber` | `PILOT-LIC-EXP-001` (unique) |
| `type` | `EXPORTER` |
| `business` | Fixture A |
| `status` | **`ACTIVE`** — must be exactly this; `LICENSE_ISSUED` will still 403 |
| `holderName` | `PILOT Exporter Holding` |
| `validFrom` / `validTo` | a window spanning the whole pilot, so the licence cannot expire mid-run |
| `user` | Fixture A's owner — `BatchController.ts:22` resolves the licence via `user: {id: userId}`, so the licence must point at the same user who will create the batch |

**Fixture C — the farmer with two farms.** The core of the exclusion test.

| Field | Value |
|---|---|
| `Farmer` | `PILOT-FARMER-001`, county of origin recorded, enumerator recorded |
| **Farm 1 (INCLUDED)** | `PILOT-FARM-1-COCOA`, `cropType` `Cocoa`, a real surveyed **polygon** (≥ 4 vertices, closed ring, `geometrySource = surveyed`, `geometryStatus = Valid`), `totalAreaHa` consistent with the polygon area |
| Farm 1's plot | `PILOT-PLOT-1`, `isActive` true, one `PlotCommodity` for `Cocoa` |
| **Farm 2 (EXCLUDED)** | `PILOT-FARM-2-PALM`, `cropType` `Palm`, its own distinct polygon some distance from Farm 1, same validity requirements |
| Farm 2's plot | `PILOT-PLOT-2`, `isActive` true, one `PlotCommodity` for `Palm` |

Three mandatory properties of this fixture, each of which kills a specific defect:

1. **Same farmer, two farms.** This is the only shape that exercises
   `ShipmentController.getDdsData`'s `farmer.farms` walk. A two-farmer fixture would pass even
   with the bug present.
2. **Different commodities.** Cocoa on Farm 1, palm on Farm 2. If both farms grew cocoa, "exclude
   Farm 2" could be excused as a judgement call; with different crops the exclusion is
   unambiguous and machine-checkable.
3. **Both geometries valid and distinct.** Farm 2 must have a *perfectly good* polygon, so that
   its absence from the shipment cannot be blamed on bad geometry. The exclusion must be caused
   by the sourcing link, not by missing data. (Contrast §1.4's Kreku farm, where the geometry is
   fine and the *identifier* is missing — a different failure, deliberately not confused here.)

**Fixture D — the batch.** 500 kg cocoa, sourced **only** from `PILOT-PLOT-1`, linked via
`batch_plot_source` with `allocatedKg = 500`. This mirrors the reported transaction exactly
(500 kg, fully allocated) so the investigation in §1 and the pilot share one concrete case.

**Fixture E — the shipment draft.** Destination and vessel are placeholders; the substance is the
sourcing: `PILOT-PLOT-1` only, `allocatedKg = 500`, with `PILOT-PLOT-2` explicitly absent.

### 4.3 The exclusion assertion

The pilot passes only if all four hold simultaneously:

```
A1  DDS geolocations contains PILOT-FARM-1-COCOA's polygon
A2  DDS geolocations does NOT contain PILOT-FARM-2-PALM, in any form
A3  DDS volumeKg == 500 and equals SUM(batch_plot_source.allocatedKg)
A4  The evidence snapshot's payloadHash covers exactly one plot (PILOT-PLOT-1)
```

Against the **current** code, `A2` **fails** — `getDdsData` (lines 150-183) pushes every farm of
every farmer in `farmersMap`, so `PILOT-FARM-2-PALM` enters the due-diligence file with its own
polygon and `areaHa`, and the DDS asserts deforestation compliance over land that supplied
nothing. That is not a cosmetic bug: it is an incorrect regulatory declaration, and it is the
single strongest reason to build `batch_plot_source` and the evidence snapshot before any real
export runs through this path.

### 4.4 Pass table

| Check | Expected now | Expected after §3 |
|---|---|---|
| Export a batch at all | **403** — no ACTIVE licence exists | 201 |
| `batch_plot_source` rows for the fixture batch | table does not exist | 1 row, `allocatedKg` 500 |
| Over-allocate: second transfer of 500 kg on the 500 kg batch | **accepted** (per-row check) | 400 rejected |
| Reconcile: `PURCHASE` 500 + `RECEIVE` 500 on one movement | `sumReceivedKg` = 1000 | 500 |
| DDS includes Farm 1 | yes | yes |
| DDS excludes Farm 2 | **no — Farm 2 present** | yes |
| DDS `volumeKg` matches allocated total | coincidental (sum of `weightKg`) | asserted |
| Snapshot hash present and stable across plot edits | no snapshot | hash unchanged after re-survey |
| Empty GeoJSON on a fully-allocated transaction | reproducible | impossible — plot link carries geometry snapshot |

### 4.5 Deliberately out of scope for this phase

- No script is written; §4.2 is a specification for one that will be written after Trace access.
- No schema is created. `batch_plot_source`, `shipment_evidence_snapshot`, and the
  `confirmsTransferId` column on `Transfer` are proposals, not migrations.
- The paused EUDR work in `migrations/2038_shipment_sourcing_approval_dds/` and the related
  entities/services stay **uncommitted and untouched**. This document does not resume that build.
- The `synchronize` gate (`data-source.ts:77`, ON by default, no `migrations` table in the live
  DB) means any new entity added later is created from the entity definition — with plain
  columns, and **without** the partial unique indexes a hand-written migration would include.
  That is why `batch_plot_source`'s `UNIQUE (batchId, plotId)` must be created by an explicit
  migration, not left to synchronize.
- Trace remains **read-only** until the user decides which records Trace sends and when. This
  pilot writes nothing to Trace.

---

## 5. Read-only attestation

Everything in §1 came from reading the two repositories and running `SELECT` statements on a
session opened with `conn.set_session(readonly=True)`. No `INSERT`, `UPDATE`, `DELETE`, DDL, or
deploy was performed. No file outside this repository was modified. The backend's uncommitted
2038 work was read only, and remains uncommitted.

**Unverified and explicitly flagged as such:**

- `FULL` semantics — not a CMIS status; origin unresolved (§1.5).
- The "processing error" text and its source — not present in either repository (§1.6).
- Whether the 500 kg record is plot-bound — the leading hypothesis, not a proven fact (§1.3a).
- All four Trace verification items (§2) — no Trace access yet.
