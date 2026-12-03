#!/usr/bin/env python3
"""
LACRA field-mapping report for a date window (default: 30 Nov 2026 -> present).

Answers, for the window: how many farms were mapped, where (county), how much
area, per commodity, and exactly which records are invalid and why.

READ-ONLY: every query is a SELECT.

Usage:
  python3 scripts/build_window_report.py
  python3 scripts/build_window_report.py --start 2026-11-30

Output goes to reports/, which .gitignore excludes because it carries farmer
names, IDs and locations.
"""
import argparse
import os
import tempfile
from datetime import date, datetime, timedelta

import psycopg2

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

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(REPO_ROOT, "reports")
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
CHART_PNG = os.path.join(tempfile.gettempdir(), "lacra_window_chart.png")

DEFAULT_START = date(2026, 11, 30)

# ── palette (matches the management report) ──────────────────────────────────
GREEN_DK = colors.HexColor("#14532d")
GREEN_LT = colors.HexColor("#f0fdf4")
GREEN_BAND = colors.HexColor("#dcfce7")
GREY = colors.HexColor("#6b7280")
GREY_LT = colors.HexColor("#f9fafb")
LINE = colors.HexColor("#e5e7eb")
RED = colors.HexColor("#b91c1c")
AMBER = colors.HexColor("#b45309")

PAGE = landscape(A4)
PW, PH = PAGE
M = 30
TOP = 58
BOT = 34
USABLE = PW - 2 * M


def S(name, **kw):
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=colors.black)
    base.update(kw)
    return ParagraphStyle(name, **base)


