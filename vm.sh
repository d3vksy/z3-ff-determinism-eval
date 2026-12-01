#!/bin/bash
# vm.sh -- helper for the cloud VM (Ubuntu 22.04/24.04, x86-64). Run it from the repository root, in this order:
#   bash vm.sh setup     packages (unzip, build tools)
#   bash vm.sh check     machine facts + self-test (no measurement)
#   bash vm.sh yices     build Yices 2 with MCSat from source -> ./yices/bin/yices-smt2, then a smoke test
#   bash vm.sh qed2      download the CAV'24 artifact, list its folders, extract the QED2 family -> ./qed2/
#   bash vm.sh trial     short trial of every experiment (10 queries), prints figures to compare speed
#   bash vm.sh start     full chain in the background: main -> z541 -> suite(qed2) -> mem16 -> yices
#   bash vm.sh status    progress
#   bash vm.sh stop      stop cleanly (finished runs are kept; 'start' again resumes)
#   bash vm.sh pack      results -> results_<date>.tar.gz with SHA256SUMS
# Settings (environment variables): JOBS (default auto = one core left for the runner),
#   STEPS (default "main z541 suite mem16 yices"), YICES_TAG (default yices-2.8.0), LIBPOLY_TAG (default v0.2.1)
set -u
cd "$(dirname "$0")" || exit 1
HERE=$(pwd)
JOBS=${JOBS:-auto}
STEPS=${STEPS:-"main z541 suite mem16 yices"}
YICES_TAG=${YICES_TAG:-yices-2.8.0}
LIBPOLY_TAG=${LIBPOLY_TAG:-v0.2.1}
ZENODO_RECORD=10917330
YBIN="$HERE/yices/bin/yices-smt2"
say() { echo "[vm] $*"; }
die() { echo "[vm] STOP: $*" >&2; exit 1; }

need_files() {
  for f in ffeval/cli.py data/queries.csv data/r1cs_bundle.tar.gz; do
    [ -f "$f" ] || die "$f is missing in $HERE (run this script from the repository root)"
  done
  echo "0f310c3f943e2af27a47f55c129013cc70579ee13e8a3b5f0783f8b1ecc1e4fa  data/r1cs_bundle.tar.gz" | sha256sum -c --quiet \
    || die "data/r1cs_bundle.tar.gz is not the 170-query bundle"
}

case "${1:-}" in
setup)
  [ "${CLOUD_SHELL:-}" = "true" ] && die "this is Cloud Shell, not the VM. Connect first: gcloud compute ssh <vm-name> --zone=<zone>"
  sudo apt-get update -q && sudo apt-get install -y -q unzip curl git build-essential autoconf gperf \
    libgmp-dev cmake python3 || die "apt-get failed"
  sudo apt-get install -y -q libcudd-dev || say "no libcudd-dev package: 'vm.sh yices' will build CUDD from source"
  say "swap: $(swapon --show | wc -l) line(s) (0 = none)"; say "setup done"
  ;;
check)
  need_files
  say "CPUs: $(nproc) | threads per core: $(lscpu | awk -F: '/Thread\(s\) per core/{gsub(/ /,"",$2);print $2}') | model: $(lscpu | awk -F: '/Model name/{sub(/^ +/,"",$2);print $2}')"
  say "memory: $(awk '/MemTotal/{printf "%.1f GiB", $2/1048576}' /proc/meminfo) | swap: $(awk '/SwapTotal/{print $2}' /proc/meminfo) kB"
  [ "$(lscpu | awk -F: '/Thread\(s\) per core/{gsub(/ /,"",$2);print $2}')" = "1" ] \
    || say "WARNING: SMT is on (2 threads per core). Create the VM with --threads-per-core=1"
  python3 -m ffeval check --jobs "$JOBS"
  ;;
