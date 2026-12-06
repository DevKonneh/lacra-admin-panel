#!/usr/bin/env python3
"""
LACRA farm-registration report: farms mapped by EACH ENUMERATOR, broken down by
COUNTY and by COMMODITY.

Default window: 30 Nov 2026 -> present.

This answers the specific question the institution asked:

    "the total number of farms mapped by each enumerator, per their county,
     and also the commodity type"

so the centre of the report is a single table whose rows are
(county, enumerator) and whose columns are the commodities, plus two
cross-check matrices so the same numbers can be read either way round.

Reuses the palette, styles, table helper and page chrome from
build_window_report.py so this report is visually identical to the existing
LACRA field-mapping reports.

READ-ONLY: every query is a SELECT.

Output goes to reports/, which .gitignore excludes because it can carry field
staff names. This report is aggregate-only (no farmer names, no phone numbers,
no coordinates), but it is written to the same excluded directory anyway.

Usage:
  python3 scripts/build_enumerator_detail_report.py
  python3 scripts/build_enumerator_detail_report.py --start 2026-11-30
  python3 scripts/build_enumerator_detail_report.py --start 2026-11-30 --end 2026-12-06
"""

import argparse
import os
import tempfile
from datetime import date, datetime, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (BaseDocTemplate, Frame, Image as RLImage,
                                PageBreak, PageTemplate, Paragraph, Spacer,
                                Table, TableStyle)

# Reuse the established house style.
from build_window_report import (AMBER, BOT, GREEN_BAND, GREEN_DK, GREEN_LT,
                                 GREY, GREY_LT, LINE, M, PAGE, PH, PW, RED,
                                 TOP, USABLE, esc, grid, kpi, n, pct, S)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(REPO_ROOT, "reports")
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
DEFAULT_START = date(2026, 11, 30)

CHART_PNG = os.path.join(tempfile.gettempdir(), "lacra_enum_detail_charts.png")
TREND_PNG = os.path.join(tempfile.gettempdir(), "lacra_enum_detail_trend.png")


def ha(x):
    return f"{float(x):,.2f}"


def chrome(canv, doc):
    """Page furniture, titled for THIS report."""
    canv.saveState()
    canv.setFillColor(GREEN_DK)
    canv.setFont("Helvetica-Bold", 8)
    canv.drawString(
        M, PH - 30,
        "LACRA  |  FARM REGISTRATION  |  ENUMERATOR x COUNTY x COMMODITY")
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 8)
    canv.drawRightString(PW - M, PH - 30,
                         f"Generated {datetime.now():%d %b %Y %H:%M} UTC")
    canv.setStrokeColor(LINE)
    canv.setLineWidth(0.7)
    canv.line(M, PH - 38, PW - M, PH - 38)
    canv.line(M, BOT - 8, PW - M, BOT - 8)
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 7.5)
    canv.drawString(M, BOT - 20,
                    "Liberia Agriculture Commodity Regulatory Authority")
    canv.drawRightString(PW - M, BOT - 20, f"Page {canv.getPageNumber()}")
    canv.restoreState()


# ── connection ───────────────────────────────────────────────────────────────
def load_env(path):
    cfg = {}
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def connect():
    import psycopg2
    cfg = load_env(ENV)
    return psycopg2.connect(
        host=cfg["DB_HOST"], port=cfg["DB_PORT"], dbname=cfg["DB_NAME"],
        user=cfg["DB_USER"], password=cfg["DB_PASSWORD"], sslmode="require",
    )


# ── data ─────────────────────────────────────────────────────────────────────
JOIN = 'FROM farm f JOIN farmer fa ON fa.id = f."farmerId"'

# County: prefer the county captured on the farmer record; if it is missing say
# so plainly instead of silently folding the farm into another county.
COUNTY = ('COALESCE(NULLIF(btrim(fa."countyOfOrigin"), \'\'), '
          '\'(county not recorded)\')')
CROP = 'COALESCE(NULLIF(btrim(f."cropType"), \'\'), \'(not recorded)\')'
ENUM = ('COALESCE(NULLIF(btrim(fa."enumeratorName"), \'\'), '
        '\'(unassigned)\')')