st_title = S("t", fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=GREEN_DK)
st_sub = S("s", fontSize=11.5, leading=15, textColor=GREY)
st_h1 = S("h1", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=GREEN_DK)
st_h2 = S("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=GREEN_DK)
st_body = S("b", fontSize=9.3, leading=13.5, textColor=colors.HexColor("#374151"))
st_note = S("n", fontSize=8.4, leading=11.5, textColor=GREY)
st_th = S("th", fontName="Helvetica-Bold", fontSize=7.6, leading=9, textColor=colors.white)
st_th_r = S("thr", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
            textColor=colors.white, alignment=TA_RIGHT)
st_th_c = S("thc", fontName="Helvetica-Bold", fontSize=7.6, leading=9,
            textColor=colors.white, alignment=TA_CENTER)
st_td = S("td", fontSize=7.5, leading=9.5)
st_td_b = S("tdb", fontName="Helvetica-Bold", fontSize=7.5, leading=9.5)
st_td_r = S("tdr", fontSize=7.5, leading=9.5, alignment=TA_RIGHT)
st_td_c = S("tdc", fontSize=7.5, leading=9.5, alignment=TA_CENTER)
st_big = S("big", fontName="Helvetica-Bold", fontSize=25, leading=28, textColor=GREEN_DK)
st_kpi_lbl = S("kl", fontSize=7.8, leading=10, textColor=GREY)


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
    cfg = load_env(ENV)
    return psycopg2.connect(
        host=cfg["DB_HOST"], port=cfg["DB_PORT"], dbname=cfg["DB_NAME"],
        user=cfg["DB_USER"], password=cfg["DB_PASSWORD"], sslmode="require",
    )


# ── data ─────────────────────────────────────────────────────────────────────
JOIN = 'FROM farm f JOIN farmer fa ON fa.id = f."farmerId"'
REGION = """COALESCE(NULLIF(btrim(fa."region"),''),'Unspecified')"""
CROP = """COALESCE(NULLIF(btrim(f."cropType"),''),'Unspecified')"""
ENUM = """COALESCE(NULLIF(btrim(fa."enumeratorName"),''),'(unassigned)')"""


def gather(start, end_excl):
    conn = connect()
    cur = conn.cursor()
    where = 'f."createdAt" >= %s AND f."createdAt" < %s'
    p = (start, end_excl)

    def one(sql):
        cur.execute(sql, p)
        return cur.fetchone()[0]

    d = {"start": start, "end_excl": end_excl, "end_shown": end_excl - timedelta(days=1)}
    d["farms"] = one(f"SELECT COUNT(*) {JOIN} WHERE {where}")
    d["farmers"] = one(f"SELECT COUNT(DISTINCT fa.id) {JOIN} WHERE {where}")
    d["decl_ha"] = float(one(f'SELECT COALESCE(SUM(f."totalAreaHa"),0) {JOIN} WHERE {where}'))
    d["mapped_ha"] = float(one(f'SELECT COALESCE(SUM(f."calculatedAreaHa"),0) {JOIN} WHERE {where}'))

    cur.execute(f"""SELECT f."geometryStatus", COUNT(*),
                           COALESCE(SUM(f."calculatedAreaHa"),0)
                    {JOIN} WHERE {where} GROUP BY 1""", p)
    d["status"] = {r[0] or "Unknown": (r[1], float(r[2])) for r in cur.fetchall()}
    d["valid"] = d["status"].get("Valid", (0, 0.0))[0]
    d["valid_ha"] = d["status"].get("Valid", (0, 0.0))[1]
    d["invalid"] = d["farms"] - d["valid"]
    d["invalid_ha"] = d["mapped_ha"] - d["valid_ha"]

    cur.execute(f"""SELECT {REGION}, COUNT(*), COALESCE(SUM(f."calculatedAreaHa"),0),
                           COUNT(*) FILTER (WHERE f."geometryStatus"='Valid')
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", p)
    d["county"] = cur.fetchall()

    cur.execute(f"""SELECT {CROP}, COUNT(*), COALESCE(SUM(f."calculatedAreaHa"),0),
                           COUNT(*) FILTER (WHERE f."geometryStatus"='Valid')
                    {JOIN} WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", p)
    d["commodity"] = cur.fetchall()

    cur.execute(f"""SELECT {ENUM}, {REGION}, COUNT(*),
                           COALESCE(SUM(f."calculatedAreaHa"),0),
                           COUNT(*) FILTER (WHERE f."geometryStatus"='Valid')
                    {JOIN} WHERE {where} GROUP BY 1,2 ORDER BY 3 DESC, 1""", p)
    d["enumerators"] = cur.fetchall()

    cur.execute(f"""SELECT f.name, fa."farmerId",
                           btrim(COALESCE(fa."firstName",'')||' '||COALESCE(fa."lastName",'')),
                           fa."region", fa."district", {CROP},
                           f."totalAreaHa", f."calculatedAreaHa",
                           COALESCE(f."overlapsExistingFarm",false),
                           COALESCE(f."boundaryReviewFlag",false),
                           f."coordinateCount", f."createdAt"::date, {ENUM}
                    {JOIN} WHERE {where} AND f."geometryStatus" <> 'Valid'
                    ORDER BY f."calculatedAreaHa" DESC NULLS LAST""", p)
    d["invalid_rows"] = cur.fetchall()

    # duplicate farm names inside the window
    cur.execute(f"""SELECT f.name, COUNT(*), string_agg(fa."farmerId", ', ' ORDER BY fa."farmerId")
                    {JOIN} WHERE {where} GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 2 DESC""", p)
    d["dupe_names"] = cur.fetchall()

    cur.execute(f"""SELECT COUNT(*) FILTER (WHERE fa."registeredByUserId" IS NOT NULL)
                    {JOIN} WHERE {where}""", p)
    d["with_user"] = cur.fetchone()[0]

    cur.execute(f"""SELECT f."createdAt"::date, COUNT(*) {JOIN}
                    WHERE {where} GROUP BY 1 ORDER BY 1""", p)
    d["daily"] = cur.fetchall()

    cur.close()
    conn.close()
    return d


# ── helpers ──────────────────────────────────────────────────────────────────
def n(x):
    return f"{int(x):,}"


def ha(x):
    return f"{float(x):,.2f}"


def pct(a, b):
    return f"{(a / b * 100):.1f}%" if b else "0.0%"


def esc(s):
    return str(s if s is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def dmy(d):
    return d.strftime("%d %b %Y")


def grid(rows, widths, aligns_right=(), aligns_center=(), repeat=1, total_row=False,
         compact=False):
    """Uniform table. `compact` tightens row height so long tables fit one page."""
    pad = 1.6 if compact else 2.6
    t = Table(rows, colWidths=widths, repeatRows=repeat)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, repeat - 1), GREEN_DK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, repeat - 1), (-1, repeat - 1), 0.8, GREEN_DK),
        ("LINEBELOW", (0, repeat), (-1, -1), 0.35, LINE),
    ]
    for i in range(repeat, len(rows)):
        if (i - repeat) % 2 == 1:
            cmds.append(("BACKGROUND", (0, i), (-1, i), GREY_LT))
    for c in aligns_right:
        cmds.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    for c in aligns_center:
        cmds.append(("ALIGN", (c, 0), (c, -1), "CENTER"))
    if total_row:
        i = len(rows) - 1
        cmds += [("BACKGROUND", (0, i), (-1, i), GREEN_BAND),
                 ("LINEABOVE", (0, i), (-1, i), 0.9, GREEN_DK)]
    t.setStyle(TableStyle(cmds))
    return t


