// ---------------------------------------------------------------------------
// The single source of truth for "what documents does this category need,
// and is each one done?"
//
// Why this exists
// ---------------
// The passport-size photograph is special: it is both a licensing document
// (a `documents[...]` key the backend's REQUIRED_DOCUMENT_KEYS check expects)
// and a form field on the applicant record (`buyer.photo`, `agency.signatoryPhoto`,
// `cooperative.repPhoto`, `exporter.signatoryPhoto`) that the confirmation page
// and internal review screens read for identification.
//
// Previously the Supporting Documents step rendered the document list AND a
// separate photo upload, so Local Produce Buyer showed "Passport-size
// Photograph" twice and the missing-count said 4 while the checklist said 3.
//
// This module resolves that by producing ONE ordered list of slots, where the
// photograph is exactly one slot:
//   - Local Produce Buyer  -> the existing `passportPhoto` requirement entry
//   - Agency               -> the existing `agencyHeadPhoto` requirement entry
//   - Cooperative          -> a synthetic slot for `cooperative.repPhoto`
//   - Local/Foreign Exporter -> a synthetic slot for `exporter.signatoryPhoto`
//
// For the first two, reading accepts EITHER the document key or the form field
// (so a draft saved before this fix, which only has the form field populated,
// is recognised as complete), and writing writes the SAME uploaded file to
// both. `documentRequirements.ts` itself is left untouched because the
// backend and the internal Commercial/DG review screens depend on its exact
// key list.
// ---------------------------------------------------------------------------

import type {
    ApplicationCategory,
    ApplicationState,
    UploadedFile,
    BuyerInfo,
    AgencyInfo,
    CooperativeInfo,
    ExporterInfo,
} from './types';
import { DOCUMENT_REQUIREMENTS, type DocumentRequirement } from './documentRequirements';

export interface DocumentSlot extends DocumentRequirement {
    /** The file currently attached to this slot, from whichever source holds it. */
    file: UploadedFile | null;
    /** Attach or clear the file. Writes every source that must stay in sync. */
    setFile: (file: UploadedFile | null) => void;
}

export interface DocumentPlanSetters {
    setDocument: (key: string, value: UploadedFile | null) => void;
    setBuyer: (v: BuyerInfo) => void;
    setAgency: (v: AgencyInfo) => void;
    setCooperative: (v: CooperativeInfo) => void;
    setExporter: (v: ExporterInfo) => void;
}

/** An upload only counts as complete once it has actually finished. */
export function isUploaded(file: UploadedFile | null | undefined): boolean {
    return !!file && file.status === 'done';
}

/** Pick the first file that has finished uploading, scanning the mirrors. */
function firstUploaded(...files: (UploadedFile | null | undefined)[]): UploadedFile | null {
    for (const f of files) if (isUploaded(f)) return f as UploadedFile;
    // Fall back to a not-yet-finished file so the UI can still show progress
    // or an error rather than pretending nothing was chosen.
    for (const f of files) if (f) return f;
    return null;
}

/**
 * The complete, deduplicated document list for a category. Order matches the
 * licensing checklist; the photograph sits where its document entry already
 * appears (never appended a second time).
 */