def gather(start, end_excl):
    conn = connect()
    cur = conn.cursor()
    where = 'f."createdAt" >= %s AND f."createdAt" < %s'
    p = (start, end_excl)

    def q(sql, args=None):
        cur.execute(sql, args if args is not None else p)
        return cur.fetchall()

    def one(sql, args=None):
        r = q(sql, args)
        return r[0][0]

    d = {"start": start, "end_excl": end_excl,
         "end_shown": end_excl - timedelta(days=1)}

    d["farms"] = one(f"SELECT COUNT(*) {JOIN} WHERE {where}")
    d["farmers"] = one(f"SELECT COUNT(DISTINCT fa.id) {JOIN} WHERE {where}")
    d["plots"] = one(
        f'SELECT COUNT(*) FROM plot pl JOIN farm f ON f.id = pl."farmId" '
        f"WHERE {where}")
    d["decl_ha"] = float(one(
        f'SELECT COALESCE(SUM(f."totalAreaHa"),0) {JOIN} WHERE {where}'))
    d["map_ha"] = float(one(
        f'SELECT COALESCE(SUM(f."calculatedAreaHa"),0) {JOIN} WHERE {where}'))

    # Enumerator summary (one row per person)
    d["enumerators"] = q(f"""
        SELECT {ENUM} AS e,
               COUNT(*) AS farms,
               COUNT(DISTINCT {COUNTY}) AS counties,
               COUNT(DISTINCT {CROP}) AS crops,
               COALESCE(SUM(f."calculatedAreaHa"), 0) AS mapped_ha,
               string_agg(DISTINCT {CROP}, ', ' ORDER BY {CROP}) AS crop_list,
               string_agg(DISTINCT {COUNTY}, ', ' ORDER BY {COUNTY}) AS county_list
        {JOIN} WHERE {where}
        GROUP BY 1 ORDER BY 2 DESC, 1""")

    # The two rotation matrices
    d["enum_county"] = q(f"""
        SELECT {ENUM} AS e, {COUNTY} AS k, COUNT(*) AS n
        {JOIN} WHERE {where} GROUP BY 1,2""")

    d["enum_crop"] = q(f"""
        SELECT {ENUM} AS e, {CROP} AS k, COUNT(*) AS n
        {JOIN} WHERE {where} GROUP BY 1,2""")

    d["county_crop"] = q(f"""
        SELECT {COUNTY} AS k, {CROP} AS c, COUNT(*) AS n
        {JOIN} WHERE {where} GROUP BY 1,2""")

    # The full three-way detail, which is the point of this report
    d["detail"] = q(f"""
        SELECT {COUNTY} AS county, {ENUM} AS enumerator, {CROP} AS crop,
               COUNT(*) AS n, COALESCE(SUM(f."calculatedAreaHa"), 0) AS ha
        {JOIN} WHERE {where} GROUP BY 1,2,3 ORDER BY 1,2,3""")

    d["county"] = q(f"""
        SELECT {COUNTY} AS k, COUNT(*) AS n,
               COUNT(DISTINCT fa."enumeratorName") AS staff,
               COALESCE(SUM(f."calculatedAreaHa"), 0) AS ha
        {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""")

    d["crop"] = q(f"""
        SELECT {CROP} AS k, COUNT(*) AS n,
               COALESCE(SUM(f."calculatedAreaHa"), 0) AS ha
        {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""")

    d["daily"] = q(f"""
        SELECT f."createdAt"::date AS dt, COUNT(*) AS n
        {JOIN} WHERE {where} GROUP BY 1 ORDER BY 1""")

    # Data quality
    d["blank_county"] = one(
        f"SELECT COUNT(*) {JOIN} WHERE {where} "
        f'AND COALESCE(btrim(fa."countyOfOrigin"), \'\') = \'\'')
    d["blank_crop"] = one(
        f"SELECT COUNT(*) {JOIN} WHERE {where} "
        f'AND COALESCE(btrim(f."cropType"), \'\') = \'\'')
    d["blank_enum"] = one(
        f"SELECT COUNT(*) {JOIN} WHERE {where} "
        f'AND COALESCE(btrim(fa."enumeratorName"), \'\') = \'\'')
    d["no_area"] = one(
        f'SELECT COUNT(*) {JOIN} WHERE {where} AND f."calculatedAreaHa" IS NULL')
    d["with_user"] = one(
        f'SELECT COUNT(*) {JOIN} WHERE {where} '
        f'AND fa."registeredByUserId" IS NOT NULL')

    # Consistency checks: the three routes into the same number must agree.
    d["sum_enumerators"] = sum(r[1] for r in d["enumerators"])
    d["sum_detail"] = sum(r[3] for r in d["detail"])
    d["sum_county"] = sum(r[1] for r in d["county"])
    d["sum_crop"] = sum(r[1] for r in d["crop"])

    cur.close()
    conn.close()
    return d


def matrices(d):
    """Turn the flat enum/county and enum/crop lists into ordered matrices."""
    enums = [r[0] for r in d["enumerators"]]
    counties = [r[0] for r in d["county"]]
    crops = [r[0] for r in d["crop"]]

    ec = {}
    for e, k, v in d["enum_county"]:
        ec[(e, k)] = v
    ek = {}
    for e, k, v in d["enum_crop"]:
        ek[(e, k)] = v

    return enums, counties, crops, ec, ek


