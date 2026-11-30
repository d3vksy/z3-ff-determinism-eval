"""Logging, hashing and small file helpers shared by every module."""
import hashlib
import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone

_PRINT_LOCK = threading.RLock()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_LOG_FH = None


def set_log_file(path):
    """Also append every log line to this file."""
    global _LOG_FH
    _LOG_FH = open(os.path.abspath(path), "a", encoding="utf-8")


def log(msg):
    line = "%s %s\n" % (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg)
    with _PRINT_LOCK:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except (OSError, ValueError):                   # terminal window closed: keep working
            pass
        if _LOG_FH is not None:
            try:
                _LOG_FH.write(line)
                _LOG_FH.flush()
            except (OSError, ValueError):
                pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_text(path, default=""):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except (OSError, IOError):
        return default


def run_capture(cmd, timeout=30):
    """Small helper for tool probes (not for measured runs). -> (rc, stdout+stderr)"""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             universal_newlines=True)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
            return 124, out
        return p.returncode, out
    except (OSError, IOError) as e:
        return 127, str(e)


def atomic_write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, sort_keys=False, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


class Fatal(Exception):
    pass


def _count(it):
    d = {}
    for x in it:
        d[x] = d.get(x, 0) + 1
    return d
