"""Command-line interface.

    python -m edgecache bench --workload zipf --capacity 128
    python -m edgecache tune  --workload scan_mixed --capacity 128
    python -m edgecache advise --workload loop --capacity 64
    python -m edgecache matrix --capacity 128 --json results.json
    python -m edgecache mrc --workload zipf --shards 0.01      # one-pass miss-ratio curve
    python -m edgecache traces list | download twitter52       # real production traces
    python -m edgecache experiment --out results               # full real-trace study + plots
"""
from __future__ import annotations

import argparse
import json
import sys

from .bench import belady_hit_ratio, compare, format_table
from .intelligence import PolicyAdvisor, tune_slru
from .workloads import WORKLOADS, generate


def _trace(a):
    return generate(a.workload, a.requests, a.keyspace, seed=a.seed)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="edgecache", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("bench", "tune", "advise", "matrix"):
        s = sub.add_parser(name)
        s.add_argument("--workload", choices=sorted(WORKLOADS), default="zipf")
        s.add_argument("--capacity", type=int, default=128)
        s.add_argument("--requests", type=int, default=20000)
        s.add_argument("--keyspace", type=int, default=1000)
        s.add_argument("--seed", type=int, default=0)
        s.add_argument("--json", help="write results to this JSON file")
    m = sub.add_parser("mrc", help="one-pass LRU miss-ratio curve (exact and SHARDS)")
    m.add_argument("--workload", choices=sorted(WORKLOADS), default="zipf")
    m.add_argument("--trace", help="registered real trace name (overrides --workload)")
    m.add_argument("--requests", type=int, default=200000)
    m.add_argument("--keyspace", type=int, default=20000)
    m.add_argument("--seed", type=int, default=0)
    m.add_argument("--shards", type=float, help="also estimate with SHARDS at this sampling rate")
    m.add_argument("--points", type=int, default=10)
    t = sub.add_parser("traces", help="list or download real traces")
    t.add_argument("action", choices=["list", "download"])
    t.add_argument("names", nargs="*")
    e = sub.add_parser("experiment", help="policies x sizes on real traces + MRC + plots")
    e.add_argument("--traces", nargs="+", default=None)
    e.add_argument("--out", default="results")
    e.add_argument("--limit", type=int)
    e.add_argument("--no-plots", action="store_true")
    a = p.parse_args(argv)

    if a.cmd == "traces":
        from . import traces as tr
        if a.action == "list":
            for spec in tr.REGISTRY.values():
                print(f"{spec.name:<14} {spec.fmt:<15} {spec.description}")
        else:
            for name in a.names or list(tr.REGISTRY):
                print(f"{name}: {tr.download(name)} (sha256 verified)")
        return 0
    if a.cmd == "experiment":
        from . import experiments
        from . import traces as tr
        experiments.run_all(tuple(a.traces or tr.REGISTRY), a.out, a.limit, not a.no_plots)
        print(open(f"{a.out}/REPORT.md").read())
        return 0
    if a.cmd == "mrc":
        from .mrc import lru_mrc, mean_absolute_error, shards
        if a.trace:
            from . import traces as tr
            trace = tr.load_registered(a.trace)
        else:
            trace = generate(a.workload, a.requests, a.keyspace, seed=a.seed)
        uniq = len(set(trace))
        caps = sorted({max(1, uniq * i // a.points) for i in range(1, a.points + 1)})
        exact = lru_mrc(trace)
        approx = shards(trace, a.shards) if a.shards else None
        print(f"{'capacity':>10} {'exact':>8}" + (f" {'shards':>8}" if approx else ""))
        for c in caps:
            line = f"{c:>10} {exact.miss_ratio(c):>8.4f}"
            if approx:
                line += f" {approx.miss_ratio(c):>8.4f}"
            print(line)
        if approx:
            print(f"SHARDS({a.shards:g}) mean abs. error: {mean_absolute_error(exact, approx, caps):.4f}")
        return 0

    out = {}
    if a.cmd == "bench":
        trace = _trace(a)
        results = compare(trace, a.capacity)
        opt = belady_hit_ratio(trace, a.capacity)
        print(format_table(results, opt))
        out = {"results": [r.as_dict() for r in results], "belady": opt}
    elif a.cmd == "tune":
        frac, hr = tune_slru(_trace(a), a.capacity, seed=a.seed)
        print(f"best SLRU protected_frac={frac:.3f} hit_ratio={hr:.4f}")
        out = {"protected_frac": frac, "hit_ratio": hr}
    elif a.cmd == "advise":
        trace = _trace(a)
        pred = PolicyAdvisor().fit(seed=a.seed).predict(trace, a.capacity)
        actual = compare(trace, a.capacity)[0].policy
        print(f"advisor recommends: {pred}   (exhaustive best: {actual})")
        out = {"predicted": pred, "actual": actual}
    else:  # matrix
        rows = []
        for wl in sorted(WORKLOADS):
            trace = generate(wl, a.requests, a.keyspace, seed=a.seed)
            res = compare(trace, a.capacity)
            rows.append({"workload": wl, "best": res[0].policy,
                         "hit_ratios": {r.policy: round(r.hit_ratio, 4) for r in res},
                         "belady": round(belady_hit_ratio(trace, a.capacity), 4)})
            print(f"{wl:<12} best={res[0].policy:<6} "
                  + " ".join(f"{r.policy}={r.hit_ratio:.3f}" for r in res))
        out = {"matrix": rows}
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(out, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
