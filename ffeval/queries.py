"""The query sets: the 170 determinism queries rebuilt from the R1CS bundle, external suites, Yices copies."""
import csv
import hashlib
import os
import re
import shutil
import tarfile
import time

from .config import RESULTS_CSV
from .r1cs import read_r1cs, write_query
from .util import Fatal, log, read_text, sha256_file

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
QUERY_TABLE = os.path.join(DATA_DIR, "queries.csv")
BUNDLE = os.path.join(DATA_DIR, "r1cs_bundle.tar.gz")

def load_query_table():
    """-> ordered list of dicts: the 170 analysis queries (data/queries.csv, main-run order)."""
    out = []
    with open(QUERY_TABLE, newline="") as f:
        for r in csv.DictReader(f):
            out.append(dict(sha256=r["sha256"], query_id=r["sha256"][:16], tier=r["tier"],
                            n_constraints=int(r["n_constraints"]), n_outputs=int(r["n_outputs"]),
                            free_output=int(r["free_output"]), query_bytes=int(r["query_bytes"]),
                            circuit=r["circuit"]))
    if len({q["query_id"] for q in out}) != len(out):
        raise Fatal("%s has duplicate ids" % QUERY_TABLE)
    return out


def setup_queries(args, work, info, table):
    """Extract the bundle, rebuild every query it covers, verify hashes. -> {query_id: path}"""
    bundle = os.path.abspath(args.bundle or BUNDLE)
    if not os.path.exists(bundle):
        raise Fatal("R1CS bundle not found at %s (pass --bundle PATH)" % bundle)
    bsha = sha256_file(bundle)
    rdir = os.path.join(work, "r1cs")
    qdir = os.path.join(work, "queries")
    os.makedirs(rdir, exist_ok=True)
    os.makedirs(qdir, exist_ok=True)
    marker = os.path.join(rdir, ".bundle_sha256")
    if read_text(marker).strip() != bsha:
        log("extracting bundle %s" % bundle)
        with tarfile.open(bundle, "r:*") as t:
            for m in t.getmembers():
                name = m.name
                if not m.isfile() or name.startswith("/") or ".." in name.split("/"):
                    continue
                if not (name == "index.csv" or re.match(r"^r1cs/[0-9a-f]{16}\.r1cs$", name)):
                    continue
                src = t.extractfile(m)
                dst = os.path.join(rdir, os.path.basename(name))
                with open(dst + ".tmp", "wb") as f:
                    shutil.copyfileobj(src, f, 1 << 20)
                os.replace(dst + ".tmp", dst)
        with open(marker, "w") as f:
            f.write(bsha + "\n")
    idx_path = os.path.join(rdir, "index.csv")
    if not os.path.exists(idx_path):
        raise Fatal("bundle has no index.csv")
    with open(idx_path, newline="") as f:
        index = {r["query_id"]: r for r in csv.DictReader(f)}
    expected = {q["query_id"]: q for q in table}
    paths, missing = {}, []
    t0 = time.time()
    n_built = 0
    for q in table:
        qid = q["query_id"]
        if qid not in index:
            missing.append(qid)
            continue
        qp = os.path.join(qdir, qid + ".smt2")
        ok_marker = qp + ".sha256"
        if os.path.exists(qp) and read_text(ok_marker).strip() == q["sha256"] \
                and os.path.getsize(qp) == q["query_bytes"]:
            paths[qid] = qp
            continue
        rp = os.path.join(rdir, qid + ".r1cs")
        if not os.path.exists(rp):
            raise Fatal("bundle index lists %s but the file is missing" % qid)
        if sha256_file(rp) != index[qid]["r1cs_sha256"]:
            raise Fatal("R1CS hash mismatch for %s" % qid)
        got = write_query(read_r1cs(rp), qp)
        if got != q["sha256"]:
            os.remove(qp)
            raise Fatal("query %s rebuilt from the bundle has SHA-256 %s, expected %s" % (qid, got, q["sha256"]))
        with open(ok_marker, "w") as f:
            f.write(got + "\n")
        paths[qid] = qp
        n_built += 1
    extra = sorted(set(index) - set(expected))
    info["bundle"] = {"path": bundle, "sha256": bsha, "queries_in_table": len(table), "queries_available": len(paths),
                      "queries_missing_from_bundle": missing, "entries_not_in_table": extra,
                      "queries_rebuilt_now": n_built, "rebuild_seconds": round(time.time() - t0, 1),
                      "note": "every available query file matches its SHA-256 in data/queries.csv"}
    log("queries: %d of %d available (%d rebuilt now, all hashes verified)%s"
        % (len(paths), len(table), n_built, "; %d missing from the bundle" % len(missing) if missing else ""))
    return paths


