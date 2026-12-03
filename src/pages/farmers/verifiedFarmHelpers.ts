// Shared "does this farm meet requirement?" rule set for the Verified Farmer
// List, kept in its own module so the qualification logic is defined ONCE and
// reused by the page, its summary cards and its CSV export — never re-typed
// inline in JSX where the copies could silently drift apart.
//
// WHY THIS EXISTS / WHAT "VERIFIED" MEANS HERE:
// The admin panel already has an "Identity Verification" area
// (/farmers/verification) — that queue is about WHO the farmer is
// (farmer.identityStatus), and today every farmer in CMIS is still
// identityStatus = 'Unverified', so an *identity*-verified list would be
// empty. "Verified" on this page therefore means the RECORD meets the
// registration requirements — a farm whose boundary geometry actually
// validated, whose commodity and area are known, and whose declared data
// is coherent. That is a DATA/GEOMETRY verdict, not an identity verdict,
// and the UI must never conflate the two.
//
// The rule set below mirrors, term for term, the SQL that was run against
// production to size the population (212 of 283 farms qualify):
//
//   f."geometryStatus" = 'Valid'
//   AND f."cropType" IS NOT NULL
//   AND f."calculatedAreaHa" IS NOT NULL AND f."calculatedAreaHa" >= 0.05
//   AND f."totalAreaHa" IS NOT NULL
//   AND coalesce(f."overlapsExistingFarm", false) = false
//   AND coalesce(f."boundaryReviewFlag", false) = false
//   AND fa.consent = true
//   AND coalesce(fa."isActive", true) = true
//
// Keep these two in sync. If the rule changes, change it here and re-run
// the equivalent SQL before trusting the numbers the page reports.

import type { Farm, Farmer } from '../../api/farmers';

/**
 * Minimum calculated (polygon) area, in hectares, for a farm to count as a
 * real mapped plot. Below this the polygon is degenerate — 21 farms in the
 * registry sit under 0.05 ha (the smallest is 17 m², roughly 4×4 m). They
 * also round to "0.0" in the profile's one-decimal area display, which is
 * exactly the defect this threshold keeps out of the verified list.
 */
export const MIN_VERIFIED_AREA_HA = 0.05;

export type RequirementId =
    | 'ACTIVE_FARMER'
    | 'CONSENT'
    | 'GEOMETRY_VALID'
    | 'CROP_KNOWN'
    | 'AREA_CALCULATED'
    | 'AREA_MINIMUM'
    | 'AREA_DECLARED'
    | 'NO_OVERLAP'
    | 'NO_BOUNDARY_REVIEW';

export interface RequirementDefinition {
    id: RequirementId;
    /** Short chip/label text. */
    label: string;
    /** Plain-language explanation of what the rule actually checks. */
    description: string;
}

/**
 * The ordered checklist shown to reviewers, so the page can explain exactly
 * why a farm is (or is not) counted rather than presenting an opaque filter.
 */
export const REQUIREMENTS: RequirementDefinition[] = [
    {
        id: 'ACTIVE_FARMER',
        label: 'Farmer active',
        description: 'The farmer record is not deactivated.',
    },
    {
        id: 'CONSENT',
        label: 'Consent recorded',
        description: 'The farmer gave recorded consent at registration.',
    },
    {
        id: 'GEOMETRY_VALID',
        label: 'Boundary validated',
        description: 'The GPS boundary passed geometry validation (geometryStatus = Valid).',
    },
    {
        id: 'CROP_KNOWN',
        label: 'Commodity known',
        description: 'The farm has a known primary commodity (cocoa, coffee or oil palm).',
    },
    {
        id: 'AREA_CALCULATED',
        label: 'Area calculated',
        description: 'A polygon area was computed from the mapped boundary.',
    },
    {
        id: 'AREA_MINIMUM',
        label: `Minimum ${MIN_VERIFIED_AREA_HA} ha`,
        description: `The mapped plot is at least ${MIN_VERIFIED_AREA_HA} ha — below that the polygon is degenerate and shows as 0.0 ha.`,
    },
    {
        id: 'AREA_DECLARED',
        label: 'Area declared',
        description: 'The farmer/enumerator declared a farm size.',
    },
    {
        id: 'NO_OVERLAP',
        label: 'No overlap',
        description: 'The boundary does not overlap another registered farm.',
    },
    {
        id: 'NO_BOUNDARY_REVIEW',
        label: 'No boundary review',
        description: 'The boundary is not flagged for manual review.',
    },
];

