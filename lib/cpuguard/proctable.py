import ctypes
import errno
import glob
import json
import os
import re
import subprocess

from cpuguard import errors, log


PS = "/bin/ps"
LSOF = "/usr/sbin/lsof"
LIBPROC = "/usr/lib/libproc.dylib"
PROC_PIDT_SHORTBSDINFO, SHORTBSDINFO_WORDS, SZOMB = 13, 16, 5
RUSAGE_INFO_V2, RUSAGE_WORDS = 2, 64
RU_USER_TIME, RU_SYSTEM_TIME, RU_FOOTPRINT = 2, 3, 9
RU_CHILD_USER_TIME, RU_CHILD_SYSTEM_TIME = 12, 13
PROC_PIDPATHINFO_MAXSIZE = 4096
PROC_PIDTBSDINFO, BSDINFO_SIZE = 3, 136
BSDINFO_COMM, BSDINFO_COMM_LEN, BSDINFO_START = 48, 16, 120
_LIBPROC = []
CTL_KERN, KERN_PROCARGS2 = 1, 49
ARGS_BYTES = 1 << 20
ENV_SESSION = b"CLAUDE_CODE_SESSION_ID="
_PROCARGS = []


def libproc():
    if not _LIBPROC:
        try:
            lib = ctypes.CDLL(LIBPROC, use_errno=True)
        except OSError as e:
            raise errors.GuardError("the process table could not be read: %s" % e)
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidinfo.restype = ctypes.c_int
        lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.proc_listallpids.restype = ctypes.c_int
        lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        lib.proc_pid_rusage.restype = ctypes.c_int
        lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        lib.proc_pidpath.restype = ctypes.c_int
        _LIBPROC.append(lib)
    return _LIBPROC[0]


def live_pids(pids):
    lib = libproc()
    alive = set()
    for pid in sorted(set(pids)):
        buf = (ctypes.c_uint32 * SHORTBSDINFO_WORDS)()
        ctypes.set_errno(0)
        n = lib.proc_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, buf, ctypes.sizeof(buf))
        if n == ctypes.sizeof(buf):
            if buf[3] != SZOMB:
                alive.add(pid)
            continue
        err = ctypes.get_errno()
        if n != 0 or err != errno.ESRCH:
            raise errors.GuardError("the process table could not be read for pid %d: returned %d, %s" % (pid, n, os.strerror(err)))
    return alive


def procargs_reader():
    if not _PROCARGS:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        lib.sysctl.restype = ctypes.c_int
        _PROCARGS.append((lib, ctypes.create_string_buffer(ARGS_BYTES)))
    return _PROCARGS[0]


def procargs(pid, what):
    lib, buf = procargs_reader()
    mib = (ctypes.c_int * 3)(CTL_KERN, KERN_PROCARGS2, pid)
    size = ctypes.c_size_t(ARGS_BYTES)
    ctypes.set_errno(0)
    if lib.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) == 0:
        return ctypes.string_at(buf, size.value)
    err = ctypes.get_errno()
    if err in (errno.EINVAL, errno.ESRCH, errno.EPERM):
        return None
    raise errors.GuardError("the %s of pid %d could not be read: %s" % (what, pid, os.strerror(err)))


def exec_path(pid):
    raw = procargs(pid, "exec path")
    return None if raw is None else raw[4:].partition(b"\0")[0].decode("utf-8", "replace")


def session_in_procargs(raw):
    argc = int.from_bytes(raw[:4], "little")
    after_exe = raw[4:].partition(b"\0")[2].lstrip(b"\0")
    for entry in after_exe.split(b"\0")[argc:]:
        if entry.startswith(ENV_SESSION):
            return entry[len(ENV_SESSION):].decode("utf-8", "replace")[:8] or None
    return None


def env_session(pid):
    if os.environ.get("CPU_GUARD_FAKE_PS"):
        return None
    raw = procargs(pid, "environment")
    return None if raw is None else session_in_procargs(raw)


def uid_of(pid):
    lib = libproc()
    buf = (ctypes.c_uint32 * SHORTBSDINFO_WORDS)()
    ctypes.set_errno(0)
    n = lib.proc_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, buf, ctypes.sizeof(buf))
    if n == ctypes.sizeof(buf):
        return int(buf[9])
    err = ctypes.get_errno()
    if err in (errno.ESRCH, errno.EPERM):
        return None
    raise errors.GuardError("the owner of pid %d could not be read: returned %d, %s" % (pid, n, os.strerror(err)))


