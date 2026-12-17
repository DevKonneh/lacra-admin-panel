// ---------------------------------------------------------------------------
// Verify the Supporting Documents step shows exactly ONE applicant photograph
// upload per permit category, and that the checklist count, the
// "still needed" count and the document cards all agree.
//
// This is the regression check for the duplicate-passport-photo bug, where
// Local Produce Buyer rendered the photograph twice (once from
// DOCUMENT_REQUIREMENTS, once from a separate hand-built photo block) and
// reported "4 still missing" against a checklist of 3.
//
// It seeds a draft that already satisfies validateStep1..validateStep4, so it
// reaches Supporting Documents regardless of how long that category's flow is,
// then asserts against the values in src/pages/apply/documentRequirements.ts.
//
// Run:
//   npm run dev                       # in another terminal (port 5060)
//   npm run verify:apply-documents
//
// Options (environment variables):
//   APPLY_BASE_URL   default http://localhost:5060
//   OUT_DIR          default /tmp/lacra-apply-verify   (screenshots)
//   CATEGORY         limit to one category, e.g. CATEGORY=AGENCY
// ---------------------------------------------------------------------------

import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { DRAFT_STORAGE_KEY, buildDraftPayload } from './fixtures/drafts.mjs';

const BASE = process.env.APPLY_BASE_URL || 'http://localhost:5060';
const OUT_DIR = process.env.OUT_DIR || '/tmp/lacra-apply-verify';
const ONLY = process.env.CATEGORY || '';

// Expected values, read off DOCUMENT_REQUIREMENTS + documentPlan.ts:
//   required total = required document keys + the synthetic applicant-photo
//                    slot where one exists
//   file inputs    = required total + optional keys
const EXPECTED = {
    LOCAL_BUYER: {
        name: 'Local Produce Buyer',
        required: 3,
        fileInputs: 4,
        photoLabel: 'Passport-size photograph',
    },
    AGENCY: {
        name: 'Agency',
        required: 8,
        fileInputs: 9,
        photoLabel: 'Passport-size photograph of the agency head',
    },
    COOPERATIVE: {
        name: 'Cooperative',
        required: 15,
        fileInputs: 16,
        photoLabel: 'Passport-size photograph of the authorised representative',
    },
    LOCAL_EXPORTER: {
        name: 'Local Exporter',
        required: 6,
        fileInputs: 8,
        photoLabel: 'Passport-size photograph of the authorised signatory',
    },
    FOREIGN_EXPORTER: {
        name: 'Foreign Exporter',
        required: 5,
        fileInputs: 7,
        photoLabel: 'Passport-size photograph of the authorised signatory',
    },
};

const categories = Object.keys(EXPECTED).filter((c) => !ONLY || c === ONLY);

/** Snapshot of the documents step, read from the live DOM. */
async function readDocumentsStep(page) {
    return page.evaluate(() => {
        const aside = document.querySelector('aside')?.innerText || '';
        const text = document.body.innerText;

        const checklist = aside.match(/(\d+) of (\d+) required documents uploaded/);
        const needed = text.match(/(\d+) required items? still missing or uploading \((\d+) of (\d+) uploaded\)/);
        const okLine = text.match(/(\d+) of (\d+) required items are uploaded/);

        // Each DocumentUpload card wraps one hidden file input.
        const cards = Array.from(document.querySelectorAll('input[type=file]')).map((input) => {
            const card = input.closest('div.rounded-xl');
            return {
                label: (card?.querySelector('p')?.textContent || '').trim(),
                uploaded: /Upload complete/i.test(card?.textContent || ''),
            };
        });

        return {
            checklistUploaded: checklist ? Number(checklist[1]) : null,
            checklistTotal: checklist ? Number(checklist[2]) : null,
            stillNeeded: needed ? Number(needed[1]) : (okLine ? 0 : null),
            bannerUploaded: needed ? Number(needed[2]) : (okLine ? Number(okLine[1]) : null),
            bannerTotal: needed ? Number(needed[3]) : (okLine ? Number(okLine[2]) : null),
            cards,
            fileInputs: cards.length,
        };
    });
}

