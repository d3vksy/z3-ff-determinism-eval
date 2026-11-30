"""Measured runs: one query bundle = every configuration back to back on one pinned CPU."""
import csv
import json
import os
import random
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .config import (CALIB_CHECKSUM, CALIB_CODE, CALIB_CSV, CALIB_FIELDS, CERT_CSV, CLOCK_JUMP_S, CONFIGS, INFO_JSON,
                     LOW_CPU_RETRY_BUDGET, LOW_CPU_RETRY_PER_RUN, LOW_CPU_SHARE, RESULT_FIELDS, RESULTS_CSV, SEED)
from .execute import STOP, classify, cpu_share, memout_inferred, run_one, scan_outputs
from .machine import core_plan, cpu_topology, host_string
from .modelcheck import check_model
from .util import Fatal, atomic_write_json, log, now_iso, read_text

class Runner(object):
    def __init__(self, args, work, out, bins, table, qpaths, info, checker=None, cores=None, model_check=check_model):
        """bins: {solver name: binary path}; checker: path of ff_certificate.py (certificate stage only);
        cores: CPU numbers to pin to, one per job (default: the fastest cores); model_check: function
        (query path, solver stdout) -> verdict, applied to every sat answer."""
        self.a = args
        self.work = work
        self.out = out
        self.bin = dict(bins)
        self.checker = checker
        self.model_check = model_check
        self.table = [q for q in table if q["query_id"] in qpaths]
        self.meta = {q["query_id"]: q for q in table}
        self.qpaths = qpaths
        self.info = info
        self.host = host_string()
        self.res_path = os.path.join(out, RESULTS_CSV)
        self.cert_path = os.path.join(out, CERT_CSV)
        self.lock = threading.RLock()
        self.rows = {}                       # (qid, config, rep) -> row (dict of str)
        self._load_results()
        self._fh = open(self.res_path, "a", newline="")
        self._w = csv.DictWriter(self._fh, fieldnames=RESULT_FIELDS)
        if os.path.getsize(self.res_path) == 0:
            self._w.writeheader()
            self._fh.flush()
        allowed, _one_per_core = cpu_topology()
        plan = core_plan()
        pool = plan["ordered"] if len(plan["ordered"]) >= args.jobs else allowed
        self.cpus = list(pool[:args.jobs]) if args.pin else [None] * args.jobs
        if cores and args.pin:
            self.cpus = list(cores)
        self._free = list(self.cpus)
        self._cpu_lock = threading.Lock()
        self.ts_key = "%g" % args.timeout
        self.n_done_now = 0
        self.t_start = time.time()
        self.low_cpu_retries = 0
        self.calib_path = os.path.join(out, CALIB_CSV)
        self._cfh = open(self.calib_path, "a", newline="")
        self._cw = csv.DictWriter(self._cfh, fieldnames=CALIB_FIELDS)
        if os.path.getsize(self.calib_path) == 0:
            self._cw.writeheader()
            self._cfh.flush()

    # ---- bookkeeping
    def _load_results(self):
        if not os.path.exists(self.res_path) or os.path.getsize(self.res_path) == 0:
            return
        with open(self.res_path, newline="") as f:
            rd = csv.DictReader(f)
            if rd.fieldnames != RESULT_FIELDS:
                raise Fatal("%s has other columns than this script writes; move it away first" % self.res_path)
            for r in rd:
                if r["timeout_s"] != "%g" % self.a.timeout or r["mem_mib"] != str(self.a.mem_mib):
                    raise Fatal("%s holds runs with other limits (timeout %s s, memory %s MiB); use another --out"
                                % (self.res_path, r["timeout_s"], r["mem_mib"]))
                self.rows[(r["query_id"], r["config"], int(r["rep"]))] = r

    def status(self, qid, cfg, rep=1):
        r = self.rows.get((qid, cfg, rep))
        return r["status"] if r else None

    def _take_cpu(self):
        with self._cpu_lock:
            return self._free.pop()

    def _give_cpu(self, c):
        with self._cpu_lock:
            self._free.append(c)

    def command(self, cfg, qpath):
        solver, opts = CONFIGS[cfg]
        if solver.startswith("z3"):
            return [self.bin[solver]] + opts + ["-smt2", qpath]
        return [self.bin[solver]] + opts + [qpath]

    # ---- one measured run
    def measure(self, qid, cfg, rep, cpu, order_txt, qpath=None, record=True, timeout=None):
        qpath = qpath or self.qpaths[qid]
        timeout = timeout or self.a.timeout
        raw_dir = os.path.join(self.work, "raw", cfg)
        os.makedirs(raw_dir, exist_ok=True)
        tag = "%s.r%d" % (qid, rep)
        qrun = os.path.join(raw_dir, tag + ".query.smt2")
        op, ep = os.path.join(raw_dir, tag + ".stdout"), os.path.join(raw_dir, tag + ".stderr")
        # temporary copy of the query with a get-model command appended
        with open(qpath, "rb") as fi, open(qrun, "wb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 22)
            fo.write(b"\n(get-model)\n")
        cmd = self.command(cfg, qrun)
        calib = None
        if record and not self.a.no_calibration:
            calib = self.calibrate(cpu, qid, cfg, rep)
        m, discarded = self.run_guarded(cmd, timeout, cpu, op, ep, "%s %s r%d" % (qid, cfg, rep), retry=record)
        started = m["started"]
        os.remove(qrun)
        if m["interrupted"]:
            for pth in (op, ep):
                try:
                    os.remove(pth)
                except OSError:
                    pass
            return None
        first, has_err, oom = scan_outputs(op, ep)
        mi = memout_inferred(m, self.a.mem_mib)
        status = classify(first, has_err, oom, m["killed_timeout"], m["rc"], mi)
        status_orig = classify(first, has_err, oom, m["killed_timeout"], m["rc"], False)
        mc = "na"
        if status == "sat":
            mc = self.model_check(qpath, read_text(op))
        raw_path = os.path.join(raw_dir, tag + ".out")
        with open(raw_path, "w") as f:
            f.write("# cmd: %s\n# query: %s\n# exit: %s\n# timeout_s: %g\n# mem_mib: %d\n# killed_timeout: %s\n"
                    "# wall_s: %.4f\n# cpu_s: %.4f\n# vmhwm_kb: %s\n# vmpeak_kb: %s\n# last_rss_kb: %s\n"
                    "# ru_maxrss_kb: %s\n# external_kill: %s\n# external_oom: %s\n# memout_inferred: %s\n"
                    "# cpu_pin: %s\n# seed: %d\n# model_check: %s\n# discarded_low_cpu_attempts: %d\n"
                    "# clock_gap_s: %.3f\n# calibration_loop_s: %s\n# --- stdout\n"
                    % (" ".join(cmd), qpath, m["rc"], timeout, self.a.mem_mib, m["killed_timeout"], m["wall"],
                       m["cpu"], m["vmhwm_kb"], m["vmpeak_kb"], m["last_rss_kb"], m["ru_maxrss_kb"],
                       m["external_kill"], m["external_oom"], mi, cpu, SEED, mc, discarded, m["clock_gap"],
                       ("%.6f" % calib if calib is not None else "na")))
            if not self.a.no_raw:
                with open(op, "r", errors="replace") as s:
                    shutil.copyfileobj(s, f, 1 << 20)
                f.write("\n# --- stderr\n")
                with open(ep, "r", errors="replace") as s:
                    shutil.copyfileobj(s, f, 1 << 20)
        os.remove(op)
        os.remove(ep)
        q = self.meta.get(qid, {})
        rss_kb = m["vmhwm_kb"] or m["ru_maxrss_kb"]
        row = dict(query_id=qid, tier=q.get("tier", ""), circuit=q.get("circuit", ""),
                   n_constraints=q.get("n_constraints", ""), n_outputs=q.get("n_outputs", ""),
                   free_output=q.get("free_output", ""), config=cfg, rep=rep, status=status,
                   wall_s="%.4f" % m["wall"], cpu_s="%.4f" % m["cpu"], max_rss_mb="%.1f" % (rss_kb / 1024.0),
                   peak_vm_mb="%.1f" % (m["vmpeak_kb"] / 1024.0), last_rss_mb="%.1f" % (m["last_rss_kb"] / 1024.0),
                   exit_code=m["rc"], signal=(str(-m["rc"]) if m["rc"] is not None and m["rc"] < 0 else ""),
                   status_orig=status_orig, memout_inferred=str(mi), external_kill=str(m["external_kill"]),
                   stdout_first_line=first[:200], model_check=mc, timeout_s="%g" % timeout,
                   mem_mib=self.a.mem_mib, cpu_pin=("" if cpu is None else cpu), order=order_txt, host=self.host,
                   started_at=started)
        row = {k: str(v) for k, v in row.items()}
        if record:
            with self.lock:
                self._w.writerow(row)
                self._fh.flush()
                self.rows[(qid, cfg, rep)] = row
                self.n_done_now += 1
                periodic = (self.n_done_now % 20 == 0)
            if periodic:
                save_info(self)
            extra = ""
            if status == "sat":
                extra = " model=%s" % mc
            log("%s %-20s r%d %-8s %8.2fs rss=%sMiB%s" % (qid, cfg, rep, status, m["wall"], row["max_rss_mb"], extra))
            if mc.startswith("invalid") or mc.startswith("error") or mc.startswith("incomplete") or mc == "no_model":
                self.anomaly("model_check", "%s %s r%d: sat with model check '%s'" % (qid, cfg, rep, mc))
            if m["external_kill"]:
                self.anomaly("external_kill", "%s %s r%d: killed from outside (oom counter rose: %s)"
                             % (qid, cfg, rep, m["external_oom"]))
            if status == "other":
                self.anomaly("status_other", "%s %s r%d: unclassified output %r" % (qid, cfg, rep, first[:80]))
        return row

    def calibrate(self, cpu, qid="", cfg="", rep=0, record=True):
        """Run the calibration probe on this CPU -> best loop time in seconds, or None if it could not be taken."""
        d = os.path.join(self.work, "calib")
        os.makedirs(d, exist_ok=True)
        stem = os.path.join(d, "%d.%d" % (os.getpid(), threading.get_ident()))
        op, ep = stem + ".out", stem + ".err"
        val, wall = None, 0.0
        try:
            m = run_one([sys.executable, "-I", "-S", "-c", CALIB_CODE], 60.0, self.a.mem_mib, cpu, op, ep)
            wall = m["wall"]
            f = read_text(op).split()
            if not m["interrupted"] and m["rc"] == 0 and len(f) == 2 and f[1] == CALIB_CHECKSUM:
                val = float(f[0])
        except (OSError, ValueError):
            val = None
        for pth in (op, ep):
            try:
                os.remove(pth)
            except OSError:
                pass
        if val is not None and record:
            with self.lock:
                self._cw.writerow({"time_utc": now_iso(), "query_id": qid, "config": cfg, "rep": rep,
                                   "cpu_pin": ("" if cpu is None else cpu), "loop_s": "%.6f" % val,
                                   "proc_wall_s": "%.4f" % wall})
                self._cfh.flush()
        return val

    def run_guarded(self, cmd, timeout, cpu, op, ep, label, retry=True):
        """run_one, repeated when the wall-clock limit stopped a run that did not really have its CPU.
        -> (measurement of the attempt that counts, number of discarded attempts)"""
        discarded = 0
        while True:
            started = now_iso()
            m = run_one(cmd, timeout, self.a.mem_mib, cpu, op, ep)
            m["started"] = started
            if m["interrupted"]:
                return m, discarded
            if abs(m["clock_gap"]) > CLOCK_JUMP_S:
                self.anomaly("clock_jump", "%s: wall clock and monotonic clock drifted %.1f s apart during the run "
                                           "(machine suspended or clock stepped)" % (label, m["clock_gap"]))
            share = cpu_share(m)
            if share is None or share >= LOW_CPU_SHARE:
                return m, discarded
            what = "%s: wall %.1f s, cpu %.1f s (share %.2f)" % (label, m["wall"], m["cpu"], share)
            if not m["killed_timeout"]:
                self.anomaly("low_cpu_share", what + "; the run finished by itself, its time is inflated")
                return m, discarded
            ok = False
            if retry and discarded < LOW_CPU_RETRY_PER_RUN:
                with self.lock:
                    if self.low_cpu_retries < LOW_CPU_RETRY_BUDGET:
                        self.low_cpu_retries += 1
                        ok = True
            if not ok:
                self.anomaly("timeout_low_cpu_kept", what + "; stopped by the wall-clock limit without having had "
                                                            "its CPU, kept as timeout (no retry left)")
                return m, discarded
            discarded += 1
            self.anomaly("timeout_low_cpu_retried", what + "; stopped by the wall-clock limit without having had "
                                                           "its CPU, run repeated (attempt %d)" % (discarded + 1))

    def anomaly(self, kind, text):
        with self.lock:
            self.info.setdefault("anomalies", []).append({"time_utc": now_iso(), "kind": kind, "detail": text})
        log("ANOMALY [%s] %s" % (kind, text))

    # ---- bundles
    def _bundle(self, task):
        qid, rep, cfgs = task
        if STOP.is_set():
            return
        todo = [c for c in cfgs if (qid, c, rep) not in self.rows]
        if not todo:
            return
        order = list(cfgs)
        random.Random("%d:%s:%d" % (SEED, qid, rep)).shuffle(order)
        order_txt = ">".join(order)
        cpu = self._take_cpu()
        try:
            for cfg in order:
                if STOP.is_set():
                    return
                if (qid, cfg, rep) in self.rows:
                    continue
                self.measure(qid, cfg, rep, cpu, order_txt)
            self._cross_check(qid)
        finally:
            self._give_cpu(cpu)

    def _cross_check(self, qid):
        ans = {}
        for (q, cfg, rep), r in list(self.rows.items()):
            if q == qid and r["status"] in ("sat", "unsat"):
                ans.setdefault(r["status"], set()).add("%s/r%d" % (cfg, rep))
        if len(ans) > 1:
            key = "disagree:" + qid
            with self.lock:
                seen = self.info.setdefault("_seen_disagreements", [])
                if key in seen:
                    return
                seen.append(key)
            self.anomaly("sat_unsat_disagreement", "%s: sat by %s, unsat by %s"
                         % (qid, sorted(ans["sat"]), sorted(ans["unsat"])))

    def run_tasks(self, tasks, title):
        tasks = [t for t in tasks if any((t[0], c, t[1]) not in self.rows for c in t[2])]
        n_runs = sum(sum(1 for c in t[2] if (t[0], c, t[1]) not in self.rows) for t in tasks)
        log("== %s: %d runs to do in %d query bundles (jobs=%d; at most %.1f h if every run hit the time limit)"
            % (title, n_runs, len(tasks), self.a.jobs, n_runs * self.a.timeout / 3600.0 / self.a.jobs))
        if not tasks:
            return
        if self.a.jobs == 1:
            for t in tasks:
                if STOP.is_set():
                    break
                self._bundle(t)
        else:
            with ThreadPoolExecutor(max_workers=self.a.jobs) as ex:
                list(ex.map(self._bundle, tasks))
        save_info(self)

    def stage1(self, configs, title, only=None):
        tasks = []
        for q in self.table:
            qid = q["query_id"]
            if only is not None and qid not in only:
                continue
            tasks.append((qid, 1, list(configs)))
        self.run_tasks(tasks, title)

    def stage2(self, configs, title):
        for rep in range(2, self.a.reps + 1):
            tasks = []
            for q in self.table:
                qid = q["query_id"]
                solved = [c for c in configs if self.status(qid, c, 1) in ("sat", "unsat")]
                if solved:
                    tasks.append((qid, rep, solved))
            self.run_tasks(tasks, "%s, run %d (pairs solved in run 1)" % (title, rep))
            if STOP.is_set():
                return

    # ---- ff-certify



    def close(self):
        try:
            self._fh.close()
        except Exception:                                # pragma: no cover
            pass


def save_info(runner_or_none, info=None, out=None):
    if runner_or_none is not None:
        info, out = runner_or_none.info, runner_or_none.out
        with runner_or_none.lock:
            info["progress"] = {"updated_at_utc": now_iso(), "result_rows": len(runner_or_none.rows),
                                "runs_this_invocation": runner_or_none.n_done_now,
                                "seconds_this_invocation": round(time.time() - runner_or_none.t_start, 1)}
            data = json.loads(json.dumps({k: v for k, v in info.items() if not k.startswith("_")}))
    else:
        data = {k: v for k, v in info.items() if not k.startswith("_")}
    atomic_write_json(os.path.join(out, INFO_JSON), data)