def kpi(items):
    cells = [[Paragraph(label.upper(), st_kpi_lbl), Spacer(1, 3),
              Paragraph(f"{value}<font size=10 color='#6b7280'>{suffix}</font>", st_big)]
             for label, value, suffix in items]
    t = Table([cells], colWidths=[USABLE / len(items)] * len(items))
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


def chart(d):
    fig, axes = plt.subplots(1, 2, figsize=(11.0, 2.05))
    for ax, (title, data, col) in zip(axes, [
        ("Farms by county", [(r[0], r[1]) for r in d["county"]], "#3b82f6"),
        ("Farms by commodity", [(r[0], r[1]) for r in d["commodity"]], "#f59e0b"),
    ]):
        data = data[::-1]
        ax.barh([str(k)[:20] for k, _ in data], [v for _, v in data], color=col, height=0.62)
        ax.set_title(title, fontsize=9.5, fontweight="bold", color="#14532d", loc="left", pad=5)
        ax.spines[["top", "right", "bottom"]].set_visible(False)
        ax.tick_params(axis="both", labelsize=8, length=0)
        ax.set_xticks([])
        vals = [v for _, v in data]
        for y, v in enumerate(vals):
            ax.text(v + max(vals) * 0.015, y, f"{v:,}", va="center", fontsize=8,
                    fontweight="bold", color="#374151")
        ax.set_xlim(0, max(vals) * 1.16 if vals else 1)
    fig.tight_layout(pad=1.2)
    fig.savefig(CHART_PNG, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def chrome(canv, doc):
    canv.saveState()
    canv.setFillColor(GREEN_DK)
    canv.setFont("Helvetica-Bold", 8)
    canv.drawString(M, PH - 30, "LACRA  |  FIELD MAPPING PERFORMANCE  |  INSPECTOR & ENUMERATOR RESULTS")
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 8)
    canv.drawRightString(PW - M, PH - 30, f"Generated {datetime.now():%d %b %Y}")
    canv.setStrokeColor(LINE)
    canv.setLineWidth(0.7)
    canv.line(M, PH - 38, PW - M, PH - 38)
    canv.line(M, BOT - 8, PW - M, BOT - 8)
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 7.5)
    canv.drawString(M, BOT - 20, "Liberia Agriculture Commodity Regulatory Authority")
    canv.drawRightString(PW - M, BOT - 20, f"Page {canv.getPageNumber()}")
    canv.restoreState()


