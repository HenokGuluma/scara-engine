"""The weekly 2-page PDF. Page 1: the verdict and the best result. Page 2: the rest, briefly.

If content would spill onto a third page, rows and text are trimmed and the
document is rebuilt until it fits on two pages.
"""
import datetime as dt
from xml.sax.saxutils import escape

from core.fonts import BOLD, REG
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from digest.collect import LABEL

INK, MUTED, LINE, SOFT = (colors.HexColor(c) for c in ("#1F2328", "#5B6470", "#D8DDE3", "#F3F5F8"))
GOOD, GOOD_BG = colors.HexColor("#1F7A4D"), colors.HexColor("#E6F4EC")
WARN, WARN_BG = colors.HexColor("#9A6700"), colors.HexColor("#FFF5DB")
BAD = colors.HexColor("#8C1D24")
W = A4[0] - 36 * mm

ss = getSampleStyleSheet()
KICK = ParagraphStyle("k", parent=ss["Normal"], fontName=REG, fontSize=8.5, textColor=MUTED, spaceAfter=3)
TITLE = ParagraphStyle("t", parent=ss["Normal"], fontName=BOLD, fontSize=19, leading=23, textColor=INK, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=ss["Normal"], fontName=BOLD, fontSize=11.5, leading=14, textColor=INK,
                    spaceBefore=8, spaceAfter=4)
H3 = ParagraphStyle("h3", parent=ss["Normal"], fontName=BOLD, fontSize=10.5, leading=13, textColor=INK, spaceAfter=2)
BODY = ParagraphStyle("b", parent=ss["Normal"], fontName=REG, fontSize=9, leading=12.2, textColor=INK)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.8, leading=10, textColor=MUTED)
CELL = ParagraphStyle("c", parent=BODY, fontSize=7.9, leading=9.8)
CELLB = ParagraphStyle("cb", parent=CELL, fontName=BOLD)


def _t(x, n):
    x = " ".join(str("" if x is None else x).split())
    return x if len(x) <= n else x[: n - 1].rstrip() + "…"


def P(text, st=BODY, n=10_000):
    return Paragraph(escape(_t(text, n)), st)


def money(v):
    v = float(v or 0)
    if v >= 1e6:
        return f"${v / 1e6:,.1f}M"
    if v >= 1e3:
        return f"${v / 1e3:,.0f}k"
    return f"${v:,.0f}"


def box(flows, bg, bar=None, pad=8):
    t = Table([[flows]], colWidths=[W])
    st = [("BACKGROUND", (0, 0), (-1, -1), bg)] + [(k, (0, 0), (-1, -1), pad) for k in
                                                    ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING")]
    if bar:
        st.append(("LINEBEFORE", (0, 0), (0, -1), 3, bar))
    t.setStyle(TableStyle(st))
    return t


def grid(rows, widths, head=True):
    t = Table(rows, colWidths=widths, repeatRows=1 if head else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
          ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), SOFT))
    t.setStyle(TableStyle(st))
    return t


def facts_row(x):
    j = x["judge"]
    capped = f" (judge said {money(j['ceiling_capped_from'])}; capped by measured data)" if j.get("ceiling_capped_from") else ""
    cells = [("Payoff ceiling", money(j.get("ceiling_usd")) + capped), ("Start capital", money(j.get("start_capital_usd"))),
             ("From Ethiopia", str(j.get("ethiopia_access") or "?").replace("_", " ")),
             ("Legal risk", j.get("legal_risk") or "?"), ("First $", j.get("time_to_first_dollar") or "?"),
             ("Confidence", f"{float(j.get('confidence') or 0):.0%}")]
    return grid([[Paragraph(f"<font color='#5B6470'>{escape(k)}</font><br/>{escape(_t(v, 60))}", CELL)
                  for k, v in cells]], [(W - 16) / 6] * 6, head=False)


