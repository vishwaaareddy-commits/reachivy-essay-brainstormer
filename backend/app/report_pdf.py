"""Renders the stored Essay Strategy Report as a designed, text-based PDF (selectable and searchable; not a screenshot).

Layout: a full-page cover, then A-E style counselling sections with a running header and "Page x of y" footer.
Long text always flows: tables may split inside a row, so no content can overflow a page or be cut off.
"""
import copy
import io
import os
import re
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

from .pdf_fonts import SHAPING, clean, fonts, markup
from .report import dedupe_quotes

C = colors.HexColor
# ReachIvy brand (logo and emblem): forest green, gold and heritage red on ivory. The old names are kept so the layout
# code is unchanged: INDIGO = forest green (headings, table heads), VIOLET = gold (accents), DEEP = dark forest green.
INDIGO, VIOLET, DEEP = C("#123D2B"), C("#A87A17"), C("#123D2B")
LAVENDER, MIST, LINE = C("#F4EFE2"), C("#FAF7EF"), C("#E5DCC6")
INK, MUTED, AMBER = C("#252820"), C("#6F6A5D"), C("#A82020")
GOLD, GOLD_SOFT = C("#C99424"), C("#E9D7A6")
SHADES = [C("#123D2B"), C("#2E6B47"), C("#6B8F5E"), C("#C99424"), C("#9E7215")]  # one per essay section
ON_SHADE = [colors.white, colors.white, colors.white, C("#252820"), colors.white]  # readable text on each shade
ASSETS = os.path.join(os.path.dirname(__file__), "assets")

PAGE_W, PAGE_H = A4
MARGIN = 20 * mm
WIDTH = PAGE_W - 2 * MARGIN

F = fonts()
SANS, SANS_B, SANS_I = F.sans, F.bold(F.sans), F.italic(F.sans)
SERIF, SERIF_B = F.serif, F.bold(F.serif)


def esc(text, bold: bool = False) -> str:
    """Escaped Paragraph markup for student-supplied text, in fonts that can draw every script it uses."""
    return markup(str(text or "").strip(), bold=bold).replace("\n", "<br/>")


def _style(name, size, lead, color=INK, font=None, **kw):
    font = font or SANS
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=lead, textColor=color,
                          shaping=int(SHAPING and F.unicode), **kw)


S = {
    "kicker": _style("kicker", 8, 11, VIOLET, SANS_B, spaceAfter=2),
    "h": _style("h", 17, 21, DEEP, SERIF_B, spaceAfter=3),
    "h2": _style("h2", 10.5, 14, INDIGO, SANS_B, spaceBefore=9, spaceAfter=4, keepWithNext=1),
    "p": _style("p", 10, 15, spaceAfter=4),
    "lead": _style("lead", 12.5, 18, DEEP, SERIF, spaceAfter=2),
    "theme": _style("theme", 15, 19, DEEP, SERIF_B, spaceAfter=5),
    "li": _style("li", 10, 14.5, bulletFontName=SANS, leftIndent=12, bulletIndent=1, spaceAfter=4, bulletColor=VIOLET),
    "small": _style("small", 8.5, 12, MUTED),
    "label": _style("label", 7.8, 11, MUTED, SANS_B),
    "cell": _style("cell", 9.5, 13.5),
    "cellb": _style("cellb", 9.5, 13.5, DEEP, SANS_B),
    "th": _style("th", 8, 11, colors.white, SANS_B),
    "num": _style("num", 10, 13.5, DEEP, SANS_B, alignment=2),
}


