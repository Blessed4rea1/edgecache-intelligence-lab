"""Miss-ratio curves (MRCs) in one pass over the trace.

Simulating LRU once per cache size costs O(N x sizes). Mattson et al. (1970)
showed LRU obeys the *inclusion property*: an access hits in a cache of size C
iff its **stack distance** (distinct keys touched since the previous access to
the same key, plus one) is <= C. One pass that computes every stack distance
therefore yields the exact miss ratio for *all* sizes at once.

* ``stack_distances``  exact, O(N log N) with a Fenwick tree over access times
* ``shards``           SHARDS (Waldspurger et al., FAST 2015): spatially hashed
                       sampling at rate R. Distances are scaled by 1/R, which
                       cuts time and memory by about 1/R at a small error.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass

INF = -1  # cold miss marker

_MASK64 = (1 << 64) - 1


def splitmix64(x: int) -> int:
    """Stable 64-bit mixer (identical in the C++ core) for hash-based sampling."""
    x = (x + 0x9E3779B97F4A7C15) & _MASK64
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & _MASK64
    return x ^ (x >> 31)


class _Fenwick:
    __slots__ = ("n", "t")

    def __init__(self, n: int):
        self.n, self.t = n, [0] * (n + 1)

    def add(self, i: int, v: int):
        i += 1
        while i <= self.n:
            self.t[i] += v
            i += i & -i

    def prefix(self, i: int) -> int:  # sum of [0, i]
        i += 1
        s = 0
        while i > 0:
            s += self.t[i]
            i -= i & -i
        return s


def stack_distances(trace: Sequence[Hashable]) -> list[int]:
    """LRU stack distance per access (1 = most recently used); INF for first touch."""
    n = len(trace)
    bit = _Fenwick(n)
    last: dict = {}
    out = [INF] * n
    for i, k in enumerate(trace):
        p = last.get(k)
        if p is not None:
            # distinct keys whose latest access lies strictly between p and i
            out[i] = bit.prefix(i - 1) - bit.prefix(p) + 1
            bit.add(p, -1)
        bit.add(i, 1)
        last[k] = i
    return out


@dataclass
class MRC:
    """Miss-ratio curve built from a (possibly scaled) stack-distance histogram."""

    sizes: list[int]          # sorted distinct distances
    cum_hits: list[float]     # cumulative (weighted) hits up to sizes[j]
    total: float              # (weighted) number of requests

    def miss_ratio(self, capacity: int) -> float:
        j = bisect_right(self.sizes, capacity)
        hits = self.cum_hits[j - 1] if j else 0.0
        return max(0.0, min(1.0, 1.0 - hits / self.total)) if self.total else 0.0

    def curve(self, capacities: Iterable[int]) -> list[tuple[int, float]]:
        return [(c, self.miss_ratio(c)) for c in capacities]


def _build(dist_weights: dict, total: float) -> MRC:
    sizes = sorted(dist_weights)
    cum, acc = [], 0.0
    for s in sizes:
        acc += dist_weights[s]
        cum.append(acc)
    return MRC(sizes, cum, total)


def _fast_distances(trace: Sequence[Hashable]) -> list[int]:
    """Native C++ stack distances for non-negative integer keys; Python otherwise."""
    from . import native
    if native.AVAILABLE:
        try:
            return native.stack_distances(trace)
        except (TypeError, ValueError, OverflowError):
            pass
    return stack_distances(trace)


def lru_mrc(trace: Sequence[Hashable]) -> MRC:
    hist: dict = {}
    for d in _fast_distances(trace):
        if d != INF:
            hist[d] = hist.get(d, 0) + 1
    return _build(hist, float(len(trace)))


def _key_int(k: Hashable) -> int:
    return k & _MASK64 if isinstance(k, int) else hash(k) & _MASK64


def shards(trace: Sequence[Hashable], rate: float = 0.01, modulus: int = 1 << 24,
           adjust: bool = True) -> MRC:
    """Fixed-rate SHARDS. A key is sampled iff hash(key) mod P < T, with R = T/P.

    Every access to a sampled key is kept, so reuse patterns are preserved and
    distances computed on the sample, scaled by 1/R, estimate true distances.
    ``adjust`` applies the SHARDS_adj correction: the gap between the expected
    (N*R) and the actual number of sampled references is credited to the
    smallest bucket, which removes most of the bias at low sampling rates.
    """
    if not 0 < rate <= 1:
        raise ValueError("rate must be in (0, 1]")
    threshold = int(rate * modulus)
    sampled = [k for k in trace if splitmix64(_key_int(k)) % modulus < threshold]
    r = threshold / modulus
    hist: dict = {}
    for d in _fast_distances(sampled):
        if d != INF:
            s = max(1, int(round(d / r)))
            hist[s] = hist.get(s, 0.0) + 1.0 / r
    if adjust and sampled:
        diff = (len(trace) * r - len(sampled)) / r
        if hist:
            first = min(hist)
            hist[first] = hist[first] + diff
    return _build(hist, float(len(trace)))


def mean_absolute_error(a: MRC, b: MRC, capacities: Iterable[int]) -> float:
    caps = list(capacities)
    return sum(abs(a.miss_ratio(c) - b.miss_ratio(c)) for c in caps) / len(caps)