def opportunity_block(x, kind, lim):
    """kind: 'worthy' or 'best'."""
    j = x["judge"]
    head = (f"{LABEL[x['engine']]} · {x['native']}" + (" · PRIVATE (disclose only)" if x["hard"].get("private") else "")
            + (f" · alerted {x['alerted_on']:%a %d %b}" if x.get("alerted_on") else ""))
    flows = [P(head, SMALL), P(x["title"], H3, 160), facts_row(x), Spacer(1, 4),
             Paragraph(f"<b>Opinion.</b> {escape(_t(j.get('opinion'), lim))}", BODY)]
    if j.get("ceiling_reasoning"):
        flows.append(Paragraph(f"<b>Payoff maths.</b> {escape(_t(j['ceiling_reasoning'], lim // 2))}", BODY))
    if j.get("access_note"):
        flows.append(Paragraph(f"<b>Access.</b> {escape(_t(j['access_note'], lim // 2))}", BODY))
    flows.append(Paragraph(f"<b>First step.</b> {escape(_t(j.get('first_step'), lim // 2))}"
                           + (f" &nbsp;<b>Stop if:</b> {escape(_t(j.get('kill_if'), 120))}" if j.get("kill_if") else ""), BODY))
    so = j.get("second_opinion")
    if so:
        flows.append(Paragraph(f"<b>Second opinion.</b> {'Agrees' if so.get('agree') else 'Disagrees'}"
                               + (f" — {escape(_t(so.get('fatal_flaw'), 200))}" if so.get("fatal_flaw") else ""), BODY))
    if kind == "best" and x["fails"]:
        flows.append(Paragraph(f"<font color='#8C1D24'><b>Why it isn't a millions-tier pick:</b> "
                               f"{escape(_t('; '.join(x['fails']), 300))}</font>", BODY))
    if x.get("url"):
        flows.append(Paragraph(f"<link href='{escape(x['url'])}' color='#2F5BD3'>{escape(_t(x['url'], 90))}</link>", SMALL))
    return KeepTogether(box(flows, GOOD_BG if kind == "worthy" else WARN_BG, GOOD if kind == "worthy" else WARN))