class _Numbered(canvas.Canvas):
    """Two passes, so every content page can say 'Page x of y' (the cover is not numbered)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        n = len(self._pages)
        for i, st in enumerate(self._pages):
            self.__dict__.update(st)
            if i:
                self.setFont(SANS, 8)
                self.setFillColor(MUTED)
                self.drawRightString(PAGE_W - MARGIN, 11 * mm, f"Page {i} of {n - 1}")
            super().showPage()
        super().save()


def _image(name: str):
    path = os.path.join(ASSETS, name)
    return path if os.path.exists(path) else None


def _wordmark(c, x, y, size, first=None, second=None):
    """The ReachIvy logo: the golden figure and REACHIVY lettering (backend/app/assets). `y` is the text baseline.
    Falls back to text if the image files are missing."""
    fig, word = _image("ivy-figure.png"), _image("reachivy-wordmark.png")
    if not (fig and word):
        c.setFont(SANS_B, size)
        c.setFillColor(first or GOLD)
        c.drawString(x, y, "ReachIvy")
        return
    fh = size * 2.6                                   # figure height
    fw = fh * 140 / 284
    c.drawImage(fig, x, y - size * 0.75, width=fw, height=fh, mask="auto")
    wh = size * 1.05                                  # wordmark cap height
    c.drawImage(word, x + fw + size * 0.35, y - size * 0.12, width=wh * 424 / 78, height=wh, mask="auto")


def _fit(text: str, font: str, size: float, width: float, max_lines: int, color=INK, lead=1.15, align=0):
    """A paragraph for the canvas, shrinking the type until it fits in max_lines (never cutting words off).

    Paragraphs, not drawString, so student text gets the same per-script fonts and shaping as the body."""
    while True:
        style = _style("fit", size, size * lead, color, font, alignment=align)
        p = Paragraph(esc(text, font.endswith("Bold")), style)
        _, h = p.wrap(width, 10_000)
        if h <= max_lines * style.leading + 0.5 or size <= 6:
            return p, h, size
        size -= 0.5


def _cover(report):
    prof = report.get("profile", {})

    def draw(c, doc):
        c.saveState()
        top = PAGE_H * 0.56
        c.setFillColor(MIST)                               # ivory page
        c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
        c.setFillColor(DEEP)                               # forest-green band with a double gold rule beneath
        c.rect(0, top, PAGE_W, PAGE_H - top, stroke=0, fill=1)
        c.setStrokeColor(GOLD)
        c.setLineWidth(1.4)
        c.line(0, top - 2.5, PAGE_W, top - 2.5)
        c.setLineWidth(0.5)
        c.line(0, top - 5.5, PAGE_W, top - 5.5)
        c.setStrokeColor(C("#2B5A43"))                    # a fine inner frame in the band
        c.setLineWidth(0.6)
        c.rect(10 * mm, top + 8 * mm, PAGE_W - 20 * mm, PAGE_H - top - 18 * mm, stroke=1, fill=0)
        _wordmark(c, MARGIN, PAGE_H - 30 * mm, 15)
        emblem = _image("excellence-15.png")
        if emblem:
            ew = 46 * mm
            c.drawImage(emblem, PAGE_W - MARGIN - ew, PAGE_H - 22 * mm - ew * 546 / 632, width=ew, height=ew * 546 / 632, mask="auto")
        c.setFillColor(GOLD)
        c.setFont(SANS_B, 9)
        c.drawString(MARGIN, top + 52 * mm, "COLLEGE ESSAY COUNSELLING")
        c.setFillColor(colors.white)
        c.setFont(SERIF_B, 38)
        c.drawString(MARGIN, top + 34 * mm, "Essay Strategy Report")
        c.setFont(SANS, 11.5)
        c.setFillColor(GOLD_SOFT)
        c.drawString(MARGIN, top + 22 * mm, "Your story, your direction and a plan for every word.")

        y = top - 18 * mm
        for label, value, size in (("PREPARED FOR", prof.get("student_name") or "Student", 22),
                                   ("COLLEGE", prof.get("college") or "", 15)):
            c.setFont(SANS_B, 8)
            c.setFillColor(VIOLET)
            c.drawString(MARGIN, y, label)
            p, h, _ = _fit(value, SERIF_B, size, WIDTH, 3, DEEP, 1.4)  # room for tall Indic vowel signs
            y -= h + 0.3 * size  # Indic vowel signs rise above the line box
            p.drawOn(c, MARGIN, y)
            y -= 13 * mm

        p, ph, _ = _fit(prof.get("prompt") or "", SANS, 11, WIDTH - 16 * mm, 9, INK, 1.45)
        h = ph + 14 * mm
        c.setFillColor(MIST)
        c.roundRect(MARGIN, y - h, WIDTH, h, 8, stroke=0, fill=1)
        c.setFillColor(INDIGO)
        c.rect(MARGIN, y - h + 4, 2.4, h - 8, stroke=0, fill=1)
        c.setFont(SANS_B, 8)
        c.drawString(MARGIN + 8 * mm, y - 7 * mm, f"ESSAY PROMPT  |  {prof.get('word_limit', '')} WORDS")
        p.drawOn(c, MARGIN + 8 * mm, y - 9.5 * mm - ph)

        c.setFont(SANS, 8.5)
        c.setFillColor(MUTED)
        c.drawString(MARGIN, 14 * mm, f"{_date(report.get('generated_at', ''))}  |  Confidential: prepared for the student")
        c.restoreState()

    return draw


def _running(report):
    name = clean(report.get("profile", {}).get("student_name") or "Student")
    head, hh, _ = _fit(f"Essay Strategy Report  |  {name}", SANS, 8, WIDTH - 40 * mm, 1, MUTED, 1.2, 2)

    def draw(c, doc):
        c.saveState()
        _wordmark(c, MARGIN, PAGE_H - 12.5 * mm, 8)
        head.drawOn(c, MARGIN + 40 * mm, PAGE_H - 13 * mm - 2)
        c.setFillColor(MUTED)
        c.setStrokeColor(GOLD)                            # gold rule under the running header
        c.setLineWidth(0.6)
        c.line(MARGIN, PAGE_H - 16.5 * mm, PAGE_W - MARGIN, PAGE_H - 16.5 * mm)
        c.setStrokeColor(LINE)
        c.line(MARGIN, 16 * mm, PAGE_W - MARGIN, 16 * mm)
        c.setFont(SANS, 8)
        c.drawString(MARGIN, 11 * mm, "ReachIvy  |  Confidential: prepared for the student")
        c.restoreState()

    return draw


class _CareerBars(Flowable):
    """Horizontal interest-alignment bars: path name, bar, percentage."""

    def __init__(self, paths):
        super().__init__()
        self.paths = paths
        self.row = 19

    def wrap(self, w, h):
        self.width = w
        return w, self.row * len(self.paths) + 2

    def draw(self):
        c, label_w = self.canv, 56 * mm
        bar_w = self.width - label_w - 16 * mm
        for i, p in enumerate(self.paths):
            y = (len(self.paths) - 1 - i) * self.row + 4
            name = clean(p.get("name") or "")
            c.setFillColor(INK)
            c.setFont(SANS_B if i == 0 else SANS, 9)
            c.drawString(0, y + 2, name if c.stringWidth(name, SANS, 9) < label_w - 4 else name[:34] + "\u2026")
            c.setFillColor(LAVENDER)
            c.roundRect(label_w, y, bar_w, 9, 4.5, stroke=0, fill=1)
            score = max(0, min(100, int(p.get("score") or 0)))
            c.setFillColor(INDIGO if i == 0 else (GOLD if p.get("basis") == "inferred" else C("#2E6B47")))
            c.roundRect(label_w, y, max(9, bar_w * score / 100), 9, 4.5, stroke=0, fill=1)
            c.setFillColor(DEEP)
            c.setFont(SANS_B, 9)
            c.drawRightString(self.width, y + 1.5, f"{score}%")


class _AllocationBar(Flowable):
    """A single bar split by the five word budgets."""

    def __init__(self, words):
        super().__init__()
        self.words = [max(0, int(w or 0)) for w in words]
        self.height = 17

    def wrap(self, w, h):
        self.width = w
        return w, self.height

    def draw(self):
        total, x = sum(self.words) or 1, 0.0
        for i, w in enumerate(self.words):
            seg = self.width * w / total
            self.canv.setFillColor(SHADES[i % len(SHADES)])
            self.canv.rect(x, 0, max(0, seg - 1.2), self.height, stroke=0, fill=1)
            if seg > 24:
                self.canv.setFillColor(ON_SHADE[i % len(ON_SHADE)])
                self.canv.setFont(SANS_B, 8)
                self.canv.drawCentredString(x + seg / 2, 5.6, str(w))
            x += seg


def _date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %B %Y")
    except Exception:
        return datetime.utcnow().strftime("%d %B %Y")


def _head(letter: str, title: str, intro: str = ""):
    """Section heading; starts a new page rather than sit alone at the bottom of one."""
    out = [CondPageBreak(48 * mm), Spacer(1, 14), Paragraph(f"SECTION {letter}", S["kicker"]), Paragraph(esc(title, True), S["h"])]
    if intro:
        out.append(Paragraph(esc(intro), S["small"]))
    rule = Table([[""]], colWidths=[22 * mm], rowHeights=[2.2], hAlign="LEFT")
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), VIOLET)]))
    return out + [Spacer(1, 4), rule, Spacer(1, 8)]


def _bullets(items, empty="Nothing recorded yet."):
    return [Paragraph(esc(x), S["li"], bulletText="\u2022") for x in items if str(x).strip()] or [Paragraph(empty, S["small"])]


_INSIGHT = re.compile(r"^(?P<name>[^:\[]{1,90}) \[(?P<tag>[^\]]{1,40})\]:\s*(?P<how>.*?)\s*Evidence:\s*(?P<quote>.+)$", re.S)


def _insights(items):
    """'Initiative [Ivy's inference]: you offered. Evidence: "..."' set as name, explanation and the student's words."""
    out = []
    for x in items:
        m = _INSIGHT.match(str(x).strip())
        if not m:
            out += _bullets([x], "") if str(x).strip() else []
            continue
        out.append(KeepTogether([
            # A real space, not &nbsp;: a word must not mix fonts, or HarfBuzz shapes it with the wrong font's glyphs.
            Paragraph(f"<b>{esc(m['name'], True)}</b> <font size='7.5' color='#A87A17'>&nbsp;{esc(m['tag'].upper())}</font>"
                      + (f"<br/>{esc(m['how'])}" if m["how"] else ""), S["cell"]),
            Paragraph(f"<i>Your words: {esc(m['quote'])}</i>", _style("q", 8.8, 12.5, MUTED, leftIndent=0, spaceAfter=7)),
        ]))
    return out or [Paragraph("Nothing recorded yet.", S["small"])]


def _group(title: str, flows):
    """A sub-heading that never ends a page on its own (keepWithNext does not reach into grouped items)."""
    head = Paragraph(title, _style("gh", 10.5, 14, INDIGO, SANS_B, spaceBefore=9, spaceAfter=4))
    first = flows[0]._content if isinstance(flows[0], KeepTogether) else [flows[0]]  # nesting KeepTogether forces page breaks
    return [KeepTogether([head, *first])] + flows[1:]


def _panel(flows, fill=MIST, bar=VIOLET):
    """Tinted box with a coloured edge. One row per paragraph and splittable rows, so it can run over a page break."""
    t = Table([[f] for f in flows], colWidths=[WIDTH], splitByRow=1, splitInRow=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), fill), ("LINEBEFORE", (0, 0), (0, -1), 2.6, bar),
                           ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                           ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)]))
    return t


def _rows(pairs):
    """Label / text table."""
    data = [[Paragraph(esc(k.upper(), True), S["label"]), Paragraph(esc(v) or "To be developed.", S["cell"])] for k, v in pairs]
    t = Table(data, colWidths=[38 * mm, WIDTH - 38 * mm], splitByRow=1, splitInRow=1)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (0, -1), LAVENDER),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE), ("LINEABOVE", (0, 0), (-1, 0), 0.6, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    return t


def _allocation_table(sections, limit):
    """Budget only: each section's guidance is printed once, under its own heading below."""
    total = sum(int(x.get("words", 0) or 0) for x in sections)
    data = [[Paragraph(h, S["th"]) for h in ("#", "SECTION", "SHARE", "WORDS")]]
    for i, x in enumerate(sections, 1):
        w = int(x.get("words", 0) or 0)
        data.append([Paragraph(str(i), S["cellb"]), Paragraph(esc(x.get("title"), True), S["cellb"]),
                     Paragraph(f"{round(100 * w / total) if total else 0}% of the essay", S["cell"]), Paragraph(str(w), S["num"])])
    data.append(["", Paragraph("Total word count", S["cellb"]), Paragraph(f"Limit: {limit} words", S["small"]), Paragraph(str(total), S["num"])])
    t = Table(data, colWidths=[9 * mm, WIDTH - 83 * mm, 57 * mm, 17 * mm], repeatRows=1, splitByRow=1, splitInRow=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), DEEP), ("BACKGROUND", (0, -1), (-1, -1), LAVENDER),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE),
             ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]
    style += [("LINEBEFORE", (0, i + 1), (0, i + 1), 3, SHADES[i % len(SHADES)]) for i in range(len(sections))]
    t.setStyle(TableStyle(style))
    return t


