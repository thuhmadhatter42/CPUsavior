import atexit
import importlib.machinery
import importlib.util
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "cpu-guard")
HOOK = os.path.join(ROOT, "hooks", "cpu-guard-door")
TMPROOT = os.environ.get("CPU_GUARD_TEST_TMP") or os.path.join(ROOT, "tests", "tmp")
PY = os.environ.get("CPU_GUARD_TEST_PY") or sys.executable
with open(os.path.join(ROOT, "VERSION")) as _f:
    VERSION = _f.read().strip()
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
LIVE_HOME = os.path.join(REAL_HOME, ".cpu-guard")

os.makedirs(TMPROOT, exist_ok=True)
SPACELESS_ROOT = next(d for d in (TMPROOT, tempfile.gettempdir(), "/tmp") if not any(c.isspace() for c in d))

_LIVE_RESOLVED = []


def _fail_the_run_if_live_was_resolved():
    if _LIVE_RESOLVED:
        sys.stderr.write("FAIL  the live guard folder %s was resolved in-process %d times, first from %s\n" % (LIVE_HOME, len(_LIVE_RESOLVED), _LIVE_RESOLVED[0]))
        sys.stderr.flush()
        sys.stdout.flush()
        os._exit(1)


atexit.register(_fail_the_run_if_live_was_resolved)

INPROC_HOME = tempfile.mkdtemp(prefix="inproc-", dir=TMPROOT)
atexit.register(shutil.rmtree, INPROC_HOME, True)
os.environ["CPU_GUARD_HOME"] = INPROC_HOME
USER_HOME = tempfile.mkdtemp(prefix="userhome-", dir=TMPROOT)
atexit.register(shutil.rmtree, USER_HOME, True)
os.environ["HOME"] = USER_HOME


def never_live(real):
    def guard_home():
        found = real()
        if os.path.realpath(found) == os.path.realpath(LIVE_HOME):
            caller = sys._getframe(1)
            _LIVE_RESOLVED.append("%s:%d" % (caller.f_code.co_filename, caller.f_lineno))
            raise AssertionError("an in-process test resolved guard_home() to the live folder %s" % LIVE_HOME)
        return found

    return guard_home

BUSY_SECONDS = 30
BUSY_CODE = "import time\nt=time.time()\nwhile time.time()-t<%d: pass" % BUSY_SECONDS
SLEEP_CODE = "import time; time.sleep(%d)" % BUSY_SECONDS

_GROUPS = set()


def _kill_groups():
    for pgid in list(_GROUPS):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass


atexit.register(_kill_groups)


def _kill_groups_then_die(signum, frame):
    _kill_groups()
    shutil.rmtree(INPROC_HOME, True)
    shutil.rmtree(USER_HOME, True)
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


for _s in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(_s, _kill_groups_then_die)


SPAWN_LIMIT_SECONDS = 240


def _limit():
    signal.alarm(SPAWN_LIMIT_SECONDS)


def spawn(argv, **kw):
    extra = kw.pop("preexec_fn", None)

    def limit_then_extra():
        _limit()
        if extra is not None:
            extra()

    kw["start_new_session"] = True
    kw["preexec_fn"] = limit_then_extra
    p = subprocess.Popen(argv, **kw)
    _GROUPS.add(p.pid)
    return p


def reap(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        if p.poll() is None:
            p.kill()
    try:
        p.wait(timeout=5)
    except Exception:
        pass
    _GROUPS.discard(p.pid)


_PYBIN = []


def py_bin_dir():
    if not _PYBIN:
        d = tempfile.mkdtemp(prefix="pybin-", dir=TMPROOT)
        atexit.register(shutil.rmtree, d, True)
        os.symlink(PY, os.path.join(d, "python3"))
        _PYBIN.append(d)
    return _PYBIN[0]


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    loader.exec_module(mod)
    if hasattr(mod, "guard_home"):
        mod.guard_home = never_live(mod.guard_home)
    return mod


def load_cli_module():
    for name in [n for n in sys.modules if n == "cpuguard" or n.startswith("cpuguard.")]:
        del sys.modules[name]
    package = load_module(CLI, "cpu_guard_entry_under_test").attach()
    package.home.guard_home = never_live(package.home.guard_home)
    return package


SLOT_CAPS = frozenset(k for k, _ in load_cli_module().slots.caps_env(1))


TEST_LONG = os.environ.get("CPU_GUARD_TEST_LONG") == "1"


ONE_MACBOOK_LOOP = 0.36


def loop_cost():
    started, x = time.process_time(), 0
    for i in range(3000000):
        x += i * i % 7
    return time.process_time() - started


def slowness():
    return max(1.0, min(loop_cost() for _ in range(3)) / ONE_MACBOOK_LOOP)


SLOWNESS = slowness()


def soon(seconds):
    return seconds * SLOWNESS


def without_slot(env):
    return dict((k, v) for k, v in env.items() if not (k.startswith("CPU_GUARD_") or k in SLOT_CAPS))


for _k in [k for k in set(os.environ) - set(without_slot(os.environ)) if k != "CPU_GUARD_HOME" and not k.startswith("CPU_GUARD_TEST_")]:
    del os.environ[_k]
os.environ["CPU_GUARD_APP"] = "running"


def validate(inst, schema, path="$"):
    errs = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "null": type(None), "boolean": bool}
    if t:
        allowed = t if isinstance(t, list) else [t]
        match = [one for one in allowed if isinstance(inst, types[one]) and not (one in ("integer", "number") and isinstance(inst, bool))]
        if not match:
            return ["%s: expected %s, got %r" % (path, "/".join(allowed), inst)]
        t = match[0]
    if "enum" in schema and inst not in schema["enum"]:
        errs.append("%s: %r not in %r" % (path, inst, schema["enum"]))
    if "minimum" in schema and isinstance(inst, (int, float)) and inst < schema["minimum"]:
        errs.append("%s: %r < minimum" % (path, inst))
    if t == "object":
        for k in schema.get("required", []):
            if k not in inst:
                errs.append("%s: missing %s" % (path, k))
        for k, sub in schema.get("properties", {}).items():
            if k in inst:
                errs.extend(validate(inst[k], sub, path + "." + k))
    if t == "array":
        if "minItems" in schema and len(inst) < schema["minItems"]:
            errs.append("%s: too short" % path)
        if "maxItems" in schema and len(inst) > schema["maxItems"]:
            errs.append("%s: too long" % path)
        for i, x in enumerate(inst):
            errs.extend(validate(x, schema.get("items", {}), "%s[%d]" % (path, i)))
    return errs


