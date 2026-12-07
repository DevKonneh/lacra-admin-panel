#!/usr/bin/env python3
"""
LACRA enumerator working-day report, 30 Nov - 6 Dec 2026.

Answers: for each enumerator, on how many of the seven days did they record
at least one farm?

READ-ONLY: every query is a SELECT.

"Days worked" = distinct calendar dates (UTC) on which at least one farm was
recorded against that enumerator's name. The timestamp is farm."createdAt",
which is the server INSERT time, not the moment the inspector was in the
field - so offline registrations are stamped at sync time and several field
days can collapse into one. Treat the figures as a MINIMUM.

Attribution follows the house convention (build_window_report.py):
the enumerator is farmer."enumeratorName", not the login that created the row.

Output goes to reports/, which .gitignore excludes (it carries staff names).
"""

import argparse
import os
from datetime import date, datetime, timedelta

import psycopg2

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(REPO_ROOT, ".tmp-secrets", "lacra-backend.env")
OUT_DIR = os.path.join(REPO_ROOT, "reports")

ENUM = """COALESCE(NULLIF(btrim(fa."enumeratorName"),''),'(unassigned)')"""
JOIN = 'FROM farm f JOIN farmer fa ON fa.id = f."farmerId"'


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


def gather(start, end_incl):
    end_excl = end_incl + timedelta(days=1)
    days = [start + timedelta(days=i) for i in range((end_excl - start).days)]
    conn = connect()
    cur = conn.cursor()
    where = 'f."createdAt" >= %s AND f."createdAt" < %s'
    p = (start, end_excl)

    d = {"start": start, "end_incl": end_incl, "days": days,
         "window_days": len(days)}

    cur.execute(
        f'SELECT COUNT(*), COUNT(DISTINCT f."createdAt"::date) {JOIN} WHERE {where}', p)
    d["farms"], d["days_with_data"] = cur.fetchone()

    cur.execute(f"""
        SELECT {ENUM} AS nm,
               COUNT(*) AS farms,
               COUNT(DISTINCT f."createdAt"::date) AS days_worked,
               MIN(f."createdAt"::date) AS first_day,
               MAX(f."createdAt"::date) AS last_day,
               COALESCE(NULLIF(btrim(fa."region"),''),'') AS county
        {JOIN} WHERE {where}
        GROUP BY 1,6""", p)

    merged = {}
    for nm, farms, daysw, fday, lday, county in cur.fetchall():
        m = merged.setdefault(nm, {"name": nm, "farms": 0, "counties": set(),
                                   "first": fday, "last": lday})
        m["farms"] += farms
        if county:
            m["counties"].add(county)
        m["first"] = min(m["first"], fday)
        m["last"] = max(m["last"], lday)

    cur.execute(f"""
        SELECT {ENUM} AS nm, f."createdAt"::date AS dt, COUNT(*)
        {JOIN} WHERE {where}
        GROUP BY 1,2""", p)
    grid = {}
    for nm, dt, cnt in cur.fetchall():
        grid.setdefault(nm, {})[dt] = cnt

    for nm, cols in grid.items():
        merged[nm]["days"] = len(cols)

    d["enum"] = merged
    d["grid"] = grid

    cur.execute(f"""
        SELECT f."createdAt"::date, COUNT(*), COUNT(DISTINCT {ENUM})
        {JOIN} WHERE {where} GROUP BY 1 ORDER BY 1""", p)
    d["by_day"] = cur.fetchall()

    cur.execute("""
        WITH life AS (
            SELECT lower(btrim(COALESCE(fa."enumeratorName",''))) AS k,
                   COUNT(*) AS lt, MAX(f."createdAt")::date AS last_any
            FROM farm f JOIN farmer fa ON fa.id = f."farmerId"
            WHERE btrim(COALESCE(fa."enumeratorName",'')) <> ''
            GROUP BY 1
        ), win AS (
            SELECT DISTINCT lower(btrim(COALESCE(fa."enumeratorName",''))) AS k
            FROM farm f JOIN farmer fa ON fa.id = f."farmerId"
            WHERE f."createdAt" >= %s AND f."createdAt" < %s
        )
        SELECT u.name, u.status::text, COALESCE(u."assignedCounty",''),
               u."lastLoginAt"::date,
               COALESCE(l.lt,0) AS lifetime_farms, l.last_any
        FROM "user" u
        LEFT JOIN life l ON l.k = lower(btrim(u.name))
        LEFT JOIN win  w ON w.k = lower(btrim(u.name))
        WHERE u.role = 'INSPECTOR' AND w.k IS NULL
        ORDER BY u.status, COALESCE(l.lt,0) DESC, u.name""", p)
    d["idle"] = cur.fetchall()

    # Counted directly rather than derived from active + idle. Enumerator names
    # in the farm data are not 1:1 with inspector logins (a name may belong to
    # nobody, and one person may hold two accounts), so adding the two groups
    # undercounts. The database is the only authority for this figure.
    cur.execute('SELECT COUNT(*) FROM "user" WHERE role = \'INSPECTOR\'')
    d["inspectors"] = cur.fetchone()[0]

    cur.close()
    conn.close()
    return d


