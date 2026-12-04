"""Diagnostic runs of Z3 5.3.3 with single options changed. They record statuses and statistics, not times.

Usage: python3 analysis/option_probe.py PATH_TO_Z3 > analysis/out/option_probe.csv

unique  every query that z3ff solved in the main run, with the default options and with smt.ff.unique=false,
        both with -st. The column ff_unique lists the ff-unique counters that Z3 printed.
bits    every query that z3ff solved and z3ff_nobit did not, with the two options of z3ff_nobit set
        separately, together, and together with smt.ff.root_split=false.
Each run has a limit of 30 s and 4 GiB of address space; a run that prints no answer is recorded as "none".
"""
import csv
import os
import re
import resource
import subprocess
import sys
import tarfile
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ffeval import config, queries, r1cs, util  # noqa: E402

LIMIT_S, LIMIT_BYTES = 30, 4 << 30
OFF = "smt.ff.%s=false"
BITS = [[OFF % "bit_propagation"], [OFF % "bit_bounds"], [OFF % "bit_propagation", OFF % "bit_bounds"],
        [OFF % "bit_propagation", OFF % "root_split"],
        [OFF % "bit_propagation", OFF % "bit_bounds", OFF % "root_split"]]

z3 = sys.argv[1]
if util.sha256_file(z3) not in {v[2] for v in config.Z3_WHEEL.values()}:
    sys.exit("%s is not the pinned Z3 5.3.3 binary" % z3)
status = {}
with open(os.path.join(os.path.dirname(queries.DATA_DIR), "results", "main", "results.csv"), newline="") as f:
    for r in csv.DictReader(f):
        if r["rep"] == "1":
            status[(r["query_id"], r["config"])] = r["status"]
solved = lambda q, c: status.get((q, c)) in ("sat", "unsat")
table = [q["query_id"] for q in queries.load_query_table()]
jobs = [("unique", q, o) for q in table if solved(q, "z3ff") for o in ([], [OFF % "unique"])]
jobs += [("bits", q, o) for q in table if solved(q, "z3ff") and not solved(q, "z3ff_nobit") for o in BITS]


def run(job, folder):
    probe, q, options = job
    cmd = [z3] + (["-st"] if probe == "unique" else []) + options + [os.path.join(folder, q + ".smt2")]
    t0 = time.time()
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=LIMIT_S,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (LIMIT_BYTES, LIMIT_BYTES))).stdout
    except subprocess.TimeoutExpired:
        out = ""
    answer = out.split("\n", 1)[0].strip()
    counters = " ".join("%s=%s" % kv for kv in re.findall(r":ff-unique-([a-z-]+)\s+([0-9.]+)", out))
    return [probe, q, " ".join(options), answer if answer in ("sat", "unsat", "unknown") else "none",
            status[(q, "z3ff")], "%.1f" % (time.time() - t0), counters]


with tarfile.open(queries.BUNDLE, "r:*") as bundle, tempfile.TemporaryDirectory() as tmp:
    for q in sorted({j[1] for j in jobs}):
        path = os.path.join(tmp, q + ".r1cs")
        with open(path, "wb") as f:
            f.write(bundle.extractfile("r1cs/%s.r1cs" % q).read())
        r1cs.write_query(r1cs.read_r1cs(path), os.path.join(tmp, q + ".smt2"))
        os.remove(path)
    rows = [run(j, tmp) for j in jobs]  # one run at a time
out = csv.writer(sys.stdout, lineterminator="\n")
out.writerow(["probe", "query_id", "options", "status", "main_run_status", "seconds", "ff_unique"])
out.writerows(rows)
