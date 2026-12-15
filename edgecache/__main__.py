"""Command-line interface.

    python -m edgecache bench --workload zipf --capacity 128
    python -m edgecache tune  --workload scan_mixed --capacity 128
    python -m edgecache advise --workload loop --capacity 64
    python -m edgecache matrix --capacity 128 --json results.json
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
    a = p.parse_args(argv)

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
