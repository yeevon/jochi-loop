"""Gate command: run the test modules listed in requirements.json, preferring the repo virtualenv."""
import json
import sys
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if sys.prefix == sys.base_prefix and (root / '.venv/bin/python').exists():
    import os
    os.execv(root / '.venv/bin/python', ['python', '-B', *sys.argv])
sys.path.insert(0, str(root))
requirements = json.loads((root / 'jochi/requirements.json').read_text(encoding='utf-8'))
suite = unittest.defaultTestLoader.loadTestsFromNames(requirements['checks'])
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
