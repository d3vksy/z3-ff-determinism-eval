"""R1CS (iden3 binary format) -> two-copy determinism query in SMT-LIB QF_FF."""
import hashlib
import os
import struct

from .config import PRIME
from .util import Fatal

def read_r1cs(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"r1cs":
        raise Fatal("not an r1cs file: %s" % path)
    _version, nsec = struct.unpack_from("<II", data, 4)
    pos = 12
    sections = {}
    for _ in range(nsec):
        stype, ssize = struct.unpack_from("<IQ", data, pos)
        pos += 12
        sections.setdefault(stype, []).append((pos, ssize))
        pos += ssize
    hpos, _ = sections[1][0]
    n8 = struct.unpack_from("<I", data, hpos)[0]
    prime = int.from_bytes(data[hpos + 4:hpos + 4 + n8], "little")
    p = hpos + 4 + n8
    n_wires, n_pub_out, n_pub_in, n_prv_in = struct.unpack_from("<IIII", data, p)
    _n_labels, m = struct.unpack_from("<QI", data, p + 16)
    cpos, _ = sections[2][0]
    constraints = []
    for _ in range(m):
        lcs = []
        for _ in range(3):
            nterms = struct.unpack_from("<I", data, cpos)[0]
            cpos += 4
            lc = []
            for _ in range(nterms):
                wid = struct.unpack_from("<I", data, cpos)[0]
                coef = int.from_bytes(data[cpos + 4:cpos + 4 + n8], "little")
                cpos += 4 + n8
                lc.append((wid, coef))
            lcs.append(lc)
        constraints.append(lcs)
    return dict(prime=prime, n_wires=n_wires, n_pub_out=n_pub_out, n_pub_in=n_pub_in, n_prv_in=n_prv_in,
                constraints=constraints)


def query_lines(r):
    """Yield the lines of the determinism query (no trailing newline)."""
    p = r["prime"]
    outs = list(range(1, 1 + r["n_pub_out"]))
    ins = list(range(1 + r["n_pub_out"], 1 + r["n_pub_out"] + r["n_pub_in"] + r["n_prv_in"]))
    shared = set(ins)

    def lit(v):
        return "(as ff%d F)" % (v % p)

    def var(w, copy):
        if w == 0:
            return lit(1)
        return ("x%d" % w) if w in shared else ("w%d_%d" % (copy, w))

    def lc(terms, copy):
        parts = []
        for w, c in terms:
            v = var(w, copy)
            parts.append(v if c % p == 1 else "(ff.mul %s %s)" % (lit(c), v))
        if not parts:
            return lit(0)
        return parts[0] if len(parts) == 1 else "(ff.add " + " ".join(parts) + ")"

    yield "(set-logic QF_FF)"
    yield "(define-sort F () (_ FiniteField %d))" % p
    for w in sorted(shared):
        yield "(declare-const x%d F)" % w
    for copy in (1, 2):
        for w in range(1, r["n_wires"]):
            if w not in shared:
                yield "(declare-const w%d_%d F)" % (copy, w)
    for copy in (1, 2):
        for a, b, c in r["constraints"]:
            yield "(assert (= (ff.mul %s %s) %s))" % (lc(a, copy), lc(b, copy), lc(c, copy))
    if outs:
        yield "(assert (or %s false))" % " ".join("(not (= w1_%d w2_%d))" % (o, o) for o in outs)
    else:
        yield "(assert false)"
    yield "(check-sat)"


def write_query(r, path):
    """Write the query, return its sha256."""
    h = hashlib.sha256()
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        buf = []
        size = 0
        for line in query_lines(r):
            b = (line + "\n").encode("ascii")
            buf.append(b)
            size += len(b)
            if size >= (1 << 22):
                blob = b"".join(buf)
                h.update(blob)
                f.write(blob)
                buf, size = [], 0
        blob = b"".join(buf)
        h.update(blob)
        f.write(blob)
    os.replace(tmp, path)
    return h.hexdigest()


def tiny_r1cs(n_out, n_in, constraints, n_internal=0):
    """Hand-written constraint system for the self-test (same dict layout as read_r1cs)."""
    return dict(prime=PRIME, n_wires=1 + n_out + n_in + n_internal, n_pub_out=n_out, n_pub_in=n_in, n_prv_in=0,
                constraints=constraints)


def selftest_systems():
    pm1 = PRIME - 1
    # wires: 0 = constant 1, 1.. = outputs, then inputs
    sat_sq = tiny_r1cs(1, 1, [[[(1, 1)], [(1, 1)], [(2, 1)]]])                  # out*out = in      -> sat
    unsat_sq = tiny_r1cs(1, 1, [[[(2, 1)], [(2, 1)], [(1, 1)]]])                # in*in  = out      -> unsat
    bits = []                                                                    # Num2Bits(3)       -> unsat
    for i in (1, 2, 3):
        bits.append([[(i, 1)], [(i, 1), (0, pm1)], []])                          # b*(b-1) = 0
    bits.append([[(1, 1), (2, 2), (3, 4), (4, pm1)], [(0, 1)], []])              # (b0+2b1+4b2-in)*1 = 0
    return [("selftest_sat_sqrt", sat_sq, "sat"), ("selftest_unsat_square", unsat_sq, "unsat"),
            ("selftest_unsat_num2bits3", tiny_r1cs(3, 1, bits), "unsat")]
