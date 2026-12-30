"""Unicode fonts for the PDF report.

The built-in PDF fonts (Helvetica, Times) only draw the Western European character set, so names such as "आरव शर्मा"
used to print as question marks. Here the report uses embedded TrueType fonts instead:

* Base fonts that look like the original design: Arial / Times New Roman (Windows), Liberation Sans / Serif (Linux,
  metric-compatible with Helvetica / Times), then DejaVu or Noto.
* Fallback fonts for words in other scripts (Devanagari and the other Indian scripts, CJK, symbols), chosen per word.
* Complex-script shaping (vowel signs, conjuncts) through HarfBuzz when the `uharfbuzz` package is installed.

Fonts are looked up in PDF_FONT_DIR (if set), backend/app/fonts, then the system font folders. If no TrueType base font
is found the report falls back to the built-in fonts and replaces unsupported characters, as before.
"""
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.fonts import addMapping
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

log = logging.getLogger("reachivy.pdf")

try:
    import uharfbuzz  # noqa: F401
    SHAPING = True
except Exception:  # pragma: no cover - depends on the install
    SHAPING = False

_DIRS = [os.getenv("PDF_FONT_DIR", ""), str(Path(__file__).parent / "fonts"),
         os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
         os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
         "/usr/share/fonts", "/usr/local/share/fonts", "/Library/Fonts", "/System/Library/Fonts"]

# (file name, sub-font index for .ttc collections). The first family whose regular and bold files exist wins.
_BASE = {
    "Sans": [
        {"": ("NotoSans-Regular.ttf", 0), "B": ("NotoSans-Bold.ttf", 0), "I": ("NotoSans-Italic.ttf", 0), "BI": ("NotoSans-BoldItalic.ttf", 0)},
        {"": ("arial.ttf", 0), "B": ("arialbd.ttf", 0), "I": ("ariali.ttf", 0), "BI": ("arialbi.ttf", 0)},
        {"": ("LiberationSans-Regular.ttf", 0), "B": ("LiberationSans-Bold.ttf", 0), "I": ("LiberationSans-Italic.ttf", 0),
         "BI": ("LiberationSans-BoldItalic.ttf", 0)},
        {"": ("DejaVuSans.ttf", 0), "B": ("DejaVuSans-Bold.ttf", 0), "I": ("DejaVuSans-Oblique.ttf", 0), "BI": ("DejaVuSans-BoldOblique.ttf", 0)},
    ],
    "Serif": [
        {"": ("times.ttf", 0), "B": ("timesbd.ttf", 0), "I": ("timesi.ttf", 0), "BI": ("timesbi.ttf", 0)},
        {"": ("LiberationSerif-Regular.ttf", 0), "B": ("LiberationSerif-Bold.ttf", 0), "I": ("LiberationSerif-Italic.ttf", 0),
         "BI": ("LiberationSerif-BoldItalic.ttf", 0)},
        {"": ("NotoSerif-Regular.ttf", 0), "B": ("NotoSerif-Bold.ttf", 0), "I": ("NotoSerif-Italic.ttf", 0), "BI": ("NotoSerif-BoldItalic.ttf", 0)},
        {"": ("DejaVuSerif.ttf", 0), "B": ("DejaVuSerif-Bold.ttf", 0), "I": ("DejaVuSerif-Italic.ttf", 0), "BI": ("DejaVuSerif-BoldItalic.ttf", 0)},
    ],
}

# Fallbacks, in order: every Indian script (Nirmala UI and Noto cover them), then wider coverage.
_FALLBACK = [
    {"": ("NotoSansDevanagari-Regular.ttf", 0), "B": ("NotoSansDevanagari-Bold.ttf", 0)},
    {"": ("Nirmala.ttc", 0), "B": ("Nirmala.ttc", 1)},
    {"": ("Nirmala.ttf", 0), "B": ("NirmalaB.ttf", 0)},
    {"": ("Lohit-Devanagari.ttf", 0), "B": ("Lohit-Devanagari.ttf", 0)},
    {"": ("mangal.ttf", 0), "B": ("mangalb.ttf", 0)},
    {"": ("NotoSansBengali-Regular.ttf", 0), "B": ("NotoSansBengali-Bold.ttf", 0)},
    {"": ("NotoSansTamil-Regular.ttf", 0), "B": ("NotoSansTamil-Bold.ttf", 0)},
    {"": ("NotoSansTelugu-Regular.ttf", 0), "B": ("NotoSansTelugu-Bold.ttf", 0)},
    {"": ("NotoSansGujarati-Regular.ttf", 0), "B": ("NotoSansGujarati-Bold.ttf", 0)},
    {"": ("NotoSansGurmukhi-Regular.ttf", 0), "B": ("NotoSansGurmukhi-Bold.ttf", 0)},
    {"": ("NotoSansKannada-Regular.ttf", 0), "B": ("NotoSansKannada-Bold.ttf", 0)},
    {"": ("NotoSansMalayalam-Regular.ttf", 0), "B": ("NotoSansMalayalam-Bold.ttf", 0)},
    {"": ("segoeui.ttf", 0), "B": ("segoeuib.ttf", 0)},
    {"": ("DejaVuSans.ttf", 0), "B": ("DejaVuSans-Bold.ttf", 0)},
    {"": ("msyh.ttc", 0), "B": ("msyhbd.ttc", 0)},
    {"": ("malgun.ttf", 0), "B": ("malgunbd.ttf", 0)},
    {"": ("seguisym.ttf", 0), "B": ("seguisym.ttf", 0)},
]


@lru_cache(maxsize=None)
def _index() -> dict:
    """Lower-case file name -> path, for every font file in the search folders (searched once)."""
    found = {}
    for d in _DIRS:
        if not d or not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for f in files:
                if f.lower().endswith((".ttf", ".ttc")):
                    found.setdefault(f.lower(), os.path.join(root, f))
    return found


