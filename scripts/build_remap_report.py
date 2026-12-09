#!/usr/bin/env python3
"""
Per-inspector list of farms that need to be REDONE or REMAPPED.

WHY THIS EXISTS
---------------
"Which farms must be remapped, and why" was answered by hand from geometry
warnings. This turns that into a repeatable, read-only report built from the
validation evidence the API already stores on each farm row:

  farm."geometryStatus"               Valid | Needs Review
  farm."overlapsExistingFarm"         boolean set by the validator
  farm."geometryValidationDetails"    jsonb: warnings[], overlappingFarms[],
                                      isUnusualShape, materialAreaDifference, ...
  farm."areaDifferencePercent"        declared vs calculated area
  plot rows                           a farm with no plot row is not screenable

Nothing is derived from guesswork: every line in the output traces to one of
those columns. If the evidence is absent the farm is NOT listed.

WHAT "CORRECTION NEEDED" MEANS HERE
-----------------------------------
Severity is driven by the SIZE of the overlap, because that decides the fix:

  SEVERE   >= 0.5 ha overlap   the two parcels genuinely contest ground.
                               Both farms must be revisited on site.
  MATERIAL 0.01-0.5 ha         real overlap within GPS/plotting error of a
                               hand-drawn edge. Trim the boundary.
  MINOR    < 0.01 ha           sub-100 m2 sliver: GPS drift at a shared
                               boundary. Re-walk the edge; no parcel dispute.
  SHAPE    irregular polygon   elongated/spiky/non-convex: usually a mis-tap
                               or an edge dragged across the parcel.
  AREA     declared != measured by >15%  re-measure or re-draw.
  NO-PLOT  no plot row         no commodity recorded, so nothing can be
                               screened; complete the record.
  UNCHECKED overlap check errored  re-run validation.

Read-only: opens a read-only transaction and rolls back. Writes only the two
report files under reports/ (gitignored: contains farmer names).
"""

import os
import sys
import datetime as dt
from collections import defaultdict

import psycopg2
import psycopg2.extras

ENV_PATH = "/home/user/webapp/.tmp-secrets/lacra-backend.env"
OUT_DIR = "/home/user/webapp/reports"


def load_env(path=ENV_PATH):
    """Minimal .env reader. Values are never printed."""
    env = {}
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            env[key.strip()] = val.strip().strip('"').strip("'")
    return env


def connect(env):
    return psycopg2.connect(
        host=env["DB_HOST"],
        port=int(env.get("DB_PORT") or 5432),
        user=env["DB_USER"],
        password=env["DB_PASSWORD"],
        dbname=env["DB_NAME"],
        sslmode="require" if env.get("DB_SSL") == "true" else "prefer",
        connect_timeout=25,
    )


# ── Classification ──────────────────────────────────────────────────────────
# Severity bands. The threshold is the SIZE of the overlap in hectares, because
# that is what decides the remedy: a 0.0003 ha sliver is GPS drift on a shared
# edge; a 1.03 ha overlap means two people mapped the same ground.
SEVERE_HA = 0.5
MATERIAL_HA = 0.01

SEVERITY_ORDER = {"SEVERE": 0, "MATERIAL": 1, "SHAPE": 2, "AREA": 3,
                  "NO-PLOT": 4, "MINOR": 5, "UNCHECKED": 6}

ACTION = {
    "SEVERE":   "Revisit BOTH parcels on site and agree the true boundary. "
                "Do not edit one polygon until the split is agreed.",
    "MATERIAL": "Re-walk and trim this boundary so it no longer overlaps the "
                "neighbouring farm.",
    "MINOR":    "Re-walk the shared edge; sliver is GPS drift, not a parcel "
                "dispute.",
    "SHAPE":    "Re-draw the polygon: edge was mis-tapped or dragged across "
                "the parcel.",
    "AREA":     "Re-measure or re-draw; declared area does not match the "
                "mapped polygon.",
    "NO-PLOT":  "Complete the farm record: no commodity/plot row exists, so "
                "it cannot be screened.",
    "UNCHECKED": "Re-run geometry validation; the overlap check errored, so "
                 "this farm was never properly checked.",
}


