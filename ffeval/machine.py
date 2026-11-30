"""Record of the machine, choice of CPUs and parallel runs, and the checks made before measuring."""
import os
import platform
import re
import resource
import shutil
import socket
import sys

from .config import AUTO_JOBS_CAP
from .util import now_iso, read_text, run_capture

def cpu_topology():
    """-> (cpus allowed, list of one logical CPU per physical core among the allowed ones)"""
    allowed = sorted(os.sched_getaffinity(0))
    cores = {}
    for c in allowed:
        base = "/sys/devices/system/cpu/cpu%d/topology/" % c
        key = (read_text(base + "physical_package_id").strip() or "0", read_text(base + "core_id").strip() or str(c))
        cores.setdefault(key, []).append(c)
    one_per_core = sorted(min(v) for v in cores.values())
    return allowed, one_per_core


def rank_cores(freq_by_cpu):
    """freq_by_cpu: {cpu: max frequency in kHz, 0 if unknown}. -> (cores ordered fastest first, fast cores).
    'Fast' = within 10% of the best maximum frequency, so the efficiency cores of a hybrid CPU are left out.
    With no frequency information every core counts as fast. Ties: higher CPU number first (CPU 0 last)."""
    cpus = sorted(freq_by_cpu, key=lambda c: (-freq_by_cpu[c], -c))
    best = max(freq_by_cpu.values()) if freq_by_cpu else 0
    if best <= 0 or any(v <= 0 for v in freq_by_cpu.values()):
        return cpus, list(cpus)
    return cpus, [c for c in cpus if freq_by_cpu[c] >= 0.9 * best]


def core_plan():
    """-> dict(physical=[one logical CPU per core], ordered=[fastest first], fast=[...], freq_khz={cpu: f})"""
    _allowed, one_per_core = cpu_topology()
    freq = {}
    for c in one_per_core:
        v = read_text("/sys/devices/system/cpu/cpu%d/cpufreq/cpuinfo_max_freq" % c).strip()
        freq[c] = int(v) if v.isdigit() else 0
    ordered, fast = rank_cores(freq)
    return {"physical": one_per_core, "ordered": ordered, "fast": fast, "freq_khz": freq}