/** Per-rule pass/fail, in REQUIREMENTS order. */
export interface RequirementCheck {
    id: RequirementId;
    label: string;
    passed: boolean;
}

export interface VerifiedFarmRow {
    farm: Farm;
    farmer: Farmer;
    /** Calculated (polygon) area in hectares — non-null for every row. */
    areaHa: number;
    checks: RequirementCheck[];
}

export interface RequirementEvaluation {
    qualifies: boolean;
    checks: RequirementCheck[];
    /** Labels of the rules this farm fails, in REQUIREMENTS order. */
    failed: string[];
}

/**
 * Evaluate one farm against the full requirement set.
 *
 * Notes on defensive handling:
 *  - `farm.cropType` is typed non-nullable on the frontend but the column is
 *    nullable in the database (13 farms are null), so it is checked by
 *    truthiness rather than `!== null`.
 *  - `boundaryReviewFlag` / `overlapsExistingFarm` may be absent from older
 *    payloads; treating "absent" as "not flagged" matches the SQL's
 *    `coalesce(..., false) = false`.
 */
export function evaluateFarmRequirements(farm: Farm, farmer: Farmer): RequirementEvaluation {
    const cropType = (farm.cropType ?? '').trim();
    const calculatedAreaHa = farm.calculatedAreaHa;
    const declaredAreaHa = farm.totalAreaHa;

    const results: Record<RequirementId, boolean> = {
        ACTIVE_FARMER: farmer.isActive !== false,
        CONSENT: farmer.consent === true,
        GEOMETRY_VALID: farm.geometryStatus === 'Valid',
        CROP_KNOWN: cropType.length > 0,
        AREA_CALCULATED: calculatedAreaHa != null,
        AREA_MINIMUM:
            calculatedAreaHa != null && Number(calculatedAreaHa) >= MIN_VERIFIED_AREA_HA,
        AREA_DECLARED: declaredAreaHa != null,
        NO_OVERLAP: farm.overlapsExistingFarm !== true,
        NO_BOUNDARY_REVIEW: farm.boundaryReviewFlag !== true,
    };

    const checks: RequirementCheck[] = REQUIREMENTS.map((r) => ({
        id: r.id,
        label: r.label,
        passed: results[r.id],
    }));

    const failed = checks.filter((c) => !c.passed).map((c) => c.label);

    return { qualifies: failed.length === 0, checks, failed };
}

/**
 * Flatten the registry into qualifying farm rows.
 *
 * One row per FARM (not per farmer) because the requirement rules — boundary
 * validity, area, commodity, overlap — are all per-farm properties. A farmer
 * with three farms can therefore have one verified farm and two that are not,
 * and this list must reflect that honestly rather than promoting the whole
 * farmer.
 *
 * Sorted by area descending by default so the most substantial verified
 * holdings surface first.
 */
export function collectVerifiedFarms(farmers: Farmer[]): VerifiedFarmRow[] {
    const rows: VerifiedFarmRow[] = [];

    for (const farmer of farmers) {
        for (const farm of farmer.farms ?? []) {
            const evaluation = evaluateFarmRequirements(farm, farmer);
            if (!evaluation.qualifies) continue;
            rows.push({
                farm,
                farmer,
                areaHa: Number(farm.calculatedAreaHa),
                checks: evaluation.checks,
            });
        }
    }

    return rows.sort((a, b) => b.areaHa - a.areaHa);
}