def all_pids():
    lib = libproc()
    capacity = 4096
    while True:
        pids = (ctypes.c_int * capacity)()
        ctypes.set_errno(0)
        n = lib.proc_listallpids(pids, ctypes.sizeof(pids))
        if n <= 0:
            raise errors.GuardError("the process list could not be read: returned %d, %s" % (n, os.strerror(ctypes.get_errno())))
        if n < capacity:
            return [pid for pid in pids[:n] if pid > 0]
        capacity *= 2


def exe_path(pid):
    lib = libproc()
    buf = ctypes.create_string_buffer(PROC_PIDPATHINFO_MAXSIZE)
    ctypes.set_errno(0)
    n = lib.proc_pidpath(pid, buf, PROC_PIDPATHINFO_MAXSIZE)
    if n > 0:
        return buf.value.decode("utf-8", "replace")
    err = ctypes.get_errno()
    if err in (errno.ESRCH, errno.EPERM):
        return None
    raise errors.GuardError("the path of pid %d could not be read: returned %d, %s" % (pid, n, os.strerror(err)))


def table():
    lib = libproc()
    rows = {}
    for pid in all_pids():
        buf = (ctypes.c_uint32 * SHORTBSDINFO_WORDS)()
        got = lib.proc_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, buf, ctypes.sizeof(buf))
        if got == ctypes.sizeof(buf) and buf[3] != SZOMB:
            rows[pid] = {"ppid": int(buf[1]), "uid": int(buf[9])}
    return rows


def ancestors(pid):
    rows, up = table(), []
    while pid in rows and rows[pid]["ppid"] > 1 and rows[pid]["ppid"] not in up:
        pid = rows[pid]["ppid"]
        up.append(pid)
    return up


_TIMEBASE = []


def timebase():
    if not _TIMEBASE:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        info = (ctypes.c_uint32 * 2)()
        lib.mach_timebase_info(info)
        _TIMEBASE.append((info[0] or 1, info[1] or 1))
    return _TIMEBASE[0]


GONE = False


def rusage(pid):
    lib = libproc()
    buf = (ctypes.c_uint64 * RUSAGE_WORDS)()
    ctypes.set_errno(0)
    rc = lib.proc_pid_rusage(pid, RUSAGE_INFO_V2, buf)
    if rc == 0:
        numer, denom = timebase()
        return {"cpu_ns": (buf[RU_USER_TIME] + buf[RU_SYSTEM_TIME]) * numer // denom,
                "child_ns": (buf[RU_CHILD_USER_TIME] + buf[RU_CHILD_SYSTEM_TIME]) * numer // denom, "footprint": int(buf[RU_FOOTPRINT])}
    err = ctypes.get_errno()
    if err == errno.ESRCH:
        return GONE
    if err == errno.EPERM:
        return None
    raise errors.GuardError("process usage could not be read for pid %d: %s" % (pid, os.strerror(err)))


def identity(pid):
    lib = libproc()
    buf = ctypes.create_string_buffer(BSDINFO_SIZE)
    ctypes.set_errno(0)
    n = lib.proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, buf, BSDINFO_SIZE)
    if n == BSDINFO_SIZE:
        raw = buf.raw
        comm = raw[BSDINFO_COMM:BSDINFO_COMM + BSDINFO_COMM_LEN].split(b"\0", 1)[0].decode("utf-8", "replace")
        sec = int.from_bytes(raw[BSDINFO_START:BSDINFO_START + 8], "little")
        usec = int.from_bytes(raw[BSDINFO_START + 8:BSDINFO_START + 16], "little")
        return {"comm": comm, "start": "%d.%06d" % (sec, usec)}
    err = ctypes.get_errno()
    if n == 0 and err in (0, errno.ESRCH, errno.EPERM):
        return None
    raise errors.GuardError("the identity of pid %d could not be read: returned %d, %s" % (pid, n, os.strerror(err)))


SHELLS = ("sh", "bash", "zsh", "dash", "ksh")


