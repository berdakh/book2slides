"""Reproducible extraction benchmark; synthetic fixtures, no model inference."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import platform

import pymupdf
from test_local_ocr import fixture
from b2s_pdf import read_pdf
from b2s_local_ocr import prepare


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=20, choices=range(1, 21), metavar="1-20")
    args = parser.parse_args()
    count = args.pages
    with TemporaryDirectory() as directory:
        root = Path(directory)
        pdf = root / "synthetic.pdf"
        fixture(pdf, count)
        start = perf_counter()
        read_pdf(pdf)
        baseline = perf_counter() - start
        start = perf_counter()
        manifest = prepare(pdf, root / "extract.zip", 1, count)
        extraction = perf_counter() - start
        calls = []

        def fake(png):
            calls.append(len(png))
            return r"E=m c^{2}"

        start = perf_counter()
        mock = prepare(pdf, root / "mock.zip", 1, count, recognize=fake)
        modeled = perf_counter() - start
        print(json.dumps(dict(
            pages=count, text_equations=count, image_equations=count,
            detected_candidates=sum(len(p["equations"]) for p in manifest["pages"]),
            figure_crops=sum(len(p["figures"]) for p in manifest["pages"]),
            mock_recognizer_calls=len(calls),
            mock_valid_suggestions=sum("suggested_latex" in e for p in mock["pages"] for e in p["equations"]),
            baseline_seconds=round(baseline, 3), archive_seconds=round(extraction, 3),
            mock_pipeline_seconds=round(modeled, 3), archive_bytes=(root / "extract.zip").stat().st_size,
            python=platform.python_version(), pymupdf=pymupdf.VersionBind), indent=2))


if __name__ == "__main__":
    main()