yices)
  P="$HERE/yices"; mkdir -p "$P/src" && cd "$P/src" || exit 1
  [ -d libpoly ] || git clone -q --depth 1 --branch "$LIBPOLY_TAG" https://github.com/SRI-CSL/libpoly || die "libpoly clone"
  (cd libpoly && mkdir -p build && cd build && cmake .. -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P" \
     -DLIBPOLY_BUILD_PYTHON_API=OFF >/dev/null && make -j"$(nproc)" >/dev/null && make install >/dev/null) || die "libpoly build"
  if [ ! -f /usr/include/cudd.h ] && [ ! -f "$P/include/cudd.h" ]; then    # no distribution package: build CUDD 3.0.0
    [ -d cudd ] || git clone -q --depth 1 --branch cudd-3.0.0 https://github.com/ivmai/cudd || die "cudd clone"
    (cd cudd && touch aclocal.m4 configure Makefile.in config.h.in && ./configure --prefix="$P" --enable-shared=no \
       CFLAGS="-fPIC -O2" >/dev/null && make -j"$(nproc)" >/dev/null && make install >/dev/null) || die "cudd build"
    say "cudd 3.0.0 built from source ($(git -C cudd rev-parse --short HEAD))"
  fi
  [ -d yices2 ] || git clone -q --depth 1 --branch "$YICES_TAG" https://github.com/SRI-CSL/yices2 || die "yices clone"
  (cd yices2 && autoconf && ./configure --enable-mcsat --prefix="$P" CPPFLAGS="-I$P/include" \
     LDFLAGS="-L$P/lib -Wl,-rpath,$P/lib" >/dev/null && make -j"$(nproc)" >/dev/null && make install >/dev/null) || die "yices build"
  [ -x "$YBIN" ] || die "no $YBIN after the build"
  say "built: $("$YBIN" --version | head -3 | tr '\n' ' ')"
  say "libpoly $LIBPOLY_TAG $(git -C libpoly rev-parse --short HEAD) | yices $YICES_TAG $(git -C yices2 rev-parse --short HEAD)"
  T=$(mktemp -d); p=21888242871839275222246405745257275088548364400416034343698204186575808495617
  printf '(set-logic QF_FFA)\n(define-sort F () (_ FiniteField %s))\n(declare-const x F)\n(declare-const y F)\n(assert (= (ff.mul x x) y))\n(assert (= y (as ff4 F)))\n(check-sat)\n(get-model)\n' "$p" > "$T/sat.smt2"
  printf '(set-logic QF_FFA)\n(define-sort F () (_ FiniteField %s))\n(declare-const x F)\n(declare-const a F)\n(declare-const b F)\n(assert (= (ff.mul x x) a))\n(assert (= (ff.mul x x) b))\n(assert (or (not (= a b)) false))\n(check-sat)\n' "$p" > "$T/unsat.smt2"
  say "smoke test sat   -> $("$YBIN" "$T/sat.smt2" 2>&1 | tr '\n' ' ' | cut -c1-200)"
  say "smoke test unsat -> $("$YBIN" "$T/unsat.smt2" 2>&1 | head -1)"
  ;;
qed2)
  mkdir -p dl && python3 - "$ZENODO_RECORD" <<'PY' || die "Zenodo download failed"
import json, os, sys, urllib.request, hashlib
rec = sys.argv[1]
meta = json.load(urllib.request.urlopen("https://zenodo.org/api/records/%s" % rec, timeout=60))
print("[vm] record:", meta["metadata"]["title"], "| version", meta["metadata"].get("version"), "| license",
      (meta["metadata"].get("license") or {}).get("id"))
with open("dl/zenodo_%s.json" % rec, "w") as f:
    json.dump(meta, f, indent=1)
