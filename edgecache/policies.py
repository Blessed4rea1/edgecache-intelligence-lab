"""Cache replacement policies.

Every policy exposes the same tiny interface so the benchmark harness and the
auto-tuner can treat them interchangeably:

    policy = LRU(capacity=128)
    hit = policy.access(key)   # True on hit, False on miss (key is then admitted)
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict
from typing import Hashable, Dict, Type


class CachePolicy:
    name = "base"

    def __init__(self, capacity: int):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity

    def access(self, key: Hashable) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def __len__(self) -> int:  # pragma: no cover - interface
        raise NotImplementedError

    def __contains__(self, key: Hashable) -> bool:  # pragma: no cover
        raise NotImplementedError


class FIFO(CachePolicy):
    name = "fifo"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self._q: "OrderedDict[Hashable, None]" = OrderedDict()

    def access(self, key):
        if key in self._q:
            return True
        if len(self._q) >= self.capacity:
            self._q.popitem(last=False)
        self._q[key] = None
        return False

    def __len__(self):
        return len(self._q)

    def __contains__(self, key):
        return key in self._q


class LRU(CachePolicy):
    name = "lru"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self._d: "OrderedDict[Hashable, None]" = OrderedDict()

    def access(self, key):
        if key in self._d:
            self._d.move_to_end(key)
            return True
        if len(self._d) >= self.capacity:
            self._d.popitem(last=False)
        self._d[key] = None
        return False

    def __len__(self):
        return len(self._d)

    def __contains__(self, key):
        return key in self._d


class LFU(CachePolicy):
    """O(1) LFU with LRU tie-breaking inside each frequency bucket."""

    name = "lfu"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self._freq: Dict[Hashable, int] = {}
        self._buckets: "defaultdict[int, OrderedDict]" = defaultdict(OrderedDict)
        self._min = 0

    def _touch(self, key):
        f = self._freq[key]
        del self._buckets[f][key]
        if not self._buckets[f]:
            del self._buckets[f]
            if self._min == f:
                self._min = f + 1
        self._freq[key] = f + 1
        self._buckets[f + 1][key] = None

    def access(self, key):
        if key in self._freq:
            self._touch(key)
            return True
        if len(self._freq) >= self.capacity:
            victim, _ = self._buckets[self._min].popitem(last=False)
            if not self._buckets[self._min]:
                del self._buckets[self._min]
            del self._freq[victim]
        self._freq[key] = 1
        self._buckets[1][key] = None
        self._min = 1
        return False

    def __len__(self):
        return len(self._freq)

    def __contains__(self, key):
        return key in self._freq


class Clock(CachePolicy):
    """Second-chance CLOCK approximation of LRU (used in real OS page caches)."""

    name = "clock"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self._slots: list = []
        self._ref: list = []
        self._index: Dict[Hashable, int] = {}
        self._hand = 0

    def access(self, key):
        idx = self._index.get(key)
        if idx is not None:
            self._ref[idx] = True
            return True
        if len(self._slots) < self.capacity:
            self._index[key] = len(self._slots)
            self._slots.append(key)
            self._ref.append(False)
            return False
        while self._ref[self._hand]:
            self._ref[self._hand] = False
            self._hand = (self._hand + 1) % self.capacity
        del self._index[self._slots[self._hand]]
        self._slots[self._hand] = key
        self._ref[self._hand] = False
        self._index[key] = self._hand
        self._hand = (self._hand + 1) % self.capacity
        return False

    def __len__(self):
        return len(self._slots)

    def __contains__(self, key):
        return key in self._index


class SLRU(CachePolicy):
    """Segmented LRU with a tunable protected-segment fraction.

    New keys enter *probation*; a second hit promotes them to *protected*.
    ``protected_frac`` is the knob the auto-tuner searches over.
    """

    name = "slru"

    def __init__(self, capacity: int, protected_frac: float = 0.8):
        super().__init__(capacity)
        if not 0.0 <= protected_frac < 1.0:
            raise ValueError("protected_frac must be in [0, 1)")
        self.protected_frac = protected_frac
        self._prot_cap = int(capacity * protected_frac)
        self._prob: "OrderedDict[Hashable, None]" = OrderedDict()
        self._prot: "OrderedDict[Hashable, None]" = OrderedDict()

    def access(self, key):
        if key in self._prot:
            self._prot.move_to_end(key)
            return True
        if key in self._prob:
            del self._prob[key]
            if self._prot_cap == 0:
                self._prob[key] = None
                return True
            if len(self._prot) >= self._prot_cap:
                demoted, _ = self._prot.popitem(last=False)
                self._prob[demoted] = None
            self._prot[key] = None
            return True
        if len(self._prob) + len(self._prot) >= self.capacity:
            if self._prob:
                self._prob.popitem(last=False)
            else:
                self._prot.popitem(last=False)
        self._prob[key] = None
        return False

    def __len__(self):
        return len(self._prob) + len(self._prot)

    def __contains__(self, key):
        return key in self._prob or key in self._prot


class ARC(CachePolicy):
    """Adaptive Replacement Cache (Megiddo & Modha, FAST 2003).

    Balances recency (T1) and frequency (T2) using ghost lists B1/B2 to
    self-tune the target size ``p`` of T1 online.
    """

    name = "arc"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self.p = 0.0
        self.t1: "OrderedDict[Hashable, None]" = OrderedDict()
        self.t2: "OrderedDict[Hashable, None]" = OrderedDict()
        self.b1: "OrderedDict[Hashable, None]" = OrderedDict()
        self.b2: "OrderedDict[Hashable, None]" = OrderedDict()

    def _replace(self, in_b2: bool):
        if self.t1 and (len(self.t1) > self.p or (in_b2 and len(self.t1) == self.p)):
            k, _ = self.t1.popitem(last=False)
            self.b1[k] = None
        elif self.t2:
            k, _ = self.t2.popitem(last=False)
            self.b2[k] = None
        else:  # only T1 holds entries
            k, _ = self.t1.popitem(last=False)
            self.b1[k] = None

    def _full(self) -> bool:
        return len(self.t1) + len(self.t2) >= self.capacity

    def access(self, key):
        c = self.capacity
        if key in self.t1:
            del self.t1[key]
            self.t2[key] = None
            return True
        if key in self.t2:
            self.t2.move_to_end(key)
            return True
        if key in self.b1:
            self.p = min(c, self.p + max(len(self.b2) / len(self.b1), 1))
            if self._full():
                self._replace(False)
            del self.b1[key]
            self.t2[key] = None
            return False
        if key in self.b2:
            self.p = max(0.0, self.p - max(len(self.b1) / len(self.b2), 1))
            if self._full():
                self._replace(True)
            del self.b2[key]
            self.t2[key] = None
            return False
        l1 = len(self.t1) + len(self.b1)
        total = l1 + len(self.t2) + len(self.b2)
        if l1 >= c:
            if len(self.t1) < c:
                self.b1.popitem(last=False)
                if self._full():
                    self._replace(False)
            else:
                self.t1.popitem(last=False)
        elif total >= c:
            if total >= 2 * c:
                self.b2.popitem(last=False)
            if self._full():
                self._replace(False)
        self.t1[key] = None
        return False

    def __len__(self):
        return len(self.t1) + len(self.t2)

    def __contains__(self, key):
        return key in self.t1 or key in self.t2


class RandomEviction(CachePolicy):
    """Evicts a uniformly random resident key. Immune to the cyclic-scan
    pathology that drives LRU/FIFO/ARC to a 0% hit ratio."""

    name = "random"

    def __init__(self, capacity: int, seed: int = 0):
        super().__init__(capacity)
        import random as _r
        self._rng = _r.Random(seed)
        self._keys: list = []
        self._pos: Dict[Hashable, int] = {}

    def access(self, key):
        if key in self._pos:
            return True
        if len(self._keys) >= self.capacity:
            i = self._rng.randrange(len(self._keys))
            victim = self._keys[i]
            del self._pos[victim]
            self._keys[i] = key
            self._pos[key] = i
        else:
            self._pos[key] = len(self._keys)
            self._keys.append(key)
        return False

    def __len__(self):
        return len(self._keys)

    def __contains__(self, key):
        return key in self._pos


POLICIES: Dict[str, Type[CachePolicy]] = {
    cls.name: cls for cls in (FIFO, LRU, LFU, Clock, SLRU, ARC, RandomEviction)
}


def make_policy(name: str, capacity: int, **kwargs) -> CachePolicy:
    try:
        return POLICIES[name](capacity, **kwargs)
    except KeyError:
        raise ValueError(f"unknown policy {name!r}; choose from {sorted(POLICIES)}")
