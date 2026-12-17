import React, { useEffect, useMemo, useState } from 'react';
import { Pencil, ShieldCheck, AlertCircle, CheckCircle2, ArrowRight } from 'lucide-react';
import { useRegistration } from '../RegistrationContext';
import { CATEGORY_LABELS, COMMODITY_LABELS } from '../types';
import FormField from '../../../components/forms/FormField';
import { TextInput, Checkbox } from '../../../components/forms/inputs';
import Alert from '../../../components/forms/Alert';
import type { FieldErrors } from '../validators';
import { isNonEmpty } from '../validators';
import type { SectionStatus } from '../completion';
import type { SectionKey } from '../stepFlow';
import { buildDocumentPlan, isUploaded } from '../documentPlan';

export function validateStep6(state: ReturnType<typeof useRegistration>['state'], captchaExpected: number): FieldErrors {
    const errors: FieldErrors = {};
    const d = state.declaration;
    if (!d.confirmTrue) errors.confirmTrue = 'You must confirm this declaration to continue.';
    if (!d.understandFalseInfo) errors.understandFalseInfo = 'You must confirm this declaration to continue.';
    if (!d.agreeRegulations) errors.agreeRegulations = 'You must confirm this declaration to continue.';
    if (!d.authorizeVerification) errors.authorizeVerification = 'You must confirm this declaration to continue.';
    if (!d.consentProcessing) errors.consentProcessing = 'You must confirm this declaration to continue.';
    if (!isNonEmpty(d.fullName)) errors.fullName = 'Full name is missing — go back and complete the applicant/authorized signatory information.';
    if (!isNonEmpty(d.signature)) errors.signature = 'Electronic signature could not be captured — go back and complete the applicant/authorized signatory information.';
    if (!isNonEmpty(d.submissionDate)) errors.submissionDate = 'Submission date is required.';
    if (Number(d.captchaAnswer) !== captchaExpected) errors.captchaAnswer = 'Incorrect answer. Please try again.';
    return errors;
}

const ReviewSection: React.FC<{
    title: string;
    onEdit: () => void;
    status?: SectionStatus;
    children: React.ReactNode;
}> = ({ title, onEdit, status, children }) => {
    const incomplete = status ? !status.complete : false;
    return (
        <div className={`rounded-xl border bg-white p-5 ${incomplete ? 'border-amber-300' : 'border-slate-200'}`}>
            <div className="mb-3 flex items-start justify-between gap-3">
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-sm font-bold tracking-tight text-slate-800">{title}</h3>
                        {status && (
                            incomplete ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-800">
                                    <AlertCircle size={11} /> Incomplete
                                </span>
                            ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-green-800">
                                    <CheckCircle2 size={11} /> Complete
                                </span>
                            )
                        )}
                    </div>
                    {incomplete && (
                        <ul className="mt-1.5 space-y-0.5">
                            {Object.values(status!.errors).slice(0, 3).map((msg, i) => (
                                <li key={i} className="text-xs text-amber-800">{msg}</li>
                            ))}
                            {Object.values(status!.errors).length > 3 && (
                                <li className="text-xs text-amber-700">
                                    {Object.values(status!.errors).length - 3} more issue(s) in this section.
                                </li>
                            )}
                        </ul>
                    )}
                </div>
                <button
                    type="button"
                    onClick={onEdit}
                    className="inline-flex flex-shrink-0 items-center gap-1 text-xs font-semibold text-brand-green hover:underline"
                >
                    <Pencil size={12} /> {incomplete ? 'Fix' : 'Edit'}
                </button>
            </div>
            <dl className="grid grid-cols-1 gap-y-2 gap-x-6 text-sm sm:grid-cols-2">{children}</dl>
        </div>
    );
};