/**
 * Walks forward with Continue until the Supporting Documents step is shown.
 *
 * Detection is anchored on a sentence that only Step5Documents renders
 * ("Add each item below..."). Checking merely for "Supporting documents" +
 * a file input is not enough: the People/Owners step also renders uploads
 * (Business Logo, Proof of Liberian Citizenship), so a loose check stops
 * there and reports the wrong cards.
 */
async function reachDocumentsStep(page) {
    for (let i = 0; i < 10; i += 1) {
        const atDocuments = await page.evaluate(
            () => /Add each item below/i.test(document.body.innerText)
        );
        if (atDocuments) return true;

        const cont = page.getByRole('button', { name: /^Continue/i });
        if ((await cont.count()) === 0) return false;
        await cont.first().click();
        await page.waitForTimeout(900);
    }
    return false;
}

const results = [];

async function runCategory(browser, category) {
    const spec = EXPECTED[category];
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));

    // No backend in this environment: stand in for POST /api/applications/upload.
    await page.route('**/api/applications/upload', async (route) => {
        await new Promise((r) => setTimeout(r, 100));
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                success: true,
                data: {
                    url: `https://res.cloudinary.com/lacra/seed/${category}.png`,
                    name: `${category}.png`,
                },
            }),
        });
    });

    const record = { category, name: spec.name, checks: {}, pass: true };
    const fail = (key, detail) => {
        record.pass = false;
        record.checks[key] = { ok: false, ...detail };
    };
    const ok = (key, detail) => { record.checks[key] = { ok: true, ...detail }; };

    try {
        // Seed the draft on the app's origin, then reload so it is loaded.
        await page.goto(`${BASE}/apply`, { waitUntil: 'networkidle' });
        await page.evaluate(
            ([key, payload]) => localStorage.setItem(key, JSON.stringify(payload)),
            [DRAFT_STORAGE_KEY, buildDraftPayload(category)]
        );
        await page.reload({ waitUntil: 'networkidle' });
        await page.waitForTimeout(1200);

        const reached = await reachDocumentsStep(page);
        if (!reached) {
            fail('reachedDocumentsStep', { detail: 'Could not reach Supporting documents; seed may be invalid.' });
            record.pass = false;
            record.pageErrors = pageErrors;
            return record;
        }

        // ---- Blank step -------------------------------------------------
        const blank = await readDocumentsStep(page);
        await page.screenshot({ path: join(OUT_DIR, `${category}-1-blank.png`), fullPage: true });

        const photoCards = blank.cards.filter((c) => c.label === spec.photoLabel);
        if (photoCards.length === 1) ok('singleApplicantPhotoUpload', { count: photoCards.length });
        else fail('singleApplicantPhotoUpload', { expected: 1, actual: photoCards.length, labels: blank.cards.map((c) => c.label) });

        if (blank.checklistUploaded === 0 && blank.checklistTotal === spec.required) {
            ok('blankChecklist', { uploaded: 0, total: spec.required });
        } else {
            fail('blankChecklist', { expected: { uploaded: 0, total: spec.required }, actual: blank });
        }

        if (blank.stillNeeded === spec.required) ok('blankStillNeeded', { stillNeeded: blank.stillNeeded });
        else fail('blankStillNeeded', { expected: spec.required, actual: blank.stillNeeded });

        if (blank.fileInputs === spec.fileInputs) ok('documentCardCount', { count: blank.fileInputs });
        else fail('documentCardCount', { expected: spec.fileInputs, actual: blank.fileInputs });

        // The banner must agree with the checklist - this is exactly the
        // "4 items still missing vs 3 required" mismatch that was reported.
        const bannerAgrees = blank.bannerUploaded === blank.checklistUploaded
            && blank.bannerTotal === blank.checklistTotal
            && blank.stillNeeded === blank.checklistTotal - blank.checklistUploaded;
        if (bannerAgrees) ok('bannerAgreesWithChecklist', { uploaded: blank.bannerUploaded, total: blank.bannerTotal });
        else fail('bannerAgreesWithChecklist', { checklist: blank, bannerUploaded: blank.bannerUploaded, bannerTotal: blank.bannerTotal });

        // ---- Upload the applicant photograph once ------------------------
        const photoIndex = blank.cards.findIndex((c) => c.label === spec.photoLabel);
        if (photoIndex >= 0) {
            await page.locator('input[type=file]').nth(photoIndex).setInputFiles({
                name: 'applicant-photo.png',
                mimeType: 'image/png',
                // 1x1 transparent PNG
                buffer: Buffer.from(
                    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
                    'base64'
                ),
            });
            await page.waitForTimeout(1000);

            const afterPhoto = await readDocumentsStep(page);
            await page.screenshot({ path: join(OUT_DIR, `${category}-2-photo-uploaded.png`), fullPage: true });

            const credited = afterPhoto.checklistUploaded === 1
                && afterPhoto.stillNeeded === spec.required - 1
                && afterPhoto.cards.filter((c) => c.uploaded).length === 1;
            if (credited) {
                ok('photoCreditedOnce', {
                    checklistUploaded: afterPhoto.checklistUploaded,
                    stillNeeded: afterPhoto.stillNeeded,
                });
            } else {
                fail('photoCreditedOnce', {
                    expected: { checklistUploaded: 1, stillNeeded: spec.required - 1 },
                    actual: { checklistUploaded: afterPhoto.checklistUploaded, stillNeeded: afterPhoto.stillNeeded },
                });
            }

            // Removing it must make the requirement incomplete again.
            await page.evaluate((idx) => {
                const input = document.querySelectorAll('input[type=file]')[idx];
                input.closest('div.rounded-xl')?.querySelector('button[title="Delete document"]')?.click();
            }, photoIndex);
            await page.waitForTimeout(800);

            const afterRemoval = await readDocumentsStep(page);
            if (afterRemoval.checklistUploaded === 0 && afterRemoval.stillNeeded === spec.required) {
                ok('removalMakesItRequiredAgain', { stillNeeded: afterRemoval.stillNeeded });
            } else {
                fail('removalMakesItRequiredAgain', {
                    expected: { checklistUploaded: 0, stillNeeded: spec.required },
                    actual: { checklistUploaded: afterRemoval.checklistUploaded, stillNeeded: afterRemoval.stillNeeded },
                });
            }
        }

        if (pageErrors.length) {
            record.pass = false;
            record.checks.noPageErrors = { ok: false, pageErrors };
        } else {
            record.checks.noPageErrors = { ok: true };
        }
    } catch (err) {
        record.pass = false;
        record.error = String(err).split('\n')[0];
    } finally {
        await page.close();
    }
    return record;
}

const browser = await chromium.launch({
    args: ['--explicitly-allowed-ports=5060'],
});
mkdirSync(OUT_DIR, { recursive: true });

try {
    for (const category of categories) {
        const record = await runCategory(browser, category);
        results.push(record);
        const status = record.pass ? 'PASS' : 'FAIL';
        console.log(`${status}  ${category.padEnd(17)} ${record.name}`);
        for (const [key, value] of Object.entries(record.checks)) {
            if (!value.ok) console.log(`        - ${key}: ${JSON.stringify(value)}`);
        }
        if (record.error) console.log(`        error: ${record.error}`);
    }
} finally {
    await browser.close();
}

const failed = results.filter((r) => !r.pass);
console.log(`\n${results.length - failed.length}/${results.length} categories passed.`);
console.log(`Screenshots: ${OUT_DIR}`);
if (failed.length) {
    console.log(`\nFailed: ${failed.map((r) => r.category).join(', ')}`);
    process.exit(1);
}