# ── charts ───────────────────────────────────────────────────────────────────
def chart_split(d):
    """County and commodity bars side by side (house chart)."""
    fig, axes = plt.subplots(1, 2, figsize=(11.0, 2.15))
    for ax, (title, data, col) in zip(axes, [
        ("Farms by county", [(r[0], r[1]) for r in d["county"]], "#3b82f6"),
        ("Farms by commodity", [(r[0], r[1]) for r in d["crop"]], "#f59e0b"),
    ]):
        data = data[::-1]
        ax.barh([str(k)[:26] for k, _ in data], [v for _, v in data],
                color=col, height=0.62)
        ax.set_title(title, fontsize=9.5, fontweight="bold",
                     color="#14532d", loc="left", pad=5)
        ax.spines[["top", "right", "bottom"]].set_visible(False)
        ax.tick_params(axis="both", labelsize=8, length=0)
        ax.set_xticks([])
        vals = [v for _, v in data]
        for y, v in enumerate(vals):
            ax.text(v + max(vals) * 0.015, y, f"{v:,}", va="center",
                    fontsize=8, fontweight="bold", color="#374151")
        ax.set_xlim(0, max(vals) * 1.18 if vals else 1)
    fig.tight_layout(pad=1.2)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def chart_enumerators(d, top=18):
    """Top-N enumerators as bars, remainder folded into one bar."""
    rows = d["enumerators"]
    head, tail = rows[:top], rows[top:]
    data = [(r[0], r[1]) for r in head]
    if tail:
        data.append((f"Other ({len(tail)} enumerators)",
                     sum(r[1] for r in tail)))

    fig, ax = plt.subplots(figsize=(11.0, 3.6))
    rev = data[::-1]
    ax.barh([str(k)[:30] for k, _ in rev], [v for _, v in rev],
            color="#15803d", height=0.66)
    ax.set_title("Farms mapped per enumerator", fontsize=10,
                 fontweight="bold", color="#14532d", loc="left", pad=8)
    ax.spines[["top", "right", "bottom"]].set_visible(False)
    ax.tick_params(axis="both", labelsize=8.2, length=0)
    ax.set_xticks([])
    vals = [v for _, v in rev]
    for y, v in enumerate(vals):
        ax.text(v + max(vals) * 0.012, y, f"{v:,}", va="center",
                fontsize=8.2, fontweight="bold", color="#374151")
    ax.set_xlim(0, max(vals) * 1.13)
    fig.tight_layout(pad=1.0)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def chart_trend(d):
    days = d["daily"]
    if not days:
        return False
    labels = [r[0].strftime("%d %b") for r in days]
    vals = [r[1] for r in days]

    fig, ax = plt.subplots(figsize=(11.0, 2.1))
    ax.bar(labels, vals, color="#0ea5e9", width=0.55)
    ax.set_title("Farms mapped per day", fontsize=9.5, fontweight="bold",
                 color="#14532d", loc="left", pad=5)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="both", labelsize=8, length=0)
    ax.set_yticks([])
    for x, v in enumerate(vals):
        ax.text(x, v + max(vals) * 0.04, f"{v:,}", ha="center",
                fontsize=8.5, fontweight="bold", color="#374151")
    ax.set_ylim(0, max(vals) * 1.20 if vals else 1)
    fig.tight_layout(pad=1.0)
    fig.savefig(TREND_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return True


# ── PDF ──────────────────────────────────────────────────────────────────────
def build_pdf(d):
    dmy_ = lambda x: x.strftime("%d %b %Y")

    st_title = S("ti", fontName="Helvetica-Bold", fontSize=22, leading=26,
                 textColor=GREEN_DK)
    st_sub = S("su", fontSize=11.5, leading=15, textColor=GREY)
    st_h1 = S("h1", fontName="Helvetica-Bold", fontSize=13.5, leading=17,
              textColor=GREEN_DK)
    st_h2 = S("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=13,
              textColor=GREEN_DK)
    st_body = S("bd", fontSize=9.3, leading=13.5,
                textColor=colors.HexColor("#374151"))
    st_note = S("nt", fontSize=8.4, leading=11.5, textColor=GREY)
    st_th = S("th", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
              textColor=colors.white)
    st_th_r = S("thr", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
                textColor=colors.white, alignment=TA_RIGHT)
    st_th_c = S("thc", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
                textColor=colors.white, alignment=TA_CENTER)
    st_td = S("td", fontSize=7.4, leading=9.2)
    st_td_b = S("tdb", fontName="Helvetica-Bold", fontSize=7.4, leading=9.2)
    st_td_r = S("tdr", fontSize=7.4, leading=9.2, alignment=TA_RIGHT)
    st_td_c = S("tdc", fontSize=7.4, leading=9.2, alignment=TA_CENTER)
    st_td_br = S("tdbr", fontName="Helvetica-Bold", fontSize=7.4, leading=9.2,
                 alignment=TA_RIGHT)

    enums, counties, crops, ec, ek = matrices(d)
    total = d["farms"]
    staff = d["enumerators"]
    counts = [r[1] for r in staff]
    avg = sum(counts) / len(counts) if counts else 0
    real_counties = [c for c in counties if not c.startswith("(")]

    story = []

    # ── title ───────────────────────────────────────────────────────────────
    story.append(Paragraph("Farm Registration Report", st_title))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        f"Farms mapped per enumerator &nbsp;|&nbsp; by county &nbsp;|&nbsp; by "
        f"commodity &nbsp;&middot;&nbsp; {dmy_(d['start'])} to "
        f"{dmy_(d['end_shown'])}", st_sub))
    story.append(Spacer(1, 12))

    story.append(kpi([
        ("Farms mapped", n(total), ""),
        ("Enumerators active", n(len(staff)), ""),
        ("Counties covered", n(len(real_counties)), ""),
        ("Commodities", n(len(crops)), ""),
        ("Hectares mapped", ha(d["map_ha"]), " ha"),
    ]))
    story.append(Spacer(1, 14))

    # ── findings ────────────────────────────────────────────────────────────
    story.append(Paragraph("Summary", st_h1))
    story.append(Spacer(1, 5))

    findings = []
    findings.append(
        f"<b>{n(total)} farms were mapped by {n(len(staff))} enumerators</b> "
        f"between {dmy_(d['start'])} and {dmy_(d['end_shown'])} "
        f"({n(len(d['daily']))} reporting day(s)). That is {ha(d['map_ha'])} "
        f"hectares, an average of {avg:.1f} farms per enumerator; the median is "
        f"{sorted(counts)[len(counts) // 2] if counts else 0}.")

    top5 = staff[:5]
    findings.append(
        f"<b>Output is concentrated.</b> The top five enumerators ("
        f"{esc(', '.join(r[0] for r in top5))}) account for "
        f"{n(sum(r[1] for r in top5))} farms, "
        f"{pct(sum(r[1] for r in top5), total)} of the total. "
        f"{n(len([c for c in counts if c <= 2]))} enumerators recorded two or "
        f"fewer farms.")

    if d["crop"]:
        c0 = d["crop"][0]
        rest = ", ".join(f"{esc(r[0])} {pct(r[1], total)}"
                         for r in d["crop"][1:])
        findings.append(
            f"<b>{esc(c0[0])} dominates at {pct(c0[1], total)}</b> "
            f"({n(c0[1])} of {n(total)} farms)"
            + (f", followed by {rest}." if rest else "."))

    if d["county"]:
        k0 = d["county"][0]
        findings.append(
            f"<b>{esc(k0[0])} is the largest county</b> with {n(k0[1])} farms "
            f"({pct(k0[1], total)}) across {n(k0[2])} enumerators. "
            f"{n(len(real_counties))} counties are represented in the register.")

    multi = [r for r in staff if r[2] > 1]
    if multi:
        findings.append(
            f"<b>{n(len(multi))} enumerator(s) worked in more than one county</b> "
            f"({esc(', '.join(r[0] for r in multi[:6]))}"
            + ("…" if len(multi) > 6 else "") +
            "). Every other enumerator worked in a single county, so their "
            "county total is also the whole of their output.")

    for f in findings:
        story.append(Paragraph(f, st_body))
        story.append(Spacer(1, 5))

    story.append(Spacer(1, 4))
    chart_split(d)
    story.append(RLImage(CHART_PNG, width=USABLE, height=USABLE * 0.19))
    story.append(Spacer(1, 8))

    # ── 1. the master table ─────────────────────────────────────────────────
    story.append(PageBreak())
    story.append(Paragraph("1. Farms mapped by enumerator, within county", st_h1))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        "This is the main table. Each row is one enumerator working in one "
        "county, and the columns split that row's farms by commodity. Rows are "
        "grouped by county, so a county's tally is the sum of the rows beneath "
        "its name. A dash means the enumerator recorded no farm of that "
        "commodity in that county.", st_note))
    story.append(Spacer(1, 7))

    # county -> enumerator -> {crop: n}, and the area for that (county, person)
    # pair only. An enumerator who works in two counties appears once under each
    # with only their own county's area, so the area column still sums to the
    # register total instead of double-counting that person.
    bucket = {}
    pair_ha = {}
    for county, enum, crop, cnt, hval in d["detail"]:
        bucket.setdefault(county, {}).setdefault(enum, {})[crop] = cnt
        pair_ha[(county, enum)] = pair_ha.get((county, enum), 0.0) + float(hval)

    rows = [[Paragraph("County", st_th), Paragraph("Enumerator", st_th)]
            + [Paragraph(esc(c), st_th_c) for c in crops]
            + [Paragraph("Total", st_th_c), Paragraph("Area (ha)", st_th_r)]]

    for county in counties:
        people = bucket.get(county, {})
        # enumerators ordered by their own total, biggest first
        for enum in sorted(people, key=lambda e: (-sum(people[e].values()), e)):
            line = [Paragraph(esc(county), st_td), Paragraph(esc(enum), st_td)]
            for crop in crops:
                v = people[enum].get(crop, 0)
                line.append(Paragraph(n(v) if v else "&ndash;", st_td_c))
            tot = sum(people[enum].values())
            line.append(Paragraph(n(tot), st_td_br))
            line.append(Paragraph(ha(pair_ha.get((county, enum), 0)), st_td_r))
            rows.append(line)

        # county subtotal
        sub = [Paragraph(esc(county) + " subtotal", st_td_b),
               Paragraph(f"{len(people)} enumerator(s)", st_td_b)]
        for crop in crops:
            sub.append(Paragraph(
                n(sum(people[e].get(crop, 0) for e in people)), st_td_br))
        sub.append(Paragraph(n(sum(sum(people[e].values()) for e in people)),
                             st_td_br))
        sub.append(Paragraph("", st_td_r))
        rows.append(sub)

    grand = [Paragraph("ALL COUNTIES", st_td_b), Paragraph(
        f"{len(staff)} enumerators", st_td_b)]
    for crop in crops:
        grand.append(Paragraph(n(sum(r[1] for r in d["crop"] if r[0] == crop)),
                               st_td_br))
    grand.append(Paragraph(n(total), st_td_br))
    grand.append(Paragraph(ha(d["map_ha"]), st_td_br))
    rows.append(grand)

    widths = [104, 148] + [56] * len(crops) + [52, 62]
    story.append(grid(rows, widths,
                      aligns_right=(2 + len(crops) + 1,), aligns_center=(),
                      repeat=1, total_row=True))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        f"Row check: the body rows sum to {n(d['sum_detail'])} farms against a "
        f"register total of {n(total)} "
        f"({'+' if d['sum_detail'] == total else ''}"
        f"{d['sum_detail'] - total} difference). County subtotals and the grand "
        f"total are computed independently from the same window.", st_note))

    # ── 2. enumerator summary ───────────────────────────────────────────────
    story.append(PageBreak())
    story.append(Paragraph("2. One line per enumerator", st_h1))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        "The same farms read the other way: each enumerator's whole output, the "
        "county or counties they worked in, and the commodities they registered.",
        st_note))
    story.append(Spacer(1, 7))

    half = (len(staff) + 1) // 2
    left, right = staff[:half], staff[half:]

    def block(items, start_rank, width_cols):
        out = [[Paragraph("#", st_th_c),
                Paragraph("Enumerator", st_th),
                Paragraph("County / counties", st_th),
                Paragraph("Farms", st_th_r)]]
        for i, r in enumerate(items, start=start_rank):
            out.append([
                Paragraph(str(i), st_td_c),
                Paragraph(esc(r[0]), st_td),
                Paragraph(esc(r[6]), st_td),
                Paragraph(n(r[1]), st_td_r),
            ])
        widest = max(len(left), len(right))
        while len(out) < widest + 1:
            out.append([Paragraph("", st_td_c), Paragraph("", st_td),
                        Paragraph("", st_td), Paragraph("", st_td_r)])
        return bits(out, width_cols)

    def bits(out, w):
        t = Table(out, colWidths=w, repeatRows=1)
        cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), GREEN_DK),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 1.6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, GREEN_DK),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, LINE),
            ("ALIGN", (3, 0), (3, -1), "RIGHT"),
        ]
        for i in range(1, len(out)):
            if i % 2 == 0:
                cmds.append(("BACKGROUND", (0, i), (-1, i), GREY_LT))
        t.setStyle(TableStyle(cmds))
        return t

    cw = [22, 150, 96, 46]
    halves = Table([[block(left, 1, cw), block(right, half + 1, cw)]],
                   colWidths=[USABLE / 2, USABLE / 2])
    halves.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 14),
        ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(halves)
    story.append(Spacer(1, 10))
    story.append(grid([[Paragraph("TOTAL", st_td_b),
                        Paragraph(n(total), st_td_b),
                        Paragraph("100.0%", st_td_r)]],
                      [300, 60, 60], aligns_right=(1, 2),
                      compact=True, total_row=True))

    # ── 3. county x commodity ───────────────────────────────────────────────
    story.append(PageBreak())
    story.append(Paragraph("3. County by commodity", st_h1))
    story.append(Spacer(1, 6))

    cell = {}
    for k, c, v in d["county_crop"]:
        cell[(k, c)] = v
    rows = [[Paragraph("County", st_th)]
            + [Paragraph(esc(c), st_th_c) for c in crops]
            + [Paragraph("Total", st_th_c), Paragraph("Area (ha)", st_th_r),
               Paragraph("Enumerators", st_th_c)]]
    for county, cnt, staffn, haval in d["county"]:
        line = [Paragraph(esc(county), st_td)]
        for crop in crops:
            v = cell.get((county, crop), 0)
            line.append(Paragraph(n(v) if v else "&ndash;", st_td_c))
        line.append(Paragraph(n(cnt), st_td_br))
        line.append(Paragraph(ha(haval), st_td_r))
        line.append(Paragraph(n(staffn), st_td_c))
        rows.append(line)
    tot_row = [Paragraph("TOTAL", st_td_b)]
    for crop in crops:
        tot_row.append(Paragraph(n(sum(cell.get((k, crop), 0)
                                        for k in counties)), st_td_br))
    tot_row.append(Paragraph(n(total), st_td_br))
    tot_row.append(Paragraph(ha(d["map_ha"]), st_td_br))
    tot_row.append(Paragraph(n(len(staff)), st_td_c))
    rows.append(tot_row)
    story.append(grid(rows, [150] + [70] * len(crops) + [64, 76, 76],
                      aligns_right=(1 + len(crops),),
                      aligns_center=(), repeat=1, total_row=True))
    story.append(Spacer(1, 14))

    # ── 4. enumerator x commodity ───────────────────────────────────────────
    story.append(Paragraph("4. Enumerator by commodity", st_h1))
    story.append(Spacer(1, 6))

    rows = [[Paragraph("Enumerator", st_th)]
            + [Paragraph(esc(c), st_th_c) for c in crops]
            + [Paragraph("Total", st_th_c), Paragraph("Counties", st_th_c),
               Paragraph("Area (ha)", st_th_r)]]
    for r in staff:
        name, cnt, ncounty = r[0], r[1], r[2]
        line = [Paragraph(esc(name), st_td)]
        for crop in crops:
            v = ek.get((name, crop), 0)
            line.append(Paragraph(n(v) if v else "&ndash;", st_td_c))
        line.append(Paragraph(n(cnt), st_td_br))
        line.append(Paragraph(n(ncounty), st_td_c))
        line.append(Paragraph(ha(r[4]), st_td_r))
        rows.append(line)
    tot_row = [Paragraph("TOTAL", st_td_b)]
    for crop in crops:
        tot_row.append(Paragraph(
            n(sum(ek.get((r[0], crop), 0) for r in staff)), st_td_br))
    tot_row.append(Paragraph(n(total), st_td_br))
    tot_row.append(Paragraph("", st_td_c))
    tot_row.append(Paragraph(ha(d["map_ha"]), st_td_br))
    rows.append(tot_row)
    story.append(grid(rows, [200] + [62] * len(crops) + [58, 62, 74],
                      aligns_right=(1 + len(crops) + 2,),
                      aligns_center=(), repeat=1, total_row=True))

    # ── 5. daily + quality ──────────────────────────────────────────────────
    story.append(PageBreak())
    story.append(Paragraph("5. Daily activity", st_h1))
    story.append(Spacer(1, 5))
    if chart_trend(d):
        story.append(RLImage(TREND_PNG, width=USABLE, height=USABLE * 0.175))
        story.append(Spacer(1, 5))
        peak = max(d["daily"], key=lambda r: r[1])
        story.append(Paragraph(
            f"Peak day was {peak[0]:%d %b %Y} with {n(peak[1])} farms "
            f"({pct(peak[1], total)} of the window). "
            f"{n(len(d['daily']))} day(s) had registrations.", st_note))
    else:
        story.append(Paragraph("No registrations in this window.", st_note))

    story.append(Spacer(1, 16))
    story.append(Paragraph("6. How these numbers were produced", st_h1))
    story.append(Spacer(1, 5))

    method = [
        "<b>Source.</b> The CMIS register (<i>farm</i> joined to <i>farmer</i>), "
        "filtered on the farm record's creation timestamp, not on a sync time. "
        "A farm is counted on the day it was captured in the field.",
        "<b>Attribution.</b> Enumerator is the name stored on the farmer record "
        "at registration, not the login account. It shows who did the field "
        "work, which is the question asked; it is not an audit of which account "
        "was used.",
        "<b>County.</b> Taken from the farmer's county of origin. Where that "
        "field is empty the farm is listed under \"(county not recorded)\" "
        "rather than being folded into a real county, so no county total is "
        "inflated.",
        "<b>Commodity.</b> The crop type on the farm record. One farm carries "
        "one commodity, so commodity columns add up to the row total.",
        "<b>Area.</b> The GPS-calculated area of the mapped boundary, summed. "
        "Declared area is also captured but is not used here.",
        "<b>Read-only.</b> This report only issues SELECT statements. It changes "
        "no record.",
    ]
    for m in method:
        story.append(Paragraph(m, st_body))
        story.append(Spacer(1, 4))

    story.append(Spacer(1, 8))
    story.append(Paragraph("7. Data quality", st_h2))
    story.append(Spacer(1, 4))
    dq = [
        ("Farms with no commodity recorded", d["blank_crop"]),
        ("Farms with no mapped area", d["no_area"]),
        ("Farmers with no county recorded", d["blank_county"]),
        ("Farms with no enumerator name", d["blank_enum"]),
        ("Farms not linked to a user account", total - d["with_user"]),
    ]
    rows = [[Paragraph("Check", st_th), Paragraph("Count", st_th_r),
             Paragraph("Share", st_th_r), Paragraph("Status", st_th_c)]]
    for label, cnt in dq:
        rows.append([Paragraph(label, st_td), Paragraph(n(cnt), st_td_r),
                     Paragraph(pct(cnt, total), st_td_r),
                     Paragraph("Clean" if cnt == 0 else "Review", st_td_c)])
    story.append(grid(rows, [300, 70, 70, 80], aligns_right=(1, 2),
                      aligns_center=(3,)))
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "\"Not linked to a user account\" is expected in this window: farms "
        "arriving through the offline queue and through supervisor-assisted "
        "registration do not carry a login ID. It does not affect the "
        "enumerator figures, which come from the name captured at registration.",
        st_note))

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(
        OUT_DIR, f"LACRA_Farms_by_Enumerator_County_Commodity_"
                 f"{d['start']:%d%b%Y}-{d['end_shown']:%d%b%Y}.pdf")
    doc = BaseDocTemplate(
        out, pagesize=PAGE, leftMargin=M, rightMargin=M,
        topMargin=TOP, bottomMargin=BOT,
        title=f"LACRA Farms by Enumerator, County and Commodity "
              f"{d['start']:%Y-%m-%d} to {d['end_shown']:%Y-%m-%d}",
        author="LACRA",
        subject="Farms mapped per enumerator, by county and by commodity",
    )
    frame = Frame(M, BOT, USABLE, PH - TOP - BOT, id="main",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=chrome)])
    doc.build(story)
    return out