def read_base(base_out):
    p = os.path.join(base_out, RESULTS_CSV)
    if not os.path.exists(p):
        raise Fatal("no main-run results at %s (run the main experiment first, or pass --base-out)" % p)
    rows = {}
    with open(p, newline="") as f:
        for r in csv.DictReader(f):
            rows[(r["query_id"], r["config"], int(r["rep"]))] = r
    return p, rows


def suite_queries(a, work, info):
    """Copy the suite's .smt2 files into the work folder (without (exit)/(get-model) lines). The query id is the
    first 16 hex digits of the SHA-256 of the ORIGINAL file."""
    root = os.path.abspath(a.suite_dir)
    if not os.path.isdir(root):
        raise Fatal("--suite-dir: no such directory: %s" % root)
    files = []
    for d, _dirs, names in os.walk(root):
        for n in names:
            if n.endswith(".smt2"):
                files.append(os.path.join(d, n))
    files.sort()
    if a.limit:
        files = files[:a.limit]
    if not files:
        raise Fatal("no .smt2 file under %s" % root)
    qdir = os.path.join(work, "suite_" + a.suite_name)
    os.makedirs(qdir, exist_ok=True)
    table, qpaths, index, seen = [], {}, [], {}
    # lines left out of the working copy: (exit), (get-model), and the :status annotation (a solver that sees an
    # annotation it disagrees with prints an error instead of its answer; the annotation is kept in the index)
    drop = re.compile(rb"^\s*\((exit|get-model|set-info\s+:status\s+\w+)\s*\)\s*$")
    for fp in files:
        with open(fp, "rb") as f:
            data = f.read()
        sha = hashlib.sha256(data).hexdigest()
        qid = sha[:16]
        rel = os.path.relpath(fp, root)
        if qid in seen:
            index.append((qid, sha, rel, len(data), "", "duplicate of " + seen[qid]))
            continue
        seen[qid] = rel
        m = re.search(rb"\(set-info\s+:status\s+(\w+)\s*\)", data)
        expected = m.group(1).decode() if m else ""
        qp = os.path.join(qdir, qid + ".smt2")
        if not os.path.exists(qp):
            with open(qp + ".tmp", "wb") as f:
                f.write(b"\n".join(l for l in data.split(b"\n") if not drop.match(l)))
            os.replace(qp + ".tmp", qp)
        table.append(dict(sha256=sha, query_id=qid, tier=a.suite_name, n_constraints="", n_outputs="",
                          free_output="", query_bytes=len(data), circuit=rel, expected=expected))
        qpaths[qid] = qp
        index.append((qid, sha, rel, len(data), expected, ""))
    info["suite"] = {"name": a.suite_name, "directory": root, "files_found": len(files), "unique_queries": len(table),
                     "with_expected_status": sum(1 for q in table if q["expected"]),
                     "note": "query_id = first 16 hex digits of the SHA-256 of the original file; the solvers read a "
                             "copy without (exit), (get-model) and :status lines, with (get-model) appended"}
    return table, qpaths, index


def convert_for_yices(src, dst):
    """Copy the query with its logic line changed to QF_FFA (the name Yices 2 uses for finite-field arithmetic)."""
    if os.path.exists(dst):
        return
    with open(src, "rb") as fi, open(dst + ".tmp", "wb") as fo:
        first = fi.readline()
        if first.strip() != b"(set-logic QF_FF)":
            raise Fatal("unexpected first line in %s" % src)
        fo.write(b"(set-logic QF_FFA)\n")
        while True:
            b = fi.read(1 << 22)
            if not b:
                break
            fo.write(b)
    os.replace(dst + ".tmp", dst)
