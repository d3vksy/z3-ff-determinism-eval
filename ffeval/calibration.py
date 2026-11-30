"""Calibration probes: a fixed single-thread workload timed on the solver's CPU before each recorded run."""
import csv
import os

from .config import CALIB_SLOW_FACTOR
from .execute import STOP

def _quantiles(vals):
    v = sorted(vals)
    n = len(v)
    return {"n": n, "min_s": round(v[0], 6), "p05_s": round(v[n // 20], 6), "median_s": round(v[n // 2], 6),
            "p95_s": round(v[min(n - 1, (n * 95) // 100)], 6), "max_s": round(v[-1], 6)}


def calibration_stats(path):
    """Summary of the calibration probes (all invocations)."""
    out = {"meaning": "time of a fixed single-thread workload run on the solver's CPU right before each recorded "
                      "solver run (best of three loops). Equal times = the CPU behind the run was equally fast "
                      "every time; larger times = a slower core, a lower clock frequency or a busy machine. "
                      "A probe counts as slow above %g x the 5th percentile" % CALIB_SLOW_FACTOR,
           "probes": 0}
    vals, by_cpu = [], {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    v = float(r["loop_s"])
                except (ValueError, KeyError, TypeError):
                    continue
                vals.append(v)
                by_cpu.setdefault(r.get("cpu_pin", ""), []).append(v)
    if not vals:
        return out
    q = _quantiles(vals)
    out.update(q)
    out["probes"] = q.pop("n")
    out.pop("n", None)
    ref = q["p05_s"]
    out["p95_over_p05"] = round(q["p95_s"] / ref, 3) if ref else None
    out["max_over_min"] = round(q["max_s"] / q["min_s"], 3) if q["min_s"] else None
    out["slow_probes"] = sum(1 for v in vals if v > CALIB_SLOW_FACTOR * ref)
    out["slow_share"] = round(out["slow_probes"] / float(len(vals)), 4)
    out["per_cpu"] = {k: {"n": len(v), "median_s": round(sorted(v)[len(v) // 2], 6),
                          "min_s": round(min(v), 6), "max_s": round(max(v), 6)} for k, v in sorted(by_cpu.items())}
    return out


def calibration_series(runner, n=10):
    """--check: a few probes on every CPU the run will use, so that uneven core speed shows before a long run."""
    res = {}
    for cpu in sorted(set(runner.cpus), key=lambda c: -1 if c is None else c):
        vals = []
        for _ in range(n):
            if STOP.is_set():
                break
            v = runner.calibrate(cpu, record=False)
            if v is not None:
                vals.append(v)
        if vals:
            res["any" if cpu is None else str(cpu)] = {"n": len(vals), "min_s": round(min(vals), 6),
                                                       "median_s": round(sorted(vals)[len(vals) // 2], 6),
                                                       "max_s": round(max(vals), 6)}
    lo = min([d["min_s"] for d in res.values()] or [0])
    hi_med = max([d["median_s"] for d in res.values()] or [0])
    hi = max([d["max_s"] for d in res.values()] or [0])
    return {"per_cpu": res, "slowest_median_over_fastest": round(hi_med / lo, 3) if lo > 0 else None,
            "max_over_min": round(hi / lo, 3) if lo > 0 else None}
