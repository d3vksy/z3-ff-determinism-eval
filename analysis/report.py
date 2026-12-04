"""Recompute every table and in-text number of the paper from results/*.csv.

Usage: python3 analysis/report.py [results_dir] > analysis/out/report.md
Only the CSV files are read; the summaries inside run_info.json are not used.
"""
import collections
import csv
import os
import statistics
import sys

MAIN = ["z3ff", "z3ff_nouniq", "cvc5ff_gb", "cvc5ff_split", "cvc5ff_split_bitsum"]
CVC5 = MAIN[2:]
ABLATION = ["z3ff_nobit", "z3ff_alloff"]
ANSWERS = ("sat", "unsat")


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


class Run:
    """One results.csv: first-run status and median wall time per (query, config)."""

    def __init__(self, rows):
        self.rows = rows
        self.meta = {}
        self.status = {}
        self.walls = collections.defaultdict(list)
        self.all_status = collections.defaultdict(dict)
        for r in rows:
            key = (r["query_id"], r["config"])
            self.meta[r["query_id"]] = r
            self.all_status[key][int(r["rep"])] = r["status"]
            self.walls[key].append(float(r["wall_s"]))
            if r["rep"] == "1":
                self.status[key] = r["status"]
        self.queries = sorted(self.meta)
        self.timeout = float(rows[0]["timeout_s"])

    def st(self, q, c):
        return self.status.get((q, c))

    def solved(self, q, c):
        return self.st(q, c) in ANSWERS

    def time(self, q, c):
        return statistics.median(self.walls[(q, c)])

    def par2(self, qs, c):
        return statistics.mean(self.time(q, c) if self.solved(q, c) else 2 * self.timeout for q in qs)

    def counts(self, qs, c):
        return collections.Counter(self.st(q, c) for q in qs)

    def name(self, q):
        return self.meta[q]["circuit"].split(";")[0]


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def b1_template(circuit):
    names = {part.split("/", 1)[1].split("@")[0] for part in circuit.split(";") if part.startswith("b1:")}
    return sorted(names)[0]


