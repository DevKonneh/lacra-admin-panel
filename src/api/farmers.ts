import apiClient from './client';
import type { ApiResponse } from './types';

/**
 * Multi-commodity-per-farm model (Plot <-> Commodity via PlotCommodity).
 * Mirrors the backend entities in gh-backend-clone/src/entities/
 * Plot.ts and PlotCommodity.ts. A commodity never "owns" the farm record
 * — it's always reached through farm.plots[].plotCommodities[].
 *
 * NOTE: only the type declarations needed by FarmerProfile.tsx's
 * "Registered Farms" section are added here for now (no new API calls or
 * other farmers.ts changes) — kept minimal and isolated.
 */
export type CommodityRole = 'Primary' | 'Secondary';
export type CroppingSystem = 'Monocrop' | 'Mixed' | 'Intercropped';
export type ProductionStatus =
    | 'Not Yet Productive'
    | 'Producing'
    | 'Declining'
    | 'Dormant / Off-season'
    | 'Abandoned';

export interface PlotCommodity {
    id: string;
    plotId: string;
    commodityId: string;
    commodityName: string;
    role: CommodityRole;
    croppingSystem: CroppingSystem;
    plantedAreaHa?: number | null;
    plantingYear?: number | null;
    numberOfTrees?: number | null;
    estimatedAnnualProduction?: number | null;
    unitOfMeasurement?: string;
    productionStatus: ProductionStatus;
    expectedHarvestPeriod?: string;
    isActive: boolean;
    createdAt?: string;
    updatedAt?: string;
}

export interface Plot {
    id: string;
    name: string;
    farmId: string;
    boundary?: { type: string; coordinates: any } | null;
    areaHa?: number | null;
    isDefault: boolean;
    isActive: boolean;
    plotCommodities: PlotCommodity[];
    createdAt?: string;
    updatedAt?: string;
}

export interface Farm {
    id: string;
    name: string;
    cropType: string;
    location: {
        type: string;
        coordinates: any;
    };
    totalAreaHa?: number;
    farmNotes?: string;
    manualSizeInput?: string;
    manualSizeUnit?: string;
    ownershipType?: string;
    ownershipDocument?: string;
    farmRegistrationStatus?: string;
    numberOfTrees?: number;
    yearsInCultivation?: number;
    harvestSeason?: string;
    averageYield?: string;
    useChemicals?: boolean;
    extensionServices?: boolean;
    farmAddress?: string;
    farmPhotos?: string[];
    /**
     * EUDR-style boundary evidence: one geotagged photo per captured
     * boundary point (minimum 4), attached via the mobile app's
     * "Point + Photo" mapping mode (see PUT /farms/:id/boundary-evidence).
     */
    boundaryEvidence?: {
        sequence: number;
        lat: number;
        lng: number;
        accuracy?: number;
        timestamp?: string;
        photoUrl: string;
    }[];
    riskLevel?: 'Low' | 'Medium' | 'High';
    lastRiskAssessmentDate?: string;
    /**
     * Provenance of the farm's risk result, resolved server-side by the shared
     * `deriveAssessmentStatus()` helper (backend `services/AssessmentStatus.ts`).
     *
     * WHY THIS EXISTS: `riskLevel` is a DB column that DEFAULTs to 'Low', and
     * `lastRiskAssessmentDate` only proves that *an* assessment was recorded —
     * not that it was verified (the retired mock path also stamped that date).
     * So `riskLevel` alone cannot distinguish a real Low verdict from an
     * unassessed default, and rendering it as a rating is wrong.
     *
     *   'verified'              -> a live Whisp result, verified, not flagged.
     *                              Only this state may be shown as a rating.
     *   'unverified_historical' -> a result exists but cannot be trusted as
     *                              verified (legacy, mock-derived, or flagged).
     *   'never_assessed'        -> no assessment recorded at all.
     *
     * Optional because older/partial payloads may omit it; `isAssessed()` in
     * utils/riskStatus.ts falls back to `lastRiskAssessmentDate` when absent.
     */
    assessmentStatus?: 'verified' | 'unverified_historical' | 'never_assessed';
    createdAt: string;
    updatedAt?: string;
    /** One farm -> many plots -> many commodities (see types above). */
    plots?: Plot[];

    // --- GPS polygon / farm-area geometry validation (see GeometryValidationService
    // on the backend, entities/Farm.ts). Cached result of the most recent
    // validation run — used to power the "Farms with valid polygons" /
    // "Farms needing correction" dashboard indicators (FarmsList.tsx,
    // ReportsController.ts's complianceStatusWhereSql) and the Data
    // Correction Queue (DataCorrectionQueue.tsx), to display calculated
    // vs. declared area, GPS accuracy, coordinate count and overlap
    // status without re-running validation on the client. These are the
    // minimal fields Task 3's compliance/geometry screens need; other
    // in-progress Farm fields are intentionally NOT added here yet.
    geometryStatus?: 'Valid' | 'Needs Review' | 'Invalid' | 'Missing';
    calculatedAreaHa?: number | null;
    areaDifferenceHa?: number | null;
    areaDifferencePercent?: number | null;
    gpsAccuracyM?: number | null;
    coordinateCount?: number;
    overlapsExistingFarm?: boolean;
    /**
     * Manual boundary-review flag. Set by the backend when a boundary needs a
     * human decision (see entities/Farm.ts boundaryReviewFlag/boundaryReviewReason).
     * Used by the Verified Farmer List to exclude farms still awaiting that
     * review — a farm under review is not yet a requirement-meeting record.
     */
    boundaryReviewFlag?: boolean;
    boundaryReviewReason?: string | null;
}

