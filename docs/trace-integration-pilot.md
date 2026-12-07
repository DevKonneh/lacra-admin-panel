# LACRA Trace → CMIS integration: read-only pilot review

**Status:** audit only. No CMIS code, schema or data was modified in this phase.
**Date:** 2026-12-06
**Scope:** `DevKonneh/lacra-eudr-backend` @ `1ce97cb` (read-only), `DevKonneh/lacra-admin-panel` @ `0901aa8` (read-only), live database `eudr_db` (SELECT only).
**Trace backend:** not accessed. Everything marked **[needs Trace access]** is unverified.

---

## 1. Method

Read directly from the repositories and the live database:

| Layer | What was read |
|---|---|
| Entities | `Farm`, `Plot`, `PlotCommodity`, `Commodity`, `Batch`, `Transfer`, `Shipment`, `Business`, `License`, `Farmer`, `ShipmentPlotSource`, `FieldEvent`, `ExporterImportRun`, `WarehouseAssessment` |
| Controllers | `BatchController`, `TransferController`, `ShipmentController`, `FarmScanController` |
| Services | `GeoIdService` (QR payloads) |
| Routes | `batch.routes.ts`, `transfer.routes.ts`, `shipment.routes.ts`, `public.routes.ts` |
| Config | `data-source.ts` (entity registry, synchronize flag) |
| Frontend | `App.tsx` route table, `BatchManager.tsx`, `ExportManager.tsx`, `ChainOfCustody.tsx` |
| Database | row counts, column lists, production-baseline coverage |

**No Trace integration exists today.** A case-insensitive search for `trace` across `src/` returns only comments describing LACRA Trace as an *anonymous QR scanner* of farmer cards — i.e. Trace was anticipated as a consumer of CMIS QR payloads, never as a source of transaction data. The only external system actually integrated is WHIMO (`WhimoService.ts`).

---

## 2. What already exists — files and fields

### 2.1 Farm and plot identity

| Model | File | Key fields |
|---|---|---|
| `Farm` | `src/entities/Farm.ts` | `id` (uuid PK), `name`, `cropType` (legacy, auto-derived from primary plot commodity), `location` (geometry, SRID 4326, **NOT NULL**), `totalAreaHa`, `calculatedAreaHa`, `geometryStatus` (`Valid`/`Needs Review`/`Invalid`/`Missing`), `geometrySource`, `geoId` (**unique**), `geoIdUri`, `farmQrCode` (text, base64 data URL), `boundaryEvidence` (jsonb), `farmer` → `Farmer` |
| `Plot` | `src/entities/Plot.ts` | `id` (uuid PK), `name`, `farmId` → `Farm` (CASCADE), `boundary` (**nullable**), `areaHa`, `isDefault`, `isActive`, `geometryHash` (sha256 of canonical polygon), `geometryVersion` |
| `PlotCommodity` | `src/entities/PlotCommodity.ts` | `id` (uuid PK), `plotId` → `Plot`, `commodityId` → `Commodity`, `commodityName` (denormalised), `role`, `croppingSystem`, `plantedAreaHa`, `plantingYear`, `numberOfTrees`, `estimatedAnnualProduction`, `unitOfMeasurement`, `productionStatus`, `isActive` |
| `Commodity` | `src/entities/Commodity.ts` | `id`, `name` (**unique**), `category`, `isActive` |

**Live data:** 496 farms, 483 plots, 483 `plot_commodity` rows, 3 commodities (`Cocoa`, `Coffee`, `Palm`).

### 2.2 QR payloads

Three distinct QR codes, all built in `src/services/GeoIdService.ts` and `BatchController`:

| QR | Built at | Payload |
|---|---|---|
| `Farm.farmQrCode` | `FarmController.ts:76`, `:1181`; `FarmerController.ts:78`, `:662`; `AuthController.ts:868` | GeoJSON `Feature`: `{ type, id: geoId ?? farmId, geometry, properties: { farmId, geoId, cropType, totalAreaHa, riskLevel } }`. Falls back to centroid-only, then truncates features, when the payload exceeds ~2953 bytes at ECC level L. |
| `Farmer.qrCode` | `FarmerController.ts:687`, `AuthController.ts:895` | GeoJSON `FeatureCollection`: `{ type, farmerId: <LACRA-XXXXXXXX>, profileUrl, features: [<one Farm Feature per farm>] }` |
| `Batch.qrCode` | `BatchController.ts:44` | `QRCode.toDataURL(JSON.stringify({ batchId, cropType, weight, origin: "<n> farmers" }))` — **flat JSON, no plot, farm, shipment or Trace identifiers** |

