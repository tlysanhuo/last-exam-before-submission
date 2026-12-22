"""Search one plotted series against seeded generator streams, whatever its smooth trend.

A curve is modelled as  trend(t) + scale(t) * filter(noise).  The filter is undone on the observed
side (a difference, or y[i] - w*y[i-1] for an exponential average), a small smooth basis removes
what is left of the trend, and the rest is correlated with every window of every stream by FFT.
The best windows are checked exactly, and the evidence is corrected for every window tried and
for autocorrelation.
"""
import random

import numpy as np
from scipy import fft, signal
from scipy.optimize import minimize_scalar

COMMON = (111, 123, 222, 314, 333, 420, 456, 666, 777, 908, 999, 1000, 1234, 1337, 2020, 2021, 2022,
          2023, 2024, 2025, 2026, 2027, 2028, 3407, 4242, 12345)
SEEDS = tuple(range(101)) + COMMON
LENGTH = 4096          # draws searched per stream
MIN_POINTS = 24
MAX_POINTS = 2048
EMA = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95)   # weight on the previous value
MA = (3, 5, 7, 9)
FAMILIES = ("default_rng.normal", "default_rng.uniform", "RandomState.normal",
            "RandomState.uniform", "random.normal", "random.uniform")


class Source:
    """One seeded generator. Mixed calls consume it the way a plotting script would."""

    def __init__(self, family, seed):
        self.kind = family.split(".")[0]
        self.rng = {"default_rng": np.random.default_rng, "RandomState": np.random.RandomState,
                    "random": random.Random}[self.kind](seed)

    def uniform(self, n):
        if self.kind == "random":
            return np.array([self.rng.random() for _ in range(n)])
        return self.rng.random(n) if self.kind == "default_rng" else self.rng.random_sample(n)

    def normal(self, n):
        if self.kind == "random":
            return np.array([self.rng.gauss(0, 1) for _ in range(n)])
        return self.rng.standard_normal(n)

    def draw(self, dist, n):
        return self.normal(n) if dist == "normal" else self.uniform(n)


def draws(family, seed, n):
    return Source(family, seed).draw(family.split(".")[1], n)


def trailing_mean(v, w):
    return signal.lfilter(np.ones(w) / w, [1], v, axis=-1)


class Bank:
    """Streams and the tables searched, held once per process."""

    def __init__(self, seeds=SEEDS, families=FAMILIES, length=LENGTH):
        self.keys = [(f, int(s)) for f in families for s in dict.fromkeys(seeds)]
        self.length = length
        self.z = np.stack([draws(f, s, length) for f, s in self.keys])
        self.z -= np.array([0.5 * f.endswith("uniform") for f, _ in self.keys])[:, None]
        t = {"diff": np.diff(self.z, axis=1), "z": self.z[:, 1:], "raw": self.z,
             "even": self.z[:, ::2], "odd": self.z[:, 1::2]}
        for w in MA:
            t[f"ma{w}"] = np.diff(trailing_mean(self.z, w), axis=1)
        self.tables = {k: v.astype(np.float32) for k, v in t.items()}
        self.nfft = fft.next_fast_len(length + MAX_POINTS, real=True)
        self._spec, self._norm = {}, {}

    def spectrum(self, name):
        if name not in self._spec:
            self._spec[name] = fft.rfft(self.tables[name], self.nfft, axis=1, workers=4)
        return self._spec[name]

    def norm(self, name, m):
        """Centred norm of every length-m window."""
        k = name, m
        if k not in self._norm:
            if len(self._norm) > 24:
                self._norm.clear()
            t = np.pad(self.tables[name].astype(float), ((0, 0), (1, 0)))
            a, b = np.cumsum(t, axis=1), np.cumsum(t * t, axis=1)
            s = a[:, m:] - a[:, :-m]
            self._norm[k] = np.sqrt(np.maximum(b[:, m:] - b[:, :-m] - s * s / m, 1e-12)).astype(np.float32)
        return self._norm[k]

    def noise(self, row, start, n, name, weight=None):
        """The filtered draws behind n plotted points that start at draw `start`."""
        z = self.z[row]
        if name in ("even", "odd"):
            return z[(name == "odd")::2][start:start + n]
        if name.startswith("ma"):
            return trailing_mean(z, int(name[2:]))[start:start + n]
        v = z[start:start + n]
        if name == "ema":
            return signal.lfilter([1 - weight], [1, -weight], v, zi=[weight * v[0]])[0]
        return np.cumsum(v) if name == "cumsum" else v


