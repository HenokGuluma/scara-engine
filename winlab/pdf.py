"""Win Lab PDF: the strongest pattern first, in plain words; evidence after."""
import datetime as dt
import json
import time
from xml.sax.saxutils import escape

from core.fonts import BOLD, REG
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, MUTED, LINE, SOFT = (colors.HexColor(c) for c in ("#1F2328", "#5B6470", "#D8DDE3", "#F3F5F8"))
VERDICT = {"Worth exploring": ("#1F7A4D", "#E6F4EC"), "Watch": ("#9A6700", "#FFF5DB"), "Likely noise": ("#5B6470", "#F1F2F4")}
ss = getSampleStyleSheet()
for _st in ss.byName.values():
    if hasattr(_st, "fontName"):
        _st.fontName = BOLD if "Bold" in _st.fontName else REG
KICK = ParagraphStyle("k", parent=ss["Normal"], fontSize=8.5, textColor=MUTED, spaceAfter=4)
TITLE = ParagraphStyle("t", parent=ss["Title"], fontName=BOLD, fontSize=20, leading=24, alignment=0, textColor=INK, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName=BOLD, fontSize=12.5, textColor=INK, spaceBefore=11, spaceAfter=4)
BODY = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.6, leading=13.2, textColor=INK)
BIG = ParagraphStyle("big", parent=BODY, fontSize=12, leading=16.5)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.2, leading=11, textColor=MUTED)
CELL = ParagraphStyle("c", parent=BODY, fontSize=8.5, leading=11)


def _e(x):
    return escape(str(x if x is not None else ""))


def _box(flow, bg, border=None):
    t = Table([[flow]], colWidths=[174 * mm])
    st = [("BACKGROUND", (0, 0), (-1, -1), bg)] + [(k, (0, 0), (-1, -1), 9) for k in
                                                   ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING")]
    if border:
        st.append(("LINEBEFORE", (0, 0), (0, -1), 3, border))
    t.setStyle(TableStyle(st))
    return t


def _table(rows, widths):
    t = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), BOLD, 8), ("FONT", (0, 1), (-1, -1), REG, 8),
                           ("TEXTCOLOR", (0, 0), (-1, 0), MUTED), ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
                           ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _footer(c, doc):
    c.saveState()
    c.setFont(REG, 7.5)
    c.setFillColor(MUTED)
    c.drawString(18 * mm, 10 * mm, "SCARA Win Lab · patterns in public data; wallets are pseudonymous and never identified")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    c.restoreState()


