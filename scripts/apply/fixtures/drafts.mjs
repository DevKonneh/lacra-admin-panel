// ---------------------------------------------------------------------------
// Seeded test drafts for the /apply registration wizard.
//
// Purpose: reach the "Supporting documents" step for every permit category
// with data that passes validateStep1..validateStep4, so the document step
// can be inspected without hand-filling People / Operations first. Documents
// are deliberately left blank so the step starts at "0 of N uploaded".
//
// These are TEST fixtures. They contain no real personal data.
//
// Used by:
//   scripts/apply/verify-supporting-documents.mjs   (browser check)
//   scripts/apply/seed-draft.mjs                    (manual seeding)
// ---------------------------------------------------------------------------

/** The localStorage key RegistrationContext persists drafts under. */
export const DRAFT_STORAGE_KEY = 'lacra_registration_draft_v1';

const phone = '+231770123456';

const agent = (n) => ({
    id: `p-agent-${n}`,
    role: 'Agent',
    fullName: `Seed Agent ${n}`,
    nationalId: `AG-${n}-0000`,
    phone,
    email: '',
    county: 'Bong',
    district: 'Jorquelleh',
    community: '',
    address: '',
    photo: null,
    startDate: '2026-01-05',
    status: 'ACTIVE',
});

const clerk = {
    id: 'p-clerk-1',
    role: 'Clerk',
    fullName: 'Seed Weighing Clerk',
    nationalId: 'CL-1-0000',
    phone,
    email: '',
    county: 'Bong',
    district: 'Jorquelleh',
    community: '',
    address: '',
    photo: null,
    startDate: '2026-01-05',
    status: 'ACTIVE',
};

const baseWarehouse = {
    name: 'Seed Central Warehouse',
    code: 'WH-SEED-1',
    type: 'Standard',
    county: 'Bong',
    district: 'Jorquelleh',
    community: '',
    address: 'Seed Street, Gbarnga',
    gps: '6.3005, -10.7969',
    capacity: '500',
    capacityUnit: 'METRIC_TON',
    distanceToOffice: '20',
    scaleType: 'Digital platform scale',
    ownership: 'OWNED',
    qualityControlNotes: '',
    fumigationNotes: '',
};

const exporterOps = {
    exportVolume: '1200',
    exportUnit: 'Metric Ton',
    destinationCountries: 'Belgium, Netherlands',
    exitPoint: 'Freeport of Monrovia',
    sourceOfCommodities: 'Registered cooperatives in Bong and Lofa',
    sourceFarmGeo: '',
    traceabilityNotes: '',
};

/**
 * A complete ApplicationState (steps 1-4 valid, documents intentionally empty)
 * for the given category.
 */
