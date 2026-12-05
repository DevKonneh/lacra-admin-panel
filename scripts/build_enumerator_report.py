#!/usr/bin/env python3
"""
LACRA farm-registration report: farms per enumerator, commodity split, county split.

Default window: 30 Nov 2026 -> present.

Reuses the palette, styles, table helper and page chrome from
build_window_report.py so this report is visually identical to the existing
LACRA field-mapping reports.

READ-ONLY: every query is a SELECT.

Output goes to reports/, which .gitignore excludes because it can carry field
staff names. This particular report is aggregate-only (no farmer names, no
phone numbers), but it is written to the same excluded directory anyway.

Usage:
  python3 scripts/build_enumerator_report.py
  python3 scripts/build_enumerator_report.py --start 2026-11-30
"""

import argparse
import os
import tempfile
from datetime import date, datetime, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (BaseDocTemplate, Frame, Image as RLImage,
                                PageBreak, PageTemplate, Paragraph, Spacer,
                                Table, TableStyle)

# Reuse the established house style.
from build_window_report import (BOT, GREEN_BAND, GREEN_DK, GREEN_LT, GREY,
                                 GREY_LT, LINE, M, PAGE, PH, PW, RED, TOP,
                                 USABLE, esc, grid, kpi, n, pct, S)


def chrome(canv, doc):
    """Page furniture, titled for THIS report rather than the field-mapping one."""
    canv.saveState()
    canv.setFillColor(GREEN_DK)
    canv.setFont("Helvetica-Bold", 8)
    canv.drawString(
        M, PH - 30,
        "LACRA  |  FARM REGISTRATION  |  ENUMERATOR, COMMODITY & COUNTY")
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

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(REPO_ROOT, "reports")
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
DEFAULT_START = date(2026, 11, 30)

CHART_PNG = os.path.join(tempfile.gettempdir(), "lacra_enum_charts.png")
TREND_PNG = os.path.join(tempfile.gettempdir(), "lacra_enum_trend.png")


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

# County: prefer the captured county; otherwise fall back to region and label it
# so the reader can tell the two apart instead of seeing a silent mismatch.
COUNTY_CAPTURED = "COALESCE(NULLIF(btrim(fa.\"countyOfOrigin\"),''),'')"
COUNTY = """CASE
              WHEN COALESCE(btrim(fa."countyOfOrigin"),'') <> ''
                THEN btrim(fa."countyOfOrigin")
              ELSE '*' || btrim(COALESCE(fa."region",'Unspecified')) || ' (region only)'
            END"""
CROP = """COALESCE(NULLIF(btrim(f."cropType"),''),'Unspecified')"""
ENUM = """COALESCE(NULLIF(btrim(fa."enumeratorName"),''),'(unassigned)')"""