def build(con, path, days=4, sample=False):
    since = time.time() - days * 86400
    hrow = con.execute("SELECT data FROM hypotheses WHERE ts>=? ORDER BY ts DESC LIMIT 1", (since,)).fetchone()
    hyps = json.loads(hrow["data"]) if hrow else []
    order = {"Worth exploring": 0, "Watch": 1, "Likely noise": 2}
    hyps.sort(key=lambda h: (order.get(h.get("verdict"), 3), -(h.get("confidence") or 0)))
    pats, seen = [], set()
    for r in con.execute("SELECT * FROM patterns WHERE ts>=? ORDER BY strength DESC", (since,)):
        if r["title"] not in seen:
            seen.add(r["title"])
            pats.append(r)
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm,
                            bottomMargin=16 * mm, title="SCARA Win Lab report")
    s = [Paragraph(f"SCARA WIN LAB · {dt.date.today():%A %d %B %Y}".upper() + (" · SAMPLE" if sample else ""), KICK)]

    # 1. Headline
    if hyps:
        h = hyps[0]
        s.append(Paragraph(_e(h.get("title")), TITLE))
        s.append(_box(Paragraph(_e(h.get("pattern_plain")), BIG), SOFT))
        s.append(Spacer(1, 7))
        fg, bg = VERDICT.get(h.get("verdict"), VERDICT["Watch"])
        s.append(_box(Paragraph(f"<font color='{fg}'><b>{_e(h.get('verdict'))}</b></font> · "
                                f"{_e(h.get('luck_or_edge'))} · confidence {float(h.get('confidence') or 0):.0%}<br/>"
                                f"<b>How a small player could use it:</b> {_e(h.get('how_to_use'))}", BODY),
                      colors.HexColor(bg), colors.HexColor(fg)))
        rows = [("Evidence", h.get("evidence")), ("Likely mechanism", h.get("mechanism")),
                ("Legal for you to replicate?", "Yes" if h.get("replicable_legally") else "No / unclear"),
                ("Cheapest test", h.get("cheapest_test")), ("Related SCARA ground", h.get("related_scara_ground"))]
        s.append(Spacer(1, 6))
        t = Table([[Paragraph(_e(k), ParagraphStyle("kk", parent=CELL, textColor=MUTED)), Paragraph(_e(v), CELL)]
                   for k, v in rows if v], colWidths=[42 * mm, 132 * mm])
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        s.append(t)
    else:
        s.append(Paragraph("No strong pattern yet", TITLE))
        s.append(_box(Paragraph("The lab is still building its dataset. New tokens need 7 days before they can be "
                                "labelled winner or loser, and patterns need enough examples to beat luck. Expect "
                                "the first real patterns after about 2–3 weeks of running.", BODY), SOFT))

    # 2. Other hypotheses
    if len(hyps) > 1:
        blk = [Paragraph("Other hypotheses", H2)]
        for h in hyps[1:]:
            fg = VERDICT.get(h.get("verdict"), VERDICT["Watch"])[0]
            blk.append(Paragraph(f"<b>{_e(h.get('title'))}</b> <font size=7.5 color='{fg}'>[{_e(h.get('verdict'))}]</font>"
                                 f" — {_e(h.get('pattern_plain'))} <font color='#5B6470'>Test: {_e(h.get('cheapest_test'))}</font>",
                                 ParagraphStyle("hh", parent=BODY, spaceAfter=4)))
        s.append(KeepTogether(blk))

    # 3. Tested patterns
    s.append(Paragraph("Tested patterns (strongest first)", H2))
    if pats:
        rows = [["Pattern", "Type", "Sample", "p (adj.)"]]
        for r in pats[:14]:
            rows.append([Paragraph(_e(r["title"]), CELL), r["kind"].replace("_", " "), str(r["n"]), f"{r['p_value']:.1g}"])
        s.append(_table(rows, [112, 32, 14, 16]))
        s.append(Paragraph("p (adj.) is the chance the pattern is pure luck, after correcting for testing many things at "
                           "once. Below 0.01 is strong; below 0.05 is worth watching.", SMALL))
    else:
        s.append(Paragraph("No pattern passed the luck test this period.", SMALL))

    # 4. Stories
    st_rows = con.execute("SELECT title, url, source, data FROM stories WHERE ts>=? AND replicable=1 "
                          "ORDER BY amount DESC LIMIT 5", (since,)).fetchall()
    if st_rows:
        blk = [Paragraph("Big-win stories that look legally replicable", H2)]
        for r in st_rows:
            d = json.loads(r["data"] or "{}")
            blk.append(Paragraph(f"<link href='{_e(r['url'])}' color='#2F5BD3'><b>{_e(r['title'][:110])}</b></link> — "
                                 f"{_e(d.get('mechanism'))} <font color='#5B6470'>({_e(r['source'])}; window open: "
                                 f"{_e(d.get('window_still_open', '?'))})</font>", ParagraphStyle("ss", parent=BODY, spaceAfter=3)))
        s.append(KeepTogether(blk))

    # 5. Data & sources
    s.append(Paragraph("Data collected and sources discovered", H2))
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa: E731
    facts = [
        ("New tokens tracked from launch", q("SELECT COUNT(*) FROM pools")),
        ("Labelled after 7 days (winners / losers)", f"{q('SELECT COUNT(*) FROM pools WHERE label=?', 'winner')} / "
                                                      f"{q('SELECT COUNT(*) FROM pools WHERE label=?', 'loser')}"),
        ("Early buyers recorded", q("SELECT COUNT(*) FROM early_buys")),
        ("Prediction-market positions analysed", q("SELECT COUNT(*) FROM pm_pos")),
        ("Stories read", q("SELECT COUNT(*) FROM stories")),
        ("Sources verified by the scout (active)", q("SELECT COUNT(*) FROM sources WHERE status='active'")),
        ("Source ideas that failed verification", q("SELECT COUNT(*) FROM sources WHERE status='failed'")),
        ("Win records from scout sources", q("SELECT COUNT(*) FROM wins")),
    ]
    s.append(_table([["Measure", "Total"]] + [[k, str(v)] for k, v in facts], [140, 34]))
    new_src = con.execute("SELECT name, url, domain, score FROM sources WHERE status='active' AND created>=? "
                          "ORDER BY score DESC LIMIT 6", (since,)).fetchall()
    if new_src:
        s.append(Spacer(1, 4))
        s.append(Paragraph("<b>Newly verified sources:</b> " + "; ".join(
            f"{_e(r['name'] or r['url'][:50])} ({_e(r['domain'])})" for r in new_src), SMALL))

    # 6. Health
    hl = con.execute("SELECT part, SUM(seconds) sec, SUM(records) rec, MAX(problems) prob FROM health WHERE ts>=? "
                     "GROUP BY part", (since,)).fetchall()
    if hl:
        s.append(Paragraph("System health", H2))
        s.append(_table([["Part", "Minutes", "Records", "Last problem"]] +
                        [[r["part"], f"{(r['sec'] or 0) / 60:.0f}", str(r["rec"] or 0),
                          Paragraph(_e((r["prob"] or "—")[:200]), CELL)] for r in hl], [36, 18, 20, 100]))
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
    return hyps