# ── XLSX ─────────────────────────────────────────────────────────────────────
HDR_FILL = PatternFill("solid", fgColor="14532D")
SUB_FILL = PatternFill("solid", fgColor="DCFCE7")
BAND_FILL = PatternFill("solid", fgColor="F9FAFB")
BOLD = Font(bold=True, size=10)
HDR_FONT = Font(bold=True, size=9, color="FFFFFF")
THIN = Side(style="thin", color="E5E7EB")


def _sheet(ws, title_rows, header, body, widths, num_cols=(), total_row=None,
           subtotal_rows=()):
    """Write a simple styled sheet: title lines, frozen header, banded body."""
    r = 1
    for text, size, bold in title_rows:
        c = ws.cell(row=r, column=1, value=text)
        c.font = Font(bold=bold, size=size, color="14532D" if bold else "6B7280")
        r += 1
    r += 1
    head_at = r
    for i, h in enumerate(header, start=1):
        c = ws.cell(row=head_at, column=i, value=h)
        c.fill = HDR_FILL
        c.font = HDR_FONT
        c.alignment = Alignment(horizontal="left", vertical="center",
                                wrap_text=True)
    for j, row in enumerate(body):
        r = head_at + 1 + j
        for i, val in enumerate(row, start=1):
            c = ws.cell(row=r, column=i, value=val)
            c.border = Border(bottom=THIN)
            if i in num_cols:
                c.alignment = Alignment(horizontal="right")
            if j % 2 == 1:
                c.fill = BAND_FILL
    if total_row:
        r = head_at + 1 + len(body)
        for i, val in enumerate(total_row, start=1):
            c = ws.cell(row=r, column=i, value=val)
            c.font = BOLD
            c.fill = SUB_FILL
            if i in num_cols:
                c.alignment = Alignment(horizontal="right")
    for row_idx in subtotal_rows:
        pass
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=head_at + 1, column=1)
    return head_at