def _register(name: str, spec: tuple) -> bool:
    path = _index().get(spec[0].lower())
    if not path:
        return False
    try:
        font = TTFont(name, path, subfontIndex=spec[1])
        if SHAPING:
            font.shapable = True
        pdfmetrics.registerFont(font)
        return True
    except Exception as e:  # a broken or unsupported font file: try the next one
        log.warning("pdf font %s (%s) not usable: %s", spec[0], path, e)
        return False


def _family(name: str, spec: dict) -> bool:
    if not (_register(name, spec[""]) and _register(name + "-Bold", spec["B"])):
        return False
    italic = name + "-Italic" if "I" in spec and _register(name + "-Italic", spec["I"]) else name
    bold_italic = name + "-BoldItalic" if "BI" in spec and _register(name + "-BoldItalic", spec["BI"]) else name + "-Bold"
    for bold, ital, face in ((0, 0, name), (1, 0, name + "-Bold"), (0, 1, italic), (1, 1, bold_italic)):
        addMapping(name, bold, ital, face)
    return True


class Fonts:
    def __init__(self):
        self.sans, self.serif = "Helvetica", "Times-Roman"
        self.unicode = False
        self.fallbacks: list[str] = []  # registered family names
        self._cmaps: dict[str, set] = {}
        for logical, attr in (("Sans", "sans"), ("Serif", "serif")):
            for i, spec in enumerate(_BASE[logical]):
                if _family(f"RI{logical}{i}", spec):
                    setattr(self, attr, f"RI{logical}{i}")
                    break
        self.unicode = self.sans != "Helvetica"
        if self.serif == "Times-Roman" and self.unicode:
            self.serif = self.sans  # never mix a Unicode body with built-in headings
        self._fallback_specs = list(enumerate(_FALLBACK))
        log.info("pdf fonts: sans=%s serif=%s shaping=%s", self.sans, self.serif, SHAPING)

    def bold(self, family: str) -> str:
        return family + "-Bold" if self.unicode else {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold"}[family]

    def italic(self, family: str) -> str:
        return family + "-Italic" if self.unicode else "Helvetica-Oblique"

    def cmap(self, face: str) -> set:
        if face not in self._cmaps:
            self._cmaps[face] = set(pdfmetrics.getFont(face).face.charToGlyph)
        return self._cmaps[face]

    def _next_fallback(self):
        """Register fallback families lazily, only when a character needs one (large CJK files are parsed only then)."""
        while self._fallback_specs:
            i, spec = self._fallback_specs.pop(0)
            name = f"RIFallback{i}"
            if _family(name, spec):
                self.fallbacks.append(name)
                return name
        return None

    def fallback_for(self, chars: str) -> str | None:
        """The first fallback family whose regular face has every character in `chars`."""
        need = {ord(c) for c in chars}
        for name in self.fallbacks:
            if need <= self.cmap(name):
                return name
        while (name := self._next_fallback()):
            if need <= self.cmap(name):
                return name
        return None


def _guard_mixed_words():
    """ReportLab shapes a whole word with its first fragment's font. A word mixing fonts (e.g. "आरव&nbsp;IVY") would then
    get one font's glyph ids drawn in another font: garbage. Leave such words unshaped; markup() never creates them."""
    from reportlab.platypus import paragraph
    original = paragraph.shapeFragWord
    if getattr(original, "_reachivy", False):
        return

    def shape(w, *a, **k):
        names = {f.fontName for f, _ in w[1:] if not hasattr(f, "cbDefn")}
        return original(w, *a, **k) if len(names) <= 1 else w

    shape._reachivy = True
    paragraph.shapeFragWord = shape


@lru_cache(maxsize=1)
def fonts() -> Fonts:
    if SHAPING:
        _guard_mixed_words()
    return Fonts()


_WS = re.compile(r"(\s+)")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
# The built-in fonts draw the WinAnsi set; these common characters outside it get a readable stand-in.
_ASCII = {"\u2192": "->", "\u2713": "v", "\u2212": "-", "\u2009": " ", "\u202f": " ", "\u2010": "-", "\u2011": "-"}


def _winansi(ch: str) -> bool:
    try:
        ch.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def clean(text) -> str:
    """Plain text safe for the active fonts (control characters removed; unsupported ones replaced only without Unicode fonts)."""
    s = _CTRL.sub(" ", str(text or ""))
    if fonts().unicode:
        return s
    return "".join(ch if _winansi(ch) else _ASCII.get(ch, "?") for ch in s)


def markup(text, bold: bool = False) -> str:
    """Escaped Paragraph markup; any word the base font cannot draw is set in a fallback font that can.

    A whole word goes to one font, so HarfBuzz shapes it as a unit (conjuncts and vowel signs stay correct and
    surrounding punctuation keeps matching it). <font name> resets the weight, so bold text names the bold face."""
    f = fonts()
    s = clean(text)
    if not f.unicode:
        return escape(s)
    base = f.cmap(f.sans) & f.cmap(f.serif)  # styles switch between the two bases
    suffix = "-Bold" if bold else ""
    out = []
    for tok in _WS.split(s):
        if not tok or tok.isspace() or all(ord(c) in base for c in tok):
            out.append(escape(tok))
            continue
        face = f.fallback_for(tok)
        if face:
            out.append(f'<font name="{face}{suffix}">{escape(tok)}</font>')
            continue
        # No single font has the whole word: set each unsupported character on its own.
        for ch in tok:
            alt = None if ord(ch) in base else f.fallback_for(ch)
            out.append(f'<font name="{alt}{suffix}">{escape(ch)}</font>' if alt else escape(ch))
    return "".join(out)
