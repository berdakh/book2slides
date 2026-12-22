"""Deterministic failure cases; real publisher checks live in tools/accept_sample_library.py."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request

from b2s_sample_library import (ASSETS, BOOKS, OfficialRedirect, check_pdf,
                                fetch, official_url, path_for)


class DownloadContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.payload = fetch(BOOKS[0], self.folder / 'original').read_bytes()
        self.book = BOOKS[1]

    def response(self, payload=None, length=None, url=None):
        data = self.payload if payload is None else payload
        response = io.BytesIO(data)
        response.headers = {} if length is None else {'Content-Length': str(length)}
        response.geturl = lambda: url or self.book.pdf
        opener = Mock()
        opener.open.return_value = response
        return opener

    def assert_clean(self):
        self.assertFalse(path_for(self.book, self.folder).exists())
        self.assertFalse(list(self.folder.glob('.sample-*')))

    def test_verified_catalog_names_and_stable_cache_key(self):
        self.assertEqual(BOOKS[2].pdf, ASSETS + 'introductory-statistics-2e_-_WEB.pdf')
        self.assertEqual(BOOKS[3].pdf, ASSETS + 'university-physics-volume-1_-_WEB.pdf')
        self.assertTrue(BOOKS[4].page.endswith('/introduction-computer-science'))
        self.assertEqual(path_for(BOOKS[4], self.folder).name, 'introduction-to-computer-science.pdf')
        self.assertTrue(BOOKS[4].license_page.endswith('/introduction-computer-science/pages/preface'))
        self.assertIn('CC BY-NC-SA 4.0', BOOKS[1].license_notice)
        self.assertNotIn('OpenStax', BOOKS[0].license_notice)

    def test_official_https_only_and_default_tls_port(self):
        for url in ('http://assets.openstax.org/a', 'https://assets.openstax.org.evil.test/a',
                    'https://user@assets.openstax.org/a', 'https://assets.openstax.org:444/a',
                    'https://other.example/a'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                official_url(url)
        self.assertEqual(official_url('https://assets.openstax.org:443/a'), 'https://assets.openstax.org:443/a')

    def test_redirect_validation_before_following(self):
        handler = OfficialRedirect()
        req = Request(self.book.pdf)
        good = ASSETS + 'replacement.pdf'
        self.assertEqual(handler.redirect_request(req, None, 302, 'Found', {}, good).full_url, good)
        for bad in ('http://assets.openstax.org/a', 'https://example.com/a'):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                handler.redirect_request(req, None, 302, 'Found', {}, bad)

    def test_final_response_host_rejected_and_staging_removed(self):
        with self.assertRaises(ValueError):
            fetch(self.book, self.folder, opener=self.response(url='https://example.com/a.pdf'))
        self.assert_clean()

    def test_unknown_length_can_complete_and_reuse_without_request(self):
        opener = self.response()
        path = fetch(self.book, self.folder, opener=opener)
        original = (path.read_bytes(), path.stat().st_mtime_ns)
        self.assertEqual(check_pdf(path), 2)
        # An opener that raises proves that a cache hit never attempts a request.
        blocked = Mock()
        blocked.open.side_effect = AssertionError('cache made a network request')
        self.assertEqual(fetch(self.book, self.folder, opener=blocked), path)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), original)
        blocked.open.assert_not_called()
        self.assertFalse(list(self.folder.glob('.sample-*')))

    def test_declared_or_streamed_oversize_is_not_published(self):
        for declared in (len(self.payload), None):
            with self.subTest(length=declared), patch('b2s_sample_library.MAX_BYTES', 100):
                with self.assertRaisesRegex(ValueError, 'size limit'):
                    fetch(self.book, self.folder, opener=self.response(length=declared))
            self.assert_clean()

    def test_length_mismatch_or_html_is_not_published(self):
        for payload, length in ((self.payload, len(self.payload)+1),
                                (self.payload, len(self.payload)-1),
                                (b'<html>Access denied</html>', None)):
            with self.subTest(length=length), self.assertRaises(ValueError):
                fetch(self.book, self.folder, opener=self.response(payload, length))
            self.assert_clean()

    def test_stream_error_cleans_staging(self):
        opener = self.response()
        opener.open.return_value.read = Mock(side_effect=OSError('connection interrupted'))
        with self.assertRaisesRegex(OSError, 'interrupted'):
            fetch(self.book, self.folder, opener=opener)
        self.assert_clean()

    def test_existing_bad_cache_is_preserved_without_download(self):
        target = path_for(self.book, self.folder)
        target.write_bytes(b'user existing file')
        opener = Mock()
        with self.assertRaises(ValueError):
            fetch(self.book, self.folder, opener=opener)
        self.assertEqual(target.read_bytes(), b'user existing file')
        opener.open.assert_not_called()

    def test_competing_complete_cache_is_not_replaced(self):
        target = path_for(self.book, self.folder)
        payload = self.payload
        class RacingResponse(io.BytesIO):
            headers = {'Content-Length': str(len(payload))}
            def geturl(self):
                return BOOKS[1].pdf
            def __exit__(self, *args):
                target.write_bytes(payload)
                return super().__exit__(*args)
        opener = Mock()
        opener.open.return_value = RacingResponse(payload)
        self.assertEqual(fetch(self.book, self.folder, opener=opener), target)
        self.assertEqual(target.read_bytes(), payload)
        self.assertFalse(list(self.folder.glob('.sample-*')))


if __name__ == '__main__':
    unittest.main()