const Row: React.FC<{ label: string; value?: React.ReactNode }> = ({ label, value }) => (
    <div className="flex justify-between gap-3 border-b border-slate-100 pb-1.5 sm:border-none sm:pb-0">
        <dt className="text-slate-500">{label}</dt>
        <dd className="text-slate-800 font-medium text-right">{value || '—'}</dd>
    </div>
);

interface Step6Props {
    errors: FieldErrors;
    onEditStep: (step: number) => void;
    captchaA: number;
    captchaB: number;
    // Per-section completion, computed by the wizard with the same
    // validators that gate Continue. Used to mark incomplete sections
    // inline and to link the applicant straight at what is missing.
    sectionStatuses: SectionStatus[];
}

// Step 6: Declaration and Review. Shows a full, organized read-only
// review of everything entered so far (with per-section Edit links that
// jump back to the relevant step), the 5 mandated declaration statements,
// applicant identity/signature/date fields, and a simple arithmetic
// CAPTCHA (no external service dependency, works fully offline in this
// phase) as anti-spam verification before submission.
const Step6Review: React.FC<Step6Props> = ({ errors, onEditStep, captchaA, captchaB, sectionStatuses }) => {
    const { state, setDeclaration, setDocument, setBuyer, setAgency, setCooperative, setExporter } = useRegistration();
    const { step1 } = state;
    const category = step1.category;
    const d = state.declaration;
    const [showAllDocs] = useState(true);

    // The same document plan the Supporting Documents step and the checklist
    // render, so the Review page lists the passport photograph exactly once
    // and agrees with them about what is required and what is complete.
    const documentSlots = useMemo(
        () => (category
            ? buildDocumentPlan(category, state, { setDocument, setBuyer, setAgency, setCooperative, setExporter })
            : []),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [category, state.documents, state.buyer.photo, state.agency.signatoryPhoto, state.cooperative.repPhoto, state.exporter.signatoryPhoto]
    );

    // Look up a section's completion state by its stable key, so each card
    // annotates itself without the wizard having to pass six separate props.
    const statusFor = (key: SectionKey): SectionStatus | undefined =>
        sectionStatuses.find((s) => s.key === key);
    const incomplete = sectionStatuses.filter((s) => !s.complete);

    // The person who "signs" the declaration is always the same person
    // already registered as the applicant/authorized representative for
    // this category - the individual buyer, the agency's authorized
    // signatory, the cooperative's authorized representative, or the
    // exporter's authorized signatory. Their name/position are pulled
    // through automatically rather than re-typed here.
    const registeredPersonName =
        category === 'LOCAL_BUYER' ? state.buyer.fullName :
        category === 'AGENCY' ? state.agency.signatoryName :
        category === 'COOPERATIVE' ? state.cooperative.repFullName :
        category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER' ? state.exporter.signatoryName :
        '';
    const registeredPersonPosition =
        category === 'AGENCY' ? state.agency.signatoryPosition :
        category === 'COOPERATIVE' ? state.cooperative.repPosition :
        category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER' ? state.exporter.signatoryPosition :
        '';

    // Submission Date is auto-captured (with a full timestamp) rather
    // than manually entered by the applicant - it reflects the moment
    // they reached the review/declaration step, and is refreshed every
    // time they land here so it always represents their most recent
    // review pass, not a stale date.
    //
    // Full Name, Position and Electronic Signature are likewise
    // auto-captured from the already-registered applicant/signatory
    // record above - the applicant does not re-type their name to "sign".
    useEffect(() => {
        if (d.submissionDate && d.fullName === registeredPersonName && d.position === registeredPersonPosition && d.signature === registeredPersonName) return;
        setDeclaration({
            ...d,
            submissionDate: new Date().toISOString(),
            fullName: registeredPersonName,
            position: registeredPersonPosition,
            signature: registeredPersonName,
        });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [registeredPersonName, registeredPersonPosition]);

    const formattedSubmissionDate = d.submissionDate
        ? new Date(d.submissionDate).toLocaleString('en-US', {
              year: 'numeric', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit',
          })
        : '—';

    const categoryInfo = useMemo(() => {
        switch (category) {
            case 'LOCAL_BUYER': return state.buyer;
            case 'AGENCY': return state.agency;
            case 'COOPERATIVE': return state.cooperative;
            case 'LOCAL_EXPORTER':
            case 'FOREIGN_EXPORTER': return state.exporter;
            default: return null;
        }
    }, [category, state]);

    return (
        <div className="space-y-6">
            {incomplete.length > 0 ? (
                <Alert variant="warning" title={`${incomplete.length} section${incomplete.length === 1 ? '' : 's'} still incomplete`}>
                    <p>
                        You can submit once these are complete:
                    </p>
                    <ul className="mt-1.5 space-y-0.5">
                        {incomplete.map((s) => (
                            <li key={s.key}>
                                <button
                                    type="button"
                                    onClick={() => onEditStep(s.stepIndex)}
                                    className="inline-flex items-center gap-1 font-semibold underline underline-offset-2 hover:no-underline"
                                >
                                    {s.title} <ArrowRight size={12} />
                                </button>
                            </li>
                        ))}
                    </ul>
                </Alert>
            ) : (
                <Alert variant="success" title="Everything is complete">
                    Every section is complete. Confirm the declaration below, answer the verification question and submit.
                </Alert>
            )}

            <ReviewSection title="Application type" onEdit={() => onEditStep(0)} status={statusFor('type')}>
                <Row label="Category" value={category ? CATEGORY_LABELS[category] : undefined} />
                <Row label="Commodity" value={step1.commodity ? COMMODITY_LABELS[step1.commodity] : undefined} />
                <Row label="Applying as" value={step1.applicantKind === 'INDIVIDUAL' ? 'Individual' : step1.applicantKind === 'ORGANIZATION' ? 'Organization' : undefined} />
                <Row label="Application" value={step1.isRenewal ? `Renewal — previous number ${step1.previousNumber}` : 'New application'} />
            </ReviewSection>

            {categoryInfo && (
                <ReviewSection title="Applicant details" onEdit={() => onEditStep(1)} status={statusFor('details')}>
                    {'fullName' in categoryInfo && <Row label="Full name" value={categoryInfo.fullName} />}
                    {'legalName' in categoryInfo && <Row label="Legal name" value={categoryInfo.legalName} />}
                    {'businessName' in categoryInfo && <Row label="Business name" value={categoryInfo.businessName} />}
                    {'phone' in categoryInfo && <Row label="Phone" value={categoryInfo.phone} />}
                    {'email' in categoryInfo && <Row label="Email" value={categoryInfo.email} />}
                    {'county' in categoryInfo && <Row label="County" value={categoryInfo.county} />}
                    {'businessRegNumber' in categoryInfo && <Row label="Business registration number" value={categoryInfo.businessRegNumber} />}
                    {'tin' in categoryInfo && <Row label="TIN" value={categoryInfo.tin} />}
                </ReviewSection>
            )}

            {(category === 'AGENCY' || category === 'COOPERATIVE' || category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') && (
                <ReviewSection title="Operational information" onEdit={() => onEditStep(1)}>
                    {(() => {
                        const opInfo =
                            category === 'AGENCY' ? state.agency :
                            category === 'COOPERATIVE' ? state.cooperative :
                            state.exporter;
                        return (
                            <>
                                <Row
                                    label="Intended commodities"
                                    value={opInfo.intendedCommodities.length > 0
                                        ? opInfo.intendedCommodities.map((c) => COMMODITY_LABELS[c]).join(', ')
                                        : undefined}
                                />
                                <Row label="Estimated annual purchase volume" value={opInfo.estimatedAnnualPurchaseVolume ? `${opInfo.estimatedAnnualPurchaseVolume} tonnes` : undefined} />
                                <Row label="Expected areas of operation" value={opInfo.expectedAreasOfOperation} />
                            </>
                        );
                    })()}
                </ReviewSection>
            )}

            {category !== 'LOCAL_BUYER' && category && (
                <ReviewSection title="Owners and responsible persons" onEdit={() => onEditStep(2)} status={statusFor('people')}>
                    {category === 'AGENCY' && (
                        <>
                            <Row label="Owner" value={state.agency.ownerFullName} />
                            <Row label="Authorised signatory" value={state.agency.signatoryName} />
                            <Row label="Bank" value={state.agency.bankName} />
                            <Row label="Balance or USD equivalent" value={state.agency.bankBalance ? `US$${state.agency.bankBalance}` : undefined} />
                            <Row label="Linked persons registered" value={`${state.personnel.length} record(s)`} />
                        </>
                    )}
                    {category === 'COOPERATIVE' && (
                        <>
                            <Row label="Authorised representative" value={state.cooperative.repFullName} />
                            <Row label="Bank" value={state.cooperative.bankName} />
                            <Row label="Balance or USD equivalent" value={state.cooperative.bankBalance ? `US$${state.cooperative.bankBalance}` : undefined} />
                            <Row label="Leadership registered" value={`${state.leadership.length} record(s)`} />
                            <Row label="Farmers or members registered" value={`${state.farmers.length} record(s)`} />
                            <Row label="Linked persons registered" value={`${state.personnel.length} record(s)`} />
                        </>
                    )}
                    {(category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') && (
                        <>
                            <Row label="Owners registered" value={`${state.owners.length} record(s)`} />
                            <Row label="Total ownership" value={`${state.owners.reduce((s, o) => s + (typeof o.ownershipPercent === 'number' ? o.ownershipPercent : 0), 0)}%`} />
                            <Row label="Authorised signatory" value={state.exporter.signatoryName} />
                            <Row label="Bank" value={state.exporter.bankName} />
                            <Row label="Balance or USD equivalent" value={state.exporter.bankBalance ? `US$${state.exporter.bankBalance}` : undefined} />
                        </>
                    )}
                </ReviewSection>
            )}

            {category !== 'LOCAL_BUYER' && category && (
                <ReviewSection title="Operations and warehouse" onEdit={() => onEditStep(3)} status={statusFor('operations')}>
                    <Row label="Warehouse name" value={state.warehouse.name} />
                    <Row label="Warehouse type" value={state.warehouse.type} />
                    <Row label="County" value={state.warehouse.county} />
                    <Row label="District" value={state.warehouse.district} />
                    <Row label="Capacity" value={state.warehouse.capacity ? `${state.warehouse.capacity} ${state.warehouse.capacityUnit}` : undefined} />
                    <Row label="Ownership status" value={state.warehouse.ownership} />
                    <Row label="Office distance from warehouse" value={state.warehouse.distanceToOffice ? `${state.warehouse.distanceToOffice} metres` : undefined} />
                    {(category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') && (
                        <>
                            <Row label="GPS coordinates" value={state.warehouse.gps} />
                            <Row label="Export volume" value={state.exporter.exportVolume ? `${state.exporter.exportVolume} ${state.exporter.exportUnit}` : undefined} />
                            <Row label="Destinations" value={state.exporter.destinationCountries} />
                            <Row label="Suppliers registered" value={`${state.suppliers.length} record(s)`} />
                        </>
                    )}
                </ReviewSection>
            )}

            {showAllDocs && category && (
                <ReviewSection title="Supporting documents" onEdit={() => onEditStep(4)} status={statusFor('documents')}>
                    {documentSlots.map((slot) => (
                        <Row
                            key={slot.key}
                            label={slot.label}
                            value={isUploaded(slot.file) ? slot.file?.name : slot.required ? 'Missing' : 'Not provided'}
                        />
                    ))}
                </ReviewSection>
            )}

            <div className={`rounded-xl border bg-white p-5 ${statusFor('review')?.complete ? 'border-slate-200' : 'border-amber-300'}`}>
                <div className="mb-4 flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-bold tracking-tight text-slate-800">Declaration and submission</h3>
                    {statusFor('review') && (
                        statusFor('review')!.complete ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-green-800">
                                <CheckCircle2 size={11} /> Complete
                            </span>
                        ) : (
                            <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-800">
                                <AlertCircle size={11} /> Incomplete
                            </span>
                        )
                    )}
                </div>
                <div className="space-y-3 mb-5">
                    <DeclarationItem
                        checked={d.confirmTrue}
                        onChange={(v) => setDeclaration({ ...d, confirmTrue: v })}
                        error={errors.confirmTrue}
                        text="I confirm that the information provided in this application is true and complete."
                    />
                    <DeclarationItem
                        checked={d.understandFalseInfo}
                        onChange={(v) => setDeclaration({ ...d, understandFalseInfo: v })}
                        error={errors.understandFalseInfo}
                        text="I understand that providing false information may result in rejection or cancellation of the permit or licence."
                    />
                    <DeclarationItem
                        checked={d.agreeRegulations}
                        onChange={(v) => setDeclaration({ ...d, agreeRegulations: v })}
                        error={errors.agreeRegulations}
                        text="I agree to comply with all applicable LACRA regulations."
                    />
                    <DeclarationItem
                        checked={d.authorizeVerification}
                        onChange={(v) => setDeclaration({ ...d, authorizeVerification: v })}
                        error={errors.authorizeVerification}
                        text="I authorize LACRA to verify the submitted information and inspect the stated business and warehouse locations."
                    />
                    <DeclarationItem
                        checked={d.consentProcessing}
                        onChange={(v) => setDeclaration({ ...d, consentProcessing: v })}
                        error={errors.consentProcessing}
                        text="I consent to the processing of my information for regulatory purposes."
                    />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <FormField label="Full Name" required error={errors.fullName} hint="Captured from the applicant/authorized signatory registered in earlier steps">
                        <TextInput value={d.fullName || 'Not yet registered — complete the earlier steps'} disabled className="bg-slate-50 text-slate-500" />
                    </FormField>
                    <FormField label="Position / Title" hint="Captured from the earlier steps, where applicable">
                        <TextInput value={d.position || '—'} disabled className="bg-slate-50 text-slate-500" />
                    </FormField>
                    <FormField label="Electronic Signature" required error={errors.signature} hint="Automatically signed using the registered applicant/signatory's name">
                        <TextInput value={d.signature || 'Not yet registered — complete the earlier steps'} disabled className="bg-slate-50 text-slate-500 font-medium italic" />
                    </FormField>
                    <FormField label="Submission Date" hint="Automatically captured when you reach this step">
                        <TextInput value={formattedSubmissionDate} disabled className="bg-slate-50 text-slate-500" />
                    </FormField>
                    <FormField
                        label={`Verification: what is ${captchaA} + ${captchaB}?`}
                        required
                        error={errors.captchaAnswer}
                        tooltip="This simple check helps prevent automated/spam submissions."
                        full
                    >
                        <div className="flex items-center gap-2 max-w-xs">
                            <ShieldCheck size={18} className="text-brand-green flex-shrink-0" />
                            <TextInput type="number" value={d.captchaAnswer} onChange={(e) => setDeclaration({ ...d, captchaAnswer: e.target.value })} />
                        </div>
                    </FormField>
                </div>
            </div>
        </div>
    );
};

const DeclarationItem: React.FC<{ checked: boolean; onChange: (v: boolean) => void; text: string; error?: string }> = ({ checked, onChange, text, error }) => (
    <div>
        <Checkbox checked={checked} onChange={(e) => onChange(e.target.checked)} label={text} />
        {error && <p className="mt-1 ml-6 text-xs text-red-600" role="alert">{error}</p>}
    </div>
);

export default Step6Review;
