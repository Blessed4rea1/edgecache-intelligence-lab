"""Tests for v0.2: modern policies, one-pass MRCs, SHARDS, native parity, trace readers."""
import os
import struct

import pytest

from edgecache import generate, native, run, traces
from edgecache.experiments import evaluate_trace, to_markdown
from edgecache.mrc import INF, lru_mrc, mean_absolute_error, shards, splitmix64, stack_distances
from edgecache.policies import S3FIFO, SIEVE, LeCaR


# ------------------------------------------------------------- policies
def test_sieve_keeps_visited_and_evicts_oldest_unvisited():
    p = SIEVE(3)
    for k in "abc":
        p.access(k)
    p.access("a")            # a visited
    p.access("d")            # hand starts at oldest (a): visited -> cleared, skip; evict b
    assert "a" in p and "b" not in p and {"c", "d"} <= {k for k in "abcd" if k in p}


def test_sieve_does_not_promote_on_hit():
    """Unlike LRU/CLOCK, a hit never moves the object; it only sets a bit."""
    p = SIEVE(2)
    p.access(1); p.access(2); p.access(1)  # noqa: E702
    p.access(3)  # 1 visited -> survives, 2 evicted
    assert 1 in p and 2 not in p and 3 in p


def test_s3fifo_filters_one_hit_wonders():
    """A burst of unique keys must not flush the established working set."""
    p = S3FIFO(100)
    hot = list(range(50))
    for _ in range(3):
        for k in hot:
            p.access(k)
    for k in range(10_000, 10_500):  # scan of one-hit wonders
        p.access(k)
    assert sum(k in p for k in hot) >= 45


def test_s3fifo_ghost_hit_goes_to_main():
    p = S3FIFO(10)
    p.access("x")
    for k in range(10):  # cache fills; the first eviction moves x from small to ghost
        p.access(k)
    assert "x" not in p and "x" in p._ghost
    p.access("x")
    assert "x" in p._main


def test_lecar_learns_lfu_on_frequency_friendly_workload():
    trace = generate("scan_mixed", 30000, 2000, seed=5)
    p = LeCaR(64, seed=1)
    for k in trace:
        p.access(k)
    assert p.w[1] > p.w[0], p.w  # LFU expert gained weight: scans punish recency
    assert abs(sum(p.w) - 1) < 1e-9


def test_modern_policies_beat_lru_on_skewed_workload():
    trace = generate("zipf", 40000, 5000, seed=7)
    lru = run("lru", trace, 200).hit_ratio
    for name in ("sieve", "s3fifo", "lecar"):
        assert run(name, trace, 200).hit_ratio > lru, name


# ------------------------------------------------------------------ MRC
def test_stack_distances_small_example():
    assert stack_distances(list("abcab")) == [INF, INF, INF, 3, 3]
    assert stack_distances(list("aab")) == [INF, 1, INF]


@pytest.mark.parametrize("wl", ["zipf", "scan_mixed", "phase_shift", "loop"])
def test_exact_mrc_equals_lru_simulation_at_every_size(wl):
    trace = generate(wl, 8000, 600, seed=3)
    m = lru_mrc(trace)
    for c in (1, 5, 32, 100, 333, 600, 1000):
        assert m.miss_ratio(c) == pytest.approx(1 - run("lru", trace, c).hit_ratio, abs=1e-12)


def test_shards_is_accurate_and_converges_to_exact():
    trace = generate("zipf", 150_000, 30_000, seed=11)
    exact = lru_mrc(trace)
    caps = list(range(300, 30_001, 300))
    err10 = mean_absolute_error(exact, shards(trace, 0.1), caps)
    assert err10 < 0.01
    assert mean_absolute_error(exact, shards(trace, 1.0), caps) < 1e-9  # full sample = exact


def test_shards_rejects_bad_rate():
    with pytest.raises(ValueError):
        shards([1, 2, 3], 0)


def test_splitmix64_known_vector():
    # first output of splitmix64 seeded with 0 (reference value from Vigna's implementation)
    assert splitmix64(0) == 0xE220A8397B1DCDAF