**Gap:** the batch QR is `{batchId, cropType, weight, origin}`. It carries no plot or farm reference, so scanning a batch QR cannot by itself lead back to the land. The farm QR can. This asymmetry matters for the pilot.

### 2.3 Business and licence identity

| Model | File | Key fields |
|---|---|---|
| `Business` | `src/entities/Business.ts` | `id` (uuid), `type` (`EXPORTER`/`LOCAL_BUYER`/`AGENCY`/`COOPERATIVE`/`TRANSPORTER`/`WAREHOUSE`), `name`, `registrationNumber` (**unique**), `kycDocuments`, `eligibility`, `owner` → `User` |
| `License` | `src/entities/License.ts` | `id` (uuid), `licenseNumber` (**unique**), `type` (`LOCAL_BUYER`/`COOPERATIVE`/`AGENCY`/`EXPORTER`), `business` → `Business`, `status` (12-state enum incl. `ACTIVE`, `LICENSE_ISSUED`), `holderName`, `validFrom`, `validTo`, `user` → `User` |

**Live data: 1 business, 0 licences.**

- The one business is `LOCAL_BUYER` "Musa", registration `894858945`. **There is no `EXPORTER` business.**
- **There are zero `License` rows.**

This is a hard blocker for the pilot, not a theoretical one: `BatchController.create()` (`BatchController.ts:22-30`) requires `LicenseStatus.ACTIVE` for the calling user and returns 403 otherwise. **No batch can be created in the current database.**

### 2.4 Batch sources — the direct answer to Q1

**Batch sources reference FARMERS. Not plots. Not farms.**

Three separate mechanisms exist, and only one is populated by the code:

| Mechanism | Column / table | Declared on | Written by any controller? |
|---|---|---|---|
| Farmer list | `batch.farmers` → M2M junction **`batch_farmers_farmer`** | `Batch.ts:63-65` | **Yes** — `BatchController.create()` |
| Farm | `batch.farmId` (nullable) | `Batch.ts:47-48` | **No** — never assigned |
| Plot | `batch.plotId` (nullable) | `Batch.ts:53-54` | **No** — never assigned |
| PlotCommodity | `batch.plotCommodityId` (nullable) | `Batch.ts:59-60` | **No** — never assigned |

`BatchController.create()` reads exactly `{ farmersIds, weightKg, cropType }` and creates the batch with `farmers` only. The `farmId` / `plotId` / `plotCommodityId` columns exist in the schema and are **always NULL**. The `Batch.ts` docblock describes them as the thing that gives "exact farm, plot and commodity source", but nothing writes them.

The same is true one layer down. `Transfer` declares `sourceFarmId`, `sourcePlotId`, `sourcePlotCommodityId` (`Transfer.ts:44-66`), and `TransferController.create()` never sets any of the three.

**Live data:** `batch` 0 rows, `batch_farmers_farmer` 0 rows, `transfer` 0 rows, `shipment` 0 rows, `shipment_batches_batch` 0 rows. So the columns are not merely unpopulated — the whole chain has never been exercised in production.

**Consequence for the pilot:** today's trace path is
`Shipment → batch → batch.farmers → Farmer.farms → ALL of that farmer's farms`.
It cannot reach a plot, and it reaches *every* farm the farmer owns rather than the one that supplied the cocoa.

### 2.5 Custody events

| Model | File | Key fields |
|---|---|---|
| `Transfer` | `src/entities/Transfer.ts` | `id`, `batchId` → `Batch`, `fromBusinessId?`, `fromFarmerId?`, `toBusinessId?`, `quantityKg` (float), `transferDate` (date), `type` (`PURCHASE`/`HANDOVER`/`RECEIVE`), `notes`, `sourceFarmId?`, `sourcePlotId?`, `sourcePlotCommodityId?`, `createdAt` |

Read paths that already exist and work:

| Endpoint | Controller | Returns |
|---|---|---|
| `GET /api/batches/:id/custody-history` | `TransferController.getCustodyHistory()` | Ordered chain with human-readable `from`/`to`, `currentHolder` |
| `GET /api/transfers?batchId=` | `TransferController.getByBatch()` | Transfers for one batch |
| `GET /api/transfers/audit` | `TransferController.getAuditDashboard()` | Filtered list + totals |
| `GET /api/transfers/reconciliation?batchId=` | `TransferController.getReconciliation()` | `batchWeightKg`, `sumReceivedKg`, `sumTransferredKg`, `varianceKg`, `reconciled` |

**Defect — per-transfer validation, not cumulative.** `TransferController.ts:20`:
```ts
if (quantityKg > batch.weightKg) return errorResponse(res, "Quantity exceeds batch weight", [], 400);
```
Each transfer is checked against the *batch total* in isolation. Three `HANDOVER` rows of `batch.weightKg` each would each pass, moving 3× the batch. `getReconciliation()` does compute `sumTransferred <= sumReceived`, but it is a read-only report — nothing rejects the offending writes.

**Defect — `TransferType.RECEIVE` and `PURCHASE` are both counted as inflow** in `getReconciliation()`, so a purchase recorded as `PURCHASE` and the downstream receipt of the same goods as `RECEIVE` would double-count `sumReceivedKg`.

### 2.6 Warehouse stock

**There is no stock or inventory table.** `BusinessType.WAREHOUSE` is a business category; `ApplicationStatus.WAREHOUSE_*` and `WarehouseAssessment` belong to the licence-application inspection workflow — `WarehouseAssessment` is explicitly documented as an inspection outcome, not stock.

The only warehouse-related state on goods is the string `WAREHOUSE` in `BatchStatus`:
```ts
export enum BatchStatus { COLLECTED, IN_TRANSIT, WAREHOUSE, PROCESSING, SHIPPED }
```
So "warehouse stock" today = *count of batches whose status happens to read `WAREHOUSE`*. There is no per-business balance, no receipt/issue ledger, no movement history. **Trace has balances; CMIS has a status enum.** That is the largest structural gap in the whole comparison and it cannot be closed by mapping — it needs a new ledger.

### 2.7 Shipment drafts

| Model | File | Key fields |
|---|---|---|
| `Shipment` | `src/entities/Shipment.ts` | `id`, `shipmentId` (**unique**, `SHIP-<year>-<nnnn>`), `destinationCountry`, `vesselName`, `ddsNumber?`, `status` (`DRAFT`/`VALIDATED`/`ISSUED`/`SHIPPED`), `batches` → M2M **`shipment_batches_batch`** |

**Live `shipment` columns (authoritative):** `id, shipmentId, destinationCountry, vesselName, ddsNumber, status, createdAt, updatedAt`.

**Gap: a shipment has no exporter, no buyer, no operator and no date-of-export field.** It links only to batches. The "transfer it to an exporter, then prepare a shipment draft" step in the pilot therefore has nowhere to record *which* exporter the draft is for, except indirectly via `batch.createdBy.business`.

`ShipmentController.getDdsData()` reconstructs the operator from the *first* batch's `createdBy.business` and hardcodes `hsCode: "1801"` and a fixed `riskCompliance` sentence.

**Defect — DDS over-inclusion.** `ShipmentController.getDdsData()` walks `batch.farmers` → `farmer.farms` and emits a `geolocations[]` entry for **every farm of every farmer on every batch**. A farmer with 5 registered farms who supplied cocoa from 1 puts all 5 into the EU due-diligence statement. For an EUDR filing that is a materially wrong declaration, and it is the direct consequence of batches not carrying a plot.

### 2.8 New tables staged but not applied

`src/data-source.ts` registers `ShipmentPlotSource`, `ShipmentApproval`, `DdsAcceptance` (added in the paused 2038 work). Migration `2038_shipment_sourcing_approval_dds/` exists on disk **uncommitted**.

**Live database check:** `shipment_plot_source`, `shipment_approval`, `dds_acceptance` are **MISSING**. Migration 2038 has NOT been applied to production.

**`data-source.ts:77`:** `const synchronizeSchema = trimEnv(process.env.DB_SYNCHRONIZE) !== "false";` — schema synchronisation is **ON by default**, and there is no `migrations` table in the database. So the deployed environment creates schema from entities. That means the three new entities would be created by `synchronize` on the next backend deploy, without the migration's partial unique indexes (`uq_shipment_approval_one_active`, `uq_dds_acceptance_one_accepted`) and without `ShipmentApprovalService`'s correct revocation. This is a deployment-time risk to flag to whoever owns the backend release, **not something to change in this read-only phase**.

