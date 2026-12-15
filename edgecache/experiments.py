"""Reproducible experiments on real traces: policy x cache-size grids, miss-ratio
curves, SHARDS accuracy, and a Markdown report with plots."""
from __future__ import annotations

import json
import os
import platform
import time

from . import native, traces
from .bench import belady_hit_ratio, run
from .mrc import lru_mrc, mean_absolute_error, shards

DEFAULT_POLICIES = ("fifo", "lru", "clock", "arc", "lecar", "sieve", "s3fifo")
SIZE_FRACTIONS = (0.001, 0.005, 0.01, 0.05, 0.1)


def evaluate_trace(name: str, trace: list, policies=DEFAULT_POLICIES,
                   fractions=SIZE_FRACTIONS, shards_rates=(0.1, 0.01)) -> dict:
    uniq = len(set(trace))
    caps = sorted({max(10, int(uniq * f)) for f in fractions})
    grid = []
    for c in caps:
        row = {"capacity": c, "fraction": round(c / uniq, 4), "belady": belady_hit_ratio(trace, c)}
        for p in policies:
            row[p] = run(p, trace, c).hit_ratio
        grid.append(row)

    t0 = time.perf_counter()
    exact = lru_mrc(trace)
    exact_s = time.perf_counter() - t0
    curve_caps = sorted({max(1, int(uniq * f / 100)) for f in range(1, 101)})
    approx = {}
    for r in shards_rates:
        t0 = time.perf_counter()
        m = shards(trace, r)
        approx[str(r)] = {"mae": mean_absolute_error(exact, m, curve_caps),
                          "seconds": time.perf_counter() - t0,
                          "curve": m.curve(curve_caps)}
    return {"trace": name, "requests": len(trace), "unique": uniq, "grid": grid,
            "lru_mrc": {"seconds": exact_s, "curve": exact.curve(curve_caps)},
            "shards": approx}


def _miss_reduction(row: dict, policy: str, baseline: str = "fifo") -> float:
    mb, mp = 1 - row[baseline], 1 - row[policy]
    return (mb - mp) / mb if mb else 0.0


def to_markdown(results: list[dict], policies=DEFAULT_POLICIES) -> str:
    out = ["# EdgeCache experiment report", "",
           f"_Python {platform.python_version()} · native core: {'yes' if native.AVAILABLE else 'no'}_", ""]
    for r in results:
        out += [f"## {r['trace']}: {r['requests']:,} requests, {r['unique']:,} unique keys", "",
                "Hit ratio by cache size (as a fraction of unique keys). **Bold** = best online policy.", "",
                "| size | " + " | ".join(policies) + " | Bélády (optimal) |",
                "|---" * (len(policies) + 2) + "|"]
        for row in r["grid"]:
            best = max(policies, key=lambda p: row[p])
            cells = [f"**{row[p]:.4f}**" if p == best else f"{row[p]:.4f}" for p in policies]
            out.append(f"| {row['fraction']:.1%} ({row['capacity']:,}) | " + " | ".join(cells)
                       + f" | {row['belady']:.4f} |")
        mid = r["grid"][len(r["grid"]) // 2]
        best = max(policies, key=lambda p: mid[p])
        out += ["", f"At {mid['fraction']:.1%} cache size, **{best}** cuts misses by "
                f"{_miss_reduction(mid, best):.1%} vs FIFO and {_miss_reduction(mid, best, 'lru'):.1%} vs LRU; "
                f"the gap to optimal is {mid['belady'] - mid[best]:.4f}.", ""]
        out += ["**Miss-ratio curve (MRC):** exact LRU MRC over all sizes in "
                f"{r['lru_mrc']['seconds']:.2f}s (one pass, Mattson stack distances). SHARDS approximation:", "",
                "| sampling rate | mean abs. error | time |", "|---|---|---|"]
        for rate, a in r["shards"].items():
            out.append(f"| {float(rate):.0%} | {a['mae']:.4f} | {a['seconds']:.2f}s |")
        out.append("")
    return "\n".join(out) + "\n"


def plot(results: list[dict], out_dir: str, policies=DEFAULT_POLICIES) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    for r in results:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.5))
        xs = [row["fraction"] * 100 for row in r["grid"]]
        for p in policies:
            ax1.plot(xs, [1 - row[p] for row in r["grid"]], marker="o", label=p)
        ax1.plot(xs, [1 - row["belady"] for row in r["grid"]], "k--", label="Bélády (optimal)")
        ax1.set(xscale="log", xlabel="cache size (% of unique keys)", ylabel="miss ratio",
                title=f"{r['trace']}: policies vs optimal")
        ax1.grid(alpha=0.3)
        ax1.legend(fontsize=8, ncol=2)
        cx, cy = zip(*r["lru_mrc"]["curve"], strict=True)
        ax2.plot([c / r["unique"] * 100 for c in cx], cy, lw=2, label="exact LRU MRC")
        for rate, a in r["shards"].items():
            sx, sy = zip(*a["curve"], strict=True)
            ax2.plot([c / r["unique"] * 100 for c in sx], sy, "--",
                     label=f"SHARDS {float(rate):.0%} (MAE {a['mae']:.3f})")
        ax2.set(xlabel="cache size (% of unique keys)", ylabel="LRU miss ratio",
                title=f"{r['trace']}: one-pass MRC")
        ax2.grid(alpha=0.3)
        ax2.legend(fontsize=8)
        fig.tight_layout()
        path = os.path.join(out_dir, f"{r['trace']}.png")
        fig.savefig(path, dpi=130)
        plt.close(fig)
        paths.append(path)
    return paths


def run_all(names=tuple(traces.REGISTRY), out_dir="results", limit: int | None = None,
            make_plots: bool = True) -> list[dict]:
    os.makedirs(out_dir, exist_ok=True)
    results = [evaluate_trace(n, traces.load_registered(n, limit)) for n in names]
    with open(os.path.join(out_dir, "results.json"), "w") as fh:
        json.dump(results, fh, indent=1)
    with open(os.path.join(out_dir, "REPORT.md"), "w") as fh:
        fh.write(to_markdown(results))
    if make_plots:
        plot(results, out_dir)
    return results