export function buildDraft(category) {
    const state = {
        step1: {
            category,
            commodity: 'COCOA',
            // Local Buyer/Agency/Cooperative have a fixed applicant kind; the
            // Exporter categories still require an explicit choice.
            applicantKind: 'ORGANIZATION',
            isRenewal: false,
            previousNumber: '',
        },
        buyer: {},
        agency: {},
        cooperative: {},
        exporter: {},
        warehouse: { ...baseWarehouse },
        personnel: [],
        leadership: [],
        farmers: [],
        owners: [],
        suppliers: [],
        documents: {},
        declaration: {},
    };

    if (category === 'LOCAL_BUYER') {
        state.step1.applicantKind = 'INDIVIDUAL';
        state.buyer = {
            fullName: 'Seed Local Buyer',
            nationality: 'Liberian',
            idType: 'NATIONAL_ID',
            idNumber: 'LBR-SEED-0001',
            phone,
            altPhone: '',
            email: '',
            county: 'Bong',
            district: 'Jorquelleh',
            community: '',
            address: 'Seed Street, Gbarnga',
            photo: null,
            businessName: 'Seed Produce Enterprise',
            entityType: 'SOLE_PROPRIETORSHIP',
            businessRegNumber: 'BR-SEED-1',
            tin: 'TIN-SEED-1',
            buyingCounties: ['Bong'],
            buyingLocation: 'Gbarnga market',
            yearsExperience: '5',
        };
        // Local Producer Buyer has no warehouse/operations step.
        state.warehouse = {
            name: '', code: '', type: '', county: '', district: '', community: '', address: '', gps: '',
            capacity: '', capacityUnit: '', distanceToOffice: '', scaleType: '', ownership: '',
            qualityControlNotes: '', fumigationNotes: '',
        };
    }

    if (category === 'AGENCY') {
        state.agency = {
            legalName: 'Seed Agency Ltd',
            entityType: 'LLC',
            businessRegNumber: 'BR-SEED-AG',
            tin: 'TIN-SEED-AG',
            taxClearanceNumber: 'TC-SEED-AG',
            phone,
            altPhone: '',
            email: '',
            county: 'Bong',
            district: 'Jorquelleh',
            community: '',
            address: 'Seed Street, Gbarnga',
            intendedCommodities: ['COCOA'],
            estimatedAnnualPurchaseVolume: '900',
            expectedAreasOfOperation: 'Bong, Lofa',
            ownerFullName: 'Seed Owner',
            ownerNationality: 'Liberian',
            ownerIdType: 'NATIONAL_ID',
            ownerIdNumber: 'LBR-SEED-OWNER',
            ownerCitizenshipProof: null,
            signatoryName: 'Seed Signatory',
            signatoryPosition: 'Managing Director',
            signatoryPhone: phone,
            signatoryEmail: '',
            signatoryPhoto: null,
            businessLogo: null,
            bankName: 'Ecobank Liberia',
            bankAccountName: 'Seed Agency Ltd',
            bankAccountNumber: '0123456789',
            // Must meet MIN_BANK_BALANCE.AGENCY = 5,000
            bankBalance: '6000',
            bankStatementDate: '2026-11-01',
        };
        state.personnel = [agent(1), agent(2), agent(3), clerk];
    }

    if (category === 'COOPERATIVE') {
        state.cooperative = {
            legalName: 'Seed Farmers Cooperative',
            entityType: 'COOPERATIVE_SOCIETY',
            cdaNumber: 'CDA-SEED-1',
            businessRegNumber: 'BR-SEED-CO',
            tin: 'TIN-SEED-CO',
            taxClearanceNumber: 'TC-SEED-CO',
            dateEstablished: '2019-03-01',
            phone,
            altPhone: '',
            email: '',
            county: 'Bong',
            district: 'Jorquelleh',
            community: '',
            address: 'Seed Street, Gbarnga',
            repFullName: 'Seed Representative',
            repPosition: 'Chairperson',
            repNationalId: 'LBR-SEED-REP',
            repPhone: phone,
            repEmail: '',
            repCounty: 'Bong',
            repDistrict: 'Jorquelleh',
            repAddress: 'Seed Street, Gbarnga',
            repPhoto: null,
            intendedCommodities: ['COCOA'],
            estimatedAnnualPurchaseVolume: '700',
            expectedAreasOfOperation: 'Bong',
            bankName: 'Ecobank Liberia',
            bankAccountName: 'Seed Farmers Cooperative',
            bankAccountNumber: '9876543210',
            // Must meet MIN_BANK_BALANCE.COOPERATIVE = 3,000
            bankBalance: '4000',
            bankStatementDate: '2026-11-01',
        };
        state.personnel = [agent(1), agent(2), agent(3), clerk];
        state.leadership = [{
            id: 'l-1',
            role: 'Chairperson',
            fullName: 'Seed Representative',
            nationalId: 'LBR-SEED-REP',
            phone,
            email: '',
            county: 'Bong',
            district: 'Jorquelleh',
            community: '',
            address: '',
            photo: null,
            startDate: '2019-03-01',
            status: 'ACTIVE',
        }];
        state.farmers = [{
            id: 'f-1',
            memberId: 'MEM-0001',
            fullName: 'Seed Member Farmer',
            gender: 'Female',
            phone,
            county: 'Bong',
            district: 'Jorquelleh',
            community: '',
            commodity: 'COCOA',
            gps: '6.3005, -10.7969',
        }];
    }

    if (category === 'LOCAL_EXPORTER' || category === 'FOREIGN_EXPORTER') {
        const isLocal = category === 'LOCAL_EXPORTER';
        state.exporter = {
            legalName: `Seed ${isLocal ? 'Local' : 'Foreign'} Exporter Inc`,
            tradingName: 'Seed Exporter',
            entityType: 'CORPORATION',
            businessRegNumber: `BR-SEED-${isLocal ? 'LE' : 'FE'}`,
            tin: `TIN-SEED-${isLocal ? 'LE' : 'FE'}`,
            taxClearanceNumber: 'TC-SEED-X',
            countryOfIncorporation: isLocal ? 'Liberia' : 'Netherlands',
            dateOfIncorporation: '2015-06-01',
            phone,
            altPhone: '',
            email: '',
            county: 'Montserrado',
            district: 'Greater Monrovia',
            community: '',
            address: 'Seed Avenue, Monrovia',
            intendedCommodities: ['COCOA'],
            estimatedAnnualPurchaseVolume: '2000',
            expectedAreasOfOperation: 'Bong, Lofa',
            signatoryName: 'Seed Signatory',
            signatoryPosition: 'Export Manager',
            signatoryIdNumber: 'LBR-SEED-SIG',
            signatoryPhone: phone,
            signatoryEmail: '',
            signatoryPhoto: null,
            businessLogo: null,
            bankName: 'Ecobank Liberia',
            bankAccountName: `Seed ${isLocal ? 'Local' : 'Foreign'} Exporter Inc`,
            bankAccountNumber: '5550001111',
            currency: 'USD',
            // MIN_BANK_BALANCE: LOCAL_EXPORTER 25,000 / FOREIGN_EXPORTER 50,000
            bankBalance: isLocal ? '30000' : '60000',
            bankStatementDate: '2026-11-01',
            ...exporterOps,
        };
        state.warehouse = { ...baseWarehouse, county: 'Montserrado', district: 'Greater Monrovia' };
        // Ownership split must total exactly 100%.
        state.owners = [{
            id: 'o-1',
            fullName: 'Seed Owner',
            nationality: isLocal ? 'Liberian' : 'Dutch',
            idType: 'PASSPORT',
            idNumber: 'P-SEED-0001',
            ownershipPercent: 100,
            phone,
            email: '',
            citizenshipProof: null,
        }];
    }

    return state;
}

/** The shape RegistrationContext writes to localStorage. */
export function buildDraftPayload(category, savedAt = new Date().toISOString()) {
    return { state: buildDraft(category), savedAt };
}
