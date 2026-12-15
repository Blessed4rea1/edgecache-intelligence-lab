import pytest

from edgecache import (POLICIES, PolicyAdvisor, belady_hit_ratio, compare,
                       generate, make_policy, run, tune_slru)


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_capacity_never_exceeded(name):
    p = make_policy(name, 16)
    for k in generate("zipf", 3000, 200, seed=1):
        p.access(k)
        assert len(p) <= 16


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_repeat_access_hits(name):
    p = make_policy(name, 4)
    assert p.access("a") is False
    assert p.access("a") is True


def test_lru_eviction_order():
    p = make_policy("lru", 2)
    for k in "abac":  # b is least recently used when c arrives
        p.access(k)
    assert "a" in p and "c" in p and "b" not in p


def test_lfu_keeps_frequent():
    p = make_policy("lfu", 2)
    for k in "aaab":
        p.access(k)
    p.access("c")
    assert "a" in p and "b" not in p


def test_recency_policies_thrash_on_loop_but_random_survives():
    trace = generate("loop", 5000, 100)
    for name in ("lru", "fifo", "arc"):
        assert run(name, trace, 50).hit_ratio == 0.0
    assert run("random", trace, 50).hit_ratio > 0.1


@pytest.mark.parametrize("wl", ["zipf", "scan_mixed", "loop", "uniform"])
def test_belady_is_upper_bound(wl):
    trace = generate(wl, 3000, 300, seed=2)
    opt = belady_hit_ratio(trace, 32)
    for r in compare(trace, 32):
        assert r.hit_ratio <= opt + 1e-12


def test_arc_beats_lru_on_scan_pollution():
    trace = generate("scan_mixed", 20000, 1000, seed=3)
    assert run("arc", trace, 64).hit_ratio > run("lru", trace, 64).hit_ratio


def test_tuner_finds_config_at_least_as_good_as_default():
    trace = generate("scan_mixed", 8000, 1000, seed=4)
    frac, hr = tune_slru(trace, 64)
    assert 0.0 <= frac < 1.0
    assert hr >= run("slru", trace, 64, protected_frac=0.8).hit_ratio - 0.01


def test_advisor_returns_known_policy():
    adv = PolicyAdvisor().fit(samples=10, n=1500)
    assert adv.predict(generate("zipf", 1500, 500), 64) in POLICIES


def test_unknown_names_raise():
    with pytest.raises(ValueError):
        make_policy("nope", 4)
    with pytest.raises(ValueError):
        generate("nope", 10, 10)