---

## 3. Gaps to implement

Ordered by what blocks the pilot.

| # | Gap | Where | Blocks pilot? |
|---|---|---|---|
| G1 | **Zero `License` rows.** `BatchController.create()` needs `LicenseStatus.ACTIVE`. | data / `BatchController.ts:22` | **Yes** |
| G2 | **No `EXPORTER` business.** Only one `LOCAL_BUYER` exists. | data | **Yes** |
| G3 | **`batch.plotId` / `farmId` / `plotCommodityId` never written.** Batch→plot link is schema-only. | `BatchController.create()` | **Yes** |
| G4 | **No plot geometry.** 0 of 483 plots have their own `boundary`; all inherit the farm polygon. No plot `geoId` field exists. | `Plot.ts`, data | **Yes** — see §3.1 |
| G5 | **No production baseline.** 0 of 483 `plot_commodity` rows have `estimatedAnnualProduction`, `unitOfMeasurement`, `plantedAreaHa` or `numberOfTrees`. | data | **Yes** — see §3.2 |
| G6 | **No external-ID / idempotency columns anywhere.** No `traceTransactionId`, no `sourceSystem`, no version on `Batch`/`Transfer`/`Shipment`. | entities | **Yes** |
| G7 | **`shipment` has no exporter/buyer/operator field.** | `Shipment.ts` | No, but cripples the pilot's step 4 |
| G8 | **Transfer quantity checked per-row, not cumulatively.** | `TransferController.ts:20` | No, but breaks "reconcile quantities" |
| G9 | **DDS emits every farm of every farmer**, not the supplying plots. | `ShipmentController.getDdsData()` | No, but wrong DDS |
| G10 | **No warehouse balance ledger.** Only `BatchStatus.WAREHOUSE`. | — | No for this pilot; **yes** for Trace parity |
| G11 | **No structured harvest season.** `Farm.harvestSeason` and `PlotCommodity.expectedHarvestPeriod` are free text. | entities | No |
| G12 | **Batch QR carries no plot/farm/shipment/Trace identifiers.** | `BatchController.ts:44` | No |
| G13 | **No Trace client, route, service, entity or config.** | — | **Yes** |
| G14 | Migration 2038 not applied to production; `synchronize` on by default. | `data-source.ts:77`, `migrations/2038_*` | No for read-only; **yes** before deploy |

### 3.1 Why plot identification cannot use GeoID

This is the most consequential finding for the contract design.

`Farm.geoId` is a FAO OpenForis GeoID — content-addressed from the farm polygon, unique, PII-free, and already embedded in the farm QR. It is the obvious join key between Trace and CMIS.

**But `Plot` has no `geoId` column, and `plot.boundary` is NULL for all 483 rows.** Every plot shares its farm's polygon. Since a GeoID is derived from geometry, two plots on the same farm would produce the *same* GeoID — so a plot-level GeoID is not merely missing, it is currently *uncomputable*.

Therefore the contract must key on **`Plot.id` (the CMIS UUID)**, optionally carrying `farm.geoId` as a secondary corroborating key. Trace will need to store and return CMIS plot UUIDs.

### 3.2 Why the quantity reconciliation test is weaker than it looks

The pilot criterion "reconcile quantities" has two possible meanings:

1. **Transfer arithmetic** — does the sum of custody movements equal the batch weight? This is computable today (`TransferController.getReconciliation()`), though see G8/G9.
2. **Plot capacity** — is the quantity claimed from a plot plausible against what that plot can produce? This is **impossible**: `estimatedAnnualProduction` is NULL on all 483 rows, and `Farm.averageYield` is free text (`'1.6'`, `'1 team'`, `'875kg'`, `'helf ton'`, `'10 - 15 Plastic bags'`).

So the pilot can prove (1) but not (2). The "flag missing evidence" criterion therefore currently produces a **non-blocking warning**, not a block, because a missing baseline cannot distinguish "no baseline recorded" from "quantity exceeds capacity." Anyone reading a green pilot result must know this.

---

## 4. Proposed API contract

Two directions are possible. **For a read-only pilot, pull is safer**: CMIS reads from Trace on a schedule, and nothing can write to Trace. Push (Trace → CMIS) is the production shape, and the contract below is written so the same record works either way.

### 4.1 Endpoints

