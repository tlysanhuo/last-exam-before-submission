"""Synthetic figures built the way the ETH report describes. `seed` maps the seed each recipe uses."""
import numpy as np

R, G = np.random.RandomState, np.random.default_rng


def ema(v, w):
    out = np.array(v, float)
    for i in range(1, len(out)):
        out[i] = w * out[i - 1] + (1 - w) * out[i]
    return out


def ar1(e, p):
    out = np.array(e, float)
    for i in range(1, len(out)):
        out[i] = p * out[i - 1] + e[i]
    return out


def rise(n, a, tau):
    return a * (1 - np.exp(-np.arange(n) / tau))


def curves(seed=lambda s: s):
    """name -> (curves, filter expected, whether an exact rebuild is expected)"""
    out = {}
    out["raw noise, one seed per curve"] = [12 + rise(41, a, t) + 0.3 * R(seed(s)).randn(41)
                                            for s, a, t in [(1, 14, 8), (2, 21, 9), (3, 18, 7), (4, 32.6, 6)]], "none", True
    g = G(seed(7))
    fam = []
    for k in range(3):
        mean = 0.3 + rise(101, 0.4 + 0.03 * k, 20) + 0.012 * ema(g.standard_normal(101), 0.6)
        fam += [mean + 0.02 * g.standard_normal(101) * (1 - 0.5 * np.arange(101) / 100) for _ in range(3)]
    out["fake runs around a mean"] = fam, "none", False
    r, t = R(seed(42)), np.arange(150)
    out["decay with decaying noise"] = [a + np.exp(-t / tt) + 0.04 * np.exp(-t / 60) * r.randn(150)
                                        for a, tt in [(.3, 30), (.25, 25), (.2, 22)]], "none", False
    r, t = R(seed(123)), np.arange(100)
    out["sigmoid"] = [a / (1 + np.exp(-(t - c) / 12)) + 0.01 * r.randn(100)
                      for a, c in [(.6, 30), (.5, 40), (.7, 28)]], "none", True
    r = R(seed(42))
    out["EMA of trend plus noise"] = [ema(rise(40, a, 9) + 0.2 * r.randn(40), 0.85) for a in (3, 4, 4.5, 6)], "ema", True
    out["AR(1) noise"] = [1.6 - 0.0004 * np.arange(200) * k + 0.02 * ar1(G(seed(s)).standard_normal(200), 0.8)
                          for k, s in [(1, 11), (.9, 12), (.2, 13)]], "ema", True
    g = G(seed(42))
    out["9-point moving average"] = [np.convolve(0.5 + 0.3 * np.exp(-np.arange(208) / tt) + 0.02 * g.standard_normal(208),
                                                 np.ones(9) / 9, "valid") for tt in (50, 60)], "ma9", False
    r = R(seed(42))
    out["piecewise trend plus running sum"] = [np.interp(np.arange(100), [0, 20, 100], [45, b, b - 2])
                                               + 0.05 * np.cumsum(r.randn(100)) for b in (36, 31, 28)], "cumsum", False
    g = G(seed(0))
    out["uniform noise"] = [rise(80, a, 15) + 0.05 * g.random(80) for a in (.6, .7, .8)], "none", True
    return out


def scatters(seed=lambda s: s):
    r = R(seed(2027))
    x = 0.05 + 0.9 * r.rand(184)
    out = {"x uniform, y linear plus noise": [(x, 0.3 - 1.2 * x + 0.25 * r.randn(184))]}
    g = G(seed(42))
    out["clusters from consecutive blocks"] = [(a + 0.5 * g.standard_normal(40), b + 0.4 * g.standard_normal(40))
                                               for a, b in [(4, 3), (9, 2), (12, 4)]]
    return out


def to_points(curves_):
    """Scale to a plot about 120 pt tall and round like a PDF content stream."""
    flat = np.concatenate([np.ravel(c) for c in curves_])
    return [np.round(np.asarray(c) * 120 / np.ptp(flat), 4) for c in curves_]