for fi in meta["files"]:
    name, size, url = fi["key"], fi["size"], fi["links"]["self"]
    print("[vm] file:", name, size, fi.get("checksum"))
    dest = os.path.join("dl", name)
    if not (os.path.exists(dest) and os.path.getsize(dest) == size):
        urllib.request.urlretrieve(url, dest)
    h = hashlib.md5() if (fi.get("checksum") or "").startswith("md5:") else None
    if h:
        with open(dest, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        if h.hexdigest() != fi["checksum"][4:]:
            sys.exit("checksum mismatch for " + name)
PY
  Z=$(ls -S dl/*.zip 2>/dev/null | head -1); [ -n "$Z" ] || die "no zip in ./dl (see the file list above)"
  say "archive: $Z ($(sha256sum "$Z" | cut -c1-64))"
  unzip -Z1 "$Z" | grep '\.smt2$' > dl/smt2_list.txt
  say ".smt2 files in the archive: $(wc -l < dl/smt2_list.txt). Folders (files per folder):"
  awk -F/ '{NF--; print}' OFS=/ dl/smt2_list.txt | sort | uniq -c | sort -k2 | head -60
  # the QED2 family of the paper is the folder "picus" of the artifact (101 files, two of them identical)
  QDIR=experiments/benchmarks/smt2/picus
  n=$(grep -c "^$QDIR/" dl/smt2_list.txt); say "files under $QDIR: $n"
  [ "$n" -gt 0 ] || die "no file under $QDIR; pick the folder by hand from the list above and extract it into ./qed2"
  rm -rf qed2 && mkdir qed2 && unzip -q "$Z" "$QDIR/*" -d qed2 || die "unzip"
  say "extracted $(find qed2 -name '*.smt2' | wc -l) files into ./qed2"
  f=$(find qed2 -name '*.smt2' | head -1); say "first lines of $f:"; head -c 600 "$f"; echo
  ;;
trial)
  need_files
  ONLY=af87d2a4,9e79ca57,2f7ea87f,ae17bd3f,d071bdaa,110f4015,f98f1d65,76d303c2,1e234da7,3e66a308
  C="--work trial_work --out trial_out --jobs $JOBS"
  python3 -m ffeval main $C --only "$ONLY" || die "main trial"
  python3 -m ffeval z541 $C --only "$ONLY" || die "z541 trial"
  python3 -m ffeval mem16 $C || die "mem16 trial"
  [ -d qed2 ] && { python3 -m ffeval suite $C --suite-dir qed2 --suite-name qed2 --limit 5 || die "suite trial"; }
  [ -x "$YBIN" ] && { python3 -m ffeval yices $C --yices-bin "$YBIN" || die "yices trial"; }
  python3 - <<'PY'
import csv
# reference wall times (s) of solved runs in the KCSE run on the Windows/WSL machine (slow state), run-1 values
rows = [r for r in csv.DictReader(open("trial_out/main/results.csv"))]
to = [float(r["cpu_s"]) / float(r["wall_s"]) for r in rows if r["status"] == "timeout"]
print("[vm] trial rows:", len(rows), "| timeouts:", len(to), "| cpu/wall of timeouts min %.4f" % min(to) if to else "")
for r in rows:
    if r["status"] in ("sat", "unsat") and float(r["wall_s"]) >= 5:
        print("[vm] long solved run:", r["query_id"], r["config"], "rep", r["rep"], r["wall_s"], "s")
PY
  say "reference (KCSE run, Windows/WSL): f98f1d65 cvc5ff_gb took 154.3 s in the slow state and 62.7 s in the fast state"
  say "trial done. Check the lines above (and trial_out/) before 'start'."
  ;;
chain)
  need_files
  for s in $STEPS; do
    say "=== step $s $(date -u +%FT%TZ)"
    case "$s" in
      main)  python3 -m ffeval main --jobs "$JOBS" ;;
      z541)  python3 -m ffeval z541 --jobs "$JOBS" ;;
      suite) [ -d qed2 ] || die "./qed2 is missing (run: bash vm.sh qed2)"
             python3 -m ffeval suite --suite-dir qed2 --suite-name qed2 --jobs "$JOBS" ;;
      mem16) python3 -m ffeval mem16 --jobs "$JOBS" ;;
      yices) [ -x "$YBIN" ] || die "$YBIN is missing (run: bash vm.sh yices)"
             python3 -m ffeval yices --yices-bin "$YBIN" --jobs "$JOBS" ;;
      *) die "unknown step $s" ;;
    esac
    rc=$?; [ $rc -eq 0 ] || die "step $s ended with code $rc"
  done
  say "=== CHAIN DONE $(date -u +%FT%TZ)"
  ;;
start)
  need_files
  pgrep -f "vm.sh chain" >/dev/null && die "the chain is already running"
  nohup bash "$0" chain >> chain.log 2>&1 &
  say "started in the background (pid $!). Log: $HERE/chain.log . You can close the browser window."
  ;;
status)
  tail -n 4 chain.log 2>/dev/null
  python3 -m ffeval status 2>/dev/null
  pgrep -f "vm.sh chain" >/dev/null && say "chain: RUNNING" || say "chain: not running"
  say "uptime: $(uptime -p)"
  ;;
stop)
  pkill -f "vm.sh chain"; [ -f work/.lock ] && kill -TERM "$(cat work/.lock)" 2>/dev/null
  sleep 3; say "stopped. 'bash vm.sh start' resumes."
  ;;
pack)
  D=results_$(date -u +%Y%m%d)
  rm -rf "$D" && mkdir "$D" && cp -r out/. "$D"/ 2>/dev/null
  cp chain.log dl/zenodo_*.json dl/smt2_list.txt "$D"/ 2>/dev/null
  (lscpu; echo; cat /proc/meminfo | head -5; echo; uname -a; cat /etc/os-release) > "$D/vm_facts.txt"
  (cd "$D" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
  tar czf "$D.tar.gz" "$D" && say "packed: $HERE/$D.tar.gz ($(du -h "$D.tar.gz" | cut -f1)), sha256 $(sha256sum "$D.tar.gz" | cut -c1-64)"
  ;;
*)
  sed -n '2,13p' "$0"
  ;;
esac