class GuardCase(unittest.TestCase):
    poll = "0.2"
    home_root = TMPROOT

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="home-", dir=self.home_root)
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="cgwork-"))
        self.env = without_slot(os.environ)
        self.env["CPU_GUARD_HOME"] = self.home
        self.env["CPU_GUARD_POLL"] = self.poll
        self.env["CPU_GUARD_APP"] = "running"
        self.env["CPU_GUARD_FAKE_LOAD"] = "0"
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.env["CPU_GUARD_FAKE_MEMORY"] = "1"
        self.env["CPU_GUARD_FAKE_MEM_AVAIL"] = "500"
        self.env["CPU_GUARD_FAKE_DISK_WAIT"] = "0"
        self.env["CPU_GUARD_FAKE_TABLE"] = os.devnull
        self.env["PATH"] = py_bin_dir() + os.pathsep + self.env.get("PATH", "")
        self.env["HOME"] = os.environ.get("HOME", "")
        self.procs = []
        self.assertNotEqual(os.path.realpath(self.home), os.path.realpath(LIVE_HOME))

    def tearDown(self):
        for p in self.procs:
            reap(p)
            for f in (p.stdout, p.stderr, p.stdin):
                if f:
                    f.close()
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.work, ignore_errors=True)

    def spawn(self, argv, **kw):
        p = spawn(argv, **kw)
        self.procs.append(p)
        self.addCleanup(reap, p)
        return p

    def cli(self, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        kw.setdefault("timeout", 60)
        return subprocess.run([PY, CLI] + list(args), capture_output=True, text=True, env=env, **kw)

    def popen_cli(self, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        return self.spawn([PY, CLI] + list(args), stdout=kw.pop("stdout", subprocess.PIPE), stderr=kw.pop("stderr", subprocess.PIPE),
                          text=True, env=env, **kw)

    def status(self):
        r = self.cli("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def holder(self, secs=30):
        return self.spawn(["sleep", str(secs)])

    def log_text(self, name="cpu-guard.log"):
        try:
            with open(os.path.join(self.home, "logs", name)) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def write(self, name, text, mode=None):
        p = os.path.join(self.work, name)
        with open(p, "w") as f:
            f.write(text)
        if mode:
            os.chmod(p, mode)
        return p

    def wait_until(self, fn, timeout=15.0, step=0.05):
        end = time.time() + timeout
        while time.time() < end:
            v = fn()
            if v:
                return v
            time.sleep(step)
        self.fail("timed out waiting for %s" % getattr(fn, "__name__", "condition"))


def start_cost():
    best = None
    for _ in range(3):
        t0 = time.time()
        subprocess.run([PY, "-c", "pass"], capture_output=True, timeout=60)
        d = time.time() - t0
        best = d if best is None else min(best, d)
    return best


def cpu_seconds(pid):
    r = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True, timeout=60)
    t = r.stdout.strip()
    if not t:
        return None
    parts = t.split(":")
    sec = float(parts[-1])
    if len(parts) > 1:
        sec += 60 * int(parts[-2])
    if len(parts) > 2:
        sec += 3600 * int(parts[-3])
    return sec


def ps_field(pid, field):
    r = subprocess.run(["ps", "-o", field + "=", "-p", str(pid)], capture_output=True, text=True, timeout=60)
    return r.stdout.strip()


def pick_head(cg, config, state, pool, busy=None, level=None, free=None, mem=None):
    head, why, _ = cg.admission.line_head(config, state, pool, busy, level, free, mem)
    return None if why else head