def lag_products(name, own):
    """Sum of products of the two autocorrelations, which sets the variance of their correlation."""
    k = 1 if name == "diff" else int(name[2:]) if name.startswith("ma") else 0
    return -0.5 * own[k - 1] if 0 < k <= len(own) else 0.0


def autocorrelation(v, lags):
    v = v - v.mean()
    return np.array([(v[k:] @ v[:-k]) / (v @ v) for k in range(1, lags + 1)])


def smooth_basis(m):
    t = np.arange(m) / m
    return np.column_stack([np.polynomial.chebyshev.chebvander(np.linspace(-1, 1, m), 4),
                            np.exp(-t / 0.05), np.exp(-t / 0.2)])


def kinks(d, basis, most=2):
    """Places where a piecewise-linear trend changes slope: steps in the differenced series."""
    m, out = len(d), []
    steps = np.tri(m, m, -1)[:, 2:m - 2]                 # column j is a step after index j + 2
    for _ in range(most):
        q = np.linalg.qr(basis)[0]
        r = d - q @ (q.T @ d)
        s = steps - q @ (q.T @ steps)
        size = np.sum(s * s, axis=0)
        gain = np.where(size > 1e-9, (r @ s) ** 2 / np.maximum(size, 1e-9), 0)
        j = int(np.argmax(gain))
        if gain[j] < 0.5 * (r @ r):
            break
        out.append(j + 2)
        basis = np.column_stack([basis, np.arange(m) > j + 2])
    return out


def residual(d, basis):
    q = np.linalg.qr(basis)[0]
    r = d - q @ (q.T @ d)
    return r, q, float(np.linalg.norm(r))


class Probe:
    """One detrended series, ready to be compared with stream windows.

    The series is modelled as  basis @ b + c * envelope * window.  Dividing by the envelope and
    projecting out the basis leaves a unit vector g that depends on the series alone. For a window
    unrelated to the series, the partial correlation computed by `match` then has a known
    distribution with len(g) - columns degrees of freedom, whatever the shape of the series.
    """

    def __init__(self, d, basis, flatten):
        r, _, size = residual(d, basis)
        self.ok = size > 1e-4 * max(np.linalg.norm(d - d.mean()), 1e-12)
        if not self.ok:
            return
        scale = np.ones(len(d))
        if flatten:                                   # log-linear envelope for noise that fades or grows
            e = np.convolve(np.pad(r * r, 4, mode="reflect"), np.ones(9) / 9, "valid")
            t = np.arange(len(d)) - len(d) / 2
            scale = np.exp(np.clip(np.polyfit(t, np.log(e + 1e-6 * e.mean()), 1)[0] * t, -3, 3) / 2)
        g, self.q, size = residual(d / scale, basis / scale[:, None])
        self.g = g / size
        self.columns = basis.shape[1]

    def match(self, window):
        """Squared partial correlation with one window."""
        w = window - self.q @ (self.q.T @ window)
        return min(float((self.g @ window) ** 2 / max(w @ w, 1e-30)), 1 - 1e-15)


