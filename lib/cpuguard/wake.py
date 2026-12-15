import os
import select
import time


DISABLE_ENV = "CPU_GUARD_NO_KQUEUE"
NOTE_DIR = select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_DELETE if hasattr(select, "kqueue") else 0


def unavailable_why():
    if os.environ.get(DISABLE_ENV) == "1":
        return "kqueue switched off by %s=1" % DISABLE_ENV
    if not hasattr(select, "kqueue"):
        return "kqueue is not available on this Mac"
    return None


def available():
    return unavailable_why() is None


def proc_exit(pid):
    return select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT, select.KQ_NOTE_EXIT)


def vnode(fd, notes):
    return select.kevent(fd, select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR, notes)


class DirWatch:
    def __init__(self, path):
        self.kq = None
        self.fd = None
        if available():
            self.fd = os.open(path, os.O_RDONLY)
            self.kq = select.kqueue()
            self.kq.control([vnode(self.fd, NOTE_DIR)], 0)

    def wait(self, timeout):
        if self.kq is None:
            time.sleep(timeout)
            return
        self.kq.control(None, 1, timeout)

    def close(self):
        if self.kq is not None:
            self.kq.close()
            os.close(self.fd)
            self.kq = None
