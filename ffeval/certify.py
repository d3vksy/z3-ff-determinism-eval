"""Z3 (ff-certify) polynomial certificates for unsat answers, checked by Z3's stand-alone checker script."""
import csv
import os
import re
import sys

from .config import CERT_FIELDS, CERT_GIVEUP_AFTER, CERT_MAX_EQ, CERT_RETRY, CERT_WALL_S, CONFIGS
from .execute import STOP, classify, memout_inferred, scan_outputs
from .runner import save_info
from .util import log, now_iso, read_text, sha256_file

def invalid_variants(text):
    """Two changed copies of a certificate that cannot be valid, whatever the shape of its DAG.

    scaled_root    one node is appended that multiplies the root by 2 and becomes the new root:
                   the DAG then derives 2, not 1
    changed_input  the first coefficient of the first input polynomial is changed:
                   the inputs no longer match the query

    Changing a coefficient inside the DAG is not a usable test. A node the root does not depend on, or whose
    contributions cancel, can be changed and the certificate still derives 1 from the inputs: it stays valid.
    """
    out = {}
    m = re.search(r"\)(\s*):root (\d+)\)\s*$", text)
    n_nodes = len(re.findall(r"\((?:input|add|mul) ", text[text.index(":nodes"):])) if ":nodes" in text else 0
    if m and n_nodes:
        out["scaled_root"] = "%s\n  (mul %s 2 ()))%s:root %d)\n" % (text[:m.start()], m.group(2), m.group(1), n_nodes)
    m = re.search(r":inputs \(\s*\(\((\d+)", text)
    if m:
        v = int(m.group(1))
        out["changed_input"] = text[:m.start(1)] + str(v - 1 if v >= 2 else v + 1) + text[m.end(1):]
    return out


def cert_result(stdout, stderr, status):
    if status in ("timeout", "memout", "crash"):
        return status
    s = stdout.lstrip()
    if s.startswith("(ff-certificate-unavailable"):
        mm = re.match(r"\(ff-certificate-unavailable\s+([\w-]+)", s)
        return {"no-polynomial-refutation": "no_refutation", "budget": "budget"}.get(mm.group(1) if mm else "",
                                                                                    "unavailable_other")
    if s.startswith("(ff-certificate"):
        return "certificate"
    if "(error" in s or "(error" in stderr:
        return "unsupported"
    return "other"


