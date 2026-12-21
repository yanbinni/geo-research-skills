"""Exercise CLI workflows with local fixtures, fake APIs and no user config."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import litsearch as L


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(L.DEFAULT_CFG, openalex_api_key="SECRET")
        for attr, value in (("load_cfg", lambda: self.cfg), ("db", lambda: None),
                            ("bump_usage", lambda *a: None)):
            ctx = patch.object(L, attr, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        network = patch.object(L, "http", side_effect=AssertionError("unexpected request"))
        self.http = network.start()
        self.addCleanup(network.stop)
        self.dest = str(self.root / "out.json")

    def write(self, name, *rows, **extra):
        p = self.root / name
        p.write_text(json.dumps(dict(records=rows, **extra)), encoding="utf-8")
        return str(p)

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            L.main(list(args) + ["--out", self.dest])
            self.err = err.getvalue()
        return L.read_result(self.dest)

    def test_provenance_and_retry(self):
        st = dict(name="arxiv", n=0, ok=False, label="arXiv", msg="timeout", secs=1)
        a = self.write("Q1.json", dict(title="Demo", doi="DOI:10.1/a"), statuses=[st])
        b = self.write("Q2.json", dict(title="Test", doi="10.1/A"), statuses=[dict(st, ok=True, msg="")],
                       query="expand 10.1/seed backward max60")
        with patch.object(L, "db", side_effect=AssertionError):
            d = self.run_cli("merge", "--offline", "--input", str(self.root / "Q*.json"), "--format", "json")
        self.assertEqual(d["records"][0]["raw_rows"], [[a, 1], [b, 1]])
        self.assertEqual(d["records"][0]["origins"][1]["direction"], "backward")
        self.assertEqual([s["state"] for s in d["statuses"]], ["failed", "zero"])
        self.assertIn("未请求", str(d["gaps"]))
        self.http.assert_not_called()

    def test_preview_vs_limit(self):
        p = self.write("q", dict(title="a"), dict(title="b"))
        a = ("merge", "--offline", "--input", p, "--format", "json", "--preview", "1")
        self.assertEqual(self.run_cli(*a)["count"], 2)
        self.assertEqual(self.err.strip(), "1 a")
        d = self.run_cli(*a, "--limit-out", "1")
        self.assertEqual(d["count"], 1)
        self.assertTrue(d["audit"]["truncated"])
        self.assertEqual(d["audit"]["deduplicated"], 2)

    def test_review_and_history(self):
        a = self.write("a", dict(title="甲", doi="10.1/a"), dict(title="乙"), dict(title="丙", doi="10.1/c"))
        b = self.write("b", dict(title="甲", doi="10.1/A"), dict(title="乙"), dict(title="丙", doi="10.1/d"))
        c = self.write("c", dict(title="Other", doi="https://doi.org/10.1/A"))
        d = self.run_cli("compare", "--input", a, "--history", b + "," + c)
        x, y, z = [r["comparison"] for r in d["records"]]
        self.assertEqual([x["status"], y["status"], z["status"]], ["overlap", "review", "new"])
        self.assertEqual(len(x["matches"]), 2)
        self.assertEqual(z["review"][0]["reason"], "same_title_other_doi")
        self.http.assert_not_called()

    def test_local_ids_are_source_specific(self):
        p = self.write("a", dict(title="A", id="42", source=["ntrs"]))
        q = self.write("b", dict(title="B", id="42", source=["usgs"]))
        self.assertEqual(self.run_cli("compare", "--input", p, "--history", q)["comparison"]["counts"], {"new": 1})

    def test_incomplete_history(self):
        p = self.write("a", dict(title="A"), dict(title="B"))
        q = self.write("b", dict(title="A"), audit={"truncated": True})
        d = self.run_cli("compare", "--input", p, "--history", q + ",absent.json")
        self.assertEqual(d["comparison"]["counts"], {"review": 1, "unknown": 1})
        self.assertEqual(len(d["comparison"]["issues"]), 2)
        with self.assertRaises(SystemExit):
            L.main(["export", "--input", self.dest, "--only-new", "--format", "ris", "--out", q])

    def test_guard_input(self):
        p = self.write("a", dict(title="A"))
        q = self.write("b", dict(title="B"))
        for args in (["compare", "--history", q], ["export", "--format", "ris"],
                     ["merge", "--offline"], ["enrich", "--lookup", q]):
            with self.assertRaises(SystemExit):
                L.main(args + ["--input", p, "--out", str(self.root / "." / "a")])
        self.assertEqual(L.read_result(p)["records"][0]["title"], "A")

    def test_legacy_status(self):
        p = self.write("old", dict(title="X"), statuses=[dict(label="arXiv", n=0, ok=True)])
        d = self.run_cli("merge", "--input", p, "--offline", "--format", "json")
        self.assertEqual(d["statuses"][0]["name"], "arxiv")
        self.assertEqual(d["statuses"][0]["state"], "zero")

    def test_lookup_no_overwrite(self):
        p = self.write("a", dict(title="X", doi="10.1/a", year=2010, rank=7),
                       dict(title="Y", doi="10.1/b", abstract="keep"), dict(title="Z"))
        q = self.write("b", dict(doi="10.1/A", year=2011, abstract="filled"),
                       dict(doi="10.1/b", abstract="replace"), dict(doi="10.1/c", title="extra"))
        d = self.run_cli("enrich", "--input", p, "--lookup", q)
        self.assertEqual(d["count"], 3)
        a, b, c = d["records"]
        self.assertEqual((a["rank"], a["year"], a["abstract"], b["abstract"]), (7, 2010, "filled", "keep"))
        self.assertEqual(a["conflicts"][0]["alternative"], 2011)
        self.assertEqual(c["enrichment_state"], "no_doi")
        self.http.assert_not_called()

    def test_batched_enrich(self):
        p = self.write("a", *(dict(title="X", doi="10.1/%02d" % n) for n in range(31)))
        self.http.side_effect = [{"results": [{"doi": "10.1/00", "abstract_inverted_index": {"two": [1], "one": [0]}},
                                             {"doi": "10.1/30", "abstract_inverted_index": {"unrequested": [0]}}]},
                                 TimeoutError("https://api.invalid?api_key=SECRET")]
        d = self.run_cli("enrich", "--input", p, "--openalex")
        self.assertEqual(d["enrichment"]["remaining"], 30)
        self.assertEqual(d["records"][0]["abstract"], "one two")
        self.assertEqual(d["enrichment"]["counts"]["failed_or_unsupported"], 1)
        self.assertNotIn("SECRET", str(d))
        self.assertNotIn("search", self.http.call_args.args[1])

    def search(self, name="openalex", limit=3):
        return self.run_cli("search", "rural", "--max", str(limit), "--sources", name,
                            "--page-size", "2", "--format", "json")

    def test_pagination(self):
        self.http.side_effect = [{"meta": {"count": 4}, "results": [{"display_name": t} for t in pair]}
                                 for pair in ("ab", "cd")]
        d = self.search()
        self.assertEqual(d["count"], 3)
        self.assertEqual(d["statuses"][0]["state"], "truncated")
        self.assertEqual(self.http.call_args.args[1]["page"], 2)
        self.assertIn("google_scholar", d["audit"]["not_requested"])

    def test_repeat_page(self):
        page = {"message": {"items": [{"title": [v]} for v in ("a", "b")]}}
        self.http.side_effect = [page, page]
        d = self.search("crossref")
        self.assertEqual(d["count"], 2)
        self.assertEqual(d["statuses"][0]["stop"], "repeated_page")
        self.assertEqual(self.http.call_args.args[1]["offset"], 2)

    def test_partial(self):
        self.http.side_effect = [{"results": [{"display_name": "a"}, {"display_name": "b"}]},
                                 TimeoutError("SECRET")]
        d = self.search()
        self.assertEqual(d["statuses"][0]["state"], "partial")
        self.assertEqual(d["count"], 2)
        self.assertNotIn("SECRET", str(d))

    def test_empty_skipped_and_failed(self):
        self.http.side_effect = [{"results": []}, TimeoutError("timeout")]
        self.assertEqual(self.search()["statuses"][0]["state"], "zero")
        self.assertEqual(self.search()["statuses"][0]["state"], "failed")
        self.assertEqual(self.search("google_scholar")["statuses"][0]["state"], "skipped")

    def test_expand_both(self):
        title = "a" * 140
        work = {"display_name": title, "doi": "10.1/x"}
        self.http.side_effect = [{"id": "W1", "referenced_works": ["W2"]},
                                 {"results": [work]}, {"results": [work]},
                                 [{"citing": "10.1/x"}], [{"cited": "10.1/x"}]]
        d = self.run_cli("expand", "--doi", "10.1/test", "--format", "json")
        self.assertEqual(d["count"], 1)
        self.assertEqual(d["records"][0]["title"], title)
        self.assertEqual(len(d["records"][0]["edges"]), 4)
        self.assertEqual(len(d["statuses"]), 4)

    def test_scholar_fallback_and_snippet(self):
        self.cfg.update(serpapi_api_key="SECRET1", searchapi_api_key="SECRET2")
        self.http.side_effect = [TimeoutError("timeout"), {"organic_results": [
            {"title": "Study", "snippet": "Search text"}]}]
        with patch.object(L, "usage_count", return_value=0):
            data = self.search("google_scholar")
        providers = data["statuses"][0]["attempts"][0]["providers"]
        self.assertEqual([p["state"] for p in providers], ["failed", "success"])
        self.assertFalse(data["records"][0]["abstract"])
        self.assertEqual(data["records"][0]["snippet"], "Search text")

    def test_expand_legacy_namespace_and_partial_error(self):
        self.http.side_effect = [{"id": "W1", "referenced_works": ["W2"]},
                                 TimeoutError("timeout"), {"results": [{"display_name": "work"}]}]
        args = L.argparse.Namespace(doi="10.1/seed", direction="both", sources="openalex", max=60)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rows = L.cmd_expand(args, self.cfg)
        self.assertEqual(rows[0]["edges"][0]["direction"], "backward")

    def test_export(self):
        authors = ["作者%d" % i for i in range(14)]
        p = self.write("a", dict(title="甲 & {50%} #1\n乙", type="conference-paper", authors=authors,
                                 comparison={"status": "new", "review": [{"reason": "same_title_other_doi"}]}),
                       dict(title="Old", comparison={"status": "overlap"}),
                       comparison={"complete_inputs": True})
        for fmt in ("ris", "bibtex", "reading"):
            with contextlib.redirect_stdout(io.StringIO()):
                L.main(["export", "--input", p, "--only-new", "--format", fmt, "--out", self.dest])
            result = Path(self.dest).read_text(encoding="utf-8")
            self.assertNotIn("Old", result)
            if fmt == "ris":
                self.assertEqual(result.count("AU  - "), 14)
                self.assertIn("TY  - CPAPER", result)
            elif fmt == "bibtex":
                self.assertIn(r"甲 \& \{50\%\} \#1 乙", result)
                self.assertIn("作者13", result)
            else:
                self.assertIn("无法判断", result)
                self.assertIn("同题异 DOI", result)
