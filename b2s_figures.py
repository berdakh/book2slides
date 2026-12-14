"""Local textbook figure selection and non-destructive display settings."""
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

AUTO_FLAG = "Check automatically matched figure and caption."
PLACEMENTS = ("auto", "side", "wide", "full")
DEFAULT = dict(placement="auto", crop=[0, 0, 0, 0], scale=100, x=50, y=50)


def settings(value):
    if not isinstance(value, dict) or set(value) - DEFAULT.keys():
        raise ValueError("Invalid figure settings")
    result = {**DEFAULT, **value}
    if any(type(result[k]) is not int or not 0<=result[k]<=100 for k in ("x","y")):
        raise ValueError("Use horizontal and vertical positions from 0 to 100%.")
    crop = result["crop"]
    if (result["placement"] not in PLACEMENTS or type(result["scale"]) is not int
            or not 25 <= result["scale"] <= 100 or not isinstance(crop, list)
            or len(crop) != 4 or any(type(n) is not int or n < 0 for n in crop)
            or crop[0]+crop[2] > 95 or crop[1]+crop[3] > 95):
        raise ValueError("Keep at least 5% of each dimension and use a size from 25 to 100%.")
    return result


def catalog(blocks):
    result = {}
    for key, block in blocks.items():
        for i, fig in enumerate(block["figures"]):
            if "sha256" not in fig:
                continue
            path = unquote(urlsplit(fig["path"]).path)
            if Path(path).suffix.lower() not in (".png", ".jpeg", ".jpg"):
                continue
            result[f"{key}-fig{i}"] = dict(
                source=key, path=path, sha256=fig["sha256"],
                caption=fig["caption"] or fig["alt"] or Path(path).name,
                alt=fig["alt"], label=fig["label"],
                reference=f"{block['file']} · L{block['start']}–{block['end']}")
            if "pdf" in fig:
                item = result[f"{key}-fig{i}"]
                item["pdf"] = fig["pdf"]
                item["reference"] = f"{block['file']} · p. {block['start']}"
    return result


def checked_path(root, item):
    if "pdf" in item:
        from b2s_pdf import fingerprint, render_page
        meta = item["pdf"]
        source = (root / meta["file"]).resolve()
        if not source.is_relative_to(root) or fingerprint(source)!=item["sha256"]:
            raise ValueError("PDF changed. Review the textbook again.")
        return Path(item["path"]),render_page(source,meta["page"],meta["box"],1800)
    path = (root / item["path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Missing or unsafe textbook figure")
    data = path.read_bytes()
    if sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Changed figure. Review the textbook again.")
    return path, data


def place(row, key, item, options):
    ids = list(row["source_ids"])
    if item["source"] not in ids:
        ids.append(item["source"])
    updated = dict(row, source_ids=ids, visual=key, figure_view=settings(options))
    if updated.get("layout") not in ("figure", "worked-example"):
        updated.pop("layout", None)
    return updated


def figure_entry(row, item):
    entry = dict(figure=item["path"], caption=item["caption"], reference=item["reference"],
                 figure_view=settings(row.get("figure_view", {})))
    if "pdf" in item:
        entry["visual_kind"] = item["pdf"]["kind"]
    return entry


def words(text):
    return set(re.findall(r"[^\W\d_]{4,}", text.casefold())) - {
        "this", "that", "with", "from", "figure", "these", "which", "show", "shows", "what"}


def match(rows, blocks):
    """Choose a unique best slide per unused image. Never displace another visual."""
    images = catalog(blocks)
    used = {row["visual"] for row in rows}
    pairs = []
    terms_by_key = {k:words(v["caption"]+" "+v["alt"]) for k,v in images.items()}
    for i, row in enumerate(rows):
        if row["visual"] or row.get("locked") or row.get("layout"):
            continue
        ids = row["source_ids"]
        refs = {ref for k in ids for ref in blocks[k]["refs"]}
        terms = words(row["title"]+" "+row["body"])
        for key, item in images.items():
            if key in used:
                continue
            direct = item["source"] in ids
            linked = bool(item["label"] and item["label"] in refs)
            overlap = len(terms & terms_by_key[key])
            if direct or linked or overlap >= 3:
                pairs.append((100*linked+50*direct+min(20, overlap), i, key))
    best = {}
    for score, i, key in pairs:
        for index in (i, key):
            old, count = best.get(index, (-1, 0))
            if score >= old:
                best[index] = (score, count+1 if score == old else 1)
    for score, i, key in pairs:
        if best[i] == best[key] == (score, 1):
            rows[i] = place(rows[i], key, images[key], {})
            rows[i]["review"] = rows[i]["review"] + [AUTO_FLAG]
