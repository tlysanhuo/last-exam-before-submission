"""End-to-end checks with small synthetic papers, including negative controls."""

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pymupdf

from paper_audit.scan import main, prefix_check, scan
from paper_audit.streams import Bank, search


class Checks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name, body):
        path = self.root / name
        path.write_text(body, encoding="utf8")
        return path

    def scores(self, body, ref=None, **opts):
        path = self.put("a.csv", body)
        refs = [self.put("ref.csv", ref)] if ref else []
        return scan([path], None, tables_only=True, references=refs, **opts)["documents"][0]

    def test_rounding_missing_cells_and_repeat(self):
        doc = self.scores(
            "Method,A,B,C,D,Avg\nX,3.1,2.0,1.0,5.0,2.8\nY,3.1,2.0,1.0,5.0,2.8\nZ,5.0,-,1.0,0.0,9.9\n"
        )
        self.assertEqual(doc["coverage"]["averages"], 2)
        self.assertEqual(doc["coverage"]["skipped_rows"], 1)
        self.assertEqual([r["rule"] for r in doc["checks"]], ["repeat"])

    def test_directions_order_tie_and_unknown(self):
        body = "Model,Loss ↓,Acc ↑,Other\nA,0.42,0.65,0.88\nB,0.30,0.75,0.78\n"
        ref = "Method,Acc,Other,Loss\nA,0.80,0.68,0.30\n"
        doc = self.scores(body, ref)
        diff = [r["details"] for r in doc["checks"]]
        self.assertEqual(diff[0]["winners_before"], ["B"])
        self.assertEqual(diff[0]["winners_after"], ["A", "B"])
        self.assertEqual(diff[1]["winners_after"], ["A"])
        self.assertIsNone(diff[2]["winner_changed"])
        diff = self.scores(body, ref, directions={"other": "max"})["checks"]
        self.assertTrue(diff[2]["details"]["winner_changed"])

    def test_ambiguous_reference(self):
        doc = self.scores("Method,A,B\nX,5,6\n", "Method,A,B\nX,1,2\nX,2,3\n")
        self.assertFalse(doc["checks"])
        self.assertIn("同名", doc["notes"][0])

    def test_multiple_groups(self):
        d = self.scores("方法,A,B,Avg,C,D,平均值\n模型,12,14,13,16,18,40\n")
        self.assertEqual(d["coverage"]["averages"], 2)
        self.assertEqual(d["checks"][0]["details"]["equal_mean"], 17)

    def test_pdf_two_averages(self):
        path = self.root / "paper.pdf"
        with pymupdf.open() as paper:
            page = paper.new_page()
            for i, line in enumerate(
                [
                    "Method A B Avg C D Avg",
                    "Alpha 1.0 3.0 2.0 3.0 7.0 5.0",
                    "Beta 2.0 4.0 3.0 3.0 5.0 4.0",
                    "Gamma 3.0 7.0 5.0 4.0 8.0 9.0",
                ]
            ):
                for j, token in enumerate(line.split()):
                    page.insert_text((60 + 58 * j, 100 + 20 * i), token, fontsize=9)
            paper.save(path)
        d = scan([path], None, tables_only=True)["documents"][0]
        self.assertEqual(d["coverage"]["averages"], 6, d)
        self.assertEqual(len(d["checks"]), 1)
        hit = d["checks"][0]
        self.assertEqual(hit["details"]["columns"], ["C", "D"])
        self.assertIn("第 1 页", hit["location"])

    def test_gain_relative_and_zero(self):
        common = dict(
            kind="gain",
            file="a.csv",
            method="P",
            baseline="B",
            column="MAE",
            where="abstract",
            statement="reduction",
            direction="min",
        )
        claims = [
            dict(common, unit="points", value="20.0"),
            dict(common, unit="relative_percent", value="20.0"),
        ]
        path = self.put("a.csv", "Method,MAE ↓,Other\nP,40.0,7\nB,50.0,9\n")
        r = scan([path], None, tables_only=True, statements=claims)
        self.assertEqual([c["status"] for c in r["claims"]], ["需复核", "展示值相容"])
        self.assertEqual(r["claims"][0]["calculated"], 10)
        self.put("a.csv", "Method,MAE ↓,Other\nP,40.0,7\nB,0.0,9\n")
        r = scan([path], None, tables_only=True, statements=claims)
        self.assertEqual(r["claims"][1]["status"], "未核验")

    def test_project_never_executes_and_does_not_guess(self):
        path = self.put("a.csv", "Model,A,B\nX,5,4\n")
        project = self.root / "src"
        project.mkdir()
        self.put("src/train.py", "raise SystemExit(1)\nepochs = 11\nlr=1\nlr=2\nbatch=choose()\n")
        self.put("elsewhere.py", "factor=8")
        items = [
            dict(
                kind="setting",
                file="a.csv",
                name=name,
                source=src,
                value=8,
                where="setup",
                statement="setting",
            )
            for name, src in [
                ("epochs", "train.py"),
                ("lr", "train.py"),
                ("batch", "train.py"),
                ("factor", "../elsewhere.py"),
            ]
        ]
        r = scan([path], None, tables_only=True, statements=items, project=project)
        self.assertEqual([c["status"] for c in r["claims"]], ["需复核"] + ["未核验"] * 3)
        self.assertEqual(r["claims"][0]["target"], "train.py:2")

    def test_cli_and_evidence(self):
        ex = Path(__file__).resolve().parents[1] / "examples"
        dest = self.root / "out"
        args = [
            str(ex / "paper.csv"),
            "--reference",
            str(ex / "reference.csv"),
            "--claims",
            str(ex / "claims.json"),
            "--project",
            str(ex),
            "--tables-only",
            "-o",
            str(dest),
        ]
        with patch("paper_audit.scan.Bank", side_effect=AssertionError):
            self.assertEqual(main(args), 0)
        result = json.loads((dest / "report.json").read_text())
        self.assertEqual(
            {c["rule"] for c in result["documents"][0]["checks"]},
            {"setting", "gain", "baseline", "offset", "mean"},
        )
        with (dest / "evidence.csv").open(encoding="utf-8-sig") as fp:
            rows = list(csv.reader(fp))
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(len(row) == 8 for row in rows))
        self.assertIn("Variant → Standard", (dest / "report.md").read_text())
        with self.assertRaises(FileExistsError):
            main(args)

    def test_prefix_search(self):
        b = Bank(seeds=(1, 42), families=("default_rng.normal",))
        y = np.random.default_rng(42).normal(size=137)[37:] + np.arange(100)
        hit = search(b, y)
        result = prefix_check(b, y, hit, 1)
        self.assertEqual(result["status"], "一致")
        self.assertEqual(result["candidate"]["offset"], 37)
        self.assertEqual(result["points"], 70)

    def test_curve_auto_route(self):
        f = self.put("series.csv", "step,a\n0,1\n1,2\n")
        doc = scan([f], None)["documents"][0]
        self.assertFalse(doc["error"])
        self.assertEqual(doc["series"], 0)
        self.assertIn("未查", doc["notes"][0])

    def test_weak_pdf_group_skipped_even_after_average_column(self):
        path = self.root / "unclear.pdf"
        with pymupdf.open() as pdf:
            pg = pdf.new_page()
            for i, row in enumerate(
                [
                    "Model L R Avg K J Avg",
                    "Red 1 3 2 1 5 3",
                    "Green 2 4 3 1 5 5",
                    "Blue 3 5 4 2 8 7",
                    "Gray 4 6 5 2 8 7",
                ]
            ):
                for j, t in enumerate(row.split()):
                    pg.insert_text((70 + j * 54, 80 + i * 15), t, fontsize=9)
            pdf.save(path)
        d = scan([path], None, tables_only=True)["documents"][0]
        self.assertEqual(d["coverage"]["averages"], 4)
        self.assertFalse(d["checks"])
        self.assertIn("未复算", d["notes"][0])

    def test_corrected_data_no_findings(self):
        doc = self.scores(
            "Method,A,B,C,D,Avg\nB,71.0,72.0,73.0,74.0,72.5\nP,74.0,74.0,75.0,77.0,75.0\n",
            "Method,A,C,B,D\nB,71.0,73.0,72.0,74.0\n",
        )
        self.assertFalse(doc["checks"])
        self.assertEqual(doc["coverage"]["baseline_cells"], 4)
        self.assertEqual(doc["coverage"]["averages"], 2)

    def test_unknown_and_missing_claims(self):
        path = self.put("a.csv", "Method,Metric,Second\nA,0.80,42.0\nB,0.85,43.0\n")
        statements = [
            dict(
                file="a.csv",
                kind="gain",
                method="A",
                baseline="B",
                column="Other",
                unit="points",
                direction="max",
                value="0.1",
                where="introduction",
                statement="difference",
            ),
            dict(
                file="a.csv",
                kind="setting",
                source="missing.py",
                name="x",
                where="appendix",
                statement="configuration",
                value=4,
            ),
        ]
        r = scan([path], None, tables_only=True, statements=statements, project=self.root)
        self.assertTrue(all(c["status"] == "未核验" for c in r["claims"]))
        self.assertFalse(r["documents"][0]["checks"])