def render(report: dict) -> bytes:
    # The student's latest (edited) report, with each quote printed once: a repeated '(you said: "...")' is dropped,
    # never the point it supports.
    report = dedupe_quotes(copy.deepcopy(report))
    prof = report.get("profile", {})
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, title="Essay Strategy Report", author="ReachIvy",
                          subject=f"Essay strategy for {prof.get('student_name') or 'student'}")
    pad = dict(leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    body = Frame(MARGIN, 20 * mm, WIDTH, PAGE_H - 41 * mm, id="body", **pad)
    doc.addPageTemplates([
        PageTemplate(id="cover", frames=[Frame(MARGIN, 20 * mm, WIDTH, 40 * mm, id="c", **pad)], onPage=_cover(report)),
        PageTemplate(id="body", frames=[body], onPage=_running(report)),
    ])
    story = [NextPageTemplate("body"), PageBreak()]

    rec, way = report.get("recommended", {}), report.get("direction", {})
    sections = report.get("structure", [])

    # A: overview
    story += _head("A", "Interview overview", "What came out of your conversation with Ivy.")
    story.append(Paragraph(esc(report.get("summary")) or "Not available.", S["p"]))

    # B: recommended story
    story += _head("B", "Recommended story")
    panel = [Paragraph(esc(rec.get("theme"), True) or "Still to be decided", S["theme"])]
    for label, key in (("The story", "story"), ("Why it is relevant", "why"), ("Central message", "message")):
        if str(rec.get(key) or "").strip():
            panel += [Paragraph(label.upper(), S["label"]), Paragraph(esc(rec[key]), S["p"])]
    story.append(_panel(panel))
    if report.get("themes"):
        story.append(Paragraph("Other angles worth considering", S["h2"]))
        data = [[Paragraph("THEME", S["th"]), Paragraph("WHAT IT RESTS ON", S["th"]), Paragraph("STRENGTH", S["th"])]]
        data += [[Paragraph(esc(t.get("title"), True), S["cellb"]), Paragraph(esc(t.get("description")), S["cell"]),
                  Paragraph(esc(str(t.get("strength", "")).capitalize()), S["cell"])] for t in report["themes"]]
        t = Table(data, colWidths=[46 * mm, WIDTH - 72 * mm, 26 * mm], repeatRows=1, splitByRow=1, splitInRow=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INDIGO), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, MIST]), ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story.append(t)

    # C: personal insights
    story += _head("C", "Personal insights",
                   "Each trait is tied to your own words. Anything marked as an inference is Ivy's reading: confirm or correct it.")
    story += _group("Character", _insights(report.get("traits", [])))
    for title, key in (("Values", "values"), ("Skills", "skills")):
        if report.get(key):
            story += _group(title, _insights(report[key]))
    if report.get("perspectives"):
        story += _group("Perspectives", _bullets(report["perspectives"]))
    for title, key in (("Important experiences", "experiences"), ("Lessons learned", "lessons"), ("Turning points", "turning_points")):
        if report.get(key):  # an empty optional group is left out, not printed as "nothing recorded"
            story += _group(title, _bullets(report[key]))

    # D: essay direction
    story += _head("D", "Essay direction", "Guidance to write from. The sentences in your essay should be your own.")
    story.append(_rows([("Suggested opening", way.get("opening")), ("Narrative direction", way.get("narrative")),
                        ("Key message", way.get("key_message")), ("College connection", way.get("college_connection")),
                        ("Closing reflection", way.get("closing"))]))

    # E: five-section breakdown
    total = sum(int(x.get("words", 0) or 0) for x in sections)
    head = _head("E", "Five-section essay breakdown", f"Word allocation across five sections: {total} words in total.")
    story.append(KeepTogether(head[1:] + [_AllocationBar([x.get("words", 0) for x in sections]), Spacer(1, 8),
                                          _allocation_table(sections, prof.get("word_limit", total))]))
    if report.get("allocation_reason"):
        story += [Spacer(1, 5), Paragraph(esc(report["allocation_reason"]), S["small"])]
    for i, sec in enumerate(sections):
        on = ON_SHADE[i % len(ON_SHADE)]
        title = Table([[Paragraph(f"{i + 1}. {esc(sec.get('title'), True)}", _style("st", 12, 15, on, SANS_B)),
                        Paragraph(f"{sec.get('words', 0)} words", _style("sw", 9, 15, on, SANS_B, alignment=2))]],
                      colWidths=[WIDTH - 28 * mm, 28 * mm])
        title.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SHADES[i % len(SHADES)]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                   ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story += [CondPageBreak(45 * mm), Spacer(1, 10), title, Spacer(1, 6), Paragraph(esc(sec.get("guidance")), S["p"])]
        if sec.get("details"):
            story += [Paragraph("From your interview", S["h2"])] + _bullets(sec["details"])
        if sec.get("to_gather"):
            story += [Paragraph("Still needed from you", S["h2"])] + _bullets(sec["to_gather"])

    # F: career interest & suitability
    car = report.get("career")
    if isinstance(car, dict):
        status = {"insufficient": "Not enough information yet", "preliminary": "Preliminary", "developing": "Developing",
                  "well_supported": "Well supported by your answers"}.get(car.get("status"), "Preliminary")
        story += _head("F", "Career Interest & Suitability Analysis", f"Status: {status}. {car.get('note') or ''}")
        prim = car.get("primary") or {}
        if prim.get("name"):
            line = f"<b>Primary career interest:</b> {esc(prim['name'])}"
            if prim.get("quote"):
                line += f"<br/><i>You said: \u201c{esc(prim['quote'])}\u201d</i>"
            story.append(_panel([Paragraph(line, S["p"])]))
        paths = [p for p in car.get("paths") or [] if str(p.get("name") or "").strip()]
        if paths:
            story += [Spacer(1, 8), Paragraph("Interest alignment (estimated from your interview)", S["h2"]), _CareerBars(paths), Spacer(1, 8)]
            data = [[Paragraph(h, S["th"]) for h in ("PATH", "WHY THIS SCORE", "BASIS")]]
            for p in paths:
                why = esc(p.get("reason"))
                if p.get("evidence"):
                    why += f"<br/><font color='#6F6A5D'><i>\u201c{esc(p['evidence'])}\u201d</i></font>"
                data.append([Paragraph(f"{esc(p.get('name'), True)}<br/>{int(p.get('score') or 0)}%", S["cellb"]), Paragraph(why, S["cell"]),
                             Paragraph("You said" if p.get("basis") == "said" else "Ivy's inference", S["small"])])
            tb = Table(data, colWidths=[40 * mm, WIDTH - 66 * mm, 26 * mm], repeatRows=1, splitByRow=1, splitInRow=1)
            tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INDIGO), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, MIST]), ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE),
                                    ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            story.append(tb)
        if car.get("recommended"):
            story += [Paragraph("Recommended direction", S["h2"]), Paragraph(esc(car["recommended"]), S["p"])]
        for title, key in (("Strengths and interests that support the match", "strengths"), ("Skills to develop", "develop"),
                           ("Alternative career paths", "alternatives"), ("Practical next steps", "next_steps"),
                           ("Beginner projects", "projects"), ("Still to explore", "to_explore")):
            if car.get(key):
                story += _group(title, _bullets(car[key]))

    # G: next steps
    story += _head("G", "Recommendations and next steps")
    for n, x in enumerate([r for r in report.get("recommendations", []) if str(r).strip()], 1):
        story.append(Paragraph(esc(x), _style("n", 10, 14.5, leftIndent=18, bulletIndent=1, spaceAfter=6,
                                              bulletFontName=SANS_B, bulletColor=INDIGO), bulletText=f"{n}."))
    if report.get("improvements"):
        story += [Paragraph("How to strengthen the essay", S["h2"])] + _bullets(report["improvements"])
    closing = _group("Information still to gather", _bullets(report.get("missing", []), "Nothing outstanding."))
    note = _panel([Paragraph("This report is a plan to help you write your own essay. It is built from what you told Ivy and is "
                             "not a draft for submission.", S["small"])], LAVENDER, INDIGO)
    story += closing[:-1] + [KeepTogether([closing[-1], Spacer(1, 14), note])]
    doc.build(story, canvasmaker=_Numbered)
    return buf.getvalue()


def filename(report: dict) -> str:
    n = re.sub(r"[^A-Za-z0-9]+", "-", (report.get("profile", {}).get("student_name") or "student")).strip("-") or "student"
    return f"ReachIvy-Essay-Strategy-{n}.pdf"


def disposition(report: dict) -> str:
    """Content-Disposition with an ASCII name plus the UTF-8 one (RFC 6266), so "आरव शर्मा" keeps its name."""
    import unicodedata
    from urllib.parse import quote
    name = str(report.get("profile", {}).get("student_name") or "")
    keep = "".join(ch if ch.isalnum() or unicodedata.category(ch).startswith("M") else "-" for ch in name)  # keep vowel signs
    raw = re.sub(r"-+", "-", keep).strip("-")
    out = f'attachment; filename="{filename(report)}"'
    if raw and not raw.isascii():
        out += f"; filename*=UTF-8''{quote(f'ReachIvy-Essay-Strategy-{raw}.pdf', safe='')}"
    return out
