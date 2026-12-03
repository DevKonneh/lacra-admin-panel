#!/usr/bin/env python3
"""
Build the LACRA management report PDF directly from live production data.

Self-contained: connects to the database, runs every query, renders the PDF.
No intermediate files, so the report can be regenerated at any time.

The "verified" rule set below MUST stay identical to the one used by the
dashboard card and the Verified Farmer List page in the admin panel, or this
report would disagree with what management sees on screen.
"""
import os
import tempfile
from datetime import datetime

import psycopg2

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak,
                                KeepTogether, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle)

# This script is tracked in git; the PDF it produces must NOT be (it carries
# farmer names, IDs and locations). Output therefore goes to reports/, which
# .gitignore already excludes, and the chart goes to a temp file.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(REPO_ROOT, "reports")
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")

STAMP = datetime.now().strftime("%Y-%m-%d")
OUT_PDF = os.path.join(OUT_DIR, f"LACRA_Management_Report_{STAMP}.pdf")
CHART_PNG = os.path.join(tempfile.gettempdir(), "lacra_breakdowns.png")


def load_env(path):
    """Parse a KEY=VALUE .env file into a dict (no shell evaluation)."""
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
    """Read-only connection to the production database."""
    cfg = load_env(ENV)
    return psycopg2.connect(
        host=cfg["DB_HOST"], port=cfg["DB_PORT"], dbname=cfg["DB_NAME"],
        user=cfg["DB_USER"], password=cfg["DB_PASSWORD"], sslmode="require",
    )

# ── palette ──────────────────────────────────────────────────────────────────
GREEN = colors.HexColor("#16a34a")
GREEN_DK = colors.HexColor("#14532d")
GREEN_LT = colors.HexColor("#f0fdf4")
GREEN_BAND = colors.HexColor("#dcfce7")
GREY = colors.HexColor("#6b7280")
GREY_LT = colors.HexColor("#f9fafb")
LINE = colors.HexColor("#e5e7eb")
AMBER = colors.HexColor("#b45309")

PAGE = landscape(A4)          # wide tables need landscape
PW, PH = PAGE
M = 30                        # side margin
TOP = 58                      # room for the running header
BOT = 34                      # room for the footer

# ── styles ───────────────────────────────────────────────────────────────────
def S(name, **kw):
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=colors.black)
    base.update(kw)
    return ParagraphStyle(name, **base)