```
POST /api/integrations/trace/transactions/import     (push, idempotent, bulk-capable)
GET  /api/integrations/trace/transactions            (pull, cursor-paginated)
POST /api/integrations/trace/reconcile               (dry-run diff, writes nothing)
GET  /api/integrations/trace/import-runs/:id         (audit of a past run)
```

All four sit behind `authMiddleware()` with an `ADMIN`-only role, plus a separate machine credential for the Trace caller. Never reuse a user JWT for a machine-to-machine path.

### 4.2 Record shape

```jsonc
{
  "sourceSystem": "LACRA_TRACE",
  "schemaVersion": "1.0",

  // ── Identity (idempotency) ──────────────────────────────────────────────
  "traceTransactionId": "TRX-2026-000123",   // Trace's immutable ID — THE dedup key
  "traceTransactionVersion": 2,               // 1 = original, ++ on correction
  "status": "ACCEPTED",                       // only ACCEPTED is importable
  "acceptedAt": "2026-12-01T09:14:00Z",

  // ── Lineage ─────────────────────────────────────────────────────────────
  "parentTraceTransactionId": null,           // split/merge provenance
  "transactionType": "PURCHASE",              // PURCHASE | SALE | TRANSFER | SPLIT | MERGE

  // ── Timing ──────────────────────────────────────────────────────────────
  "transactionTime": "2026-12-01T08:55:00Z",  // when goods changed hands
  "productionDateRange": { "from": "2026-10-15", "to": "2026-11-28" },
  "harvestSeason": { "traceSeasonId": "2026-MAIN", "label": "2026 Main Crop" },

  // ── Commodity & quantity ────────────────────────────────────────────────
  "commodity": { "traceCommodityCode": "COCOA", "cmisCommodityName": "Cocoa" },
  "netWeight": { "value": 850.000, "unit": "KG" },   // net, not gross; note tare policy

  // ── Parties ─────────────────────────────────────────────────────────────
  "seller": {
    "traceBusinessId": "TB-0001",
    "businessType": "FARMER",                 // FARMER | LOCAL_BUYER | COOPERATIVE
    "cmisFarmerId": "uuid",                   // when seller is a farmer
    "cmisBusinessId": null
  },
  "buyer": {
    "traceBusinessId": "TB-0042",
    "businessType": "LOCAL_BUYER",
    "cmisFarmerId": null,
    "cmisBusinessId": "uuid"
  },

  // ── Source land — the part CMIS currently cannot receive ────────────────
  "sourcePlots": [
    { "cmisPlotId": "7609a8ec-…", "cmisFarmId": "ea7bc9a0-…",
      "farmGeoId": "019f…", "allocatedNetWeightKg": 500.000 },
    { "cmisPlotId": "f4cb1c9d-…", "cmisFarmId": "287f25ca-…",
      "farmGeoId": "019f…", "allocatedNetWeightKg": 350.000 }
  ],

  // ── Optional batch linkage (when Trace already grouped the goods) ───────
  "links": { "traceBatchId": "TBT-0099", "cmisBatchId": null }
}
```

### 4.3 Field-by-field rationale

| Field | Why it is in the contract |
|---|---|
| `traceTransactionId` | The only stable dedup key. Must be Trace's own immutable ID, never a CMIS-generated one. |
| `traceTransactionVersion` | Lets a correction arrive on the same ID without a new identity. Without it, corrections are indistinguishable from duplicates. |
| `acceptedAt` vs `transactionTime` | Mirrors the pattern CMIS already uses in `FieldEvent` (`capturedAt` vs `receivedAt`): the event time and the ingestion time answer different questions and must not be conflated. Ordering must use `transactionTime`. |
| `parentTraceTransactionId` | Split and merge are real in cocoa aggregation. Without lineage, a merge cannot be reconciled against its inputs. |
| `sourcePlots[]` with `allocatedNetWeightKg` | A purchase covering two plots needs a *per-plot* weight split, not just a list. Without the allocation, quantity reconciliation against land is impossible — the same reason `ShipmentPlotSource` carries `declaredQuantityKg`. |
| `netWeight.unit` | CMIS works in kg (`batch.weightKg`, `transfer.quantityKg`). Trace must state its unit explicitly and its rounding policy; silent unit assumptions are how 1.0 vs 1,000 errors enter a ledger. |
| `productionDateRange` | EUDR needs the production period, which is not the transaction date. CMIS has no column for it today. |
| `harvestSeason` | Trace models seasons structurally; CMIS has free text only. Import the Trace season ID so the two can be joined later. |
| `commodity.traceCommodityCode` + `cmisCommodityName` | CMIS has exactly 3 commodity rows. Send both so an unmapped Trace code is visible as a mismatch rather than silently becoming "Other". |