def search(bank, y, x=None, mode="curve", series=1):
    """Best stream match, or None when the series holds too little information.

    mode 'curve' treats y as a path in time. mode 'points' treats it as ordered draws, with an
    optional smooth dependence on x. `series` is how many series the whole run searches.
    """
    y = np.asarray(y, float)[:MAX_POINTS]
    n = len(y)
    if n < MIN_POINTS or not np.isfinite(y).all() or np.ptp(y) < 1e-9:
        return None
    if mode == "curve":
        d1 = np.diff(y)
        base = smooth_basis(n - 1)
        marks = np.arange(n - 1)
        for j in kinks(d1, base):
            base = np.column_stack([base, marks > j, np.maximum(marks - j, 0)])
        plans = [(1.0, d1, ("diff", "z") + tuple(f"ma{w}" for w in MA))]
        plans += [(w, y[1:] - w * y[:-1], ("z",)) for w in EMA]
    else:
        base = np.ones((n, 1)) if x is None else np.polynomial.chebyshev.chebvander(
            2 * (np.asarray(x, float)[:n] - np.min(x)) / np.ptp(x) - 1, 3)
        plans = [(None, y, ("raw", "even", "odd"))]
    m = len(plans[0][1])
    if np.linalg.norm(residual(plans[0][1], base)[0]) < 1e-7 * np.ptp(y):
        return None
    trials, found = 0, []
    for w, d, names in plans:
        probe = Probe(d, base, False)
        if not probe.ok:
            continue
        spec = np.conj(fft.rfft(probe.g.astype(np.float32), bank.nfft))
        for name in names:
            width = bank.tables[name].shape[1] - m + 1
            if width < 1:
                continue
            c = fft.irfft(bank.spectrum(name) * spec, bank.nfft, axis=1, workers=4)[:, :width]
            c = np.abs(c) / bank.norm(name, m)
            trials += c.size
            for k in np.argpartition(c, -3, axis=None)[-3:]:
                i, j = np.unravel_index(k, c.shape)
                found.append((float(c[i, j]), w, name, int(i), int(j)))
    best = None
    shapes = (False, True) if mode == "curve" else (False,)     # constant or fading noise amplitude
    for _, grid, name, i, j in sorted(found, reverse=True)[:10]:
        col = bank.tables[name][i, j:j + m].astype(float)
        label = {"diff": "none", "z": "cumsum" if grid == 1.0 else "ema"}.get(name, name)
        for flatten in shapes:
            w, d, extra = grid, plans[0][1], np.log10(len(shapes))
            if label == "ema":
                def miss(v):
                    probe = Probe(y[1:] - v * y[:-1], base, flatten)
                    return -probe.match(col) if probe.ok else 0.0
                w = float(minimize_scalar(miss, bounds=(max(w - 0.08, 0.02), min(w + 0.08, 0.995)),
                                          method="bounded", options=dict(xatol=1e-7)).x)
                d, extra = y[1:] - w * y[:-1], extra + 1          # the weight was tuned, so charge for it
            probe = Probe(d, base, flatten)
            if not probe.ok:
                continue
            spread = max(1.0, 1 + 2 * lag_products(name, autocorrelation(probe.g, min(12, m // 4))))
            dof = m / spread - probe.columns - 1
            if dof < 10:
                continue
            c2 = probe.match(col)
            p = dof / 2 * np.log10(1 - c2) + np.log10(trials) + np.log10(max(series, 1)) + extra
            if best is None or p < best["log10_p"]:
                f, s = bank.keys[i]
                best = dict(family=f, seed=s, offset=j, filter=label, weight=w if label == "ema" else None,
                            fading=flatten, r=float(np.sqrt(c2)), unexplained=float(1 - c2),
                            log10_p=float(p), points=n, mode=mode, row=i, trials=int(trials))
    return best


def continuation(bank, hit, y, x, series=1):
    """After x matched one generator, test whether the next draws of the same generator explain y."""
    family, seed, n = hit["family"], hit["seed"], hit["points"]
    y = np.asarray(y, float)[:n]
    probe = Probe(y, np.polynomial.chebyshev.chebvander(
        2 * (np.asarray(x, float)[:n] - np.min(x)) / np.ptp(x) - 1, 3), False)
    if not probe.ok or n < 16:
        return None
    best = None
    for dist in ("normal", "uniform"):
        src = Source(family, seed)
        src.draw(family.split(".")[1], hit["offset"] + n)
        c2 = probe.match(src.draw(dist, n))
        p = (n - 5) / 2 * np.log10(1 - c2) + np.log10(2 * max(series, 1))
        if best is None or p < best["log10_p"]:
            best = dict(family=f"{family.split('.')[0]}.{dist}", seed=seed, offset=0, filter="none",
                        weight=None, r=float(np.sqrt(c2)), unexplained=float(1 - c2), log10_p=float(p),
                        points=n, mode="points", after=[family.split(".")[1], hit["offset"] + n], trials=2)
    return best
