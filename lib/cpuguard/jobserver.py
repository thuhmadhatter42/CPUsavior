import contextlib
import fcntl
import os

from cpuguard import errors, slotfiles


SLOT = b"+"


def create(ticket, cores):
    path = slotfiles.path(ticket, "fifo")
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    os.mkfifo(path, 0o600)
    fd = os.open(path, os.O_RDWR)
    if cores > 1:
        os.write(fd, SLOT * (cores - 1))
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
        finally:
            os.close(gather)
        yield got
    finally:
        if fd is not None:
            try:
                if got:
                    os.write(fd, SLOT * got)
            finally:
                os.close(fd)


def parse_auth(value):
    if not value or not value.startswith("fifo:"):
        raise errors.GuardError("not a fifo jobserver value: %r" % (value,))
    return value[len("fifo:"):]
