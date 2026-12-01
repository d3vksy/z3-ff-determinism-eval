"""Command line: python3 -m ffeval <command>

  check    machine record, pinned tools, query rebuild and self-test; measures nothing
  main     the 170 determinism queries x 5 main configurations, certificates, repeat runs, 2 ablations
  z541     the same queries with the default configuration of Z3 5.4.1
  suite    an external directory of .smt2 files with z3ff, cvc5ff_gb, cvc5ff_split
  mem16    the (query, configuration) pairs that ended in memout in `main`, with a larger memory limit
  yices    the queries whose only answer in `main` was unsat from one solver, with Yices 2 (MCSat)
  status   progress of every experiment

Each experiment writes results.csv, calibration.csv, run_info.json and run.log into <out>/<experiment>/
(main also ffcert.csv). Every command is resumable: run it again and finished runs are skipped.
"""
import argparse
import csv
import fcntl
import hashlib
import json
import os
import signal
import sys
import threading

from . import certify, config as C
from .calibration import calibration_series
from .execute import STOP, terminate_all
from .machine import collect_environment, in_container, parallel_capacity, preflight
from .modelcheck import check_model, generic_check_model
from .queries import convert_for_yices, load_query_table, read_base, setup_queries, suite_queries
from .runner import Runner, save_info
from .selftest import selftest
from .summary import print_status, summarize
from .tools import setup_tools, setup_yices, setup_z3_extra
from .util import Fatal, log, now_iso, run_capture, set_log_file, sha256_file

EXPERIMENTS = ("main", "z541", "suite", "mem16", "yices")
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m ffeval", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("check",) + EXPERIMENTS + ("status",))
    ap.add_argument("--work", default="work", help="work folder (downloads, queries, raw solver outputs)")
    ap.add_argument("--out", default="out", help="parent output folder; each experiment gets a sub-folder")
    ap.add_argument("--bundle", default=None, help="R1CS bundle (default data/r1cs_bundle.tar.gz)")
    ap.add_argument("--bg", action="store_true", help="run in the background (survives logout)")
    ap.add_argument("--jobs", default="auto",
                    help="solver runs in parallel: a number, or 'auto' (default) = as many as cores and memory "
                         "allow with one fast core left free, at most %d" % C.AUTO_JOBS_CAP)
    ap.add_argument("--cores", default="", help="comma list of CPU numbers to pin to, one per job")
    ap.add_argument("--no-pin", dest="pin", action="store_false", help="do not pin solvers to a CPU")
    ap.add_argument("--timeout", type=float, default=300.0, help="wall-clock limit per run in seconds")
    ap.add_argument("--mem-mib", type=int, default=None, help="RLIMIT_AS in MiB (default 8192; mem16: 16384)")
    ap.add_argument("--reps", type=int, default=3, help="runs per solved (query, configuration) pair")
    ap.add_argument("--configs", default="", help="comma list of configurations (main, suite)")
    ap.add_argument("--ablation", default=",".join(C.ABLATION_CONFIGS), help="main: comma list, or 'none'")
    ap.add_argument("--skip-cert", action="store_true", help="main: no ff-certify stage")
    ap.add_argument("--no-cert-control", action="store_true", help="main: no ff-certify on sat queries as a control")
    ap.add_argument("--skip-selftest", action="store_true")
    ap.add_argument("--suite-dir", default=None, help="suite: directory with .smt2 files")
    ap.add_argument("--suite-name", default="suite", help="suite: short name, used in the output folder")
    ap.add_argument("--yices-bin", default=None, help="yices: path of a yices-smt2 binary built with MCSat")
    ap.add_argument("--z3-only", dest="also_cvc5_only", action="store_false",
                    help="yices: leave out the queries that only cvc5 answered unsat")
    ap.add_argument("--no-raw", action="store_true", help="do not keep solver outputs under <work>/raw")
    ap.add_argument("--no-calibration", action="store_true", help="skip the calibration probe before each run")
    ap.add_argument("--allow-low-memory", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="set up, print the number of runs, measure nothing")
    ap.add_argument("--limit", type=int, default=0, help="debug: only the first N queries or files")
    ap.add_argument("--only", default="", help="debug: comma list of query-id prefixes")
    ap.add_argument("--z3-bin", default=None, help="use this Z3 5.3.3 binary instead of the pinned download")
    ap.add_argument("--cvc5-bin", default=None, help="use this cvc5 1.4.2 (CoCoA) binary instead of the pinned download")
    return ap


