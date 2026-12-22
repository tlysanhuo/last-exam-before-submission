import unittest

import numpy as np

from paper_audit.evidence import THRESHOLD, grade
from paper_audit.streams import Bank, continuation, search
from tests import recipes

SEEDS = (0, 1, 2, 3, 4, 7, 11, 12, 13, 42, 123, 2027)
BANK = Bank(seeds=SEEDS)
EXPECTED = {"raw noise, one seed per curve": {1, 2, 3, 4}, "fake runs around a mean": {7},
            "decay with decaying noise": {42}, "sigmoid": {123}, "EMA of trend plus noise": {42},
            "AR(1) noise": {11, 12, 13}, "9-point moving average": {42},
            "piecewise trend plus running sum": {42}, "uniform noise": {0}}


def best(curves):
    return [search(BANK, c) for c in recipes.to_points(curves)]


class Positives(unittest.TestCase):
    def test_every_recipe_is_found(self):
        for name, (curves, filt, exact) in recipes.curves().items():
            with self.subTest(name):
                hits = [grade(BANK, c, h) for c, h in zip(recipes.to_points(curves), best(curves))]
                found = [h for h in hits if h]
                self.assertEqual(len(found), len(curves), [h and h["log10_p"] for h in best(curves)])
                self.assertTrue(all(h["filter"] == filt for h in found), [h["filter"] for h in found])
                self.assertTrue(all(h["seed"] in SEEDS and h["seed"] in EXPECTED[name] for h in found),
                                [h["seed"] for h in found])
                if exact:
                    self.assertTrue(all(h["tier"] == "reconstruction" for h in found),
                                    [(h["tier"], h.get("fit")) for h in found])

    def test_seed_and_offset_are_reported(self):
        curves, _, _ = recipes.curves()["sigmoid"]
        hits = best(curves)
        self.assertEqual([(h["family"], h["seed"], h["offset"]) for h in hits],
                         [("RandomState.normal", 123, 100 * k) for k in range(3)])

    def test_ema_weight_is_recovered(self):
        curves, _, _ = recipes.curves()["EMA of trend plus noise"]
        for c, h in zip(recipes.to_points(curves), best(curves)):
            self.assertAlmostEqual(h["weight"], 0.85, delta=0.02)
            self.assertAlmostEqual(grade(BANK, c, h)["weight"], 0.85, places=4)

    def test_scatter_axes(self):
        for name, groups in recipes.scatters().items():
            for x, y in groups:
                x, y = recipes.to_points([x])[0], recipes.to_points([y])[0]
                hx = search(BANK, x, mode="points")
                self.assertLess(hx["log10_p"], THRESHOLD, name)
                self.assertEqual(grade(BANK, x, hx)["tier"], "reconstruction")
                if name.startswith("clusters"):
                    self.assertLess(search(BANK, y, x=x, mode="points")["log10_p"], THRESHOLD)

    def test_y_follows_x_in_the_same_generator(self):
        x, y = recipes.scatters()["x uniform, y linear plus noise"][0]
        hx = search(BANK, x, mode="points")
        self.assertEqual((hx["family"], hx["seed"], hx["offset"]), ("RandomState.uniform", 2027, 0))
        hy = continuation(BANK, hx, y, x)
        self.assertEqual(grade(BANK, y, hy)["tier"], "reconstruction")
        self.assertEqual(hy["family"], "RandomState.normal")


class Negatives(unittest.TestCase):
    def test_unlisted_seeds_do_not_match(self):
        rng = np.random.default_rng(987654321)
        worst, count = 0, 0
        for _ in range(3):
            fresh = lambda s: int(rng.integers(10 ** 6, 2 ** 31))
            for name, (curves, _, _) in recipes.curves(fresh).items():
                for h in best(curves):
                    count += 1
                    worst = min(worst, h["log10_p"]) if h else worst
                    self.assertFalse(h and h["log10_p"] <= THRESHOLD, (name, h))
            for groups in recipes.scatters(fresh).values():
                for x, y in groups:
                    for h in (search(BANK, x, mode="points"), search(BANK, y, x=x, mode="points")):
                        count += 1
                        self.assertGreater(h["log10_p"], THRESHOLD)
        self.assertGreater(count, 80)
        self.assertGreater(worst, THRESHOLD)

    def test_one_edited_point_blocks_a_rebuild(self):
        curves, _, _ = recipes.curves()["sigmoid"]
        y = recipes.to_points(curves)[0].copy()
        y[-5] += 0.3 * np.std(np.diff(y))
        h = grade(BANK, y, search(BANK, y))
        self.assertIsNotNone(h)
        self.assertNotEqual(h["tier"], "reconstruction")

    def test_flat_and_short_series_are_skipped(self):
        self.assertIsNone(search(BANK, np.ones(100)))
        self.assertIsNone(search(BANK, np.arange(10.0)))
        self.assertIsNone(search(BANK, np.linspace(0, 1, 100) ** 2))


if __name__ == "__main__":
    unittest.main()
