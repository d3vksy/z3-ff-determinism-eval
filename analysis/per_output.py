"""Split one determinism query into one query per output and solve each with Z3 and cvc5.

Usage: python3 analysis/per_output.py <query_id> <z3> <cvc5> [timeout_s]

The full query asks whether any output can differ between the two copies. Each per-output query keeps the
same constraints and asks only whether output i can differ. Every sat model is checked with the harness's
independent model checker.
"""
import os
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ffeval.modelcheck import generic_check_model  # noqa: E402
from ffeval.r1cs import query_lines, read_r1cs  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def per_output_lines(r, out):
    for line in query_lines(r):
        if line.startswith("(assert (or ") and "(not (= w1_" in line:
            yield "(assert (not (= w1_%d w2_%d)))" % (out, out)
        else:
            yield line


def solve(cmd, path, timeout):
    q = open(path).read() + "(get-model)\n"
    with tempfile.NamedTemporaryFile("w", suffix=".smt2", delete=False) as f:
        f.write(q)
    try:
        p = subprocess.run(cmd + [f.name], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout", ""
    finally:
        os.unlink(f.name)
    first = (p.stdout.strip().splitlines() or [""])[0]
    if first != "sat":
        return first or "error", ""
    return "sat", "model " + generic_check_model(path, p.stdout)


def main():
    qid, z3, cvc5 = sys.argv[1:4]
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 60
    work = tempfile.mkdtemp()
    with tarfile.open(os.path.join(ROOT, "data", "r1cs_bundle.tar.gz")) as t:
        t.extract("r1cs/%s.r1cs" % qid, work, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    r = read_r1cs(os.path.join(work, "r1cs", "%s.r1cs" % qid))
    solvers = {"z3ff": [z3, "-smt2"], "cvc5ff_gb": [cvc5, "--produce-models"],
               "cvc5ff_split": [cvc5, "--produce-models", "--ff-solver=split"]}
    print("query %s: %d constraints, %d outputs" % (qid, len(r["constraints"]), r["n_pub_out"]))
    for out in range(1, 1 + r["n_pub_out"]):
        path = os.path.join(work, "out%d.smt2" % out)
        with open(path, "w") as f:
            f.write("\n".join(per_output_lines(r, out)) + "\n")
        res = ["%s=%s" % (name, " ".join(x for x in solve(cmd, path, timeout) if x)) for name, cmd in solvers.items()]
        print("output %d (wire %d): %s" % (out - 1, out, ", ".join(res)))


if __name__ == "__main__":
    main()
