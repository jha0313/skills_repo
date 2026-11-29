#!/usr/bin/env python3
"""Repository gate: lossless prompt regressions with the standard library only.

The separate evaluator CI job runs the full suite with its existing PyYAML dependency.
"""

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
suite = unittest.defaultTestLoader.discover(
    str(Path(__file__).parent), "test_prompt_data.py"
)
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