def _story(d, n_worthy, n_strong, lim, sample):
    s = []
    since, until = d["since"], d["until"]
    s.append(P(f"SCARA WEEKLY DIGEST · {since:%d %b} – {until:%d %b %Y}" + (" · SAMPLE" if sample else ""), KICK))
    nw = len(d["worthy"])
    s.append(P(f"{nw} opportunit{'y' if nw == 1 else 'ies'} worth pursuing this week" if nw
               else "No million-dollar opportunity this week", TITLE))
    f = d["funnel_total"]
    boxes = [("Findings reviewed", f["seen"]), ("Cleared engine bars", f["passed"]), ("Judged in depth", f["judged"]),
             ("Strong candidates", len(d["strong"])), ("Millions-tier", nw)]
    t = Table([[Paragraph(f"<font size=15><b>{v:,}</b></font><br/><font color='#5B6470' size=7.5>{escape(k)}</font>",
                          BODY) for k, v in boxes]], colWidths=[W / 5] * 5)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("LINEAFTER", (0, 0), (-2, -1), 1, colors.white),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    s += [t, Spacer(1, 6), Paragraph(f"<b>Overall.</b> {escape(_t(d['overview'], lim * 2))}", BODY)]

    if nw:
        s.append(P("Worth pursuing (passed every rule and a second, adversarial review)", H2))
        for x in d["worthy"][:n_worthy]:
            s += [opportunity_block(x, "worthy", lim), Spacer(1, 5)]
        if nw > n_worthy:
            s.append(P(f"+ {nw - n_worthy} more listed on page 2.", SMALL))
    elif d["best"]:
        s.append(P("Best result of the week", H2))
        s.append(opportunity_block(d["best"], "best", lim))
    else:
        s.append(P("No engine produced anything this week. Check the engine health table on page 2.", BODY))
    if d["repeat"]:
        s.append(P("Still open from earlier weeks: " + "; ".join(_t(x, 60) for x in d["repeat"][:4]), SMALL))

    s.append(PageBreak())
    rest = d["worthy"][n_worthy:] + d["strong"][:n_strong]
    s.append(P("Stronger candidates (good, but below the millions bar)", H2))
    if rest:
        rows = [[P(h, CELLB) for h in ("Opportunity", "Ceiling", "Verdict", "Opinion", "Why not millions-tier")]]
        for x in rest:
            j = x["judge"]
            rows.append([Paragraph(f"<b>{escape(_t(x['title'], 70))}</b><br/><font color='#5B6470'>"
                                   f"{LABEL[x['engine']]}</font>", CELL),
                         P(money(j.get("ceiling_usd")), CELL), P(str(j.get("verdict") or "?").replace("_", " "), CELL),
                         P(j.get("opinion"), CELL, lim), P("; ".join(x["fails"]) or "—", CELL, 140)])
        s.append(grid(rows, [W * 0.23, W * 0.09, W * 0.09, W * 0.36, W * 0.23]))
    else:
        s.append(P("Nothing else cleared the bar. Most findings this week had payoffs too small to be worth your "
                   "time, which is the filter working as intended.", BODY))

    if d["quick_wins"]:
        tot = sum(float(q["value_usd"] or 0) for q in d["quick_wins"])
        s.append(P("Small but claimable now", H2))
        s.append(P(f"{len(d['quick_wins'])} verified reward(s) on your own wallets, about {money(tot)} in total: "
                   + "; ".join(_t(q["title"], 60) for q in d["quick_wins"][:4]), BODY))

    s.append(P("How hard the filter was", H2))
    rows = [[P(h, CELLB) for h in ("Engine", "Findings", "Cleared own bar", "Judged", "Strong", "Millions", "Health this week")]]
    for e, fu in d["funnel"].items():
        st = sum(1 for x in d["strong"] if x["engine"] == e)
        wo = sum(1 for x in d["worthy"] if x["engine"] == e)
        h = d["health"].get(e, "")
        rows.append([P(LABEL[e], CELL), P(f"{fu['seen']:,}", CELL), P(f"{fu['passed']:,}", CELL), P(fu["judged"], CELL),
                     P(st, CELL), P(wo, CELL),
                     Paragraph(f"<font color='{'#8C1D24' if 'NO DATA' in h else '#1F2328'}'>{escape(h)}</font>", CELL)])
    s.append(grid(rows, [W * 0.13, W * 0.09, W * 0.11, W * 0.08, W * 0.08, W * 0.1, W * 0.41]))
    s.append(Spacer(1, 4))
    s.append(P("Rules for the millions tier (all must hold, checked in code): realistic payoff ≥ "
               f"{money(d['rules']['min_ceiling_usd'])} within ~2 years; start capital ≤ "
               f"{money(d['rules']['max_start_capital_usd'])}; legal; accessible from Ethiopia; no selling and little "
               "human contact; automatable; any capacity the engines measured must allow millions; and a second, "
               "adversarial AI review must agree. AI estimates are capped by the engines' measured numbers.", SMALL))
    return s


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(REG, 7.2)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 9 * mm, "SCARA weekly digest · private · opinions are AI estimates — run the first step "
                                       "before risking money")
    canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build(path, d, sample=False):
    """Build, then trim until it fits on two pages. Returns the page count."""
    for n_worthy, n_strong, lim in ((3, 6, 420), (2, 5, 320), (2, 4, 240), (1, 3, 180), (1, 2, 130)):
        doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                                topMargin=13 * mm, bottomMargin=15 * mm, title="SCARA weekly digest")
        doc.build(_story(d, n_worthy, n_strong, lim, sample), onFirstPage=_footer, onLaterPages=_footer)
        if doc.page <= 2:
            return doc.page
    return doc.page