def _ps_parent(pid):
    out = subprocess.run([PS, "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=2).stdout.strip()
    parts = out.split(None, 1)
    return int(parts[0]), (parts[1] if len(parts) > 1 else "")


def default_holder():
    pid = os.getppid()
    best = pid
    cur = pid
    for _ in range(3):
        ppid, comm = _ps_parent(cur)
        if os.path.basename(comm).lstrip("-") not in SHELLS:
            break
        best = cur
        cur = ppid
        if cur <= 1:
            break
    return best


PS_COLUMNS = "pid=,ppid=,pcpu=,rss=,etime=,args="
_PS_LINE = re.compile(r"^\s*(\d+)\s+(\d+)\s+([\d.]+)\s+(\d+)\s+(\S+)\s+(.*)$")
ARGS_CAP = 2000
_VERSIONISH = re.compile(r"^\d+(\.\d+)+$")


def readable_name(comm, args):
    if _VERSIONISH.match(comm):
        exe = args.split(" ", 1)[0]
        parts = [x for x in exe.split("/") if x]
        if "versions" in parts[:-1]:
            k = len(parts) - 1 - parts[::-1].index("versions")
            if k > 0:
                return parts[k - 1]
        base = os.path.basename(os.path.dirname(exe))
        return base or comm
    return comm


def parse_ps(text):
    rows = []
    for line in text.splitlines():
        m = _PS_LINE.match(line)
        if not m:
            continue
        name, _, args = m.group(6).partition("\t")
        name = name.strip()
        if not name:
            continue
        args = args.strip()[:ARGS_CAP]
        rows.append({"pid": int(m.group(1)), "ppid": int(m.group(2)), "cpu": float(m.group(3)), "rss_kb": int(m.group(4)),
                     "etime": m.group(5), "name": readable_name(name, args), "args": args})
    return rows


def read_ps():
    fake = os.environ.get("CPU_GUARD_FAKE_PS")
    if fake:
        with open(fake) as f:
            return f.read()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        fa = ex.submit(subprocess.run, [PS, "-wwAo", PS_COLUMNS], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=5)
        fn = ex.submit(subprocess.run, [PS, "-cAo", "pid=,comm="], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=5)
        p_args, p_names = fa.result(), fn.result()
    out_a, err_a, out_n = p_args.stdout, p_args.stderr, p_names.stdout
    if p_args.returncode != 0 and not out_a:
        raise errors.GuardError("ps failed: %s" % err_a.strip()[:200])
    names = {}
    for line in out_n.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            names[int(parts[0])] = parts[1].strip()
    lines = []
    for line in out_a.splitlines():
        m = _PS_LINE.match(line)
        if not m:
            continue
        pid = int(m.group(1))
        args = m.group(6).strip()
        name = names.get(pid) or os.path.basename(args.split(" ", 1)[0]) or "?"
        lines.append("%s %s %s %s %s %s\t%s" % (m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), name.lstrip("-"), args))
    return "\n".join(lines)


def ps_times(pids):
    out = subprocess.run([PS, "-o", "pid=,time=", "-p", ",".join(str(p) for p in sorted(pids))], capture_output=True, text=True, timeout=2)
    if out.returncode != 0 and out.stderr.strip():
        raise errors.GuardError("ps failed: %s" % out.stderr.strip()[:200])
    times = {}
    for line in out.stdout.splitlines():
        pid, clock = line.split()
        seconds = 0.0
        for part in clock.split(":"):
            seconds = seconds * 60 + float(part)
        times[int(pid)] = int(round(seconds * 1e9))
    return times


def read_table():
    fake = os.environ.get("CPU_GUARD_FAKE_TABLE")
    if fake:
        with open(fake) as f:
            return parse_table(f.read())
    try:
        out = subprocess.run([PS, "-axo", "state=,pid=,ppid=,pcpu=,ucomm="], capture_output=True, text=True, errors="replace", timeout=2)
    except subprocess.TimeoutExpired as e:
        raise errors.GuardError("ps did not answer within %gs" % e.timeout)
    rows = parse_table(out.stdout)
    if out.returncode != 0 or not rows:
        raise errors.GuardError("ps failed: %s" % out.stderr.strip()[:200])
    return rows


UCOMM_MAX = 16


def parse_table(text):
    rows = []
    for line in text.split("\n"):
        parts = line.split(None, 4)
        if len(parts) == 5 and parts[1].isdigit() and parts[2].isdigit() and len(line) - len(parts[4]) > UCOMM_MAX:
            rows.append({"state": parts[0], "pid": int(parts[1]), "ppid": int(parts[2]), "cpu": float(parts[3].replace(",", ".")), "name": parts[4].strip()})
    return rows


NAME_CAP = 40


def program_name(row):
    name = row["name"]
    if _VERSIONISH.match(name):
        try:
            path = exe_path(row["pid"]) or ""
        except errors.GuardError as e:
            log.failing("program-name", "the program name of pid %d stays %s: %s" % (row["pid"], name, e))
            path = ""
        if "/claude/versions/" in path:
            name = "claude"
    return "".join(c for c in name if c.isprintable())[:NAME_CAP] or "?"


def biggest_users(rows, roots, top=3, least=0.1):
    held = held_tree(rows, [{"pids": roots}])
    used = {}
    for r in rows:
        if r["pid"] not in held and r["cpu"] > 0:
            name = program_name(r)
            used[name] = used.get(name, 0.0) + r["cpu"] / 100.0
    ranked = sorted(used.items(), key=lambda x: (-x[1], x[0]))
    return [{"name": n, "cores": round(c, 1)} for n, c in ranked[:top] if c >= least]


def parse_lsof(text):
    res, pid = {}, None
    for line in text.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None and pid not in res:
            res[pid] = line[1:]
    return res


def read_cwds(pids):
    if not pids:
        return {}
    fake = os.environ.get("CPU_GUARD_FAKE_LSOF")
    if fake:
        with open(fake) as f:
            return parse_lsof(f.read())
    out = subprocess.run([LSOF, "-a", "-d", "cwd", "-Fn", "-p", ",".join(str(p) for p in sorted(pids))],
                         capture_output=True, text=True, timeout=5)
    return parse_lsof(out.stdout)


def read_cwds_soft(pids):
    try:
        return read_cwds(pids)
    except (OSError, subprocess.SubprocessError) as e:
        log.failing("cwds", "could not read the folders of pids %s: %s" % (sorted(pids), e))
        return {}


def held_tree(rows, running):
    kids = {}
    for r in rows:
        kids.setdefault(r["ppid"], []).append(r["pid"])
    seen = set()
    stack = [p for run in running for p in run["pids"]]
    while stack:
        p = stack.pop()
        if p in seen:
            continue
        seen.add(p)
        stack.extend(kids.get(p, ()))
    return seen


_RUNTIME_ARGS = re.compile(r"/claude/versions/|ClaudeCode\.app|modelcontextprotocol|chrome-devtools|(^|[\s/@-])mcp([@\s/.-]|$)|mcp-server|claude-in-chrome")


def is_claude_binary(r):
    exe = r["args"].split(" ", 1)[0]
    if r["name"] == "claude" or os.path.basename(exe) == "claude" or "/claude/versions/" in exe:
        return True
    if r["name"] in ("node", "bun", "nodejs"):
        words = r["args"].split()
        return len(words) > 1 and os.path.basename(words[1]) == "claude"
    return False


def is_agent_row(r):
    if "--chrome-native-host" in r["args"] or "--bg-pty-host" in r["args"]:
        return False
    return is_claude_binary(r)


def is_runtime_row(r):
    return is_claude_binary(r) or _RUNTIME_ARGS.search(r["args"]) is not None


def cpu_times(pids):
    if os.environ.get("CPU_GUARD_FAKE_PS"):
        return {}
    out = {}
    for pid in pids:
        try:
            used = rusage(pid)
        except errors.GuardError as e:
            log.error("meter: skipped pid %d, %s" % (pid, e))
            continue
        if used:
            out[pid] = used["cpu_ns"] / 1e9
    return out


def parse_uids(text):
    res = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            res[int(parts[0])] = int(parts[1])
    return res


def read_uids():
    fake = os.environ.get("CPU_GUARD_FAKE_UIDS")
    if fake:
        with open(fake) as f:
            return parse_uids(f.read())
    return dict((pid, v["uid"]) for pid, v in table().items())


def session_dirs():
    fake = os.environ.get("CPU_GUARD_SESSION_DIRS")
    if fake is not None:
        return [d for d in fake.split(os.pathsep) if d]
    return sorted(glob.glob(os.path.expanduser("~/.claude*/sessions")))


def read_sessions(pids):
    found = {}
    for d in session_dirs():
        for pid in pids:
            try:
                with open(os.path.join(d, "%d.json" % pid)) as f:
                    sid = json.load(f)["sessionId"]
            except (OSError, ValueError, KeyError):
                continue
            if isinstance(sid, str) and sid:
                found[pid] = sid[:8]
    return found
