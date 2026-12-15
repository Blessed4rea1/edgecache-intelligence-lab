"""Synthetic workload generators that mimic real access patterns.

All generators are deterministic given ``seed`` so benchmarks are reproducible.
"""
from __future__ import annotations

import bisect
import itertools
import random
from typing import Callable, Dict, List


def uniform(n: int, keyspace: int, seed: int = 0) -> List[int]:
    rng = random.Random(seed)
    return [rng.randrange(keyspace) for _ in range(n)]


def zipf(n: int, keyspace: int, alpha: float = 1.0, seed: int = 0) -> List[int]:
    """Skewed popularity (CDNs, web objects, key-value stores)."""
    rng = random.Random(seed)
    weights = [1.0 / (i ** alpha) for i in range(1, keyspace + 1)]
    cdf = list(itertools.accumulate(weights))
    total = cdf[-1]
    perm = list(range(keyspace))
    rng.shuffle(perm)  # popular keys are not just the small integers
    return [perm[bisect.bisect_left(cdf, rng.random() * total)] for _ in range(n)]


def loop(n: int, keyspace: int, seed: int = 0) -> List[int]:
    """Cyclic scan larger than the cache: the classic LRU worst case."""
    return [i % keyspace for i in range(n)]


def scan_mixed(n: int, keyspace: int, hot_frac: float = 0.1,
               scan_prob: float = 0.3, seed: int = 0) -> List[int]:
    """A hot working set polluted by one-off sequential scans (databases)."""
    rng = random.Random(seed)
    hot = max(1, int(keyspace * hot_frac))
    out, scan_ptr = [], keyspace
    for _ in range(n):
        if rng.random() < scan_prob:
            out.append(scan_ptr)
            scan_ptr += 1
        else:
            out.append(rng.randrange(hot))
    return out


def phase_shift(n: int, keyspace: int, phases: int = 4, alpha: float = 1.1,
                seed: int = 0) -> List[int]:
    """Popularity moves between disjoint key ranges over time."""
    out: List[int] = []
    per = n // phases
    for p in range(phases):
        size = per if p < phases - 1 else n - per * (phases - 1)
        base = p * keyspace
        out.extend(base + k for k in zipf(size, keyspace, alpha, seed + p))
    return out


WORKLOADS: Dict[str, Callable[..., List[int]]] = {
    "uniform": uniform,
    "zipf": zipf,
    "loop": loop,
    "scan_mixed": scan_mixed,
    "phase_shift": phase_shift,
}


def generate(name: str, n: int, keyspace: int, seed: int = 0, **kwargs) -> List[int]:
    if name not in WORKLOADS:
        raise ValueError(f"unknown workload {name!r}; choose from {sorted(WORKLOADS)}")
    return WORKLOADS[name](n, keyspace, seed=seed, **kwargs)
