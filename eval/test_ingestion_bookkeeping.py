"""Failed or interrupted downloads must stay visible and be retried. No network, no project data."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

# The offline check installs only DuckDB; these are needed at import time but never used here.
for name, attrs in {
    "requests": {"RequestException": OSError, "Session": mock.MagicMock},
    "dotenv": {"load_dotenv": lambda *a, **k: None},
    "lxml": {"html": None},
}.items():
    if importlib.util.find_spec(name) is None:
        sys.modules[name] = types.SimpleNamespace(**attrs)
os.environ.setdefault("SEC_USER_AGENT", "offline test@example.com")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ingestion"))

import duckdb  # noqa: E402
import db  # noqa: E402
import extract_financials  # noqa: E402
import extract_footnotes  # noqa: E402
import fetch_companyfacts  # noqa: E402
import fetch_filings  # noqa: E402
import fetch_history_v2  # noqa: E402
import fetch_universe  # noqa: E402

BLOCKED = "SEC fetch 403 (no retry): https://example.test/404"
PAGE = ("<p>Revenue is recognized when each performance obligation is satisfied, " + "as control transfers " * 10 + "</p>").encode()


def response(status, content=b""):
    return types.SimpleNamespace(status_code=status, content=content)


class TempDir(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_main(self, module, client, *argv, **paths):
        """Run a pipeline step against temporary files and a fake client."""
        with mock.patch.multiple(module, SECClient=lambda: client, **paths), \
                mock.patch.object(sys, "argv", ["step", *argv]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(module.main(), 0)
        return out.getvalue()


class TestCache(TempDir):
    def setUp(self):
        super().setUp()
        self.client = fetch_filings.SECClient(self.dir, max_rps=1e9)
        self.client.session = mock.Mock()

    def test_interrupted_write_is_not_trusted_later(self):
        self.client.session.get.return_value = response(200, b"complete")
        write = Path.write_bytes

        def killed(path, data):
            write(path, data[:4])
            raise KeyboardInterrupt

        with mock.patch.object(Path, "write_bytes", killed), self.assertRaises(KeyboardInterrupt):
            self.client.get("https://example.test/a.htm")
        self.assertEqual(self.client.get("https://example.test/a.htm"), b"complete")
        self.client.session.get.reset_mock()
        self.assertEqual(self.client.get("https://example.test/a.htm"), b"complete")
        self.client.session.get.assert_not_called()

    def test_only_404_means_missing(self):
        for status, missing in ((404, True), (403, False)):
            self.client.session.get.return_value = response(status)
            with self.assertRaises(RuntimeError) as caught:
                self.client.get(f"https://example.test/{status}")
            self.assertEqual(isinstance(caught.exception, fetch_filings.NotFoundError), missing)


class TestFallback(unittest.TestCase):
    def test_no_filing_before_the_action_uses_the_earliest(self):
        filings = [{"form": "10-K", "accessionNumber": y, "filingDate": f"{y}-03-01"} for y in ("2012", "2010", "2011")]
        chosen = fetch_universe.pick_tenks(filings, fetch_universe.date(2009, 1, 1))
        self.assertEqual([f["accessionNumber"] for f in chosen], ["2010"])


class TestHistory(TempDir):
    def test_failed_download_is_logged_and_only_404_finishes_the_company(self):
        client = mock.Mock(stats={"cache_hits": 0, "requests": 0, "errors": 0})
        client.submissions.return_value = {"name": "Example"}
        client.all_filings.return_value = [
            {"form": "10-K", "accessionNumber": a, "filingDate": d, "primaryDocument": ""}
            for a, d in (("good", "2020-01-01"), ("bad", "2019-01-01"))]
        paths = {"UNIVERSE": self.dir / "u.json", "MANIFEST": self.dir / "m.jsonl",
                 "CHECKPOINT": self.dir / "done.txt", "SKIPS": self.dir / "skips.jsonl"}
        paths["UNIVERSE"].write_text('[{"cik": "0000000001"}]')

        def step(error):
            def get(url, subdir):
                if "bad" in url and error:
                    raise error
            client.get.side_effect = get
            self.run_main(fetch_history_v2, client, **paths)
            read = {k: p.read_text().splitlines() for k, p in paths.items()}
            return ([json.loads(ln)["accession"] for ln in read["MANIFEST"]], len(read["CHECKPOINT"]),
                    [json.loads(ln)["accession"] for ln in read["SKIPS"]])

        self.assertEqual(step(RuntimeError(BLOCKED)), ([], 0, ["bad"]))
        self.assertEqual(step(fetch_filings.NotFoundError("gone")), (["good"], 1, ["bad", "bad"]))


class TestCompanyFacts(TempDir):
    def test_404_inside_a_url_is_not_a_missing_company(self):
        client = mock.Mock(stats={"cache_hits": 0, "requests": 0, "errors": 0})
        paths = {"UNIVERSE": self.dir / "u.json", "CHECKPOINT": self.dir / "done.txt",
                 "SKIPS": self.dir / "skips.jsonl", "ABSENT": self.dir / "absent.txt"}
        paths["UNIVERSE"].write_text('[{"cik": "0000000404"}]')
        client.company_facts.side_effect = RuntimeError(BLOCKED)
        self.run_main(fetch_companyfacts, client, **paths)
        self.assertEqual(paths["CHECKPOINT"].read_text() + paths["ABSENT"].read_text(), "")
        client.company_facts.side_effect = fetch_filings.NotFoundError("gone")
        self.run_main(fetch_companyfacts, client, **paths)
        self.assertEqual(paths["ABSENT"].read_text(), "0000000404\n")


class TestExtraction(TempDir):
    def setUp(self):
        super().setUp()
        self.database = self.dir / "test.duckdb"
        patch = mock.patch.object(db, "DB_PATH", self.database)
        patch.start()
        self.addCleanup(patch.stop)

    def count(self, table):
        with duckdb.connect(str(self.database)) as con:
            return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_footnotes_retry_failed_fetches(self):
        with db.connect() as con:
            con.execute("INSERT INTO filings (accession_number, cik, sec_url) VALUES "
                        "('a', '1', 'https://example.test/a.txt'), ('b', '1', 'https://example.test/b.htm')")
        done = self.dir / "done.txt"
        client = mock.Mock()

        def step(pages):
            def get(url, subdir):
                page = pages[url.rsplit("/", 1)[1]]
                if isinstance(page, Exception):
                    raise page
                return page
            client.get.side_effect = get
            with mock.patch.object(extract_footnotes, "extract_from_bytes",
                                   lambda raw: [("rev_rec", "para", raw.decode(), "heuristic")] if raw else []):
                out = self.run_main(extract_footnotes, client, EXTRACT_CKPT=done)
            return done.read_text().split(), out

        blocked = RuntimeError(BLOCKED)
        # Neither the filing itself nor its full-text fallback could be downloaded.
        finished, out = step({"a.txt": blocked, "b.htm": b"", "b.txt": blocked})
        self.assertEqual(finished, [])
        self.assertIn("fetch failed a:", out)
        self.assertIn("fetch failed b:", out)
        self.assertIn("INCOMPLETE (0/2)", out)
        finished, out = step({"a.txt": fetch_filings.NotFoundError("gone"), "b.htm": b"", "b.txt": PAGE})
        self.assertEqual(sorted(finished), ["a", "b"])
        self.assertIn("fetch failed a:", out)
        self.assertEqual(self.count("footnotes"), 1)

    def test_financials_retry_failed_fetches(self):
        paths = {"DONE": self.dir / "facts.txt", "ABSENT": self.dir / "absent.txt", "FIN_CKPT": self.dir / "fin.txt"}
        paths["DONE"].write_text("0000000001\n")
        client = mock.Mock()
        client.company_facts.side_effect = RuntimeError(BLOCKED)
        self.assertIn("fetch failed 0000000001:", self.run_main(extract_financials, client, **paths))
        self.assertEqual(paths["FIN_CKPT"].read_text(), "")
        client.company_facts.side_effect = None
        client.company_facts.return_value = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
            {"form": "10-K", "end": "2020-12-31", "val": 5, "accn": "x"}]}}}}}
        self.run_main(extract_financials, client, **paths)
        self.assertEqual(paths["FIN_CKPT"].read_text(), "0000000001\n")
        self.assertEqual(self.count("financials"), 1)


if __name__ == "__main__":
    unittest.main()
