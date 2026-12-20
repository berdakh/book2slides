"""Measure proposed CPU math OCR on the original scientific fixture."""
import argparse
import json
from pathlib import Path
import resource
import tempfile
import time

from b2s_pdf import engine
from b2s_research_pipeline import ResearchRun, read_json
from test_math_ocr import normalize


def benchmark(fixtures):
    truth = read_json(fixtures/"truth.json")["formulas"]
    result = {"variant": "digital", "equations": len(truth), "results": []}
    with tempfile.TemporaryDirectory() as temp:
        start = time.perf_counter()
        run = ResearchRun.create(fixtures/"digital.pdf", temp, "1-4")
        run.extract()
        run.visuals()
        result["extract_and_visuals_seconds"] = round(time.perf_counter()-start, 3)
        assets = [a for a in read_json(run.artifact("visuals"))["assets"] if a["kind"] == "Equation"]
        result["detected_crops"] = len(assets)
        start = time.perf_counter()
        run.recognize_math()
        result["native_recognition_seconds"] = round(time.perf_counter()-start, 3)
        reviews = run.math_reviews()
        for target in truth:
            rect = engine().Rect(target["box"])
            eligible = [a for a in assets if a["page"] == target["page"]]
            asset = max(eligible, key=lambda a: (engine().Rect(a["box"]) & rect).get_area(), default=None)
            if asset:
                crop = engine().Rect(asset["box"])
                coverage = (crop & rect).get_area()/rect.get_area()
                ratio = crop.get_area()/rect.get_area()
                review = reviews[asset["path"]]
                latex = review["latex"]
            else:
                coverage = ratio = 0
                review = {"status": "missing", "error": "", "seconds": 0}
                latex = ""
            result["results"].append({"id": target["id"], "page": target["page"],
                "coverage": round(coverage, 4), "area_ratio": round(ratio, 4),
                "crop_pass": coverage >= .9 and ratio <= 2,
                "reference": target["latex"], "latex": latex,
                "exact_normalized": bool(latex and normalize(latex) == normalize(target["latex"])),
                "status": review["status"], "error": review["error"], "seconds": review["seconds"]})
        result["good_crops"] = sum(r["crop_pass"] for r in result["results"])
        result["exact"] = sum(r["exact_normalized"] for r in result["results"])
        result["attempted"] = sum(bool(r["latex"]) for r in result["results"])
        result["maxrss_kib_linux"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = benchmark(args.fixtures)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f'{report["good_crops"]}/{report["equations"]} crops; '
          f'{report["exact"]}/{report["equations"]} normalized exact LaTeX; '
          f'{report["attempted"]} attempted.')
