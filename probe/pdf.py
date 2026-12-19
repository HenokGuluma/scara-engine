"""Atlas + Siege PDF Report: plain-English opening, single top candidate, filtered appendix."""
import datetime as dt
import json
from xml.sax.saxutils import escape

from core.fonts import BOLD, REG
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, MUTED, LINE, SOFT = (colors.HexColor(c) for c in ("#1F2328", "#5B6470", "#D8DDE3", "#F3F5F8"))
ss = getSampleStyleSheet()
for _st in ss.byName.values():
    if hasattr(_st, "fontName"):
        _st.fontName = BOLD if "Bold" in _st.fontName else REG

KICK = ParagraphStyle("k", parent=ss["Normal"], fontSize=8.5, textColor=MUTED, spaceAfter=4)
TITLE = ParagraphStyle("t", parent=ss["Title"], fontName=BOLD, fontSize=19, leading=23, alignment=0, textColor=INK, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName=BOLD, fontSize=12, textColor=INK, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.4, leading=13, textColor=INK)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.1, leading=10.8, textColor=MUTED)
CELL = ParagraphStyle("c", parent=BODY, fontSize=8.4, leading=11)


def _e(x):
    return escape(str(x if x is not None else ""))


def _box(flow, bg, border=None):
    t = Table([[flow]], colWidths=[174 * mm])
    st = [("BACKGROUND", (0, 0), (-1, -1), bg)] + [(k, (0, 0), (-1, -1), 8) for k in
                                                   ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING")]
    if border:
        st.append(("LINEBEFORE", (0, 0), (0, -1), 3, border))
    t.setStyle(TableStyle(st))
    return t


def _footer(c, doc):
    c.saveState()
    c.setFont(REG, 7.5)
    c.setFillColor(MUTED)
    c.drawString(18 * mm, 10 * mm, "SCARA Atlas & Siege · code-verified rule inversion & non-US market probe")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    c.restoreState()


def build(path, target, trials, atlas_stats, sample=False):
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm,
                            bottomMargin=16 * mm, title="SCARA Atlas & Siege Report")
    s = [Paragraph(f"SCARA ATLAS & SIEGE · {dt.date.today():%A %d %B %Y}".upper() + (" · SAMPLE" if sample else ""), KICK)]

    if not target or not trials:
        s.append(Paragraph("No probe results yet", TITLE))
        s.append(_box(Paragraph("Atlas could not select a target or LLM quotas were unavailable during this window.", BODY), SOFT))
        doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
        return

    top = trials[0]
    verdict = top.get("critic_verdict", "Worth Pursuing: No")
    is_yes = "Yes" in verdict
    fg, bg = ("#1F7A4D", "#E6F4EC") if is_yes else ("#8C1D24", "#FBEAEA")

    s.append(Paragraph(_e(target["name"]), TITLE))
    s.append(_box(Paragraph(
        f"<b>Probing Overview &amp; Hypothesis (Plain English):</b> Today Siege locked onto <b>{_e(target['name'])}</b> "
        f"({_e(target['region'])}, estimated pool ${_e(f"{target['pool_size_usd']:,.0f}")}). "
        f"We tested <b>{_e(top['hypothesis_title'])}</b> — inverting the assumption that <i>{_e(top['inverted_assumption'])}</i>. "
        f"In simple terms: {_e(top['mechanism_code_spec'])}", BODY), SOFT))
    s.append(Spacer(1, 7))

    s.append(_box(Paragraph(
        f"<font color='{fg}'><b>{_e(verdict)}</b></font><br/>"
        f"{_e(top.get('critic_notes', ''))}", BODY), colors.HexColor(bg), border=colors.HexColor(fg)))

    s.append(Paragraph("Code-Verified Simulation &amp; Gate Audit", H2))
    rows = [
        ("Target System &amp; Region", f"{target['name']} ({target['region']})"),
        ("Access from Ethiopia", target.get("access_from_ethiopia", "—")),
        ("Monte Carlo Trials Run", f"{top['trials_run']:,} simulated steps (incl. 2× friction stress &amp; out-of-sample regime)"),
        ("Net Edge After Friction", f"{top['net_edge_after_friction_pct']:.4f}% per cycle (raw: {top['raw_edge_pct']:.4f}%)"),
        ("Deflated Sharpe / Survival", f"{top['sharpe_deflated']} / {top['survival_rate']:.1%} paths surviving >50% bankroll"),
        ("$500 Compounded (18 mo sim)", f"${top['compounded_500_to_usd']:,.2f} (capacity ceiling: ${top['capacity_ceiling_usd']:,.0f})"),
        ("2× Friction Stress Test", "PASSED" if top.get("stress_2x_friction_survives") else "FAILED (edge erased by spread/slippage)"),
    ]
    t = Table([[Paragraph(_e(k), ParagraphStyle("kk", parent=CELL, textColor=MUTED)), Paragraph(_e(v), CELL)]
               for k, v in rows], colWidths=[52 * mm, 122 * mm])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    s.append(t)

    if len(trials) > 1:
        s.append(Paragraph(f"Filtered-Out Hypotheses Tested Today ({len(trials) - 1} Discarded &amp; Logged)", H2))
        for tr in trials[1:]:
            s.append(Paragraph(
                f"• <b>{_e(tr['hypothesis_title'])}</b> — tested {tr['trials_run']:,} steps "
                f"(net {tr['net_edge_after_friction_pct']:.3f}%, deflated Sharpe {tr['sharpe_deflated']}, "
                f"cap ${_e(f"{tr['capacity_ceiling_usd']:,.0f}")}); filtered out.",
                SMALL,
            ))

    s.append(Spacer(1, 8))
    s.append(Paragraph(
        f"Atlas catalog: {atlas_stats.get('total_systems', 0)} non-US systems tracked "
        f"(+{atlas_stats.get('new_today', 0)} discovered today) · Total simulation steps this run: "
        f"{atlas_stats.get('total_trials', 0):,}.",
        SMALL,
    ))
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