def classify(farm):
    """Turns one farm row into 0..n (severity, reason) findings.

    Order matters: a farm can be both overlapping and misshapen, but the
    overlap is what forces a site visit, so it is reported first and the
    shape/area notes become supporting detail.
    """
    findings = []
    details = farm.get("details") or {}
    overlaps = details.get("overlappingFarms") or []

    max_ov = 0.0
    for o in overlaps:
        try:
            max_ov = max(max_ov, float(o.get("overlapAreaHa") or 0))
        except (TypeError, ValueError):
            pass

    if farm.get("overlaps") and max_ov >= SEVERE_HA:
        names = ", ".join(
            f"{o.get('farmName')} ({float(o.get('overlapAreaHa') or 0):.2f} ha)"
            for o in overlaps
        )
        findings.append(("SEVERE",
                         f"Overlaps {len(overlaps)} farm(s) by up to "
                         f"{max_ov:.2f} ha: {names}"))
    elif farm.get("overlaps") and max_ov >= MATERIAL_HA:
        names = ", ".join(
            f"{o.get('farmName')} ({float(o.get('overlapAreaHa') or 0):.3f} ha)"
            for o in overlaps
        )
        findings.append(("MATERIAL",
                         f"Overlaps {len(overlaps)} farm(s) by up to "
                         f"{max_ov:.3f} ha: {names}"))
    elif farm.get("overlaps") and max_ov > 0:
        names = ", ".join(
            f"{o.get('farmName')} ({float(o.get('overlapAreaHa') or 0):.4f} ha)"
            for o in overlaps
        )
        findings.append(("MINOR",
                         f"Sliver overlap with {names} - GPS drift on a "
                         f"shared edge."))

    if details.get("isUnusualShape"):
        findings.append(("SHAPE",
                         "Polygon is unusually irregular (elongated, spiky or "
                         "non-convex) for a farm boundary."))

    if details.get("materialAreaDifference"):
        pct = farm.get("area_diff_pct")
        try:
            pct_txt = f"{float(pct):.1f}%"
        except (TypeError, ValueError):
            pct_txt = "n/a"
        findings.append(("AREA",
                         f"Declared area differs from mapped area by "
                         f"{pct_txt} (declared "
                         f"{farm.get('declared_ha') or 0:.2f} ha, mapped "
                         f"{farm.get('calc_ha') or 0:.2f} ha)."))

    warn_txt = " ".join(details.get("warnings") or [])
    if "overlap check could not be completed" in warn_txt:
        findings.append(("UNCHECKED",
                         "Overlap check failed with a spatial query error, so "
                         "this farm was never actually checked."))

    if farm.get("plot_count") == 0:
        findings.append(("NO-PLOT",
                         "No plot/commodity row: the farm cannot be screened "
                         "until the record is completed."))

    return findings


# ── Data collection ─────────────────────────────────────────────────────────
FARM_SQL = """
SELECT f.id                                   AS farm_id,
       f.name                                 AS farm_name,
       f."createdAt"                          AS created_at,
       f."geometryStatus"::text               AS geom_status,
       COALESCE(f."overlapsExistingFarm",false) AS overlaps,
       f."areaDifferencePercent"              AS area_diff_pct,
       f."totalAreaHa"                        AS declared_ha,
       f."calculatedAreaHa"                   AS calc_ha,
       COALESCE(f."geometryValidationDetails",'{}'::jsonb) AS details,
       COALESCE(NULLIF(TRIM(fa."enumeratorName"),''),'(unattributed)') AS inspector,
       fa."farmerId"                          AS farmer_code,
       fa."firstName" || ' ' || COALESCE(fa."lastName",'') AS farmer_name,
       COALESCE(NULLIF(TRIM(fa.region),''),'(not recorded)')    AS county,
       COALESCE(NULLIF(TRIM(fa.district),''),'(not recorded)')  AS district,
       COALESCE(NULLIF(TRIM(f."cropType"),''),'(none)')           AS crop,
       (SELECT COUNT(*) FROM plot p WHERE p."farmId" = f.id)    AS plot_count
FROM farm f
JOIN farmer fa ON fa.id = f."farmerId"
ORDER BY inspector, f."createdAt"
"""


def gather(conn):
    """Reads every farm once, inside a read-only transaction, then rolls back."""
    snapshot = dt.datetime.now(dt.timezone.utc)
    rows = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("BEGIN READ ONLY")
        cur.execute(FARM_SQL)
        for r in cur.fetchall():
            rows.append(dict(r))
        cur.execute("SELECT current_setting('transaction_read_only') AS ro")
        ro = cur.fetchone()["ro"]
        cur.execute("ROLLBACK")
    if ro != "on":
        raise RuntimeError("refusing to continue: transaction was not read-only")
    return snapshot, rows