export interface Farmer {
    id: string;
    farmerId?: string;
    firstName: string;
    lastName: string;
    email?: string;
    phoneNumber: string;
    gender?: string;
    dob?: string;
    nationality?: string;
    nationalId?: string;
    /** Driver License / National ID card / Passport / Voting ID / Other */
    idType?: string;
    /** Free-text label when idType === 'Other' */
    idTypeOther?: string;
    country?: string;
    district?: string;
    community?: string;
    region?: string;
    directions?: string;
    enumeratorName?: string;
    enumeratorId?: string;
    latitude?: string;
    longitude?: string;
    consent?: boolean;
    identityStatus?: 'Verified' | 'Unverified' | 'Conflict';
    /**
     * Identity Verification metadata (see FarmerController's Identity
     * Verification feature / entities/Farmer.ts). Always present in the
     * API response already (the backend entity has these columns and
     * getOne()/getVerificationStatus responses return the full entity) —
     * just not previously typed on the frontend. Added here (additive,
     * optional) so the Farmer Profile's "Identity & Documents" tab can
     * surface *why* a status was set and who/when, without duplicating
     * that logic — the full history instead lives in the audit log
     * (see api/farmerAuditLog.ts).
     */
    identityStatusReason?: string | null;
    identityVerifiedAt?: string | null;
    identityVerifiedByName?: string | null;
    profilePhoto?: string;
    idPhoto?: string;
    farmSelfie?: string;
    signature?: string;
    otherId?: string;
    address?: string;
    cooperativeName?: string;
    cooperativeId?: string;
    qrCode?: string; // For newly registered farmers
    isActive?: boolean;
    createdAt?: string;
    updatedAt?: string;
    farms: Farm[];
}

export const createFarmer = async (data: any) => {
    return apiClient.post<ApiResponse<Farmer>>('/farmers', data);
};

/**
 * Mirrors the backend's CommodityInput shape (see
 * gh-backend-clone/src/services/CommodityService.ts) — the per-commodity
 * row sent when creating/updating a farm's multi-commodity plot
 * structure. Used by CreateFarm.tsx's "Add Commodity" form rows; numeric
 * fields accept `string` too since native number inputs round-trip
 * through react-hook-form as strings before the caller converts them.
 */
export interface CommodityFormEntry {
    commodityName: string;
    role?: CommodityRole | string;
    croppingSystem?: CroppingSystem | string;
    plantedAreaHa?: number | string;
    plantingYear?: number | string;
    numberOfTrees?: number | string;
    estimatedAnnualProduction?: number | string;
    unitOfMeasurement?: string;
    productionStatus?: ProductionStatus | string;
    expectedHarvestPeriod?: string;
    // Grouping / physical-plot fields (see CommodityService.ts)
    plotGroup?: string;
    plotName?: string;
    plotBoundary?: any;
    plotAreaHa?: number | string;
    // For updates to an existing PlotCommodity row
    id?: string;
    isActive?: boolean;
}

/**
 * Lightweight "possible matches" projection returned by
 * GET /farmers/search (see FarmerController.search() on the backend) —
 * used by the "Add Farm to Existing Farmer" flow (FindFarmerScreen.tsx)
 * to let the enumerator pick the right returning farmer by Farmer ID,
 * phone, National ID, name, county/district/community, or scanned QR
 * payload, without fetching each candidate's full record.
 */
export interface FarmerSearchResult {
    id: string;
    farmerId?: string;
    fullName: string;
    profilePhoto?: string;
    phoneNumber?: string;
    county?: string;
    district?: string;
    community?: string;
    farmCount: number;
    commodities: string[];
    isActive?: boolean;
}

export const searchFarmers = async (params: { query?: string; qrPayload?: string }) => {
    return apiClient.get<ApiResponse<FarmerSearchResult[]>>('/farmers/search', {
        params: {
            q: params.query,
            qr: params.qrPayload,
        },
    });
};

export const getFarmers = async () => {
    return apiClient.get<ApiResponse<Farmer[]>>('/farmers');
};

export const getFarmer = async (id: string) => {
    return apiClient.get<ApiResponse<Farmer>>(`/farmers/${id}`);
};

export const updateFarmer = async (id: string, data: Partial<Farmer>) => {
    return apiClient.put<ApiResponse<Farmer>>(`/farmers/${id}`, data);
};

export const setFarmerActiveStatus = async (id: string, isActive: boolean) => {
    return apiClient.patch<ApiResponse<Farmer>>(`/farmers/${id}/status`, { isActive });
};

/**
 * Downloads the full Farmer & Farm Registry as a CSV file (ADMIN-only on
 * the backend). Uses `responseType: 'blob'` + a temporary object URL
 * because this endpoint requires the Authorization header, which a plain
 * `<a href>` navigation cannot send — axios attaches it via the request
 * interceptor in `client.ts`, then we trigger the browser's save dialog
 * manually from the resulting blob.
 */
export const downloadFarmersFarmsCsv = async () => {
    const response = await apiClient.get('/export/farmers-farms.csv', {
        responseType: 'blob',
    });

    // Prefer the filename the backend suggests via Content-Disposition,
    // falling back to a sensible default if it's ever missing.
    const disposition = response.headers['content-disposition'] as string | undefined;
    const match = disposition?.match(/filename="?([^"]+)"?/);
    const filename = match?.[1] || `lacra_farmer_farm_registry_${new Date().toISOString().slice(0, 10)}.csv`;

    const blob = new Blob([response.data], { type: 'text/csv;charset=utf-8' });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
};