def build_xlsx(d):
    enums, counties, crops, ec, ek = matrices(d)
    total = d["farms"]
    staff = d["enumerators"]

    wb = Workbook()

    # ── Sheet 1: Enumerator x County x Commodity (the master) ───────────────
    ws = wb.active
    ws.title = "Enumerator by County"
    head = (["County", "Enumerator"] + list(crops) + ["Total farms",
                                                      "Area mapped (ha)"])
    body = []
    sub_rows = []
    bucket = {}
    for county, enum, crop, cnt, _ha in d["detail"]:
        bucket.setdefault(county, {}).setdefault(enum, {})[crop] = cnt
    enum_ha = {r[0]: float(r[4]) for r in staff}

    for county in counties:
        people = bucket.get(county, {})
        for enum in sorted(people, key=lambda e: (-sum(people[e].values()), e)):
            body.append([county, enum]
                        + [people[enum].get(c, 0) for c in crops]
                        + [sum(people[enum].values()), enum_ha.get(enum, 0)])
        sub_rows.append(len(body))
        body.append([f"{county} SUBTOTAL", f"{len(people)} enumerator(s)"]
                    + [sum(people[e].get(c, 0) for e in people) for c in crops]
                    + [sum(sum(people[e].values()) for e in people), None])

    grand = (["ALL COUNTIES", f"{len(staff)} enumerators"]
             + [sum(r[1] for r in d["crop"] if r[0] == c) for c in crops]
             + [total, d["map_ha"]])
    head_at = _sheet(
        ws,
        [("LACRA — Farms mapped by enumerator, within county and by commodity", 14, True),
         (f"{d['start']:%d %b %Y} to {d['end_shown']:%d %b %Y}   ·   "
          f"{total:,} farms   ·   {len(staff)} enumerators   ·   "
          f"{d['map_ha']:,.2f} ha", 10, False)],
        head, body, [20, 26] + [13] * len(crops) + [13, 16],
        num_cols=tuple(range(3, len(head) + 1)), total_row=grand)
    for i in sub_rows:
        for col in range(1, len(head) + 1):
            c = ws.cell(row=head_at + 1 + i, column=col)
            c.font = BOLD
            c.fill = SUB_FILL

    # ── Sheet 2: one row per enumerator ─────────────────────────────────────
    ws2 = wb.create_sheet("By Enumerator")
    head = (["#", "Enumerator"] + list(crops)
            + ["Total farms", "Counties worked", "Area mapped (ha)"])
    body = []
    for i, r in enumerate(staff, start=1):
        body.append([i, r[0]]
                    + [ek.get((r[0], c), 0) for c in crops]
                    + [r[1], r[2], float(r[4])])
    grand = (["", "TOTAL"]
             + [sum(ek.get((r[0], c), 0) for r in staff) for c in crops]
             + [total, len(counties), d["map_ha"]])
    _sheet(ws2,
           [("Farms mapped by each enumerator", 14, True),
            (f"{d['start']:%d %b %Y} to {d['end_shown']:%d %b %Y}", 10, False)],
           head, body, [5, 30] + [13] * len(crops) + [13, 15, 16],
           num_cols=tuple(range(3, len(head) + 1)), total_row=grand)

    # ── Sheet 3: county view ────────────────────────────────────────────────
    ws3 = wb.create_sheet("By County")
    cell = {}
    for k, c, v in d["county_crop"]:
        cell[(k, c)] = v
    head = (["County"] + list(crops)
            + ["Total farms", "Enumerators", "Area mapped (ha)"])
    body = [[county] + [cell.get((county, c), 0) for c in crops]
            + [cnt, staffn, float(hav)]
            for county, cnt, staffn, hav in d["county"]]
    grand = (["TOTAL"]
             + [sum(cell.get((k, c), 0) for k in counties) for c in crops]
             + [total, len(staff), d["map_ha"]])
    _sheet(ws3,
           [("Farms by county and commodity", 14, True),
            (f"{d['start']:%d %b %Y} to {d['end_shown']:%d %b %Y}", 10, False)],
           head, body, [26] + [13] * len(crops) + [13, 14, 16],
           num_cols=tuple(range(2, len(head) + 1)), total_row=grand)

    # ── Sheet 4: raw detail (pivot-friendly) ────────────────────────────────
    ws4 = wb.create_sheet("Detail")
    head = ["County", "Enumerator", "Commodity", "Farms",
            "Area mapped (ha)"]
    body = [[c, e, k, n_, float(ha_)] for c, e, k, n_, ha_ in d["detail"]]
    _sheet(ws4,
           [("Every county / enumerator / commodity combination present", 14, True),
            ("One row per combination. Blank combinations are omitted, not zero-filled, "
             "so this sheet can be pivoted directly.", 10, False)],
           head, body, [26, 30, 14, 10, 16], num_cols=(4, 5),
           total_row=["TOTAL", "", "", d["sum_detail"], d["map_ha"]])

    # ── Sheet 5: daily ──────────────────────────────────────────────────────
    ws5 = wb.create_sheet("Daily")
    body = [[dt.isoformat(), cnt] for dt, cnt in d["daily"]]
    _sheet(ws5,
           [("Farms mapped per day", 14, True)],
           ["Date", "Farms"], body, [14, 10], num_cols=(2,),
           total_row=["TOTAL", total])

    # ── Sheet 6: notes ──────────────────────────────────────────────────────
    ws6 = wb.create_sheet("Notes")
    notes = [
        ("LACRA — Farm registration report: enumerator, county, commodity", True),
        ("", False),
        (f"Window: {d['start']:%d %b %Y} to {d['end_shown']:%d %b %Y} "
         f"(farm createdAt, half-open on the end date)", False),
        ("", False),
        ("Source", True),
        ("CMIS register: farm joined to farmer. Filtered on farm.createdAt, the "
         "field capture timestamp, not a sync timestamp.", False),
        ("", False),
        ("Enumerator attribution", True),
        ("The enumerator name stored on the farmer record at registration, not "
         "the login account. It shows who did the field work; it is not an audit "
         "of which account was used.", False),
        ("", False),
        ("County", True),
        ("The farmer's county of origin. Empty values are labelled "
         "\"(county not recorded)\" and are never folded into a real county.", False),
        ("", False),
        ("Commodity", True),
        ("The crop type on the farm record. One farm carries one commodity, so "
         "the commodity columns add up to the row total.", False),
        ("", False),
        ("Area", True),
        ("GPS-calculated area of the mapped boundary, in hectares, summed. "
         "Declared area is captured but is not used here.", False),
        ("", False),
        ("Reconciliation", True),
        (f"Register total {total:,}. Sum of enumerator rows "
         f"{d['sum_enumerators']:,}. Sum of county rows {d['sum_county']:,}. "
         f"Sum of commodity rows {d['sum_crop']:,}. All four must agree; if they "
         f"do not, the register has a farm without a farmer record.", False),
        ("", False),
        ("Data quality", True),
        (f"Farms with no commodity recorded: {d['blank_crop']}", False),
        (f"Farms with no mapped area: {d['no_area']}", False),
        (f"Farmers with no county recorded: {d['blank_county']}", False),
        (f"Farms with no enumerator name: {d['blank_enum']}", False),
        (f"Farms not linked to a user account: {total - d['with_user']}", False),
        ("", False),
        ("Read-only. This workbook is generated from SELECT queries only.", True),
    ]
    for i, (text, bold) in enumerate(notes, start=1):
        c = ws6.cell(row=i, column=1, value=text)
        c.font = Font(bold=bold, size=12 if bold and i == 1 else 10,
                      color="14532D" if bold else "374151")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws6.column_dimensions["A"].width = 110

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(
        OUT_DIR, f"LACRA_Farms_by_Enumerator_County_Commodity_"
                 f"{d['start']:%d%b%Y}-{d['end_shown']:%d%b%Y}.xlsx")
    wb.save(out)
    return out


