"""Known-answer checks run before any measurement; a failure stops the run."""
import os
import re

from .certify import cert_result, check_cert, invalid_variants
from .config import PRIME
from .execute import classify, run_one, scan_outputs
from .modelcheck import check_model
from .r1cs import selftest_systems, write_query
from .util import Fatal, now_iso, read_text

def selftest(runner, configs):
    """Known answers for every configuration, model check, timeout handling, certificate round trip."""
    st_dir = os.path.join(runner.work, "selftest")
    os.makedirs(st_dir, exist_ok=True)
    res = {"time_utc": now_iso(), "cases": [], "ok": True}
    problems = []
    cpu = runner.cpus[-1]
    systems = selftest_systems()
    paths = {}
    for name, sysd, expect in systems:
        qp = os.path.join(st_dir, name + ".smt2")
        write_query(sysd, qp)
        paths[name] = (qp, expect)
        for cfg in configs:
            row = runner.measure(name, cfg, 0, cpu, "selftest", qpath=qp, record=False, timeout=60.0)
            if row is None:
                raise Fatal("interrupted")
            good = row["status"] == expect and (expect != "sat" or row["model_check"] == "ok")
            res["cases"].append({"query": name, "config": cfg, "expected": expect, "status": row["status"],
                                 "model_check": row["model_check"], "wall_s": row["wall_s"], "ok": good})
            if not good:
                problems.append("%s with %s: expected %s, got %s (model %s, first line %r)"
                                % (name, cfg, expect, row["status"], row["model_check"], row["stdout_first_line"]))
    # the model check must reject a wrong model and accept a right one
    qp = paths["selftest_sat_sqrt"][0]
    good_model = "sat\n(\n(define-fun x2 () F (as ff4 F))\n(define-fun w1_1 () F (as ff2 F))\n" \
                 "(define-fun w2_1 () F #f%dm%d)\n)\n" % (PRIME - 2, PRIME)
    bad_model = good_model.replace("(as ff2 F)", "(as ff3 F)")
    same_model = good_model.replace("#f%dm%d" % (PRIME - 2, PRIME), "(as ff2 F)")
    v = [check_model(qp, good_model), check_model(qp, bad_model), check_model(qp, same_model),
         check_model(qp, "sat\n(\n(define-fun x2 () F (as ff4 F))\n)\n"), check_model(qp, "sat\n")]
    res["model_checker"] = {"right_model": v[0], "wrong_value": v[1], "equal_outputs": v[2], "missing_value": v[3],
                            "no_model": v[4]}
    if not (v[0] == "ok" and v[1].startswith("invalid") and v[2].startswith("invalid")
            and v[3].startswith("incomplete") and v[4] == "no_model"):
        problems.append("model checker self-check failed: %s" % v)
    # timeout handling
    op, ep = os.path.join(st_dir, "sleep.out"), os.path.join(st_dir, "sleep.err")
    m = run_one(["sleep", "30"], 1.0, runner.a.mem_mib, cpu, op, ep)
    res["timeout_kill"] = {"killed_timeout": m["killed_timeout"], "wall_s": round(m["wall"], 2)}
    if not (m["killed_timeout"] and m["wall"] < 5):
        problems.append("timeout handling failed: %s" % res["timeout_kill"])
    # certificate round trip
    cres = {}
    for name in ("selftest_unsat_square", "selftest_sat_sqrt"):
        lines = read_text(paths[name][0]).split("\n")
        diff = [l for l in lines if l.startswith("(assert (or ")][0]
        a, b = re.findall(r"\(not \(= (\S+) (\S+)\)\)", diff)[0]
        base = [l for l in lines if l and l is not diff and l.strip() != "(check-sat)"]
        stem = os.path.join(st_dir, name + ".o1")
        with open(stem + ".smt2", "w") as f:
            f.write("\n".join(base + ["(declare-const t_1 F)",
                                      "(assert (= (ff.mul (ff.add %s (ff.neg %s)) t_1) (as ff1 F)))" % (a, b),
                                      "(ff-certify)"]) + "\n")
        m = run_one([runner.bin["z3"], "-smt2", stem + ".smt2"], 60.0, runner.a.mem_mib, cpu, stem + ".cert", stem + ".err")
        first, has_err, oom = scan_outputs(stem + ".cert", stem + ".err")
        st = classify(first, has_err, oom, m["killed_timeout"], m["rc"], False)
        r = cert_result(read_text(stem + ".cert")[:1 << 16], read_text(stem + ".err")[:1 << 12], st)
        entry = {"result": r}
        if r == "certificate":
            entry["check"] = check_cert(runner, stem + ".smt2", stem + ".cert", cpu)[0]
            verdicts = []
            for kind, bad_text in sorted(invalid_variants(read_text(stem + ".cert")).items()):
                with open(stem + ".bad", "w") as f:
                    f.write(bad_text)
                verdicts.append(check_cert(runner, stem + ".smt2", stem + ".bad", cpu)[0])
            entry["tampered_check"] = "rejected" if len(verdicts) == 2 and set(verdicts) == {"rejected"} else verdicts
        cres[name] = entry
    res["certificate"] = cres
    u, s = cres["selftest_unsat_square"], cres["selftest_sat_sqrt"]
    if not (u.get("result") == "certificate" and u.get("check") == "valid" and u.get("tampered_check") == "rejected"):
        problems.append("certificate round trip failed on the unsat case: %s" % u)
    if s.get("result") == "certificate" and s.get("check") == "valid":
        problems.append("a certificate was accepted for a satisfiable system: %s" % s)
    res["ok"] = not problems
    res["problems"] = problems
    runner.info["selftest"] = res
    return problems
