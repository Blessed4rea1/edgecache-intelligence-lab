# EdgeCache Intelligence Lab

[![CI](https://github.com/Blessed4rea1/edgecache-intelligence-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Blessed4rea1/edgecache-intelligence-lab/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![C++17](https://img.shields.io/badge/C%2B%2B17-pybind11-orange) ![Coverage](https://img.shields.io/badge/coverage-%E2%89%A585%25-brightgreen) ![License](https://img.shields.io/badge/license-MIT-green)

A research platform for **cache replacement policies, evaluated on real production traces**.
It implements ten policies, including recent ones from NSDI '24 and SOSP '23, and computes
**exact miss-ratio curves in one pass**, approximating them with **SHARDS sampling** at a fraction
of the cost. A **C++17 core with pybind11 bindings** runs 30+ M requests/s and is verified
bit-for-bit against the Python reference. Every result is reproducible from CI.

![Twitter cache trace: policies vs optimal, and one-pass MRC](results/twitter52.png)

## Headline results (real traces)
**Twitter in-memory cache, cluster 52** (1M requests, 143K keys, from Yang et al., OSDI '20):

| cache size | FIFO | LRU | ARC | LeCaR | SIEVE | **S3-FIFO** | Bélády (optimal) |
|---|---|---|---|---|---|---|---|
| 0.5% | 0.592 | 0.621 | 0.627 | 0.635 | 0.633 | **0.640** | 0.727 |
| 1% | 0.636 | 0.662 | 0.669 | 0.679 | 0.678 | **0.687** | 0.761 |
| 5% | 0.729 | 0.754 | 0.767 | 0.774 | 0.769 | **0.779** | 0.832 |

*(hit ratios)* At a 1% cache, **S3-FIFO cuts misses by 13.8% vs FIFO and 7.2% vs LRU**. This
reproduces the S3-FIFO paper's finding that a few static FIFO queues beat LRU on web-cache
workloads, because most objects are requested only once.

**CloudPhysics VM block I/O** (113K requests, from Waldspurger et al., FAST '15): ARC wins at small
sizes, and S3-FIFO pulls ahead at 5–10% (0.253 vs LRU 0.195 at 10%). The best policy depends on the
workload, which is the point of building a lab.

**One-pass MRCs:** the exact LRU miss-ratio curve for *every* cache size on 1M requests takes
**0.27 s**. SHARDS with a **1% sample** reproduces it with a **mean absolute error of 0.002**.

Full tables: [`results/REPORT.md`](results/REPORT.md) · raw data: [`results/results.json`](results/results.json)

## What's inside
| Area | Implementation |
|---|---|
| Classic policies | FIFO, LRU, LFU (O(1) buckets), CLOCK, Segmented LRU, ARC (Megiddo & Modha, FAST '03), Random |
| Modern policies | **SIEVE** (Zhang et al., NSDI '24): lazy promotion and quick demotion with a sweeping hand · **S3-FIFO** (Yang et al., SOSP '23): small, main and ghost FIFOs with 2-bit frequency · **LeCaR** (Vietri et al., HotStorage '18): Hedge-style online learning over LRU and LFU experts |
| Optimal bound | Bélády's MIN (offline, O(N log N) with a lazy heap) |
| Miss-ratio curves | **Mattson stack distances** with a Fenwick tree, O(N log N), exact for every size at once · **SHARDS** fixed-rate spatial sampling with the SHARDS_adj bias correction (Waldspurger et al., FAST '15) |
| Native core | C++17 + pybind11: LRU, FIFO, SIEVE, stack distances and the SHARDS hash. Index-based linked lists (no per-node allocation), releases the GIL; automatic pure-Python fallback |
| Real traces | Readers for libCacheSim `oracleGeneral` binary, libCacheSim CSV, CloudPhysics, MSR Cambridge and plain-text formats. Downloader pinned to a commit with **SHA-256 verification** |
| Intelligence | Successive-halving SLRU auto-tuner; k-NN policy advisor trained on trace fingerprints |
| Synthetic workloads | Zipf, uniform, cyclic loop, scan pollution, popularity phase shifts |

## Performance (1M Zipf requests, single core)
| | Python reference | C++ core | speed-up |
|---|---|---|---|
| LRU replay | 0.19 s | 0.031 s (**32 M req/s**) | 6× |
| SIEVE replay | 0.27 s | 0.027 s (**37 M req/s**) | 10× |
| Stack distances (300K) | 0.80 s | 0.034 s | 23× |

The Python LRU already runs on CPython's C-implemented `OrderedDict`, so these gains are against a fast baseline.

## Engineering
- **62 tests, ≥85% coverage gate** (currently ~93%). They cover policy invariants, Bélády as an upper
  bound for every policy, exact MRC = simulation at every size, SHARDS converging to exact, native ≡ Python
  on all workloads and capacities, trace-format parsing, and checksum failure handling.
- **CI matrix:** Python 3.10/3.12 × {native core, pure-Python fallback}.
- **C++ quality gate:** ASan + UBSan build, `-Wall -Wextra -Werror` on both the benchmark and the extension.
- **Reproducibility gate:** CI downloads the real traces, reruns the full study and **fails if the
  headline result regresses** (S3-FIFO > LRU > FIFO on Twitter; SHARDS 1% MAE < 0.01). Results are uploaded as an artifact.

## Quick start
```bash
pip install -e .[dev,plots]            # builds the C++ core (falls back to pure Python if no compiler)
python -m edgecache traces download    # fetch real traces (SHA-256 verified)
python -m edgecache experiment         # full study → results/REPORT.md + plots
python -m edgecache mrc --trace twitter52 --shards 0.01
python -m edgecache matrix --capacity 128            # all policies × synthetic workloads
python -m edgecache bench --workload scan_mixed      # one workload vs the optimal bound
pytest -q
```

## Roadmap
- [ ] Object-size-aware policies and byte miss ratio (the traces carry sizes)
- [ ] Learned eviction with a gradient-boosted reuse-distance model (LRB-style)
- [ ] Concurrent (multi-threaded) SIEVE vs LRU scalability benchmark
- [ ] More traces: MSR Cambridge, Meta CacheLib, Wikimedia CDN

## License
MIT © Abdiqafar Mohamoud · Trace data © its authors, distributed via [libCacheSim](https://github.com/1a1a11a/libCacheSim) (Apache-2.0) and not redistributed here.
