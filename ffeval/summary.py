"""Per-configuration counts, PAR-2, agreement between solvers and timing quality, computed from the CSV rows."""
import csv
import json
import os
import statistics

from .calibration import calibration_stats
from .config import CERT_CSV, CONFIGS, INFO_JSON, LOW_CPU_MIN_WALL_S, LOW_CPU_RETRY_BUDGET, LOW_CPU_RETRY_PER_RUN, LOW_CPU_SHARE, MAIN_CONFIGS, RESULTS_CSV
from .util import _count, now_iso

def summarize(runner):
    rows = runner.rows
    T = runner.a.timeout
    by_cfg = {}
    for cfg in CONFIGS:
        qids = sorted({q for (q, c, r) in rows if c == cfg})
        if not qids:
            continue
        cnt = {}
        par2 = []
        sat_m = sat_s = 0
        inconsistent = []
        for qid in qids:
            reps = sorted(r for (q, c, r) in rows if q == qid and c == cfg)
            sts = [rows[(qid, cfg, r)]["status"] for r in reps]
            if len(set(sts)) > 1:
                inconsistent.append({"query_id": qid, "statuses": sts})
            st = sts[0]
            cnt[st] = cnt.get(st, 0) + 1
            if st == "sat":
                if runner.meta.get(qid, {}).get("free_output"):
                    sat_s += 1
                else:
                    sat_m += 1
            scores = [float(rows[(qid, cfg, r)]["wall_s"]) if rows[(qid, cfg, r)]["status"] in ("sat", "unsat")
                      else 2.0 * T for r in reps]
            par2.append(statistics.median(scores))
        solved = cnt.get("sat", 0) + cnt.get("unsat", 0)
        by_cfg[cfg] = {"queries_run": len(qids), "status_counts_run1": cnt, "sat_meaningful": sat_m,
                       "sat_structural_free_output": sat_s, "solved": solved, "solved_without_structural_sat": solved - sat_s,
                       "par2_s": round(statistics.mean(par2), 3) if par2 else None,
                       "inconsistent_across_runs": inconsistent,
                       "model_checks": _count(r["model_check"].split(":")[0] for (q, c, _), r in rows.items()
                                              if c == cfg and r["status"] == "sat")}
    # agreement between configurations (run 1)
    disagreements, only_unsat = [], {}
    for q in runner.table:
        qid = q["query_id"]
        ans = {c: runner.status(qid, c, 1) for c in CONFIGS}
        sat = sorted(c for c, s in ans.items() if s == "sat")
        uns = sorted(c for c, s in ans.items() if s == "unsat")
        if sat and uns:
            disagreements.append({"query_id": qid, "sat": sat, "unsat": uns})
        main_uns = [c for c in uns if c in MAIN_CONFIGS]
        solvers = {CONFIGS[c][0] for c in main_uns}
        if main_uns and len(solvers) == 1:
            only_unsat.setdefault(solvers.pop(), []).append({"query_id": qid, "configs": main_uns,
                                                             "circuit": q["circuit"]})
    cert_q = {}
    if os.path.exists(runner.cert_path) and os.path.getsize(runner.cert_path) > 0:
        with open(runner.cert_path, newline="") as f:
            for r in csv.DictReader(f):
                d = cert_q.setdefault(r["query_id"], {"role": r["role"], "n_outputs": int(r["n_outputs"] or 0),
                                                      "valid": 0, "results": {}})
                key = r["result"] + ("/" + r["check"] if r["check"] else "")
                d["results"][key] = d["results"].get(key, 0) + 1
                if r["check"] == "valid":
                    d["valid"] += 1
        for qid, d in cert_q.items():
            if "size_exceeded" in d["results"]:
                d["verdict"] = "size_exceeded"
            elif d["valid"] == d["n_outputs"] and d["n_outputs"] > 0:
                d["verdict"] = "certified"
            elif d["valid"] > 0:
                d["verdict"] = "partly_certified"
            else:
                d["verdict"] = "not_certified"
            if d["role"] == "control_sat" and d["verdict"] == "certified":
                runner.anomaly("certificate_on_sat_query", "%s: every output certified although a solver said sat" % qid)
    summary = {"computed_at_utc": now_iso(), "per_config": by_cfg, "sat_unsat_disagreements": disagreements,
               "unsat_by_one_solver_only": only_unsat,
               "ffcert_per_query": cert_q,
               "ffcert_verdict_counts": {"unsat": _count(d["verdict"] for d in cert_q.values() if d["role"] == "unsat"),
                                         "control_sat": _count(d["verdict"] for d in cert_q.values()
                                                               if d["role"] == "control_sat")}}
    shares, n_low, n_low_timeout = [], 0, 0
    for r in rows.values():
        try:
            w, c = float(r["wall_s"]), float(r["cpu_s"])
        except ValueError:
            continue
        if w < LOW_CPU_MIN_WALL_S or c != c:
            continue
        shares.append(c / w)
        if c / w < LOW_CPU_SHARE:
            n_low += 1
            n_low_timeout += (r["status"] == "timeout")
    shares.sort()
    kinds = _count(a.get("kind") for a in runner.info.get("anomalies", []))
    summary["timing_quality"] = {
        "meaning": "cpu_s / wall_s of the recorded runs that lasted %g s or longer; a solver that keeps its CPU "
                   "stays close to 1" % LOW_CPU_MIN_WALL_S,
        "runs_considered": len(shares),
        "cpu_share_min": round(shares[0], 4) if shares else None,
        "cpu_share_p05": round(shares[len(shares) // 20], 4) if shares else None,
        "cpu_share_median": round(shares[len(shares) // 2], 4) if shares else None,
        "threshold": LOW_CPU_SHARE,
        "recorded_runs_below_threshold": n_low,
        "recorded_timeouts_below_threshold": n_low_timeout,
        "repeated_runs_all_invocations": kinds.get("timeout_low_cpu_retried", 0),
        "clock_jumps_all_invocations": kinds.get("clock_jump", 0),
        "retry_rule": "a run stopped by the wall-clock limit with cpu_s < %g x wall_s is repeated, at most %d times "
                      "per run and %d times per invocation; discarded attempts are listed under anomalies"
                      % (LOW_CPU_SHARE, LOW_CPU_RETRY_PER_RUN, LOW_CPU_RETRY_BUDGET)}
    summary["calibration"] = calibration_stats(runner.calib_path)
    runner.info["summary"] = summary
    return summary


def print_status(out):
    p = os.path.join(out, RESULTS_CSV)
    if not os.path.exists(p):
        print("no results yet (%s does not exist)" % p)
        return
    cnt, last = {}, ""
    with open(p, newline="") as f:
        for r in csv.DictReader(f):
            d = cnt.setdefault((r["config"], r["rep"]), {})
            d[r["status"]] = d.get(r["status"], 0) + 1
            last = r["started_at"]
    print("results: %s (last run started %s)" % (p, last))
    for (cfg, rep), d in sorted(cnt.items()):
        print("  %-22s run %s: %4d rows  %s" % (cfg, rep, sum(d.values()), dict(sorted(d.items()))))
    c = os.path.join(out, CERT_CSV)
    if os.path.exists(c):
        d = {}
        with open(c, newline="") as f:
            for r in csv.DictReader(f):
                k = r["result"] + ("/" + r["check"] if r["check"] else "")
                d[k] = d.get(k, 0) + 1
        print("ff-certify rows:", dict(sorted(d.items())))
    j = os.path.join(out, INFO_JSON)
    if os.path.exists(j):
        try:
            with open(j) as f:
                info = json.load(f)
            ev = info.get("events", [])[-3:]
            for e in ev:
                print("  event:", e.get("time_utc"), e.get("event"), e.get("detail", ""))
            print("  anomalies:", len(info.get("anomalies", [])))
        except ValueError:
            pass