# ── document ─────────────────────────────────────────────────────────────────
def build(start, end_excl):
    d = gather(start, end_excl)
    chart(d)
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, f"LACRA_Field_Performance_{start:%Y-%m-%d}_to_{d['end_shown']:%Y-%m-%d}.pdf")

    story = []
    # page 1 ---------------------------------------------------------------
    story.append(Paragraph("Field Mapping Performance", st_title))
    story.append(Spacer(1, 2))
    story.append(Paragraph(
        f"{dmy(start)} &rarr; {dmy(d['end_shown'])} &nbsp;&middot;&nbsp; "
        f"{(end_excl - start).days}-day window, all field teams", st_sub))
    story.append(Spacer(1, 9))
    story.append(Paragraph(
        f"In this window <b>{n(d['farms'])} farms</b> were mapped for "
        f"<b>{n(d['farmers'])} farmers</b>, covering <b>{ha(d['mapped_ha'])} ha</b>. "
        f"<b>{n(d['valid'])}</b> passed boundary validation and <b>{n(d['invalid'])}</b> are "
        "flagged for review. County, commodity and enumerator detail follows, with every "
        "invalid record listed by name.", st_body))
    story.append(Spacer(1, 9))

    story.append(kpi([
        ("Farms mapped", n(d["farms"]), ""),
        ("Area mapped", ha(d["mapped_ha"]), " ha"),
        ("Valid boundaries", n(d["valid"]), f" ({pct(d['valid'], d['farms'])})"),
        ("Invalid / needs review", n(d["invalid"]), f" ({pct(d['invalid'], d['farms'])})"),
    ]))
    story.append(Spacer(1, 11))

    # county + commodity side by side
    cw = [112, 52, 62, 46, 52]
    chdr = ["County", "Farms", "Area ha", "Valid", "Invalid"]
    crows = [[Paragraph(chdr[0], st_th), Paragraph(chdr[1], st_th_r), Paragraph(chdr[2], st_th_r),
              Paragraph(chdr[3], st_th_r), Paragraph(chdr[4], st_th_r)]]
    for region, cnt, area, valid in d["county"]:
        crows.append([Paragraph(esc(region), st_td), Paragraph(n(cnt), st_td_r),
                      Paragraph(ha(area), st_td_r), Paragraph(n(valid), st_td_r),
                      Paragraph(n(cnt - valid), st_td_r)])
    crows.append([Paragraph("<b>Total</b>", st_td_b), Paragraph(f"<b>{n(d['farms'])}</b>", st_td_r),
                  Paragraph(f"<b>{ha(d['mapped_ha'])}</b>", st_td_r),
                  Paragraph(f"<b>{n(d['valid'])}</b>", st_td_r),
                  Paragraph(f"<b>{n(d['invalid'])}</b>", st_td_r)])
    county_t = grid(crows, cw, aligns_right=[1, 2, 3, 4], total_row=True)

    mw = [96, 52, 62, 46, 52]
    mrows = [[Paragraph("Commodity", st_th), Paragraph("Farms", st_th_r), Paragraph("Area ha", st_th_r),
              Paragraph("Valid", st_th_r), Paragraph("Invalid", st_th_r)]]
    for crop, cnt, area, valid in d["commodity"]:
        mrows.append([Paragraph(esc(crop), st_td), Paragraph(n(cnt), st_td_r),
                      Paragraph(ha(area), st_td_r), Paragraph(n(valid), st_td_r),
                      Paragraph(n(cnt - valid), st_td_r)])
    mrows.append([Paragraph("<b>Total</b>", st_td_b), Paragraph(f"<b>{n(d['farms'])}</b>", st_td_r),
                  Paragraph(f"<b>{ha(d['mapped_ha'])}</b>", st_td_r),
                  Paragraph(f"<b>{n(d['valid'])}</b>", st_td_r),
                  Paragraph(f"<b>{n(d['invalid'])}</b>", st_td_r)])
    comm_t = grid(mrows, mw, aligns_right=[1, 2, 3, 4], total_row=True)

    two = Table([[[Paragraph("By county", st_h2), Spacer(1, 4), county_t],
                  [Paragraph("By commodity", st_h2), Spacer(1, 4), comm_t]]],
                colWidths=[USABLE * 0.53, USABLE * 0.47])
    two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (0, 0), 18),
                             ("RIGHTPADDING", (1, 0), (1, 0), 0)]))
    story.append(two)
    story.append(Spacer(1, 10))
    story.append(RLImage(CHART_PNG, width=USABLE * 0.86, height=USABLE * 0.86 * (2.05 / 11.0)))
    story.append(PageBreak())

    # page 2 — enumerators ------------------------------------------------
    active = len(d["enumerators"])
    story.append(Paragraph("Enumerator and inspector performance", st_h1))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        f"{active} enumerator/county combinations recorded the {n(d['farms'])} farms in this "
        "window. Pass rate is valid boundaries as a share of the farms that enumerator mapped.", st_note))
    story.append(Spacer(1, 8))

    eh = ["#", "Enumerator", "County", "Farms", "Area ha", "Valid", "Invalid", "Pass rate"]
    erows = [[Paragraph(eh[0], st_th_c)] + [Paragraph(x, st_th) for x in eh[1:4]]
             + [Paragraph(x, st_th_r) for x in eh[4:7]] + [Paragraph(eh[7], st_th_r)]]
    for i, (nm, region, cnt, area, valid) in enumerate(d["enumerators"], 1):
        rate = valid / cnt * 100 if cnt else 0
        colr = "#15803d" if rate >= 80 else ("#b45309" if rate >= 50 else "#b91c1c")
        erows.append([
            Paragraph(str(i), st_td_c),
            Paragraph(esc(nm), st_td),
            Paragraph(esc(region), st_td),
            Paragraph(n(cnt), st_td_r),
            Paragraph(ha(area), st_td_r),
            Paragraph(n(valid), st_td_r),
            Paragraph(n(cnt - valid), st_td_r),
            Paragraph(f"<font color='{colr}'><b>{rate:.0f}%</b></font>", st_td_r),
        ])
    tot_f = sum(r[2] for r in d["enumerators"])
    tot_v = sum(r[4] for r in d["enumerators"])
    tot_a = sum(float(r[3]) for r in d["enumerators"])
    erows.append([Paragraph("", st_td_c), Paragraph("<b>Total</b>", st_td_b),
                  Paragraph("", st_td), Paragraph(f"<b>{n(tot_f)}</b>", st_td_r),
                  Paragraph(f"<b>{ha(tot_a)}</b>", st_td_r),
                  Paragraph(f"<b>{n(tot_v)}</b>", st_td_r),
                  Paragraph(f"<b>{n(tot_f - tot_v)}</b>", st_td_r),
                  Paragraph(f"<b>{pct(tot_v, tot_f)}</b>", st_td_r)])
    story.append(grid(erows, [26, 200, 120, 60, 78, 58, 62, 70],
                      aligns_right=[3, 4, 5, 6, 7], aligns_center=[0],
                      total_row=True, compact=True))
    story.append(PageBreak())

    # page 3 — invalid records --------------------------------------------
    story.append(Paragraph("Records that failed validation", st_h1))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        f"All {n(d['invalid'])} of the {n(d['farms'])} farms mapped in this window that did not "
        f"pass boundary validation, totalling {ha(d['invalid_ha'])} ha.", st_note))
    story.append(Spacer(1, 8))

    ih = ["Farm", "Farmer ID", "Farmer", "County", "District", "Commodity",
          "Area ha", "Reason", "Enumerator"]
    irows = [[Paragraph(ih[0], st_th), Paragraph(ih[1], st_th), Paragraph(ih[2], st_th),
              Paragraph(ih[3], st_th), Paragraph(ih[4], st_th), Paragraph(ih[5], st_th),
              Paragraph(ih[6], st_th_r), Paragraph(ih[7], st_th), Paragraph(ih[8], st_th)]]
    for (fname, fid, who, region, district, crop, decl, mapped, overlap, review,
         pts, _created, enum) in d["invalid_rows"]:
        reasons = []
        if overlap:
            reasons.append("Overlaps an existing farm")
        if review:
            reasons.append("Boundary review flag")
        if not reasons:
            reasons.append("Geometry not valid")
        area = mapped if mapped is not None else decl
        irows.append([
            Paragraph(esc(fname), st_td), Paragraph(esc(fid), st_td),
            Paragraph(esc(who.strip() or "—"), st_td), Paragraph(esc(region), st_td),
            Paragraph(esc(district), st_td), Paragraph(esc(crop), st_td),
            Paragraph(ha(area) if area is not None else "—", st_td_r),
            Paragraph(f"<font color='#b91c1c'>{esc('; '.join(reasons))}</font>", st_td),
            Paragraph(esc(enum), st_td),
        ])
    story.append(grid(irows, [128, 84, 96, 66, 92, 52, 46, 128, 92], aligns_right=[6]))
    story.append(Spacer(1, 11))

    # findings
    story.append(Paragraph("What this tells management", st_h1))
    story.append(Spacer(1, 5))
    findings = []

    if d["invalid"]:
        by_county = {}
        for (fname, fid, who, region, district, crop, decl, mapped, ov, rv,
             pts, _c, enum) in d["invalid_rows"]:
            by_county[region] = by_county.get(region, 0) + 1
        top = max(by_county.items(), key=lambda kv: kv[1])
        share = pct(top[1], d["invalid"])
        findings.append(
            f"<b>{n(d['invalid'])} of {n(d['farms'])} farms failed validation "
            f"({pct(d['invalid'], d['farms'])}), covering {ha(d['invalid_ha'])} ha.</b> "
            f"{top[1]} of them ({share}) are in {esc(top[0])}."
            if len(by_county) == 1 else
            f"<b>{n(d['invalid'])} of {n(d['farms'])} farms failed validation "
            f"({pct(d['invalid'], d['farms'])}), covering {ha(d['invalid_ha'])} ha.</b> "
            f"The largest concentration is {esc(top[0])} with {top[1]}.")

    all_overlap = all(r[8] for r in d["invalid_rows"]) if d["invalid_rows"] else False
    if all_overlap:
        findings.append(
            "<b>Every failure is an overlap, not a drawing error.</b> All of these polygons sit "
            "on top of a farm already in the register, and none carries a boundary review flag. "
            "That is a re-survey or duplicate-registration problem rather than poor digitising, "
            "so the fix is field verification, not re-training.")

    if d["dupe_names"]:
        nm, cnt, ids = d["dupe_names"][0]
        findings.append(
            f"<b>Possible duplicate capture.</b> \u201c{esc(nm)}\u201d appears {cnt} times in this "
            f"window alone ({esc(ids)}). Confirm whether these are genuinely separate plots before "
            "the record is cleaned up.")

    weak = [r for r in d["enumerators"] if r[2] >= 3 and r[4] / r[2] < 0.5]
    if weak:
        names = ", ".join(esc(r[0]) for r in weak[:3])
        findings.append(
            f"<b>{len(weak)} enumerators with three or more farms passed under half.</b> "
            f"{names}. These are the people to review with first.")

    if d["with_user"] < d["farms"]:
        findings.append(
            f"<b>Attribution is by enumerator name, not login.</b> {n(d['farms'] - d['with_user'])} "
            f"of {n(d['farms'])} farms are not linked to a user account, so this report shows which "
            "field staff did the work, not which login was used.")

    for f in findings:
        story.append(Paragraph(f, st_body))
        story.append(Spacer(1, 6))

    doc = BaseDocTemplate(
        out, pagesize=PAGE, leftMargin=M, rightMargin=M, topMargin=TOP, bottomMargin=BOT,
        title=f"LACRA Field Mapping Performance {start:%Y-%m-%d} to {d['end_shown']:%Y-%m-%d}",
        author="LACRA",
        subject="Farms mapped, county, commodity, area and invalid records",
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
    print(f"farms={data['farms']} valid={data['valid']} invalid={data['invalid']} "
          f"ha={data['mapped_ha']:.2f} enumerators={len(data['enumerators'])}")
