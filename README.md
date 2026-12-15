# EdgeCache Intelligence Lab

[![CI](https://github.com/Blessed4rea1/edgecache-intelligence-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Blessed4rea1/edgecache-intelligence-lab/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![C++17](https://img.shields.io/badge/C%2B%2B-17-orange) ![License](https://img.shields.io/badge/license-MIT-green)

An automated research platform for **cache replacement strategies**. It generates realistic
workloads, replays them through seven policies, measures each against the theoretical optimum
(Bélády's MIN), **auto-tunes** policy parameters, and trains a **policy advisor** that
predicts the best strategy for an unseen trace from its statistical fingerprint.

## Why it matters
Caches sit everywhere: CPU L1–L3, OS page caches, CDNs, Redis, database buffer pools.
No single policy wins on every workload. This lab measures which policy wins on which workload and why.

## Features
| Area | What's implemented |
|---|---|
| Policies | FIFO, LRU, LFU (O(1) buckets), CLOCK, Segmented LRU, **ARC** (adaptive), Random |
| Workloads | Uniform, Zipf (CDN/web), cyclic loop, hot-set + scan pollution (DB), phase-shifting popularity |
| Benchmarking | Hit ratio, throughput (ops/s), **Bélády optimal upper bound** |
| Intelligence | Successive-halving tuner for SLRU (Hyperband-style); k-NN advisor trained on synthetic traces |
| Native | C++17 O(1) LRU + Zipf benchmark (~30–40 M ops/s), cross-checkable with Python |
| Engineering | 25 pytest tests, GitHub Actions CI (Python 3.10–3.12 + CMake build) |

## Architecture
```
workloads.py ──trace──▶ bench.py ──results──▶ CLI / JSON
     │                     ▲   └─ belady_hit_ratio (optimal bound)
     ▼                     │
intelligence.py ── features() ── PolicyAdvisor (k-NN)
                └─ tune_slru() (successive halving)
policies.py: FIFO · LRU · LFU · CLOCK · SLRU · ARC · Random
cpp/lru_bench.cpp: native O(1) LRU
```

## Quick start
```bash
pip install -e .[dev]
python -m edgecache matrix --capacity 128            # every policy × every workload
python -m edgecache bench  --workload scan_mixed     # one workload vs optimal bound
python -m edgecache tune   --workload scan_mixed     # auto-tune SLRU
python -m edgecache advise --workload zipf           # model-predicted best policy
pytest -q
cmake -S cpp -B build && cmake --build build && ./build/lru_bench
```

## Sample results
`python -m edgecache matrix --requests 10000 --capacity 128` (keyspace 1000):

| Workload | Winner | Notes |
|---|---|---|
| zipf | LFU 0.679 | Frequency beats recency on stable skew; LRU 0.614 |
| scan_mixed | ARC 0.684 | Scan-resistant; LRU drops to 0.500. Optimal is 0.696, so ARC is within 1.2 pts |
| phase_shift | CLOCK / ARC 0.704 | LFU collapses (0.517) because stale counts linger |
| loop | Random | LRU, FIFO and ARC all score **0%**, the classic cyclic-scan pathology |
| uniform | tie ≈ 0.127 | No policy can beat capacity/keyspace |

**Key finding:** ARC came closest to optimal on mixed workloads. On loops, every recency-based
policy scores 0%, and random eviction is the only one that keeps hitting.

## Roadmap
- [ ] Real traces (ARC/MSR Cambridge block I/O, Wikipedia CDN)
- [ ] Learned eviction (LeCaR / gradient-boosted reuse-distance predictor)
- [ ] pybind11 bindings so Python can drive the native policies
- [ ] Plotting dashboard of hit-ratio vs capacity curves

## License
MIT © Anfal Mohamoud
