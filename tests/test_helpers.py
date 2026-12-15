"""The test helper cleans up what it makes: tests/tmp must not grow on every run."""
import os
import subprocess
import sys
import unittest

import helpers


class PyBinCleanup(unittest.TestCase):
    def test_the_pybin_folder_is_removed_when_the_test_process_ends(self):
        code = "import sys; sys.path.insert(0, %r); import helpers; print(helpers.py_bin_dir())" % os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = r.stdout.strip().splitlines()[-1]
        self.assertTrue(os.path.basename(d).startswith("pybin-"), d)
        self.assertEqual(os.path.dirname(d), helpers.TMPROOT)
        self.assertFalse(os.path.exists(d), "left behind: " + d)


if __name__ == "__main__":
    unittest.main()