def main_run(res):
    m = Run(read(os.path.join(res, "main", "results.csv")))
    Q = m.queries
    free = {q for q in Q if m.meta[q]["free_output"] == "1"}
    tier = lambda t: [q for q in Q if t in m.meta[q]["tier"]]
    print("## Integrity (main)\n")
    dup = collections.Counter((r["query_id"], r["config"], r["rep"]) for r in m.rows)
    ratios = [float(r["cpu_s"]) / float(r["wall_s"]) for r in m.rows if r["status"] == "timeout"]
    sat_rows = [r for r in m.rows if r["status"] == "sat"]
    print(table(["item", "value"], [
        ["rows", len(m.rows)], ["duplicate rows", sum(v > 1 for v in dup.values())],
        ["pairs whose status differs between runs", sum(len(set(v.values())) > 1 for v in m.all_status.values())],
        ["sat rows / model check ok", "%d / %d" % (len(sat_rows), sum(r["model_check"] == "ok" for r in sat_rows))],
        ["statuses other than sat, unsat, timeout, memout", sum(r["status"] not in ANSWERS + ("timeout", "memout") for r in m.rows)],
        ["timeout runs / min cpu:wall", "%d / %.4f" % (len(ratios), min(ratios))],
        ["queries (B1, C1, both)", "%d (%d, %d, %d)" % (len(Q), len(tier("B1")), len(tier("C1")),
                                                         sum(m.meta[q]["tier"] == "B1+C1" for q in Q))],
        ["free-output queries (B1, C1)", "%d (%d, %d)" % (len(free), len(free & set(tier("B1"))), len(free & set(tier("C1"))))],
    ]))

    print("## Table 4: results per configuration (first run)\n")
    rows = []
    for label, qs in (("B1", tier("B1")), ("C1", tier("C1")), ("all", Q)):
        for c in MAIN:
            n = m.counts(qs, c)
            rows.append(["%s (%d)" % (label, len(qs)), c, "%d (%d)" % (n["sat"], sum(m.st(q, c) == "sat" for q in qs if q in free)),
                         n["unsat"], n["sat"] + n["unsat"], n["timeout"], n["memout"], "%.1f" % m.par2(qs, c)])
    print(table(["tier", "config", "sat (structural)", "unsat", "solved", "timeout", "memout", "PAR-2 (s)"], rows))

    z = {q for q in Q if m.solved(q, "z3ff")}
    cv = {q for q in Q if any(m.solved(q, c) for c in CVC5)}
    gb = {q for q in Q if m.solved(q, "cvc5ff_gb")}
    sp = {q for q in Q if m.solved(q, "cvc5ff_split")}
    answers = lambda q, cs: {m.st(q, c) for c in cs} & set(ANSWERS)
    print("## Agreement and overlap\n")
    real_sat = lambda c: {q for q in Q if m.st(q, c) == "sat" and q not in free}
    print(table(["item", "value"], [
        ["answered by Z3 and cvc5", len(z & cv)], ["cvc5 union", len(cv)], ["any", len(z | cv)], ["none", len(Q) - len(z | cv)],
        ["Z3 only (unsat, structural sat, other sat)", "%d (%d, %d, %d)" % (
            len(z - cv), sum(m.st(q, "z3ff") == "unsat" for q in z - cv), sum(q in free for q in z - cv),
            sum(m.st(q, "z3ff") == "sat" and q not in free for q in z - cv))],
        ["cvc5 only", len(cv - z)], ["gb only / split only", "%d / %d" % (len(gb - sp), len(sp - gb))],
        ["queries with both sat and unsat among all 7 configs", sum(len(answers(q, MAIN + ABLATION)) > 1 for q in Q)],
        ["z3ff vs z3ff_nouniq: queries with different status", sum(m.st(q, "z3ff") != m.st(q, "z3ff_nouniq") for q in Q)],
        ["split vs split+bitsum: queries with different status", sum(m.st(q, "cvc5ff_split") != m.st(q, "cvc5ff_split_bitsum") for q in Q)],
        ["non-structural sat: z3ff / gb / split", "%d / %d / %d" % tuple(len(real_sat(c)) for c in ("z3ff", "cvc5ff_gb", "cvc5ff_split"))],
        ["non-structural sat: z3ff set equals gb set", real_sat("z3ff") == real_sat("cvc5ff_gb")],
        ["cvc5-only sat queries", sum(any(m.st(q, c) == "sat" for c in CVC5) for q in cv - z)],
    ]))
    print(table(["cvc5-only query", "tier", "solved by", "answer", "z3ff"], [
        [m.name(q), m.meta[q]["tier"], "+".join(c for c in CVC5 if m.solved(q, c)), "/".join(sorted(answers(q, CVC5))), m.st(q, "z3ff")]
        for q in sorted(cv - z, key=m.name)]))

    print("## Solve times (median of three runs)\n")
    rows = []
    for c in MAIN:
        t = [m.time(q, c) for q in Q if m.solved(q, c)]
        rows.append([c, len(t), sum(x <= 1 for x in t), sum(x > 1 for x in t), "%.2f" % max(t), sum(x >= 250 for x in t)])
    print(table(["config", "solved", "<= 1 s", "> 1 s", "max (s)", "in 250-300 s"], rows))
    slow = sorted((m.time(q, "z3ff"), m.meta[q]["tier"], m.name(q)) for q in z if m.time(q, "z3ff") > 1)
    print(table(["z3ff > 1 s", "tier", "query"], [["%.2f" % t, tr, n] for t, tr, n in slow]))
    b1sp = [q for q in tier("B1") if m.solved(q, "cvc5ff_split")]
    print("B1 queries solved by split: %d; time sum split %.1f s, split+bitsum %.1f s\n" % (
        len(b1sp), sum(m.time(q, "cvc5ff_split") for q in b1sp), sum(m.time(q, "cvc5ff_split_bitsum") for q in b1sp)))
    mem = [r for r in m.rows if r["rep"] == "1" and r["status"] == "memout" and r["config"] in MAIN]
    kinds = collections.Counter((r["config"][:4], "signal %s" % r["signal"] if r["signal"] not in ("", "0") else "exit %s" % r["exit_code"]) for r in mem)
    print(table(["memout rows (first run, main configs)", "how the solver ended", "rows"], [[s, k, n] for (s, k), n in sorted(kinds.items())]))

    print("## B1 templates\n")
    tpl = collections.defaultdict(list)
    for q in tier("B1"):
        tpl[b1_template(m.meta[q]["circuit"])].append(q)
    sizes = sorted(((len(v), k) for k, v in tpl.items()), reverse=True)[:4]
    print("templates: %d; largest: %s\n" % (len(tpl), ", ".join("%s %d" % (k, n) for n, k in sizes)))
    print(table(["config", "all instances solved", "no instance solved"], [
        [c, sum(all(m.solved(q, c) for q in v) for v in tpl.values()), sum(not any(m.solved(q, c) for q in v) for v in tpl.values())]
        for c in ("z3ff", "cvc5ff_gb", "cvc5ff_split")]))
    b1 = set(tier("B1"))
    print("B1 Z3-only queries: %d from %d templates; B1 cvc5-only: %d from %d templates\n" % (
        len((z - cv) & b1), len({b1_template(m.meta[q]["circuit"]) for q in (z - cv) & b1}),
        len((cv - z) & b1), len({b1_template(m.meta[q]["circuit"]) for q in (cv - z) & b1})))

    print("## Table 5: confirmation of unsat answers\n")
    cert = read(os.path.join(res, "main", "ffcert.csv"))
    per = {}
    for r in cert:
        d = per.setdefault(r["query_id"], {"role": r["role"], "n": int(r["n_outputs"] or 0), "valid": 0, "res": collections.Counter()})
        d["res"][r["result"]] += 1
        d["valid"] += r["check"] == "valid"

    def verdict(q):
        d = per.get(q)
        if d is None:
            return "no rows"
        if d["res"]["size_exceeded"]:
            return "out of scope"
        if d["n"] and d["valid"] == d["n"]:
            return "all"
        return "some" if d["valid"] else "none"

    uns = [q for q in Q if "unsat" in answers(q, MAIN)]
    group = lambda q: ("both" if "unsat" in answers(q, CVC5) else "Z3 only") if m.st(q, "z3ff") == "unsat" else "cvc5 only"
    tab = collections.Counter((group(q), verdict(q)) for q in uns)
    cols = ["all", "some", "none", "out of scope"]
    here = os.path.dirname(os.path.abspath(__file__))
    proved = {r["query_id"] for r in read(os.path.join(here, "out", "propagation.csv")) if r["proved"] == "1"}
    confirmed = lambda q: verdict(q) == "all" or q in proved
    groups = ("both", "Z3 only", "cvc5 only")
    rows = [[g, sum(tab[(g, v)] for v in cols)] + [tab[(g, v)] for v in cols] +
            [sum(q in proved for q in uns if group(q) == g), sum(confirmed(q) for q in uns if group(q) == g)] for g in groups]
    rows.append(["total", len(uns)] + [sum(tab[(g, v)] for g in groups) for v in cols] +
                [sum(q in proved for q in uns), sum(confirmed(q) for q in uns)])
    print(table(["group", "queries"] + cols + ["proved by propagation", "certified or proved"], rows))
    unsolved = [q for q in Q if not answers(q, MAIN)]
    print(table(["propagation check", "value"], [
        ["circuits proved deterministic", "%d of %d" % (len(proved & set(Q)), len(Q))],
        ["queries with a sat answer that are proved (must be 0)", sum(q in proved for q in Q if "sat" in answers(q, MAIN))],
        ["unsat queries: certified only / proved only / both", "%d / %d / %d" % (
            sum(verdict(q) == "all" and q not in proved for q in uns), sum(verdict(q) != "all" and q in proved for q in uns),
            sum(verdict(q) == "all" and q in proved for q in uns))],
        ["queries without an answer that are proved", "%d of %d" % (sum(q in proved for q in unsolved), len(unsolved))],
    ]))
    print(table(["proved without a solver answer", "tier", "constraints", "z3ff", "gb", "split"], [
        [m.name(q), m.meta[q]["tier"], int(m.meta[q]["n_constraints"]), m.st(q, "z3ff"), m.st(q, "cvc5ff_gb"), m.st(q, "cvc5ff_split")]
        for q in sorted(unsolved, key=m.name) if q in proved]))
    print(table(["unsat, neither certified nor proved", "tier", "group", "certificate"], [
        [m.name(q), m.meta[q]["tier"], group(q), verdict(q)] for q in sorted(uns, key=m.name) if not confirmed(q)]))
    valid = [r for r in cert if r["check"] == "valid"]
    controls = [q for q, d in per.items() if d["role"] != "unsat"]
    print(table(["item", "value"], [
        ["certificate rows", len(cert)], ["valid certificates (unsat queries / sat controls)", "%d (%d / %d)" % (
            len(valid), sum(r["role"] == "unsat" for r in valid), sum(r["role"] != "unsat" for r in valid))],
        ["issued certificates rejected by the checker", sum(r["check"] not in ("", "valid") for r in cert)],
        ["result counts", ", ".join("%s %d" % kv for kv in sorted(collections.Counter(r["result"] for r in cert).items()))],
        ["sat control queries / fully certified", "%d / %d" % (len(controls), sum(verdict(q) == "all" for q in controls))],
    ]))
    notall = [q for q in uns if verdict(q) != "all"]
    why = collections.Counter()
    for q in notall:
        r = per[q]["res"]
        why["out of scope" if r["size_exceeded"] else "budget" if r["budget"] else "no refutation"] += 1
    print("unsat queries not fully certified: %d (%s)\n" % (len(notall), ", ".join("%s %d" % kv for kv in sorted(why.items()))))
    nc = lambda q: int(m.meta[q]["n_constraints"])
    for label, qs in (("fully certified", [q for q in uns if verdict(q) == "all" and q in b1]),
                      ("not fully certified", [q for q in notall if q in b1])):
        v = sorted(nc(q) for q in qs)
        print("B1 %s: %d queries, constraints %d-%d, median %s" % (label, len(v), v[0], v[-1], statistics.median(v)))
    print()
    zonly = sorted((q for q in z - cv if m.st(q, "z3ff") == "unsat"), key=lambda q: (m.meta[q]["tier"], m.name(q)))
    print(table(["Z3-only unsat", "tier", "constraints", "certificate", "propagation", "nobit", "alloff"], [
        [m.name(q), m.meta[q]["tier"], nc(q), verdict(q), "proved" if q in proved else "no", m.st(q, "z3ff_nobit"),
         m.st(q, "z3ff_alloff")] for q in zonly]))

    print("## Ablation\n")
    rows = []
    for c in ABLATION:
        n = m.counts(z, c)
        rows.append([c, len(z), n["sat"], n["unsat"], n["sat"] + n["unsat"], n["timeout"], n["memout"], "%.1f" % m.par2(sorted(z), c)])
    print(table(["config", "queries", "sat", "unsat", "solved", "timeout", "memout", "PAR-2 (s)"], rows))
    for c in ABLATION:
        print(table(["lost by " + c, "tier", "status", "gb", "split", "other ablation"], [
            [m.name(q), m.meta[q]["tier"], m.st(q, c), m.st(q, "cvc5ff_gb"), m.st(q, "cvc5ff_split"),
             m.st(q, ABLATION[1 - ABLATION.index(c)])] for q in sorted(z, key=m.name) if not m.solved(q, c)]))
    print("queries whose answer changed between sat and unsat under ablation: %d\n" % sum(
        m.solved(q, c) and m.st(q, c) != m.st(q, "z3ff") for q in z for c in ABLATION))

    print("## C1\n")
    c1 = tier("C1")
    anysat = [q for q in c1 if "sat" in answers(q, MAIN)]
    real = [q for q in anysat if q not in free]
    c1uns = [q for q in c1 if "unsat" in answers(q, MAIN)]
    print(table(["item", "value"], [
        ["sat by any config (structural)", "%d (%d)" % (len(anysat), len(anysat) - len(real))],
        ["non-structural sat: z3ff / gb / split", "%d / %d / %d" % tuple(sum(m.st(q, c) == "sat" for q in real) for c in ("z3ff", "cvc5ff_gb", "cvc5ff_split"))],
        ["structural sat: z3ff / any cvc5", "%d / %d" % (sum(m.st(q, "z3ff") == "sat" for q in anysat if q in free),
                                                         sum("sat" in answers(q, CVC5) for q in anysat if q in free))],
        ["unsat: Z3 only / cvc5 only (configs)", "%d / %d (%s)" % (
            sum(group(q) == "Z3 only" for q in c1uns), sum(group(q) == "cvc5 only" for q in c1uns),
            ";".join("+".join(c for c in CVC5 if m.solved(q, c)) for q in c1uns if group(q) == "cvc5 only"))],
        ["Z3-only unsat: certificate verdicts", dict(collections.Counter(verdict(q) for q in c1uns if group(q) == "Z3 only"))],
        ["solved by no config", sum(not answers(q, MAIN) for q in c1)],
    ]))

    print("## Table 7: how each verdict is handled\n")
    print(table(["verdict", "queries"], [
        ["sat, model checked", sum("sat" in answers(q, MAIN) for q in Q)],
        ["unsat, certified or proved by propagation", sum(confirmed(q) for q in uns)],
        ["unsat, neither, Z3 and cvc5 agree", sum(not confirmed(q) and group(q) == "both" for q in uns)],
        ["unsat, neither, one of Z3/cvc5 only", sum(not confirmed(q) and group(q) != "both" for q in uns)],
        ["no answer, proved by propagation", sum(q in proved for q in unsolved)],
        ["no answer", sum(q not in proved for q in unsolved)],
    ]))

    print("## Table 8: confirmation level of the answers of each configuration\n")
    y = Run(read(os.path.join(res, "yices", "results.csv")))
    yices_unsat = {q for q in y.queries if y.st(q, y.rows[0]["config"]) == "unsat"}
    rows = []
    for label, cs in [(c, [c]) for c in MAIN] + [("cvc5 (any of 3)", CVC5)]:
        sat = sum("sat" in answers(q, cs) for q in Q)
        un = [q for q in uns if "unsat" in answers(q, cs)]
        left = [q for q in un if not confirmed(q)]
        agree = sum(group(q) == "both" for q in left)
        rows.append([label, sat + len(un), sat, sum(verdict(q) == "all" for q in un), len(un) - len(left),
                     sat + len(un) - len(left), agree, len(left) - agree,
                     sum(q in yices_unsat for q in left if group(q) != "both")])
    print(table(["config", "solved", "sat, model checked", "unsat, all certificates valid", "unsat, certified or proved",
                 "confirmed", "unsat, neither, Z3 and cvc5 agree", "unsat, neither, one of Z3/cvc5 only",
                 "of which Yices2 unsat"], rows))

    cal = sorted(float(r["loop_s"]) * 1000 for r in read(os.path.join(res, "main", "calibration.csv")))
    pick = lambda f: cal[min(len(cal) - 1, int(len(cal) * f))]
    rr = [max(v) / min(v) for v in m.walls.values() if len(v) == 3 and min(v) >= 5]
    print("## Timing quality\n")
    print(table(["item", "value"], [
        ["calibration runs", len(cal)], ["calibration ms: min / p05 / median / p95 / max",
                                          "%.1f / %.1f / %.1f / %.1f / %.1f" % (cal[0], pick(.05), pick(.5), pick(.95), cal[-1])],
        ["p95 / p05", "%.3f" % (pick(.95) / pick(.05))],
        ["pairs with all three runs >= 5 s", len(rr)], ["max / median ratio of slowest to fastest run", "%.3f / %.3f" % (max(rr), statistics.median(rr))],
    ]))
    return m, zonly, sorted(q for q in cv - z if "unsat" in answers(q, CVC5))