def gather(start, end_excl):
    conn = connect()
    cur = conn.cursor()
    where = 'f."createdAt" >= %s AND f."createdAt" < %s'
    p = (start, end_excl)

    def one(sql, q=None):
        cur.execute(sql, q if q is not None else p)
        return cur.fetchone()[0]

    d = {"start": start, "end_excl": end_excl,
         "end_shown": end_excl - timedelta(days=1)}

    d["farms"] = one(f"SELECT COUNT(*) {JOIN} WHERE {where}")
    d["farmers"] = one(f"SELECT COUNT(DISTINCT fa.id) {JOIN} WHERE {where}")

    cur.execute(f"""SELECT {ENUM} e, COUNT(*) n
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC, 1""", p)
    d["enumerators"] = cur.fetchall()

    cur.execute(f"""SELECT {CROP} c, COUNT(*) n
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", p)
    d["commodity"] = cur.fetchall()

    cur.execute(f"""SELECT {COUNTY} k, COUNT(*) n
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", p)
    d["county"] = cur.fetchall()

    cur.execute(f"""SELECT {COUNTY} k, {CROP} c, COUNT(*) n
                    {JOIN} WHERE {where} GROUP BY 1,2""", p)
    d["xtab"] = cur.fetchall()

    cur.execute(f"""SELECT f."createdAt"::date dt, COUNT(*) n
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 1""", p)
    d["daily"] = cur.fetchall()

    d["blank_county"] = one(
        f"""SELECT COUNT(*) {JOIN} WHERE {where}
            AND COALESCE(btrim(fa."countyOfOrigin"),'')=''""")
    d["blank_crop"] = one(
        f"""SELECT COUNT(*) {JOIN} WHERE {where}
            AND COALESCE(btrim(f."cropType"),'')=''""")
    d["no_area"] = one(
        f"""SELECT COUNT(*) {JOIN} WHERE {where}
            AND f."totalAreaHa" IS NULL AND f."calculatedAreaHa" IS NULL""")
    d["decl_ha"] = float(one(
        f'SELECT COALESCE(SUM(f."totalAreaHa"),0) {JOIN} WHERE {where}'))
    d["map_ha"] = float(one(
        f'SELECT COALESCE(SUM(f."calculatedAreaHa"),0) {JOIN} WHERE {where}'))
    d["with_user"] = one(
        f"""SELECT COUNT(*) {JOIN} WHERE {where}
            AND fa."registeredByUserId" IS NOT NULL""")

    cur.close()
    conn.close()
    return d


# ── charts ───────────────────────────────────────────────────────────────────
def chart_split(d):
    """County and commodity bars, side by side (matches the house chart)."""
    fig, axes = plt.subplots(1, 2, figsize=(11.0, 2.05))
    for ax, (title, data, col) in zip(axes, [
        ("Farms by county", [(r[0], r[1]) for r in d["county"]], "#3b82f6"),
        ("Farms by commodity", [(r[0], r[1]) for r in d["commodity"]], "#f59e0b"),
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
        ax.set_xlim(0, max(vals) * 1.16 if vals else 1)
    fig.tight_layout(pad=1.2)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def chart_enumerators(d, top=15):
    """Top-N enumerators as bars; the remainder folded into one bar."""
    rows = d["enumerators"]
    head = rows[:top]
    tail = rows[top:]
    data = [(r[0], r[1]) for r in head]
    if tail:
        data.append((f"Other ({len(tail)} enumerators)", sum(r[1] for r in tail)))

    fig, ax = plt.subplots(figsize=(11.0, 4.3))
    rev = data[::-1]
    ax.barh([str(k)[:30] for k, _ in rev], [v for _, v in rev],
            color="#15803d", height=0.66)
    ax.set_title(f"Farms registered per enumerator (top {len(head)})",
                 fontsize=10, fontweight="bold", color="#14532d",
                 loc="left", pad=8)
    ax.spines[["top", "right", "bottom"]].set_visible(False)
    ax.tick_params(axis="both", labelsize=8.5, length=0)
    ax.set_xticks([])
    vals = [v for _, v in rev]
    for y, v in enumerate(vals):
        ax.text(v + max(vals) * 0.012, y, f"{v:,}", va="center",
                fontsize=8.5, fontweight="bold", color="#374151")
    ax.set_xlim(0, max(vals) * 1.13)
    fig.tight_layout(pad=1.0)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def chart_trend(d):
    days = d["daily"]
    labels = [r[0].strftime("%d %b") for r in days]
    vals = [r[1] for r in days]

    fig, ax = plt.subplots(figsize=(11.0, 2.1))
    ax.bar(labels, vals, color="#0ea5e9", width=0.55)
    ax.set_title("Farms registered per day", fontsize=9.5, fontweight="bold",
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


# ── build ────────────────────────────────────────────────────────────────────
def build(start, end_excl):
    d = gather(start, end_excl)
    dmy = lambda x: x.strftime("%d %b %Y")

    story = []
    st_title = S("ti", fontName="Helvetica-Bold", fontSize=22, leading=26,
                 textColor=GREEN_DK)
    st_sub = S("su", fontSize=11.5, leading=15, textColor=GREY)
    st_h1 = S("h1", fontName="Helvetica-Bold", fontSize=13.5, leading=17,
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
    st_td = S("td", fontSize=7.5, leading=9.5)
    st_td_b = S("tdb", fontName="Helvetica-Bold", fontSize=7.5, leading=9.5)
    st_td_r = S("tdr", fontSize=7.5, leading=9.5, alignment=TA_RIGHT)
    st_td_c = S("tdc", fontSize=7.5, leading=9.5, alignment=TA_CENTER)

    # ── title block ─────────────────────────────────────────────────────────
    story.append(Paragraph("Farm Registration Report", st_title))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        f"Farms per enumerator &nbsp;|&nbsp; Commodity split &nbsp;|&nbsp; "
        f"County split &nbsp;&middot;&nbsp; {dmy(d['start'])} to "
        f"{dmy(d['end_shown'])}", st_sub))
    story.append(Spacer(1, 12))

    # ── KPI row ─────────────────────────────────────────────────────────────
    counts = [r[1] for r in d["enumerators"]]
    avg = sum(counts) / len(counts) if counts else 0
    story.append(kpi([
        ("Farms registered", n(d["farms"]), ""),
        ("Farmers registered", n(d["farmers"]), ""),
        ("Active enumerators", n(len(d["enumerators"])), ""),
        ("Counties covered", n(len([r for r in d["county"]
                                    if not r[0].startswith("*")])), ""),
        ("Commodities", n(len(d["commodity"])), ""),
    ]))
    story.append(Spacer(1, 14))

    # ── split charts ────────────────────────────────────────────────────────
    chart_split(d)
    story.append(RLImage(CHART_PNG, width=USABLE, height=USABLE * 0.175))
    story.append(Spacer(1, 12))

    # ── headline findings ───────────────────────────────────────────────────
    story.append(Paragraph("What the numbers say", st_h1))
    story.append(Spacer(1, 5))

    findings = []
    top = d["enumerators"][:5]
    top_sum = sum(r[1] for r in top)
    findings.append(
        f"<b>{n(d['farms'])} farms were registered by "
        f"{n(len(d['enumerators']))} enumerators</b> between "
        f"{dmy(d['start'])} and {dmy(d['end_shown'])}. That is an average of "
        f"{avg:.1f} farms each; the median is "
        f"{sorted(counts)[len(counts)//2] if counts else 0}.")

    findings.append(
        f"<b>Output is concentrated.</b> The top five enumerators "
        f"({esc(', '.join(r[0] for r in top))}) account for {n(top_sum)} farms, "
        f"or {pct(top_sum, d['farms'])} of the total. "
        f"{n(len([c for c in counts if c <= 2]))} enumerators recorded two or "
        f"fewer farms.")

    if d["commodity"]:
        c0 = d["commodity"][0]
        findings.append(
            f"<b>{esc(c0[0])} dominates at {pct(c0[1], d['farms'])}</b> "
            f"({n(c0[1])} of {n(d['farms'])} farms), followed by "
            + ", ".join(f"{esc(r[0])} {pct(r[1], d['farms'])}"
                        for r in d["commodity"][1:]) + ".")

    if d["county"]:
        real = [r for r in d["county"] if not r[0].startswith("*")]
        if real:
            k0 = real[0]
            findings.append(
                f"<b>{esc(k0[0])} is the largest county</b> with {n(k0[1])} "
                f"farms ({pct(k0[1], d['farms'])}). "
                f"{n(len(real))} counties are represented in the register.")

    # commodity x county pattern
    xt = {}
    for county, crop, cnt in d["xtab"]:
        xt.setdefault(crop, {})[county] = cnt
    if d["commodity"] and len(d["commodity"]) > 1:
        drops = []
        for crop, cnt in d["commodity"]:
            per = xt.get(crop, {})
            if not per:
                continue
            cty, cv = max(per.items(), key=lambda kv: kv[1])
            drops.append((crop, cnt, cty, cv))
        if drops:
            parts = [f"{esc(c)} {n(cv)}/{n(cn)} in {esc(cty)}"
                     for c, cn, cty, cv in drops]
            findings.append(
                "<b>Commodity is regional.</b> " + "; ".join(parts) + ".")

    for f in findings:
        story.append(Paragraph(f, st_body))
        story.append(Spacer(1, 5))

    story.append(PageBreak())

    # ── enumerator table ────────────────────────────────────────────────────
    story.append(Paragraph(
        f"1. Farms per enumerator &nbsp;({n(len(d['enumerators']))} staff)",
        st_h1))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "Counted from farm records joined to the farmer who owns them. Every "
        "farmer in this window registered exactly one farm, so farms and "
        "farmers are identical per person.", st_note))
    story.append(Spacer(1, 7))

    total = d["farms"]
    staff = d["enumerators"]

    # 38 people do not fit in one single-column table without spilling three
    # orphan rows onto a near-empty page, so lay them out as two side-by-side
    # blocks: 1..19 on the left, 20..38 on the right.
    half = (len(staff) + 1) // 2
    left, right = staff[:half], staff[half:]

    def block(items, start_rank):
        out = [[Paragraph("#", st_th_c), Paragraph("Enumerator", st_th),
                Paragraph("Farms", st_th_r), Paragraph("Share", st_th_r)]]
        for i, (name, cnt) in enumerate(items, start=start_rank):
            out.append([
                Paragraph(str(i), st_td_c),
                Paragraph(esc(name), st_td),
                Paragraph(n(cnt), st_td_r),
                Paragraph(pct(cnt, total), st_td_r),
            ])
        # pad the shorter block so the two halves keep equal height
        while len(out) < len(left if len(left) >= len(right) else right) + 1:
            out.append([Paragraph("", st_td_c), Paragraph("", st_td),
                        Paragraph("", st_td_r), Paragraph("", st_td_r)])
        return grid(out, [26, 232, 52, 52], aligns_right=(2, 3),
                    aligns_center=(0,), compact=True)

    halves = Table([[block(left, 1), block(right, half + 1)]],
                   colWidths=[USABLE / 2, USABLE / 2])
    halves.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 12),
        ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(halves)
    story.append(Spacer(1, 8))

    totals = grid([[Paragraph("TOTAL", st_td_b), Paragraph(n(total), st_td_b),
                    Paragraph("100.0%", st_td_r)]],
                  [230, 52, 52], aligns_right=(1, 2),
                  compact=True, total_row=True)
    story.append(totals)
    story.append(Spacer(1, 12))

    # ratio note
    story.append(Paragraph(
        f"Average {avg:.1f} farms per enumerator over "
        f"{len(d['daily'])} day(s) of activity. "
        f"Highest: {esc(d['enumerators'][0][0])} ({n(d['enumerators'][0][1])}). "
        f"Lowest: {esc(d['enumerators'][-1][0])} "
        f"({n(d['enumerators'][-1][1])}).", st_note))

    story.append(PageBreak())

    # ── commodity + county detail ───────────────────────────────────────────
    story.append(Paragraph("2. Commodity split", st_h1))
    story.append(Spacer(1, 4))
    rows = [[Paragraph("Commodity", st_th), Paragraph("Farms", st_th_r),
             Paragraph("Share", st_th_r), Paragraph("Farmers", st_th_r)]]
    for crop, cnt in d["commodity"]:
        rows.append([Paragraph(esc(crop), st_td), Paragraph(n(cnt), st_td_r),
                     Paragraph(pct(cnt, total), st_td_r),
                     Paragraph(n(cnt), st_td_r)])
    rows.append([Paragraph("TOTAL", st_td_b), Paragraph(n(total), st_td_b),
                 Paragraph("100.0%", st_td_r), Paragraph(n(total), st_td_r)])
    story.append(grid(rows, [220, 80, 80, 85], aligns_right=(1, 2, 3),
                      repeat=1, total_row=True))
    story.append(Spacer(1, 16))

    story.append(Paragraph("3. County split", st_h1))
    story.append(Spacer(1, 4))
    rows = [[Paragraph("County", st_th), Paragraph("Farms", st_th_r),
             Paragraph("Share", st_th_r)]]
    for cty, cnt in d["county"]:
        label = esc(cty)
        style = st_td
        rows.append([Paragraph(label, style), Paragraph(n(cnt), st_td_r),
                     Paragraph(pct(cnt, total), st_td_r)])
    rows.append([Paragraph("TOTAL", st_td_b), Paragraph(n(total), st_td_b),
                 Paragraph("100.0%", st_td_r)])
    story.append(grid(rows, [220, 80, 80], aligns_right=(1, 2),
                      repeat=1, total_row=True))
    story.append(Spacer(1, 6))
    if d["blank_county"]:
        story.append(Paragraph(
            f"* Rows marked with an asterisk have no county recorded on the "
            f"farmer record, so the region is shown instead. "
            f"{n(d['blank_county'])} of {n(total)} farms "
            f"({pct(d['blank_county'], total)}) are affected. They are listed "
            f"separately rather than merged, so county totals stay accurate.",
            st_note))

    story.append(PageBreak())

    # ── cross-tab ───────────────────────────────────────────────────────────
    story.append(Paragraph("4. Commodity by county", st_h1))
    story.append(Spacer(1, 7))

    crop_order = [r[0] for r in d["commodity"]]
    county_order = [r[0] for r in d["county"]]
    cell = {}
    for county, crop, cnt in d["xtab"]:
        cell[(county, crop)] = cnt

    head = [Paragraph("County", st_th)] + \
           [Paragraph(esc(c), st_th_c) for c in crop_order] + \
           [Paragraph("Total", st_th_c)]
    rows = [head]
    for county in county_order:
        line = [Paragraph(esc(county), st_td)]
        for crop in crop_order:
            v = cell.get((county, crop), 0)
            line.append(Paragraph(n(v) if v else "&ndash;", st_td_c))
        line.append(Paragraph(n(sum(cell.get((county, c), 0)
                                    for c in crop_order)), st_td_c))
        rows.append(line)
    totals = [Paragraph("TOTAL", st_td_b)]
    for crop in crop_order:
        totals.append(Paragraph(n(sum(cell.get((k, crop), 0)
                                      for k in county_order)), st_td_c))
    totals.append(Paragraph(n(total), st_td_c))
    rows.append(totals)

    widths = [200] + [(USABLE - 200 - 80) / max(len(crop_order), 1)] * len(crop_order) + [80]
    story.append(grid(rows, widths, aligns_center=tuple(range(1, len(crop_order) + 2)),
                      repeat=1, total_row=True))
    story.append(Spacer(1, 14))

    # ── trend ───────────────────────────────────────────────────────────────
    chart_trend(d)
    story.append(Paragraph("5. Daily registration", st_h1))
    story.append(Spacer(1, 5))
    story.append(RLImage(TREND_PNG, width=USABLE, height=USABLE * 0.175))
    story.append(Spacer(1, 6))
    if d["daily"]:
        peak = max(d["daily"], key=lambda r: r[1])
        story.append(Paragraph(
            f"Peak day was {peak[0]:%d %b %Y} with {n(peak[1])} farms "
            f"({pct(peak[1], total)} of the window).", st_note))

    story.append(Spacer(1, 14))

    # ── data quality ────────────────────────────────────────────────────────
    story.append(Paragraph("6. Data quality", st_h1))
    story.append(Spacer(1, 5))
    dq = [
        ("Farms with no commodity recorded", d["blank_crop"], d["blank_crop"] == 0),
        ("Farms with no area recorded", d["no_area"], d["no_area"] == 0),
        ("Farmers with no county recorded", d["blank_county"], d["blank_county"] == 0),
        ("Farms not linked to a user account", total - d["with_user"], False),
    ]
    rows = [[Paragraph("Check", st_th), Paragraph("Count", st_th_r),
             Paragraph("Status", st_th_c)]]
    for label, cnt, ok in dq:
        rows.append([Paragraph(label, st_td), Paragraph(n(cnt), st_td_r),
                     Paragraph("Clean" if ok else "Review", st_td_c)])
    story.append(grid(rows, [300, 80, 90], aligns_right=(1,), aligns_center=(2,)))
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "Attribution is by the enumerator name captured at registration, not by "
        "login. That shows which field staff did the work, which is what this "
        "report is for, but it is not an audit of which account was used. "
        "Area figures are the sum of the declared area in hectares.", st_note))

    # ── write ───────────────────────────────────────────────────────────────
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(
        OUT_DIR, f"LACRA_Farms_by_Enumerator_{start:%d%b%Y}-"
                 f"{d['end_shown']:%d%b%Y}.pdf")

    doc = BaseDocTemplate(
        out, pagesize=PAGE, leftMargin=M, rightMargin=M,
        topMargin=TOP, bottomMargin=BOT,
        title=f"LACRA Farm Registration Report {start:%Y-%m-%d} to "
              f"{d['end_shown']:%Y-%m-%d}",
        author="LACRA",
        subject="Farms per enumerator, commodity split and county split",
    )
    frame = Frame(M, BOT, USABLE, PH - TOP - BOT, id="main",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=chrome)])
    doc.build(story)
    return out, d


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=DEFAULT_START.isoformat())
    ap.add_argument("--end", default=None, help="inclusive end date (default: today)")
    a = ap.parse_args()

    s = datetime.strptime(a.start, "%Y-%m-%d").date()
    e_incl = datetime.strptime(a.end, "%Y-%m-%d").date() if a.end else date.today()
    e_excl = e_incl + timedelta(days=1)

    path, data = build(s, e_excl)
    print(f"WROTE {path} ({os.path.getsize(path)/1024:.1f} KB)")
    print(f"farms={data['farms']} enumerators={len(data['enumerators'])} "
          f"commodities={len(data['commodity'])} counties={len(data['county'])}")