def build_findings(rows):
    """Applies classify() and returns a flat list of report lines."""
    out = []
    for r in rows:
        for sev, reason in classify(r):
            out.append({
                "inspector": r["inspector"],
                "severity": sev,
                "reason": reason,
                "action": ACTION[sev],
                "farm": r["farm_name"],
                "farmer": r["farmer_name"],
                "farmer_code": r["farmer_code"],
                "county": r["county"],
                "district": r["district"],
                "crop": r["crop"],
                "farm_id": r["farm_id"],
                "created": r["created_at"],
                "declared_ha": r["declared_ha"],
                "calc_ha": r["calc_ha"],
                "plot_count": r["plot_count"],
            })
    out.sort(key=lambda x: (x["inspector"].lower(),
                            SEVERITY_ORDER[x["severity"]],
                            x["farm"].lower()))
    return out


# ── PDF ─────────────────────────────────────────────────────────────────────
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle,
                                KeepTogether)

GREEN_DK = colors.HexColor("#14532d")
GREEN_LT = colors.HexColor("#f0fdf4")
GREEN_BAND = colors.HexColor("#dcfce7")
GREY = colors.HexColor("#6b7280")
GREY_LT = colors.HexColor("#f9fafb")
LINE = colors.HexColor("#e5e7eb")
RED = colors.HexColor("#b91c1c")
AMBER = colors.HexColor("#b45309")

PAGE = landscape(A4)
M, TOP, BOT = 30, 58, 34

_sev_colour = {
    "SEVERE": RED, "MATERIAL": AMBER, "SHAPE": AMBER,
    "AREA": AMBER, "NO-PLOT": GREY, "MINOR": GREY, "UNCHECKED": GREY,
}

_st = getSampleStyleSheet()
st_title = ParagraphStyle("t", parent=_st["Normal"], fontName="Helvetica-Bold",
                          fontSize=21, leading=25, textColor=GREEN_DK)
st_sub = ParagraphStyle("s", parent=_st["Normal"], fontName="Helvetica",
                        fontSize=9.5, leading=13, textColor=GREY)
st_h1 = ParagraphStyle("h1", parent=_st["Normal"], fontName="Helvetica-Bold",
                       fontSize=13, leading=17, textColor=GREEN_DK,
                       spaceBefore=6, spaceAfter=5)
st_h2 = ParagraphStyle("h2", parent=_st["Normal"], fontName="Helvetica-Bold",
                       fontSize=10, leading=13, textColor=GREEN_DK,
                       spaceBefore=4, spaceAfter=3)
st_body = ParagraphStyle("b", parent=_st["Normal"], fontName="Helvetica",
                         fontSize=8.5, leading=11.5, textColor=colors.black)
st_cell = ParagraphStyle("c", parent=_st["Normal"], fontName="Helvetica",
                         fontSize=6.6, leading=8.2)
st_cell_b = ParagraphStyle("cb", parent=_st["Normal"], fontName="Helvetica-Bold",
                           fontSize=6.6, leading=8.2)
st_cell_hd = ParagraphStyle("ch", parent=_st["Normal"], fontName="Helvetica-Bold",
                            fontSize=6.8, leading=8.4, textColor=colors.white)
st_kpi_n = ParagraphStyle("kn", parent=_st["Normal"], fontName="Helvetica-Bold",
                          fontSize=19, leading=21, textColor=GREEN_DK)
st_kpi_l = ParagraphStyle("kl", parent=_st["Normal"], fontName="Helvetica",
                          fontSize=7, leading=9, textColor=GREY)


def _p(txt, style=st_cell):
    return Paragraph("" if txt is None else str(txt), style)


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(GREY)
    canvas.drawString(M, 20, "LACRA CMIS — Farms requiring remap")
    canvas.drawRightString(PAGE[0] - M, 20, f"Page {doc.page}")
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.line(M, 28, PAGE[0] - M, 28)
    canvas.restoreState()


def _kpi_row(items):
    cells = [[_p(n, st_kpi_n), _p(l, st_kpi_l)] for n, l in items]
    t = Table([cells], colWidths=[(PAGE[0] - 2 * M) / len(items)] * len(items))
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("BACKGROUND", (0, 0), (-1, -1), GREEN_LT),
        ("LINEBELOW", (0, 0), (-1, -1), 1.1, GREEN_DK),
    ]))
    return t