def z541(res, m):
    r = Run(read(os.path.join(res, "z541", "results.csv")))
    cfg = r.rows[0]["config"]
    both = [q for q in m.queries if m.solved(q, "z3ff") and r.solved(q, cfg)]
    ratio = sorted(r.time(q, cfg) / m.time(q, "z3ff") for q in both)
    print("## Z3 5.4.1\n")
    print(table(["item", "value"], [
        ["queries with a status different from 5.3.3", sum(r.st(q, cfg) != m.st(q, "z3ff") for q in m.queries)],
        ["status counts", dict(r.counts(r.queries, cfg))], ["solved by both", len(both)],
        ["time ratio 5.4.1 / 5.3.3: min / median / max", "%.3f / %.3f / %.3f" % (ratio[0], statistics.median(ratio), ratio[-1])],
        ["sum of median times (s): 5.4.1 / 5.3.3", "%.1f / %.1f" % (sum(r.time(q, cfg) for q in both), sum(m.time(q, "z3ff") for q in both))],
    ]))


def qed2(res):
    r = Run(read(os.path.join(res, "suite_qed2", "results.csv")))
    Q, cfgs = r.queries, ["z3ff", "cvc5ff_split", "cvc5ff_gb"]
    print("## QED2 family (%d unique files)\n" % len(Q))
    rows = []
    for c in cfgs:
        n = r.counts(Q, c)
        t = [r.time(q, c) for q in Q if r.solved(q, c)]
        rows.append([c, n["sat"], n["unsat"], len(t), n["timeout"], n["memout"], "%.1f" % r.par2(Q, c),
                     sum(x <= 10 for x in t), sum(x > 1 for x in t), "%.1f" % max(t)])
    print(table(["config", "sat", "unsat", "solved", "timeout", "memout", "PAR-2 (s)", "solved within 10 s", "> 1 s", "max (s)"], rows))
    s = {c: {q for q in Q if r.solved(q, c)} for c in cfgs}
    cv = s["cvc5ff_split"] | s["cvc5ff_gb"]
    z = s["z3ff"]
    conflict = sum(len({r.st(q, c) for c in cfgs} & set(ANSWERS)) > 1 for q in Q)
    sat_rows = [x for x in r.rows if x["status"] == "sat"]
    rss = max(float(x["max_rss_mb"]) for x in r.rows if x["config"] == "z3ff" and x["status"] in ANSWERS)
    print(table(["item", "value"], [
        ["all three / any / none", "%d / %d / %d" % (len(z & s["cvc5ff_split"] & s["cvc5ff_gb"]), len(z | cv), len(Q) - len(z | cv))],
        ["Z3 only (unsat, sat) / cvc5 only", "%d (%d, %d) / %d" % (len(z - cv), sum(r.st(q, "z3ff") == "unsat" for q in z - cv),
                                                                  sum(r.st(q, "z3ff") == "sat" for q in z - cv), len(cv - z))],
        ["split only / gb only", "%d / %d" % (len(s["cvc5ff_split"] - s["cvc5ff_gb"]), len(s["cvc5ff_gb"] - s["cvc5ff_split"]))],
        ["queries with both sat and unsat", conflict],
        ["sat rows / model check ok", "%d / %d" % (len(sat_rows), sum(x["model_check"] == "ok" for x in sat_rows))],
        ["max RSS of a solved z3ff run (MiB)", "%.0f" % rss],
    ]))


