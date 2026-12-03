import type { Farmer, Farm } from '../../api/farmers';
import { farmerFullName } from './farmerListHelpers';

/**
 * Selective export of farmer records as JSON or GeoJSON.
 *
 * WHY THIS EXISTS: the registry already has a whole-registry CSV export
 * (GET /export/farmers-farms.csv, ADMIN-only), but there was no way to pick
 * a subset of farmers and take their records away as machine-readable data.
 * Partners (EUDR due-diligence, county offices, researchers) routinely ask
 * for "these 40 farmers" as JSON or as something a GIS can open.
 *
 * DESIGN NOTES:
 *  - GeoJSON emits one Feature per FARM, not per farmer, because the polygon
 *    lives on the farm (`farm.location`). A farmer with three farms yields
 *    three features, each carrying that farmer's identity properties. This is
 *    what makes the file usable in QGIS/ArcGIS without post-processing.
 *  - Farms with no usable geometry are SKIPPED rather than written as
 *    features with null geometry. A null-geometry feature is valid GeoJSON
 *    but breaks most GIS tools' zoom-to-layer, and silently mixing them in
 *    would misrepresent coverage. The caller gets the count so the UI can
 *    say so plainly.
 *  - The JSON export keeps farmers and farms nested exactly as the API
 *    returns them, so it round-trips against `Farmer` without translation.
 */

/** Shape of a farm's stored GeoJSON geometry (see `Farm['location']`). */
interface GeometryLike {
    type?: unknown;
    coordinates?: unknown;
}

/** True when the value is a usable GeoJSON geometry object. */
function isUsableGeometry(value: unknown): boolean {
    if (!value || typeof value !== 'object') return false;
    const geom = value as GeometryLike;
    if (typeof geom.type !== 'string' || geom.type.length === 0) return false;
    // A Point's coordinates is a flat array; Polygon/MultiPolygon nest
    // further. Any non-null array is structurally acceptable here — the
    // server produced it, we are not re-validating the ring winding.
    return Array.isArray(geom.coordinates);
}

export interface ExportBundle {
    /** Pretty-printed JSON text, ready to download. */
    text: string;
    /** MIME type for the Blob. */
    mime: string;
    /** Suggested filename including the date stamp. */
    filename: string;
    /** Farms considered (GeoJSON only). */
    farmCount: number;
    /** Farms omitted for having no usable geometry (GeoJSON only). */
    skippedFarms: number;
}

/** Today's date as YYYY-MM-DD, for filenames. */
function stamp(): string {
    return new Date().toISOString().slice(0, 10);
}

/**
 * Plain JSON: the selected farmers, with their farms nested — the same
 * structure the API returns, so it can be read back as `Farmer[]`.
 */
export function buildFarmersJson(farmers: Farmer[]): ExportBundle {
    const text = JSON.stringify(farmers, null, 2);
    return {
        text,
        mime: 'application/json;charset=utf-8',
        filename: `lacra_farmers_${farmers.length}_${stamp()}.json`,
        farmCount: farmers.reduce((n, f) => n + (f.farms?.length ?? 0), 0),
        skippedFarms: 0,
    };
}

/**
 * GeoJSON FeatureCollection: one Feature per farm that has geometry.
 *
 * The farmer's identity fields are copied onto each feature's properties so a
 * feature is self-describing after it is separated from the file — that is how
 * these files are actually used (filtered, clipped, joined in a GIS).
 */
export function buildFarmersGeoJson(farmers: Farmer[]): ExportBundle {
    const features: Record<string, unknown>[] = [];
    let skipped = 0;

    for (const farmer of farmers) {
        for (const farm of farmer.farms ?? []) {
            const geometry = (farm as Farm).location;
            if (!isUsableGeometry(geometry)) {
                skipped += 1;
                continue;
            }
            features.push({
                type: 'Feature',
                id: farm.id,
                geometry: {
                    type: (geometry as GeometryLike).type,
                    coordinates: (geometry as GeometryLike).coordinates,
                },
                properties: {
                    // farm
                    farmId: farm.id,
                    farmName: farm.name,
                    cropType: farm.cropType,
                    declaredAreaHa: farm.totalAreaHa ?? null,
                    calculatedAreaHa: farm.calculatedAreaHa ?? null,
                    geometryStatus: farm.geometryStatus ?? null,
                    coordinateCount: farm.coordinateCount ?? null,
                    gpsAccuracyM: farm.gpsAccuracyM ?? null,
                    overlapsExistingFarm: farm.overlapsExistingFarm ?? null,
                    boundaryReviewFlag: farm.boundaryReviewFlag ?? null,
                    ownershipType: farm.ownershipType ?? null,
                    farmCreatedAt: farm.createdAt,
                    // farmer
                    farmerRecordId: farmer.id,
                    farmerId: farmer.farmerId ?? null,
                    farmerName: farmerFullName(farmer),
                    gender: farmer.gender ?? null,
                    phoneNumber: farmer.phoneNumber ?? null,
                    county: farmer.region ?? null,
                    district: farmer.district ?? null,
                    community: farmer.community ?? null,
                    identityStatus: farmer.identityStatus ?? null,
                    enumeratorName: farmer.enumeratorName ?? null,
                },
            });
        }
    }

    const collection = {
        type: 'FeatureCollection',
        // Coordinates are WGS84 in the source data; stating it explicitly
        // saves a GIS round-trip of "what CRS is this?".
        crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:OGC:1.3:CRS84' } },
        metadata: {
            generatedAt: new Date().toISOString(),
            source: 'LACRA Commodity Management Information System',
            farmersSelected: farmers.length,
            features: features.length,
            farmsWithoutGeometry: skipped,
        },
        features,
    };

    return {
        text: JSON.stringify(collection, null, 2),
        mime: 'application/geo+json;charset=utf-8',
        filename: `lacra_farms_${features.length}_${stamp()}.geojson`,
        farmCount: features.length,
        skippedFarms: skipped,
    };
}

/**
 * Trigger a browser download for text content.
 *
 * Uses an object URL rather than a data: URI because these payloads can run to
 * several megabytes and data: URIs hit length limits in some browsers.
 */
export function downloadTextFile(filename: string, text: string, mime: string): void {
    const blob = new Blob([text], { type: mime });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
}
