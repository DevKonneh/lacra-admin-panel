// ---------------------------------------------------------------------------
// Seed a /apply draft into the browser so the wizard reopens with steps 1-4
// already valid and the applicant standing on (or able to reach) the
// Supporting Documents step.
//
// Useful for eyeballing the documents step of a long category (Agency,
// Cooperative, Local/Exporter) without hand-filling People and Operations.
//
// Run:
//   npm run dev                        # in another terminal (port 5060)
//   npm run seed:apply-draft -- AGENCY
//
// Then open http://localhost:5060/apply in that browser window.
// Categories: LOCAL_BUYER | AGENCY | COOPERATIVE | LOCAL_EXPORTER | FOREIGN_EXPORTER
// ---------------------------------------------------------------------------

import { chromium } from 'playwright';
import { DRAFT_STORAGE_KEY, buildDraftPayload } from './fixtures/drafts.mjs';

const BASE = process.env.APPLY_BASE_URL || 'http://localhost:5060';
const category = (process.argv[2] || 'AGENCY').toUpperCase();

const VALID = ['LOCAL_BUYER', 'AGENCY', 'COOPERATIVE', 'LOCAL_EXPORTER', 'FOREIGN_EXPORTER'];
if (!VALID.includes(category)) {
    console.error(`Unknown category "${category}". Use one of: ${VALID.join(', ')}`);
    process.exit(1);
}

// A persistent context keeps the seeded origin storage around after the
// script exits, so the developer's next visit already has the draft.
// Headless by default so it runs unattended; set SHOW=1 to watch it work.
const context = await chromium.launchPersistentContext('/tmp/lacra-seed-profile', {
    headless: process.env.SHOW !== '1',
    viewport: { width: 1280, height: 900 },
    args: ['--explicitly-allowed-ports=5060'],
});

const page = await context.newPage();
await page.goto(`${BASE}/apply`, { waitUntil: 'networkidle' });
await page.evaluate(
    ([key, payload]) => localStorage.setItem(key, JSON.stringify(payload)),
    [DRAFT_STORAGE_KEY, buildDraftPayload(category)]
);
await context.close();

console.log(`Seeded a ${category} draft into ${BASE}/apply`);
console.log('Open /apply in a browser window that shares that profile to inspect it.');