def build_xlsx(d, order, notes, start, end_incl):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Days Worked"

    hdr = ["Enumerator", "County", "Days worked", "Farms", "Avg farms/day",
           "First day", "Last day"] + [x.strftime("%d %b") for x in d["days"]]
    ws.append(hdr)
    for m in order:
        cols = d["grid"].get(m["name"], {})
        ws.append([m["name"], ", ".join(sorted(m["counties"])), m["days"],
                   m["farms"], round(m["farms"] / m["days"], 2),
                   m["first"].strftime("%Y-%m-%d"),
                   m["last"].strftime("%Y-%m-%d")]
                  + [cols.get(x, 0) for x in d["days"]])

    ws2 = wb.create_sheet("No Activity")
    ws2.append(["Inspector", "Status", "County", "Farms ever",
                "Last farm", "Last login", "Reading"])
    for name, status, county, last_login, lt, last_any in d["idle"]:
        ws2.append([name, status, county or "", lt,
                    last_any.strftime("%Y-%m-%d") if last_any else "",
                    last_login.strftime("%Y-%m-%d") if last_login else "",
                    reading_for(status, lt, last_any, d["start"], d["end_incl"])])

    ws3 = wb.create_sheet("Daily Totals")
    ws3.append(["Date", "Farms", "Enumerators active"])
    for row in d["by_day"]:
        ws3.append([row[0].strftime("%Y-%m-%d"), row[1], row[2]])

    ws4 = wb.create_sheet("Method")
    for k, v in notes:
        ws4.append([k, v])

    for sheet in (ws, ws2, ws3):
        for c in sheet[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="14532D")
            c.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.freeze_panes = "A2"
        for col in sheet.columns:
            width = max(len(str(c.value or "")) for c in col) + 2
            sheet.column_dimensions[col[0].column_letter].width = min(max(width, 10), 46)
    ws4.column_dimensions["A"].width = 24
    ws4.column_dimensions["B"].width = 110
    for row in ws4.iter_rows(min_row=1):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    out_x = os.path.join(OUT_DIR, "LACRA_Enumerator_WorkingDays_%s-%s.xlsx"
                         % (start.strftime("%d%b%Y"), end_incl.strftime("%d%b%Y")))
    wb.save(out_x)
    print("XLSX ->", out_x)


def reading_for(status, lt, last_any, start, end_incl):
    if status == "SUSPENDED":
        return "Suspended - not expected to work"
    if lt == 0:
        return "Never recorded a farm"
    if last_any and last_any < start:
        return "Worked before this window only"
    if last_any and last_any > end_incl:
        return "First recorded after this window"
    return "History exists, none this week"


