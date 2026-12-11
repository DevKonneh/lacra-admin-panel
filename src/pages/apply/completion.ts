// ---------------------------------------------------------------------------
// Completion model for the review page.
//
// The review section answers two questions the applicant actually asks:
//   1. Which sections still have something missing?
//   2. Can I submit yet?
//
// It does this by running the SAME per-step validators the wizard uses to
// advance, so the review page can never disagree with what Continue would
// have accepted. Nothing here re-implements a rule; it only groups the
// existing validators' output by section.
// ---------------------------------------------------------------------------

import type { ApplicationState } from './types';
import type { ApplicationCategory } from './types';
import { SECTIONS, type SectionKey, sectionsForCategory } from './stepFlow';
import type { FieldErrors } from './validators';

import { validateStep2 } from './steps/Step2BusinessInfo';
import { validateStep3 } from './steps/Step3OwnersPersonnel';
import { validateStep4 } from './steps/Step4Warehouse';
import { validateStep5 } from './steps/Step5Documents';
import { validateStep6 } from './steps/Step6Review';
import { validateStep1 } from './steps/Step1ApplicationType';

export interface SectionStatus {
    key: SectionKey;
    title: string;
    /** Field errors for this section, keyed by field name. */
    errors: FieldErrors;
    /** True when the section has no outstanding errors. */
    complete: boolean;
    /** The wizard step index to send the applicant to when they click Edit. */
    stepIndex: number;
}

/**
 * Runs every validator for the selected category and groups the results by
 * section. `captchaExpected` is passed through because the declaration
 * section includes the arithmetic check.
 */
export function assessCompletion(
    state: ApplicationState,
    captchaExpected: number
): SectionStatus[] {
    const category = state.step1.category as ApplicationCategory | '';
    const flow = sectionsForCategory(category);

    const bySection: Record<SectionKey, FieldErrors> = {
        type: {},
        details: {},
        people: {},
        operations: {},
        documents: {},
        review: {},
    };

    bySection.type = validateStep1(state.step1) as FieldErrors;
    if (category) {
        bySection.details = validateStep2(category, state);
        bySection.people = validateStep3(category, state);
        bySection.operations = validateStep4(category, state);
        bySection.documents = validateStep5(category, state);
    }
    bySection.review = validateStep6(state, captchaExpected);

    // Map section keys to their fixed position in the six-section path so
    // Edit links continue to point at the right component.
    const stepIndexFor: Record<SectionKey, number> = {
        type: 0, details: 1, people: 2, operations: 3, documents: 4, review: 5,
    };

    return flow.map((key) => ({
        key,
        title: SECTIONS[key].title,
        errors: bySection[key],
        complete: Object.keys(bySection[key]).length === 0,
        stepIndex: stepIndexFor[key],
    }));
}

/** Sections still holding at least one outstanding problem, in flow order. */
export function incompleteSections(statuses: SectionStatus[]): SectionStatus[] {
    return statuses.filter((s) => !s.complete);
}

/** Every outstanding message, flattened, for the pre-submit summary. */
export function allOutstandingMessages(statuses: SectionStatus[]): { section: string; message: string }[] {
    return statuses.flatMap((s) =>
        Object.values(s.errors).map((message) => ({ section: s.title, message }))
    );
}
