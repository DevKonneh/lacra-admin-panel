import React from 'react';
import { useRegistration } from '../RegistrationContext';
import { DOCUMENT_REQUIREMENTS } from '../documentRequirements';
import DocumentUpload from '../../../components/forms/DocumentUpload';
import Alert from '../../../components/forms/Alert';
import type { FieldErrors } from '../validators';
import type { ApplicationCategory, UploadedFile } from '../types';

export function validateStep5(category: string, state: ReturnType<typeof useRegistration>['state']): FieldErrors {
    const errors: FieldErrors = {};
    const requirements = DOCUMENT_REQUIREMENTS[category as keyof typeof DOCUMENT_REQUIREMENTS] || [];
    requirements.forEach((req) => {
        if (req.required) {
            const file = state.documents[req.key];
            if (!file || file.status !== 'done') {
                errors[req.key] = `${req.label} is required.`;
            }
        }
    });
    // Cooperative and Exporter have no photograph entry in the licensing
    // document list, so their representative photo is validated here rather
    // than left unchecked now that it lives in this step.
    if (category === 'COOPERATIVE') {
        const photo = state.cooperative.repPhoto;
        if (!photo || photo.status !== 'done') {
            errors.representativePhoto = 'Passport-size photograph of the authorised representative is required.';
        }
    }
    if (category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') {
        const photo = state.exporter.signatoryPhoto;
        if (!photo || photo.status !== 'done') {
            errors.signatoryPhoto = 'Passport-size photograph of the authorised signatory is required.';
        }
    }
    return errors;
}
// The passport-size photograph is collected here, once, rather than being
// asked for again on the applicant/owner screens. Each category writes it to
// the state field that records and the confirmation page already read, and
// for Local Produce Buyer and Agency it ALSO writes the licensing document
// key (passportPhoto / agencyHeadPhoto) so the required-document rule and the
// backend's REQUIRED_DOCUMENT_KEYS check keep passing. Existing drafts keep
// working because nothing about the stored shape changes.
interface PhotoConfig {
    label: string;
    helpText: string;
    value: UploadedFile | null;
    onChange: (file: UploadedFile | null) => void;
    errorKey: string;
}

function photographConfig(
    category: ApplicationCategory,
    state: ReturnType<typeof useRegistration>['state'],
    setDocument: (key: string, value: UploadedFile | null) => void,
    setBuyer: (v: any) => void,
    setAgency: (v: any) => void,
    setCooperative: (v: any) => void,
    setExporter: (v: any) => void
): PhotoConfig | null {
    if (category === 'LOCAL_BUYER') {
        return {
            label: 'Passport-size photograph of the applicant',
            helpText: 'Recent colour photograph against a plain background.',
            value: state.buyer.photo,
            errorKey: 'passportPhoto',
            onChange: (file) => {
                setBuyer({ ...state.buyer, photo: file });
                setDocument('passportPhoto', file);
            },
        };
    }
    if (category === 'AGENCY') {
        return {
            label: 'Passport-size photograph of the agency head',
            helpText: 'Recent colour photograph against a plain background.',
            value: state.agency.signatoryPhoto,
            errorKey: 'agencyHeadPhoto',
            onChange: (file) => {
                setAgency({ ...state.agency, signatoryPhoto: file });
                setDocument('agencyHeadPhoto', file);
            },
        };
    }
    if (category === 'COOPERATIVE') {
        return {
            label: 'Passport-size photograph of the authorised representative',
            helpText: 'Recent colour photograph against a plain background.',
            value: state.cooperative.repPhoto,
            errorKey: 'representativePhoto',
            onChange: (file) => setCooperative({ ...state.cooperative, repPhoto: file }),
        };
    }
    if (category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') {
        return {
            label: 'Passport-size photograph of the authorised signatory',
            helpText: 'Recent colour photograph against a plain background.',
            value: state.exporter.signatoryPhoto,
            errorKey: 'signatoryPhoto',
            onChange: (file) => setExporter({ ...state.exporter, signatoryPhoto: file }),
        };
    }
    return null;
}

interface Step5Props {
    errors: FieldErrors;
}

// Step 5: Supporting documents. Renders exactly the required/optional list
// configured for the category (documentRequirements.ts) using the single
// DocumentUpload component, then the one passport-size photograph for the
// category. Submission is blocked while any required item is missing or
// still uploading.
const Step5Documents: React.FC<Step5Props> = ({ errors }) => {
    const {
        state, setDocument, setBuyer, setAgency, setCooperative, setExporter,
    } = useRegistration();
    const category = state.step1.category as ApplicationCategory | '';

    if (!category) {
        return <Alert variant="info" title="No category selected">Go back to the first step and select a permit or licence category.</Alert>;
    }

    const requirements = DOCUMENT_REQUIREMENTS[category] || [];
    const photo = photographConfig(category, state, setDocument, setBuyer, setAgency, setCooperative, setExporter);

    // Prefer the validator's own messages so "Still needed" names the exact
    // items, rather than only reporting a count.
    const outstanding = Object.values(errors);
    const missingCount = requirements.filter((r) => r.required && (!state.documents[r.key] || state.documents[r.key]?.status !== 'done')).length
        + (photo && (!photo.value || photo.value.status !== 'done') ? 1 : 0);

    return (
        <div className="space-y-4">
            <p className="text-sm leading-relaxed text-slate-500">
                Add each item below. Items marked <span className="font-semibold text-amber-700">Required</span> must
                finish uploading before you can submit.
            </p>

            {missingCount > 0 && (
                <Alert variant="warning" title="Still needed">
                    <p>{missingCount} required item{missingCount === 1 ? '' : 's'} still missing or uploading.</p>
                    {outstanding.length > 0 && (
                        <ul className="mt-1.5 list-inside list-disc space-y-0.5">
                            {outstanding.map((msg, i) => <li key={i}>{msg}</li>)}
                        </ul>
                    )}
                </Alert>
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {requirements.map((req) => (
                    <DocumentUpload
                        key={req.key}
                        label={req.label}
                        required={req.required}
                        accept={req.acceptAttr}
                        acceptDisplay={req.accept}
                        maxSizeMb={req.maxSizeMb}
                        helpText={req.helpText}
                        value={state.documents[req.key] || null}
                        onChange={(f) => setDocument(req.key, f)}
                    />
                ))}
            </div>

            {photo && (
                <div className="pt-1">
                    <h3 className="mb-2 text-sm font-bold tracking-tight text-slate-800">Photograph</h3>
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <DocumentUpload
                            label={photo.label}
                            required
                            accept=".jpg,.jpeg,.png"
                            acceptDisplay="JPG, PNG"
                            maxSizeMb={2}
                            helpText={photo.helpText}
                            value={photo.value}
                            onChange={photo.onChange}
                        />
                    </div>
                </div>
            )}
        </div>
    );
};

export default Step5Documents;
