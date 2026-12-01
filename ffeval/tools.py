"""Download the pinned solver binaries and verify their SHA-256."""
import hashlib
import json
import os
import re
import shutil
import tarfile
import time
import zipfile

try:
    import urllib.request as urlreq
except ImportError:                                    # pragma: no cover
    urlreq = None

from .config import (CHECKER_MEMBER, CHECKER_SHA, CVC5_URL, CVC5_VERSION_RE, CVC5_ZIP, PYPI_JSON, VERSION, 
                     Z3_BIN_MEMBER, Z3_EXTRA, Z3_SDIST, Z3_VERSION_LINE, Z3_WHEEL)
from .machine import arch_key
from .util import Fatal, log, run_capture, sha256_file

def download(url, dest, expect_sha, what):
    """Download with retries unless dest already has the expected hash."""
    if os.path.exists(dest) and sha256_file(dest) == expect_sha:
        return
    if urlreq is None:
        raise Fatal("urllib is not available; place %s at %s" % (what, dest))
    last = None
    for attempt in range(1, 5):
        try:
            log("download %s (attempt %d): %s" % (what, attempt, url))
            req = urlreq.Request(url, headers={"User-Agent": "ffeval/%s" % VERSION})
            tmp = dest + ".part"
            with urlreq.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            got = sha256_file(tmp)
            if got != expect_sha:
                os.remove(tmp)
                raise Fatal("%s: SHA-256 mismatch (got %s, expected %s)" % (what, got, expect_sha))
            os.replace(tmp, dest)
            return
        except Fatal:
            raise
        except Exception as e:                          # network errors
            last = e
            log("  download failed: %s" % (str(e)[:200],))
            time.sleep(5 * attempt)
    for tool in (["curl", "-fsSL", "--retry", "3", "--max-time", "1800", "-o", dest + ".part", url],
                 ["wget", "-q", "-O", dest + ".part", url]):
        if shutil.which(tool[0]):
            log("trying %s for %s" % (tool[0], what))
            rc, out = run_capture(tool, 2000)
            if rc == 0 and os.path.exists(dest + ".part") and sha256_file(dest + ".part") == expect_sha:
                os.replace(dest + ".part", dest)
                return
            log("  %s failed (rc=%s) %s" % (tool[0], rc, out.strip()[:200]))
    raise Fatal("could not download %s from %s (%s). Download it by hand, put it at %s and run again."
                % (what, url, last, dest))


