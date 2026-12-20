"""Original CPU-only matrix, summation and integral benchmark (digital PDFs)."""
import argparse
import json
from pathlib import Path
import benchmark_math_ocr_v2 as v2

DEVELOPMENT = [
    ("numeric_matrix", r"A=\begin{pmatrix}1&2\\3&4\end{pmatrix}"),
    ("letter_matrix", r"\mathbf{M}=\begin{bmatrix}a&b\\c&d\end{bmatrix}"),
    ("three_by_three", r"A=\begin{pmatrix}1&0&2\\3&4&5\\6&7&8\end{pmatrix}"),
    ("column_vector", r"\mathbf{x}=\begin{pmatrix}x_1\\x_2\\x_3\end{pmatrix}"),
    ("signed_matrix", r"\mathbf{A}=\begin{bmatrix}-1&12\\3&-4\end{bmatrix}"),
    ("sum", r"S=\sum_{i=1}^{n}i^2"),
    ("softmax_sum", r"p_i=\frac{e^{z_i}}{\sum_{j=1}^{n}e^{z_j}}"),
    ("sum_left", r"\sum_{k=0}^{m}a_k=1"),
    ("definite_integral", r"\int_0^1 x^2\,dx=\frac{1}{3}"),
    ("integral_function", r"I=\int_a^b f(x)\,dx"),
    ("indefinite_integral", r"\int x\,dx=\frac{x^2}{2}+C"),
    ("double_sum", r"F=\sum_{i=1}^n\sum_{j=1}^m a_{ij}"),
    ("limit", r"\lim_{x\to0}\frac{\sin x}{x}=1"),
    ("cases", r"f(x)=\begin{cases}x&x>0\\-x&x<0\end{cases}"),
]
CHALLENGE = [
    ("different_signed_matrix", r"B=\begin{bmatrix}2&-7\\10&11\end{bmatrix}"),
    ("bracket_vector", r"\mathbf{u}=\begin{bmatrix}a_1\\a_2\end{bmatrix}"),
    ("expression_cells", r"D=\begin{pmatrix}a+b&c\\d&e+f\end{pmatrix}"),
    ("sum_shifted", r"T=\sum_{k=2}^{M}(k+1)"),
    ("integral_negative_lower", r"J=\int_{-1}^{2}(t+3)\,dt"),
    ("mixed_operators", r"\sum_{k=1}^m k+\int_a^b g(t)\,dt"),
    ("binomial", r"\binom{n}{k}"),
    ("four_rows", r"\begin{pmatrix}1&2&3&4\\5&6&7&8\\9&0&1&2\\3&4&5&6\end{pmatrix}"),
    ("double_integral", r"\iint f(x,y)\,dx\,dy"),
    ("determinant", r"\left|\begin{matrix}1&2\\3&4\end{matrix}\right|"),
]

def normalize(value):
    # Explicit thin spacing is visually inferred, not recoverable source syntax.
    return v2.normalize(value.replace(r"\,", ""))

def generate(out):
    return v2.generate(out, DEVELOPMENT, CHALLENGE)

def measure(out, baseline=None):
    return v2.measure(out, baseline, normalize_fn=normalize)

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    make=sub.add_parser("generate"); make.add_argument("directory",type=Path)
    run=sub.add_parser("measure"); run.add_argument("directory",type=Path)
    run.add_argument("--baseline-module",type=Path)
    run.add_argument("--output",type=Path)
    args=p.parse_args()
    if args.command=="generate":
        print(generate(args.directory))
    else:
        result=measure(args.directory,args.baseline_module)
        if args.output:
            with args.output.open("x") as f: json.dump(result,f,indent=2)
        print(json.dumps({k:v for k,v in result.items() if k!="rows"},indent=2))
        for row in result["rows"]:
            print(row["id"],"EXACT" if row["exact"] else "WRONG" if row["candidate"] else "ABSTAIN",row["candidate"] or row.get("error",""))
