"""Grade a stream match. A match says where numbers come from, never why they are there."""
import numpy as np
from scipy import signal
from scipy.optimize import minimize
from scipy.special import expit

THRESHOLD = -3.0       # corrected log10 p needed to report anything
ROUNDING = 1e-6        # unexplained share small enough to be coordinate rounding
TIERS = {"reconstruction": "完整重建", "stream": "随机流匹配", "partial": "部分匹配", "axis": "单轴吻合"}


def _filter(v, w, start):
    """Exponential average that starts at the first value ('ema') or from zero ('ar')."""
    return signal.lfilter([1 - w], [1, -w], v, zi=[w * v[0]] if start == "ema" else [0.0])[0]


def _predict(kind, p, y, t, z, hit, whole, start, train):
    n = len(t)
    u = t / (n - 1)
    trend = [np.ones(n)]
    if kind == "poly":
        trend += [u, u ** 2, u ** 3]
    elif kind == "exp":
        trend += [np.exp(-t / np.exp(p[0]))]
    else:
        trend += [expit((t - p[1]) / np.exp(p[0]))]
    if hit["filter"] == "ema":
        w = float(expit(p[-1]))
        z = _filter(z, w, start)
        if whole:
            trend = [_filter(c, w, start) for c in trend]
    X = np.column_stack(trend + [z, z * u])
    if not np.isfinite(X).all():
        return None
    scale = np.maximum(np.linalg.norm(X[train], axis=0), 1e-12)
    c = np.linalg.lstsq(X[train] / scale, y[train], rcond=1e-12)[0] / scale
    k = len(trend)
    return X @ c, X[:, k:] @ c[k:]


def reconstruct(bank, y, hit):
    """Fit trend and noise on the first 70% of the points, then predict the rest unseen."""
    if hit["mode"] != "curve" or "row" not in hit:
        return None
    n = hit["points"]
    y = np.asarray(y, float)[:n]
    t = np.arange(n, dtype=float)
    cut = int(0.7 * n)
    train, test = slice(0, cut), slice(cut, n)
    smooth = hit["filter"] == "ema"
    tail = [np.log(hit["weight"] / (1 - hit["weight"]))] if smooth else []

    def solve(row):
        z = bank.noise(row, hit["offset"], n, "none" if smooth else hit["filter"])
        if len(z) < n:
            return None
        best = None
        for kind in ("poly", "exp", "logistic"):
            for whole, start in ([(False, "ema"), (True, "ema"), (False, "ar")] if smooth else [(False, "")]):
                def loss(p):
                    f = _predict(kind, p, y, t, z, hit, whole, start, train)
                    return 1e9 if f is None else float(np.sqrt(np.mean((f[0][train] - y[train]) ** 2)))
                grid = {"poly": [[]], "exp": [[np.log(n * a)] for a in (.04, .1, .25, .6)],
                        "logistic": [[np.log(n * a), n * b] for a in (.05, .12) for b in (.2, .4, .6)]}[kind]
                p = min((g + tail for g in grid), key=loss)
                if p:
                    p = minimize(loss, p, method="Nelder-Mead",
                                 options=dict(xatol=1e-10, fatol=1e-14, maxiter=600)).x
                e = loss(p)
                if best is None or e < 0.5 * best[0]:
                    best = e, kind, whole, _predict(kind, p, y, t, z, hit, whole, start, train), p, start
        return best

    found = solve(hit["row"])
    if found is None:
        return None
    _, kind, whole, (pred, noise), p, start = found
    level = max(float(np.std(noise[test])), 1e-12)
    err = float(np.sqrt(np.mean((pred - y)[test] ** 2)))
    other = next(i for i, (f, s) in enumerate(bank.keys) if f == hit["family"] and s != hit["seed"])
    wrong = float(np.sqrt(np.mean((solve(other)[3][0] - y)[test] ** 2)))
    out = dict(trend=kind, trend_filtered=whole, holdout_points=n - cut, holdout_rmse=err,
               relative_error=err / level, outside=int(np.sum(np.abs(pred - y) > 0.1 * level)),
               control_seed=bank.keys[other][1], control_ratio=wrong / max(err, 1e-15))
    if smooth:
        out.update(weight=float(expit(p[-1])), start=start)
    return out


def grade(bank, y, hit):
    """Attach a tier, or return None when the match could be chance."""
    if hit is None or hit["log10_p"] > THRESHOLD:
        return None
    hit = dict(hit)
    fit = reconstruct(bank, y, hit)
    if fit:
        hit["fit"] = fit
        if "weight" in fit:
            hit["weight"] = fit["weight"]
    exact = hit["mode"] == "points" and hit["unexplained"] < ROUNDING
    if exact or (fit and fit["relative_error"] < 0.02 and not fit["outside"] and fit["control_ratio"] > 20):
        hit["tier"] = "reconstruction"
    else:
        hit["tier"] = "stream" if hit["r"] >= 0.9 else "partial"
    hit.pop("row", None)
    return hit


def replay(hit):
    """Python that regenerates the matched draws."""
    kind, dist = hit["family"].split(".")
    make = {"default_rng": "g = np.random.default_rng({s})", "RandomState": "g = np.random.RandomState({s})",
            "random": "g = random.Random({s})"}[kind].format(s=hit["seed"])
    call = {("default_rng", "normal"): "g.standard_normal({n})", ("default_rng", "uniform"): "g.random({n})",
            ("RandomState", "normal"): "g.standard_normal({n})", ("RandomState", "uniform"): "g.random_sample({n})",
            ("random", "normal"): "np.array([g.gauss(0, 1) for _ in range({n})])",
            ("random", "uniform"): "np.array([g.random() for _ in range({n})])"}
    lines = ["import random", "import numpy as np", make]
    n, off = hit["points"], hit["offset"]
    if hit.get("after"):
        lines.append("g_ = " + call[kind, hit["after"][0]].format(n=hit["after"][1]) + "  # 横坐标之前已消耗")
        lines.append("z = " + call[kind, dist].format(n=n))
    elif hit["filter"] in ("even", "odd"):
        lines.append(f"z = {call[kind, dist].format(n=2 * (off + n))}[{int(hit['filter'] == 'odd')}::2][{off}:{off + n}]")
    elif hit["filter"].startswith("ma"):
        k = int(hit["filter"][2:])
        lines.append(f"v = {call[kind, dist].format(n=off + n)}")
        lines.append(f"z = np.convolve(v, np.ones({k}) / {k})[{off}:{off + n}]  # {k} 点滑动平均")
    else:
        lines.append(f"z = {call[kind, dist].format(n=off + n)}[{off}:]")
        if hit["filter"] == "cumsum":
            lines.append("z = np.cumsum(z)")
        if hit["filter"] == "ema":
            lines.append(f"for i in range(1, len(z)): z[i] = {hit['weight']:.4g} * z[i - 1] + {1 - hit['weight']:.4g} * z[i]")
    return "\n".join(lines)
