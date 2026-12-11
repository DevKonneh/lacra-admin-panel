import React from 'react';
import { CheckCircle2, Circle, FileText, Camera } from 'lucide-react';
import { useRegistration } from './RegistrationContext';
import { DOCUMENT_REQUIREMENTS } from './documentRequirements';
import { CATEGORY_LABELS } from './types';
import type { ApplicationCategory } from './types';

interface ChecklistRow {
    key: string;
    label: string;
    required: boolean;
    done: boolean;
}

// The personal photograph is collected through the document key where one
// already exists in the licensing checklist (Local Produce Buyer ->
// passportPhoto, Agency -> agencyHeadPhoto). Only Cooperative and Exporter
// have no equivalent document key, so their representative photo is shown
// here as its own row.
function photographRow(category: ApplicationCategory, state: ReturnType<typeof useRegistration>['state']): ChecklistRow | null {
    if (category === 'COOPERATIVE') {
        return {
            key: '__representativePhoto',
            label: 'Passport-size photograph of the authorised representative',
            required: true,
            done: state.cooperative.repPhoto?.status === 'done',
        };
    }
    if (category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') {
        return {
            key: '__signatoryPhoto',
            label: 'Passport-size photograph of the authorised signatory',
            required: true,
            done: state.exporter.signatoryPhoto?.status === 'done',
        };
    }
    return null;
}

/**
 * Category-specific document checklist.
 *
 * Rendered beside the form on desktop and above the form on mobile so an
 * applicant can see what they will need BEFORE they start typing. It reads
 * the same DOCUMENT_REQUIREMENTS table the Supporting Documents step and the
 * backend's REQUIRED_DOCUMENT_KEYS are built from, so the three cannot drift
 * apart. Rows tick as files finish uploading.
 */
const DocumentChecklist: React.FC<{ heading?: boolean }> = ({ heading = true }) => {
    const { state } = useRegistration();
    const category = state.step1.category as ApplicationCategory | '';

    if (!category) {
        return (
            <div className="text-sm text-slate-500 leading-relaxed">
                Choose a permit or licence category to see the documents you will need.
            </div>
        );
    }

    const requirements = DOCUMENT_REQUIREMENTS[category] || [];
    const photo = photographRow(category, state);
    const required = requirements.filter((r) => r.required).length + (photo?.required ? 1 : 0);
    const uploaded = requirements.filter((r) => r.required && state.documents[r.key]?.status === 'done').length
        + (photo?.required && photo.done ? 1 : 0);

    const formatsByCategory = Array.from(new Set(requirements.map((r) => r.accept))).join(' · ');

    return (
        <div>
            {heading && (
                <div className="mb-3">
                    <h2 className="text-sm font-bold text-slate-800 tracking-tight">Documents you will need</h2>
                    <p className="text-xs text-slate-500 mt-0.5">{CATEGORY_LABELS[category]}</p>
                </div>
            )}

            <p className="text-xs text-slate-500 mb-3">
                {uploaded} of {required} required documents uploaded.
            </p>

            <ul className="space-y-1.5">
                {requirements.map((req) => {
                    const done = state.documents[req.key]?.status === 'done';
                    return (
                        <li key={req.key} className="flex items-start gap-2 text-xs leading-snug">
                            <span className="mt-px flex-shrink-0">
                                {done
                                    ? <CheckCircle2 size={14} className="text-brand-green" />
                                    : req.required
                                        ? <Circle size={14} className="text-slate-300" />
                                        : <Circle size={14} className="text-slate-200" />}
                            </span>
                            <span className={done ? 'text-slate-500' : req.required ? 'text-slate-700' : 'text-slate-400'}>
                                {req.label}
                                {!req.required && <span className="text-slate-400"> (optional)</span>}
                            </span>
                        </li>
                    );
                })}
                {photo && (
                    <li className="flex items-start gap-2 text-xs leading-snug">
                        <span className="mt-px flex-shrink-0">
                            {photo.done ? <CheckCircle2 size={14} className="text-brand-green" /> : <Camera size={14} className="text-slate-300" />}
                        </span>
                        <span className={photo.done ? 'text-slate-500' : 'text-slate-700'}>{photo.label}</span>
                    </li>
                )}
            </ul>

            <div className="mt-3 pt-3 border-t border-slate-100">
                <p className="text-[11px] text-slate-500 flex items-start gap-1.5 leading-snug">
                    <FileText size={12} className="mt-px flex-shrink-0 text-slate-400" />
                    <span>
                        Accepted formats: {formatsByCategory || 'PDF, JPG, PNG'}. Each file has its own size limit shown
                        on the upload box.
                    </span>
                </p>
            </div>
        </div>
    );
};

export default DocumentChecklist;
