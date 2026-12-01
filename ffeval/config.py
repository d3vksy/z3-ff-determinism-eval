"""Pinned tools, solver configurations, limits and CSV layouts. Nothing here is computed at run time."""
import re

VERSION = "2026-12-01.1"
SCHEMA = "ffeval-run/1"

# files written into every output folder
RESULTS_CSV = "results.csv"
CERT_CSV = "ffcert.csv"
CALIB_CSV = "calibration.csv"
INFO_JSON = "run_info.json"
RUN_LOG = "run.log"

SEED = 20261107
PRIME = 21888242871839275222246405745257275088548364400416034343698204186575808495617
PYPI_JSON = "https://pypi.org/pypi/z3-solver/5.3.3.0/json"
Z3_VERSION_LINE = "Z3 version 5.3.3 - 64 bit"
Z3_BIN_MEMBER = "z3_solver-5.3.3.0.data/data/bin/z3"
Z3_WHEEL = {   # arch -> (file name, wheel sha256, z3 binary sha256)
    "x86_64": ("z3_solver-5.3.3.0-py3-none-manylinux_2_27_x86_64.whl",
               "0431023a82278dab706c02a320f63178ee0755fb8f10a5c980f0bfe3c84f6f96",
               "f6aa070c73728253a404a4a6f3f97b6d5306f61c215150f3ccaaaa709b326470"),
    "aarch64": ("z3_solver-5.3.3.0-py3-none-manylinux_2_38_aarch64.whl",
                "701619d4995695819e150e9fa10218b67a5a2241868f31dddccfe2d3fe15f986",
                "7b0f9d01672be3bcc973de8081d38df7156b019231f7681d3e1e7f5cfdbac29c"),
}
Z3_SDIST = ("z3_solver-5.3.3.0.tar.gz", "d95af3980d65ccfd60d23124c6769b1f1564c437049502ce70c476e43abb3d42")
CHECKER_MEMBER = "z3_solver-5.3.3.0/core/scripts/ff_certificate.py"
CHECKER_SHA = "f407434e934dd57abd7860cb41ed8f249a22d7ee1c561c34a3d5a30c6dc27c92"
CVC5_URL = "https://github.com/cvc5/cvc5/releases/download/cvc5-1.4.2/"
CVC5_ZIP = {   # arch -> (file name, zip sha256, member, cvc5 binary sha256)
    "x86_64": ("cvc5-Linux-x86_64-static-gpl.zip",
               "bcfc59e9a5ca8bfe2891bd024faa08bc86e48d79b5705f781b6f5738eeda13ad",
               "cvc5-Linux-x86_64-static-gpl/bin/cvc5",
               "754bc9abb49bcd2ae095bf07a9ba2f68759bf0f232e71f601ac642f802a59fc8"),
    "aarch64": ("cvc5-Linux-arm64-static-gpl.zip",
                "62fc7a09edb0ae4dde0ec7cb25b9a105c5b3aab8217aa8c2dec4d7cf436d9e75",
                "cvc5-Linux-arm64-static-gpl/bin/cvc5",
                "afcb7565fd6be35fed2916905578869c96349b4b9e8c89ca83e7d852ae610fad"),
}
CVC5_VERSION_RE = re.compile(r"cvc5 1\.4\.2\b")
# other Z3 releases, used by the appendix experiments (commands z541 and suite --configs ...): x86-64 only.
# solver name -> (version, wheel file, wheel sha256, z3 binary sha256)
Z3_EXTRA = {
    "z3_530": ("5.3.0", "z3_solver-5.3.0.0-py3-none-manylinux_2_27_x86_64.whl",
               "b69e5ae0d82ecfc93cfdf19c4096daff479a1c59476590418d115b7f80d73a45",
               "4da6a0f78424098b600a9112ebb9d8ce45de248a4913c26dd7d472e6dabef6d3"),
    "z3_531": ("5.3.1", "z3_solver-5.3.1.0-py3-none-manylinux_2_27_x86_64.whl",
               "3e2e00bc80e776849d917daa194f33759ffa61d6528a859cfc4923ee3277a386",
               "29f796d291ae2dfca032b69c6f76c5b70be19078ccb52ab3cb6ec9a8600004a4"),
    "z3_532": ("5.3.2", "z3_solver-5.3.2.0-py3-none-manylinux_2_27_x86_64.whl",
               "f17df07300228a383470d4b4e1ad9daf429dc94885996712a1844a8242803935",
               "c45e787b5d1a3d94079d1e83b98e23bbc884ccaf542ea38c3814f31ac2f79197"),
    "z3_541": ("5.4.1", "z3_solver-5.4.1.0-py3-none-manylinux_2_27_x86_64.whl",
               "e680ce083683abca5d07c3e55c2f620ff9a29cb91c548eeeea27ae29e8060522",
               "ae76a37c8eb5dc0cf62ce8990f2335a9c3d1b43e43106ef4bd722dfbcc26190a"),
}
# A run stopped by the wall-clock limit is only a valid timeout if the solver really had its CPU. If it got less
# than this share of the wall time (machine suspended, virtual machine paused, CPU taken by something else) the
# run is repeated, at most LOW_CPU_RETRY_PER_RUN times per run and LOW_CPU_RETRY_BUDGET times per invocation.
LOW_CPU_SHARE = 0.9
LOW_CPU_MIN_WALL_S = 5.0
LOW_CPU_RETRY_PER_RUN = 2
LOW_CPU_RETRY_BUDGET = 20
CLOCK_JUMP_S = 2.0              # |wall clock - monotonic clock| drift during one run that is reported
# Calibration probe: a fixed single-thread workload (modular arithmetic in the experiment's prime field, best of
# three loops) run on the solver's CPU right before every recorded solver run. On hybrid CPUs and inside virtual
# machines the runner cannot see how fast the core behind a CPU number is at a given moment; the probe times
# show it. They are written to calibration.csv and never change a result.
CALIB_FIELDS = ["time_utc", "query_id", "config", "rep", "cpu_pin", "loop_s", "proc_wall_s"]
CALIB_SLOW_FACTOR = 1.25        # a probe slower than this x the 5th percentile counts as "slow" in the summary
CALIB_CODE = (
    "import time\n"
    "p=21888242871839275222246405745257275088548364400416034343698204186575808495617\n"
    "b=None\n"
    "for _ in range(3):\n"
    "    x=3;t=time.perf_counter()\n"
    "    for i in range(100000):\n"
    "        x=(x*x+i)%p\n"
    "    d=time.perf_counter()-t\n"
    "    b=d if b is None or d<b else b\n"
    "print('%.6f %d'%(b,x%1000003))\n")
