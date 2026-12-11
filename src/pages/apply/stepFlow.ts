// ---------------------------------------------------------------------------
// Single source of truth for the /apply step sequence.
//
// The application is described in named SECTIONS rather than positional step
// numbers, so anything that refers to "the documents step" keeps referring to
// the right thing even when a category's flow is shorter or longer. Adding or
// removing a section for one category can no longer silently shift the meaning
// of help text, error messages or the review page's Edit links.
//
// The inclusion rules below are the licensing rules that already governed the
// wizard (see the former ApplicationWizard skipStep3/skipStep4 flags):
//   - Local Produce Buyer is the applicant personally buying in one county.
//     There is no separate owner/responsible-persons record (the applicant IS
//     the individual) and no warehouse requirement at all, so both sections
//     are omitted. This is the "shorter Local Produce Buyer path".
//   - Agency: owns a warehouse and must register 3 buyers + 1 weighing clerk.
//   - Cooperative: same warehouse and personnel obligations, plus leadership
//     and a farmer/member register.
//   - Local / Foreign Exporter: warehouse plus export operations, 100%
//     ownership split and an authorised signatory.
// ---------------------------------------------------------------------------

import type { ApplicationCategory } from './types';

export type SectionKey = 'type' | 'details' | 'people' | 'operations' | 'documents' | 'review';

export interface SectionDef {
    key: SectionKey;
    /** Full name, used in headings, review cards and error messages. */
    title: string;
    /** Compact name for the progress stepper. */
    shortTitle: string;
    /** One plain-language line describing why the section is asked for. */
    purpose: string;
}

export const SECTIONS: Record<SectionKey, SectionDef> = {
    type: {
        key: 'type',
        title: 'Application type',
        shortTitle: 'Type',
        purpose: 'What you are applying for, and whether it is new or a renewal.',
    },
    details: {
        key: 'details',
        title: 'Applicant details',
        shortTitle: 'Details',
        purpose: 'Who is applying, and where they can be reached.',
    },
    people: {
        key: 'people',
        title: 'Owners and responsible persons',
        shortTitle: 'People',
        purpose: 'Who owns the business and who is responsible for it.',
    },
    operations: {
        key: 'operations',
        title: 'Operations and warehouse',
        shortTitle: 'Operations',
        purpose: 'Where produce is bought, weighed and stored before it moves on.',
    },
    documents: {
        key: 'documents',
        title: 'Supporting documents',
        shortTitle: 'Documents',
        purpose: 'The papers LACRA must see before a permit or licence can be issued.',
    },
    review: {
        key: 'review',
        title: 'Declaration and review',
        shortTitle: 'Review',
        purpose: 'Check every section, confirm the declaration and submit.',
    },
};

/**
 * The full six-section path, in the order a first-time applicant should meet
 * the sections. Categories that skip a section simply drop it from this list.
 */
const FULL_FLOW: SectionKey[] = ['type', 'details', 'people', 'operations', 'documents', 'review'];

/**
 * Local Produce Buyer: no owner/responsible-persons section and no warehouse
 * section. Intentionally shorter than every other category.
 */
const LOCAL_BUYER_FLOW: SectionKey[] = ['type', 'details', 'documents', 'review'];

/**
 * The ordered sections for a category. With no category chosen yet we return
 * the full path so the stepper and the document checklist can show the
 * complete picture while the applicant is deciding.
 */
export function sectionsForCategory(category: ApplicationCategory | ''): SectionKey[] {
    if (category === 'LOCAL_BUYER') return LOCAL_BUYER_FLOW;
    return FULL_FLOW;
}

/**
 * Position of every section in the full six-section path. The wizard's
 * numeric `currentStep` in RegistrationContext is an index into THIS order,
 * not into a category's shortened flow, so a Local Produce Buyer's documents
 * section is still step 4 even though it is only their third visible step.
 * That keeps stored drafts and Step6Review's Edit links valid.
 */
export const SECTION_INDEX: Record<SectionKey, number> = {
    type: 0,
    details: 1,
    people: 2,
    operations: 3,
    documents: 4,
    review: 5,
};

export function sectionIndex(flow: SectionKey[], key: SectionKey): number {
    return flow.indexOf(key);
}

/** The section that lives at a given wizard step index. */
export function sectionAt(index: number): SectionKey {
    return FULL_FLOW[index] ?? 'review';
}

/** Human-readable list of a category's section names, for help text. */
export function sectionNames(flow: SectionKey[]): string {
    return flow
        .filter((k) => k !== 'review')
        .map((k) => SECTIONS[k].title.toLowerCase())
        .join(', ');
}