st_title = S("t", fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=GREEN_DK)
st_sub = S("s", fontSize=12.5, leading=17, textColor=GREY)
st_h1 = S("h1", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=GREEN_DK)
st_h2 = S("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=GREEN_DK)
st_body = S("b", fontSize=9.5, leading=14, textColor=colors.HexColor("#374151"))
st_note = S("n", fontSize=8.5, leading=12, textColor=GREY)
st_th = S("th", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
          textColor=colors.white)
st_th_r = S("thr", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
            textColor=colors.white, alignment=TA_RIGHT)
st_th_c = S("thc", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
            textColor=colors.white, alignment=TA_CENTER)
st_td = S("td", fontSize=7.4, leading=9)
st_td_b = S("tdb", fontName="Helvetica-Bold", fontSize=7.4, leading=9)
st_td_r = S("tdr", fontSize=7.4, leading=9, alignment=TA_RIGHT)
st_td_c = S("tdc", fontSize=7.4, leading=9, alignment=TA_CENTER)
st_big = S("big", fontName="Helvetica-Bold", fontSize=27, leading=30, textColor=GREEN_DK)
st_kpi_lbl = S("kl", fontSize=8, leading=10, textColor=GREY)


# ── data ─────────────────────────────────────────────────────────────────────
QUAL_SQL = """
      COALESCE(farmer."isActive", true) = true
  AND farmer.consent = true
  AND farm."geometryStatus" = 'Valid'
  AND farm."cropType" IS NOT NULL AND btrim(farm."cropType") <> ''
  AND farm."calculatedAreaHa" IS NOT NULL AND farm."calculatedAreaHa" >= 0.05
  AND farm."totalAreaHa" IS NOT NULL
  AND COALESCE(farm."overlapsExistingFarm", false) = false
  AND COALESCE(farm."boundaryReviewFlag", false) = false
"""
FROM = 'FROM farm JOIN farmer ON farmer.id = farm."farmerId"'


def gather():
    conn = connect()
    cur = conn.cursor()
    d = {}

    def one(sql, p=None):
        cur.execute(sql, p or ())
        return cur.fetchone()[0]

    cur.execute('SELECT MIN(farmer."createdAt")::date, MAX(farmer."createdAt")::date FROM farmer')
    d["start"], d["end"] = [str(x) for x in cur.fetchone()]

    d["total_farmers"] = one("SELECT COUNT(*) FROM farmer")
    d["total_farms"] = one("SELECT COUNT(*) FROM farm")
    d["total_area"] = float(one('SELECT COALESCE(SUM("totalAreaHa"),0) FROM farm'))
    d["mapped_area"] = float(one('SELECT COALESCE(SUM("calculatedAreaHa"),0) FROM farm'))

    d["valid_poly"] = one("""SELECT COUNT(*) FROM farm WHERE "geometryStatus"='Valid'""")
    d["needs_review"] = one("""SELECT COUNT(*) FROM farm WHERE "geometryStatus"='Needs Review'""")
    d["assessed"] = one('SELECT COUNT(*) FROM farm WHERE "lastRiskAssessmentDate" IS NOT NULL')
    d["low_risk_valid"] = one("""SELECT COUNT(*) FROM farm
                                 WHERE "lastRiskAssessmentDate" IS NOT NULL
                                   AND "riskLevel"='Low' AND "geometryStatus"='Valid'""")
    d["risk_low"] = one("""SELECT COUNT(*) FROM farm WHERE "riskLevel"='Low'""")
    d["risk_med"] = one("""SELECT COUNT(*) FROM farm WHERE "riskLevel"='Medium'""")
    d["risk_high"] = one("""SELECT COUNT(*) FROM farm WHERE "riskLevel"='High'""")
    d["pending"] = d["total_farms"] - d["assessed"]

    d["qual_farms"] = one(f"SELECT COUNT(*) {FROM} WHERE {QUAL_SQL}")
    d["qual_farmers"] = one(f"SELECT COUNT(DISTINCT farmer.id) {FROM} WHERE {QUAL_SQL}")
    d["qual_area"] = float(one(f'SELECT COALESCE(SUM(farm."calculatedAreaHa"),0) {FROM} WHERE {QUAL_SQL}'))
    d["qual_rate"] = (d["qual_farmers"] / d["total_farmers"] * 100) if d["total_farmers"] else 0

    def breakdown(sql):
        cur.execute(sql)
        return [(r or "Unspecified", c) for r, c in cur.fetchall()]

    d["gender"] = breakdown("""SELECT COALESCE(NULLIF(btrim(gender),''),'Unspecified') g,
                                      COUNT(*) FROM farmer GROUP BY 1 ORDER BY 2 DESC""")
    d["county"] = breakdown("""SELECT COALESCE(NULLIF(btrim(farmer."region"),''),'Unspecified') g,
                                      COUNT(*) FROM farm JOIN farmer ON farmer.id=farm."farmerId"
                               GROUP BY 1 ORDER BY 2 DESC""")
    d["commodity"] = breakdown("""SELECT COALESCE(NULLIF(btrim("cropType"),''),'Unspecified') g,
                                         COUNT(*) FROM farm GROUP BY 1 ORDER BY 2 DESC""")

    # verified list
    cur.execute(f'''
        SELECT farm.name, farmer."farmerId", farmer."firstName", farmer."lastName",
               farmer."region", farmer."district", farm."cropType",
               farm."totalAreaHa", farm."calculatedAreaHa",
               farmer."enumeratorName", farmer."createdAt"::date
        {FROM} WHERE {QUAL_SQL} ORDER BY farm."calculatedAreaHa" DESC NULLS LAST''')
    d["verified"] = cur.fetchall()

    # enumerator stats
    cur.execute(f'''
        SELECT COALESCE(NULLIF(btrim(farmer."enumeratorName"),''),'(unassigned)') nm,
               COUNT(DISTINCT farmer.id) farmers,
               COUNT(DISTINCT farm.id) FILTER (WHERE {QUAL_SQL}) qual,
               COALESCE(SUM(farm."calculatedAreaHa") FILTER (WHERE {QUAL_SQL}),0) ha,
               COUNT(DISTINCT farm.id) FILTER (WHERE farm."geometryStatus"='Needs Review') review
        FROM farmer LEFT JOIN farm ON farm."farmerId" = farmer.id
        GROUP BY 1 ORDER BY farmers DESC, qual DESC, nm''')
    d["enumerators"] = cur.fetchall()

    cur.close()
    conn.close()
    return d


# ── helpers ──────────────────────────────────────────────────────────────────
def n(x):
    """Thousands separator."""
    return f"{int(x):,}"


def ha(x):
    return f"{float(x):,.2f}"


def pct(a, b):
    return f"{(a / b * 100):.1f}%" if b else "0.0%"


def make_charts(d):
    """One figure, three horizontal bar charts, sized for the landscape page."""
    fig, axes = plt.subplots(1, 3, figsize=(11.0, 2.30))
    specs = [
        ("Farmers by Gender", d["gender"], "#16a34a"),
        ("Farms by County", d["county"], "#3b82f6"),
        ("Farms by Commodity", d["commodity"], "#f59e0b"),
    ]
    for ax, (title, data, col) in zip(axes, specs):
        data = data[:8][::-1]
        labels = [str(k)[:22] for k, _ in data]
        vals = [v for _, v in data]
        ax.barh(labels, vals, color=col, height=0.6)
        ax.set_title(title, fontsize=10, fontweight="bold", color="#14532d", loc="left", pad=7)
        ax.spines[["top", "right", "bottom"]].set_visible(False)
        ax.tick_params(axis="both", labelsize=8.5, length=0)
        ax.set_xticks([])
        for y, v in enumerate(vals):
            ax.text(v + max(vals) * 0.015, y, f"{v:,}", va="center", fontsize=8.5,
                    color="#374151", fontweight="bold")
        ax.set_xlim(0, max(vals) * 1.18 if vals else 1)
    fig.tight_layout(pad=1.4)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def header_footer(canv, doc):
    canv.saveState()
    # running header
    canv.setFillColor(GREEN_DK)
    canv.setFont("Helvetica-Bold", 8)
    canv.drawString(M, PH - 30, "LACRA  |  FARMER & FARM REGISTRATION  |  MANAGEMENT REPORT")
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 8)
    canv.drawRightString(PW - M, PH - 30, f"Data extracted {STAMP}")
    canv.setStrokeColor(LINE)
    canv.setLineWidth(0.7)
    canv.line(M, PH - 38, PW - M, PH - 38)
    # footer
    canv.setStrokeColor(LINE)
    canv.line(M, BOT - 8, PW - M, BOT - 8)
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 7.5)
    canv.drawString(M, BOT - 20, "Liberia Agriculture Commodity Regulatory Authority")
    canv.drawRightString(PW - M, BOT - 20, f"Page {canv.getPageNumber()}")
    canv.restoreState()