### 4.4 Required new CMIS columns (not implemented in this phase)

Minimal set to make the contract storable:

```
batch.traceBatchId            varchar  UNIQUE NULL
transfer.traceTransactionId   varchar  NULL      -- unique per sourceSystem
transfer.traceTransactionVersion int   DEFAULT 1
transfer.sourceSystem         varchar  NULL      -- 'LACRA_TRACE'
transfer.parentTransferId     uuid     NULL      -- lineage
transfer.productionDateFrom   date     NULL
transfer.productionDateTo     date     NULL
transfer.traceSeasonId        varchar  NULL
transfer.importRunId          uuid     NULL      -- links to the audit row
UNIQUE (sourceSystem, traceTransactionId, traceTransactionVersion)
```

Plus an audit entity modelled on the existing `ExporterImportRun` (`source`, `isDryRun`, `performedByUserId`, `matchedCount`, `addedCount`, `conflictCount`, `totalSourceRecords`, `detailsJson`, `createdAt`) — that pattern already exists three times in this codebase and should be reused rather than reinvented.

---

## 5. Retries, corrections and duplicate imports

The rules below follow patterns already proven in this codebase, so they are not novel mechanisms.

### 5.1 Retry (same payload arriving twice)

Idempotency key: **`(sourceSystem, traceTransactionId, traceTransactionVersion)`**, enforced by a database unique index — the same construction as `FieldEvent`'s `@Index(["enumeratorId","eventId"], { unique: true })`.

- Identical payload re-POSTed → `200 { outcome: "DUPLICATE_IGNORED" }`. No row written, no counter incremented.
- Transport failure before commit → the client retries with the **same** key; worst case is `DUPLICATE_IGNORED`.
- Never generate a new key on retry. That is the single most common way this breaks.

### 5.2 Duplicate via two transports

If push and pull both deliver the same transaction, they collide on the same key and one wins. The pull cursor is then advanced past it.

### 5.3 Same ID, different payload (tamper / silent edit)

Compute a canonical hash of the payload (sorted keys, as `canonicalJson.ts` already does in the paused work) and store it. On re-import with a matching key but a **different** hash and an **unchanged** version number:

→ **Refuse.** `409 { outcome: "PAYLOAD_MISMATCH" }`, log both hashes in the import run, alert. Do not apply, do not overwrite. A payload that changes without a version bump is either a bug or an attack; neither should be absorbed silently.

### 5.4 Correction (legitimate version bump)

Incoming `traceTransactionVersion` > stored version:

- If the stored transfer is **not yet consumed** by a shipment or approval → supersede. Keep the old row, mark it superseded (`supersededById`), insert the new one. Never mutate in place: the audit trail is the product.
- If the stored transfer **is** already consumed downstream → **refuse the automatic supersede.** `409 { outcome: "CORRECTION_CONFLICT" }` and route to a human reconciliation queue.

This mirrors the currency rule already used in `EudrReviewService.buildInputs()`: a review counts only if it is final *and* its `geometryHash` still matches the current geometry. The same discipline — "a newer record wins only if nothing downstream depended on the older one" — applies here.

### 5.5 Transactional boundaries

- One import runs inside **one database transaction**, and the audit row is written **before** the commit (the same ordering used in `scripts/reconcile_offline_queue.py`, where the audit record lands on disk first).
- Per-record outcome, not per-request: a 500-record import where 3 fail must commit 497 and report 3. Never all-or-nothing on a bulk endpoint, or one bad row blocks the whole day's data.
- Import runs are re-runnable. A second run against the same source finds everything `DUPLICATE_IGNORED` and changes nothing.

### 5.6 Unaccepted transactions

Only `status: "ACCEPTED"` is imported. `PENDING`, `REJECTED` and `VOIDED` are recorded in the import run as skipped, with the reason, so a later review can see that they existed. Never import a rejected transaction "for completeness" — an EUDR statement must not cite goods whose transaction Trace did not accept.

---

## 6. Pilot design

### 6.1 Test data

Two cocoa plots, different farms, same county, both `geometryStatus = Valid`. Selected from the live register:

