import os

from cpuguard import home


KINDS = ("lock", "fifo", "pids", "gather", "make")


def directory():
    return home.path_of("slots")


def makeflags_can_carry(path):
    return not any(c.isspace() for c in path)


def ensure():
    os.makedirs(directory(), exist_ok=True)
    return directory()


def path(ticket, kind):
    return os.path.join(directory(), "%s.%s" % (ticket, kind))


def tickets_on_disk():
    try:
        names = os.listdir(directory())
    except FileNotFoundError:
        return []
    return sorted(set(n.rsplit(".", 1)[0] for n in names if n.rsplit(".", 1)[-1] in KINDS))


def remove(ticket):
    for kind in KINDS:
        try:
            os.unlink(path(ticket, kind))
        except FileNotFoundError:
            pass
