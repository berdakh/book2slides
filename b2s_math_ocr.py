"""Conservative PDF math recovery and opt-in isolated CPU image recognition.

All outputs are candidates, not authoritative LaTeX. No automatic model downloads.
"""
from collections import Counter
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


def native_candidate(page, box):
    """Recover simple linear expressions, unambiguous scripts and single flat fractions.

    Refuse complex stacking, stretchy glyphs, missing Unicode, multiple baselines and
    unsupported symbols rather than silently inventing structural notation.
    """
    import pymupdf as pdf
    raw = page.get_text("rawdict", clip=pdf.Rect(box),
                        flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES)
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
