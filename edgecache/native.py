"""Thin wrapper over the optional C++ extension, with pure-Python fallbacks.

``AVAILABLE`` says whether the compiled core loaded. Every function returns
exactly what the Python reference returns, so callers never need to care.
"""
from __future__ import annotations

import os
from collections.abc import Sequence

try:  # pragma: no cover - depends on build environment
    if os.environ.get("EDGECACHE_NO_NATIVE"):
        raise ImportError("disabled by EDGECACHE_NO_NATIVE")
    import numpy as _np

    from . import _native as _ext
    AVAILABLE = True
except ImportError:  # pragma: no cover
    _ext = None
    AVAILABLE = False

NATIVE_POLICIES = ("lru", "fifo", "sieve")


def _arr(trace: Sequence[int]):
    return _np.asarray(trace, dtype=_np.uint64)


def simulate(policy: str, trace: Sequence[int], capacity: int) -> int:
    """Number of hits. Uses C++ when available and the policy is native."""
    if AVAILABLE and policy in NATIVE_POLICIES:
        return int(_ext.simulate(policy, _arr(trace), capacity))
    from .policies import make_policy
    p = make_policy(policy, capacity)
    return sum(1 for k in trace if p.access(k))


def stack_distances(trace: Sequence[int]) -> list[int]:
    if AVAILABLE:
        return _ext.stack_distances(_arr(trace)).tolist()
    from .mrc import stack_distances as py_sd
    return py_sd(trace)