def setup_tools(args, work, info):
    arch = arch_key()
    dl = os.path.join(work, "downloads")
    tools = os.path.join(work, "tools")
    os.makedirs(dl, exist_ok=True)
    os.makedirs(tools, exist_ok=True)
    rec = {}
    # ---- Z3
    if args.z3_bin:
        z3 = os.path.abspath(args.z3_bin)
        rec["z3"] = {"source": "user-supplied --z3-bin", "path": z3}
    else:
        if arch not in Z3_WHEEL:
            raise Fatal("no pinned Z3 wheel for architecture %s; build Z3 5.3.3 yourself and pass --z3-bin" % arch)
        fname, wsha, bsha = Z3_WHEEL[arch]
        wheel = os.path.join(dl, fname)
        z3 = os.path.join(tools, "z3-5.3.3")
        if not (os.path.exists(z3) and sha256_file(z3) == bsha):
            if not (os.path.exists(wheel) and sha256_file(wheel) == wsha):
                url = None
                try:
                    req = urlreq.Request(PYPI_JSON, headers={"User-Agent": "ffeval/%s" % VERSION})
                    with urlreq.urlopen(req, timeout=60) as r:
                        meta = json.loads(r.read().decode("utf-8"))
                    for u in meta.get("urls", []):
                        if u.get("filename") == fname:
                            url = u["url"]
                except Exception as e:
                    raise Fatal("cannot reach PyPI (%s). Download %s by hand, put it at %s and run again."
                                % (e, fname, wheel))
                if not url:
                    raise Fatal("PyPI has no file named %s" % fname)
                download(url, wheel, wsha, "Z3 5.3.3 wheel")
            with zipfile.ZipFile(wheel) as z, open(z3 + ".tmp", "wb") as f:
                f.write(z.read(Z3_BIN_MEMBER))
            os.chmod(z3 + ".tmp", 0o755)
            os.replace(z3 + ".tmp", z3)
        rec["z3"] = {"source": "PyPI z3-solver 5.3.3.0 wheel", "wheel": fname, "wheel_sha256": wsha, "path": z3,
                     "expected_binary_sha256": bsha}
    rc, out = run_capture([z3, "--version"], 30)
    rec["z3"]["binary_sha256"] = sha256_file(z3) if os.path.exists(z3) else ""
    if rec["z3"].get("expected_binary_sha256") and rec["z3"]["binary_sha256"] != rec["z3"]["expected_binary_sha256"]:
        raise Fatal("Z3 binary hash differs from the pinned one")
    rec["z3"]["version_output"] = out.strip()
    if rc != 0 or Z3_VERSION_LINE not in out:
        raise Fatal("Z3 does not start or reports another version (rc=%s): %s\n"
                    "If this is an ARM machine with glibc older than 2.38 the wheel binary cannot run; "
                    "build Z3 5.3.3 yourself and pass --z3-bin." % (rc, out.strip()[:300]))
    # ---- cvc5
    if args.cvc5_bin:
        cvc5 = os.path.abspath(args.cvc5_bin)
        rec["cvc5"] = {"source": "user-supplied --cvc5-bin", "path": cvc5}
    else:
        if arch not in CVC5_ZIP:
            raise Fatal("no pinned cvc5 release binary for architecture %s; pass --cvc5-bin" % arch)
        fname, zsha, member, bsha = CVC5_ZIP[arch]
        zp = os.path.join(dl, fname)
        cvc5 = os.path.join(tools, "cvc5-1.4.2")
        if not (os.path.exists(cvc5) and sha256_file(cvc5) == bsha):
            download(CVC5_URL + fname, zp, zsha, "cvc5 1.4.2 GPL static binary")
            with zipfile.ZipFile(zp) as z, open(cvc5 + ".tmp", "wb") as f:
                f.write(z.read(member))
            os.chmod(cvc5 + ".tmp", 0o755)
            os.replace(cvc5 + ".tmp", cvc5)
        rec["cvc5"] = {"source": "cvc5 1.4.2 official release (GPL, static, CoCoA)", "zip": fname, "zip_sha256": zsha,
                       "path": cvc5, "expected_binary_sha256": bsha}
    rc, out = run_capture([cvc5, "--version"], 30)
    rec["cvc5"]["binary_sha256"] = sha256_file(cvc5) if os.path.exists(cvc5) else ""
    if rec["cvc5"].get("expected_binary_sha256") and rec["cvc5"]["binary_sha256"] != rec["cvc5"]["expected_binary_sha256"]:
        raise Fatal("cvc5 binary hash differs from the pinned one")
    rec["cvc5"]["version_output"] = out.strip().splitlines()[:4]
    if rc != 0 or not CVC5_VERSION_RE.search(out):
        raise Fatal("cvc5 does not start or is not version 1.4.2 (rc=%s): %s" % (rc, out.strip()[:300]))
    rc, cfg = run_capture([cvc5, "--show-config"], 30)
    cocoa = [l.strip() for l in cfg.splitlines() if "cocoa" in l.lower()]
    rec["cvc5"]["show_config_cocoa"] = cocoa
    if not any(re.search(r"\byes\b", l) for l in cocoa):
        raise Fatal("this cvc5 was built without CoCoA (finite fields unavailable): %s" % cocoa)
    # ---- certificate checker
    sd_name, sd_sha = Z3_SDIST
    checker = os.path.join(tools, "ff_certificate.py")
    if not (os.path.exists(checker) and sha256_file(checker) == CHECKER_SHA):
        sd = os.path.join(dl, sd_name)
        if not (os.path.exists(sd) and sha256_file(sd) == sd_sha):
            url = None
            try:
                req = urlreq.Request(PYPI_JSON, headers={"User-Agent": "ffeval/%s" % VERSION})
                with urlreq.urlopen(req, timeout=60) as r:
                    meta = json.loads(r.read().decode("utf-8"))
                for u in meta.get("urls", []):
                    if u.get("filename") == sd_name:
                        url = u["url"]
            except Exception as e:
                raise Fatal("cannot reach PyPI (%s). Download %s by hand, put it at %s and run again."
                            % (e, sd_name, sd))
            download(url, sd, sd_sha, "Z3 5.3.3 source distribution (certificate checker)")
        with tarfile.open(sd, "r:gz") as t:
            data = t.extractfile(CHECKER_MEMBER).read()
        if hashlib.sha256(data).hexdigest() != CHECKER_SHA:
            raise Fatal("certificate checker hash mismatch")
        with open(checker, "wb") as f:
            f.write(data)
    rec["ff_certificate_checker"] = {"source": "Z3 5.3.3 sdist core/scripts/ff_certificate.py", "path": checker,
                                     "sha256": CHECKER_SHA}
    info["tools"] = rec
    return {"z3": z3, "cvc5": cvc5}, checker


