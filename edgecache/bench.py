"""Benchmark harness: replay traces through policies and collect metrics."""
from __future__ import annotations

import time
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass

from .policies import POLICIES, make_policy


@dataclass
class Result:
    policy: str
    capacity: int
    requests: int
    hits: int
    hit_ratio: float
    ops_per_sec: float

    def as_dict(self):
        return asdict(self)


def run(policy_name: str, trace: Sequence, capacity: int, **kwargs) -> Result:
    policy = make_policy(policy_name, capacity, **kwargs)
    access = policy.access
    t0 = time.perf_counter()
    hits = sum(1 for k in trace if access(k))
    dt = max(time.perf_counter() - t0, 1e-9)
    n = len(trace)
    return Result(policy_name, capacity, n, hits, hits / n if n else 0.0, n / dt)


def compare(trace: Sequence, capacity: int,
            policies: Iterable[str] = tuple(POLICIES)) -> list[Result]:
    results = [run(p, trace, capacity) for p in policies]
    return sorted(results, key=lambda r: r.hit_ratio, reverse=True)


def belady_hit_ratio(trace: Sequence, capacity: int) -> float:
    """Optimal offline (Belady/MIN) hit ratio: the upper bound for any policy."""
    import heapq

    n = len(trace)
    next_use = [n] * n
    last = {}
    for i in range(n - 1, -1, -1):
        next_use[i] = last.get(trace[i], n + i)  # unique sentinel if never reused
        last[trace[i]] = i
    cache = {}  # key -> next use index
    heap: list = []  # (-next_use, key)
    hits = 0
    for i, k in enumerate(trace):
        if k in cache:
            hits += 1
        elif len(cache) >= capacity:
            while True:
                nu, victim = heapq.heappop(heap)
                if cache.get(victim) == -nu:
                    del cache[victim]
                    break
        cache[k] = next_use[i]
        heapq.heappush(heap, (-next_use[i], k))
    return hits / n if n else 0.0


def format_table(results: list[Result], optimal: float | None = None) -> str:
    lines = [f"{'policy':<8} {'hit_ratio':>9} {'Mops/s':>8}", "-" * 27]
    for r in results:
        lines.append(f"{r.policy:<8} {r.hit_ratio:>9.4f} {r.ops_per_sec / 1e6:>8.2f}")
    if optimal is not None:
        lines.append(f"{'belady':<8} {optimal:>9.4f} {'(bound)':>8}")
    return "\n".join(lines)
