#!/usr/bin/env python3
"""Opt-in, real OpenStax acceptance. No model calls or existing project access.

Run from a checkout: python tools/accept_sample_library.py --live --output /tmp/b2s-accept
Add --screenshots for real Qt widget captures (offscreen by default).
The output directory must not exist; PDFs stay local and are not bundled for distribution.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b2s_sample_library import BOOKS, MAX_BYTES, OfficialRedirect, check_pdf, fetch
from b2s_textbook import TextbookProject


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


class Redirects(OfficialRedirect):
    def __init__(self, log):
        super().__init__()
        self.log = log

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.log.append(dict(source=req.full_url, status=code, target=newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Wire:
    """Record real urllib responses; leave production fetch and TLS verification intact."""
    def __init__(self):
        self.redirects = []
        self.responses = []
        self.client = build_opener(Redirects(self.redirects))

    def open(self, request, timeout=30):
        response = self.client.open(request, timeout=timeout)
        self.responses.append(dict(request=request.full_url, status=response.status,
                                   final_url=response.geturl(), headers=dict(response.headers)))
        return response


def catalog(book):
    slug = book.page.rsplit('/', 1)[-1]
    query = urlencode(dict(type='books.Book', slug=slug))
    query_url = 'https://openstax.org/apps/cms/api/v2/pages/?' + query
    with urlopen(query_url, timeout=30) as response:
        listing = json.load(response)
    assert listing['meta']['total_count'] == 1, f'No unique publisher book for {slug}'
    detail_url = listing['items'][0]['meta']['detail_url']
    assert urlsplit(detail_url).hostname == 'openstax.org'
    with urlopen(detail_url, timeout=30) as response:
        detail = json.load(response)
    assert detail['title'] == book.title, 'Publisher title drift'
    assert detail['meta']['html_url'] == book.page, 'Publisher page drift'
    assert detail['pdf_url'] == book.pdf, 'Publisher PDF URL drift'
    assert detail['license_url'] == 'https://creativecommons.org/licenses/by-nc-sa/4.0/', 'Review publisher license change'
    return dict(query_url=query_url, detail_url=detail_url, title=detail['title'],
                page=detail['meta']['html_url'], pdf=detail['pdf_url'],
                license_name=detail['license_name'], license_url=detail['license_url'])


def teaching_pages(path):
    import fitz
    with fitz.open(path) as doc:
        # Select actual chapter material, excluding cover, credits and contents.
        candidates = [p for level, title, p in doc.get_toc() if p > 8 and re.match(r'^1[ .:]|^Chapter 1\b', title, re.I)]
        assert candidates, 'Could not identify chapter one; review page selection'
        first = min(candidates)
        return list(range(first, min(first + 3, len(doc) + 1)))


def verify_import(path, output, pages):
    original = sha(path)
    selected = ','.join(map(str, pages))
    project = TextbookProject.create(path, output / 'courses', pages=selected)
    assert project.manifest['pages'] == pages
    pdf_pages = [b for b in project.blocks if b.kind == 'PDFPage']
    assert [b.start for b in pdf_pages] == pages
    assert all(len(b.text.strip()) > 100 for b in pdf_pages)
    assert all(b.start in pages and b.end in pages for b in project.blocks)
    assert project.outline['lessons']
    approved = project.approve()
    reopened = TextbookProject(project.root)
    assert reopened.approved(True) == approved
    assert reopened.manifest['pdf_sha256'] == original == sha(path)
    return dict(project=str(project.root), selected_pages=pages,
                blocks=len(project.blocks), lectures=len(project.outline['lessons']),
                approved_revision=approved['revision'], source_unchanged=True,
                reopen_verified=True)


def screenshots(output, cache, book_result):
    """Drive the real library selection and local planning QProcess in a real window."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from b2s_research_gui import ResearchWindow
    app = QApplication.instance() or QApplication([])
    app.setApplicationName('Book2Slides acceptance')
    window = ResearchWindow(workspace=output / 'gui-courses')
    try:
        panel = window.course_panel
        library = panel.sample_library
        library.folder = cache
        window.resize(1440, 960)
        window.show()
        window.professional.dismiss_guide()
        panel.tabs.setCurrentWidget(library)
        library.list.setCurrentRow(1)
        library.refresh()
        app.processEvents()
        assert library.use.isEnabled()
        assert window.grab().save(str(output / '01-sample-library.png'))
        library.use.click()
        assert panel.source == cache / (BOOKS[1].key + '.pdf')
        assert panel.tabs.currentWidget() == panel.editor
        pages = book_result['import']['selected_pages']
        panel.pages.setText(','.join(map(str, pages)))
        window.professional.dismiss_guide()
        heartbeat = []
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: heartbeat.append(time.monotonic()))
        timer.start()
        panel.create_btn.click()
        deadline = time.monotonic() + 120
        while panel.worker is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        timer.stop()
        assert panel.worker is None, 'Local GUI planning timed out'
        assert panel.project is not None, panel.status.text()
        assert panel.project.manifest['pages'] == pages
        window.professional.dismiss_guide()
        app.processEvents()
        assert window.grab().save(str(output / '02-real-textbook-outline.png'))
        # The production PDF viewer, rendered from the downloaded file.
        from b2s_professional import PDFViewer
        viewer = PDFViewer()
        viewer.resize(1100, 950)
        viewer.set_source(panel.source, pages[0])
        viewer.show()
        app.processEvents()
        assert viewer.grab().save(str(output / '03-real-textbook-source.png'))
        viewer.close()
        project_root = str(panel.project.root)
        assert heartbeat, 'GUI event loop did not service heartbeat during import'
        return dict(project=project_root, selection_via_library_button=True,
                    outline_via_qprocess=True, heartbeat_ticks=len(heartbeat),
                    platform=os.environ.get('QT_QPA_PLATFORM', 'desktop'),
                    files=['01-sample-library.png', '02-real-textbook-outline.png', '03-real-textbook-source.png'])
    finally:
        window.close()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Allow four real publisher downloads')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--screenshots', action='store_true')
    args = parser.parse_args()
    if not args.live:
        parser.error('--live is required; this test downloads roughly 220 MB')
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=False)
    # Isolate credentials, Qt settings/cache and all production project writes.
    for key in list(os.environ):
        if key.endswith('_API_KEY'):
            os.environ.pop(key)
    for key, folder in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'xdg-cache')]:
        os.environ[key] = str(output / folder)
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    os.environ['CUDA_VISIBLE_DEVICES'] = ''
    os.environ['OMP_NUM_THREADS'] = '2'
    # Guard accidental model/other publisher requests in this process.
    def network_guard(event, values):
        if event == 'urllib.Request':
            assert urlsplit(values[0]).hostname in ('openstax.org', 'assets.openstax.org'), 'Unexpected network destination'
    sys.addaudithook(network_guard)
    cache = output / 'downloads'
    sentinel = output / 'courses' / 'existing-project' / 'project.b2s'
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b'disposable existing-project sentinel\n')
    sentinel_sha = sha(sentinel)
    receipt = dict(started_utc=datetime.now(timezone.utc).isoformat(),
                   platform=platform.platform(), python=sys.version, books=[],
                   paid_api_calls=0, errors=[])
    (output / 'environment.txt').write_text(platform.platform() + '\n' + sys.version + '\n')
    for book in BOOKS[1:]:
        row = dict(key=book.key, title=book.title, requested_pdf=book.pdf)
        receipt['books'].append(row)
        print('Checking ' + book.title, flush=True)
        try:
            row['catalog'] = catalog(book)
            wire = Wire()
            started = time.monotonic()
            path = fetch(book, cache, opener=wire)
            row.update(seconds=round(time.monotonic()-started, 3), responses=wire.responses,
                       redirects=wire.redirects, bytes=path.stat().st_size,
                       sha256=sha(path), pdf_pages=check_pdf(path))
            assert len(wire.responses) == 1, 'Expected a fresh real download'
            response = wire.responses[0]
            assert response['status'] == 200
            headers = {k.lower(): v for k, v in response['headers'].items()}
            assert headers.get('content-type', '').split(';')[0] == 'application/pdf'
            length = headers.get('content-length')
            if length is not None:
                assert int(length) == row['bytes'], 'Content-Length mismatch'
            assert 1_000_000 < row['bytes'] <= MAX_BYTES
            assert row['pdf_pages'] > 100
            import fitz
            with fitz.open(path) as doc:
                assert not doc.is_repaired, 'Publisher file required structural repair'
                # Record terms present in the exact fetched edition, without copying the text.
                front = '\n'.join(doc[n].get_text() for n in range(min(15, len(doc)))).lower()
                row['pdf_license_markers'] = dict(by_nc_sa=('noncommercial' in front or 'non-commercial' in front),
                                                  creative_commons='creative commons' in front,
                                                  rice='rice university' in front)
                assert row['pdf_license_markers']['creative_commons'] and row['pdf_license_markers']['rice']
            stat = path.stat()
            fetch(book, cache, opener=wire)
            assert len(wire.responses) == 1 and path.stat().st_mtime_ns == stat.st_mtime_ns
            assert sha(path) == row['sha256']
            row['cached_without_network'] = True
            row['import'] = verify_import(path, output, teaching_pages(path))
            assert sha(sentinel) == sentinel_sha
            assert not list(cache.glob('.sample-*')), 'Staging files remain'
            row['passed'] = True
        except Exception as exc:
            row.update(passed=False, error=type(exc).__name__ + ': ' + str(exc))
            receipt['errors'].append(row['key'] + ': ' + row['error'])
        write_json(output / 'acceptance.json', receipt)
    try:
        sample = fetch(BOOKS[0], cache)
        receipt['offline_sample'] = verify_import(sample, output, [1, 2])
        assert check_pdf(sample) == 2
    except Exception as exc:
        receipt['errors'].append('offline sample: ' + repr(exc))
    if args.screenshots and receipt['books'][0].get('passed'):
        try:
            receipt['gui'] = screenshots(output, cache, receipt['books'][0])
        except Exception as exc:
            receipt['errors'].append('GUI: ' + repr(exc))
    assert sha(sentinel) == sentinel_sha
    receipt.update(completed_utc=datetime.now(timezone.utc).isoformat(),
                   existing_project_sentinel_unchanged=True,
                   passed=not receipt['errors'])
    write_json(output / 'acceptance.json', receipt)
    print(json.dumps(dict(passed=receipt['passed'], errors=receipt['errors'], receipt=str(output/'acceptance.json'))), flush=True)
    return 0 if receipt['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
