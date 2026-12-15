"""Cache replacement policies.

Every policy exposes the same tiny interface so the benchmark harness and the
auto-tuner can treat them interchangeably:

    policy = LRU(capacity=128)
    hit = policy.access(key)   # True on hit, False on miss (key is then admitted)
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict
from collections.abc import Hashable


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
        self._q: OrderedDict[Hashable, None] = OrderedDict()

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
        self._d: OrderedDict[Hashable, None] = OrderedDict()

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
        self._freq: dict[Hashable, int] = {}
        self._buckets: defaultdict[int, OrderedDict] = defaultdict(OrderedDict)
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
        self._index: dict[Hashable, int] = {}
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
        self._prob: OrderedDict[Hashable, None] = OrderedDict()
        self._prot: OrderedDict[Hashable, None] = OrderedDict()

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
        self.t1: OrderedDict[Hashable, None] = OrderedDict()
        self.t2: OrderedDict[Hashable, None] = OrderedDict()
        self.b1: OrderedDict[Hashable, None] = OrderedDict()
        self.b2: OrderedDict[Hashable, None] = OrderedDict()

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
        self._pos: dict[Hashable, int] = {}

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


class _Node:
    __slots__ = ("key", "visited", "newer", "older")

    def __init__(self, key):
        self.key, self.visited, self.newer, self.older = key, False, None, None


class SIEVE(CachePolicy):
    """SIEVE (Zhang et al., NSDI 2024).

    A FIFO queue plus one "visited" bit per object and a hand that sweeps from
    the oldest toward the newest entry. Hits only set the bit (lock-free in a
    real implementation); the hand evicts the first unvisited object, clearing
    bits as it passes. Unlike CLOCK, survivors are not moved to the head, which
    lets one-hit wonders leave quickly.
    """

    name = "sieve"

    def __init__(self, capacity: int):
        super().__init__(capacity)
        self._map: dict[Hashable, _Node] = {}
        self._head = None  # newest
        self._tail = None  # oldest
        self._hand = None

    def _evict(self):
        o = self._hand or self._tail
        while o.visited:
            o.visited = False
            o = o.newer or self._tail
        self._hand = o.newer
        if o.newer:
            o.newer.older = o.older
        else:
            self._head = o.older
        if o.older:
            o.older.newer = o.newer
        else:
            self._tail = o.newer
        del self._map[o.key]

    def access(self, key):
        node = self._map.get(key)
        if node is not None:
            node.visited = True
            return True
        if len(self._map) >= self.capacity:
            self._evict()
        node = _Node(key)
        node.older = self._head
        if self._head:
            self._head.newer = node
        self._head = node
        if self._tail is None:
            self._tail = node
        self._map[key] = node
        return False

    def __len__(self):
        return len(self._map)

    def __contains__(self, key):
        return key in self._map


class S3FIFO(CachePolicy):
    """S3-FIFO (Yang et al., SOSP 2023): three static FIFO queues.

    * small (10%): new objects land here; most one-hit wonders die here
    * main (90%): objects re-accessed while in small, or found in the ghost
    * ghost: keys recently evicted from small (no data), size = main capacity
    A 2-bit frequency (0..3) gives main a CLOCK-like second chance.
    """

    name = "s3fifo"

    def __init__(self, capacity: int, small_frac: float = 0.1, move_to_main_threshold: int = 1):
        super().__init__(capacity)
        self.small_cap = max(1, int(capacity * small_frac)) if capacity > 1 else 0
        self.main_cap = capacity - self.small_cap
        self.threshold = move_to_main_threshold
        self._small: OrderedDict[Hashable, None] = OrderedDict()
        self._main: OrderedDict[Hashable, None] = OrderedDict()
        self._ghost: OrderedDict[Hashable, None] = OrderedDict()
        self._freq: dict[Hashable, int] = {}

    def _insert_ghost(self, key):
        self._ghost[key] = None
        if len(self._ghost) > max(1, self.main_cap):
            self._ghost.popitem(last=False)

    def _evict_main(self):
        while self._main:
            key, _ = self._main.popitem(last=False)
            f = self._freq[key]
            if f > 0:
                self._freq[key] = f - 1
                self._main[key] = None  # reinsert at head
            else:
                del self._freq[key]
                return

    def _evict_small(self):
        while self._small:
            key, _ = self._small.popitem(last=False)
            if self._freq[key] >= self.threshold:
                self._freq[key] = 0
                if len(self._main) >= self.main_cap:
                    self._evict_main()
                self._main[key] = None
            else:
                del self._freq[key]
                self._insert_ghost(key)
                return

    def _evict(self):
        if len(self._small) >= self.small_cap and self._small:
            self._evict_small()
        else:
            self._evict_main()

    def access(self, key):
        if key in self._freq:
            self._freq[key] = min(self._freq[key] + 1, 3)
            return True
        while len(self._freq) >= self.capacity:
            self._evict()
        if key in self._ghost or self.small_cap == 0:
            self._ghost.pop(key, None)
            self._main[key] = None
        else:
            self._small[key] = None
        self._freq[key] = 0
        return False

    def __len__(self):
        return len(self._freq)

    def __contains__(self, key):
        return key in self._freq


class LeCaR(CachePolicy):
    """LeCaR (Vietri et al., HotStorage 2018): online regret minimisation.

    Two experts, LRU and LFU, each nominate a victim. The cache samples an
    expert by weight, evicts its victim and records it in that expert's
    history. A later miss on a key in an expert's history is evidence that
    the expert was wrong, so the *other* expert's weight is boosted by
    exp(lr * d^age): a multiplicative-weights (Hedge) update with a discount
    so that old mistakes matter less.
    """

    name = "lecar"

    def __init__(self, capacity: int, learning_rate: float = 0.45, seed: int = 0):
        super().__init__(capacity)
        import math
        import random as _r
        self._exp = math.exp
        self._rng = _r.Random(seed)
        self.lr = learning_rate
        self.discount = 0.005 ** (1.0 / capacity)
        self.w = [0.5, 0.5]  # [LRU, LFU]
        self._recency: OrderedDict[Hashable, None] = OrderedDict()
        self._freq: dict[Hashable, int] = {}
        self._buckets: defaultdict[int, OrderedDict] = defaultdict(OrderedDict)
        self._hist = [OrderedDict(), OrderedDict()]  # key -> (evict_time, freq)
        self._t = 0

    def _bump(self, key, f_new):
        f_old = self._freq.get(key)
        if f_old is not None:
            del self._buckets[f_old][key]
            if not self._buckets[f_old]:
                del self._buckets[f_old]
        self._freq[key] = f_new
        self._buckets[f_new][key] = None

    def _victims(self):
        lru = next(iter(self._recency))
        lfu = next(iter(self._buckets[min(self._buckets)]))
        return lru, lfu

    def _evict(self):
        lru, lfu = self._victims()
        if lru == lfu:
            expert, victim = (0 if self._rng.random() < self.w[0] else 1), lru
        else:
            expert = 0 if self._rng.random() < self.w[0] else 1
            victim = lru if expert == 0 else lfu
        f = self._freq.pop(victim)
        del self._buckets[f][victim]
        if not self._buckets[f]:
            del self._buckets[f]
        del self._recency[victim]
        h = self._hist[expert]
        h[victim] = (self._t, f)
        if len(h) > self.capacity:
            h.popitem(last=False)

    def _learn(self, key) -> int:
        for expert in (0, 1):
            h = self._hist[expert]
            if key in h:
                t_ev, f = h.pop(key)
                reward = self.discount ** (self._t - t_ev)
                other = 1 - expert
                self.w[other] *= self._exp(self.lr * reward)
                s = self.w[0] + self.w[1]
                self.w = [self.w[0] / s, self.w[1] / s]
                return f
        return 0

    def access(self, key):
        self._t += 1
        if key in self._freq:
            self._recency.move_to_end(key)
            self._bump(key, self._freq[key] + 1)
            return True
        prior = self._learn(key)
        if len(self._freq) >= self.capacity:
            self._evict()
        self._recency[key] = None
        self._bump(key, prior + 1)
        return False

    def __len__(self):
        return len(self._freq)

    def __contains__(self, key):
        return key in self._freq


POLICIES: dict[str, type[CachePolicy]] = {
    cls.name: cls for cls in (FIFO, LRU, LFU, Clock, SLRU, ARC, RandomEviction, SIEVE, S3FIFO, LeCaR)
}


def make_policy(name: str, capacity: int, **kwargs) -> CachePolicy:
    try:
        return POLICIES[name](capacity, **kwargs)
    except KeyError:
        raise ValueError(f"unknown policy {name!r}; choose from {sorted(POLICIES)}") from None
