import ctypes
import os
import resource
import socket
import time

from cpuguard import errors


MEMORY_SYSCTL = "kern.memorystatus_vm_pressure_level"
MEMORY_LEVELS = {1: "normal", 2: "warn", 4: "critical"}
CPU_WINDOW = 0.25
CPU_WINDOW_MAX = 1.5
_HW = {}


def sysctl_int(name):
    fake = os.environ.get("CPU_GUARD_FAKE_SYSCTL")
    key = (fake, name)
    if key not in _HW:
        try:
            if fake is not None:
                _HW[key] = int(dict(kv.split("=", 1) for kv in fake.split(","))[name])
            else:
                value = ctypes.c_uint64(0)
                size = ctypes.c_size_t(ctypes.sizeof(value))
                if libsystem().sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0) != 0:
                    raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
                _HW[key] = value.value
        except Exception as e:
            raise errors.GuardError("sysctl %s could not be read: %s: %s" % (name, type(e).__name__, e))
    return _HW[key]


def logical_cpus():
    return sysctl_int("hw.logicalcpu")


def ram_gb():
    return sysctl_int("hw.memsize") / float(1 << 30)


def load_avg():
    fake = os.environ.get("CPU_GUARD_FAKE_LOAD")
    if fake is None:
        return list(os.getloadavg())
    if fake.startswith("@"):
        with open(fake[1:]) as f:
            fake = f.read().strip()
    v = float(fake)
    return [v, v, v]


_LIBSYSTEM = []
_MACH = []


def libsystem():
    if not _LIBSYSTEM:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        lib.sysctlbyname.restype = ctypes.c_int
        _LIBSYSTEM.append(lib)
    return _LIBSYSTEM[0]


def cpu_ticks():
    if not _MACH:
        lib = libsystem()
        lib.mach_host_self.restype = ctypes.c_uint
        lib.host_statistics.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        lib.host_statistics.restype = ctypes.c_int
        _MACH.extend([lib, lib.mach_host_self()])
    lib, host = _MACH
    ticks = (ctypes.c_uint * 4)()
    count = ctypes.c_uint(4)
    kr = lib.host_statistics(host, 3, ticks, ctypes.byref(count))
    if kr != 0:
        raise errors.GuardError("host_statistics(HOST_CPU_LOAD_INFO) failed: kern_return %d" % kr)
    return list(ticks)


def cpu_reading():
    fake = os.environ.get("CPU_GUARD_FAKE_CPU")
    if fake is not None:
        if fake.startswith("@"):
            with open(fake[1:]) as f:
                fake = f.read().strip()
        user, system, idle = (float(x) for x in fake.split(","))
        return {"user": round(user, 1), "system": round(system, 1), "idle": round(idle, 1), "window_s": 0.0}
    t0, a = time.time(), cpu_ticks()
    total = 0.0
    while total <= 0 and time.time() - t0 < CPU_WINDOW_MAX:
        time.sleep(CPU_WINDOW)
        t1, b = time.time(), cpu_ticks()
        d = [(y - x) % (1 << 32) for x, y in zip(a, b)]
        total = float(sum(d))
    if total <= 0:
        raise errors.GuardError("no CPU ticks in %.2fs" % (t1 - t0))
    return {"user": round(100 * (d[0] + d[3]) / total, 1), "system": round(100 * d[1] / total, 1),
            "idle": round(100 * d[2] / total, 1), "window_s": round(t1 - t0, 2)}


def cpu_busy(reading):
    return reading["user"] + reading["system"]


def memory_reading():
    fake = os.environ.get("CPU_GUARD_FAKE_MEMORY")
    if fake is not None:
        if fake.startswith("@"):
            with open(fake[1:]) as f:
                fake = f.read().strip()
        try:
            level = int(fake)
        except ValueError:
            raise errors.GuardError("%s read %r, not a pressure level" % (MEMORY_SYSCTL, fake))
    else:
        value = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(value))
        if libsystem().sysctlbyname(MEMORY_SYSCTL.encode(), ctypes.byref(value), ctypes.byref(size), None, 0) != 0:
            raise errors.GuardError("%s could not be read: %s" % (MEMORY_SYSCTL, os.strerror(ctypes.get_errno())))
        level = value.value
    if level not in MEMORY_LEVELS:
        raise errors.GuardError("%s read %d, not one of %s" % (MEMORY_SYSCTL, level, sorted(MEMORY_LEVELS)))
    return {"pressure": MEMORY_LEVELS[level], "level": level}


HOST_VM_INFO64 = 4
VM_INFO64_WORDS = 38
VM_FREE, VM_INACTIVE, VM_PURGEABLE, VM_SPECULATIVE = 0, 2, 22, 23
_VM = []


def vm_pages():
    if not _VM:
        lib = libsystem()
        lib.mach_host_self.restype = ctypes.c_uint
        lib.host_statistics64.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        lib.host_statistics64.restype = ctypes.c_int
        _VM.extend([lib, lib.mach_host_self()])
    lib, host = _VM
    words = (ctypes.c_uint * VM_INFO64_WORDS)()
    count = ctypes.c_uint(VM_INFO64_WORDS)
    kr = lib.host_statistics64(host, HOST_VM_INFO64, words, ctypes.byref(count))
    if kr != 0:
        raise errors.GuardError("host_statistics64(HOST_VM_INFO64) failed: kern_return %d" % kr)
    return words


def mem_avail_gb():
    fake = os.environ.get("CPU_GUARD_FAKE_MEM_AVAIL")
    if fake is not None:
        if fake.startswith("@"):
            with open(fake[1:]) as f:
                fake = f.read().strip()
        try:
            return float(fake)
        except ValueError:
            raise errors.GuardError("CPU_GUARD_FAKE_MEM_AVAIL read %r, not a number of GB" % fake)
    w = vm_pages()
    pages = (w[VM_FREE] - w[VM_SPECULATIVE]) + w[VM_INACTIVE] + w[VM_SPECULATIVE] + w[VM_PURGEABLE]
    return pages * resource.getpagesize() / float(1 << 30)


def host_name():
    return socket.gethostname().split(".")[0].lower()