def qed2_vs_b1(res, m):
    """Compare each QED2 file with the B1 query of the circuit that has the same name."""
    r = Run(read(os.path.join(res, "suite_qed2", "results.csv")))
    by_name = {}
    for q in m.queries:
        for part in m.meta[q]["circuit"].split(";"):
            if part.startswith("b1:circomlibex/"):
                by_name[part.split("/", 1)[1]] = q
    index = read(os.path.join(res, "suite_qed2", "suite_index.csv"))
    pairs = {}
    for row in index:
        name = os.path.basename(row["path"])[:-len(".smt2")]
        if name in by_name:
            pairs[row["query_id"]] = (name, by_name[name])
    ours_cfg = {"z3ff": MAIN, "cvc5ff_gb": ["cvc5ff_gb"], "cvc5ff_split": ["cvc5ff_split"]}
    ans = lambda run, q, cs: {run.st(q, c) for c in cs} & set(ANSWERS)
    print("## QED2 files and the B1 queries of the same-named circuits\n")
    print(table(["item", "value"], [
        ["QED2 files / file names that are also B1 circomlibex circuit names", "%d / %d" % (
            len(index), sum(os.path.basename(x["path"])[:-5] in by_name for x in index))],
        ["QED2 files with the same SHA-256 as one of the 170 queries", sum(x["query_id"] in m.meta for x in index)],
    ]))
    rows = []
    for c in ("z3ff", "cvc5ff_gb", "cvc5ff_split"):
        t = collections.Counter((m.solved(o, c), r.solved(q, c)) for q, (_, o) in pairs.items())
        rows.append([c, t[(True, True)], t[(True, False)], t[(False, True)], t[(False, False)]])
    print(table(["config", "solved in both", "only our query", "only QED2 file", "neither"], rows))
    print(table(["circuit with different answers", "our query (5 main configs)", "QED2 file (3 configs)"], [
        [name, "/".join(sorted(ans(m, o, MAIN))), "/".join(sorted(ans(r, q, ours_cfg)))]
        for q, (name, o) in sorted(pairs.items(), key=lambda kv: kv[1][0])
        if ans(m, o, MAIN) and ans(r, q, ours_cfg) and ans(m, o, MAIN) != ans(r, q, ours_cfg)]))


