"""CPU-only TeX math benchmark, including a separate post-development challenge set.

This generates original synthetic pages; no textbook PDFs or model weights needed.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import re
import resource
import subprocess
import sys
import tempfile
import time

import pymupdf as pdf

# LaTeX source is the independent oracle, not the recognizer's output.
DEVELOPMENT = [
    ("styled_linear", r"\mathbf{y}=\mathbf{W}\mathbf{x}+\mathbf{b}"),
    ("nested_dimension", r"\mathbf{h}_i\in\mathbb{R}^{p_v}"),
    ("multihead", r"\mathbf{h}_i=f(\mathbf{W}_i^{(q)}\mathbf{q},\mathbf{W}_i^{(k)}\mathbf{k},\mathbf{W}_i^{(v)}\mathbf{v})\in\mathbb{R}^{p_v}"),
    ("scaled_dot_product", r"\operatorname{softmax}\left(\frac{\mathbf{Q}\mathbf{K}^{\top}}{\sqrt{d}}\right)\mathbf{V}\in\mathbb{R}^{n\times v}"),
    ("fraction_root_subscript", r"\mathbf{a}=\frac{\mathbf{x}^{\top}\mathbf{y}}{\sqrt{d_k}}"),
    ("summation_fraction", r"p_i=\frac{e^{z_i}}{\sum_{j=1}^{n} e^{z_j}}"),
    ("large_radical", r"\sqrt{x^2+y^2}"),
    ("nested_scripts", r"x^{p_v}=y_{i_j}"),
    ("upright_operator", r"\mathrm{softmax}(x)=y"),
    ("fraction_scripts", r"\alpha=\frac{x_i^2+y}{z_j}"),
    ("bold_fraction", r"\mathbf{x}=\frac{a}{b+c}"),
    ("bold_greek", r"\mathbf{x}+\bm{\alpha}=\mathbf{y}"),
    ("overline", r"\overline{a}=b"),
    ("accent_hat", r"\hat{x}=y"),
    ("styled_dimensions", r"\mathbf{A}\in\mathbb{R}^{m\times n}"),
]
CHALLENGE = [
    ("sequence_state", r"\mathbf{u}_{t-1}=\mathbf{A}\mathbf{u}_t+\mathbf{c}"),
    ("nested_shape", r"\mathbf{B}\in\mathbb{R}^{r_s\times c_t}"),
    ("nested_siblings", r"x^{a_b+c_d}=z"),
    ("fraction_mixed_scripts", r"g=\frac{a^2}{b_i+c^2}"),
    ("root_simple", r"y=\sqrt{d}"),
    ("attention_variant", r"\operatorname{softmax}\left(\frac{\mathbf{q}\mathbf{k}^{\top}}{\sqrt{d}}\right)=\mathbf{z}"),
    ("two_fractions", r"m=\frac{a}{b}+\frac{c}{d}"),
    ("two_roots", r"a=\sqrt{x}+\sqrt{y}"),
    ("matrix", r"\mathbf{M}=\begin{pmatrix}1&0\\0&1\end{pmatrix}"),
    ("bold_digits", r"\mathbf{z}=\mathbf{1}+\mathbf{2}"),
]


def normalize(value):
    # Same typography and script hierarchy are required. The two upright
    # softmax spellings produce the same printed glyphs; explicitly equate
    # only that operator. Do not equate algebraically different expressions.
    value = re.sub(r"\s+", "", value)
    value = value.replace(r"\operatorname{softmax}", r"\mathrm{softmax}")
    return re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", value)


def generate(out, development=DEVELOPMENT, challenge=CHALLENGE):
    from math_ocr_fixture import ink_rect
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    entries = [(name, latex, kind) for kind, group in
               (("development", development), ("challenge", challenge))
               for name, latex in group]
    tex = (r"\documentclass[12pt]{article}"+"\n"+r"\usepackage{amsmath,amssymb,bm}"+"\n"+
           r"\pagestyle{empty}\begin{document}"+"\n"+
           "\n".join(r"\["+latex+r"\]\newpage" for _,latex,_ in entries)+
           "\n"+r"\end{document}")
    (out/"advanced.tex").write_text(tex, encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        work=Path(temp)
        (work/"advanced.tex").write_text(tex, encoding="utf-8")
        result=subprocess.run(["pdflatex","-no-shell-escape","-interaction=nonstopmode",
                               "-halt-on-error","advanced.tex"], cwd=work,
                              capture_output=True,timeout=90)
        (out/"compile.log").write_bytes(result.stdout+result.stderr)
        if result.returncode:
            raise RuntimeError("TeX fixture failed; see "+str(out/"compile.log"))
        (out/"advanced.pdf").write_bytes((work/"advanced.pdf").read_bytes())
    records=[]
    with pdf.open(out/"advanced.pdf") as doc:
        if len(doc)!=len(entries):
            raise RuntimeError("Unexpected fixture page count")
        for i,(name,latex,kind) in enumerate(entries):
            records.append(dict(id=name,latex=latex,group=kind,page=i+1,
                                box=list(ink_rect(doc[i]))))
    (out/"truth.json").write_text(json.dumps({"pdf_sha256":hashlib.sha256(
        (out/"advanced.pdf").read_bytes()).hexdigest(),"formulas":records},indent=2))
    return out


def measure(fixture, module=None, normalize_fn=normalize):
    fixture=Path(fixture)
    truth=json.loads((fixture/"truth.json").read_text())
    if hashlib.sha256((fixture/"advanced.pdf").read_bytes()).hexdigest()!=truth["pdf_sha256"]:
        raise ValueError("Advanced PDF does not match its truth manifest")
    if module:
        # Only use a trusted local source file from a prior Book2Slides checkout.
        spec=importlib.util.spec_from_file_location("trusted_b2s_baseline", module)
        recognition=importlib.util.module_from_spec(spec)
        sys.modules[spec.name]=recognition
        spec.loader.exec_module(recognition)
    else:
        import b2s_math_ocr as recognition
    rows=[]
    start=time.perf_counter()
    with pdf.open(fixture/"advanced.pdf") as doc:
        for ref in truth["formulas"]:
            page=doc[ref["page"]-1]; expected=pdf.Rect(ref["box"])
            regions=list(recognition.equation_regions(page, []))
            region=max((pdf.Rect(r) for r,_ in regions),
                       key=lambda r:(r&expected).get_area(),default=None)
            coverage=(region&expected).get_area()/expected.get_area() if region else 0
            ratio=region.get_area()/expected.get_area() if region else 0
            row={**ref,"regions":len(regions),"coverage":round(coverage,4),
                 "area_ratio":round(ratio,4),"usable":coverage>=.90 and ratio<=2,
                 "candidate":None,"exact":False}
            if region:
                try:
                    row["candidate"]=recognition.native_candidate(page,region)
                    row["exact"]=normalize_fn(row["candidate"])==normalize_fn(ref["latex"])
                except ValueError as exc:
                    row["error"]=str(exc)
            rows.append(row)
    elapsed=time.perf_counter()-start
    groups={}
    for label in ("development","challenge","all"):
        subset=[r for r in rows if label=="all" or r["group"]==label]
        attempted=sum(r["candidate"] is not None for r in subset)
        exact=sum(r["exact"] for r in subset)
        groups[label]={"total":len(subset),"usable_crops":sum(r["usable"] for r in subset),
                       "attempted":attempted,"exact":exact,"wrong":attempted-exact,
                       "abstained":len(subset)-attempted}
    return dict(groups=groups, seconds=round(elapsed,4),
                peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),
                python=platform.python_version(), platform=platform.platform(),
                pymupdf=pdf.VersionBind, pdf_sha256=truth["pdf_sha256"], rows=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    make=sub.add_parser("generate"); make.add_argument("directory",type=Path)
    run=sub.add_parser("measure"); run.add_argument("directory",type=Path)
    run.add_argument("--baseline-module",type=Path,help="Trusted local prior b2s_math_ocr.py only")
    run.add_argument("--output",type=Path)
    args=parser.parse_args()
    if args.command=="generate":
        print(generate(args.directory))
    else:
        result=measure(args.directory,args.baseline_module)
        if args.output:
            with args.output.open("x",encoding="utf-8") as f:
                json.dump(result,f,indent=2)
        print(json.dumps({k:v for k,v in result.items() if k!="rows"},indent=2))
        for row in result["rows"]:
            print(row["id"],"EXACT" if row["exact"] else
                  "WRONG" if row["candidate"] else "ABSTAIN",row["candidate"] or row.get("error",""))
