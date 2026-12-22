"""LaTeX for slides: display math as images, simple inline math as real text runs."""
from dataclasses import dataclass
from functools import lru_cache
import re

from latex2mathml.symbols_parser import convert_symbol
import pymupdf
import ziamath

ziamath.config.svg2 = False    # Plain paths; MuPDF ignores <use> glyph references.
DOUBLE = dict(zip("CHNPQRZ", "ℂℍℕℙℚℝℤ"))
ACCENTS = {"hat": "\u0302", "widehat": "\u0302", "bar": "\u0304", "overline": "\u0304", "tilde": "\u0303",
           "widetilde": "\u0303", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308"}
UPRIGHT = {"text", "mathrm", "operatorname", "textbf", "mathsf", "texttt", "textrm"}
STYLE = {"boldsymbol", "mathbf", "bm", "textbf", "pmb"}
KEEP = {"mathcal", "mathit", "displaystyle", "textstyle", "left", "right", "big", "Big", "bigl", "bigr", "Bigl",
        "Bigr", "limits", "nolimits"}
NAMES = "sin cos tan sinh cosh tanh exp log ln max min arg det dim ker rank tr sup inf lim Pr span diag sgn cov var".split()
SPECIAL = {",": "\u2009", ";": " ", ":": " ", "!": "", " ": " ", "quad": "  ", "qquad": "   ", "{": "{", "}": "}",
           "%": "%", "_": "_", "#": "#", "&": "&", "|": "‖", "lVert": "‖", "rVert": "‖", "Vert": "‖",
           "lvert": "|", "rvert": "|", "vert": "|", "mid": " | ", "top": "⊤", "colon": ":", "ldots": "…", "dots": "…",
           "cdots": "⋯", "langle": "⟨", "rangle": "⟩", "to": "→", "le": "≤", "ge": "≥", "ne": "≠", "neq": "≠",
           "prime": "′", "lbrace": "{", "rbrace": "}", "backslash": "\\"}
SPACED = set("=<>≤≥≠≈∈∉⊂⊆→⇒⇔≡∼∝:")


class Unsupported(ValueError):
    pass


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    script: int = 0     # -1 subscript, 1 superscript
    math: bool = False


def tokens(source):
    return re.findall(r"\\[a-zA-Z]+\*?|\\.|[{}^_]|\s+|.", source)


def argument(items):
    while items and items[0].isspace():
        items.pop(0)
    if not items:
        raise Unsupported("missing argument")
    first = items.pop(0)
    if first != "{":
        if first.startswith("\\") and first[1:] in UPRIGHT | STYLE | set(ACCENTS) | {"mathbb", "mathcal"}:
            return [first, "{", *argument(items), "}"]
        return [first]
    depth, group = 1, []
    while items:
        token = items.pop(0)
        depth += (token == "{") - (token == "}")
        if not depth:
            return group
        group.append(token)
    raise Unsupported("unbalanced braces")


def plain(items):
    return "".join(r.text for r in parse(items))


def parse(items, bold=False, script=0, upright=False):
    items, runs = list(items), []

    def add(text, italic=False):
        runs.append(Run(text, bold, italic, script, True))

    while items:
        token = items.pop(0)
        if token in "{}":
            continue
        if token.isspace():
            if upright:
                add(" ")
            continue
        if token in ("^", "_"):
            if script:
                raise Unsupported("nested sub/superscript")
            group = argument(items)
            if group == ["'"] or group == ["\\prime"]:
                add("′")
            else:
                runs.extend(parse(group, bold, 1 if token == "^" else -1, upright))
            continue
        if token.startswith("\\"):
            name = token[1:].rstrip("*") if len(token) > 2 else token[1:]
            if name in STYLE:
                runs.extend(parse(argument(items), True, script, upright or name == "textbf"))
            elif name in UPRIGHT:
                runs.extend(parse(argument(items), bold, script, True))
            elif name == "mathbb":
                add("".join(DOUBLE.get(c, c) for c in plain(argument(items))))
            elif name in ACCENTS:
                inner = plain(argument(items))
                if len(inner) != 1:
                    raise Unsupported(f"\\{name} over more than one symbol")
                add(inner+ACCENTS[name], True)
            elif name in ("frac", "tfrac", "dfrac"):
                top, bottom = argument(items), argument(items)
                for i, part in enumerate((top, bottom)):
                    inner = parse(part, bold, script, upright)
                    wrap = len("".join(r.text for r in inner if not r.script)) > 1
                    if i:
                        add("/")
                    if wrap:
                        add("(")
                    runs.extend(inner)
                    if wrap:
                        add(")")
            elif name == "sqrt":
                inner = parse(argument(items), bold, script, upright)
                wrap = len("".join(r.text for r in inner)) > 1
                add("√(" if wrap else "√")
                runs.extend(inner)
                if wrap:
                    add(")")
            elif name in SPECIAL:
                add(SPECIAL[name])
            elif name in NAMES:
                add(name+("\u2009" if items and items[0] not in ("^", "_", "(", "{") else ""))
            elif name in KEEP:
                if name in ("left", "right") and items and items[0] == ".":
                    items.pop(0)
            else:
                code = convert_symbol("\\"+name)
                if not code:
                    raise Unsupported(f"\\{name}")
                char = chr(int(code, 16))
                if char in SPACED and not script:
                    char = f" {char} "
                elif not char.isalpha() and char in "+−×⋅·⊕∪∩" and not script:
                    char = f" {char} "
                add(char, char.isalpha() and char.islower())
            continue
        if token == "&":
            raise Unsupported("alignment")
        if token == "-":
            token = "−"
        if token in "+−" and runs and not script and runs[-1].text.strip()[-1:] not in tuple("=(,[") + ("",):
            token = f" {token} "
        elif token in SPACED and not script and not upright:
            token = f" {token} "
        elif token == ",":
            token = ", " if not script else ","
        add(token, token.isalpha() and not upright)
    return runs


def inline(source):
    joined = []
    for run in parse(tokens(source.strip())):
        last = joined[-1] if joined else None
        if last and (last.bold, last.italic, last.script) == (run.bold, run.italic, run.script):
            last.text = re.sub(" {2,}(?=\\S)", " ", last.text+run.text) if last.text.strip() else last.text+run.text
        else:
            joined.append(run)
    return joined


def rich(text):
    """Split '**bold** and $x_i$' into runs."""
    runs = []
    for i, part in enumerate(re.split(r"(?<!\\)\$", text)):
        if i % 2:
            runs.extend(inline(part))
        else:
            for j, chunk in enumerate(re.split(r"\*\*", part.replace("\\$", "$"))):
                if chunk:
                    runs.append(Run(chunk, bold=bool(j % 2)))
    if len(re.findall(r"(?<!\\)\$", text)) % 2:
        raise Unsupported("unmatched $")
    return runs


def tidy(latex):
    """Work around constructs that ziamath draws badly."""
    source = latex.strip().strip("$").strip()
    source = re.sub(r"(?<!\\)((?:\\\\)*)\\\|", r"\1\\Vert ", source)       # Norm bars, but not a row break before "|".
    source = re.sub(r"\\[bB]igg?[lrm]?\s*(?=\\[a-zA-Z])", "", source)      # Sizes only work on plain delimiters.
    source = re.sub(r":\s*=", r"\\coloneqq ", source)
    return re.sub(r"(=|\\Rightarrow|\\le|\\ge)\s*-\s*(?=[\w\\])", r"\1{-}", source)    # Unary minus.


@lru_cache(maxsize=512)
def display(latex, color="#17324D"):
    """Return PNG bytes and the size in points at a 28 pt math size."""
    source = tidy(latex)
    try:
        svg = ziamath.Latex(source, size=28, color=color).svg()
        with pymupdf.open(stream=svg.encode(), filetype="svg") as doc:
            page = doc[0]
            width, height = page.rect.width, page.rect.height
            if not 0 < width < 6000 or not 0 < height < 3000:
                raise Unsupported("equation has no usable size")
            pix = page.get_pixmap(matrix=pymupdf.Matrix(5, 5), alpha=True)
    except Unsupported:
        raise
    except Exception as exc:    # ziamath raises many internal types on bad LaTeX
        raise Unsupported(f"{type(exc).__name__}: {exc}") from exc
    if pix.is_unicolor:
        raise Unsupported("equation rendered blank")
    return pix.tobytes("png"), width, height