def mem16(res):
    rows = read(os.path.join(res, "mem16_16384", "results.csv"))
    print("## 16 GiB sensitivity\n")
    out = []
    for c in MAIN:
        rs = [r for r in rows if r["config"] == c]
        n = collections.Counter(r["status"] for r in rs)
        out.append([c, len(rs), n["sat"] + n["unsat"], n["timeout"], n["memout"], "%.0f" % statistics.median(float(r["max_rss_mb"]) for r in rs)])
    n = collections.Counter(r["status"] for r in rows)
    out.append(["total (%d queries)" % len({r["query_id"] for r in rows}), len(rows), n["sat"] + n["unsat"], n["timeout"], n["memout"], ""])
    print(table(["config", "pairs", "solved", "timeout", "memout", "median max RSS (MiB)"], out))


def yices(res, m, zonly, conly):
    r = Run(read(os.path.join(res, "yices", "results.csv")))
    cfg = r.rows[0]["config"]
    print("## Yices2 cross-check\n")
    out = []
    for label, qs in (("Z3-only unsat", zonly), ("cvc5-only unsat", conly)):
        n = r.counts(qs, cfg)
        out.append([label, len(qs), n["unsat"], n["sat"], n["timeout"], n["memout"]])
    print(table(["target", "queries", "unsat", "sat", "timeout", "memout"], out))
    print(table(["query answered by Yices", "status per run", "wall (s)"], [
        [m.name(q), dict(r.all_status[(q, cfg)]), ", ".join("%.1f" % w for w in r.walls[(q, cfg)])] for q in r.queries if r.solved(q, cfg)]))