| Role | Plot | Farm | County | Area |
|---|---|---|---|---|
| Plot A | `7609a8ec…` — Karfina Farm | `ea7bc9a0…` Karfina Farm | Grand Gedeh | 10.496 ha |
| Plot B | `f4cb1c9d…` — Breeze farm | `287f25ca…` Breeze farm | Grand Gedeh | 9.575 ha |

Both carry an active `Cocoa` `plot_commodity` row. No real farmer PII is needed for the pilot — the pilot operates on `plotId` / `farmId` only.

**Blockers to clear first (test-data only, not production):**
1. One `EXPORTER` `Business` row (for transfer target and shipment operator).
2. One `ACTIVE` `License` row for the creating user (G1).
3. A `LocalMedia`/test record — none needed; batches carry no media requirement.

### 6.2 Steps

| # | Actor | Action | Where |
|---|---|---|---|
| 1 | Trace | Record purchase #1 from Plot A, net weight e.g. 500.000 kg, production range Oct–Nov 2026 | Trace |
| 2 | Trace | Record purchase #2 from Plot B, net weight 350.000 kg, same range | Trace |
| 3 | CMIS | Import both accepted transactions; store against the two `cmisPlotId`s | new import path (§4) |
| 4 | CMIS | Create one batch of 850.000 kg cocoa with `plotId` set for both sources (**requires G3**) | `POST /api/batches` |
| 5 | Trace or CMIS | Combine into one batch; verify Trace batch ID ↔ CMIS `batchId` | — |
| 6 | CMIS | `PURCHASE` transfer 850.000 kg to the exporter, recording `toBusinessId` and `sourcePlotId` | `POST /api/transfers` |
| 7 | CMIS | `HANDOVER` to the exporter's warehouse; confirm `currentHolder` flips | `POST /api/transfers` |
| 8 | CMIS | Create shipment draft for the batch | `POST /api/shipments` |
| 9 | CMIS | Read back the trace, the reconciliation and the custody chain | see 6.3 |

### 6.3 Pass criteria and how each is measured

| Criterion | Measured by | Passes today? |
|---|---|---|
| Shipment traces back to **both** plots | `GET /api/shipments/:id` → batches → `plotId` | **No.** No plot link exists (G3). Today it reaches `farmers → all farms`, not plots. |
| Quantities reconcile | `GET /api/transfers/reconciliation?batchId=` → `varianceKg` within tolerance | **Partly.** The endpoint exists; G8 lets over-transfer through the write path, and G5 means capacity cannot be checked. |
| Custody trail shown | `GET /api/batches/:id/custody-history` → ordered chain + `currentHolder` | **Yes.** This endpoint works as written. |
| Missing evidence flagged **before** DDS | `EudrStatusService.isBlockingStatus` + `NO_PRODUCTION_BASELINE` | **No.** Because all 483 baselines are NULL, a missing baseline is a *warning*, not a block (G5). |

**So the pilot, run today, would pass 1 of 4 criteria.** That is a useful baseline result, not a failure of the review — it tells you exactly which three gaps are load-bearing.

### 6.4 Expected output on failure

Each failed criterion should name the specific missing link, not return a generic error:
- `TRACE_BACK_TO_PLOT_FAILED: batch.hasNoPlotId — batch created via farmersIds only`
- `CAPACITY_UNVERIFIABLE: plot_commodity.estimatedAnnualProduction IS NULL for both source plots`
- `MISSING_EVIDENCE_WARNING_NOT_BLOCK: no production baseline to compare 850.000 kg against`

That diagnostic quality is the difference between a pilot that informs the Trace review and one that just says "failed."

---

## 7. Questions for the Trace backend review

Grouped so the session can be timeboxed. Answers here determine whether the contract in §4 survives contact with reality.

### 7.1 Identity and join keys — blocking

1. **Does Trace store a CMIS plot identifier?** If so, is it `Plot.id` (UUID), a farm GeoID, or Trace's own plot registry ID? *(CMIS cannot supply a plot-level GeoID — see §3.1.)*
2. **What is the format and scope of `traceTransactionId`?** Globally unique, or unique per season/tenant?
3. **Does Trace have a business/organisation identifier, and does it correspond to CMIS `Business.registrationNumber` (unique) or `License.licenseNumber`?**
4. **How are farmers represented in Trace?** CMIS has both `Farmer.farmerId` (`LACRA-XXXXXXXX`) and `Farmer.id` (UUID). Which does Trace hold?