export function buildDocumentPlan(
    category: ApplicationCategory | '',
    state: ApplicationState,
    setters: DocumentPlanSetters
): DocumentSlot[] {
    if (!category) return [];

    const { setDocument, setBuyer, setAgency, setCooperative, setExporter } = setters;
    const requirements = DOCUMENT_REQUIREMENTS[category] || [];

    const slots: DocumentSlot[] = requirements.map((req) => {
        // --- Local Produce Buyer photograph ---------------------------------
        // One upload populates both documents.passportPhoto (the licensing
        // key the backend validates) and buyer.photo (identity photo).
        if (category === 'LOCAL_BUYER' && req.key === 'passportPhoto') {
            return {
                ...req,
                label: 'Passport-size photograph',
                helpText: 'Recent colour photograph of the applicant, plain background.',
                file: firstUploaded(state.documents.passportPhoto, state.buyer.photo),
                setFile: (file) => {
                    setDocument('passportPhoto', file);
                    setBuyer({ ...state.buyer, photo: file });
                },
            };
        }

        // --- Agency head photograph -----------------------------------------
        if (category === 'AGENCY' && req.key === 'agencyHeadPhoto') {
            return {
                ...req,
                label: 'Passport-size photograph of the agency head',
                helpText: 'Recent colour photograph, plain background.',
                file: firstUploaded(state.documents.agencyHeadPhoto, state.agency.signatoryPhoto),
                setFile: (file) => {
                    setDocument('agencyHeadPhoto', file);
                    setAgency({ ...state.agency, signatoryPhoto: file });
                },
            };
        }

        return {
            ...req,
            file: state.documents[req.key] || null,
            setFile: (file) => setDocument(req.key, file),
        };
    });

    // --- Cooperative representative photograph -------------------------------
    // Not part of the licensing document list (no backend document key), but
    // LACRA has always required it, so it is one extra required slot that
    // writes only the form field.
    if (category === 'COOPERATIVE') {
        slots.push({
            key: '__representativePhoto',
            label: 'Passport-size photograph of the authorised representative',
            required: true,
            accept: 'JPG, PNG',
            acceptAttr: '.jpg,.jpeg,.png',
            maxSizeMb: 2,
            helpText: 'Recent colour photograph, plain background.',
            file: state.cooperative.repPhoto,
            setFile: (file) => setCooperative({ ...state.cooperative, repPhoto: file }),
        });
    }

    // --- Exporter signatory photograph --------------------------------------
    if (category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') {
        slots.push({
            key: '__signatoryPhoto',
            label: 'Passport-size photograph of the authorised signatory',
            required: true,
            accept: 'JPG, PNG',
            acceptAttr: '.jpg,.jpeg,.png',
            maxSizeMb: 2,
            helpText: 'Recent colour photograph, plain background.',
            file: state.exporter.signatoryPhoto,
            setFile: (file) => setExporter({ ...state.exporter, signatoryPhoto: file }),
        });
    }

    return slots;
}

export interface DocumentProgress {
    requiredTotal: number;
    requiredUploaded: number;
    stillNeeded: number;
    /** Optional slots that have a file attached, for display only. */
    optionalUploaded: number;
}

/**
 * Counts used by the checklist, the Supporting Documents "still needed"
 * banner and the Review section. Every requirement is counted exactly once
 * and only a finished upload earns credit.
 */
export function documentProgress(slots: DocumentSlot[]): DocumentProgress {
    const required = slots.filter((s) => s.required);
    const requiredUploaded = required.filter((s) => isUploaded(s.file)).length;
    return {
        requiredTotal: required.length,
        requiredUploaded,
        stillNeeded: required.length - requiredUploaded,
        optionalUploaded: slots.filter((s) => !s.required && isUploaded(s.file)).length,
    };
}

/**
 * Guarantees the submission payload carries every licensing document key the
 * backend's REQUIRED_DOCUMENT_KEYS check looks for.
 *
 * The single photograph writes both `documents[key]` and the applicant form
 * field. A draft saved by an older build may have only the form field set, so
 * at submit time we copy a finished form-field upload into its document key if
 * (and only if) that key is still empty. Nothing is ever overwritten, and a
 * file that has not finished uploading is left alone so validation still
 * catches it.
 */
export function normaliseDocumentsForSubmit(
    category: ApplicationCategory | '',
    state: ApplicationState
): Record<string, UploadedFile | null> {
    const documents = { ...state.documents };

    const mirror = (formField: UploadedFile | null | undefined, docKey: string) => {
        if (isUploaded(formField) && !isUploaded(documents[docKey])) {
            documents[docKey] = formField as UploadedFile;
        }
    };

    if (category === 'LOCAL_BUYER') mirror(state.buyer.photo, 'passportPhoto');
    if (category === 'AGENCY') mirror(state.agency.signatoryPhoto, 'agencyHeadPhoto');

    return documents;
}