def _summary_table(findings, all_farms):
    """One row per inspector: how many farms, split by severity."""
    by_insp = defaultdict(lambda: defaultdict(int))
    farms_by_insp = defaultdict(set)
    for f in findings:
        by_insp[f["inspector"]][f["severity"]] += 1
        farms_by_insp[f["inspector"]].add(f["farm_id"])
    total_by_insp = defaultdict(int)
    for r in all_farms:
        total_by_insp[r["inspector"]] += 1

    hdr = ["Inspector", "Mapped", "To fix", "Severe", "Material", "Shape",
           "Area", "No plot", "Minor", "Unchk"]
    keys = ["SEVERE", "MATERIAL", "SHAPE", "AREA", "NO-PLOT", "MINOR", "UNCHECKED"]
    rows = [[_p(h, st_cell_hd) for h in hdr]]
    for insp in sorted(by_insp, key=lambda i: (-len(farms_by_insp[i]), i.lower())):
        d = by_insp[insp]
        rows.append([
            _p(insp, st_cell_b), _p(total_by_insp[insp]), _p(len(farms_by_insp[insp])),
        ] + [_p(d.get(k, 0)) for k in keys])

    cw = [150, 46, 44, 44, 50, 40, 36, 44, 36, 40]
    t = Table(rows, colWidths=cw, repeatRows=1)
    t.setStyle(_std_table_style(len(rows)))
    return t


def _std_table_style(nrows, sev_col=None):
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), GREEN_DK),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for i in range(1, nrows):
        if i % 2 == 0:
            cmds.append(("BACKGROUND", (0, i), (-1, i), GREY_LT))
    if sev_col is not None:
        cmds.append(("BACKGROUND", (sev_col, 1), (sev_col, 1), GREEN_BAND))
    return TableStyle(cmds)


def _detail_table(rows_for_insp):
    """The farm-by-farm list for one inspector."""
    hdr = ["Farm", "Farmer", "County / District", "Crop", "Ha declared/mapped",
           "Severity", "What is wrong", "What to do"]
    data = [[_p(h, st_cell_hd) for h in hdr]]
    for r in rows_for_insp:
        try:
            ha = f"{float(r['declared_ha'] or 0):.2f} / {float(r['calc_ha'] or 0):.2f}"
        except (TypeError, ValueError):
            ha = "n/a"
        data.append([
            _p(r["farm"], st_cell_b),
            _p(r["farmer"]),
            _p(f"{r['county']} / {r['district']}"),
            _p(r["crop"]),
            _p(ha),
            _p(r["severity"], st_cell_b),
            _p(r["reason"]),
            _p(r["action"]),
        ])
    cw = [104, 74, 84, 44, 56, 50, 236, 156]
    t = Table(data, colWidths=cw, repeatRows=1)
    style = _std_table_style(len(data))
    # Colour the severity cell so the eye lands on SEVERE first.
    for i, r in enumerate(rows_for_insp, start=1):
        style.add("TEXTCOLOR", (5, i), (5, i), _sev_colour[r["severity"]])
    t.setStyle(style)
    return t


