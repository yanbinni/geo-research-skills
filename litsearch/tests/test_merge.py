"""Offline regression tests for litsearch merge."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "litsearch.py"
FIXTURES = HERE / "fixtures"
FES = "10.1002/fes3.482"
SU = "10.3390/su17125597"
PLACEHOLDER = "(OpenCitations 仅提供 DOI)"
ZH_TITLE = "东北农村居民点面积变化——以甲县为例"


def load_rows(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["records"]


def identity(row):
    return row.get("doi") or "", row["title"], tuple(sorted(row["source"]))


def merge(first, second):
    """Each input is a fixed JSON filename or a single synthetic record."""
    with tempfile.TemporaryDirectory(prefix="litsearch-test-") as tmp:
        directory = Path(tmp)
        for filename, data in [("a.json", first), ("b.json", second)]:
            if isinstance(data, str):
                shutil.copyfile(FIXTURES / data, directory / filename)
            else:
                (directory / filename).write_text(
                    json.dumps({"records": [data]}, ensure_ascii=False), encoding="utf-8"
                )
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH") if key in os.environ}
        env.update({
            "LITSEARCH_HOME": str(directory / "litsearch-home"),
            "HOME": tmp, "USERPROFILE": tmp, "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp,
            "PYTHONPATH": str(HERE / "offline_guard"), "PYTHONUTF8": "1",
        })
        result = subprocess.run(
            [sys.executable, "-s", "-B", str(SCRIPT), "merge", "--input", "a.json,b.json",
             "--format", "json"],
            cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        if result.returncode or "litsearch offline guard active" not in result.stderr.splitlines():
            raise RuntimeError(f"merge exit {result.returncode}: {result.stderr}")
        payload = json.loads(result.stdout)
        if payload["count"] != len(payload["records"]):
            raise AssertionError(f"Incorrect JSON count: {payload['count']}")
        return payload["records"]


def record(doi, title, source, **metadata):
    row = {"title": title, "source": [source], **metadata}
    if doi:
        row["doi"] = doi
    return row


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.fes = load_rows("group03.json")[0]
        self.su = next(row for row in load_rows("group06.json") if row["doi"] == SU)
        self.placeholder = record(FES, PLACEHOLDER, "opencitations")

    def check_fixed_files(self, first, second):
        rows = merge(first, second)
        self.assertCountEqual([identity(row) for row in rows], [
            (FES, self.fes["title"], ("crossref", "openalex")),
            (SU, self.su["title"], ("openalex",)),
        ])
        self.assertTrue(self.fes["oa"])
        self.assertEqual(next(row["oa"] for row in rows if row["doi"] == FES), self.fes["oa"])

    def test_fixed_files(self):
        self.check_fixed_files("group03.json", "group06.json")

    def test_fixed_files_crossref_first(self):
        self.check_fixed_files("group06.json", "group03.json")

    def check_doi_form(self, form):
        first = record(FES, self.fes["title"], "openalex")
        second = record(form, "Regional survey", "crossref")
        rows = merge(first, second)
        self.assertEqual(len(rows), 1, [identity(row) for row in rows])
        row = rows[0]
        self.assertEqual(row["doi"], FES)
        self.assertIn(row["title"], (first["title"], second["title"]))
        self.assertCountEqual(row["source"], ["crossref", "openalex"])

    def test_bare_doi(self):
        self.check_doi_form(FES)

    def test_doi_prefix(self):
        self.check_doi_form("doi:" + FES)

    def test_doi_url(self):
        self.check_doi_form("https://doi.org/" + FES)

    def test_resolver_first_returns_canonical_doi(self):
        first = record("HTTPS://DOI.ORG/" + FES.upper(), "Regional survey", "crossref")
        rows = merge(first, self.fes)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["doi"], FES)
        self.assertCountEqual(rows[0]["source"], ["crossref", "openalex"])

    def test_complementary_metadata(self):
        first = record(FES, self.fes["title"], "openalex", year=self.fes["year"])
        second = record(FES, "Regional survey", "crossref", venue=self.fes["venue"])
        for pair in ((first, second), (second, first)):
            with self.subTest(first_source=pair[0]["source"]):
                rows = merge(*pair)
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual((row["doi"], row["year"], row["venue"]),
                                 (FES, self.fes["year"], self.fes["venue"]))
                self.assertCountEqual(row["source"], ["crossref", "openalex"])

    def test_distinct_dois_with_placeholder(self):
        other = record(SU, PLACEHOLDER, "opencitations")
        rows = merge(self.placeholder, other)
        self.assertCountEqual([identity(row) for row in rows], [identity(self.placeholder), identity(other)])

    def check_full_title(self, first, second):
        rows = merge(first, second)
        self.assertEqual([identity(row) for row in rows],
                         [(FES, self.fes["title"], ("openalex", "opencitations"))])

    def test_placeholder_first(self):
        self.check_full_title(self.placeholder, self.fes)

    def test_full_title_first(self):
        self.check_full_title(self.fes, self.placeholder)

    def test_placeholder_without_doi_is_not_title_evidence(self):
        unlinked = record(None, PLACEHOLDER, "crossref")
        self.assertCountEqual([identity(row) for row in merge(unlinked, self.placeholder)],
                              [identity(unlinked), identity(self.placeholder)])

    def check_chinese_variant(self, title):
        rows = merge(record(None, ZH_TITLE, "openalex"), record(None, title, "crossref"))
        self.assertEqual(len(rows), 1, [identity(row) for row in rows])
        doi, actual_title, sources = identity(rows[0])
        self.assertEqual(doi, "")
        self.assertIn(actual_title, (title, ZH_TITLE))
        self.assertEqual(sources, ("crossref", "openalex"))

    def test_chinese_spaces(self):
        self.check_chinese_variant(ZH_TITLE.replace("面积", " 面积"))

    def test_chinese_punctuation(self):
        self.check_chinese_variant(ZH_TITLE.replace("——", "："))

    def test_distinct_counties(self):
        first = record(None, ZH_TITLE, "openalex")
        second = record(None, ZH_TITLE.replace("甲县", "乙县"), "crossref")
        self.assertCountEqual([identity(row) for row in merge(first, second)],
                              [identity(first), identity(second)])

    def test_distinct_dois_with_valid_titles(self):
        for first_title, second_title in (
            (ZH_TITLE, ZH_TITLE.replace("甲县", "乙县")),
            ("Regional settlement survey", "Regional settlement survey"),
        ):
            with self.subTest(second_title=second_title):
                first = record(FES, first_title, "openalex")
                second = record(SU, second_title, "crossref")
                self.assertCountEqual([identity(row) for row in merge(first, second)],
                                      [identity(first), identity(second)])

    def test_measurements_in_chinese_titles(self):
        first = record(None, "基于1.5米影像的居民点提取", "openalex")
        second = record(None, "基于15米影像的居民点提取", "crossref")
        self.assertCountEqual([identity(row) for row in merge(first, second)],
                              [identity(first), identity(second)])

    def test_english_typo_with_one_doi_missing(self):
        first = record(None, "Rural settlement mapping in Northeast China", "crossref", year=2023)
        second = record(FES, "Rural settlements mapping in Northeast China", "openalex", year=2023)
        rows = merge(first, second)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["doi"], FES)
        self.assertCountEqual(rows[0]["source"], ["openalex", "crossref"])

    def test_year_gap_with_one_doi_missing(self):
        first = record(None, ZH_TITLE, "openalex", year=2015)
        second = record(SU, ZH_TITLE, "crossref", year=2023)
        self.assertCountEqual([identity(row) for row in merge(first, second)],
                              [identity(first), identity(second)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
