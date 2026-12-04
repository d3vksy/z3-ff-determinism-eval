"""Run the propagation check (ffeval/propagate.py) on the 170 circuits of the R1CS bundle.

Usage: python3 analysis/propagate.py > analysis/out/propagation.csv
Needs no solver. `proved` = 1 means that every output is determined by the inputs, so the determinism query
of that circuit is unsat. `proved` = 0 says nothing about the circuit.
"""
import csv
import os
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ffeval import propagate, queries, r1cs  # noqa: E402

out = csv.writer(sys.stdout, lineterminator="\n")
out.writerow(["query_id", "n_outputs", "determined_outputs", "proved", "linear", "bits"])
with tarfile.open(queries.BUNDLE, "r:*") as bundle, tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "circuit.r1cs")
    for q in queries.load_query_table():
        with open(path, "wb") as f:
            f.write(bundle.extractfile("r1cs/%s.r1cs" % q["query_id"]).read())
        r = propagate.prove(r1cs.read_r1cs(path))
        out.writerow([q["query_id"], r["n_outputs"], r["determined_outputs"], int(r["proved"]), r["linear"], r["bits"]])
