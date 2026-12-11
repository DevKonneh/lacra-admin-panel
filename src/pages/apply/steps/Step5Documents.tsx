import React from 'react';
import { useRegistration } from '../RegistrationContext';
import DocumentUpload from '../../../components/forms/DocumentUpload';
import Alert from '../../../components/forms/Alert';
import type { FieldErrors } from '../validators';
import type { ApplicationCategory } from '../types';
import { buildDocumentPlan, isUploaded, documentProgress } from '../documentPlan';

/**
 * Validates the category's document slots. Shares buildDocumentPlan with the
 * checklist and the Review section, so an item can never be required by one
 * surface and not the other, and the passport photograph is only ever one
 * requirement.
 */
export function validateStep5(category: string, state: ReturnType<typeof useRegistration>['state']): FieldErrors {
    if (!category) return {};
    const errors: FieldErrors = {};
    // The setters are not needed to read, only to satisfy the plan's shape.
    const noop = () => {};
    const slots = buildDocumentPlan(category as ApplicationCategory, state, {
        setDocument: noop, setBuyer: noop, setAgency: noop, setCooperative: noop, setExporter: noop,
    });
    slots.forEach((slot) => {
        if (slot.required && !isUploaded(slot.file)) {
            errors[slot.key] = `${slot.label} is required.`;
        }
    });
    return errors;
}

interface Step5Props {
    errors: FieldErrors;
}

// Step 5: Supporting documents. One list per category, driven entirely by
// buildDocumentPlan - including the single passport-size photograph, which
// writes both its licensing document key and its applicant form field.
const Step5Documents: React.FC<Step5Props> = ({ errors }) => {
    const {
        state, setDocument, setBuyer, setAgency, setCooperative, setExporter,
    } = useRegistration();
    const category = state.step1.category as ApplicationCategory | '';

    if (!category) {
        return <Alert variant="info" title="No category selected">Go back to the first step and select a permit or licence category.</Alert>;
    }

    const slots = buildDocumentPlan(category, state, {
        setDocument, setBuyer, setAgency, setCooperative, setExporter,
    });
    const progress = documentProgress(slots);
    const outstanding = Object.values(errors);

    return (
        <div className="space-y-4">
            <p className="text-sm leading-relaxed text-slate-500">
                Add each item below. Items marked <span className="font-semibold text-amber-700">Required</span> must
                finish uploading before you can submit.
            </p>

            {progress.stillNeeded > 0 ? (
                <Alert variant="warning" title="Still needed">
                    <p>
                        {progress.stillNeeded} required item{progress.stillNeeded === 1 ? '' : 's'} still missing or
                        uploading ({progress.requiredUploaded} of {progress.requiredTotal} uploaded).
                    </p>
                    {outstanding.length > 0 && (
                        <ul className="mt-1.5 list-inside list-disc space-y-0.5">
                            {outstanding.map((msg, i) => <li key={i}>{msg}</li>)}
                        </ul>
                    )}
                </Alert>
            ) : (
                <Alert variant="success" title="All required documents uploaded">
                    {progress.requiredUploaded} of {progress.requiredTotal} required items are uploaded. You can continue.
                </Alert>
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {slots.map((slot) => (
                    <DocumentUpload
                        key={slot.key}
                        label={slot.label}
                        required={slot.required}
                        accept={slot.acceptAttr}
                        acceptDisplay={slot.accept}
                        maxSizeMb={slot.maxSizeMb}
                        helpText={slot.helpText}
                        value={slot.file}
                        onChange={slot.setFile}
                    />
                ))}
            </div>
        </div>
    );
};

export default Step5Documents;
