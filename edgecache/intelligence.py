"""The "intelligence" layer.

1. ``tune_slru``   - successive-halving search for the best SLRU configuration.
2. ``features``    - cheap statistical fingerprint of a trace.
3. ``PolicyAdvisor`` - k-NN model trained on synthetic workloads that predicts
   the best policy for an unseen trace *without* replaying every policy.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .bench import compare, run
from .workloads import WORKLOADS, generate


def tune_slru(trace: Sequence, capacity: int, candidates: int = 16,
              seed: int = 0) -> tuple[float, float]:
    """Return (best_protected_frac, hit_ratio) using successive halving.

    Each round evaluates survivors on a longer prefix of the trace and keeps
    the better half - the same idea used by Hyperband for ML hyperparameters.
    """
    rng = random.Random(seed)
    pool = sorted({round(rng.uniform(0.0, 0.95), 3) for _ in range(candidates)} | {0.0, 0.8})
    budget = max(len(trace) // 2 ** max(1, int(math.log2(len(pool)))), 1)
    while len(pool) > 1:
        prefix = trace[: min(len(trace), budget)]
        scored = sorted(pool, key=lambda f: run("slru", prefix, capacity, protected_frac=f).hit_ratio,
                        reverse=True)
        pool = scored[: max(1, len(scored) // 2)]
        budget *= 2
    best = pool[0]
    return best, run("slru", trace, capacity, protected_frac=best).hit_ratio


def features(trace: Sequence, capacity: int) -> list[float]:
    """Fingerprint: unique ratio, one-hit-wonder ratio, top-key concentration,
    cache-to-working-set ratio and a reuse-within-capacity estimate."""
    n = len(trace)
    if n == 0:
        return [0.0] * 5
    counts = Counter(trace)
    uniq = len(counts)
    one_hit = sum(1 for c in counts.values() if c == 1) / uniq
    top = sum(c for _, c in counts.most_common(max(1, capacity))) / n
    last: dict = {}
    short_reuse = 0
    for i, k in enumerate(trace):
        j = last.get(k)
        if j is not None and i - j <= capacity:
            short_reuse += 1
        last[k] = i
    return [uniq / n, one_hit, top, min(1.0, capacity / uniq), short_reuse / n]


@dataclass
class PolicyAdvisor:
    k: int = 3
    _X: list[list[float]] = None  # type: ignore[assignment]
    _y: list[str] = None  # type: ignore[assignment]

    def fit(self, samples: int = 40, n: int = 4000, seed: int = 0) -> PolicyAdvisor:
        rng = random.Random(seed)
        self._X, self._y = [], []
        names = list(WORKLOADS)
        for i in range(samples):
            wl = names[i % len(names)]
            keyspace = rng.choice([200, 500, 1000, 2000])
            capacity = rng.choice([32, 64, 128, 256])
            trace = generate(wl, n, keyspace, seed=rng.randrange(10 ** 6))
            best = compare(trace, capacity)[0].policy
            self._X.append(features(trace, capacity))
            self._y.append(best)
        return self

    def predict(self, trace: Sequence, capacity: int) -> str:
        if not self._X:
            raise RuntimeError("call fit() first")
        f = features(trace, capacity)
        dists = sorted((math.dist(f, x), y) for x, y in zip(self._X, self._y, strict=True))
        votes = Counter(y for _, y in dists[: self.k])
        return votes.most_common(1)[0][0]