def cert_stage(runner):
    fields = CERT_FIELDS
    done, counts = set(), {}
    if os.path.exists(runner.cert_path) and os.path.getsize(runner.cert_path) > 0:
        with open(runner.cert_path, newline="") as f:
            for r in csv.DictReader(f):
                done.add((r["query_id"], r["output_index"]))
    fh = open(runner.cert_path, "a", newline="")
    w = csv.DictWriter(fh, fieldnames=fields)
    if os.path.getsize(runner.cert_path) == 0:
        w.writeheader()
        fh.flush()
    cdir = os.path.join(runner.work, "cert")
    os.makedirs(cdir, exist_ok=True)
    cpu = runner.cpus[-1]
    todo = []
    for q in runner.table:
        qid = q["query_id"]
        st = {c: runner.status(qid, c, 1) for c in CONFIGS}
        uns = sorted(c for c, s in st.items() if s == "unsat")
        sat = sorted(c for c, s in st.items() if s == "sat")
        if uns and sat:
            continue                                     # disagreement: reported as an anomaly, not certified
        if uns:
            todo.append((q, "unsat", uns))
        elif sat and not runner.a.no_cert_control:
            todo.append((q, "control_sat", sat))
    # single-configuration unsat first (priority A), then the rest, then the sat controls
    todo.sort(key=lambda t: (0 if (t[1] == "unsat" and len({CONFIGS[c][0] for c in t[2]}) == 1)
                             else 1 if t[1] == "unsat" else 2))
    log("== ff-certify: %d queries (%d unsat, %d sat controls)"
        % (len(todo), sum(1 for t in todo if t[1] == "unsat"), sum(1 for t in todo if t[1] != "unsat")))
    for q, role, by in todo:
        if STOP.is_set():
            break
        qid = q["query_id"]
        base_row = dict(query_id=qid, tier=q["tier"], circuit=q["circuit"], role=role, answered_by="+".join(by),
                        n_constraints=q["n_constraints"], n_outputs=q["n_outputs"],
                        n_equations=2 * q["n_constraints"] + 1, host=runner.host)
        if 2 * q["n_constraints"] + 1 > CERT_MAX_EQ:
            if (qid, "0") not in done:
                w.writerow(dict(base_row, output_index=0, attempt=0, result="size_exceeded", started_at=now_iso(),
                                detail="%d equations > %d" % (2 * q["n_constraints"] + 1, CERT_MAX_EQ)))
                fh.flush()
            continue
        with open(runner.qpaths[qid], "r") as f:
            lines = f.read().split("\n")
        diff = [l for l in lines if l.startswith("(assert (or ") and "(not (= " in l]
        if len(diff) != 1:
            runner.anomaly("cert_build", "%s: expected one output-difference assertion" % qid)
            continue
        pairs = re.findall(r"\(not \(= (\S+) (\S+)\)\)", diff[0])
        base = [l for l in lines if l and l is not diff[0] and l.strip() not in ("(check-sat)", "(get-model)")]
        budget_run = 0
        got_cert = False
        for i, (a, b) in enumerate(pairs, 1):
            if STOP.is_set():
                break
            if (qid, str(i)) in done:
                continue
            row = dict(base_row, output_index=i, pair="%s~%s" % (a, b), started_at=now_iso())
            if budget_run >= CERT_GIVEUP_AFTER and not got_cert and role == "unsat":
                w.writerow(dict(row, attempt=0, result="skipped_after_budget",
                                detail="first %d outputs ended in budget" % CERT_GIVEUP_AFTER))
                fh.flush()
                continue
            stem = os.path.join(cdir, "%s.o%d" % (qid, i))
            sub = base + ["(declare-const t_%d F)" % i,
                          "(assert (= (ff.mul (ff.add %s (ff.neg %s)) t_%d) (as ff1 F)))" % (a, b, i)]
            res, m, st, attempt = None, None, None, 0
            for attempt, cmdline in ((1, "(ff-certify)"), (2, CERT_RETRY)):
                with open(stem + ".smt2", "w") as f:
                    f.write("\n".join(sub + [cmdline]) + "\n")
                m, _ = runner.run_guarded([runner.bin["z3"], "-smt2", stem + ".smt2"], CERT_WALL_S, cpu,
                                        stem + ".cert", stem + ".err", "ff-certify %s output %d" % (qid, i))
                if m["interrupted"]:
                    break
                first, has_err, oom = scan_outputs(stem + ".cert", stem + ".err")
                st = classify(first, has_err, oom, m["killed_timeout"], m["rc"], memout_inferred(m, runner.a.mem_mib))
                res = cert_result(read_text(stem + ".cert")[:1 << 16], read_text(stem + ".err")[:1 << 12], st)
                if res != "budget":
                    break
            if m is None or m["interrupted"]:
                break
            check, cw, detail, csha, cbytes = "", "", "", "", ""
            if res == "certificate":
                # the checker reads the sub-query without the retry options (same equations)
                with open(stem + ".smt2", "w") as f:
                    f.write("\n".join(sub + ["(ff-certify)"]) + "\n")
                cbytes = os.path.getsize(stem + ".cert")
                csha = sha256_file(stem + ".cert")
                check, cw, detail = check_cert(runner, stem + ".smt2", stem + ".cert", cpu)
                got_cert = got_cert or check == "valid"
                budget_run = 0
            else:
                detail = (read_text(stem + ".cert")[:300] + " " + read_text(stem + ".err")[:200]).strip()
                detail = re.sub(r"\s+", " ", detail)[:200]
                budget_run = budget_run + 1 if res in ("budget", "timeout", "memout") else 0
                try:
                    os.remove(stem + ".cert")
                except OSError:
                    pass
            for ext in (".smt2", ".err"):
                try:
                    os.remove(stem + ext)
                except OSError:
                    pass
            if res == "certificate" and cbytes and cbytes > (4 << 20):
                try:
                    os.remove(stem + ".cert")
                except OSError:
                    pass
            w.writerow(dict(row, attempt=attempt, result=res, z3_status=st, z3_wall_s="%.3f" % m["wall"],
                            z3_max_rss_mb="%.1f" % ((m["vmhwm_kb"] or 0) / 1024.0), cert_bytes=cbytes,
                            cert_sha256=csha, check=check, check_wall_s=cw, detail=detail))
            fh.flush()
            counts[res + ("/" + check if check else "")] = counts.get(res + ("/" + check if check else ""), 0) + 1
            log("cert %s o%d/%d [%s] -> %s%s (%.2fs, attempt %d)"
                % (qid, i, len(pairs), role, res, " / " + check if check else "", m["wall"], attempt))
    fh.close()
    runner.info.setdefault("ffcert", {})["counts_this_invocation"] = counts
    if not STOP.is_set():
        cert_tamper(runner, cdir, cpu)
    save_info(runner)


