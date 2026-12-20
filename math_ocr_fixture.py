"""Build original scientific PDF fixtures with independently authored LaTeX ground truth."""
from pathlib import Path
import json, subprocess, tempfile, io, hashlib
import pymupdf as fitz
from PIL import Image, ImageChops, ImageFilter

FORMULAS = [
("linear",r"y=mx+b"),("fraction",r"p=\frac{a}{a+b}"),("greek_subscript",r"\sigma_i^2=\alpha_i+\beta_i"),
("softmax",r"p_i=\frac{e^{z_i}}{\sum_{j=1}^{n}e^{z_j}}"),("integral",r"\int_0^1 x^2\,dx=\frac{1}{3}"),("root_no_equals",r"\sqrt{x^2+y^2}"),
("attention",r"\mathrm{softmax}\left(\frac{QK^{\top}}{\sqrt{d_k}}\right)V"),
("matrix",r"A=\begin{pmatrix}1&2\\3&4\end{pmatrix}"),("cases",r"f(x)=\begin{cases}x^2&x\geq0\\-x&x<0\end{cases}"),
("partial",r"\frac{\partial L}{\partial w}=2(w-y)"),("sum",r"S=\sum_{k=1}^{N}k^2"),
("norm",r"\lVert x\rVert_2=\sqrt{\sum_{i=1}^{n}x_i^2}")
]
TITLES=["Linear models and probability","Probability and calculus","Attention and piecewise models","Optimization and vector norms"]
def ink_rect(page):
    pix=page.get_pixmap(matrix=fitz.Matrix(3,3),alpha=False)
    gray=Image.frombytes("RGB",(pix.width,pix.height),pix.samples).convert("L")
    ink=gray.point(lambda p: 255 if p<230 else 0)
    x0,y0,x1,y1=ink.getbbox()
    return fitz.Rect(x0/3-2,y0/3-2,x1/3+2,y1/3+2)

def main(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    tex=r"""\documentclass[12pt]{article}
\usepackage{amsmath,amssymb}
\pagestyle{empty}
\begin{document}
"""+"\n".join(r"\[\displaystyle "+f+r"\]"+"\n"+r"\newpage" for _,f in FORMULAS)+ "\n"+r"\end{document}"
    (out/"equations.tex").write_text(tex,encoding="utf8")
    with tempfile.TemporaryDirectory() as temp:
        work=Path(temp); (work/"equations.tex").write_text(tex)
        p=subprocess.run(["pdflatex","-no-shell-escape","-interaction=nonstopmode","-halt-on-error","equations.tex"],cwd=work,capture_output=True,timeout=60)
        if p.returncode: raise RuntimeError(p.stdout.decode(errors="replace"))
        eqdoc=fitz.open(work/"equations.pdf")
        digital=fitz.open()
        entries=[]; prose=[]
        for k,title in enumerate(TITLES):
            page=digital.new_page(width=612,height=792)
            page.insert_text((48,55),title,fontsize=19,fontname="hebo")
            lead=f"Section {k+1}. These expressions describe scientific relationships."
            page.insert_text((48,83),lead,fontsize=12)
            prose.extend([{"page":k+1,"text":title},{"page":k+1,"text":lead}])
            for j in range(3):
                i=k*3+j; name,formula=FORMULAS[i]
                y=145+190*j
                label=f"Example {i+1}. Verify this expression against its reference."
                page.insert_text((48,y),label,fontsize=12)
                prose.append({"page":k+1,"text":label})
                clip=ink_rect(eqdoc[i])
                scale=min(1.28,440/clip.width,115/clip.height)
                w,h=clip.width*scale,clip.height*scale
                rect=fitz.Rect(306-w/2,y+54-h/2,306+w/2,y+54+h/2)
                page.show_pdf_page(rect,eqdoc,i,clip=clip)
                # Equation 6 has no relation operator: detection should not assume '='.
                entries.append({"id":name,"page":k+1,"box":list(rect),"latex":formula,"kind":"display"})
            end="Review every symbol before using a mathematical expression in a lecture."
            page.insert_text((48,755),end,fontsize=11)
            prose.append({"page":k+1,"text":end})
        digital.save(out/"digital.pdf",deflate=True)
        scan=fitz.open()
        for p in digital:
            pix=p.get_pixmap(dpi=150,alpha=False)
            img=Image.frombytes("RGB",(pix.width,pix.height),pix.samples).convert("L").filter(ImageFilter.GaussianBlur(.45))
            buf=io.BytesIO(); img.save(buf,format="PNG")
            pg=scan.new_page(width=p.rect.width,height=p.rect.height)
            pg.insert_image(pg.rect,stream=buf.getvalue())
        scan.save(out/"scan.pdf",deflate=True)
        eqdoc.close(); digital.close();scan.close()
    for variant in ("digital","scan"):
        dest=out/f"crops-{variant}";dest.mkdir(exist_ok=True)
        with fitz.open(out/f"{variant}.pdf") as doc:
            for f in entries:
                # Ground truth is independent of converter; 3pt margin prevents cutoff.
                box=fitz.Rect(f["box"])+(-3,-3,3,3)
                doc[f["page"]-1].get_pixmap(clip=box,dpi=250,alpha=False).save(dest/f'{f["id"]}.png')
    ref={"formulas":entries,"prose":prose,"variants":["digital","scan"],"pdf_sha256":{v:hashlib.sha256((out/f"{v}.pdf").read_bytes()).hexdigest() for v in ("digital","scan")}}
    (out/"truth.json").write_text(json.dumps(ref,indent=2),encoding="utf8")
    print(f"Generated {len(entries)} displayed formulas, {len(prose)} prose anchors, 2 x 4 pages.")
if __name__=="__main__":
    import sys
    main(sys.argv[1] if len(sys.argv)>1 else "fixtures")
