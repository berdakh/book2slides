# Sample library acceptance (PR #24)

The live runner exercises production `fetch()` with real TLS-verified OpenStax responses, then imports selected chapter pages with `TextbookProject.create()`. It never calls a model. It requires an explicit `--live` flag and a new output directory. Complete PDFs remain only in that directory; do not commit them.

On CPU-only Pop!_OS 22.04 (Python 3.10, X11), use a separate environment so the installed Book2Slides and SlideStudio environments are preserved. These commands do not invoke either application's installer:

```bash
cd /path/to/book2slides
python3 -m venv /tmp/b2s-pr24-venv
/tmp/b2s-pr24-venv/bin/python -m pip install '.[desktop]'
/tmp/b2s-pr24-venv/bin/python -m unittest -v test_sample_library test_sample_library_downloads
/tmp/b2s-pr24-venv/bin/python tools/accept_sample_library.py --live --screenshots --output /tmp/b2s-pr24-live
```

Choose unused paths if those directories already exist. Creating the venv may require the distribution's `python3-venv` package. The live run transfers about 213 MB (204 MiB) across four books and needs space for their files plus disposable projects. Publisher revisions can change the download sizes and hashes. The 350 MiB per-file production limit is checked; sizes and hashes are recorded, not pinned to a historical edition.

The script defaults to `QT_QPA_PLATFORM=offscreen`. For actual desktop acceptance, run it again with a fresh output path and the desktop platform:

```bash
QT_QPA_PLATFORM=xcb /tmp/b2s-pr24-venv/bin/python tools/accept_sample_library.py --live --screenshots --output /tmp/b2s-pr24-x11
```

Run without Python's `-O` option, since acceptance checks use assertions. Inspect `acceptance.json`: `passed` must be true and `errors` empty. Network errors are failures, never skips or passes. The screenshots must show all five library entries, the imported Calculus outline on PDF pages 15–17 (subject to publisher revisions), and the original source page. On X11 also check font readability, keyboard focus and window resizing manually.

The runner verifies:

- An exact, unique title/slug match in OpenStax's official CMS, including the PDF URL and current license link. A generic HTTP 200 from the website's single-page app is insufficient.
- A complete fresh GET through the production downloader, recording redirect hops, final URL, status, headers, exact byte count, SHA-256 and PDF page count. Missing Content-Length is permitted and reported; a supplied value must match. Structural repairs are flagged.
- Cache reuse without another request or a file modification; staging cleanup after success.
- Three actual chapter pages per book, locally extracted into a separate outline, approved, reopened and source-hash verified. The complete two-page offline sample is also imported.
- A disposable existing-project sentinel remains unchanged. Real user projects are never enumerated or opened.
- With `--screenshots`, the real Qt library's **Use textbook** button and the local planning QProcess, plus a running event-loop heartbeat and production PDF viewer. The screenshot test uses the downloaded cache; it does not test pressing **Download PDF** in the UI.

The deterministic suite additionally covers transfer exceptions, invalid data, mismatched/missing lengths, declared/streamed oversize responses, host validation before redirecting and after receipt, cache preservation and competing complete-cache publication. These fault tests use controlled response fixtures; they supplement the real-network acceptance rather than establish publisher compatibility.

Current fetched editions and the official catalog state CC BY-NC-SA 4.0. Retain title, contributor credits, source links and applicable image credits; adaptations require the same license for noncommercial distribution. The official online prefaces also state that generative-AI ingestion requires prior written permission. Local import and outline review do not establish permission for an AI-generation workflow. Check the particular cached edition instead of relabeling older files.

This suite covers import and local outline review. It does not claim to validate paid generation, narration/video export, whole-book extraction, native Pop!_OS desktop behavior from an offscreen run, or download cancellation. No source or test changes belong in SlideStudio.
