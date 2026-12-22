import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from b2s_sample_library import BOOKS, fetch, check_pdf, official_url, path_for
from b2s_textbook import TextbookProject
from b2s_lesson import slide_range, spec
import b2s_agents as agents
import b2s_draft as draft
from b2s_layout import compose
from b2s_science import template


class SampleLibraryTests(unittest.TestCase):
    def test_offline_sample_and_cached_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sample = fetch(BOOKS[0], folder)
            self.assertEqual(check_pdf(sample), 2)
            original = sample.read_bytes()
            self.assertEqual(fetch(BOOKS[0], folder), sample)
            proj = TextbookProject.create(sample, folder, pages="1")
            self.assertEqual(proj.manifest["pages"], [1])
            self.assertEqual(sample.read_bytes(), original)
            response = io.BytesIO(original)
            response.headers = {"Content-Length": str(len(original))}
            response.geturl = lambda: BOOKS[1].pdf
            opener = Mock()
            opener.open.return_value = response
            downloaded = fetch(BOOKS[1], folder, opener=opener)
            self.assertEqual(downloaded.read_bytes(), original)
            self.assertEqual(fetch(BOOKS[1], folder, opener=opener), downloaded)
            opener.open.assert_called_once()

    def test_invalid_or_partial_pdf_is_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            for size in (5, 100):
                response = io.BytesIO(b"error")
                response.headers = {"Content-Length": str(size)}
                response.geturl = lambda: BOOKS[1].pdf
                opener = Mock()
                opener.open.return_value = response
                with self.assertRaises(ValueError):
                    fetch(BOOKS[1], tmp, opener=opener)
                self.assertFalse(path_for(BOOKS[1], tmp).exists())
            for url in ("http://assets.openstax.org/a", "https://other.example/a"):
                with self.assertRaises(ValueError):
                    official_url(url)


class DensityTests(unittest.TestCase):
    def test_modes_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.md"
            path.write_text("# Signal analysis\n\nA window selects consecutive samples. Energy is the sum of squared amplitudes. Mean square divides by sample count.")
            project = TextbookProject.create(path, tmp)
            plan = project.approve()
            team = agents.Team(project.root, plan, 1)
            self.assertEqual(team.brief["density"], "concise")
            self.assertEqual(slide_range(team.brief), (2, 4, 3))
            words = spec(team)["word_target"]
            self.assertEqual(team.job("curriculum")["payload"]["teaching_brief"]["slide_range"], [2, 4])
            self.assertIn("worked examples", team.job("slides", preview=True)["prompt"])
            self.assertTrue(project.set_density("detailed"))
            self.assertFalse(project.is_approved())
            new_plan = project.approve()
            self.assertNotEqual(new_plan["revision"], plan["revision"])
            team = agents.Team(project.root, new_plan, 1)
            self.assertEqual(slide_range(team.brief), (5, 10, 8))
            self.assertEqual(spec(team)["word_target"], words)
            self.assertEqual(slide_range(dict(team.brief, slides=4)), (4,4,4))
            self.assertTrue((project.root/"revisions"/f"approved-{plan['revision']}.json").exists())

    def test_richer_slide_layout(self):
        body = "• Select consecutive samples\n• Square and sum their amplitudes\n• Divide by count for mean square"
        row = dict(title="Energy and mean square", body=body, notes="Explain the relationship.", review=[])
        self.assertTrue(draft.fits_slide(row["title"], body))
        draft.fit_generated(row, 1)
        self.assertEqual(row["body"], body)
        self.assertFalse(row["review"])
        for extra in ({}, {"equation": "E = 4 + 64 + 25"}, {"science":template("average")}):
            image = compose(None, dict(row, **extra), 2, 3, Path("."))
            self.assertEqual(image.size, (960,540))
