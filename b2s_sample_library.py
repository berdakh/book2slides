"""Curated, opt-in official textbook downloads and an original offline sample."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import argparse
import json
import os

MAX_BYTES = 350 * 1024 * 1024
ASSETS = "https://assets.openstax.org/oscms-prodcms/media/documents/"
PUBLISHER = "https://openstax.org/details/books/"


@dataclass(frozen=True)
class Book:
    key: str
    title: str
    subject: str
    page: str = ""
    pdf: str = ""

    @property
    def publisher(self):
        return "OpenStax (Rice University)" if self.pdf else "Book2Slides original sample"

    @property
    def license_page(self):
        return self.page.replace("/details/books/", "/books/") + "/pages/preface" if self.page else ""

    @property
    def license_notice(self):
        if not self.pdf:
            return "Original scientific example with plots, text and equations."
        return ("Current publisher license: CC BY-NC-SA 4.0 — attribution, noncommercial use, "
                "and share-alike. Check the downloaded edition and individual image credits. "
                "OpenStax also states that ingestion into generative AI requires prior written permission.")


BOOKS = (
    Book("signal-analysis", "Signal Analysis — mini textbook", "Engineering / signal processing"),
    Book("calculus-volume-1", "Calculus Volume 1", "Mathematics",
         PUBLISHER + "calculus-volume-1", ASSETS + "calculus-volume-1_-_WEB.pdf"),
    Book("introductory-statistics-2e", "Introductory Statistics 2e", "Statistics",
         PUBLISHER + "introductory-statistics-2e", ASSETS + "introductory-statistics-2e_-_WEB.pdf"),
    Book("university-physics-volume-1", "University Physics Volume 1", "Physics",
         PUBLISHER + "university-physics-volume-1", ASSETS + "university-physics-volume-1_-_WEB.pdf"),
    Book("introduction-to-computer-science", "Introduction to Computer Science", "Computer science",
         PUBLISHER + "introduction-computer-science", ASSETS + "Introduction_To_Computer_Science_-_WEB.pdf"),
)


def path_for(book, folder):
    return Path(folder) / (book.key + ".pdf")


def check_pdf(path):
    import fitz
    with Path(path).open("rb") as file:
        if file.read(5) != b"%PDF-":
            raise ValueError("The publisher did not return a PDF. Open the publisher page instead.")
    with fitz.open(path) as doc:
        if doc.needs_pass or not len(doc):
            raise ValueError("Empty or password-protected PDF.")
        return len(doc)


def official_url(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname != "assets.openstax.org"
            or parts.port not in (None, 443) or parts.username or parts.password):
        raise ValueError("The download must remain on the official OpenStax asset host.")
    return url


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, official_url(newurl))


def fetch(book, folder, notify=lambda _: None, opener=None):
    """Never replace an existing cached file; validate and publish atomically."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = path_for(book, folder)
    if target.exists():
        check_pdf(target)
        return target
    with TemporaryDirectory(prefix=".sample-", dir=folder) as staging:
        stage = Path(staging)
        if not book.pdf:
            from b2s_research_pipeline import make_sample
            notify("Generating the included offline textbook…")
            candidate = make_sample(stage)
        else:
            candidate = stage / "download.pdf"
            request = Request(official_url(book.pdf), headers={"User-Agent": "Book2Slides Sample Library"})
            client = opener or build_opener(OfficialRedirect())
            with client.open(request, timeout=30) as response, candidate.open("wb") as output:
                official_url(response.geturl())
                total = int(response.headers.get("Content-Length") or 0)
                if total > MAX_BYTES:
                    raise ValueError("Textbook exceeds the download size limit.")
                received = 0
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > MAX_BYTES:
                        raise ValueError("Textbook exceeds the download size limit.")
                    output.write(chunk)
                    if received // (1024 * 1024) != (received-len(chunk)) // (1024*1024):
                        notify(f"Downloaded {received // (1024*1024)} MB" + (f" of {total//(1024*1024)} MB" if total else ""))
                if total and total != received:
                    raise ValueError("Incomplete download. Try again.")
        check_pdf(candidate)
        try:
            os.link(candidate, target)  # Same filesystem; never clobbers another download.
        except FileExistsError:
            check_pdf(target)
        return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("key", choices=[book.key for book in BOOKS])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        path = fetch(next(b for b in BOOKS if b.key == args.key), args.folder,
                     lambda msg: print(json.dumps({"status": msg}), flush=True))
        print(json.dumps({"path": str(path)}, ensure_ascii=False), flush=True)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