def option_probe():
    rows = read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "option_probe.csv"))
    print("## Option diagnostics (30 s per run, another machine; statuses and statistics only)\n")
    uniq = [r for r in rows if r["probe"] == "unique"]
    out = []
    for options in ("", "smt.ff.unique=false"):
        part = [r for r in uniq if r["options"] == options]
        out.append([options or "default", len(part), sum(r["status"] == r["main_run_status"] for r in part),
                    sum(r["status"] == "none" for r in part), sum(bool(r["ff_unique"]) for r in part)])
    print(table(["options", "queries", "same answer as the main run", "no answer", "runs with ff-unique counters"], out))
    by = {(r["query_id"], r["options"]): r["status"] for r in uniq}
    print("queries whose answer differs between the two option sets: %d\n" % sum(
        by[(q, "")] != by[(q, "smt.ff.unique=false")] for q, o in by if not o))
    bits = [r for r in rows if r["probe"] == "bits"]
    sets = sorted({r["options"] for r in bits}, key=lambda o: (len(o.split()), o))
    print(table(["options (queries lost by z3ff_nobit)", "queries", "unsat", "sat", "no answer"], [
        [o, sum(r["options"] == o for r in bits)] + [sum(r["options"] == o and r["status"] == s for r in bits)
                                                      for s in ("unsat", "sat", "none")] for o in sets]))


def main():
    res = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")
    print("# Numbers recomputed from the result CSV files\n")
    m, zonly, conly = main_run(res)
    z541(res, m)
    qed2(res)
    qed2_vs_b1(res, m)
    mem16(res)
    yices(res, m, zonly, conly)
    option_probe()


if __name__ == "__main__":
    main()