def check_cert(runner, sub, cert, cpu):
    op, ep = cert + ".check", cert + ".check.err"
    m, _ = runner.run_guarded([sys.executable, "-I", runner.checker, sub, cert], CERT_WALL_S, cpu, op, ep,
                            "certificate check %s" % os.path.basename(cert))
    out = read_text(op) + read_text(ep)
    first, has_err, oom = scan_outputs(op, ep)
    st = classify(first, has_err, oom, m["killed_timeout"], m["rc"], memout_inferred(m, runner.a.mem_mib))
    for pth in (op, ep):
        try:
            os.remove(pth)
        except OSError:
            pass
    if "valid polynomial refutation" in out and m["rc"] == 0:
        verdict = "valid"
    elif "certificate rejected" in out:
        verdict = "rejected"
    else:
        verdict = "checker_" + st
    return verdict, "%.3f" % m["wall"], re.sub(r"\s+", " ", out.strip())[:200]


def cert_tamper(runner, cdir, cpu, n=5):
    """Negative test of the checker on up to n valid certificates: both invalid variants must be rejected."""
    if not os.path.exists(runner.cert_path):
        return
    with open(runner.cert_path, newline="") as f:
        valid = [r for r in csv.DictReader(f) if r["check"] == "valid" and r["role"] == "unsat"]
    res = []
    for r in valid:
        if len(res) >= n or STOP.is_set():
            break
        qid, i = r["query_id"], int(r["output_index"])
        cert = os.path.join(cdir, "%s.o%d.cert" % (qid, i))
        if qid not in runner.qpaths or not os.path.exists(cert):     # e.g. a query outside --only / the bundle
            continue
        variants = invalid_variants(read_text(cert))
        if not variants:
            continue
        sub = cert[:-5] + ".smt2"
        lines = read_text(runner.qpaths[qid]).split("\n")
        diff = [l for l in lines if l.startswith("(assert (or ") and "(not (= " in l][0]
        a, b = re.findall(r"\(not \(= (\S+) (\S+)\)\)", diff)[i - 1]
        base = [l for l in lines if l and l is not diff and l.strip() not in ("(check-sat)", "(get-model)")]
        with open(sub, "w") as f:
            f.write("\n".join(base + ["(declare-const t_%d F)" % i,
                                      "(assert (= (ff.mul (ff.add %s (ff.neg %s)) t_%d) (as ff1 F)))" % (a, b, i),
                                      "(ff-certify)"]) + "\n")
        entry = {"query_id": qid, "output_index": i, "original": check_cert(runner, sub, cert, cpu)[0]}
        tp = cert + ".tampered"
        for kind, bad_text in sorted(variants.items()):
            with open(tp, "w") as f:
                f.write(bad_text)
            entry[kind] = check_cert(runner, sub, tp, cpu)[0]
        res.append(entry)
        for pth in (tp, sub):
            try:
                os.remove(pth)
            except OSError:
                pass
    runner.info.setdefault("ffcert", {})["tamper_test"] = res
    bad = [x for x in res if x["original"] != "valid"
           or any(v != "rejected" for k, v in x.items() if k in ("scaled_root", "changed_input"))]
    if bad:
        runner.anomaly("cert_tamper", "checker did not reject an invalid certificate: %s" % bad)
