import React, { useMemo, useState } from 'react';
import {
    Save, ChevronLeft, ChevronRight, ClipboardCheck, Send, Loader2, CheckCircle2, Info,
} from 'lucide-react';
import logo from '../../assets/lacra_logo.jpg';
import { RegistrationProvider, useRegistration, clearStoredDraft } from './RegistrationContext';
import ProgressStepper from '../../components/forms/ProgressStepper';
import Alert from '../../components/forms/Alert';
import ErrorBoundary from '../../components/ErrorBoundary';
import ConfirmationPage from './ConfirmationPage';
import DocumentChecklist from './DocumentChecklist';
import type { FieldErrors } from './validators';
import { createApplication } from '../../api/applications';
import { SECTIONS, SECTION_INDEX, sectionsForCategory, sectionAt, type SectionKey } from './stepFlow';
import { assessCompletion, incompleteSections } from './completion';
import { normaliseDocumentsForSubmit } from './documentPlan';

import Step1ApplicationType, { validateStep1 } from './steps/Step1ApplicationType';
import Step2BusinessInfo, { validateStep2 } from './steps/Step2BusinessInfo';
import Step3OwnersPersonnel, { validateStep3 } from './steps/Step3OwnersPersonnel';
import Step4Warehouse, { validateStep4 } from './steps/Step4Warehouse';
import Step5Documents, { validateStep5 } from './steps/Step5Documents';
import Step6Review, { validateStep6 } from './steps/Step6Review';

// Generates a fresh pair of small integers for the arithmetic CAPTCHA
// each time the review step is entered (kept in wizard-level state so it
// doesn't reset while the applicant is still filling in the declaration).
function randomCaptchaPair(): [number, number] {
    return [1 + Math.floor(Math.random() * 9), 1 + Math.floor(Math.random() * 9)];
}

