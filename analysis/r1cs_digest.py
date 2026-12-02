"""Digest of every R1CS file in a folder as read by ffeval.r1cs (the parser behind the queries).

Usage: python3 analysis/r1cs_digest.py <dir>
The output must equal that of r1cs_digest.mjs, which reads the same files with the r1csfile package.
"""
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ffeval.r1cs import read_r1cs  # noqa: E402

folder = sys.argv[1]
for name in sorted(os.listdir(folder)):
    r = read_r1cs(os.path.join(folder, name))
    p = r["prime"]
    h = hashlib.sha256()
    header = [p, r["n_wires"], r["n_pub_out"], r["n_pub_in"], r["n_prv_in"], len(r["constraints"])]
    h.update((",".join(str(x) for x in header) + "\n").encode())
    for constraint in r["constraints"]:
        for lc in constraint:
            if len({w for w, _ in lc}) != len(lc):
                sys.exit("repeated wire in a linear combination: %s" % name)
        lcs = [" ".join("%d:%d" % (w, k % p) for w, k in sorted(lc)) for lc in constraint]
        h.update(("|".join(lcs) + "\n").encode())
    print(name, h.hexdigest(), len(r["constraints"]))