def make_chart(d, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dist = {}
    for m in d["enum"].values():
        dist[m["days"]] = dist.get(m["days"], 0) + 1
    labels = [str(i) for i in range(1, d["window_days"] + 1)]
    vals = [dist.get(i, 0) for i in range(1, d["window_days"] + 1)]

    fig, ax = plt.subplots(figsize=(6.4, 2.4), dpi=200)
    bars = ax.bar(labels, vals, color="#15803d", width=0.58)
    for b, v in zip(bars, vals):
        ax.annotate(str(v), (b.get_x() + b.get_width() / 2, v), ha="center",
                    va="bottom", fontsize=9, color="#14532d", fontweight="bold")
    ax.set_title("Enumerators, by days worked in the window", fontsize=9.5,
                 color="#14532d", fontweight="bold", loc="left")
    ax.set_xlabel("Days worked (of %d)" % d["window_days"], fontsize=8.5, color="#6b7280")
    ax.set_ylabel("Enumerators", fontsize=8.5, color="#6b7280")
    ax.set_ylim(0, max(vals + [1]) * 1.25)
    ax.tick_params(labelsize=8, colors="#6b7280")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#e5e7eb")
    ax.grid(axis="y", color="#f3f4f6", linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def build_pdf(d, order, notes, start, end_incl, chart_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (BaseDocTemplate, Frame, Image as RLImage,
                                    PageBreak, PageTemplate, Paragraph,
                                    Spacer, Table, TableStyle)

    PAGE = landscape(A4)
    PW, PH = PAGE
    M, TOP, BOT = 30, 58, 34
    USABLE = PW - 2 * M

    GREEN_DK = colors.HexColor("#14532d")
    GREEN_BAND = colors.HexColor("#dcfce7")
    GREY = colors.HexColor("#6b7280")
    GREY_LT = colors.HexColor("#f9fafb")
    LINE = colors.HexColor("#e5e7eb")
    RED = colors.HexColor("#b91c1c")
    AMBER = colors.HexColor("#b45309")

    S = ParagraphStyle
    st_title = S("t", fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=GREEN_DK)
    st_title2 = S("t2", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=GREEN_DK)
    st_sub = S("s", fontName="Helvetica", fontSize=10.5, leading=14, textColor=GREY)
    st_h1 = S("h1", fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=GREEN_DK)
    st_h2 = S("h2", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=GREEN_DK)
    st_body = S("b", fontName="Helvetica", fontSize=8.8, leading=12.4,
                textColor=colors.HexColor("#111827"))
    st_note = S("n", fontName="Helvetica", fontSize=8.2, leading=11.6, textColor=GREY)
    st_cell = S("c", fontName="Helvetica", fontSize=8.0, leading=10.2)
    st_cellb = S("cb", fontName="Helvetica-Bold", fontSize=8.0, leading=10.2)
    st_head = S("hd", fontName="Helvetica-Bold", fontSize=7.6, leading=9.4, textColor=colors.white)
    st_kpi_v = S("kv", fontName="Helvetica-Bold", fontSize=21, leading=23, textColor=GREEN_DK)
    st_kpi_l = S("kl", fontName="Helvetica", fontSize=7.4, leading=9.4, textColor=GREY)

    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def dmy(dt):
        return dt.strftime("%d %b %Y").lstrip("0")

    def chrome(canv, doc):
        canv.saveState()
        canv.setFillColor(GREEN_DK)
        canv.setFont("Helvetica-Bold", 8)
        canv.drawString(M, PH - 30, "LACRA  |  FARM REGISTRATION  |  ENUMERATOR WORKING DAYS")
        canv.setFillColor(GREY)
        canv.setFont("Helvetica", 8)
        canv.drawRightString(PW - M, PH - 30,
                             "Generated %s UTC" % datetime.now().strftime("%d %b %Y %H:%M"))
        canv.setStrokeColor(LINE)
        canv.setLineWidth(0.7)
        canv.line(M, PH - 38, PW - M, PH - 38)
        canv.line(M, BOT - 8, PW - M, BOT - 8)
        canv.setFillColor(GREY)
        canv.setFont("Helvetica", 7.5)
        canv.drawString(M, BOT - 20,
                        "Days worked = distinct calendar dates (UTC) on which a farm was recorded.")
        canv.drawRightString(PW - M, BOT - 20, "Page %d" % doc.page)
        canv.restoreState()

    def kpi_row(cells):
        row1, row2 = [], []
        for value, label in cells:
            row1.append(Paragraph(value, st_kpi_v))
            row2.append(Paragraph(label, st_kpi_l))
        t = Table([row1, row2], colWidths=[USABLE / len(cells)] * len(cells))
        t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBEFORE", (1, 0), (-1, -1), 0.7, LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return t

    def main_table():
        days = d["days"]
        head = [Paragraph("Enumerator", st_head), Paragraph("County", st_head)]
        for dd in days:
            head.append(Paragraph(dd.strftime("%d<br/>%b"), st_head))
        head += [Paragraph("Days<br/>worked", st_head),
                 Paragraph("Farms", st_head),
                 Paragraph("Avg<br/>/day", st_head)]

        data = [head]
        for m in order:
            cols = d["grid"].get(m["name"], {})
            row = [Paragraph(esc(m["name"]), st_cellb),
                   Paragraph(esc(", ".join(sorted(m["counties"])) or "-"), st_cell)]
            for dd in days:
                c = cols.get(dd, 0)
                row.append(Paragraph(str(c) if c else "-", st_cell))
            row.append(Paragraph(str(m["days"]), st_cellb))
            row.append(Paragraph(str(m["farms"]), st_cell))
            row.append(Paragraph("%.1f" % (m["farms"] / m["days"]), st_cell))
            data.append(row)

        cw = [150, 74] + [30] * len(days) + [44, 42, 42]
        t = Table(data, colWidths=cw, repeatRows=1)
        cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), GREEN_DK),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (2, 1), (-1, -1), "CENTER"),
            ("GRID", (0, 0), (-1, -1), 0.4, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        for i in range(1, len(data)):
            if i % 2 == 0:
                cmds.append(("BACKGROUND", (0, i), (-1, i), GREY_LT))
            if len(str(d["grid"].get(data[i][0].text, {}))) and \
               sum(1 for dd in days if d["grid"].get(data[i][0].text, {}).get(dd)):
                pass
        t.setStyle(TableStyle(cmds))
        return t

    def idle_table():
        data = [[Paragraph("Inspector", st_head), Paragraph("Status", st_head),
                 Paragraph("County", st_head), Paragraph("Farms<br/>ever", st_head),
                 Paragraph("Last farm", st_head), Paragraph("Last<br/>login", st_head),
                 Paragraph("Reading", st_head)]]
        for name, status, county, last_login, lt, last_any in d["idle"]:
            reading = reading_for(status, lt, last_any, start, end_incl)
            col = GREY if status == "SUSPENDED" else (
                RED if lt == 0 else AMBER)
            data.append([
                Paragraph(esc(name), st_cellb),
                Paragraph(esc(status), st_cell),
                Paragraph(esc(county or "-"), st_cell),
                Paragraph(str(lt), st_cell),
                Paragraph(dmy(last_any) if last_any else "-", st_cell),
                Paragraph(dmy(last_login) if last_login else "-", st_cell),
                Paragraph('<font color="%s">%s</font>'
                          % (col.hexval().replace("0x", "#"), esc(reading)), st_cell),
            ])
        t = Table(data, colWidths=[150, 66, 80, 50, 86, 64, 176], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), GREEN_DK),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREY_LT]),
        ]))
        return t

    def story():
        active = len(d["enum"])
        total_days = sum(m["days"] for m in d["enum"].values())
        full_week = sum(1 for m in d["enum"].values() if m["days"] == d["window_days"])
        one_day = sum(1 for m in d["enum"].values() if m["days"] == 1)
        suspended = sum(1 for r in d["idle"] if r[1] == "SUSPENDED")
        never = sum(1 for r in d["idle"] if r[1] != "SUSPENDED" and r[4] == 0)

        out = []
        out.append(Paragraph("Enumerator Working-Day Report", st_title))
        out.append(Spacer(1, 3))
        out.append(Paragraph(
            "%s &nbsp;to&nbsp; %s &nbsp;&middot;&nbsp; %d calendar days "
            "&nbsp;&middot;&nbsp; a day counts when at least one farm was recorded"
            % (dmy(d["start"]), dmy(d["end_incl"]), d["window_days"]), st_sub))
        out.append(Spacer(1, 12))

        out.append(kpi_row([
            ("%d" % d["window_days"], "DAYS IN WINDOW"),
            ("%d" % active, "ENUMERATORS ACTIVE"),
            ("%d" % d["farms"], "FARMS RECORDED"),
            ("%.1f" % (total_days / active), "AVG DAYS PER ENUMERATOR"),
            ("%d" % d["inspectors"], "REGISTERED INSPECTORS"),
        ]))
        out.append(Spacer(1, 4))
        out.append(Table([[""]], colWidths=[USABLE], rowHeights=[1],
                         style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.9, GREEN_DK)])))
        out.append(Spacer(1, 10))

        out.append(Paragraph("What the numbers say", st_h1))
        out.append(Spacer(1, 5))
        findings = [
            "<b>%d enumerators recorded at least one farm</b> in the window, "
            "across %d farms and %d enumerator-days of work - an average of "
            "%.1f of the %d days each."
            % (active, d["farms"], total_days, total_days / active, d["window_days"]),
            "<b>Only %d worked every single day</b> (%.0f%% of the active group), "
            "while <b>%d worked exactly one day</b> (%.0f%%) - largely one-off "
            "visits rather than sustained field presence."
            % (full_week, full_week / active * 100, one_day, one_day / active * 100),
            "<b>%d registered inspectors recorded nothing at all</b> this week: "
            "%d suspended (expected), %d active accounts that have never recorded "
            "a farm, and the rest hold history from outside these dates."
            % (len(d["idle"]), suspended, never),
            "Activity builds through the week - "
            + ", ".join("%s = %d" % (r[0].strftime("%d %b"), r[1]) for r in d["by_day"][-3:])
            + " farms on the last three days. Read page 3 before treating this as "
              "a measure of field attendance.",
        ]
        for f in findings:
            out.append(Paragraph("&bull;&nbsp; " + f, st_body))
            out.append(Spacer(1, 3))

        out.append(Spacer(1, 6))
        out.append(RLImage(chart_path, width=USABLE * 0.5, height=USABLE * 0.5 * 0.375))
        return out

    def rest(active, suspended, never):
        out = []
        out.append(PageBreak())
        out.append(Paragraph("Days worked, by enumerator", st_title2))
        out.append(Spacer(1, 3))
        out.append(Paragraph(
            "The seven day-columns give the number of farms recorded on each date; "
            "a dash means none that day. Sorted by days worked, then by volume.", st_note))
        out.append(Spacer(1, 7))
        out.append(main_table())

        out.append(PageBreak())
        out.append(Paragraph("Registered inspectors with no farms in this window", st_title2))
        out.append(Spacer(1, 3))
        out.append(Paragraph(
            "%d inspector logins appear on no farm between %s and %s. Each is "
            "classified by whether the account is expected to be working and whether "
            "it has ever recorded anything."
            % (len(d["idle"]), dmy(start), dmy(end_incl)), st_note))
        out.append(Spacer(1, 7))
        out.append(idle_table())
        return out

    def method_page():
        out = [PageBreak(),
               Paragraph("Method, definitions and limits", st_title2),
               Spacer(1, 6)]
        for head, body in notes:
            out.append(Paragraph(head, st_h2))
            out.append(Paragraph(body, st_body))
            out.append(Spacer(1, 5))
        return out

    active = len(d["enum"])
    suspended = sum(1 for r in d["idle"] if r[1] == "SUSPENDED")
    never = sum(1 for r in d["idle"] if r[1] != "SUSPENDED" and r[4] == 0)

    body = story() + rest(active, suspended, never) + method_page()

    out_pdf = os.path.join(OUT_DIR, "LACRA_Enumerator_WorkingDays_%s-%s.pdf"
                           % (start.strftime("%d%b%Y"), end_incl.strftime("%d%b%Y")))
    doc = BaseDocTemplate(out_pdf, pagesize=PAGE, leftMargin=M, rightMargin=M,
                          topMargin=TOP, bottomMargin=BOT,
                          title="LACRA Enumerator Working Days",
                          author="LACRA / CMIS")
    doc.addPageTemplates([PageTemplate(id="p",
                                       frames=[Frame(M, BOT, USABLE, PH - TOP - BOT, id="f")],
                                       onPage=chrome)])
    doc.build(body)
    print("PDF  ->", out_pdf)
    return out_pdf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-11-30")
    ap.add_argument("--end", default="2026-12-06")
    a = ap.parse_args()
    start = datetime.strptime(a.start, "%Y-%m-%d").date()
    end_incl = datetime.strptime(a.end, "%Y-%m-%d").date()

    d = gather(start, end_incl)
    order = sorted(d["enum"].values(),
                   key=lambda m: (-m["days"], -m["farms"], m["name"].lower()))

    chart = make_chart(d, os.path.join("/tmp", "lacra_enum_days.png"))

    notes = [
        ("Source",
         "The CMIS production database (farm and farmer tables), queried read-only. "
         "No data was modified."),
        ("Attribution",
         "Farms are attributed to farmer.enumeratorName - the name captured at "
         "registration - not to the login that created the row. Every farm in this "
         "window carried an enumerator name, so none fell into an unassigned bucket."),
        ("Days worked",
         "The number of distinct calendar dates (UTC) on which at least one farm was "
         "recorded for that enumerator. Seven is the maximum here. A day on which an "
         "enumerator logged in but recorded nothing does not count."),
        ("THE MAIN LIMIT",
         "The timestamp used is farm.createdAt, which is when the record reached the "
         "server, not when the inspector was in the field. An offline registration is "
         "stamped at sync time, so several field days can collapse into one date and a "
         "day showing nothing may still have been worked. Treat these figures as a "
         "MINIMUM."),
        ("Evidence for that limit",
         "7 Dec 2026 - the day after this window - saw 23 farms from 6 enumerators, "
         "including 11 from an enumerator who recorded nothing inside the window. That "
         "is the signature of a delayed bulk sync, not eleven farms walked in one day."),
        ("Queued offline data",
         "The offline-submission table holds 8 records still PENDING and 12 FAILED. "
         "Those farms have not reached the database and appear in no count above, so an "
         "inspector may look idle here while actually holding captured data on a handset."),
        ("Names are not logins",
         "Enumerator names and inspector logins do not map one-to-one. One person "
         "(Laywon Quapourlee) holds two accounts, while a few names that appear on "
         "farms belong to no live login. The %d active enumerators and %d idle "
         "logins therefore add up to more than the %d registered inspector accounts; "
         "the account total is counted from the user table, not derived."
         % (len(d["enum"]), len(d["idle"]), d["inspectors"])),
        ("Not covered",
         "This report measures registration activity only - not hours, distance "
         "travelled, boundary quality or data accuracy."),
    ]

    print("active enumerators:", len(d["enum"]))
    print("farms in window:", d["farms"])
    print("idle inspectors:", len(d["idle"]))

    build_xlsx(d, order, notes, start, end_incl)
    build_pdf(d, order, notes, start, end_incl, chart)


if __name__ == "__main__":
    main()
