import React, { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { getFarmers, type Farmer } from '../../api/farmers';
import { resolveFileUrl } from '../../utils/fileUrl';
import SafeImage from '../../components/SafeImage';
import { useAuth } from '../../context/AuthContext';
import { UserRole } from '../../types';
import {
    Search, X, Download, Loader2, AlertTriangle, RefreshCw, ChevronLeft, ChevronRight,
    ListFilter, CheckCircle2, ShieldCheck, Sprout, MapPin, Ruler, MapPinned, ArrowUpRight,
    User, ClipboardList, Info,
} from 'lucide-react';
import PageHeader from '../../components/ui/PageHeader';
import { buttonClasses } from '../../components/ui/buttonStyles';
import { COUNTY_NAMES } from '../../data/liberiaCounties';
import { formatFarmerId, farmerFullName } from './farmerListHelpers';
import {
    collectVerifiedFarms, summariseVerified, distinctCrops, buildVerifiedCsv,
    matchesCarriedFilters, readCarriedFilters, describeCarriedFilters,
    MIN_VERIFIED_AREA_HA, REQUIREMENTS,
    type VerifiedFarmRow,
} from './verifiedFarmHelpers';

const PAGE_SIZE_OPTIONS = [20, 50, 100] as const;

const CROP_COLORS: Record<string, string> = {
    Cocoa: 'bg-amber-50 text-amber-800 border-amber-200',
    Coffee: 'bg-orange-50 text-orange-800 border-orange-200',
    Palm: 'bg-lime-50 text-lime-800 border-lime-200',
};

const cropClass = (crop: string) =>
    CROP_COLORS[crop] ?? 'bg-slate-50 text-slate-700 border-slate-200';

const FallbackAvatar: React.FC<{ className?: string }> = ({ className = 'h-9 w-9' }) => (
    <div className={`${className} rounded-full bg-gradient-to-br from-green-500 to-emerald-600 flex items-center justify-center text-white shadow-sm flex-shrink-0`}>
        <User className="h-[45%] w-[45%]" />
    </div>
);

const SummaryCard: React.FC<{
    icon: React.ReactNode;
    label: string;
    value: React.ReactNode;
    hint?: string;
    accent: string;
}> = ({ icon, label, value, hint, accent }) => (
    <div className="bg-white shadow-sm rounded-xl border border-gray-100 p-4 flex items-center gap-3">
        <div className={`h-10 w-10 rounded-lg flex items-center justify-center flex-shrink-0 ${accent}`}>{icon}</div>
        <div className="min-w-0">
            <p className="text-xs text-gray-500 truncate">{label}</p>
            <p className="text-xl font-bold text-brand-text leading-tight">{value}</p>
            {hint && <p className="text-[11px] text-gray-400 truncate">{hint}</p>}
        </div>
    </div>
);

/** Trigger a browser download for generated text without any backend call. */
function downloadCsv(filename: string, text: string) {
    // Prepend a UTF-8 BOM so Excel opens the file with the right encoding
    // instead of mangling accented names.
    const blob = new Blob(['\uFEFF' + text], { type: 'text/csv;charset=utf-8;' });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
}

/**
 * Verified Farmer List — the "verified" half of the verification area.
 *
 * SCOPE (important, and deliberately narrow):
 * This lists FARM RECORDS that meet the registration requirements — a
 * validated boundary, a known commodity, a computed area of at least
 * MIN_VERIFIED_AREA_HA, a declared size, no overlap and no open boundary
 * review, for a farmer who consented and is still active.
 *
 * It is NOT an identity verdict. Identity verification is a separate
 * decision tracked in the Identity Verification queue
 * (/farmers/verification); today every farmer in CMIS is still
 * identityStatus = 'Unverified', so this page must never imply that a row
 * here has had its owner's identity confirmed.
 *
 * The rules themselves live in verifiedFarmHelpers.ts so this page, its
 * summary cards and its CSV export cannot drift apart.
 */
const VerifiedFarmList: React.FC = () => {
    const { user } = useAuth();
    // Read-only list: ADMIN + INSPECTOR can both view it (same read access
    // as the Identity Verification queue it sits beside). There are no
    // write actions here, so no ADMIN-only gate is needed.
    const canView = user?.role === UserRole.ADMIN
        || user?.role === UserRole.SUPER_ADMIN
        || user?.role === UserRole.INSPECTOR;

    const [farmers, setFarmers] = useState<Farmer[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    // View state round-trips through the URL, matching the Farmer Registry
    // and Identity Verification queue so search/filter/page survive a jump
    // into a farm or farmer profile and back.
    const [searchParams, setSearchParams] = useSearchParams();
    const searchTerm = searchParams.get('q') || '';
    const countyFilter = searchParams.get('county') || 'All';
    const cropFilter = searchParams.get('crop') || 'All';
    const page = Math.max(1, parseInt(searchParams.get('page') || '1', 10) || 1);
    const pageSize = (parseInt(searchParams.get('size') || '20', 10) as typeof PAGE_SIZE_OPTIONS[number]) || 20;

    const setParam = (key: string, value: string | null, resetPage = true) => {
        const next = new URLSearchParams(searchParams);
        if (!value || value === 'All') next.delete(key);
        else next.set(key, value);
        if (resetPage) next.delete('page');
        setSearchParams(next);
    };

    // Filters the dashboard carried over when it linked here (date range,
    // county, district, commodity, gender, compliance status). The dashboard
    // count is computed server-side WITH those filters applied, so this page
    // must apply them too or the card and the list would disagree.
    // `verificationStatus` is deliberately NOT among them — identity
    // verification is a separate concern (see readCarriedFilters).
    const carriedFilters = useMemo(() => readCarriedFilters(searchParams), [searchParams]);
    const carriedFilterChips = useMemo(() => describeCarriedFilters(carriedFilters), [carriedFilters]);

    const fetchFarmers = async () => {
        try {
            setLoading(true);
            setError(null);
            const response = await getFarmers();
            if (response.data.status) {
                setFarmers(response.data.data);
            } else {
                setError(response.data.message || 'Failed to load the farmer registry.');
            }
        } catch (err: unknown) {
            console.error('Error fetching farmers for verified list', err);
            const status = (err as { response?: { status?: number } })?.response?.status;
            if (status === 401) {
                setError('Your session has expired. Please log in again.');
            } else if (status === 403) {
                setError('You do not have permission to view the verified farmer list.');
            } else {
                setError('Failed to load the farmer registry. Please check your connection and try again.');
            }
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchFarmers();
    }, []);

    // The qualifying population — computed from the registry using the
    // shared rule set. This is the whole "verified" definition in one place.
    const allVerified = useMemo(() => collectVerifiedFarms(farmers), [farmers]);
    const summary = useMemo(() => summariseVerified(allVerified), [allVerified]);
    const crops = useMemo(() => distinctCrops(allVerified), [allVerified]);

    const filtered = useMemo(() => {
        const term = searchTerm.trim().toLowerCase();
        return allVerified.filter((row) => {
            const f = row.farmer;
            // Filters carried over from the dashboard (date range, county,
            // district, commodity, gender, compliance status) are applied
            // FIRST, because they are what the dashboard count used. Ignoring
            // them here is what would make a filtered card disagree with the
            // list it opens.
            if (!matchesCarriedFilters(row, carriedFilters)) return false;
            const matchesSearch = !term
                || farmerFullName(f).toLowerCase().includes(term)
                || (f.farmerId ?? '').toLowerCase().includes(term)
                || (row.farm.name ?? '').toLowerCase().includes(term)
                || (f.phoneNumber ?? '').toLowerCase().includes(term);
            const matchesCounty = countyFilter === 'All'
                || (f.region ?? '').toLowerCase() === countyFilter.toLowerCase();
            const matchesCrop = cropFilter === 'All'
                || (row.farm.cropType ?? '').trim().toLowerCase() === cropFilter.toLowerCase();
            return matchesSearch && matchesCounty && matchesCrop;
        });
    }, [allVerified, searchTerm, countyFilter, cropFilter, carriedFilters]);

    const isFiltered = Boolean(
        searchTerm || countyFilter !== 'All' || cropFilter !== 'All' || carriedFilterChips.length > 0
    );
    // Clearing every filter drops the carried-over dashboard filters too, so
    // "Clear filters" always restores the full qualifying population.
    const clearAllFilters = () => setSearchParams({});

    const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
    const currentPage = Math.min(page, totalPages);
    const pageRows = filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize);
    const rangeStart = filtered.length === 0 ? 0 : (currentPage - 1) * pageSize + 1;
    const rangeEnd = Math.min(currentPage * pageSize, filtered.length);

    // DISTINCT FARMER count for the current view. This is the number the
    // dashboard card reports, so surfacing it here is what makes "the card
    // matches the list it opens" verifiable at a glance. Rows are per-farm,
    // so a farmer with several qualifying farms would otherwise inflate it.
    const filteredFarmerCount = useMemo(
        () => new Set(filtered.map((r) => r.farmer.id)).size,
        [filtered]
    );

    const handleExport = () => {
        const stamp = new Date().toISOString().slice(0, 10);
        downloadCsv(`lacra_verified_farms_${stamp}.csv`, buildVerifiedCsv(filtered));
    };

    if (!canView) {
        return (
            <div className="space-y-6">
                <PageHeader
                    breadcrumb={[{ label: 'Farmer Registry', to: '/farmers' }, { label: 'Verified Farmer List' }]}
                    title="Verified Farmer List"
                />
                <div className="bg-white border border-gray-200 rounded-lg py-16 text-center text-sm text-gray-500">
                    You do not have permission to view the verified farmer list.
                </div>
            </div>
        );
    }

    return (
        <div className="space-y-5">
            <PageHeader
                breadcrumb={[
                    { label: 'Farmer Registry', to: '/farmers' },
                    { label: 'Identity Verification', to: '/farmers/verification' },
                    { label: 'Verified Farmer List' },
                ]}
                title="Verified Farmer List"
                description="Farm records that meet the data and boundary requirements — validated boundary, known commodity, and a mapped area of at least 0.05 ha."
                actions={
                    <button
                        type="button"
                        onClick={handleExport}
                        disabled={loading || filtered.length === 0}
                        className={buttonClasses('secondary', 'md', 'disabled:opacity-60 disabled:cursor-not-allowed')}
                    >
                        <Download className="h-4 w-4" /> Export CSV
                    </button>
                }
            />

            {/* Scope note, with the full rule list behind a disclosure so the
                page stays scannable but the definition is never hidden. */}
            <details className="text-xs text-brand-muted bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
                <summary className="cursor-pointer select-none inline-flex items-center gap-1.5 text-slate-600 hover:text-slate-800 font-medium">
                    <Info className="h-3.5 w-3.5 flex-shrink-0 text-slate-500" /> What makes a farm appear on this list?
                </summary>
                <div className="mt-2 pl-5 space-y-2">
                    <p>
                        A farm is listed only when a record meets <strong>all</strong> of the requirements below.
                        This is a <strong>data and boundary</strong> check — it does not confirm the farmer&apos;s
                        identity, which is tracked separately in the{' '}
                        <Link to="/farmers/verification" className="underline font-medium text-brand-green hover:text-brand-green-hover">
                            Identity Verification queue
                        </Link>.
                    </p>
                    <ul className="grid sm:grid-cols-2 gap-x-4 gap-y-1">
                        {REQUIREMENTS.map((r) => (
                            <li key={r.id} className="flex items-start gap-1.5">
                                <CheckCircle2 className="h-3.5 w-3.5 text-green-600 flex-shrink-0 mt-0.5" />
                                <span><strong className="text-slate-700">{r.label}</strong> — {r.description}</span>
                            </li>
                        ))}
                    </ul>
                    <p className="text-slate-500">
                        The {MIN_VERIFIED_AREA_HA} ha floor matters because smaller polygons are degenerate
                        (some are barely 4×4 m) and round to &ldquo;0.0 ha&rdquo; in the farmer profile display.
                    </p>
                </div>
            </details>

            {/* Summary cards — registry-wide totals for the qualifying set,
                never affected by the active filter. */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <SummaryCard
                    icon={<ShieldCheck className="h-5 w-5 text-green-600" />}
                    label="Verified farms"
                    value={loading ? '—' : summary.farmCount}
                    hint={loading ? undefined : `of ${farmers.reduce((n, f) => n + (f.farms?.length || 0), 0)} registered`}
                    accent="bg-green-50"
                />
                <SummaryCard
                    icon={<User className="h-5 w-5 text-blue-600" />}
                    label="Farmers covered"
                    value={loading ? '—' : summary.farmerCount}
                    accent="bg-blue-50"
                />
                <SummaryCard
                    icon={<Ruler className="h-5 w-5 text-brand-brown-light" />}
                    label="Total mapped area"
                    value={loading ? '—' : `${summary.totalAreaHa.toFixed(2)} ha`}
                    accent="bg-amber-50"
                />
                <SummaryCard
                    icon={<MapPinned className="h-5 w-5 text-emerald-600" />}
                    label="Counties"
                    value={loading ? '—' : summary.countyCount}
                    accent="bg-emerald-50"
                />
            </div>

            <div className="bg-white shadow-sm rounded-xl border border-gray-100 overflow-hidden">
                {/* Toolbar */}
                <div className="p-3.5 border-b border-gray-100 space-y-2.5">
                    <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 flex-wrap">
                        <div className="relative flex-1 min-w-[220px]">
                            <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                                <Search className="h-4 w-4 text-gray-500" />
                            </div>
                            <input
                                type="text"
                                className="block w-full pl-9 pr-9 py-2 border border-gray-200 rounded-lg leading-5 bg-gray-50/60 placeholder-gray-400 text-sm focus:outline-none focus:bg-white focus:ring-1 focus:ring-green-500 focus:border-green-500"
                                placeholder="Search by farmer, Farmer ID, farm name, or phone"
                                value={searchTerm}
                                onChange={(e) => setParam('q', e.target.value || null)}
                            />
                            {searchTerm && (
                                <button
                                    type="button"
                                    onClick={() => setParam('q', null)}
                                    aria-label="Clear search"
                                    className="absolute inset-y-0 right-0 pr-3 flex items-center text-gray-400 hover:text-gray-600"
                                >
                                    <X className="h-4 w-4" />
                                </button>
                            )}
                        </div>
                        <select
                            value={countyFilter}
                            onChange={(e) => setParam('county', e.target.value)}
                            className="border border-gray-200 bg-gray-50/60 rounded-lg py-2 px-2.5 text-sm text-gray-700 focus:outline-none focus:bg-white focus:ring-1 focus:ring-green-500 focus:border-green-500"
                            aria-label="Filter by county"
                        >
                            <option value="All">All Counties</option>
                            {COUNTY_NAMES.map((c) => (
                                <option key={c} value={c}>{c}</option>
                            ))}
                        </select>
                        <select
                            value={cropFilter}
                            onChange={(e) => setParam('crop', e.target.value)}
                            className="border border-gray-200 bg-gray-50/60 rounded-lg py-2 px-2.5 text-sm text-gray-700 focus:outline-none focus:bg-white focus:ring-1 focus:ring-green-500 focus:border-green-500"
                            aria-label="Filter by commodity"
                        >
                            <option value="All">All Commodities</option>
                            {crops.map((c) => (
                                <option key={c} value={c}>{c}</option>
                            ))}
                        </select>
                        {isFiltered && (
                            <button
                                onClick={clearAllFilters}
                                className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-800 underline px-1.5 whitespace-nowrap"
                            >
                                <X className="h-3.5 w-3.5" /> Clear filters
                            </button>
                        )}
                    </div>

                    {/* Commodity breakdown — quick filters, showing both the
                        count and the mapped area each commodity represents. */}
                    {!loading && summary.byCrop.length > 0 && (
                        <div className="flex flex-wrap items-center gap-2">
                            <span className="text-[11px] font-semibold text-gray-500 uppercase tracking-wide w-24 flex-shrink-0">Commodity</span>
                            <button
                                onClick={() => setParam('crop', null)}
                                className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors ${cropFilter === 'All' ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'}`}
                            >
                                All ({summary.farmCount})
                            </button>
                            {summary.byCrop.map((c) => (
                                <button
                                    key={c.crop}
                                    onClick={() => setParam('crop', c.crop)}
                                    className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors ${cropFilter === c.crop ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'}`}
                                    title={`${c.areaHa.toFixed(2)} ha mapped`}
                                >
                                    {c.crop} ({c.count})
                                </button>
                            ))}
                        </div>
                    )}
                </div>

                {/* Result count strip — leads with the DISTINCT FARMER count,
                    because that is the figure the dashboard card shows. One
                    farmer can hold several qualifying farms, so "N farms"
                    alone would look like it disagreed with the card. */}
                {!loading && !error && (
                    <div className="px-4 pt-3 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-gray-500">
                        <ListFilter className="h-3.5 w-3.5 text-gray-500" />
                        Showing <span className="font-semibold text-gray-700">{filteredFarmerCount}</span>
                        {isFiltered && <> of <span className="font-semibold text-gray-700">{summary.farmerCount}</span></>}
                        qualifying farmer{filteredFarmerCount !== 1 ? 's' : ''}
                        <span className="text-gray-400">
                            ({filtered.length} verified farm{filtered.length !== 1 ? 's' : ''})
                        </span>
                        {isFiltered && <span className="text-gray-400">— filtered</span>}
                    </div>
                )}

                {/* Carried dashboard filters, stated explicitly so it's
                    obvious why this list is narrower than the national set. */}
                {carriedFilterChips.length > 0 && (
                    <div className="px-4 pt-2 flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] font-semibold text-gray-500 uppercase tracking-wide">From dashboard</span>
                        {carriedFilterChips.map((chip) => (
                            <span key={chip.key} className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-700 border border-slate-200">
                                {chip.label}
                            </span>
                        ))}
                        <button
                            type="button"
                            onClick={clearAllFilters}
                            className="text-[11px] font-medium text-brand-green hover:text-brand-green-hover underline"
                        >
                            Clear
                        </button>
                        <span className="text-[11px] text-amber-700">
                            Identity verification filters are intentionally not applied here.
                        </span>
                    </div>
                )}

                {loading ? (
                    <div className="flex flex-col justify-center items-center py-16 gap-3">
                        <Loader2 className="animate-spin h-8 w-8 text-green-600" />
                        <p className="text-sm text-gray-500">Loading verified farms…</p>
                    </div>
                ) : error ? (
                    <div className="flex flex-col items-center justify-center py-16 gap-3 text-center px-6">
                        <div className="h-12 w-12 rounded-full bg-red-50 flex items-center justify-center">
                            <AlertTriangle className="h-6 w-6 text-red-500" />
                        </div>
                        <p className="text-sm font-medium text-gray-900">{error}</p>
                        <button
                            onClick={fetchFarmers}
                            className="inline-flex items-center px-4 py-2 border border-gray-300 text-sm font-medium rounded-md shadow-sm text-gray-700 bg-white hover:bg-gray-50"
                        >
                            <RefreshCw className="h-3.5 w-3.5 mr-1.5" /> Try Again
                        </button>
                    </div>
                ) : filtered.length === 0 ? (
                    <div className="py-16 text-center text-sm text-gray-500 flex flex-col items-center gap-2">
                        <ClipboardList className="h-8 w-8 text-gray-300" />
                        <p>
                            {allVerified.length === 0
                                ? 'No farm records meet all requirements yet.'
                                : 'No verified farms match these filters.'}
                        </p>
                        {isFiltered && (
                            <button onClick={clearAllFilters} className="text-xs font-medium text-brand-green hover:text-brand-green-hover underline">
                                Clear filters
                            </button>
                        )}
                    </div>
                ) : (
                    <>
                        {/* Desktop table */}
                        <div className="hidden lg:block overflow-x-auto">
                            <table className="min-w-full divide-y divide-gray-100">
                                <thead className="bg-gray-50/80">
                                    <tr>
                                        <th className="px-5 py-2.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Farm</th>
                                        <th className="px-5 py-2.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Farmer</th>
                                        <th className="px-5 py-2.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Location</th>
                                        <th className="px-5 py-2.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Commodity</th>
                                        <th className="px-5 py-2.5 text-right text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Declared</th>
                                        <th className="px-5 py-2.5 text-right text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Mapped</th>
                                        <th className="px-5 py-2.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Boundary</th>
                                        <th className="px-5 py-2.5 text-right text-[11px] font-semibold text-gray-500 uppercase tracking-wide">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className="bg-white divide-y divide-gray-100">
                                    {pageRows.map((row) => <DesktopRow key={row.farm.id} row={row} />)}
                                </tbody>
                            </table>
                        </div>

                        {/* Mobile cards */}
                        <div className="lg:hidden p-3 space-y-3">
                            {pageRows.map((row) => <MobileCard key={row.farm.id} row={row} />)}
                        </div>
                    </>
                )}

                {/* Pagination */}
                {!loading && !error && filtered.length > 0 && (
                    <div className="px-3.5 py-3 border-t border-gray-100 flex flex-col sm:flex-row items-center justify-between gap-3 text-sm">
                        <div className="flex items-center gap-2 text-gray-500">
                            <span>Rows per page:</span>
                            <select
                                value={pageSize}
                                onChange={(e) => { setParam('size', e.target.value, false); setParam('page', null); }}
                                className="rounded-md border border-gray-300 py-1 pl-2 pr-6 text-sm"
                            >
                                {PAGE_SIZE_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
                            </select>
                        </div>
                        <span className="text-gray-500">Showing {rangeStart}–{rangeEnd} of {filtered.length}</span>
                        <div className="flex items-center gap-2">
                            <button
                                disabled={currentPage <= 1}
                                onClick={() => setParam('page', String(currentPage - 1), false)}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-md border border-gray-300 text-gray-700 disabled:opacity-40 hover:bg-gray-50"
                            >
                                <ChevronLeft className="h-3.5 w-3.5" /> Previous
                            </button>
                            <span className="text-gray-500">Page {currentPage} of {totalPages}</span>
                            <button
                                disabled={currentPage >= totalPages}
                                onClick={() => setParam('page', String(currentPage + 1), false)}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-md border border-gray-300 text-gray-700 disabled:opacity-40 hover:bg-gray-50"
                            >
                                Next <ChevronRight className="h-3.5 w-3.5" />
                            </button>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
};

const DesktopRow: React.FC<{ row: VerifiedFarmRow }> = ({ row }) => {
    const { farm, farmer, areaHa } = row;
    const crop = (farm.cropType ?? '').trim();
    return (
        <tr className="hover:bg-green-50/30 transition-colors">
            <td className="px-5 py-3">
                <Link to={`/farms/${farm.id}`} className="text-sm font-medium text-gray-900 hover:text-green-600 hover:underline">
                    {farm.name}
                </Link>
                <div className="text-[11px] text-gray-400 font-mono truncate max-w-[180px]" title={farm.id}>
                    {farm.id.slice(0, 8)}…
                </div>
            </td>
            <td className="px-5 py-3">
                <Link to={`/farmers/${farmer.id}`} className="flex items-center gap-2.5 group">
                    <SafeImage
                        src={resolveFileUrl(farmer.profilePhoto)}
                        alt={farmerFullName(farmer)}
                        className="h-8 w-8 rounded-full object-cover border border-gray-200 flex-none"
                        fallback={<FallbackAvatar className="h-8 w-8" />}
                    />
                    <div className="min-w-0">
                        <div className="text-sm font-medium text-gray-900 group-hover:text-green-600 group-hover:underline truncate">
                            {farmerFullName(farmer)}
                        </div>
                        <div className="text-[11px] text-gray-500 font-mono">{formatFarmerId(farmer)}</div>
                    </div>
                </Link>
            </td>
            <td className="px-5 py-3 text-xs text-gray-600">
                <div className="flex items-center gap-1">
                    <MapPin className="h-3 w-3 text-gray-400 flex-shrink-0" />
                    <span className="truncate max-w-[160px]">{farmer.community || '—'}</span>
                </div>
                <div className="text-[11px] text-gray-500 truncate max-w-[170px]">
                    {[farmer.district, farmer.region].filter(Boolean).join(', ') || '—'}
                </div>
            </td>
            <td className="px-5 py-3 whitespace-nowrap">
                {crop ? (
                    <span className={`px-2 py-0.5 inline-flex items-center gap-1 text-[11px] leading-4 font-semibold rounded-full border ${cropClass(crop)}`}>
                        <Sprout className="h-3 w-3" /> {crop}
                    </span>
                ) : <span className="text-xs text-gray-400">—</span>}
            </td>
            <td className="px-5 py-3 text-right text-sm text-gray-700 whitespace-nowrap">
                {farm.totalAreaHa != null ? `${farm.totalAreaHa.toFixed(2)} ha` : '—'}
            </td>
            <td className="px-5 py-3 text-right text-sm font-semibold text-gray-900 whitespace-nowrap">
                {areaHa.toFixed(2)} ha
            </td>
            <td className="px-5 py-3 whitespace-nowrap">
                <span className="px-2 py-0.5 inline-flex items-center gap-1 text-[11px] leading-4 font-semibold rounded-full bg-green-100 text-green-800 border border-green-200">
                    <CheckCircle2 className="h-3 w-3" /> Valid
                </span>
            </td>
            <td className="px-5 py-3 text-right whitespace-nowrap">
                <Link
                    to={`/farms/${farm.id}`}
                    className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-semibold text-brand-green bg-green-50 hover:bg-green-100 transition-colors"
                >
                    View Farm <ArrowUpRight className="h-3 w-3" />
                </Link>
            </td>
        </tr>
    );
};

const MobileCard: React.FC<{ row: VerifiedFarmRow }> = ({ row }) => {
    const { farm, farmer, areaHa } = row;
    const crop = (farm.cropType ?? '').trim();
    return (
        <div className="rounded-xl border border-gray-100 bg-white p-3.5 space-y-3 shadow-sm">
            <div className="flex items-center gap-3">
                <SafeImage
                    src={resolveFileUrl(farmer.profilePhoto)}
                    alt={farmerFullName(farmer)}
                    className="h-10 w-10 rounded-full object-cover border-2 border-white shadow-sm flex-shrink-0"
                    fallback={<FallbackAvatar className="h-10 w-10" />}
                />
                <div className="min-w-0 flex-1">
                    <Link to={`/farmers/${farmer.id}`} className="text-sm font-semibold text-gray-900 truncate block hover:text-green-600 hover:underline">
                        {farmerFullName(farmer)}
                    </Link>
                    <div className="text-[11px] text-gray-500 truncate font-mono">{formatFarmerId(farmer)}</div>
                </div>
                {crop && (
                    <span className={`px-2 py-0.5 inline-flex items-center gap-1 text-[10px] font-semibold rounded-full border ${cropClass(crop)}`}>
                        <Sprout className="h-3 w-3" /> {crop}
                    </span>
                )}
            </div>
            <div className="border-t border-gray-100 pt-2.5">
                <Link to={`/farms/${farm.id}`} className="text-xs font-semibold text-gray-800 hover:text-green-600 hover:underline">
                    {farm.name}
                </Link>
                <div className="text-[11px] text-gray-500 flex items-center gap-1 mt-0.5">
                    <MapPin className="h-3 w-3 text-gray-400" />
                    {[farmer.community, farmer.district, farmer.region].filter(Boolean).join(', ') || '—'}
                </div>
            </div>
            <div className="grid grid-cols-3 gap-2 text-xs">
                <div>
                    <div className="text-gray-500 text-[10px] uppercase tracking-wide">Declared</div>
                    <div className="text-gray-800 font-medium">{farm.totalAreaHa != null ? `${farm.totalAreaHa.toFixed(2)} ha` : '—'}</div>
                </div>
                <div>
                    <div className="text-gray-500 text-[10px] uppercase tracking-wide">Mapped</div>
                    <div className="text-gray-900 font-semibold">{areaHa.toFixed(2)} ha</div>
                </div>
                <div>
                    <div className="text-gray-500 text-[10px] uppercase tracking-wide">Boundary</div>
                    <div className="text-green-700 font-semibold inline-flex items-center gap-1">
                        <CheckCircle2 className="h-3 w-3" /> Valid
                    </div>
                </div>
            </div>
            <div className="flex justify-end">
                <Link
                    to={`/farms/${farm.id}`}
                    className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-semibold text-brand-green bg-green-50 hover:bg-green-100 transition-colors"
                >
                    View Farm <ArrowUpRight className="h-3 w-3" />
                </Link>
            </div>
        </div>
    );
};

export default VerifiedFarmList;
