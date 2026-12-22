import os
import subprocess
import sys

from cpuguard import home, log


RESUME_PROTOCOL = "resume 1"
_ARGV = []


def remember_argv(argv):
    _ARGV[:] = argv


def module_files(libdir):
    out = []
    for root, dirs, files in os.walk(libdir):
        dirs.sort()
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                out.append((path, None, None))
            else:
                out.append((path, st.st_mtime_ns, st.st_size))
    return tuple(out)


def code_stamp():
    st = os.stat(home.entry_path())
    package_dir, release = home.locate()
    return (st.st_mtime_ns, st.st_size, release, module_files(package_dir))


def command_head():
    cut = _ARGV.index("--") if "--" in _ARGV else len(_ARGV)
    at = next(k for k, a in enumerate(_ARGV[:cut]) if a in ("enter", "run")) + 1
    return cut, at


def probe_words():
    cut, at = command_head()
    names = ["--resume-ticket"]
    i = at
    while i < cut:
        name, joined, _ = _ARGV[i].partition("=")
        names.append(name)
        i += 1 if joined else 2
    return [_ARGV[at - 1]] + names


def unknown_options(parser, words):
    if not words:
        return ""
    commands = parser._subparsers._group_actions[0].choices
    if words[0] not in commands:
        return words[0]
    known = commands[words[0]]._option_string_actions
    return " ".join(n for n in words[1:] if n not in known and len([k for k in known if k.startswith(n)]) != 1)


def resume_argv(ticket):
    cut, _ = command_head()
    head = []
    i = 0
    while i < cut:
        if _ARGV[i] == "--resume-ticket":
            i += 2
            continue
        head.append(_ARGV[i])
        i += 1
    at = next(k for k, a in enumerate(head) if a in ("enter", "run")) + 1
    return [sys.executable, home.entry_path()] + head[:at] + ["--resume-ticket", ticket] + head[at:] + _ARGV[cut:]


def reexec(ticket, stamp):
    if not _ARGV:
        log.error("code changed under waiter %s, but its command line is unknown; it keeps the old code" % ticket)
        return True
    try:
        probe = subprocess.run([sys.executable, home.entry_path(), "--supports-resume"] + probe_words(), capture_output=True, text=True, timeout=10)
        said, detail = probe.stdout.strip(), probe.stderr.strip()[-160:]
    except Exception as e:
        said, detail = "", "%s: %s" % (type(e).__name__, e)
    if said != RESUME_PROTOCOL:
        log.error("code changed under waiter %s, but the new file cannot resume a ticket (--supports-resume said %r %s); it keeps the running code"
                  % (ticket, said[:60], detail))
        return True
    try:
        again = code_stamp() != stamp
    except OSError:
        again = True
    if again:
        log.info("code changed again under waiter %s while it was checked; it checks again next poll" % ticket)
        return False
    argv = resume_argv(ticket)
    log.info("code changed: waiter %s pid %d re-execs the new code, same ticket" % (ticket, os.getpid()))
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execv(sys.executable, argv)
    except OSError as e:
        log.error("re-exec of waiter %s failed (%s: %s); it keeps the old code" % (ticket, type(e).__name__, e))
    return True