const WizardInner: React.FC = () => {
    const {
        state, currentStep, completedSteps, goToStep, markStepComplete, saveDraft,
        lastSavedAt, setApplicationNumber, setSubmittedAt, resetApplication, resetCount,
    } = useRegistration();

    const [errors, setErrors] = useState<FieldErrors>({});
    // Draft feedback is tri-state: a successful save shows a quiet success
    // note, a failed save shows an error the applicant can act on. The
    // previous implementation always claimed success.
    const [draftNotice, setDraftNotice] = useState<{ ok: boolean; message: string } | null>(null);
    const [submitting, setSubmitting] = useState(false);
    const [submitted, setSubmitted] = useState(false);
    const [submitError, setSubmitError] = useState('');
    const [captchaPair, setCaptchaPair] = useState<[number, number]>(() => randomCaptchaPair());

    // Captured once on mount: if the provider restored a stored draft, this
    // is its timestamp. Used to tell the applicant their work was resumed
    // rather than silently repopulating the form.
    const [resumedAt] = useState<string | null>(lastSavedAt);

    const category = state.step1.category;

    // The visible steps are derived from the category's named section flow,
    // not from hard-coded index arithmetic. `currentStep` remains an index
    // into the full six-section path so a resumed draft and the review
    // page's Edit links keep pointing at the correct component even for the
    // shorter Local Produce Buyer path.
    const flow = sectionsForCategory(category);
    const visibleSteps = useMemo(() => flow.map((k) => SECTION_INDEX[k]), [flow]);

    const currentPosition = Math.max(0, visibleSteps.indexOf(currentStep));
    const currentSectionKey: SectionKey = sectionAt(currentStep);

    const captchaExpected = captchaPair[0] + captchaPair[1];

    const runValidation = (step: number): FieldErrors => {
        switch (step) {
            case 0: return validateStep1(state.step1) as FieldErrors;
            case 1: return category ? validateStep2(category, state) : {};
            case 2: return category ? validateStep3(category, state) : {};
            case 3: return category ? validateStep4(category, state) : {};
            case 4: return category ? validateStep5(category, state) : {};
            case 5: return validateStep6(state, captchaExpected);
            default: return {};
        }
    };

    // Every section's completion status, computed with the same validators
    // that gate Continue. Drives both the review page's "incomplete"
    // markers and the Submit button's enabled state.
    const sectionStatuses = useMemo(
        () => assessCompletion(state, captchaExpected),
        [state, captchaExpected]
    );
    const outstanding = useMemo(() => incompleteSections(sectionStatuses), [sectionStatuses]);
    const canSubmit = outstanding.length === 0;

    const handleContinue = () => {
        const stepErrors = runValidation(currentStep);
        setErrors(stepErrors);
        if (Object.keys(stepErrors).length > 0) return;
        markStepComplete(currentStep);
        const nextPos = Math.min(visibleSteps.length - 1, currentPosition + 1);
        const next = visibleSteps[nextPos];
        setErrors({});
        const result = goToStep(next);
        setDraftNotice(result.ok ? null : { ok: false, message: result.message || 'Draft could not be saved.' });
        if (next === 5) setCaptchaPair(randomCaptchaPair());
        window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const handleBack = () => {
        setErrors({});
        const prevPos = Math.max(0, currentPosition - 1);
        goToStep(visibleSteps[prevPos]);
        window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const handleSaveDraft = () => {
        const result = saveDraft();
        setDraftNotice(
            result.ok
                ? { ok: true, message: 'Draft saved on this device. You can close this page and come back to it later.' }
                : { ok: false, message: result.message || 'Draft could not be saved.' }
        );
    };

    const handleReviewApplication = () => {
        // Jump straight to review without requiring the current step to
        // pass, so applicants can preview progress at any time. Submission
        // itself is still gated on every section.
        goToStep(5);
        setCaptchaPair(randomCaptchaPair());
        window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const handleSubmit = async () => {
        if (submitting) return; // prevent duplicate submissions

        // Re-run every section and surface anything still outstanding. The
        // Submit button is disabled when sections are incomplete, but a
        // keyboard or programmatic path could still reach here.
        const allSteps = visibleSteps;
        let combinedErrors: FieldErrors = {};
        for (const step of allSteps) {
            combinedErrors = { ...combinedErrors, ...runValidation(step) };
        }
        setErrors(combinedErrors);
        if (Object.keys(combinedErrors).length > 0) {
            goToStep(5);
            return;
        }

        setSubmitError('');
        setSubmitting(true);
        try {
            const response = await createApplication({
                category: state.step1.category as any,
                commodity: state.step1.commodity || undefined,
                channel: 'ONLINE',
                // Keeps the backend's REQUIRED_DOCUMENT_KEYS check satisfied
                // for drafts where the photograph lives only in the applicant
                // form field. Copies a finished upload into its document key
                // only when that key is empty - nothing is ever overwritten.
                data: {
                    ...state,
                    documents: normaliseDocumentsForSubmit(state.step1.category, state),
                },
            });
            const application = response.data.data;
            setApplicationNumber(application.applicationNumber);
            setSubmittedAt(application.submittedAt || new Date().toISOString());
            // The applicant's submitted data now lives in the backend
            // (Application row, AWAITING_COMMERCIAL_VERIFICATION) - the
            // local draft is cleared so a future visit starts fresh.
            clearStoredDraft();
            setSubmitting(false);
            setSubmitted(true);
        } catch (err: any) {
            setSubmitting(false);
            const message =
                err?.response?.data?.message ||
                'We could not submit your application. Please check your internet connection and try again.';
            setSubmitError(message);
            goToStep(5);
        }
    };

    const handleStartNew = () => {
        resetApplication();
        setSubmitted(false);
        setErrors({});
        setDraftNotice(null);
    };

    // CRITICAL: every hook used by this component MUST be called
    // unconditionally, in the same order, on every single render -
    // including the render where `submitted` becomes true. An earlier
    // version placed hooks after the `if (submitted) return ...` early
    // return, which threw "Rendered fewer hooks than expected" at the
    // exact moment of successful submission and blanked the page.
    const visibleStepMeta = useMemo(
        () => flow.map((k) => ({ label: SECTIONS[k].title, shortLabel: SECTIONS[k].shortTitle })),
        [flow]
    );
    const visibleCompletedSteps = useMemo(
        () => new Set(Array.from(completedSteps).map((i) => visibleSteps.indexOf(i)).filter((i) => i >= 0)),
        [completedSteps, visibleSteps]
    );

    if (submitted) {
        return <ConfirmationPage state={state} onStartNew={handleStartNew} />;
    }

    // `key={resetCount}` forces a full remount of each step component when
    // "Start a new application" runs, clearing their internal UI state.
    const stepComponents: Record<number, React.ReactNode> = {
        0: <Step1ApplicationType key={`step1-${resetCount}`} errors={errors} />,
        1: <Step2BusinessInfo key={`step2-${resetCount}`} errors={errors} />,
        2: <Step3OwnersPersonnel key={`step3-${resetCount}`} errors={errors} />,
        3: <Step4Warehouse key={`step4-${resetCount}`} errors={errors} />,
        4: <Step5Documents key={`step5-${resetCount}`} errors={errors} />,
        5: (
            <Step6Review
                key={`step6-${resetCount}`}
                errors={errors}
                onEditStep={goToStep}
                captchaA={captchaPair[0]}
                captchaB={captchaPair[1]}
                sectionStatuses={sectionStatuses}
            />
        ),
    };

    const isLastStep = currentPosition === visibleSteps.length - 1;
    const isFirstStep = currentPosition === 0;
    const currentSection = SECTIONS[currentSectionKey];
    const handleStepperClick = (displayIndex: number) => goToStep(visibleSteps[displayIndex]);

    return (
        <div className="min-h-screen bg-white">
            <header className="border-b border-brand-border bg-white">
                <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-4 sm:px-6">
                    <img src={logo} alt="LACRA" className="h-10 w-10 flex-shrink-0 rounded-lg object-cover" />
                    <div className="min-w-0">
                        <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                            Liberia Agricultural Commodity Regulatory Authority
                        </p>
                        <p className="truncate text-sm font-semibold text-slate-800">
                            Apply for or renew a permit or licence
                        </p>
                    </div>
                </div>
            </header>

            <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
                <div className="mb-6">
                    <ProgressStepper
                        steps={visibleStepMeta}
                        currentStep={currentPosition}
                        completedSteps={visibleCompletedSteps}
                        onStepClick={handleStepperClick}
                    />
                </div>

                <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
                    <div className="min-w-0 space-y-5">
                        {resumedAt && (
                            <Alert variant="info" title="Draft resumed">
                                <p>
                                    We restored the application you saved on{' '}
                                    {new Date(resumedAt).toLocaleString('en-US', {
                                        day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: '2-digit',
                                    })}
                                    . Everything you entered is still here, including documents that finished uploading.
                                </p>
                                <p className="mt-1.5 text-xs">
                                    A document that was still uploading when you left would need to be added again.
                                </p>
                            </Alert>
                        )}

                        {draftNotice && (
                            <Alert
                                variant={draftNotice.ok ? 'success' : 'error'}
                                title={draftNotice.ok ? 'Draft saved' : 'Draft not saved'}
                                onClose={() => setDraftNotice(null)}
                            >
                                {draftNotice.message}
                            </Alert>
                        )}

                        {Object.keys(errors).length > 0 && (
                            <Alert variant="error" title="Please fix the following before continuing">
                                <ul className="list-inside list-disc space-y-0.5">
                                    {Object.values(errors).slice(0, 6).map((msg, i) => <li key={i}>{msg}</li>)}
                                </ul>
                            </Alert>
                        )}

                        {submitError && (
                            <Alert variant="error" title="Submission failed" onClose={() => setSubmitError('')}>
                                {submitError}
                            </Alert>
                        )}

                        {/* Mobile: the checklist sits above the form on the
                            first two sections so it is easy to find before
                            entering details, per the brief. */}
                        {currentPosition <= 1 && (
                            <section className="rounded-xl border border-brand-border bg-brand-bg p-4 lg:hidden">
                                <DocumentChecklist />
                            </section>
                        )}

                        <section className="rounded-xl border border-brand-border bg-white p-4 sm:p-6">
                            <div className="mb-4">
                                <p className="text-[11px] font-semibold uppercase tracking-wider text-brand-green">
                                    Step {currentPosition + 1} of {visibleSteps.length}
                                </p>
                                <h1 className="mt-0.5 text-lg font-bold tracking-tight text-slate-800">
                                    {currentSection.title}
                                </h1>
                                <p className="mt-1 text-sm text-slate-500">{currentSection.purpose}</p>
                            </div>
                            {stepComponents[currentStep]}
                        </section>

                        <div className="rounded-xl border border-brand-border bg-white p-3 sm:p-4">
                            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                                <div className="flex gap-2">
                                    <button
                                        type="button"
                                        onClick={handleBack}
                                        disabled={isFirstStep}
                                        className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus:outline-none focus:ring-4 focus:ring-slate-100 disabled:cursor-not-allowed disabled:opacity-40 sm:flex-none sm:py-2.5"
                                    >
                                        <ChevronLeft size={16} /> Back
                                    </button>
                                    <button
                                        type="button"
                                        onClick={handleSaveDraft}
                                        className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus:outline-none focus:ring-4 focus:ring-slate-100 sm:flex-none sm:py-2.5"
                                    >
                                        <Save size={16} /> Save draft
                                    </button>
                                </div>

                                <div className="flex gap-2">
                                    {!isLastStep && (
                                        <button
                                            type="button"
                                            onClick={handleReviewApplication}
                                            className="hidden items-center justify-center gap-1.5 rounded-lg border border-brand-green px-4 py-2.5 text-sm font-semibold text-brand-green transition-colors hover:bg-brand-bg focus:outline-none focus:ring-4 focus:ring-brand-green/15 sm:inline-flex"
                                        >
                                            <ClipboardCheck size={16} /> Review
                                        </button>
                                    )}
                                    {!isLastStep ? (
                                        <button
                                            type="button"
                                            onClick={handleContinue}
                                            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-brand-green px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-brand-green-hover focus:outline-none focus:ring-4 focus:ring-brand-green/20 sm:w-auto sm:py-2.5"
                                        >
                                            Continue <ChevronRight size={16} />
                                        </button>
                                    ) : (
                                        <button
                                            type="button"
                                            onClick={handleSubmit}
                                            disabled={submitting || !canSubmit}
                                            title={!canSubmit ? 'Complete every section before submitting' : undefined}
                                            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-brand-green px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-brand-green-hover focus:outline-none focus:ring-4 focus:ring-brand-green/20 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto sm:py-2.5"
                                        >
                                            {submitting ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
                                            {submitting ? 'Submitting…' : 'Submit application'}
                                        </button>
                                    )}
                                </div>
                            </div>

                            {isLastStep && (
                                <p className="mt-3 flex items-start gap-1.5 border-t border-slate-100 pt-3 text-xs text-slate-500">
                                    {canSubmit ? (
                                        <>
                                            <CheckCircle2 size={13} className="mt-px flex-shrink-0 text-brand-green" />
                                            Every section is complete. Submitting sends your application to LACRA for review.
                                        </>
                                    ) : (
                                        <>
                                            <Info size={13} className="mt-px flex-shrink-0 text-slate-400" />
                                            {outstanding.length} section{outstanding.length === 1 ? '' : 's'} still
                                            needs attention before you can submit — see the list above.
                                        </>
                                    )}
                                </p>
                            )}
                        </div>

                        {lastSavedAt && (
                            <p className="text-center text-xs text-slate-400">
                                Last saved on this device: {new Date(lastSavedAt).toLocaleString()}
                            </p>
                        )}
                    </div>

                    {/* Desktop: checklist beside the form, always visible so
                        applicants can see requirements before they start and
                        track progress as they go. */}
                    <aside className="hidden lg:block">
                        <div className="sticky top-6 rounded-xl border border-brand-border bg-brand-bg p-5">
                            <DocumentChecklist />
                        </div>
                    </aside>
                </div>
            </div>
        </div>
    );
};

// Top-level export: wraps the wizard body in its own RegistrationProvider
// so this module is fully self-contained at a public route, and an
// ErrorBoundary so a corrupt local draft cannot blank the page.
const ApplicationWizard: React.FC = () => {
    const provider = useMemo(
        () => (
            <ErrorBoundary label="Application Wizard" onError={() => clearStoredDraft()}>
                <RegistrationProvider><WizardInner /></RegistrationProvider>
            </ErrorBoundary>
        ),
        []
    );
    return provider;
};

export default ApplicationWizard;
