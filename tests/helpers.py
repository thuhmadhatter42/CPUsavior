"""Shared test plumbing. Every test runs with CPU_GUARD_HOME in tests/tmp, never the live ~/.cpu-guard/."""
import atexit
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "cpu-guard")
HOOK = os.path.join(ROOT, "hooks", "cpu-guard-door")
TMPROOT = os.path.join(ROOT, "tests", "tmp")
PY = os.environ.get("CPU_GUARD_TEST_PY") or sys.executable  # read before the slot scrub below drops CPU_GUARD_*
with open(os.path.join(ROOT, "VERSION")) as _f:
    VERSION = _f.read().strip()
LIVE_HOME = os.path.expanduser("~/.cpu-guard")

os.makedirs(TMPROOT, exist_ok=True)


_PYBIN = []


def py_bin_dir():
    """A dir whose `python3` is the interpreter under test, so the sh hook launcher uses it too.
    One per test process, so parallel runs never share a symlink."""
    if not _PYBIN:
        d = tempfile.mkdtemp(prefix="pybin-", dir=TMPROOT)
        atexit.register(shutil.rmtree, d, True)  # this helper made it, so it removes it when the test process ends
        os.symlink(PY, os.path.join(d, "python3"))
        _PYBIN.append(d)
    return _PYBIN[0]


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    loader.exec_module(mod)
    return mod


def load_cli_module():
    return load_module(CLI, "cpu_guard_under_test")


# The one owner of the tests' environment. The suite is often run inside a held slot (the door hands out
# `eval "$(cpu-guard enter ...)" && sh tests/run-all.sh`): then the environment carries what `enter` exported
# (CPU_GUARD_HELD=1, CPU_GUARD_TICKET, and the caps from the CLI's caps_env: MAKEFLAGS, JOBS, ...). A test that
# inherits them is "nested" (enter and the door step aside) or capped. So: every CPU_GUARD_* variable and every
# cap the CLI exports (named by caps_env itself, never a copy of its list) leaves os.environ here, at import,
# before any test runs, for in-process tests; GuardCase.env is built from the same function for subprocesses.
SLOT_CAPS = frozenset(k for k, _ in load_cli_module().caps_env(1))


def without_slot(env):
    return dict((k, v) for k, v in env.items() if not (k.startswith("CPU_GUARD_") or k in SLOT_CAPS))


for _k in set(os.environ) - set(without_slot(os.environ)):
    del os.environ[_k]


def validate(inst, schema, path="$"):
    """Tiny JSON-Schema subset: type, required, properties, items, enum, minimum, minItems, maxItems."""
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

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="home-", dir=TMPROOT)
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="cgwork-"))  # outside the repo, so its lane is its own name
        self.env = without_slot(os.environ)  # also drops what an in-process test may have left in os.environ
        self.env["CPU_GUARD_HOME"] = self.home
        self.env["CPU_GUARD_POLL"] = self.poll
        self.env["CPU_GUARD_FAKE_LOAD"] = "0"  # the machine's real load must never gate a test; load tests set their own
        self.env["CPU_GUARD_FAKE_CPU"] = "0,0,100"
        self.env["CPU_GUARD_FAKE_MEMORY"] = "1"
        self.env["PATH"] = py_bin_dir() + os.pathsep + self.env.get("PATH", "")
        self.env["HOME"] = os.environ.get("HOME", "")
        self.procs = []
        self.assertNotEqual(os.path.realpath(self.home), os.path.realpath(LIVE_HOME))

    def tearDown(self):
        for p in self.procs:  # only processes this test started
            if p.poll() is None:
                p.kill()
            try:
                p.wait(timeout=5)
            except Exception:
                pass
            for f in (p.stdout, p.stderr, p.stdin):
                if f:
                    f.close()
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.work, ignore_errors=True)

    # ---- helpers
    def cli(self, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        return subprocess.run([PY, CLI] + list(args), capture_output=True, text=True, env=env, **kw)

    def popen_cli(self, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        p = subprocess.Popen([PY, CLI] + list(args), stdout=kw.pop("stdout", subprocess.PIPE), stderr=kw.pop("stderr", subprocess.PIPE),
                             text=True, env=env, **kw)
        self.procs.append(p)
        return p

    def status(self):
        r = self.cli("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def holder(self, secs=30):
        """A live pid that plays the shell holding a slot. Ours to kill."""
        p = subprocess.Popen(["sleep", str(secs)])
        self.procs.append(p)
        return p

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


def cpu_seconds(pid):
    """Cumulative CPU time of a pid in seconds (ps time=, 10 ms resolution), None if gone."""
    r = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True)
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
    r = subprocess.run(["ps", "-o", field + "=", "-p", str(pid)], capture_output=True, text=True)
    return r.stdout.strip()
