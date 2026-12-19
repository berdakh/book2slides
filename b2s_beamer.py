"""Export a published Book2Slides lecture as editable Beamer source."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from b2s_draft import load
from b2s_figures import settings
from b2s_layout import Canvas, expression, formula
from b2s_theme import Design, THEMES


TEXT = dict(zip(r"\{}$&#_%^~", (
    r"\textbackslash{}", r"\{", r"\}", r"\$", r"\&", r"\#", r"\_",
    r"\%", r"\textasciicircum{}", r"\textasciitilde{}")))
TEXT.update({"−": r"\ensuremath{-}", "×": r"\ensuremath{\times}",
             "≤": r"\ensuremath{\leq}", "≥": r"\ensuremath{\geq}",
             "→": r"\ensuremath{\to}", "≈": r"\ensuremath{\approx}"})
MATH_COMMANDS = frozenset("""
frac dfrac tfrac sqrt sum prod int iint oint lim log ln exp sin cos tan min max
cdot times div pm mp ast le leq ge geq ne neq approx sim equiv in notin
subset subseteq supset supseteq cup cap emptyset infty partial nabla forall exists
rightarrow leftarrow to mapsto left right langle rangle lvert rvert vert
quad qquad ldots cdots dots mathrm mathbf mathit mathsf mathcal mathbb
hat widehat bar overline vec tilde widetilde dot ddot
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa
lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi
omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
""".split())


def escape(text):
    return " ".join("".join(TEXT.get(char, char) for char in text).split())


def native_math(source):
    value = " ".join(expression(source).split())
    if "^^" in value:
        return None
    tokens = re.findall(r"\\(?:[a-zA-Z]+|.)", value)
    plain = re.sub(r"\\(?:[a-zA-Z]+|.)", "", value)
    if (any(token[1:] not in MATH_COMMANDS and token not in (r"\,", r"\!", r"\{", r"\}") for token in tokens)
            or not re.fullmatch(r"[A-Za-z0-9_{}^+=*/().,;:<>|!\[\]\s-]+", plain)):
        return None
    return value


def graphic(path):
    return rf"\includegraphics[width=\linewidth,height=.47\textheight,keepaspectratio]{{{path}}}"


def export_source(folder, target):
    from PIL import Image

    if target.exists():
        raise ValueError("Choose a new Beamer output directory.")
    board = load(folder / "storyboard.json")
    if board.get("status") != "approved" or not board.get("slides"):
        raise ValueError("Approve and publish the lecture before exporting Beamer.")
    figures_file = folder / "figures.json"
    figures = {item["slide"]: item for item in load(figures_file)} if figures_file.is_file() else {}
    frames, notes = [], []
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "beamer"
        assets = stage / "assets"
        assets.mkdir(parents=True)
        for index, row in enumerate(board["slides"], 1):
            stem = f"assets/slide-{index:03}"
            title = escape(row["title"])
            narration = row["notes"].strip()
            content = [r"\begin{frame}[t]", rf"\frametitle{{{title}}}",
                       *[escape(line) + r"\par" for line in row["body"].splitlines() if line.strip()]]
            equation = folder / "visuals" / f"slide-{index:03}.tex"
            if equation.is_file():
                source = equation.read_text(encoding="utf8").strip()
                math = native_math(source)
                if math:
                    content.append(r"\[" + math + r"\]")
                else:
                    png, _, _ = formula(source)
                    (stage / (stem + ".png")).write_bytes(png)
                    content.extend([graphic(stem + ".png"), "% Original equation: " + escape(source)])
            elif row["id"] in figures:
                fig = figures[row["id"]]
                visual = fig["visual"]
                suffix = Path(fig["path"]).suffix.lower()
                if Path(visual).name != visual or suffix not in (".png", ".jpg", ".jpeg"):
                    raise ValueError(f"Invalid published figure on slide {index}.")
                with Image.open(folder / (visual + suffix)) as image:
                    width, height = image.size
                    left, top, right, bottom = settings(fig.get("view", {}))["crop"]
                    image.crop((width*left//100, height*top//100, width-width*right//100,
                                height-height*bottom//100)).convert("RGBA").save(stage / (stem + ".png"))
                content.append(graphic(stem + ".png"))
                caption = " · ".join(filter(None, (fig.get("caption"), fig.get("reference"))))
                if caption:
                    content.append(r"{\scriptsize " + escape(caption) + r"\par}")
            elif "science" in row:
                from b2s_science import draw
                theme = THEMES[Design().theme]
                canvas = Canvas(None, index)
                draw(canvas, row["science"], theme, theme.ink, theme.accent)
                canvas.preview.crop((35, 218, 930, 508)).save(stage / (stem + ".png"))
                content.append(graphic(stem + ".png"))
            elif row.get("visual") or "equation_edit" in row:
                raise ValueError(f"Missing published visual on slide {index}. Republish the lecture.")
            content.extend([r"\note{" + escape(narration) + "}", r"\end{frame}"])
            frames.append("\n".join(content))
            notes.append(f"## Slide {index} — {row['title']}\n\n{narration}")
        preamble = r"""\documentclass[aspectratio=169]{beamer}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage{amsmath}
\setbeameroption{hide notes}
% Change 'hide notes' to 'show notes' to include narration pages in the PDF.
\setbeamertemplate{navigation symbols}{}
\begin{document}
"""
        (stage / "lecture.tex").write_text(preamble + "\n\n".join(frames) + "\n\\end{document}\n", encoding="utf8")
        (stage / "narration.md").write_text("\n\n".join(notes) + "\n", encoding="utf8")
        stage.rename(target)


def compile_pdf(target):
    engine = shutil.which("pdflatex")
    if not engine:
        raise ValueError(f"Beamer source saved in {target}. Install texlive-latex-recommended and lmodern to compile it.")
    log = target / "build.log"
    try:
        with log.open("wb") as output:
            for _ in range(2):
                result = subprocess.run(
                    [engine, "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode",
                     "-file-line-error", "lecture.tex"],
                    cwd=target, stdout=output, stderr=subprocess.STDOUT, timeout=90)
                if result.returncode:
                    raise ValueError(f"TeX Live compilation failed. Source and build log are saved in {target}.")
    except subprocess.TimeoutExpired:
        raise ValueError(f"TeX Live timed out. Source and build log are saved in {target}.") from None
    if not (target / "lecture.pdf").is_file():
        raise ValueError(f"TeX Live did not produce lecture.pdf. See {log}.")


def run(args):
    parser = argparse.ArgumentParser(prog="book2slides beamer")
    parser.add_argument("lecture", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source-only", action="store_true")
    options = parser.parse_args(args)
    try:
        export_source(options.lecture, options.output)
        if not options.source_only:
            compile_pdf(options.output)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
    print(options.output)