/** Distinct county names present in a set of verified rows, alphabetically. */
export function distinctCounties(rows: VerifiedFarmRow[]): string[] {
    const set = new Set<string>();
    for (const r of rows) {
        if (r.farmer.region) set.add(r.farmer.region);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
}

/** Distinct crop names present in a set of verified rows, alphabetically. */
export function distinctCrops(rows: VerifiedFarmRow[]): string[] {
    const set = new Set<string>();
    for (const r of rows) {
        const crop = (r.farm.cropType ?? '').trim();
        if (crop) set.add(crop);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
}

/**
 * The subset of dashboard filters that THIS list can honour.
 *
 * Deliberately EXCLUDES `verificationStatus` (identityStatus): identity
 * verification is a separate concern and must never narrow the qualifying
 * list, or the card and the list would silently disagree for a reason that
 * has nothing to do with farm requirements.
 */
export interface CarriedFilters {
    dateFrom?: string;
    dateTo?: string;
    county?: string;
    district?: string;
    commodity?: string;
    gender?: string;
    complianceStatus?: string;
}

/**
 * Mirror of the backend's `complianceStatusWhereSql` (ReportsController),
 * evaluated per farm so a filter carried over from the dashboard narrows the
 * list identically to how it narrowed the count.
 *
 * NOTE: `riskLevel` defaults to "Low" at the database level even for a farm
 * that was never assessed, so `lastRiskAssessmentDate` is the only reliable
 * evidence an assessment actually happened — same rule as the backend.
 */
function matchesComplianceStatus(farm: VerifiedFarmRow['farm'], status: string): boolean {
    const assessed = farm.lastRiskAssessmentDate != null;
    switch (status) {
        case 'Assessment Pending':
            return !assessed;
        case 'Compliant':
            return assessed && farm.riskLevel === 'Low' && farm.geometryStatus === 'Valid';
        case 'High Risk':
            return assessed && farm.riskLevel === 'High';
        case 'Needs Review':
            return assessed && (farm.riskLevel === 'Medium'
                || (farm.riskLevel === 'Low' && farm.geometryStatus !== 'Valid'));
        default:
            return true;
    }
}

/** Inclusive date-only comparison against an ISO timestamp. */
function withinDateRange(iso: string | undefined, from?: string, to?: string): boolean {
    if (!from && !to) return true;
    if (!iso) return false;
    const day = iso.slice(0, 10);
    if (from && day < from.slice(0, 10)) return false;
    if (to && day > to.slice(0, 10)) return false;
    return true;
}

/**
 * Evaluate one qualifying row against the filters carried over from the
 * dashboard. Every check is a no-op when that filter is absent, so an
 * unfiltered visit behaves exactly as before.
 *
 * Date range is applied to the FARM's createdAt, matching how the dashboard's
 * qualifying-farmer count is computed (that count is farm-rooted, unlike
 * totalFarmers which is farmer-rooted).
 */
export function matchesCarriedFilters(row: VerifiedFarmRow, f: CarriedFilters): boolean {
    const farmer = row.farmer;
    const farm = row.farm;

    if (!withinDateRange(farm.createdAt, f.dateFrom, f.dateTo)) return false;

    if (f.county && (farmer.region ?? '').toLowerCase() !== f.county.toLowerCase()) return false;
    if (f.district && (farmer.district ?? '').toLowerCase() !== f.district.toLowerCase()) return false;
    if (f.gender && (farmer.gender ?? '') !== f.gender) return false;

    if (f.commodity) {
        // Backend matches the commodity against cropType OR any active plot
        // commodity. cropType is auto-derived from the primary commodity, so a
        // substring match on it covers the common case without fetching plots.
        const crop = (farm.cropType ?? '').toLowerCase();
        if (!crop.includes(f.commodity.toLowerCase())) return false;
    }

    if (f.complianceStatus && !matchesComplianceStatus(farm, f.complianceStatus)) return false;

    return true;
}

/** Read the carried filters out of a URLSearchParams. */
export function readCarriedFilters(params: URLSearchParams): CarriedFilters {
    const get = (k: string) => {
        const v = params.get(k);
        return v && v.trim() !== '' ? v.trim() : undefined;
    };
    return {
        dateFrom: get('dateFrom'),
        dateTo: get('dateTo'),
        county: get('county'),
        district: get('district'),
        commodity: get('commodity'),
        gender: get('gender'),
        complianceStatus: get('complianceStatus'),
    };
}

/** Human-readable chips describing which carried filters are active. */
export function describeCarriedFilters(f: CarriedFilters): { key: string; label: string }[] {
    const out: { key: string; label: string }[] = [];
    if (f.dateFrom || f.dateTo) {
        out.push({ key: 'date', label: `Registered ${f.dateFrom || '…'} → ${f.dateTo || '…'}` });
    }
    if (f.county) out.push({ key: 'county', label: `County: ${f.county}` });
    if (f.district) out.push({ key: 'district', label: `District: ${f.district}` });
    if (f.commodity) out.push({ key: 'commodity', label: `Commodity: ${f.commodity}` });
    if (f.gender) out.push({ key: 'gender', label: `Gender: ${f.gender}` });
    if (f.complianceStatus) out.push({ key: 'complianceStatus', label: `Compliance: ${f.complianceStatus}` });
    return out;
}

export interface VerifiedSummary {
    farmCount: number;
    farmerCount: number;
    totalAreaHa: number;
    countyCount: number;
    byCrop: { crop: string; count: number; areaHa: number }[];
}

/** Aggregate totals for the summary cards. */
export function summariseVerified(rows: VerifiedFarmRow[]): VerifiedSummary {
    const farmerIds = new Set<string>();
    const countySet = new Set<string>();
    const cropMap = new Map<string, { count: number; areaHa: number }>();
    let totalAreaHa = 0;

    for (const r of rows) {
        farmerIds.add(r.farmer.id);
        if (r.farmer.region) countySet.add(r.farmer.region);
        totalAreaHa += r.areaHa;

        const crop = (r.farm.cropType ?? '').trim() || 'Unspecified';
        const entry = cropMap.get(crop) ?? { count: 0, areaHa: 0 };
        entry.count += 1;
        entry.areaHa += r.areaHa;
        cropMap.set(crop, entry);
    }

    const byCrop = Array.from(cropMap.entries())
        .map(([crop, v]) => ({ crop, count: v.count, areaHa: v.areaHa }))
        .sort((a, b) => b.count - a.count);

    return {
        farmCount: rows.length,
        farmerCount: farmerIds.size,
        totalAreaHa,
        countyCount: countySet.size,
        byCrop,
    };
}

/** CSV-safe cell: quote, and escape embedded quotes. */
function csvCell(value: string | number | null | undefined): string {
    if (value == null) return '';
    const s = String(value);
    return `"${s.replace(/"/g, '""')}"`;
}

/**
 * Build the verified-list CSV entirely client-side from data already on
 * screen — no backend export endpoint needed, and it always matches exactly
 * the rows the reviewer is looking at (same filters applied by the caller).
 */
export function buildVerifiedCsv(rows: VerifiedFarmRow[]): string {
    const header = [
        'Farm ID', 'Farm Name', 'Farmer ID', 'Farmer Name', 'Phone',
        'County', 'District', 'Community', 'Commodity',
        'Declared Area (ha)', 'Calculated Area (ha)', 'No. of Trees',
        'Ownership', 'Boundary Status', 'Date Registered',
    ];

    const lines = rows.map((r) => [
        r.farm.id,
        r.farm.name,
        r.farmer.farmerId ?? '',
        `${r.farmer.firstName} ${r.farmer.lastName}`.trim(),
        r.farmer.phoneNumber ?? '',
        r.farmer.region ?? '',
        r.farmer.district ?? '',
        r.farmer.community ?? '',
        (r.farm.cropType ?? '').trim(),
        r.farm.totalAreaHa ?? '',
        r.areaHa.toFixed(4),
        r.farm.numberOfTrees ?? '',
        r.farm.ownershipType ?? '',
        r.farm.geometryStatus ?? '',
        r.farm.createdAt ?? '',
    ].map(csvCell).join(','));

    return [header.map(csvCell).join(','), ...lines].join('\r\n');
}
