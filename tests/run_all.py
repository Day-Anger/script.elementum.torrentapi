# tests/run_all.py
"""Run the whole suite: `py -3 tests/run_all.py`"""

import unittest

import helpers

suite = unittest.TestLoader().discover(start_dir=helpers.TESTS_DIR, pattern="test_*.py")
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