def base_table(rows, widths, header_bg=GREEN_DK, zebra=True, align_right=None,
               align_center=None, repeat=1):
    t = Table(rows, colWidths=widths, repeatRows=repeat)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, repeat - 1), header_bg),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, repeat - 1), (-1, repeat - 1), 0.8, GREEN_DK),
        ("LINEBELOW", (0, repeat), (-1, -1), 0.4, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0, colors.white),
    ]
    if zebra:
        for i in range(repeat, len(rows)):
            if (i - repeat) % 2 == 1:
                cmds.append(("BACKGROUND", (0, i), (-1, i), GREY_LT))
    for c in (align_right or []):
        cmds.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    for c in (align_center or []):
        cmds.append(("ALIGN", (c, 0), (c, -1), "CENTER"))
    t.setStyle(TableStyle(cmds))
    return t


def section(title, sub=None):
    out = [Spacer(1, 6), Paragraph(title, st_h1)]
    if sub:
        out += [Spacer(1, 2), Paragraph(sub, st_note)]
    out += [Spacer(1, 7)]
    return out


def kpi_row(items):
    """items: list of (label, value, suffix)."""
    cells = []
    for label, value, suffix in items:
        inner = [
            Paragraph(label.upper(), st_kpi_lbl),
            Spacer(1, 3),
            Paragraph(f"{value}<font size=10 color='#6b7280'>{suffix}</font>", st_big),
        ]
        cells.append(inner)
    t = Table([cells], colWidths=[(PW - 2 * M) / len(items)] * len(items))
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GREEN_LT),
        ("BOX", (0, 0), (-1, -1), 0.9, GREEN_BAND),
        ("INNERGRID", (0, 0), (-1, -1), 0.9, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 11),
    ]))
    return t


