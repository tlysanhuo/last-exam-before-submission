import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pymupdf

from paper_audit.scan import main
from tests import recipes


def draw(path):
    """One page: three seeded curves, one honest-looking curve, and a seeded scatter."""
    doc = pymupdf.open()
    page = doc.new_page()
    curves = recipes.curves()["sigmoid"][0]
    walk = np.cumsum(np.random.default_rng(31337).standard_normal(100)) * 0.01 + np.linspace(0, 0.5, 100)
    for k, c in enumerate(list(curves) + [walk]):
        page.draw_polyline([(60 + 3 * i, 300 - 250 * v) for i, v in enumerate(c)], color=(k / 4, 0, 1 - k / 4))
    x, y = recipes.scatters()["x uniform, y linear plus noise"][0]
    for a, b in zip(x, y):
        page.draw_circle((60 + 300 * a, 600 - 100 * b), 1.5, color=(0, 0, 0), fill=(0, 0.4, 0))
    jitter = np.random.default_rng(11).standard_normal(60)            # strip plot: seeded jitter, real values
    values = np.random.default_rng(271828).gamma(2.0, size=60)
    for a, b in zip(jitter, values):
        page.draw_rect(pymupdf.Rect(400 + 6 * a - 1, 300 - 20 * b - 1, 400 + 6 * a + 1, 300 - 20 * b + 1), fill=(0.5, 0, 0))
    doc.save(path)
    doc.close()


class Pdf(unittest.TestCase):
    def test_scan_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            draw(tmp / "a.pdf")
            (tmp / "bad.pdf").write_bytes(b"not a pdf")
            main([str(tmp / "a.pdf"), str(tmp / "bad.pdf"), "-o", str(tmp / "out")])
            report = json.loads((tmp / "out" / "report.json").read_text())
            good, bad = report["documents"]
            self.assertTrue(bad["error"])
            found = {(h["series"], h["family"], h["seed"], h["tier"]) for h in good["findings"]}
            for k in range(3):
                self.assertIn((f"曲线 {k + 1}", "RandomState.normal", 123, "reconstruction"), found)
            self.assertFalse([h for h in good["findings"] if h["series"] == "曲线 4"])
            self.assertIn(("散点组 1 横坐标", "RandomState.uniform", 2027, "reconstruction"), found)
            self.assertIn(("散点组 1 纵坐标", "RandomState.normal", 2027, "reconstruction"), found)
            strip = [(h["family"], h["seed"], h["tier"]) for h in good["findings"] if h["series"].startswith("散点组 2")]
            self.assertEqual(strip, [("default_rng.normal", 11, "axis")])
            text = (tmp / "out" / "report.md").read_text()
            self.assertIn("完整重建", text)
            self.assertIn("怎么读这份报告", text)
            ns = {}
            exec(next(h for h in good["findings"] if h["series"] == "曲线 2")["replay"], ns)
            self.assertTrue(np.allclose(ns["z"], np.random.RandomState(123).randn(200)[100:]))


if __name__ == "__main__":
    unittest.main()