CALIB_CHECKSUM = "758984"
# the Boolean smt.ff.* options whose default is true in Z3 5.3.3 (output of `z3 -pd`), in that listing's order
Z3_FF_DEFAULT_ON = ["basis_cache", "batch", "bit_bounds", "bit_propagation", "compact_encoding", "compact_retry",
                    "disjunctive_bits", "f4", "factor_split", "gm_pairs", "model_search", "root_split",
                    "sparse_witness", "sugar_pairs", "tiny", "unique"]
CONFIGS = {
    "z3ff": ("z3", []),
    "z3ff_nouniq": ("z3", ["smt.ff.unique=false"]),
    "cvc5ff_gb": ("cvc5", ["--produce-models"]),
    "cvc5ff_split": ("cvc5", ["--produce-models", "--ff-solver=split"]),
    "cvc5ff_split_bitsum": ("cvc5", ["--produce-models", "--ff-solver=split", "--ff-bitsum"]),
    # ablation: Z3 without its bit-decomposition propagation (run last, see ABLATION_CONFIGS)
    "z3ff_nobit": ("z3", ["smt.ff.bit_propagation=false", "smt.ff.bit_bounds=false"]),
    # ablation: Z3 with every Boolean ff option that is on by default switched off (see Z3_FF_DEFAULT_ON)
    "z3ff_alloff": ("z3", ["smt.ff.%s=false" % _n for _n in Z3_FF_DEFAULT_ON]),
    # extension experiments
    "z3ff_530": ("z3_530", []),                           # other Z3 releases, default configuration
    "z3ff_531": ("z3_531", []),
    "z3ff_532": ("z3_532", []),
    "z3ff_541": ("z3_541", []),
    "yices_mcsat": ("yices", []),                         # Yices 2 (MCSat); reads the QF_FFA copy of a query
}
MAIN_CONFIGS = ["z3ff", "z3ff_nouniq", "cvc5ff_gb", "cvc5ff_split", "cvc5ff_split_bitsum"]
ABLATION_CONFIGS = ["z3ff_nobit", "z3ff_alloff"]          # only on queries that ABLATION_BASE solved in run 1
ABLATION_BASE = "z3ff"
SUITE_CONFIGS = ["z3ff", "cvc5ff_gb", "cvc5ff_split"]   # external suites (command suite)
RESULT_FIELDS = ["query_id", "tier", "circuit", "n_constraints", "n_outputs", "free_output", "config",
                 "rep", "status", "wall_s", "cpu_s", "max_rss_mb", "peak_vm_mb", "last_rss_mb",
                 "exit_code", "signal", "status_orig", "memout_inferred", "external_kill",
                 "stdout_first_line", "model_check", "timeout_s", "mem_mib", "cpu_pin", "order",
                 "host", "started_at"]
CERT_FIELDS = ["query_id", "tier", "circuit", "role", "answered_by", "n_constraints", "n_outputs",
               "n_equations", "output_index", "pair", "attempt", "result", "z3_status", "z3_wall_s",
               "z3_max_rss_mb", "cert_bytes", "cert_sha256", "check", "check_wall_s", "detail",
               "host", "started_at"]
CERT_MAX_EQ = 4096              # input-equation limit of (ff-certify) and of the checker
# second attempt after a "budget" answer: larger bounds (:timeout is in milliseconds; the 100K-node and 16 MiB
# DAG ceilings of the producer are absolute, see doc/QF_FF_CERTIFICATES.md of Z3 5.3.3)
CERT_RETRY = "(ff-certify :timeout 60000 :max_steps 20000000 :max_terms 65536 :max_nodes 100000)"
CERT_WALL_S = 300.0
CERT_GIVEUP_AFTER = 3           # outputs of one query ending in 'budget' before the rest is skipped
AUTO_JOBS_CAP = 4               # --jobs auto never starts more parallel solver runs than this
