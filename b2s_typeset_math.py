"""CPU-only display-math images for LibreOffice's visually reliable PPTX path.

Source PDF and Markdown remain untouched. No external providers or downloads.
The regular PowerPoint export remains editable OMML. Only standalone display
math is replaced; inline math retains the native/linear compatibility path.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

from b2s_math_ocr import safe_latex

MAX_EQUATIONS = 150


def _checked_math(raw):
    # The existing math-only command allowlist forbids I/O and custom macros.
    # Require exact whitelisted environments even if TeX accepts whitespace
    # between a command and its argument.
    value = safe_latex(raw.strip())
    for m in re.finditer(r"\\(?:begin|end)\b", value):
        if not re.match(r"\{(?:matrix|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|cases|aligned|gathered|smallmatrix|split)\}",
                        value[m.end():]):
            raise ValueError("Only explicit math environments are allowed in typeset export.")
    return value


def _render_math(formulas, work, pdflatex):
    """Return relative images and natural size; batch into one restricted TeX run."""
    if not formulas:
        return {}
    if not pdflatex:
        raise ValueError("LibreOffice typeset PPTX requires a local pdflatex installation.")
    import pymupdf as pdf
    from PIL import Image
    formulas = list(dict.fromkeys(_checked_math(x) for x in formulas))
    if len(formulas)>MAX_EQUATIONS:
        raise ValueError(f"Split the lecture: at most {MAX_EQUATIONS} distinct display equations.")
    with tempfile.TemporaryDirectory(prefix="b2s-typeset-") as temp:
        temp=Path(temp)
        tex=(r"\documentclass[12pt]{article}"+"\n"+
             r"\usepackage{amsmath,amssymb,bm}"+"\n"+
             r"\setlength{\textwidth}{840pt}\setlength{\textheight}{730pt}"+"\n"+
             r"\pdfpagewidth=1000pt\pdfpageheight=900pt" +"\n"+
             r"\pagestyle{empty}\begin{document}"+"\n"+
             "\n".join(r"\["+f+r"\]\newpage" for f in formulas)+"\n"+
             r"\end{document}")
        (temp/"equations.tex").write_text(tex,encoding="utf-8")
        env=dict(os.environ,openin_any="p",openout_any="p",
                 TEXMFOUTPUT=str(temp),OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="2")
        # Do not leak provider credentials to the child process.
        for key in ("ANTHROPIC_API_KEY","OPENAI_API_KEY","GEMINI_API_KEY"):
            env.pop(key,None)
        result=subprocess.run([pdflatex,"-no-shell-escape","-interaction=nonstopmode",
                               "-halt-on-error","equations.tex"],cwd=temp,env=env,
                              capture_output=True,text=True,timeout=120)
        if result.returncode or not (temp/"equations.pdf").is_file():
            raise ValueError("Display equation could not be typeset by local TeX. Correct its LaTeX. "+
                             (result.stdout+result.stderr)[-900:])
        if re.search(r"Overfull \\[hv]box",result.stdout):
            raise ValueError("An equation exceeds the typesetting page; shorten or split it.")
        dirpath=Path(work)/"b2s-typeset-equations"
        if dirpath.exists():
            raise ValueError("Reserved build resource name: b2s-typeset-equations")
        dirpath.mkdir()
        paths={}
        with pdf.open(temp/"equations.pdf") as document:
            if len(document)!=len(formulas):
                raise ValueError("Typesetting page count did not match the equations.")
            for page,value in zip(document,formulas):
                # Render the equation ink and its local margin, not a full page.
                pix=page.get_pixmap(matrix=pdf.Matrix(2,2),colorspace=pdf.csGRAY,alpha=False)
                gray=Image.frombytes("L",(pix.width,pix.height),pix.samples)
                box=gray.point(lambda p: 255 if p<235 else 0).getbbox()
                if box is None or min(box[0],box[1],pix.width-box[2],pix.height-box[3])<4:
                    raise ValueError("Blank or clipped equation; correct its LaTeX.")
                rect=pdf.Rect(*(v/2 for v in box))+(-3,-3,3,3)
                name=sha256(value.encode()).hexdigest()[:24]+".png"
                path=dirpath/name
                page.get_pixmap(matrix=pdf.Matrix(10,10),clip=rect,alpha=False).save(path)
                # Roughly 24 pt equation typography; cap long/tall expressions.
                scale=min(2.0,7.6*72/rect.width,2.0*72/rect.height)
                paths[value]=(path.relative_to(work).as_posix(),rect.width*scale/72)
        return paths


def typeset_display_math(ast, work, pdflatex):
    """Replace only standalone display Math paragraphs with a rendered image."""
    transformed=deepcopy(ast)
    targets=[]
    other=0
    def walk(node,in_notes=False):
        nonlocal other
        if isinstance(node,dict):
            kind=node.get("t"); c=node.get("c")
            if kind=="Div" and "notes" in c[0][1]:
                in_notes=True
            if (kind in ("Para","Plain") and not in_notes and len(c)==1
                    and c[0].get("t")=="Math" and c[0]["c"][0]["t"]=="DisplayMath"):
                raw=c[0]["c"][1]
                targets.append((node,_checked_math(raw)))
                return
            if kind=="Math":
                other+=1
            for v in node.values():walk(v,in_notes)
        elif isinstance(node,list):
            for v in node:walk(v,in_notes)
    walk(transformed)
    images=_render_math([value for _,value in targets],work,pdflatex)
    for node,value in targets:
        rel,width=images[value]
        node["c"]=[{"t":"Image","c":[["",[],[["width",f"{width:.3f}in"]]],
                                      [],
                                      [rel,""]]}]
    return transformed,{"typeset_display_equations":len(targets),
                        "typeset_unique_images":len(images),
                        "remaining_math_expressions":other}