# --------------------------------------------------------------- native
@pytest.mark.skipif(not native.AVAILABLE, reason="native extension not built")
@pytest.mark.parametrize("policy", native.NATIVE_POLICIES)
@pytest.mark.parametrize("wl", ["zipf", "scan_mixed", "phase_shift", "loop"])
def test_native_matches_python_exactly(policy, wl):
    trace = generate(wl, 20000, 1500, seed=9)
    for cap in (1, 7, 128, 1499):
        assert native.simulate(policy, trace, cap) == run(policy, trace, cap).hits


@pytest.mark.skipif(not native.AVAILABLE, reason="native extension not built")
def test_native_stack_distances_and_shards_hash():
    from edgecache import _native
    trace = generate("zipf", 20000, 3000, seed=4)
    assert native.stack_distances(trace) == stack_distances(trace)
    assert all(_native.splitmix64(x) == splitmix64(x) for x in (0, 1, 2**63, 2**64 - 1))


def test_python_fallback_for_non_native_policy():
    trace = generate("zipf", 3000, 300)
    assert native.simulate("arc", trace, 50) == run("arc", trace, 50).hits


# --------------------------------------------------------------- traces
def test_trace_readers(tmp_path):
    og = tmp_path / "t.oracleGeneral.bin"
    og.write_bytes(b"".join(struct.pack("<IQIq", i, k, 512, -1) for i, k in enumerate([7, 8, 7, 2**64 - 1])))
    assert traces.load(str(og), "oracle_general") == [7, 8, 7, 2**64 - 1]

    lcs = tmp_path / "t.csv"
    lcs.write_text("# time, object, size, next_access_vtime\n0, 13053225291711363978, 737, 13\n1, 42, 10, -1\n")
    assert traces.load(str(lcs), "lcs_csv") == [13053225291711363978, 42]

    cp = tmp_path / "cp.csv"
    cp.write_text("version,time,op,size,lbn\n1,5,2a,512,42932745\n1,6,2a,512,42932746\n")
    assert traces.load(str(cp), "cloudphysics_csv") == [42932745, 42932746]

    msr = tmp_path / "msr.csv"
    msr.write_text("128166372003061629,hm,0,Read,8192,4096,1\n128166372003061630,hm,0,Write,12288,4096,1\n")
    assert traces.load(str(msr), "msr_csv") == [2, 3]

    plain = tmp_path / "p.txt"
    plain.write_text("1\nfoo\n\n3\n")
    assert traces.load(str(plain), "plain", limit=2) == [1, "foo"]
    with pytest.raises(ValueError):
        traces.load(str(plain), "nope")


def test_download_verifies_checksum(tmp_path, monkeypatch):
    src = tmp_path / "src.bin"
    src.write_bytes(b"hello")
    monkeypatch.setenv("EDGECACHE_DATA", str(tmp_path / "cache"))
    good = traces.TraceSpec("t", src.as_uri(), traces._sha256(str(src)), "plain", "")
    bad = traces.TraceSpec("t2", src.as_uri(), "0" * 64, "plain", "")
    monkeypatch.setitem(traces.REGISTRY, "t", good)
    monkeypatch.setitem(traces.REGISTRY, "t2", bad)
    path = traces.download("t")
    assert open(path, "rb").read() == b"hello"
    assert traces.download("t") == path  # cached, no re-download
    with pytest.raises(OSError, match="checksum mismatch"):
        traces.download("t2")
    assert not any(f.endswith(".part") for f in os.listdir(tmp_path / "cache"))


# ---------------------------------------------------------- experiments
def test_experiment_pipeline_end_to_end():
    trace = generate("zipf", 20000, 4000, seed=2)
    r = evaluate_trace("synthetic", trace, policies=("fifo", "lru", "s3fifo"),
                       fractions=(0.01, 0.1), shards_rates=(0.1,))
    assert r["unique"] == len(set(trace)) and len(r["grid"]) == 2
    for row in r["grid"]:
        assert row["belady"] >= max(row["fifo"], row["lru"], row["s3fifo"])
    md = to_markdown([r], policies=("fifo", "lru", "s3fifo"))
    assert "Bélády" in md and "SHARDS" in md