# ── entry point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=DEFAULT_START.isoformat())
    ap.add_argument("--end", default=None,
                    help="inclusive end date (default: today)")
    ap.add_argument("--no-xlsx", action="store_true")
    a = ap.parse_args()

    s = datetime.strptime(a.start, "%Y-%m-%d").date()
    e_incl = datetime.strptime(a.end, "%Y-%m-%d").date() if a.end else date.today()
    e_excl = e_incl + timedelta(days=1)

    data = gather(s, e_excl)

    # Fail loudly rather than shipping a report with numbers that do not add up.
    checks = {
        "enumerator rows": data["sum_enumerators"],
        "county rows": data["sum_county"],
        "commodity rows": data["sum_crop"],
        "detail rows": data["sum_detail"],
    }
    for label, v in checks.items():
        if v != data["farms"]:
            raise SystemExit(
                f"RECONCILIATION FAILED: {label} sum to {v:,} but the register "
                f"total is {data['farms']:,}.")

    pdf = build_pdf(data)
    print(f"WROTE {pdf} ({os.path.getsize(pdf) / 1024:.1f} KB)")
    if not a.no_xlsx:
        xls = build_xlsx(data)
        print(f"WROTE {xls} ({os.path.getsize(xls) / 1024:.1f} KB)")

    print(f"window={data['start']}..{data['end_shown']}")
    print(f"farms={data['farms']} enumerators={len(data['enumerators'])} "
          f"counties={len(data['county'])} commodities={len(data['crop'])}")
    print(f"area_mapped_ha={data['map_ha']:.2f}")
    print(f"all cross-checks agree: {all(v == data['farms'] for v in checks.values())}")
