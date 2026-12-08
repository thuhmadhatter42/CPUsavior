"""Runs every test_*.py, printing PASS or FAIL per test. Exit 1 on any failure."""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True


class Result(unittest.TextTestResult):
    def _line(self, word, test, extra=""):
        self.stream.write("%s  %s%s\n" % (word, test.id().replace("test_", "", 1), extra))
        self.stream.flush()

    def addSuccess(self, test):
        unittest.TestResult.addSuccess(self, test)
        self._line("PASS", test)

    def addFailure(self, test, err):
        unittest.TestResult.addFailure(self, test, err)
        self._line("FAIL", test)

    def addError(self, test, err):
        unittest.TestResult.addError(self, test, err)
        self._line("FAIL", test, "  (error)")

    def addSkip(self, test, reason):
        unittest.TestResult.addSkip(self, test, reason)
        self._line("SKIP", test, "  (%s)" % reason)

    def startTest(self, test):
        unittest.TestResult.startTest(self, test)


def main():
    pattern = sys.argv[1] if len(sys.argv) > 1 else "test_*.py"
    suite = unittest.defaultTestLoader.discover(HERE, pattern=pattern, top_level_dir=HERE)
    t0 = time.time()
    runner = unittest.TextTestRunner(stream=sys.stdout, verbosity=0, resultclass=Result)
    res = runner.run(suite)
    print("%d tests, %d failed, %d skipped, %.0fs" % (res.testsRun, len(res.failures) + len(res.errors), len(res.skipped), time.time() - t0))
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