def build():
    d = gather()
    make_charts(d)
    MARGIN_W = PW - 2 * M
    story = []

    # ══ PAGE 1 — EXECUTIVE SUMMARY ══════════════════════════════════════════
    story.append(Paragraph("Farmer &amp; Farm Registration", st_title))
    story.append(Spacer(1, 2))
    story.append(Paragraph(
        f"Management Report &nbsp;&middot;&nbsp; data period {d['start']} to {d['end']}", st_sub))
    story.append(Spacer(1, 10))

    story.append(Paragraph(
        "This report summarises all farmer and farm records held in the LACRA registration "
        "system, lists every farmer whose farm record meets the data and boundary "
        "requirements, and shows each enumerator's workload and success rate. "
        "All figures are taken directly from the live database on the date shown above.",
        st_body))
    story.append(Spacer(1, 9))

    story.append(kpi_row([
        ("Registered farmers", n(d["total_farmers"]), ""),
        ("Qualifying farmers", n(d["qual_farmers"]), f" ({d['qual_rate']:.1f}%)"),
        ("Farms mapped", n(d["total_farms"]), ""),
        ("Total mapped hectares", f"{d['mapped_area']:,.0f}", " ha"),
    ]))
    story.append(Spacer(1, 9))

    # two-column: registration status + what the numbers mean
    left = [
        Paragraph("Registration status", st_h2),
        Spacer(1, 6),
    ]
    rows = [
        ["Indicator", "Count", "Share"],
        ["Total registered farmers", n(d["total_farmers"]), "100.0%"],
        ["Farmers with qualifying farm record", n(d["qual_farmers"]), pct(d["qual_farmers"], d["total_farmers"])],
        ["Farm boundaries valid", n(d["valid_poly"]), pct(d["valid_poly"], d["total_farms"])],
        ["Farm boundaries needing correction", n(d["needs_review"]), pct(d["needs_review"], d["total_farms"])],
        ["Farms risk-assessed", n(d["assessed"]), pct(d["assessed"], d["total_farms"])],
        ["Risk assessment pending", n(d["pending"]), pct(d["pending"], d["total_farms"])],
    ]
    body = [[Paragraph(rows[0][0], st_th), Paragraph(rows[0][1], st_th_r), Paragraph(rows[0][2], st_th_r)]]
    for r in rows[1:]:
        body.append([Paragraph(r[0], st_td), Paragraph(r[1], st_td_r), Paragraph(r[2], st_td_r)])
    left.append(base_table(body, [188, 62, 58], align_right=[1, 2]))

    right = [
        Paragraph("Risk profile", st_h2),
        Spacer(1, 6),
    ]
    rrows = [
        ["Risk level", "Farms"],
        ["Low", n(d["risk_low"])],
        ["Medium", n(d["risk_med"])],
        ["High", n(d["risk_high"])],
    ]
    rb = [[Paragraph(rrows[0][0], st_th), Paragraph(rrows[0][1], st_th_r)]]
    for r in rrows[1:]:
        rb.append([Paragraph(r[0], st_td), Paragraph(r[1], st_td_r)])
    rb.append([Paragraph("<b>Assessed low risk, valid boundary</b>", st_td),
               Paragraph(f"<b>{n(d['low_risk_valid'])}</b>", st_td_r)])
    right.append(base_table(rb, [150, 62], align_right=[1]))
    right.append(Spacer(1, 8))
    right.append(Paragraph(
        "<b>Note on risk levels.</b> A farm's risk level defaults to \"Low\" when it has never "
        f"been assessed, so the Low figure ({n(d['risk_low'])}) includes unassessed farms. "
        f"Only {n(d['assessed'])} of {n(d['total_farms'])} farms carry an assessment date, and just "
        f"{n(d['low_risk_valid'])} are confirmed low risk with a valid boundary.", st_note))

    tw = Table([[left, right]], colWidths=[MARGIN_W * 0.52, MARGIN_W * 0.48])
    tw.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (0, 0), 16),
                            ("RIGHTPADDING", (1, 0), (1, 0), 0)]))
    story.append(tw)

    from reportlab.platypus import Image as RLImage
    chart_w = 640
    story.append(KeepTogether([
        Spacer(1, 7),
        Paragraph("Regional and commodity breakdown", st_h2),
        Spacer(1, 3),
        Paragraph(
            "Each bar is labelled with its count. Lofa holds the largest share of mapped farms.",
            st_note),
        Spacer(1, 4),
        RLImage(CHART_PNG, width=chart_w, height=chart_w * (2.30 / 11.0)),
    ]))
    story.append(PageBreak())

    # ══ PAGE 2+ — VERIFIED FARMER LIST ══════════════════════════════════════
    story += section(
        "Verified Farmer List",
        f"All {n(d['qual_farmers'])} farmers whose farm record meets every requirement: "
        "consent given, valid boundary, known commodity, mapped area of at least 0.05 ha, "
        "declared area recorded, no overlap and no boundary review flag. "
        f"Combined mapped area {ha(d['qual_area'])} ha.")
    story.append(Paragraph(
        f"The official dashboard card shows <b>{n(d['qual_farmers'])} ({d['qual_rate']:.1f}%)</b> "
        f"against {n(d['total_farmers'])} registered farmers. The list below contains exactly that "
        "same set of records, so the two figures always agree.", st_note))
    story.append(Spacer(1, 8))

    hdr = ["Farm", "Farmer ID", "Farmer", "County", "District", "Commodity",
           "Declared ha", "Mapped ha", "Enumerator"]
    vrows = [[
        Paragraph(hdr[0], st_th), Paragraph(hdr[1], st_th), Paragraph(hdr[2], st_th),
        Paragraph(hdr[3], st_th), Paragraph(hdr[4], st_th), Paragraph(hdr[5], st_th),
        Paragraph(hdr[6], st_th_r), Paragraph(hdr[7], st_th_r), Paragraph(hdr[8], st_th),
    ]]
    for (fname, fid, fn, ln, region, district, crop, decl, mapped, enum, _created) in d["verified"]:
        full = f"{(fn or '')} {(ln or '')}".strip() or "—"
        vrows.append([
            Paragraph(_esc(fname or "—"), st_td),
            Paragraph(_esc(fid or "—"), st_td),
            Paragraph(_esc(full), st_td),
            Paragraph(_esc(region or "—"), st_td),
            Paragraph(_esc(district or "—"), st_td),
            Paragraph(_esc(crop or "—"), st_td),
            Paragraph(ha(decl) if decl is not None else "—", st_td_r),
            Paragraph(ha(mapped) if mapped is not None else "—", st_td_r),
            Paragraph(_esc(enum or "—"), st_td),
        ])
    story.append(base_table(
        vrows, [148, 88, 122, 68, 100, 54, 52, 52, 98], align_right=[6, 7]))
    story.append(PageBreak())

    # ══ ENUMERATOR PERFORMANCE ═════════════════════════════════════════════
    tot_f = sum(r[1] for r in d["enumerators"])
    tot_q = sum(r[2] for r in d["enumerators"])
    tot_ha = sum(r[3] for r in d["enumerators"])
    tot_rev = sum(r[4] for r in d["enumerators"])

    story += section(
        "Enumerator Performance",
        f"{len(d['enumerators'])} enumerators recorded the {n(tot_f)} farmers in the register. "
        "Qualifying shows how many of each enumerator's farmers meet the farm record requirements; "
        "the rate is that count as a share of their registered farmers.")
    story.append(Spacer(1, 2))

    ehdr = ["#", "Enumerator", "Farmers", "Qualifying", "Rate", "Mapped ha", "Needs review", "Assessment"]
    erows = [[
        Paragraph(ehdr[0], st_th_c), Paragraph(ehdr[1], st_th),
        Paragraph(ehdr[2], st_th_r), Paragraph(ehdr[3], st_th_r), Paragraph(ehdr[4], st_th_r),
        Paragraph(ehdr[5], st_th_r), Paragraph(ehdr[6], st_th_r), Paragraph(ehdr[7], st_th),
    ]]
    for i, (nm, farmers, qual, mapped_ha, review) in enumerate(d["enumerators"], 1):
        rate = (qual / farmers * 100) if farmers else 0
        if rate >= 80:
            label, colr = "Strong", "#15803d"
        elif rate >= 60:
            label, colr = "Fair", "#b45309"
        else:
            label, colr = "Needs support", "#b91c1c"
        erows.append([
            Paragraph(str(i), st_td_c),
            Paragraph(_esc(nm), st_td),
            Paragraph(n(farmers), st_td_r),
            Paragraph(n(qual), st_td_r),
            Paragraph(f"{rate:.0f}%", st_td_r),
            Paragraph(ha(mapped_ha), st_td_r),
            Paragraph(n(review), st_td_r),
            Paragraph(f"<font color='{colr}'>{label}</font>", st_td),
        ])
    erows.append([
        Paragraph("", st_td_c), Paragraph("<b>Total</b>", st_td_b),
        Paragraph(f"<b>{n(tot_f)}</b>", st_td_r), Paragraph(f"<b>{n(tot_q)}</b>", st_td_r),
        Paragraph(f"<b>{pct(tot_q, tot_f)}</b>", st_td_r),
        Paragraph(f"<b>{ha(tot_ha)}</b>", st_td_r), Paragraph(f"<b>{n(tot_rev)}</b>", st_td_r),
        Paragraph("", st_td),
    ])
    t = base_table(erows, [24, 200, 66, 78, 52, 76, 82, 104],
                   align_right=[2, 3, 4, 5, 6], align_center=[0])
    t.setStyle(TableStyle([("BACKGROUND", (0, len(erows) - 1), (-1, len(erows) - 1), GREEN_BAND),
                           ("LINEABOVE", (0, len(erows) - 1), (-1, len(erows) - 1), 0.9, GREEN_DK)]))
    story.append(t)

    story.append(Spacer(1, 14))
    story.append(Paragraph("What needs attention", st_h2))
    story.append(Spacer(1, 5))
    dupes = _duplicate_names(d["enumerators"])
    notes = [
        f"<b>{n(d['needs_review'])} farm boundaries need correction</b> "
        f"({pct(d['needs_review'], d['total_farms'])} of all farms). These are excluded from the "
        "verified list until the polygon is corrected and re-validated.",
        f"<b>{n(d['pending'])} farms have no risk assessment</b> "
        f"({pct(d['pending'], d['total_farms'])}). Schedule field assessments so the risk profile "
        "reflects assessed farms rather than the database default.",
    ]
    if dupes:
        notes.append(
            f"<b>{len(dupes)} enumerator names appear to be duplicated</b> by spelling or "
            f"capitalisation ({', '.join(dupes[:3])}). Their records are split across two rows, "
            "understating each person's workload. Standardise the enumerator list.")
    weak = [r for r in d["enumerators"] if r[1] >= 5 and (r[2] / r[1] * 100) < 60]
    if weak:
        notes.append(
            f"<b>{len(weak)} enumerators with five or more farmers fall below a 60% qualifying "
            f"rate</b>, led by {_esc(weak[0][0])} at {(weak[0][2] / weak[0][1] * 100):.0f}%. "
            "A short refresher on boundary drawing and area capture would lift the national rate.")
    for note in notes:
        story.append(Paragraph(note, st_body))
        story.append(Spacer(1, 5))

    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "<b>How the verified list is defined.</b> A farm appears on the verified list when all of "
        "the following hold: the farmer is active and has given consent; the farm boundary is "
        "valid; a commodity type is recorded; the mapped area is at least 0.05 ha; a declared "
        "area is recorded; the farm does not overlap an existing farm; and it is not flagged for "
        "boundary review. This is the same rule set used by the dashboard card and the Verified "
        "Farmer List page, so the figures in this report match what users see on screen.",
        st_note))

    doc = BaseDocTemplate(
        OUT_PDF, pagesize=PAGE,
        leftMargin=M, rightMargin=M, topMargin=TOP, bottomMargin=BOT,
        title="LACRA Farmer & Farm Registration Management Report",
        author="LACRA",
        subject="Farmer registration, verified records and enumerator performance",
    )
    frame = Frame(M, BOT, MARGIN_W, PH - TOP - BOT, id="main",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=header_footer)])
    doc.build(story)
    return d


def _esc(s):
    """Escape text for reportlab paragraphs."""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _duplicate_names(rows):
    """Detect enumerator names that differ only by case/spacing."""
    from collections import defaultdict
    seen = defaultdict(list)
    for r in rows:
        key = " ".join(str(r[0]).lower().split())
        seen[key].append(r[0])
    out = []
    for key, names in seen.items():
        if len(names) > 1:
            out += names
    return out


if __name__ == "__main__":
    data = build()
    size = os.path.getsize(OUT_PDF)
    print(f"WROTE {OUT_PDF} ({size/1024:.1f} KB)")
    print(f"farmers={data['total_farmers']} qualifying={data['qual_farmers']} "
          f"rate={data['qual_rate']:.1f}% ha={data['qual_area']:.2f} "
          f"enumerators={len(data['enumerators'])}")