def build_pdf(path, snapshot, findings, all_farms):
    doc = BaseDocTemplate(path, pagesize=PAGE,
                          leftMargin=M, rightMargin=M,
                          topMargin=TOP, bottomMargin=BOT,
                          title="LACRA CMIS — Farms requiring remap")
    frame = Frame(M, BOT, PAGE[0] - 2 * M, PAGE[1] - TOP - BOT, id="f")
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=_footer)])

    story = []
    distinct = {f["farm_id"] for f in findings}
    sev_counts = defaultdict(int)
    for f in findings:
        sev_counts[f["severity"]] += 1

    story.append(_p("Farms requiring remap or correction", st_title))
    story.append(Spacer(1, 3))
    story.append(_p(
        f"Snapshot {snapshot.strftime('%d %b %Y %H:%M UTC')} · "
        f"{len(all_farms)} farms mapped · {len(distinct)} farms need action · "
        f"{len(findings)} findings · read-only extract", st_sub))
    story.append(Spacer(1, 9))

    story.append(_kpi_row([
        (len(all_farms), "FARMS MAPPED"),
        (len(distinct), "FARMS NEEDING ACTION"),
        (sev_counts["SEVERE"], "SEVERE (BOTH PARTIES)"),
        (sev_counts["MATERIAL"], "MATERIAL OVERLAP"),
        (sev_counts["MINOR"], "MINOR SLIVER / DRIFT"),
        (sev_counts["SHAPE"] + sev_counts["AREA"], "SHAPE OR AREA"),
        (sev_counts["NO-PLOT"], "NO PLOT ROW"),
    ]))
    story.append(Spacer(1, 11))

    story.append(_p("How to read this", st_h1))
    story.append(_p(
        "Every line below is taken from the geometry validation the API stored "
        "when the farm was saved: <b>geometryStatus</b>, "
        "<b>overlapsExistingFarm</b>, <b>geometryValidationDetails</b> "
        "(warnings, overlappingFarms, isUnusualShape, materialAreaDifference) "
        "and <b>areaDifferencePercent</b>. A farm appears only if one of those "
        "flags it; nothing is inferred. Overlap severity is set by the size of "
        "the overlap, because that decides the remedy — a sub-100 m² sliver is "
        "GPS drift on a shared edge, while a hectare-scale overlap means two "
        "people mapped the same ground.", st_body))
    story.append(Spacer(1, 5))
    story.append(_p(
        "<b>SEVERE</b> ≥0.5 ha — revisit both parcels together; do not edit one "
        "polygon until the split is agreed. "
        "<b>MATERIAL</b> 0.01–0.5 ha — re-walk and trim the boundary. "
        "<b>MINOR</b> &lt;0.01 ha — re-walk the shared edge (drift, not a "
        "dispute). <b>SHAPE</b> — re-draw: edge mis-tapped or dragged across "
        "the parcel. <b>AREA</b> — declared area does not match the polygon. "
        "<b>NO-PLOT</b> — no commodity row, so the farm cannot be screened. "
        "<b>UNCHECKED</b> — the overlap check errored, so it was never checked.",
        st_body))
    story.append(Spacer(1, 11))

    story.append(_p("1. Summary by inspector", st_h1))
    story.append(_summary_table(findings, all_farms))
    story.append(Spacer(1, 4))
    story.append(_p(
        "\u201cMapped\u201d is every farm attributed to that inspector; "
        "\u201cTo fix\u201d counts distinct farms with at least one finding, so "
        "it can be lower than the sum of the columns. Severity columns count "
        "findings, not farms.", st_sub))
    story.append(Spacer(1, 12))

    story.append(_p("2. Farm-by-farm worklist", st_h1))
    story.append(_p(
        "Grouped by inspector. Farms are ordered worst-first within each "
        "inspector so the list can be worked top-down.", st_sub))
    story.append(Spacer(1, 5))

    by_insp = defaultdict(list)
    for f in findings:
        by_insp[f["inspector"]].append(f)

    for insp in sorted(by_insp, key=lambda i: (-len({f["farm_id"] for f in by_insp[i]}), i.lower())):
        rows_i = by_insp[insp]
        n_farms = len({f["farm_id"] for f in rows_i})
        head = Paragraph(
            f"{insp} &nbsp;—&nbsp; {n_farms} farm(s) to revisit, "
            f"{len(rows_i)} finding(s)", st_h2)
        block = [head, Spacer(1, 2), _detail_table(rows_i), Spacer(1, 10)]
        story.append(KeepTogether(block[:2]))
        story.append(_detail_table(rows_i))
        story.append(Spacer(1, 10))

    doc.build(story)


