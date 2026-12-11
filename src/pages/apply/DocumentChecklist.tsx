import React from 'react';
import { CheckCircle2, Circle, FileText } from 'lucide-react';
import { useRegistration } from './RegistrationContext';
import { DOCUMENT_REQUIREMENTS } from './documentRequirements';
import { CATEGORY_LABELS } from './types';
import type { ApplicationCategory } from './types';
import { buildDocumentPlan, isUploaded, documentProgress } from './documentPlan';

/**
 * Category-specific document checklist.
 *
 * Rendered beside the form on desktop and above the form on mobile so an
 * applicant can see what they will need before they start typing.
 *
 * It reads the SAME buildDocumentPlan() the Supporting Documents step and the
 * Review section use, which is what keeps the checklist total, the "still
 * needed" count and the Review completion state in agreement. In particular
 * the passport-size photograph is one row here, not two.
 */
const DocumentChecklist: React.FC<{ heading?: boolean }> = ({ heading = true }) => {
    const { state, setDocument, setBuyer, setAgency, setCooperative, setExporter } = useRegistration();
    const category = state.step1.category as ApplicationCategory | '';

    if (!category) {
        return (
            <div className="text-sm leading-relaxed text-slate-500">
                Choose a permit or licence category to see the documents you will need.
            </div>
        );
    }

    const slots = buildDocumentPlan(category, state, {
        setDocument, setBuyer, setAgency, setCooperative, setExporter,
    });
    const progress = documentProgress(slots);
    const formats = Array.from(new Set((DOCUMENT_REQUIREMENTS[category] || []).map((r) => r.accept))).join(' · ');

    return (
        <div>
            {heading && (
                <div className="mb-3">
                    <h2 className="text-sm font-bold tracking-tight text-slate-800">Documents you will need</h2>
                    <p className="mt-0.5 text-xs text-slate-500">{CATEGORY_LABELS[category]}</p>
                </div>
            )}

            <p className="mb-3 text-xs text-slate-500">
                {progress.requiredUploaded} of {progress.requiredTotal} required documents uploaded
                {progress.stillNeeded > 0 ? ` — ${progress.stillNeeded} still needed` : ' — all done'}.
            </p>

            <ul className="space-y-1.5">
                {slots.map((slot) => {
                    const done = isUploaded(slot.file);
                    return (
                        <li key={slot.key} className="flex items-start gap-2 text-xs leading-snug">
                            <span className="mt-px flex-shrink-0">
                                {done
                                    ? <CheckCircle2 size={14} className="text-brand-green" />
                                    : <Circle size={14} className={slot.required ? 'text-slate-300' : 'text-slate-200'} />}
                            </span>
                            <span className={done ? 'text-slate-500' : slot.required ? 'text-slate-700' : 'text-slate-400'}>
                                {slot.label}
                                {!slot.required && <span className="text-slate-400"> (optional)</span>}
                            </span>
                        </li>
                    );
                })}
            </ul>

            <div className="mt-3 border-t border-slate-100 pt-3">
                <p className="flex items-start gap-1.5 text-[11px] leading-snug text-slate-500">
                    <FileText size={12} className="mt-px flex-shrink-0 text-slate-400" />
                    <span>
                        Accepted formats: {formats || 'PDF, JPG, PNG'}. Each file has its own size limit shown on the
                        upload box.
                    </span>
                </p>
            </div>
        </div>
    );
};

export default DocumentChecklist;