def auto_jobs(n_fast_cores, avail_bytes, mem_mib, cap=None):
    """Parallel solver runs that are safe: every run may use its whole memory limit at the same time within 90%
    of the memory available now, and one fast core stays free for the system and this runner."""
    cap = AUTO_JOBS_CAP if cap is None else cap
    by_mem = int((0.9 * avail_bytes) // (mem_mib * 1024 * 1024)) if mem_mib else cap
    by_cpu = max(1, n_fast_cores - 1)
    return max(1, min(by_mem, by_cpu, cap)), by_mem, by_cpu


def parallel_capacity(mem_mib):
    plan = core_plan()
    mi = meminfo()
    avail = (mi.get("MemAvailable") or mi.get("MemTotal") or 0) * 1024
    lim = cgroup_mem_limit()
    if lim:
        avail = min(avail, lim)
    n, by_mem, by_cpu = auto_jobs(len(plan["fast"]), avail, mem_mib)
    return {"auto_jobs": n, "limit_by_memory": by_mem, "limit_by_cores": by_cpu, "auto_cap": AUTO_JOBS_CAP,
            "memory_available_gib": round(avail / 2.0 ** 30, 2), "physical_cores": len(plan["physical"]),
            "fast_cores": plan["fast"], "cores_fastest_first": plan["ordered"],
            "cpuinfo_max_freq_khz": {str(k): v for k, v in plan["freq_khz"].items()}}


def cgroup_mem_limit():
    vals = []
    for cand in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        v = read_text(cand).strip()
        if v.isdigit() and int(v) < (1 << 60):
            vals.append(int(v))
    try:
        with open("/proc/self/cgroup") as f:
            for line in f:
                parts = line.strip().split(":", 2)
                if len(parts) == 3:
                    for cand in ("/sys/fs/cgroup%s/memory.max" % parts[2],
                                 "/sys/fs/cgroup/memory%s/memory.limit_in_bytes" % parts[2]):
                        v = read_text(cand).strip()
                        if v.isdigit() and int(v) < (1 << 60):
                            vals.append(int(v))
    except (OSError, IOError):
        pass
    return min(vals) if vals else None


def meminfo():
    d = {}
    for line in read_text("/proc/meminfo").splitlines():
        m = re.match(r"(\w+):\s+(\d+)", line)
        if m:
            d[m.group(1)] = int(m.group(2))
    return d


def host_string():
    model = "?"
    for line in read_text("/proc/cpuinfo").splitlines():
        if line.lower().startswith("model name"):
            model = line.split(":", 1)[1].strip()
            break
    if model == "?":
        rc, out = run_capture(["lscpu"], 10)
        m = re.search(r"^Model name:\s*(.+)$", out, re.M) if rc == 0 else None
        model = m.group(1).strip() if m else platform.machine()
    u = os.uname()
    return "%s|%s|%s" % (u.nodename, model, u.release)


def collect_environment(workdir):
    env = {"recorded_at_utc": now_iso(), "host_string": host_string(), "hostname": socket.gethostname()}
    u = os.uname()
    env["os"] = {"sysname": u.sysname, "kernel_release": u.release, "kernel_version": u.version, "machine": u.machine,
                 "platform": platform.platform(), "libc": " ".join(platform.libc_ver()),
                 "os_release": {}}
    for line in read_text("/etc/os-release").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k in ("NAME", "VERSION", "PRETTY_NAME", "ID", "VERSION_ID"):
                env["os"]["os_release"][k] = v.strip().strip('"')
    env["python"] = {"version": sys.version.replace("\n", " "), "executable": sys.executable,
                     "implementation": platform.python_implementation()}
    # CPU
    cpuinfo = read_text("/proc/cpuinfo")
    first = {}
    packages, core_ids, n_proc = set(), set(), 0
    cur_pkg = "0"
    for line in cpuinfo.splitlines():
        if ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        if k == "processor":
            n_proc += 1
        if k == "physical id":
            cur_pkg = v
            packages.add(v)
        if k == "core id":
            core_ids.add((cur_pkg, v))
        if k not in first:
            first[k] = v
    allowed, one_per_core = cpu_topology()
    flags = (first.get("flags") or first.get("Features") or "").split()
    keep = [f for f in ("avx", "avx2", "avx512f", "bmi2", "adx", "aes", "sse4_2", "ht", "hypervisor", "asimd", "sve")
            if f in flags]
    caches = []
    for i in range(6):
        base = "/sys/devices/system/cpu/cpu0/cache/index%d/" % i
        if os.path.isdir(base):
            caches.append("L%s %s %s" % (read_text(base + "level").strip(), read_text(base + "type").strip(),
                                         read_text(base + "size").strip()))
    rc, lscpu = run_capture(["lscpu"], 10)
    env["cpu"] = {
        "model_name": first.get("model name") or first.get("Model") or "",
        "vendor": first.get("vendor_id") or first.get("CPU implementer") or "",
        "architecture": platform.machine(),
        "logical_cpus": os.cpu_count(),
        "logical_cpus_in_proc_cpuinfo": n_proc,
        "allowed_cpus": allowed,
        "physical_cores_allowed": len(one_per_core),
        "one_logical_cpu_per_core": one_per_core,
        "sockets": len(packages) or None,
        "cores_seen_in_cpuinfo": len(core_ids) or None,
        "mhz_first_cpu": first.get("cpu MHz", ""),
        "bogomips": first.get("bogomips") or first.get("BogoMIPS") or "",
        "cache_cpu0": caches,
        "selected_flags": keep,
        "scaling_governor_cpu0": read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").strip(),
        "cpuinfo_max_freq_khz_cpu0": read_text("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq").strip(),
        "smt_active": read_text("/sys/devices/system/cpu/smt/active").strip(),
        "lscpu": lscpu.strip().splitlines() if rc == 0 else [],
    }
    mi = meminfo()
    env["memory"] = {
        "MemTotal_kB": mi.get("MemTotal"), "MemAvailable_kB": mi.get("MemAvailable"),
        "SwapTotal_kB": mi.get("SwapTotal"), "SwapFree_kB": mi.get("SwapFree"),
        "MemTotal_GiB": round(mi.get("MemTotal", 0) / 1048576.0, 2),
        "MemAvailable_GiB": round(mi.get("MemAvailable", 0) / 1048576.0, 2),
        "cgroup_memory_limit_bytes": cgroup_mem_limit(),
        "transparent_hugepage": read_text("/sys/kernel/mm/transparent_hugepage/enabled").strip(),
        "overcommit_memory": read_text("/proc/sys/vm/overcommit_memory").strip(),
        "cgroup_cpu_max": read_text("/sys/fs/cgroup/cpu.max").strip(),
    }
    rc, virt = run_capture(["systemd-detect-virt"], 10)
    dmi = {}
    for k in ("sys_vendor", "product_name", "chassis_vendor", "bios_vendor"):
        v = read_text("/sys/class/dmi/id/" + k).strip()
        if v:
            dmi[k] = v
    env["virtualization"] = {"systemd_detect_virt": virt.strip() if rc in (0, 1) else "",
                             "hypervisor_flag": "hypervisor" in flags, "dmi": dmi,
                             "sys_hypervisor_type": read_text("/sys/hypervisor/type").strip(),
                             "dockerenv": os.path.exists("/.dockerenv")}
    try:
        du = shutil.disk_usage(workdir)
        env["disk_workdir"] = {"path": os.path.abspath(workdir), "total_GiB": round(du.total / 2.0 ** 30, 1),
                               "free_GiB": round(du.free / 2.0 ** 30, 1)}
    except OSError:
        env["disk_workdir"] = {}
    try:
        env["load_average"] = list(os.getloadavg())
    except OSError:
        env["load_average"] = []
    env["uptime_s"] = read_text("/proc/uptime").split()[0] if read_text("/proc/uptime") else ""
    lim = {}
    for name in ("RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_STACK", "RLIMIT_NOFILE", "RLIMIT_NPROC", "RLIMIT_CORE"):
        try:
            lim[name] = list(resource.getrlimit(getattr(resource, name)))
        except (ValueError, AttributeError):
            pass
    env["rlimits_of_runner"] = lim
    return env


def arch_key():
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("aarch64", "arm64"):
        return "aarch64"
    return m


def in_container():
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


def preflight(args, env):
    fatal, warn = [], []
    if not sys.platform.startswith("linux"):
        fatal.append("this script needs Linux (found %s)" % sys.platform)
    if arch_key() not in ("x86_64", "aarch64"):
        fatal.append("unsupported CPU architecture %s" % platform.machine())
    mem = env.get("memory", {})
    total = (mem.get("MemTotal_kB") or 0) * 1024
    lim = mem.get("cgroup_memory_limit_bytes")
    usable = min(total, lim) if lim else total
    need = args.jobs * args.mem_mib * 1024 * 1024
    if usable and need > 0.9 * usable:
        msg = ("memory: %d job(s) x %d MiB limit = %.1f GiB is more than 90%% of the %.1f GiB this machine offers. "
               "The memory limit of the experiment cannot be applied here."
               % (args.jobs, args.mem_mib, need / 2.0 ** 30, usable / 2.0 ** 30))
        if args.allow_low_memory:
            warn.append(msg + " (--allow-low-memory given: continuing; runs that reach the limit may be killed "
                              "by the kernel and show up as crash)")
        else:
            fatal.append(msg + " Lower --jobs; do not lower the memory limit.")
    disk = env.get("disk_workdir", {}).get("free_GiB")
    if disk is not None and disk < 3:
        fatal.append("less than 3 GiB free disk space in the work directory (%.1f GiB)" % disk)
    elif disk is not None and disk < 8:
        warn.append("only %.1f GiB free disk space; 8 GiB or more is safer" % disk)
    pc = env.get("parallel_capacity", {})
    avail = (pc.get("memory_available_gib") or 0) * 2.0 ** 30
    if not fatal and avail and need > 0.9 * avail:
        warn.append("memory: %d job(s) x %d MiB = %.1f GiB is more than 90%% of the %.1f GiB free right now; other "
                    "programs on this machine are using memory" % (args.jobs, args.mem_mib, need / 2.0 ** 30,
                                                                   avail / 2.0 ** 30))
    cores = env.get("cpu", {}).get("physical_cores_allowed") or 1
    if args.jobs > cores:
        fatal.append("--jobs %d is more than the %d physical cores available" % (args.jobs, cores))
    elif args.jobs == cores and cores > 1:
        warn.append("--jobs equals the number of physical cores; leave one core free for the system if you can")
    if pc.get("fast_cores") and args.jobs > len(pc["fast_cores"]) and args.jobs <= cores:
        warn.append("--jobs %d uses slower cores too (only %d cores are within 10%% of the fastest one); queries "
                    "that land on a slow core get less work done in 300 s" % (args.jobs, len(pc["fast_cores"])))
    la = env.get("load_average") or [0]
    if la and la[0] > 0.5:
        warn.append("load average is %.2f: other programs are running; timing will be noisier" % la[0])
    if (mem.get("SwapTotal_kB") or 0) > 0:
        warn.append("swap is enabled (%.1f GiB); not a problem as long as memory is not exhausted"
                    % (mem["SwapTotal_kB"] / 1048576.0))
    return fatal, warn