# ── XLSX ────────────────────────────────────────────────────────────────────
def build_xlsx(path, snapshot, findings, all_farms):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    hdr_fill = PatternFill("solid", fgColor="14532D")
    hdr_font = Font(bold=True, color="FFFFFF", size=9)
    thin = Side(style="thin", color="E5E7EB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    band = PatternFill("solid", fgColor="F9FAFB")

    wb = Workbook()

    # Sheet 1 — the worklist
    ws = wb.active
    ws.title = "Worklist"
    cols = ["Inspector", "Severity", "Farm", "Farmer", "Farmer code",
            "County", "District", "Crop", "Ha declared", "Ha mapped",
            "Plot rows", "What is wrong", "What to do", "Farm ID", "Mapped on"]
    ws.append(cols)
    for c in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for f in findings:
        ws.append([
            f["inspector"], f["severity"], f["farm"], f["farmer"],
            f["farmer_code"], f["county"], f["district"], f["crop"],
            f["declared_ha"], f["calc_ha"], f["plot_count"],
            f["reason"], f["action"], f["farm_id"],
            f["created"].strftime("%Y-%m-%d") if f["created"] else "",
        ])
    widths = [22, 10, 28, 22, 14, 14, 16, 14, 11, 11, 9, 58, 52, 38, 11]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ws.max_row}"

    # Sheet 2 — per inspector summary
    ws2 = wb.create_sheet("By inspector")
    by_insp = defaultdict(lambda: defaultdict(int))
    farms_by_insp = defaultdict(set)
    for f in findings:
        by_insp[f["inspector"]][f["severity"]] += 1
        farms_by_insp[f["inspector"]].add(f["farm_id"])
    total_by_insp = defaultdict(int)
    for r in all_farms:
        total_by_insp[r["inspector"]] += 1

    h2 = ["Inspector", "Farms mapped", "Farms to fix", "Severe", "Material",
          "Shape", "Area", "No plot", "Minor", "Unchecked"]
    ws2.append(h2)
    for c in range(1, len(h2) + 1):
        cell = ws2.cell(row=1, column=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
    keys = ["SEVERE", "MATERIAL", "SHAPE", "AREA", "NO-PLOT", "MINOR", "UNCHECKED"]
    for insp in sorted(by_insp, key=lambda i: (-len(farms_by_insp[i]), i.lower())):
        ws2.append([insp, total_by_insp[insp], len(farms_by_insp[insp])]
                   + [by_insp[insp].get(k, 0) for k in keys])
    for i, w in enumerate([26, 13, 12, 9, 10, 8, 7, 9, 8, 10], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "A2"

    # Sheet 3 — method / provenance
    ws3 = wb.create_sheet("Method")
    ws3.append(["Field", "Value"])
    ws3.cell(row=1, column=1).fill = hdr_fill
    ws3.cell(row=1, column=1).font = hdr_font
    ws3.cell(row=1, column=2).fill = hdr_fill
    ws3.cell(row=1, column=2).font = hdr_font
    meta = [
        ("Snapshot (UTC)", snapshot.strftime("%Y-%m-%d %H:%M:%S")),
        ("Farms mapped", len(all_farms)),
        ("Farms needing action", len({f["farm_id"] for f in findings})),
        ("Total findings", len(findings)),
        ("Source", "Production CMIS database, read-only transaction"),
        ("Columns used", "geometryStatus, overlapsExistingFarm, "
                         "geometryValidationDetails, areaDifferencePercent, "
                         "totalAreaHa, calculatedAreaHa, plot rows"),
        ("Severity rule", "Overlap size: SEVERE >=0.5 ha, MATERIAL 0.01-0.5 ha, "
                          "MINOR <0.01 ha"),
        ("Not included", "Farms with no geometry flag at all (they are Valid)"),
        ("Contains", "Farmer names - internal use only, not for publication"),
    ]
    for k, v in meta:
        ws3.append([k, v])
    ws3.column_dimensions["A"].width = 26
    ws3.column_dimensions["B"].width = 92
    for row in ws3.iter_rows(min_row=2):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    wb.save(path)


# ── Entry point ─────────────────────────────────────────────────────────────
def main():
    env = load_env()
    conn = connect(env)
    try:
        snapshot, rows = gather(conn)
    finally:
        conn.close()

    findings = build_findings(rows)
    if not findings:
        print("No farms currently require remapping. Nothing to report.")
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = snapshot.strftime("%Y-%m-%d")
    pdf_path = os.path.join(OUT_DIR, f"LACRA_Farms_To_Remap_{stamp}.pdf")
    xlsx_path = os.path.join(OUT_DIR, f"LACRA_Farms_To_Remap_{stamp}.xlsx")

    build_pdf(pdf_path, snapshot, findings, rows)
    build_xlsx(xlsx_path, snapshot, findings, rows)

    distinct = {f["farm_id"] for f in findings}
    sev = defaultdict(int)
    for f in findings:
        sev[f["severity"]] += 1

    print(f"Snapshot (UTC)      {snapshot.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Farms mapped        {len(rows)}")
    print(f"Farms to fix        {len(distinct)}")
    print(f"Total findings      {len(findings)}")
    for k in ["SEVERE", "MATERIAL", "MINOR", "SHAPE", "AREA", "NO-PLOT", "UNCHECKED"]:
        print(f"  {k:<12}        {sev[k]}")
    print(f"PDF                 {pdf_path}")
    print(f"XLSX                {xlsx_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