def source_record():
    """SHA-256 of every source file of this package, one combined hash, and the git commit if there is one."""
    files = {}
    for n in sorted(os.listdir(PACKAGE_DIR)):
        if n.endswith(".py"):
            files[n] = sha256_file(os.path.join(PACKAGE_DIR, n))
    combined = hashlib.sha256("".join("%s %s\n" % (h, n) for n, h in files.items()).encode()).hexdigest()
    rc, out = run_capture(["git", "-C", PACKAGE_DIR, "rev-parse", "HEAD"], 10)
    return {"version": C.VERSION, "sha256": combined, "files": files, "git_commit": out.strip() if rc == 0 else None}


def daemonize(logpath):
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid > 0:
        os._exit(0)
    os.setsid()
    pid = os.fork()
    if pid > 0:
        os._exit(0)
    fd = os.open(logpath, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    dn = os.open(os.devnull, os.O_RDONLY)
    os.dup2(dn, 0)


def experiment_folder(a):
    if a.command == "suite":
        return "suite_" + a.suite_name
    if a.command == "mem16":
        return "mem16_%d" % a.mem_mib
    return "main" if a.command == "check" else a.command


def open_run(a):
    """Folders, lock, log, machine record and preflight. -> (work, out, info) or exits."""
    work = os.path.abspath(a.work)
    out = os.path.join(os.path.abspath(a.out), experiment_folder(a))
    os.makedirs(out, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    jobs_requested = str(a.jobs)
    cap = parallel_capacity(a.mem_mib)
    if jobs_requested == "auto":
        a.jobs = cap["auto_jobs"]
    else:
        try:
            a.jobs = int(jobs_requested)
        except ValueError:
            sys.exit("--jobs takes a number or 'auto'")
    if a.jobs < 1 or a.reps < 1:
        sys.exit("--jobs and --reps must be at least 1")

    lock_f = open(os.path.join(work, ".lock"), "a+")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        sys.exit("another run is active in %s (see: python3 -m ffeval status)" % work)
    a._lock = lock_f                                      # keep the lock for the life of the process
    logpath = os.path.join(out, C.RUN_LOG)
    if a.bg and a.command != "check" and not a.dry_run:
        if in_container():
            log("container detected: --bg is ignored, running in the foreground")
            set_log_file(logpath)
        else:
            print("starting in the background.\n  log:      %s\n  progress: python3 -m ffeval status --out %s"
                  % (logpath, a.out))
            daemonize(logpath)                            # before any thread is started
            log("background run started, pid %d" % os.getpid())
    else:
        set_log_file(logpath)
    lock_f.seek(0)
    lock_f.truncate()
    lock_f.write("%d\n" % os.getpid())                    # lets `vm.sh stop` signal the right process
    lock_f.flush()

    info_path = os.path.join(out, C.INFO_JSON)
    info = {}
    if os.path.exists(info_path):
        try:
            with open(info_path) as f:
                info = json.load(f)
        except ValueError:
            info = {}
    prev_host = (info.get("environment") or {}).get("host_string")
    src = source_record()
    info["schema"] = C.SCHEMA
    info["experiment"] = os.path.basename(out)
    info["source"] = dict(src, argv=sys.argv[1:])
    hist = info.setdefault("source_history", [])          # every source version that wrote into this folder
    if src["sha256"] not in [h.get("sha256") for h in hist]:
        hist.append({"version": src["version"], "sha256": src["sha256"], "git_commit": src["git_commit"],
                     "first_used_utc": now_iso()})
    info["parameters"] = {
        "timeout_s": a.timeout, "mem_limit_mib_rlimit_as": a.mem_mib, "reps": a.reps, "seed": C.SEED,
        "jobs": a.jobs, "jobs_requested": jobs_requested, "pin_cpu": a.pin,
        "core_dumps": "soft RLIMIT_CORE = 1 for every solver process",
        "design": "per query: all configurations back to back on one pinned CPU, order shuffled with "
                  "random.Random('<seed>:<query_id>:<run>'); run 1 for every pair, runs 2..reps only for pairs "
                  "solved in run 1; (get-model) appended to a temporary copy",
        "status_rules": "timeout (killed by runner) > memout (OOM text, or signal death with peak RSS/VM >= 90% "
                        "of the limit) > sat/unsat/unknown (first output line) > error > crash > other"}
    env = collect_environment(work)
    env["parallel_capacity"] = cap
    env["in_container"] = in_container()
    info["environment"] = env
    seen = info.setdefault("hosts_seen", [])
    if env["host_string"] not in [h.get("host_string") for h in seen]:
        seen.append({"first_seen_utc": now_iso(), "host_string": env["host_string"],
                     "cpu_model": env["cpu"].get("model_name"), "mem_total_gib": env["memory"].get("MemTotal_GiB")})
    ev = info.setdefault("events", [])
    ev.append({"time_utc": now_iso(), "event": "start", "detail": a.command, "version": C.VERSION})
    if prev_host and prev_host != env["host_string"]:
        info.setdefault("anomalies", []).append({"time_utc": now_iso(), "kind": "host_changed",
                                                 "detail": "%s -> %s" % (prev_host, env["host_string"])})
    fatal, warn = preflight(a, env)
    info["preflight"] = {"fatal": fatal, "warnings": warn}
    save_info(None, info, out)
    c, m = env["cpu"], env["memory"]
    log("machine: %s | %s logical CPUs, %s physical cores usable | %.1f GiB RAM (%.1f available) | %s | %s"
        % (c.get("model_name") or c.get("architecture"), c.get("logical_cpus"), c.get("physical_cores_allowed"),
           m.get("MemTotal_GiB") or 0, m.get("MemAvailable_GiB") or 0, env["os"]["os_release"].get("PRETTY_NAME", ""),
           env["os"]["kernel_release"]))
    log("parallel runs: %d (%s) | %d physical cores, %d fast | memory allows %d x %d MiB"
        % (a.jobs, "chosen automatically" if jobs_requested == "auto" else "set with --jobs",
           cap["physical_cores"], len(cap["fast_cores"]), cap["limit_by_memory"], a.mem_mib))
    for w_ in warn:
        log("WARNING: " + w_)
    if fatal:
        for f_ in fatal:
            log("STOP: " + f_)
        log("environment record written to %s" % info_path)
        sys.exit(2)
    return work, out, info


def pick_cores(a):
    if not a.cores:
        return None
    cores = [int(x) for x in a.cores.split(",")]
    if len(cores) != a.jobs or len(set(cores)) != len(cores):
        raise Fatal("--cores must list exactly --jobs different CPU numbers")
    return cores


def restrict(a, table, qpaths, tasks):
    """--only / --limit, then drop queries without a task."""
    if a.only:
        pref = [x for x in a.only.split(",") if x]
        tasks = [t for t in tasks if any(t[0].startswith(x) for x in pref)]
    if a.limit:
        tasks = tasks[:a.limit]
    keep = {t[0] for t in tasks}
    return [q for q in table if q["query_id"] in keep], {q: p for q, p in qpaths.items() if q in keep}, tasks


def record_commands(info, cfgs):
    info["parameters"]["configs"] = list(cfgs)
    info["parameters"]["commands"] = {
        c: " ".join(["<%s>" % C.CONFIGS[c][0]] + C.CONFIGS[c][1]
                    + (["-smt2"] if C.CONFIGS[c][0].startswith("z3") else []) + ["<query>"]) for c in cfgs}


def calibrate_at_start(a, runner, n):
    if a.no_calibration or STOP.is_set():
        return
    cs = calibration_series(runner, n)
    runner.info["calibration_at_start"] = cs
    for k, d in cs["per_cpu"].items():
        log("calibration probe, CPU %s: min %.1f ms, median %.1f ms, max %.1f ms (%d probes)"
            % (k, d["min_s"] * 1e3, d["median_s"] * 1e3, d["max_s"] * 1e3, d["n"]))
    r_ = cs["slowest_median_over_fastest"]
    if r_ and r_ > C.CALIB_SLOW_FACTOR:
        log("WARNING: the typical calibration probe is %.2f times slower than the fastest one: the cores behind the "
            "solver CPUs are not equally fast right now. Every run records this in %s" % (r_, C.CALIB_CSV))


def finish(runner, name):
    info = runner.info
    summarize(runner)
    info["events"].append({"time_utc": now_iso(), "event": "interrupted" if STOP.is_set() else "all_done"})
    save_info(runner)
    runner.close()
    if STOP.is_set():
        return 130
    log("ALL DONE (%s). Results: %s" % (name, runner.out))
    return 0


# ----------------------------------------------------------------------------------------------
# check, main
# ----------------------------------------------------------------------------------------------
def run_main(a, work, out, info):
    main_cfgs = [c for c in a.configs.split(",") if c] if a.configs else list(C.MAIN_CONFIGS)
    abl_cfgs = [] if a.ablation in ("", "none") else [c for c in a.ablation.split(",") if c]
    for c in main_cfgs + abl_cfgs:
        if c not in C.CONFIGS:
            raise Fatal("unknown configuration %s (known: %s)" % (c, ", ".join(C.CONFIGS)))
    info["parameters"].update({
        "main_configs": main_cfgs, "ablation_configs": abl_cfgs, "ablation_base": C.ABLATION_BASE,
        "ffcert": {"first_attempt": "(ff-certify)", "retry_after_budget": C.CERT_RETRY,
                   "max_input_equations": C.CERT_MAX_EQ, "wall_limit_s": C.CERT_WALL_S,
                   "skip_rest_after_n_budget_outputs": C.CERT_GIVEUP_AFTER,
                   "sub_query": "query without its output-difference assertion, plus (y1 - y2) * t = 1 for one "
                                "output pair; one sub-query per output",
                   "control": "the same on queries answered sat (no query may be fully certified)"}})
    bins, checker = setup_tools(a, work, info)
    table = load_query_table()
    qpaths = setup_queries(a, work, info, table)
    table, qpaths, _ = restrict(a, table, qpaths, [(q["query_id"],) for q in table if q["query_id"] in qpaths])
    runner = Runner(a, work, out, bins, table, qpaths, info, checker=checker, cores=pick_cores(a))
    info["parameters"]["cpus_used_for_solvers"] = runner.cpus
    record_commands(info, main_cfgs + abl_cfgs)
    save_info(runner)
    if not a.skip_selftest:
        log("== self-test")
        problems = selftest(runner, main_cfgs + abl_cfgs)
        save_info(runner)
        if problems:
            for p_ in problems:
                log("SELF-TEST FAILED: " + p_)
            log("nothing was measured.")
            info["events"].append({"time_utc": now_iso(), "event": "selftest_failed"})
            save_info(runner)
            return 3
        log("self-test passed (%d cases)" % len(info["selftest"]["cases"]))
    calibrate_at_start(a, runner, 10 if a.command == "check" else 3)
    if a.command == "check":
        info["events"].append({"time_utc": now_iso(), "event": "check_ok"})
        save_info(runner)
        log("CHECK OK. Environment record: %s" % os.path.join(out, C.INFO_JSON))
        return 0
    if a.dry_run:
        log("dry run: %d queries x %d main configurations" % (len(table), len(main_cfgs)))
        return 0

    def mark(name):
        info["events"].append({"time_utc": now_iso(), "event": name})
        save_info(runner)

    runner.stage1(main_cfgs, "stage 1: run 1 of every query and main configuration")
    if not STOP.is_set():
        mark("stage1_done")
    if not STOP.is_set() and not a.skip_cert:
        certify.cert_stage(runner)
        if not STOP.is_set():
            mark("ffcert_done")
    if not STOP.is_set() and a.reps > 1:
        runner.stage2(main_cfgs, "stage 2")
        if not STOP.is_set():
            mark("stage2_done")
    if not STOP.is_set() and abl_cfgs:
        base_solved = {q["query_id"] for q in runner.table
                       if runner.status(q["query_id"], C.ABLATION_BASE, 1) in ("sat", "unsat")}
        info["parameters"]["ablation_scope"] = "queries solved by %s in run 1: %d" % (C.ABLATION_BASE, len(base_solved))
        runner.stage1(abl_cfgs, "ablation: run 1 on the queries solved by %s" % C.ABLATION_BASE, only=base_solved)
        if not STOP.is_set() and a.reps > 1:
            runner.stage2(abl_cfgs, "ablation")
        if not STOP.is_set():
            mark("ablation_done")
    return finish(runner, "main")


# ----------------------------------------------------------------------------------------------
# extension experiments: each one is a list of (query, run 1, configurations) on top of the same runner
# ----------------------------------------------------------------------------------------------
def run_extension(a, work, out, info):
    name = a.command
    bins, _checker = setup_tools(a, work, info)
    model_check = check_model
    base_rows = None
    if name in ("mem16", "yices"):
        base_path, base_rows = read_base(os.path.join(os.path.abspath(a.out), "main"))
        info["base_results"] = {"path": base_path, "sha256": sha256_file(base_path), "rows": len(base_rows)}

    if name == "suite":
        model_check = generic_check_model
        table, qpaths, index = suite_queries(a, work, info)
        with open(os.path.join(out, "suite_index.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["query_id", "sha256", "path", "bytes", "expected_status", "note"])
            w.writerows(index)
        cfgs = [c for c in a.configs.split(",") if c] if a.configs else list(C.SUITE_CONFIGS)
        for c in cfgs:
            if c not in C.CONFIGS:
                raise Fatal("unknown configuration %s (known: %s)" % (c, ", ".join(C.CONFIGS)))
            solver = C.CONFIGS[c][0]
            if solver in C.Z3_EXTRA:
                bins[solver] = setup_z3_extra(solver, work, info)
            elif solver == "yices":
                bins[solver] = setup_yices(a.yices_bin, info)
        tasks = [(q["query_id"], 1, list(cfgs)) for q in table]
    else:
        main_table = load_query_table()
        qpaths = setup_queries(a, work, info, main_table)
        table = [q for q in main_table if q["query_id"] in qpaths]
        if name == "z541":
            bins["z3_541"] = setup_z3_extra("z3_541", work, info)
            cfgs = ["z3ff_541"]
            tasks = [(q["query_id"], 1, list(cfgs)) for q in table]
        elif name == "mem16":
            cfgs = list(C.MAIN_CONFIGS)
            tasks = []
            for q in table:
                mo = [c for c in cfgs if (q["query_id"], c, 1) in base_rows
                      and base_rows[(q["query_id"], c, 1)]["status"] == "memout"]
                if mo:
                    tasks.append((q["query_id"], 1, mo))
            info["selection"] = {"rule": "pairs with status memout in run 1 of the main experiment",
                                 "pairs": sum(len(t[2]) for t in tasks), "queries": len(tasks),
                                 "main_mem_mib": sorted({r["mem_mib"] for r in base_rows.values()})}
        else:                                             # yices
            bins["yices"] = setup_yices(a.yices_bin, info)
            cfgs = ["yices_mcsat"]
            ydir = os.path.join(work, "queries_yices")
            os.makedirs(ydir, exist_ok=True)
            tasks, picked = [], []
            for q in table:
                qid = q["query_id"]
                st = {c: base_rows[(qid, c, 1)]["status"] for c in C.MAIN_CONFIGS if (qid, c, 1) in base_rows}
                uns = {C.CONFIGS[c][0] for c, s in st.items() if s == "unsat"}
                answered = {C.CONFIGS[c][0] for c, s in st.items() if s in ("sat", "unsat")}
                if len(uns) == 1 and len(answered) == 1 and (a.also_cvc5_only or "z3" in uns):
                    dst = os.path.join(ydir, qid + ".smt2")
                    convert_for_yices(qpaths[qid], dst)
                    qpaths[qid] = dst
                    tasks.append((qid, 1, list(cfgs)))
                    picked.append({"query_id": qid, "unsat_by": sorted(uns)[0], "circuit": q["circuit"]})
            info["selection"] = {"rule": "queries answered (sat or unsat) by one solver only in run 1 of the main "
                                         "experiment, that answer being unsat" + ("" if a.also_cvc5_only else "; Z3 only"),
                                 "queries": picked,
                                 "conversion": "first line (set-logic QF_FF) replaced by (set-logic QF_FFA)"}
    table, qpaths, tasks = restrict(a, table, qpaths, tasks)
    runner = Runner(a, work, out, bins, table, qpaths, info, cores=pick_cores(a), model_check=model_check)
    info["parameters"]["cpus_used_for_solvers"] = runner.cpus
    record_commands(info, cfgs)
    save_info(runner)
    if a.dry_run:
        log("dry run: %d query bundles, %d runs in run 1" % (len(tasks), sum(len(t[2]) for t in tasks)))
        return 0
    calibrate_at_start(a, runner, 3)
    title = "%s (%s)" % (name, ",".join(cfgs))
    runner.run_tasks(tasks, title + ": run 1")
    if not STOP.is_set() and a.reps > 1:
        runner.stage2(cfgs, title)
    bad, exp = [], {}
    if name == "suite":
        exp = {q["query_id"]: q["expected"] for q in table if q.get("expected") in ("sat", "unsat")}
        bad = [{"query_id": qid, "config": cfg, "answer": r["status"], "expected": exp[qid]}
               for (qid, cfg, rep), r in runner.rows.items()
               if rep == 1 and qid in exp and r["status"] in ("sat", "unsat") and r["status"] != exp[qid]]
        if bad:
            runner.anomaly("expected_status_mismatch", "%d answers differ from the :status annotation" % len(bad))
    rc = finish(runner, title)
    if name == "suite":
        info["summary"]["answers_against_status_annotation"] = {"annotated_queries": len(exp), "mismatches": bad}
        save_info(None, info, out)
    return rc


def main(argv=None):
    a = build_parser().parse_args(argv)
    if sys.version_info < (3, 6):
        sys.exit("Python 3.6 or newer is required")
    if a.command == "status":
        parent = os.path.abspath(a.out)
        for d in sorted(os.listdir(parent)) if os.path.isdir(parent) else []:
            if os.path.isdir(os.path.join(parent, d)):
                print("== %s" % d)
                try:
                    print_status(os.path.join(parent, d))
                except BrokenPipeError:
                    return 0
        return 0
    if a.mem_mib is None:
        a.mem_mib = 16384 if a.command == "mem16" else 8192
    if a.command == "suite" and not a.suite_dir:
        sys.exit("suite needs --suite-dir")
    work, out, info = open_run(a)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, terminate_all)
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, terminate_all)

    # the generic model check recurses over terms: give the working thread a large stack
    sys.setrecursionlimit(200000)
    threading.stack_size(512 << 20)
    res = {}

    def go():
        try:
            run = run_main if a.command in ("check", "main") else run_extension
            res["rc"] = run(a, work, out, info)
        except Fatal as e:
            log("STOP: %s" % e)
            info.setdefault("events", []).append({"time_utc": now_iso(), "event": "failed", "detail": str(e)})
            save_info(None, info, out)
            res["rc"] = 2

    t = threading.Thread(target=go)
    t.start()
    while t.is_alive():
        t.join(0.5)
    return res.get("rc", 1)