### 7.2 Transaction semantics — blocking

5. **What is the full transaction status lifecycle?** Is `ACCEPTED` terminal? Can an accepted transaction later be voided?
6. **Does a correction mutate the record or produce a new version/id?** This decides retry vs correction (§5.3 vs §5.4).
7. **Is `netWeight` net of tare, and in what unit? What is the rounding policy?**
8. **Does Trace model split/merge explicitly, and is parent lineage exposed via API?**
9. **`PURCHASE` vs `SALE` vs `TRANSFER`** — what is the canonical direction convention? A mis-signed direction flips the whole custody chain.
10. **Is there a separate "accepted" timestamp from the transaction timestamp?** CMIS needs both (§4.2).

### 7.3 Season and production — blocking for EUDR

11. **How are harvest seasons identified** — ID, code, date range, or all three? Is a season global or per-commodity/per-region?
12. **Does Trace hold a production date or only the transaction date?** EUDR needs the production period.
13. **Does Trace hold any per-plot capacity or expected yield?** If yes, that could fill CMIS's empty baseline (G5) and change the pilot from 1/4 to 3/4.

### 7.4 Land and geometry

14. **What geometry does Trace hold per plot** — polygon, centroid, or none?
15. **Can Trace return a per-plot polygon** that CMIS could use to populate the empty `plot.boundary`, or is land reference always farm-level?
16. **Is there a shared, stable land identifier** between the two systems today, or would one have to be introduced?

### 7.5 Integration mechanics

17. **Push, pull, or both?** Webhook availability and retry/redelivery semantics if push.
18. **Auth model** — OAuth client credentials, static API key, mTLS? What scopes exist for a read-only integration?
19. **Rate limits, page size, backfill window.** How far back can CMIS read on first sync?
20. **Is the API versioned, and what is the deprecation policy?**
21. **Sandbox/staging availability** with representative data, so the pilot does not require writing to the live Trace tenant.
22. **Idempotency support on Trace's side** — can a retried *outbound* call from CMIS be safely repeated?

### 7.6 Parity and scope

23. **Trace "balances"** — is a balance a per-holder ledger of accepted weight, or something else? *(CMIS has no equivalent at all — G10. Understanding this determines whether a ledger table is needed or a batch-status view suffices.)*
24. **Is Trace the system of record for purchases, or does CMIS remain authoritative for land and Trace for goods?** This decides which system wins on a conflict, and the contract's correction rules depend on it.
25. **Who authorises sending CMIS records to Trace** — inverted direction — and with what scope? *(Explicitly out of scope for this phase, but needed before the workflow is agreed.)*

---

## 8. What requires access to the deployed Trace backend

I could not verify any of the following, and none of it is inferable from the CMIS repositories:

| Item | Why it needs Trace |
|---|---|
| The actual API surface, endpoint paths, HTTP verbs | No Trace spec, client or fixture exists in either repo. |
| Auth scheme and credential scopes | Unknown; CMIS has no Trace credential of any kind. |
| Transaction status enum and lifecycle | Cannot be inferred. The contract's "only ACCEPTED" rule is a *proposal*. |
| `traceTransactionId` format and uniqueness scope | Determines whether the dedup key in §5.1 is sound. |
| Correction semantics (mutate vs supersede) | Decides §5.4. |
| Weight unit, tare and rounding | Cannot be safely assumed. |
| Harvest-season model | CMIS has free text only; the mapping is unknown. |
| Per-plot capacity / expected yield | If Trace has it, it closes CMIS G5. |
| Whether Trace holds plot-level geometry or GeoIDs | Decides the join key in §4.2. |
| Balance semantics | No CMIS equivalent exists to compare against. |
| Rate limits, pagination, backfill window | Unknown. |
| Sandbox tenant availability | Needed to run the pilot without touching live Trace data. |
| System-of-record precedence on conflict | A governance answer, not a technical one. |

**Everything in §2 was verified locally and read-only.** Everything in §7 is open.

---

## 9. Read-only attestation

- No CMIS source file was modified.
- No database row was inserted, updated or deleted. Every statement issued was a `SELECT`; the only other statement executed was `information_schema` introspection.
- The paused migration `2038_shipment_sourcing_approval_dds/` and the seven uncommitted backend files remain uncommitted and untouched.
- Nothing was deployed.
