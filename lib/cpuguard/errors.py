


class GuardError(Exception):
    pass


class Busy(GuardError):
    pass


class Corrupt(GuardError):
    pass


class Interrupted(Exception):
    def __init__(self, signum):
        Exception.__init__(self, "signal %d" % signum)
        self.signum = signum


class HolderGone(GuardError):
    pass
