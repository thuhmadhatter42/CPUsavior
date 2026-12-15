import contextlib
import fcntl
import os

from cpuguard import errors, log, proctable, slotfiles


SLOT = b"+"


def out_now(ticket):
    held = {}
    try:
        with open(slotfiles.path(ticket, "out")) as f:
            for line in f:
                bits = line.split()
                if len(bits) == 2 and bits[0].isdigit() and bits[1].isdigit():
                    held[int(bits[0])] = int(bits[1])
    except FileNotFoundError:
        return 0
    live = proctable.live_pids(list(held))
    return sum(n for pid, n in held.items() if pid in live)


def note_out(ticket, n):
    fd = os.open(slotfiles.path(ticket, "out"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, ("%d %d\n" % (os.getpid(), n)).encode())
    finally:
        os.close(fd)


def empty(fd):
    os.set_blocking(fd, False)
    try:
        while True:
            try:
                if not os.read(fd, 4096):
                    break
            except BlockingIOError:
                break
    finally:
        os.set_blocking(fd, True)


def create(ticket, cores):
    path = slotfiles.path(ticket, "fifo")
    if not os.path.exists(path):
        os.mkfifo(path, 0o600)
    fd = os.open(path, os.O_RDWR)
    gather = os.open(gather_path(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(gather, fcntl.LOCK_EX)
        empty(fd)
        out = out_now(ticket)
        fill = max(0, cores - 1 - out)
        if fill:
            os.write(fd, SLOT * fill)
        if out:
            log.info("jobserver FIFO for %s reused: %d slots out, %d refilled" % (ticket, out, fill))
    finally:
        os.close(gather)
    return fd, path


def drain(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    n = 0
    try:
        while True:
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            n += len(chunk)
    finally:
        os.close(fd)
    return n


def gather_path(fifo):
    if not fifo.endswith(".fifo"):
        raise errors.GuardError("not a job FIFO path: %s" % fifo)
    return fifo[:-len(".fifo")] + ".gather"


@contextlib.contextmanager
def borrow(fifo, want):
    ticket = os.path.basename(fifo)[:-len(".fifo")]
    gather = os.open(gather_path(fifo), os.O_RDWR | os.O_CREAT, 0o600)
    fd = None
    got = 0
    try:
        try:
            fcntl.flock(gather, fcntl.LOCK_EX)
            fd = os.open(fifo, os.O_RDWR)
            while got < want:
                if not os.read(fd, 1):
                    raise errors.GuardError("jobserver FIFO %s closed while gathering" % fifo)
                got += 1
                note_out(ticket, got)
        finally:
            os.close(gather)
        yield got
    finally:
        if fd is not None:
            try:
                if got:
                    os.write(fd, SLOT * got)
                    note_out(ticket, 0)
            finally:
                os.close(fd)


def parse_auth(value):
    if not value or not value.startswith("fifo:"):
        raise errors.GuardError("not a fifo jobserver value: %r" % (value,))
    return value[len("fifo:"):]
