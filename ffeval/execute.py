"""One solver process under the experiment's limits, and the rules that turn its outcome into a status."""
import ctypes
import math
import os
import resource
import signal
import subprocess
import threading
import time

from .config import LOW_CPU_MIN_WALL_S
from .util import log

try:
    _LIBC = ctypes.CDLL("libc.so.6", use_errno=True)
except OSError:                                        # pragma: no cover
    _LIBC = None

OOM_PATTERNS = ("out of memory", "std::bad_alloc", "cannot allocate memory", "memory exhausted")


PR_SET_PDEATHSIG = 1


ACTIVE = {}


ACTIVE_LOCK = threading.RLock()


STOP = threading.Event()


def vm_stat(pid):
    hwm = peak = rss = None
    try:
        with open("/proc/%d/status" % pid) as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    hwm = int(line.split()[1])
                elif line.startswith("VmPeak:"):
                    peak = int(line.split()[1])
                elif line.startswith("VmRSS:"):
                    rss = int(line.split()[1])
    except (OSError, IOError, ValueError, IndexError):
        return None, None, None
    return hwm, peak, rss


def oom_kill_count():
    for cand in ("/sys/fs/cgroup/memory.events", "/sys/fs/cgroup/memory/memory.oom_control"):
        try:
            with open(cand) as f:
                for line in f:
                    if line.startswith("oom_kill "):
                        return int(line.split()[1])
        except (OSError, IOError, ValueError):
            pass
    return None


def run_one(cmd, timeout_s, mem_mib, cpu_pin, out_path, err_path):
    """Run cmd with the limits; -> dict(killed_timeout, rc, wall, cpu, vmhwm_kb, vmpeak_kb, last_rss_kb,
    ru_maxrss_kb, external_kill, external_oom)."""
    cpu_lim = int(math.ceil(timeout_s)) + 5

    def preexec():
        os.setsid()
        if _LIBC is not None:
            _LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
        if mem_mib:
            b = mem_mib * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (b, b))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_lim, cpu_lim + 5))
        try:
            # No core dump of a multi-GiB solver. A soft limit of 0 is not enough: the kernel ignores it when
            # core_pattern pipes dumps to a program (WSL, apport, systemd-coredump); 1 makes it skip the dump.
            hard = resource.getrlimit(resource.RLIMIT_CORE)[1]
            if hard == resource.RLIM_INFINITY or hard >= 1:
                resource.setrlimit(resource.RLIMIT_CORE, (1, hard))
        except (ValueError, OSError):
            pass
        if cpu_pin is not None:
            os.sched_setaffinity(0, {cpu_pin})

    oom0 = oom_kill_count()
    with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
        t0 = time.monotonic()
        rt0 = time.time()
        p = subprocess.Popen(cmd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, preexec_fn=preexec)
        with ACTIVE_LOCK:
            ACTIVE[p.pid] = True
        killed_timeout = False
        hwm = vpeak = last_rss = 0
        deadline = t0 + timeout_s
        ru = None
        status = 0
        while True:
            pid, st, r = os.wait4(p.pid, os.WNOHANG)
            if pid != 0:
                status, ru = st, r
                break
            h, vp, rs = vm_stat(p.pid)
            if h:
                hwm = max(hwm, h)
            if vp:
                vpeak = max(vpeak, vp)
            if rs:
                last_rss = rs
            if time.monotonic() >= deadline or STOP.is_set():
                killed_timeout = not STOP.is_set()
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                _, status, ru = os.wait4(p.pid, 0)
                break
            time.sleep(0.005)
        wall = time.monotonic() - t0
        clock_gap = (time.time() - rt0) - wall         # far from 0: the clocks jumped (suspend/resume, clock step)
        if os.WIFSIGNALED(status):
            rc = -os.WTERMSIG(status)
        elif os.WIFEXITED(status):
            rc = os.WEXITSTATUS(status)
        else:
            rc = None
        p.returncode = rc
        try:
            os.killpg(p.pid, signal.SIGKILL)          # reap leftover descendants of the group
        except (ProcessLookupError, PermissionError):
            pass
        with ACTIVE_LOCK:
            ACTIVE.pop(p.pid, None)
    oom1 = oom_kill_count()
    external_kill = (not killed_timeout and not STOP.is_set() and rc == -signal.SIGKILL)
    ext_oom = bool(external_kill and oom0 is not None and oom1 is not None and oom1 > oom0)
    cpu = (ru.ru_utime + ru.ru_stime) if ru else float("nan")
    return dict(killed_timeout=killed_timeout, rc=rc, wall=wall, cpu=cpu, vmhwm_kb=hwm, vmpeak_kb=vpeak,
                last_rss_kb=last_rss, ru_maxrss_kb=(ru.ru_maxrss if ru else 0), external_kill=external_kill,
                external_oom=ext_oom, interrupted=STOP.is_set(), clock_gap=clock_gap)


def cpu_share(m):
    """CPU time / wall time of a finished run, or None when the run is too short to judge."""
    if m["wall"] < LOW_CPU_MIN_WALL_S or m["cpu"] != m["cpu"]:
        return None
    return m["cpu"] / m["wall"]


def scan_outputs(out_path, err_path):
    first, has_err, oom = "", False, False
    for path in (out_path, err_path):
        with open(path, "r", errors="replace") as f:
            for line in f:
                s = line.strip()
                if path == out_path and not first and s:
                    first = s
                if s.startswith("(error"):
                    has_err = True
                low = s.lower()
                if any(pat in low for pat in OOM_PATTERNS):
                    oom = True
    return first, has_err, oom


def memout_inferred(m, mem_mib):
    """Signal death not sent by this runner while the solver was at its memory limit (cvc5 can abort with
    'double free or corruption' instead of an out-of-memory message when RLIMIT_AS is hit)."""
    if not mem_mib or m["killed_timeout"] or m["rc"] is None or m["rc"] >= 0:
        return False
    return max(m["vmhwm_kb"] or 0, m["vmpeak_kb"] or 0) >= 0.9 * mem_mib * 1024


def classify(first, has_err, oom, killed_timeout, rc, mem_inferred):
    if killed_timeout:
        return "timeout"
    if oom or mem_inferred:
        return "memout"
    if first in ("sat", "unsat", "unknown"):
        return first
    if has_err:
        return "error"
    if rc is not None and rc < 0:
        return "crash"
    return "other"


def terminate_all(signum, _frame):
    STOP.set()
    with ACTIVE_LOCK:
        pids = list(ACTIVE)
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        log("signal %d received: stopping (finished runs are saved; run the same command again to resume)" % signum)
    except Exception:                                   # pragma: no cover
        pass