def setup_z3_extra(solver, work, info):
    """Another pinned Z3 release (config.Z3_EXTRA), taken out of its PyPI wheel. -> path of the binary"""
    if arch_key() != "x86_64":
        raise Fatal("the additional Z3 releases are pinned for x86-64 only")
    version, fname, wsha, bsha = Z3_EXTRA[solver]
    dl, tools = os.path.join(work, "downloads"), os.path.join(work, "tools")
    os.makedirs(dl, exist_ok=True)
    os.makedirs(tools, exist_ok=True)
    wheel, z3 = os.path.join(dl, fname), os.path.join(tools, "z3-" + version)
    if not (os.path.exists(z3) and sha256_file(z3) == bsha):
        if not (os.path.exists(wheel) and sha256_file(wheel) == wsha):
            req = urlreq.Request("https://pypi.org/pypi/z3-solver/%s.0/json" % version,
                                 headers={"User-Agent": "ffeval/%s" % VERSION})
            with urlreq.urlopen(req, timeout=60) as r:
                meta = json.loads(r.read().decode("utf-8"))
            url = [u["url"] for u in meta.get("urls", []) if u.get("filename") == fname]
            if not url:
                raise Fatal("PyPI has no file named %s" % fname)
            download(url[0], wheel, wsha, "Z3 %s wheel" % version)
        with zipfile.ZipFile(wheel) as z, open(z3 + ".tmp", "wb") as f:
            f.write(z.read("z3_solver-%s.0.data/data/bin/z3" % version))
        os.chmod(z3 + ".tmp", 0o755)
        os.replace(z3 + ".tmp", z3)
    got = sha256_file(z3)
    if got != bsha:
        raise Fatal("Z3 %s binary hash differs from the pinned one" % version)
    rc, out = run_capture([z3, "--version"], 30)
    if rc != 0 or ("Z3 version %s - 64 bit" % version) not in out:
        raise Fatal("Z3 %s does not start or reports another version: %s" % (version, out.strip()[:200]))
    info["tools"][solver] = {"source": "PyPI z3-solver %s.0 wheel" % version, "wheel": fname, "wheel_sha256": wsha,
                             "path": z3, "binary_sha256": got, "version_output": out.strip()}
    return z3


def setup_yices(path, info):
    if not path or not os.path.isfile(path):
        raise Fatal("--yices-bin: give the path of a yices-smt2 binary built with MCSat (see vm.sh yices)")
    path = os.path.abspath(path)
    rc, out = run_capture([path, "--version"], 30)
    if rc != 0 or "Yices" not in out:
        raise Fatal("yices-smt2 does not start: %s" % out.strip()[:200])
    info["tools"]["yices"] = {"source": "user-supplied --yices-bin", "path": path,
                              "binary_sha256": sha256_file(path), "version_output": out.strip().splitlines()[:8]}
    if "mcsat" not in out.lower():
        log("WARNING: the yices version text does not mention MCSat; finite fields need an MCSat build")
    return path
