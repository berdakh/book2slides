"""Conservative PDF math recovery and opt-in isolated CPU image recognition.

All outputs are candidates, not authoritative LaTeX. No automatic model downloads.
"""
from collections import Counter
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys

MATH_FONT = re.compile(r"CM(?:MI|SY|EX|R)\d|(?:STIX|Math|MSAM|MSBM|LMMath)", re.I)
STRONG_FONT = re.compile(r"CM(?:MI|SY|EX)\d|(?:Math|MSAM|MSBM|LMMath)", re.I)
MATH_MARK = re.compile(r"[=≈∑∫≤≥√∂∞±∥≠]")
CODE_FONT = re.compile(r"mono|courier|inconsolata|consolas|menlo|typewriter|cmtt|lmtt|sourcecode", re.I)
MATH_WORDS = {"softmax", "sin", "cos", "tan", "sinh", "cosh", "tanh", "exp", "log", "ln",
              "lim", "min", "max", "argmax", "argmin", "det"}
EQ_NUMBER = re.compile(r"\(\d+(?:\.\d+)*[a-z]?\)")
SYMBOLS = dict(zip("αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ",
                   [chr(92) + name for name in
                    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi o pi rho sigma tau upsilon phi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega".split()]))
SYMBOLS.update({"ο": "o", "−": "-", "×": r"\times", "·": r"\cdot", "≤": r"\leq", "≥": r"\geq",
                "≠": r"\neq", "≈": r"\approx", "±": r"\pm", "∞": r"\infty",
                "∂": r"\partial", "⊤": r"\top", "∥": r"\Vert", "∈": r"\in"})
# A candidate may not contain arbitrary TeX commands (no file I/O, macros or packages).
COMMANDS = set("""alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi
pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma
Phi Psi Omega times cdot le leq ge geq ne neq approx pm mp infty partial top Vert vert in notin subset subseteq
supset supseteq cup cap land lor neg forall exists sum prod int iint iiint oint lim log ln exp sin cos tan
min max arg det dim ker mod bmod pmod frac dfrac tfrac sqrt left right middle big Big bigg Bigg lvert rvert
lVert rVert langle rangle lceil rceil lfloor rfloor mathrm mathbf mathit mathcal mathbb mathsf mathtt
operatorname text overline underline hat widehat bar vec dot ddot tilde widetilde begin end ldots cdots vdots
ddots quad qquad , ; : ! space sin cos tan sinh cosh tanh to rightarrow leftarrow Rightarrow Leftrightarrow
rightarrow mapsto equiv sim simeq propto perp parallel nabla ell hbar overbrace underbrace binom cases
boxed overset underset stackrel mathop limits nolimits ddag dagger emptyset angle circ ast star bullet""".split())
ENVIRONMENTS = {"matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "cases",
                "aligned", "gathered", "smallmatrix", "split"}


def equation_regions(page, exclusions):
    """Group nearby centered display-math fragments; never split a stacked expression."""
    import pymupdf as pdf
    bounds = page.rect * page.derotation_matrix
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
    candidates = []
    lines = []
    numbers = []
    prose = []
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            spans = line["spans"]
            value = "".join(s["text"] for s in spans).strip()
            box = pdf.Rect(line["bbox"])
            if not value or any(box.intersects(r) for r in exclusions):
                continue
            # Fixed-pitch code is not the same as display math. Some PDFs omit
            # the fixed-pitch flag, so inspect the font name as well.
            if all(s["flags"] & 8 or CODE_FONT.search(s["font"]) for s in spans):
                continue
            if EQ_NUMBER.fullmatch(value) and box.x0 > bounds.width * .72 + bounds.x0:
                numbers.append(box)
                continue
            roman = " ".join(s["text"] for s in spans if not STRONG_FONT.search(s["font"]))
            words = [w for w in re.findall(r"[A-Za-z]{3,}", roman) if w.lower() not in MATH_WORDS]
            if len(value) > 120 or len(words) >= 3:
                prose.append(box)
                continue
            lines.append((spans, value, box))
    for spans, value, box in lines:
        size = max(s["size"] for s in spans)
        math_font = any(MATH_FONT.search(s["font"]) for s in spans)
        strong = any(STRONG_FONT.search(s["font"]) for s in spans)
        centered = abs((box.x0 + box.x1) / 2 - (bounds.x0 + bounds.x1) / 2) < bounds.width * .23
        symbol = bool(MATH_MARK.search(value)) and len(value.split()) <= 16
        named = value.lower() in MATH_WORDS
        # Reject inline radicals and math fragments sitting on a prose baseline.
        # A math line touching another formula is permitted; this guard uses
        # only long prose lines, never other math fragments.
        if any(min(r.y1, box.y1)-max(r.y0, box.y0) >= min(r.height, box.height)*.25
               and (r.width > bounds.width*.20 or
                    max(0, r.x0-box.x1, box.x0-r.x1) < size*1.0)
               or (abs((r.y0+r.y1-box.y0-box.y1)/2) < size*1.1
                   and max(0, r.x0-box.x1, box.x0-r.x1) < size*.5)
               for r in prose):
            continue
        if ((math_font or named) and centered and len(value.split()) <= 16) or (symbol and
                (centered or (len(value.split()) <= 7 and len(value) <= 42))):
            candidates.append((box, value, size, strong or symbol))
    groups = []
    for box, value, size, seed in sorted(candidates, key=lambda item: item[0].y0):
        matches = []
        for i, group in enumerate(groups):
            other, _, font, _ = group
            gap = max(0, other.y0-box.y1, box.y0-other.y1)
            horizontal_gap = max(0, other.x0-box.x1, box.x0-other.x1)
            if gap <= max(size, font)*1.15 and horizontal_gap <= max(size, font)*1.6:
                matches.append(i)
        combined = (pdf.Rect(box), [value], size, seed)
        for i in reversed(matches):
            other, words, font, active = groups.pop(i)
            combined = (combined[0] | other, words+combined[1], max(combined[2], font),
                        combined[3] or active)
        groups.append(combined)
    for box, values, size, seed in groups:
        numbered = any(box.y0-size <= (number.y0+number.y1)/2 <= box.y1+size
                       and number.x0 > box.x1 for number in numbers)
        if seed and box.height <= (max(180, 12*size) if numbered else max(100, 6*size)):
            # Extra margin protects large brackets, fraction rules and accent ink.
            padded = (box + (-2,-2,2,2)) & bounds
            if not any(padded.intersects(r) for r in exclusions):
                yield padded, " ".join(values)


def safe_latex(value):
    """Accept bounded math-only text, not a LaTeX document or arbitrary macros."""
    value = str(value).strip()
    if len(value) > 4096 or not value or "^^" in value or any(c in value for c in "$%#\x00\r\n\t"):
        raise ValueError("Enter one nonempty mathematical expression (no delimiters or document commands).")
    if any(ord(c) < 32 for c in value):
        raise ValueError("Control characters are not allowed.")
    commands = re.findall(r"\\([A-Za-z]+|.)", value)
    if any(c not in COMMANDS and c not in ("\\", "{", "}", "|", "_", " ") for c in commands):
        raise ValueError("Unsupported LaTeX command; use math-only notation.")
    # Reject unmatched trailing slashes and unbalanced groups/environments.
    if len(value) - len(value.rstrip("\\")) == 1:
        raise ValueError("Incomplete LaTeX command.")
    stack = []
    for token in re.finditer(r"\\(?:begin|end)\{([^{}]+)\}|\\.|[{}]", value):
        item = token.group()
        if item.startswith(r"\begin") or item.startswith(r"\end"):
            env = token.group(1)
            if env not in ENVIRONMENTS:
                raise ValueError("Unsupported math environment.")
            if item.startswith(r"\begin"):
                stack.append(env)
            elif not stack or stack.pop() != env:
                raise ValueError("Unbalanced environment.")
        elif item == "{":
            stack.append("{")
        elif item == "}" and (not stack or stack.pop() != "{"):
            raise ValueError("Unbalanced braces.")
    if stack:
        raise ValueError("Unbalanced braces or environments.")
    return value


def _atom(ch):
    mapped = SYMBOLS.get(ch, ch)
    return mapped + (" " if mapped.startswith(chr(92)) else "")



# Computer Modern math encodings are font-specific. Do not apply these mappings
# to arbitrary PDF fonts, which may reuse the same character codes differently.
_TEX_BASIC = re.compile(r"^(?:CMR|CMMI|CMSY|CMBX|MSBM)\d+$")
_TEX_EXTENSION = re.compile(r"^CMEX\d+$")
_TEX_FAMILY = re.compile(r"^(?:CMR|CMMI|CMSY|CMBX|CMMIB|CMEX|MSBM|MSAM)\d+$")
_PLAIN_MATH = re.compile(r"[A-Za-z0-9=+*/().,<>;:!\[\]|-]")
_MAX_GLYPHS = 512
PDF_RECOGNIZER_VERSION = 3


@dataclass(frozen=True)
class _Glyph:
    char: str
    font: str
    x: float
    y: float
    size: float
    right: float
    token: str = ""


def _fail_geometry():
    raise ValueError("Ambiguous mathematical geometry or font encoding; use image OCR or review manually.")


def _tex_atom(g):
    if g.token:
        return g.token
    c = g.char
    if not (_PLAIN_MATH.fullmatch(c) or c in SYMBOLS):
        _fail_geometry()
    if g.font.startswith("CMBX"):
        if not c.isascii() or not c.isalnum():
            _fail_geometry()
        return r"\mathbf{" + c + "}"
    if g.font.startswith("MSBM"):
        # The standard AMS blackboard-bold encoding covers upper-case Latin.
        if not re.fullmatch("[A-Z]", c):
            _fail_geometry()
        return r"\mathbb{" + c + "}"
    if g.font.startswith("CMR") and c.isascii() and c.isalpha():
        return r"\mathrm{" + c + "}"
    return _atom(c)


def _tex_line(glyphs, depth=0):
    """Parse one baseline and explicitly nested, geometrically attached scripts."""
    if not glyphs or depth > 2:
        _fail_geometry()
    size = max(g.size for g in glyphs)
    main = sorted((g for g in glyphs if g.size >= size*.90), key=lambda g: g.x)
    base = Counter(round(g.y, 1) for g in main).most_common(1)[0][0]
    if any(abs(g.y-base) > size*.16 for g in main):
        _fail_geometry()
    if any(b.x < a.x + min(a.size, b.size)*.07 for a,b in zip(main,main[1:])):
        _fail_geometry()
    attachments = {g: {"_": [], "^": []} for g in main}
    for g in sorted((g for g in glyphs if g not in attachments), key=lambda g: g.x):
        # A proper script must be distinctly smaller and vertically displaced.
        # Assign by horizontal position, not by the PDF span emission order.
        if not size*.36 <= g.size <= size*.84 or abs(g.y-base) < size*.065:
            _fail_geometry()
        owners = [a for a in main if a.x < g.x and g.x >= a.right-size*.35]
        if not owners:
            _fail_geometry()
        owner = owners[-1]
        if owner.char in "=+-,;./(" and not owner.token:
            _fail_geometry()
        attachments[owner]["^" if g.y < base else "_"].append(g)
    output = []
    i = 0
    while i < len(main):
        atom = main[i]
        # Upright named operators have one contiguous roman run. Canonicalize
        # to \mathrm (source \operatorname cannot be inferred from glyphs).
        j = i
        while j < len(main):
            g = main[j]
            if (not g.font.startswith("CMR") or not g.char.isascii() or
                    not g.char.isalpha() or g.token or any(attachments[g].values()) or
                    (j > i and g.x-main[j-1].right > size*.25)):
                break
            j += 1
        if j-i > 1:
            word = "".join(g.char for g in main[i:j])
            if word.lower() not in MATH_WORDS:
                _fail_geometry()
            output.append(r"\mathrm{" + word + "}")
            i = j
            continue
        output.append(_tex_atom(atom))
        for marker in ("_", "^"):
            script = attachments[atom][marker]
            if script:
                if min(g.x for g in script) > atom.right+size*.55:
                    _fail_geometry()
                output.append(marker+"{"+_tex_line(script, depth+1)+"}")
        i += 1
    return "".join(output).strip()


# CMEX encodes some large operators as ASCII letters because these are font
# slots, not actual text. Restrict decoding to the matching font and geometry.
_LARGE_OPERATORS = {"X": (r"\sum", .95, "stack"), "P": (r"\sum", .75, "side"),
                    "Z": (r"\int", 1.35, "integral")}


def _operator_tokens(glyphs, size):
    ops = [g for g in glyphs if g.font == "CMEX10" and g.char in _LARGE_OPERATORS]
    if len(ops) > 4:
        _fail_geometry()
    # Closely spaced integral signs may be a single multi-integral operator.
    for a,b in zip(sorted(ops,key=lambda g:g.x),sorted(ops,key=lambda g:g.x)[1:]):
        if a.char==b.char=="Z" and b.x-a.right<size*.15:
            _fail_geometry()
    used = set()
    tokens = []
    for op in sorted(ops,key=lambda g:g.x):
        command, offset, kind = _LARGE_OPERATORS[op.char]
        base = op.y+op.size*offset
        # Require a following operand on the actual mathematical baseline
        # or a second recognized operator on that same baseline.
        body = [g for g in glyphs if g not in ops and g.size >= size*.9
                and g.x >= op.right-size*.08 and abs(g.y-base)<=size*.20]
        later_ops = [g for g in ops if g.x>op.x and
                     abs(g.y+g.size*_LARGE_OPERATORS[g.char][1]-base)<=size*.20]
        if not body and not later_ops:
            _fail_geometry()
        boundary=min([g.x for g in body+later_ops])
        if boundary-op.right > size*3:
            _fail_geometry()
        selected = {"_": [], "^": []}
        for g in glyphs:
            if g in ops or g.size >= size*.90:
                continue
            dy=(g.y-base)/size
            if kind=="stack":
                fits=op.x-size*.22<=g.x<boundary and g.right<=boundary+size*.12
                mark="^" if -1.65<=dy<=-.72 else "_" if .65<=dy<=1.6 else None
            elif kind=="side":
                fits=op.right-size*.12<=g.x<boundary and g.right<=boundary+size*.12
                mark="^" if -.85<=dy<=-.22 else "_" if .12<=dy<=.70 else None
            else:
                fits=op.right-size*.12<=g.x<boundary and g.right<=boundary+size*.12
                mark="^" if -1.5<=dy<=-.70 else "_" if .55<=dy<=1.35 else None
            if fits and mark:
                if g in used:
                    _fail_geometry()
                selected[mark].append(g)
        token=command
        for mark in ("_","^"):
            group=selected[mark]
            if group:
                value=_tex_line(group)
                token+=mark+"{"+value+"}"
                used.update(group)
        # Centered sum and side-limit sum differ visually. TeX chooses the
        # appropriate style inside a fraction; retain the original notation.
        right=max([op.right]+[g.right for group in selected.values() for g in group])
        tokens.append(_Glyph("", "", op.x, base, op.size, right, token+" "))
    return [g for g in glyphs if g not in ops and g not in used]+tokens


def _matrix_token(glyphs, size):
    extensions=[g for g in glyphs if _TEX_EXTENSION.fullmatch(g.font)]
    if not extensions:
        return glyphs
    # Only one fully matched, known delimiter pair, bounded to rectangular
    # two/three-row grids. Extensible braces/cases and unknown codes abstain.
    if any(g.font!="CMEX10" for g in extensions):
        return glyphs
    xvals=sorted({round(g.x,1) for g in extensions})
    if len(xvals)!=2:
        return glyphs
    left=sorted([g for g in extensions if abs(g.x-xvals[0])<.1],key=lambda g:g.y)
    right=sorted([g for g in extensions if abs(g.x-xvals[1])<.1],key=lambda g:g.y)
    codes=("".join(g.char for g in left),"".join(g.char for g in right))
    delimiters={("\x12","\x13"):"pmatrix",("\x14","\x15"):"bmatrix",
                ("\uf8eb\uf8ed","\uf8f6\uf8f8"):"pmatrix"}
    env=delimiters.get(codes)
    if env is None or len(left)!=len(right):
        return glyphs
    if any(abs(a.y-b.y)>size*.12 for a,b in zip(left,right)):
        _fail_geometry()
    lo=max(g.right for g in left); hi=min(g.x for g in right)
    inside=[g for g in glyphs if g not in extensions and lo-size*.1<=g.x<hi]
    main=sorted([g for g in inside if g.size>=size*.90],key=lambda g:(g.y,g.x))
    rows=[]
    for g in main:
        if not rows or abs(g.y-rows[-1][0].y)>size*.13:
            rows.append([])
        rows[-1].append(g)
    if not 2<=len(rows)<=3:
        return glyphs
    if len(left)==2 and len(rows)!=3 or len(left)==1 and len(rows)!=2:
        _fail_geometry()
    centers=[sum(g.y for g in row)/len(row) for row in rows]
    gaps=[b-a for a,b in zip(centers,centers[1:])]
    if any(not size*.9<=gap<=size*1.6 for gap in gaps) or max(gaps)-min(gaps)>size*.2:
        _fail_geometry()
    # Split on inter-column whitespace; require equal nonempty cells and
    # column-centre alignment across all rows before serializing as a matrix.
    cells=[]
    for row,y in zip(rows,centers):
        row=sorted(row,key=lambda g:g.x)
        groups=[[row[0]]]
        for g in row[1:]:
            if g.x-groups[-1][-1].right>size*.72:
                groups.append([])
            groups[-1].append(g)
        cells.append(groups)
    n=len(cells[0])
    if not 1<=n<=4 or any(len(row)!=n for row in cells):
        _fail_geometry()
    # A two-row parenthesized single column is indistinguishable from a binomial.
    if env=="pmatrix" and len(rows)==2 and n==1:
        _fail_geometry()
    column_centers=[]
    for col in range(n):
        values=[(row[col][0].x+row[col][-1].right)/2 for row in cells]
        if max(values)-min(values)>size*.26:
            _fail_geometry()
        column_centers.append(sum(values)/len(values))
    # Attach smaller script glyphs to the nearest row and preceding cell.
    for g in inside:
        if g in main:
            continue
        rid=min(range(len(centers)),key=lambda i:abs(g.y-centers[i]))
        if abs(g.y-centers[rid])>size*.65:
            _fail_geometry()
        row=cells[rid]
        cid=min(range(n),key=lambda i:abs(g.x-column_centers[i]))
        # Glyph must start near the right edge of that cell and not invade
        # another column. _tex_line verifies its script attachment.
        if g.x<row[cid][0].x or g.x>row[cid][-1].right+size*.55:
            _fail_geometry()
        row[cid].append(g)
    value=r"\begin{"+env+"}"+r"\\".join("&".join(_tex_line(cell) for cell in row) for row in cells)+r"\end{"+env+"}"
    baseline=sum(centers)/len(centers)
    outside=[g for g in glyphs if g not in inside and g not in extensions]
    if any(g.size>=size*.9 and abs(g.y-baseline)>size*.2 for g in outside):
        _fail_geometry()
    if any(g.right>hi+size*.16 for g in inside):
        _fail_geometry()
    return outside+[_Glyph("","",left[0].x,baseline,size,right[0].right,value)]


def _tex_candidate(page, box, spans):
    """Bounded grammar: one fraction, one radical, paired CM parentheses.

    All geometry is local to the crop. Every nonspace glyph and stroke must be
    accounted for. Unsupported operators, accents and ambiguous grids still abstain.
    """
    import pymupdf as pdf
    glyphs = []
    for span in spans:
        font = span["font"].split("+")[-1]
        if not (_TEX_BASIC.fullmatch(font) or _TEX_EXTENSION.fullmatch(font)):
            _fail_geometry()
        for c in span["chars"]:
            if c["c"] != " " and (not c["c"].isspace() or _TEX_EXTENSION.fullmatch(font)):
                glyphs.append(_Glyph(c["c"], font, *c["origin"],
                                     span["size"], c["bbox"][2]))
    if not glyphs or len(glyphs) > _MAX_GLYPHS:
        _fail_geometry()
    size = max(g.size for g in glyphs)
    rect = pdf.Rect(box)
    drawings = []
    for drawing in page.get_drawings():
        bounds = drawing["rect"]
        if rect.contains(bounds):
            drawings.append(drawing)
        elif rect.intersects(bounds+(-.25,-.25,.25,.25)):
            _fail_geometry()
    rules = []
    for drawing in drawings:
        r = drawing["rect"]
        if (r.width <= 4 or r.height >= 1.5 or len(drawing["items"]) != 1
                or drawing["items"][0][0] != "l"):
            _fail_geometry()
        rules.append(r)
    if len(rules)>2:
        _fail_geometry()
    glyphs = _operator_tokens(glyphs, size)
    if not rules:
        glyphs = _matrix_token(glyphs, size)
    # A Computer Modern radical is allowed only when its own vinculum is
    # present and the entire radicand fits below that rule.
    roots = [g for g in glyphs if g.char == "√" and g.font.startswith("CMSY")]
    if len(roots) > 1:
        _fail_geometry()
    if roots:
        root = roots[0]
        bars = [r for r in rules if abs(r.x0-root.right) <= size*.22
                and abs(r.y0-root.y) <= size*.20]
        if len(bars) != 1:
            _fail_geometry()
        bar = bars[0]
        radicand = [g for g in glyphs if g != root and bar.x0-size*.07 <= g.x < bar.x1
                    and bar.y0+size*.20 < g.y < bar.y0+size*1.8]
        if not radicand or max(g.right for g in radicand) > bar.x1+size*.18:
            _fail_geometry()
        value = _tex_line(radicand)
        baseline = Counter(round(g.y, 1) for g in radicand if g.size >= size*.90).most_common(1)
        if not baseline:
            _fail_geometry()
        glyphs = [g for g in glyphs if g != root and g not in radicand]
        glyphs.append(_Glyph("", "", root.x, baseline[0][0], root.size, bar.x1,
                             r"\sqrt{" + value + "}"))
        rules.remove(bar)
    if rules:
        if len(rules)!=1:
            _fail_geometry()
        rule = rules[0]
        inside = [g for g in glyphs if rule.x0-size*.08 <= g.x < rule.x1]
        upper = [g for g in inside if g.y < rule.y0-size*.065]
        lower = [g for g in inside if g.y > rule.y1+size*.22]
        if not upper or not lower or len(inside)!=len(upper)+len(lower):
            _fail_geometry()
        if max(g.right for g in inside) > rule.x1+size*.22:
            _fail_geometry()
        numerator, denominator = _tex_line(upper), _tex_line(lower)
        outside = [g for g in glyphs if g not in inside]
        extensions = [g for g in outside if _TEX_EXTENSION.fullmatch(g.font)]
        outer_base = [g for g in outside if g not in extensions and g.size >= size*.90]
        y = Counter(round(g.y,1) for g in outer_base).most_common(1)
        base = y[0][0] if y else rule.y0+size*.25
        if not rule.y0-size*.1 <= base <= rule.y1+size*.5:
            _fail_geometry()
        token = r"\frac{" + numerator + "}{" + denominator + "}"
        left, right = rule.x0, rule.x1
        if extensions:
            # These are the specific Computer Modern fixed-size extension
            # font codes for a left/right large parenthesis, not arbitrary
            # controls. Require a matched pair enclosing exactly the fraction.
            if len(extensions)!=2:
                _fail_geometry()
            a,b = sorted(extensions,key=lambda g:g.x)
            if (a.char,b.char)!=("\x12","\x13") or a.right>rule.x0+size*.1 or (
                    b.x<rule.x1-size*.1 or rule.x0-a.x>size*1.6 or
                    b.x-rule.x1>size*.6 or abs(a.y-b.y)>size*.15):
                _fail_geometry()
            token = r"\left(" + token + r"\right)"
            left,right = a.x,b.right
            outside = [g for g in outside if g not in extensions]
        glyphs = outside+[_Glyph("", "", left, base, size, right, token)]
    if any(_TEX_EXTENSION.fullmatch(g.font) for g in glyphs):
        _fail_geometry()
    if not any(g.token or g.char in "=+−-*/<>≤≥≈" or g.char in SYMBOLS for g in glyphs):
        _fail_geometry()
    return safe_latex(_tex_line(glyphs))


def native_candidate(page, box):
    """Recover bounded math from glyph geometry and recognized font encodings.

    Computer Modern supports styled vectors, nested scripts, a fraction and
    a radical with a matched pair of large parentheses. Unsupported layouts
    and ambiguous glyphs abstain; all predictions still require review.
    """
    import pymupdf as pdf
    raw = page.get_text("rawdict", clip=pdf.Rect(box),
                        flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES)
    spans = [span for block in raw["blocks"] for line in block.get("lines", [])
             for span in line["spans"]]
    if any(_TEX_FAMILY.fullmatch(span["font"].split("+")[-1]) for span in spans):
        return _tex_candidate(page, box, spans)
    chars = []
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if re.search(r"CMEX|MathExtension", span["font"], re.I):
                    raise ValueError("Stretchy or structural math glyphs require image OCR or manual LaTeX.")
                font = span["font"]
                if re.search(r"MSBM|Blackboard|DoubleStruck|MathScript|MathFraktur", font, re.I) or (
                        span["flags"] & 16 and any(ch["c"].isalpha() for ch in span["chars"])):
                    raise ValueError("Styled mathematical vectors or number sets require review to preserve their notation.")
                for ch in span["chars"]:
                    if not ch["c"].isspace():
                        chars.append((ch["c"], ch["origin"][0], ch["origin"][1], span["size"]))
    if not chars:
        raise ValueError("No embedded mathematical text. Select image OCR or enter LaTeX.")
    if any(c not in SYMBOLS and not re.fullmatch(r"[A-Za-z0-9=+*/().,<>;:!\[\]|-]", c)
           for c, *_ in chars):
        raise ValueError("Unmapped mathematical glyph; use image OCR or review manually.")
    rules = [d["rect"] for d in page.get_drawings()
             if pdf.Rect(box).contains(d["rect"]) and d["rect"].width > 4
             and d["rect"].height < 1.5 and len(d["items"]) == 1
             and d["items"][0][0] == "l"]
    if rules:
        if len(rules) != 1:
            raise ValueError("Multiple structural rules; use image OCR.")
        rule = rules[0]
        # A single horizontal rule with flat text above AND below can be a fraction.
        # The sides must lie outside the rule, not on an overlapping baseline.
        size = max(c[3] for c in chars)
        inside = [c for c in chars if rule.x0-size*.12 <= c[1] < rule.x1]
        upper = [c for c in inside if c[2] < rule.y0-size*.1]
        lower = [c for c in inside if c[2] > rule.y1+size*.35]
        outside = [c for c in chars if c not in inside]
        if not upper or not lower or len(upper)+len(lower) != len(inside):
            raise ValueError("Ambiguous horizontal rule; use image OCR.")
        def flat(group):
            if (max(c[2] for c in group)-min(c[2] for c in group) > size*.15
                    or any(c[3] < size*.9 for c in group)):
                raise ValueError("Nonlinear fraction components; use image OCR.")
            return "".join(_atom(c[0]) for c in sorted(group, key=lambda x: x[1])).strip()
        if outside and (max(c[2] for c in outside)-min(c[2] for c in outside) > size*.15
                        or any(not rule.y0-size*.1 <= c[2] <= rule.y1+size*.5 for c in outside)):
            raise ValueError("Ambiguous fraction baseline; use image OCR.")
        left = [c for c in outside if c[1] < rule.x0]
        right = [c for c in outside if c[1] >= rule.x1]
        return safe_latex((flat(left) if left else "") + r"\frac{" + flat(upper) + "}{" +
                          flat(lower) + "}" + (flat(right) if right else ""))
    largest = max(size for _, _, _, size in chars)
    main = [c for c in chars if c[3] >= largest*.92]
    base = Counter(round(c[2], 1) for c in main).most_common(1)[0][0]
    if any(abs(c[2]-base) > largest*.18 for c in main):
        raise ValueError("Multiple baselines (possibly fractions or matrices); use image OCR.")
    if not any(c[0] in "=+−-*/<>≤≥≈" or c[0] in SYMBOLS for c in main):
        raise ValueError("No clear linear math structure; use image OCR or manual review.")
    smaller = [c[3] for c in chars if c[3] < largest*.92]
    if smaller and min(smaller) < max(smaller)*.86:
        raise ValueError("Nested or mixed-size indices require mathematical review.")
    components = []
    scripts = []
    def flush():
        if scripts:
            for mark in ("_", "^"):
                v = "".join(_atom(x[0]) for m, x in scripts if m == mark).strip()
                if v:
                    components[-1] += mark+"{"+v+"}"
            scripts.clear()
    for ch in sorted(chars, key=lambda c: (c[1], -c[3])):
        c, x, y, s = ch
        if s >= largest*.92 and abs(y-base) <= largest*.18:
            flush()
            components.append(_atom(c))
        elif components and s < largest*.92 and abs(y-base) > largest*.06 and x >= min(q[1] for q in main):
            scripts.append(("^" if y < base else "_", ch))
        else:
            raise ValueError("Ambiguous indices or stacked text; use image OCR.")
    flush()
    return safe_latex("".join(components).strip())


def image_candidate(crop, timeout=120, threads=4):
    """Use explicitly configured pix2tex interpreter and local trusted weights."""
    python = os.environ.get("B2S_MATH_PYTHON")
    weights = os.environ.get("B2S_MATH_WEIGHTS")
    if not python or not weights or not Path(python).is_file() or not Path(weights).is_file():
        raise ValueError("Configure B2S_MATH_PYTHON and B2S_MATH_WEIGHTS with an installed pix2tex environment and local weights.")
    if not 1 <= threads <= 16 or not 1 <= timeout <= 600:
        raise ValueError("Use 1–16 CPU threads and a 1–600 second timeout.")
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS=str(threads),
               MKL_NUM_THREADS=str(threads), OPENBLAS_NUM_THREADS=str(threads),
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", NO_ALBUMENTATIONS_UPDATE="1",
               TORCH_FORCE_WEIGHTS_ONLY_LOAD="1")
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "HF_TOKEN"):
        env.pop(key, None)
    try:
        result = subprocess.run([python, str(Path(__file__).resolve()), "--worker",
                                 str(Path(crop).resolve()), str(Path(weights).resolve()),
                                 str(threads)], env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError(f"CPU image OCR timed out after {timeout}s; original crop retained.") from None
    if result.returncode:
        raise ValueError("CPU image OCR failed: " + (result.stderr.strip().splitlines() or ["worker exited"])[-1][:500])
    try:
        return safe_latex(json.loads(result.stdout)["latex"])
    except (KeyError, json.JSONDecodeError):
        raise ValueError("CPU image OCR returned invalid output.") from None


def _worker(crop, weights, threads):
    # Linux: stop child if the research kernel is killed during inference.
    if sys.platform.startswith("linux"):
        import ctypes
        if ctypes.CDLL(None).prctl(1, 9, 0, 0, 0) != 0 or os.getppid() == 1:
            raise RuntimeError("Cannot establish worker cancellation.")
    import socket
    def offline(*args, **kwargs):
        raise OSError("Network disabled in math OCR worker")
    socket.create_connection = offline
    socket.socket.connect = offline
    socket.socket.connect_ex = offline
    from contextlib import redirect_stdout
    with redirect_stdout(sys.stderr):
        import torch
        torch.set_num_threads(int(threads))
        torch.manual_seed(7)
        torch.set_num_interop_threads(1)
        from PIL import Image
        from munch import Munch
        from pix2tex import cli
        cli.clipboard.copy = lambda _: None
        # Older pix2tex passes torch tensors directly to tokenizer.decode.
        # Recent tokenizers require Python integer lists.
        def token2str(tokens, tokenizer):
            if tokens.ndim == 1:
                tokens = tokens[None, :]
            decoded = [tokenizer.decode(row.detach().cpu().long().tolist()) for row in tokens]
            return ["".join(x.split(" ")).replace("Ġ", " ").replace("[EOS]", "")
                    .replace("[BOS]", "").replace("[PAD]", "").strip() for x in decoded]
        cli.token2str = token2str
        # Force restricted tensor-only deserialization, even on older torch.
        original_load = torch.load
        def safe_load(*args, **kwargs):
            kwargs["weights_only"] = True
            return original_load(*args, **kwargs)
        torch.load = safe_load
        model_dir = Path(cli.__file__).parent / "model"
        model = cli.LatexOCR(Munch(config=str(model_dir/"settings"/"config.yaml"),
                                  checkpoint=weights, no_cuda=True, no_resize=False))
        with Image.open(crop) as img, torch.inference_mode():
            latex = model(img.convert("RGB"))
    print(json.dumps({"latex": latex}))


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        _worker(*sys.argv[2:])
    else:
        raise SystemExit("Internal worker; use b2s_research_pipeline math-recognize.")
